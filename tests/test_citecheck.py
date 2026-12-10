"""Citations checked after the answer is written (app/citecheck.py): the page of "[[paper]] p. N" against the
passages that were retrieved (kept, snapped to the passage that says it, or "page unverified"), quotations word
for word by the idea cards' quote lookup, unknown handles and unsupported numbers or wording in a deep research
report, and the JSON reply of the deep search's screening (app/novelty.py _json_obj).

Run:  .venv/bin/python -m pytest -q tests/test_citecheck.py
"""
from __future__ import annotations

import base64
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from research_brain import citecheck  # noqa: E402

P4 = ("We measured a breathing mode resonance at 23.7 kHz in the zirconium lined channel, caused by cathode "
      "coupling to the discharge current.")
P2 = "Anomalous electron transport across the magnetic field is modelled with a Bohm coefficient of 1/16."
P9 = "Erosion of the boron nitride walls limits thruster lifetime to about 8000 hours without magnetic shielding."
FULL = f"[[page 1]]\nIntroduction to Hall thrusters and their plume.\n\n[[page 2]]\n{P2}\n\n[[page 3]]\nMethods.\n\n" \
       f"[[page 4]]\n{P4}\n\n[[page 5]]\nDiscussion of neutral flow.\n\n[[page 9]]\n{P9}\n"
PASSAGES = [{"id": "hall", "page": 4, "text": P4}, {"id": "hall", "page": 2, "text": P2},
            {"id": "frag1", "page": 4, "text": "Quoted passage: cathode coupling"}]


def check(answer, passages=PASSAGES, full=FULL):
    roots = {"hall": "hall", "frag1": "hall", "Hall paper": "hall", "notes": "notes"}
    return citecheck.check_answer(answer, passages, resolve=lambda t: roots.get(t),
                                  fulltext=lambda nid: full if nid == "hall" else "")


# ---------------------------------------------------------------- pages
def test_a_cited_page_that_was_retrieved_is_fine_and_reports_nothing():
    res = check("The resonance sits at 23.7 kHz from cathode coupling [[hall]] p. 4. Transport is Bohm-like [[hall]], p. 2.")
    assert res == {"checked": 2, "cites": []}
    assert check("No citations here.") == {}
    assert check("Only a paper, no page: [[hall]].") == {}


def test_a_wrong_page_snaps_to_the_retrieved_passage_that_says_it():
    res = check("They measured a breathing mode resonance at 23.7 kHz caused by cathode coupling [[hall]] p. 3.")
    assert res["cites"] == [{"id": "hall", "page": "3", "n": 0, "status": "moved", "to": 4,
                             "why": "the passage read from that page says it"}]
    # the same through a fragment of the paper and through its title: the paper's pages
    res = check("The resonance at 23.7 kHz comes from cathode coupling to the discharge [[frag1]] (p. 5). "
                "The breathing mode resonance was measured at 23.7 kHz in the zirconium channel [[Hall paper]] p. 5.")
    assert [(c["id"], c["page"], c["n"], c["status"], c.get("to")) for c in res["cites"]] == \
        [("hall", "5", 0, "moved", 4), ("hall", "5", 1, "moved", 4)]


def test_a_page_not_retrieved_stands_when_the_papers_own_page_says_it():
    """The paper was sent whole, or the page was read in full: page 9 is not among the passages, its text says it."""
    res = check("Wall erosion of the boron nitride limits the thruster lifetime to about 8000 hours [[hall]] p. 9.")
    assert res == {"checked": 1, "cites": []}


def test_a_page_nothing_supports_is_page_unverified():
    res = check("The thruster reached a specific impulse of 4100 seconds with krypton propellant [[hall]] p. 5.")
    assert [(c["page"], c["status"]) for c in res["cites"]] == [("5", "unverified")]
    assert "not among the passages read" in res["cites"][0]["why"]
    # a page the paper does not have
    res = check("The thruster reached a specific impulse of 4100 seconds with krypton propellant [[hall]] p. 77.")
    assert res["cites"][0]["status"] == "unverified" and res["cites"][0]["why"] == "the paper has no such page"
    # a note with no pages at all
    res = check("My notes say the anode doubles as the gas distributor for xenon [[notes]] p. 2.", passages=[])
    assert res["cites"][0]["status"] == "unverified" and "no page numbers" in res["cites"][0]["why"]


