"""Export and presenter view of a deck (static/slides.js, static/present.html, app/slides_pdf.py): the Export menu
saves the deck as a PDF and as a handout (the download arrives and is a PDF); Presenter view opens a second window
with the current slide, the next one, the notes and a timer that counts down against the talk's length, the two
windows move in step from either one's keys, B blacks both, a number then Enter goes to a slide (B1: a backup
slide), Esc ends both; where no second window can be opened the presenter view is shown in the one window. In
Chromium and WebKit (the Mac window's engine).

Run:  python -m pytest -q tests/e2e/test_slides_present_e2e.py     (RB_SHOTS=<folder> keeps screenshots)
"""
from __future__ import annotations

import io
import json
import math
import os
import sys
from pathlib import Path

import pytest

pytest.importorskip("playwright.sync_api")
pytest.importorskip("pptx")
pypdf = pytest.importorskip("pypdf")
from playwright.sync_api import expect, sync_playwright  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from rb_testserver import run_server  # noqa: E402
from test_slides_pdf import DECK  # noqa: E402

SHOTS = os.environ.get("RB_SHOTS")
CHART = {"kind": "line", "title": "Flux against pressure", "x": {"field": "p", "title": "Pressure (Pa)"}, "y": {"field": "flux", "title": "Ion flux"},
         "data": [{"p": 0.5, "flux": 1.9}, {"p": 1, "flux": 1.6}, {"p": 2, "flux": 1.25}, {"p": 3, "flux": 1.1}, {"p": 5, "flux": 1.0}]}
ANSWER = f"The figure:\n\n```chart\n{json.dumps(CHART)}\n```\n\nThe slides:\n\n```slides\n{json.dumps(DECK)}\n```\n"
N = 12  # the deck as planned: ten slides, the backup divider, one backup slide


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
        ctx.set_default_timeout(30_000)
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


def _shot(target, page, name):
    if SHOTS:
        Path(SHOTS).mkdir(parents=True, exist_ok=True)
        target.screenshot(path=f"{SHOTS}/{page.engine}-{name}.png")


def _show(page):
    page.evaluate("""(a) => { const rb = window.__rb;
      rb.S.chat = [{ role: 'user', content: 'Slides for my talk' }, { role: 'assistant', content: a, sources: [], passages: [] }];
      rb.renderChat(); }""", ANSWER)
    box = page.locator("#chat-log .msg.assistant .md-visual-slides")
    expect(box.locator(".sl-th").first).to_be_visible()
    expect(page.locator("#chat-log .md-visual-chart .rb-chart svg").first).to_be_visible()
    more = box.locator(".sl-strip > .sl-more")
    for _ in range(40):  # the strip is drawn again as the figure arrives: all the slides, whenever it folds them
        if box.locator(".sl-th").count() == N:
            break
        if more.count() and "Show all" in more.first.inner_text():
            more.first.click()
        page.wait_for_timeout(150)
    expect(box.locator(".sl-th")).to_have_count(N)
    expect(box.locator(".sl-th").nth(3).locator(".sp-pic img")).to_be_visible()  # the chart is on its slide
    _still(page)
    return box


def _still(page):
    """Wait until the chat log has stopped moving. A drawn or narrowed chat goes to its end a little later (its
    height has changed), some 1,800 px here: a click made just then was pressed on one thing and let go on another,
    so nothing was clicked (Linux WebKit, the release run of 2.8.21: the Export menu's Presenter view was pressed,
    the menu stayed open and no view came; made to happen on a Mac by moving the log one menu row between the
    press and the release)."""
    page.wait_for_function("""() => { const L = document.querySelector('#chat-log'), now = `${L.scrollTop}/${L.scrollHeight}`;
        if (window.__logAt !== now) { window.__logAt = now; window.__logSince = performance.now(); }
        return performance.now() - window.__logSince > 500; }""", timeout=15_000, polling=50)


def _pdf(download):
    raw = Path(download.path()).read_bytes()
    assert raw[:5] == b"%PDF-", raw[:20]
    return pypdf.PdfReader(io.BytesIO(raw))


def _pick(box, name):
    box.locator(".sl-exportbtn").click()
    menu = box.locator(".sl-menu")
    expect(menu).to_be_visible()
    menu.get_by_role("menuitem", name=name).click()
    expect(menu).to_be_hidden()


