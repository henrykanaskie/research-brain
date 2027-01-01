"""Where each note's file lives: readable folders and names you can find on your computer.

The documents folder of a library (app/paths.py documents_dir: ~/Documents/research brain for a normal
install, else the library folder itself) holds what you made, as Markdown files named by their titles:

    Papers/Helium I line intensity ratios in a plasma (1996).md
    Highlights/Helium I line intensity ratios in a plasma (1996)/p.2 CRM was used to compute.md
    Notes/My idea.md
    Questions/What are atomic cross sections.md
    Topics/crm-ml.md            (app/topics.py)
    PDFs/<id>.pdf               (the papers folder, app/papers.py)

A note's id is written in its file (`id:` in the frontmatter), so links, topics, citations and every
other reference keep working when a file is renamed (its title changed) or moved by hand. A file without
an id (made in another app) gets one from its file name, and keeps it from its next save.

Saving a note puts it where it belongs: in its type's folder (a note you moved into a subfolder of that
folder stays in that subfolder), named after its title, which is followed when the title changes. A
highlight lives in a folder named after its paper, and that folder follows the paper's name.

The app's own data (the search index, extracted text, settings, trash) stays in the library folder, which
is not the documents folder for a normal install (app/store.py).
"""
from __future__ import annotations

import os
import re
import threading
import time
from pathlib import Path

from . import fsio

TYPE_DIRS = {"paper": "Papers", "note": "Notes", "question": "Questions", "fragment": "Highlights"}
TOPICS_DIR = "Topics"
_SETTLE_NS = 2_000_000_000  # a folder changed within this long may change again without its mtime moving
PDFS_DIR = "PDFs"
DOC_DIRS = (*TYPE_DIRS.values(), TOPICS_DIR, PDFS_DIR)

_ID_RE = re.compile(r"^id:[ \t]*['\"]?([a-z0-9][a-z0-9-]*)['\"]?[ \t]*$", re.M)
# not allowed in file names on Windows or macOS, or awkward in Obsidian links ([ ] # ^ |)
_BAD = re.compile(r"[\x00-\x1f\x7f/\\:*?\"<>|#^\[\]]")
_RESERVED = re.compile(r"^(con|prn|aux|nul|com\d|lpt\d)$", re.I)
NAME_MAX = 90
# A note's whole path stays under Windows' 260 characters (with room for the save's ".<name>.tmp" and a " 12" that keeps
# two names apart), on every computer: a library in OneDrive or Dropbox is opened on Windows too. Past it Windows can't
# open the file unless long paths are switched on, which they aren't on a new PC: research brain then didn't start.
PATH_MAX = 245
# On Linux a name is at most 255 bytes, and a Chinese or Hindi letter takes three: a long title could not be saved at all.
NAME_BYTES = 235


def safe_name(text: str, max_len: int = NAME_MAX) -> str:
    """A title as a file name on every system: no / \\ : * ? " < > | # ^ [ ], no control characters,
    no leading or trailing dots and spaces, at most max_len characters (cut at a word), and in bytes at most NAME_BYTES,
    less what max_len leaves free for a year."""
    s = _BAD.sub(" ", str(text or ""))
    s = re.sub(r"\s+", " ", s).strip(" .")
    if len(s) > max_len:
        s = s[:max_len].rsplit(" ", 1)[0].rstrip(" .") or s[:max_len].rstrip(" .")
    s = s.encode("utf-8", "replace")[:NAME_BYTES - (NAME_MAX - max_len)].decode("utf-8", "ignore").rstrip(" .")
    if not s or _RESERVED.match(s):
        s = (s + " note").strip() if s else "Untitled"
    return s


def note_name(note: dict) -> str:
    """The file name (without .md) a note gets from its title."""
    title = str(note.get("title") or "").strip() or "Untitled"
    if note.get("type") == "paper" and note.get("year") and str(note["year"]) not in title:
        return safe_name(f"{safe_name(title, NAME_MAX - 7)} ({note['year']})")
    if note.get("type") == "fragment":
        quote = " ".join(str(note.get("quote") or "").split()[:8])
        if quote and quote.lower() not in title.lower():
            return safe_name(f"{title} {quote}")
    return safe_name(title)


