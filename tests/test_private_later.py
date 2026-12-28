"""Private items and what the app derives from them: names, maps, chats and evidence. What is private is in nothing sent
to an AI, whether it was private from the start or was made private after the app had already used it.
tests/test_private_markers.py checks the same for every route at once; these say which rule failed.

The fixture and the recording AI are tests/test_privacy.py's.
"""
from __future__ import annotations

from test_privacy import FakeBackend, _sse, _use, server  # noqa: F401  (server is a fixture)

PAPERS = [{"type": "paper", "title": f"Krypton plume {w}", "abstract": f"The plume {w} was measured."} for w in ("density", "width")]


def _add(c, **fields) -> str:
    return c.post("/api/notes", json={"type": "paper", **fields}).json()["id"]


def _hide(c, nid: str) -> None:
    assert c.post(f"/api/notes/{nid}/privacy", json={"private": True}).status_code == 200


def test_a_region_of_private_papers_only_is_not_named_to_the_ai(server):  # noqa: F811
    srv, c = server
    fb = _use(srv, FakeBackend(script=['{"topics": []}'] * 9))
    ids = [_add(c, **p) for p in PAPERS]
    secret = _add(c, title="Quokka", private=True)
    c.post("/api/topics", json={"name": "Quokka thruster", "members": [secret]})
    c.post("/api/topics", json={"name": "Shared region", "members": ids})
    c.post("/api/topics", json={"name": "Empty region"})
    c.post("/api/topics/auto-sort", json={"ids": ids})
    c.post("/api/topics/auto-sort", json={"ids": ids, "existing_only": True})
    c.post("/api/topics/reorganize/plan", json={"ids": ids})
    c.post("/api/chat/stream", json={"question": "Sort my krypton papers into regions", "history": []})
    run = srv.agent_mod.open_run("q")
    told = fb.prompts + [srv.agent_tools.call("list_topics", {}, run), srv._build_core()]
    assert len(told) == 6, [p[:60] for p in fb.prompts]
    for text in told:
        assert "Shared region" in text and "Quokka" not in text
        assert "Empty region" in text


def test_a_region_named_after_a_private_title_has_no_name_for_the_ai(server):  # noqa: F811
    from research_brain.regions import name_for_ai
    auto = {"label": "Quokka Thruster", "name_source": "auto"}
    assert name_for_ai(auto, ["Krypton plume"]) == ""
    assert name_for_ai(auto, ["A quokka thruster study"]) == "Quokka Thruster"
    assert name_for_ai({**auto, "name_source": "custom"}, ["Krypton plume"]) == "Quokka Thruster"
