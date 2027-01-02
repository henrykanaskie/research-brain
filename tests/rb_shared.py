"""What many test files need in the same form: a browser of each engine, a server, a request, a wait. A file takes what it
needs by import, under the name its tests use."""
from __future__ import annotations

import contextlib
import json
import os
import time
import urllib.request
from pathlib import Path

import pytest

from rb_testserver import run_server


def launch(pw, engine):
    """A browser of that engine; the test is skipped where Playwright has none."""
    try:
        return getattr(pw, engine).launch()
    except Exception as e:  # noqa: BLE001
        pytest.skip(f"no {engine} for Playwright: {str(e).splitlines()[0]}")


def watch_errors(page):
    """The errors thrown in the page since it was first asked for them here, also as page.errors."""
    if not hasattr(page, "errors"):
        errors = page.errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
    return page.errors


@contextlib.contextmanager
def engine_page(engine, *, width=1400, height=900, timeout=None, init="", before=None, **options):
    """An empty page in a browser of its own, closed again afterwards. `init` is a script every page there runs first and before(ctx)
    what is done to the browser's context before there is a page; `timeout` is that of its actions, `options` are the context's."""
    from playwright.sync_api import sync_playwright
    with sync_playwright() as pw:
        b = launch(pw, engine)
        ctx = b.new_context(viewport={"width": width, "height": height}, **options)
        if timeout:
            ctx.set_default_timeout(timeout)
        if before:
            before(ctx)
        if init:
            ctx.add_init_script(init)
        page = ctx.new_page()
        page.engine = engine
        watch_errors(page)
        yield page
        b.close()


@contextlib.contextmanager
def app_page(engine, base, ready, within=None, **how):
    """The app in a browser of its own (engine_page), once the expression `ready` is true there: after `within` ms at the
    most, or as long as any wait takes."""
    with engine_page(engine, **how) as page:
        page.goto(base + "/")
        wait_true(page, ready, within) if within else page.wait_for_function(ready)
        yield page


SLIDES_READY = "window.__rb && window.__rb.S && window.RBBlocks && window.RBBlocks.get('slides')"  # for open_app, app_page


def open_app(ctx, base, ready, init=""):
    """The app in a new page of this context (or browser) once `ready` is true there; `init` is a script it runs first."""
    page = ctx.new_page()
    if init:
        page.add_init_script(init)
    watch_errors(page)
    page.goto(base + "/")
    page.wait_for_function(ready)
    return page


def no_repairs(ctx):
    """A figure that fails is never sent to an AI to fix: it shows as not drawn."""
    ctx.route("**/api/blocks/repair", lambda r: r.fulfill(json={"src": ""}))
    ctx.route("**/api/blocks/polish", lambda r: r.fulfill(status=409, json={"detail": "off"}))


def stay_home(ctx, base):
    """Requests to anywhere but the test server are refused, and listed here."""
    outside = []
    ctx.route("**/*", lambda r: r.continue_() if r.request.url.startswith((base, "data:", "blob:"))
              else (outside.append(r.request.url), r.abort()))
    return outside


CSP_WATCH = """
window.__csp = [];
document.addEventListener('securitypolicyviolation', (e) => {
  window.__csp.push(e.violatedDirective + ' ' + (e.blockedURI || '') + ' ' + (e.sourceFile || '') + ':' + e.lineNumber);
});
"""


def show_answer(page, answer, question="q", width=None):
    """The chat, opened if it isn't yet (that many px wide), with this question and its answer in it: nothing is asked."""
    page.evaluate("""([a, q, w]) => { const rb = window.__rb; if (w) document.documentElement.style.setProperty('--chat-w', w + 'px');
      if (document.querySelector('#chat').hidden) rb.openChat();
      rb.S.chat = [{ role: 'user', content: q }, { role: 'assistant', content: a, sources: [], passages: [] }]; rb.renderChat(); }""",
                  [answer, question, width])


def quick_chat(page):
    """The chat opened, asking in Quick mode."""
    page.evaluate("localStorage.setItem('rb.chatMode', JSON.stringify('quick'))")
    page.locator("#btn-chat").click()


