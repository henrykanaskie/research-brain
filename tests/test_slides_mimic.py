"""Mimic an old slide deck (app/slides_mimic.py): what is read from it by code, what the AI is told (its structure,
never its words), and that nothing of the old deck's text ends up in the new file. The old deck is built in code
(tests/slides_mimic_fixture.py) with a canary word in every text."""
from __future__ import annotations

import io
import zipfile

import pytest

pytest.importorskip("pptx")
from pptx import Presentation  # noqa: E402

from test_agents import data_dir  # noqa: E402,F401  (fixture)
import slides_mimic_fixture as F  # noqa: E402


def _add(mimic: bool = True, **kw) -> dict:
    from research_brain import slides as S
    return S.add_template(f"{F.FILE_CANARY} status.pptx", F.build(**kw), mimic=mimic)


# ---------------------------------------------------------------- the new file says nothing of the old one
def test_the_fixture_holds_the_canary_where_powerpoint_keeps_text():
    raw = F.build()
    for part in ("docProps/core.xml", "docProps/app.xml", "ppt/presentation.xml", "ppt/slides/slide1.xml",
                 "ppt/notesSlides/notesSlide1.xml"):
        assert part in F.parts_with(raw, F.CANARY), part
    assert "docProps/thumbnail.jpeg" in zipfile.ZipFile(io.BytesIO(raw)).namelist()


def test_a_deck_from_a_template_keeps_no_title_slide_titles_or_thumbnail_of_the_old_file(data_dir):
    from research_brain import slides as S
    t = S.add_template("Old.pptx", F.build())
    raw, _name = S.export(dict(F.NEW), t["id"])
    assert F.parts_with(raw, F.CANARY) == []
    assert F.parts_with(raw, F.YEAR) == []
    names = zipfile.ZipFile(io.BytesIO(raw)).namelist()
    assert not [n for n in names if "thumbnail" in n.lower()]
    prs = Presentation(io.BytesIO(raw))
    cp = prs.core_properties
    assert cp.title == "Thruster campaign status" and cp.author == "" and cp.last_modified_by == ""
    app_xml = zipfile.ZipFile(io.BytesIO(raw)).read("docProps/app.xml").decode()
    assert "TitlesOfParts" not in app_xml and "Company" not in app_xml
    assert "sectionLst" not in zipfile.ZipFile(io.BytesIO(raw)).read("ppt/presentation.xml").decode()
    assert len(prs.slides) >= len(F.NEW["slides"])  # and it still opens, with the new slides


# ---------------------------------------------------------------- what is read from the old deck, by code
def test_the_profile_reads_kinds_order_amounts_and_the_look(data_dir):
    from research_brain import slides as S, slides_mimic as M
    t = _add()
    assert S.default_id() == ""  # given to be mimicked: never the default for new decks
    prof = M.profile(t["id"])
    assert [s["kind"] for s in prof["slides"]] == F.KINDS
    d = prof["deck"]
    assert d["outline"] and d["closing"] and d["sections"] == 2 and d["n"] == 10 and d["backup"] == 0
    assert d["points"] == 4 and 7 <= d["point_words"] <= 9
    gantt = prof["slides"][4]["table"]
    assert gantt["unit"] == "monthly" and gantt["time_cols"] == 6 and gantt["rows"] == 5
    prio = prof["slides"][5]["table"]
    assert prio["cols"] == 4 and prio["rows"] == 6 and prio["priority_col"] == 2
    look = prof["look"]
    assert look["table"]["head_fill"] == "#" + F.HEAD_FILL and look["table"]["head_color"] == "#" + F.HEAD_INK
    assert look["table"]["row1"] == "#" + F.BAND_FILL and look["table"]["row2"] == "#FFFFFF" and look["table"]["banded"]
    assert look["picture"]["caption"] == "below"
    assert all(abs(a - b) < 0.01 for a, b in zip(look["picture"]["box"], F.PIC_BOX))
    (stamp,) = look["stamps"]
    assert stamp["type"] == "pic" and all(abs(a - b) < 0.011 for a, b in zip(stamp["spot"], F.LOGO_BOX))
    assert stamp["on"] == {"title": True, "section": True, "closing": True, "content": True}
    (moved,) = look["moved"].values()  # the title of the slides of points, moved off its layout
    assert "title" in moved and "body" not in moved
    # kept beside the file, and read again only when the file changes
    assert M.profile_path(t["id"]).is_file()
    assert M.profile(t["id"]) == prof
    S._path(t["id"]).write_bytes(F.build(closing=False, logo=False))
    again = M.profile(t["id"])
    assert not again["deck"]["closing"] and "stamps" not in again["look"] and again["deck"]["n"] == 9
    S.remove_template(t["id"])
    assert not M.profile_path(t["id"]).exists() and M.profile(t["id"]) is None


