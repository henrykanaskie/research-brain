"""A field of numbers as a continuous heatmap, minor ticks, and TIFF and EPS files (static/figures.js fieldMap,
contourLines and minorTicks; static/figedit.js tiffOf and vectorEps; app/figpdf.py to_eps), in Chromium and WebKit:

- numbers on a grid of two numeric columns (a field map, a parameter sweep) are drawn as cells that meet edge to
  edge on numeric axes, with a colour bar beside the plot: one gradient of the ramp, as tall as the plot, with
  tick marks, numbers that span the data and the value's title and unit, in every style, the figure check clean;
- contour lines on request, along the field's own values, with their numbers on them;
- the diverging ramp when the values cross zero, centred on zero (the colour bar too); a log colour scale;
- the heatmap of categories stays the table of cells it was;
- minor ticks on every axis of numbers, in every style, on round values between the numbered ticks, shorter than
  the ticks; none on a category axis or a date axis; off with "minorTicks": false;
- a pasted table with two numeric columns that make a grid and a third column maps to the heatmap;
- Save TIFF and Save EPS (the More menu of a chart and of a diagram, and Edit figure): for Nature's single column
  the TIFF is 2102 pixels wide at 600 DPI, RGB, LZW, with the PNG's pixels; the EPS is a vector file whose
  BoundingBox is 89 mm wide, with no picture inside.

Run:  python -m pytest -q tests/e2e/test_figure_field_e2e.py
"""
from __future__ import annotations

import base64
import io
import json
import math
import re
import time

import pytest

pytest.importorskip("playwright.sync_api")
from playwright.sync_api import sync_playwright  # noqa: E402

from rb_testserver import run_server  # noqa: E402
from test_figure_layout_e2e import CHECK  # noqa: E402  (text overlap, clipping and size, measured in the page)

LOOKS = ["presentation", "paper", "minimal", "expressive"]
NX, NY = 24, 18


def grid(f, nx=NX, ny=NY):
    return [{"r": round(-30 + 60 * i / (nx - 1), 3), "z": round(40 * j / (ny - 1), 3), "B": round(f(-30 + 60 * i / (nx - 1), 40 * j / (ny - 1)), 4)}
            for j in range(ny) for i in range(nx)]


BASE = {"kind": "heatmap", "x": {"field": "r", "title": "Radius", "unit": "mm"}, "y": {"field": "z", "title": "Axial position", "unit": "mm"}}
FIELD = {**BASE, "title": "Magnetic field in the channel", "value": {"field": "B", "title": "Field", "unit": "mT"},
         "data": grid(lambda x, y: 20 * math.exp(-(x * x / 400 + (y - 22) ** 2 / 150)) + 2)}
SIGNED = {**BASE, "title": "Radial field changes sign on the axis", "value": {"field": "B", "title": "Radial field", "unit": "mT"},
          "data": grid(lambda x, y: 15 * math.sin(x / 14) * math.exp(-((y - 20) ** 2) / 260))}
DENSITY = {**BASE, "title": "Plasma density falls by three decades", "scale": "log", "value": {"field": "B", "title": "Density", "unit": "m^-3"},
           "data": grid(lambda x, y: 10 ** (14 + 3 * math.exp(-(x * x / 300 + (y - 15) ** 2 / 120))))}
CATS = {"kind": "heatmap", "title": "Erosion by gas and voltage", "x": "gas", "y": "V", "value": {"field": "e", "title": "Erosion", "unit": "µm/h"},
        "data": [{"gas": g, "V": v, "e": round(i * 1.3 + j * 0.7 + 1, 1)} for i, g in enumerate(["Xe", "Kr", "Ar"]) for j, v in enumerate(["200 V", "300 V", "400 V"])]}
LINE = {"kind": "line", "title": "Thrust rises with discharge power", "x": {"field": "P", "title": "Power", "unit": "W"}, "y": {"field": "T", "title": "Thrust", "unit": "mN"},
        "series": "gas", "data": [{"P": p, "T": round(k * p ** 0.9 / 40, 2), "gas": g} for g, k in (("Xenon", 1.0), ("Krypton", 0.8)) for p in range(200, 1601, 200)]}
BARS = {"kind": "bar", "title": "Thrust by propellant", "x": "gas", "y": {"field": "T", "title": "Thrust", "unit": "mN"},
        "data": [{"gas": "Xenon", "T": 83}, {"gas": "Krypton", "T": 61}, {"gas": "Argon", "T": 44}]}
DATES = {"kind": "line", "title": "Cathode current over the campaign", "x": {"field": "d", "title": "Date"}, "y": {"field": "I", "title": "Current", "unit": "A"},
         "data": [{"d": f"2024-{m:02d}-01", "I": 4 + m * 0.25} for m in range(1, 11)]}
PIPE = {"title": "Analysis pipeline", "nodes": [{"id": "a", "label": "Probe data"}, {"id": "b", "label": "Filter"}, {"id": "c", "label": "Fit"}],
        "edges": [{"from": "a", "to": "b"}, {"from": "b", "to": "c", "label": "clean"}]}

