"""Talk skeletons, the dated timeline, the comparison matrix and backup slides (app/slides_skeleton.py,
app/slides_design.py, app/slides_master.py): each skeleton's budget and beats, a deck over its budget repaired by
moving its weakest slides to backup, a missing beat said in the deck's quality reasons, the three layouts in every
built-in theme (on the grid, crowded input without overlap or overflow, WCAG AA, a master layout each slide stands
on) and the backup slides' own numbers.

Run:  python -m pytest -q tests/test_slides_talk.py
"""
from __future__ import annotations

import base64
import io
import sys
from pathlib import Path

import pytest

pytest.importorskip("pptx")
from pptx import Presentation  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_agents import data_dir  # noqa: E402,F401  (fixture)

from research_brain import slides as S  # noqa: E402
from research_brain import slides_design as D  # noqa: E402
from research_brain import slides_master as M  # noqa: E402
from research_brain import slides_skeleton as Sk  # noqa: E402
from research_brain import slides_system as G  # noqa: E402

THEMES = sorted(D.THEMES)
B = lambda title, *pts: {"layout": "bullets", "title": title, "bullets": list(pts) or ["One point here", "Another point here"]}  # noqa: E731
TALK = {"title": "Pulsed anode flow", "skeleton": "conference-12", "slides": [
    {"layout": "title", "title": "Pulsed anode flow tames the breathing mode", "subtitle": "A. Researcher"},
    B("Why the breathing mode matters"),
    B("Related work on passive filters"),
    {"layout": "process", "title": "Method: pulse the flow in phase", "steps": ["Measure", "Find the phase", "Pulse"]},
    B("Test stand details"),
    {"layout": "stat", "title": "Pulsing the flow cuts the oscillation amplitude fourfold", "stat": "4x", "label": "smaller amplitude at 18% duty"},
    B("What it means for the power unit"),
    B("Derivation of the predator-prey model"),
    B("More operating points"), B("Thermal behaviour of the valve"), B("Krypton runs"), B("Valve drive electronics"),
    B("Cathode coupling"), B("Plume measurements"), B("Facility pressure"),
    B("Limits of this study"),
    B("Takeaway", "Pulsing in phase cuts the oscillation fourfold", "It costs no mass"),
    {"layout": "closing", "title": "Questions?", "subtitle": "a.researcher@example.org"},
]}
EVENTS20 = [{"date": d, "title": t} for d, t in [
    ("2024-01-15", "Kickoff"), ("2024-02-01", "Requirements review"), ("2024-02-05", "Team staffed"), ("2024-02-09", "Lab space ready"),
    ("2024-06-20", "Preliminary design review"), ("2024-11-04", "Valve prototype"), ("2025-03-10", "First plasma"),
    ("2025-03-12", "First pulsed shot"), ("2025-03-14", "Diagnostics calibrated"), ("2025-03-17", "Baseline campaign"),
    ("2025-03-19", "Data release 1"), ("2025-09-01", "Critical design review"), ("2026-01-12", "Engineering model build"),
    ("2026-05-30", "Vibration test"), ("2026-06-02", "Thermal vacuum test"), ("2026-06-05", "Test readiness review"),
    ("2026-06-08", "Life test starts"), ("2026-12-01", "1000 hours"), ("2027-06-15", "Flight model delivery"), ("2027-12-01", "Launch")]]
MATRIX86 = {"layout": "matrix", "title": "Eight propellant options against six criteria",
            "options": ["Xenon", "Krypton", "Argon", "Iodine", "Bismuth", "Zinc", "Water vapour", "Air breathing"],
            "criteria": ["Flight heritage", "Storage density", "Cost per kilogram", "Compatible with the cathode",
                         "Ground test facility effects", "Thrust efficiency above 50%"],
            "cells": [["yes", "yes", "partial", "partial", "no", "no", "no", "no"], ["yes", "partial", "no", "yes", "yes", "yes", "partial", "n/a"],
                      ["no", "partial", "yes", "yes", "yes", "yes", "yes", "free"], ["yes", "yes", "yes", "no", "partial", "partial", "no", "no"],
                      ["low", "low", "low", "condenses", "condenses", "condenses", "moderate", "high"],
                      ["yes", "yes", "partial", "yes", "partial", "no", "no", "no"]],
            "emphasis": 2, "caption": "Marks are for a 1.5 kW Hall thruster"}
