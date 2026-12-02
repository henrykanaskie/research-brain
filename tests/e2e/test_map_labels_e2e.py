"""Paper names on a crowded map (static/app.js planLabels, drawLabels), in Chromium and WebKit:

  each name takes the place from which it shows soonest (alternate sides in a column, a little up or down, a step out
  on a hairline), and a shorter form ("Khakoo '96") before none, so at a crowded zoom most dots are named, and no two
  names ever overlap; pointing at a dot shows its whole name.

On the old placement (a cost at one zoom, four places, whole names only) 13 of these 31 dots were named at this zoom.

Run:  python -m pytest -q tests/e2e/test_map_labels_e2e.py
"""
from __future__ import annotations

import json
import urllib.request

import pytest

pytest.importorskip("playwright.sync_api")
from playwright.sync_api import sync_playwright  # noqa: E402

from rb_testserver import run_server  # noqa: E402

NAMES = ["Khakoo", "Chiu", "Zatsarinny", "Bartschat", "Sakaamini", "Konopliv", "Karabadzhak", "Sommerer", "Petrovic",
         "Itikawa", "Pitchford", "Hagelaar", "Stokes", "Kobussen", "Krychowiak", "Dressler", "Hartgers", "Fontes", "Priti",
         "Garland", "Harris", "Wang", "Zhu", "Jung", "Kanik", "Prince", "Flom", "Sasaki", "Fursa", "Bray"]


def _api(base, method, path, body=None):
    r = urllib.request.Request(base + path, method=method, headers={"Content-Type": "application/json"},
                               data=json.dumps(body).encode() if body is not None else None)
    with urllib.request.urlopen(r, timeout=30) as f:
        return json.loads(f.read() or b"null")


@pytest.fixture(scope="module")
def srv(tmp_path_factory):
    vault = tmp_path_factory.mktemp("maplabels") / "vault"
    with run_server(vault, env={"RB_WATCH": "0", "RB_CITES_ON_IMPORT": "0"}) as s:
        hub = _api(s.base, "POST", "/api/notes", {"type": "paper", "title": "Electron scattering review",
                                                  "authors": ["Hub, A."], "year": 2000})["id"]
        for i, nm in enumerate(NAMES):
            nid = _api(s.base, "POST", "/api/notes", {"type": "paper", "title": f"Study {i} of xenon cross sections",
                                                      "authors": [f"{nm}, B."], "year": 1990 + i})["id"]
            _api(s.base, "PUT", f"/api/notes/{nid}", {"links": [hub]})
        yield s


def _wait(page, expr, timeout=30000):
    for _ in range(timeout // 100):
        if page.evaluate(expr):
            return True
        page.wait_for_timeout(100)
    return False


COUNT = """() => { const S = window.__rb.S, fg = window.__rb.fg, r = document.querySelector('#graph canvas').getBoundingClientRect();
  const drawn = new Set((S.labelNext || []).map((b) => b[0] && b[0].id)); let on = 0, named = 0;
  for (const n of S.nodes.values()) { const p = fg.graph2ScreenCoords(n.x, n.y);
    if (p.x < 20 || p.y < 60 || p.x > r.width - 20 || p.y > r.height - 20) continue; on++; if (drawn.has(n.id)) named++; }
  const bx = (S.labelNext || []).map((b) => b.slice(1)); let ov = 0;
  for (let i = 0; i < bx.length; i++) for (let j = i + 1; j < bx.length; j++) { const a = bx[i], c = bx[j];
    if (a[0] + 2 < c[2] && c[0] + 2 < a[2] && a[1] + 2 < c[3] && c[1] + 2 < a[3]) ov++; }
  const short = [...S.nodes.values()].filter((n) => n.__lab && n.__lab.full && n.__lab.text !== n.__lab.full)
    .map((n) => [n.id, n.__lab.text, n.__lab.full]);
  return { on, named, ov, short }; }"""


@pytest.mark.parametrize("engine", ["chromium", "webkit"])
def test_a_crowded_map_names_most_dots_and_no_names_overlap(srv, engine):
    with sync_playwright() as pw:
        try:
            b = getattr(pw, engine).launch()
        except Exception as e:  # noqa: BLE001
            pytest.skip(f"no {engine} for Playwright: {str(e).splitlines()[0]}")
        page = b.new_page(viewport={"width": 1200, "height": 800})
        page.add_init_script("""(() => { window.__ft = []; const f = CanvasRenderingContext2D.prototype.fillText;
          CanvasRenderingContext2D.prototype.fillText = function (t, x, y, m) { window.__ft.push(String(t)); return f.call(this, t, x, y, m); }; })()""")
        page.goto(srv.base + "/")
        assert _wait(page, "!!(window.__rb && window.__rb.S && window.__rb.S.nodes.size >= 31 && window.__rb.fg)", 60000)
        page.wait_for_timeout(4000)  # the layout settles
        fit = page.evaluate("window.__rb.fg.zoom()")
        whole = page.evaluate(COUNT)
        assert whole["ov"] == 0 and whole["named"] == whole["on"], whole
        # zoomed out to where the dots crowd (the old placement named 13 of 31 here)
        page.evaluate(f"(() => {{ window.__rb.fg.zoom({fit * 0.48}, 0); window.__rb.kick(300); }})()")
        page.wait_for_timeout(1500)
        c = page.evaluate(COUNT)
        assert c["on"] >= 28, c
        assert c["ov"] == 0, c  # never two names on each other
        assert c["named"] >= 0.8 * c["on"], c
        # a shorter form stands in for a name that has no room for all of it, and pointing at its dot shows it whole
        if c["short"]:
            nid, text, full = c["short"][0]
            assert full.startswith(text.split(" ")[0].rstrip(",")), (text, full)
            p = page.evaluate("(id) => { const n = window.__rb.S.nodes.get(id), q = window.__rb.fg.graph2ScreenCoords(n.x, n.y),"
                              " r = document.querySelector('#graph canvas').getBoundingClientRect(); return [r.left + q.x, r.top + q.y]; }", nid)
            page.evaluate("window.__ft = []")
            page.mouse.move(p[0], p[1])
            page.wait_for_timeout(700)
            assert full in page.evaluate("window.__ft"), (full, text)
        b.close()
