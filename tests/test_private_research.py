"""What the research features send out when a note or paper is private, or is made private while they work: the paper
indexes, Semantic Scholar's recommendations and the AI get nothing of it. No network, no AI model."""
from __future__ import annotations

import json

from test_deepsearch import AI, ON, TOPIC_B, TOPIC_T, cites, read, sources
from test_questions import Recorder, add_question, fake_sources, matcher, paper, server  # noqa: F401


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


# ---------------------------------------------------------------- private library papers
PARTS = [{"name": "Mechanism", "text": "what drives the breathing mode"}]


def _paper(c, title, abstract, doi, private=False):
    n = c.post("/api/notes", json={"type": "paper", "title": title, "abstract": abstract, "doi": doi}).json()
    if private:
        _private(c, n["id"])
    return n["id"]


def _private(c, nid, on=True):
    assert c.post(f"/api/notes/{nid}/privacy", json={"private": on}).status_code == 200


def test_a_deep_run_names_no_private_library_paper_to_the_ai_or_the_citation_index(server):
    """A paper marked private is compared here and listed in your report; its title is in no AI request (the one
    asking for new searches included) and its citations aren't followed. So is one marked private half way."""
    srv, c = server
    from research_brain import novelty
    secret = _paper(c, "Breathing mode quokka draft", "Hall thruster breathing mode oscillations, internal.", "10.1/secret", True)
    later = _paper(c, "Breathing mode wombat draft", "Hall thruster breathing mode oscillations, internal too.", "10.1/later")
    ai, cited = AI(), []

    def ask(instr, ctx):
        out = ai(instr, ctx)
        asked.append(ctx)
        if len(asked) == 1:  # the first screening batch is answered: the second paper is made private now
            _private(c, later)
        return out
    asked = []
    r = novelty.start(srv.store, note_id="", title=TOPIC_T, idea=TOPIC_B, kind="topic", depth="thorough", parts=PARTS,
                      queries=["hall thruster breathing mode"], online=True, ask=ask,
                      sources=sources([]), cites=cites(cited), read=read, wait=True)
    run = novelty.get(srv.store, r["id"])
    assert run["status"] == "done" and {secret, later} <= {p.get("library_id") for p in run["papers"]}
    assert any("TITLES" in x for x in asked) and not any("quokka" in x for x in asked)
    assert "wombat" in asked[0] and not any("wombat" in x for x in asked[1:])
    assert cited and not any("quokka" in t or "wombat" in t for t, *_ in cited)


def _interrupted(srv, monkeypatch, step, **kw):
    """A deep run cut off right after `step` was saved: (its id, everything it asked for so far, forgotten)."""
    from research_brain import novelty
    snaps = {}
    monkeypatch.setattr(novelty, "_save_ckpt", lambda store, rid, snap: snaps.setdefault(snap["step"], json.dumps(snap)))
    r = novelty.start(srv.store, title=TOPIC_T, idea=TOPIC_B, depth="thorough", parts=PARTS, online=True, wait=True,
                      queries=["hall thruster breathing mode"], sources=sources([]), cites=cites([]), read=read, **kw)
    monkeypatch.undo()
    novelty._save_ckpt(srv.store, r["id"], json.loads(snaps[step]))
    novelty._update(srv.store, r["id"], status="error", error="Stopped when the app closed.")
    return r["id"]


def test_a_paper_made_private_before_a_run_is_resumed_stays_out_of_it(server, monkeypatch):
    srv, c = server
    from research_brain import novelty
    nid = _paper(c, "Breathing mode quokka draft", "Hall thruster breathing mode oscillations, internal.", "10.1/secret")
    with monkeypatch.context() as m:
        rid = _interrupted(srv, m, "screen", note_id="", kind="topic", ask=AI())
    _private(c, nid)
    ai, asked, cited = AI(), [], []
    run = novelty.resume(srv.store, rid, ask=lambda i, x: asked.append(x) or ai(i, x), sources=sources([]), cites=cites(cited),
                         read=read, wait=True)
    assert run["status"] == "done" and nid in [p.get("library_id") for p in run["papers"]]
    assert asked and cited and not any("quokka" in x for x in asked + [t for t, *_ in cited])


def test_a_quick_check_does_not_follow_a_private_papers_citations(server):
    srv, c = server
    from research_brain import novelty
    _paper(c, ON[0]["title"], ON[0]["abstract"], ON[0]["doi"], True)
    cited, asked = [], []
    novelty.start(srv.store, note_id="", title=TOPIC_T, idea=TOPIC_B, parts=PARTS, queries=["breathing mode"], online=True,
                  ask=lambda i, x: asked.append(x) or "{}", sources={"a": lambda q, since: list(ON[:3])},
                  cites=lambda p, d: cited.append(p["title"]) or [], wait=True)
    assert ON[1]["title"] in cited and ON[0]["title"] not in cited
    assert asked and ON[0]["title"] not in asked[0]


def test_found_papers_that_are_private_in_the_library_are_not_named_to_the_ai(server):
    """The AI's searches are told what was already found or dismissed; a paper that has since been added to the
    library and marked private is left out of that list."""
    srv, c = server
    from research_brain import finder, questions as Q
    found = [paper("Quokka mode in thrusters", "Breathing.", doi="10.1/q"), paper("Open mode in thrusters", "Breathing.", doi="10.1/o")]
    script = ['{"action": "search", "queries": ["x"]}', '{"action": "read", "papers": ["P1", "P2"]}',
              '{"action": "propose", "papers": ["P1", "P2"]}', '{"action": "done"}']
    finder.start(srv.store, "thruster modes", backend=Recorder(replies=list(script)), sources=fake_sources(found, []), wait=True)
    for i in finder.load(srv.store)["items"]:
        finder.set_status(srv.store, i["id"], "dismissed")
    q = add_question(c)
    c.put(f"/api/questions/{q['id']}/reach", json={"reach": "agent"})
    mctx = matcher(srv).ctx
    assert len(Q.agent_scan(mctx, q["id"], backend=Recorder(replies=list(script)), sources=fake_sources(found, []))["added"]) == 2
    _paper(c, found[0]["title"], "Breathing.", "10.1/q", True)
    for go in (lambda fb: finder.start(srv.store, "thruster modes", backend=fb, sources=fake_sources([], []), wait=True),
               lambda fb: Q.agent_scan(mctx, q["id"], backend=fb, sources=fake_sources([], []))):
        fb = Recorder(replies=['{"action": "done"}'])
        go(fb)
        assert found[1]["title"] in fb.prompts[0] and "Quokka" not in fb.prompts[0]


def test_connections_leave_out_a_paper_made_private_between_batches(server, monkeypatch):
    srv, c = server
    from research_brain import connect_api
    ids = [_paper(c, f"Breathing mode {w} study", f"Hall thruster breathing mode {w} oscillations.", f"10.1/{w}")
           for w in ("quokka", "wombat", "numbat", "possum")]
    monkeypatch.setattr(connect_api, "BATCH", 1)
    asked = []

    def ask(instruction, context, purpose, sources):
        asked.append(context)
        if len(asked) == 1:
            _private(c, ids[0])
        return '{"links": []}'
    monkeypatch.setattr(connect_api.ctx, "ask", ask)
    job = {"ids": ids, "links": [], "linked": 0, "checked": 0, "done_batches": 0}
    connect_api._work(job)
    assert len(asked) > 1 and not any("quokka" in x for x in asked[1:])
