"""Python that runs in the app: the files Pyodide (CPython compiled to WebAssembly) needs, kept on this computer.

The Run button on a Python code block (static/runcode.js) runs the code in the browser, in Pyodide, inside a
sealed frame and a worker (static/runcode/): no access to the app's API, the library, storage or the network.
This module only gets and serves Pyodide's own files:

    core      pyodide.js and its engine (about 13 MB), fetched once with POST /api/pyrun/install and checked
              against the sha256 sums pinned below
    packages  numpy, pandas, scipy, matplotlib and what they need: fetched the first time code imports them,
              checked against the sha256 in pyodide-lock.json (itself pinned below), then kept
    where     <app data folder>/pyodide/<VERSION>/ (app/paths.py: Application Support on a Mac, %APPDATA% on
              Windows, ~/.local/share on Linux), so app updates keep them and Run works offline afterwards

GET /api/pyodide/files/<name> serves them, only names this module knows (the core files, the lock's wheels and
the sandbox's own scripts), never a path. It is the one place the sandbox may fetch from: its responses carry
Access-Control-Allow-Origin: * and Cross-Origin-Resource-Policy: cross-origin (the sandbox has an opaque
origin), and app/security.py lets GET and HEAD to that path through from such a frame. Nothing there is the
user's: they are public open-source files.
"""
from __future__ import annotations

import hashlib
import json
import os
import threading
import time
import urllib.request
from pathlib import Path

from . import paths

VERSION = "314.0.8"  # Pyodide, Python 3.14.2
BASE = f"https://cdn.jsdelivr.net/pyodide/v{VERSION}/full/"
CORE = {  # name: (sha256, size in bytes)
    "pyodide.js": ("d4e1e0f06c29162eadf0c3f323c746884242b257d1faa94760442a4ac929e9a1", 18726),
    "pyodide.mjs": ("1bb8cc14f9405aaa7cd4e00c12edd0a8539de9cc026618d6ee5a9663f367dc70", 17758),
    "pyodide.asm.mjs": ("22514b8be6980e28a02c8b1d6387ce8dfe666fc4edf8d547cff5dce29ff4d972", 1250259),
    "pyodide.asm.wasm": ("e14d49ceca9b4a0e274ea918f3a898de2d3880b6e5573a6cfe1a2267ecc70329", 9597892),
    "python_stdlib.zip": ("2bd3394a145bfbbe5bbc9d9d6ab9136abbb986c6fef6c142b3a2962227aa5c28", 2545550),
    "pyodide-lock.json": ("5dc2fc119108bc148c7457dc86e7675b5c87e1cafd420b9c34c1eaef7b36c010", 119077),
}
# the sandbox's own files, shipped with the app (static/runcode/), served from the same path as Pyodide's
# (paths.static_dir(): the checkout's static/ or, installed, the package's own copy; a path from this file's
# folder only exists in a checkout, so Run failed in every installed app)
SANDBOX_DIR = paths.static_dir() / "runcode"
SANDBOX_FILES = {"sandbox.html", "sandbox.js", "worker.js"}
TYPES = {".js": "text/javascript", ".mjs": "text/javascript", ".wasm": "application/wasm", ".zip": "application/zip",
         ".json": "application/json", ".whl": "application/zip", ".html": "text/html; charset=utf-8",
         ".tar": "application/x-tar"}
TRIES = 3

_lock = threading.Lock()
_pkg_locks: dict[str, threading.Lock] = {}
_state = {"state": "", "progress": 0.0, "error": "", "step": ""}


def root() -> Path:
    base = os.environ.get("RB_PYODIDE_DIR", "").strip()
    return (Path(base).expanduser() if base else paths.user_data_dir() / "pyodide") / VERSION


def ready() -> bool:
    d = root()
    return all((d / n).is_file() and (d / n).stat().st_size == size for n, (_, size) in CORE.items())


def core_size_mb() -> int:
    return round(sum(s for _, s in CORE.values()) / (1 << 20))


def status() -> dict:
    st = dict(_state)
    if st["state"] != "installing":
        st["state"] = "ready" if ready() else (st["state"] if st["state"] == "error" else "missing")
    st.update(version=VERSION, size_mb=core_size_mb())
    return st


