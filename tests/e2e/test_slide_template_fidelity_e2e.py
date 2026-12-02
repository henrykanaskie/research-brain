"""The preview of a deck made from your template is read back from the .pptx itself (static/slides.js drawFromFile,
app/slides_ooxml.py): each thumbnail has the template's background, its master's bar, rule and logo, and the slide
number the file shows, counting 1, 2, 3 ...

Set RB_SLIDE_SHOTS to a folder to keep a picture of each slide (for looking at it beside PowerPoint's).
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import pytest

pytest.importorskip("playwright.sync_api")
pytest.importorskip("pptx")
from playwright.sync_api import expect  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from test_slide_template_fidelity import TEMPLATES, build_template  # noqa: E402
from test_slides_e2e import _open  # noqa: E402

DECK = {"title": "Plasma breathing", "as_is": True, "template": "", "slides": [
    {"layout": "title", "title": "Plasma breathing modes", "subtitle": "Group meeting"},
    {"layout": "bullets", "title": "Why it matters", "bullets": ["Oscillates at 10 to 30 kHz", "Limits efficiency"]},
    {"layout": "two-column", "title": "Two models", "left": ["predator prey"], "right": ["fluid", "PIC"]},
    {"layout": "section", "title": "Results"},
    {"layout": "bullets", "title": "What we found", "bullets": ["Pulsing tames it", "18% duty is best"]},
]}


def _rgb(hexc: str) -> str:
    h = hexc.lstrip("#")
    return f"rgb({int(h[0:2], 16)}, {int(h[2:4], 16)}, {int(h[4:6], 16)})"


def test_the_preview_is_the_templates_own_slides(ctx, server):
    spec = TEMPLATES["wide-hf"]
    page0 = ctx.new_page()
    page0.goto(server["base"] + "/")
    r = page0.request.post(server["base"] + "/api/slides/templates",
                           multipart={"file": {"name": "Acme.pptx", "mimeType": "application/octet-stream",
                                               "buffer": build_template(**spec)}})
    assert r.ok, r.text()
    tid = r.json()["id"]
    page0.close()
    deck = {**DECK, "template": tid}
    page = _open(ctx, server, f"The deck:\n\n```slides\n{json.dumps(deck)}\n```\n")
    try:
        box = page.locator("#chat-log .msg.assistant .md-visual-slides")
        thumbs = box.locator(".sl-th")
        expect(thumbs).to_have_count(5)
        expect(thumbs.nth(0).locator(".sl-slide.sl-ox")).to_have_count(1)  # read back from the file
        # the template's background: dark on the title slide, white on the others
        expect(thumbs.nth(0).locator(".sl-bg")).to_have_css("background-color", _rgb("1B2A41"))
        expect(thumbs.nth(1).locator(".sl-bg")).to_have_css("background-color", "rgb(255, 255, 255)")
        for i in range(5):
            th = thumbs.nth(i)
            # the master's artwork: the bar in the theme's accent, the logo, the rule
            colours = th.locator("div[data-role=art]").evaluate_all("ns => ns.map(n => getComputedStyle(n).backgroundColor)")
            assert _rgb(spec["accent"]) in colours, colours
            expect(th.locator("img[src^='/api/slides/asset/']")).to_have_count(1)
            assert th.locator("svg[data-role=art] line").count() >= 1
            # the slide number the file shows: 1, 2, 3, 4, 5
            expect(th.locator("[data-role=sldNum]")).to_have_text(str(i + 1))
            expect(th.locator("[data-role=ftr]")).to_have_text("Acme Lab, internal")
        # the logo loaded (a real picture, served by the app)
        ok = thumbs.nth(1).locator("img[src^='/api/slides/asset/']").evaluate("im => im.complete && im.naturalWidth > 0")
        assert ok
        # the title in the template's heading font, white on its dark title slide
        title = thumbs.nth(0).locator("[data-role=ctrTitle] span").first
        expect(title).to_have_css("color", "rgb(255, 255, 255)")
        assert "Georgia" in title.evaluate("n => getComputedStyle(n).fontFamily")
        shots = os.environ.get("RB_SLIDE_SHOTS")
        if shots:
            _shots(page, box, thumbs, Path(shots), "acme")
    finally:
        page.request.delete(server["base"] + f"/api/slides/templates/{tid}")
        page.close()


def _shots(page, box, thumbs, out: Path, stem: str) -> None:
    """Each slide in the large view, 1280 px wide (as Quick Look or LibreOffice render the .pptx)."""
    out.mkdir(parents=True, exist_ok=True)
    n = thumbs.count()
    for i in range(n):
        thumbs.nth(i).click()
        big = box.locator(".sl-big .sl-slide")
        expect(big).to_have_count(1)
        # a copy on top of the page, 1280 px wide (the large view itself is as wide as the chat)
        page.set_viewport_size({"width": 1400, "height": 900})
        big.evaluate("""n => { document.querySelectorAll('.rb-shot').forEach((x) => x.remove());
          const c = n.cloneNode(true); c.classList.add('rb-shot');
          Object.assign(c.style, { position: 'fixed', left: '0', top: '0', width: '1280px', maxWidth: 'none', border: '0',
            borderRadius: '0', zIndex: '2147483647', boxShadow: 'none' });
          document.body.append(c); }""")
        page.wait_for_timeout(400)
        page.locator(".rb-shot").screenshot(path=str(out / f"{stem}-preview-{i + 1}.png"))
        page.evaluate("document.querySelectorAll('.rb-shot').forEach((x) => x.remove())")
        thumbs.nth(i).click()  # closed again


@pytest.mark.skipif(not os.environ.get("RB_SLIDE_SHOTS_FILES"), reason="pictures of other templates only when asked")
def test_pictures_of_any_template(ctx, server):
    """RB_SLIDE_SHOTS_FILES=a.pptx:b.thmx RB_SLIDE_SHOTS=folder: the deck above in each template, as pictures."""
    out = Path(os.environ.get("RB_SLIDE_SHOTS") or ".")
    for f in os.environ["RB_SLIDE_SHOTS_FILES"].split(os.pathsep):
        page0 = ctx.new_page()
        page0.goto(server["base"] + "/")
        r = page0.request.post(server["base"] + "/api/slides/templates",
                               multipart={"file": {"name": Path(f).name, "mimeType": "application/octet-stream",
                                                   "buffer": Path(f).read_bytes()}})
        assert r.ok, r.text()
        tid = r.json()["id"]
        page0.close()
        page = _open(ctx, server, f"The deck:\n\n```slides\n{json.dumps({**DECK, 'template': tid})}\n```\n")
        try:
            box = page.locator("#chat-log .msg.assistant .md-visual-slides")
            thumbs = box.locator(".sl-th")
            expect(thumbs).to_have_count(5)
            expect(thumbs.nth(0).locator(".sl-slide.sl-ox")).to_have_count(1)
            _shots(page, box, thumbs, out, Path(f).stem.replace(" ", "_"))
            raw = page.request.post(server["base"] + "/api/slides/export", data={"outline": {**DECK, "template": tid}}).json()
            (out / f"{Path(f).stem.replace(' ', '_')}-deck.pptx").write_bytes(page.request.get(server["base"] + raw["url"]).body())
        finally:
            page.request.delete(server["base"] + f"/api/slides/templates/{tid}")
            page.close()