def test_each_citation_is_found_again_by_paper_page_and_order_and_code_is_skipped():
    answer = ("The resonance at 23.7 kHz comes from cathode coupling [[hall]] p. 4.\n\n"
              "```\nnot a citation [[hall]] p. 5\n```\n\n"
              "- Krypton gave a specific impulse of 4100 seconds in the tests [[hall]] p. 5.\n"
              "- A Bohm coefficient of 1/16 models the anomalous electron transport [[hall]] p. 5.\n"
              "- An unknown paper [[nope]] p. 5 is left to the page (it shows as unresolved).")
    res = check(answer)
    assert res["checked"] == 3
    assert [(c["page"], c["n"], c["status"], c.get("to")) for c in res["cites"]] == \
        [("5", 0, "unverified", None), ("5", 1, "moved", 2)]


def test_the_claim_is_the_sentence_the_citation_ends_or_begins():
    block = "Transport is anomalous [[hall]] p. 2. The resonance sits at 23.7 kHz [[hall]] p. 4."
    m = list(citecheck.CITE_RE.finditer(block))
    assert citecheck.claim_at(block, m[1].start(), m[1].end()) == "The resonance sits at 23.7 kHz"
    block = "[[hall]] p. 4 reports a resonance at 23.7 kHz. Later work disagrees."
    m = list(citecheck.CITE_RE.finditer(block))
    assert citecheck.claim_at(block, m[0].start(), m[0].end()) == "reports a resonance at 23.7 kHz."


# ---------------------------------------------------------------- quotations
def test_a_quotation_must_be_in_the_cited_paper_word_for_word():
    good = 'The authors write "a breathing mode resonance at 23.7 kHz in the zirconium lined channel" [[hall]] p. 4.'
    assert check(good) == {"checked": 1, "cites": []}
    # case, dashes and punctuation do not matter; an ellipsis joins two parts that are both there
    loose = 'They report “A breathing-mode resonance at 23.7 kHz … caused by cathode coupling” [[hall]] p. 4.'
    assert check(loose)["cites"] == []
    bad = 'The authors write "a breathing mode resonance near 24 kHz in the titanium channel" [[hall]] p. 4.'
    res = check(bad)
    assert res["cites"] == [{"id": "hall", "page": "4", "n": 0, "status": "ok", "why": "", "quote": "unverified",
                             "quote_text": "a breathing mode resonance near 24 kHz in the titanium channel"}]
    # close is not word for word: the idea cards' fuzzy match is not used here
    near = 'The authors write "a breathing mode resonance at 23.7 kHz in the zirconium coated channel" [[hall]] p. 4.'
    assert check(near)["cites"][0]["quote"] == "unverified"


def test_a_quotation_found_on_another_page_moves_the_citation_there():
    res = check('The paper says "modelled with a Bohm coefficient of 1/16" [[hall]] p. 9.')
    assert res["cites"] == [{"id": "hall", "page": "9", "n": 0, "status": "moved", "to": 2,
                             "why": "the quoted words are on that page"}]


def test_quotations_without_a_page_short_ones_and_block_quotes():
    # a citation with no page still has its quotation checked
    res = check('Their phrase was "the thruster never oscillated at any frequency" [[hall]].')
    assert res["checked"] == 1 and res["cites"][0]["page"] == "" and res["cites"][0]["quote"] == "unverified"
    # a term in quotation marks is not a passage; a quotation with no citation is nobody's
    assert check('The so called "breathing mode" matters [[hall]] p. 4.')["cites"] == []
    assert check('Someone once said "nothing in this sentence is cited at all".') == {}
    res = check("> the thruster never oscillated at any frequency in our tests [[hall]] p. 4")
    assert res["cites"][0]["quote"] == "unverified"
    assert check("> We measured a breathing mode resonance at 23.7 kHz [[hall]] p. 4")["cites"] == []


def test_the_quote_check_is_the_idea_cards_lookup():
    """find_quote calls app/cards.py PaperText.locate (the validation idea cards use), without its fuzzy step."""
    from research_brain import cards
    pt = cards.PaperText(FULL)
    assert citecheck.find_quote("resonance at 23.7 kHz", pt)["page"] == 4
    assert citecheck.find_quote("resonance at 23.7 kHz in the zirconium coated channel, caused by", pt) is None
    assert pt.locate("resonance at 23.7 kHz in the zirconium coated channel, caused by") is not None  # fuzzy: cards accept it


def test_the_check_kept_with_a_saved_conversation_is_bounded():
    kept = citecheck.clean_check({"checked": 2, "cites": [
        {"id": "hall", "page": "3", "n": 0, "status": "moved", "to": 4, "why": "x" * 900, "extra": "<script>"},
        {"id": "hall", "page": "5", "n": 1, "status": "unverified", "quote": "unverified", "quote_text": "q"},
        {"id": 5, "status": "moved"}, {"id": "a", "status": "nonsense"}, "junk"]})
    assert [c["status"] for c in kept["cites"]] == ["moved", "unverified"]
    assert set(kept["cites"][0]) == {"id", "page", "n", "status", "why", "to"} and len(kept["cites"][0]["why"]) == 200
    assert citecheck.clean_check({"cites": []}) == {} and citecheck.clean_check("no") == {}


