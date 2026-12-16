"""The maths in a figure is typeset (static/figmath.js). The owner, 2026-12-15: "the figures need to be all typeset,
if there is any math". A label with maths between dollar signs is drawn with the maths as MathJax's SVG paths, the
words around it as text in the label's own font, at the label's place and alignment; a label without maths, a
price ("$5 and $6") and a formula TeX can't read are left as they were.

Run:  python -m pytest -q tests/e2e/test_figure_math_e2e.py
"""
from __future__ import annotations

import pytest

pytest.importorskip("playwright.sync_api")

SVG = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 400 200">'
       '<text id="a" x="200" y="40" text-anchor="middle" font-size="16" font-family="Arial" fill="#1f5fa8">Anode ($+V_d$)</text>'
       '<text id="b" x="20" y="90" font-size="14">$\\dot m_i v_i = T$ and $\\eta = \\frac{T^2}{2\\dot m P_d}$</text>'
       '<text id="c" x="20" y="130" font-size="14">Costs $5 and $6</text>'
       '<text id="d" x="20" y="170" font-size="14">Plain words</text>'
       '<text id="e" x="380" y="170" font-size="14" text-anchor="end">bad $\\frac{1$ here</text></svg>')


def test_the_maths_in_a_figure_label_is_typeset(ctx, server):
    page = ctx.new_page()
    errors: list = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(server["base"] + "/")
    page.wait_for_function("window.RBFigMath")
    out = page.evaluate("(s) => window.RBFigMath.svg(s)", SVG)
    doc = page.evaluate("""(s) => { const d = new DOMParser().parseFromString(s, 'image/svg+xml');
      const g = [...d.querySelectorAll('g.rb-math-label')];
      return { groups: g.length,
        formulas: g.map((x) => x.querySelectorAll(':scope > svg').length),
        words: g.map((x) => [...x.querySelectorAll(':scope > text')].map((t) => t.textContent)),
        paths: d.querySelectorAll('g.rb-math-label svg path').length,
        colour: g[0] && g[0].querySelector('svg').getAttribute('color'),
        left: g[0] && [...g[0].children].map((c) => +c.getAttribute('x')),
        texts: [...d.querySelectorAll('svg > text')].map((t) => t.id + ':' + t.textContent) }; }""", out)
    assert doc["groups"] == 2, doc
    assert doc["formulas"] == [1, 2] and doc["paths"] > 6
    assert doc["words"] == [["Anode (", ")"], [" and "]]
    assert doc["colour"] == "#1f5fa8"                         # the label's own colour
    # centred as the label was: its left end before 200 and its right end after it
    assert doc["left"][0] < 200 < doc["left"][2]
    # no maths, a price, and a formula TeX can't read: left as written
    assert doc["texts"] == ["c:Costs $5 and $6", "d:Plain words", "e:bad $\\frac{1$ here"]
    assert page.evaluate("(s) => window.RBFigMath.svg(s)", '<svg xmlns="http://www.w3.org/2000/svg"><text>no maths</text></svg>') \
        == '<svg xmlns="http://www.w3.org/2000/svg"><text>no maths</text></svg>'
    # an answer's SVG figure is shown typeset (its picture is replaced once the maths is set)
    page.evaluate("""(s) => { const box = document.createElement('div'); box.id = 'figbox'; box.className = 'md';
      const pre = document.createElement('pre'); const code = document.createElement('code'); code.className = 'language-svg';
      code.textContent = s; pre.append(code); box.append(pre); document.body.append(box);
      window.RBVisuals.draw(document, '#figbox'); }""", SVG)
    page.wait_for_function("(() => { const i = document.querySelector('#figbox .md-visual-fig img'); return i && decodeURIComponent(i.src).includes('rb-math-label'); })()", timeout=20000)
    assert errors == []


DIAGRAM = ('{"nodes": [{"id": "a", "label": "Anode at $+V_d$"}, {"id": "b", "label": "Plume", "sub": "$n_e \\\\approx 10^{17}\\\\,\\\\mathrm{m^{-3}}$"}],'
           ' "edges": [{"from": "a", "to": "b", "label": "$\\\\vec E \\\\times \\\\vec B$ drift"}]}')
CHART = ('{"kind": "line", "title": "Thrust against $\\\\dot m$", "data": [{"m": 1, "T": 20}, {"m": 2, "T": 41}, {"m": 3, "T": 60}],'
         ' "x": {"field": "m", "title": "$\\\\dot m$", "unit": "mg/s"}, "y": {"field": "T", "title": "Thrust $T$", "unit": "mN"}}')


def test_diagrams_and_charts_have_their_maths_typeset_in_the_answer_in_files_and_on_slides(ctx, server):
    page = ctx.new_page()
    errors: list = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(server["base"] + "/")
    page.wait_for_function("window.RBFigMath && window.RBFigures")
    got = page.evaluate("""async ([d, c]) => {
      const F = window.RBFigures, count = (s) => (s.match(/class="rb-math-label"/g) || []).length;
      const dia = await F.diagramText(d, F.paper(), 900);
      const file = await F.paperChart(c);
      const view = await F.vegaView(c, F.paper(), 'none', 760); const raw = await view.toSVG(); view.finalize();
      const slide = await F.mathSvg(raw);
      // drawn in an answer: the chart's own labels, typeset where they are
      const box = await window.RBBlocks.get('chart').draw(c, { dark: false });
      document.body.append(box);
      // a label still showing its TeX (an aria-label may keep it: it is read, not drawn)
      const strip = (s) => [...new DOMParser().parseFromString(s, 'image/svg+xml').querySelectorAll('text')].map((t) => t.textContent).join('|');
      return { dia: count(dia.svg), diaRaw: /\\$/.test(strip(dia.svg)), file: count(file.svg), fileRaw: /\\$/.test(strip(file.svg)),
               slide: count(slide), shown: box.querySelectorAll('svg g.rb-math-label').length,
               shownRaw: [...box.querySelectorAll('svg text')].some((t) => t.textContent.includes('$')) };
    }""", [DIAGRAM, CHART])
    assert got["dia"] == 3 and not got["diaRaw"], got      # a node, its second line, an edge
    assert got["file"] >= 3 and not got["fileRaw"], got    # title and both axis titles
    assert got["slide"] == got["file"]
    assert got["shown"] >= 3 and not got["shownRaw"], got
    assert errors == []
