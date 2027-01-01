"""Edit figure (static/figedit.js): every ```chart, ```diagram, ```mermaid and ```svg figure, from any AI, can be made
ready for a paper or a talk: a journal's column width or a slide, fonts and sizes in points, colours (palettes for
colour blindness and greyscale, each series' own colour, the background and its transparency), the words in it, line
widths, markers, dashes, grid, axis lines, legend, and a diagram's direction, spacing and edges. Undo, Redo and Reset;
the style is kept in the block (so it's saved with the answer and survives Polish); SVG at its physical size, PNG
with its DPI written in, PDF and Copy as image. In Chromium (the Windows window's engine) and WebKit (the Mac
window's), under the app's real Content-Security-Policy."""
from __future__ import annotations

import base64
import io
import json
import re
import urllib.request
import zlib

import pytest

from rb_testserver import run_server

try:
    from playwright.sync_api import expect, sync_playwright
except ImportError:  # pragma: no cover
    pytest.skip("playwright is not installed", allow_module_level=True)

CHART = {"kind": "line", "title": "Thrust vs power",
         "data": [{"P": p, "T": round(t * k, 1), "gas": g} for g, k in (("Xenon", 1.0), ("Krypton", 0.8), ("Argon", 0.62))
                  for p, t in ((1, 52), (2, 98), (3, 141), (4, 180))],
         "x": {"field": "P", "title": "Power (kW)"}, "y": {"field": "T", "title": "Thrust (mN)"}, "series": "gas"}
DIAGRAM = {"title": "Fit loop", "direction": "right", "groups": [{"id": "lab", "label": "In the lab"}],
           "nodes": [{"id": "d", "label": "Raw spectra", "shape": "data", "group": "lab"},
                     {"id": "c", "label": "Calibrate", "group": "lab"}, {"id": "f", "label": "Fit the model"},
                     {"id": "ok", "label": "Residuals small?", "shape": "diamond"}, {"id": "r", "label": "Rates", "shape": "round"}],
           "edges": [{"from": "d", "to": "c"}, {"from": "c", "to": "f"}, {"from": "f", "to": "ok"},
                     {"from": "ok", "to": "f", "label": "no", "style": "dashed"}, {"from": "ok", "to": "r", "label": "yes"}]}
SEQUENCE = "sequenceDiagram\n  Alice->>Bob: Hello\n  Bob-->>Alice: Hi back"
FLOW = "flowchart LR\n  A[Measure] --> B[Fit]\n  B --> C[Report]"
SVG = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 200 100" width="200" height="100">'
       '<circle cx="50" cy="50" r="30" fill="#3E6FA8"/><text x="100" y="55" font-size="14">Plasma</text></svg>')

WATCH = """
window.__csp = [];
document.addEventListener('securitypolicyviolation', (e) => {
  window.__csp.push(e.violatedDirective + ' ' + (e.blockedURI || '') + ' ' + (e.sourceFile || '') + ':' + e.lineNumber);
});
"""


def fence(lang: str, body) -> str:
    return f"```{lang}\n{body if isinstance(body, str) else json.dumps(body, indent=1)}\n```"


def ask_for(md: str) -> str:
    return "Draw it FAKE-ANSWER:" + base64.urlsafe_b64encode(md.encode()).decode()


