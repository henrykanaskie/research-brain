"""How much of your AI plan is left: the session and weekly limits your agent reports, an estimate where it
reports nothing, and the buffer that asks before research brain uses the last of it.

Where the numbers come from, best first (each window is labelled with its source in the app):

  reported   Claude Code (with a Claude subscription) sends a rate_limit_event with every request: how much of
             the 5-hour session and of the week is used (0..1) and when each resets. observe() reads it from
             every Claude call (app/claude_cli.py parse_stream_line and run_agent, so also the live chat
             sessions in app/chat_session.py). Codex's --json output is read the same way when it carries
             rate limits (primary/secondary used_percent); its shape can't be verified here, so a missing or
             different shape is simply ignored. These are your whole plan, research brain's share and
             everything else you use it for.
  estimate   The agent reports nothing (Copilot, other CLIs): you pick your plan in Settings › AI usage
             and research brain counts what it sent and received against an assumed limit you can edit. It
             only sees its own requests, so the real figure is higher if you use the same plan elsewhere.
             With Claude, consecutive real readings bound how many tokens are 1% of a window, which bounds
             research brain's part of the real session from above: see "research brain's part" below.
  spend      Claude Code with an API key reports no limits but does report what each request cost (USD):
             today's and this week's spend are shown instead.
  local      Ollama and other servers on this computer: no limit.

The buffer (10% by default, 0 to 50%, 0 is off; set in the AI usage popover or Settings › AI usage): before any AI request (app/agents guard_send, and
POST …/stream in app/server.py before a stream starts), when a window's latest known use is at or past
100% - buffer and you haven't chosen to keep going for that window until it resets, UsageBufferError is
raised; the server answers 409 {code: "usage_buffer", …} and the page asks (static/usagegate.js). A window
the agent reports as reached ("rejected") isn't asked about: it says when it resets.

Research brain's part of a reported window. The agent reports the whole plan's use; research brain knows only its
own tokens. Between two readings of a window, research brain's tokens divided by the rise is tokens per 1% only if
nothing else used the plan meanwhile; anything else (Claude Code, claude.ai, another computer) adds to the rise, so
each such sample is a LOWER bound on tokens per 1%, and research brain's tokens divided by the largest of them is an
UPPER bound on its part. It is shown as that: "at most about X%, other use at least Y%". It was shown as "about X%,
other use Y%" (the owner, 2026-12-17: "it says that most of my usage has been from the app and that none of it is
from outside the app", with Claude Code running beside the app all week: every sample then has other use in it,
tokens per 1% came out several times too small, and research brain's part was cut off at the whole of the window).
When the bound is no smaller than the window's use it says nothing, and the app says so instead of "other use 0%".
With Claude Code and Codex there is more to go on: their own logs on this computer hold what they used outside research brain
(app/cclogs.py), in the same tokens, so the window's use is split between the two in that proportion ("about X%,
other use about Y%", with both token counts), still never above the ceiling.
Readings are whole percents, so a sample counts the rise as one step more than read (never a bound too high).

State lives in plan_usage.json in the app's data folder (app/paths.py): snapshots survive a restart, are shown
with the time they were read ("as of 2:15 pm"), and are dropped once their window has reset.
"""
from __future__ import annotations

import json
import os
import threading
import time
from pathlib import Path

from . import applog, cclogs, netgate

STATE_FILE = "plan_usage.json"
DEFAULT_BUFFER = 0.10
MAX_BUFFER = 0.50  # ask at half the window used at the earliest
STALE_AFTER = 15 * 60  # seconds: older readings are shown with their time

WINDOWS = {  # id: (label, length in seconds)
    "five_hour": ("5-hour session", 5 * 3600),
    "seven_day": ("Weekly", 7 * 86400),
    "seven_day_opus": ("Weekly (Opus)", 7 * 86400),
    "seven_day_sonnet": ("Weekly (Sonnet)", 7 * 86400),
    "gemini_five_hour": ("Gemini · 5-hour", 5 * 3600),
    "gemini_seven_day": ("Gemini · Weekly", 7 * 86400),
    "claude_gpt_five_hour": ("Claude & GPT · 5-hour", 5 * 3600),
    "claude_gpt_seven_day": ("Claude & GPT · Weekly", 7 * 86400),
    "day": ("Daily", 86400),
    "month": ("Monthly", 30 * 86400),
}
PROVIDER_NAMES = {"claude": "Claude", "codex": "Codex", "antigravity": "Antigravity", "copilot": "Copilot",
                  "opencode": "OpenCode", "qwen": "Qwen", "cursor": "Cursor", "ollama": "Ollama",
                  "openai-local": "the local model"}
