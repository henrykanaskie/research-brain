"""Charts that tell the truth and diagrams you can read (static/figures.js), in Chromium and WebKit:

- categories keep the data's order (or a known sequence's: before/after, months, low/medium/high, "Site 2" before
  "Site 10"), never alphabetical: a before/after slope chart drew every gain as a fall;
- arithmetic a small model writes where a number goes (1/298, np.log(0.012), 2**3, a LaTeX backslash in a
  diagram label) is read, never run;
- a chart whose numbers aren't there fails with a message the AI can act on instead of an empty "0.000000" frame;
- a diagram too dense for the chat is shown as a marked overview to open larger, never with unreadable text.

Run:  python -m pytest -q tests/e2e/test_chart_correctness_e2e.py
"""
from __future__ import annotations

import json

import pytest

pytest.importorskip("playwright.sync_api")
from playwright.sync_api import sync_playwright  # noqa: E402

from rb_testserver import run_server  # noqa: E402


@pytest.fixture(scope="module")
def srv(tmp_path_factory):
    vault = tmp_path_factory.mktemp("chartfix") / "vault"
    with run_server(vault, env={"RB_WATCH": "0", "RB_CITES_ON_IMPORT": "0"}) as s:
        yield s



def _wait(page, expr, timeout=20_000):
    """page.wait_for_function, by polling page.evaluate: WebKit can stop honouring bypass_csp after a reload, and
    wait_for_function evaluates its string with eval, which the app's CSP refuses (evaluate is not affected)."""
    import time as _t
    end = _t.monotonic() + timeout / 1000
    while True:
        if page.evaluate(f"() => !!({expr})"):
            return
        if _t.monotonic() > end:
            raise AssertionError(f"timed out waiting for: {expr}")
        page.wait_for_timeout(100)

@pytest.fixture(scope="module", params=["chromium", "webkit"])
def page(request, srv):
    with sync_playwright() as pw:
        try:
            b = getattr(pw, request.param).launch()
        except Exception as e:  # noqa: BLE001
            pytest.skip(f"no {request.param} for Playwright: {str(e).splitlines()[0]}")
        ctx = b.new_context(viewport={"width": 1300, "height": 900}, service_workers="block", bypass_csp=True)  # wait_for_function evaluates strings; CSP is checked in test_csp_e2e.py
        p = ctx.new_page()
        p.goto(srv.base + "/")
        _wait(p, "window.RBFigures && window.__rb && window.__rb.S")
        yield p
        b.close()


def _order(page, spec, channel="x"):
    """The category order the simple spec's expansion gives an axis (the first layer that encodes it)."""
    return page.evaluate("""([spec, ch]) => { const F = window.RBFigures;
      const e = F.expandSimple(spec, F.theme(false), 500).vl;
      const l = (e.layer || [e]).find((x) => x.encoding && x.encoding[ch] && Array.isArray(x.encoding[ch].sort));
      return l ? l.encoding[ch].sort : null; }""", [spec, channel])


def _rows(cats, field="g"):
    return [{field: c, "v": i + 1} for i, c in enumerate(cats)]


CASES = [
    (["After", "Before"], ["Before", "After"]),
    (["post", "pre"], ["pre", "post"]),
    (["Mar", "Jan", "Feb"], ["Jan", "Feb", "Mar"]),
    (["High", "Low", "Medium"], ["Low", "Medium", "High"]),
    (["Q3", "Q1", "Q4", "Q2"], ["Q1", "Q2", "Q3", "Q4"]),
    (["Site 10", "Site 2", "Site 1"], ["Site 1", "Site 2", "Site 10"]),
    (["Treatment", "Control"], ["Control", "Treatment"]),
    (["Zebra", "Apple", "Mango"], ["Zebra", "Apple", "Mango"]),  # no known order: the data's own, not alphabetical
]


@pytest.mark.parametrize("given,want", CASES)
def test_categories_keep_the_data_or_natural_order(page, given, want):
    assert _order(page, {"kind": "bar", "data": _rows(given), "x": "g", "y": "v"}) == want


