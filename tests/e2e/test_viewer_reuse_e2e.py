"""Citations reuse the paper's open viewer tab and select the paper on the map (static/viewerlink.js, app/viewers.py):
clicking a citation twice opens one viewer, and the second click moves it to the new page; a viewer opened some
other way (typed, from the app window) is found and moved instead of a second one opening; a citation in a viewer
to its own paper jumps in place, and one to another paper reuses that paper's viewer and selects it in the app.

Run:  python -m pytest -q tests/e2e/test_viewer_reuse_e2e.py
"""
from __future__ import annotations

import json
import sys
import urllib.request
from pathlib import Path

import pytest

pytest.importorskip("playwright.sync_api")
pytest.importorskip("reportlab")
from playwright.sync_api import sync_playwright  # noqa: E402

from rb_testserver import run_server  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from pdfvision_fixture import make_paper  # noqa: E402

ENGINES = ["chromium", "webkit"]


def _paper(s, root, title, name):
    import requests
    req = urllib.request.Request(s.base + "/api/notes", method="POST", headers={"Content-Type": "application/json"},
                                 data=json.dumps({"type": "paper", "title": title, "abstract": "A test paper."}).encode())
    with urllib.request.urlopen(req, timeout=30) as r:
        nid = json.loads(r.read())["id"]
    pdf = make_paper(root / name)
    r = requests.post(s.base + f"/api/notes/{nid}/pdf", files={"file": (name, pdf.read_bytes(), "application/pdf")}, timeout=60)
    assert r.ok, r.text
    return nid


@pytest.fixture(scope="module")
def srv(tmp_path_factory):
    root = tmp_path_factory.mktemp("reuse")
    with run_server(root / "vault", env={"RB_WATCH": "0", "RB_CITES_ON_IMPORT": "0"}) as s:
        s.a = _paper(s, root, "Flow pulsing in Hall thrusters", "a.pdf")
        s.b = _paper(s, root, "Sheath formation at a floating wall", "b.pdf")
        yield s


