"""The preview of a deck made from your PowerPoint template, measured in the page against the .pptx it downloads
(static/slides.js drawFromFile, app/slides_ooxml.py), in Chromium and WebKit (the Mac window's engine), for
templates that are each hard in their own way (tests/slide_template_fixtures.py: a picture background and a logo,
4:3 and light on dark, a custom size with the title at the bottom and a picture layout, the master's own bullets
and spacing, fonts that are nowhere, footers, text that shrinks):

- every title, text area and figure of every kind of slide is within 1% of the slide of where the file puts it
  (the file read with python-pptx, through its layouts and master), in the slide's own proportions;
- titles and text are in the template's fonts, sizes and colours; a line is as tall as the file says (the page's
  own font does not push lines apart); the figure fills its box, whole and opaque;
- the master's picture background, logo, bar, footer, date and slide numbers are drawn on every slide;
- a font that only Microsoft Office has on this computer is loaded by the page; fonts that are nowhere are named;
- the presenter view shows the same slides.

Set RB_SLIDE_SHOTS to a folder to keep a picture of each slide.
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
from pptx import Presentation  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from rb_testserver import run_server  # noqa: E402
import slide_template_fixtures as FX  # noqa: E402
from test_slide_template_fidelity import TEMPLATES, build_template  # noqa: E402

SHOTS = os.environ.get("RB_SLIDE_SHOTS")
LONG = 90_000
TOL = 0.01  # 1% of the slide
OFFICE_FONT = "Offyce Serif 9"
SVG = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 400 240" width="400" height="240">'
       '<rect width="400" height="240" fill="#4a6487"/><circle cx="200" cy="120" r="80" fill="#f7f7f4"/></svg>')

# each child of a slide as the page drew it: its box as fractions of the slide, its role, its text, the look of its
# first run of text, each paragraph's height and line height, its picture
DOM_JS = """(n) => { const R = n.getBoundingClientRect(); const out = [];
  for (const c of n.children) { const r = c.getBoundingClientRect(); const cs = getComputedStyle(c);
    const o = { role: (c.dataset && c.dataset.role) || '', fig: c.classList.contains('sl-fig'),
      x: (r.left - R.left) / R.width, y: (r.top - R.top) / R.height, w: r.width / R.width, h: r.height / R.height,
      bg: cs.backgroundColor, bgimg: cs.backgroundImage, opacity: cs.opacity, border: cs.borderTopWidth, filter: cs.filter,
      text: (c.textContent || '').replace(/\\s+/g, '') };
    const ps = [...c.querySelectorAll('p')];
    if (ps.length) o.paras = ps.map((p) => { const sp = [...p.querySelectorAll('span')].filter((s) => !s.classList.contains('ox-bu') && s.textContent.trim())[0] || p;
      const s2 = getComputedStyle(sp); const bu = p.querySelector('.ox-bu');
      return { font: s2.fontFamily, pt: parseFloat(s2.fontSize) * 960 / R.width, color: s2.color, align: getComputedStyle(p).textAlign,
        h: p.getBoundingClientRect().height, lh: parseFloat(getComputedStyle(p).lineHeight), lines: sp.getClientRects().length,
        bullet: bu ? bu.textContent : '', bcolor: bu ? getComputedStyle(bu).color : '' }; });
    const im = c.querySelector('img');
    if (im) { const ir = im.getBoundingClientRect(); o.img = { ok: im.complete && im.naturalWidth > 0, src: im.getAttribute('src') || '',
      x: (ir.left - R.left) / R.width, y: (ir.top - R.top) / R.height, w: ir.width / R.width, h: ir.height / R.height }; }
    out.push(o); }
  return { aspect: R.width / R.height, items: out }; }"""


def _office_font_dir(tmp: Path) -> Path:
    """A folder as Microsoft Office keeps for its own fonts: a font no system has under that name."""
    d = tmp / "DFonts"
    d.mkdir()
    src = Path(__file__).resolve().parents[2] / "static" / "slidefonts"
    for a, b in (("SourceSerif4-Regular.ttf", "Ofc-Regular.ttf"), ("SourceSerif4-Bold.ttf", "Ofc-Bold.ttf")):
        (d / b).write_bytes(FX.renamed_font((src / a).read_bytes(), "Source Serif 4", OFFICE_FONT))
    return d


@pytest.fixture(scope="module")
def server(tmp_path_factory):
    vault = tmp_path_factory.mktemp("vault")
    fonts = _office_font_dir(tmp_path_factory.mktemp("office"))
    with run_server(vault, env={"RB_WATCH": "0", "RB_CITES_ON_IMPORT": "0", "RB_POWERPOINT": "0",
                                "RB_OFFICE_FONTS": str(fonts)}) as s:
        yield {"srv": s, "base": s.base, "decks": {}}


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
        p = ctx.new_page()
        p.engine = request.param
        p.errors = []
        p.on("pageerror", lambda e: p.errors.append(str(e)))
        p.goto(server["base"] + "/")
        p.wait_for_function("window.__rb && window.__rb.S && window.RBBlocks && window.RBBlocks.get('slides')")
        p.evaluate("document.querySelector('#btn-chat').click()")
        p.evaluate("document.querySelector('#chat').style.width = '860px'")
        yield p
        assert not p.errors, p.errors
        b.close()


def _template(page, server, name: str, raw: bytes) -> str:
    """The template's id on the test server (added once for both engines)."""
    ids = server.setdefault("tids", {})
    if name not in ids:
        r = page.request.post(server["base"] + "/api/slides/templates",
                              multipart={"file": {"name": f"{name}.pptx", "mimeType": "application/octet-stream", "buffer": raw}},
                              timeout=LONG)
        assert r.ok, r.text()
        ids[name] = r.json()["id"]
    return ids[name]


