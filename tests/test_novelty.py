"""Novelty check (app/novelty.py, app/novelty_api.py): search, citations, local bands, the AI's reading, privacy."""
from __future__ import annotations

import json
import time

from test_questions import Recorder, add_question, fake_sources, library, paper, server  # noqa: F401

IDEA_T = "Sparse attention for protein contact map prediction"
IDEA_B = "Use sparse attention transformers to predict protein residue contact maps without multiple sequence alignments."

CLOSE = paper("Sparse attention transformers predict protein contact maps",
              "We use sparse attention transformers to predict protein residue contact maps without multiple sequence alignments.",
              doi="10.1/close", year=2024)
PART = paper("Protein contact map prediction with convolutional networks",
             "Residue contact maps of proteins are predicted from multiple sequence alignments with deep convolutional networks.",
             doi="10.1/part", year=2019)
FAR = paper("Shopping list habits of graduate students", "Groceries, coffee and the weekly budget.", doi="10.1/far", year=2020)
COCITED = paper("Coevolution signals in residue contacts", "Classic statistical coupling analysis.", doi="10.1/cocited", year=2011)
FOLLOW = paper("Sparse attention contact maps for protein design",
               "Building on sparse attention, protein residue contact maps guide design.", doi="10.1/follow", year=2025)


def cites_fake(calls):
    def cites(p, direction):
        calls.append((p["title"], direction))
        if direction == "references":
            return [COCITED]
        return [FOLLOW] if p["doi"] == "10.1/close" else []
    return cites


def test_check_finds_close_work_follows_citations_compares_runs_and_ai_labels_win(server):
    """A check searches each query, bands papers by closeness, follows citations both ways, and a second check
    marks what is new; when the AI reads the closest papers, its labels and verdict win."""
    srv, c = server
    from research_brain import novelty
    q = add_question(c)
    c.post(f"/api/notes/{q['id']}/privacy", json={"private": False})  # a private note's check never goes online
    calls, ccalls = [], []
    kw = dict(note_id=q["id"], title=IDEA_T, idea=IDEA_B,
              parts=[{"name": "Problem", "text": "protein residue contact map prediction"},
                     {"name": "Method", "text": "sparse attention transformers"}],
              queries=["sparse attention protein contact", "protein contact map", ""], online=True,
              sources=fake_sources([CLOSE, PART, FAR], calls), cites=cites_fake(ccalls), wait=True)
    r = novelty.start(srv.store, **kw)
    # each query searched once, the empty one dropped (the searches run in parallel, so in any order)
    assert sorted(x[0] for x in calls) == ["protein contact map", "sparse attention protein contact"]
    run = novelty.get(srv.store, r["id"])
    assert run["status"] == "done", run
    by = {p["title"]: p for p in run["papers"]}
    assert by[CLOSE["title"]]["band"] == "close" and min(by[CLOSE["title"]]["parts"]) >= 1
    assert by[PART["title"]]["band"] in ("partial", "background")
    assert FAR["title"] not in by
    # citations: the reference both seeds share is co-cited; the paper citing the close one is found too
    assert ccalls and {d for _, d in ccalls} == {"references", "cited_by"}
    assert by[COCITED["title"]]["cited_by_seeds"] >= 2 and by[COCITED["title"]]["via"] == ["citations"]
    assert FOLLOW["title"] in by and by[FOLLOW["title"]]["cites_seeds"] == 1
    assert run["counts"]["close"] >= 1 and run["counts"]["examined"] >= 5 and run["counts"]["compared"] is False
    assert run["years"].get("2024") == 1
    # a second check of the same note marks what wasn't there before
    newer = paper("Sparse attention protein contact maps at scale",
                  "Sparse attention transformers predict protein residue contact maps without alignments, at scale.",
                  doi="10.1/new", year=2026)
    r2 = novelty.start(srv.store, **{**kw, "sources": fake_sources([CLOSE, PART, newer], [])})
    run2 = novelty.get(srv.store, r2["id"])
    by2 = {p["title"]: p for p in run2["papers"]}
    assert by2[newer["title"]]["new"] is True, (by2[newer["title"]], run2["counts"])
    assert by2[CLOSE["title"]]["new"] is False
    assert run2["counts"]["compared"] is True and run2["counts"]["new"] >= 1
    assert [x["id"] for x in novelty.runs_for(srv.store, q["id"])] == [r2["id"], r["id"]]
    # the AI reads the closest and its labels win
    asked = []

    def ask(instr, ctx):
        asked.append((instr, ctx))
        handles = {line.split(". ", 1)[1].split(" (")[0]: line.split(".")[0]
                   for line in ctx.splitlines() if line[:1] == "P" and line[1:2].isdigit()}
        return json.dumps({"papers": [{"paper": handles[PART["title"]], "overlap": "close", "parts": [1],
                                       "diff": "Same maps, from alignments."}],
                           "uncovered": "None does it without alignments.", "verdict": "Partly done."})
    r = novelty.start(srv.store, note_id=q["id"], title=IDEA_T, idea=IDEA_B,
                      parts=[{"name": "Problem", "text": "protein contact maps"}, {"name": "Method", "text": "sparse attention"}],
                      queries=["protein contact"], online=True, ask=ask,
                      sources=fake_sources([CLOSE, PART], []), cites=lambda p, d: [], wait=True)
    run = novelty.get(srv.store, r["id"])
    assert len(asked) == 1 and IDEA_B in asked[0][1] and CLOSE["abstract"][:40] in asked[0][1]
    part = next(p for p in run["papers"] if p["title"] == PART["title"])
    assert part["band"] == "close" and part["judged"] and part["why"] == "Same maps, from alignments." and part["parts"][0] == 2
    assert run["uncovered"] == "None does it without alignments." and run["verdict"] == "Partly done."
    assert run["chars_sent"] > 0


