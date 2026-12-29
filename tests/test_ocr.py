"""Text recognition for scanned PDFs, on this computer (app/ocr.py, app/ocr_api.py).

What is decided here: which pages have no usable text (none, or the debris of a broken text layer); that a page is
recognised once, kept, and never again; that a run can be stopped and carried on; that the recognised text, with
its page numbers, reaches the passages the AI is given and the citation check; that nothing is sent anywhere; and
what happens with the setting off or with no recogniser on the computer. A stand-in recogniser (RB_OCR_ENGINE=fake)
makes these run on any system; one test uses the real recogniser of this computer on a generated scanned page.

Run:  .venv/bin/python -m pytest -q tests/test_ocr.py
"""
from __future__ import annotations

import json
import os
import socket
import sys
import threading
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

pytest.importorskip("reportlab")
from ocr_fixture import LEFT, RIGHT, TITLE, make_garbage_pdf, make_scanned_pdf, make_text_pdf  # noqa: E402
from rb_app import load_server  # noqa: E402

PAGE1 = (TITLE + "\n" + LEFT + "\n" + RIGHT)
PAGE2 = "Section two describes the vacuum chamber and the turbomolecular pumps that keep the base pressure low."


# ---------------------------------------------------------------- A. which pages have no usable text
def test_usable_text_is_told_from_none_and_from_a_broken_layer():
    from research_brain import ocr
    assert ocr.usable("The crossed beam apparatus used a hemispherical analyser.")
    assert ocr.usable("σ = 4.2 × 10⁻¹⁶ cm² at 30 eV; Table 2: 12.5 13.1 14.8 15.2 16.0")  # numbers and symbols of a paper
    assert ocr.usable("电子碰撞激发氙原子的微分截面在十到八十电子伏特的入射能量下测量")       # not only Latin text
    assert not ocr.usable("")
    assert not ocr.usable("   \n  12  \n")                       # a page number is not a page of text
    assert not ocr.usable("�" * 60)                         # replacement characters
    assert not ocr.usable("".join(chr(0xE000 + i) for i in range(80)))   # private use: a font with no mapping
    assert not ocr.usable("(cid:12)(cid:7)(cid:88)" * 20)        # glyph numbers
    assert not ocr.usable("■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■")      # squares
    assert not ocr.usable("the \x01\x02\x03\x04\x05\x06\x07\x08 \x0e\x0f\x10\x11\x12\x13 text " * 3)  # control characters
    # mostly words with the odd unmapped glyph is still text
    assert ocr.usable("Differential cross sections were normalised� against the elastic standard.")


def test_scanned_garbled_and_partly_scanned_pdfs_are_detected(tmp_path):
    from research_brain import ocr, pdftext
    text = pdftext.extract(make_text_pdf(tmp_path / "text.pdf"))[0]
    assert ocr.missing_pages(text) == [] and not ocr.is_scan(2, 0)
    scan = pdftext.extract(make_scanned_pdf(tmp_path / "scan.pdf"))[0]
    assert ocr.missing_pages(scan) == [1, 2] and ocr.is_scan(2, 2)
    garbled = pdftext.extract(make_garbage_pdf(tmp_path / "garbled.pdf"))[0]
    assert len(garbled) > 100, "this PDF does have a text layer"
    assert ocr.missing_pages(garbled) == [1]
    part = pdftext.extract(make_scanned_pdf(tmp_path / "part.pdf", pages=4, keep_text=(2, 3, 4)))[0]
    assert ocr.missing_pages(part) == [1] and not ocr.is_scan(4, 1)   # one scanned page: offered on the paper, not a scan
    assert ocr.missing_pages(scan, done=[1]) == [2]                    # a page already recognised is not missing


def test_merge_puts_recognised_pages_in_and_keeps_real_text():
    from research_brain import ocr
    stored = "[[page 1]]\n\n\n[[page 2]]\nThis page has a text layer of its own, long enough to count.\n\n[[page 3]]\n"
    out = ocr.merge(stored, {1: "Recognised words of the first page, long enough.", 2: "must not replace real text",
                             3: ""})
    assert ocr.pages_of(out) == [(1, "Recognised words of the first page, long enough."),
                                 (2, "This page has a text layer of its own, long enough to count."), (3, "")]
    # no stored text at all (the PDF could not be read): the pages are made from the count
    assert [p for p, _ in ocr.pages_of(ocr.merge("", {2: "Only page two was recognised so far, of three."}, total=3))] == [1, 2, 3]


