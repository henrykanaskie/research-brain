"""Images go along with web search (General chat, the globe on), in Chromium and WebKit: a pasted image and the
question go to the (fake) Claude together with the web tools, the answer comes back from both, and nothing says
images can't go with web search; a library paper's figure named in the question goes along too, and the answer's
footer says what was shown.

Run:  python -m pytest -q tests/e2e/test_web_images_e2e.py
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

# an image made on a canvas, pasted into the question as a real paste event with a file
PASTE = """async () => {
  const c = document.createElement('canvas'); c.width = 400; c.height = 300;
  const g = c.getContext('2d'); g.fillStyle = '#c33'; g.fillRect(0, 0, 400, 300); g.fillStyle = '#36c'; g.fillRect(0, 0, 200, 150);
  const blob = await new Promise((r) => c.toBlob(r, 'image/png'));
  const dt = new DataTransfer(); dt.items.add(new File([blob], 'figure.png', { type: 'image/png' }));
  const ta = document.querySelector('#chat-input'); ta.focus();
  ta.dispatchEvent(new ClipboardEvent('paste', { clipboardData: dt, bubbles: true, cancelable: true }));
}"""


def _api(base, method, path, body=None):
    req = urllib.request.Request(base + path, method=method, data=None if body is None else json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read())


@pytest.fixture(scope="module")
def srv(tmp_path_factory):
    root = tmp_path_factory.mktemp("webimages")
    with run_server(root / "vault", env={"RB_WATCH": "0", "RB_CITES_ON_IMPORT": "0"}) as s:
        nid = _api(s.base, "POST", "/api/notes", {"type": "paper", "title": "Flow pulsing in Hall thrusters",
                                                  "abstract": "Thrust rises with discharge power."})["id"]
        import requests
        r = requests.post(s.base + f"/api/notes/{nid}/pdf",
                          files={"file": ("paper.pdf", make_paper(root / "paper.pdf").read_bytes(), "application/pdf")}, timeout=60)
        assert r.ok, r.text
        _api(s.base, "PUT", "/api/privacy/settings", {"web_search": True})
        s.nid = nid
        yield s


def _wait(page, expr, timeout=20000):
    """Polls (WebKit refuses wait_for_function's eval under the app's CSP)."""
    for _ in range(timeout // 100):
        if page.evaluate(expr):
            return True
        page.wait_for_timeout(100)
    return False


def _open_general_with_web(pw, engine, srv):
    try:
        b = getattr(pw, engine).launch()
    except Exception as e:  # noqa: BLE001
        pytest.skip(f"no {engine} for Playwright: {str(e).splitlines()[0]}")
    page = b.new_context(viewport={"width": 1400, "height": 900}, service_workers="block").new_page()
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(srv.base + "/")
    assert _wait(page, "!!(window.__rb && window.__rb.S && window.__rbChatImages && window.__rbVision)", 30000)
    page.evaluate("localStorage.setItem('rb.chatMode', JSON.stringify('quick'))")
    _api(srv.base, "PUT", "/api/chats/general", {"messages": []})
    page.locator("#btn-chat").click()
    page.evaluate("RB.commands.run('chat.general')")
    assert _wait(page, "!!document.querySelector('.chat-modes button[data-mode=general].on')", 10000)
    assert _wait(page, "window.__rb.S.webAllowed === true", 10000)
    web = page.locator("#btn-chat-web")
    if web.get_attribute("aria-pressed") != "true":
        web.click()
    assert _wait(page, "document.querySelector('#btn-chat-web').getAttribute('aria-pressed') === 'true'", 5000)
    return b, page, errors


def _last_answer(page, n_before):
    assert _wait(page, f"(() => {{ const m = window.__rb.S.chat; const a = m[m.length - 1]; return m.length >= {n_before + 2} "
                       "&& a && a.role === 'assistant' && !a.pending && typeof a.content === 'string' && a.content.length > 0; })()",
                 30000)
    return page.evaluate("window.__rb.S.chat[window.__rb.S.chat.length - 1]")


@pytest.mark.parametrize("engine", ENGINES)
def test_a_pasted_image_goes_along_with_web_search(srv, engine):
    with sync_playwright() as pw:
        b, page, errors = _open_general_with_web(pw, engine, srv)
        sent = []
        page.on("request", lambda r: sent.append(r.post_data_json) if r.url.endswith("/api/general/stream") else None)
        page.evaluate(PASTE)
        assert _wait(page, "document.querySelectorAll('.cmp-images .cmp-img:not(.pending) img').length === 1", 10000)
        n = page.evaluate("window.__rb.S.chat.length")
        page.locator("#chat-input").fill("Find the paper this figure is from")
        page.locator("#chat-input").press("Enter")
        a = _last_answer(page, n)
        body = sent[-1]
        assert body["web"] is True and len(body["images"]) == 1  # the request carries both
        assert "saw 1 image" in a["content"] and "Web tools: WebSearch, WebFetch" in a["content"], a["content"]
        text = page.locator("#chat").inner_text()
        assert "go along with web search" not in text and "can't go along" not in text
        assert not page.locator("#toasts .toast.error").count()
        b.close()
    assert not errors, errors


@pytest.mark.parametrize("engine", ENGINES)
def test_a_named_figure_goes_along_with_web_search_and_the_footer_says_so(srv, engine):
    with sync_playwright() as pw:
        b, page, errors = _open_general_with_web(pw, engine, srv)
        n = page.evaluate("window.__rb.S.chat.length")
        page.locator("#chat-input").fill("What does Figure 1 of the flow pulsing Hall thrusters paper show? Any newer work?")
        page.locator("#chat-input").press("Enter")
        a = _last_answer(page, n)
        assert "Web tools: WebSearch, WebFetch" in a["content"] and "saw 2 images" in a["content"], a["content"]
        assert a["views"] and a["views"][0]["paper"] == srv.nid
        assert _wait(page, "!!document.querySelector('#chat-log .msg.assistant:last-child .vision-views')", 10000)
        b.close()
    assert not errors, errors
