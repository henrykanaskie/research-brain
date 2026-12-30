"""The slides' design system in the browser (app/slides_system.py, app/slides_design.py, static/slides.js): what the
server measured is what the page draws (no text runs out of its box, in any built-in theme), a figure's alternative
text is its caption, the slide editor switches a figure slide between its layouts, and the large view says why a
slide's score is what it is. In Chromium and WebKit (the Mac window's engine).

Run:  python -m pytest -q tests/e2e/test_slides_system_e2e.py     (RB_SHOTS=<folder> keeps screenshots)
"""
from __future__ import annotations

import json
import re
import os
import sys
from pathlib import Path

import pytest

pytest.importorskip("playwright.sync_api")
pytest.importorskip("pptx")
from playwright.sync_api import expect, sync_playwright  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from rb_testserver import run_server  # noqa: E402
from test_slides_system import CAPTION, DECK, LONG_DECK  # noqa: E402

SHOTS = os.environ.get("RB_SHOTS")
SVG = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 640 400" width="640" height="400"><rect width="640" height="400" fill="#fff"/>'
       '<polyline fill="none" stroke="#1F5FAD" stroke-width="4" points="60,300 150,280 240,250 330,150 420,110 510,90 600,80"/></svg>')
# every text box of the slide shown large: the height its paragraphs take against the height of its box
OVERFLOW = """() => { const big = document.querySelector('.sl-big .sl-slide'); if (!big) return null;
  const out = [];
  for (const n of big.querySelectorAll('.sp-t')) { const r = n.getBoundingClientRect(); let h = 0;
    for (const c of n.children) h += c.getBoundingClientRect().height + (parseFloat(getComputedStyle(c).marginBottom) || 0);
    const last = n.lastElementChild; if (last) h -= (parseFloat(getComputedStyle(last).marginBottom) || 0);
    if (h > r.height + 1.5) out.push(n.textContent.slice(0, 40) + ' ' + h.toFixed(1) + ' > ' + r.height.toFixed(1)); }
  return out; }"""


@pytest.fixture(scope="module")
def server(tmp_path_factory):
    vault = tmp_path_factory.mktemp("vault")
    with run_server(vault, env={"RB_WATCH": "0", "RB_CITES_ON_IMPORT": "0", "RB_POWERPOINT": "0"}) as s:
        yield {"base": s.base}


@pytest.fixture(scope="module", params=["chromium", "webkit"])
def page(request, server):
    with sync_playwright() as pw:
        try:
            b = getattr(pw, request.param).launch()
        except Exception as e:  # noqa: BLE001
            pytest.skip(f"no {request.param} for Playwright: {str(e).splitlines()[0]}")
        ctx = b.new_context(viewport={"width": 1400, "height": 1000}, service_workers="block")
        p = ctx.new_page()
        p.engine = request.param
        p.goto(server["base"] + "/")
        p.wait_for_function("window.__rb && window.__rb.S && window.RBBlocks && window.RBBlocks.get('slides')")
        p.evaluate("document.querySelector('#btn-chat').click()")
        yield p
        b.close()


def _show(page, outline):
    answer = f"```svg\n{SVG}\n```\n\n```slides\n{json.dumps(outline)}\n```\n"
    page.evaluate("""(a) => { const rb = window.__rb;
      rb.S.chat = [{ role: 'user', content: 'Slides' }, { role: 'assistant', content: a, sources: [], passages: [] }];
      rb.renderChat(); }""", answer)
    box = page.locator("#chat-log .msg.assistant .md-visual-slides")
    expect(box.locator(".sl-th").first).to_be_visible()
    # A deck of more than seven slides shows its first six and "Show all N slides". That button is pressed by its
    # name, and waited for: looked for once, right after the first slide was drawn, it could be missed (then the
    # strip kept its six slides: "assert 6 >= 13", about five times in 1300 cases on the Linux build, any theme,
    # both engines; whether it was missed or the box was built again after the press was never seen).
    show_all = box.get_by_role("button", name=re.compile(r"^Show all \d+ slides$"))
    if len(outline.get("slides") or []) > 7:
        expect(show_all.or_(box.locator(".sl-th").nth(7)).first).to_be_visible()
        if show_all.count():
            show_all.first.click()
    else:
        more = box.locator(".sl-more")
        if more.count():
            more.first.click()
    return box


# the same conversation, drawn from the start (what opening it again, or the end of an answer's streaming, does)
AGAIN = "(() => { const rb = window.__rb; rb.S.chat = rb.S.chat.map((m) => ({ ...m })); document.getElementById('chat-log').replaceChildren(); rb.renderChat(); })()"


