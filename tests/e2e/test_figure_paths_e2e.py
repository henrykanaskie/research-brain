"""The three paths a figure can take besides a Vega chart in Chromium, each checked in Chromium and WebKit (the engine
of the Mac window):

Mermaid's own drawings (a sequence, class, state, ER, Gantt or pie diagram: static/visuals.js draws them, the style
comes from static/figedit.js mermaidSource, the rest from static/figures.js):
- each look gives them its type face and text size, and a pie's slices are the charts' tested palette in every look;
- with a journal chosen they are shown and saved on its column (SVG in mm, PNG and TIFF at 600 DPI, EPS), their text
  is set no smaller than the venue's floor, and a Gantt chart is laid out at the column's width;
- the figure check measures what it can (text under the floor, text past the edge) and says plainly that it judged
  nothing else;
- a Gantt chart's dates are readable in the chat (they were 4 px) and do not run into each other;
- a label Mermaid centres on its box is in the middle in WebKit too (it sat 3 to 5 px high there).

Python plots (matplotlib in the Pyodide sandbox: static/looks.js mplLook is what the app passes in):
- every look cycles through the charts' palette (Expressive kept matplotlib's colours, Minimal a row of greys), in
  its own text size and line weight, and with a journal chosen no text is set under the venue's floor.

WebKit and the Mac window:
- with the CSS the Mac window's toolkit can add to a page (no text selection on <body>), a figure's words, its
  caption and its check can still be selected, the caption edited, the data copied and the editor's fields typed in;
- a figure of 20 to 30 megapixels (a 2 x 2 at two columns, 600 DPI) is saved at the resolution asked for in WebKit
  too: it was cut to 16 megapixels there, a phone's limit.

Run:  python -m pytest -q tests/e2e/test_figure_paths_e2e.py
"""
from __future__ import annotations

import base64
import io
import json
import os
import re
import struct
import time
import urllib.request
from pathlib import Path

import pytest

pytest.importorskip("playwright.sync_api")
from playwright.sync_api import sync_playwright  # noqa: E402

from rb_testserver import run_server  # noqa: E402

HERE = Path(__file__).parent
EXPORT = {c["id"]: c for c in json.loads((HERE / "figure_export_cases.json").read_text(encoding="utf-8"))}
LOOKS_CASES = {c["id"]: c for c in json.loads((HERE / "figure_looks_cases.json").read_text(encoding="utf-8"))}
LOOKS = ["presentation", "paper", "minimal", "expressive"]
PAL = ["#215CBE", "#B4861C", "#86091A", "#478456", "#703E72", "#018ECC", "#6F6E0F", "#1E3E41"]  # static/figures.js PAL.light.cat
# what each look means for a drawing Mermaid makes (static/figedit.js MM_LOOK): the face first in its list, the size
MM = {"presentation": ("helvetica neue", 15), "paper": ("arial", 11.5), "minimal": ("helvetica neue", 12.5), "expressive": ("avenir next", 14)}
# and for a Python plot (static/looks.js mplLook): font.size, lines.linewidth
MPL = {"presentation": (12, 2.4), "paper": (8, 1), "minimal": (10, 1.4), "expressive": (11, 2.8)}
AIAA1 = {"venue": "aiaa", "col": "single"}   # 82.55 mm, text from 8 pt, 600 DPI
AIAA1_PX = 82.55 * 96 / 25.4
FLOOR_PX = 8 / 0.75                           # 8 pt in CSS px
# the CSS pywebview adds to every page of a window made without text_select (webview/js/customize.js)
NO_SELECT = "body {-webkit-user-select: none; -khtml-user-select: none; -ms-user-select: none; user-select: none; cursor: default;}"
CACHE = Path(os.environ.get("RB_TEST_PYODIDE_DIR") or Path.home() / ".cache" / "research_brain_tests" / "pyodide")
READY = "window.__rb && window.__rb.S && window.RBBlocks && window.RBBlocks.get('chart') && window.RBLooks && window.RBFigEdit && window.RBFigures"

