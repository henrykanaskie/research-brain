"""Long conversations (static/compact.js, app/compaction.py), in Chromium and WebKit: near what the AI can hold a
quiet notice offers to compact (Not now waits until it is 25% bigger); the review sheet shows the AI's draft, which
you edit, and the older messages to keep word for word; after compacting every message stays on screen with a
divider, Undo works until the next message, and the server sends the summary from then on. At the hard limit the
question isn't sent until you choose (Send anyway sends it with long_ok).

Run:  python -m pytest -q tests/e2e/test_compact_e2e.py
"""
from __future__ import annotations

import json
import urllib.request

import pytest

pytest.importorskip("playwright.sync_api")
from playwright.sync_api import expect, sync_playwright  # noqa: E402

from rb_testserver import run_server  # noqa: E402


@pytest.fixture(scope="module")
def srv(tmp_path_factory):
    vault = tmp_path_factory.mktemp("compact") / "vault"
    with run_server(vault, env={"RB_WATCH": "0", "RB_CITES_ON_IMPORT": "0", "RB_FAKE_STREAM_DELAY": "0"}) as s:
        req = urllib.request.Request(s.base + "/api/notes", method="POST", headers={"Content-Type": "application/json"},
                                     data=json.dumps({"type": "note", "title": "Iodine lines", "body": "Line ratios."}).encode())
        urllib.request.urlopen(req, timeout=30).close()
        yield s


@pytest.fixture(scope="module", params=["chromium", "webkit"])
def engine(request):
    with sync_playwright() as pw:
        try:
            b = getattr(pw, request.param).launch()
        except Exception as e:  # noqa: BLE001
            pytest.skip(f"no {request.param} for Playwright: {str(e).splitlines()[0]}")
        yield b
        b.close()


@pytest.fixture()
def page(engine, srv):
    ctx = engine.new_context(viewport={"width": 1300, "height": 900}, service_workers="block", bypass_csp=True)
    ctx.set_default_timeout(15_000)
    p = ctx.new_page()
    p.errors = []
    p.on("pageerror", lambda e: p.errors.append(str(e)))
    p.goto(srv.base + "/")
    p.wait_for_function("window.__rb && window.__rb.S && window.__rbCompact")
    p.evaluate("localStorage.setItem('rb.chatMode', JSON.stringify('quick'))")
    p.locator("#btn-chat").click()
    expect(p.locator("#chat")).to_be_visible()
    # a fresh conversation for each test (the server keeps compactions per conversation)
    p.evaluate("fetch('/api/chats/library', { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ messages: [] }) })")
    yield p
    ctx.close()


def _conversation(page, n=6):
    page.evaluate("""(n) => {
      const S = window.__rb.S, m = [];
      for (let k = 0; k < n; k++) {
        m.push({ role: 'user', content: k ? `Question ${k} about OLDFACT-${k}` : 'My thruster runs at PINNED-ONE 250 V.' });
        m.push({ role: 'assistant', content: `Answer ${k}: the ratio is 0.${k}.` });
      }
      S.chat = m; window.__rb.renderChat();
    }""", n)


def _size(page, tokens, window=200000, **kw):
    page.evaluate("""([t, w, kw]) => window.dispatchEvent(new CustomEvent('rb:conversation', { detail: Object.assign(
      { tokens: t, window: w, soft: Math.round(w * 0.75), hard: Math.round(w * 0.9), level: 'default',
        over_soft: t >= w * 0.75, over_hard: t >= w * 0.9, compacted: 0, can_undo: false }, kw) }))""", [tokens, window, kw])


