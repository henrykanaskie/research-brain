"""Note storage: one Markdown file per note with YAML frontmatter.

Your documents (app/layout.py; the documents folder is ~/Documents/research brain for a normal install,
see app/paths.py documents_dir):
    Papers/, Notes/, Questions/   one <title>.md per note: frontmatter (id, metadata, summary) + body
    Highlights/<paper>/           a paper's highlights (fragments), one file each
    Topics/                       app/topics.py
    PDFs/<id>.pdf                 original PDFs (the papers folder; app/papers.py)
The library folder (the app's own data):
    text/<id>.txt      extracted full text (fed to the AI for critiques)
    state/             your own app state that isn't a note: review schedule and history, open counts
                       (backed up with the vault snapshot)
    .index/            derived data only (embeddings, cached explanations, meta.sqlite); safe to delete
    .trash/            deleted notes
Notes are plain Markdown, so nothing is ever locked inside the app.
"""
from __future__ import annotations

import base64
import datetime as dt
import errno
import json
import math
import os
import re
import threading
import unicodedata
from pathlib import Path
from typing import Any

import yaml

from . import applog, fsio, paths, unfinished

FIELDS_DEFAULTS: dict[str, Any] = {
    "type": "note",
    "title": "",
    "authors": [],
    "year": None,
    "venue": "",
    "doi": "",
    "arxiv": "",
    "s2_id": "",
    "url": "",
    "abstract": "",
    "summary": "",
    "tags": [],
    "links": [],
    "cites": [],       # library papers this paper cites (from Semantic Scholar references; directed)
    "created": "",
    "updated": "",
    "critique": None,
    "critiques": [],   # every critique, oldest first: [{text, at, summary_snapshot}]; `critique` = the latest
    "parent": "",
    "quote": "",
    "locator": "",
    "page": None,
    "zotero_key": "",
    "zotero_annotation": "",  # fragments imported from a Zotero annotation: its key (for re-import sync)
    "zotero_note": "",        # the same for a note of yours on the paper in Zotero (it counts as a note: app/privacy.py)
    "zotero_hash": "",        # hash of the fragment's body as last imported (edited since -> never auto-removed)
    "status": "",             # reading status (STATUSES); "" = none set. New papers start as "to-read"
    "saved_because": "",      # the user's one-line "why I kept this"
    "selector": None,         # web highlights: W3C TextQuoteSelector {exact, prefix, suffix} for re-anchoring, or None
    "source": "",             # papers: "linked" = link + full text only (no PDF file kept), "pdf" = has the PDF; "" = older/none
    "csl": None,              # papers: the bibliographic record as CSL-JSON (app/metadata.py), or None
    "meta_source": "",        # where `csl` came from: crossref, datacite, arxiv, pubmed, openlibrary, osti, ntrs,
                              # translation-server, s2, page, zotero ("" = never resolved)
    "meta_checked": "",       # when the metadata was last resolved (ISO time)
    # open questions (type "question", app/questions.py); written only when set, so other notes don't carry them
    "question_status": "",    # open | answered | parked
    "answer": "",             # the user's current answer / thinking (Markdown + LaTeX)
    "last_seen": "",          # when the user last looked at the question's evidence (ISO time)
}
SOURCES = ("", "linked", "pdf")
TYPES = ("paper", "note", "fragment", "question")
STATUSES = ("to-read", "reading", "read", "later", "not-relevant")
QUESTION_STATUSES = ("open", "answered", "parked")
EDITABLE = {"title", "summary", "body", "tags", "authors", "year", "venue", "url", "abstract",
            "quote", "locator", "page", "status", "saved_because", "question_status", "answer"}


SELECTOR_MAX = 200_000  # characters of a highlight's exact text (a note file is capped at 1 MB of frontmatter)


def normalize_selector(v: Any) -> dict | None:
    """A TextQuoteSelector as stored on web-highlight fragments: {exact, prefix, suffix} (strings), or None."""
    if not isinstance(v, dict):
        return None
    exact = str(v.get("exact") or "")[:SELECTOR_MAX]  # whole: a long highlight cut here came back shorter on reload
    if not exact.strip():
        return None
    out = {"exact": exact, "prefix": str(v.get("prefix") or "")[:200], "suffix": str(v.get("suffix") or "")[:200]}
    if v.get("norm") is True:  # PDF viewer: exact/prefix/suffix are the page text as indexed (static/viewer.html)
        out["norm"] = True
    return out


def make_paper(note: dict) -> None:
    """A note about a web page becomes that page's paper. Notes are private by default and papers are not, so one you
    wrote in stays private; one with only the page's address in it (POST /api/clip) says nothing of yours."""
    from . import privacy
    if note["type"] != "note":
        return
    if (note.get("body") or "").strip() not in ("", f"Source: {note.get('url')}") and privacy.is_private(note):
        set_private(note, True)
    note["type"] = "paper"


def set_private(note: dict, value: Any) -> None:
    """Write the note's `private` property (app/privacy.py): True or False, or None to remove it (the
    type's default applies again). Kept with the other extra properties, so older versions keep it."""
    extra = {k: v for k, v in (note.get("_extra") or {}).items() if str(k).lower() != "private" or k == "private"}  # (one word for it)
    if value is None or (isinstance(value, str) and not value.strip()):
        extra.pop("private", None)
    else:
        if isinstance(value, str):
            value = value.strip().lower() in ("true", "yes", "1", "on", "private")
        extra["private"] = bool(value)
    note["_extra"] = extra


class FrontmatterError(ValueError):
    """A note file's YAML frontmatter can't be parsed (hand-edited), and writing it back would erase it; or a save
    would make it too large to be read again."""
    info: dict = {}  # more for the window that asked, beside the words