def test_a_deck_without_outline_closing_or_logo_reads_as_such(data_dir):
    from research_brain import slides_mimic as M
    t = _add(logo=False, closing=False, outline=False)
    prof = M.profile(t["id"])
    assert not prof["deck"]["outline"] and not prof["deck"]["closing"] and "stamps" not in prof["look"]
    assert [s["kind"] for s in prof["slides"]] == [k for k in F.KINDS if k not in ("outline", "closing")]


def _deck(build) -> bytes:
    """A small old deck: build(prs, add) adds its slides (add(layout index, title) gives a slide)."""
    from pptx.util import Inches
    prs = Presentation()
    prs.slide_width, prs.slide_height = Inches(13.333), Inches(7.5)

    def add(layout, title):
        s = prs.slides.add_slide(prs.slide_layouts[layout])
        s.shapes.title.text = title
        return s
    build(prs, add)
    buf = io.BytesIO()
    prs.save(buf)
    return buf.getvalue()


def test_a_gantt_chart_drawn_with_shapes_backup_slides_text_boxes_and_a_strip(data_dir):
    from pptx.enum.shapes import MSO_SHAPE
    from pptx.util import Inches
    from research_brain import slides as S, slides_mimic as M

    def build(prs, add):
        add(0, "Review")
        s = add(5, "Plan")  # months as words side by side, bars under them
        for j, m in enumerate(("Q1 2030", "Q2 2030", "Q3 2030", "Q4 2030")):
            s.shapes.add_textbox(Inches(3 + 2.4 * j), Inches(1.8), Inches(2.2), Inches(0.4)).text_frame.text = m
        for i in range(3):
            s.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(3 + i), Inches(2.6 + 0.8 * i), Inches(3), Inches(0.4))
        s = add(5, "Notes in a box")  # written in a text box, not in the layout's own
        tf = s.shapes.add_textbox(Inches(1), Inches(2), Inches(8), Inches(3)).text_frame
        tf.text = "first point of the box"
        for t in ("second point of the box", "third point of the box"):
            tf.add_paragraph().text = t
        s = add(1, "A table as PowerPoint makes it")
        s.shapes.add_table(3, 3, Inches(1), Inches(4), Inches(8), Inches(2)).table.cell(0, 0).text = "Head"
        add(5, "Thank you")
        add(5, "Backup")
        s = add(1, "Extra numbers")
        s.placeholders[1].text = "a detail kept for questions"
        for s in prs.slides:  # a plain strip along the bottom of every slide
            s.shapes.add_shape(MSO_SHAPE.RECTANGLE, 0, Inches(7.2), prs.slide_width, Inches(0.3))

    t = S.add_template("Shapes.pptx", _deck(build), mimic=True)
    prof = M.profile(t["id"])
    kinds = [s["kind"] for s in prof["slides"]]
    assert kinds == ["title", "gantt", "bullets", "table", "closing", "backup", "bullets"]
    g = prof["slides"][1]["table"]
    assert g["unit"] == "quarterly" and g["time_cols"] == 4 and g["rows"] == 3
    assert prof["slides"][2]["points"] == 3
    d = prof["deck"]
    assert d["closing"] and d["backup"] == 1 and d["order"] == kinds[:6] and d["talk"] == 5
    note = M.note(prof)
    listed = note.split("Its slides, in order:")[1].split(".")[0]
    assert "gantt chart (3 rows, 4 columns of quarterly steps)" in note and "5 closing" in listed and "backup" not in listed
    assert "2030" not in note
    # PowerPoint's own table style, read from the table's switches: the accent as the header, rows in two tints
    st = prof["look"]["table"]
    assert st["builtin"] and st["head_color"] == "#FFFFFF" and st["head_fill"] not in (st["row1"], st["row2"]) and st["row1"] != st["row2"]
    # the strip: a plain shape at the same place on every slide, kept on the new slides
    (strip,) = prof["look"]["stamps"]
    assert strip["type"] == "shape"
    o, _w = S.normalize({**F.NEW, "template": t["id"], "mimic": t["id"]})
    raw, _name = S.export(o, "")
    prs = Presentation(io.BytesIO(raw))
    for slide in prs.slides:
        strips = [x for x in slide.shapes if x.name == "Strip"]
        assert len(strips) == 1 and abs(strips[0].top - Inches(7.2)) < 2000 and not strips[0].text_frame.text
        assert len({x.shape_id for x in slide.shapes}) == len(list(slide.shapes))
    for word in ("Notes in a box", "Thank you", "Extra numbers", "Q1 2030", "point of the box", "PowerPoint makes it"):
        assert F.parts_with(raw, word) == [], word


