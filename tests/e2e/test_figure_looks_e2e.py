"""Each Look is a design system the figures really show (static/figures.js CHART_LOOKS and SCI, static/looks.js), in
Chromium and WebKit, on a gallery of figures (tests/e2e/figure_looks_cases.json): the user's real figures from a chat
(a two-series spectrum with level markers, a log axis with a span and a line, a horizontal bar budget with a value
line, a diagram, a hand-written SVG) and a bar chart with error bars, a scatter with a fit, a heatmap, a two-panel
Vega-Lite figure written with hard-coded styling, and a flowchart with groups, each drawn in all four Looks:

- nothing overlaps, runs off the figure, is clipped or is too small to read (the checks of test_figure_layout_e2e);
- the Looks differ measurably, not only in hue: between every two Looks at least two of the type face, the title and
  label sizes, the line weights, the palette and the background differ by a clear margin;
- what the AI hard-coded (colours, a font, a background, a config) doesn't survive in any Look, while a colour the
  user set in the figure editor ("rbStyle") does;
- the editor's exports (SVG, PNG, PDF) hold what the screen shows: the same words, the same type face and colours,
  the same shape.

Run:  python -m pytest -q tests/e2e/test_figure_looks_e2e.py
"""
from __future__ import annotations

import base64
import io
import itertools
import json
import time
from pathlib import Path

import pytest

pytest.importorskip("playwright.sync_api")
from playwright.sync_api import sync_playwright  # noqa: E402

from rb_testserver import run_server  # noqa: E402
from test_figure_layout_e2e import CHECK  # noqa: E402

CASES = json.loads((Path(__file__).parent / "figure_looks_cases.json").read_text(encoding="utf-8"))
LOOKS = ["presentation", "paper", "minimal", "expressive"]
HARD = ["#ff00ff", "#00ffcc", "#ffaa00", "#0b1020", "Comic Sans"]  # what the two-panel case hard-codes

# What a drawn figure looks like, measured: the type (face and sizes), line weights, colours and background.
FEATURES = r"""(svg) => {
  const rgb = (c) => { const m = /rgba?\(([\d.]+),\s*([\d.]+),\s*([\d.]+)(?:,\s*([\d.]+))?/.exec(c || ''); return m && (m[4] === undefined || +m[4] > 0) ? [+m[1], +m[2], +m[3]] : null; };
  const hex = (a) => '#' + a.map((v) => Math.round(v).toString(16).padStart(2, '0')).join('');
  const texts = [...svg.querySelectorAll('text')].filter((t) => t.textContent.trim());
  const sizes = texts.map((t) => parseFloat(getComputedStyle(t).fontSize)).filter((x) => x > 0).sort((a, b) => a - b);
  const big = texts.slice().sort((a, b) => parseFloat(getComputedStyle(b).fontSize) - parseFloat(getComputedStyle(a).fontSize))[0];
  const fam = (t) => (t ? getComputedStyle(t).fontFamily.split(',')[0].replace(/["']/g, '').trim().toLowerCase() : '');
  const weights = texts.map((t) => parseInt(getComputedStyle(t).fontWeight, 10) || 400);
  const strokes = [], colours = new Set();
  for (const e of svg.querySelectorAll('path, line, rect, circle, polygon, polyline')) {
    // (an arrowhead nothing uses is not drawn, and a saved figure leaves it out)
    const mk = e.closest('marker');
    if (mk && !svg.querySelector(['start', 'mid', 'end'].map((k) => `[marker-${k}*="#${mk.id}"]`).join(','))) continue;
    const cs = getComputedStyle(e);
    if (cs.stroke && cs.stroke !== 'none' && parseFloat(cs.strokeWidth) > 0 && rgb(cs.stroke)) strokes.push(parseFloat(cs.strokeWidth));
    for (const c of [cs.fill, cs.stroke]) { const a = rgb(c); if (a && Math.max(...a) - Math.min(...a) > 24) colours.add(hex(a)); }
  }
  const r = svg.getBoundingClientRect();
  let bg = 'none';
  for (const e of svg.querySelectorAll('rect, path')) {
    const b = e.getBoundingClientRect();
    if (b.width >= r.width - 2 && b.height >= r.height - 2) { const a = rgb(getComputedStyle(e).fill); if (a) bg = hex(a); break; }
  }
  return { face: fam(big || texts[0]), labelFace: fam(texts[Math.floor(texts.length / 2)]), maxSize: sizes[sizes.length - 1] || 0,
    medSize: sizes[Math.floor(sizes.length / 2)] || 0, maxWeight: Math.max(400, ...weights), maxStroke: Math.max(0, ...strokes),
    colours: [...colours].sort(), bg, w: r.width, h: r.height, words: texts.map((t) => t.textContent.trim()).join(' ') };
}"""


