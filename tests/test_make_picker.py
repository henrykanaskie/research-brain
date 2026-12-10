"""The composer's Make picker (static/makepicker.js) on the server: the format you picked goes with the question as
`make` (ChatIn, GeneralIn), wins over what app/intent.py reads from the question, gets the strongest hint (a filled
template for local models), and comes back as the answer's intent so static/harness.js can offer it if the answer
is prose. Kept with the saved conversation (app/chats.py)."""
from __future__ import annotations

import pytest

from test_agents import FakeBackend, data_dir, server  # noqa: F401  (fixtures)


@pytest.mark.parametrize("make,kind", [("chart", "chart"), ("/chart", "chart"), ("Plot", "chart"), ("diagram", "diagram"),
                                       ("page", "page"), ("interactive", "page"), ("slides", "slides"), ("deck", "slides"),
                                       ("python", "python"), ("py", "python"), ("", ""), ("answer", ""), (None, ""),
                                       ("rm -rf", "")])
def test_the_picked_name_is_one_of_the_formats(make, kind):
    from research_brain import intent
    assert intent.make_kind(make) == kind


def test_the_choice_wins_over_the_question():
    from research_brain import intent
    q = "Make a chart of the yields by catalyst"  # the question says chart, you picked a diagram
    assert intent.detect(q)["kind"] == "chart"
    d = intent.forced(q, "diagram")
    assert d["kind"] == "diagram" and d["alt"] is None and d["chosen"]
    assert intent.forced(q, "") is None and intent.forced(q, "nonsense") is None
    # a question that asks for nothing in particular gets the format too
    d = intent.forced("What did they find about the sheath?", "slides")
    assert d["kind"] == "slides"


def test_the_hint_says_the_user_chose_it_with_a_template_for_small_models():
    from research_brain import intent
    q = "the breathing mode across thrusters"
    d = intent.forced(q, "chart")
    rich, lite = intent.hint(q, "rich", d), intent.hint(q, "lite", d)
    assert "chose" in rich and "```chart" in rich and "no other format" in rich
    assert "FORMAT FOR THIS ANSWER (the user chose it)" in lite and '"kind": "bar"' in lite  # the template
    for h in (rich, lite):
        assert "—" not in h and "–" not in h


def _fake(server, name="fake-small", kind="local-server"):
    srv, c = server
    from research_brain import agents
    fb = FakeBackend(name, script=["Here is the answer in prose."] * 6)
    fb.kind = kind
    agents.register(fb)
    c.put("/api/agents/active", json={"id": name})
    c.post("/api/notes", json={"type": "paper", "title": "Breathing mode", "abstract": "Oscillations near 20 kHz."})
    return c, fb


def test_the_library_chat_sends_the_choice(server):
    c, fb = _fake(server)
    from research_brain import agents
    try:
        r = c.post("/api/chat", json={"question": "What did they measure?", "history": [], "make": "chart"})
        assert r.status_code == 200 and r.json().get("intent") == "chart"  # harness.js offers "Make a chart"
        prompt = fb.prompts[-1][0]
        q_at, hint_at = prompt.find("QUESTION: What did they measure?"), prompt.find("FORMAT FOR THIS ANSWER (the user chose it)")
        assert 0 <= q_at < hint_at
        # the question says chart, the choice says diagram: the choice wins
        r = c.post("/api/chat", json={"question": "Make a chart of the frequencies", "history": [], "make": "diagram"})
        assert r.json().get("intent") == "diagram" and "```diagram" in fb.prompts[-1][0].split("QUESTION:")[-1]
        # Answer (nothing picked) is the old behaviour
        c.post("/api/chat", json={"question": "Why does it oscillate?", "history": []})
        assert "FORMAT FOR THIS ANSWER" not in fb.prompts[-1][0]
    finally:
        agents.unregister("fake-small")


def test_a_rich_model_gets_the_short_instruction(server, monkeypatch):
    c, fb = _fake(server, "fake-rich", kind="cli")
    from research_brain import agents, formats
    monkeypatch.setattr(formats, "tier_for", lambda agent: "rich")
    try:
        r = c.post("/api/chat", json={"question": "Tell me about the sheath", "history": [], "make": "python"})
        assert r.json().get("intent") == "python"
        tail = fb.prompts[-1][0].split("QUESTION:")[-1]
        assert "The user chose Python code they can run for this answer in the app" in tail
    finally:
        agents.unregister("fake-rich")