def test_export_menu_saves_the_deck_as_a_pdf_and_as_a_handout(page):
    box = _show(page)
    bar = box.locator(".sl-bar")
    # the new buttons are on the toolbar's one line
    tops = bar.evaluate("(b) => [...b.querySelectorAll('button')].filter((x) => x.getClientRects().length && !x.closest('[role=menu]')).map((x) => Math.round(x.getBoundingClientRect().top))")
    assert len(set(tops)) == 1 and len(tops) >= 8, tops
    _shot(bar, page, "toolbar-780")
    # the menu: opened by the button, closed by Esc with the focus back on it
    box.locator(".sl-exportbtn").click()
    expect(box.locator(".sl-menu [role=menuitem]")).to_have_count(2)
    _shot(box, page, "export-menu")
    page.keyboard.press("Escape")
    expect(box.locator(".sl-menu")).to_be_hidden()
    assert page.evaluate("document.activeElement.classList.contains('sl-exportbtn')")
    # PDF: one page per slide, in the slide's shape, its words as text, the chart on its page
    with page.expect_download(timeout=60_000) as dl:
        _pick(box, "PDF")
    # WebKit on Linux suggests the name with _ for each space
    assert dl.value.suggested_filename.replace("_", " ") == "Sheath flows in magnetised plasmas.pdf"
    r = _pdf(dl.value)
    assert len(r.pages) == N
    assert (float(r.pages[0].mediabox.width), float(r.pages[0].mediabox.height)) == (960.0, 540.0)
    assert "Ions reach the sound speed at the sheath edge" in r.pages[1].extract_text()
    fig = r.pages[3].extract_text()
    assert "Pressure (Pa)" in fig and "The flux falls with pressure" in fig  # the chart came as vectors, its labels as words
    expect(box.locator(".sl-msg")).to_contain_text("Downloaded Sheath flows in magnetised plasmas.pdf")
    assert "couldn" not in box.locator(".sl-msg").inner_text()
    # handout: three slides a page with the notes, on A4
    _pick(box, "Handout")
    hand = box.locator(".sl-hand")
    expect(hand).to_be_visible()
    hand.get_by_label("Slides per page").select_option("3")
    hand.get_by_label("Speaker notes").check()
    hand.get_by_label("Paper").select_option("a4")
    _shot(hand, page, "handout-panel")
    with page.expect_download(timeout=60_000) as dl:
        hand.get_by_role("button", name="Make the handout").click()
    assert dl.value.suggested_filename.replace("_", " ") == "Sheath flows in magnetised plasmas handout.pdf"
    r = _pdf(dl.value)
    assert len(r.pages) == math.ceil(N / 3)
    assert (round(float(r.pages[0].mediabox.width)), round(float(r.pages[0].mediabox.height))) == (595, 842)
    first = r.pages[0].extract_text()
    assert "Explain the Bohm criterion slowly." in first and "Page 1 of 4" in first
    # six a page on Letter, without notes
    hand.get_by_label("Slides per page").select_option("6")
    hand.get_by_label("Speaker notes").uncheck()
    hand.get_by_label("Paper").select_option("letter")
    with page.expect_download(timeout=60_000) as dl:
        hand.get_by_role("button", name="Make the handout").click()
    r = _pdf(dl.value)
    assert len(r.pages) == 2 and round(float(r.pages[0].mediabox.width)) == 612
    assert "Explain the Bohm criterion" not in r.pages[0].extract_text()
    hand.get_by_role("button", name="Close").click()
    expect(hand).to_be_hidden()
    assert page.errors == []


def _pos(win):
    return win.locator(".sl-pv-pos").inner_text().split("\n")[0].strip()


