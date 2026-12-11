"""Deep research and deep novelty checks (app/deepsearch.py, run through app/novelty.py): many searches on every
index, every abstract screened by the AI, new searches in the field's words, citations followed round after round
until saturation, the best papers read in full, a report with citations, a log of everything examined, and Stop."""
from __future__ import annotations

import json
import re
import threading

import pytest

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
    from research_brain import deepsearch, novelty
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
    from research_brain import novelty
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
    from research_brain import novelty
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
    from research_brain import novelty_api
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
    from research_brain import novelty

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


# ---------------------------------------------------------------- the run record for a methods section (app/runrecord.py)
def _counted_cites(got):
    inner = cites([])

    def c(p, direction, limit=10):
        out = inner(p, direction, limit)
        got.extend(out[:limit])
        return out
    return c


def test_a_deep_run_keeps_a_record_and_its_export_carries_the_stored_numbers(server):
    """Every search with its index and the time it was sent, the records before and after duplicates were removed,
    each screening pass and citation round, the model and the app's version are kept on the run; the methods
    paragraph, the flow table and the data files say exactly those numbers."""
    import csv
    import datetime as dt
    import io

    import research_brain
    from research_brain import deepsearch, novelty, runrecord
    srv, c = server
    calls, cited, ai = [], [], AI()
    r = novelty.start(srv.store, note_id="", title=TOPIC_T, idea=TOPIC_B, kind="topic", depth="thorough",
                      parts=[{"name": "Mechanism", "text": "what drives it"}, {"name": "Control", "text": "suppression"}],
                      queries=["hall thruster breathing mode", "low frequency oscillation hall"], online=True,
                      ask=ai, sources=sources(calls), cites=_counted_cites(cited), read=read, wait=True,
                      model={"agent": "Test Agent", "agent_id": "test", "model": "screener-1"})
    run = novelty.get(srv.store, r["id"])
    assert run["status"] == "done", run
    cov, f = run["coverage"], run["coverage"]["funnel"]
    d = deepsearch.DEPTHS["thorough"]
    # what the fake indexes returned, counted here and not by the app: 2 searches of 10 + 2 records, the AI's own
    # search 1 + 2, every record the fake citation index returned, and the papers already in the library
    library = sum(1 for n in srv.store.all() if n.get("type") == "paper")
    searched = 2 * (len(ON + OFF) + 2) + (1 + 2)
    unique = {p["doi"] for p in ON + OFF + [REFINED] + cited}
    assert cov["records"] == {"library": library, "searches": searched, "citations": len(cited), "dropped": 0}
    assert f["found"] == library + len(unique)
    # each search: its index, when it was sent (UTC, inside the run), how many it asked for, returned, took
    assert len(cov["searches"]) == 6
    t0, t1 = dt.datetime.fromisoformat(run["started_at"]), dt.datetime.fromisoformat(run["finished_at"])
    for s in cov["searches"]:
        at = dt.datetime.fromisoformat(s["at"])
        assert at.utcoffset() == dt.timedelta(0) and t0 <= at <= t1, s
        assert s["asked"] == d["per_query"] and s["taken"] == s["found"] == (2 if s["source"] == "OtherIndex" else 1 if "ionization" in s["query"] else 10)
    # every paper was screened in some pass, and a pass says how many it kept and excluded
    assert sum(x["screened"] for x in cov["screens"]) == f["found"] == f["screened_by_ai"] + f["screened_locally"]
    assert sum(x["excluded"] for x in cov["screens"]) == f["excluded"] == len(OFF) and f["excluded_by_ai"] == len(OFF)
    assert sum(x["kept"] for x in cov["screens"]) == f["relevant"] == f["found"] - f["excluded"]
    assert [x["stage"] for x in cov["screens"]][:2] == ["your searches", "the field's own words"]
    assert sum(x["records"] for x in cov["rounds"]) == len(cited) and all(dt.datetime.fromisoformat(x["at"]) for x in cov["rounds"])
    assert cov["full_text"]["sought"] == f["read_in_full"] + cov["full_text"]["not_retrieved"] and cov["full_text"]["not_retrieved"] == 1
    assert run["record"]["app_version"] == research_brain.__version__ and run["record"]["screening"]["model"]["model"] == "screener-1"
    assert run["record"]["filters"]["since"] == deepsearch.SINCE.isoformat() and set(run["record"]["filters"]["by_source"]) == {"FakeIndex", "OtherIndex"}

    # ---- the record: nothing counted again, nothing missing
    rec = runrecord.record(run)
    assert rec["not_recorded"] == [], rec["not_recorded"]
    n = rec["counts"]
    assert n["records"] == {"from_searches": searched, "from_library": library, "from_citations": len(cited),
                            "identified": library + searched + len(cited), "dropped_no_title_or_own_paper": 0,
                            "duplicates_removed": library + searched + len(cited) - f["found"], "unique": f["found"]}
    assert n["screening"]["by_ai"] == f["screened_by_ai"] and n["screening"]["locally"] == f["screened_locally"]
    assert n["screening"]["excluded"] == f["excluded"] and n["screening"]["relevant"] == f["relevant"] and n["screening"]["directly_on_topic"] == f["high"]
    assert n["full_text"] == {"sought": cov["full_text"]["sought"], "not_retrieved": 1, "read_in_full": f["read_in_full"],
                              "most_relevant_from_abstract_only": f["abstract_only"]}
    handles = {p["handle"] for p in run["papers"]}
    assert n["outcome"] == {"kind": "report", "relevant_listed": run["counts"]["relevant"],
                            "cited_in_report": len(set(re.findall(r"P\d+", run["report"])) & handles)}
    assert [(q["query"], q["source"], q["sent_at"], q["returned"], q["new"]) for q in rec["queries"]] == \
        [(s["query"], s["source"], s["at"], s["found"], s["new"]) for s in cov["searches"]]
    assert rec["queries_added_by_ai"] == ["ionization oscillation predator prey"] and len(rec["read_in_full"]) == f["read_in_full"]
    assert [(x["round"], x["followed"], x["records"], x["new"], x["new_relevant"]) for x in rec["citation_rounds"]] == \
        [(x["round"], x["seeds"], x["records"], x["found"], x["new_relevant"]) for x in cov["rounds"]]

    # ---- the paragraph says those numbers, in words a methods section can use
    text = runrecord.methods(rec)
    for want in (f"research brain {research_brain.__version__} (Deep research, Thorough depth)",
                 "3 search queries (2 given by the researcher and 1 proposed by the AI model",
                 "sent to FakeIndex and OtherIndex, 6 searches in all, asking for up to 50 results each",
                 f"The searches returned {searched} records, {library} came from the researcher's own library and {len(cited)} from following citations: "
                 f"{n['records']['identified']} records identified",
                 f"After {n['records']['duplicates_removed']} duplicates were removed",
                 f"{f['found']} unique records remained",
                 f"Titles and abstracts of {f['screened_by_ai']} records were screened by an AI model (Test Agent, model screener-1)",
                 f"{f['excluded']} records were excluded as not bearing on the topic",
                 f"{f['relevant']} kept as relevant, {f['high']} of them directly on the topic",
                 f"for {len(cov['rounds'])} rounds (round 1: {cov['rounds'][0]['seeds']} papers followed, {cov['rounds'][0]['records']} records returned",
                 f"Full text was sought for {cov['full_text']['sought']} of the most relevant records; {f['read_in_full']} were read in full",
                 "1 could not be retrieved and was judged from the abstract only",
                 f"published on or after {deepsearch.SINCE.isoformat()}", "UTC)"):
        assert want in text, (want, text)
    assert "not recorded" not in text and "\n" not in text

    # ---- over HTTP: the same numbers in the answer, the Markdown file, the JSON file and the CSV of searches
    got = c.get(f"/api/novelty/runs/{run['id']}/record").json()
    assert got["record"] == rec and got["methods"] == text
    flow = {x["step"]: x["n"] for x in got["flow"]}
    assert flow["Records identified"] == n["records"]["identified"] and flow["Duplicates removed"] == n["records"]["duplicates_removed"]
    assert flow["Unique records"] == f["found"] and flow["Screened by the AI model (title and abstract)"] == f["screened_by_ai"]
    assert flow["Excluded: not bearing on the topic"] == f["excluded"] and flow["Kept as relevant"] == f["relevant"]
    assert flow["Read in full"] == f["read_in_full"] and flow["Full text not retrieved"] == 1
    assert all(isinstance(x["n"], int) for x in got["flow"]), got["flow"]
    rows = [[cell.strip() for cell in line.strip("|").split("|")] for line in got["flow_markdown"].splitlines()[2:]]
    assert {r_[1]: r_[2] for r_ in rows} == {k: str(v) for k, v in flow.items()}
    md = c.get(f"/api/novelty/runs/{run['id']}/record?format=md")
    assert md.status_code == 200 and md.headers["content-type"].startswith("text/markdown")
    assert re.fullmatch(r'attachment; filename="search-record-\d{4}-\d\d-\d\d-\w+\.md"', md.headers["content-disposition"])
    assert text in md.text and got["flow_markdown"] in md.text and "## Citation rounds" in md.text and "## Searches" in md.text
    data = json.loads(c.get(f"/api/novelty/runs/{run['id']}/record?format=json").text)
    assert data["counts"] == n and data["queries"] == rec["queries"] and data["flow"] == got["flow"] and data["methods"] == text
    table = list(csv.DictReader(io.StringIO(c.get(f"/api/novelty/runs/{run['id']}/record?format=csv").text)))
    assert [(x["query"], x["source"], x["sent_at_utc"], int(x["asked"]), int(x["returned"]), int(x["taken"]), int(x["new_records"])) for x in table] == \
        [(s["query"], s["source"], s["at"], s["asked"], s["found"], s["taken"], s["new"]) for s in cov["searches"]]
    assert c.get(f"/api/novelty/runs/{run['id']}/record?format=pdf").status_code == 400
    assert c.get("/api/novelty/runs/nope/record").status_code == 404


