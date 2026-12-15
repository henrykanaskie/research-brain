"""Answers through research brain are not a worse version of the same model (scripts/eval_quality.py measures it):
the base prompt doesn't ask for clipped answers; a plain question isn't buried under the drawing rules and the whole
library list, which go only with a turn that makes something or is about the library; a question about one paper
gets that paper whole; chat answers run at the effort the user chose (Answer depth); and none of it lets a private
item through. Fake agents and a fake CLI only."""
from __future__ import annotations

import json
import sys

import pytest

from test_privacy import FakeBackend, _library, _sse, _use, server  # noqa: F401  (server: the fixture)
from test_security import FAKE_CLI


def _general(c, q, **more):
    r = c.post("/api/general/stream", json={"question": q, "history": [], "web": False, **more})
    assert r.status_code == 200, r.text
    ev = _sse(r.text)
    assert ev[-1][0] == "done", ev[-1]
    return ev[-1][1]


RULES = "MORE THINGS THE APP CAN MAKE"


def _many_papers(c, n=40):
    for i in range(n):
        assert c.post("/api/notes", json={"type": "paper", "title": f"Emission spectroscopy of discharge number {i}",
                                          "abstract": "Line ratios."}).status_code == 201


def test_the_base_prompt_asks_for_depth_not_brevity(server):  # noqa: F811
    srv, _ = server
    low = srv.SYSTEM.lower()
    assert "concise" not in low and "as thorough as the question needs" in low
    assert "latex" in low and "(p. n)" in low  # research brain's own: math and page citations stay
    for name in ("GENERAL_INSTRUCTION", "CHAT_INSTRUCTION", "TOPIC_CHAT_INSTRUCTION", "PAPER_CHAT_INSTRUCTION",
                 "GENERAL_WEB_INSTRUCTION"):
        assert "concise" not in getattr(srv, name).lower(), name


def test_a_plain_question_gets_no_drawing_rules_and_a_short_library_list(server):  # noqa: F811
    srv, c = server
    _many_papers(c)
    fb = _use(srv, FakeBackend(script=["An answer."] * 6))
    try:
        _general(c, "Why is the sky blue?")
        p = fb.prompts[-1]
        assert RULES not in p and "```diagram" not in p and "```chart" not in p
        assert "can draw charts, diagrams" in p  # a figure is still a request away
        assert "THE STUDENT'S LIBRARY (40 papers" in p and "more; ask for one by title" in p  # compact
        assert len(p) < 6000, len(p)
        # asked for a figure: the rules come along
        _general(c, "Make a chart of the line intensities 3, 5, 8 and 13 against time")
        assert RULES in fb.prompts[-1] and "```chart" in fb.prompts[-1]
        # picked in the Make menu
        _general(c, "The measurement methods", make="diagram")
        assert RULES in fb.prompts[-1]
        # a follow-up on the figure the last answer drew
        hist = [{"role": "user", "content": "Draw the pipeline"},
                {"role": "assistant", "content": "```diagram\n{\"nodes\": []}\n```"}]
        r = c.post("/api/general/stream", json={"question": "now the horizontal version of it", "history": hist})
        assert r.status_code == 200 and RULES in fb.prompts[-1]
        # about the library: the whole list
        _general(c, "Which of my papers discuss emission spectroscopy?")
        p = fb.prompts[-1]
        assert "THE STUDENT'S LIBRARY (40 papers" in p and "more; ask for one by title" not in p
    finally:
        from research_brain import agents
        agents.unregister(fb.id)


