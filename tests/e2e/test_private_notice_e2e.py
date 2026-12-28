"""An answer written without private notes that matched says so under it (app/private_notice.py,
static/privacy.js withheldLine): how many were not sent, each by its title (a button that opens the note), and how
to share one. The line stays when the conversation is opened again, and an answer nothing private matched has none.

The fake AI answers with the Markdown the question carries (FAKE-ANSWER, app/claude_cli.py _fake).

Chromium and WebKit. Also: "my notes" with nothing that matches says the notes are private (and names none), and the
conversation written out for another AI (Hand off) carries no title or id of a private note.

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
_made: dict = {}  # the server's base -> the private note (both browsers use one library)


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


# /api/graph (the library) answers the page only once the conversation's "Not shared" lines are drawn; what the page
# had then (notes in the library, title buttons in the lines) is kept in <html data-drawn-without>
LIBRARY_AFTER_CHAT = """(() => {
  const f = window.fetch;
  const drawn = () => new Promise((ok) => { const t0 = Date.now(); (function look() {
    if (document.querySelectorAll('#chat-log .msg-withheld').length >= 2 || Date.now() - t0 > 20000) {
      document.documentElement.dataset.drawnWithout = `${window.__rb.S.nodes.size} notes, ${document.querySelectorAll('#chat-log .msg-withheld button').length} buttons`;
      ok();
    } else setTimeout(look, 50); })(); });
  window.fetch = function (u) {
    const p = f.apply(this, arguments);
    return String(u).includes('/api/graph') ? p.then((r) => drawn().then(() => r)) : p;
  };
})()"""


def _ask(q: str, md: str) -> str:
    return q + " FAKE-ANSWER:" + base64.urlsafe_b64encode(md.encode()).decode()


def test_the_answer_says_which_private_notes_were_not_sent(ctx, server):
    note = _made.get(server["base"]) or _post(server, "/api/notes", {
        "type": "note", "title": TITLE, "body": "The wombat lattice solver uses a staggered grid and a pressure correction step."})
    assert note.get("private") is True  # notes are private by default
    if server["base"] in _made:  # the second browser: the first one's conversation is not this one's
        _post(server, "/api/chats/library", {}, method="DELETE")
    _made[server["base"]] = note
    name = ctx.browser.browser_type.name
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
        page.screenshot(path=os.path.join(SHOTS, f"private-notice-{name}.png"))

    # an answer nothing private matched has no such line
    page.locator("#chat-input").fill(_ask("What is the capital of France?", "Paris."))
    page.locator("#btn-chat-send").click()
    expect(page.locator("#chat-log .msg.assistant")).to_have_count(2, timeout=20000)
    last = page.locator("#chat-log .msg.assistant").last
    expect(last.locator(".msg-body.md:not(.chat-live)")).to_contain_text("Paris", timeout=20000)
    expect(last.locator(".msg-withheld")).to_have_count(0)

    # "my notes" and nothing that matches: the notes are private, and none is named
    page.locator("#chat-input").fill(_ask("Summarise my notes on medieval bread prices.", "A general answer."))
    page.locator("#btn-chat-send").click()
    expect(page.locator("#chat-log .msg.assistant")).to_have_count(3, timeout=20000)
    none = page.locator("#chat-log .msg.assistant").last.locator(".msg-withheld")
    expect(none).to_contain_text("Your notes are private, so none were sent to", timeout=20000)
    expect(none.locator("button")).to_have_count(0)
    if SHOTS:
        page.screenshot(path=os.path.join(SHOTS, f"private-notice-none-{name}.png"))

    # the line is kept with the conversation. This time the library comes in only after the conversation is drawn
    # (as on a busy computer, where this test failed about every other run): the line names the note once it is in
    page.wait_for_timeout(1200)
    page.add_init_script(LIBRARY_AFTER_CHAT)
    page.reload()
    page.wait_for_function("window.__rb && window.__rb.S && window.__rbPrivacy")
    page.locator("#btn-chat").click()
    kept = page.locator("#chat-log .msg.assistant .msg-withheld")
    expect(kept).to_have_count(2, timeout=20000)
    # (drawn before the library was in, the line had no title: what the page showed as the library was let in)
    expect(page.locator("html")).to_have_attribute("data-drawn-without", "0 notes, 0 buttons")
    saved = json.load(urllib.request.urlopen(server["base"] + "/api/chats/library", timeout=30))
    assert [m.get("withheld") for m in saved["messages"] if m["role"] == "assistant"] == \
        [{"n": 1, "ids": [note["id"]]}, None, {"n": 0, "ids": []}]
    # written out for another AI: no title and no id of the private note
    out = _post(server, "/api/chats/library/handoff", {"messages": saved["messages"]})
    assert note["id"] not in out["text"] and "ombat lattice solver notes" not in out["text"] and "withheld" not in out["text"]
    # its button opens the note
    kept.first.locator("button", has_text=TITLE).click()
    page.wait_for_function("(id) => window.__rb.S.selected === id || document.body.innerText.includes('Wombat lattice')", arg=note["id"])
    assert [e for e in errors if "access control checks" not in e] == []  # (WebKit: a request the reload cut short)


def test_the_answer_says_when_earlier_answers_were_left_out(ctx, server):
    """A chat about a paper that is made private later: one line under the next answer, and it stays with the chat."""
    _post(server, "/api/chats/library", {}, method="DELETE")
    paper = _post(server, "/api/notes", {"type": "paper", "title": "Numbat plume", "abstract": "The numbat plume was measured."})
    page = ctx.new_page()
    page.goto(server["base"] + "/")
    page.wait_for_function("window.__rb && window.__rb.S && window.__rb.S.nodes.size && window.__rbPrivacy")
    page.evaluate("localStorage.setItem('rb.chatMode', JSON.stringify('quick'))")
    page.locator("#btn-chat").click()
    answers = page.locator("#chat-log .msg.assistant .msg-body.md:not(.chat-live)")

    def ask(q: str, md: str, n: int):
        page.locator("#chat-input").fill(_ask(q, md))
        page.locator("#btn-chat-send").click()
        expect(answers).to_have_count(n, timeout=20000)
        expect(answers.last).to_contain_text(md, timeout=20000)
        return page.locator("#chat-log .msg.assistant").last.locator(".msg-left-out")
    expect(ask("How wide is the numbat plume?", "It is wide.", 1)).to_have_count(0)  # (it does not cite the paper)
    expect(ask("And why?", "Because.", 2)).to_have_count(0)
    _post(server, f"/api/notes/{paper['id']}/privacy", {"private": True})
    line = ask("Go on.", "More.", 3)
    said = "2 earlier answers were left out of what "
    expect(line).to_contain_text(said)
    expect(line).to_contain_text("they drew on something that is private now.")
    if SHOTS:
        page.screenshot(path=os.path.join(SHOTS, f"left-out-{ctx.browser.browser_type.name}.png"))
    page.wait_for_timeout(1200)
    page.reload()
    page.wait_for_function("window.__rb && window.__rb.S && window.__rbPrivacy")
    page.locator("#btn-chat").click()
    expect(page.locator("#chat-log .msg-left-out")).to_have_count(1, timeout=20000)


def test_the_send_log_says_when_pictures_went(ctx, server):
    """Library settings > Privacy > What was sent to AI: the size of the text, and the pictures beside it."""
    row = {"at": "2026-12-28T10:00:00+00:00", "agent_name": "Claude Code", "model": "", "items": [], "chars": 1200}
    page = ctx.new_page()
    page.route("**/api/privacy/log*", lambda r: r.fulfill(json={"titles": {}, "entries": [
        {**row, "purpose": "transcribe", "chars": 80, "pictures": 3}, {**row, "purpose": "transcribe", "chars": 80},
        {**row, "purpose": "chat", "pictures": 1}, {**row, "purpose": "chat"}]}))
    page.goto(server["base"] + "/")
    page.wait_for_function("window.__rbSettings && window.__rbPrivacy")
    page.evaluate("window.__rbSettings.open()")
    page.locator("#library-settings .ls-search").fill("sent to AI")
    sizes = page.locator(".pv-log tbody tr td:last-child")
    expect(sizes).to_have_text(["0.1k chars, 3 pictures", "0.1k chars, and pictures of the pages", "1.2k chars, 1 picture",
                                "1.2k chars"])
    if SHOTS:
        sizes.first.scroll_into_view_if_needed()
        page.screenshot(path=os.path.join(SHOTS, f"send-log-{ctx.browser.browser_type.name}.png"))
