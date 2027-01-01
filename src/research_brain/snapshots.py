"""A real backup of a library: everything needed to get it back, in a folder you choose (best on another drive).

What is copied. The library folder (state, settings that belong to the library, memory, extracted text, trash,
note versions), the documents folder when it is elsewhere (papers, notes, questions, highlights, regions) and the
papers folder when it is elsewhere (the PDFs). A folder of notes, or one of the app's own (MAY_LINK), that is a link to one elsewhere is copied too. Left out: what the app can make again or what is not the library
(.index but for the two files stateshape.IN_INDEX names, exports, backups, a .git folder, temporary and lock files), other links (a symbolic link or a junction is never
followed, so nothing outside the library is ever read; the trash is no exception, and Settings names them), files that are only in the cloud (reading one would
download it; they are counted), and PDFs in your own folders of papers (app/linked.py: research brain keeps no copy
of those, and the backup records where they are).

How it is kept, in <destination>/research brain backups/<library name>-<id>/:

    objects/ab/<sha256>            every file's bytes once, named by their SHA-256 (read-only)
    snapshots/<YYYYMMDD-HHMMSS>/   one per backup
        manifest.json              every file: which folder it was in, its path, size, time and SHA-256
        manifest.sha256            the SHA-256 of manifest.json
        files/library/...          the library as folders and files you can open (hard links to objects/,
        files/documents/...        so they take no room). On a drive that has no hard links (exFAT, FAT, many
        files/papers/...           network shares) this folder is left out, and Restore gets the files back.
    README.txt

A file whose bytes are already in objects/ is never copied again, so a second backup copies only what changed
(a PDF is copied once, however many snapshots list it, and a renamed file costs nothing). A large file with the
same size and time as in the last snapshot is not even read. After writing, every file copied in this run is read
back from the destination and its hash compared, before the manifest is written. Of what earlier runs stored, each run
reads CHECK bytes again, the ones not read for the longest time first (an object's own time says when it was last read
and right). One that has gone bad is copied again from the library when the library still has it; the report and a notice
name it either way. "verified" is true only when everything the snapshot lists was read in that run. Old snapshots are
then thinned: one a day for a week, one a week for a month, one a month after that; bytes no snapshot lists any more are
deleted.

A backup never deletes the last good copy of anything because of something it could not see or check. While a folder of
the library is away, or is not the one it was, no backup is made (_there, _emptied). What can't be read now, what is in a
folder of notes that is gone (_doc_folders), and a note whose file was wiped or cut short (_torn) stay listed as last
copied ("kept_from"). Only lists that match their checksum are acted on, and while one doesn't no bytes are deleted.

Inside the library a backup writes its settings (state/backup.json) and a small file in each of APP_FOLDERS (MARK). A
destination inside the library is refused; one on the same drive is allowed with a warning.

Restore puts a snapshot into a NEW folder (never over the library in use), then reads every restored file again
and compares its hash with the manifest, and reports. The restored library's own pointers (where its documents and
papers folders are) are written last, for the restored folders (POINTERS), so opening it never touches the live ones,
not even when the restore was cut off, and its backup is not switched on (it asks where to back up, like a new library).

What can go wrong. The drive fills up or is unplugged during a backup, or the app is closed: the run stops, no
snapshot folder is made (a snapshot gets its name in one rename, after its manifest and the manifest's checksum
are written), the earlier snapshots are untouched, and the bytes already copied are reused by the next run after
being read back. A second window or the command line backing up at the same time waits its turn (Busy). A file
another program has locked (Windows) is counted, shown in Settings, and its last backed-up copy stays listed.

    library_of(vault) -> Library                  status(lib) -> dict
    run(lib, dest=None) -> report                 Skipped when the destination can't be reached
    snapshots(store) -> [{id, at, files, bytes}]  verify(store, snap_id) -> report
    restore(store, snap_id, into) -> report       Scheduler(lib).tick()
"""
from __future__ import annotations

import datetime as dt
import errno
import hashlib
import json
import os
import platform
import re
import secrets
import shutil
import socket
import sys
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

from . import __version__, diskspace, fsio, paths, stateshape

FORMAT = 1
FOLDER = "research brain backups"
CONFIG = "backup.json"            # <library>/state/backup.json
EVERY = 24 * 3600                 # a backup a day
RETRY = 3600                      # after a skipped or failed one, try again this much later
ASK_AGAIN = 7 * 24 * 3600         # "not now": ask again after a week
OVERDUE = 7 * 24 * 3600           # a backup folder that is away is said in the window after this long without a backup
CHECK = 1 << 29                   # how much of what was stored before is read again by each backup
BIG = 1 << 20                     # files this large are not read again when their size and time are unchanged
LOCK_STALE = 6 * 3600
LOOKS = 5                         # how often a backup looks over the library again for what was renamed while it ran
SKIP_TOP = {".git", "exports", "backups", "__pycache__"}  # at the top of the library folder (the app's own)
SKIP_TOP_OTHER = {".git"}         # at the top of a documents or papers folder that is elsewhere: a folder of
                                  # yours called "exports" or "backups" there is yours, and is copied
SKIP_NAMES = {".DS_Store", "Thumbs.db", "desktop.ini", ".migrate.lock"}
SKIP_SUFFIXES = (".tmp", ".lock", ".partial")
ROOTS = ("library", "documents", "papers")
_SHA_RE = re.compile(r"[0-9a-f]{64}")
_ID_RE = re.compile(r"\d{8}-\d{6}(-\d+)?")
# What says where a library's folders and its backups are. A restore keeps these under another name until everything is
# there and checked, and then writes them for the new folder: a library restored by half never points at the live one.
POINTERS = ("library.json", "papers.json", CONFIG, "unfinished.json")
HOLD = ".restoring"
NOT_FINISHED = "RESTORE NOT FINISHED.txt"  # in the new folder while a restore runs
README = """research brain backups

This folder holds backups of a research brain library. Please don't change or delete files in it by hand.

snapshots/   one folder per backup, named by date and time. Where the drive allows it, each has a "files"
             folder with the library as it was: files/documents holds your papers, notes and PDFs.
objects/     the files' contents, each stored once. The snapshots refer to them.

To get a library back: in research brain open Settings, Library, Backup, and Restore. On another computer choose the folder
this one is in as the backup folder there first. Or, without a library:
    research-brain restore --from "<this folder>" --into "<a new folder>"
"""


class BackupError(RuntimeError):
    """A backup or restore that could not be done; the message is for the user."""


class Skipped(BackupError):
    """The destination can't be reached right now (a drive that is not plugged in). Not a failure."""


class Busy(BackupError):
    """Another backup to the same folder is running (a second window, the command line). Not a failure, and
    nothing is recorded: the one that is running writes the result."""


class _DestError(Exception):
    """Writing to the backup folder failed (the drive is full, or it went away). Never taken for a file of the
    library that can't be read: the backup stops and nothing of this run is kept as a snapshot."""

    def __init__(self, err: OSError):
        super().__init__(str(err))
        self.err = err


@dataclass
class Library:
    vault: Path
    roots: dict = field(default_factory=dict)   # {"library": Path, "documents": Path, "papers": Path}: only those copied
    name: str = "library"


def human(n: int) -> str:
    n = max(0, int(n or 0))
    for unit, size in (("GB", 1 << 30), ("MB", 1 << 20), ("KB", 1 << 10)):
        if n >= size:
            return f"{n / size:.1f} {unit}" if n < 10 * size else f"{n // size} {unit}"
    return f"{n} bytes"


def _resolve(p) -> Path:
    try:
        return Path(p).expanduser().resolve()
    except (OSError, RuntimeError):   # (RuntimeError: a link that goes round in a circle)
        return Path(os.path.abspath(os.path.expanduser(str(p))))


def _inside(p: Path, parent: Path) -> bool:
    """p is `parent` or somewhere under it (both resolved, so a link to the library is the library)."""
    p, parent = _resolve(p), _resolve(parent)
    if os.name == "nt" or sys.platform == "darwin":  # file systems that ignore case
        p, parent = Path(os.path.normcase(str(p)).lower()), Path(os.path.normcase(str(parent)).lower())
    return p == parent or parent in p.parents


def library_of(vault) -> Library:
    """The folders that make up the library at `vault`: the library folder, and the documents and papers folders
    when they are not inside a folder already listed. One that is missing just now is listed too (see _there)."""
    from . import papers
    vault = Path(vault)
    roots = {"library": vault}
    docs = paths.documents_dir(vault)
    if not _inside(docs, vault):
        roots["documents"] = docs
    pdfs = papers.folder_for(vault)
    if not any(_inside(pdfs, r) for r in roots.values()):
        roots["papers"] = pdfs
    return Library(vault=vault, roots=roots, name=re.sub(r"[^A-Za-z0-9_-]+", "-", vault.name).strip("-") or "library")


def _doc_folders(lib: Library) -> dict:
    """{(folder of the library, path in it): where it is} of Papers, Notes, Topics and the others the app keeps your documents in
    (PDFs only while it is the papers folder)."""
    from .layout import DOC_DIRS, PDFS_DIR
    from .papers import folder_for
    docs = paths.documents_dir(lib.vault)
    root, at = "documents", ""
    if root not in lib.roots:
        try:
            root, at = "library", _resolve(docs).relative_to(_resolve(lib.vault)).as_posix()
        except ValueError:
            return {}
    own = [n for n in DOC_DIRS if n != PDFS_DIR or _same(folder_for(lib.vault), docs / n)]
    return {(root, n if at in ("", ".") else f"{at}/{n}"): docs / n for n in own}


