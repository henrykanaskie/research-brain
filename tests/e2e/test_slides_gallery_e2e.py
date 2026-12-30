"""The look of a deck (static/slides.js, app/slides.py): a gallery of every look's title slide for this deck (the
built-in themes, your style, your templates), the one the app chose marked with why, picked with the mouse or the
keyboard; and your style (colours, fonts, a logo and a footer line) on any theme, in the preview and in the file.
In Chromium and WebKit (the Mac window's engine).

Run:  python -m pytest -q tests/e2e/test_slides_gallery_e2e.py
"""
from __future__ import annotations

import io
import json
import os
import sys
import urllib.request
from pathlib import Path

import pytest

pytest.importorskip("playwright.sync_api")
pytest.importorskip("pptx")
from playwright.sync_api import expect, sync_playwright  # noqa: E402
from pptx import Presentation  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from rb_testserver import run_server  # noqa: E402

SHOTS = os.environ.get("RB_SHOTS")  # a folder: screenshots of the gallery and the style, for a person to look at

TALK = {"title": "Breathing-mode suppression: conference talk", "slides": [
    {"layout": "title", "title": "Pulsing the anode flow tames the breathing mode", "subtitle": "IEPC 2027"},
    {"layout": "bullets", "title": "The breathing mode limits Hall thrusters", "bullets": ["10 to 30 kHz", "Erodes walls"]},
    {"layout": "stat", "title": "Oscillation fell fourfold", "stat": "4x", "label": "smaller at 18% duty"},
    {"layout": "closing", "title": "Questions?"}]}


@pytest.fixture(scope="module")
def server(tmp_path_factory):
    vault = tmp_path_factory.mktemp("vault")
    # RB_POWERPOINT=0: as on a computer without PowerPoint (and the tests never start the real one)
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


def _req(server, method, path, body=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(server["base"] + path, method=method, data=data,
                                 headers={"Content-Type": "application/json"} if data else {})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read() or b"null")


def _open(engine, server, outline=TALK, question="Make slides for my conference talk"):
    _req(server, "DELETE", "/api/chats/library")  # what the test before left is joined with this one's when it is read late
    ctx = engine.new_context(viewport={"width": 1400, "height": 1000}, service_workers="block", accept_downloads=True,
                             bypass_csp=True)
    page = ctx.new_page()
    page.goto(server["base"] + "/")
    page.wait_for_function("window.__rb && window.__rb.S && window.RBBlocks && window.RBBlocks.get('slides')")
    answer = f"```slides\n{json.dumps(outline, indent=2)}\n```\n"
    page.evaluate("document.querySelector('#btn-chat').click()")
    page.evaluate("""([a, q]) => { const rb = window.__rb;
      rb.S.chat = [{ role: 'user', content: q }, { role: 'assistant', content: a, sources: [], passages: [] }];
      rb.renderChat(); }""", [answer, question])
    box = page.locator("#chat-log .msg.assistant .md-visual-slides")
    expect(box.locator(".sl-th").first).to_be_visible()
    return ctx, page, box


def test_the_gallery_shows_each_look_and_picks_with_the_keyboard(engine, server):
    _req(server, "PUT", "/api/slides/style", {"accent": "", "accent2": "", "head": "", "body": "", "footer": "", "default": False})
    ctx, page, box = _open(engine, server)
    look = box.locator(".sl-look")
    expect(look).to_contain_text("Conference, chosen for a talk")
    look.click()
    gal = box.locator(".sl-gal")
    expect(gal).to_be_visible()
    cards = gal.locator(".sl-gc[role=radio]")
    from research_brain import slides_design as D
    expect(cards).to_have_count(len(D.THEMES))  # every built-in theme once (no style yet, no templates)
    chosen = gal.locator(".sl-gc[aria-checked=true]")
    expect(chosen).to_have_count(1)
    expect(chosen).to_contain_text("Conference")
    expect(chosen).to_contain_text("Chosen for a talk")
    # each card is this deck's own title slide in that look
    expect(gal.locator(".sl-gc[data-id='@paper'] .sl-slide")).to_contain_text("Pulsing the anode flow")
    expect(gal).to_contain_text("Your style")
    expect(gal).to_contain_text("Add a template")
    # the gallery fits the narrow chat column: nothing runs past its right edge
    over = page.evaluate("""() => { const g = document.querySelector('.sl-gal'), r = g.getBoundingClientRect();
      return [...g.querySelectorAll('.sl-gc')].filter((c) => c.getBoundingClientRect().right > r.right + 1).length; }""")
    assert over == 0
    if SHOTS:
        gal.screenshot(path=str(Path(SHOTS) / f"gallery-{engine.name}.png"))
    # keyboard: focus starts on the chosen look; arrows move; Enter picks
    expect(chosen).to_be_focused()
    page.keyboard.press("ArrowRight")
    focused_id = page.evaluate("document.activeElement.dataset.id")
    assert focused_id and focused_id != "@conference"
    page.keyboard.press("Enter")
    expect(gal).to_be_hidden()
    expect(look).not_to_contain_text("chosen for")
    name = D.THEMES[focused_id[1:]]["name"]
    expect(look).to_contain_text(name)
    # Esc closes the gallery and gives the focus back to the button
    look.click()
    expect(gal).to_be_visible()
    page.keyboard.press("Escape")
    expect(gal).to_be_hidden()
    expect(look).to_be_focused()
    # back to the app's choice
    look.click()
    gal.get_by_role("button", name="Let the app choose").click()
    expect(look).to_contain_text("Conference, chosen for a talk")
    ctx.close()


