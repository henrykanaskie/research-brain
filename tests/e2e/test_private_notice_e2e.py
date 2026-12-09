"""An answer written without private notes that matched says so under it (app/private_notice.py,
static/privacy.js withheldLine): how many were not sent, each by its title (a button that opens the note), and how
to share one. The line stays when the conversation is opened again, and an answer nothing private matched has none.

The fake AI answers with the Markdown the question carries (FAKE-ANSWER, app/claude_cli.py _fake).

Run:  python -m pytest -q tests/e2e/test_private_notice_e2e.py   (RB_E2E_SHOTS=<dir> saves screenshots)
"""
from __future__ import annotations

import base64
import json
import os
import urllib.request

import pytest

pytest.importorskip("playwright.sync_api")
from playwright.sync_api import expect  # noqa: E402

SHOTS = os.environ.get("RB_E2E_SHOTS")
TITLE = "Wombat lattice solver notes"


def _post(server, path, body):
    req = urllib.request.Request(server["base"] + path, method="POST", data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.load(r)


def _ask(q: str, md: str) -> str:
    return q + " FAKE-ANSWER:" + base64.urlsafe_b64encode(md.encode()).decode()


def test_the_answer_says_which_private_notes_were_not_sent(ctx, server):
    note = _post(server, "/api/notes", {"type": "note", "title": TITLE,
                                        "body": "The wombat lattice solver uses a staggered grid and a pressure correction step."})
    assert note.get("private") is True  # notes are private by default
    page = ctx.new_page()
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(server["base"] + "/")
    page.wait_for_function("window.__rb && window.__rb.S && window.__rbPrivacy && !!window.__rbPrivacy.withheldLine")
    page.evaluate("localStorage.setItem('rb.chatMode', JSON.stringify('quick'))")
    page.locator("#btn-chat").click()

    page.locator("#chat-input").fill(_ask("Summarise my notes on the wombat lattice solver.", "Here is a general answer."))
    page.locator("#btn-chat-send").click()
    msg = page.locator("#chat-log .msg.assistant").last
    line = msg.locator(".msg-withheld")
    expect(line).to_be_visible(timeout=20000)
    text = line.inner_text()
    assert "Not shared" in text and "1 private note that matches this question was not sent to" in text
    assert "click the lock in its header" in text
    expect(line.locator("button", has_text=TITLE)).to_be_visible()
    if SHOTS:
        page.screenshot(path=os.path.join(SHOTS, "private-notice.png"))

    # an answer nothing private matched has no such line
    page.locator("#chat-input").fill(_ask("What is the capital of France?", "Paris."))
    page.locator("#btn-chat-send").click()
    expect(page.locator("#chat-log .msg.assistant")).to_have_count(2, timeout=20000)
    last = page.locator("#chat-log .msg.assistant").last
    expect(last.locator(".msg-body.md:not(.chat-live)")).to_contain_text("Paris", timeout=20000)
    expect(last.locator(".msg-withheld")).to_have_count(0)

    # the line is kept with the conversation
    page.wait_for_timeout(1200)
    page.reload()
    page.wait_for_function("window.__rb && window.__rb.S && window.__rbPrivacy")
    page.locator("#btn-chat").click()
    kept = page.locator("#chat-log .msg.assistant .msg-withheld")
    expect(kept).to_have_count(1, timeout=20000)
    # its button opens the note
    kept.locator("button", has_text=TITLE).click()
    page.wait_for_function("(id) => window.__rb.S.selected === id || document.body.innerText.includes('Wombat lattice')", arg=note["id"])
    assert errors == []