LAYOUTS = {"title": "Program status", "slides": [
    {"layout": "title", "title": "Pulsed flow program", "subtitle": "Quarterly review"},
    {"layout": "timeline", "title": "Six milestones to flight", "today": "2026-12-05", "caption": "Dates as planned in January 2026", "events": [
        {"date": "2026-03", "title": "First pulsed tests", "text": "Chamber 2"}, {"date": "2026-09", "title": "1.5 kW campaign"},
        {"date": "2027-02", "title": "Life test starts"}, {"date": "Q2 2027", "title": "Review"},
        {"date": "Jan 2028", "title": "Engineering model"}, {"date": "2029", "title": "Flight demonstration"}]},
    {"layout": "timeline", "title": "Twenty events with four clusters", "today": "2026-12-05", "events": EVENTS20},
    {"layout": "matrix", "title": "Pulsed flow against the other ways to damp the mode", "corner": "Criterion",
     "options": ["Passive filter", "Voltage control", "Pulsed flow"], "criteria": ["Follows the operating point", "No added mass", "Flight proven"],
     "cells": [["no", "yes", "yes"], ["no", "partial", "yes"], ["yes", "no", "no"]], "emphasis": "Pulsed flow"},
    MATRIX86,
    {"layout": "closing", "title": "Thank you", "subtitle": "Questions"},
    {"layout": "backup", "title": "Backup"},
    B("Valve thermal behaviour", "Heats by 12 K over an hour", "No drift in the duty cycle"),
    {"layout": "table", "title": "All operating points", "columns": ["Point", "Power (kW)"], "rows": [["Low", "0.6"], ["High", "3.0"]]},
]}


def _plan(outline):
    o, w = S.normalize(outline)
    return o, D.plan(o)


def _deck(key, outline=LAYOUTS):
    o, planned = _plan(outline)
    return planned, D.render_deck(planned, key, None, lambda n: True, fig_aspect=lambda n: 1.6, date="2026-12-05")


def _reasons(planned):
    return " | ".join(r for p in planned for r in p["quality"]["reasons"])


# ---------------------------------------------------------------- A: skeletons
def test_each_skeleton_states_a_budget_its_beats_in_order_and_what_does_not_belong():
    assert set(Sk.SKELETONS) >= {"conference-12", "program-review", "lightning"}
    ids = lambda k: [b for b, _n in Sk.SKELETONS[k]["beats"]]
    assert ids("conference-12") == ["question", "method", "result", "meaning", "limits", "takeaway"]
    assert ids("program-review") == ["status", "results", "risks", "schedule", "asks"]
    assert ids("lightning") == ["claim", "evidence", "ask"]
    for sk in Sk.SKELETONS.values():
        lo, hi = sk["budget"]
        assert 1 <= lo < hi and sk["avoid"] and sk["minutes"] > 0
        assert hi <= sk["minutes"] + 1  # about a slide a minute at most
    assert Sk.SKELETONS["conference-12"]["budget"] == (9, 12) and Sk.SKELETONS["conference-12"]["minutes"] == 12
    assert Sk.SKELETONS["lightning"]["budget"][1] <= 5 and Sk.SKELETONS["lightning"]["minutes"] == 5
    for c in Sk.choices():  # what the editor's menu gets
        assert c["id"] in Sk.SKELETONS and c["budget"] and c["beats"] and c["avoid"]


def test_a_skeleton_is_named_by_the_outline_and_offered_from_the_requests_wording():
    assert Sk.named("conference-12") == "conference-12" and Sk.named("a 12 minute talk") == "conference-12"
    assert Sk.named("Lightning talk") == "lightning" and Sk.named("program review") == "program-review"
    assert Sk.named("none") == "none" and Sk.named("") == "" and Sk.named("something else") == ""
    assert Sk.offer("Make slides for my 12 minute talk at IEPC") == "conference-12"
    assert Sk.offer("slides for the quarterly program review") == "program-review"
    assert Sk.offer("a lightning talk on the valve") == "lightning" and Sk.offer("a 5 minute pitch") == "lightning"
    assert Sk.offer("slides about Hall thrusters") == ""
    o, _ = S.normalize({"skeleton": "12 minute conference talk", "slides": [{"title": "A"}]})
    assert o["skeleton"] == "conference-12"
    # the question offers one (the user picks it in the editor); the AI's own choice is kept
    got = S.from_question({"slides": [{"title": "A"}]}, "Give me slides for a 12 minute talk")
    assert got["offer"] == "conference-12" and "skeleton" not in got
    assert "offer" not in S.from_question({"skeleton": "lightning", "slides": [{"title": "A"}]}, "a 12 minute talk")
    assert S.normalize(got)[0]["offer"] == "conference-12"


