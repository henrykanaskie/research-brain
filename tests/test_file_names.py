"""File names the app suggests from a title (slides, saved figures and files): what a file system refuses becomes a
space, the spaces and hyphens left where punctuation was are one, and a dash between words is a hyphen. On Windows a
deck titled "Communication through plasma sheaths: making ..." was saved with a double space where the colon was."""
from __future__ import annotations

import pytest

from research_brain.savefile_api import _safe_name, tidy_name
from test_agents import data_dir  # noqa: F401  (a private app data folder per test)


@pytest.mark.parametrize("title, want", [
    ("Communication through plasma sheaths: making the blackout shorter", "Communication through plasma sheaths making the blackout shorter"),
    ("Dose–response of the new compound", "Dose-response of the new compound"),
    ("A / B -- test", "A B test"),
    ("Thesis — year 3: review", "Thesis year 3 review"),
    ("  spaced   out  ", "spaced out"),
    ('bad<>:"|?*chars', "bad chars"),
    ("", "file"),
])
def test_titles_become_tidy_file_names(title, want):
    assert tidy_name(title) == want
    assert "  " not in tidy_name(title) and "--" not in tidy_name(title)


def test_the_save_endpoint_and_slides_use_it(data_dir):
    assert _safe_name("Results: run 2.png") == "Results run 2.png"
    from research_brain import slides as S
    _, name = S.export({"title": "Communication through plasma sheaths: making the blackout shorter",
                        "slides": [{"layout": "title", "title": "Communication through plasma sheaths"}]}, "", {})
    assert name == "Communication through plasma sheaths making the blackout shorter.pptx"
