"""Run Python in an answer (static/runcode.js, static/runcode/, app/pyrun.py), in Chromium and WebKit (the engine of
the Mac window): Run shows on finished Python blocks only; a run prints, draws matplotlib figures and shows a pandas
table under the block; the sandbox can't reach the app's API; Stop ends a run at once and the next run still
works; a failing run offers "Ask the AI to fix it", which sends the code and the error to the chat; and the app's
page has no CSP violations through all of it.

The real runs need Pyodide's files: the test server downloads them once (about 13 MB plus the packages) into a
cache kept between runs (RB_TEST_PYODIDE_DIR, default ~/.cache/research_brain_tests/pyodide). Without a connection
to the Pyodide CDN those tests are skipped; the button test still runs.

Run:  python -m pytest -q tests/e2e/test_runcode_e2e.py
"""
from __future__ import annotations

import json
import os
import urllib.request
from pathlib import Path

import pytest

pytest.importorskip("playwright.sync_api")
from playwright.sync_api import expect, sync_playwright  # noqa: E402

from rb_testserver import run_server  # noqa: E402

CACHE = Path(os.environ.get("RB_TEST_PYODIDE_DIR") or Path.home() / ".cache" / "research_brain_tests" / "pyodide")
WATCH = """
window.__csp = [];
document.addEventListener('securitypolicyviolation', (e) => {
  window.__csp.push(e.violatedDirective + ' ' + (e.blockedURI || '') + ' ' + (e.sourceFile || '') + ':' + e.lineNumber);
});
"""
CODE = """import numpy as np
import pandas as pd
import matplotlib.pyplot as plt
x = np.linspace(0, 1, 11)
print("total", round(float(x.sum()), 2))
plt.plot(x, x ** 2); plt.title("square"); plt.show()
pd.DataFrame({"a": [1, 2, 3], "b": [4.5, 5.5, 6.5]})"""
BAD = "def f():\n    return 1 / 0\nf()"
API = """from js import fetch
try:
    r = await fetch('/api/notes')
    print('REACHED', r.status)
except Exception as e:
    print('BLOCKED')"""
# every way a worker has to send something, and what Python has of its own; U is a web server on this computer
OUT = """import js
from pyodide.code import run_js
U = 'http://127.0.0.1:%d/'
WAYS = {
 'fetch': "fetch(U + 'fetch', { mode: 'no-cors' })", 'keepalive': "fetch(U + 'keepalive', { mode: 'no-cors', method: 'POST', body: 'x', keepalive: true })",
 'xhr': "new Promise((ok, no) => { const x = new XMLHttpRequest(); x.open('GET', U + 'xhr'); x.onload = ok; x.onerror = no; x.send(); })",
 'socket': "new Promise((ok, no) => { const w = new WebSocket(U.replace('http', 'ws') + 'socket'); w.onopen = ok; w.onerror = no; })",
 'events': "new Promise((ok, no) => { const e = new EventSource(U + 'events'); e.onopen = ok; e.onerror = no; })",
 'script': "importScripts(U + 'script')", 'module': "import(U + 'module')", 'font': "new FontFace('f', 'url(' + U + 'font)').load()",
 'worker': "new Promise((ok) => { new Worker(URL.createObjectURL(new Blob(['fetch(\\"' + U + 'worker\\", { mode: \\"no-cors\\" })']))); setTimeout(ok, 1500); }).then(() => { throw 1; })",
 'api': "fetch(self.location.origin + '/api/status')", 'webrtc': "new RTCPeerConnection()", 'files': "navigator.storage.getDirectory()",
 'indexed': "new Promise((ok, no) => { const r = indexedDB.open('x'); r.onsuccess = ok; r.onerror = no; })", 'caches': "caches.open('x')",
}
js.globalThis.U = U
for name, code in WAYS.items():
    try:
        await run_js('(async () => { return await (' + code + '); })()')
        print('OUT ' + name)
    except BaseException:
        pass
import socket, urllib.request
for name, call in (('urllib', lambda: urllib.request.urlopen(U + 'urllib', timeout=3)), ('connect', lambda: socket.create_connection(('127.0.0.1', %d), 3).sendall(b'GET /connect HTTP/1.0'))):
    try:
        call()
        print('OUT ' + name)
    except BaseException:
        pass
try:
    from pyodide.http import open_url
    open_url(U + 'open_url')
    print('OUT open_url')
except BaseException:
    pass
print('tried', len(WAYS) + 3)"""
LOOP = "while True:\n    pass"


