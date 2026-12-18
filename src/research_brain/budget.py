"""How much each AI feature may send, so research_brain doesn't eat people's plan limits.

Everything research_brain asks an agent goes through a subscription the user already pays for (or a local
model), and those plans have usage limits. Each feature's context is capped here, in one table, at one of
three levels the user picks in Library settings › AI usage:

    light       the smallest prompts: answers lean on retrieved passages, short chat memory
    balanced    the default: a typical journal paper is sent whole only when that is cheap enough
    thorough    the most context (the limits before this module existed)

Other savings live where the prompt is built: answers are cached where the inputs repeat (link
explanations, critiques of an unchanged summary), earlier chat turns are trimmed, and with
"lighter model for small jobs" on (the default) short, mechanical jobs (explaining a link, checking a
review answer, suggesting idea cards, summarising a question's evidence) run on the provider's small
model when research_brain knows one. Nothing here runs the AI by itself: every request starts from
something the user did.

Token counts are estimates: about 4 characters of English per token.
"""
from __future__ import annotations

import contextlib
import contextvars
import datetime as dt
import json
import re

LEVELS = ("light", "balanced", "thorough")
DEFAULT_LEVEL = "balanced"
CHARS_PER_TOKEN = 4

#                           light    balanced  thorough
TABLE: dict[str, tuple[int, int, int]] = {
    # paper chat, and a chat about one paper it names: the whole paper up to this size. A typical journal paper is
    # 40 to 80 thousand characters; answering from a dozen passages of it lost to the same model given the whole PDF
    # (scripts/eval_quality.py), so balanced sends a typical paper whole.
    "paper_full_chars":     (12_000, 80_000,  160_000),
    "paper_passages":       (8,      12,      18),       # ...else this many of its best passages
    "related_papers":       (2,      3,       4),        # "also use similar papers"
    "chat_passages":        (8,      12,      12),       # library chat
    "make_passages":        (16,     24,      32),       # ...when it makes something at the reading level (app/makelevel.py)
    "history_messages":     (12,     20,      40),       # earlier messages a chat resends
    "history_chars":        (20_000, 60_000,  160_000),  # all of them together (the latest exchange always in full)
    "critique_full_chars":  (24_000, 48_000,  180_000),  # critique: the whole paper up to this size...
    "critique_passages":    (10,     16,      24),       # ...else its opening, its end and these passages
    "research_steps":       (3,      5,       6),        # research mode: lookups before it must answer
    "research_seed":        (4,      6,       8),        # passages found before its first step (resent each step)
    "research_result_chars": (3_000, 4_500,   6_000),    # one lookup's result as shown to the model
    "research_transcript_chars": (12_000, 24_000, 36_000),
}

# The provider's small model, used for short mechanical jobs when "lighter model for small jobs" is on.
# Only for agents whose CLI takes a stable alias; others keep the model the user picked.
LIGHT_MODELS = {"claude": "haiku"}

SMALL_JOBS = ("explain", "review check", "card-extraction", "question summary", "region names")

_small = contextvars.ContextVar("rb_small_job", default=False)
_heavy = contextvars.ContextVar("rb_heavy_job", default=False)

HEAVY_KINDS = frozenset({"manim", "page", "explore", "svg", "diagram", "chart", "slides"})
FLAGSHIP_MODELS = {"claude": "opus"}


def _settings() -> dict:
    try:
        from . import paths
        return paths.load_settings()
    except Exception:
        return {}


def level() -> str:
    lv = str(_settings().get("ai_usage") or DEFAULT_LEVEL)
    return lv if lv in LEVELS else DEFAULT_LEVEL


_instead = contextvars.ContextVar("rb_budget_instead", default=None)


def get(name: str) -> int:
    swap = _instead.get()
    if swap and name in swap:
        name = swap[name]
    elif name == "chat_passages" and answer_depth() == "deep":  # Deep reads more of the library (DEPTHS below)
        name = "make_passages"
    return TABLE[name][LEVELS.index(level())]


@contextlib.contextmanager
def make_material(make_level: str):
    """Within this block, a make at the reading or research level (app/intent.py make_level) gets make_passages
    where the chat would get chat_passages. Nothing changes at the quick level."""
    tok = _instead.set({"chat_passages": "make_passages"} if make_level in ("reading", "research") else None)
    try:
        yield
    finally:
        _instead.reset(tok)