# ---------------------------------------------------------------- E. reading order, confidence, languages
def _line(text, x0, y0, x1, conf=1.0):
    return {"text": text, "box": [x0, y0, x1, y0 + 0.012], "conf": conf}


def test_two_columns_are_read_one_after_the_other():
    from research_brain import ocr
    lines = [_line("TITLE OVER BOTH COLUMNS", 0.2, 0.05, 0.8)]
    for i in range(8):  # as a recogniser that goes across the page gives them: left, right, left, right
        lines.append(_line(f"L{i}", 0.08, 0.10 + i * 0.02, 0.46))
        lines.append(_line(f"R{i}", 0.52, 0.10 + i * 0.02, 0.90))
    lines.append(_line("A caption across both columns, under them", 0.1, 0.30, 0.9))
    lines += [_line("L8", 0.08, 0.34, 0.46), _line("R8", 0.52, 0.34, 0.9), _line("L9", 0.08, 0.36, 0.40), _line("R9", 0.52, 0.36, 0.9),
              _line("L10", 0.08, 0.38, 0.40), _line("R10", 0.52, 0.38, 0.9)]
    got = [r["text"] for r in ocr.order_lines(list(reversed(lines)))]
    assert got == (["TITLE OVER BOTH COLUMNS"] + [f"L{i}" for i in range(8)] + [f"R{i}" for i in range(8)]
                   + ["A caption across both columns, under them", "L8", "L9", "L10", "R8", "R9", "R10"])


def test_one_column_stays_top_to_bottom():
    from research_brain import ocr
    lines = [_line(f"line {i}", 0.1, 0.1 + i * 0.02, 0.9 if i % 4 else 0.35) for i in range(12)]
    lines.insert(3, _line("    an indented formula", 0.55, 0.275, 0.8))   # one line that starts late is no column
    got = [r["text"] for r in ocr.order_lines(list(reversed(lines)))]
    assert got == [r["text"] for r in sorted(lines, key=lambda r: r["box"][1])]


def test_page_confidence_and_the_low_flag():
    from research_brain import ocr
    res = ocr.page_result([_line("a long line of sure text, forty characters", 0.1, 0.1, 0.9, 1.0), _line("unsure", 0.1, 0.2, 0.3, 0.3)])
    assert res["text"] == "a long line of sure text, forty characters\nunsure" and 0.85 < res["conf"] < 1.0
    assert not ocr.low(res["text"], res["conf"]) and ocr.low("some smudged words", 0.41)
    assert not ocr.low("", 0.1)                                     # an empty page is not a doubtful one
    # a recogniser that gives no confidence (Windows): flagged when what it read is not text
    assert ocr.page_result([{"text": "words", "box": [0, 0, 1, 1], "conf": None}])["conf"] is None
    assert ocr.low("~~ ;; ^^ ,, || .. '' `` -- __ == ++ ** ## @@ !!", None)
    assert not ocr.low("Differential cross sections were normalised.", None)


def test_languages_setting_and_tesseract_plumbing():
    from research_brain import ocr
    assert ocr.clean_languages("en, de_DE  fr-CA") == ["en", "de-DE", "fr-CA"]
    assert ocr.clean_languages(["en", "EN", "x", "../etc", "zh-Hant-TW"]) == ["en", "zh-Hant-TW"]
    assert ocr._match_langs(["de", "en-GB", "xx"], ["en-US", "fr-FR", "de-DE", "en-GB"]) == ["de-DE", "en-GB"]
    assert ocr.tess_langs(["de-DE", "en"], ["eng", "deu", "osd"]) == "deu+eng"
    assert ocr.tess_langs(["ja"], ["eng", "osd"]) == "eng" and ocr.tess_langs([], []) == "eng"
    tsv = ("level\tpage_num\tblock_num\tpar_num\tline_num\tword_num\tleft\ttop\twidth\theight\tconf\ttext\n"
           "1\t1\t0\t0\t0\t0\t0\t0\t1000\t1000\t-1\t\n"
           "5\t1\t1\t1\t1\t1\t100\t100\t80\t20\t96.5\tCross\n"
           "5\t1\t1\t1\t1\t2\t190\t100\t120\t20\t91.5\tsections\n"
           "5\t1\t2\t1\t1\t1\t600\t100\t90\t20\t40\tsmudge\n")
    rows = ocr.parse_tsv(tsv, 1000, 1000)
    assert [(r["text"], round(r["conf"], 2)) for r in rows] == [("Cross sections", 0.94), ("smudge", 0.4)]
    assert rows[0]["box"] == [0.1, 0.1, 0.31, 0.12]
    assert ocr.parse_tsv("", 10, 10) == [] and ocr.parse_tsv("not\ta\ttsv\n1\t2\t3", 10, 10) == []


