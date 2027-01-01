"""Panels in the simple chart spec, and captions with figure numbers (static/figures.js), in Chromium and WebKit.

A figure of several panels is written {"panels": [{a simple chart}, ...], "columns": 2, "share": "y"}. In every look:

- the plot areas line up: across a row their tops and bottoms, down a column their left and right edges, within 1 px;
- a shared axis is drawn once (its labels and title on the left column for y, the bottom row for x);
- panels that show the same series have exactly one legend;
- each panel has its letter (a, b, c ...);
- at Nature's double column the figure is that wide (183 mm), and the figure check has nothing left to say.

A caption is kept in the figure's block ("caption" in a chart or diagram, a "%% caption:" line in mermaid), shown
under the figure with its number, edited there, kept after a reload, and copied with the answer. Figures are numbered
in the order they stand in the answer, so the numbers follow a reorder.

Run:  python -m pytest -q tests/e2e/test_figure_panels_e2e.py
"""
from __future__ import annotations

import base64
import json
import re
import time
import urllib.request

import pytest

pytest.importorskip("playwright.sync_api")
from playwright.sync_api import expect, sync_playwright  # noqa: E402

from rb_testserver import run_server  # noqa: E402

LOOKS = ["presentation", "paper", "minimal", "expressive"]
MM = 96 / 25.4
NATURE_DOUBLE = 183 * MM


def _rows(k, gases=("Xenon", "Krypton")):
    return [{"power": p, "thrust": round(g * k * p / 100, 1), "propellant": name} for name, g in zip(gases, (4.1, 3.2)) for p in (100, 200, 300, 400)]


TWO = {"title": "Thrust rises with power at both pressures", "kind": "line", "share": "y", "series": "propellant",
       "x": {"field": "power", "title": "Power", "unit": "W"}, "y": {"field": "thrust", "title": "Thrust", "unit": "mN"},
       "panels": [{"title": "Low pressure", "data": _rows(1.0)}, {"title": "High pressure", "data": _rows(1.2)}]}
GRID = {"title": "Efficiency by cathode and flow rate", "kind": "line", "share": "both", "columns": 2, "series": "cathode",
        "x": {"field": "flow", "title": "Flow rate", "unit": "sccm"}, "y": {"field": "eff", "title": "Efficiency", "unit": "%"},
        "panels": [{"title": f"{v} V", "data": [{"flow": f, "eff": round(b * (1 + i / 8) + f, 1), "cathode": c}
                                                 for c, b in (("LaB6", 26), ("BaO", 22), ("Tungsten", 17)) for f in (5, 10, 15)]}
                   for i, v in enumerate((200, 300, 400, 500))]}
CASES = {"two": (TWO, 2, 2), "grid": (GRID, 4, 2)}   # the spec, its panels, its columns

