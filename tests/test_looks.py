"""The look of creations (app/looks.py): presets, the setting, the chat phrases read with no AI, what every AI is
told, and slides kept within the look."""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient


@pytest.fixture()
def data(tmp_path, monkeypatch):
    monkeypatch.setenv("RB_DATA_DIR", str(tmp_path / "data"))
    from app import paths
    if hasattr(paths, "_settings_cache"):
        paths._settings_cache = None
    return tmp_path


def test_presets_and_default(data):
    from app import looks
    assert set(looks.LOOKS) == {"presentation", "paper", "minimal", "expressive"}
    assert looks.DEFAULT == "presentation" and looks.current() == "presentation"
    assert looks.valid("paper") == "paper" and looks.valid("neon") is None


@pytest.mark.parametrize("text, look, scope", [
    ("make it look professional", "presentation", "this"),
    ("make it look more professional", "presentation", "this"),
    ("more subtle please", "presentation", "this"),
    ("less flashy", "presentation", "this"),
    ("this looks too AI, tone it down", "presentation", "this"),
    ("less futuristic please", "presentation", "this"),
    ("Make the slides look more professional", "presentation", "this"),
    ("paper style", "paper", "this"),
    ("make the chart look like it's for a journal", "paper", "this"),
    ("from now on use paper style for all my figures", "paper", "all"),
    ("make it monochrome", "minimal", "this"),
    ("black and white please", "minimal", "this"),
    ("use a minimal look by default", "minimal", "all"),
    ("make it more colourful", "expressive", "this"),
])
def test_style_requests_are_read_locally(data, text, look, scope):
    from app import intent
    assert intent.style(text) == {"look": look, "scope": scope}


@pytest.mark.parametrize("text", [
    "What is the professional consensus on Hall thrusters?",
    "make it look professional and add error bars",   # new content too: the AI does it
    "make a chart of thrust vs power",
    "Can you plot this for a paper?",
    "explain the paper",
    "what does the paper say about breathing modes?",
    "for a presentation",
    "",
])
def test_other_messages_go_to_the_ai(data, text):
    from app import intent
    assert intent.style(text) is None


def test_every_ai_is_told_the_look(data):
    from app import formats, paths
    for tier in ("rich", "local", "small"):
        p = formats.prompt(tier)
        if p:
            assert "STYLE:" in p and "Presentation" in p and "gradients" in p
    paths.save_settings({"look": "paper"})
    assert "Paper" in formats.prompt("rich")
    paths.save_settings({"look": "expressive"})
    assert "Expressive" in formats.prompt("rich")


def test_settings_api_keeps_the_look(data):
    from app import storage_api
    from fastapi import FastAPI
    app = FastAPI()
    app.include_router(storage_api.router)
    c = TestClient(app)
    assert c.get("/api/settings").json()["look"] == "presentation"
    assert c.put("/api/settings", json={"look": "paper"}).json()["look"] == "paper"
    assert c.get("/api/looks").json()["current"] == "paper"
    assert c.put("/api/settings", json={"look": "neon"}).status_code == 400
    assert c.post("/api/looks/detect", json={"text": "make it look professional"}).json() == {"look": "presentation", "scope": "this"}
    assert c.post("/api/looks/detect", json={"text": "how does a Hall thruster work?"}).json() == {}


def test_slides_stay_within_the_look(data):
    from app import paths, slides
    from app import slides_design as D
    pitch = {"title": "Pitch to investors", "slides": [{"title": "Hello"}]}
    assert D.theme_for(pitch) == "lab"  # Presentation (the default) never picks Gradient
    assert D.theme_reason(pitch) == "your style"
    assert D.theme_for({"title": "Journal club: wave mixing"}) == "paper"  # allowed in Presentation
    paths.save_settings({"look": "paper"})
    assert D.theme_for({"title": "Group meeting"}) == "nature"
    paths.save_settings({"look": "minimal"})
    assert D.theme_for({"title": "Journal club"}) == "minimal"
    paths.save_settings({"look": "expressive"})
    assert D.theme_for(pitch) == "gradient"
    # a deck's own look (Style under it) wins over the default, and survives normalize
    outline, _ = slides.normalize({"title": "Pitch", "look": "paper", "slides": [{"title": "A"}, {"title": "B"}]})
    assert outline["look"] == "paper" and D.theme_for(outline) == "nature"
    outline, _ = slides.normalize({"title": "Pitch", "rbStyle": {"look": "minimal"}, "slides": [{"title": "A"}]})
    assert outline["look"] == "minimal"
