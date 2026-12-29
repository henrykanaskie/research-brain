"""Slides in an answer (static/slides.js, app/slides.py): a ```slides block is drawn as a strip of slides in the
template's look; clicking one edits it (the edit is kept in the answer); Download .pptx saves a PowerPoint file
made from the template, with a figure drawn earlier in the answer as a picture; a broken outline is sent back to
the AI and the fixed one is drawn and kept.

Run:  python -m pytest -q tests/e2e/test_slides_e2e.py
"""
from __future__ import annotations

import io
import json

import pytest

pytest.importorskip("playwright.sync_api")
pytest.importorskip("pptx")
from playwright.sync_api import expect  # noqa: E402
from pptx import Presentation  # noqa: E402

from test_slides import _template  # noqa: E402

SVG = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 200 120" width="200" height="120">'
       '<rect width="200" height="120" fill="#4a6487"/><circle cx="100" cy="60" r="40" fill="#f7f7f4"/></svg>')
OUTLINE = {"title": "Breathing mode", "slides": [
    {"layout": "title", "title": "Breathing mode", "subtitle": "Group meeting"},
    {"layout": "bullets", "title": "Why it matters", "bullets": ["Oscillates at 10 to 30 kHz", "Limits efficiency"], "notes": "Start here."},
    {"layout": "figure", "title": "The spectrum", "figure": 1, "caption": "Fig. 1"},
    {"layout": "closing", "title": "Questions?"},
]}
ANSWER = f"A figure first:\n\n```svg\n{SVG}\n```\n\nAnd the slides:\n\n```slides\n{json.dumps(OUTLINE, indent=2)}\n```\n"


def _open(ctx, server, answer, written=False):
    page = ctx.new_page()
    page.goto(server["base"] + "/")
    page.wait_for_function("window.__rb && window.__rb.S && window.RBBlocks && window.RBBlocks.get('slides')")
    page.locator("#btn-chat").click()
    expect(page.locator("#chat")).to_be_visible()
    if written:  # just now, in this window (static/blocks.js)
        page.evaluate("(a) => window.RBBlocks.wrote(a)", answer)
    page.evaluate("""(a) => { const rb = window.__rb;
      rb.S.chat = [{ role: 'user', content: 'Slides please' }, { role: 'assistant', content: a, sources: [], passages: [] }];
      rb.renderChat(); }""", answer)
    return page


