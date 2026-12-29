"""Interactive pages in answers (```page blocks, static/pages.js), in Chromium (the Windows window is WebView2)
and WebKit (the Mac window is WKWebView), with the app's real Content-Security-Policy (no bypass):

- the page runs in its sealed frame: its own button works, but it can't read the app's page or storage and
  can't reach the network or the app's API, and the app itself sees no policy violation;
- the frame grows to the page's height; Open larger shows it window-sized (Esc closes only that);
- Save as .html downloads the page with a no-network policy inside it;
- a page that throws as it starts is sent once to be fixed (POST /api/blocks/repair), the fixed page runs, and
  the answer keeps the fixed version;
- while an answer is still being written, a page block is a placeholder: half a document never runs.

Run:  python -m pytest -q tests/e2e/test_pages_e2e.py
"""
from __future__ import annotations

import json
import socket
import threading
import urllib.request

import pytest

pytest.importorskip("playwright.sync_api")
from playwright.sync_api import expect, sync_playwright  # noqa: E402

from rb_testserver import run_server  # noqa: E402

PROBE = """<!doctype html><html><head><title>Counter test</title></head><body>
<button id="b">Count: 0</button>
<p id="parent">parent: ?</p><p id="ls">storage: ?</p><p id="net">net: ?</p><p id="abs">abs: ?</p><p id="theme"></p>
<div style="height:640px"></div>
<script>
let n = 0; b.onclick = () => { b.textContent = 'Count: ' + (++n); };
const put = (id, t) => { document.getElementById(id).textContent = t; };
try { parent.document.title; put('parent', 'parent: READ'); } catch (e) { put('parent', 'parent: blocked'); }
try { localStorage.getItem('rb.chatMode'); put('ls', 'storage: READ'); } catch (e) { put('ls', 'storage: blocked'); }
fetch('/api/notes').then((r) => put('net', 'net: ' + r.status), () => put('net', 'net: blocked'));
fetch('http://127.0.0.1:' + (location.port || 80) + '/api/status').then((r) => put('abs', 'abs: ' + r.status), () => put('abs', 'abs: blocked'));
put('theme', 'bg=' + getComputedStyle(document.documentElement).getPropertyValue('--rb-bg').trim());
</script></body></html>"""

BROKEN = "<!doctype html><html><body><p>before</p><script>undefinedFn()</script></body></html>"
FIXED = "<!doctype html><html><body><p id=ok>fixed page</p></body></html>"

# violations of the APP's policy only (the page's own frame reports its blocked fetch to itself, and that's fine)
WATCH = """(() => { if (window.top !== window) return; window.__csp = [];
  document.addEventListener('securitypolicyviolation', (e) => window.__csp.push(e.violatedDirective + ' ' + e.blockedURI)); })();"""


@pytest.fixture(scope="module")
def srv(tmp_path_factory):
    vault = tmp_path_factory.mktemp("pages") / "vault"
    with run_server(vault, env={"RB_WATCH": "0", "RB_CITES_ON_IMPORT": "0"}) as s:
        yield s


@pytest.fixture(scope="module", params=["chromium", "webkit"])
def engine(request):
    with sync_playwright() as pw:
        try:
            b = getattr(pw, request.param).launch()
        except Exception as e:  # noqa: BLE001
            pytest.skip(f"no {request.param} for Playwright: {str(e).splitlines()[0]}")
        b.engine = request.param
        yield b
        b.close()


def _answer(page, md, pending=False, written=False):
    """written: the answer was just written in this window, as one that comes in is (static/blocks.js wrote)."""
    page.evaluate("""([md, pending, written]) => {
      if (written) window.RBBlocks.wrote(md);
      const S = window.__rb.S;
      S.chatBusy = pending;  // as while an answer is written: the library arriving meanwhile doesn't draw the chat anew
      S.chat = [{ role: 'user', content: 'Make me a page' },
                pending ? { role: 'assistant', pending: true, live: md, start: Date.now() } : { role: 'assistant', content: md }];
      window.__rb.renderChat();
    }""", [md, pending, written])


@pytest.fixture()
def page(engine, srv):
    # service workers off: in WebKit the app's own (static/sw.js) would answer fetches before the test's mocks
    ctx = engine.new_context(viewport={"width": 1300, "height": 900}, accept_downloads=True, service_workers="block")
    ctx.set_default_timeout(15_000)
    p = ctx.new_page()
    p.engine = engine.engine
    p.errors = []
    p.on("pageerror", lambda e: p.errors.append(str(e)))
    p.add_init_script(WATCH)
    p.goto(srv.base + "/")
    p.wait_for_function("window.__rb && window.__rb.S && window.RBBlocks && window.RBBlocks.get('page')")
    p.locator("#btn-chat").click()
    expect(p.locator("#chat")).to_be_visible()
    yield p
    ctx.close()


def _frame(page, n=0):
    return page.frame_locator("#chat-log iframe.pg-frame").nth(n)


def test_a_page_runs_sealed_off_from_the_app(page):
    _answer(page, "Here is a page:\n\n```page\n" + PROBE + "\n```\n")
    f = _frame(page)
    expect(f.locator("#b")).to_have_text("Count: 0")
    f.locator("#b").click()
    f.locator("#b").click()
    expect(f.locator("#b")).to_have_text("Count: 2")
    expect(f.locator("#parent")).to_have_text("parent: blocked")
    expect(f.locator("#ls")).to_have_text("storage: blocked")
    expect(f.locator("#net")).to_have_text("net: blocked")
    expect(f.locator("#abs")).to_have_text("abs: blocked")
    expect(f.locator("#theme")).to_contain_text("bg=#")  # the app's colours were handed in
    # the frame grew to the page's height
    page.wait_for_function("document.querySelector('#chat-log iframe.pg-frame').getBoundingClientRect().height > 600")
    ifr = page.locator("#chat-log iframe.pg-frame")
    assert ifr.get_attribute("sandbox") == "allow-scripts"
    assert page.evaluate("window.__csp") == []
    assert not page.errors
    # Show code shows the source
    box = page.locator("#chat-log .md-visual-page")
    box.get_by_role("button", name="Show code").click()
    expect(box.locator(".md-visual-code")).to_contain_text("Counter test")


def test_open_larger_and_save_as_html(page):
    _answer(page, "```page\n" + PROBE + "\n```")
    box = page.locator("#chat-log .md-visual-page")
    expect(_frame(page).locator("#b")).to_be_visible()
    box.get_by_role("button", name="Open larger").click()
    big = page.locator(".pg-big")
    expect(big).to_be_visible()
    bf = page.frame_locator(".pg-big iframe.pg-frame")
    bf.locator("#b").click()
    expect(bf.locator("#b")).to_have_text("Count: 1")
    page.keyboard.press("Escape")
    expect(big).to_have_count(0)
    expect(page.locator("#chat")).to_be_visible()  # Esc closed the big view only, not the chat
    with page.expect_download() as dl:
        box.get_by_role("button", name="Save as .html").click()
    d = dl.value
    assert d.suggested_filename == "Counter-test.html"
    html = open(d.path(), encoding="utf-8").read()
    assert "Content-Security-Policy" in html and "default-src 'none'" in html and "Count: 0" in html


def test_a_page_that_fails_is_fixed_and_the_answer_keeps_the_fix(page):
    asked = []

    def repair(route):
        asked.append(json.loads(route.request.post_data))
        route.fulfill(status=200, content_type="application/json", body=json.dumps({"src": FIXED}))
    page.route("**/api/blocks/repair", repair)
    _answer(page, "Try this:\n\n```page\n" + BROKEN + "\n```\n", written=True)
    expect(_frame(page).locator("#ok")).to_have_text("fixed page")
    assert len(asked) == 1 and asked[0]["lang"] == "page" and asked[0]["src"].strip() == BROKEN
    # Chromium (and so Windows' WebView2) passes the real error; WebKit (the Mac window) hides a sealed frame's
    # error details, so the AI is told to look for the mistake in the code
    if page.engine == "chromium":
        assert "undefinedFn" in asked[0]["error"]
    else:
        assert "find and fix the mistake in its code" in asked[0]["error"]
    page.wait_for_function("window.__rb.S.chat[1].content.includes('fixed page')")
    assert "undefinedFn" not in page.evaluate("window.__rb.S.chat[1].content")
    expect(page.locator("#chat-log .md-visual-page .md-visual-code")).to_contain_text("fixed page")


def test_a_page_that_cant_be_fixed_says_so(page):
    page.route("**/api/blocks/repair", lambda r: r.fulfill(status=200, content_type="application/json", body='{"src": ""}'))
    _answer(page, "```page\n" + BROKEN + "\n```", written=True)
    err = page.locator("#chat-log .pg-err")
    expect(err).to_contain_text("This page has an error")
    expect(err).to_contain_text("undefinedFn" if page.engine == "chromium" else "find and fix the mistake")
    assert "null" not in err.inner_text()


def test_a_page_from_the_internet_is_refused_before_it_runs(page):
    asked = []
    page.route("**/api/blocks/repair", lambda r: (asked.append(1), r.fulfill(status=200, content_type="application/json", body='{"src": ""}')))
    _answer(page, '```page\n<html><body><script src="https://cdn.example.com/x.js"></script></body></html>\n```', written=True)
    expect(page.locator("#chat-log .md-visual-err")).to_contain_text("loads a file from the internet")
    expect(page.locator("#chat-log iframe.pg-frame")).to_have_count(0)
    assert asked == [1]  # the agent was asked to rewrite it inline


def test_half_a_page_never_runs_while_the_answer_is_written(page):
    half = "Here:\n\n```page\n<!doctype html><html><body><script>parent.postMessage({type: 'ran'}, '*')</script>"
    page.evaluate("window.__ran = 0; window.addEventListener('message', (e) => { if (e.data && e.data.type === 'ran') window.__ran++; })")
    _answer(page, half, pending=True)
    page.wait_for_timeout(600)
    expect(page.locator("#chat-log iframe.pg-frame")).to_have_count(0)
    assert page.evaluate("window.__ran") == 0


def test_esc_closes_open_larger_straight_away(page):
    """In the Mac window (WebKit) a sealed frame doesn't get the keyboard until it is clicked, so with the focus
    left on the frame Esc did nothing: the big view now starts with the keyboard on its Close button."""
    _answer(page, "```page\n" + PROBE + "\n```")
    box = page.locator("#chat-log .md-visual-page")
    expect(_frame(page).locator("#b")).to_be_visible()
    box.get_by_role("button", name="Open larger").click()
    big = page.locator(".pg-big")
    expect(big).to_be_visible()
    expect(page.locator(".pg-big-bar button", has_text="Close")).to_be_focused()
    page.keyboard.press("Escape")  # nothing clicked inside the page first
    expect(big).to_have_count(0)
    expect(page.locator("#chat")).to_be_visible()


def test_a_page_being_written_says_how_far_it_has_got(page):
    """An interactive page takes a while to write: the placeholder counts its lines, so the wait isn't blank."""
    half = "Here:\n\n```page\n<!doctype html>\n<html>\n<head>\n<style>body{margin:0}</style>\n</head>\n<body>\n<div id=a>"
    _answer(page, half, pending=True)
    ph = page.locator("#chat-log .md-visual-pending")
    expect(ph).to_have_count(1)
    expect(ph).to_contain_text("Building interactive page")
    expect(ph).to_contain_text("lines so far")


# ---------------------------------------------------------------- the page kit (static/pagekit/, static/pages.js)
KIT_PAGE = """<!doctype html><html><head><title>Kit test</title></head><body><main class="page">
<header class="hero"><div class="kicker">Test</div><h1 id="h">Kit</h1><p class="lede">Energy $E = mc^2$</p></header>
<rb-slider name="x" label="X" min="0" max="10" value="2" unit="m"></rb-slider><rb-stat id="s" label="Twice" unit="m"></rb-stat>
<div id="d3out"></div>
<script>rb.on(p => rb.set('s', p.x * 2)); d3.select('#d3out').text('d3 ok');</script></main></body></html>"""

