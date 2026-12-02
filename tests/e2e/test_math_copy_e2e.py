"""Copy equations as LaTeX (static/mathcopy.js): a selection copies each equation as its LaTeX ($…$ inline, $$…$$
for display math, the whole equation even when the selection starts inside one); hovering an equation offers
"LaTeX" (its source alone, for PowerPoint, Word or Overleaf) and "Word" (MathML, which Word makes an editable
equation); right-clicking one offers the same.

Run:  python -m pytest -q tests/e2e/test_math_copy_e2e.py
"""
from __future__ import annotations

import json
import urllib.request

import pytest

pytest.importorskip("playwright.sync_api")
from playwright.sync_api import expect  # noqa: E402

DISPLAY_TEX = r"\nabla \cdot \mathbf{E} = \frac{\rho}{\varepsilon_0}"

# what a copy put on the clipboard, read inside the copy event after mathcopy.js has written it
GRAB = """() => new Promise((resolve) => {
  const got = (e) => { document.removeEventListener('copy', got); resolve({ text: e.clipboardData.getData('text/plain'), html: e.clipboardData.getData('text/html'), prevented: e.defaultPrevented }); };
  document.addEventListener('copy', got);
  document.execCommand('copy');
})"""


@pytest.fixture()
def answered(ctx, server):
    req = urllib.request.Request(server["base"] + "/api/notes", method="POST", headers={"Content-Type": "application/json"},
                                 data=json.dumps({"type": "note", "title": "Maxwell", "body": "Gauss's law."}).encode())
    urllib.request.urlopen(req, timeout=30).close()
    ctx.grant_permissions(["clipboard-read", "clipboard-write"], origin=server["base"])
    page = ctx.new_page()
    page.goto(server["base"] + "/")
    page.wait_for_function("window.__rb && window.__rb.S && window.__rbMathCopy")
    page.evaluate("localStorage.setItem('rb.chatMode', JSON.stringify('quick'))")
    page.locator("#btn-chat").click()
    page.locator("#chat-input").fill("Write Gauss's law")
    page.keyboard.press("Enter")
    page.wait_for_function("() => !window.__rb.S.chatBusy && document.querySelector('#chat-log .msg.assistant .katex-display')", timeout=20000)
    return page


def _point(page, sel, button=None):
    """The mouse onto an equation where it is drawn (KaTeX's nested inline boxes defeat Playwright's own
    visibility check), or a click there with `button`. The equation is scrolled into the middle of the chat
    first: with earlier answers above (the tests share a library), the last one can sit under the question box."""
    page.wait_for_function("() => !window.__rb.S.chatBusy")
    page.evaluate("(s) => { const k = [...document.querySelectorAll(s)].filter((x) => x.getBoundingClientRect().width > 0).pop();"
                  " window.__rb.chatFollowing() && document.querySelector('#chat-log').dispatchEvent(new WheelEvent('wheel', { deltaY: -1 }));"
                  " k.scrollIntoView({ block: 'center' }); }", sel)
    page.wait_for_timeout(150)
    r = page.evaluate("(s) => { const box = (k) => (k.querySelector('.katex-html .base') || k).getBoundingClientRect();"
                      " const k = [...document.querySelectorAll(s)].filter((x) => box(x).width > 0).pop(); const r = box(k);"
                      " const at = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);"
                      " if (!at || !k.contains(at)) throw new Error('the equation is covered at its centre: ' + (at && at.className));"
                      " return [r.left + r.width / 2, r.top + r.height / 2]; }", sel)
    page.mouse.move(*r)
    if button:
        page.mouse.click(*r, button=button)


def test_selecting_an_answer_copies_its_equations_as_readable_text(answered):
    """The default (static/copytext.js): math as Unicode, which pastes cleanly into speaker notes."""
    page = answered
    page.evaluate("""() => { const b = [...document.querySelectorAll('#chat-log .msg.assistant .msg-body')].pop();
      const r = document.createRange(); r.selectNodeContents(b); const s = getSelection(); s.removeAllRanges(); s.addRange(r); }""")
    got = page.evaluate(GRAB)
    assert got["prevented"]
    assert "E = mc²" in got["text"] and "∇ · E = ρ/ε₀" in got["text"], got["text"]
    assert "$" not in got["text"] and "\\" not in got["text"]
    assert "katex" not in got["html"]


