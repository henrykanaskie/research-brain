"""Charts and diagrams any AI can make (static/figures.js): ```chart (Vega-Lite) and ```diagram (a JSON graph laid
out by ELK) are drawn in the chat and the PDF viewer, in Chromium (the Windows window's engine) and WebKit (the
Mac window's), under the app's real Content-Security-Policy (no bypass: Vega runs with its expression
interpreter, never eval). Save SVG and Save PNG download real files through the server (static/blocks.js
saveFile, which the Mac and Windows windows save like any download). A block the app can't draw is sent back to
the AI once (POST /api/blocks/repair, mocked here) and the fixed one is drawn and kept in the answer."""
from __future__ import annotations

import base64
import json
import urllib.request

import pytest

from rb_testserver import run_server

try:
    from playwright.sync_api import expect, sync_playwright
except ImportError:  # pragma: no cover
    pytest.skip("playwright is not installed", allow_module_level=True)

CHART = {"title": "Thrust vs power", "data": {"values": [{"P": 1, "T": 52, "g": "A"}, {"P": 2, "T": 98, "g": "A"},
                                                        {"P": 1, "T": 40, "g": "B"}, {"P": 2, "T": 77, "g": "B"}]},
         "mark": "bar", "encoding": {"x": {"field": "P", "type": "ordinal", "title": "Power (kW)"},
                                     "y": {"field": "T", "type": "quantitative", "title": "Thrust (mN)"},
                                     "xOffset": {"field": "g"}, "color": {"field": "g", "type": "nominal"}}}
DIAGRAM = {"title": "Fit loop", "direction": "right",
           "groups": [{"id": "lab", "label": "In the lab"}],
           "nodes": [{"id": "d", "label": "Raw spectra (n=40)", "shape": "data", "group": "lab"},
                     {"id": "c", "label": "Calibrate", "group": "lab"},
                     {"id": "f", "label": "Fit the collisional-radiative model"},
                     {"id": "ok", "label": "Residuals small?", "shape": "diamond"},
                     {"id": "r", "label": "Rates", "shape": "round"}],
           "edges": [{"from": "d", "to": "c"}, {"from": "c", "to": "f"}, {"from": "f", "to": "ok"},
                     {"from": "ok", "to": "f", "label": "no", "style": "dashed"}, {"from": "ok", "to": "r", "label": "yes"}]}
BROKEN_CHART = {"data": {"values": [{"a": 1, "b": 2}]}, "mark": "barr",
                "encoding": {"x": {"field": "a", "type": "quantitative"}, "y": {"field": "b", "type": "quantitative"}}}
FIXED_CHART = {**BROKEN_CHART, "mark": "bar"}

WATCH = """
window.__csp = [];
document.addEventListener('securitypolicyviolation', (e) => {
  window.__csp.push(e.violatedDirective + ' ' + (e.blockedURI || '') + ' ' + (e.sourceFile || '') + ':' + e.lineNumber);
});
"""



def _tool(box, name):
    """A button of the figure's row that lives in its More menu (the quick saves, Copy data, Show code): the menu is
    opened first."""
    btn = box.get_by_role("menuitem", name=name)
    if not btn.is_visible():
        box.locator(".rb-figmore-btn").click()
    return btn


def fence(lang: str, obj) -> str:
    return f"```{lang}\n{json.dumps(obj, indent=1)}\n```"


def ask_for(md: str) -> str:
    return "Draw it FAKE-ANSWER:" + base64.urlsafe_b64encode(md.encode()).decode()


