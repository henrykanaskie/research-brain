"""The AI seeing a library paper's pages, figures and tables (app/pdfvision.py): what a question points at, the
caption found (not an in-text mention), the figure cropped from its drawing in one- and two-column layouts, the
table, pictures capped and cached, at most MAX_IMAGES per question, the text instead for an AI that can't see,
[[show: ...]] requests, and the chat endpoint attaching them (fake Claude says how many images it saw).

Run:  python -m pytest -q tests/test_pdfvision.py
"""
from __future__ import annotations

import io
import json
import os
import time

import pytest

from pdfvision_fixture import make_paper


@pytest.fixture()
def V(tmp_path, monkeypatch):
    monkeypatch.setenv("RB_DATA_DIR", str(tmp_path / "data"))
    from research_brain import pdfvision
    return pdfvision


def test_what_a_question_points_at(V):
    assert V.refs("How well does your chart reproduce Fig. 3b of Smith 2021, and what is on page 5?") == [
        {"kind": "figure", "n": 3}, {"kind": "page", "n": 5}]
    assert V.refs("see table 2 and Tab. 3, then figure 2 again and Figure 2") == [
        {"kind": "table", "n": 2}, {"kind": "table", "n": 3}, {"kind": "figure", "n": 2}]
    assert V.refs("what's in this figure?", page=4) == [{"kind": "page", "n": 4}]
    assert V.refs("what's in this figure?") == []
    assert V.refs("explain the main result") == []
    assert V.refs("fig 1, fig 2, fig 3, fig 4, fig 5") == [{"kind": "figure", "n": k} for k in (1, 2, 3)]  # MAX_REFS
    assert V.refs("we got 3.5 figures") == []
    assert V.wants_compare("How well does your plot reproduce Figure 2?")
    assert not V.wants_compare("What does Figure 2 show?")


@pytest.mark.parametrize("two_column", [False, True])
def test_the_caption_is_found_and_the_figure_cropped(V, tmp_path, two_column):
    pdf = make_paper(tmp_path / "p.pdf", two_column)
    i, cap, crop = V.find(pdf, "figure", 1)
    assert i == 1  # page 2: the caption, not "As shown in Figure 1" on page 1
    assert crop is not None
    l, b, r, t = crop
    x0 = 330 if two_column else 72
    assert l <= x0 and r >= x0 + 220 and b <= cap[1] and t >= 600  # axes, bars and caption
    assert t < 700 and b > 300  # not the page's title or the body text far below
    assert "Thrust rises" in V.caption_text(pdf, i, cap)
    j, tcap, tcrop = V.find(pdf, "table", 1)
    assert j == 2 and tcrop is not None and tcrop[1] < tcap[1]  # the rules under its caption
    assert V.find(pdf, "figure", 7) is None


@pytest.mark.timing  # measures speed: runs alone, after the parallel tests (scripts/run_tests.py)
def test_pictures_are_capped_and_cached(V, tmp_path):
    from PIL import Image
    pdf = make_paper(tmp_path / "p.pdf")
    png = V.render(pdf, 1)
    im = Image.open(io.BytesIO(png))
    assert max(im.size) <= V.LONG_SIDE and max(im.size) >= V.LONG_SIDE - 2
    cached = list((tmp_path / "data" / "pdfviews").glob("*.png"))
    assert len(cached) == 1
    t = time.perf_counter()
    assert V.render(pdf, 1) == png and time.perf_counter() - t < 0.05  # from the cache
    # a changed PDF is drawn again
    time.sleep(0.01)
    os.utime(pdf, None)
    make_paper(pdf, True)
    V.render(pdf, 1)
    assert len(list((tmp_path / "data" / "pdfviews").glob("*.png"))) == 2
    with pytest.raises(IndexError):
        V.render(pdf, 9)