def test_time_units_and_priority_words():
    from research_brain import slides_mimic as M
    for text, unit in (("Jan", "monthly"), ("March 2026", "monthly"), ("Sep '25", "monthly"), ("W12", "weekly"), ("Week 3", "weekly"),
                       ("CW 40", "weekly"), ("Q3", "quarterly"), ("Q1 2027", "quarterly"), ("2027", "yearly"), ("FY2026", "yearly"),
                       ("3/14", "dated"), ("14 Mar", "dated"), ("2026-03-14", "dated")):
        assert M.unit_of(text) == unit, text
    for text in ("Task", "Owner", "March of the penguins", "", "12", "Mayor", "Q5"):
        assert M.unit_of(text) is None, text
    assert all(M.is_priority(x) for x in ("High", "medium", "LOW", "P0", "p3", "Critical"))
    assert not any(M.is_priority(x) for x in ("Highway", "Open", "", "Done", "P9"))


def test_a_hostile_or_broken_deck_is_refused_or_read_within_bounds(data_dir):
    from research_brain import slides as S, slides_mimic as M
    for raw in (b"not a zip", b"PK\x03\x04 broken"):
        with pytest.raises(S.OutlineError):
            S.add_template("bad.pptx", raw, mimic=True)
    assert M.profile("../../etc/passwd") is None and M.profile("nope") is None
    assert M.summary("nope") is None


# ---------------------------------------------------------------- what the AI is told: structure, never words
def _no_old_words(text: str) -> None:
    low = text.lower()
    for word in (F.CANARY, F.YEAR, F.LAYOUT_CANARY, F.FILE_CANARY):
        assert word.lower() not in low, word
    for month in F.MONTHS:  # the old dates
        assert f"{month} " not in text and f"{month}," not in text, month
    for name in ("Ana", "Seal leak", "Section Header", "Title Slide", "Title and Content", "walrus-status"):
        assert name not in text, name


def test_the_note_holds_kinds_and_counts_and_no_word_of_the_old_deck(data_dir):
    from research_brain import slides_mimic as M
    t = _add()
    prof = M.profile(t["id"])
    note = M.note(prof)
    _no_old_words(note)
    for said in ("1 title", "2 outline", "5 gantt chart (5 rows, 6 columns of monthly steps)", "6 priority table (4 columns, 6 rows)",
                 "7 figure with a caption", "10 closing", "4 points of about 8 words", "about 10 slides"):
        assert said in note, said
    assert "—" not in note and "–" not in note
    assert "about 10 slides" not in M.note(prof, question="mimic it in 6 slides")  # the user's words win
    lite = M.note(prof, "lite")  # a small local model: the order of kinds only
    _no_old_words(lite)
    assert "title, agenda, section, bullets, timeline, table, figure, section, bullets, closing" in lite and len(lite) < 400
    shared = M.note(prof, share=True)  # your choice for this deck: its slide titles and table headings too
    assert f'4 "What we finished {F.CANARY}"' in shared and f"Item {F.CANARY} | Owner {F.CANARY}" in shared
    assert "Speaker note" not in shared and "Seal leak" not in shared and F.YEAR not in shared and F.LAYOUT_CANARY not in shared


