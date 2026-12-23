"""Is there a newer research_brain, and how do I install it?

Releases are published by `.github/workflows/release.yml` when a vX.Y.Z tag is pushed: a wheel, the
install scripts, constraints.txt, the browser extension as a zip, and `latest.json`:

    {"version": "0.7.0", "wheel": "research_brain-0.7.0-py3-none-any.whl", "notes": "...", "published": "...",
     "sha256": {"research_brain-0.7.0-py3-none-any.whl": "...", "constraints.txt": "...", ...}}

and `latest.json.sig`, the Ed25519 signature of latest.json's bytes (scripts/sign_release.py; the key is a secret of
the repository). Nothing is installed unless that signature is by a key in app/update_keys.py and the wheel and
constraints.txt have the SHA-256 latest.json gives them: signed_info, refusal, check_hash, prepare below. A source
nobody signed (a folder of files you built) is refused unless allow_unsigned() was turned on. SECURITY.md, "Updates".

The app looks for that file in its *update source*, in this order:

1. RB_UPDATE_SOURCE, or the "update_source" setting: a folder (a shared drive, OneDrive, Box, a network
   share: anything synced to disk) holding latest.json and the wheels, or an https URL of a latest.json.
2. Otherwise the GitHub repository's latest release. The repository is public, so anyone can read
   `releases/latest/download/latest.json` with no account; a GITHUB_TOKEN (or `gh` signed in) is only
   a fallback, through the API.

The app asks each time it's opened, and about every hour while it stays open (what it heard is kept in the data
folder; GET /api/update, app/updates_api.py), and shows "Update" in the top bar when there's a newer version. A check
that failed (no internet) is tried again within minutes and never forgets a release already heard of.
RB_UPDATE_CHECK=0 turns it off.

Installing from the app (POST /api/update/install): the wheel and constraints.txt are downloaded first,
into the data folder's `update/`, and the new version is unpacked into a folder of its own beside this one (app/slots.py)
and started once as a check: one that can't be installed or doesn't start is found out while this one still runs. Then
app/update_run.py is started on its own and research brain stops. It waits for research brain's processes to end, starts
the new version, and goes back to the one it had when the new one doesn't answer.
While it runs, `update/updating.json` exists (with the installer's process: one that died, with the computer
switched off in the middle, say, is seen to have died and blocks nothing), and `research-brain open` (app/launcher.py) waits for it
instead of starting another copy. The next start reads how it went (`last_result`).
`research-brain update` does the same from a terminal. A source checkout is told to `git pull` instead.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import threading
from pathlib import Path

import requests

from . import __version__, paths

REPO = "henrykanaskie/research-brain"
CHECK_EVERY = dt.timedelta(minutes=50)  # while it stays open (static/updates.js asks every hour)
OPEN_EVERY = dt.timedelta(minutes=1)    # each time it's opened, but not for every reload of the page
RETRY_EVERY = dt.timedelta(minutes=2)   # after a check that failed
_VER = re.compile(r"^v?(\d+)\.(\d+)\.(\d+)(?:[.-]?(?:post|rc|a|b|dev)?\d*)?\Z")  # \Z: no trailing newline


def parse(v: str) -> tuple[int, int, int] | None:
    m = _VER.match(v or "")  # exactly a version: it goes into download URLs and the installer's job
    return tuple(int(x) for x in m.groups()) if m else None


def newer(latest: str, current: str = __version__) -> bool:
    a, b = parse(latest), parse(current)
    return bool(a and b and a > b)


def enabled() -> bool:
    if os.environ.get("RB_UPDATE_CHECK", "").strip() == "0":
        return False
    from . import netgate
    if not netgate.allowed():  # Offline is on (Settings): no update check leaves this computer
        return False
    return os.environ.get("RB_METADATA", "").strip() != "0"  # the test suite and offline use


def source() -> str:
    env = os.environ.get("RB_UPDATE_SOURCE", "").strip()
    if env:
        return env
    v = paths.load_settings().get("update_source")
    return v.strip() if isinstance(v, str) else ""


def set_source(value: str | None) -> str:
    value = (value or "").strip()
    if value and not value.startswith("https://"):
        p = Path(value).expanduser()
        if not p.exists():
            raise ValueError(f"{p} doesn't exist. Use the folder that holds latest.json, or an https URL.")
        value = str(p.resolve())
    paths.save_settings({"update_source": value or None})
    return value


def _cache_path() -> Path:
    return paths.user_data_dir() / "update-check.json"


# ---------------------------------------------------------------- is it ours? (signature and hashes)
SIG_SUFFIX = ".sig"  # latest.json.sig, beside latest.json: scripts/sign_release.py writes both
ALLOW_UNSIGNED = ("To install it anyway, set RB_ALLOW_UNSIGNED_UPDATES=1 or run "
                  "`research-brain update --allow-unsigned on`: only for a folder or address you run yourself.")


def allow_unsigned() -> bool:
    """The override, off unless someone turned it on: a release with no signature this version accepts may be
    installed. RB_ALLOW_UNSIGNED_UPDATES=1, or "allow_unsigned_updates": true in settings.json. It never allows
    a latest.json that was changed after it was signed, or a file that doesn't match its signed hash."""
    env = os.environ.get("RB_ALLOW_UNSIGNED_UPDATES", "").strip()
    if env:
        return env == "1"
    return paths.load_settings().get("allow_unsigned_updates") is True