def _show(page, deck: dict):
    answer = f"A figure:\n\n```svg\n{SVG}\n```\n\nThe deck:\n\n```slides\n{json.dumps(deck)}\n```\n"
    page.evaluate("""(a) => { const rb = window.__rb;
      rb.S.chat = [{ role: 'user', content: 'Slides please' }, { role: 'assistant', content: a, sources: [], passages: [] }];
      rb.renderChat(); }""", answer)
    box = page.locator("#chat-log .msg.assistant .md-visual-slides")
    # read back from the file (not the approximate drawing)
    expect(box.locator(".sl-th").first.locator(".sl-slide.sl-ox")).to_have_count(1, timeout=LONG)
    more = box.locator(".sl-more", has_text="Show all")
    if more.count():
        more.first.click()
    expect(box.locator(".sl-th")).to_have_count(len(deck["slides"]))
    if any(sl.get("figure") for sl in deck["slides"]):  # the figure is drawn after the first preview: wait for its slide
        expect(box.locator(".sl-th .sl-fig.ox img")).to_have_count(1, timeout=LONG)
    page.evaluate("() => document.fonts.ready.then(() => true)")
    return box


def _slides(page, box, stem: str = "") -> list[dict]:
    """Each slide of the strip as the page drew it, measured on a copy 960 px wide (a thumbnail is too small to
    measure 1% on)."""
    out = []
    thumbs = box.locator(".sl-th")
    for i in range(thumbs.count()):
        thumbs.nth(i).locator(".sl-slide").evaluate("""n => { document.querySelectorAll('.rb-shot').forEach((x) => x.remove());
          const c = n.cloneNode(true); c.classList.add('rb-shot');
          Object.assign(c.style, { position: 'fixed', left: '0', top: '0', width: '960px', maxWidth: 'none', border: '0',
            borderRadius: '0', zIndex: '2147483647', boxShadow: 'none' });
          document.body.append(c); }""")
        shot = page.locator(".rb-shot")
        page.wait_for_function("""() => [...document.querySelectorAll('.rb-shot img')].every((im) => im.complete)""")
        out.append(shot.evaluate(DOM_JS))
        if SHOTS and stem:
            Path(SHOTS).mkdir(parents=True, exist_ok=True)
            shot.screenshot(path=f"{SHOTS}/{page.engine}-{stem}-{i + 1}.png")
        page.evaluate("document.querySelectorAll('.rb-shot').forEach((x) => x.remove())")
    return out


