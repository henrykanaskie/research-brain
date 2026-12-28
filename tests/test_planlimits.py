"""How much of the AI plan is left (app/planlimits.py): Claude Code's rate_limit_event (the real shape, recorded
from Claude Code 2.1.333) becomes the 5-hour and weekly windows; readings survive a restart, are marked stale,
and go once their window resets; consecutive readings bound research brain's part of them from above; an API key's cost is
spend; an agent that reports nothing gets an estimate from the plan you picked; local models have no limit.
The buffer holds back AI requests near the end of a window (409 usage_buffer, before a stream starts too) until
you choose to keep going, which lasts until that window resets; a window that is used up is never asked about."""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
from rb_app import load_server  # noqa: E402

RESET5 = time.time() + 3 * 3600
RESET7 = time.time() + 4 * 86400


def rate_event(five: float, seven: float = 0.1, sid: str = "s1", r5: float = RESET5, r7: float = RESET7,
               status: str = "allowed") -> dict:
    """Claude Code's event, as it comes (session limits with a subscription)."""
    return {"type": "rate_limit_event", "rate_limit_info": {
        "status": status, "resetsAt": int(r5), "rateLimitType": "five_hour", "overageStatus": "rejected",
        "overageDisabledReason": "org_level_disabled", "isUsingOverage": False,
        "unifiedWindows": {"five_hour": {"utilization": five, "resetsAt": int(r5), "status": status},
                           "seven_day": {"utilization": seven, "resetsAt": int(r7), "status": "allowed"}}},
        "uuid": "e8dd7ff5-b971-4eee-8e3c-b16721c63b5d", "session_id": sid}


def result_event(tokens: int, sid: str = "s1", cost: float = 0.015) -> dict:
    return {"type": "result", "subtype": "success", "is_error": False, "session_id": sid, "total_cost_usd": cost,
            "usage": {"input_tokens": tokens, "cache_read_input_tokens": 0, "cache_creation_input_tokens": 0,
                      "output_tokens": 0}}


@pytest.fixture()
def pl(tmp_path, monkeypatch):
    monkeypatch.setenv("RB_DATA_DIR", str(tmp_path / "data"))
    from research_brain import planlimits
    planlimits.reset_for_tests()
    yield planlimits
    planlimits.reset_for_tests()


def test_claude_code_readings_become_windows_that_persist_go_stale_and_expire(pl):
    # what Claude Code printed, line by line, through the same parser every Claude call uses
    from research_brain import claude_cli
    claude_cli.parse_stream_line(json.dumps(rate_event(0.12)), {})
    st = pl.status("claude")
    w = {x["window"]: x for x in st["windows"]}
    assert w["five_hour"]["used"] == 0.12 and w["seven_day"]["used"] == 0.1
    assert w["five_hour"]["label"] == "5-hour session" and w["seven_day"]["label"] == "Weekly"
    assert w["five_hour"]["kind"] == "reported" and w["five_hour"]["source"] == "reported by Claude Code"
    assert w["five_hour"]["resets_at"] == int(RESET5) and not w["five_hour"]["stale"]
    # a restart: read back from the data folder
    pl.reset_for_tests()
    assert {x["window"] for x in pl.status("claude")["windows"]} == {"five_hour", "seven_day"}
    # an old reading is marked with its time
    pl._load()["snapshots"]["claude"]["five_hour"]["as_of"] = time.time() - 3600
    assert {x["window"]: x for x in pl.status("claude")["windows"]}["five_hour"]["stale"]
    # once a window resets, its reading says nothing more
    pl.observe(rate_event(0.5, r5=time.time() - 5), "claude")
    assert [x["window"] for x in pl.status("claude")["windows"]] == ["seven_day"]
    # not JSON, other events, odd values: ignored, never raised
    for junk in ("nope", json.dumps({"type": "rate_limit_event", "rate_limit_info": "x"}),
                 json.dumps({"type": "rate_limit_event", "rate_limit_info": {"unifiedWindows": {"five_hour": {"utilization": "?"}}}})):
        claude_cli.parse_stream_line(junk, {})


def test_a_reset_window_asks_a_pollable_agent_for_a_new_reading(pl, monkeypatch):
    """Outside the tests, a window that has reset starts a fresh reading in the background."""
    asked = []
    monkeypatch.setattr(pl, "_pollable", lambda provider: True)
    monkeypatch.setattr(pl, "refresh_async", lambda provider, force=False: asked.append((provider, force)))
    pl.observe(rate_event(0.5, r5=time.time() - 5), "claude")
    monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)
    assert [x["window"] for x in pl.status("claude")["windows"]] == ["seven_day"]
    assert asked == [("claude", True)]


