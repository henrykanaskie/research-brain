"""A figure of a paper in the library on a slide (app/slides_paperfig.py): "Fig. 3 in [[note-id]]".

The paper is built here (tests/slides_paperfig_fixture.py): numbered figures with their captions, a page in two
columns, a figure of two panels, a caption that stands over its figure, and a figure number the text mentions that
the paper does not have. The part of the page the app cuts encloses the drawing with its panels and leaves out the
caption and the running text; a figure that is not there is said to be missing (and a page is offered), never
another one in its place; the slide carries the credit line, the references slide the full reference, and the
picture the caption as its alternative text.
"""
from __future__ import annotations

import io
import json
import sys
from pathlib import Path

import pytest

pytest.importorskip("pptx")
pytest.importorskip("reportlab")
from pptx import Presentation  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent))
import slides_paperfig_fixture as F  # noqa: E402
from test_agents import data_dir  # noqa: E402,F401  (fixture)
from rb_app import load_server  # noqa: E402

from research_brain import slides_paperfig as P  # noqa: E402

PAPER = {"type": "paper", "title": "Thrust of a Hall thruster on three propellants", "authors": ["Bray, A.", "Ng, K.", "Osei, R."],
         "year": 2002, "venue": "Journal of Propulsion"}
CREDIT = "From Bray et al., Journal of Propulsion 2002, Fig. 3."
REFERENCE = "A. Bray, K. Ng, and R. Osei, Thrust of a Hall thruster on three propellants, Journal of Propulsion (2002)."


@pytest.fixture(scope="module")
def paper(tmp_path_factory):
    d = tmp_path_factory.mktemp("paperfig")
    truth = F.build(d / "paper.pdf")
    return d / "paper.pdf", truth, P.locate_inprocess(d / "paper.pdf")


def _inside(inner, outer, slack=0.0) -> bool:
    return (inner[0] >= outer[0] - slack and inner[1] >= outer[1] - slack and inner[2] <= outer[2] + slack and inner[3] <= outer[3] + slack)


def _apart(a, b) -> bool:
    return a[2] <= b[0] or b[2] <= a[0] or a[3] <= b[1] or b[3] <= a[1]


def _grown(b, by):
    return (b[0] - by, b[1] - by, b[2] + by, b[3] + by)


def _ink(pdf, page_no, size, box):
    """Where the page has ink inside `box`, in PDF points (left, bottom, right, top), or None: the page drawn at
    four pixels a point and looked at."""
    from PIL import Image, ImageChops
    W, H = size
    k = 4
    im = Image.open(io.BytesIO(P.crop_inprocess(pdf, page_no, None, int(round(max(W, H) * k))))).convert("L")
    k = im.size[0] / W
    part = im.crop((int(box[0] * k), int((H - box[3]) * k), int(box[2] * k), int((H - box[1]) * k)))
    bb = ImageChops.invert(part).point(lambda v: 255 if v > 40 else 0).getbbox()
    if bb is None:
        return None
    return (box[0] + bb[0] / k, box[3] - bb[3] / k, box[0] + bb[2] / k, box[3] - bb[1] / k)


@pytest.mark.parametrize("n", ["1", "2", "3", "4"])
def test_the_crop_encloses_the_drawing_and_leaves_out_the_caption_and_the_text(paper, n):
    pdf, truth, found = paper
    want = truth["figures"][n]
    got = next(f for f in found["figures"] if f["n"] == n)
    assert got["page"] == want["page"] and got["conf"] == "ok"
    box = got["box"]
    # every mark of the drawing (its curves, axis numbers and axis titles, each panel and its letter) is in the
    # picture: the fixture says where the figure may draw, the page drawn says where it did
    ink = _ink(pdf, want["page"], truth["size"], want["graphic"])
    assert ink and _inside(ink, box, 0.6), (box, ink)
    for panel in want.get("panels") or []:
        assert _inside(_ink(pdf, want["page"], truth["size"], panel), box, 0.6), "both panels of the figure"
    # and nothing else of the page
    assert _apart(box, want["caption"]), "the caption is not in the picture"
    for body in truth["body"][want["page"]]:
        assert _apart(box, body), "nor the running text"
    assert _inside(box, _grown(ink, 8)), "no wide margin of the page around it"
    assert got["caption"].split()[0] in ("Figure", "Fig.", "FIG.") and F.CAPTIONS[n][:40] in " ".join(got["caption"].split())