def test_series_colours_and_offsets_follow_the_same_order(page):
    rows = [{"site": s, "phase": p, "n": 1} for s in ("B", "A") for p in ("After", "Before")]
    vl = page.evaluate("""(spec) => { const F = window.RBFigures; return F.expandSimple(spec, F.theme(false), 500).vl; }""",
                       {"kind": "grouped", "data": rows, "x": "site", "y": "n", "series": "phase"})
    enc = vl["layer"][0]["encoding"]
    assert enc["color"]["sort"] == ["Before", "After"] and enc["color"]["scale"]["domain"] == ["Before", "After"]
    assert enc["xOffset"]["sort"] == ["Before", "After"]
    assert enc["x"]["sort"] == ["B", "A"]  # sites in the data's order


def test_a_vega_lite_slope_chart_with_an_annotation_draws_before_then_after(page):
    """The judge's case: a slope chart from before to after with an annotation layer of its own field. Vega-Lite
    merged the layers' domains and drew After first, so every gain looked like a fall."""
    spec = {"kind": "line", "title": "Richness rose", "data": [
        {"phase": "Before", "site": "S1", "n": 12}, {"phase": "After", "site": "S1", "n": 18},
        {"phase": "Before", "site": "S2", "n": 9}, {"phase": "After", "site": "S2", "n": 13}],
        "x": "phase", "y": "n", "series": "site", "annotations": [{"x": "After", "y": 17, "label": "gain"}]}
    full = {"$schema": "https://vega.github.io/schema/vega-lite/v6.json", "data": {"values": spec["data"]}, "layer": [
        {"mark": "line", "encoding": {"x": {"field": "phase", "type": "nominal"}, "y": {"field": "n", "type": "quantitative"},
                                      "color": {"field": "site", "type": "nominal"}}},
        {"data": {"values": [{"a": "After", "b": 17, "t": "gain"}]}, "mark": "text",
         "encoding": {"x": {"field": "a", "type": "nominal"}, "y": {"field": "b", "type": "quantitative"}, "text": {"field": "t"}}}]}
    for s in (spec, full):
        page.evaluate("""(spec) => { const S = window.__rb.S; S.chat = [{role: 'user', content: 'q'},
          {role: 'assistant', content: '```chart\\n' + JSON.stringify(spec) + '\\n```'}]; window.__rb.renderChat();
          if (document.querySelector('#chat').hidden) document.querySelector('#btn-chat').click(); }""", s)
        _wait(page, "document.querySelector('#chat-log .rb-chart svg')", 20_000)
        labels = page.evaluate("""() => [...document.querySelectorAll('#chat-log .rb-chart .role-axis-label text')]
          .map((t) => t.textContent).filter((x) => x === 'Before' || x === 'After')""")
        assert labels[:2] == ["Before", "After"], labels


def test_arithmetic_and_backslashes_from_small_models_are_read(page):
    out = page.evaluate("""() => { const F = window.RBFigures;
      const c = F.parseJSON('{"kind": "line", "data": [{"x": 1/298, "y": np.log(0.012)}, {"x": 2**3, "y": math.exp(-1)}, {"x": 3e-4, "y": -np.sqrt(4)}]}', 'chart');
      const d = F.parseJSON('{"nodes": [{"id": "a", "label": "$\\\\mathrm{conc}<5\\\\,ng/\\\\\\\\mu L$"}], "edges": []}', 'diagram');
      const r = F.cleanRows([{"v": "np.log(2)"}, {"v": "2-3"}, {"v": "1/2"}]).rows;
      return { c: c.data, label: d.nodes[0].label, r }; }""")
    xs = [p["x"] for p in out["c"]]
    ys = [p["y"] for p in out["c"]]
    assert xs[0] == pytest.approx(1 / 298) and xs[1] == 8 and xs[2] == pytest.approx(3e-4)
    assert ys[0] == pytest.approx(-4.4228, abs=1e-3) and ys[1] == pytest.approx(0.36788, abs=1e-4) and ys[2] == -2
    assert "mathrm" in out["label"] and "mu" in out["label"]
    assert out["r"][0]["v"] == pytest.approx(0.6931, abs=1e-3)
    assert out["r"][1]["v"] == "2-3" and out["r"][2]["v"] == "1/2"  # labels stay labels


