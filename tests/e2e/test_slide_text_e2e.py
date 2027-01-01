"""Slides from the chat with no AI, and the fonts and sizes of a deck (static/slidetext.js, app/slides_convert.py,
app/slidetype.py), in Chromium and WebKit (the Mac window's engine):

  "turn this chart into a slide" makes a one-slide deck holding that chart, with no request to the AI;
  "titles in Georgia 36 pt" sets the newest deck's slide titles, in the preview and in the downloaded .pptx;
  the deck's Text panel edits are kept in the answer and are there after a reload.

Run:  python -m pytest -q tests/e2e/test_slide_text_e2e.py
"""
from __future__ import annotations

import io
import json

import pytest

pytest.importorskip("playwright.sync_api")
pytest.importorskip("pptx")
from playwright.sync_api import expect, sync_playwright  # noqa: E402
from pptx import Presentation  # noqa: E402

from rb_testserver import run_server  # noqa: E402

CHART = {"title": "Thrust vs power", "data": {"values": [{"p": 1, "t": 52}, {"p": 2, "t": 98}, {"p": 3, "t": 141}]},
         "mark": {"type": "line", "point": True},
         "encoding": {"x": {"field": "p", "type": "quantitative", "title": "Power (kW)"},
                      "y": {"field": "t", "type": "quantitative", "title": "Thrust (mN)"}}}
CHART_ANSWER = f"Here is the thrust:\n\n```chart\n{json.dumps(CHART, indent=2)}\n```\n"
DECK = {"title": "Flow pulsing", "slides": [
    {"layout": "title", "title": "Flow pulsing", "subtitle": "Group meeting"},
    {"layout": "bullets", "title": "Why it matters", "bullets": ["Oscillation limits lifetime", "Pulsing damps it"]},
    {"layout": "closing", "title": "Questions?"}]}
DECK_ANSWER = f"```slides\n{json.dumps(DECK, indent=2)}\n```\n"


@pytest.fixture(scope="module")
def server(tmp_path_factory):
    vault = tmp_path_factory.mktemp("vault")
    with run_server(vault, env={"RB_WATCH": "0", "RB_CITES_ON_IMPORT": "0", "RB_POWERPOINT": "0"}) as s:
        yield {"base": s.base}


@pytest.fixture(scope="module", params=["chromium", "webkit"])
def engine(request):
    with sync_playwright() as pw:
        try:
            b = getattr(pw, request.param).launch()
        except Exception as e:  # noqa: BLE001
            pytest.skip(f"no {request.param} for Playwright: {str(e).splitlines()[0]}")
        b.name = request.param
        yield b
        b.close()


def _open(engine, server, answer, question="Plot it"):
    ctx = engine.new_context(viewport={"width": 1400, "height": 1000}, service_workers="block", bypass_csp=True)
    page = ctx.new_page()
    asked = []  # every request to the AI
    page.on("request", lambda r: asked.append(r.url) if "/stream" in r.url or "/api/chat" == r.url[-9:] else None)
    page.goto(server["base"] + "/")
    page.wait_for_function("window.__rb && window.__rb.S && window.RBBlocks && window.RBBlocks.get('slides') && window.RBSlideText")
    page.evaluate("document.querySelector('#btn-chat').click()")
    page.evaluate("""([a, q]) => { const rb = window.__rb;
      rb.S.chat = [{ role: 'user', content: q }, { role: 'assistant', content: a, sources: [], passages: [] }];
      rb.renderChat(); rb.persistChat(); }""", [answer, question])
    return ctx, page, asked


def _last_outline(page):
    return page.evaluate("""() => { const c = window.__rb.S.chat; for (let i = c.length - 1; i >= 0; i--) {
      const m = /```slides\\n([\\s\\S]*?)\\n```/.exec(c[i].content || ''); if (m) return JSON.parse(m[1]); } return null; }""")


def _pptx(page, server, outline):
    r = page.evaluate("""async (o) => { const r = await fetch('/api/slides/export', { method: 'POST',
      headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ outline: o }) }); return r.json(); }""", outline)
    raw = page.request.get(server["base"] + r["url"]).body()
    return Presentation(io.BytesIO(raw))