def _differences(a, b):
    """The ways two drawings of one figure differ clearly (not by a hair)."""
    out = []
    if a["face"] != b["face"] or a["labelFace"] != b["labelFace"]:
        out.append("type face")
    if abs(a["maxSize"] - b["maxSize"]) >= 2:
        out.append("title size")
    if abs(a["medSize"] - b["medSize"]) >= 1:
        out.append("label size")
    if abs(a["maxWeight"] - b["maxWeight"]) >= 200:
        out.append("weight")
    lo, hi = sorted([a["maxStroke"], b["maxStroke"]])
    if hi > 0 and (lo == 0 or hi / lo >= 1.3):
        out.append("line weight")
    ca, cb = set(a["colours"]), set(b["colours"])
    if (ca or cb) and len(ca & cb) / max(1, len(ca | cb)) < 0.5:
        out.append("palette")
    if a["bg"] != b["bg"]:
        out.append("background")
    if abs(a["w"] - b["w"]) / max(a["w"], b["w"], 1) > 0.25:
        out.append("size")
    return out


@pytest.fixture(scope="module")
def srv(tmp_path_factory):
    vault = tmp_path_factory.mktemp("figlooks") / "vault"
    with run_server(vault, env={"RB_WATCH": "0", "RB_CITES_ON_IMPORT": "0"}) as s:
        yield s


def _wait(page, expr, timeout=40_000):
    end = time.monotonic() + timeout / 1000
    while not page.evaluate(f"() => !!({expr})"):
        if time.monotonic() > end:
            raise AssertionError(f"timed out waiting for: {expr}")
        page.wait_for_timeout(150)


@pytest.fixture(scope="module", params=["chromium", "webkit"])
def page(request, srv):
    with sync_playwright() as pw:
        try:
            b = getattr(pw, request.param).launch()
        except Exception as e:  # noqa: BLE001
            pytest.skip(f"no {request.param} for Playwright: {str(e).splitlines()[0]}")
        ctx = b.new_context(viewport={"width": 1400, "height": 1000}, service_workers="block", bypass_csp=True)
        ctx.route("**/api/blocks/repair", lambda r: r.fulfill(json={"src": ""}))
        ctx.route("**/api/blocks/polish", lambda r: r.fulfill(status=409, json={"detail": "off"}))
        p = ctx.new_page()
        p.errors = []
        p.on("pageerror", lambda e: p.errors.append(str(e)))
        p.goto(srv.base + "/")
        _wait(p, "window.__rb && window.__rb.S && window.RBBlocks && window.RBBlocks.get('chart') && window.RBLooks && window.RBFigEdit")
        p.drawn = {}
        yield p
        assert not p.errors, p.errors
        b.close()


def _draw(page, look, cases=CASES, width=620):
    """The cases drawn in the chat in this look: a list of (problems, features) per case."""
    key = (look, tuple(c["id"] for c in cases), width)
    if key in page.drawn:
        return page.drawn[key]
    page.evaluate("(l) => window.RBLooks.setDefault(l)", look)
    _wait(page, f"window.RBLooks.current() === '{look}'")
    md = "\n\n".join(f"Figure {i + 1}\n\n```{c['lang']}\n{c['src']}\n```" for i, c in enumerate(cases)) + "\n\nEnd."
    page.evaluate("""([md, w]) => { document.documentElement.style.setProperty('--chat-w', w + 'px');
      const rb = window.__rb; rb.S.chat = [{ role: 'user', content: 'Figures' }, { role: 'assistant', content: md }];
      if (document.querySelector('#chat').hidden) rb.openChat(); rb.renderChat(); }""", [md, width])
    last = "[...document.querySelectorAll('#chat-log .msg.assistant')].pop()"
    _wait(page, f"{last} && {last}.querySelectorAll('.md-visual').length === {len(cases)} && !{last}.querySelector('.md-visual-wait, .md-visual-pending')")
    page.wait_for_timeout(400)
    root = page.locator("#chat-log .msg.assistant").last.element_handle()
    problems = page.evaluate(CHECK, root)
    feats = page.evaluate(f"""(root) => [...root.querySelectorAll('.md-visual')].map((box) => {{
      const svg = box.querySelector('.md-visual-fig svg'); return svg ? ({FEATURES})(svg) : null; }})""", root)
    out = list(zip(problems, feats))
    page.drawn[key] = out
    return out