# A panel figure drawn as the app draws it, measured from what Vega laid out: each panel's plot rectangle, its
# letter, which panels show the labels and the title of each axis, the legends, the width and the figure check.
MEASURE = r"""async ([spec, look, target, width]) => {
  const F = window.RBFigures;
  window.RBLooks.setTarget(target);
  const host = document.createElement('div'); host.style.cssText = 'position:absolute;left:0;top:0;width:1200px'; document.body.append(host);
  try {
    const view = await F.vegaView({ ...spec, rbStyle: { look } }, F.paper(), 'svg', width, host, { venue: true });
    const pad = view.padding(), W = (view._viewWidth != null ? view._viewWidth : view.width()) + pad.left + pad.right;
    const root = view.scenegraph().root.items[0];
    const panels = [], legends = [];
    const texts = (mark, out, ctx) => {
      if (!mark || !mark.items) return out;
      const c = mark.role === 'axis' ? { ...ctx, orient: mark.items[0] && (mark.items[0].orient || (mark.items[0].datum && mark.items[0].datum.orient)) } : ctx;
      const role = /^(axis|legend|title)-/.test(mark.role || '') ? mark.role : c.role;
      for (const it of mark.items) {
        if (mark.marktype === 'group') { const a = (c.alpha == null ? 1 : c.alpha) * (it.opacity == null ? 1 : it.opacity); for (const m of it.items || []) texts(m, out, { ...c, role, alpha: a }); }
        else if (mark.marktype === 'text') {
          const s = [].concat(it.text).join(' ').trim();
          const shown = (c.alpha == null ? 1 : c.alpha) * (it.opacity == null ? 1 : it.opacity) * (it.fillOpacity == null ? 1 : it.fillOpacity) > 0 && it.fill && it.fill !== 'transparent';
          if (s) out.push({ s, role: role || 'mark', orient: c.orient || '', shown });
        }
      }
      return out;
    };
    for (const m of root.items) {
      if (m.role === 'legend') legends.push(texts(m, [], {}).filter((t) => t.role === 'legend-label').map((t) => t.s));
      if (m.marktype !== 'group' || !/^concat_\d+_group$/.test(m.name || '')) continue;
      const g = m.items[0], tx = texts(m, [], {});
      const of = (role, orient) => tx.filter((t) => t.role === role && t.shown && (!orient || orient.includes(t.orient))).map((t) => t.s);
      panels.push({ x1: g.x, y1: g.y, x2: g.x + g.width, y2: g.y + g.height, title: of('title-text').join(' '),
        yLabels: of('axis-label', ['left', 'right']).length, xLabels: of('axis-label', ['bottom', 'top']).length,
        yTitle: of('axis-title', ['left', 'right']).join(' '), xTitle: of('axis-title', ['bottom', 'top']).join(' '),
        legends: m.items[0].items.filter((q) => q.role === 'legend').length });
    }
    const svg = host.querySelector('svg');
    const out = { W, panels, legends, check: view._rbCheck, target: view._rbTarget ? { w: view._rbTarget.w, mm: view._rbTarget.mm, k: view._rbTarget.k } : null,
      svgLegends: svg.querySelectorAll('.role-legend').length, svgW: parseFloat(svg.getAttribute('width')) };
    view.finalize();
    return out;
  } finally { host.remove(); window.RBLooks.setTarget(null); }
}"""

SAVE = r"""async ([src, target]) => {
  const B = window.RBBlocks;
  window.RBLooks.setTarget(target);
  const got = {}, real = B.saveFile;
  B.saveFile = async (name, type, data) => { const blob = data instanceof Blob ? data : new Blob([data], { type }); const a = new Uint8Array(await blob.arrayBuffer());
    let s = ''; for (let i = 0; i < a.length; i += 8192) s += String.fromCharCode.apply(null, a.subarray(i, i + 8192)); got[type] = btoa(s); };
  try {
    for (const s of B.get('chart').save) if (/^Save (SVG|PNG)$/.test(s.label)) await s.run(src, null);
    for (let i = 0; i < 100 && Object.keys(got).length < 2; i++) await new Promise((r) => setTimeout(r, 50));
  } finally { B.saveFile = real; window.RBLooks.setTarget(null); }
  return got;
}"""

WATCH = """
window.__csp = [];
document.addEventListener('securitypolicyviolation', (e) => {
  window.__csp.push(e.violatedDirective + ' ' + (e.blockedURI || '') + ' ' + (e.sourceFile || '') + ':' + e.lineNumber);
});
"""


def fence(lang: str, body) -> str:
    return f"```{lang}\n{body if isinstance(body, str) else json.dumps(body, indent=1)}\n```"


def ask_for(md: str) -> str:
    return "Draw it FAKE-ANSWER:" + base64.urlsafe_b64encode(md.encode()).decode()


