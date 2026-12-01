"""A slide deck costs a lot of the user's AI usage: it is made only when they pick Slides (Make menu or /slides)."""
from app import formats, intent, server


def test_asking_for_slides_in_words_does_not_build_a_deck():
    extra = {}
    out = server._routed("Make me a 10 minute presentation on flow pulsing", "CTX", extra, make="")
    assert extra.get("intent") != "slides" and extra.get("suggest") == "slides"
    assert "did not pick Slides" in out and "```slides\n{" not in out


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