def test_presenter_view_two_windows_in_step(page):
    box = _show(page)
    with page.expect_popup() as pop:
        box.locator(".sl-presbtn").click()
    pv = pop.value
    pv.errors = []
    pv.on("pageerror", lambda e: pv.errors.append(str(e)))
    pv.set_viewport_size({"width": 1180, "height": 760})
    view = pv.locator(".sl-pv")
    expect(view).to_be_visible()
    aud = page.locator(".sl-present")
    expect(aud).to_be_visible()
    # the presenter window: the current slide, the next one, the notes, the position
    expect(view.locator(".sl-pv-pos")).to_contain_text("1 / 10")
    expect(view.locator(".sl-pv-stage .sl-slide")).to_contain_text("Sheath flows in magnetised plasmas")
    expect(view.locator(".sl-pv-next .sl-slide")).to_contain_text("Ions reach the sound speed")
    expect(view.locator(".sl-pv-notes")).to_have_text("Welcome everyone. Thank the organisers.")
    expect(aud.locator(".sl-stage .sl-slide")).to_contain_text("Sheath flows in magnetised plasmas")
    # the slides are drawn in their own fonts in the new window too
    assert pv.evaluate("document.fonts.check('16px \"Source Sans 3\"')")
    # keys in the presenter window move both
    view.focus()
    pv.keyboard.press("ArrowRight")
    expect(view.locator(".sl-pv-pos")).to_contain_text("2 / 10")
    expect(aud.locator(".sl-stage .sl-slide")).to_contain_text("Ions reach the sound speed")
    expect(view.locator(".sl-pv-notes")).to_contain_text("Explain the Bohm criterion slowly.")
    assert "22px" == view.locator(".sl-pv-notes").evaluate("(n) => getComputedStyle(n).fontSize")  # readable
    pv.keyboard.press("Space")
    pv.keyboard.press("PageDown")
    expect(view.locator(".sl-pv-pos")).to_contain_text("4 / 10")
    expect(aud.locator(".sl-pbar")).to_contain_text("4 / 10")
    expect(view.locator(".sl-pv-stage .sp-pic img")).to_be_visible()  # the chart, handed over to the new window
    expect(view.locator(".sl-pv-next .sl-slide")).to_contain_text("Three probes agree")
    _shot(pv, page, "presenter-window")
    _shot(page, page, "audience-window")
    # keys in the slides window move the presenter window
    aud.focus()
    page.keyboard.press("ArrowLeft")
    expect(view.locator(".sl-pv-pos")).to_contain_text("3 / 10")
    expect(view.locator(".sl-pv-stage .sl-math").first).to_be_visible()  # the equation, drawn in both
    expect(aud.locator(".sl-stage .sl-math").first).to_be_visible()
    page.keyboard.press("Home")
    expect(view.locator(".sl-pv-pos")).to_contain_text("1 / 10")
    # a number then Enter; End; a backup slide by its number
    view.focus()
    pv.keyboard.type("7")
    expect(view.locator(".sl-pv-goto")).to_contain_text("Go to 7")
    pv.keyboard.press("Enter")
    expect(view.locator(".sl-pv-pos")).to_contain_text("7 / 10")
    expect(aud.locator(".sl-stage .sl-slide")).to_contain_text("The project runs for three years")
    pv.keyboard.press("End")
    expect(view.locator(".sl-pv-pos")).to_contain_text("B1 / 10")
    expect(view.locator(".sl-pv-pos small")).to_have_text("backup")
    expect(view.locator(".sl-pv-next")).to_contain_text("End of the slides")
    pv.keyboard.press("Home")
    pv.keyboard.type("b1")
    pv.keyboard.press("Enter")
    expect(view.locator(".sl-pv-pos")).to_contain_text("B1 / 10")
    expect(aud.locator(".sl-stage .sl-slide")).to_contain_text("Extra: calibration of the probe")
    expect(aud.locator(".sl-black")).to_be_hidden()  # "B1" is a slide, not a black screen
    pv.keyboard.press("PageUp")  # after the closing slide: the backup divider
    expect(view.locator(".sl-pv-pos")).to_contain_text("Backup / 10")
    pv.keyboard.press("PageUp")
    expect(view.locator(".sl-pv-pos")).to_contain_text("10 / 10")
    # black screen, from either window
    pv.keyboard.press("b")
    expect(aud.locator(".sl-black")).to_be_visible()
    expect(view.locator(".sl-pv-stage")).to_have_class("sl-pv-stage black")
    aud.focus()
    page.keyboard.press("b")
    expect(aud.locator(".sl-black")).to_be_hidden()
    expect(view.locator(".sl-pv-stage")).to_have_class("sl-pv-stage")
    # the timer runs, and counts down against the 12 minutes of the talk
    t0 = view.locator(".sl-pv-time").inner_text()
    left = view.locator(".sl-pv-left")
    expect(left).to_contain_text("Left")
    assert left.get_attribute("data-state") == "ok"
    pv.wait_for_timeout(2300)
    assert view.locator(".sl-pv-time").inner_text() != t0
    pv.evaluate("window.__rbPresenter.elapsed(10 * 60 + 30)")
    expect(left).to_have_attribute("data-state", "amber")
    expect(left).to_contain_text("1:2")
    _shot(pv, page, "presenter-amber")
    pv.evaluate("window.__rbPresenter.elapsed(11 * 60 + 45)")
    expect(left).to_have_attribute("data-state", "red")
    _shot(pv, page, "presenter-red")
    pv.evaluate("window.__rbPresenter.elapsed(12 * 60 + 20)")
    expect(left).to_contain_text("Over by")
    expect(left).to_have_attribute("data-state", "red")
    # Esc in the presenter window ends both
    view.focus()
    try:
        pv.keyboard.press("Escape")
    except Exception as e:  # noqa: BLE001  (the window closes on the key going down: WebKit reports the key up as lost)
        assert "closed" in str(e).lower(), e
    expect(aud).to_have_count(0)
    pv.wait_for_event("close", timeout=10_000) if not pv.is_closed() else None
    assert page.errors == [] and pv.errors == []
    # and Esc in the slides window closes the presenter window
    with page.expect_popup() as pop:
        box.locator(".sl-presbtn").click()
    pv = pop.value
    expect(pv.locator(".sl-pv")).to_be_visible()
    page.locator(".sl-present").focus()
    page.keyboard.press("Escape")
    expect(page.locator(".sl-present")).to_have_count(0)
    pv.wait_for_event("close", timeout=10_000) if not pv.is_closed() else None
    assert pv.is_closed()


