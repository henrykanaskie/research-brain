"""What Claude Code used on this computer outside research brain, from Claude Code's own logs: the other side of
the split in the AI usage popover (app/planlimits.py status).

Claude Code reports only how much of your plan is used in all. Research brain counts its own tokens, and its own
requests leave no log (--no-session-persistence, app/claude_cli.py), so every answer logged under
~/.claude/projects is Claude Code used some other way on this computer: in a terminal, an editor, the desktop app.
Each such answer's token counts and time are read. Nothing else of a line is kept, nothing is written there, and
nothing leaves this computer. Use of the plan that is not on this computer (claude.ai, a phone, another computer)
is in no log and stays unseen.

The owner, 2026-12-17, asked for this when told the split could only be bounded without it ("yes i do want
that"): the popover had said "Research brain: about 9% · other use: 0%" in a week where Claude Code beside the app
had used four times what the app did.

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

KEEP = 8 * 86400       # as long as the longest window, and a day
EVERY = 60.0           # read again at most this often

_lock = threading.Lock()
_files: dict[str, int] = {}                  # path -> bytes read so far
_seen: dict[str, tuple[float, float]] = {}   # an answer's id -> (when, tokens): one answer is logged on several lines
_done_at = 0.0                               # monotonic time of the last finished read (0: none yet)
_running = False


def logs_dir() -> Path | None:
    """Claude Code's logs: RB_CLAUDE_LOGS when set (empty: none, never read), not read under tests otherwise."""
    env = os.environ.get("RB_CLAUDE_LOGS")
    if env is not None:
        return Path(env) if env else None
    if os.environ.get("PYTEST_CURRENT_TEST"):
        return None
    return Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude") / "projects"


def reset_for_tests() -> None:
    global _done_at, _running
    with _lock:
        _files.clear()
        _seen.clear()
        _done_at = 0.0
        _running = False


def _when(ts) -> float | None:
    try:
        return datetime.fromisoformat(str(ts).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def _read(path: Path, start: int, cutoff: float, tokens_of) -> tuple[int, list]:
    """The answers logged in `path` after byte `start`: (where it stopped, [(id, when, tokens)]). A last line still
    being written is left for the next read."""
    out = []
    with open(path, "rb") as f:
        f.seek(start)
        data = f.read()
    end = data.rfind(b"\n") + 1
    for line in data[:end].splitlines():
        if b'"usage"' not in line:
            continue
        try:
            o = json.loads(line)
        except ValueError:
            continue
        m = o.get("message") if isinstance(o, dict) else None
        u = m.get("usage") if isinstance(m, dict) else None
        if not isinstance(u, dict):
            continue
        at = _when(o.get("timestamp"))
        if at is None or at < cutoff:
            continue
        key = f"{m.get('id') or ''}/{o.get('requestId') or ''}"
        if key == "/":
            key = f"{path}:{at}"
        out.append((key, at, float(tokens_of(u))))
    return start + end, out


def scan(tokens_of) -> None:
    """Read what the logs have gained since the last read. `tokens_of`: a usage block's cost (planlimits._tokens_of,
    the same weighting as research brain's own tokens, so the two compare)."""
    global _done_at
    root = logs_dir()
    cutoff = time.time() - KEEP
    found: list = []
    sizes: dict[str, int] = {}
    if root and root.is_dir():
        for p in root.rglob("*.jsonl"):
            try:
                st = p.stat()
                if st.st_mtime < cutoff:
                    continue
                key = str(p)
                with _lock:
                    start = _files.get(key, 0)
                if st.st_size < start:   # replaced by a shorter file: from its beginning
                    start = 0
                if st.st_size == start:
                    continue
                sizes[key], got = _read(p, start, cutoff, tokens_of)
                found += got
            except OSError:
                continue
    with _lock:
        _files.update(sizes)
        for key, at, toks in found:
            _seen[key] = (at, toks)   # the last line of an answer has its final counts
        for key in [k for k, (at, _t) in _seen.items() if at < cutoff]:
            del _seen[key]
        _done_at = time.monotonic()


def refresh_async(tokens_of) -> None:
    """Start a read in the background unless one is running or the last is fresh."""
    global _running
    if logs_dir() is None:
        return
    with _lock:
        if _running or (_done_at and time.monotonic() - _done_at < EVERY):
            return
        _running = True

    def run():
        global _running
        try:
            scan(tokens_of)
        except Exception as e:  # reading usage must never break anything
            print(f"[research_brain] Claude Code's logs couldn't be read: {e!r}")
        finally:
            _running = False
    threading.Thread(target=run, name="rb-cclogs", daemon=True).start()


def tokens_since(since: float) -> float | None:
    """Tokens Claude Code used on this computer outside research brain since `since`; None until the logs have
    been read once (or when there are none to read)."""
    with _lock:
        if not _done_at:
            return None
        return float(sum(t for at, t in _seen.values() if at >= since))