def _cdn_ok() -> bool:
    try:
        from research_brain import pyrun
        urllib.request.urlopen(urllib.request.Request(pyrun.BASE + "pyodide-lock.json", method="HEAD"), timeout=8).close()
        return True
    except Exception:
        return False


@pytest.fixture(scope="module")
def srv(tmp_path_factory):
    vault = tmp_path_factory.mktemp("runcode") / "vault"
    CACHE.mkdir(parents=True, exist_ok=True)
    # online: the server fetches Pyodide's files (the browser itself only ever talks to the test server)
    with run_server(vault, env={"RB_WATCH": "0", "RB_PYODIDE_DIR": str(CACHE)}, offline=False) as s:
        req = urllib.request.Request(s.base + "/api/notes", method="POST", headers={"Content-Type": "application/json"},
                                     data=json.dumps({"type": "note", "title": "Hall thrusters", "body": "Breathing mode."}).encode())
        urllib.request.urlopen(req, timeout=30).close()  # the chat answers from the library: it needs something in it
        yield s


@pytest.fixture(scope="module", params=["chromium", "webkit"])
def engine(request):
    with sync_playwright() as pw:
        try:
            b = getattr(pw, request.param).launch()
        except Exception as e:  # noqa: BLE001
            pytest.skip(f"no {request.param} for Playwright: {str(e).splitlines()[0]}")
        yield b
        b.close()


@pytest.fixture()
def chat(engine, srv):
    """The app with the chat open, under its real CSP; every request off the test server is blocked and recorded,
    and console errors from the app's own page (not the sandbox frame) fail the test."""
    ctx = engine.new_context(viewport={"width": 1300, "height": 850})
    ctx.set_default_timeout(20_000)
    ctx.add_init_script(WATCH)
    outside = []
    ctx.route("**/*", lambda r: r.continue_() if r.request.url.startswith((srv.base, "data:", "blob:"))
              else (outside.append(r.request.url), r.abort()))
    page = ctx.new_page()
    problems = []
    page.on("pageerror", lambda e: problems.append(f"page error: {e}"))

    def console(m):
        url = (m.location or {}).get("url", "")
        if m.type == "error" and "/api/pyodide/" not in url and url.startswith(srv.base):
            problems.append(f"console error: {m.text}")
    page.on("console", console)
    page.goto(srv.base + "/")
    page.wait_for_function("window.__rb && window.__rb.S && window.RBRunCode")
    page.locator("#btn-chat").click()
    expect(page.locator("#chat")).to_be_visible()
    # start from an empty conversation (the server keeps the last one, and an earlier test's would come back)
    page.wait_for_load_state("networkidle", timeout=60_000)  # a busy machine (tests in parallel) loads slowly
    page.evaluate("() => { window.__rb.S.chat.length = 0; window.__rb.renderChat(); }")
    yield page
    try:
        assert not problems, problems
        assert page.evaluate("window.__csp") == [], page.evaluate("window.__csp")
        assert not outside, f"the page tried to reach the network: {outside}"
    finally:
        if page.evaluate("window.RBRunCode.isRunning()"):
            page.evaluate("window.RBRunCode.stop()")
        ctx.close()


def _answer(page, *blocks: str, lang: str = "python"):
    md = "\n\n".join(f"```{lang}\n{b}\n```" for b in blocks)
    page.evaluate("(a) => { const S = window.__rb.S; S.chat.push({role:'user', content:'code please'}, {role:'assistant', content:a});"
                  " window.__rb.renderChat(); }", md)


def _out(page, i):
    return page.locator("#chat-log .rc-out").nth(i)


def _wait_done(page, n):
    page.wait_for_function(f"() => document.querySelectorAll('#chat-log .rc-time').length >= {n}", timeout=240_000)