def _download(page, box) -> bytes:
    with page.expect_download(timeout=LONG) as dl:
        box.get_by_role("button", name="Download .pptx").click()
    return Path(dl.value.path()).read_bytes()


def _pixels(page, box, i: int, at: list) -> list:
    """The colours of slide i of the strip at points (fractions of the slide), from a picture of it 960 px wide."""
    from PIL import Image
    box.locator(".sl-th").nth(i).locator(".sl-slide").evaluate("""n => { const c = n.cloneNode(true); c.classList.add('rb-shot');
      Object.assign(c.style, { position: 'fixed', left: '0', top: '0', width: '960px', maxWidth: 'none', border: '0',
        borderRadius: '0', zIndex: '2147483647', boxShadow: 'none' });
      document.body.append(c); }""")
    im = Image.open(io.BytesIO(page.locator(".rb-shot").screenshot())).convert("RGB")
    page.evaluate("document.querySelectorAll('.rb-shot').forEach((x) => x.remove())")
    return [im.getpixel((min(im.width - 1, int(x * im.width)), min(im.height - 1, int(y * im.height)))) for x, y in at]


def _mix(a: str, b: str, t: float) -> tuple:
    t = min(1.0, max(0.0, t))
    return tuple(round(int(a[i:i + 2], 16) * (1 - t) + int(b[i:i + 2], 16) * t) for i in (0, 2, 4))


def _rgb(hexc: str) -> str:
    h = hexc.lstrip("#")
    return f"rgb({int(h[0:2], 16)}, {int(h[2:4], 16)}, {int(h[4:6], 16)})"


def _first_family(css: str) -> str:
    return css.split(",")[0].strip().strip("'\"")


