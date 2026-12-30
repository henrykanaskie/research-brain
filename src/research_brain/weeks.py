"""Weekly memory: what you did each week, kept in the library (state/weeks/), for status slides.

An option, off until you turn on "Keep a weekly memory" in the Memory view. Nothing here calls an AI.

    state/weeks/settings.json   {on, hosted_ok}
    state/weeks/activity.jsonl  while the option is on, one line per event, {at, kind, id, ...}, with no note text:
                                opened (once per note per day), status (a paper set to reading or read, a question
                                answered), asked (the chat, the format made, the first ASKED_CHARS characters of your
                                question), saved (a file's name and type). Rotated at LOG_MAX_BYTES like the send log.
    state/weeks/2026-W50.json   {week, from, to, entries, removed, edited, lines}: your own entries (word for word),
                                the ids of gathered lines you removed, your rewrites of gathered lines, and, two days
                                after the week ends, the gathered lines themselves (so a note deleted later does not
                                empty an old week).

A week is Monday 00:00 to Sunday 24:00 in this computer's time, named as ISO weeks are (2026-W50). Its lines are
gathered by code each time it is opened: from the notes' own dates (so a week before the switch still shows notes,
papers and highlights) and from activity.jsonl for the rest. Every gathered line has a fixed id (kind:id).

for_ai() is the only way a week reaches a prompt, and only app/weeks_api.py route() calls it, for a request that
carries the week. It leaves out, with no title, id or count: every line about an item privacy.allow_ai refuses, a
chat about such an item or whose question matched a private note, an entry with your lock, and any line or entry
privacy.find_leaks matches or that names a private item's title. The block then passes check_send with the rest of
the prompt (app/privacy.py is only called here, never changed).
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import re
import secrets
import threading
from pathlib import Path

from . import applog, fsio, versions

WEEK_RE = re.compile(r"^(\d{4})-W(\d{2})$")
# "add to this week: we moved the probe" (or "last week"), at the start of a chat question: stored, no AI call
ADD_RE = re.compile(r"^\s*add(?:\s+this)?\s+to\s+(this|last)\s+week(?:'s\s+(?:memory|log|notes))?\s*[:,]\s*(\S[\s\S]*)$", re.I)
ENTRY_MAX = 2000
ENTRIES_MAX = 200
ASKED_CHARS = 120
LOG_MAX_BYTES = 5 * 1024 * 1024
AI_CHARS = 6000          # of one week in a prompt; the oldest recorded lines go first, never your own entries
MAX_WEEKS = 8            # in one request
FREEZE_DAYS = 2
KINDS = ("opened", "status", "asked", "saved")
MAKES = {"slides": "slides", "chart": "a chart", "diagram": "a diagram", "page": "a page", "python": "code"}
GROUPS = ("Notes", "Papers", "Chats", "Made", "Research", "Questions", "Review")
PRIVATE_NOTE = "Some of this week's work is in the user's private notes, which stay on their computer and are not listed here."
NOTHING = "Nothing that can be shared was recorded this week."
AFTER = ("Use this log and the conversation as the content: cite [[id]] where a line has one, and invent no work that is "
         "not in the log or the conversation. Where the user's own words and the record differ, the user's words are right. "
         "If slides are asked for and no length is given, make a short deck: what was done, results, problems, next.")

_lock = threading.RLock()
_store = None
_index_fn = None
_opened_seen: dict[str, set] = {}   # day -> note ids already logged as opened that day


def configure(store, index_fn=None) -> None:
    global _store, _index_fn
    with _lock:
        _store = store
        _index_fn = index_fn
        _opened_seen.clear()


def _now() -> dt.datetime:  # set by the tests
    return dt.datetime.now()


def _dir() -> Path | None:
    if _store is None:
        return None
    d = Path(_store.root) / "state" / "weeks"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _read_json(p: Path) -> dict:
    try:
        return fsio.load_json(p)
    except OSError:
        return {}


def _write_json(p: Path, d: dict) -> None:
    fsio.write_atomic(p, json.dumps(d, ensure_ascii=False, indent=1), p.with_suffix(".tmp"))


# ---------------------------------------------------------------- the option
def settings() -> dict:
    d = _dir()
    s = _read_json(d / "settings.json") if d and (d / "settings.json").exists() else {}
    return {"on": s.get("on") is True, "hosted_ok": s.get("hosted_ok") is True}


def save_settings(on=None, hosted_ok=None) -> dict:
    d = _dir()
    if d is None:
        return settings()
    with _lock:
        s = settings()
        if on is not None:
            s["on"] = bool(on)
        if hosted_ok is not None:
            s["hosted_ok"] = bool(hosted_ok)
        _write_json(d / "settings.json", s)
        return s


def is_on() -> bool:
    try:
        return settings()["on"]
    except Exception:
        return False


# ---------------------------------------------------------------- weeks
def week_key(day=None) -> str:
    day = day or _now()
    y, w, _ = (day.date() if isinstance(day, dt.datetime) else day).isocalendar()
    return f"{y}-W{w:02d}"


def valid_key(key) -> str:
    m = WEEK_RE.match(str(key or ""))
    if not m:
        raise ValueError("A week is named like 2026-W50")
    try:
        dt.date.fromisocalendar(int(m.group(1)), int(m.group(2)), 1)
    except ValueError:
        raise ValueError("There is no such week")
    return m.group(0)


def bounds(key: str) -> tuple[dt.datetime, dt.datetime]:
    """Monday 00:00 of the week and Monday 00:00 of the next, this computer's time."""
    m = WEEK_RE.match(valid_key(key))
    mon = dt.date.fromisocalendar(int(m.group(1)), int(m.group(2)), 1)
    start = dt.datetime.combine(mon, dt.time())
    return start, start + dt.timedelta(days=7)


