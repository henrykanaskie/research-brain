"""A slide deck costs a lot of the user's AI usage: it is made only when they pick Slides (Make menu or /slides) or ask
outright for slides in words. A deck that is only talked about is not made."""
from research_brain import formats, intent, server


def test_talking_about_slides_does_not_build_a_deck():
    extra = {}
    out = server._routed("I'm preparing slides for my talk on flow pulsing, what are the main results?", "CTX", extra, make="")
    assert extra.get("intent") != "slides" and "```slides\n{" not in out


def test_picking_slides_builds_the_deck():
    extra = {}
    out = server._routed("flow pulsing results", "CTX", extra, make="slides")
    assert extra.get("intent") == "slides" and "```slides" in out


def test_other_formats_are_still_guessed_from_words():
    extra = {}
    server._routed("Plot thrust against power for the three gases as a chart", "CTX", extra, make="")
    assert extra.get("intent") == "chart"


def test_every_ai_is_told_decks_need_the_slides_pick():
    for tier in ("rich", "lite"):
        assert "picked Slides in the app's Make menu" in formats.prompt(tier)


import pytest  # noqa: E402


@pytest.mark.parametrize("q", ["Make this chart into a slide", "turn the results into slides", "make me a slide of the table",
                               "a slide showing the yields", "convert that table to a slide please", "make that table a slide",
                               "put both charts on one slide", "Make me a 10 minute presentation on flow pulsing",
                               "make slides for my talk on sheaths", "I need a deck for group meeting"])
def test_asking_outright_for_a_slide_counts_as_picking_slides(q):
    extra = {}
    out = server._routed(q, "CTX", extra, make="")
    assert extra.get("intent") == "slides" and "did not pick Slides" not in out, (q, extra)


@pytest.mark.parametrize("q", ["I'm giving a 10 minute presentation on flow pulsing, what matters most?",
                               "I'm preparing slides for my talk, what are the main results?",
                               "Explain the method, it's for a presentation", "what should go on my first slide?"])
def test_a_deck_mentioned_in_passing_is_still_not_made(q):
    extra = {}
    server._routed(q, "CTX", extra, make="")
    assert extra.get("intent") != "slides", (q, extra)


def test_earlier_content_is_reused_not_re_derived():
    extra = {}
    out = server._routed("Turn your last answer into slides", "CTX", extra, make="")
    assert extra.get("intent") == "slides" and "Reuse it as it is" in out
    extra = {}
    out = server._routed("flow pulsing results", "CTX", extra, make="slides")
    assert "Reuse it as it is" not in out