SOURCES = {"claude": "reported by Claude Code", "codex": "reported by Codex", "antigravity": "reported by Antigravity CLI"}
POLL_TTL = 60  # seconds between automatic CLI usage polls (e.g. `agy usage`)
LOCAL = ("ollama", "openai-local")

# The plans you can pick, per agent, with the limit assumed for an estimate when the agent reports nothing.
# A limit is {window: (amount, unit)}, unit "requests" or "tokens". Public numbers where they exist (Gemini
# CLI's free tier: 1,000 requests a day; Copilot's premium requests a month); None where the provider doesn't
# publish one (Claude and ChatGPT plans): enter your own in Settings, or rely on what the agent reports.
PLANS: dict[str, list[dict]] = {
    "claude": [
        {"id": "pro", "name": "Claude Pro", "limits": None},
        {"id": "max5", "name": "Claude Max 5x", "limits": None},
        {"id": "max20", "name": "Claude Max 20x", "limits": None},
        {"id": "api", "name": "API key (pay per use)", "limits": None, "spend": True},
    ],
    "codex": [
        {"id": "plus", "name": "ChatGPT Plus", "limits": None},
        {"id": "pro", "name": "ChatGPT Pro", "limits": None},
        {"id": "business", "name": "ChatGPT Business or Edu", "limits": None},
        {"id": "api", "name": "API key (pay per use)", "limits": None, "spend": True},
    ],
    "antigravity": [  # Google publishes no numbers: free and Plus refresh weekly, Pro and Ultra every five hours
        {"id": "free", "name": "Free (Google account)", "limits": None},
        {"id": "pro", "name": "Google AI Pro", "limits": None},
        {"id": "ultra", "name": "Google AI Ultra", "limits": None},
    ],
    "copilot": [
        {"id": "free", "name": "Copilot Free", "limits": {"month": (50, "requests")}},
        {"id": "pro", "name": "Copilot Pro", "limits": {"month": (300, "requests")}},
        {"id": "proplus", "name": "Copilot Pro+", "limits": {"month": (1500, "requests")}},
    ],
}
OTHER_PLAN = {"id": "other", "name": "Other or not sure", "limits": None}

# USD per million tokens (input, output), for an estimate of API-key spend where the agent doesn't report a cost.
# Update when prices change; a model not listed uses its provider's "default".
PRICES = {
    "claude": {"haiku": (1.0, 5.0), "sonnet": (3.0, 15.0), "opus": (15.0, 75.0), "default": (3.0, 15.0)},
    "codex": {"default": (1.25, 10.0)},
}

_lock = threading.RLock()
_state: dict | None = None
_seen_rate: dict[str, float] = {}  # session_id -> time a rate_limit_event came with it (subscription, not API key)
_last_poll: dict[str, float] = {}  # provider -> monotonic time of last CLI usage poll
_polling: set[str] = set()         # providers currently polling in a background thread


class UsageBufferError(Exception):
    """An AI request was held back: a plan window is within the buffer (or reached). .info is the 409 body."""

    def __init__(self, info: dict):
        self.info = info
        super().__init__(info.get("message") or "Your AI plan is almost used up")


# ---------------------------------------------------------------- state
def _path() -> Path | None:
    try:
        from . import paths
        d = paths.user_data_dir()
        d.mkdir(parents=True, exist_ok=True)
        return d / STATE_FILE
    except Exception:
        return None


def _load() -> dict:
    global _state
    if _state is None:
        st: dict = {}
        p = _path()
        try:
            if p and p.exists():
                st = json.loads(p.read_text(encoding="utf-8")) or {}
        except (OSError, ValueError):
            st = {}
        for k in ("snapshots", "acks", "calib", "pending", "spend"):
            st.setdefault(k, {} if k != "spend" else [])
        if st.get("calib_v") != CALIB_V:  # samples taken another way (not rounded down): they can be too high
            st["calib"], st["span"], st["calib_v"] = {}, {}, CALIB_V
        _state = st
    return _state


