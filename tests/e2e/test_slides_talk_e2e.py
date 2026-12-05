"""Talk skeletons and the new layouts in the slide editor (static/slides.js, app/slides_skeleton.py): a skeleton is
offered from the request's wording and picked in the Talk plan, which shows the budget used and each beat as met or
missing; slides over the budget go to backup, numbered B1, B2, ...; a slide is switched to the dated timeline, the
comparison matrix and the backup divider; and the deck is downloaded as a .pptx. In Chromium and WebKit (the Mac
window's engine).

Run:  python -m pytest -q tests/e2e/test_slides_talk_e2e.py     (RB_SHOTS=<folder> keeps screenshots)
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
from playwright.sync_api import expect, sync_playwright  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from rb_testserver import run_server  # noqa: E402
from test_slides_talk import TALK  # noqa: E402

SHOTS = os.environ.get("RB_SHOTS")
FREE = {k: v for k, v in TALK.items() if k != "skeleton"}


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
        ctx = b.new_context(viewport={"width": 1400, "height": 1000}, service_workers="block", accept_downloads=True)
        p = ctx.new_page()
        p.engine = request.param
        p.errors = []
        p.on("pageerror", lambda e: p.errors.append(str(e)))
        p.goto(server["base"] + "/")
        p.wait_for_function("window.__rb && window.__rb.S && window.RBBlocks && window.RBBlocks.get('slides')")
        p.evaluate("document.querySelector('#btn-chat').click()")
        p.evaluate("document.querySelector('#chat').style.width = '780px'")
        yield p
        b.close()


def _show(page, outline, question="Slides"):
    page.evaluate("""([q, a]) => { const rb = window.__rb;
      rb.S.chat = [{ role: 'user', content: q }, { role: 'assistant', content: a, sources: [], passages: [] }];
      rb.renderChat(); }""", [question, f"```slides\n{json.dumps(outline)}\n```\n"])
    box = page.locator("#chat-log .msg.assistant .md-visual-slides")
    expect(box.locator(".sl-th").first).to_be_visible()
    return box


def _all(box):
    more = box.locator(".sl-strip > .sl-more")
    if more.count() and "Show all" in more.first.inner_text():
        more.first.click()


def _labels(box):
    return [t.strip() for t in box.locator(".sl-th .sl-num").all_inner_texts()]


def test_a_skeleton_is_offered_picked_and_shows_its_budget_and_beats(page):
    box = _show(page, FREE, "Make the slides for my 12 minute talk at the conference")
    # offered from the wording of the request, not chosen for the user
    offer = box.locator(".sl-talksum")
    expect(offer).to_contain_text("reads like a 12-minute conference talk")
    expect(box.locator(".sl-n")).to_have_text("18 slides")
    assert not any(t.startswith("B") for t in _labels(box))
    offer.locator(".sl-tk-use").click()
    # picked: the summary says the budget used and the beats; four slides over the budget went to backup
    expect(offer.locator(".sl-tk-open")).to_contain_text("12-minute conference talk")
    expect(offer.locator(".sl-tk-used")).to_have_text("12 of 9 to 12 slides")
    expect(offer.locator(".sl-tk-beats")).to_have_text("all 6 beats")
    expect(box.locator(".sl-n")).to_have_text("14 slides + 4 backup")
    _all(box)
    labels = _labels(box)
    assert labels[0].startswith("1") and labels[13].startswith("14") and labels[14].startswith("Backup")
    assert [t.split()[0] for t in labels[15:]] == ["B1", "B2", "B3", "B4"] and all("moved to backup" in t for t in labels[15:])
    # the panel: the skeleton, the budget, each beat with its slide
    box.locator(".sl-talkbtn").click()
    panel = box.locator(".sl-talk")
    expect(panel).to_be_visible()
    expect(panel.locator("select")).to_have_value("conference-12")
    expect(panel.locator(".sl-tk-budget")).to_contain_text("12 of 9 to 12 content slides")
    beats = panel.locator(".sl-beats li")
    expect(beats).to_have_count(6)
    expect(panel.locator(".sl-beats li.met")).to_have_count(6)
    assert all(b.locator("svg").count() == 1 for b in beats.all())  # met or missing is a drawn mark, not a character
    expect(panel).to_contain_text("Does not belong in it")
    expect(panel).to_contain_text("4 backup slides after the closing slide, numbered B1 to B4")
    if SHOTS:
        box.screenshot(path=str(Path(SHOTS) / f"talk-panel-{page.engine}.png"))
    # a beat leads to its slide
    panel.locator(".sl-beats li[data-beat=limits] .sl-more").click()
    expect(box.locator(".sl-ed input[type=text]").first).to_have_value("Limits of this study")
    expect(box.locator(".sl-ed select").nth(1).locator("option").first).to_have_text("Found by the app: Limits")
    # the backup slides are reached from the panel; unticking one keeps it in the talk, whatever the budget says
    # (the app then gives up the next weakest slide instead)
    panel.locator(".sl-tk-backup").click()
    bk = box.locator(".sl-ed .sl-bk")
    expect(bk).to_be_checked()
    expect(box.locator(".sl-ed .sl-chk").last).to_contain_text("moved there by the app")
    title = box.locator(".sl-ed input[type=text]").first.input_value()
    bk.uncheck()
    expect(bk).not_to_be_checked()
    expect(offer.locator(".sl-tk-used")).to_have_text("12 of 9 to 12 slides")
    expect(box.locator(".sl-n")).to_have_text("14 slides + 4 backup")
    saved = json.loads(page.evaluate("window.__rb.S.chat[1].content").split("```slides\n")[1].split("\n```")[0])
    assert saved["skeleton"] == "conference-12" and next(s for s in saved["slides"] if s["title"] == title)["backup"] is False
    kept = box.locator(f'.sl-th[title*="{title}"]')
    expect(kept).to_have_count(1)
    expect(kept).not_to_have_class("sl-th bk")
    expect(kept.locator(".sl-num")).not_to_contain_text("backup")
    # ticking a slide of the talk makes it a backup slide (the app then has one fewer to give up): its beat is missing
    box.locator(".sl-th").nth(1).locator(".sl-slide").click()
    bk = box.locator(".sl-ed .sl-bk")
    expect(bk).not_to_be_checked()
    bk.check()
    expect(box.locator(".sl-th").nth(1)).not_to_have_attribute("title", "Slide 2: Why the breathing mode matters. Click to edit")
    expect(box.locator(".sl-n")).to_have_text("14 slides + 4 backup")
    expect(offer.locator(".sl-tk-beats")).to_contain_text("missing: The question and why it matters")
    page.wait_for_timeout(100)
    assert page.errors == []


def test_a_missing_beat_is_shown_and_another_skeleton_can_be_picked(page):
    lacking = {**TALK, "slides": [s for s in TALK["slides"] if s.get("title") != "Takeaway"]}
    box = _show(page, lacking)
    summ = box.locator(".sl-talksum")
    expect(summ.locator(".sl-tk-beats")).to_have_text("5 of 6 beats, missing: The takeaway")
    summ.locator(".sl-tk-open").click()
    panel = box.locator(".sl-talk")
    miss = panel.locator(".sl-beats li.missing")
    expect(miss).to_have_count(1)
    expect(miss).to_contain_text("The takeaway")
    expect(miss).to_contain_text("missing")
    # the deck's first slide carries the reason in its score
    q = box.locator(".sl-th").first.locator(".sl-q")
    assert "is missing: the takeaway" in q.get_attribute("title")
    # another skeleton: its own budget and beats
    panel.locator("select").select_option("lightning")
    expect(summ.locator(".sl-tk-open")).to_contain_text("Lightning talk")
    expect(panel.locator(".sl-beats li")).to_have_count(3)
    expect(panel.locator(".sl-tk-budget")).to_contain_text("of 3 to 5 content slides")
    panel.locator("select").select_option("")
    expect(summ).to_be_hidden()
    expect(box.locator(".sl-n")).to_have_text("17 slides")
    assert page.errors == []


def test_a_slide_switches_to_the_timeline_the_matrix_and_the_backup_divider_and_the_deck_exports(page):
    deck = {"title": "Program", "slides": [
        {"layout": "title", "title": "Pulsed flow program"},
        {"layout": "bullets", "title": "Plan", "bullets": ["2026-03: First pulsed tests", "2027-02: Life test starts", "2029: Flight demonstration"]},
        {"layout": "table", "title": "Options", "columns": ["", "Passive filter", "Pulsed flow"], "rows": [["No added mass", "no", "yes"], ["Flight proven", "yes", "partial"]]},
        {"layout": "bullets", "title": "Spare one", "bullets": ["Kept for the questions", "Not shown in the talk"]},
        {"layout": "bullets", "title": "Spare two", "bullets": ["Also kept for the questions", "Also not shown"]},
    ]}
    box = _show(page, deck)
    th = box.locator(".sl-th")
    kind = box.locator(".sl-ed select").first
    # the layout menu has the three new layouts
    th.nth(1).locator(".sl-slide").click()
    names = kind.locator("option").all_inner_texts()
    assert {"Timeline (dated)", "Comparison matrix", "Backup divider"} <= set(names)
    # 1: a list of dated points becomes a timeline: its events on an axis, to scale
    kind.select_option("timeline")
    big = box.locator(".sl-big .sl-slide")
    expect(big.locator("[data-role=event-label]")).to_have_count(3)
    expect(big.locator("[data-role=axis]")).to_have_count(1)
    expect(box.locator(".sl-ed textarea").first).to_have_value("2026-03 | First pulsed tests\n2027-02 | Life test starts\n2029 | Flight demonstration")
    xs = page.evaluate("""() => [...document.querySelectorAll('.sl-big .sl-slide [data-role=event]')].map((n) => { const r = n.getBoundingClientRect(); return r.left + r.width / 2; }).sort((a, b) => a - b)""")
    assert len(xs) == 3 and (xs[1] - xs[0]) / (xs[2] - xs[0]) == pytest.approx(337 / 1203, abs=0.02)  # 15 Mar 2026, 15 Feb 2027, 1 Jul 2029
    box.locator(".sl-ed .sl-chk input").first.check()
    expect(big.locator("[data-role=today-tag]")).to_have_count(1)
    # 2: a table of yes and no becomes a comparison matrix: its marks drawn, one option brought out
    th.nth(2).locator(".sl-slide").click()
    kind = box.locator(".sl-ed select").first
    kind.select_option("matrix")
    big = box.locator(".sl-big .sl-slide")
    expect(big.locator("[data-role=mark]")).to_have_count(4)
    expect(big.locator("[data-role=option]")).to_have_count(2)
    assert not set(big.inner_text()) & set("✓✔✗✘")
    box.locator(".sl-ed input[inputmode=numeric]").fill("2")
    expect(big.locator("[data-role=emphasis]")).to_have_count(1)
    # 3: a slide becomes the backup divider: what follows it is backup, numbered on its own
    th.nth(3).locator(".sl-slide").click()
    kind = box.locator(".sl-ed select").first
    kind.select_option("backup")
    expect(box.locator(".sl-n")).to_have_text("3 slides + 1 backup")
    expect(th.nth(3).locator(".sl-num")).to_contain_text("Backup")
    expect(th.nth(4).locator(".sl-num")).to_contain_text("B1")
    th.nth(3).locator(".sl-slide").click()
    if not box.locator(".sl-big .sl-slide").count():
        th.nth(3).locator(".sl-slide").click()
    expect(box.locator(".sl-big .sl-slide")).to_contain_text("Slide B1, for the questions")
    if SHOTS:
        box.screenshot(path=str(Path(SHOTS) / f"talk-layouts-{page.engine}.png"))
    # the file: each new layout on its own slide layout, the backup slide numbered B1
    with page.expect_download() as dl:
        box.locator(".sl-btn.sl-main[data-label='Download .pptx']").click()
    from pptx import Presentation
    prs = Presentation(io.BytesIO(Path(dl.value.path()).read_bytes()))
    lays = [s.slide_layout.name for s in prs.slides]
    assert lays[1] == "Timeline" and lays[2] == "Comparison" and lays[3] == "Backup", lays
    nums = [sh.text_frame.text for sh in prs.slides[4].placeholders if "SLIDE_NUMBER" in str(sh.placeholder_format.type)]
    assert nums == ["B1"]
    assert page.errors == []
