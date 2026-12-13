"""The chat composer's bar (static/chatui.js fitBar, dressMode, dressPlus) in Chromium and WebKit: at every chat width
from the narrowest (320 px) to wide, every control shows whole (no label cut short), inside the bar, none on top of
another, with the longest mode and a picked format; the chat's own width (420 px) keeps attach and Symbols in the
bar beside the model picker; a narrow bar folds attach and Symbols behind "+", whose menu adds images or opens the
Symbols palette, and the narrowest folds web search, the faster model, Make and the model picker there too;
the answer mode is one button naming the mode, its menu stays inside the chat and works by mouse and keyboard
(arrows, Enter, Esc back to the button); the scope and Research's faster model sit in the bar's bottom row with the
other icons, and the faster model is a toggle that keeps its state across loads."""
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


WIDTHS = (320, 360, 420, 520, 700)

LAYOUT = """() => {
  const bar = document.querySelector('#chat-form .cmp-bar'), br = bar.getBoundingClientRect();
  const shown = (b) => b.getClientRects().length && getComputedStyle(b).visibility !== 'hidden' && !b.closest('.cmp-pop');
  const els = [...bar.querySelectorAll('button')].filter(shown).map((b) => {
    const r = b.getBoundingClientRect();
    const lbl = b.querySelector('.mk-lbl, .cmp-mode-lbl, .cmp-scope-lbl, .rs-fast-lbl');
    const cut = (b.scrollWidth > b.clientWidth + 1) || (lbl && getComputedStyle(lbl).display !== 'none' && lbl.scrollWidth > lbl.clientWidth + 1);
    return { id: b.id || b.className, l: r.left, r: r.right, inside: r.left >= br.left - 1 && r.right <= br.right + 1, cut };
  });
  return { fit: bar.dataset.fit, folded: bar.classList.contains('cmp-fold'), min: bar.classList.contains('cmp-min'), els };
}"""


def _open(ctx, server, width):
    page = ctx.new_page()
    page.goto(server["base"] + "/")
    page.wait_for_function("window.__rb && window.__rb.S && window.__rbMake && window.__rbResearch")
    page.evaluate("document.querySelector('#btn-chat').click()")
    expect(page.locator("#btn-chat-mode")).to_be_visible()
    _width(page, width)
    return page


def _width(page, w):
    page.evaluate(f"document.querySelector('#chat').style.width = '{w}px'")
    page.wait_for_function(f"Math.round(document.querySelector('#chat').getBoundingClientRect().width) === {w}")
    # fitted for this width (static/chatui.js records it), not a fixed wait that a busy machine outruns
    page.wait_for_function("(() => { const b = document.querySelector('#chat-form .cmp-bar');"
                           " return b && b.dataset.fitW === String(b.clientWidth); })()", timeout=10000)


@pytest.mark.parametrize("state", ["plain", "longest"])
def test_every_control_fits_whole_at_every_width(ctx, server, state):
    page = _open(ctx, server, 420)
    if state == "longest":  # Research with the faster model on (its word shows), and a picked format
        page.evaluate("window.__rbResearch.setMode('research'); window.__rbMake.set('diagram')")
        if page.locator("#btn-chat-fast").get_attribute("aria-pressed") != "true":
            page.evaluate("document.getElementById('btn-chat-fast').click()")
    try:
        for w in WIDTHS:
            _width(page, w)
            got = page.evaluate(LAYOUT)
            els = got["els"]
            want = {"btn-chat-scope", "btn-chat-mode", "btn-chat-send"} | (set() if got["min"] else {"btn-chat-make", "btn-chat-model"})
            if state == "longest" and not got["min"]:
                want.add("btn-chat-fast")
            assert {e["id"] for e in els} >= want, (w, els)
            assert all(e["inside"] and not e["cut"] for e in els), (w, els)
            row = sorted(els, key=lambda e: e["l"])
            assert all(a["r"] <= b["l"] + 0.5 for a, b in zip(row, row[1:])), (w, row)  # none on top of another
            if w >= (520 if state == "longest" else 420):  # the faster model's "Fast" takes some of the room
                assert not got["folded"], (w, got)  # room for attach and Symbols themselves
                expect(page.locator("#btn-chat-image")).to_be_visible()
                expect(page.get_by_role("button", name="Symbols")).to_be_visible()
            if w == 320:
                assert got["folded"], got
                expect(page.locator("#btn-chat-plus")).to_be_visible()
            if got["min"]:  # what is folded away is in the "+" menu, saying what is on
                page.locator("#btn-chat-plus").click()
                menu = page.locator(".cmp-plus-menu")
                expect(menu).to_be_visible()
                expect(menu.get_by_role("menuitem", name="Making: Diagram" if state == "longest" else "Make…")).to_be_visible()
                if state == "longest":
                    expect(menu.get_by_role("menuitemcheckbox", name="Faster model")).to_have_attribute("aria-checked", "true")
                expect(menu.get_by_role("menuitem", name=re.compile("^Model: "))).to_be_visible()
                page.keyboard.press("Escape")
                expect(menu).to_be_hidden()
    finally:
        page.evaluate("window.__rbResearch.setMode('quick'); window.__rbMake.set('')")
        if page.locator("#btn-chat-fast").get_attribute("aria-pressed") == "true":
            page.evaluate("document.getElementById('btn-chat-fast').click()")
        page.close()


