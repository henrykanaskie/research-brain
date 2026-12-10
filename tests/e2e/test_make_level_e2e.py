"""A make reads as much as the request needs (app/intent.py make_level, static/makelevel.js), in Chromium and WebKit:

- quick (a chart that names nothing): no line above the answer;
- reading (an interactive page): "Read more of your library first: ..." above the answer, no research steps;
- research (a chart with Research on in the mode bar): the Research run's steps show while it gathers, before the
  make, the line says it researched, the steps stay above the finished answer, and there is no "Quick mode" toast;
- Novelty on with a make: the toast says it is built from your library with no novelty check, and it researches.

The fake AI answers with the Markdown the question carries (FAKE-ANSWER, app/claude_cli.py _fake), and the fake
research run takes two real library steps (server _fake_agent).

Run:  python -m pytest -q tests/e2e/test_make_level_e2e.py   (RB_E2E_SHOTS=<dir> saves a picture of each level)
"""
from __future__ import annotations

import base64
import json
import os
import re
import urllib.request

import pytest

pytest.importorskip("playwright.sync_api")
from playwright.sync_api import expect  # noqa: E402

SHOTS = os.environ.get("RB_E2E_SHOTS")
CHART = "Here is the chart.\n\n```chart\n{\"type\": \"bar\", \"title\": \"Breathing mode\", \"data\": [{\"group\": \"200 V\", \"value\": 15}, {\"group\": \"250 V\", \"value\": 19}, {\"group\": \"300 V\", \"value\": 22}]}\n```"
PAGE = "Here is the page.\n\n```page\n<!doctype html><html><body><h1>Breathing mode</h1><p>A small page.</p></body></html>\n```"
_ready: set = set()


@pytest.fixture(scope="module", params=["chromium", "webkit"])
def browser(request):
    from playwright.sync_api import sync_playwright
    with sync_playwright() as pw:
        try:
            b = getattr(pw, request.param).launch()
        except Exception as e:  # noqa: BLE001
            pytest.skip(f"no {request.param} for Playwright: {str(e).splitlines()[0]}")
        yield b
        b.close()


def _post(server, path, body, method="POST"):
    req = urllib.request.Request(server["base"] + path, method=method, data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.load(r)


def _ask(q: str, md: str) -> str:
    return q + " FAKE-ANSWER:" + base64.urlsafe_b64encode(md.encode()).decode()


def _open(ctx, server, mode="quick"):
    if server["base"] not in _ready:
        _post(server, "/api/notes", {"type": "paper", "title": "Hall thruster breathing mode",
                                     "abstract": "Breathing mode oscillations near 20 kHz in Hall thrusters, with the anode voltage."})
        _ready.add(server["base"])
    _post(server, "/api/chats/library", {}, method="DELETE")
    page = ctx.new_page()
    page.add_init_script(f"try {{ localStorage.setItem('rb.chatMode', {json.dumps(json.dumps(mode))}); }} catch (e) {{}}")
    page.goto(server["base"] + "/")
    page.wait_for_function("window.__rb && window.__rb.S && window.__rbMake && window.__rbMakeLevel && window.__rbResearch")
    page.evaluate("document.querySelector('#btn-chat').click()")
    expect(page.locator("#chat-input")).to_be_visible()
    if not page.evaluate("window.__rb.S.claudeOK"):
        page.evaluate("window.__rb.S.claudeOK = true")
    page.evaluate(f"window.__rbResearch.setMode({json.dumps(mode)})")
    return page


def _send(page, make, text):
    page.evaluate(f"window.__rbMake.set({json.dumps(make)})")
    ta = page.locator("#chat-input")
    ta.fill(text)
    ta.press("Enter")


def _done(page):
    page.wait_for_function("!window.__rb.S.chatBusy && window.__rb.S.chat.length >= 2", timeout=30000)
    return page.locator("#chat-log .msg.assistant").last


def _shot(page, el, name):
    if SHOTS:
        os.makedirs(SHOTS, exist_ok=True)
        el.screenshot(path=os.path.join(SHOTS, f"{name}-{page.context.browser.browser_type.name}.png"))


def test_quick_says_nothing(ctx, server):
    page = _open(ctx, server)
    _send(page, "chart", _ask("A chart of the breathing mode against voltage", CHART))
    msg = _done(page)
    expect(msg.locator(".msg-body")).to_contain_text("Here is the chart")
    expect(msg.locator(".msg-level")).to_have_count(0)
    expect(msg.locator(".rs-trail")).to_have_count(0)
    _shot(page, msg, "level-quick")
    page.close()


def test_reading_says_so_in_one_line(ctx, server):
    page = _open(ctx, server)
    _send(page, "page", _ask("Make an interactive page about the breathing mode", PAGE))
    msg = _done(page)
    line = msg.locator(".msg-level")
    expect(line).to_have_count(1)
    expect(line).to_have_text("Read more of your library first: An interactive page is built from your library.")
    expect(msg.locator(".rs-trail")).to_have_count(0)
    assert msg.locator(".msg-level").bounding_box()["y"] < msg.locator(".msg-body").bounding_box()["y"]
    _shot(page, msg, "level-reading")
    page.close()


def test_research_shows_its_steps_before_the_make(ctx, server):
    page = _open(ctx, server, mode="research")
    # the steps are seen while the answer is still pending, before any of it is written
    page.evaluate("""() => { window.__seen = { steps: 0, before: false };
      addEventListener('rb:stream-step', () => { const m = window.__rb.S.chat[window.__rb.S.chat.length - 1];
        window.__seen.steps++; if (m && m.pending && !m.live) window.__seen.before = true; }); }""")
    _send(page, "chart", _ask("A chart of the breathing mode against voltage", CHART))
    page.wait_for_function("window.__seen.steps > 0")
    msg = _done(page)
    seen = page.evaluate("window.__seen")
    assert seen["steps"] >= 3 and seen["before"]
    expect(msg.locator(".msg-level")).to_have_text(
        "Researched your library first: Research is on in the mode bar.")
    trail = msg.locator(".rs-trail")
    expect(trail).to_have_count(1)
    expect(trail.locator("summary")).to_contain_text(re.compile(r"Researched in \d"))
    trail.locator("summary").click()
    expect(trail.locator(".rs-step").first).to_contain_text("Searching your library")
    expect(trail.locator(".rs-step").last).to_contain_text("Building it from what was found")
    expect(msg.locator(".msg-body")).to_contain_text("Here is the chart")
    expect(page.locator(".toast", has_text="Quick mode")).to_have_count(0)
    assert page.evaluate("window.__rb.S.chat.filter((m) => m.mode === 'research').length") == 0  # one answer, not a report
    _shot(page, msg, "level-research")
    page.close()


def test_novelty_on_with_a_make_researches_and_says_so(ctx, server):
    page = _open(ctx, server, mode="novelty")
    _send(page, "diagram", _ask("A diagram of the breathing mode cycle",
                                "Here.\n\n```diagram\n{\"nodes\": [{\"id\": \"a\", \"label\": \"Ionise\"}], \"edges\": []}\n```"))
    expect(page.locator(".toast", has_text="with no novelty check")).to_have_count(1)
    msg = _done(page)
    expect(msg.locator(".msg-level")).to_contain_text("with no novelty check")
    expect(msg.locator(".rs-trail")).to_have_count(1)
    assert page.evaluate("window.__rb.S.chat.filter((m) => m.mode === 'novelty' || m.novelty).length") == 0
    page.evaluate("window.__rbResearch.setMode('quick')")
    page.close()