def test_show_all_slides_stays_pressed_when_the_chat_is_drawn_again(page):
    """Anything that draws the chat again builds a deck's box anew, and the strip went back to its first six slides
    with "Show all" unpressed: for a user in the middle of a long deck. (The test below failed that way about five
    times in 1300, "6 slides drawn of 13" with the button back; that a redraw was the cause there was not seen.)"""
    box = _show(page, dict(LONG_DECK, template="@lab"))
    n = len(LONG_DECK["slides"])
    expect(box.locator(".sl-th").nth(n - 1)).to_be_visible()
    page.evaluate(AGAIN)
    box = page.locator("#chat-log .msg.assistant .md-visual-slides")
    expect(box.locator(".sl-th").nth(n - 1)).to_be_visible()
    box.get_by_role("button", name="Show fewer slides").click()
    page.evaluate(AGAIN)
    expect(box.get_by_role("button", name=re.compile(r"^Show all \d+ slides$"))).to_be_visible()
    expect(box.locator(".sl-th")).to_have_count(6)


def test_show_all_is_pressed_even_when_the_strip_is_drawn_again_under_the_click(page):
    """The strip is drawn again whenever a plan comes back. Drawn again between the press and the release of a
    click on "Show all N slides", it had a new button under the pointer, so no click happened and the strip kept
    its six slides: the cause of "6 slides drawn of 13" in the builds. The button is the same one now."""
    answer = f"```slides\n{json.dumps(dict(LONG_DECK, template='@lab'))}\n```\n"
    page.evaluate("""(a) => { const rb = window.__rb;
      rb.S.chat = [{ role: 'user', content: 'Slides' }, { role: 'assistant', content: a, sources: [], passages: [] }];
      rb.renderChat(); }""", answer)
    box = page.locator("#chat-log .msg.assistant .md-visual-slides")
    btn = box.get_by_role("button", name=re.compile(r"^Show all \d+ slides$"))
    expect(btn).to_be_visible()
    btn.scroll_into_view_if_needed()
    page.wait_for_timeout(300)  # the chat has stopped moving: the pointer goes where the button is
    at = btn.bounding_box()
    page.mouse.move(at["x"] + at["width"] / 2, at["y"] + at["height"] / 2)
    page.mouse.down()
    # the strip is drawn again while the button is held (a slide's quality note opened and closed: the same
    # redraw, twice, and nothing has moved when the button is let go)
    assert box.evaluate("(b) => { b.querySelector('.sl-th .sl-q').click(); b.querySelector('.sl-th .sl-q').click(); return !b.querySelector('.sl-qpop'); }")
    page.mouse.up()
    expect(box.get_by_role("button", name="Show fewer slides")).to_be_visible()
    assert box.locator(".sl-th").count() >= len(LONG_DECK["slides"]), _strip(page, box)


def test_a_slide_opens_even_when_the_strip_is_drawn_again_under_the_click(page):
    """The same for the slides themselves: a plan that came back while the mouse button was down took the slide away
    from under it, and it did not open (seen on the Linux build)."""
    waiting = []
    box = _show(page, dict(LONG_DECK, template="@lab"))
    page.wait_for_load_state("networkidle")
    page.route("**/api/slides/preview", lambda r: waiting.append(r) if r.request.post_data_json.get("outline", {}).get("type") else r.continue_())
    try:
        slide = box.locator(".sl-th").nth(1).locator(".sl-slide")
        slide.scroll_into_view_if_needed()
        box.get_by_role("button", name="Text", exact=True).click()
        size = box.locator(".sl-textbox select").first
        size.select_option(index=2)   # the slides are planned again
        page.wait_for_timeout(700)    # (the strip is drawn again meanwhile)
        slide.evaluate("(e) => e.scrollIntoView({ block: 'center', behavior: 'instant' })")
        page.wait_for_timeout(300)    # (nothing moves any more: the pointer goes where the slide is)
        assert waiting   # (the plan for the new size; any other is answered at once)
        old = slide.element_handle()
        at = slide.bounding_box()
        page.mouse.move(at["x"] + at["width"] / 2, at["y"] + at["height"] / 2)
        page.mouse.down()
        with page.expect_response("**/api/slides/preview"):
            waiting[-1].continue_()
        page.wait_for_timeout(500)
        page.mouse.up()
        expect(box.locator(".sl-big .sl-slide")).to_be_visible()
        page.wait_for_function("(e) => !e.isConnected", arg=old)   # and the new plan is on the screen then
    finally:
        page.unroute("**/api/slides/preview")


def _strip(page, box):
    """For a failure's message: what the strip of slides holds now."""
    return (f"{box.locator('.sl-th').count()} slides in the strip, its buttons {box.locator('.sl-more').all_inner_texts()}, "
            f"{page.locator('#chat-log .md-visual-slides').count()} deck(s) in the chat")


