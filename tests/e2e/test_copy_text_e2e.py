"""Copying answers with math as readable text (static/copytext.js, static/codeblocks.js, static/mathcopy.js).

Copy under an answer gives text with the math as Unicode ("σⱼ", "10⁻¹⁷"), no "$" or "\\", which pastes cleanly
into speaker notes; its ⌄ menu offers Markdown with the LaTeX kept, and Copy for Word (HTML with MathML). Selecting
part of an answer and pressing Cmd/Ctrl+C gives the same readable text. Settings › Creations › Copying can switch
the default back to LaTeX. Chromium and WebKit (the Mac window's engine).

Run:  python -m pytest -q tests/e2e/test_copy_text_e2e.py
"""
from __future__ import annotations

import pytest

pytest.importorskip("playwright.sync_api")
from playwright.sync_api import sync_playwright  # noqa: E402

from rb_testserver import run_server  # noqa: E402

ENGINES = ["chromium", "webkit"]

ANSWER = (
    "## Ratio to the elastic peak\n\n"
    "Each level's DCS $d\\sigma_j/d\\Omega$ comes from the ratio of its peak to the elastic one:\n\n"
    "$$\\frac{d\\sigma_j}{d\\Omega}(\\theta) = \\frac{N_j}{N_0}\\,\\frac{d\\sigma_{\\rm el}}{d\\Omega}(\\theta)$$\n\n"
    "- Elastic DCS $= 5\\times10^{-17}$ cm$^2$/sr at $E_0 = 20$ eV\n"
    "- Result $\\approx 7.9\\times10^{-19}$ cm$^2$/sr\n\n"
    "| Level | $E_j$ (eV) |\n|---|---|\n| $6s[3/2]_2$ | 8.315 |\n")

# what a copy wrote, recorded as it's written (the clipboard API is turned off so the copy event carries it,
# the path the Mac window takes; DataTransfer.setData is recorded)
RECORD = """() => {
  try { Object.defineProperty(navigator, 'clipboard', { value: undefined, configurable: true }); } catch (e) {}
  window.__clip = {};
  const set = DataTransfer.prototype.setData;
  DataTransfer.prototype.setData = function (t, v) { window.__clip[t] = v; return set.call(this, t, v); };
}"""


@pytest.fixture(scope="module")
def srv(tmp_path_factory):
    vault = tmp_path_factory.mktemp("copytext") / "vault"
    with run_server(vault, env={"RB_WATCH": "0", "RB_CITES_ON_IMPORT": "0"}) as s:
        yield s


