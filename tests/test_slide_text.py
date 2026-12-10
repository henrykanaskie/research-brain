"""Slides from the chat with no AI ("turn this chart into a slide") and the user's fonts and sizes in a deck
("titles in Georgia 36 pt"): app/slides_convert.py, app/slidetype.py, app/slides.py."""
import io
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_agents import data_dir  # noqa: E402,F401  (fixture)

from research_brain import slides as S, slides_convert as C, slidetype as T  # noqa: E402

CHART = '```chart\n{"title": "Thrust vs power", "data": {"values": [{"p": 1, "t": 50}, {"p": 2, "t": 90}]}, "mark": "line", "encoding": {"x": {"field": "p"}, "y": {"field": "t"}}}\n```'
TABLE = "### Yields by method\n\n| Method | Yield | n |\n|---|---|---|\n| Flow | 82% | 3 |\n| Batch | 64% | 3 |\n"
MSGS = [{"content": "First.\n\n" + CHART + "\n\nAnd:\n\n" + TABLE}]


# ---------------------------------------------------------------- reading what the user said
@pytest.mark.parametrize("q,want", [
    ("titles in Georgia 36 pt", {"heading": {"font": "Georgia", "size": 36.0}, "title": {"font": "Georgia"}}),
    ("make the body 20 point", {"body": {"size": 20.0}}),
    ("captions smaller", {"caption": {"scale": 0.87}}),
    ("use Calibri everywhere", {"all": {"font": "Calibri"}}),
    ("footer 10pt", {"footer": {"size": 10.0}}),
    ("bigger headings", {"heading": {"scale": 1.15}}),
    ("make the title slide 60pt, subtitles 24 pt", {"title": {"size": 60.0}, "subtitle": {"size": 24.0}}),
    ("headings bold, body not bold", {"heading": {"bold": True}, "body": {"bold": False}}),
    ("Use Times New Roman for everything, body at 18pt", {"all": {"font": "Times New Roman"}, "body": {"size": 18.0}}),
])
def test_type_phrases_are_read_without_an_ai(q, want):
    r = T.request(q)
    assert r and r["type"] == want, (q, r)


@pytest.mark.parametrize("q", ["what font size should titles be?", "add a slide about methods in Georgia",
                               "how does the pipeline work", "make headings 2 times bigger and add the error bars",
                               "Compare the two thrusters", "make the chart labels bigger", "make it bold",
                               "make the figure font Georgia", "make the axis labels 12 pt on the slide"])
def test_other_messages_go_to_the_ai(q):
    assert T.request(q) is None, q


def test_two_times_is_not_the_times_font_and_changes_build_on_the_current_ones():
    r = T.request("make headings 2 times bigger")
    assert r["type"] == {"heading": {"scale": 2.0}}
    r2 = T.request("captions 9 pt", r["type"])
    assert r2["type"] == {"heading": {"scale": 2.0}, "caption": {"size": 9.0}}
    assert T.request("sans serif titles from now on")["default"] is True


def test_type_from_an_ai_or_a_hand_edit_is_checked():
    t = T.sanitize({"heading": {"font": "Georgia<script>", "size": 999, "bold": "yes"}, "body": {"size": 20, "scale": 2},
                    "nonsense": {"size": 3}, "all": {"size": 30, "font": "Arial"}, "caption": {"color": "red"}})
    assert t == {"heading": {"size": 120.0}, "body": {"size": 20.0}, "all": {"font": "Arial"}}


# ---------------------------------------------------------------- kept in the outline, drawn and saved at that size
def _deck(typ):
    o, _ = S.normalize({"title": "Flow pulsing", "type": typ, "slides": [
        {"layout": "bullets", "title": "Breathing-mode control", "bullets": ["Oscillation limits lifetime", "Pulsing damps it", "It is cheap to add", "It scales with power", "Sources"], "cite": ["Smith 2021"]},
        {"layout": "table", "title": "Results", "columns": ["Gas", "Thrust"], "rows": [["Xe", "82"], ["Kr", "70"]], "caption": "Measured at 1.5 kW"}]})
    return o


