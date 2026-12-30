"""Whole-library zip export and import (moving to a new laptop, sharing a copy, a manual backup).

Export: every file that belongs to the library: the documents (Papers/, Notes/, Questions/, Highlights/,
Topics/, and PDFs/ unless left out; app/layout.py) and the app's own data (text/, state/, memory/, cards/, your
citation styles in styles/, and of .index/ what was made for you: stateshape.IN_INDEX), plus research_brain-export.json
(app version, schema, counts). Derived or disposable folders (the rest of .index/, .trash/, .versions/, exports/,
backups/, .git/) are left out; the app rebuilds .index/ on start.
This is a full backup: private notes (app/privacy.py) are included, and so are state/privacy.json and the AI
audit log (state/ai_log.jsonl). Only reading-list exports (app/export.py) leave private notes out.
What is never in it: the per-user data folder's own files (settings.json with the paper-database keys and the
browser extension's key hash, the local access token, the logs). They are outside every library, and _private_files
keeps them out even when a papers folder was pointed at that folder. export_warning() is the one text that says
all this to the person before an export (the app and the command line both show it). With a passphrase the zip
is encrypted (app/vaultcrypt.py); the import decrypts it to a temp file first and then imports the zip as usual.

Import: only into a NEW, EMPTY vault (a new profile), never on top of an existing library, so nothing can
be overwritten. Every entry is checked before anything is written:
- no absolute paths, drive letters, ".." (with either slash), NUL bytes, or symlinks (zip-slip);
- the resolved destination must stay inside the target folder;
- only known top-level folders are extracted, of state/ only the files named in STATE_FILES and STATE_DIRS
  that hold what the app's own do (stateshape.py), and of styles/ only citation styles that can be used
  (cite.check_style); others are skipped and reported;
- caps on entry count, per-file and total uncompressed size, and compression ratio (zip bombs).
A zip whose files all sit under one top folder (e.g. "vault/notes/...") is accepted too, and so is a zip
from before the readable layout (notes/, pdfs/, topics/): the library is upgraded when it is first opened
(app/migrate.py). The documents of an imported library go to its documents folder (app/paths.py).
"""
from __future__ import annotations

import datetime as dt
import json
import os
import re
import shutil
import stat
import struct
import unicodedata
import zipfile
from pathlib import Path, PurePosixPath

from . import __version__, diskspace, migrate, stateshape, vaultcrypt
from .layout import DOC_DIRS, PDFS_DIR, TYPE_DIRS

MANIFEST = "research_brain-export.json"
APP_DIRS = ("text", "state", "memory", "cards", "attachments", "styles")  # the library folder's own data
LEGACY_DIRS = ("notes", "pdfs", "topics")  # zips from before the readable layout
EXPORT_DIRS = (*DOC_DIRS, *APP_DIRS)
TOP_DIRS = (*EXPORT_DIRS, *LEGACY_DIRS)
NOTE_DIRS = (*TYPE_DIRS.values(), "notes")
# where this computer keeps things (absolute paths: the papers folder, the documents folder, linked folders of
# PDFs, the folder for backups): meaningless on another one, so not exported
LOCAL_STATE = ("papers.json", "library.json", "linked.json", "backup.json")
# What a zip may bring into state/: what you made or decided, and what was found for it. Anything else stays out and is
# named, LOCAL_STATE first of all: a zip from someone else could point those folders anywhere (move the documents
# into a folder it chose, back the whole library up to one, sweep ~ into the next export, serve /etc files). A new file
# of the app in state/ belongs on this list only when it points at no place, starts nothing and allows nothing.
STATE_FILES = frozenset((
    "meta.json",                                            # the library's format
    "review.json", "engagement.json",                       # your reading and reviews
    "ui.json",                                              # how the pages look
    "privacy.json",                                         # what is private by default (see confirm_again, more_open)
    "private_seen.json",                                    # what was private (keeps more private, never less)
    "region_names.json", "region_ai_names.json", "region_made_names.json", "region-names-asked.json",
    "subsections.json", "placed.json",                      # your regions
    "not_duplicates.json", "details-checked.json", "block-repairs.json",  # decided or done once
    "acquire.json", "access.json", "ref-explorer-cache.json",  # what was found online for your papers
    "finder.json", "novelty.json",                          # searches and research runs, finished or cut off: none goes on by itself
    "ai_log.jsonl", "ai_log.1.jsonl", "ai_replies.jsonl", "ai_replies.1.jsonl"))  # what was sent to an AI
