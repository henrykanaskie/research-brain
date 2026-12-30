"""HTTP endpoints for data safety. server.py calls install(app, store=..., memory=..., with_extras=..., finding_json=...).

Offline (app/netgate.py)
    GET  /api/offline                     {offline, env, covers: [...], not_covered}
    PUT  /api/offline {on}                turn every outbound request of the app off or on (the AI you chose is
                                          separate: what you ask still goes to it)

Earlier versions of a note (app/versions.py)
    GET  /api/notes/{id}/versions                  {versions: [{id, at, why, title, chars, words, preview}], keep}
    GET  /api/notes/{id}/versions/{vid}            {id, at, why, title, body, tags, other}
    POST /api/notes/{id}/versions {fields}         keep text that was never saved (the editor's) as a version
    POST /api/notes/{id}/versions/{vid}/restore    the note with that version's title, text and tags; what was
                                                   there is kept as a version first

Stale saves: guard_save(old, body) is called by PUT /api/notes/{id}. With "base_revs" (the "revs" the editor got
with the note) it answers 409 {code: "stale_note", fields, theirs: {field: text on disk}, revs, updated} when a
field being saved was changed on disk since, and saves nothing. With "force": true the save goes through, and
what was on disk is kept as a version first. "tags_was" (the tags the editor had) with "tags": what it added and took
away is done to the tags that are there now.

Text a window keeps in the browser until it is saved (static/drafts.js)
    GET  /api/kept/{id}                   {saved}: whether the text that a closing window sent with this "kept_as" was
                                          saved: nobody was there to hear it

Findings waiting for approval (app/memory.py)
    GET    /api/memory/pending                 {pending: [{id, date, text, sources: [{id, page, title, exists}]}]}
    POST   /api/memory/pending/{id}/accept     {text?}: keep it (it moves into findings.md)
    DELETE /api/memory/pending/{id}            discard it
"""
from __future__ import annotations

import re
from types import SimpleNamespace

from fastapi import APIRouter, HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from . import applog, fsio, netgate, versions
from .memory import MemoryError as _MemoryError

router = APIRouter()
ctx = SimpleNamespace(store=None, memory=None, with_extras=None, finding_json=None)


def install(app, *, store, memory, with_extras, finding_json):
    ctx.store, ctx.memory, ctx.with_extras, ctx.finding_json = store, memory, with_extras, finding_json
    app.include_router(router)


# ---------------------------------------------------------------- offline
class OnIn(BaseModel):
    on: bool


@router.get("/api/offline")
def api_offline():
    return netgate.status()


@router.put("/api/offline")
def api_set_offline(body: OnIn):
    return netgate.set_offline(body.on)


# ---------------------------------------------------------------- text kept in the browser
def own_library(body: dict, typed: bool = True) -> None:
    """Takes "library" out of `body`: the one the window opened, which can be another one than is open here by now.
    typed: there is text of yours in it, which the window keeps."""
    lib = body.pop("library", None)
    if lib and lib != str(ctx.store.root):
        raise HTTPException(409, f"research brain has another library open now ({ctx.store.root}), so this was not saved there. "
                                 + (f"Your text is kept in this browser until the library it belongs to ({lib}) is opened again" if typed
                                    else f"Open the library it belongs to ({lib}) again"))


def saved_copy(kept_as) -> None:
    if not isinstance(kept_as, str) or not re.fullmatch(r"[a-z0-9]{1,40}", kept_as):
        return
    try:
        with ctx.store.lock:
            had = list(ctx.store.load_json("kept-saved.json").items())
            ctx.store.save_json("kept-saved.json", dict([*had[-199:], (kept_as, 1)]))
    except OSError as e:  # the text is offered again, then
        print(f"[research_brain] couldn't keep that a closing window's text was saved: {applog.why(e)}")


@router.get("/api/kept/{kept_as}")
def api_kept(kept_as: str):
    return {"saved": kept_as in ctx.store.load_json("kept-saved.json")}


