"""Save a file the page made (a figure as SVG or PNG, a chart's data as CSV, a page as HTML, slides…) the same
way on every computer. Installed by app/server.py; used by RBBlocks.saveFile (static/blocks.js).

The page can't rely on <a download> with a blob: URL: the Mac window (pywebview around WKWebView) doesn't
save those. A real HTTP response marked as an attachment is saved by every window and browser the same way
(the Mac and Windows windows ask where to save it, as for a .bib export), so the page hands the bytes here and
then opens the returned link:

    POST /api/save-file           {name, mime, data (base64) | text} -> {url}
    GET  /api/save-file/{token}   the file, as an attachment, once (it's forgotten after it's fetched or after
                                  10 minutes)
    GET  /api/save-file/{token}/status  {fetched}: whether the window really started the download. One blocked
                                  "Download multiple files" prompt in WebView2 made every later save do nothing,
                                  silently; the page now says so (static/blocks.js saveFile).

Kept in memory only, at most 40 MB in all; nothing is written to disk.
"""
from __future__ import annotations

import base64
import re
import secrets
import threading
import time

from fastapi import APIRouter, HTTPException, Response
from pydantic import BaseModel

router = APIRouter()

TTL = 600
MAX_FILE = 25 * 1024 * 1024
MAX_TOTAL = 40 * 1024 * 1024
MIMES = {"image/svg+xml", "image/png", "image/jpeg", "text/csv", "text/plain", "text/html", "text/markdown",
         "application/json", "application/pdf", "application/zip",
         "application/vnd.openxmlformats-officedocument.presentationml.presentation"}

_files: dict[str, tuple[float, str, str, bytes]] = {}  # token -> (expires, name, mime, bytes)
_lock = threading.Lock()
_fetched: dict[str, float] = {}  # token -> when its download was fetched (kept 10 minutes)


class SaveIn(BaseModel):
    name: str
    mime: str = "application/octet-stream"
    data: str | None = None   # base64
    text: str | None = None


def tidy_name(name: str, fallback: str = "file", limit: int = 120) -> str:
    """A file name suggested from a title: characters a file system refuses become a space, then runs of spaces (or
    hyphens) left where punctuation was are one ("sheaths: making" was "sheaths  making"), and dashes between words
    ("Dose\u2013response") are hyphens. The extension is the caller's."""
    n = re.sub(r"[\u2010-\u2015\u2212]", "-", name or "")
    n = re.sub(r'[\x00-\x1f\\/:*?"<>|]+', " ", n)
    n = re.sub(r"\s+", " ", n)
    n = re.sub(r"-{2,}", "-", n)
    n = re.sub(r"\s*-\s*(?=\s|$)|(?<=\s)-\s*", " ", n)  # a hyphen left alone between spaces goes
    n = re.sub(r"\s+", " ", n).strip().strip(".").strip()
    return (n or fallback)[:limit].strip()


def _safe_name(name: str) -> str:
    return tidy_name(name, "file", 120)


def _prune(now: float) -> None:
    for k in [k for k, v in _files.items() if v[0] < now]:
        _files.pop(k, None)


@router.post("/api/save-file")
def save_file(body: SaveIn):
    if body.mime not in MIMES:
        raise HTTPException(400, "That kind of file can't be saved")
    if body.data is not None:
        try:
            raw = base64.b64decode(body.data, validate=True)
        except ValueError:
            raise HTTPException(400, "The file's contents are not valid")
    elif body.text is not None:
        raw = body.text.encode("utf-8")
    else:
        raise HTTPException(400, "Nothing to save")
    if len(raw) > MAX_FILE:
        raise HTTPException(413, "That file is too large to save")
    now = time.monotonic()
    token = secrets.token_urlsafe(18)
    with _lock:
        _prune(now)
        while _files and sum(len(v[3]) for v in _files.values()) + len(raw) > MAX_TOTAL:
            _files.pop(min(_files, key=lambda k: _files[k][0]), None)  # the oldest goes first
        _files[token] = (now + TTL, _safe_name(body.name), body.mime, raw)
    from . import weeks  # the weekly memory's log: the file's name and type, only while that option is on
    weeks.log("saved", name=_safe_name(body.name), type=body.mime)
    return {"url": f"/api/save-file/{token}"}


@router.get("/api/save-file/{token}")
def get_file(token: str):
    with _lock:
        _prune(time.monotonic())
        item = _files.pop(token, None)
        if item is not None:
            now = time.monotonic()
            for k in [k for k, t in _fetched.items() if t < now - TTL]:
                _fetched.pop(k, None)
            _fetched[token] = now
    if item is None:
        raise HTTPException(404, "That file is no longer here: save it again")
    _, name, mime, raw = item
    ascii_name = name.encode("ascii", "replace").decode().replace("?", "_")
    from urllib.parse import quote
    disp = f"attachment; filename=\"{ascii_name}\"; filename*=UTF-8''{quote(name)}"
    return Response(raw, media_type=mime, headers={"Content-Disposition": disp, "Cache-Control": "no-store"})


@router.get("/api/save-file/{token}/status")
def file_status(token: str):
    """Whether the download of a saved file started (its link was fetched): false while it waits or was blocked."""
    with _lock:
        return {"fetched": token in _fetched, "waiting": token in _files}


def install(app) -> None:
    app.include_router(router)