# ---------------------------------------------------------------- deep research reports
PAPERS = [{"handle": "P1", "title": "Breathing mode in Hall thrusters", "year": 2011,
           "note": "Measured the breathing mode at 20 kHz; a predator prey ionization model reproduces it."},
          {"handle": "P2", "title": "Feedback control of discharge oscillations", "year": 2019,
           "abstract": "Feedback control of the discharge voltage reduces the oscillation amplitude by 62%."},
          {"handle": "P3", "title": "Magnetic shielding and wall erosion", "year": 2014, "abstract": "Erosion falls 1,000 fold."}]


def report_check(report):
    return citecheck.check_report(report, citecheck.paper_texts(PAPERS))


def test_a_report_with_known_handles_and_supported_claims_has_no_flags():
    res = report_check("## Overview\nThe breathing mode sits near 20 kHz and follows a predator prey ionization model [P1]. "
                       "Feedback control cut the oscillation amplitude by 62% [P2].\n\n"
                       "## Where to start reading\n1. Start with shielding, where erosion falls 1000 fold [P3].\n- [P1, P2]")
    assert res == {"groups": 4, "unknown": [], "claims": []}
    assert report_check("No handles at all.") == {}


def test_unknown_handles_are_listed():
    res = report_check("The mode is an ionization instability [P1, P99]. Others disagree [P7; P2].\n\n`[P55]` in code is skipped.")
    assert res["unknown"] == ["P99", "P7"] and res["groups"] == 2


def test_a_number_that_is_not_in_the_cited_abstract_or_note_is_flagged():
    res = report_check("The breathing mode was measured at 35 kHz [P1]. Feedback control reduced the amplitude by 62% [P2], "
                       "and by 80% in later work [P2].")
    assert [(c["g"], c["handles"], c["numbers"]) for c in res["claims"]] == [(0, ["P1"], ["35"]), (2, ["P2"], ["80%"])]
    # a rounded number, a year and a count are not flagged; one cited paper having the number is enough
    ok = report_check("Roughly 60% lower amplitude was reported in 2019 across 3 campaigns [P2]. "
                      "The mode sits at 20 kHz [P2, P1].")
    assert ok["claims"] == []


def test_wording_that_is_nowhere_in_the_cited_paper_is_flagged_and_nothing_is_removed():
    report = ("Quantum annealing hardware outperforms superconducting transmon qubits on graph colouring benchmarks [P3]. "
              "Magnetic shielding reduces wall erosion [P3].")
    res = report_check(report)
    assert len(res["claims"]) == 1 and res["claims"][0]["g"] == 0
    assert {"Quantum", "annealing", "transmon"} <= set(res["claims"][0]["terms"])
    assert res["claims"][0]["text"].startswith("Quantum annealing")
    # deterministic: the same report gives the same result
    assert report_check(report) == res


def test_a_deep_run_keeps_its_report_check(monkeypatch):
    from research_brain import novelty
    texts = citecheck.paper_texts(PAPERS)
    assert novelty._report_check("It hit 35 kHz [P1], says [P42].", PAPERS) == \
        citecheck.check_report("It hit 35 kHz [P1], says [P42].", texts)
    assert novelty._report_check("", PAPERS) == {}
    monkeypatch.setattr(citecheck, "check_report", lambda *a: 1 / 0)
    assert novelty._report_check("x [P1]", PAPERS) == {}  # a report is never lost to its check


# ---------------------------------------------------------------- the screening reply (_json_obj)
REAL = {"papers": [{"paper": "P1", "rel": "no", "aspects": []}, {"paper": "P2", "rel": "high", "aspects": [1]}]}


def test_json_obj_without_a_wanted_key_is_the_first_object_as_before():
    from research_brain.novelty import _json_obj
    assert _json_obj('Sure: {"parts": [{"name": "a"}]} done') == {"parts": [{"name": "a"}]}
    assert _json_obj('{"a": "$\\alpha$"}') == {"a": "$\\alpha$"}
    assert _json_obj("no json here {P1, P2}") is None


