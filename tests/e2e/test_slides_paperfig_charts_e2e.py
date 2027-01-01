"""A paper's figure on a slide, and the deck's charts as PowerPoint's own charts (static/slides.js,
app/slides_paperfig.py, app/slides_chart.py), in Chromium and WebKit (the Mac window's engine).

The slide editor's "Figure from a paper…" lists the papers that have a PDF, shows the figures found in the one
picked as thumbnails, puts the chosen one on the slide with its credit, lets the part of the page shown be moved
and resized (the credit then says "Adapted from") and the credit be rewritten; a figure the paper does not have is
said to be missing and a page is offered to cut it from. The downloaded .pptx holds the picture, the credit and
the reference. A chart of the answer is a real chart in the .pptx unless the Export menu, or the slide, says
"picture".

Run:  python -m pytest -q tests/e2e/test_slides_paperfig_charts_e2e.py     (RB_SHOTS=<folder> keeps screenshots)
"""
from __future__ import annotations

import io
import json
import os
import sys
from pathlib import Path

import pytest

pytest.importorskip("playwright.sync_api")
pytest.importorskip("pptx")
pytest.importorskip("reportlab")
from playwright.sync_api import expect, sync_playwright  # noqa: E402
from pptx import Presentation  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from rb_testserver import run_server  # noqa: E402
import slides_paperfig_fixture as F  # noqa: E402

SHOTS = os.environ.get("RB_SHOTS")
LONG = 60_000
PAPER = {"type": "paper", "title": "Thrust of a Hall thruster on three propellants", "authors": ["Bray, A.", "Ng, K.", "Osei, R."],
         "year": 2002, "venue": "Journal of Propulsion"}
CREDIT = "From Bray et al., Journal of Propulsion 2002, Fig. 3."
CHART = {"kind": "bar", "x": "group", "y": {"field": "rate", "title": "Firing rate", "unit": "Hz"},
         "data": [{"group": "Control", "rate": "4.1 ± 0.3"}, {"group": "Treatment", "rate": "6.8 ± 0.5"}, {"group": "Sham", "rate": "3.9 ± 0.4"}]}


def _deck(figure):
    return {"title": "Paper figures", "template": "@lab", "slides": [
        {"layout": "title", "title": "Paper figures"},
        {"layout": "figure", "title": "Current density peaks on the axis", "figure": figure, "bullets": ["Peak at the exit plane"]},
        {"layout": "bullets", "title": "Points", "bullets": ["One", "Two"]}]}


@pytest.fixture(scope="module")
def server(tmp_path_factory):
    vault = tmp_path_factory.mktemp("vault")
    pdf = tmp_path_factory.mktemp("paper") / "paper.pdf"
    F.build(pdf)
    with run_server(vault, env={"RB_WATCH": "0", "RB_CITES_ON_IMPORT": "0", "RB_POWERPOINT": "0"}) as s:
        yield {"srv": s, "base": s.base, "pdf": pdf}


@pytest.fixture(scope="module", params=["chromium", "webkit"])
def page(request, server):
    with sync_playwright() as pw:
        try:
            b = getattr(pw, request.param).launch()
        except Exception as e:  # noqa: BLE001
            pytest.skip(f"no {request.param} for Playwright: {str(e).splitlines()[0]}")
        ctx = b.new_context(viewport={"width": 1400, "height": 1000}, service_workers="block", accept_downloads=True)
        ctx.set_default_timeout(30_000)
        server["srv"].sign_in(ctx)
        if "nid" not in server:  # the paper and its PDF, through the app's own doors; a second paper has no PDF
            r = ctx.request.post(server["base"] + "/api/notes", data=PAPER)
            assert r.status == 201, r.text()
            server["nid"] = r.json()["id"]
            r = ctx.request.post(f"{server['base']}/api/notes/{server['nid']}/pdf",
                                 multipart={"file": {"name": "paper.pdf", "mimeType": "application/pdf", "buffer": server["pdf"].read_bytes()}}, timeout=LONG)
            assert r.status == 200, r.text()
            r = ctx.request.post(server["base"] + "/api/notes", data={"type": "paper", "title": "A paper without its PDF", "authors": ["Solo, H."], "year": 2011})
            assert r.status == 201, r.text()
        p = ctx.new_page()
        p.engine = request.param
        p.errors = []
        p.on("pageerror", lambda e: p.errors.append(str(e)))
        p.goto(server["base"] + "/")
        p.wait_for_function("window.__rb && window.__rb.S && window.RBBlocks && window.RBBlocks.get('slides')")
        p.evaluate("document.querySelector('#btn-chat').click()")
        p.evaluate("document.querySelector('#chat').style.width = '860px'")
        p.nid = server["nid"]
        yield p
        b.close()


