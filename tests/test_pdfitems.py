"""Tables and displayed equations read from a paper's PDF (app/pdflayout.py, app/pdftables.py,
app/pdfequations.py, app/pdfitems.py, app/pdfitems_api.py).

The PDFs are drawn here (tests/pdfitems_fixture.py), so every expected cell is known: a booktabs table with
units and ± values, a fully ruled grid with a two-line cell, a table in one column of a two-column page, a
merged header, a table lined up by white space only, raised exponents, and a table too messy to trust; a page
with two numbered displayed equations between paragraphs with inline maths.

Run:  .venv/bin/python -m pytest -q tests/test_pdfitems.py
"""
from __future__ import annotations

import csv
import io
import json
import re
import sys
from pathlib import Path

import pytest

pytest.importorskip("reportlab")
pytest.importorskip("pypdfium2")

sys.path.insert(0, str(Path(__file__).resolve().parent))
import pdfitems_fixture as fx  # noqa: E402
from rb_app import load_server  # noqa: E402


def _page_items(pdf: Path, page: int = 0):
    from research_brain import pdfequations, pdflayout, pdftables
    doc = pdflayout.open_pdf(pdf)
    try:
        L = pdflayout.layout(doc[page])
        ts = pdftables.tables(L, page + 1)
        return L, ts, pdfequations.equations(L, page + 1, [t["box"] for t in ts])
    finally:
        doc.close()


def _encloses(box, inner, slack=3.0) -> bool:
    return (box[0] <= inner[0] + slack and box[1] <= inner[1] + slack
            and box[2] >= inner[2] - slack and box[3] >= inner[3] - slack)


# ---------------------------------------------------------------- tables, cell for cell
@pytest.mark.parametrize("name", ["booktabs", "grid", "two_column", "merged", "plain", "superscript"])
def test_table_is_read_cell_for_cell(tmp_path, name):
    from research_brain import pdftables
    src = getattr(fx, f"make_{name}")(tmp_path / f"{name}.pdf")
    _L, ts, eqs = _page_items(tmp_path / f"{name}.pdf")
    assert len(ts) == 1, [t["label"] for t in ts]
    t = ts[0]
    assert t["confidence"] == "high", t["why"]
    assert t["rows"] == src["rows"]
    assert t["caption"] == src["caption"] and t["page"] == 1
    assert t["label"] == "Table " + re.search(r"\d+", src["caption"]).group(0)
    # the box is the table: it holds the drawn one and is not much larger (the paragraphs around it are outside)
    assert _encloses(t["box"], src["box"], slack=6)
    assert t["box"][3] - t["box"][1] <= (src["box"][3] - src["box"][1]) + 12
    assert t["box"][2] - t["box"][0] <= (src["box"][2] - src["box"][0]) + 12
    # CSV: read back by a CSV reader it is the source, text for text
    assert list(csv.reader(io.StringIO(pdftables.to_csv(t["rows"])))) == src["rows"]
    md = pdftables.to_markdown(t["rows"]).splitlines()
    assert md[0] == "| " + " | ".join(src["rows"][0]) + " |"
    assert set(md[1].replace("|", "").split()) == {"---"} and len(md) == len(src["rows"]) + 1
    assert md[2] == "| " + " | ".join(src["rows"][1]) + " |"
    assert eqs == []  # a table's rows are never taken for equations


def test_numbers_keep_their_text(tmp_path):
    """± and units stay as they are printed; an exponent or a footnote mark is written after ^, never run into
    the digits; a minus sign stays the character the PDF has."""
    from research_brain import pdftables
    fx.make_booktabs(tmp_path / "b.pdf")
    t = _page_items(tmp_path / "b.pdf")[1][0]
    assert t["rows"][1] == ["Xenon", "1.35", "83.1 ± 0.4", "52.3 ± 1.1"]
    assert t["rows"][0][1:] == ["Power (kW)", "Thrust (mN)", "Efficiency (%)"]
    assert "83.1 ± 0.4" in pdftables.to_csv(t["rows"]) and "1.50" in pdftables.to_csv(t["rows"])  # 1.50, not 1.5
    fx.make_superscript(tmp_path / "s.pdf")
    s = _page_items(tmp_path / "s.pdf")[1][0]
    assert s["rows"][1][1] == "1.2×10^−3" and s["rows"][1][2] == "4.10^a"
    assert "1.2×10−3" not in pdftables.to_csv(s["rows"])