def test_the_plus_menu_adds_images_and_opens_symbols(ctx, server):
    page = _open(ctx, server, 320)
    plus = page.locator("#btn-chat-plus")
    expect(plus).to_be_visible()
    expect(page.locator("#btn-chat-image")).to_be_hidden()
    plus.click()
    menu = page.locator(".cmp-plus-menu")
    expect(menu).to_be_visible()
    expect(plus).to_have_attribute("aria-expanded", "true")
    expect(menu.get_by_role("menuitem", name="Add images")).to_be_focused()
    with page.expect_file_chooser() as fc:
        menu.get_by_role("menuitem", name="Add images").click()
    assert fc.value.is_multiple()
    expect(menu).to_be_hidden()
    plus.click()
    page.keyboard.press("ArrowDown")
    expect(menu.get_by_role("menuitem", name="Symbols")).to_be_focused()
    page.keyboard.press("Enter")
    expect(page.locator(".le-pal")).to_be_visible()
    pal = page.locator(".le-pal").bounding_box()
    vw = page.viewport_size["width"]
    assert pal["x"] >= 0 and pal["x"] + pal["width"] <= vw + 1  # beside the bar, not flung to a corner
    page.keyboard.press("Escape")
    # wide again: the real buttons are back and "+" is gone
    _width(page, 520)
    expect(plus).to_be_hidden()
    expect(page.locator("#btn-chat-image")).to_be_visible()
    page.close()


def test_the_narrowest_chat_picks_the_model_from_the_plus_menu(ctx, server):
    page = _open(ctx, server, 320)
    assert page.evaluate("document.querySelector('#chat-form .cmp-bar').classList.contains('cmp-min')")
    expect(page.locator("#btn-chat-model")).to_be_hidden()
    page.locator("#btn-chat-plus").click()
    page.locator(".cmp-plus-menu").get_by_role("menuitem", name=re.compile("^Model: ")).click()
    expect(page.locator(".cmp-plus-menu")).to_be_hidden()
    models = page.locator(".cmp-model-menu")
    expect(models).to_be_visible()
    m, chat = models.bounding_box(), page.locator("#chat").bounding_box()
    assert m["x"] >= chat["x"] - 1 and m["x"] + m["width"] <= chat["x"] + chat["width"] + 1, (m, chat)  # inside the chat
    assert m["y"] + m["height"] <= page.locator("#chat-form .cmp-bar").bounding_box()["y"] + 1  # above the bar
    page.locator("#chat-log").click(position={"x": 10, "y": 10})  # a press elsewhere closes it
    expect(models).to_be_hidden()
    # wide again: the picker is back in the bar and opens its menu itself
    _width(page, 520)
    expect(page.locator("#btn-chat-model")).to_be_visible()
    page.locator("#btn-chat-model").click()
    expect(models).to_be_visible()
    page.keyboard.press("Escape")
    expect(models).to_be_hidden()
    page.close()


def test_the_mode_button_names_the_mode_and_its_menu_works(ctx, server):
    page = _open(ctx, server, 320)
    mode = page.locator("#btn-chat-mode")
    expect(mode).to_have_text("Quick")
    mode.click()
    menu = page.locator(".cmp-mode-menu")
    expect(menu).to_be_visible()
    m, chat = menu.bounding_box(), page.locator("#chat").bounding_box()
    assert m["x"] >= chat["x"] - 1 and m["x"] + m["width"] <= chat["x"] + chat["width"] + 1, (m, chat)  # inside the chat
    quick = menu.locator(".rs-seg button", has_text="Quick")
    expect(quick).to_be_focused()  # the current mode
    page.keyboard.press("ArrowDown")
    page.keyboard.press("Enter")
    expect(menu).to_be_hidden()
    expect(mode).to_have_text("Research")
    expect(mode).to_be_focused()
    expect(menu.locator(".rs-seg button", has_text=re.compile(r"^Research"))).to_have_attribute("aria-pressed", "true")
    expect(page.locator("#chat-input")).to_have_attribute("placeholder", re.compile("to research in your library"))
    # Esc closes the menu only, not the chat
    mode.click()
    page.keyboard.press("Escape")
    expect(menu).to_be_hidden()
    expect(page.locator("#chat")).to_be_visible()
    expect(mode).to_be_focused()
    # click away closes it too; picking by mouse
    mode.click()
    page.locator("#chat-log").click(position={"x": 10, "y": 10})
    expect(menu).to_be_hidden()
    mode.click()
    menu.locator(".rs-seg button", has_text="Quick").click()
    expect(mode).to_have_text("Quick")
    page.close()


