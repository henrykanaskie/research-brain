"""Animated paper explainer (<rb-stages>, rb.stages, asked.json, intent routing, and format docs)."""
from __future__ import annotations

import json
import pytest


@pytest.mark.parametrize("q", [
    "make an animated explainer of this paper",
    "Can you build me an animated walkthrough of the breathing mode mechanism?",
    "animate how the plasma sheath forms in this paper",
    "create an animated visualization of the algorithm",
    "turn this paper into an animated explainer",
])
def test_animated_explainer_routes_to_page_and_nudges_stages(q):
    from research_brain import intent
    intent._ASKED = None  # force reload from asked.json
    assert intent.asked(q) == "page"
    assert intent.is_animated_explainer(q)
    d = intent.forced(q, "page")
    h_rich = intent.hint(q, "rich", d)
    assert "```page" in h_rich and "<rb-stages>" in h_rich and "rb.stages" in h_rich
    assert "—" not in h_rich and "–" not in h_rich
    # Lite models keep the JSON page spec template
    h_lite = intent.hint(q, "lite", d)
    assert "```page" in h_lite and "FORMAT FOR THIS ANSWER" in h_lite


@pytest.mark.parametrize("q", [
    "don't make an animated explainer, just summarize",
    "without any animation, explain the model",
    "the paper includes an animated figure in the supplement",
    "why do animated explainers help students?",
])
def test_talking_about_or_negating_animation_does_not_force_page(q):
    from research_brain import intent
    intent._ASKED = None
    assert intent.asked(q) == ""


def test_page_kit_and_formats_include_stages_component():
    from research_brain import formats, paths
    rich = formats.prompt("rich")
    assert "<rb-stages>" in rich and "rb.stages(" in rich
    kit_js = (paths.static_dir() / "pagekit" / "kit.js").read_text(encoding="utf-8")
    kit_css = (paths.static_dir() / "pagekit" / "kit.css").read_text(encoding="utf-8")
    assert "define('rb-stages'" in kit_js and "rb.stages = function" in kit_js
    assert ":where(rb-stages)" in kit_css and ".rb-st-scrub" in kit_css
    # Ensure asked.json remains valid JSON
    asked_doc = json.loads((paths.static_dir() / "asked.json").read_text(encoding="utf-8"))
    assert "page" in asked_doc["kinds"]
