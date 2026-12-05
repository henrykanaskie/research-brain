"""The figure check (static/figures.js): after a chart is built and before it is shown or saved, the app checks it
and repairs what needs no AI, in Chromium and WebKit, in every style. It is always on and uses no model.

It catches a placeholder title ("Chart of results", "X", "Val"), a number axis without units, more series than the
palette has colours, text that overlaps, is cut off or cut short, text under 6 pt at the size the figure is for, and
series that print as the same grey. It repairs what it can (drops a placeholder title, turns category labels, wraps a
legend into rows, takes off value labels that collide, enlarges small text, gives filled series colours that print
as different greys) and shows what is left as a small status chip under the figure, the list on hover and a click.

Also here: every series has its own dash and marker, so series are told apart without colour; error bars are capped
bars on sparse points and a band along a dense series.

Run:  python -m pytest -q tests/e2e/test_figure_check_e2e.py
"""
from __future__ import annotations

import json
import math
import time
from pathlib import Path

import pytest

pytest.importorskip("playwright.sync_api")
from playwright.sync_api import sync_playwright  # noqa: E402

from rb_testserver import run_server  # noqa: E402
from test_figure_layout_e2e import CHECK  # noqa: E402  (text overlap, clipping and size, measured in the page)

HERE = Path(__file__).parent
LOOKS = ["presentation", "paper", "minimal", "expressive"]
CASES = {c["id"]: json.loads(c["src"]) for c in json.loads((HERE / "figure_check_cases.json").read_text(encoding="utf-8"))}

