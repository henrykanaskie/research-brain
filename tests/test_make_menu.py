"""The Make menu per model (app/capability.py make_menu, shown by static/makepicker.js).

What each Make choice says for the chosen AI comes from the saved record of its check, the same facts its
instructions are chosen from (capability.tier): a choice the model makes in a simpler form says so in a few words,
with why on hover; nothing is hidden or turned off; a model nobody has checked gets the menu as it always was and one
line offering the check in Settings. Reading it costs nothing: no check starts and nothing is sent.

Run:  python -m pytest -q tests/test_make_menu.py
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

from rb_app import load_server  # noqa: E402

ALL = {"brief": True, "json": True, "page": True, "context": True, "images": True}
# what the real models' checks found on 2026-12-09 (tests/test_capability.py keeps their answers)
OPUS = dict(ALL)
QWEN_14B = {**ALL, "images": False}
LLAMA_8B = {"brief": False, "json": False, "page": False, "context": True, "images": False}


def _states(m):
    return {k: v["state"] for k, v in m["choices"].items()}


def test_a_capable_model_gets_the_menu_as_it_is_with_nothing_added():
    from research_brain import capability as c
    m = c.make_menu(OPUS, "rich", "rich", "check")
    assert set(m["choices"]) == {"", "chart", "diagram", "page", "slides", "python"}
    assert set(_states(m).values()) == {"ok"} and m["lines"] == []
    assert all(v["note"] == "" and v["tip"] == "" for v in m["choices"].values())


def test_a_capable_local_model_has_its_pages_built_by_the_app_and_nothing_else_marked():
    from research_brain import capability as c
    m = c.make_menu(QWEN_14B, "rich", "lite", "check", local=True)
    assert [k for k, s in _states(m).items() if s != "ok"] == ["page"]
    page = m["choices"]["page"]
    assert page["note"] == "Built by the app from a description, so simpler" and "On this computer" in page["tip"]
    assert [l["key"] for l in m["lines"]] == ["images"] and "does not read pictures" in m["lines"][0]["text"]


def test_a_weak_model_keeps_every_choice_and_says_which_are_simpler():
    from research_brain import capability as c
    m = c.make_menu(LLAMA_8B, "lite", "lite", "check", local=True)
    assert _states(m) == {"": "ok", "chart": "simpler", "diagram": "simpler", "page": "simpler", "slides": "simpler", "python": "ok"}
    assert "Fewer kinds of chart" in m["choices"]["chart"]["note"]
    assert "boxes and arrows" in m["choices"]["diagram"]["note"]
    assert "outline" in m["choices"]["slides"]["note"]
    assert "could not be read" in m["choices"]["chart"]["tip"]          # its data failed in the check: the repair is named
    assert "On this computer" not in m["choices"]["page"]["tip"]          # it did not write a page: no "quicker there"


def test_a_hosted_model_that_did_not_write_a_page():
    from research_brain import capability as c
    m = c.make_menu({**ALL, "page": False}, "rich", "lite", "check")
    assert [k for k, s in _states(m).items() if s != "ok"] == ["page"] and m["lines"] == []
    m = c.make_menu({**ALL, "context": False}, "lite", "lite", "check")   # lost a long request: the short brief
    assert "could not be read" not in m["choices"]["chart"]["tip"] and _states(m)["chart"] == "simpler"


@pytest.mark.parametrize("tier", ["rich", "lite"])
def test_an_unchecked_model_gets_the_menu_as_it_is_and_one_quiet_line(tier):
    from research_brain import capability as c
    m = c.make_menu({k: None for k in c.PARTS}, tier, tier, "known", local=tier == "lite")
    assert set(_states(m).values()) == {"ok"}
    assert [l["key"] for l in m["lines"]] == ["unchecked"]


def test_the_notes_are_plain_words():
    from research_brain import capability as c
    for args in ((LLAMA_8B, "lite", "lite", "check", True), (QWEN_14B, "rich", "lite", "check", True),
                 ({}, "rich", "rich", "known", False)):
        m = c.make_menu(*args)
        words = " ".join([v["note"] + " " + v["tip"] for v in m["choices"].values()] + [l["text"] for l in m["lines"]])
        for bad in (chr(0x2014), chr(0x2013), "topic", "tier", "lite", "rich", "JSON", "brief"):
            assert bad not in words, bad


@pytest.fixture()
def srv(tmp_path, monkeypatch):
    monkeypatch.setenv("RB_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.delenv("RB_AGENT", raising=False)
    server = load_server(monkeypatch, tmp_path, fake_claude=False, RB_MEMORY_WATCH="0", RB_WATCH="0")
    from research_brain import agents
    agents.forget_detection()
    return server


def test_the_menu_reads_the_saved_record_of_the_chosen_ai_and_model_and_sends_nothing(srv, monkeypatch):
    """GET /api/agents/capability carries `make` for the active AI and its saved model: what the record says, never
    a check, never a request to any AI."""
    from fastapi.testclient import TestClient

    from research_brain import agents, capability as c, paths
    from research_brain.agents.base import Backend

    def no(*a, **k):
        raise AssertionError("the Make menu sent something to an AI")
    for name in ("ask", "ask_parts", "ask_images", "stream"):
        monkeypatch.setattr(Backend, name, no, raising=False)
    monkeypatch.setattr(c, "start", no)
    monkeypatch.setattr(c, "check", no)
    with TestClient(srv.app) as client:
        paths.save_settings({"agent": "ollama", "agent_models": {"ollama": "weak-model:1b"}})
        weak = agents.get("ollama")
        paths.save_settings({c.KEY: {c.key_of(weak): {"v": c.VERSION, "can": LLAMA_8B, "at": "2026-12-09T10:00:00"}}})
        m = client.get("/api/agents/capability").json()["make"]
        assert _states(m)["chart"] == "simpler" and _states(m)["page"] == "simpler"
        paths.save_settings({"agent_models": {"ollama": "able-model:14b"}})      # another model: no record yet
        m = client.get("/api/agents/capability").json()["make"]
        assert set(_states(m).values()) == {"ok"} and [l["key"] for l in m["lines"]] == ["unchecked"]
        claude = agents.get("claude")
        paths.save_settings({"agent": "claude", c.KEY: {**paths.load_settings()[c.KEY],
                                                        c.key_of(claude): {"v": c.VERSION, "can": OPUS, "at": "2026-12-09T10:00:00"}}})
        m = client.get("/api/agents/capability").json()["make"]
        assert set(_states(m).values()) == {"ok"} and m["lines"] == []
        assert c.running() == {}