def test_json_obj_takes_the_reply_not_an_example_or_another_object():
    """Before: the first object won, so a quoted example of the format marked P1 "high" though the reply said
    "no", and a different object written first hid the whole reply."""
    from research_brain.novelty import _json_obj
    example = 'The format is {"papers": [{"paper": "P1", "rel": "high", "aspects": [1, 3]}]}. My answer:\n```json\n'
    assert _json_obj(example + json.dumps(REAL) + "\n```", "papers") == REAL
    assert _json_obj('{"note": "thinking"} ' + json.dumps(REAL), "papers") == REAL
    assert _json_obj("Papers in the set {P1, P2} are screened. " + json.dumps(REAL), "papers") == REAL
    # an entry of the list is never taken for the reply, and prose with braces is nothing
    assert _json_obj('{"paper": "P1", "rel": "high"}', "papers") is None
    assert _json_obj("I could not {really} decide.", "papers") is None


def test_json_obj_keeps_the_complete_entries_of_a_reply_that_was_cut_off():
    from research_brain.novelty import _json_obj
    cut = json.dumps(REAL)[:-30]
    assert _json_obj(cut) == REAL["papers"][0]  # without the key: an entry was taken for the whole reply
    assert _json_obj(cut, "papers") == {"papers": [REAL["papers"][0]]}
    assert _json_obj('{"papers": [', "papers") is None
    assert _json_obj('{"uncovered": "nothing", "verdict": "Partly do', "verdict") is None


def test_screening_follows_the_reply_when_an_example_comes_first():
    """Through the deep search itself: P1 is screened "no" (the reply), not "high" (the example before it)."""
    from research_brain import deepsearch
    reply = ('For example {"papers": [{"paper": "P1", "rel": "high", "aspects": [1]}]}.\n'
             + json.dumps({"papers": [{"paper": "P1", "rel": "no", "aspects": []}, {"paper": "P2", "rel": "some", "aspects": [1]}]}))
    assert deepsearch._json_obj(reply, "papers")["papers"][0]["rel"] == "no"
    assert deepsearch._json_obj("nothing", "papers") == {}


# ---------------------------------------------------------------- through the server
@pytest.fixture()
def server(tmp_path, monkeypatch):
    from rb_app import load_server
    return load_server(monkeypatch, tmp_path, offline_scholar=True, RB_CITES_ON_IMPORT="0")


def _ask(md: str) -> str:
    return "FAKE-ANSWER:" + base64.urlsafe_b64encode(md.encode()).decode()


def test_an_answer_comes_back_with_its_citation_check(server):
    pytest.importorskip("reportlab")
    from fastapi.testclient import TestClient
    from test_passages_citations import make_long_pdf
    client = TestClient(server.app)
    r = client.post("/api/import/pdf", files={"file": ("hall.pdf", make_long_pdf(), "application/pdf")})
    assert r.status_code == 201, r.text
    pid = r.json()["id"]
    q = "What resonance frequency did they measure with the quokka effect from cathode coupling? "
    right = f"They measured a peculiar quokka resonance at 23.7 kHz caused by cathode coupling [[{pid}]] p. 9."
    body = client.post("/api/chat", json={"question": q + _ask(right), "history": []}).json()
    assert any(p["id"] == pid and p["page"] == 9 for p in body["passages"])
    assert body["citecheck"] == {"checked": 1, "cites": []}
    wrong = (f"They measured a peculiar quokka resonance at 23.7 kHz caused by cathode coupling [[{pid}]] p. 3. "
             f"The thruster also flew to Jupiter on krypton in 1962 with a specific impulse of 9000 seconds [[{pid}]] p. 40. "
             f'The paper states "the quokka resonance vanished entirely under argon" [[{pid}]] p. 9.')
    body = client.post("/api/chat", json={"question": q + _ask(wrong), "history": []}).json()
    assert body["answer"] == wrong  # nothing is removed from the answer
    got = [(c["page"], c["status"], c.get("to"), c.get("quote")) for c in body["citecheck"]["cites"]]
    assert got == [("3", "moved", 9, None), ("40", "unverified", None, None), ("9", "ok", None, "unverified")]
    # the paper's own chat (the paper sent whole): the same check
    body = client.post("/api/chat", json={"question": _ask(wrong), "history": [], "paper": pid}).json()
    assert [c["status"] for c in body["citecheck"]["cites"]][1] == "unverified"
    # kept with the saved conversation, so the marks are there when it is opened again
    msgs = [{"role": "user", "content": "q"}, {"role": "assistant", "content": wrong, "citecheck": body["citecheck"]}]
    assert client.put("/api/chats/library", json={"messages": msgs, "title": "t"}).status_code == 200
    saved = client.get("/api/chats/library").json()["messages"][-1]
    assert [c["status"] for c in saved["citecheck"]["cites"]] == [c["status"] for c in body["citecheck"]["cites"]]
