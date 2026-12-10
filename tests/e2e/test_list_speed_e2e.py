"""Lists and search stay quick with thousands of notes, in Chromium and WebKit (the Mac window's engine).

A library of 3,200 papers and notes (tests/scale_data.py). In a narrow window (the phone layout, static/mobile.js)
the library is a list: it paints, scrolls and filters within generous limits, it never holds more than 400 rows of
a section, and the map it covers is not redrawn while you type (with 10,000 notes each letter waited 140 to 260 ms
for the hidden map; measured, the list itself took under 20 ms). In a wide window the search marks the matches on
the map; past 3,000 dots it does so once typing pauses, so each letter shows at once, and Enter searches at once.

The structural checks (rows held, frames the covered map drew, when the matches are marked) hold on any machine;
the times are loose enough for slow CI runners (measured on the dev machine: list paint 40 to 120 ms, scroll frames
17 to 20 ms, a letter to the next frame 30 to 60 ms).

Run:  python -m pytest -q tests/e2e/test_list_speed_e2e.py
"""
from __future__ import annotations

import os
import urllib.request

import pytest

pytest.importorskip("playwright.sync_api")
from playwright.sync_api import expect, sync_playwright  # noqa: E402

from rb_testserver import run_server  # noqa: E402
from scale_data import write_library  # noqa: E402

pytestmark = pytest.mark.timing  # measures speed: runs alone, after the parallel tests (scripts/run_tests.py)

NOTES = 3200
# shared CI runners are slower and vary from run to run (as tests/test_scale.py)
SLACK = float(os.environ.get("RB_SCALE_SLACK", "3" if os.environ.get("CI") else "2" if os.name == "nt" else "1.5"))
WAIT = 240_000

# a letter typed into `sel`: [time in the input handlers, time until the frame after it was drawn], for each letter
KEYS = """async ([sel, text]) => {
  const inp = document.querySelector(sel); inp.focus();
  const out = [];
  for (const ch of text) {
    const t0 = performance.now();
    inp.value += ch;
    inp.dispatchEvent(new InputEvent('input', { bubbles: true, data: ch, inputType: 'insertText' }));
    const handler = performance.now() - t0;
    await new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r)));
    out.push([handler, performance.now() - t0]);
    await new Promise((r) => setTimeout(r, 40));
  }
  return out;
}"""
SCROLL = """async (sel) => {
  const el = document.querySelector(sel); const f = []; let last = performance.now();
  const max = el.scrollHeight - el.clientHeight;
  for (let i = 0; i < 120; i++) {
    el.scrollTop = Math.min(max, el.scrollTop + 90);
    await new Promise(requestAnimationFrame);
    const now = performance.now(); f.push(now - last); last = now;
  }
  return { frames: f.slice(3), top: el.scrollTop };
}"""
PAINT = """async () => {
  const out = [];
  for (let i = 0; i < 4; i++) {
    const t0 = performance.now();
    document.querySelector('.m-chip[data-f="all"]').click();
    await new Promise((r) => { const tick = () => (document.querySelector('#m-list .m-row') ? requestAnimationFrame(() => requestAnimationFrame(r)) : requestAnimationFrame(tick)); tick(); });
    out.push(performance.now() - t0);
    await new Promise((r) => setTimeout(r, 150));
  }
  return out;
}"""