@pytest.mark.parametrize("why", ["app window", "pop-up blocked"])
def test_presenter_view_in_one_window_when_no_second_can_open(page, why):
    box = _show(page)
    if why == "app window":  # the Mac and Windows windows: a new window would open in the browser, out of reach
        page.evaluate("sessionStorage.setItem('rb.appWindow', 'mac')")
    else:
        page.evaluate("window.__open = window.open; window.open = () => null")
    try:
        box.locator(".sl-th").nth(1).click()  # starts from the slide being looked at
        if not box.locator(".sl-ed").count():  # (it was open already from the run before: the click closed it)
            box.locator(".sl-th").nth(1).click()
        expect(box.locator(".sl-ed")).to_be_visible()
        box.locator(".sl-presbtn").click()
        view = page.locator(".sl-pv")
        expect(view).to_be_visible()
        assert len(page.context.pages) == 1
        note = view.locator(".sl-pv-foot .why")
        expect(note).to_contain_text("the presenter view is here, with the slide beside your notes")
        expect(note).to_contain_text("app window" if why == "app window" else "pop-ups are blocked")
        expect(view.locator(".sl-pv-pos")).to_contain_text("2 / 10")
        # the slide beside the notes
        s = view.locator(".sl-pv-stage").bounding_box()
        n = view.locator(".sl-pv-notes").bounding_box()
        assert s["x"] + s["width"] <= n["x"] and s["width"] > 500
        expect(view.locator(".sl-pv-notes")).to_contain_text("Explain the Bohm criterion slowly.")
        page.keyboard.press("ArrowRight")
        expect(view.locator(".sl-pv-pos")).to_contain_text("3 / 10")
        expect(view.locator(".sl-pv-next .sl-slide")).to_contain_text("The flux falls with pressure")
        page.keyboard.press("b")
        expect(view.locator(".sl-pv-stage")).to_have_class("sl-pv-stage black")
        page.keyboard.press("b")
        view.get_by_role("button", name="Larger notes").click()
        assert view.locator(".sl-pv-notes").evaluate("(n) => getComputedStyle(n).fontSize") == "24px"
        view.get_by_role("button", name="Smaller notes").click()
        expect(view.locator(".sl-pv-left")).to_contain_text("Left")
        _shot(page, page, f"presenter-one-window-{why.replace(' ', '-')}")
        page.keyboard.press("Escape")
        expect(view).to_have_count(0)
        assert page.evaluate("document.activeElement.classList.contains('sl-presbtn')")
    finally:
        page.evaluate("sessionStorage.removeItem('rb.appWindow'); if (window.__open) { window.open = window.__open; delete window.__open; }")
    assert page.errors == []