def test_csv_and_markdown_escape():
    from research_brain import pdftables
    rows = [["a, b", 'say "x"', "p|q"], ["1", "2", "3"]]
    assert list(csv.reader(io.StringIO(pdftables.to_csv(rows)))) == rows
    assert pdftables.to_markdown(rows).splitlines()[0] == '| a, b | say "x" | p\\|q |'
    assert pdftables.to_markdown([]) == ""


def test_a_table_that_cannot_be_trusted_is_low_confidence(tmp_path):
    """Cells that do not line up: no rows are given, only where the table is, and why."""
    src = fx.make_messy(tmp_path / "m.pdf")
    _L, ts, _ = _page_items(tmp_path / "m.pdf")
    assert len(ts) == 1
    t = ts[0]
    assert t["confidence"] == "low" and t["why"] and t["rows"] == []
    assert t["caption"] == src["caption"] and _encloses(t["box"], src["box"], slack=6)


def test_rules_without_a_caption_are_not_a_table(tmp_path):
    """A plot's axes and grid lines are rules too: without a "Table N" caption (and not a full grid) nothing is
    offered."""
    from pdfvision_fixture import make_paper
    make_paper(tmp_path / "p.pdf")
    assert _page_items(tmp_path / "p.pdf", 1)[1] == []          # the bar chart with its axes
    t = _page_items(tmp_path / "p.pdf", 2)[1]                  # "Table 1: Efficiency by gas."
    assert len(t) == 1 and t[0]["label"] == "Table 1" and t[0]["caption"] == "Table 1: Efficiency by gas."
    if t[0]["confidence"] == "high":
        assert [r[-1] for r in t[0]["rows"]][-1].endswith("%")


# ---------------------------------------------------------------- equations
def test_displayed_equations_are_found_with_their_numbers(tmp_path):
    src = fx.make_equations(tmp_path / "e.pdf")
    L, ts, eqs = _page_items(tmp_path / "e.pdf")
    assert ts == []
    assert [e["n"] for e in eqs] == ["7", "8"]                 # the inline maths in the paragraphs is not one
    assert [e["label"] for e in eqs] == ["Eq. (7)", "Eq. (8)"]
    assert [e["anchor"] for e in eqs] == ["[Eq. (7), p. 1]", "[Eq. (8), p. 1]"]
    for e, s in zip(eqs, src["equations"]):
        assert _encloses(e["box"], s["box"]), (e["box"], s["box"])
        # the equation, not the paragraph around it: no line of running text lies in the box
        inside = [ln for ln in L.lines if e["box"][1] < ln.cy < e["box"][3]]
        assert inside and all(len(ln.words) < 12 for ln in inside)
        assert not any("thrust" in ln.text.lower() or "where" in ln.text.lower() for ln in inside)
        assert e["box"][3] - e["box"][1] <= (s["box"][3] - s["box"][1]) + 8
    assert eqs[1]["box"][3] - eqs[1]["box"][1] > 25             # the fraction: numerator, line and denominator


def test_equation_crops_are_pictures_of_the_equation(tmp_path):
    from PIL import Image
    from research_brain import pdfitems
    fx.make_equations(tmp_path / "e.pdf")
    d = pdfitems.extract_inprocess(tmp_path / "e.pdf")
    eqs = [i for i in d["items"] if i["kind"] == "equation"]
    assert [e["id"] for e in eqs] == ["e1-1", "e1-2"] and set(d["images"]) == {"e1-1", "e1-2"}
    import base64
    for e in eqs:
        img = Image.open(io.BytesIO(base64.b64decode(d["images"][e["id"]])))
        w, h = e["box"][2] - e["box"][0], e["box"][3] - e["box"][1]
        assert abs(img.width - w * pdfitems.EQ_SCALE) <= 3 and abs(img.height - h * pdfitems.EQ_SCALE) <= 3
        px = img.convert("L")
        dark = sum(1 for v in px.getdata() if v < 128)
        assert 0.005 < dark / (img.width * img.height) < 0.5    # ink on white, not a blank or a black box
        assert "span" not in e