def test_a_figure_the_text_only_mentions_is_not_found(paper):
    _pdf, _truth, found = paper
    assert [f["n"] for f in found["figures"]] == ["1", "2", "3", "4"], "Figure 9 shows ... and see Fig. 7 are not captions"
    assert found["pages"] == 3 and len(found["sizes"]) == 3


def test_the_crop_is_drawn_sharp_and_in_its_shape(paper):
    from PIL import Image
    pdf, _truth, found = paper
    f = next(f for f in found["figures"] if f["n"] == "3")
    im = Image.open(io.BytesIO(P.crop_inprocess(pdf, f["page"], f["box"], 1000)))
    w, h = f["box"][2] - f["box"][0], f["box"][3] - f["box"][1]
    assert max(im.size) == pytest.approx(1000, abs=2) and im.size[0] / im.size[1] == pytest.approx(w / h, rel=0.01)
    # as large as asked, up to six pixels a point (432 dots an inch of the paper's page)
    big = Image.open(io.BytesIO(P.crop_inprocess(pdf, f["page"], f["box"], P.CROP_SIDE)))
    assert max(big.size) == pytest.approx(min(P.CROP_SIDE, 6 * max(w, h)), abs=2)
    px = im.convert("L")
    assert px.getextrema()[0] < 80, "the drawing is in it"
    page = Image.open(io.BytesIO(P.crop_inprocess(pdf, 2, None, 900)))
    assert max(page.size) == pytest.approx(900, abs=2) and page.size[1] > page.size[0], "the whole page, upright"
    with pytest.raises(Exception):
        P.crop_inprocess(pdf, 9, None, 900)


def test_what_a_slide_may_say_of_a_paper_figure():
    assert P.from_text("Fig. 3 in [[bray-2002]]") == {"note": "bray-2002", "n": "3"}
    assert P.from_text("Figure S2 of [[bray-2002|Bray 2002]]") == {"note": "bray-2002", "n": "S2"}
    assert P.from_text("the thrust curve") is None and P.from_text("Fig. 3 in the paper") is None
    assert P.clean({"note": "bray-2002", "n": 3, "page": "2", "crop": [10, 20, 200, 300], "credit": "  Adapted   from Bray  ", "how": "adapted"}) == \
        {"note": "bray-2002", "n": "3", "page": 2, "crop": [10.0, 20.0, 200.0, 300.0], "credit": "Adapted from Bray", "how": "adapted"}
    # a name that is no note's, or neither a figure number nor a part of a page: not a paper figure
    for bad in (None, "x", {}, {"note": "../../etc/passwd", "n": "1"}, {"note": "a b", "n": "1"}, {"note": "ok"}, {"note": "ok", "page": 2},
                {"note": "ok", "page": 2, "crop": [1, 2, 3]}, {"note": "ok", "page": 2, "crop": [300, 20, 200, 300]},
                {"note": "ok", "page": 2, "crop": [1, 2, float("nan"), 9]}, {"note": "ok", "n": "3; drop"}):
        assert P.clean(bad) is None, bad
    assert P.clean({"note": "ok", "n": "3", "how": "stolen", "crop": "all"}) == {"note": "ok", "n": "3"}


def test_the_credit_line_and_the_reference():
    assert P.credit(PAPER, "3") == CREDIT
    assert P.credit(PAPER, "3", "adapted") == "Adapted from Bray et al., Journal of Propulsion 2002, Fig. 3."
    assert P.credit({**PAPER, "authors": ["Ada Bray", "Kim Ng"]}, "S1") == "From Bray and Ng, Journal of Propulsion 2002, Fig. S1."
    assert P.credit({"title": "Untitled thing", "authors": ["Ada Bray"]}, "") == "From Bray."
    parts = P.cite_parts(PAPER)
    assert parts["reference"] == REFERENCE and parts["who"] == "Bray et al." and parts["year"] == "2002"
    from research_brain import cite
    assert parts["key"] == cite.base_key(cite.csl_for(PAPER)), "the paper's key is the Cite list's"


