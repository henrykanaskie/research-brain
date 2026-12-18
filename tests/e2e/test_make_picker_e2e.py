"""The composer's Make picker (static/makepicker.js) in Chromium and WebKit: the menu by mouse and keyboard, the
"Making: Chart" chip and its x, /chart and friends at the start of the question, back to Answer after sending
unless kept, `make` in the request, "asked for a chart" on the sent question, the "Show as chart" chip when the
answer is prose, the palette commands, and Research mode sending a picked format with its mode. The AI is the
test server's stand-in (RB_FAKE_CLAUDE)."""
from __future__ import annotations

import re

import pytest

pytest.importorskip("playwright.sync_api")
from playwright.sync_api import expect  # noqa: E402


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


SPY = """
(() => {
  const real = window.fetch.bind(window);
  window.__sent = [];
  window.fetch = (url, opts) => {
    const u = String(url);
    if (opts && opts.body && /\\/api\\/(chat|general)(\\/stream)?$|\\/api\\/research/.test(u)) {
      try { window.__sent.push({ url: u.replace(/^.*\\/api/, '/api'), body: JSON.parse(opts.body) }); } catch (e) {}
    }
    return real(url, opts);
  };
  try { localStorage.removeItem('rb.make.keep'); } catch (e) {}
})();
"""


def _open(ctx, server):
    page = ctx.new_page()
    page.add_init_script(SPY)
    page.goto(server["base"] + "/")
    page.wait_for_function("window.__rb && window.__rb.S && window.__rbMake")
    page.evaluate("document.querySelector('#btn-chat').click()")
    expect(page.locator("#btn-chat-make")).to_be_visible()
    if not page.evaluate("window.__rb.S.claudeOK"):
        page.evaluate("window.__rb.S.claudeOK = true")
    return page


def _ensure_note(page, server):
    page.evaluate("""async () => { const r = await fetch('/api/notes'); const n = await r.json();
      if (!(n.notes || n).length) await fetch('/api/notes', { method: 'POST', headers: { 'content-type': 'application/json' },
        body: JSON.stringify({ type: 'paper', title: 'Breathing mode', abstract: 'Oscillations near 20 kHz in Hall thrusters.' }) }); }""")


def _send(page, text):
    ta = page.locator("#chat-input")
    ta.fill(text)
    ta.press("Enter")
    page.wait_for_function("window.__sent.length > 0")
    page.wait_for_function("!window.__rb.S.chatBusy", timeout=30000)
    return page.evaluate("window.__sent[window.__sent.length - 1]")


def test_pick_with_the_keyboard_send_and_it_resets(ctx, server):
    page = _open(ctx, server)
    _ensure_note(page, server)
    btn = page.locator("#btn-chat-make")
    expect(btn).not_to_have_class("on")
    btn.focus()
    page.keyboard.press("Enter")
    menu = page.locator(".mk-menu")
    expect(menu).to_be_visible()
    expect(menu.locator(".mk-item")).to_have_count(8)
    expect(menu.locator(".mk-item").first).to_be_focused()  # Answer, the current choice
    for kind, name in (("chart", "Chart"), ("figure", "Figure"), ("diagram", "Diagram"), ("page", "Interactive page"), ("slides", "Slides"), ("python", "Python")):
        expect(menu.locator(f".mk-item[data-make='{kind}'] .mk-name")).to_contain_text(name)
    page.keyboard.press("ArrowDown")
    expect(menu.locator(".mk-item[data-make='chart']")).to_be_focused()
    page.keyboard.press("Enter")
    expect(menu).to_be_hidden()
    expect(btn).to_have_class("mk-btn on")
    expect(page.locator("#chat-form .mk-chip")).to_have_text("Making: Chart")
    expect(page.locator(".mk-clear")).to_be_visible()
    # Esc closes the menu without changing it
    btn.click()
    expect(menu).to_be_visible()
    page.keyboard.press("Escape")
    expect(menu).to_be_hidden()
    assert page.evaluate("window.__rbMake.get()") == "chart"

    sent = _send(page, "What did they measure?")
    assert sent["body"]["make"] == "chart" and sent["url"].startswith("/api/chat")
    expect(btn).not_to_have_class("on")  # back to Answer
    expect(page.locator("#chat-form .mk-chip")).to_be_hidden()
    assert page.evaluate("window.__rbMake.get()") == ""
    user = page.locator("#chat-log .msg.user").last
    expect(user.locator(".msg-make")).to_have_text("asked for a chart")
    # the stand-in answered in prose: the answer knows a chart was asked for, and offers it
    assert page.evaluate("window.__rb.S.chat[window.__rb.S.chat.length - 1].intent") == "chart"
    expect(page.locator("#chat-log .msg.assistant").last.locator(".hx-chip, .hx-want")).not_to_have_count(0)
    # the next question is a normal answer
    sent = _send(page, "And why?")
    assert "make" not in sent["body"]