def test_plan_parses_the_agent_and_falls_back():
    from research_brain import novelty
    p = novelty.plan(IDEA_T, IDEA_B, lambda i, c: 'Sure: {"parts": [{"name": "Problem", "text": "contact maps"}, '
                                                    '{"name": "Method", "text": "sparse attention"}], '
                                                    '"queries": ["sparse attention contact map", "contact map", "contact map"]}')
    assert p["ai"] and [x["name"] for x in p["parts"]] == ["Problem", "Method"] and p["queries"] == ["sparse attention contact map", "contact map"]
    lp = novelty.plan(IDEA_T, IDEA_B, lambda i, c: "no json here")
    assert lp["ai"] is False and lp["parts"][0]["name"] == "Idea" and "Sparse" in lp["queries"][0]


def _wait(c, rid, s=20):
    t0 = time.monotonic()
    while time.monotonic() - t0 < s:
        run = c.get(f"/api/novelty/runs/{rid}").json()
        if run["status"] != "running":
            return run
        time.sleep(0.05)
    raise AssertionError("the novelty check didn't finish")


def test_api_private_note_typed_idea_and_shareable_note(server, monkeypatch):
    """Through the API: a private note's check stays in the library (no search, no citations, no AI) and its
    run can be listed and deleted; an idea typed in Ask is planned by the agent, searched, and its run id is
    kept with the chat message; a shareable note is searched with the edited queries and read by the agent."""
    srv, c = server
    from research_brain import agents, novelty_api
    monkeypatch.setattr(novelty_api.metadata, "enabled", lambda: True)

    def boom(q, since):
        raise AssertionError("a private note's check searched a paper index")
    monkeypatch.setattr(novelty_api.ctx, "sources", {"boom": boom})
    monkeypatch.setattr(novelty_api.ctx, "cites", lambda p, d: (_ for _ in ()).throw(AssertionError("citations fetched")))
    library(srv, c)
    q = add_question(c)  # questions are private by default
    pl = c.post("/api/novelty/plan", json={"note_id": q["id"]}).json()
    assert pl["online"] is False and "private" in pl["online_why"] and pl["ai"] is False and pl["planned_by_ai"] is False
    r = c.post("/api/novelty", json={"note_id": q["id"], "parts": pl["parts"], "queries": ["should not go"]})
    assert r.status_code == 202, r.text
    rid = r.json()["run"]["id"]
    assert r.json()["run"]["queries"] == []
    run = _wait(c, rid)
    assert run["status"] == "done" and run["online"] is False
    assert all(p["via"] == ["library"] and p["library_id"] for p in run["papers"])
    assert c.get(f"/api/novelty?note_id={q['id']}").json()["runs"][0]["id"] == rid
    assert c.delete(f"/api/novelty/runs/{rid}").status_code == 200
    assert c.get(f"/api/novelty/runs/{rid}").status_code == 404

    calls = []
    monkeypatch.setattr(novelty_api.ctx, "sources", fake_sources([CLOSE, PART], calls))
    monkeypatch.setattr(novelty_api.ctx, "cites", lambda p, d: [])
    fb = Recorder(replies=['{"parts": [{"name": "Problem", "text": "protein contact maps"}, {"name": "Method", "text": "sparse attention"}],'
                           ' "queries": ["sparse attention contact map"]}',
                           '{"papers": [], "uncovered": "Nothing without alignments.", "verdict": "Partly done."}'])
    agents.register(fb)
    agents.set_active(fb.id)
    try:
        # novelty mode in Ask: no note, the idea is what was typed; the run is kept with the conversation
        assert c.post("/api/novelty/plan", json={"text": "short"}).status_code == 400
        pl = c.post("/api/novelty/plan", json={"text": IDEA_B}).json()
        assert pl["typed"] and pl["online"] and pl["ai"] and pl["planned_by_ai"] and pl["idea"] == IDEA_B and pl["title"] == ""
        r = c.post("/api/novelty", json={"text": IDEA_B, "parts": pl["parts"], "queries": pl["queries"]})
        assert r.status_code == 202, r.text
        run = _wait(c, r.json()["run"]["id"])
        assert run["status"] == "done" and run["note_id"] == "" and run["verdict"] == "Partly done."
        assert [x[0] for x in calls] == ["sparse attention contact map"]
        assert any(p["title"] == CLOSE["title"] for p in run["papers"])
        # the chat keeps the run id with the message (and nothing else unknown)
        c.put("/api/chats/library", json={"messages": [{"role": "user", "content": IDEA_B},
                                                      {"role": "assistant", "content": "Novelty check: 1 very close", "novelty": run["id"]},
                                                      {"role": "assistant", "content": "x", "novelty": "../../etc"}], "title": "t"})
        msgs = c.get("/api/chats/library").json()["messages"]
        assert msgs[1].get("novelty") == run["id"] and "novelty" not in msgs[2]

        # a shareable note: searched with the edited queries, and the agent plans and reads
        c.post(f"/api/notes/{q['id']}/privacy", json={"private": False})
        calls.clear()
        n0 = len(fb.prompts)
        fb.replies = ['{"parts": [{"name": "Problem", "text": "protein contact maps"}], "queries": ["protein contact map"]}',
                      '{"papers": [], "uncovered": "Nothing found does it.", "verdict": "Looks open."}']
        pl = c.post("/api/novelty/plan", json={"note_id": q["id"], "text": IDEA_B}).json()
        assert pl["online"] and pl["ai"] and pl["planned_by_ai"] and pl["queries"] == ["protein contact map"]
        assert pl["from_selection"] and pl["idea"] == IDEA_B and IDEA_B in fb.prompts[n0]
        r = c.post("/api/novelty", json={"note_id": q["id"], "text": IDEA_B, "parts": pl["parts"], "queries": ["edited words"]})
        run = _wait(c, r.json()["run"]["id"])
        assert run["status"] == "done" and [x[0] for x in calls] == ["edited words"]
        assert run["uncovered"] == "Nothing found does it." and len(fb.prompts) == n0 + 2
        assert c.post("/api/novelty/plan", json={"note_id": q["id"], "text": "x"}).status_code in (200, 400)
    finally:
        agents.unregister(fb.id)