# Draws a chart with the app's own vegaView in a figure box of the page, and returns the check's report and what was
# drawn: the words, each line's colour and dash, each marker's colour and shape, the filled marks.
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
  const seen = (e) => { const r = e.getBoundingClientRect(); return r.width > 0 || r.height > 0; };
  const cs = (e, k) => { const c = getComputedStyle(e)[k]; return c && c !== 'none' ? c : null; };
  const all = (sel) => [...svg.querySelectorAll(sel)].filter(seen);
  const words = (sel) => all(sel).filter((t) => getComputedStyle(t).opacity !== '0' && t.getAttribute('opacity') !== '0').map((t) => t.textContent);
  const px = (t) => { const m = t.getScreenCTM(); return (parseFloat(getComputedStyle(t).fontSize) || 0) * (m ? Math.hypot(m.a, m.b) : 1); };
  return { check: view._rbCheck, w: svg.getBoundingClientRect().width,
    title: words('.role-title-text text'), subtitle: words('.role-title-subtitle text'), axisTitle: words('.role-axis-title text'),
    axis: words('.role-axis-label text'), legend: words('.role-legend-label text'), marks: words('.mark-text.role-mark text'), all: words('text'),
    angles: all('.role-axis-label text').map((t) => (/rotate\((-?[\d.]+)/.exec(t.getAttribute('transform') || '') || [0, '0'])[1]).map(Number),
    smallest: Math.min(...all('text').filter((t) => t.textContent.trim()).map(px)),
    lines: all('.mark-line.role-mark path').map((e) => ({ c: cs(e, 'stroke'), dash: e.getAttribute('stroke-dasharray') || '' })),
    points: all('.mark-symbol.role-mark path').map((e) => ({ c: cs(e, 'fill') || cs(e, 'stroke'), d: e.getAttribute('d') })),
    legendSymbols: all('.role-legend-symbol path').map((e) => ({ d: e.getAttribute('d'), dash: e.getAttribute('stroke-dasharray') || '', fill: cs(e, 'fill'), stroke: cs(e, 'stroke') })),
    bars: all('.mark-rect.role-mark path').map((e) => cs(e, 'fill')), areas: all('.mark-area.role-mark path').length, rules: all('.mark-rule.role-mark line').length };
}"""


@pytest.fixture(scope="module")
def srv(tmp_path_factory):
    vault = tmp_path_factory.mktemp("figcheck") / "vault"
    with run_server(vault, env={"RB_WATCH": "0", "RB_CITES_ON_IMPORT": "0"}) as s:
        yield s


def _wait(page, expr, timeout=30_000):
    """Waits by polling page.evaluate (WebKit can refuse wait_for_function's eval under the app's CSP)."""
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
        # nothing here goes to an AI: the check is the app's own
        ctx.route("**/api/blocks/repair", lambda r: r.fulfill(status=500, json={"detail": "the figure check must not ask an AI"}))
        ctx.route("**/api/blocks/polish", lambda r: r.fulfill(status=409, json={"detail": "off"}))
        p = ctx.new_page()
        p.goto(srv.base + "/")
        _wait(p, "window.__rb && window.__rb.S && window.RBBlocks && window.RBBlocks.get('chart') && window.RBLooks && window.RBFigEdit && window.RBFigures")
        yield p
        b.close()


def draw(page, spec, width=560, look=None, opts=None):
    return page.evaluate(DRAW, [spec, width, look, opts])


def layout_problems(page):
    """What the layout tests measure (tests/e2e/test_figure_layout_e2e.py CHECK) on the chart just drawn."""
    return page.evaluate(CHECK, page.locator("body").element_handle())[0]


def _lstar(css):
    r, g, b = [int(v) / 255 for v in css[css.index("(") + 1:css.index(")")].split(",")[:3]]
    y = sum(k * (v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4) for k, v in zip((0.2126, 0.7152, 0.0722), (r, g, b)))
    return 116 * y ** (1 / 3) - 16 if y > 0.008856 else 903.3 * y


# ------------------------------------------------------------------ titles and units
@pytest.mark.parametrize("look", LOOKS)
def test_a_placeholder_title_is_dropped_and_missing_units_are_reported(page, look):
    r = draw(page, CASES["placeholder-title-no-units"], look=look)
    assert r["title"] == [], r["title"]  # "Chart of results" says nothing: gone
    assert "Category" not in r["axisTitle"] and "Thrust" in r["axisTitle"], r["axisTitle"]  # the names speak for themselves
    assert any("placeholder title" in f for f in r["check"]["fixed"]) and any("x axis title" in f for f in r["check"]["fixed"])
    assert r["check"]["open"] == ["no units on y"], r["check"]
    assert not layout_problems(page)


def test_placeholder_titles_are_told_from_real_ones(page):
    got = page.evaluate("""(xs) => xs.map((x) => window.RBFigures.isPlaceholder(x))""",
                        ["Chart", "Chart of results", "X", "Val", "Value", "y", "Untitled", "Figure 1"[:6], "Y vs X", "Results", "Bar chart", "Plot of the data",
                         "Thrust rises with power", "Xenon", "Value added by sector", "Results of the 2019 survey", "X-ray flux", "Group velocity", "Yield"])
    assert got == [True] * 12 + [False] * 7, got


def test_a_subtitle_that_says_something_becomes_the_title(page):
    spec = {**CASES["placeholder-title-no-units"], "title": "Chart", "subtitle": "Thrust of four propellants at 300 V"}
    r = draw(page, spec)
    assert r["title"] == ["Thrust of four propellants at 300 V"] and r["subtitle"] == [], (r["title"], r["subtitle"])


def test_a_number_axis_titled_with_a_placeholder_is_reported(page):
    r = draw(page, CASES["placeholder-axes"])
    assert r["title"] == [] and sorted(r["check"]["open"]) == ["x axis is titled “X”", "y axis is titled “Val”"], r["check"]


@pytest.mark.parametrize("y, rows, want", [
    ({"field": "v", "title": "Thrust (mN)"}, [2.5, 3.5, 4.1], []),                 # a unit in brackets
    ({"field": "v", "title": "Thrust / mN"}, [2.5, 3.5, 4.1], []),
    ({"field": "v", "title": "Thrust", "unit": "mN"}, [2.5, 3.5, 4.1], []),        # the spec's own unit
    ({"field": "v", "title": "Thrust"}, ["2.5 mN", "3.5 mN", "4.1 mN"], []),       # written with each number
    ({"field": "v", "title": "Share of runs (%)"}, [12.5, 40.2, 47.3], []),
    ({"field": "v", "title": "Accuracy"}, [0.81, 0.86, 0.9], []),                  # no unit to give
    ({"field": "v", "title": "Papers"}, [12, 30, 41], []),                         # a count
    ({"field": "v", "title": "Number of shots"}, [12, 30, 41], []),
    ({"field": "v", "title": "Thrust"}, [2.5, 3.5, 4.1], ["no units on y"]),
    ({"field": "v", "title": "Mass flow"}, [12, 30, 41], ["no units on y"]),       # whole numbers, but not a count
])
def test_units_on_a_number_axis(page, y, rows, want):
    spec = {"kind": "bar", "title": "Thrust by propellant", "x": "gas", "y": y,
            "data": [{"gas": g, "v": v} for g, v in zip(["Xenon", "Krypton", "Argon"], rows)]}
    assert draw(page, spec)["check"]["open"] == want


def test_units_are_asked_of_a_vega_lite_chart_too_and_of_each_panel(page):
    one = {"mark": "point", "title": "Drift", "data": {"values": [{"t": 0.5, "d": 1.25}, {"t": 1.5, "d": 2.75}, {"t": 2.5, "d": 3.1}]},
           "encoding": {"x": {"field": "t", "type": "quantitative", "title": "Time (s)"}, "y": {"field": "d", "type": "quantitative", "title": "Drift"}}}
    assert draw(page, one)["check"]["open"] == ["no units on y"]
    two = {"title": "Two probes", "hconcat": [one, {**one, "encoding": {**one["encoding"], "y": {"field": "d", "type": "quantitative", "title": "Drift (mm)"}}}]}
    assert draw(page, two, width=700)["check"]["open"] == ["no units on y (panel a)"]


# ------------------------------------------------------------------ series: how many, and told apart without colour
def test_more_series_than_colours_is_reported(page):
    r = draw(page, CASES["nine-series"])
    assert r["check"]["open"] == ["9 series: more than 8 are hard to tell apart"], r["check"]
    assert len(r["legend"]) == 9 and not layout_problems(page)
    assert draw(page, CASES["five-series"])["check"] == {"fixed": [], "open": []}


@pytest.mark.parametrize("look", LOOKS)
def test_every_series_has_its_own_dash_and_marker(page, look):
    """Five lines: five colours, five dashes (the first solid), and where the look draws points, five marker shapes.
    Printed in black and white, or seen without colour vision, each line is still its own."""
    r = draw(page, CASES["five-series"], look=look)
    assert len(r["lines"]) == 5 and len({ln["c"] for ln in r["lines"]}) == 5, r["lines"]
    dashes = [ln["dash"] for ln in r["lines"]]
    assert len(set(dashes)) == 5, dashes
    assert dashes[0] in ("", "1,0"), dashes  # the first series is a solid line
    if r["points"]:
        by_colour = {}
        for pt in r["points"]:
            by_colour.setdefault(pt["c"], set()).add(pt["d"])
        assert len(by_colour) == 5 and all(len(v) == 1 for v in by_colour.values()), by_colour  # one shape per series
        assert len({next(iter(v)) for v in by_colour.values()}) == 5, by_colour                 # and each its own
    else:
        assert look == "minimal"  # Minimal draws no points on lines: the dashes carry it
    assert r["check"] == {"fixed": [], "open": []} and not layout_problems(page)


def test_a_scatter_has_a_marker_shape_per_series_and_so_does_its_legend(page):
    r = draw(page, CASES["scatter-three-series"])
    by_colour = {}
    for pt in r["points"]:
        by_colour.setdefault(pt["c"], set()).add(pt["d"])
    assert len(by_colour) == 3 and len({next(iter(v)) for v in by_colour.values()}) == 3, by_colour
    assert len({s["d"] for s in r["legendSymbols"]}) == 3, r["legendSymbols"]  # the legend shows each series' shape


def test_a_vega_lite_line_chart_gets_dashes_and_its_legend_shows_them(page):
    """A full Vega-Lite spec's lines coloured by a field: dashed per series too, and the legend draws a length of
    each line (a row of identical dots told nothing in black and white)."""
    spec = {"mark": "line", "title": "Signal by probe", "data": {"values": [{"t": t, "v": round(k + math.sin(t / 3 + k), 2), "probe": f"Probe {k + 1}"} for k in range(4) for t in range(20)]},
            "encoding": {"x": {"field": "t", "type": "quantitative", "title": "Time (s)"}, "y": {"field": "v", "type": "quantitative", "title": "Potential (V)"},
                         "color": {"field": "probe", "type": "nominal"}}}
    r = draw(page, spec)
    assert len({ln["dash"] for ln in r["lines"]}) == 4, r["lines"]
    assert len(r["legendSymbols"]) == 4 and len({s["dash"] for s in r["legendSymbols"]}) == 4, r["legendSymbols"]
    assert all(s["stroke"] and s["fill"] in (None, "rgba(0, 0, 0, 0)", "transparent") for s in r["legendSymbols"]), r["legendSymbols"]  # lines, not dots
    # a line the spec dashed itself (a fit, a reference) keeps its dash
    spec2 = {**spec, "mark": {"type": "line", "strokeDash": [2, 2]}}
    assert len({ln["dash"] for ln in draw(page, spec2)["lines"]}) == 1


# ------------------------------------------------------------------ greyscale
@pytest.mark.parametrize("look", LOOKS)
def test_filled_series_that_would_print_as_one_grey_get_colours_that_do_not(page, look):
    """Six series of bars: the palette's first six include pairs of nearly the same grey; the check gives the bars
    the colours of the palette and its tints whose greys are apart."""
    r = draw(page, CASES["grouped-six-series"], look=look)
    assert "series given colours that print as different greys" in r["check"]["fixed"], r["check"]
    fills = list(dict.fromkeys(r["bars"]))
    assert len(fills) == 6, fills
    greys = sorted(_lstar(c) for c in fills)
    assert min(b - a for a, b in zip(greys, greys[1:])) >= 7.9, greys
    assert not any("grey" in o for o in r["check"]["open"]), r["check"]


def test_four_filled_series_keep_the_palette_and_colours_the_user_chose_stay(page):
    four = {**CASES["grouped-six-series"], "data": [d for d in CASES["grouped-six-series"]["data"] if d["voltage"] in ("200 V", "250 V", "300 V", "350 V")]}
    r = draw(page, four)
    assert r["check"] == {"fixed": [], "open": []}, r["check"]
    pal = page.evaluate("() => window.RBFigures.palette().light.cat.slice(0, 4)")
    assert len(set(r["bars"])) == 4 and len(pal) == 4
    # the user's own palette (Edit figure) is not replaced: what merges is said instead
    own = {**CASES["grouped-six-series"], "rbStyle": {"palette": "tableau"}}
    r = draw(page, own)
    assert not r["check"]["fixed"] and any("print as the same grey" in o for o in r["check"]["open"]), r["check"]


# ------------------------------------------------------------------ text that does not fit
@pytest.mark.parametrize("look", LOOKS)
def test_long_category_labels_are_turned_to_fit(page, look):
    r = draw(page, CASES["long-category-labels"], look=look, width=520)
    assert any("x labels" in f for f in r["check"]["fixed"]), r["check"]
    assert len(r["axis"]) >= 8 and "Journal of Propulsion and Power" in r["axis"], r["axis"]  # every name, whole
    assert any(a != 0 for a in r["angles"]), r["angles"]
    # (the layout tests measure each text's upright box: slanted labels' boxes overlap where the words do not)
    probs = [x for x in layout_problems(page) if not ("overlaps" in x and any(a % 90 for a in r["angles"]))]
    assert not r["check"]["open"] and not probs, (r["check"], probs)


@pytest.mark.parametrize("look", LOOKS)
def test_a_legend_wider_than_the_figure_is_wrapped_into_rows(page, look):
    r = draw(page, CASES["wide-legend"], look=look, width=520)
    assert "legend wrapped into rows" in r["check"]["fixed"], r["check"]
    assert len(r["legend"]) == 6 and all("station" in s and "…" not in s for s in r["legend"]), r["legend"]
    assert not r["check"]["open"] and not layout_problems(page), (r["check"], layout_problems(page))


def test_value_labels_that_collide_are_taken_off(page):
    r = draw(page, CASES["crowded-value-labels"], width=330)
    assert any("value labels" in f for f in r["check"]["fixed"]), r["check"]
    assert r["marks"] == [] and len(r["bars"]) == 9
    assert not layout_problems(page)
    # with room for them they stay
    wide = draw(page, CASES["crowded-value-labels"], width=760)
    assert len(wide["marks"]) == 9 and wide["check"]["fixed"] == []


def test_text_under_six_points_at_the_target_size_is_enlarged(page):
    """A figure drawn 560 px wide for a place half that size: its 11 to 13 px text would print at 4 to 5 pt. Every
    text size is raised to 6 pt at that size (16 px here). At the size it is drawn nothing is under 6 pt."""
    spec = CASES["five-series"]
    plain = draw(page, spec)
    assert plain["smallest"] >= 8 and plain["check"]["fixed"] == []
    r = draw(page, spec, opts={"target": {"scale": 0.5}})
    assert "text under 6 pt enlarged to 6 pt" in r["check"]["fixed"], r["check"]
    assert r["smallest"] * 0.5 * 0.75 >= 5.95, r["smallest"]
    assert not any("pt" in o for o in r["check"]["open"]), r["check"]
    # another floor (a venue's): 7 pt at the size drawn is 9.4 px
    r = draw(page, spec, look="paper", opts={"target": {"minPt": 8}})
    assert r["smallest"] * 0.75 >= 7.95, r["smallest"]


def test_what_cannot_be_repaired_is_reported(page):
    """A note the spec placed on another: the check names them (nothing the app can move safely)."""
    spec = {"title": "Two notes", "data": {"values": [{"x": 1.5, "y": 2.5}, {"x": 2.5, "y": 3.5}, {"x": 3.5, "y": 1.5}]},
            "layer": [{"mark": "point", "encoding": {"x": {"field": "x", "type": "quantitative", "title": "Time (s)"}, "y": {"field": "y", "type": "quantitative", "title": "Drift (mm)"}}},
                      {"data": {"values": [{"x": 2.5, "y": 3.5, "t": "first run of the day"}, {"x": 2.52, "y": 3.48, "t": "second run of the day"}]},
                       "mark": {"type": "text", "align": "center"}, "encoding": {"x": {"field": "x", "type": "quantitative"}, "y": {"field": "y", "type": "quantitative"}, "text": {"field": "t"}}}]}
    r = draw(page, spec)
    assert any(o.startswith("text overlaps: “first run of the day” on “second run of the day”") for o in r["check"]["open"]), r["check"]
    assert any("overlaps" in x for x in layout_problems(page))  # the layout tests' own measure agrees


def test_charts_models_wrote_have_no_layout_notes(page):
    """The charts of the layout tests (clean by their own measure) raise no overlap, edge or clipping note."""
    cases = [c for c in json.loads((HERE / "figure_layout_cases.json").read_text(encoding="utf-8")) if c["lang"] == "chart"]
    bad = {}
    for c in cases:
        spec = json.loads(c["src"])
        if page.evaluate("(s) => window.RBFigures.isSimple(s) && window.RBFigures.checkSimple(s) === 'timeline'", spec):
            continue
        notes = [o for o in draw(page, spec, width=556)["check"]["open"] if o.startswith("text ") or "x labels" in o]
        if notes:
            bad[c["id"]] = notes
    assert not bad, json.dumps(bad, indent=1, ensure_ascii=False)


# ------------------------------------------------------------------ a check of one's own, and a repair by a hint
def test_a_check_is_registered_and_a_repair_by_hint_rebuilds_the_chart(page):
    """figureCheck registers a check; its repair can be a change to the Vega-Lite or a hint the chart is built again
    with. Here: names at the lines' ends become a legend (the repair the layout check makes when they collide)."""
    before = draw(page, CASES["five-series"])
    assert before["legend"] == [] and "SiC" in before["marks"]
    page.evaluate("""() => { window.__probe = window.RBFigures.figureCheck({ id: 'test-probe', stage: 'drawn', run(fig, scene) {
      window.__seen = { texts: scene.texts.length, target: fig.target, width: scene.width };
      fig.fixed('test-legend', 'names moved to a legend', null, { legend: true }); } }); }""")
    try:
        r = draw(page, CASES["five-series"])
    finally:
        page.evaluate("() => { const a = window.RBFigures.figureChecks; a.splice(a.indexOf(window.__probe), 1); }")
    assert "names moved to a legend" in r["check"]["fixed"]
    assert sorted(r["legend"]) == sorted(["BN", "BN-SiO2", "Alumina", "Graphite", "SiC"]) and "SiC" not in r["marks"], (r["legend"], r["marks"])
    seen = page.evaluate("() => window.__seen")
    assert seen["texts"] > 10 and seen["target"] == {"ptPerPx": 0.75, "minPt": 6} and seen["width"] > 400
    assert not layout_problems(page)