def test_general_chat_and_the_stream_send_it_too(server):
    c, fb = _fake(server)
    from research_brain import agents
    try:
        r = c.post("/api/general/stream", json={"question": "How do Hall thrusters work?", "history": [], "make": "page"})
        assert r.status_code == 200
        assert "FORMAT FOR THIS ANSWER (the user chose it): an interactive page" in fb.prompts[-1][0]
        assert '"intent": "page"' in r.text
        r = c.post("/api/chat/stream", json={"question": "Summarise the library", "history": [], "make": "slides"})
        assert r.status_code == 200
        assert "an interactive page" not in fb.prompts[-1][0].split("QUESTION:")[-1]
        assert "FORMAT FOR THIS ANSWER (the user chose it): slides" in fb.prompts[-1][0]
    finally:
        agents.unregister("fake-small")


def test_the_choice_is_kept_with_the_conversation():
    from research_brain import chats
    assert chats._clean({"role": "user", "content": "q", "make": "chart"}).get("make") == "chart"
    assert "make" not in chats._clean({"role": "user", "content": "q", "make": "<script>"})


ASKED = {
    "page": ["make an interactive page on sheath formation", "Can you build me an interactive explainer of the Child law?",
             "make this interactive", "/page sheath", "turn that chart into an interactive one",
             "Make an interactive chart of the yields", "I want an interactive simulation of a plasma sheath"],
    "chart": ["make a chart of the yields by year", "Plot thrust against power for these papers",
              "can you draw me a bar chart comparing the three methods?", "I'd like a plot of efficiency vs voltage",
              "show this as a chart", "A histogram of the publication years", "/chart yields",
              "Here are the numbers. Could you graph them?"],
    "diagram": ["draw a diagram of the pipeline", "make me a flowchart of the protocol",
                "I want a schematic of the apparatus", "show the method as a diagram", "/diagram x"],
    "slides": ["make slides for my talk on sheaths", "create a presentation about the breathing mode",
               "turn this into a slide", "I need a deck for group meeting", "build me a 5 slide deck on X",
               "make me some slides", "/slides x"],
    "python": ["write a python script to fit these data", "write code to bootstrap the interval",
               "fit this with a power law in python", "give me python code for the FFT", "/python fft",
               "plot the yields in python"],
}
# talking about a format is not asking for one
NOT_ASKED = ["the chart in Fig. 2 is wrong", "I'm giving a presentation on sheaths next week, what should I focus on?",
             "how do I make a chart in matplotlib?", "what makes a page interactive?", "no slides, just a summary",
             "don't make a chart", "summarize the paper", "What does the diagram in the paper show?",
             "I like the chart you made", "the slides from last week were too long", "explain how python handles floats",
             "thanks, that diagram is perfect", "is the plot in section 3 a histogram?",
             "they show a diagram of the thruster in the intro", "Why do interactive tool makers avoid sliders?",
             "can you explain the plot twist", "my talk has 12 slides, is that too many?", "show me the chart again",
             "make the chart bigger", "not an interactive page, just a summary", "", "x" * 700 + " make a chart of it"]


def test_asking_outright_for_a_format_counts_as_picking_it_and_talking_about_one_does_not():
    from research_brain import intent
    for kind, qs in ASKED.items():
        for q in qs:
            assert intent.asked(q) == kind, (kind, q)
    for q in NOT_ASKED:
        assert intent.asked(q) == "", q


def test_a_format_asked_for_in_words_gets_the_picked_hint():
    from research_brain import server
    for kind, q in (("page", "make an interactive page on sheath formation"), ("chart", "make a chart of the yields by year"),
                    ("diagram", "draw a diagram of the pipeline"), ("slides", "make slides for my talk on sheaths"),
                    ("python", "write a python script to fit these data")):
        extra, picked = {}, {}
        out = server._routed(q, "CONTEXT", extra)
        assert out == server._routed(q, "CONTEXT", picked, make=kind), q
        assert extra.get("intent") == kind and out != "CONTEXT", q
    extra = {}
    server._routed("I'm giving a presentation on sheaths next week, what should I focus on?", "CONTEXT", extra)
    assert extra.get("intent") != "slides"
