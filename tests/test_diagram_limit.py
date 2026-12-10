"""At most one diagram per answer (app/intent.py diagram_rule, app/formats.py limit_diagrams, app/server.py _routed and
_chat_out). Asked to "make" something (a figure, a summary, a table, slides), answers came back with a diagram per
section. The rule is said after the question, and the finished answer keeps only its first diagram when none was asked
for (none beside the format the user picked in the Make menu)."""
from __future__ import annotations

import pytest

from test_agents import FakeBackend, data_dir, server  # noqa: F401  (fixtures)

D = '```diagram\n{"nodes": [{"id": "a", "label": "Step %d"}, {"id": "b", "label": "Next"}], "edges": [{"from": "a", "to": "b"}]}\n```'
FLOW = '```mermaid\nflowchart TD\n  A["Raw"] --> B["Fit"]\n```'
PIE = '```mermaid\npie title "Share"\n  "A" : 40\n  "B" : 60\n```'
CHART = '```chart\n{"kind": "bar", "title": "Yield", "data": [{"k": "a", "v": 1}], "x": "k", "y": "v"}\n```'
# a canned answer with four diagram blocks (three ```diagram, one mermaid flowchart), a chart and a mermaid pie chart
FOUR = ("## Background\n\nIntro.\n\n" + D % 1 + "\n\n## Method\n\nHow it works.\n\n" + D % 2 + "\n\n" + CHART
        + "\n\n## Results\n\n" + FLOW + "\n\nThe share:\n\n" + PIE + "\n\n## Outlook\n\n" + D % 4 + "\n\nThe end.")


def _diagrams(text):
    return text.count("```diagram") + text.count("flowchart TD")


def test_extra_diagrams_beyond_the_first_are_dropped():
    from research_brain import formats
    out, dropped = formats.limit_diagrams(FOUR, 1)
    assert dropped == 3 and _diagrams(out) == 1
    assert "Step 1" in out and "Step 2" not in out and "Step 4" not in out and "flowchart" not in out
    # charts are not diagrams: the chart and the mermaid pie stay, and so does every word of the text
    assert "```chart" in out and "pie title" in out
    for words in ("## Background", "Intro.", "## Method", "How it works.", "## Results", "The share:", "## Outlook", "The end."):
        assert words in out
    assert "\n\n\n" not in out  # no gaps where the diagrams were


def test_no_limit_when_several_are_asked_for_and_slides_keep_their_figures():
    from research_brain import formats
    assert formats.limit_diagrams(FOUR, None) == (FOUR, 0)
    # a deck's figure slides point at the figures above it by number: dropping one would shift them
    deck = FOUR + '\n\n```slides\n{"title": "T", "slides": [{"layout": "figure", "figure": 3}]}\n```'
    assert formats.limit_diagrams(deck, 1) == (deck, 0)
    assert formats.limit_diagrams("No figures at all.", 1) == ("No figures at all.", 0)


def test_none_beside_a_picked_format_but_never_the_only_figure():
    from research_brain import formats
    out, dropped = formats.limit_diagrams(FOUR, 0, "chart")
    assert dropped == 4 and _diagrams(out) == 0 and "```chart" in out
    # picked a chart and the model drew a diagram instead: that one figure stays
    only = "Here:\n\n" + D % 1 + "\n\n" + D % 2
    out, dropped = formats.limit_diagrams(only, 0, "chart")
    assert dropped == 1 and "Step 1" in out and "Step 2" not in out


@pytest.mark.parametrize("q,kind,keep,says", [
    # "figure" of numbers is a chart: no diagram in it, and at most one survives
    ("make a figure of the ion current versus voltage", "chart", 1, "not a diagram"),
    ("make a summary of these papers", None, 1, "asked for a summary, not a diagram"),
    ("make a table comparing the three thrusters", None, 1, "asked for a table, not a diagram"),
    # slides asked for in words (Slides not picked): an ordinary answer, and no diagrams in it
    ("make slides on the breathing mode", "slides", 1, "not a diagram"),
    # asked for a diagram: one is drawn, nothing is dropped
    ("draw a diagram of the pipeline", "diagram", None, ""),
    ("draw two diagrams: one of the pipeline and one of the circuit", "diagram", None, ""),
    # asked to make something with no format named: at most one, and only when the structure needs it
    ("Make me a primer on sheath physics", None, 1, "at most ONE ```diagram"),
    ("Why does the breathing mode oscillate?", None, 1, ""),
])
def test_the_rule_for_representative_requests(q, kind, keep, says):
    from research_brain import intent
    found = intent.detect(q)
    assert (found or {}).get("kind") == kind
    note, k = intent.diagram_rule(q, found)
    assert k == keep
    assert (says in note) if says else note == ""
    assert "—" not in note and "–" not in note


def test_showing_and_layout_no_longer_ask_for_a_diagram():
    from research_brain import intent
    # "show" without a word boundary matched "showing": a figure showing numbers was a diagram request
    assert intent.diagrams_asked("make a figure showing the yields per catalyst") == "figure"
    assert intent.diagrams_asked("the layout of the room shows it") == ""
    assert intent.diagrams_asked("Show the lifecycle of the parasite") == "one"
    assert intent.diagrams_asked("draw diagrams of each stage") == "many"
    assert intent.diagrams_asked("explain it, no diagrams please") == ""


def _fake(server, answer, name="fake-diagrams"):
    srv, c = server
    from research_brain import agents
    fb = FakeBackend(name, script=[answer] * 8)
    fb.kind = "cli"
    agents.register(fb)
    c.put("/api/agents/active", json={"id": name})
    c.post("/api/notes", json={"type": "paper", "title": "Breathing mode", "abstract": "Oscillations near 20 kHz."})
    return c, fb


def test_the_chat_says_the_rule_and_drops_extra_diagrams(server, capsys):
    c, fb = _fake(server, FOUR)
    from research_brain import agents
    try:
        r = c.post("/api/chat", json={"question": "Make a summary of these papers", "history": []})
        assert r.status_code == 200
        after = fb.prompts[-1][0].split("QUESTION:")[-1]
        assert "asked for a summary, not a diagram" in after  # said right after the question
        answer = r.json()["answer"]
        assert _diagrams(answer) == 1 and "The end." in answer and "```chart" in answer
        assert "dropped 3 diagram block(s)" in capsys.readouterr().out  # logged
        assert "_diagrams" not in r.json()

        # picked Chart in the Make menu: none beside the chart
        r = c.post("/api/chat", json={"question": "the yields", "history": [], "make": "chart"})
        assert r.json().get("intent") == "chart" and _diagrams(r.json()["answer"]) == 0

        # asked for diagrams: every one stays
        r = c.post("/api/chat", json={"question": "Draw diagrams of each stage of the method", "history": []})
        assert _diagrams(r.json()["answer"]) == 4

        # the system instructions say it too (every answer, not only "make")
        system = fb.prompts[-1][0]
        assert "At most ONE diagram per answer" in system
    finally:
        agents.unregister("fake-diagrams")


def test_the_stream_drops_them_in_the_finished_answer(server):
    c, fb = _fake(server, FOUR, "fake-diagrams-stream")
    from research_brain import agents
    try:
        r = c.post("/api/chat/stream", json={"question": "Make a table comparing the thrusters", "history": []})
        assert r.status_code == 200
        import json
        done = [json.loads(line[6:]) for line in r.text.splitlines() if line.startswith("data: ") and '"answer"' in line][-1]
        assert _diagrams(done["answer"]) == 1
    finally:
        agents.unregister("fake-diagrams-stream")
