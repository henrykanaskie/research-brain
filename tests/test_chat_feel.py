"""Asking the AI in the chat feels quick and says what is happening:

- an ordinary chat question is asked for at the effort of the chosen Answer depth (Standard: "low", Careful: "high",
  Thorough: "xhigh"), through the thread's live session and as one call, with every lockdown flag as before;
- when the model begins to think before it writes, the stream says so once (`status` with phase "thinking"), before
  the first word, and that note is nothing to anything that joins the pieces of an answer;
- a slide deck keeps the effort it had before (it is planned as a whole).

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
    from app import chat_session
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
    from app import claude_cli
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
    from app import chat_session
    for depth, effort in (("standard", "low"), ("careful", "high"), ("thorough", "xhigh")):
        assert c.put("/api/ai-usage", json={"answer_depth": depth}).status_code == 200
        chat_session.close_all()  # (a live session keeps the effort it started with)
        for kw in ({"thread": "library"}, {}):
            _ask(c, **kw)
            argv = calls()[-1]
            _locked_down(argv)
            assert _effort(argv) == effort, (depth, kw)
            assert ("--input-format" in argv) == bool(kw)
    c.put("/api/ai-usage", json={"answer_depth": "standard"})


def test_slides_keep_their_effort(cli):
    srv, c, calls = cli
    from app import budget, makefast

    class Takes:
        takes_effort = True
    assert budget.answer_effort() == "low"
    assert makefast.stream_kw("slides", Takes()) == {"effort": "high", "status": ""}
    _ask(c, thread="library", make="slides")
    argv = calls()[-1]
    _locked_down(argv)
    assert _effort(argv) == "high" and "--input-format" not in argv
