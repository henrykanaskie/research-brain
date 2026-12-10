"""The content check before layout (app/slides_lint.py): each repair on its own, then a deliberately bad outline all
the way to the drawing and the file: no blank slide, no text that overflows its box, one continuation where there
were five, and what was cut from the slide is in the speaker notes.

Run:  python -m pytest -q tests/test_slides_lint.py
"""
from __future__ import annotations

import io

import pytest

pytest.importorskip("pptx")
from pptx import Presentation  # noqa: E402
from pptx.enum.text import PP_ALIGN  # noqa: E402

from test_agents import data_dir  # noqa: E402,F401  (fixture)

SENT = ("Pulsing the anode flow at the breathing frequency moves the ionization front back and forth across the channel "
        "exit, which changes the phase between neutral refill and ion loss; the discharge current then stops ringing, "
        "the plume narrows by a few degrees, and the erosion band on the outer wall moves downstream, as the probe "
        "sweeps and the fast camera both show in run {i} of the campaign.")  # 60 words

BAD = {"title": "Flow pulsing tames the breathing mode", "slides": [
    {"layout": "title", "title": "Flow pulsing tames the breathing mode", "subtitle": "A. Person and B. Ng"},
    {"layout": "section", "title": "Method"},
    {"layout": "bullets", "title": "Setup", "bullets": ["1.5 kW xenon thruster at 300 V", "Piezo valve on the anode line", "Fast camera at 100 kfps"]},
    {"layout": "bullets", "title": "Valve", "bullets": ["Opens in 40 microseconds"], "notes": "Say who built the valve."},
    {},
    {"layout": "bullets", "title": "", "bullets": []},
    {"layout": "two-column", "title": "Open questions"},
    {"layout": "table", "title": "", "columns": ["a", "b"]},
    {"layout": "bullets", "title": "What we measured", "bullets": ["None", "Discharge current", "N/A", "null", "-", "", "Plume divergence"]},
    {"layout": "section", "title": "Results"},
    {"layout": "bullets", "title": "Results", "bullets": [f"Run {i + 1}: " + SENT.format(i=i + 1) for i in range(12)],
     "notes": "Walk through the runs."},
    {"layout": "stat", "title": "", "stat": "We observed a much smaller oscillation once the valve was pulsed near the breathing frequency"},
    {"layout": "table", "title": "Runs", "columns": ["Run", "Duty", "Amplitude", "Thrust", "Notes", "Extra"],
     "rows": [["A", "0%", "42", "82 mN"], ["B", "18%", "11", "82 mN"], ["C", "24%", "17", "81 mN"]]},
    {"layout": "table", "title": "All operating points",
     "columns": ["Method", "Duty %", "Amp. %", "Thrust mN", "Isp s", "Eff. %", "Power W", "Runs"],
     "rows": [[f"Baseline {i}", f"{i * 3}", f"{42 - i * 2.5:.1f}", f"{82 - i * 0.1:.1f}", f"{1600 + i * 12}",
               f"{51.2 + i * 0.3:.1f}", f"{1500 + i}", f"{i + 3}"] for i in range(9)]
     + [["Ours", "18", "10.5", "82.0", "1,720", "54.8", "1,498", "12"]], "emphasis": "Ours"},
    {"layout": "closing", "title": "Questions?"},
]}
THEMES = ("lab", "blueprint", "nature", "chalk")


def _overflow(prims) -> list[str]:
    """Every text box whose text is taller than the box (measured as the app fits text), or that was left to
    PowerPoint to shrink; a table taller than the slide's content area."""
    from research_brain import slides_design as D
    bad = []
    for p in prims:
        if p.get("fit"):
            bad.append("shrunk: " + str((p.get("paras") or [{}])[0].get("text", p["type"]))[:50])
        if p["type"] == "text" and D.text_height(p["paras"], D.W * p["w"]) > D.H * p["h"] * 1.04:
            bad.append("taller than its box: " + p["paras"][0]["text"][:50])
        if p["type"] == "table":
            if sum(p["heights"]) > p["h"] + 0.002 or p["y"] + p["h"] > 0.9:
                bad.append("table too tall")
            if abs(sum(p["widths"]) - 1) > 0.01:
                bad.append("table widths")
    return bad


