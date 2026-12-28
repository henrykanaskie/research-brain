"""What you write in a paper's own panel (Your summary, Notes) belongs to the paper and goes to the AI with it. The page
says so where you write it and under the answer, and nowhere says that it stayed here (static/privacy.js, app.js
renderBodyEditor).

Run:  python -m pytest -q tests/e2e/test_paper_notes_go_along_e2e.py   (RB_E2E_SHOTS=<dir> saves screenshots)
"""
from __future__ import annotations

import json
import os
import urllib.request

import pytest

pytest.importorskip("playwright.sync_api")
from playwright.sync_api import expect  # noqa: E402

SHOTS = os.environ.get("RB_E2E_SHOTS")
LINE = "can read your summary and notes here along with the paper."


def _post(server, path, body, method="POST"):
    req = urllib.request.Request(server["base"] + path, method=method, data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.load(r)


def _shot(page, name):
    if SHOTS:
        page.wait_for_timeout(500)
        page.screenshot(path=os.path.join(SHOTS, f"{name}.png"))


def _open(ctx, server, nid=""):
    page = ctx.new_page()
    page.goto(server["base"] + "/")
    page.wait_for_function("window.__rb && window.__rb.S && window.__rb.S.nodes.size > 1 && window.__rb.S.claudeOK && window.__rbPrivacy")
    page.evaluate("localStorage.setItem('rb.chatMode', JSON.stringify('quick'))")
    if nid:
        page.evaluate("(id) => window.__rb.openNote(id, {center: true})", nid)
        expect(page.locator("#panel .section[data-sec='Notes']")).to_be_visible()
    return page


@pytest.mark.parametrize("scheme,width", [("light", 1400), ("dark", 1400), ("light", 390), ("dark", 390)])
def test_the_notes_box_of_a_paper_says_that_the_ai_can_read_it(ctx, server, scheme, width):
    paper = _post(server, "/api/notes", {"type": "paper", "title": "Hollow cathode lifetime", "abstract": "Barium loss limits it."})["id"]
    note = _post(server, "/api/notes", {"type": "note", "title": "A separate note", "body": "Mine."})["id"]
    page = _open(ctx, server)
    page.emulate_media(color_scheme=scheme)
    page.set_viewport_size({"width": width, "height": 860})
    page.evaluate("(id) => window.__rb.openNote(id, {center: true})", paper)
    line = page.locator("#panel .section[data-sec='Notes'] .goes-along")
    expect(line).to_contain_text(LINE)
    line.scroll_into_view_if_needed()
    _shot(page, f"notes-box-{scheme}-{width}")
    box, sec = line.bounding_box(), page.locator("#panel .section[data-sec='Notes']").bounding_box()
    assert box["x"] >= sec["x"] - 1 and box["x"] + box["width"] <= sec["x"] + sec["width"] + 1
    # no AI: nothing to say. It comes back with one
    page.evaluate("() => { window.__rb.S.claudeOK = false; window.__rb.applyClaude(); }")
    expect(line).to_be_hidden()
    page.evaluate("() => { window.__rb.S.claudeOK = true; window.__rb.applyClaude(); }")
    expect(line).to_be_visible()
    # a private paper keeps it here, and a separate note says for itself what it is
    page.locator("#pv-lock").click()
    expect(page.locator("#pv-lock")).to_have_text("Private")
    expect(line).to_have_count(0)
    page.evaluate("(id) => window.__rb.openNote(id, {center: true})", note)
    expect(page.locator("#panel-type")).to_contain_text("ote")
    expect(line).to_have_count(0)


def test_the_line_under_an_answer_says_that_your_notes_went_along(ctx, server):
    with_notes = _post(server, "/api/notes", {"type": "paper", "title": "Magnetic shielding of walls", "abstract": "Walls last longer.",
                                              "body": "My remark: it needs a wider channel."})["id"]
    bare = _post(server, "/api/notes", {"type": "paper", "title": "Sourdough hydration", "abstract": "Bread flour and water."})["id"]
    _post(server, "/api/notes", {"type": "note", "title": "Unrelated", "body": "Private."})
    page = _open(ctx, server, with_notes)

    def ask(page, q):
        page.locator("[data-act=ask-paper]").click()
        page.locator("#chat-input").fill(q)
        page.locator("#btn-chat-send").click()
        return page.locator("#chat-log .msg.assistant").last.locator(".msg-privacy")
    line = ask(page, "What limits the walls?")
    expect(line).to_have_text("Sent: 1 paper with your notes on it", timeout=20000)
    _shot(page, "footer-with-notes")
    page.wait_for_timeout(800)
    page.reload()  # kept with the conversation
    page.wait_for_function("window.__rb && window.__rb.S.nodes.size > 1 && window.__rb.S.claudeOK")
    page.evaluate("(id) => window.__rb.openNote(id, {center: true})", with_notes)
    page.locator("[data-act=ask-paper]").click()
    expect(page.locator("#chat-log .msg-privacy")).to_have_text("Sent: 1 paper with your notes on it")
    page = _open(ctx, server, bare)  # a paper with nothing of yours on it
    expect(ask(page, "How much water?")).to_have_text("Sent: 1 paper · Private notes not sent", timeout=20000)
    _shot(page, "footer-without-notes")


def test_the_settings_say_what_goes_with_a_paper(ctx, server):
    _post(server, "/api/notes", {"type": "note", "title": "One", "body": "x"})
    _post(server, "/api/notes", {"type": "note", "title": "Two", "body": "x"})
    page = _open(ctx, server)
    page.evaluate("window.__rbSettings.open()")
    page.locator("#library-settings .ls-search").fill("private by default")
    kinds = page.locator("#ls-privacy .pv-kinds")
    expect(kinds).to_contain_text("Notes")
    expect(kinds).not_to_contain_text("including notes on a paper")
    said = page.locator("#pv-paper-notes")
    expect(said).to_contain_text("They go to the AI with it, unless the paper is private.")
    said.scroll_into_view_if_needed()
    _shot(page, "settings")