def test_a_check_that_throws_or_a_repair_that_breaks_the_chart_never_costs_the_chart(page):
    page.evaluate("""() => { const F = window.RBFigures; window.__bad = [
      F.figureCheck({ id: 'throws', stage: 'spec', run() { throw new Error('boom'); } }),
      F.figureCheck({ id: 'breaks', stage: 'drawn', run(fig) { fig.fixed('breaks', 'broke it', (f) => { f.vl.layer = [{ mark: 'nonsense' }]; }); } })]; }""")
    try:
        r = draw(page, CASES["five-series"])
    finally:
        page.evaluate("() => { const a = window.RBFigures.figureChecks; for (const c of window.__bad) a.splice(a.indexOf(c), 1); }")
    assert len(r["lines"]) == 5 and r["check"] == {"fixed": [], "open": []}


# ------------------------------------------------------------------ error bars and bands
@pytest.mark.parametrize("look", LOOKS)
def test_sparse_points_get_capped_error_bars_and_a_dense_series_a_band(page, look):
    sparse = draw(page, CASES["sparse-error-bars"], look=look)
    n = len(CASES["sparse-error-bars"]["data"])
    assert sparse["areas"] == 0, "a band was drawn through six points"
    assert sparse["rules"] == n, (sparse["rules"], n)       # a bar on every point
    caps = [c for c in sparse["bars"]]
    assert len(caps) == 2 * n, (len(caps), n)               # capped at both ends
    assert len(set(caps)) == 2 and set(caps) == {ln["c"] for ln in sparse["lines"]}, (set(caps), sparse["lines"])  # in its series' colour
    dense = draw(page, CASES["dense-error-band"], look=look)
    assert dense["areas"] >= 1 and dense["rules"] == 0 and dense["bars"] == [], (dense["areas"], dense["rules"])
    assert sparse["check"] == {"fixed": [], "open": []} and dense["check"] == {"fixed": [], "open": []}