@pytest.mark.parametrize("spec,message", [
    ({"kind": "bar", "data": [{"x": "Elbe", "y": [1, 2, 3]}, {"x": "Oder", "y": [4, 5, 6]}], "x": "x", "y": "y"}, "holds lists"),
    ({"kind": "bar", "data": [{"x": "a", "y": 0}, {"x": "b", "y": 0}, {"x": "c", "y": 0}], "x": "x", "y": "y"}, "every value"),
    ({"kind": "line", "data": [{"x": 1, "y": 2}], "x": "x", "y": "y"}, "at least two points"),
    ({"kind": "bar", "data": [{"x": "a", "y": "n/a"}, {"x": "b", "y": "unknown"}], "x": "x", "y": "y"}, "no numbers"),
    ({"mark": "bar", "data": {"values": [{"g": "a", "v": [1, 2]}]}, "encoding": {"x": {"field": "g", "type": "nominal"},
                                                                                "y": {"field": "v", "type": "quantitative"}}}, "holds lists"),
])
def test_charts_without_real_numbers_fail_with_a_reason(page, spec, message):
    err = page.evaluate("""(spec) => { const F = window.RBFigures; try { F.checkChart(spec);
        if (F.isSimple(spec)) F.expandSimple(spec, F.theme(false), 500); return null; } catch (e) { return e.message; } }""", spec)
    assert err and message in err, err


def test_a_good_chart_still_draws(page):
    ok = page.evaluate("""() => { const F = window.RBFigures; const s = {"kind": "bar", "data": [{"x": "a", "y": 0}, {"x": "b", "y": 3}], "x": "x", "y": "y"};
      F.checkChart(s); F.expandSimple(s, F.theme(false), 500); return true; }""")
    assert ok


def test_a_dense_diagram_is_a_marked_overview_and_text_is_never_tiny(page):
    """In a narrow chat, a diagram is fitted only while its smallest words stay 10 px on screen; denser than that
    it is shown as an overview, marked as one, that opens larger."""
    nodes = [{"id": f"n{i}", "label": f"Step {i} of a long protocol", "group": "g1" if i < 6 else "g2"} for i in range(12)]
    edges = [{"from": f"n{i}", "to": f"n{i + 1}", "label": "then"} for i in range(11)] + [{"from": "n2", "to": "n9"}, {"from": "n4", "to": "n11"}]
    d = {"title": "A wide one", "direction": "right", "nodes": nodes, "edges": edges,
         "groups": [{"id": "g1", "label": "Prepare"}, {"id": "g2", "label": "Measure"}]}
    page.set_viewport_size({"width": 900, "height": 900})
    page.evaluate("""(d) => { const S = window.__rb.S; S.chat = [{role: 'user', content: 'q'},
      {role: 'assistant', content: '```diagram\\n' + JSON.stringify(d) + '\\n```'}]; window.__rb.renderChat();
      if (document.querySelector('#chat').hidden) document.querySelector('#btn-chat').click(); }""", d)
    _wait(page, "document.querySelector('#chat-log .rb-diagram svg')", 20_000)
    info = page.evaluate("""() => { const b = document.querySelector('#chat-log .rb-diagram');
      const texts = [...b.querySelectorAll('svg text')].filter((t) => t.getBoundingClientRect().height > 0 && !t.closest('tspan'));
      const sizes = texts.map((t) => parseFloat(getComputedStyle(t).fontSize) * Number(b.dataset.scale));
      return { overview: b.dataset.overview || null, scale: Number(b.dataset.scale), minPx: Math.min(...sizes),
               tag: (b.querySelector('.rb-overview-tag') || {}).textContent || '' }; }""")
    if info["overview"]:
        assert "open larger" in info["tag"].lower(), info
    else:
        assert info["minPx"] >= 9.9, info  # fitted, readable
    page.set_viewport_size({"width": 1300, "height": 900})