def _says(prims) -> str:
    """What a slide shows a reader: its text and table cells, without the slide number."""
    out = [q["text"] for p in prims if p["type"] == "text" and p.get("role") != "number" for q in p["paras"]]
    out += [c for p in prims if p["type"] == "table" for r in [p["columns"]] + p["rows"] for c in r]
    return " ".join(x for x in out if x and x.strip())


# ---------------------------------------------------------------- each repair
def test_junk_points_are_dropped(data_dir):
    from research_brain import slides as S, slides_lint as L
    for junk in ("None", "none", "N/A", "n/a", "null", "NULL", "nil", "NaN", "-", "--", "...", "", "  ", "\u2014", "undefined"):
        assert L.is_junk(junk), junk
    for real in ("No change", "0", "Nothing moved", "N", "A"):
        assert not L.is_junk(real), real
    o, w = S.normalize({"slides": [
        {"layout": "bullets", "title": "T", "bullets": ["None", "Real point", ["null", "a sub"], "N/A", ["kept as a point"], "-"]},
        {"layout": "two-column", "title": "C", "left": ["x", "null"], "right": ["-", "y"], "left_title": "N/A"},
        {"layout": "title", "title": "Deck", "subtitle": "None"},
        {"layout": "process", "title": "P", "steps": ["one", "None", {"title": "two", "text": "n/a"}]}]})
    s = o["slides"]
    # the sub-points of a point that goes become points themselves
    assert s[0]["bullets"] == ["Real point", ["a sub"], "kept as a point"]
    assert s[1]["left"] == ["x"] and s[1]["right"] == ["y"] and s[1]["left_title"] == ""
    assert s[2]["subtitle"] == ""
    assert s[3]["steps"] == [{"title": "one", "text": ""}, {"title": "two", "text": ""}]
    assert any(x.startswith("slide 1: points that say nothing") for x in w)
    # a table's cells are data: "N/A" and "-" stay
    o, _ = S.normalize({"slides": [{"layout": "table", "title": "T", "columns": ["a", "b"], "rows": [["N/A", "-"]]}]})
    assert o["slides"][0]["rows"] == [["N/A", "-"]]


def test_a_sentence_is_not_a_big_number(data_dir):
    from research_brain import slides as S, slides_design as D, slides_lint as L
    for n in ("4x", "27 %", "10 to 30 kHz", "p < 0.001", "Half", "$1.2 billion", "1 in 5"):
        assert L.number_like(n), n
    for n in ("We saw a large drop in amplitude", "Amplitude fell by a large amount overall", "", "x" * 30):
        assert not L.number_like(n), n
    sent = "The oscillation was much smaller once the valve was pulsed near the breathing frequency"
    o, w = S.normalize({"slides": [
        {"layout": "stat", "title": "Result", "stat": sent, "label": "at 18% duty", "bullets": ["Thrust unchanged"]},
        {"layout": "stat", "title": "", "stat": sent},
        {"layout": "stat", "title": "Kept", "stat": "4x", "label": "smaller"}]})
    a, b, c = o["slides"]
    assert a["layout"] == "bullets" and a["bullets"] == [sent, "at 18% duty", "Thrust unchanged"] and "stat" not in a
    assert b["layout"] == "bullets" and b["title"] == sent and b["bullets"] == []  # not cut at 40 characters
    assert c["layout"] == "stat" and c["stat"] == "4x"
    assert sum("the big number was a sentence" in x for x in w) == 2
    p = D.plan(o, auto_structure=False)
    assert [x["layout"] for x in p] == ["bullets", "statement", "stat"]
    assert "…" not in _says(D.render(p[1], "lab", {"n": 2}))