STATE_DIRS = {"chats": r".+\.json", "questions": r".+\.json", "ai-summaries": r".+\.json", "novelty-ckpt": r".+\.json",
              "weeks": r"settings\.json|activity(?:\.1)?\.jsonl|\d{4}-W\d\d\.json"}  # {folder: the names in it}
SKIP_DIRS = {".index", ".trash", ".git"}  # (the app's own exports/ and backups/ are not in EXPORT_DIRS; such a folder in Notes/ is yours)
MAX_STYLES = 200  # citation styles of yours: each is read and tried out, and a page's list of them is made of all
MAX_ENTRIES = int(os.environ.get("RB_IMPORT_MAX_ENTRIES", "200000"))
MAX_TOTAL = int(os.environ.get("RB_IMPORT_MAX_GB", "50")) << 30
MAX_FILE = int(os.environ.get("RB_IMPORT_MAX_FILE_MB", "1024")) << 20
MAX_RATIO = 200  # uncompressed / compressed, per entry over 1 MB


class ZipImportError(ValueError):
    def __init__(self, message: str, status: int = 400):
        # (a zip is taken in whole or not at all: import_zip unpacks beside the library and moves it in at the end)
        super().__init__(message.rstrip(".") + ". Nothing was imported.")
        self.status = status


class ExportError(OSError):
    """An export that would leave out what it can't open: refused, and str() says why. A file that says it holds the whole
    library and doesn't is found out when the old computer is gone."""

    def __init__(self, path, what: str, e: OSError | None = None):
        super().__init__(f"{path}, {what}, can't be opened" + (f" ({e.strerror or e})" if e else "") + ". If it is on another drive, "
                         "connect the drive; if another program is using it, close that; if it was moved or renamed just now, try "
                         "again. Nothing was exported.")


def _now() -> str:
    return dt.datetime.now().astimezone().isoformat(timespec="seconds")


# ---------------------------------------------------------------- export
# the per-user data folder's own files (app/paths.py, app/apikeys.py, app/extkeys.py): keys, key hashes, the
# local access token, logs. Never part of a library, so never part of an export.
DATA_FILES = ("settings.json", "settings.json.lock", "libraries.json", "local-token", "storage.log", "app.log")


def _private_files() -> set[str]:
    from . import paths
    try:
        d = paths.user_data_dir().resolve()
    except OSError:
        return set()
    return {os.path.normcase(str(d / n)) for n in DATA_FILES}


def export_warning(include_pdfs: bool = True, vault: Path | None = None) -> dict:
    """What a person is told before an export, in one place (the app shows it from GET /api/vault/export/plan,
    the command line prints it). Every sentence here is checked by tests/test_vault_export_crypt.py."""
    contains = ("your papers, notes, questions and highlights, including the ones marked private; "
                + ("your PDFs; " if include_pdfs else "")
                + "the text read from your papers; photos and images in notes; your regions; your chats with the "
                "AI and its memory; research directions and the connections an AI found; review history and cards; "
                "your citation styles; and the record of what was sent to the AI.")
    return {
        "title": "Export the whole library",
        "contains": "In the file: " + contains,
        "pdfs": "" if include_pdfs else "Your PDFs are left out.",
        "readable": "Anyone who gets this file can read all of it, unless you set a passphrase.",
        "not_included": "Not in the file: what is in the trash, earlier versions of your notes, animations made in a "
                        "chat, and websites you exported. A backup (Settings, Library, Backup) holds all of these but "
                        "the websites. Also not in the file, because it belongs to this computer: PDFs in folders of "
                        "your own that you linked, where your folders are, the app's settings, your slide templates, "
                        "your keys for the paper databases, the browser extension's, and this computer's access token.",
        "beside": _left_out_words(vault) if vault else "",  # what of yours lies there and is left out
        "passphrase": "A passphrase encrypts the file. It cannot be recovered if you forget it: without it the "
                      "file cannot be opened.",
        "no_passphrase": "No passphrase: the file can be read by anyone who has it.",
        "encrypted_ext": vaultcrypt.EXT,
    }


