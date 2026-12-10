"""Built-in slide themes (app/slides_design.py, static/slides.js): the preview draws the deck the server planned,
in the theme, and the downloaded .pptx has the same slides. In Chromium and WebKit (the Mac window's engine).

Run:  python -m pytest -q tests/e2e/test_slides_themes_e2e.py
"""
from __future__ import annotations

import io
import json
import sys
from pathlib import Path

import pytest

pytest.importorskip("playwright.sync_api")
pytest.importorskip("pptx")
from playwright.sync_api import expect, sync_playwright  # noqa: E402
from pptx import Presentation  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from rb_testserver import run_server  # noqa: E402

SVG = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 200 120" width="200" height="120">'
       '<rect width="200" height="120" fill="#4a6487"/><circle cx="100" cy="60" r="40" fill="#f7f7f4"/></svg>')


@pytest.fixture(scope="module")
def server(tmp_path_factory):
    vault = tmp_path_factory.mktemp("vault")
    with run_server(vault, env={"RB_WATCH": "0", "RB_CITES_ON_IMPORT": "0"}) as s:
        yield {"base": s.base}


# ---------------------------------------------------------------- built-in themes, in Chromium and WebKit
THEMED = {"title": "Flow pulsing", "slides": [
    {"layout": "title", "title": "Flow pulsing tames the breathing mode", "subtitle": "Group meeting"},
    {"layout": "bullets", "title": "The headline", "bullets": ["4x smaller oscillation at 18% duty"]},
    {"layout": "bullets", "title": "Method pipeline", "bullets": ["Pulse the flow", "Measure the current", "Fit the model"]},
    {"layout": "figure", "title": "An optimum near 18% duty", "figure": 1, "caption": "Amplitude versus duty", "bullets": ["Rises again at 24%"]},
    {"layout": "table", "title": "By duty", "columns": ["Duty", "Amplitude"], "rows": [["0%", "42"], ["18%", "11"]]},
]}


@pytest.fixture(scope="module", params=["chromium", "webkit"])
def engine(request):
    with sync_playwright() as pw:
        try:
            b = getattr(pw, request.param).launch()
        except Exception as e:  # noqa: BLE001
            pytest.skip(f"no {request.param} for Playwright: {str(e).splitlines()[0]}")
        yield b
        b.close()