def _texts(prims):
    for p in prims or []:
        if p.get("type") == "text":
            for q in p["paras"]:
                yield q


def test_the_outline_keeps_the_type_and_the_preview_draws_it(data_dir):
    o = _deck({"heading": {"font": "Georgia", "size": 36}, "body": {"size": 20}, "caption": {"scale": 0.8}, "footer": {"size": 8}, "table": {"size": 13}})
    assert o["type"]["heading"] == {"font": "Georgia", "size": 36.0}
    assert json.loads(S.dumps(o))["type"] == o["type"]
    pv = S.preview(o, "@lab", 0)
    paras = {q["text"]: q for pr in pv["prims"] for q in _texts(pr)}
    assert paras["Breathing-mode control"]["font"] == "Georgia" and paras["Breathing-mode control"]["size"] == 36.0
    assert paras["Oscillation limits lifetime"]["size"] == 20.0
    assert paras["Smith 2021"]["size"] == 8.0
    assert paras["Measured at 1.5 kW"]["size"] == 9.6  # the scale's caption size, 12, x 0.8
    tab = next(p for pr in pv["prims"] for p in pr or [] if p.get("type") == "table")
    assert tab["size"] == 13.0
    assert pv["type"] == o["type"] and "Georgia" in pv["fonts"]


def test_the_pptx_has_the_users_fonts_and_sizes(data_dir):
    from pptx import Presentation
    o = _deck({"heading": {"font": "Georgia", "size": 36}, "body": {"size": 20, "font": "Verdana"}})
    raw, _ = S.export(o, "@lab", {})
    import slidefile
    prs = Presentation(io.BytesIO(raw))
    runs = {r["text"]: r for r in slidefile.runs(prs)}  # as PowerPoint reads them (a placeholder's text takes its type from its layout)
    assert runs["Breathing-mode control"]["font"] == "Georgia" and runs["Breathing-mode control"]["size"] == 36
    assert runs["Oscillation limits lifetime"]["font"] == "Verdana" and runs["Oscillation limits lifetime"]["size"] == 20
    assert runs["Breathing-mode control"]["ph"] in ("title", "ctrTitle") and runs["Oscillation limits lifetime"]["ph"] == "body"


def test_text_too_long_at_the_asked_size_is_kept_and_reported(data_dir):
    o = _deck({"body": {"size": 60}})
    pv = S.preview(o, "@lab", 0)
    longs = [p for p in pv["planned"] if p.get("too_long")]
    assert longs and "body" in longs[0]["too_long"]
    paras = {q["text"]: q for pr in pv["prims"] for q in _texts(pr)}
    assert paras["Oscillation limits lifetime"]["size"] == 60.0  # never shrunk below what was asked


def test_your_style_type_is_the_default_under_a_decks_own(data_dir):
    S.save_style({"type": {"heading": {"font": "Cambria", "size": 30}, "body": {"size": 18}}})
    o = _deck({"heading": {"size": 40}})
    assert S.deck_type(o) == {"heading": {"font": "Cambria", "size": 40.0}, "body": {"size": 18.0}}
    S.save_style({"type": {}})


def test_a_template_deck_gets_the_type_on_its_own_boxes(data_dir):
    from pptx import Presentation
    from test_slides import _template  # a small .pptx template
    t = S.add_template("Lab.pptx", _template())
    o = _deck({"heading": {"font": "Georgia", "size": 34}, "body": {"size": 19}})
    raw, _ = S.export(o, t["id"], {})
    found = {}
    for sl in Presentation(io.BytesIO(raw)).slides:
        for sh in sl.shapes:
            if sh.has_text_frame:
                for p in sh.text_frame.paragraphs:
                    for r in p.runs:
                        found[r.text] = r.font
    assert found["Breathing-mode control"].name == "Georgia" and found["Breathing-mode control"].size.pt == 34