def test_a_long_old_deck_is_followed_for_twenty_content_slides(data_dir):
    from research_brain import slides_mimic as M
    prof = {"slides": [{"kind": "title", "title": ""}] + [{"kind": "bullets", "points": 3, "title": ""}] * 30 + [{"kind": "closing", "title": ""}]
            + [{"kind": "backup", "title": ""}, {"kind": "bullets", "backup": True, "title": ""}],
            "deck": {"title_words": 3, "points": 3, "point_words": 6}}
    kept, cut = M.kept_order(prof)
    assert cut and len(kept) == 22 and kept[-1]["kind"] == "closing" and all(s["kind"] != "backup" for s in kept)
    assert "at most 20 content slides" in M.note(prof)


def test_a_deck_is_meant_by_its_name_only_when_the_question_asks_to_mimic(data_dir):
    from research_brain import slides as S, slides_mimic as M
    t = S.add_template("Q3 review.pptx", F.build(), mimic=True)
    other = S.add_template("Lab.pptx", F.build(), mimic=True)
    assert M.named("mimic my Q3 review deck with our new results") == t["id"]
    assert M.named("a status update in the style of the q3 review") == t["id"]
    assert M.named("make the slides look like Lab") == other["id"]
    for q in ("what did the Q3 review say about the seal?", "our lab works on thrusters", "mimic the reviewer's tone", "",
              "does this match the Q3 review numbers?", "based on the Q3 review, what is late?"):
        assert M.named(q) == "", q


@pytest.fixture()
def server(tmp_path, monkeypatch, data_dir):
    from rb_app import load_server
    srv = load_server(monkeypatch, tmp_path, RB_MEMORY_WATCH="0", RB_WATCH="0")
    from fastapi.testclient import TestClient
    with TestClient(srv.app) as c:
        yield srv, c


def _upload(c, mimic=1, name=None):
    r = c.post(f"/api/slides/templates?mimic={mimic}",
               files={"file": (name or f"{F.FILE_CANARY} status.pptx", F.build(), "application/octet-stream")})
    assert r.status_code == 200, r.text
    return r.json()


def test_the_whole_prompt_of_a_chat_that_mimics_a_deck_has_no_word_of_it(server, monkeypatch):
    import json
    srv, c = server
    from rb_app import add_paper
    add_paper(c, "Breathing mode in Hall thrusters", "An ionisation instability at 10 to 30 kHz.")
    t = _upload(c)
    tid = t["id"]
    assert t["mimic"]["slides"] == 10 and t["mimic"]["share"] is False and t["mimic"]["logo"] is True
    assert c.get("/api/slides/templates").json()["default"] == ""
    got = c.get(f"/api/slides/templates/{tid}/profile").json()
    assert got["order"] == F.KINDS and got["name"] == f"{F.FILE_CANARY} status"
    _no_old_words(json.dumps({k: v for k, v in got.items() if k not in ("name", "id")}))
    assert c.get("/api/slides/templates/nope/profile").status_code == 404
    seen = []
    answer = "Here is the deck.\n\n```slides\n" + json.dumps(F.NEW) + "\n```\n"

    def fake(instruction, context):
        seen.append(instruction + "\n" + context)
        return answer
    monkeypatch.setattr(srv.claude_cli, "_fake", fake)
    r = c.post("/api/chat", json={"question": "a status update from what we did here", "mimic": tid})
    assert r.status_code == 200, r.text
    out = r.json()
    assert seen and "the user gave an old slide deck to mimic" in seen[-1]  # and it counted as picking Slides
    assert "5 gantt chart" in seen[-1]
    for prompt in seen:
        _no_old_words(prompt)
    assert out["mimic"] == {"id": tid, "name": f"{F.FILE_CANARY} status", "shared_titles": False}
    assert "_mimic" not in out
    block = json.loads(out["answer"].split("```slides\n", 1)[1].split("\n```", 1)[0])
    assert block["template"] == tid and block["mimic"] == tid
    # the switch, per deck: its slide titles and table headings go along, through the same privacy check
    assert c.put(f"/api/slides/templates/{tid}/share", json={"on": True}).json() == {"id": tid, "share": True}
    assert c.put("/api/slides/templates/nope/share", json={"on": True}).status_code == 404
    seen.clear()
    r = c.post("/api/chat", json={"question": "a status update from what we did here", "mimic": tid})
    assert r.status_code == 200 and r.json()["mimic"]["shared_titles"] is True
    assert f'"Schedule {F.CANARY}"' in seen[-1] and "Speaker note" not in seen[-1] and F.LAYOUT_CANARY not in seen[-1]
    assert F.YEAR not in seen[-1] and "Seal leak" not in seen[-1]
    c.put(f"/api/slides/templates/{tid}/share", json={"on": False})
    # by name, in words; and a question that mimics nothing is as before
    seen.clear()
    r = c.post("/api/chat", json={"question": f"mimic my {F.FILE_CANARY} status deck for this month's update"})
    assert r.json()["mimic"]["id"] == tid and "5 gantt chart" in seen[-1]
    seen.clear()
    r = c.post("/api/chat", json={"question": "what is a breathing mode?"})
    assert "mimic" not in r.json() and "old slide deck" not in seen[-1]


