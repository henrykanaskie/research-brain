"""The design system of the built-in slides (app/slides_system.py, app/slides_design.py): one 12-column grid every
layout places its boxes on, one type scale with the title always larger than the text, text measured in its own font
(with an estimate when no font file is here), content in the middle of the space it has, figure-first layouts, text
that reads against what is under it (WCAG AA) and real alternative text for figures.

Run:  python -m pytest -q tests/test_slides_system.py
"""
from __future__ import annotations

import base64
import io

import pytest

pytest.importorskip("pptx")
from pptx import Presentation  # noqa: E402

from research_brain import paths  # noqa: E402

from research_brain import slides as S  # noqa: E402
from research_brain import slides_design as D  # noqa: E402
from research_brain import slides_lint as L  # noqa: E402
from research_brain import slides_system as G  # noqa: E402
from research_brain import slidetype  # noqa: E402

LONG = ("Discharge current oscillates at 10 to 30 kHz with amplitudes that can reach the mean current itself "
        "in the worst operating points")
CAPTION = "Peak-to-peak amplitude against duty cycle at 1.5 kW"
DECK = {"title": "Pulsed anode flow for breathing-mode control", "slides": [
    {"layout": "title", "title": "Pulsed anode flow tames the breathing mode", "subtitle": "A. Researcher, Plasma Lab\nDecember 2026"},
    {"layout": "agenda", "title": "Outline", "bullets": ["Motivation", "Method", "Results", "Next steps"]},
    {"layout": "section", "title": "Motivation"},
    {"layout": "bullets", "title": "Why the breathing mode limits Hall thruster lifetime and performance", "bullets": [
        LONG, "Ionisation front moves back and forth in the channel as neutrals are depleted and refilled",
        ["Predator and prey between neutrals and ions", "Period set by neutral transit time"],
        "Power processing units must be oversized to survive the current peaks",
        "Channel wall erosion grows with the oscillation amplitude, which shortens thruster life",
        "Passive filters damp the oscillation only over a narrow band of operating points",
        "Active control through the anode flow has not been tested above one kilowatt"]},
    {"layout": "bullets", "title": "Two things", "bullets": ["One thruster, one propellant", "Three operating points"]},
    {"layout": "bullets", "title": "Key takeaways", "bullets": ["Pulsing works", "It costs no mass", "It follows the operating point"]},
    {"layout": "two-column", "title": "Passive and active control compared", "left_title": "Passive filter", "left": [
        "Simple and flight proven", "Works near one operating point", "Adds mass to the power unit"],
     "right_title": "Pulsed flow", "right": ["Follows the operating point", "Needs a fast valve", "No added mass in the power unit"]},
    {"layout": "table", "title": "Operating points tested", "columns": ["Point", "Power (kW)", "Flow (mg/s)", "Amplitude (A)"],
     "rows": [["Low", "0.6", "2.1", "1.8"], ["Nominal", "1.5", "5.0", "4.2"], ["High", "3.0", "9.8", "7.9"], ["Ours", "1.5", "5.0", "1.1"]],
     "caption": "Peak-to-peak discharge current amplitude at each point"},
    {"layout": "stat", "title": "Oscillation amplitude fell", "stat": "4x", "label": "smaller amplitude at 18% duty cycle", "cite": ["Smith 2021"]},
    {"layout": "stat", "title": "Oscillation amplitude fell", "stat": "27 %", "label": "lower amplitude", "cite": ["Smith 2021"],
     "bullets": ["Measured at three operating points", "Holds from 0.6 to 3 kW", "No loss of thrust within the error of the stand"]},
    {"layout": "figure", "title": "Amplitude against duty cycle", "figure": 1, "figure_layout": "full", "caption": CAPTION},
    {"layout": "figure", "title": "Amplitude against duty cycle", "figure": 1, "figure_layout": "takeaway",
     "takeaway": "Above 15% duty the amplitude drops fourfold", "caption": CAPTION},
    {"layout": "figure", "title": "Pulsing the anode flow cuts the oscillation amplitude fourfold above 15% duty", "figure": 1,
     "figure_layout": "assertion", "caption": CAPTION},
    {"layout": "figure", "title": "What the figure shows", "figure": 1, "bullets": ["A sharp drop at 15%", "Flat above 20%", "No hysteresis"]},
    {"layout": "figure", "title": "A figure that is not here", "figure": "Fig. 3 in Smith 2021", "caption": "From the paper"},
    {"layout": "full-image", "title": "The test stand", "figure": 1, "caption": "Vacuum chamber 2"},
    {"layout": "process", "title": "Test procedure", "steps": [{"title": "Pump down", "text": "Below 1e-5 torr"}, {"title": "Ignite", "text": "Xenon"},
                                                                {"title": "Pulse", "text": "5 to 40% duty"}, {"title": "Record", "text": "Current at 1 MHz"}]},
    {"layout": "process", "title": "Seven steps", "steps": [f"Step number {i}" for i in range(1, 8)]},
    {"layout": "process", "title": "Five steps", "steps": [f"Step {i}" for i in range(1, 6)]},
    {"layout": "quote", "title": "What a reviewer said", "quote": "The simplest control that could possibly work, and it does.", "by": "Reviewer 2"},
    {"layout": "bullets", "title": "Only this statement stands here"},
    {"layout": "references", "title": "References", "bullets": [
        "Boeuf and Garrigues, Low frequency oscillations in a stationary plasma thruster, J. Appl. Phys. 84, 1998",
        "Fife, Hybrid-PIC modeling and electrostatic probe survey of Hall thrusters, MIT thesis, 1998",
        "Barral and Ahedo, Low-frequency model of breathing oscillations in Hall discharges, Phys. Rev. E 79, 2009",
        "Smith, Pulsed anode flow control, IEPC 2021"]},
    {"layout": "closing", "title": "Questions?", "subtitle": "a.researcher@example.org"},
]}
THEMES = sorted(D.THEMES)


