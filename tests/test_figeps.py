"""Figures as EPS (app/figpdf.py to_eps, POST /api/figures/eps): the format some journals still ask for.

An EPS a journal accepts is a real vector file of the print size: a correct header and BoundingBox, the lines and
fills as paths (no picture of the figure inside), nothing a PostScript level 2 reader lacks. Its text is drawn as
outlines (the glyphs' curves), and PostScript has no transparency, so see-through paints are made solid: a pale
tint is put beneath the marks it lay over so they still show, and the count is reported. The files are run by a
small PostScript interpreter (tests/ps_mini.py) and compared with the PDF of the same drawing.

Run:  python -m pytest -q tests/test_figeps.py
"""
from __future__ import annotations

import base64
import io
import re

import pytest

pytest.importorskip("reportlab")
np = pytest.importorskip("numpy")

from research_brain import figpdf  # noqa: E402
import ps_mini  # noqa: E402
from test_figpdf import SVG  # noqa: E402  (a line chart: axes, a dashed curve, two labels with Greek and subscripts)


def _rgb(pdf: bytes, scale: float = 2.0):
    import pypdfium2 as pdfium
    doc = pdfium.PdfDocument(pdf)
    img = doc[0].render(scale=scale).to_pil().convert("RGB")
    doc.close()
    return np.asarray(img).astype(int)


def test_a_line_chart_becomes_a_vector_eps_of_the_print_size():
    eps, flat = figpdf.to_eps(SVG, title="Cross sections (σ)")
    text, bb, hi = ps_mini.header(eps)
    # the header an EPS reader looks for, and the box: 89 mm x 66.75 mm in points, from the origin
    assert text.splitlines()[0] == "%!PS-Adobe-3.0 EPSF-3.0"
    assert bb[:2] == [0, 0] and hi[:2] == [0.0, 0.0]
    assert abs(hi[2] - 89 / 25.4 * 72) < 0.01 and abs(hi[3] - 66.75 / 25.4 * 72) < 0.01
    assert bb[2] == 253 and bb[3] == 190  # whole points that hold it (252.28 x 189.21)
    assert "%%LanguageLevel: 2" in text and text.rstrip().endswith("%%EOF") and "%%Title: Cross sections ?" in text
    assert flat == 0
    # plain ASCII, no line over 255 characters
    assert max(len(ln) for ln in text.split("\n")) <= 255
    # vectors, not a picture of the figure: no image operator, and the drawing is paths
    assert not re.search(r"\b(image|colorimage|imagemask)\b", text)
    _, ps = ps_mini.render(eps)
    assert ps.counts["stroke"] == 2 and ps.counts["fill"] >= 3, ps.counts  # the axes and the curve; the page and the words
    assert ps.counts["curveto"] > 100 and ps.counts["lineto"] > 50, ps.counts  # the curve, and the glyphs' outlines
    assert ps.counts["setdash"] == 2  # the dashed curve keeps its dashes
    # the words are outlines: one procedure for each different glyph, used wherever it stands, and no font
    assert len(re.findall(r"^/g\d+\{", text, re.M)) >= 25 and "findfont" not in text and "show" not in text.replace("showpage", "")


def test_the_eps_draws_what_the_pdf_draws():
    """The same drawing through both writers: the pictures agree (lines, dashes, every glyph in its place)."""
    eps, _ = figpdf.to_eps(SVG)
    a, b = _rgb(figpdf.to_pdf(SVG)), _rgb(ps_mini.render(eps)[0])
    assert a.shape == b.shape
    ink_a, ink_b = (a.min(axis=2) < 128), (b.min(axis=2) < 128)
    assert ink_a.sum() > 2000 and abs(int(ink_a.sum()) - int(ink_b.sum())) < 0.03 * ink_a.sum()
    assert (ink_a ^ ink_b).sum() < 0.2 * ink_a.sum()  # the same pixels, but for the edges (PDFium hints text, not outlines)
    assert np.abs(a - b).mean() < 1.0


def test_shapes_clips_gradients_markers_and_stroked_text_are_drawn():
    svg = """<svg xmlns="http://www.w3.org/2000/svg" width="200" height="200" viewBox="0 0 200 200">
      <defs>
        <clipPath id="half"><rect x="0" y="0" width="100" height="200"/></clipPath>
        <linearGradient id="g"><stop offset="0" stop-color="#ff0000"/><stop offset="1" stop-color="#0000ff"/></linearGradient>
        <linearGradient id="up" x1="0" y1="1" x2="0" y2="0"><stop offset="0" stop-color="#C8D8EA"/><stop offset="1" stop-color="#122E50"/></linearGradient>
        <marker id="arrow" viewBox="0 0 10 10" refX="10" refY="5" markerWidth="6" markerHeight="6" orient="auto"><path d="M0,0 L10,5 L0,10 z" fill="#000"/></marker>
      </defs>
      <g clip-path="url(#half)"><rect x="0" y="0" width="200" height="40" fill="#000"/></g>
      <path d="M100,100 m-40,0 a40,40 0 1,0 80,0 a40,40 0 1,0 -80,0" fill="none" stroke="#000" stroke-width="2"/>
      <rect x="0" y="160" width="200" height="40" fill="url(#g)"/>
      <rect x="180" y="50" width="12" height="100" fill="url(#up)"/>
      <path d="M10,60 L50,60" stroke="#000" stroke-width="2" marker-end="url(#arrow)"/>
      <text x="100" y="105" text-anchor="middle" font-size="16" font-family="Arial" fill="#000" stroke="#fff" stroke-width="3" paint-order="stroke">Halo</text>
    </svg>"""
    eps, flat = figpdf.to_eps(svg)
    assert flat == 0 and b"image" not in eps and b"shfill" not in eps
    pdf, ps = ps_mini.render(eps)
    a, b = _rgb(figpdf.to_pdf(svg), 2 / 0.75), _rgb(pdf, 2 / 0.75)  # 2 px per SVG unit
    assert a.shape == b.shape and np.abs(a - b).mean() < 1.5
    assert b[40, 100].max() < 60 and b[40, 300].min() > 200          # the clip path cuts the bar at x = 100
    assert ps.counts["clip"] >= 3                                    # that one, and one for each gradient's shape
    left, right = b[360, 10], b[360, 390]
    assert left[0] > left[2] + 150 and right[2] > right[0] + 150     # red to blue, in bands no eye sees
    row = b[360, 4:396]
    assert np.abs(np.diff(row[:, 0])).max() <= 4 and np.abs(np.diff(row[:, 2])).max() <= 4
    top, bottom = b[104, 372], b[296, 372]                           # the colour bar: dark at the top, light below
    assert top.sum() < 200 and bottom.sum() > 600
    col = b[:, 91]                                                   # the arrowhead, wider than its 2-unit line
    dark = np.where(col[100:140].max(axis=1) < 128)[0]
    assert dark.size and dark.max() - dark.min() > 6