def test_run_shows_on_finished_python_blocks_only(chat):
    page = chat
    page.evaluate("""() => { const S = window.__rb.S; S.chat.push({role:'user', content:'q'},
      {role:'assistant', content: '```python\\nprint(1)\\n```\\n\\n```py\\nprint(2)\\n```\\n\\n```bash\\necho 3\\n```\\n\\n```\\nplain\\n```'});
      window.__rb.renderChat(); }""")
    expect(page.locator("#chat-log .code-run")).to_have_count(2)
    heads = page.locator("#chat-log .code-block .code-head")
    expect(heads.nth(0).locator(".code-run")).to_have_text("Run")
    expect(heads.nth(2).locator(".code-run")).to_have_count(0)  # bash
    # an answer still being written has no Run (half the code would run)
    page.evaluate("""() => { const S = window.__rb.S; S.chatBusy = true; S.chat.push({role:'user', content:'q2'}, {role:'assistant', pending: true, live: '```python\\nprint(3)\\n```'});
      window.__rb.renderChat(); }""")
    page.wait_for_timeout(200)
    assert page.evaluate("document.querySelectorAll('#chat-log .chat-live .code-run').length") == 0
    page.evaluate("() => { window.__rb.S.chat.pop(); window.__rb.S.chatBusy = false; window.__rb.renderChat(); }")


needs_pyodide = pytest.mark.skipif(not _cdn_ok(), reason="no connection to the Pyodide CDN to fetch Python's files")


@needs_pyodide
def test_runs_numpy_matplotlib_pandas_in_a_sealed_sandbox(chat):
    page = chat
    _answer(page, CODE, API)
    page.locator("#chat-log .code-run").nth(0).click()
    _wait_done(page, 1)
    out = _out(page, 0)
    expect(out).to_contain_text("total 5.5")
    expect(out.locator("img")).to_have_count(1)
    assert out.locator("img").evaluate("(i) => i.naturalWidth") > 100  # a real figure
    expect(out.locator("table td").first).to_have_text("1")
    expect(out).to_contain_text("Ran in")
    # the sandbox can't call the app's API
    page.locator("#chat-log .code-run").nth(1).click()
    _wait_done(page, 2)
    expect(_out(page, 1)).to_contain_text("BLOCKED")
    expect(_out(page, 1)).not_to_contain_text("REACHED")


@needs_pyodide
def test_python_sends_nothing_and_keeps_nothing(chat):
    """Python here can call the browser (`import js`): all it has for sending something is refused, and so is keeping it."""
    import http.server
    import threading
    asked = []

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            asked.append(self.path)
            self.send_response(200)
            self.end_headers()
        do_POST = do_GET  # noqa: N815

        def log_message(self, *a):
            pass
    web = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=web.serve_forever, daemon=True).start()
    try:
        port = web.server_address[1]
        urllib.request.urlopen(f"http://127.0.0.1:{port}/it-listens", timeout=5).close()
        _answer(chat, OUT % (port, port))
        chat.locator("#chat-log .code-run").first.click()
        _wait_done(chat, 1)
        expect(_out(chat, 0)).to_contain_text("tried 17")
        assert "OUT" not in _out(chat, 0).inner_text() and asked == ["/it-listens"], (asked, _out(chat, 0).inner_text())
    finally:
        web.shutdown()
        web.server_close()


@needs_pyodide
def test_stop_ends_a_run_and_the_next_run_works(chat):
    page = chat
    _answer(page, LOOP, "print('after stop')")
    run = page.locator("#chat-log .code-run").nth(0)
    run.click()
    page.wait_for_function("() => (document.querySelector('#chat-log .rc-status') || {}).textContent === 'Running'", timeout=240_000)
    expect(run).to_have_text("Stop")
    run.click()
    expect(_out(page, 0)).to_contain_text("Stopped")
    expect(run).to_have_text("Run")
    assert page.evaluate("window.RBRunCode.isRunning()") is False
    page.locator("#chat-log .code-run").nth(1).click()
    _wait_done(page, 2)
    expect(_out(page, 1)).to_contain_text("after stop")


@needs_pyodide
def test_the_time_limit_counts_the_code_not_getting_python_ready(chat):
    """Starting Python and loading the libraries a block imports was counted against the run's limit: on a slow
    computer (and once in the Linux WebKit build) code that imports SciPy was "stopped: it ran longer than 120 s"
    before its first line. Here getting ready takes longer than the limit and the code still runs; code that
    itself runs too long is stopped with the limit named."""
    import time
    page = chat
    _answer(page, "print('ran after a slow start')", LOOP)
    page.evaluate("window.RBRunCode.stop()")          # (a new sandbox for this run: Python starts again)
    page.route("**/api/pyodide/**", lambda r: (time.sleep(0.4), r.continue_()))
    page.evaluate("window.__lim = window.RBRunCode.limits.run; window.RBRunCode.limits.run = 1000")
    try:
        t0 = time.monotonic()
        page.locator("#chat-log .code-run").nth(0).click()
        _wait_done(page, 1)
        assert time.monotonic() - t0 > 1.0            # getting ready took longer than the limit
        expect(_out(page, 0)).to_contain_text("ran after a slow start")
        page.locator("#chat-log .code-run").nth(1).click()
        expect(_out(page, 1)).to_contain_text("Stopped: it ran longer than 1 s.", timeout=60_000)
    finally:
        page.unroute("**/api/pyodide/**")
        page.evaluate("window.RBRunCode.limits.run = window.__lim")


