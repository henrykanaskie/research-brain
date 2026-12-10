"""Figures as vector PDF (app/figpdf.py, POST /api/figures/pdf): the figure editor's PDF export.

A paper wants the figure's lines as lines and its words as words: no picture of the figure in the file, the text real
(selectable, searchable) in embedded fonts (journal checkers reject a PDF naming a font it doesn't embed), Greek,
superscripts and subscripts kept, the page exactly the print size, and the drawing where the SVG puts it (text
anchored, markers on the path, clip paths, arcs, gradients).

Run:  python -m pytest -q tests/test_figpdf.py
"""
from __future__ import annotations

import io
import time

import pytest

pytest.importorskip("reportlab")
from pypdf import PdfReader  # noqa: E402

from research_brain import figpdf  # noqa: E402

SVG = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 400 300" width="89mm" height="66.75mm">
  <rect x="0" y="0" width="400" height="300" fill="#ffffff"/>
  <g transform="translate(40,20)">
    <path d="M0,0 L0,240 L320,240" fill="none" stroke="#222" stroke-width="1"/>
    <path d="M10,230 C80,40 160,200 300,20" fill="none" stroke="#0072B2" stroke-width="2" stroke-dasharray="6 3"/>
    <text x="160" y="270" text-anchor="middle" font-family="'Helvetica Neue', Helvetica, Arial, sans-serif"
          font-size="12px">Cross section σ<tspan baseline-shift="sub" font-size="9px">j</tspan> (10⁻¹⁷ cm²)</text>
    <text transform="translate(-28,120) rotate(-90)" text-anchor="middle" font-family="Times, serif" font-size="12"
          font-style="italic">Energy E₀ (eV), μ ≈ 3·10³</text>
  </g>
