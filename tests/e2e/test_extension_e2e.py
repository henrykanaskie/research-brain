"""The Chrome extension, loaded unpacked into Chromium (headless=new), against a real research_brain
server (fake Claude, TF-IDF, temp vault) and a local "paper" page.

Covers annotate mode on an HTML page (select → toolbar → Highlight / Highlight + note with LaTeX → save;
reload → highlights re-anchor, also after the page text shifts), the side list, Copy citation, the popup
(paper, note count, annotate button, no-AI footer) and the PDF flow (popup → /api/import/url (mocked) →
viewer tab, whose toolbar matches the extension's).

Run:   python -m pytest -q tests/e2e/test_extension_e2e.py
Needs: Playwright's own Chromium (python -m playwright install chromium), or another one named by
       RB_E2E_CHROME. Not Google Chrome: it ignores --load-extension. Skipped only when that browser isn't
       installed; one that can't load the extension is a failure. RB_E2E_SHOTS=<dir> saves screenshots.
"""
from __future__ import annotations

import contextlib
import http.server
import io
import json
import os
import re
import shutil
import signal
import threading
import time
import urllib.request
from pathlib import Path

import pytest

from rb_testserver import run_server

ROOT = Path(__file__).resolve().parents[2]
EXT_SRC = ROOT / "extension"

try:
    from playwright.sync_api import expect, sync_playwright
except ImportError:  # pragma: no cover
    pytest.skip("playwright is not installed", allow_module_level=True)

TIMEOUT = 15_000
SHOTS = os.environ.get("RB_E2E_SHOTS")


def shot(page, name, **kw):
    if SHOTS:
        Path(SHOTS).mkdir(parents=True, exist_ok=True)
        page.screenshot(path=str(Path(SHOTS) / f"{name}.png"), **kw)


PAPER_HTML = """<!doctype html><html><head><meta charset="utf-8"><title>[2401.00001] Sheath physics, a primer</title>
<meta name="citation_title" content="Sheath physics, a primer">
<style>body{font:17px/1.6 Georgia,serif;max-width:680px;margin:40px auto;color:#222}</style></head>
<body>{extra}<h1>Sheath physics, a primer</h1>
<h2>2. The Bohm criterion</h2>
<p id="p1">In a collisionless plasma, <span id="t1">the Bohm criterion requires ions to enter the sheath at the sound speed</span>,
which sets the potential drop across the presheath.</p>
<p id="p2">The ion sound speed is <span id="t2">c<sub>s</sub> = (k T<sub>e</sub> / m<sub>i</sub>)<sup>1/2</sup></span>
and the sheath is a few <span id="t3">Debye lengths thick</span>.</p>
<h2>3. Floating potential</h2>
<p id="p3">A floating wall charges negatively until <span id="t4">the electron and ion fluxes balance</span>.</p>
</body></html>"""


class Site:
    """A tiny local web server whose page text the test can change between loads."""

    def __init__(self, port):
        self.pages = {}
        site = self

        class H(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                body, ctype = site.pages.get(self.path.split("?")[0], (None, None))
                if body is None:
                    self.send_response(404); self.end_headers(); return
                self.send_response(200)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *a):
                pass

        self.httpd = http.server.ThreadingHTTPServer(("127.0.0.1", port), H)
        self.httpd.daemon_threads = True
        self.port = self.httpd.server_address[1]
        self.base = f"http://127.0.0.1:{self.port}"
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def html(self, path, text):
        self.pages[path] = (text.encode(), "text/html; charset=utf-8")

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()


def _pdf_bytes(title="Probe theory zqv test document", pages=1) -> bytes:
    from reportlab.lib.pagesizes import letter
    from reportlab.pdfgen import canvas
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=letter)
    c.setTitle(title)
    for i in range(pages):
        c.setFont("Helvetica", 16)
        c.drawString(72, 700, title)
        c.setFont("Helvetica", 13)
        c.drawString(72, 660, "Langmuir probes measure the electron temperature from the I-V curve." + (f" Page {i + 1}." if pages > 1 else ""))
        c.showPage()
    c.save()
    return buf.getvalue()


