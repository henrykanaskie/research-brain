"""What your AI agent used on this computer outside research brain, from the agent's own logs: the other side of
the split in the AI usage popover (app/planlimits.py status).

An agent reports only how much of your plan is used in all. Research brain counts its own tokens, and its own
requests leave no log, so every answer in the agent's logs is the agent used some other way on this computer: in
a terminal, an editor, the desktop app. Each such answer's token counts and time are read. Nothing else of a line
is kept, nothing is written there, and nothing leaves this computer. Use of the plan that is not on this computer
(the web, a phone, another computer) is in no log and stays unseen.

  claude   ~/.claude/projects/**/*.jsonl: one line per part of an answer, each with the answer's usage (research
           brain runs Claude Code with --no-session-persistence, app/claude_cli.py).
  codex    ~/.codex/sessions/**/*.jsonl: a token_count event after each turn with the session's running total;
           what each adds is counted (research brain runs Codex with --ephemeral, app/agents/codex.py).

Other agents keep no log that can be read this way (Antigravity keeps its conversations as undocumented binary
records, and research brain gets no token counts from it for its own requests either): for them the popover gives
research brain's part as a ceiling, as it does when a log is empty.

The owner, 2026-12-17, asked for this when told the split could only be bounded without it ("yes i do want
that"), then for every agent it can be done for: the popover had said "Research brain: about 9% · other use: 0%"
in a week where Claude Code beside the app had used four times what the app did.

Logs only grow, so each file is read from where the last read stopped, on a background thread: status() never
waits for it and uses the last finished read.
"""
from __future__ import annotations

import json
import os
import threading
import time
from datetime import datetime
from pathlib import Path

from . import applog

KEEP = 8 * 86400       # as long as the longest window, and a day
EVERY = 60.0           # read again at most this often

# provider -> (the variable that names its logs folder for tests or turns it off, its home variable, its folder
# in your home folder, the logs inside that)
SOURCES = {"claude": ("RB_CLAUDE_LOGS", "CLAUDE_CONFIG_DIR", ".claude", "projects"),
           "codex": ("RB_CODEX_LOGS", "CODEX_HOME", ".codex", "sessions")}

_lock = threading.Lock()
_state: dict[str, dict] = {}


def _st(provider: str) -> dict:
    """files: path -> bytes read so far; seen: an answer's id -> (when, tokens); totals: path -> a Codex session's
    running total at the last read; done_at: monotonic time of the last finished read (0: none yet)."""
    return _state.setdefault(provider, {"files": {}, "seen": {}, "totals": {}, "done_at": 0.0, "running": False})


def logs_dir(provider: str = "claude") -> Path | None:
    """The agent's logs: its RB_..._LOGS variable when set (empty: none, never read), not read under tests
    otherwise."""
    src = SOURCES.get(provider)
    if not src:
        return None
    env = os.environ.get(src[0])
    if env is not None:
        return Path(env) if env else None
    if os.environ.get("PYTEST_CURRENT_TEST"):
        return None
    return Path(os.environ.get(src[1]) or Path.home() / src[2]) / src[3]


def reset_for_tests() -> None:
    with _lock:
        _state.clear()


