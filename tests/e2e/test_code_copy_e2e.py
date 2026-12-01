"""Code in answers and one-click copy (static/latex-editor.js codeBlock, static/codeblocks.js, vendored
highlight.js): each code block has a header with its language and a Copy button that copies the code exactly as
written; the code is coloured; a finished answer has a labelled Copy button, visible without hovering, that copies
the whole answer as Markdown. Diagram blocks are left to static/visuals.js.

Run:  python -m pytest -q tests/e2e/test_code_copy_e2e.py
"""
from __future__ import annotations

import pytest

pytest.importorskip("playwright.sync_api")
from playwright.sync_api import expect  # noqa: E402

PY = 'def breathing(f, L=0.01):\n\t"""Tabs, blank lines and quotes stay."""\n\n    return f * L  # a comment'
SH = "for f in *.pdf; do\n  echo \"$f\"\ndone"
ANSWER = (f"Here is the model.\n\n```python\n{PY}\n```\n\nAnd a loop:\n\n```bash\n{SH}\n```\n\n"
          "```mermaid\ngraph LR\n  A --> B\n```\n\nDone.")



def _clip(page):
    """The clipboard's text. Windows keeps line breaks as CRLF on its clipboard (what a Windows editor pastes),
    so it reads back with them; the text itself must be exact."""
    return page.evaluate("navigator.clipboard.readText()").replace("\r\n", "\n")

def _ask(ctx, server):
    """The chat with a finished answer holding ANSWER, drawn the way every finished answer is (renderChat).
    The answer is put in the conversation directly: what's tested is how it's drawn and copied, whichever way
    the agent was asked."""
    ctx.grant_permissions(["clipboard-read", "clipboard-write"], origin=server["base"])
    page = ctx.new_page()
    page.goto(server["base"] + "/")
    page.wait_for_function("window.__rb && window.__rb.S && window.RBCopy && window.hljs")
    page.locator("#btn-chat").click()
    expect(page.locator("#chat")).to_be_visible()
    page.evaluate("""(a) => { const rb = window.__rb;
      rb.S.chat = [{ role: 'user', content: 'Show me the code' }, { role: 'assistant', content: a, sources: [], passages: [] }];
      rb.renderChat(); }""", ANSWER)
    expect(page.locator("#chat-log .msg.assistant .code-block").first).to_be_visible()
    return page


def test_code_blocks_are_coloured_labelled_and_copied_exactly(ctx, server):
    page = _ask(ctx, server)
    ans = page.locator("#chat-log .msg.assistant").last
    blocks = ans.locator(".code-block")
    expect(blocks).to_have_count(2)  # the mermaid block isn't one: it's a diagram (static/visuals.js)
    expect(blocks.nth(0).locator(".code-lang")).to_have_text("Python")
    expect(blocks.nth(1).locator(".code-lang")).to_have_text("Bash")
    # coloured: keywords, strings, comments and functions are their own spans
    py = blocks.nth(0).locator("pre code")
    expect(py.locator(".hljs-keyword").first).to_have_text("def")
    expect(py.locator(".hljs-comment")).to_have_text("# a comment")
    expect(py.locator(".hljs-string").first).to_be_visible()
    assert py.locator(".hljs-keyword").first.evaluate("e => getComputedStyle(e).color") != py.evaluate("e => getComputedStyle(e).color")
    # copied exactly: tabs, the blank line, quotes, no colouring
    blocks.nth(0).locator(".code-copy").click()
    assert _clip(page) == PY
    expect(blocks.nth(0).locator(".code-copy")).to_contain_text("Copied")
    blocks.nth(1).locator(".code-copy").click()
    assert _clip(page) == SH
    # long lines scroll sideways instead of wrapping (indentation stays readable)
    assert py.evaluate("e => getComputedStyle(e).whiteSpace") == "pre"
    expect(page.locator("#chat")).to_be_visible()  # copying didn't close the chat


def test_the_answer_copy_button_is_plain_to_see_and_copies_the_markdown(ctx, server):
    page = _ask(ctx, server)
    ans = page.locator("#chat-log .msg.assistant").last
    btn = ans.locator(".msg-copy")
    expect(btn).to_be_visible()
    expect(btn).to_contain_text("Copy")  # labelled, not only an icon
    page.mouse.move(2, 2)  # visible without hovering the answer
    assert btn.evaluate("e => getComputedStyle(e).opacity") == "1"
    btn.click()
    got = _clip(page)
    assert got == ANSWER.strip()
    expect(btn).to_contain_text("Copied")