# ---------------------------------------------------------------- found in the Windows click-through of 2.5.0
def test_saved_file_names_keep_the_words_around_a_dash(page):
    names = page.evaluate("""() => { const F = window.RBFigures;
      return ['Dose–response of the new compound', 'Before — after', 'A − B'].map((t) => F.slug({title: t}, 'chart')); }""")
    assert names == ["Dose-response-of-the-new-compound", "Before-after", "A-B"], names


def _draw(page, spec):
    page.evaluate("""(spec) => { const S = window.__rb.S; S.chat = [{role: 'user', content: 'q'},
      {role: 'assistant', content: '```chart\\n' + JSON.stringify(spec) + '\\n```'}]; window.__rb.renderChat();
      if (document.querySelector('#chat').hidden) document.querySelector('#btn-chat').click(); }""", spec)
    _wait(page, "document.querySelector('#chat-log .rb-chart svg')", 20_000)
    page.wait_for_timeout(400)


def test_an_annotation_label_stays_inside_the_plot_after_a_zoom(page):
    """A line's label reads away from the nearer edge wherever the line is drawn: after a drag-zoom brought the
    IC50 line near the right edge, its label ran off the chart ("IC50 ~ 3. (log-inte")."""
    spec = {"kind": "line", "title": "Dose response", "data": [{"dose": d, "v": v} for d, v in
            [(0.1, 98), (0.3, 95), (1, 81), (3, 52), (10, 23), (30, 9)]], "x": {"field": "dose", "log": True}, "y": "v",
            "annotations": [{"x": 3.2, "label": "IC50 about 3.2 uM (log-interpolated)"}]}
    _draw(page, spec)
    svg = page.locator("#chat-log .rb-chart svg").first
    box = svg.bounding_box()
    x0, y0 = box["x"] + box["width"] * 0.45, box["y"] + box["height"] * 0.5
    page.mouse.move(x0, y0); page.mouse.down(); page.mouse.move(x0 + box["width"] * 0.25, y0, steps=8); page.mouse.up()
    page.wait_for_timeout(400)
    edges = page.evaluate("""() => { const svg = document.querySelector('#chat-log .rb-chart svg'); const sb = svg.getBoundingClientRect();
      return [...svg.querySelectorAll('text')].filter((t) => /IC50/.test(t.textContent) && t.getBoundingClientRect().width > 0)
        .map((t) => { const r = t.getBoundingClientRect(); return [r.left - sb.left, r.right - sb.left, sb.width]; }); }""")
    assert edges, "the label is drawn"
    for left, right, width in edges:
        assert left >= -1 and right <= width + 1, edges


def test_value_labels_on_grouped_bars_never_collide(page):
    """Three models under each task with the values printed on the bars: the labels stand upright when they don't
    fit across their bar, so no two overlap."""
    rows = [{"model": m, "task": t, "acc": a} for (m, t, a) in [
        ("ResNet-50", "ImageNet", 76.1), ("ViT-B", "ImageNet", 81.8), ("ConvNeXt-T", "ImageNet", 82.1),
        ("ResNet-50", "CIFAR-10", 93.0), ("ViT-B", "CIFAR-10", 98.1), ("ConvNeXt-T", "CIFAR-10", 97.9),
        ("ResNet-50", "iNat", 61.2), ("ViT-B", "iNat", 68.4), ("ConvNeXt-T", "iNat", 70.3)]]
    spec = {"$schema": "https://vega.github.io/schema/vega-lite/v5.json", "width": 320, "height": 240, "data": {"values": rows},
            "encoding": {"x": {"field": "task", "type": "nominal"}, "xOffset": {"field": "model"},
                         "y": {"field": "acc", "type": "quantitative"}, "color": {"field": "model", "type": "nominal"}},
            "layer": [{"mark": "bar"}, {"mark": {"type": "text", "dy": -5, "fontSize": 11}, "encoding": {"text": {"field": "acc", "format": ".1f"}}}]}
    page.set_viewport_size({"width": 900, "height": 900})
    _draw(page, spec)
    res = page.evaluate("""() => { const svg = document.querySelector('#chat-log .rb-chart svg');
      const ts = [...svg.querySelectorAll('text')].filter((t) => /^\\d+\\.\\d$/.test(t.textContent) && getComputedStyle(t).opacity !== '0' && t.getAttribute('opacity') !== '0').map((t) => t.getBoundingClientRect());
      let hits = 0; for (let i = 0; i < ts.length; i++) for (let j = i + 1; j < ts.length; j++) { const a = ts[i], b = ts[j];
        if (a.left < b.right - 0.5 && b.left < a.right - 0.5 && a.top < b.bottom - 0.5 && b.top < a.bottom - 0.5) hits++; }
      return { labels: ts.length, overlaps: hits }; }""")
    page.set_viewport_size({"width": 1300, "height": 900})
    assert res["overlaps"] == 0, res