def set_allow_unsigned(on: bool) -> None:
    paths.save_settings({"allow_unsigned_updates": True if on else None})


def accepted_keys() -> tuple[bytes, ...]:
    from .update_keys import KEYS
    out = []
    for k in KEYS:
        try:
            b = bytes.fromhex(k)
        except (TypeError, ValueError):
            continue
        if len(b) == 32:
            out.append(b)
    return tuple(out)


def read_signature(path: Path) -> str | None:
    """The text of a signature file, None when there is none."""
    try:
        return Path(path).read_text(encoding="ascii", errors="replace")
    except (FileNotFoundError, NotADirectoryError, IsADirectoryError):
        return None


def signed_info(raw: bytes, sig: str | None) -> dict:
    """latest.json's bytes as a dict, with whether they are signed by a key this version accepts:

        "signed": True       a line of sig is a valid signature of exactly these bytes by one of accepted_keys()
        "signed": False      and "unsigned": why. "tampered": True when it names a key this version accepts but
                             the signature is not of these bytes (never installed, whatever allow_unsigned() says)

    sig: the text of latest.json.sig (lines of "<public key hex> <signature hex>"), or None when there is none.
    Raises ValueError when raw isn't a JSON object."""
    info = json.loads(raw.decode("utf-8"))
    if not isinstance(info, dict):
        raise ValueError("latest.json isn't an object")
    for k in ("signed", "unsigned", "tampered"):  # ours to say, not the file's
        info.pop(k, None)
    if not isinstance(info.get("sha256"), dict):
        info.pop("sha256", None)
    info["signed"] = False
    if not (sig or "").strip():
        info["unsigned"] = "This release isn't signed (there is no latest.json.sig beside its latest.json)."
        return info
    from . import ed25519
    keys = accepted_keys()
    known = False
    for line in sig.splitlines()[:16]:
        parts = line.split()
        try:
            pub, signature = bytes.fromhex(parts[0]), bytes.fromhex(parts[1])
        except (IndexError, ValueError):
            continue
        if len(parts) != 2 or pub not in keys:
            continue
        known = True
        if ed25519.verify(pub, raw, signature):
            info["signed"] = True
            return info
    if known:
        info.update(tampered=True, unsigned="This release's latest.json doesn't match its signature: it was changed after it "
                                            "was signed, or is damaged. Nothing was installed.")
    else:
        info["unsigned"] = ("This release is signed with a key this version of research brain doesn't accept, so it can't "
                            "tell it was published by the project.")
    return info


def refusal(info: dict) -> str:
    """"" when this release may be installed, else why not, in words for the person."""
    if info.get("signed") is True:
        return ""
    why = info.get("unsigned") or "This release isn't signed."
    if info.get("tampered"):
        return why
    return "" if allow_unsigned() else f"{why} {ALLOW_UNSIGNED}"