def test_see_through_paints_are_made_solid_and_a_pale_tint_goes_beneath_the_marks():
    """A shaded span drawn over a line (as the charts draw an annotated range): in the EPS the span is its colour on
    the page and the line still crosses it. A fill more than half opaque is drawn solid where it stands."""
    svg = """<svg xmlns="http://www.w3.org/2000/svg" width="200" height="100" viewBox="0 0 200 100">
      <rect x="0" y="0" width="200" height="100" fill="#ffffff"/>
      <path d="M0,50 L200,50" stroke="#000000" stroke-width="4" fill="none"/>
      <rect x="60" y="10" width="80" height="80" fill="#86091A" fill-opacity="0.1"/>
      <circle cx="170" cy="50" r="12" fill="#215CBE" fill-opacity="0.6"/>
    </svg>"""
    eps, flat = figpdf.to_eps(svg)
    assert flat == 2
    b = _rgb(ps_mini.render(eps)[0], 2 / 0.75)
    assert b[100, 200].max() < 40                       # the line, still black inside the span
    tint = b[40, 200]                                   # the span beside the line: 10% of the red on white
    assert abs(tint[0] - 243) <= 3 and abs(tint[1] - 230) <= 3 and abs(tint[2] - 232) <= 3, tint
    dot = b[100, 340]                                   # 60% of the blue on white, over the line
    assert abs(dot[0] - 122) <= 3 and abs(dot[1] - 157) <= 3 and abs(dot[2] - 216) <= 3, dot
    # with nothing see-through, nothing is reported
    assert figpdf.to_eps(svg.replace(' fill-opacity="0.1"', "").replace(' fill-opacity="0.6"', ""))[1] == 0


def test_a_picture_in_the_drawing_stays_a_picture():
    from PIL import Image
    im = Image.new("RGB", (4, 2))
    im.putdata([(255, 0, 0), (0, 255, 0), (0, 0, 255), (255, 255, 0), (0, 0, 0), (255, 255, 255), (10, 20, 30), (200, 100, 50)])
    buf = io.BytesIO()
    im.save(buf, "PNG")
    uri = "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()
    eps, _ = figpdf.to_eps(f'<svg xmlns="http://www.w3.org/2000/svg" width="80" height="40"><image x="0" y="0" width="80" height="40" href="{uri}"/></svg>')
    text = eps.decode("ascii")
    m = re.search(r"/Width 4 /Height 2 /BitsPerComponent 8 .*?/ASCII85Decode filter >> image\n(.*?~>)", text, re.S)
    assert m, text[-600:]
    assert base64.a85decode("<~" + m.group(1), adobe=True) == im.tobytes()


def test_drawings_it_cannot_read_are_refused_and_a_large_one_is_quick():
    import time
    for bad in ("", "<svg", "<html></html>"):
        with pytest.raises(ValueError):
            figpdf.to_eps(bad)
    rows = "".join(f'<rect x="{i % 50 * 8}" y="{i // 50 * 8}" width="6" height="6" fill="#336699"/>'
                   f'<text x="{i % 50 * 8}" y="{i // 50 * 8 + 6}" font-size="5">{i}</text>' for i in range(2500))
    # the work this takes (the process's own time, 0.2 s on a Mac), not the clock on the wall: beside the other
    # test processes of a build it once waited 8.4 s for its turn (the Mac job of the v2.11.21 release run)
    t = time.process_time()
    eps, _ = figpdf.to_eps(f'<svg xmlns="http://www.w3.org/2000/svg" width="400" height="400">{rows}</svg>')
    assert time.process_time() - t < 8 and eps.startswith(b"%!PS-Adobe-3.0 EPSF-3.0")
    assert len(re.findall(rb"^/g\d+\{", eps, re.M)) == 10  # ten digits: ten glyph outlines, however often they are used


def test_the_endpoint_returns_an_eps_and_refuses_what_it_cannot_draw():
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    app = FastAPI()
    figpdf.install(app)
    c = TestClient(app)
    r = c.post("/api/figures/eps", json={"svg": SVG, "width_pt": 300, "height_pt": 225, "title": "x"})
    assert r.status_code == 200 and r.headers["content-type"].startswith("application/postscript") and r.headers["x-rb-flattened"] == "0"
    _, bb, hi = ps_mini.header(r.content)
    assert bb == [0, 0, 300, 225] and hi == [0.0, 0.0, 300.0, 225.0]
    assert c.post("/api/figures/eps", json={"svg": "<p>not a drawing</p>"}).status_code == 422