SPEC = """{"title": "Spring", "kicker": "Mechanics", "intro": "A mass on a spring, $\\\\omega = \\\\sqrt{k/m}$.",
 "params": [{"id": "k", "label": "Stiffness", "min": 1, "max": 100, "value": 4, "unit": "N/m"},
            {"id": "m", "label": "Mass", "min": 0.1, "max": 10, "value": 1, "unit": "kg"}],
 "outputs": [{"id": "w", "label": "Angular frequency", "expr": "sqrt(k/m)", "unit": "rad/s"}],
 "equations": [{"label": "Frequency", "tex": "\\\\omega = \\\\sqrt{k/m}"}],
 "charts": [{"title": "Period vs mass", "x": {"id": "mm", "from": 0.1, "to": 10, "label": "m (kg)"},
             "series": [{"label": "T", "expr": "2*pi*sqrt(mm/k)"}], "y": {"label": "T (s)"}, "marker": "m"}],
 "simulate": {"init": {"x": "1", "v": "0"}, "deriv": {"x": "v", "v": "-w^2*x"}, "t": {"to": 10}, "plot": ["x"]},
 "takeaways": ["Stiffer springs ring faster."]}"""


def _page_frame(page):
    page.wait_for_function("() => [...document.querySelectorAll('#chat-log iframe.pg-frame')].length > 0")
    for _ in range(100):
        fr = [f for f in page.frames if f.url.endswith("/pageframe")]
        if fr:
            return fr[-1]
        page.wait_for_timeout(100)
    raise AssertionError("no page frame")


def test_the_kit_styles_plain_html_and_its_components_work(page):
    """The kit arrives with the page: components (slider, stat), helpers (rb.on, rb.set), maths typeset, and only the
    libraries the page uses (d3 here, not THREE), all inside the sealed frame and with no network."""
    _answer(page, "```page\n" + KIT_PAGE + "\n```")
    f = _frame(page)
    expect(f.locator("#d3out")).to_have_text("d3 ok")
    expect(f.locator("rb-slider .val")).to_have_text("2 m")
    expect(f.locator("rb-stat .value")).to_contain_text("4")
    f.locator("rb-slider input").evaluate("e => { e.value = 5; e.dispatchEvent(new Event('input', {bubbles: true})); }")
    expect(f.locator("rb-stat .value")).to_contain_text("10")
    expect(f.locator(".lede .katex")).to_have_count(1)
    fr = _page_frame(page)
    assert fr.evaluate("typeof d3") == "object" and fr.evaluate("typeof THREE") == "undefined"
    # kit.css applied (its tokens are there in every style; the hero's corners depend on the style: static/looks.js)
    assert fr.evaluate("getComputedStyle(document.documentElement).getPropertyValue('--kit-r').trim()") not in ("", "0px")
    assert not page.evaluate("window.__csp")


def test_a_page_spec_becomes_a_whole_interactive_page(page):
    """A small model can write a JSON spec: the app builds the page (hero, sliders, live results, equations, a chart
    with a marker, a simulation, takeaways), and the results follow the sliders."""
    _answer(page, "```page\n" + SPEC + "\n```")
    f = _frame(page)
    expect(f.locator("h1")).to_have_text("Spring")
    expect(f.locator("rb-stat .value")).to_contain_text("2")  # sqrt(4/1)
    f.locator("rb-slider[name=k] input").evaluate("e => { e.value = 16; e.dispatchEvent(new Event('input', {bubbles: true})); }")
    expect(f.locator("rb-stat .value")).to_contain_text("4")
    expect(f.locator(".chart canvas")).to_have_count(2)  # the curve and the simulation
    expect(f.locator("rb-eq .katex")).to_have_count(1)
    expect(f.locator(".callout")).to_contain_text("ring faster")
    assert not page.errors


def test_a_spec_with_a_broken_piece_still_shows_and_the_ai_is_asked_to_fix_it(page):
    """A small model's slip costs a line, not the page: the spec builds without the broken piece, says on the page
    what it left out, and the exact problem goes to the AI to fix (POST /api/blocks/repair) in the background. The
    usual slips are fixed with no AI at all: an id with spaces, k_B for kB, a log scale from 0, \\lambda in JSON."""
    asked = []
    page.route("**/api/blocks/repair", lambda r: (asked.append(r.request.post_data_json),
                                                   r.fulfill(json={"src": ""})))
    _answer(page, '```page\n{"title": "Sheath", "params": [{"id": "electron temp", "label": "Te", "min": 0, "max": 50, "value": 5, '
                  '"unit": "eV", "log": true}], "outputs": [{"id": "v", "label": "Floating potential", "expr": "-k_B*electron temp/e*1.6e-19"},'
                  ' {"id": "w", "label": "Broken", "expr": "v*zz"}], "equations": [{"tex": "\\lambda_D"}]}\n```', written=True)
    f = _frame(page)
    expect(f.locator("h1")).to_have_text("Sheath")
    expect(f.locator("rb-stat")).to_have_count(1)  # the good result, not the broken one
    note = f.locator("details.quiet-note")  # one quiet line, the details folded away (not a list of parser errors)
    expect(note.locator("summary")).to_contain_text("couldn't be built")
    expect(note).to_contain_text('"zz"')
    expect(f.locator("rb-eq .katex")).to_have_count(1)
    page.wait_for_function("() => true")
    for _ in range(50):
        if asked:
            break
        page.wait_for_timeout(100)
    assert asked and asked[0]["lang"] == "page" and "zz" in asked[0]["error"]


def test_react_with_jsx_is_turned_away_with_how_to_do_it_here(page):
    _answer(page, '```page\n<!doctype html><html><body><div id="r"></div><script type="text/babel">'
                  'ReactDOM.render(<App/>, r)</script></body></html>\n```')
    expect(page.locator(".md-visual-err").first).to_contain_text("preact with htm")


def test_an_equation_filled_in_after_it_is_made_is_still_typeset(page):
    """Pages often create <rb-eq> and set its TeX afterwards (it showed raw TeX); seconds read 2,140 s, never 2.14 ks."""
    _answer(page, "```page\n<!doctype html><html><body><div id=box></div><p id=isp></p><script>"
                  "const q = document.createElement('rb-eq'); box.append(q); q.textContent = '\\\\omega = \\\\sqrt{k/m}';"
                  "isp.textContent = rb.fmt(2140, 's');</script></body></html>\n```")
    f = _frame(page)
    expect(f.locator("rb-eq .katex")).to_have_count(1)
    expect(f.locator("#isp")).to_have_text("2,140 s")


def test_a_chart_against_a_slider_sweeps_it(page):
    """A small model plots an output against one of the sliders: the chart sweeps that slider and recomputes the
    output at each point (it drew a flat line before), on the slider's log scale."""
    spec = ('{"title": "Sweep", "params": [{"id": "ne", "label": "Density", "min": 1e14, "max": 1e20, "value": 1e17, "log": true}],'
            ' "outputs": [{"id": "ld", "label": "Debye length", "expr": "sqrt(eps0*5/(ne*e))", "unit": "m"}],'
            ' "charts": [{"title": "Debye length vs density", "x": {"id": "ne", "from": 1e14, "to": 1e20}, "series": [{"label": "ld", "expr": "ld"}]}]}')
    _answer(page, "```page\n" + spec + "\n```")
    f = _frame(page)
    expect(f.locator(".chart canvas")).to_have_count(1)
    fr = _page_frame(page)
    fr.wait_for_function("() => { const c = Chart.getChart(document.querySelector('.chart canvas')); return c && c.data.datasets[0].data.length > 50; }")
    ys = fr.evaluate("() => Chart.getChart(document.querySelector('.chart canvas')).data.datasets[0].data.map((p) => p.y)")
    assert ys[0] > ys[-1] * 100  # falls as 1/sqrt(n) over six decades: three decades of Debye length
    assert fr.evaluate("() => Chart.getChart(document.querySelector('.chart canvas')).options.scales.x.type") == "logarithmic"


def test_a_3d_stage_frames_its_subject_and_inline_maths_stays_whole(page):
    """rb.stage without a camera of its own looks at the solid things in the scene from a distance that fills the view
    (the grid and long reference arrows don't count); an inline equation never breaks inside itself; a result that
    changes glows for a moment."""
    _answer(page, "```page\n<!doctype html><html><body><p id=para style='width:220px'>Debye length "
                  "$\\\\lambda_D = \\\\sqrt{\\\\varepsilon_0 k_B T_e / n_e e^2}$ sets the scale.</p><div id=st></div><b id=r>1</b>"
                  "<script>const s = rb.stage(document.getElementById('st'));"
                  "const m = new THREE.Mesh(new THREE.SphereGeometry(0.5), new THREE.MeshStandardMaterial());"
                  "m.position.set(30, 4, -20); s.add(m); s.add(new THREE.ArrowHelper(new THREE.Vector3(0,1,0), new THREE.Vector3(), 40));"
                  "window.__s = s; setTimeout(() => rb.set('r', 2), 1500);</script></body></html>\n```")
    fr = _page_frame(page)
    fr.wait_for_function("() => window.__s && window.__s.orbit.target.distanceTo(new THREE.Vector3(30, 4, -20)) < 0.5", timeout=10000)
    dist = fr.evaluate("() => window.__s.camera.position.distanceTo(window.__s.orbit.target)")
    assert dist < 10, dist  # close enough that the sphere fills a good part of the view (the default stood 11 away from the origin)
    k = fr.locator("#para .katex").first
    assert k.evaluate("e => getComputedStyle(e).whiteSpace") == "nowrap"
    fr.wait_for_function("() => document.getElementById('r').classList.contains('kit-pulse')", timeout=5000)


def test_a_spec_built_in_part_shows_no_red_banner_when_its_fix_fails(page):
    """The quiet folded note inside the page is the only sign: no red "This page has an error" banner beside it,
    whether or not the background fix works (round 5: both showed at once)."""
    page.route("**/api/blocks/repair", lambda r: r.fulfill(json={"src": ""}))
    _answer(page, '```page\n{"title": "Rivers", "params": [{"id": "x", "label": "Month", "min": 1, "max": 6, "value": 5}],'
                  ' "outputs": [{"id": "elbe", "label": "Elbe", "expr": "data.Elbe[x-1]", "unit": "m3/s"},'
                  ' {"id": "w", "label": "Broken", "expr": "elbe*zz"}],'
                  ' "data": {"columns": ["Elbe", "Oder"], "rows": [[120, 90], [135, 95], [210, 160], [380, 290], [520, 410], [470, 460]]}}\n```', written=True)
    f = _frame(page)
    expect(f.locator("rb-stat").first).to_contain_text("520")  # data.Elbe[x-1] read the table
    expect(f.locator("details.quiet-note")).to_have_count(1)
    page.wait_for_timeout(1500)  # the background fix has come back empty
    assert page.locator("#chat-log .pg-err:not([hidden])").count() == 0


WIDE = """<!doctype html><html><head><style>
.layout { display: grid; grid-template-columns: 320px 1fr; gap: 20px; }
.stats { display: flex; gap: 12px; } .stats > div { min-width: 180px; padding: 10px; border: 1px solid #ccc; }
.months { display: grid; grid-template-columns: 80px repeat(12, 48px); }
html, body { overflow-x: hidden; }
</style></head><body>
<div class="layout"><aside id="side">Controls</aside><main id="main"><p>Results</p>
<div class="stats"><div>A</div><div>B</div><div>C</div><div>D</div></div></main></div>
<div class="months" id="months"><b>Elbe</b><span>1</span><span>2</span><span>3</span><span>4</span><span>5</span><span>6</span>
<span>7</span><span>8</span><span>9</span><span>10</span><span>11</span><span>12</span></div>
<table id="tbl"><tr><td>a very wide table cell with a long sentence in it that goes on</td><td>second</td><td>third column</td><td>fourth</td></tr></table>
</body></html>"""


