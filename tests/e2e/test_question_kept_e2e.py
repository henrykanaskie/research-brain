"""A question is kept from the moment it is sent (static/app.js saveAsked, static/viewer.html): research brain stopping, or
the window closed, while its answer is written leaves it in its conversation, without an answer, to be asked again.

Run:  python -m pytest -q tests/e2e/test_question_kept_e2e.py
"""
from __future__ import annotations

import json
import time

import pytest

pytest.importorskip("playwright.sync_api")
pytest.importorskip("reportlab")
from playwright.sync_api import expect  # noqa: E402

from test_chat_queue_e2e import _ask, _chat  # noqa: E402
from test_citecheck_e2e import paper  # noqa: E402,F401  (the fixture: one imported paper with a PDF)
from test_data_safety_e2e import _call  # noqa: E402

Q = "A long and careful question that took minutes to write?"
NEXT = "And one that waits for its turn"
# holds what asks the AI (not what saves the conversation) until the test lets it go
HOLD = """() => {
  const real = window.fetch.bind(window), held = new Promise((r) => { window.__release = r; });
  window.fetch = async (url, opts) => { if (/\\/api\\/chat(\\/stream)?$/.test(String(url))) await held; return real(url, opts); };
}"""


def _kept(server, key="library"):
    return [(m["role"], m["content"]) for m in _call(server["base"], "GET", f"/api/chats/{key}")[1]["messages"]]


def _asked(server, key="library"):
    return [c for r, c in _kept(server, key) if r == "user"]


def _until(so, page=None):
    """On a slow computer it is saved a moment later still."""
    end = time.monotonic() + 15
    while not (is_so := so()) and time.monotonic() < end:  # (asked once: it can be so for a moment only)
        page.wait_for_timeout(100) if page else time.sleep(0.1)
    assert is_so


def _answered(page, n):
    page.wait_for_function("n => !window.__rb.S.chatBusy && window.__rb.S.chat.filter((m) => m.role === 'assistant' && !m.pending && !m.error).length === n",
                           arg=n, timeout=20000)


def _being_answered(page, server, question=Q, key="library"):
    page.evaluate(HOLD)
    _ask(page, question)
    page.wait_for_function("window.__rb.S.chatBusy")
    page.wait_for_function("async ([k, q]) => (await (await fetch('/api/chats/' + k)).json()).messages.some((m) => m.content === q)", arg=[key, question])


def test_a_question_being_answered_is_there_when_the_window_was_closed(ctx, server):
    page = _chat(ctx, server)
    _ask(page, "Before it")
    _answered(page, 1)
    _being_answered(page, server)
    # and the page knows that it is saved (until then it is in the box as well, so that it can't be lost in between)
    page.wait_for_function("q => !JSON.stringify(window.RBDrafts.get(window.RBDrafts.own('chat')) || '').includes(q)", arg=Q)
    _ask(page, NEXT)
    page.close()
    page = _chat(ctx, server)
    log = page.locator("#chat-log")
    expect(log.locator(".msg.user", has_text=Q)).to_contain_text("No answer was saved.")
    expect(log.locator(".msg-unanswered")).to_have_count(1)  # (the one before it has its answer)
    expect(page.locator("#chat-input")).to_have_value(NEXT)   # its turn had not come: it is in the box
    log.get_by_role("button", name="Ask again").click()
    _answered(page, 2)
    expect(log.locator(".msg-unanswered")).to_have_count(0)
    page.wait_for_timeout(500)
    _until(lambda: [r for r, _ in _kept(server)] == ["user", "assistant"] * 2 and _asked(server) == ["Before it", Q], page)
    expect(page.locator("#chat-input")).to_have_value(NEXT)
    page.reload()
    page.wait_for_function("window.__rb && window.__rb.S")
    page.locator("#btn-chat").click()
    expect(log.locator(".msg.assistant")).to_have_count(2)
    expect(page.locator("#chat-input")).to_have_value(NEXT)


