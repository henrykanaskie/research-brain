"""The harness helping weaker models (app/intent.py, app/formats.py promote_blocks, POST /api/blocks/polish):
the question says what to make and the turn's hint names the block (a template for small local models); blocks in
the wrong fence are relabelled by their shape; a figure is polished by an agent that can see a picture of it, through
the privacy check and the send log, and never by one that can't."""
from __future__ import annotations

import base64

import pytest

from test_agents import FakeBackend, data_dir, server  # noqa: F401  (fixtures)

# a 1x1 PNG
PNG = base64.b64encode(bytes.fromhex(
    "89504e470d0a1a0a0000000d4948445200000001000000010806000000"
    "1f15c4890000000d49444154789c6360000002000154a24f5d0000000049454e44ae426082")).decode()

CASES = [
    ("Plot specific impulse against discharge voltage for these points: 200 V 1450 s, 300 V 1780 s.", "chart"),
    ("Can you visualize how ion current density compares across Xe (4.1), Kr (3.2) and Ar (2.1)?", "chart"),
    ("Give me a histogram of these temperatures: 3.1, 3.4, 2.9, 3.8.", "chart"),
    ("Make a timeline of electric propulsion milestones: 1964 SERT-1, 1971 Meteor.", "chart"),
    ("Sketch the steps of my data reduction: raw spectra, dark subtraction, calibration.", "diagram"),
    ("Lay out the architecture of a digital twin: sensors, model, operator dashboard.", "diagram"),
    ("Map out a decision tree for choosing a propellant.", "diagram"),
    ("Build me a little tool where I can drag the electron temperature and watch the Debye length change.", "page"),
    ("Make an interactive explainer of the Debye sheath.", "page"),
    ("Turn the breathing mode results into a 5 slide deck for group meeting.", "slides"),
    ("Write Python to compute the Debye length for densities from 1e14 to 1e20 and plot it.", "python"),
    ("What is the Bohm criterion and why does it matter?", None),
    ("How does the breathing mode depend on the magnetic field?", None),
    ("Summarize the main limitations of PIC simulations.", None),
    ("Explain the architecture of a Hall thruster", None),
    ("How does it compare with Kr?", None),
    ("Answer in prose, don't make a chart: how big is the effect?", None),
    # the judge's misses (round 3): a protocol laid out visually is a diagram, an explorer with a toggle a page, a
    # test with a plot is Python (the plot comes with the analysis)
    ("Can you lay out our qPCR protocol visually: RNA extraction, DNase treatment, a quality check (if RIN is below 7 "
     "we redo the extraction), cDNA synthesis, qPCR in triplicate, then delta-delta-Ct analysis.", "diagram"),
    ("Here is monthly CO2 at Mauna Loa for three years: 410.2, 411.1, 412.0, 413.3. Build me a little explorer where I "
     "can toggle the seasonal cycle on and off and see the long-term trend and the growth rate.", "page"),
    ("Reaction times in ms, control: 412, 398, 441, 405; treatment: 371, 380, 362, 390. Is the difference "
     "significant? Run the right test, show me the result and a plot.", "python"),
    # requests without the usual verbs, and approval that isn't a new request
    ("Draft slides for my qualifying exam on plasma diagnostics.", "slides"),
    ("Bootstrap a 95% interval for the median of: 12, 15, 9, 22, 18, 14, 11.", "python"),
    ("I'd love to be able to drag a point and see the Bezier curve update.", "page"),
    ("Show the lifecycle of a malaria parasite between mosquito and human.", "diagram"),
    ("Thanks, that diagram is perfect.", None),
    ("That flowchart works, thanks.", None),
    ("Is the protocol in this paper reproducible?", None),
]


def test_two_formats_that_fit_about_equally_are_both_named():
    """A request a chart or a page could answer gets a hint naming both, so the model picks rather than being
    pushed into the wrong one."""
    from research_brain import intent
    q = "Visualize how these values change over time and let me adjust the smoothing window: 3, 5, 4, 6, 8, 7."
    d = intent.detect(q)
    assert d and d.get("alt") and {d["kind"], d["alt"]} == {"page", "chart"}, d
    rich, lite = intent.hint(q, "rich", d), intent.hint(q, "lite", d)
    assert "```page" in rich and "```chart" in rich
    assert "```page" in lite and "```chart" in lite and "Choose the one" in lite


