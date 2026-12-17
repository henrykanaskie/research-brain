"""Pinning a part of the chat (static/app.js paintChatMarks): right-click a part of an answer › Pin this part. It
is listed above the chat from then on; a click there brings that part back to the top of the chat however far the
conversation has gone on, and × unpins. Pins are kept with the conversation.

The fake AI answers with the Markdown the question carries (FAKE-ANSWER, app/claude_cli.py _fake).

Run:  python -m pytest -q tests/e2e/test_chat_pins_e2e.py   (RB_E2E_SHOTS=<dir> saves a screenshot)
"""
from __future__ import annotations

import base64
import os

import pytest

pytest.importorskip("playwright.sync_api")
from playwright.sync_api import expect  # noqa: E402

from test_e2e import api, clear_vault  # noqa: E402

SHOTS = os.environ.get("RB_E2E_SHOTS")


def _send(page, md, last):
    q = "Tell me about quokkas. FAKE-ANSWER:" + base64.urlsafe_b64encode(md.encode()).decode()
    page.locator("#chat-input").fill(q)
    page.locator("#btn-chat-send").click()
    msg = page.locator("#chat-log .msg.assistant").last
    expect(msg.locator(".msg-body.md:not(.chat-live)")).to_contain_text(last, timeout=20000)
    return msg


def _top_in_log(page, loc):
    return loc.bounding_box()["y"] - page.locator("#chat-log").bounding_box()["y"]


def test_pin_a_part_of_the_chat_and_come_back_to_it_with_one_click(ctx, server):
    clear_vault(server)
    api(server, "POST", "/api/notes", {"type": "paper", "title": "Quokka resonance in hollow cathodes",
                                       "abstract": "quokka resonance hollow cathode coupling"})
    page = ctx.new_page()
    page.errors = []
    page.on("pageerror", lambda e: page.errors.append(str(e)))
    page.goto(server["base"] + "/")
    page.wait_for_function("window.__rb && window.__rb.S")
    page.evaluate("localStorage.setItem('rb.chatMode', JSON.stringify('quick'))")
    page.locator("#btn-chat").click()
    pins = page.locator("#chat-pins")
    expect(pins).to_be_hidden()

    _send(page, "\n\n".join(f"First answer, paragraph {i}: quokkas resonate." for i in range(1, 31)), "paragraph 30")
    first = page.locator("#chat-log .msg.assistant").first
    part = first.locator(".msg-body > p", has_text="paragraph 7:")
    part.scroll_into_view_if_needed()
    part.click(button="right")
    page.locator(".node-menu .menu-item", has_text="Pin this part").click()
    expect(pins).to_be_visible()
    expect(pins.locator(".chat-pin")).to_have_count(1)
    expect(pins.locator(".chat-pin-go")).to_contain_text("First answer, paragraph 7")
    expect(part).to_have_attribute("data-pinned", "1")

    # the conversation goes on: the pinned part is far above
    _send(page, "\n\n".join(f"Second answer, paragraph {i}: more on quokkas." for i in range(1, 31)), "paragraph 30")
    _send(page, "\n\n".join(f"Third answer, paragraph {i}: still quokkas." for i in range(1, 31)), "paragraph 30")
    assert _top_in_log(page, part) < -200
    pins.locator(".chat-pin-go").click()
    page.wait_for_timeout(300)
    assert 0 <= _top_in_log(page, part) < 60, _top_in_log(page, part)
    page.wait_for_timeout(1200)  # and it stays: nothing pulls the chat back down
    assert 0 <= _top_in_log(page, part) < 60
    if SHOTS:
        page.screenshot(path=f"{SHOTS}/chat-pins.png")

    # right-click another part of the same answer: the pin moves there; on the pinned part: only Unpin
    other = first.locator(".msg-body > p", has_text="paragraph 3:")
    other.click(button="right")
    menu = page.locator(".node-menu")
    expect(menu.locator(".menu-item", has_text="Unpin")).to_be_visible()
    menu.locator(".menu-item", has_text="Move the pin here").click()
    expect(pins.locator(".chat-pin-go")).to_contain_text("First answer, paragraph 3")
    expect(pins.locator(".chat-pin")).to_have_count(1)

    # kept with the conversation
    page.wait_for_timeout(500)
    page.reload()
    page.wait_for_function("window.__rb && window.__rb.S")
    page.locator("#btn-chat").click()
    pins = page.locator("#chat-pins")
    expect(pins.locator(".chat-pin-go")).to_contain_text("First answer, paragraph 3", timeout=15000)
    pins.locator(".chat-pin-go").click()
    page.wait_for_timeout(300)
    again = page.locator("#chat-log .msg.assistant").first.locator(".msg-body > p", has_text="paragraph 3:")
    assert 0 <= _top_in_log(page, again) < 60

    pins.locator(".chat-pin-x").click()
    expect(pins).to_be_hidden()
    expect(page.locator("#chat-log [data-pinned]")).to_have_count(0)
    assert not page.errors, page.errors