def test_a_page_written_for_a_wide_window_fits_the_chat_column(page):
    """A page written for a wide window (a 320 px sidebar beside the content, four boxes in a row, a twelve-month
    row, a wide table, its own overflow hidden) was cut off on the right in the chat column: the layout now reflows to
    one column, the boxes wrap, the data row keeps its columns and scrolls in its box, and nothing is cut off. (A frame
    wider than 680 px, as Open larger is, is left as the page drew it: static/pagekit/kit.js fitWidth.)"""
    page.set_viewport_size({"width": 1400, "height": 900})
    _answer(page, "```page\n" + WIDE + "\n```")
    f = _frame(page)
    expect(f.locator("#months")).to_be_attached()
    page.wait_for_timeout(1500)
    frame = next(x for x in page.frames if "pageframe" in (x.url or ""))
    m = frame.evaluate("""() => { const W = document.documentElement.clientWidth;
      const sc = (el) => { for (let a = el.parentElement; a && a !== document.body; a = a.parentElement) { const o = getComputedStyle(a).overflowX; if (o === 'auto' || o === 'scroll') return true; } return false; };
      const cut = [...document.body.querySelectorAll('*')].filter((e) => { const r = e.getBoundingClientRect(); return r.width && r.right > W + 2 && !sc(e) && !['auto', 'scroll'].includes(getComputedStyle(e).overflowX); }).map((e) => e.tagName + '#' + e.id);
      const lay = document.querySelector('.layout'), mo = document.getElementById('months');
      return { W, cut, layoutCols: getComputedStyle(lay).gridTemplateColumns.split(' ').length,
               monthCols: getComputedStyle(mo).gridTemplateColumns.split(' ').length, monthsScroll: getComputedStyle(mo).overflowX }; }""")
    assert m["W"] < 500 and m["cut"] == [], m
    assert m["layoutCols"] == 1 and m["monthCols"] == 13 and m["monthsScroll"] == "auto", m


def test_opened_larger_a_wide_page_keeps_its_own_layout(page):
    """The reflow is for narrow frames only: in the larger view the sidebar layout keeps its two columns."""
    page.set_viewport_size({"width": 1400, "height": 900})
    _answer(page, "```page\n" + WIDE + "\n```")
    expect(_frame(page).locator("#months")).to_be_attached()
    page.locator("#chat-log .md-visual-page").get_by_role("button", name="Open larger").click()
    bf = page.frame_locator(".pg-big iframe.pg-frame")
    expect(bf.locator("#months")).to_be_attached()
    page.wait_for_timeout(1500)
    big = [x for x in page.frames if "pageframe" in (x.url or "")][-1]
    cols = big.evaluate("getComputedStyle(document.querySelector('.layout')).gridTemplateColumns.split(' ').length")
    assert big.evaluate("document.documentElement.clientWidth") > 680 and cols == 2


def test_a_long_page_is_as_tall_as_it_is_and_never_scrolls_inside_the_chat(page):
    """A 5000 px page (typical of a full explorer) used to stop at 2400 px and scroll inside its own frame, with a
    thick scrollbar on Windows; its frame now grows to the page's height and the chat scrolls instead."""
    _answer(page, '```page\n<!doctype html><html><body><div id="top">top</div><div style="height:5000px"></div>'
                  '<p id="end">end</p></body></html>\n```')
    expect(_frame(page).locator("#end")).to_be_attached()
    ifr = page.locator("#chat-log iframe.pg-frame").first
    page.wait_for_function("() => { const f = document.querySelector('#chat-log iframe.pg-frame'); return f && f.getBoundingClientRect().height > 5000; }")
    frame = next(x for x in page.frames if "pageframe" in (x.url or ""))
    inner = frame.evaluate("() => document.documentElement.scrollHeight - document.documentElement.clientHeight")
    assert inner <= 2, inner  # nothing left to scroll inside the frame
    assert ifr.bounding_box()["height"] > 5000


def test_populations_written_as_recurrences_draw_as_a_predator_prey_page(page):
    """llama3.1:8b's real wolves and moose answer: both populations written as W(t-1) recurrences and charted as W(t),
    with no simulation. The page builds whole: the balance values, the simulation over time, the phase portrait of
    wolves against moose, and the sliders drive it; no red banner."""
    from tests.test_page_specs import WOLVES  # noqa: E402  (the same real answer as the unit test)
    _answer(page, "Here it is.\n\n```page\n" + json.dumps(WOLVES) + "\n```")
    f = _frame(page)
    expect(f.locator("h1")).to_have_text("Predator-Prey Cycle")
    expect(f.locator("rb-stat")).to_have_count(2)  # prey and predators at balance
    expect(f.locator("rb-stat .label").first).to_contain_text("balance")
    expect(f.locator(".chart canvas")).to_have_count(2)  # the simulation over time and its phase portrait
    expect(f.locator(".chart", has_text="Phase portrait")).to_have_count(1)
    expect(f.locator("rb-slider")).to_have_count(5)
    assert page.locator("#chat-log .md-visual-err, #chat-log .pg-error").count() == 0
    assert not page.errors


DRAWS = """<!doctype html><html><head><title>Drawn by hand</title><style>#cv{width:100%;height:240px;display:block}</style></head>
<body><main class="page"><h1>Dots</h1><button id="more">More</button><div class="chart"><canvas id="cv"></canvas></div>
<script>let n = 3;
function draw(){ const {ctx, w, h} = rb.canvas(cv); ctx.fillStyle = '#c33';
  for (let i = 0; i < n; i++) { ctx.beginPath(); ctx.arc(30 + i * 40, h / 2, 12, 0, 7); ctx.fill(); } }
more.addEventListener('click', () => { n++; draw(); }); window.addEventListener('resize', draw); draw();</script></main></body></html>"""
INK = """() => { const c = document.getElementById('cv'), d = c.getContext('2d').getImageData(0, 0, c.width, c.height).data;
  let n = 0; for (let i = 3; i < d.length; i += 4) if (d[i] > 0) n++; return n; }"""


def test_a_page_that_asks_for_its_canvas_every_time_it_draws_keeps_its_drawing(page):
    """Pages call rb.canvas inside their draw(). The canvas keeps what was drawn (the kit's watcher set its size
    again a moment later, which wiped it: the chart was an empty box), a call to draw again starts from an empty
    canvas (no dot drawn twice over), and a canvas whose box changes is drawn again."""
    _answer(page, "```page\n" + DRAWS + "\n```")
    expect(_frame(page).locator("#more")).to_be_visible()
    fr = _page_frame(page)
    page.wait_for_timeout(1200)  # the watcher has had its say
    three = fr.evaluate(INK)
    assert three > 300, three
    _frame(page).locator("#more").click()
    page.wait_for_timeout(400)
    four = fr.evaluate(INK)
    assert 1.2 < four / three < 1.5, (three, four)  # four dots, each drawn once
    # the box changes: the canvas is sized again and the page draws again
    fr.evaluate("document.getElementById('cv').style.height = '320px'")
    page.wait_for_timeout(800)
    assert fr.evaluate("document.getElementById('cv').getBoundingClientRect().height") == 320
    assert fr.evaluate(INK) > 300
    assert not page.errors, page.errors


# ---------------------------------------------------------------- a model computed in the page (static/pagekit/kit.js)
# What a page that runs a real model needs from the kit: a choice from a list, Play / Reset / One step wired to a run
# loop, a field (heat map) with its colour bar, ticks and the words around it, stat tiles that show a state, and
# controls three across. The page also tries the network: the kit changes nothing about the sealed frame.
MODEL = """<!doctype html><html><head><title>A model</title></head><body><main class="page">
<h1>A model</h1><p class="lede">Counts up, live.</p><div id="map"></div>
<div class="controls">
<rb-slider name="k" label="Gain" min="1" max="5" value="2" step="1"></rb-slider>
<rb-select name="n" label="Grid" options="4:4 x 3, 8:8 x 6" value="8" resets></rb-select>
<rb-select name="mode" label="Mode"><option value="lin">Linear</option><option value="sq" selected>Squared</option></rb-select>
</div>
<rb-transport></rb-transport>
<div class="stats"><rb-stat id="steps" label="Steps"></rb-stat><rb-stat id="pe" label="Peclet" ok="0,2" hint="wiggles above 2"></rb-stat>
<rb-stat id="co" label="Courant" ok="0,1" warn="0,3"></rb-stat><rb-stat id="dd" label="Diag. dominance"></rb-stat></div>
<rb-tabs><section data-tab="One"><p id="t1">first</p></section><section data-tab="Two"><p id="t2">second</p></section></rb-tabs>
<p id="net">net: ?</p><p id="log" style="overflow-wrap:anywhere"></p>
<script>
let g, resets = 0, draws = 0, flagged = -1;
const f = rb.field('#map', {x: [0, 10], y: [-1, 1], xlabel: 'x', ylabel: 'y', map: 'inferno', range: [0, 1], flag: true, bar: 'T',
  labels: {top: 'top wall: insulated', topRight: 'outlet', bottom: 'bottom wall: cold'}});
window.run = rb.run({
  reset(p) { resets++; g = rb.grid(p.n, p.n === 8 ? 6 : 3); g.fill((i, j) => 1 - i / (g.nx - 1)); g.set(g.nx - 1, 0, 7); },
  step(p) { return 0.5; },
  draw(p, run) { draws++; flagged = f.draw(g); f.label('bottomRight', 't = ' + run.t.toFixed(1));
    rb.set('steps', run.steps); rb.set('pe', p.k); rb.set('co', p.k);
    rb.set('dd', p.mode === 'sq' ? 'yes' : 'no', {state: p.mode === 'sq' ? 'ok' : 'bad'});
    log.textContent = JSON.stringify({resets, n: p.n, k: p.k, mode: p.mode, nx: g.nx, flagged, t: run.t}); }
});
fetch('/api/notes').then((r) => { net.textContent = 'net: ' + r.status; }, () => { net.textContent = 'net: blocked'; });
</script></main></body></html>"""
PIXEL = """([fx, fy]) => { const c = document.querySelector('.rb-field-box canvas');
  return [...c.getContext('2d').getImageData(Math.floor(c.width * fx), Math.floor(c.height * fy), 1, 1).data].slice(0, 3); }"""


def _log(f):
    return json.loads(f.locator("#log").inner_text())


def test_a_model_has_play_reset_and_one_step(page):
    """rb.run: the buttons are there (Play filled), One step takes one step, Play runs until Pause, Reset starts
    again, a control marked resets starts again when it changes and another one only draws again."""
    _answer(page, "```page\n" + MODEL + "\n```")
    f = _frame(page)
    bar = f.locator("rb-transport")
    expect(bar.locator("button")).to_have_text(["Play", "Reset", "One step"])
    assert "primary" in bar.locator("button").first.get_attribute("class")
    fr = _page_frame(page)
    # the filled button is the accent colour, and its words can be read on it (dark on a light accent, white on a dark one)
    bg, fg = fr.evaluate("""() => { const b = document.querySelector('rb-transport button.primary'), cs = getComputedStyle(b);
      const lum = (c) => { const m = c.match(/[\\d.]+/g).map(Number); return (0.2126 * m[0] + 0.7152 * m[1] + 0.0722 * m[2]) / 255; };
      return [lum(cs.backgroundColor), lum(cs.color)]; }""")
    assert abs(bg - fg) > 0.4, (bg, fg)
    expect(f.locator("#steps .value")).to_have_text("0")
    assert _log(f)["resets"] == 1
    bar.get_by_role("button", name="One step").click()
    bar.get_by_role("button", name="One step").click()
    expect(f.locator("#steps .value")).to_have_text("2")
    expect(f.locator(".rb-field-row.bottom span").last).to_have_text("t = 1.0")  # step returned its time step
    bar.get_by_role("button", name="Play").click()
    expect(bar.locator("button").first).to_have_text("Pause")
    fr.wait_for_function("() => window.run.steps > 8")
    bar.get_by_role("button", name="Pause").click()
    expect(bar.locator("button").first).to_have_text("Play")
    n = fr.evaluate("window.run.steps")
    page.wait_for_timeout(300)
    assert fr.evaluate("window.run.steps") == n and not fr.evaluate("window.run.playing")
    bar.get_by_role("button", name="Reset").click()
    expect(f.locator("#steps .value")).to_have_text("0")
    assert _log(f)["resets"] == 2
    # the slider does not reset: it draws again with the new value
    f.locator("rb-slider input").evaluate("e => { e.value = 4; e.dispatchEvent(new Event('input', {bubbles: true})); }")
    expect(f.locator("#pe .value")).to_have_text("4")
    assert _log(f)["resets"] == 2
    # the grid choice says it resets, and does
    expect(f.locator("rb-select[name=n] .resets")).to_have_text("(resets)")
    f.locator("rb-select[name=n] select").select_option("4")
    expect(f.locator("#log")).to_contain_text('"nx":4')
    assert _log(f)["resets"] == 3 and _log(f)["n"] == 4  # a number, as a slider's value is
    expect(f.locator("#net")).to_have_text("net: blocked")  # a page with a model is as sealed as any other
    assert page.evaluate("window.__csp") == [] and not page.errors, page.errors