# What a drawn figure box shows: its text's faces and sizes, the colours of its marks, its width, its chip.
INFO = r"""(box) => {
  const svg = box.querySelector('.md-visual-fig svg');
  if (!svg) return { err: (box.querySelector('.md-visual-err') || {}).title || 'not drawn' };
  const hex = (c) => { const m = /rgba?\(([\d.]+),\s*([\d.]+),\s*([\d.]+)(?:,\s*([\d.]+))?/.exec(c || ''); return m && (m[4] === undefined || +m[4] > 0) ? '#' + [m[1], m[2], m[3]].map((v) => Math.round(+v).toString(16).padStart(2, '0')).join('').toUpperCase() : null; };
  const T = [...svg.querySelectorAll('text')].filter((t) => t.textContent.trim() && t.getClientRects().length && getComputedStyle(t).display !== 'none');
  const sr = svg.getBoundingClientRect(), k = sr.width / svg.viewBox.baseVal.width;
  const fills = new Set();
  for (const e of svg.querySelectorAll('path, rect, circle')) { const h = hex(getComputedStyle(e).fill); if (h) fills.add(h); }
  const chip = box.querySelector('.rb-figcheck-chip');
  return { faces: [...new Set(T.map((t) => getComputedStyle(t).fontFamily.split(',')[0].replace(/["']/g, '').trim().toLowerCase()))],
    sizes: [...new Set(T.map((t) => parseFloat(getComputedStyle(t).fontSize)))].sort((a, b) => a - b),
    shown: T.map((t) => { const m = t.getScreenCTM(); return parseFloat(getComputedStyle(t).fontSize) * (m ? Math.hypot(m.a, m.b) : k); }).sort((a, b) => a - b),
    fills: [...fills], w: sr.width, vbw: svg.viewBox.baseVal.width,
    chip: chip ? chip.textContent : null, quiet: chip ? chip.classList.contains('rb-figcheck-na') : null,
    list: [...box.querySelectorAll('.rb-figcheck-list li')].map((li) => li.textContent), check: box.dataset.mmCheck ? JSON.parse(box.dataset.mmCheck) : null,
    more: [...box.querySelectorAll('.rb-figmore button')].map((b) => b.textContent.trim()) };
}"""
# A Mermaid figure's quick saves (static/figures.js saveMermaid), caught instead of downloaded: { name: base64 }.
SAVE_MM = r"""async (src) => {
  const B = window.RBBlocks, got = {}, real = B.saveFile;
  B.saveFile = async (name, type, data) => { const blob = data instanceof Blob ? data : new Blob([data], { type }); const a = new Uint8Array(await blob.arrayBuffer());
    let s = ''; for (let i = 0; i < a.length; i += 8192) s += String.fromCharCode.apply(null, a.subarray(i, i + 8192)); got[name] = btoa(s); };
  try {
    for (const k of ['svg', 'png', 'tiff', 'eps']) await window.RBFigures.saveMermaid(k, src);
    for (let i = 0; i < 200 && Object.keys(got).length < 4; i++) await new Promise((r) => setTimeout(r, 50));  // (a save is not waited for)
  } finally { B.saveFile = real; }
  return got;
}"""
# A chart's quick Save PNG for a journal, caught: base64.
SAVE_PNG = r"""async ([src, target]) => {
  const B = window.RBBlocks, real = B.saveFile; let out = null;
  window.RBLooks.setTarget(target);
  B.saveFile = async (name, type, data) => { const a = new Uint8Array(await data.arrayBuffer());
    let s = ''; for (let i = 0; i < a.length; i += 8192) s += String.fromCharCode.apply(null, a.subarray(i, i + 8192)); out = btoa(s); };
  try {
    for (const s of B.get('chart').save) if (s.label === 'Save PNG') await s.run(src, null);
    for (let i = 0; i < 400 && !out; i++) await new Promise((r) => setTimeout(r, 50));
  } finally { B.saveFile = real; window.RBLooks.setTarget(null); }
  return out;
}"""


def _wait(page, expr, timeout=40_000):
    end = time.monotonic() + timeout / 1000
    while not page.evaluate(f"() => !!({expr})"):
        if time.monotonic() > end:
            raise AssertionError(f"timed out waiting for: {expr}")
        page.wait_for_timeout(150)


def _png(b):
    """(width, height, dpi or None) of a PNG, from its header and its pHYs chunk."""
    assert b[:8] == b"\x89PNG\r\n\x1a\n"
    w, h = struct.unpack(">II", b[16:24])
    i = b.find(b"pHYs")
    return w, h, (round(struct.unpack(">I", b[i + 4:i + 8])[0] * 0.0254) if i > 0 else None)


@pytest.fixture(scope="module")
def srv(tmp_path_factory):
    vault = tmp_path_factory.mktemp("figpaths") / "vault"
    with run_server(vault, env={"RB_WATCH": "0", "RB_CITES_ON_IMPORT": "0"}) as s:
        yield s