# Draws a chart with the app's own vegaView, and measures the field, its colour bar, the contours and every tick.
DRAW = r"""async ([spec, width, look, opts]) => {
  const F = window.RBFigures;
  let host = document.getElementById('rb-check-host');
  if (!host) { host = document.createElement('div'); host.id = 'rb-check-host'; host.className = 'md-visual';
    host.style.cssText = 'position:absolute;left:0;top:0;z-index:99999;background:#fff;padding:8px'; document.body.append(host); }
  host.replaceChildren();
  const fig = document.createElement('div'); fig.className = 'md-visual-fig'; fig.style.overflow = 'visible'; host.append(fig);
  const el = document.createElement('div'); el.className = 'rb-chart'; fig.append(el);
  const sp = look ? { ...spec, rbStyle: { ...(spec.rbStyle || {}), look } } : spec;
  const view = await F.vegaView(sp, F.theme(false), 'svg', width || 560, el, opts || undefined);
  const svg = el.querySelector('svg');
  const q = (s, root) => [...(root || svg).querySelectorAll(s)];
  const box = (e) => { const r = e.getBoundingClientRect(); return { x: r.left, y: r.top, w: r.width, h: r.height, r: r.right, b: r.bottom }; };
  const hex = (c) => { const m = /rgba?\(([\d.]+),\s*([\d.]+),\s*([\d.]+)/.exec(c || ''); return m ? '#' + [1, 2, 3].map((i) => Math.round(+m[i]).toString(16).padStart(2, '0')).join('').toUpperCase() : c; };
  const fill = (e) => hex(getComputedStyle(e).fill);
  const num = (t) => { const s = t.replace(/−/g, '-').replace(/,/g, ''); return /^-?[\d.]+$/.test(s) ? Number(s) : null; };
  const cells = q('.rb_field_marks path').map((e) => ({ ...box(e), fill: fill(e), v: e.__data__ && e.__data__.datum ? e.__data__.datum : null }));
  const bar = q('.rb_colorbar_marks path')[0];
  let grad = null;
  if (bar) {
    const id = (/#([^"')]+)["']?\)/.exec(bar.getAttribute('fill') || getComputedStyle(bar).fill) || [])[1];
    const g = id && svg.querySelector('#' + CSS.escape(id));
    grad = g ? { tag: g.tagName, stops: q('stop', g).map((s) => ({ at: parseFloat(s.getAttribute('offset')), c: hex(getComputedStyle(s).stopColor) })),
      x1: g.getAttribute('x1'), y1: g.getAttribute('y1'), x2: g.getAttribute('x2'), y2: g.getAttribute('y2') } : null;
  }
  // every axis: where it is, its numbers (text and place), its title, and its tick marks (long side, thickness)
  const axes = q('.role-axis').map((a) => {
    const labels = q('.role-axis-label text', a).filter((t) => t.textContent.trim() && getComputedStyle(t).opacity !== '0').map((t) => ({ t: t.textContent, n: num(t.textContent), ...box(t) }));
    const ticks = q('.role-axis-tick line', a).map((l) => { const b = box(l), cs = getComputedStyle(l); return { ...b, len: Math.max(b.w, b.h), sw: parseFloat(cs.strokeWidth), c: hex(cs.stroke), op: parseFloat(cs.opacity) * parseFloat(cs.strokeOpacity || 1) }; });
    const title = q('.role-axis-title text', a).map((t) => t.textContent).join(' ');
    return { labels, ticks, title, vertical: ticks.length ? ticks[0].w >= ticks[0].h : null };
  });
  const sig = view.getState({ signals: (n) => /^rb_minor_\d+$/.test(n), data: () => false }).signals || {};
  const svgBox = box(svg);
  return { check: view._rbCheck, w: svgBox.w, h: svgBox.h, svg: svgBox, cells, bar: bar ? box(bar) : null, grad,
    axes, minor: Object.values(sig).map((a) => Array.from(a)), titles: q('.role-axis-title text').map((t) => t.textContent),
    contours: q('.rb_contours_marks line').map((l) => ({ ...box(l), c: hex(getComputedStyle(l).stroke), d: l.__data__ && l.__data__.datum })),
    dashed: q('.rb_contours_below_marks line').map((l) => getComputedStyle(l).strokeDasharray),
    contourLabels: q('.rb_contour_labels_marks text').map((t) => ({ t: t.textContent, n: num(t.textContent), ...box(t), c: fill(t), d: t.__data__ && t.__data__.datum })),
    cellNumbers: q('.rb_cells_marks text').length, rects: q('.mark-rect.role-mark path').length, legendGradient: q('.role-legend-gradient').length,
    target: view._rbTarget ? { w: view._rbTarget.w, k: view._rbTarget.k, name: view._rbTarget.name } : null };
}"""

# The quick Save entries of a figure (static/figures.js), with what they save caught instead of downloaded.
SAVE = r"""async ([kind, src, target, labels]) => {
  const B = window.RBBlocks;
  window.RBLooks.setTarget(target);
  const got = {}, real = B.saveFile;
  B.saveFile = async (name, type, data) => { const blob = data instanceof Blob ? data : new Blob([data], { type }); const a = new Uint8Array(await blob.arrayBuffer());
    let s = ''; for (let i = 0; i < a.length; i += 8192) s += String.fromCharCode.apply(null, a.subarray(i, i + 8192)); got[name.split('.').pop()] = btoa(s); };
  try {
    for (const s of B.get(kind).save) if (labels.includes(s.label)) await s.run(src, null);
    for (let i = 0; i < 200 && Object.keys(got).length < labels.length; i++) await new Promise((r) => setTimeout(r, 50));  // (a save is not waited for)
  } finally { B.saveFile = real; window.RBLooks.setTarget(null); }
  return got;
}"""
READY = "window.__rb && window.__rb.S && window.RBBlocks && window.RBBlocks.get('chart') && window.RBLooks && window.RBFigEdit && window.RBFigures"


@pytest.fixture(scope="module")
def srv(tmp_path_factory):
    vault = tmp_path_factory.mktemp("figfield") / "vault"
    with run_server(vault, env={"RB_WATCH": "0", "RB_CITES_ON_IMPORT": "0"}) as s:
        yield s


def _wait(page, expr, timeout=30_000):
    end = time.monotonic() + timeout / 1000
    while not page.evaluate(f"() => !!({expr})"):
        if time.monotonic() > end:
            raise AssertionError(f"timed out waiting for: {expr}")
        page.wait_for_timeout(120)


@pytest.fixture(scope="module", params=["chromium", "webkit"])
def page(request, srv):
    with sync_playwright() as pw:
        try:
            b = getattr(pw, request.param).launch()
        except Exception as e:  # noqa: BLE001
            pytest.skip(f"no {request.param} for Playwright: {str(e).splitlines()[0]}")
        ctx = b.new_context(viewport={"width": 1400, "height": 1000}, service_workers="block", bypass_csp=True)
        ctx.route("**/api/blocks/repair", lambda r: r.fulfill(status=500, json={"detail": "nothing here asks an AI"}))
        ctx.route("**/api/blocks/polish", lambda r: r.fulfill(status=409, json={"detail": "off"}))
        p = ctx.new_page()
        p.errors = []
        p.on("pageerror", lambda e: p.errors.append(str(e)))
        p.goto(srv.base + "/")
        _wait(p, READY)
        yield p
        assert not p.errors, p.errors
        b.close()


def draw(page, spec, width=560, look=None, opts=None):
    return page.evaluate(DRAW, [spec, width, look, opts])


def layout_problems(page):
    return page.evaluate(CHECK, page.locator("body").element_handle())[0]


def _rgb(h):
    return [int(h[i:i + 2], 16) for i in (1, 3, 5)]


def _near(a, b, tol=3):
    return all(abs(x - y) <= tol for x, y in zip(_rgb(a), _rgb(b)))