# ---------------------------------------------------------------- the stand-in recogniser, through the app
def _fake(tmp_path, monkeypatch, pages=None, delay=0.0, **env):
    spec = tmp_path / "fake-ocr.json"
    log = tmp_path / "fake-ocr.log"
    spec.write_text(json.dumps({"pages": pages or {"1": {"text": PAGE1, "conf": 0.97}, "2": {"text": PAGE2, "conf": 0.42}},
                                "delay": delay, "log": str(log)}), encoding="utf-8")
    monkeypatch.setenv("RB_OCR_FAKE", str(spec))
    srv = load_server(monkeypatch, tmp_path, offline_scholar=True, RB_CITES_ON_IMPORT="0", RB_OCR_ENGINE="fake",
                      RB_DATA_DIR=str(tmp_path / "data"), **env)
    from fastapi.testclient import TestClient
    srv.log = log
    srv.client = TestClient(srv.app)
    return srv


def _read_log(srv) -> list[int]:
    return [int(x) for x in srv.log.read_text().split()] if srv.log.exists() else []


def _import(srv, pdf: Path) -> dict:
    r = srv.client.post("/api/import/pdf", files={"file": (pdf.name, pdf.read_bytes(), "application/pdf")})
    assert r.status_code == 201, r.text
    return r.json()


def _jobs(srv):
    from research_brain import ocr_api
    return ocr_api.ctx.jobs