def _save() -> None:
    p = _path()
    if p is None or _state is None:
        return
    try:
        tmp = p.with_suffix(".tmp")
        tmp.write_text(json.dumps(_state, ensure_ascii=False), encoding="utf-8")
        from . import fsio as _fsio  # Windows: retried while a scanner or sync client holds the file
        _fsio.replace(tmp, p)
    except OSError as e:
        print(f"[research_brain] couldn't save plan usage: {applog.why(e)}")


def reset_for_tests() -> None:
    global _state
    with _lock:
        _state = None
        _seen_rate.clear()
        _last_poll.clear()
        _polling.clear()
    cclogs.reset_for_tests()


def _settings() -> dict:
    try:
        from . import paths
        return dict(paths.load_settings().get("plan_usage") or {})
    except Exception:
        return {}


def settings_out() -> dict:
    s = _settings()
    b = s.get("buffer", DEFAULT_BUFFER)
    try:
        b = float(b)
        b = max(0.0, min(MAX_BUFFER, b)) if b == b else DEFAULT_BUFFER
    except (TypeError, ValueError):
        b = DEFAULT_BUFFER
    return {"buffer": b, "plans": dict(s.get("plans") or {}), "limits": dict(s.get("limits") or {})}


def save_settings(buffer=None, provider: str | None = None, plan: str | None = None, limits: dict | None = None) -> dict:
    """buffer: 0 (off) .. 0.5 (asked at half the window used at the earliest), a fraction; plan for a provider;
    limits for a provider: {window: amount, "unit": ...}."""
    from . import paths
    cur = _settings()
    if buffer is not None:
        b = float(buffer)
        if not 0 <= b <= MAX_BUFFER:  # (NaN fails this too)
            raise ValueError("The last part of a window to ask about is 0% (off) to 50%")
        cur["buffer"] = round(b, 3)
    if provider:
        if plan is not None:
            ids = {p["id"] for p in plans_for(provider)}
            if plan and plan not in ids:
                raise ValueError(f"Not one of the plans for {PROVIDER_NAMES.get(provider, provider)}")
            cur.setdefault("plans", {})[provider] = plan
        if limits is not None:
            clean = {}
            unit = limits.get("unit") if limits.get("unit") in ("tokens", "requests") else "tokens"
            for w, v in limits.items():
                if w in WINDOWS and v not in (None, ""):
                    n = float(v)
                    if n <= 0:
                        raise ValueError("A limit is a positive number")
                    clean[w] = n
            cur.setdefault("limits", {})[provider] = {**clean, "unit": unit} if clean else {}
    paths.save_settings({"plan_usage": cur})
    return settings_out()


def plans_for(provider: str) -> list[dict]:
    return [*PLANS.get(provider, []), OTHER_PLAN]


# ---------------------------------------------------------------- reading what the agents report
def _num(x) -> float | None:
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return v if v == v and v not in (float("inf"), float("-inf")) else None


def _frac(u) -> float | None:
    """A used amount as 0..1 (a percentage over 1.5 is read as percent)."""
    v = _num(u)
    if v is None:
        return None
    if v > 1.5:
        v = v / 100.0
    return max(0.0, min(1.5, v))


def _window_for_minutes(m) -> str:
    m = _num(m) or 0
    if 240 <= m <= 360:
        return "five_hour"
    if 6 * 1440 <= m <= 8 * 1440:
        return "seven_day"
    if 1200 <= m <= 1700:
        return "day"
    if 25 * 1440 <= m <= 32 * 1440:
        return "month"
    return "five_hour" if m and m < 1200 else "seven_day"


def observe(ev, provider: str = "claude") -> None:
    """One event of an agent's JSON output. Never raises; cheap for events it doesn't use."""
    try:
        if not isinstance(ev, dict):
            return
        t = ev.get("type") or ev.get("event")
        if t == "rate_limit_event":
            _rate_event(ev, provider)
        elif t in ("result", "step_finish"):
            _result_event(ev, provider)
        elif provider == "codex":
            _codex_event(ev)
    except Exception as e:  # reading usage must never break an answer
        print(f"[research_brain] plan usage: couldn't read an event: {applog.why(e)}")


CALIB_V = 2


def _upper(samples: list) -> float:
    """Tokens per 1% of a window, as far as the samples say: the largest. Each is a lower bound (see "research
    brain's part" at the top), so the largest is the closest, and no sample is too high (_sample)."""
    return max(float(x) for x in samples)


