"""The weekly memory's API and its place in a chat turn (app/weeks.py holds the logic). Installed by app/server.py.

    GET    /api/weeks                         {on, hosted_ok, current, week?}: the option and, while on, this week
    GET    /api/weeks/preview?weeks=a,b       exactly what a request carrying these weeks would add to the prompt
    PUT    /api/weeks/settings                {on?, hosted_ok?}
    DELETE /api/weeks/activity                delete what the log recorded (your entries stay)
    POST   /api/weeks/chat-add                {question}: "add to this week: ..." stored as your entry, or {added: null}
    GET    /api/weeks/{key}                   a week: your entries, the recorded lines, the removed ones
    GET    /api/weeks/{key}/markdown          {markdown}: the week as Markdown, for the clipboard (no file is written)
    POST   /api/weeks/{key}/entries           {text, locked?} -> your entry, kept word for word
    PUT    /api/weeks/{key}/entries/{id}      {text?, locked?}
    DELETE /api/weeks/{key}/entries/{id}
    PUT    /api/weeks/{key}/lines             {id, text}: your rewrite of a recorded line ("" takes it back)
    POST   /api/weeks/{key}/lines/remove      {id}: take a recorded line out (it stays out when gathered again)
    POST   /api/weeks/{key}/restore           {id?}: put one removed line back, or all

Nothing here sends anything. A week reaches an AI only through route(), called by _routed for a chat request that
carries it (`weeks`, from the chip) or, once you said "Don't ask again", names it in words while slides are made.
"""
from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel

from . import applog, weeks

router = APIRouter()
_agent_fn = None

ADDED = "Added to {label} in your weekly memory, in your own words. No AI was used."


class SettingsIn(BaseModel):
    on: bool | None = None
    hosted_ok: bool | None = None


class EntryIn(BaseModel):
    text: str | None = None
    locked: bool | None = None
    was: str | None = None   # the text it started from (app/versions.py same)


class LineIn(BaseModel):
    id: str = ""
    text: str | None = None
    was: str | None = None


class AddIn(BaseModel):
    question: str = ""


def _agent():
    try:
        return _agent_fn() if _agent_fn else None
    except Exception:
        return None


def _on() -> None:
    if not weeks.is_on():
        raise HTTPException(409, "The weekly memory is off. Turn it on in Memory.")


def _key(key: str) -> str:
    try:
        return weeks.valid_key(key)
    except ValueError as e:
        raise HTTPException(404, str(e))


def _state() -> dict:
    s = weeks.settings()
    a = _agent()
    return {**s, "current": weeks.week_key(), "hosted": weeks.hosted(a), "agent": str(getattr(a, "name", "") or "")}


@router.get("/api/weeks")
def get_weeks():
    out = _state()
    if out["on"]:
        out["week"] = weeks.view(out["current"])
    return out


@router.get("/api/weeks/preview")
def preview(w: str = Query("", alias="weeks")):
    """What would be sent for these weeks (comma separated), and whether this agent needs your OK first."""
    _on()
    keys = []
    for k in w.split(","):
        try:
            keys.append(weeks.valid_key(k.strip()))
        except ValueError:
            continue
    a = _agent()
    text, info = weeks.for_ai(keys[:weeks.MAX_WEEKS], a)
    s = weeks.settings()
    return {"text": text.strip(), **info, "hosted": weeks.hosted(a), "hosted_ok": s["hosted_ok"],
            "needs_ok": weeks.hosted(a) and not s["hosted_ok"], "agent": str(getattr(a, "name", "") or "")}


@router.put("/api/weeks/settings")
def put_settings(body: SettingsIn):
    weeks.save_settings(body.on, body.hosted_ok)
    return get_weeks()


@router.delete("/api/weeks/activity")
def delete_activity():
    weeks.forget_activity()
    return get_weeks()


@router.post("/api/weeks/chat-add")
def post_chat_add(body: AddIn):
    return {"added": chat_add(body.question)}


@router.get("/api/weeks/{key}")
def get_week(key: str):
    _on()
    return weeks.view(_key(key))


@router.get("/api/weeks/{key}/markdown")
def get_markdown(key: str):
    _on()
    return {"markdown": weeks.markdown(_key(key))}


@router.post("/api/weeks/{key}/entries")
def post_entry(key: str, body: EntryIn):
    _on()
    try:
        e = weeks.add_entry(_key(key), body.text or "", bool(body.locked))
    except ValueError as err:
        raise HTTPException(400, str(err))
    return {"entry": e, "week": weeks.view(key)}


@router.put("/api/weeks/{key}/entries/{eid}")
def put_entry(key: str, eid: str, body: EntryIn):
    _on()
    try:
        e = weeks.edit_entry(_key(key), eid, body.text, body.locked, body.was)
    except ValueError as err:
        raise HTTPException(400, str(err))
    except KeyError:
        raise HTTPException(404, "That entry is not in this week")
    return {"entry": e, "week": weeks.view(key)}