def test_turn_this_chart_into_a_slide_needs_no_ai(engine, server):
    ctx, page, asked = _open(engine, server, CHART_ANSWER)
    expect(page.locator("#chat-log .msg.assistant .md-visual-chart svg").first).to_be_visible()
    page.evaluate("window.__rb.sendChat('turn this chart into a slide')")
    box = page.locator("#chat-log .msg.assistant").last.locator(".md-visual-slides")
    expect(box.locator(".sl-th")).to_have_count(1, timeout=20000)  # one slide: no title or closing slide added
    expect(box.locator(".sl-n")).to_have_text("1 slide")
    expect(box.locator(".sl-th").first).to_contain_text("Thrust vs power")
    expect(box.locator(".sl-th .sl-slide img").first).to_be_visible()  # the chart itself on the slide
    outline = _last_outline(page)
    assert outline["as_is"] is True and outline["slides"][0]["layout"] == "figure" and outline["slides"][0]["figure"] == 1
    assert not asked, asked  # the AI was never asked
    # kept with the conversation
    # (saved in the background a moment after the answer: wait for it rather than read it at once)
    assert page.wait_for_function("""() => fetch('/api/chats/' + encodeURIComponent(window.__rb.chatKey())).then((r) => r.json())
        .then((d) => d.messages.some((m) => (m.content || '').includes('```slides')))""", timeout=10000, polling=200)
    # the new answer is just the deck: the chart isn't drawn a second time, the deck points at the one above
    assert page.locator("#chat-log .msg.assistant").last.locator(".md-visual-chart").count() == 0
    assert page.locator("#chat-log .md-visual-chart").count() == 1
    assert "```chart" not in page.evaluate("window.__rb.S.chat[window.__rb.S.chat.length - 1].content")
    assert outline["figures_from"][0]["mi"] == 1 and outline["figures_from"][0]["k"] == 0
    # the .pptx gets the chart as a picture, from the answer above
    sent = []
    page.on("request", lambda r: sent.append(r.post_data_json) if r.url.endswith("/api/slides/export") and r.method == "POST" else None)
    with page.expect_download():
        box.locator("button", has_text="Download").first.click()
    assert sent and (sent[-1].get("figures") or {}).get("1", "").startswith("data:image/png"), [list((x or {}).get("figures", {})) for x in sent]
    # drawn again from the saved chat (a reload, or Past chats): still that chart, still only once
    page.evaluate("""async () => { const rb = window.__rb; const c = await (await fetch('/api/chats/' +
      encodeURIComponent(rb.chatKey()))).json(); rb.S.chat = c.messages; rb.renderChat(); }""")
    box = page.locator("#chat-log .msg.assistant").last.locator(".md-visual-slides")
    expect(box.locator(".sl-th .sl-slide img").first).to_be_visible(timeout=20000)
    assert page.locator("#chat-log .md-visual-chart").count() == 1
    # the answer it came from is gone: the deck draws its own copy, out of the way under it
    page.evaluate("""() => { const rb = window.__rb; rb.S.chat[1] = { role: 'assistant', content: 'Removed.' };
      rb.renderChat(); }""")
    box = page.locator("#chat-log .msg.assistant").last.locator(".md-visual-slides")
    expect(box.locator("details.sl-src-figs")).to_have_count(1, timeout=20000)
    expect(box.locator(".sl-th .sl-slide img").first).to_be_visible(timeout=20000)
    assert not asked, asked
    ctx.close()


def test_titles_in_georgia_36_pt_reaches_the_preview_and_the_pptx(engine, server):
    ctx, page, asked = _open(engine, server, DECK_ANSWER, "Make slides for my group meeting")
    box = page.locator("#chat-log .msg.assistant .md-visual-slides")
    expect(box.locator(".sl-th")).to_have_count(3)
    page.evaluate("window.__rb.sendChat('titles in Georgia 36 pt')")
    page.wait_for_function("""() => { const c = window.__rb.S.chat; return /"heading"/.test(c[c.length - 1].content || ''); }""")
    outline = _last_outline(page)
    assert outline["type"]["heading"] == {"font": "Georgia", "size": 36}
    assert len(page.evaluate("window.__rb.S.chat")) == 2  # no new message: the deck itself changed
    # the preview: the slide title is drawn in Georgia
    title = box.locator(".sl-th").nth(1).locator(".sp-p", has_text="Why it matters")
    expect(title).to_have_count(1, timeout=15000)
    page.wait_for_function("""() => [...document.querySelectorAll('#chat-log .sl-th .sp-p')].some((p) =>
      p.textContent === 'Why it matters' && /Georgia/.test(getComputedStyle(p).fontFamily))""")
    prs = _pptx(page, server, outline)
    import slidefile  # what PowerPoint sets each run in: a title takes its font and size from its slide layout
    runs = {r["text"]: r for r in slidefile.runs(prs)}
    assert runs["Why it matters"]["font"] == "Georgia" and runs["Why it matters"]["size"] == 36
    assert runs["Flow pulsing"]["font"] == "Georgia"  # the deck's title takes the font too
    assert slidefile.theme_fonts(prs)["major"] == "Georgia"  # and it is the file's heading font
    assert not asked, asked
    ctx.close()


