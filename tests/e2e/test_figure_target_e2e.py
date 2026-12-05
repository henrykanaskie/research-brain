"""The journal a figure is for (static/figures.js VENUES, static/looks.js, static/figedit.js), in Chromium and WebKit.

A venue (AIAA, AGU, Nature, Science, IEEE, or none) and a column are a setting, kept beside the style. With one set:

- a chart is drawn at the column's true width, and the quick Save PNG is 600 DPI at that width (the pixels are
  mm / 25.4 * 600, the DPI is written into the file), Save SVG says its size in mm, the editor's PDF has it in points;
- no text is under the venue's smallest size at print, and no figure is taller than the venue allows;
- a two-panel figure at the double column is exactly the double column wide;
- a diagram is arranged for the column: the 8-step pipeline with loops back fits Nature's single column and its
  tallest figure, no connector crossing another, no text under the floor;
- the widths Edit figure offers come from the same table, and the venue is picked in Edit figure, in Style under a
  figure and in Settings > Creations.

With no venue everything is saved as before (3x pixels, no DPI in the file, sizes in px).

Run:  python -m pytest -q tests/e2e/test_figure_target_e2e.py
"""
from __future__ import annotations

import base64
import json
import re
import struct
import time

import pytest

pytest.importorskip("playwright.sync_api")
from playwright.sync_api import sync_playwright  # noqa: E402

from rb_testserver import run_server  # noqa: E402

MM = 96 / 25.4
VENUES = {  # what the table must say: column widths in mm, smallest text in pt, tallest figure in mm
    "aiaa": ({"single": 82.55, "double": 177.8}, 8, 228),
    "agu": ({"single": 95, "double": 190}, 8, 230),
    "nature": ({"single": 89, "double": 183}, 5, 170),
    "science": ({"single": 57, "double": 121, "full": 184}, 5, 220),
    "ieee": ({"single": 88.9, "double": 181.864}, 8, 220),
}
TARGETS = [(v, c) for v, (cols, _, _) in VENUES.items() for c in cols]

LINE = {"chart": "line", "title": "Thrust rises with discharge power", "x": "Power (kW)", "y": "Thrust (mN)", "series": "Propellant",
        "data": [{"Power (kW)": p, "Thrust (mN)": round(k * p - p * p), "Propellant": g} for g, k in (("Xenon", 52), ("Krypton", 41)) for p in (1, 2, 3, 4)]}
PANELS = {"title": "Thrust and efficiency against power",
          "data": {"values": [{"p": p, "thrust": t, "eff": e} for p, t, e in ((1, 52, 41), (2, 101, 48), (3, 148, 53), (4, 190, 56), (5, 228, 58))]},
          "hconcat": [
              {"mark": "line", "encoding": {"x": {"field": "p", "type": "quantitative", "title": "Power (kW)"}, "y": {"field": "thrust", "type": "quantitative", "title": "Thrust (mN)"}}},
              {"mark": "line", "encoding": {"x": {"field": "p", "type": "quantitative", "title": "Power (kW)"}, "y": {"field": "eff", "type": "quantitative", "title": "Anode efficiency (%)"}}}]}
TALL = {"title": "Three quantities against power", "data": PANELS["data"],
        "vconcat": [{"height": 320, "mark": "line", "encoding": {"x": {"field": "p", "type": "quantitative", "title": "Power (kW)"},
                                                                  "y": {"field": f, "type": "quantitative", "title": t}}}
                    for f, t in (("thrust", "Thrust (mN)"), ("eff", "Efficiency (%)"), ("thrust", "Thrust again (mN)"))]}
STEPS = ["Raw sensor data", "Calibration", "Noise filtering", "Feature extraction", "Model fitting", "Residual check", "Uncertainty estimate", "Report"]
PIPELINE = {"title": "Analysis pipeline", "direction": "down", "nodes": [{"id": str(i), "label": s} for i, s in enumerate(STEPS)],
            "edges": [{"from": str(i), "to": str(i + 1)} for i in range(7)] + [{"from": "5", "to": "2", "label": "refit"}, {"from": "6", "to": "4", "label": "reweight"}]}