def _lum(h):
    """Relative luminance (0 black, 1 white)."""
    r, g, b = [v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4 for v in (c / 255 for c in _rgb(h))]
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def _axis(r, where):
    """The numbered axis below the plot ('x'), left of it ('y') or right of the colour bar ('bar')."""
    plot_r = max(c["r"] for c in r["cells"]) if r["cells"] else None
    for a in r["axes"]:
        if not a["labels"]:
            continue
        xs, ys = [lb["x"] for lb in a["labels"]], [lb["y"] for lb in a["labels"]]
        across = max(xs) - min(xs) > max(ys) - min(ys)
        if where == "x" and across:
            return a
        if where == "y" and not across and (plot_r is None or max(xs) < plot_r):
            return a
        if where == "bar" and not across and plot_r is not None and min(xs) > plot_r:
            return a
    return None


def _ticks(r, vertical_lines):
    """Every tick mark of the axes along x (vertical marks) or along y (horizontal marks)."""
    return [t for a in r["axes"] for t in a["ticks"] if (t["h"] > t["w"]) == vertical_lines]


# ------------------------------------------------------------------ the field and its colour bar
@pytest.mark.parametrize("look", LOOKS)
def test_a_gridded_field_is_a_continuous_heatmap_with_numeric_axes_and_a_colour_bar(page, look):
    r = draw(page, FIELD, look=look)
    assert r["check"] == {"fixed": [], "open": []}, r["check"]
    assert not layout_problems(page)
    cells = r["cells"]
    assert len(cells) == NX * NY and r["cellNumbers"] == 0 and r["legendGradient"] == 0
    # the cells meet edge to edge: together they cover the plot, each about a 24th of it wide and an 18th tall
    x0, x1 = min(c["x"] for c in cells), max(c["r"] for c in cells)
    y0, y1 = min(c["y"] for c in cells), max(c["b"] for c in cells)
    for c in cells:
        assert abs(c["w"] - (x1 - x0) / NX) < 1.6 and abs(c["h"] - (y1 - y0) / NY) < 1.6, c
    assert sum(c["w"] * c["h"] for c in cells) >= 0.97 * (x1 - x0) * (y1 - y0)
    # numeric axes: a few round numbers across the range, not a label for each of the 24 columns
    ax, ay = _axis(r, "x"), _axis(r, "y")
    xs, ys = [lb["n"] for lb in ax["labels"]], [lb["n"] for lb in ay["labels"]]
    assert None not in xs and None not in ys and 2 <= len(xs) <= 9 and 3 <= len(ys) <= 9, (xs, ys)
    assert min(xs) >= -30 and max(xs) <= 30 and 0 in xs and min(ys) >= 0 and max(ys) <= 40
    assert len({round(b - a, 6) for a, b in zip(xs, xs[1:])}) == 1  # evenly spaced values
    # a label stands at its value: 0 mm is the middle of the plot
    zero = next(lb for lb in ax["labels"] if lb["n"] == 0)
    assert abs(zero["x"] + zero["w"] / 2 - (x0 + x1) / 2) < 2
    assert ax["title"] == "Radius (mm)" and ay["title"] == "Axial position (mm)"
    # the colour bar: one gradient, right of the plot, as tall as it, a sensible width
    bar, g = r["bar"], r["grad"]
    assert bar and g and g["tag"].lower() == "lineargradient" and len(g["stops"]) >= 5
    assert 5 <= bar["x"] - x1 <= 16 and 8 <= bar["w"] <= 16 and abs(bar["h"] - (y1 - y0)) <= 2.5 and abs(bar["y"] - y0) <= 2
    assert bar["r"] < r["svg"]["r"] and (g["x1"], g["x2"]) == ("0", "0") and g["y1"] == "1" and g["y2"] == "0"  # low at the bottom
    ls = [_lum(s["c"]) for s in g["stops"]]
    assert all(b < a for a, b in zip(ls, ls[1:]))  # light to dark, one way
    assert _lum(g["stops"][0]["c"]) < 0.8          # the low end shows on the page (Minimal's greys started at white)
    # the cells are painted in the bar's colours: the lowest value its first colour, the highest its last
    vals = [c["v"]["B"] for c in cells]
    lo, hi = min(vals), max(vals)
    assert _near(next(c for c in cells if c["v"]["B"] == lo)["fill"], g["stops"][0]["c"])
    assert _near(next(c for c in cells if c["v"]["B"] == hi)["fill"], g["stops"][-1]["c"])
    # its axis: tick marks, numbers that span the data, each at its value's height, the title with the unit
    ab = _axis(r, "bar")
    ns = [lb["n"] for lb in ab["labels"]]
    assert ab["title"] == "Field (mT)" and None not in ns and len(ns) >= 3
    assert lo <= min(ns) and max(ns) <= hi and max(ns) - min(ns) >= 0.6 * (hi - lo), (ns, lo, hi)
    for lb in ab["labels"]:
        want = bar["b"] - (lb["n"] - lo) / (hi - lo) * bar["h"]
        assert abs(lb["y"] + lb["h"] / 2 - want) < 2.5, (lb, want)
        assert lb["x"] > bar["r"]
    assert len(ab["ticks"]) >= len(ns) and all(abs(t["x"] - bar["r"]) < 1.5 for t in ab["ticks"])  # tick marks on the bar's edge


def test_small_grids_and_categories_stay_a_table_of_cells_unless_asked(page):
    small = {"kind": "heatmap", "title": "Efficiency by field and flow", "x": {"field": "B", "title": "Field", "unit": "mT"}, "y": {"field": "m", "title": "Flow", "unit": "mg/s"},
             "value": {"field": "eta", "title": "Efficiency", "unit": "%"}, "data": [{"B": b, "m": m, "eta": 40 + b / 10 + m} for b in (10, 20, 30) for m in (3, 5, 7)]}
    r = draw(page, small)
    assert not r["cells"] and r["cellNumbers"] == 9 and r["legendGradient"] == 1 and not r["bar"]
    r = draw(page, {**small, "continuous": True})
    assert len(r["cells"]) == 9 and r["bar"] and r["cellNumbers"] == 0
    r = draw(page, {**small, "kind": "contour"})  # a kind that names a field, three values a side
    assert len(r["cells"]) == 9 and r["contours"]
    big = {**FIELD, "continuous": False}
    assert not draw(page, big)["cells"]
    # a grid with holes is still a field (the holes are left empty); scattered points are not a grid, and say so
    holes = {**FIELD, "data": [row for i, row in enumerate(FIELD["data"]) if i % 17]}
    assert len(draw(page, holes)["cells"]) == len(holes["data"])
    err = page.evaluate("""(s) => { try { window.RBFigures.expandSimple(s, { ...window.RBFigures.theme(false) }, 560); return ''; } catch (e) { return e.message; } }""",
                        {**small, "continuous": True, "data": [{"B": i * 1.5, "m": i * i, "eta": i} for i in range(12)]})
    assert "needs a grid" in err, err


