"""Saved figures look like the figures on screen, anywhere they're opened (static/figexport.js), in Chromium and WebKit:
37 charts, diagrams, Mermaid drawings (sequence, class, state, gantt, pie, ER, flowchart) and SVG figures, from AI
answers (tests/e2e/figure_layout_cases.json) and the cases that broke (tests/e2e/figure_export_cases.json), saved
from a chat in the dark theme (the case that leaked dark colours into files) and the light one. Each saved SVG:

- stands on its own: no <foreignObject> (Word, PowerPoint, Inkscape and previews draw HTML labels as nothing: a class
  diagram came out as empty boxes), no CSS variables or currentColor, no stylesheet left to apply, every url(#id) and
  href found in the file, its ids its own, a viewBox and a width and height in numbers;
- every word visible: its colour against what is under it, in a page with no app styles (white words from the dark
  theme on a white page were invisible);
- drawn the same without a browser when rsvg-convert is installed (what file viewers are closer to);
- a Mermaid drawing or a diagram looks like the one on screen in the light theme (the diagram was laid out again,
  wider, and came out arranged differently).

Run:  python -m pytest -q tests/e2e/test_figure_export_e2e.py
"""
from __future__ import annotations

import base64
import io
import json
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

import pytest

pytest.importorskip("playwright.sync_api")
from playwright.sync_api import sync_playwright  # noqa: E402

from rb_testserver import run_server  # noqa: E402

HERE = Path(__file__).parent
CASES = json.loads((HERE / "figure_layout_cases.json").read_text(encoding="utf-8")) + json.loads((HERE / "figure_export_cases.json").read_text(encoding="utf-8"))
RSVG = shutil.which("rsvg-convert")

STRUCT = r"""(svgText) => {
  const out = [];
  const doc = new DOMParser().parseFromString(svgText, 'image/svg+xml');
  if (doc.querySelector('parsererror')) return ['not well-formed: ' + doc.querySelector('parsererror').textContent.slice(0, 80)];
  const svg = doc.documentElement;
  if (!svg.getAttribute('viewBox')) out.push('no viewBox');
  for (const a of ['width', 'height']) if (!/^[\d.]+(px|mm|cm|in|pt)?$/.test(svg.getAttribute(a) || '')) out.push(`no ${a} of its own: ${svg.getAttribute(a)}`);
  if (doc.getElementsByTagName('foreignObject').length) out.push('HTML labels (foreignObject)');
  if (/var\(--/.test(svgText)) out.push('CSS variables');
  if (/currentColor/i.test(svgText)) out.push('currentColor');
  if (doc.getElementsByTagName('style').length) out.push('a stylesheet left to apply');
  const ids = new Map();
  for (const e of doc.querySelectorAll('[id]')) ids.set(e.id, (ids.get(e.id) || 0) + 1);
  if ([...ids.values()].some((n) => n > 1)) out.push('an id used twice');
  for (const m of svgText.matchAll(/url\(\s*['"]?#([^)'"]+)['"]?\s*\)/g)) if (!ids.has(m[1])) out.push('url(#' + m[1] + ') not in the file');
  for (const e of doc.querySelectorAll('*')) for (const a of e.attributes) if (a.localName === 'href') {
    if (a.value.startsWith('#') ? !ids.has(a.value.slice(1)) : !a.value.startsWith('data:')) out.push('href to ' + a.value.slice(0, 40));
  }
  return out;
}"""