@pytest.mark.parametrize("key", ["lab", "conference", "minimal", "paper", "blueprint", "nature", "gradient", "chalk"])
def test_what_was_measured_is_what_is_drawn(page, key):
    """A deck of long text: every text box the server sized holds its text in the page too."""
    box = _show(page, dict(LONG_DECK, template="@" + key))
    th = box.locator(".sl-th")
    n = th.count()
    assert n >= len(LONG_DECK["slides"]), f"{key}: {n} slides drawn of {len(LONG_DECK['slides'])}: {_strip(page, box)}"
    for i in range(n):
        th.nth(i).locator(".sl-slide").click()
        expect(box.locator(".sl-big .sl-slide")).to_be_visible()
        over = page.evaluate(OVERFLOW)
        assert over == [], f"{key}, slide {i + 1}: {over}"


def test_a_figure_slide_switches_between_its_layouts_and_says_its_caption(page):
    deck = {"title": "Figures", "slides": [
        {"layout": "title", "title": "Figures first", "subtitle": "Group meeting"},
        {"layout": "figure", "title": "Amplitude against duty cycle", "figure": 1, "caption": CAPTION,
         "bullets": ["Above 15% duty the amplitude drops fourfold"]},
        {"layout": "bullets", "title": "A slide with far too many words on it", "bullets": [
            "Discharge current oscillates at 10 to 30 kHz with amplitudes that reach the mean current itself",
            "Ionisation front moves back and forth in the channel as neutrals are depleted and then refilled again",
            "Power processing units must be oversized to survive the current peaks of the oscillation",
            "Channel wall erosion grows with the oscillation amplitude, which shortens the life of the thruster",
            "Passive filters damp the oscillation only over a narrow band of operating points of the thruster",
            "Active control through the anode flow has not been tested above one kilowatt of discharge power"]}],
        "template": "@lab"}
    box = _show(page, deck)
    th = box.locator(".sl-th")
    th.nth(1).locator(".sl-slide").click()
    big = box.locator(".sl-big .sl-slide")
    img = big.locator(".sp-pic img")
    expect(img).to_have_attribute("alt", CAPTION)  # what a screen reader says for the figure
    share = lambda: page.evaluate("""() => { const s = document.querySelector('.sl-big .sl-slide').getBoundingClientRect();
      const p = document.querySelector('.sl-big .sl-slide .sp-pic').getBoundingClientRect(); return p.width * p.height / (s.width * s.height); }""")
    how = box.locator(".sl-ed select").nth(1)
    expect(how.locator("option").first).to_contain_text("Chosen by the app: figure and its takeaway")
    expect(big).to_contain_text("Above 15% duty the amplitude drops fourfold")
    split = share()
    assert split >= 0.38
    if SHOTS:
        box.screenshot(path=str(Path(SHOTS) / f"figure-takeaway-{page.engine}.png"))
    how.select_option("full")
    page.wait_for_function("""(a) => { const s = document.querySelector('.sl-big .sl-slide'), p = s && s.querySelector('.sp-pic'); if (!p) return false;
      const r = s.getBoundingClientRect(), q = p.getBoundingClientRect(); return q.width * q.height / (r.width * r.height) > a + 0.1; }""", arg=split)
    assert share() >= 0.6
    expect(box.locator(".sl-ed select").nth(1)).to_have_value("full")
    if SHOTS:
        box.screenshot(path=str(Path(SHOTS) / f"figure-full-{page.engine}.png"))
    box.locator(".sl-ed select").nth(1).select_option("assertion")
    page.wait_for_function("""(a) => { const s = document.querySelector('.sl-big .sl-slide'), p = s && s.querySelector('.sp-pic'); if (!p) return false;
      const r = s.getBoundingClientRect(), q = p.getBoundingClientRect(); const v = q.width * q.height / (r.width * r.height); return v < a - 0.03 && v > 0.42; }""",
                           arg=share())
    # the choice is kept in the answer's outline
    kept = page.evaluate("window.__rb.S.chat[1].content")
    assert '"figure_layout": "assertion"' in kept
    # the large view of a slide with something to fix says its score and why, under the slide
    th.nth(2).locator(".sl-slide").click()
    note = box.locator(".sl-big .sl-qnote")
    expect(note).to_be_visible()
    expect(note).to_contain_text("of 100")
    expect(note).to_contain_text("Dense")
    if SHOTS:
        box.screenshot(path=str(Path(SHOTS) / f"big-view-quality-{page.engine}.png"))


