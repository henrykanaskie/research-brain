"""What the research features send out when a note or paper is private, or is made private while they work: the paper
indexes, Semantic Scholar's recommendations and the AI get nothing of it. No network, no AI model."""
from __future__ import annotations

import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import pytest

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


@pytest.mark.parametrize("step", ["screened", "read", "noted"])
def test_a_paper_made_private_while_others_are_screened_or_read_is_not_next(server, monkeypatch, step):
    """The papers of a run go to the AI, and their free copies are fetched, a few at a time: each few are looked at
    again when their turn comes."""
    srv, c = server
    from research_brain import deepsearch, novelty
    for name, value in (("BATCH", 1), ("READ_BATCH", 1), ("AI_WORKERS", 1), ("NET_WORKERS", 1)):
        monkeypatch.setattr(deepsearch, name, value)
    names = ["quokka", "wombat", "numbat", "possum", "bilby"]
    ids = {w: _paper(c, f"Breathing mode {w} draft", "Hall thruster breathing mode oscillations, internal.", f"10.1/{w}") for w in names}
    ai, seen = AI(), []

    def turn(text):
        new = [w for w in names if w in text and w not in seen]
        if new and not seen:  # the first one's turn: the others are made private now
            for w in set(names) - set(new):
                _private(c, ids[w])
        seen.extend(new)

    def ask(instr, ctx):
        if step == ("noted" if "FULL TEXT" in instr else "screened"):
            turn(ctx)
        return ai(instr, ctx)

    def fetch(p, store=None):
        if step == "read" and p.get("library_id"):
            turn(p["title"])
        return read(p)
    r = novelty.start(srv.store, note_id="", title=TOPIC_T, idea=TOPIC_B, kind="topic", depth="thorough", parts=PARTS,
                      queries=["hall thruster breathing mode"], online=True, ask=ask, sources=sources([]), cites=cites([]), read=fetch, wait=True)
    assert novelty.get(srv.store, r["id"])["status"] == "done"
    assert 1 <= len(seen) <= (2 if step == "read" else 1)  # (two papers are fetched at a time)


def test_a_paper_made_private_while_an_idea_is_judged_is_in_no_request_after(server, monkeypatch):
    """An idea is compared with 25 papers at a time, and the verdict is asked for with the close ones of all of them."""
    srv, c = server
    from research_brain import deepsearch, novelty
    monkeypatch.setattr(deepsearch, "AI_WORKERS", 1)
    ids = {f"quokka{i}x": _paper(c, f"Breathing mode quokka{i}x draft", "Hall thruster breathing mode oscillations, internal.", f"10.1/q{i}")
           for i in range(30)}
    ai, asked = AI(), []

    def ask(instr, ctx):
        if "PARTS:" in ctx:
            asked.append({w for w in ids if w in ctx})
            if len(asked) == 1:  # the first 25 are out: all but one of the papers are made private now
                for w in set(ids) - {min(asked[0])}:
                    _private(c, ids[w])
        return ai(instr, ctx)
    r = novelty.start(srv.store, note_id="", title=TOPIC_T, idea=TOPIC_B, kind="novelty", depth="thorough", parts=PARTS,
                      queries=["hall thruster breathing mode"], online=True, ask=ask, sources=sources([]), cites=cites([]), read=read, wait=True)
    assert novelty.get(srv.store, r["id"])["status"] == "done"
    assert len(asked[0]) > 1 and len(asked) > 2 and set().union(*asked[1:]) <= {min(asked[0])}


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
    # nor may it go along as the question's evidence (in its summary and its directions)
    by_id = {n["id"]: n for n in srv.store.all()}
    may = {e["title"]: Q.evidence_allowed(e, by_id) for e in Q.load(srv.store, q["id"])["items"]}
    assert may == {found[0]["title"]: False, found[1]["title"]: True}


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


# ---------------------------------------------------------------- a note made private while its check runs, or before a resume
def _wait(c, rid, s=30):
    t0 = time.monotonic()
    while time.monotonic() - t0 < s:
        run = c.get(f"/api/novelty/runs/{rid}").json()
        if run["status"] != "running":
            return run
        time.sleep(0.05)
    raise AssertionError("the check didn't finish")