def test_a_question_about_one_paper_gets_it_whole_and_private_ones_never(server):  # noqa: F811
    srv, c = server
    paper, idea, secret = _library(c)
    srv.store.text_path(paper["id"]).write_text("[[page 1]]\n" + "The breathing mode is an ionisation cycle. " * 60
                                                + "\n[[page 7]]\nPAGE-SEVEN-MARKER the end.", encoding="utf-8")
    srv.store.text_path(secret["id"]).write_text("[[page 1]]\n" + "Pulsing suppresses it. " * 60 + "SECRET-MARKER",
                                                 encoding="utf-8")
    fb = _use(srv, FakeBackend(script=["An answer."] * 6))
    try:
        d = _general(c, "What does the Hall thruster oscillations paper say about the breathing mode?")
        p = fb.prompts[-1]
        assert f"FULL TEXT of [[{paper['id']}]]" in p and "PAGE-SEVEN-MARKER" in p
        assert d["sources"][0]["id"] == paper["id"]
        # a follow-up about it keeps it (named in the question before)
        r = c.post("/api/general/stream", json={"question": "And what about page 7?", "history": [
            {"role": "user", "content": "What does the Hall thruster oscillations paper say?"},
            {"role": "assistant", "content": "It says ..."}]})
        assert r.status_code == 200 and "PAGE-SEVEN-MARKER" in fb.prompts[-1]
        # a private paper named: none of its text, in any chat
        _general(c, "What does My unpublished draft say about pulsing?")
        assert "SECRET-MARKER" not in fb.prompts[-1]
        r = c.post("/api/chat/stream", json={"question": "What does My unpublished draft say about pulsing?",
                                             "history": []})
        assert r.status_code == 200 and "SECRET-MARKER" not in fb.prompts[-1]
        for e in c.get("/api/privacy/log").json()["entries"]:
            assert secret["id"] not in e["items"] and not e["private_items"]
    finally:
        from research_brain import agents
        agents.unregister(fb.id)


def test_a_region_chat_sends_the_overview_only_for_a_question_about_the_group(server):  # noqa: F811
    srv, c = server
    paper, _, _ = _library(c)
    t = c.post("/api/topics", json={"name": "Thrusters"}).json()
    slug = t.get("slug") or t.get("topic", {}).get("slug")
    assert c.post(f"/api/topics/{slug}/notes", json={"ids": [paper["id"]]}).status_code in (200, 201)
    fb = _use(srv, FakeBackend(script=["An answer."] * 4))
    try:
        c.post("/api/chat/stream", json={"question": "Why is a cross section an area?", "history": [], "topics": [slug]})
        assert "PAPERS IN SCOPE (" not in fb.prompts[-1]
        c.post("/api/chat/stream", json={"question": "Compare the papers in this region", "history": [], "topics": [slug]})
        assert "PAPERS IN SCOPE (" in fb.prompts[-1]
    finally:
        from research_brain import agents
        agents.unregister(fb.id)


def test_wants_formats():
    from research_brain import intent
    assert not intent.wants_formats("what is the difference between forbidden and optically forbidden")
    assert not intent.wants_formats("why are they so accurate?")
    assert intent.wants_formats("draw the CRM pipeline")
    assert intent.wants_formats("put the methods in a table")
    assert intent.wants_formats("anything", make="chart")
    last = [{"role": "assistant", "content": "```diagram\n{}\n```"}]
    assert intent.wants_formats("make it horizontal", history=last)
    assert not intent.wants_formats("why are they so accurate?", history=last)


# ---------------------------------------------------------------- effort: what the CLI is started with
@pytest.fixture()
def fake_cli(tmp_path, monkeypatch):
    exe = tmp_path / "claude"
    exe.write_text(FAKE_CLI.format(py=sys.executable))
    exe.chmod(0o755)
    out = tmp_path / "argv.json"
    monkeypatch.setenv("RB_CLAUDE_BIN", str(exe))
    monkeypatch.delenv("RB_FAKE_CLAUDE", raising=False)
    monkeypatch.setenv("FAKE_OUT", str(out))
    from research_brain import claude_cli
    monkeypatch.setattr(claude_cli, "_stream_strict_ok", None)
    return lambda: json.loads(out.read_text(encoding="utf-8"))["argv"]


def _locked_down(argv):
    """The effort is the only thing a depth changes: the command line keeps every lockdown flag."""
    assert argv[argv.index("--tools") + 1] == "" and "--allowedTools" not in argv
    assert "--strict-mcp-config" in argv and argv[argv.index("--disallowedTools") + 1] == "mcp__*"
    assert argv[argv.index("--permission-mode") + 1] == "dontAsk" and argv[argv.index("--setting-sources") + 1] == ""
    assert "--no-session-persistence" in argv and "--disable-slash-commands" in argv