# and the app's own folders in the library with something of yours, or of the AI's work for you
APP_FOLDERS = ("cards", "memory", "text", "versions", "attachments", ".rb/manim", ".rb", ".index", "state/chats", "state/questions", "state/weeks", "state/ai-summaries")


# folders of the library that may be links to one elsewhere: the app works in them all the same
MAY_LINK = {*APP_FOLDERS, "state"}

MARK = ".rb-folder"   # in each of them: a number of its own, so that one made anew is not taken for the one you emptied


def _folder_ids(vault: Path, base: dict) -> dict:
    """{app folder: the number in its MARK}, which it gets here if it has none. (Which folder it is on the disk says nothing:
    one that is made anew often gets the same place.) A folder made anew has no such file, so where it is and can't be read,
    or was wiped, the folder is the one the last backup knew."""
    out = {}
    for n in APP_FOLDERS:
        f, was = vault / n / MARK, base.get("app_folders", {}).get(n) or ""
        known = re.fullmatch(r"[0-9a-f]{16}", was)
        try:
            there = f.exists()
            got = f.read_bytes().decode("utf-8", "replace").strip() if there else ""
            if not re.fullmatch(r"[0-9a-f]{16}", got):
                if not f.parent.is_dir() or n == ".index" and not any((f.parent / x).exists() for x in stateshape.IN_INDEX):
                    continue
                got = was if there and known else secrets.token_hex(8)
                fsio.write_atomic(f, got + "\n")
            out[n] = got
        except OSError:
            if known and os.path.isdir(f.parent) and os.path.lexists(f):
                out[n] = was
    return out


def _lost(base: dict, prev: dict, let_go: bool, ids: dict, there: dict, unseen) -> dict:
    """{app folder: the files of it that are gone with it and not deleted, as the backup goes on listing them}. there: {(folder,
    path): what is there now}; unseen(key): it can't be seen just now. The folder is missing, or is another one. A file whose name has
    been used again since is kept beside the new one. What an earlier backup found lost is so until it is back, or you let it go."""
    out: dict = {}
    shas = {f["sha256"] for f in there.values()}
    when = {k: f["mtime_ns"] for k, f in there.items()}
    for n in APP_FOLDERS:
        inner = tuple(f"{x}/" for x in APP_FOLDERS if x.startswith(f"{n}/"))   # (one in another has its own turn)
        had = {k: f for k, f in prev.items() if k[0] == "library" and k[1].startswith(f"{n}/") and not k[1].startswith(inner) and not k[1].endswith(f"/{MARK}")}
        was, now, gone = base.get("app_folders", {}).get(n) or "", ids.get(n), []
        known = re.fullmatch(r"[0-9a-f]{16}", was)
        rest = {k: f for k, f in had.items() if not f.get("away")}
        # (the last backup was made by a version that marked no folders: another one if nothing in it is as it was)
        anew = not now or (was != now if known else not any(k in there and abs(when[k] - f["mtime_ns"]) < 3e9 or unseen(k) for k, f in rest.items()))
        for k, f in had.items():
            if f.get("away"):
                back = f["sha256"] in shas or k in there and now and now == f["away"]  # (the folder itself is back, and was worked in)
                if let_go or back or unseen(k):
                    continue
            elif not anew or unseen(k) or k in there and (not known or there[k]["sha256"] == f["sha256"]):
                continue
            path, i = k[1], 1
            while ("library", path) in there or path != k[1] and ("library", path) in had:
                path, i = f"{k[1]}.before-it-was-lost{'' if i == 1 else f'-{i}'}", i + 1
            gone.append({**f, "path": path, "away": f.get("away") or was or "?"})
        if gone:
            out[n] = gone
    return out


def folders_gone(vault) -> list[Path]:
    """The folders that held notes or regions when the library was last looked at, and are not there (Layout.gone,
    privacy.folder_had). Emptied, made again, or with their notes in another one, they are no such thing."""
    from .layout import TOPICS_DIR, TYPE_DIRS, Layout
    from .meta import last_known
    from .privacy import folder_had
    look, gone = Layout(paths.documents_dir(vault)), []
    if not all(os.path.isdir(look.docs / n) for n in TYPE_DIRS.values()):
        for n in last_known(Path(vault) / ".index"):
            look.had.setdefault(str(look.type_dir(n["type"])), set()).add(n["id"])
        look.scan()
        gone = look.gone
    topics = look.docs / TOPICS_DIR
    return [*gone, *([topics] if not topics.is_dir() and folder_had(vault, TOPICS_DIR) else [])]


YOURS = {"documents": "your documents folder (papers, notes, questions and highlights)", "papers": "the folder with your PDFs"}
KEPT = "Nothing was backed up, and the earlier backups stay as they are."


def _there(lib: Library) -> None:
    """Refuse a backup while a folder of the library is away: made without it, it would look whole, and the thinning
    would then delete the earlier ones that hold what is in it."""
    for name, root in lib.roots.items():
        try:
            with os.scandir(fsio.long(root)):
                pass
        except OSError as e:
            raise _away(root, YOURS.get(name, "the library folder"), e.strerror or e)


def _away(root, what: str, why) -> BackupError:
    return BackupError(f"{root}, {what}, can't be opened ({why}). If it is on another drive, connect the drive; if it was moved or "
                       f"renamed, put it back. {KEPT}")


def _emptied(lib: Library, base: dict, prev: dict, here: set, held: set) -> None:
    """The same for a folder that is there and is not the one it was: the app makes a missing folder anew, and a drive
    that is away leaves an empty one on some systems. here: the (folder, path) of every file there is; held: the
    SHA-256 of what this backup copied, so that what was moved or is in the trash is not missed."""
    for name in YOURS:
        had = [f for (r, path), f in prev.items() if r == name and path != paths.DOCS_MARKER]
        now = sum(r == name and path != paths.DOCS_MARKER for r, path in here)
        still = sum((name, f["path"]) in here or f["sha256"] in held for f in had)
        root = lib.roots.get(name) or base.get("roots", {}).get(name)
        mark = (name, paths.DOCS_MARKER)
        if had and still < len(had) and mark in prev and name in lib.roots and mark not in here:
            raise BackupError(f"{root} is not the folder your last backup was made of: the file {paths.DOCS_MARKER} that marks "
                              "it is not in it. If yours is on another drive, connect the drive. If this is the right one, "
                              f"start research brain again, which marks it. {KEPT}")
        if still * 10 < len(had) and now * 2 < len(had):  # (a few notes deleted and renamed by hand are no such thing)
            raise BackupError(f"Almost nothing of what your last backup holds of {YOURS[name]} is in {root} any more. If it is on "
                              "another drive, connect the drive; if it was moved, put it back. If you deleted those files "
                              f"yourself, choose another folder for the backups in Settings, Library, Backup. {KEPT}")


# ---------------------------------------------------------------- settings (state/backup.json)
def _now() -> dt.datetime:
    return dt.datetime.now().astimezone()


def _iso(t: dt.datetime) -> str:
    return t.isoformat(timespec="seconds")


def _when(s) -> dt.datetime | None:
    try:
        t = dt.datetime.fromisoformat(str(s))
        return t if t.tzinfo else t.astimezone()
    except (TypeError, ValueError):
        return None


_cfg_lock = threading.RLock()


def config_path(vault) -> Path:
    return Path(vault) / "state" / CONFIG


def load_config(vault) -> dict:
    try:
        return fsio.load_json(config_path(vault))
    except OSError:
        return {}


def save_config(vault, updates: dict) -> dict:
    """Merge `updates` into state/backup.json (None removes a key)."""
    with _cfg_lock:
        cfg = load_config(vault)
        for k, v in updates.items():
            if v is None:
                cfg.pop(k, None)
            else:
                cfg[k] = v
        paths.write_json_atomic(config_path(vault), cfg)
        return cfg


def _lib_id(vault) -> str:
    cfg = load_config(vault)
    if not re.fullmatch(r"[0-9a-f]{8}", str(cfg.get("id") or "")):
        cfg = save_config(vault, {"id": secrets.token_hex(4)})
    return cfg["id"]


def store_dir(lib: Library, dest) -> Path:
    """Where this library's backups are kept under the destination folder: the ones with its id, whatever its folder was
    called when they were made (a restored library is in another one)."""
    vid = _lib_id(lib.vault)
    own = Path(dest) / FOLDER / f"{lib.name}-{vid}"
    return max((d for d in stores(dest) if d.name.endswith(f"-{vid}")),
               key=lambda d: (bool(snapshot_ids(d)), d == own, snapshot_ids(d)[:1]), default=own)


def stores(dest) -> list[Path]:
    """The folders of backups under a destination folder, one per library."""
    try:
        return sorted(d for d in (Path(dest) / FOLDER).iterdir() if (d / "snapshots").is_dir())
    except OSError:
        return []


def others(lib: Library, dest) -> list[dict]:
    """The backups of other libraries in the same folder (this one's on another computer, before it was lost): {"store": its
    folder's name, "library", "folder": where the library was, "snapshots"}."""
    out, own = [], store_dir(lib, dest)
    for d in stores(dest):
        if d != own and (snaps := snapshots(d)):
            m = _newest(d)
            out.append({"store": d.name, "library": m.get("library") or d.name[:-9], "folder": m.get("roots", {}).get("library", ""),
                        "snapshots": snaps})
    return out


def _newest(store: Path) -> dict:
    """The newest list of files there that checks out, {} without one."""
    return next((m for _sid, m in _lists(store) if m), {})


def _me(lib: Library) -> str:
    """Which copy of a library makes the backups: the one in this folder of this computer."""
    return f"{platform.node()}:{fsio.plain(lib.vault)}"