def _req(base, path, body=None, method="GET"):
    req = urllib.request.Request(base + path, method=method, data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.load(r)


@pytest.fixture(scope="module")
def srv(tmp_path_factory):
    vault = tmp_path_factory.mktemp("figpanels") / "vault"
    with run_server(vault, env={"RB_WATCH": "0", "RB_CITES_ON_IMPORT": "0", "RB_FAKE_STREAM_DELAY": "0.02"}) as s:
        _req(s.base, "/api/notes", {"type": "note", "title": "Hall thrusters", "body": "Breathing mode."}, "POST")
        yield s


@pytest.fixture(scope="module", params=["chromium", "webkit"])
def engine(request):
    with sync_playwright() as pw:
        try:
            b = getattr(pw, request.param).launch()
        except Exception as e:  # noqa: BLE001
            pytest.skip(f"no {request.param} for Playwright: {str(e).splitlines()[0]}")
        b.name = request.param
        yield b
        b.close()


@pytest.fixture()
def page_in(engine, srv):
    ctx = engine.new_context(viewport={"width": 1400, "height": 950}, accept_downloads=True)
    ctx.set_default_timeout(30_000)
    outside = []
    ctx.route("**/*", lambda r: r.continue_() if r.request.url.startswith((srv.base, "data:", "blob:"))
              else (outside.append(r.request.url), r.abort()))
    ctx.add_init_script(WATCH)
    pages = []

    def make(path="/"):
        p = ctx.new_page()
        p.problems = []
        p.on("pageerror", lambda e: p.problems.append(f"page error: {e}"))
        p.on("console", lambda m: p.problems.append(f"console {m.type}: {m.text}") if m.type == "error" else None)
        p.goto(srv.base + path)
        p.wait_for_function("window.RBFigEdit && window.RBLooks && window.RBBlocks && window.RBBlocks.get('chart') && window.__rb && window.__rb.S")
        pages.append(p)
        return p
    yield make
    try:
        for p in pages:
            assert not p.problems, p.problems
            assert p.evaluate("window.__csp") == [], p.evaluate("window.__csp")
        assert not outside, f"the page tried to reach the network: {outside}"
    finally:
        ctx.close()


def _ask(p, md):
    p.evaluate("localStorage.setItem('rb.chatMode', JSON.stringify('quick'))")
    if not p.locator("#chat-input").is_visible():
        p.click("#btn-chat")
    p.fill("#chat-input", ask_for(md))
    p.click("#btn-chat-send")
    p.wait_for_function("() => !window.__rb.S.chatBusy", timeout=30_000)
    return p.locator("#chat .msg.assistant").last


def _content(p):
    return p.evaluate("window.__rb.S.chat.filter((m) => m.role === 'assistant').pop().content")


def _block(p, lang, i=0):
    return re.findall(rf"```{lang}\n(.*?)\n```", _content(p), re.S)[i]


def _captions(answer):
    """[number and caption shown under each figure of the answer, '' where none shows]"""
    return answer.locator(".md-visual").evaluate_all(
        "(els) => els.map((b) => { const c = b.querySelector('.rb-figcap'); return c && !c.hidden ? c.textContent.replace(/\\s+/g, ' ').trim() : ''; })")


def _aligned(panels, cols):
    bad = []
    for i, a in enumerate(panels):
        for j, b in enumerate(panels):
            if j <= i:
                continue
            if i // cols == j // cols and (abs(a["y1"] - b["y1"]) > 1 or abs(a["y2"] - b["y2"]) > 1):
                bad.append(f"row: panels {i} and {j} tops {a['y1']:.1f}/{b['y1']:.1f} bottoms {a['y2']:.1f}/{b['y2']:.1f}")
            if i % cols == j % cols and (abs(a["x1"] - b["x1"]) > 1 or abs(a["x2"] - b["x2"]) > 1):
                bad.append(f"column: panels {i} and {j} lefts {a['x1']:.1f}/{b['x1']:.1f} rights {a['x2']:.1f}/{b['x2']:.1f}")
    return bad


@pytest.mark.parametrize("look", LOOKS)
@pytest.mark.parametrize("case", list(CASES))
def test_panels_line_up_share_axes_and_have_one_legend_at_natures_double_column(page_in, case, look):
    spec, n, cols = CASES[case]
    p = page_in()
    m = p.evaluate(MEASURE, [spec, look, {"venue": "nature", "col": "double"}, 640])
    panels = m["panels"]
    assert len(panels) == n
    # the plot areas: the same size, lined up across each row and down each column, side by side as asked
    assert not _aligned(panels, cols), _aligned(panels, cols)
    assert all(abs((q["x2"] - q["x1"]) - (panels[0]["x2"] - panels[0]["x1"])) <= 1 and abs((q["y2"] - q["y1"]) - (panels[0]["y2"] - panels[0]["y1"])) <= 1 for q in panels)
    assert panels[1]["x1"] > panels[0]["x2"] and abs(panels[1]["y1"] - panels[0]["y1"]) <= 1
    if n == 4:
        assert panels[2]["y1"] > panels[0]["y2"] and abs(panels[2]["x1"] - panels[0]["x1"]) <= 1
    # a letter on every panel, before its title
    for i, q in enumerate(panels):
        assert re.match(rf"^{chr(97 + i)}\s+\S", q["title"]), q["title"]
    # the shared y axis is drawn once a row: its labels and title on the left column only
    for i, q in enumerate(panels):
        left = i % cols == 0
        assert (q["yLabels"] > 1) == left and bool(q["yTitle"]) == left, (i, q)
    assert sum(1 for q in panels if q["yTitle"]) == n // cols
    # x: each panel's own in the two-panel figure (only y is shared); in the grid the bottom row's only
    for i, q in enumerate(panels):
        bottom = case == "two" or i + cols >= n
        assert (q["xLabels"] > 1) == bottom and bool(q["xTitle"]) == bottom, (i, q)
    # exactly one legend, the figure's, naming each series once
    assert m["svgLegends"] == 1 and len(m["legends"]) == 1 and all(q["legends"] == 0 for q in panels), m["legends"]
    series = ["Xenon", "Krypton"] if case == "two" else ["LaB6", "BaO", "Tungsten"]
    assert m["legends"][0] == series
    # the journal's width, and nothing left for the figure check to say
    assert m["target"] and abs(m["target"]["mm"] - 183) < 0.01
    assert abs(m["W"] - NATURE_DOUBLE) <= 1, (m["W"], NATURE_DOUBLE)
    assert m["check"]["open"] == [], m["check"]


def test_a_panel_figure_saves_at_the_journals_width(page_in):
    p = page_in()
    # (the two-panel figure; the 2 x 2 one at 600 DPI is in test_figure_paths_e2e.py)
    got = p.evaluate(SAVE, [json.dumps({**TWO, "rbStyle": {"look": "paper"}}), {"venue": "nature", "col": "double"}])
    png = base64.b64decode(got["image/png"])
    w = int.from_bytes(png[16:20], "big")
    assert abs(w - 183 / 25.4 * 600) <= 1, w
    svg = base64.b64decode(got["image/svg+xml"]).decode()
    head = re.search(r"<svg\b[^>]*>", svg).group(0)
    assert re.search(r'\swidth="183(\.0+)?mm"', head), head
    assert re.search(r">a\s+Low pressure<", svg) and re.search(r">b\s+High pressure<", svg), "panel letters in the file"


def test_panels_take_fewer_columns_in_a_narrow_room_and_keep_their_own_axes_unless_shared(page_in):
    p = page_in()
    # too narrow for two plots side by side: one column, every panel with its own y labels (each is a left column)
    m = p.evaluate(MEASURE, [TWO, "presentation", None, 300])
    a, b = m["panels"]
    assert b["y1"] > a["y2"] and abs(a["x1"] - b["x1"]) <= 1 and abs(a["x2"] - b["x2"]) <= 1
    assert a["yLabels"] > 1 and b["yLabels"] > 1 and a["yTitle"] and b["yTitle"]
    assert m["svgLegends"] == 1 and m["W"] <= 301 and m["check"]["open"] == []
    # nothing shared: each panel has its own axes; the plots still line up, the width is the room's
    own = {k: v for k, v in TWO.items() if k != "share"}
    m = p.evaluate(MEASURE, [own, "paper", None, 640])
    a, b = m["panels"]
    assert not _aligned(m["panels"], 2) and b["x1"] > a["x2"]
    assert a["yLabels"] > 1 and b["yLabels"] > 1 and a["yTitle"] == b["yTitle"] == "Thrust (mN)"
    assert m["svgLegends"] == 1
    # panels of different kinds with nothing in common: a bar chart beside a scatter, no legend, letters on both
    mixed = {"panels": [{"kind": "bar", "title": "By gas", "data": [{"gas": "Xe", "thrust": 15.8}, {"gas": "Kr", "thrust": 12.6}], "x": "gas", "y": {"field": "thrust", "unit": "mN"}},
                        {"kind": "scatter", "title": "Against power", "data": [{"power": 100, "thrust": 4.1}, {"power": 200, "thrust": 8.3}, {"power": 400, "thrust": 15.8}],
                         "x": {"field": "power", "unit": "W"}, "y": {"field": "thrust", "unit": "mN"}}], "share": "x"}
    m = p.evaluate(MEASURE, [mixed, "minimal", None, 640])
    a, b = m["panels"]
    assert not _aligned(m["panels"], 2) and m["svgLegends"] == 0
    assert a["xLabels"] > 1 and b["xLabels"] > 1   # a category axis and a number axis cannot be one: both are drawn
    assert a["title"].startswith("a") and b["title"].startswith("b")
    # a panel that cannot be drawn says which
    err = p.evaluate("""async (spec) => { try { window.RBFigures.checkChart(spec); return ''; } catch (e) { return e.message; } }""",
                     {"panels": [{"kind": "bar", "data": [{"a": "x", "b": 1}]}, {"kind": "line"}]})
    assert err.startswith("panel b:") and "data" in err, err


def test_a_panel_figure_in_the_chat_and_in_edit_figure(page_in, srv):
    _req(srv.base, "/api/chats/library", {"messages": []}, "PUT")
    p = page_in()
    p.evaluate("document.documentElement.style.setProperty('--chat-w', '720px')")
    answer = _ask(p, f"Both pressures:\n\n{fence('chart', TWO)}\n\nDone.")
    box = answer.locator(".md-visual-chart")
    expect(box.locator(".md-visual-fig svg")).to_have_count(1)
    fig = box.locator(".md-visual-fig")
    expect(fig).to_contain_text("Low pressure")
    expect(fig).to_contain_text("High pressure")
    assert box.locator(".md-visual-fig svg .role-legend").count() == 1
    assert box.locator(".rb-figcheck").count() == 0   # nothing for the figure check to say
    # it fits the chat (nothing scrolls sideways)
    assert p.evaluate("() => { const f = document.querySelector('#chat .msg.assistant:last-child .md-visual-fig'); return f.scrollWidth <= f.clientWidth + 1; }")
    # Edit figure opens it: the preview has both panels, a word is changed and the edit is kept in the block
    box.locator(".fe-edit").click()
    sheet = p.locator(".fe-sheet")
    expect(sheet).to_be_visible()
    expect(sheet.locator(".fe-paper > svg")).to_have_count(1)
    expect(sheet.locator(".fe-paper")).to_contain_text("High pressure")
    words = sheet.locator(".fe-panel input").evaluate_all("(els) => els.map((e) => e.value)")
    i = next(k for k, v in enumerate(words) if v == "Xenon")
    field = sheet.locator(".fe-panel input").nth(i)
    field.fill("Xe")
    field.dispatch_event("change")
    p.wait_for_function("() => { const s = document.querySelector('.fe-paper > svg'); return s && />Xe</.test(s.outerHTML) && !/>Xenon</.test(s.outerHTML); }", timeout=40_000)
    sheet.get_by_role("button", name="Save").click()
    expect(p.locator(".fe-sheet")).to_have_count(0)
    block = json.loads(_block(p, "chart"))
    assert block["rbStyle"]["text"] == {"Xenon": "Xe"} and len(block["panels"]) == 2 and block["share"] == "y"
    again = answer.locator(".md-visual-chart .md-visual-fig")
    expect(again.locator("svg")).to_have_count(1)
    expect(again).to_contain_text("Xe")
    assert again.locator("svg .role-legend").count() == 1


CHART = {"kind": "bar", "title": "Krypton gives four fifths of xenon's thrust", "caption": "Thrust at 400 W by propellant.",
         "data": [{"gas": "Xenon", "thrust": 15.8}, {"gas": "Krypton", "thrust": 12.6}], "x": "gas", "y": {"field": "thrust", "title": "Thrust", "unit": "mN"}}
DIAGRAM = {"nodes": [{"id": "a", "label": "Measure"}, {"id": "b", "label": "Fit"}, {"id": "c", "label": "Report"}],
           "edges": [{"from": "a", "to": "b"}, {"from": "b", "to": "c"}]}
SEQUENCE = "sequenceDiagram\n  Alice->>Bob: Hello\n%% caption: Who talks to whom"


def test_a_caption_is_kept_in_the_block_shown_edited_and_exported_with_its_number(page_in, srv):
    _req(srv.base, "/api/chats/library", {"messages": []}, "PUT")
    p = page_in()
    answer = _ask(p, f"Results:\n\n{fence('chart', CHART)}\n\nThe method:\n\n{fence('diagram', DIAGRAM)}\n\n{fence('mermaid', SEQUENCE)}\n\nDone.")
    p.wait_for_function("() => document.querySelectorAll('#chat .msg.assistant:last-child .md-visual-fig svg').length === 3", timeout=40_000)
    # written in the block: shown under the figure with its number; a figure without one still counts
    p.wait_for_function("() => document.querySelectorAll('#chat .msg.assistant:last-child .rb-figcap:not([hidden])').length === 2")
    assert _captions(answer) == ["Figure 1. Thrust at 400 W by propellant.", "", "Figure 3. Who talks to whom"]
    assert answer.locator(".md-visual").evaluate_all("(els) => els.map((b) => b.dataset.figure)") == ["1", "2", "3"]
    # edited where it stands: a click on it, new words, Enter
    chart = answer.locator(".md-visual-chart")
    chart.locator(".rb-figcap-t").click()
    ta = chart.locator(".rb-figcap textarea")
    expect(ta).to_have_value("Thrust at 400 W by propellant.")
    ta.fill("Thrust at 400 W for xenon and krypton.")
    ta.press("Enter")
    p.wait_for_function("() => /for xenon and krypton/.test((document.querySelector('#chat .msg.assistant:last-child .md-visual-chart .rb-figcap') || {}).textContent || '')")
    block = _block(p, "chart")
    assert json.loads(block)["caption"] == "Thrust at 400 W for xenon and krypton."
    assert json.loads(block)["data"] == CHART["data"] and '"title": "Krypton gives' in block   # the rest as the AI wrote it
    expect(chart.locator(".md-visual-fig svg")).to_have_count(1)
    # Escape leaves it as it was
    chart.locator(".rb-figcap-t").click()
    chart.locator(".rb-figcap textarea").fill("Not this")
    chart.locator(".rb-figcap textarea").press("Escape")
    expect(chart.locator(".rb-figcap textarea")).to_have_count(0)
    assert json.loads(_block(p, "chart"))["caption"] == "Thrust at 400 W for xenon and krypton."
    # a figure without a caption gets one from its Caption button
    diagram = answer.locator(".md-visual-diagram")
    expect(diagram.locator(".rb-figcap-btn")).to_have_text("Caption")
    diagram.locator(".rb-figcap-btn").click()
    diagram.locator(".rb-figcap textarea").fill("The analysis in three steps.")
    diagram.locator(".rb-figcap textarea").press("Enter")
    p.wait_for_function("() => /three steps/.test((document.querySelector('#chat .msg.assistant:last-child .md-visual-diagram .rb-figcap') || {}).textContent || '')")
    assert json.loads(_block(p, "diagram"))["caption"] == "The analysis in three steps."
    expect(answer.locator(".md-visual-diagram .rb-figcap-btn")).to_have_text("Edit caption")
    # a mermaid figure keeps it in a comment line
    seq = answer.locator(".md-visual-mermaid")
    seq.locator(".rb-figcap-t").click()
    seq.locator(".rb-figcap textarea").fill("Alice greets Bob.")
    seq.locator(".rb-figcap textarea").press("Enter")
    p.wait_for_function("() => /Alice greets Bob/.test((document.querySelector('#chat .msg.assistant:last-child .md-visual-mermaid .rb-figcap') || {}).textContent || '')")
    assert _block(p, "mermaid") == "sequenceDiagram\n  Alice->>Bob: Hello\n%% caption: Alice greets Bob."
    expect(answer.locator(".md-visual-mermaid .md-visual-fig svg")).to_have_count(1)
    want = ["Figure 1. Thrust at 400 W for xenon and krypton.", "Figure 2. The analysis in three steps.", "Figure 3. Alice greets Bob."]
    assert _captions(answer) == want
    # kept after a reload (the chat is saved a moment after an edit)
    for _ in range(50):
        saved = _req(srv.base, "/api/chats/library")
        if any("Alice greets Bob" in (m.get("content") or "") for m in saved["messages"]):
            break
        p.wait_for_timeout(200)  # (not time.sleep: the page's own request waits for this test to let it go on)
    assert any("three steps" in (m.get("content") or "") and "Alice greets Bob" in (m.get("content") or "") for m in saved["messages"])
    p.reload()
    p.wait_for_function("window.__rb && window.__rb.S && window.RBFigEdit")
    p.problems[:] = [x for x in p.problems if "access control checks" not in x]   # (WebKit: a request the reload cut short)
    p.click("#btn-chat")
    answer = p.locator("#chat .msg.assistant").last
    p.wait_for_function("() => document.querySelectorAll('#chat .msg.assistant:last-child .rb-figcap:not([hidden])').length === 3", timeout=40_000)
    assert _captions(answer) == want
    # exported with the answer: as text, and as the document Word takes (each figure a picture, its caption under it)
    text = p.evaluate("() => window.RBCopyText.fromMarkdown(window.__rb.S.chat.filter((m) => m.role === 'assistant').pop().content)")
    for line in want:
        assert line in text, text
    assert text.index(want[0]) < text.index("The method:") < text.index(want[1]) < text.index(want[2])
    p.wait_for_function("() => document.querySelectorAll('#chat .msg.assistant:last-child .md-visual-fig svg').length === 3", timeout=40_000)
    doc = p.evaluate("""() => { const d = document.createElement('div');
      d.innerHTML = window.RBCopyText.htmlFrom(document.querySelector('#chat .msg.assistant:last-child .msg-body'), 'word');
      return [...d.children].map((e) => (e.tagName === 'IMG' ? 'IMG' : e.textContent.trim())).filter(Boolean); }""")
    for line in want:
        assert doc[doc.index(line) - 1] == "IMG", doc   # the caption stands right under its figure
    assert not any("Caption" in x or "Edit caption" in x for x in doc), doc   # (no buttons in the document)
    # an emptied caption is taken out of the block; the figure keeps its number
    answer.locator(".md-visual-chart .rb-figcap-t").click()
    answer.locator(".md-visual-chart .rb-figcap textarea").fill("")
    answer.locator(".md-visual-chart .rb-figcap textarea").press("Enter")
    p.wait_for_function("() => !/caption/.test(window.__rb.S.chat.filter((m) => m.role === 'assistant').pop().content.split('```diagram')[0])")
    p.wait_for_function("() => document.querySelectorAll('#chat .msg.assistant:last-child .rb-figcap:not([hidden])').length === 2")
    assert _captions(answer) == ["", want[1], want[2]]


def test_figure_numbers_follow_the_order_of_the_figures(page_in, srv):
    _req(srv.base, "/api/chats/library", {"messages": []}, "PUT")
    p = page_in()
    a = fence("chart", CHART)
    b = fence("diagram", {**DIAGRAM, "caption": "The analysis in three steps."})
    c = fence("svg", '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 120 60" width="120" height="60"><circle cx="30" cy="30" r="20" fill="#3E6FA8"/>'
                     '<!-- caption: A plasma, sketched --></svg>')

    def show(md):
        p.evaluate("""(md) => { const rb = window.__rb; rb.S.chat = [{ role: 'user', content: 'Figures' }, { role: 'assistant', content: md }];
          if (document.querySelector('#chat').hidden) rb.openChat(); rb.renderChat(); }""", md)
        p.wait_for_function("() => { const m = [...document.querySelectorAll('#chat-log .msg.assistant')].pop();"
                            " return m && m.querySelectorAll('.md-visual').length === 3 && !m.querySelector('.md-visual-wait, .md-visual-pending')"
                            " && m.querySelectorAll('.rb-figcap:not([hidden])').length === 3; }", timeout=40_000)
        return _captions(p.locator("#chat-log .msg.assistant").last)

    assert show(f"One\n\n{a}\n\nTwo\n\n{b}\n\nThree\n\n{c}\n\nEnd.") == [
        "Figure 1. Thrust at 400 W by propellant.", "Figure 2. The analysis in three steps.", "Figure 3. A plasma, sketched"]
    # the same figures in another order: each keeps its caption, the numbers are the new order's
    assert show(f"One\n\n{c}\n\nTwo\n\n{a}\n\nThree\n\n{b}\n\nEnd.") == [
        "Figure 1. A plasma, sketched", "Figure 2. Thrust at 400 W by propellant.", "Figure 3. The analysis in three steps."]
    text = p.evaluate("() => window.RBCopyText.fromMarkdown(window.__rb.S.chat[1].content)")
    assert "Figure 1. A plasma, sketched" in text and "Figure 2. Thrust at 400 W by propellant." in text and "Figure 3. The analysis in three steps." in text
    # the app and the note export read a block's caption the same way
    from research_brain import figcaptions
    assert figcaptions.number(f"{c}\n\n{a}\n\n{b}")[0].count("**Figure") == 3
    for lang, src in (("chart", json.dumps(CHART)), ("diagram", json.dumps({**DIAGRAM, "caption": "x  y"})), ("mermaid", SEQUENCE)):
        assert p.evaluate("([l, s]) => window.RBFigures.captionOf(l, s)", [lang, src]) == figcaptions.caption_of(lang, src)


# The owner's figure of 2026-12-15 ("see stuff like this is just bad"): four dot panels on log axes, sharing "x".
LOG_DOTS = {"title": "The two routes", "kind": "dot", "x": {"field": "route", "title": "Route to the 2p6 level"}, "share": "x", "columns": 2,
            "panels": [
                {"title": "Atoms starting on that step", "y": {"field": "v", "title": "Fraction of atoms", "log": True},
                 "data": [{"route": "Direct (from ground)", "v": 0.997}, {"route": "Two-step (from 1s5)", "v": 0.003}]},
                {"title": "Electrons with enough energy", "y": {"field": "v", "title": "Fraction of electrons", "log": True},
                 "data": [{"route": "Direct (from ground)", "v": 0.0074}, {"route": "Two-step (from 1s5)", "v": 0.47}]},
                {"title": "Possible kicks", "y": {"field": "v", "title": "Relative kick rate", "log": True},
                 "data": [{"route": "Direct (from ground)", "v": 0.0074}, {"route": "Two-step (from 1s5)", "v": 0.0014}]},
                {"title": "Chance a kick succeeds", "y": {"field": "v", "title": "Relative 823 nm output", "log": True}, "lo": "lo", "hi": "hi",
                 "data": [{"route": "Direct (from ground)", "v": 0.0074, "lo": 0.0074, "hi": 0.0074},
                          {"route": "Two-step (from 1s5)", "v": 0.0106, "lo": 0.0071, "hi": 0.0142}]}]}


def test_dot_panels_on_log_axes_place_their_values_and_keep_their_own_axes(page_in):
    """Three faults in one figure. Every dot stood at the left edge with no ticks (a dot's stem was drawn to zero,
    which a log axis does not have). The four value axes had become one, titled by the last panel ("share": "x"
    names the categories, which a dot chart draws down the side). And each log axis carried a solid grey band (200
    minor ticks asked for, which on a short log axis come back evenly spaced)."""
    p = page_in()
    m = p.evaluate("""async (spec) => {
      const r = await window.RBFigEdit.renderFig('chart', JSON.stringify(spec));
      const doc = new DOMParser().parseFromString(r.svg, 'image/svg+xml');
      const xs = [...doc.querySelectorAll('.mark-symbol.role-mark path')].map((d) => +(/translate\\(([-\\d.]+)/.exec(d.getAttribute('transform')) || [0, NaN])[1]);
      const texts = [...doc.querySelectorAll('text')].map((x) => x.textContent.trim());
      const shown = [...doc.querySelectorAll('.role-axis-label text')].filter((x) => x.textContent.startsWith('Direct') && x.getAttribute('opacity') !== '0' && x.getAttribute('fill-opacity') !== '0').length;
      return { xs, texts, ticks: doc.querySelectorAll('.role-axis-tick line').length, stems: doc.querySelectorAll('.mark-rule.role-mark line').length,
               shown, all: texts.filter((x) => x.startsWith('Direct')).length };
    }""", LOG_DOTS)
    assert len(m["xs"]) == 8 and all(x == x for x in m["xs"]), m["xs"]
    for a, b in zip(m["xs"][0::2], m["xs"][1::2]):
        assert abs(a - b) > 8, m["xs"]            # the two routes of a panel are at different places: the values are drawn
    assert m["xs"][0] - m["xs"][1] > 100, m["xs"]  # 0.997 far to the right of 0.003
    for title in ("Fraction of atoms", "Fraction of electrons", "Relative kick rate", "Relative 823 nm output"):
        assert title in m["texts"], (title, m["texts"])   # every panel says what it measures
    assert m["shown"] == 2 and m["all"] == 2, m           # the routes are named once a row, on the left (not four times)
    assert 8 < m["ticks"] < 160, m["ticks"]               # the 2 to 9 of a few decades, not a band of hundreds