def test_shared_titles_that_copy_a_private_note_are_stopped_by_the_privacy_check(server, monkeypatch):
    """The shared titles are part of the prompt, so the check every prompt passes covers them: an old deck whose
    slide titles are sentences of one of your private notes is not sent to a hosted AI, and without the switch the
    same deck is mimicked with nothing of the note in the prompt."""
    srv, c = server
    from rb_app import add_note, add_paper
    add_paper(c, "Breathing mode in Hall thrusters", "An ionisation instability at 10 to 30 kHz.")
    lines = ["the heron committee will cut our beam time allocation in half next spring",
             "nobody outside the group knows the cathode supplier is leaving the market soon",
             "we plan to move the whole campaign to the larger chamber before the audit"]
    nid = add_note(c, type="note", title="Plans nobody should see", body=". ".join(lines) + ".")
    assert c.post(f"/api/notes/{nid}/privacy", json={"private": True}).status_code == 200
    prs = Presentation()
    for i, line in enumerate(lines + lines):
        s = prs.slides.add_slide(prs.slide_layouts[0 if i == 0 else 1])
        s.shapes.title.text = line
    buf = io.BytesIO()
    prs.save(buf)
    r = c.post("/api/slides/templates?mimic=1", files={"file": ("Old plans.pptx", buf.getvalue(), "application/octet-stream")})
    tid = r.json()["id"]
    sent = []
    monkeypatch.setattr(srv.claude_cli, "_fake", lambda i, ctx: sent.append(i + ctx) or "ok")
    r = c.post("/api/chat", json={"question": "a status update", "mimic": tid})
    assert r.status_code == 200 and sent and not any("heron committee" in x for x in sent)
    c.put(f"/api/slides/templates/{tid}/share", json={"on": True})
    sent.clear()
    r = c.post("/api/chat", json={"question": "a status update", "mimic": tid})
    assert not any("heron committee" in x for x in sent)
    assert r.status_code != 200 and "private" in r.text.lower()


# ---------------------------------------------------------------- the new deck
def _made(tid: str, outline: dict | None = None):
    from research_brain import slides as S
    o, _w = S.normalize({**(outline or F.NEW), "template": tid, "mimic": tid})
    raw, _name = S.export(o, "")
    return o, raw, Presentation(io.BytesIO(raw))


def test_the_new_deck_has_the_old_order_logo_table_style_and_none_of_its_words(data_dir):
    from research_brain import slides as S, slides_design as D
    t = _add()
    o, raw, prs = _made(t["id"])
    assert F.parts_with(raw, F.CANARY) == [] and F.parts_with(raw, F.YEAR) == []
    planned = D.plan(o)
    # an outline and a closing slide, as the old deck has (the new outline wrote neither)
    assert [p["layout"] for p in planned] == ["title", "agenda", "section", "bullets", "timeline", "table", "section", "bullets", "closing"]
    sw, sh = prs.slide_width, prs.slide_height
    for slide in prs.slides:  # the pasted logo on every slide, where it was
        logos = [s for s in slide.shapes if s.shape_type == 13 and s.name == "Logo"]
        assert len(logos) == 1
        got = (logos[0].left / sw, logos[0].top / sh, logos[0].width / sw, logos[0].height / sh)
        assert all(abs(a - b) < 0.005 for a, b in zip(got, F.LOGO_BOX))
    # the table in the old deck's style, its priority column in the levels' colours
    table = next(s for s in prs.slides[5].shapes if s.has_table).table
    fill = lambda r, c: str(table.cell(r, c).fill.fore_color.rgb)
    assert fill(0, 0) == F.HEAD_FILL and fill(1, 0) == F.BAND_FILL and fill(2, 0) == "FFFFFF"
    assert [fill(r, 2) for r in (1, 2, 3)] == ["C62828", "F2A900", "2E7D32"]
    assert str(table.cell(0, 0).text_frame.paragraphs[0].runs[0].font.color.rgb) == F.HEAD_INK
    # the moved title box of the slides of points
    title = prs.slides[3].shapes.title
    assert abs(title.left / sw - 0.05) < 0.005 and abs(title.top / sh - 0.03) < 0.005
    assert S.default_id() == ""  # your default is untouched