@pytest.fixture()
def lib(tmp_path, monkeypatch, data_dir):
    """A library with the paper and its PDF, and the slides module standing on it."""
    monkeypatch.setenv("RB_PDF_INPROCESS", "1")
    from research_brain import slides as S
    from research_brain.store import Store
    F.build(tmp_path / "paper.pdf")
    st = Store(tmp_path / "vault")
    n = st.create(dict(PAPER))
    st.put_pdf(n["id"], tmp_path / "paper.pdf", copy=True)
    bare = st.create({"type": "paper", "title": "A paper without its PDF", "authors": ["Solo, H."], "year": 2011})
    monkeypatch.setattr(S.ctx, "store", st)
    return S, st, n["id"], bare["id"]


def _deck(nid, n="3", **more):
    return {"title": "Paper figures", "template": "@lab", "slides": [
        {"layout": "title", "title": "Paper figures"},
        {"layout": "figure", "title": "Current density peaks on the axis", "figure": f"Fig. {n} in [[{nid}]]", "bullets": ["Peak at the exit plane"], **more},
        {"layout": "bullets", "title": "Points", "bullets": ["One", "Two"]}]}


def _texts(prs) -> list[list[str]]:
    return [[sh.text_frame.text for sh in sl.shapes if sh.has_text_frame and sh.text_frame.text.strip()] for sl in prs.slides]


def test_the_slide_shows_the_figure_with_its_credit_and_the_deck_its_reference(lib):
    S, st, nid, _bare = lib
    o, _w = S.normalize(_deck(nid))
    assert o["slides"][1]["paper_fig"] == {"note": nid, "n": "3"} and not o["slides"][1].get("figure")
    v = S.preview(o, "@lab")
    info = v["paper_figs"]["101"]
    assert info["status"] == "ok" and info["page"] == 2 and info["credit"] == CREDIT and info["reference"] == REFERENCE
    assert info["alt"].startswith("Figure 3. Ion current density (a) along the channel axis")
    assert info["url"].startswith(f"/api/slides/paperfig/{nid}/image?page=2&")
    p = next(q for q in v["planned"] if q["layout"] == "figure")
    assert p["figure"] == 101 and p["caption"] == CREDIT
    refs = next(q for q in v["planned"] if q["layout"] == "references")
    assert refs["bullets"] == [REFERENCE]
    pic = next(q for pr in v["prims"] for q in pr if q.get("type") == "pic" and q.get("figure") == 101)
    assert pic["alt"] == info["alt"]
    # the file
    raw, _name = S.export(o, "@lab", {}, None)
    prs = Presentation(io.BytesIO(raw))
    texts = _texts(prs)
    at = next(i for i, t in enumerate(texts) if "Current density peaks on the axis" in t)
    assert CREDIT in texts[at], texts[at]
    pics = [sh for sh in prs.slides[at].shapes if sh._element.tag.endswith("}pic")]
    assert len(pics) == 1
    assert pics[0]._element.xpath(".//p:cNvPr")[0].get("descr") == info["alt"]
    w, h = pics[0].image.size
    assert max(w, h) >= 1300 and w / h == pytest.approx(info["aspect"], rel=0.02), "the crop itself, sharp"
    assert any(REFERENCE in " ".join(t) for t in texts if "References" in t)
    # the picture is kept beside the paper's text, and read from there the next time
    side = P.sidecar_path(st, nid)
    assert side.is_file() and side.parent == st.text_dir and side.name == f"{nid}.figs.json"
    made = P.built
    assert S.preview(o, "@lab")["paper_figs"]["101"]["status"] == "ok" and P.built == made, "the PDF is not read again"
    # a PDF of the deck has it too
    from research_brain import slides_pdf  # noqa: F401
    o2, pinfo = S.with_paper_figures(o)
    assert list(S._paper_pictures(pinfo)) == ["101"]


