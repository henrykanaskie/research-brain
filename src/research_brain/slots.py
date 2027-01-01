"""Immutable side-by-side app slots and dependency-hashed Python runtimes.

Layout under `<data_dir>/app/` (separate from `<data_dir>/profiles/`):

    current.json                     atomic pointer: {"version", "deps_hash", "previous", "previous_deps_hash"}
    back.json                        only until the version current.json names has started once: the last one that did,
                                     {"version", "deps_hash", "instead_of"}. Going back is renaming it to current.json,
                                     which a full disk doesn't stop
    runtimes/env-<deps_hash>/        Python venv holding ONLY third-party dependencies (rebuilt only when deps change)
    versions/<version>/              immutable unpacked wheel (research_brain/ + research_brain-*.dist-info/)
    bin/shim.py                      tiny launcher that reads current.json and runs the active slot, or the one in back.json
                                     when that one stops at its first start

Updates NEVER overwrite a running directory:
1. Stage: unpack the verified wheel into `versions/<new>/`, build `runtimes/env-<new_hash>/` only if needed,
   and smoke-test it (smoke_check) while the current version keeps running.
2. Activate: write `back.json`, then atomically replace `current.json` (recording `previous`).
3. Restart: stop the old server and start the new slot (~2 s). If it doesn't answer, `back.json` becomes `current.json`
   (1 ms, zero network, zero reinstall) and the old slot is started. The restarter may be ended before that (the computer
   goes off): the shim does the same at the next start.
4. Cleanup: lazily remove slots and runtimes not referenced by `current` or `previous`.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import zipfile
from pathlib import Path

from . import __version__, fsio, paths

NO_WINDOW = 0x08000000 if os.name == "nt" else 0
_SAFE_VER = re.compile(r"^[0-9A-Za-z][0-9A-Za-z._+-]{0,63}$")
_SAFE_HASH = re.compile(r"^[0-9a-f]{8,64}$")


class SlotError(Exception):
    """Staging or activating an app slot failed (the currently running version was not touched)."""


class Cancelled(SlotError):
    """The owner cancelled the update while it was being staged."""


# Set to stop staging (app/updates.py cancel): the command that is running is ended and Cancelled is raised.
STOP = threading.Event()


def _run(cmd, *, timeout: float, cwd=None, env=None) -> subprocess.CompletedProcess:
    """subprocess.run for staging (no window, no stdin, text captured), which also ends when STOP is set: an
    install that hangs on a download can be cancelled instead of waited out for its 15 minutes."""
    if STOP.is_set():
        raise Cancelled("The update was cancelled.")
    proc = subprocess.Popen(cmd, cwd=cwd, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            text=True, encoding="utf-8", errors="replace", creationflags=NO_WINDOW)
    end = time.monotonic() + timeout
    while True:
        try:
            out, err = proc.communicate(timeout=0.3)
            return subprocess.CompletedProcess(cmd, proc.returncode, out, err)
        except subprocess.TimeoutExpired:
            stopped = STOP.is_set()
            if not stopped and time.monotonic() < end:
                continue
            proc.kill()
            proc.communicate()
            if stopped:
                raise Cancelled("The update was cancelled.") from None
            raise subprocess.TimeoutExpired(cmd, timeout) from None


# ---------------------------------------------------------------- paths
def app_dir() -> Path:
    return paths.user_data_dir() / "app"


def versions_dir() -> Path:
    return app_dir() / "versions"


def runtimes_dir() -> Path:
    return app_dir() / "runtimes"


def bin_dir() -> Path:
    return app_dir() / "bin"


def current_file() -> Path:
    return app_dir() / "current.json"


def back_file() -> Path:
    return app_dir() / "back.json"


def version_dir(version: str) -> Path:
    if not _SAFE_VER.fullmatch(version or ""):
        raise SlotError(f"Invalid version name: {version!r}")
    return versions_dir() / version


def runtime_dir(dhash: str) -> Path:
    if not _SAFE_HASH.fullmatch(dhash or ""):
        raise SlotError(f"Invalid runtime hash: {dhash!r}")
    return runtimes_dir() / f"env-{dhash}"


def runtime_python(dhash: str, *, gui: bool = False) -> Path:
    r = runtime_dir(dhash)
    if os.name == "nt":
        pyw = r / "Scripts" / "pythonw.exe"
        py = r / "Scripts" / "python.exe"
        return pyw if gui and pyw.is_file() else py
    return r / "bin" / "python"


def command() -> str:
    """The research-brain command, also when its folder is not in PATH (in a terminal opened before installing); "" for none."""
    own = Path.home() / ".local" / "bin" / ("research-brain.cmd" if os.name == "nt" else "research-brain")
    return shutil.which("research-brain") or (str(own) if is_slot_install() and own.is_file() else "")


def is_slot_install() -> bool:
    """True when this process is running from `<data_dir>/app/versions/<ver>/`."""
    if os.environ.get("RB_SLOT_INSTALL") == "1":
        return True
    try:
        vdir = versions_dir().resolve()
        paths.PKG_DIR.resolve().relative_to(vdir)
        return True
    except (OSError, ValueError):
        return False


# ---------------------------------------------------------------- pointer (current.json)
def _read(path: Path) -> dict | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        version_dir(data["version"]), runtime_dir(data["deps_hash"])
        return data
    except (OSError, ValueError, KeyError, TypeError, RecursionError, SlotError):
        return None


def read_current() -> dict | None:
    return _read(current_file())


def untried() -> dict | None:
    """The version to go back to while the current one has never started well, else None."""
    cur, back = read_current(), _read(back_file())
    if not cur or not back or back.get("instead_of") != cur["version"]:
        return None
    return back if version_dir(back["version"]).is_dir() and runtime_python(back["deps_hash"]).is_file() else None


def started_well() -> None:
    """The server of this version is up: it stays, whatever happens later. And the launcher in use is this version's."""
    cur = read_current()
    if not is_slot_install() or not cur or cur["version"] != __version__:
        return
    try:
        back_file().unlink(missing_ok=True)
        shim = bin_dir() / "shim.py"
        if shim.is_file() and shim.read_text(encoding="utf-8") != SHIM_SOURCE:
            write_shim()
    except OSError as e:
        print(f"[research_brain] couldn't tidy up after the update: {type(e).__name__}", file=sys.stderr)


