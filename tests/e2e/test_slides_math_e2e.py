"""Equations in the slides preview, in real browsers: LaTeX in slide text is drawn as maths by the app's own maths
renderer (never as its source), an equation on its own line is centred, a table cell shows its equation, a price is
left alone, and what is drawn fits the box it was measured for.

Run:  python -m pytest -q tests/e2e/test_slides_math_e2e.py
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import pytest

pytest.importorskip("playwright")
pytest.importorskip("pptx")
from playwright.sync_api import expect, sync_playwright  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from rb_testserver import run_server  # noqa: E402
from test_slides_math import MATH_DECK  # noqa: E402

SHOTS = os.environ.get("RB_SHOTS")  # a folder: screenshots of each slide, for a person to look at

# what the big slide draws: its equations, its text, and each text box's drawn height against the box
DRAWN = """() => { const big = document.querySelector('.sl-big .sl-slide'); if (!big) return null;
  const s = big.getBoundingClientRect(), out = { maths: 0, katex: 0, plain: 0, text: big.innerText, over: [], out: [], small: [], centred: [] };
  for (const m of big.querySelectorAll('.sl-math')) { out.maths++;
    if (m.querySelector('.katex')) out.katex++; else out.plain++;
    const r = m.getBoundingClientRect();
    if (r.width < 2 || r.height < 2) out.small.push(m.textContent.slice(0, 30));
    if (r.left < s.left - 1 || r.right > s.right + 1 || r.top < s.top - 1 || r.bottom > s.bottom + 1) out.out.push(m.textContent.slice(0, 30)); }
  for (const n of big.querySelectorAll('.sp-t')) { if (!n.querySelector('.sl-math')) continue;
    const r = n.getBoundingClientRect(); let h = 0;
    for (const c of n.children) h += c.getBoundingClientRect().height + (parseFloat(getComputedStyle(c).marginBottom) || 0);
    if (h > r.height * 1.03 + 2) out.over.push([n.textContent.slice(0, 40), Math.round(h), Math.round(r.height)]);
    for (const m of n.querySelectorAll('.sl-math')) { const q = m.getBoundingClientRect();
      if (q.right > r.right + 2) out.over.push(['wide: ' + m.textContent.slice(0, 30), Math.round(q.right), Math.round(r.right)]); } }
  for (const e of big.querySelectorAll('.sp-p.eq')) { const r = e.getBoundingClientRect(), m = e.querySelector('.sl-math');
    if (m) { const q = m.getBoundingClientRect(); out.centred.push(Math.round(((q.left + q.right) - (r.left + r.right)) / 2)); } }
  const t = big.querySelector('table.sp-tab');
  if (t) { const r = t.getBoundingClientRect(); if (r.bottom > s.bottom + 1) out.over.push(['table', Math.round(r.bottom), Math.round(s.bottom)]);
    out.cells = t.querySelectorAll('td .sl-math .katex').length; }
  return out; }"""


@pytest.fixture(scope="module")
def server(tmp_path_factory):
    vault = tmp_path_factory.mktemp("vault")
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


def _open(engine, server, outline):
    ctx = engine.new_context(viewport={"width": 1400, "height": 1000}, service_workers="block")
    page = ctx.new_page()
    page.goto(server["base"] + "/")
    page.wait_for_function("window.__rb && window.__rb.S && window.RBBlocks && window.RBBlocks.get('slides') && window.katex")
    answer = f"```slides\n{json.dumps(outline, indent=2)}\n```\n"
    page.evaluate("document.querySelector('#btn-chat').click()")
    page.evaluate("""(a) => { const rb = window.__rb;
      rb.S.chat = [{ role: 'user', content: 'Slides with the maths' }, { role: 'assistant', content: a, sources: [], passages: [] }];
      rb.renderChat(); }""", answer)
    box = page.locator("#chat-log .msg.assistant .md-visual-slides")
    expect(box.locator(".sl-th").first).to_be_visible()
    expect(box.locator(".sl-th .sl-math .katex").first).to_be_visible()
    more = box.locator(".sl-more")
    if more.count():
        more.first.evaluate('(e) => e.click()')
    return ctx, page, box


@pytest.mark.parametrize("key", ["lab", "chalk"])
def test_the_preview_draws_equations_as_maths_and_they_fit(engine, server, key):
    ctx, page, box = _open(engine, server, {**MATH_DECK, "template": "@" + key})
    try:
        page.evaluate("document.fonts.ready")
        th = box.locator(".sl-th")
        n = th.count()
        assert n >= len(MATH_DECK["slides"])
        seen = {"maths": 0, "eq": 0, "cells": 0}
        for i in range(n):
            th.nth(i).locator(".sl-slide").evaluate("(e) => e.click()")
            expect(box.locator(".sl-big .sl-slide")).to_be_visible()
            page.wait_for_function("(i) => { const b = document.querySelector('.sl-big .sl-slide'); return b && !b.querySelector('.sl-math:empty'); }", arg=i)
            d = page.evaluate(DRAWN)
            title = d["text"].strip().splitlines()[0] if d["text"].strip() else ""
            if SHOTS:
                box.locator(".sl-big .sl-slide").screenshot(path=os.path.join(SHOTS, f"math-{engine.name}-{key}-{i + 1:02d}.png"))
            # every equation is drawn by the maths renderer: no source, no dollar signs but a price's
            assert d["plain"] == 0 and d["katex"] == d["maths"], (i, title, d)
            assert "\\" not in d["text"], (i, d["text"])
            assert "$" not in d["text"].replace("$5", "").replace("$10", ""), (i, d["text"])
            assert d["small"] == [] and d["out"] == [], (i, title, d)
            assert d["over"] == [], (engine.name, key, i, title, d["over"])
            assert all(abs(c) <= 2 for c in d["centred"]), (i, title, d["centred"])
            seen["maths"] += d["maths"]
            seen["eq"] += len(d["centred"])
            seen["cells"] += d.get("cells") or 0
            if "What falls back" in d["text"]:
                assert "cancelx + y" in d["text"] and "The valve costs $5 and the sensor $10" in d["text"]
                assert d["maths"] == 1
        assert seen["maths"] >= 30 and seen["eq"] >= 6 and seen["cells"] >= 8, seen
        # a root, a fraction bar and a tall bracket are drawn at their size (the app's page rules do not squash them)
        th.nth(1).locator(".sl-slide").evaluate("(e) => e.click()")
        page.wait_for_function("() => document.querySelector('.sl-big .sl-slide .sp-p.eq .katex svg')")
        root = page.evaluate("""() => { const e = document.querySelector('.sl-big .sl-slide .sp-p.eq'), v = e.querySelector('.katex svg').getBoundingClientRect();
          const p = e.querySelector('.sl-math').getBoundingClientRect(), fs = parseFloat(getComputedStyle(e).fontSize);
          return { svg: v.height / fs, eq: p.height / fs, mh: parseFloat(e.style.minHeight) / fs }; }""")
        assert root["svg"] > 1.5 and 1.8 < root["eq"] < 4, root
    finally:
        ctx.close()


def test_the_outline_keeps_its_latex_when_the_deck_is_edited(engine, server):
    ctx, page, box = _open(engine, server, {"title": "Kept", "slides": [
        {"layout": "bullets", "title": "Rate $k T_e$", "bullets": ["With $x^2$", "$$\\frac{a}{b}$$"]}]})
    try:
        kept = page.evaluate("window.__rb.S.chat[1].content")
        assert "$k T_e$" in kept and "\\\\frac{a}{b}" in kept
        th = box.locator(".sl-th")
        th.nth(1).locator(".sl-slide").evaluate("(e) => e.click()")
        d = page.evaluate(DRAWN)
        assert d["maths"] == 3 and d["katex"] == 3 and d["over"] == []
    finally:
        ctx.close()
