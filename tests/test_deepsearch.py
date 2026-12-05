"""Deep research and deep novelty checks (app/deepsearch.py, run through app/novelty.py): many searches on every
index, every abstract screened by the AI, new searches in the field's words, citations followed round after round
until saturation, the best papers read in full, a report with citations, a log of everything examined, and Stop."""
from __future__ import annotations

import json
import re
import threading

from test_questions import library, paper, server  # noqa: F401

TOPIC_T = "Breathing mode oscillations in Hall thrusters"
TOPIC_B = "What drives the breathing mode, how it is modelled and how it can be suppressed."

ON = [paper(f"Breathing mode study {i}", f"Hall thruster breathing mode oscillations, measurement {i}.", doi=f"10.1/on{i}", year=2010 + i)
      for i in range(6)]
OFF = [paper(f"Grocery habits {i}", "Shopping and coffee.", doi=f"10.1/off{i}", year=2020) for i in range(4)]
REFINED = paper("Ionization instability in E x B discharges", "Predator prey ionization oscillation model of Hall thrusters.",
                doi="10.1/refined", year=2018)
REF = paper("Classic low-frequency oscillation model", "Fife's predator prey model of breathing mode in Hall thrusters.",
            doi="10.1/ref", year=1998)
CITING = paper("Suppressing breathing mode with feedback control", "Feedback control of Hall thruster breathing mode.",
               doi="10.1/citing", year=2024)
DEEPER = paper("Breathing mode in magnetically shielded thrusters", "Magnetic shielding and breathing mode oscillations.",
               doi="10.1/deeper", year=2025)


def sources(calls):
    def idx(query, since, limit=25):
        calls.append((query, limit))
        if "ionization" in query.lower():
            return [REFINED]
        return list(ON + OFF)
    return {"FakeIndex": idx, "OtherIndex": lambda q, since: list(ON[:2])}


def cites(calls):
    def c(p, direction, limit=10):
        calls.append((p["title"], direction, limit))
        if direction == "references":
            return [REF]
        if p["doi"] == "10.1/citing":
            return [DEEPER]
        return [CITING] if p["doi"].startswith("10.1/on") else []
    return c


def read(p, store=None):
    if p.get("doi") == "10.1/on0":
        return "", "no free copy found"
    return f"Full text of {p['title']}. We find the breathing mode at 20 kHz. " * 40, "preprint on arXiv"


class AI:
    """A fake AI agent: screens by keywords, proposes one refined search, writes notes and a cited report."""

    def __init__(self):
        self.calls: list[str] = []
        self.lock = threading.Lock()

    def __call__(self, instr, ctx):
        with self.lock:
            self.calls.append(instr[:40])
        handles = re.findall(r"^(?:\[)?(P\d+)[.\]]? (.+?) \(", ctx, re.M)
        if instr.startswith("On stdin: a research TOPIC, its numbered ASPECTS, and PAPERS"):
            return json.dumps({"papers": [{"paper": h, "rel": "no" if "Grocery" in t else "high", "aspects": [1]}
                                          for h, t in handles]})
        if "Propose new searches" in instr:
            return json.dumps({"queries": ["ionization oscillation predator prey"]})
        if "FULL TEXT" in instr:
            hs = re.findall(r"===== (P\d+):", ctx)
            return json.dumps({"notes": [{"paper": h, "note": "Measured the breathing mode at 20 kHz in full text."} for h in hs]})
        if "Write a research report" in instr:
            hs = re.findall(r"^\[(P\d+)\]", ctx, re.M)
            return "## Overview\nThe breathing mode is an ionization instability [" + hs[0] + "].\n## Where to start reading\n- [" + hs[1] + "]"
        if "judge, from the abstracts" in instr.lower() or "Judge, from the abstracts" in instr:
            hs = re.findall(r"^(P\d+)\. ", ctx, re.M)
            return json.dumps({"papers": [{"paper": h, "overlap": "partial", "parts": [1], "diff": "Studies the mode."} for h in hs]})
        if "IDEA, its numbered PARTS, and the papers a deep search" in instr:
            return json.dumps({"uncovered": "None uses feedback from the plume [P2].", "verdict": "Partly done."})
        return "{}"