def test_a_long_point_is_shortened_and_kept_whole_in_the_notes(data_dir):
    from research_brain import slides as S, slides_design as D, slides_lint as L
    assert L.tighten("A short point") == ("A short point", False)
    # whole sentences when the first ones fit
    two = "The valve opens in forty microseconds. " + "It was built in the lab from a piezo stack and a steel seat, and it has run for two hundred hours without a fault so far."
    assert L.tighten(two) == ("The valve opens in forty microseconds.", True)
    # else the last clause that fits, with an ellipsis; never ending on "the" or "of"
    short, cut = L.tighten(SENT.format(i=1))
    assert cut and short.endswith("exit…") and len(short.split()) <= L.BULLET_WORDS
    short, cut = L.tighten(" ".join(["word"] * 21 + ["of", "the", "rest", "that", "follows"]))
    assert cut and short == " ".join(["word"] * 21) + "…"
    assert L.tighten("As Fig. 3 shows, " + " ".join(["word"] * 30))[0].startswith("As Fig. 3 shows")  # "Fig." ends no sentence
    long_ = SENT.format(i=7)
    o, _ = S.normalize({"slides": [{"layout": "bullets", "title": "T", "bullets": ["Short one", long_, ["a sub " * 20]],
                                    "notes": "Mine."},
                                   {"layout": "two-column", "title": "C", "left": [long_], "right": ["fine"]},
                                   {"layout": "agenda", "title": "Outline", "bullets": [long_[:150]]}]})
    p = D.plan(o, auto_structure=False)
    assert len(p) == 3
    b = p[0]["bullets"]
    assert b[0] == "Short one" and len(b[1].split()) <= L.BULLET_WORDS and b[1].endswith("…")
    assert len(b[2][0].split()) <= L.SUB_WORDS
    assert p[0]["notes"].startswith("Mine.\n\n") and long_ in p[0]["notes"] and ("a sub " * 20).strip() in p[0]["notes"]
    assert long_ in p[1]["notes"] and p[1]["left"][0].endswith("…")
    assert p[2]["bullets"] == [long_[:150]]  # an agenda's lines are not points
    assert any("2 points were shortened" in r for r in p[0]["quality"]["reasons"])
    assert o["slides"][0]["bullets"][1] == long_ and o["slides"][0]["notes"] == "Mine."  # the outline is not changed


def test_a_long_list_is_condensed_before_it_is_split(data_dir):
    from research_brain import slides_design as D
    plan = lambda bullets: D.plan({"title": "T", "slides": [{"layout": "bullets", "title": "Results", "bullets": bullets}]}, auto_structure=False)
    # eight points that fit: one column, as written
    p = plan([f"Point {i} in a few words" for i in range(8)])
    assert len(p) == 1 and p[0]["layout"] == "bullets"
    # twelve short points: two columns on one slide (they were two slides)
    p = plan([f"Point {i} in a few words" for i in range(12)])
    assert len(p) == 1 and p[0]["layout"] == "two-column" and (len(p[0]["left"]), len(p[0]["right"])) == (6, 6)
    assert any("two columns" in r for r in p[0]["quality"]["reasons"])
    # twelve 60-word points: shortened first, and then only one continuation (they were twelve slides)
    p = plan([f"Run {i}: " + SENT.format(i=i) for i in range(12)])
    assert [x["title"] for x in p] == ["Results", "Results (continued)"]
    assert sum(len(x["bullets"]) for x in p) == 12
    for i in range(12):
        assert sum(SENT.format(i=i) in x["notes"] for x in p) == 1  # each whole point once, on its own slide's notes
    assert all(any("continued over 2 slides" in r for r in x["quality"]["reasons"]) for x in p)
    for key in THEMES:
        for prims in D.render_deck(p, key):
            assert _overflow(prims) == [], key


