"""Shared test setup: the test-server helper is importable from every test directory, and no test can hang
forever. Each test (setup and teardown included) gets RB_TEST_TIMEOUT seconds (default 240) through
pytest-timeout's thread method, which dumps every stack and ends the run; without the plugin a faulthandler
watchdog does the same. Use @pytest.mark.timeout(N) to change one test's limit.
"""
from __future__ import annotations

import atexit
import faulthandler
import os
import shutil
import sys
import tempfile
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))  # tests/rb_testserver.py, also for tests/e2e
# No background open-access PDF downloads after imports (app/acquire.py) unless a test turns them on and
# mocks the downloader; inherited by servers started with rb_testserver.run_server.
os.environ.setdefault("RB_ACQUIRE", "0")
# the app asks the login shell for its PATH (app/programs.py): never this computer's startup files in a test
os.environ.setdefault("RB_SHELL_PATH", "0")
# No background metadata lookups (app/metadata.py: Crossref, arXiv, ...) unless a test turns them on and
# replaces the network (tests/test_metadata.py); also inherited by the test servers.
os.environ.setdefault("RB_METADATA", "0")
# No update checks (app/updates.py) and no AI names for regions in the background (app/server.py), the same way.
os.environ.setdefault("RB_UPDATE_CHECK", "0")
os.environ.setdefault("RB_REGION_AI", "0")
# No AI check of titles and authors after imports (app/details.py) unless a test calls it.
os.environ.setdefault("RB_DETAILS_AUTO", "0")
# Never read or write the real per-user data folder (settings.json, profiles, storage.log) from tests.
if "RB_DATA_DIR" not in os.environ:
    os.environ["RB_DATA_DIR"] = tempfile.mkdtemp(prefix="rb-test-data-")
    atexit.register(shutil.rmtree, os.environ["RB_DATA_DIR"], ignore_errors=True)  # (5,300 of them had gathered in two days)
os.environ.setdefault("RB_LEGACY_VAULT", os.path.join(os.environ["RB_DATA_DIR"], "no-legacy-vault"))
# The stand-in AI and the small embedder, as in CI (.github/workflows/tests.yml): what this computer has set up decides
# nothing. A test of the real choice clears them (rb_app.load_server(fake=False)).
os.environ.setdefault("RB_FAKE_CLAUDE", "1")
os.environ.setdefault("RB_EMBEDDER", "tfidf")
# Never start an AI program the owner has installed and signed in to (app/programs.py): the finder does not look
# for these. A test that needs one names a stand-in by its environment variable, or clears this and sets PATH.
os.environ.setdefault("RB_HIDE_PROGRAMS", "claude,agy,codex,copilot,opencode,qwen,cursor-agent")
# Nor the owner's Ollama, which is found by its address, not as a program: port 1 is closed on every computer. A test
# that needs one starts a stand-in server and names it in settings or in this variable.
os.environ.setdefault("RB_OLLAMA_URL", "http://127.0.0.1:1")
# The work folders of AI runs (app/claude_cli.py) go under the test data folder, not into the owner's cache.
os.environ.setdefault("RB_CLAUDE_WORKDIR", os.path.join(os.path.realpath(os.environ["RB_DATA_DIR"]), "work"))



# ---------------------------------------------------------------- the access token (app/localauth.py)
# Every request from this computer carries the owner's token. Tests are the owner's programs and browsers, so they
# get it the way those do, in one place instead of in a thousand calls:
# - the in-process TestClient reads the token file through app.localauth (as the command line does) and sends the header;
# - urllib requests to a server started with rb_testserver.run_server carry that server's token (rb_testserver.py);
# - a Playwright browser context is signed in to the servers this test process started through the launcher's
#   one-time /enter address, which sets the cookie a real browser gets.
# There is no switch on the server side: a test that wants to be a stranger sets client.rb_no_token = True, clears a
# context's cookies, or sends a request with rb_no_token set.
def _token_for_testclient():
    try:
        from starlette.testclient import TestClient
    except Exception:  # noqa: BLE001
        return
    if getattr(TestClient.send, "_rb_token", False):
        return
    real = TestClient.send

    def send(self, request, *a, **kw):
        mod = sys.modules.get("research_brain.localauth")
        peer = getattr(getattr(self, "_transport", None), "client", ("testclient", 50000))
        if (mod is not None and not getattr(self, "rb_no_token", False) and (peer or ("",))[0] == "testclient"
                and "x-rb-token" not in request.headers):
            try:
                request.headers["X-RB-Token"] = mod.token()
            except OSError:
                pass
        return real(self, request, *a, **kw)

    send._rb_token = True
    TestClient.send = send