def test_the_narrowest_toolbar_keeps_the_presenter_view_in_the_export_menu(page):
    box = _show(page)
    page.evaluate("document.querySelector('#chat').style.width = '340px'")
    try:
        expect(box.locator(".sl-presbtn")).to_be_hidden()
        _still(page)  # narrower, the answer is taller: the log goes to its end once more
        bar = box.locator(".sl-bar")
        assert bar.evaluate("(b) => b.scrollWidth <= b.clientWidth + 1")
        box.locator(".sl-exportbtn").click()
        expect(box.locator(".sl-menu [role=menuitem]")).to_have_count(4)
        _shot(box, page, "toolbar-narrow-menu")
        # (What the click reached is recorded: a failure says whether the menu's button got it, what the toolbar
        # said, and whether a second window opened.)
        page.evaluate("""() => { window.__seen = [];
          const what = (e) => { const t = e.target; window.__seen.push(`${e.type}:${t.tagName}.${String(t.className).slice(0, 40)}:${(t.textContent || '').slice(0, 24)}`); };
          for (const k of ['pointerdown', 'mousedown', 'mouseup', 'click']) document.addEventListener(k, what, { capture: true, once: false }); }""")
        box.locator(".sl-menu").get_by_role("menuitem", name="Presenter view").click()
        with_view = page.locator(".sl-pv, .sl-present")
        try:
            expect(with_view.first).to_be_visible()
        except AssertionError as e:
            state = page.evaluate("""() => ({ seen: window.__seen, menuHidden: document.querySelector('.sl-menu').hidden,
              said: [...document.querySelectorAll('.sl-msg')].map((m) => m.textContent), presenter: !!window.__rbPresenter,
              presDisplay: getComputedStyle(document.querySelector('.sl-presbtn')).display, chat: document.querySelector('#chat').offsetWidth,
              boxes: document.querySelectorAll('.md-visual-slides').length, active: document.activeElement && document.activeElement.className })""")
            raise AssertionError(f"no presenter view after the menu's Presenter view: {state}; windows {[p.url for p in page.context.pages]}; "
                                 f"page errors {page.errors}") from e
        for p in page.context.pages[1:]:
            p.close()
        if page.locator(".sl-present").count():
            page.locator(".sl-present").focus()
            page.keyboard.press("Escape")
        expect(with_view).to_have_count(0)
    finally:
        page.evaluate("document.querySelector('#chat').style.width = '780px'")


def test_the_presenter_page_keeps_the_apps_rules(page, server):
    """static/present.html is one of the app's own static pages: under the same Content-Security-Policy (no inline
    script, nothing from another origin), it asks the server for files of the app only (the deck comes from the
    window that opened it, never from the server), and alone it says where to start."""
    p = page.context.new_page()
    said, failed = [], []
    p.on("console", lambda m: said.append(m.text) if "Content Security Policy" in m.text or "Refused to" in m.text else None)
    p.on("pageerror", lambda e: said.append(str(e)))
    p.on("requestfailed", lambda r: failed.append(r.url))
    p.on("request", lambda r: failed.append(r.url) if not r.url.startswith((server["base"] + "/static/", "data:", "blob:")) else None)
    r = p.goto(server["base"] + "/static/present.html#abcdef123456")
    assert r.status == 200
    csp = r.headers.get("content-security-policy", "")
    assert "script-src 'self'" in csp and "'unsafe-inline'" not in csp.split("script-src")[1].split(";")[0]
    assert "<script>" not in r.text()  # every script is a file of the app
    expect(p.locator("#pv-wait")).to_have_text("Waiting for the slides…")
    assert p.evaluate("!!(window.RBSlides && window.RBSlides.presenterUI && window.katex)")
    expect(p.locator("#pv-wait")).to_contain_text("isn’t answering", timeout=20_000)  # no deck window: it says so
    p.goto(server["base"] + "/static/present.html")
    expect(p.locator("#pv-wait")).to_contain_text("Open the presenter view from a set of slides")
    assert said == [] and failed == [], (said, failed)
    p.close()