def iter_files(vault: Path, include_pdfs: bool = True):
    """(file, its name in the zip) of all that belongs in an export. Raises ExportError for a folder that is away or can't
    be listed, paths.FolderGone for one that held notes or regions."""
    from . import paths
    from .papers import REMOVED, folder_for
    from .snapshots import folders_gone
    vault = Path(vault)
    docs = paths.documents_dir(vault)
    private = _private_files()

    def unlisted(e: OSError):
        raise ExportError(e.filename, "a folder of your library", e)
    if not docs.is_dir():
        raise ExportError(docs, "your documents folder")
    if gone := folders_gone(vault):
        raise paths.FolderGone(gone[0])
    for top in EXPORT_DIRS:
        if top == PDFS_DIR and not include_pdfs:
            continue
        # the papers folder may live elsewhere (app/papers.py); in the zip it is PDFs/
        base = folder_for(vault) if top == PDFS_DIR else (docs / top if top in DOC_DIRS else vault / top)
        if not base.is_dir():
            if top == PDFS_DIR and base != docs / PDFS_DIR:  # (one you chose; the library's own is made with the first PDF)
                raise ExportError(base, "the folder with your PDFs")
            continue
        for root, dirs, files in os.walk(base, onerror=unlisted):
            dirs[:] = sorted(d for d in dirs if not d.startswith(".")
                             and not (top == PDFS_DIR and d == REMOVED))
            for f in sorted(files):
                p = Path(root) / f
                if p.is_symlink() or f.endswith(".tmp") or f.startswith("."):
                    continue
                # state/library.json itself, not a file that shares the name further in: the chat about the
                # whole library is state/chats/library.json, and it belongs in the export
                if top == "state" and f in LOCAL_STATE and Path(root) == base:
                    continue
                # (a damaged one that was set aside, settings.json.corrupt-<time>, holds the same keys: fsio.set_aside)
                own = f.split(".corrupt-")[0]
                if own in DATA_FILES and os.path.normcase(str(p.resolve().with_name(own))) in private:
                    continue
                yield p, f"{top}/{p.relative_to(base).as_posix()}"
    for name in stateshape.IN_INDEX:
        p = vault / ".index" / name
        if p.is_file() and not p.is_symlink():
            yield p, f".index/{name}"


def left_out(vault: Path) -> dict:
    """What lies in the library's folders and is no part of an export, for the person to know: {"names": files and folders
    beside the library's own, "links": how many links are not followed, "hidden": how many files and folders are left out
    for their name}."""
    from . import paths
    from .snapshots import SKIP_NAMES, SKIP_TOP
    vault, names, links, hidden = Path(vault), set(), 0, 0
    docs = paths.documents_dir(vault)
    for top in {vault, docs}:
        own = {*(EXPORT_DIRS if top == vault else DOC_DIRS), *SKIP_TOP, *SKIP_NAMES}
        try:
            names |= {p.name for p in top.iterdir() if p.name not in own and not p.name.startswith(".")
                      and p not in (vault, docs)}
        except OSError:
            continue
    for name in DOC_DIRS:
        for root, dirs, files in os.walk(docs / name):
            links += sum(os.path.islink(os.path.join(root, f)) for f in (*dirs, *files))
            hidden += sum(f not in SKIP_NAMES and (f.startswith(".") or f.endswith(".tmp") and f in files) for f in (*dirs, *files))
            dirs[:] = [d for d in dirs if not d.startswith(".")]
    return {"names": sorted(names), "links": links, "hidden": hidden}


