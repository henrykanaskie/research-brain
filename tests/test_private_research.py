"""What the research features send out when a note or paper is private, or is made private while they work: the paper
indexes, Semantic Scholar's recommendations and the AI get nothing of it. No network, no AI model."""
from __future__ import annotations

from test_questions import server  # noqa: F401


def test_a_private_paper_is_never_a_recommendation_seed(server, monkeypatch):
    """Find related papers still looks up a private paper's references and citing papers (public records), but
    asks for no recommendations from it; the reference explorer, which shows none, never asks for any."""
    srv, client = server
    from research_brain import openalex, refexplorer, scholar
    asked = []

    class R:
        status_code = 200

        def json(self):
            return {"data": [], "recommendedPapers": [{"paperId": "r1", "title": "Recommended"}]}
    monkeypatch.setattr(scholar, "_get", lambda url, params=None, timeout=20: asked.append(url) or R())
    monkeypatch.setattr(openalex, "discover", lambda **kw: {"references": [], "citations": [], "recommended": []})
    n = client.post("/api/notes", json={"type": "paper", "title": "Internal report", "doi": "10.1/int"}).json()
    srv.store.set_fields(n["id"], s2_id="s2-int")
    assert client.get(f"/api/notes/{n['id']}/discover").json()["recommended"][0]["title"] == "Recommended"
    assert any("recommendations" in u for u in asked)

    asked.clear()
    client.post(f"/api/notes/{n['id']}/privacy", json={"private": True})
    d = client.get(f"/api/notes/{n['id']}/discover").json()
    assert asked and not any("recommendations" in u for u in asked), asked
    assert d["recommended"] == [] and "private" in d["note"]

    asked.clear()
    refexplorer._default_fetch(s2_id="s2-int")
    assert asked and not any("recommendations" in u for u in asked), asked