# The quick Save buttons of a figure (static/figures.js), with what they save caught instead of downloaded.
SAVE = r"""async ([kind, src, target]) => {
  const B = window.RBBlocks;
  window.RBLooks.setTarget(target);
  const got = {}, real = B.saveFile;
  B.saveFile = async (name, type, data) => { const blob = data instanceof Blob ? data : new Blob([data], { type }); const a = new Uint8Array(await blob.arrayBuffer());
    let s = ''; for (let i = 0; i < a.length; i += 8192) s += String.fromCharCode.apply(null, a.subarray(i, i + 8192)); got[type] = btoa(s); };
  try {
    for (const s of B.get(kind).save) if (/^Save (SVG|PNG)$/.test(s.label)) await s.run(src, null);
    for (let i = 0; i < 100 && Object.keys(got).length < 2; i++) await new Promise((r) => setTimeout(r, 50));  // (a save is not waited for)
  } finally { B.saveFile = real; }
  return got;
}"""

# How many times a saved diagram's connectors cross each other (each connector carries its points).
CROSSINGS = r"""(svg) => {
  const doc = new DOMParser().parseFromString(svg, 'image/svg+xml'), segs = [];
  [...doc.querySelectorAll('path[data-points]')].forEach((p, i) => { const pts = p.getAttribute('data-points').split(' ').map((q) => q.split(',').map(Number));
    for (let j = 0; j + 1 < pts.length; j++) segs.push([i, pts[j], pts[j + 1]]); });
  const side = (a, b, c) => (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0]);
  let n = 0;
  for (let i = 0; i < segs.length; i++) for (let j = i + 1; j < segs.length; j++) {
    const [ea, a, b] = segs[i], [eb, c, d] = segs[j];
    if (ea === eb) continue;
    const d1 = side(a, b, c), d2 = side(a, b, d), d3 = side(c, d, a), d4 = side(c, d, b);
    if (((d1 > 0.5 && d2 < -0.5) || (d1 < -0.5 && d2 > 0.5)) && ((d3 > 0.5 && d4 < -0.5) || (d3 < -0.5 && d4 > 0.5))) n++;
  }
  return { edges: doc.querySelectorAll('path[data-points]').length, crossings: n };
}"""


@pytest.fixture(scope="module")
def srv(tmp_path_factory):
    vault = tmp_path_factory.mktemp("figtarget") / "vault"
    with run_server(vault, env={"RB_WATCH": "0", "RB_CITES_ON_IMPORT": "0"}) as s:
        yield s


def _wait(page, expr, timeout=30_000):
    end = time.monotonic() + timeout / 1000
    while not page.evaluate(f"() => !!({expr})"):
        if time.monotonic() > end:
            raise AssertionError(f"timed out waiting for: {expr}")
        page.wait_for_timeout(120)


READY = "window.__rb && window.__rb.S && window.RBBlocks && window.RBBlocks.get('chart') && window.RBLooks && window.RBFigEdit && window.RBFigures"


@pytest.fixture(scope="module", params=["chromium", "webkit"])
def page(request, srv):
    with sync_playwright() as pw:
        try:
            b = getattr(pw, request.param).launch()
        except Exception as e:  # noqa: BLE001
            pytest.skip(f"no {request.param} for Playwright: {str(e).splitlines()[0]}")
        ctx = b.new_context(viewport={"width": 1400, "height": 1000}, service_workers="block", bypass_csp=True)
        p = ctx.new_page()
        p.errors = []
        p.on("pageerror", lambda e: p.errors.append(str(e)))
        p.goto(srv.base + "/")
        _wait(p, READY)
        yield p
        _settled(p)
        # (WebKit reports a request that a reload or the closing page cut short as a page error, "... due to access
        # control checks": the settings mirror, static/settings.js, sends the journal to /api/ui-state every 3 s)
        errors = [e for e in p.errors if "access control checks" not in e]
        assert not errors, errors
        b.close()