def test_the_preview_is_drawn_in_the_apps_own_fonts_and_nothing_leaves_this_computer(page):
    """The built-in themes' fonts are the app's own files (static/slidefonts): loaded before the slides are drawn,
    the computed font of every text is one of them, a line is as wide as the server measured it, and no request
    goes anywhere but this app."""
    from urllib.parse import urlparse
    from research_brain import slides_fonts as Fo
    urls = []
    page.on("request", lambda r: urls.append(r.url))
    wanted = {"minimal": {"Source Serif 4", "Source Sans 3"}, "blueprint": {"Source Sans 3", "Source Code Pro"},
              "nature": {"Source Serif 4"}, "lab": {"Source Sans 3"}}
    maths = "x ∈ ℝ and ∇·E = ρ/ε₀"
    for key, fams in wanted.items():
        deck = dict(DECK, template="@" + key)
        deck["slides"] = list(DECK["slides"]) + [{"layout": "bullets", "title": "Gauss", "bullets": [maths, "A plain point"]}]
        box = _show(page, deck)
        # as soon as the slides are on the page their fonts are loaded: nothing is drawn in a stand-in first
        state = page.evaluate("""() => { const out = {};
          for (const f of document.fonts) out[f.family.replace(/["']/g, '') + ' ' + f.weight + ' ' + f.style] = f.status;
          return out; }""")
        for fam in ("Source Sans 3", "Source Serif 4"):
            for face in ("400 normal", "700 normal", "400 italic", "700 italic"):
                assert state.get(f"{fam} {face}") == "loaded", (page.engine, key, fam, face, state)
        assert state.get("Source Code Pro 400 normal") == "loaded" and state.get("Libertinus Math 400 normal") == "loaded", state
        used = page.evaluate("""() => Array.from(new Set(Array.from(document.querySelectorAll(
          '#chat-log .msg.assistant .md-visual-slides .sl-th .sl-slide .sp-p, #chat-log .msg.assistant .md-visual-slides .sl-th .sl-slide table.sp-tab'))
          .map((n) => getComputedStyle(n).fontFamily.split(',')[0].trim().replace(/["']/g, ''))))""")
        assert set(used) == fams, (page.engine, key, used)
        assert all(page.evaluate('(f) => document.fonts.check(`16px "${f}"`)', f) for f in fams)
    # the font that draws is the bundled file: a line is exactly as wide as the server measures it with that file
    # (kerning and ligatures off, as the measurement is of plain advances)
    for fam, bold in (("Source Sans 3", False), ("Source Sans 3", True), ("Source Serif 4", False), ("Source Code Pro", False)):
        text = "Discharge current oscillates at 10 to 30 kHz"
        w = page.evaluate("""([fam, bold, text]) => { const s = document.createElement('span');
          s.style.cssText = `position:absolute;visibility:hidden;white-space:nowrap;font:${bold ? 700 : 400} 100px "${fam}";font-kerning:none;font-variant-ligatures:none;text-rendering:geometricPrecision`;
          s.textContent = text; document.body.append(s); const w = s.getBoundingClientRect().width; s.remove(); return w; }""", [fam, bold, text])
        assert w == pytest.approx(Fo.measurer(fam, bold)(text, 100), abs=1.0), (page.engine, fam, bold)
    # a symbol the text font lacks is drawn in the app's symbols font, not one of the computer's
    sym = page.evaluate("""() => { const w = (fam) => { const s = document.createElement('span');
          s.style.cssText = `position:absolute;visibility:hidden;white-space:nowrap;font:400 100px ${fam}`;
          s.textContent = '∈ℝ∇'; document.body.append(s); const r = s.getBoundingClientRect().width; s.remove(); return r; };
        return [w(`"Source Sans 3", "Libertinus Math", sans-serif`), w(`"Libertinus Math"`)]; }""")
    assert sym[0] == pytest.approx(sym[1], abs=0.5) and sym[0] == pytest.approx(Fo.measurer("Libertinus Math")("∈ℝ∇", 100), abs=1.0)
    hosts = {urlparse(u).hostname for u in urls if not u.startswith(("data:", "blob:", "about:"))}
    assert hosts <= {"127.0.0.1"}, hosts
    assert not any(".ttf" in u and "/static/slidefonts/" not in u and "/api/slides/asset/" not in u for u in urls), urls


def test_downloading_says_which_fonts_are_not_in_the_file(page):
    """A font you picked that the app does not carry is not embedded: the line under the slides says so."""
    box = _show(page, dict(DECK, template="@lab"))
    with page.expect_download():
        box.get_by_role("button", name="Download .pptx").click()
    expect(box.locator(".sl-msg")).to_contain_text("Downloaded")
    assert "not embedded" not in box.locator(".sl-msg").inner_text()
    box = _show(page, dict(DECK, template="@lab", type={"heading": {"font": "Georgia"}}))
    with page.expect_download():
        box.get_by_role("button", name="Download .pptx").click()
    expect(box.locator(".sl-msg")).to_contain_text("This deck uses Georgia, and it is not embedded in the file")