def _sample(toks: float, rise: float) -> float:
    """Tokens per 1% from `toks` of research brain's between two readings `rise` apart (a fraction of the window).
    Readings are whole percents: the true rise is under one step more than read, so that step is added and the
    sample is never above the truth (a rise read as 1% after 1.9% made tokens per 1% look twice what it was)."""
    return round(toks / (rise * 100 + 1), 1)


def _record(provider: str, window: str, used: float, resets_at: float | None, status: str, source: str) -> None:
    now = time.time()
    snaps = _load()["snapshots"].setdefault(provider, {})
    prev = snaps.get(window)
    # calibration: tokens research brain used between two readings of the same window, per 1% it rose
    pend = _load()["pending"].setdefault(provider, {})
    same_win = bool(
        prev and resets_at and prev.get("resets_at")
        and abs(float(prev["resets_at"]) - float(resets_at)) < 600
    )
    # the same from the window's first reading to this one: a longer stretch, where one step of rounding matters less
    span = _load().setdefault("span", {}).setdefault(provider, {})
    if same_win:
        rise = used - float(prev.get("used") or 0)
        if rise > 0.0:
            cal = _load()["calib"].setdefault(provider, {}).setdefault(window, [])
            toks = float(pend.get(window) or 0)
            if toks > 0:
                cal.append(_sample(toks, rise))
            sp = span.get(window) or {}
            whole = used - float(sp.get("used0") or used)
            if whole > rise and float(sp.get("toks") or 0) > 0:
                cal.append(_sample(float(sp["toks"]), whole))
            # the best one is kept however many follow it: it is the closest, and later ones are never better
            if len(cal) > 40:
                best = max(cal)
                del cal[:-39]
                if best not in cal:
                    cal.insert(0, best)
            pend[window] = 0
        # a window first read before spans were kept, or a reading lower than the last (the agent corrected it):
        # counted from this reading on, or the stretch would look shorter than the tokens used in it
        if window not in span or rise < 0:
            span[window] = {"used0": used, "toks": 0.0}
    else:
        pend[window] = 0
        span[window] = {"used0": used, "toks": 0.0}
    snaps[window] = {"used": round(used, 4), "resets_at": resets_at, "status": status or "allowed",
                     "as_of": now, "source": source}


def _rate_event(ev: dict, provider: str) -> None:
    info = ev.get("rate_limit_info") or {}
    if not isinstance(info, dict):
        return
    sid = str(ev.get("session_id") or "")
    if sid:
        _seen_rate[sid] = time.time()
        if len(_seen_rate) > 200:
            for k in sorted(_seen_rate, key=_seen_rate.get)[:100]:
                _seen_rate.pop(k, None)
    src = SOURCES.get(provider, "reported by the agent")
    wins = info.get("unifiedWindows")
    got = False
    with _lock:
        if isinstance(wins, dict):
            for w, v in wins.items():
                if not isinstance(v, dict):
                    continue
                u = _frac(v.get("utilization"))
                if u is None:
                    continue
                _record(provider, str(w), u, _num(v.get("resetsAt")), str(v.get("status") or ""), src)
                got = True
        if not got:  # older shape: one window
            u = _frac(info.get("utilization"))
            w = str(info.get("rateLimitType") or "five_hour")
            if u is not None:
                _record(provider, w, u, _num(info.get("resetsAt")), str(info.get("status") or ""), src)
                got = True
            elif info.get("status") == "rejected":
                _record(provider, w, 1.0, _num(info.get("resetsAt")), "rejected", src)
                got = True
        if got:
            _save()


def _tokens_of(usage: dict) -> float:
    """What a request costs against a plan, roughly: new input, output, cache writes, and a tenth of cache reads."""
    g = lambda k: _num(usage.get(k)) or 0.0  # noqa: E731
    inp = g("input_tokens") or g("prompt_tokens") or g("input")
    out = g("output_tokens") or g("completion_tokens") or g("output")
    cache_w = g("cache_creation_input_tokens")
    cache_r = g("cache_read_input_tokens") + g("cached_input_tokens") + g("cached")
    return inp + out + cache_w + 0.1 * cache_r