def test_a_talk_built_on_a_skeleton_meets_its_beats_in_order(data_dir):
    o, planned = _plan(TALK)
    r = Sk.report(planned, o)
    assert r["id"] == "conference-12" and r["budget"] == [9, 12]
    assert [b["met"] for b in r["beats"]] == [True] * 6
    at = [b["slide"] for b in r["beats"]]
    assert at == sorted(at) and not any(b["late"] for b in r["beats"])
    titles = [planned[i].get("title") for i in at]
    assert titles[0].startswith("Why") and titles[1].startswith("Method") and titles[2].startswith("Pulsing the flow cuts")
    assert titles[4].startswith("Limits") and titles[5] == "Takeaway"
    assert not any(p["layout"] == "agenda" for p in planned)  # twelve minutes need no outline slide


def test_a_deck_over_budget_is_repaired_by_moving_its_weakest_slides_to_backup(data_dir):
    o, planned = _plan(TALK)
    assert sum(1 for s in o["slides"] if s["layout"] not in ("title", "closing")) == 16  # four over the budget of 12
    assert Sk.used(planned) == 12
    back = [p for p in planned if p.get("backup")]
    assert len(back) == 4 and all(p["moved"] for p in back)
    moved = {p["title"] for p in back}
    # what does not belong goes first; a slide that carries a beat never goes
    assert {"Related work on passive filters", "Derivation of the predator-prey model", "Test stand details"} <= moved
    assert not moved & {"Why the breathing mode matters", "Limits of this study", "Takeaway", "What it means for the power unit"}
    assert all("Moved to backup by the app" in " ".join(p["quality"]["reasons"]) for p in back)
    # the backup section: after the closing slide, behind its divider, numbered on its own
    kinds = [p["layout"] for p in planned]
    assert kinds.index("backup") == kinds.index("closing") + 1 and planned[kinds.index("backup")]["src"] is None
    assert [p["backup_no"] for p in planned[kinds.index("backup") + 1:]] == [1, 2, 3, 4]
    assert all(p.get("src") is not None for p in back)  # each is still the outline's slide: the editor opens it
    # a slide the user keeps in the talk ("backup": false) is not moved; the budget is then said to be blown
    kept = {**TALK, "slides": [{**s, "backup": False} if s.get("title") in moved else s for s in TALK["slides"]]}
    o2, p2 = _plan(kept)
    assert Sk.used(p2) == 12 and not {p["title"] for p in p2 if p.get("backup")} & moved
    pinned = {**TALK, "slides": [{**s, "backup": False} if s["layout"] == "bullets" else s for s in TALK["slides"]]}
    o3, p3 = _plan(pinned)
    assert Sk.used(p3) == 16 and "Over budget: 16 content slides" in _reasons(p3)
    # without a skeleton nothing is moved
    free = {k: v for k, v in TALK.items() if k != "skeleton"}
    assert not any(p.get("backup") for p in _plan(free)[1])


def test_a_missing_beat_is_reported_in_the_decks_quality_reasons(data_dir):
    lacking = {**TALK, "slides": [s for s in TALK["slides"] if s.get("title") not in ("Takeaway", "Limits of this study")]}
    o, planned = _plan(lacking)
    r = Sk.report(planned, o)
    assert [b["id"] for b in r["beats"] if not b["met"]] == ["limits", "takeaway"]
    first = planned[0]["quality"]
    assert any("is missing: limits; the takeaway" in x for x in first["reasons"]) and first["score"] < 100
    # a slide may say which beat it carries
    said = {**lacking, "slides": lacking["slides"][:-1] + [{**B("One last thing"), "beat": "takeaway"}, lacking["slides"][-1]]}
    r2 = Sk.report(_plan(said)[1], S.normalize(said)[0])
    assert [b["id"] for b in r2["beats"] if not b["met"]] == ["limits"]
    # a result that is a topic, with no evidence on its slide, is flagged on that slide
    topic = {"skeleton": "conference-12", "title": "T", "slides": [{"layout": "title", "title": "T"}, B("Why it matters"), B("Results")]}
    assert "The key result reads as a topic" in _reasons(_plan(topic)[1]) and "no evidence on its slide" in _reasons(_plan(topic)[1])


