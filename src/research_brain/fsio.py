"""File replacement that also works on Windows.

On Windows, replacing a file fails with a sharing violation while another program has it open: an
antivirus scanner, a sync client (OneDrive, Dropbox, iCloud), a search indexer or Obsidian. Those holds
last milliseconds, so a save retries for up to about two seconds before giving up. On macOS and Linux
os.replace never waits.
"""
from __future__ import annotations

import datetime as dt
import errno
import hashlib
import json
import math
import os
import shutil
import sys
import threading
import time
from pathlib import Path

WINDOWS = sys.platform == "win32"
_NT = os.name == "nt"  # really on Windows (WINDOWS above is the retry behaviour, which tests switch on elsewhere)


def replace(src, dst, attempts: int = 40, wait: float = 0.05) -> None:
    """os.replace, retried on Windows for up to about five seconds (waits grow from 50 ms to 250 ms): a scanner,
    sync client or a reader without delete sharing can hold the target, and right after a replace the old file
    can linger as "delete pending" while a handle to it is still open, refusing the next replace for a moment."""
    for i in range(attempts):
        try:
            os.replace(long(src), long(dst))
            return
        except PermissionError:
            if not WINDOWS or i == attempts - 1:
                raise
            time.sleep(min(0.25, wait * (1 + i // 4)))


def move(src, dst) -> None:
    """A file to its new place, whole or not at all: to another disk through a copy under another name, so that a program
    stopped in between never leaves half a file under the file's own name (shutil.move does)."""
    src, dst = long(src), long(dst)
    try:
        replace(src, dst)
        return
    except OSError as e:
        if e.errno != errno.EXDEV:
            raise
    part = dst.with_name(f".{dst.name}.part")
    try:
        shutil.copyfile(src, part)
        with open(part, "rb+") as f:
            os.fsync(f.fileno())
        shutil.copystat(src, part)  # (after that: a read-only file's copy could not be opened)
        replace(part, dst)
    except BaseException:
        part.unlink(missing_ok=True)
        raise
    fsync_dir(dst.parent)
    if WINDOWS:  # where a read-only file can't be deleted
        os.chmod(src, 0o600)
    src.unlink()


def fsync_dir(path) -> None:
    """Flush a folder's own entry to the disk, so a file just renamed into it is still there after a power cut
    (the rename lives in the folder, not in the file). Windows has no such call (a folder can't be opened to
    flush) and records the rename in its journal; a file system that refuses it (some network drives) is left be."""
    if _NT:
        return
    try:
        fd = os.open(str(path), os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(fd)
    except OSError:
        pass
    finally:
        os.close(fd)


_UNREAD: set[str] = set()  # files that are there and could not be opened when load_json last tried
ODD: dict[str, tuple] = {}  # those that hold something else than the app's own do: {path: (the file as it was, what to tell)}


def write_atomic(path, data, tmp=None) -> None:
    """Write text (UTF-8, "\n" line ends) or bytes to `path` so that after a crash or a power cut the file is
    either the whole old one or the whole new one: written beside it under another name (`tmp`), flushed to the
    disk (fsync), swapped in (replace, retried on Windows), and then the folder's entry is flushed too
    (fsync_dir). A failed write leaves the old file and no temporary one. Refused for a file load_json could not
    open just before (a cloud file that isn't on this computer yet, one another program holds): what was read from it
    was nothing, and that would take the place of all that is in it."""
    path = long(path)
    if (odd := ODD.get(str(path))) and stamp(path):  # (one you took away leaves room for a new one)
        raise odd[1]
    if str(path) in _UNREAD:
        raise OSError(errno.EBUSY, "it could not be read", str(path))
    tmp = long(tmp) if tmp is not None else path.with_name(f".{path.name}.tmp")
    raw = data.encode("utf-8") if isinstance(data, str) else data
    try:
        with open(tmp, "wb") as f:
            f.write(raw)
            f.flush()
            os.fsync(f.fileno())
        replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    fsync_dir(path.parent)


def read_bytes(path) -> bytes:
    """A file's bytes. On Windows the file is opened with delete sharing (FILE_SHARE_DELETE), which Python's open()
    leaves out: while a plain open() handle is held, replacing the file (os.replace) is refused with "Access is
    denied", so a reader polling a file every few milliseconds could make a save fail. Elsewhere: Path.read_bytes."""
    p = long(path)
    if not _NT:
        return p.read_bytes()
    import ctypes
    import msvcrt
    from ctypes import wintypes
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateFileW.restype = wintypes.HANDLE
    k32.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID, wintypes.DWORD,
                                wintypes.DWORD, wintypes.HANDLE]
    GENERIC_READ, SHARE_ALL, OPEN_EXISTING, NORMAL = 0x80000000, 0x1 | 0x2 | 0x4, 3, 0x80
    h = k32.CreateFileW(str(p), GENERIC_READ, SHARE_ALL, None, OPEN_EXISTING, NORMAL, None)
    if h in (None, wintypes.HANDLE(-1).value):
        err = ctypes.get_last_error()
        if err in (2, 3):  # not found
            raise FileNotFoundError(2, "No such file or directory", str(path))
        raise PermissionError(13, ctypes.FormatError(err), str(path))
    fd = msvcrt.open_osfhandle(h, os.O_RDONLY)
    with os.fdopen(fd, "rb") as f:
        return f.read()


def _read_once(path, encoding: str = "utf-8") -> str:
    """One attempt at reading a file's text (read_text retries it; tests replace it to simulate a held file)."""
    if _NT:  # delete sharing (read_bytes); universal newlines, as Path.read_text gives
        return read_bytes(path).decode(encoding).replace("\r\n", "\n").replace("\r", "\n")
    return long(path).read_text(encoding=encoding)


_ASIDE = threading.Lock()

class Notice(str):
    """Something the window has to tell. note: the id of the note it is about, which a button opens. once: a state of things
    rather than an event, told once for as long as it says the same, also after a restart."""

    def __new__(cls, text: str, note: str = "", once: bool = False):
        self = super().__new__(cls, text)
        self.note, self.once = note, once
        return self


NOTICES: list[str] = []  # what was set aside since the start, for the window to tell (server.py _notices)


def set_aside(path):
    """A file that should hold JSON and doesn't (a hand edit, a sync conflict, a disk fault) is renamed to
    <name>.corrupt-<time> beside it, before something saves a new one over it: what is still readable in it can be
    copied back. Returns the new path, or None when the file is gone or can't be renamed (then nothing may save over
    it). It is said in storage.log and on the server's output."""
    p = Path(path)
    kept = p.with_name(f"{p.name}.corrupt-{time.strftime('%Y%m%d-%H%M%S')}")
    n = 1
    while kept.exists():
        n += 1
        kept = p.with_name(f"{p.name}.corrupt-{time.strftime('%Y%m%d-%H%M%S')}-{n}")
    try:
        replace(p, kept)
    except OSError:
        return None
    msg = f"{p.name} was damaged and could not be read. It is kept as {kept}, and a new one is started"
    print(f"[research_brain] {msg}", file=sys.stderr)
    from . import paths
    paths.log(msg)
    NOTICES.append(f"{msg}.")
    return kept


class NotFinite(json.JSONDecodeError):
    pass


def strict_json(text: str | bytes):
    """json.loads for what came from outside: NaN, Infinity and 1e999, which are no JSON, are refused as a mistake in it
    (json.loads reads them, and then no answer that repeats one can be sent)."""
    def no(said):
        raise NotFinite(f"{said} is no number", "", 0)

    def number(said):
        n = float(said)
        return n if math.isfinite(n) else no(said)
    return json.loads(text, parse_constant=no, parse_float=number)


def read_json(path):
    """What the JSON file at `path` holds. Windows' Notepad may have put a mark of its own before the first character."""
    return json.loads(read_text(path).removeprefix("\ufeff"))


def whole_characters(value):
    """The same JSON with every half of a character in its texts made a \ufffd."""
    if isinstance(value, str):
        return value.encode("utf-16", "surrogatepass").decode("utf-16", "replace")
    if isinstance(value, list):
        return [whole_characters(v) for v in value]
    if isinstance(value, dict):
        return {whole_characters(k): whole_characters(v) for k, v in value.items()}
    return value


def now_iso() -> str:
    return dt.datetime.now().astimezone().isoformat(timespec="seconds")


def sha256(path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(1 << 20):
            h.update(chunk)
    return h.hexdigest()


def stamp(path) -> tuple[int, int] | None:
    """A file's time and size, by which a change of it is seen. None: it can't be looked at, or is not there."""
    try:
        st = os.stat(long(path))
    except OSError:
        return None
    return st.st_mtime_ns, st.st_size


def odd() -> list[str]:
    """What to tell you of the files that hold something else than the app's own do, for as long as they are as they were."""
    return [str(e) for path, (was, e) in list(ODD.items()) if stamp(path) == was]


def _ours(path, key: str, data, kind) -> bool:
    """Whether what was read is what the app keeps there. A file of the library that holds something else is left where it
    is (paths.Odd)."""
    from . import paths, stateshape
    if isinstance(data, kind) and stateshape.as_ours(path, data):
        ODD.pop(key, None)
        return True
    if stateshape.shape_at(path) is not None:
        ODD[key] = stamp(path), paths.Odd(path)
        raise ODD[key][1]
    return False


def load_json(path, kind=dict):
    """What a JSON file of the library holds, for a reader whose caller may save it again: `kind()` when the file
    is missing. A damaged one, or one holding something other than a `kind`, is set aside first (set_aside), so that
    save can't replace it. One that can't be opened just now raises OSError, and so does one of the library that is JSON but
    not of the kind the app keeps there (stateshape.as_ours); write_atomic leaves both as they are until they could be read.
    Of a file the app makes again by itself: load_made."""
    from . import stateshape
    if stateshape.made_again(path):
        return load_made(path)
    key = str(long(path))
    try:
        text = read_text(path).removeprefix("\ufeff")
    except (FileNotFoundError, ValueError):
        text = None
    except OSError:
        _UNREAD.add(key)
        raise
    _UNREAD.discard(key)
    try:
        data = json.loads(text) if text is not None else None
        if text is not None and _ours(path, key, data, kind):
            return data
    except (ValueError, RecursionError):  # (lists in lists without end)
        pass
    with _ASIDE:  # another thread may have set it aside and saved a good one since: look again
        try:
            data = read_json(path)
            if _ours(path, key, data, kind):
                return data
        except FileNotFoundError:
            ODD.pop(key, None)
            return kind()
        except (ValueError, RecursionError):
            pass
        if set_aside(path) is None and long(path).exists():
            raise OSError(f"{Path(path).name} is damaged and could not be moved aside")
    return kind()


def load_made(path) -> dict:
    """What a JSON file holds that the app makes again by itself (stateshape.MADE_AGAIN), but for what is odd in it. {}, and it
    is made anew, when it is missing or can't be read."""
    from . import stateshape
    try:
        return stateshape.what_fits(path, read_json(path))
    except (OSError, ValueError, RecursionError):
        return {}


def merge(data: dict, updates: dict) -> dict:
    """`updates` put into `data`: None removes a key."""
    for k, v in updates.items():
        if v is None:
            data.pop(k, None)
        else:
            data[k] = v
    return data


def update_json(path, change, indent=None) -> None:
    """change(what the file holds), saved: for notes the app keeps for itself (what it looked up, what it asked). When the
    file can't be opened just now this one is not noted, and the others in it stay."""
    try:
        data = load_json(path)
    except OSError as e:
        print(f"[research_brain] {Path(path).name} can't be opened just now, so nothing is noted in it: {type(e).__name__}")
        return
    change(data)
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    write_atomic(path, json.dumps(data, ensure_ascii=False, indent=indent))


def evicted(path) -> bool:
    """Whether iCloud has taken a file off this computer as macOS 11 to 13 do: .Name.md.icloud, a few words of its own, stands
    where Name.md was. (Since macOS 14 the file keeps its name, and reading it downloads it.)"""
    p = Path(path)
    return os.path.exists(p.with_name(f".{p.name}.icloud"))


def real_name(name: str) -> str:
    """The name of the file that a name in a folder stands for (evicted)."""
    return name[1:-7] if name.startswith(".") and name.endswith(".icloud") else name


def read_text(path, attempts: int = 20, wait: float = 0.1, encoding: str = "utf-8") -> str:
    """Read a file another thread or program may be replacing this instant. On Windows, opening a file while
    it is swapped in (os.replace) or held by a scanner or sync client fails with a sharing violation for a
    few milliseconds: retry for up to about two seconds, like replace. The file is opened with delete sharing
    (read_bytes), so reading it never blocks a save. A missing file raises at once; one that iCloud has taken off this
    computer (evicted) is not missing, it can't be opened just now."""
    for i in range(attempts):
        try:
            return _read_once(path, encoding)
        except FileNotFoundError:
            if evicted(path):
                raise OSError(errno.EBUSY, "it is not downloaded", str(path)) from None
            raise
        except PermissionError:
            if not WINDOWS or i == attempts - 1:
                raise
            time.sleep(wait)
    raise AssertionError("unreachable")


def long(path, always: bool = False):
    """The path as Windows opens it however long it is. Past about 260 characters a path can be opened only with the
    "\\\\?\\" prefix, unless the computer has long paths switched on (Windows 11 has them off unless someone changed it).
    always: prefix it even when short (a folder to walk, whose files may be deeper). Elsewhere: the path as it is."""
    s = str(path)
    if not WINDOWS or s.startswith("\\\\?\\") or (len(s) < 240 and not always):
        return Path(path)
    s = os.path.abspath(s)
    return Path("\\\\?\\UNC\\" + s[2:] if s.startswith("\\\\") else "\\\\?\\" + s)


def plain(path) -> str:
    """A path as people read it (without long()'s prefix)."""
    s = str(path)
    if s.startswith("\\\\?\\UNC\\"):
        return "\\\\" + s[8:]
    return s[4:] if s.startswith("\\\\?\\") else s


def remove_tree(path, attempts: int = 30, wait: float = 0.1) -> None:
    """Delete a folder, ignoring errors. On Windows a process that was just killed can keep its working
    folder open for a moment (taskkill returns before the process is gone), so retry for ~3 seconds."""
    p = Path(path)
    for i in range(attempts if WINDOWS else 1):
        shutil.rmtree(p, ignore_errors=True)
        if not p.exists():
            return
        time.sleep(wait)