def test_the_paper_text_holds_anchors_in_place_of_equations(tmp_path, monkeypatch):
    from research_brain import pdftext
    fx.make_equations(tmp_path / "e.pdf")
    for inprocess in ("1", "0"):                                # in the server process, and in the limited child
        monkeypatch.setenv("RB_PDF_INPROCESS", inprocess)
        text, _title = pdftext.extract(tmp_path / "e.pdf")
        assert re.findall(r"\[Eq\. \(\d+\), p\. \d+\]", text) == ["[Eq. (7), p. 1]", "[Eq. (8), p. 1]"]
        lines = [ln for ln in text.splitlines() if ln.strip()]
        at = lines.index("[Eq. (7), p. 1]")
        assert lines[at - 1].endswith("which gives") and lines[at + 1].startswith("where m is the mass flow rate")
        assert "E = mc" in text and "v = 2eV / M" in text       # inline maths stays in its sentence
        assert "2 m P" not in text and "(8)" not in text.replace("Eq. (8)", "")       # the mangled run is gone
        assert text.startswith("[[page 1]]\nThe discharge was operated")
    monkeypatch.setenv("RB_PDF_EQUATIONS", "0")
    plain, _ = pdftext.extract(tmp_path / "e.pdf")
    assert "[Eq." not in plain and "2 m P" in plain


def test_text_without_equations_is_unchanged(tmp_path, monkeypatch):
    from research_brain import pdftext
    fx.make_booktabs(tmp_path / "b.pdf")
    monkeypatch.setenv("RB_PDF_INPROCESS", "1")
    with_it, _ = pdftext.extract(tmp_path / "b.pdf")
    monkeypatch.setenv("RB_PDF_EQUATIONS", "0")
    without, _ = pdftext.extract(tmp_path / "b.pdf")
    assert with_it == without and "83.1 ± 0.4" in with_it


def test_the_child_process_gives_what_the_server_process_gives(tmp_path, monkeypatch):
    from research_brain import pdfitems
    src = fx.make_paper(tmp_path / "p.pdf")
    monkeypatch.delenv("RB_PDF_INPROCESS", raising=False)
    child = pdfitems.extract(tmp_path / "p.pdf")
    here = pdfitems.extract_inprocess(tmp_path / "p.pdf")
    assert child == json.loads(json.dumps(here))
    tables = {i["n"]: i for i in child["items"] if i["kind"] == "table"}
    assert {n: t["rows"] for n, t in tables.items()} == src["tables"]
    assert {n: t["page"] for n, t in tables.items()} == {"3": 1, "2": 3, "5": 3}
    assert [(i["label"], i["page"]) for i in child["items"] if i["kind"] == "equation"] == [("Eq. (7)", 2), ("Eq. (8)", 2)]
    assert child["pages"] == 3 and child["no_text"] == []


def test_a_broken_pdf_is_an_error_not_a_crash(tmp_path, monkeypatch):
    from research_brain import pdfitems, pdftext
    bad = tmp_path / "bad.pdf"
    bad.write_bytes(b"%PDF-1.4\nnot a pdf at all")
    monkeypatch.delenv("RB_PDF_INPROCESS", raising=False)
    with pytest.raises(pdftext.PdfError):
        pdfitems.extract(bad)


# ---------------------------------------------------------------- through the app: kept, cached, rebuilt, removed
@pytest.fixture()
def srv(tmp_path, monkeypatch):
    s = load_server(monkeypatch, tmp_path, offline_scholar=True, RB_CITES_ON_IMPORT="0", RB_OCR_ENGINE="none",
                    RB_DATA_DIR=str(tmp_path / "data"))
    from fastapi.testclient import TestClient
    s.client = TestClient(s.app)
    return s


def _import(srv, pdf: Path) -> dict:
    r = srv.client.post("/api/import/pdf", files={"file": (pdf.name, pdf.read_bytes(), "application/pdf")})
    assert r.status_code == 201, r.text
    return r.json()