@pytest.fixture(scope="module", params=["chromium", "webkit"])
def browser(request):
    with sync_playwright() as pw:
        try:
            b = getattr(pw, request.param).launch()
        except Exception as e:  # noqa: BLE001
            pytest.skip(f"no {request.param} for Playwright: {str(e).splitlines()[0]}")
        b.engine = request.param
        yield b
        b.close()


def _open(browser, srv, *, init=None, bypass=True, width=1400):
    ctx = browser.new_context(viewport={"width": width, "height": 1000}, service_workers="block", bypass_csp=bypass)
    ctx.route("**/api/blocks/repair", lambda r: r.fulfill(json={"src": ""}))
    ctx.route("**/api/blocks/polish", lambda r: r.fulfill(status=409, json={"detail": "off"}))
    if init:
        ctx.add_init_script(init)
    p = ctx.new_page()
    p.errors = []
    p.on("pageerror", lambda e: p.errors.append(str(e)))
    p.goto(srv.base + "/")
    _wait(p, READY)
    return p


@pytest.fixture(scope="module")
def page(browser, srv):
    p = _open(browser, srv)
    yield p
    p.evaluate("() => window.RBLooks.setTarget(null)")
    # (WebKit reports a request the closing page cut short, the settings mirror's, as a page error)
    errors = [e for e in p.errors if "access control checks" not in e]
    assert not errors, errors
    p.context.close()


def _look(page, look, target=None):
    page.evaluate("(l) => window.RBLooks.setDefault(l)", look)
    _wait(page, f"window.RBLooks.current() === '{look}'")
    page.evaluate("(t) => window.RBLooks.setTarget(t)", target)


def _draw(page, cases, width=620):
    """The blocks drawn in the chat: the locator of their boxes."""
    md = "\n\n".join(f"Figure {i + 1}\n\n```{c['lang']}\n{c['src']}\n```" for i, c in enumerate(cases)) + "\n\nEnd."
    page.evaluate("""([md, w]) => { document.documentElement.style.setProperty('--chat-w', w + 'px');
      const rb = window.__rb; rb.S.chat = [{ role: 'user', content: 'Figures' }, { role: 'assistant', content: md }];
      if (document.querySelector('#chat').hidden) rb.openChat(); rb.renderChat(); }""", [md, width])
    last = "[...document.querySelectorAll('#chat-log .msg.assistant')].pop()"
    _wait(page, f"{last} && {last}.querySelectorAll('.md-visual').length === {len(cases)} && !{last}.querySelector('.md-visual-wait, .md-visual-pending')")
    # (a Mermaid drawing is measured and given its chip a frame after it is drawn)
    n = sum(1 for c in cases if c["lang"] == "mermaid" and not re.match(r"\s*(flowchart|graph|xychart|timeline)", c["src"]))
    _wait(page, f"{last}.querySelectorAll('.rb-figcheck-mm').length >= {n}")
    page.wait_for_timeout(250)
    return page.locator("#chat-log .msg.assistant").last.locator(".md-visual")


def _info(page, boxes, i=0):
    return page.evaluate(INFO, boxes.nth(i).element_handle())


# ------------------------------------------------------------------ Mermaid's own drawings: the style
@pytest.mark.parametrize("look", LOOKS)
def test_a_mermaid_drawing_has_its_looks_type_and_the_charts_palette(page, look):
    _look(page, look)
    boxes = _draw(page, [EXPORT["mm-seq"], EXPORT["mm-pie"], EXPORT["mm-class"], EXPORT["mm-er"]])
    face, size = MM[look]
    for i, name in enumerate(["sequence", "pie", "class", "er"]):
        f = _info(page, boxes, i)
        assert "err" not in f, (name, f)
        assert f["faces"] == [face], (look, name, f["faces"])     # every word in the look's face (a Gantt title was Trebuchet)
        assert size in f["sizes"] and min(f["sizes"]) >= size - 1.01, (look, name, f["sizes"])
    pie = _info(page, boxes, 1)
    # a pie's three slices: the palette's first three, in every look (Paper drew Okabe-Ito, Minimal one blue, the
    # others an older palette), at full strength (mermaid draws slices at 70%)
    assert set(PAL[:3]) <= set(pie["fills"]), (look, pie["fills"])
    assert not (set(pie["fills"]) & {"#3E6FA8", "#D8763A", "#3D9673", "#0072B2", "#D55E00", "#009E73", "#1F4E79"}), pie["fills"]
    opacity = page.evaluate("(b) => [...b.querySelectorAll('.pieCircle')].map((e) => +getComputedStyle(e).opacity)", boxes.nth(1).element_handle())
    assert opacity and all(o == 1 for o in opacity), opacity