def test_a_question_without_an_answer_is_not_told_to_the_ai_with_the_next(ctx, server):
    page = _chat(ctx, server)
    _being_answered(page, server)
    page.reload()
    page.wait_for_function("window.__rb && window.__rb.S")
    page.locator("#btn-chat").click()
    expect(page.locator(".msg-unanswered")).to_be_visible()
    with page.expect_request("**/api/chat/stream") as sent:
        _ask(page, "Another one")
    assert json.loads(sent.value.post_data)["history"] == []
    _answered(page, 1)
    expect(page.locator(".msg-unanswered")).to_have_count(1)
    page.wait_for_timeout(500)
    _until(lambda: _asked(server) == [Q, "Another one"], page)


def test_a_question_that_failed_is_kept_and_tried_again_once(ctx, server):
    page = _chat(ctx, server)
    for path in ("**/api/chat/stream", "**/api/chat"):
        page.route(path, lambda r: r.fulfill(status=500, body='{"detail": "boom"}', content_type="application/json"))
    _ask(page, Q)
    expect(page.locator("#chat-log .msg.error")).to_contain_text("boom")
    page.wait_for_timeout(500)
    _until(lambda: _kept(server) == [("user", Q)], page)
    page.unroute("**/api/chat/stream")
    page.unroute("**/api/chat")
    page.locator("#chat-log").get_by_role("button", name="Retry").click()
    _answered(page, 1)
    page.wait_for_timeout(500)
    _until(lambda: [r for r, _ in _kept(server)] == ["user", "assistant"], page)


def test_a_question_in_general_and_new_chat_after_it(ctx, server):
    page = _chat(ctx, server)
    page.locator(".chat-modes button[data-mode=general]").evaluate("b => b.click()")
    page.wait_for_function("window.__rb.S.chatGeneral")
    page.evaluate("() => { const real = window.fetch; window.fetch = (u, o) => String(u).includes('/api/general') ? new Promise(() => {}) : real(u, o); }")
    _ask(page, Q)
    page.wait_for_timeout(700)
    page.close()
    _until(lambda: _asked(server, "general") == [Q])
    page = _chat(ctx, server)
    page.locator(".chat-modes button[data-mode=general]").evaluate("b => b.click()")
    expect(page.locator(".msg-unanswered")).to_be_visible()
    page.locator("#btn-chat-clear").click()
    expect(page.locator("#chat-log .msg.user")).to_have_count(0)
    page.wait_for_timeout(500)
    _until(lambda: _asked(server, "general") == [], page)
    threads = _call(server["base"], "GET", "/api/chats")[1]
    assert [t["first"] for t in threads if t["key"].startswith("general~")] == [Q]
    expect(page.locator("#chat-input")).to_have_value("")


def test_a_question_in_each_of_two_windows_at_once(ctx, server):
    a, b = _chat(ctx, server), _chat(ctx, server)
    for p in (a, b):  # (a question asked while the last conversation is still read begins a new one)
        p.wait_for_function("performance.getEntriesByType('resource').some((e) => e.name.endsWith('/api/chats/library') && e.responseEnd)")
        p.wait_for_timeout(200)
    _being_answered(a, server, "asked in the first")
    _being_answered(b, server, "asked in the second")
    for p in (a, b):
        p.evaluate("window.__release()")
        _answered(p, 1)
        p.wait_for_timeout(500)
    _until(lambda: len(_kept(server)) == 4, b)
    kept = _kept(server)
    assert [r for r, _ in kept] == ["user", "assistant"] * 2 and sorted(_asked(server)) == ["asked in the first", "asked in the second"]
    _until(lambda: b.evaluate("window.__rb.S.chat.map((m) => m.role)") == ["user", "assistant"] * 2, b)
    expect(b.locator(".msg-unanswered")).to_have_count(0)


def test_a_question_of_a_viewer_whose_window_was_closed(ctx, server, paper):
    pid = paper["id"]
    page = ctx.new_page()
    page.goto(f"{server['base']}/viewer/{pid}")
    page.locator("#tabAsk").click()
    page.evaluate(HOLD)
    page.locator("#askInput").fill(Q)
    page.locator("#askSend").click()
    expect(page.locator("#askLog .am.wait")).to_be_visible()
    page.close()
    page = ctx.new_page()
    page.goto(f"{server['base']}/viewer/{pid}")
    page.locator("#tabAsk").click()
    expect(page.locator("#askLog .am.you")).to_contain_text("No answer was saved.")
    page.get_by_role("button", name="Ask again").click()
    expect(page.locator("#askLog .am.ai .txt:not(.live)").last).to_be_visible(timeout=20000)
    expect(page.locator("#askLog .am.you")).to_have_count(1)
    expect(page.locator("#askLog .none")).to_have_count(0)


