"""An interactive page is written sooner and shows life at once (app/makefast.py, app/budget.py make_effort):

- a page is asked for at "low" at Fast and Standard depth ("medium" at Deep), a slide deck at "medium", and
  nothing else gets an effort of its own;
- the request for a page starts the Claude CLI with every lockdown flag it always had, plus that effort, and as
  one stateless call (no live session); an ordinary question is started as before;
- the stream says what is happening ("Planning the page") before the AI's first word;
- an agent that takes no effort level gets none, and no words it did not ask for;
- the sealed frame's policy still allows no network.

Run:  python -m pytest -q tests/test_page_speed.py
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

# a `claude` that notes how each of its processes was started and answers with one short page
FAKE_CLI = textwrap.dedent('''\
    #!{py}
    import json, os, sys
    if "--version" in sys.argv:
        print("9.9.9 (fake)"); sys.exit(0)
    with open(os.environ["FAKE_OUT"], "a") as f:
        f.write(json.dumps(sys.argv) + "\\n")
    def out(ev): print(json.dumps(ev), flush=True)
    def turn():
        out({{"type": "system", "subtype": "init", "tools": [], "mcp_servers": []}})
        out({{"type": "result", "subtype": "success", "result": "Here.\\n\\n```page\\n<!doctype html><html><body><h1>Hi</h1></body></html>\\n```"}})
    if "--input-format" in sys.argv:
        for line in sys.stdin:
            if '"user"' in line: turn()
    else:
        sys.stdin.read(); turn()
''')

# what every call of the Claude CLI without tools must carry (app/claude_cli.py ask_stream, app/chat_session.py)
LOCKDOWN_FLAGS = ("--strict-mcp-config", "--no-chrome", "--no-session-persistence", "--disable-slash-commands")
LOCKDOWN_VALUES = {"--tools": "", "--setting-sources": "", "--permission-mode": "dontAsk"}
DENIED = ("mcp__*", "mcp__claude-in-chrome__*", "mcp__Claude_in_Chrome__*", "mcp__Claude_Browser__*",
          "mcp__computer-use__*", "mcp__ide__*")
pytestmark = pytest.mark.skipif(os.name != "posix", reason="the fake CLI is started through its #! line")


def _sse(text):
    out = []
    for frame in text.split("\n\n"):
        ev, data = None, []
        for line in frame.split("\n"):
            if line.startswith("event:"):
                ev = line[6:].strip()
            elif line.startswith("data:"):
                data.append(line[5:].lstrip())
        if ev:
            out.append((ev, json.loads("\n".join(data))))
    return out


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
        r = c.post("/api/notes", json={"type": "paper", "title": "Heat in a duct", "summary": "Crank-Nicolson and SOR."})
        assert r.status_code == 201, r.text

        def calls():
            return [json.loads(x) for x in out.read_text(encoding="utf-8").splitlines()] if out.exists() else []
        yield srv, c, calls
    chat_session.close_all()


def _locked_down(argv):
    for flag in LOCKDOWN_FLAGS:
        assert flag in argv, flag
    for flag, value in LOCKDOWN_VALUES.items():
        assert argv[argv.index(flag) + 1] == value, flag
    i = argv.index("--disallowedTools")
    assert tuple(argv[i + 1:i + 1 + len(DENIED)]) == DENIED
    for bad in ("--dangerously-skip-permissions", "--allowedTools", "--mcp-config", "--add-dir", "--settings",
                "--continue", "--resume", "--plugin-dir", "--agents"):
        assert bad not in argv, bad


def test_a_page_is_asked_for_at_low_effort_with_the_same_lockdown(cli):
    from research_brain import claude_cli
    srv, c, calls = cli
    # the lists here are the ones the code passes: a change to either shows up in this test
    assert claude_cli.DYNAMIC_DENY == DENIED[1:] and claude_cli.NO_DYNAMIC == ["--no-chrome"]
    r = c.post("/api/chat/stream", json={"question": "Walk me through heat in a duct", "history": [],
                                         "thread": "library", "make": "page"})
    assert r.status_code == 200, r.text
    ev = _sse(r.text)
    names = [e for e, _ in ev]
    assert names[-1] == "done" and "```page" in ev[-1][1]["answer"]
    # said before the AI's first word
    assert ("status", {"text": "Planning the page…"}) in ev
    assert names.index("status") < names.index("done") and "delta" not in names[:names.index("status")]
    argv = calls()[-1]
    assert len(calls()) == 1
    _locked_down(argv)
    assert argv[argv.index("--effort") + 1] == "low"
    assert "--input-format" not in argv  # one stateless call: a live session keeps the effort it started with
    assert argv[argv.index("--model") + 1] == "opus"  # artifacts upgrade to the provider's flagship (Opus-equivalent) model

    # an ordinary question: the chat's effort (Standard: "medium"), the thread's live session, and no page status
    r = c.post("/api/chat/stream", json={"question": "What is this paper about?", "history": [], "thread": "library"})
    ev = _sse(r.text)
    assert ev[-1][0] == "done" and not [d for e, d in ev if e == "status"]
    argv = calls()[-1]
    _locked_down(argv)
    assert argv[argv.index("--effort") + 1] == "medium" and "--input-format" in argv


def test_a_page_keeps_the_model_the_user_chose(cli, monkeypatch):
    srv, c, calls = cli
    from research_brain import agents
    monkeypatch.setattr(agents, "model_for", lambda bid: "opus")
    r = c.post("/api/general/stream", json={"question": "Make an interactive page about the heat equation", "history": []})
    assert r.status_code == 200, r.text
    assert ("status", {"text": "Planning the page…"}) in _sse(r.text)
    argv = calls()[-1]
    _locked_down(argv)
    assert argv[argv.index("--model") + 1] == "opus" and argv[argv.index("--effort") + 1] == "low"


def test_only_a_page_at_standard_depth_gets_its_own_effort(tmp_path, monkeypatch):
    load_server(monkeypatch, tmp_path, RB_DATA_DIR=tmp_path / "data")
    from research_brain import budget, claude_cli, makefast
    assert budget.make_effort("page") == "low"
    for kind in ("chart", "diagram", "python", "", None, "nonsense"):
        assert budget.make_effort(kind) is None
    # a page stays at "low" at Fast and Standard and gets "medium" at Deep; a slide deck is "medium" at every depth
    assert budget.answer_effort() == "medium" and budget.make_effort("slides") == "medium"
    monkeypatch.setattr(budget, "answer_depth", lambda: "fast")
    assert budget.make_effort("page") == "low" and budget.make_effort("slides") == "medium" and budget.answer_effort() == "low"
    monkeypatch.setattr(budget, "answer_depth", lambda: "deep")
    assert budget.make_effort("page") == "medium" and budget.make_effort("slides") == "medium" and budget.answer_effort() == "medium"
    monkeypatch.setattr(budget, "answer_depth", lambda: "standard")
    for levels in budget.MAKE_EFFORTS.values():  # nothing is made at "high" or "xhigh" any more
        assert not set(levels.values()) & {"high", "xhigh", "max"}
    for levels in budget.MAKE_EFFORTS.values():  # only levels the CLI knows are ever passed
        assert set(levels.values()) <= set(claude_cli.EFFORTS) and set(levels) == set(budget.DEPTHS)

    class Plain:  # an agent with no effort level (most of them)
        takes_effort = False

    class Takes:
        takes_effort = True
    assert makefast.stream_kw("page", Plain()) == {"heavy": True, "status": "Planning the page…"} and makefast.stream_kw("page", None) == {}
    assert makefast.stream_kw("chart", Takes()) == {"heavy": True} and makefast.stream_kw(None, Takes()) == {}
    assert makefast.stream_kw("page", Takes()) == {"heavy": True, "effort": "low", "status": "Planning the page…"}


def test_the_sealed_frame_still_allows_no_network():
    from research_brain import pages_api
    csp = dict(p.strip().split(" ", 1) for p in pages_api.PAGE_CSP.split(";"))
    assert csp["default-src"] == "'none'" and csp["connect-src"] == "'none'"
    assert csp["img-src"] == "data: blob:" and csp["font-src"] == "data:" and csp["media-src"] == "data: blob:"
    assert csp["frame-src"] == "'none'" and csp["worker-src"] == "'none'" and csp["object-src"] == "'none'"
    assert csp["form-action"] == "'none'" and csp["base-uri"] == "'none'" and csp["sandbox"] == "allow-scripts"
    assert csp["script-src"] == "'unsafe-inline'" and csp["style-src"] == "'unsafe-inline'"  # inline only, no address
    assert "http" not in pages_api.PAGE_CSP and "*" not in pages_api.PAGE_CSP and "'self'" not in csp["script-src"]