def test_built_in_themes_preview_is_the_file(engine, server, tmp_path):
    """Without a template the Lab theme draws the deck the server planned (a key number as a big number, steps as a
    process, a closing slide added); choosing Conference redraws it dark; the downloaded .pptx has the same slides
    in the same order, with the figure."""
    ctx = engine.new_context(viewport={"width": 1400, "height": 1000}, accept_downloads=True, service_workers="block")
    page = ctx.new_page()
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(server["base"] + "/")
    page.wait_for_function("window.__rb && window.__rb.S && window.RBBlocks && window.RBBlocks.get('slides')")
    # this module's server may hold the template another test uploaded: these slides ask for the built-in themes
    o = dict(THEMED, template="@lab")
    answer = f"A figure first:\n\n```svg\n{SVG}\n```\n\nAnd the slides:\n\n```slides\n{json.dumps(o, indent=2)}\n```\n"
    page.evaluate("document.querySelector('#btn-chat').click()")
    page.evaluate("""(a) => { const rb = window.__rb;
      rb.S.chat = [{ role: 'user', content: 'Slides please' }, { role: 'assistant', content: a, sources: [], passages: [] }];
      rb.renderChat(); }""", answer)
    box = page.locator("#chat-log .msg.assistant .md-visual-slides")
    thumbs = box.locator(".sl-th")
    expect(thumbs).to_have_count(6)  # the five slides and the closing slide the app added
    expect(thumbs.nth(1)).to_contain_text("4x")
    expect(thumbs.nth(1).locator(".sl-num")).to_contain_text("as a big number")
    expect(thumbs.nth(2).locator(".sl-num")).to_contain_text("as a process")
    expect(thumbs.nth(5).locator(".sl-num")).to_contain_text("added")
    expect(thumbs.nth(3).locator(".sp-pic img")).to_have_count(1)  # the figure drawn earlier in the answer
    expect(thumbs.nth(4).locator("table.sp-tab th").first).to_have_text("Duty")
    first_bg = lambda: thumbs.nth(0).locator(".sp").first.evaluate("e => getComputedStyle(e).backgroundImage")
    assert "rgb(31, 95, 173)" in first_bg() and "rgb(20, 63, 120)" in first_bg()  # Lab's title: a blue field, deepening
    box.locator(".sl-look").click()
    box.locator(".sl-gal .sl-gc[data-id='@conference']").click()
    page.wait_for_function("() => { const t = document.querySelector('.md-visual-slides .sl-th .sp'); return t && getComputedStyle(t).backgroundImage.includes('rgb(14, 23, 38)'); }")
    page.wait_for_function("() => window.__rb.S.chat[1].content.includes('@conference')")  # kept in the answer
    with page.expect_download() as dl:
        box.get_by_role("button", name="Download .pptx").click()
    path = tmp_path / "themed.pptx"
    dl.value.save_as(path)
    prs = Presentation(io.BytesIO(path.read_bytes()))
    assert len(prs.slides) == 6
    texts = [[sh.text_frame.text for sh in sl.shapes if sh.has_text_frame and sh.text_frame.text.strip()] for sl in prs.slides]
    assert "Flow pulsing tames the breathing mode" in texts[0] and "4x" in texts[1] and "Questions?" in texts[5]
    # the figure, in its layout's picture placeholder
    assert sum(1 for sh in prs.slides[3].shapes if sh.__class__.__name__ == "PlaceholderPicture") == 1
    assert not errors, errors
    ctx.close()


def test_the_menu_names_the_theme_the_app_chose_and_a_short_deck_is_filled_out(engine, server):
    """No theme picked: the menu says which theme these slides use and why ("Minimal, chosen for a thesis or
    committee review"), not a default they don't use; asked for 10 slides with three, the app adds the structure a
    talk that long has (an outline, key takeaways), from what is there."""
    ctx = engine.new_context(viewport={"width": 1400, "height": 1000}, service_workers="block")
    page = ctx.new_page()
    page.goto(server["base"] + "/")
    page.wait_for_function("window.__rb && window.__rb.S && window.RBBlocks && window.RBBlocks.get('slides')")
    o = {"title": "Thesis progress review", "slides": [
        {"layout": "bullets", "title": "Background", "bullets": ["Hall thrusters oscillate near 20 kHz", "Erosion limits life"]},
        {"layout": "bullets", "title": "Method", "bullets": ["4,000 PIC runs", "A neural surrogate"]},
        {"layout": "bullets", "title": "Results", "bullets": ["Oscillation 30 percent lower", "Same thrust"]}]}
    answer = f"```slides\n{json.dumps(o, indent=2)}\n```\n"
    page.evaluate("document.querySelector('#btn-chat').click()")
    page.evaluate("""(a) => { const rb = window.__rb;
      rb.S.chat = [{ role: 'user', content: 'Make a 10-slide thesis progress review' }, { role: 'assistant', content: a, sources: [], passages: [] }];
      rb.renderChat(); }""", answer)
    box = page.locator("#chat-log .msg.assistant .md-visual-slides")
    first = box.locator(".sl-look")
    if page.evaluate("() => { const d = window.__rbSlidesDefault; return !!d; }"):
        pytest.skip("this server holds a default template")
    expect(first).to_contain_text("chosen for a thesis or committee review")
    titles = box.locator(".sl-th")
    expect(titles).to_have_count(7)  # title, outline, the three, key takeaways, closing
    expect(box).to_contain_text("Key takeaways")  # retried: the deck may still be redrawing
    expect(box).to_contain_text("Outline")
    # every theme can be picked, once each, in the gallery: the chosen one (Minimal) marked with why, and Lab there
    # (it was once dropped, on the assumption the first entry was always Lab)
    first.click()
    gal = box.locator(".sl-gal")
    names = gal.locator(".sl-gc[role=radio] .gn").all_inner_texts()
    from research_brain import slides_design as D
    assert sorted(names) == sorted(v["name"] for v in D.THEMES.values()), names
    expect(gal.locator(".sl-gc[aria-checked=true]")).to_contain_text("Minimal")
    expect(gal.locator(".sl-gc[aria-checked=true]")).to_contain_text("Chosen for a thesis or committee review")
    ctx.close()