def test_your_style_shows_in_the_preview_and_the_file(engine, server, tmp_path):
    ctx, page, box = _open(engine, server)
    look = box.locator(".sl-look")
    look.click()
    box.locator(".sl-gal .sl-gc", has_text="Your style").click()
    sb = box.locator(".sl-style")
    expect(sb).to_be_visible()
    sb.locator("input[type=color]").first.fill("#0a7f5a")
    sb.locator("select").first.select_option("Georgia")
    sb.locator("input[type=text]").fill("Henry K, Space Propulsion Lab")
    from PIL import Image
    logo = tmp_path / "logo.png"
    Image.new("RGBA", (320, 96), (10, 127, 90, 255)).save(logo)
    sb.locator("input[type=file]").set_input_files(str(logo))
    expect(sb.locator(".sl-logo img")).to_be_visible()
    sb.get_by_role("button", name="Save").click()
    expect(sb).to_be_hidden()
    expect(look).to_contain_text("your style")
    first = box.locator(".sl-th").first
    expect(first.locator("img[alt=Logo]")).to_be_visible()  # the logo on the title slide
    expect(box.locator(".sl-th").nth(1)).to_contain_text("Henry K, Space Propulsion Lab")  # the footer line
    head_font = first.locator(".sp-p").first.evaluate("e => getComputedStyle(e).fontFamily")
    assert "Georgia" in head_font, head_font
    if SHOTS:
        box.screenshot(path=str(Path(SHOTS) / f"your-style-{engine.name}.png"))
    # the gallery now has "Your style", and it is the one in use
    look.click()
    chosen = box.locator(".sl-gal .sl-gc[aria-checked=true]")
    expect(chosen).to_contain_text("Your style")
    page.keyboard.press("Escape")
    # the file: Georgia titles, the logo on every slide, the footer line where no citation is
    with page.expect_download() as dl:
        box.get_by_role("button", name="Download .pptx").click()
    path = tmp_path / "deck.pptx"
    dl.value.save_as(path)
    prs = Presentation(str(path))
    import slidefile  # what PowerPoint sets each run in: a title takes its font from its slide layout
    fonts = {r["font"] for r in slidefile.runs(prs)}
    assert "Georgia" in fonts and slidefile.theme_fonts(prs)["major"] == "Georgia"
    pics = [sum(1 for sh in sl.shapes if sh.shape_type == 13) for sl in prs.slides]
    assert all(n >= 1 for n in pics), pics
    footers = sum(1 for sl in prs.slides for sh in sl.shapes if sh.has_text_frame and "Space Propulsion Lab" in sh.text_frame.text)
    assert footers >= 3
    # speaker notes are the outline's own: a slide without any gets none made up
    assert not any(sl.has_notes_slide and sl.notes_slide.notes_text_frame.text.strip().startswith(("Points to make", "Introduce the talk", "Thank the audience")) for sl in prs.slides)
    ctx.close()
    _req(server, "PUT", "/api/slides/style", {"accent": "", "accent2": "", "head": "", "body": "", "footer": "", "default": False})
    req = urllib.request.Request(server["base"] + "/api/slides/style/logo", method="DELETE")
    urllib.request.urlopen(req, timeout=30).close()