@pytest.mark.parametrize("name", FX.NAMES)
def test_the_preview_is_where_and_how_the_file_is(page, server, name):
    spec = FX.SPECS[name]
    tid = _template(page, server, name, FX.build(name))
    deck = {**FX.DECK, "template": tid, "slides": FX.DECK["slides"] + ([FX.LONG_SLIDE] if name == "shrink" else [])}
    box = _show(page, deck)
    drawn = _slides(page, box, name)
    raw = _download(page, box)
    prs = Presentation(io.BytesIO(raw))
    ratio = prs.slide_width / prs.slide_height
    k = 960 / (prs.slide_width / 12700)
    boxes = FX.emu_boxes(raw)
    assert len(boxes) == len(drawn) == len(deck["slides"])
    checked = 0
    for n, (shapes, d) in enumerate(zip(boxes, drawn), 1):
        assert abs(d["aspect"] - ratio) < 0.01 * ratio, f"{name} slide {n}: drawn {d['aspect']:.3f} wide, the file is {ratio:.3f}"
        for shp in shapes:
            if shp["name"].startswith("Figure "):
                cand = [c for c in d["items"] if c["fig"]]
            elif shp["role"] and FX.norm(shp["text"]):
                cand = [c for c in d["items"] if c["role"] == shp["role"] and c["text"].endswith(FX.norm(shp["text"].split("\n")[-1])[-12:])]
            else:
                continue
            assert cand, f"{name} slide {n}: nothing drawn for {shp['role'] or shp['name']} {shp['text'][:30]!r}"
            c = min(cand, key=lambda q: abs(q["x"] - shp["x"]) + abs(q["y"] - shp["y"]))
            for key in ("x", "y", "w", "h"):
                assert abs(c[key] - shp[key]) <= TOL, \
                    f"{name} slide {n} {shp['role'] or shp['name']}: {key} drawn at {c[key]:.4f}, the file has {shp[key]:.4f}"
            if c["fig"]:  # the figure: whole, over its whole box, not dimmed, no frame
                im = c["img"]
                assert im and im["ok"], f"{name} slide {n}: the figure did not load"
                for key in ("x", "y", "w", "h"):
                    assert abs(im[key] - shp[key]) <= TOL, f"{name} slide {n}: the figure's picture {key} {im[key]:.4f} is not its box's {shp[key]:.4f}"
                assert float(c["opacity"]) == 1 and c["border"] in ("0px", "0")
            checked += 1
    assert checked >= 12, checked
    # the title and the text of the bullets slide: the template's fonts, sizes and colours
    items = drawn[1]["items"]
    title = next(c for c in items if c["role"] == "title")
    body = next(c for c in items if c["role"] in ("obj", "body"))
    tp, bp = title["paras"][0], body["paras"][0]
    assert _first_family(tp["font"]) == spec["heading"] and _first_family(bp["font"]) == spec["body"]
    assert abs(tp["pt"] - spec["title_size"] * k) <= 0.02 * spec["title_size"] * k, (tp["pt"], spec["title_size"] * k)
    if name != "shrink":
        assert abs(bp["pt"] - spec["body_size"] * k) <= 0.02 * spec["body_size"] * k, (bp["pt"], spec["body_size"] * k)
    assert tp["color"] == _rgb(spec["ink"]) and bp["color"] == _rgb(spec["ink"])
    if spec.get("paper"):
        assert items[0]["role"] == "bg" and items[0]["bg"] == _rgb(spec["paper"])
    # a line is as tall as the file says: the page's own font must not push the lines of a text area apart
    for q in body["paras"]:
        assert q["lines"] >= 1 and abs(q["h"] - q["lines"] * q["lh"]) <= 0.04 * q["lines"] * q["lh"] + 0.6, \
            f"{name}: a paragraph of {q['lines']} line(s) is {q['h']:.1f}px tall, its lines are {q['lh']:.1f}px"
    if name == "dark43":  # the title slide's gradient from the bottom right corner: gold there, the paper far from it
        px = _pixels(page, box, 0, [(0.985, 0.93), (0.5, 0.9), (0.97, 0.5), (0.1, 0.1)])
        want = [_mix(spec["accent"], spec["paper"], t / 0.6) for t in (0.055, 0.46, 0.455, 1.0)]  # as PowerPoint draws it
        for got, exp in zip(px, want):
            assert max(abs(a - b) for a, b in zip(got, exp)) <= 14, (px, want)
    if name == "bullets":
        assert tp["align"] == "right"
        assert bp["bullet"] == "▪" and bp["bcolor"] == _rgb(spec["accent"])
        assert body["paras"][1]["bullet"] == "\u2013"
    if name == "shrink":  # the title's drop shadow, and the long slide's text shrunk to whole points
        assert "drop-shadow" in title["filter"]
        long_body = next(c for c in drawn[-1]["items"] if c["role"] in ("obj", "body"))
        pt = long_body["paras"][0]["pt"]
        assert pt < 28 * 0.95 and abs(pt - round(pt)) < 0.05, pt
    if name == "nofont":  # said, once, above the slides
        expect(box.locator(".sl-fontnote")).to_contain_text("aren't on this computer")
        expect(box.locator(".sl-fontnote")).to_contain_text("Zzyzx Grotesk Display")