def test_a_low_and_high_column_draws_the_same_way(page):
    rows = [{"p": p, "T": t, "lo": t - 1.5, "hi": t + 2.5} for p, t in [(200, 11.0), (400, 20.5), (600, 31.0), (800, 39.5)]]
    spec = {"kind": "line", "title": "Thrust against power", "x": {"field": "p", "title": "Power (W)"}, "y": {"field": "T", "title": "Thrust (mN)"}, "lo": "lo", "hi": "hi", "data": rows}
    r = draw(page, spec)
    assert r["areas"] == 0 and r["rules"] == 4 and len(r["bars"]) == 8


# ------------------------------------------------------------------ the chip, and saved files
def _chat(page, spec):
    page.evaluate("""(spec) => { document.getElementById('rb-check-host')?.remove(); const S = window.__rb.S; S.chat = [{role: 'user', content: 'q'},
      {role: 'assistant', content: '```chart\\n' + JSON.stringify(spec) + '\\n```'}]; window.__rb.renderChat();
      if (document.querySelector('#chat').hidden) document.querySelector('#btn-chat').click(); }""", spec)
    _wait(page, "document.querySelector('#chat-log .rb-chart svg')", 20_000)
    page.wait_for_timeout(300)


def test_the_status_chip_shows_what_is_left_with_the_list_on_hover_and_click(page):
    _chat(page, CASES["placeholder-axes"])
    chip = page.locator("#chat-log .rb-chart .rb-figcheck-chip")
    assert chip.count() == 1
    assert chip.inner_text().strip().replace(" ", " ") in ("x axis is titled “X”  +1", "x axis is titled “X” +1")
    tip = chip.get_attribute("title")
    assert "x axis is titled “X”" in tip and "y axis is titled “Val”" in tip and "repaired: placeholder title “Chart of results” dropped" in tip
    lst = page.locator("#chat-log .rb-chart .rb-figcheck-list")
    assert lst.is_hidden() and chip.get_attribute("aria-expanded") == "false"
    chip.click()
    assert lst.is_visible() and chip.get_attribute("aria-expanded") == "true"
    assert [s.strip() for s in lst.locator("li").all_inner_texts()] == ["x axis is titled “X”", "y axis is titled “Val”", "repaired: placeholder title “Chart of results” dropped"]
    chip.click()
    assert lst.is_hidden()
    # the chip is under the chart, inside the figure, and is no part of the drawing
    cb, sb = chip.bounding_box(), page.locator("#chat-log .rb-chart svg").first.bounding_box()
    assert cb["y"] >= sb["y"] + sb["height"] - 1 and cb["height"] < 26
    assert "titled" not in page.locator("#chat-log .rb-chart svg").first.text_content()
    # one note reads as itself; nothing to report, no chip
    _chat(page, CASES["placeholder-title-no-units"])
    assert page.locator("#chat-log .rb-chart .rb-figcheck-chip").inner_text().strip() == "no units on y"
    _chat(page, CASES["five-series"])
    assert page.locator("#chat-log .rb-chart .rb-figcheck").count() == 0


def test_a_saved_file_has_the_repairs_too(page):
    svg = page.evaluate("(src) => window.RBFigures.paperChartSvg(src)", json.dumps(CASES["placeholder-title-no-units"]))
    assert "Chart of results" not in svg and "Thrust" in svg and ">Category<" not in svg
    svg = page.evaluate("(src) => window.RBFigures.paperChartSvg(src)", json.dumps(CASES["five-series"]))
    assert svg.count("stroke-dasharray") >= 4