@pytest.mark.parametrize("look", LOOKS)
def test_no_overlaps_clipping_or_unreadable_text_in_any_look(page, look):
    bad = {c["id"]: p[:6] for c, (p, _) in zip(CASES, _draw(page, look)) if p}
    assert not bad, json.dumps(bad, indent=1, ensure_ascii=False)


def test_the_looks_differ_measurably_not_only_in_hue(page):
    feats = {look: [f for _, f in _draw(page, look)] for look in LOOKS}
    weak = {}
    for i, c in enumerate(CASES):
        if c["lang"] == "svg":
            continue  # a hand-written SVG keeps its own drawing (only its type follows the look)
        for a, b in itertools.combinations(LOOKS, 2):
            d = _differences(feats[a][i], feats[b][i])
            if len(d) < 2:
                weak[f"{c['id']}: {a} vs {b}"] = d
    assert not weak, json.dumps(weak, indent=1)
    # and in the direction each look means: Paper's type smaller than Presentation's, Presentation's key line heavier
    # than Paper's and Minimal's, Expressive's title the heaviest
    for i, c in enumerate(CASES):
        if c["lang"] != "chart":
            continue
        p, pa, mi, ex = (feats[k][i] for k in LOOKS)
        assert pa["medSize"] < p["medSize"] and pa["maxSize"] < p["maxSize"], (c["id"], pa, p)
        if c["id"] in ("real-spectrum-two-series", "real-log-axis-annotated", "multipanel-vegalite"):  # the line charts
            assert p["maxStroke"] > pa["maxStroke"] and p["maxStroke"] > mi["maxStroke"], (c["id"], p["maxStroke"], pa["maxStroke"], mi["maxStroke"])
        assert ex["maxWeight"] >= 800 and pa["maxWeight"] <= 700, (c["id"], ex["maxWeight"], pa["maxWeight"])


def test_a_diagram_for_a_talk_is_in_colour(page):
    """The owner, 2026-12-15: "the visuals like figures and slides have gotten very visually unappealing ... They
    used to be very good". From 2.7.0 a diagram in Presentation (the default) was drawn as Paper's is: white boxes
    with a black outline and grey bands for its groups. A talk's diagram has tinted cards and a colour for each
    group; Paper and Minimal stay without colour."""
    case = next(c for c in CASES if c["id"] == "flowchart-diagram")
    fills = """() => { const svg = [...document.querySelectorAll('#chat-log .msg.assistant')].pop().querySelector('.md-visual-fig svg');
      const hues = new Set(); let tinted = 0, boxes = 0;
      for (const e of svg.querySelectorAll('[data-node]')) {
        const m = /rgba?\\(([\\d.]+),\\s*([\\d.]+),\\s*([\\d.]+)/.exec(getComputedStyle(e).fill || ''); if (!m) continue;
        boxes++;
        const [r, g, b] = [+m[1], +m[2], +m[3]];
        if (Math.max(r, g, b) - Math.min(r, g, b) > 8) { tinted++; hues.add(r > b ? 'warm' : 'cool'); }
      }
      return { boxes, tinted, hues: [...hues].sort() }; }"""
    _draw(page, "presentation", [case])
    got = page.evaluate(fills)
    assert got["boxes"] >= 4 and got["tinted"] >= got["boxes"] - 1, got   # cards are tinted, not white
    assert got["hues"] == ["cool", "warm"], got                           # and its two groups differ in colour
    for look in ("paper", "minimal"):
        _draw(page, look, [case])
        got = page.evaluate(fills)
        assert got["boxes"] >= 4 and got["tinted"] <= 1, (look, got)      # (at most the one emphasised step)