def _part_ways(lib: Library, dest) -> None:
    """A library restored on another computer goes on with the backups it came from. When this one, which made them before,
    is still in use too, it gets a history of its own: in one, the thinning of each would delete the other's."""
    by = _newest(store_dir(lib, dest)).get("by")
    if by and by != _me(lib) == load_config(lib.vault).get("by"):
        save_config(lib.vault, {"id": secrets.token_hex(4)})


def _settle_id(lib: Library, dest) -> None:
    """When a folder for the backups is chosen: which of the histories there this library goes on with."""
    vid, state = load_config(lib.vault).get("id"), Path(lib.vault) / "state"

    def of(d: Path) -> str:
        return _newest(d).get("roots", {}).get("library", "")
    if not vid:   # its settings were damaged and set aside: its backups are the ones made of this folder
        if any(state.glob(f"{CONFIG}.corrupt-*")):
            mine = [d for d in stores(dest) if re.search(r"-[0-9a-f]{8}$", d.name) and (at := of(d)) and _same(at, lib.vault)]
            if mine:
                save_config(lib.vault, {"id": max(mine, key=lambda d: snapshot_ids(d)[0]).name[-8:]})
        return
    at = of(store_dir(lib, dest))
    try:   # a restored copy beside the library it came from: in one history, the thinning of each would take the other's
        if at and not _same(at, lib.vault) and paths.read_known(config_path(at)).get("id") == vid:
            save_config(lib.vault, {"id": secrets.token_hex(4)})
    except OSError:
        pass


def same_volume(a, b) -> bool:
    """Whether two folders are on the same drive (so one failure takes both). False when it can't be told."""
    def existing(p):
        p = _resolve(p)
        while not p.exists() and p.parent != p:
            p = p.parent
        return p
    a, b = existing(a), existing(b)
    if os.name == "nt":
        return os.path.splitdrive(str(a))[0].lower() == os.path.splitdrive(str(b))[0].lower()
    try:
        return os.stat(a).st_dev == os.stat(b).st_dev
    except OSError:
        return False


def check_destination(lib: Library, dest) -> dict:
    """Refuse a destination that is inside the library (or holds it as its own backup folder); say when it is on
    the library's drive. -> {"path": the folder, "same_volume": bool, "warning": text or ""}."""
    raw = str(dest or "").strip()
    if not raw:
        raise BackupError("Choose a folder for the backups.")
    d = Path(raw).expanduser()
    if not d.is_absolute():
        raise BackupError("Give the folder's whole path, for example /Volumes/Backup or E:\\Backups.")
    for name, root in [*lib.roots.items(), *(("documents", p) for p in _doc_folders(lib).values()),
                       *(("app", lib.vault / n) for n in sorted(MAY_LINK - {".index"}))]:   # (of .index two files are copied, whatever else is there)
        if _inside(d, root):
            what = {"library": "the library folder", "documents": "the library's documents folder",
                    "papers": "the papers folder", "app": "one of the library's own folders"}[name]
            raise BackupError(f"That folder is inside {what} ({fsio.plain(root)}). A backup kept inside the library "
                              "is lost with it. Choose a folder somewhere else, best on another drive.")
    same = same_volume(d, lib.vault)
    return {"path": str(d), "same_volume": same,
            "warning": ("This folder is on the same drive as your library. If that drive fails, both are lost. "
                        "A folder on another drive is safer.") if same else ""}


def set_destination(lib: Library, dest) -> dict:
    info = check_destination(lib, dest)
    d = Path(info["path"])
    if d.exists() and not d.is_dir():
        raise BackupError("That is a file, not a folder.")
    if not d.exists():
        try:
            d.mkdir(parents=True)
        except OSError as e:
            raise BackupError(f"That folder doesn't exist and couldn't be made ({e.strerror or e}).")
    _settle_id(lib, d)
    save_config(lib.vault, {"choice": "set", "destination": info["path"], "elsewhere": not info["same_volume"], "ask_after": None, "skipped": None, "error": None})
    return info


def set_choice(lib: Library, choice: str) -> dict:
    """"off": don't back up (kept visible in Settings). "later": ask again in a week."""
    if choice == "off":
        return save_config(lib.vault, {"choice": "off", "ask_after": None, "skipped": None, "error": None})
    if choice == "later":
        return save_config(lib.vault, {"choice": "later", "ask_after": _iso(_now() + dt.timedelta(seconds=ASK_AGAIN))})
    raise BackupError("Unknown choice")


# ---------------------------------------------------------------- reading the library
def _is_link(entry) -> bool:
    """(Raises OSError when it can't be told.)"""
    if entry.is_symlink():
        return True
    junction = getattr(entry, "is_junction", None)   # Python 3.12
    if junction is not None:
        return bool(junction())
    st = entry.stat(follow_symlinks=False)
    return bool(getattr(st, "st_file_attributes", 0) & 0x400)  # a reparse point (junction) on Windows


def _same(a, b) -> bool:
    """Two paths that name one folder (resolved; without long()'s prefix; case ignored where the disk ignores it)."""
    a, b = str(_resolve(fsio.plain(a))), str(_resolve(fsio.plain(b)))
    if os.name == "nt" or sys.platform == "darwin":
        a, b = os.path.normcase(a).lower(), os.path.normcase(b).lower()
    return a == b


def _walk(root: Path, others: list[Path], counts: dict, unseen: list[str], skip_top=SKIP_TOP, own=(), links=None):
    """Every regular file under `root` as (relative path with "/", os.DirEntry), never through a link, unless it is one of
    the app's own folders that you keep elsewhere (own: their relative paths, _doc_folders and MAY_LINK), and never
    into another backed-up folder (it has its own turn). Of the library's .index only stateshape.IN_INDEX. unseen
    gets the relative path of each folder that can't be listed: what is in it is there and not known. links gets that of
    each link that is not followed."""
    base = fsio.long(root, always=True)
    stack = [("", base)]
    while stack:
        rel, d = stack.pop()
        try:
            entries = sorted(os.scandir(d), key=lambda e: e.name)
        except OSError:
            counts["unreadable"] += 1
            unseen.append(rel)
            continue
        for e in entries:
            name = e.name
            if rel == ".index" and skip_top is SKIP_TOP and name not in stateshape.IN_INDEX:
                continue
            sub = f"{rel}/{name}" if rel else name
            try:
                linked = _is_link(e)
                if linked and sub not in own:
                    counts["links"] += 1
                    if links is not None:
                        links.append(sub)
                    continue
                is_dir = e.is_dir(follow_symlinks=linked)
                is_file = e.is_file(follow_symlinks=False)
            except OSError:
                counts["unreadable"] += 1
                unseen.append(sub)
                continue
            if is_dir:
                if (not rel and name in skip_top) or name == "__pycache__":
                    continue
                if any(_same(e.path, o) for o in others):
                    continue
                stack.append((sub, Path(e.path)))
            elif is_file:
                if name in SKIP_NAMES:
                    continue
                if name.endswith(SKIP_SUFFIXES):
                    if not name.startswith(".") and rel.split("/")[0] not in ("state", "text", ".index", "memory", "cards"):
                        counts["temporary"] += 1  # not one the app was writing: it may be yours
                    continue
                yield sub, e