# ---------------------------------------------------------------- stale saves
def guard_save(old: dict, body: dict):
    """None when the save may go on; else the 409 answer. Takes "base_revs", "force" and "leaving" out of `body`.
    leaving: sent by a window as it closes (static/app.js beforeunload), the fields of its save that was still on its
    way. Nobody is there to be asked, so its text is kept as a version, and the app says so (/api/status notices)."""
    was = body.pop("tags_was", None)
    if isinstance(was, list) and isinstance(body.get("tags"), list):
        body["tags"] = versions.join_tags(old["tags"], was, body["tags"])
    base, force, leaving = body.pop("base_revs", None), bool(body.pop("force", False)), body.pop("leaving", None)
    fields = versions.stale(old, body, base)
    if isinstance(leaving, dict):
        fields = [k for k in fields if k not in leaving or versions.rev(leaving[k]) != versions.rev(old.get(k))]
        if fields:
            versions.keep_text(ctx.store, old["id"], body)
            ctx.store.notices.append(fsio.Notice(f"“{old['title']}” was changed somewhere else, and a window had text of yours in it "
                                                 "that was not saved. A copy of that text is under Versions, at the foot of the note.", old["id"]))
    if not fields:
        return None
    if force:  # "keep mine": what is on disk now is kept as a version, then overwritten
        versions.keep_current(ctx.store, old["id"], "replaced")
        return None
    return JSONResponse({"detail": "This note was changed somewhere else since you opened it. Nothing was saved over it.",
                         "code": "stale_note", "fields": fields, "theirs": {k: old.get(k) or "" for k in fields},
                         "revs": versions.revs(old), "updated": old.get("updated") or ""}, status_code=409)


# ---------------------------------------------------------------- versions
def _note(nid: str) -> dict:
    try:
        return ctx.store.get(nid)
    except KeyError:
        raise HTTPException(404, "No such note")


@router.get("/api/notes/{nid}/versions")
def api_versions(nid: str):
    _note(nid)
    return {"versions": versions.listing(ctx.store, nid), "keep": versions.KEEP}


@router.get("/api/notes/{nid}/versions/{vid}")
def api_version(nid: str, vid: str):
    _note(nid)
    try:
        return versions.get(ctx.store, nid, vid)
    except KeyError:
        raise HTTPException(404, "No such version")


class KeepIn(BaseModel):
    fields: dict
    library: str | None = None


@router.post("/api/notes/{nid}/versions", status_code=201)
def api_keep_version(nid: str, body: KeepIn):
    own_library({"library": body.library})
    _note(nid)
    if sum(len(v) for v in body.fields.values() if isinstance(v, str)) > 4_000_000:
        raise HTTPException(413, "That text is too long to keep as a version")
    return {"id": versions.keep_text(ctx.store, nid, body.fields)}


@router.post("/api/notes/{nid}/put-back")
def api_put_back(nid: str):
    _note(nid)
    return ctx.with_extras(ctx.store.put_back(nid))


@router.post("/api/notes/{nid}/versions/{vid}/restore")
def api_restore_version(nid: str, vid: str):
    _note(nid)
    try:
        return ctx.with_extras(versions.restore(ctx.store, nid, vid))
    except KeyError:
        raise HTTPException(404, "No such version")


# ---------------------------------------------------------------- findings waiting for approval
class AcceptIn(BaseModel):
    text: str | None = None


@router.get("/api/memory/pending")
def api_pending():
    return {"pending": [ctx.finding_json(e) for e in ctx.memory.pending()]}


@router.post("/api/memory/pending/{pid}/accept")
def api_pending_accept(pid: str, body: AcceptIn | None = None):
    try:
        return ctx.finding_json(ctx.memory.accept(pid, body.text if body else None))
    except KeyError:
        raise HTTPException(404, "No finding with that id is waiting")
    except _MemoryError as e:
        raise HTTPException(400, f"Couldn't keep it: {e}")


@router.delete("/api/memory/pending/{pid}")
def api_pending_discard(pid: str):
    try:
        ctx.memory.discard(pid)
    except KeyError:
        raise HTTPException(404, "No finding with that id is waiting")
    return {"ok": True}