def test_a_long_deck_grows_the_strip_instead_of_scrolling_inside_it(engine, server):
    """A 12-slide deck: the strip shows the first slides and "Show all 12 slides", never a scrollbar of its own (a
    thick one on Windows); showing all lists every slide, and "Show fewer slides" folds it again."""
    ctx = engine.new_context(viewport={"width": 1400, "height": 1000}, service_workers="block")
    page = ctx.new_page()
    page.goto(server["base"] + "/")
    page.wait_for_function("window.__rb && window.__rb.S && window.RBBlocks && window.RBBlocks.get('slides')")
    o = {"title": "Group meeting", "theme": "lab", "slides": [{"layout": "title", "title": "Group meeting"}]
         + [{"layout": "bullets", "title": f"Point {i}", "bullets": [f"Finding {i}"]} for i in range(1, 12)]}
    page.evaluate("document.querySelector('#btn-chat').click()")
    page.evaluate("""(a) => { const rb = window.__rb;
      rb.S.chat = [{ role: 'user', content: 'Slides' }, { role: 'assistant', content: a, sources: [], passages: [] }];
      rb.renderChat(); }""", f"```slides\n{json.dumps(o)}\n```\n")
    box = page.locator("#chat-log .msg.assistant .md-visual-slides")
    more = box.locator(".sl-more")
    expect(more).to_contain_text("Show all")
    n = int(more.text_content().split()[2])
    assert box.locator(".sl-th").count() < n
    strip = box.locator(".sl-strip")
    assert strip.evaluate("e => e.scrollHeight <= e.clientHeight + 1 && getComputedStyle(e).overflowY !== 'auto'")
    more.click()
    expect(box.locator(".sl-th")).to_have_count(n)
    assert strip.evaluate("e => e.scrollHeight <= e.clientHeight + 1")  # all of it, still no inner scroll
    expect(more).to_have_text("Show fewer slides")
    more.click()
    assert box.locator(".sl-th").count() < n
    ctx.close()


# ---------------------------------------------------------------- the newer themes: drawn the same here and in the file
CHART = {"title": "Amplitude versus duty", "data": {"values": [{"duty": d, "amp": a} for d, a in
                                                                  ((0, 42), (6, 31), (12, 19), (18, 11), (24, 14))]},
         "mark": {"type": "line", "point": True},
         "encoding": {"x": {"field": "duty", "type": "quantitative", "title": "Duty (%)"},
                      "y": {"field": "amp", "type": "quantitative", "title": "Amplitude (%)"}}}
NEWER = {"title": "Flow pulsing", "slides": [
    {"layout": "title", "title": "Flow pulsing tames the breathing mode", "subtitle": "Group meeting"},
    {"layout": "section", "title": "Results"},
    {"layout": "figure", "title": "An optimum near 18% duty", "figure": 1, "bullets": ["Falls 4x", "Rises again at 24%", "The model agrees"]},
    {"layout": "bullets", "title": "Key takeaways", "bullets": ["Pulsing tames the mode", "18% duty is the optimum"]},
    {"layout": "two-column", "title": "Results and limitations", "left_title": "Results", "left": ["4x smaller"],
     "right_title": "Limitations", "right": ["One operating point"]},
    {"layout": "table", "title": "By duty", "columns": ["Duty", "Amplitude"], "rows": [["0%", "42"], ["18%", "11"], ["24%", "14"]]},
]}