def test_without_powerpoint_the_slides_are_presented_in_the_browser(engine, server):
    """No PowerPoint on this computer: "Present" shows the slides full window, drawn as the file is, slide by slide
    with the arrow keys, Home and End, and Esc gives the focus back."""
    ctx, page, box = _open(engine, server)
    btn = box.get_by_role("button", name="Present", exact=True)  # (not "Presenter view")
    expect(btn).to_be_visible()
    btn.click()
    ov = page.locator(".sl-present")
    expect(ov).to_be_visible()
    expect(ov).to_have_attribute("role", "dialog")
    expect(ov).to_be_focused()
    expect(ov).to_contain_text("1 / 4")
    expect(ov.locator(".sl-slide")).to_contain_text("Pulsing the anode flow")
    # the slide fills the window at 16:9
    w, h = ov.locator(".sl-stage .sl-slide").evaluate("e => { const r = e.getBoundingClientRect(); return [r.width, r.height]; }")
    assert abs(w / h - 16 / 9) < 0.02 and (w > 1300 or h > 700), (w, h)
    if SHOTS:
        page.screenshot(path=str(Path(SHOTS) / f"present-{engine.name}.png"))
    page.keyboard.press("ArrowRight")
    expect(ov).to_contain_text("2 / 4")
    expect(ov.locator(".sl-slide")).to_contain_text("The breathing mode limits Hall thrusters")
    page.keyboard.press("Space")
    expect(ov.locator(".sl-slide")).to_contain_text("4x")
    page.keyboard.press("End")
    expect(ov).to_contain_text("4 / 4")
    page.keyboard.press("ArrowRight")  # stays on the last
    expect(ov).to_contain_text("4 / 4")
    page.keyboard.press("Home")
    expect(ov).to_contain_text("1 / 4")
    ov.locator(".sl-slide").click()  # a click goes on
    expect(ov).to_contain_text("2 / 4")
    page.keyboard.press("ArrowLeft")
    expect(ov).to_contain_text("1 / 4")
    page.keyboard.press("Escape")
    expect(ov).to_have_count(0)
    expect(btn).to_be_focused()
    assert box.get_by_role("button", name="Open in PowerPoint").count() == 0
    ctx.close()


def test_the_gallery_works_in_the_pdf_viewer_under_the_apps_csp(engine, server):
    """The PDF viewer's Ask panel is narrow: the gallery fits it, picks a look with the keyboard, and the page
    keeps to the app's own Content-Security-Policy (no bypass here). The fake AI answers with the Markdown the
    question carries (app/claude_cli.py _fake): no real AI."""
    import base64
    pytest.importorskip("reportlab")
    from reportlab.pdfgen import canvas
    buf = io.BytesIO()
    c = canvas.Canvas(buf); c.drawString(72, 700, "Breathing mode"); c.showPage(); c.save()
    b = "rbgallerytest"
    body = (f"--{b}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"g.pdf\"\r\n"
            "Content-Type: application/pdf\r\n\r\n").encode() + buf.getvalue() + f"\r\n--{b}--\r\n".encode()
    req = urllib.request.Request(server["base"] + "/api/import/pdf", method="POST", data=body,
                                 headers={"Content-Type": f"multipart/form-data; boundary={b}"})
    with urllib.request.urlopen(req, timeout=60) as r:
        paper = json.load(r)
    ctx = engine.new_context(viewport={"width": 1300, "height": 850})
    csp = []
    ctx.add_init_script("window.__csp = []; document.addEventListener('securitypolicyviolation', (e) => window.__csp.push(e.violatedDirective + ' ' + e.blockedURI));")
    page = ctx.new_page()
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(server["base"] + f"/viewer/{paper['id']}")
    md = f"Here are your slides:\n\n```slides\n{json.dumps(TALK, indent=2)}\n```\n"
    page.click("#tabAsk")
    page.fill("#askInput", "Make slides for my conference talk FAKE-ANSWER:" + base64.urlsafe_b64encode(md.encode()).decode())
    page.click("#askSend")
    box = page.locator("#askLog .md-visual-slides").last
    expect(box.locator(".sl-th").first).to_be_visible(timeout=30_000)
    look = box.locator(".sl-look")
    expect(look).to_contain_text("Conference")
    look.click()
    gal = box.locator(".sl-gal")
    expect(gal.locator(".sl-gc[aria-checked=true]")).to_be_focused()
    over = gal.evaluate("""g => { const r = g.getBoundingClientRect();
      return [...g.querySelectorAll('.sl-gc')].filter((c) => c.getBoundingClientRect().right > r.right + 1).length; }""")
    assert over == 0
    cols = gal.locator(".sl-gal-grid").evaluate("g => getComputedStyle(g).gridTemplateColumns.split(' ').length")
    assert cols >= 2  # two looks a row even in the narrow panel
    if SHOTS:
        gal.screenshot(path=str(Path(SHOTS) / f"gallery-viewer-{engine.name}.png"))
    page.keyboard.press("ArrowDown")
    picked = page.evaluate("document.activeElement.dataset.id")
    page.keyboard.press("Enter")
    from research_brain import slides_design as D
    expect(look).to_contain_text(D.THEMES[picked[1:]]["name"])
    assert page.evaluate("window.__csp") == [], page.evaluate("window.__csp")
    assert not errors, errors
    ctx.close()