def test_consecutive_readings_bound_research_brains_part_from_above(pl):
    for i, u in enumerate((0.10, 0.12, 0.14, 0.16)):
        pl.observe(rate_event(u, sid=f"r{i}"), "claude")
        pl.observe(result_event(10_000, sid=f"r{i}"), "claude")
    w = {x["window"]: x for x in pl.status("claude")["windows"]}["five_hour"]
    # 30,000 tokens while the session rose 6% as read (under 7% in truth): at least 4,286 tokens are 1%
    assert w["tokens_per_pct"] == 4286
    # its 40,000 tokens are 8% of the session in truth: "at most about 9.3%", never under the truth, never "about"
    assert w["share_max"] == pytest.approx(0.0933, abs=0.001) and w["share_max"] >= 0.08
    assert "share" not in w and w["rb_tokens"] == 40_000
    assert pl.status("claude")["spend"] is None  # a subscription: nothing paid per request


def test_an_api_key_shows_spend_and_local_models_have_no_limit(pl):
    pl.observe(result_event(500, sid="api1", cost=0.25), "claude")  # no rate_limit_event: an API key
    pl.observe(result_event(500, sid="api2", cost=0.5), "claude")
    st = pl.status("claude")
    assert st["windows"] == [] and st["spend"] == {"today": 0.75, "week": 0.75, "estimate": False}
    assert pl.status("ollama")["local"] and "No limit" in pl.status("ollama")["note"]
    pl.gate("ollama")  # never held back


def test_spend_today_starts_at_local_midnight_not_24_hours_ago(pl, monkeypatch):
    """A server left running from Thursday into Friday: "today" is Friday from its midnight on this computer (it
    was the last 24 hours, so on Friday morning the title still said Thursday's spend)."""
    import datetime as dt
    import types
    clock = [dt.datetime(2026, 12, 3, 22, 30).timestamp()]  # Thursday 10:30 pm, local time
    monkeypatch.setattr(pl, "time", types.SimpleNamespace(time=lambda: clock[0]))
    pl.observe(result_event(500, sid="thu", cost=0.25), "claude")
    assert pl.status("claude")["spend"] == {"today": 0.25, "week": 0.25, "estimate": False}
    clock[0] = dt.datetime(2026, 12, 4, 0, 5).timestamp()  # Friday 12:05 am: the same process, a new day
    assert pl.status("claude")["spend"] == {"today": 0.0, "week": 0.25, "estimate": False}
    pl.observe(result_event(500, sid="fri", cost=0.5), "claude")
    clock[0] = dt.datetime(2026, 12, 4, 9, 0).timestamp()
    assert pl.status("claude")["spend"] == {"today": 0.5, "week": 0.75, "estimate": False}


def test_codex_rate_limits_are_read_when_present(pl):
    pl.observe({"type": "token_count", "info": {"total_token_usage": {"input_tokens": 10}},
                "rate_limits": {"primary": {"used_percent": 45.0, "window_minutes": 300, "resets_in_seconds": 3600},
                                "secondary": {"used_percent": 12.5, "window_minutes": 10080, "resets_in_seconds": 86400}}}, "codex")
    w = {x["window"]: x for x in pl.status("codex")["windows"]}
    assert w["five_hour"]["used"] == 0.45 and w["seven_day"]["used"] == 0.125
    assert w["five_hour"]["source"] == "reported by Codex"
    pl.observe({"type": "turn.completed", "usage": {"input_tokens": 1}}, "codex")  # tolerated


def test_an_agent_that_reports_nothing_gets_an_estimate_from_your_plan(pl, monkeypatch):
    assert pl.status("copilot")["windows"] == [] and "doesn't report" in pl.status("copilot")["note"]
    pl.save_settings(provider="copilot", plan="pro")  # 300 requests a month
    monkeypatch.setattr(pl, "_agent_rows", lambda provider, since: (50_000.0, 279))
    w = pl.status("copilot")["windows"][0]
    assert w["window"] == "month" and w["kind"] == "estimate" and w["used"] == 0.93 and "estimate" in w["source"]
    assert "elsewhere" in pl.status("copilot")["note"]
    info = pl.check("copilot")
    assert info["kind"] == "estimate" and "about 93%" in info["message"]
    # your own limit wins over the plan's
    pl.save_settings(provider="copilot", limits={"unit": "tokens", "five_hour": 100_000})
    w = pl.status("copilot")["windows"][0]
    assert w["window"] == "five_hour" and w["used"] == 0.5
    with pytest.raises(ValueError):
        pl.save_settings(provider="copilot", plan="nonsense")
    with pytest.raises(ValueError):
        pl.save_settings(buffer=0.9)


