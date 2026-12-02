"""The PDF viewer opens fast with many research brain tabs open, and never sits on an empty dark screen.

A browser allows only six connections at once to the server (HTTP/1.1). Each tab used to hold one for its live
stream (GET /api/events), so with the app and five viewers open a new viewer's page, scripts and PDF waited for a
free connection and the viewer stayed dark (or never opened). Now one tab holds the stream for the whole browser
and passes the events on (static/rbevents.js), and the viewer shows a blank page with "Opening…" in the paper's
colour until page 1 is drawn (static/viewer.html).

Run:  python -m pytest -q tests/e2e/test_viewer_load_e2e.py
"""
from __future__ import annotations

import io
import json
import os
import sys
import time
import urllib.request
from pathlib import Path

import pytest

pytest.importorskip("playwright.sync_api")
pytest.importorskip("reportlab")
from playwright.sync_api import sync_playwright  # noqa: E402

from rb_testserver import run_server  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from pdfvision_fixture import make_paper  # noqa: E402

# the first page of a new viewer, drawn: well under this on a quiet machine (about 0.2 s); more room when the
# tests run in parallel
BUDGET_MS = 1500 if not os.environ.get("PYTEST_XDIST_WORKER") else 4000
QUEUE_MS = 400 if not os.environ.get("PYTEST_XDIST_WORKER") else 1500  # longest a request may wait to start

MARK_TIMES = """
window.__t = {};
new MutationObserver(() => {
  if (!window.__t.canvas && document.querySelector('#pages canvas')) window.__t.canvas = performance.now();
  if (!window.__t.hl && document.querySelector('#pages mark.rb-hl')) window.__t.hl = performance.now();
}).observe(document, {subtree: true, childList: true});
"""


def _api(base, method, path, body=None):
    req = urllib.request.Request(base + path, method=method, headers={"Content-Type": "application/json"},
                                 data=json.dumps(body).encode() if body is not None else None)
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read() or b"null")


def _paper(s, root, k):
    import requests
    nid = _api(s.base, "POST", "/api/notes", {"type": "paper", "title": f"Hall thruster study {k}", "abstract": "A test."})["id"]
    pdf = make_paper(root / f"p{k}.pdf")
    r = requests.post(s.base + f"/api/notes/{nid}/pdf", files={"file": (pdf.name, pdf.read_bytes(), "application/pdf")}, timeout=60)
    assert r.ok, r.text
    _api(s.base, "POST", "/api/notes", {"type": "fragment", "parent": nid, "quote": "thrust grows with power", "page": 1})
    return nid


@pytest.fixture(scope="module")
def srv(tmp_path_factory):
    root = tmp_path_factory.mktemp("viewerload")
    with run_server(root / "vault", env={"RB_WATCH": "0", "RB_CITES_ON_IMPORT": "0"}) as s:
        s.ids = [_paper(s, root, k) for k in range(7)]
        yield s


def _wait(page, expr, timeout=20000):
    end = time.monotonic() + timeout / 1000
    while time.monotonic() < end:
        if page.evaluate(expr):
            return True
        page.wait_for_timeout(50)
    return False


def _browser(pw):
    try:
        return pw.chromium.launch()
    except Exception as e:  # noqa: BLE001
        pytest.skip(f"no chromium for Playwright: {str(e).splitlines()[0]}")


def _busy_context(b, srv, scheme="light"):
    """The app and five viewers open in one browser, each fully loaded."""
    ctx = b.new_context(viewport={"width": 1300, "height": 850}, service_workers="block", color_scheme=scheme)
    ctx.add_init_script(MARK_TIMES)
    app = ctx.new_page()
    app.goto(srv.base + "/")
    assert _wait(app, "!!(window.__rb && window.__rb.S && window.RBEvents)", 30000)
    tabs = [app]
    for k in range(5):
        v = ctx.new_page()
        v.goto(srv.base + f"/viewer/{srv.ids[k]}", wait_until="commit")
        tabs.append(v)
    for v in tabs[1:]:
        assert _wait(v, "!!(window.__t.canvas && window.__t.hl)", 30000), "a viewer never drew its first page"
    return ctx, tabs