def _wait(page, expr, timeout=20000):
    """Polls (WebKit refuses wait_for_function's eval under the app's CSP)."""
    for _ in range(timeout // 100):
        if page.evaluate(expr):
            return True
        page.wait_for_timeout(100)
    return False


def _app(pw, engine, srv):
    try:
        b = getattr(pw, engine).launch()
    except Exception as e:  # noqa: BLE001
        pytest.skip(f"no {engine} for Playwright: {str(e).splitlines()[0]}")
    ctx = b.new_context(viewport={"width": 1400, "height": 900}, service_workers="block")
    page = ctx.new_page()
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(srv.base + "/")
    assert _wait(page, "!!(window.__rb && window.__rb.S && window.RBViewerLink && window.__rb.S.nodes.size >= 2)", 30000)
    page.locator("#btn-chat").click()
    return b, ctx, page, errors


def _answer(page, text):
    page.evaluate("(t) => { window.__rb.S.chat = [{role: 'user', content: 'Where?'}, {role: 'assistant', content: t}]; window.__rb.renderChat(); }", text)
    assert _wait(page, "document.querySelectorAll('#chat-log .msg.assistant a.cite').length >= 2", 10000)


def _viewer_ready(v):
    assert _wait(v, "!!document.querySelector('#pages .page') && !!window.RBViewerLink", 30000)


@pytest.mark.parametrize("engine", ENGINES)
def test_a_second_citation_reuses_the_viewer_and_the_paper_is_selected(srv, engine):
    with sync_playwright() as pw:
        b, ctx, page, errors = _app(pw, engine, srv)
        _answer(page, f"Thrust rises [[{srv.a}]] p. 1 and the wall heats [[{srv.a}]] p. 2.")
        page.locator("#chat-input").focus()
        cites = page.locator("#chat-log .msg.assistant a.cite")
        with ctx.expect_page() as pop:
            cites.nth(0).click()
        v = pop.value
        _viewer_ready(v)
        assert "page=1" in v.evaluate("location.hash")
        # the paper is selected on the map, like clicking its dot, and your typing place is kept
        assert _wait(page, f"window.__rb.S.selected === {json.dumps(srv.a)}", 10000)
        assert _wait(page, f"!!(window.__rb.S.cur && window.__rb.S.cur.id === {json.dumps(srv.a)})", 10000)
        assert page.evaluate("document.activeElement && document.activeElement.id") == "chat-input"
        # the second citation: the same tab moves to page 2, no new tab
        n = len(ctx.pages)
        cites.nth(1).click()
        assert _wait(v, "location.hash.includes('page=2')", 10000), v.evaluate("location.hash")
        page.wait_for_timeout(800)
        assert len(ctx.pages) == n
        b.close()
    assert not errors, errors


@pytest.mark.parametrize("engine", ENGINES)
def test_a_viewer_opened_another_way_is_found_and_moved(srv, engine):
    with sync_playwright() as pw:
        b, ctx, page, errors = _app(pw, engine, srv)
        # opened directly (typed, from the app window, a reload): this page has no handle on it
        v = ctx.new_page()
        v.goto(srv.base + f"/viewer/{srv.b}#page=1")
        _viewer_ready(v)
        assert _wait(page, f"(async () => {{ await window.RBViewerLink.refresh(); return window.RBViewerLink.isOpen({json.dumps(srv.b)}); }})()", 15000)
        page.bring_to_front()
        _answer(page, f"The sheath [[{srv.b}]] p. 2 and again [[{srv.b}]] p. 1.")
        n = len(ctx.pages)
        page.locator("#chat-log .msg.assistant a.cite").nth(0).click()
        assert _wait(v, "location.hash.includes('page=2')", 10000), v.evaluate("location.hash")
        page.wait_for_timeout(800)
        assert len(ctx.pages) == n  # no second viewer
        assert _wait(page, "[...document.querySelectorAll('#toasts .toast')].some((t) => /already open/.test(t.textContent))", 5000)
        b.close()
    assert not errors, errors


@pytest.mark.parametrize("engine", ENGINES)
def test_citations_inside_a_viewer(srv, engine):
    with sync_playwright() as pw:
        b, ctx, page, errors = _app(pw, engine, srv)
        va = ctx.new_page()
        va.goto(srv.base + f"/viewer/{srv.a}#page=1")
        _viewer_ready(va)
        vb = ctx.new_page()
        vb.goto(srv.base + f"/viewer/{srv.b}#page=1")
        _viewer_ready(vb)
        assert _wait(va, f"(async () => {{ await window.RBViewerLink.refresh(); return window.RBViewerLink.isOpen({json.dumps(srv.b)}); }})()", 15000)
        add = """([href, id, top]) => { const a = document.createElement('a'); a.className = 'cite'; a.id = id; a.href = href;
          a.target = '_blank'; a.rel = 'noopener'; a.textContent = id;
          a.style.cssText = `position:fixed;left:300px;top:${top}px;z-index:2147483647;background:#fff;padding:4px`;
          document.body.appendChild(a); }"""
        va.evaluate(add, [f"/viewer/{srv.a}#page=2", "own", 200])
        va.evaluate(add, [f"/viewer/{srv.b}#page=2", "other", 260])
        n = len(ctx.pages)
        # its own paper: jumps in place
        va.locator("#own").click()
        assert _wait(va, "location.hash.includes('page=2')", 10000)
        # another paper that's open: that viewer moves, and the app selects the paper
        va.locator("#other").click()
        assert _wait(vb, "location.hash.includes('page=2')", 10000), vb.evaluate("location.hash")
        assert _wait(page, f"window.__rb.S.selected === {json.dumps(srv.b)}", 10000)
        va.wait_for_timeout(800)
        assert len(ctx.pages) == n
        b.close()
    assert not errors, errors


# A browser draws nothing in a hidden tab, and Playwright keeps every page visible, so the viewer is told it's
# hidden the way a browser tells it (document.hidden, visibilitychange).
_HIDE = """(h) => { window.__rbHidden = h;
  if (!window.__rbHideOn) { window.__rbHideOn = true;
    Object.defineProperty(document, 'hidden', { configurable: true, get: () => !!window.__rbHidden });
    Object.defineProperty(document, 'visibilityState', { configurable: true, get: () => (window.__rbHidden ? 'hidden' : 'visible') }); }
  document.dispatchEvent(new Event('visibilitychange')); }"""


@pytest.mark.parametrize("engine", ENGINES)
def test_a_viewer_in_the_background_moves_to_the_cited_place(srv, engine):
    with sync_playwright() as pw:
        b, ctx, page, errors = _app(pw, engine, srv)
        v = ctx.new_page()
        v.goto(srv.base + f"/viewer/{srv.b}#page=1")
        _viewer_ready(v)
        assert _wait(page, f"(async () => {{ await window.RBViewerLink.refresh(); return window.RBViewerLink.isOpen({json.dumps(srv.b)}); }})()", 15000)
        title = v.evaluate("document.title")
        v.evaluate(_HIDE, True)  # the viewer goes to the background, the app comes to the front
        page.bring_to_front()
        _answer(page, f"The sheath [[{srv.b}]] p. 2 and again [[{srv.b}]] p. 1.")
        # a citation that carries its quote (as a located citation does), with an apostrophe and parentheses
        page.evaluate("""(href) => { const a = document.createElement('a'); a.className = 'cite'; a.id = 'quoted';
          a.href = href; a.target = '_blank'; a.textContent = 'p. 2';
          document.querySelector('#chat-log .msg.assistant .md, #chat-log .msg.assistant').appendChild(a); }""",
                      f"/viewer/{srv.b}#page=2&hl=" + "Body%20text%20continues%20below%20the%20figure%2C%20far%20from%20it.&x=(it's)")
        n = len(ctx.pages)
        page.locator("#quoted").click()
        # the hidden viewer is on the cited page at once, and its title says it moved
        assert _wait(v, "location.hash.includes('page=2') && document.querySelector('#pageIn').value === '2'", 10000), v.evaluate("location.hash")
        top2 = "(() => { const p = document.querySelector('#pages .page[data-page=\"2\"]'); return p.offsetTop; })()"
        assert v.evaluate(f"document.querySelector('#viewer').scrollTop >= {top2} - 40")
        assert v.evaluate("document.title").startswith("▶ p. 2")
        assert _wait(page, "[...document.querySelectorAll('#toasts .toast')].some((t) => /already open/.test(t.textContent))", 5000)
        assert len(ctx.pages) == n  # no second viewer
        # a while later you look at it: the passage is scrolled into view and highlighted then (a highlight shown
        # while nobody could see it would have faded already), and the title is its own again
        v.wait_for_timeout(4500)
        assert v.evaluate("document.querySelectorAll('#pages .rb-cite').length") == 0
        v.evaluate(_HIDE, False)
        v.bring_to_front()
        assert _wait(v, "document.querySelectorAll('#pages .page[data-page=\"2\"] .rb-cite').length > 0", 10000)
        assert _wait(v, """(() => { const s = document.querySelector('#pages .rb-cite'), vr = document.querySelector('#viewer').getBoundingClientRect();
          const r = s.getBoundingClientRect(); return r.top >= vr.top && r.bottom <= vr.bottom; })()""", 5000)
        assert v.evaluate("document.title") == title
        b.close()
    assert not errors, errors


@pytest.mark.parametrize("engine", ENGINES)
def test_a_cited_passage_keeps_its_highlight_when_the_page_is_drawn_again(srv, engine):
    # the page drawn again while the passage shows (a zoom; the window resized or brought to the front, as a viewer
    # moved in the background is when you look at it) has a new text layer: the highlight went with the old one
    with sync_playwright() as pw:
        b, ctx, page, errors = _app(pw, engine, srv)
        v = ctx.new_page()
        v.goto(srv.base + f"/viewer/{srv.b}#page=1")
        _viewer_ready(v)
        v.evaluate("location.hash = 'page=2&hl=' + encodeURIComponent('Body text continues below the figure, far from it.')")
        mark = "document.querySelectorAll('#pages .page[data-page=\"2\"] .rb-cite').length > 0"
        assert _wait(v, mark, 10000)
        layer = v.evaluate("document.querySelector('#pages .page[data-page=\"2\"] .textLayer') !== null")
        v.evaluate("window.__oldLayer = document.querySelector('#pages .page[data-page=\"2\"] .textLayer')")
        v.locator("#zIn").click()
        assert layer and _wait(v, "(() => { const t = document.querySelector('#pages .page[data-page=\"2\"] .textLayer'); return t && t !== window.__oldLayer; })()", 10000)
        assert v.evaluate(mark)  # drawn again, and still highlighted
        assert v.evaluate("document.querySelectorAll('#pages .page[data-page=\"2\"] .rb-cite-bar').length") == 1
        v.wait_for_timeout(4500)  # and it ends when it would have
        assert v.evaluate("document.querySelectorAll('#pages .rb-cite, #pages .rb-cite-bar').length") == 0
        b.close()
    assert not errors, errors
