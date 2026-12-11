"""The routes of the local access token (app/localauth.py holds the rules; app/security.py enforces them).

    GET  /enter?t=<ticket>&next=<path>   a one-time ticket made with the token -> this browser's cookie, then the page
    POST /api/local/unlock  {next}       the locked page's button: the server opens research brain in the owner's browser
    POST /api/extension/connect {code}   the browser extension trades a one-time code for its own key
    POST /api/extension/open {next}      the extension asks for a one-time address that opens a page in a signed-in tab
"""
from __future__ import annotations

import time

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse, RedirectResponse, Response
from pydantic import BaseModel

from . import localauth, pairing

router = APIRouter()


def install(app) -> None:
    localauth.token()  # made now, on the first start, so the launcher and the command line find it
    app.include_router(router)


def _local(request: Request) -> bool:
    return pairing.is_local(request.scope, {k.lower(): v for k, v in request.headers.items()})


def _own_base(request: Request) -> str:
    """This server's own address for a one-time link: the name the caller used (already on the Host allowlist,
    app/security.py), with the port this server listens on, never the port in the Host header. That port is the
    caller's to choose, and a link to it would hand the ticket (and the browser's cookie, which browsers send to
    every port of 127.0.0.1) to whatever program listens there."""
    from .security import Policy, split_authority
    auth = split_authority(request.headers.get("host", ""))
    name = auth[0] if auth else "127.0.0.1"
    port = (request.scope.get("server") or (None, None))[1] or Policy().port
    name = f"[{name}]" if ":" in name else name
    return f"http://{name}" if int(port) == 80 else f"http://{name}:{int(port)}"


@router.get("/enter")
def enter(request: Request, t: str = "", next: str = "/"):
    if not _local(request):
        raise HTTPException(404, "Not found")
    if localauth.redeem(t) or request.scope.get("rb_auth") in ("token", "cookie"):
        r = RedirectResponse(localauth.safe_next(next), status_code=303, headers={"Cache-Control": "no-store"})
        r.headers.append("Set-Cookie", localauth.set_cookie_header(request.scope.get("server", (None, None))[1]))
        return r
    return Response(localauth.locked_page(), status_code=401, media_type="text/html; charset=utf-8",
                    headers={"Cache-Control": "no-store"})


class NextIn(BaseModel):
    next: str = "/"


@router.post("/api/local/unlock")
def unlock(body: NextIn, request: Request):
    """The locked page's button. The server opens research brain in the browser of the account it runs as; the
    answer carries nothing, so pressing it from another account gains nothing."""
    if not _local(request):
        raise HTTPException(403, "Available on your computer.")
    with localauth._lock:
        now = time.monotonic()
        localauth._unlocks[:] = [t for t in localauth._unlocks if now - t < 600]
        often = now - localauth._unlocks[-1] < localauth.UNLOCK_EVERY if localauth._unlocks else False
        if often or len(localauth._unlocks) >= localauth.UNLOCK_MAX:
            raise HTTPException(429, "research brain was opened in your browser a moment ago. Look for its window.")
        localauth._unlocks.append(now)
    nxt = localauth.safe_next(body.next)  # the page that was asked for (the PDF viewer, say), never an API address
    if nxt.startswith(("/api/", "/pdf/", "/attachments/", "/enter", "/static/")):
        nxt = "/"
    url = localauth.entry_url(_own_base(request), nxt)
    try:
        import webbrowser
        ok = webbrowser.open(url)
    except Exception:
        ok = False
    if not ok:
        raise HTTPException(503, "Couldn't open a browser here. Run `research-brain link` in a terminal and "
                                 "paste the address it prints.")
    return {"ok": True}


class CodeIn(BaseModel):
    code: str


@router.post("/api/extension/connect", status_code=201)
def extension_connect(body: CodeIn, request: Request):
    """The browser extension trades the one-time code from Library settings for its own key (a paired device:
    listed there, revocable). Only the extension's own origin may ask; the code handling is app/pairing.py's."""
    origin = request.headers.get("origin", "")
    if not _local(request) or not origin.startswith("chrome-extension://"):
        raise HTTPException(403, "Only research brain's browser extension on this computer connects here.")
    client = (request.client.host if request.client else "") or "?"
    try:
        dev, tok = pairing.claim(body.code.strip()[:100], "Browser extension", "extension", client, kind="extension")
    except pairing.PairError as e:
        raise HTTPException(e.status, "This code has expired or was already used. In research brain, open Library "
                                      "settings, Devices, Connect the browser extension for a new one."
                            if e.status != 429 else str(e))
    return JSONResponse({"device": dev, "token": tok}, status_code=201, headers={"Cache-Control": "no-store"})


class OpenIn(BaseModel):
    next: str = "/"


@router.post("/api/extension/open")
def extension_open(body: OpenIn, request: Request):
    """The extension opens a research brain page (the PDF viewer, a note) in a tab: the one-time address that
    signs that tab in. Only for the extension's own key (or the token), on this computer, and only for the
    app's pages."""
    hdrs = {k.lower(): v for k, v in request.headers.items()}
    dev = pairing.device_for(hdrs) if request.scope.get("rb_auth") == "device" else None
    if not _local(request) or (request.scope.get("rb_auth") == "device" and (dev or {}).get("kind") != "extension"):
        raise HTTPException(403, "Only research brain's browser extension on this computer opens pages this way.")
    nxt = localauth.safe_next(body.next)
    if nxt.startswith(("/api/", "/pdf/", "/attachments/", "/enter", "/static/")):
        nxt = "/"
    opened_in_app = False
    if not nxt.startswith("/viewer/"):
        try:
            from . import server as _srv
            if _srv.desktop_active():
                _srv.event_bus.publish({"type": "desktop-open", "next": nxt})
                opened_in_app = True
        except Exception:
            pass
    return JSONResponse({"url": localauth.entry_url(_own_base(request), nxt), "opened_in_app": opened_in_app},
                        headers={"Cache-Control": "no-store"})
