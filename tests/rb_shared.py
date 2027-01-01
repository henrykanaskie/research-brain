"""What many test files need in the same form: a browser of each engine, a server, a request, a wait. A file takes what it
needs by import, under the name its tests use."""
from __future__ import annotations

import json
import os
import urllib.request
from pathlib import Path

import pytest

from rb_testserver import run_server


@pytest.fixture(scope="module", params=["chromium", "webkit"])
def both_engines(request):
    from playwright.sync_api import sync_playwright
    with sync_playwright() as pw:
        try:
            b = getattr(pw, request.param).launch()
        except Exception as e:  # noqa: BLE001
            pytest.skip(f"no {request.param} for Playwright: {str(e).splitlines()[0]}")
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


@pytest.fixture()
def app_client(server):
    from fastapi.testclient import TestClient
    return TestClient(server.app)


@pytest.fixture()
def app_and_client(tmp_path, monkeypatch, data_dir):
    from fastapi.testclient import TestClient

    from rb_app import load_server
    srv = load_server(monkeypatch, tmp_path, fake_claude=False, RB_MEMORY_WATCH="0", RB_WATCH="0")
    with TestClient(srv.app) as c:
        yield srv, c


def call(base, method, path, body=None):
    req = urllib.request.Request(base + path, method=method, data=None if body is None else json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.load(r)


def call_server(server, method, path, body=None):
    return call(server["base"], method, path, body)


def wait_until(page, expr, timeout=20000):
    for _ in range(timeout // 100):
        if page.evaluate(expr):
            return True
        page.wait_for_timeout(100)
    return False


def sse_events(text):
    """[(event, its data)] of a stream."""
    out = []
    for frame in text.split("\n\n"):
        ev, data = None, []
        for line in frame.split("\n"):
            if line.startswith("event:"):
                ev = line[6:].strip()
            elif line.startswith("data:"):
                data.append(line[5:].lstrip())
        if ev:
            out.append((ev, json.loads("\n".join(data))))
    return out