def _result_event(ev: dict, provider: str) -> None:
    usage = ev.get("usage") if isinstance(ev.get("usage"), dict) else {}
    if not usage and isinstance(ev.get("part"), dict) and isinstance(ev["part"].get("tokens"), dict):
        usage = ev["part"]["tokens"]
    toks = _tokens_of(usage)
    sid = str(ev.get("session_id") or "")
    subscription = sid in _seen_rate
    cost = _num(ev.get("total_cost_usd"))
    if cost is None:
        cost = _num(ev.get("cost_usd")) or _num(ev.get("cost"))
    if cost is None and isinstance(ev.get("part"), dict):
        cost = _num(ev["part"].get("cost"))
    with _lock:
        st = _load()
        if toks > 0:
            pend = st["pending"].setdefault(provider, {})
            span = st.setdefault("span", {}).setdefault(provider, {})
            for w in (st["snapshots"].get(provider) or {}):
                pend[w] = float(pend.get(w) or 0) + toks
                if w in span:
                    span[w]["toks"] = float(span[w].get("toks") or 0) + toks
            log = st.setdefault("tokens", {}).setdefault(provider, [])
            log.append([round(time.time()), round(toks)])
            cutoff = time.time() - 8 * 86400
            st["tokens"][provider] = [x for x in log if x[0] >= cutoff][-5000:]
        if cost and not subscription:  # an API key: the request was paid for
            st["spend"].append({"at": round(time.time()), "provider": provider, "usd": round(cost, 6)})
            cutoff = time.time() - 8 * 86400
            st["spend"] = [x for x in st["spend"] if x.get("at", 0) >= cutoff][-5000:]
        _save()


def _codex_event(ev: dict) -> None:
    """Codex --json: rate limits wherever an event carries them ({primary, secondary} with used_percent and a
    window in minutes, resets_at or resets_in_seconds), and token counts from turn.completed."""
    found = None
    stack = [ev]
    for _ in range(40):
        if not stack:
            break
        cur = stack.pop()
        if isinstance(cur, dict):
            if isinstance(cur.get("rate_limits"), dict):
                found = cur["rate_limits"]
                break
            stack.extend(v for v in cur.values() if isinstance(v, (dict, list)))
        elif isinstance(cur, list):
            stack.extend(v for v in cur[:20] if isinstance(v, (dict, list)))
    with _lock:
        if found:
            got = False
            for key in ("primary", "secondary"):
                v = found.get(key)
                if not isinstance(v, dict):
                    continue
                u = _frac(v.get("used_percent") if v.get("used_percent") is not None else v.get("utilization"))
                if u is None:
                    continue
                if v.get("used_percent") is not None and u <= 1.0 and (_num(v.get("used_percent")) or 0) <= 1.5:
                    u = (_num(v.get("used_percent")) or 0) / 100.0  # used_percent is a percentage
                resets = _num(v.get("resets_at"))
                if resets is None and _num(v.get("resets_in_seconds")) is not None:
                    resets = time.time() + (_num(v.get("resets_in_seconds")) or 0)
                w = _window_for_minutes(v.get("window_minutes")) if v.get("window_minutes") is not None else (
                    "five_hour" if key == "primary" else "seven_day")
                _record("codex", w, u, resets, "rejected" if u >= 1.0 else "allowed", SOURCES["codex"])
                got = True
            if got:
                _save()
        if ev.get("type") == "turn.completed" and isinstance(ev.get("usage"), dict):
            toks = _tokens_of(ev["usage"])
            if toks > 0:
                st = _load()
                log = st.setdefault("tokens", {}).setdefault("codex", [])
                log.append([round(time.time()), round(toks)])
                pend = st["pending"].setdefault("codex", {})
                for w in (st["snapshots"].get("codex") or {}):
                    pend[w] = float(pend.get(w) or 0) + toks
                _save()


# ---------------------------------------------------------------- what to show
def _agent_rows(provider: str, since: float) -> tuple[float, int]:
    """(tokens, requests) research brain sent to and got back from `provider` since `since` (the AI logs:
    sizes only; characters / 4)."""
    from . import budget, privacy
    toks, reqs = 0.0, 0
    for e in privacy.read_log(5000):
        if e.get("agent") != provider:
            continue
        at = _ts(e.get("at"))
        if at is None or at < since:
            continue
        toks += budget.tokens(e.get("chars", 0))
        reqs += 1
    for e in privacy.read_replies(5000):
        if e.get("agent") != provider:
            continue
        at = _ts(e.get("at"))
        if at is not None and at >= since:
            toks += budget.tokens(e.get("chars", 0))
    return toks, reqs


def _ts(s) -> float | None:
    import datetime as dt
    try:
        d = dt.datetime.fromisoformat(str(s))
    except ValueError:
        return None
    if d.tzinfo is None:
        d = d.astimezone()
    return d.timestamp()