def _left_out_words(vault: Path) -> str:
    got = left_out(vault)
    names, links = got["names"], got["links"]
    said = [", ".join(f"“{n}”" for n in names[:6]) + (f" and {len(names) - 6} more" if len(names) > 6 else "")
            + f", which {'is' if len(names) == 1 else 'are'} in your library's folder beside the ones research brain keeps"] if names else []
    if links:
        said.append(f"{links} link{'' if links == 1 else 's'} (what a link points at is somewhere else)")
    if got["hidden"]:
        said.append(f"{got['hidden']} file{'' if got['hidden'] == 1 else 's'} or folder{'' if got['hidden'] == 1 else 's'} whose name "
                    "starts with a dot or ends in .tmp")
    return f"Also not in the file: {'; and '.join(said)}." if said else ""


def plan_export(vault: Path, include_pdfs: bool = True, include_online: bool = False, copies: int = 1,
                where: Path | None = None) -> dict:
    """What a zip export would take, read from the files' sizes only (nothing is opened, so nothing in OneDrive
    is downloaded): {"files", "bytes", "online": PDFs that are online only, "online_bytes", "free", "room"}.
    Online-only PDFs are left out unless include_online (then they're downloaded for the zip, and counted).
    `copies`: how many times the zip's size must fit on the disk at once (a download: the zip, then your copy)."""
    from . import diskspace
    from .acquire import cloud_only
    files, total, online, online_bytes = 0, 0, 0, 0
    for p, rel in iter_files(vault, include_pdfs):
        try:
            st = p.stat()
        except OSError:
            continue
        if rel.startswith(f"{PDFS_DIR}/") and cloud_only(st):
            online += 1
            online_bytes += st.st_size
            if not include_online:
                continue
        files += 1
        total += st.st_size
    where = Path(where) if where else Path(vault)
    free = diskspace.free_bytes(where)
    need = total * max(1, copies)
    room = free is None or free - need >= diskspace.MIN_FREE
    return {"files": files, "bytes": total, "online": online, "online_bytes": online_bytes, "need": need,
            "free": free, "free_text": diskspace.human(free), "need_text": diskspace.human(need), "room": room}


def export_zip(vault: Path, dest: Path, include_pdfs: bool = True, include_online: bool = True,
               copies: int = 1) -> dict:
    """Write the library to `dest` (a .zip). Returns the manifest. First checks there's room for it (plan_export),
    and raises diskspace.DiskFull with a message if not. include_online=False leaves out PDFs that are online only
    (still safe in the cloud), so the export doesn't download them."""
    from . import diskspace
    from .acquire import cloud_only
    vault, dest = Path(vault), Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    plan = plan_export(vault, include_pdfs, include_online, copies, where=dest.parent)
    if not plan["room"]:
        raise diskspace.DiskFull(f"Not enough space for the library zip: it needs about {plan['need_text']}, and "
                                 f"{plan['free_text']} is free (research brain always leaves {diskspace.human(diskspace.MIN_FREE)}). "
                                 "Free some space, or export without the PDFs.")
    tmp = dest.with_name(dest.name + ".tmp")
    counts = {"files": 0, "bytes": 0, "notes": 0, "pdfs": 0}
    schema = None
    try:
        schema = json.loads((vault / "state" / "meta.json").read_text(encoding="utf-8")).get("schema")
    except (OSError, ValueError):
        pass
    try:
        with zipfile.ZipFile(tmp, "w", compression=zipfile.ZIP_DEFLATED, allowZip64=True, strict_timestamps=False) as z:
            for p, rel in iter_files(vault, include_pdfs):
                # PDFs are already compressed; storing them is much faster and barely bigger
                pdf = rel.startswith(f"{PDFS_DIR}/")
                if pdf and not include_online:
                    try:
                        if cloud_only(p.stat()):
                            counts["online_left_out"] = counts.get("online_left_out", 0) + 1
                            continue
                    except OSError:
                        pass  # (opening it, below, says why)
                try:
                    open(p, "rb").close()
                except OSError as e:
                    raise ExportError(p, "a file of your library", e) from e
                z.write(p, rel, compress_type=zipfile.ZIP_STORED if pdf else zipfile.ZIP_DEFLATED)
                counts["files"] += 1
                counts["bytes"] += p.stat().st_size
                counts["notes"] += rel.split("/", 1)[0] in NOTE_DIRS and rel.endswith(".md")
                counts["pdfs"] += pdf
            manifest = {"format": "research_brain-vault", "format_version": 2, "app_version": __version__,
                        "schema": schema, "created": _now(), "include_pdfs": include_pdfs, **counts}
            z.writestr(MANIFEST, json.dumps(manifest, indent=1))
    except BaseException:
        try:  # a failed export (the disk filled up meanwhile) leaves no half-written zip behind
            tmp.unlink()
        except OSError:
            pass
        raise
    from . import fsio as _fsio  # Windows: retried while a scanner or sync client holds the file
    _fsio.replace(tmp, dest)
    return manifest