</svg>"""


def _page(pdf: bytes):
    return PdfReader(io.BytesIO(pdf)).pages[0]


def _ink(pdf: bytes, scale: float = 2.0):
    """The rendered page in grey (PDFium), as a numpy array."""
    import numpy as np
    import pypdfium2 as pdfium
    doc = pdfium.PdfDocument(pdf)
    img = doc[0].render(scale=scale).to_pil().convert("L")
    doc.close()
    return np.asarray(img)


def test_a_figure_becomes_a_vector_pdf_with_its_words_as_text_in_embedded_fonts():
    pdf = figpdf.to_pdf(SVG, title="Cross sections")
    page = _page(pdf)
    # the print size: 89 mm wide is 252.28 pt
    assert abs(float(page.mediabox.width) - 89 / 25.4 * 72) < 0.05
    assert abs(float(page.mediabox.height) - 66.75 / 25.4 * 72) < 0.05
    res = page["/Resources"]
    # vectors: no picture of the figure
    assert not [x for x in (res.get("/XObject") or {}).values() if x.get_object().get("/Subtype") == "/Image"]
    # every font embedded (no reportlab default Helvetica left in the resources)
    fonts = [f.get_object() for f in res["/Font"].values()]
    assert fonts and all("/FontFile2" in f["/FontDescriptor"].get_object() for f in fonts)
    # the words, Greek, superscripts and subscripts are text
    text = page.extract_text()
    for w in ("Cross section σ", "j", "(10⁻¹⁷ cm²)", "E₀", "μ ≈ 3·10³"):
        assert w in text, (w, text)
    assert PdfReader(io.BytesIO(pdf)).metadata.title == "Cross sections"


def test_text_is_anchored_like_the_browser_and_markers_sit_on_the_path():
    svg = """<svg xmlns="http://www.w3.org/2000/svg" width="400" height="100" viewBox="0 0 400 100">
      <defs><marker id="arrow" viewBox="0 0 10 10" refX="10" refY="5" markerWidth="6" markerHeight="6" orient="auto">
        <path d="M0,0 L10,5 L0,10 z" fill="#000"/></marker></defs>
      <text x="200" y="30" text-anchor="end" font-size="20" font-family="Arial">Right edge</text>
      <path d="M20,80 L300,80" stroke="#000" stroke-width="2" marker-end="url(#arrow)"/>
    </svg>"""
    a = _ink(figpdf.to_pdf(svg), scale=2.0)  # 400 px -> 300 pt -> 600 px: 1.5 px per SVG unit
    k = 1.5
    import numpy as np
    ys, xs = np.where(a[: int(40 * k)] < 128)
    assert abs(xs.max() - 200 * k) < 3 * k, xs.max()  # text-anchor end: the words end at x = 200
    # the arrowhead: ink at the end of the line, wider than the 2-unit stroke
    col = a[:, int(291 * k)]  # 9 units back from the tip (the head is 12 long: 6 x the stroke width)
    dark = np.where(col < 128)[0]
    assert dark.size and (dark.max() - dark.min()) > 4 * k


def test_baselines_clip_paths_arcs_and_gradients():
    svg = """<svg xmlns="http://www.w3.org/2000/svg" width="200" height="200" viewBox="0 0 200 200">
      <defs>
        <clipPath id="half"><rect x="0" y="0" width="100" height="200"/></clipPath>
        <linearGradient id="g"><stop offset="0" stop-color="#ff0000"/><stop offset="1" stop-color="#0000ff"/></linearGradient>
      </defs>
      <g clip-path="url(#half)"><rect x="0" y="0" width="200" height="40" fill="#000"/></g>
      <path d="M100,100 m-40,0 a40,40 0 1,0 80,0 a40,40 0 1,0 -80,0" fill="none" stroke="#000" stroke-width="2"/>
      <rect x="0" y="160" width="200" height="40" fill="url(#g)"/>
    </svg>"""
    import numpy as np
    pdf = figpdf.to_pdf(svg)
    a = _ink(pdf, scale=2 / 0.75)  # 2 px per SVG unit
    assert a[40, 100] < 60 and a[40, 300] > 200  # clipped at x = 100 (2 px per unit)
    assert a[200, 118:124].min() < 160 and a[200, 200] > 200  # the circle's left edge (x 60), empty middle
    import pypdfium2 as pdfium
    doc = pdfium.PdfDocument(pdf)
    rgb = np.asarray(doc[0].render(scale=2 / 0.75).to_pil().convert("RGB")).astype(int)
    doc.close()
    left, right = rgb[360, 10], rgb[360, 390]
    assert left[0] > left[2] + 100 and right[2] > right[0] + 100  # red to blue


def test_central_baseline_puts_the_words_in_the_middle_of_their_box():
    svg = """<svg xmlns="http://www.w3.org/2000/svg" width="200" height="100" viewBox="0 0 200 100">
      <text x="100" y="50" text-anchor="middle" dominant-baseline="central" font-size="30" font-family="Arial">Hxg</text>
    </svg>"""
    import numpy as np
    a = _ink(figpdf.to_pdf(svg), scale=2 / 0.75)
    ys, _ = np.where(a < 128)
    mid = (ys.min() + ys.max()) / 2 / 2
    assert abs(mid - 50) < 4, mid


def test_drawings_it_cannot_read_are_refused_and_a_large_one_is_quick():
    for bad in ("", "<svg", "<html></html>", '<!DOCTYPE x [<!ENTITY a "aaaa"><!ENTITY b "&a;&a;&a;">]><svg>&b;</svg>'):
        with pytest.raises(ValueError):
            figpdf.to_pdf(bad)
    rows = "".join(f'<rect x="{i % 50 * 8}" y="{i // 50 * 8}" width="6" height="6" fill="#336699"/>'
                   f'<text x="{i % 50 * 8}" y="{i // 50 * 8 + 6}" font-size="5">{i}</text>' for i in range(2500))
    t = time.monotonic()
    pdf = figpdf.to_pdf(f'<svg xmlns="http://www.w3.org/2000/svg" width="400" height="400">{rows}</svg>')
    assert time.monotonic() - t < 8 and pdf.startswith(b"%PDF")


def test_the_endpoint_returns_a_pdf_and_refuses_what_it_cannot_draw():
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    app = FastAPI()
    figpdf.install(app)
    c = TestClient(app)
    r = c.post("/api/figures/pdf", json={"svg": SVG, "width_pt": 300, "height_pt": 225, "title": "x"})
    assert r.status_code == 200 and r.headers["content-type"] == "application/pdf"
    assert abs(float(_page(r.content).mediabox.width) - 300) < 0.01
    assert c.post("/api/figures/pdf", json={"svg": "<p>not a drawing</p>"}).status_code == 422
