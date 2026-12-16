"""Diagrams in the Paper, Presentation and Minimal looks follow scientific figure practice (static/figures.js SCI,
static/looks.js "anatomy"): no icons, shadows, filters or gradients; square corners (2 px at most); one thin line
weight with a heavier one for emphasis; edge labels as plain text on a knockout (no pills); regular-weight type;
variables before a subscript in italics. Expressive keeps the earlier anatomy (icons, shadows, rounded cards, pill
labels). Mermaid's own drawings get the same restraint. Chromium and WebKit."""
from __future__ import annotations

import json
import re
import sys
import urllib.request
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from playwright.sync_api import sync_playwright  # noqa: E402

from rb_testserver import run_server  # noqa: E402

DIAGRAM = {
    "direction": "down",
    "groups": [{"id": "hw", "label": "Apparatus"}, {"id": "an", "label": "Analysis"}],
    "nodes": [
        {"id": "gun", "label": "Monochromated gun", "sub": "E_0 fixed, ΔE ~ 50 meV", "icon": "bolt", "group": "hw"},
        {"id": "ana", "label": "Analyser on turntable", "sub": "sweeps ΔE at angle θ", "icon": "sensor", "group": "hw"},
        {"id": "spec", "label": "Energy-loss spectrum", "icon": "chart", "group": "an"},
        {"id": "ok", "label": "Peaks resolved?", "shape": "diamond", "group": "an"},
        {"id": "dcs", "label": "Absolute dσ_j/dΩ", "emphasis": True},
    ],
    "edges": [
        {"from": "gun", "to": "ana", "label": "scattered e⁻"},
        {"from": "ana", "to": "spec"}, {"from": "spec", "to": "ok"},
        {"from": "ok", "to": "spec", "label": "no: unfold", "style": "dashed"},
        {"from": "ok", "to": "dcs", "label": "yes", "style": "emphasis"},
    ],
}
SEQ = "sequenceDiagram\n  participant Gun\n  participant Target\n  Gun->>Target: electron at E0\n  Target-->>Gun: scattered"


@pytest.fixture(scope="module")
def srv(tmp_path_factory):
    vault = tmp_path_factory.mktemp("scidiag") / "vault"
    with run_server(vault, env={"RB_WATCH": "0"}) as s:
        yield s


def _set_look(srv, look):
    req = urllib.request.Request(srv.base + "/api/settings", method="PUT", headers={"Content-Type": "application/json"},
                                 data=json.dumps({"look": look}).encode())
    urllib.request.urlopen(req, timeout=30).close()


def _draw(srv, engine, look):
    _set_look(srv, look)
    with sync_playwright() as pw:
        try:
            b = getattr(pw, engine).launch()
        except Exception as e:  # noqa: BLE001
            pytest.skip(f"no {engine} for Playwright: {str(e).splitlines()[0]}")
        ctx = b.new_context(viewport={"width": 1300, "height": 900}, bypass_csp=True, service_workers="block")
        ctx.add_init_script(f"try{{localStorage.setItem('rb.look', JSON.stringify('{look}'))}}catch(e){{}}")
        page = ctx.new_page()
        page.goto(srv.base + "/")
        for _ in range(300):
            if page.evaluate("!!(window.RBFigures && window.RBFigures.diagramText && window.RBLooks && window.RBVisuals)"):
                break
            page.wait_for_timeout(100)
        assert page.evaluate("window.RBLooks.current()") == look
        svg = page.evaluate("async (d) => (await window.RBFigures.diagramText(JSON.stringify(d), window.RBFigures.paper(), 1200)).svg", DIAGRAM)
        seq = page.evaluate("async (s) => window.RBVisuals.mermaidSvg(s)", SEQ)
        b.close()
    return svg, seq


def _rects(svg):
    return [dict(re.findall(r'([\w-]+)="([^"]*)"', m)) for m in re.findall(r"<rect ([^>]*)>", re.sub(r"<defs>.*?</defs>", "", svg, flags=re.S))]


@pytest.mark.parametrize("engine", ["chromium", "webkit"])
@pytest.mark.parametrize("look", ["paper", "minimal"])  # (Presentation is for a talk: in colour, test_figure_looks_e2e)
def test_professional_looks_draw_diagrams_by_scientific_practice(srv, engine, look):
    svg, seq = _draw(srv, engine, look)
    assert 'scale(0.9)"><path' not in svg, "decorative icons in a professional look"
    assert "filter" not in svg and "Gradient" not in svg, "shadows, filters or gradients"
    for r in _rects(svg):
        assert float(r.get("rx", 0)) <= 2.01, ("rounded corners", r)
        if "data-node" not in r:  # group bands, frames and edge-label knockouts: never a bordered pill
            assert "stroke" not in r or r.get("stroke") == "none" or r.get("stroke-dasharray"), ("a bordered label or card", r)
    widths = {float(w) for w in re.findall(r'(?:data-node|data-edge)="[^"]*"[^>]*?stroke-width="([\d.]+)"', svg)}
    assert widths and len(widths) <= 2 and min(widths) >= 0.75 and max(widths) <= 2.6, widths  # one line weight, one heavier
    weights = {int(w) for w in re.findall(r'font-weight="(\d+)"', svg)}
    assert max(weights) <= 500, weights  # regular or medium type, no bold
    assert '<tspan font-style="italic">E</tspan>' in svg  # E_0: the variable in italics, 0 as a subscript
    assert "dσ" in svg and "Ω" in svg
    # mermaid's own drawing (a sequence diagram): thin square shapes, no tints
    assert "stroke-width:1px" in seq and "rx:0" in seq, "mermaid isn't restyled"


