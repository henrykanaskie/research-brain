"""Browser test fixtures shared by the Playwright tests in this folder (test_e2e.py, test_shortcuts.py,
test_csp_e2e.py): a real server (fake Claude, TF-IDF embeddings, temp vault), a Chromium, and a fresh
browser context per test that blocks every request not made to the test server.

A test file that defines its own `server` or `browser` fixture uses that one instead. Each test file gets its
own server (module scope), so a file's tests share one library and clean it with clear_vault (test_e2e.py)
where they need it empty.
"""
from __future__ import annotations

import os
from pathlib import Path

import pytest

from rb_testserver import run_server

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
    c.close()
    assert not external, f"the app tried to reach the network: {external}"


# ---------------------------------------------------------------- WebKit and the app's CSP
# Playwright's wait_for_function evaluates its string with eval. The app's CSP refuses eval, and bypass_csp only
# lifts that reliably in Chromium: in WebKit it is sometimes refused anyway (after a reload, say), which made WebKit
# tests fail at random. When that happens, wait the same way by polling page.evaluate, which the CSP doesn't affect.
def _patch_wait_for_function():
    try:
        from playwright.sync_api import Error as PwError, Page
    except Exception:  # noqa: BLE001  (no playwright: the browser tests skip anyway)
        return
    if getattr(Page.wait_for_function, "_rb_polling", False):
        return
    real = Page.wait_for_function

    def wait_for_function(self, expression, *, arg=None, timeout=None, polling=None):
        try:
            return real(self, expression, arg=arg, timeout=timeout, polling=polling)
        except PwError as e:
            if "unsafe-eval" not in str(e):
                raise
        import time
        expr = expression.strip()
        fn = expr if expr.startswith(("(", "function", "async")) and "=>" in expr or expr.startswith("function") else f"() => ({expr})"
        end = time.monotonic() + (timeout if timeout is not None else 30_000) / 1000
        while True:
            value = self.evaluate(fn, arg) if arg is not None else self.evaluate(fn)
            if value:
                return value
            if time.monotonic() > end:
                raise TimeoutError(f"wait_for_function (polled after WebKit refused eval) timed out: {expr[:120]}")
            self.wait_for_timeout(100)

    wait_for_function._rb_polling = True
    Page.wait_for_function = wait_for_function


_patch_wait_for_function()