def test_the_masters_background_logo_bar_footer_and_numbers_are_on_every_slide(page, server):
    spec = FX.SPECS["photo"]
    tid = _template(page, server, "photo", FX.build("photo"))
    drawn = _slides(page, _show(page, {**FX.DECK, "template": tid}))
    for n, d in enumerate(drawn, 1):
        bg = d["items"][0]
        assert bg["role"] == "bg" and "/api/slides/asset/" in bg["bgimg"], f"slide {n}: no picture background ({bg['bgimg'][:60]})"
        art = [c for c in d["items"] if c["role"] == "art"]
        assert any(c["bg"] == _rgb(spec["accent"]) and c["w"] > 0.99 and c["y"] < 0.01 for c in art), f"slide {n}: no bar"
        logos = [c for c in art if c.get("img")]
        assert len(logos) == 1 and logos[0]["img"]["ok"] and abs(logos[0]["x"] - 0.86) < TOL, f"slide {n}: no logo"
    # the background picture is served and is a picture
    url = drawn[0]["items"][0]["bgimg"].split('"')[1]
    r = page.request.get(url if url.startswith("http") else server["base"] + url)
    assert r.ok and r.headers["content-type"].startswith("image/")
    hf = FX.SPECS["hf"]
    tid = _template(page, server, "hf", FX.build("hf"))
    drawn = _slides(page, _show(page, {**FX.DECK, "template": tid}))
    for n, d in enumerate(drawn, 1):
        by = {c["role"]: c["text"] for c in d["items"] if c["role"] in ("sldNum", "ftr", "dt")}
        assert by == {"sldNum": str(n), "ftr": FX.norm(hf["footer"]), "dt": FX.norm(hf["date"])}, (n, by)


def test_a_font_only_office_has_is_loaded_and_the_presenter_view_shows_the_same(page, server):
    raw = build_template(**{**TEMPLATES["wide-hf"], "heading": OFFICE_FONT, "body": OFFICE_FONT})
    tid = _template(page, server, "office-font", raw)
    box = _show(page, {**FX.DECK, "template": tid})
    expect(box.locator(".sl-fontnote")).not_to_contain_text(OFFICE_FONT)  # it is here (inside "Office"): not called missing
    # the page was given the font's files and loaded them: text set in it is not the fallback's width
    page.wait_for_function(f"""() => [...document.fonts].some((f) => f.family.replace(/["']/g, '') === '{OFFICE_FONT}' && f.status === 'loaded')""", timeout=LONG)
    widths = page.evaluate(f"""() => {{ const m = (fam) => {{ const s = document.createElement('span');
        s.style.cssText = 'position:fixed;left:-9999px;top:0;font-size:80px;white-space:nowrap;font-family:' + fam; s.textContent = 'Plasma breathing modes';
        document.body.append(s); const w = s.getBoundingClientRect().width; s.remove(); return w; }};
      return [m('"{OFFICE_FONT}", monospace'), m('monospace'), m('"Source Serif 4", "{OFFICE_FONT}"')]; }}""")
    assert abs(widths[0] - widths[1]) > 5, widths            # not the fallback
    drawn = _slides(page, box)
    title = next(c for c in drawn[0]["items"] if c["role"] == "ctrTitle")
    assert _first_family(title["paras"][0]["font"]) == OFFICE_FONT
    # the presenter view: its own window, the same slide read back from the file, in the same font
    with page.expect_popup() as pop:
        box.locator(".sl-presbtn").click()
    pv = pop.value
    try:
        stage = pv.locator(".sl-pv .sl-pv-stage .sl-slide.sl-ox")
        expect(stage).to_have_count(1, timeout=LONG)
        d = stage.evaluate(DOM_JS)
        t2 = next(c for c in d["items"] if c["role"] == "ctrTitle")
        for key in ("x", "y", "w", "h"):
            assert abs(t2[key] - title[key]) <= TOL, (key, t2[key], title[key])
        assert _first_family(t2["paras"][0]["font"]) == OFFICE_FONT
        pv.wait_for_function(f"""() => [...document.fonts].some((f) => f.family.replace(/["']/g, '') === '{OFFICE_FONT}' && f.status === 'loaded')""", timeout=LONG)
    finally:
        pv.close()
        aud = page.locator(".sl-present")
        if aud.count():
            page.keyboard.press("Escape")