def _shot(target, page, name):
    if SHOTS:
        Path(SHOTS).mkdir(parents=True, exist_ok=True)
        target.screenshot(path=f"{SHOTS}/{page.engine}-{name}.png")


def _show(page, answer):
    page.evaluate("""(a) => { const rb = window.__rb;
      rb.S.chat = [{ role: 'user', content: 'Slides for my talk' }, { role: 'assistant', content: a, sources: [], passages: [] }];
      rb.renderChat(); }""", answer)
    box = page.locator("#chat-log .msg.assistant .md-visual-slides")
    expect(box.locator(".sl-th").first).to_be_visible()
    return box


def _download(page, box):
    with page.expect_download(timeout=LONG) as dl:
        box.get_by_role("button", name="Download .pptx").click()
    return Presentation(io.BytesIO(Path(dl.value.path()).read_bytes()))


def _figure_slide(prs):
    for sl in prs.slides:
        texts = [sh.text_frame.text for sh in sl.shapes if sh.has_text_frame]
        if any("Current density peaks on the axis" in t for t in texts):
            return sl, texts
    raise AssertionError("the figure's slide is not in the file")


def _pictures(sl):
    return [sh for sh in sl.shapes if sh._element.tag.endswith("}pic")]


def _charts(sl):
    return [sh for sh in sl.shapes if getattr(sh, "has_chart", False) and sh.has_chart]