def test_items_are_kept_beside_the_paper_and_cached(srv, tmp_path):
    from research_brain import pdfitems
    src = fx.make_paper(tmp_path / "paper.pdf")
    nid = _import(srv, tmp_path / "paper.pdf")["id"]
    side = pdfitems.sidecar_path(srv.store, nid)
    assert side.parent == srv.store.text_path(nid).parent and side.name == f"{nid}.items.json"
    # the imported text has the anchors
    stored = srv.store.text_path(nid).read_text(encoding="utf-8")
    assert "[Eq. (7), p. 2]" in stored and "[Eq. (8), p. 2]" in stored
    # nothing is read until it is asked for
    st = srv.client.get(f"/api/pdfitems/{nid}").json()
    assert st["state"] == "none" and not side.exists()
    before = pdfitems.built
    st = srv.client.get(f"/api/pdfitems/{nid}?build=1").json()
    assert st["state"] == "ready" and st["tables"] == 3 and st["equations"] == 2 and st["pages"] == 3
    assert pdfitems.built == before + 1 and side.is_file()
    by = {i["label"]: i for i in st["items"]}
    assert list(csv.reader(io.StringIO(by["Table 2"]["csv"]))) == src["tables"]["2"]
    assert by["Table 2"]["markdown"].startswith("| Propellant | Power (kW) | Thrust (mN) | Efficiency (%) |\n")
    assert by["Table 2"]["page"] == 3 and by["Table 3"]["page"] == 1 and by["Table 2"]["image"] == ""
    assert by["Eq. (7)"]["page"] == 2 and by["Eq. (7)"]["anchor"] == "[Eq. (7), p. 2]"
    # the equation's anchor in the stored text is the item's
    assert by["Eq. (8)"]["anchor"] in stored
    r = srv.client.get(by["Eq. (7)"]["image"])
    assert r.status_code == 200 and r.headers["content-type"] == "image/png" and r.content[:8] == b"\x89PNG\r\n\x1a\n"
    assert srv.client.get(f"/api/pdfitems/{nid}/image/t3-1.png").status_code == 404   # a trusted table has no picture
    assert srv.client.get(f"/api/pdfitems/{nid}/image/..%2Fx.png").status_code == 404
    # asked again: from the file, the PDF is not read again
    again = srv.client.get(f"/api/pdfitems/{nid}?build=1").json()
    assert again == st and pdfitems.built == before + 1
    assert srv.client.get(f"/api/pdfitems/{nid}").json() == st
    # what an anchor in an answer means
    assert srv.client.get(f"/api/pdfitems/{nid}/find", params={"label": "Eq. (8)", "page": 2}).json()["id"] == by["Eq. (8)"]["id"]
    assert srv.client.get(f"/api/pdfitems/{nid}/find", params={"label": "Table 5", "page": 9}).json()["label"] == "Table 5"
    assert srv.client.get(f"/api/pdfitems/{nid}/find", params={"label": "Eq. (99)", "page": 2}).status_code == 404
    assert srv.client.get("/api/pdfitems/no-such-paper").status_code == 404


def test_items_are_made_again_when_the_pdf_changes(srv, tmp_path):
    from research_brain import pdfitems
    fx.make_paper(tmp_path / "paper.pdf")
    nid = _import(srv, tmp_path / "paper.pdf")["id"]
    assert srv.client.get(f"/api/pdfitems/{nid}?build=1").json()["tables"] == 3
    before = pdfitems.built
    fx.make_grid(tmp_path / "other.pdf")
    srv.store.put_pdf(nid, tmp_path / "other.pdf", copy=True)
    assert srv.client.get(f"/api/pdfitems/{nid}").json()["state"] == "none"      # what was kept is the old PDF's
    st = srv.client.get(f"/api/pdfitems/{nid}?build=1").json()
    assert pdfitems.built == before + 1
    assert [i["label"] for i in st["items"]] == ["Table 1"] and st["items"][0]["rows"] == fx.GRID
    kept = json.loads(pdfitems.sidecar_path(srv.store, nid).read_text(encoding="utf-8"))
    assert kept["pdf"] == pdfitems.pdf_sig(srv.store.pdf_path(nid)) and kept["v"] == pdfitems.VERSION


