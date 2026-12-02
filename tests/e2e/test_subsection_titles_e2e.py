"""Subsection names on the map are set like region names, a step smaller: wrapped to the room they have, never cut
off, never covering each other or their region's name (static/app.js drawSubLabels, titleText with SUB_TITLE).

Run:  python -m pytest -q tests/e2e/test_subsection_titles_e2e.py
"""
from __future__ import annotations

import json
import urllib.request

import pytest

pytest.importorskip("playwright.sync_api")
from playwright.sync_api import sync_playwright  # noqa: E402

from rb_testserver import run_server  # noqa: E402

ENGINES = ["chromium", "webkit"]
NAMES = ["Motivation, databases & uncertainties", "He CRMs & line-ratio diagnostics", "Xe CRMs for thrusters & discharges",
         "Measurements: beam, swarm & optical", "Distorted-wave, codes & other theory", "Close-coupling & R-matrix",
         "Electron-impact excitation cross sections of metastable krypton levels"]


def _api(base, method, path, body=None):
    req = urllib.request.Request(base + path, method=method, headers={"Content-Type": "application/json"},
                                 data=json.dumps(body).encode() if body is not None else None)
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.loads(r.read() or b"null")


@pytest.fixture(scope="module")
def srv(tmp_path_factory):
    vault = tmp_path_factory.mktemp("subtitles") / "vault"
    with run_server(vault, env={"RB_WATCH": "0", "RB_CITES_ON_IMPORT": "0"}) as s:
        ids = []
        for g, name in enumerate(NAMES):
            ids.append([_api(s.base, "POST", "/api/notes", {"type": "paper", "title": f"{name} study {i}", "year": 1990 + g + i,
                                                            "abstract": "electron collision cross sections plasma"})["id"] for i in range(4)])
        _api(s.base, "POST", "/api/topics", {"name": "Cross sections for plasma models", "members": [x for g in ids for x in g]})
        for name, g in zip(NAMES, ids):
            _api(s.base, "POST", "/api/subsections", {"name": name, "ids": g})
        yield s


def _wait(page, expr, timeout=30000):
    for _ in range(timeout // 100):
        if page.evaluate(expr):
            return True
        page.wait_for_timeout(100)
    return False


def _hits(a, b):
    return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]


@pytest.mark.parametrize("engine", ENGINES)
@pytest.mark.parametrize("size", [(1500, 950), (1000, 720)])
def test_subsection_names_are_whole_wrapped_and_a_step_below_the_region_name(srv, engine, size, tmp_path_factory):
    shots = tmp_path_factory.getbasetemp()
    with sync_playwright() as pw:
        try:
            b = getattr(pw, engine).launch()
        except Exception as e:  # noqa: BLE001
            pytest.skip(f"no {engine} for Playwright: {str(e).splitlines()[0]}")
        page = b.new_page(viewport={"width": size[0], "height": size[1]})
        page.goto(srv.base + "/")
        assert _wait(page, f"!!(window.__rb && window.__rb.S && window.__rb.S.nodes.size >= {4 * len(NAMES)} && (window.__rb.S.subsections || []).length === {len(NAMES)})", 60000)
        page.wait_for_timeout(1500)
        cid = page.evaluate("window.__rb.S.subsections[0].region")
        page.evaluate(f"window.__rb.focusRegion({cid})")
        assert _wait(page, f"(window.__rb.S.subShown || []).length === {len(NAMES)}", 20000), page.evaluate("window.__rb.S.subShown")
        page.wait_for_timeout(1800)  # the zoom to it has finished
        drawn = page.evaluate("window.__rb.S.subDrawn")
        reg = page.evaluate(f"(window.__rb.S.regionLabels || []).find((r) => r.cid === {cid})")
        title_px = page.evaluate("window.__rb.S.titlePx")
        graph = page.evaluate("(() => { const r = document.getElementById('graph').getBoundingClientRect(); return [r.width, r.height]; })()")
        # the region's name, on screen
        rbox = page.evaluate(f"""(() => {{ const r = window.__rb.S.regionLabels.find((q) => q.cid === {cid}); const fg = window.__rb.fg;
          const a = fg.graph2ScreenCoords(r.box[0], r.box[1]), c = fg.graph2ScreenCoords(r.box[2], r.box[3]); return [a.x, a.y, c.x, c.y]; }})()""")
        page.screenshot(path=str(shots / f"subtitles-{engine}-{size[0]}.png"))
        b.close()
    named = [d for d in drawn if not d["rest"]]
    assert sorted(d["name"] for d in named) == sorted(NAMES)
    for d in named:
        # whole: every word of the name is drawn, none cut off with an ellipsis
        text = " ".join(d["lines"])
        assert "…" not in text, d
        assert text.lower().split() == d["name"].lower().split(), d
        # on the map, inside what you can see
        x0, y0, x1, y1 = d["box"]
        assert x0 >= 0 and y0 >= 0 and x1 <= graph[0] and y1 <= graph[1], (d, graph)
        # a step below the region's name
        assert d["px"] < title_px, (d["px"], title_px)
    # the long one wraps rather than running on
    assert len(next(d for d in named if d["name"] == NAMES[-1])["lines"]) >= 2
    # never covering each other, nor the region's name
    for i, d in enumerate(drawn):
        for e in drawn[i + 1:]:
            assert not _hits(d["box"], e["box"]), (d["name"], e["name"])
        assert not (reg and reg.get("box")) or not _hits(d["box"], rbox), (d["name"], rbox)