@pytest.fixture
def data_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("RB_DATA_DIR", str(tmp_path / "data"))
    return tmp_path


def _deck(key, outline=DECK, aspect=1.6, typ=None):
    o, _ = S.normalize(outline)
    planned = D.plan(o)
    prims = D.render_deck(planned, key, None, lambda n: n == 1, deck_note="IEPC 2027", fig_aspect=lambda n: aspect, typ=typ,
                          date="2026-12-04")
    return planned, prims


def _boxes(prims):
    """The boxes a layout places: text, pictures, tables and cards (not a number in a circle, nor the artwork)."""
    for p in prims:
        if p["type"] in ("text", "pic", "table") or p.get("role") == "card":
            if p.get("role") not in ("badge", "logo"):
                yield p


def _said(p):
    return (p.get("paras") or [{}])[0].get("text") or p.get("role") or p["type"]


# ---------------------------------------------------------------- A: the grid
def test_the_grid_has_twelve_columns_between_fixed_margins():
    assert G.COLS == 12 and abs(G.col(1) - G.MX) < 1e-9 and abs(G.right(12) - (1 - G.MX)) < 1e-9
    assert abs((G.col(2) - G.right(1)) * G.W - G.GUTTER) < 1e-6  # a fixed gutter
    assert abs(G.span(1, 12)[1] * G.W - (12 * G.COL + 11 * G.GUTTER)) < 1e-6
    assert G.on_grid(*G.span(3, 4)) and G.on_grid(G.col(1) + G.PADX, G.span(1, 6)[1] - 2 * G.PADX)
    assert not G.on_grid(0.1, 0.3) and not G.on_grid(G.col(1), 0.31)