def test_notice_review_compact_divider_and_undo(page, srv):
    _conversation(page, 6)
    # a part of an older answer pinned in the chat (right-click › Pin this part): one you come back to
    page.evaluate("() => { window.__rb.S.chat[3].pin = { b: 0 }; window.__rb.renderChat(); }")
    notice = page.locator(".cmp-notice")
    _size(page, 100_000)
    expect(notice).to_be_hidden()  # half of what it can hold: nothing to say
    _size(page, 160_000)
    expect(notice).to_be_visible()
    expect(notice).to_contain_text("160k of the 200k tokens")
    notice.get_by_role("button", name="Not now").click()
    expect(notice).to_be_hidden()
    _size(page, 190_000)  # less than 25% bigger: still quiet
    expect(notice).to_be_hidden()
    _size(page, 201_000, 400_000, over_soft=True)  # well past it
    expect(notice).to_be_visible()
    notice.get_by_role("button", name="Review and compact").click()
    card = page.locator(".cmp-card")
    expect(card).to_be_visible()
    ta = card.locator("textarea.cmp-summary")
    expect(ta).to_be_enabled()
    expect(ta).not_to_have_value("")  # the AI's draft (the fake answers with its stock text)
    msgs = card.locator(".cmp-msg")
    expect(msgs).to_have_count(6)  # 12 messages, the last 3 exchanges stay: 6 older ones
    # the pinned one is kept word for word without being asked (it was summarised away: "a message that I was coming
    # back to and had pinned was compacted"); the others are not
    expect(msgs.nth(3).locator("input")).to_be_checked()
    expect(msgs.nth(3).locator(".cmp-role")).to_contain_text("pinned")
    expect(msgs.nth(2).locator("input")).not_to_be_checked()
    ta.fill("- E2E-SUMMARY: the ratio rises with voltage.")
    msgs.first.locator("input").check()
    expect(card.locator(".cmp-size")).to_contain_text("becomes about")
    card.get_by_role("button", name="Compact", exact=True).click()
    expect(card).to_be_hidden()
    expect(page.locator("#chat-log .cmp-divider")).to_have_count(1)
    expect(page.locator("#chat-log .msg")).to_have_count(12)  # every message stays on screen
    # the divider sits before the first message still sent in full (message 6: the 4th exchange's question)
    assert page.evaluate("(() => { const d = document.querySelector('#chat-log .cmp-divider'); return d.nextElementSibling.dataset.mi; })()") == "6"
    loc = json.load(urllib.request.urlopen(urllib.request.Request(
        srv.base + "/api/chats/library/compact/locate", method="POST", headers={"Content-Type": "application/json"},
        data=json.dumps({"history": page.evaluate("window.__rb.chatHistory()")}).encode())))
    assert loc["compacted"] == 6 and loc["pinned"] == [0, 3] and loc["summary"].startswith("- E2E-SUMMARY")
    expect(notice).to_contain_text("now summarised")
    # pinned after compacting (right-click › Pin this part, above the divider): sent word for word again
    page.locator("#chat-log .msg").nth(5).locator(".msg-body").click(button="right")
    page.locator(".node-menu .menu-item", has_text="Pin this part").click()
    expect(page.locator("#chat-pins .chat-pin")).to_have_count(2)
    page.wait_for_timeout(400)
    loc = json.load(urllib.request.urlopen(urllib.request.Request(
        srv.base + "/api/chats/library/compact/locate", method="POST", headers={"Content-Type": "application/json"},
        data=json.dumps({"history": page.evaluate("window.__rb.chatHistory()")}).encode())))
    assert loc["pinned"] == [0, 3, 5] and loc["can_undo"]
    notice.get_by_role("button", name="Undo").click()
    expect(page.locator("#chat-log .cmp-divider")).to_have_count(0)
    expect(page.locator("#chat-log .msg")).to_have_count(12)
    assert not page.errors


def test_after_compacting_the_next_message_uses_it_and_undo_goes(page, srv):
    _conversation(page, 6)
    page.evaluate("window.__rbCompact.review({})")
    card = page.locator(".cmp-card")
    expect(card.locator("textarea.cmp-summary")).to_be_enabled()
    card.locator("textarea.cmp-summary").fill("- SENT-SUMMARY")
    card.get_by_role("button", name="Compact", exact=True).click()
    expect(page.locator("#chat-log .cmp-divider")).to_have_count(1)
    got = []
    page.on("request", lambda r: got.append(r.post_data) if r.url.endswith("/api/chat/stream") else None)
    page.locator("#chat-input").fill("And at 300 V?")
    page.keyboard.press("Enter")
    page.wait_for_function("() => !window.__rb.S.chatBusy && window.__rb.S.chat.length === 14", timeout=20_000)
    body = json.loads(got[-1])
    assert len(body["history"]) == 12  # the page still sends what you see; the server applies the summary
    assert page.evaluate("window.__rbCompact.last.compacted") == 6  # and says it did
    expect(page.locator(".cmp-notice")).to_be_hidden()  # no undo once a message has used it
    expect(page.locator("#chat-log .cmp-divider")).to_have_count(1)