# ---------------------------------------------------------------- a figure or table already in the chat, as a slide
def test_a_chart_becomes_a_slide_with_the_chart_itself():
    msgs = [{**MSGS[0], "i": 3}]
    r = C.build("turn this chart into a slide", msgs)
    assert r and r["slides"] == 1
    # the new answer is just the deck: the chart stays in its own answer and the deck points at it (no second copy)
    assert "```chart" not in r["content"]
    outline = json.loads(r["content"].split("```slides\n")[1].split("\n```")[0])
    assert outline["as_is"] is True and outline["slides"] == [{"layout": "figure", "title": "Thrust vs power", "figure": 1}]
    src = CHART.split("\n", 1)[1].rsplit("\n```", 1)[0]
    assert outline["figures_from"] == [{"mi": 3, "k": 0, "lang": "chart", "src": src}]
    o, _ = S.normalize(outline)  # kept when the page reads the deck back
    assert o["figures_from"] == outline["figures_from"]


def test_which_figure_of_an_answer_a_slide_points_at():
    two = [{"content": CHART + "\n\nThen:\n\n" + CHART.replace("Thrust vs power", "Efficiency"), "i": 5}]
    o = json.loads(C.build("turn the last chart into a slide", two)["content"].split("```slides\n")[1].split("\n```")[0])
    assert [(r["mi"], r["k"]) for r in o["figures_from"]] == [(5, 1)] and "Efficiency" in o["figures_from"][0]["src"]
    o = json.loads(C.build("put both charts on slides", two)["content"].split("```slides\n")[1].split("\n```")[0])
    assert [(r["mi"], r["k"]) for r in o["figures_from"]] == [(5, 0), (5, 1)]
    assert [s["figure"] for s in o["slides"]] == [1, 2]


def test_figures_from_is_read_strictly():
    assert S.figures_from([{"mi": "2", "k": 1, "lang": "CHART", "src": "{}"}, {"src": ""}, "x", {"mi": 1}]) == \
        [{"mi": 2, "k": 1, "lang": "chart", "src": "{}"}]
    assert S.figures_from(None) == []


def test_a_table_becomes_a_table_slide_and_nothing_is_added_around_it(data_dir):
    r = C.build("make that table a slide", MSGS)
    outline = json.loads(r["content"].split("```slides\n")[1].split("\n```")[0])
    s = outline["slides"][0]
    assert s["layout"] == "table" and s["title"] == "Yields by method" and s["columns"] == ["Method", "Yield", "n"]
    assert s["rows"] == [["Flow", "82%", "3"], ["Batch", "64%", "3"]]
    o, _ = S.normalize(outline)
    assert [p["layout"] for p in S.preview(o, "@lab", 0)["planned"]] == ["table"]  # no title or closing slide


def test_both_figures_and_the_slides_pick_with_only_a_pointer():
    two = [{"content": CHART + "\n\n" + CHART.replace("Thrust vs power", "Efficiency")}]
    assert C.build("put both charts on slides", two)["slides"] == 2
    assert C.build("this chart", MSGS, make="slides")["slides"] == 1
    assert C.build("this chart", MSGS) is None  # not a conversion without the pick


@pytest.mark.parametrize("q", ["turn the results into slides", "make your last answer into slides",
                               "make this chart into a slide and add the error bars", "make me a 10 minute talk",
                               "turn this chart into a slide about thruster physics for undergraduates"])
def test_anything_that_needs_writing_goes_to_the_ai(q):
    assert C.build(q, MSGS) is None, q


def test_no_figure_or_table_in_the_chat_goes_to_the_ai():
    assert C.build("turn this chart into a slide", [{"content": "Just words."}]) is None


def test_the_endpoints(data_dir):
    assert S.api_convert(S.ConvertIn(text="make the table into a slide", messages=MSGS))["slides"] == 1
    assert S.api_convert(S.ConvertIn(text="hello", messages=MSGS)) == {}
    assert S.api_type(S.TypeIn(text="footer 9 pt", current={"body": {"size": 20}}))["type"] == {"body": {"size": 20.0}, "footer": {"size": 9.0}}
    assert S.api_type(S.TypeIn(text="what is a slide?")) == {}
