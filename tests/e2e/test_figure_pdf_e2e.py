"""The figure editor's PDF is vector (app/figpdf.py, static/figedit.js exportAs('pdf')), in Chromium and WebKit:

- a chart with maths in its labels (σⱼ, 10⁻¹⁷ cm², μ, E₀), a diagram and Mermaid drawings, in every style (Paper,
  Presentation, Minimal, Expressive): the PDF holds no picture of the figure, its fonts are embedded, its words are
  text (Greek, superscripts and subscripts included), the page is the print size (89 mm = 252.28 pt), and drawn it
  looks like the PNG export of the same figure;
- when the server can't draw it, the PDF is still saved, as a picture at the chosen DPI, and the app says so.

Run:  python -m pytest -q tests/e2e/test_figure_pdf_e2e.py
"""
from __future__ import annotations

import base64
import io
import json

import pytest

pytest.importorskip("playwright.sync_api")
pytest.importorskip("reportlab")
from playwright.sync_api import sync_playwright  # noqa: E402

from rb_testserver import run_server  # noqa: E402

CHART = {"kind": "line", "title": "Cross section vs energy",
         "data": [{"E": e, "s": round(s * k, 2), "line": g} for g, k in (("Xe 6s[3/2]₁", 1.0), ("Xe 6s'[1/2]₁", 0.7))
                  for e, s in ((10, 1.2), (20, 3.4), (40, 2.6), (70, 1.9))],
         "x": {"field": "E", "title": "Energy E₀ (eV)"}, "y": {"field": "s", "title": "σⱼ (10⁻¹⁷ cm²)"},
         "series": "line"}
DIAGRAM = {"title": "Crossed-beam EELS", "direction": "down", "groups": [{"id": "hw", "label": "Apparatus"}],
           "nodes": [{"id": "g", "label": "Monochromated gun", "sub": "E_0 fixed, ΔE ≈ 50 meV", "group": "hw"},
                     {"id": "a", "label": "Analyser at θ", "sub": "energy-loss spectrum", "group": "hw"},
                     {"id": "d", "label": "Absolute dσ/dΩ", "emphasis": True}],
           "edges": [{"from": "g", "to": "a", "label": "scattered e⁻"}, {"from": "a", "to": "d"}]}
FLOW = "flowchart LR\n  A[Measure μ] --> B[Fit σ]\n  B --> C[Report]"
CLASS = "classDiagram\n  class Thruster {\n    +float thrust\n    +fire()\n  }\n  Thruster <|-- HallThruster"
LOOKS = ["paper", "presentation", "minimal", "expressive"]


@pytest.fixture(scope="module")
def srv(tmp_path_factory):
    vault = tmp_path_factory.mktemp("figpdf") / "vault"
    with run_server(vault, env={"RB_WATCH": "0", "RB_CITES_ON_IMPORT": "0"}) as s:
        yield s


@pytest.fixture(scope="module", params=["chromium", "webkit"])
def page(request, srv):
    with sync_playwright() as pw:
        try:
            b = getattr(pw, request.param).launch()
        except Exception as e:  # noqa: BLE001
            pytest.skip(f"no {request.param} for Playwright: {str(e).splitlines()[0]}")
        ctx = b.new_context(viewport={"width": 1400, "height": 950}, service_workers="block")
        p = ctx.new_page()
        p.errors = []
        p.on("pageerror", lambda e: p.errors.append(str(e)))
        p.goto(srv.base + "/")
        p.wait_for_function("window.RBFigEdit && window.RBBlocks && window.__rb && window.__rb.S && window.RBLooks")
        p.evaluate("""() => { window.__saved = []; window.__toasts = [];
          const t = window.__rb.toast; window.__rb.toast = (m, k) => { window.__toasts.push(m); return t && t(m, k); };
          window.RBBlocks.saveFile = async (name, mime, data) => {
            const buf = typeof data === 'string' ? new TextEncoder().encode(data) : new Uint8Array(await data.arrayBuffer());
            let bin = ''; for (let i = 0; i < buf.length; i += 0x8000) bin += String.fromCharCode.apply(null, buf.subarray(i, i + 0x8000));
            window.__saved.push({ name, b64: btoa(bin) }); return true; }; }""")
        p.ctx = ctx
        yield p
        assert not p.errors, p.errors
        b.close()