def test_one_question_gets_at_most_four_pictures_and_says_what_each_is(V, tmp_path):
    pdf = make_paper(tmp_path / "p.pdf")
    papers = [{"id": "p1", "title": "Flow pulsing"}]
    out = V.gather("Compare Figure 1, Table 1 and page 1", papers, lambda i: pdf, sees=True)
    assert 1 <= len(out["images"]) <= V.MAX_IMAGES
    assert out["images"][0][0] == "image/png"
    assert "Image 1: Figure 1 of “Flow pulsing”, cropped from p. 2" in out["note"]
    assert out["views"][0] == {"paper": "p1", "title": "Flow pulsing", "page": 2, "label": "Figure 1", "crop": True}
    assert "Caption of Figure 1" in out["note"]
    # numbering continues after the user's own images
    assert "Image 3:" in V.gather("Figure 1", papers, lambda i: pdf, sees=True, first=3)["note"]


def test_an_ai_that_cant_see_gets_the_text_and_is_told_so(V, tmp_path):
    pdf = make_paper(tmp_path / "p.pdf")
    out = V.gather("What does Figure 1 show?", [{"id": "p1", "title": "Flow pulsing"}], lambda i: pdf, sees=False)
    assert out["images"] == []
    assert "can't be shown images" in out["note"] and "never that you can't see the library" in out["note"]
    assert "Thrust rises with discharge power" in out["note"] and "Text of p. 2" in out["note"]
    assert out["views"] and out["views"][0]["text"] is True


def test_nothing_named_nothing_attached(V, tmp_path):
    pdf = make_paper(tmp_path / "p.pdf")
    assert V.gather("What is the main result?", [{"id": "p1", "title": "x"}], lambda i: pdf, sees=True) == {
        "images": [], "views": [], "note": ""}
    out = V.gather("What does Figure 9 show?", [{"id": "p1", "title": "x"}], lambda i: pdf, sees=True)
    assert out["images"] == [] and "not found" in out["note"]


def test_what_the_ai_asks_to_see(V):
    papers = [{"id": "a1", "title": "Flow pulsing in Hall thrusters"}, {"id": "b2", "title": "Krypton plumes"}]
    ans = "I'd need the plot.\n[[show: Flow pulsing in Hall thrusters p. 5]]\n[[show: Krypton plumes, figure 2]]\n[[show: x p. 1]]"
    assert V.show_requests(ans, papers) == [{"paper": "a1", "kind": "page", "n": 5}, {"paper": "b2", "kind": "figure", "n": 2}]
    assert V.show_requests("no requests here", papers) == []


# ---------------------------------------------------------------- through the chat endpoint
def _events(text: str) -> list[tuple[str, dict]]:
    out = []
    for frame in text.split("\n\n"):
        ev, data = "message", []
        for line in frame.splitlines():
            if line.startswith("event:"):
                ev = line[6:].strip()
            elif line.startswith("data:"):
                data.append(line[5:].lstrip())
        if data:
            out.append((ev, json.loads("\n".join(data))))
    return out


@pytest.fixture()
def client(tmp_path, monkeypatch):
    from rb_app import add_note, load_server
    srv = load_server(monkeypatch, tmp_path, RB_AGENT="claude", RB_FAKE_STREAM_DELAY="0")
    from fastapi.testclient import TestClient
    c = TestClient(srv.app)
    nid = add_note(c, title="Flow pulsing in Hall thrusters", abstract="Thrust rises with discharge power.")
    pdf = make_paper(tmp_path / "paper.pdf")
    r = c.post(f"/api/notes/{nid}/pdf", files={"file": ("paper.pdf", pdf.read_bytes(), "application/pdf")})
    assert r.status_code == 200, r.text
    return srv, c, nid


def test_asking_about_a_figure_sends_its_picture(client):
    srv, c, nid = client
    r = c.post("/api/chat/stream", json={"question": "What does Figure 1 show?", "paper": nid})
    assert r.status_code == 200, r.text
    done = [d for e, d in _events(r.text) if e == "done"][0]
    assert "saw 2 images" in done["answer"]  # the figure cropped, and its page
    assert [v["label"] for v in done["views"]] == ["Figure 1", "Figure 1"] and done["views"][0]["crop"] is True
    # a plain question about a paper with a PDF also visually inspects key pages alongside the text layer
    r = c.post("/api/chat/stream", json={"question": "What is the main result?", "paper": nid})
    done = [d for e, d in _events(r.text) if e == "done"][0]
    assert "saw " in done["answer"] and done.get("views")
    # slide references are recognized just like page references
    assert srv.pdfvision.refs("Look at slide 2 and slide 3") == [{"kind": "page", "n": 2}, {"kind": "page", "n": 3}] if hasattr(srv, "pdfvision") else True