def _settled(page, timeout=8_000):
    """Waits until the journal in this browser is the one kept in the library (static/settings.js mirrors it to
    /api/ui-state every 3 s): after that no request of the mirror is on its way, so a reload or the closing page
    cuts none short."""
    same = """async () => { const r = await fetch('/api/ui-state'); if (!r.ok) return true; const kept = ((await r.json()).state || {}).figTarget;
      let here = null; try { here = JSON.parse(localStorage.getItem('rb.figTarget') || 'null'); } catch { here = null; }
      return JSON.stringify(kept == null ? null : kept) === JSON.stringify(here); }"""
    end = time.monotonic() + timeout / 1000
    while time.monotonic() < end:
        if page.evaluate(same):
            return True
        page.wait_for_timeout(200)
    return False


def save(page, kind, spec, target):
    got = page.evaluate(SAVE, [kind, json.dumps(spec), {"venue": target[0], "col": target[1]} if target else None])
    return base64.b64decode(got["image/png"]), base64.b64decode(got["image/svg+xml"]).decode("utf-8")


def png_info(b):
    """(width, height, dpi or None) of a PNG, from its header and its pHYs chunk."""
    assert b[:8] == b"\x89PNG\r\n\x1a\n"
    w, h = struct.unpack(">II", b[16:24])
    i = b.find(b"pHYs")
    dpi = None
    if i > 0:
        x, y, unit = struct.unpack(">IIB", b[i + 4:i + 13])
        assert x == y and unit == 1
        dpi = x * 0.0254
    return w, h, dpi


def svg_info(svg):
    """The saved SVG's own size (width and height as written, the viewBox) and its smallest text in px of the drawing."""
    head = re.search(r"<svg\b[^>]*>", svg).group(0)
    w = re.search(r'\swidth="([^"]+)"', head).group(1)
    h = re.search(r'\sheight="([^"]+)"', head).group(1)
    vb = [float(x) for x in re.search(r'viewBox="([^"]+)"', head).group(1).replace(",", " ").split()]
    sizes = [float(x) for x in re.findall(r'font-size(?:="|:\s*)([\d.]+)', svg)]
    return w, h, vb, min(sizes)


def check_file(png, svg, venue, col, kind=""):
    """A figure saved for a venue's column: the PNG's pixels and DPI, the SVG's size in mm, the smallest text and the height."""
    cols, floor, tallest = VENUES[venue]
    mm = cols[col]
    w, h, dpi = png_info(png)
    assert dpi is not None, "no resolution in the PNG"
    if dpi > 599:  # (a window that can't hold 600 DPI of a large figure says what it has: then the width follows that)
        assert abs(dpi - 600) < 0.5, dpi
    assert abs(w - mm / 25.4 * dpi) <= 1, (venue, col, kind, w, mm / 25.4 * dpi)
    sw, sh, vb, small = svg_info(svg)
    assert sw.endswith("mm") and abs(float(sw[:-2]) - mm) < 0.01, (venue, col, kind, sw)
    assert sh.endswith("mm"), sh
    tall = float(sh[:-2])
    assert tall <= tallest + 0.5, (venue, col, kind, tall)
    assert abs(h / dpi * 25.4 - tall) < 0.6, (h, dpi, tall)  # the picture is the same figure
    pt = small * (mm * MM / vb[2]) * 0.75  # its smallest text at print
    assert pt >= floor - 0.06, (venue, col, kind, round(pt, 2), floor)
    return {"mm": mm, "tall": tall, "pt": pt, "dpi": dpi}


