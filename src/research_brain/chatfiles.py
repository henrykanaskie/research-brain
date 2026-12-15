"""PDFs given to a chat with the paperclip, a drop or a paste (static/chatimg.js): read, not added to the library.

The owner, 2026-12-15: "i also need to be able to upload a pdf to a chat, not just images". The file's text is read
once (app/pdftext.py, in its limited child process) and kept in memory under an id; the upload itself is deleted.
The composer shows a chip for it, and every question sent while the chip is there carries the id, so follow-up
questions still have the file. The text goes to the AI as its own part of the context, just before the question,
whole up to the size a paper chat sends a paper whole (app/budget.py paper_full_chars).

Kept in memory only: a restart forgets them and the chat says to attach the file again. Nothing is written to the
library, its index or the conversation's saved copy (which keeps the file's name only).
"""
from __future__ import annotations

import re
import secrets
import threading

from . import budget

MAX_FILES = 3          # with one question
KEEP = 12              # files remembered at once (the oldest is forgotten)
MIN_TEXT = 200         # characters; less than this in a whole PDF means a scan with no text layer

_lock = threading.Lock()
_files: dict[str, dict] = {}   # id -> {name, text, pages}

NOTE = ("\n\nThe user attached {n} file{s} to this conversation (ATTACHED FILE, in the context). {It} {is_} theirs to "
        "ask about: read {it} closely and answer from {it}, citing pages as (p. N) from the [[page N]] markers. "
        "{It} {is_} not in their library, so do not cite {it} as a library paper.")


def add(name: str, text: str) -> dict:
    """Remember a file's text; returns what the composer's chip shows ({id, name, pages, chars, scanned})."""
    name = re.sub(r"[\x00-\x1f]+", " ", name or "").strip()[:160] or "Attached PDF"
    text = text or ""
    pages = len(re.findall(r"\[\[page \d+\]\]", text))
    fid = secrets.token_hex(8)
    with _lock:
        _files[fid] = {"name": name, "text": text, "pages": pages}
        while len(_files) > KEEP:
            _files.pop(next(iter(_files)))
    body = re.sub(r"\[\[page \d+\]\]", "", text).strip()
    return {"id": fid, "name": name, "pages": pages, "chars": len(body), "scanned": len(body) < MIN_TEXT}


def get(fid: str) -> dict | None:
    with _lock:
        return _files.get(str(fid or ""))


def forget(fid: str) -> None:
    with _lock:
        _files.pop(str(fid or ""), None)


class Gone(Exception):
    """A question names a file the app no longer holds (it was restarted since)."""


def take(ids) -> list[dict]:
    """The files a question carries. Raises Gone for one that is no longer held, ValueError for too many."""
    ids = [str(i) for i in (ids or []) if str(i).strip()]
    if len(ids) > MAX_FILES:
        raise ValueError(f"Attach at most {MAX_FILES} files to one question")
    out = []
    for i in ids:
        f = get(i)
        if f is None:
            raise Gone("An attached file is no longer held (the app was restarted): attach it again.")
        out.append(f)
    return out


def block(files: list[dict]) -> str:
    """The files as a part of the context."""
    cap = budget.get("paper_full_chars")
    parts = []
    for f in files:
        text = f["text"].strip()
        cut = ""
        if len(text) > cap:
            text = text[:cap]
            cut = f" (the first {cap:,} of {len(f['text']):,} characters: the rest was left out for length)"
        if len(re.sub(r"\[\[page \d+\]\]", "", text).strip()) < MIN_TEXT:
            text = "(No text could be read from this PDF: it looks like a scan with no text layer. Say so.)"
        pages = f", {f['pages']} page{'' if f['pages'] == 1 else 's'}" if f["pages"] else ""
        parts.append(f"ATTACHED FILE: {f['name']}{pages}{cut}\n{text}")
    return "\n\n---\n".join(parts)


def note(n: int) -> str:
    if not n:
        return ""
    one = n == 1
    return NOTE.format(n=n, s="" if one else "s", It="It" if one else "They", is_="is" if one else "are",
                       it="it" if one else "them")