@pytest.mark.parametrize("look", LOOKS)
def test_the_heatmap_of_categories_is_unchanged(page, look):
    r = draw(page, CATS, look=look)
    assert r["check"] == {"fixed": [], "open": []} and not layout_problems(page)
    assert not r["cells"] and not r["bar"] and r["cellNumbers"] == 9 and r["legendGradient"] == 1
    assert r["minor"] == []  # and no minor ticks on its two category axes
    cat_labels = sorted(lb["t"] for a in r["axes"] for lb in a["labels"])
    assert cat_labels == sorted(["Xe", "Kr", "Ar", "200", "300", "400"]) and "V (V)" in r["titles"]


# ------------------------------------------------------------------ contours
@pytest.mark.parametrize("look", LOOKS)
def test_contours_are_drawn_on_request_with_their_numbers(page, look):
    r = draw(page, {**FIELD, "contours": True}, look=look)
    assert r["check"] == {"fixed": [], "open": []}, r["check"]
    assert not layout_problems(page)
    assert len(r["contours"]) > 150 and len(r["cells"]) == NX * NY
    f = lambda x, y: 20 * math.exp(-(x * x / 400 + (y - 22) ** 2 / 150)) + 2  # noqa: E731
    # every piece of every line runs where the field has one of the round levels (to the grid's precision)
    levels = sorted({lb["n"] for lb in r["contourLabels"]})
    assert len(levels) >= 4 and all(v == round(v) and 2 < v < 22 for v in levels), levels
    step = levels[1] - levels[0]
    for sg in r["contours"][::7]:
        v = f(sg["d"]["_ax"], sg["d"]["_ay"])
        assert abs(v / step - round(v / step)) < 0.12, (sg["d"], v)
    # each number stands on its own line, inside the plot, dark on light cells and white on dark ones
    x0, x1 = min(c["x"] for c in r["cells"]), max(c["r"] for c in r["cells"])
    y0, y1 = min(c["y"] for c in r["cells"]), max(c["b"] for c in r["cells"])
    for lb in r["contourLabels"]:
        assert abs(f(lb["d"]["_ax"], lb["d"]["_ay"]) - lb["n"]) < 0.12 * step, lb
        assert x0 <= lb["x"] and lb["r"] <= x1 and y0 <= lb["y"] and lb["b"] <= y1
        assert lb["c"] == ("#FFFFFF" if _lum(lb["d"]["_bg"]) < 0.2 else "#15181B"), lb
    assert {"#FFFFFF", "#15181B"} >= {c["c"] for c in r["contours"]} and len({c["c"] for c in r["contours"]}) == 2
    # levels of one's own, a count, and no numbers
    own = draw(page, {**FIELD, "contours": [5, 15]}, look=look)
    assert sorted({lb["n"] for lb in own["contourLabels"]}) == [5, 15]
    assert draw(page, {**FIELD, "contours": True, "contourLabels": False}, look=look)["contourLabels"] == []
    assert len(draw(page, {**FIELD, "kind": "contour"}, look=look)["contours"]) == len(r["contours"])


def test_marching_squares_on_fields_with_known_lines(page):
    got = page.evaluate(r"""() => {
      const F = window.RBFigures, xs = [0, 1, 2, 3, 4, 5], ys = [0, 1, 2, 3, 4];
      const plane = ys.map((y) => xs.map((x) => x + 2 * y));
      const a = F.contourLines(xs, ys, plane, 5.5);
      const gx = Array.from({ length: 41 }, (_, i) => -2 + i * 0.1), bowl = gx.map((y) => gx.map((x) => x * x + y * y));
      const b = F.contourLines(gx, gx, bowl, 1);
      const saddle = F.contourLines([0, 1], [0, 1], [[1, 0], [0, 1]], 0.4);
      const hole = F.contourLines([0, 1, 2], [0, 1], [[0, NaN, 0], [1, 1, 1]], 0.5);
      return { a, b: b.map((l) => ({ n: l.length, closed: Math.hypot(l[0][0] - l[l.length - 1][0], l[0][1] - l[l.length - 1][1]) < 1e-9, r: l.map((p) => Math.hypot(p[0], p[1])) })),
        saddle, hole, steps: [F.roundSteps(2, 22, 7), F.roundSteps(-15, 15, 7), F.roundSteps(0.001, 0.0095, 5)], ramp: [F.rampAt(['#000000', '#FFFFFF'], 0.5), F.rampAt(['#FF0000', '#00FF00', '#0000FF'], 0.75), F.rampAt(['#102030', '#405060'], 2)] };
    }""")
    # a plane: one straight line, exactly where x + 2y = 5.5, from edge to edge
    assert len(got["a"]) == 1 and all(abs(x + 2 * y - 5.5) < 1e-9 for x, y in got["a"][0])
    ends = sorted([got["a"][0][0], got["a"][0][-1]])
    assert ends == [[0, 2.75], [5, 0.25]]
    # a bowl: one closed circle of radius 1 (to the grid's precision)
    assert len(got["b"]) == 1 and got["b"][0]["closed"] and got["b"][0]["n"] > 40
    assert all(abs(v - 1) < 0.003 for v in got["b"][0]["r"])
    # a saddle is two lines, not a cross; a square with a missing corner has none
    assert len(got["saddle"]) == 2 and all(len(ln) == 2 for ln in got["saddle"]) and got["hole"] == []
    assert got["steps"] == [[2, 4, 6, 8, 10, 12, 14, 16, 18, 20, 22], [-15, -10, -5, 0, 5, 10, 15], [0.002, 0.004, 0.006, 0.008]]
    assert got["ramp"] == ["#808080", "#008080", "#405060"]