# ------------------------------------------------------------------ the table
def test_the_table_has_each_venue_and_edit_figure_uses_it(page):
    got = page.evaluate("""() => { const F = window.RBFigures; return {
      ids: F.VENUE_IDS, venues: Object.fromEntries(F.VENUE_IDS.filter((v) => v !== 'none').map((v) => [v, [F.VENUES[v].cols, F.VENUES[v].minPt, F.VENUES[v].maxH, F.VENUES[v].dpi]])),
      presets: F.venuePresets(), sizes: window.RBFigEdit.SIZES.map((s) => [s.id, s.w, s.unit]) }; }""")
    assert got["ids"] == ["none", "aiaa", "agu", "nature", "science", "ieee"]
    for v, (cols, floor, tallest) in VENUES.items():
        assert got["venues"][v] == [cols, floor, tallest, 600], v
    # Edit figure's journal widths are the table's (and the ids saved in older figures still mean the same)
    sizes = {s[0]: s for s in got["sizes"]}
    for p in got["presets"]:
        assert sizes[p["id"]][1:] == [p["w"], "mm"], p
    assert sizes["nat1"][1] == 89 and sizes["nat2"][1] == 183 and abs(sizes["ieee1"][1] - 88.9) < 1e-9 and abs(sizes["ieee2"][1] - 181.864) < 1e-9
    assert {"auto", "nat15", "aps1", "aps2", "thesis", "slide", "custom"} <= set(sizes)


# ------------------------------------------------------------------ charts
@pytest.mark.parametrize("venue,col", TARGETS)
def test_a_chart_is_saved_at_the_column_width_at_600_dpi(page, venue, col):
    png, svg = save(page, "chart", LINE, (venue, col))
    r = check_file(png, svg, venue, col, "line")
    assert abs(r["dpi"] - 600) < 0.5  # a single chart is never too large for 600 DPI
    # in the Paper style too, whose type is small: raised to the venue's floor
    png, svg = save(page, "chart", {**LINE, "rbStyle": {"look": "paper"}}, (venue, col))
    check_file(png, svg, venue, col, "line, paper")


@pytest.mark.parametrize("venue", list(VENUES))
def test_two_panels_at_the_double_column_are_the_double_column_wide(page, venue):
    png, svg = save(page, "chart", PANELS, (venue, "double"))
    check_file(png, svg, venue, "double", "panels")
    # both panels are in it, side by side
    assert "Thrust (mN)" in svg and "Anode efficiency (%)" in svg
    png, svg = save(page, "chart", PANELS, (venue, "single"))
    check_file(png, svg, venue, "single", "panels stacked")


def test_a_chart_taller_than_the_venue_allows_is_made_shorter(page):
    png, svg = save(page, "chart", TALL, ("nature", "single"))
    r = check_file(png, svg, "nature", "single", "tall")
    assert r["tall"] > 150, r  # it uses the height there is (unshortened it is 300 mm)
    for t in ("Thrust (mN)", "Efficiency (%)", "Thrust again (mN)"):
        assert t in svg
    # and the check says what it did
    rep = page.evaluate("async (s) => { const v = await window.RBFigures.vegaView(JSON.parse(s), window.RBFigures.paper(), 'none', 500, null, { venue: { venue: 'nature', col: 'single' } }); const c = v._rbCheck; v.finalize(); return c; }", json.dumps(TALL))
    assert any("made shorter to fit 170 mm" in f for f in rep["fixed"]), rep


def test_the_chat_draws_a_chart_at_the_column_width(page):
    got = page.evaluate("""async (src) => { const L = window.RBLooks, B = window.RBBlocks; const out = {};
      for (const [k, t] of [['nature', { venue: 'nature', col: 'single' }], ['agu', { venue: 'agu', col: 'double' }]]) {
        L.setTarget(t);
        const box = await B.get('chart').draw(src, { dark: false });
        out[k] = [parseFloat(box.querySelector('svg').getAttribute('width')), box._rbView._rbTarget.name, box._rbView._rbTarget.k]; }
      L.setTarget(null);
      const box = await B.get('chart').draw(src, { dark: false });
      out.none = box._rbView._rbTarget || null;
      return out; }""", json.dumps(LINE))
    assert abs(got["nature"][0] - 89 * MM) <= 1 and got["nature"][1] == "Nature, 1 column" and abs(got["nature"][2] - 1) < 0.01
    assert abs(got["agu"][0] - 190 * MM) <= 1 and got["agu"][1] == "AGU, 2 columns"
    assert got["none"] is None