@pytest.mark.parametrize("key", ["blueprint", "nature", "gradient", "chalk"])
def test_newer_themes_draw_the_same_in_the_preview_and_the_file(engine, server, tmp_path, key):
    """Blueprint, Nature, Gradient and Chalk: the preview draws every icon and hand-drawn stroke the file has (as many
    SVG shapes as freeform shapes, slide by slide), the chart is drawn again in the theme's colours with no background
    of its own (it sits on the slide, Chalk's board too), and the table's header keeps the slide's type size."""
    from research_brain import slides_design as D
    t = D.THEMES[key]
    ctx = engine.new_context(viewport={"width": 1400, "height": 1000}, accept_downloads=True, service_workers="block")
    page = ctx.new_page()
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(server["base"] + "/")
    page.wait_for_function("window.__rb && window.__rb.S && window.RBBlocks && window.RBBlocks.get('slides')")
    o = dict(NEWER, template="@" + key)
    answer = f"The chart:\n\n```chart\n{json.dumps(CHART)}\n```\n\n```slides\n{json.dumps(o, indent=1)}\n```\n"
    page.evaluate("document.querySelector('#btn-chat').click()")
    page.evaluate("""(a) => { const rb = window.__rb;
      rb.S.chat = [{ role: 'user', content: 'Slides please' }, { role: 'assistant', content: a, sources: [], passages: [] }];
      rb.renderChat(); }""", answer)
    box = page.locator("#chat-log .msg.assistant .md-visual-slides")
    thumbs = box.locator(".sl-th")
    expect(thumbs).to_have_count(7)  # and the closing slide
    # the chart on the figure slide: drawn again in the theme (its accent colour in the SVG), on the slide's colour
    img = thumbs.nth(2).locator(".sp-pic img")
    accent = t["accent"].lower()
    page.wait_for_function("""([sel, accent]) => { const i = document.querySelectorAll('.md-visual-slides .sl-th')[2];
      const im = i && i.querySelector('.sp-pic img');
      return im && decodeURIComponent(im.src).toLowerCase().includes(accent); }""", arg=["x", accent], timeout=20000)
    # waited for, not read once: a preview arriving late repaints the thumbnails (a detached one reads as '')
    expect(img).to_have_css("background-color", "rgba(0, 0, 0, 0)")
    expect(img).to_have_css("border-top-width", "0px")
    # the table header: the slide's size, not the chat's 12.5px
    th = thumbs.nth(5).locator("table.sp-tab th").first
    td = thumbs.nth(5).locator("table.sp-tab td").first
    # both read from the live thumbnail at once, retried: a late preview can repaint it (a detached cell reads '')
    same = page.wait_for_function("""() => { const t = document.querySelectorAll('#chat-log .msg.assistant .md-visual-slides .sl-th')[5];
      const th = t && t.querySelector('table.sp-tab th'), td = t && t.querySelector('table.sp-tab td');
      if (!th || !td) return false; const a = getComputedStyle(th).fontSize, b = getComputedStyle(td).fontSize;
      return a && b ? [a, b] : false; }""", timeout=20000).json_value()
    assert same[0] == same[1], same
    polys = [thumbs.nth(i).locator("svg.sp-line polygon, svg.sp-line polyline").count() for i in range(7)]
    assert sum(polys) > 0
    with page.expect_download() as dl:
        box.get_by_role("button", name="Download .pptx").click()
    path = tmp_path / f"{key}.pptx"
    dl.value.save_as(path)
    prs = Presentation(io.BytesIO(path.read_bytes()))
    assert len(prs.slides) == 7
    free = [sum(1 for sh in s.shapes if "<a:custGeom>" in sh._element.xml) for s in prs.slides]
    assert free == polys, (free, polys)
    pic = next(sh for sh in prs.slides[2].shapes if sh.__class__.__name__ in ("Picture", "PlaceholderPicture"))
    from PIL import Image
    im = Image.open(io.BytesIO(pic.image.blob)).convert("RGBA")
    assert im.getpixel((2, 2))[3] == 0  # the file's chart: on the slide itself too, as in the preview
    assert not errors, errors
    ctx.close()