def test_a_figure_that_is_not_there_is_said_to_be_missing_never_another_one(lib):
    S, _st, nid, bare = lib
    o, _w = S.normalize(_deck(nid, n="12"))
    v = S.preview(o, "@lab")
    info = v["paper_figs"]["101"]
    assert info["status"] == "not_found" and info["url"] is None and info["pages"] == 3
    assert info["why"] == "Figure 12 could not be found in this paper: choose a page and the part of it to show."
    p = next(q for q in v["planned"] if q["layout"] == "figure")
    assert not p.get("figure"), "no picture stands in for it"
    raw, _n = S.export(o, "@lab", {}, None)
    prs = Presentation(io.BytesIO(raw))
    assert not [sh for sl in prs.slides for sh in sl.shapes if sh._element.tag.endswith("}pic")]
    assert any("Insert: Fig. 12 in Bray et al. 2002" in t for sl in _texts(prs) for t in sl)
    # the page and the part of it the user chooses is then the figure, credited as adapted
    o["slides"][1]["paper_fig"] = {"note": nid, "n": "12", "page": 3, "crop": [150, 300, 460, 500], "how": "adapted"}
    o, _w = S.normalize(o)
    info = S.preview(o, "@lab")["paper_figs"]["101"]
    assert info["status"] == "ok" and info["page"] == 3 and info["box"] == [150.0, 300.0, 460.0, 500.0]
    assert info["credit"] == "Adapted from Bray et al., Journal of Propulsion 2002, Fig. 12."
    # a credit the user wrote is the credit
    o["slides"][1]["paper_fig"]["credit"] = "Redrawn after Bray (2002)"
    assert S.preview(S.normalize(o)[0], "@lab")["paper_figs"]["101"]["credit"] == "Redrawn after Bray (2002)"
    # a paper without its PDF, and one that is not in the library
    for note, status in ((bare, "no_pdf"), ("no-such-paper", "no_paper")):
        info = S.preview(S.normalize(_deck(note))[0], "@lab")["paper_figs"]["101"]
        assert info["status"] == status and info["why"]


def test_two_figures_of_a_paper_are_one_reference_and_a_chart_beside_them_stays_a_chart(lib):
    S, _st, nid, _bare = lib
    d = _deck(nid)
    d["slides"].insert(2, {"layout": "figure", "title": "The plume", "figure": f"Fig. 2 in [[{nid}]]"})
    d["slides"].insert(3, {"layout": "figure", "title": "Our rates", "figure": 1})
    o, _w = S.normalize(d)
    v = S.preview(o, "@lab", figures=1)
    assert sorted(v["paper_figs"]) == ["101", "102"]
    assert next(q for q in v["planned"] if q["layout"] == "references")["bullets"] == [REFERENCE]
    import base64
    from PIL import Image
    b = io.BytesIO()
    Image.new("RGB", (760, 456), "white").save(b, "PNG")
    chart = {"kind": "bar", "x": "g", "y": "v", "data": [{"g": "a", "v": 1}, {"g": "b", "v": 3}]}
    raw, _n = S.export(o, "@lab", {"1": "data:image/png;base64," + base64.b64encode(b.getvalue()).decode()}, None, charts={"1": json.dumps(chart)})
    prs = Presentation(io.BytesIO(raw))
    kinds = [("chart" if getattr(sh, "has_chart", False) and sh.has_chart else "picture") for sl in prs.slides for sh in sl.shapes
             if sh._element.tag.endswith("}pic") or (getattr(sh, "has_chart", False) and sh.has_chart)]
    assert kinds == ["picture", "picture", "chart"]


@pytest.fixture()
def server(tmp_path, monkeypatch, data_dir):
    monkeypatch.setenv("RB_PDF_INPROCESS", "1")
    srv = load_server(monkeypatch, tmp_path, fake_claude=False, RB_MEMORY_WATCH="0", RB_WATCH="0")
    F.build(tmp_path / "paper.pdf")
    n = srv.store.create(dict(PAPER))
    srv.store.put_pdf(n["id"], tmp_path / "paper.pdf", copy=True)
    bare = srv.store.create({"type": "paper", "title": "A paper without its PDF", "authors": ["Solo, H."], "year": 2011})
    from fastapi.testclient import TestClient
    with TestClient(srv.app) as c:
        yield c, n["id"], bare["id"]