def test_private_library_papers_are_compared_but_never_sent_to_the_ai(server):
    srv, c = server
    from research_brain import novelty
    secret = c.post("/api/notes", json={"type": "paper", "title": "Sparse attention for protein contact maps, our draft",
                                        "abstract": "SECRET sparse attention protein residue contact maps without alignments."}).json()
    c.post(f"/api/notes/{secret['id']}/privacy", json={"private": True})
    c.post("/api/notes", json={"type": "paper", "title": CLOSE["title"], "abstract": "PUBLIC " + CLOSE["abstract"]})
    asked = []
    r = novelty.start(srv.store, note_id="", title="", idea=IDEA_B, parts=[{"name": "Idea", "text": IDEA_B}], queries=[],
                      online=False, ask=lambda i, ctx: asked.append(ctx) or "{}", wait=True)
    run = novelty.get(srv.store, r["id"])
    assert any(p["library_id"] == secret["id"] for p in run["papers"])
    assert asked and "PUBLIC" in asked[0] and all("SECRET" not in x for x in asked)


def test_a_check_that_stopped_asking_online_says_why(tmp_path, monkeypatch):
    from research_brain import novelty as N
    from research_brain import privacy
    from research_brain.store import Store
    s = Store(tmp_path / "v")
    monkeypatch.setattr(privacy, "_store", None)   # (the other tests' store is back afterwards)
    privacy.configure(s)
    n = s.create({"type": "note", "title": "Idea", "private": False})["id"]
    r = {"note_id": n}
    assert "turned off" in N._went_offline(s, r)
    s.update(n, {"private": True})
    assert "private now" in N._went_offline(s, r)
    s.delete(n)
    assert "was deleted" in N._went_offline(s, r) and "private" not in N._went_offline(s, r)


def test_a_check_that_ends_while_it_is_read_is_not_reported_as_stopped(tmp_path, monkeypatch):
    """The run is read from the file, and then whether it is running: a check that finished in between (saved
    as done after the read) looked "running" in the file but not running, so it read as stopped by a restart,
    an error, at the moment it finished (seen on a CI runner). RUNNING is now looked at before the read."""
    from types import SimpleNamespace
    from research_brain import novelty
    store = SimpleNamespace(root=str(tmp_path))
    rid = "r-race"
    novelty._save(store, {"runs": [{"id": rid, "note_id": "n", "status": "running", "error": ""}]})
    novelty.RUNNING.add(rid)
    real = novelty.load

    def load_then_finish(s):
        data = real(s)                 # the stale copy: still "running"
        novelty.RUNNING.discard(rid)   # the check ends right after the read
        return data
    monkeypatch.setattr(novelty, "load", load_then_finish)
    try:
        assert novelty.get(store, rid)["status"] == "running"
        novelty.RUNNING.add(rid)
        assert novelty.runs_for(store, "n")[0]["status"] == "running"
        novelty.RUNNING.add(rid)
        assert novelty.all_runs(store)[0]["status"] == "running"
    finally:
        novelty.RUNNING.discard(rid)
    # a run really left "running" by a restart still reads as stopped
    monkeypatch.setattr(novelty, "load", real)
    assert novelty.get(store, rid)["status"] == "error"