def test_without_an_outline_or_closing_slide_in_the_old_deck_none_is_added(data_dir):
    from research_brain import slides_design as D
    t = _add(closing=False, outline=False)
    o, _raw, prs = _made(t["id"])
    assert [p["layout"] for p in D.plan(o)] == ["title", "section", "bullets", "timeline", "table", "section", "bullets"]
    assert len(prs.slides) == 7
    # the same outline that mimics nothing gets the app's usual beginning and end
    plain = {k: v for k, v in o.items() if k != "mimic"}
    assert [p["layout"] for p in D.plan(plain)][-1] == "closing"


def test_a_slide_much_fuller_than_the_old_decks_is_flagged_not_cut(data_dir):
    from research_brain import slides as S, slides_design as D
    t = _add()
    long = {"layout": "bullets", "title": "Too much", "bullets": [f"point {i} " + "word " * 12 for i in range(6)]}
    o, _w = S.normalize({"title": "T", "template": t["id"], "mimic": t["id"], "slides": [F.NEW["slides"][0], long, F.NEW["slides"][2]]})
    planned = D.plan(o)
    full = next(p for p in planned if p.get("title") == "Too much")
    assert any("old deck" in r for r in full["quality"]["reasons"])
    assert len(full["bullets"]) == 6
    ok = next(p for p in planned if p.get("title") == "Done since last time")
    assert not any("old deck" in r for r in ok.get("quality", {}).get("reasons", []))


# ---------------------------------------------------------------- gantt bars and the priority column, in any theme
def test_gantt_bars_are_as_long_as_their_dates():
    from research_brain import slides as S, slides_design as D
    o, w = S.normalize({"title": "Plan", "as_is": True, "slides": [{"layout": "gantt", "title": "Schedule", "events": [
        {"title": "Build", "start": "2026-01-01", "end": "2026-01-31"},
        {"title": "Test", "date": "2026-02-01", "end": "2026-03-31"},
        {"title": "Ship", "date": "2026-04-15"},
        {"title": "Docs", "date": "Feb 2026", "end": "Mar 2026", "row": "Writing"},
        {"title": "Paper", "date": "2026-04-01", "end": "2026-04-30", "row": "Writing"}]}]})
    assert not w
    s = o["slides"][0]
    assert s["layout"] == "timeline" and s["events"][0] == {"date": "2026-01-01", "title": "Build", "text": "", "end": "2026-01-31"}
    assert s["events"][3]["row"] == "Writing"
    for theme in ("lab", "minimal"):
        prims = D.render(D.plan(o, auto_structure=False)[0], theme)
        bars = [p for p in prims if p.get("role") == "gantt-bar"]
        assert len(bars) == 4 and len([p for p in prims if p.get("role") == "gantt-milestone"]) == 1
        build, test, docs, paper = bars
        assert abs(test["w"] / build["w"] - 59 / 30) < 0.08          # 59 days against 30
        assert abs(docs["x"] - test["x"]) < 0.002 and abs(docs["w"] - test["w"]) < 0.004  # "Feb 2026" to "Mar 2026": whole months
        assert docs["y"] == paper["y"] and docs["y"] > test["y"] > build["y"]         # one line for a row
        assert build["x"] + build["w"] <= test["x"] + 0.004
        labels = [p["paras"][0]["text"] if "text" in p["paras"][0] else "" for p in prims if p.get("role") == "gantt-label"]
        assert len(labels) == 4
        assert all(0 <= p["x"] and p["x"] + p["w"] <= 1.0 for p in bars)
    # dated points without an end are the timeline they always were
    o2, _ = S.normalize({"title": "Plan", "as_is": True, "slides": [{"layout": "timeline", "title": "Dates", "events": [
        {"title": "A", "date": "2026-01-01"}, {"title": "B", "date": "2026-02-01"}, {"title": "C", "date": "2026-03-01", "end": "2026-03-05"}]}]})
    prims = D.render(D.plan(o2, auto_structure=False)[0], "lab")
    assert not [p for p in prims if p.get("role") == "gantt-bar"] and [p for p in prims if p.get("role") == "event"]