@pytest.mark.parametrize("key", THEMES)
def test_every_box_of_every_layout_sits_on_the_grid_and_inside_the_margins(key):
    for aspect in (1.6, 0.6):  # a wide figure and a tall one
        planned, deck = _deck(key, aspect=aspect)
        kinds = {s["layout"] for s in planned}
        assert {"title", "agenda", "section", "bullets", "two-column", "table", "stat", "figure", "image", "process", "quote",
                "statement", "references", "closing"} <= kinds
        for s, prims in zip(planned, deck):
            for p in _boxes(prims):
                where = f"{key} {s['layout']} “{_said(p)}” x={p['x']:.4f} w={p['w']:.4f} y={p['y']:.4f} h={p['h']:.4f}"
                assert G.on_grid(p["x"], p["w"]), "off the grid: " + where
                assert G.in_margins(p["x"], p["y"], p["w"], p["h"]), "outside the margins: " + where


# ---------------------------------------------------------------- B: one type scale
@pytest.mark.parametrize("key", THEMES)
def test_every_size_is_a_step_of_the_scale_and_the_title_is_larger_than_the_text(key):
    planned, deck = _deck(key)
    head = D.THEMES[key]["head"][0]
    for s, prims in zip(planned, deck):
        title = (s.get("title") or "").strip()
        titles, body = [], []
        for p in prims:
            if p["type"] == "table":
                assert p["size"] in G.SIZES
                body.append(p["size"])
                continue
            if p["type"] != "text":
                continue
            for q in p["paras"]:
                assert q["size"] in G.SIZES, f"{key} {s['layout']}: “{q['text'][:30]}” at {q['size']} pt is not on the scale"
                k = slidetype.kind_of(p, q, s, head)
                if k in ("heading", "title") or (title and q["text"].strip() == title):
                    titles.append(q["size"])
                elif k in ("body", "subtitle", "caption", "footer"):
                    body.append(q["size"])
        if titles and body:
            assert min(titles) > max(body), f"{key} {s['layout']} “{title}”: title {titles} is not larger than its text {max(body)}"


def test_a_fit_only_tries_sizes_of_the_scale():
    assert G.steps(28, 14) == [28, 24, 20, 18, 16, 14] and G.steps(33, 20) == [33, 32, 28, 24, 20]
    assert G.below(24) == 20 and G.below(9.5) == 9.5 and G.at_most(100) == 96 and G.at_most(5) == 9.5
    t = D.THEMES["lab"]
    size, paras = D.fit(lambda z: D._bullet_paras(["a point of a few words"] * 4 + [["and a sub-point"]], z, t), 800, 300, 28, 14)
    assert size in G.SIZES and paras[-1]["size"] == G.below(size)  # a sub-point is the next step down
    for key in THEMES:
        sc = G.scale(D.THEMES[key])
        assert sc["heading"][1] > sc["refs"][1] and sc["display"][0] >= sc["heading"][0] > sc["lead"][0] > sc["caption"][0]


# ---------------------------------------------------------------- D: measured text
LONG_DECK = {"title": "A long deck", "slides": [
    {"layout": "title", "title": "A study of the low-frequency oscillations of Hall thruster discharges under pulsed anode flow control",
     "subtitle": "A. Researcher, B. Colleague, C. Advisor\nPlasma Propulsion Laboratory, Department of Aerospace Engineering"},
    {"layout": "bullets", "title": "Why the breathing mode limits the lifetime and the performance of Hall thrusters in every power class",
     "bullets": [LONG] * 6},
    {"layout": "bullets", "title": "Nested", "bullets": [LONG, [LONG, LONG], LONG, [LONG], LONG]},
    {"layout": "two-column", "title": "Passive and active control compared at length", "left_title": "A passive filter between the power unit and the anode",
     "left": [LONG[:90]] * 4, "right_title": "A pulsed anode flow that follows the operating point", "right": [LONG[:90]] * 4},
    {"layout": "table", "title": "Operating points", "columns": ["Point", "What was changed and why it matters here", "Power", "Amplitude"],
     "rows": [[f"P{i}", LONG[:80], f"{i}.5", f"{i * 2}.1"] for i in range(1, 8)], "caption": "Every point " + LONG},
    {"layout": "stat", "title": "Oscillation amplitude fell by a large factor at every point", "stat": "4x",
     "label": "smaller peak-to-peak amplitude at an 18% duty cycle, at every operating point tested",
     "bullets": [LONG[:90]] * 3},
    {"layout": "figure", "title": "Amplitude against duty cycle", "figure": 1, "takeaway": LONG[:110], "caption": "Figure: " + LONG},
    {"layout": "figure", "title": "Pulsing the anode flow cuts the oscillation amplitude fourfold above a duty cycle of fifteen percent",
     "figure": 1, "caption": CAPTION},
    {"layout": "figure", "title": "What it shows", "figure": 1, "bullets": [LONG[:100]] * 4},
    {"layout": "process", "title": "Procedure", "steps": [{"title": f"Step {i} with a longer name", "text": LONG[:70]} for i in range(1, 7)]},
    {"layout": "agenda", "title": "Outline", "bullets": [LONG[:90]] * 7},
    {"layout": "quote", "title": "A long quotation", "quote": LONG + " " + LONG, "by": "Somebody with a long affiliation, somewhere"},
    {"layout": "references", "title": "References", "bullets": [f"Author {i} and Coauthor, " + LONG + ", Journal 12, 2020" for i in range(1, 15)]},
]}