def test_a_new_viewer_opens_fast_with_the_app_and_five_viewers_open(srv):
    with sync_playwright() as pw:
        b = _browser(pw)
        ctx, tabs = _busy_context(b, srv)
        # one live stream for the whole browser, not one per tab
        assert _wait(tabs[0], "window.RBEvents.live", 10000)
        leaders = [t.evaluate("window.RBEvents.shared && window.RBEvents.leader") for t in tabs]
        assert sum(bool(x) for x in leaders) == 1, leaders

        errors = []
        v = ctx.new_page()
        v.on("pageerror", lambda e: errors.append(str(e)))
        v.goto(srv.base + f"/viewer/{srv.ids[6]}", wait_until="commit")
        assert _wait(v, "!!(window.__t.canvas && window.__t.hl)", 20000), "the new viewer never drew its first page"
        t = v.evaluate("""() => ({canvas: window.__t.canvas, hl: window.__t.hl,
            res: performance.getEntriesByType('resource').map((e) => ({n: e.name.replace(location.origin, ''),
              wait: Math.round(e.requestStart - e.fetchStart)}))})""")
        assert t["canvas"] < BUDGET_MS, f"first page drawn after {t['canvas']:.0f} ms"
        assert t["hl"] < BUDGET_MS + 500, f"highlights shown after {t['hl']:.0f} ms"
        # no request queued behind the browser's connection limit
        slow = [r for r in t["res"] if r["wait"] > QUEUE_MS]
        assert not slow, slow
        assert not errors, errors
        b.close()


def test_events_reach_every_tab_after_the_tab_holding_the_stream_closes(srv):
    with sync_playwright() as pw:
        b = _browser(pw)
        ctx, tabs = _busy_context(b, srv)
        lead = next(t for t in tabs if t.evaluate("window.RBEvents.leader"))
        lead.close()
        rest = [t for t in tabs if t is not lead]
        # another tab takes over the stream
        end = time.monotonic() + 15
        while time.monotonic() < end and sum(bool(t.evaluate("window.RBEvents.leader")) for t in rest) != 1:
            time.sleep(0.1)
        assert sum(bool(t.evaluate("window.RBEvents.leader")) for t in rest) == 1
        viewer = next(t for t in rest if "/viewer/" in t.url)
        assert _wait(viewer, "window.RBEvents.live", 10000)
        nid = viewer.url.split("/viewer/")[1].split("#")[0]
        # a highlight changed elsewhere (the extension, another window): its viewer shows the change
        fid = _api(srv.base, "GET", f"/api/notes/{nid}")["fragments"][0]["id"]
        _api(srv.base, "PATCH", f"/api/fragments/{fid}", {"color": "green"})
        assert _wait(viewer, "!!document.querySelector('#pages mark.rb-hl.c-green')", 10000)
        b.close()


def _dark_share(png: bytes) -> float:
    """The share of the viewer's area (below the bar, left of the side panel) that is near black."""
    from PIL import Image
    im = Image.open(io.BytesIO(png)).convert("L")
    w, h = im.size
    box = im.crop((0, 70, int(w * 0.6), h))
    hist = box.histogram()
    return sum(hist[:40]) / sum(hist)


@pytest.mark.parametrize("scheme", ["dark", "light"])
def test_the_viewer_never_shows_an_empty_dark_screen_while_the_pdf_loads(srv, scheme):
    pytest.importorskip("PIL")
    with sync_playwright() as pw:
        b = _browser(pw)
        ctx = b.new_context(viewport={"width": 1300, "height": 850}, service_workers="block", color_scheme=scheme)
        ctx.add_init_script(MARK_TIMES)

        held = []  # the PDF held back for a while: a big PDF on a slow disk, the viewer has to show something
        ctx.route("**/pdf/*", lambda route: held.append(route))
        v = ctx.new_page()
        v.goto(srv.base + f"/viewer/{srv.ids[0]}", wait_until="domcontentloaded")
        shares = []
        end = time.monotonic() + 1.5
        while time.monotonic() < end:
            shares.append(_dark_share(v.screenshot()))
        assert held, "the viewer never asked for the PDF"
        # the page-shaped placeholder in the paper's colour covers much of the view; never a dark screen
        assert max(shares) < 0.75, shares
        assert v.locator("#opening").count() == 1
        for r in held:
            r.continue_()
        assert _wait(v, "!!window.__t.canvas", 20000)
        assert v.locator("#opening").count() == 0
        b.close()