@pytest.fixture()
def indexes(server, monkeypatch):
    """The paper indexes, the full texts and the AI of the API, all fakes: `sent` lists what each was asked."""
    from research_brain import novelty_api
    sent, ai = [], AI()
    monkeypatch.setattr(novelty_api.metadata, "enabled", lambda: True)
    note = lambda what, fn: lambda *a, **kw: sent.append(what) or fn(*a, **kw)
    monkeypatch.setattr(novelty_api.ctx, "sources", {k: note("search", f) for k, f in sources([]).items()})
    monkeypatch.setattr(novelty_api.ctx, "cites", note("citations", cites([])))
    monkeypatch.setattr(novelty_api.ctx, "read", note("full text", read))
    monkeypatch.setattr(novelty_api.ctx, "agent", lambda: Recorder())
    monkeypatch.setattr(novelty_api.ctx, "ask", note("AI", lambda i, x, purpose="", srcs=None: ai(i, x)))
    return sent


def _idea(c):
    q = add_question(c)
    _private(c, q["id"], False)
    return q["id"]


@pytest.mark.parametrize("why", ["private", "lookups off"])
def test_resume_asks_the_paper_indexes_nothing_once_the_note_may_not_go_online(server, monkeypatch, indexes, why):
    srv, c = server
    from research_brain import novelty_api
    qid = _idea(c)
    with monkeypatch.context() as m:
        rid = _interrupted(srv, m, "screen", note_id=qid, ask=AI())
    if why == "private":
        _private(c, qid)
    else:
        monkeypatch.setattr(novelty_api.metadata, "enabled", lambda: False)
    r = c.post(f"/api/novelty/runs/{rid}/resume")
    assert r.status_code == 202 and r.json()["online"] is False
    run = _wait(c, rid)
    assert run["status"] == "done", run["error"]
    # nothing at all of a private note; with lookups off the AI still reads what was found
    assert not {"search", "citations"} & set(indexes) and ("AI" in indexes) == (why != "private"), indexes


@pytest.mark.parametrize("depth", ["quick", "thorough"])
@pytest.mark.parametrize("at", ["search", "citations", "AI"])
def test_a_note_made_private_while_its_check_runs_sends_nothing_more(server, monkeypatch, indexes, depth, at):
    """The note is marked private during the first search, citation lookup or AI request: what was already on its
    way is done, nothing after it is sent, and the check ends with what it has and says why."""
    srv, c = server
    from research_brain import novelty_api
    qid = _idea(c)
    lock, sent_after = threading.Lock(), []
    state = {"private": False}

    def watch(what, fn):
        def go(*a, **kw):
            with lock:
                if state["private"] and kw.get("online", True):  # online=False: a full text from the library only
                    sent_after.append(what)
                elif what == at:
                    _private(c, qid)
                    state["private"] = True
            return fn(*a, **kw)
        return go
    cx = novelty_api.ctx
    monkeypatch.setattr(cx, "sources", {k: watch("search", f) for k, f in cx.sources.items()})
    for name, what in (("cites", "citations"), ("read", "full text"), ("ask", "AI")):
        monkeypatch.setattr(cx, name, watch(what, getattr(cx, name)))
    from research_brain import deepsearch, novelty
    monkeypatch.setattr(deepsearch, "NET_WORKERS", 1)
    monkeypatch.setattr(novelty, "ThreadPoolExecutor", lambda max_workers: ThreadPoolExecutor(max_workers=1))
    r = c.post("/api/novelty", json={"note_id": qid, "parts": PARTS, "queries": ["breathing mode", "hall thruster"], "depth": depth})
    run = _wait(c, r.json()["run"]["id"])
    assert state["private"] and sent_after == []
    assert run["status"] == "done" and any("private" in e for e in run["errors"]), run


