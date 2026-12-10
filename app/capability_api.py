"""What each AI model can do here, for Settings (app/capability.py holds the check and the record). Installed by
app/server.py.

    GET  /api/agents/capability?id=          one AI (the active one without id): {id, name, model, tier, page, source,
                                             can, lines, summary, checked, requests, seconds, running, error}
    POST /api/agents/capability/check        {id?, only_new?}: start the check in the background and answer at once
                                             with the same object ("started": whether this call started it)

The check sends a few short requests with made-up content through the AI's usual path. It is started here and
nowhere else: no question, no background job and no model output starts one.
"""
from __future__ import annotations

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from . import agents, capability

router = APIRouter()


def _backend(agent_id: str):
    if agent_id:
        b = agents.get(agent_id[:40])
        if b is None:
            raise HTTPException(404, "No such AI agent")
        return b
    try:
        return agents.active()
    except agents.AgentError as e:
        raise HTTPException(404, str(e))


@router.get("/api/agents/capability")
def api_capability(id: str = ""):
    return capability.view(_backend(id))


class CheckIn(BaseModel):
    id: str = ""
    only_new: bool = False   # only when this AI and model has no record yet (choosing it in Settings)


@router.post("/api/agents/capability/check")
def api_capability_check(body: CheckIn):
    b = _backend(body.id)
    # looked at again on the button: an AI without a sign-in is never started (it may open a sign-in page and wait)
    det = agents.detection(b, fresh=not body.only_new)
    if not det.available or det.signed_in is False:
        if body.only_new:
            return {**capability.view(b), "started": False}
        raise HTTPException(409, f"{b.name} is not ready yet, so there is nothing to check.")
    started = capability.start(b, only_new=body.only_new)
    return {**capability.view(b), "started": started}


def install(app) -> None:
    app.include_router(router)