@pytest.mark.parametrize("engine", ["chromium", "webkit"])
def test_expressive_keeps_the_earlier_look(srv, engine):
    svg, _ = _draw(srv, engine, "expressive")
    assert 'scale(0.9)"><path' in svg  # its icons
    assert 'filter="url(#rb-shadow)"' in svg  # its soft shadows
    rx = [float(r.get("rx", 0)) for r in _rects(svg)]
    assert any(x >= 9 for x in rx)  # rounded cards
    assert any("stroke" in r and "data-node" not in r and float(r.get("rx", 0)) > 2 for r in _rects(svg))  # pill labels
    assert "font-style=\"italic\"" not in svg  # its type unchanged


# Small Mermaid flowcharts written left to right, drawn by the app in a chat ~640 px wide. A decision's "yes"/"no"
# edges used to run round the outside of a two-row snake (the chain-wrapping step rebuilt the chart in the direction
# it was written in after it had been turned top-down to fit), with a label floating away from its edge.
SMALL_FLOWS = [
    "flowchart LR\n  A[Raw spectra] --> B{Peaks resolved?}\n  B -- yes --> C[Fit areas]\n  B -- no --> D[Unfold with line shape]\n  D --> C",
    "flowchart LR\n  A[Collect data] --> B[Fit model]\n  B --> C{Converged?}\n  C -- no --> B\n  C -- yes --> D[Report parameters]",
    "flowchart LR\n  A[Sample] --> B{Phase?}\n  B -- solid --> C[XRD]\n  B -- liquid --> D[NMR]\n  B -- gas --> E[GC-MS]\n"
    "  C --> F[Compare phases]\n  D --> F\n  E --> F",
]


def _geometry(svg):
    boxes = []
    for m in re.finditer(r'<rect ([^>]*data-node="[^"]*"[^>]*)>', svg):
        a = dict(re.findall(r'([\w-]+)="([^"]*)"', m.group(1)))
        x, y, w, h = (float(a[k]) for k in ("x", "y", "width", "height"))
        boxes.append((x, y, x + w, y + h))
    for m in re.finditer(r'<polygon points="([^"]*)"[^>]*data-node=', svg):
        pts = [tuple(map(float, p.split(","))) for p in m.group(1).split()]
        boxes.append((min(p[0] for p in pts), min(p[1] for p in pts), max(p[0] for p in pts), max(p[1] for p in pts)))
    edges = {}
    for m in re.finditer(r'data-edge="([^"]*)" data-points="([^"]*)"', svg):
        edges[m.group(1).replace("&gt;", ">")] = [tuple(map(float, p.split(","))) for p in m.group(2).split()]
    labels = {t: (float(x), float(y)) for x, y, t in re.findall(r'<text x="([\d.]+)" y="([\d.]+)"[^>]*>([^<]+)</text>', svg)}
    return boxes, edges, labels


def _dist(p, seg):
    (x1, y1), (x2, y2) = seg
    dx, dy = x2 - x1, y2 - y1
    k = 0 if dx == dy == 0 else max(0.0, min(1.0, ((p[0] - x1) * dx + (p[1] - y1) * dy) / (dx * dx + dy * dy)))
    return ((p[0] - x1 - k * dx) ** 2 + (p[1] - y1 - k * dy) ** 2) ** 0.5


@pytest.mark.parametrize("engine", ["chromium", "webkit"])
@pytest.mark.parametrize("look", ["paper", "presentation", "minimal"])
def test_a_small_left_to_right_flowchart_is_not_drawn_as_a_snake(srv, engine, look):
    _set_look(srv, look)
    with sync_playwright() as pw:
        try:
            b = getattr(pw, engine).launch()
        except Exception as e:  # noqa: BLE001
            pytest.skip(f"no {engine} for Playwright: {str(e).splitlines()[0]}")
        ctx = b.new_context(viewport={"width": 1300, "height": 900}, bypass_csp=True, service_workers="block")
        ctx.add_init_script(f"try{{localStorage.setItem('rb.look', JSON.stringify('{look}'))}}catch(e){{}}")
        page = ctx.new_page()
        page.goto(srv.base + "/")
        for _ in range(300):
            if page.evaluate("!!(window.RBFigures && window.RBFigures.fromMermaid && window.RBLooks)"):
                break
            page.wait_for_timeout(100)
        svgs = [page.evaluate("async (f) => { const m = window.RBFigures.fromMermaid(f);"
                              " return (await window.RBFigures.diagramText(m.src, window.RBFigures.paper(), 640)).svg; }", f)
                for f in SMALL_FLOWS]
        b.close()
    for flow, svg in zip(SMALL_FLOWS, svgs):
        boxes, edges, labels = _geometry(svg)
        x0, y0 = min(b[0] for b in boxes) - 28, min(b[1] for b in boxes) - 28
        x1, y1 = max(b[2] for b in boxes) + 28, max(b[3] for b in boxes) + 28
        for name, pts in edges.items():  # no edge runs round the outside of the drawing
            assert all(x0 <= x <= x1 and y0 <= y <= y1 for x, y in pts), (flow.splitlines()[0], name, pts)
        for line in flow.splitlines():  # each edge label sits by its own edge
            m = re.match(r"\s*(\w+) -- (.+?) --> (\w+)", line)
            if not m:
                continue
            pts, at = edges[f"{m.group(1)}>{m.group(3)}"], labels[m.group(2)]
            near = min(_dist(at, (pts[i], pts[i + 1])) for i in range(len(pts) - 1))
            assert near <= 34, (m.group(2), at, near)
