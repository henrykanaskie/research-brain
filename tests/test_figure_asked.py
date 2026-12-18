"""A figure asked for in the user's own words is made as a figure, with as much in it as they ask for.

The owner, 2026-12-17: "my figures, while okay, have become really boring and overly simplistic. It's impossible to
ask for an intricate figure". Their request, "can you make this into a really intricate figure", named no diagram,
chart or apparatus, so app/intent.py read nothing from it: the answer had no brief for the drawing. Their next
message, "not quite what i was looking for i wanted a very illustrative example of the sphere...", was answered in
words. And the Make menu had no Figure."""
from __future__ import annotations

import pytest

from research_brain import formats, intent

DREW = [{"role": "user", "content": "i don't understand this radius and sphere stuff"},
        {"role": "assistant", "content": "The sphere.\n\n```svg\n<svg xmlns=\"http://www.w3.org/2000/svg\"/>\n```"}]
INTRICATE = "can you make this into a really intricate figure"
AGAIN = ("hmm not quite what i was looking for i wanted a very illustrative example of the sphere breaking up the "
         "hard part and the easy part")


@pytest.mark.parametrize("q", [INTRICATE, "draw me a picture of the R-matrix sphere",
                               "I'd like an illustration of the drift tube", "please make a detailed drawing of it"])
def test_a_figure_asked_for_by_name_is_a_figure(q):
    d = intent.detect(q)
    assert d and d["kind"] == "diagram", (q, d)
    h = intent.hint(q, "rich", d)
    assert "The user wants a figure" in h and formats.SVG_CRAFT in h


@pytest.mark.parametrize("q", ["what would be a good figure or two for this drawbacks slide?",
                               "Figure 3 in the paper shows the DCS. Why is it peaked forward",
                               "ok so give me the 4 slides and speaker notes and what the figures should be",
                               "what does the figure show?"])
def test_a_figure_talked_about_is_not_one_asked_for(q):
    assert intent.detect(q) is None, q


def test_a_figure_of_numbers_is_still_a_chart():
    assert intent.detect("make a figure of yield versus temperature: 1, 2, 3, 4")["kind"] == "chart"


def test_the_detail_asked_for_goes_with_the_request():
    assert formats.FIGURE_INTRICATE in intent.hint(INTRICATE)
    plain = intent.hint("draw me a picture of the electron gun")
    assert plain and formats.FIGURE_INTRICATE not in plain
    # picked in the Make menu, the words still say how much
    assert formats.FIGURE_INTRICATE in intent.hint("an intricate one of the sphere", "rich",
                                                   intent.forced("an intricate one of the sphere", "figure"))


def test_a_figure_that_was_not_what_was_wanted_is_drawn_again():
    d = intent.figure_again(AGAIN, DREW)
    assert d and d["kind"] == "diagram"
    h = intent.hint(AGAIN, "rich", d)
    assert "draw it again" in h and formats.FIGURE_INTRICATE in h  # "very illustrative"
    assert intent.wants_formats(AGAIN, None, DREW)
    for q in ("make it much more detailed", "that's too simple", "try again"):
        assert intent.figure_again(q, DREW), q


@pytest.mark.parametrize("q", ["why didn't the CCC do the sphere?", "do i even need CCC then? In this talk?", "sure",
                               "ok i think im going to split the slide"])
def test_a_question_after_a_figure_is_a_question(q):
    assert intent.figure_again(q, DREW) is None, q


def test_nothing_is_drawn_again_when_nothing_was_drawn():
    assert intent.figure_again(AGAIN, [{"role": "assistant", "content": "In words."}]) is None
    assert intent.figure_again(AGAIN, []) is None


@pytest.mark.parametrize("make", ["figure", "/figure", "Drawing", "illustration"])
def test_figure_is_a_choice_in_make(make):
    assert intent.make_kind(make) == "diagram"
    d = intent.forced("the R-matrix sphere", make)
    assert d["kind"] == "diagram" and d["chosen"] and d["figure"]
    h = intent.hint("the R-matrix sphere", "rich", d)
    assert "chose a figure" in h and "```svg" in h and formats.SVG_CRAFT in h
    assert "figure" not in intent.forced("the pipeline", "diagram")


def test_the_make_menu_lists_figure():
    from research_brain import paths
    js = (paths.static_dir() / "makepicker.js").read_text(encoding="utf-8")
    assert "id: 'figure', label: 'Figure'" in js and "const SLASH = ['chart', 'figure'," in js


def test_polishing_a_drawing_keeps_its_detail():
    svg = formats.polish_instruction("svg")
    assert "none is removed to make it simpler" in svg and "FEWER" not in svg
    assert "FEWER" in formats.polish_instruction("chart")  # a chart is still pared down