def test_the_buffer_asks_once_per_window_until_it_resets(pl):
    pl.observe(rate_event(0.85), "claude")
    assert pl.check("claude") is None  # 85%: under the default 90%
    pl.observe(rate_event(0.91, sid="b"), "claude")
    info = pl.check("claude")
    assert info["code"] == "usage_buffer" and info["window"] == "five_hour" and not info["reached"]
    assert "91% of your Claude 5-hour session" in info["message"]
    with pytest.raises(pl.UsageBufferError):
        pl.gate("claude")
    pl.acknowledge("claude", "five_hour", info["resets_at"])
    assert pl.check("claude") is None
    pl.gate("claude")
    # the next session (another reset time) asks again
    pl.observe(rate_event(0.95, sid="c", r5=RESET5 + 5 * 3600), "claude")
    assert pl.check("claude")["window"] == "five_hour"
    # off: never asks
    pl.save_settings(buffer=0)
    assert pl.check("claude") is None
    # used up: says so, whatever the buffer, and keeps going isn't offered
    pl.observe(rate_event(1.0, sid="d", status="rejected"), "claude")
    info = pl.check("claude")
    assert info["reached"] and "limit is reached" in info["message"]


def test_guard_send_holds_back_any_agent(pl, monkeypatch):
    from research_brain import agents
    from research_brain.agents.base import Backend

    class B(Backend):
        id, name = "claude", "Claude"

    pl.observe(rate_event(0.97), "claude")
    with pytest.raises(pl.UsageBufferError):
        agents.guard_send(B(), "chat", "hello")


@pytest.fixture()
def server(tmp_path, monkeypatch):
    srv = load_server(monkeypatch, tmp_path, fake_claude=True, RB_DATA_DIR=tmp_path / "data", RB_MEMORY_WATCH="0",
                      RB_WATCH="0", RB_AUTO_EXPORT="0", RB_AGENT="claude", RB_FAKE_STREAM_DELAY="0")
    from fastapi.testclient import TestClient
    from research_brain import planlimits
    planlimits.reset_for_tests()
    with TestClient(srv.app) as c:
        yield c, planlimits
    planlimits.reset_for_tests()


def test_api_409_before_a_stream_starts_then_keep_going(server):
    c, pl = server
    c.post("/api/notes", json={"type": "note", "title": "Hall thrusters", "body": "Breathing mode."})
    assert c.post("/api/chat/stream", json={"question": "hi", "history": []}).status_code == 200
    pl.observe(rate_event(0.93), "claude")
    r = c.post("/api/chat/stream", json={"question": "hi", "history": []})
    assert r.status_code == 409
    body = r.json()
    assert body["code"] == "usage_buffer" and body["provider"] == "claude" and body["window"] == "five_hour"
    assert body["used"] == 0.93 and body["resets_at"] == int(RESET5) and "93%" in body["detail"]
    # a plain (non-streaming) AI request is held back the same way, through the agents layer
    r = c.post("/api/blocks/repair", json={"lang": "chart", "src": "{}", "error": "x"})
    assert r.status_code == 409 and r.json()["code"] == "usage_buffer"
    # the overview the meter shows
    ov = c.get("/api/plan-usage").json()
    assert ov["active"] == "claude" and ov["agents"][0]["windows"][0]["used"] == 0.93
    assert ov["settings"]["buffer"] == 0.1
    # keep going: it goes through until the window resets
    assert c.post("/api/plan-usage/continue", json={"provider": "claude", "window": "five_hour", "resets_at": body["resets_at"]}).json() == {"ok": True}
    assert c.post("/api/chat/stream", json={"question": "hi", "history": []}).status_code == 200
    assert c.post("/api/plan-usage/continue", json={"provider": "claude", "window": "../x"}).status_code == 400
    # settings: the buffer, a plan, validation
    assert c.put("/api/plan-usage/settings", json={"buffer": 0.2}).json()["settings"]["buffer"] == 0.2
    assert c.put("/api/plan-usage/settings", json={"buffer": 2}).status_code == 400
    out = c.put("/api/plan-usage/settings", json={"provider": "claude", "plan": "max5"}).json()
    assert out["agents"][0]["plan"] == "max5"