def test_the_record_of_an_older_run_says_what_was_not_recorded_and_invents_no_count(server):
    """A deep run made before records were kept has its searches and its funnel, and nothing else: the export shows
    those and says "not recorded" for the rest. A quick check has no record at all."""
    from research_brain import novelty, runrecord
    srv, c = server
    old = {"id": "old1", "kind": "topic", "depth": "thorough", "note_id": "", "status": "done", "online": True, "ai": True,
           "title": "", "idea": "Breathing mode in Hall thrusters", "started_at": "2026-11-03T10:00:00+00:00",
           "finished_at": "2026-11-03T10:14:00+00:00", "examined": 820, "errors": [], "stopped": False, "parts": [], "queries": ["hall thruster breathing mode"],
           "counts": {"examined": 820, "relevant": 3, "high": 3, "some": 0, "read": 2}, "report": "Overview [P1].",
           "papers": [{"title": "A", "handle": "P1"}],
           "coverage": {"funnel": {"found": 820, "from_searches": 600, "from_citations": 200, "screened_by_ai": 500, "screened_locally": 320,
                                   "relevant": 3, "high": 3, "read_in_full": 2, "abstract_only": 1},
                        "sources": ["OpenAlex"], "saturated": True, "refined": [],
                        "searches": [{"query": "hall thruster breathing mode", "source": "OpenAlex", "found": 50, "new": 50, "error": "", "stage": "your searches"}],
                        "rounds": [{"round": 1, "seeds": 12, "found": 150, "new_relevant": 9}], "read": [], "unread": [], "errors": []}}
    quick = {"id": "quick1", "kind": "novelty", "depth": "quick", "note_id": "", "status": "done", "counts": {}, "papers": []}
    with novelty._lock:
        data = novelty.load(srv.store)
        data["runs"] = [old, quick] + data["runs"]
        novelty._save(srv.store, data)
    got = c.get("/api/novelty/runs/old1/record").json()
    rec, n = got["record"], got["record"]["counts"]
    # what the run has is shown as it is
    assert n["records"]["unique"] == 820 and n["screening"]["by_ai"] == 500 and n["screening"]["locally"] == 320
    assert n["screening"]["relevant"] == 3 and n["full_text"]["read_in_full"] == 2 and n["outcome"]["cited_in_report"] == 1
    assert rec["queries"][0]["returned"] == 50 and rec["citation_rounds"][0]["followed"] == 12
    # what it never kept is null, not a number worked out afterwards (820 - 3 excluded would be a guess)
    assert n["records"]["identified"] is None and n["records"]["duplicates_removed"] is None and n["records"]["from_searches"] is None
    assert n["screening"]["excluded"] is None and n["full_text"]["sought"] is None
    assert rec["queries"][0]["sent_at"] is None and rec["citation_rounds"][0]["records"] is None
    assert rec["app_version"] is None and rec["screening"] is None and rec["filters"] is None and rec["screening_passes"] is None
    for what in ("the time each search was sent", "the number of duplicates removed", "the version of the app",
                 "the AI agent and model that screened", "the number of records excluded at screening"):
        assert what in rec["not_recorded"], rec["not_recorded"]
    text = got["methods"]
    assert "research brain (version not recorded)" in text and "After not recorded duplicates were removed" in text
    assert "an AI model (which one was not recorded)" in text and "Not recorded for this run: " in text
    assert "820 unique records remained" in text and "3 kept as relevant" in text
    flow = {x["step"]: x["n"] for x in got["flow"]}
    assert flow["Unique records"] == 820 and flow["Duplicates removed"] is None and flow["Excluded: not bearing on the topic"] is None
    assert "| Identification | Duplicates removed | not recorded |" in got["flow_markdown"]
    assert "hall thruster breathing mode,OpenAlex,,,50,,50," in c.get("/api/novelty/runs/old1/record?format=csv").text
    assert json.loads(c.get("/api/novelty/runs/old1/record?format=json").text)["counts"]["records"]["duplicates_removed"] is None
    # every number in the paragraph is one the run stored (or part of its dates)
    stored = {820, 600, 200, 500, 320, 3, 2, 1, 50, 12, 150, 9}
    body = text.split(" with research brain", 1)[1]
    assert {int(x.replace(",", "")) for x in re.findall(r"\b\d[\d,]*\b", body)} <= stored, text
    r = c.get("/api/novelty/runs/quick1/record")
    assert r.status_code == 400 and "Deep research" in r.json()["detail"]
    with pytest.raises(ValueError):
        runrecord.record(quick)


def test_the_record_names_the_agent_and_says_when_no_ai_screened(server):
    from research_brain import novelty, runrecord

    class Agent:
        id, name = "nosuch-agent", "Some Agent"
    assert runrecord.model_of(Agent()) == {"agent": "Some Agent", "agent_id": "nosuch-agent", "model": ""} and runrecord.model_of(None) is None
    srv, c = server
    r = novelty.start(srv.store, note_id="", title=TOPIC_T, idea=TOPIC_B, kind="topic", depth="thorough",
                      parts=[{"name": "Mechanism", "text": "what drives it"}], queries=["breathing mode"], online=True,
                      ask=None, sources=sources([]), cites=cites([]), read=read, wait=True, model={"agent": "X", "model": "y"})
    run = novelty.get(srv.store, r["id"])
    rec = runrecord.record(run)
    assert rec["screening"]["by_ai"] is False and rec["screening"]["model"] is None and rec["counts"]["screening"]["by_ai"] == 0
    text = runrecord.methods(rec)
    assert "No AI model screened them" in text and "TF-IDF text similarity" in text and "Test Agent" not in text and "(X," not in text
    assert rec["counts"]["outcome"]["cited_in_report"] is None and "no report was written" in text