@pytest.mark.parametrize("q,kind", CASES)
def test_the_question_says_what_to_make(q, kind):
    from research_brain import intent
    d = intent.detect(q)
    assert (d and d["kind"]) == kind, (q, d)


def test_the_hint_names_the_block_and_gives_small_models_a_template():
    from research_brain import intent
    q = "Make a chart of thrust by propellant: Xe 10, Kr 8"
    rich, lite = intent.hint(q, "rich"), intent.hint(q, "lite")
    assert "```chart" in rich and "template" not in rich.lower() and len(rich) < 400
    assert "FORMAT FOR THIS ANSWER" in lite and '"kind": "bar"' in lite and "Not a table" in lite
    assert intent.hint("What is a sheath?", "lite") == ""
    for t in (rich, lite):
        assert "—" not in t and "–" not in t


def test_blocks_in_the_wrong_fence_are_relabelled_by_their_shape():
    from research_brain import formats as F
    chart = '```json\n{"kind": "bar", "data": [{"a": 1}], "x": "a", "y": "a"}\n```'
    vega = '```vega-lite\n{"mark": "bar", "encoding": {}}\n```'
    diagram = '```mermaid\n{"nodes": [{"id": "a"}], "edges": []}\n```'
    slides = '```json\n{"title": "T", "slides": [{"title": "x"}]}\n```'
    config = '```json\n{"name": "config", "debug": true}\n```'
    html = '```html\n<html><body><script>x()</script></body></html>\n```'
    out = F.promote_blocks("\n".join([chart, vega, diagram, slides, config, html]))
    assert out.count("```chart") == 2 and "```diagram" in out and "```slides" in out
    assert '```json\n{"name": "config"' in out  # other JSON stays code
    assert "```html" in out  # a whole HTML document is a page only when a page was asked for
    assert "```page" in F.promote_blocks(html, "page")
    # a fence glued to bold markers (small models write "**```chart") is a fence again
    glued = 'Here:\n\n**```chart\n{"kind": "bar", "data": [{"a": 1}]}\n```**\n\nDone.'
    assert F.promote_blocks(glued) == 'Here:\n\n```chart\n{"kind": "bar", "data": [{"a": 1}]}\n```\n\nDone.'
    # the old case still holds: a small model's page spec in ```json
    assert "```page" in F.promote_blocks('```json\n{"title": "T", "params": [], "outputs": []}\n```')


def test_a_spec_written_with_no_fence_at_all_gets_its_fence():
    """A small model asked for a chart often answers with the JSON alone, or after a line of prose: it is drawn.
    JSON that isn't one of the app's blocks, JSON inside a code block, a cut-off object and a `{` in a sentence stay."""
    from research_brain import formats as F
    spec = '{"kind": "bar", "title": "Isp", "data": [{"name": "Hall", "value": 900}], "x": "name", "y": "value"}'
    assert F.promote_blocks(spec) == "```chart\n" + spec + "\n```"
    out = F.promote_blocks("Here is the chart:\n" + spec + "\nIt shows one bar.")
    assert "```chart\n" + spec + "\n```\nIt shows one bar." in out and out.startswith("Here is the chart:")
    deck = '{"title": "T",\n "slides": [{"layout": "title", "title": "A"}]}'
    assert F.promote_blocks(deck).startswith("```slides\n")
    for same in ('{"plain": 1}', "```python\nx = 1\n" + spec + "\n```", spec[:-20], "The set " + spec + " is it.",
                 "```chart\n" + spec + "\n```", spec + " and more"):
        assert F.promote_blocks(same) == same