def read_id(path: Path) -> str | None:
    """The `id:` in a note file's frontmatter, reading only its start. Raises OSError when it can't be opened."""
    with open(path, "r", encoding="utf-8", errors="replace") as f:
        head = f.read(65536)
    head = head.replace("\r\n", "\n").removeprefix("\ufeff")
    if not head.startswith("---\n"):
        return None
    end = head.find("\n---", 3)
    m = _ID_RE.search(head[4:end] if end != -1 else head[4:])
    return m.group(1) if m else None


def _wiped(p: Path) -> bool:
    """Whether a file without an id holds nothing, only zeros, or the start of properties: what is left of a note."""
    try:
        with open(p, encoding="utf-8", errors="replace") as f:
            head = f.read(4096)
    except OSError:
        return False
    return head.startswith("---") or not head.strip("\ufeff\0 \t\r\n-")


def _mark(p: Path) -> tuple | None:
    """What tells that a file is the one it was, without opening it. None when that can't be asked."""
    try:
        s = os.stat(p)
    except OSError:
        return None
    return (s.st_dev, s.st_ino, s.st_mtime_ns, s.st_size) if s.st_ino else None


def _same(a: Path, b: Path) -> bool:
    try:
        return os.path.samefile(a, b)
    except OSError:
        return False


