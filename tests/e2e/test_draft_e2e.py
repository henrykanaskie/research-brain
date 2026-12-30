"""A question being typed is kept as it is typed (static/app.js, static/viewer.html): closing the app, a crash or an
update never loses it. The owner lost a whole question when the app was closed for an update under their hands.

Run:  python -m pytest -q tests/e2e/test_draft_e2e.py
"""
from __future__ import annotations

import pytest

pytest.importorskip("playwright.sync_api")
pytest.importorskip("reportlab")
from playwright.sync_api import expect  # noqa: E402

from test_citecheck_e2e import _ask, paper  # noqa: E402,F401  (the fixture: one imported paper with a PDF)

TYPED = "How does the breathing mode depend on the\nmagnetic field near the exit"


def _chat(ctx, server):
    page = ctx.new_page()
    page.goto(server["base"] + "/")
    page.wait_for_function("window.__rb && window.__rb.S && window.RBDrafts.lib")  # (it has looked at what closed windows left)
    page.locator("#btn-chat").click()
    return page


def test_a_question_being_typed_is_back_after_the_app_is_closed(ctx, server, paper):
    page = _chat(ctx, server)
    box = page.locator("#chat-input")
    box.click()
    for i, line in enumerate(TYPED.split("\n")):
        if i:
            page.keyboard.press("Shift+Enter")
        page.keyboard.type(line)
    expect(box).to_have_value(TYPED)
    page.close()                                   # nothing is told the window is going: it was saved as typed
    page = _chat(ctx, server)
    box = page.locator("#chat-input")
    expect(box).to_have_value(TYPED)
    assert box.evaluate("(t) => t.offsetHeight >= t.scrollHeight")    # both lines show, as when it was typed
    # deleted by hand: it does not come back
    box.fill("")
    page.reload()
    page.wait_for_function("window.__rb && window.__rb.S")
    page.locator("#btn-chat").click()
    expect(page.locator("#chat-input")).to_have_value("")
    # sent: the box is empty the next time, the question is in the conversation and not in the box again
    page.locator("#chat-input").fill(_ask(f"It is on page nine [[{paper['id']}]] p. 9."))
    page.locator("#btn-chat-send").click()
    expect(page.locator("#chat-log .msg.assistant .msg-body.md:not(.chat-live) .cite").first).to_be_visible(timeout=20000)
    page.evaluate("window.__rb.persistChat()")  # (the answer shows a moment before it is kept)
    page.close()
    page = _chat(ctx, server)
    expect(page.locator("#chat-log .msg.assistant").first).to_be_visible()
    expect(page.locator("#chat-input")).to_have_value("")


def test_a_question_typed_about_a_paper_is_back_when_the_paper_is_opened_again(ctx, server, paper):
    pid = paper["id"]
    page = ctx.new_page()
    page.goto(f"{server['base']}/viewer/{pid}")
    page.locator("#tabAsk").click()
    page.locator("#askInput").click()
    page.keyboard.type("What limits the lifetime")
    page.close()
    page = ctx.new_page()
    page.goto(f"{server['base']}/viewer/{pid}")
    page.locator("#tabAsk").click()
    expect(page.locator("#askInput")).to_have_value("What limits the lifetime")
    page.locator("#askInput").fill(_ask(f"Wall erosion [[{pid}]] p. 9."))
    page.locator("#askSend").click()
    expect(page.locator("#askLog .am.ai .txt:not(.live)").last).to_be_visible(timeout=20000)
    page.reload()
    page.locator("#tabAsk").click()
    expect(page.locator("#askInput")).to_have_value("")


def test_a_question_of_a_window_that_takes_a_moment_to_go_is_back(ctx, server):
    """Closed and opened again at once, on a busy computer: the box was empty until the next start."""
    a = _chat(ctx, server)
    a.locator("#chat-input").fill("typed just before closing")
    win = a.evaluate("window.RBDrafts.win")
    holder = ctx.new_page()
    holder.goto(server["base"] + "/api/status")  # what is left of the window that goes: it holds its lock a little longer
    holder.evaluate("name => { navigator.locks.request(name, () => new Promise((r) => { window.__let = r; })); }", "rb.window." + win)
    a.close()
    for _ in range(50):
        if holder.evaluate("!!window.__let"):
            break
        holder.wait_for_timeout(100)
    page = _chat(ctx, server)
    page.wait_for_timeout(700)
    holder.evaluate("window.__let()")
    expect(page.locator("#chat-input")).to_have_value("typed just before closing", timeout=4000)
    page.locator("#chat-input").fill("")


def test_a_question_being_typed_outlives_one_sent_from_another_window(ctx, server, paper):
    a, b = _chat(ctx, server), _chat(ctx, server)
    a.locator("#chat-input").fill("a long question in the first window")
    b.locator("#chat-input").fill(_ask(f"On page nine [[{paper['id']}]] p. 9."))
    b.locator("#btn-chat-send").click()
    expect(b.locator("#chat-input")).to_have_value("")
    a.close()
    page = _chat(ctx, server)
    expect(page.locator("#chat-input")).to_have_value("a long question in the first window")