def test_the_chat_sends_the_hint_with_the_question(server):
    srv, c = server
    from research_brain import agents
    fb = FakeBackend("fake-small", script=["```chart\n{\"kind\": \"bar\"}\n```"] * 3)
    fb.kind = "local-server"  # a model on this computer: the template
    agents.register(fb)
    try:
        c.put("/api/agents/active", json={"id": "fake-small"})
        c.post("/api/notes", json={"type": "paper", "title": "Breathing mode", "abstract": "Oscillations near 20 kHz."})
        r = c.post("/api/chat", json={"question": "Make a chart of the oscillation frequency by thruster: SPT 20, BHT 18",
                                      "history": []})
        assert r.status_code == 200 and r.json().get("intent") == "chart"
        prompt = fb.prompts[-1][0]
        q_at, hint_at = prompt.find("QUESTION: Make a chart"), prompt.find("FORMAT FOR THIS ANSWER")
        assert 0 <= q_at < hint_at  # right after the question
        c.post("/api/chat", json={"question": "Why does it oscillate?", "history": []})
        assert "FORMAT FOR THIS ANSWER" not in fb.prompts[-1][0]
    finally:
        agents.unregister("fake-small")


class SeeingBackend(FakeBackend):
    reads_images = True

    def ask_images(self, prompt, images, *, system="", timeout=300):
        self.prompts.append((prompt, system))
        self.images = images
        return self.script.pop(0)


POLISHED = '{"kind": "bar", "title": "Ion current by propellant", "data": [{"g": "Xe", "j": 4.1}], "x": "g", "y": "j"}'


def test_polish_shows_the_agent_its_figure_and_goes_through_the_privacy_log(server):
    srv, c = server
    from research_brain import agents
    see = SeeingBackend("fake-eyes", script=[f"Better:\n```chart\n{POLISHED}\n```"])
    blind = FakeBackend("fake-blind")
    agents.register(see); agents.register(blind)
    try:
        c.put("/api/agents/active", json={"id": "fake-eyes"})
        st = c.get("/api/blocks/polish").json()
        assert st["available"] and st["auto"] is False  # off until you turn it on (the button is always there)
        assert c.put("/api/blocks/polish", json={"auto": True}).json()["auto"] is True
        r = c.post("/api/blocks/polish", json={"lang": "chart", "src": '{"kind": "bar"}', "image": "data:image/png;base64," + PNG})
        assert r.status_code == 200 and r.json()["src"] == POLISHED
        prompt = see.prompts[-1][0]
        assert '{"kind": "bar"}' in prompt and "picture" in prompt and "never invent or drop data" in prompt
        assert "FEWER elements" in prompt and "unchanged" in prompt  # an editor's pass: clarity, not decoration
        assert see.images[0][0] == "image/png"
        log = c.get("/api/privacy/log?limit=5").json()["entries"]
        assert log[0]["purpose"] == "polish" and log[0]["agent"] == "fake-eyes"
        # the setting sticks
        assert c.put("/api/blocks/polish", json={"auto": False}).json()["auto"] is False
        # not a PNG, or nothing to polish: refused before anything is sent
        n = len(see.prompts)
        assert c.post("/api/blocks/polish", json={"lang": "chart", "src": "{}", "image": "aGVsbG8="}).status_code == 400
        assert c.post("/api/blocks/polish", json={"lang": "manim", "src": "<p>", "image": PNG}).status_code == 400
        assert len(see.prompts) == n
        # a page is polished too, since the owner asked for it (2026-12-15: "yes i want that review pass"): the AI
        # sees the picture the page drew of itself and is told to look at it as its designer, not to pare it down
        c.put("/api/agents/active", json={"id": "fake-eyes"})
        see.script.append("```page\n<!doctype html><html><body><h1>Better</h1></body></html>\n```")
        r = c.post("/api/blocks/polish", json={"lang": "page", "src": "<!doctype html><html><body><h1>First</h1></body></html>",
                                               "image": "data:image/png;base64," + PNG})
        assert r.status_code == 200 and r.json() == {"src": "<!doctype html><html><body><h1>Better</h1></body></html>", "lang": "page"}
        prompt = see.prompts[-1][0]
        assert "<h1>First</h1>" in prompt and "as it is drawn right now" in prompt and "overlapping, clipped" in prompt
        assert "Do not shrink it or cut features" in prompt and "FEWER elements" not in prompt
        # ...and to send its changes, not the page again (the owner, 2026-12-15: "why does the polish take so long
        # if it wouldn't in claude app"; writing a 30 KB page out again took 4.6 minutes). The app puts them in.
        assert "REPLY WITH EDITS, NOT THE PAGE" in prompt and "<<<<<<< FIND" in prompt and "UNCHANGED" in prompt
        page = "<!doctype html><html><body>\n<h1>First</h1>\n<p class=\"a\">one</p>   \n<p class=\"b\">two</p>\n</body></html>"
        see.script.append("Here you go:\n<<<<<<< FIND\n<h1>First</h1>\n=======\n<h1>Better</h1>\n<h2>And a subtitle</h2>\n>>>>>>> END\n"
                          "<<<<<<< FIND\n<p class=\"a\">one</p>\n<p class=\"b\">two</p>\n=======\n<p class=\"a\">ONE</p>\n<p class=\"b\">two</p>\n>>>>>>> END\n"  # (the page's first line ends in spaces the AI left off)
                          "<<<<<<< FIND\n<p class=\"zzz\">not in the page</p>\n=======\nx\n>>>>>>> END\n")
        r = c.post("/api/blocks/polish", json={"lang": "page", "src": page, "image": "data:image/png;base64," + PNG}).json()
        assert r == {"src": "<!doctype html><html><body>\n<h1>Better</h1>\n<h2>And a subtitle</h2>\n<p class=\"a\">ONE</p>\n<p class=\"b\">two</p>\n</body></html>",
                     "lang": "page", "edits": 2, "missed": 1}
        # nothing to fix, said in one word: nothing changes; edits that fit nowhere: nothing changes either
        see.script.append("UNCHANGED")
        assert c.post("/api/blocks/polish", json={"lang": "page", "src": page, "image": PNG}).json() == {"src": "", "lang": "page", "edits": 0, "missed": 0}
        see.script.append("<<<<<<< FIND\n<p>two</p>\n=======\nx\n>>>>>>> END")
        assert c.post("/api/blocks/polish", json={"lang": "page", "src": page, "image": PNG}).json() == {"src": "", "lang": "page", "edits": 0, "missed": 1}
        # an agent that can't see images: never asked, and the setting says so
        c.put("/api/agents/active", json={"id": "fake-blind"})
        assert c.get("/api/blocks/polish").json()["available"] is False
        assert c.post("/api/blocks/polish", json={"lang": "chart", "src": "{}", "image": PNG}).status_code == 409
        assert not blind.prompts

    finally:
        agents.unregister("fake-eyes"); agents.unregister("fake-blind")