def test_the_looks_set_mermaid_drawings_apart(page):
    seen = {}
    for look in LOOKS:
        _look(page, look)
        f = _info(page, _draw(page, [EXPORT["mm-seq"]]))
        seen[look] = (f["faces"][0], max(f["sizes"]))
    assert len(set(seen.values())) == 4, seen
    assert seen["paper"][1] < seen["minimal"][1] < seen["expressive"][1] < seen["presentation"][1], seen


def test_a_label_mermaid_centres_on_its_box_is_in_the_middle(page):
    """WebKit does not hand a text's baseline on to the pieces inside it: a sequence's actors sat above the middle."""
    for look in ("paper", "presentation"):
        _look(page, look)
        boxes = _draw(page, [EXPORT["mm-seq"]])
        off = page.evaluate("""(box) => { const out = []; for (const t of box.querySelectorAll('.md-visual-fig svg text.actor')) {
          const r = t.previousElementSibling && t.previousElementSibling.tagName === 'rect' ? t.previousElementSibling : t.parentElement.querySelector('rect');
          if (!r) continue; const a = t.getBoundingClientRect(), b = r.getBoundingClientRect(); out.push((a.top + a.height / 2) - (b.top + b.height / 2)); } return out; }""",
                            boxes.first.element_handle())
        assert off and all(abs(o) <= 1 for o in off), (look, off)


def test_a_gantt_charts_dates_are_readable_and_apart(page):
    _look(page, "presentation")
    boxes = _draw(page, [EXPORT["mm-gantt"]])
    f = _info(page, boxes)
    assert f["shown"][0] >= 9.5, f["shown"][:3]        # they were 4 px: laid out at the page's width, fitted to the chat
    assert f["w"] <= 600 and abs(f["w"] - f["vbw"]) <= 2, f  # drawn at the chat's width, not shrunk
    apart = page.evaluate("""(box) => { const R = [...box.querySelectorAll('.md-visual-fig svg .grid .tick text')].filter((t) => t.getClientRects().length && t.getAttribute('display') !== 'none')
      .map((t) => t.getBoundingClientRect()).sort((a, b) => a.left - b.left); let ok = R.length >= 2;
      for (let i = 1; i < R.length; i++) if (R[i].left < R[i - 1].right + 1) ok = false; return [ok, R.length]; }""", boxes.first.element_handle())
    assert apart[0] and apart[1] >= 3, apart


# ------------------------------------------------------------------ Mermaid's own drawings: the journal and the check
def test_with_a_journal_a_mermaid_drawing_is_on_its_column_with_no_text_under_the_floor(page):
    _look(page, "paper", AIAA1)
    boxes = _draw(page, [EXPORT["mm-gantt"], EXPORT["mm-class"], EXPORT["mm-seq"], EXPORT["mm-pie"]])
    gantt, cls, seq, pie = (_info(page, boxes, i) for i in range(4))
    # a Gantt chart is laid out at the column's width, its dates and names at the floor or above
    assert abs(gantt["w"] - AIAA1_PX) <= 1.5 and abs(gantt["vbw"] - AIAA1_PX) <= 1.5, gantt
    assert gantt["sizes"][0] >= FLOOR_PX - 0.06, gantt["sizes"]
    assert gantt["check"]["open"] == [] and gantt["check"]["k"] == 1 and gantt["check"]["target"] == "aiaa1", gantt["check"]
    # a narrow drawing is not blown up to the column; its text is the look's, above the floor
    assert cls["w"] < AIAA1_PX and abs(cls["w"] - cls["vbw"]) <= 1 and cls["sizes"][0] >= FLOOR_PX, cls
    # a pie is one width whatever its text: its words are set larger, and are 8 pt or more once it is on the column
    assert abs(pie["w"] - AIAA1_PX) <= 1.5 and pie["shown"][0] * 0.75 >= 8 - 0.06, pie
    assert pie["check"]["open"] == [], pie["check"]
    # a sequence wider than the column is made smaller to fit it, and the check says its text is then under the floor
    assert abs(seq["w"] - AIAA1_PX) <= 1.5 and seq["vbw"] > AIAA1_PX, seq
    assert seq["quiet"] is False and re.search(r"text is \d\.\d pt on the column \(under 8 pt\): the drawing is wider than the column", seq["chip"]), seq["chip"]
    said = float(re.search(r"text is ([\d.]+) pt", seq["chip"]).group(1))
    assert abs(said - seq["shown"][0] * 0.75) <= 0.11, (said, seq["shown"][0])
    # the text floor is the venue's: Nature asks for 5 pt, and the same sequence is then large enough at two columns
    _look(page, "paper", {"venue": "nature", "col": "double"})
    f = _info(page, _draw(page, [EXPORT["mm-seq"]]))
    assert f["check"]["open"] == [] and f["quiet"] is True, f["check"]
    _look(page, "paper", None)


