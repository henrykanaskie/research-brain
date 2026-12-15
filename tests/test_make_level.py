"""A make reads as much as the request needs (app/intent.py make_level, app/makelevel.py):

- make_level: a table of requests and the level each gets, one or more per rule, the order of the rules, the
  light usage setting, small local models, and the mode bar;
- the route: quick sends what it always sent (no level line, the live session for an ordinary chart); reading
  sends make_passages and the source it draws on most whole, in one stateless call; research shows the Research
  run's steps, then makes it with RESEARCH NOTES; Stop while it gathers makes nothing; every level asks at the
  same effort; a page stays at its own effort;
- privacy: a private note that matches the request is never in any prompt at any level (title, id or text),
  and the private notes notice is still added.

Run:  python -m pytest -q tests/test_make_level.py
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
from rb_app import load_server  # noqa: E402
from test_privacy import FakeBackend, _sse, _use  # noqa: E402

CHART_ANSWER = "Here.\n\n```chart\n{\"type\": \"bar\", \"data\": [[\"a\", 1]]}\n```"
LAST_CHART = [{"role": "user", "content": "Plot the yields"}, {"role": "assistant", "content": CHART_ANSWER}]
LAST_TABLE = [{"role": "user", "content": "Tabulate it"},
              {"role": "assistant", "content": "| a | b |\n|---|---|\n| 1 | 2 |"}]

# (question, kind, scope, history, mode, tier, usage) -> (level, rule)
CASES = [
    # 1. quick: voice and images are below (keywords); a small local model; General with nothing attached
    ("Make an interactive page about the heat equation", "page", "library", None, "", "lite", "balanced", "quick", "small model"),
    ("Compare all my papers on plasma as slides", "slides", "library", None, "research", "lite", "thorough", "quick", "small model"),
    ("Make an interactive page about the heat equation", "page", "general", None, "", "rich", "balanced", "quick", "general"),
    ("Slides reviewing the literature on Hall thrusters", "slides", "general", None, "research", "rich", "balanced", "quick", "general"),
    # ...the request reuses the conversation's last block or table
    ("Turn this chart into a slide", "slides", "library", LAST_CHART, "", "rich", "balanced", "quick", "reuses"),
    ("Make it blue", "chart", "library", LAST_CHART, "research", "rich", "balanced", "quick", "reuses"),
    ("Add a slider to it", "page", "region", LAST_TABLE, "", "rich", "balanced", "quick", "reuses"),
    # ...the data is in the question
    ("Chart these yields: 12, 15, 19, 22 and 30", "chart", "library", None, "", "rich", "balanced", "quick", "data"),
    ("A page with sliders for 1.2, 3.4, 5.6 and 7.8 m/s", "page", "library", None, "research", "rich", "balanced", "quick", "data"),
    ("Slides for 2019, 2020, 2021 and 2022", "slides", "region", None, "", "rich", "balanced", "quick", "data"),
    # ...it says quick, rough, simple, just a, short
    ("A quick diagram of the pipeline", "diagram", "library", None, "", "rich", "balanced", "quick", "asked quick"),
    ("Just a rough interactive page of the duct", "page", "library", None, "", "rich", "balanced", "quick", "asked quick"),
    ("Make short slides on all my papers", "slides", "library", None, "research", "rich", "balanced", "quick", "asked quick"),
    ("A simple chart of the breathing mode", "chart", "region", None, "", "rich", "balanced", "quick", "asked quick"),
    # 2. research: the mode bar
    ("Make an interactive page about the heat equation", "page", "library", None, "research", "rich", "balanced", "research", "mode"),
    ("A chart of thrust against power", "chart", "region", None, "research", "rich", "balanced", "research", "mode"),
    ("A diagram of the pipeline", "diagram", "library", None, "novelty", "rich", "balanced", "research", "novelty"),
    ("Slides on the pipeline", "slides", "library", None, "deep", "rich", "balanced", "research", "deep"),
    # ...words that span the library, in library or region scope
    ("Make slides comparing all my papers on Hall thrusters", "slides", "library", None, "", "rich", "balanced", "research", "span"),
    ("A chart across my papers of the electron temperature", "chart", "library", None, "quick", "rich", "balanced", "research", "span"),
    ("An interactive page reviewing the literature on SOR", "page", "region", None, "", "rich", "balanced", "research", "span"),
    ("A detailed diagram of the state of the art in cathodes", "diagram", "region", None, "", "rich", "balanced", "research", "span"),
    ("Python that fits every one of the data sets in depth", "python", "library", None, "", "rich", "thorough", "research", "span"),
    # ...at usage level light: reading instead
    ("Make slides comparing all my papers on Hall thrusters", "slides", "library", None, "", "rich", "light", "reading", "light"),
    ("A chart of thrust against power", "chart", "region", None, "research", "rich", "light", "reading", "light"),
    # ...outside the library or a region (a paper chat, General with something attached): reading
    ("Compare the methods as slides", "slides", "paper", None, "research", "rich", "balanced", "reading", "scope"),
    ("A chart of thrust against power", "chart", "attached", None, "research", "rich", "balanced", "reading", "scope"),
    # 3. reading: a page and slides by default
    ("Make an interactive page about the heat equation", "page", "library", None, "", "rich", "balanced", "reading", "default"),
    ("Make slides on Hall thruster oscillations", "slides", "region", None, "quick", "rich", "balanced", "reading", "default"),
    ("Make an interactive page about the heat equation", "page", "attached", None, "", "rich", "balanced", "reading", "default"),
    # ...any kind whose request names a paper, a region or your own work
    ("A chart of the results in the Khakoo paper", "chart", "library", None, "", "rich", "balanced", "reading", "named"),
    ("A diagram of the setup in Smith et al", "diagram", "library", None, "", "rich", "balanced", "reading", "named"),
    ("A diagram of my project's pipeline", "diagram", "library", None, "", "rich", "balanced", "reading", "named"),
    ("Python to reproduce my thesis results", "python", "region", None, "", "rich", "balanced", "reading", "named"),
    ("A chart of the cathodes region", "chart", "library", None, "", "rich", "balanced", "reading", "named"),
    ("A chart of the breathing mode", "chart", "paper", None, "", "rich", "balanced", "reading", "named"),
    # 4. otherwise quick: a chart, a diagram, Python
    ("A chart of the breathing mode frequency against voltage", "chart", "library", None, "", "rich", "balanced", "quick", "default"),
    ("A diagram of how a Hall thruster works", "diagram", "region", None, "quick", "rich", "balanced", "quick", "default"),
    ("Python for a random walk", "python", "library", None, "", "rich", "thorough", "quick", "default"),
    # nothing made: always quick
    ("Compare all my papers on Hall thrusters", "", "library", None, "research", "rich", "balanced", "quick", "none"),
]


@pytest.mark.parametrize("q,kind,scope,hist,mode,tier,usage,level,rule", CASES)
def test_make_level_table(q, kind, scope, hist, mode, tier, usage, level, rule):
    from research_brain import intent
    assert intent.make_choice(q, kind, scope, hist, mode, tier, usage) == (level, rule)
    assert intent.make_level(q, kind, scope, hist, mode, tier, usage) == level


def test_rule_order_and_the_rest():
    from research_brain import intent
    span = "Make slides comparing all my papers on Hall thrusters"
    # quick wins over research and reading: voice, images
    assert intent.make_choice(span, "slides", voice=True) == ("quick", "voice")
    assert intent.make_choice(span, "slides", mode="research", images=2) == ("quick", "images")
    # research wins over reading (a page, which reads by default)
    assert intent.make_level("Interactive page reviewing my papers", "page", mode="research") == "research"
    # the library's own guess at a named paper is asked only when the words don't settle it
    asked = []
    assert intent.make_choice("A chart of thrust", "chart", named=lambda: asked.append(1) or True) == ("reading", "named")
    assert asked == [1]
    assert intent.make_choice("A chart of thrust", "chart", named=lambda: False) == ("quick", "default")
    assert intent.make_level("A quick chart of thrust", "chart", named=lambda: 1 / 0) == "quick"
    assert intent.make_level("A chart of thrust", "chart", named=lambda: 1 / 0) == "quick"  # a failed guess: quick
    # a slash name or an alias is a kind
    assert intent.make_level("Something", "/deck") == "reading" and intent.make_level("x", "py") == "quick"
    # the line above the answer: none for quick, plain words, no dashes, says "region" not "topic"
    assert intent.level_line("quick", "default", "page") == ""
    for level in ("reading", "research"):
        for rule in intent.WHY:
            line = intent.level_line(level, rule, "page")
            assert line and "\u2014" not in line and "\u2013" not in line and "topic" not in line.lower()
    assert intent.level_line("reading", "default", "page") == "Read more of your library first: An interactive page is built from your library."
    assert intent.level_line("research", "novelty", "slides").endswith("with no novelty check.")
    assert intent.level_line("research", "deep", "chart").endswith("with no deep research run.")


# ---------------------------------------------------------------- the route
PAPER_A = "\n".join(f"[[page {i}]]\nHall thruster breathing mode oscillation measurement {i}. The anode voltage was "
                    f"{200 + i} V and the discharge current oscillated at {15 + i} kHz." for i in range(1, 7))
PAPER_B = "[[page 1]]\nA heat duct solved with SOR and Crank-Nicolson.\n[[page 2]]\nThe grid was 40 by 40."
SECRET = "Unpublished breathing mode suppression trick: pulse the anode at 17 kHz with a square wave"


def _paper(srv, c, title, text, **more):
    r = c.post("/api/notes", json={"type": "paper", "title": title, **more})
    assert r.status_code == 201, r.text
    p = r.json()
    tp = srv.store.text_path(p["id"])
    tp.parent.mkdir(parents=True, exist_ok=True)
    tp.write_text(text, encoding="utf-8")
    return p


@pytest.fixture()
def lib(tmp_path, monkeypatch):
    srv = load_server(monkeypatch, tmp_path, fake_claude=False, RB_DATA_DIR=tmp_path / "data", RB_AGENT=None,
                      RB_MEMORY_WATCH="0", RB_WATCH="0", RB_LIVE_CHAT=None)
    from fastapi.testclient import TestClient
    with TestClient(srv.app) as c:
        a = _paper(srv, c, "Hall thruster breathing mode oscillations", PAPER_A, abstract="Breathing mode oscillations.")
        b = _paper(srv, c, "Heat in a duct", PAPER_B, abstract="SOR for a heat duct.")
        # a note of yours (private by default) and a private paper, both about the breathing mode
        idea = c.post("/api/notes", json={"type": "note", "title": "Breathing mode suppression trick",
                                          "body": SECRET}).json()
        hidden = _paper(srv, c, "My unpublished breathing mode draft", SECRET + " (draft)", private=True)
        yield srv, c, {"a": a, "b": b, "idea": idea, "hidden": hidden}


def _ask(c, q, url="/api/chat/stream", **more):
    r = c.post(url, json={"question": q, "history": [], "thread": "library", **more})
    assert r.status_code == 200, r.text
    ev = _sse(r.text)
    assert ev[-1][0] == "done", ev[-1]
    return ev


def _no_private(prompt, ids):
    for nid in (ids["idea"]["id"], ids["hidden"]["id"]):
        assert nid not in prompt
    assert "Breathing mode suppression trick" not in prompt and "My unpublished breathing mode draft" not in prompt
    assert SECRET[:30] not in prompt and "square wave" not in prompt


def test_quick_reading_and_research_send_what_they_should(lib):
    from research_brain import budget, private_notice
    srv, c, ids = lib
    fb = _use(srv, FakeBackend(script=[]))
    try:
        # quick: a chart that names nothing; no level, no whole paper, the chat's own number of passages
        fb.script = [CHART_ANSWER]
        ev = _ask(c, "A chart of the breathing mode frequency against voltage", make="chart")
        names = [e for e, _ in ev]
        assert "level" not in names and "step" not in names and "make_level" not in ev[-1][1]
        quick = fb.prompts[-1]
        assert "FULL TEXT of" not in quick and len(fb.prompts) == 1
        _no_private(quick, ids)

        # reading: a page (reads by default): the level line first, the paper it draws on most whole, one call
        fb.script = ["Here.\n\n```page\n<!doctype html><html><body><h1>Hi</h1></body></html>\n```"]
        ev = _ask(c, "Make an interactive page about the breathing mode oscillation measurement", make="page")
        names = [e for e, _ in ev]
        assert names[1] == "level" and ev[1][1]["level"] == "reading"
        assert ev[1][1]["line"].startswith("Read more of your library first")
        assert "step" not in names and len(fb.prompts) == 2
        p = fb.prompts[-1]
        assert f"FULL TEXT of [[{ids['a']['id']}]]" in p and "measurement 6" in p
        assert p.index("FULL TEXT of") < p.index("QUESTION:")
        assert p.count(f"FULL TEXT of [[{ids['a']['id']}]]") == 1  # once, whether the question named it or not
        assert ev[-1][1]["make_level"]["level"] == "reading"
        _no_private(p, ids)

        # research: the mode bar on Research. The Research run's steps come first, then the make with its notes
        fb.script = ['{"action": "search", "query": "breathing mode voltage"}',
                     '{"action": "answer", "text": "- The anode voltage was 203 V [[%s]] p. 3" }' % ids["a"]["id"],
                     CHART_ANSWER]
        ev = _ask(c, "A chart of the breathing mode frequency against voltage", make="chart", mode="research")
        names = [e for e, _ in ev]
        assert names[1] == "level" and ev[1][1]["level"] == "research"
        steps = [d for e, d in ev if e == "step"]
        assert steps and steps[0]["tool"] == "seed" and steps[-1]["id"] == "make"
        assert names.index("step") < names.index("done")
        assert "delta" not in names[:max(i for i, e in enumerate(names) if e == "step")]  # the notes are not shown
        make = fb.prompts[-1]
        assert "RESEARCH NOTES" in make and "203 V" in make and make.index("RESEARCH NOTES") < make.index("QUESTION:")
        assert f"FULL TEXT of [[{ids['a']['id']}]]" in make
        gathering = fb.prompts[-3:-1]
        assert all("gathering step" in g for g in gathering[:1])
        for g in fb.prompts[2:]:
            _no_private(g, ids)
        assert "make_level" in ev[-1][1] and ev[-1][1]["make_level"]["level"] == "research"
        assert ev[-1][1]["answer"].startswith("Here.")

        # the private notes notice still goes with a make that asks for your notes, at every level
        for mode, script in (("", [CHART_ANSWER]), ("research", ['{"action": "answer", "text": "- nothing"}', CHART_ANSWER])):
            fb.script = list(script)
            ev = _ask(c, "A chart from my notes on the breathing mode suppression", make="chart", mode=mode)
            p = fb.prompts[-1]
            assert private_notice.NOTICE_OWN in p or private_notice.NOTICE_MATCH in p
            assert ev[-1][1].get("withheld", {}).get("n", 0) >= 1
            rest = p
            for n in private_notice.NOTICES:
                rest = rest.replace(n, "")
            _no_private(rest.split("QUESTION:")[0], ids)
            assert SECRET[:30] not in rest
        # the send log names no private item
        log = c.get("/api/privacy/log").json()
        assert all(ids["idea"]["id"] not in e["items"] and ids["hidden"]["id"] not in e["items"] for e in log["entries"])
        assert budget.TABLE["make_passages"][1] > budget.TABLE["chat_passages"][1]
    finally:
        from research_brain import agents
        agents.unregister(fb.id)


def test_reading_asks_for_more_passages(lib, monkeypatch):
    srv, c, ids = lib
    fb = _use(srv, FakeBackend(script=[]))
    seen = []
    real = srv._chunk_index.search

    def search(query, k=8, **kw):
        seen.append(k)
        return real(query, k=k, **kw)
    monkeypatch.setattr(srv._chunk_index, "search", search)
    try:
        from research_brain import budget
        fb.script = [CHART_ANSWER]
        _ask(c, "A chart of the breathing mode frequency against voltage", make="chart")
        assert budget.get("chat_passages") in seen and budget.TABLE["make_passages"][1] not in seen
        seen.clear()
        fb.script = [CHART_ANSWER]
        _ask(c, "A chart of the voltages in the breathing mode paper", make="chart")
        assert budget.TABLE["make_passages"][1] in seen
        assert budget.get("chat_passages") == budget.TABLE["chat_passages"][1]  # only within the make
    finally:
        from research_brain import agents
        agents.unregister(fb.id)


def test_general_with_nothing_attached_is_quick_and_attached_reads(lib):
    srv, c, ids = lib
    fb = _use(srv, FakeBackend(script=[]))
    try:
        fb.script = ["```page\n<html></html>\n```"]
        ev = _ask(c, "Make an interactive page about the breathing mode", url="/api/general/stream", make="page")
        assert "level" not in [e for e, _ in ev]
        fb.script = ["```page\n<html></html>\n```"]
        ev = _ask(c, "Make an interactive page about the breathing mode oscillation measurement",
                  url="/api/general/stream", make="page", attach=[ids["a"]["id"]], mode="research")
        names = [e for e, _ in ev]
        assert names[1] == "level" and ev[1][1]["level"] == "reading" and "step" not in names
        _no_private(fb.prompts[-1], ids)
    finally:
        from research_brain import agents
        agents.unregister(fb.id)


def test_stop_while_gathering_makes_nothing(lib, monkeypatch):
    srv, c, ids = lib
    fb = _use(srv, FakeBackend(script=['{"action": "answer", "text": "- notes"}', CHART_ANSWER]))
    from research_brain import cancel
    calls = {"n": 0}

    def stopped():
        calls["n"] += 1
        return True
    try:
        monkeypatch.setattr(cancel, "cancelled", stopped)
        r = c.post("/api/chat/stream", json={"question": "A chart of thrust", "history": [], "make": "chart",
                                             "mode": "research"})
        names = [e for e, _ in _sse(r.text)]
        assert "done" not in names and calls["n"] >= 1
        assert len(fb.prompts) <= 1  # the make call never went
    finally:
        from research_brain import agents
        agents.unregister(fb.id)


# ---------------------------------------------------------------- the same effort at every level (the Claude CLI)
def test_every_level_asks_at_the_same_effort(tmp_path, monkeypatch):
    from test_page_speed import FAKE_CLI, _locked_down
    import os
    if os.name != "posix":
        pytest.skip("the fake CLI is started through its #! line")
    exe = tmp_path / "claude"
    exe.write_text(FAKE_CLI.format(py=sys.executable))
    exe.chmod(0o755)
    out = tmp_path / "argv.jsonl"
    srv = load_server(monkeypatch, tmp_path, fake_claude=False, RB_CLAUDE_BIN=str(exe), FAKE_OUT=str(out),
                      RB_DATA_DIR=tmp_path / "data", RB_MEMORY_WATCH="0", RB_WATCH="0", RB_AUTO_EXPORT="0",
                      RB_AGENT="claude", RB_LIVE_CHAT="0", RB_CLAUDE_MODEL=None)
    from fastapi.testclient import TestClient
    with TestClient(srv.app) as c:
        _paper(srv, c, "Hall thruster breathing mode oscillations", PAPER_A)

        def effort():
            argv = json.loads(out.read_text(encoding="utf-8").splitlines()[-1])
            _locked_down(argv)
            return argv[argv.index("--effort") + 1]
        _ask(c, "A chart of the breathing mode against voltage", make="chart")
        quick = effort()
        ev = _ask(c, "A chart of the voltages in the breathing mode paper", make="chart")
        assert ev[1][1]["level"] == "reading" and effort() == quick == "medium"  # everything made is (app/budget.py MAKE_EFFORT)
        ev = _ask(c, "Make an interactive page about the breathing mode", make="page")
        # a page too, since the owner's "creating anything in this app should not use the low level" (2026-12-15)
        assert ev[1][1]["level"] == "reading" and effort() == "medium"


def test_whole_texts_are_the_visible_sources_drawn_on_most():
    from research_brain import makelevel
    vis = {"p1": {"id": "p1", "type": "paper", "title": "One"}, "p2": {"id": "p2", "type": "paper", "title": "Two"},
           "n1": {"id": "n1", "type": "note", "title": "Mine"}, "q1": {"id": "q1", "type": "question", "title": "Q"}}
    passages = [{"id": "p2"}, {"id": "f1", "pdf": "p1"}, {"id": "p1"}, {"id": "n1"}, {"id": "secret"}, {"id": "q1"},
                {"id": "secret"}, {"id": "secret"}]
    # a fragment counts for its paper; a note of yours counts; anything the AI may not see never does
    assert makelevel.top_sources(passages, vis) == ["p1", "p2"]
    texts = {"p1": "A" * 50, "p2": "B" * 30}
    block, ids = makelevel.whole_block("ctx", passages, vis, texts.get, lambda n: "note text", cap=60)
    assert ids == ["p1"] and "FULL TEXT of [[p1]] One" in block and "B" * 30 not in block  # under the cap together
    block, ids = makelevel.whole_block("FULL TEXT of [[p1]] already", passages, vis, texts.get, lambda n: "", cap=999)
    assert ids == ["p2"]  # already whole: not again
    block, ids = makelevel.whole_block("", [{"id": "n1"}, {"id": "n1"}], vis, texts.get, lambda n: "my note text", cap=999)
    assert ids == ["n1"] and "my note text" in block and "the student's own note" in block
    assert makelevel.notes_block("") == "" and makelevel.notes_block("x " * 20, cap=10).endswith("[…]")
    assert "Do NOT write an interactive page" in makelevel.gather_note("page")
