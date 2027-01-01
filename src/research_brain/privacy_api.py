"""HTTP endpoints for privacy (app/privacy.py). Installed by app/server.py.

    GET  /api/privacy                  {settings, kinds, counts: {private, total}, on_hold: why the settings can't be
                                       read just now (everything is private then and nothing is sent), or "",
                                       lost: [{id, title, at, part}]: private items whose files, or (part) some of the words
                                       in them, are gone (privacy.files_changed), lost_unknown: that list was lost
                                       or damaged itself, so there may be more}
    PUT  /api/privacy/settings         {private_by_default?: [types], private_ok_for_local_ai?: bool} -> settings
    POST /api/privacy/let-go           {ids: [...]}: items in `lost` that you deleted yourself, whose words are held back no more;
                                       "?": go on without the list that was lost (lost_unknown)
    GET  /api/privacy/log?limit=200    {entries: [...newest first], path}: what was sent to AI (ids, never content)
    POST /api/notes/{id}/privacy       {private: true|false|null} -> the note (null = back to its type's default)
"""
from __future__ import annotations

from types import SimpleNamespace

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from . import privacy

router = APIRouter()
ctx = SimpleNamespace(store=None, with_extras=None, publish=None)


class PrivacySettingsIn(BaseModel):
    private_by_default: list[str] | None = None
    private_ok_for_local_ai: bool | None = None
    web_search: bool | None = None  # let the agent search the web (the globe by a question)
    web_with_attachments: bool | None = None  # confirmed: attached items may go along with web search


class LetGoIn(BaseModel):
    ids: list[str]


class NotePrivacyIn(BaseModel):
    private: bool | None = None


def install(app, *, store, with_extras, publish=None) -> None:
    ctx.store, ctx.with_extras, ctx.publish = store, with_extras, publish
    app.include_router(router)

    on = getattr(app.state, "on_event", app.on_event)

    @on("startup")
    def _warm_privacy():  # build the private-items index in the background, so the first AI call doesn't wait
        import threading
        threading.Thread(target=privacy.private_ids, daemon=True, name="rb-privacy").start()


def _summary() -> dict:
    priv = privacy.private_ids()  # also idea cards, and what is deleted (app/privacy.py)
    try:
        ids = [n["id"] for n in ctx.store.all()]
    except Exception:
        ids = []
    return {"settings": privacy.settings(), "kinds": privacy.kinds(), "on_hold": privacy.on_hold(), "lost": privacy.lost_items(), "lost_unknown": privacy.lost_unknown(),
            "counts": {"private": sum(i in priv for i in ids), "total": len(ids)}}


@router.get("/api/privacy")
def api_privacy():
    return _summary()


@router.put("/api/privacy/settings")
def api_privacy_settings(body: PrivacySettingsIn):
    try:
        privacy.save_settings(body.private_by_default, body.private_ok_for_local_ai, body.web_search,
                              body.web_with_attachments)
    except ValueError as e:
        raise HTTPException(400, str(e))
    privacy.refresh()
    if ctx.publish:
        ctx.publish({"type": "notes-changed", "ids": [], "reason": "privacy"})
    return _summary()


@router.post("/api/privacy/let-go")
def api_privacy_let_go(body: LetGoIn):
    try:
        privacy.let_go(body.ids)
    except privacy.paths.Odd as e:
        raise HTTPException(409, str(e))
    return _summary()


@router.get("/api/privacy/log")
def api_privacy_log(limit: int = 200):
    entries = privacy.read_log(max(1, min(limit, 5000)))
    titles: dict[str, str] = {}
    try:
        by_id = {n["id"]: n for n in ctx.store.all()}
    except Exception:
        by_id = {}
    for e in entries:
        for i in list(e.get("items") or []) + list(e.get("library_list") or []):
            if i in by_id:
                titles[i] = by_id[i].get("title") or i
    return {"entries": entries, "titles": titles, "path": "state/ai_log.jsonl"}


@router.post("/api/notes/{nid}/privacy")
def api_note_privacy(nid: str, body: NotePrivacyIn):
    try:
        ctx.store.get(nid)
    except KeyError:
        raise HTTPException(404, f"No note with id '{nid}'")
    note = ctx.store.update(nid, {"private": body.private})
    privacy.refresh()
    if ctx.publish:
        ctx.publish({"type": "notes-changed", "ids": [nid], "reason": "privacy"})
    return ctx.with_extras(note)