def test_selecting_an_answer_copies_its_equations_as_latex(answered):
    """Settings › Creations › Copying set to LaTeX."""
    page = answered
    page.evaluate("window.RBCopyText.setMode('latex')")
    page.evaluate("""() => { const b = [...document.querySelectorAll('#chat-log .msg.assistant .msg-body')].pop();
      const r = document.createRange(); r.selectNodeContents(b); const s = getSelection(); s.removeAllRanges(); s.addRange(r); }""")
    got = page.evaluate(GRAB)
    assert got["prevented"]
    assert "$E = mc^2$" in got["text"]                       # inline, as written
    assert f"$${DISPLAY_TEX}$$" in got["text"]               # display math on its own
    assert "Inline math check:" in got["text"] and "mc2" not in got["text"].replace("mc^2", "")  # no doubled drawing text
    assert "katex" not in got["html"]
    # a selection that starts inside an equation takes the whole equation
    page.evaluate("""() => { const k = [...document.querySelectorAll('#chat-log .msg.assistant')].pop().querySelector('.katex-display .katex-html');
      const t = document.createTreeWalker(k, NodeFilter.SHOW_TEXT); const first = t.nextNode();
      const b = [...document.querySelectorAll('#chat-log .msg.assistant .msg-body')].pop();
      const r = document.createRange(); r.setStart(first, 0); r.setEnd(b, b.childNodes.length);
      const s = getSelection(); s.removeAllRanges(); s.addRange(r); }""")
    assert page.evaluate(GRAB)["text"].strip() == f"$${DISPLAY_TEX}$$"
    page.evaluate("window.RBCopyText.setMode('readable')")


def test_text_without_equations_copies_as_usual(answered):
    page = answered
    page.evaluate("""() => { const p = document.querySelector('#chat-log .msg.user .msg-body');
      const r = document.createRange(); r.selectNodeContents(p); const s = getSelection(); s.removeAllRanges(); s.addRange(r); }""")
    assert page.evaluate(GRAB)["prevented"] is False


def test_hover_an_equation_to_copy_it_as_latex_or_for_word(answered):
    page = answered
    display = "#chat-log .msg.assistant .katex-display .katex"
    _point(page, display)
    bar = page.locator(".mc-bar")
    expect(bar).to_be_visible()
    bar.get_by_role("button", name="LaTeX").click()
    assert page.evaluate("navigator.clipboard.readText()") == DISPLAY_TEX
    _point(page, display)
    bar.get_by_role("button", name="Word").click()
    ml = page.evaluate("navigator.clipboard.readText()")
    assert ml.startswith("<math") and 'xmlns="http://www.w3.org/1998/Math/MathML"' in ml and 'display="block"' in ml
    assert "annotation" not in ml and "<mfrac>" in ml
    expect(page.locator("#chat")).to_be_visible()  # the bar is outside the chat: using it mustn't close the chat
    # inline math too
    page.mouse.move(5, 5)
    expect(bar).to_be_hidden()
    _point(page, "#chat-log .msg.assistant .msg-body li .katex")
    expect(bar).to_be_visible()
    bar.get_by_role("button", name="LaTeX").click()
    assert page.evaluate("navigator.clipboard.readText()") == "E = mc^2"
    page.mouse.move(5, 5)
    expect(bar).to_be_hidden()


def test_right_click_an_equation(answered):
    page = answered
    _point(page, "#chat-log .msg.assistant .katex-display .katex", button="right")
    item = page.locator(".node-menu .menu-item", has_text="Copy equation as LaTeX")
    expect(item).to_be_visible()
    item.click()
    assert page.evaluate("navigator.clipboard.readText()") == DISPLAY_TEX
