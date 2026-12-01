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


def _answer(page, md, pending=False):
    page.evaluate("""([md, pending]) => {
      const S = window.__rb.S;
      S.chat = [{ role: 'user', content: 'Make me a page' },
                pending ? { role: 'assistant', pending: true, live: md, start: Date.now() } : { role: 'assistant', content: md }];
      window.__rb.renderChat();
    }""", [md, pending])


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
    _answer(page, "Try this:\n\n```page\n" + BROKEN + "\n```\n")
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
    _answer(page, "```page\n" + BROKEN + "\n```")
    err = page.locator("#chat-log .pg-err")
    expect(err).to_contain_text("This page has an error")
    expect(err).to_contain_text("undefinedFn" if page.engine == "chromium" else "find and fix the mistake")
    assert "null" not in err.inner_text()


def test_a_page_from_the_internet_is_refused_before_it_runs(page):
    asked = []
    page.route("**/api/blocks/repair", lambda r: (asked.append(1), r.fulfill(status=200, content_type="application/json", body='{"src": ""}')))
    _answer(page, '```page\n<html><body><script src="https://cdn.example.com/x.js"></script></body></html>\n```')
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
    expect(ph).to_contain_text("Writing an interactive page")
    expect(ph).to_contain_text("lines so far")