def test_a_scan_is_recognised_once_and_its_text_reaches_passages_and_citations(tmp_path, monkeypatch):
    srv = _fake(tmp_path, monkeypatch)
    c = srv.client
    pdf = make_scanned_pdf(tmp_path / "scan.pdf")
    before = pdf.read_bytes()
    paper = _import(srv, pdf)
    nid = paper["id"]
    # off unless you turn it on: the import started nothing, and the paper says it is a scan
    st = c.get(f"/api/ocr/paper/{nid}").json()
    assert st["scan"] and st["missing"] == [1, 2] and st["recognised"] == [] and st["job"] is None and not st["auto"]
    assert _read_log(srv) == []
    assert not srv._has_text(nid)

    assert c.post(f"/api/ocr/paper/{nid}").status_code == 202
    assert _jobs(srv).wait(60)
    st = c.get(f"/api/ocr/paper/{nid}").json()
    assert st["job"]["state"] == "done" and st["job"]["done"] == 2
    assert st["recognised"] == [1, 2] and st["missing"] == [] and st["low"] == [2] and not st["scan"]
    assert sorted(_read_log(srv)) == [1, 2]

    # kept beside the paper's text, with the confidence; the PDF itself is not touched
    from research_brain import ocr
    side = json.loads(ocr.sidecar_path(srv.store, nid).read_text())
    assert side["pages"]["1"]["conf"] == 0.97 and side["pages"]["1"]["low"] is False and side["pages"]["2"]["low"] is True
    assert side["pages"]["1"]["engine"] == "fake" and side["pdf_size"] == len(before)
    assert srv.store.pdf_path(nid).read_bytes() == before

    # the stored text has the pages, with their numbers
    text = srv._fulltext(nid)
    assert dict(ocr.pages_of(text))[1].startswith(TITLE) and "vacuum chamber" in dict(ocr.pages_of(text))[2]
    assert srv._has_text(nid) and c.get(f"/api/notes/{nid}").json()["has_text"]

    # asking again recognises nothing again
    assert c.post(f"/api/ocr/paper/{nid}").status_code == 400
    assert sorted(_read_log(srv)) == [1, 2]

    # passages, with the page
    srv._chunk_index._refresh_safe(srv.store.all())
    hits = srv._chunk_index.search("quokka resonance cathode heater current", k=5, per_note=3)
    assert hits and hits[0]["id"] == nid and hits[0]["page"] == 1 and "quokka" in hits[0]["text"]
    hits = srv._chunk_index.search("turbomolecular pumps base pressure", k=5, per_note=3)
    assert hits and hits[0]["id"] == nid and hits[0]["page"] == 2

    # an answer about it is given the recognised page, and cites it
    seen = {}
    real_ask = srv.claude_cli.ask

    def spy(instruction, context="", system="", **kw):
        seen["context"] = context
        return real_ask(instruction, context, system, **kw)
    monkeypatch.setattr(srv.claude_cli, "ask", spy)
    body = c.post("/api/chat", json={"question": "What appeared when the cathode heater current was modulated, the quokka resonance?",
                                     "history": []}).json()
    assert f"### [[{nid}]] p. 1" in seen["context"] and "23.7 kHz" in seen["context"]
    assert body["passages"][0]["id"] == nid and body["passages"][0]["page"] == 1

    # the citation check: a quotation that is on the recognised page verifies, exactly as for extracted text
    from research_brain import citecheck
    by_id = srv.index()["by_id"]
    good = f'They report that "A quokka resonance near 23.7 kHz appeared whenever the cathode heater current was modulated" [[{nid}]] p. 1.'
    assert citecheck.for_answer(good, body["passages"], by_id, srv._fulltext)["citecheck"] == {"checked": 1, "cites": []}
    # ...and one that is not there is still unverified (no extra tolerance), saying the text was recognised
    bad = f'They report that "the wombat resonance vanished whenever the anode cooled down overnight" [[{nid}]] p. 2.'
    res = citecheck.for_answer(bad, [], by_id, srv._fulltext)["citecheck"]["cites"]
    assert res[0]["quote"] == "unverified" and res[0]["ocr"] == "low"      # p. 2 was flagged as low confidence
    bad1 = bad.replace("p. 2", "p. 1")
    res = citecheck.for_answer(bad1, [], by_id, srv._fulltext)["citecheck"]["cites"]
    assert res[0]["quote"] == "unverified" and res[0]["ocr"] == "yes"
    assert citecheck.clean_check({"cites": res})["cites"][0]["ocr"] == "yes"   # kept with a saved conversation


def test_a_paper_with_real_text_is_never_marked_as_recognised(tmp_path, monkeypatch):
    srv = _fake(tmp_path, monkeypatch)
    paper = _import(srv, make_text_pdf(tmp_path / "text.pdf"))
    st = srv.client.get(f"/api/ocr/paper/{paper['id']}").json()
    assert st["missing"] == [] and not st["scan"] and st["recognised"] == []
    assert srv.client.post(f"/api/ocr/paper/{paper['id']}").status_code == 400
    from research_brain import citecheck
    bad = f'They say "the wombat resonance vanished whenever the anode cooled down overnight" [[{paper["id"]}]] p. 1.'
    res = citecheck.for_answer(bad, [], srv.index()["by_id"], srv._fulltext)["citecheck"]["cites"]
    assert res[0]["quote"] == "unverified" and "ocr" not in res[0]
    assert _read_log(srv) == []


def test_a_partly_scanned_pdf_keeps_its_own_text_and_gets_the_missing_page(tmp_path, monkeypatch):
    srv = _fake(tmp_path, monkeypatch, pages={"1": {"text": PAGE1, "conf": 0.9}})
    paper = _import(srv, make_scanned_pdf(tmp_path / "part.pdf", pages=4, keep_text=(2, 3, 4)))
    nid = paper["id"]
    st = srv.client.get(f"/api/ocr/paper/{nid}").json()
    assert st["missing"] == [1] and st["pages"] == 4 and not st["scan"]
    own = srv._fulltext(nid)
    assert srv.client.post(f"/api/ocr/paper/{nid}").status_code == 202 and _jobs(srv).wait(60)
    from research_brain import ocr
    assert _read_log(srv) == [1]
    after = dict(ocr.pages_of(srv._fulltext(nid)))
    assert after[1].startswith(TITLE) and all(after[p] == dict(ocr.pages_of(own))[p] for p in (2, 3, 4))