def _overflow(prims, layout=""):
    out = []
    field = layout in ("title", "section", "closing", "image")  # these have the whole slide
    for p in prims:
        if p["type"] == "text":
            if p.get("fit") or D.text_height(p["paras"], D.W * p["w"]) > D.H * p["h"] * 1.01 + 0.5:
                out.append(_said(p)[:40])
            if not field and p.get("role") not in ("cite", "number", "brand") and p["y"] + p["h"] > G.BOTTOM + 0.006 and p["y"] < G.BOTTOM:
                out.append("past the content's end: " + _said(p)[:40])
        elif p["type"] == "table":
            if p.get("fit") or sum(p["heights"]) > p["h"] + 0.002 or p["y"] + p["h"] > G.BOTTOM + 0.002:
                out.append("table")
    return out


@pytest.mark.parametrize("key", THEMES)
def test_measured_text_fits_its_box_for_a_long_deck(key):
    planned, deck = _deck(key, LONG_DECK)
    for s, prims in zip(planned, deck):
        assert _overflow(prims, s["layout"]) == [], f"{key} {s['layout']} “{s.get('title')}”"
    planned, deck = _deck(key)
    for s, prims in zip(planned, deck):
        assert _overflow(prims, s["layout"]) == [], f"{key} {s['layout']} “{s.get('title')}”"


def test_lines_are_measured_with_the_font_and_estimated_without_it(monkeypatch):
    from research_brain import slides_fonts as Fo
    css = D.THEMES["conference"]["body"][1]
    text = "Illicit will-o'-the-wisp " * 6
    if G.measured(css):  # a font of the stack is on this computer: narrow letters take fewer lines than the estimate
        m = G._measurer(css, False)
        assert abs(G.width("mmmm", 20, css) - m("mmmm", 20)) < 1e-9 and G.width("mmmm", 20, css) > G.width("iiii", 20, css) * 2
        assert G.lines(text, 20, 400, css) <= G._estimated_lines(text, 20, 400, css, False)
        assert G.lines("W" * 40, 20, 400, css) > G.lines("i" * 40, 20, 400, css)
        assert D.one_line("4x", css, True, 300) > D.one_line("4x smaller", css, True, 300)
    # no font file on this computer: the estimate from the average character width, and a deck is still laid out
    monkeypatch.setattr(Fo, "has", lambda name: False)
    monkeypatch.setattr(Fo, "measurer", lambda name, bold=False: None)
    G._measurer.cache_clear()
    try:
        assert not G.measured(css)
        assert G.lines(text, 20, 400, css) == G._estimated_lines(text, 20, 400, css, False)
        assert G.width("abcd", 10, css) == pytest.approx(4 * 10 * G.estimate(css) * 1.04)
        planned, deck = _deck("lab", LONG_DECK)
        assert len(deck) == len(planned) and all(prims for prims in deck)
        for s, prims in zip(planned, deck):
            assert _overflow(prims, s["layout"]) == [], s.get("title")
    finally:
        G._measurer.cache_clear()