BIRDS = {"kind": "line", "title": "Bird species richness rose at all 8 restored wetland sites",
         "subtitle": "Species counted before vs after restoration; one line per site, dashed mean",
         "data": [r for i, (b, a) in enumerate([(12, 18), (9, 13), (15, 17), (7, 12), (11, 16), (14, 19), (8, 11), (10, 15)], 1)
                  for r in ({"phase": "Before", "site": f"Site {i}", "species": b}, {"phase": "After", "site": f"Site {i}", "species": a})],
         "x": {"field": "phase", "title": "Survey period"}, "y": {"field": "species", "title": "Species richness", "unit": "species"},
         "series": "site", "annotations": [{"x": "After", "y": 17, "label": "Site 3: smallest gain (+2)"}], "size": "single"}


def test_a_point_label_on_the_last_category_stays_whole_at_chat_width(page):
    """Claude's real bird counts (Round 5): a highlighted point on "After", the right-most category. Its label was
    left-aligned from the right edge and cut off ("Site 3: smalle"); it now reads leftwards (or wraps) and every word
    is inside the chart, with no text overlapping other text."""
    _draw(page, BIRDS)
    got = page.evaluate("""() => { const svg = document.querySelector('#chat-log .rb-chart svg'), sb = svg.getBoundingClientRect();
      const ts = [...svg.querySelectorAll('text')].filter((t) => t.getBoundingClientRect().width > 0);
      const lab = ts.filter((t) => /Site 3|smallest|gain/.test(t.textContent));
      const boxes = lab.map((t) => { const r = t.getBoundingClientRect(); return [r.left - sb.left, r.right - sb.left, sb.width]; });
      return { text: lab.map((t) => t.textContent).join(' '), boxes, w: sb.width }; }""")
    assert "smallestgain(+2)" in got["text"].replace(" ", ""), got  # wrapped lines join without a space
    for left, right, width in got["boxes"]:
        assert left >= -1 and right <= width + 1, got


# ---------------------------------------------------------------- chart drawing bugs found in the audit of 2.8.8
LOOKS_CASES = {c["id"]: json.loads(c["src"]) for c in json.loads(
    (__import__("pathlib").Path(__file__).parent / "figure_looks_cases.json").read_text(encoding="utf-8")) if c["lang"] == "chart"}

# what a drawn chart holds: its marks' colours and boxes, and its words by role
MARKS = r"""() => { const svg = document.querySelector('#chat-log .rb-chart svg'), sb = svg.getBoundingClientRect();
  const box = (e) => { const r = e.getBoundingClientRect(); return { x: r.left - sb.left, r: r.right - sb.left, y: r.top - sb.top, b: r.bottom - sb.top, w: r.width, h: r.height }; };
  const paint = (e, k) => { const c = getComputedStyle(e)[k]; return c && c !== 'none' ? c : null; };
  const of = (sel, k) => [...svg.querySelectorAll(sel)].filter((e) => { const r = e.getBoundingClientRect(); return r.width > 0 || r.height > 0; }).map((e) => ({ c: paint(e, k), ...box(e) }));
  const words = (sel) => [...svg.querySelectorAll(sel)].filter((t) => t.getBoundingClientRect().width > 0 && getComputedStyle(t).opacity !== '0').map((t) => ({ s: t.textContent, ...box(t) }));
  return { w: sb.width, h: sb.height, lines: of('.mark-line.role-mark path', 'stroke'), areas: of('.mark-area.role-mark path', 'fill'), bars: of('.mark-rect.role-mark path', 'fill'),
    rules: of('.mark-rule.role-mark line', 'stroke'), points: of('.mark-symbol.role-mark path', 'fill'), legend: words('.role-legend-label text'),
    legendTitle: words('.role-legend-title text'), axis: words('.role-axis-label text'), axisTitle: words('.role-axis-title text'),
    marks: words('.mark-text.role-mark text'), titles: words('.role-title-text text'), all: words('text') }; }"""