def _wait(page, expr, timeout=20000):
    for _ in range(timeout // 100):
        if page.evaluate(expr):
            return True
        page.wait_for_timeout(100)
    return False


def _open(pw, engine, srv):
    try:
        b = getattr(pw, engine).launch()
    except Exception as e:  # noqa: BLE001
        pytest.skip(f"no {engine} for Playwright: {str(e).splitlines()[0]}")
    page = b.new_context(viewport={"width": 1400, "height": 900}, service_workers="block").new_page()
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(srv.base + "/")
    assert _wait(page, "!!(window.__rb && window.__rb.S && window.RBCopyText && window.RBTitle && window.__rbMathCopy)", 30000)
    page.evaluate("localStorage.removeItem('rb.copy-math')")
    page.locator("#btn-chat").click()
    assert _wait(page, "document.activeElement.id === 'chat-input'")  # (the box takes the cursor as the chat opens, and a selection made before is gone then)
    page.evaluate("(a) => { window.__rb.S.chat = [{ role: 'user', content: 'How is the DCS found?' }, { role: 'assistant', content: a }];"
                  " window.__rb.renderChat(); }", ANSWER)
    assert _wait(page, "document.querySelectorAll('#chat-log .msg.assistant .katex').length >= 4")
    page.evaluate(RECORD)
    return b, page, errors


@pytest.mark.parametrize("engine", ENGINES)
def test_copy_gives_readable_text_and_the_menu_offers_markdown_and_word(srv, engine):
    with sync_playwright() as pw:
        b, page, errors = _open(pw, engine, srv)
        msg = page.locator("#chat-log .msg.assistant").last
        msg.locator(".msg-copy").click()
        assert _wait(page, "!!window.__clip['text/plain']")
        plain = page.evaluate("window.__clip['text/plain']")
        html = page.evaluate("window.__clip['text/html'] || ''")
        # the ⌄: Markdown with the LaTeX kept
        page.evaluate("window.__clip = {}")
        msg.locator(".rb-copy-more").click()
        page.locator(".rb-copy-menu .rb-copy-item[data-how='markdown']").click()
        assert _wait(page, "!!window.__clip['text/plain']")
        md = page.evaluate("window.__clip['text/plain']")
        # the ⌄: for Word, real equations (MathML)
        page.evaluate("window.__clip = {}")
        msg.locator(".rb-copy-more").click()
        page.locator(".rb-copy-menu .rb-copy-item[data-how='word']").click()
        assert _wait(page, "!!window.__clip['text/html']")
        word = page.evaluate("window.__clip['text/html']")
        b.close()
    assert "$" not in plain and "\\" not in plain, plain
    assert "σⱼ" in plain and "10⁻¹⁷" in plain and "cm²/sr" in plain and "E₀ = 20" in plain, plain
    assert "dσⱼ/dΩ(θ) = (Nⱼ/N₀) · dσₑₗ/dΩ(θ)" in plain, plain  # the display equation, the fractions apart
    assert plain.startswith("Ratio to the elastic peak") and "• Elastic DCS" in plain and "Level\tEⱼ (eV)" in plain, plain
    assert "σⱼ" in html and "<math" not in html and "$" not in html, html[:400]
    assert "$d\\sigma_j/d\\Omega$" in md and "$$" in md
    assert "<math" in word and "MathML" in word, word[:400]
    assert not errors, errors


@pytest.mark.parametrize("engine", ENGINES)
def test_selecting_part_of_an_answer_copies_readable_text(srv, engine):
    with sync_playwright() as pw:
        b, page, errors = _open(pw, engine, srv)
        page.evaluate("""() => { const body = [...document.querySelectorAll('#chat-log .msg.assistant .msg-body')].pop();
          const r = document.createRange(); r.selectNodeContents(body);
          const s = window.getSelection(); s.removeAllRanges(); s.addRange(r); document.execCommand('copy'); }""")
        assert _wait(page, "!!window.__clip['text/plain']")
        sel = page.evaluate("window.__clip['text/plain']")
        # Settings › Creations › Copying: LaTeX instead
        did = page.evaluate("""() => { let events = 0; document.addEventListener('copy', () => { events++; }, true);
          window.RBCopyText.setMode('latex'); window.__clip = {}; const selected = window.getSelection().toString().length;
          return { selected, copied: document.execCommand('copy'), events, at: document.activeElement.id }; }""")
        assert _wait(page, "!!window.__clip['text/plain']"), did  # (failed once in WebKit on a slow machine, and didn't say why)
        latex = page.evaluate("window.__clip['text/plain']")
        page.evaluate("window.RBCopyText.setMode('readable')")
        b.close()
    assert "σⱼ" in sel and "10⁻¹⁷" in sel and "$" not in sel and "\\" not in sel, sel
    # the same list text as Copy under the answer: "• " items with no blank line between them
    assert "\n• Elastic DCS" in sel and "20 eV\n• Result" in sel, sel
    assert not any(line.startswith("- ") for line in sel.splitlines()), sel
    assert "$d\\sigma_j/d\\Omega$" in latex, latex
    assert not errors, errors


@pytest.mark.parametrize("engine", ENGINES)
def test_the_hover_bar_copies_an_equation_as_text(srv, engine):
    with sync_playwright() as pw:
        b, page, errors = _open(pw, engine, srv)
        page.evaluate("""() => { const k = document.querySelector('#chat-log .msg.assistant .katex-display');
          return window.__rbMathCopy.copyText(k); }""")
        assert _wait(page, "!!window.__clip['text/plain']")
        got = page.evaluate("window.__clip['text/plain']")
        # Settings › Creations › Copying: the choice is there and sets the default
        page.evaluate("window.__rbSettings.open('creations')")
        assert _wait(page, "!!document.querySelector('#ls-copy-math')")
        page.select_option("#ls-copy-math", "latex")
        mode = page.evaluate("window.RBCopyText.mode()")
        page.select_option("#ls-copy-math", "readable")
        b.close()
    assert got.startswith("dσⱼ/dΩ(θ) = (Nⱼ/N₀) · dσₑₗ/dΩ(θ)"), got
    assert mode == "latex"
    assert not errors, errors


@pytest.mark.parametrize("engine", ENGINES)
def test_selecting_an_answer_without_equations_copies_like_the_copy_button(srv, engine):
    plain_answer = ("Three checks before the talk:\n\n- Which energies were measured\n- The analyser resolution\n"
                    "- How the cross sections were normalised\n\n1. Read the methods\n2. Check the tables\n\nThen compare.")
    with sync_playwright() as pw:
        b, page, errors = _open(pw, engine, srv)
        page.evaluate("(a) => { window.__rb.S.chat = [{ role: 'user', content: 'What should I check?' }, { role: 'assistant', content: a }];"
                      " window.__rb.renderChat(); }", plain_answer)
        assert _wait(page, "document.querySelectorAll('#chat-log .msg.assistant li').length >= 5")
        msg = page.locator("#chat-log .msg.assistant").last
        msg.locator(".msg-copy").click()
        assert _wait(page, "!!window.__clip['text/plain']")
        button = page.evaluate("window.__clip['text/plain']")
        page.evaluate("""() => { window.__clip = {}; const body = [...document.querySelectorAll('#chat-log .msg.assistant .msg-body')].pop();
          const r = document.createRange(); r.selectNodeContents(body.querySelector('.md') || body);
          const s = window.getSelection(); s.removeAllRanges(); s.addRange(r); document.execCommand('copy'); }""")
        assert _wait(page, "!!window.__clip['text/plain']")
        sel = page.evaluate("window.__clip['text/plain']")
        b.close()
    assert sel.strip() == button.strip(), (sel, button)
    assert "• Which energies were measured\n• The analyser resolution" in sel and "1. Read the methods\n2. Check the tables" in sel, sel
    assert not errors, errors