def test_antigravity_usage_output_parsing_and_refresh(pl, monkeypatch):
    from research_brain import agents
    from research_brain.agents import antigravity

    raw = (
        "\r⠋ Fetching usage...\r⠙ Fetching usage...\rQuota:\n"
        "Gemini Models          Weekly Limit Remaining     68%   2099-12-17 09:30 PST\n"
        "Gemini Models          Five Hour Limit Remaining  98%   2099-12-11 13:54 PST\n"
        "Claude and GPT models  Weekly Limit Remaining     100%  \n"
        "Claude and GPT models  Five Hour Limit Remaining  100%  \n"
    )
    rows = antigravity.parse_usage_output(raw)
    by_win = {r["window"]: r for r in rows}
    assert set(by_win) == {"gemini_seven_day", "gemini_five_hour", "claude_gpt_seven_day", "claude_gpt_five_hour"}
    assert by_win["gemini_seven_day"]["used"] == 0.32
    assert by_win["gemini_five_hour"]["used"] == 0.02
    assert by_win["gemini_seven_day"]["resets_at"] is not None
    assert by_win["claude_gpt_five_hour"]["used"] == 0.0
    assert by_win["claude_gpt_five_hour"]["resets_at"] is None

    # Non-TTY piped TSV format with ISO-8601 UTC timestamps
    tsv = (
        "Gemini Models\tWeekly Limit Remaining\t67%\t2099-12-17T17:30:05Z\n"
        "Gemini Models\tFive Hour Limit Remaining\t93%\t2099-12-11T21:54:19Z\n"
        "Claude and GPT models\tWeekly Limit Remaining\t100%\t\n"
        "Claude and GPT models\tFive Hour Limit Remaining\t100%\t\n"
    )
    tsv_rows = {r["window"]: r for r in antigravity.parse_usage_output(tsv)}
    assert tsv_rows["gemini_seven_day"]["used"] == 0.33
    assert tsv_rows["gemini_five_hour"]["used"] == 0.07
    assert tsv_rows["gemini_five_hour"]["resets_at"] is not None
    assert tsv_rows["claude_gpt_seven_day"]["used"] == 0.0

    backend = agents.get("antigravity")
    monkeypatch.setattr(backend, "poll_usage", lambda: rows)
    assert pl.refresh("antigravity", force=True) is True
    st = pl.status("antigravity")
    assert st["refreshable"] is True
    wins = {w["window"]: w for w in st["windows"]}
    assert wins["gemini_five_hour"]["label"] == "Gemini · 5-hour"
    assert wins["gemini_five_hour"]["used"] == 0.02
    assert wins["gemini_seven_day"]["used"] == 0.32
    assert wins["claude_gpt_seven_day"]["label"] == "Claude & GPT · Weekly"


def test_offline_asks_no_service_about_the_plan_or_the_sign_in(pl, monkeypatch):
    """With Offline on, neither `agy usage` nor `agy models` is started (both ask Google); with it off, both are."""
    from research_brain import agents
    b = agents.get("antigravity")
    ran = []

    def run_process(cmd, **kw):
        ran.append(cmd[1])
        return 0, "gemini-x\tGemini X\n" if cmd[1] == "models" else "Gemini Models\tWeekly Limit Remaining\t67%\t\n", ""
    monkeypatch.setattr(b, "find", lambda: "/usr/local/bin/agy")
    monkeypatch.setitem(type(b).signed_in.__globals__, "run_process", run_process)
    monkeypatch.setenv("RB_OFFLINE", "1")
    assert pl.refresh("antigravity", force=True) is False
    pl.refresh_async("antigravity", force=True)
    signed, note = b.signed_in("/usr/local/bin/agy")
    assert ran == [] and signed is None and "Offline is on" in note
    monkeypatch.setenv("RB_OFFLINE", "0")
    assert pl.refresh("antigravity", force=True) is True
    assert b.signed_in("/usr/local/bin/agy") == (True, "")
    assert ran == ["usage", "models"]


def test_generic_cli_usage_events_for_opencode(pl):
    pl.observe({
        "type": "step_finish",
        "part": {"tokens": {"input": 800, "output": 200}, "cost": 0.0042},
    }, "opencode")
    assert pl._rb_tokens_since("opencode", 0) == 1000.0
    st = pl.status("opencode")
    assert st["spend"] and st["spend"]["today"] == pytest.approx(0.0042, abs=1e-5)
