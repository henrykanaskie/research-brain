"""Shared test setup: the test-server helper is importable from every test directory, and no test can hang
forever. Each test (setup and teardown included) gets RB_TEST_TIMEOUT seconds (default 240) through
pytest-timeout's thread method, which dumps every stack and ends the run; without the plugin a faulthandler
watchdog does the same. Use @pytest.mark.timeout(N) to change one test's limit.
"""
from __future__ import annotations

import faulthandler
import os
import sys
import tempfile
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))  # tests/rb_testserver.py, also for tests/e2e
import suite_order  # noqa: E402
# No background open-access PDF downloads after imports (app/acquire.py) unless a test turns them on and
# mocks the downloader; inherited by servers started with rb_testserver.run_server.
os.environ.setdefault("RB_ACQUIRE", "0")
# No background metadata lookups (app/metadata.py: Crossref, arXiv, ...) unless a test turns them on and
# replaces the network (tests/test_metadata.py); also inherited by the test servers.
os.environ.setdefault("RB_METADATA", "0")
# No AI check of titles and authors after imports (app/details.py) unless a test calls it.
os.environ.setdefault("RB_DETAILS_AUTO", "0")
# Never read or write the real per-user data folder (settings.json, profiles, storage.log) from tests.
os.environ.setdefault("RB_DATA_DIR", tempfile.mkdtemp(prefix="rb-test-data-"))
os.environ.setdefault("RB_LEGACY_VAULT", os.path.join(os.environ["RB_DATA_DIR"], "no-legacy-vault"))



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
        mod = sys.modules.get("app.localauth")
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
            try:
                if srv.token:
                    context.request.get(srv.entry_url(), max_redirects=0, timeout=10_000)
            except Exception:  # noqa: BLE001  a context that can't reach it (offline, a phone's headers): left as it is
                pass
        return context

    real_ctx, real_page, real_persist = Browser.new_context, Browser.new_page, BrowserType.launch_persistent_context

    def new_context(self, *a, **kw):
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
    config.addinivalue_line("markers", "timing: measures speed; scripts/run_tests.py runs these alone, after the "
                                       "parallel tests, so a busy machine doesn't fail them")
    # The order of a full run (tests/suite_order.py): the files that failed most in the latest runs, then the
    # last tenth of the files, then the rest. Under xdist the
    # controller must then keep the order the workers collected instead of starting the largest files first.
    config._rb_rotate = suite_order.is_full_run(list(config.args), Path(config.rootpath))
    reorders = getattr(config.option, "loadscopereorder", False)
    if hasattr(config, "workerinput"):  # an xdist worker: its own dist option was reset to "no"
        argv = " ".join(map(str, config.workerinput.get("mainargv", [])))
        config._rb_largest_first = reorders and ("loadfile" in argv or "loadscope" in argv)
    else:
        config._rb_largest_first = False
        if config._rb_rotate and reorders and config.getoption("dist", "no") in ("loadfile", "loadscope"):
            config.option.loadscopereorder = False


def _say_order(config, ids: list[str]) -> None:
    """One line at the start of a full run: the job and platform the order was made for, and its first files."""
    out = config.pluginmanager.get_plugin("terminalreporter")
    if out is not None and not getattr(config, "_rb_order_said", False):
        config._rb_order_said = True
        out.write_line(f"Order of this run (tests/suite_order.py; job {suite_order.job_here() or '-'}, platform "
                       f"{suite_order.platform_here()}): first " + ", ".join(suite_order.first_files(ids, range(len(ids)), 5)))


@pytest.hookimpl(optionalhook=True)
def pytest_xdist_node_collection_finished(node, ids):
    """Under xdist the workers order the tests (below) and the controller starts them in that order: said once."""
    if getattr(_CONFIG, "_rb_rotate", False) and ids:
        _say_order(_CONFIG, list(ids))


@pytest.hookimpl(trylast=True)  # after -m, -k and --deselect, so the tenth is of the tests that run
def pytest_collection_modifyitems(config, items):
    if getattr(config, "_rb_rotate", False) and items:
        ids = [it.nodeid for it in items]
        order = suite_order.run_order(ids, config._rb_largest_first, suite_order.load_history())
        items[:] = [items[i] for i in order]
        if not hasattr(config, "workerinput"):  # a worker's output is not shown: xdist's controller says it below
            _say_order(config, [ids[i] for i in order])
    if not HAVE_PLUGIN or TIMEOUT <= 0 or config.getoption("timeout", None):
        return  # an explicit --timeout on the command line wins
    for item in items:
        if not item.get_closest_marker("timeout"):
            item.add_marker(pytest.mark.timeout(TIMEOUT, method="thread"))


def _record(report):
    """With RB_RESULTS_FILE set (scripts/run_tests.py sets it), each failure, with its full report, and each passed
    test is added to that file as a line of JSON: the run's own record of what failed, for running a browser test
    again at the end of a CI job and for saying its first failure in the job's summary."""
    path = os.environ.get("RB_RESULTS_FILE")
    if not path or not (report.failed or (report.passed and report.when == "call")):
        return
    try:
        import json
        line = {"nodeid": report.nodeid, "when": report.when, "outcome": report.outcome}
        if report.failed:
            line["longrepr"] = str(getattr(report, "longreprtext", ""))[-60000:]
        with open(path, "a", encoding="utf-8") as f:
            f.write(json.dumps(line) + "\n")
    except Exception:  # noqa: BLE001  without the record a failure is simply not run again: the job stays red
        pass


def pytest_runtest_logreport(report):
    """A failure is said when it happens, with its test and the first line of the error, not only in the report at the
    end of the run (36 minutes later on CI, where -q shows an F among the dots until then). On GitHub it is also an
    annotation, which the run's page shows while the job is still running. The run goes on as before."""
    if _CONFIG is None or hasattr(_CONFIG, "workerinput"):
        return  # under xdist the controller gets every worker's reports: said once, there
    _record(report)
    if not report.failed:
        return
    try:
        line = suite_order.failure_line(report.nodeid, report.when, getattr(report, "longreprtext", ""))
        out = _CONFIG.pluginmanager.get_plugin("terminalreporter")
        if out is not None:
            out.write("\n")  # off the row of dots
            out.write_line(line, red=True)
            if os.environ.get("GITHUB_ACTIONS") == "true":
                out.write_line(suite_order.github_error(line))
    except Exception:  # noqa: BLE001  saying it early is a convenience: the report at the end is what counts
        pass


@pytest.fixture(scope="module", autouse=True)
def _app_modules_restored():
    """Some test files import a fresh app (they purge app.* from sys.modules to read new settings). Put the app
    modules back as they were after each file, so a later file in the same process (tests run in parallel
    workers in any order) keeps the modules it imported: an emptied registry of AI adapters made the adapter
    tests fail only when they ran after such a file."""
    def app_mods():
        return {k: v for k, v in sys.modules.items() if k == "app" or k.startswith("app.")}
    before = app_mods()
    yield
    last = sys.modules.get("app.server")
    if last is not None and last is not before.get("app.server"):
        import rb_app
        rb_app.close_app(last)  # the file's last server: its background threads end with the file (tests/rb_app.py)
    for k in app_mods():
        if k not in before:
            del sys.modules[k]
    sys.modules.update(before)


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