@pytest.mark.parametrize("q,kind", [
    ("I measured rate constants at 298, 308, 318 and 328 K: k = 0.012, 0.027, 0.058, 0.118. I want to see it.", "chart"),
    ("Counts per class: a 140, b 22, c 31, d 9. I want to look at the breakdown.", "chart"),
    ("Show how our rig is wired: a laser feeds a fibre, a camera tracks, a DAQ board timestamps it all.", "diagram"),
    ("How is a transformer block put together? Draw it for me.", "diagram"),
    ("I want to understand the chain of command when a spill happens, who calls whom.", None),  # a question: the model decides whether a diagram helps
    ("I'd love something where they add the harmonics one at a time and watch the wave build up.", "page"),
    ("Make me something where I can switch groups on and off and compare them.", "page"),
    ("Give my students a thing where they slide the damping and watch resonance appear.", "page"),
    ("Could we have a little tool where you pick two isotopes and it tells you the ratio?", "page"),
    ("Can you knock together a quick 5-slide summary for the group?", "slides"),
    ("Turn this paper into a ten-minute talk.", "slides"),
    ("Do the cure rates 18/40 and 27/40 differ? Do the right test.", "python"),
])
def test_natural_phrasings_without_format_words(q, kind):
    """Requests typed without naming a format still route (the round-5 judge found 5 of 13 new phrasings missed)."""
    from research_brain import intent
    d = intent.detect(q)
    if kind is None:  # not forced: the model decides (a diagram only when it really helps)
        assert d is None or d["kind"] != "diagram", (q, d)
        return
    assert d and (d["kind"] == kind or d.get("alt") == kind), (q, d)


def test_slide_the_verb_is_not_slides():
    from research_brain import intent
    d = intent.detect("Give my students a thing where they slide the damping and watch resonance appear.")
    assert d and d["kind"] != "slides"