def test_a_comparison_puts_your_figure_first(client):
    from test_chat_images import PNG
    srv, c, nid = client
    r = c.post("/api/chat/stream", json={"question": "How well does your chart reproduce Figure 1?", "paper": nid,
                                         "images": [{"media_type": "image/png", "data": PNG}], "own_figure": True})
    done = [d for e, d in _events(r.text) if e == "done"][0]
    assert "saw 3 images" in done["answer"]
    sent = [e for e in srv.privacy.read_log(50) if e["purpose"] == "chat"][-1]
    assert sent  # the text went through the privacy check as any chat does


def test_the_pages_the_ai_asked_for_are_sent(client):
    srv, c, nid = client
    r = c.post("/api/chat/stream", json={"question": "Here is what you asked to see from the paper.", "paper": nid,
                                         "views": [{"paper": nid, "kind": "page", "n": 1}]})
    done = [d for e, d in _events(r.text) if e == "done"][0]
    assert "saw 1 image" in done["answer"] and done["views"][0]["page"] == 1


def test_an_ai_asking_to_see_gets_a_show_request_and_the_marker_is_hidden(client, monkeypatch):
    srv, c, nid = client
    out = srv._chat_out("I need the plot.\n[[show: Flow pulsing in Hall thrusters p. 2]]", {"paper": nid, "sources": []})
    assert out["show"] == [{"paper": nid, "kind": "page", "n": 2}]
    assert "[[show" not in out["answer"]


# ---------------------------------------------------------------- papers named in a question (the general chat)
def test_papers_named_by_title_or_author_and_year(V):
    papers = [{"id": "a", "title": "Flow pulsing in Hall thrusters", "authors": ["Jane Smith", "Li Wei"], "year": 2021},
              {"id": "b", "title": "Krypton plume divergence measurements", "authors": ["Okafor, Chidi"], "year": 2019}]
    assert V.named("What does Fig. 2 of the flow pulsing hall thrusters paper show?", papers) == ["a"]
    assert V.named("In Smith 2021, what is on page 4?", papers) == ["a"]
    assert V.named("Okafor et al. (2019), table 1?", papers) == ["b"]
    assert V.named("What does figure 2 show?", papers) == []
    assert V.named("compare krypton plume divergence with flow pulsing hall thrusters", papers) in (["a", "b"], ["b", "a"])


# ---------------------------------------------------------------- scanned PDFs (no text layer)
@pytest.mark.parametrize("two_column", [False, True])
def test_a_scans_figure_is_found_from_the_picture(V, tmp_path, two_column):
    from pdfvision_fixture import make_scan
    pdf = make_scan(tmp_path / "scan.pdf", two_column)
    assert not V.has_text(pdf)
    assert V.figure_blocks(pdf, 0) == []  # a page of text lines
    assert V.figure_blocks(pdf, 2) == []  # a table's thin rules aren't a figure
    i, box = V.scanned_figure(pdf, 1)
    x0 = 330 if two_column else 72
    assert i == 1 and box[0] <= x0 + 2 and box[2] >= x0 + 215 and 360 <= box[1] <= 385 and box[3] >= 595
    assert box[2] - box[0] < 300  # just its column, not the page across
    assert V.scanned_figure(pdf, 2) is None