def _plan(provider: str) -> dict:
    s = settings_out()
    pid = s["plans"].get(provider) or ""
    plan = next((p for p in plans_for(provider) if p["id"] == pid), None)
    return plan or {}


def _limits(provider: str) -> tuple[dict, str]:
    """({window: amount}, unit) for an estimate: your own numbers first, else the plan's published ones."""
    own = settings_out()["limits"].get(provider) or {}
    unit = own.get("unit") or "tokens"
    lim = {w: float(v) for w, v in own.items() if w in WINDOWS and _num(v)}
    if lim:
        return lim, unit
    plan = _plan(provider)
    if plan.get("limits"):
        out, unit = {}, "tokens"
        for w, (amount, u) in plan["limits"].items():
            out[w] = float(amount)
            unit = u
        return out, unit
    return {}, "tokens"


def _rb_tokens_since(provider: str, since: float) -> float:
    rows = (_load().get("tokens") or {}).get(provider) or []
    return float(sum(t for at, t in rows if at >= since))


def rb_tokens_by_day() -> dict[str, int]:
    """Research brain's own plan tokens as its agents reported them, per day on this computer ("2026-12-17"),
    every agent together: the tokens a plan window's "Research brain N tokens" is made of."""
    import datetime as dt
    out: dict[str, int] = {}
    with _lock:
        logs = list((_load().get("tokens") or {}).values())
    for rows in logs:
        for at, t in rows or []:
            day = dt.datetime.fromtimestamp(float(at)).astimezone().date().isoformat()
            out[day] = out.get(day, 0) + int(t)
    return out


def _pollable(provider: str) -> bool:
    try:
        from . import agents
        b = agents.get(provider)
        return bool(b and callable(getattr(b, "poll_usage", None)))
    except Exception:
        return False


def refresh(provider: str, force: bool = False) -> bool:
    """Poll live usage from a CLI that reports quota via a subcommand (e.g. `agy usage`). Returns True if updated.
    With Offline on nothing is asked (the CLI asks its service): what was last heard stays."""
    if not provider or provider in LOCAL or netgate.offline():
        return False
    from . import agents
    b = agents.get(provider)
    poll = getattr(b, "poll_usage", None) if b else None
    if not callable(poll):
        return False
    now_m = time.monotonic()
    with _lock:
        if not force and now_m - _last_poll.get(provider, 0.0) < POLL_TTL:
            return False
        if provider in _polling:
            return False
        _polling.add(provider)
    try:
        rows = poll()
        with _lock:
            _last_poll[provider] = time.monotonic()
            if not rows:
                return False
            src = SOURCES.get(provider, "reported by the agent")
            for r in rows:
                if not isinstance(r, dict) or not r.get("window"):
                    continue
                u = _frac(r.get("used"))
                if u is None:
                    continue
                _record(provider, str(r["window"]), u, _num(r.get("resets_at")),
                        str(r.get("status") or ("rejected" if u >= 1.0 else "allowed")),
                        str(r.get("source") or src))
            _save()
            return True
    except Exception as e:
        print(f"[research_brain] plan usage: couldn't poll {provider}: {applog.why(e)}")
        return False
    finally:
        with _lock:
            _polling.discard(provider)


def refresh_async(provider: str, force: bool = False) -> None:
    """Non-blocking refresh() in a daemon thread (safe to call from request handlers and after replies)."""
    if not provider or not _pollable(provider):
        return
    with _lock:
        if provider in _polling:
            return
        if not force and time.monotonic() - _last_poll.get(provider, 0.0) < POLL_TTL:
            return
    threading.Thread(target=refresh, args=(provider, force), daemon=True).start()


def _active_pool(provider: str) -> str:
    """For providers with separate model quota pools (Antigravity: Gemini vs Claude/GPT), return the active pool
    prefix ('gemini' or 'claude_gpt') based on the selected model; '' for single-pool providers."""
    if provider != "antigravity":
        return ""
    try:
        from . import agents
        m = (agents.model_for("antigravity") or "").strip().lower()
    except Exception:
        m = ""
    if m.startswith(("claude", "gpt", "o1", "o3", "o4")):
        return "claude_gpt"
    return "gemini"