def test_an_overfull_two_column_or_references_slide_is_repaired_not_only_flagged():
    two = {"layout": "two-column", "title": "Compared at length", "left_title": "Left", "left": [LONG] * 7, "right_title": "Right",
           "right": [LONG] * 7}
    p = D.plan(S.normalize({"slides": [two]})[0], auto_structure=False)
    assert len(p) >= 2 and [x["title"] for x in p][:2] == ["Compared at length", "Compared at length (continued)"]
    assert all(x["layout"] == "two-column" and x["left_title"] == "Left" for x in p)
    shown = [b for x in p for b in x["left"]]
    assert len(shown) == 7  # every point is still there
    assert any("continued" in r for r in p[0]["quality"]["reasons"])
    for prims in D.render_deck(p, "nature"):
        assert _overflow(prims) == []
    # references: two columns before small type, the numbers running on; then another slide
    refs = {"layout": "references", "title": "References", "bullets": [f"Author {i}, a title of some length about plasma, Journal {i}, 2020" for i in range(1, 19)]}
    p = D.plan(S.normalize({"slides": [refs]})[0], auto_structure=False)
    assert len(p) == 1
    prims = D.render(p[0], "lab", {"n": 1})
    cols = [q for q in prims if q["type"] == "text" and str(q["paras"][0].get("bullet") or "").rstrip(".").isdigit()]
    assert len(cols) == 2 and cols[0]["x"] == G.col(1) and cols[1]["x"] == G.col(7)
    second = len(cols[0]["paras"]) + 1
    assert cols[1]["paras"][0]["start"] == second and cols[1]["paras"][0]["bullet"] == f"{second}." and len(cols[1]["paras"]) == 19 - second
    assert cols[0]["paras"][0]["size"] >= 12 and _overflow(prims) == []
    raw, _ = S.export({**S.normalize({"title": "R", "slides": [refs]})[0], "as_is": True}, "@lab")
    xml = "".join(sh._element.xml for sh in Presentation(io.BytesIO(raw)).slides[0].shapes if sh.has_text_frame)
    assert f'startAt="{second}"' in xml  # the file's own numbering goes on in the second column
    many = {**refs, "bullets": [f"Author {i} and Coauthor, {LONG}, Journal 12, 2020" for i in range(1, 41)]}
    p = D.plan(S.normalize({"slides": [many]})[0], auto_structure=False)
    assert len(p) >= 2 and p[1]["title"] == "References (continued)" and p[1]["start"] == len(p[0]["bullets"]) + 1
    for prims in D.render_deck(p, "lab"):
        assert _overflow(prims) == []


# ---------------------------------------------------------------- C: vertical balance
@pytest.mark.parametrize("key", THEMES)
def test_a_sparse_slides_content_sits_in_the_middle_of_its_space(key):
    t = {**D.THEMES[key], "_st": {}}
    for s in ({"layout": "bullets", "title": "Two things", "bullets": ["One thruster, one propellant", "Three operating points"]},
              DECK["slides"][5], DECK["slides"][6], DECK["slides"][7], DECK["slides"][1]):
        o, _ = S.normalize({"slides": [s]})
        p = D.plan(o, auto_structure=False)[0]
        prims = D.render(p, key, {"n": 2})
        top = D._header([], p, t)  # where the space under the title starts
        mid = (top + G.BOTTOM) / 2
        blocks = []
        for q in prims:
            if q["type"] == "table":
                blocks.append((q["y"], q["y"] + q["h"]))
            elif q.get("role") == "card":
                blocks.append((q["y"], q["y"] + q["h"]))
            elif q["type"] == "text" and q.get("role") not in ("cite", "number", "tag") and q["y"] >= top - 1e-6:
                h = D.text_height(q["paras"], D.W * q["w"]) / D.H
                y0 = q["y"] + (q["h"] - h) / 2 if q.get("valign") == "m" else q["y"]
                blocks.append((y0, y0 + h))
        assert blocks, (key, p["layout"])
        centre = (min(a for a, _ in blocks) + max(b for _, b in blocks)) / 2
        assert abs(centre - mid) < 0.035, f"{key} {p['layout']}: the block's middle {centre:.3f}, the space's {mid:.3f}"
    # the sparse list is set large: the largest step under its title's size
    o, _ = S.normalize({"slides": [{"layout": "bullets", "title": "Two things", "bullets": ["One thruster", "Three points"]}]})
    prims = D.render(D.plan(o, auto_structure=False)[0], key, {"n": 2})
    sizes = {q["text"]: q["size"] for p in prims if p["type"] == "text" for q in p["paras"]}
    assert sizes["One thruster"] == min(28, G.below(sizes["Two things"])) >= 24