def test_the_check_says_plainly_what_it_did_not_judge(page):
    _look(page, "presentation")
    boxes = _draw(page, [EXPORT["mm-seq"], EXPORT["mm-flow"], LOOKS_CASES["real-spectrum-two-series"]])
    seq = _info(page, boxes, 0)
    assert seq["chip"] == "Not fully checked: Mermaid drew this figure" and seq["quiet"] is True, seq["chip"]
    assert len(seq["list"]) == 1 and "measured its text size and its edges only" in seq["list"][0] and "cannot judge the title, units, colours or overlapping text" in seq["list"][0], seq["list"]
    # the list opens on a click, as a chart's does
    chip = boxes.nth(0).locator(".rb-figcheck-chip")
    chip.click()
    assert chip.get_attribute("aria-expanded") == "true" and boxes.nth(0).locator(".rb-figcheck-list").is_visible()
    # a flowchart is drawn and checked by the app itself, and a chart that is in order has no chip: neither says this
    for i in (1, 2):
        assert boxes.nth(i).locator(".rb-figcheck-mm").count() == 0, i
    # text Mermaid let run past the drawing's edge is reported
    wide = {"lang": "mermaid", "src": "pie title " + "A very long title that no pie is wide enough to hold in one line of text " * 2 + '\n    "Xenon" : 60\n    "Krypton" : 40'}
    f = _info(page, _draw(page, [wide]))
    assert f["quiet"] is False and any("runs past the figure’s edge" in x for x in f["check"]["open"]), f["check"]


def test_a_mermaid_drawing_is_saved_for_its_journal(page):
    _look(page, "paper", AIAA1)
    boxes = _draw(page, [EXPORT["mm-seq"]])
    f = _info(page, boxes)
    # the saves are under More, with the caption beside it: SVG (Save image), PNG, TIFF and EPS
    assert f["more"][:4] == ["Save PNG", "Save TIFF", "Save EPS", "Save image"], f["more"]
    got = {k: base64.b64decode(v) for k, v in page.evaluate(SAVE_MM, EXPORT["mm-seq"]["src"]).items()}
    assert sorted(got) == ["diagram.eps", "diagram.png", "diagram.svg", "diagram.tif"], sorted(got)
    head = re.search(r"<svg\b[^>]*>", got["diagram.svg"].decode("utf-8")).group(0)
    assert re.search(r'\swidth="82\.55mm"', head), head
    w, h, dpi = _png(got["diagram.png"])
    assert abs(w - 82.55 / 25.4 * 600) <= 1 and dpi == 600, (w, dpi)
    from PIL import Image
    im = Image.open(io.BytesIO(got["diagram.png"])).convert("L")
    dark = sum(1 for v in im.resize((400, max(1, round(400 * h / w)))).getdata() if v < 160)
    assert dark > 100, "the picture is drawn, not blank"
    tif = Image.open(io.BytesIO(got["diagram.tif"]))
    assert tif.format == "TIFF" and abs(tif.size[0] - w) <= 1 and round(float(tif.info["dpi"][0])) == 600, (tif.size, tif.info.get("dpi"))
    eps = got["diagram.eps"]
    assert eps[:10].startswith(b"%!PS-Adobe") and b"%%BoundingBox: 0 0 234 " in eps[:400], eps[:200]  # 82.55 mm is 234 pt
    # with no journal the files are the drawing at its own size, as before
    _look(page, "paper", None)
    got = {k: base64.b64decode(v) for k, v in page.evaluate(SAVE_MM, EXPORT["mm-seq"]["src"]).items()}
    head = re.search(r"<svg\b[^>]*>", got["diagram.svg"].decode("utf-8")).group(0)
    assert re.search(r'\swidth="\d+(\.\d+)?"', head), head   # (in px, its own width: no unit)
    assert _png(got["diagram.png"])[2] is None