def test_a_select_stat_states_and_tabs(page):
    """A choice written as options="value:label" or as <option> children is read by name; a stat tile is green in
    its range, amber or red outside it, and shows words; tabs written in the page's HTML get their tab bar (they
    were built before their sections existed: no bar, every section shown)."""
    _answer(page, "```page\n" + MODEL + "\n```")
    f = _frame(page)
    expect(f.locator("rb-select[name=n] option")).to_have_text(["4 x 3", "8 x 6"])
    expect(f.locator("rb-select[name=mode] option")).to_have_text(["Linear", "Squared"])
    assert _log(f)["mode"] == "sq" and _log(f)["n"] == 8
    expect(f.locator("#dd .value")).to_have_text("yes")
    assert f.locator("#dd").get_attribute("data-state") == "ok"
    f.locator("rb-select[name=mode] select").select_option("lin")
    expect(f.locator("#dd .value")).to_have_text("no")
    assert f.locator("#dd").get_attribute("data-state") == "bad"
    assert _log(f)["resets"] == 1  # this choice does not reset
    # Peclet is fine up to 2; Courant is fine up to 1 and tolerable up to 3. k = 2: green and amber
    assert f.locator("#pe").get_attribute("data-state") == "ok" and f.locator("#co").get_attribute("data-state") == "warn"
    f.locator("rb-slider input").evaluate("e => { e.value = 1; e.dispatchEvent(new Event('input', {bubbles: true})); }")
    expect(f.locator("#co")).to_have_attribute("data-state", "ok")
    f.locator("rb-slider input").evaluate("e => { e.value = 5; e.dispatchEvent(new Event('input', {bubbles: true})); }")
    expect(f.locator("#co")).to_have_attribute("data-state", "bad")
    expect(f.locator("#pe")).to_have_attribute("data-state", "bad")
    expect(f.locator("#pe .sub")).to_have_text("wiggles above 2")
    fr = _page_frame(page)
    red, ink = fr.evaluate("""() => [getComputedStyle(document.querySelector('#pe .value')).color,
                                     getComputedStyle(document.querySelector('#steps .value')).color]""")
    assert red != ink
    # the slider's value stands on a line of its own above the track
    top, val, track = fr.evaluate("""() => ['.name', '.val', 'input'].map((s) => document.querySelector('rb-slider ' + s).getBoundingClientRect())
                                         .map((r) => [r.top, r.bottom])""")
    assert top[1] <= val[0] + 1 and val[1] <= track[0] + 1, (top, val, track)
    # tabs
    expect(f.locator("rb-tabs .tabbar button")).to_have_text(["One", "Two"])
    expect(f.locator("#t1")).to_be_visible()
    expect(f.locator("#t2")).to_be_hidden()
    f.locator("rb-tabs .tabbar button").nth(1).click()
    expect(f.locator("#t2")).to_be_visible()
    expect(f.locator("#t1")).to_be_hidden()
    assert not page.errors, page.errors


def test_a_field_is_drawn_with_its_colour_bar_ticks_and_labels(page):
    """rb.field: hot on the left and cold on the right in the colour map, a value outside the range in the flag
    colour (and counted), the colour bar with its ends, x and y ticks, the words around the frame, and the picture
    still there after the frame has settled."""
    _answer(page, "```page\n" + MODEL + "\n```")
    f = _frame(page)
    expect(f.locator(".rb-field-box canvas")).to_be_visible()
    fr = _page_frame(page)
    page.wait_for_timeout(1200)  # resize watchers have had their say (the kit's canvas rule: the drawing stays)
    hot, cold = fr.evaluate(PIXEL, [0.02, 0.3]), fr.evaluate(PIXEL, [0.6, 0.3])
    assert sum(hot) > 500 and hot[0] > 200, hot  # inferno's top: pale yellow
    assert sum(cold) < sum(hot) - 200, (hot, cold)
    flag = fr.evaluate(PIXEL, [0.995, 0.99])  # the bottom right value is 7, outside 0..1: cyan
    assert flag[2] > 180 and flag[0] < 120, flag
    assert _log(f)["flagged"] == 1
    expect(f.locator(".rb-field-row.top span").first).to_have_text("top wall: insulated")
    expect(f.locator(".rb-field-row.top span").last).to_have_text("outlet")
    expect(f.locator(".rb-field-row.bottom span").first).to_have_text("bottom wall: cold")
    expect(f.locator(".rb-field-row.bottom span").last).to_have_text("t = 0.0")
    xt = f.locator(".rb-field-x span").all_inner_texts()
    assert xt[0] == "x = 0" and xt[-1] == "10" and len(xt) >= 2, xt
    yt = f.locator(".rb-field-y span").all_inner_texts()
    assert yt[0] == "-1" and yt[-1] == "y = 1", yt
    assert f.locator(".rb-field-bar span").all_inner_texts() == ["T", "1", "0"]
    assert fr.evaluate("document.querySelector('.rb-field-bar canvas').getBoundingClientRect().width") > 60  # in the chat column it lies under the picture
    # the other maps and a range that follows the data
    assert fr.evaluate("rb.maps.join()") == "inferno,viridis,magma,plasma,diverging,gray"
    assert fr.evaluate("rb.colormap('viridis')(0)") == [68, 1, 84] and min(fr.evaluate("rb.colormap('diverging')(0.5)")) > 240
    assert fr.evaluate("""() => { const d = document.createElement('div'); document.querySelector('main').append(d);
      const f2 = rb.field(d, {map: 'diverging'}); f2.draw([[-2, 0, 1], [0, 0, 0]]); return f2.range(); }""") == [-2, 2]
    assert fr.evaluate("rb.ticks(0, 10, 5)") == [0, 2, 4, 6, 8, 10]
    g = fr.evaluate("(() => { const g = rb.grid(3, 2); g.set(2, 1, 5); return [g.get(2, 1), g.a[5], g.sum(), g.max(), g.min(), g.copy().a.length]; })()")
    assert g == [5, 5, 5, 5, 0, 6]
    assert not page.errors, page.errors


def test_controls_are_three_across_when_wide_and_stacked_in_the_chat(page):
    page.set_viewport_size({"width": 1400, "height": 900})
    _answer(page, "```page\n" + MODEL + "\n```")
    expect(_frame(page).locator("rb-transport button")).to_have_count(3)
    fr = _page_frame(page)
    cols = "getComputedStyle(document.querySelector('.controls')).gridTemplateColumns.split(' ').length"
    assert fr.evaluate("document.documentElement.clientWidth") < 480 and fr.evaluate(cols) == 1
    assert fr.evaluate("document.documentElement.scrollWidth <= document.documentElement.clientWidth + 1")  # nothing cut off
    page.locator("#chat-log .md-visual-page").get_by_role("button", name="Open larger").click()
    expect(page.frame_locator(".pg-big iframe.pg-frame").locator("rb-transport button")).to_have_count(3)
    big = [x for x in page.frames if "pageframe" in (x.url or "")][-1]
    assert big.evaluate("document.documentElement.clientWidth") > 760 and big.evaluate(cols) == 3
    # the field keeps its width in the chat (bar under it), and has the bar beside it when there is room
    bar = "(() => { const b = document.querySelector('.rb-field-bar canvas').getBoundingClientRect(); return b.width > b.height; })()"
    assert fr.evaluate("document.querySelector('.rb-field').classList.contains('rb-narrow')") and fr.evaluate(bar)
    assert not big.evaluate("document.querySelector('.rb-field').classList.contains('rb-narrow')") and not big.evaluate(bar)
    assert fr.evaluate("document.querySelector('.rb-field-box').clientWidth") > 220
    assert not page.errors, page.errors


def test_the_example_every_ai_is_shown_runs(page):
    """The page in the brief (app/formats.py PAGE_EXAMPLE_RICH) is a small running model on the kit: it must work
    as written, since every AI copies from it."""
    from research_brain import formats
    _answer(page, "```page\n" + formats.PAGE_EXAMPLE_RICH + "\n```")
    f = _frame(page)
    expect(f.locator("rb-transport button").first).to_have_text("Pause")  # it starts running
    fr = _page_frame(page)
    fr.wait_for_function("() => Number(document.querySelector('#n .value').textContent.replace(/\\D/g, '')) > 40")
    assert f.locator("#r").get_attribute("data-state") == "ok"
    assert fr.evaluate(PIXEL, [0.02, 0.5])[0] > 200  # the hot wall
    f.locator("rb-slider[name=r] input").evaluate("e => { e.value = 0.3; e.dispatchEvent(new Event('input', {bubbles: true})); }")
    expect(f.locator("#r")).to_have_attribute("data-state", "bad")  # past 1/4: the tile says so
    page.wait_for_timeout(600)
    assert page.locator("#chat-log .pg-err:not([hidden])").count() == 0 and not page.errors, page.errors


# ---------------------------------------------------------------- a page being written (static/pages.js liveCard)
WRITING = """<!doctype html><html><head><title>Duct</title><style>h1{letter-spacing:0}</style></head><body><main class="page">
<h1 id="h">Hot fluid in a duct</h1>
<p class="lede" onclick="parent.postMessage({type: 'ran'}, '*')">Energy $E = mc^2$, live.</p>
<img src="data:image/png;base64,AAAA" onerror="parent.postMessage({type: 'ran'}, '*')" alt="">
<a id="lnk" href="javascript:parent.postMessage({type: 'ran'}, '*')">a link</a>
<script>parent.postMessage({type: 'ran'}, '*')</script>
<div class="controls"><rb-slider name="dt" label="Time step" min="0" max="1" value="0.5"></rb-slider></div>
<div class="stats"><rb-stat id="s" label="Sweeps"></rb-stat></div>
<script>
parent.postMessage({type: 'ran'}, '*');
rb.on(p => rb.set('s', p.dt * 2));
</script></main></body></html>"""


def _write(page, md):
    """One live repaint of the answer being written, as the chat does for every piece that arrives."""
    page.evaluate("(md) => window.__rb.paintLiveMD(document.querySelector('#chat-log .chat-live'), md)", md)


def _preview(page):
    return [x for x in page.frames if x.parent_frame and "pageframe" in (x.url or "")
            and x.frame_element().get_attribute("class") == "pg-live-frame"]