def test_a_private_notes_deep_check_looks_up_no_free_copies(server, monkeypatch):
    """Full texts come from the library only: which papers are close to a private note is not told to anyone."""
    srv, c = server
    from research_brain import freecopy, novelty
    _paper(c, TOPIC_T + ", a review", TOPIC_B, "10.1/rev")
    asked = []
    monkeypatch.setattr(freecopy, "find", lambda p, *a, **kw: asked.append(p["title"]))
    q = add_question(c)
    r = novelty.start(srv.store, note_id=q["id"], title=TOPIC_T, idea=TOPIC_B, depth="thorough", parts=PARTS, queries=[],
                      online=False, wait=True)
    run = novelty.get(srv.store, r["id"])
    assert run["status"] == "done" and run["counts"]["relevant"] >= 1 and asked == []


def test_a_question_made_private_during_its_searches_is_not_sent_again(server):
    srv, c = server
    from research_brain import questions as Q
    qid, mctx = add_question(c)["id"], matcher(srv).ctx

    def first(fn):
        def go(*a, **kw):
            _private(c, qid)
            return fn(*a, **kw)
        return go
    # Scout: private while the first index answers, so the second isn't asked
    c.put(f"/api/questions/{qid}/reach", json={"reach": "scout"})
    calls = []
    out = Q.scout_scan(mctx, qid, sources={"a": first(lambda q, since: calls.append("a") or []), "b": lambda q, since: calls.append("b") or []})
    assert calls == ["a"] and "private" in out["error"]
    # the AI's search: private while it answers, so its search isn't sent and it isn't asked again
    _private(c, qid, False)
    c.put(f"/api/questions/{qid}/reach", json={"reach": "agent"})

    class Slow(Recorder):
        def ask_stream(self, prompt, **kw):
            _private(c, qid)
            yield from super().ask_stream(prompt, **kw)
    fb, calls = Slow(replies=['{"action": "search", "queries": ["x"]}'] * 9), []
    out = Q.agent_scan(mctx, qid, backend=fb, sources=fake_sources([], calls))
    assert len(fb.prompts) == 1 and calls == [] and "private" in out["error"]


# ---------------------------------------------------------------- searches an AI writes
SECRET_T = "Quokka plume resonance"
COPIED = "anomalous wombat transport saturates once numbat collisions exceed ambipolar losses"


@pytest.fixture()
def local_ai(server):
    """A private note, and a model on this computer that may read private items (the setting is on)."""
    srv, c = server
    from research_brain import privacy
    c.post("/api/notes", json={"type": "note", "title": SECRET_T, "body": f"My idea: {COPIED}."})
    privacy.save_settings(private_ok_for_local_ai=True)

    def make(kind="local-server", replies=()):
        fb = Recorder(replies=replies)
        fb.kind = kind
        return fb
    return make


def test_a_search_an_ai_writes_is_checked_for_private_words(server, local_ai):
    """A model that may read private items can put their words in a search: a private title or eight copied words
    stop it. Words it was given by you may go (a private note of yours may well be called like your topic), and
    an AI that never reads private items isn't stopped by a title it can't have seen."""
    from research_brain.litsearch import ai_search_private as private
    local, cloud = local_ai(), local_ai("cli")
    assert private("quokka plume resonance thrusters", local) and private(COPIED, local) and private(COPIED, cloud)
    assert not private("hall thruster plume", local)
    assert not private("quokka plume resonance thrusters", local, given="TOPIC: Quokka plume resonance in thrusters")
    assert not private("quokka plume resonance thrusters", cloud)
    assert private("quokka plume resonance thrusters")  # which AI isn't known: checked


def test_papers_an_ai_looks_up_in_a_chat_are_searched_without_private_words(server, local_ai, monkeypatch):
    srv, c = server
    from research_brain import scout
    sent = []
    monkeypatch.setattr(scout, "search_openalex", lambda q, since, limit=25: sent.append(q) or [])
    monkeypatch.setattr(scout, "search_arxiv", lambda q, since, limit=25: sent.append(q) or [])
    fb = local_ai()
    monkeypatch.setattr(srv, "_ai_agent", lambda: fb)
    out = srv._papers_block(["quokka plume resonance", "hall thruster plume"], {})
    assert set(sent) == {"hall thruster plume"} and "WASN'T SENT" in out and "quokka plume resonance" in out
    sent.clear()
    assert "WASN'T SENT" in srv._papers_block([COPIED], {}) and sent == []