def test_a_spec_that_asks_for_two_columns_gets_the_venues_double_column(page):
    png, svg = save(page, "chart", {**LINE, "size": "double"}, ("nature", "single"))
    check_file(png, svg, "nature", "double", "size: double")


# ------------------------------------------------------------------ diagrams
@pytest.mark.parametrize("venue,col", [("nature", "single"), ("ieee", "single"), ("ieee", "double"), ("science", "single"), ("agu", "double")])
def test_the_pipeline_fits_the_column_with_no_crossing(page, venue, col):
    for look in ("presentation", "paper"):
        png, svg = save(page, "diagram", {**PIPELINE, "rbStyle": {"look": look}}, (venue, col))
        r = check_file(png, svg, venue, col, f"pipeline, {look}")
        # (the app's own drawing: its connectors carry their points, which a saved file leaves out)
        drawn = page.evaluate("async ([src, t]) => { const r = await window.RBFigures.diagramText(src, window.RBFigures.paper(), 900, { venue: t }); return [r.svg, r.fit]; }",
                              [json.dumps({**PIPELINE, "rbStyle": {"look": look}}), {"venue": venue, "col": col}])
        x = page.evaluate(CROSSINGS, drawn[0])
        assert x["edges"] == len(PIPELINE["edges"]) and x["crossings"] == 0 and drawn[1]["cross"] == 0 and drawn[1]["ok"], (venue, col, look, x, drawn[1])
        for s in STEPS:  # every step is in it, whole
            assert all(w in svg for w in s.split()), s
        if venue == "nature":
            assert r["tall"] <= 170.5


def test_a_narrow_diagram_is_not_blown_up_to_the_column(page):
    small = {"nodes": [{"id": "a", "label": "Sample"}, {"id": "b", "label": "Result"}], "edges": [{"from": "a", "to": "b"}]}
    png, svg = save(page, "diagram", small, ("agu", "double"))
    check_file(png, svg, "agu", "double", "small diagram")
    sw, sh, vb, small_px = svg_info(svg)
    assert abs(vb[2] - 190 * MM) < 1  # the drawing keeps its own size (its type is not enlarged), in the middle of the column
    assert vb[0] < -100


def test_edge_crossings_are_counted(page):
    got = page.evaluate("""() => { const F = window.RBFigures; const P = (x, y) => ({ x, y });
      const e = (...p) => ({ sections: [{ startPoint: p[0], bendPoints: p.slice(1, -1), endPoint: p[p.length - 1] }] });
      return [
        F.edgeCrossings({ edges: [e(P(0, 0), P(100, 0)), e(P(50, -50), P(50, 50))] }),                       // a plain cross
        F.edgeCrossings({ edges: [e(P(0, 0), P(100, 0)), e(P(0, 20), P(100, 20))] }),                        // side by side
        F.edgeCrossings({ edges: [e(P(0, 0), P(50, 0), P(50, 50)), e(P(0, 0), P(50, 0), P(50, -50))] }),     // the same way out of a node, then apart
        F.edgeCrossings({ edges: [e(P(0, 0), P(100, 0)), e(P(100, 0), P(100, 80))] }),                       // meeting at a node
        F.edgeCrossings({ edges: [e(P(0, 0), P(60, 0), P(60, 60), P(0, 60))], children: [{ _g: {}, edges: [e(P(30, -20), P(30, 90))] }] }),  // twice, one edge in a group
      ]; }""")
    assert got == [1, 0, 0, 0, 2], got