def write_current(version: str, dhash: str, *, previous: str | None = None,
                  previous_deps_hash: str | None = None) -> dict:
    if not _SAFE_VER.fullmatch(version or "") or not _SAFE_HASH.fullmatch(dhash or ""):
        raise SlotError(f"Refused to write invalid slot pointer: {version!r} / {dhash!r}")
    state = {"version": version, "deps_hash": dhash}
    if previous and _SAFE_VER.fullmatch(previous):
        state["previous"] = previous
        if previous_deps_hash and _SAFE_HASH.fullmatch(previous_deps_hash):
            state["previous_deps_hash"] = previous_deps_hash
    paths.write_json_atomic(current_file(), state)
    return state


def activate(version: str, dhash: str) -> dict:
    """Atomically switch current.json to (version, dhash), keeping the prior slot as previous: the last one that started
    well, also when the one in between never did."""
    cur = read_current()
    good = untried() or cur
    if not good or good["version"] == version:
        back_file().unlink(missing_ok=True)
        same = cur if cur and cur["version"] == version else {}
        return write_current(version, dhash, previous=same.get("previous"), previous_deps_hash=same.get("previous_deps_hash"))
    paths.write_json_atomic(back_file(), {"version": good["version"], "deps_hash": good["deps_hash"], "instead_of": version})
    return write_current(version, dhash, previous=good["version"], previous_deps_hash=good["deps_hash"])