def _marks(page, spec):
    _draw(page, spec)
    return page.evaluate(MARKS)


def test_bands_under_lines_keep_each_series_colour(page):
    """Lines with an error column: the band under each line was coloured by a scale of its own without a type, a
    pale single-colour ramp, and took the lines' colours with it. Each band is its line's colour (a dense series has
    a band; sparse points have capped error bars, in their line's colour too)."""
    case = LOOKS_CASES["line-series-error-band"]
    gases = list(dict.fromkeys(r["gas"] for r in case["data"]))
    dense = {**case, "data": [{"V": 150 + 5 * i, "eta": round(20 + 3 * k + 0.4 * i, 2), "err": 1.2, "gas": g} for k, g in enumerate(gases) for i in range(40)]}
    plain = {**dense, "data": [{k: v for k, v in r.items() if k != "err"} for r in dense["data"]]}  # the same lines, no error column
    want = [x["c"] for x in _marks(page, plain)["lines"]]
    assert len(set(want)) == 3, want
    for kind in ("line", "area"):
        m = _marks(page, {**dense, "kind": kind})
        lines, bands = [x["c"] for x in m["lines"]], {x["c"] for x in m["areas"]}
        assert lines == want, (kind, lines, want)  # the palette's colours, not a pale ramp
        assert bands == set(lines), (kind, bands, lines)
    m = _marks(page, case)  # a few points a series: a bar on each
    assert not m["areas"] and {x["c"] for x in m["rules"]} == set(want), (m["areas"], m["rules"], want)


def test_a_linear_fit_on_log_axes_follows_the_points(page):
    """A straight line fitted to the plain numbers runs below zero, which a log axis can't draw: every point sat on
    the top edge. On log axes the fit is the straight line of that plot (a power law)."""
    m = _marks(page, LOOKS_CASES["scatter-fit-log-axes"])
    ys = [(p["y"] + p["b"]) / 2 for p in m["points"]]
    assert len(ys) == 8 and max(ys) - min(ys) > 0.4 * m["h"], ys
    fit = max(m["lines"], key=lambda x: x["w"])
    assert fit["h"] > 0.4 * m["h"] and fit["w"] > 0.4 * m["w"], fit  # the dashed line runs through them, corner to corner
    r2 = [t["s"] for t in m["all"] if "R²" in t["s"]]
    assert r2 and float(r2[0].split("=")[1]) > 0.95, r2


def test_nine_series_have_a_legend_and_nine_colours(page):
    m = _marks(page, LOOKS_CASES["line-nine-series"])
    names = [t["s"] for t in m["legend"]]
    assert sorted(names) == sorted(["Xenon", "Krypton", "Argon", "Neon", "Helium", "Iodine", "Bismuth", "Zinc", "Magnesium"]), names
    assert all(t["x"] >= 0 and t["r"] <= m["w"] + 1 for t in m["legend"]), m["legend"]  # in rows that fit across the figure
    assert len({x["c"] for x in m["lines"]}) == 9, [x["c"] for x in m["lines"]]