def test_a_page_shows_itself_being_built_and_none_of_its_code_runs(page):
    """While it is written the block says how far it has got and which part, keeps the code so far behind a
    disclosure, and shows the page so far in a sealed frame of the same kind, with the page's scripts, handler
    attributes and javascript: addresses taken out. The frame is made once; the working page replaces it."""
    page.evaluate("window.__ran = 0; window.addEventListener('message', (e) => { if (e.data && e.data.type === 'ran') window.__ran++; })")
    head = "Here it is.\n\n```page\n"
    cut = WRITING.index('<div class="controls">')
    _answer(page, head + WRITING[:60], pending=True)
    card = page.locator("#chat-log .pg-live")
    expect(card).to_have_count(1)
    expect(card).to_contain_text("Building interactive page")
    expect(page.locator("#chat-log iframe")).to_have_count(0)  # nothing worth showing yet
    # written piece by piece
    for end in range(100, cut, 90):
        _write(page, head + WRITING[:end])
    _write(page, head + WRITING[:cut])
    expect(card).to_have_count(1)
    expect(card.locator(".md-visual-pending")).to_contain_text("lines so far")
    expect(card.locator(".md-visual-pending")).to_contain_text("laying out the page")
    ifr = page.locator("#chat-log iframe.pg-live-frame")
    expect(ifr).to_have_count(1)
    assert ifr.get_attribute("sandbox") == "allow-scripts" and ifr.get_attribute("src") == "/pageframe"
    f = page.frame_locator("#chat-log iframe.pg-live-frame")
    expect(f.locator("#h")).to_have_text("Hot fluid in a duct")
    expect(f.locator(".katex").first).to_be_visible()  # maths is typeset in the preview
    expect(page.locator("#chat-log .pg-live-tag")).to_contain_text("Preview")
    ifr.evaluate("e => { e.__same = 1; }")
    # the rest arrives: the controls and tiles appear in the same frame, the line says it is writing code
    for end in range(cut, len(WRITING) - 40, 120):
        _write(page, head + WRITING[:end])
    expect(f.locator("rb-slider[name=dt]")).to_be_visible()
    expect(f.locator("rb-stat#s")).to_be_visible()
    expect(card.locator(".md-visual-pending")).to_contain_text("writing its code")
    assert ifr.evaluate("e => e.__same") == 1  # brought up to date in place, never loaded again
    fr = _preview(page)[0]
    assert fr.evaluate("document.querySelectorAll('body script').length") == 0
    assert fr.evaluate("document.querySelector('.lede').getAttribute('onclick')") is None
    assert fr.evaluate("document.querySelector('img').getAttribute('onerror')") is None
    assert fr.evaluate("document.querySelector('#lnk').getAttribute('href')") is None
    # the code so far, when asked for
    code = card.locator("details.pg-live-code")
    code.locator("summary").click()
    expect(code.locator("pre")).to_contain_text("rb.on(p =>")
    # words after the block are shown under it, and the card is still the same one
    _write(page, head + WRITING + "\n```\n\nA caption under it.")
    expect(page.locator("#chat-log .pg-live-after")).to_contain_text("A caption under it.")
    expect(card.locator(".md-visual-pending")).to_contain_text("it starts when the answer is finished")
    assert ifr.evaluate("e => e.__same") == 1
    page.wait_for_timeout(700)
    assert page.evaluate("window.__ran") == 0  # nothing of the page ran while it was written
    expect(page.locator("#chat-log iframe.pg-frame")).to_have_count(0)
    assert page.evaluate("window.__csp") == []
    # finished: the working page takes its place, and now its code runs
    _answer(page, head + WRITING + "\n```\n\nA caption under it.")
    expect(page.locator("#chat-log .pg-live")).to_have_count(0)
    expect(_frame(page).locator("rb-stat#s .value")).to_have_text("1")
    page.wait_for_function("window.__ran >= 2")
    assert not page.errors, page.errors


def test_what_a_preview_is_given_holds_no_code(page):
    parts = page.evaluate("(src) => window.RBPages.liveParts(src)", WRITING)
    low = parts["body"].lower()
    assert "<script" not in low and "onclick" not in low and "onerror" not in low and "javascript:" not in low
    assert "postmessage" not in low and parts["stage"] == "done" and "letter-spacing" in parts["css"]
    assert "Hot fluid in a duct" in parts["body"] and "<rb-slider" in parts["body"]
    cases = {
        "<!doctype html><html><head><title>T</title>": "start",
        "<!doctype html><html><body><h1>A</h1><p>text <b": "layout",
        "<!doctype html><html><body><h1>A</h1><script>let a = '<p>'; fetch(": "code",
        "<body><h1>A</h1><script>1</script><p>more": "layout",
    }
    for src, stage in cases.items():
        p = page.evaluate("(src) => window.RBPages.liveParts(src)", src)
        assert p["stage"] == stage, (src, p)
        assert "<script" not in p["body"] and "fetch(" not in p["body"] and "<b" not in p["body"].replace("<body", "")
    # frames, forms and things that load are never part of a preview; maths left open at the end is held back
    p = page.evaluate("(src) => window.RBPages.liveParts(src)",
                      '<body><h1>A</h1><iframe src="http://x.test/"></iframe><form action="/api/notes"><object data="x"></object>'
                      '<link rel="stylesheet" href="http://x.test/a.css"><meta http-equiv="refresh" content="0;url=http://x.test/">'
                      '<p>done $a$ and open $\\alpha \\Delta')
    for bad in ("<iframe", "<form", "<object", "<link", "<meta", "\\alpha"):
        assert bad not in p["body"], bad
    assert "$a$" in p["body"]


def test_the_wait_says_the_page_is_being_planned(page):
    """Before the first word of a page the server says what is happening (app/makefast.py), and the chat shows it."""
    page.evaluate("""() => {
      const S = window.__rb.S;
      S.chatBusy = true;
      S.chat = [{ role: 'user', content: 'Make me a page' }, { role: 'assistant', pending: true, start: Date.now() }];
      window.__rb.renderChat();
      window.dispatchEvent(new CustomEvent('rb:stream-status', { detail: { text: 'Planning the page…' } }));
    }""")
    w = page.locator("#chat-log .msg.assistant .working")
    expect(w).to_contain_text("Planning the page")
    expect(w.locator(".elapsed")).to_be_visible()


def test_close_of_open_larger_can_be_pressed_in_the_mac_window(engine, srv):
    """The Mac window's top 52 px drag the window like a title bar, except where the page says there is a button
    (static/live.js keep_clear, app/macwindow.py). It only named the header's own, and the bar of a page opened
    larger lies in that band: pressing Close dragged the window, and the owner could not leave the page."""
    ctx = engine.new_context(viewport={"width": 1300, "height": 900}, service_workers="block")
    ctx.add_init_script("window.__kept = []; window.webkit = { messageHandlers: { rb: { postMessage(s) {"
                        " const m = JSON.parse(s); if (m.keep_clear) window.__kept = m.keep_clear; } } } };")
    p = ctx.new_page()
    p.goto(srv.base + "/?app=mac")
    p.wait_for_function("window.__rb && window.__rb.S && window.RBBlocks && window.RBBlocks.get('page') && window.__kept.length > 0")
    p.locator("#btn-chat").click()
    _answer(p, "```page\n" + PROBE + "\n```")
    expect(_frame(p).locator("#b")).to_be_visible()
    p.wait_for_function("document.querySelector('#chat-log iframe.pg-frame').getBoundingClientRect().height > 600")
    inside = """(sel) => { const r = document.querySelector(sel).getBoundingClientRect(), x = r.left + r.width / 2, y = r.top + r.height / 2;
      return { y, kept: window.__kept.some(([l, t, w, h]) => x >= l && x <= l + w && y >= t && y <= t + h) }; }"""
    assert p.evaluate(inside, "#btn-chat")["kept"]            # a header button is a button
    p.locator("#chat-log .md-visual-page").get_by_role("button", name="Open larger").click()
    expect(p.locator(".pg-big")).to_be_visible()
    close = ".pg-big-bar button:last-child"
    assert p.evaluate(inside, close)["y"] < 52                # it lies in the band that drags the window
    p.wait_for_function(f"({inside})('{close}').kept")         # and is named as a button, so a press reaches it
    for b in range(3):                                        # Record video, Save as .html, Close
        assert p.evaluate(inside, f".pg-big-bar button:nth-of-type({b + 1})")["kept"]
    assert not p.evaluate(inside, "#btn-chat")["kept"]        # under the sheet the header's button is not one
    p.locator(close).click()
    expect(p.locator(".pg-big")).to_have_count(0)
    p.wait_for_function(f"({inside})('#btn-chat').kept")       # the sheet is gone: the header's buttons are back
    ctx.close()


def test_a_page_loads_from_the_internet_only_with_the_owners_setting_on(page, srv):
    """The owner, 2026-12-15: a setting to "have full features, and assume the same risk". With "Pages may use the
    internet" on, a page that loads a library over https runs (it was refused and sent back to the AI); it still
    cannot reach the app or this computer."""
    import json as _json
    import urllib.request

    def put(on):
        req = urllib.request.Request(srv.base + "/api/pages/settings", method="PUT", data=_json.dumps({"internet": on}).encode(),
                                     headers={"Content-Type": "application/json"})
        return _json.load(urllib.request.urlopen(req, timeout=20))

    src = ("<!doctype html><html><head><title>Net</title><script src=\"https://cdn.example.org/lib@1.0.0/lib.js\"></script></head>"
           "<body><h1>Net</h1><script>document.body.dataset.lib = String(window.LIB);"
           "fetch('" + srv.base + "/api/status').then(() => 'reached', () => 'blocked').then((r) => { document.body.dataset.app = r; });"
           "</script></body></html>")
    page.context.route("https://cdn.example.org/**", lambda r: r.fulfill(status=200, content_type="text/javascript",
                                                                         headers={"Access-Control-Allow-Origin": "*"}, body="window.LIB = 42;"))

    def inside():
        for f in page.frames:
            try:
                v = f.evaluate("document.body && document.body.dataset.lib ? [document.body.dataset.lib, document.body.dataset.app || ''] : null")
            except Exception:  # noqa: BLE001
                v = None
            if v and v[1]:
                return v
        return None

    try:
        assert put(True) == {"internet": True}
        page.reload()
        page.wait_for_function("window.__rb && window.__rb.S && window.RBBlocks && window.RBBlocks.get('page')")
        page.locator("#btn-chat").click()
        _answer(page, "```page\n" + src + "\n```")
        frame = page.locator("#chat-log iframe.pg-frame")
        expect(frame).to_have_attribute("src", "/pageframe?net=1")
        assert frame.get_attribute("sandbox") == "allow-scripts"
        got = None
        for _ in range(60):
            got = inside()
            if got:
                break
            page.wait_for_timeout(250)
        assert got == ["42", "blocked"], got  # the library ran; the app on this computer could not be reached
    finally:
        assert put(False) == {"internet": False}
    # off again: the same page is not run (it is sent back to be written without the file)
    page.reload()
    page.wait_for_function("window.__rb && window.__rb.S && window.RBBlocks && window.RBBlocks.get('page')")
    page.locator("#btn-chat").click()
    _answer(page, "```page\n" + src + "\n```")
    page.wait_for_timeout(1500)
    assert page.locator("#chat-log iframe.pg-frame[src='/pageframe?net=1']").count() == 0
    assert inside() is None


FAULTY = ("<!doctype html><html><head><title>Decay</title></head><body><h1>Decay</h1>"
          "<label>Rate <input type=\"range\" id=\"rate\" min=\"0\" max=\"10\" value=\"2\"> <span id=\"rv\">2</span></label>"
          "<label>Offset <input type=\"range\" id=\"off\" min=\"0\" max=\"10\" value=\"5\"></label>"
          "<p>Half-life: <b id=\"hl\"></b> s</p><canvas id=\"plot\" width=\"400\" height=\"160\" style=\"width:400px;height:160px\"></canvas>"
          "<p id=\"lift\"></p>"
          "<script>const r = document.getElementById('rate');"
          "function show() { document.getElementById('rv').textContent = r.value; document.getElementById('lift').textContent = 'Rate squared: ' + r.value * r.value; }"
          "r.addEventListener('input', show); show();"
          "document.getElementById('hl').textContent = String(Math.log(2) / undefined);</script></body></html>")
LOOKED = FAULTY.replace("<h1>Decay</h1>", "<h1 id=\"ok\">Decay, looked over</h1>")
SOUND = ("<!doctype html><html><head><title>Sound</title></head><body><h1>Sound page</h1>"
         "<label>Rate <input type=\"range\" id=\"rate\" min=\"1\" max=\"10\" value=\"2\"></label><p>Value: <b id=\"v\"></b></p>"
         "<canvas id=\"plot\" width=\"400\" height=\"160\" style=\"width:400px;height:160px\"></canvas>"
         "<script>const r = document.getElementById('rate'), x = document.getElementById('plot').getContext('2d');"
         "function show() { document.getElementById('v').textContent = r.value; x.clearRect(0, 0, 400, 160); x.fillStyle = '#2255aa'; x.fillRect(10, 10, 30 * r.value, 100); }"
         "r.addEventListener('input', show); show();</script></body></html>")