def _put(base, path, body):
    req = urllib.request.Request(base + path, method="PUT", data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.load(r)


def _post(base, path, body):
    req = urllib.request.Request(base + path, method="POST", data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.load(r)


@pytest.fixture(scope="module")
def srv(tmp_path_factory):
    vault = tmp_path_factory.mktemp("figures") / "vault"
    with run_server(vault, env={"RB_WATCH": "0", "RB_CITES_ON_IMPORT": "0", "RB_FAKE_STREAM_DELAY": "0.05"}) as s:
        _post(s.base, "/api/notes", {"type": "note", "title": "Hall thrusters", "body": "Breathing mode."})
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
    ctx = engine.new_context(viewport={"width": 1300, "height": 900}, accept_downloads=True)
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
        p.wait_for_function("window.RBBlocks && window.RBBlocks.get('chart')" + (" && window.__rb && window.__rb.S" if path == "/" else ""))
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
    p.click("#btn-chat")
    p.fill("#chat-input", ask_for(md))
    p.click("#btn-chat-send")
    p.wait_for_function("() => !window.__rb.S.chatBusy", timeout=30_000)
    return p.locator("#chat .msg.assistant").last


def test_chart_and_diagram_draw_and_save(page_in, srv):
    _put(srv.base, "/api/chats/library", {"messages": []})
    p = page_in()
    answer = _ask(p, f"The results:\n\n{fence('chart', CHART)}\n\nThe method:\n\n{fence('diagram', DIAGRAM)}\n\nDone.")
    chart = answer.locator(".md-visual-chart")
    diagram = answer.locator(".md-visual-diagram")
    expect(chart.locator(".md-visual-fig svg")).to_have_count(1)
    expect(diagram.locator(".md-visual-fig svg")).to_have_count(1)
    expect(answer.locator(".md-visual-err")).to_have_count(0)
    # the chart: 4 bars, its axis titles and its legend
    assert chart.locator(".mark-rect path").count() == 4
    text = chart.inner_text()
    assert "Thrust (mN)" in text and "Power (kW)" in text
    # the diagram: every node, the group box, the edges and their labels
    dtext = diagram.inner_text()
    for word in ("Raw spectra (n=40)", "Calibrate", "Residuals small?", "Rates", "In the lab", "no", "yes"):
        assert word in dtext, word
    assert diagram.locator("svg [data-edge]").count() == 5
    # laid out in the order of the flow (left to right, or top to bottom where the chat is too narrow for it)
    xs = p.evaluate("""() => { const t = [...document.querySelectorAll('.md-visual-diagram svg text')];
      const r = (s) => t.find((e) => e.textContent === s).getBoundingClientRect();
      return [r('Raw spectra (n=40)'), r('Rates')].map((b) => [b.x, b.y]); }""")
    assert xs[0][0] < xs[1][0] or xs[0][1] < xs[1][1]
    # Save SVG / Save PNG: real downloads, through the server
    with p.expect_download() as dl:
        _tool(chart, "Save SVG").click()
    d = dl.value
    assert d.suggested_filename == "Thrust-vs-power.svg"
    svg = open(d.path(), "rb").read()
    assert svg.lstrip().startswith(b"<svg") and b"Thrust (mN)" in svg
    with p.expect_download() as dl:
        _tool(chart, "Save PNG").click()
    png = open(dl.value.path(), "rb").read()
    assert png[:8] == b"\x89PNG\r\n\x1a\n"
    w = int.from_bytes(png[16:20], "big")
    assert w >= 1000  # 3x the chart's width, for papers and slides
    with p.expect_download() as dl:
        _tool(diagram, "Save PNG").click()
    dpng = open(dl.value.path(), "rb").read()
    assert dpng[:8] == b"\x89PNG\r\n\x1a\n" and dl.value.suggested_filename == "Fit-loop.png"
    with p.expect_download() as dl:
        _tool(diagram, "Save SVG").click()
    assert b"Residuals small?" in open(dl.value.path(), "rb").read()


def test_a_broken_chart_is_fixed_by_the_ai_and_kept(page_in, srv):
    """Through the real POST /api/blocks/repair and the agents layer: the fake AI answers with what its prompt
    carries after FAKE-ANSWER (app/claude_cli.py _fake), so the broken chart's description holds the fix."""
    _put(srv.base, "/api/chats/library", {"messages": []})
    p = page_in()
    fixed = "Fixed it:\n" + fence("chart", FIXED_CHART)
    broken = {**BROKEN_CHART, "description": "FAKE-ANSWER:" + base64.urlsafe_b64encode(fixed.encode()).decode()}
    answer = _ask(p, f"Here:\n\n{fence('chart', broken)}\n\nEnd.")
    expect(answer.locator(".md-visual-chart .md-visual-fig svg")).to_have_count(1)
    expect(answer.locator(".md-visual-err")).to_have_count(0)
    assert answer.locator(".md-visual-chart .mark-rect path").count() == 1
    # the answer keeps the fixed chart (saved and copied that way)
    content = p.evaluate("window.__rb.S.chat.filter((m) => m.role === 'assistant').pop().content")
    assert "barr" not in content and '"bar"' in content
    # and the repair went out through the privacy log like every other request to the AI
    log = json.load(urllib.request.urlopen(srv.base + "/api/privacy/log?limit=20", timeout=30))
    assert any(e.get("purpose") == "block repair" for e in log["entries"])


def test_a_chart_that_cant_be_fixed_shows_its_code(page_in, srv):
    _put(srv.base, "/api/chats/library", {"messages": []})
    p = page_in()
    p.route("**/api/blocks/repair", lambda r: r.fulfill(status=200, content_type="application/json", body='{"src": ""}'))
    answer = _ask(p, "```chart\n{not json at all\n```\n\nAfter it.")
    err = answer.locator(".md-visual-chart .md-visual-err")
    expect(err).to_have_count(1)
    expect(err).to_contain_text("not valid JSON")
    expect(answer.locator(".md-visual-chart .md-visual-code")).to_be_visible()
    expect(answer).to_contain_text("After it.")
    # this one reports a CSP-free console error from nothing; the page itself stays clean


def _pdf_paper(base) -> dict:
    import io
    from reportlab.pdfgen import canvas
    buf = io.BytesIO()
    c = canvas.Canvas(buf)
    c.drawString(72, 700, "Breathing mode oscillations")
    c.showPage()
    c.save()
    b = "rbfiguretest"
    body = (f"--{b}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"f.pdf\"\r\n"
            "Content-Type: application/pdf\r\n\r\n").encode() + buf.getvalue() + f"\r\n--{b}--\r\n".encode()
    req = urllib.request.Request(base + "/api/import/pdf", method="POST", data=body,
                                 headers={"Content-Type": f"multipart/form-data; boundary={b}"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.load(r)


def test_viewer_ask_draws_chart_and_diagram(page_in, srv):
    pytest.importorskip("reportlab")
    if not getattr(srv, "paper", None):
        srv.paper = _pdf_paper(srv.base)
    pid = srv.paper["id"]
    p = page_in(f"/viewer/{pid}")
    expect(p.locator(".page[data-page='1'] canvas")).to_be_attached(timeout=30_000)
    p.evaluate(f"localStorage.removeItem(window.RBDrafts.at('paperChat.{pid}'))")
    p.click("#tabAsk")
    p.fill("#askInput", ask_for(f"{fence('chart', CHART)}\n\n{fence('diagram', DIAGRAM)}\n\nDone."))
    p.click("#askSend")
    answer = p.locator("#askLog .am.ai").last
    expect(answer.locator(".md-visual-chart .md-visual-fig svg")).to_have_count(1)
    expect(answer.locator(".md-visual-diagram .md-visual-fig svg")).to_have_count(1)
    expect(answer.locator(".md-visual-err")).to_have_count(0)
    with p.expect_download() as dl:
        _tool(answer.locator(".md-visual-diagram"), "Save SVG").click()
    assert b"Residuals small?" in open(dl.value.path(), "rb").read()


def test_a_wide_diagram_fits_the_chat_and_opens_larger(page_in, srv):
    """Far wider than the chat, a sideways flow is laid out top to bottom so it fits at full size. A diagram that is
    wide whatever its direction (many branches side by side) is shown whole, fitted to the chat, as an overview: a
    click (or Open larger) shows it readable in a window-sized view, to drag and zoom; Esc closes only that."""
    _put(srv.base, "/api/chats/library", {"messages": []})
    p = page_in()
    wide = {"direction": "right", "nodes": [{"id": f"n{i}", "label": f"Step {i} of the long pipeline"} for i in range(9)],
            "edges": [{"from": f"n{i}", "to": f"n{i + 1}"} for i in range(8)]}
    fan = {"direction": "down", "nodes": [{"id": "src", "label": "Shared input"}]
           + [{"id": f"b{i}", "label": f"Branch {i}: a stage with a long descriptive name"} for i in range(12)]
           + [{"id": "out", "label": "Merged result"}],
           "edges": [{"from": "src", "to": f"b{i}"} for i in range(12)] + [{"from": f"b{i}", "to": "out"} for i in range(12)]}
    answer = _ask(p, fence("diagram", wide) + "\n\nAnd the fan:\n\n" + fence("diagram", fan))
    figs = answer.locator(".md-visual-diagram .md-visual-fig")
    expect(answer.locator(".md-visual-diagram .md-visual-fig .rb-diagram > svg")).to_have_count(2)
    measure = """(f) => { const s = f.querySelector('.rb-diagram > svg'), r = s.getBoundingClientRect(), fr = f.getBoundingClientRect();
      return { scale: r.width / s.viewBox.baseVal.width, scrolls: f.scrollWidth > f.clientWidth + 1, leftCut: r.left < fr.left - 1,
               fits: r.right <= fr.right + 1, overview: !!f.querySelector('[data-overview]') }; }"""
    m = figs.nth(0).evaluate(measure)
    assert m["scale"] >= 0.6 and m["fits"] and not m["leftCut"] and not m["scrolls"] and not m["overview"], m
    assert "Step 8 of the long pipeline" in figs.nth(0).inner_text()
    m = figs.nth(1).evaluate(measure)
    assert m["fits"] and not m["scrolls"] and m["overview"] and m["scale"] < 0.6, m  # whole, as an overview
    figs.nth(1).locator("[data-overview]").click()
    big = p.locator(".fg-big")
    expect(big).to_be_visible()
    expect(big.get_by_role("button", name="Close")).to_be_focused()  # Esc works at once (WebKit)
    pan = big.locator(".fg-big-pan")
    k0 = pan.evaluate("(e) => new DOMMatrix(getComputedStyle(e).transform).a")
    big.get_by_role("button", name="+").click()
    k1 = pan.evaluate("(e) => new DOMMatrix(getComputedStyle(e).transform).a")
    assert k1 > k0 * 1.2, (k0, k1)
    p.keyboard.press("Escape")
    expect(big).to_have_count(0)
    expect(p.locator("#chat")).to_be_visible()  # only the larger view closed


def test_multi_panel_charts_layered_histograms_and_slipped_diagrams_draw(page_in, srv):
    """The independent judge's misses: a two-panel Vega-Lite figure with its data on each panel was refused as
    "no data"; a histogram drawn as bins (x to x2) with a fit line on top floated its bars and ran the count axis to
    -2; a diagram whose group had a node's id, or that used a group it never declared, or an edge to a node it
    never listed, failed to draw. All draw now, with Open larger on each."""
    _put(srv.base, "/api/chats/library", {"messages": []})
    p = page_in()
    panels = {"title": "Accuracy and cost", "hconcat": [
        {"data": {"values": [{"m": "A", "acc": 81}, {"m": "B", "acc": 77}]}, "encoding": {"x": {"field": "m", "type": "nominal"}, "y": {"field": "acc", "type": "quantitative"}},
         "layer": [{"mark": "bar"}, {"mark": {"type": "text", "dy": -6}, "encoding": {"text": {"field": "acc"}}}]},
        {"data": {"values": [{"m": "A", "cost": 120}, {"m": "B", "cost": 45}]}, "mark": "bar",
         "encoding": {"x": {"field": "m", "type": "nominal"}, "y": {"field": "cost", "type": "quantitative", "title": "GPU hours"}}}]}
    bins = [{"lo": 3 * i, "hi": 3 * i + 3, "mid": 3 * i + 1.5, "n": n, "fit": n + 0.4} for i, n in enumerate([0, 8, 12, 9, 4, 2, 1])]
    hist = {"title": "Grain sizes", "data": {"values": bins}, "layer": [
        {"mark": "bar", "encoding": {"x": {"field": "lo", "type": "quantitative"}, "x2": {"field": "hi"}, "y": {"field": "n", "type": "quantitative", "title": "Count"}}},
        {"mark": {"type": "line", "point": True}, "encoding": {"x": {"field": "mid", "type": "quantitative"}, "y": {"field": "fit", "type": "quantitative"}}}]}
    slipped = {"nodes": [{"id": "F", "label": "Forcing"}, {"id": "wv", "label": "More water vapour", "group": "wv"},
                         {"id": "gh", "label": "Stronger greenhouse", "group": "wv"}, {"id": "ice", "label": "Ice retreat", "group": "albedo"},
                         {"id": "ice", "label": "Ice retreat (again)"}],
               "edges": [{"from": "F", "to": "wv"}, {"from": "wv", "to": "gh"}, {"from": "gh", "to": "warming"}, {"from": "F", "to": "ice"}],
               "groups": [{"id": "wv", "label": "Water vapour feedback"}]}
    answer = _ask(p, fence("chart", panels) + "\n\n" + fence("chart", hist) + "\n\n" + fence("diagram", slipped))
    expect(answer.locator(".md-visual-chart .md-visual-fig svg")).to_have_count(2)
    expect(answer.locator(".md-visual-diagram .md-visual-fig svg")).to_have_count(1)
    expect(answer.locator(".md-visual-err")).to_have_count(0)
    # the panels' bars are drawn, not clipped away (clipping every mark hid grouped bars inside layers)
    bars = answer.locator(".md-visual-chart").nth(0).evaluate("""(f) => [...f.querySelectorAll('.mark-rect path')]
      .map((e) => ({ w: e.getBoundingClientRect().width, clipped: !!e.closest('[clip-path]') }))""")
    assert len(bars) >= 4 and all(b["w"] > 3 and not b["clipped"] for b in bars), bars
    # the histogram: bars stand on zero, the count axis starts at 0
    h = answer.locator(".md-visual-chart").nth(1)
    labels = h.evaluate("(f) => [...f.querySelectorAll('.role-axis-label text')].map((t) => t.textContent)")
    ticks = [float(t.replace(",", "")) for t in labels if t.replace(",", "").replace(".", "").lstrip("-").isdigit()]
    assert min(ticks) >= 0, ticks
    bottoms = h.evaluate("""(f) => { const rs = [...f.querySelectorAll('.mark-rect path')].map((e) => e.getBoundingClientRect()).filter((r) => r.height > 0);
      return rs.map((r) => Math.round(r.bottom)); }""")
    assert bottoms and max(bottoms) - min(bottoms) <= 1, bottoms  # every bar's foot on the same baseline
    # the diagram: every node, the made-up group, the node an edge named
    text = " ".join(answer.locator(".md-visual-diagram").inner_text().split())  # a label may wrap onto two lines
    for w in ("More water vapour", "Stronger greenhouse", "Water vapour feedback", "Ice retreat", "Albedo", "Warming"):
        assert w in text, w
    # a chart opens larger too, drawn again at the window's width
    answer.locator(".md-visual-chart").nth(0).get_by_role("button", name="Open larger").click()
    big = p.locator(".fg-big")
    expect(big.locator("svg")).to_have_count(1)
    assert big.locator("svg").evaluate("(s) => s.getBoundingClientRect().width") > 500
    p.keyboard.press("Escape")
    expect(big).to_have_count(0)


# What the click-through found in Chrome: an axis that doesn't start at zero (years) drew the bars far below the
# chart and made it 39,000 px tall, and Save PNG then saved nothing (the canvas was too big to encode)
YEARS_CHART = {"title": "Publication year by paper", "data": {"values": [
    {"paper": "Korotkevich: plasma-sheath comms", "year": 2007}, {"paper": "Gennrich: T influence on probes", "year": 2011},
    {"paper": "Nold: T fluctuations, AUG", "year": 2012}, {"paper": "Bliokh: X-band sheath instability", "year": 2012}]},
    "mark": "bar", "encoding": {
        "x": {"field": "paper", "type": "nominal", "title": "Paper", "sort": None, "axis": {"labelAngle": -20}},
        "y": {"field": "year", "type": "quantitative", "title": "Publication year", "scale": {"domain": [2005, 2013]}}}}
# grouped steps with edges inside each group, a decision with yes / no, and a loop back
GROUPED = {"direction": "down",
           "nodes": [{"id": "sweep", "label": "Sweep probe bias (1 kHz)", "group": "lib"},
                     {"id": "trig", "label": "Trigger: Isat on probe 2 above 1.5 sigma", "shape": "diamond", "group": "lib"},
                     {"id": "trace", "label": "Collect short I-V trace from probe 6 near each t_i", "group": "lib"},
                     {"id": "recon", "label": "Pool events: full I-V per time lag", "shape": "data", "group": "lib"},
                     {"id": "isat", "label": "Fit ion branch: Isat", "group": "gen"},
                     {"id": "sub", "label": "Subtract ion current: electron current", "group": "gen"},
                     {"id": "fit", "label": "Exponential fit between Vfl and plasma potential", "group": "gen"},
                     {"id": "te", "label": "Te from slope of ln(Ie) vs V", "shape": "round", "group": "gen"},
                     {"id": "out", "label": "Use Te to correct n and potential", "shape": "note"}],
           "edges": [{"from": "sweep", "to": "trig"}, {"from": "trig", "to": "trace", "label": "yes"},
                     {"from": "trig", "to": "sweep", "label": "no", "style": "dashed"},
                     {"from": "trace", "to": "recon"}, {"from": "recon", "to": "isat"},
                     {"from": "isat", "to": "sub"}, {"from": "sub", "to": "fit"}, {"from": "fit", "to": "te"},
                     {"from": "te", "to": "out", "style": "dashed"}],
           "groups": [{"id": "lib", "label": "Conditional sampling (Nold et al.)"},
                      {"id": "gen", "label": "Standard fit (general knowledge)"}]}


def test_a_chart_whose_axis_doesnt_start_at_zero_stays_a_chart(page_in, srv):
    _put(srv.base, "/api/chats/library", {"messages": []})
    p = page_in()
    answer = _ask(p, f"Years:\n\n{fence('chart', YEARS_CHART)}\n\nDone.")
    chart = answer.locator(".md-visual-chart")
    expect(chart.locator(".md-visual-fig svg")).to_have_count(1)
    h = chart.locator(".md-visual-fig svg").evaluate("s => s.getBoundingClientRect().height")
    assert h < 700, h  # was 39,013 px
    # the bars are clipped to the plot (a path's box ignores clipping, so check the clip is there)
    clipped = p.evaluate("""() => { const bars = [...document.querySelectorAll('.md-visual-chart svg .mark-rect path')];
      return bars.length && bars.every((b) => { for (let e = b; e && e.tagName !== 'svg'; e = e.parentElement) if (e.getAttribute('clip-path')) return true; return false; }); }""")
    assert clipped
    # years read as years
    text = chart.inner_text()
    assert "2013" in text and "2,013" not in text and "2,005" not in text
    with p.expect_download() as dl:
        _tool(chart, "Save PNG").click()
    png = open(dl.value.path(), "rb").read()
    assert png[:8] == b"\x89PNG\r\n\x1a\n"
    assert int.from_bytes(png[20:24], "big") < 2500  # a chart's height at 3x, not a 39,000 px strip


def test_diagram_edges_inside_groups_join_their_boxes(page_in, srv):
    """Edges between steps in the same group used to be drawn offset by the group's position (stubs under the
    decision, an arrow to nowhere, none at all inside a group). Every edge must now start at its source's box and
    end at its target's, and the group's title is drawn over any edge that crosses it."""
    _put(srv.base, "/api/chats/library", {"messages": []})
    p = page_in()
    answer = _ask(p, f"The method:\n\n{fence('diagram', GROUPED)}\n\nDone.")
    expect(answer.locator(".md-visual-diagram .md-visual-fig svg")).to_have_count(1)
    bad = p.evaluate("""() => {
      const svg = document.querySelector('.md-visual-diagram svg');
      const box = (id) => svg.querySelector(`[data-node="${CSS.escape(id)}"]`).getBBox();
      const near = (pt, b, tol) => pt.x >= b.x - tol && pt.x <= b.x + b.width + tol && pt.y >= b.y - tol && pt.y <= b.y + b.height + tol;
      const out = [];
      for (const pl of svg.querySelectorAll('[data-edge]')) {
        const [from, to] = pl.dataset.edge.split('>');
        const pts = pl.dataset.points.trim().split(/\\s+/).map((s) => { const [x, y] = s.split(',').map(Number); return { x, y }; });
        if (!near(pts[0], box(from), 3)) out.push(`${pl.dataset.edge} starts away from ${from}`);
        if (!near(pts[pts.length - 1], box(to), 3)) out.push(`${pl.dataset.edge} ends away from ${to}`);
      }
      return { out, n: svg.querySelectorAll('[data-edge]').length };
    }""")
    assert bad["n"] == len(GROUPED["edges"]), bad
    assert bad["out"] == [], bad["out"]


# ---------------------------------------------------------------- the harness designs the figure (round 1)
SIMPLE_BARS = {"kind": "bar", "title": "Ion current density by propellant",
               "data": [{"gas": "Xe", "j": "4.1 ± 0.3"}, {"gas": "Kr", "j": "3.2 +/- 0.4"},
                        {"gas": "Ar", "j": "2.1 ± 0.2"}, {"gas": "I2", "j": "3.9 ± 0.5"}],
               "x": "gas", "y": {"field": "j", "title": "Current density", "unit": "mA/cm^2"}}
SIMPLE_LINE = {"kind": "line", "title": "Transport coefficient", "x": "month", "y": "k",
               "data": [{"month": f"2023-{m:02d}", "k": 0.1 - 0.003 * m} for m in range(1, 9)],
               "annotations": [{"x": "2023-03", "label": "Cathode replaced"}, {"y": 0.08, "label": "Target"}]}
SLOPPY_VL = {"title": "Isp", "data": [{"V": "200", "Isp": "1400"}, {"V": "300", "Isp": "1800"}, {"V": "400", "Isp": "2300"}],
             "mark": "scatter", "encoding": {"x": {"field": "V"}, "y": {"field": "Isp"}}}
YEAR_DOMAIN = {"data": {"values": [{"c": "a", "n": 2006}, {"c": "b", "n": 2010}]}, "mark": "bar",
               "encoding": {"x": {"field": "c", "type": "nominal"},
                            "y": {"field": "n", "type": "quantitative", "scale": {"domain": [2005, 2013]}}}}
CYCLE = {"center": "Breathing mode", "nodes": [{"id": "a", "label": "Neutrals refill the channel"},
                                               {"id": "b", "label": "Ionization front moves"},
                                               {"id": "c", "label": "Ions accelerated out", "sub": "v_i ~ 15 km/s"},
                                               {"id": "d", "label": "Plasma collapses"}],
         "edges": [{"from": "a", "to": "b"}, {"from": "b", "to": "c"}, {"from": "c", "to": "d"}, {"from": "d", "to": "a", "label": "repeat"}]}
# what a small local model actually wrote: statements joined by commas, a label with <sub>, a ± chart
SMALL_FLOW = ('flowchart TD\n  A["Raw Langmuir probe traces"] -->|"Filtering"| B["Filtered data"]\n'
              '  B -->|"I-V curve fitting"| C["Fit model"]\n  C --> D["T<sub>e</sub> and n<sub>e</sub>"]\n'
              '  C -->|"check"| F["Residual too high?"], F -->|yes| A\n  classDef x fill:#f9f')
SMALL_XY = ('xychart-beta\n  title "Ion Current Density"\n  x-axis ["Xe", "Kr", "Ar", "I2"]\n  y-axis "mA/cm^2"\n'
            '  bar [4.1 ± 0.3, 3.2 ± 0.4, 2.1 ± 0.2, 3.9 ± 0.5]')
SMALL_TIMELINE = 'timeline\n  title "Hall thrusters"\n  section "Origins"\n    "1960s" : "Concepts in USSR"\n    "1971" : "Meteor flight"\n  section "Later"\n    "2003" : "SMART-1"'


def test_a_simple_chart_spec_is_designed_by_the_app(page_in, srv):
    """The simple spec a small model can write ("4.1 ± 0.3" as text, a unit) becomes a styled bar chart with error
    bars and hover values; a line gets its annotations; a sloppy Vega-Lite spec (mark "scatter", numbers as text,
    no types) is fixed and drawn; years on an axis set by its domain read 2005, not 2,005."""
    _put(srv.base, "/api/chats/library", {"messages": []})
    p = page_in()
    md = "\n\n".join(fence("chart", c) for c in (SIMPLE_BARS, SIMPLE_LINE, SLOPPY_VL, YEAR_DOMAIN)) + "\n\nEnd."
    answer = _ask(p, md)
    charts = answer.locator(".md-visual-chart")
    expect(charts.locator(".md-visual-fig svg")).to_have_count(4)
    expect(answer.locator(".md-visual-err")).to_have_count(0)
    bars = charts.nth(0)
    assert bars.locator(".layer_0_marks path").count() == 4              # four bars (the first layer)
    assert bars.locator(".mark-rule path, .mark-rule line").count() >= 4  # their error bars
    assert "mA/cm^2" in bars.inner_text() or "mA/cm" in bars.inner_text()
    line = charts.nth(1)
    assert "Cathode replaced" in line.inner_text() and "Target" in line.inner_text()
    assert charts.nth(2).locator(".mark-symbol path").count() == 3        # the scatter's points
    ylabels = charts.nth(3).evaluate("(c) => [...c.querySelectorAll('.role-axis-label text')].map((t) => t.textContent)")
    assert "2005" in ylabels or "2006" in ylabels or "2010" in ylabels
    assert not any("," in t for t in ylabels), ylabels


def test_hovering_a_chart_shows_its_values(page_in, srv):
    _put(srv.base, "/api/chats/library", {"messages": []})
    p = page_in()
    answer = _ask(p, fence("chart", SIMPLE_BARS))
    bars = answer.locator(".md-visual-chart")
    expect(bars.locator(".layer_0_marks path")).to_have_count(4)
    box = bars.locator(".layer_0_marks path").first.bounding_box()
    p.mouse.move(box["x"] + box["width"] / 2, box["y"] + 12)  # the top of the bar (its foot can sit behind the question box)
    expect(p.locator(".rb-figtip")).to_be_visible()
    expect(p.locator(".rb-figtip")).to_contain_text("4.1")


def test_a_cycle_is_drawn_as_a_loop_with_math_in_its_labels(page_in, srv):
    """A mechanism that repeats is drawn as a cycle (a ring where there's room, else a two-column loop), every
    step joined to the next, and v_i is drawn with a real subscript."""
    _put(srv.base, "/api/chats/library", {"messages": []})
    p = page_in()
    answer = _ask(p, fence("diagram", CYCLE) + "\n\nEnd.")
    svg = answer.locator(".md-visual-diagram svg")
    expect(svg).to_have_count(1)
    assert svg.locator("[data-node]").count() == 4 and svg.locator("[data-edge]").count() == 4
    assert "Breathing mode" in answer.inner_text()
    assert svg.locator("tspan[font-size]").count() >= 1  # the subscript


def test_what_a_small_model_writes_in_mermaid_becomes_a_good_figure(page_in, srv):
    """A small local model reaches for Mermaid and gets it slightly wrong (statements joined by commas, <sub> in a
    label, "±" in an xychart): the app reads it and draws its own diagram, chart and timeline instead."""
    _put(srv.base, "/api/chats/library", {"messages": []})
    p = page_in()
    md = "\n\n".join(f"```mermaid\n{x}\n```" for x in (SMALL_FLOW, SMALL_XY, SMALL_TIMELINE)) + "\n\nEnd."
    answer = _ask(p, md)
    expect(answer.locator(".md-visual-mermaid .md-visual-fig svg")).to_have_count(3)
    expect(answer.locator(".md-visual-err")).to_have_count(0)
    flow = answer.locator(".md-visual-mermaid").nth(0)
    assert flow.locator("[data-node]").count() == 5 and flow.locator("[data-edge]").count() == 5
    assert "Residual too high?" in " ".join(flow.inner_text().split())
    chart = answer.locator(".md-visual-mermaid").nth(1)
    assert chart.locator(".layer_0_marks path").count() == 4 and chart.locator(".mark-rule path, .mark-rule line").count() >= 4
    assert answer.locator(".md-visual-mermaid").nth(2).locator("[data-event]").count() == 3


def test_small_model_slips_are_absorbed_not_sent_back(page_in, srv):
    """What a small model really writes, fixed by the app without asking it again: a note after a data row and
    "..." for more rows, an unknown chart kind ("contourf"), a group with the same id as a node."""
    _put(srv.base, "/api/chats/library", {"messages": []})
    p = page_in()
    noted = ('```chart\n{"kind": "line", "title": "k", "data": [\n  {"x": "2023-01", "y": 0.1},\n'
             '  {"x": "2023-02", "y": 0.09}, *Cathode replaced*\n  ...,\n  {"x": "2023-04", "y": 0.07}\n], "x": "x", "y": "y"}\n```')
    contour = fence("chart", {"kind": "contourf", "title": "Efficiency", "x": "B", "y": "m", "value": "eta",
                              "data": [{"B": b, "m": m, "eta": 40 + b + m} for b in (10, 20) for m in (3, 5)]})
    clash = fence("diagram", {"groups": [{"id": "data", "label": "Data"}],
                              "nodes": [{"id": "data", "label": "Data"}, {"id": "pic", "label": "PIC runs", "group": "data"},
                                        {"id": "model", "label": "Model"}],
                              "edges": [{"from": "pic", "to": "model"}, {"from": "data", "to": "model"}]})
    p.route("**/api/blocks/repair", lambda r: (_ for _ in ()).throw(AssertionError("asked the AI to repair")))
    answer = _ask(p, f"{noted}\n\n{contour}\n\n{clash}\n\nEnd.")
    expect(answer.locator(".md-visual-fig svg")).to_have_count(3)
    expect(answer.locator(".md-visual-err")).to_have_count(0)
    assert answer.locator(".md-visual-chart").nth(1).locator(".layer_0_marks path").count() == 4  # the heatmap's cells
    assert answer.locator(".md-visual-diagram svg [data-node]").count() == 3


TEXT_COLLISIONS = """(root) => {
  const out = [];
  for (const svg of root.querySelectorAll('.md-visual-fig svg')) {
    const sr = svg.getBoundingClientRect();
    const boxes = [...svg.querySelectorAll('text')].filter((t) => t.textContent.trim() && t.getClientRects().length)
      .map((t) => { const r = t.getBoundingClientRect(); return { t: t.textContent.trim().slice(0, 40), x: r.left, y: r.top, w: r.width, h: r.height }; })
      .filter((b) => b.w > 0 && b.h > 0);
    for (const b of boxes) if (b.x < sr.left - 1 || b.y < sr.top - 1 || b.x + b.w > sr.right + 1 || b.y + b.h > sr.bottom + 1) out.push('crosses the edge: ' + b.t);
    for (let i = 0; i < boxes.length; i++) for (let j = i + 1; j < boxes.length; j++) {
      const a = boxes[i], b = boxes[j];
      if (a.t === b.t && Math.abs(a.x - b.x) < 1 && Math.abs(a.y - b.y) < 1) continue;  // a label's own halo
      const ix = Math.min(a.x + a.w, b.x + b.w) - Math.max(a.x, b.x), iy = Math.min(a.y + a.h, b.y + b.h) - Math.max(a.y, b.y);
      if (ix > 1.5 && iy > 2.5) out.push(`"${a.t}" overlaps "${b.t}"`);
    }
  }
  return out;
}"""


def assert_text_clear(answer):
    """No two pieces of text in any drawn figure overlap, and none runs past the figure's edge."""
    problems = answer.evaluate(TEXT_COLLISIONS)
    assert problems == [], problems


SCATTER_FIT = {"kind": "scatter", "title": "Discharge voltage vs specific impulse", "size": "single", "fit": "linear",
               "subtitle": "12 test points, linear least-squares fit",
               "data": [{"isp": 1430 + 75 * i, "vd": 200 + 18 * i} for i in range(12)],
               "x": {"field": "isp", "title": "Specific impulse", "unit": "s"},
               "y": {"field": "vd", "title": "Discharge voltage", "unit": "V"},
               "annotations": [{"x": 1880, "y": 308, "label": "Nominal 300 V point"}]}
CROWDED = {"kind": "line", "title": "Anomalous transport coefficient by month",
           "subtitle": "Synthetic illustrative data, pre-replacement mean 0.101, post-replacement mean 0.067",
           "data": [{"month": f"{2022 + m // 12}-{m % 12 + 1:02d}", "k": 0.1 if m < 15 else 0.067} for m in range(24)],
           "x": "month", "y": {"field": "k", "title": "Coefficient"},
           "annotations": [{"x": "2023-03", "label": "Cathode replaced"},
                           {"x": ["2023-04", "2023-12"], "label": "Post-replacement: about 33% lower"}]}
HEAT_PEAK = {"kind": "heatmap", "title": "Thrust efficiency over magnetic field and mass flow", "x": "B", "y": "m", "value": "eta",
             "data": [{"B": str(b), "m": str(m), "eta": 30 + b + 2 * m} for b in (10, 15, 20, 25) for m in (3, 4, 5, 6)],
             "annotations": [{"x": "20", "y": "5", "label": "Peak"}]}


def test_figures_keep_every_point_and_no_text_collides(page_in, srv):
    """A scatter with a fit (and "size": "single", a paper width, not a column) draws every point; annotation
    labels stay inside the plot and off each other; a heatmap's annotated cell is outlined (the right one) with the
    label in the subtitle, not on the cells; and in no figure does any text overlap other text or the edge."""
    _put(srv.base, "/api/chats/library", {"messages": []})
    p = page_in()
    answer = _ask(p, "\n\n".join(fence("chart", c) for c in (SCATTER_FIT, CROWDED, HEAT_PEAK)) + "\n\nEnd.")
    charts = answer.locator(".md-visual-chart")
    expect(charts.locator(".md-visual-fig svg")).to_have_count(3)
    expect(answer.locator(".md-visual-err")).to_have_count(0)
    points = charts.nth(0).evaluate("(c) => [...c.querySelectorAll('.mark-symbol path')].filter((p) => p.getAttribute('d')).length")
    assert points >= 12, points  # the 12 points (and the annotation's circle)
    assert "R²" in charts.nth(0).inner_text() or "R2" in charts.nth(0).inner_text()
    heat = charts.nth(2)
    assert "Outlined: Peak" in heat.evaluate("(c) => c.textContent")
    # the outline sits on the B = 20, m = 5 cell: the cell whose number is 30 + 20 + 10 = 60
    hit = heat.evaluate("""(c) => {
      const cells = [...c.querySelectorAll('.mark-text text')].filter((t) => t.textContent === '60');
      const box = [...c.querySelectorAll('path')].find((p) => p.getAttribute('fill') === 'transparent' || p.getAttribute('fill') === 'none');
      if (!cells.length || !box) return null;
      const a = cells[0].getBoundingClientRect(), b = box.getBoundingClientRect();
      return a.left >= b.left - 1 && a.right <= b.right + 1 && a.top >= b.top - 1 && a.bottom <= b.bottom + 1;
    }""")
    assert hit, hit
    assert_text_clear(answer)


def test_diagrams_text_never_collides(page_in, srv):
    _put(srv.base, "/api/chats/library", {"messages": []})
    p = page_in()
    answer = _ask(p, "\n\n".join([fence("diagram", CYCLE), fence("diagram", DIAGRAM), fence("chart", SIMPLE_BARS)]) + "\n\nEnd.")
    expect(answer.locator(".md-visual-fig svg")).to_have_count(3)
    assert_text_clear(answer)


def test_latex_and_stray_backslashes_in_a_spec_are_read_as_written(page_in, srv):
    """llama writes LaTeX straight into JSON: "\\alpha" is no JSON escape ("Bad escaped character" before) and
    "\\beta", "\\frac", "\\theta", "\\nu", "\\rho" are escapes that turned into control characters ("eta", "rac");
    all keep their backslash now, while a real line break stays a line break."""
    _put(srv.base, "/api/chats/library", {"messages": []})
    p = page_in()
    got = p.evaluate("""() => [
      RBFigures.parseJSON('{"t": "rate \\\\alpha, \\\\(T_e\\\\) and C:\\\\data"}', 'chart').t,
      RBFigures.parseJSON('{"t": "\\\\beta \\\\frac{1}{2} \\\\theta \\\\nu \\\\rho"}', 'chart').t,
      RBFigures.parseJSON('{"t": "two\\\\nlines"}', 'chart').t]""")
    assert got[0] == "rate \\alpha, \\(T_e\\) and C:\\data", got
    assert got[1] == "\\beta \\frac{1}{2} \\theta \\nu \\rho", got
    assert got[2] == "two\nlines", got