class TornNote(FrontmatterError):
    """The note's file was wiped or cut short: nothing is saved over it (Store.put_back)."""

    def __init__(self, note: dict, path):
        super().__init__(f"“{note['title']}” can't be changed: {note['_yaml_error']}. Put back an earlier copy of {path}, from a backup or "
                         f"your cloud service, or open the note again and click {'Versions' if note.get('_lost') else 'Put this text back'}.")
        self.info = {"code": "torn_note", "why": note["_yaml_error"], "lost": bool(note.get("_lost"))}


MAX_FRONTMATTER_BYTES = 1 << 20  # 1 MB of YAML is far beyond any real note (long critiques included)


MAX_FRONTMATTER_NODES = 200_000  # values after expanding YAML aliases (a large real note has a few hundred)


def _expanded_size(v, memo: dict, active: set) -> int:
    """How big `v` becomes when every alias is copied out (strings count by length). Memoised by object,
    so it runs in time linear in the parsed document even when the answer is astronomically large."""
    key = id(v)
    if key in memo:
        return memo[key]
    if isinstance(v, (dict, list, tuple)):
        if key in active:
            raise yaml.YAMLError("frontmatter refers to itself (a recursive YAML alias)")
        active.add(key)
        items = list(v.items()) if isinstance(v, dict) else [(None, x) for x in v]
        n = 1
        for k, x in items:
            n += _expanded_size(k, memo, active) if k is not None else 0
            n += _expanded_size(x, memo, active)
            if n > MAX_FRONTMATTER_NODES:
                break
        active.discard(key)
    else:
        n = 1 + (len(v) // 64 if isinstance(v, str) else 0)
    memo[key] = n
    return n


class NoAliasDumper(yaml.SafeDumper):
    """SafeDumper that writes a shared list twice instead of as &anchor/*alias (which load_frontmatter refuses)."""

    def ignore_aliases(self, data):
        return True


def load_frontmatter(text: str):
    """yaml.safe_load for note and topic frontmatter, with limits. Raises yaml.YAMLError for a file over
    1 MB, or whose aliases (&a / *a) would blow up when copied ("billion laughs") or refer to themselves.
    Plain aliases are fine: older versions wrote `critique: &id001 ...` / `critiques: [*id001]`.
    A value YAML itself can't make (30 February, a number of 5,000 digits, brackets 1,000 deep) raises it too, and
    what comes back holds only what JSON can say (_plain): one odd note must not stop the whole library's answer."""
    if len(text) > MAX_FRONTMATTER_BYTES:
        raise yaml.YAMLError(f"frontmatter is larger than {MAX_FRONTMATTER_BYTES >> 20} MB")
    try:
        data = yaml.safe_load(text)
        if "*" in text and _expanded_size(data, {}, set()) > MAX_FRONTMATTER_NODES:
            raise yaml.YAMLError("frontmatter expands to too much data (nested YAML aliases)")
        return _plain(data)
    except RecursionError:
        raise yaml.YAMLError("frontmatter is nested too deep") from None
    except ValueError as e:
        raise yaml.YAMLError(str(e)) from None


_OURS = re.compile(r"id:[ \t]*['\"]?[a-z0-9]")  # how the properties of a file saved here begin (Store._dump)


def torn(raw: str, had: bool) -> str:
    """What happened to a note file that was wiped or cut short (a full disk, a sync program, a disk fault), "" when
    nothing did. had: the note had properties when it was last read. An empty file, or one with a line of dashes at its top,
    is otherwise a person's own, also when "Agenda: speak with Bob" follows them."""
    if raw.startswith("\0"):
        return "its file holds zeros where it was"
    if had and not raw.strip("\0 \t\n-"):
        return "its file is empty"
    if raw.startswith("---\n") and "\n---\n" not in raw[3:] and not raw.rstrip().endswith("\n---") and (had or _OURS.match(raw[4:])):
        return "its file ends before its properties do"
    return ""


def _had_properties(last: dict | None) -> bool:
    """Whether a note as it was last read had any (one dropped into the folder without them has only its file's name)."""
    return bool(last) and (last["type"] != "note" or last["title"] != last["id"] or bool(last.get("_extra")) or any(
        last.get(k) not in (None, "", []) for k in FIELDS_DEFAULTS if k not in ("type", "title", "source")))


def yaml_why(e: yaml.YAMLError) -> str:
    """What is wrong with the properties of a note or region file and, where it is known, on which line of the file."""
    at, what = getattr(e, "problem_mark", None), getattr(e, "problem", None)
    if at and what:
        return f"{what} on line {at.line + 2}"  # (counted from 0, after the line of dashes)
    return str(e).splitlines()[0] if str(e) else "invalid YAML"


def now_iso() -> str:
    return dt.datetime.now().astimezone().isoformat(timespec="seconds")


def slugify(text: str, max_len: int = 60) -> str:
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    text = re.sub(r"[^a-zA-Z0-9]+", "-", text).strip("-").lower()
    if len(text) > max_len:
        text = text[:max_len].rsplit("-", 1)[0] or text[:max_len]
    text = text or "note"
    # Windows can't create files with these names, with or without an extension
    if text in WINDOWS_RESERVED:
        text += "-note"
    return text


WINDOWS_RESERVED = frozenset({"con", "prn", "aux", "nul", *(f"com{i}" for i in range(10)), *(f"lpt{i}" for i in range(10))})


def _plain(v):
    """YAML values → JSON-safe ones, recursively: dates become ISO strings, sets lists, !!binary its base64 text, .nan
    and .inf those words, and "\\ud83d\\ude00" (an emoji as JSON writes it) the character it stands for."""
    if isinstance(v, (dt.date, dt.datetime)):
        return v.isoformat()
    if isinstance(v, dict):
        return {str(k): _plain(x) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [_plain(x) for x in v]
    if isinstance(v, (set, frozenset)):
        return sorted((_plain(x) for x in v), key=str)
    if isinstance(v, bytes):
        return base64.b64encode(v).decode("ascii")
    if isinstance(v, float) and not math.isfinite(v):
        return ".nan" if v != v else ".inf" if v > 0 else "-.inf"
    if isinstance(v, int):
        str(v)  # (ValueError for a number too long to be written out)
    if isinstance(v, str) and not v.isascii():
        return v.encode("utf-16", "surrogatepass").decode("utf-16", "replace")
    return v


class Store:
    def __init__(self, root: Path):
        from .layout import Layout, note_name
        from .meta import known_apart, last_known
        self.root = Path(root)
        self.docs = paths.documents_dir(self.root)  # Papers/, Notes/, Questions/, ... (app/layout.py)
        paths.remember_documents_dir(self.root, self.docs)
        self.layout = Layout(self.docs)
        self.index_dir = self.root / ".index"
        last = last_known(self.index_dir)
        names = {n["id"]: note_name(n) for n in last}
        for n in last:  # ("" for a name that two of them have)
            name = f"{names.get(n['parent'])}/{names[n['id']]}" if n["type"] == "fragment" else names[n["id"]]
            self.layout.last_names[name] = "" if name in self.layout.last_names else n["id"]
        if last:
            self.layout.apart = known_apart(self.index_dir, names)
        from . import privacy
        from .layout import PDFS_DIR, TOPICS_DIR
        self.layout.ensure(last, [n for n in (TOPICS_DIR, PDFS_DIR) if privacy.folder_had(self.root, n)])
        from .papers import folder_for  # <documents>/PDFs, or the papers folder chosen in settings (app/papers.py)
        self.pdf_dir = folder_for(self.root)
        from .linked import Links  # PDFs kept where they are, in your own folders of papers (app/linked.py)
        self.links = Links(self.root)
        self.text_dir = self.root / "text"
        self.trash_dir = self.root / ".trash"
        for d in (self.text_dir, self.index_dir, self.trash_dir, *([] if self.pdfs_away() else [self.pdf_dir])):
            d.mkdir(parents=True, exist_ok=True)
        paths.keep_places(self.root)
        self.layout.scan()
        self.lock = threading.RLock()
        self.rev = 0  # bumped on every write; part of the index signature
        self.notices: list[str] = []  # what you have to know of and no window was there to say (GET /api/status)
        self.listeners: list = []  # fn(kind, note_id) after save/delete (see listen())
        # SQLite metadata/FTS index (app/meta.py): serves all()/find_duplicate()/signature() without
        # re-reading every file. None or .ok False -> the file-reading code below is used instead.
        self.meta = None
        try:
            from .meta import MetaIndex
            self.meta = MetaIndex(self)
        except Exception as e:
            print(f"[research_brain] metadata index disabled: {applog.why(e)}")

    @property
    def notes_dir(self) -> Path:
        """The Notes folder: where a note you write outside the app (in Obsidian, a text editor) goes."""
        return self.layout.type_dir("note")

    def pdfs_away(self) -> paths.Unreadable | None:
        """The papers folder, when it held PDFs and is not there."""
        from . import papers, privacy
        from .layout import PDFS_DIR
        if os.path.lexists(self.pdf_dir) or not privacy.folder_had(self.root, PDFS_DIR):
            return None
        if self.pdf_dir != papers.default_folder(self.root):
            return paths.Away(self.pdf_dir, papers.WHAT, self.root / "state" / papers.CONFIG, '"folder"')
        # (or there are no notes at all, and the library starts afresh: Layout.ensure)
        return paths.FolderGone(self.pdf_dir) if self.docs.is_dir() and self.layout.had else None

    def away(self) -> list[paths.Unreadable]:
        """What is not where it was: the documents folder, or each folder in it that held notes or PDFs (of Topics, app/topics.py says it)."""
        if not self.docs.is_dir():
            return [paths.Away(self.docs, "The folder with your papers and notes", self.root / "state" / paths.LIBRARY_CONFIG, '"documents"')]
        pdfs = self.pdfs_away()
        return [*map(paths.FolderGone, self.layout.gone), *([pdfs] if pdfs else [])]

    def _meta_ok(self) -> bool:
        return self.meta is not None and self.meta.ok

    def signature(self) -> str:
        """Changes whenever any note file changes (here or edited externally, e.g. in Obsidian)."""
        if self._meta_ok():
            return self.meta.signature()
        parts = [str(self.rev)] + [f"{nid}:{st[0]}:{st[1]}" for nid, st in sorted(self.layout.scan().items())]
        return "|".join(parts)

    # ---------- paths ----------
    def note_path(self, nid: str) -> Path:
        """The note's file in the documents folder (app/layout.py); for an id with no file, a path that
        doesn't exist."""
        if not re.fullmatch(r"[a-z0-9][a-z0-9-]*", nid or ""):
            raise KeyError(nid)
        return self.layout.path(nid) or self.docs / ".no-such-note" / f"{nid}.md"

    def pdf_path(self, nid: str) -> Path:
        """Where paper `nid`'s PDF is: in one of your folders of papers if it's linked there (app/linked.py),
        otherwise <papers folder>/<id>.pdf."""
        self.note_path(nid)  # validates id
        linked = self.links.path_of(nid)
        return linked if linked is not None else self.pdf_dir / f"{nid}.pdf"

    def is_linked(self, nid: str) -> bool:
        """Its PDF is a file in one of your folders of papers: research brain never moves or deletes it."""
        return self.links.path_of(nid) is not None

    def text_path(self, nid: str) -> Path:
        self.note_path(nid)
        return self.text_dir / f"{nid}.txt"

    def put_pdf(self, nid: str, src: Path, copy: bool = False) -> Path:
        """Store `src` as paper `nid`'s PDF, the one way every import does it: checks there is room on the
        papers folder's disk first (raises app/diskspace.DiskFull, leaving nothing behind), and with "keep
        new PDFs online only" on, hands the file to the sync app to free once uploaded."""
        from . import diskspace, papers
        if self.is_linked(nid):  # a new PDF for a paper whose linked file is gone: it goes in the papers folder,
            self.links.unlink(nid)  # never into your own folder
        if away := self.pdfs_away():
            raise away
        dest = self.pdf_path(nid)
        diskspace.put_file(Path(src), dest, online_only=papers.online_only(self.root), copy=copy)
        return dest

    def add_pdf(self, nid: str, src: Path, text: str, copy: bool = False) -> None:
        """A paper's PDF and the text read from it, the one way every import stores them. The text first: a PDF without
        it, if the app stopped in between, was never read, and the same file added again is "already in your library".
        The text of a paper still without its PDF is there when the PDF is added again."""
        with self.lock:
            had, linked = self.text_path(nid).exists(), self.get(nid)["source"] == "linked"
            self.write_text(nid, text)
            try:
                self.put_pdf(nid, src, copy=copy)
            except BaseException:
                if not had:
                    self.text_path(nid).unlink(missing_ok=True)
                raise
            self.rev += 1  # what is worked out from the notes sees the PDF
            if linked:  # it was a link and its text: its file says that it has the PDF now
                self.save(self.get(nid))

    def fill_missing_abstracts(self) -> list[str]:
        """Give every paper that has PDF text but no abstract the one its PDF prints (see write_text).
        Runs at startup for papers stored before this existed; idempotent. Returns the ids it changed."""
        from .pdftext import guess_abstract
        changed: list[str] = []
        for n in self.all():
            if n.get("type") == "fragment" or (n.get("abstract") or "").strip():
                continue
            tp = self.text_path(n["id"])
            if not tp.is_file():
                continue
            try:
                abstract = guess_abstract(tp.read_text(encoding="utf-8", errors="replace")[:200_000])
            except OSError:
                continue
            if not abstract:
                continue
            with self.lock:
                try:
                    full = self.get(n["id"])
                except KeyError:
                    continue
                if (full.get("abstract") or "").strip() or full.get("_yaml_error"):
                    continue
                full["abstract"] = abstract
                self.save(full)
                changed.append(n["id"])
        return changed

    def write_text(self, nid: str, text: str, note: dict | None = None) -> bool:
        """Store a paper's PDF text, and fill its abstract from the text when it has none (many journals'
        records, APS's among them, carry no abstract, though the PDF prints one). With `note`, the abstract is
        set on that dict and the caller saves it; otherwise the note is saved here. True if text was written."""
        if not text.strip():
            return False
        from .pdftext import guess_abstract
        with self.lock:
            tp = self.text_path(nid)
            part = tp.with_name(f".{tp.name}.part")
            fsio.write_atomic(tp, text, part)
            n = note if note is not None else self.get(nid)
            if not (n.get("abstract") or "").strip() and n.get("type") != "fragment":
                abstract = guess_abstract(text)
                if abstract:
                    n["abstract"] = abstract
                    if note is None:
                        self.save(n)
        self._notify("text", nid)
        return True

    # ---------- read/write ----------
    def read_file(self, nid: str, path: Path, last: dict | None = None) -> dict:
        """The note in the file at `path`. One that isn't UTF-8 (an old Windows editor, another program) is shown as
        well as it can be read and never saved over, like one whose properties can't be read. Of a file that was wiped or
        cut short (torn) you get the note as it was last read (`last`, else what the index has): private, and not saved
        over; put_back writes it to the file again, unless nothing of it is known (_lost). A note that was private and has lost all its properties stays so until you say otherwise."""
        from . import privacy
        from .meta import _copy
        try:
            raw, why = fsio.read_text(path), ""  # retries a Windows sharing violation (a save swapping it in)
        except UnicodeDecodeError:
            from .noteimport import _decode
            raw, why = _decode(fsio.read_bytes(path)), "not saved as UTF-8"
        raw = raw.replace("\r\n", "\n").removeprefix("\ufeff")
        last = last or self._last_read(nid)
        if cut := torn(raw, _had_properties(last)):
            note = self._parse(nid, "")
            if last and (last.get("_torn") or not last.get("_yaml_error")):
                note = {**_copy(last), "has_pdf": note["has_pdf"], "has_text": note["has_text"]}
            else:
                note = {**note, **({"title": last["title"], "type": last["type"], "body": last["body"]} if last else {}), "_lost": True}
            return {**note, "_yaml_error": cut, "_torn": True}
        note = self._parse(nid, raw, why)
        if not raw.startswith("---\n") and (
                _had_properties(last) and privacy.alone(self.root, last) if last else note["has_text"] and privacy.seen(self.root, nid)):
            set_private(note, True)
        return note

    def _parse(self, nid: str, raw: str, yaml_error: str = "") -> dict:
        meta: dict = {}
        body = raw
        raw = raw.replace("\r\n", "\n").removeprefix("\ufeff")
        if raw.startswith("---\n"):
            end = raw.find("\n---\n", 3)
            if end == -1 and raw.rstrip().endswith("\n---"):
                end = len(raw.rstrip()) - 4
            if end != -1:
                try:
                    loaded = load_frontmatter(raw[4:end + 1])
                    meta = loaded if isinstance(loaded, dict) else {}
                except yaml.YAMLError as e:
                    meta = {}
                    yaml_error = yaml_why(e)
                body = raw[end + 5:]
        note = {k: (list(v) if isinstance(v, list) else v) for k, v in FIELDS_DEFAULTS.items()}
        for k in FIELDS_DEFAULTS:
            if k in meta and meta[k] is not None:
                note[k] = meta[k]
        note["id"] = nid
        note["body"] = body.rstrip("\n")
        # properties we don't know (added in Obsidian or another tool) ride along untouched and are
        # written back on save, so editing a note here never deletes them
        note["_extra"] = {str(k): v for k, v in meta.items()
                          if k not in FIELDS_DEFAULTS and k not in ("id", "body") and not str(k).startswith("_")}
        # normalise types (files may be hand-edited, e.g. in Obsidian: `tags: foo`, `authors: 5`, `links: [a, null]`)
        for k in ("authors", "tags", "links", "cites"):
            v = note[k]
            if isinstance(v, str):
                v = [s.strip() for s in v.split(",")] if k != "authors" else [v]
            elif not isinstance(v, (list, tuple)):
                v = [] if v is None else [v]
            note[k] = [str(x) for x in v if x is not None and str(x).strip()]
        if not isinstance(note["critique"], dict):
            note["critique"] = None
        note["selector"] = normalize_selector(note.get("selector"))
        note["csl"] = note["csl"] if isinstance(note.get("csl"), dict) and note["csl"] else None
        hist = note["critiques"] if isinstance(note["critiques"], list) else []
        hist = [c for c in hist if isinstance(c, dict) and c.get("text")]
        # migrate: a note written before critique history has only `critique`; it becomes the first entry
        if note["critique"] and note["critique"].get("text") and not any(
                c.get("at") == note["critique"].get("at") and c.get("text") == note["critique"]["text"] for c in hist):
            hist.append(note["critique"])
        hist.sort(key=lambda c: str(c.get("at") or ""))
        note["critiques"] = [{"text": str(c["text"]), "at": str(c.get("at") or ""),
                              "summary_snapshot": str(c.get("summary_snapshot") or "")} for c in hist]
        for k in ("year", "page"):
            try:
                note[k] = int(note[k]) if note[k] not in (None, "") else None
                if note[k] is not None and abs(note[k]) >= 1 << 63:  # (more than the library's index can hold)
                    note[k] = None
            except (TypeError, ValueError):
                note[k] = None
        for k in ("title", "venue", "doi", "arxiv", "s2_id", "url", "abstract", "summary", "created", "updated",
                  "parent", "quote", "locator", "zotero_key", "zotero_note", "status", "saved_because", "meta_source", "meta_checked",
                  "question_status", "answer", "last_seen"):
            v = note[k]
            # Obsidian's Date & time properties are written unquoted, so YAML reads them as dates;
            # isoformat() keeps the "T" that str() would drop.
            note[k] = "" if v is None else v.isoformat() if isinstance(v, (dt.date, dt.datetime)) else str(v)
        if note["type"] not in TYPES:
            note["type"] = "note"
        if note["status"] not in STATUSES:
            note["status"] = ""
        if note["type"] == "question":
            if note["question_status"] not in QUESTION_STATUSES:
                note["question_status"] = "open"
        else:
            note["question_status"] = ""
        note["saved_because"] = " ".join(note["saved_because"].split())  # one line
        if not note["title"]:
            note["title"] = nid
        note["has_pdf"] = self.pdf_path(nid).exists()
        note["has_text"] = self.text_path(nid).exists()
        # a PDF attached later (extension "Save PDF", open-access download, upload) upgrades a linked paper;
        # the next save writes source: pdf
        src = str(note.get("source") or "").strip().lower()
        note["source"] = "pdf" if note["has_pdf"] else (src if src in SOURCES and src != "pdf" else "")
        if yaml_error:
            note["_yaml_error"] = yaml_error  # save() refuses to overwrite the file (see FrontmatterError)
        return note

    # always written, even empty; every other property is left out while empty, so a file shows only
    # what the note has (reading fills the rest in from FIELDS_DEFAULTS)
    ALWAYS = ("type", "title", "created", "updated")

    def _dump(self, note: dict) -> str:
        meta = {"id": note["id"]}
        for k in ("type", "title", *FIELDS_DEFAULTS):
            if k in meta:
                continue
            v = note.get(k, FIELDS_DEFAULTS[k])
            if k in self.ALWAYS or not (v is None or v == "" or v == [] or v == {}):
                meta[k] = v
        for k, v in (note.get("_extra") or {}).items():
            if k not in meta:
                meta[k] = v
        # one property per line (a mapping of plain values would otherwise collapse to one {...} line);
        # lists stay compact, as before ([a, b])
        def one(k, v) -> str:
            compact = isinstance(v, list) and all(not isinstance(x, (dict, list)) for x in v)
            return yaml.dump({k: v}, Dumper=NoAliasDumper, sort_keys=False, allow_unicode=True, width=1000,
                             default_flow_style=None if compact else False)
        front = "".join(one(k, v) for k, v in meta.items())
        if len(front) > MAX_FRONTMATTER_BYTES:  # load_frontmatter would refuse it: the note could be saved and never opened
            raise FrontmatterError(f"This note's properties (its summary, questions and answers and so on) would be larger than "
                                   f"{MAX_FRONTMATTER_BYTES >> 20} MB, and the note could not be opened again. It was not saved: "
                                   "shorten the text, or put it in the note's body.")
        body = note.get("body", "") or ""
        return f"---\n{front}---\n{body}\n"

    def get(self, nid: str) -> dict:
        path = self.note_path(nid)
        try:
            return self.read_file(nid, path)
        except FileNotFoundError:
            pass
        # Not where it was: a save may be renaming it right now (a new title moves the file). Wait for any
        # save in progress, then look again; without this a read during the rename said the note was gone.
        with self.lock:
            path = self.note_path(nid)
            try:
                return self.read_file(nid, path)
            except FileNotFoundError:
                if (self.layout.unread or self.layout.gone) and (last := self._last_read(nid)):  # its file is one that can't be opened just now
                    if self.layout.went(nid):
                        raise self.away()[0] from None
                    raise OSError(errno.EBUSY, "it could not be read", str(self.docs / f"{last['title']}.md")) from None
                raise KeyError(nid) from None

    def _last_read(self, nid: str) -> dict | None:
        """The note as the index has it, whether or not its file can be read now."""
        return self.meta.notes.get(nid) if self._meta_ok() else None

    def torn(self) -> list[dict]:
        """The notes whose files were wiped or cut short (read_file), for the window to tell."""
        return [n for n in list(self.meta.notes.values()) if n.get("_torn")] if self._meta_ok() else []

    def put_back(self, nid: str, note: dict | None = None) -> dict:
        """Write the note as it was last read (or `note`, from one of its versions) to its wiped or cut short file. What the
        file holds is kept in the library's .trash."""
        with self.lock:
            now = self.get(nid)
            if not now.get("_torn"):
                return now
            saved = self._put_back(now, note)
        self._notify("saved", nid)
        return saved

    def _put_back(self, now: dict, note: dict | None = None) -> dict:
        if note is None and now.get("_lost"):
            raise FrontmatterError(f"Not everything “{now['title']}” said is known here, so it can't be put back. Look under Versions, or put "
                                   f"back an earlier copy of {self.note_path(now['id'])}, from a backup or your cloud service.")
        text = self._dump(note or now)
        path = self.note_path(now["id"])
        fsio.write_atomic(self._trash_folder(now["id"]) / f"{now['id']}.damaged", fsio.read_bytes(path))
        fsio.write_atomic(path, text, fsio.long(path.with_name(f".{path.name}.tmp")))
        self.layout.remember(now["id"], path)
        self.rev += 1
        saved = self._parse(now["id"], text)  # (not get: that goes by what it was)
        if self.meta is not None:
            self.meta.put(saved)
        return saved

    def exists(self, nid: str) -> bool:
        """Whether the note is there, also while its file, or the folder it is in, can't be opened."""
        try:
            p = self.note_path(nid)
        except KeyError:
            return False
        return os.path.exists(p) or bool((self.layout.unread or self.layout.gone) and self._last_read(nid))

    def _seen(self, nid: str) -> tuple | None:
        try:
            s = self.note_path(nid).stat()
            return s.st_mtime_ns, s.st_size
        except (KeyError, OSError):
            return None

    def save(self, note: dict, touch: bool = True, seen: tuple | None = None) -> dict:
        """Write the note. touch=False keeps its `updated` time (bookkeeping such as a citation key). seen: the time and
        size of its file as `note` was read from it (_seen): when a sync program has written it since, that is kept."""
        with self.lock:
            if note.get("_torn"):
                raise TornNote(note, self.note_path(note["id"]))
            if note.get("_yaml_error"):
                raise FrontmatterError(f"{self.note_path(note['id']).name} has invalid frontmatter ({note['_yaml_error']}). "
                                       "Fix the file in a text editor; saving now would erase its properties.")
            if touch or not note.get("updated"):
                note["updated"] = now_iso()
            self.note_path(note["id"])  # validates the id
            current = self.layout.current(note["id"])  # no disk walk for a brand-new note
            path = self.layout.target(note, current)  # its type's folder, named after its title
            if not self.docs.is_dir():  # its drive went away, or it was moved: not made anew, with only this note in it
                raise self.away()[0]
            if gone := next((d for d in self.layout.gone if d in path.parents and not d.exists()), None):
                raise paths.FolderGone(gone)
            fsio.long(path.parent).mkdir(parents=True, exist_ok=True)
            at = current or path
            tmp = fsio.long(at.with_name(f".{at.name}.tmp"))  # hidden, so watchers and Obsidian ignore it
            # flushed to the disk before it is swapped in, and the folder after (fsio.write_atomic): a power cut
            # leaves the old note or the new one, never an empty or half file. Disk full mid-write: the old one.
            if current is not None:  # the text as it was, kept as a version when this save changes it (app/versions.py)
                from . import versions
                if seen and self._seen(note["id"]) not in (seen, None):
                    versions.keep_current(self, note["id"], "replaced")
                    self.notices.append(fsio.Notice(f"“{note['title']}” was changed by another program just as it was saved here. "
                                                    "What it wrote is under Versions, at the foot of the note.", note["id"]))
                versions.before_save(self, note, current)
            fsio.write_atomic(at, self._dump(note), tmp)
            # its title changed, or it moves to its folder: the file it is in is saved first and then renamed, so that
            # there is one file of it whenever the app stops (as text: on Windows two paths are equal in any case)
            if str(at) != str(path):
                try:
                    fsio.replace(at, path)
                except OSError:  # held by another program: saved under its old name, and renamed by its next save
                    path = at
            self.layout.remember(note["id"], path)
            if note.get("type") == "paper" and current is not None and current.stem != path.stem:
                self.layout.move_highlights(current.stem, path.stem)  # its highlights folder follows
            self.rev += 1
            saved = self.get(note["id"])
            if self.meta is not None:
                self.meta.put(saved)
        self._notify("saved", saved["id"])
        return saved

    def untrash(self, nid: str, src: Path, parent: str = "") -> bool:
        """A deleted note's file back from the trash, as it is when it can't be saved (not UTF-8, properties that can't be
        read): you see it then as you did before. With `parent`, only a highlight of that note. False: nothing done."""
        from .noteimport import _decode
        note = self.read_file(nid, src)
        if why := note.get("_yaml_error"):
            said = dict(re.findall(r"(?m)^(type|parent|title):[ \t]*['\"]?(.*?)['\"]?[ \t]*$", _decode(src.read_bytes())[:8000].partition("\n---")[0]))
            note = {**note, **{k: v for k, v in said.items() if v and (k != "type" or v in TYPES)}}
        if parent and (note.get("type") != "fragment" or note.get("parent") != parent):
            return False
        if not why:
            self.save(note, touch=False)
            return True
        with self.lock:
            path = self.layout.target(note)
            fsio.long(path.parent).mkdir(parents=True, exist_ok=True)
            fsio.move(src, path)
            self.layout.remember(nid, path)
            self.rev += 1
            if self.meta is not None:
                self.meta.put(self.get(nid))
        self._notify("saved", nid)
        return True

    def listen(self, fn) -> None:
        """fn(kind, note_id) after every save ("saved"), delete ("deleted") or new PDF text ("text"), outside the store lock.
        Listeners must be quick (e.g. poke a background worker) and never raise into the caller."""
        self.listeners.append(fn)

    def _notify(self, kind: str, nid: str) -> None:
        for fn in list(getattr(self, "listeners", ())):
            try:
                fn(kind, nid)
            except Exception as e:
                print(f"[research_brain] store listener failed: {applog.why(e)}")

    def count(self) -> int:
        """How many notes there are, without copying them all (asked every 30 s)."""
        if self.meta is not None and self.meta.ok:
            self.meta.sync()
            return len(self.meta.notes)
        return len(self.all())

    def all(self) -> list[dict]:
        if self._meta_ok():
            return self.meta.all()
        return self.all_files()

    def all_files(self) -> list[dict]:
        """Every note parsed straight from its file (the fallback when the SQLite index is unavailable)."""
        out = []
        for nid in sorted(self.layout.scan()):
            p = self.layout.path(nid)
            try:
                out.append(self.read_file(nid, p))
            except (KeyError, OSError, AttributeError):
                continue
            except Exception as e:  # one unreadable hand-edited file must not take down the whole library
                print(f"[research_brain] skipping {nid}: {applog.why(e)}")
                continue
        return out

    def new_id(self, title: str, year: int | None = None) -> str:
        base = slugify(title)
        if year:
            base = f"{base}-{year}"
        nid, i = base, 2
        with self.lock:
            self.layout.scan()  # once; then the map answers (no disk walk per candidate)
            while self.layout.known(nid) or self._last_read(nid):
                nid = f"{base}-{i}"
                i += 1
            return nid

    def create(self, fields: dict) -> dict:
        with self.lock:
            note = {k: (list(v) if isinstance(v, list) else v) for k, v in FIELDS_DEFAULTS.items()}
            note["body"] = ""
            for k, v in fields.items():
                if k in FIELDS_DEFAULTS or k == "body":
                    note[k] = v
            note["title"] = (note.get("title") or "").strip() or "Untitled"
            if note.get("type") not in TYPES:
                note["type"] = "note"
            if note["type"] == "paper" and "status" not in fields:
                note["status"] = "to-read"  # a newly added paper is waiting to be read
            if note["type"] == "question" and note.get("question_status") not in QUESTION_STATUSES:
                note["question_status"] = "open"
            note["links"] = []
            if fields.get("private") is not None:
                set_private(note, fields["private"])
            if note["type"] == "fragment":
                base = f"{note['parent']}-{slugify(note['title'], 30)}"
                note["id"] = self.new_id(base[:90])
            else:
                note["id"] = self.new_id(note["title"], note.get("year") if note["type"] == "paper" else None)
            if fields.get("private") is None:
                from . import privacy
                if privacy.was_private(self, note["id"]):  # deleted while private, and here again (its file renamed, a
                    # sync), or a note of the same name, whose version history holds the private one's text
                    set_private(note, True)
            note["created"] = now_iso()
            # reserve the file immediately so concurrent creates don't collide
            return self.save(note)

    def update(self, nid: str, fields: dict) -> dict:
        with self.lock:
            seen = self._seen(nid)
            note = self.get(nid)
            if "private" in fields:  # app/privacy.py: true/false in the frontmatter, None = the type's default
                set_private(note, fields["private"])
            for k, v in fields.items():
                if k not in EDITABLE:
                    continue
                if k in ("tags", "authors"):
                    if isinstance(v, str):
                        v = [s.strip() for s in v.split(",")]
                    elif not isinstance(v, (list, tuple)):
                        v = []
                    v = [str(s).strip() for s in (v or []) if str(s).strip()]
                elif k not in ("year", "page"):
                    v = "" if v is None else v if isinstance(v, str) else str(v)
                if k in ("year", "page"):
                    try:
                        v = int(v) if v not in (None, "") else None
                    except (TypeError, ValueError):
                        v = None
                if k == "title":
                    v = (v or "").strip() or note["title"]
                if k == "status" and v not in STATUSES and v != "":
                    raise ValueError(f"status must be one of {', '.join(STATUSES)} (or empty)")
                if k == "question_status":
                    if note["type"] != "question":
                        continue
                    if v not in QUESTION_STATUSES:
                        raise ValueError(f"question_status must be one of {', '.join(QUESTION_STATUSES)}")
                if k == "saved_because":
                    v = " ".join(v.split())[:300]
                note[k] = v
            if note.get("csl"):  # the CSL record follows edits of title/authors/year/venue/... (app/metadata.py)
                from .metadata import sync_edit
                sync_edit(note, [k for k in fields if k in EDITABLE])
            return self.save(note, seen=seen)

    def set_fields(self, nid: str, **fields) -> dict:
        """Set non-editable/internal fields (s2_id, doi, critique...)."""
        with self.lock:
            seen = self._seen(nid)
            note = self.get(nid)
            note.update(fields)
            return self.save(note, seen=seen)

    def children(self, nid: str) -> list[dict]:
        if self._meta_ok():
            kids = self.meta.children(nid)
        else:
            kids = [n for n in self.all() if n["type"] == "fragment" and n["parent"] == nid]
        kids.sort(key=lambda n: (n["page"] if n["page"] is not None else 10**6, n["created"]))
        return kids

    def delete(self, nid: str, info: dict | None = None, job=None) -> Path:
        """Move the note, and its highlights, each to a folder of its own in the library's .trash. Returns the note's.
        All of it or nothing: when a file can't be moved, the ones that were are put back. Moving takes no room, so this
        works on a full disk too. What has to be written (the links other notes have to it) comes after; when that can't be,
        `job` (app/unfinished.py) says that it is still to do. info: what Undo has to know; it gets "children" (their
        folders and links) and is kept as restore.json in the note's folder."""
        from . import privacy
        from .layout import PDFS_DIR
        with self.lock:
            ids = [k["id"] for k in self.children(nid)] + [nid]
            notes = {i: self.get(i) for i in ids}
            for i, n in notes.items():  # what goes to the trash, and comes back with Undo, is the note, not its wiped file
                if n.get("_torn") and not n.get("_lost"):
                    notes[i] = self._put_back(n)
            made, moved = {}, []
            try:
                for i in ids:
                    made[i] = self._trash_folder(i)
                if info is not None:
                    info["children"] = [{"id": i, "folder": made[i].name,
                                         "links": [x for x in notes[i]["links"] if x != nid and self.exists(x)]} for i in ids[:-1]]
                    try:
                        fsio.write_atomic(made[nid] / "restore.json", json.dumps(info))
                    except OSError as e:
                        print(f"[research_brain] no undo for the deleted {nid}: {applog.why(e)}")
                for i in ids:
                    text = self.text_path(i)
                    own = [] if self.is_linked(i) else [self.pdf_path(i)]  # (your own file stays where it is: app/linked.py)
                    # with what was read from it: recognised pages (app/ocr.py), tables and equations (app/pdfitems.py),
                    # figures (app/slides_paperfig.py)
                    own += [text, *(text.with_name(f"{i}.{x}.json") for x in ("ocr", "items", "figs"))]
                    # its own file last: until then it is a note that is still there, whose deletion can be done again
                    for p, to in [(p, made[i] / p.name) for p in own if p.exists()] + [(self.note_path(i), made[i] / f"{i}.md")]:
                        fsio.move(p, to)
                        moved.append((p, to))
            except BaseException:
                for p, to in reversed(moved):
                    fsio.move(to, p)
                for d in made.values():
                    fsio.remove_tree(d)
                raise
            for i in ids:
                self.layout.forget(i)
                if self.meta is not None:
                    self.meta.remove(i)
            for p in {p.parent for p, to in moved if to.suffix == ".md"} - {self.layout.type_dir("fragment")}:
                try:  # a highlights folder left empty goes too
                    if p.parent == self.layout.type_dir("fragment") and not any(p.iterdir()):
                        p.rmdir()
                except OSError:
                    pass
            if any(p.suffix == ".pdf" for p, _ in moved) and not any(self.pdf_dir.glob("*.pdf")):
                privacy.note_folder(self.root, PDFS_DIR, False)
            self.rev += 1
            try:
                self.unlink_gone(ids, {x for n in notes.values() for x in n["links"]})
            except OSError as e:
                print(f"[research_brain] the links to {nid} are still to be taken out: {applog.why(e)}")
                if job is not None:
                    job.later = True
        for i in ids:
            self._notify("deleted", i)
        return made[nid]

    def unlink_gone(self, gone: list[str], among=None) -> None:
        """Take deleted notes out of the links of the others (`among`, when it is known which) and of your folders of papers."""
        for i in gone:
            if self.is_linked(i):
                self.links.unlink(i, ignore=True)
        for other in [n["id"] for n in self.all() if set(gone) & set(n["links"])] if among is None else sorted(among - set(gone)):
            if self.exists(other):
                o = self.get(other)
                if not o.get("_yaml_error"):  # never rewrite a file we couldn't parse
                    o["links"] = [x for x in o["links"] if x not in gone]
                    self.save(o)

    def _trash_folder(self, nid: str) -> Path:
        """A new folder in the trash, even when the same id was deleted earlier in this second (a highlight's id is reused
        once it's gone): sharing one, the second file replaced the first, and its Undo had no folder."""
        self.trash_dir.mkdir(parents=True, exist_ok=True)
        stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
        dest, i = self.trash_dir / f"{nid}-{stamp}", 2
        while True:
            try:
                dest.mkdir()
                return dest
            except FileExistsError:
                dest, i = self.trash_dir / f"{nid}-{stamp}-{i}", i + 1

    def link(self, a: str, b: str) -> dict:
        if a == b:
            raise ValueError("Cannot link a note to itself")
        with self.lock:
            na, nb = self.get(a), self.get(b)
            with unfinished.doing(self, "link", a=a, b=b, on=True) as job:
                if b not in na["links"]:
                    na["links"].append(b)
                    self.save(na)
                job.half = True
                if a not in nb["links"]:
                    nb["links"].append(a)
                    self.save(nb)
            return self.get(a)

    def unlink(self, a: str, b: str) -> dict:
        with self.lock:
            na = self.get(a)
            with unfinished.doing(self, "link", a=a, b=b, on=False) as job:
                na["links"] = [x for x in na["links"] if x != b]
                self.save(na)
                job.half = True
                if self.exists(b):
                    nb = self.get(b)
                    nb["links"] = [x for x in nb["links"] if x != a]
                    self.save(nb)
            return self.get(a)

    def find_duplicate(self, doi: str = "", arxiv: str = "", s2_id: str = "") -> dict | None:
        if self._meta_ok():
            return self.meta.find_duplicate(doi, arxiv, s2_id)
        doi, arxiv = (doi or "").lower(), (arxiv or "").lower()
        for n in self.all():
            if s2_id and n["s2_id"] == s2_id:
                return n
            if doi and n["doi"].lower() == doi:
                return n
            if arxiv and n["arxiv"].lower() == arxiv:
                return n
        return None

    # ---------- small JSON files: derived caches in .index, user state in state/ ----------
    STATE_FILES = ("review.json", "engagement.json")

    def _json_path(self, name: str) -> Path:
        if name not in self.STATE_FILES:
            return self.index_dir / name
        state = self.root / "state"
        state.mkdir(exist_ok=True)
        p = state / name
        old = self.index_dir / name
        if not p.exists() and old.exists():  # migrate from the older layout, once
            try:
                fsio.replace(old, p)
            except OSError:
                return old
        return p

    def load_json(self, name: str) -> dict:
        p = self._json_path(name)
        try:
            return fsio.load_json(p)  # retried while Windows has it locked, and set aside when damaged (an empty {} here would be saved over it)
        except OSError:
            return {}

    def save_json(self, name: str, data: dict) -> None:
        with self.lock:
            p = self._json_path(name)
            tmp = p.with_suffix(".tmp")
            fsio.write_atomic(p, json.dumps(data, ensure_ascii=False, indent=1), tmp)  # fsync, replace, fsync the folder