def _export(p, lang, src, kind, look, dpi=150):
    """Opens the editor on the block (in a look, at one Nature column) and exports it: (name, bytes)."""
    if lang in ("chart", "diagram"):
        spec = json.loads(src)
        spec["rbStyle"] = {"look": look}
        src = json.dumps(spec, ensure_ascii=False)
    else:
        src = src + "\n%% rbStyle " + json.dumps({"look": look})
    p.evaluate("""async ([lang, src, kind, dpi]) => { window.__saved = [];
      const fe = await window.RBFigEdit.open(lang, src, { title: 't', onSave: () => {} });
      fe.set({ size: { preset: 'nat1', w: 89, unit: 'mm' }, dpi });
      await fe.wait();
      await fe.exportAs(kind);
      fe.close(true); }""", [lang, src, kind, dpi])
    (s,) = p.evaluate("window.__saved")
    return s["name"], base64.b64decode(s["b64"])


def _grey(img):
    from PIL import Image
    im = img.convert("RGBA")
    bg = Image.new("RGBA", im.size, (255, 255, 255, 255))
    bg.alpha_composite(im)
    return bg.convert("L")


def _pdf_image(pdf: bytes, width_px: int):
    import pypdfium2 as pdfium
    doc = pdfium.PdfDocument(pdf)
    pg = doc[0]
    img = pg.render(scale=width_px / pg.get_width()).to_pil()
    doc.close()
    return _grey(img)


def _diff(a, b, w=240):
    import numpy as np
    h = max(8, round(w * a.height / a.width))
    return float(np.abs(np.asarray(a.resize((w, h)), dtype=np.int16) - np.asarray(b.resize((w, h)), dtype=np.int16)).mean())


@pytest.mark.parametrize("look", LOOKS)
def test_the_pdf_is_vector_with_real_text_and_looks_like_the_png(page, look):
    from PIL import Image
    from pypdf import PdfReader
    far = {}
    for lang, src, words in (("chart", json.dumps(CHART, ensure_ascii=False), ["Energy E₀ (eV)", "σⱼ (10⁻¹⁷ cm²)", "₁"]),
                             ("diagram", json.dumps(DIAGRAM, ensure_ascii=False), ["Monochromated gun", "θ", "e⁻"]),
                             ("mermaid", FLOW, ["Measure μ", "Fit σ"]), ("mermaid", CLASS, ["Thruster", "thrust"])):
        name, pdf = _export(page, lang, src, "pdf", look)
        assert name.endswith(".pdf") and pdf.startswith(b"%PDF")
        pg = PdfReader(io.BytesIO(pdf)).pages[0]
        assert abs(float(pg.mediabox.width) - 89 / 25.4 * 72) < 0.05, (lang, float(pg.mediabox.width))
        res = pg["/Resources"]
        assert not [x for x in (res.get("/XObject") or {}).values() if x.get_object().get("/Subtype") == "/Image"], lang
        fonts = [f.get_object() for f in res["/Font"].values()]
        assert fonts and all("/FontFile2" in f["/FontDescriptor"].get_object() for f in fonts), lang
        text = pg.extract_text()
        for w in words:
            assert w in text, (lang, w, text)
        _, png = _export(page, lang, src, "png", look)
        shot = _grey(Image.open(io.BytesIO(png)))
        d = _diff(shot, _pdf_image(pdf, shot.width))
        if d > 8:
            far[f"{lang}:{words[0]}"] = round(d, 1)
    assert not far, far


def test_when_the_server_cant_draw_it_the_pdf_is_a_picture_and_it_says_so(page):
    from pypdf import PdfReader
    page.ctx.route("**/api/figures/pdf", lambda r: r.fulfill(status=422, json={"detail": "not drawable"}))
    try:
        page.evaluate("window.__toasts = []")
        _, pdf = _export(page, "chart", json.dumps(CHART, ensure_ascii=False), "pdf", "paper")
    finally:
        page.ctx.unroute("**/api/figures/pdf")
    res = PdfReader(io.BytesIO(pdf)).pages[0]["/Resources"]
    assert [x for x in res["/XObject"].values() if x.get_object().get("/Subtype") == "/Image"]
    toasts = page.evaluate("window.__toasts")
    assert any("as a picture" in t and "not drawable" in t for t in toasts), toasts