def test_a_one_point_slide_joins_its_neighbour(data_dir):
    from research_brain import slides as S, slides_design as D
    o, _ = S.normalize({"title": "T", "slides": [
        {"layout": "title", "title": "T"},
        {"layout": "bullets", "title": "Intro", "bullets": ["Why it matters", "What is known"]},
        {"layout": "bullets", "title": "Aside", "bullets": ["Stands alone before any section"]},
        {"layout": "section", "title": "Method"},
        {"layout": "bullets", "title": "Setup", "bullets": ["Thruster", "Valve", "Camera"], "cite": ["a"]},
        {"layout": "bullets", "title": "Timing", "bullets": ["Opens in 40 microseconds"], "notes": "Say who built it.", "cite": ["b"]},
        {"layout": "section", "title": "Results"},
        {"layout": "bullets", "title": "Amplitude", "bullets": ["Fell at 18% duty"]},
        {"layout": "bullets", "title": "Amplitude", "bullets": ["Rose again at 24%", "Thrust unchanged"]},
        {"layout": "bullets", "title": "Thanks", "bullets": ["Questions?"]}]})
    p = D.plan(o, auto_structure=False)
    by = {x["src"]: x for x in p}
    assert 5 not in by and 7 not in by and len(p) == 8
    # the same section: it joins the slide before it, under its own title, with its notes and its source
    assert by[4]["bullets"] == ["Thruster", "Valve", "Camera", "Timing: Opens in 40 microseconds"]
    assert by[4]["notes"] == "Say who built it." and by[4]["cite"] == ["a", "b"] and by[4]["also"] == [5]
    assert any("“Timing” was joined" in r for r in by[4]["quality"]["reasons"])
    # the same title: it joins the slide after it when there is none before
    assert by[8]["bullets"] == ["Fell at 18% duty", "Rose again at 24%", "Thrust unchanged"] and by[8]["also"] == [7]
    # not across titles outside a section, and never an ending
    assert by[2]["bullets"] == ["Stands alone before any section"] and by[9]["bullets"] == ["Questions?"]
    assert any("Only one point" in r for r in by[2]["quality"]["reasons"])
    assert len(o["slides"]) == 10  # the outline keeps every slide


def test_no_empty_slide_reaches_the_deck(data_dir):
    from research_brain import slides as S, slides_design as D
    o, _ = S.normalize({"title": "", "slides": [
        {"layout": "bullets", "title": "Kept", "bullets": ["a", "b"]},
        {},
        {"layout": "bullets", "title": "", "bullets": ["None"]},
        {"layout": "bullets", "title": "Only a title"},
        {"layout": "two-column", "title": "One side", "left_title": "Pros", "left": ["fast", "cheap"]},
        {"layout": "two-column", "title": ""},
        {"layout": "table", "title": "No rows", "caption": "Measured in 2026"},
        {"layout": "process", "title": ""},
        {"layout": "quote", "title": "", "quote": ""},
        {"layout": "agenda", "title": "Outline", "bullets": []},
        {"layout": "section", "title": ""},
        {"layout": "figure", "title": "", "figure": 0},
        {"layout": "figure", "title": "", "figure": 2}]})
    assert len(o["slides"]) == 13  # normalize keeps the outline's slides (the editor's numbers stay true)
    p = D.plan(o, auto_structure=False)
    assert [(x["src"], x["layout"]) for x in p] == [(0, "bullets"), (3, "statement"), (4, "bullets"), (6, "bullets"), (12, "figure")]
    assert p[2]["bullets"] == ["Pros", ["fast", "cheap"]] and p[3]["bullets"] == ["Measured in 2026"]
    assert sorted(i for x in p for i in x.get("also") or []) == [1, 2, 5, 7, 8, 9, 10, 11]
    for key in THEMES:
        for s, prims in zip(p, D.render_deck(p, key)):  # the last one's figure is not there either: it says which
            assert len(_says(prims)) >= 6, (key, s["src"])
    assert "Figure 2" in _says(D.render_deck(p, "lab")[4])
    assert D.plan(S.normalize({"slides": [{}, {"layout": "bullets"}]})[0]) == []