@pytest.mark.parametrize("kind", ["grouped", "hbar"])
def test_error_bars_on_grouped_bars_stand_on_their_own_bar(page, kind):
    m = _marks(page, {**LOOKS_CASES["grouped-bars-error"], "kind": kind})
    a, b = ("y", "b") if kind == "hbar" else ("x", "r")
    bars = sorted((x[a] + x[b]) / 2 for x in m["bars"] if x["c"] != "rgb(0, 0, 0)" and x["w"] > 12 and x["h"] > 12)
    stems = sorted((x[a] + x[b]) / 2 for x in m["rules"] if (x["w"] if kind == "hbar" else x["h"]) > 4)
    assert len(bars) == 9 and len(stems) == 9, (len(bars), len(stems))
    assert all(abs(p - q) <= 1 for p, q in zip(bars, stems)), list(zip(bars, stems))
    # and each group of bars is centred on its label
    labels = sorted((t[a] + t[b]) / 2 for t in m["axis"] if t["s"] in ("Xenon", "Krypton", "Argon"))
    assert all(abs(sum(bars[i * 3:i * 3 + 3]) / 3 - labels[i]) <= 1.5 for i in range(3)), (bars, labels)


def test_a_category_written_with_a_unit_stays_as_written(page):
    """"300 V", "400 V" naming series or bars were read as the numbers 300, 400: the legend said 300 with no unit."""
    rows = [{"V": v, "gas": g, "I": i} for g, vals in (("Xenon", [1.2, 1.9, 2.4]), ("Krypton", [1.0, 1.5, 2.1]))
            for v, i in zip(("500 V", "300 V", "400 V"), vals)]
    m = _marks(page, {"kind": "grouped", "data": rows, "x": "gas", "y": {"field": "I", "title": "Beam current", "unit": "A"}, "series": "V"})
    assert [t["s"] for t in m["legend"]] == ["300 V", "400 V", "500 V"], m["legend"]
    m = _marks(page, {"kind": "bar", "data": [r for r in rows if r["gas"] == "Xenon"], "x": "V", "y": "I"})
    assert [t["s"] for t in m["axis"] if t["s"].endswith("V")] == ["300 V", "400 V", "500 V"], m["axis"]
    # series that are bare numbers get a legend title (300, 400: of what?); a column of numbers written with one unit,
    # drawn as numbers, has the unit in its axis title
    m = _marks(page, {"kind": "grouped", "data": [{**r, "V": int(r["V"][:3])} for r in rows], "x": "gas", "y": "I", "series": {"field": "V", "title": "Voltage", "unit": "V"}})
    assert [t["s"] for t in m["legendTitle"]] == ["Voltage (V)"], m["legendTitle"]
    m = _marks(page, {"kind": "scatter", "data": [{"t": f"{k} ms", "n": k * k} for k in (1, 2, 3, 5, 8)], "x": {"field": "t", "title": "Latency"}, "y": "n"})
    assert "Latency (ms)" in [t["s"] for t in m["axisTitle"]], m["axisTitle"]


def test_value_labels_are_written_as_plain_numbers(page):
    rows = [{"t": "SPT-100", "isp": 1540}, {"t": "PPS-1350", "isp": 1660.5}, {"t": "BHT-600", "isp": 1495}, {"t": "H6", "isp": 2010.5}]
    for kind in ("bar", "hbar"):
        m = _marks(page, {"kind": kind, "data": rows, "x": "t", "y": "isp"})
        labels = [t["s"] for t in m["marks"]]
        assert sorted(labels) == ["1,495", "1,540", "1,661", "2,011"], (kind, labels)  # was 1.54e+3
        # none cut off at the figure's edge, nor the axis's last label
        assert all(t["x"] >= -0.5 and t["r"] <= m["w"] + 0.5 and t["y"] >= -0.5 and t["b"] <= m["h"] + 0.5 for t in m["all"]), (kind, m["all"])
    m = _marks(page, {"kind": "bar", "data": [{"t": "a", "v": 0.52}, {"t": "b", "v": 12.25}, {"t": "c", "v": 3}], "x": "t", "y": "v"})
    assert sorted(t["s"] for t in m["marks"]) == ["0.52", "12.25", "3"], m["marks"]


