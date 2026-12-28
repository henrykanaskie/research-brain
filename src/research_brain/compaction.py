"""Compacting a long conversation, only when it is close to what the AI can hold, and only after you review it.

Long chats don't slow down on their own: a live session (app/chat_session.py) keeps the conversation with the AI,
and the API's prompt cache serves everything said before, so a follow-up costs about the same at turn 3 as at
turn 30 (measured on Claude: the earlier conversation is read from the cache each turn, only the new turn is
written). What a conversation does run into is the model's context window. Near it, older messages would have to
go, and that must never happen silently, so:

  soft   at LEVELS[level] of the window (default 75%): a quiet notice offers to compact (Not now postpones it
         until the conversation is 25% bigger);
  hard   at HARD (90%): the next question isn't sent until you choose: review and compact, start a new chat, or
         send anyway (the oldest messages are then left out of what the AI sees).

Compacting: the AI (whichever agent is connected, through the privacy check and the send log) drafts a summary
of the older turns that keeps decisions, numbers, definitions, equations, citations and open questions; you edit
it and choose messages to keep word for word; the last KEEP_EXCHANGES exchanges always stay in full. From then on
the AI is sent the summary, the kept messages and the recent ones. Every message stays on screen; a divider marks
where the summary starts. It can be undone until the next message is sent.

Messages are recognised by a fingerprint of what the page sends for them (role and text), so the compaction
still lines up after a restart or when the oldest messages were folded away (app/chats.py KEEP).
"""
from __future__ import annotations

import hashlib
import os
import time

LEVELS = {"off": None, "earlier": 0.6, "default": 0.75, "later": 0.85}
HARD = 0.9
KEEP_EXCHANGES = 3
CHARS_PER_TOKEN = 4
# context windows in tokens, when the agent doesn't report one (Claude reports it per answer: modelUsage)
CLAUDE_WINDOW = int(os.environ.get("RB_CLAUDE_WINDOW", "200000"))
HOSTED_WINDOW = int(os.environ.get("RB_HOSTED_WINDOW", "128000"))  # Codex, Gemini, Copilot, … (conservative)
DRAFT_MAX_CHARS = 400_000  # what a draft request may carry (a local model gets its own window's worth)

INSTRUCTION = (
    "Write a summary of the EARLIER CONVERSATION below, for yourself, so the conversation can go on without it. "
    "It replaces those messages: anything not in it is gone. Keep, exactly as written: decisions and conclusions, "
    "numbers with their units, definitions, equations (LaTeX, unchanged), citations exactly as they appear "
    "([[note-id]] p. N, [[note-id]] §3.2, links), names, the user's goals and preferences, and every open "
    "question or thing left to do. Leave out greetings, repetition and explanations that can be given again. "
    "Write it as short Markdown bullets grouped by topic, in order. Write only the summary.")


def fp(role: str, content: str) -> str:
    """A message's fingerprint: what the page sends for it (role and text)."""
    return hashlib.sha1(f"{role}\n{content}".encode("utf-8", "replace")).hexdigest()[:16]


def _fps(history: list[dict]) -> list[str]:
    return [h.get("fp") or fp(str(h.get("role", "")), str(h.get("content", ""))) for h in history]


# ---------------------------------------------------------------- settings
def level() -> str:
    try:
        from . import paths
        v = str(paths.load_settings().get("compact_level") or "default")
    except Exception:
        v = "default"
    return v if v in LEVELS else "default"


def save_level(v: str) -> str:
    if v not in LEVELS:
        raise ValueError(f"Choose one of {', '.join(LEVELS)}")
    from . import paths
    paths.save_settings({"compact_level": v})
    return v


