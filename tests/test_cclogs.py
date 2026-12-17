"""The real split in the AI usage popover (app/cclogs.py): what Claude Code used on this computer outside research
brain is read from Claude Code's own logs, token counts and times only, and the window's use is split between it
and research brain's own tokens. The owner, 2026-12-17, on being told it could only be bounded otherwise:
"yes i do want that"."""
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
from test_planlimits import rate_event, result_event  # noqa: E402


def line(mid, inp, out=0, cache_read=0, ago=60.0, text="a private answer", req="r"):
    ts = datetime.fromtimestamp(time.time() - ago, timezone.utc).isoformat().replace("+00:00", "Z")
    return json.dumps({"type": "assistant", "timestamp": ts, "requestId": f"{req}-{mid}", "cwd": "/somewhere/private",
                       "message": {"id": mid, "role": "assistant", "content": [{"type": "text", "text": text}],
                                   "usage": {"input_tokens": inp, "output_tokens": out, "cache_read_input_tokens": cache_read,
                                             "cache_creation_input_tokens": 0}}}) + "\n"


@pytest.fixture()
def env(tmp_path, monkeypatch):
    logs = tmp_path / "claude" / "projects"
    (logs / "-Users-me-code" / "sess1" / "subagents").mkdir(parents=True)
    monkeypatch.setenv("RB_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("RB_CLAUDE_LOGS", str(logs))
    from research_brain import cclogs, planlimits
    planlimits.reset_for_tests()
    yield planlimits, cclogs, logs
    planlimits.reset_for_tests()


def test_claude_codes_logs_are_read_once_each_answer_counted_once_and_only_what_was_added_after(env):
    pl, cc, logs = env
    assert cc.tokens_since("claude", 0) is None                      # not read yet: nothing is claimed
    main = logs / "-Users-me-code" / "sess1.jsonl"
    main.write_text(
        json.dumps({"type": "user", "timestamp": "2026-12-17T10:00:00Z", "message": {"role": "user", "content": "a question"}}) + "\n"
        + line("m1", 1000, 10)             # one answer is logged once per part of it, the last with its final counts
        + line("m1", 1000, 200)
        + line("m2", 5000, 500, cache_read=100_000)        # cache reads count a tenth, as research brain's own do
        + "not json at all\n"
        + line("old", 9_999_999, ago=9 * 86400)            # before any window
        + line("m3", 700)[:-25], encoding="utf-8")         # a line still being written
    (logs / "-Users-me-code" / "sess1" / "subagents" / "agent-a.jsonl").write_text(line("s1", 3000) + line("m2", 5000, 500, cache_read=100_000), encoding="utf-8")
    cc.scan("claude", pl._tokens_of)
    assert cc.tokens_since("claude", 0) == 1200 + 15_500 + 3000      # m1 once, m2 once though in two files, the agent's s1
    assert cc.tokens_since("claude", time.time() - 30) == 0          # all of it was a minute ago
    # the unfinished line is finished and another answer follows: only those are read
    with open(main, "a", encoding="utf-8") as f:
        f.write(line("m3", 700)[-25:] + line("m4", 40, ago=5))
    read = []
    real = cc._read
    cc._read = lambda prov, p, start, *a: (read.append((p.name, start)), real(prov, p, start, *a))[1]
    try:
        cc.scan("claude", pl._tokens_of)
    finally:
        cc._read = real
    assert [n for n, s in read] == ["sess1.jsonl"] and read[0][1] > 0     # from where it stopped; the other file not at all
    assert cc.tokens_since("claude", 0) == 1200 + 15_500 + 3000 + 700 + 40
    assert cc.tokens_since("claude", time.time() - 30) == 40
    # only counts and times are kept: no text of a conversation, no folder
    kept = repr(cc._state)
    assert "private answer" not in kept and "/somewhere/private" not in kept
    assert all(isinstance(v, tuple) and len(v) == 2 for v in cc._st("claude")["seen"].values())


def test_the_windows_use_is_split_between_research_brain_and_claude_code_on_this_computer(env):
    pl, cc, logs = env
    # the owner's week, a hundredth the size: 9% used, research brain 47,715 tokens, Claude Code beside it 220,990
    pl.observe(rate_event(0.30, seven=0.09, sid="a"), "claude")
    pl.observe(result_event(47_715, sid="a"), "claude")
    (logs / "-Users-me-code" / "sess1.jsonl").write_text(line("m1", 220_990), encoding="utf-8")
    w = {x["window"]: x for x in pl.status("claude")["windows"]}       # starts the read in the background
    for _ in range(200):
        if cc.tokens_since("claude", 0) is not None:
            break
        time.sleep(0.02)
    w = {x["window"]: x for x in pl.status("claude")["windows"]}
    week = w["seven_day"]
    assert week["share"] == pytest.approx(0.09 * 47_715 / (47_715 + 220_990), abs=0.0002)   # about 1.6%, not 9%
    assert week["rb_tokens"] == 47_715 and week["cc_tokens"] == 220_990
    assert "share_max" not in week and "share_unknown" not in week
    assert w["five_hour"]["share"] == pytest.approx(0.30 * 47_715 / (47_715 + 220_990), abs=0.0002)


def test_with_no_logs_or_nothing_in_them_it_stays_a_ceiling_and_other_agents_are_never_split_by_them(env, monkeypatch):
    pl, cc, logs = env
    pl.observe(rate_event(0.30, sid="a"), "claude")
    pl.observe(result_event(47_715, sid="a"), "claude")
    cc.scan("claude", pl._tokens_of)                                  # read: nothing there (claude.ai only, say)
    w = {x["window"]: x for x in pl.status("claude")["windows"]}["five_hour"]
    assert "share" not in w and "cc_tokens" not in w        # never "research brain is all of it" from an empty log
    monkeypatch.setenv("RB_CLAUDE_LOGS", "")                # turned off: never read
    assert cc.logs_dir() is None
    monkeypatch.delenv("RB_CLAUDE_LOGS")
    assert cc.logs_dir() is None and cc.logs_dir("codex") is None   # and tests never read the real ones
    assert cc.logs_dir("antigravity") is None and cc.tokens_since("antigravity", 0) is None   # no log to read: a ceiling


def codex_line(inp, cached, out, ago=60.0):
    ts = datetime.fromtimestamp(time.time() - ago, timezone.utc).isoformat().replace("+00:00", "Z")
    return json.dumps({"timestamp": ts, "type": "event_msg", "payload": {"type": "token_count", "info": {
        "total_token_usage": {"input_tokens": inp, "cached_input_tokens": cached, "output_tokens": out, "reasoning_output_tokens": 0,
                              "total_tokens": inp + out},
        "last_token_usage": {"input_tokens": 1, "cached_input_tokens": 0, "output_tokens": 1, "total_tokens": 2}, "model_context_window": 258400},
        "rate_limits": {"primary": {"used_percent": 3.0, "window_minutes": 300, "resets_at": 1}}}}) + "\n"


def test_codex_sessions_are_read_too_each_turn_adding_what_the_running_total_gained(env, tmp_path, monkeypatch):
    """The owner, 2026-12-17: "this should also be true for every cloud model like codex". Codex logs a session's
    running total after each turn (the real shape, from Codex's own rollout files), twice over."""
    pl, cc, _logs = env
    logs = tmp_path / "codex" / "sessions"
    (logs / "2026" / "12" / "17").mkdir(parents=True)
    monkeypatch.setenv("RB_CODEX_LOGS", str(logs))
    f = logs / "2026" / "12" / "17" / "rollout-2026-12-17T10-00-00-abc.jsonl"
    none_yet = json.dumps({"timestamp": "2026-12-17T10:00:00Z", "type": "event_msg", "payload": {"type": "token_count", "info": None, "rate_limits": {}}}) + "\n"
    private = json.dumps({"timestamp": "2026-12-17T10:00:00Z", "type": "turn_context", "payload": {"cwd": "/somewhere/private", "user_instructions": "a private note"}}) + "\n"
    f.write_text(private + none_yet + codex_line(10_000, 0, 100) + codex_line(10_000, 0, 100)       # logged twice
                 + codex_line(25_000, 8_000, 400), encoding="utf-8")
    cc.scan("codex", pl._tokens_of)
    first = pl._tokens_of({"input_tokens": 10_000, "output_tokens": 100})
    second = pl._tokens_of({"input_tokens": 15_000, "cached_input_tokens": 8_000, "output_tokens": 300})
    assert cc.tokens_since("codex", 0) == first + second
    with open(f, "a", encoding="utf-8") as fh:                  # the next turn, read from where it stopped
        fh.write(codex_line(26_000, 8_000, 450, ago=5))
    cc.scan("codex", pl._tokens_of)
    assert cc.tokens_since("codex", time.time() - 30) == pl._tokens_of({"input_tokens": 1_000, "output_tokens": 50})
    assert "a private note" not in repr(cc._state) and "/somewhere/private" not in repr(cc._state)
    assert cc.tokens_since("claude", 0) is None                 # each agent's logs are its own
    # and the split: Codex's 5-hour window, research brain's own tokens against Codex's on this computer
    pl.observe({"type": "turn.completed", "usage": {"input_tokens": 2_000, "output_tokens": 50},
                "rate_limits": {"primary": {"used_percent": 30.0, "window_minutes": 300, "resets_in_seconds": 3600}}}, "codex")
    rows = pl.status("codex")["windows"]
    assert rows, rows
    mine, outside = rows[0].get("rb_tokens"), rows[0].get("cc_tokens")
    assert outside == round(cc.tokens_since("codex", time.time() - 5 * 3600)) and mine == 2_050
    assert rows[0]["share"] == pytest.approx(rows[0]["used"] * mine / (mine + outside), abs=0.0002)
