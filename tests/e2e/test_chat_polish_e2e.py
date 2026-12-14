"""Small things the click-through testing found (the real Mac window and Chrome with real Claude):
- a right-click menu without a title has no empty strip at its top, and the equation hover bar goes away while
  the menu is open (and doesn't come back over it);
- the composer's Symbols toggle is an icon with its name kept (it was squeezed to "S…" next to the paperclip);
- the command palette's search row keeps its full height with a long list under it (its top was cut off);
- "Jump to latest" sits at the right edge of the chat, away from where lines of text start.

Run:  python -m pytest -q tests/e2e/test_chat_polish_e2e.py
"""
from __future__ import annotations

import pytest

pytest.importorskip("playwright.sync_api")
from playwright.sync_api import expect  # noqa: E402

ANSWER = "The law is $E = mc^2$ and in full:\n\n$$\\nabla \\cdot \\mathbf{E} = \\frac{\\rho}{\\varepsilon_0}$$\n\nDone."


def _open(ctx, server):
    page = ctx.new_page()
    page.goto(server["base"] + "/")
    page.wait_for_function("window.__rb && window.__rb.S && window.__rbMathCopy")
    page.locator("#btn-chat").click()
    expect(page.locator("#chat")).to_be_visible()
    return page


def test_right_click_menu_has_no_empty_strip_and_hides_the_equation_bar(ctx, server):
    page = _open(ctx, server)
    page.evaluate("(a) => { window.__rb.S.chat = [{ role: 'user', content: 'q' }, { role: 'assistant', content: a }]; window.__rb.renderChat(); }", ANSWER)
    page.wait_for_function("document.querySelector('#chat-log .msg.assistant .katex-display')")
    r = page.evaluate("""() => { const k = [...document.querySelectorAll('#chat-log .msg.assistant .katex-display .katex-html .base')].pop();
      const b = k.getBoundingClientRect(); return [b.left + b.width / 2, b.top + b.height / 2]; }""")
    page.mouse.move(*r)
    expect(page.locator(".mc-bar")).to_be_visible()
    page.mouse.click(*r, button="right")
    menu = page.locator(".node-menu")
    expect(menu).to_be_visible()
    expect(menu.locator(".menu-label")).to_have_count(0)  # no title: no empty strip
    expect(page.locator(".mc-bar")).to_be_hidden()  # the bar doesn't sit over the menu
    page.mouse.move(r[0] + 1, r[1])  # still over the equation, with the menu open
    page.wait_for_timeout(500)
    expect(page.locator(".mc-bar")).to_be_hidden()


def test_symbols_is_an_icon_with_its_name(ctx, server):
    page = _open(ctx, server)
    sym = page.get_by_role("button", name="Symbols")
    expect(sym).to_be_visible()
    box = sym.bounding_box()
    assert box["width"] >= 28 and abs(box["width"] - box["height"]) < 4  # a square icon, not a squeezed word
    assert sym.locator("svg").count() == 1  # the sigma is drawn in the row's icon set, not a font glyph


def test_the_palette_search_row_keeps_its_height(ctx, server):
    page = _open(ctx, server)
    page.locator("#chat-input").press("Escape")
    page.keyboard.press("Meta+k" if page.evaluate("navigator.platform").startswith("Mac") else "Control+k")
    search = page.locator(".rbk-palette .rbk-search")
    expect(search).to_be_visible()
    assert abs(search.bounding_box()["height"] - 48) < 1.5
    sheet = page.locator(".rbk-palette").bounding_box()
    assert search.bounding_box()["y"] >= sheet["y"] - 0.5  # not cut off at the top


def test_jump_to_latest_sits_at_the_right_edge(ctx, server):
    page = _open(ctx, server)
    long = "\n\n".join(f"Paragraph {k}: " + "the breathing mode oscillates " * 8 for k in range(40))
    page.evaluate("(a) => { window.__rb.S.chat = [{ role: 'user', content: 'q' }, { role: 'assistant', content: a }]; window.__rb.renderChat(); }", long)
    log = page.locator("#chat-log")
    log.hover()
    page.mouse.wheel(0, -2000)
    jump = page.locator(".chat-jump")
    expect(jump).to_be_visible()
    lb, jb = log.bounding_box(), jump.bounding_box()
    assert jb["x"] + jb["width"] > lb["x"] + lb["width"] - 60  # at the right edge


def test_the_chat_opens_on_the_conversation_just_left_or_on_a_new_one(ctx, server):
    """The owner: "whenever i click ask your library, it takes me to a random chat. It should open a new one if
    it's a new session on the brain. Or the one that just closed if it's a recent session". It opened on whatever
    was last asked there, however long ago."""
    import json
    import urllib.request
    msgs = [{"role": "user", "content": "What limits the sheath?"}, {"role": "assistant", "content": "The Bohm criterion."}]
    req = urllib.request.Request(server["base"] + "/api/chats/library", method="PUT", headers={"Content-Type": "application/json"},
                                 data=json.dumps({"messages": msgs, "title": "Whole library"}).encode())
    urllib.request.urlopen(req, timeout=30).close()
    # back soon after (the app was closed and opened again): the conversation goes on
    page = _open(ctx, server)
    expect(page.locator("#chat-log .msg.assistant")).to_contain_text("The Bohm criterion.")
    page.close()
    # back three hours later: a new conversation, and the old one is in Past chats with the time it was used
    late = ctx.new_page()
    late.add_init_script("(() => { const now = Date.now.bind(Date); Date.now = () => now() + 3 * 3600 * 1000; })()")
    late.goto(server["base"] + "/")
    late.wait_for_function("window.__rb && window.__rb.S")
    late.locator("#btn-chat").click()
    # (asked of the server, in the page, until it is there: a promise handed to wait_for_function counts as true at
    # once, so the list was read before the old conversation had been put away, on the Linux build of the v2.11.21
    # release run. Asked from here in a loop, the page's own requests would wait: this test answers them, conftest)
    threads = late.evaluate("""async () => {
      for (let i = 0; i < 200; i++) {
        const t = await (await fetch('/api/chats')).json();
        if (t.some((x) => x.key.includes('~'))) return t;
        await new Promise((r) => setTimeout(r, 100));
      }
      return [];
    }""")
    expect(late.locator("#chat-log .msg")).to_have_count(0)
    assert [(t["key"].split("~")[0], t["count"]) for t in threads] == [("library", 2)] and "~" in threads[0]["key"]
    # closed and opened again in the same session: still the new one; and the old one opens from Past chats
    late.keyboard.press("Escape")
    late.locator("#btn-chat").click()
    expect(late.locator("#chat-log .msg")).to_have_count(0)
    late.locator("#btn-chat-history").click()
    late.locator(".pc-sheet .pc-list").get_by_text("What limits the sheath?").first.click()
    expect(late.locator("#chat-log .msg.assistant")).to_contain_text("The Bohm criterion.")