def test_a_tables_header_is_cut_to_its_rows_and_one_row_is_emphasised(data_dir):
    from research_brain import slides as S, slides_design as D
    o, w = S.normalize({"slides": [
        {"layout": "table", "title": "Runs", "columns": ["Run", "Duty", "Amplitude", "Thrust", "Notes", "Extra"],
         "rows": [["A", "0%", "42", "82 mN"], ["B", "18%", "11", "82 mN"]]},
        {"layout": "table", "title": "Flagged", "columns": ["Method", "Error"], "rows": [["Base", "7.1"], ["Ours", "3.2"], ["Other", "5"]],
         "emphasis": "ours"},
        {"layout": "table", "title": "By number", "columns": ["Method", "Error"], "rows": [["Base", "7.1"], ["B", "3.2"]], "highlight": -1},
        {"layout": "table", "title": "In bold", "columns": ["**Method**", "Error"], "rows": [["Base", "7.1"], ["**New**", "**3.2**"]]},
        {"layout": "table", "title": "Found", "columns": ["Item", "Cost"], "rows": [["Valve", "40"], ["Camera", "60"], ["Total", "100"]]},
        {"layout": "table", "title": "Off", "columns": ["Item", "Cost"], "rows": [["Valve", "40"], ["Total", "100"]], "emphasis": 0},
        {"layout": "table", "title": "Wide", "columns": [str(i) for i in range(12)], "rows": [[str(i) for i in range(12)]]}]})
    s = o["slides"]
    assert s[0]["columns"] == ["Run", "Duty", "Amplitude", "Thrust"] and any("2 more columns than its rows" in x for x in w)
    assert s[1]["emphasis"] == 2 and s[2]["emphasis"] == 2
    assert s[3]["emphasis"] == 2 and s[3]["rows"][1] == ["New", "3.2"] and s[3]["columns"] == ["Method", "Error"]
    assert "emphasis" not in s[4] and D.emphasised(s[4]) == 3 and D.emphasised(s[5]) == 0
    assert len(s[6]["columns"]) == S.MAX_COLUMNS == len(s[6]["rows"][0])
    assert S.normalize(o)[0]["slides"] == s  # read again (after an edit): the same


