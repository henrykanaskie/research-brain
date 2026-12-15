"""An interactive page shows life at once and is written sooner (the chat streams call stream_kw()).

Measured on one request for a page (December 2026, Claude Code, Opus as the user chose, the chat's usual effort
"high"): the app's own work before the AI starts took 0.16 s and the AI process answered in under a second, then
the model thought for 219 s before the first word, with only a timer on screen, and wrote the page in 55 s
(276 s in all). So a page is not written at "high": everything the AI makes is asked for at "medium" (app/budget.py
make_effort; the same request took 59 s there, and 31 s at "low", which the owner ruled out for anything made), the
page says what is happening from the
first moment ("Planning the page…"), and static/pages.js shows the page being built while it is written.

Only the effort and the words on screen change here. The model stays the one the user chose, and the command
line keeps every lockdown flag (app/claude_cli.py: no tools, no MCP, no settings, no session, the init guard).
A page is one stateless call: a live chat session (app/chat_session.py) is started at one effort and keeps it,
so the next ordinary question of the conversation starts its session again, with the page in its history.
"""
from __future__ import annotations

from . import budget

WAITING = {"page": "Planning the page…", "manim": "Designing the animation…"}


def stream_kw(kind: str | None, agent) -> dict:
    """Keyword arguments for the server's _claude_sse when the answer is a `kind` block (app/intent.py):
    upgrades artifact/figure/video turns to the flagship (Opus-equivalent) model via `heavy=True` and sets effort."""
    if agent is None:
        return {}
    out: dict = {}
    if kind in budget.HEAVY_KINDS:
        out["heavy"] = True
        if kind in WAITING:
            out["status"] = WAITING[kind]
    try:
        effort = budget.make_effort(kind)
    except Exception:  # noqa: BLE001  (a setting is never worth a failed answer)
        effort = None
    if effort and getattr(agent, "takes_effort", False):
        out["effort"] = effort
        if kind in WAITING:
            out["status"] = WAITING[kind]
    return out