def rollback() -> dict | None:
    """Atomically flip current.json back to previous (1 ms, no network). Returns new current or None."""
    back = untried()
    if back:
        fsio.replace(back_file(), current_file())  # needs no room on the disk
        fsio.fsync_dir(app_dir())
        return {"version": back["version"], "deps_hash": back["deps_hash"]}
    cur = read_current()
    if not cur or not cur.get("previous"):
        return None
    prev = cur["previous"]
    prev_hash = cur.get("previous_deps_hash") or cur["deps_hash"]
    if not version_dir(prev).is_dir() or not runtime_python(prev_hash).is_file():
        return None
    return write_current(prev, prev_hash)


# ---------------------------------------------------------------- hashing & env
def deps_hash(constraints_path: Path | None, *, extras: tuple[str, ...] = ()) -> str:
    """12-char sha256 of normalized constraints.txt (plus sorted extras). Stable across whitespace/comments."""
    lines: list[str] = []
    if constraints_path and Path(constraints_path).is_file():
        for raw in Path(constraints_path).read_text(encoding="utf-8", errors="replace").splitlines():
            ln = raw.split("#", 1)[0].strip()
            if ln:
                lines.append(ln)
    lines.sort()
    payload = "\n".join(lines)
    if extras:
        payload += "\n--extras:" + ",".join(sorted(extras))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:12]


def slot_env(version: str, base_env: dict[str, str] | None = None) -> dict[str, str]:
    env = dict(os.environ if base_env is None else base_env)
    vpath = str(version_dir(version))
    existing = env.get("PYTHONPATH", "")
    # Put this slot's version first and strip any other version slot from PYTHONPATH
    vroot = str(versions_dir())
    kept = [p for p in existing.split(os.pathsep) if p and not p.startswith(vroot)]
    env["PYTHONPATH"] = os.pathsep.join([vpath, *kept])
    env["RB_SLOT_INSTALL"] = "1"
    return env


def slot_command(version: str, dhash: str, args: list[str], *, gui: bool = False) -> list[str]:
    return [str(runtime_python(dhash, gui=gui)), "-m", "research_brain.cli", *args]


# ---------------------------------------------------------------- staging
def _is_whole(folder: Path, wheel_path: Path) -> bool:
    """Whether every file of the wheel is in the folder as it is in the wheel."""
    try:
        with zipfile.ZipFile(wheel_path, "r") as zf:
            return all((folder / m.filename).read_bytes() == zf.read(m) for m in zf.infolist() if not m.is_dir())
    except (OSError, zipfile.BadZipFile):
        return False


def extract_wheel(wheel_path: Path, version: str) -> Path:
    """Unpack wheel_path into versions/<version>/ atomically, guarding against zip-slip. A folder that is there and is not
    as the wheel has it (a power cut, a disk fault) is replaced."""
    dest = version_dir(version)
    if dest.is_dir() and _is_whole(dest, wheel_path):
        for made in list(dest.rglob("__pycache__")):  # made here, and nothing says whether they are whole
            shutil.rmtree(made, ignore_errors=True)
        return dest
    versions_dir().mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix=f".{version}.", dir=str(versions_dir())))
    try:
        root = tmp.resolve()
        with zipfile.ZipFile(wheel_path, "r") as zf:
            for member in zf.infolist():
                if member.is_dir():
                    continue
                target = (root / member.filename).resolve()
                try:
                    target.relative_to(root)
                except ValueError as e:
                    raise SlotError(f"Unsafe path in wheel: {member.filename}") from e
                target.parent.mkdir(parents=True, exist_ok=True)
                with zf.open(member, "r") as src, open(target, "wb") as dst:
                    shutil.copyfileobj(src, dst)
                    dst.flush()
                    os.fsync(dst.fileno())  # on the disk before current.json names it
        if not (tmp / "research_brain" / "__init__.py").is_file():
            raise SlotError("Wheel does not contain the research_brain package.")
        if dest.exists():  # out of its name first, as cleanup_old does (which deletes what is left of it)
            gone = dest.with_name(f".{dest.name}.gone")
            shutil.rmtree(gone, ignore_errors=True)
            fsio.replace(dest, gone)
            shutil.rmtree(gone, ignore_errors=True)
        fsio.replace(tmp, dest)
        fsio.fsync_dir(dest.parent)
        return dest
    except Exception as e:
        shutil.rmtree(tmp, ignore_errors=True)
        if isinstance(e, SlotError):
            raise
        raise SlotError(f"Couldn't unpack update wheel: {e}") from e