def test_a_program_review_and_a_lightning_talk_are_checked_against_their_own_beats(data_dir):
    review = {"skeleton": "program-review", "title": "Review", "slides": [
        {"layout": "title", "title": "Pulsed flow program"}, B("Status against plan"),
        {"layout": "stat", "title": "The amplitude fell fourfold in the 1.5 kW campaign", "stat": "4x", "label": "smaller"},
        B("Risks and issues"),
        {"layout": "timeline", "title": "Schedule and budget", "events": [{"date": "2026-03", "title": "Tests"}, {"date": "2027-02", "title": "Life test"}]},
        B("Asks and next steps")]}
    o, planned = _plan(review)
    r = Sk.report(planned, o)
    assert all(b["met"] for b in r["beats"]) and r["used"] == 5 and "Under budget" in _reasons(planned)
    light = {"skeleton": "lightning", "title": "L", "slides": [
        {"layout": "title", "title": "Pulsing"}, {"layout": "bullets", "title": "Pulsing the anode flow halves the oscillation"},
        {"layout": "figure", "title": "The evidence", "figure": 1}, B("Background"), B("Method"), B("More"), B("Even more"),
        {"layout": "closing", "title": "Try it on your thruster", "subtitle": "Talk to me after the session"}]}
    o, planned = _plan(light)
    r = Sk.report(planned, o)
    assert [b["met"] for b in r["beats"]] == [True, True, True] and r["used"] <= 5 and r["backup"] >= 1
    assert r["beats"][2]["slide"] == [p["layout"] for p in planned].index("closing")


# ---------------------------------------------------------------- B: the layouts
def test_dates_are_read_and_events_are_placed_to_scale():
    d = D.parse_date
    assert d("2026-03-14") - d("2026-03-13") == 1 and d("14 March 2026") == d("2026-03-14") == d("March 14, 2026") == d("3/14/2026")
    assert d("2026-03") == d("Mar 2026") and d("Q1 2026") < d("Q2 2026") < d("2026") < d("Q4 2026") and d("soon") is None
    assert D.date_label("2026-03-14") == "14 Mar 2026" and D.date_label("2026-03") == "Mar 2026" and D.date_label("Q2 2026") == "Q2 2026"
    assert D.timeline_days([{"date": "2026-01-01"}, {"date": "?"}, {"date": "2026-01-03"}])[1] == d("2026-01-02")
    planned, deck = _deck("lab")
    prims = deck[1]
    dots = [p for p in prims if p.get("role") == "event"]
    xs = [p["x"] + p["w"] / 2 for p in dots]
    days = sorted(D.timeline_days(planned[1]["events"]))
    by_x = sorted(xs)
    # the same share of the axis as of the time between the first and the last event
    for k in range(1, len(days) - 1):
        assert (by_x[k] - by_x[0]) / (by_x[-1] - by_x[0]) == pytest.approx((days[k] - days[0]) / (days[-1] - days[0]), abs=0.002)
    today = [p for p in prims if p.get("role") == "today"]
    assert len(today) == 1 and by_x[1] < today[0]["x1"] < by_x[2]  # 5 Dec 2026 lies between Sep 2026 and Feb 2027
    assert not any(p.get("role") == "today" for p in _deck("lab", {"slides": [{**LAYOUTS["slides"][1], "today": None}]})[1][0])
    # written without dates it is a process, as "timeline" always was; written as events it stays a timeline
    assert S.normalize({"slides": [{"layout": "timeline", "title": "Plan", "steps": ["Build", "Test", "Fly"]}]})[0]["slides"][0]["layout"] == "process"
    o, _ = S.normalize({"slides": [{"layout": "timeline", "title": "Plan", "events": ["2026-03-14: Design review", "Mar 2027 | First light | on the stand"]}]})
    assert o["slides"][0]["events"] == [{"date": "2026-03-14", "title": "Design review", "text": ""}, {"date": "Mar 2027", "title": "First light", "text": "on the stand"}]


def _boxes_overlap(a, b):
    return a["x"] < b["x"] + b["w"] - 1e-6 and b["x"] < a["x"] + a["w"] - 1e-6 and a["y"] < b["y"] + b["h"] - 1e-6 and b["y"] < a["y"] + a["h"] - 1e-6