def test_a_question_that_was_not_sent_is_in_the_box_and_not_in_the_conversation(ctx, server):
    """Held back at the plan's limit, it is back in the box: shown in the conversation as well, it was there twice."""
    page = _chat(ctx, server)
    _ask(page, "Before it")
    _answered(page, 1)
    page.route("**/api/chat/stream", lambda r: r.fulfill(status=409, content_type="application/json", body=json.dumps(
        {"detail": "held", "code": "usage_buffer", "name": "Claude", "label": "Session"})))
    _ask(page, Q)
    page.wait_for_function("async (q) => (await (await fetch('/api/chats/library')).json()).messages.some((m) => m.content === q)", arg=Q)
    page.locator(".ug-card").get_by_role("button", name="Stop").click()
    expect(page.locator("#chat-input")).to_have_value(Q)
    page.wait_for_function("async () => (await (await fetch('/api/chats/library')).json()).messages.length === 2")
    page.close()
    page = _chat(ctx, server)
    expect(page.locator("#chat-input")).to_have_value(Q)
    expect(page.locator("#chat-log .msg.user")).to_have_count(1)


def test_a_question_being_answered_in_another_window_is_not_offered_again(ctx, server):
    a = _chat(ctx, server)
    _being_answered(a, server)
    b = _chat(ctx, server)
    said = b.locator("#chat-log .msg.user", has_text=Q).locator(".msg-unanswered")
    expect(said).to_have_text("It is being answered in another window.")
    a.evaluate("window.__release()")
    _answered(b, 1)  # drawn there as it is saved
    expect(said).to_have_count(0)
    a.wait_for_timeout(500)
    _until(lambda: [r for r, _ in _kept(server)] == ["user", "assistant"], a)
    _being_answered(a, server, "One more?")
    c = _chat(ctx, server)
    expect(c.locator(".msg-unanswered")).to_have_text("It is being answered in another window.")
    a.close()  # and one whose window goes can be asked again
    expect(c.locator(".msg-unanswered")).to_contain_text("No answer was saved.")
    c.get_by_role("button", name="Ask again").click()
    _answered(c, 2)
    c.wait_for_timeout(500)
    _until(lambda: _asked(server) == [Q, "One more?"], c)


def test_a_question_about_a_paper_is_answered_in_one_window(ctx, server, paper):
    pid = paper["id"]
    a = _chat(ctx, server)
    a.evaluate("id => window.__rb.chatAboutPaper(id)", pid)
    a.wait_for_function("window.__rb.S.chatPaper")
    v = ctx.new_page()
    v.goto(f"{server['base']}/viewer/{pid}")
    v.locator("#tabAsk").click()
    v.wait_for_function("window.RBDrafts.lib")
    _being_answered(a, server, key=f"paper-{pid}")
    expect(v.locator("#askLog .none")).to_have_text("It is being answered in another window.")
    a.evaluate("window.__release()")
    expect(v.locator("#askLog .am.ai")).to_have_count(1)
    expect(v.locator("#askLog .none")).to_have_count(0)
    _answered(a, 1)
    v.evaluate(HOLD)  # and the other way round
    v.locator("#askInput").fill("Asked beside the PDF")
    v.locator("#askSend").click()
    expect(a.locator(".msg-unanswered")).to_have_text("It is being answered in another window.")
    v.evaluate("window.__release()")
    _answered(a, 2)
    expect(a.locator(".msg-unanswered")).to_have_count(0)