def extract_requires_from_wheel(wheel_path: Path, *, embeddings: bool = False) -> list[str]:
    """Read third-party Requires-Dist lines from the wheel's METADATA (excluding unused extras)."""
    reqs: list[str] = []
    with zipfile.ZipFile(wheel_path, "r") as zf:
        meta_name = next((n for n in zf.namelist() if n.endswith(".dist-info/METADATA")), None)
        if not meta_name:
            return reqs
        text = zf.read(meta_name).decode("utf-8", errors="replace")
    for line in text.splitlines():
        if not line.startswith("Requires-Dist:"):
            continue
        spec = line.split(":", 1)[1].strip()
        if "; extra ==" in spec or ";extra==" in spec.replace(" ", ""):
            if embeddings and ("'embeddings'" in spec or '"embeddings"' in spec):
                reqs.append(spec.split(";", 1)[0].strip())
            continue
        reqs.append(spec)
    return reqs


def ensure_runtime(dhash: str, wheel_path: Path, constraints_path: Path | None = None, *,
                   uv_bin: str | None = None, uv_python: str = "3.12", embeddings: bool = False, offline: str = "") -> Path:
    """Ensure runtimes/env-<dhash>/ exists with all third-party deps installed. Reuses existing env in 0 ms.
    offline: why nothing may be downloaded; a new env is then refused with it."""
    rdir = runtime_dir(dhash)
    py = runtime_python(dhash)
    if py.is_file():
        return rdir
    if offline:
        raise SlotError(offline)
    runtimes_dir().mkdir(parents=True, exist_ok=True)
    reqs = extract_requires_from_wheel(wheel_path, embeddings=embeddings)
    tmp = Path(tempfile.mkdtemp(prefix=f".env-{dhash}.", dir=str(runtimes_dir())))
    try:
        req_file = tmp / "_reqs.txt"
        req_file.write_text("\n".join(reqs) + "\n", encoding="utf-8")
        cons_args: list[str] = []
        cons_cwd: str | None = None
        if constraints_path and Path(constraints_path).is_file():
            # Copy into tmp so spaces in parent paths never trip uv -c
            shutil.copyfile(constraints_path, tmp / "_constraints.txt")
            cons_args = ["-c", "_constraints.txt"]
            cons_cwd = str(tmp)
        if uv_bin:
            r = _run([uv_bin, "venv", "--python", uv_python, str(tmp / "venv")], timeout=300)
            if r.returncode != 0:
                raise SlotError(f"Couldn't create Python runtime: {(r.stderr or r.stdout)[-400:]}")
            venv_dir = tmp / "venv"
            vpy = venv_dir / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
            if reqs:
                cmd = [uv_bin, "pip", "install", "--python", str(vpy), "--compile-bytecode",
                       "-r", str(req_file), *cons_args]
                r = _run(cmd, cwd=cons_cwd, timeout=900)
                if r.returncode != 0:
                    raise SlotError(f"Couldn't install dependencies: {(r.stderr or r.stdout)[-400:]}")
        else:
            venv_dir = tmp / "venv"
            r = _run([sys.executable, "-m", "venv", str(venv_dir)], timeout=180)
            if r.returncode != 0:
                raise SlotError(f"Couldn't create Python runtime: {(r.stderr or r.stdout)[-400:]}")
            vpy = venv_dir / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
            if reqs:
                cmd = [str(vpy), "-m", "pip", "install", "-q", "-r", str(req_file), *cons_args]
                r = _run(cmd, cwd=cons_cwd, timeout=900)
                if r.returncode != 0:
                    raise SlotError(f"Couldn't install dependencies: {(r.stderr or r.stdout)[-400:]}")
        if rdir.exists():
            shutil.rmtree(rdir, ignore_errors=True)
        fsio.replace(venv_dir, rdir)
        if hasattr(os, "sync"):  # on the disk before current.json names it
            os.sync()
        return rdir
    except subprocess.TimeoutExpired as e:
        raise SlotError("Installing dependencies timed out. Check your internet connection and try again.") from e
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