# in a page with no styles of the app's: every word's colour against what is painted under it
VISIBLE = r"""() => {
  const svg = document.querySelector('svg'), out = [];
  const rgb = (c) => { const m = /rgba?\(([^)]+)\)/.exec(c || ''); if (!m) return null; const p = m[1].split(',').map(parseFloat); return { r: p[0], g: p[1], b: p[2], a: p.length > 3 ? p[3] : 1 }; };
  const lum = (c) => { const f = (v) => { v /= 255; return v <= 0.03928 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4); }; return 0.2126 * f(c.r) + 0.7152 * f(c.g) + 0.0722 * f(c.b); };
  const contrast = (a, b) => { const x = lum(a), y = lum(b); return (Math.max(x, y) + 0.05) / (Math.min(x, y) + 0.05); };
  const shown = (e) => { for (let n = e; n && n !== document.body; n = n.parentElement) { const cs = getComputedStyle(n); if (cs.display === 'none' || cs.visibility === 'hidden' || parseFloat(cs.opacity) < 0.05) return false; } return true; };
  const sr = svg.getBoundingClientRect();
  let bg = { r: 255, g: 255, b: 255, a: 1 };
  // labels drawn over a white halo (a copy of the words in a thick stroke): they read against the halo
  const halos = new Map();
  for (const t of svg.querySelectorAll('text')) { const cs = getComputedStyle(t); if (parseFloat(cs.strokeWidth) >= 2 && cs.stroke === cs.fill) halos.set(t.textContent.trim() + '@' + Math.round(t.getBoundingClientRect().left), rgb(cs.stroke)); }
  const over = (fg, base) => (fg.a >= 1 ? fg : { r: fg.r * fg.a + base.r * (1 - fg.a), g: fg.g * fg.a + base.g * (1 - fg.a), b: fg.b * fg.a + base.b * (1 - fg.a), a: 1 });
  for (const t of svg.querySelectorAll('text')) {
    const holder = [...t.childNodes].some((c) => c.nodeType === 3 && c.data.trim()) ? t : [...t.querySelectorAll('tspan')].find((s) => s.textContent.trim());
    if (!holder || !shown(t)) continue;
    const cs = getComputedStyle(holder);
    if (parseFloat(cs.strokeWidth) >= 2 && cs.stroke === cs.fill) continue;  // the halo under a label
    const name = t.textContent.trim().slice(0, 30), f = rgb(cs.fill);
    if (!f || cs.fill === 'none' || f.a < 0.05) { out.push('no colour: ' + name); continue; }
    const tb = t.getBoundingClientRect(), cx = tb.left + tb.width / 2, cy = tb.top + tb.height / 2;
    let under = bg;
    for (const r of svg.querySelectorAll('rect, path, polygon, circle, ellipse')) {
      if (!(r.compareDocumentPosition(t) & Node.DOCUMENT_POSITION_FOLLOWING) || r.closest('defs, clipPath, mask, marker, pattern') || !shown(r)) continue;
      const rc = getComputedStyle(r), c = rgb(rc.fill);
      if (!c || rc.fill === 'none') continue;
      c.a *= parseFloat(rc.fillOpacity) * parseFloat(rc.opacity);  // a tinted band under a label
      if (c.a <= 0.02) continue;
      const m = r.getScreenCTM(); if (!m) continue;
      let inside = false; try { inside = r.isPointInFill(new DOMPoint(cx, cy).matrixTransform(m.inverse())); } catch { inside = false; }
      if (inside) under = over(c, under);
    }
    const halo = halos.get(t.textContent.trim() + '@' + Math.round(tb.left));
    if (halo && halo.a > 0.5) under = halo;
    const k = contrast(over(f, under), under);
    if (k < 1.6) out.push(`can't be seen (contrast ${k.toFixed(2)}): ${name}`);
  }
  return out;
}"""


@pytest.fixture(scope="module")
def srv(tmp_path_factory):
    vault = tmp_path_factory.mktemp("figexport") / "vault"
    with run_server(vault, env={"RB_WATCH": "0", "RB_CITES_ON_IMPORT": "0"}) as s:
        yield s


def _wait(page, expr, timeout=30_000):
    """Waits by polling page.evaluate (WebKit can refuse wait_for_function's eval under the app's CSP)."""
    end = time.monotonic() + timeout / 1000
    while not page.evaluate(f"() => !!({expr})"):
        if time.monotonic() > end:
            raise AssertionError(f"timed out waiting for: {expr}")
        page.wait_for_timeout(150)


@pytest.fixture(scope="module", params=["chromium", "webkit"])
def pages(request, srv):
    with sync_playwright() as pw:
        try:
            b = getattr(pw, request.param).launch()
        except Exception as e:  # noqa: BLE001
            pytest.skip(f"no {request.param} for Playwright: {str(e).splitlines()[0]}")
        ctx = b.new_context(viewport={"width": 1400, "height": 1000}, service_workers="block", bypass_csp=True)
        ctx.route("**/api/blocks/repair", lambda r: r.fulfill(json={"src": ""}))
        ctx.route("**/api/blocks/polish", lambda r: r.fulfill(status=409, json={"detail": "off"}))
        p = ctx.new_page()
        p.goto(srv.base + "/")
        _wait(p, "window.__rb && window.__rb.S && window.RBBlocks && window.RBBlocks.get('chart') && window.RBFigExport")
        p.locator("#btn-chat").click()
        # saved files are caught here instead of downloaded
        p.evaluate("""() => { window.__saved = []; window.RBBlocks.saveFile = async (name, mime, data) => {
          let v = data; if (data instanceof Blob) v = await new Promise((r) => { const fr = new FileReader(); fr.onload = () => r(fr.result); fr.readAsDataURL(data); });
          window.__saved.push({ name, mime, data: v }); }; }""")
        blank = ctx.new_page()
        blank.goto("about:blank")
        yield p, blank
        b.close()


