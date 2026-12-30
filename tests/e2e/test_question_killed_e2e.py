"""A question that is being answered when research brain is killed (test_question_kept_e2e.py has the closed window).

Run:  python -m pytest -q tests/e2e/test_question_killed_e2e.py
"""
from __future__ import annotations

import pytest

pytest.importorskip("playwright.sync_api")
from playwright.sync_api import expect  # noqa: E402

from test_chat_queue_e2e import _ask, _chat  # noqa: E402
from test_note_draft_e2e import pytestmark, server  # noqa: E402,F401  (the fixture: research brain at one address, which can stop)
from test_question_kept_e2e import HOLD, NEXT, Q, _answered, _asked, _being_answered  # noqa: E402


def test_a_question_is_there_after_research_brain_was_killed(ctx, server):
    page = _chat(ctx, server)
    _being_answered(page, server)
    _ask(page, NEXT)
    server.crash()
    page.evaluate("window.__release()")
    expect(page.locator("#chat-log .msg.error")).to_contain_text("Open it again")
    expect(page.locator("#chat-input")).to_have_value(NEXT)
    page.wait_for_timeout(500)
    expect(page.locator(".toast", has_text="Open it again")).to_have_count(0)  # said once, under the question
    server.start()
    page.reload()
    page.wait_for_function("window.__rb && window.__rb.S")
    page.locator("#btn-chat").click()
    expect(page.locator("#chat-log .msg.user", has_text=Q)).to_contain_text("No answer was saved.")
    expect(page.locator("#chat-input")).to_have_value(NEXT)


def test_a_question_that_could_not_be_saved_is_back_in_the_box(ctx, server):
    page = _chat(ctx, server)
    gone = [True]
    page.route("**/api/chats/library", lambda r: r.abort() if gone[0] else r.fallback())
    page.evaluate(HOLD)
    _ask(page, Q)
    page.wait_for_function("window.__rb.S.chatBusy")
    server.crash()
    page.evaluate("window.__release()")
    expect(page.locator("#chat-log .msg.error")).to_be_visible()
    server.start()
    gone[0] = False
    page.reload()
    page.wait_for_function("window.__rb && window.__rb.S")
    page.locator("#btn-chat").click()
    expect(page.locator("#chat-input")).to_have_value(Q)


def test_a_question_is_asked_again_in_the_window_that_stayed_open(ctx, server):
    page = _chat(ctx, server)
    _being_answered(page, server)
    server.crash()
    page.evaluate("window.__release()")
    expect(page.locator("#chat-log .msg.error")).to_be_visible()
    server.start()
    page.evaluate("window.__rb.loadStatus()")
    page.locator("#chat-log").get_by_role("button", name="Retry").click()
    _answered(page, 1)
    page.wait_for_timeout(500)
    assert _asked(server) == [Q]
    page.reload()
    page.wait_for_function("window.__rb && window.__rb.S")
    page.locator("#btn-chat").click()
    expect(page.locator("#chat-log .msg.assistant")).to_have_count(1)
    expect(page.locator("#chat-input")).to_have_value("")