# Compiled here, all of it, and read back: on a full disk Python can leave a cut compiled file under its right name, and the
# version doesn't start again until it is deleted. A slot in use writes none (app/cli.py main).
COMPILE = """import compileall, marshal, pathlib, sys
done = compileall.compile_dir(sys.argv[1], quiet=1)
for f in pathlib.Path(sys.argv[1]).rglob("*.pyc"):
    marshal.loads(f.read_bytes()[16:])
sys.exit(not done)"""


def smoke_check(version: str, dhash: str, timeout: float = 180.0) -> None:
    """Compile the staged slot, and verify that it prints its version and its server loads, before anything running is stopped. The server opens a
    library as it loads: here an empty one that is deleted afterwards, never yours."""
    empty = tempfile.mkdtemp(prefix="rb_check_")
    env = {**slot_env(version), "RB_DATA_DIR": empty, "RB_VAULT": os.path.join(empty, "library"), "RB_OFFLINE": "1"}
    for k in ("RB_PROFILE", "RB_DOCUMENTS_DIR", "RB_PORT", "RB_RESTART_FILE"):
        env.pop(k, None)
    py = str(runtime_python(dhash))
    try:
        for cmd, said in (([py, "-c", COMPILE, str(version_dir(version) / "research_brain")], ""),
                          (slot_command(version, dhash, ["--version"]), version), ([py, "-c", "import research_brain.server"], "")):
            r = _run(cmd, cwd=empty, env=env, timeout=timeout)
            out = (r.stdout or "") + (r.stderr or "")
            ok = r.returncode == 0 and said in out
            if not ok:
                break
    except (OSError, subprocess.SubprocessError) as e:
        raise SlotError(f"Couldn't run {version} to verify it: {e}") from e
    finally:
        fsio.remove_tree(empty)
    if not ok:
        lines = out.strip().splitlines() or [f"exit code {r.returncode}"]
        tail = next((ln for ln in lines if "No space left on device" in ln), lines[-1])
        raise SlotError(f"{version} failed its startup check, so nothing was changed: {tail[:300]}")


def stage_update(wheel_path: Path, version: str, constraints_path: Path | None = None, *,
                 uv_bin: str | None = None, uv_python: str = "3.12", embeddings: bool = False, offline: str = "") -> dict:
    """Stage (unpack + ensure runtime + smoke-test) a verified release while the current app stays running.
    Returns {"version", "deps_hash"}. On failure, cleans up the staged slot and raises SlotError."""
    cur = read_current()
    extras = ("embeddings",) if embeddings else ()
    if constraints_path and Path(constraints_path).is_file():
        dhash = deps_hash(constraints_path, extras=extras)
    elif cur and cur.get("deps_hash"):
        dhash = cur["deps_hash"]
    else:
        dhash = deps_hash(None, extras=extras)
    already_had_version = version_dir(version).is_dir()
    try:
        extract_wheel(wheel_path, version)
        ensure_runtime(dhash, wheel_path, constraints_path, uv_bin=uv_bin, uv_python=uv_python, embeddings=embeddings, offline=offline)
        try:
            smoke_check(version, dhash)
        except Cancelled:
            raise
        except SlotError as e:
            if not already_had_version:
                raise
            # its files are whole now, so what may still be damaged is the packages it uses
            raise SlotError(f"{e}. If installing it again says the same, delete the folder {runtime_dir(dhash)} and install once "
                            "more: the packages in it are then downloaded again.") from e
    except BaseException:
        if not already_had_version:
            shutil.rmtree(version_dir(version), ignore_errors=True)
        raise
    return {"version": version, "deps_hash": dhash}