def test_the_picker_is_served_papers_figures_and_pictures(server):
    from PIL import Image
    c, nid, bare = server
    got = c.get("/api/slides/paperfig/papers").json()["papers"]
    assert [p["id"] for p in got] == [nid], "only a paper with its PDF here"
    assert got[0]["label"] == "Bray et al. 2002"
    assert c.get("/api/slides/paperfig/papers", params={"q": "hall bray"}).json()["papers"][0]["id"] == nid
    assert c.get("/api/slides/paperfig/papers", params={"q": "tokamak"}).json()["papers"] == []
    d = c.get(f"/api/slides/paperfig/{nid}").json()
    assert d["state"] == "ready" and d["pages"] == 3 and d["reference"] == REFERENCE and d["permission"] == P.PERMISSION
    assert [(f["n"], f["page"], f["conf"]) for f in d["figures"]] == [("1", 1, "ok"), ("2", 2, "ok"), ("3", 2, "ok"), ("4", 3, "ok")]
    assert d["figures"][2]["credit"] == CREDIT
    for f in d["figures"]:
        r = c.get(f["thumb"])
        assert r.status_code == 200 and r.headers["content-type"] == "image/png"
        assert max(Image.open(io.BytesIO(r.content)).size) == pytest.approx(P.THUMB, abs=2)
    page = c.get(f"/api/slides/paperfig/{nid}/image", params={"page": 2, "side": 1500})
    assert page.status_code == 200 and Image.open(io.BytesIO(page.content)).size[1] > 1000
    assert c.get(f"/api/slides/paperfig/{bare}").json()["state"] == "no_pdf"
    # what it refuses
    assert c.get("/api/slides/paperfig/no-such-paper").status_code == 404
    assert c.get(f"/api/slides/paperfig/{nid}/image", params={"page": 9}).status_code == 404
    assert c.get(f"/api/slides/paperfig/{nid}/image", params={"page": 1, "box": "1,2,x,4"}).status_code == 400
    assert c.get(f"/api/slides/paperfig/{nid}/image", params={"page": 1, "box": "1,2,3"}).status_code == 400
    assert c.get(f"/api/slides/paperfig/{bare}/image", params={"page": 1}).status_code == 404
    assert c.get("/api/slides/paperfig/..%2F..%2Fstate/image", params={"page": 1}).status_code in (400, 404)
    # the deck made through the API carries the figure
    deck = _deck(nid)
    v = c.post("/api/slides/preview", json={"outline": deck, "template": "@lab"}).json()
    assert v["paper_figs"]["101"]["status"] == "ok"
    assert c.get(v["paper_figs"]["101"]["url"]).status_code == 200
    # and so does its PDF: the crop is on the figure's page, the credit under it
    pypdf = pytest.importorskip("pypdf")
    r = c.post("/api/slides/pdf", json={"outline": deck, "template": "@lab"}).json()
    assert "url" in r, r
    pdf = pypdf.PdfReader(io.BytesIO(c.get(r["url"]).content))
    at = next(i for i, pg in enumerate(pdf.pages) if "Current density peaks" in pg.extract_text())
    assert len(list(pdf.pages[at].images)) == 1 and "From Bray et al., Journal of Propulsion 2002, Fig. 3." in " ".join(pdf.pages[at].extract_text().split())
    assert not any(len(list(pg.images)) for i, pg in enumerate(pdf.pages) if i != at)


def test_the_pdf_is_read_in_the_limited_child(tmp_path, monkeypatch):
    """Without RB_PDF_INPROCESS the paper is opened in the child process the app reads PDFs in, and what it finds
    is what reading it here finds."""
    monkeypatch.delenv("RB_PDF_INPROCESS", raising=False)
    F.build(tmp_path / "paper.pdf")
    here = P.locate_inprocess(tmp_path / "paper.pdf")
    there = P.locate(tmp_path / "paper.pdf")
    assert [(f["n"], f["page"], f["box"]) for f in there["figures"]] == [(f["n"], f["page"], f["box"]) for f in here["figures"]]
    png = P.crop(tmp_path / "paper.pdf", 2, there["figures"][2]["box"], 400)
    assert png[:8] == b"\x89PNG\r\n\x1a\n"