def test_stopping_keeps_what_was_read_and_carrying_on_reads_only_the_rest(tmp_path, monkeypatch):
    srv = _fake(tmp_path, monkeypatch, pages={str(i): f"Recognised words of page {i}, long enough to be a page of text."
                                              for i in range(1, 7)}, delay=0.6)
    c = srv.client
    nid = _import(srv, make_scanned_pdf(tmp_path / "six.pdf", pages=6))["id"]
    assert c.post(f"/api/ocr/paper/{nid}").json()["job"]["state"] in ("queued", "running")
    deadline = time.time() + 60
    while time.time() < deadline and (c.get(f"/api/ocr/paper/{nid}").json()["job"] or {}).get("done", 0) < 2:
        time.sleep(0.05)
    t = time.time()
    st = c.delete(f"/api/ocr/paper/{nid}").json()
    assert _jobs(srv).wait(30) and time.time() - t < 10, "stopping ends the page in hand at once"
    st = c.get(f"/api/ocr/paper/{nid}").json()
    assert st["job"]["state"] == "cancelled"
    done = st["recognised"]
    assert 2 <= len(done) < 6 and st["missing"] == [p for p in range(1, 7) if p not in done]
    assert sorted(_read_log(srv)) == done                      # the page that was stopped midway was not read
    from research_brain import ocr
    text = dict(ocr.pages_of(srv._fulltext(nid)))
    assert all("Recognised words of page" in text[p] for p in done) and text[6] == ""   # what was read is usable now

    # carrying on: only the rest, and afterwards every page exactly once
    monkeypatch.setenv("RB_OCR_FAKE", str(tmp_path / "fake-ocr.json"))
    assert c.post(f"/api/ocr/paper/{nid}").status_code == 202
    assert _jobs(srv).wait(60)
    st = c.get(f"/api/ocr/paper/{nid}").json()
    assert st["job"]["state"] == "done" and st["job"]["total"] == 6 - len(done) and st["recognised"] == [1, 2, 3, 4, 5, 6]
    assert sorted(_read_log(srv)) == [1, 2, 3, 4, 5, 6]


def test_a_new_server_carries_on_from_the_pages_kept(tmp_path, monkeypatch):
    """Resumable across a restart: the pages are in the file beside the paper, not in memory."""
    srv = _fake(tmp_path, monkeypatch)
    nid = _import(srv, make_scanned_pdf(tmp_path / "scan.pdf"))["id"]
    from research_brain import ocr
    data = ocr.load(srv.store, nid)
    data["pages"]["1"] = {"text": PAGE1, "conf": 0.9, "low": False, "engine": "fake"}
    ocr.save(srv.store, nid, data)
    srv = _fake(tmp_path, monkeypatch)       # the same library, opened again
    st = srv.client.get(f"/api/ocr/paper/{nid}").json()
    assert st["recognised"] == [1] and st["missing"] == [2]
    assert TITLE in srv._fulltext(nid), "a page recognised before is put back into the text without recognising it"
    assert srv.client.post(f"/api/ocr/paper/{nid}").status_code == 202 and _jobs(srv).wait(60)
    assert _read_log(srv) == [2]


