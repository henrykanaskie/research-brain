"""A deck as PDF and its handouts (app/slides_pdf.py, POST /api/slides/pdf): one page per slide (backup slides
after the closing slide), the page in the slide's own shape, text as text in the bundled fonts (embedded), an
equation set as vectors and a figure drawn as vectors; handouts with 1, 2, 3, 4 or 6 slides a page, the speaker
notes when asked, A4 or Letter, a header and page numbers.

Run:  python -m pytest -q tests/test_slides_pdf.py
"""
from __future__ import annotations

import base64
import datetime
import io
import math
import re
import sys
from pathlib import Path

import pytest

pytest.importorskip("pptx")
pytest.importorskip("reportlab")
pypdf = pytest.importorskip("pypdf")

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_agents import data_dir  # noqa: E402,F401  (fixture)

from research_brain import slides as S  # noqa: E402
from research_brain import slides_design as D  # noqa: E402
from research_brain import slides_fonts as Fo  # noqa: E402
from research_brain import slides_pdf as P  # noqa: E402

FIG = ('<svg xmlns="http://www.w3.org/2000/svg" width="600" height="400" viewBox="0 0 600 400">'
       '<rect x="60" y="20" width="520" height="330" fill="none" stroke="#5B6777"/>'
       '<polyline points="60,60 160,120 260,190 360,250 460,280 580,290" fill="none" stroke="#1F5FAD" stroke-width="3"/>'
       '<text x="320" y="390" text-anchor="middle" font-family="Helvetica" font-size="18" fill="#18212B">Pressure (Pa)</text></svg>')
DECK = {"title": "Sheath flows in magnetised plasmas", "skeleton": "conference-12", "slides": [
    {"layout": "title", "title": "Sheath flows in magnetised plasmas", "subtitle": "A. Researcher, Plasma Lab",
     "notes": "Welcome everyone. Thank the organisers."},
    {"layout": "bullets", "title": "Ions reach the sound speed at the sheath edge", "beat": "question",
     "bullets": ["The Bohm criterion sets $v_i \\geq c_s$ at the edge", "Collisions lower the flux by about 20 %",
                 "A magnetic field tilts the flow: α = 30°"],
     "notes": "Explain the Bohm criterion slowly.\nThen say why the edge matters for erosion."},
    {"layout": "bullets", "title": "The flux follows from the Bohm speed", "beat": "method",
     "bullets": ["$$\\Gamma_i = n_s c_s = n_0 \\exp\\left(-\\frac{1}{2}\\right) \\sqrt{\\frac{k T_e}{m_i}}$$",
                 "The sum $\\sum_{k=1}^{N} x_k^2$ stays finite"], "notes": "Derive the flux in two steps."},
    {"layout": "figure", "title": "The flux falls with pressure", "figure": 1, "caption": "Measured flux against pressure",
     "bullets": ["Linear below 2 Pa", "Saturates above"], "beat": "result", "notes": "Point at the knee near 2 Pa."},
    {"layout": "table", "title": "Three probes agree within 5 %", "columns": ["Probe", "Flux", "Error"],
     "rows": [["Langmuir", "1.20", "0.05"], ["Mach", "1.18", "0.06"], ["RFA", "1.22", "0.04"]]},
    {"layout": "stat", "title": "Collisions matter", "stat": "20 %", "label": "lower ion flux at 5 Pa", "beat": "meaning"},
    {"layout": "timeline", "title": "The project runs for three years", "events": [
        {"date": "2025-01", "title": "Probe built"}, {"date": "2025-09", "title": "First data"},
        {"date": "2026-06", "title": "Model"}, {"date": "2027-03", "title": "Paper"}]},
    {"layout": "bullets", "title": "Limits of this study", "beat": "limits", "bullets": ["One gas", "One field strength"]},
    {"layout": "quote", "title": "", "quote": "The sheath is where the plasma meets the world.", "by": "I. Langmuir"},
    {"layout": "closing", "title": "Ions enter the sheath at the sound speed, tilted by the field", "beat": "takeaway",
     "bullets": ["Questions welcome"]},
    {"layout": "bullets", "title": "Extra: calibration of the probe", "bullets": ["Done weekly", "Drift under 1 %"],
     "backup": True, "notes": "Only if asked."},
]}
FIGS = {"1": {"svg": FIG, "bg": "#fff"}}


