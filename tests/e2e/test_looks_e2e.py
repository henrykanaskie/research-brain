"""The style of creations (static/looks.js, app/looks.py) in Chromium and WebKit: the default (Presentation) draws
no glows, gradients, shadows or decorative icons; changing the default restyles what is already in the chat; Style
under one creation changes that one only and is kept in its block; saying "make it look more professional" in the
chat restyles the last answer's creations with no AI call, and "from now on" sets the default; slides pick a theme
within the look; Settings > Creations shows the choice."""
from __future__ import annotations

import json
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


CHART = {"title": "Thrust vs power", "x": "power", "y": "thrust", "series": "gas",
         "data": [{"power": p, "thrust": t, "gas": g} for g, k in (("Xenon", 45), ("Krypton", 36)) for p, t in ((1, k), (2, 2 * k), (3, 3 * k))]}
DIAGRAM = {"title": "Pipeline", "direction": "right", "nodes": [
    {"id": "a", "label": "Sample arrives"}, {"id": "b", "label": "Measure power", "emphasis": True}, {"id": "c", "label": "Output data"}],
    "edges": [{"from": "a", "to": "b"}, {"from": "b", "to": "c"}]}
PAGE = ('<!doctype html><html><head><title>Hero test</title></head><body><main class="page">'
        '<header class="hero"><div class="kicker">Plasma physics</div><h1>Debye shielding</h1><p class="lede">How far a charge is screened.</p></header>'
        '<div class="card" id="c1">A card</div></main></body></html>')
SLIDES = {"title": "Pitch to investors", "slides": [{"title": "Pitch to investors", "subtitle": "Demo day"},
                                                    {"title": "Why it matters", "bullets": ["One", "Two"]}]}


def _answer():
    return ("Here it is.\n\n```chart\n" + json.dumps(CHART) + "\n```\n\n```diagram\n" + json.dumps(DIAGRAM)
            + "\n```\n\n```page\n" + PAGE + "\n```\n")


SPY = """
(() => {
  const real = window.fetch.bind(window);
  window.__ai = 0;
  window.fetch = (url, opts) => {
    if (/\\/api\\/(chat|general)(\\/stream)?$|\\/api\\/research/.test(String(url))) window.__ai++;
    return real(url, opts);
  };
})();
"""


def _open(ctx, server, look="presentation"):
    page = ctx.new_page()
    page.add_init_script(SPY)
    page.goto(server["base"] + "/")
    page.wait_for_function("window.__rb && window.__rb.S && window.RBLooks && window.RBFigEdit")
    page.evaluate("(l) => window.RBLooks.setDefault(l)", look)
    page.wait_for_function("(l) => window.RBLooks.current() === l", arg=look)
    page.evaluate("document.querySelector('#btn-chat').click()")
    if not page.evaluate("window.__rb.S.claudeOK"):
        page.evaluate("window.__rb.S.claudeOK = true")
    return page


def _show(page, content):
    page.evaluate("(c) => { window.__rb.S.chat = [{ role: 'user', content: 'Make these' }, { role: 'assistant', content: c }]; window.__rb.renderChat(); }", content)
    page.wait_for_function("document.querySelectorAll('#chat-log .msg.assistant .md-visual-diagram svg, #chat-log .msg.assistant .md-visual-chart svg').length >= 2", timeout=30000)


def _diagram_svg(page):
    return page.evaluate("document.querySelector('#chat-log .md-visual-diagram svg').outerHTML")


def _hero_bg(page):
    """The page's hero background, read inside its sealed frame (Playwright reaches across origins)."""
    page.wait_for_function("document.querySelector('#chat-log iframe.pg-frame')")
    for _ in range(80):
        for f in page.frames:
            try:
                v = f.evaluate("(() => { const h = document.querySelector('.hero'); if (!h) return null; const cs = getComputedStyle(h);"
                               " return { img: cs.backgroundImage, shadow: getComputedStyle(document.querySelector('.card')).boxShadow }; })()")
            except Exception:  # noqa: BLE001
                v = None
            if v:
                return v
        page.wait_for_timeout(250)
    raise AssertionError("the page never drew")


def test_the_default_look_has_no_glows_gradients_shadows_or_icons(ctx, server):
    page = _open(ctx, server, "presentation")
    _show(page, _answer())
    svg = _diagram_svg(page)
    assert "<filter" not in svg and "Gradient" not in svg and "rb-shadow" not in svg
    assert 'scale(0.9)' not in svg  # no decorative icons in the nodes
    # the emphasised node is outlined, not a saturated block with white text
    assert page.evaluate("[...document.querySelectorAll('#chat-log .md-visual-diagram svg text')].every((t) => (t.getAttribute('fill') || '').toUpperCase() !== '#FFFFFF')")
    hero = _hero_bg(page)
    assert hero["img"] == "none" and hero["shadow"] == "none", hero
    # every creation has a Style button
    expect(page.locator("#chat-log .md-visual .lk-btn")).to_have_count(3)