def _effort(argv):
    return argv[argv.index("--effort") + 1] if "--effort" in argv else None


def test_chat_answers_run_at_the_chosen_depth(server, fake_cli, monkeypatch):  # noqa: F811
    srv, c = server
    from research_brain import agents, budget, claude_cli
    agents.set_active("claude")
    _general(c, "Why is the sky blue?")
    # Standard, the default: thinks a little before answering (app/budget.py DEPTHS)
    assert _effort(fake_cli()) == "medium"
    _locked_down(fake_cli())
    r = c.put("/api/ai-usage", json={"answer_depth": "fast"})  # answers at once unless the question needs more
    assert r.status_code == 200 and r.json()["answer_depth"] == "fast"
    _general(c, "Why is the sky blue?")
    assert _effort(fake_cli()) == "low"
    _locked_down(fake_cli())
    r = c.put("/api/ai-usage", json={"answer_depth": "deep"})  # the same effort, more of the library read
    assert r.status_code == 200 and r.json()["answer_depth"] == "deep"
    _general(c, "Why is the sky blue?")
    assert _effort(fake_cli()) == "medium"
    _locked_down(fake_cli())
    assert c.put("/api/ai-usage", json={"answer_depth": "max"}).status_code == 400
    # every other job of the app runs at "medium" (the owner, 2026-12-15: "even the ai extension stuff should be
    # medium effort"); the CLI called with no level (only the app's own plumbing does) keeps its default; an unknown
    # level is never passed on
    assert claude_cli.ask("q", "ctx") == "hello" and _effort(fake_cli()) is None
    assert claude_cli.effort_flags("ultra") == [] and claude_cli.effort_flags("low") == ["--effort", "low"]
    assert agents.answer_kw(agents.get("claude"), "explain") == {"effort": "medium"}
    assert agents.answer_kw(agents.get("claude"), "find papers") == {"effort": "medium"}
    c.put("/api/ai-usage", json={"answer_depth": "standard"})
    assert budget.answer_effort() == "medium"
    assert budget.DEPTHS == {"fast": "low", "standard": "medium", "deep": "medium"}


def test_a_follow_up_on_an_answer_built_on_one_paper_gets_that_paper(server):  # noqa: F811
    srv, c = server
    paper, _, secret = _library(c)
    srv.store.text_path(paper["id"]).write_text("[[page 1]]\n" + "The breathing mode is an ionisation cycle. " * 60
                                                + "\n[[page 6]]\nFIG-SIX-MARKER pressure dependence.", encoding="utf-8")
    fb = _use(srv, FakeBackend(script=["An answer."] * 4))
    try:
        cited = f"It oscillates [[{paper['id']}]] p. 1, and the front moves [[{paper['id']}]] p. 6."
        hist = [{"role": "user", "content": "I have three drawbacks on my slide. Anything else?"},
                {"role": "assistant", "content": cited}]
        r = c.post("/api/general/stream", json={"question": "What would be a good figure for this slide?",
                                                "history": hist})
        assert r.status_code == 200 and "FIG-SIX-MARKER" in fb.prompts[-1]
        # an unknown id doesn't count, and a private paper cited most is never pulled in (the shareable one is)
        srv.store.text_path(secret["id"]).write_text("[[page 1]]\n" + "Pulsing. " * 60 + "SECRET-MARKER",
                                                     encoding="utf-8")
        r = c.post("/api/general/stream", json={"question": "And a figure for it?", "history": [
            hist[0], {"role": "assistant", "content": f"See [[{paper['id']}]] and [[other-paper]] [[other-paper]]."}]})
        assert r.status_code == 200 and "FIG-SIX-MARKER" in fb.prompts[-1]
        private = [hist[0], {"role": "assistant", "content": f"See [[{secret['id']}]] and [[{secret['id']}]]."}]
        c.post("/api/general/stream", json={"question": "What would be a good figure for this slide?", "history": private})
        assert "SECRET-MARKER" not in fb.prompts[-1] and "FULL TEXT of" not in fb.prompts[-1]
    finally:
        from research_brain import agents
        agents.unregister(fb.id)