def _req(base, path, body=None, method="GET"):
    req = urllib.request.Request(base + path, method=method, data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.load(r)


@pytest.fixture(scope="module")
def srv(tmp_path_factory):
    vault = tmp_path_factory.mktemp("figedit") / "vault"
    with run_server(vault, env={"RB_WATCH": "0", "RB_CITES_ON_IMPORT": "0", "RB_FAKE_STREAM_DELAY": "0.02"}) as s:
        _req(s.base, "/api/notes", {"type": "note", "title": "Hall thrusters", "body": "Breathing mode."}, "POST")
        yield s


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


@pytest.fixture()
def page_in(engine, srv):
    ctx = engine.new_context(viewport={"width": 1400, "height": 950}, accept_downloads=True)
    ctx.set_default_timeout(30_000)
    outside = []
    ctx.route("**/*", lambda r: r.continue_() if r.request.url.startswith((srv.base, "data:", "blob:"))
              else (outside.append(r.request.url), r.abort()))
    ctx.add_init_script(WATCH)
    pages = []

    def make(path="/"):
        p = ctx.new_page()
        p.problems = []
        p.on("pageerror", lambda e: p.problems.append(f"page error: {e}"))
        p.on("console", lambda m: p.problems.append(f"console {m.type}: {m.text}") if m.type == "error" else None)
        p.goto(srv.base + path)
        p.wait_for_function("window.RBFigEdit && window.RBBlocks && window.RBBlocks.get('chart') && window.__rb && window.__rb.S")
        p.engine = engine.name
        p.ctx = ctx
        pages.append(p)
        return p
    yield make
    try:
        for p in pages:
            assert not p.problems, p.problems
            assert p.evaluate("window.__csp") == [], p.evaluate("window.__csp")
        assert not outside, f"the page tried to reach the network: {outside}"
    finally:
        ctx.close()


def _ask(p, md):
    p.evaluate("localStorage.setItem('rb.chatMode', JSON.stringify('quick'))")
    p.click("#btn-chat")
    p.fill("#chat-input", ask_for(md))
    p.click("#btn-chat-send")
    p.wait_for_function("() => !window.__rb.S.chatBusy", timeout=30_000)
    return p.locator("#chat .msg.assistant").last


def _content(p):
    return p.evaluate("window.__rb.S.chat.filter((m) => m.role === 'assistant').pop().content")


def _open(box):
    expect(box.locator(".md-visual-fig svg, .md-visual-fig img").first).to_be_visible()
    box.locator(".fe-edit").click()
    sheet = box.page.locator(".fe-sheet")
    expect(sheet).to_be_visible()
    expect(sheet.locator(".fe-paper > svg, .fe-paper > img")).to_have_count(1)
    return sheet


def _row(sheet, label):
    return sheet.locator(f'.fe-panel label.fe-row:has(> span:text-is("{label}"))')


def _preview(p):
    """The preview's SVG once the latest change is drawn."""
    p.evaluate("async () => { const s = document.querySelector('.fe-sheet'); await new Promise((r) => setTimeout(r, 160)); }")
    p.wait_for_function("() => { const s = document.querySelector('.fe-paper > svg, .fe-paper > img'); return !!s; }")
    return p.evaluate("(() => { const s = document.querySelector('.fe-paper > svg'); return s ? s.outerHTML : decodeURIComponent(document.querySelector('.fe-paper > img').src.split(',')[1]); })()")


def _settled(p, cond_js):
    p.wait_for_function(f"() => {{ const s = document.querySelector('.fe-paper > svg'); const html = s ? s.outerHTML : ''; return ({cond_js}); }}", timeout=40_000)


def _png_dpi(png: bytes):
    """(width, height, pixels per metre from the pHYs chunk or None)"""
    assert png[:8] == b"\x89PNG\r\n\x1a\n"
    w, hgt = int.from_bytes(png[16:20], "big"), int.from_bytes(png[20:24], "big")
    i, ppm = 8, None
    while i < len(png):
        n = int.from_bytes(png[i:i + 4], "big")
        typ = png[i + 4:i + 8]
        if typ == b"pHYs":
            ppm = int.from_bytes(png[i + 8:i + 12], "big")
            body = png[i + 4:i + 8 + n]
            assert int.from_bytes(png[i + 8 + n:i + 12 + n], "big") == zlib.crc32(body) & 0xFFFFFFFF
        i += 12 + n
    return w, hgt, ppm


def test_a_chart_made_ready_for_a_paper(page_in, srv):
    _req(srv.base, "/api/chats/library", {"messages": []}, "PUT")
    p = page_in()
    answer = _ask(p, f"The results:\n\n{fence('chart', CHART)}\n\nDone.")
    box = answer.locator(".md-visual-chart")
    expect(box.locator(".md-visual-fig svg")).to_have_count(1)
    sheet = _open(box)
    # the figure on paper, its size and smallest text said
    expect(sheet.locator(".fe-info")).to_contain_text("Smallest text")
    # one column of Nature: 89 mm wide, its type set for print
    _row(sheet, "Size").locator("select").select_option("nat1")
    expect(sheet.locator(".fe-info")).to_contain_text("89 mm")
    expect(_row(sheet, "Labels (pt)").locator("input")).to_have_value("7")
    # the paper is the print size exactly (not rounded to whole pixels: 89 mm at 600 DPI is 2102 px, not 2100)
    assert abs(p.evaluate("parseFloat(document.querySelector('.fe-paper').style.width)") - 89 * 96 / 25.4) < 0.01
    # a palette for colour blindness, a word changed, the title left to the caption
    _row(sheet, "Palette").locator("select").select_option("okabe")
    _settled(p, "/#0072B2/i.test(html)")
    word = sheet.locator('.fe-words label:has(small:text-is("Xenon")) input')
    word.fill("Xe")
    word.dispatch_event("change")
    _settled(p, "html.includes('>Xe<') && !html.includes('>Xenon<')")
    sheet.get_by_text("Hide the title").click()
    _settled(p, "!html.includes('Thrust vs power')")
    # greyscale: each series has its own dash from the start, so it reads in black and white; turned off, it doesn't
    _settled(p, "/stroke-dasharray=\"[1-9]/.test(html)")
    expect(sheet.locator(".fe-info")).to_contain_text("black and white")
    sheet.locator(".fe-panel summary", has_text="Lines and marks").click()
    sheet.get_by_text("Dashes for each series").click()
    _settled(p, "!/stroke-dasharray=\"[1-9]/.test(html)")
    # undo and redo, a step at a time
    sheet.get_by_role("button", name="Undo").click()
    _settled(p, "/stroke-dasharray=\"[1-9]/.test(html)")
    sheet.get_by_role("button", name="Redo").click()
    _settled(p, "!/stroke-dasharray=\"[1-9]/.test(html)")
    # exports: SVG at its physical size, PNG with its DPI written in, PDF the size of the figure
    with p.expect_download() as dl:
        sheet.get_by_role("button", name="SVG (vector)").click()
    svg = open(dl.value.path(), encoding="utf-8").read()
    assert dl.value.suggested_filename.endswith(".svg")
    assert re.search(r'<svg[^>]*\swidth="89mm"', svg) and "viewBox" in svg and ">Xe<" in svg and "0072B2" in svg.upper()
    with p.expect_download() as dl:
        sheet.get_by_role("button", name="PNG").click()
    w, hgt, ppm = _png_dpi(open(dl.value.path(), "rb").read())
    assert ppm == round(600 / 0.0254)  # 600 DPI
    assert abs(w - 89 / 25.4 * 600) <= 3, w
    with p.expect_download() as dl:
        sheet.get_by_role("button", name="PDF").click()
    pdf = open(dl.value.path(), "rb").read()
    assert pdf.startswith(b"%PDF-1.") and pdf.rstrip().endswith(b"%%EOF")
    box_w = float(re.search(rb"/MediaBox \[\s*0 0 ([\d.]+) ", pdf).group(1))
    assert abs(box_w - 89 / 25.4 * 72) < 1.5, box_w  # 252 pt: one column
    # vector (app/figpdf.py): the words are text in embedded fonts, and no picture of the figure
    from pypdf import PdfReader
    page = PdfReader(io.BytesIO(pdf)).pages[0]
    res = page["/Resources"]
    assert not [x for x in (res.get("/XObject") or {}).values() if x.get_object().get("/Subtype") == "/Image"]
    assert all("/FontFile2" in f.get_object()["/FontDescriptor"].get_object() for f in res["/Font"].values())
    assert "Xe" in page.extract_text()
    # kept in the answer: in the block, drawn in the chat, and after a reload
    sheet.get_by_role("button", name="Save").click()
    expect(p.locator(".fe-sheet")).to_have_count(0)
    content = _content(p)
    block = re.search(r"```chart\n(.*?)\n```", content, re.S).group(1)
    style = json.loads(block)["rbStyle"]
    assert style["palette"] == "okabe" and style["text"] == {"Xenon": "Xe"} and style["hideTitle"] is True
    assert style["size"]["preset"] == "nat1" and style["dashes"] is False
    assert json.loads(block)["data"] == CHART["data"]  # the AI's data as it was
    chart = answer.locator(".md-visual-chart .md-visual-fig svg")
    expect(chart).to_have_count(1)
    expect(answer.locator(".md-visual-chart .md-visual-fig")).to_contain_text("Xe")
    assert "Thrust vs power" not in answer.locator(".md-visual-chart .md-visual-fig").inner_text()
    # the chat is saved a moment after the edit (debounced): wait for it rather than read it at once
    import time as _t
    for _ in range(50):
        saved = _req(srv.base, "/api/chats/library")
        if any("rbStyle" in (m.get("content") or "") for m in saved["messages"]):
            break
        _t.sleep(0.2)
    assert any("rbStyle" in (m.get("content") or "") for m in saved["messages"])
    p.reload()
    p.wait_for_function("window.__rb && window.__rb.S && window.RBFigEdit")
    # WebKit reports a request the reload cut short as an error: not this feature's
    p.problems[:] = [x for x in p.problems if "access control checks" not in x]
    p.click("#btn-chat")
    again = p.locator("#chat .msg.assistant").last.locator(".md-visual-chart")
    expect(again.locator(".md-visual-fig svg")).to_have_count(1)
    expect(again.locator(".md-visual-fig")).to_contain_text("Xe")
    # opened again, it shows what was kept; Reset goes back to what the AI wrote
    sheet = _open(again)
    expect(_row(sheet, "Size").locator("select")).to_have_value("nat1")
    sheet.get_by_role("button", name="Reset").click()
    _settled(p, "html.includes('Thrust vs power') && html.includes('>Xenon<')")
    sheet.get_by_role("button", name="Save").click()
    expect(p.locator(".fe-sheet")).to_have_count(0)
    assert "rbStyle" not in _content(p)


def test_a_diagram_restyled(page_in, srv):
    _req(srv.base, "/api/chats/library", {"messages": []}, "PUT")
    p = page_in()
    answer = _ask(p, f"The method:\n\n{fence('diagram', DIAGRAM)}\n\nDone.")
    box = answer.locator(".md-visual-diagram")
    expect(box.locator(".md-visual-fig svg")).to_have_count(1)
    sheet = _open(box)
    _row(sheet, "Font").locator("select").select_option("times")
    _settled(p, "html.includes('Times New Roman')")
    sheet.locator(".fe-panel summary", has_text="Layout").click()
    _row(sheet, "Direction").locator("select").select_option("down")
    _row(sheet, "Boxes").locator("select").select_option("solid")
    sheet.get_by_text("Flat (no shadows)").click()
    _settled(p, "!html.includes('url(#rb-shadow)') && html.includes('fill=\"#FFFFFF\"')")
    # the group's own colour
    sw = sheet.locator('.fe-swatches label.fe-row:has(> span:text-is("In the lab")) input[type=text]')
    sw.fill("#AA3377")
    sw.dispatch_event("change")
    _settled(p, "/AA3377/i.test(html)")
    # a word: the node's label
    word = sheet.locator('.fe-words label:has(small:text-is("Calibrate")) input')
    word.fill("Calibrate (Ar lines)")
    word.dispatch_event("change")
    _settled(p, "html.includes('Calibrate (Ar lines)')")
    # laid out top to bottom: Raw spectra above Rates
    ys = p.evaluate("""() => { const t = [...document.querySelectorAll('.fe-paper svg text')];
      const y = (s) => t.find((e) => e.textContent === s).getBoundingClientRect().y; return [y('Raw spectra'), y('Rates')]; }""")
    assert ys[0] < ys[1]
    sheet.get_by_role("button", name="Save").click()
    expect(p.locator(".fe-sheet")).to_have_count(0)
    d = json.loads(re.search(r"```diagram\n(.*?)\n```", _content(p), re.S).group(1))
    assert d["rbStyle"]["font"] == "times" and d["rbStyle"]["direction"] == "down" and d["rbStyle"]["colors"] == {"In the lab": "#AA3377"}
    assert d["nodes"] == DIAGRAM["nodes"]
    fig = answer.locator(".md-visual-diagram .md-visual-fig")
    expect(fig).to_contain_text("Calibrate (Ar lines)")
    assert "Times New Roman" in fig.inner_html()


def test_mermaid_and_svg_figures(page_in, srv):
    _req(srv.base, "/api/chats/library", {"messages": []}, "PUT")
    p = page_in()
    answer = _ask(p, f"Seq:\n\n{fence('mermaid', SEQUENCE)}\n\nFlow:\n\n{fence('mermaid', FLOW)}\n\nArt:\n\n{fence('svg', SVG)}\n\nEnd.")
    expect(answer.locator(".md-visual .md-visual-fig svg, .md-visual .md-visual-fig img")).to_have_count(3)
    # a sequence diagram (mermaid's own drawing): a background colour and a font
    seq = answer.locator(".md-visual-mermaid").filter(has_text="Alice").first
    sheet = _open(seq)
    _row(sheet, "Background").locator("select").select_option("custom")
    col = _row(sheet, "Colour").first.locator("input[type=text]")
    col.fill("#FFF8E7")
    col.dispatch_event("change")
    _settled(p, "/data-rb-bg/.test(html) && /FFF8E7/i.test(html)")
    sheet.get_by_role("button", name="Save").click()
    expect(p.locator(".fe-sheet")).to_have_count(0)
    content = _content(p)
    assert re.search(r"Bob-->>Alice: Hi back\n%% rbStyle \{.*\"bg\":\"#FFF8E7\".*\}\n```", content), content
    expect(answer.locator(".md-visual-mermaid svg [data-rb-bg]")).to_have_count(1)
    # a flowchart the app draws itself: edited as it's shown, kept in the mermaid block
    # (the box of the diagram: the sequence diagram's check says "measured" too)
    flow = answer.locator(".md-visual-diagram.md-visual-mermaid").filter(has_text="Measure").first
    sheet = _open(flow)
    word = sheet.locator('.fe-words label:has(small:text-is("Report")) input')
    word.fill("Paper")
    word.dispatch_event("change")
    _settled(p, "html.includes('>Paper<')")
    sheet.get_by_role("button", name="Save").click()
    expect(p.locator(".fe-sheet")).to_have_count(0)
    content = _content(p)
    assert re.search(r"```mermaid\nflowchart LR\n.*B --> C\[Report\]\n%% rbStyle \{\"text\":\{\"Report\":\"Paper\"\}\}\n```", content, re.S), content
    expect(answer.locator(".md-visual-diagram.md-visual-mermaid").filter(has_text="Measure").first.locator(".md-visual-fig")).to_contain_text("Paper")
    # an SVG figure (drawn as a picture, never run): a word changed
    art = answer.locator(".md-visual-svg")
    sheet = _open(art)
    word = sheet.locator('.fe-words label:has(small:text-is("Plasma")) input')
    word.fill("Ion beam")
    word.dispatch_event("change")
    p.wait_for_function("() => decodeURIComponent(document.querySelector('.fe-paper > img').src).includes('Ion beam')")
    sheet.get_by_role("button", name="Save").click()
    expect(p.locator(".fe-sheet")).to_have_count(0)
    assert re.search(r'<!-- rbStyle \{"text":\{"Plasma":"Ion beam"\}\} -->\n</svg>', _content(p))
    shown = answer.locator(".md-visual-svg .md-visual-fig img").get_attribute("src")
    assert "Ion%20beam" in shown and "rbStyle" not in shown


def test_the_style_in_a_block_survives_polish_and_rewrites(page_in, srv):
    """The style is data in the block: read back, kept by Polish (which may drop it), and junk an AI wrote is ignored."""
    _req(srv.base, "/api/chats/library", {"messages": []}, "PUT")
    p = page_in()
    r = p.evaluate("""() => {
      const F = window.RBFigEdit;
      const chart = JSON.stringify({kind: 'bar', data: [{a: 'x', b: 1}], x: 'a', y: 'b'}, null, 2);
      const st = {palette: 'okabe', size: {preset: 'nat1', w: 89, unit: 'mm'}, text: {x: 'X ray'}};
      const c2 = F.withStyle('chart', chart, st);
      const m2 = F.withStyle('mermaid', 'graph TD\\n A-->B', st);
      const s2 = F.withStyle('svg', '<svg xmlns="http://www.w3.org/2000/svg"><text>x--y</text></svg>', {text: {'x--y': 'a--b'}});
      return {
        chart: F.styleIn(c2, 'chart'), back: F.withStyle('chart', c2, null) === chart,
        mermaid: F.styleIn(m2, 'mermaid'), mermaidBare: F.bare(m2, 'mermaid'),
        svg: F.styleIn(s2, 'svg'), svgOk: !s2.replace(/<!--[\\s\\S]*?-->/, '').includes('rbStyle') && !/<!--[^]*?--[^>][^]*?-->/.test(s2.replace(/<!-- rbStyle [^]*? -->/, '')),
        carried: F.styleIn(F.carry('chart', 'chart', c2, chart), 'chart'),
        junk: F.sane({palette: 'nope', font: '<script>', bg: 'red; x', size: {w: 'big'}, labelPt: 999, colors: {a: 'javascript:1', b: '#123456'}}),
        remap: F.restyleVL({data: {values: [{x: 'x', g: 'x'}]}, mark: 'bar', encoding: {x: {field: 'x', type: 'nominal'}, color: {field: 'g', type: 'nominal'}}}, {text: {x: 'X ray'}}, {cat: ['#000']}),
      };
    }""")
    assert r["chart"]["palette"] == "okabe" and r["chart"]["size"]["w"] == 89 and r["back"]
    assert r["mermaid"]["text"] == {"x": "X ray"} and r["mermaidBare"] == "graph TD\n A-->B"
    assert r["svg"]["text"] == {"x--y": "a--b"}
    assert r["carried"]["palette"] == "okabe"
    assert r["junk"] == {"labelPt": 48, "colors": {"b": "#123456"}}
    # a word is changed where it's shown (the data, the axis title made from the field), never in field names
    enc = r["remap"]["encoding"]
    assert r["remap"]["data"]["values"] == [{"x": "X ray", "g": "X ray"}] and enc["x"]["field"] == "x" and enc["x"]["title"] == "X ray"
    # Polish: the AI's better block comes back without the style; the style stays on it
    styled = dict(CHART, rbStyle={"palette": "tolb", "lineW": 3})
    # the AI's polished block (mocked in the page: WebKit doesn't hand Playwright this POST, with a picture in it)
    p.evaluate("""(out) => { const f = window.fetch; window.fetch = (u, o) => (String(u).includes('/api/blocks/polish') && o && o.method === 'POST'
      ? Promise.resolve(new Response(JSON.stringify({src: out, lang: 'chart'}), {status: 200, headers: {'Content-Type': 'application/json'}})) : f(u, o)); }""",
               json.dumps(dict(CHART, title="Thrust rises with power")))
    answer = _ask(p, f"Here:\n\n{fence('chart', styled)}\n\nEnd.")
    box = answer.locator(".md-visual-chart")
    expect(box.locator(".md-visual-fig svg")).to_have_count(1)
    ok = p.evaluate("(async () => window.RBHarness.polish(document.querySelector('#chat .msg.assistant:last-child .md-visual-chart')))()")
    assert ok is True, p.evaluate("[...document.querySelectorAll('.toast')].map((t) => t.textContent)")
    content = _content(p)
    block = json.loads(re.search(r"```chart\n(.*?)\n```", content, re.S).group(1))
    assert block["title"] == "Thrust rises with power" and block["rbStyle"] == {"palette": "tolb", "lineW": 3}
    expect(p.locator("#chat .msg.assistant").last.locator(".md-visual-chart .md-visual-fig")).to_contain_text("Thrust rises with power")


def test_copy_as_image_and_slide_size(page_in, srv):
    _req(srv.base, "/api/chats/library", {"messages": []}, "PUT")
    p = page_in()
    if p.engine == "chromium":
        p.ctx.grant_permissions(["clipboard-read", "clipboard-write"], origin=srv.base)
    answer = _ask(p, f"The results:\n\n{fence('chart', CHART)}\n\nDone.")
    sheet = _open(answer.locator(".md-visual-chart"))
    _row(sheet, "Size").locator("select").select_option("slide")
    expect(_row(sheet, "Labels (pt)").locator("input")).to_have_value("16")
    expect(sheet.locator(".fe-info")).to_contain_text("33.87 cm")
    if p.engine == "chromium":
        sheet.get_by_role("button", name="Copy as image").click()
        p.wait_for_function("() => [...document.querySelectorAll('.toast')].some((t) => /Copied the figure/.test(t.textContent))")
        types = p.evaluate("(async () => (await navigator.clipboard.read()).flatMap((i) => i.types))()")
        assert "image/png" in types
    else:
        # a window that can't put a picture on the clipboard saves it instead
        with p.expect_download(timeout=20_000) as dl:
            p.evaluate("() => { navigator.clipboard.write = () => Promise.reject(new Error('not allowed')); }")
            sheet.get_by_role("button", name="Copy as image").click()
        assert dl.value.suggested_filename.endswith(".png")
    # Esc with changes asks once, then discards
    p.keyboard.press("Escape")
    expect(sheet.locator(".fe-info")).to_contain_text("Esc again")
    p.keyboard.press("Escape")
    expect(p.locator(".fe-sheet")).to_have_count(0)
    assert "rbStyle" not in _content(p)


# ---------------------------------------------------------------- an independent review's findings, each kept fixed

def _api(p, lang, src):
    """The editor opened straight (RBFigEdit.open), its api on window.__fe and what it saves on window.__out."""
    p.evaluate("""async ([lang, src]) => { window.__out = null;
      window.__fe = await window.RBFigEdit.open(lang, src, { title: 't', onSave: (s) => { window.__out = s; } }); }""", [lang, src])
    return p.locator(".fe-sheet")


def _info(p):
    p.evaluate("async () => { await window.__fe.wait(); await new Promise((r) => setTimeout(r, 250)); }")
    return p.locator(".fe-info").inner_text()


def _hook_saves(p):
    p.evaluate("""() => { window.__saved = []; window.RBBlocks.saveFile = async (name, mime, data) => {
      const buf = typeof data === 'string' ? new TextEncoder().encode(data) : new Uint8Array(await data.arrayBuffer());
      let bin = ''; for (let i = 0; i < buf.length; i += 0x8000) bin += String.fromCharCode.apply(null, buf.subarray(i, i + 0x8000));
      window.__saved.push({ name, b64: btoa(bin) }); return true; }; }""")


def _saved(p):
    out = [(s["name"], base64.b64decode(s["b64"])) for s in p.evaluate("window.__saved")]
    p.evaluate("window.__saved = []")
    return out


def _png_pixel(png: bytes, x: int, y: int):
    """RGBA of one pixel of an 8-bit RGBA PNG (no interlace)."""
    w = int.from_bytes(png[16:20], "big")
    assert png[25] == 6, "expected RGBA"
    i, data = 8, b""
    while i < len(png):
        n = int.from_bytes(png[i:i + 4], "big")
        if png[i + 4:i + 8] == b"IDAT":
            data += png[i + 8:i + 8 + n]
        i += 12 + n
    raw = zlib.decompress(data)
    stride = 1 + w * 4
    prev = bytearray(w * 4)
    for row in range(y + 1):
        f, line = raw[row * stride], bytearray(raw[row * stride + 1:(row + 1) * stride])
        for k in range(len(line)):
            a = line[k - 4] if k >= 4 else 0
            b = prev[k]
            c = prev[k - 4] if k >= 4 else 0
            if f == 1:
                line[k] = (line[k] + a) & 255
            elif f == 2:
                line[k] = (line[k] + b) & 255
            elif f == 3:
                line[k] = (line[k] + (a + b) // 2) & 255
            elif f == 4:
                pa, pb, pc = abs(b - c), abs(a - c), abs(a + b - 2 * c)
                line[k] = (line[k] + (a if pa <= pb and pa <= pc else b if pb <= pc else c)) & 255
        prev = line
    return tuple(prev[x * 4:x * 4 + 4])


def test_history_keys_and_focus_after_review(page_in, srv):
    _req(srv.base, "/api/chats/library", {"messages": []}, "PUT")
    p = page_in()
    answer = _ask(p, f"The results:\n\n{fence('chart', CHART)}\n\nDone.")
    box = answer.locator(".md-visual-chart")
    # opened from the keyboard's focus (a click doesn't focus a button in WebKit)
    expect(box.locator(".md-visual-fig svg").first).to_be_visible()
    box.locator(".fe-edit").evaluate("(b) => { b.focus(); b.click(); }")
    sheet = p.locator(".fe-sheet")
    expect(sheet.locator(".fe-paper > svg")).to_have_count(1)
    undo = sheet.get_by_role("button", name="Undo")
    # a slider dragged with the mouse is one step that Undo takes back (it was never kept)
    sheet.locator(".fe-panel summary", has_text="Lines and marks").click()
    rng = _row(sheet, "Line width").locator("input[type=range]")
    start = rng.input_value()
    bb = rng.bounding_box()
    p.mouse.move(bb["x"] + 4, bb["y"] + bb["height"] / 2)
    p.mouse.down()
    for k in range(1, 7):
        p.mouse.move(bb["x"] + 4 + k * bb["width"] / 8, bb["y"] + bb["height"] / 2)
    p.mouse.up()
    expect(undo).to_be_enabled()
    assert rng.input_value() != start
    undo.click()
    expect(rng).to_have_value(start)
    # a colour picked with the picker (moves, then let go) is one step too
    sw = sheet.locator(".fe-swatches input[type=color]").first
    sw.evaluate("""(c) => { for (const v of ['#ff0000', '#00ff00']) { c.value = v; c.dispatchEvent(new Event('input', { bubbles: true })); }
      c.dispatchEvent(new Event('change', { bubbles: true })); }""")
    expect(undo).to_be_enabled()
    undo.click()
    _settled(p, "!/#00ff00/i.test(html)")
    # keyboard arrows on a range, then Cmd+Z (Ctrl+Z) undoes them one by one
    rng.focus()
    p.keyboard.press("ArrowRight")
    p.keyboard.press("ArrowRight")
    mod = "Meta" if p.evaluate("navigator.platform.startsWith('Mac')") else "Control"
    p.keyboard.press(f"{mod}+z")
    assert p.evaluate("window.RBFigEdit && document.querySelector('.fe-sheet') !== null")
    # Cmd+Z with a select focused (it is, after every choice from one) undoes the choice
    pal = _row(sheet, "Palette").locator("select")
    pal.focus()
    pal.select_option("okabe")
    p.keyboard.press(f"{mod}+z")
    expect(pal).to_have_value("app")
    # Reset puts every control back, not only the figure
    _row(sheet, "Size").locator("select").select_option("nat1")
    _row(sheet, "Palette").locator("select").select_option("okabe")
    word = sheet.locator('.fe-words label:has(small:text-is("Xenon")) input')
    expect(word).to_be_visible()
    word.fill("Xe")
    word.dispatch_event("change")
    sheet.get_by_role("button", name="Reset").click()
    expect(_row(sheet, "Size").locator("select")).to_have_value("auto")
    expect(_row(sheet, "Palette").locator("select")).to_have_value("app")
    expect(_row(sheet, "Labels (pt)").locator("input")).to_have_value("")
    expect(sheet.locator('.fe-words label:has(small:text-is("Xenon")) input')).to_have_value("Xenon")
    # Tab stays in the dialog, and every control has a name
    for _ in range(80):
        p.keyboard.press("Tab")
        assert p.evaluate("!!document.activeElement.closest('.fe-sheet')"), "Tab left the dialog"
    unnamed = p.evaluate("""() => [...document.querySelectorAll('.fe-sheet input, .fe-sheet select')]
      .filter((e) => !e.getAttribute('aria-label') && !(e.labels && [...e.labels].some((l) => l.textContent.trim())))
      .map((e) => e.type)""")
    assert not unnamed, unnamed
    # Cancel with changes asks first, like Esc
    _row(sheet, "Palette").locator("select").select_option("tolb")
    sheet.get_by_role("button", name="Cancel").click()
    expect(sheet.locator(".fe-unsaved")).to_be_visible()
    sheet.get_by_role("button", name="Cancel").click()
    expect(p.locator(".fe-sheet")).to_have_count(0)
    # focus is back on the button that opened it
    assert p.evaluate("document.activeElement.classList.contains('fe-edit')")
    # Cmd+S while typing keeps what was typed (the field's change only came on blur, after the save)
    expect(box.locator(".md-visual-fig svg").first).to_be_visible()
    box.locator(".fe-edit").click()
    sheet = p.locator(".fe-sheet")
    expect(sheet.locator(".fe-paper > svg")).to_have_count(1)
    w = sheet.locator('.fe-words label:has(small:text-is("Argon")) input')
    w.click()
    w.fill("Ar (typed)")
    p.keyboard.press(f"{mod}+s")
    expect(p.locator(".fe-sheet")).to_have_count(0)
    p.wait_for_function("() => /Ar \\(typed\\)/.test(window.__rb.S.chat.filter((m) => m.role === 'assistant').pop().content)")


FOLD = {"$schema": "https://vega.github.io/schema/vega-lite/v5.json", "title": "Response",
        "data": {"values": [{"t": 0, "Control": 1, "Treated": 1.5}, {"t": 1, "Control": 2, "Treated": 3.1}, {"t": 2, "Control": 2.6, "Treated": 4.4}]},
        "transform": [{"fold": ["Control", "Treated"], "as": ["group", "value"]}],
        "mark": "line", "encoding": {"x": {"field": "t", "type": "quantitative"}, "y": {"field": "value", "type": "quantitative"},
                                     "color": {"field": "group", "type": "nominal"}}}


def test_renames_and_styles_never_lose_data_after_review(page_in, srv):
    _req(srv.base, "/api/chats/library", {"messages": []}, "PUT")
    p = page_in()
    # a series made by a fold renamed: both lines still drawn, the new name shown, the transform untouched
    styled = dict(FOLD, rbStyle={"text": {"Control": "Vehicle"}})
    answer = _ask(p, f"The results:\n\n{fence('chart', styled)}\n\nDone.")
    fig = answer.locator(".md-visual-chart .md-visual-fig svg")
    expect(fig).to_have_count(1)
    p.wait_for_function("() => { const s = document.querySelector('#chat .msg.assistant:last-child .md-visual-chart .md-visual-fig svg'); return s && /Vehicle/.test(s.textContent); }", timeout=40_000)
    assert fig.locator("path[aria-roledescription='line mark']").count() == 2
    vl = p.evaluate("(s) => JSON.stringify(window.RBFigEdit.restyleVL(s, window.RBFigEdit.sane(s.rbStyle), {}).transform)", styled)
    assert json.loads(vl) == FOLD["transform"]
    # a series' colour stays when it is renamed (kept under the data's name)
    sheet = _api(p, "chart", json.dumps(CHART))
    sw = sheet.locator('.fe-swatches label.fe-row:has(> span:text-is("Xenon")) input[type=color]')
    sw.evaluate("(c) => { c.value = '#ff0000'; c.dispatchEvent(new Event('input', { bubbles: true })); c.dispatchEvent(new Event('change', { bubbles: true })); }")
    _settled(p, "/#ff0000/i.test(html)")
    p.evaluate("async () => { window.__fe.set({ text: { Xenon: 'Xe' } }); await window.__fe.wait(); }")
    _settled(p, "/>Xe</.test(html) && /#ff0000/i.test(html)")
    # two series given one name: said so
    p.evaluate("async () => { window.__fe.set({ text: { Xenon: 'Noble', Krypton: 'Noble' } }); await window.__fe.wait(); }")
    expect(sheet.locator(".fe-merged")).to_contain_text("same name")
    p.evaluate("window.__fe.close(true)")
    # saving keeps the AI's text as written: a 20-digit number, "1.10", its layout
    src = '{\n  "kind": "bar",\n  "data": [{"id": "a", "n": 12345678901234567890, "ts": 1.10}, {"id": "b", "n": 2, "ts": 3}],\n  "x": "id",\n  "y": "n"\n}'
    _api(p, "chart", src)
    p.evaluate("async () => { window.__fe.set({ palette: 'okabe' }); await window.__fe.wait(); window.__fe.save(); }")
    out = p.evaluate("window.__out")
    assert out.startswith(src[:-2]) and "12345678901234567890" in out and '"ts": 1.10' in out and '"rbStyle": {"palette":"okabe"}' in out
    # an AI's style naming an object's own properties is ignored, not a broken figure
    for bad in ({"palette": "constructor"}, {"ramp": "toString"}, {"font": "__proto__"}, {"palette": "hasOwnProperty", "ramp": "constructor"}):
        assert p.evaluate("(x) => window.RBFigEdit.sane(x)", bad) is None
    hostile = dict(CHART, rbStyle={"palette": "constructor", "ramp": "toString", "font": "constructor"})
    if not p.locator("#chat-input").is_visible():
        p.click("#btn-chat")
    p.fill("#chat-input", ask_for(f"Again:\n\n{fence('chart', hostile)}\n\nDone."))
    p.click("#btn-chat-send")
    p.wait_for_function("() => !window.__rb.S.chatBusy", timeout=30_000)
    answer = p.locator("#chat .msg.assistant").last
    expect(answer.locator(".md-visual-chart .md-visual-fig svg")).to_have_count(1)
    expect(answer.locator(".md-visual-err")).to_have_count(0)


def test_sizes_exports_and_warnings_after_review(page_in, srv):
    p = page_in()
    _hook_saves(p)
    # your own size: 0 and below refused, too large clamped and shown, a change of unit keeps the size
    sheet = _api(p, "chart", json.dumps(CHART))
    _row(sheet, "Size").locator("select").select_option("custom")
    wi = _row(sheet, "Width × height").locator("input[type=number]").first
    for v in ("0", "-5"):
        wi.fill(v)
        wi.dispatch_event("change")
        expect(wi).to_have_value("120")
    wi.fill("100000")
    wi.dispatch_event("change")
    expect(wi).to_have_value("1000")
    wi.fill("89")
    wi.dispatch_event("change")
    _row(sheet, "Width × height").locator("select").select_option("in")
    expect(_row(sheet, "Width × height").locator("input[type=number]").first).to_have_value("3.5")
    assert "3.5 in" in _info(p)
    assert p.evaluate("(x) => window.RBFigEdit.sane(x)", {"size": {"w": 5000, "unit": "in"}})["size"]["w"] == 40
    p.evaluate("window.__fe.close(true)")
    # a long name that would run past the figure: the figure check moves the names into a legend, where the long one
    # is still cut short, and that is said
    long = ("L" + "ong label with words " * 10)[:200]
    spec = dict(CHART, data=[dict(d, gas=(long if d["gas"] == "Xenon" else d["gas"])) for d in CHART["data"]])
    sheet = _api(p, "chart", json.dumps(spec))
    expect(sheet.locator(".fe-figcheck").first).to_contain_text("text is cut short")
    expect(sheet.locator(".fe-layout")).to_have_count(0)  # nothing runs past the edge any more
    p.evaluate("window.__fe.close(true)")
    sheet = _api(p, "chart", json.dumps(CHART))
    p.evaluate("async () => { await window.__fe.wait(); }")
    expect(sheet.locator(".fe-layout, .fe-figcheck")).to_have_count(0)
    # exact pixels: 89 mm at 600 DPI is 2102 px wide, the DPI written as it is; a 30% background stays 30% in the PNG
    p.evaluate("async () => { window.__fe.set({ size: { preset: 'nat1', w: 89, unit: 'mm' }, bg: '#3366CC', bgAlpha: 0.3 }); await window.__fe.wait(); }")
    p.evaluate("async () => { await window.__fe.exportAs('png'); }")
    (name, png), = _saved(p)
    w, _h, ppm = _png_dpi(png)
    assert w == 2102 and ppm == 23622
    r, g, b, a = _png_pixel(png, 1, 1)
    assert 60 <= a <= 95 and b > r, (r, g, b, a)
    # the PDF page is the print size to the hundredth of a point
    p.evaluate("async () => { await window.__fe.exportAs('pdf'); }")
    (name, pdf), = _saved(p)
    box = re.search(rb"/MediaBox \[\s*0 0 ([\d.]+) ([\d.]+)\s*\]", pdf)
    assert abs(float(box.group(1)) - 252.283) < 0.02
    # a large figure keeps the DPI asked for, in the Mac window's WebKit too (it was held to a phone's canvas limit)
    if p.engine in ("chromium", "webkit"):
        p.evaluate("async () => { window.__fe.set({ size: { preset: 'nat2', w: 183, unit: 'mm' }, dpi: 1200, bg: undefined, bgAlpha: undefined }); await window.__fe.wait(); await window.__fe.exportAs('png'); }")
        (name, png), = _saved(p)
        w, _h, ppm = _png_dpi(png)
        assert w == 8646 and abs(ppm - 47244) <= 3
    p.evaluate("window.__fe.close(true)")
    # a slide's height is kept: a tall diagram fits inside 33.9 x 19.1 cm; at a column's width it is said to be too tall
    sheet = _api(p, "diagram", json.dumps(DIAGRAM))
    p.evaluate("async () => { window.__fe.set({ size: { preset: 'slide', w: 33.867, h: 19.05, unit: 'cm' } }); await window.__fe.wait(); }")
    m = re.search(r"Size ([\d.]+) cm × ([\d.]+) cm", _info(p))
    assert float(m.group(1)) <= 33.87 and float(m.group(2)) <= 19.06, m.group(0)
    p.evaluate("async () => { await window.__fe.exportAs('svg'); }")
    (name, svg), = _saved(p)
    hh = float(re.search(rb'height="([\d.]+)cm"', svg).group(1))
    assert hh <= 19.06
    # (in the scientific looks this loop fits a page sideways; Expressive's larger boxes stack it
    # top to bottom, far taller than a page: the warning doesn't depend on the look)
    p.evaluate("async () => { window.__fe.set({ size: { preset: 'thesis', w: 15, unit: 'cm' }, look: 'expressive' }); await window.__fe.wait(); }")
    expect(sheet.locator(".fe-tall")).to_contain_text("Taller than a journal page")
    # at a venue's column (static/figures.js VENUES) the diagram is arranged to fit the venue's tallest figure instead
    p.evaluate("async () => { window.__fe.set({ size: { preset: 'nat1', w: 89, unit: 'mm' }, look: 'expressive' }); await window.__fe.wait(); }")
    expect(sheet.locator(".fe-target")).to_contain_text("For Nature, 1 column")
    expect(sheet.locator(".fe-tall")).to_have_count(0)
    m = re.search(r"Size ([\d.]+) mm × ([\d.]+) mm", _info(p))
    assert float(m.group(1)) == 89 and float(m.group(2)) <= 170, m.group(0)
    p.evaluate("window.__fe.close(true)")


def test_the_keyboard_stays_in_the_editor_while_it_draws(page_in, srv):
    """Two ways focus left the editor: a field rebuilt by a redraw (new series names after Reset) dropped focus to
    the page, and focus pulled to Save once the first drawing finished took it from a field you'd started typing in."""
    _req(srv.base, "/api/chats/library", {"messages": []}, "PUT")
    p = page_in()
    answer = _ask(p, f"The results:\n\n{fence('chart', CHART)}\n\nDone.")
    box = answer.locator(".md-visual-chart")
    expect(box.locator(".md-visual-fig svg").first).to_be_visible()
    # in a field before the first drawing is done: still there afterwards (Save didn't take the keyboard)
    kept = p.evaluate("""async () => {
      document.querySelector('#chat .msg.assistant:last-child .md-visual-chart .fe-edit').click();
      const sel = document.querySelector('.fe-sheet .fe-panel select');
      sel.focus();
      await new Promise((r) => setTimeout(r, 1200));
      return document.activeElement === sel;
    }""")
    assert kept, "the editor took the keyboard from a field you were in"
    sheet = p.locator(".fe-sheet")
    expect(sheet.locator(".fe-paper > svg")).to_have_count(1)
    # a series renamed, then Reset with a series colour focused: the redraw rebuilds those rows
    word = sheet.locator('.fe-words label:has(small:text-is("Xenon")) input')
    expect(word).to_be_visible()
    word.fill("Xe")
    word.dispatch_event("change")
    _settled(p, "html.includes('>Xe<')")
    res = p.evaluate("""async () => {
      const sheet = document.querySelector('.fe-sheet');
      sheet.querySelectorAll('details').forEach((d) => { d.open = true; });
      [...sheet.querySelectorAll('button')].find((b) => b.textContent === 'Reset').click();
      const t = sheet.querySelector('.fe-swatches input[type=text]');
      t.focus();
      await new Promise((r) => setTimeout(r, 1200));
      return [document.activeElement === t || t.isConnected === false, !!document.activeElement.closest('.fe-sheet')];
    }""")
    assert res[1], "focus fell out of the editor when its rows were rebuilt"


def test_the_unsaved_warning_survives_a_redraw_after_cancel(page_in, srv):
    """A choice made just before Cancel redraws the figure a moment later; that redraw rebuilt the status line and
    wiped the "Unsaved changes" warning, so the next Cancel threw the change away without a word (a CI flake)."""
    _req(srv.base, "/api/chats/library", {"messages": []}, "PUT")
    p = page_in()
    answer = _ask(p, f"The results:\n\n{fence('chart', CHART)}\n\nDone.")
    box = answer.locator(".md-visual-chart")
    expect(box.locator(".md-visual-fig svg").first).to_be_visible()
    box.locator(".fe-edit").evaluate("(b) => { b.focus(); b.click(); }")
    sheet = p.locator(".fe-sheet")
    expect(sheet.locator(".fe-paper > svg")).to_have_count(1)
    # the choice and Cancel in the same moment: the redraw (90 ms later) comes after the warning
    _row(sheet, "Palette").locator("select").evaluate("""(s) => { s.value = 'tolb'; s.dispatchEvent(new Event('input', { bubbles: true }));
      s.dispatchEvent(new Event('change', { bubbles: true }));
      [...document.querySelectorAll('.fe-sheet button')].find((b) => b.textContent === 'Cancel').click(); }""")
    p.wait_for_timeout(800)  # the redraw has landed
    expect(sheet.locator(".fe-unsaved")).to_be_visible()
    sheet.get_by_role("button", name="Cancel").click()
    expect(p.locator(".fe-sheet")).to_have_count(0)


def test_a_colour_being_typed_stays_while_a_renamed_series_is_drawn(page_in, srv):
    _req(srv.base, "/api/chats/library", {"messages": []}, "PUT")
    p = page_in()
    box = _ask(p, f"The results:\n\n{fence('chart', CHART)}\n\nDone.").locator(".md-visual-chart")
    expect(box.locator(".md-visual-fig svg").first).to_be_visible()
    sheet = _open(box)
    sheet.locator("details").evaluate_all("(all) => all.forEach((d) => { d.open = true; })")
    word = sheet.locator('.fe-words label:has(small:text-is("Xenon")) input')
    expect(word).to_be_visible()
    row = sheet.locator('.fe-swatches label.fe-row:has(> span:text-is("Xenon"))')
    expect(row).to_be_visible()
    word.fill("Xe")
    p.evaluate("window.__box = [...document.querySelectorAll('.fe-swatches label.fe-row')].find((r) => r.textContent.includes('Xenon')).querySelector('input[type=text]')")
    p.evaluate("window.__box.focus()")  # (the new name is drawn a moment after you leave its box)
    p.keyboard.type("#12")
    _settled(p, "html.includes('>Xe<')")
    p.wait_for_timeout(600)
    assert p.evaluate("document.activeElement === window.__box")
    p.keyboard.type("3456")
    assert p.evaluate("window.__box.value") == "#123456"
    p.keyboard.press("Tab")
    renamed = sheet.locator('.fe-swatches label.fe-row:has(> span:text-is("Xe"))')
    expect(renamed.locator("input[type=text]")).to_have_value("#123456")
