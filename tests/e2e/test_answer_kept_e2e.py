"""An answer that was shown is kept, also when its window is closed before it was saved with its conversation (static/app.js
keepAnswer).

Run:  python -m pytest -q tests/e2e/test_answer_kept_e2e.py
"""
from __future__ import annotations

import pytest

pytest.importorskip("playwright.sync_api")
from playwright.sync_api import expect  # noqa: E402

from test_chat_queue_e2e import _ask, _chat  # noqa: E402
from test_data_safety_e2e import _call  # noqa: E402
from test_question_kept_e2e import HOLD, Q, _answered, _asked, _kept, _until  # noqa: E402

# saves of the conversation that hold an answer (or all of them) never leave the window
NO_SAVE = """(all) => {
  const real = window.fetch.bind(window);
  window.fetch = (url, opts) => (opts && opts.method === 'PUT' && String(url).includes('/api/chats/') && (all || opts.body.includes('"assistant"'))
    ? new Promise(() => {}) : real(url, opts));
}"""
KEPT = "() => Object.keys(localStorage).filter((k) => k.includes('/answer.')).length"


def _shown_not_saved(ctx, server, question=Q, all_saves=False):
    """A window that shows the answer to `question`, which is not saved. Returns it and the answer."""
    page = _chat(ctx, server)
    page.evaluate(NO_SAVE, all_saves)
    _ask(page, question)
    _answered(page, 1)
    return page, page.evaluate("window.__rb.S.chat.find((m) => m.role === 'assistant').content")


@pytest.mark.parametrize("question_saved", [True, False])
def test_an_answer_is_there_when_the_window_was_closed_before_it_was_saved(ctx, server, question_saved):
    page, answer = _shown_not_saved(ctx, server, all_saves=not question_saved)
    _until(lambda: _asked(server) == ([Q] if question_saved else []), page)
    page.close()
    page = _chat(ctx, server)
    log = page.locator("#chat-log")
    expect(log.locator(".msg.assistant")).to_have_count(1)
    expect(log.locator(".msg.user")).to_have_count(1)
    expect(log.locator(".msg-unanswered")).to_have_count(0)
    expect(page.locator("#chat-input")).to_have_value("")
    assert _kept(server) == [("user", Q), ("assistant", answer)]
    _ask(page, "And after it?")
    _answered(page, 2)
    _until(lambda: [r for r, _ in _kept(server)] == ["user", "assistant"] * 2, page)
    page.wait_for_function("() => !(" + KEPT + ")()")   # nothing of it stays in the browser


def test_an_answer_is_kept_while_its_last_words_are_still_being_drawn(ctx, server):
    page = _chat(ctx, server)
    page.evaluate("window.requestAnimationFrame = () => 1")  # what has arrived is not drawn to its end
    _ask(page, Q)
    page.wait_for_function(KEPT)
    page.close()
    page = _chat(ctx, server)
    expect(page.locator("#chat-log .msg.assistant")).to_have_count(1)
    expect(page.locator(".msg-unanswered")).to_have_count(0)


def test_an_answer_that_was_saved_is_there_once(ctx, server):
    page = _chat(ctx, server)
    _ask(page, Q)
    _answered(page, 1)
    _until(lambda: len(_kept(server)) == 2, page)
    page.close()
    page = _chat(ctx, server)
    expect(page.locator("#chat-log .msg.assistant")).to_have_count(1)
    page.wait_for_timeout(500)
    assert len(_kept(server)) == 2 and page.evaluate(KEPT) == 0


def test_an_answer_of_a_conversation_deleted_since_does_not_come_back(ctx, server):
    page, _ = _shown_not_saved(ctx, server)
    _until(lambda: _asked(server) == [Q], page)
    page.close()
    assert _call(server["base"], "DELETE", "/api/chats/library")[0] == 200
    page = _chat(ctx, server)
    page.wait_for_timeout(700)
    expect(page.locator("#chat-log .msg.user")).to_have_count(0)
    assert _kept(server) == [] and page.evaluate(KEPT) == 0


def test_deleting_or_leaving_the_conversation_here_forgets_it_too(ctx, server):
    page, _ = _shown_not_saved(ctx, server)
    assert page.evaluate(KEPT) == 1
    page.evaluate("document.querySelector('#btn-chat-history').click()")
    page.locator(".pc-row.now .pc-del").click()
    expect(page.locator("#chat-log .msg.user")).to_have_count(0)
    assert page.evaluate(KEPT) == 0
    page.close()
    page = _chat(ctx, server)
    page.wait_for_timeout(700)
    expect(page.locator("#chat-log .msg.user")).to_have_count(0)


def test_an_answer_goes_to_the_other_window_when_its_own_is_closed(ctx, server):
    a = _chat(ctx, server)
    a.evaluate(HOLD)
    _ask(a, Q)
    _until(lambda: _asked(server) == [Q], a)
    b = _chat(ctx, server)
    expect(b.locator(".msg-unanswered")).to_have_text("It is being answered in another window.")
    a.evaluate(NO_SAVE, False)
    a.evaluate("window.__release()")
    _answered(a, 1)
    a.close()
    _answered(b, 1)
    expect(b.locator(".msg-unanswered")).to_have_count(0)
    _until(lambda: [r for r, _ in _kept(server)] == ["user", "assistant"], b)
    c = _chat(ctx, server)
    expect(c.locator("#chat-log .msg.assistant")).to_have_count(1)


def test_an_answer_of_an_open_window_is_left_to_it(ctx, server):
    a, _ = _shown_not_saved(ctx, server)
    _until(lambda: _asked(server) == [Q], a)
    b = _chat(ctx, server)
    b.wait_for_timeout(2500)  # (a window counts as just closed for 2 seconds)
    assert a.evaluate(KEPT) == 1 and _kept(server) == [("user", Q)]
