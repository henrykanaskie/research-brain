"""A PDF viewer open in your browser keeps research brain running after the app's window closes.

Closing the Mac or Windows window used to stop the server (POST /api/quit), and a server started by
`research-brain open` stopped by itself a few minutes after its window closed (RB_IDLE_EXIT), while viewer tabs in
the browser still used it: their requests failed ("Failed to fetch"). Now the window's close leaves the server to
the open viewers (app/server.py api_quit, {"window_closed": true}), the idle exit counts them as open windows, and
the server stops as before once the last one has closed. A server that restarts (an update) is found again: the
viewer's live stream reconnects and the tab registers again.

Run:  python -m pytest -q tests/e2e/test_viewer_keeps_server_e2e.py
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

import pytest

pytest.importorskip("playwright.sync_api")
pytest.importorskip("reportlab")
from playwright.sync_api import sync_playwright  # noqa: E402

from rb_testserver import OFFLINE_ENV, ROOT, run_server  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from pdfvision_fixture import make_paper  # noqa: E402

IDLE = 4    # seconds: the server's idle exit (`research-brain open` uses 180)
STALE = 10  # seconds without a hello before a viewer counts as closed (25 in the app; they say hello every 8 s)

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="the idle exit's signal is checked on POSIX")


def _api(base, method, path, body=None, timeout=10):
    req = urllib.request.Request(base + path, method=method, headers={"Content-Type": "application/json"},
                                 data=json.dumps(body).encode() if body is not None else None)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read() or b"null")


def _wait(page, expr, timeout=20000):
    end = time.monotonic() + timeout / 1000
    while time.monotonic() < end:
        if page.evaluate(expr):
            return True
        page.wait_for_timeout(100)
    return False


def _until(fn, timeout):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if fn():
            return True
        time.sleep(0.2)
    return False


def _open_paper(base):
    try:
        # (10 s: a server that isn't running refuses at once; one that is may take seconds on a busy machine, and
        # with 2 s a slow answer read as "not running")
        return _api(base, "GET", "/api/viewers", timeout=10)["papers"]
    except OSError:
        return None


def test_a_viewer_keeps_the_server_after_the_window_closes_and_finds_it_again_after_a_restart(tmp_path):
    import requests
    env = {"RB_WATCH": "0", "RB_CITES_ON_IMPORT": "0", "RB_IDLE_EXIT": str(IDLE), "RB_VIEWER_STALE": str(STALE)}
    with run_server(tmp_path / "vault", env=env) as s:
        nid = _api(s.base, "POST", "/api/notes", {"type": "paper", "title": "Hall thruster study", "abstract": "A test."})["id"]
        pdf = make_paper(tmp_path / "p.pdf")
        assert requests.post(s.base + f"/api/notes/{nid}/pdf", files={"file": ("p.pdf", pdf.read_bytes(), "application/pdf")}, timeout=60).ok
        with sync_playwright() as pw:
            try:
                b = pw.chromium.launch()
            except Exception as e:  # noqa: BLE001
                pytest.skip(f"no chromium for Playwright: {str(e).splitlines()[0]}")
            ctx = b.new_context(service_workers="block")
            v = ctx.new_page()
            errors = []
            v.on("pageerror", lambda e: errors.append(str(e)))
            v.goto(s.base + f"/viewer/{nid}")
            assert _wait(v, "!!document.querySelector('#pages canvas') && window.RBEvents.live", 30000)
            assert _until(lambda: (_open_paper(s.base) or {}).get(nid) == 1, 15)

            # the app's window closes: the server stays for the viewer
            r = _api(s.base, "POST", "/api/quit", {"window_closed": True})
            assert r["stopping"] is False and r["viewers"] == 1
            time.sleep(IDLE + 4)  # past the idle exit
            assert s.proc.poll() is None, "the server stopped with a viewer open"
            # and the viewer keeps working: a highlight made here is saved
            assert v.evaluate(f"fetch('/api/notes/{nid}').then((r) => r.ok)")

            # an update restarts research brain on the same port: the viewer finds it again by itself
            port = s.port
            s.stop()
            full = dict(os.environ, **OFFLINE_ENV, RB_VAULT=str(tmp_path / "vault"), RB_FAKE_CLAUDE="1",
                        RB_EMBEDDER="tfidf", RB_PORT=str(port), RB_UI_RESTORE="0",
                        RB_DATA_DIR=str(tmp_path / "rb-data-vault"), **env)
            log_path = tmp_path / "server2.log"
            log = open(log_path, "w")

            def start():
                return subprocess.Popen([sys.executable, "-m", "uvicorn", "research_brain.server:app", "--host", "127.0.0.1", "--port",
                                         str(port), "--log-level", "warning", "--timeout-graceful-shutdown", "3"],
                                        cwd=str(ROOT), env=full, stdout=log, stderr=subprocess.STDOUT)
            # the old server's port can take a moment to be free again (Linux: "address already in use", and the
            # new server exits at once): start it again until it holds the port, as an updater's relaunch would
            p2 = start()
            deadline = time.monotonic() + 60
            while _open_paper(s.base) is None and time.monotonic() < deadline:
                if p2.poll() is not None:
                    time.sleep(1)
                    p2 = start()
                time.sleep(0.3)
            try:
                assert _open_paper(s.base) is not None, "the server didn't start again:\n" + log_path.read_text(errors="replace")[-3000:]
                # the live stream reconnects (with backoff) and the tab says hello again
                assert _until(lambda: (_open_paper(s.base) or {}).get(nid) == 1, 40), _open_paper(s.base)
                assert _wait(v, "window.RBEvents.live", 10000)

                # the last viewer closes: the server stops by itself, within the idle window
                b.close()
                assert _until(lambda: p2.poll() is not None, STALE + IDLE + 25), "the server kept running with no window"
            finally:
                if p2.poll() is None:
                    p2.kill()
                log.close()
    assert not errors, errors
