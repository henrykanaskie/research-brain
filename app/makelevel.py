"""The material a make gets at its level (app/intent.py make_level): quick, reading or research.

quick     nothing here: the chat's usual material, one call, as before.
reading   the same one call with more of the library: make_passages instead of chat_passages (app/budget.py
          make_material), and the two papers or notes of yours that the passages come from most, whole (up to the
          paper chat's cap, paper_full_chars, for all of them together). A region chat ranks only its own papers.
research  first the Research loop gathers notes (the same seed search, library tools, steps and time cap as
          Research mode, with any agent), told to gather and not to build; its steps are shown in the chat as
          Research's trail, and its notes go into the make call as RESEARCH NOTES. Then the call as in reading.

Privacy: nothing here reads the library itself. Whole texts are taken only from the passages the chat already
retrieved from the notes the AI may see (server _ai_visible: private notes are never among them), and the
gathering is the Research run, whose tools filter private notes (app/agent.py). Everything is sent through the
same choke point as any chat answer (agents.stream_parts: guard_prompt and check_send, unchanged), and the private
notes notice (app/private_notice.py) is added as before.

Only the material changes: every call keeps the model and effort it had (a page at Standard depth is still
written at "low", app/makefast.py), and deep research is never started from here.
"""
from __future__ import annotations

import json

WHOLE_MAX = 2  # papers or notes sent whole at the reading level

# after the gathering run's question: what this run is for (the make comes after it, in its own call)
GATHER_INSTRUCTION = (
    "\n\n(Note from the app: this is a gathering step before the app builds {what} for the user. Do NOT write "
    "{what} and no ```{block} block. Search and read the library as needed, then write compact NOTES for whoever "
    "builds it: the facts, numbers with units, equations, parameter values, methods and figures it should use, "
    "each with its citation exactly as its heading shows ([[note-id]] p. N). Bullet points, no introduction.)")

NOTES_HEAD = ("RESEARCH NOTES (gathered from the student's library just now by a research run, for what you are "
              "about to make; cite as they do, and use the library passages above for anything they lack):\n\n")


def gather_note(kind: str) -> str:
    from . import intent
    k = intent.make_kind(kind) or "page"
    return GATHER_INSTRUCTION.format(what=intent.WHAT.get(k, "it"), block=intent.BLOCK.get(k, k))


def notes_block(notes: str, cap: int = 12000) -> str:
    notes = (notes or "").strip()
    if not notes:
        return ""
    if len(notes) > cap:
        notes = notes[:cap].rsplit(" ", 1)[0] + " […]"
    return NOTES_HEAD + notes


def top_sources(passages: list[dict], visible: dict, limit: int = WHOLE_MAX) -> list[str]:
    """The ids (a paper, or a note of yours) that the most passages come from, best first: a passage of a
    fragment counts for its paper. Only ids in `visible` (the notes the AI may see)."""
    count: dict[str, int] = {}
    first: dict[str, int] = {}
    for i, p in enumerate(passages or []):
        nid = str(p.get("pdf") or p.get("id") or "")
        n = visible.get(nid)
        if n is None or n.get("type") not in ("paper", "note"):
            continue
        count[nid] = count.get(nid, 0) + 1
        first.setdefault(nid, i)
    return sorted(count, key=lambda k: (-count[k], first[k]))[:limit]


def whole_block(context: str, passages: list[dict], visible: dict, paper_text, note_text, cap: int) -> tuple[str, list[str]]:
    """(the FULL TEXT blocks to add before the question, the ids sent whole). paper_text(id) and note_text(note)
    give the text; anything already whole in the context is skipped, and the texts together stay under `cap`."""
    room, parts, ids = cap, [], []
    for nid in top_sources(passages, visible):
        if f"FULL TEXT of [[{nid}]]" in context:
            continue
        n = visible[nid]
        try:
            text = paper_text(nid) if n.get("type") == "paper" else note_text(n)
        except Exception:  # noqa: BLE001  (an unreadable text just stays as passages)
            text = ""
        text = (text or "").strip()
        if not text or len(text) > room:
            continue
        room -= len(text)
        ids.append(nid)
        what = "page markers [[page N]] give the page to cite" if n.get("type") == "paper" else "the student's own note"
        parts.append(f"FULL TEXT of [[{nid}]] {n.get('title') or ''} (one of the sources this draws on most; {what}):\n\n{text}")
    return "\n\n---\n".join(parts), ids


def _event(frame: str) -> tuple[str, object]:
    ev, data = "", []
    for line in frame.split("\n"):
        if line.startswith("event:"):
            ev = line[6:].strip()
        elif line.startswith("data:"):
            data.append(line[5:].lstrip(" ") if line.startswith("data: ") else line[5:])
    if not ev:
        return "", None
    try:
        return ev, json.loads("\n".join(data))
    except ValueError:
        return ev, None


def gather(frames, out: dict):
    """Pass the Research run's SSE frames through as the make's gathering stage: its steps are shown (event
    `step`), its written answer is kept as notes (out["notes"], out["passages"]) and not shown, and an error ends
    the gathering only (out["error"]): the make goes on with what the chat already had."""
    parts: list[str] = []
    for frame in frames:
        if not frame.startswith("event:"):
            yield frame  # keep-alives
            continue
        ev, d = _event(frame.rstrip("\n"))
        if ev == "step":
            yield frame
        elif ev == "delta" and isinstance(d, dict):
            parts.append(str(d.get("text") or ""))
        elif ev == "reset":
            parts.clear()
        elif ev == "done" and isinstance(d, dict):
            out["notes"] = str(d.get("answer") or "".join(parts))
            out["passages"] = d.get("passages") or []
            out["timing"] = d.get("timing") or {}
        elif ev == "error" and isinstance(d, dict):
            out["error"] = str(d.get("detail") or "")
    if "notes" not in out and parts and "error" not in out:
        out["notes"] = "".join(parts)