def _when(ts) -> float | None:
    try:
        return datetime.fromisoformat(str(ts).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def _claude_line(o: dict, path: Path, n: int, tokens_of, totals: dict):
    m = o.get("message")
    u = m.get("usage") if isinstance(m, dict) else None
    if not isinstance(u, dict):
        return None
    key = f"{m.get('id') or ''}/{o.get('requestId') or ''}"   # one answer is logged on several lines, and in
    return (key if key != "/" else f"{path}:{n}"), float(tokens_of(u))  # an agent's file as well as the session's


def _codex_line(o: dict, path: Path, n: int, tokens_of, totals: dict):
    p = o.get("payload")
    info = p.get("info") if isinstance(p, dict) and p.get("type") == "token_count" else None
    total = info.get("total_token_usage") if isinstance(info, dict) else None
    if not isinstance(total, dict):
        return None
    now = {k: float(v) for k, v in total.items() if isinstance(v, (int, float))}
    was = totals.get(str(path)) or {}
    totals[str(path)] = now
    added = {k: v - was.get(k, 0.0) for k, v in now.items()}
    if any(v < 0 for v in added.values()):   # the total started again: all of it is new
        added = now
    toks = float(tokens_of(added))
    return (f"{path}:{n}", toks) if toks > 0 else None       # (each total is logged twice: the second adds nothing)


READERS = {"claude": (b'"usage"', _claude_line), "codex": (b'"token_count"', _codex_line)}


def _read(provider: str, path: Path, start: int, cutoff: float, tokens_of, totals: dict) -> tuple[int, list]:
    """The answers logged in `path` after byte `start`: (where it stopped, [(id, when, tokens)]). A last line still
    being written is left for the next read."""
    mark, parse = READERS[provider]
    out = []
    with open(path, "rb") as f:
        f.seek(start)
        data = f.read()
    end = data.rfind(b"\n") + 1
    at_byte = start
    for line in data[:end].splitlines(keepends=True):
        n, at_byte = at_byte, at_byte + len(line)
        if mark not in line:
            continue
        try:
            o = json.loads(line)
        except ValueError:
            continue
        if not isinstance(o, dict):
            continue
        got = parse(o, path, n, tokens_of, totals)   # (before the time is looked at: a running total is kept up)
        at = _when(o.get("timestamp"))
        if got and at is not None and at >= cutoff:
            out.append((got[0], at, got[1]))
    return start + end, out


def scan(provider: str, tokens_of) -> None:
    """Read what the logs have gained since the last read. `tokens_of`: a usage block's cost (planlimits._tokens_of,
    the same weighting as research brain's own tokens, so the two compare)."""
    root = logs_dir(provider)
    cutoff = time.time() - KEEP
    found: list = []
    sizes: dict[str, int] = {}
    with _lock:
        st = _st(provider)
        files, totals = dict(st["files"]), {k: dict(v) for k, v in st["totals"].items()}
    if root and root.is_dir():
        for p in root.rglob("*.jsonl"):
            try:
                stat = p.stat()
                if stat.st_mtime < cutoff:
                    continue
                key = str(p)
                start = files.get(key, 0)
                if stat.st_size < start:   # replaced by a shorter file: from its beginning
                    start = 0
                    totals.pop(key, None)
                if stat.st_size == start:
                    continue
                sizes[key], got = _read(provider, p, start, cutoff, tokens_of, totals)
                found += got
            except OSError:
                continue
    with _lock:
        st = _st(provider)
        st["files"].update(sizes)
        st["totals"] = totals
        for key, at, toks in found:
            st["seen"][key] = (at, toks)   # the last line of an answer has its final counts
        for key in [k for k, (at, _t) in st["seen"].items() if at < cutoff]:
            del st["seen"][key]
        st["done_at"] = time.monotonic()


def refresh_async(provider: str, tokens_of) -> None:
    """Start a read in the background unless one is running or the last is fresh."""
    if logs_dir(provider) is None:
        return
    with _lock:
        st = _st(provider)
        if st["running"] or (st["done_at"] and time.monotonic() - st["done_at"] < EVERY):
            return
        st["running"] = True

    def run():
        try:
            scan(provider, tokens_of)
        except Exception as e:  # reading usage must never break anything
            print(f"[research_brain] {provider}'s logs couldn't be read: {applog.why(e)}")
        finally:
            with _lock:
                _st(provider)["running"] = False
    threading.Thread(target=run, name="rb-cclogs", daemon=True).start()


def tokens_since(provider: str, since: float) -> float | None:
    """Tokens the agent used on this computer outside research brain since `since`; None until its logs have been
    read once (or when it has none that can be read)."""
    with _lock:
        st = _state.get(provider)
        if not st or not st["done_at"]:
            return None
        return float(sum(t for at, t in st["seen"].values() if at >= since))
