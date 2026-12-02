"""Figures laid out cleanly (static/figures.js, static/visuals.js), in Chromium and WebKit, in a narrow and a wide
chat: 24 charts, diagrams and mermaid drawings AI models really wrote (tests/e2e/figure_layout_cases.json), each
checked by geometry, not by eye:

- no piece of text overlaps another, runs past the figure's edge or is cut off by the plot's clip;
- a diagram's labels stay inside their own box, and an edge's label is never on a box (a cycle's labels sat on the
  corners of its steps, its name in the middle under a wide step);
- no text is drawn smaller than 9 px on screen, except in a diagram marked as an overview to open larger (mermaid
  shrank a five-actor sequence to 4 px words; side-by-side charts to 8 px).

Run:  python -m pytest -q tests/e2e/test_figure_layout_e2e.py
"""
from __future__ import annotations

import json
import time
from pathlib import Path

import pytest

pytest.importorskip("playwright.sync_api")
from playwright.sync_api import sync_playwright  # noqa: E402

from rb_testserver import run_server  # noqa: E402

CASES = json.loads((Path(__file__).parent / "figure_layout_cases.json").read_text(encoding="utf-8"))
WIDTHS = [380, 620]  # the chat's width: the narrow default, and widened
# The type the figures are drawn in: the Mac's own (Helvetica Neue), Arial (what Windows draws) and Verdana (wider
# still than DejaVu Sans, what Linux draws). A label that fit in Helvetica sat on a cycle's step on Windows and Linux.
FONTS = ["mac", "Arial", "Verdana"]

CHECK = r"""(root) => {
  const R = (e) => { const r = e.getBoundingClientRect(); return { x: r.left, y: r.top, r: r.right, b: r.bottom, w: r.width, h: r.height }; };
  const inter = (a, b) => Math.max(0, Math.min(a.r, b.r) - Math.max(a.x, b.x)) * Math.max(0, Math.min(a.b, b.b) - Math.max(a.y, b.y));
  const within = (o, i, pad) => i.x >= o.x - pad && i.y >= o.y - pad && i.r <= o.r + pad && i.b <= o.b + pad;
  return [...root.querySelectorAll('.md-visual')].map((box) => {
    const out = [];
    if (box.querySelector('.md-visual-err')) return ['not drawn: ' + box.querySelector('.md-visual-err').title];
    const overview = !!box.querySelector('[data-overview="1"]');
    for (const svg of box.querySelectorAll('.md-visual-fig svg')) {
      if (svg.closest('button')) continue;
      const sr = R(svg);
      if (sr.w < 2) continue;
      const shown = (t) => { for (let e = t; e && e !== svg; e = e.parentElement) { const cs = getComputedStyle(e);
        if (cs.display === 'none' || cs.visibility === 'hidden' || parseFloat(cs.opacity) === 0 || e.getAttribute('opacity') === '0' || e.getAttribute('fill-opacity') === '0') return false; } return true; };
      const T = [];
      for (const t of svg.querySelectorAll('text')) {
        if (!t.textContent.trim() || !t.getClientRects().length || !shown(t)) continue;
        const b = { el: t, s: t.textContent.trim().slice(0, 40), ...R(t) };
        if (b.w < 0.5 || b.h < 0.5) continue;
        if (!T.some((c) => c.s === b.s && Math.abs(c.x - b.x) < 1 && Math.abs(c.y - b.y) < 1)) T.push(b);  // a halo
      }
      const clipOf = (el) => { for (let e = el.parentElement; e && e !== svg; e = e.parentElement) { const c = e.getAttribute('clip-path'); if (!c) continue;
        const id = (c.match(/#([^)"']+)/) || [])[1], r = id && svg.querySelector('#' + CSS.escape(id) + ' rect'); if (!r) continue;
        const m = e.getScreenCTM(), x = +r.getAttribute('x') || 0, y = +r.getAttribute('y') || 0;
        const p1 = new DOMPoint(x, y).matrixTransform(m), p2 = new DOMPoint(x + +r.getAttribute('width'), y + +r.getAttribute('height')).matrixTransform(m);
        return { x: Math.min(p1.x, p2.x), y: Math.min(p1.y, p2.y), r: Math.max(p1.x, p2.x), b: Math.max(p1.y, p2.y) }; } return null; };
      for (const b of T) {
        if (!within(sr, b, 1)) out.push('runs past the edge: ' + b.s);
        const cl = clipOf(b.el);
        if (cl && !within(cl, b, 1)) out.push('cut off by the plot: ' + b.s);
        const ctm = b.el.getScreenCTM(), px = (parseFloat(getComputedStyle(b.el).fontSize) || 0) * (ctm ? Math.hypot(ctm.a, ctm.b) : 1);
        if (px && px < 8.9 && !overview) out.push(`too small (${px.toFixed(1)} px): ${b.s}`);
      }
      for (let i = 0; i < T.length; i++) for (let j = i + 1; j < T.length; j++) {
        const a = T[i], c = T[j];
        if (Math.min(a.r, c.r) - Math.max(a.x, c.x) > 1.5 && Math.min(a.b, c.b) - Math.max(a.y, c.y) > 2.5) out.push(`"${a.s}" overlaps "${c.s}"`);
      }
      const nodes = [...svg.querySelectorAll('[data-node]')].map((n) => ({ id: n.getAttribute('data-node'), ...R(n) })).filter((n) => n.w > 2);
      for (const b of T) {
        const cx = b.x + b.w / 2, cy = b.y + b.h / 2, home = nodes.find((n) => cx >= n.x && cx <= n.r && cy >= n.y && cy <= n.b);
        if (home) { if (!within(home, b, 2)) out.push(`runs out of its box: ${b.s}`); }
        else if (nodes.some((n) => inter(b, n) > 6)) out.push(`lies on a box: ${b.s}`);
      }
      for (let i = 0; i < nodes.length; i++) for (let j = i + 1; j < nodes.length; j++) if (inter(nodes[i], nodes[j]) > 4) out.push(`boxes overlap: ${nodes[i].id}/${nodes[j].id}`);
    }
    return out;
  });
}"""


