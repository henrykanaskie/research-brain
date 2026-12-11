"""Tests for Reference Explorer (src/research_brain/refexplorer.py):
- in-paper citation context (author-year and numbered bibliography)
- missing foundations aggregation & 7-day cache across regions / whole library
- backward/forward lineage explorer for library and external papers
- HTTP routes (/api/references/foundations, /api/references/lineage, /api/notes/{id}/citation-context)
"""
from __future__ import annotations

from fastapi.testclient import TestClient

from research_brain import refexplorer, store as store_mod, topics


def test_citation_context_author_year_and_numbered():
    pdf_text = (
        "[[page 1]]\n"
        "Introduction. Early measurements of xenon excitation cross sections were reported by Hamilton et al. (2019) above 20 eV. "
        "Subsequent Hall thruster models adopted these rates [12-14].\n"
        "[[page 2]]\n"
        "In contrast to the collisionless sheath model [14], our kinetic simulation captures wall secondary emission.\n"
        "[[page 3]]\n"
        "References\n"
        "[13] Smith, J. (2018). Plasma diagnostics in thrusters.\n"
        "[14] Lieberman, M. and Lichtenberg, A. (2005). Principles of Plasma Discharges and Materials Processing.\n"
    )
    # 1. Author-year match on page 1 (and NOT matching the References section)
    ay = refexplorer.citation_context(pdf_text, authors=["A. Hamilton", "B. Lee"], year=2019, title="Xenon excitation")
    assert len(ay) == 1
    assert ay[0]["page"] == 1
    assert ay[0]["match"] == "author-year"
    assert "Hamilton et al. (2019)" in ay[0]["snippet"]

    # 2. Numbered bibliography match: [14] found via range [12-14] on p. 1 and [14] on p. 2, never p. 3
    num = refexplorer.citation_context(
        pdf_text,
        authors=["Michael Lieberman", "Allan Lichtenberg"],
        year=2005,
        title="Principles of Plasma Discharges and Materials Processing",
    )
    pages = [h["page"] for h in num]
    assert pages == [1, 2], num
    assert all(h["match"] == "numbered" for h in num)


def test_foundations_and_lineage_with_cache(tmp_path):
    st = store_mod.Store(tmp_path / "vault")
    p1 = st.create({"title": "Thruster paper A", "type": "paper", "doi": "10.1000/a", "year": 2022})
    p2 = st.create({"title": "Thruster paper B", "type": "paper", "doi": "10.1000/b", "year": 2023})
    p3 = st.create({"title": "Already owned foundation", "type": "paper", "doi": "10.1000/owned", "year": 2015})
    t = topics.create_topic(st, "Hall Thrusters", members=[p1["id"], p2["id"], p3["id"]])

    calls = []

    def fake_fetch(*, doi="", arxiv="", s2_id="", openalex_id=""):
        calls.append(doi)
        ref_missing_top = {"title": "Missing Landmark", "doi": "10.1000/landmark", "year": 2005,
                           "authors": ["M. Lieberman"], "citationCount": 4200, "s2_id": "", "openalex": "W1"}
        ref_missing_one = {"title": "Single Ref", "doi": "10.1000/single", "year": 2020,
                           "authors": ["J. Doe"], "citationCount": 120, "s2_id": "", "openalex": "W2"}
        ref_owned = {"title": "Already owned foundation", "doi": "10.1000/owned", "year": 2015,
                     "authors": ["K. Chen"], "citationCount": 900, "s2_id": "", "openalex": "W3"}
        if doi == "10.1000/a":
            return {"references": [ref_missing_top, ref_missing_one, ref_owned], "citations": [], "source": "openalex"}
        if doi == "10.1000/b":
            return {"references": [ref_missing_top, ref_owned], "citations": [], "source": "openalex"}
        if doi == "10.1000/landmark":
            return {
                "references": [{"title": "Even Older Root", "doi": "10.1000/root", "year": 1980,
                                "authors": ["F. Chen"], "citationCount": 8000, "s2_id": "", "openalex": "W0"}],
                "citations": [{"title": "Thruster paper A", "doi": "10.1000/a", "year": 2022,
                               "authors": [], "citationCount": 10, "s2_id": "", "openalex": "Wa"}],
                "source": "openalex",
            }
        return {"references": [], "citations": [], "source": "openalex"}

    res = refexplorer.foundations(st, region=t["slug"], fetch_fn=fake_fetch)
    assert res["scanned"] == 3
    assert len(res["missing"]) == 2
    assert res["missing"][0]["title"] == "Missing Landmark"
    assert res["missing"][0]["library_count"] == 2
    assert len(res["in_library"]) == 1
    assert res["in_library"][0]["in_library"] == p3["id"]
    assert res["in_library"][0]["library_count"] == 2

    # Second call uses disk cache for cached papers (no duplicate fetch for a & b)
    calls.clear()
    res2 = refexplorer.foundations(st, region=t["slug"], fetch_fn=fake_fetch)
    assert res2["missing"][0]["title"] == "Missing Landmark"
    assert "10.1000/a" not in calls and "10.1000/b" not in calls

    # Multi-hop lineage on an external paper (not in library)
    lin = refexplorer.lineage(st, doi="10.1000/landmark", title="Missing Landmark", fetch_fn=fake_fetch)
    assert lin["in_library"] is None
    assert lin["references"][0]["title"] == "Even Older Root"
    assert lin["citations"][0]["in_library"] == p1["id"]


def test_refexplorer_routes(tmp_path, monkeypatch):
    from research_brain import server
    monkeypatch.setattr(server, "store", store_mod.Store(tmp_path / "vault"))
    # Re-install routes bound to this temporary store on a fresh app
    from fastapi import FastAPI
    app = FastAPI()
    st = server.store
    p = st.create({"title": "Sheath paper", "type": "paper", "doi": "10.1000/sheath", "year": 2024})
    st.text_path(p["id"]).parent.mkdir(parents=True, exist_ok=True)
    st.text_path(p["id"]).write_text(
        "[[page 1]]\nWe follow Boyd (2015) for the sheath boundary condition.\n",
        encoding="utf-8",
    )
    refexplorer.install(app, store=st, root_of=lambda n: n["id"],
                        fulltext=lambda nid: st.text_path(nid).read_text(encoding="utf-8") if st.text_path(nid).exists() else "")
    client = TestClient(app)
    r = client.post(f"/api/notes/{p['id']}/citation-context", json={"authors": ["I. Boyd"], "year": 2015})
    assert r.status_code == 200
    body = r.json()
    assert body["has_text"] is True
    assert len(body["hits"]) == 1 and body["hits"][0]["page"] == 1
    assert "Boyd (2015)" in body["hits"][0]["snippet"]