def status(provider: str) -> dict:
    """What to show for one agent: {provider, name, local, windows: [...], spend, plan, plans, note}."""
    now = time.time()
    name = PROVIDER_NAMES.get(provider, provider)
    refreshable = _pollable(provider)
    pool = _active_pool(provider)
    out = {"provider": provider, "name": name, "local": provider in LOCAL, "refreshable": refreshable, "windows": [],
           "spend": None, "plan": _plan(provider).get("id", ""),
           "plans": [{"id": p["id"], "name": p["name"]} for p in plans_for(provider)]}
    if pool:
        out["active_pool"] = pool
    if out["local"]:
        out["note"] = "No limit: it runs on this computer."
        return out
    if provider in cclogs.SOURCES:
        cclogs.refresh_async(provider, _tokens_of)  # in the background: this answer uses the last finished read
    with _lock:
        st = _load()
        snaps = st["snapshots"].get(provider) or {}
        changed = False
        for w in list(snaps):
            r = snaps[w].get("resets_at")
            if r and r <= now:  # that window has reset: the reading no longer says anything
                snaps.pop(w)
                changed = True
        if changed:
            _save()
            if refreshable and not os.environ.get("PYTEST_CURRENT_TEST"):
                refresh_async(provider, force=True)
        for w, s in sorted(snaps.items(), key=lambda kv: (list(WINDOWS).index(kv[0]) if kv[0] in WINDOWS else 99)):
            label, length = WINDOWS.get(w, (w.replace("_", " ").capitalize(), 7 * 86400))
            row = {"window": w, "label": label, "used": s["used"], "resets_at": s.get("resets_at"), "status": s.get("status"),
                   "as_of": s.get("as_of"), "stale": now - (s.get("as_of") or now) > STALE_AFTER, "kind": "reported",
                   "source": s.get("source") or "reported by the agent"}
            cal = (st["calib"].get(provider) or {}).get(w) or []
            win_start = (float(s["resets_at"]) - length) if s.get("resets_at") else (now - length)
            mine = _rb_tokens_since(provider, win_start)
            if mine > 0:
                row["rb_tokens"] = round(mine)
            if mine <= 0:
                row["share"] = 0.0
            elif len(cal) >= 1:
                # Each sample is a lower bound on tokens per 1%: anything else using the same plan between two
                # readings (Claude Code, claude.ai, Antigravity IDE, Codex CLI) adds to the rise. So this is the
                # most research brain's part can be, not what it is; at the whole of the window it says nothing.
                per_pct = _upper(cal)
                if per_pct > 0:
                    most = mine / per_pct / 100.0
                    row["tokens_per_pct"] = round(per_pct)
                    if most < row["used"]:
                        row["share_max"] = round(most, 4)
                    else:
                        row["share_unknown"] = True
            # The agent's own logs (Claude Code, Codex) say what it used on this computer outside research brain (app/cclogs.py), in
            # the same tokens: the window's use split between the two in that proportion, and never more than the
            # ceiling above. Use that is not on this computer is in neither, so both are "about".
            outside = cclogs.tokens_since(provider, win_start)
            if outside and mine > 0 and "share" not in row:
                part = row["used"] * mine / (mine + outside)
                row["share"] = round(min(part, row.pop("share_max", part)), 4)
                row.pop("share_unknown", None)
                row["cc_tokens"] = round(outside)
            else:
                lim_map, lim_unit = _limits(provider)
                lim_amt = float(lim_map.get(w) or 0)
                if lim_unit == "tokens" and lim_amt > 0:
                    row["share"] = round(min(row["used"], mine / lim_amt), 4)
            out["windows"].append(row)
    if not out["windows"]:  # nothing reported: an estimate from your plan, if it has a limit
        lim, unit = _limits(provider)
        for w, amount in lim.items():
            label, length = WINDOWS.get(w, (w, 86400))
            toks, reqs = _agent_rows(provider, now - length)
            used = (reqs if unit == "requests" else toks) / amount if amount else 0
            out["windows"].append({"window": w, "label": label, "used": round(min(used, 1.5), 4), "resets_at": None,
                                   "status": "allowed", "as_of": now, "stale": False, "kind": "estimate",
                                   "source": f"estimate: {round(reqs if unit == 'requests' else toks):,} of about "
                                             f"{round(amount):,} {unit} in the last {label.lower()} window",
                                   "unit": unit, "limit": amount})
        if out["windows"]:
            out["note"] = ("An estimate from what research brain sent and received. It can't see your use of the "
                           "same plan elsewhere, so the real figure can be higher.")
    spend = [x for x in st.get("spend", []) if x.get("provider") == provider]
    if spend or _plan(provider).get("spend"):
        import datetime as dt
        # today is the calendar day on this computer, from its midnight (not the last 24 hours, which on a Friday
        # morning still held Thursday's spend)
        day0 = dt.datetime.fromtimestamp(now).astimezone().replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
        week0 = now - 7 * 86400
        today = sum(x["usd"] for x in spend if x["at"] >= day0)
        week = sum(x["usd"] for x in spend if x["at"] >= week0)
        est = False
        if not spend:  # an API key that reports no cost: tokens at list prices
            est = True
            pr = PRICES.get(provider, {}).get("default", (3.0, 15.0))
            today = _agent_rows(provider, day0)[0] * (pr[0] + pr[1]) / 2 / 1e6
            week = _agent_rows(provider, week0)[0] * (pr[0] + pr[1]) / 2 / 1e6
        out["spend"] = {"today": round(today, 4), "week": round(week, 4), "estimate": est}
    if not out["windows"] and not out["spend"]:
        out["note"] = (
            f"Press Refresh to fetch live quota from {name}." if refreshable else
            f"{name} doesn't report how much of your plan is left. Pick your plan below for an estimate."
            if provider not in SOURCES else
            f"Nothing reported yet: {name} reports your plan's use with each request (with a subscription).")
    return out