def install(wheel: str, constraints: str, uv_bin: str, uv_python: str, embeddings: bool) -> Path:
    """For install.sh and install.ps1, which run this from the wheel itself: stage it and make it the current version. Returns the
    launcher, or stops with why it could not."""
    from . import diskspace
    try:
        staged = stage_update(Path(wheel), __version__, Path(constraints) if constraints else None, uv_bin=uv_bin or None,
                              uv_python=uv_python, embeddings=embeddings)
        activate(staged["version"], staged["deps_hash"])
        shim = write_shim()
    except (SlotError, OSError) as e:
        why = str(e)
        if diskspace.is_disk_full(e):
            why = f"The disk is full: research brain needs about 600 MB, and {diskspace.human(diskspace.free_bytes(app_dir()) or 0)} is free."
        sys.exit(f"research brain is not installed. {why}\nNothing of yours was changed. Once that is put right, run this installer again.")
    cleanup_old()
    return Path(os.path.abspath(shim))


# ---------------------------------------------------------------- cleanup & shim
def cleanup_old() -> None:
    """Lazily remove version slots and runtimes not referenced by current or previous. Never raises."""
    cur = read_current()
    if not cur:
        return
    keep_vers = {cur.get("version"), cur.get("previous")} - {None, ""}
    keep_envs = {f"env-{cur.get('deps_hash')}", f"env-{cur.get('previous_deps_hash')}"} - {"env-None", "env-"}
    for folder, keep in ((versions_dir(), keep_vers), (runtimes_dir(), keep_envs)):
        for entry in list(folder.iterdir()) if folder.is_dir() else ():
            if entry.name in keep:
                continue
            gone = entry
            if not entry.name.startswith("."):  # out of its name first: closed in the middle of this, the app would take
                gone = entry.with_name(f".{entry.name}.gone")  # what is left for a whole one (extract_wheel, ensure_runtime)
                try:
                    fsio.replace(entry, gone, attempts=3)
                except OSError:  # in use (Windows): the next start tries again
                    continue
            shutil.rmtree(gone, ignore_errors=True)