def _sign_in_playwright():
    try:
        from playwright.sync_api import Browser, BrowserType
    except Exception:  # noqa: BLE001  (no playwright: the browser tests skip anyway)
        return
    if getattr(Browser.new_context, "_rb_token", False):
        return
    import rb_testserver

    def page_error(err):
        """An error thrown in a page, with where it was thrown, on the test's stderr (shown when the test fails). The
        tests keep the message only, and "The provided value is non-finite" (WebKit, now and then, in four files that
        have nothing in common but the map behind them) says nothing without its place."""
        try:
            e = err.error
            where = err.page.url if err.page else "(no page)"
            print(f"[page error] {where}: {getattr(e, 'name', '')}: {getattr(e, 'message', e)}\n{getattr(e, 'stack', '') or '(no stack)'}",
                  file=sys.stderr, flush=True)
        except Exception:  # noqa: BLE001  never the reason a test fails
            pass

    def sign_in(context):
        try:
            context.on("weberror", page_error)
        except Exception:  # noqa: BLE001  a Playwright without the event
            pass
        for srv in list(rb_testserver.LIVE.values()):
            for _ in range(3 if srv.token else 0):  # (one lost request on a busy machine left the page locked for the whole test)
                try:
                    context.request.get(srv.entry_url(), max_redirects=0, timeout=10_000)
                    if context.cookies(srv.base):
                        break
                except Exception:  # noqa: BLE001  a context that can't reach it (offline, a phone's headers): left as it is
                    pass
        return context

    real_ctx, real_page, real_persist = Browser.new_context, Browser.new_page, BrowserType.launch_persistent_context

    def new_context(self, *a, **kw):
        kw.setdefault("service_workers", "block")  # in WebKit the app's own (static/sw.js) answers fetches before a test's page.route
        return sign_in(real_ctx(self, *a, **kw))

    def new_page(self, *a, **kw):
        page = real_page(self, *a, **kw)
        sign_in(page.context)
        return page

    def launch_persistent_context(self, *a, **kw):
        return sign_in(real_persist(self, *a, **kw))

    new_context._rb_token = True
    Browser.new_context, Browser.new_page = new_context, new_page
    BrowserType.launch_persistent_context = launch_persistent_context


def _no_name_lookup_in_test_servers():
    """The stand-in servers tests start in this process (http.server.HTTPServer: a fake Ollama, a fake update site)
    look up the name of their address (socket.getfqdn) when they are made: 35 s each on GitHub's macOS machines.
    Nothing reads that name. The servers started as programs use tests/web_standin.py for the same reason."""
    import http.server
    import socketserver
    if getattr(http.server.HTTPServer.server_bind, "_rb_no_lookup", False):
        return

    def server_bind(self):
        socketserver.TCPServer.server_bind(self)
        self.server_name, self.server_port = str(self.server_address[0]), self.server_address[1]

    server_bind._rb_no_lookup = True
    http.server.HTTPServer.server_bind = server_bind


_token_for_testclient()
_sign_in_playwright()
_no_name_lookup_in_test_servers()

TIMEOUT = float(os.environ.get("RB_TEST_TIMEOUT", "240"))
try:
    import pytest_timeout  # noqa: F401
    HAVE_PLUGIN = True
except ImportError:  # pragma: no cover
    HAVE_PLUGIN = False


_CONFIG = None


def pytest_configure(config):
    global _CONFIG
    _CONFIG = config
    config.addinivalue_line("markers", "timeout(seconds): per-test time limit (pytest-timeout)")
    config.addinivalue_line("markers", "timing: measures speed; run alone outside shared CI")


@pytest.hookimpl(trylast=True)
def pytest_collection_modifyitems(config, items):
    if not HAVE_PLUGIN or TIMEOUT <= 0 or config.getoption("timeout", None):
        return  # an explicit --timeout on the command line wins
    for item in items:
        if not item.get_closest_marker("timeout"):
            item.add_marker(pytest.mark.timeout(TIMEOUT, method="thread"))


def app_mods() -> dict:
    return {k: v for k, v in sys.modules.items() if k == "research_brain" or k.startswith("research_brain.")}


def restore_app_mods(before: dict) -> None:
    """Put the app's modules back as app_mods() gave them. A module is also an attribute of its package, and `from
    research_brain import agents` reads that one: left there, a discarded module came back without its adapters."""
    def attrs(mods):
        return [(mods.get(k.rpartition(".")[0]), k.rpartition(".")[2], m) for k, m in mods.items() if "." in k]
    for package, name, mod in attrs(app_mods()):
        if getattr(package, name, None) is mod:
            delattr(package, name)
    for k in app_mods():
        del sys.modules[k]
    sys.modules.update(before)
    for package, name, mod in attrs(before):
        if package is not None:
            setattr(package, name, mod)


@pytest.fixture(scope="module", autouse=True)
def _app_modules_restored():
    """Some test files import a fresh app (they purge app.* from sys.modules to read new settings). Put the app
    modules back as they were after each file, so a later file in the same process (tests run in parallel
    workers in any order) keeps the modules it imported: an emptied registry of AI adapters made the adapter
    tests fail only when they ran after such a file."""
    before = app_mods()
    yield
    last = sys.modules.get("research_brain.server")
    if last is not None and last is not before.get("research_brain.server"):
        import rb_app
        rb_app.close_app(last)  # the file's last server: its background threads end with the file (tests/rb_app.py)
    restore_app_mods(before)


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_protocol(item, nextitem):
    if HAVE_PLUGIN or TIMEOUT <= 0:
        yield
        return
    faulthandler.dump_traceback_later(TIMEOUT, exit=True)  # pragma: no cover
    try:
        yield
    finally:
        faulthandler.cancel_dump_traceback_later()
