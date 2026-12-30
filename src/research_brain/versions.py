"""Earlier versions of a note's text, and the check that a save is not based on an old one.

Versions. Before a save changes a note's text, the file as it was is copied to
<library>/.versions/<note id>/<time>-<why>.rbv (the whole file, frontmatter included). While you type, the
autosave runs every second or so, so a copy is kept at most once every GAP seconds (the first edit after a
pause keeps what was there before it); a copy made because something was about to be overwritten on purpose
(a restore, "keep mine" over someone else's change, text you chose to give up) is always kept. Each note keeps
its newest KEEP versions; older ones are deleted. Nothing here ever raises into a save: a version that can't be
written is skipped, the save goes on.

    before_save(store, note, path)   called by Store.save with the file about to be replaced
    keep(store, nid, text, why, force=False) -> version id | None
    listing(store, nid) -> [{id, at, why, title, chars, words, preview}], newest first
    get(store, nid, vid) -> {id, at, why, title, body, tags, other: {its title, summary, abstract, answer...
                                     that the note doesn't say now, of a version that is not "Before an edit"}}
    restore(store, nid, vid) -> the note, with that version's title, text, tags and `other` (what was there is kept first)

Stale saves. GET /api/notes/{id} carries "revs": a short hash of each text field (FIELDS). The editor sends the
revs it started from as "base_revs" with a save; stale(current, patch, base_revs) names the fields that were
changed on disk since (by another window or device, another program such as Obsidian, or the app itself) and
that the save would overwrite with something else. The server answers 409 for those and saves nothing. Tags are a set:
what a window added or took away since the ones it had ("tags_was") is done to the ones that are there (join_tags).

What is not a note (a line about you, a finding, an idea card, a line of your week) has one text and no versions: its save
says the text it started from ("was"), and same() refuses it when something else is there by now (Changed, a 409 that
carries that text; the page shows it beside what you typed).
"""
from __future__ import annotations

import datetime as dt
import hashlib
import re
import shutil
from pathlib import Path

from . import applog, fsio

KEEP = 20          # versions kept per note
GAP = 300          # seconds between automatic versions of one note
FIELDS = ("body", "title", "summary", "abstract", "answer", "quote", "saved_because", "authors", "year", "venue", "url",
          "locator", "page")  # what a stale save is checked on (tags: join_tags)
WHY = {"auto": "Before an edit", "replaced": "Replaced by your version", "mine": "Your text, not saved",
       "restore": "Before a restore"}
_VID_RE = re.compile(r"(\d{8}-\d{6}-\d{6})-([a-z]+)")


def folder(store, nid: str) -> Path:
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]*", nid or ""):
        raise KeyError(nid)
    return Path(store.root) / ".versions" / nid


def _files(store, nid: str) -> list[Path]:
    d = folder(store, nid)
    try:
        return sorted((p for p in d.iterdir() if p.suffix == ".rbv" and _VID_RE.fullmatch(p.stem)), reverse=True)
    except OSError:
        return []


def _when(vid: str) -> dt.datetime:
    return dt.datetime.strptime(_VID_RE.fullmatch(vid).group(1), "%Y%m%d-%H%M%S-%f")


def _body_of(raw: str) -> str:
    raw = raw.replace("\r\n", "\n")
    if raw.startswith("---\n"):
        end = raw.find("\n---\n", 3)
        if end != -1:
            return raw[end + 5:]
    return raw


def keep(store, nid: str, text: str, why: str = "auto", force: bool = False) -> str | None:
    """Keep `text` (a note file's whole text) as a version of note `nid`. Not when it is the same as the newest
    version, nor (unless force) within GAP seconds of it. Then prune to the newest KEEP."""
    why = why if why in WHY else "auto"
    files = _files(store, nid)
    if files:
        try:
            if fsio.read_text(files[0]) == text:
                return None
        except OSError:
            pass
        if not force and (dt.datetime.now() - _when(files[0].stem)).total_seconds() < GAP:
            return None
    d = folder(store, nid)
    d.mkdir(parents=True, exist_ok=True)
    vid = f"{dt.datetime.now().strftime('%Y%m%d-%H%M%S-%f')}-{why}"
    fsio.write_atomic(d / f"{vid}.rbv", text)
    for old in _files(store, nid)[KEEP:]:
        try:
            old.unlink()
        except OSError:
            pass
    return vid


def before_save(store, note: dict, path) -> None:
    """Store.save is about to replace `path` with `note`: keep the file as it is when its text differs."""
    try:
        raw = fsio.read_text(path)
        if _body_of(raw).strip() == str(note.get("body") or "").strip():
            return  # bookkeeping (a status, a link, a citation key): the text is the same
        if not _body_of(raw).strip():
            return  # nothing written yet
        keep(store, note["id"], raw)
    except Exception as e:  # never in the way of a save
        if not isinstance(e, FileNotFoundError):
            print(f"[research_brain] couldn't keep a version of {note.get('id')}: {applog.why(e)}")