def _median(xs):
    return sorted(xs)[len(xs) // 2]


def _p95(xs):
    xs = sorted(xs)
    return xs[min(len(xs) - 1, int(len(xs) * 0.95))]


@pytest.fixture(scope="module")
def srv(tmp_path_factory):
    vault = tmp_path_factory.mktemp("listspeed") / "vault"
    write_library(vault, n_notes=NOTES, n_fragments=100)
    with run_server(vault, env={"RB_WATCH": "0", "RB_CITES_ON_IMPORT": "0", "RB_DETAILS_AUTO": "0"}, startup_timeout=300) as s:
        urllib.request.urlopen(s.base + "/api/graph", timeout=600).read()  # the first one builds the index
        yield s


def _open(pw, engine, srv, width):
    try:
        b = getattr(pw, engine).launch()
    except Exception as e:  # noqa: BLE001
        pytest.skip(f"no {engine} for Playwright: {str(e).splitlines()[0]}")
    ctx = b.new_context(viewport={"width": width, "height": 900}, bypass_csp=True, service_workers="block")
    ctx.set_default_timeout(WAIT)
    page = ctx.new_page()
    page.add_init_script("try { localStorage.setItem('rb.tour.done', 'true'); localStorage.setItem('rb.m.tab', JSON.stringify('library')); } catch (e) {}")
    page.goto(srv.base + "/")
    page.wait_for_function("(n) => window.__rb && window.__rb.fg && window.__rb.S.nodes.size >= n", arg=NOTES)
    return b, page


@pytest.mark.parametrize("engine", ["chromium", "webkit"])
def test_the_library_list_paints_scrolls_and_filters_quickly_and_leaves_the_covered_map_alone(srv, engine):
    with sync_playwright() as pw:
        b, page = _open(pw, engine, srv, 430)
        page.wait_for_function("document.querySelectorAll('#m-list .m-row').length > 0 && window.__rbMobile.state.mapPaused === true")
        # the list holds a bounded number of rows however large the library, and says how many there are
        assert page.locator("#m-list .m-row").count() == 400
        expect(page.locator("#m-list .m-sec .n")).to_have_text(str(NOTES))
        paints = page.evaluate(PAINT)
        scroll = page.evaluate(SCROLL, "#m-library .m-scroll")
        assert scroll["top"] > 5000, scroll["top"]  # it did scroll
        page.evaluate("document.querySelector('#m-library .m-scroll').scrollTop = 0")
        # typing in the list's search: the list shows the matches, and the map under it draws nothing
        f0 = page.evaluate("window.__rb.S.frame || 0")
        keys = page.evaluate(KEYS, ["#m-search", "plasma sheath"])
        expect(page.locator("#m-library .m-count")).to_contain_text("for “plasma sheath”")
        shown = page.locator("#m-list .m-row").count()
        assert 0 < shown <= 400 and page.evaluate("window.__rb.S.ranked.length") == shown
        assert page.evaluate("window.__rb.S.frame || 0") == f0, "the map behind the list was redrawn while typing"
        # on the Graph tab the map draws again, with the matches marked
        page.evaluate("window.__rbMobile.setTab('graph', { user: true })")
        page.wait_for_function("(f) => (window.__rb.S.frame || 0) > f && window.__rbMobile.state.mapPaused === false", arg=f0)
        assert page.evaluate("window.__rb.S.matches.size") > 0
        # and back under the list it stops again
        page.evaluate("window.__rbMobile.setTab('library', { user: true })")
        page.wait_for_function("window.__rbMobile.state.mapPaused === true")
        b.close()
    assert _median(paints) < 700 * SLACK, f"the list took {_median(paints):.0f} ms to paint ({paints})"
    assert _p95(scroll["frames"]) < 120 * SLACK, f"95th percentile frame while scrolling {_p95(scroll['frames']):.0f} ms"
    assert max(k[0] for k in keys) < 250 * SLACK, f"a letter spent {max(k[0] for k in keys):.0f} ms in the search itself"
    assert _median([k[1] for k in keys]) < 300 * SLACK, f"a letter took {_median([k[1] for k in keys]):.0f} ms to the next frame"


@pytest.mark.parametrize("engine", ["chromium", "webkit"])
def test_the_search_over_a_large_map_shows_each_letter_at_once_and_marks_matches_when_typing_pauses(srv, engine):
    with sync_playwright() as pw:
        b, page = _open(pw, engine, srv, 1400)
        expect(page.locator("#status .status-text")).not_to_have_text("Checking")
        count = page.locator("#search-count")
        # one letter: nothing is marked in the same task (the map is not redrawn for it), then the matches are
        marked = page.evaluate("""() => { const i = document.querySelector('#search-input'); i.focus(); i.value = 'p';
          i.dispatchEvent(new InputEvent('input', { bubbles: true, data: 'p', inputType: 'insertText' }));
          return [window.__rb.S.search, window.__rb.S.matches ? window.__rb.S.matches.size : 0, document.querySelector('#search-count').textContent]; }""")
        assert marked == ["p", 0, ""], marked
        expect(count).not_to_have_text("")
        page.evaluate("() => { const i = document.querySelector('#search-input'); i.value = ''; i.dispatchEvent(new InputEvent('input', { bubbles: true })); }")
        expect(count).to_have_text("")
        # the letters are timed with the map at rest. Just opened, it glides into place and then floats for about
        # nine seconds, drawing all 3,200 dots every frame; each letter then waits for the next two of those frames
        # whatever the search does (on CI's Linux WebKit, drawing in software, 450 to 750 ms each: medians of 906 ms
        # in release run 48463984407). That is the opening animation's cost, not the letter's.
        page.wait_for_function("() => { const m = window.__rb.motionState; return !m.tween && !m.floating && m.animUntilIn < 0; }",
                               timeout=60_000)
        f0 = page.evaluate("window.__rb.S.frame || 0")
        keys = page.evaluate(KEYS, ["#search-input", "plasma sheath"])
        typing_frames = page.evaluate("window.__rb.S.frame || 0") - f0
        expect(count).not_to_have_text("")
        n = int(count.inner_text())
        assert 0 < n < NOTES and page.evaluate("window.__rb.S.matches.size") == n
        # Enter searches at once (no waiting for the pause) and opens the first match
        page.evaluate("() => { const i = document.querySelector('#search-input'); i.value = 'oscillation breathing'; i.dispatchEvent(new InputEvent('input', { bubbles: true })); }")
        page.locator("#search-input").press("Enter")
        expect(page.locator("#panel")).to_be_visible()
        assert page.evaluate("window.__rb.S.ranked.length") > 0
        b.close()
    assert max(k[0] for k in keys) < 250 * SLACK, f"a letter spent {max(k[0] for k in keys):.0f} ms in the search itself"
    assert _median([k[1] for k in keys]) < 300 * SLACK, (f"a letter took {_median([k[1] for k in keys]):.0f} ms to the next frame "
                                                         f"({[round(k[1]) for k in keys]}; the map drew {typing_frames} frames meanwhile)")