def _text_box(p):
    """Where a text's lines really are in its box (its measured height, at the box's top, middle or bottom)."""
    h = min(p["h"], D.text_height(p["paras"], D.W * p["w"]) / D.H)
    y = p["y"] + (p["h"] - h if p.get("valign") == "b" else (p["h"] - h) / 2 if p.get("valign") == "m" else 0)
    return {"x": p["x"], "y": y, "w": p["w"], "h": h}


def _overflow(prims):
    out = []
    for p in prims:
        if p["type"] != "text":
            continue
        if p.get("fit") or D.text_height(p["paras"], D.W * p["w"]) > D.H * p["h"] * 1.01 + 0.5:
            out.append(p["paras"][0]["text"][:40])
        for q in p["paras"]:  # no word wider than its box: it would be broken in the middle
            if any(wd > D.W * p["w"] + 0.5 for wd in G.word_widths(q["text"], q["size"], q["css"], q["bold"])):
                out.append("a word is cut: " + q["text"][:40])
        if p.get("role") not in ("cite", "number", "brand") and p["y"] + p["h"] > G.BOTTOM + 0.006:
            out.append("past the content's end: " + p["paras"][0]["text"][:40])
    return out


@pytest.mark.parametrize("key", THEMES)
def test_the_timeline_matrix_and_backup_layouts_sit_on_the_grid_without_overflow_in_every_theme(key):
    planned, deck = _deck(key)
    kinds = [s["layout"] for s in planned]
    assert kinds == ["title", "timeline", "timeline", "matrix", "matrix", "closing", "backup", "bullets", "table"]
    for s, prims in zip(planned, deck):
        if s["layout"] not in ("timeline", "matrix", "backup"):
            continue
        where = f"{key} {s['layout']} “{s.get('title')}”"
        assert prims[0]["kind"] == s["layout"]
        assert _overflow(prims) == [], where
        for p in prims:
            if p["type"] == "text":
                assert G.in_margins(p["x"], p["y"], p["w"], p["h"]), where + " outside the margins: " + p["paras"][0]["text"][:30]
                assert all(q["size"] in G.SIZES for q in p["paras"]), where
        title = next(p for p in prims if p.get("ph") == "title")
        assert G.on_grid(title["x"], title["w"]), where
        if s["layout"] == "timeline":
            axis = next(p for p in prims if p.get("role") == "axis")
            assert G.on_grid(axis["x"], axis["w"]) and (axis["x"], round(axis["w"], 6)) == (G.span(1, 12)[0], round(G.span(1, 12)[1], 6)), where
            labels = [p for p in prims if p.get("role") == "event-label"]
            assert len(labels) == len(s["events"]) == len([p for p in prims if p.get("role") == "event"])
            for i, a in enumerate(labels):  # crowded dates: no label on another, on the axis or on the title
                assert not _boxes_overlap(_text_box(a), axis) and a["y"] >= title["y"] + title["h"] - 1e-6, where
                for b in labels[i + 1:]:
                    assert not _boxes_overlap(a, b), f"{where}: “{a['paras'][-1]['text']}” on “{b['paras'][-1]['text']}”"
            for p in prims:  # every date on the axis, every leader from its date to its label
                if p.get("role") == "event":
                    assert axis["x"] - 1e-6 <= p["x"] + p["w"] / 2 <= axis["x"] + axis["w"] + 1e-6
            ticks = [p for p in prims if p.get("role") in ("tick", "today-tag")]
            for i, a in enumerate(ticks):
                assert not any(_boxes_overlap(a, b) for b in ticks[i + 1:]), where
        if s["layout"] == "matrix":
            crit = [p for p in prims if p.get("role") == "criterion"]
            opts = [p for p in prims if p.get("role") == "option"]
            assert len(crit) == len(s["criteria"]) and len(opts) == len(s["options"])
            assert all(G.on_grid(p["x"], p["w"]) for p in crit), where  # the criteria have whole columns of the grid
            assert max(p["x"] + p["w"] for p in opts) <= G.right(12) + 1e-6 and min(p["x"] for p in opts) >= crit[0]["x"] + crit[0]["w"]
            marks = [p for p in prims if p.get("role") == "mark"]
            words = [p for p in prims if p.get("role") == "cell"]
            flat = [c for r in s["cells"] for c in r]
            assert len(marks) == sum(1 for c in flat if D.mark_of(c) is not None) and len(words) == sum(1 for c in flat if D.mark_of(c) is None)
            # drawn, not typed: a mark is a shape, and no text of the slide is a tick or a cross of some font
            assert all(p["type"] in ("poly", "line", "oval") for p in marks)
            said = "".join(q["text"] for p in prims if p["type"] == "text" for q in p["paras"])
            assert not set(said) & set("✓✔✗✘✕✖◐◑☑☒")
            assert {p["mark"] for p in marks} >= {"yes", "no", "partial"}
            em = [p for p in prims if p.get("role") == "emphasis"]
            assert len(em) == 1  # one option brought out
            boxes = crit + opts + words
            for i, a in enumerate(boxes):
                assert not any(_boxes_overlap(a, b) for b in boxes[i + 1:]), where
        if s["layout"] == "backup":
            assert "B1 to B2" in " ".join(q["text"] for p in prims if p["type"] == "text" for q in p["paras"])
            assert not any(p.get("role") == "number" for p in prims)