def test_a_histogram_labels_round_values_and_counts_every_row_once(page):
    import random
    rnd = random.Random(3)
    rows = [{"d": round(rnd.gauss(21.5, 4.2), 2)} for _ in range(240)]
    m = _marks(page, {"kind": "histogram", "data": rows, "x": {"field": "d", "title": "Grain diameter", "unit": "µm"}})
    bars = [x for x in m["bars"] if x["w"] > 3 and x["w"] < m["w"] / 3]
    xs = sorted(round(x["x"]) for x in bars)
    assert len(xs) == len(set(xs)) and len(xs) >= 8, xs  # one bar a bin (the tooltip's own bins split some in two)
    ticks = [t for t in m["axis"] if abs(t["y"] - max(t["y"] for t in m["axis"])) < 3]  # the x axis's labels
    assert 3 <= len(ticks) <= len(xs) / 2 + 1, [t["s"] for t in ticks]  # not one at every bin's edge
    total = page.evaluate("""async (spec) => { const F = window.RBFigures; const v = await F.vegaView(spec, F.theme(false), 'none', 520); await v.runAsync();
      const names = Object.keys(v.getState({ data: () => true, signals: () => false }).data);
      for (const n of names) { const d = v.data(n); if (d.length && d[0].__count !== undefined) return d.reduce((a, r) => a + r.__count, 0) + ':' + d.length; } return null; }""",
                          {"kind": "histogram", "data": rows, "x": "d"})
    assert total == f"240:{len(xs)}", total


def test_a_heatmap_writes_its_legend_title_as_maths_and_its_numbers_inside_their_cells(page):
    rows = [{"V": v, "B": b, "g": round(1000 + 37.5 * i * (j + 1) + 0.5 * ((i + j) % 2), 1)} for i, v in enumerate(range(200, 700, 50)) for j, b in enumerate([10, 15, 20, 25])]
    spec = {"kind": "heatmap", "data": rows, "x": "V", "y": "B", "value": {"field": "g", "title": "Growth rate", "unit": "s^-1"}}
    for n in (10, 4):  # ten columns (numbers that can't fit are left to the tooltip), four in a wide chat (they fit)
        page.evaluate("(w) => document.documentElement.style.setProperty('--chat-w', w + 'px')", 620 if n == 4 else 380)
        m = _marks(page, {**spec, "data": [r for r in rows if r["V"] < 200 + 50 * n]})
        assert [t["s"] for t in m["legendTitle"]] == ["Growth rate (s⁻¹)"], m["legendTitle"]
        cells = [x for x in m["bars"] if 8 < x["w"] < m["w"] / 2 and x["h"] > 8]
        assert len(cells) == n * 4, len(cells)
        for t in m["marks"]:
            assert "e+" not in t["s"], t
            home = [c for c in cells if c["x"] <= (t["x"] + t["r"]) / 2 <= c["r"] and c["y"] <= (t["y"] + t["b"]) / 2 <= c["b"]]
            assert home and t["x"] >= home[0]["x"] - 1 and t["r"] <= home[0]["r"] + 1, (n, t, home)
        if n == 4:
            assert len(m["marks"]) == 16, m["marks"]
    page.evaluate("() => document.documentElement.style.removeProperty('--chat-w')")


def test_panels_are_lettered_in_every_look(page):
    panel = lambda title, f: {"title": title, "data": {"values": [{"z": z, f: v} for z, v in zip(range(0, 30, 5), (3, 6, 14, 22, 17, 9))]},  # noqa: E731
                              "mark": "line", "encoding": {"x": {"field": "z", "type": "quantitative"}, "y": {"field": f, "type": "quantitative"}}}
    spec = {"hconcat": [panel("Electron temperature", "Te"), panel("Plasma density", "n")]}
    was = page.evaluate("window.RBLooks.current()")
    try:
        for look in ("presentation", "paper", "minimal", "expressive"):
            page.evaluate("(l) => window.RBLooks.setDefault(l)", look)
            _wait(page, f"window.RBLooks.current() === '{look}'")
            m = _marks(page, spec)
            titles = [" ".join(t["s"].split()) for t in m["titles"]]
            assert titles == ["a Electron temperature", "b Plasma density"], (look, titles)
            assert all(t["x"] >= 0 and t["r"] <= m["w"] + 1 for t in m["titles"]), (look, m["titles"])
    finally:
        page.evaluate("(l) => window.RBLooks.setDefault(l)", was)