def test_a_low_confidence_table_is_offered_as_its_picture(srv, tmp_path):
    fx.make_messy(tmp_path / "messy.pdf")
    nid = _import(srv, tmp_path / "messy.pdf")["id"]
    st = srv.client.get(f"/api/pdfitems/{nid}?build=1").json()
    t = st["items"][0]
    assert t["confidence"] == "low" and t["rows"] == [] and t["csv"] == "" and t["markdown"] == "" and t["why"]
    r = srv.client.get(t["image"])
    assert r.status_code == 200 and r.content[:4] == b"\x89PNG"


def test_items_go_with_the_paper_and_into_backups_and_exports(srv, tmp_path):
    from research_brain import pdfitems, snapshots, vaultzip
    fx.make_paper(tmp_path / "paper.pdf")
    nid = _import(srv, tmp_path / "paper.pdf")["id"]
    srv.client.get(f"/api/pdfitems/{nid}?build=1")
    side = pdfitems.sidecar_path(srv.store, nid)
    assert side.is_file()
    name = f"text/{nid}.items.json"
    assert name in {rel for _p, rel in vaultzip.iter_files(srv.store.root)}          # the library's export
    dest = tmp_path / "backups"
    dest.mkdir()
    res = snapshots.run(snapshots.library_of(srv.store.root), dest, remember=False)   # the backup
    assert res.get("ok", True) and not res.get("error")
    store = snapshots.store_dir(snapshots.library_of(srv.store.root), dest)
    m = snapshots.read_manifest(store, snapshots.snapshot_ids(store)[-1])
    assert any(str(e.get("path") or e.get("rel") or "").replace("\\", "/").endswith(name) for e in m["files"])
    # removed with the paper: it moves to the trash beside the note, and nothing is left in the text folder
    trash = srv.store.delete(nid)
    assert not side.exists() and (trash / side.name).is_file()


def test_scanned_pages_are_not_searched(srv, tmp_path):
    from ocr_fixture import make_scanned_pdf
    pdf = make_scanned_pdf(tmp_path / "scan.pdf")
    nid = srv.client.post("/api/notes", json={"type": "paper", "title": "A scanned paper"}).json()["id"]
    srv.store.put_pdf(nid, pdf, copy=True)
    st = srv.client.get(f"/api/pdfitems/{nid}?build=1").json()
    assert st["state"] == "ready" and st["items"] == [] and st["no_text"] == [1, 2] and st["pages"] == 2


def test_recognised_lines_keep_their_boxes(tmp_path, monkeypatch):
    """The recognised text's lines keep where they are on the page (.ocr.json "boxes", in the text's order), for
    tables and equations on scanned pages later; what was stored before is unchanged."""
    from research_brain import ocr
    lines = [{"text": "second line", "box": [0.1, 0.30, 0.9, 0.34], "conf": 0.9},
             {"text": "first line", "box": [0.1, 0.10, 0.9, 0.14], "conf": 0.9}]
    res = ocr.page_result(lines)
    assert res["text"] == "first line\nsecond line" and res["lines"] == 2
    assert res["boxes"] == [[0.1, 0.1, 0.9, 0.14], [0.1, 0.3, 0.9, 0.34]]
    spec = tmp_path / "fake-ocr.json"
    spec.write_text(json.dumps({"pages": {"1": {"lines": lines}, "2": {"text": "Plain words of the second page.", "conf": 0.9}}}),
                    encoding="utf-8")
    monkeypatch.setenv("RB_OCR_FAKE", str(spec))
    srv = load_server(monkeypatch, tmp_path, offline_scholar=True, RB_CITES_ON_IMPORT="0", RB_OCR_ENGINE="fake",
                      RB_DATA_DIR=str(tmp_path / "data"))
    from fastapi.testclient import TestClient
    from ocr_fixture import make_scanned_pdf
    from research_brain import ocr_api
    c = TestClient(srv.app)
    nid = c.post("/api/notes", json={"type": "paper", "title": "A scanned paper"}).json()["id"]
    srv.store.put_pdf(nid, make_scanned_pdf(tmp_path / "scan.pdf"), copy=True)
    assert c.post(f"/api/ocr/paper/{nid}").status_code == 202
    assert ocr_api.ctx.jobs.wait(30)
    kept = ocr.load(srv.store, nid)["pages"]
    assert kept["1"]["text"] == "first line\nsecond line" and kept["1"]["boxes"] == res["boxes"]
    assert "boxes" not in kept["2"] and set(kept["2"]) >= {"text", "conf", "low", "engine", "at"}