def test_changing_the_default_restyles_what_is_in_the_chat(ctx, server):
    page = _open(ctx, server, "presentation")
    _show(page, _answer())
    assert "rb-shadow" not in _diagram_svg(page)
    page.evaluate("window.RBLooks.setDefault('expressive')")
    page.wait_for_function("document.querySelector('#chat-log .md-visual-diagram svg') && document.querySelector('#chat-log .md-visual-diagram svg').outerHTML.includes('rb-shadow')", timeout=30000)
    assert "scale(0.9)" in _diagram_svg(page)  # icons are back in Expressive
    assert "gradient" in _hero_bg(page)["img"]
    page.evaluate("window.RBLooks.setDefault('presentation')")


def test_style_under_one_creation_changes_that_one_and_is_kept(ctx, server):
    page = _open(ctx, server, "expressive")
    _show(page, _answer())
    box = page.locator("#chat-log .md-visual-diagram")
    box.locator(".lk-btn").click()
    menu = page.locator(".lk-menu")
    expect(menu).to_be_visible()
    menu.locator('[data-look="paper"]').click()
    expect(menu).to_have_count(0)
    page.wait_for_function("document.querySelector('#chat-log .md-visual-diagram svg') && !document.querySelector('#chat-log .md-visual-diagram svg').outerHTML.includes('rb-shadow')", timeout=30000)
    content = page.evaluate("window.__rb.S.chat[1].content")
    assert '"look":"paper"' in content.replace(" ", "")
    # only the diagram: the page keeps the default (Expressive) look
    assert "gradient" in _hero_bg(page)["img"]
    # it reads its own look back, and Default puts it back on the default
    page.locator("#chat-log .md-visual-diagram .lk-btn").click()
    expect(page.locator('.lk-menu [data-look="paper"]')).to_have_attribute("aria-checked", "true")
    page.keyboard.press("Escape")
    expect(page.locator(".lk-menu")).to_have_count(0)
    page.evaluate("window.RBLooks.setDefault('presentation')")


def test_saying_so_restyles_without_asking_the_ai(ctx, server):
    page = _open(ctx, server, "expressive")
    _show(page, _answer())
    assert "rb-shadow" in _diagram_svg(page)
    ta = page.locator("#chat-input")
    ta.fill("make it look more professional")
    ta.press("Enter")
    page.wait_for_function("window.__rb.S.chat[1].content.replace(/\\s/g, '').includes('\"look\":\"presentation\"')", timeout=15000)
    page.wait_for_function("document.querySelector('#chat-log .md-visual-diagram svg') && !document.querySelector('#chat-log .md-visual-diagram svg').outerHTML.includes('rb-shadow')", timeout=30000)
    assert page.evaluate("window.__ai") == 0  # no AI was asked
    assert len(page.evaluate("window.__rb.S.chat")) == 2  # nothing added to the conversation
    assert page.evaluate("window.RBLooks.current()") == "expressive"  # the default is unchanged
    # "from now on" makes it the default
    ta.fill("paper style from now on")
    ta.press("Enter")
    page.wait_for_function("window.RBLooks.current() === 'paper'", timeout=15000)
    assert page.evaluate("window.__ai") == 0
    assert page.evaluate("fetch('/api/settings').then((r) => r.json()).then((d) => d.look)") == "paper"
    page.evaluate("window.RBLooks.setDefault('presentation')")


def test_slides_pick_a_theme_within_the_look(ctx, server):
    page = _open(ctx, server, "paper")
    page.evaluate("(c) => { window.__rb.S.chat = [{ role: 'user', content: 'Slides' }, { role: 'assistant', content: c }]; window.__rb.renderChat(); }",
                  "```slides\n" + json.dumps(SLIDES) + "\n```")
    # the look button names the theme ("Look: " in front of it is hidden when the toolbar is narrow)
    label = page.locator("#chat-log .md-visual-slides .sl-look").first
    expect(label).to_contain_text("Nature", timeout=30000)
    expect(label).to_have_attribute("aria-label", re.compile(r"^Look of these slides: Nature"))
    page.evaluate("window.RBLooks.setDefault('expressive')")
    expect(label).to_contain_text("Gradient", timeout=30000)
    page.evaluate("window.RBLooks.setDefault('presentation')")
    expect(label).to_contain_text("Lab", timeout=30000)


def test_settings_creations_shows_and_sets_the_default(ctx, server):
    page = _open(ctx, server, "presentation")
    page.evaluate("window.__rbSettings.open('creations')")
    sec = page.locator("#ls-creations")
    expect(sec).to_be_visible()
    expect(sec.locator('.lk-card[data-look="presentation"]')).to_have_attribute("aria-checked", "true")
    sec.locator('.lk-card[data-look="minimal"]').click()
    page.wait_for_function("window.RBLooks.current() === 'minimal'")
    expect(sec.locator('.lk-card[data-look="minimal"]')).to_have_attribute("aria-checked", "true")
    page.evaluate("window.RBLooks.setDefault('presentation')")