def _view(theme="@lab", deck=None):
    outline, _w = S.normalize(deck or DECK)
    return outline, S.preview(outline, theme, 1, [1.5])


def _reader(raw: bytes):
    assert raw[:5] == b"%PDF-"
    return pypdf.PdfReader(io.BytesIO(raw))


def _fonts(reader) -> dict:
    """{font name without its subset prefix: whether its file is in the PDF} over every page (and form)."""
    out = {}

    def walk(res):
        res = res.get_object() if res is not None else None
        if not res:
            return
        for f in (res.get("/Font") or {}).values():
            f = f.get_object()
            name = str(f.get("/BaseFont", "")).lstrip("/")
            desc = f.get("/FontDescriptor")
            if desc is None and f.get("/DescendantFonts"):
                desc = f["/DescendantFonts"][0].get_object().get("/FontDescriptor")
            desc = desc.get_object() if desc is not None else {}
            out[re.sub(r"^[A-Z]{6}\+", "", name)] = any(k in desc for k in ("/FontFile", "/FontFile2", "/FontFile3"))
        for x in (res.get("/XObject") or {}).values():
            x = x.get_object()
            if x.get("/Subtype") == "/Form":
                walk(x.get("/Resources"))
    for page in reader.pages:
        walk(page.get("/Resources"))
    return out


def _ops(page) -> bytes:
    return page.get_contents().get_data()