def test_deep_research_searches_screens_refines_follows_citations_reads_and_reports(server):
    srv, c = server
    from app import deepsearch, novelty
    calls, ccalls, ai = [], [], AI()
    r = novelty.start(srv.store, note_id="", title=TOPIC_T, idea=TOPIC_B, kind="topic", depth="thorough",
                      parts=[{"name": "Mechanism", "text": "what drives it"}, {"name": "Control", "text": "suppression"}],
                      queries=["hall thruster breathing mode", "low frequency oscillation hall"], online=True,
                      ask=ai, sources=sources(calls), cites=cites(ccalls), read=read, wait=True)
    run = novelty.get(srv.store, r["id"])
    assert run["status"] == "done", run
    assert run["kind"] == "topic" and run["depth"] == "thorough"
    d = deepsearch.DEPTHS["thorough"]
    # every search on every index, asking for the depth's count; then the AI's search in the field's own words
    assert ("hall thruster breathing mode", d["per_query"]) in calls
    assert ("ionization oscillation predator prey", d["per_query"]) in calls
    cov = run["coverage"]
    assert cov["refined"] == ["ionization oscillation predator prey"]
    assert {s["source"] for s in cov["searches"]} == {"FakeIndex", "OtherIndex"}
    assert any(s["stage"] == "the field's own words" for s in cov["searches"])
    # citations both ways, round after round: the paper citing a citing paper is found in round 2
    assert {x[1] for x in ccalls} == {"references", "cited_by"} and all(x[2] in (d["refs"], d["cited"]) for x in ccalls)
    assert len(cov["rounds"]) >= 2 and cov["rounds"][0]["new_relevant"] >= 1
    titles = {p["title"]: p for p in run["papers"]}
    for p in (REFINED, REF, CITING, DEEPER):
        assert p["title"] in titles, (p["title"], list(titles))
    # the AI screened every abstract; off-topic papers aren't in the report
    assert not any(t.startswith("Grocery") for t in titles)
    f = cov["funnel"]
    assert f["screened_by_ai"] == f["found"] and f["relevant"] == len(run["papers"]) == run["counts"]["relevant"]
    # full text: read where a free copy exists, the rest listed as abstract only with the reason
    assert f["read_in_full"] >= 3 and titles[ON[1]["title"]]["note"].startswith("Measured")
    assert titles[ON[1]["title"]]["read_from"] == "preprint on arXiv"
    assert any(u["title"] == ON[0]["title"] and u["why"] == "no free copy found" for u in cov["unread"])
    # the report cites papers by handle, and every handle is a paper in the report (Open / Add to library)
    cited = set(re.findall(r"P\d+", run["report"]))
    assert cited and cited <= {p["handle"] for p in run["papers"]}
    assert run["tokens"] > 0 and run["counts"]["read"] == f["read_in_full"]


def test_deep_novelty_check_judges_with_full_text_and_writes_a_verdict(server):
    srv, c = server
    from app import novelty
    ai = AI()
    r = novelty.start(srv.store, note_id="", title="Feedback suppression of the breathing mode",
                      idea="Suppress Hall thruster breathing mode oscillations with plume feedback control.",
                      parts=[{"name": "Problem", "text": "breathing mode oscillations"}, {"name": "Method", "text": "feedback control"}],
                      queries=["breathing mode feedback"], online=True, depth="exhaustive",
                      ask=ai, sources=sources([]), cites=cites([]), read=read, wait=True)
    run = novelty.get(srv.store, r["id"])
    assert run["status"] == "done" and run["kind"] == "novelty" and run["depth"] == "exhaustive", run
    assert run["verdict"] == "Partly done." and "[P2]" in run["uncovered"]
    judged = [p for p in run["papers"] if p.get("judged")]
    assert judged and all(p["band"] == "partial" and p["why"] for p in judged)
    assert any(p["handle"] == "P2" for p in run["papers"])
    assert run["coverage"]["funnel"]["read_in_full"] >= 1


def test_stop_writes_up_what_was_gathered_and_quick_checks_are_unchanged(server):
    srv, c = server
    from app import novelty
    gate = threading.Event()
    started = threading.Event()

    def slow(query, since, limit=25):
        started.set()
        gate.wait(10)
        return list(ON)
    r = novelty.start(srv.store, note_id="", title=TOPIC_T, idea=TOPIC_B, kind="topic", depth="thorough",
                      parts=[{"name": "Mechanism", "text": "what drives it"}], queries=["breathing mode"], online=True,
                      ask=None, sources={"Slow": slow}, cites=cites([]), read=read)
    assert started.wait(10)
    assert c.post(f"/api/novelty/runs/{r['id']}/stop").json() == {"stopping": True}
    gate.set()
    for _ in range(200):
        run = novelty.get(srv.store, r["id"])
        if run["status"] != "running":
            break
        threading.Event().wait(0.05)
    assert run["status"] == "done" and run["stopped"] is True, run
    assert run["coverage"]["funnel"]["found"] >= len(ON) and run["coverage"]["rounds"] == []
    # no AI: papers are screened on this computer, and there is no report text
    assert run["coverage"]["screened_by_ai"] == 0 and run["report"] == ""
    assert c.post("/api/novelty/runs/nope/stop").status_code == 404
    # a quick check still runs the one-pass check (no coverage log)
    q = novelty.start(srv.store, note_id="", title="Breathing mode", idea="Hall thruster breathing mode oscillations.",
                      parts=[{"name": "Idea", "text": "breathing mode oscillations"}], queries=["breathing mode"],
                      online=True, sources={"F": lambda q, s: list(ON)}, cites=lambda p, d: [], wait=True)
    qr = novelty.get(srv.store, q["id"])
    assert qr["status"] == "done" and qr["depth"] == "quick" and "coverage" not in qr