def test_asking_outright_in_words_is_the_same_as_picking_it(ctx, server):
    """The chat reads static/asked.json like the server: the same answer for every question of tests/test_make_picker.py."""
    import sys
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    from test_make_picker import ASKED, NOT_ASKED
    page = _open(ctx, server)
    _ensure_note(page, server)
    page.wait_for_function("window.__rbMake.asked('make a chart of the yields') === 'chart'")
    for kind, qs in ASKED.items():
        for q in qs:
            assert page.evaluate("(q) => window.__rbMake.asked(q)", q) == kind, (kind, q)
    for q in NOT_ASKED:
        assert page.evaluate("(q) => window.__rbMake.asked(q)", q) == "", q
    assert page.evaluate("window.__rbMake.get()") == ""
    sent = _send(page, "Make an interactive page on the breathing mode")
    assert sent["body"]["make"] == "page", sent
    expect(page.locator("#chat-log .msg.user").last.locator(".msg-make")).to_have_text("asked for an interactive page")
    sent = _send(page, "Draw a diagram of how the breathing mode starts")
    assert sent["body"]["make"] == "diagram", sent
    n = page.evaluate("window.__sent.length")
    page.locator("#chat-input").fill("The diagram in the paper is confusing, why does it oscillate?")
    page.locator("#chat-input").press("Enter")
    page.wait_for_function("(n) => window.__sent.length > n", arg=n)
    assert "make" not in page.evaluate("window.__sent[window.__sent.length - 1]")["body"]


def test_the_x_and_keep(ctx, server):
    page = _open(ctx, server)
    _ensure_note(page, server)
    page.evaluate("window.__rbMake.set('diagram')")
    page.locator(".mk-clear").click()
    assert page.evaluate("window.__rbMake.get()") == ""
    expect(page.locator(".mk-clear")).to_be_hidden()
    page.locator("#btn-chat-make").click()
    page.locator(".mk-keep input").check()
    page.locator(".mk-item[data-make='python']").click()
    _send(page, "Compute the Isp for 300 V")
    assert page.evaluate("window.__rbMake.get()") == "python"  # kept
    sent = _send(page, "Now for 400 V")
    assert sent["body"]["make"] == "python"
    page.locator("#btn-chat-make").click()
    page.locator(".mk-keep input").uncheck()
    page.keyboard.press("Escape")


def test_slash_commands(ctx, server):
    page = _open(ctx, server)
    ta = page.locator("#chat-input")
    ta.focus()
    ta.press_sequentially("/sl")
    slash = page.locator(".mk-slash")
    expect(slash).to_be_visible()
    expect(slash.locator(".mk-sl")).to_have_count(1)
    expect(slash).to_contain_text("/slides")
    ta.press("Enter")  # picks it, sends nothing
    expect(slash).to_be_hidden()
    assert page.evaluate("window.__rbMake.get()") == "slides" and ta.input_value() == ""
    assert page.evaluate("window.__sent.length") == 0
    # "/page " with the question after it: picked, the rest stays the question
    ta.press_sequentially("/page a resonance explorer")
    assert page.evaluate("window.__rbMake.get()") == "page"
    assert ta.input_value() == "a resonance explorer"
    # arrows choose in the slash menu
    ta.fill("")
    ta.press_sequentially("/")
    expect(slash.locator(".mk-sl")).to_have_count(7)
    ta.press("ArrowDown")
    ta.press("Enter")
    assert page.evaluate("window.__rbMake.get()") == "figure"
    # "/figure " with the question after it, and it goes with the question as the choice
    page.evaluate("window.__rbMake.set('')")
    ta.fill("")
    ta.press_sequentially("/figure the sphere")
    assert page.evaluate("window.__rbMake.get()") == "figure" and ta.input_value() == "the sphere"
    expect(page.locator("#chat-form .mk-chip")).to_have_text("Making: Figure")
    page.evaluate("window.__rbMake.set('')")


def test_palette_commands(ctx, server):
    page = _open(ctx, server)
    ids = page.evaluate("window.RB.commands.list().map((c) => c.id).filter((i) => i.startsWith('chat.make.'))")
    assert sorted(ids) == ["chat.make.chart", "chat.make.diagram", "chat.make.figure", "chat.make.manim", "chat.make.page", "chat.make.python", "chat.make.slides"]
    page.evaluate("window.RB.commands.run('chat.make.slides')")
    expect(page.locator("#btn-chat-make")).to_contain_text("Slides")
    page.evaluate("window.__rbMake.set('')")


def test_research_mode_researches_then_makes_a_picked_format(ctx, server):
    page = _open(ctx, server)
    _ensure_note(page, server)
    res = page.locator(".cmp-bar .rs-seg button", has_text=re.compile(r"^Research"))
    if not res.count():
        pytest.skip("no Research mode in this composer")
    page.locator("#btn-chat-mode").click()
    res.click()
    page.evaluate("window.__rbMake.set('chart')")
    sent = _send(page, "Compare the oscillation frequencies")
    assert sent["url"].startswith("/api/chat") and sent["body"]["make"] == "chart"
    assert sent["body"]["mode"] == "research"  # it researches first, then makes it (tests/e2e/test_make_level_e2e.py)
    expect(page.locator(".toast", has_text="Quick mode")).to_have_count(0)
    page.locator("#btn-chat-mode").click()
    page.locator(".cmp-bar .rs-seg button", has_text="Quick").click()


def test_narrow_chat_stays_compact(ctx, server):
    page = _open(ctx, server)
    assert page.locator("#chat").bounding_box()["width"] <= 560  # the chat's narrow layout (its container query)
    page.evaluate("window.__rbMake.set('page')")
    bar = page.locator("#chat-form .cmp-bar").bounding_box()
    b = page.locator("#btn-chat-make").bounding_box()
    assert b["x"] >= bar["x"] - 1 and b["x"] + b["width"] <= bar["x"] + bar["width"] + 1
    assert b["height"] <= 34
    send = page.locator("#chat-form .cmp-right").bounding_box()
    assert b["x"] + b["width"] <= send["x"] + 1  # never runs under the send button
    page.evaluate("window.__rbMake.set('')")
