"""The look of creations (app/looks.py): presets, the setting, the chat phrases read with no AI, what every AI is
told, and slides kept within the look."""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient


@pytest.fixture()
def data(tmp_path, monkeypatch):
    monkeypatch.setenv("RB_DATA_DIR", str(tmp_path / "data"))
    from research_brain import paths
    if hasattr(paths, "_settings_cache"):
        paths._settings_cache = None
    return tmp_path


def test_presets_and_default(data):
    from research_brain import looks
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
    from research_brain import intent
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
    from research_brain import intent
    assert intent.style(text) is None


def test_every_ai_is_told_the_look(data):
    from research_brain import formats, paths
    for tier in ("rich", "local", "small"):
        p = formats.prompt(tier)
        if p:
            assert "STYLE:" in p and "Presentation" in p and "gradients" in p
    paths.save_settings({"look": "paper"})
    assert "Paper" in formats.prompt("rich")
    paths.save_settings({"look": "expressive"})
    assert "Expressive" in formats.prompt("rich")


def test_settings_api_keeps_the_look(data):
    from research_brain import storage_api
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
    from research_brain import paths, slides
    from research_brain import slides_design as D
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
    # the owner, 2026-12-15: "the different styles STILL don't work". An ordinary deck was Lab in Expressive as in
    # Presentation, so choosing the style changed nothing. Whatever the deck is about, no two styles give one theme.
    from research_brain import looks
    for title in ("Hello", "Group meeting", "Journal club", "Conference talk", "Thesis defense", "Lecture 2", "Results summary", "Design review"):
        seen = {}
        for look in looks.LOOKS:
            paths.save_settings({"look": look})
            seen[look] = D.theme_for({"title": title, "slides": [{"title": "x"}]})
        assert seen["expressive"] != seen["presentation"], (title, seen)
        assert seen["expressive"] not in (seen["paper"], seen["minimal"]), (title, seen)
    paths.save_settings({"look": "expressive"})
    # a deck's own look (Style under it) wins over the default, and survives normalize
    outline, _ = slides.normalize({"title": "Pitch", "look": "paper", "slides": [{"title": "A"}, {"title": "B"}]})
    assert outline["look"] == "paper" and D.theme_for(outline) == "nature"
    outline, _ = slides.normalize({"title": "Pitch", "rbStyle": {"look": "minimal"}, "slides": [{"title": "A"}]})
    assert outline["look"] == "minimal"


# ---------------------------------------------------------------- the project style, and what the AI is told
def _lock(data, **kw):
    """A project style in the library's state/ui.json, as static/looks.js keeps it."""
    import json

    from research_brain import paths
    state = paths.resolve().vault / "state"
    state.mkdir(parents=True, exist_ok=True)
    rec = {"look": "paper", "target": {"venue": "nature", "col": "single"}, "theme": "nature", "locked": True} | kw
    (state / "ui.json").write_text(json.dumps({"figTarget": None, "projStyle": rec}), encoding="utf-8")


def test_the_style_descriptions_say_what_the_app_draws(data):
    """Every style draws its series in the one tested palette: none is described as greyscale, as a few strong
    colours, or as using colour for one thing only."""
    import re
    from pathlib import Path

    from research_brain import looks
    for k in looks.LOOKS:
        said = looks.prompt(k) + " " + looks.LOOKS[k]["about"]
        for wrong in ("greyscale plus", "Greyscale and one accent", "one accent colour", "few strong colours", "only to mark the one thing"):
            assert wrong not in said, (k, wrong)
        assert "one tested colour-blind-safe palette" in looks.prompt(k) and "a dash and a marker for each series" in looks.prompt(k)
    assert "no chrome" in looks.prompt("minimal") and "ticks out" in looks.prompt("paper")
    # the page shows the same names and descriptions (static/looks.js LOOKS), and names the same slide themes
    js = (Path(__file__).parents[1] / "static" / "looks.js").read_text(encoding="utf-8")
    for k, v in looks.LOOKS.items():
        assert f"{k}: {{ name: '{v['name']}', about: '{v['about']}'" in js, k
    from research_brain import slides_design as D
    names = {k: v["name"] for k, v in D.THEMES.items()}
    assert looks.THEME_NAMES == names
    listed = re.search(r"const THEMES = \{([^}]*)\}", js).group(1)
    assert dict(re.findall(r"(\w+): '([^']+)'", listed)) == names


def test_the_ai_is_told_the_locked_project_style(data):
    from research_brain import formats, looks, paths
    paths.save_settings({"look": "expressive"})  # this device's default: not what a locked project uses
    assert looks.project() is None and "PROJECT STYLE" not in formats.prompt("rich")
    _lock(data)
    assert looks.project() == {"look": "paper", "target": {"venue": "nature", "col": "single"}, "theme": "nature"}
    assert looks.in_force() == "paper" and looks.current() == "expressive"
    for tier in ("rich", "local", "small"):
        p = formats.prompt(tier)
        if not p:
            continue
        assert "The user's style for creations is Paper" in p and "Expressive" not in p
        assert "PROJECT STYLE (locked by the user for everything in this library): the Paper style, figures sized for Nature, one column, slides in the Nature theme." in p
        assert "do not choose, suggest or change a style" in p and "locked and can be changed or unlocked in Settings, Creations" in p
        assert "topic" not in p.split("PROJECT STYLE")[1].split("The app restyles")[0]
    # no journal, no theme
    _lock(data, target=None, theme=None, look="minimal")
    p = formats.prompt("rich")
    assert "the Minimal style, no journal size, the slide theme the app picks for that style." in p
    # unlocked, or not a style the app has: nothing is said, and the default is back
    _lock(data, locked=False)
    assert looks.project() is None and "PROJECT STYLE" not in formats.prompt("rich") and "Expressive" in formats.prompt("rich")
    _lock(data, look="neon")
    assert looks.project() is None
    _lock(data, target={"venue": "__proto__", "col": "x"}, theme="constructor")
    assert looks.project() == {"look": "paper", "target": None, "theme": None}


def test_a_locked_project_style_names_the_theme_of_new_decks(data):
    from research_brain import paths, slides
    from research_brain import slides_design as D
    talk = {"title": "Conference talk", "slides": [{"title": "Hello"}]}
    assert D.theme_for(talk) == "conference" and slides.resolve("", talk) == ("theme", "conference")
    _lock(data, look="presentation", theme="chalk")
    assert D.theme_for(talk) == "chalk" and D.theme_reason(talk) == "this project"
    assert slides.resolve("", talk) == ("theme", "chalk") and slides.resolve("@auto", talk) == ("theme", "chalk")
    assert slides.resolve("@lab", talk) == ("theme", "lab")                    # a deck given its own look keeps it
    own = dict(talk, look="paper")                                             # and one given its own style
    assert D.theme_for(own) == "nature"
    # no theme in the project style: the project's look picks, not this device's default
    paths.save_settings({"look": "expressive"})
    _lock(data, look="minimal", theme=None)
    assert D.theme_for({"title": "Pitch to investors"}) == "minimal"
    _lock(data, locked=False, theme="chalk")
    assert D.theme_for({"title": "Pitch to investors"}) == "gradient"