def test_edit_figure_draws_a_mermaid_figure_for_the_journal(page):
    _look(page, "paper", AIAA1)
    page.evaluate("""() => { window.__saved = []; window.RBBlocks.saveFile = async (name, mime, data) => {
      const buf = typeof data === 'string' ? new TextEncoder().encode(data) : new Uint8Array(await data.arrayBuffer());
      let bin = ''; for (let i = 0; i < buf.length; i += 0x8000) bin += String.fromCharCode.apply(null, buf.subarray(i, i + 0x8000));
      window.__saved.push({ name, b64: btoa(bin) }); return true; }; }""")
    page.evaluate("""async (src) => { const fe = await window.RBFigEdit.open('mermaid', src, { title: 't', onSave: () => {} });
      await fe.wait(); window.__journal = !!document.querySelector('.fe-sheet .lk-target'); await fe.exportAs('png'); await fe.exportAs('pdf'); fe.close(true); }""", EXPORT["mm-gantt"]["src"])
    assert page.evaluate("window.__journal"), "the journal can be picked in Edit figure for a Mermaid figure too"
    png, pdf = (base64.b64decode(s["b64"]) for s in page.evaluate("window.__saved"))
    assert abs(_png(png)[0] - 82.55 / 25.4 * 600) <= 1, _png(png)
    box = re.search(rb"/MediaBox \[\s*0 0 ([\d.]+) ([\d.]+)\s*\]", pdf)
    assert abs(float(box.group(1)) - 82.55 / 25.4 * 72) < 0.05, box.group(0)
    _look(page, "paper", None)


# ------------------------------------------------------------------ Python plots: what the app passes in
@pytest.mark.parametrize("look", LOOKS)
def test_python_plots_are_given_the_palette_and_the_looks_type(page, look):
    _look(page, look)
    m = page.evaluate("() => window.RBLooks.mplLook()")
    assert [c.upper() for c in m["cycle"]] == PAL, m["cycle"]   # every look, Expressive and Minimal too
    assert (m["font.size"], m["lines.linewidth"]) == MPL[look], m
    assert m["font.family"] == "sans-serif" and m["look"] == look   # (Paper's charts are in a sans; its plots were in a serif)
    assert ("image.cmap" in m) == (look == "minimal")
    assert "figure.figsize" not in m and "target" not in m
    assert len(json.dumps(m)) < 4000   # the sandbox takes no more
    # a journal: no text under its floor, and the column's width in inches and its resolution for the worker
    _look(page, look, AIAA1)
    t = page.evaluate("() => window.RBLooks.mplLook()")
    assert t["font.size"] == max(MPL[look][0], 8) and t["axes.titlesize"] >= 8, t
    assert t["figure.figsize"] == [3.25, 2.438] and t["savefig.dpi"] == 600 and t["target"]["minPt"] == 8, t
    _look(page, look, {"venue": "nature", "col": "double"})
    assert page.evaluate("() => window.RBLooks.mplLook()")["font.size"] == MPL[look][0]   # 5 pt: nothing to raise
    _look(page, look, None)


def _cdn_ok() -> bool:
    if (CACHE / "pyodide.js").exists() or any(CACHE.glob("*/pyodide.js")):
        return True
    try:
        from research_brain import pyrun
        urllib.request.urlopen(urllib.request.Request(pyrun.BASE + "pyodide-lock.json", method="HEAD"), timeout=8).close()
        return True
    except Exception:
        return False


PLOT = """import json
import matplotlib as mpl
import matplotlib.pyplot as plt
fig, ax = plt.subplots()
for i in range(3):
    ax.plot([0, 1, 2], [i, i + 1, i + 3], label=f"s{i}")
ax.set_xlabel("x (s)"); ax.set_ylabel("y (V)"); ax.legend()
fig.canvas.draw()
print("RC " + json.dumps({"size": mpl.rcParams["font.size"], "line": mpl.rcParams["lines.linewidth"], "cycle": mpl.rcParams["axes.prop_cycle"].by_key()["color"],
    "drawn": [l.get_color() for l in ax.get_lines()], "tick": ax.get_xticklabels()[0].get_fontsize(), "label": ax.xaxis.label.get_fontsize(),
    "legend": ax.get_legend().get_texts()[0].get_fontsize(), "family": mpl.rcParams["font.family"]}))
"""


@pytest.fixture(scope="module")
def pysrv(tmp_path_factory):
    if not _cdn_ok():
        pytest.skip("no connection to the Pyodide CDN to fetch Python's files")
    vault = tmp_path_factory.mktemp("figpaths-py") / "vault"
    CACHE.mkdir(parents=True, exist_ok=True)
    with run_server(vault, env={"RB_WATCH": "0", "RB_PYODIDE_DIR": str(CACHE)}, offline=False) as s:
        yield s