def test_tables_are_measured_and_numbers_sit_flush_right(data_dir):
    from research_brain import slides as S, slides_design as D
    assert D.numeric_columns([["A", "0%", "42", "82 mN", "ok"], ["B", "18.5 %", "-", "81.2 mN", "1 valve stuck open"],
                              ["C", "n/a", "1,200", "3.1 ± 0.2", "fine"]], 5) == [False, True, True, True, False]
    assert D.numeric_columns([["-", "x"], ["", "y"]], 2) == [False, False]  # blanks alone are not numbers
    # type by the number of columns
    sizes = [D.table_layout([str(i) for i in range(n)], [["1"] * n] * 3, 800, 300, D.SANS)["size"] for n in (2, 4, 6, 8)]
    assert sizes == [18, 16, 12, 10.5] and all(z in D.G.SIZES for z in sizes)  # sizes of the one type scale
    # a row whose cell wraps is taller; a table too tall for its height gets smaller type, never below the floor
    lay = D.table_layout(["Method", "Note"], [["A", "short"], ["B", "a much longer note " * 8]], 800, 300, D.SANS)
    assert lay["heights"][2] > lay["heights"][1] * 1.8 and lay["widths"][1] > lay["widths"][0] and lay["fits"]
    tall = D.table_layout(["a", "b"], [["x", "y"]] * 12, 800, 300, D.SANS)
    assert tall["fits"] and D.TABLE_MIN <= tall["size"] < 18
    assert not D.table_layout(["a", "b"], [["x " * 60, "y"]] * 14, 800, 300, D.SANS)["fits"]
    o, _ = S.normalize({"slides": [BAD["slides"][13]]})
    p = D.plan(o, auto_structure=False)
    tab = next(x for x in D.render(p[0], "lab", {"n": 1}) if x["type"] == "table")
    assert tab["align"] == ["l"] + ["r"] * 7 and tab["emph"] == 10 and tab["size"] == 10.5
    assert len(tab["widths"]) == 8 and len(tab["heights"]) == 11 and tab["emph_fill"] != tab["stripe"]
    raw, _ = S.export(o, "@lab")
    tbl = next(sh for sl in Presentation(io.BytesIO(raw)).slides for sh in sl.shapes if sh.has_table).table
    assert tbl.cell(3, 0).text_frame.paragraphs[0].alignment != PP_ALIGN.RIGHT
    assert all(tbl.cell(r, c).text_frame.paragraphs[0].alignment == PP_ALIGN.RIGHT for r in range(11) for c in range(1, 8))
    bold = lambda r: [run.font.bold for c in range(8) for run in tbl.cell(r, c).text_frame.paragraphs[0].runs]
    assert all(bold(0)) and all(bold(10)) and not any(bold(9))
    assert tbl.cell(10, 0).fill.fore_color.rgb != tbl.cell(8, 0).fill.fore_color.rgb
    widths = [c.width for c in tbl.columns]
    assert widths[0] > widths[7] and abs(sum(widths) - int(D.G.span(1, 12)[1] * 13.333 * 914400)) < 914400 * 0.01  # the grid's twelve columns
    # a table too long for a slide even in small type is continued with its header, the emphasised row where it lands
    long_ = {"layout": "table", "title": "Long", "columns": ["Method", "What it does", "Why"], "emphasis": 13,
             "rows": [[f"M{i}"] + ["a description that takes its room on the slide " * 5] * 2 for i in range(14)]}
    p = D.plan(S.normalize({"slides": [long_]})[0], auto_structure=False)
    assert [x["title"] for x in p] == ["Long", "Long (continued)"] and [len(x["rows"]) for x in p] == [7, 7]
    assert [x["emphasis"] for x in p] == [0, 6] and all(x["columns"] == ["Method", "What it does", "Why"] for x in p)
    for prims in D.render_deck(p, "blueprint"):
        assert _overflow(prims) == []


def test_every_slide_has_a_score_with_its_reasons(data_dir, monkeypatch):
    from research_brain import slides as S, slides_design as D, slides_lint as L
    o, w = S.normalize(BAD)
    p = D.plan(o)
    D.render_deck(p, "lab")
    for s in p:
        q = s["quality"]
        assert set(q) == {"score", "level", "reasons"} and 0 <= q["score"] <= 100
        assert q["level"] == ("good" if q["score"] >= L.GOOD else "fair" if q["score"] >= L.FAIR else "poor")
        assert (q["score"] == 100) == (not q["reasons"] or all("left out" in r for r in q["reasons"]))
    by = {}
    for s in p:
        by.setdefault(s["src"], []).append(s)
    assert by[0][0]["quality"] == {"score": 100, "level": "good", "reasons": []}
    assert by[10][0]["quality"]["level"] != "good" and by[10][0]["quality"]["score"] < by[2][0]["quality"]["score"] < 100
    assert any("Small table text (10.5 pt)" in r for r in by[13][0]["quality"]["reasons"])
    # two columns too full for one slide are continued (repaired, with the reason), not shrunk
    crowded = D.plan({"slides": [{"layout": "two-column", "title": "Crowded", "left": ["a point of several words here"] * 24,
                                  "right": ["another point of several words"] * 24}]}, auto_structure=False)
    D.render_deck(crowded, "lab")
    assert len(crowded) == 2 and crowded[1]["title"] == "Crowded (continued)" and sum(len(c["left"]) for c in crowded) == 24
    assert all(any("continued over 2 slides" in r for r in c["quality"]["reasons"]) and c["quality"]["level"] != "good" for c in crowded)
    assert not any("shrunk to fit" in r for c in crowded for r in c["quality"]["reasons"])
    # text that does not fit even at the smallest size is said, and costs the most
    o, _ = S.normalize({"slides": [{"layout": "process", "title": "Steps", "steps": [
        {"title": "A step with a name", "text": "detail words that go on and on " * 6} for _ in range(7)]}]})
    wordy = D.plan(o, auto_structure=False)
    D.render_deck(wordy, "lab")
    assert any("shrunk to fit" in r for r in wordy[0]["quality"]["reasons"]) and wordy[0]["quality"]["level"] != "good"
    # the preview carries the score inside the planned slides, with what normalize repaired on the slide it was on
    monkeypatch.setattr(S, "has_powerpoint", lambda: False)
    pv = S.api_preview(S.PreviewIn(outline=BAD, template="@lab"))
    assert all("quality" in s for s in pv["planned"])
    mine = {s["src"]: s["quality"]["reasons"] for s in pv["planned"] if s["src"] is not None}
    assert any("say nothing" in r for r in mine[8]) and any("big number was a sentence" in r for r in mine[11])
    assert any("more columns than its rows" in r for r in mine[12])
    # the same deck read twice gives the same scores (a reason is counted once)
    again = S.api_preview(S.PreviewIn(outline=pv["outline"], template="@lab"))
    assert [s["quality"]["score"] for s in again["planned"]][:2] == [s["quality"]["score"] for s in pv["planned"]][:2]