def test_slides_preview_edit_and_download(ctx, server, tmp_path):
    page0 = ctx.new_page()
    page0.goto(server["base"] + "/")
    r = page0.request.post(server["base"] + "/api/slides/templates",
                           multipart={"file": {"name": "Lab.pptx", "mimeType": "application/octet-stream", "buffer": _template()}})
    assert r.ok, r.text()
    page0.close()
    page = _open(ctx, server, ANSWER)
    box = page.locator("#chat-log .msg.assistant .md-visual-slides")
    thumbs = box.locator(".sl-th")
    expect(thumbs).to_have_count(4)
    expect(box.locator(".sl-n")).to_have_text("4 slides")
    expect(thumbs.nth(1)).to_contain_text("Why it matters")
    # in the template's look: its title slide has a dark blue background
    # waited for, not read once: a preview arriving late repaints the thumbnails (a detached one reads as '')
    expect(thumbs.nth(0).locator(".sl-bg")).to_have_css("background-color", "rgb(18, 43, 74)")
    # the figure slide shows the figure drawn earlier in the answer
    expect(thumbs.nth(2).locator(".sl-fig img")).to_have_count(1)
    # the look: the uploaded default template ("Lab"), shown in the gallery once, marked as your default, next to the
    # built-in themes (static/slides.js gallery)
    box.locator(".sl-look").click()
    gal = box.locator(".sl-gal")
    expect(gal.locator(".sl-gc[aria-checked=true]")).to_contain_text("Lab")
    expect(gal.locator(".sl-gc[aria-checked=true]")).to_contain_text("Your default")
    names = gal.locator(".sl-gc[role=radio] .gn").all_inner_texts()
    assert names.count("Lab") == 2 and "Conference" in names and not any(n.startswith("Default template") for n in names), names
    page.keyboard.press("Escape")
    # every thumbnail is whole (a grid, not a strip cut off at the edge), and its number sits under it, not on the title
    whole = page.evaluate("""() => { const s = document.querySelector('.md-visual-slides .sl-strip').getBoundingClientRect();
      return [...document.querySelectorAll('.md-visual-slides .sl-th')].every((t) => { const r = t.getBoundingClientRect(); return r.left >= s.left - 1 && r.right <= s.right + 1; }); }""")
    assert whole
    num_below = thumbs.nth(1).evaluate("t => t.querySelector('.sl-num').getBoundingClientRect().top >= t.querySelector('.sl-slide').getBoundingClientRect().bottom - 1")
    assert num_below

    # edit a slide: its thumbnail follows, and the answer keeps the new outline
    thumbs.nth(1).click()
    ed = box.locator(".sl-ed")
    expect(ed).to_be_visible()
    ed.locator("input").first.fill("Why the breathing mode matters")
    expect(thumbs.nth(1)).to_contain_text("Why the breathing mode matters")
    page.wait_for_function("() => window.__rb.S.chat[1].content.includes('Why the breathing mode matters')", timeout=5000)
    kept = window_outline(page)
    assert [s["title"] for s in kept["slides"]][1] == "Why the breathing mode matters"
    # the chat draws the answer again from its saved text (as it can at any time): the same slide stays open
    page.evaluate("() => { document.querySelector('.md-visual-slides').__old = 1; const S = window.__rb.S; S.chat[1] = { ...S.chat[1] }; window.__rb.renderChat(); }")
    assert page.evaluate("!document.querySelector('.md-visual-slides').__old")  # a new box, built from the saved text
    box = page.locator("#chat-log .msg.assistant .md-visual-slides")
    thumbs = box.locator(".sl-th")
    expect(box.locator(".sl-ed")).to_be_visible()
    expect(thumbs.nth(1)).to_have_class("sl-th on")
    # add a slide after it, then delete it again
    box.get_by_role("button", name="Add slide after").click()
    expect(thumbs).to_have_count(5)
    box.get_by_role("button", name="Delete slide").click()
    expect(thumbs).to_have_count(4)

    # download: a real .pptx from the template, with the figure in it
    with page.expect_download() as dl:
        box.get_by_role("button", name="Download .pptx").click()
    path = tmp_path / "out.pptx"
    dl.value.save_as(path)
    assert dl.value.suggested_filename == "Breathing mode.pptx"
    prs = Presentation(io.BytesIO(path.read_bytes()))
    titles = [s.shapes.title.text if s.shapes.title is not None else "" for s in prs.slides]
    assert titles == ["Breathing mode", "Why the breathing mode matters", "The spectrum", "Questions?"]
    pics = [sh for sh in prs.slides[2].shapes if sh.__class__.__name__ in ("Picture", "PlaceholderPicture")]
    assert len(pics) == 1
    assert prs.slides[1].notes_slide.notes_text_frame.text == "Start here."
    expect(box.locator(".sl-msg")).to_contain_text("Downloaded")


def window_outline(page):
    content = page.evaluate("window.__rb.S.chat[1].content")
    block = content.split("```slides\n", 1)[1].split("\n```", 1)[0]
    return json.loads(block)


