"""Asking the AI in the chat feels quick and says what is happening:

- an ordinary chat question is asked for at the effort of the chosen Answer depth (Fast: "low", Standard: "medium",
  Deep: "medium"), through the thread's live session and as one call, with every lockdown flag as before;
- when the model begins to think before it writes, the stream says so once (`status` with phase "thinking"), before
  the first word, and that note is nothing to anything that joins the pieces of an answer;
- a slide deck is asked for at "medium" (it is planned as a whole).

Run:  python -m pytest -q tests/test_chat_feel.py
"""
from __future__ import annotations

import json
import os
import sys
import textwrap
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
from rb_app import load_server  # noqa: E402
from test_page_speed import _locked_down, _sse  # noqa: E402

# a `claude` that notes how it was started, thinks (a thinking block with no text, as Claude Code sends it), then
# writes its answer in two pieces
FAKE_CLI = textwrap.dedent('''\
    #!{py}
    import json, os, sys
    if "--version" in sys.argv:
        print("9.9.9 (fake)"); sys.exit(0)
    with open(os.environ["FAKE_OUT"], "a") as f:
        f.write(json.dumps(sys.argv) + "\\n")
    def out(ev): print(json.dumps(ev), flush=True)
    def se(e): out({{"type": "stream_event", "event": e}})
    def turn():
        out({{"type": "system", "subtype": "init", "tools": [], "mcp_servers": []}})
        if not os.environ.get("FAKE_NO_THINKING"):
            se({{"type": "content_block_start", "index": 0, "content_block": {{"type": "thinking", "thinking": "", "signature": ""}}}})
            se({{"type": "content_block_delta", "index": 0, "delta": {{"type": "thinking_delta", "thinking": "", "estimated_tokens": 50}}}})
        se({{"type": "content_block_start", "index": 1, "content_block": {{"type": "text", "text": ""}}}})
        se({{"type": "content_block_delta", "index": 1, "delta": {{"type": "text_delta", "text": "It is "}}}})
        se({{"type": "content_block_delta", "index": 1, "delta": {{"type": "text_delta", "text": "17.4 kHz."}}}})
        out({{"type": "result", "subtype": "success", "result": "It is 17.4 kHz."}})
    if "--input-format" in sys.argv:
        for line in sys.stdin:
            if '"user"' in line: turn()
    else:
        sys.stdin.read(); turn()
''')
pytestmark = pytest.mark.skipif(os.name != "posix", reason="the fake CLI is started through its #! line")


@pytest.fixture()
def cli(tmp_path, monkeypatch):
    exe = tmp_path / "claude"
    exe.write_text(FAKE_CLI.format(py=sys.executable))
    exe.chmod(0o755)
    out = tmp_path / "argv.jsonl"
    srv = load_server(monkeypatch, tmp_path, fake_claude=False, RB_CLAUDE_BIN=str(exe), FAKE_OUT=str(out),
                      RB_DATA_DIR=tmp_path / "data", RB_MEMORY_WATCH="0", RB_WATCH="0", RB_AUTO_EXPORT="0",
                      RB_AGENT="claude", RB_LIVE_CHAT=None, RB_CLAUDE_MODEL=None)
    from fastapi.testclient import TestClient
    from research_brain import chat_session
    chat_session.close_all()
    with TestClient(srv.app) as c:
        r = c.post("/api/notes", json={"type": "paper", "title": "Breathing mode", "summary": "It oscillates at 17.4 kHz."})
        assert r.status_code == 201, r.text

        def calls():
            return [json.loads(x) for x in out.read_text(encoding="utf-8").splitlines()] if out.exists() else []
        yield srv, c, calls
    chat_session.close_all()


def _ask(c, url="/api/chat/stream", **more):
    r = c.post(url, json={"question": "What frequency was measured?", "history": [], **more})
    assert r.status_code == 200, r.text
    return _sse(r.text)


def _effort(argv):
    return argv[argv.index("--effort") + 1]


def test_the_stream_says_when_the_model_begins_to_think(cli):
    srv, c, calls = cli
    for kw in ({"thread": "library"}, {}):  # the thread's live session, and one call without a session
        ev = _ask(c, **kw)
        names = [e for e, _ in ev]
        assert names[-1] == "done" and ev[-1][1]["answer"] == "It is 17.4 kHz.", ev
        think = [i for i, (e, d) in enumerate(ev) if e == "status" and d == {"phase": "thinking"}]
        assert len(think) == 1 and think[0] < names.index("delta"), ev  # once, before the first word
        assert "".join(d["text"] for e, d in ev if e == "delta") == "It is 17.4 kHz."
        _locked_down(calls()[-1])
    assert "--input-format" in calls()[0] and "--input-format" not in calls()[-1]
    # General chat as well
    ev = _ask(c, "/api/general/stream")
    assert ("status", {"phase": "thinking"}) in ev and ev[-1][1]["answer"] == "It is 17.4 kHz."


