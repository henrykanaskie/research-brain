"""Scientific schematics (```svg): format registration, intent routing, style cleanup, and repair guidance."""
from __future__ import annotations

import pytest


def test_svg_format_is_registered_for_rich_and_lite():
    from research_brain import formats
    entry = formats.get("svg")
    assert entry is not None
    assert "rich" in entry["tiers"] and "lite" in entry["tiers"]
    rich = formats.prompt("rich")
    lite = formats.prompt("lite")
    assert "```svg" in rich and "viewBox" in rich and "wavy photons" in rich
    assert "```svg" in lite and "viewBox" in lite
    # diagram rich instructions should direct physical schematics to ```svg, not forbid hand-written SVG
    assert "instead of hand-written SVG" not in rich
    assert "multi-panel scientific schematics, use a ```svg block" in rich


def test_svg_repair_and_polish_instructions():
    from research_brain import formats
    rep = formats.repair_instruction("svg", "rich")
    assert "```svg" in rep and "xmlns" in rep
    pol = formats.polish_instruction("svg", "rich")
    assert "```svg" in pol and "<tspan>" in pol


@pytest.mark.parametrize("q", [
    "Draw a 3-panel schematic of Bohr collisional excitation and radiative de-excitation",
    "I want a schematic of the EELS apparatus with electron gun, target, rotating analyzer and Faraday cup",
    "Make a ray diagram of the interferometer with mirrors and beam splitter",
    "Sketch a cross-section of the Hall thruster channel and anode",
    "Draw an energy-level diagram with photon emission",
    "Create a free-body diagram of the pendulum",
])
def test_schematic_requests_are_detected_and_nudged_to_svg(q):
    from research_brain import intent
    assert intent.is_schematic(q)
    d = intent.detect(q)
    assert d is not None and d["kind"] == "diagram"
    h_rich = intent.hint(q, "rich", d)
    assert "```svg" in h_rich and "viewBox" in h_rich
    assert "—" not in h_rich and "–" not in h_rich
    # Lite models keep the structured JSON diagram template
    h_lite = intent.hint(q, "lite", d)
    assert "```diagram" in h_lite


@pytest.mark.parametrize("q", [
    "draw a diagram of the data pipeline",
    "make me a flowchart of the review protocol",
    "show the software architecture as a diagram",
])
def test_box_and_arrow_diagrams_stay_on_diagram_block(q):
    from research_brain import intent
    assert not intent.is_schematic(q)
    d = intent.detect(q)
    assert d is not None and d["kind"] == "diagram"
    h = intent.hint(q, "rich", d)
    assert "```diagram" in h


def test_drop_invented_styles_preserves_custom_svg_edits_and_drops_look_only():
    from research_brain import formats
    look_only = '```svg\n<!-- rbStyle {"look": "paper"} -->\n<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100"></svg>\n```'
    cleaned = formats.drop_invented_styles(look_only)
    assert "rbStyle" not in cleaned and "<svg" in cleaned
    custom = '```svg\n<!-- rbStyle {"look": "paper", "scale": 1.2} -->\n<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100"></svg>\n```'
    assert formats.drop_invented_styles(custom) == custom