def shift(key: str, by: int) -> str:
    return week_key(bounds(key)[0] + dt.timedelta(days=7 * by))


_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


def label(key: str) -> str:
    """"Week of 7 Dec"."""
    a, _ = bounds(key)
    return f"Week of {a.day} {_MONTHS[a.month - 1]}"


def span(key: str) -> str:
    """"7 to 13 Dec 2026"."""
    a, b = bounds(key)
    b = b - dt.timedelta(days=1)
    if a.month == b.month:
        return f"{a.day} to {b.day} {_MONTHS[b.month - 1]} {b.year}"
    if a.year == b.year:
        return f"{a.day} {_MONTHS[a.month - 1]} to {b.day} {_MONTHS[b.month - 1]} {b.year}"
    return f"{a.day} {_MONTHS[a.month - 1]} {a.year} to {b.day} {_MONTHS[b.month - 1]} {b.year}"


def _local(s) -> dt.datetime | None:
    """A stored time (ISO, with or without an offset) as this computer's time, without the offset."""
    if not s:
        return None
    try:
        t = dt.datetime.fromisoformat(str(s).replace("Z", "+00:00"))
    except ValueError:
        return None
    if t.tzinfo is not None:
        t = t.astimezone().replace(tzinfo=None)
    return t


_RANGE_RE = re.compile(r"\b(?:last|past|previous)\s+(\d{1,2}|two|three|four|five|six|seven|eight)\s+weeks\b", re.I)
_NUM = {"two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8}
_THIS_RE = re.compile(r"\b(this week(?:'s)?|weekly (?:meeting|update|status|report)|status (?:update|slides|deck|report|meeting)|"
                      r"progress (?:update|report))\b", re.I)
_LAST_RE = re.compile(r"\b(last|previous) week(?:'s)?\b", re.I)


def named(question: str) -> list[str]:
    """The weeks a question means by its words ("this week", "last 3 weeks", "weekly meeting", "status update")."""
    q = " ".join(str(question or "").split())[:600]
    now = week_key()
    m = _RANGE_RE.search(q)
    if m:
        n = _NUM.get(m.group(1).lower()) or int(m.group(1))
        n = max(1, min(MAX_WEEKS, n))
        return [shift(now, -i) for i in range(n - 1, -1, -1)]
    out = []
    if _LAST_RE.search(q):
        out.append(shift(now, -1))
    if _THIS_RE.search(q):
        out.append(now)
    return out


# ---------------------------------------------------------------- the activity log
def _log_path() -> Path | None:
    d = _dir()
    return None if d is None else d / "activity.jsonl"


def _ask_private(text: str) -> bool:
    try:
        from . import privacy
        return bool(privacy.find_leaks(text or "", 1)) or _names_private(text or "", _private_titles())
    except Exception:
        return True  # could not tell: the line stays on this computer


def log(kind: str, id: str = "", **more) -> bool:
    """Append one event while the option is on (nothing at all while it is off). Never raises."""
    try:
        if kind not in KINDS or _store is None or not is_on():
            return False
        now = _now()
        entry = {"at": now.isoformat(timespec="seconds"), "kind": kind, "id": str(id or "")[:200]}
        if kind == "opened":
            day = now.date().isoformat()
            with _lock:
                seen = _opened_seen.get(day)
                if seen is None:
                    _opened_seen.clear()
                    d0 = dt.datetime.combine(now.date(), dt.time())
                    seen = _opened_seen[day] = {e["id"] for e in events(d0, d0 + dt.timedelta(days=1)) if e.get("kind") == "opened"}
                if entry["id"] in seen:
                    return False
                seen.add(entry["id"])
        elif kind == "status":
            entry["to"] = str(more.get("to") or "")[:20]
        elif kind == "asked":
            q = " ".join(str(more.get("text") or "").split())
            if not q:
                return False
            entry["text"] = q[:ASKED_CHARS]
            if more.get("make") in MAKES:
                entry["make"] = more["make"]
            if _ask_private(q):  # the whole question is checked, not only the part kept: such a line is never sent
                entry["p"] = 1
        elif kind == "saved":
            entry["name"] = " ".join(str(more.get("name") or "").split())[:160]
            entry["type"] = str(more.get("type") or "")[:80]
            entry["id"] = hashlib.sha1((entry["at"] + entry["name"]).encode("utf-8")).hexdigest()[:10]
        p = _log_path()
        line = json.dumps(entry, ensure_ascii=False) + "\n"
        with _lock:
            try:
                if p.stat().st_size + len(line) > LOG_MAX_BYTES:
                    fsio.replace(p, p.with_name("activity.1.jsonl"))
            except FileNotFoundError:
                pass
            fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
            with os.fdopen(fd, "a", encoding="utf-8", newline="\n") as f:
                f.write(line)
        return True
    except Exception as e:  # a log line is never worth a failed request
        print(f"[research_brain] weekly memory log: {applog.why(e)}")
        return False


def events(start: dt.datetime, end: dt.datetime) -> list[dict]:
    p = _log_path()
    out = []
    if p is None:
        return out
    for f in (p.with_name("activity.1.jsonl"), p):
        try:
            with open(f, encoding="utf-8") as fh:
                for raw in fh:
                    try:
                        e = json.loads(raw)
                    except ValueError:
                        continue
                    if not isinstance(e, dict) or e.get("kind") not in KINDS:
                        continue
                    t = _local(e.get("at"))
                    if t is not None and start <= t < end:
                        out.append(e)
        except OSError:
            continue
    return out


def forget_activity() -> None:
    """Delete everything the log recorded (your entries and the weeks' own files stay)."""
    p = _log_path()
    if p is None:
        return
    with _lock:
        _opened_seen.clear()
        for f in (p, p.with_name("activity.1.jsonl")):
            try:
                f.unlink()
            except OSError:
                pass


# ---------------------------------------------------------------- gathering a week (no AI)
def _title(n: dict) -> str:
    t = " ".join(str(n.get("title") or "Untitled").split())
    return t if len(t) <= 140 else t[:137].rsplit(" ", 1)[0].rstrip(" ,;:") + "…"  # cut at a word, and said to be cut


def _line(kind: str, id: str, group: str, text: str, at: str = "", ref: str = "", **more) -> dict:
    return {"id": f"{kind}:{id}", "kind": kind, "group": group, "text": text, "at": at, **({"ref": ref} if ref else {}), **more}


def _by_id() -> dict:
    if _index_fn is not None:
        try:
            return _index_fn() or {}
        except Exception as e:
            print(f"[research_brain] weekly memory: the library could not be read: {applog.why(e)}")
    try:
        return {n["id"]: n for n in _store.all()}
    except Exception:
        return {}


def gather(key: str, by_id: dict | None = None) -> list[dict]:
    """The week's recorded lines, from the library's own dates and the activity log. Deterministic."""
    start, end = bounds(key)
    by_id = _by_id() if by_id is None else by_id

    def inside(s) -> bool:
        t = _local(s)
        return t is not None and start <= t < end
    lines: list[dict] = []
    hl: dict[str, list] = {}
    for n in sorted(by_id.values(), key=lambda n: (str(n.get("created") or ""), n["id"])):
        typ, nid = n.get("type") or "note", n["id"]
        made, changed = inside(n.get("created")), inside(n.get("updated"))
        if typ == "fragment":
            if made:
                hl.setdefault(str(n.get("parent") or ""), []).append(n)
        elif typ == "paper":
            if made:
                lines.append(_line("added", nid, "Papers", f"Added the paper “{_title(n)}”", n.get("created") or "", nid))
        elif typ == "question":
            if made:
                lines.append(_line("question", nid, "Questions", f"Opened the question “{_title(n)}”", n.get("created") or "", nid))
        elif made:
            lines.append(_line("note", nid, "Notes", f"Wrote the note “{_title(n)}”", n.get("created") or "", nid))
        elif changed:
            lines.append(_line("edited", nid, "Notes", f"Edited the note “{_title(n)}”", n.get("updated") or "", nid))
    for pid, frs in sorted(hl.items()):
        p = by_id.get(pid)
        if p is None:
            continue
        k = len(frs)
        lines.append(_line("highlights", pid, "Papers", f"Highlighted “{_title(p)}” ({k} highlight{'' if k == 1 else 's'})",
                           max(str(f.get("created") or "") for f in frs), pid, n=k))
    status: dict[tuple, dict] = {}
    opened: dict[str, set] = {}
    chats: dict[str, list] = {}
    for e in events(start, end):
        k, i = e["kind"], str(e.get("id") or "")
        if k == "status":
            status[(i, str(e.get("to") or ""))] = e  # the last time it was set to that
        elif k == "opened":
            opened.setdefault(i, set()).add(str(e.get("at"))[:10])
        elif k == "asked":
            chats.setdefault(i or "library", []).append(e)
        elif k == "saved":
            lines.append(_line("saved", i, "Made", f"Saved the file “{e.get('name') or 'file'}”", e.get("at") or ""))
    for (nid, to), e in sorted(status.items()):
        n = by_id.get(nid)
        if n is None:
            continue
        if to == "read":
            lines.append(_line("read", nid, "Papers", f"Read “{_title(n)}”", e["at"], nid))
        elif to == "reading" and (nid, "read") not in status:
            lines.append(_line("reading", nid, "Papers", f"Started reading “{_title(n)}”", e["at"], nid))
        elif to == "answered":
            lines.append(_line("answered", nid, "Questions", f"Answered the question “{_title(n)}”", e["at"], nid))
    for nid, days in sorted(opened.items()):
        n = by_id.get(nid)
        if n is None or (n.get("type") or "") != "paper":
            continue
        d = len(days)
        lines.append(_line("opened", nid, "Papers", f"Opened “{_title(n)}” on {d} day{'' if d == 1 else 's'}", max(days), nid, n=d))
    for ck, asked in sorted(chats.items()):
        seen, qs = set(), []
        for e in asked:  # a second look at the same question is one question
            if e.get("text") not in seen:
                seen.add(e.get("text"))
                qs.append(e)
        base = ck.split("~", 1)[0]
        if base.startswith("paper-") and base[6:] in by_id:  # the page's key for a chat about one paper is paper-<id>
            base = base[6:]
        about = by_id.get(base)
        where = f"Chat about “{_title(about)}”" if about else "General chat" if base == "general" else \
            "Chat about a region" if base.startswith(("topic", "region")) else "Library chat"
        more = f" (and {len(qs) - 1} more question{'' if len(qs) == 2 else 's'})" if len(qs) > 1 else ""
        lines.append(_line("chat", ck, "Chats", f"{where}: “{qs[0].get('text', '')}”{more}", qs[0].get("at") or "",
                           base if about else "", n=len(qs), **({"p": 1} if any(e.get("p") for e in qs) else {})))
        for e in qs:
            if e.get("make") in MAKES:
                mid = hashlib.sha1((str(e.get("at")) + ck + str(e.get("text"))).encode("utf-8")).hexdigest()[:10]
                lines.append(_line("made", mid, "Made", f"Made {MAKES[e['make']]}: “{e.get('text', '')}”", e.get("at") or "",
                                   base if about else "", chat=ck, **({"p": 1} if e.get("p") else {})))  # chat: the page opens it
    try:
        from . import novelty
        for r in novelty.load(_store).get("runs", []):
            if not inside(r.get("started_at")):
                continue
            what = "Deep research" if r.get("kind") == "topic" or r.get("depth") in ("thorough", "exhaustive") else "Novelty check"
            nid = str(r.get("note_id") or "")
            # the idea checked is your own writing: the line is shown here and never given to a hosted AI
            lines.append(_line("run", str(r["id"]), "Research", f"{what}: “{' '.join(str(r.get('title') or 'an idea').split())[:140]}”",
                               r.get("started_at") or "", nid if nid in by_id else "", own=1))
    except Exception as e:
        print(f"[research_brain] weekly memory: runs: {applog.why(e)}")
    try:
        items = (_store.load_json("review.json") or {}).get("items") or {}
        k = sum(1 for it in items.values() if isinstance(it, dict)
                for h in (it.get("history") or []) if isinstance(h, dict) and inside(h.get("at")))
        if k:
            lines.append(_line("reviews", "week", "Review", f"Reviewed {k} card{'' if k == 1 else 's'}", ""))
    except Exception as e:
        print(f"[research_brain] weekly memory: reviews: {applog.why(e)}")
    order = {g: i for i, g in enumerate(GROUPS)}
    lines.sort(key=lambda ln: (order.get(ln["group"], 99), str(ln.get("at") or ""), ln["id"]))
    return lines


# ---------------------------------------------------------------- a week's own file
def _path(key: str) -> Path:
    return _dir() / f"{valid_key(key)}.json"


def load(key: str) -> dict:
    """The week's file; a missing or broken file is an empty week."""
    key = valid_key(key)
    d = _read_json(_path(key)) if _dir() and _path(key).exists() else {}
    a, b = bounds(key)
    entries = [e for e in d["entries"] if isinstance(e, dict) and isinstance(e.get("id"), str)
               and isinstance(e.get("text"), str)] if isinstance(d.get("entries"), list) else []
    out = {"week": key, "from": a.date().isoformat(), "to": (b - dt.timedelta(days=1)).date().isoformat(),
           "entries": entries,
           "removed": [x for x in d["removed"] if isinstance(x, str)] if isinstance(d.get("removed"), list) else [],
           "edited": {k: v for k, v in d["edited"].items() if isinstance(k, str) and isinstance(v, str)}
           if isinstance(d.get("edited"), dict) else {}}
    if isinstance(d.get("lines"), list):
        out["lines"] = [x for x in d["lines"] if isinstance(x, dict) and isinstance(x.get("id"), str)
                        and isinstance(x.get("text"), str) and isinstance(x.get("group"), str) and isinstance(x.get("kind"), str)]
    return out


def save(data: dict) -> dict:
    with _lock:
        _write_json(_path(data["week"]), data)
    return data


def _check_text(text) -> str:
    t = str(text or "").replace("\r\n", "\n").strip()
    if not t:
        raise ValueError("Write what you did or what happened")
    if len(t) > ENTRY_MAX:
        raise ValueError(f"An entry is at most {ENTRY_MAX} characters (this one has {len(t)})")
    return t


def add_entry(key: str, text: str, locked: bool = False) -> dict:
    """One of your own entries, kept word for word."""
    t = _check_text(text)
    with _lock:
        d = load(key)
        if len(d["entries"]) >= ENTRIES_MAX:
            raise ValueError(f"A week holds at most {ENTRIES_MAX} of your entries")
        e = {"id": "e-" + secrets.token_hex(5), "text": t, "at": _now().isoformat(timespec="seconds"), "locked": bool(locked)}
        d["entries"].append(e)
        save(d)
        return e


def edit_entry(key: str, eid: str, text=None, locked=None, was=None) -> dict:
    with _lock:
        d = load(key)
        for e in d["entries"]:
            if e["id"] == eid:
                if text is not None:
                    new = _check_text(text)
                    versions.same(was, e["text"], new)
                    e["text"] = new
                    e["edited"] = _now().isoformat(timespec="seconds")
                if locked is not None:
                    e["locked"] = bool(locked)
                save(d)
                return e
    raise KeyError(eid)


def delete_entry(key: str, eid: str) -> None:
    with _lock:
        d = load(key)
        left = [e for e in d["entries"] if e["id"] != eid]
        if len(left) == len(d["entries"]):
            raise KeyError(eid)
        d["entries"] = left
        save(d)


def remove(key: str, line_id: str) -> None:
    """A gathered line you took out: it stays out when the week is gathered again."""
    with _lock:
        d = load(key)
        if line_id not in d["removed"]:
            d["removed"].append(str(line_id)[:300])
            save(d)


def restore(key: str, line_id: str | None = None) -> None:
    with _lock:
        d = load(key)
        d["removed"] = [] if line_id is None else [x for x in d["removed"] if x != line_id]
        save(d)


def edit(key: str, line_id: str, text: str | None, was: str | None = None) -> None:
    """Your rewrite of a gathered line (None or empty: the app's own words again)."""
    with _lock:
        d = load(key)
        if line_id in d["edited"]:
            versions.same(was, d["edited"][line_id], str(text or "").strip()[:400])
        if text is None or not str(text).strip():
            d["edited"].pop(line_id, None)
        else:
            d["edited"][str(line_id)[:300]] = _check_text(text)[:400]
        save(d)


def frozen(key: str) -> bool:
    return _now() >= bounds(key)[1] + dt.timedelta(days=FREEZE_DAYS)


def _private_ref(ref: str) -> bool:
    try:
        from . import privacy
        return privacy.is_private_id(ref)
    except Exception:
        return True


def _recorded(key: str, d: dict, by_id: dict | None) -> list[dict]:
    """The week's gathered lines: read from its file once frozen, gathered (and, two days after its end, written
    into the file with whether each was about a private item) otherwise."""
    if "lines" in d:
        return [dict(x) for x in d["lines"]]
    lines = gather(key, by_id)
    if frozen(key) and _dir() is not None and (lines or d["entries"] or d["removed"] or d["edited"]):
        lines = [{**ln, **({"priv": 1} if ln.get("ref") and _private_ref(ln["ref"]) else {})} for ln in lines]
        with _lock:
            cur = load(key)
            if "lines" not in cur:
                cur["lines"] = lines
                save(cur)
    return lines


def view(key: str, by_id: dict | None = None) -> dict:
    """What the Memory view shows for a week: your entries, the recorded lines (your removals and rewrites applied,
    a private one marked), and the removed ones."""
    key = valid_key(key)
    by_id = _by_id() if by_id is None else by_id
    d = load(key)
    lines = _recorded(key, d, by_id)
    removed = set(d["removed"])
    shown, gone = [], []
    for ln in lines:
        ln = dict(ln)
        ref = ln.get("ref")
        if ref and ref not in by_id:
            ln["missing"] = True
            private = bool(ln.get("priv"))
        else:
            private = bool(ref and _private_ref(ref))
        if private or ln.get("p") or ln.get("own"):
            ln["private"] = True
        for k in ("priv", "p", "own"):
            ln.pop(k, None)
        if ln["id"] in d["edited"]:
            ln["was"] = ln["text"]
            ln["text"] = d["edited"][ln["id"]]
            ln["edited"] = True
        (gone if ln["id"] in removed else shown).append(ln)
    return {"week": key, "label": label(key), "span": span(key), "from": d["from"], "to": d["to"],
            "prev": shift(key, -1), "next": shift(key, 1), "current": key == week_key(), "future": bounds(key)[0] > _now(),
            "frozen": "lines" in d or frozen(key), "entries": d["entries"], "lines": shown, "removed": gone, "groups": list(GROUPS)}


# ---------------------------------------------------------------- Markdown (Copy as Markdown: nothing is written to disk)
def markdown(key: str, by_id: dict | None = None) -> str:
    v = view(key, by_id)
    out = [f"# {v['label']} ({v['span']})", ""]
    if v["entries"]:
        out += ["## In your own words", ""] + [f"- {' '.join(e['text'].split())}" for e in v["entries"]] + [""]
    for g in GROUPS:
        rows = [ln for ln in v["lines"] if ln["group"] == g]
        if rows:
            out += [f"## {g}", ""] + [f"- {ln['text']}" for ln in rows] + [""]
    if len(out) == 2:
        out.append("Nothing recorded this week.")
    return "\n".join(out).rstrip() + "\n"


# ---------------------------------------------------------------- what an AI may be given
_NORM_RE = re.compile(r"[^\w]+", re.U)


def _norm(s: str) -> str:
    return " " + _NORM_RE.sub(" ", str(s or "").lower()).strip() + " "


def _private_titles(by_id: dict | None = None) -> list[str]:
    """The titles of private items, as they would appear in running text (short or one-word titles are left to the
    other checks: "Notes" would match everything)."""
    try:
        from . import privacy
        by_id = _by_id() if by_id is None else by_id
        out = set()
        for nid in privacy.private_ids():
            t = _norm((by_id.get(nid) or {}).get("title") or "")
            if len(t.strip()) >= 8 and " " in t.strip():
                out.add(t)
        out |= {t for t in map(_norm, privacy.gone_titles()) if len(t.strip()) >= 8 and " " in t.strip()}
        return sorted(out)
    except Exception:
        return []


def _names_private(text: str, titles: list[str]) -> bool:
    if not titles:
        return False
    t = _norm(text)
    return any(x in t for x in titles)


def hosted(agent) -> bool:
    """Anything but a model that runs on this computer."""
    from . import privacy
    return not privacy.on_this_computer(agent)


def for_ai(keys, agent, by_id: dict | None = None) -> tuple[str, dict]:
    """(the WORK LOG block for these weeks, {"used": [{week, label, lines}], "private": how many lines stayed out}).
    The count is for this computer's page only: the block says at most one fixed sentence about private work."""
    from . import privacy
    by_id = _by_id() if by_id is None else by_id
    all_private = privacy.local_exception(agent)  # a model on this computer you allowed your private notes
    titles = [] if all_private else _private_titles(by_id)

    def leaks(text: str) -> bool:
        if all_private:
            return False
        return bool(privacy.find_leaks(text, 1)) or _names_private(text, titles)

    def private_ref(ln: dict) -> bool:
        ref = ln.get("ref") or ""
        if not ref:
            return False
        if ref not in by_id:  # deleted since the week was frozen: what was true then
            return bool(ln.get("priv")) or privacy.is_private_id(ref)
        return privacy.is_private_id(ref) or not privacy.allow_ai(by_id[ref], agent)

    blocks, used, kept_out = [], [], 0
    for key in list(dict.fromkeys(valid_key(k) for k in keys))[:MAX_WEEKS]:
        d = load(key)
        own, out = [], 0
        for e in d["entries"]:
            if e.get("locked") or leaks(e["text"]):   # your lock holds for every AI, also one on this computer
                out += 1
                continue
            own.append("- " + e["text"].strip().replace("\n", "\n  "))
        rec = []
        removed = set(d["removed"])
        for ln in _recorded(key, d, by_id):
            if ln["id"] in removed:
                continue
            ref = ln.get("ref") or ""
            if not all_private and (ln.get("p") or ln.get("own") or private_ref(ln)):
                out += 1
                continue
            text = d["edited"].get(ln["id"]) or ln["text"]
            if ln["kind"] == "highlights" and ln["id"] not in d["edited"] and not all_private:
                text = re.sub(r"(?:(?<!\s)\s+)?\(\d+ highlights?\)$", "", text)  # "highlighted", with no count and no quote
            if leaks(text):
                out += 1
                continue
            rec.append((str(ln.get("at") or ""), ln["group"], f"- {text}" + (f" [[{ref}]]" if ref and ref in by_id else "")))
        head = f"WORK LOG, week of {span(key)} (kept by the app on the user's computer)."
        fixed = len(head) + sum(len(x) + 1 for x in own) + 200
        while rec and fixed + sum(len(r[2]) + 1 for r in rec) > AI_CHARS:  # the oldest recorded lines go first, never yours
            rec.remove(min(rec, key=lambda r: r[0]))
        if not own and not rec and not out:
            continue
        part = [head]
        if own:
            part += ["IN THE USER'S OWN WORDS (right where they differ from the record):"] + own
        if rec:
            part.append("RECORDED BY THE APP:")
            for g in GROUPS:
                rows = [r[2] for r in rec if r[1] == g]
                if rows:
                    part += [f"{g}:"] + rows
        if not own and not rec:
            part.append(NOTHING)
        if out:
            part.append(PRIVATE_NOTE)
        block = "\n".join(part)
        if not all_private and privacy.find_leaks(block, 1):  # words of two lines side by side: the week goes without them
            out += len(own) + len(rec)
            own, rec = [], []
            block = "\n".join([head, NOTHING, PRIVATE_NOTE])
        blocks.append(block)
        kept_out += out
        used.append({"week": key, "label": label(key), "lines": len(own) + len(rec)})
    if not blocks:
        return "", {"used": [], "private": 0}
    return "\n\n" + "\n\n".join(blocks) + "\n" + AFTER + "\n", {"used": used, "private": kept_out}