def test_pick_a_papers_figure_adjust_the_part_shown_and_export(page):
    box = _show(page, f"```slides\n{json.dumps(_deck(0))}\n```\n")
    box.locator(".sl-th").nth(1).click()
    ed = box.locator(".sl-editor")
    opener = ed.locator(".sl-pfbtn")
    expect(opener).to_have_text("Figure from a paper…")
    opener.click()
    # 1. the paper: only the one with a PDF is offered; the search narrows the list
    rows = ed.locator(".sl-pflist button")
    expect(rows).to_have_count(1, timeout=LONG)
    expect(rows.first).to_contain_text("Thrust of a Hall thruster")
    expect(rows.first).to_contain_text("Bray et al. 2002")
    q = ed.locator(".sl-pfq")
    q.fill("tokamak")
    expect(rows).to_have_count(0)
    expect(ed.locator(".sl-pfnote").first).to_have_text("No paper with a PDF matches.")
    q.fill("hall thruster")
    expect(rows).to_have_count(1)
    rows.first.click()
    # 2. the figures found in it, as pictures
    thumbs = ed.locator(".sl-pfthumb")
    expect(thumbs).to_have_count(4, timeout=LONG)
    assert [t.get_attribute("data-n") for t in thumbs.all()] == ["1", "2", "3", "4"]
    page.wait_for_function("(e) => [...e.querySelectorAll('.sl-pfthumb img')].every((i) => i.complete && i.naturalWidth > 100)", arg=ed.element_handle(), timeout=LONG)
    expect(ed.locator(".sl-pfperm")).to_have_text("Reusing a published figure may need the publisher's permission. The credit stays on the slide.")
    _shot(ed.locator(".sl-pf"), page, "paperfig-picker")
    thumbs.nth(2).click()
    # the slide shows it, with its credit under it; the editor says which figure it is
    th = box.locator(".sl-th").nth(1)
    expect(th.locator(".sp-pic img")).to_be_visible(timeout=LONG)
    page.wait_for_function("(t) => { const i = t.querySelector('.sp-pic img'); return i && i.complete && i.naturalWidth > 300; }", arg=th.element_handle(), timeout=LONG)
    assert "/api/slides/paperfig/" in th.locator(".sp-pic img").get_attribute("src")
    assert th.locator(".sp-pic img").get_attribute("alt").startswith("Figure 3. Ion current density")
    expect(th).to_contain_text(CREDIT)
    expect(ed.locator(".sl-pfname")).to_have_text("Fig. 3 of Bray et al. 2002")
    expect(ed.locator(".sl-pfthumb.on")).to_have_attribute("data-n", "3")
    expect(ed.locator(".sl-pfcredit")).to_have_value(CREDIT)
    expect(ed.locator(".sl-pf")).to_contain_text("In the references: A. Bray, K. Ng, and R. Osei, Thrust of a Hall thruster on three propellants")
    # 3. the part of the page shown: the frame stands on the figure as found; it moves with the keys and the mouse
    frame = ed.locator(".sl-pfcrop")
    expect(frame).to_be_visible()
    expect(ed.locator(".sl-pfpagesel")).to_have_value("2")
    page.wait_for_function("(e) => { const i = e.querySelector('.sl-pfpage img'); return i && i.complete && i.naturalWidth > 500; }", arg=ed.element_handle(), timeout=LONG)
    before = [float(v) for v in frame.get_attribute("data-box").split(",")]
    frame.scroll_into_view_if_needed()
    frame.focus()
    for _ in range(3):
        page.keyboard.press("Shift+ArrowLeft")   # narrower: its right edge comes in
    page.keyboard.press("ArrowUp")
    after = [float(v) for v in frame.get_attribute("data-box").split(",")]
    assert after[2] < before[2] - 10 and after[0] == pytest.approx(before[0], abs=0.2) and after[1] > before[1] + 3, (before, after)
    r = frame.bounding_box()
    page.mouse.move(r["x"] + r["width"] / 2, r["y"] + r["height"] / 2)
    page.mouse.down()
    page.mouse.move(r["x"] + r["width"] / 2 - 12, r["y"] + r["height"] / 2, steps=4)
    page.mouse.up()
    dragged = [float(v) for v in frame.get_attribute("data-box").split(",")]
    assert dragged[0] < after[0] - 2 and dragged[2] - dragged[0] == pytest.approx(after[2] - after[0], abs=0.5), "dragging moves the frame"
    _shot(ed.locator(".sl-pf"), page, "paperfig-crop")
    ed.locator(".sl-pfuse").click()
    expect(ed.locator(".sl-pfcredit")).to_have_value("Adapted from Bray et al., Journal of Propulsion 2002, Fig. 3.", timeout=LONG)
    expect(ed.locator(".sl-pfhow")).to_have_value("adapted")
    expect(th).to_contain_text("Adapted from Bray et al.")
    page.wait_for_function("(t) => { const i = t.querySelector('.sp-pic img'); return i && i.complete && i.naturalWidth > 300 && /box=/.test(i.src); }", arg=th.element_handle(), timeout=LONG)
    want = ",".join(f"{v:.1f}" for v in dragged)
    assert f"box={want}" in th.locator(".sp-pic img").get_attribute("src"), "the part chosen is the part shown"
    # 4. the credit can be rewritten
    cr = ed.locator(".sl-pfcredit")
    cr.fill("Redrawn after Bray et al. (2002), Fig. 3")
    expect(th).to_contain_text("Redrawn after Bray et al. (2002), Fig. 3", timeout=LONG)
    _shot(box.locator(".sl-big .sl-slide").first, page, "paperfig-slide")
    # the file: the picture with the caption as its alternative text, the credit, the reference
    prs = _download(page, box)
    sl, texts = _figure_slide(prs)
    pics = _pictures(sl)
    assert len(pics) == 1 and max(pics[0].image.size) > 1000
    assert pics[0]._element.xpath(".//p:cNvPr")[0].get("descr").startswith("Figure 3. Ion current density")
    assert any("Redrawn after Bray et al. (2002), Fig. 3" in t for t in texts), texts
    everything = " ".join(sh.text_frame.text for s2 in prs.slides for sh in s2.shapes if sh.has_text_frame)
    assert "A. Bray, K. Ng, and R. Osei, Thrust of a Hall thruster on three propellants, Journal of Propulsion (2002)." in everything
    assert not page.errors, page.errors