@contextlib.contextmanager
def clean_pages(engine, base, ready="", *, width=1400, height=950, timeout=30_000, init="", **options):
    """open(path) gives a page under the app's own content security policy. At the end: no page threw an error, wrote
    one on its console or broke the policy, and none asked anything of the network."""
    ctx = engine.new_context(viewport={"width": width, "height": height}, **options)
    ctx.set_default_timeout(timeout)
    outside, pages = stay_home(ctx, base), []
    ctx.add_init_script(CSP_WATCH + init)

    def open_page(path="/"):
        p = ctx.new_page()
        p.engine, p.problems = engine.name, []
        p.on("pageerror", lambda e: p.problems.append(f"page error: {e}"))
        p.on("console", lambda m: p.problems.append(f"console {m.type}: {m.text}") if m.type == "error" else None)
        p.goto(base + path)
        if ready:
            p.wait_for_function(ready)
        pages.append(p)
        return p
    yield open_page
    try:
        for p in pages:
            assert not p.problems, p.problems
            assert p.evaluate("window.__csp") == [], p.evaluate("window.__csp")
        assert not outside, f"the page tried to reach the network: {outside}"
    finally:
        ctx.close()


@pytest.fixture(scope="module", params=["chromium", "webkit"])
def both_engines(request):
    from playwright.sync_api import sync_playwright
    with sync_playwright() as pw:
        b = launch(pw, request.param)
        b.engine = b.name = request.param
        yield b
        b.close()


@pytest.fixture(scope="module")
def any_chromium():
    """Playwright's own, else one that is installed."""
    from playwright.sync_api import Error, sync_playwright
    with sync_playwright() as pw:
        try:
            b = pw.chromium.launch()
        except Error as e:
            exe = next((p for p in (os.environ.get("RB_E2E_CHROME"), "/usr/bin/google-chrome", "/usr/bin/chromium") if p and Path(p).exists()), None)
            if not exe:
                pytest.skip(f"no browser for Playwright ({str(e).splitlines()[0]})")
            b = pw.chromium.launch(executable_path=exe)
        yield b
        b.close()


@pytest.fixture(scope="module")
def quiet_server(tmp_path_factory):
    with run_server(tmp_path_factory.mktemp("vault"), env={"RB_WATCH": "0", "RB_CITES_ON_IMPORT": "0", "RB_POWERPOINT": "0"}) as s:
        yield {"base": s.base}


@contextlib.contextmanager
def library_server(tmp_path_factory, **env):
    """A server on an empty library of its own, which follows no folder and looks no citations up."""
    with run_server(tmp_path_factory.mktemp("lib") / "vault", env={"RB_WATCH": "0", "RB_CITES_ON_IMPORT": "0", **env}) as s:
        yield s


@pytest.fixture(scope="module")
def own_server(tmp_path_factory):
    with library_server(tmp_path_factory) as s:
        yield s


@pytest.fixture()
def app_client(server):
    from fastapi.testclient import TestClient
    return TestClient(server.app)


@pytest.fixture()
def app_and_client(tmp_path, monkeypatch, data_dir):

    from rb_app import running
    with running(monkeypatch, tmp_path, fake_claude=False, RB_MEMORY_WATCH="0", RB_WATCH="0") as (srv, c):
        yield srv, c


def call(base, method, path, body=None, timeout=30):
    req = urllib.request.Request(base + path, method=method, data=None if body is None else json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.load(r)


def call_server(server, method, path, body=None):
    return call(server["base"], method, path, body)


def send_pdf(base, path, raw: bytes, name="paper.pdf"):
    """A PDF given to the app as a page's form gives it."""
    b = "rbtestform"
    body = (f'--{b}\r\nContent-Disposition: form-data; name="file"; filename="{name}"\r\n'
            "Content-Type: application/pdf\r\n\r\n").encode() + raw + f"\r\n--{b}--\r\n".encode()
    req = urllib.request.Request(base + path, method="POST", data=body, headers={"Content-Type": f"multipart/form-data; boundary={b}"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.load(r)


def wait_until(page, expr, timeout=20000):
    for _ in range(timeout // 100):
        if page.evaluate(expr):
            return True
        page.wait_for_timeout(100)
    return False


def wait_true(page, expr, timeout=30_000):
    """page.wait_for_function by polling page.evaluate: WebKit sometimes refuses its eval under the app's CSP, even with
    bypass_csp (evaluate is not affected)."""
    end = time.monotonic() + timeout / 1000
    while not page.evaluate(f"() => !!({expr})"):
        if time.monotonic() > end:
            raise AssertionError(f"timed out waiting for: {expr}")
        page.wait_for_timeout(100)


def sse_events(text):
    """[(event, its data)] of a stream."""
    out = []
    for frame in text.split("\n\n"):
        ev, data = "message", []
        for line in frame.split("\n"):
            if line.startswith("event:"):
                ev = line[6:].strip()
            elif line.startswith("data:"):
                data.append(line[5:].lstrip())
        if data or ev != "message":
            out.append((ev, json.loads("\n".join(data))))
    return out