# ---------------------------------------------------------------- E: figure-first layouts
def _pic(prims):
    return next(p for p in prims if p["type"] == "pic")


@pytest.mark.parametrize("key", THEMES)
def test_the_figure_layouts_give_the_figure_its_share(key):
    base = {"layout": "figure", "title": "Amplitude against duty cycle", "figure": 1, "caption": CAPTION}
    claim = "Pulsing the anode flow cuts the oscillation fourfold"
    shares = {}
    for how, s in (("full", {**base, "figure_layout": "full"}),
                   ("takeaway", {**base, "figure_layout": "takeaway", "takeaway": "Above 15% duty the amplitude drops fourfold"}),
                   ("assertion", {**base, "title": claim, "figure_layout": "assertion"})):
        o, _ = S.normalize({"slides": [s]})
        p = D.plan(o, auto_structure=False)[0]
        assert p["figure_layout"] == how
        prims = D.render(p, key, {"n": 2, "has_figure": lambda n: True, "fig_aspect": lambda n: 1.6})
        pic = _pic(prims)
        shares[how] = pic["w"] * pic["h"]
        assert shares[how] >= D.FIGURE_SHARE[how], f"{key} {how}: the figure has {shares[how]:.2f} of the slide"
        assert pic["alt"] == CAPTION
        texts = [q["text"] for x in prims if x["type"] == "text" for q in x["paras"]]
        if how == "takeaway":  # 70 / 30: the figure has at least 70% of the width between the margins
            assert pic["w"] >= 0.7 * G.span(1, 12)[1]
            assert "Above 15% duty the amplitude drops fourfold" in texts
        if how == "assertion":  # the sentence is the headline, the figure under it across the grid
            head = next(q for x in prims if x["type"] == "text" for q in x["paras"] if q["text"] == claim)
            assert head["size"] >= 24 and abs(pic["w"] - G.span(1, 12)[1]) < 1e-9
        if how == "full":
            assert abs(pic["y"] - G.MY) < 1e-9 and abs(pic["w"] - G.span(1, 12)[1]) < 1e-9
    assert shares["full"] > shares["assertion"] > shares["takeaway"] > 0.35  # each more than the third of a slide it had