# ---------------------------------------------------------------- the buffer
def _ack_key(provider: str, w: str, resets_at) -> str:
    return f"{provider}|{w}|{int(resets_at) if resets_at else 'rolling'}"


def acknowledge(provider: str, window: str, resets_at=None) -> None:
    """Keep going: don't ask again for this window until it resets (an estimate: for the window's length)."""
    now = time.time()
    length = WINDOWS.get(window, ("", 5 * 3600))[1]
    until = float(resets_at) if resets_at else now + length
    with _lock:
        acks = _load()["acks"]
        for k in [k for k, v in acks.items() if v < now]:
            acks.pop(k, None)
        acks[_ack_key(provider, window, resets_at)] = until
        _save()


def check(provider: str) -> dict | None:
    """The 409 body when a request to `provider` should be held back, else None."""
    buf = settings_out()["buffer"]
    st = status(provider)
    pool = st.get("active_pool") or ""
    wins = st["windows"]
    if pool:
        matching = [w for w in wins if str(w.get("window") or "").startswith(pool + "_")]
        if matching:
            wins = matching
    now = time.time()
    acks = _load()["acks"]
    for w in wins:
        if w.get("status") == "rejected":  # reached: nothing to ask, it says when it resets
            return {"code": "usage_buffer", "reached": True, "provider": provider, "name": st["name"], "window": w["window"],
                    "label": w["label"], "used": w["used"], "resets_at": w.get("resets_at"), "source": w["source"],
                    "kind": w["kind"], "message": f"Your {st['name']} {w['label'].lower()} limit is reached."}
        if buf <= 0 or w["used"] < 1.0 - buf - 1e-9:
            continue
        if (acks.get(_ack_key(provider, w["window"], w.get("resets_at"))) or 0) > now:
            continue
        pct = round(w["used"] * 100)
        return {"code": "usage_buffer", "reached": False, "provider": provider, "name": st["name"], "window": w["window"],
                "label": w["label"], "used": w["used"], "resets_at": w.get("resets_at"), "source": w["source"],
                "kind": w["kind"], "buffer": buf,
                "message": (f"You've used {'about ' if w['kind'] == 'estimate' else ''}{pct}% of your {st['name']} "
                            f"{w['label'].lower()}, so this request was held back to keep the rest of it.")}
    return None


def gate(provider: str) -> None:
    """Raise UsageBufferError when a request to `provider` must wait for your answer (see check)."""
    if not provider or provider in LOCAL:
        return
    info = check(provider)
    if info:
        raise UsageBufferError(info)


def overview() -> dict:
    """Every agent's status, the active one first, and the settings (GET /api/plan-usage)."""
    from . import agents
    try:
        active = agents.active().id
    except Exception:
        active = ""
    ids = [active] if active else []
    with _lock:
        ids += [p for p in _load()["snapshots"] if p not in ids]
    return {"active": active, "agents": [status(p) for p in ids if p], "settings": settings_out(),
            "windows": {k: v[0] for k, v in WINDOWS.items()}}
