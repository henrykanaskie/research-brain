"""HTTP endpoints for updates (app/updates.py). Installed by app/server.py.

    GET  /api/update?force=false&opened=false
                                  {current, latest, newer, notes, url, published, checked, failed, enabled, system,
                                   can_install, reason, installing, result}
                                  asks again about hourly, when the app was just opened, or when forced; `result` is how the last update from
                                  the app went (once, until POST /api/update/ack)
    POST /api/update/install      {} -> {ok, from, to}: downloads the new version, starts the installer and
                                  stops research brain; the installer starts it again (about a minute)
    GET  /api/update/state        {current, installing, result, progress}: asks nobody (the page polls it while
                                  updating, and once when it opens, to say "Updated to X" at once); progress is
                                  {step: download | try, done, total} while it is still fetching and trying out
    POST /api/update/cancel       {} -> {ok, cancelled}: stop an update that is still downloading or being tried
                                  out (nothing running has been replaced yet); 409 once the installer started
    POST /api/update/ack          {} -> {ok}: the app has shown `result`
"""
from __future__ import annotations

import os
import platform
from types import SimpleNamespace

from fastapi import APIRouter, HTTPException

from . import __version__, updates

router = APIRouter()
ctx = SimpleNamespace(stop=None)


def _system() -> str:
    if platform.system() == "Darwin":
        return f"macOS {platform.mac_ver()[0]}".strip()
    if platform.system() == "Windows":
        return f"Windows {platform.release()}"
    return f"{platform.system()} {platform.release()}"


@router.get("/api/update")
def api_update(force: bool = False, opened: bool = False):
    out = updates.check(force=force, opened=opened)
    ok, why = updates.can_install()
    if ok and out.get("refused"):  # not signed by the project, or changed since: said where Update now would be
        ok, why = False, out["refused"]
    return {**out, "current": __version__, "system": _system(), "can_install": ok, "reason": why,
            "installing": updates.in_progress(), "result": updates.last_result(), "shown_result": updates.shown_result()}


@router.get("/api/update/state")
def api_update_state():
    return {"current": __version__, "installing": bool(updates.in_progress()), "result": updates.last_result(),
            "progress": updates.progress()}


@router.post("/api/update/cancel")
def api_update_cancel(body: dict):
    """Stop an update that is still being downloaded or tried out. Once the installer has started (research brain
    is stopping to be replaced) there is nothing left to cancel here: 409."""
    if updates.in_progress():
        raise HTTPException(409, "The update is already being installed and can't be cancelled now.")
    if not updates.progress():
        return {"ok": True, "cancelled": False}
    updates.cancel()
    return {"ok": True, "cancelled": True}


@router.post("/api/update/ack")
def api_update_ack(body: dict):
    updates.acknowledge()
    return {"ok": True}


@router.post("/api/update/install")
def api_update_install(body: dict):
    """A JSON body is required, so (like /api/quit) only this app's own pages can ask."""
    if updates.in_progress():
        raise HTTPException(409, "An update is already installing.")
    ok, why = updates.can_install()
    if not ok:
        raise HTTPException(409, why)
    info = updates.fetch()
    if not info or not updates.parse(str(info.get("version", ""))):
        raise HTTPException(502, "Couldn't reach the update. Check the internet connection and try again.")
    if not updates.newer(info["version"]):
        raise HTTPException(409, f"You're up to date ({__version__}).")
    if updates.refusal(info):
        raise HTTPException(502, updates.refusal(info))
    pids = [os.getpid()]
    if os.environ.get("RB_RESTART_FILE"):  # run by `research-brain serve`, which must stop too
        pids.append(os.getppid())
    if updates.progress():
        raise HTTPException(409, "An update is already being downloaded.")
    updates.begin()
    try:
        local = updates.prepare(info)
        staged = updates.stage(local)
        if updates.cancelled():  # (cancelled as the last step finished: nothing has been replaced yet)
            raise updates.Cancelled("The update was cancelled.")
        state = updates.start_install(local, staged=staged, port=int(os.environ.get("RB_PORT", "8765") or 8765), pids=pids)
    except updates.Cancelled as e:
        raise HTTPException(409, {"cancelled": True, "message": str(e)}) from e
    except updates.UpdateError as e:
        raise HTTPException(502, str(e)) from e
    finally:
        updates.finish()
    if ctx.stop:
        ctx.stop()
    return {"ok": True, "from": state["from"], "to": state["to"]}


def install(app, *, stop) -> None:
    ctx.stop = stop
    app.include_router(router)
    import threading
    threading.Thread(target=_cleanup, daemon=True, name="slot-cleanup").start()


def _cleanup() -> None:
    try:
        from . import slots
        slots.cleanup_old()
    except Exception:  # noqa: BLE001
        pass
