"""The AI is the one you chose in Settings, and a failed request says what went wrong in words.

1. No hard-coded "Ask Claude" style text in the app (static/) or the extension (extension/). Labels, titles and
   messages about the AI name the configured agent (RB.aiName() in the app, ASK.ai in the viewer), or say "AI"
   when it isn't known. "Claude" stays only where it is about Claude itself: its plans, its account, a list of the
   tools you can pick from. (The extension has no AI at all: tests/test_annotate.py forbids "claude" in it.)
2. The browser's own words for a request that never reached the server ("Failed to fetch", "Load failed",
   "NetworkError when attempting to fetch resource") are never shown. The viewer (static/viewer.html, where the
   extension opens PDFs, and the one AI surface it leads to) sends every request whose failure it shows through
   netFetch(), which turns that into "Can't reach research brain: is it running?".
"""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

# "the AI" written as Claude: asking it, it answering, failing, thinking
HARD_CODED = re.compile(
    r"\bAsk(?:ing|ed)?\s+Claude\b"
    r"|\bClaude\s+(?:is|was)\s+(?:thinking|answering|reading|writing|working|still)\b"
    r"|\bClaude\s+(?:failed|returned|answered|wrote|says|said|couldn't|can't|could not|cannot|didn't)\b"
    r"|\bWait for Claude\b|\bClaude's answer\b|\bfrom Claude\b(?! Code)")
BROWSER_WORDS = re.compile(r"Failed to fetch|Load failed|NetworkError when attempting")


def _files():
    for base in ("static", "extension"):
        for p in sorted((ROOT / base).rglob("*")):
            if not p.is_file() or p.suffix not in (".js", ".html", ".json", ".css"):
                continue
            if "vendor" in p.relative_to(ROOT).parts or "pagekit" in p.relative_to(ROOT).parts:
                continue
            yield p


def _code_lines(p: Path):
    for n, line in enumerate(p.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
        s = line.lstrip()
        if s.startswith(("//", "*", "/*", "<!--")):
            continue
        yield n, line


def test_no_hard_coded_claude_where_the_ai_is_meant():
    bad = [f"{p.relative_to(ROOT)}:{n}: {line.strip()[:160]}"
           for p in _files() for n, line in _code_lines(p) if HARD_CODED.search(line)]
    assert not bad, "name the configured AI (RB.aiName(), ASK.ai) instead of Claude:\n" + "\n".join(bad)


def test_the_pattern_catches_what_it_should():
    for s in ("Ask Claude about this paper", "title: 'Asking Claude…'", "Claude is thinking", "Claude failed",
              "Claude returned an error", "Wait for Claude to finish"):
        assert HARD_CODED.search(s), s
    for s in ("Claude Code, Codex, Gemini", "your Claude 5-hour session", "Claude: Haiku, Gemini: Flash",
              "Ask ${AI()} about this", "Ask AI"):
        assert not HARD_CODED.search(s), s


def test_no_browser_network_error_words_in_the_interface():
    bad = [f"{p.relative_to(ROOT)}:{n}: {line.strip()[:160]}"
           for p in _files() for n, line in _code_lines(p) if BROWSER_WORDS.search(line)]
    assert not bad, "\n".join(bad)


def test_viewer_requests_whose_failure_is_shown_go_through_netfetch():
    """A raw fetch() in the viewer is allowed only where a failure is silent (heartbeat, Focus menu lists, the
    citation locator) or turned into words where it is used (the note, asked for early in <head>: init() turns its
    failure into offlineErr()). Everything else (the paper, highlights, Ask, Focus) uses netFetch()."""
    src = (ROOT / "static" / "viewer.html").read_text(encoding="utf-8")
    raw = [m.group(0) for m in re.finditer(r"(?<![\w.])fetch\(\s*[^,)]+", src)]
    assert sorted(raw) == sorted(['fetch(url', 'fetch("/api/heartbeat"', 'fetch("/api/questions"',
                                  'fetch("/api/topics"', 'fetch("/api/locate"', 'fetch("/api/notes/" + encodeURIComponent(id']), raw
    assert "window.__rbEarlyNote.then(answer, () => { throw offlineErr(); })" in src
    assert 'netFetch("/api/chat/stream"' in src and "netFetch(path," in src
    assert "OFFLINE_MSG" in src and "Can't reach research brain" in src
    # a connection that drops mid-answer is said in words too, not Chrome's "network error"
    assert re.search(r"await reader\.read\(\)\); \}\s*catch", src)
    # the extension's popup turns an unreachable server into words the same way
    clip = (ROOT / "extension" / "clip.js").read_text(encoding="utf-8")
    assert "Can't reach research brain: is it running?" in clip and 'new Error("offline")' not in clip