def test_the_setting_is_off_by_default_and_on_recognises_scans_as_they_are_added(tmp_path, monkeypatch):
    srv = _fake(tmp_path, monkeypatch)
    c = srv.client
    s = c.get("/api/ocr").json()
    assert s["auto"] is False and s["engine"] == "fake" and s["languages"] == []
    first = _import(srv, make_scanned_pdf(tmp_path / "first.pdf"))["id"]
    time.sleep(0.3)
    assert _jobs(srv).running() == [] and _read_log(srv) == []

    s = c.put("/api/ocr", json={"auto": True, "languages": "en, de-DE"}).json()
    assert s["auto"] is True and s["languages"] == ["en", "de-DE"]
    from research_brain import paths
    assert paths.load_settings()["ocr_auto"] is True and paths.load_settings()["ocr_languages"] == ["en", "de-DE"]
    # the scan already in the library is found...
    deadline = time.time() + 30
    while time.time() < deadline and c.get(f"/api/ocr/paper/{first}").json()["recognised"] != [1, 2]:
        time.sleep(0.05)
    assert c.get(f"/api/ocr/paper/{first}").json()["recognised"] == [1, 2]
    # ...and one added now is recognised by itself, the import returning before it is done
    second = _import(srv, make_scanned_pdf(tmp_path / "second.pdf", pages=3))["id"]
    assert _jobs(srv).wait(60)
    deadline = time.time() + 30
    while time.time() < deadline and c.get(f"/api/ocr/paper/{second}").json()["recognised"] != [1, 2, 3]:
        time.sleep(0.05)
    assert c.get(f"/api/ocr/paper/{second}").json()["recognised"] == [1, 2, 3]
    # a paper with its own text is left alone, and nothing is ever recognised twice
    _import(srv, make_text_pdf(tmp_path / "text.pdf", two_column=False))
    assert _jobs(srv).wait(30)
    assert sorted(_read_log(srv)) == [1, 1, 2, 2, 3]
    assert c.put("/api/ocr", json={"auto": False, "languages": []}).json() == {**c.get("/api/ocr").json(), "auto": False, "languages": []}


def test_with_no_recogniser_it_says_so_and_stays_off(tmp_path, monkeypatch):
    srv = load_server(monkeypatch, tmp_path, offline_scholar=True, RB_CITES_ON_IMPORT="0", RB_OCR_ENGINE="none",
                      RB_DATA_DIR=str(tmp_path / "data"))
    from fastapi.testclient import TestClient
    c = TestClient(srv.app)
    s = c.get("/api/ocr").json()
    assert s["engine"] == "" and s["why"] and s["auto"] is False
    r = c.put("/api/ocr", json={"auto": True})
    assert r.status_code == 400 and r.json()["detail"] == s["why"]
    pdf = make_scanned_pdf(tmp_path / "scan.pdf")
    r = c.post("/api/import/pdf", files={"file": ("scan.pdf", pdf.read_bytes(), "application/pdf")})
    assert r.status_code == 201, "a scan is still added"
    nid = r.json()["id"]
    st = c.get(f"/api/ocr/paper/{nid}").json()
    assert st["scan"] and st["engine"] == "" and st["why"]
    assert c.post(f"/api/ocr/paper/{nid}").status_code == 400
    # and on a computer with nothing installed, the reason is a sentence about that computer
    from research_brain import ocr
    monkeypatch.delenv("RB_OCR_ENGINE")
    monkeypatch.setattr(ocr, "engines", lambda: [{"id": "tesseract", "name": "Tesseract", "available": False, "why": "x"}])
    monkeypatch.setattr(ocr.sys, "platform", "linux")
    assert ocr.pick() == "" and "Tesseract" in ocr.why_none()


def test_nothing_is_sent_anywhere(tmp_path, monkeypatch):
    """Recognition makes no network call: with every way of opening a connection made to fail, a paper is
    recognised all the same (the page work runs in this process here, so the block covers it)."""
    srv = _fake(tmp_path, monkeypatch, RB_PDF_INPROCESS="1")
    nid = _import(srv, make_scanned_pdf(tmp_path / "scan.pdf"))["id"]
    tried = []

    def refuse(*a, **k):
        tried.append(a)
        raise AssertionError("text recognition opened a network connection")
    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket.socket, "connect_ex", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)
    monkeypatch.setattr(socket, "getaddrinfo", refuse)
    from research_brain import netgate
    asked = []
    monkeypatch.setattr(netgate, "offline", lambda: asked.append(1) or False)
    jobs = _jobs(srv)
    jobs.start(nid)
    assert jobs.wait(60)
    assert jobs.job(nid)["state"] == "done" and not tried and not asked
    from research_brain import ocr
    assert ocr.state(srv.store, nid)["recognised"] == [1, 2]