def test_the_keyboard_stays_on_the_gallery_when_the_preview_arrives_late(engine, server):
    """The slides' preview landing after the Look gallery opened repaints it: the keyboard stays on the same look (on
    a slower machine it fell to the page, so arrows and Enter did nothing; CI on Linux)."""
    import time
    _req(server, "PUT", "/api/slides/style", {"accent": "", "accent2": "", "head": "", "body": "", "footer": "", "default": False})
    ctx = engine.new_context(viewport={"width": 1400, "height": 1000}, service_workers="block", bypass_csp=True)
    page = ctx.new_page()
    # every preview answers 1.5 s late, in the page (a route handler that sleeps would hold up the test itself)
    page.add_init_script("""(() => { const f = window.fetch; window.__late = 0;
      window.fetch = async (...a) => { const r = await f(...a);
        if (String(a[0]).includes('/api/slides/preview')) { await new Promise((ok) => setTimeout(ok, 1500)); window.__late++; }
        return r; }; })()""")
    page.goto(server["base"] + "/")
    page.wait_for_function("window.__rb && window.__rb.S && window.RBBlocks && window.RBBlocks.get('slides')")
    answer = f"```slides\n{json.dumps(TALK, indent=2)}\n```\n"
    page.evaluate("document.querySelector('#btn-chat').click()")
    page.evaluate("""([a, q]) => { const rb = window.__rb;
      rb.S.chat = [{ role: 'user', content: q }, { role: 'assistant', content: a, sources: [], passages: [] }];
      rb.renderChat(); }""", [answer, "Make slides for my conference talk"])
    box = page.locator("#chat-log .msg.assistant .md-visual-slides")
    look = box.locator(".sl-look")
    expect(look).to_be_visible()
    look.click()
    gal = box.locator(".sl-gal")
    expect(gal.locator(".sl-gc[aria-checked=true]")).to_be_focused()
    page.keyboard.press("ArrowRight")
    moved = page.evaluate("document.activeElement.dataset.id")
    assert moved and moved != "@conference"
    n = page.evaluate("window.__late")
    page.evaluate("document.querySelector('.sl-gal .sl-gc').__old = 1")
    deadline = time.time() + 10
    while page.evaluate("window.__late") == n and time.time() < deadline:  # the late preview, then its repaint
        page.wait_for_timeout(200)
    page.wait_for_timeout(500)
    # the preview did land while the gallery was open, and repainted it
    assert page.evaluate("window.__late") > n
    assert not page.evaluate("!!document.querySelector('.sl-gal .sl-gc').__old"), "the gallery wasn't repainted"
    assert page.evaluate("document.activeElement.closest('.sl-gal') !== null"), "the keyboard fell out of the gallery"
    assert page.evaluate("document.activeElement.dataset.id") == moved
    ctx.close()


def test_a_press_on_a_look_survives_the_preview_arriving_before_the_release(engine, server):
    """The preview landing between a press on a gallery card and its release repainted the gallery, so the press and
    the release met different cards and the click was lost ("Your style" never opened, on a loaded machine). The
    repaint now waits for the release."""
    import time
    _req(server, "PUT", "/api/slides/style", {"accent": "", "accent2": "", "head": "", "body": "", "footer": "", "default": False})
    ctx = engine.new_context(viewport={"width": 1400, "height": 1000}, service_workers="block", bypass_csp=True)
    page = ctx.new_page()
    page.add_init_script("""(() => { const f = window.fetch; window.__late = 0;
      window.fetch = async (...a) => { const r = await f(...a);
        if (String(a[0]).includes('/api/slides/preview')) { await new Promise((ok) => setTimeout(ok, 1500)); window.__late++; }
        return r; }; })()""")
    page.goto(server["base"] + "/")
    page.wait_for_function("window.__rb && window.__rb.S && window.RBBlocks && window.RBBlocks.get('slides')")
    answer = f"```slides\n{json.dumps(TALK, indent=2)}\n```\n"
    page.evaluate("document.querySelector('#btn-chat').click()")
    page.evaluate("""([a, q]) => { const rb = window.__rb;
      rb.S.chat = [{ role: 'user', content: q }, { role: 'assistant', content: a, sources: [], passages: [] }];
      rb.renderChat(); }""", [answer, "Make slides for my conference talk"])
    box = page.locator("#chat-log .msg.assistant .md-visual-slides")
    look = box.locator(".sl-look")
    expect(look).to_be_visible()
    look.click()
    card = box.locator(".sl-gal .sl-gc", has_text="Your style")
    card.scroll_into_view_if_needed()
    n = page.evaluate("window.__late")
    r = card.bounding_box()
    page.mouse.move(r["x"] + r["width"] / 2, r["y"] + r["height"] / 2)
    page.mouse.down()
    deadline = time.time() + 10
    while page.evaluate("window.__late") == n and time.time() < deadline:  # the late preview lands while pressed
        page.wait_for_timeout(100)
    assert page.evaluate("window.__late") > n
    page.wait_for_timeout(400)
    page.mouse.up()
    expect(box.locator(".sl-style")).to_be_visible()
    ctx.close()
