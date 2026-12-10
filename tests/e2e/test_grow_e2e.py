"""A dot's lines travel out to its connections when it's pointed at, and back into it when it's let go.

Run in Chromium (Windows' window, browsers) and in WebKit (the Mac window, Safari): it's drawn, frame by frame,
in both. Each frame, the share of each line that's drawn is recorded as the line is drawn (S.probeLink).
"""
from __future__ import annotations

import time

import pytest

from test_e2e import api, clear_vault, open_app

pw_api = pytest.importorskip("playwright.sync_api", reason="playwright is not installed")


@pytest.fixture(scope="module", params=["chromium", "webkit"])
def browser(request):
    with pw_api.sync_playwright() as pw:
        try:
            b = getattr(pw, request.param).launch(headless=True)
        except pw_api.Error as e:
            pytest.skip(f"no {request.param} for Playwright: {str(e).splitlines()[0]}")
        yield b
        b.close()



def _wait(page, expr, timeout=15000):
    """page.wait_for_function by polling page.evaluate: in WebKit, wait_for_function's eval is sometimes refused by the
    app's CSP even with bypass_csp (evaluate is not affected)."""
    import time as _t
    end = _t.monotonic() + timeout / 1000
    while not page.evaluate(f"() => !!({expr})"):
        if _t.monotonic() > end:
            raise AssertionError(f"timed out waiting for: {expr}")
        page.wait_for_timeout(100)

RECORD = """(main) => { const rb = window.__rb, S = rb.S; window.__grow = [];
  S.probeLink = (l, g) => { const a = l.source.id ?? l.source, b = l.target.id ?? l.target;
    if (a === main || b === main) window.__grow.push([performance.now(), S.frame, l.__g ?? 1, !!rb.S.hover]); }; }"""


def frames(page):
    """[[time, frame, share drawn], ...] by frame: the smallest share of the dot's lines drawn that frame"""
    rows = page.evaluate("() => window.__grow.splice(0)")
    by = {}
    for t, f, g, _ in rows:
        by[f] = [min(by.get(f, [t, f, 1])[0], t), f, min(by.get(f, [t, f, 1])[2], g)]
    return [by[f] for f in sorted(by)]


def _wait_share(page, cond, ms=8000):
    """Wait (at most ms) until the last frame drawn had the dot's lines at a share `g` for which `cond` holds."""
    end = time.monotonic() + ms / 1000
    while time.monotonic() < end:
        if page.evaluate("() => { const w = window.__grow; if (!w.length) return false; const f = w[w.length - 1][1];"
                         " const g = Math.min(...w.filter((r) => r[1] === f).map((r) => r[2])); return %s; }" % cond):
            return
        page.wait_for_timeout(50)


# every frame takes `ms` to draw (busy in the first line drawn), as Linux WebKit drawing in software on a busy CI runner
SLOW_DRAW = """(ms) => { const S = window.__rb.S, probe = S.probeLink; let last = -1;
  S.probeLink = (l, g) => { if (S.frame !== last) { last = S.frame; const t = performance.now(); while (performance.now() - t < ms) {} }
    probe(l, g); }; }"""


@pytest.mark.parametrize("slow", [1, 6, "draw"])
def test_lines_travel_out_and_back(ctx, server, slow, request):
    """slow=6: Chromium with the CPU throttled 6 times (frames of 60 to 80 ms, as a busy CI runner's WebKit draws):
    the lines still travel in steps, and take about as long as on a fast machine (every frame's step was capped at
    34 ms, so slow frames stretched a quarter-second animation past 600 ms).

    slow="draw": each frame takes 90 ms to draw and nothing else on the map moves (no float, no region name fading
    in). The map stopped drawing when the 60 ms it kept itself going for at the start of a frame had run out by the
    frame's end, so the lines stopped at 82% of their way (0.13, 0.36, 0.59, 0.82: CI's Linux WebKit, release run
    48463984407) until the pointer moved again. On a fast machine the frame ends well within the 60 ms."""
    if slow == 6 and "webkit" in request.node.name:
        pytest.skip("CPU throttling is Chromium's (CDP)")
    clear_vault(server)
    main = api(server, "POST", "/api/notes", {"type": "paper", "title": "Hollow cathode plume oscillations"})["id"]
    for t in ("Electron impact ionization of xenon", "Sputter yield of boron nitride", "Hall thruster wall erosion",
              "Magnetic nozzle detachment"):
        api(server, "POST", f"/api/notes/{main}/link", {"target": api(server, "POST", "/api/notes", {"type": "paper", "title": t})["id"]})
    page = open_app(ctx, server)
    _wait(page, "window.__rb.S.nodes.size >= 5")
    _wait(page, "(window.__rb.S.stops || 0) >= 1", 30000)
    if slow == "draw":  # the float and a region's name would keep the map drawing by themselves: take them away
        page.evaluate("() => { window.__rb.S.ambient = false; window.__rb.S.clusters = []; }")
    page.wait_for_timeout(1500)
    if slow == 6:
        page.context.new_cdp_session(page).send("Emulation.setCPUThrottlingRate", {"rate": slow})
    box = page.locator("#graph").bounding_box()
    sx, sy = page.evaluate(f"() => {{ const n = window.__rb.S.nodes.get('{main}'), p = window.__rb.fg.graph2ScreenCoords(n.x, n.y); return [p.x, p.y]; }}")
    page.mouse.move(box["x"] + 5, box["y"] + 5)
    page.wait_for_timeout(1500)  # the map is still: the first frame after this comes late
    page.evaluate(RECORD, main)
    if slow == "draw":
        page.evaluate(SLOW_DRAW, 90)
    page.mouse.move(box["x"] + sx, box["y"] + sy)
    # until the lines are there (or 8 s: then they stopped on the way, the fault this test is for), not for a fixed
    # time: the Linux build's WebKit needs about 200 ms a frame, and 800 ms ended after the fourth of five frames
    # (0.13, 0.36, 0.59, 0.82 and the test over, with the fifth frame still to come)
    _wait_share(page, "g > 0.99")
    page.wait_for_timeout(800 * (1 if slow == 1 else 2))
    out = frames(page)
    page.mouse.move(box["x"] + 5, box["y"] + 5)
    _wait_share(page, "g < 0.01")
    page.wait_for_timeout(1000 * (1 if slow == 1 else 2))
    back = frames(page)
    print("out", [round(r[2], 2) for r in out])
    print("back", [round(r[2], 2) for r in back])
    part = [r for r in out if r[2] < 0.95]
    assert len(part) >= 4, f"the lines were there at once: {[round(r[2], 2) for r in out[:12]]}"
    assert out[-1][2] > 0.99
    spread = max(r[0] for r in part) - min(r[0] for r in part)
    # The travel takes a quarter of a second. Where frames are slower than the app lets a frame count for (34 ms of
    # travel for the first, 60 ms after: 0.13, 0.36, 0.59, 0.82), it takes four frames on the way, however long the
    # machine needs for each: 688 and 728 ms on the Linux build's WebKit (about 200 ms a frame), with the lines
    # arriving as they should. So: within 600 ms, or in no more frames than that. (When every frame counted for
    # 34 ms at most, frames of 60 to 80 ms made it eight frames and more than 600 ms: that still fails.)
    assert spread > 120 and (spread < 600 or len(part) <= 5), (spread, [round(r[2], 2) for r in out[:12]])
    gone = [r for r in back if 0.02 < r[2] < 0.98]
    assert len(gone) >= 4, f"the lines went at once: {[round(r[2], 2) for r in back[:12]]}"
    assert not page.errors