@pytest.mark.parametrize("key", THEMES)
def test_the_new_layouts_read_at_wcag_aa_in_every_theme(key):
    planned, deck = _deck(key)
    base = D.THEMES[key]["bg"]
    for s, prims in zip(planned, deck):
        if s["layout"] not in ("timeline", "matrix", "backup"):
            continue
        for i, p in enumerate(prims):
            if p["type"] == "text":
                for ground in G.backdrops(prims, i, base):
                    for q in p["paras"]:
                        if q["text"].strip():
                            got, want = G.contrast(q["color"], ground), G.needed(q["size"], q["bold"])
                            assert got >= want, f"{key} {s['layout']}: “{q['text'][:30]}” {q['color']} on {ground} is {got:.2f} to 1"
            elif p.get("role") in ("mark", "event", "today") and p.get("mark") != "none":
                # what carries meaning without words reads at 3 to 1 against what is under it
                x = p.get("x", p.get("x1", (p.get("pts") or [[0, 0]])[0][0])) + p.get("w", 0) / 2
                y = p.get("y", p.get("y1", (p.get("pts") or [[0, 0]])[0][1])) + p.get("h", 0) / 2
                below = [q for q in prims[:i] if q.get("role") != "event"]  # (the dates of a cluster lie on each other)
                ground = G.under(below, len(below), min(max(x, 0.001), 0.999), min(max(y, 0.001), 0.999), base)
                col = p.get("line") or p.get("color") or p.get("fill")
                assert G.contrast(col, ground) >= 3.0, f"{key} {s['layout']}: a {p.get('role')} {col} on {ground}"


def test_matrix_cells_are_marks_or_a_few_words_and_a_grid_of_numbers_stays_a_table():
    assert [D.mark_of(x) for x in ("Yes", "✓", "no", "✗", "x", "Partial", "~", "", "-", "n/a", "low", "42")] == \
        ["yes", "yes", "no", "no", "no", "partial", "partial", "", "", "", None, None]
    o, _ = S.normalize({"slides": [{"layout": "matrix", "title": "Compare", "columns": ["", "A", "B"], "rows": [["Cost", "✓", "✗"], ["Mass", "~", True]],
                                    "emphasis": "B"}]})
    s = o["slides"][0]
    assert (s["layout"], s["options"], s["criteria"], s["cells"], s["emphasis"]) == ("matrix", ["A", "B"], ["Cost", "Mass"], [["yes", "no"], ["partial", "yes"]], 2)
    o, _ = S.normalize({"slides": [{"layout": "matrix", "title": "Numbers", "columns": ["Point", "kW"], "rows": [["Low", "0.6"], ["High", "3.0"]]}]})
    assert o["slides"][0]["layout"] == "table" and o["slides"][0]["rows"] == [["Low", "0.6"], ["High", "3.0"]]
    o, _ = S.normalize({"slides": [{"title": "Found by its fields", "options": ["A", "B"], "criteria": ["Cost"], "cells": [["yes", "no"]]}]})
    assert o["slides"][0]["layout"] == "matrix"


# ---------------------------------------------------------------- B3 and S6: backup numbers, master layouts
def _png() -> str:
    from PIL import Image
    b = io.BytesIO()
    Image.new("RGB", (640, 400), "white").save(b, "PNG")
    return "data:image/png;base64," + base64.b64encode(b.getvalue()).decode()