def test_the_ais_hard_coded_styling_never_survives_a_look(page):
    case = next(c for c in CASES if c["id"] == "multipanel-vegalite")
    for look in LOOKS:
        _draw(page, look, [case])
        svg = page.evaluate("[...document.querySelectorAll('#chat-log .msg.assistant')].pop().querySelector('.md-visual-fig svg').outerHTML")
        found = [h for h in HARD if h.lower() in svg.lower()]
        assert not found, (look, found)
    # a colour the user chose in the figure editor is kept, in every look
    mine = json.loads(case["src"])
    mine["rbStyle"] = {"colors": {"*": "#FF00FF"}}
    for look in LOOKS:
        _draw(page, look, [{**case, "id": "mine", "src": json.dumps(mine)}])
        svg = page.evaluate("[...document.querySelectorAll('#chat-log .msg.assistant')].pop().querySelector('.md-visual-fig svg').outerHTML")
        assert "#ff00ff" in svg.lower(), look


def _export(page, lang, src, kind, look):
    """The editor's export of the block in a look, at its natural size: bytes."""
    spec = json.loads(src)
    spec["rbStyle"] = {"look": look}
    page.evaluate("""() => { window.__saved = []; window.RBBlocks.saveFile = async (name, mime, data) => {
      const buf = typeof data === 'string' ? new TextEncoder().encode(data) : new Uint8Array(await data.arrayBuffer());
      let bin = ''; for (let i = 0; i < buf.length; i += 0x8000) bin += String.fromCharCode.apply(null, buf.subarray(i, i + 0x8000));
      window.__saved.push({ name, b64: btoa(bin) }); return true; }; }""")
    page.evaluate("""async ([lang, src, kind]) => {
      const fe = await window.RBFigEdit.open(lang, src, { title: 't', onSave: () => {} });
      await fe.wait(); await fe.exportAs(kind); fe.close(true); }""", [lang, json.dumps(spec, ensure_ascii=False), kind])
    (s,) = page.evaluate("window.__saved")
    return base64.b64decode(s["b64"])


@pytest.mark.parametrize("look", LOOKS)
def test_exports_hold_what_the_screen_shows(page, look):
    pytest.importorskip("reportlab")
    from PIL import Image
    from pypdf import PdfReader
    cases = [c for c in CASES if c["id"] in ("real-spectrum-two-series", "bar-error-bars", "real-normalisation-chain")]
    shown = [f for _, f in _draw(page, look, cases)]
    far = {}
    for c, scr in zip(cases, shown):
        svg = _export(page, c["lang"], c["src"], "svg", look).decode("utf-8")
        exp = page.evaluate(f"""(svg) => {{ const d = document.createElement('div'); d.style.cssText = 'position:absolute;left:-9999px;top:0';
          d.innerHTML = svg; document.body.append(d); const f = ({FEATURES})(d.querySelector('svg')); d.remove(); return f; }}""", svg)
        norm = lambda s: "".join(s.split())  # noqa: E731  (words wrap at another width)
        if norm(exp["words"]) != norm(scr["words"]):
            far[c["id"] + " words"] = [scr["words"][:120], exp["words"][:120]]
        if exp["face"] != scr["face"]:
            far[c["id"] + " face"] = [scr["face"], exp["face"]]
        if set(scr["colours"]) - set(exp["colours"]):
            far[c["id"] + " colours"] = sorted(set(scr["colours"]) - set(exp["colours"]))
        if c["lang"] == "chart" and abs(exp["medSize"] - scr["medSize"]) > 0.6:
            far[c["id"] + " type size"] = [scr["medSize"], exp["medSize"]]
        aspect = exp["w"] / exp["h"]
        png = Image.open(io.BytesIO(_export(page, c["lang"], c["src"], "png", look)))
        if abs(png.width / png.height - aspect) / aspect > 0.03:
            far[c["id"] + " png shape"] = [round(aspect, 3), round(png.width / png.height, 3)]
        pdf = PdfReader(io.BytesIO(_export(page, c["lang"], c["src"], "pdf", look))).pages[0]
        pa = float(pdf.mediabox.width) / float(pdf.mediabox.height)
        if abs(pa - aspect) / aspect > 0.03:
            far[c["id"] + " pdf shape"] = [round(aspect, 3), round(pa, 3)]
        text = "".join(pdf.extract_text().split())
        missing = [w for w in scr["words"].split() if len(w) > 3 and w not in text][:5]
        if missing:
            far[c["id"] + " pdf words"] = missing
    assert not far, json.dumps(far, indent=1, ensure_ascii=False)