# ---------------------------------------------------------------- downloading, checked
def _fetch(url: str, dest: Path, sha256: str, size: int | None = None, on_bytes=None) -> None:
    """Download url to dest through dest.part, checking its sha256 (and size) before it takes dest's name.
    Retried a few times; a partial file is never left under the real name."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    # its own temporary name: two processes fetching the same file at once (two test servers sharing a cache,
    # two app instances) wrote into one .part and spoiled each other's download
    part = dest.with_name(f"{dest.name}.{os.getpid()}.{threading.get_ident()}.part")
    last: Exception | None = None
    from . import netgate
    netgate.check("the Python download")
    for attempt in range(TRIES):
        try:
            h = hashlib.sha256()
            n = 0
            req = urllib.request.Request(url, headers={"User-Agent": "research_brain pyodide setup"})
            # certifi's certificates (app/urlfetch.py): a new Windows PC's own store lacks some roots, and the
            # download failed with CERTIFICATE_VERIFY_FAILED there
            from .urlfetch import _tls_context
            with urllib.request.urlopen(req, timeout=60, context=_tls_context()) as r, open(part, "wb") as f:
                while True:
                    chunk = r.read(1 << 20)
                    if not chunk:
                        break
                    f.write(chunk)
                    h.update(chunk)
                    n += len(chunk)
                    if on_bytes:
                        on_bytes(len(chunk))
            if size is not None and n != size:
                raise ValueError(f"{dest.name}: got {n} bytes, expected {size}")
            if h.hexdigest() != sha256:
                raise ValueError(f"{dest.name} didn't download correctly (its checksum doesn't match)")
            from . import fsio as _fsio  # Windows: retried while a scanner or sync client holds the file
            _fsio.replace(part, dest)
            return
        except Exception as e:  # network trouble or a bad file: try again, then give up with the reason
            last = e
            part.unlink(missing_ok=True)
            if attempt + 1 < TRIES:
                time.sleep(0.5 * (attempt + 1))
    raise RuntimeError(str(last) if last else f"Couldn't download {dest.name}")


def install() -> dict:
    """Start fetching the core files in the background (no-op while it runs or once they're here)."""
    with _lock:
        if _state["state"] == "installing" or ready():
            return status()
        _state.update(state="installing", progress=0.0, error="", step="Downloading Python")
    threading.Thread(target=_install, daemon=True, name="rb-pyodide-install").start()
    return status()


def _install() -> None:
    try:
        d = root()
        total = sum(s for _, s in CORE.values())
        done = 0
        for name, (sha, size) in CORE.items():
            p = d / name
            if p.is_file() and p.stat().st_size == size and _sha(p) == sha:
                done += size
                continue

            def tick(n):
                nonlocal done
                done += n
                _state["progress"] = round(min(0.99, done / total), 3)
            _fetch(BASE + name, p, sha, size, tick)
        _state.update(state="ready", progress=1.0, error="", step="")
    except Exception as e:
        _state.update(state="error", error=str(e)[:300] or e.__class__.__name__, step="")


def _sha(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def remove() -> None:
    """Delete the downloaded Python (it is fetched again the next time code is run)."""
    import shutil
    if _state.get("state") == "installing":
        raise RuntimeError("It's still being set up; try again when that's done")
    shutil.rmtree(root(), ignore_errors=True)
    _state.update(state="", progress=0.0, error="", step="")


# ---------------------------------------------------------------- packages, on first import
def _lock_packages() -> dict[str, dict]:
    """file_name -> its entry in pyodide-lock.json (read from the checked core file)."""
    p = root() / "pyodide-lock.json"
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return {v["file_name"]: v for v in (data.get("packages") or {}).values() if v.get("file_name")}


_lock_cache: dict = {"mtime": None, "files": {}}


def lock_files() -> dict[str, dict]:
    p = root() / "pyodide-lock.json"
    try:
        m = p.stat().st_mtime_ns
    except OSError:
        return {}
    if _lock_cache["mtime"] != m:
        _lock_cache.update(mtime=m, files=_lock_packages())
    return _lock_cache["files"]


def file_for(name: str) -> Path | None:
    """The local file to serve for `name` (fetching a package the first time it's asked for), or None when the
    name isn't one of Pyodide's files. Raises RuntimeError when it can't be had (not set up, offline)."""
    if not name or "/" in name or "\\" in name or name.startswith("."):
        return None
    if name in SANDBOX_FILES:
        p = SANDBOX_DIR / name
        return p if p.is_file() else None
    if name in CORE:
        if not ready():
            raise RuntimeError("Python isn't set up yet")
        return root() / name
    entry = lock_files().get(name)
    if entry is None:
        return None
    p = root() / "packages" / name
    if p.is_file():
        return p
    with _lock:
        lk = _pkg_locks.setdefault(name, threading.Lock())
    with lk:  # one download per package, however many requests ask for it at once
        if not p.is_file():
            _fetch(BASE + name, p, entry["sha256"])
    return p


def content_type(name: str) -> str:
    return TYPES.get(Path(name).suffix.lower(), "application/octet-stream")


def sandbox_csp(origin: str) -> str:
    """The sandbox page's own policy: an opaque origin (sandbox allow-scripts), scripts and fetches only from
    Pyodide's files on this server, WebAssembly allowed, workers only from blob: URLs it makes, no network."""
    files = f"{origin}/api/pyodide/files/"
    return ("sandbox allow-scripts; default-src 'none'; "
            f"script-src {files} blob: 'wasm-unsafe-eval'; worker-src blob:; connect-src {files}; "
            "img-src data: blob:; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'; "
            "frame-ancestors 'self'")