def test_agent_searches_and_find_papers_send_no_private_words(server, local_ai):
    srv, c = server
    from research_brain import finder
    calls = []
    fb = local_ai(replies=['{"action": "search", "queries": ["quokka plume resonance", "thruster plume modes"]}', '{"action": "done"}'])
    finder.start(srv.store, "plume modes of thrusters", backend=fb, sources=fake_sources([], calls), wait=True)
    assert [x[0] for x in calls] == ["thruster plume modes"] and "not sent" in fb.prompts[1]


def test_deep_searches_own_words_are_checked_too(server, local_ai):
    srv, c = server
    from research_brain import novelty

    class Leaky(AI):
        def __call__(self, instr, ctx):
            return json.dumps({"queries": [SECRET_T, "ionization oscillation"]}) if "Propose new searches" in instr else super().__call__(instr, ctx)
    calls = []
    r = novelty.start(srv.store, note_id="", title=TOPIC_T, idea=TOPIC_B, kind="topic", depth="thorough", parts=PARTS,
                      queries=["hall thruster breathing mode"], online=True, ask=Leaky(), sources=sources(calls),
                      cites=cites([]), read=read, wait=True)
    run = novelty.get(srv.store, r["id"])
    assert {q for q, _ in calls} == {"hall thruster breathing mode", "ionization oscillation"}
    assert run["coverage"]["refined"] == ["ionization oscillation"] and any("private" in e for e in run["errors"])


def test_kept_evidence_on_a_paper_you_made_private_stays_out_of_summaries_and_directions(server, monkeypatch):
    """A published paper kept as evidence, then added to the library and marked private: neither its title nor the
    note written on it goes to the AI, however its arXiv id is written."""
    srv, c = server
    from research_brain import questions as Q
    q = add_question(c)
    c.post(f"/api/notes/{q['id']}/privacy", json={"private": False})
    kept = [("Quokka draft on breathing modes", "2101.00001v2"), ("Open paper on breathing modes", "2101.00002")]
    data = Q.load(srv.store, q["id"])
    data["items"] = [{"id": f"e{i}", "key": f"external:arxiv:{a}", "kind": "external", "title": t, "verdict": "supports",
                      "ref": {"arxiv": a}, "paper": {"title": t, "authors": ["A. Author"], "year": 2021}, "score": 0.5,
                      "snippet": f"Abstract of {t}.", "user_note": f"My remark on {t}.", "found_at": "2026-01-01"}
                     for i, (t, a) in enumerate(kept)]
    Q._save(srv.store, q["id"], data)
    n = c.post("/api/notes", json={"type": "paper", "title": "Renamed in my library", "arxiv": "2101.00001v1"}).json()
    _private(c, n["id"])
    from research_brain import agents
    fb = Recorder(replies=["Summary.", "Directions."])
    agents.register(fb)
    monkeypatch.setattr(agents, "active", lambda: fb)
    r = c.post(f"/api/questions/{q['id']}/summarize")
    assert r.status_code == 200 and (r.json()["used"], r.json()["left_out"]) == (1, 1), r.text
    d = c.post(f"/api/questions/{q['id']}/directions", json={}).json()
    assert d["run"]["used"] == 1 and d["run"]["left_out"] == 1
    assert len(fb.prompts) == 2 and all("Open paper on breathing modes" in p and "Quokka" not in p for p in fb.prompts)
    agents.unregister(fb.id)


def test_a_region_sends_no_recommendation_seed_when_the_privacy_check_fails(server, monkeypatch):
    srv, c = server
    from research_brain import privacy, topics
    by_id = {"a": {"id": "a", "type": "paper", "title": "Draft", "doi": "10.1/a"}}
    t = {"members": ["a"], "dismissed": []}
    assert topics._positives_negatives(t, by_id)[0]

    def broken():
        raise OSError("the index can't be read")
    monkeypatch.setattr(privacy, "private_ids", broken)
    assert topics._positives_negatives(t, by_id) == ([], [])