@pytest.fixture(scope="module")
def srv(tmp_path_factory):
    vault = tmp_path_factory.mktemp("figlayout") / "vault"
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
    """A page in this engine for each font (made when first asked for)."""
    with sync_playwright() as pw:
        try:
            b = getattr(pw, request.param).launch()
        except Exception as e:  # noqa: BLE001
            pytest.skip(f"no {request.param} for Playwright: {str(e).splitlines()[0]}")
        made = {}

        def get(font):
            if font in made:
                return made[font]
            ctx = b.new_context(viewport={"width": 1400, "height": 1000}, service_workers="block", bypass_csp=True)
            # a figure that fails is never sent to an AI to fix here: it shows as not drawn
            ctx.route("**/api/blocks/repair", lambda r: r.fulfill(json={"src": ""}))
            ctx.route("**/api/blocks/polish", lambda r: r.fulfill(status=409, json={"detail": "off"}))
            css = _font_face(font)
            if css:
                ctx.add_init_script("(() => { const add = () => { const st = document.createElement('style'); st.id = 'rb-test-font';"
                                    f" st.textContent = {json.dumps(css)}; document.head.append(st); }};"
                                    " if (document.head) add(); else document.addEventListener('DOMContentLoaded', add); })()")
            p = ctx.new_page()
            p.goto(srv.base + "/")
            _wait(p, "window.__rb && window.__rb.S && window.RBBlocks && window.RBBlocks.get('chart')")
            if css:
                # where the font isn't installed (Verdana, Arial on Linux) loading it fails and the page falls back to
                # the computer's own type, which is what a figure there is drawn in anyway
                p.evaluate("() => Promise.allSettled([400, 700].map((w) => document.fonts.load(`${w} 13px 'Helvetica Neue'`)))"
                           ".then(() => true)")
            made[font] = p
            return p
        yield get
        b.close()


def _font_face(font):
    """CSS making the app's font names (Helvetica Neue, Helvetica) stand for `font`, so the figures measure and draw
    it as they would on a computer without Helvetica. Set before the page loads: text widths are cached by font name,
    so switching the font under a page that already drew would measure the old one."""
    if font == "mac":
        return ""
    return "".join(f"@font-face {{ font-family: '{n}'; font-weight: {w}; src: local('{font}{' Bold' if w >= 600 else ''}'), local('{font}'); }}"
                   for n in ("Helvetica Neue", "Helvetica") for w in (400, 500, 600, 700))


@pytest.mark.parametrize("font", FONTS)
@pytest.mark.parametrize("width", WIDTHS)
def test_figures_have_no_overlaps_clipping_or_unreadable_text(pages, width, font):
    page = pages(font)
    problems = {}
    for k in range(0, len(CASES), 8):
        part = CASES[k:k + 8]
        md = "\n\n".join(f"Figure {k + j + 1}\n\n```{c['lang']}\n{c['src']}\n```" for j, c in enumerate(part)) + "\n\nEnd."
        page.evaluate("""([md, w]) => { document.documentElement.style.setProperty('--chat-w', w + 'px');
          const rb = window.__rb; rb.S.chat = [{ role: 'user', content: 'Figures' }, { role: 'assistant', content: md }];
          if (document.querySelector('#chat').hidden) rb.openChat(); rb.renderChat(); }""", [md, width])
        last = "[...document.querySelectorAll('#chat-log .msg.assistant')].pop()"
        _wait(page, f"{last} && {last}.querySelectorAll('.md-visual').length === {len(part)}"
                    f" && !{last}.querySelector('.md-visual-wait, .md-visual-pending')")
        page.wait_for_timeout(400)  # mermaid's sizing runs a frame after it draws
        found = page.evaluate(CHECK, page.locator("#chat-log .msg.assistant").last.element_handle())
        for c, f in zip(part, found):
            if f:
                problems[f"{c['id']} ({c['lang']}, by {c['by']})"] = f[:6]
    assert not problems, json.dumps(problems, indent=1, ensure_ascii=False)