# ---------------------------------------------------------------- how much the AI is holding
def window_for(agent, sess=None) -> int:
    """The context window in tokens: what the agent reported (Claude), else what is known for its kind."""
    if sess is not None and getattr(sess, "context_window", 0):
        return int(sess.context_window)
    if agent is None:
        return CLAUDE_WINDOW
    if getattr(agent, "kind", "") == "local-server":
        try:
            from .server import LOCAL_CONTEXT_CHARS
        except Exception:
            LOCAL_CONTEXT_CHARS = 24000
        known = 0
        try:  # Ollama: the window this model is given (app/agents/ollama.py), not the old guess of 6k tokens,
            known = int((agent.context_info() or {}).get("window") or 0)  # which a deck's first request nearly filled
        except Exception:
            pass
        return max(256, LOCAL_CONTEXT_CHARS // CHARS_PER_TOKEN, known)
    return CLAUDE_WINDOW if getattr(agent, "id", "") == "claude" else HOSTED_WINDOW


def status(tokens: int, window: int, comp: dict | None = None, upto: int = 0) -> dict:
    """What the page is told about the conversation's size (the stream's `conversation` event)."""
    frac = LEVELS[level()]
    soft = int(window * frac) if frac else None
    hard = int(window * HARD)
    return {"tokens": int(tokens), "window": int(window), "soft": soft, "hard": hard, "level": level(),
            "over_soft": bool(soft and tokens >= soft), "over_hard": tokens >= hard,
            "compacted": upto, "can_undo": bool(comp and comp.get("prev") is not None and not comp.get("used")) if comp else False}


def estimate(*texts: str) -> int:
    return sum(len(t or "") for t in texts) // CHARS_PER_TOKEN


# ---------------------------------------------------------------- applying a compaction
def locate(history: list[dict], comp: dict | None) -> int:
    """How many of the leading messages in `history` the compaction covers (0: none, or it doesn't match)."""
    if not comp or not history:
        return 0
    covered = set(comp.get("covered") or [])
    upto = 0
    for i, f in enumerate(_fps(history)):
        if f in covered:
            upto = i + 1
        elif i >= upto:  # the covered messages are the leading ones; later ones end it
            break
    return upto


def _for_ai(content) -> str:
    """A message as it is sent: a pasted table inside a chart as its header and three rows (app/budget.py)."""
    from .budget import tables_brief
    return tables_brief(str(content))


def summary_block(comp: dict, agent=None) -> str:
    """The summary and the messages you kept word for word, as the condensed earlier conversation: without what cites
    an item that is private now."""
    from . import chats
    out = chats.summary_for_ai(str(comp.get("summary") or ""), agent).strip()
    kept = chats.history_for_ai([p for p in comp.get("pinned") or [] if isinstance(p, dict) and p.get("content")], agent)
    if kept:
        out += "\n\n(Kept word for word, as they were said:)\n" + "\n\n".join(
            f"{str(p.get('role', 'user')).upper()}: {_for_ai(p['content'])}" for p in kept)
    return out


def conversation(history: list[dict], comp: dict | None, agent=None) -> tuple[str | None, list[dict], int]:
    """(the condensed earlier conversation or None, the messages to send after it, how many are covered)."""
    upto = locate(history, comp)
    if not upto:
        return None, list(history or []), 0
    return summary_block(comp, agent), list(history[upto:]), upto


def split_for_draft(history: list[dict]) -> int:
    """How many leading messages a new compaction would cover: all but the last KEEP_EXCHANGES exchanges, ending
    on an answer (a question and its answer stay together)."""
    keep = 2 * KEEP_EXCHANGES
    n = max(0, len(history) - keep)
    while n > 0 and history[n - 1].get("role") != "assistant":
        n -= 1
    return n


def draft_context(history: list[dict], comp: dict | None, n: int, max_chars: int = DRAFT_MAX_CHARS, agent=None) -> str:
    """What the AI is given to summarise: an earlier summary (if the conversation was compacted before), then
    the messages after it up to `n`."""
    done = locate(history, comp)
    head = f"EARLIER SUMMARY (of what came before):\n{summary_block(comp, agent)}\n\n" if done and comp else ""
    msgs = history[done:n] if done < n else []
    body = "\n\n".join(f"{str(h.get('role', 'user')).upper()}: {_for_ai(h.get('content', ''))}" for h in msgs)
    text = head + "EARLIER CONVERSATION:\n" + body
    if len(text) > max_chars:  # a small local model: the most recent part it can read, with the earlier summary
        text = head + "EARLIER CONVERSATION (its first part is left out: too long to summarise at once):\n" + body[-(max_chars - len(head)):]
    return text


def pin(h: dict) -> dict:
    """A message kept word for word, with what it drew on: it is left out once some of that is private."""
    role, content = str(h.get("role") or "user"), str(h.get("content", ""))
    return {"fp": fp(role, content), "role": role, "content": content, **{k: h[k] for k in ("sources", "given") if h.get(k)}}


def make(history: list[dict], n: int, summary: str, pinned: list[int], prev: dict | None) -> dict:
    """The compaction to store: covering the first n messages (plus those an earlier compaction covered)."""
    covered = set(_fps(history[:n]))
    if prev:
        covered |= set(prev.get("covered") or [])
    pins = [p for p in (prev or {}).get("pinned") or [] if isinstance(p, dict)]  # kept earlier: still kept
    have = {p.get("fp") for p in pins}
    for i in sorted(set(int(x) for x in pinned or [])):
        if 0 <= i < n:
            h = history[i]
            f = fp(str(h.get("role", "")), str(h.get("content", "")))
            if f not in have:
                pins.append(pin(h))
    return {"summary": summary.strip(), "covered": sorted(covered)[:5000], "pinned": pins, "at": time.time(),
            "used": False}