# Answer depth (Library settings, AI usage): how long the AI thinks before it answers, and how much of the library a
# chat answer reads. Claude Code's --effort; other agents take none and think as they always do.
#   fast      "low": answers at once, and thinks first only when the question needs it
#   standard  "medium", the default: thinks a little before answering
#   deep      "medium" too, but reads more of the library first: make_passages where the chat gets chat_passages
#             (the reading level of a make, app/makelevel.py), so twice the passages at Balanced
# Nothing is asked for at "high" or "xhigh" (the owner, December 2026: "the standard setting should be medium effort,
# fast should be low, and then deep should also be medium").
# Measured on three ordinary questions in one conversation (Claude Code, Opus, a library of three papers), seconds
# from Enter to the first word of the answer at high / medium / low: a fact from a paper 5.4 / 3.5 / 1.1, "why does
# the model get the frequency right but not the amplitude" 23.9 / 10.5 / 8.4, a table with equations 7.8 / 9.0 / 1.8
# (to the end: 9.6 / 7.4 / 4.8, 41.8 / 29.5 / 22.1, 24.3 / 23.4 / 14.3). Research's faster model stays the user's
# explicit choice.
DEPTHS = {"fast": "low", "standard": "medium", "deep": "medium"}
DEFAULT_DEPTH = "standard"
# A library saved before these three: Standard ("low" then), Careful ("high") and Thorough ("xhigh"). Careful has no
# equal now and Standard is the nearest; Thorough, the deepest, becomes Deep.
OLD_DEPTHS = {"careful": "standard", "thorough": "deep"}
# The deep modes of the mode bar (Research, Deep research, a novelty check) think at this effort, at every depth
# (Research's Fast switch keeps "low").
DEEP_EFFORT = "medium"
DEEP_PURPOSES = frozenset({"research", "deep research", "novelty check", "deep novelty check"})


def _depth_of(value) -> str:
    d = str(value or DEFAULT_DEPTH)
    d = OLD_DEPTHS.get(d, d)
    return d if d in DEPTHS else DEFAULT_DEPTH


def answer_depth() -> str:
    return _depth_of(_settings().get("answer_depth"))


def answer_effort() -> str:
    """The CLI effort level for a chat answer at the chosen depth."""
    return DEPTHS[answer_depth()]


# Everything the AI makes (a page, a chart, a diagram, a drawing, slides, an animation: HEAVY_KINDS) is made at
# "medium", at every Answer depth. The owner, 2026-12-15: "creating anything in this app should not use the low
# level. Everything should be on medium". A page used to be written at "low" at Fast and Standard, for speed
# (measured in December 2026 on one request, Claude Code with Opus: 276 s at "high", 59 s at "medium", 31 s at
# "low"), and a chart or diagram followed the chat's own level, so "low" at Fast: both came out weaker than the same
# request elsewhere. Never "high": 219 of those 276 s were thinking with nothing on screen. Only the effort is set
# here: the model is the one the user chose.
MAKE_EFFORT = "medium"


def make_effort(kind: str | None) -> str | None:
    """The CLI effort level for an answer that is a `kind` block (app/intent.py), or None for the chat's own."""
    return MAKE_EFFORT if kind in HEAVY_KINDS else None


def light_model_on() -> bool:
    v = _settings().get("light_model_small_jobs")
    return True if v is None else bool(v)


@contextlib.contextmanager
def small_job():
    """Within this block, agents.model_for() answers with the provider's small model (when on and known)."""
    tok = _small.set(True)
    try:
        yield
    finally:
        _small.reset(tok)


def small_model(backend_id: str) -> str:
    if not _small.get() or not light_model_on():
        return ""
    return LIGHT_MODELS.get(backend_id, "")


@contextlib.contextmanager
def heavy_job():
    """Within this block, agents.model_for() upgrades to the provider's flagship (Opus-equivalent) model
    for artifact, figure, interactive page, slide, and Manim video generation."""
    tok = _heavy.set(True)
    try:
        yield
    finally:
        try:
            _heavy.reset(tok)
        except ValueError:
            _heavy.set(False)