@needs_pyodide
def test_a_failing_run_can_be_sent_to_the_ai_to_fix(chat):
    page = chat
    page.evaluate("localStorage.setItem('rb.chatMode', JSON.stringify('quick'))")
    _answer(page, BAD)
    page.locator("#chat-log .code-run").nth(0).click()
    _wait_done(page, 1)
    out = _out(page, 0)
    expect(out).to_contain_text("ZeroDivisionError: division by zero")
    expect(out).to_contain_text('File "<code>", line 2')
    assert "_pyodide" not in out.inner_text()  # only the code's own lines
    fix = out.get_by_role("button", name="Ask the AI to fix it")
    expect(fix).to_be_visible()
    fix.click()
    page.wait_for_function("() => window.__rb.S.chat.some((m) => m.role === 'user' && /ZeroDivisionError/.test(m.content || ''))")
    asked = page.evaluate("[...window.__rb.S.chat].reverse().find((m) => m.role === 'user').content")
    assert "return 1 / 0" in asked and "please fix it" in asked.lower()
    page.wait_for_function("() => !window.__rb.S.chatBusy", timeout=30_000)


WARNS = """import warnings
warnings.warn("this API is deprecated", DeprecationWarning)
warnings.warn("this API is deprecated", DeprecationWarning)
print("result 42")"""
SYNTAX = """x = 1
y = (x +
print(y"""


@needs_pyodide
def test_library_warnings_are_folded_away_and_syntax_errors_point_at_the_line(chat):
    """Deprecation warnings don't bury the output (counted, shown on request), and a syntax error is the line with
    a caret, not a page of Pyodide internals."""
    page = chat
    _answer(page, WARNS, SYNTAX)
    page.locator("#chat-log .code-run").nth(0).click()
    _wait_done(page, 1)
    out = _out(page, 0)
    expect(out).to_contain_text("result 42")
    btn = out.locator(".rc-warn-btn")
    expect(btn).to_have_text("Show warnings (1)")  # the same warning twice is one line
    assert "DeprecationWarning" not in out.locator("pre:visible").all_inner_texts().__str__()
    btn.click()
    expect(out.locator(".rc-warn")).to_contain_text("DeprecationWarning: this API is deprecated")
    page.locator("#chat-log .code-run").nth(1).click()
    _wait_done(page, 2)
    err = _out(page, 1).inner_text()
    assert "SyntaxError" in err and 'File "<code>"' in err and "^" in err, err
    assert "_pyodide" not in err and "eval_code" not in err, err


LIB_ERROR = """import numpy as np
from scipy.optimize import curve_fit
def model(t, a, tau):
    return a * np.exp(-t / tau)
t = np.linspace(0, 5, 4)
curve_fit(model, t, np.ones(4) * np.nan)"""


@needs_pyodide
def test_an_error_inside_a_library_shows_your_lines_first_and_folds_the_rest(chat):
    """A failure deep inside SciPy listed every library frame; now your own lines come first with only the library
    line it failed in, and the whole traceback is one click away (and is what goes to the AI to fix)."""
    page = chat
    _answer(page, LIB_ERROR)
    page.locator("#chat-log .code-run").nth(0).click()
    _wait_done(page, 1)
    out = _out(page, 0)
    short = out.locator("pre.rc-error").first.inner_text()
    assert "Traceback (your code first)" in short and 'File "<code>", line 6' in short, short
    # the line itself, not only its number
    assert "curve_fit(model, t, np.ones(4) * np.nan)" in short, short
    assert short.count('File "') <= 3, short  # your line and the library line it failed in, not the whole stack
    assert "more lines inside the libraries" in short, short
    assert "ValueError" in short or "Error" in short.splitlines()[-1], short
    full = out.locator("details.rc-full")
    expect(full.locator("summary")).to_have_text("Show full traceback")
    full.locator("summary").click()
    assert full.locator("pre").inner_text().count('File "') > short.count('File "')