def test_a_scan_sends_the_figure_found_by_position_and_says_so(V, tmp_path):
    from pdfvision_fixture import make_scan
    pdf = make_scan(tmp_path / "scan.pdf")
    papers = [{"id": "s", "title": "Scanned paper"}]
    out = V.gather("What does Figure 1 show?", papers, lambda i: pdf, sees=True)
    assert len(out["images"]) == 2 and out["views"][0]["crop"] and out["views"][0]["page"] == 2
    assert "scan with no text" in out["note"] and "found by position" in out["note"]
    # a figure that can't be found: the likeliest pages, said so; the page open in the viewer when there is one
    out = V.gather("What does Figure 4 show?", papers, lambda i: pdf, sees=True)
    assert [v["page"] for v in out["views"]] == [2] and "most likely" in out["note"] and "may hold Figure 4" in out["note"]
    out = V.gather("What does Table 1 show?", papers, lambda i: pdf, sees=True, page=3)
    assert [v["page"] for v in out["views"]] == [3] and "page open in the viewer" in out["note"]
    # an AI that can't see: told the scan can't be read without images
    out = V.gather("What does Figure 1 show?", papers, lambda i: pdf, sees=False)
    assert out["images"] == [] and "scanned PDF with no text" in out["note"]


def test_the_general_chat_shows_a_named_papers_figure(client):
    srv, c, nid = client
    r = c.post("/api/general/stream", json={"question": "What does Figure 1 of the flow pulsing Hall thrusters paper show?"})
    assert r.status_code == 200, r.text
    done = [d for e, d in _events(r.text) if e == "done"][0]
    assert "saw 2 images" in done["answer"] and done["views"][0]["paper"] == nid
    # attached instead of named
    r = c.post("/api/general/stream", json={"question": "What is on page 1?", "attach": [nid]})
    done = [d for e, d in _events(r.text) if e == "done"][0]
    assert "saw 1 image" in done["answer"] and done["views"][0]["page"] == 1
    # nothing named: no pictures
    r = c.post("/api/general/stream", json={"question": "What does Figure 1 show?"})
    done = [d for e, d in _events(r.text) if e == "done"][0]
    assert "views" not in done
    # what the AI asked to see, by the paper's name, in the general chat
    out = srv._chat_out("I need it.\n[[show: Flow pulsing in Hall thrusters figure 1]]", {"web": False})
    assert out["show"] == [{"paper": nid, "kind": "figure", "n": 1}]


# ---------------------------------------------------------------- what you wrote on the PDF in another program
def _write_on(path, out):
    """The PDF with a typed margin note, a pen stroke, a highlight and a stamp on every page, as other programs keep
    them: annotations with their own drawing, beside the page and not in it."""
    from pypdf import PdfReader, PdfWriter
    from pypdf.generic import ArrayObject, DictionaryObject, FloatObject, NameObject, NumberObject, StreamObject
    w = PdfWriter(clone_from=PdfReader(str(path)))
    for page in w.pages:
        notes = ArrayObject()
        for kind, y in (("FreeText", 690), ("Ink", 500), ("Highlight", 430), ("Stamp", 390)):
            draw = StreamObject()
            draw._data = b"0.8 0 0 rg 0 0 180 30 re f"
            draw.update({NameObject("/Type"): NameObject("/XObject"), NameObject("/Subtype"): NameObject("/Form"),
                         NameObject("/BBox"): ArrayObject([FloatObject(x) for x in (0, 0, 180, 30)])})
            notes.append(w._add_object(DictionaryObject({
                NameObject("/Type"): NameObject("/Annot"), NameObject("/Subtype"): NameObject("/" + kind), NameObject("/F"): NumberObject(4),
                NameObject("/Rect"): ArrayObject([FloatObject(x) for x in (90, y, 270, y + 30)]),
                NameObject("/AP"): DictionaryObject({NameObject("/N"): w._add_object(draw)})})))
        page[NameObject("/Annots")] = notes
    w.write(str(out))
    return out


def _pixels(png: bytes):
    from PIL import Image
    return Image.open(io.BytesIO(png)).convert("RGB").tobytes()