SHIM_SOURCE = '''#!/usr/bin/env python3
"""Launcher shim for research brain's side-by-side slot install."""
import json
import os
import signal
import subprocess
import sys
from pathlib import Path


def _app_dir() -> Path:
    """The install that RB_DATA_DIR names, else the one this file is in. When that is not in the usual folder, the program is told
    so: the installer alone may have been given RB_DATA_DIR."""
    env = os.environ.get("RB_DATA_DIR", "").strip()
    if env:
        return Path(env).expanduser() / "app"
    app, home = Path(os.path.abspath(__file__)).parent.parent, Path.home()
    if sys.platform == "darwin":
        usual = home / "Library" / "Application Support"
    elif os.name == "nt":
        usual = Path(os.environ.get("APPDATA") or str(home / "AppData" / "Roaming"))
    else:
        usual = Path(os.environ.get("XDG_DATA_HOME", "").strip() or str(home / ".local" / "share"))
    if os.path.realpath(app) != os.path.realpath(usual / "research_brain" / "app"):
        os.environ["RB_DATA_DIR"] = str(app.parent)
    return app


def _read(path):
    try:
        d = json.loads(path.read_text(encoding="utf-8"))
        return d if isinstance(d["version"], str) and isinstance(d["deps_hash"], str) else None
    except (OSError, ValueError, KeyError, TypeError):
        return None


def _say(text):
    if sys.stderr is not None:
        print(text, file=sys.stderr)
    elif os.name == "nt":
        import ctypes
        ctypes.windll.user32.MessageBoxW(None, text, "research brain", 0x10)


# ended by somebody (Ctrl+C, the computer shutting down), or 3: the library can't be opened, or another person's research brain has the
# port, which no other version could change
NOT_ITS_FAULT = {0, 3, 0xC000013A} | {c for s in (1, 2, 9, 15) for c in (-s, 128 + s, 256 - s)}


def _first_start(cmd, env) -> int:
    """The start of a version that never started well, watched."""
    child = None

    def pass_on(sig, _frame):
        if child is not None and sig != signal.SIGINT:  # (Ctrl+C reaches it too)
            child.send_signal(sig)
    for s in (signal.SIGINT, signal.SIGTERM):
        signal.signal(s, pass_on)
    child = subprocess.Popen(cmd, env=env)
    code = child.wait()
    for s in (signal.SIGINT, signal.SIGTERM):
        signal.signal(s, signal.SIG_DFL)
    return code


def main() -> int:
    app = _app_dir()
    cur, back = _read(app / "current.json"), _read(app / "back.json")
    if cur is None and back is None:
        _say("research brain can't tell which of its versions to start: %s is damaged or missing. Your library is not in it. Run "
             "the installer again: it puts this right and leaves your library as it is." % (app / "current.json"))
        return 1
    if cur is None:
        return _run(app, back)
    args = sys.argv[1:]
    starts = not args or args[0] in ("serve", "open") or (args[0].startswith("--") and args[0] not in ("--version", "--help"))
    if not starts or back is None or back.get("instead_of") != cur["version"]:
        return _run(app, cur)
    code = _run(app, cur, first=True)
    if code in NOT_ITS_FAULT or (code == 2 and sys.stderr is not None and sys.stderr.isatty()):  # 2: a typing mistake
        return code
    if _read(app / "current.json") == cur:
        if _read(app / "back.json") != back or not (app / "versions" / back["version"]).is_dir():
            return code  # it did start, and stopped later
        try:  # with the retries for Windows, where a scanner can hold the file: that version's own, which ran well
            sys.dont_write_bytecode = True
            sys.path.insert(0, str(app / "versions" / back["version"]))
            from research_brain import fsio
            fsio.replace(app / "back.json", app / "current.json")
        except (OSError, ImportError, SyntaxError) as e:
            _say("research brain %s did not start, and going back to %s failed: %s" % (cur["version"], back["version"], e))
            return code
        _say("research brain %s did not start, so it goes back to %s." % (cur["version"], back["version"]))
    now = _read(app / "current.json")  # (the updater, or its window, may have gone back already)
    return _run(app, now) if now and now["version"] != cur["version"] else code


def _run(app, cur, first=False) -> int:
    ver, dhash = cur["version"], cur["deps_hash"]
    vdir = app / "versions" / ver
    rdir = app / "runtimes" / f"env-{dhash}"
    gui = os.name == "nt" and len(sys.argv) > 1 and sys.argv[1] == "open" and Path(sys.executable).name.lower() == "pythonw.exe"
    py = (rdir / "Scripts" / ("pythonw.exe" if gui else "python.exe")) if os.name == "nt" else (rdir / "bin" / "python")
    env = dict(os.environ)
    vroot = str(app / "versions")
    kept = [p for p in env.get("PYTHONPATH", "").split(os.pathsep) if p and not p.startswith(vroot)]
    env["PYTHONPATH"] = os.pathsep.join([str(vdir), *kept])
    env["RB_SLOT_INSTALL"] = "1"
    cmd = [str(py), "-m", "research_brain.cli", *sys.argv[1:]]
    try:
        if first:
            return _first_start(cmd, env)
        if os.name != "nt":
            os.execve(str(py), cmd, env)
        return subprocess.call(cmd, env=env)
    except OSError as e:
        _say("research brain %s can't be started: %s. Run the installer again: it puts this right and leaves your library as "
             "it is." % (ver, e))
        return 1


if __name__ == "__main__":
    sys.exit(main())
'''


def write_shim() -> Path:
    """Write the launcher shim at `<data_dir>/app/bin/shim.py`."""
    bdir = bin_dir()
    bdir.mkdir(parents=True, exist_ok=True)
    shim = bdir / "shim.py"
    fsio.write_atomic(shim, SHIM_SOURCE)
    try:
        shim.chmod(0o755)
    except OSError:
        pass
    return shim