def _render(page, cases, theme):
    page.evaluate("(t) => { document.documentElement.dataset.theme = t; }", theme)
    md = "\n\n".join(f"Figure {i + 1}\n\n```{c['lang']}\n{c['src']}\n```" for i, c in enumerate(cases)) + "\n\nEnd."
    page.evaluate("(md) => { const rb = window.__rb; rb.S.chat = [{ role: 'user', content: 'Figures' }, { role: 'assistant', content: md }]; rb.renderChat(); }", md)
    _wait(page, "!document.querySelector('#chat-log .md-visual-wait')", 60_000)
    page.wait_for_timeout(400)
    return page.locator("#chat-log .msg.assistant").last.locator(".md-visual")


def _save_svg(page, box):
    """The SVG the figure's own button saves (Save SVG, or Save image for Mermaid and SVG figures)."""
    more = box.locator(".rb-figmore-btn")  # the quick saves are in the row's More menu
    if more.count() and not box.locator(".rb-figmore").is_visible():
        more.first.click()
    for label in ("Save SVG", "Save image"):
        btn = box.locator(".md-visual-tools button", has_text=label)
        if btn.count() and btn.first.is_visible():
            page.evaluate("window.__saved = []")
            btn.first.click()
            _wait(page, "window.__saved.length", 20_000)
            s = page.evaluate("window.__saved[0]")
            d = s["data"]
            return d if not d.startswith("data:") else base64.b64decode(d.split(",", 1)[1]).decode()
    return None


def _png(path_or_bytes):
    from PIL import Image
    im = Image.open(io.BytesIO(path_or_bytes) if isinstance(path_or_bytes, bytes) else path_or_bytes).convert("RGBA")
    bg = Image.new("RGBA", im.size, (255, 255, 255, 255))
    bg.alpha_composite(im)
    return bg.convert("L")


def _diff(a, b, w=200):
    import numpy as np
    h = max(8, round(w * a.height / a.width))
    a, b = a.resize((w, h)), b.resize((w, h))
    return float(np.abs(np.asarray(a, dtype=np.int16) - np.asarray(b, dtype=np.int16)).mean())


def _ink(im):
    import numpy as np
    a = np.asarray(im, dtype=np.int16)
    return float((np.abs(a - 255) > 40).mean())


@pytest.mark.parametrize("theme", ["dark", "light"])
def test_saved_figures_stand_on_their_own_and_every_word_shows(pages, theme):
    pytest.importorskip("PIL")
    page, blank = pages
    problems, saved = {}, 0
    for k in range(0, len(CASES), 8):
        part = CASES[k:k + 8]
        boxes = _render(page, part, theme)
        for j, c in enumerate(part):
            box = boxes.nth(j)
            if box.locator(".md-visual-err").count():
                continue  # drawn only after the AI fixes it (turned off here): nothing to save
            svg = _save_svg(page, box)
            if svg is None:
                problems[c["id"]] = ["no Save button"]
                continue
            saved += 1
            out = page.evaluate(STRUCT, svg)
            blank.set_content(f"<html><body style='margin:0;background:#fff'>{svg}</body></html>")
            out += blank.evaluate(VISIBLE)
            if RSVG:
                shot = _png(blank.locator("svg").first.screenshot())
                with tempfile.TemporaryDirectory() as td:
                    f = Path(td) / "f.svg"
                    f.write_text(svg)
                    r = subprocess.run([RSVG, "-w", str(shot.width), "-b", "white", str(f)], capture_output=True)
                if r.returncode:
                    out.append("a non-browser renderer can't open it: " + r.stderr.decode()[:80])
                else:
                    other = _png(r.stdout)
                    if _ink(other) < _ink(shot) * 0.6:
                        out.append(f"parts missing without a browser (ink {_ink(other):.3f} vs {_ink(shot):.3f})")
                    if _diff(shot, other) > 9:
                        out.append(f"looks different without a browser ({_diff(shot, other):.1f})")
            if out:
                problems[f"{c['id']} ({c['lang']})"] = out
    assert saved >= 30, f"only {saved} figures were saved"
    assert not problems, json.dumps(problems, indent=1)