# ------------------------------------------------------------------ no venue: as before
def test_with_no_venue_files_are_saved_as_before(page):
    for kind, spec in (("chart", LINE), ("chart", PANELS), ("diagram", PIPELINE)):
        png, svg = save(page, kind, spec, None)
        w, h, dpi = png_info(png)
        sw, sh, vb, _ = svg_info(svg)
        assert dpi is None and re.fullmatch(r"[\d.]+", sw) and re.fullmatch(r"[\d.]+", sh), (kind, dpi, sw, sh)  # px, no DPI
        assert abs(w - 3 * float(sw)) <= 3 and abs(h - 3 * float(sh)) <= 3, (w, h, sw, sh)  # the 3x picture
        # setting a venue and taking it away again leaves nothing behind
        save(page, kind, spec, ("ieee", "double"))
        png2, svg2 = save(page, kind, spec, None)
        strip = lambda s: re.sub(r"\b(id|href|clip-path|marker-end|marker-start|fill|filter)=\"[^\"]*\"", "", s)  # noqa: E731  (ids are numbered per file)
        assert strip(svg2) == strip(svg), kind
        assert png_info(png2) == (w, h, dpi)


# ------------------------------------------------------------------ the setting and where it is picked
def test_the_venue_is_kept_and_picked_in_settings(page, srv):
    page.evaluate("() => window.RBLooks.setTarget({ venue: 'science', col: 'full' })")
    assert page.evaluate("() => JSON.parse(localStorage.getItem('rb.figTarget'))") == {"venue": "science", "col": "full"}
    assert _settled(page), "the journal was not kept in the library"  # (and nothing is being sent when the page reloads)
    page.reload()
    _wait(page, READY)
    assert page.evaluate("() => window.RBLooks.target()") == {"venue": "science", "col": "full"}
    assert page.evaluate("() => window.RBFigures.targetNow().mm") == 184
    # what isn't a venue or a column of it is not taken
    assert page.evaluate("() => { window.RBLooks.setTarget({ venue: 'constructor', col: 'x' }); return window.RBLooks.target(); }") is None
    assert page.evaluate("() => { window.RBLooks.setTarget({ venue: 'nature', col: 'full' }); return window.RBLooks.target(); }") == {"venue": "nature", "col": "single"}
    # Settings > Creations: the journal beside the style
    page.evaluate("""() => { window.RBLooks.setTarget(null); const s = window.RBLooks.settingsSection(); s.id = 'tgt-test'; document.body.append(s); }""")
    sec = page.locator("#tgt-test")
    assert sec.locator(".lk-target-note").inner_text().startswith("No journal")
    sec.locator("select[data-name=venue]").select_option("ieee")
    sec.locator("select[data-name=column]").select_option("double")
    assert page.evaluate("() => window.RBLooks.target()") == {"venue": "ieee", "col": "double"}
    note = sec.locator(".lk-target-note").inner_text()
    assert "IEEE, 2 columns (7.16 in)" in note and "8 pt" in note and "220 mm" in note and "600 DPI" in note, note
    sec.locator("select[data-name=venue]").select_option("none")
    assert page.evaluate("() => [window.RBLooks.target(), localStorage.getItem('rb.figTarget')]") == [None, None]
    page.evaluate("() => document.getElementById('tgt-test').remove()")


def test_style_under_a_figure_picks_the_venue_and_the_chat_redraws(page):
    page.evaluate("() => window.RBLooks.setTarget(null)")
    page.evaluate("document.querySelector('#btn-chat').click()")
    answer = "Here.\n\n```chart\n" + json.dumps(LINE) + "\n```\n\n```diagram\n" + json.dumps(PIPELINE) + "\n```\n"
    page.evaluate("(c) => { window.__rb.S.claudeOK = true; window.__rb.S.chat = [{ role: 'user', content: 'Make these' }, { role: 'assistant', content: c }]; window.__rb.renderChat(); }", answer)
    _wait(page, "document.querySelectorAll('#chat-log .msg.assistant .rb-chart svg, #chat-log .msg.assistant .rb-diagram svg').length >= 2")
    before = page.evaluate("() => parseFloat(document.querySelector('#chat-log .rb-chart svg').getAttribute('width'))")
    page.locator("#chat-log .md-visual:has(.rb-chart) .lk-btn").click()
    menu = page.locator(".lk-menu")
    menu.locator("select[data-name=venue]").select_option("nature")
    _wait(page, "window.RBLooks.target() && window.RBLooks.target().venue === 'nature' && !document.querySelector('.lk-menu')")
    _wait(page, "(() => { const s = document.querySelector('#chat-log .rb-chart svg'); return s && Math.abs(parseFloat(s.getAttribute('width')) - 336.4) < 1; })()")
    assert abs(before - 336.4) > 5
    # the diagram's menu has it too, showing what is set
    page.locator("#chat-log .md-visual:has(.rb-diagram) .lk-btn").click()
    assert page.locator(".lk-menu select[data-name=venue]").input_value() == "nature"
    assert "Nature, 1 column (89 mm)" in page.locator(".lk-menu .lk-target-note").inner_text()
    page.keyboard.press("Escape")
    page.evaluate("() => { window.RBLooks.setTarget(null); window.__rb.S.chat = []; window.__rb.renderChat(); }")