# ---------------------------------------------------------------- three papers in other layouts
def _paper_items(pdf: Path) -> dict:
    from research_brain import pdfitems
    return pdfitems.extract_inprocess(pdf)


def test_a_two_column_journal_page(tmp_path):
    """Two columns on A4: an aligned pair of numbered equations is two equations, one without a number is found
    by being centred, a fraction is one equation; a table between double rules with a header on two rows."""
    pdf, truth = fx.make_paper_a(tmp_path / "a.pdf")
    d = _paper_items(pdf)
    tables = {i["n"]: i for i in d["items"] if i["kind"] == "table"}
    assert set(tables) == {"I", "II"}
    for n, rows, _where in truth["tables"]:
        assert tables[n]["confidence"] == "high", tables[n]["why"]
        assert tables[n]["rows"] == rows
    assert tables["II"]["rows"][0] == ["Case", "Measured u (km/s)", "Measured z (mm)", "Simulated u (km/s)", "Simulated z (mm)"]
    assert tables["I"]["page"] == 1 and tables["II"]["page"] == 2
    eqs = [(i["label"], i["page"]) for i in d["items"] if i["kind"] == "equation"]
    assert eqs == [("Eq. (1)", 1), ("Eq. (2)", 1), ("Eq. (3)", 1), ("Eq. #1", 1), ("Eq. (4)", 2)]
    by = {i["label"]: i for i in d["items"] if i["kind"] == "equation"}
    assert by["Eq. (2)"]["box"][1] >= by["Eq. (3)"]["box"][3] - 4          # the pair is cut between its two lines
    assert by["Eq. (4)"]["box"][3] - by["Eq. (4)"]["box"][1] > 24          # the whole fraction
    assert by["Eq. #1"]["box"][0] > 300                                    # in the right column, not across the page
    from research_brain import pdftext
    text, _ = pdftext.extract_inprocess(pdf)
    assert re.findall(r"\[Eq\. [^\]]+\]", text) == ["[Eq. (1), p. 1]", "[Eq. (2), p. 1]", "[Eq. (3), p. 1]",
                                                    "[Eq. #1, p. 1]", "[Eq. (4), p. 2]"]


def test_a_plot_is_no_table_and_its_legend_no_equation(tmp_path):
    """One column in Helvetica: the plot's axes and grid lines are not a table and "T = 300 K" in its legend is
    not an equation; the table under it has headings for groups of rows, a first cell on two lines, labels wider
    than their values, an empty cell, and "118" set in narrow digits stays 118."""
    pdf, truth = fx.make_paper_b(tmp_path / "b.pdf")
    d = _paper_items(pdf)
    assert [(i["label"], i["page"]) for i in d["items"]] == [("Eq. (2.1)", 1), ("Table 4", 2)]
    t = d["items"][1]
    assert t["confidence"] == "high", t["why"]
    assert t["rows"] == truth["tables"][0][1]
    assert t["rows"][3] == ["Cu on SiO2, annealed", "118", "\u22120.4", "2.05"]
    assert t["rows"][1] == ["Sputtered", "", "", ""] and t["rows"][6] == ["Al on glass", "", "1.1", "3.42"]
    assert t["caption"].startswith("Table 4. Film properties.")


def test_a_grid_with_a_spanning_header_and_a_ragged_table_without_rules(tmp_path):
    """A header cell over three columns stands for each of them, and the values under it stay three cells; a
    table with no rules whose rows have different numbers of cells is not trusted."""
    pdf, truth = fx.make_paper_c(tmp_path / "c.pdf")
    d = _paper_items(pdf)
    tables = {i["n"]: i for i in d["items"] if i["kind"] == "table"}
    assert tables["1"]["confidence"] == "high" and tables["1"]["rows"] == truth["tables"][0][1]
    assert tables["1"]["rows"][3] == ["Third", "100", "200", "200"]
    assert tables["1"]["caption"].endswith("to recover the weaker lines.")   # both lines of the caption
    assert tables["2"]["confidence"] == "low" and tables["2"]["rows"] == [] and tables["2"]["id"] in d["images"]
    assert [i["label"] for i in d["items"] if i["kind"] == "equation"] == ["Eq. (A1)"]