# ---------------------------------------------------------------- import
def _safe_name(name: str) -> PurePosixPath:
    if not name or "\x00" in name:
        raise ZipImportError(f"This zip was not made by the app, or was changed: it has a file with an unsafe path ({name!r})")
    # judged as Windows reads it too, but a backslash is an ordinary character in the name of a file of a Mac or Linux:
    # refusing it kept such a library from being moved at all
    slashed = name.replace("\\", "/")
    if slashed.startswith("/") or slashed[1:2] == ":":
        raise ZipImportError(f"This zip was not made by the app, or was changed: it has a file with a full path ({name!r})")
    if ".." in PurePosixPath(slashed).parts:
        raise ZipImportError(f"This zip was not made by the app, or was changed: it has a file that belongs outside the library ({name!r})")
    return PurePosixPath(name)


def _usable_style(path: Path) -> bool:
    from . import cite
    try:
        cite.check_style(path.read_bytes())
    except cite.StyleError:
        return False
    return cite.STYLE_FILE.fullmatch(path.name) is not None  # (its name here, which can differ from the one in the zip)


def _state_comes_in(parts: tuple[str, ...]) -> bool:
    """Whether a zip may bring this file of state/ (`parts` after "state"). The names are compared exactly, so another
    spelling that a disk would open as one of the others is not on the list either."""
    name = parts[-1].split(".corrupt-")[0]  # (one that was set aside, fsio.set_aside: nothing reads it but you)
    if len(parts) == 1:
        return name in STATE_FILES
    return len(parts) == 2 and re.fullmatch(STATE_DIRS.get(parts[0], r"(?!)"), name) is not None


def _on_disk(name: str) -> str:
    """The name as a Mac's or a Windows disk tells files apart: Library.JSON and "library.json." are library.json."""
    return name.casefold().rstrip(". ")


def _is_symlink(info: zipfile.ZipInfo) -> bool:
    return info.create_system == 3 and stat.S_ISLNK(info.external_attr >> 16)


def _shown(name: str) -> str:
    return name if len(name) <= 120 else name[:120] + "..."


def _new_file(dest: Path, numbers: dict[str, int]):
    """`dest`, open for writing. Where this disk has a file of that name already ("Sheath.md" beside "sheath.md" from a
    Linux library, the same name twice) the next one is "sheath 2.md": it used to replace the first without a word."""
    key = unicodedata.normalize("NFC", str(dest)).casefold()
    i, path = numbers.get(key, 1), dest
    while True:
        if i > 1:
            path = dest.with_name(f"{dest.stem} {i}{dest.suffix}")
        try:
            f = open(path, "xb")
        except (FileExistsError, IsADirectoryError):
            i += 1
            continue
        numbers[key] = i
        return f


