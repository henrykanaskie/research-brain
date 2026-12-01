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
    assert diagram.locator("svg polyline").count() == 5
    # laid out left to right: the data node is left of the rates node
    xs = p.evaluate("""() => { const t = [...document.querySelectorAll('.md-visual-diagram svg text')];
      const x = (s) => t.find((e) => e.textContent === s).getBoundingClientRect().x;
      return [x('Raw spectra (n=40)'), x('Rates')]; }""")
    assert xs[0] < xs[1]
    # Save SVG / Save PNG: real downloads, through the server
    with p.expect_download() as dl:
        chart.get_by_role("button", name="Save SVG").click()
    d = dl.value
    assert d.suggested_filename == "Thrust-vs-power.svg"
    svg = open(d.path(), "rb").read()
    assert svg.lstrip().startswith(b"<svg") and b"Thrust (mN)" in svg
    with p.expect_download() as dl:
        chart.get_by_role("button", name="Save PNG").click()
    png = open(dl.value.path(), "rb").read()
    assert png[:8] == b"\x89PNG\r\n\x1a\n"
    w = int.from_bytes(png[16:20], "big")
    assert w >= 1000  # 3x the chart's width, for papers and slides
    with p.expect_download() as dl:
        diagram.get_by_role("button", name="Save PNG").click()
    dpng = open(dl.value.path(), "rb").read()
    assert dpng[:8] == b"\x89PNG\r\n\x1a\n" and dl.value.suggested_filename == "Fit-loop.png"
    with p.expect_download() as dl:
        diagram.get_by_role("button", name="Save SVG").click()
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
    p.evaluate(f"localStorage.removeItem('rb.paperChat.{pid}')")
    p.click("#tabAsk")
    p.fill("#askInput", ask_for(f"{fence('chart', CHART)}\n\n{fence('diagram', DIAGRAM)}\n\nDone."))
    p.click("#askSend")
    answer = p.locator("#askLog .am.ai").last
    expect(answer.locator(".md-visual-chart .md-visual-fig svg")).to_have_count(1)
    expect(answer.locator(".md-visual-diagram .md-visual-fig svg")).to_have_count(1)
    expect(answer.locator(".md-visual-err")).to_have_count(0)
    with p.expect_download() as dl:
        answer.locator(".md-visual-diagram").get_by_role("button", name="Save SVG").click()
    assert b"Residuals small?" in open(dl.value.path(), "rb").read()


def test_a_wide_diagram_scrolls_instead_of_shrinking_away(page_in, srv):
    _put(srv.base, "/api/chats/library", {"messages": []})
    p = page_in()
    wide = {"direction": "right", "nodes": [{"id": f"n{i}", "label": f"Step {i} of the long pipeline"} for i in range(9)],
            "edges": [{"from": f"n{i}", "to": f"n{i + 1}"} for i in range(8)]}
    answer = _ask(p, fence("diagram", wide))
    fig = answer.locator(".md-visual-diagram .md-visual-fig")
    expect(fig.locator("svg")).to_have_count(1)
    m = fig.evaluate("""(f) => { const s = f.querySelector('svg'), r = s.getBoundingClientRect(), fr = f.getBoundingClientRect();
      return { scale: r.width / s.viewBox.baseVal.width, scrolls: f.scrollWidth > f.clientWidth + 1, leftCut: r.left < fr.left - 1 }; }""")
    assert m["scale"] >= 0.69 and m["scrolls"] and not m["leftCut"], m
    fig.evaluate("(f) => { f.scrollLeft = f.scrollWidth; }")
    assert "Step 8 of the long pipeline" in fig.inner_text()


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
        chart.get_by_role("button", name="Save PNG").click()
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
      for (const pl of svg.querySelectorAll('polyline[data-edge]')) {
        const [from, to] = pl.dataset.edge.split('>');
        const pts = pl.getAttribute('points').trim().split(/\\s+/).map((s) => { const [x, y] = s.split(',').map(Number); return { x, y }; });
        if (!near(pts[0], box(from), 3)) out.push(`${pl.dataset.edge} starts away from ${from}`);
        if (!near(pts[pts.length - 1], box(to), 3)) out.push(`${pl.dataset.edge} ends away from ${to}`);
      }
      return { out, n: svg.querySelectorAll('polyline[data-edge]').length };
    }""")
    assert bad["n"] == len(GROUPED["edges"]), bad
    assert bad["out"] == [], bad["out"]