def keep_current(store, nid: str, why: str) -> str | None:
    """Keep the note as it is on disk now, whatever the gap (it is about to be overwritten on purpose)."""
    try:
        return keep(store, nid, fsio.read_text(store.note_path(nid)), why, force=True)
    except OSError:
        return None


def keep_text(store, nid: str, fields: dict, why: str = "mine") -> str | None:
    """Keep text that was never saved (the editor's, given up for what is on disk) as a version: the note as it
    would have been with those fields."""
    note = dict(store.get(nid))
    for k in FIELDS:
        if k in fields and (k != "body" or isinstance(fields[k], str)):
            note[k] = fields[k]
    return keep(store, nid, store._dump(note), why, force=True)


def _row(store, nid: str, p: Path, full: bool = False) -> dict:
    vid = p.stem
    note = store._parse(nid, fsio.read_text(p))
    body = note.get("body") or ""
    row = {"id": vid, "at": _when(vid).astimezone().isoformat(timespec="seconds"),
           "why": WHY.get(_VID_RE.fullmatch(vid).group(2), WHY["auto"]), "title": note.get("title") or "",
           "chars": len(body), "words": len(body.split())}
    # kept because it was given up, or was about to be: what it says apart from the text that the note doesn't now
    now = store.get(nid) if not vid.endswith("-auto") else note
    other = {k: note.get(k) or "" for k in FIELDS if k != "body" and (note.get(k) or "") != (now.get(k) or "")}
    if full:
        row.update(body=body, tags=list(note.get("tags") or []), other=other)
    else:
        text = next((words(v) for v in other.values() if v), "") if body == (now.get("body") or "") else ""
        row["preview"] = re.sub(r"\s+", " ", text or body).strip()[:160]
    return row


def listing(store, nid: str) -> list[dict]:
    out = []
    for p in _files(store, nid):
        try:
            out.append(_row(store, nid, p))
        except Exception:
            continue
    return out


def get(store, nid: str, vid: str) -> dict:
    if not _VID_RE.fullmatch(vid or ""):
        raise KeyError(vid)
    p = folder(store, nid) / f"{vid}.rbv"
    if not p.is_file():
        raise KeyError(vid)
    return _row(store, nid, p, full=True)


def restore(store, nid: str, vid: str) -> dict:
    v = get(store, nid, vid)
    with store.lock:
        now = store.get(nid)  # KeyError when the note is gone
        if now.get("_torn"):  # its file was wiped: a whole one first, and when that is not known, the version
            note = None
            if now.get("_lost"):
                from .store import set_private
                note = store._parse(nid, fsio.read_text(folder(store, nid) / f"{vid}.rbv"))
                set_private(note, True)
            store.put_back(nid, note)
        keep_current(store, nid, "restore")
        return store.update(nid, {"body": v["body"], "title": v["title"] or None, "tags": v["tags"], **v["other"]})


def forget(store, nid: str) -> None:
    """Delete every kept version of a note (its note was deleted for good)."""
    shutil.rmtree(folder(store, nid), ignore_errors=True)


# ---------------------------------------------------------------- stale saves
def words(value) -> str:
    return "; ".join(str(v) for v in value) if isinstance(value, (list, tuple)) else str(value if value is not None else "")


def rev(value) -> str:
    return hashlib.sha1(words(value).replace("\r\n", "\n").encode("utf-8")).hexdigest()[:12]


def revs(note: dict) -> dict:
    return {k: rev(note.get(k)) for k in FIELDS}


def stale(current: dict, patch: dict, base: dict | None) -> list[str]:
    """The fields of `patch` that changed on disk since `base` (the revs the editor started from) and that the
    save would replace with something else."""
    if not isinstance(base, dict):
        return []
    out = []
    for k in FIELDS:
        if k not in patch or not isinstance(base.get(k), str):
            continue
        now = rev(current.get(k))
        if now != base[k] and now != rev(patch[k]):
            out.append(k)
    return out


def join_tags(now: list, was: list, new: list) -> list:
    """The tags a note has now, with what changed from `was` to `new` done to them."""
    old, want, have = ({str(t).casefold() for t in x} for x in (was, new, now))
    if have == old:
        return new
    return [t for t in now if str(t).casefold() in want or str(t).casefold() not in old] + \
           [t for t in new if str(t).casefold() not in old | have]


GONE = "It was deleted somewhere else, so nothing was saved. If you were writing in it, your words are still in the box to copy."


class Changed(Exception):
    """A save that would replace words it never saw."""

    def __init__(self, now: str, rev: str = ""):
        super().__init__("This was changed somewhere else since you opened it. Nothing was saved over it.")
        self.info = {"code": "changed", "now": now, **({"rev": rev} if rev else {})}


def same(was: str | None, now: str, new: str) -> None:
    if was is not None and now not in (was, new):
        raise Changed(now)