class Layout:
    """The id <-> file map for one documents folder, and where a note's file should be."""

    def __init__(self, docs: Path):
        self.docs = Path(docs)
        self.lock = threading.RLock()
        self._by_id: dict[str, Path] = {}
        self._info: dict[str, tuple[int, int, str, Path]] = {}  # path -> (mtime_ns, size, id, Path): ids read once per change
        self._dirs: dict[str, int] = {}  # every folder scanned -> its mtime (a file added, removed or renamed changes it)
        self._listing: dict[str, tuple[int, list[str], list[str]]] = {}  # folder -> (mtime, .md files, subfolders)
        self.unread: list[Path] = []  # files, and folders, the last scan could not open
        self.held: set[str] = set()  # the notes whose files are among them
        self.unsure = False  # whether something in unread may be any note: a folder, or a file of which nothing is known
        # {a file that was never opened: (_mark of it, the notes that had a file of their own while it lay there)}: none of those is in it
        self.apart: dict[str, tuple[tuple, frozenset[str]]] = {}
        self.gone: list[Path] = []  # the type folders that held notes and are not there any more
        self.had: dict[str, set[str]] = {}  # the type folders that hold notes -> the ids of those
        self.last_names: dict[str, str] = {}  # file name (_file_name) -> id of the notes as the index last had them (app/store.py)
        self.copies: list[tuple[Path, Path]] = []  # (a file with the id of a note that has its own, that note's file)

    def type_dir(self, typ: str) -> Path:
        return self.docs / TYPE_DIRS.get(typ, TYPE_DIRS["note"])

    def ensure(self, last: list[dict] = (), had=()) -> None:
        """Make the folders. last: the notes of the library when it was last open. A folder of theirs that is not there now
        is not made anew when some are not in the others either: that would hide that they are gone (gone). Nor are Topics
        and PDFs when they held something (had). But when there are no notes at all, the library starts afresh."""
        away = {n for n in had if not os.path.isdir(self.docs / n)}
        for n in last:
            self.had.setdefault(str(self.type_dir(n["type"])), set()).add(n["id"])
        if away or not all(map(os.path.isdir, self.had)):
            if (any(os.path.islink(d) and not os.path.isdir(d) for d in self.had)
                    or any(next(d.rglob("*.md*"), None) for d in map(self.type_dir, TYPE_DIRS))):  # (or .Name.md.icloud)
                self.scan()
                away |= {d.name for d in self.gone}
            else:
                away = set()
        for name in DOC_DIRS:
            if name not in away and not os.path.islink(self.docs / name):  # (a link to a folder that is away)
                (self.docs / name).mkdir(parents=True, exist_ok=True)

    # ---------------------------------------------------------------- reading the disk
    def _walk(self, dirs: dict[str, int], unread: list[Path], gone: list[Path]):
        """(path, stat) of every note file under the type folders, None for the stat of one that is not to be had just now;
        records each folder's mtime in `dirs`, a folder that can't be opened in `unread` (which notes are in it is not known
        then), and a type folder that held notes and is not there in `gone`.
        A folder whose mtime hasn't moved isn't listed again: its files (and subfolders) are as last time,
        and only their stat is taken, to see edits."""
        with self.lock:
            listing = self._listing
        new_listing: dict[str, tuple[int, list[str], list[str]]] = {}
        stack = [str(self.docs / name) for name in reversed(TYPE_DIRS.values())]

        def closed(at: str, e: OSError) -> None:
            if isinstance(e, FileNotFoundError):
                if at not in self.had:
                    return
                gone.append(Path(at))
            else:
                unread.append(Path(at))
            dirs[at] = -1  # (no folder's time: the next one who asks looks again, _dirs_changed)
        while stack:
            d = stack.pop()
            try:
                m = os.stat(d).st_mtime_ns
            except OSError as e:
                closed(d, e)
                continue
            dirs[d] = m
            if os.name == "nt":
                # a listing on Windows comes with every file's time and size; asking file by file is many times slower
                # (each is also looked at by the antivirus)
                try:
                    got = self._list_windows(d)
                except OSError as e:
                    closed(d, e)
                    continue
                new_listing[d] = (m, [f for f, _ in got[0]], got[1])
                yield from got[0]
                stack.extend(reversed(got[1]))
                continue
            cached = listing.get(d)
            # a folder's mtime only proves "nothing changed" once it is older than the clock's granularity
            # (about 15 ms on Windows, 1-2 s on some network and FAT drives): two changes in one tick share
            # a time, and the second would be hidden behind the cached listing
            if cached is not None and cached[0] == m and time.time_ns() - m > _SETTLE_NS:
                files, subs = cached[1], cached[2]
            else:
                try:
                    with os.scandir(d) as it:
                        entries = sorted(it, key=lambda e: e.name)
                except OSError as e:
                    closed(d, e)
                    continue
                files, subs = [], []
                for e in entries:
                    if e.name.startswith("."):
                        if (name := fsio.real_name(e.name)) != e.name and name.endswith(".md"):
                            files.append(os.path.join(d, name))
                        continue
                    try:
                        if e.is_dir(follow_symlinks=False):
                            subs.append(e.path)
                        elif e.name.endswith(".md"):
                            files.append(e.path)
                    except OSError:
                        continue
                files = list(dict.fromkeys(files))
            new_listing[d] = (m, files, subs)
            for f in files:
                try:
                    st = os.stat(f)
                except FileNotFoundError:
                    if fsio.evicted(f):
                        yield f, None
                    continue
                except PermissionError as e:  # (asking about a file takes leave to enter its folder, no more)
                    closed(d, e)
                    break
                except OSError:
                    st = None
                yield f, st
            stack.extend(reversed(subs))
        with self.lock:
            self._listing = new_listing

    @staticmethod
    def _list_windows(d: str):
        """([(note file, its stat)], [subfolders]) of one folder, from one listing."""
        with os.scandir(d) as it:
            entries = sorted(it, key=lambda e: e.name)
        files, subs = [], []
        for e in entries:
            if e.name.startswith("."):
                if (name := fsio.real_name(e.name)) != e.name and name.endswith(".md") and not any(o.name == name for o in entries):
                    files.append((os.path.join(d, name), None))
                continue
            try:
                if e.is_dir(follow_symlinks=False):
                    subs.append(e.path)
                elif e.name.endswith(".md"):
                    files.append((e.path, e.stat() if e.is_symlink() else e.stat(follow_symlinks=False)))
            except OSError:
                continue
        return files, subs

    def _file_name(self, p: Path) -> str:
        """What last_names has a note's file under: its name, and a highlight's with its paper's (Store.__init__)."""
        return f"{p.parent.name}/{p.stem}" if self.type_dir("fragment") in p.parents else p.stem

    def _dirs_changed(self) -> bool:
        """Whether a file was added, removed or renamed since the last scan (any scanned folder's mtime moved)."""
        with self.lock:
            dirs = dict(self._dirs)
        if not dirs:
            return True
        now = time.time_ns()
        for d, m in dirs.items():
            try:
                if os.stat(d).st_mtime_ns != m or now - m <= _SETTLE_NS:  # changed, or too recent to tell
                    return True
            except OSError:
                return True
        return False

    def scan(self) -> dict[str, tuple[int, int]]:
        """Every note file under the type folders: {id: (mtime_ns, size)}. Refreshes the id map."""
        from .store import slugify
        found: dict[str, tuple[int, int, Path]] = {}
        info: dict[str, tuple[int, int, str, Path]] = {}
        unnamed: list[tuple[Path, int, int]] = []
        copies: list[tuple[str, Path]] = []
        unread: list[Path] = []
        gone: list[Path] = []
        shut: set[Path] = set()
        by_name: list[Path] = []
        with self.lock:
            old, known = dict(self._info), dict(self._by_id)
        dirs: dict[str, int] = {}
        for ps, s in self._walk(dirs, unread, gone):
            hit = old.get(ps)
            seen = st = (s.st_mtime_ns, s.st_size) if s else (0, 0)
            p = hit[3] if hit else Path(ps)
            try:
                nid = hit[2] if hit and hit[:2] == st else read_id(p) if s else None
            except FileNotFoundError:
                continue
            except OSError:  # not for now (iCloud downloading it, a save mid-way)
                s = None
            if s is None:  # the same note as before
                shut.add(p)
                if not hit:
                    by_name.append(p)
                    continue
                nid, seen = hit[2], hit[:2]  # (looked at again by the next scan)
            if not nid and hit:
                nid = hit[2]
            if not nid:
                unnamed.append((p, *st))
                continue
            info[ps] = (*seen, nid, p)
            if nid in found:  # a sync tool's conflict copy, or one you made: the note stays the file it was
                # until now, and at a start the one with the shorter name ("Plan.md", not "Plan 2.md" or "Plan
                # (conflicted copy).md", which come first in the alphabet)
                first = found[nid][2]
                if min(first, p, key=lambda x: (x != known.get(nid), len(x.name))) is first:
                    copies.append((nid, p))
                    continue
                copies.append((nid, first))
            found[nid] = (*st, p)
        unsure, apart = bool(unread), {}
        own = frozenset(found)
        for p in by_name:  # not opened since the start: the note of that name, if there was one; else any that had no file beside it
            if (nid := self.last_names.get(self._file_name(p))) and nid not in found:
                found[nid] = (0, 0, p)
            elif mark := _mark(p):
                was, others = self.apart.get(str(p), (None, frozenset()))
                apart[str(p)] = mark, own | others if was == mark else own
            else:
                unsure = True
        for p, m, sz in unnamed:  # made outside the app: an id from the file name
            base = slugify(p.stem)
            nid, i = base, 2
            if (was := self.last_names.get(self._file_name(p))) and was not in found and _wiped(p):  # the note it was (Store.read_file)
                nid = was
            while nid in found:
                nid, i = f"{base}-{i}", i + 1
            found[nid] = (m, sz, p)
            info[str(p)] = (m, sz, nid, p)
        top = len(str(self.docs)) + 1
        had: dict[str, set[str]] = {}
        for nid, v in found.items():
            had.setdefault(str(self.docs / str(v[2])[top:].split(os.sep, 1)[0]), set()).add(nid)
        with self.lock:
            for d in gone:  # (what was in it was moved to another folder, or deleted here, and then the empty folder)
                if self.had.get(str(d), set()) <= found.keys():
                    dirs.pop(str(d))
            gone = [d for d in gone if str(d) in dirs]
            for d in {str(self.docs / str(p)[top:].split(os.sep, 1)[0]) for p in (*unread, *gone)}:
                had[d] = had.get(d, set()) | self.had.get(d, set())
            self.had = had
            self._by_id = {nid: v[2] for nid, v in found.items()}
            self._info = info
            self._dirs = dirs
            self.unsure, self.apart = unsure, apart
            self.unread, self.gone = [*unread, *sorted(shut)], gone
            self.held = {nid for nid, v in found.items() if v[2] in shut} if shut else set()
            self.copies = [(p, found[nid][2]) for nid, p in copies]
        return {nid: (v[0], v[1]) for nid, v in found.items()}

    def path(self, nid: str) -> Path | None:
        """The file of note `nid`, or None. An id not seen yet (a file just added or renamed outside the
        app) looks at the disk again."""
        with self.lock:
            p = self._by_id.get(nid)
        if p is not None and (os.path.exists(p) or fsio.evicted(p)):  # (Path.exists raises for a file in a folder that can't be opened)
            return p
        if p is not None or self._dirs_changed():  # moved, or something was added: look again
            self.scan()
            with self.lock:
                return self._by_id.get(nid)
        return None

    def current(self, nid: str) -> Path | None:
        """The file of `nid` as this app last knew it (checked on disk), without looking for new files: for
        saving, which then knows where the file is or that it's a new note."""
        with self.lock:
            p = self._by_id.get(nid)
        if p is None or os.path.exists(p) or fsio.evicted(p):
            return p
        self.scan()  # moved or renamed outside the app since
        with self.lock:
            return self._by_id.get(nid)

    def went(self, nid: str) -> bool:
        """Whether note `nid` was in a folder that is gone."""
        with self.lock:
            return any(nid in self.had.get(str(d), ()) for d in self.gone)

    def may_be_unread(self, nid: str) -> bool:
        """Whether note `nid`, which has no file now, may be in something the last scan could not open."""
        with self.lock:
            return self.unsure or any(nid not in others for _, others in self.apart.values())

    def known(self, nid: str) -> bool:
        """Whether `nid` is taken, from the map alone (no disk access)."""
        with self.lock:
            return nid in self._by_id

    def names(self) -> dict[str, str]:
        """{id: file name without .md}: so a link written as Obsidian does ([[File name]]) finds its note."""
        with self.lock:
            return {nid: p.stem for nid, p in self._by_id.items()}

    def ids(self) -> list[str]:
        with self.lock:
            return sorted(self._by_id)

    def remember(self, nid: str, path: Path) -> None:
        try:
            s = path.stat()
            st = (s.st_mtime_ns, s.st_size)
        except OSError:
            st = (0, 0)
        with self.lock:
            old = self._by_id.get(nid)
            if old is not None:
                self._info.pop(str(old), None)
            self._by_id[nid] = path
            self._info[str(path)] = (*st, nid, path)
            self.had.setdefault(str(self.docs / str(path)[len(str(self.docs)) + 1:].split(os.sep, 1)[0]), set()).add(nid)  # (as scan does)
            # our own write: the folders' new mtimes are known, not a sign of an outside change
            touched = [path.parent, path.parent.parent] + ([old.parent] if old is not None else [])
            for d in touched:
                ds = str(d)
                if ds in self._dirs or d == path.parent:
                    try:
                        self._dirs[ds] = os.stat(ds).st_mtime_ns
                    except OSError:
                        pass

    def forget(self, nid: str) -> None:
        with self.lock:
            p = self._by_id.pop(nid, None)
            for ids in self.had.values():
                ids.discard(nid)
            if p is not None:
                self._info.pop(str(p), None)
                try:
                    if str(p.parent) in self._dirs:
                        self._dirs[str(p.parent)] = os.stat(p.parent).st_mtime_ns
                except OSError:
                    pass

    # ---------------------------------------------------------------- where a note goes
    def paper_folder_name(self, pid: str) -> str:
        """The highlights folder name for paper `pid`: its file's name."""
        p = self.path(pid) if pid else None
        return p.stem if p is not None else safe_name(pid or "Highlights")

    def target(self, note: dict, current: Path | None = None) -> Path:
        """Where `note` should be written. Keeps the subfolder of its type folder it is in (if any);
        a highlight goes in its paper's folder. Never a file that belongs to another note."""
        typ = note.get("type") or "note"
        top = self.type_dir(typ)
        if typ == "fragment" and note.get("parent"):
            folder = top / self.paper_folder_name(note["parent"])
        elif current is not None and (current.parent == top or top in current.parents):
            folder = current.parent
        else:
            folder = top
        name = note_name(note)
        room = PATH_MAX - len(str(folder)) - len(".md") - 1
        if len(name) > room:
            name = safe_name(name, max(room, 16))
        cand, i = folder / f"{name}.md", 2
        while (cand.exists() or fsio.evicted(cand)) and not (current is not None and _same(cand, current)):
            cand, i = folder / f"{name} {i}.md", i + 1
        return cand

    def move_highlights(self, old: str, new: str) -> None:
        """A paper's file was renamed from `old` to `new`: its highlights folder follows."""
        if not old or old == new:
            return
        top = self.type_dir("fragment")
        src, dst = top / old, top / new
        if not src.is_dir():
            return
        if not dst.exists() or _same(src, dst):
            fsio.replace(src, dst)
        else:  # both exist: move the files across, never overwriting
            for p in sorted(src.glob("*.md")):
                t, i = dst / p.name, 2
                while t.exists():
                    t, i = dst / f"{p.stem} {i}.md", i + 1
                fsio.replace(p, t)
            try:
                src.rmdir()
            except OSError:
                pass
        self.scan()