def _hash_file(path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(1 << 20):
            h.update(chunk)
    return h.hexdigest()


def _link(src, dst) -> None:
    """os.link, as its own function so a drive without hard links can be simulated."""
    os.link(src, dst)


def _wiped(p: Path) -> bool:
    """Whether a file holds nothing, or zeros alone (a full disk, a sync program, a disk fault)."""
    with open(p, "rb") as f:
        return not any(block.strip(b"\0") for block in iter(lambda: f.read(1 << 20), b""))


def _torn(store: Path, sha: str, was: str) -> str | None:
    """What is left of the text of a note whose file was wiped or cut short since it was last copied (store.torn), None
    when nothing of the kind happened: an empty file, or one that never had properties, may be your own."""
    from .store import torn

    def text(sha: str) -> str:
        return _obj(store, sha).read_bytes().decode("utf-8", "replace").replace("\r\n", "\n").removeprefix("\ufeff")
    try:
        old, now = text(was), text(sha)
    except OSError:
        return None
    had = old.startswith("---\n")
    return now.strip("\0 \t\n-") if torn(now, had) and not torn(old, had) else None


# ---------------------------------------------------------------- the store at the destination
def _obj(store: Path, sha: str) -> Path:
    return store / "objects" / sha[:2] / sha


def _have(store: Path, sha: str, size: int) -> bool:
    try:
        return os.stat(_obj(store, sha)).st_size == size
    except OSError:
        return False


def _copy_in(store: Path, src) -> tuple[str, int]:
    """Copy `src` into objects/, hashing what is written. -> (sha256, bytes). The file is flushed to the disk
    before it gets its name. A file of the library that can't be opened or read raises OSError (that file is left
    out); anything that fails on the backup drive raises _DestError (the backup stops)."""
    tmpdir = store / "objects" / "tmp"
    tmp = tmpdir / f"{os.getpid()}-{threading.get_ident()}-{secrets.token_hex(4)}.partial"
    h, n = hashlib.sha256(), 0
    src_err: list[OSError] = []
    with open(src, "rb") as fin:
        def read() -> bytes:
            try:
                return fin.read(1 << 20)
            except OSError as e:
                src_err.append(e)
                raise
        try:
            tmpdir.mkdir(parents=True, exist_ok=True)
            with open(tmp, "wb") as out:
                while chunk := read():
                    h.update(chunk)
                    out.write(chunk)
                    n += len(chunk)
                out.flush()
                try:
                    os.fsync(out.fileno())
                except OSError:
                    pass  # a network share that has no flush
            sha = h.hexdigest()
            final = _obj(store, sha)
            final.parent.mkdir(parents=True, exist_ok=True)
            if _have(store, sha, n):
                os.unlink(tmp)
            else:
                try:
                    os.chmod(final, 0o600)  # a read-only file of the wrong size under this name (Windows won't replace it)
                except OSError:
                    pass
                fsio.replace(tmp, final)
                try:
                    os.chmod(final, 0o444)  # the snapshot folders link to it: an edit there must not change it
                except OSError:
                    pass
            return sha, n
        except BaseException as e:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            if isinstance(e, OSError) and not (src_err and src_err[-1] is e):
                raise _DestError(e) from e      # the drive is full, or gone
            raise


def _win_process_gone(pid: int) -> bool:
    """Windows: True when no process with this number is running. A process that has ended still has its number,
    and can still be opened, for as long as any program holds a handle to it (the one that started it, a
    debugger, a scanner), so being able to open it says nothing: ask whether it has ended."""
    import ctypes
    from ctypes import wintypes
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    k.OpenProcess.restype = wintypes.HANDLE
    k.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    k.WaitForSingleObject.restype = wintypes.DWORD
    k.CloseHandle.argtypes = [wintypes.HANDLE]
    h = k.OpenProcess(0x1000 | 0x00100000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION | SYNCHRONIZE
    if not h:
        return ctypes.get_last_error() == 87            # no such process (5: one we may not ask, so it is there)
    try:
        return k.WaitForSingleObject(h, 0) == 0         # signalled: it has ended (258, WAIT_TIMEOUT: still running)
    finally:
        k.CloseHandle(h)


class _Lock:
    """One backup, prune or restore at a time per store, across processes (the app and `research-brain backup`)."""
    _local = threading.Lock()

    def __init__(self, store: Path, needed: bool = True):
        self.path, self.needed, self.mine = store / ".lock", needed, False

    def __enter__(self):
        if not self._local.acquire(blocking=False):
            raise Busy("A backup is already running.")
        try:
            try:
                if time.time() - self.path.stat().st_mtime > LOCK_STALE or self._left_behind():
                    self.path.unlink()
            except OSError:
                pass
            try:
                fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            except FileExistsError:
                raise Busy("A backup to this folder is already running.")
            except OSError:
                if self.needed:
                    raise
                return self  # a backup folder that can only be read (restoring from it needs no lock file)
            self.mine = True
            os.write(fd, f"{os.getpid()} {_iso(_now())} {socket.gethostname()}".encode())
            os.close(fd)
        except BaseException:
            self._local.release()
            raise
        return self

    def _left_behind(self) -> bool:
        """The lock was made on this computer by a process that is gone (the app was closed during a backup), so
        the next backup need not wait LOCK_STALE. Another computer's lock (a shared drive) is left to its age."""
        try:
            pid, _at, host = self.path.read_text(encoding="utf-8").split(None, 2)
            if host.strip() != socket.gethostname() or int(pid) == os.getpid():
                return False
            if os.name == "nt":
                return _win_process_gone(int(pid))
            os.kill(int(pid), 0)
            return False
        except ProcessLookupError:
            return True
        except (OSError, ValueError):
            return False

    def __exit__(self, *exc):
        try:
            if self.mine:
                self.path.unlink()
        except OSError:
            pass
        self._local.release()


def _manifest_path(store: Path, snap_id: str) -> Path:
    if not _ID_RE.fullmatch(snap_id or ""):
        raise BackupError("No such backup.")
    return store / "snapshots" / snap_id / "manifest.json"


def read_manifest(store: Path, snap_id: str) -> dict:
    """A snapshot's manifest. Its own SHA-256 (manifest.sha256) must match, and every entry must be well
    formed (a path that stays inside its folder, a real hash): the drive is not trusted more than that."""
    p = _manifest_path(store, snap_id)
    try:
        raw = p.read_bytes()
    except OSError:
        raise BackupError(f"The backup {snap_id} can't be read.")
    try:
        want = (p.parent / "manifest.sha256").read_text(encoding="ascii").split()[0]
    except (OSError, IndexError, ValueError):
        raise BackupError(f"The backup {snap_id} has no checksum for its list of files, so it can't be trusted.")
    if hashlib.sha256(raw).hexdigest() != want:
        raise BackupError(f"The list of files of the backup {snap_id} is damaged (its checksum doesn't match).")
    try:
        m = json.loads(raw)
        files = m["files"]
        assert isinstance(files, list)
    except (ValueError, KeyError, AssertionError, TypeError):
        raise BackupError(f"The list of files of the backup {snap_id} is damaged.")
    for f in files:
        if (not isinstance(f, dict) or f.get("root") not in ROOTS or not _safe_rel(str(f.get("path", "")))
                or not _SHA_RE.fullmatch(str(f.get("sha256", ""))) or not isinstance(f.get("size"), int)):
            raise BackupError(f"The backup {snap_id} lists a file it should not ({str(f)[:80]!r}).")
    return m


def _safe_rel(rel: str) -> bool:
    """A manifest path that stays inside its folder: no empty, "." or ".." part, nothing absolute (_local does the rest)."""
    return bool(rel) and not any(x in ("", ".", "..") for x in rel.split("/"))


def _local(rel: str, windows: bool = os.name == "nt") -> str:
    """A manifest path as this computer can write it. A Mac or Linux allows names Windows doesn't ("Meeting 10:30.md", a
    backslash, "aux.md"), and there some of them would lead out of the folder."""
    if not windows:
        return rel
    from .layout import _RESERVED
    parts = [re.sub(r'[\x00-\x1f<>:"|?*\\]', "-", x).rstrip(" .") or "-" for x in rel.split("/")]
    return "/".join(f"_{x}" if _RESERVED.match(x.split(".")[0].rstrip()) else x for x in parts)


def snapshot_ids(store: Path) -> list[str]:
    """Whole snapshots, newest first."""
    try:
        return sorted((d.name for d in (store / "snapshots").iterdir()
                       if _ID_RE.fullmatch(d.name) and (d / "manifest.json").is_file()), reverse=True)
    except OSError:
        return []


def _lists(store: Path):
    """(id, manifest) of every snapshot, newest first, one read at a time; None for a list that doesn't check out."""
    for sid in snapshot_ids(store):
        try:
            yield sid, read_manifest(store, sid)
        except BackupError:
            yield sid, None


def snapshots(store: Path) -> list[dict]:
    from .layout import PDFS_DIR, TYPE_DIRS
    out = []
    for sid, m in _lists(store):
        if m is None:
            out.append({"id": sid, "at": "", "files": 0, "bytes": 0, "damaged": True})
            continue
        t = m.get("totals") or {}
        notes = sum(f["path"].endswith(".md") and not {*f["path"].split("/")[:-1]}.isdisjoint(TYPE_DIRS.values()) for f in m["files"])
        pdfs = sum(f["path"].lower().endswith(".pdf") and (f["root"] == "papers" or PDFS_DIR in f["path"].split("/")[:-1]) for f in m["files"])
        out.append({"id": sid, "at": m.get("at") or "", "files": t.get("files", len(m["files"])), "notes": notes, "pdfs": pdfs,
                    "bytes": t.get("bytes", 0), "browsable": bool(m.get("browsable"))})
    return out


def _snap_time(sid: str) -> dt.datetime:
    return dt.datetime.strptime(sid[:15], "%Y%m%d-%H%M%S")


def keep_ids(ids: list[str], now: dt.datetime | None = None) -> set[str]:
    """Which snapshots stay: the newest always; the newest of each day for a week; the newest of each week for a
    month (31 days); the newest of each month after that."""
    now = (now or dt.datetime.now()).replace(tzinfo=None)
    keep, seen = set(), set()
    for i, sid in enumerate(sorted(ids, reverse=True)):
        t = _snap_time(sid)
        age = (now - t).total_seconds() / 86400
        if age <= 7:
            slot = ("d", t.date())
        elif age <= 31:
            slot = ("w", t.isocalendar()[:2])
        else:
            slot = ("m", t.year, t.month)
        if i == 0 or slot not in seen:
            keep.add(sid)
        seen.add(slot)
    return keep


def _rmtree(p: Path) -> None:
    def onerror(fn, path, exc):  # read-only entries (Windows refuses to delete them)
        try:
            os.chmod(path, 0o700)
            fn(path)
        except OSError:
            pass
    shutil.rmtree(p, onerror=onerror)


def prune(store: Path, now: dt.datetime | None = None) -> dict:
    """Delete the snapshots keep_ids() lets go, then the bytes no snapshot lists any more. Call with the lock held.
    Only a list that checks out is acted on: a damaged one takes no other's place, stays, and may stand for anything
    that is stored, so no bytes are deleted while there is one."""
    whole, damaged = [], []
    for sid, m in _lists(store):
        (damaged if m is None else whole).append(sid)
    keep = keep_ids(whole, now)
    gone = [s for s in whole if s not in keep]
    for sid in gone:
        _rmtree(store / "snapshots" / sid)
    if gone:  # deleting them on Windows took "read-only" off (_rmtree), which all links of a file share
        for f, st in _stored(store):
            if f.parent.name != "tmp" and st.st_mode & 0o200:
                try:
                    os.chmod(f, 0o444)
                except OSError:
                    pass
    out = {"removed": gone, "freed": 0, "damaged_lists": damaged}
    if damaged:
        _tell("The list of files of an earlier backup is damaged, so research brain can't tell what belongs to it and deletes "
              "nothing that was stored until that is settled. Your newer backups are not affected. The drive may be failing. If "
              "you don't need the damaged backup, delete its folder: " + ", ".join(str(store / "snapshots" / s) for s in damaged[:3])
              + (f" and {len(damaged) - 3} more there" if len(damaged) > 3 else "") + ".")
        return out
    freed = _sweep(store)
    try:  # half-made snapshot folders left by a run that was cut off
        for d in (store / "snapshots").iterdir():
            if d.name.startswith(".") and d.name.endswith(".partial") and time.time() - d.stat().st_mtime > 3600:
                _rmtree(d)
    except OSError:
        pass
    return {**out, "freed": freed}


def _stored(store: Path):
    """(path, stat) of every file in objects/, a run's own half-written ones in tmp too."""
    for d, _dirs, files in os.walk(store / "objects"):
        for f in files:
            try:
                yield Path(d, f), os.stat(os.path.join(d, f))
            except OSError:
                continue


def _sweep(store: Path, copied: set[str] = frozenset()) -> int:
    """Delete the bytes no snapshot lists. -> how many. While a list is damaged only `copied`: what a run that failed added."""
    used, damaged = set(), False
    for _sid, m in _lists(store):
        used.update(f["sha256"] for f in m["files"]) if m else None
        damaged = damaged or m is None
    freed = 0
    for f, st in list(_stored(store)):
        if (time.time() - st.st_mtime > 86400 if f.parent.name == "tmp" else f.name not in used and (f.name in copied or not damaged)):
            try:
                os.chmod(f, 0o600)
                f.unlink()
                freed += st.st_size
            except OSError:
                pass
    return freed


def _tell(text: str) -> None:
    """Told once in the window for as long as it says the same (server.py _notices)."""
    if text not in fsio.NOTICES:
        fsio.NOTICES.append(fsio.Notice(text, once=True))


def store_bytes(store: Path) -> int:
    return sum(st.st_size for _p, st in _stored(store))


# ---------------------------------------------------------------- a backup
def reachable(dest) -> bool:
    try:
        return bool(dest) and Path(dest).is_dir()
    except OSError:
        return False


def _drive_away(lib: Library, cfg: dict, dest) -> bool:
    """The folder is there and its drive is not: on Linux the folder a drive was mounted on stays when the drive is
    gone, and is then an ordinary one on this computer's own disk. The backup folder was on another drive when it was
    chosen or last used, is on the library's drive now, and has none of the backups in it. (Choosing it again takes it.)"""
    known = cfg.get("elsewhere") if "elsewhere" in cfg else (cfg.get("last") or {}).get("same_volume") is False
    return bool(known and str(dest) == cfg.get("destination") and same_volume(dest, lib.vault)
                and not snapshot_ids(store_dir(lib, dest)))


def run(lib: Library, dest=None, *, now: dt.datetime | None = None, progress=None, remember: bool = True) -> dict:
    """Back the library up to `dest` (default: the folder set in Settings). Returns the report, also kept as
    "last" in state/backup.json. Raises Skipped when the folder can't be reached, BackupError when the backup
    could not be made or did not check out (no snapshot is left then)."""
    state = Path(lib.vault) / "state"
    if os.path.lexists(state) and not state.is_dir():   # a link whose target is away: where to back up to is in there too
        raise _away(state, "the folder with the library's settings, chats and questions", "what it links to is not there")
    cfg = load_config(lib.vault)
    dest = dest or cfg.get("destination")
    started = now or _now()
    copied: set[str] = set()   # what this run adds to the store
    try:
        info = check_destination(lib, dest)
        if not reachable(info["path"]):
            raise Skipped(f"The backup folder {info['path']} can't be reached (is the drive connected?). "
                          "Nothing was backed up; research brain tries again later.")
        if _drive_away(lib, cfg, dest):
            raise Skipped(f"The drive of the backup folder {info['path']} is not connected: what is there now is an ordinary folder on "
                          "this computer's own drive. Nothing was backed up; research brain tries again later. To use that "
                          "folder all the same, choose it again in Settings, Library, Backup.")
        _there(lib)
        _part_ways(lib, dest)
        report = _run(lib, Path(info["path"]), started, progress, info["same_volume"], copied)
        report["same_volume"] = info["same_volume"]
    except Busy:
        raise
    except Skipped as e:
        if remember:
            save_config(lib.vault, {"skipped": {"at": _iso(started), "why": str(e)}, "error": None, "last_try": _iso(started)})
        raise
    except BackupError as e:
        if remember:
            save_config(lib.vault, {"error": {"at": _iso(started), "why": str(e)}, "skipped": None, "last_try": _iso(started)})
        raise
    except (_DestError, OSError) as e:
        e = e.err if isinstance(e, _DestError) else e
        gone = not reachable(dest) or _drive_away(lib, cfg, dest)
        full = diskspace.is_disk_full(e)
        if not gone:   # what was copied would fill the drive for nothing: the next run may be another library's, or smaller
            try:
                with _Lock(store_dir(lib, dest)):
                    _sweep(store_dir(lib, dest), copied)
            except (OSError, Busy):
                pass
        msg = (f"The backup folder {dest} went away during the backup. Nothing was kept from this run." if gone
               else f"The drive of the backup folder {dest} is full, or has too little room for this backup. Nothing was kept from "
                    "this run; the earlier backups are untouched. Free some room there or choose another folder." if full
               else f"The backup could not be written ({e.strerror or e}). Nothing was kept from this run.")
        if remember:
            why = {"at": _iso(started), "why": msg}
            save_config(lib.vault, {"skipped": why if gone else None, "error": None if gone else why, "last_try": _iso(started)})
        raise (Skipped(msg) if gone else BackupError(msg)) from e
    save_config(lib.vault, {"by": _me(lib), "let_go": None})
    if remember:
        known = {"elsewhere": not info["same_volume"]} if str(dest) == cfg.get("destination") else {}
        save_config(lib.vault, {**known, "last": report, "last_try": _iso(started), "skipped": None, "error": None})
    return report


def _run(lib: Library, dest: Path, started: dt.datetime, progress, same: bool, copied: set[str]) -> dict:
    t0 = time.monotonic()
    store = store_dir(lib, dest)
    for sub in ("objects", "snapshots"):
        (store / sub).mkdir(parents=True, exist_ok=True)
    readme = dest / FOLDER / "README.txt"
    if not readme.exists():
        try:
            readme.write_text(README, encoding="utf-8", newline="\n")
        except OSError:
            pass
    with _Lock(store):
        # The base of this run is the newest WHOLE snapshot (a folder with its manifest and the manifest's own
        # checksum; a run that was cut off leaves neither). It says which big files need not be read again, and what
        # there was of anything that can't be seen now.
        base = next((m for _sid, m in _lists(store) if m), {"files": []})
        prev = {(f["root"], f["path"]): f for f in base["files"]}
        folders, ids = _doc_folders(lib), _folder_ids(lib.vault, base)
        own = {k: {at for r, at in folders if r == k} | (MAY_LINK if k == "library" else set()) for k in lib.roots}
        trusted = {f["sha256"] for f in prev.values()}   # bytes a checked snapshot lists
        counts = {"links": 0, "temporary": 0, "unreadable": 0, "online_only": 0, "changed_while_reading": 0, "kept": 0}
        from .acquire import cloud_only
        entries, new, copied_files, copied_bytes, total = [], [], 0, 0, 0

        def keep(old: dict | None) -> bool:
            """What is there and can't be read now: the copy the last backup made stays listed, so thinning the old
            backups never drops the only copy of it."""
            if old and _have(store, old["sha256"], old["size"]):
                entries.append({**old, "kept_from": old.get("kept_from") or base.get("id", "")})
                counts["kept"] += 1
                return True
            return False
        torn: dict = {}   # notes wiped or cut short: {(folder, path): what is there now, when there is something in it}
        roots = {k: _resolve(v) for k, v in lib.roots.items()}
        # what can't fit is found out before it is copied: files of a size nothing stored has are new for certain
        had, fresh = {st.st_size for _p, st in _stored(store)}, set()
        for rname, root in lib.roots.items():
            for _rel, e in _walk(root, [p for k, p in roots.items() if k != rname], dict.fromkeys(counts, 0), [],
                                 SKIP_TOP if _same(root, lib.vault) else SKIP_TOP_OTHER, own[rname]):
                try:
                    st = e.stat(follow_symlinks=False)
                    if not cloud_only(st):
                        fresh.add(st.st_size)
                except OSError:
                    continue
        free = diskspace.free_bytes(store)
        if free is not None and sum(fresh - had) > free:
            raise _DestError(OSError(errno.ENOSPC, os.strerror(errno.ENOSPC)))
        done, ever = set(), set()   # what was dealt with, whatever came of it; what was listed at any look
        for look in range(LOOKS):   # until nothing new is there: a file renamed or moved meanwhile has another path now
            here, hidden, vanished, links, before = set(), [], [], [], len(done)
            seen = dict.fromkeys(counts, 0)
            for rname, root in lib.roots.items():
                others = [r for k, r in roots.items() if k != rname]
                unseen: list[str] = []
                for rel, e in _walk(root, others, seen, unseen, SKIP_TOP if _same(root, lib.vault) else SKIP_TOP_OTHER,
                                    own[rname], links):
                    key = (rname, rel)
                    here.add(key)
                    if key in done:
                        continue
                    old = prev.get(key)
                    try:
                        st = e.stat(follow_symlinks=False)
                        if cloud_only(st):
                            counts["online_only"] += 1
                            done.add(key)
                            keep(old)
                            continue
                        if (old and st.st_size >= BIG and old.get("size") == st.st_size and old.get("mtime_ns") == st.st_mtime_ns
                                and _have(store, old["sha256"], st.st_size)):
                            sha, size = old["sha256"], st.st_size       # unchanged: not read, not copied
                        else:
                            sha, size = _hash_file(e.path), st.st_size
                            if not _have(store, sha, size):
                                sha, size = _copy_in(store, e.path)     # (named by what was really written)
                                new.append((sha, size))
                                copied.add(sha)
                                copied_files += 1
                                copied_bytes += size
                            elif sha not in trusted:
                                # bytes already there that no checked snapshot lists (a run that was cut off left
                                # them): read back like this run's own before a snapshot may list them
                                new.append((sha, size))
                                trusted.add(sha)
                            if size != st.st_size:
                                counts["changed_while_reading"] += 1    # saved during the backup: listed as it was copied
                    except FileNotFoundError:
                        vanished.append(key)      # deleted or renamed since the folder was listed
                        continue
                    except OSError:
                        counts["unreadable"] += 1   # (Windows: another program has it locked)
                        done.add(key)
                        keep(old)
                        continue
                    done.add(key)
                    if (old and sha != old["sha256"] and rel.endswith(".md") and any(r == rname and rel.startswith(f"{at}/") for r, at in folders)
                            and (now := _torn(store, sha, old["sha256"])) is not None and keep(old)):
                        torn[key] = {"root": rname, "path": f"{rel}.cut-short", "size": size, "mtime_ns": st.st_mtime_ns, "sha256": sha} if now else None
                        continue
                    if (old and sha != old["sha256"] and not (rel.endswith(".md") and any(r == rname and rel.startswith(f"{at}/") for r, at in folders)) and _wiped(_obj(store, sha))
                            and not _wiped(_obj(store, old["sha256"])) and keep(old)):
                        torn[key] = None
                        continue
                    entries.append({"root": rname, "path": rel, "size": size, "mtime_ns": st.st_mtime_ns, "sha256": sha})
                    total += size
                    if progress and len(entries) % 50 == 0:
                        progress({"files": len(entries), "bytes": total, "copied_bytes": copied_bytes})
                hidden += [(rname, u) for u in unseen]
            # one of the app's own folders that is not there, though the last backup has files of it: they are away, not
            # deleted, unless they are in another folder now
            names, shas = {path.rsplit("/", 1)[-1] for _r, path in here}, {f["sha256"] for f in entries}
            away = [k for k, p in folders.items() if not os.path.isdir(p)
                    and any(r == k[0] and path.startswith(f"{k[1]}/") and path.rsplit("/", 1)[-1] not in names and f["sha256"] not in shas
                            for (r, path), f in prev.items())]
            hidden += away
            ever |= here
            if len(done) == before and not vanished:
                break
        for k in ("links", "temporary", "unreadable"):
            counts[k] += seen[k]

        def is_hidden(key) -> bool:
            return any(key[0] == r and (key[1] == u or key[1].startswith(f"{u}/")) for r, u in hidden)
        if vanished:    # names that never stood still (nothing is thinned then either)
            counts["changed_while_reading"] += len(vanished)
        elif look > 1 and len(done) == before:  # what was copied under a name it no longer has is here under its new one
            entries = [f for f in entries if (f["root"], f["path"]) in here or is_hidden((f["root"], f["path"]))]
        entries += [f for key, f in torn.items() if f and key in here]
        torn = {key: f for key, f in torn.items() if key in here}
        # (with nothing left of the whole documents folder but what is away, it is not the folder it was: _emptied)
        docs_there = not away or any(key in here for key in prev if key[0] == "documents" and key[1] != paths.DOCS_MARKER)
        there = here if docs_there else set(here), {f["sha256"] for f in entries}
        lost = _lost(base, prev, bool(load_config(lib.vault).get("let_go")), ids, {(f["root"], f["path"]): f for f in entries}, is_hidden)
        for name in list(lost):
            kept = [f for f in lost[name] if keep(f)]
            here.update((f["root"], f["path"]) for f in kept)
            lost[name] = len(kept)
        lost = {n: c for n, c in lost.items() if c}
        for key, old in prev.items():
            if key not in done and key not in here and (is_hidden(key) or vanished and key in ever):
                here.add(key)
                keep(old)
        total = sum(f["size"] for f in entries)
        _there(lib)   # (and none of them went away meanwhile)
        _emptied(lib, base, prev, there[0], {f["sha256"] for f in entries} if docs_there else there[1])
        # read back what this run wrote, from the destination, before anything says the backup exists
        for sha, size in new:
            if _hash_file(_obj(store, sha)) != sha:
                try:
                    os.chmod(_obj(store, sha), 0o600)
                    _obj(store, sha).unlink()
                except OSError:
                    pass
                raise BackupError("A file read back from the backup folder was not what was written to it. The drive "
                                  "may be failing. This backup was not kept; the earlier ones are untouched.")
        checked = _check_stored(lib, store, entries, dict(new), copied)
        missing = [f for f in entries if not _have(store, f["sha256"], f["size"])]
        if missing:
            raise BackupError(f"{len(missing)} file(s) are missing from the backup folder after writing. "
                              "This backup was not kept; the earlier ones are untouched.")
        if same_volume(dest, lib.vault) != same:   # the drive went away meanwhile, and its folder is an ordinary one now
            raise _DestError(OSError(errno.ENODEV, "the drive went away"))
        sid = started.strftime("%Y%m%d-%H%M%S")
        n = 2
        while (store / "snapshots" / sid).exists():
            sid, n = f"{started.strftime('%Y%m%d-%H%M%S')}-{n}", n + 1
        work = store / "snapshots" / f".{sid}.partial"
        if work.exists():
            _rmtree(work)
        try:
            work.mkdir(parents=True)
            browsable = _link_tree(store, work / "files", entries)
            sid = _finish(store, work, sid, started, lib, browsable, entries, total, counts, checked, ids)
        except BaseException:   # the drive filled up while the list was written: no half snapshot folder stays
            try:
                _rmtree(work)
            except OSError:
                pass
            raise
        try:
            read_manifest(store, sid)
        except BackupError:
            _rmtree(store / "snapshots" / sid)
            raise BackupError("The list of files read back from the backup folder was not what was written to it. The drive "
                              "may be failing. This backup was not kept; the earlier ones are untouched.")
        pruned = {"removed": [], "freed": 0, "damaged_lists": []} if vanished else prune(store, started)
        return {
            "ok": True, "id": sid, "at": _iso(started), "destination": str(dest), "store": str(store),
            "files": len(entries), "bytes": total, "copied_files": copied_files, "copied_bytes": copied_bytes,
            "unchanged_files": len(entries) - copied_files, "left_out": counts, "links": sorted(links)[:50], "browsable": browsable,
            **checked, "removed": pruned["removed"], "freed": pruned["freed"],
            "damaged_lists": pruned["damaged_lists"], "torn": sorted(rel for _r, rel in torn),
            "away": sorted({fsio.plain(folders[k]) for k in away} | {fsio.plain(p) for p in folders_gone(lib.vault)}),
            "lost": lost, "snapshots": len(snapshot_ids(store)), "store_bytes": store_bytes(store),
            "seconds": round(time.monotonic() - t0, 2),
        }


def _check_stored(lib: Library, store: Path, entries: list[dict], new: dict, copied: set[str]) -> dict:
    """Read some of what earlier backups stored again: {"checked_files", "checked_bytes", "verified", "mended": [files copied
    again from the library], "damaged": [files of which no good copy is left in any backup], "damaged_version": [files of
    which one version is bad or missing and another is good]}. new: {SHA-256: size} of what this run read back; copied:
    those of it that were not in the store."""
    names: dict[str, list] = {}
    for f in entries:
        names.setdefault(f["sha256"], []).append(f)
    stored, sizes = [], dict(new)
    for p in (store / "objects").glob("[0-9a-f][0-9a-f]/*"):
        try:
            if p.name not in new:
                st = p.stat()
                stored.append((st.st_mtime_ns, p.name, p))
                sizes[p.name] = st.st_size
        except OSError:
            continue
    out = {"checked_files": 0, "checked_bytes": 0, "verified": True, "mended": [], "damaged": [], "damaged_version": []}
    bad: set[str] = set()
    again: dict[str, str] = {}   # what was gone bad or missing and is good again: {SHA-256: the file's name}
    for _at, sha, p in sorted(stored):
        if out["checked_bytes"] >= CHECK:
            if sha in names:
                out["verified"] = False
            continue
        out["checked_files"] += 1
        out["checked_bytes"] += sizes[sha]
        try:
            right = _hash_file(p) == sha
        except OSError:
            right = False
        if right:
            try:
                os.utime(p)
            except OSError:
                pass  # (it is read again next time)
        elif sha in names and _mend(lib, store, p, sha, names[sha]):
            again[sha] = f"{names[sha][0]['root']}/{names[sha][0]['path']}"
        else:
            bad.add(sha)
    out["verified"] = out["verified"] and not any(sha in names for sha in bad)
    lost, good = set(), set()
    for sid, m in [(None, {"files": entries}), *_lists(store)]:
        for f in m["files"] if m else ():
            sha, name = f["sha256"], f"{f['root']}/{f['path']}"
            (lost if sha in bad or sizes.get(sha) != f["size"] else good).add(name)
            if sid and sha in copied:   # an earlier backup lists it, and it had to be copied: it was missing
                again.setdefault(sha, name)
            if sid and sha in again and m.get("browsable"):
                _relink(store, sid, f)
    out["mended"] = sorted(again.values())
    out["damaged"], out["damaged_version"] = sorted(lost - good), sorted(lost & good)
    if again or lost:
        def some(files):
            return ", ".join(f.split("/", 1)[1] for f in files[:5]) + (f" and {len(files) - 5} more" if len(files) > 5 else "")
        _tell("The drive of your backup may be failing: some of what it held has gone bad or is missing."
              + (f" Copied again from your library: {some(out['mended'])}." if again else "")
              + (f" One version is lost, and another one is good, of: {some(out['damaged_version'])}." if out["damaged_version"] else "")
              + (f" No good copy is left in the backup of: {some(out['damaged'])}. Look whether your library still has them, and choose "
                 "another folder in Settings, Library, Backup." if out["damaged"] else ""))
    return out


def _relink(store: Path, sid: str, f: dict) -> None:
    """A file in the folder of an earlier snapshot, linked to the good copy: it was a link to the bad one."""
    dst = fsio.long(store / "snapshots" / sid / "files" / f["root"] / _local(f["path"]))
    tmp = dst.with_name(f".{f['sha256'][:16]}.partial")
    try:
        _link(_obj(store, f["sha256"]), tmp)
    except OSError:
        return
    try:
        try:
            os.chmod(dst, 0o600)   # (Windows replaces no read-only file)
        except OSError:
            pass
        fsio.replace(tmp, dst)
    except OSError:
        pass
    try:
        tmp.unlink()               # still there when it could not be replaced, or was the same file already
    except OSError:
        pass


def _mend(lib: Library, store: Path, bad: Path, sha: str, files: list[dict]) -> bool:
    """A stored file that is no longer what its name says, copied again from the library if it is still the same there."""
    aside = bad.with_name(f"{sha}.bad")
    try:
        os.chmod(bad, 0o600)
        fsio.replace(bad, aside)
    except OSError:
        return False
    for f in files:
        try:
            good = _copy_in(store, fsio.long(lib.roots[f["root"]] / _local(f["path"])))[0] == sha
        except OSError:
            continue
        if good:
            try:
                aside.unlink()
            except OSError:
                pass  # held just now: the good copy has its place, whatever becomes of this one
            return True
    fsio.replace(aside, bad)
    return False


def _finish(store: Path, work: Path, sid: str, started, lib, browsable: bool, entries: list, total: int, counts: dict,
            checked: dict, ids: dict) -> str:
    """Write the manifest and its checksum into the work folder, then give the folder its name: the one step
    that makes a snapshot exist. Before it there is no snapshot; after it there is a whole one."""
    manifest = {
        "format": FORMAT, "id": sid, "at": _iso(started), "app_version": __version__, "library": lib.name, "by": _me(lib),
        "roots": {k: fsio.plain(v) for k, v in lib.roots.items()}, "browsable": browsable,
        "totals": {"files": len(entries), "bytes": total},
        "left_out": counts, "verified": checked["verified"], "app_folders": ids, "files": entries,
    }
    raw = json.dumps(manifest, ensure_ascii=False, indent=0).encode("utf-8")
    fsio.write_atomic(work / "manifest.json", raw)
    fsio.write_atomic(work / "manifest.sha256", hashlib.sha256(raw).hexdigest() + "  manifest.json\n")
    fsio.replace(work, store / "snapshots" / sid)
    fsio.fsync_dir(store / "snapshots")
    return sid


def _link_tree(store: Path, files: Path, entries: list[dict]) -> bool:
    """The snapshot as folders and files, each a hard link to its bytes in objects/. On a drive without hard
    links the first one fails: no tree is made (False) and Restore is how the files come back."""
    made = 0
    for f in entries:
        dst = fsio.long(files / f["root"] / _local(f["path"]))
        try:
            dst.parent.mkdir(parents=True, exist_ok=True)
            _link(_obj(store, f["sha256"]), dst)
            made += 1
        except OSError:
            if not made:
                shutil.rmtree(files, ignore_errors=True)
                return False
            # one file that can't be linked (a name this drive refuses, too many links to one file): it is still
            # in objects/ and in the manifest, only not shown in this folder
    return bool(made) or not entries


# ---------------------------------------------------------------- checking and restoring
def verify(store: Path, snap_id: str) -> dict:
    """Read every file of a snapshot from the backup folder and compare its SHA-256 with the manifest."""
    m = read_manifest(store, snap_id)
    bad, missing, seen = [], [], {}
    for f in m["files"]:
        sha = f["sha256"]
        if sha not in seen:
            p = _obj(store, sha)
            try:
                seen[sha] = "ok" if _hash_file(p) == sha else "bad"
            except OSError:
                seen[sha] = "missing"
        if seen[sha] != "ok":
            (bad if seen[sha] == "bad" else missing).append(f"{f['root']}/{f['path']}")
    return {"ok": not bad and not missing, "id": snap_id, "files": len(m["files"]), "damaged": bad, "missing": missing}


def _check_target(into, store: Path, live: list[Path], m: dict) -> Path:
    raw = str(into or "").strip()
    if not raw:
        raise BackupError("Choose a new folder to restore into.")
    t = Path(raw).expanduser()
    if not t.is_absolute():
        raise BackupError("Give the folder's whole path.")
    for root in live:
        if _inside(t, root) or _inside(root, t):
            raise BackupError("A backup is never restored over the library you are using, or into it. "
                              "Choose a new, empty folder somewhere else.")
    if _inside(t, store.parent.parent) or _inside(store, t):
        raise BackupError("Choose a folder outside the backup folder.")
    if t.exists():
        if not t.is_dir():
            raise BackupError("That is a file, not a folder.")
        if (t / NOT_FINISHED).exists():
            raise BackupError("That folder holds a restore that was cut off, so not everything is in it. Delete the folder and "
                              "restore again, or choose another new folder.")
        if any(x.name not in SKIP_NAMES for x in t.iterdir()):
            raise BackupError("That folder already has things in it. A backup is restored into a new, empty folder, "
                              "so nothing is ever overwritten.")
    need, free = sum(f["size"] for f in m["files"]), diskspace.free_bytes(t)
    if free is not None and free < need:
        raise BackupError(f"There is not enough room for this backup: it needs {human(need)}, and the drive of {t} has {human(free)} "
                          "free. Free some room there, or choose a folder on another drive. Nothing was restored.")
    return t


def restore(store: Path, snap_id: str, into, *, live: list[Path] | None = None, progress=None) -> dict:
    """Put the snapshot into the new folder `into` (<into>/library, <into>/documents, <into>/papers), then read
    every restored file again and compare its hash with the manifest. `live`: folders that must not be touched
    (the library in use). Returns the report, also written to <into>/restore-report.json."""
    store = Path(store)
    with _Lock(store, needed=False):
        try:
            return _restore(store, snap_id, into, live, progress)
        except OSError as e:
            why = "the drive it is on is full" if diskspace.is_disk_full(e) else e.strerror or e
            raise BackupError(f"The restore stopped halfway: {why}. Not everything is in {into}: delete that folder"
                              + (", free some room (or choose a folder on another drive)" if diskspace.is_disk_full(e) else "")
                              + " and restore again.") from e


def _restore(store: Path, snap_id: str, into, live, progress) -> dict:
    m = read_manifest(store, snap_id)
    target = _check_target(into, store, [Path(p) for p in (live or [])], m)
    try:
        target.mkdir(parents=True, exist_ok=True)
        (target / NOT_FINISHED).write_text("research brain is restoring a backup into this folder. If it is no longer running, "
                                           "the restore was cut off and not everything is here: delete this folder and restore "
                                           "again.\n", encoding="utf-8")
    except OSError as e:
        raise BackupError(f"That folder couldn't be made ({e.strerror or e}).")
    from .vaultzip import _new_file
    failed, restored, nbytes, renamed, numbers = [], [], 0, [], {}
    for i, f in enumerate(m["files"]):
        held = f["root"] == "library" and f["path"] in [f"state/{n}" for n in POINTERS]
        dst = fsio.long(target / f["root"] / (f["path"] + HOLD if held else _local(f["path"])))
        try:
            dst.parent.mkdir(parents=True, exist_ok=True)
            with open(_obj(store, f["sha256"]), "rb") as fin, _new_file(dst, numbers) as out:
                dst = Path(out.name)   # ("sheath 2.md", where "Sheath.md" is the same name to this disk)
                shutil.copyfileobj(fin, out, 1 << 20)
                out.flush()
                os.fsync(out.fileno())
            try:
                os.utime(dst, ns=(f.get("mtime_ns") or time.time_ns(), f.get("mtime_ns") or time.time_ns()))
            except OSError:
                pass
            restored.append((f, dst))
            now = fsio.plain(dst)[len(fsio.plain(target / f["root"])) + 1:].replace(os.sep, "/")
            if not held and now != f["path"]:
                renamed.append({"file": f"{f['root']}/{f['path']}", "as": f"{f['root']}/{now}"})
        except OSError as e:
            if diskspace.is_disk_full(e):
                raise
            failed.append({"file": f"{f['root']}/{f['path']}", "why": f"could not be written ({e.strerror or e})"})
        if progress and i % 50 == 0:
            progress({"files": i + 1, "of": len(m["files"])})
    for f, dst in restored:  # the check: every restored file, read again from where it was put
        try:
            ok = os.stat(dst).st_size == f["size"] and _hash_file(dst) == f["sha256"]
        except OSError:
            ok = False
        if ok:
            nbytes += f["size"]
        else:
            failed.append({"file": f"{f['root']}/{f['path']}", "why": "does not match the backup's checksum"})
    verified = len(restored) - sum(1 for x in failed if x["why"].startswith("does not match"))
    adjusted = _repoint(target, m) if (target / "library").is_dir() else []
    report = {
        "ok": not failed, "id": snap_id, "at": m.get("at") or "", "into": str(target), "files": len(m["files"]),
        "verified": verified, "bytes": nbytes, "failed": failed[:200], "failed_count": len(failed),
        "renamed": renamed[:200], "renamed_count": len(renamed),
        "adjusted": adjusted, "library": str(target / "library"),
        "left_out": m.get("left_out") or {},
    }
    try:
        fsio.write_atomic(target / "restore-report.json", json.dumps(report, ensure_ascii=False, indent=1))
    except OSError:
        pass
    try:
        (target / NOT_FINISHED).unlink()
    except OSError:
        pass
    return report


def _repoint(target: Path, m: dict) -> list[str]:
    """After the check: make the restored library point at the restored folders, not at the ones it was copied
    from (state/library.json and state/papers.json name folders by their full path). Until here those files are there
    under another name only (HOLD). -> the files changed."""
    lib = target / "library"
    old = {k: Path(v) for k, v in (m.get("roots") or {}).items() if k in ROOTS}
    new = {k: target / k for k in old}
    changed = []

    def moved(p: str) -> Path | None:
        """Where a folder of the old library is in the restored one (None: it was not part of the backup)."""
        for k in ("papers", "documents", "library"):
            if k in old and _inside(Path(p), old[k]):
                try:
                    return new[k] / _resolve(p).relative_to(_resolve(old[k]))
                except ValueError:
                    return new[k]
        return None

    def settle(p: Path, data=None) -> None:
        """The file under its own name: with `data` in it, else as it was in the backup."""
        kept = p.with_name(p.name + HOLD)
        if data is not None:
            paths.write_json_atomic(p, data)
            changed.append(f"library/state/{p.name}")
            kept.unlink(missing_ok=True)
        elif kept.exists():
            fsio.replace(kept, p)

    def held(p: Path):
        try:
            return json.loads(p.with_name(p.name + HOLD).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None

    docs = new["documents"] if "documents" in new else None
    cfg = lib / "state" / paths.LIBRARY_CONFIG
    was = held(cfg)
    cur = was.get("documents") if isinstance(was, dict) else None
    if docs is None:
        docs = (moved(cur) if cur else None) or lib
    if (lib / "state").is_dir():
        settle(cfg, {"documents": str(docs)} if cur != str(docs) else None)
    mark = docs / paths.DOCS_MARKER
    if mark.is_file():
        try:
            d = json.loads(mark.read_text(encoding="utf-8"))
            d["library"] = str(lib)
            paths.write_json_atomic(mark, d)
            changed.append(str(mark.relative_to(target)).replace(os.sep, "/"))
        except (OSError, ValueError, TypeError):
            pass
    pj = lib / "state" / "papers.json"
    pc = held(pj)
    folder = pc.get("folder") if isinstance(pc, dict) else None
    if folder:
        to = moved(folder)
        if to is None:
            pc.pop("folder", None)  # a folder that was not backed up: the restored library uses its own
        else:
            pc["folder"] = str(to)
    settle(pj, pc if folder else None)
    # a move of the papers folder that was cut short is finished at the next start (unfinished.py): in the new folder
    uf = lib / "state" / "unfinished.json"
    jobs = held(uf)
    if isinstance(jobs, dict) and any("papers folder" in k for k in jobs):
        left = {}
        for key, job in jobs.items():
            if isinstance(job, list) and job[:1] == ["papers folder"]:
                to = moved(str(job[1].get("to")))
                if to is None:
                    continue
                job = ["papers folder", {"to": str(to)}]
                key = json.dumps(job, ensure_ascii=False, sort_keys=True)
            left[key] = job
        settle(uf, left)
    else:
        settle(uf)
    # The restored copy does not go on backing up by itself: opened beside the library it came from, its daily
    # backup would land in the same place and the thinning (one a day) could drop the other's. It keeps its id,
    # so choosing the same folder again (after a lost disk) continues the same history (store_dir, _settle_id); it asks first.
    bj = lib / "state" / CONFIG
    bc = held(bj)
    settle(bj, ({"id": bc["id"]} if bc.get("id") else {}) if isinstance(bc, dict) and (set(bc) - {"id"}) else None)
    return changed


# ---------------------------------------------------------------- status and the schedule
def next_run(cfg: dict, now: dt.datetime | None = None) -> dt.datetime | None:
    """When the next scheduled backup is due (None: backups are not set up; `now` when there is none yet)."""
    if cfg.get("choice") != "set" or not cfg.get("destination"):
        return None
    now = now or _now()
    # (one dated in the future was made while the clock was wrong)
    last, tried = (t if t and t <= now + dt.timedelta(hours=1) else None for t in (_when((cfg.get("last") or {}).get("at")), _when(cfg.get("last_try"))))
    due = last + dt.timedelta(seconds=EVERY) if last else now
    if tried and (not last or tried > last):  # the last try didn't make a backup: not before RETRY has passed
        due = max(due, tried + dt.timedelta(seconds=RETRY))
    return due


def overdue(vault, now: dt.datetime | None = None) -> str | None:
    """What the window has to tell about backups that are not made: at once when one failed, after OVERDUE when only its
    folder is away. The same words for as long as it lasts, so it is told once (server.py _notices)."""
    cfg = load_config(vault)
    failed = cfg.get("error") or cfg.get("skipped")
    if cfg.get("choice") != "set" or not failed:
        return None
    last = _when((cfg.get("last") or {}).get("at"))
    if last and not cfg.get("error") and (now or _now()) - last < dt.timedelta(seconds=OVERDUE):
        return None
    return ("Your library has not been backed up " + (f"since {last.day} {last:%B %Y}" if last else "yet") + f". {failed.get('why')} "
            "Settings, Library, Backup shows more.")


def status(lib: Library, notes: int | None = None) -> dict:
    cfg = load_config(lib.vault)
    choice = cfg.get("choice") if cfg.get("choice") in ("set", "off", "later") else None
    dest = cfg.get("destination") if choice == "set" else None
    now = _now()
    ask = False
    if choice is None:
        ask = notes is None or notes > 0     # an empty library has nothing to lose yet
    elif choice == "later":
        after = _when(cfg.get("ask_after"))
        ask = after is None or now >= after
    due = next_run(cfg, now)
    out = {
        "choice": choice, "destination": dest, "ask": ask, "every_hours": EVERY // 3600,
        "reachable": reachable(dest) and not _drive_away(lib, cfg, dest) if dest else None,
        "same_volume": bool(dest) and same_volume(dest, lib.vault),
        "last": cfg.get("last") if choice == "set" else None,
        "skipped": cfg.get("skipped") if choice == "set" else None,
        "error": cfg.get("error") if choice == "set" else None,
        "overdue": overdue(lib.vault, now),
        "next": _iso(due) if due else None, "due": bool(due and due <= now),
        "ask_after": cfg.get("ask_after") if choice == "later" else None,
        "folders": {k: fsio.plain(v) for k, v in lib.roots.items()},
    }
    if dest:
        out["store"] = str(store_dir(lib, dest))
    return out


class Scheduler:
    """A backup a day while the app runs, and at once after a start when one was missed. tick() does one check
    (and the backup, in the calling thread); start() runs tick() on a background thread, so the app never waits
    for a backup. An unreachable destination is a calm skip, tried again RETRY later."""

    def __init__(self, lib_fn, *, first: float = 45.0, every: float = 60.0, on_done=None):
        self.lib_fn, self.first, self.every, self.on_done = lib_fn, first, every, on_done
        self.running: dict | None = None    # {"what": "backup", "since": iso, "files": n, ...} while one runs
        self._busy = threading.Lock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def due(self, now: dt.datetime | None = None) -> bool:
        now = now or _now()
        due = next_run(load_config(self.lib_fn().vault), now)
        return bool(due and due <= now)

    def tick(self, now: dt.datetime | None = None) -> str | None:
        """-> "done", "skipped", "failed", "busy" (another window is making it), or None when no backup was due."""
        if not self.due(now):
            return None
        return self.backup(now=now)[0]

    def backup(self, now: dt.datetime | None = None, dest=None) -> tuple[str, dict | str]:
        """Run one backup now. -> ("done", report) | ("skipped" | "failed" | "busy", message)."""
        if not self._busy.acquire(blocking=False):
            return "busy", "A backup is already running."
        try:
            self.running = {"what": "backup", "since": _iso(_now()), "files": 0, "bytes": 0, "copied_bytes": 0}
            try:
                rep = run(self.lib_fn(), dest, now=now, progress=lambda p: self.running.update(p))
                out = ("done", rep)
            except Busy as e:
                out = ("busy", str(e))
            except Skipped as e:
                out = ("skipped", str(e))
            except BackupError as e:
                out = ("failed", str(e))
            except Exception as e:  # never let a backup take the scheduler down
                paths.log(f"backup failed: {e!r}")
                save_config(self.lib_fn().vault, {"error": {"at": _iso(_now()), "why": f"The backup failed ({e.__class__.__name__})."},
                                                  "last_try": _iso(_now())})
                out = ("failed", f"The backup failed ({e.__class__.__name__}).")
        finally:
            self.running = None
            self._busy.release()
        if self.on_done:
            try:
                self.on_done(*out)
            except Exception:
                pass
        return out

    def start(self) -> None:
        if self._thread or os.environ.get("RB_BACKUP_SCHEDULER", "1") == "0":
            return

        def loop():
            if self._stop.wait(self.first):
                return
            while True:
                try:
                    self.tick()
                except Exception as e:
                    paths.log(f"backup scheduler: {e!r}")
                if self._stop.wait(self.every):
                    return
        self._thread = threading.Thread(target=loop, daemon=True, name="rb-backup")
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