def sha256_of(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def check_hash(path: Path, info: dict, name: str) -> None:
    """path must be the file latest.json calls name: the same SHA-256. Raises UpdateError when it isn't, or when a
    signed latest.json doesn't list it. An unsigned release that was allowed is checked when it lists the file."""
    want = (info.get("sha256") or {}).get(name)
    if not isinstance(want, str) or not re.fullmatch(r"[0-9a-fA-F]{64}", want):
        if info.get("signed") is True:
            raise UpdateError(f"The signed latest.json has no hash for {name}, so it can't be checked. Nothing was installed.")
        return
    if sha256_of(path) != want.lower():
        raise UpdateError(f"{name} doesn't match the hash in latest.json: it is damaged or was changed. Nothing was installed.")


def _from_folder(folder: Path) -> dict | None:
    lj = folder / "latest.json" if folder.is_dir() else folder
    if not lj.is_file():
        return None
    info = signed_info(lj.read_bytes(), read_signature(lj.with_name(lj.name + SIG_SUFFIX)))
    wheel = info.get("wheel") or ""
    if wheel and not re.match(r"^[a-z]+://", wheel):
        info["wheel"] = str((lj.parent / wheel).resolve())
    info["source"] = str(lj.parent)
    return info


def _github_token() -> str:
    tok = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN") or ""
    if tok or not shutil.which("gh"):
        return tok
    try:
        out = subprocess.run(["gh", "auth", "token"], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=5,
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        return out.stdout.strip() if out.returncode == 0 else ""
    except (OSError, subprocess.SubprocessError):
        return ""


LATEST_URL = f"https://github.com/{REPO}/releases/latest/download/latest.json"


def release_file(version: str, name: str) -> str:
    """A file attached to the vX.Y.Z GitHub release (public: no account needed)."""
    return f"https://github.com/{REPO}/releases/download/v{version}/{name}"


def _get_signed(url: str) -> dict | None:
    """The latest.json at url with its latest.json.sig, as signed_info(). None when it isn't there."""
    r = requests.get(url, timeout=6)  # follows GitHub's redirect to the file itself
    if r.status_code != 200:
        return None
    s = requests.get(url + SIG_SUFFIX, timeout=6)
    return signed_info(r.content, s.text if s.status_code == 200 else None)


def _from_github(version: str = "") -> dict | None:
    """The newest release's latest.json, or (version) the one of that release."""
    info = _get_signed(release_file(version, "latest.json") if version else LATEST_URL)
    if info is not None:
        v = str(info.get("version") or "")
        if version and v != version:
            return None
        if parse(v):
            if info.get("wheel") and "://" not in info["wheel"]:
                info["wheel"] = release_file(v, info["wheel"])
            info.update(constraints=release_file(v, "constraints.txt"), source="github",
                        url=f"https://github.com/{REPO}/releases/tag/v{v}")
            return info
    return None if version else _from_github_api()


def _from_github_api() -> dict | None:
    tok = _github_token()
    if not tok:
        return None  # a private repo answers 404 without one: don't bother asking
    h = {"Accept": "application/vnd.github+json", "Authorization": f"Bearer {tok}", "X-GitHub-Api-Version": "2022-11-28"}
    r = requests.get(f"https://api.github.com/repos/{REPO}/releases/latest", headers=h, timeout=6)
    if r.status_code != 200:
        return None
    rel = r.json()
    wheel = next((a for a in rel.get("assets") or [] if a.get("name", "").endswith(".whl")), None)
    return {"version": (rel.get("tag_name") or "").lstrip("v"), "notes": rel.get("body") or "",
            "published": rel.get("published_at") or "", "url": rel.get("html_url") or "",
            # the API's asset URL needs the token, so the installer uses the tag instead
            "wheel": "", "tag": rel.get("tag_name") or "", "has_wheel": bool(wheel), "source": "github",
            "signed": False, "unsigned": "This release's signed latest.json couldn't be read, so it can't be checked."}


def fetch() -> dict | None:
    """The newest release's latest.json from the update source, or None. Raises nothing."""
    src = source()
    try:
        if src.startswith("https://") or not src:  # over the internet (a folder on this computer is not)
            from . import netgate
            if not netgate.allowed():  # Offline is on
                return None
        if src.startswith("https://"):
            info = _get_signed(src)
            if info is None:
                return None
            base = src.rsplit("/", 1)[0]
            if info.get("wheel") and "://" not in info["wheel"]:
                info["wheel"] = f"{base}/{info['wheel']}"
            info["constraints"] = f"{base}/constraints.txt"
            info["source"] = src
            return info
        if src:
            return _from_folder(Path(src).expanduser())
        return _from_github()
    except (OSError, ValueError, AttributeError, requests.RequestException):
        return None


def fetch_version(version: str) -> dict | None:
    """The signed latest.json of one version (`research-brain update --to`, and the wheel kept to go back to): the
    update source's when that is the version it holds, else the GitHub release's. None when there is none: releases
    up to 2.8.9 weren't signed. Raises nothing."""
    version = (version or "").lstrip("v")
    if not parse(version):
        return None
    try:
        if source():
            info = fetch()
            if info and str(info.get("version")) == version:
                return info
        from . import netgate
        if not netgate.allowed():
            return None
        return _from_github(version)
    except (OSError, ValueError, AttributeError, requests.RequestException):
        return None


_asking = threading.Lock()


def check(force: bool = False, opened: bool = False) -> dict:
    """{"current", "latest", "newer", "notes", "url", "source", "checked", "failed", "command"}. Asks the update source
    when what's kept is old (see CHECK_EVERY; opened: the app was just opened, OPEN_EVERY) or force. A check that fails
    answers with the release last heard of, and "failed"; "checked" is the last one that worked."""
    out = {"current": __version__, "latest": None, "newer": False, "notes": "", "url": "", "source": source() or "github",
           "checked": None, "failed": False, "command": "research-brain update", "enabled": enabled()}
    if not enabled():
        return out
    kept = _kept(out["source"])
    if not force and not _due(kept, opened):
        return _merge(out, kept)
    # one at a time: a page that's only waiting (an update installing) is answered from what's kept meanwhile
    if not _asking.acquire(blocking=force):
        return _merge(out, kept)
    try:
        return _merge(out, _keep(out["source"], fetch()))
    finally:
        _asking.release()


def _when(iso) -> dt.datetime | None:
    try:
        t = dt.datetime.fromisoformat(iso)
        return t if t.tzinfo else t.replace(tzinfo=dt.timezone.utc)
    except (TypeError, ValueError):
        return None


def _kept(src: str) -> dict:
    """What the last checks of this source heard: {"checked", "info"}, and "tried" when one has failed since."""
    try:
        k = json.loads(_cache_path().read_text(encoding="utf-8"))
        if k.get("source") != src:
            return {}
    except (OSError, ValueError, AttributeError):
        return {}
    if not isinstance(k.get("info"), dict):  # versions before 1.0.69 kept a failed check as if it had worked
        k.update(info=None, tried=k.get("tried") or k.get("checked"), checked=None)
    return k


def _due(kept: dict, opened: bool) -> bool:
    now = dt.datetime.now(dt.timezone.utc)

    def within(iso, limit: dt.timedelta) -> bool:  # (a time in the future is a clock that was wrong)
        t = _when(iso)
        return t is not None and dt.timedelta(0) <= now - t < limit
    every = OPEN_EVERY if opened else CHECK_EVERY
    if kept.get("tried"):
        return not within(kept["tried"], min(every, RETRY_EVERY))
    return not within(kept.get("checked"), every)


def _keep(src: str, info: dict | None) -> dict:
    stamp = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
    if info and parse(str(info.get("version", ""))):
        kept = {"checked": stamp, "source": src, "info": info}
    else:
        old = _kept(src)
        kept = {"checked": old.get("checked"), "source": src, "info": old.get("info"), "tried": stamp}
    try:
        paths.write_json_atomic(_cache_path(), kept)
    except OSError:
        pass
    return kept


def _merge(out: dict, kept: dict) -> dict:
    info = kept.get("info")
    out.update(checked=kept.get("checked"), failed=bool(kept.get("tried")))
    if info and parse(str(info.get("version", ""))):
        out.update(latest=info["version"], newer=newer(info["version"]), notes=(info.get("notes") or "")[:2000],
                   url=info.get("url") or "", published=info.get("published") or "")
        if out["newer"] and refusal(info):  # shown instead of Update now (app/updates_api.py); nothing is installed
            out["refused"] = refusal(info)
    return out


# ---------------------------------------------------------------- installing (immutable side-by-side slots)
def how_installed() -> str:
    """"slot" (side-by-side version slots under <data_dir>/app/), "checkout", or "legacy"."""
    from . import slots
    if slots.is_slot_install():
        return "slot"
    root = paths.app_root()
    if (root / ".git").exists() and (root / "pyproject.toml").exists():
        return "checkout"
    return "legacy"


def uv_python() -> str:
    """The Python uv creates runtimes with. On an Arm Windows PC it's the Intel/AMD one, which Windows 11 runs
    as it is: some of what research brain needs has no Windows-on-Arm build, and compiling it there fails."""
    if _windows() and _machine_arch() == "ARM64":
        return "cpython-3.12-windows-x86_64-none"
    return "3.12"


def _machine_arch() -> str:
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Control\Session Manager\Environment") as k:
            return str(winreg.QueryValueEx(k, "PROCESSOR_ARCHITECTURE")[0]).upper()
    except (ImportError, OSError):
        return ""


def _has_embeddings() -> bool:
    try:
        import importlib.util
        return importlib.util.find_spec("sentence_transformers") is not None
    except (ImportError, ValueError):
        return False


# ---------------------------------------------------------------- installing from the app
class UpdateError(Exception):
    """Something a person can act on: no internet, a broken download, or a failed startup check."""


STALE = dt.timedelta(minutes=5)  # a slot restart takes ~2 s; anything older than 5 min has died


def update_dir() -> Path:
    return paths.user_data_dir() / "update"


def _marker() -> Path:
    return update_dir() / "updating.json"


def in_progress() -> dict | None:
    """{"from", "to", "started"} while an update restart is running, else None."""
    try:
        m = json.loads(_marker().read_text(encoding="utf-8"))
        started = dt.datetime.fromisoformat(m["started"])
    except (OSError, ValueError, KeyError, TypeError):
        return None
    if dt.datetime.now(dt.timezone.utc) - started > STALE:
        return None
    pid = m.get("pid")
    if isinstance(pid, int) and pid > 0:
        return m if _is_installer(pid, started) else None
    if pid is None and m.get("starting"):
        return m if dt.datetime.now(dt.timezone.utc) - started < dt.timedelta(seconds=30) else None
    return None


def _is_installer(pid: int, started: dt.datetime) -> bool:
    """Is the restarter that wrote the marker still running (and not a reused PID)?"""
    if not _alive(pid):
        return False
    if os.name == "nt":
        born = _born(pid)
        return born is None or abs((born - started).total_seconds()) < 300
    try:
        out = subprocess.run(["ps", "-o", "command=", "-p", str(pid)], capture_output=True, text=True, errors="replace", timeout=5).stdout
        return "update_run" in out or not out
    except (OSError, subprocess.SubprocessError):
        return True


def _born(pid: int) -> dt.datetime | None:
    import ctypes
    k = ctypes.windll.kernel32
    k.OpenProcess.restype = ctypes.c_void_p
    h = k.OpenProcess(0x1000, False, pid)
    if not h:
        return None
    try:
        t = [ctypes.c_ulonglong() for _ in range(4)]
        if not k.GetProcessTimes(ctypes.c_void_p(h), *(ctypes.byref(x) for x in t)):
            return None
        return dt.datetime(1601, 1, 1, tzinfo=dt.timezone.utc) + dt.timedelta(microseconds=t[0].value // 10)
    finally:
        k.CloseHandle(ctypes.c_void_p(h))


def wait_while_updating(limit: float = STALE.total_seconds()) -> bool:
    """Block while an update restarts the server. True if one was running."""
    import time
    t0, waited = time.monotonic(), False
    while in_progress() and time.monotonic() - t0 < limit:
        waited = True
        time.sleep(0.25)
    return waited


def last_result() -> dict | None:
    """How the last update from the app went, once it has finished: {"ok", "from", "to", "error"?, "log"?}.
    None when there's nothing to tell (no update, still running, or already acknowledged)."""
    d = update_dir()
    try:
        pend = json.loads((d / "pending.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if in_progress():
        return None
    try:
        code = int((d / "exit-code").read_text(encoding="utf-8").strip() or "1")
    except (OSError, ValueError):
        code = None
    ok = code == 0 and __version__ == pend.get("to")
    out = {"ok": ok, "from": pend.get("from"), "to": pend.get("to"), "version": __version__}
    if not ok:
        try:
            tail = (d / "update.log").read_text(encoding="utf-8", errors="replace").splitlines()[-12:]
        except OSError:
            tail = []
        out["log"] = "\n".join(tail)
        out["error"] = ("The update didn't finish (it may have been stopped)." if code is None else
                        f"{pend.get('to')} didn't start, so research brain stayed on {__version__}." if code == 98 else
                        f"The update stopped with an error (code {code}). You're still on {__version__}.")
    return out


def acknowledge() -> None:
    """The app has shown last_result(): forget it (a copy stays as shown_result(), for diagnosis and tests)."""
    r = last_result()
    if r is not None:
        try:
            (update_dir() / "last-result.json").write_text(json.dumps(r), encoding="utf-8")
        except OSError:
            pass
    for n in ("pending.json", "exit-code"):
        (update_dir() / n).unlink(missing_ok=True)


def shown_result() -> dict | None:
    """The last update result the app showed and acknowledged (the page acknowledges it as soon as it shows it)."""
    try:
        return json.loads((update_dir() / "last-result.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def find_program(name: str) -> str | None:
    """uv, also where its installer puts it: an app opened from the Dock or the Start menu
    doesn't have the PATH a terminal has."""
    p = shutil.which(name)
    if p:
        return p
    home = Path.home()
    exe = name + (".exe" if os.name == "nt" else "")
    for d in (home / ".local" / "bin", home / ".cargo" / "bin", Path("/opt/homebrew/bin"), Path("/usr/local/bin")):
        if (d / exe).is_file():
            return str(d / exe)
    return None


def can_install(how: str | None = None) -> tuple[bool, str]:
    """(True, "") if the app can update itself, else (False, what to do instead)."""
    how = how or how_installed()
    if how == "checkout":
        return False, "This copy runs from a source checkout: update it with git pull."
    if how != "slot":
        return False, "This install uses the older layout. Run the newer installer once to switch to fast updates."
    return True, ""


class Cancelled(UpdateError):
    """The owner cancelled the update before anything running was replaced."""


# An update being fetched and tried out (POST /api/update/install, before the installer starts): what it is doing,
# for the page to show, and the owner's Cancel. The owner, 2026-12-15: "i also need a way to cancel a download if
# it's hanging". Up to the installer's start nothing of the running app has been touched, so cancelling is safe.
_cancel = threading.Event()
_progress: dict = {}


def begin() -> None:
    from . import slots
    _cancel.clear()
    slots.STOP.clear()
    _progress.clear()
    _progress.update({"step": "download", "done": 0, "total": 0})


def cancel() -> None:
    from . import slots
    _cancel.set()
    slots.STOP.set()


def cancelled() -> bool:
    return _cancel.is_set()


def progress() -> dict | None:
    """{"step": "download" | "try", "done": bytes, "total": bytes (0 when unknown)} while an update is being
    fetched and tried out; None otherwise."""
    return dict(_progress) if _progress else None


def finish() -> None:
    _progress.clear()


def _download(url: str, dest: Path) -> None:
    """Fetch url into dest. https only, also for every redirect: what gets installed never crosses the network in
    the clear, where anyone on the same Wi-Fi could swap it."""
    if not url.lower().startswith("https://"):
        raise UpdateError(f"Refused to download {dest.name} over an insecure connection ({url[:80]}).")
    from . import netgate
    if not netgate.allowed():
        raise UpdateError("Offline is on (Settings, Permissions), so the update was not downloaded. Turn Offline off to update.")
    tmp = dest.with_name(dest.name + ".part")
    try:
        with requests.get(url, timeout=30, stream=True) as r:
            hops = [str(getattr(h, "url", "") or url) for h in [*(getattr(r, "history", None) or []), r]]
            if any(not h.lower().startswith("https://") for h in hops):
                raise UpdateError(f"Refused to download {dest.name}: it was redirected to an insecure address.")
            if r.status_code != 200:
                raise UpdateError(f"Couldn't download {dest.name} (HTTP {r.status_code}).")
            size = str(r.headers.get("content-length") or "")
            total = int(size) if size.isdigit() else 0
            done = 0
            with open(tmp, "wb") as f:
                for chunk in r.iter_content(1 << 16):
                    if _cancel.is_set():
                        raise Cancelled("The update was cancelled.")
                    f.write(chunk)
                    done += len(chunk)
                    if _progress and dest.suffix == ".whl":
                        _progress.update({"done": done, "total": total})
        from . import fsio as _fsio
        _fsio.replace(tmp, dest)
    except Cancelled:
        tmp.unlink(missing_ok=True)
        raise
    except requests.RequestException as e:
        tmp.unlink(missing_ok=True)
        raise UpdateError("Couldn't download the update. Check the internet connection and try again.") from e


def prepare(info: dict) -> dict:
    """Download and verify the release's wheel (and constraints.txt) into update/ while the app stays running.
    Verifies Ed25519 signature (unless allow_unsigned) and SHA-256 hashes before returning."""
    why = refusal(info)
    if why:
        raise UpdateError(why)
    d = update_dir()
    d.mkdir(parents=True, exist_ok=True)
    wheel = info.get("wheel") or ""
    if not wheel:
        raise UpdateError("This release has no installable file. Run the newer installer instead.")
    name = wheel.rsplit("/", 1)[-1] if "://" in wheel else Path(wheel).name
    if not re.fullmatch(r"research_brain-[\w.+-]+\.whl", name):
        raise UpdateError(f"Unexpected file name in latest.json: {name}")
    for old in d.glob("*.whl"):
        old.unlink(missing_ok=True)
    local = d / name
    if "://" in wheel:
        _download(wheel, local)
    else:
        shutil.copyfile(wheel, local)
    with open(local, "rb") as f:
        magic = f.read(2)
    if magic != b"PK":
        local.unlink(missing_ok=True)
        raise UpdateError("The downloaded update is damaged. Try again later.")
    try:
        check_hash(local, info, name)
    except UpdateError:
        local.unlink(missing_ok=True)
        raise
    cons = d / "constraints.txt"
    cons.unlink(missing_ok=True)
    src = info.get("constraints") or ""
    folder = info.get("source") or ""
    # the versions the release was tested with: a release that lists the file isn't installed without it
    listed = bool((info.get("sha256") or {}).get("constraints.txt"))
    try:
        if src.startswith("https://"):
            _download(src, cons)
        elif folder and (Path(folder) / "constraints.txt").is_file():
            shutil.copyfile(Path(folder) / "constraints.txt", cons)
    except (UpdateError, OSError) as e:
        cons.unlink(missing_ok=True)
        if listed or isinstance(e, Cancelled):
            local.unlink(missing_ok=True)
            raise e if isinstance(e, UpdateError) else UpdateError(f"Couldn't read the update's constraints.txt ({e}).") from e
    if listed and not cons.is_file():
        local.unlink(missing_ok=True)
        raise UpdateError("The update's constraints.txt is missing, so it can't be checked. Nothing was installed.")
    if cons.is_file():
        try:
            check_hash(cons, info, "constraints.txt")
        except UpdateError:
            cons.unlink(missing_ok=True)
            local.unlink(missing_ok=True)
            raise
    return {**info, "wheel": str(local), "source": str(d), "constraints_file": str(cons) if cons.is_file() else ""}


def stage(info: dict) -> dict:
    """Unpack the verified wheel into an immutable version slot, build a new runtime only if deps changed,
    and smoke-test it — all while the current app stays running. Returns {"version", "deps_hash"}."""
    from . import slots
    cons = Path(info["constraints_file"]) if info.get("constraints_file") else None
    if _progress:
        _progress["step"] = "try"
    try:
        return slots.stage_update(Path(info["wheel"]), info["version"], cons,
                                  uv_bin=find_program("uv"), uv_python=uv_python(), embeddings=_has_embeddings())
    except slots.Cancelled as e:
        raise Cancelled(str(e)) from e
    except slots.SlotError as e:
        raise UpdateError(str(e)) from e


def _serve_args(port: int) -> list[str]:
    args = ["serve", "--no-open", "--port", str(port)]
    if int(os.environ.get("RB_IDLE_EXIT", "0") or 0) > 0:
        args.append("--quit-when-closed")
    if os.environ.get("RB_VAULT"):
        args += ["--vault", os.environ["RB_VAULT"]]
    elif os.environ.get("RB_PROFILE"):
        args += ["--profile", os.environ["RB_PROFILE"]]
    return args


def _windows() -> bool:
    return os.name == "nt"


def _alive(pid: int) -> bool:
    """Whether process pid is still running."""
    if pid <= 0:
        return False
    if os.name == "nt":
        import ctypes
        k32 = ctypes.windll.kernel32
        h = k32.OpenProcess(0x1000, False, pid)
        if not h:
            return False
        try:
            code = ctypes.c_ulong()
            return bool(k32.GetExitCodeProcess(h, ctypes.byref(code))) and code.value == 259
        finally:
            k32.CloseHandle(h)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False
    return True


def _base_python() -> str:
    """The base Python beneath the runtime venv: never touched by updates."""
    real = Path(getattr(sys, "_base_executable", "") or "")
    bin_ = Path(sys.base_prefix) / "bin"
    for p in ([Path(sys.base_prefix) / "pythonw.exe", Path(sys.base_prefix) / "python.exe", real] if os.name == "nt" else
              [bin_ / f"python{sys.version_info[0]}.{sys.version_info[1]}", bin_ / "python3", real]):
        if p.name and p.is_file():
            return str(p)
    return sys.executable


def start_install(info: dict, *, staged: dict, port: int, pids: list[int]) -> dict:
    """Atomically activate the staged slot in current.json and launch the tiny restarter process.
    The caller then stops this server. info: from prepare(); staged: from stage()."""
    from . import slots
    how = how_installed()
    ok, why = can_install(how)
    if not ok:
        raise UpdateError(why)
    prev = slots.read_current() or {}
    prev_ver = prev.get("version") or __version__
    prev_hash = prev.get("deps_hash") or ""
    new_ver, new_hash = staged["version"], staged["deps_hash"]
    slots.activate(new_ver, new_hash)
    d = update_dir()
    d.mkdir(parents=True, exist_ok=True)
    (d / "exit-code").unlink(missing_ok=True)
    (d / "update.log").unlink(missing_ok=True)
    now = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
    state = {"from": __version__, "to": new_ver, "started": now}
    paths.write_json_atomic(d / "pending.json", state)
    paths.write_json_atomic(_marker(), {**state, "starting": True})
    sargs = _serve_args(port)
    prev_serve = slots.slot_command(prev_ver, prev_hash, sargs) if prev_hash else None
    prev_vdir = str(slots.version_dir(prev_ver)) if prev_hash else ""
    env = {k: v for k, v in os.environ.items() if k not in ("RB_RESTART_FILE", "RB_PORT")}
    try:
        job = {
            "from": prev_ver,
            "to": new_ver,
            "pids": pids,
            "port": port,
            "serve": slots.slot_command(new_ver, new_hash, sargs),
            "version_dir": str(slots.version_dir(new_ver)),
            "previous_serve": prev_serve,
            "previous_version_dir": prev_vdir,
            "previous_deps_hash": prev_hash,
            "current_file": str(slots.current_file()),
            "marker": str(_marker()),
            "applog": str(paths.user_data_dir() / "app.log"),
            "home": str(Path.home()),
        }
        paths.write_json_atomic(d / "job.json", job)
        run = d / "update_run.py"
        shutil.copyfile(Path(__file__).with_name("update_run.py"), run)
        own = {"creationflags": 0x00000200 | 0x08000000} if _windows() else {"start_new_session": True}
        proc = subprocess.Popen([_base_python(), "-I", "-S", str(run), str(d / "job.json")], env=env, cwd=str(d),
                                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                close_fds=True, **own)
        paths.write_json_atomic(_marker(), {**state, "pid": int(getattr(proc, "pid", 0) or 0) or None, "starting": True})
    except OSError as e:
        slots.rollback()
        _marker().unlink(missing_ok=True)
        (d / "pending.json").unlink(missing_ok=True)
        raise UpdateError(f"Couldn't start the update: {e}") from e
    return state