def _pick_flagship_from_list(backend_id: str, models: list[str], current: str) -> str:
    """Pick the Opus-level model (medium effort, avoiding -high/-xhigh over-thinking) in the user's current pool."""
    if not models:
        return ""
    cur = (current or "").lower()
    if backend_id == "antigravity":
        if "claude" in cur:
            pool = [m for m in models if "claude" in m.lower()]
            for pred in (
                lambda m: "opus" in m.lower() and m.lower().endswith("-medium"),
                lambda m: "opus" in m.lower() and not m.lower().endswith(("-high", "-xhigh")),
                lambda m: "opus" in m.lower(),
            ):
                hit = next((m for m in pool if pred(m)), "")
                if hit:
                    return hit
            return pool[0] if pool else ""
        if "gpt" in cur or "o3" in cur or "o4" in cur:
            pool = [m for m in models if any(k in m.lower() for k in ("gpt", "o3", "o4"))]
            hit = next((m for m in pool if not any(w in m.lower() for w in ("mini", "nano", "-high", "-xhigh"))), "")
            return hit or (pool[0] if pool else "")
        # Gemini pool: prefer neon (medium), then hydrogen (medium), then pro — never -high/-xhigh/-flash/-lite
        pool = [m for m in models if "gemini" in m.lower() and "orchestrator" not in m.lower()] or list(models)
        for pred in (
            lambda m: "neon" in m.lower() and m.lower().endswith("-medium"),
            lambda m: "neon" in m.lower() and not m.lower().endswith(("-high", "-xhigh", "-low")),
            lambda m: "neon" in m.lower() and not m.lower().endswith(("-high", "-xhigh")),
            lambda m: "hydrogen" in m.lower() and m.lower().endswith("-medium"),
            lambda m: "hydrogen" in m.lower() and not m.lower().endswith(("-high", "-xhigh", "-low")),
            lambda m: "hydrogen" in m.lower() and not m.lower().endswith(("-high", "-xhigh")),
            lambda m: "pro" in m.lower() and not any(w in m.lower() for w in ("flash", "lite", "-high", "-xhigh")),
            lambda m: m.lower().endswith("-medium"),
        ):
            hit = next((m for m in pool if pred(m)), "")
            if hit:
                return hit
        return pool[0]
    # Generic CLI providers (codex, copilot, cursor, opencode, qwen): pick strongest non-mini/flash/haiku model
    for pred in (
        lambda m: "opus" in m.lower() and not m.lower().endswith(("-high", "-xhigh")),
        lambda m: "opus" in m.lower(),
        lambda m: "pro" in m.lower() and not any(w in m.lower() for w in ("flash", "lite", "-high", "-xhigh")),
        lambda m: not any(w in m.lower() for w in ("mini", "nano", "haiku", "flash", "lite", "small", "-high", "-xhigh")),
    ):
        hit = next((m for m in models if pred(m)), "")
        if hit:
            return hit
    return ""


def flagship_model(backend_id: str) -> str:
    """The provider's Opus-level model while inside heavy_job(), or '' to keep the user's explicit choice."""
    if not _heavy.get() or _small.get():
        return ""
    if backend_id in ("ollama", "openai_local"):
        return ""
    cur = str((_settings().get("agent_models") or {}).get(backend_id) or "").strip()
    cl = cur.lower()
    # If the user explicitly chose a flagship/Opus/Neon/Hydrogen model (including -high/-xhigh), respect it.
    if cur and any(k in cl for k in ("opus", "neon", "hydrogen", "pro")) and not any(w in cl for w in ("flash", "lite", "mini", "-low")):
        return ""
    if backend_id in FLAGSHIP_MODELS:
        return FLAGSHIP_MODELS[backend_id]
    try:
        from . import agents
        b = agents.get(backend_id)
        if b is None or getattr(b, "kind", "") == "local-server":
            return ""
        ms = list(b.models() or []) if callable(getattr(b, "models", None)) else []
        return _pick_flagship_from_list(backend_id, ms, cur)
    except Exception:
        return ""


LAST_EXCHANGE_CHARS = 40_000  # the latest question and answer go in full, up to this each


def _cut(text: str, cap: int) -> str:
    """Text cut to about cap characters, keeping its beginning and its end (an answer's conclusion matters)."""
    if len(text) <= cap:
        return text
    head = max(200, int(cap * 0.6))
    tail = max(0, cap - head)
    return text[:head].rsplit(" ", 1)[0] + " […] " + (text[-tail:].split(" ", 1)[-1] if tail else "")


_allowance = contextvars.ContextVar("rb_history_allowance", default=None)


@contextlib.contextmanager
def history_allowance(messages: int, chars: int):
    """Within this block, trim_history keeps up to `messages` messages and `chars` characters. A live chat session
    (app/chat_session.py) sends the conversation only when it starts, so it starts with all of it that fits the
    model (not the per-request allowance a stateless call resends every turn)."""
    tok = _allowance.set((max(1, int(messages)), max(1000, int(chars))))
    try:
        yield
    finally:
        _allowance.reset(tok)