@router.delete("/api/weeks/{key}/entries/{eid}")
def delete_entry(key: str, eid: str):
    _on()
    try:
        weeks.delete_entry(_key(key), eid)
    except KeyError:
        raise HTTPException(404, "That entry is not in this week")
    return weeks.view(key)


@router.put("/api/weeks/{key}/lines")
def put_line(key: str, body: LineIn):
    _on()
    if not body.id:
        raise HTTPException(400, "Which line?")
    try:
        weeks.edit(_key(key), body.id, body.text, body.was)
    except ValueError as err:
        raise HTTPException(400, str(err))
    return weeks.view(key)


@router.post("/api/weeks/{key}/lines/remove")
def remove_line(key: str, body: LineIn):
    _on()
    if not body.id:
        raise HTTPException(400, "Which line?")
    weeks.remove(_key(key), body.id)
    return weeks.view(key)


@router.post("/api/weeks/{key}/restore")
def restore_lines(key: str, body: LineIn):
    _on()
    weeks.restore(_key(key), body.id or None)
    return weeks.view(key)


def install(app, *, store, index_fn=None, agent_fn=None) -> None:
    global _agent_fn
    _agent_fn = agent_fn
    weeks.configure(store, index_fn)
    app.include_router(router)


# ---------------------------------------------------------------- in a chat turn (app/server.py)
def chat_add(question: str) -> dict | None:
    """"add to this week: we moved the probe": stored as your own entry and answered by the app, with no AI call.
    None when the question is not that, or the option is off (then it is an ordinary question)."""
    m = weeks.ADD_RE.match(str(question or ""))
    if not m or not weeks.is_on():
        return None
    key = weeks.week_key()
    if m.group(1).lower() == "last":
        key = weeks.shift(key, -1)
    try:
        e = weeks.add_entry(key, m.group(2))
    except ValueError as err:
        return {"answer": f"That was not added to your weekly memory: {err}.", "sources": [], "passages": [], "no_ai": True}
    lab = "this week" if m.group(1).lower() == "this" else "last week"
    return {"answer": ADDED.format(label=lab), "sources": [], "passages": [], "no_ai": True,
            "week": {"added": {"week": key, "id": e["id"], "label": weeks.label(key)}}}


def status_changed(old: dict, note: dict) -> None:
    """A paper set to reading or read, or a question answered (app/server.py api_update_note)."""
    try:
        if note.get("status") != old.get("status") and note.get("status") in ("reading", "read"):
            weeks.log("status", note["id"], to=note["status"])
        if note.get("question_status") != old.get("question_status") and note.get("question_status") == "answered":
            weeks.log("status", note["id"], to="answered")
    except Exception as e:
        print(f"[research_brain] weekly memory: {applog.why(e)}")


def asked(extra: dict, answer: str = "") -> None:
    """One log line for a chat question that was answered (app/server.py _chat_out): the chat, the format made and
    the question's first characters. Nothing while the option is off; a round the page will ask again is skipped."""
    try:
        q = extra.get("_question")
        if not q or extra.get("more") or extra.get("read") or extra.get("show") or not weeks.is_on():
            return
        if weeks.ADD_RE.match(q):
            return
        kind = extra.get("intent")
        weeks.log("asked", str(extra.get("_thread") or extra.get("paper") or "library"), text=q,
                  make=kind if kind in weeks.MAKES and "```" in (answer or "") else "")
    except Exception as e:  # never worth a failed answer
        print(f"[research_brain] weekly memory: {applog.why(e)}")


def route(question: str, make: str, given, extra: dict, agent) -> str:
    """The WORK LOG block for this chat turn ("" for none). `given`: (the weeks the request carries, whether the
    page showed what would be sent and you chose Send). With the option off nothing is ever added. A hosted AI gets
    a week the request carries only after that dialog, or once you chose "Don't ask again"; weeks named only in
    words ("this week", "status update") are added when slides are being made and that choice is set (or the
    model runs on this computer). extra["week"] tells the page what was used; it is not part of any prompt."""
    keys, ok = (list(given[0] or []), bool(given[1])) if isinstance(given, (tuple, list)) and len(given) == 2 else ([], False)
    if not weeks.is_on():
        return ""
    valid = []
    for k in keys[:weeks.MAX_WEEKS]:
        try:
            valid.append(weeks.valid_key(k))
        except ValueError:
            continue
    explicit = bool(valid)
    if not explicit:
        from . import intent
        slides = intent.make_kind(make) == "slides" or intent.slides_asked(question) or intent.asked(question) == "slides"
        if not slides:
            return ""
        valid = weeks.named(question)
        if not valid:
            return ""
    s = weeks.settings()
    if weeks.hosted(agent) and not s["hosted_ok"] and not (explicit and ok):
        if explicit:
            extra["week"] = {"needs_ok": True}
        return ""
    block, info = weeks.for_ai(valid, agent)
    if not block:
        return ""
    extra["week"] = info
    return block