def plan(zf: zipfile.ZipFile) -> tuple[list[tuple[zipfile.ZipInfo, PurePosixPath]], list[str], dict]:
    """Check every entry. Returns (entries to extract with their relative path, skipped names, manifest)."""
    infos = zf.infolist()
    if len(infos) > MAX_ENTRIES:
        raise ZipImportError(f"The zip has more than {MAX_ENTRIES} entries", 413)
    files = []
    for info in infos:
        rel = _safe_name(info.filename)
        if _is_symlink(info):
            raise ZipImportError(f"The zip contains a symbolic link ({info.filename}); refusing to import it")
        if info.is_dir():
            continue
        files.append((info, rel))
    # one wrapping folder ("vault/notes/a.md") is stripped
    tops = {r.parts[0] for _, r in files if len(r.parts) > 1}
    roots = {r.parts[0] for _, r in files}
    if len(roots) == 1 and len(tops) == 1 and next(iter(tops)) not in TOP_DIRS:
        files = [(i, PurePosixPath(*r.parts[1:])) for i, r in files if len(r.parts) > 1]
    manifest: dict = {}
    keep, skipped, total, packed, styles = [], [], 0, 0, 0
    for info, rel in files:
        if rel.as_posix() == MANIFEST:
            try:
                with zf.open(info) as f:  # (no more of it is unpacked, however large it is)
                    got = json.loads(f.read(100_000))
                    manifest = got if isinstance(got, dict) else {}
            except Exception:  # noqa: BLE001  (unreadable in any way: it only describes the library)
                manifest = {}
            continue
        made = rel.parts[0] == ".index" and rel.parts[1:] in {(n,) for n in stateshape.IN_INDEX}
        if not made and (len(rel.parts) < 2 or rel.parts[0] not in TOP_DIRS or any(_on_disk(p) in SKIP_DIRS for p in rel.parts)):
            skipped.append(info.filename)
            continue
        if rel.parts[0] == "styles":
            styles += 1
            if styles > MAX_STYLES or len(rel.parts) > 2:
                skipped.append(info.filename)
                continue
        if rel.parts[0] == "state" and not _state_comes_in(rel.parts[1:]):
            skipped.append(info.filename)
            continue
        if info.file_size > MAX_FILE:
            raise ZipImportError(f"{info.filename} is larger than {MAX_FILE >> 20} MB", 413)
        if info.file_size > (1 << 20) and info.compress_size and info.file_size / info.compress_size > MAX_RATIO:
            raise ZipImportError(f"{info.filename} is compressed suspiciously well (possible zip bomb)", 413)
        total += info.file_size
        packed += info.compress_size
        if total > MAX_TOTAL:
            raise ZipImportError(f"The zip unpacks to more than {MAX_TOTAL >> 30} GB", 413)
        keep.append((info, rel))
    # the whole archive too: many small, well-compressed entries pass the per-entry check one by one
    if total > (64 << 20) and total / max(packed, 1) > MAX_RATIO:
        raise ZipImportError("The zip is compressed suspiciously well (possible zip bomb)", 413)
    if not any(r.parts[0] in NOTE_DIRS and r.suffix == ".md" for _, r in keep):
        raise ZipImportError("That zip doesn't contain a research_brain library (no papers, notes or questions)")
    return keep, skipped, manifest