def test_a_broken_outline_is_fixed_by_the_ai_and_kept(ctx, server):
    fixed = {"slides": [{"layout": "title", "title": "Fixed by the AI"}, {"layout": "bullets", "title": "Two", "bullets": ["a"]}]}
    asked = []

    def repair(route):
        asked.append(json.loads(route.request.post_data))
        route.fulfill(status=200, content_type="application/json", body=json.dumps({"src": json.dumps(fixed)}))
    page = None
    broken = '{"slides": [{"layout": "title", "title": "Oops"},]'  # unclosed
    ctx.route("**/api/blocks/repair", repair)
    page = _open(ctx, server, f"Here:\n\n```slides\n{broken}\n```\n", written=True)
    box = page.locator("#chat-log .msg.assistant .md-visual-slides")
    expect(box.locator(".sl-th")).to_have_count(2)
    expect(box.locator(".sl-th").first).to_contain_text("Fixed by the AI")
    assert asked and asked[0]["lang"] == "slides" and "valid JSON" in asked[0]["error"]
    page.wait_for_function("() => window.__rb.S.chat[1].content.includes('Fixed by the AI')", timeout=5000)



def test_each_slide_shows_its_quality_and_a_measured_table(ctx, server):
    """The content check (app/slides_lint.py) in the editor: a small dot under every slide, its reasons on hover and in
    a box on a click or Enter; an outline slide that was joined to another can still be opened from there; a table
    is drawn as measured (numbers flush right, one row in bold)."""
    long_ = ("Pulsing the anode flow at the breathing frequency moves the ionization front back and forth across the "
             "channel exit, which changes the phase between neutral refill and ion loss in every run of the campaign")
    deck = {"title": "Checked", "template": "@lab", "slides": [
        {"layout": "title", "title": "Checked"},
        {"layout": "section", "title": "Method"},
        {"layout": "bullets", "title": "Setup", "bullets": ["Thruster", "Valve", "Camera"]},
        {"layout": "bullets", "title": "Timing", "bullets": ["Opens in 40 microseconds"]},
        {"layout": "bullets", "title": "Results", "bullets": [f"Run {i}: {long_}" for i in range(12)]},
        {"layout": "table", "title": "Runs", "columns": ["Method", "Error"], "rows": [["Base", "7.1"], ["Ours", "3.2"]]}]}
    page = _open(ctx, server, "```slides\n" + json.dumps(deck) + "\n```\n")
    box = page.locator("#chat-log .msg.assistant .md-visual-slides")
    thumbs = box.locator(".sl-th")
    # the one-point slide joined "Setup"; twelve long points: one continuation; the app's closing slide
    expect(thumbs).to_have_count(7)
    expect(thumbs.nth(4)).to_contain_text("Results (continued)")
    dots = box.locator(".sl-q")
    expect(dots).to_have_count(7)
    expect(dots.nth(0)).to_have_class("sl-q good")
    expect(dots.nth(3)).not_to_have_class("sl-q good")
    assert "shortened for the slide" in dots.nth(3).get_attribute("title")
    # small: it never takes more room than the slide's number
    assert dots.nth(3).bounding_box()["width"] <= 18
    # a click opens the reasons, and does not open the slide's editor
    dots.nth(3).click()
    pop = box.locator(".sl-qpop")
    expect(pop).to_have_count(1)
    expect(pop).to_contain_text("continued over 2 slides")
    expect(box.locator(".sl-ed")).to_have_count(0)
    expect(box.locator(".sl-q").nth(3)).to_have_attribute("aria-expanded", "true")
    page.keyboard.press("Escape")
    expect(pop).to_have_count(0)
    # with the keyboard, and the joined slide can be opened from the box
    box.locator(".sl-q").nth(2).focus()
    page.keyboard.press("Enter")
    expect(pop).to_contain_text("“Timing” was joined")
    pop.locator("button").click()
    expect(box.locator(".sl-ed input").first).to_have_value("Timing")
    expect(thumbs.nth(2)).to_have_class("sl-th on")
    # the table: the number column flush right, the "Ours" row in bold
    cells = thumbs.nth(5).locator("table.sp-tab tr").nth(2).locator("td")
    expect(cells.nth(1)).to_have_css("text-align", "right")
    expect(cells.nth(0)).to_have_css("font-weight", "700")
    expect(thumbs.nth(5).locator("table.sp-tab tr").nth(1).locator("td").nth(0)).to_have_css("font-weight", "400")