def test_an_answer_another_window_has_by_now_is_not_asked_for_again(ctx, server):
    a = _chat(ctx, server)
    _being_answered(a, server)
    a.close()
    b, c = _chat(ctx, server), _chat(ctx, server)
    for p in (b, c):
        expect(p.get_by_role("button", name="Ask again")).to_be_visible()
    b.get_by_role("button", name="Ask again").click()
    _answered(b, 1)
    b.wait_for_timeout(500)
    again = c.get_by_role("button", name="Ask again")
    if again.count():  # (it goes by itself once the other window's answer has come here)
        again.evaluate("(b) => b.click()")
    _answered(c, 1)
    c.wait_for_timeout(500)
    _until(lambda: [r for r, _ in _kept(server)] == ["user", "assistant"], c)


def test_questions_two_closed_windows_left_are_both_in_the_box(ctx, server):
    a, b = _chat(ctx, server), _chat(ctx, server)
    a.locator("#chat-input").fill("typed in the first")
    a.wait_for_timeout(50)
    b.locator("#chat-input").fill("typed in the second")
    b.wait_for_timeout(200)
    a.close()
    b.close()
    page = _chat(ctx, server)
    expect(page.locator("#chat-input")).to_have_value("typed in the first\n\ntyped in the second")
    page.locator("#chat-input").fill("")
    page.reload()
    page.wait_for_function("window.__rb && window.__rb.S")
    page.wait_for_timeout(700)
    expect(page.locator("#chat-input")).to_have_value("")


def test_a_question_that_could_not_be_saved_goes_to_past_chats_only(ctx, server):
    page = _chat(ctx, server)
    away = [True]
    page.route("**/api/chats/library", lambda r: r.abort() if away and r.request.method == "PUT" else r.fallback())
    _ask(page, Q)
    _answered(page, 1)
    away.clear()
    page.locator("#btn-chat-clear").click()
    expect(page.locator("#chat-log .msg.user")).to_have_count(0)
    page.wait_for_function("async () => !(await (await fetch('/api/chats/library')).json()).messages.length")
    page.reload()
    page.wait_for_function("window.__rb && window.__rb.S")
    page.wait_for_timeout(700)
    expect(page.locator("#chat-input")).to_have_value("")
    assert [t["first"] for t in _call(server["base"], "GET", "/api/chats")[1] if t["key"].startswith("library")] == [Q]


@pytest.mark.parametrize("first", ["app", "viewer"])
def test_a_question_in_the_app_and_one_beside_the_pdf_at_once(ctx, server, paper, first):
    """The one answered last wrote its own copy of the conversation over the other's."""
    pid = paper["id"]
    a = _chat(ctx, server)
    a.evaluate("id => window.__rb.chatAboutPaper(id)", pid)
    a.wait_for_function("window.__rb.S.chatPaper")
    v = ctx.new_page()
    v.goto(f"{server['base']}/viewer/{pid}")
    v.locator("#tabAsk").click()
    v.wait_for_function("window.RBDrafts.lib")
    v.evaluate(HOLD)
    _being_answered(a, server, "asked in the app", key=f"paper-{pid}")
    v.locator("#askInput").fill("asked beside the PDF")
    v.locator("#askSend").click()
    expect(v.locator("#askLog .am.you")).to_have_count(2)
    done = {"app": lambda: _answered(a, 1), "viewer": lambda: v.wait_for_function("!document.querySelector('#askLog .txt.live') && document.querySelectorAll('#askLog .am.ai').length >= 1")}
    for name in (first, "viewer" if first == "app" else "app"):
        {"app": a, "viewer": v}[name].evaluate("window.__release()")
        if name == first:
            done[name]()
    whole = [["user", "asked in the app"], ["assistant", ""], ["user", "asked beside the PDF"], ["assistant", ""]]
    _until(lambda: [[r, c if r == "user" else ""] for r, c in _kept(server, f"paper-{pid}")] == whole, v)
    expect(v.locator("#askLog .am.you")).to_have_count(2)  # and both windows show all of it, each answer under its question
    expect(v.locator("#askLog .am.ai")).to_have_count(2)
    a.wait_for_function("window.__rb.S.chat.length === 4 && !window.__rb.S.chat.some((m) => m.pending)")
    assert a.evaluate("window.__rb.S.chat.map((m) => [m.role, m.role === 'user' ? m.content : ''])") == whole
    expect(a.locator("#chat-log .msg.user")).to_have_count(2)