@pytest.fixture(scope="module")
def env(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("ext")
    vault = tmp / "vault"
    with contextlib.ExitStack() as stack:  # everything started here is torn down, whatever happens
        srv = stack.enter_context(run_server(vault, log_path=tmp / "server.log",
                                             env={"RB_CITES_ON_IMPORT": "0", "RB_WATCH": "0"}))
        base = srv.base
        site = Site(0)  # any free port
        stack.callback(site.close)
        site.html("/paper.html", PAPER_HTML.replace("{extra}", ""))
        site.pages["/probe.pdf"] = (_pdf_bytes(), "application/pdf")
        # a publisher article page (citation_* tags, numbered sections) whose PDF is on the same site
        article = (ROOT / "tests" / "fixtures" / "linked" / "publisher.html").read_text(encoding="utf-8").replace("https://pubs.example.org", site.base)
        site.html("/doi/10.1063/1.4945558", article)
        site.pages["/doi/pdf/10.1063/1.4945558"] = (_pdf_bytes("Breathing modes zqk article PDF"), "application/pdf")
        site.pages["/linked.pdf"] = (_pdf_bytes("Linked PDF zqw text only", pages=2), "application/pdf")

        # a copy of the extension whose host permission names the test server's port
        ext = tmp / "extension"
        shutil.copytree(EXT_SRC, ext)
        m = json.loads((ext / "manifest.json").read_text(encoding="utf-8"))
        # In real use `activeTab` grants the current tab when you click the button or press Alt+Shift+A. Playwright
        # can't press the toolbar button, so the test copy also gets the local test site as a host permission
        # (the shipped manifest has none; tests/test_annotate.py checks that).
        # (and the two sites whose tab URL picks the Cite tab's main button; their pages are served by a route)
        m["host_permissions"] = [f"{base}/*", f"{site.base}/*", "https://www.overleaf.com/*", "https://docs.google.com/*"]
        (ext / "manifest.json").write_text(json.dumps(m), encoding="utf-8")
        # the shipped UI lives in a closed shadow root (page scripts can't read your notes); Playwright
        # can only look inside open ones
        ann = ext / "annotate.js"
        assert 'attachShadow({ mode: "closed" })' in ann.read_text(encoding="utf-8")
        ann.write_text(ann.read_text(encoding="utf-8").replace('attachShadow({ mode: "closed" })', 'attachShadow({ mode: "open" })'),
                       encoding="utf-8")  # it has non-ASCII characters; Windows would write cp1252

        pw = sync_playwright().start()
        stack.callback(pw.stop)
        exe = os.environ.get("RB_E2E_CHROME") or pw.chromium.executable_path
        if not Path(exe).exists():
            pytest.skip(f"no browser at {exe} (python -m playwright install chromium)")
        profile = str(tmp / "profile")

        def launch(profile, extensions):
            c = pw.chromium.launch_persistent_context(
                profile, executable_path=exe, headless=False,
                ignore_default_args=["--disable-extensions"], viewport={"width": 1280, "height": 860},
                args=["--headless=new", f"--disable-extensions-except={extensions}", f"--load-extension={extensions}", "--no-sandbox"])
            c._rb_profile = profile
            return c
        ctx = launch(profile, ext)
        stack.callback(_close_context, ctx)
        sw = ctx.service_workers[0] if ctx.service_workers else ctx.wait_for_event("serviceworker", timeout=TIMEOUT)
        ctx.set_default_timeout(TIMEOUT)
        sw.evaluate(f"chrome.storage.local.set({{server: {json.dumps(base)}}})")
        external = []

        def route(r):  # nothing may leave this machine
            u = r.request.url
            # chrome:// = the browser's own PDF viewer resources (a PDF tab), not the network
            if u.startswith(("http://127.0.0.1", "chrome-extension://", "chrome://", "data:", "blob:", "about:")):
                r.continue_()
            else:
                external.append(u)
                r.abort()
        ctx.route("**/*", route)
        # research brain answers only programs it knows (app/localauth.py): before it is connected the extension is
        # refused and its popup asks for a code; connect it the way a person does, with the one-time code the app
        # shows in Library settings, Adding papers (asked for here as the app's page asks: POST /api/extension/code).
        ext_id = sw.url.split("/")[2]
        ctx.clear_cookies()  # a Chrome that never opened research brain (the app runs in its own window)
        assert sw.evaluate(f"fetch({json.dumps(base)} + '/api/search?q=x').then(r => r.status)") == 401
        pop = ctx.new_page()
        pop.goto(f"chrome-extension://{ext_id}/clip.html")
        expect(pop.locator("#connect")).to_be_visible()
        expect(pop.locator("#connect")).to_contain_text("Connect this browser to research brain")
        pop.fill("#connectIn", "not-the-code")
        pop.click("#connectBtn")
        expect(pop.locator("#connectMsg")).to_contain_text("expired or was already used")
        req = urllib.request.Request(base + "/api/extension/code", method="POST", data=b"{}",
                                     headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=30) as r:
            code = json.load(r)["code"]
        pop.fill("#connectIn", code)
        pop.click("#connectBtn")
        expect(pop.locator("#connect")).to_be_hidden()
        assert sw.evaluate("chrome.storage.local.get('rb_key').then(o => (o.rb_key || '').length)") > 30
        # with its key the extension is answered, and the page it opens in a tab is signed in on the way (/enter)
        assert sw.evaluate(f"authHeaders().then(h => fetch({json.dumps(base)} + '/api/search?q=x', {{headers: h}})).then(r => r.status)") == 200
        opened = sw.evaluate(f"appUrl({json.dumps(base)}, '/#note=x')")
        assert opened.startswith(base + "/enter?t=")
        tab = ctx.new_page()
        tab.add_init_script("window.__cameTo = location.href")  # (the app takes #note=x out of the address once it has read it)
        tab.goto(opened)
        assert tab.evaluate("window.__cameTo") == base + "/#note=x"
        assert tab.evaluate("fetch('/api/library').then(r => r.status)") == 200
        tab.close()
        # with research brain's own window open, a note the extension opens is shown there and no tab is made (the
        # owner, 2026-12-15: a link "took me to the web browser when it should have taken me to the app")
        assert sw.evaluate(f"appPage({json.dumps(base)}, '/#note=x').then(p => p.inApp)") is False
        # (the server's half, which says so only with that window open, is tests/test_viewers.py's; here its answer)
        assert sw.evaluate("""async (base) => { const real = postJson;
            postJson = async () => ({ url: base + '/enter?t=abc', opened_in_app: true });
            try { const p = await appPage(base, '/#note=x'); return [p.inApp, p.url]; } finally { postJson = real; } }""", base) == [True, base + "/enter?t=abc"]
        pop.close()
        with urllib.request.urlopen(base + "/api/extension/keys", timeout=30) as r:
            assert [d["name"] for d in json.load(r)["keys"]] == ["Browser extension"]
        yield {"ctx": ctx, "sw": sw, "base": base, "site": site, "ext_id": sw.url.split("/")[2], "external": external,
               "vault": vault, "launch": launch}


def _close_context(ctx, timeout=20.0):
    """Close the persistent context, but never wait forever: Chrome can stop answering CDP (seen when an
    extension iframe is torn down mid key event), and BrowserContext.close() has no timeout of its own.
    After `timeout` s the browser processes are killed, so the Playwright driver gets its answer."""
    browser_pids = _chrome_pids(ctx)
    done = threading.Event()
    t = threading.Timer(timeout, lambda: done.is_set() or _kill(browser_pids))
    t.daemon = True
    t.start()
    try:
        ctx.close()
    except Exception:
        pass
    finally:
        done.set()
        t.cancel()


def _chrome_pids(ctx):
    """The pids of this context's Chrome (found through its --user-data-dir), so only our browser is killed."""
    prof = getattr(ctx, "_rb_profile", None)
    if not prof or not Path("/proc").exists():
        return []
    out = []
    for d in Path("/proc").iterdir():
        if d.name.isdigit():
            try:
                if prof.encode() in (d / "cmdline").read_bytes():
                    out.append(int(d.name))
            except OSError:
                pass
    return out


def _kill(pids):
    for pid in pids:
        try:
            os.kill(pid, signal.SIGKILL)
        except OSError:
            pass


def api(env, method, path, body=None):
    req = urllib.request.Request(env["base"] + path, method=method,
                                 data=None if body is None else json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.load(r)


def tab_id(env, url):
    return env["sw"].evaluate(f"chrome.tabs.query({{}}).then(ts => (ts.find(t => t.url === {json.dumps(url)}) || {{}}).id)")


def annotate(env, url, on=True):
    tid = tab_id(env, url)
    assert tid, url
    r = env["sw"].evaluate(f"chrome.tabs.get({tid}).then(t => toggleAnnotate(t, {json.dumps(on)}))")
    assert r["ok"], r
    return tid


def iso(env, tid, expr):
    """Evaluate `expr` in the content script's isolated world of tab `tid`."""
    return env["sw"].evaluate(
        f"chrome.scripting.executeScript({{target: {{tabId: {tid}}}, func: () => {{ return ({expr}); }}}}).then(r => r[0].result)")


def drag_select(page, sel):
    """Drag from the element's first character to its last. Its line boxes, not its bounding box: with wider fonts
    (Windows) the text wraps, and the bounding box of a wrapped span starts at the paragraph's left edge."""
    first, last = page.locator(sel).evaluate(
        "e => { const r = [...e.getClientRects()]; const a = r[0], b = r[r.length - 1];"
        " return [{x: a.left, y: a.top + a.height / 2}, {x: b.right, y: b.top + b.height / 2}]; }")
    page.mouse.move(first["x"] + 1, first["y"])
    page.mouse.down()
    page.mouse.move(last["x"] - 1, last["y"], steps=10)
    page.mouse.up()


def hl_count(page):
    return page.evaluate("(CSS.highlights.get('rb-hl')?.size || 0) + (CSS.highlights.get('rb-hl-active')?.size || 0)")


def hl_texts(page):
    return page.evaluate("[...(CSS.highlights.get('rb-hl') || []), ...(CSS.highlights.get('rb-hl-active') || [])]"
                         ".map(r => r.toString().replace(/\\s+/g, ' ').trim()).sort()")


def test_annotate_html_page(env):
    ctx, site = env["ctx"], env["site"]
    url = site.base + "/paper.html"
    page = ctx.new_page()
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(url)
    tid = annotate(env, url)
    host = page.locator("#rb-annotate-host")
    expect(host).to_be_attached()
    expect(page.locator("#rb-annotate-host .tab .n")).to_have_text("0")

    # 1. select → toolbar → Highlight (button)
    drag_select(page, "#t1")
    bar = page.locator("#rb-annotate-host .bar")
    expect(bar).to_be_visible()
    expect(bar.locator("button:visible")).to_have_text(["Highlight H", "Highlight + note N"])
    shot(page, "ext-toolbar", clip={"x": 200, "y": 120, "width": 820, "height": 260})
    bar.get_by_role("button", name="Highlight H").click()
    expect(page.locator("#rb-annotate-host .tab .n")).to_have_text("1")
    expect(bar).to_be_hidden()
    assert hl_count(page) == 1

    d = api(env, "GET", f"/api/fragments?url={urllib.request.quote(url, safe='')}")
    assert len(d["fragments"]) == 1
    f1 = d["fragments"][0]
    assert f1["selector"]["exact"] == "the Bohm criterion requires ions to enter the sheath at the sound speed"
    assert f1["selector"]["prefix"].endswith("In a collisionless plasma, ")
    assert f1["selector"]["suffix"].startswith(", which sets")
    assert f1["body"] == "" and f1["locator"] == "2. The Bohm criterion"
    paper = d["paper"]
    assert paper and paper["title"] == "Sheath physics, a primer" and paper["type"] == "note"

    # 2. select → N key → note popover with LaTeX → Mod+Enter saves
    drag_select(page, "#t3")
    expect(bar).to_be_visible()
    page.keyboard.press("n")
    frame = page.frame_locator("#rb-annotate-host .note iframe")
    ta = frame.locator("#note")
    expect(ta).to_be_focused()
    expect(frame.locator("#quote")).to_have_text("Debye lengths thick")
    ta.press_sequentially("Thickness scales as $\\lambda_D = \\sqrt{\\varepsilon_0 k T_e / n e^2}$")
    expect(frame.locator("#prev .katex").first).to_be_visible()
    assert hl_count(page) == 2  # the pending selection is shown while you write
    shot(page, "ext-note-popover", clip={"x": 150, "y": 160, "width": 900, "height": 460})
    ta.press("Control+Enter")
    expect(page.locator("#rb-annotate-host .note")).to_be_hidden()
    expect(page.locator("#rb-annotate-host .tab .n")).to_have_text("2")
    frags = api(env, "GET", f"/api/fragments?url={urllib.request.quote(url, safe='')}")["fragments"]
    assert frags[1]["body"] == "Thickness scales as $\\lambda_D = \\sqrt{\\varepsilon_0 k T_e / n e^2}$"
    assert frags[1]["selector"]["exact"] == "Debye lengths thick"

    # 3. Esc cancels a note; H key highlights
    drag_select(page, "#t4")
    expect(page.locator("#rb-annotate-host .bar")).to_be_visible()  # (the keys work once it is there)
    page.keyboard.press("n")
    expect(frame.locator("#note")).to_be_focused()
    # Esc is queued inside the note iframe rather than sent with page.keyboard: the iframe (an extension page, so
    # an out-of-process frame) removes itself while Chrome is still delivering the key, and Chrome then never
    # acknowledges that Input.dispatchKeyEvent (keyDown or keyUp), so keyboard.press() blocks forever. That was
    # the e2e suite's intermittent hang. The setTimeout lets this evaluate return before the frame goes away;
    # note.js handles the synthetic event exactly as a real key.
    frame.locator("#note").evaluate(
        "el => setTimeout(() => el.dispatchEvent(new KeyboardEvent('keydown', {key: 'Escape', code: 'Escape', bubbles: true})), 0)")
    expect(page.locator("#rb-annotate-host .note")).to_be_hidden()
    assert len(api(env, "GET", f"/api/fragments?url={urllib.request.quote(url, safe='')}")["fragments"]) == 2
    drag_select(page, "#t4")
    expect(bar).to_be_visible()
    page.keyboard.press("Escape")
    expect(bar).to_be_hidden()
    drag_select(page, "#t4")
    expect(page.locator("#rb-annotate-host .bar")).to_be_visible()  # (the keys work once it is there)
    page.keyboard.press("h")
    expect(page.locator("#rb-annotate-host .tab .n")).to_have_text("3")

    # 4. side list: collapsible; clicking an item scrolls to and activates its highlight
    page.locator("#rb-annotate-host .tab").click()
    items = page.locator("#rb-annotate-host .items .it")
    expect(items).to_have_count(3)
    expect(items.nth(1).locator(".b")).to_contain_text("Thickness scales")
    page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
    items.nth(0).click()
    expect(items.nth(0)).to_have_class("it on")
    assert page.evaluate("CSS.highlights.get('rb-hl-active').size") == 1
    shot(page, "ext-side-list")

    # 5. click a highlight → card → Copy citation (quote + locator + formatted citation)
    page.locator("#rb-annotate-host .tab").click()  # collapse
    r0 = page.locator("#t1").evaluate("e => { const r = e.getClientRects()[0]; return {x: r.left, y: r.top + r.height / 2}; }")
    page.mouse.click(r0["x"] + 30, r0["y"])  # its first line (the text may wrap)
    card = page.locator("#rb-annotate-host .card")
    expect(card).to_be_visible()
    expect(card.locator(".src")).to_contain_text("Sheath physics, a primer")
    shot(page, "ext-card", clip={"x": 150, "y": 120, "width": 900, "height": 360})
    card.get_by_role("button", name="Copy citation").click()
    expect(page.locator("#rb-annotate-host .toast")).to_have_text("Citation copied")
    copied = iso(env, tid, "window.__rbAnnotate._lastCopied()")
    assert copied.startswith("“the Bohm criterion requires ions to enter the sheath at the sound speed” (2. The Bohm criterion)\n")
    assert "Sheath physics, a primer." in copied and url in copied
    page.keyboard.press("Escape")
    expect(card).to_be_hidden()

    # 6. reload → annotate again → all three re-anchor on the exact text
    page.reload()
    assert hl_count(page) == 0
    tid = annotate(env, url)
    expect(page.locator("#rb-annotate-host .tab .n")).to_have_text("3")
    page.wait_for_function("(CSS.highlights.get('rb-hl')?.size || 0) === 3")
    assert hl_texts(page) == sorted(["the Bohm criterion requires ions to enter the sheath at the sound speed",
                                     "Debye lengths thick", "the electron and ion fluxes balance"])

    # 7. the page changes: new content above, re-wrapped whitespace, a reworded middle → still found (fuzzy)
    changed = PAPER_HTML.replace("{extra}", "<p>Updated 2026: a new preface paragraph with the sound speed in it.</p>")
    changed = changed.replace("requires ions to enter the sheath at the sound speed",
                              "requires ions to\n   enter   the sheath at the ion sound speed")
    site.html("/paper.html", changed)
    page.reload()
    annotate(env, url)
    page.wait_for_function("(CSS.highlights.get('rb-hl')?.size || 0) === 3")
    texts = hl_texts(page)
    assert "the Bohm criterion requires ions to enter the sheath at the ion sound speed" in texts, texts

    # 8. text removed from the page → listed as not found, others still drawn
    site.html("/paper.html", changed.replace("the electron and ion fluxes balance", "currents cancel"))
    page.reload()
    annotate(env, url)
    page.wait_for_function("(CSS.highlights.get('rb-hl')?.size || 0) === 2")
    page.locator("#rb-annotate-host .tab").click()
    expect(page.locator("#rb-annotate-host .items .miss")).to_have_count(1)

    # 9. toggling off removes everything from the page
    annotate(env, url, on=False)
    expect(host).to_be_hidden()
    assert hl_count(page) == 0
    assert not errors, errors
    assert not env["external"], env["external"]
    site.html("/paper.html", PAPER_HTML.replace("{extra}", ""))
    page.close()


def test_popup_for_page_and_quick_clip(env):
    """The extension id is the pinned one the server allows; the popup on an annotated page shows the paper, its
    note count, Annotate this page (which turns annotate mode on) and the no-AI footer; the quick-clip form saves
    a quote and a note; the server address can only be this computer."""
    # Chrome derives the unpacked extension's id from manifest "key"; the server allows exactly that origin
    from research_brain.security import Policy, extension_id_from_key
    key = json.loads((EXT_SRC / "manifest.json").read_text(encoding="utf-8"))["key"]
    assert env["ext_id"] == extension_id_from_key(key)
    assert env["ext_id"] in Policy().extension_ids

    ctx, site = env["ctx"], env["site"]
    url = site.base + "/paper.html"
    page = ctx.new_page()
    page.goto(url)
    tid = tab_id(env, url)
    pop = ctx.new_page()
    pop.set_viewport_size({"width": 420, "height": 560})
    pop.goto(f"chrome-extension://{env['ext_id']}/clip.html?tab={tid}")
    expect(pop.locator("#home")).to_be_visible()
    expect(pop.locator("#homeSrc .t")).to_have_text("Sheath physics, a primer")
    expect(pop.locator("#homePaper .pt")).to_have_text("Sheath physics, a primer")
    expect(pop.locator("#noteCount")).to_have_text("3 notes on this page")
    expect(pop.locator("#annotateBtn")).to_have_text("Annotate this page")
    expect(pop.locator("#noAi")).to_have_text(
        "No AI in this extension. Everything you save goes only to research_brain on this computer.")
    shot(pop, "ext-popup-page")

    # Annotate this page (from the popup) turns annotate mode on in that tab
    pop.locator("#annotateBtn").click()
    expect(page.locator("#rb-annotate-host .tab .n")).to_have_text("3")

    # the quick-clip form still works
    pop = ctx.new_page()
    pop.set_viewport_size({"width": 420, "height": 700})
    pop.goto(f"chrome-extension://{env['ext_id']}/clip.html?tab={tid}")
    pop.locator("#quickBtn").click()
    expect(pop.locator("#form")).to_be_visible()
    # the form focuses the note field 30 ms after it opens; fill the quote only after that, or the
    # deferred focus can take the keyboard mid-fill and the text lands in the note field instead
    expect(pop.locator("#note")).to_be_focused()
    pop.locator("#quote").fill("floating wall")
    pop.locator("#note").fill("quick clip from the popup")
    expect(pop.locator("#targets .opt.sel .ttl")).to_have_text("Sheath physics, a primer")
    pop.locator("#saveBtn").click()
    expect(pop.locator("#done")).to_be_visible()
    frags = api(env, "GET", f"/api/fragments?url={urllib.request.quote(url, safe='')}")["fragments"]
    assert frags[-1]["quote"] == "floating wall" and frags[-1]["selector"] is None

    # the server address can only be this computer
    pop.goto(f"chrome-extension://{env['ext_id']}/clip.html?tab={tid}")
    pop.locator("#gearBtn").click()
    pop.locator("#serverIn").fill("https://example.com")
    pop.locator("#serverSave").click()
    expect(pop.locator("#settings .hint").first).to_contain_text("isn't on this computer")
    assert env["sw"].evaluate("chrome.storage.local.get('server').then(o => o.server)") == env["base"]
    page.close()
    assert not env["external"], env["external"]


def test_pdf_tabs_and_local_pdfs_open_in_the_viewer(env):
    """A PDF tab: the popup's Annotate imports it (/api/import/url, mocked) and opens the viewer, whose selection
    toolbar matches the extension's and H saves a highlight. The right-click "Add this PDF to research brain" on a
    web PDF downloads it in the tab, adds it and opens the viewer; a file:/// PDF is not sent anywhere, and the
    popup and the toolbar icon say to drag it onto research brain's window."""
    ctx, site = env["ctx"], env["site"]
    # the paper the (mocked) import resolves to: imported through the normal upload endpoint
    import requests
    r = requests.post(env["base"] + "/api/import/pdf", files={"file": ("probe.pdf", _pdf_bytes(), "application/pdf")},
                      timeout=60)
    assert r.status_code == 201, r.text
    nid = r.json()["id"]

    pdf_url = site.base + "/probe.pdf"
    tab = ctx.new_page()
    tab.goto(pdf_url)
    tid = tab_id(env, pdf_url)
    pop = ctx.new_page()
    pop.set_viewport_size({"width": 420, "height": 520})
    calls = []

    def mock_import(route):  # the real endpoint refuses 127.0.0.1 (SSRF guard), so it is mocked here
        calls.append(json.loads(route.request.post_data))
        route.fulfill(status=201, content_type="application/json",
                      body=json.dumps({"id": nid, "title": "Probe theory zqv test document", "viewer": f"/viewer/{nid}"}))
    pop.route(env["base"] + "/api/import/url", mock_import)
    pop.goto(f"chrome-extension://{env['ext_id']}/clip.html?tab={tid}")
    btn = pop.locator("#annotateBtn")
    expect(btn).to_have_text("Annotate this PDF in research_brain")
    expect(pop.locator("#annotateHint")).to_contain_text("Chrome's PDF viewer can't be annotated")
    shot(pop, "ext-popup-pdf")
    with ctx.expect_page() as newp:
        btn.click()
    viewer = newp.value
    viewer.wait_for_url(f"{env['base']}/viewer/{nid}")
    assert calls == [{"url": pdf_url}]

    # the viewer's selection toolbar is the extension's: Highlight / Highlight + note; H saves a highlight
    span = viewer.locator(".page[data-page='1'] .textLayer span", has_text="Langmuir probes")
    expect(span).to_be_visible(timeout=30_000)
    box = span.bounding_box()
    viewer.mouse.move(box["x"] + 2, box["y"] + box["height"] / 2)
    viewer.mouse.down()
    viewer.mouse.move(box["x"] + box["width"] - 2, box["y"] + box["height"] / 2, steps=8)
    viewer.mouse.up()
    expect(viewer.locator("#selBar")).to_be_visible()
    # the same two buttons as the extension; the app's own viewer adds "Ask" (the extension never talks to an AI)
    expect(viewer.locator("#selBar button:visible")).to_have_text(["Highlight H", "Highlight + note N", "Ask A"])
    shot(viewer, "viewer-toolbar", clip={"x": 0, "y": 0, "width": 1000, "height": 360})
    viewer.keyboard.press("h")
    expect(viewer.locator("#fragItems .frag")).to_have_count(1)
    frags = api(env, "GET", f"/api/notes/{nid}")["fragments"]
    assert len(frags) == 1 and "Langmuir probes" in frags[0]["quote"] and frags[0]["body"] == "" and frags[0]["page"] == 1
    expect(viewer.locator(".textLayer [data-frag]").first).to_be_attached()
    tab.close()
    viewer.close()

    # right-click "Add this PDF to research brain" on a web PDF tab
    site.pages["/menu.pdf"] = (_pdf_bytes("Right click zqm web PDF"), "application/pdf")
    pdf_url = site.base + "/menu.pdf"
    tab = ctx.new_page()
    tab.goto(pdf_url)
    tid = tab_id(env, pdf_url)
    with ctx.expect_page() as newp:
        env["sw"].evaluate(f"chrome.tabs.get({tid}).then(t => addPdf({json.dumps(pdf_url)}, t))")
    viewer = newp.value
    viewer.wait_for_url(re.compile(re.escape(env["base"]) + r"/viewer/"))
    nid = viewer.url.rsplit("/", 1)[1]
    assert "zqm" in json.dumps(api(env, "GET", f"/api/notes/{nid}"))
    tab.close()
    viewer.close()

    # a file:/// PDF (one opened from Downloads)
    before = len(api(env, "GET", "/api/graph")["nodes"])
    tab = ctx.new_page()
    tab.goto(env["base"] + "/")
    tid = tab_id(env, env["base"] + "/")
    env["sw"].evaluate(f"chrome.tabs.get({tid}).then(t => addPdf('file:///Users/me/Downloads/a%20b.pdf', t))")
    for _ in range(40):
        said = env["sw"].evaluate(f"chrome.action.getTitle({{tabId: {tid}}})")
        if "Drag a PDF" in said:
            break
        tab.wait_for_timeout(250)
    assert "Drag a PDF on this computer onto the research brain window" in said
    pop = ctx.new_page()
    pop.goto(f"chrome-extension://{env['ext_id']}/clip.html?tab={tid}")
    expect(pop.locator("#annotateBtn")).to_be_visible()
    pop.evaluate("st.ctx = { pdf: true, url: 'file:///Users/me/Downloads/a%20b.pdf', title: 'a b.pdf' }; showHome()")
    expect(pop.locator("#annotateBtn")).to_be_disabled()
    expect(pop.locator("#annotateHint")).to_contain_text("Drag the file onto the research brain window")
    assert len(api(env, "GET", "/api/graph")["nodes"]) == before
    pop.close()
    tab.close()


def _note_by_url(env, url):
    m = api(env, "GET", f"/api/match?url={urllib.request.quote(url, safe='')}")["note"]
    assert m, url
    return api(env, "GET", f"/api/notes/{m['id']}")


def test_popup_saves_an_article_and_a_pdf_tab_as_link_and_text(env):
    """On a publisher page the popup's main button saves link + text (no PDF); "Save PDF too" upgrades it, and the
    Library setting "Link + text + PDF" swaps the buttons. On a PDF tab, link + text reads the PDF in the browser
    and keeps its page text, not the file, filed in a new topic that the popup remembers."""
    ctx, site = env["ctx"], env["site"]
    url = site.base + "/doi/10.1063/1.4945558"
    page = ctx.new_page()
    page.goto(url)
    tid = tab_id(env, url)
    pop = ctx.new_page()
    pop.set_viewport_size({"width": 420, "height": 640})
    pop.goto(f"chrome-extension://{env['ext_id']}/clip.html?tab={tid}")
    save = pop.locator("#saveLinkBtn")
    expect(save).to_have_text("Save to research_brain (link + text)")
    expect(save).to_have_class("btn primary wide")
    expect(pop.locator("#annotateBtn")).to_have_class("btn wide")  # annotate is secondary on an article page
    expect(pop.locator("#savePdfBtn")).to_have_text("Save PDF too")
    expect(pop.locator("#noAi")).to_be_visible()
    shot(pop, "ext-popup-article")
    save.click()
    expect(pop.locator("#done")).to_be_visible()
    expect(pop.locator("#doneSub")).to_contain_text("Linked article")
    expect(pop.locator("#doneSub b")).to_have_text("Breathing-mode oscillations in Hall thrusters")
    n = _note_by_url(env, url)
    assert n["type"] == "paper" and n["source"] == "linked" and n["has_text"] and not n["has_pdf"]
    assert n["doi"] == "10.1063/1.4945558" and n["authors"][:2] == ["Ada Physicist", "David J. Bohm"] and n["year"] == 2016
    text = (env["vault"] / "text" / f"{n['id']}.txt").read_text(encoding="utf-8")
    assert "[[section 3.2 Frequency scaling]]" in text and "cookies" not in text
    assert not (env["vault"] / "pdfs" / f"{n['id']}.pdf").exists()
    # one click later: the PDF, fetched in the page with the browser's own access, attached to the same paper
    pdf_btn = pop.locator("#donePdfBtn")
    expect(pdf_btn).to_have_text("Save PDF too")
    pdf_btn.click()
    expect(pdf_btn).to_be_hidden(timeout=60_000)
    expect(pop.locator("#doneSub .kind")).to_have_text("Saved with its PDF.")
    n2 = api(env, "GET", f"/api/notes/{n['id']}")
    assert n2["has_pdf"] and n2["source"] == "pdf"
    assert "[[page 1]]" in (env["vault"] / "text" / f"{n['id']}.txt").read_text(encoding="utf-8")  # the PDF's pages win
    # coming back to the page: the popup knows the paper
    pop.goto(f"chrome-extension://{env['ext_id']}/clip.html?tab={tid}")
    expect(pop.locator("#homePaper .lab")).to_have_text("In your library")
    # Library settings "Link + text + PDF": the main button says so, the second one is the plain save
    req = urllib.request.Request(env["base"] + "/api/settings", method="PUT", data=b'{"save_mode": "pdf"}',
                                 headers={"Content-Type": "application/json"})
    urllib.request.urlopen(req, timeout=10).close()
    try:
        pop.goto(f"chrome-extension://{env['ext_id']}/clip.html?tab={tid}")
        expect(pop.locator("#saveLinkBtn")).to_have_text("Save to research_brain (link + text + PDF)")
        expect(pop.locator("#savePdfBtn")).to_have_text("Save link + text only")
    finally:
        req = urllib.request.Request(env["base"] + "/api/settings", method="PUT", data=b'{"save_mode": "link"}',
                                     headers={"Content-Type": "application/json"})
        urllib.request.urlopen(req, timeout=10).close()
    page.close()
    assert not env["external"], env["external"]

    # a PDF tab: link + text keeps the page text, not the file
    url = site.base + "/linked.pdf"
    tab = ctx.new_page()
    tab.goto(url)
    tid = tab_id(env, url)
    pop = ctx.new_page()
    pop.set_viewport_size({"width": 420, "height": 640})
    pop.goto(f"chrome-extension://{env['ext_id']}/clip.html?tab={tid}")
    save = pop.locator("#saveLinkBtn")
    expect(save).to_have_text("Save to research_brain (link + text)")
    expect(pop.locator("#saveLinkHint")).to_contain_text("without the PDF file")
    # file it in a new topic, right from the popup
    expect(pop.locator("#topicSel option")).to_have_count(2)  # None, New topic…
    pop.locator("#topicSel").select_option("__new")
    pop.locator("#topicNew").fill("Linked reading")
    save.click()
    expect(pop.locator("#done")).to_be_visible(timeout=60_000)
    expect(pop.locator("#doneSub")).to_contain_text("In the region “Linked reading”.")
    n = _note_by_url(env, url)
    topics = api(env, "GET", "/api/topics")
    t = next(x for x in topics if x["name"] == "Linked reading")
    assert n["id"] in api(env, "GET", f"/api/topics/{t['slug']}")["members"] or any(
        m.get("id") == n["id"] for m in api(env, "GET", f"/api/topics/{t['slug']}").get("notes", []))
    # the popup remembers the topic for next time
    pop.goto(f"chrome-extension://{env['ext_id']}/clip.html?tab={tid}")
    expect(pop.locator("#topicSel")).to_have_value(t["slug"])
    assert n["source"] == "linked" and not n["has_pdf"] and n["url"] == url
    text = (env["vault"] / "text" / f"{n['id']}.txt").read_text(encoding="utf-8")
    assert "[[page 1]]" in text and "[[page 2]]" in text and "Linked PDF zqw text only" in text
    assert not (env["vault"] / "pdfs" / f"{n['id']}.pdf").exists()
    tab.close()
    assert not env["external"], env["external"]


# the popup's Cite tab: copies are captured from navigator.clipboard.write (text/html + text/plain)
CAPTURE_CLIPBOARD = """() => {
  window.__copied = [];
  navigator.clipboard.write = async (items) => {
    for (const it of items) {
      const o = {};
      for (const t of it.types) o[t] = await (await it.getType(t)).text();
      window.__copied.push(o);
    }
  };
}"""


def _copied(pop, n):
    pop.wait_for_function("(n) => window.__copied && window.__copied.length >= n", arg=n)
    return pop.evaluate("window.__copied")[n - 1]


def test_popup_cite_tab(env):
    ctx, site = env["ctx"], env["site"]
    a = api(env, "POST", "/api/notes", {"type": "paper", "title": "Probe sheath kinetics zqc", "authors": ["Ann Probe"],
                                        "year": 2020, "venue": "Physics of Plasmas", "doi": "10.1063/zqc.1"})
    b = api(env, "POST", "/api/notes", {"type": "paper", "title": "Sheath turbulence preprint zqc", "authors": ["Bob Sheath"],
                                        "year": 2023, "arxiv": "2301.00099"})
    site.html("/notes-page.html", "<!doctype html><title>Some page</title><p>Writing about sheaths.</p>")
    url = site.base + "/notes-page.html"  # a page that isn't a paper in the library (nothing preselected)
    page = ctx.new_page()
    page.goto(url)
    tid = tab_id(env, url)
    pop = ctx.new_page()
    pop.set_viewport_size({"width": 420, "height": 700})
    pop.goto(f"chrome-extension://{env['ext_id']}/clip.html?tab={tid}")
    expect(pop.locator("#home")).to_be_visible()
    pop.evaluate(CAPTURE_CLIPBOARD)
    pop.locator("#citeTabBtn").click()
    expect(pop.locator("#cite")).to_be_visible()
    expect(pop.locator("#home")).to_be_hidden()
    expect(pop.locator("#citeQ")).to_be_focused()
    expect(pop.locator("#citeStyle")).to_have_value("american-physics-society")
    expect(pop.locator("#citeCit")).to_have_class(re.compile(r"\bprimary\b"))  # a plain page: formatted first
    pop.locator("#citeQ").fill("zqc")
    expect(pop.locator("#citeList .opt[data-i]")).to_have_count(2)
    pop.locator("#citeList .opt", has_text="Probe sheath kinetics").click()
    pop.locator("#citeList .opt", has_text="Sheath turbulence preprint").click()
    expect(pop.locator("#citeN")).to_have_text("2 selected")
    shot(pop, "ext-cite-tab")
    pop.locator("#citeLatex").click()
    assert _copied(pop, 1)["text/plain"] == "\\cite{probe2020probe,sheath2023sheath}"
    expect(pop.locator("#citeHint")).to_contain_text("Copied \\cite{probe2020probe,sheath2023sheath}")
    pop.locator("#citeBib").click()
    bib = _copied(pop, 2)
    assert bib["text/plain"].startswith("[1] A. Probe, Probe sheath kinetics zqc, Physics of Plasmas (2020).")
    assert "arXiv:2301.00099" in bib["text/plain"] and '<div class="csl-entry">' in bib["text/html"]
    pop.locator("#citeStyle").select_option("apa")
    pop.locator("#citeCit").click()
    assert _copied(pop, 3)["text/plain"] == "(Probe, 2020; Sheath, 2023)"
    pop.locator("#citeBack").click()
    expect(pop.locator("#home")).to_be_visible()
    expect(pop.locator("#cite")).to_be_hidden()
    api(env, "PUT", "/api/cite/settings", {"style": "american-physics-society"})
    expect(pop.locator("#noAi")).to_have_text(
        "No AI in this extension. Everything you save goes only to research_brain on this computer.")

    # on Overleaf, \cite{} is the main button (the page is served locally under overleaf.com's name)
    ov_url = "https://www.overleaf.com/project/abc123"
    ctx.route("https://www.overleaf.com/**", lambda r: r.fulfill(status=200, content_type="text/html",
                                                                body="<!doctype html><title>thesis - Overleaf</title><p>editor</p>"))
    try:
        ov = ctx.new_page()
        ov.goto(ov_url)
        otid = tab_id(env, ov_url)
        pop.goto(f"chrome-extension://{env['ext_id']}/clip.html?tab={otid}&cite=1")
        pop.evaluate(CAPTURE_CLIPBOARD)
        expect(pop.locator("#cite")).to_be_visible()
        expect(pop.locator("#citeLatex")).to_have_class(re.compile(r"\bprimary\b"))
        expect(pop.locator("#citeHint")).to_contain_text("Overleaf")
        pop.locator("#citeQ").fill("probe sheath kinetics")
        expect(pop.locator("#citeList .opt[data-i]")).to_have_count(1)
        pop.locator("#citeQ").press("Enter")
        pop.locator("#citeQ").press("Control+Enter")
        assert _copied(pop, 1)["text/plain"] == "\\cite{probe2020probe}"
        # Google Docs: a formatted citation first
        gd_url = "https://docs.google.com/document/d/xyz/edit"
        ctx.route("https://docs.google.com/**", lambda r: r.fulfill(status=200, content_type="text/html", body="<title>Doc</title>"))
        gd = ctx.new_page()
        gd.goto(gd_url)
        pop.goto(f"chrome-extension://{env['ext_id']}/clip.html?tab={tab_id(env, gd_url)}&cite=1")
        expect(pop.locator("#citeCit")).to_have_class(re.compile(r"\bprimary\b"))
        expect(pop.locator("#citeHint")).to_contain_text("Google Docs")
        ov.close()
        gd.close()
    finally:
        ctx.unroute("https://www.overleaf.com/**")
        ctx.unroute("https://docs.google.com/**")
    page.close()
    assert not env["external"], env["external"]


ARTICLE_HTML = """<!doctype html><html><head><meta charset="utf-8"><title>Electron collisions, a review</title>
<meta name="citation_title" content="Electron collisions, a review"></head>
<body style="font:17px/1.6 Georgia,serif;max-width:720px;margin:40px auto">
<h2>2. Crossed beams</h2>
<p id="a1">In a crossed-beam experiment the electron energy-loss spectrum is recorded at a fixed angle, and each
peak gives <em>one excited level</em> of the <a href="#x">target atom</a>, normalised to the elastic peak.</p>
<p id="a2">The cross section σ<sub>j</sub>(E<sub>0</sub>) falls as E<sup>−1</sup> at high energy, as the Bethe theory predicts.</p>
<ul><li id="l1">Monochromated gun with a resolution near 30 meV.</li><li id="l2">Analyser on a turntable from 0° to 135°.</li></ul>
<table><tr><td id="c1">6s[3/2]<sub>2</sub></td><td id="c2">8.315 eV metastable level</td></tr></table>
<p id="a3">Swarm data constrain the momentum-transfer cross section; beam data constrain each excitation.</p>
<p id="a4">A final paragraph so that a selection can run across two paragraphs of the page.</p>
<script>
  // a page that logs every key and has a "/" shortcut (search on many sites): a note typed in the extension
  // must reach neither
  window.__keys = ""; addEventListener("keydown", (e) => { window.__keys += e.key; }, true);
  document.addEventListener("keydown", (e) => { if (e.key === "/") e.preventDefault(); });
</script>
</body></html>"""


def _drag_text(page, start_sel, start_sub, end_sel, end_sub):
    """Drag from the first character of start_sub (inside start_sel) to the last character of end_sub (inside
    end_sel), through the page's text nodes, as a reader would."""
    pts = page.evaluate("""([s1, t1, s2, t2]) => {
      const find = (sel, sub, last) => {
        const root = document.querySelector(sel), nodes = [], w = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
        for (let n = w.nextNode(); n; n = w.nextNode()) nodes.push(n);
        let all = "", st = []; for (const n of nodes) { st.push(all.length); all += n.nodeValue; }
        let i = all.indexOf(sub); if (i < 0) return null; if (last) i += sub.length - 1;
        let k = st.length - 1; while (k > 0 && st[k] > i) k--;
        const r = document.createRange(); r.setStart(nodes[k], i - st[k]); r.setEnd(nodes[k], i - st[k] + 1);
        const b = r.getBoundingClientRect(); return {x: last ? b.right - 0.5 : b.left + 0.5, y: b.top + b.height / 2};
      };
      return [find(s1, t1, false), find(s2, t2, true)];
    }""", [start_sel, start_sub, end_sel, end_sub])
    assert pts[0] and pts[1], (start_sub, end_sub)
    page.mouse.move(pts[0]["x"], pts[0]["y"])
    page.mouse.down()
    page.mouse.move(pts[1]["x"], pts[1]["y"], steps=14)
    page.mouse.up()
    return page.evaluate("getSelection().toString().replace(/\\s+/g, ' ').trim()")


def test_annotate_marks_exactly_the_selection_and_highlights_are_editable(env):
    """Real-world markup (emphasis, links, sub/superscripts, list items, table cells, two paragraphs): the mark is
    exactly the selected text. A highlight's card changes its colour and note, copies it and deletes it (with
    Undo); selecting over a highlight offers "Remove highlight"."""
    ctx, site = env["ctx"], env["site"]
    url = site.base + "/review.html"
    site.html("/review.html", ARTICLE_HTML)
    page = ctx.new_page()
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(url)
    tid = annotate(env, url)
    bar = page.locator("#rb-annotate-host .bar")
    cases = [
        ("#a1", "energy-loss spectrum", "#a1", "energy-loss spectrum"),            # part of a line
        ("#a1", "gives", "#a1", "target atom"),                                     # across <em> and <a>
        ("#a2", "σ", "#a2", "(E0)"),                                                # sub/superscripts
        ("#l1", "resolution", "#l2", "Analyser on"),                                # two list items
        ("#c2", "8.315", "#c2", "metastable"),                                      # a table cell
        ("#a3", "beam data", "#a4", "A final paragraph"),                           # two paragraphs
    ]
    n = 0
    for s1, t1, s2, t2 in cases:
        want = _drag_text(page, s1, t1, s2, t2)
        expect(bar).to_be_visible()
        page.keyboard.press("h")
        n += 1
        expect(page.locator("#rb-annotate-host .tab .n")).to_have_text(str(n))
        got = page.evaluate("[...(CSS.highlights.get('rb-hl-active') || [])].map(r => r.toString())")
        # the same characters (a Range has no space between two list items where a selection's text adds one)
        assert [g.replace(" ", "").replace("\n", "") for g in got] == [want.replace(" ", "")], (t1, t2, got, want)
    shot(page, "ext-precise")
    frags = api(env, "GET", f"/api/fragments?url={urllib.request.quote(url, safe='')}")["fragments"]
    assert len(frags) == len(cases)
    first = frags[0]
    assert first["selector"]["exact"] == "energy-loss spectrum"

    # reload: every highlight re-anchors on exactly its text
    page.reload()
    tid = annotate(env, url)
    page.wait_for_function(f"(CSS.highlights.get('rb-hl')?.size || 0) === {len(cases)}")
    texts = page.evaluate("[...CSS.highlights.get('rb-hl')].map(r => r.toString().replace(/\\s+/g, ' ').trim())")
    assert "energy-loss spectrum" in texts and "gives one excited level of the target atom" in texts, texts

    # click the first highlight: its card changes the colour and the note
    r0 = page.evaluate("""() => { const r = [...CSS.highlights.get('rb-hl')].find((x) => x.toString() === 'energy-loss spectrum');
      const b = r.getClientRects()[0]; return {x: b.left + b.width / 2, y: b.top + b.height / 2}; }""")
    page.mouse.click(r0["x"], r0["y"])
    card = page.locator("#rb-annotate-host .card")
    expect(card).to_be_visible()
    card.get_by_role("button", name="Blue").click()
    page.wait_for_function("(CSS.highlights.get('rb-hl-blue-active')?.size || 0) === 1")
    # the note is written in the extension's own iframe: the page's key logger sees nothing, "/" isn't eaten
    page.evaluate("window.__keys = ''")
    card.get_by_role("button", name="Add note").click()
    note = page.frame_locator("#rb-annotate-host .note iframe")
    ta = note.locator("#note")
    expect(ta).to_be_focused()
    ta.press_sequentially("Peaks label the levels / eq. 3/4.")
    ta.press("Control+Enter")
    expect(page.locator("#rb-annotate-host .note")).to_be_hidden()
    expect(card).to_be_visible()
    expect(card.locator(".b")).to_have_text("Peaks label the levels / eq. 3/4.")
    assert page.evaluate("window.__keys") == "", page.evaluate("window.__keys")
    f = next(x for x in api(env, "GET", f"/api/fragments?url={urllib.request.quote(url, safe='')}")["fragments"] if x["id"] == first["id"])
    assert (f["color"], f["body"]) == ("blue", "Peaks label the levels / eq. 3/4.")
    card.get_by_role("button", name="Copy", exact=True).click()
    assert iso(env, tid, "window.__rbAnnotate._lastCopied()") == "energy-loss spectrum\nPeaks label the levels / eq. 3/4."

    # delete, then Undo puts it back (colour and note too)
    card.get_by_role("button", name="Delete").click()
    expect(page.locator("#rb-annotate-host .tab .n")).to_have_text(str(len(cases) - 1))
    assert all(x["quote"] != "energy-loss spectrum" for x in api(env, "GET", f"/api/fragments?url={urllib.request.quote(url, safe='')}")["fragments"])
    page.locator("#rb-annotate-host .toast").get_by_role("button", name="Undo").click()
    expect(page.locator("#rb-annotate-host .tab .n")).to_have_text(str(len(cases)))
    back = next(x for x in api(env, "GET", f"/api/fragments?url={urllib.request.quote(url, safe='')}")["fragments"] if x["quote"] == "energy-loss spectrum")
    assert (back["color"], back["body"], back["id"]) == ("blue", "Peaks label the levels / eq. 3/4.", first["id"])
    page.wait_for_function("(CSS.highlights.get('rb-hl-blue')?.size || 0) + (CSS.highlights.get('rb-hl-blue-active')?.size || 0) === 1")

    # select over a highlight: "Remove highlight" deletes it
    # one word inside it isn't enough ("Remove highlight" only takes highlights the selection mostly covers)
    _drag_text(page, "#c2", "metastable", "#c2", "metastable")
    expect(bar).to_be_visible()
    expect(bar.get_by_role("button", name="Remove highlight")).to_be_hidden()
    page.keyboard.press("Escape")
    _drag_text(page, "#c2", "8.315", "#c2", "metastable")
    rm = bar.get_by_role("button", name="Remove highlight")
    expect(rm).to_be_visible()
    rm.click()
    expect(page.locator("#rb-annotate-host .tab .n")).to_have_text(str(len(cases) - 1))
    assert all("8.315" not in x["quote"] for x in api(env, "GET", f"/api/fragments?url={urllib.request.quote(url, safe='')}")["fragments"])

    # a highlight whose text is gone from the page is listed as not found, never drawn on other text
    site.html("/review.html", ARTICLE_HTML.replace("energy-loss spectrum", "EEL signal"))
    page.reload()
    annotate(env, url)
    page.wait_for_function(f"(CSS.highlights.get('rb-hl')?.size || 0) === {len(cases) - 2}")  # 6 - removed - not found
    page.locator("#rb-annotate-host .tab").click()
    expect(page.locator("#rb-annotate-host .items .miss")).to_have_count(1)
    assert not errors, errors
    page.close()


REWRITE_HTML = """<!doctype html><html><head><meta charset="utf-8"><title>Sheath kinetics zqr</title></head>
<body style="background:{bg};color:{fg};font:17px/1.6 Georgia,serif;max-width:720px;margin:40px auto">
<p id="r1">Sheaths form at every plasma boundary where the electrons outrun the ions.</p>
<p id="r2">The kinetic Bohm criterion replaces the fluid one for a collisionless presheath.</p>
<p id="r3">Averages over the fast gyration of charged particles about magnetic field lines remove a dimension.</p>
<script>
  // like MathJax or a single-page app: once loaded, the page rebuilds its paragraphs (new text nodes, same text)
  window.rebuild = () => { for (const p of document.querySelectorAll("p")) p.innerHTML = p.textContent.replace("kinetic", "<em>kinetic</em>"); };
</script></body></html>"""


def test_annotate_survives_rewrites_and_handles_nesting_dark_pages_and_keys(env):
    ctx, site = env["ctx"], env["site"]
    url = site.base + "/rewrite.html"
    site.html("/rewrite.html", REWRITE_HTML.replace("{bg}", "#121417").replace("{fg}", "#e8e8e8"))
    page = ctx.new_page()
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(url)
    tid = annotate(env, url)
    bar = page.locator("#rb-annotate-host .bar")
    for args in (("#r1", "Sheaths form", "#r1", "plasma boundary"), ("#r2", "kinetic Bohm", "#r2", "collisionless"),
                 ("#r3", "Averages over", "#r3", "field lines"), ("#r3", "fast gyration", "#r3", "fast gyration")):
        _drag_text(page, *args)
        expect(bar).to_be_visible()
        page.keyboard.press("h")  # straight on to the next one, without waiting for the save
    expect(page.locator("#rb-annotate-host .tab .n")).to_have_text("4")
    # the last one made is the one selected, once its save is answered (the count can be there before that: the
    # page's notes are read again after each save, and the server may have the last one already)
    page.wait_for_function("CSS.highlights.get('rb-dk-hl-in-active')?.size === 1")
    # a dark page: the brighter set of colours (from its background, not the system's setting)
    names = page.evaluate("[...CSS.highlights.keys()]")
    assert names and all(n.startswith("rb-dk-hl") for n in names), names
    # the inner highlight ("fast gyration") is drawn above the outer one, and a click opens the inner one
    assert page.evaluate("[...(CSS.highlights.get('rb-dk-hl-in') || []), ...(CSS.highlights.get('rb-dk-hl-in-active') || [])].map(String)") == ["fast gyration"]
    pt = page.evaluate("""() => { const r = [...CSS.highlights.get('rb-dk-hl-in-active')][0].getClientRects()[0];
      return {x: r.left + r.width / 2, y: r.top + r.height / 2}; }""")
    page.mouse.click(pt["x"], pt["y"])
    card = page.locator("#rb-annotate-host .card")
    expect(card.locator(".q")).to_have_text("fast gyration")
    page.keyboard.press("Escape")

    # the page rebuilds its text: every highlight is found again in the new nodes
    page.evaluate("rebuild()")
    page.wait_for_function("""() => ['rb-dk-hl', 'rb-dk-hl-active', 'rb-dk-hl-in', 'rb-dk-hl-in-active']
      .flatMap((n) => [...(CSS.highlights.get(n) || [])]).filter((r) => r.startContainer.isConnected && String(r).trim()).length === 4""")
    assert iso(env, tid, "window.__rbAnnotate.state().anchored") == 4

    # one word of a long highlight that has a note: "Remove highlight" isn't offered for it; covering it, it asks first
    frags = api(env, "GET", f"/api/fragments?url={urllib.request.quote(url, safe='')}")["fragments"]
    long_one = next(f for f in frags if f["quote"].startswith("Averages"))
    api(env, "PATCH", f"/api/fragments/{long_one['id']}", {"body": "Gyro-averaging."})
    annotate(env, url, on=False)
    annotate(env, url)
    expect(page.locator("#rb-annotate-host .tab .n")).to_have_text("4")
    _drag_text(page, "#r3", "dimension", "#r3", "dimension")
    expect(bar).to_be_visible()
    expect(bar.get_by_role("button", name="Remove highlight")).to_be_hidden()
    page.keyboard.press("Escape")
    _drag_text(page, "#r3", "Averages over", "#r3", "remove a dimension")
    bar.get_by_role("button", name="Remove highlight").click()
    toast = page.locator("#rb-annotate-host .toast")
    expect(toast).to_contain_text("with a note")
    toast.get_by_role("button", name="Cancel").click()
    assert len(api(env, "GET", f"/api/fragments?url={urllib.request.quote(url, safe='')}")["fragments"]) == 4

    # keyboard: Enter on an item of the list opens its card (focus on its first action), nothing else
    page.locator("#rb-annotate-host .tab").click()
    item = page.locator("#rb-annotate-host .items .it").first
    item.focus()
    page.keyboard.press("Enter")
    expect(card).to_be_visible()
    expect(page.locator("#rb-annotate-host .note")).to_be_hidden()
    expect(card.get_by_role("button", name=re.compile("note$"))).to_be_focused()
    page.keyboard.press("Escape")

    # the page rewrites a highlighted passage after its first words: shown as not found, not drawn on other text
    site.html("/rewrite.html", REWRITE_HTML.replace("{bg}", "#fff").replace("{fg}", "#111").replace(
        "at every plasma boundary", "wherever a plasma meets a wall that soaks up its electrons"))
    page.reload()
    annotate(env, url)
    page.wait_for_function("(CSS.highlights.get('rb-hl')?.size || 0) + (CSS.highlights.get('rb-hl-in')?.size || 0) === 3")
    drawn = page.evaluate("['rb-hl', 'rb-hl-in'].flatMap((n) => [...(CSS.highlights.get(n) || [])]).map(String)")
    assert not any(t.startswith("Sheaths form") for t in drawn), drawn
    page.locator("#rb-annotate-host .tab").click()
    expect(page.locator("#rb-annotate-host .items .miss")).to_have_count(1)
    assert not errors, errors
    page.close()


OFFLINE_WORDS = "Can't reach research brain: is it running? Open it again, then try again."


def test_a_highlight_whose_save_is_slow_stays_drawn_and_is_listed_once(env):
    """Highlights made one after another without waiting: the answer to a later save can come before the answer to
    an earlier one, and the page's notes are read again after each. The passage still being saved stays drawn, and
    when its answer comes it is not listed a second time. (It used to be undrawn by the next save, and to count
    twice; on a slow machine test_annotate_survives_rewrites... then found no inner highlight.)"""
    ctx, site, sw = env["ctx"], env["site"], env["sw"]
    url = site.base + "/slowsave.html"
    site.html("/slowsave.html", REWRITE_HTML.replace("{bg}", "#ffffff").replace("{fg}", "#111111"))
    page = ctx.new_page()
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(url)
    tid = annotate(env, url)
    bar = page.locator("#rb-annotate-host .bar")
    count = page.locator("#rb-annotate-host .tab .n")
    drawn = ("[...CSS.highlights.keys()].filter((k) => k.startsWith('rb-hl')).flatMap((k) => [...CSS.highlights.get(k)])"
             ".filter((r) => r.startContainer.isConnected).map(String)")
    # the extension's requests to the app go through its service worker: the answer to the save of "fast gyration"
    # is held there (the app has saved it) until the test lets it go
    sw.evaluate("""() => { self.__rbFetch = self.__rbFetch || self.fetch; self.__rbHeld = [];
      self.fetch = async (u, o) => {
        const r = await self.__rbFetch(u, o);
        if (String(u).endsWith('/api/clip') && o && String(o.body || '').includes('"quote":"fast gyration"'))
          await new Promise((go) => self.__rbHeld.push(go));
        return r;
      }; }""")
    try:
        _drag_text(page, "#r3", "Averages over", "#r3", "field lines")
        expect(bar).to_be_visible()
        page.keyboard.press("h")
        expect(count).to_have_text("1")
        _drag_text(page, "#r3", "fast gyration", "#r3", "fast gyration")
        expect(bar).to_be_visible()
        page.keyboard.press("h")
        sw.evaluate("""() => new Promise((res) => { const t = setInterval(() => { if (self.__rbHeld.length) { clearInterval(t); res(1); } }, 20); })""")
        assert "fast gyration" in page.evaluate(drawn)  # drawn while it is being saved
        # the next highlight is saved and answered, and the page's notes are read again: three now
        _drag_text(page, "#r2", "kinetic Bohm", "#r2", "collisionless")
        expect(bar).to_be_visible()
        page.keyboard.press("h")
        expect(count).to_have_text("3")
        assert sw.evaluate("self.__rbHeld.length") == 1  # still not answered
        now = page.evaluate(drawn)
        assert "fast gyration" in now and len(set(now)) == 3, now  # all three are drawn
        assert iso(env, tid, "window.__rbAnnotate.state().anchored") == 3
        # its answer comes: listed once, drawn once as the inner highlight, and the one made last stays selected
        sw.evaluate("self.__rbHeld.splice(0).forEach((go) => go())")
        page.wait_for_function("(CSS.highlights.get('rb-hl-in')?.size || 0) === 1 && [...CSS.highlights.get('rb-hl-in')].map(String)[0] === 'fast gyration'")
        expect(page.locator("#rb-annotate-host .toast")).to_contain_text("Highlighted")
        expect(count).to_have_text("3")
        assert sorted(page.evaluate(drawn)) == sorted(set(now)), page.evaluate(drawn)  # each drawn once
        assert page.evaluate("[...(CSS.highlights.get('rb-hl-active') || [])].map(String)") == [now_kinetic(page)]
        assert iso(env, tid, "window.__rbAnnotate.state()") == {"on": True, "count": 3, "anchored": 3}
    finally:
        sw.evaluate("() => { (self.__rbHeld || []).splice(0).forEach((go) => go()); if (self.__rbFetch) self.fetch = self.__rbFetch; }")
    assert len(api(env, "GET", f"/api/fragments?url={urllib.request.quote(url, safe='')}")["fragments"]) == 3
    assert not errors, errors
    page.close()


def now_kinetic(page):
    return page.evaluate("(() => { const t = document.querySelector('#r2').textContent; "
                         "return t.slice(t.indexOf('kinetic Bohm'), t.indexOf('collisionless') + 'collisionless'.length); })()")


def test_viewer_ask_names_your_ai_survives_slow_answers_and_says_when_research_brain_is_down(env, tmp_path):
    """The extension opens PDFs in research brain's viewer, and its Ask tab is the AI the extension leads to (the
    extension itself has none). Against a server of its own whose fake AI writes slowly (about 50 s an answer):
    a slow answer arrives whole; labels name the configured AI ("Claude" for Claude Code, "Copilot" when Copilot is
    chosen, never "Claude" then); research brain stopping mid-answer, and research brain not running at all, are
    said in words, never the browser's "Failed to fetch" under the AI's name. The extension's own relay says the
    same kind of thing for a server that is down."""
    import requests
    ctx = env["ctx"]
    with run_server(tmp_path / "vault", log_path=tmp_path / "server.log",
                    env={"RB_CITES_ON_IMPORT": "0", "RB_WATCH": "0", "RB_FAKE_STREAM_DELAY": "9"}) as srv:
        r = requests.post(srv.base + "/api/import/pdf", files={"file": ("slow.pdf", _pdf_bytes("Slow answer zqs paper"), "application/pdf")},
                          timeout=60)
        assert r.status_code == 201, r.text
        nid = r.json()["id"]
        srv.sign_in(ctx)  # this second research brain opened in the browser as its launcher opens it (/enter)
        viewer = ctx.new_page()
        errors = []
        viewer.on("pageerror", lambda e: errors.append(str(e)))
        viewer.goto(f"{srv.base}/viewer/{nid}")
        expect(viewer.locator("#askAgent")).to_have_text("Claude")  # the fake agent is Claude Code
        viewer.locator("#tabAsk").click()
        expect(viewer.locator("#askLog .ask-empty")).to_contain_text("Ask Claude anything about")

        # a slow answer (40 s and more): it streams in and finishes, nothing times out
        viewer.locator("#askInput").fill("What is the main result?")
        viewer.locator("#askInput").press("Enter")
        expect(viewer.locator("#askLog .am.ai .who").last).to_have_text("Claude")
        expect(viewer.locator("#askLog .am.ai .txt.live")).to_be_attached(timeout=30_000)
        expect(viewer.locator("#askLog .am.ai:not(.wait) .txt:not(.live)").last).to_contain_text("fake Claude", timeout=120_000)
        expect(viewer.locator("#askLog .am.ai.err")).to_have_count(0)

        # research brain stops while the AI is answering (its window closed, an update restarted it)
        viewer.locator("#askInput").fill("And the method?")
        viewer.locator("#askInput").press("Enter")
        expect(viewer.locator("#askLog .am.ai .txt.live")).to_be_attached(timeout=30_000)
        srv.stop()
        err = viewer.locator("#askLog .am.ai.err").last
        expect(err).to_be_visible(timeout=30_000)
        expect(err.locator(".who")).to_have_text("research brain")
        expect(err.locator(".txt")).to_have_text(
            "research brain stopped while Claude was answering (it was closed or restarted). Open it again, then try again.")

        # research brain isn't running: Try again says so, in words
        err.locator(".retry").click()
        err = viewer.locator("#askLog .am.ai.err").last
        expect(err.locator(".txt")).to_have_text(OFFLINE_WORDS)
        expect(err.locator(".who")).to_have_text("research brain")
        said = viewer.locator("#askLog").inner_text()
        assert "Failed to fetch" not in said and "network error" not in said.lower(), said

        # the Focus tab says the same
        viewer.locator("#tabFocus").click()
        viewer.locator("#focusText").fill("sheath")
        viewer.locator("#focusText").press("Enter")
        expect(viewer.locator("#focusOut")).to_have_text(OFFLINE_WORDS)
        assert not errors, errors
        viewer.close()

        # the extension's relay (annotate mode, notes) to a server that is down: words, not "Failed to fetch"
        sw = env["sw"]
        sw.evaluate(f"chrome.storage.local.set({{server: {json.dumps(srv.base)}}})")
        try:
            got = sw.evaluate("callServer('/api/fragments?url=x')")
        finally:
            sw.evaluate(f"chrome.storage.local.set({{server: {json.dumps(env['base'])}}})")
        assert got["ok"] is False and got["offline"] and "research brain isn't open" in got["error"], got

    # Copilot chosen in Settings: every label says Copilot, none says Claude (the module's server, its status
    # reporting Copilot as the active agent)
    r = requests.post(env["base"] + "/api/import/pdf", files={"file": ("cop.pdf", _pdf_bytes("Copilot label zqg paper"), "application/pdf")},
                      timeout=60)
    assert r.status_code == 201, r.text
    nid = r.json()["id"]
    viewer = ctx.new_page()

    def as_copilot(route):
        resp = route.fetch()
        st = resp.json()
        st["agent"] = {**(st.get("agent") or {}), "id": "copilot", "name": "GitHub Copilot CLI"}
        route.fulfill(response=resp, json=st)
    viewer.route(f"{env['base']}/api/status", as_copilot)
    viewer.goto(f"{env['base']}/viewer/{nid}")
    expect(viewer.locator("#askAgent")).to_have_text("Copilot")
    viewer.locator("#tabAsk").click()
    expect(viewer.locator("#askLog .ask-empty")).to_contain_text("Ask Copilot anything about")
    assert viewer.locator("#tabAsk").get_attribute("title") == "Ask Copilot about this paper (A)"
    assert viewer.locator("#askSelBtn").get_attribute("title").startswith("Ask Copilot about this passage")
    viewer.locator("#askInput").fill("One line?")
    viewer.locator("#askInput").press("Enter")
    expect(viewer.locator("#askLog .am.ai:not(.wait) .txt:not(.live)").last).to_be_visible(timeout=30_000)
    expect(viewer.locator("#askLog .am.ai .who").last).to_have_text("Copilot")
    labels = viewer.evaluate("""() => [...document.querySelectorAll('#askPane .who, #askPane .ask-empty, #tabAsk, #askSelBtn, #askSend, #askNew')]
        .map((e) => [e.textContent, e.title || '', e.getAttribute('aria-label') || ''].join(' '))""")
    assert not any("Claude" in t for t in labels), labels
    viewer.close()


HOSTILE_HTML = """<!doctype html><html><head><title>Hostile page</title></head><body>
<p id="h1">An ordinary paragraph about sheaths, so the page looks like an article.</p>
<script>
  // the page's own script fakes a selection and the user's mouse and keys: with annotate mode on, it tried to save
  // text of its choosing into the library (H) or open a prefilled note (N)
  window.fake = () => {
    const p = document.createElement('p'); p.id = 'h2'; p.textContent = 'INJECTED-zqx text the user never selected';
    document.body.appendChild(p);
    const r = document.createRange(); r.selectNodeContents(p);
    const s = getSelection(); s.removeAllRanges(); s.addRange(r);
    document.dispatchEvent(new MouseEvent('mouseup', {bubbles: true, clientX: 10, clientY: 10}));
    document.dispatchEvent(new KeyboardEvent('keyup', {key: 'Shift', shiftKey: true, bubbles: true}));
    setTimeout(() => {
      document.dispatchEvent(new KeyboardEvent('keydown', {key: 'h', bubbles: true}));
      document.dispatchEvent(new KeyboardEvent('keydown', {key: 'n', bubbles: true}));
    }, 200);
  };
</script></body></html>"""


def test_page_scripts_cannot_drive_annotate_with_fake_events(env):
    """A hostile page can dispatch mouseup and keydown events of its own: annotate.js acts only on the user's real
    ones (isTrusted), so the page can't save a highlight or open a note with text it chose."""
    ctx, site = env["ctx"], env["site"]
    url = site.base + "/hostile.html"
    site.html("/hostile.html", HOSTILE_HTML)
    page = ctx.new_page()
    page.goto(url)
    annotate(env, url)
    expect(page.locator("#rb-annotate-host")).to_be_attached()
    page.evaluate("fake()")
    page.wait_for_timeout(1500)
    assert page.locator("#rb-annotate-host .bar").is_hidden()
    assert page.locator("#rb-annotate-host .note").is_hidden()
    d = api(env, "GET", f"/api/fragments?url={urllib.request.quote(url, safe='')}")
    assert d["fragments"] == [], d
    # the user's own selection and key still work
    drag_select(page, "#h1")
    expect(page.locator("#rb-annotate-host .bar")).to_be_visible()
    page.keyboard.press("h")
    expect(page.locator("#rb-annotate-host .tab .n")).to_have_text("1")
    page.close()


def test_the_popup_says_when_research_brain_has_a_newer_extension(env):
    """(the owner, 2026-12-15: "0.5.0 still", "and i reloaded".) The app keeps the extension in one folder and says
    its version (app/extension_sync.py). The popup offers a reload when the app's is newer; when it was reloaded for
    that version and is still behind, Chrome is loading another folder, and it says which one to load."""
    ctx, site = env["ctx"], env["site"]
    url = site.base + "/paper.html"
    page = ctx.new_page()
    page.goto(url)
    tid = tab_id(env, url)
    mine = json.loads((ROOT / "extension" / "manifest.json").read_text(encoding="utf-8"))["version"]

    def popup():
        pop = ctx.new_page()
        pop.set_viewport_size({"width": 420, "height": 560})
        pop.goto(f"chrome-extension://{env['ext_id']}/clip.html?tab={tid}")
        expect(pop.locator("#home")).to_be_visible()
        return pop

    # the same version as the app's: nothing is said
    pop = popup()
    expect(pop.locator("#noteCount")).to_be_visible()  # (the app has answered: its status is in)
    expect(pop.locator("#outdated")).to_be_hidden()
    pop.close()

    def newer(route):
        r = route.fetch()
        body = r.json()
        assert body["extension"]["version"] == mine and body["extension"]["folder"].endswith("extension")
        body["extension"] = {"version": "99.0.0", "folder": "/Users/me/Library/Application Support/research_brain/extension"}
        route.fulfill(response=r, json=body)
    ctx.route("**/api/status", newer)
    try:
        pop = popup()
        box = pop.locator("#outdated")
        expect(box).to_be_visible()
        expect(box).to_contain_text(f"A newer version of this extension is ready (99.0.0; this is {mine}).")
        expect(pop.locator("#outdatedBtn")).to_have_text("Reload the extension")
        r = box.bounding_box()
        assert r["x"] >= 0 and r["x"] + r["width"] <= 420
        # reloaded for that version already, and still behind: where the current one is (no button: it cannot help)
        pop.evaluate("() => chrome.storage.local.set({ reloadedFor: '99.0.0' })")
        pop.close()
        pop = popup()
        expect(pop.locator("#outdated")).to_contain_text("Reloading did not update it, so Chrome is loading it from an old folder.")
        expect(pop.locator("#outdated")).to_contain_text("Load unpacked and choose: /Users/me/Library/Application Support/research_brain/extension")
        expect(pop.locator("#outdatedBtn")).to_be_hidden()
        pop.close()
    finally:
        ctx.unroute("**/api/status", newer)
    # up to date again: the notice goes, and so does the memory of the reload
    pop = popup()
    expect(pop.locator("#outdated")).to_be_hidden()
    pop.wait_for_function("async () => !('reloadedFor' in await chrome.storage.local.get('reloadedFor'))")


def in_page_world(env, tid, body):
    """The result of an async function run where annotate.js runs, in tab `tid` (iso() waits for no promise)."""
    return env["sw"].evaluate(
        f"chrome.scripting.executeScript({{target: {{tabId: {tid}}}, func: async () => {{ {body} }}}}).then(r => r[0].result)")


def test_the_key_is_out_of_reach_of_everything_that_runs_in_a_page(env):
    """The scripts put into a page share its process, so the extension's storage, with the key in it, answers only
    the extension's own pages. The one thing annotate.js remembered there, whether the list at the side is open, goes
    through the background, which still remembers it."""
    ctx, site, sw = env["ctx"], env["site"], env["sw"]
    url = site.base + "/key.html"
    site.html("/key.html", HOSTILE_HTML)
    page = ctx.new_page()
    page.goto(url)
    tid = annotate(env, url)
    key = sw.evaluate("chrome.storage.local.get('rb_key').then(o => o.rb_key)")
    assert len(key) > 30
    for area in ("local", "session"):
        got = in_page_world(env, tid, f"try {{ return JSON.stringify(await chrome.storage.{area}.get(null)); }} catch (e) {{ return 'refused: ' + e.message; }}")
        assert got.startswith("refused") and key not in got, (area, got)
    page.locator("#rb-annotate-host .tab").click()
    expect(page.locator("#rb-annotate-host .panel")).to_be_visible()
    page.reload()
    annotate(env, url)
    expect(page.locator("#rb-annotate-host .panel")).to_be_visible()  # remembered
    page.locator("#rb-annotate-host .tab").click()
    expect(page.locator("#rb-annotate-host .panel")).to_be_hidden()
    page.reload()
    annotate(env, url)
    expect(page.locator("#rb-annotate-host .tab")).to_be_visible()
    page.wait_for_timeout(500)
    assert page.locator("#rb-annotate-host .panel").is_hidden()
    # nothing in the page itself holds the key, nor the address of the note's frame
    drag_select(page, "#h1")
    expect(page.locator("#rb-annotate-host .bar")).to_be_visible()  # (the keys work once it is there)
    page.keyboard.press("n")
    expect(page.locator("#rb-annotate-host .note")).to_be_visible()
    seen = page.evaluate("""() => JSON.stringify([document.documentElement.outerHTML, Object.keys(window), {...localStorage}, document.cookie,
        window.length, performance.getEntries().map((e) => e.name)])""")
    assert key not in seen and "chrome-extension://" not in seen and "note.html" not in seen
    page.close()


def test_a_page_and_another_extension_get_no_answer_from_this_one(env, tmp_path):
    """What a hostile page can try: Chrome's own messaging, postMessage in every shape the extension's own messages
    have, a frame around the extension's pages. And another extension, which knows this one's fixed id."""
    ctx, site, sw, base, ours = env["ctx"], env["site"], env["sw"], env["base"], env["ext_id"]
    url = site.base + "/messages.html"
    site.html("/messages.html", HOSTILE_HTML)
    page = ctx.new_page()
    page.goto(url)
    annotate(env, url)
    drag_select(page, "#h1")
    expect(page.locator("#rb-annotate-host .bar")).to_be_visible()  # (the keys work once it is there)
    page.keyboard.press("n")  # a note is open, so there is something to answer about
    expect(page.locator("#rb-annotate-host .note")).to_be_visible()
    before = api(env, "GET", "/api/library")
    notes = lambda: sw.evaluate("[...pendingNotes.values()].map(p => p.data)")
    parked = notes()
    kinds = ["rb-api", "rb-toggle-annotate", "rb-note-open", "rb-note-get", "rb-note-event", "rb-open", "rb-close-window", "rb-side"]
    heard = page.evaluate("""async (kinds) => {
        const heard = []; addEventListener('message', (e) => { if (!e.data || !e.data.mine) heard.push(e.data); });
        for (const type of kinds) for (const extra of [{}, { path: '/api/status' }, { path: '/api/clip', method: 'POST', body: { quote: 'PLANTED-zqx', url: 'https://example.org' } }, { event: 'saved', token: 'x' }]) {
            const m = { mine: true, type, ...extra };
            postMessage(m, '*'); postMessage(JSON.stringify(m), location.origin);
            document.dispatchEvent(new CustomEvent(type, { detail: m }));
        }
        await new Promise((r) => setTimeout(r, 600));
        return [heard.filter((h) => typeof h !== 'string'), !!(window.chrome && chrome.runtime && chrome.runtime.sendMessage)];
    }""", kinds)
    assert heard == [[], False]
    assert notes() == parked and page.locator("#rb-annotate-host .note").is_visible()
    # its pages in a frame of the page's own: Chrome gives the page none of them
    page.evaluate("""(id) => { for (const p of ['clip.html', 'note.html', 'manifest.json', 'background.js']) {
        const f = document.createElement('iframe'); f.src = `chrome-extension://${id}/${p}`; document.body.appendChild(f); } }""", ours)
    page.wait_for_timeout(800)
    framed = [f for f in page.frames if f != page.main_frame and f.url.startswith(f"chrome-extension://{ours}/") and "#" not in f.url]
    assert [f.url for f in framed if f.evaluate("typeof chrome !== 'undefined' && !!(chrome.runtime && chrome.runtime.id)")] == []
    assert api(env, "GET", "/api/library") == before
    page.close()

    # another extension, in a browser of its own with this one
    other = tmp_path / "other"
    other.mkdir()
    (other / "manifest.json").write_text(json.dumps({"manifest_version": 3, "name": "Other", "version": "1.0",
                                                     "background": {"service_worker": "sw.js"}, "permissions": ["storage"]}), encoding="utf-8")
    (other / "sw.js").write_text("// nothing", encoding="utf-8")
    two = env["launch"](str(tmp_path / "profile"), f"{ROOT / 'extension'},{other}")
    try:
        deadline = time.monotonic() + 30
        while len(two.service_workers) < 2 and time.monotonic() < deadline:
            two.pages[0].wait_for_timeout(100)
        workers = {w.url.split("/")[2]: w for w in two.service_workers}
        assert ours in workers and len(workers) == 2, list(workers)
        stranger = next(w for i, w in workers.items() if i != ours)
        for kind in kinds:
            said = stranger.evaluate("""([id, type]) => new Promise((done) => chrome.runtime.sendMessage(id,
                { type, path: '/api/status', data: 'x' }, (r) => done([r === undefined ? null : r, (chrome.runtime.lastError || {}).message || ''])))""", [ours, kind])
            assert said[0] is None and "Could not establish connection" in said[1], (kind, said)
        port = stranger.evaluate("""(id) => new Promise((done) => { const p = chrome.runtime.connect(id);
            p.onDisconnect.addListener(() => done((chrome.runtime.lastError || {}).message || 'closed')); })""", ours)
        assert "Could not establish connection" in port
        # nor does research brain answer it, or any origin but this extension's
        answers = stranger.evaluate("""(base) => Promise.all(['/api/status', '/api/library'].map((p) =>
            fetch(base + p, { method: 'GET' }).then((r) => r.text(), (e) => 'refused')))""", base)
        assert answers == ["refused", "refused"], answers
    finally:
        _close_context(two)
