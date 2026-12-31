"""A figure being written shows as one quiet line, not an empty box (static/visuals.js pending, static/app.js
paintLiveMD). While an answer streamed, each ```diagram or ```chart block showed as a big dashed box, and every
repaint of the block being written left one more behind (the placeholder took the place of the <pre> the block's
record held, so the next repaint removed only the detached <pre>): two figures became dozens of boxes. Then each
figure was an empty bordered box with only its buttons until it drew.

The fake AI streams the answer in pieces (app/claude_cli.py _fake_stream), slowly, so the half-written fences are on
screen for a while; every frame is sampled."""
from __future__ import annotations

import base64
import json
import urllib.request

import pytest

pytest.importorskip("playwright.sync_api")
from playwright.sync_api import sync_playwright  # noqa: E402

from rb_testserver import run_server  # noqa: E402

DIAGRAM = ('{"nodes": [{"id": "a", "label": "Raw spectra"},\n {"id": "b", "label": "Dark subtraction"},\n'
           ' {"id": "c", "label": "Calibration"},\n {"id": "d", "label": "Line ratios"},\n'
           ' {"id": "e", "label": "Electron temperature"}],\n "edges": [{"from": "a", "to": "b"},\n'
           ' {"from": "b", "to": "c"},\n {"from": "c", "to": "d"},\n {"from": "d", "to": "e"}]}')
CHART = ('{"kind": "bar", "title": "Yield by catalyst",\n "data": [{"cat": "Pt", "y": 4.1},\n {"cat": "Pd", "y": 3.2},\n'
         ' {"cat": "Ni", "y": 2.7}],\n "x": "cat", "y": {"field": "y", "title": "Yield", "unit": "%"}}')
ANSWER = ("The reduction runs in four steps, each feeding the next.\n\n```diagram\n" + DIAGRAM + "\n```\n\n"
          "And the yields, measured three times each:\n\n```chart\n" + CHART + "\n```\n\nThat is all.")

SAMPLE = """() => {
  window.__ph = []; window.__stop = false;
  const tick = () => {
    const live = document.querySelector('#chat-log .machine.streaming');
    if (live) {
      const ph = [...live.querySelectorAll('.md-visual-pending')].map((e) => {
        const r = e.getBoundingClientRect(), cs = getComputedStyle(e);
        return { h: r.height, text: e.textContent.trim(), border: cs.borderTopStyle !== 'none' && parseFloat(cs.borderTopWidth) > 0 };
      });
      // a figure frame with nothing drawn in it, while the answer is being written
      const empty = [...live.querySelectorAll('.md-visual')].filter((b) => !b.querySelector('svg, img, canvas, iframe')).length;
      const fences = (live.textContent.match(/```/g) || []).length;
      window.__ph.push({ ph, empty, pre: live.querySelectorAll('pre > code.language-diagram, pre > code.language-chart').length });
    }
    if (!window.__stop) requestAnimationFrame(tick);
  };
  requestAnimationFrame(tick);
}"""


@pytest.fixture(scope="module")
def srv(tmp_path_factory):
    vault = tmp_path_factory.mktemp("placeholder") / "vault"
    # slow pieces: the answer arrives over a couple of seconds, so a half-written fence is on screen for a while
    with run_server(vault, env={"RB_WATCH": "0", "RB_CITES_ON_IMPORT": "0", "RB_FAKE_STREAM_DELAY": "0.5"}) as s:
        req = urllib.request.Request(s.base + "/api/notes", method="POST", headers={"Content-Type": "application/json"},
                                     data=json.dumps({"type": "note", "title": "Spectra", "body": "Line ratios."}).encode())
        urllib.request.urlopen(req, timeout=30).close()
        yield s


@pytest.mark.parametrize("engine", ["chromium", "webkit"])
def test_a_figure_being_written_is_one_line_then_the_figure(srv, engine):
    with sync_playwright() as pw:
        try:
            b = getattr(pw, engine).launch()
        except Exception as e:  # noqa: BLE001
            pytest.skip(f"no {engine} for Playwright: {str(e).splitlines()[0]}")
        try:
            ctx = b.new_context(viewport={"width": 1200, "height": 850}, bypass_csp=True, service_workers="block")
            page = ctx.new_page()
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.goto(srv.base + "/")
            page.wait_for_function("window.__rb && window.__rb.S")
            page.evaluate("localStorage.setItem('rb.chatMode', JSON.stringify('quick'))")
            page.locator("#btn-chat").click()
            page.evaluate(SAMPLE)
            q = "Make it FAKE-ANSWER:" + base64.urlsafe_b64encode(ANSWER.encode()).decode()
            page.locator("#chat-input").fill(q)
            page.keyboard.press("Enter")
            page.wait_for_function("() => window.__rb.S.chatBusy", timeout=30_000)  # (not at once after Enter)
            page.wait_for_function("() => !window.__rb.S.chatBusy", timeout=60_000)
            page.evaluate("window.__stop = true")
            frames = page.evaluate("window.__ph")
            answer = page.locator("#chat-log .msg.assistant").last
            # once the answer is finished, both figures are drawn in their frames
            answer.locator(".md-visual-diagram .md-visual-fig svg").first.wait_for(timeout=30_000)
            answer.locator(".md-visual-chart .md-visual-fig svg").first.wait_for(timeout=30_000)
            assert answer.locator(".md-visual-pending, .md-visual-wait, .md-visual-err").count() == 0
            assert answer.locator(".md-visual.md-visual-drawing").count() == 0
            assert "That is all." in answer.inner_text()
        finally:
            b.close()
    assert not errors, errors
    seen = [f for f in frames if f["ph"]]
    assert len(seen) >= 3, f"the half-written figure was on screen in only {len(seen)} frames"
    for f in frames:
        # one line per figure being written: never more than the two in the answer (they piled up, one per repaint)
        assert len(f["ph"]) <= 2, f"{len(f['ph'])} placeholders for 2 figures"
        assert f["empty"] == 0, "an empty figure frame while the answer was being written"
        assert f["pre"] == 0, "a figure's code shown raw while it was being written"
        for p in f["ph"]:
            assert p["text"].startswith(("Drawing diagram", "Building chart")), p
            assert not p["border"], "the placeholder is a line, not a frame"
            assert 0 < p["h"] <= 40, f"placeholder {p['h']} px tall"
    # both kinds were seen, the diagram while its fence was still open (it says how far it has got)
    texts = {p["text"] for f in seen for p in f["ph"]}
    assert any(t.startswith("Drawing diagram") for t in texts) and any(t.startswith("Building chart") for t in texts), texts