def test_the_planner_picks_a_figure_layout_and_the_outline_may_say_one():
    f = {"layout": "figure", "figure": 1}
    assert D.figure_layout({**f, "title": "Results"}) == "full"
    assert D.figure_layout({**f, "title": "Pulsing the flow halves the oscillation"}) == "assertion"
    assert D.figure_layout({**f, "title": "Results", "bullets": ["One thing to see"]}) == "takeaway"
    assert D.figure_layout({**f, "title": "Results", "takeaway": "One thing to see"}) == "takeaway"
    assert D.figure_layout({**f, "title": "Results", "bullets": ["a", "b", "c"]}) == "callouts"
    assert D.figure_layout({**f, "title": "Results", "bullets": ["a", "b", "c"], "figure_layout": "full"}) == "full"
    assert D.is_claim("Oscillation fell fourfold at 18% duty") and not D.is_claim("Results") and not D.is_claim("Amplitude against duty cycle")
    o, _ = S.normalize({"slides": [{"layout": "assertion-evidence", "title": "T", "figure": 1},
                                   {"layout": "figure", "figure": 1, "figure_layout": "70/30", "takeaway": "Look here", "alt": "A line rising"},
                                   {"layout": "figure", "figure": 1, "figure_layout": "nonsense"},
                                   {"layout": "figure-full", "figure": 2}]})
    assert [s["layout"] for s in o["slides"]] == ["figure"] * 4
    assert [s.get("figure_layout") for s in o["slides"]] == ["assertion", "takeaway", None, "full"]
    assert o["slides"][1]["takeaway"] == "Look here" and o["slides"][1]["alt"] == "A line rising"
    planned = D.plan(o, auto_structure=False)
    assert [p["figure_layout"] for p in planned] == ["assertion", "takeaway", "full", "full"]
    # a figure that is not in the answer still shows what the slide says (its takeaway as a point)
    prims = D.render(planned[1], "lab", {"n": 1})
    assert "Look here" in [q["text"] for x in prims if x["type"] == "text" for q in x["paras"]]


# ---------------------------------------------------------------- F: contrast and alternative text
def test_contrast_is_wcags():
    assert G.contrast("#000000", "#FFFFFF") == pytest.approx(21.0) and G.contrast("#777777", "#FFFFFF") == pytest.approx(4.48, abs=0.01)
    assert G.needed(12) == 4.5 and G.needed(18) == 3.0 and G.needed(14, True) == 3.0 and G.needed(14) == 4.5
    # a gradient is read where the text is: its first colour at one end, its last at the other
    grad = {"type": "rect", "x": 0, "y": 0, "w": 1, "h": 1, "fill": "#000000", "grad": {"to": "#FFFFFF", "angle": 0}}
    assert G.under([grad], 1, 0.001, 0.5, "#FF0000") == "#000000" and G.under([grad], 1, 0.999, 0.5, "#FF0000") == "#FFFFFF"
    veil = {"type": "rect", "x": 0, "y": 0, "w": 1, "h": 1, "fill": "#FFFFFF", "alpha": 0.5}
    assert G.under([veil], 1, 0.5, 0.5, "#000000") == "#808080"
    # text that can't be read is set in the theme's ink (or its paper on a dark ground)
    t = D.THEMES["lab"]
    pale = [{"type": "rect", "x": 0, "y": 0, "w": 1, "h": 1, "fill": "#FFFFFF"},
            D._text(0.1, 0.1, 0.3, 0.1, [D._para("pale", 12, t, color="#CCCCCC")]),
            {"type": "rect", "x": 0, "y": 0.5, "w": 1, "h": 0.5, "fill": "#143F78"},
            D._text(0.1, 0.6, 0.3, 0.1, [D._para("dark on dark", 12, t, color="#18212B")]),
            D._text(0.1, 0.8, 0.3, 0.1, [D._para("fine", 12, t, color="#FFFFFF")])]
    assert G.readable(pale, t) == 2
    assert pale[1]["paras"][0]["color"] == t["ink"] and pale[3]["paras"][0]["color"] == t["bg"] and pale[4]["paras"][0]["color"] == "#FFFFFF"


@pytest.mark.parametrize("key", THEMES)
def test_every_text_reads_against_what_is_under_it(key):
    for outline in (DECK, LONG_DECK):
        planned, deck = _deck(key, outline)
        for s, prims in zip(planned, deck):
            base = D.THEMES[key]["bg"]
            for i, p in enumerate(prims):
                if p["type"] == "text":
                    for ground in G.backdrops(prims, i, base):
                        for q in p["paras"]:
                            if q["text"].strip():
                                got, want = G.contrast(q["color"], ground), G.needed(q["size"], q["bold"])
                                assert got >= want, f"{key} {s['layout']}: “{q['text'][:30]}” {q['color']} on {ground} is {got:.2f} to 1, needs {want}"
                elif p["type"] == "table":
                    assert G.contrast(p["head_color"], p["head_fill"]) >= G.needed(p["size"], True)
                    for ground in (p["stripe"], p["base"], p["emph_fill"]):
                        assert G.contrast(p["ink"], ground) >= G.needed(p["size"], False)