# A chart drawn from your own pasted table keeps the table in its block (static/figures.js tableChart: "table":
# {"text", "name", "header", "map"}), so the columns can be chosen again later. The AI was shown only the column
# names and three sample rows when it was asked for the mapping; an earlier answer sent with a later question
# gets the same: the table's first line and three rows. Only what is sent changes, the chat keeps the table.
TABLE_SAMPLE_ROWS = 3
_CHART_FENCE_RE = re.compile(r"```chart[^\n]*\n.*?(?:```|\Z)", re.S)
_TABLE_TEXT_RE = re.compile(r'("table"\s*:\s*\{\s*"text"\s*:\s*)("(?:[^"\\\n]|\\.)*")')
_TABLE_HEADER_RE = re.compile(r'"header"\s*:\s*(true|false)')


def tables_brief(text: str) -> str:
    """`text` with the table kept in each chart block cut to its header line and three rows, for the AI."""
    if '"table"' not in text or "```chart" not in text:
        return text

    def table(m):
        try:
            full = json.loads(m.group(2))
        except ValueError:
            return m.group(0)
        if not isinstance(full, str):
            return m.group(0)
        head = _TABLE_HEADER_RE.search(m.string, m.end(), m.end() + 400)
        keep = TABLE_SAMPLE_ROWS + (0 if head and head.group(1) == "false" else 1)
        lines = [ln for ln in full.splitlines() if ln.strip()]
        more = len(lines) - keep
        if more <= 0:
            return m.group(0)
        note = f"[{more} more row{'s are' if more != 1 else ' is'} kept in the app and {'were' if more != 1 else 'was'} not sent]"
        return m.group(1) + json.dumps("\n".join([*lines[:keep], note]), ensure_ascii=False)

    return _CHART_FENCE_RE.sub(lambda f: _TABLE_TEXT_RE.sub(table, f.group(0)), text)


def trim_history(history: list[dict]) -> list[dict]:
    """The conversation the agent sees: the latest exchange in full (it must be able to read the end of its own
    last answer), then earlier messages, newest first, in full while they fit the budget; one that doesn't fit
    keeps its beginning and end, and older ones are left to the conversation's summary (app/chats.py)."""
    n, total = _allowance.get() or (get("history_messages"), get("history_chars"))
    msgs = list(history or [])[-n:]
    out: list[dict] = []
    room = total
    for i, h in enumerate(reversed(msgs)):
        c = tables_brief(str(h.get("content", "")))  # a pasted table: its header and three rows
        if i < 2:  # the latest question and answer
            c = _cut(c, LAST_EXCHANGE_CHARS)
        elif room <= 0:
            break
        else:
            if len(c) > room:
                c = _cut(c, max(room, 600))
            room -= len(c)  # the budget is for the earlier messages; the latest exchange comes on top
        out.append({**h, "content": c})
    return list(reversed(out))


def tokens(chars: int) -> int:
    return max(0, round(int(chars or 0) / CHARS_PER_TOKEN))


def settings_out() -> dict:
    return {"level": level(), "levels": list(LEVELS), "light_model_small_jobs": light_model_on(),
            "answer_depth": answer_depth(), "answer_depths": list(DEPTHS),
            "light_models": LIGHT_MODELS, "table": {k: dict(zip(LEVELS, v)) for k, v in TABLE.items()}}


def save(level_: str | None = None, light_model: bool | None = None, depth: str | None = None) -> dict:
    from . import paths
    upd: dict = {}
    if depth is not None:
        if depth not in DEPTHS and depth not in OLD_DEPTHS:
            raise ValueError(f"Answer depth must be one of {', '.join(DEPTHS)}")
        upd["answer_depth"] = _depth_of(depth)
    if level_ is not None:
        if level_ not in LEVELS:
            raise ValueError(f"AI usage must be one of {', '.join(LEVELS)}")
        upd["ai_usage"] = level_
    if light_model is not None:
        upd["light_model_small_jobs"] = bool(light_model)
    if upd:
        paths.save_settings(upd)
    return settings_out()