def test_a_figure_the_paper_does_not_have_offers_a_page_to_cut_it_from(page):
    box = _show(page, f"```slides\n{json.dumps(_deck(f'Fig. 12 in [[{page.nid}]]'))}\n```\n")
    th = box.locator(".sl-th").nth(1)
    expect(th).to_contain_text("Insert: Fig. 12 in Bray et al. 2002")
    assert th.locator(".sp-pic img").count() == 0, "no other figure stands in for it"
    th.click()
    ed = box.locator(".sl-editor")
    expect(ed.locator(".sl-pfname")).to_have_text("Fig. 12 of Bray et al. 2002")
    expect(ed.locator(".sl-pfwhy")).to_have_text("Figure 12 could not be found in this paper: choose a page and the part of it to show.")
    ed.locator(".sl-pfchange").click()
    expect(ed.locator(".sl-pfthumb")).to_have_count(4, timeout=LONG)
    assert ed.locator(".sl-pfthumb.on").count() == 0
    assert ed.locator(".sl-pfcrop").count() == 0
    ed.locator(".sl-pfpagesel").select_option("3")
    frame = ed.locator(".sl-pfcrop")
    expect(frame).to_be_visible()
    page.wait_for_function("(e) => { const i = e.querySelector('.sl-pfpage img'); return i && i.complete && i.naturalWidth > 500; }", arg=ed.element_handle(), timeout=LONG)
    # a corner resizes it
    frame.scroll_into_view_if_needed()
    before = [float(v) for v in frame.get_attribute("data-box").split(",")]
    h = frame.locator("i[data-h=se]").bounding_box()
    page.mouse.move(h["x"] + h["width"] / 2, h["y"] + h["height"] / 2)
    page.mouse.down()
    page.mouse.move(h["x"] + h["width"] / 2 - 20, h["y"] + h["height"] / 2 - 15, steps=4)
    page.mouse.up()
    after = [float(v) for v in frame.get_attribute("data-box").split(",")]
    assert after[2] < before[2] - 5 and after[1] > before[1] + 5 and after[0] == before[0] and after[3] == before[3], (before, after)
    ed.locator(".sl-pfuse").click()
    expect(th.locator(".sp-pic img")).to_be_visible(timeout=LONG)
    assert "page=3" in th.locator(".sp-pic img").get_attribute("src")
    expect(ed.locator(".sl-pfcredit")).to_have_value("Adapted from Bray et al., Journal of Propulsion 2002, Fig. 12.")
    assert ed.locator(".sl-pfwhy").count() == 0
    # Remove takes it off the slide again
    ed.get_by_role("button", name="Remove", exact=True).click()
    expect(th.locator(".sp-pic img")).to_have_count(0, timeout=LONG)
    expect(ed.locator(".sl-pfbtn")).to_be_visible()
    assert not page.errors, page.errors