@pytest.fixture(scope="module")
def pypage(browser, pysrv):
    p = _open(browser, pysrv, bypass=False, width=1300)   # (the sandbox runs under the app's real policy)
    _wait(p, "window.RBRunCode")
    yield p
    p.evaluate("() => { if (window.RBRunCode.isRunning()) window.RBRunCode.stop(); window.RBLooks.setTarget(null); }")
    p.context.close()


def _run(page, code):
    page.evaluate("""(a) => { const rb = window.__rb; if (document.querySelector('#chat').hidden) rb.openChat();
      rb.S.chat = [{ role: 'user', content: 'code please' }, { role: 'assistant', content: a }]; rb.renderChat(); }""", f"```python\n{code}\n```")
    page.locator("#chat-log .code-run").first.click()
    _wait(page, "document.querySelectorAll('#chat-log .rc-time').length >= 1", 300_000)
    out = page.locator("#chat-log .rc-out").first
    text = out.inner_text()
    line = next((x for x in text.splitlines() if x.startswith("RC ")), None)
    assert line, text[:600]
    assert out.locator("img").count() == 1
    return json.loads(line[3:]), out


@pytest.mark.timeout(600)
@pytest.mark.parametrize("look", LOOKS)
def test_a_python_plot_is_drawn_in_the_palette_and_type_of_each_look(pypage, look):
    _look(pypage, look)
    rc, out = _run(pypage, PLOT)
    assert [c.upper() for c in rc["cycle"]] == PAL and [c.upper() for c in rc["drawn"]] == PAL[:3], rc
    assert (rc["size"], rc["line"]) == MPL[look] and rc["family"] == ["sans-serif"], rc
    # the picture really has the palette's first colour in it (its first line), and saves as a PNG
    from PIL import Image
    src = out.locator("img").get_attribute("src")
    im = Image.open(io.BytesIO(base64.b64decode(src.split(",", 1)[1]))).convert("RGB")
    want = tuple(int(PAL[0][i:i + 2], 16) for i in (1, 3, 5))
    near = sum(1 for px in im.resize((im.width // 2, im.height // 2), Image.NEAREST).getdata() if all(abs(a - b) <= 6 for a, b in zip(px, want)))
    assert near > 15, near
    assert out.locator("button", has_text="Save image").count() == 1


@pytest.mark.timeout(600)
def test_a_python_plots_text_is_not_under_the_journals_floor(pypage):
    _look(pypage, "paper", {"venue": "ieee", "col": "single"})   # text from 8 pt; Paper's own is 8 pt
    rc, _ = _run(pypage, PLOT)
    assert min(rc["size"], rc["tick"], rc["label"], rc["legend"]) >= 8, rc
    _look(pypage, "minimal", {"venue": "nature", "col": "single"})   # 5 pt: the look's own 10 pt stays
    rc, _ = _run(pypage, PLOT)
    assert rc["size"] == 10 and rc["tick"] == 10, rc
    _look(pypage, "minimal", None)


# ------------------------------------------------------------------ the Mac window: its no-select CSS, its canvas
DIAGRAM = LOOKS_CASES["flowchart-diagram"]
CHART = LOOKS_CASES["real-spectrum-two-series"]


def test_figures_still_select_copy_and_edit_under_the_mac_windows_no_select_css(browser, srv):
    init = "document.addEventListener('DOMContentLoaded', () => { const s = document.createElement('style'); s.id = 'pywebview-css'; s.textContent = %s; document.head.appendChild(s); });" % json.dumps(NO_SELECT)
    p = _open(browser, srv, init=init)
    try:
        assert p.evaluate("() => getComputedStyle(document.body).webkitUserSelect || getComputedStyle(document.body).userSelect") == "none"
        _look(p, "presentation")
        cap = dict(CHART, src=json.dumps({**json.loads(CHART["src"]), "caption": "Two splits of one spectrum agree."}))
        boxes = _draw(p, [DIAGRAM, EXPORT["mm-seq"], cap])
        us = "(n) => getComputedStyle(n).webkitUserSelect || getComputedStyle(n).userSelect"
        # the words of a diagram and of a Mermaid drawing, a caption and the check's list can be selected
        for i in (0, 1):
            t = boxes.nth(i).locator(".md-visual-fig svg text").first
            assert p.evaluate(us, t.element_handle()) == "text", i
            boxes.nth(i).scroll_into_view_if_needed()
            bb = t.bounding_box()
            # Drag inside the letters, a quarter to three quarters of the way along. A drag that ends at the very
            # edge of the text's box can end on the shape behind it (in Arial and fonts of its widths, so on Windows
            # and Linux, the last pixel of the box is not the text's), and Chromium then selects nothing, since that
            # shape may not be selected under this CSS.
            x0, x1, y = bb["x"] + bb["width"] * 0.25, bb["x"] + bb["width"] * 0.75, bb["y"] + bb["height"] / 2
            p.mouse.move(x0, y)
            p.mouse.down()
            p.mouse.move(x1, y, steps=6)
            p.mouse.up()
            picked = p.evaluate("() => String(getSelection())").strip()
            under = p.evaluate("(pts) => pts.map(([x, y]) => { const e = document.elementFromPoint(x, y); return e ? e.tagName : null; })", [[x0, y], [x1, y]])
            assert picked and picked in t.text_content(), (i, picked, t.text_content(), bb, under, p.viewport_size)
            p.evaluate("() => getSelection().removeAllRanges()")
        assert p.evaluate(us, boxes.nth(2).locator(".rb-figcap-t").element_handle()) == "text"
        assert boxes.nth(2).locator(".rb-figcap-t").text_content() == "Two splits of one spectrum agree."
        boxes.nth(1).locator(".rb-figcheck-chip").click()
        assert p.evaluate(us, boxes.nth(1).locator(".rb-figcheck-list").element_handle()) == "text"
        # the caption is edited (a text field under that CSS takes no typing in some WebKit versions unless it selects)
        box = boxes.nth(0)
        box.locator(".rb-figcap-btn").click()
        ta = box.locator(".rb-figcap textarea")
        ta.wait_for()
        assert p.evaluate(us, ta.element_handle()) == "text"
        p.keyboard.type("How the signal is normalised")
        p.keyboard.press("Enter")
        _wait(p, "[...document.querySelectorAll('#chat-log .rb-figcap-t')].some((x) => x.textContent === 'How the signal is normalised')")
        # Copy data puts the chart's rows on the clipboard
        p.evaluate("() => { window.__clip = null; const c = { writeText: async (t) => { window.__clip = t; } }; try { Object.defineProperty(navigator, 'clipboard', { value: c, configurable: true }); } catch { navigator.clipboard.writeText = c.writeText; } }")
        chart = p.locator("#chat-log .msg.assistant").last.locator(".md-visual-chart").first
        chart.scroll_into_view_if_needed()
        chart.locator(".rb-figmore-btn").click()
        chart.locator(".rb-figmore button", has_text="Copy data").click()
        _wait(p, "typeof window.__clip === 'string' && window.__clip.split('\\n').length > 3")
        # Edit figure: its fields take typing, and the figure is drawn again with the new word
        chart.locator(".fe-edit").click()
        field = p.locator(".fe-sheet .fe-words input").first
        field.wait_for(timeout=20_000)
        field.scroll_into_view_if_needed()
        was = field.input_value()
        field.click()
        p.keyboard.press("End")
        p.keyboard.type(" again")
        assert field.input_value() == was + " again"
        assert p.evaluate(us, field.element_handle()) == "text"
        assert not p.errors, p.errors
    finally:
        p.context.close()


def test_a_large_figure_is_saved_at_600_dpi_in_webkit_too(page):
    """A 2 x 2 figure at two columns and 600 DPI is more than 16 megapixels: a phone's canvas limit, which the Mac
    window's WebKit was held to as well (it was saved at about 530 DPI there)."""
    c = LOOKS_CASES["panels-2x2-one-legend"]
    spec = json.loads(c["src"])
    spec["rbStyle"] = {"look": "presentation"}
    png = base64.b64decode(page.evaluate(SAVE_PNG, [json.dumps(spec), {"venue": "agu", "col": "double"}]))
    w, h, dpi = _png(png)
    assert abs(w - 190 / 25.4 * 600) <= 1 and dpi == 600, (w, h, dpi)
    assert w * h > 16_000_000, (w, h)   # (else this figure does not test the limit)
    from PIL import Image
    Image.MAX_IMAGE_PIXELS = None
    im = Image.open(io.BytesIO(png)).convert("L").resize((300, round(300 * h / w)))
    px = list(im.getdata())
    assert sum(1 for v in px if v < 200) > 300, "the picture is drawn, not blank"
    # drawn to its far corner: the lower half has marks too
    assert sum(1 for v in px[len(px) // 2:] if v < 200) > 100