def test_the_faster_model_is_a_toggle_in_the_bar_that_keeps_its_state(ctx, server):
    page = _open(ctx, server, 700)
    fast = page.locator("#btn-chat-fast")
    expect(fast).to_be_hidden()  # Quick: the faster model is Research's
    page.evaluate("window.__rbResearch.setMode('research')")
    expect(fast).to_be_visible()
    # in the box's bottom row, with the other icons, the same size as they are
    expect(page.locator("#chat-form .composer .cmp-bar .cmp-left > #btn-chat-fast")).to_have_count(1)
    fb, clip = fast.bounding_box(), page.locator("#btn-chat-image").bounding_box()
    assert abs(fb["height"] - clip["height"]) < 1 and abs(fb["width"] - clip["width"]) < 1, (fb, clip)
    assert abs(fb["y"] - clip["y"]) < 1, (fb, clip)
    expect(page.locator("#chat-form .rs-mode")).to_have_count(0)  # no band above the box
    expect(fast).to_have_attribute("aria-label", "Faster model")
    expect(fast).to_have_attribute("aria-pressed", "false")
    expect(fast).to_have_attribute("title", re.compile("faster, lighter model"))
    expect(fast.locator(".rs-fast-lbl")).to_be_hidden()  # off (the default): its icon alone
    # by keyboard: Enter turns it on, and its word shows
    fast.focus()
    page.keyboard.press("Enter")
    expect(fast).to_have_attribute("aria-pressed", "true")
    expect(fast.locator(".rs-fast-lbl")).to_be_visible()
    expect(fast.locator(".rs-fast-lbl")).to_have_text("Fast")
    assert page.evaluate("JSON.parse(localStorage.getItem('rb.researchFast'))") is True
    # the question goes with fast=true
    sent = []
    page.on("request", lambda r: sent.append(r.post_data_json) if r.url.endswith("/api/research/stream") else None)
    page.fill("#chat-input", "What frequency is the breathing mode?")
    page.click("#btn-chat-send")
    page.wait_for_function("() => window.__rb.S.chat.length > 0 && !window.__rb.S.chatBusy", timeout=20_000)
    assert sent and sent[0]["fast"] is True, sent
    # kept across a reload
    page.reload()
    page.wait_for_function("window.__rb && window.__rb.S && window.__rbResearch")
    page.evaluate("document.querySelector('#btn-chat').click()")
    expect(page.locator("#btn-chat-fast")).to_have_attribute("aria-pressed", "true")
    # Research's notice is in the mode menu now, not above the box
    page.locator("#btn-chat-mode").click()
    expect(page.locator(".cmp-mode-menu .rs-notice")).to_be_visible()
    page.keyboard.press("Escape")
    # General (like a paper or regions): Research doesn't apply there, nor the faster model
    page.evaluate("document.querySelector('.chat-modes button[data-mode=general]').click()")
    expect(page.locator("#btn-chat-fast")).to_be_hidden()
    page.evaluate("document.querySelector('.chat-modes button[data-mode=library]').click()")
    expect(page.locator("#btn-chat-fast")).to_be_visible()
    # the narrowest chat folds it behind "+" (a dot there says it is on), and the menu's item turns it off
    _width(page, 320)
    assert page.evaluate("document.querySelector('#chat-form .cmp-bar').classList.contains('cmp-min')")
    assert page.evaluate("getComputedStyle(document.getElementById('btn-chat-plus'), '::after').content") != "none"
    page.locator("#btn-chat-plus").click()
    item = page.locator(".cmp-plus-menu").get_by_role("menuitemcheckbox", name="Faster model")
    expect(item).to_have_attribute("aria-checked", "true")
    item.click()
    expect(page.locator(".cmp-plus-menu")).to_be_hidden()
    expect(page.locator("#btn-chat-fast")).to_have_attribute("aria-pressed", "false")
    assert page.evaluate("getComputedStyle(document.getElementById('btn-chat-plus'), '::after').content") == "none"
    page.evaluate("window.__rbResearch.setMode('quick')")
    page.close()