def import_zip(src: Path, target: Path) -> dict:
    """Unpack the library zip `src` into `target`, which must not exist or be empty."""
    target = Path(target)
    if target.exists() and any(target.iterdir()):
        raise ZipImportError(f"{target} isn't empty; import into a new profile instead", 409)
    from .privacy import confirm_again, more_open
    try:
        zf = zipfile.ZipFile(src)
    except (zipfile.BadZipFile, NotImplementedError, ValueError, OverflowError, struct.error):  # (each for a list of
        raise ZipImportError("That file isn't a zip archive, or it is damaged")                 # files broken its way)
    with zf:
        keep, skipped, manifest = plan(zf)
        root = target.resolve()
        tmp = root.with_name(f".{root.name}.importing")
        if tmp.exists():
            shutil.rmtree(tmp)
        tmp.mkdir(parents=True)
        tmp = tmp.resolve()
        numbers: dict[str, int] = {}
        try:
            written = 0
            for info, rel in keep:
                try:
                    dest = (tmp / Path(*rel.parts)).resolve()
                    if tmp not in dest.parents:
                        raise ZipImportError(f"This zip was not made by the app, or was changed: it has a file that belongs outside the library ({info.filename!r})")
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    with zf.open(info) as r, _new_file(dest, numbers) as w:
                        n = 0
                        while chunk := r.read(1 << 20):
                            n += len(chunk)
                            if n > info.file_size or n > MAX_FILE:  # header lied about the size
                                raise ZipImportError(f"{info.filename} is larger than its header says", 413)
                            w.write(chunk)
                    if rel.parts[0] == "state" and not stateshape.fits(rel.parts[1:], Path(w.name).read_bytes()) \
                            or rel.parts[0] == ".index" and not stateshape.fits(rel.parts, Path(w.name).read_bytes()) \
                            or rel.parts[0] == "styles" and not _usable_style(Path(w.name)) \
                            or rel.suffix.lower() == ".json" and stateshape.endless(Path(w.name).read_bytes()):
                        Path(w.name).unlink()
                        skipped.append(info.filename)
                        continue
                except ZipImportError:
                    raise
                except OSError as e:  # (a name longer than this disk takes; a full disk is said by the app itself)
                    if diskspace.is_disk_full(e):
                        raise
                    raise ZipImportError(f"{_shown(info.filename)} can't be saved on this computer ({e.strerror or e})") from e
                except Exception as e:  # what zipfile and its decompressors raise, each its own kind
                    why = ("is protected with a password, which research brain can't ask for" if info.flag_bits & 1
                           else "is damaged in the zip, or packed in a way research brain can't read")
                    raise ZipImportError(f"{_shown(info.filename)} {why}") from e
                written += 1
            confirm_again(tmp / "state")
            if target.exists():
                target.rmdir()
            from . import fsio as _fsio  # Windows: retried while a scanner or sync client holds the file
            (tmp / "state").mkdir(exist_ok=True)
            _fsio.write_atomic(tmp / "state" / migrate.ARRIVING, "")
            _fsio.replace(tmp, target)
        except BaseException:
            shutil.rmtree(tmp, ignore_errors=True)
            raise
    migrate.documents_out(target)
    from .profiles import _count_notes
    notes = _count_notes(target)
    return {"files": written, "notes": notes, "skipped": skipped[:50], "skipped_count": len(skipped),
            "manifest": manifest, "path": str(target), "allows": more_open(target / "state") + _searches(target),
            "remembers": _remembers(target)}


def _remembers(target: Path) -> str:
    """What an imported library's memory (app/memory.py) tells the AI about its user, in plain words, "" when nothing:
    your own, when it is your library; with someone else's, lines about you that you never wrote."""
    from .memory import Memory
    if not (target / "memory").is_dir():
        return ""
    mem = Memory(target / "memory")
    about, (findings, summary) = mem.about(), mem.findings()
    n, m = len(about["items"]) if about["on"] else 0, len(findings) + len(summary)
    said = ([f"{n} {'lines' if n > 1 else 'line'} about its user, which the AI gets with every question as what it knows "
             "about you"] if n else []) + ([f"{m} {'findings' if m > 1 else 'finding'} the AI can look up"] if m else [])
    return " and ".join(said)


def _searches(target: Path) -> list[str]:
    """What an imported library's questions do without a click, in plain words: one whose reach is Scout or Agent looks
    for published papers once a day, and with your AI once a week (app/questions.py scout_due)."""
    import yaml

    from . import paths
    from .privacy import explicit_flag, settings_in
    from .scout import SCOUTING
    from .store import load_frontmatter
    docs = paths.documents_dir(target)
    hidden = "question" in settings_in(target / "state")["private_by_default"]
    found = []
    for d in {docs / name for name in TYPE_DIRS.values()} | {target / "notes"}:
        for p in d.rglob("*.md") if d.is_dir() else ():
            text = p.read_text(encoding="utf-8", errors="replace")
            front = text[4:text.find("\n---", 3)] if text.startswith("---\n") else ""
            if "reach" not in front:
                continue
            try:
                q = load_frontmatter(front)
            except yaml.YAMLError:  # (a question that can't be read counts as private)
                continue
            if not isinstance(q, dict) or q.get("type") != "question" or (q.get("question_status") or "open") != "open":
                continue
            flag = explicit_flag(q)
            if str(q.get("reach")).strip().lower() in SCOUTING and not (hidden if flag is None else flag):
                found.append(str(q["reach"]).strip().lower())
    if not found:
        return []
    n, ai = len(found), found.count("agent")
    return [(f"{n} questions look for published papers by themselves" if n > 1 else "1 question looks for published papers by itself")
            + (f", {ai} of them with your AI" if ai and n > 1 else ", with your AI" if ai else "")
            + (" (each question's reach says so)" if n > 1 else " (its reach says so)")]