def test_an_error_on_a_page_stops_the_run_and_says_why(tmp_path, monkeypatch):
    srv = _fake(tmp_path, monkeypatch, pages={"1": {"text": PAGE1, "conf": 0.9}, "2": {"error": "the page is too dark to read"}})
    nid = _import(srv, make_scanned_pdf(tmp_path / "scan.pdf", pages=3))["id"]
    srv.client.post(f"/api/ocr/paper/{nid}")
    assert _jobs(srv).wait(60)
    st = srv.client.get(f"/api/ocr/paper/{nid}").json()
    assert st["job"]["state"] == "error" and "too dark" in st["job"]["error"]
    assert st["recognised"] == [1] and st["missing"] == [2, 3]      # page 1 is kept and usable
    assert TITLE in srv._fulltext(nid)


def test_recognised_pages_follow_the_paper_to_the_trash_and_not_to_another_pdf(tmp_path, monkeypatch):
    srv = _fake(tmp_path, monkeypatch)
    c = srv.client
    nid = _import(srv, make_scanned_pdf(tmp_path / "scan.pdf"))["id"]
    c.post(f"/api/ocr/paper/{nid}")
    assert _jobs(srv).wait(60)
    from research_brain import ocr
    side = ocr.sidecar_path(srv.store, nid)
    assert side.is_file() and ocr.recognised_pages(srv.store, nid) == {1: False, 2: True}
    # another PDF for the same paper: the old one's recognised pages are not its pages
    other = make_scanned_pdf(tmp_path / "other.pdf", pages=3)
    srv.store.pdf_path(nid).write_bytes(other.read_bytes())
    assert ocr.recognised_pages(srv.store, nid) == {} and ocr.load(srv.store, nid)["pages"] == {}
    dest = srv.store.delete(nid)
    assert not side.exists() and (dest / side.name).is_file()


def test_the_limited_child_can_be_stopped(tmp_path):
    from research_brain import pdftext
    script = tmp_path / "spins.py"
    script.write_text("import time\nwhile True:\n    time.sleep(0.05)\n")
    stop = threading.Event()
    threading.Timer(0.5, stop.set).start()
    t = time.monotonic()
    with pytest.raises(pdftext.PdfError, match="stopped"):
        pdftext.run_limited(script, [], stop)
    assert time.monotonic() - t < 10


def test_an_ai_that_cannot_see_images_is_given_the_recognised_page(tmp_path, monkeypatch):
    srv = _fake(tmp_path, monkeypatch)
    nid = _import(srv, make_scanned_pdf(tmp_path / "scan.pdf"))["id"]
    srv.client.post(f"/api/ocr/paper/{nid}")
    assert _jobs(srv).wait(60)
    from research_brain import pdfvision
    n = srv.store.get(nid)
    out = pdfvision.gather("what is on page 2?", [{"id": nid, "title": n["title"]}], lambda i: srv.store.pdf_path(i), sees=False, page=2)
    said = json.dumps(out, default=str)
    assert "recognised from the scanned page" in said and "vacuum chamber" in said


# ---------------------------------------------------------------- the real recogniser of this computer
def _real_engine() -> str:
    from research_brain import ocr
    saved = os.environ.pop("RB_OCR_ENGINE", None)
    try:
        return ocr.pick()
    finally:
        if saved is not None:
            os.environ["RB_OCR_ENGINE"] = saved


@pytest.mark.skipif(sys.platform != "darwin", reason="macOS's recogniser")
def test_a_page_macos_refuses_is_told_with_its_reason():
    pytest.importorskip("objc")
    from research_brain import ocr

    class NoPicture:   # what the recogniser is given can't be read as a picture: it refuses, as it does when its model fails
        def save(self, buf, format):
            buf.write(b"not a picture")
    with pytest.raises(ocr.OcrError) as e:
        ocr._vision(NoPicture(), ["en"])
    said = str(e.value)
    assert said.startswith("macOS could not read this page: "), said
    assert len(said) > len("macOS could not read this page: ") + 5 and "\n" not in said, said