def test_your_accent_colour_is_checked_too(data_dir):
    """A pale brand colour would leave white text unreadable on it: the text is set in the theme's ink instead."""
    t = S.branded_theme("lab", {"accent": "#F2E94E", "accent2": "#F7C8D0"})
    o, _ = S.normalize(DECK)
    planned = D.plan(o)
    deck = D.render_deck(planned, "lab", None, lambda n: n == 1, theme=t, fig_aspect=lambda n: 1.6)
    for s, prims in zip(planned, deck):
        for i, p in enumerate(prims):
            if p["type"] == "text":
                for ground in G.backdrops(prims, i, t["bg"]):
                    for q in p["paras"]:
                        assert G.contrast(q["color"], ground) >= G.needed(q["size"], q["bold"]), (s["layout"], q["text"], q["color"], ground)


def _png():
    from PIL import Image
    b = io.BytesIO()
    Image.new("RGB", (320, 200), "white").save(b, "PNG")
    return "data:image/png;base64," + base64.b64encode(b.getvalue()).decode()


def test_a_figures_alternative_text_is_its_caption(data_dir):
    slides = [{"layout": "figure", "title": "Amplitude against duty cycle", "figure": 1, "caption": CAPTION},
              {"layout": "figure", "title": "Only a title here", "figure": 1},
              {"layout": "figure", "title": "Said by the outline", "figure": 1, "caption": "A caption", "alt": "A line that rises then flattens"},
              {"layout": "full-image", "title": "The stand", "figure": 1, "caption": "Vacuum chamber 2"}]
    o, _ = S.normalize({"title": "Alt", "slides": slides})
    raw, _ = S.export({**o, "as_is": True}, "@lab", figures={"1": _png()})
    alts = []
    for sl in Presentation(io.BytesIO(raw)).slides:
        pics = [sh for sh in sl.shapes if sh.__class__.__name__ in ("Picture", "PlaceholderPicture")]
        assert len(pics) == 1
        nv = pics[0]._element.xpath("./p:nvPicPr/p:cNvPr")[0]
        assert nv.get("name") == "Figure 1"
        assert pics[0]._element.xpath("./p:nvPicPr/p:nvPr/p:ph/@type") == ["pic"]  # in the layout's picture placeholder
        alts.append(nv.get("descr"))
    assert alts == [CAPTION, "Only a title here", "A line that rises then flattens", "Vacuum chamber 2"]
    assert "rb-figure" not in raw.decode("latin-1")
    # the preview's primitives carry the same text (static/slides.js sets it on the picture)
    o, _ = S.normalize({"slides": slides})
    for s, want in zip(D.plan(o, auto_structure=False), alts):
        prims = D.render(s, "paper", {"n": 1, "has_figure": lambda n: True})
        assert _pic(prims)["alt"] == want


def test_the_files_line_pitch_is_the_previews(data_dir):
    """The layout measures a line as its size times its spacing, and the preview draws it so. PowerPoint's spacing
    is a multiple of the font's own line height, so the file says the spacing divided by that."""
    from research_brain import slides_fonts as Fo
    o, _ = S.normalize({"title": "L", "slides": [{"layout": "bullets", "title": "Lines of text", "bullets": ["one point here", "another point"]}]})
    raw, _ = S.export({**o, "as_is": True}, "@conference")
    import slidefile
    found = 0
    for r in slidefile.runs(Presentation(io.BytesIO(raw))):  # as PowerPoint reads it: the points take theirs from the layout
        if r["text"] in ("one point here", "another point"):
            single = Fo.line_height(r["font"]) or 1.2
            assert r["spacing"] * single == pytest.approx(1.15, abs=0.01)
            found += 1
    assert found == 2