def _flat(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def test_one_page_per_slide_with_the_backup_slides_after_the_closing_slide(data_dir):  # noqa: F811
    outline, view = _view()
    raw, notes = P.deck_pdf(view, FIGS, outline["title"])
    r = _reader(raw)
    planned = view["planned"]
    assert len(r.pages) == len(planned) and notes == []
    layouts = [p["layout"] for p in planned]
    close = layouts.index("closing")
    assert layouts[close + 1] == "backup" and planned[close + 2].get("backup")  # the divider, then B1
    assert "Backup" in r.pages[close + 1].extract_text()
    last = _flat(r.pages[close + 2].extract_text())
    assert "Extra: calibration of the probe" in last and last.endswith("B1")  # its own number, marked as backup
    # the bookmarks name each slide by its number as the deck shows it
    titles = [o.title for o in r.outline]
    assert len(titles) == len(planned) and titles[-1].startswith("B1") and titles[1].startswith("2 ")
    assert r.metadata.title == outline["title"]


def test_the_page_has_the_slides_shape(data_dir):  # noqa: F811
    outline, view = _view()
    r = _reader(P.deck_pdf(view, FIGS)[0])
    for page in r.pages:
        w, h = float(page.mediabox.width), float(page.mediabox.height)
        assert (w, h) == (960.0, 540.0) and abs(w / h - 16 / 9) < 1e-6
    # a 4:3 deck (a template's shape) has 4:3 pages
    view43 = {**view, "theme": {**view["theme"], "aspect": 4 / 3}}
    assert P.slide_size(view43) == (960.0, 720.0)
    r = _reader(P.deck_pdf(view43, FIGS)[0])
    assert float(r.pages[0].mediabox.height) == 720.0


@pytest.mark.parametrize("theme", sorted(D.THEMES))
def test_text_is_text_in_the_bundled_fonts_which_are_in_the_file(data_dir, theme):  # noqa: F811
    outline, view = _view("@" + theme)
    raw, _n = P.deck_pdf(view, FIGS)
    r = _reader(raw)
    fonts = _fonts(r)
    assert fonts and all(fonts.values()), f"a font is named but not embedded: {fonts}"
    bundled = {Path(f["file"]).stem for f in Fo.bundled_faces()}
    for name in fonts:  # nothing but the app's own fonts, and figpdf's for a figure's labels
        assert name in bundled or name.startswith(("Liberation", "DejaVu")), name
    assert any(n.startswith(("SourceSans3", "SourceSerif4")) for n in fonts)
    # every slide's own words can be read back from its page
    for i, (s, page) in enumerate(zip(view["planned"], r.pages)):
        text = _flat(page.extract_text())
        for q in [p for prim in view["prims"][i] if prim["type"] == "text" for p in prim["paras"] if not p.get("segs")]:
            want = _flat(q["text"])
            if want and want.isascii():
                assert want in text or want.replace(" ", "") in text.replace(" ", ""), (theme, i, want, text)
    assert "Langmuir" in r.pages[4].extract_text() and "1.18" in r.pages[4].extract_text()  # a table's cells


def test_an_equation_is_set_as_vectors_and_measured(data_dir):  # noqa: F811
    outline, view = _view()
    r = _reader(P.deck_pdf(view, FIGS)[0])
    page = r.pages[2]
    text = page.extract_text()
    assert "exp" in text and "Γ" in text and "$" not in text and "\\frac" not in text  # set, not written out
    fonts = _fonts(_reader(P.deck_pdf({**view, "planned": view["planned"][2:3], "prims": view["prims"][2:3]}, {})[0]))
    assert "LibertinusMath-Regular" in fonts and "SourceSerif4-It" in fonts  # symbols, and italic letters
    ops = _ops(page)
    assert re.search(rb"[\d.]+ [\d.]+ m\b[^S]*? l\b[^S]*?S", ops)  # the fraction's bar and the root's sign are drawn lines
    # the box the equation is set in: a fraction is taller than its line, a root has room over it
    fonts_ = P.Fonts()
    frac = P.math_box("\\frac{k T_e}{m_i}", 28, True, fonts_, (0, 0, 0))
    line = P.math_box("k T_e", 28, True, fonts_, (0, 0, 0))
    root = P.math_box("\\sqrt{x}", 28, False, fonts_, (0, 0, 0))
    x = P.math_box("x", 28, False, fonts_, (0, 0, 0))
    assert frac.a + frac.d > 1.7 * (line.a + line.d) and frac.w < line.w * 1.4
    assert root.a > x.a and root.w > x.w
    big = P.math_box("\\sum_{k=1}^{N} x_k", 28, True, fonts_, (0, 0, 0))
    small = P.math_box("\\sum_{k=1}^{N} x_k", 28, False, fonts_, (0, 0, 0))
    assert big.a + big.d > small.a + small.d  # limits over and under the sum when it stands alone
    assert P.math_box("\\notacommand{x}", 28, False, fonts_, (0, 0, 0)) is None  # the caller writes its characters
    # everything the slides' maths knows how to set is drawn without an error
    for latex in ("\\hat{x} + \\vec{v} + \\bar{y}", "\\begin{pmatrix} a & b \\\\ c & d \\end{pmatrix}", "\\int_0^\\infty e^{-x^2} dx",
                  "\\underbrace{a + b}_{n}", "\\mathbb{R}^n \\ni x", "\\lim_{x \\to 0} \\frac{\\sin x}{x} = 1", "\\sqrt[3]{x}",
                  "\\begin{aligned} a &= b \\\\ c &= d \\end{aligned}", "\\boxed{E = mc^2}", "\\left\\{ x \\mid x > 0 \\right\\}"):
        b = P.math_box(latex, 24, True, fonts_, (0, 0, 0))
        assert b is not None and b.w > 0 and b.a > 0, latex
        from reportlab.pdfgen import canvas
        c = canvas.Canvas(io.BytesIO(), pagesize=(400, 200))
        b.draw(c, 20, 100)


def test_a_figure_is_drawn_as_vectors_or_as_its_picture(data_dir):  # noqa: F811
    outline, view = _view()
    r = _reader(P.deck_pdf(view, FIGS)[0])
    page = r.pages[3]
    assert "Pressure (Pa)" in page.extract_text()  # the figure's own label: words, not pixels
    assert not (page["/Resources"].get("/XObject") or {})  # no picture on the page
    assert len(_ops(page)) > len(_ops(_reader(P.deck_pdf(view, {})[0]).pages[3])) + 200
    # without the figure the PDF says which one is missing
    _raw, notes = P.deck_pdf(view, {})
    assert notes and "Figure 1" in notes[0]
    # a picture (PNG) when that is what the page has: on the slide as an image
    from PIL import Image
    buf = io.BytesIO()
    Image.new("RGB", (300, 200), "#3366aa").save(buf, "PNG")
    png = "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()
    raw, notes = P.deck_pdf(view, {"1": {"png": png}})
    xo = _reader(raw).pages[3]["/Resources"]["/XObject"]
    assert notes == [] and any(x.get_object().get("/Subtype") == "/Image" for x in xo.values())
    # an SVG the drawer refuses falls back to the picture sent with it
    raw, notes = P.deck_pdf(view, {"1": {"svg": "<svg xmlns='http://www.w3.org/2000/svg'><rect/></svg>", "png": png}})
    assert notes == [] and "/XObject" in _reader(raw).pages[3]["/Resources"]


@pytest.mark.parametrize("per", [1, 2, 3, 4, 6])
def test_handout_pages_numbers_header_and_notes(data_dir, per):  # noqa: F811
    outline, view = _view()
    n = len(view["planned"])
    day = datetime.date(2026, 3, 9)
    raw, notes = P.handout_pdf(view, FIGS, per, True, "a4", outline["title"], day)
    r = _reader(raw)
    assert len(r.pages) == math.ceil(n / per) and notes == []
    for i, page in enumerate(r.pages):
        assert (round(float(page.mediabox.width)), round(float(page.mediabox.height))) == (595, 842)
        text = _flat(page.extract_text())
        assert outline["title"] in text and "9 March 2026" in text  # the header on every page
        assert f"Page {i + 1} of {len(r.pages)}" in text
    whole = _flat(" ".join(p.extract_text() for p in r.pages))
    assert "Explain the Bohm criterion slowly." in whole and "Only if asked." in whole  # the speaker notes
    assert "Ions reach the sound speed" in whole  # and the slides themselves, as text
    assert all(v for v in _fonts(r).values())
    # without notes: none of them
    plain = _flat(" ".join(p.extract_text() for p in _reader(P.handout_pdf(view, FIGS, per, False, "a4", outline["title"], day)[0]).pages))
    assert "Explain the Bohm criterion" not in plain and "Ions reach the sound speed" in plain


def test_handout_three_per_page_has_lines_for_notes_and_the_backup_slides_are_marked(data_dir):  # noqa: F811
    outline, view = _view()
    r = _reader(P.handout_pdf(view, FIGS, 3, False, "letter", outline["title"])[0])
    assert (round(float(r.pages[0].mediabox.width)), round(float(r.pages[0].mediabox.height))) == (612, 792)
    ops = _ops(r.pages[0]).decode("latin-1")
    # ruled lines beside each slide: many horizontal strokes of the same length
    lines = re.findall(r"n ([\d.]+) ([\d.]+) m ([\d.]+) ([\d.]+) l S", ops)
    ruled = [l for l in lines if l[1] == l[3] and float(l[2]) - float(l[0]) > 150]
    assert len(ruled) >= 15, len(ruled)
    last = _flat(r.pages[-1].extract_text())
    assert "B1 backup" in last


def test_paper_follows_the_choice_then_the_locale():
    assert P.paper_for("letter", "de-DE") == "letter" and P.paper_for("a4", "en-US") == "a4"
    assert P.paper_for("", "en-US") == "letter" and P.paper_for("", "fr-CA") == "letter" and P.paper_for("", "es_MX") == "letter"
    assert P.paper_for("", "en-GB") == "a4" and P.paper_for("", "de-DE") == "a4" and P.paper_for("", "ja") == "a4"
    assert P.paper_for("tabloid", "en-GB") == "a4"


def test_the_endpoint_saves_a_pdf_and_asks_for_a_picture_when_a_drawing_cannot_be_vectors(data_dir):  # noqa: F811
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from research_brain import savefile_api
    app = FastAPI()
    S.install(app)
    savefile_api.install(app)
    c = TestClient(app)
    body = {"outline": DECK, "template": "@lab", "count": 1, "aspects": [1.5], "figures": FIGS}
    d = c.post("/api/slides/pdf", json=body).json()
    assert d["name"] == "Sheath flows in magnetised plasmas.pdf" and d["slides"] == 12 and d["note"] == ""
    got = c.get(d["url"])
    assert got.headers["content-type"] == "application/pdf" and "attachment" in got.headers["content-disposition"]
    assert len(_reader(got.content).pages) == 12
    # a handout: its paper from the page's language when none is chosen
    d = c.post("/api/slides/pdf", json={**body, "handout": {"per": 6, "notes": True}, "locale": "en-US"}).json()
    assert d["name"].endswith(" handout.pdf") and d["paper"] == "letter"
    r = _reader(c.get(d["url"]).content)
    assert len(r.pages) == 2 and round(float(r.pages[0].mediabox.width)) == 612
    assert c.post("/api/slides/pdf", json={**body, "handout": {"per": 3, "paper": "a4"}, "locale": "en-US"}).json()["paper"] == "a4"
    # a drawing the PDF can't hold as vectors: the page is asked for its picture, and without one the PDF says so
    bad = {"1": {"svg": "<svg xmlns='http://www.w3.org/2000/svg'><rect/></svg>"}}
    assert c.post("/api/slides/pdf", json={**body, "figures": bad}).json() == {"need": ["1"]}
    d = c.post("/api/slides/pdf", json={**body, "figures": bad, "anyway": True}).json()
    assert "Figure 1" in d["note"] and d["url"]
    assert c.post("/api/slides/pdf", json={"src": "not slides"}).status_code == 400


def test_a_deck_on_an_uploaded_template_is_drawn_from_its_file(data_dir):  # noqa: F811
    from test_slides import _template
    t = S.add_template("mine.pptx", _template())
    outline, _w = S.normalize(DECK)
    view = S.preview(outline, t["id"], 1, [1.5])
    assert view["theme"]["mode"] == "template" and view["theme"].get("rendered")
    raw, notes = P.deck_pdf(view, FIGS, outline["title"])
    r = _reader(raw)
    assert len(r.pages) == len(view["planned"])
    w, h = float(r.pages[0].mediabox.width), float(r.pages[0].mediabox.height)
    assert w == 960.0 and abs(w / h - view["theme"]["aspect"]) < 0.01
    assert "Ions reach the sound speed at the sheath" in _flat(r.pages[1].extract_text())
    assert "Pressure (Pa)" in r.pages[3].extract_text()  # the figure, in the template's picture place
    assert any(x.get_object().get("/Subtype") == "/Image" for x in r.pages[1]["/Resources"]["/XObject"].values())  # the master's logo
    fonts = _fonts(r)
    assert fonts and all(fonts.values()), fonts  # the template's font when this computer has it as TrueType, else a bundled one
    for n in notes:  # and then the PDF says which font stands in
        assert n.startswith("Set in a bundled font") and "Source" in n, n
    assert len(_reader(P.handout_pdf(view, FIGS, 4, True, "a4", outline["title"])[0]).pages) == 3