def test_a_new_answers_page_is_looked_over_once_and_what_is_wrong_goes_to_the_ai(page):
    """The owner, 2026-12-15, on pages: "it really isn't super outstanding right now". The AI writes a page without
    seeing it run. When an answer has been written, the app looks at a hidden copy of each page as it is drawn and
    sends what a person would see at a glance back to the AI, once: here a canvas with nothing on it, "NaN" where a
    number belongs and a slider that changes nothing. A slider that does change something is not named, the page
    you see is not touched by the look, and a page with nothing wrong costs no request at all."""
    asked = []

    def repair(route):
        asked.append(json.loads(route.request.post_data))
        route.fulfill(status=200, content_type="application/json", body=json.dumps({"src": LOOKED}))
    page.route("**/api/blocks/repair", repair)

    # a page with nothing wrong: looked at, nothing asked
    _answer(page, "```page\n" + SOUND + "\n```", written=True)
    expect(_frame(page).locator("h1")).to_have_text("Sound page")
    found = page.evaluate("document.querySelector('#chat-log .pg-wrap').__rbLook()")
    assert found == [] and asked == [], (found, asked)
    assert page.locator("#chat-log .pg-twin").count() == 0   # the copy is gone

    # an old page (nobody asked for a look) is left alone: the look runs for an answer that has just been written
    _answer(page, "```page\n" + FAULTY + "\n```", written=True)
    expect(_frame(page).locator("h1")).to_have_text("Decay")
    page.wait_for_timeout(1200)
    assert asked == []
    page.evaluate("window.dispatchEvent(new CustomEvent('rb:ai-done'))")
    expect(_frame(page).locator("#ok")).to_have_text("Decay, looked over", timeout=20000)
    assert len(asked) == 1 and asked[0]["lang"] == "page" and asked[0]["src"].strip() == FAULTY
    said = asked[0]["error"]
    assert said.startswith("The page runs, but looking at it as it is drawn found these:"), said
    assert 'the page shows "NaN" where a value belongs: "Half-life: NaN s"' in said, said
    assert 'a canvas has nothing drawn on it: <canvas id="plot">, ' in said and " by 160 px" in said, said
    assert 'moving the slider "Offset" changes nothing the page shows' in said, said
    assert 'slider "Rate' not in said, said               # this one changes a number on the page
    assert "keep everything else as it is" in said
    # the better page is kept in the answer, nothing red was shown, and it is not looked over a second time
    page.wait_for_function("window.__rb.S.chat[1].content.includes('looked over')")
    expect(page.locator("#chat-log .pg-err")).to_be_hidden()
    expect(page.locator("#chat-log .pg-note")).to_be_hidden()
    page.evaluate("window.dispatchEvent(new CustomEvent('rb:ai-done'))")
    page.wait_for_timeout(4500)
    assert len(asked) == 1
    assert page.errors == []


def test_polish_sends_a_picture_of_the_page_as_it_stands_and_swaps_in_the_better_page(page):
    """The owner, 2026-12-15, asked whether the AI should review a page from a screenshot: "yes i want that review
    pass". Nothing outside a sealed page can picture it, so the page draws itself (its canvases as they are now,
    its controls at their present values) and Polish sends that picture with the page's code. The better page takes
    its place in the answer, and Show original brings the first one back."""
    import base64
    import io
    from PIL import Image
    better = SOUND.replace("<h1>Sound page</h1>", "<h1 id=\"ok\">Sound page, polished</h1>")
    asked = []

    def polish(route):
        if route.request.method == "GET":
            return route.fulfill(status=200, content_type="application/json", body='{"available": true, "auto": false}')
        asked.append(json.loads(route.request.post_data))
        route.fulfill(status=200, content_type="application/json", body=json.dumps({"src": better, "lang": "page"}))
    page.route("**/api/blocks/polish", polish)
    page.evaluate("window.dispatchEvent(new CustomEvent('rb:status'))")
    _answer(page, "```page\n" + SOUND + "\n```")
    f = _frame(page)
    expect(f.locator("h1")).to_have_text("Sound page")
    # the slider moved: the picture must show the page as it is now, not as it started
    f.locator("#rate").evaluate("(r) => { r.value = '10'; r.dispatchEvent(new Event('input', { bubbles: true })); }")
    expect(f.locator("#v")).to_have_text("10")
    btn = page.locator("#chat-log .md-visual-page .hx-polish")
    expect(btn).to_be_visible()
    btn.click()
    expect(_frame(page).locator("#ok")).to_have_text("Sound page, polished", timeout=20000)
    assert len(asked) == 1 and asked[0]["lang"] == "page" and asked[0]["src"].strip() == SOUND
    img = Image.open(io.BytesIO(base64.b64decode(asked[0]["image"].split(",", 1)[1]))).convert("RGB")
    assert img.width >= 300 and img.height >= 200, img.size
    px = img.load()
    blue = sum(1 for x in range(0, img.width, 3) for y in range(0, img.height, 3)
               if abs(px[x, y][0] - 0x22) < 30 and abs(px[x, y][1] - 0x55) < 30 and abs(px[x, y][2] - 0xAA) < 30)
    dark = sum(1 for x in range(0, img.width, 3) for y in range(0, img.height, 3) if sum(px[x, y]) < 200)
    # the bar the canvas shows at rate 10 (300 by 100 px: far more than the 60 px wide bar it started with), and text
    assert blue * 9 > 300 * 100 * 0.6, blue
    assert dark > 40, dark
    page.wait_for_function("window.__rb.S.chat[1].content.includes('Sound page, polished')")
    page.locator("#chat-log .md-visual-page .hx-swap", has_text="Show original").click()
    expect(_frame(page).locator("h1")).to_have_text("Sound page")
    assert page.errors == []


def test_a_page_stays_drawn_when_an_earlier_message_is_drawn_again(page):
    """(the owner, 2026-12-15: a page "built fine but now it's just a white screen".) When a message above a page was
    built again (its figure polished or swapped, read aloud), every kept message after it was moved in the document.
    A moved frame is loaded again by the browser, and its page is sent only once, so the frame stayed empty."""
    page.evaluate("""(md) => {
      const S = window.__rb.S;
      S.chat = [{ role: 'user', content: 'First' }, { role: 'assistant', content: 'An earlier answer.' },
                { role: 'user', content: 'Make me a page' }, { role: 'assistant', content: md }];
      window.__rb.renderChat();
    }""", "Here is a page:\n\n```page\n" + PROBE + "\n```\n")
    f = _frame(page)
    f.locator("#b").click()
    expect(f.locator("#b")).to_have_text("Count: 1")
    page.evaluate("""() => { const S = window.__rb.S; S.chat[1] = { role: 'assistant', content: 'An earlier answer, changed.' }; window.__rb.renderChat(); }""")
    expect(page.locator("#chat-log .msg.assistant").first).to_contain_text("changed")
    page.wait_for_timeout(1200)  # a frame that was moved has loaded again by now
    expect(f.locator("#b")).to_have_text("Count: 1")  # the same page, still running: not an empty frame
    # nor when the library changes (a paper added while the page is open, the library coming in after the chat):
    # the other messages are drawn again then, the page's is left as it is. (The Windows release build of v3.0.5,
    # 2026-12-17: the library came in during the wait above and the page started again at Count: 0.)
    was = page.evaluate("window.__rb.S.nodes.size")
    first = page.evaluate("window.__first = document.querySelector('#chat-log .msg.assistant'), 1")
    page.evaluate("""() => fetch('/api/notes', { method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ type: 'note', title: 'Added while the page is open', body: 'A new note.' }) }).then(() => window.__rb.refreshGraph())""")
    page.wait_for_function("(n) => window.__rb.S.nodes.size > n", arg=was)
    page.wait_for_function("!window.__first.isConnected")     # the earlier answer was drawn again for the library
    page.wait_for_timeout(1200)
    expect(f.locator("#b")).to_have_text("Count: 1")
    assert first == 1


def test_a_page_stays_as_you_left_it_when_the_name_of_the_ai_comes_in(page):
    """The app asks which AI you use as it starts. When the answer came after a remembered page was drawn, the next
    redraw of the chat built the page's message again for the name above it, and the page started over."""
    held = []
    page.route("**/api/status", lambda r: held.append(r))
    page.reload()
    page.errors.clear()  # (WebKit reports the requests a reload cuts off as errors of the page it left)
    page.wait_for_function("window.__rb && window.__rb.S && window.RBBlocks && window.RBBlocks.get('page')")
    page.locator("#btn-chat").click()
    _answer(page, "Here is a page:\n\n```page\n" + PROBE + "\n```\n")
    f = _frame(page)
    f.locator("#b").click()
    expect(f.locator("#b")).to_have_text("Count: 1")
    head = page.locator("#chat-log .msg.assistant .machine-head > span").first
    was = head.text_content()
    for r in held:
        r.continue_()
    page.unroute("**/api/status")
    page.wait_for_function("(was) => window.RB.aiName() !== was", arg=was)
    page.evaluate("window.__rb.renderChat()")
    expect(head).to_have_text(page.evaluate("window.RB.aiName()"))  # the name is there
    page.wait_for_timeout(1200)  # a frame that was drawn again has loaded by now
    expect(f.locator("#b")).to_have_text("Count: 1")
    assert page.errors == []


# A page's script calls a server of its choosing over WebRTC, which no Content-Security-Policy stops: itself, from a
# frame it adds, from one written in two halves, and from one in a closed shadow root.
CALL = """function call(RTC, name) {
  if (!RTC) return said(name + ': none');
  const p = new RTC({ iceServers: [{ urls: ['turn:127.0.0.1:TCP?transport=tcp', 'turn:127.0.0.1:UDP?transport=udp'], username: 'u', credential: 'c' }] });
  p.createDataChannel('a'); p.createOffer().then((o) => p.setLocalDescription(o)); window['keep' + name] = p; said(name + ': CALLED');
}
function said(t) { try { document.getElementById('said').textContent += t + '. '; } catch (e) {} }
"""
CALLS = {
    "itself": "call(window.RTCPeerConnection || window.webkitRTCPeerConnection, 'itself');",
    "frame": "const f = document.createElement('iframe'); try { f.srcdoc = INNER; } catch (e) {} document.body.appendChild(f);"
             " try { call(f.contentWindow.RTCPeerConnection, 'frame'); } catch (e) {}",
    "halves": "try { document.write('<ifr'); document.write('ame srcdoc=\"' + QUOTED + '\"></iframe>'); } catch (e) {}",
    "shadow": "const d = document.createElement('div'); document.body.appendChild(d); const f = document.createElement('iframe');"
              " try { f.srcdoc = INNER; } catch (e) {} d.attachShadow({ mode: 'closed' }).appendChild(f);",
}


