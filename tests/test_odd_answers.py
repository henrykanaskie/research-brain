"""What an AI or a second click sends that is not quite as expected: it gets an answer, and nothing stops."""
import threading

import pytest

from research_brain import agent_video, locate, manim_api
from research_brain.agents import research

PAPER = "\n".join(f"[[page {p}]]\nThe electron density in the sheath falls with distance on page {p}." for p in range(1, 5))


def test_a_page_the_paper_does_not_have_is_said_to_have_nothing():
    got = locate.locate(PAPER, 9, "The electron density in the sheath falls with distance")
    assert got == {"page": 9, "quote": "", "score": 0.0, "moved": False, "precision": "page"}
    assert locate.locate(PAPER, 2, "The electron density in the sheath falls with distance")["quote"]


@pytest.mark.parametrize("pages, start, end", [([4, 5, 6], 4, 6), ([4, 5], 4, 5), ([4], 4, 4), (4, 4, 4)])
def test_the_pages_an_ai_asks_for_are_read_from_the_first_to_the_last(pages, start, end):
    assert research.to_tool({"action": "read", "id": "a-b", "pages": pages}) == ("read_pages", {"id": "a-b", "start": start, "end": end})


@pytest.mark.parametrize("pages", [[], [1, 2, 3, 4]])
def test_more_pages_than_can_be_read_at_once_are_refused(pages):
    with pytest.raises(ValueError, match="first, last"):
        research.to_tool({"action": "read", "id": "a-b", "pages": pages})


def test_a_second_press_of_install_says_that_it_is_installing(monkeypatch):
    one = manim_api._Install()
    monkeypatch.setattr(manim_api, "public_status", lambda: one.seen())  # as the real one, which asks each install how far it is
    end = threading.Event()
    one.start(end.wait, "first")
    got = []
    threading.Thread(target=lambda: got.append(one.start(end.wait, "second")), daemon=True).start()
    try:
        for _ in range(50):
            if got:
                break
            threading.Event().wait(0.1)
        assert got and got[0]["installing"]
    finally:
        end.set()


@pytest.mark.parametrize("said", ["", "  \n ", None])
def test_a_message_of_the_video_studio_without_words_is_an_empty_line(said):
    assert agent_video._first_line(said or "") == ""
    assert agent_video._first_line("\n Drawing the plasma\nmore") == "Drawing the plasma"