def test_the_text_panel_edits_are_kept_after_a_reload(engine, server):
    ctx, page, _ = _open(engine, server, DECK_ANSWER, "Make slides for my group meeting")
    box = page.locator("#chat-log .msg.assistant .md-visual-slides")
    expect(box.locator(".sl-th")).to_have_count(3)
    box.locator(".sl-textbtn").click()
    panel = box.locator(".sl-text")
    expect(panel).to_be_visible()
    body = panel.locator("input[type=number][aria-labelledby$='-body']")
    body.fill("20")
    body.dispatch_event("change")
    panel.locator("select[aria-labelledby$='-heading']").first.select_option("Cambria")
    page.wait_for_function("""() => { const c = window.__rb.S.chat; const t = c[c.length - 1].content || '';
      return /"body"/.test(t) && /Cambria/.test(t); }""")
    page.wait_for_timeout(800)  # the conversation is saved
    page.reload()
    page.wait_for_function("window.__rb && window.__rb.S && window.RBBlocks && window.RBBlocks.get('slides')")
    page.evaluate("document.querySelector('#btn-chat').click()")
    box = page.locator("#chat-log .msg.assistant .md-visual-slides")
    expect(box.locator(".sl-th")).to_have_count(3, timeout=20000)
    outline = _last_outline(page)
    assert outline["type"]["body"] == {"size": 20} and outline["type"]["heading"] == {"font": "Cambria"}
    box.locator(".sl-textbtn").click()
    panel = box.locator(".sl-text")
    expect(panel.locator("input[type=number][aria-labelledby$='-body']")).to_have_value("20")
    expect(panel.locator("select[aria-labelledby$='-heading']").first).to_have_value("Cambria")
    # Reset: back to the theme's own
    panel.get_by_role("button", name="Reset").click()
    page.wait_for_function("""() => { const c = window.__rb.S.chat; return !/"type"/.test(c[c.length - 1].content || ''); }""")
    ctx.close()


def test_what_you_type_in_a_slide_of_a_long_deck_is_kept(engine, server):
    """A deck of more than some thirty slides was too long for the pattern that looked for it in its answer: what you typed
    in a slide was on the screen only, and gone when the conversation was opened again."""
    deck = {**DECK, "slides": DECK["slides"][:2] + [
        {"layout": "bullets", "title": f"Slide {k}", "bullets": [f"Point {k}.{j} " + "words that fill the line (and more) " * 6 for j in range(6)]}
        for k in range(45)]}
    answer = f"Your slides:\n\n```slides\n{json.dumps(deck, indent=2)}\n```\nDone."
    assert len(answer) > 60_000
    ctx, page, _ = _open(engine, server, answer, "Make slides for my group meeting")
    box = page.locator("#chat-log .msg.assistant .md-visual-slides")
    expect(box.locator(".sl-th").nth(1)).to_be_visible(timeout=20_000)
    page.wait_for_timeout(1000)
    for words in (" and my own words", ", twice"):  # (the second edit starts from the first)
        if not box.locator(".sl-ed").count():  # (a click on the open slide closes it)
            box.locator(".sl-th").nth(1).click()
        area = box.locator("textarea:visible").first
        area.focus()
        page.keyboard.press("Control+End")
        page.keyboard.type(words, delay=30)
        page.wait_for_timeout(1200)  # the conversation is saved a moment after the last letter
    page.reload()
    page.wait_for_function("window.__rb && window.__rb.S && window.RBBlocks && window.RBBlocks.get('slides')")
    page.evaluate("document.querySelector('#btn-chat').click()")
    expect(page.locator("#chat-log .msg.assistant .md-visual-slides .sl-th").nth(1)).to_be_visible(timeout=20_000)
    outline = _last_outline(page)
    assert outline["slides"][1]["bullets"] == ["Oscillation limits lifetime", "Pulsing damps it and my own words, twice"]
    assert len(outline["slides"]) == 47 and page.evaluate("window.__rb.S.chat.at(-1).content").endswith("```\nDone.")
    ctx.close()