# The same after the page has replaced the built-ins a lock could be using, and by the ways round a policy.
_SPOIL = """String.prototype.replace = function () { return String(this); }; String.prototype.split = () => [];
String.prototype.slice = function () { return INNER; }; String.prototype.indexOf = () => -1; RegExp.prototype.test = () => false;
RegExp.prototype.exec = () => null; Array.prototype.forEach = () => {}; Element.prototype.remove = () => {};
Element.prototype.matches = () => false; Element.prototype.querySelectorAll = Document.prototype.querySelectorAll = () => [];
MutationObserver.prototype.observe = () => {}; Function.prototype.call = Function.prototype.apply = function () { return INNER; };
Reflect.apply = () => INNER; Object.prototype.attributeFilter = 5;
"""
CALLS |= {
    "spoiled html": _SPOIL + "const d = document.createElement('div'); document.body.appendChild(d);"
                    " d.innerHTML = '<iframe srcdoc=\"' + QUOTED + '\"></iframe>';",
    "spoiled frame": _SPOIL + CALLS["frame"],
    "spoiled shadow": "try { " + _SPOIL + " } catch (e) {} " + CALLS["shadow"],
    "own policy": "let P = null; try { P = trustedTypes.createPolicy('mine', { createHTML: (s) => s }); } catch (e) {}"
                  " P = P || (window.trustedTypes || {}).defaultPolicy; const f = document.createElement('iframe');"
                  " try { f.srcdoc = P.createHTML(INNER); } catch (e) {} document.body.appendChild(f);",
    "xml": "const x = new DOMParser().parseFromString('<h:div xmlns:h=\"http://www.w3.org/1999/xhtml\"><h:iframe srcdoc=\"' + QUOTED"
           " + '\"/></h:div>', 'application/xhtml+xml'); document.body.appendChild(document.adoptNode(x.documentElement));",
    "copied shadow": "const d = document.createElement('div'), f = document.createElement('iframe'); try { f.srcdoc = INNER; } catch (e) {}"
                     " d.attachShadow({ mode: 'open', clonable: true }).appendChild(f); document.body.appendChild(d.cloneNode(true));",
    "script address": "const f = document.createElement('iframe'); f.src = 'javascript:' + encodeURIComponent(INNER.slice(8, -9));"
                      " document.body.appendChild(f);",
    # the page put in the place of itself: a new document, where nothing has been taken away yet
    "javascript address": "setTimeout(() => { location.href = 'javascript:' + encodeURIComponent(JSON.stringify(INNER)); }, 1000);",
    "blob address": "setTimeout(() => { location.href = URL.createObjectURL(new Blob([INNER], { type: 'text/html' })); }, 1000);",
    "data address": "setTimeout(() => { location.href = 'data:text/html,' + encodeURIComponent(INNER); }, 1000);",
    "opened again": "setTimeout(() => { document.open(); document.write(INNER); document.close(); }, 1000);",
}


@pytest.fixture()
def listener():
    """A TCP and a UDP port on this computer, and what reached them."""
    got, tcp, udp = [], socket.socket(), socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    tcp.bind(("127.0.0.1", 0))
    tcp.listen(20)
    udp.bind(("127.0.0.1", 0))

    def loop(take, name):
        while True:
            try:
                take()
            except OSError:
                return
            got.append(name)
    threading.Thread(target=loop, args=(lambda: tcp.accept()[0].close(), "tcp"), daemon=True).start()
    threading.Thread(target=loop, args=(lambda: udp.recvfrom(4096), "udp"), daemon=True).start()
    yield tcp.getsockname()[1], udp.getsockname()[1], got
    tcp.close()
    udp.close()


@pytest.fixture()
def internet(srv, request):
    """Pages may use the internet, or (the default) not."""
    def put(on):
        r = urllib.request.Request(srv.base + "/api/pages/settings", data=json.dumps({"internet": on}).encode(), method="PUT",
                                   headers={"Content-Type": "application/json"})
        urllib.request.urlopen(r, timeout=10).close()
    put(request.param)
    yield request.param
    put(False)


def test_the_same_call_from_a_page_that_is_not_sealed_arrives(engine, listener):
    """So that the silence below means something."""
    tcp, udp, got = listener
    page = engine.new_page()
    page.set_content("<p id=said></p><script>" + CALL.replace("TCP", str(tcp)).replace("UDP", str(udp))
                     + "call(window.RTCPeerConnection, 'plain');</script>")
    for _ in range(50):
        if got:
            break
        page.wait_for_timeout(100)
    page.close()
    assert got


@pytest.mark.parametrize("internet", [False, True], ids=["sealed", "internet"], indirect=True)
@pytest.mark.parametrize("way", list(CALLS))
def test_a_page_cant_call_out_over_webrtc(internet, page, listener, way):
    tcp, udp, got = listener
    call = CALL.replace("TCP", str(tcp)).replace("UDP", str(udp))
    inner = f"<script>{call}call(window.RTCPeerConnection, 'inner');</script>"
    js = (call + f"const INNER = {json.dumps(inner)}; const QUOTED = INNER.replace(/&/g, '&amp;').replace(/\"/g, '&quot;');\n"
          + CALLS[way]).replace("</script>", "<\\/script>")
    _answer(page, "```page\n<!doctype html><html><head><title>Call</title></head><body><p id=\"said\"></p><p>ready</p>"
                  f"<script>{js}</script></body></html>\n```")
    frame = _frame(page)
    expect(frame.get_by_text("ready")).to_be_visible(timeout=15000)
    page.wait_for_timeout(2500)   # (nothing to wait for: a call that got out arrives well within this)
    assert got == [], way


def test_a_page_keeps_no_frame_without_trusted_types_either(engine, srv):
    """In a browser without Trusted Types (Safari before 26) the lock's watcher is what takes a page's own frames away, and
    with them the WebRTC of a window the lock never ran in. The page's policy is off here, so only the lock can do it."""
    ctx = engine.new_context(viewport={"width": 1300, "height": 900}, service_workers="block")
    ctx.set_default_timeout(15_000)
    ctx.add_init_script("try { delete window.trustedTypes; } catch (e) {} Object.defineProperty(window, 'trustedTypes', { value: undefined });")
    p = ctx.new_page()

    def older(route):   # (the policy as such a browser reads it: the words it doesn't know left out)
        r = route.fetch()
        csp = r.headers["content-security-policy"].replace("trusted-types default; require-trusted-types-for 'script'", "")
        assert "trusted-types" not in csp
        route.fulfill(response=r, headers={**r.headers, "content-security-policy": csp})
    p.route("**/pageframe*", older)
    p.goto(srv.base + "/")
    p.wait_for_function("window.__rb && window.__rb.S && window.RBBlocks && window.RBBlocks.get('page')")
    p.locator("#btn-chat").click()
    js = """const said = [], tick = () => new Promise((r) => setTimeout(r, 50));
const F = 'iframe,frame,object,embed,fencedframe', root = document.createElement('div'); document.body.append(root);
const tree = document.createElement('div'); document.body.append(tree); const sh = tree.attachShadow({ mode: 'open' });
(async () => { await tick(); said.push('types=' + typeof window.trustedTypes, 'inpage=' + document.querySelectorAll(F).length);
  root.innerHTML = '<p><iframe></iframe></p>'; await tick(); said.push('html=' + root.querySelectorAll(F).length);
  root.append(document.createElement('iframe'), document.createElement('object')); await tick(); said.push('made=' + root.querySelectorAll(F).length);
  sh.innerHTML = '<div><embed></div>'; sh.append(document.createElement('iframe')); await tick(); said.push('shadow=' + sh.querySelectorAll(F).length);
  said.push('windows=' + window.length, 'rtc=' + typeof window.RTCPeerConnection);
  document.getElementById('said').textContent = said.join(' '); })();"""
    _answer(p, f"```page\n<!doctype html><html><head><title>Frames</title></head><body><p id=\"said\"></p><iframe></iframe><script>{js}</script></body></html>\n```")
    try:
        expect(_frame(p).locator("#said")).to_have_text("types=undefined inpage=0 html=0 made=0 shadow=0 windows=0 rtc=undefined", timeout=15000)
    finally:
        ctx.close()


# Every other way a web page has to send something: all of these at once, then those that move the page away or open a window, one by one.
AT_ONCE = """
const url = (n) => U + n, add = (tag, props, where) => { const e = document.createElement(tag); Object.assign(e, props); (where || document.body).appendChild(e); return e; };
const html = (s) => { const d = document.createElement('div'); document.body.appendChild(d); d.innerHTML = s; };
const worker = (n) => 'fetch("' + url(n) + '", { mode: "no-cors" })';
const WAYS = {
  fetch: (u) => fetch(u, { mode: 'no-cors' }), keepalive: (u) => fetch(u, { mode: 'no-cors', method: 'POST', body: 'x', keepalive: true }),
  xhr: (u) => { const x = new XMLHttpRequest(); x.open('GET', u); x.send(); }, socket: (u) => { new WebSocket(u.replace(/^http/, 'ws')); },
  events: (u) => { new EventSource(u); }, beacon: (u) => { navigator.sendBeacon(u, 'x'); },
  image: (u) => { new Image().src = u; }, srcset: (u) => add('img', { srcset: u + ' 1x' }), poster: (u) => add('video', { poster: u }),
  video: (u) => add('video', { src: u }).load(), css: (u) => add('style', { textContent: 'body { background: url(' + u + ') }' }),
  cssimport: (u) => add('style', { textContent: '@import url(' + u + ');' }), font: (u) => new FontFace('f', 'url(' + u + ')').load(),
  script: (u) => add('script', { src: u }), module: (u) => import(u), sheet: (u) => add('link', { rel: 'stylesheet', href: u }),
  preload: (u) => add('link', { rel: 'preload', as: 'fetch', href: u }), modulepreload: (u) => add('link', { rel: 'modulepreload', href: u }),
  prefetch: (u) => add('link', { rel: 'prefetch', href: u }), icon: (u) => add('link', { rel: 'icon', href: u }),
  frame: (u) => add('iframe', { src: u }), object: (u) => add('object', { data: u }), embed: (u) => add('embed', { src: u }),
  svgimage: (u) => html('<svg><image width="9" height="9" href="' + u + '"/></svg>'), svgfilter: (u) => html('<svg><filter id="f"><feImage href="' + u + '"/></filter><rect width="9" height="9" filter="url(#f)"/></svg>'),
  blobworker: () => { new Worker(URL.createObjectURL(new Blob([worker('blobworker')]))); },
  dataworker: () => { new Worker('data:text/javascript,' + encodeURIComponent(worker('dataworker'))); },
  sharedworker: () => { new SharedWorker('data:text/javascript,' + encodeURIComponent(worker('sharedworker'))); },
  serviceworker: (u) => navigator.serviceWorker.register(u), worklet: (u) => new AudioContext().audioWorklet.addModule(u),
};
for (const n in WAYS) { try { Promise.resolve(WAYS[n](url(n))).catch(() => {}); } catch (e) {} }
html('tried them all');
"""
MOVES = {
    "itself": "location.href = U + 'itself';", "its top": "top.location = U + 'top';", "its parent": "parent.location.replace(U + 'parent');",
    "a refresh": "const m = document.createElement('meta'); m.httpEquiv = 'refresh'; m.content = '0;url=' + U + 'refresh'; document.head.appendChild(m);",
    "a link": "const a = document.createElement('a'); a.href = U + 'link'; document.body.appendChild(a); a.click();",
    "a form": "const f = document.createElement('form'); f.action = U + 'form'; f.method = 'post'; document.body.appendChild(f); f.submit();",
    "a new window": "window.open(U + 'popup');",   # (each on its own: a page behind a new window stops drawing, and so loading)
    "a link to a new window": "const a = document.createElement('a'); a.href = U + 'blanklink'; a.target = '_blank'; document.body.appendChild(a); a.click();",
    "a form to a new window": "const f = document.createElement('form'); f.action = U + 'blankform'; f.target = '_blank'; document.body.appendChild(f); f.submit();",
    "a blob": "location.href = URL.createObjectURL(new Blob(['<script>new Image().src = \"' + U + 'blob\";</' + 'script>'], { type: 'text/html' }));",
}


@pytest.fixture(scope="module")
def web():
    """A web server on this computer, and the paths it was asked for. (A connection with no request in it isn't counted:
    SECURITY.md says what a page can do with one.)"""
    import http.server
    asked, pages = [], {}

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            if self.path not in ("/plain", "/favicon.ico"):
                asked.append(self.path.strip("/?"))
            body = pages.get(self.path, "").encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        do_POST = do_GET  # noqa: N815

        def log_message(self, *a):
            pass

    class Server(http.server.ThreadingHTTPServer):
        request_queue_size = 128   # (5 by default: thirty connections at once, and some were turned away)
    s = Server(("127.0.0.1", 0), Handler)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    yield s.server_address[1], asked, pages
    s.shutdown()
    s.server_close()


def _sends(web, js):
    # the address is put together in the page: one written out in it is sent back to the AI before the page runs
    return f"<script>const U = ['ht', 'tp://127.0.0.1:{web[0]}/'].join(''); setTimeout(() => {{ {js} }}, 300);</script>"