def usage(entries: list[dict], days: int = 7, replies: list[dict] | None = None) -> dict:
    """Estimated tokens per day and per feature over the last `days`: what was sent (the AI log, app/privacy.py)
    and what the agent wrote back (the replies log), both sizes only, never content. What was sent is split in two:
    `typed`, what you typed (your question, a follow-up, text you pasted into the box: the log's typed_chars), and
    `context`, what research brain sent along with it (papers, notes, passages, the conversation so far; anything
    automatic is all context). `received` is what the AI wrote back. `tokens` is everything sent (typed + context),
    and `total` = typed + context + received, which is what uses your plan. `today` is the same for today alone.
    Older log entries didn't record what was typed: counted as context, and `untyped` says how many there are."""
    now = dt.datetime.now().astimezone()
    since = now - dt.timedelta(days=days)
    today = now.date().isoformat()
    by_day: dict[str, dict] = {}
    by_purpose: dict[str, dict] = {}
    tot = {"sent": 0, "typed": 0, "received": 0, "requests": 0, "untyped": 0}
    day0 = {"sent": 0, "typed": 0, "received": 0, "requests": 0}

    def when(e):
        try:
            at = dt.datetime.fromisoformat(str(e.get("at")))
        except ValueError:
            return None
        return at.astimezone() if at.tzinfo is None else at

    for kind, rows in (("sent", entries or []), ("received", replies or [])):
        for e in rows:
            at = when(e)
            if at is None or at < since:
                continue
            t = tokens(e.get("chars", 0))
            typed = 0
            if kind == "sent":
                if "typed_chars" in e:
                    typed = min(t, tokens(e.get("typed_chars", 0)))
                else:
                    tot["untyped"] += 1
            day = at.date().isoformat()
            d = by_day.setdefault(day, {"sent": 0, "typed": 0, "received": 0})
            d[kind] += t
            d["typed"] += typed
            p = by_purpose.setdefault(str(e.get("purpose") or "other"), {"tokens": 0, "typed": 0, "received": 0, "requests": 0})
            tot[kind] += t
            tot["typed"] += typed
            if kind == "sent":
                p["tokens"] += t
                p["typed"] += typed
                p["requests"] += 1
                tot["requests"] += 1
            else:
                p["received"] += t
            if day == today:
                day0[kind] += t
                day0["typed"] += typed
                if kind == "sent":
                    day0["requests"] += 1
    # the newest request research brain sent (entries come newest first), whenever it was: a meter that rises while
    # you're away from research brain can be checked against it at a glance
    last = None
    for e in entries or []:
        at = when(e)
        if at is not None:
            last = {"at": at.isoformat(timespec="seconds"), "ts": at.timestamp(), "purpose": str(e.get("purpose") or "other"),
                    "agent": str(e.get("agent_name") or e.get("agent") or "")}
            break
    days_list = [(now - dt.timedelta(days=i)).date().isoformat() for i in range(days - 1, -1, -1)]
    def split(sent: int, typed: int, received: int) -> dict:
        return {"tokens": sent, "typed": typed, "context": sent - typed, "received": received, "total": sent + received}

    def row(d: dict) -> dict:
        return split(d.get("sent", 0), d.get("typed", 0), d.get("received", 0))
    return {"days": days, **split(tot["sent"], tot["typed"], tot["received"]),
            "requests": tot["requests"], "last": last, "untyped": tot["untyped"],
            "today": {**row(day0), "requests": day0["requests"]},
            "by_day": [{"day": d, **row(by_day.get(d, {}))} for d in days_list],
            "by_purpose": sorted(({"purpose": k, **split(v["tokens"], v["typed"], v["received"]), "requests": v["requests"]}
                                  for k, v in by_purpose.items()), key=lambda x: -x["total"]),
            "note": "Estimated as characters ÷ 4. Your agent's own instructions, its thinking and tool use, "
                    "and images aren't counted."
                    + (" Older requests didn't record what you typed: they count as context."
                       if tot["untyped"] else "")}


def with_plan(u: dict, real_by_day: dict[str, int] | None) -> dict:
    """usage() with the two numbers the usage panel shows. The owner, 2026-12-17: "everything that a user types is
    input. Every thing that research brain uses the plan for is output", and the plan's own count must agree with
    them. So `input` is what you typed, and `output` is everything else research brain used the plan for: what it
    sent along and what the AI wrote back. `plan` (input + output) is the day's tokens as the agent itself reported
    them (app/planlimits.py, the count a plan window's "Research brain N tokens" is made of) where it reported any,
    else the estimate. A feature's part of the week is the week's count split by the features' estimates."""
    real_by_day = real_by_day or {}

    def put(row: dict, plan: int) -> dict:
        typed = min(int(row.get("typed", 0)), plan)
        row.update(plan=plan, input=typed, output=plan - typed)
        return row

    week = 0
    for d in u.get("by_day") or []:
        plan = int(real_by_day.get(d["day"]) or 0) or int(d.get("total", 0))
        put(d, plan)
        week += plan
    days = u.get("by_day") or []
    put(u["today"], days[-1]["plan"] if days else int(u["today"].get("total", 0)))
    est = int(u.get("total", 0))
    k = week / est if est > 0 else 1.0
    for p in u.get("by_purpose") or []:
        put(p, round(int(p.get("total", 0)) * k))
    put(u, week)
    u["reported"] = any(int(real_by_day.get(d["day"]) or 0) > 0 for d in days)
    return u