@pytest.mark.parametrize("q", [
    "Walk me through the steps of the extraction protocol.",
    "What is the mechanism behind breathing-mode oscillations?",
    "How does the analysis pipeline handle missing values?",
    "Explain the life cycle of the parasite.",
])
def test_a_diagram_is_not_forced_on_ordinary_questions(q):
    """Diagrams only when asked for (or picked in Make): ordinary questions about steps or mechanisms get prose."""
    from research_brain import intent
    d = intent.detect(q)
    assert not d or d["kind"] != "diagram", (q, d)


@pytest.mark.parametrize("q", ["Draw the extraction protocol as a flowchart.", "Diagram how the pipeline handles missing values.",
                               "Lay out the architecture of the rig."])
def test_a_diagram_asked_for_is_still_made(q):
    from research_brain import intent
    d = intent.detect(q)
    assert d and d["kind"] == "diagram", (q, d)


PNG1 = base64.b64encode(bytes.fromhex(
    "89504e470d0a1a0a0000000d4948445200000001000000010806000000"
    "1f15c4890000000d49444154789c6360000002000154a24f5d0000000049454e44ae426082")).decode()


def _done_answer(text):
    import json as _json
    for frame in text.split("\n\n"):
        if frame.startswith("event: done"):
            return _json.loads(frame.split("data:", 1)[1].strip())["answer"]
    raise AssertionError(text[-400:])


def test_web_search_with_another_agent_still_answers_and_says_why(server):
    """Web search runs through Claude Code's tools. Another agent still answers the question (with your images if it
    can see), says in one line that it didn't search the web, and never drops the images silently."""
    srv, c = server
    from research_brain import agents
    see = SeeingBackend("fake-eyes", script=["It is a bar chart of ion current."])
    blind = FakeBackend("fake-blind", script=["From the words alone: probably a plot."])
    agents.register(see); agents.register(blind)
    try:
        assert c.put("/api/privacy/settings", json={"web_search": True}).status_code == 200
        c.put("/api/agents/active", json={"id": "fake-eyes"})
        r = c.post("/api/general/stream", json={"question": "Where is this figure from?", "web": True,
                                                "images": [{"media_type": "image/png", "data": PNG1}]})
        assert r.status_code == 200, r.text
        a = _done_answer(r.text)
        assert a.startswith("*Fake fake-eyes has no web search of its own")
        assert "bar chart" in a and len(see.images) == 1  # the image went to the agent that can see
        c.put("/api/agents/active", json={"id": "fake-blind"})
        r = c.post("/api/general/stream", json={"question": "Where is this figure from?", "web": True,
                                                "images": [{"media_type": "image/png", "data": PNG1}]})
        assert r.status_code == 200, r.text
        a = _done_answer(r.text)
        assert "can't read images" in a and "1 image" in a and "probably a plot" in a  # still answered, said why
    finally:
        agents.unregister("fake-eyes"); agents.unregister("fake-blind")


def test_an_edit_lands_only_where_its_text_is_exactly_once():
    from research_brain import formats
    src = "a = 1\nb = 2\na = 1\nc = 3\n"
    one = "<<<<<<< FIND\nb = 2\n=======\nb = 20\n>>>>>>> END"
    assert formats.apply_edits(src, one) == ("a = 1\nb = 20\na = 1\nc = 3\n", 1, 1)
    twice = "<<<<<<< FIND\na = 1\n=======\na = 9\n>>>>>>> END"       # in the page twice: not guessed at
    assert formats.apply_edits(src, twice) == (src, 0, 1)
    # in order, each on the page as the one before left it; a replacement may be empty (a deletion)
    both = one + "\n" + "<<<<<<< FIND\nb = 20\na = 1\n=======\n>>>>>>> END"
    assert formats.apply_edits(src, both) == ("a = 1\n\nc = 3\n", 2, 2)
    assert formats.apply_edits(src, "no edits here") == (src, 0, 0) and formats.apply_edits(src, "") == (src, 0, 0)
    # special characters in a replacement are text, not a pattern
    assert formats.apply_edits("x = 1\n", "<<<<<<< FIND\nx = 1\n=======\nx = '\\1 \\g<0> $&'\n>>>>>>> END")[0] == "x = '\\1 \\g<0> $&'\n"
