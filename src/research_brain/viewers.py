"""Which papers are open in a PDF viewer tab right now, so a citation reuses that tab instead of opening another.

Each viewer page (static/viewer.html, static/viewerlink.js) says hello when it opens, again every few seconds and
whenever it gains focus, and goodbye when it closes. The registry forgets a tab that has gone quiet (a crashed tab,
a sleeping laptop). The app asks it which papers are open (GET /api/viewers), and a citation to one of them is
sent to that tab (POST /api/viewers/goto) over the live-update stream (GET /api/events, `viewer-goto`), which the
tab follows to the cited page. That works whichever window the click came from: the Mac or Windows app window
(whose viewers open in your browser), a browser tab, or another viewer.

  GET  /api/viewers                  {papers: {paper_id: tabs}}
  POST /api/viewers/hello            {tab, paper, focused?}   a viewer is open (and maybe focused)
  POST /api/viewers/bye              {tab}                     it closed
  POST /api/viewers/goto             {paper, hash, n}          -> {reused: bool, tab}  (reused once the tab confirms)
  POST /api/viewers/went             {tab, n}                  the tab followed goto n
  POST /api/viewers/select           {paper, show?}            a viewer's citation: the app selects that paper
                                                               (show: its own window opens the note and comes forward)
"""
from __future__ import annotations

import os
import re
import threading
import time
from urllib.parse import quote

from fastapi import APIRouter
from pydantic import BaseModel

STALE_AFTER = float(os.environ.get("RB_VIEWER_STALE") or 25.0)  # seconds without a hello: the tab is gone (viewers say hello every 8 s)
# seconds a tab has to confirm it followed a citation. A busy computer delivers the goto to a tab that is drawing pages
# a second or two late (up to 1.4 s measured with many browsers at once), and a tab that misses the window gets a
# second tab opened beside it, so the window is generous: only a tab whose browser quit without a goodbye costs it
CONFIRM_WITHIN = 5.0
_ID = re.compile(r"^[A-Za-z0-9_.:-]{1,200}$")
_TAB = re.compile(r"^[A-Za-z0-9_-]{6,64}$")


class Registry:
    """Open viewer tabs: tab -> {paper, seen, focused}. Thread-safe; time is injectable for tests."""

    def __init__(self, clock=time.monotonic, stale_after: float = STALE_AFTER):
        self._tabs: dict[str, dict] = {}
        self._waits: dict[str, threading.Event] = {}
        self._acked: dict[str, float] = {}  # nonces already confirmed (a same-browser tab can confirm first)
        self._lock = threading.Lock()
        self.clock, self.stale_after = clock, stale_after

    def _prune(self, now: float) -> None:
        for t in [t for t, v in self._tabs.items() if now - v["seen"] > self.stale_after]:
            del self._tabs[t]

    def hello(self, tab: str, paper: str, focused: bool = False) -> None:
        now = self.clock()
        with self._lock:
            v = self._tabs.get(tab)
            if v is None or v["paper"] != paper:
                v = self._tabs[tab] = {"paper": paper, "seen": now, "focused": 0.0}
            v["seen"] = now
            if focused:
                v["focused"] = now

    def bye(self, tab: str) -> None:
        with self._lock:
            self._tabs.pop(tab, None)

    def papers(self) -> dict[str, int]:
        with self._lock:
            self._prune(self.clock())
            out: dict[str, int] = {}
            for v in self._tabs.values():
                out[v["paper"]] = out.get(v["paper"], 0) + 1
            return out

    def tab_for(self, paper: str) -> str | None:
        """The open tab showing `paper` that you used last (focused most recently, then said hello most recently)."""
        with self._lock:
            self._prune(self.clock())
            mine = [(v["focused"], v["seen"], t) for t, v in self._tabs.items() if v["paper"] == paper]
            return max(mine)[2] if mine else None

    # A goto is confirmed by the tab that followed it (POST /api/viewers/went). A tab that never confirms (its
    # browser quit without saying goodbye) is forgotten, so the next citation opens a fresh one.
    def expect(self, n: str) -> threading.Event:
        with self._lock:
            ev = self._waits.setdefault(n, threading.Event())
            if n in self._acked:
                ev.set()
            return ev

    def went(self, n: str) -> None:
        with self._lock:
            self._acked[n] = self.clock()
            for k in [k for k, t in self._acked.items() if self.clock() - t > 60]:
                del self._acked[k]
            ev = self._waits.get(n)
        if ev:
            ev.set()

    def done(self, n: str) -> None:
        with self._lock:
            self._waits.pop(n, None)