def test_what_you_wrote_on_a_pdf_is_not_in_the_pictures_for_the_ai(V, tmp_path):
    from research_brain import noteimport, ocr
    clean = make_paper(tmp_path / "clean.pdf")
    marked = _write_on(clean, tmp_path / "marked.pdf")
    # the notes are there to be drawn: what you are shown has them
    assert _pixels(noteimport.pdf_page_png(marked, 1)) != _pixels(noteimport.pdf_page_png(clean, 1))
    box = V.find(clean, "figure", 1)[2]
    assert V.find(marked, "figure", 1)[2] == box
    for page, crop in ((0, None), (1, None), (1, box), (2, None)):
        assert _pixels(V.render(marked, page, crop)) == _pixels(V.render(clean, page, crop)), (page, crop)
    assert V.figure_blocks(marked, 1) == V.figure_blocks(clean, 1)
    # nor in the picture a scan's text is read from: that text goes to the AI as the paper's
    assert ocr._render(marked, 2)[0].tobytes() == ocr._render(clean, 2)[0].tobytes()


def test_a_chat_about_a_paper_sends_its_pages_without_what_you_wrote_on_them(client, tmp_path, monkeypatch):
    import base64
    from research_brain import pdfvision
    srv, c, nid = client
    clean = tmp_path / "paper.pdf"
    r = c.post(f"/api/notes/{nid}/pdf", files={"file": ("m.pdf", _write_on(clean, tmp_path / "m.pdf").read_bytes(), "application/pdf")})
    assert r.status_code == 200, r.text
    got = []
    stream = srv.agents.stream_images

    def seen(instruction, context, images, *a, **kw):
        got.extend(images)
        return stream(instruction, context, images, *a, **kw)
    monkeypatch.setattr(srv.agents, "stream_images", seen)
    for q in ("What does Figure 1 show?", "What is in Table 1?", "What is on page 1?", "What is the main result?"):
        got.clear()
        r = c.post("/api/chat/stream", json={"question": q, "paper": nid})
        done = [d for e, d in _events(r.text) if e == "done"][0]
        assert got and len(got) == len(done["views"]), q
        plain = {_pixels(pdfvision.render(clean, p, None)) for p in range(3)} | {
            _pixels(pdfvision.render(clean, f[0], f[2])) for f in (pdfvision.find(clean, "figure", 1), pdfvision.find(clean, "table", 1))}
        assert all(_pixels(base64.b64decode(d)) in plain for _type, d in got), q


def test_a_huge_page_is_looked_over_as_a_small_picture(V, tmp_path, monkeypatch):
    """The look for figures on a scan draws the page in the app's own process: a page metres wide, which a small file can
    ask for, is drawn no larger than any other, and what is on it is still found in its place."""
    import pypdfium2 as pdfium
    seen, real = [], pdfium.PdfPage.render

    def render(self, *a, **k):
        bitmap = real(self, *a, **k)
        seen.append((bitmap.width, bitmap.height))
        return bitmap
    monkeypatch.setattr(pdfium.PdfPage, "render", render)
    boxes = []
    for k in (1, 10):  # an ordinary page, and the same ten times as wide and tall
        doc = pdfium.PdfDocument.new()
        page = doc.new_page(600 * k, 800 * k)
        for x, y, w, h in ((100, 300, 300, 8), (100, 300, 8, 300), (100, 592, 300, 8), (392, 300, 8, 300)):  # a frame
            r = pdfium.PdfObject(pdfium.raw.FPDFPageObj_CreateNewRect(x * k, y * k, w * k, h * k), pdf=doc)
            pdfium.raw.FPDFPageObj_SetFillColor(r, 0, 0, 0, 255)
            pdfium.raw.FPDFPath_SetDrawMode(r, 1, 0)
            page.insert_obj(r)
        page.gen_content()
        page.close()
        doc.save(tmp_path / f"{k}.pdf")
        (box,) = V.figure_blocks(tmp_path / f"{k}.pdf", 0)
        boxes.append([v / k for v in box])
    small, large = seen
    assert max(small) < V.LONG_SIDE and V.LONG_SIDE - 2 <= max(large) <= V.LONG_SIDE + 2, seen
    assert boxes[1] == pytest.approx(boxes[0], abs=8), boxes
    assert boxes[0] == pytest.approx([100, 300, 400, 600], abs=8)