def test_plan_and_start_over_http_take_kind_and_depth(server):
    srv, c = server
    from app import novelty_api
    novelty_api.ctx.sources = {"F": lambda q, s, limit=25: list(ON)}
    novelty_api.ctx.cites = lambda p, d, limit=10: []
    novelty_api.ctx.read = lambda p, store=None: ("", "no free copy found")
    try:
        bad = c.post("/api/novelty/plan", json={"text": "hm", "kind": "topic"})
        assert bad.status_code == 400 and "subject" in bad.json()["detail"]
        pl = c.post("/api/novelty/plan", json={"text": TOPIC_T, "kind": "topic", "depth": "thorough", "use_ai": False}).json()
        assert pl["parts"] and pl["queries"]
        r = c.post("/api/novelty", json={"text": TOPIC_T, "kind": "topic", "depth": "thorough", "use_ai": False,
                                         "parts": pl["parts"], "queries": pl["queries"]})
        assert r.status_code == 202 and r.json()["run"]["kind"] == "topic" and r.json()["run"]["depth"] == "thorough"
        rid = r.json()["run"]["id"]
        for _ in range(200):
            run = c.get(f"/api/novelty/runs/{rid}").json()
            if run["status"] != "running":
                break
            threading.Event().wait(0.05)
        assert run["status"] == "done", run
        # online lookups are off in tests (RB_METADATA=0): only your library is looked through, and the log says so
        assert run["online"] is False and run["coverage"]["searches"] == [] and "funnel" in run["coverage"]
    finally:
        novelty_api.ctx.sources = novelty_api.ctx.cites = novelty_api.ctx.read = None


def test_a_finished_report_is_checked_for_unknown_handles_and_unsupported_numbers(server):
    """After the report is written (app/citecheck.py, no AI call): [P99] is no paper, and 35 kHz is not in the note
    of the paper it is cited for. Both are kept in the report and listed in report_check; a deep novelty check's
    "what none of them does" is checked the same way."""
    srv, c = server
    from app import novelty

    class Sloppy(AI):
        def __call__(self, instr, ctx):
            if "Write a research report" in instr:
                read = re.findall(r"^\[(P\d+)\] [^\n]*\nNOTE \(full text\)", ctx, re.M)
                return (f"## Overview\nThe breathing mode was measured at 20 kHz [{read[0]}]. Others put it at 35 kHz "
                        f"[{read[0]}], and one study disagrees [P99].")
            if "IDEA, its numbered PARTS, and the papers a deep search" in instr:
                return json.dumps({"uncovered": "None uses plume feedback [P1], except one [P77].", "verdict": "Partly done."})
            return super().__call__(instr, ctx)
    ai = Sloppy()
    r = novelty.start(srv.store, note_id="", title=TOPIC_T, idea=TOPIC_B, kind="topic", depth="thorough",
                      parts=[{"name": "Mechanism", "text": "what drives it"}], queries=["hall thruster breathing mode"],
                      online=True, ask=ai, sources=sources([]), cites=cites([]), read=read, wait=True)
    run = novelty.get(srv.store, r["id"])
    assert run["status"] == "done" and "[P99]" in run["report"] and "35 kHz" in run["report"]
    chk = run["report_check"]
    assert chk["unknown"] == ["P99"] and chk["groups"] == 3
    assert [(x["g"], x["numbers"]) for x in chk["claims"]] == [(1, ["35"])]
    r = novelty.start(srv.store, note_id="", title="Feedback suppression of the breathing mode",
                      idea="Suppress Hall thruster breathing mode oscillations with plume feedback control.",
                      parts=[{"name": "Problem", "text": "breathing mode oscillations"}, {"name": "Method", "text": "feedback control"}],
                      queries=["breathing mode feedback"], online=True, depth="thorough",
                      ask=Sloppy(), sources=sources([]), cites=cites([]), read=read, wait=True)
    run = novelty.get(srv.store, r["id"])
    assert run["status"] == "done" and run["uncovered_check"]["unknown"] == ["P77"], run.get("uncovered_check")