def test_the_real_recogniser_reads_a_scanned_two_column_page(tmp_path, monkeypatch):
    engine = _real_engine()
    if not engine:
        pytest.skip("no text recogniser on this computer")
    from research_brain import ocr
    monkeypatch.delenv("RB_OCR_ENGINE", raising=False)
    pdf = make_scanned_pdf(tmp_path / "scan.pdf")
    res = ocr.recognise_page(pdf, 1, engine, ["en"])
    words = lambda s: [w.strip(".,:;").lower() for w in s.split()]  # noqa: E731
    got = words(res["text"])
    want = words(TITLE) + words(LEFT) + words(RIGHT)
    found = sum(1 for w in set(want) if w in got)
    assert found / len(set(want)) > 0.95, (found, len(set(want)), res["text"])
    assert res["pages"] == 2 and not res["low"] and (res["conf"] is None or res["conf"] > 0.8)
    # reading order: the title, then all of the left column, then the right one
    text = " ".join(res["text"].split()).lower()
    title, left_end, right_start = text.find("benchmark"), text.find("swept slowly"), text.find("our results agree")
    assert 0 <= title < text.find("electron impact excitation of xenon was measured") < left_end < right_start, text
    assert text.find("quokka resonance") > right_start
    # a page of prose with a quotable sentence, word for word (what the citation check needs)
    assert "below threshold resonances the measured ratios depart from theory by nearly forty percent" in text


@pytest.mark.skipif(os.name == "nt", reason="the stand-in Tesseract is a script with a #! line")
def test_tesseract_is_started_from_the_limited_child(tmp_path, monkeypatch):
    """The page is read in a program of its own, outside the package, so the app finds Tesseract and hands it over.
    (On Linux it is the only recogniser, and every scanned page failed.)"""
    from research_brain import ocr, programs
    exe = tmp_path / "tesseract"
    head = "level page_num block_num par_num line_num word_num left top width height conf text".split()
    row = lambda *v: "\\t".join(map(str, v))  # noqa: E731
    exe.write_text('#!/bin/sh\nif [ "$1" = "--list-langs" ]; then printf "langs\\neng\\n"; exit; fi\n'
                   f'printf "{row(*head)}\\n{row(5, 1, 1, 1, 1, 1, 100, 100, 200, 40, 96, "xenon")}\\n"\n')
    exe.chmod(0o755)
    monkeypatch.setattr(programs, "find", lambda name, *a, **k: str(exe) if name == "tesseract" else "")
    monkeypatch.delenv("RB_OCR_ENGINE", raising=False)
    got = ocr.recognise_page(make_scanned_pdf(tmp_path / "scan.pdf"), 1, "tesseract", ["en"])
    assert got["text"].strip() == "xenon" and got["engine"] == "tesseract"


def test_ink_the_recogniser_left_out_is_found_and_figures_are_not():
    """macOS 27's recogniser leaves out a lone word on a paragraph's last line: what it left is found (and read again
    on its own, ocr._vision). A figure, a rule across the page and a speck of dust are not places to read."""
    pytest.importorskip("PIL")
    from PIL import Image, ImageDraw

    from research_brain import ocr
    W, H = 1700, 2200
    img = Image.new("RGB", (W, H), "white")
    d = ImageDraw.Draw(img)
    lines = []
    for col in (150, 880):                                   # two columns of eight lines, each read by the recogniser
        for i in range(8):
            top = 300 + i * 34
            for x in range(col, col + 600, 40):              # "words": blocks of ink with spaces between them
                d.rectangle([x, top, x + 30, top + 20], fill="black")
            lines.append({"text": "x", "conf": 1.0, "box": [col / W, top / H, (col + 590) / W, (top + 20) / H]})
    for col, width in ((150, 80), (880, 130)):               # a lone word under each column, which was not read
        d.rectangle([col, 572, col + width, 592], fill="black")
    d.rectangle([150, 700, 1480, 703], fill="black")         # a rule
    d.rectangle([300, 800, 1100, 1300], outline="black", width=6)   # a figure
    d.rectangle([1600, 2000, 1603, 2003], fill="black")      # a speck
    got = ocr.missed_regions(img, lines)
    assert len(got) == 2, got
    for (left, top, right, bottom), (col, width) in zip(sorted(got), ((150, 80), (880, 130))):
        assert abs(left - col) <= 8 and abs(right - (col + width)) <= 8 and abs(top - 572) <= 8 and abs(bottom - 592) <= 8, got
    assert ocr.missed_regions(img, []) == []                 # nothing was read: no line height to go by
    # every line read: nothing is left to look at again
    both = lines + [{"text": "x", "conf": 1.0, "box": [c / W, 572 / H, (c + w) / W, 592 / H]} for c, w in ((150, 80), (880, 130))]
    assert ocr.missed_regions(img, both) == []