def test_backup_slides_follow_the_closing_slide_and_are_numbered_on_their_own(data_dir):
    planned, deck = _deck("lab")
    number = lambda prims: next((p for p in prims if p.get("role") == "number"), None)
    assert [p.get("backup_no") for p in planned] == [None] * 7 + [1, 2]
    for s, prims in zip(planned, deck):
        n = number(prims)
        if s.get("backup"):
            assert n["paras"][0]["text"] == f"B{s['backup_no']}" and "field" not in n["paras"][0] and n["plain"]
        elif s["layout"] not in ("title", "backup"):
            assert n["paras"][0].get("field") == "slidenum"
    # a slide marked as backup anywhere in the outline goes there too, and none is counted in the budget
    o, planned = _plan({"skeleton": "lightning", "title": "L", "slides": [
        {"layout": "title", "title": "L"}, {**B("A detail for the questions"), "backup": True}, B("Pulsing the flow halves the oscillation"),
        {"layout": "closing", "title": "Thanks"}]})
    assert [p["layout"] for p in planned] == ["title", "bullets", "closing", "backup", "bullets"] and planned[-1]["backup_no"] == 1
    assert Sk.used(planned) == 1 and Sk.report(planned, o)["backup"] == 1


@pytest.mark.parametrize("key", list(D.THEMES))
def test_each_new_layout_has_its_master_layout_and_its_slides_stand_on_it(data_dir, key):
    o, _ = S.normalize(LAYOUTS)
    raw, _name = S.export(o, "@" + key, figures={"1": _png()})
    prs = Presentation(io.BytesIO(raw))
    names = {k: n for k, n, _t, _s in M.KINDS}
    assert (names["timeline"], names["matrix"], names["backup"]) == ("Timeline", "Comparison", "Backup")
    layouts = {l.name for l in prs.slide_layouts}
    assert {"Timeline", "Comparison", "Backup"} <= layouts
    planned = D.plan(o)
    assert len(prs.slides) == len(planned)
    import re
    for s, slide in zip(planned, prs.slides):
        base = re.sub(r" \d+$", "", slide.slide_layout.name)
        if s["layout"] in names and s["layout"] != "figure":
            assert base == names[s["layout"]], (s["layout"], slide.slide_layout.name)
        if s.get("title"):
            assert slide.shapes.title is not None and slide.shapes.title.text_frame.text == s["title"]
        nums = [sh for sh in slide.placeholders if "SLIDE_NUMBER" in str(sh.placeholder_format.type)]
        if s.get("backup"):  # its own number, written out: PowerPoint's count would say 8 and 9
            assert [n.text_frame.text for n in nums] == [f"B{s['backup_no']}"]
            assert 'type="slidenum"' not in nums[0]._element.xml
        elif s["layout"] == "backup":
            assert not nums
        elif s["layout"] != "title":
            assert len(nums) == 1 and 'type="slidenum"' in nums[0]._element.xml
        if s["layout"] in ("timeline", "matrix"):  # drawn as shapes, never as a picture
            assert not any(sh.shape_type == 13 for sh in slide.shapes) and len(slide.shapes) > 12
    # a file made by the app opens and saves again
    out = io.BytesIO()
    prs.save(out)
    assert len(Presentation(io.BytesIO(out.getvalue())).slides) == len(planned)


def test_the_preview_reports_the_talk_and_an_uploaded_template_takes_the_new_layouts(data_dir):
    o, _ = S.normalize(TALK)
    out = S.preview(o, "@lab")
    talk = out["talk"]
    assert talk["id"] == "conference-12" and talk["used"] == 12 and talk["backup"] == 4 and talk["moved"] == 4 and len(talk["choices"]) == 3
    assert len(out["prims"]) == len(out["planned"]) and all(out["prims"])
    free, _ = S.normalize({k: v for k, v in TALK.items() if k != "skeleton"})
    assert S.preview(free, "@lab", question="slides for my 12 minute talk")["talk"]["offer"] == "conference-12"
    assert S.preview({**free, "skeleton": "none"}, "@lab", question="slides for my 12 minute talk")["talk"]["offer"] == ""
    # on a template of your own the timeline and the matrix are drawn under its title, the divider is a section
    o2, _ = S.normalize(LAYOUTS)
    made = S.export(o2, "@lab", figures={})[0]
    t = S.add_template("Own", made)
    raw, _n = S.export(o2, t["id"], figures={})
    prs = Presentation(io.BytesIO(raw))
    assert len(prs.slides) == len(D.plan(o2))
    assert len(prs.slides[2].shapes) > 30 and len(prs.slides[4].shapes) > 30