def _paper(im):
    """The drawing on white: the chat's paper tint behind a transparent drawing (and near-white pixels) made white,
    so a comparison with the saved file (white) measures the drawing, not the page under it."""
    bg = im.getpixel((1, 1))
    return im.point(lambda v: 255 if v >= min(bg, 250) - 3 else v)


def _same_drawing(page, blank, font_css=""):
    """Mermaid drawings and diagrams that look different saved than on screen (light theme): {id: why}."""
    cases = [c for c in CASES if c["lang"] in ("mermaid", "diagram")]
    far = {}
    for k in range(0, len(cases), 8):
        part = cases[k:k + 8]
        boxes = _render(page, part, "light")
        for j, c in enumerate(part):
            box = boxes.nth(j)
            if box.locator(".md-visual-err").count() or box.locator("[data-overview='1']").count():
                continue  # an overview, too small to read in the chat, is saved laid out for a page
            if "md-visual-chart" in (box.get_attribute("class") or ""):
                continue  # a Mermaid timeline or xychart drawn as a chart: charts are saved at a page's width
            fig = box.locator(".md-visual-fig svg").first
            if not fig.count():
                continue
            fig.scroll_into_view_if_needed()
            screen = _png(fig.screenshot())
            svg = _save_svg(page, box)
            head = f"<style>{font_css}</style>" if font_css else ""
            blank.set_content(f"<html><head>{head}</head><body style='margin:0;background:#fff'>{svg}</body></html>")
            if font_css:
                blank.evaluate("() => document.fonts.ready.then(() => true)")
            saved = _png(blank.locator("svg").first.screenshot())
            ra, rb = screen.width / screen.height, saved.width / saved.height
            # (best of the drawing as it is and moved by a pixel: one sitting at a half pixel in the chat, where the
            # figures above it end, is drawn a pixel off, and a small one's thin lines then all differ)
            a, b2 = _paper(screen), _paper(saved)
            d = min(_diff(a, b2), _diff(a.crop((0, 1, a.width, a.height)), b2.crop((0, 0, b2.width, b2.height - 1))),
                    _diff(a.crop((0, 0, a.width, a.height - 1)), b2.crop((0, 1, b2.width, b2.height))))
            if abs(ra - rb) / ra > 0.12:
                far[c["id"]] = f"proportions {ra:.2f} on screen, {rb:.2f} saved"
            elif d > 12:
                far[c["id"]] = f"looks different (mean difference {d:.1f})"
    return far


def test_a_saved_mermaid_drawing_or_diagram_looks_like_the_one_on_screen(pages):
    """In the light theme, on screen and saved, side by side: the same drawing (not laid out again, not restyled)."""
    pytest.importorskip("PIL")
    page, blank = pages
    far = _same_drawing(page, blank)
    assert not far, json.dumps(far, indent=1)