# ---------------------------------------------------------------- the bad outline, all the way
@pytest.mark.parametrize("key", THEMES)
def test_the_bad_outline_becomes_a_deck_without_blanks_or_overflow(data_dir, key):
    from research_brain import slides as S, slides_design as D
    o, w = S.normalize(BAD)
    assert len(o["slides"]) == len(BAD["slides"])
    p = D.plan(o)
    kinds = [(s["src"], s["layout"]) for s in p]
    assert kinds == [(0, "title"), (None, "agenda"), (1, "section"), (2, "bullets"), (6, "statement"), (8, "bullets"),
                     (9, "section"), (10, "bullets"), (10, "bullets"), (11, "statement"), (12, "table"), (13, "table"),
                     (14, "closing")]
    decks = D.render_deck(p, key)
    for s, prims in zip(p, decks):
        assert len(_says(prims)) >= 6, f"slide {s['src']} is blank"       # no blank slide
        assert _overflow(prims) == [], f"slide {s['src']} ({s['layout']})"  # no text overflows
    # one continuation where there were five (and more), each whole point in the notes of the slide it is on
    results = [s for s in p if s["src"] == 10]
    assert [s["title"] for s in results] == ["Results", "Results (continued)"]
    assert results[0]["notes"].startswith("Walk through the runs.")
    for i in range(12):
        full = f"Run {i + 1}: " + SENT.format(i=i + 1)
        assert sum(full in s["notes"] for s in results) == 1
        assert not any(full in _says(prims) for prims in decks)
    assert not any(x in _says(prims).split() for prims in decks for x in ("None", "N/A", "null"))
    setup = next(s for s in p if s["src"] == 2)
    assert setup["bullets"][-1] == "Valve: Opens in 40 microseconds" and setup["notes"] == "Say who built the valve."
    # and the file is the same deck: as many slides, none empty, the cut text in the notes
    raw, _ = S.export(o, "@" + key)
    prs = Presentation(io.BytesIO(raw))
    slides = list(prs.slides)
    assert len(slides) == len(p)
    for sl in slides:
        text = " ".join(sh.text_frame.text for sh in sl.shapes if sh.has_text_frame) + \
            " ".join(c.text for sh in sl.shapes if sh.has_table for r in sh.table.rows for c in r.cells)
        assert len(text.strip()) >= 6
    notes = [sl.notes_slide.notes_text_frame.text if sl.has_notes_slide else "" for sl in slides]
    assert "Run 3: " + SENT.format(i=3) in notes[7] and "Run 9: " + SENT.format(i=9) in notes[8]
    tables = [sh.table for sl in slides for sh in sl.shapes if sh.has_table]
    assert [len(t.columns) for t in tables] == [4, 8]