def test_an_answer_without_thinking_says_nothing_of_it(cli, monkeypatch):
    srv, c, calls = cli
    monkeypatch.setenv("FAKE_NO_THINKING", "1")
    ev = _ask(c)
    assert not [d for e, d in ev if e == "status"] and ev[-1][1]["answer"] == "It is 17.4 kHz."


def test_the_thinking_note_is_an_empty_piece_to_everything_else(cli):
    from research_brain import claude_cli
    note = claude_cli.Phase("thinking")
    assert note == "" and not note and note.phase == "thinking" and isinstance(note, str)
    assert "".join(["a", note, "b"]) == "ab"
    # the parser only notes it; the text it returns is the answer's and nothing else
    state: dict = {"init": {}}
    line = json.dumps({"type": "stream_event", "event": {"type": "content_block_start", "content_block": {"type": "thinking"}}})
    assert claude_cli.parse_stream_line(line, state) == "" and state["phase"] == "thinking" and state["emitted"] == ""
    # without a heartbeat (a caller that joins the pieces) no note is passed on, and the answer is whole
    assert claude_cli.ask("What frequency?", "ctx") == "It is 17.4 kHz."
    assert [p for p in claude_cli.ask_stream("What frequency?", "ctx")] == ["It is ", "17.4 kHz."]
    got = list(claude_cli.ask_stream("What frequency?", "ctx", heartbeat=5.0))
    assert [p for p in got if p] == ["It is ", "17.4 kHz."] and [getattr(p, "phase", "") for p in got if not p] == ["thinking"]


def test_an_ordinary_question_runs_at_the_depth_chosen_and_stays_locked_down(cli):
    srv, c, calls = cli
    from research_brain import chat_session
    for depth, effort in (("fast", "low"), ("standard", "medium"), ("deep", "medium")):
        assert c.put("/api/ai-usage", json={"answer_depth": depth}).status_code == 200
        chat_session.close_all()  # (a live session keeps the effort it started with)
        for kw in ({"thread": "library"}, {}):
            _ask(c, **kw)
            argv = calls()[-1]
            _locked_down(argv)
            assert _effort(argv) == effort, (depth, kw)
            assert ("--input-format" in argv) == bool(kw)
    c.put("/api/ai-usage", json={"answer_depth": "standard"})


def test_slides_are_made_at_medium(cli):
    srv, c, calls = cli
    from research_brain import budget, makefast

    class Takes:
        takes_effort = True
    assert budget.answer_effort() == "medium"
    assert makefast.stream_kw("slides", Takes()) == {"heavy": True, "effort": "medium"}
    _ask(c, thread="library", make="slides")
    argv = calls()[-1]
    _locked_down(argv)
    assert _effort(argv) == "medium" and "--input-format" not in argv


def test_a_library_saved_with_the_old_depths_still_loads(cli):
    """Standard, Careful and Thorough (before December 2026) load as Standard, Standard and Deep."""
    srv, c, calls = cli
    from research_brain import budget, paths
    for old, now in (("standard", "standard"), ("careful", "standard"), ("thorough", "deep"), ("nonsense", "standard"),
                     ("", "standard"), (None, "standard")):
        paths.save_settings({"answer_depth": old})
        assert budget.answer_depth() == now, old
        r = c.get("/api/ai-usage")
        assert r.status_code == 200 and r.json()["answer_depth"] == now and r.json()["answer_depths"] == ["fast", "standard", "deep"]
    # a page that still sends an old name is understood, and the new name is what is kept
    r = c.put("/api/ai-usage", json={"answer_depth": "thorough"})
    assert r.status_code == 200 and r.json()["answer_depth"] == "deep" and paths.load_settings()["answer_depth"] == "deep"
    r = c.put("/api/ai-usage", json={"answer_depth": "careful"})
    assert r.status_code == 200 and r.json()["answer_depth"] == "standard"
    assert c.put("/api/ai-usage", json={"answer_depth": "xhigh"}).status_code == 400


