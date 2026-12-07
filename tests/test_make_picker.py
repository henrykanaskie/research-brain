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
    from app import intent
    assert intent.make_kind(make) == kind


def test_the_choice_wins_over_the_question():
    from app import intent
    q = "Make a chart of the yields by catalyst"  # the question says chart, you picked a diagram
    assert intent.detect(q)["kind"] == "chart"
    d = intent.forced(q, "diagram")
    assert d["kind"] == "diagram" and d["alt"] is None and d["chosen"]
    assert intent.forced(q, "") is None and intent.forced(q, "nonsense") is None
    # a question that asks for nothing in particular gets the format too
    d = intent.forced("What did they find about the sheath?", "slides")
    assert d["kind"] == "slides"


def test_the_hint_says_the_user_chose_it_with_a_template_for_small_models():
    from app import intent
    q = "the breathing mode across thrusters"
    d = intent.forced(q, "chart")
    rich, lite = intent.hint(q, "rich", d), intent.hint(q, "lite", d)
    assert "chose" in rich and "```chart" in rich and "no other format" in rich
    assert "FORMAT FOR THIS ANSWER (the user chose it)" in lite and '"kind": "bar"' in lite  # the template
    for h in (rich, lite):
        assert "—" not in h and "–" not in h


def _fake(server, name="fake-small", kind="local-server"):
    srv, c = server
    from app import agents
    fb = FakeBackend(name, script=["Here is the answer in prose."] * 6)
    fb.kind = kind
    agents.register(fb)
    c.put("/api/agents/active", json={"id": name})
    c.post("/api/notes", json={"type": "paper", "title": "Breathing mode", "abstract": "Oscillations near 20 kHz."})
    return c, fb


def test_the_library_chat_sends_the_choice(server):
    c, fb = _fake(server)
    from app import agents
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
    from app import agents, formats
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
    from app import agents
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
    from app import chats
    assert chats._clean({"role": "user", "content": "q", "make": "chart"}).get("make") == "chart"
    assert "make" not in chats._clean({"role": "user", "content": "q", "make": "<script>"})


PAGE_YES = ["make an interactive page on sheath formation", "Can you build me an interactive explainer of the Child law?",
            "I want an interactive simulation of a plasma sheath", "make this interactive", "/page sheath formation",
            "Interactive demo of Debye shielding", "turn that chart into an interactive one",
            "give me a nice interactive 3D visualization of orbitals", "Build interactive plots of the yields"]
PAGE_NO = ["what makes a page interactive?", "not an interactive page, just a summary",
           "How do interactive simulations help students?", "summarize the paper on interactive learning tools",
           "make a chart of yields", "Why do interactive tool makers avoid sliders?", ""]


def test_asking_for_an_interactive_page_in_words_counts_as_picking_it():
    from app import intent
    for q in PAGE_YES:
        assert intent.page_asked(q), q
    for q in PAGE_NO:
        assert not intent.page_asked(q), q


def test_the_chat_reads_the_same_questions_as_the_server():
    """static/makepicker.js asked() carries the same pattern as app/intent.py page_asked(): the lists of nouns and
    verbs are the same text in both files."""
    import re
    from pathlib import Path
    root = Path(__file__).resolve().parent.parent
    js, py = (root / "static" / "makepicker.js").read_text(), (root / "app" / "intent.py").read_text()
    noun_js = re.search(r"const PAGE_NOUN = '\(\?:([^']+)\)s\?';", js).group(1)
    noun_py = "".join(re.findall(r'r"([^"]*)"', py[py.index("_PAGE_NOUN = "):py.index("_PAGE_WHAT = ")]))
    assert noun_py == "(?:" + noun_js + ")s?"
    verbs = "make|build|create|generate|give|show|want|need|like|love|design|write|draft|produce|prepare|code|turn|put|convert"
    assert verbs in js and verbs in py


def test_a_page_asked_for_in_words_gets_the_picked_hint():
    from app import server
    extra = {}
    out = server._routed("make an interactive page on sheath formation", "CONTEXT", extra)
    picked = {}
    assert out == server._routed("make an interactive page on sheath formation", "CONTEXT", picked, make="page")
    assert extra.get("intent") == "page" and out != "CONTEXT"