def test_today_is_marked_on_a_gantt_chart():
    from research_brain import slides as S, slides_design as D
    o, _ = S.normalize({"title": "Plan", "as_is": True, "slides": [{"layout": "timeline", "title": "S", "today": "2026-02-10", "events": [
        {"title": "Build", "date": "2026-01-01", "end": "2026-01-31"}, {"title": "Test", "date": "2026-02-01", "end": "2026-03-31"}]}]})
    prims = D.render(D.plan(o, auto_structure=False)[0], "lab")
    (line,) = [p for p in prims if p.get("role") == "today"]
    test = [p for p in prims if p.get("role") == "gantt-bar"][1]
    assert test["x"] < line["x1"] < test["x"] + test["w"]
    assert [p for p in prims if p.get("role") == "today-tag"]


def test_a_priority_column_is_coloured_by_level():
    from research_brain import slides_gantt as Gn, slides as S, slides_design as D
    cols, rows = ["Item", "Priority", "Owner"], [["a", "High", "x"], ["b", "medium", "y"], ["c", "P3", "z"]]
    assert Gn.priority_column(cols, rows) == 1
    cells = Gn.priority_cells(cols, rows)
    assert cells == {"1_1": {"fill": "#C62828", "color": "#FFFFFF"}, "2_1": {"fill": "#F2A900", "color": "#1A1A1A"},
                     "3_1": {"fill": "#2E7D32", "color": "#FFFFFF"}}
    assert Gn.priority_cells(["Item", "Value"], [["a", "12"], ["b", "High"]]) == {}      # not a column of levels
    assert Gn.priority_cells(["Risk", "Note"], [["High", "x"], ["Low", "High"]], "Risk").keys() == {"1_0", "2_0"}
    o, _ = S.normalize({"title": "T", "as_is": True, "slides": [{"layout": "table", "title": "Open", "columns": cols, "rows": rows}]})
    (table,) = [p for p in D.render(D.plan(o, auto_structure=False)[0], "lab") if p.get("type") == "table"]
    assert table["cells"] == cells
    plain, _ = S.normalize({"title": "T", "as_is": True, "slides": [{"layout": "table", "title": "N", "columns": ["A", "B"], "rows": [["1", "2"], ["3", "4"]]}]})
    assert "cells" not in [p for p in D.render(D.plan(plain, auto_structure=False)[0], "lab") if p.get("type") == "table"][0]
    # in the file and in the PDF as on the page
    raw, _name = S.export(o, "@lab")
    tb = next(s for s in Presentation(io.BytesIO(raw)).slides[0].shapes if s.has_table).table
    assert [str(tb.cell(r, 1).fill.fore_color.rgb) for r in (1, 2, 3)] == ["C62828", "F2A900", "2E7D32"]
    from research_brain import slides_pdf as P
    pdf, _notes = P.deck_pdf(S.preview(o, "@lab", 0, [], ""))
    assert pdf.startswith(b"%PDF")


def test_points_stay_points_when_the_old_deck_has_no_such_kind(data_dir):
    from research_brain import slides as S, slides_design as D
    steps = {"layout": "bullets", "title": "Next steps", "bullets": ["Fix the gauge", "Fit the probe tip", "Add the tests"]}
    plain, _w = S.normalize({"title": "T", "slides": [steps]})
    assert [p["layout"] for p in D.plan(plain, auto_structure=False)] == ["process"]
    t = S.add_template("Old status.pptx", F.build(), mimic=True)
    o, _w = S.normalize({"title": "T", "template": t["id"], "mimic": t["id"], "slides": [steps]})
    assert [p["layout"] for p in D.plan(o, auto_structure=False)] == ["bullets"]