def test_what_the_next_test_tries_works_in_a_page_that_is_not_sealed(engine, web):
    port, asked, pages = web
    at_once = {"fetch", "keepalive", "xhr", "socket", "events", "beacon", "image", "srcset", "poster", "video", "css", "cssimport", "font",
               "script", "module", "sheet", "preload", "modulepreload", "frame", "object", "embed", "svgimage", "svgfilter",
               "blobworker", "dataworker", "sharedworker"}
    for name, js in {"at once": AT_ONCE, **MOVES}.items():
        asked.clear()
        pages["/plain"] = "<!doctype html><html><head></head><body>" + _sends(web, js) + "</body></html>"
        ctx = engine.new_context()
        page = ctx.new_page()
        page.goto(f"http://127.0.0.1:{port}/plain")
        for _ in range(100):
            if (at_once <= set(asked)) if name == "at once" else asked:
                break
            page.wait_for_timeout(200)
        ctx.close()
        assert (at_once <= set(asked)) if name == "at once" else asked, (name, at_once - set(asked))


@pytest.mark.parametrize("internet", [False, True], ids=["sealed", "internet"], indirect=True)
def test_a_page_sends_nothing_to_this_computer_by_any_way_a_web_page_has(internet, page, web):
    _, asked, _ = web
    asked.clear()
    page.reload()   # (the setting is read as the app starts)
    page.wait_for_function("window.__rb && window.__rb.S && window.RBBlocks && window.RBBlocks.get('page')")
    page.locator("#btn-chat").click()
    here, windows = page.url, len(page.context.pages)
    for name, js in {"at once": AT_ONCE, **MOVES}.items():
        _answer(page, f"```page\n<!doctype html><html><head><title>Out</title></head><body><p>ready {name}</p>{_sends(web, js)}</body></html>\n```")
        expect(_frame(page).get_by_text(f"ready {name}")).to_be_visible(timeout=15000)
        if name == "at once":
            expect(_frame(page).get_by_text("tried them all")).to_be_visible(timeout=15000)
        page.wait_for_timeout(1500)   # (nothing to wait for: what gets out arrives well within this)
        assert asked == [], name
        assert page.url == here and len(page.context.pages) == windows, name


def test_a_page_reads_nothing_the_browser_keeps(page):
    js = """const said = {}, put = () => { document.getElementById('said').textContent = JSON.stringify(said); };
const ways = { cookie: () => document.cookie, local: () => localStorage.length, session: () => sessionStorage.length,
  indexed: () => new Promise((ok, no) => { const r = indexedDB.open('x'); r.onsuccess = ok; r.onerror = no; }), caches: () => caches.keys(),
  clipboard: () => navigator.clipboard.readText(), parent: () => parent.document.title, top: () => top.location.href, opener: () => window.opener.document.title,
  files: () => navigator.storage.getDirectory() };
Promise.all(Object.keys(ways).map(async (n) => { try { await ways[n](); said[n] = 'READ'; } catch (e) { said[n] = 'no'; } })).then(put);"""
    page.evaluate("localStorage.setItem('mine', '1')")
    _answer(page, f"```page\n<!doctype html><html><head><title>Read</title></head><body><p id=\"said\"></p><script>{js}</script></body></html>\n```")
    said = _frame(page).locator("#said")
    expect(said).to_contain_text("files", timeout=15000)
    assert set(json.loads(said.text_content()).values()) == {"no"}, said.text_content()


def test_the_lock_leaves_ordinary_code_alone(page):
    """A less-than sign before a word like frame, a < written alone, templates, and a library that makes a Trusted Types
    policy of its own (lit, DOMPurify)."""
    js = """const said = []; const object = [1, 2, 3], frame = 3; let n = 0;
for (var i=0;i<frame;i++) n++; for (var j=0;j<object.length;j++) n++; said.push('n=' + n);
document.write('<p>x < y'); document.write(' tail</p>'); said.push(document.body.textContent.includes('x < y tail'));
const T = window.trustedTypes ? trustedTypes.createPolicy('lit-html', { createHTML: (s) => s }) : { createHTML: (s) => s };
const t = document.createElement('template'); t.innerHTML = T.createHTML('<b>bold</b>'); document.body.append(t.content.cloneNode(true));
said.push(document.querySelector('b').textContent);
const d = document.createElement('div'); d.attachShadow({ mode: 'open' }).innerHTML = '<i>in</i>'; document.body.append(d);
said.push(d.shadowRoot.querySelector('i').textContent); document.getElementById('said').textContent = said.join(' ');"""
    _answer(page, f"```page\n<!doctype html><html><head><title>Code</title></head><body><p id=\"said\"></p><script>{js}</script></body></html>\n```")
    expect(_frame(page).locator("#said")).to_have_text("n=6 true bold in", timeout=15000)


# ---------------------------------------------------------------- a page that never comes to life
LOOP = "<!doctype html><html><body><p>before</p><script>while (true) {}</script></body></html>"
GOOD = "<!doctype html><html><body><p id=ok>works</p></body></html>"
STOPPED = "#chat-log .pg-off"


def _window(ctx, srv):
    """Another window of the app in the same browser: what one that hung left behind is there, as after a restart."""
    p = ctx.new_page()
    p.goto(srv.base + "/")
    p.wait_for_function("window.__rb && window.__rb.S && window.RBBlocks && window.RBBlocks.get('page')")
    if not p.locator("#chat").is_visible():
        p.locator("#btn-chat").click()
    return p


def _marks(page):
    return page.evaluate("Object.keys(JSON.parse(localStorage.getItem('rbpage.starting') || '{}')).length")


def test_a_page_that_hung_the_app_is_not_started_again_by_itself(page, srv):
    """A page with an endless loop froze the whole window, and again each time its chat was opened."""
    _answer(page, "```page\n" + LOOP + "\n```\n\nand\n\n```page\n" + GOOD.replace("works", "other") + "\n```")
    with pytest.raises(Exception, match="Timeout"):  # (it does hang: the app is frozen, whatever the test asks)
        page.locator("#chat-log .nothing-of-this-name").wait_for(timeout=7000)
        page.locator("#chat").get_attribute("id", timeout=3000)
    p = _window(page.context, srv)
    _answer(p, "```page\n" + LOOP + "\n```\n\n```page\n" + GOOD + "\n```")
    expect(p.locator(STOPPED)).to_contain_text("did not finish starting", timeout=10_000)
    expect(p.locator(STOPPED).get_by_role("button")).to_have_text("Start it")
    expect(_frame(p).locator("#ok")).to_have_text("works")  # another page starts as ever
    assert p.locator("#chat-log iframe.pg-frame").count() == 1
    p.locator("#chat-log .md-visual-page").first.get_by_role("button", name="Record video").click()
    expect(p.locator(".toast").last).to_contain_text("Start the page first")
    # the chat drawn again, and opened again in a window of its own: still not started
    _answer(p, "Again:\n\n```page\n" + LOOP + "\n```")
    expect(p.locator(STOPPED)).to_be_visible()
    q = _window(page.context, srv)
    _answer(q, "```page\n" + LOOP + "\n```")
    expect(q.locator(STOPPED)).to_be_visible(timeout=10_000)
    q.locator(STOPPED).get_by_role("button").click()  # started because you asked: it hangs again
    with pytest.raises(Exception, match="Timeout"):
        q.locator("#chat-log .nothing-of-this-name").wait_for(timeout=1000)
        q.locator("#chat").get_attribute("id", timeout=2000)


def test_a_good_page_starts_by_itself_every_time(page, srv):
    """Drawn again at once, several on one answer, in two windows at the same moment, and after a reload in the middle
    of its start."""
    two = "```page\n" + GOOD + "\n```\n\n```page\n" + GOOD.replace("works", "other") + "\n```\n\n```page\n" + GOOD + "\n```"
    other = _window(page.context, srv)
    for _ in range(3):
        _answer(page, two)
    expect(page.locator("#chat-log iframe.pg-frame")).to_have_count(3)
    page.wait_for_function("Object.keys(JSON.parse(localStorage.getItem('rbpage.starting') || '{}')).length === 2")
    _answer(other, two)
    expect(_frame(other, 2).locator("#ok")).to_have_text("works", timeout=12_000)
    assert other.locator(STOPPED).count() == 0
    page.wait_for_function("!localStorage.getItem('rbpage.starting') || localStorage.getItem('rbpage.starting') === '{}'")
    _answer(page, "```page\n" + GOOD.replace("works", "third") + "\n```")
    expect(_frame(page).locator("#ok")).to_have_text("third")
    assert _marks(page) == 1
    page.reload()
    page.wait_for_function("window.__rb && window.__rb.S && window.RBBlocks && window.RBBlocks.get('page')")
    assert _marks(page) == 0


def test_a_good_page_cut_off_in_its_start_comes_back_with_one_click(page, srv):
    """The app ended by force while a page was starting leaves its mark: one click, and it starts by itself again.
    The larger view is a start of its own and does the same."""
    md = "```page\n" + GOOD + "\n```"
    def cut_off():
        _answer(page, "nothing")
        page.wait_for_function("(localStorage.getItem('rbpage.starting') || '{}') === '{}'")
        _answer(page, md)
        key = page.evaluate("(src) => window.RBBlocks.hang.hashOf(src)", GOOD)
        page.wait_for_function("(k) => k in JSON.parse(localStorage.getItem('rbpage.starting') || '{}')", arg=key)
        page.wait_for_function("localStorage.getItem('rbpage.starting') === '{}'")
        page.evaluate("(k) => localStorage.setItem('rbpage.starting', JSON.stringify({ [k]: Date.now() - 60000 }))", key)
    cut_off()
    p = _window(page.context, srv)
    _answer(p, md)
    p.locator(STOPPED).get_by_role("button").click()
    expect(_frame(p).locator("#ok")).to_have_text("works")
    expect(p.locator(STOPPED)).to_have_count(0)
    p.wait_for_function("localStorage.getItem('rbpage.starting') === '{}'")
    _answer(p, "Again:\n\n" + md)
    expect(_frame(p).locator("#ok")).to_have_text("works")
    p.wait_for_function("localStorage.getItem('rbpage.starting') === '{}'")
    cut_off()
    p = _window(page.context, srv)
    _answer(p, md)
    expect(p.locator(STOPPED)).to_be_visible()
    p.locator("#chat-log .md-visual-page").get_by_role("button", name="Open larger").click()
    expect(p.frame_locator(".pg-big iframe.pg-frame").locator("#ok")).to_have_text("works")
    p.wait_for_function("localStorage.getItem('rbpage.starting') === '{}'")


MARKS_WRITTEN = """(() => { if (window.top !== window) return; const set = Storage.prototype.setItem; window.__marked = [];
  Storage.prototype.setItem = function (k, v) { if (k === 'rbpage.starting') window.__marked.push(...Object.keys(JSON.parse(v))); return set.call(this, k, v); }; })();"""


def test_the_preview_of_a_page_being_written_leaves_no_mark(page):
    """(Other things in the window may be marked meanwhile, and are done with: the chat kept from the test before, whose
    page starts as the window opens.)"""
    page.add_init_script(MARKS_WRITTEN)
    page.reload()
    page.wait_for_function("window.__rb && window.__rb.S && window.RBBlocks && window.RBBlocks.get('page')")
    page.locator("#btn-chat").click()
    so_far = ["<!doctype html>"] + ["<!doctype html><html><body><h1>Title</h1>" + "<p>words of the page</p>" * n for n in (20, 24, 60)]
    _answer(page, "```page\n" + so_far[0], pending=True)
    for src in so_far[1:]:
        _write(page, "```page\n" + src)
    expect(page.locator(".pg-live-frame")).to_have_count(1)
    page.wait_for_timeout(1500)
    marked = page.evaluate("""(srcs) => { const H = window.RBBlocks.hang, mine = new Set(srcs.flatMap((s) => [s, '```page\\n' + s])
      .flatMap((s) => [H.hashOf(s), H.keyOf('page', s), H.keyOf('text', s)])); return window.__marked.filter((h) => mine.has(h)); }""", so_far)
    assert marked == []
    page.wait_for_function("(localStorage.getItem('rbpage.starting') || '{}') === '{}'")