# ------------------------------------------------------------------ diverging and log colours
@pytest.mark.parametrize("look", LOOKS)
def test_a_field_that_crosses_zero_is_diverging_and_centred_on_zero(page, look):
    r = draw(page, {**SIGNED, "contours": True}, look=look)
    assert r["check"] == {"fixed": [], "open": []} and not layout_problems(page)
    g, bar, cells = r["grad"], r["bar"], r["cells"]
    assert len(g["stops"]) == 7 and abs(g["stops"][3]["at"] - 0.5) < 1e-6
    mid = g["stops"][3]["c"]
    red, blue = _rgb(g["stops"][0]["c"]), _rgb(g["stops"][-1]["c"])
    assert red[0] > red[2] + 60 and blue[2] > blue[0] + 60 and _lum(mid) > 0.8  # red below, blue above, light at the centre
    # zero is the middle of the colour bar, whatever the data's own range (it reaches further up than down here)
    ab = _axis(r, "bar")
    zero = next(lb for lb in ab["labels"] if lb["n"] == 0)
    assert abs(zero["y"] + zero["h"] / 2 - (bar["y"] + bar["h"] / 2)) < 2
    ns = [lb["n"] for lb in ab["labels"]]
    assert min(ns) < 0 < max(ns) and min(ns) == -max(ns)
    # the cell nearest zero has the centre's colour; the most negative is the red end, the most positive the blue one
    by = sorted(cells, key=lambda c: c["v"]["B"])
    nearest = min(cells, key=lambda c: abs(c["v"]["B"]))
    assert _near(nearest["fill"], mid, 6), (nearest["fill"], mid)
    m = max(abs(by[0]["v"]["B"]), abs(by[-1]["v"]["B"]))
    for c in (by[0], by[-1]):
        want = [round(a + (b - a) * abs(c["v"]["B"]) / m) for a, b in zip(_rgb(mid), red if c["v"]["B"] < 0 else blue)]
        # (three steps a side: the colour for a share of the way is between the steps, so only the hue is compared)
        got = _rgb(c["fill"])
        assert (got[0] > got[2]) == (c["v"]["B"] < 0) and abs(sum(got) - sum(want)) < 90, (c, want)
    # the contour lines below zero are dashed, so the sign reads without colour
    assert r["dashed"] and all(d not in ("", "none") for d in r["dashed"]) and len(r["contours"]) > 20
    # values that are all positive take the sequential ramp, and "diverging" can be set either way
    plain = draw(page, FIELD, look=look)["grad"]["stops"]
    assert [_lum(s["c"]) for s in plain] == sorted((_lum(s["c"]) for s in plain), reverse=True)  # one way: no centre
    forced = draw(page, {**FIELD, "diverging": True}, look=look)
    assert len(forced["grad"]["stops"]) == 7
    seq = draw(page, {**SIGNED, "diverging": False}, look=look)
    assert _lum(seq["grad"]["stops"][0]["c"]) > _lum(seq["grad"]["stops"][-1]["c"]) and _lum(seq["grad"]["stops"][len(seq["grad"]["stops"]) // 2]["c"]) < 0.6


@pytest.mark.parametrize("look", LOOKS)
def test_a_log_colour_scale(page, look):
    r = draw(page, DENSITY, look=look)
    assert r["check"] == {"fixed": [], "open": []} and not layout_problems(page)
    g, bar, cells = r["grad"], r["bar"], r["cells"]
    ab = _axis(r, "bar")
    assert [lb["t"] for lb in ab["labels"]] == ["10¹⁵", "10¹⁶"] and "Density (m⁻³)" == ab["title"]
    vals = [c["v"]["B"] for c in cells]
    lo, hi = min(vals), max(vals)
    # a decade is the same height anywhere on the bar: 10^15 and 10^16 stand where their logarithms put them
    for lb, v in zip(ab["labels"], (1e15, 1e16)):
        want = bar["b"] - (math.log10(v) - math.log10(lo)) / (math.log10(hi) - math.log10(lo)) * bar["h"]
        assert abs(lb["y"] + lb["h"] / 2 - want) < 2.5, (lb, want)
    # and the colours follow the logarithm: the cell nearest the geometric middle has the ramp's middle colour
    stops = g["stops"]
    n = len(stops) - 1
    def at(f):  # noqa: E306
        i = min(n - 1, int(f * n))
        return [a + (b - a) * (f * n - i) for a, b in zip(_rgb(stops[i]["c"]), _rgb(stops[i + 1]["c"]))]
    for c in sorted(cells, key=lambda c: abs(math.log10(c["v"]["B"]) - (math.log10(lo) + math.log10(hi)) / 2))[:3] + cells[::37]:
        want = at((math.log10(c["v"]["B"]) - math.log10(lo)) / (math.log10(hi) - math.log10(lo)))
        assert all(abs(a - b) <= 3 for a, b in zip(_rgb(c["fill"]), want)), (c["v"], c["fill"], want)
    # (on a linear scale nearly every cell would be the lowest colour: three decades in one field)
    assert sum(1 for c in cells if not _near(c["fill"], stops[0]["c"], 12)) > 0.4 * len(cells)
    # values at or below zero cannot be on a log scale: said, for the AI to fix
    err = page.evaluate("""(s) => { try { window.RBFigures.expandSimple(s, { ...window.RBFigures.theme(false) }, 560); return ''; } catch (e) { return e.message; } }""",
                        {**SIGNED, "scale": "log"})
    assert "log colour scale needs every" in err, err


def test_a_field_on_log_axes_and_with_a_range_of_its_own(page):
    rows = [{"n": 10 ** (14 + i / 2), "T": 2 ** j, "nu": (i + 1) * (j + 1)} for i in range(7) for j in range(6)]
    spec = {"kind": "heatmap", "continuous": True, "title": "Collision rate", "x": {"field": "n", "title": "Density", "unit": "m^-3", "log": True},
            "y": {"field": "T", "title": "Temperature", "unit": "eV", "log": True}, "value": {"field": "nu", "title": "Rate", "unit": "1/s", "domain": [0, 100]}, "data": rows}
    r = draw(page, spec)
    assert r["check"] == {"fixed": [], "open": []} and not layout_problems(page)
    cells = r["cells"]
    assert len(cells) == 42
    # on log axes the cells are equally wide and equally tall (each reaches halfway to its neighbours in the logarithm)
    assert max(c["w"] for c in cells) - min(c["w"] for c in cells) < 1.5 and max(c["h"] for c in cells) - min(c["h"] for c in cells) < 1.5
    assert any("10" in lb["t"] for lb in _axis(r, "x")["labels"])
    ns = [lb["n"] for lb in _axis(r, "bar")["labels"]]
    assert min(ns) >= 0 and max(ns) <= 100 and max(ns) > 42  # the range asked for, past the data's own 42


# ------------------------------------------------------------------ minor ticks
@pytest.mark.parametrize("look", LOOKS)
def test_minor_ticks_on_axes_of_numbers_in_every_style(page, look):
    r = draw(page, LINE, look=look)
    assert r["check"] == {"fixed": [], "open": []} and not layout_problems(page)
    assert len(r["minor"]) == 2  # one set for each axis of numbers
    for along_x in (True, False):
        ax = _axis(r, "x" if along_x else "y")
        nums = sorted(lb["n"] for lb in ax["labels"])
        step = nums[1] - nums[0]
        ticks = _ticks(r, vertical_lines=along_x)
        pos = sorted({round((t["x"] if along_x else t["y"]) * 2) / 2 for t in ticks})
        # between two numbered ticks: 3 or 4 minor ticks (4 to a step of 2, 5 to a step of 1, 5 or 10), evenly spaced
        centre = lambda lb: (lb["x"] + lb["w"] / 2) if along_x else (lb["y"] + lb["h"] / 2)  # noqa: E731
        a, b = sorted(centre(lb) for lb in sorted(ax["labels"], key=lambda q: q["n"])[1:3])  # (two inner ones: an end label may be nudged)
        between = [p for p in pos if a + 3 < p < b - 3]  # (a label's box is centred on its tick to a pixel or two)
        lead = int(str(f"{step:e}")[0])
        assert len(between) == (3 if lead == 2 else 4), (look, along_x, step, between)
        gaps = [q - p for p, q in zip([a] + between, between + [b])]
        assert max(gaps) - min(gaps) < 4.5, gaps
        # their values are round: whole multiples of the step between them
        vals = next(v for v in r["minor"] if len(v) > 2 and abs((v[1] - v[0]) * (len(between) + 1) - step) < 1e-9 * step and min(nums) >= v[0] - step and v[0] >= min(nums) - step)
        m = vals[1] - vals[0]
        assert all(abs(v / m - round(v / m)) < 1e-6 for v in vals), vals
        # shorter than the look's own ticks, and thinner (or as thin); short and light where the look has none
        lens = sorted({round(t["len"], 1) for t in ticks})
        assert len(ticks) > len(nums) and lens[0] <= 3.05
        if look == "paper":
            major = [t for t in ticks if t["len"] > 3.2]
            minor = [t for t in ticks if t["len"] <= 3.2]
            assert len(major) == len(nums) and len(minor) > len(major) * 2
            assert max(t["len"] for t in minor) < min(t["len"] for t in major) and max(t["sw"] for t in minor) < min(t["sw"] for t in major)
            assert all(t["op"] < 1 for t in minor) and all(t["sw"] >= 0.5 for t in minor)  # lighter, and still a printable line
        else:
            assert len(lens) == 1 and all(_lum(t["c"]) > 0.4 for t in ticks)


@pytest.mark.parametrize("look", LOOKS)
def test_no_minor_ticks_on_a_category_axis_or_a_date_axis(page, look):
    r = draw(page, BARS, look=look)
    assert r["check"] == {"fixed": [], "open": []}
    assert len(r["minor"]) == 1  # the value axis only
    along_x = _ticks(r, vertical_lines=True)
    assert len(along_x) == (3 if look == "paper" else 0), along_x  # Paper's own tick under each category, nothing between
    assert len(_ticks(r, vertical_lines=False)) > 6
    r = draw(page, DATES, look=look)
    assert len(r["minor"]) == 1
    assert len(_ticks(r, vertical_lines=True)) <= len(_axis(r, "x")["labels"]) + 12 and (look == "paper" or not _ticks(r, vertical_lines=True))
    assert draw(page, {**LINE, "minorTicks": False}, look=look)["minor"] == []


def test_minor_ticks_on_whole_numbers_logs_fields_and_at_a_journals_size(page):
    # years: whole years only, however few are numbered
    years = {"kind": "line", "title": "Papers a year", "x": {"field": "y", "title": "Year"}, "y": {"field": "n", "title": "Papers"},
             "data": [{"y": 2010 + i, "n": 3 + i * i} for i in range(9)]}
    r = draw(page, years, look="paper")
    yr = next(v for v in r["minor"] if v and v[0] > 1900)
    assert all(v == round(v) for v in yr) and len(yr) >= 8
    # a log axis: ticks at 2 to 9 in every decade, in every style (five decades here: Vega's own axis has only the tens)
    logy = {"kind": "line", "title": "Density decays", "x": {"field": "t", "title": "Time", "unit": "s"}, "y": {"field": "n", "title": "Density", "unit": "m^-3", "log": True},
            "data": [{"t": t, "n": 1e16 * math.exp(-t / 3)} for t in range(0, 30, 2)]}
    for look in LOOKS:
        r = draw(page, logy, look=look)
        along_y = [t for t in _ticks(r, vertical_lines=False) if t["op"] > 0]
        assert len({round(t["y"]) for t in along_y}) >= 5 * 8 and len(r["minor"]) == 1, (look, len(along_y))  # (the one set is the linear x axis's)
        ys = sorted({round(t["y"], 1) for t in along_y})
        gaps = [b - a for a, b in zip(ys, ys[1:])]
        assert max(gaps) > 2.5 * min(gaps)  # crowded towards each ten, as a log axis's ticks are
    # too many decades for the height: the ticks between the tens are left out instead of drawn as a grey band
    wide = {**logy, "data": [{"t": t, "n": 10.0 ** (t * 1.5)} for t in range(0, 30, 2)]}
    r = draw(page, wide, look="paper")
    assert len({round(t["y"]) for t in _ticks(r, vertical_lines=False) if t["op"] > 0}) < 60
    # a field: its two axes and its colour bar
    r = draw(page, FIELD, look="paper")
    assert len(r["minor"]) == 3
    ab = _axis(r, "bar")
    assert len([t for a in r["axes"] for t in a["ticks"] if abs(t["x"] - r["bar"]["r"]) < 1.5]) > len(ab["labels"]) * 2
    # at a journal's size the figure is the column's width and the minor ticks are still lines a press prints
    r = draw(page, LINE, look="paper", opts={"venue": {"venue": "nature", "col": "single"}})
    assert r["target"]["name"] == "Nature, 1 column" and abs(r["w"] * r["target"]["k"] - 89 * 96 / 25.4) < 1.5
    pt = 0.75 * r["target"]["k"]
    minor = [t for a in r["axes"] for t in a["ticks"] if t["len"] <= 3.2]
    assert len(minor) > 10 and all(t["sw"] * pt >= 0.25 and t["len"] * pt >= 1 for t in minor)


# ------------------------------------------------------------------ a pasted table as a field
def test_a_pasted_grid_table_maps_to_the_heatmap(page):
    rows = ["r (mm),z (mm),B (mT),Te (eV)"] + [f"{x},{y},{round(x * 0.5 + y * 0.25, 3)},{round(20 - x * 0.3, 2)}" for x in (0, 5, 10, 15, 20) for y in (0, 10, 20, 30)]
    got = page.evaluate(r"""(text) => {
      const F = window.RBFigures, tb = F.parseTable(text), g = F.guessMap(tb), c = F.tableChart(tb, g, { title: 'Field over the channel' });
      const other = F.tableChart(tb, { ...g, value: 'Te', contours: true }, {});
      const line = F.saneMap(tb, { ...g, kind: 'line' }), back = F.saneMap(tb, { kind: 'heatmap', x: 'r', y: ['z', 'Te'] });
      const ai = F.mapFromAnswer(tb, '```chart\n{"kind": "heatmap", "title": "Te", "x": "r", "y": ["z"], "value": "Te", "data": [{"r": 1, "z": 2, "Te": 99}]}\n```');
      return { g, spec: c.spec, rows: c.rows, other: other.spec, line, back, ai, kinds: F.TABLE_KINDS.map((k) => k[0]) };
    }""", "\n".join(rows) + "\n")
    assert got["g"] == {"kind": "heatmap", "x": "r", "y": ["z"], "series": None, "error": None, "value": "B"}
    spec = got["spec"]
    assert spec["kind"] == "heatmap" and spec["continuous"] is True and got["rows"] == 20 and "contours" not in spec
    assert spec["x"] == {"field": "r", "title": "r (mm)"} and spec["y"] == {"field": "z", "title": "z (mm)"} and spec["value"] == {"field": "B", "title": "B (mT)"}
    assert spec["data"][:2] == [{"r": 0, "z": 0, "B": 0}, {"r": 0, "z": 10, "B": 2.5}]  # the table's own numbers
    assert spec["table"]["map"] == {"kind": "heatmap", "x": "r", "y": ["z"], "series": None, "error": None, "value": "B"}
    assert got["other"]["value"]["field"] == "Te" and got["other"]["contours"] is True and got["other"]["table"]["map"]["contours"] is True
    assert got["line"]["kind"] == "line" and "value" not in got["line"]            # another kind: the value column is let go
    assert got["back"]["kind"] == "heatmap" and got["back"]["y"] == ["z"] and got["back"]["value"] == "Te"  # a second y column is the value
    assert got["ai"]["map"]["kind"] == "heatmap" and got["ai"]["map"]["value"] == "Te" and "heatmap" in got["kinds"]
    r = draw(page, spec)
    assert r["check"] == {"fixed": [], "open": []} and not layout_problems(page)
    assert len(r["cells"]) == 20 and r["bar"] and _axis(r, "bar")["title"] == "B (mT)"
    assert _axis(r, "x")["title"] == "r (mm)" and all(lb["n"] is not None for lb in _axis(r, "x")["labels"])
    assert len(draw(page, got["other"])["contours"]) > 5
    # columns that are not a grid are not guessed as one
    assert page.evaluate("(t) => window.RBFigures.guessMap(window.RBFigures.parseTable(t)).kind", "a,b,c\n1,2,3\n2,4,5\n3,5,9\n4,9,1\n5,1,2\n") != "heatmap"


def test_the_editors_data_section_maps_a_table_to_the_heatmap(page):
    rows = ["r (mm),z (mm),B (mT),Te (eV)"] + [f"{x},{y},{round(x * 0.5 + y * 0.25, 3)},{round(20 - x * 0.3 + y * 0.1, 2)}" for x in (0, 5, 10, 15, 20) for y in (0, 10, 20, 30)]
    page.evaluate("""async (src) => { window.__ed = await window.RBFigEdit.open('chart', src, { onSave: (out) => { window.__saved = out; } }); }""",
                  json.dumps({"kind": "line", "title": "Field over the channel", "data": [{"x": 1, "y": 2}, {"x": 2, "y": 3}], "x": "x", "y": "y"}))
    try:
        assert page.evaluate("(t) => window.__ed.useTable(t, 'field.csv')", "\n".join(rows) + "\n")
        page.evaluate("() => window.__ed.wait()")
        sheet = page.locator(".fe-sheet, .fe-panel").first
        picks = page.evaluate("() => [...document.querySelectorAll('[data-map]')].map((e) => [e.dataset.map, e.value])")
        assert picks == [["kind", "heatmap"], ["x", "r"], ["y", "z"], ["value", "B"]], picks
        assert sheet.count() >= 0
        # another value column, then contour lines: the preview is the field of that column
        page.evaluate("() => { const s = document.querySelector('[data-map=value]'); s.value = 'Te'; s.dispatchEvent(new Event('change', { bubbles: true })); }")
        page.evaluate("() => window.__ed.wait()")
        assert page.evaluate("() => window.__ed.data().map.value") == "Te"
        assert page.evaluate("() => window.__ed.setMap({ contours: true })")
        page.evaluate("() => window.__ed.wait()")
        src = json.loads(page.evaluate("() => window.__ed.source()"))
        assert src["kind"] == "heatmap" and src["value"]["field"] == "Te" and src["contours"] is True and src["continuous"] is True
        drawn = page.evaluate("""() => { const d = new DOMParser().parseFromString(window.__ed.last().svg, 'image/svg+xml');
          return [d.querySelectorAll('.rb_field_marks path').length, d.querySelectorAll('.rb_contours_marks line').length, d.querySelectorAll('.rb_colorbar_marks path').length]; }""")
        assert drawn[0] == 20 and drawn[1] > 5 and drawn[2] == 1, drawn
        # another kind of chart brings the usual columns back
        assert page.evaluate("() => window.__ed.setMap({ kind: 'line' })")
        assert "value" not in page.evaluate("() => window.__ed.data().map")
    finally:
        page.evaluate("() => window.__ed.close(true)")


# ------------------------------------------------------------------ TIFF and EPS
def _tiff(b):
    from PIL import Image
    im = Image.open(io.BytesIO(b))
    im.load()
    return im


def _png(b):
    from PIL import Image
    return Image.open(io.BytesIO(b)).convert("RGB")


@pytest.mark.parametrize("kind, spec", [("chart", LINE), ("chart", {**FIELD, "contours": True}), ("diagram", PIPE)])
def test_save_tiff_and_save_eps_for_natures_single_column(page, kind, spec):
    import ps_mini
    labels = ["Save PNG", "Save TIFF", "Save EPS"]
    assert [s for s in page.evaluate("(k) => window.RBBlocks.get(k).save.map((s) => s.label)", kind) if s.startswith("Save")] == ["Save SVG"] + labels
    got = page.evaluate(SAVE, [kind, json.dumps(spec), {"venue": "nature", "col": "single"}, labels])
    assert sorted(got) == ["eps", "png", "tif"], sorted(got)
    # ---- the TIFF: 89 mm at 600 DPI is 2102 pixels; RGB, LZW, the resolution written in; the PNG's own pixels
    im, png = _tiff(base64.b64decode(got["tif"])), _png(base64.b64decode(got["png"]))
    assert im.size[0] == 2102 and im.mode == "RGB" and im.info["compression"] == "tiff_lzw"
    assert im.info["dpi"] == (600.0, 600.0) and im.tag_v2[296] == 2  # dots per inch
    assert im.size == png.size
    import numpy as np
    a, b = np.asarray(im).astype(int), np.asarray(png).astype(int)
    assert np.abs(a - b).mean() < 0.5 and (a.min(axis=2) < 128).sum() > 1000  # the same picture, with ink in it
    assert len(base64.b64decode(got["tif"])) < 0.5 * im.size[0] * im.size[1] * 3  # compressed
    # ---- the EPS: the print size, vectors, no picture inside
    eps = base64.b64decode(got["eps"])
    text, bb, hi = ps_mini.header(eps)
    assert bb[:2] == [0, 0] and abs(hi[2] - 89 / 25.4 * 72) < 0.6 and bb[2] == math.ceil(hi[2] - 1e-6) and bb[3] == math.ceil(hi[3] - 1e-6)
    assert abs(hi[3] / hi[2] - im.size[1] / im.size[0]) < 0.01  # the same shape as the picture
    assert not re.search(r"\b(image|colorimage)\b", text) and "%%LanguageLevel: 2" in text
    pdf, ps = ps_mini.render(eps)
    assert ps.counts.get("stroke", 0) >= 3 and ps.counts.get("fill", 0) >= 5 and ps.counts["lineto"] > 50, ps.counts
    assert len(re.findall(r"^/g\d+\{", text, re.M)) >= 10  # the words as outlines
    if kind == "chart" and spec is not LINE:
        assert ps.counts["fill"] > NX * NY  # every cell of the field is a path of its own
    # what the interpreter draws from it is the figure: the same ink as the picture, at its scale
    import pypdfium2 as pdfium
    doc = pdfium.PdfDocument(pdf)
    drawn = np.asarray(doc[0].render(scale=im.size[0] / hi[2] / 4).to_pil().convert("RGB")).astype(int)
    doc.close()
    small = np.asarray(im.resize((drawn.shape[1], drawn.shape[0]))).astype(int)
    assert np.abs(drawn - small).mean() < 6, np.abs(drawn - small).mean()


def test_without_a_target_the_files_are_the_figure_at_its_own_size(page):
    import ps_mini
    got = page.evaluate(SAVE, ["chart", json.dumps(LINE), None, ["Save TIFF", "Save EPS"]])
    im = _tiff(base64.b64decode(got["tif"]))
    _, bb, hi = ps_mini.header(base64.b64decode(got["eps"]))
    assert im.info["dpi"][0] >= 150 and abs(im.size[0] / im.info["dpi"][0] * 72 - hi[2]) < 1.5  # the same width in inches
    assert abs(im.size[1] / im.size[0] - hi[3] / hi[2]) < 0.01


def test_the_editor_saves_tiff_and_eps_and_an_eps_says_what_it_made_solid(page):
    import ps_mini
    span = {**LINE, "annotations": [{"from": 600, "to": 1000, "label": "Tested range"}]}
    got = page.evaluate(r"""async (src) => {
      const B = window.RBBlocks, real = B.saveFile, rb = window.__rb, toast = rb.toast, got = { said: [] };
      B.saveFile = async (name, type, data) => { const blob = data instanceof Blob ? data : new Blob([data], { type }); const a = new Uint8Array(await blob.arrayBuffer());
        let s = ''; for (let i = 0; i < a.length; i += 8192) s += String.fromCharCode.apply(null, a.subarray(i, i + 8192)); got[name.split('.').pop()] = btoa(s); got.name = name; };
      rb.toast = (m) => got.said.push(m);
      const ed = await window.RBFigEdit.open('chart', src, {});
      try {
        ed.set({ size: { preset: 'nat1', w: 89, unit: 'mm' } });
        await ed.wait();
        got.buttons = [...document.querySelectorAll('.fe-exp button')].map((b) => b.textContent);
        for (const b of document.querySelectorAll('.fe-exp button')) if (b.textContent === 'TIFF' || b.textContent === 'EPS') b.click();
        for (let i = 0; i < 300 && !(got.tif && got.eps); i++) await new Promise((r) => setTimeout(r, 50));
        // what the editor says about the EPS can come a moment after it hands the file over (seen in WebKit on a busy
        // machine: the list was still empty when the real toast was put back), so it is waited for as well
        for (let i = 0; i < 100 && !got.said.length; i++) await new Promise((r) => setTimeout(r, 50));
      } finally { ed.close(true); B.saveFile = real; rb.toast = toast; }
      return got;
    }""", json.dumps(span))
    assert got["buttons"] == ["SVG (vector)", "PNG", "PDF", "TIFF", "EPS", "Copy as image"]
    im = _tiff(base64.b64decode(got["tif"]))
    assert im.size[0] == 2102 and im.info["dpi"] == (600.0, 600.0)
    eps = base64.b64decode(got["eps"])
    text, bb, hi = ps_mini.header(eps)
    assert abs(hi[2] - 89 / 25.4 * 72) < 0.05 and "image" not in text
    ps_mini.render(eps)
    # the shaded span is see-through on screen: the EPS makes it solid and says so
    assert any("no see-through colours" in s and "made solid" in s for s in got["said"]), got["said"]