def test_edit_figure_exports_for_the_venue_and_picks_it(page):
    """With no size of its own a figure is the journal's: the editor shows it, says so, and its SVG, PNG and PDF have
    the column's size; picking a journal in the editor sets it for every figure."""
    pdfium = pytest.importorskip("pypdfium2")
    page.evaluate("""() => { window.RBLooks.setTarget({ venue: 'nature', col: 'single' }); window.__saved = [];
      window.RBBlocks.saveFile = async (name, mime, data) => {
        const buf = typeof data === 'string' ? new TextEncoder().encode(data) : new Uint8Array(await data.arrayBuffer());
        let bin = ''; for (let i = 0; i < buf.length; i += 0x8000) bin += String.fromCharCode.apply(null, buf.subarray(i, i + 0x8000));
        window.__saved.push({ name, b64: btoa(bin) }); return true; }; }""")
    for lang, spec in (("chart", LINE), ("diagram", PIPELINE)):
        page.evaluate("""async ([lang, src]) => { window.__saved = [];
          const fe = window.__fe = await window.RBFigEdit.open(lang, src, { title: 't', onSave: () => {} });
          await fe.wait();
          for (const k of ['svg', 'png', 'pdf']) await fe.exportAs(k); }""", [lang, json.dumps(spec)])
        sheet = page.locator(".fe-card")
        assert "For Nature, 1 column" in sheet.locator(".fe-target").inner_text()
        assert sheet.locator("select[data-name=venue]").input_value() == "nature"
        files = {s["name"].rsplit(".", 1)[1]: base64.b64decode(s["b64"]) for s in page.evaluate("window.__saved")}
        r = check_file(files["png"], files["svg"].decode("utf-8"), "nature", "single", f"editor, {lang}")
        doc = pdfium.PdfDocument(files["pdf"])
        w, h = doc[0].get_width(), doc[0].get_height()
        doc.close()
        assert abs(w - 89 / 25.4 * 72) < 0.5 and abs(h - r["tall"] / 25.4 * 72) < 1.5, (lang, w, h, r)
        if lang == "chart":
            # picking another journal here sets it for every figure, and the preview follows
            sheet.locator("select[data-name=venue]").select_option("agu")
            _wait(page, "window.RBLooks.target().venue === 'agu'")
            page.evaluate("async () => { await window.__fe.wait(); }")
            _wait(page, "/For AGU, 1 column/.test((document.querySelector('.fe-card .fe-target') || {}).textContent || '')")
            page.evaluate("() => window.RBLooks.setTarget({ venue: 'nature', col: 'single' })")
        page.evaluate("() => window.__fe.close(true)")
    # a figure with a venue's column as its own size has that venue's floor and height, whatever the setting says
    page.evaluate("() => window.RBLooks.setTarget(null)")
    png, svg = save(page, "chart", {**LINE, "rbStyle": {"look": "paper", "size": {"preset": "ieee1", "w": 3.5, "unit": "in"}}}, None)
    check_file(png, svg, "ieee", "single", "own size")
