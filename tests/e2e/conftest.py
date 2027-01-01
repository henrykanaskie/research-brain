"""Browser test fixtures shared by the Playwright tests in this folder (test_e2e.py, test_shortcuts.py,
test_csp_e2e.py): a real server (fake Claude, TF-IDF embeddings, temp vault), a Chromium, and a fresh
browser context per test that blocks every request not made to the test server.

A test file that defines its own `server` or `browser` fixture uses that one instead. Each test file gets its
own server (module scope), so a file's tests share one library and clean it with clear_vault (test_e2e.py)
where they need it empty.
"""
from __future__ import annotations

import os
import time
from pathlib import Path

import pytest

from rb_testserver import LIVE, run_server

TIMEOUT = 15_000  # ms, the default wait for every Playwright action (test_e2e.TIMEOUT is the same)
if os.environ.get("PYTEST_XDIST_WORKER"):
    # tests running in parallel (scripts/run_tests.py): every page loads and draws more slowly, so the waits are
    # longer; they still end the moment the condition holds. The default for expect() is 5 s otherwise.
    TIMEOUT = 30_000
    try:
        from playwright.sync_api import expect as _expect
        _expect.set_options(timeout=15_000)
    except ImportError:  # pragma: no cover
        pass


def _saved_before_it_closes():
    """A browser closes once its conversations are saved: one on its way was written after the next test had begun on an
    empty one (_an_empty_conversation). A test that holds a save back waits three seconds for it at its end."""
    try:
        from playwright.sync_api import Browser, BrowserContext
    except ImportError:  # pragma: no cover
        return
    new, close, saves = Browser.new_context, BrowserContext.close, {}

    def new_context(self, *a, **kw):
        ctx = new(self, *a, **kw)
        going = saves[id(ctx)] = set()
        ctx.on("request", lambda r: going.add(r) if r.method != "GET" and "/api/chats/" in r.url else None)
        for done in ("requestfinished", "requestfailed"):
            ctx.on(done, lambda r: going.discard(r))
        return ctx

    def close_context(self, *a, **kw):
        going, until = saves.pop(id(self), ()), time.monotonic() + 3
        try:
            while going and self.pages and time.monotonic() < until:
                self.pages[0].wait_for_timeout(50)
        except Exception:  # noqa: BLE001  (the page is gone: nothing to wait for)
            pass
        return close(self, *a, **kw)
    Browser.new_context, BrowserContext.close = new_context, close_context


_saved_before_it_closes()


@pytest.fixture(autouse=True)
def _an_empty_conversation():
    """The tests of a file share a server, and what one asked is kept with the library: to the next one that is another
    window's conversation, which the app joins to its own and never writes over (app/chats.py merge)."""
    for srv in [s for s in LIVE.values() if s.vault]:
        for f in (Path(srv.vault) / "state" / "chats").glob("*.json"):
            f.unlink(missing_ok=True)


@pytest.fixture(scope="module")
def server(tmp_path_factory):
    vault = tmp_path_factory.mktemp("vault")
    with run_server(vault, log_path=vault.parent / "server.log") as srv:
        yield {"base": srv.base, "vault": vault}


def _chrome():
    for p in (os.environ.get("RB_E2E_CHROME"), "/usr/bin/google-chrome", "/usr/bin/chromium",
              "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"):
        if p and Path(p).exists():
            return p
    return None


@pytest.fixture(scope="module")
def browser():
    pw_api = pytest.importorskip("playwright.sync_api", reason="playwright is not installed")
    with pw_api.sync_playwright() as pw:
        kw = {"headless": not os.environ.get("RB_E2E_HEADED")}
        try:
            b = pw.chromium.launch(**kw)  # Playwright's own Chromium (CI)
        except pw_api.Error as e1:
            exe = _chrome()
            if not exe:
                pytest.skip(f"no browser for Playwright: run `python -m playwright install chromium` ({str(e1).splitlines()[0]})")
            b = pw.chromium.launch(executable_path=exe, **kw)
        yield b
        b.close()


@pytest.fixture()
def ctx(browser, server):
    # bypass_csp: Playwright evaluates wait_for_function("...") strings with eval, which the app's CSP
    # forbids. tests/e2e/test_csp_e2e.py checks the app itself without the bypass.
    c = browser.new_context(viewport={"width": 1400, "height": 900}, bypass_csp=True)
    c.set_default_timeout(TIMEOUT)
    external = []

    def route(r):
        url = r.request.url
        if url.startswith(server["base"]) or url.startswith(("data:", "blob:")):
            r.continue_()
        else:
            external.append(url)
            r.abort()
    c.route("**/*", route)
    c.external = external
    yield c
    c.unroute_all(behavior="ignoreErrors")  # (a request on its way as the page closes is let go by both, which is no fault of the app)
    c.close()
    assert not external, f"the app tried to reach the network: {external}"


# ---------------------------------------------------------------- waiting for something in the page
# Two things Playwright's wait_for_function does not do by itself, put right here for every test in this folder:
#
# A promise is not waited for. A check that asks the server ("fetch('/api/x').then((d) => d.done)") hands back a
# promise, and Playwright takes the promise itself as "true": it asks once and goes on whatever the answer, even
# false (measured in Chromium and WebKit: "() => Promise.resolve(false)" returns at once). Eighteen waits in this
# folder were written that way, so each of those tests went on before the server had what it waited for, and
# failed now and then on a slow build machine. A wait whose answer comes back false is asked again until it is
# true or the time is up.
#
# Its string is evaluated with eval. The app's CSP refuses eval, and bypass_csp only lifts that reliably in
# Chromium: in WebKit it is sometimes refused anyway (after a reload, say), which made WebKit tests fail at random.
# When that happens, wait the same way by polling page.evaluate, which the CSP doesn't affect.
def _patch_wait_for_function():
    try:
        from playwright.sync_api import Error as PwError, Page
    except Exception:  # noqa: BLE001  (no playwright: the browser tests skip anyway)
        return
    if getattr(Page.wait_for_function, "_rb_polling", False):
        return
    real = Page.wait_for_function

    def wait_for_function(self, expression, *, arg=None, timeout=None, polling=None):
        import time
        total = (timeout if timeout is not None else TIMEOUT) / 1000
        end = time.monotonic() + total
        expr = expression.strip()
        fn = expr if expr.startswith(("(", "function", "async")) and "=>" in expr or expr.startswith("function") else f"() => ({expr})"
        polled = False  # WebKit refused eval: asked with page.evaluate from here on
        while True:
            left = max(1.0, (end - time.monotonic()) * 1000)
            if not polled:
                try:
                    handle = real(self, expression, arg=arg, timeout=left, polling=polling)
                    # true or false as the page sees it (a function or an element is true, and has no plain value)
                    if handle.evaluate("(v) => !!v"):
                        return handle
                except PwError as e:
                    if "unsafe-eval" not in str(e):
                        raise
                    polled = True
                    continue
            else:
                value = self.evaluate(fn, arg) if arg is not None else self.evaluate(fn)
                if value:
                    return value
            if time.monotonic() > end:
                raise TimeoutError(f"wait_for_function: not true after {total:.0f} s: {expr[:160]}")
            self.wait_for_timeout(100)

    wait_for_function._rb_polling = True
    Page.wait_for_function = wait_for_function


_patch_wait_for_function()