def test_nothing_is_asked_for_at_high_effort_any_more(cli):
    from research_brain import budget
    assert budget.DEPTHS == {"fast": "low", "standard": "medium", "deep": "medium"} and budget.DEFAULT_DEPTH == "standard"
    every = set(budget.DEPTHS.values()) | {budget.DEEP_EFFORT, budget.MAKE_EFFORT}
    assert every == {"low", "medium"} and budget.MAKE_EFFORT == "medium"   # ("low": an ordinary answer at Fast only)


def test_deep_reads_more_of_the_library_than_standard(cli, monkeypatch):
    """Deep thinks as long as Standard: what it changes is how many passages a chat answer gets."""
    from research_brain import budget
    for level in budget.LEVELS:
        monkeypatch.setattr(budget, "level", lambda lv=level: lv)
        col = budget.LEVELS.index(level)
        for depth, want in (("fast", "chat_passages"), ("standard", "chat_passages"), ("deep", "make_passages")):
            monkeypatch.setattr(budget, "answer_depth", lambda d=depth: d)
            assert budget.get("chat_passages") == budget.TABLE[want][col], (level, depth)
            with budget.make_material("quick"):
                assert budget.get("chat_passages") == budget.TABLE[want][col]
            with budget.make_material("reading"):  # a make at the reading level already reads this much
                assert budget.get("chat_passages") == budget.TABLE["make_passages"][col]
            assert budget.get("paper_passages") == budget.TABLE["paper_passages"][col]  # nothing else moves
        monkeypatch.setattr(budget, "answer_depth", lambda: "deep")
        assert budget.get("chat_passages") > budget.TABLE["chat_passages"][col]


def test_research_deep_research_and_novelty_think_at_medium(cli, monkeypatch):
    srv, c, calls = cli
    from research_brain import agents, budget, claude_cli
    claude = agents.get("claude")

    class Plain:  # an agent with no effort level (most of them)
        takes_effort = False
    for depth in ("fast", "standard", "deep"):
        monkeypatch.setattr(budget, "answer_depth", lambda d=depth: d)
        for purpose in ("research", "deep research", "novelty check", "deep novelty check"):
            assert agents.answer_kw(claude, purpose) == {"effort": "medium"}, (depth, purpose)
            assert agents.answer_kw(Plain(), purpose) == {}
        # every other job of the app too, at every depth (the owner, 2026-12-15: "even the ai extension stuff
        # should be medium effort")
        assert agents.answer_kw(claude, "explain") == {"effort": "medium"} and agents.answer_kw(claude, "ask") == {"effort": "medium"}
    monkeypatch.setattr(budget, "answer_depth", lambda: "fast")
    # a novelty check and a deep research run through the real command line: "medium", every lockdown flag as before
    for purpose in ("novelty check", "deep research"):
        assert agents.ask_parts("Judge these papers.", "ctx", "sys", purpose=purpose) == "It is 17.4 kHz."
        argv = calls()[-1]
        _locked_down(argv)
        assert _effort(argv) == "medium", purpose

    # Research's agent run: "medium", and "low" with its Fast switch (which also picks the faster model)
    seen: list[dict] = []

    def run_agent(*a, **kw):
        seen.append(kw)
        yield {"type": "end", "reason": "done", "text": "Done.", "turns": 1, "tool_calls": 0}
    monkeypatch.setattr(claude_cli, "run_agent", run_agent)
    for fast, want in ((False, "medium"), (True, "low")):
        r = c.post("/api/research/stream", json={"question": "What frequency was measured?", "fast": fast})
        assert r.status_code == 200, r.text
        assert seen and seen[-1]["effort"] == want, (seen, r.text[-500:])


def test_a_conversation_goes_on_at_the_depth_chosen_since(cli):
    """A live session keeps the effort it started with, so changing Answer depth starts it again at the new one."""
    srv, c, calls = cli
    q = "What frequency was measured?"
    c.put("/api/ai-usage", json={"answer_depth": "fast"})
    _ask(c, thread="library")
    n = len(calls())
    assert _effort(calls()[-1]) == "low" and "--input-format" in calls()[-1]
    hist = [{"role": "user", "content": q}, {"role": "assistant", "content": "It is 17.4 kHz."}]
    _ask(c, thread="library", history=hist)
    assert len(calls()) == n  # the same session went on
    c.put("/api/ai-usage", json={"answer_depth": "standard"})
    _ask(c, thread="library", history=hist * 2)
    assert len(calls()) == n + 1 and _effort(calls()[-1]) == "medium" and "--input-format" in calls()[-1]
    _locked_down(calls()[-1])