registry = Registry()
router = APIRouter()
_publish = [None]
_window = [None]


def install(app, *, publish, app_window=None) -> None:
    """`app_window()`: research brain's own Mac or Windows window is open (server.desktop_active)."""
    _publish[0] = publish
    _window[0] = app_window
    app.include_router(router)


class HelloIn(BaseModel):
    tab: str
    paper: str
    focused: bool = False


class TabIn(BaseModel):
    tab: str


class WentIn(BaseModel):
    tab: str = ""
    n: str


class GotoIn(BaseModel):
    paper: str
    hash: str = ""
    n: str = ""  # a nonce: the same goto also sent over the browser's BroadcastChannel is followed once


class SelectIn(BaseModel):
    paper: str
    show: bool = False   # a link to the paper's note was clicked: the app's own window opens it and comes forward


def _ok_paper(p: str) -> bool:
    return bool(_ID.match(p or ""))


def _clean_hash(h: str) -> str:
    """The part of a viewer link after '#': page=N, hl=..., near=1, frag=... (nothing that could run).

    The quote is URI-encoded by the page (encodeURIComponent), which leaves ! ' ( ) * as they are: a quote with
    "(Fig. 3)" or "it's" in it keeps its place. The viewer only reads the hash as text, it never runs it."""
    h = (h or "").lstrip("#")[:4000]
    if re.fullmatch(r"[A-Za-z0-9_.~%&=+\-!'()*,;:@/?]*", h):
        return h
    m = re.search(r"(?:^|&)page=(\d{1,6})(?:&|$)", h)  # anything else: still the page
    return f"page={m.group(1)}" if m else ""


@router.get("/api/viewers")
def api_viewers():
    return {"papers": registry.papers()}


@router.post("/api/viewers/hello")
def api_viewers_hello(body: HelloIn):
    if _TAB.match(body.tab) and _ok_paper(body.paper):
        registry.hello(body.tab, body.paper, body.focused)
    # "app": research brain's own window is open, so a link to a note is shown there and not in a browser tab
    return {"ok": True, "app": _app_window()}


def _app_window() -> bool:
    try:
        return bool(_window[0] and _window[0]())
    except Exception:
        return False


@router.post("/api/viewers/bye")
def api_viewers_bye(body: TabIn):
    registry.bye(body.tab)
    return {"ok": True}


@router.post("/api/viewers/goto")
def api_viewers_goto(body: GotoIn):
    if not _ok_paper(body.paper):
        return {"reused": False}
    tab = registry.tab_for(body.paper)
    if not tab or not _publish[0]:
        return {"reused": False}
    n = body.n if re.fullmatch(r"[A-Za-z0-9]{1,24}", body.n or "") else ""
    ev = registry.expect(n) if n else None
    _publish[0]({"type": "viewer-goto", "tab": tab, "paper": body.paper, "hash": _clean_hash(body.hash), "n": n})
    if ev is None:
        return {"reused": True, "tab": tab}
    try:
        if ev.wait(CONFIRM_WITHIN):
            return {"reused": True, "tab": tab}
    finally:
        registry.done(n)
    registry.bye(tab)  # it never answered: gone
    return {"reused": False}


@router.post("/api/viewers/went")
def api_viewers_went(body: WentIn):
    if re.fullmatch(r"[A-Za-z0-9]{1,24}", body.n or ""):
        registry.went(body.n)
    return {"ok": True}


@router.post("/api/viewers/select")
def api_viewers_select(body: SelectIn):
    shown = False
    if _ok_paper(body.paper) and _publish[0]:
        if body.show and _app_window():
            # the app's window opens the note, centres it on the map and comes to the front (static/live.js)
            _publish[0]({"type": "desktop-open", "next": "/#note=" + quote(body.paper, safe="")})
            shown = True
        else:
            _publish[0]({"type": "viewer-select", "paper": body.paper})
    return {"ok": True, "shown": shown}