# arrows of every kind a drawing has them (a marker at the end, at both ends turned round, at a polyline's corners,
# inherited from a group, in the line's own colour, cut off at its box), with maths in two labels
ARROWS = r"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 400 200">
<defs><marker id="arrow" markerWidth="10" markerHeight="7" refX="9" refY="3.5" orient="auto"><polygon points="0 0, 10 3.5, 0 7" fill="#333"/></marker>
<marker id="a2" viewBox="0 0 10 10" refX="5" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse"><path d="M 0 0 L 10 5 L 0 10 z" fill="context-stroke"/></marker>
<marker id="big" markerWidth="4" markerHeight="4" refX="2" refY="2" markerUnits="userSpaceOnUse" orient="45"><circle cx="2" cy="2" r="5" fill="orange"/></marker></defs>
<rect x="20" y="60" width="100" height="50" fill="#eef" stroke="#333"/>
<text x="70" y="90" text-anchor="middle" font-size="14">Anode ($+V_d$)</text>
<line x1="120" y1="85" x2="260" y2="85" stroke="#333" stroke-width="2" marker-end="url(#arrow)"/>
<g transform="translate(300 20) rotate(20)" stroke="#080" fill="none" marker-mid="url(#arrow)" marker-end="url(#big)"><polyline points="0,0 40,30 0,60 40,90"/></g>
<path d="M 260 150 C 200 180 150 180 120 150" fill="none" stroke="#c00" stroke-width="2" marker-end="url(#a2)" marker-start="url(#a2)"/>
<text x="190" y="75" text-anchor="middle" font-size="12">$\dot m = \frac{I}{e}$</text>
</svg>"""


def test_a_saved_figure_keeps_its_arrowheads_and_its_typeset_maths(pages):
    """The owner, 2026-12-17: "when copying a figure svg, the arrows don't copy over, they become just lines. And
    the equations aren't typeset either". PowerPoint, Keynote and Figma don't draw an SVG <marker>, and Save image
    saved an SVG figure's maths as its TeX. Saved, the arrowheads are shapes of their own, drawn where the browser
    draws the markers, and the maths is typeset as in the answer."""
    pytest.importorskip("PIL")
    import numpy as np
    page, blank = pages
    box = _render(page, [{"lang": "svg", "src": ARROWS}], "light").nth(0)
    _wait(page, "(() => { const i = document.querySelector('#chat-log .msg.assistant:last-child .md-visual-fig img'); return i && decodeURIComponent(i.src).includes('rb-math-label'); })()")
    shown = page.evaluate("decodeURIComponent(document.querySelector('#chat-log .msg.assistant:last-child .md-visual-fig img').src.split(',')[1])")
    saved = _save_svg(page, box)
    assert saved and not page.evaluate(STRUCT, saved)
    assert "<marker" not in saved and "marker-end=\"url(" not in saved, "an arrowhead is still a marker"
    assert "$" not in saved and "\\frac" not in saved, "maths saved as its TeX"
    # the words and the maths text can show are still text (the owner, 2026-12-18: "the figure export is bad now,
    # the text should still be text"): one <text> with the subscript a smaller <tspan>; only the fraction is outlines
    label = page.evaluate("""(svg) => { const d = new DOMParser().parseFromString(svg, 'image/svg+xml');
      const t = [...d.querySelectorAll('text')].find((x) => x.textContent.includes('Anode'));
      return t ? { text: t.textContent.replace(/\u200b/g, ''), subs: [...t.querySelectorAll('tspan')].map((s) => [s.textContent, s.getAttribute('dy'), s.getAttribute('font-size')]),
                   anchor: t.getAttribute('text-anchor') || getComputedStyle(t).textAnchor, outlines: d.querySelectorAll('.rb-math-label').length } : null; }""", saved)
    assert label and label["text"] == "Anode (+Vd)", label
    assert label["subs"][0][0] == "d" and float(str(label["subs"][0][1]).replace("px", "")) > 0 and float(str(label["subs"][0][2]).replace("px", "")) < 14, label
    assert label["outlines"] == 1, label  # the fraction, and nothing else

    def picture(svg):
        blank.set_viewport_size({"width": 820, "height": 420})
        blank.set_content("<body style='margin:0;background:#fff'>" + svg.replace("<svg ", "<svg style='width:800px;height:400px' ", 1) + "</body>")
        # the arrowheads are what is compared: the labels are text in the file and typeset in the answer
        blank.evaluate("document.querySelectorAll('svg text, svg .rb-math-label').forEach((e) => e.remove())")
        return np.asarray(_png(blank.screenshot()), dtype=np.int16)

    # beside the drawing in the answer (the browser's own markers), and the same with no arrowheads at all.
    # (WebKit paints a "context-stroke" marker black; the saved one has the line's colour, so darkness is compared
    # only where both have ink or neither has.)
    import re
    ink = lambda a: a < 200  # noqa: E731
    with_heads, ours = ink(picture(shown)), ink(picture(saved))
    without = ink(picture(re.sub(r'\smarker-(start|mid|end)="[^"]*"', "", shown)))
    heads = int((with_heads & ~without).sum())
    assert heads > 300, "the drawing in the answer has no arrowheads to compare"
    missing = int((with_heads & ~without & ~ours).sum())
    extra = int((ours & ~with_heads).sum())
    assert missing < heads * 0.08, f"{missing} of {heads} arrowhead pixels are not in the saved figure"
    assert extra < heads * 0.08 + 60, f"{extra} pixels of ink the drawing in the answer doesn't have"