def test_at_the_hard_limit_the_question_waits_for_your_choice(page, srv):
    _conversation(page, 6)
    calls = []

    def route(r):
        body = json.loads(r.request.post_data or "{}")
        calls.append(body)
        if not body.get("long_ok"):
            r.fulfill(status=409, content_type="application/json", body=json.dumps({
                "detail": "This conversation is nearly as long as the AI can hold.", "code": "compact_required",
                "tokens": 185000, "window": 200000, "soft": 150000, "hard": 180000, "over_soft": True, "over_hard": True,
                "compacted": 0, "can_undo": False, "level": "default"}))
        else:
            r.continue_()
    page.route("**/api/chat/stream", route)
    page.locator("#chat-input").fill("One more question")
    page.keyboard.press("Enter")
    card = page.locator(".cmp-card")
    expect(card).to_be_visible()
    expect(card).to_contain_text("nearly as long as the AI can hold")
    assert page.evaluate("window.__rb.S.chat.length") == 12  # the question wasn't added (nothing went out)
    card.get_by_role("button", name="Send anyway").click()
    try:
        page.wait_for_function("() => !window.__rb.S.chatBusy && window.__rb.S.chat.length === 14", timeout=20_000)
    except Exception as e:  # noqa: BLE001  (WebKit, once, in a full run on a busy Mac: not answered; cause not found)
        # what the page and the requests were doing, so the next failure says why: was the question sent (calls),
        # is an answer still being written (busy, the last messages), did the page say something (toasts, errors)
        state = page.evaluate("""() => { const S = window.__rb.S; return { busy: S.chatBusy, length: S.chat.length,
          last: S.chat.slice(-3).map((m) => ({ role: m.role, pending: !!m.pending, error: !!m.error, failed: !!m.failed,
            live: (m.live || '').length, content: String(m.content || '').slice(0, 120) })),
          toasts: [...document.querySelectorAll('.toast')].map((t) => t.textContent.slice(0, 160)),
          card: !!document.querySelector('.cmp-card'), queued: (S.chatQueue || []).length,
          input: document.querySelector('#chat-input').value }; }""")
        raise AssertionError(f"Send anyway was not answered in 20 s: {state}; requests to /api/chat/stream: "
                             f"{[(c.get('question'), c.get('long_ok'), len(c.get('history') or [])) for c in calls]}; "
                             f"page errors {page.errors}") from e
    assert calls[-1]["long_ok"] is True and calls[-1]["question"] == "One more question"
    # Cancel puts the question back in the box
    page.locator("#chat-input").fill("Another one")
    page.keyboard.press("Enter")  # long_ok isn't remembered: asked again
    expect(card).to_be_visible()
    card.get_by_role("button", name="Cancel").click()
    expect(page.locator("#chat-input")).to_have_value("Another one")


def test_compact_any_time_from_the_header_with_its_size_bar(page, srv):
    """Compacting doesn't wait for the limit: the chat header's Compact button is there in any conversation. It
    explains itself while there's nothing to compact, opens the review once there is (the AI's draft, edit, keep
    word for word), and its thin bar shows how much of what the AI can hold the conversation uses."""
    btn = page.locator("#chat .ch-tools #btn-chat-compact")
    expect(btn).to_be_visible()
    page.wait_for_timeout(1000)  # the chat panel slides in
    _conversation(page, 2)  # too short: the last 3 exchanges always stay in full
    expect(btn).to_have_class(__import__("re").compile(r"\boff\b"))
    expect(btn).to_have_attribute("title", __import__("re").compile("Nothing to compact yet"))
    btn.click(force=True)  # aria-disabled (unavailable, for screen readers too); a click still says why
    expect(page.locator(".toast", has_text="Nothing to compact yet")).to_be_visible()
    expect(page.locator(".cmp-card")).to_have_count(0)

    _conversation(page, 6)
    expect(btn).not_to_have_class(__import__("re").compile(r"\boff\b"))
    # the size bar: from the server's report for this conversation, then from each stream's report
    expect(btn).to_have_attribute("title", __import__("re").compile(r"% of what .* can hold"))
    _size(page, 100000)
    assert page.evaluate("document.querySelector('#btn-chat-compact .cmp-fill').style.width") == "50%"
    # the bar is drawn on the button, not along the bottom of the whole chat panel
    assert page.evaluate("""() => { const b = document.querySelector('#btn-chat-compact').getBoundingClientRect(),
      m = document.querySelector('#btn-chat-compact .cmp-meter').getBoundingClientRect();
      return m.width > 0 && m.left >= b.left && m.right <= b.right && m.top >= b.top && m.bottom <= b.bottom; }""")
    assert "50% of what" in btn.get_attribute("title")
    _size(page, 160000)
    expect(btn).to_have_class(__import__("re").compile(r"\bwarm\b"))  # past the suggestion point: the warning colour

    btn.click()
    card = page.locator(".cmp-card")
    expect(card).to_be_visible()
    summary = card.locator("textarea.cmp-summary")
    expect(summary).not_to_have_value("")  # the AI's draft (the fake AI here)
    summary.fill("- HEADER-SUMMARY: the ratio rises with voltage.")
    card.locator(".cmp-msg input").first.check()  # keep the first message word for word
    card.get_by_role("button", name="Compact", exact=True).click()
    expect(card).to_have_count(0)
    expect(page.locator("#chat-log .cmp-divider")).to_have_count(1)
    expect(page.locator("#chat-log .msg")).to_have_count(12)  # every message stays on screen
    expect(btn).to_have_class(__import__("re").compile(r"\boff\b"))  # nothing more to compact now
    page.locator(".cmp-notice").get_by_role("button", name="Undo").click()
    expect(page.locator("#chat-log .cmp-divider")).to_have_count(0)
    expect(btn).not_to_have_class(__import__("re").compile(r"\boff\b"))
    assert not page.errors


def test_compact_is_in_the_command_palette(page, srv):
    _conversation(page, 6)
    page.wait_for_function("window.__rbCompact.state.canCompact")
    assert page.evaluate("!!window.RB.commands.get('chat.compact')")
    page.evaluate("window.RB.commands.run('chat.compact')")
    expect(page.locator(".cmp-card")).to_be_visible()