def test_charts_are_editable_in_powerpoint_unless_the_deck_or_the_slide_says_pictures(page):
    answer = f"The figure:\n\n```chart\n{json.dumps(CHART)}\n```\n\nThe slides:\n\n```slides\n{json.dumps(_deck(1))}\n```\n"
    box = _show(page, answer)
    expect(page.locator("#chat-log .md-visual-chart .rb-chart svg").first).to_be_visible(timeout=LONG)
    th = box.locator(".sl-th").nth(1)
    expect(th.locator(".sp-pic img")).to_be_visible(timeout=LONG)   # the slides here show the app's own chart
    msg = box.locator(".sl-msg")
    # as made: a real chart with the block's numbers
    prs = _download(page, box)
    sl, _t = _figure_slide(prs)
    assert len(_charts(sl)) == 1 and not _pictures(sl)
    s = _charts(sl)[0].chart.plots[0].series[0]
    assert list(_charts(sl)[0].chart.plots[0].categories) == ["Control", "Treatment", "Sham"] and list(s.values) == [4.1, 6.8, 3.9]
    expect(msg).to_contain_text("1 chart is editable in PowerPoint (click one, then Edit Data).")
    # the deck's choice, in the Export menu
    box.locator(".sl-exportbtn").click()
    item = box.locator(".sl-menu .sl-chartsas")
    expect(item).to_have_attribute("aria-checked", "true")
    expect(item).to_contain_text("Charts editable in PowerPoint")
    _shot(box.locator(".sl-menu"), page, "charts-menu")
    item.click()
    expect(box.locator(".sl-menu")).to_be_hidden()
    expect(msg).to_have_text("Charts will be pictures in the PowerPoint file.")
    sl, _t = _figure_slide(_download(page, box))
    assert not _charts(sl) and len(_pictures(sl)) == 1
    box.locator(".sl-exportbtn").click()
    expect(box.locator(".sl-menu .sl-chartsas")).to_have_attribute("aria-checked", "false")
    page.keyboard.press("Escape")
    # one slide can say otherwise
    box.locator(".sl-th").nth(1).click()
    pick = box.locator(".sl-editor .sl-chartas")
    expect(pick.locator("option").first).to_have_text("As the deck says (a picture)")
    pick.select_option("editable")
    sl, _t = _figure_slide(_download(page, box))
    assert len(_charts(sl)) == 1 and not _pictures(sl)
    # and back: the deck's charts editable, this slide a picture
    box.locator(".sl-exportbtn").click()
    box.locator(".sl-menu .sl-chartsas").click()
    pick = box.locator(".sl-editor .sl-chartas")   # the slide is still open in the editor, which says the new choice
    expect(pick.locator("option").first).to_have_text("As the deck says (editable)")
    pick.select_option("pictures")
    sl, _t = _figure_slide(_download(page, box))
    assert not _charts(sl) and len(_pictures(sl)) == 1
    assert not page.errors, page.errors


def test_the_box_you_type_in_stays_while_what_is_around_it_is_drawn_again(page):
    """The search for a paper while papers are found, and the words of a slide while the plan puts it in the backup."""
    same = "document.activeElement === window.__box"
    box = _show(page, f"```slides\n{json.dumps(_deck(0))}\n```\n")
    box.locator(".sl-th").nth(1).click()
    ed = box.locator(".sl-editor")
    title = ed.get_by_role("textbox").first
    title.click()
    page.evaluate("window.__box = document.activeElement")

    def moved(route):
        d = route.fetch().json()
        for p in d["planned"]:
            p["backup"] = p["moved"] = True
        route.fulfill(json=d)
    page.route("**/api/slides/preview", moved)
    with page.expect_response("**/api/slides/preview"):
        page.keyboard.press("End")
        page.keyboard.type(" ab")
    page.wait_for_timeout(500)
    assert page.evaluate(same)
    page.keyboard.type("cd")
    assert title.input_value().endswith(" abcd")
    page.evaluate("document.activeElement.blur()")
    expect(ed).to_contain_text("moved there by the app")  # shown once you have left it
    page.unroute("**/api/slides/preview")
    ed.locator(".sl-pfbtn").click()
    expect(ed.locator(".sl-pflist button")).to_have_count(1, timeout=LONG)
    q = ed.locator(".sl-pfq")
    q.click()
    page.evaluate("window.__box = document.activeElement")
    page.keyboard.type("toka")
    expect(ed.locator(".sl-pflist button")).to_have_count(0)
    assert page.evaluate(same)
    page.keyboard.type("mak")
    expect(q).to_have_value("tokamak")
    assert not page.errors
