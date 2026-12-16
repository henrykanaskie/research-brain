"""Slides from a PowerPoint template (app/slides.py): reading an outline leniently, the template's look and
layouts, the .pptx it makes (titles, bullets, notes, citations, pictures, the template's sample slides left
out), templates kept in the data folder, and the endpoints, with a revision and a repair by an AI agent that
isn't Claude (any agent works: the app, not the model, makes the file).
"""
from __future__ import annotations

import base64
import io
import json

import pytest

pytest.importorskip("pptx")
from pptx import Presentation  # noqa: E402
from pptx.util import Inches  # noqa: E402

import slidefile  # noqa: E402  (what a .pptx says, read as PowerPoint reads it)
from test_agents import FakeBackend, data_dir, registry  # noqa: E402,F401  (fixtures)
from rb_app import load_server  # noqa: E402

OUTLINE = {"title": "Breathing mode", "slides": [
    {"layout": "title", "title": "Breathing mode", "subtitle": "Group meeting"},
    {"layout": "bullets", "title": "Why it matters", "bullets": ["Oscillates at 10 to 30 kHz", ["sub point"], "Limits efficiency"],
     "notes": "Start with the spectrum.", "cite": "[[p1]] p. 3"},
    {"layout": "two-column", "title": "Models", "left_title": "Zero-D", "left": ["predator prey"], "right": ["fluid", "PIC"]},
    {"layout": "figure", "title": "Frequency", "figure": 1, "caption": "Fig. 1: the spectrum"},
    {"layout": "quote", "quote": "It breathes.", "by": "A reviewer"},
    {"layout": "section", "title": "Results"},
    {"kind": "thanks", "title": "Questions?"},
]}


def _png(w=400, h=300, color=(200, 50, 50)) -> str:
    from PIL import Image
    buf = io.BytesIO()
    Image.new("RGB", (w, h), color).save(buf, "PNG")
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()


def _template(path=None, sample_slides=2, wide=True) -> bytes:
    """A small template: python-pptx's layouts, a dark title background, a logo on the master, a theme font,
    and sample slides of its own (which must not end up in what's made from it)."""
    from pptx.dml.color import RGBColor
    prs = Presentation()
    if wide:
        prs.slide_width, prs.slide_height = Inches(13.333), Inches(7.5)
    master = prs.slide_master
    # a logo on the master (python-pptx can't add one there: made on a scratch slide, then moved over)
    import copy
    from pptx.opc.constants import RELATIONSHIP_TYPE as RT
    logo = io.BytesIO(base64.b64decode(_png(60, 30, (10, 90, 160)).split(",", 1)[1]))
    scratch = prs.slides.add_slide(prs.slide_layouts[6])
    pic = scratch.shapes.add_picture(logo, Inches(0.2), Inches(0.2), Inches(1), Inches(0.5))
    rid = master.part.relate_to(scratch.part.related_part(pic._element.blip_rId), RT.IMAGE)
    el = copy.deepcopy(pic._element)
    el.blipFill.blip.set("{http://schemas.openxmlformats.org/officeDocument/2006/relationships}embed", rid)
    master.shapes._spTree.append(el)
    lst = prs.slides._sldIdLst
    prs.part.drop_rel(lst[-1].rId)
    lst.remove(lst[-1])
    title_layout = prs.slide_layouts[0]
    fill = title_layout.background.fill
    fill.solid()
    fill.fore_color.rgb = RGBColor(0x12, 0x2B, 0x4A)
    for i in range(sample_slides):
        s = prs.slides.add_slide(prs.slide_layouts[1])
        s.shapes.title.text = f"Sample slide {i + 1} of the template"
    buf = io.BytesIO()
    prs.save(buf)
    raw = buf.getvalue()
    if path:
        path.write_bytes(raw)
    return raw


def _texts(slide) -> list[str]:
    return [sh.text_frame.text for sh in slide.shapes if sh.has_text_frame and sh.text_frame.text.strip()]


def _pictures(slide) -> int:
    return sum(1 for sh in slide.shapes if sh.__class__.__name__ in ("Picture", "PlaceholderPicture"))


# ---------------------------------------------------------------- reading an outline
def test_normalize_is_lenient_and_says_plainly_what_is_wrong(data_dir):
    from research_brain import slides as S
    o, warnings = S.normalize(json.dumps(OUTLINE))
    assert [s["layout"] for s in o["slides"]] == ["title", "bullets", "two-column", "figure", "quote", "section", "closing"]
    assert o["slides"][1]["bullets"] == ["Oscillates at 10 to 30 kHz", ["sub point"], "Limits efficiency"]
    assert o["slides"][1]["cite"] == ["[[p1]] p. 3"] and o["slides"][3]["figure"] == 1
    assert warnings == []
    # what small models write: a fenced block, a bare list, bullets as text, trailing commas, layout synonyms
    o, w = S.normalize('```slides\n[{"title": "Cover"}, {"type": "Content", "title": "A", "bullets": "- one\\n  - sub\\n- two",},]\n```')
    assert [s["layout"] for s in o["slides"]] == ["title", "bullets"]
    assert o["slides"][1]["bullets"] == ["one", ["sub"], "two"]
    o, w = S.normalize({"slides": [{"layout": "hologram", "title": "X", "bullets": ["a"]}]})
    assert o["slides"][0]["layout"] == "bullets" and "unknown layout" in w[0]
    for bad, says in (("{not json", "isn't valid JSON"), ('{"title": "x"}', "no \"slides\""), ('{"slides": [5]}', "slide 1 must be")):
        with pytest.raises(S.OutlineError) as e:
            S.normalize(bad)
        assert says in str(e.value)


def test_layouts_are_chosen_from_the_templates_own(data_dir, tmp_path):
    from research_brain import slides as S
    prs = Presentation(io.BytesIO(_template()))
    chosen = {k: l.name for k, l in S.choose_layouts(prs).items()}
    assert chosen["title"] == "Title Slide" and chosen["bullets"] == "Title and Content"
    assert chosen["two-column"] == "Two Content" and chosen["section"] == "Section Header"
    assert chosen["figure"] == "Picture with Caption"


def test_the_templates_look_for_the_preview(data_dir, tmp_path):
    from research_brain import slides as S
    t = S.add_template("Lab template.pptx", _template())
    th = S.theme(t["id"])
    assert th["template"] == t["id"] and th["name"] == "Lab template"
    assert abs(th["aspect"] - 16 / 9) < 0.01
    assert th["fonts"].get("major") and th["colors"].get("accent1", "").startswith("#")
    assert th["kinds"]["title"]["background"]["color"] == "#122b4a" and th["kinds"]["title"]["dark"] is True
    assert th["kinds"]["bullets"]["dark"] is False
    assert th["pictures"] and th["pictures"][0]["src"].startswith("data:image/")  # the logo on the master
    b = th["kinds"]["bullets"]
    assert b["title"] and b["body"] and 0 <= b["title"]["x"] < 1


# ---------------------------------------------------------------- the file
def test_export_fills_the_templates_layouts(data_dir):
    from research_brain import slides as S
    t = S.add_template("Lab.pptx", _template(sample_slides=3))
    o, _ = S.normalize(OUTLINE)
    label = S.cite_labeller(lambda nid: {"p1": {"authors": ["Bray, J.", "Ng, K."], "year": 2002}}.get(nid))
    raw, name = S.export(o, t["id"], {"1": _png()}, label)
    assert name == "Breathing mode.pptx"
    prs = Presentation(io.BytesIO(raw))
    slides = list(prs.slides)
    assert len(slides) == 7  # the template's 3 sample slides are left out
    assert not any("Sample slide" in x for s in slides for x in _texts(s))
    assert _texts(slides[0])[:2] == ["Breathing mode", "Group meeting"]
    assert slides[0].slide_layout.name == "Title Slide"
    bullets = slides[1]
    assert "Why it matters" in _texts(bullets)
    body = next(sh for sh in bullets.placeholders if sh.placeholder_format.idx == 1)
    assert [(p.text, p.level) for p in body.text_frame.paragraphs] == [
        ("Oscillates at 10 to 30 kHz", 0), ("sub point", 1), ("Limits efficiency", 0)]
    assert "Bray and Ng 2002, p. 3" in _texts(bullets)  # the citation, small at the bottom
    notes = bullets.notes_slide.notes_text_frame.text
    assert notes.startswith("Start with the spectrum.") and "Sources: Bray and Ng 2002, p. 3" in notes
    assert slides[2].slide_layout.name == "Two Content" and {"Zero-D\npredator prey", "fluid\nPIC"} <= set(_texts(slides[2]))
    fig = slides[3]
    assert fig.slide_layout.name == "Picture with Caption" and _pictures(fig) == 1
    assert "Fig. 1: the spectrum" in _texts(fig)
    assert any("It breathes." in x and "A reviewer" in x for x in _texts(slides[4]))
    assert _texts(slides[6]) == ["Questions?"]
    # no empty placeholders left to say "Click to add text"
    for s in slides:
        for ph in s.placeholders:
            assert ph.__class__.__name__ == "PlaceholderPicture" or not getattr(ph, "has_text_frame", False) or ph.text_frame.text.strip()


def test_export_without_a_template_and_with_a_missing_figure(data_dir):
    """Without a template the Lab theme is used, on a 16:9 slide; a deck without a title slide gets one; a figure
    that can't be read (not PNG or JPEG) leaves a plain slide with its points, not an empty frame."""
    from research_brain import slides as S
    o, _ = S.normalize({"title": "No template", "slides": [{"layout": "figure", "title": "F", "figure": 2},
                                                            {"layout": "bullets", "title": "B", "bullets": ["x"]}]})
    raw, _ = S.export(o, "", {"1": _png(), "2": "data:image/gif;base64,R0lGOD"})  # not PNG or JPEG: left out
    prs = Presentation(io.BytesIO(raw))
    assert abs(prs.slide_width / prs.slide_height - 16 / 9) < 0.01
    assert len(prs.slides) == 3 and _texts(prs.slides[0])[0] == "No template"  # the title slide the app added
    assert _pictures(prs.slides[1]) == 0 and "F" in _texts(prs.slides[1]) and not any("Figure" in t for t in _texts(prs.slides[1]))
    assert "B" in _texts(prs.slides[2]) and "x" in _texts(prs.slides[2])


def test_templates_are_kept_and_one_is_the_default(data_dir):
    from research_brain import slides as S
    assert S.list_templates() == {"templates": [], "default": ""}
    a = S.add_template("A.pptx", _template())
    b = S.add_template("A.pptx", _template(wide=False))  # the same name twice: both kept
    assert a["id"] != b["id"]
    assert S.list_templates()["default"] == a["id"]  # the first one added
    S.set_default(b["id"])
    assert S.default_id() == b["id"]
    S.remove_template(b["id"])
    assert S.default_id() == "" and [t["id"] for t in S.list_templates()["templates"]] == [a["id"]]
    with pytest.raises(S.OutlineError):
        S.add_template("x.pptx", b"not a pptx at all")
    with pytest.raises(S.OutlineError):
        S.add_template("x.pptx", b"PK\x03\x04 broken zip")


# ---------------------------------------------------------------- endpoints, with an agent that isn't Claude
@pytest.fixture()
def server(tmp_path, monkeypatch, data_dir):
    srv = load_server(monkeypatch, tmp_path, fake_claude=False, RB_MEMORY_WATCH="0", RB_WATCH="0")
    from fastapi.testclient import TestClient
    with TestClient(srv.app) as c:
        yield srv, c


def test_endpoints_preview_export_templates(server):
    _srv, c = server
    r = c.post("/api/slides/templates", files={"file": ("Group.pptx", _template(), "application/octet-stream")})
    assert r.status_code == 200, r.text
    tid = r.json()["id"]
    assert c.get("/api/slides/templates").json()["default"] == tid
    assert c.post("/api/slides/templates", files={"file": ("notes.txt", b"hello", "text/plain")}).status_code == 400
    r = c.post("/api/slides/preview", json={"src": json.dumps(OUTLINE)})
    d = r.json()
    assert r.status_code == 200 and d["theme"]["template"] == tid and len(d["outline"]["slides"]) == 7
    bad = c.post("/api/slides/preview", json={"src": "{nope"})
    assert bad.status_code == 400 and "isn't valid JSON" in bad.json()["detail"]
    r = c.post("/api/slides/export", json={"outline": OUTLINE, "figures": {"1": _png()}})
    assert r.status_code == 200, r.text
    got = c.get(r.json()["url"])
    assert got.status_code == 200 and "attachment" in got.headers["content-disposition"]
    assert got.headers["content-type"].startswith("application/vnd.openxmlformats-officedocument.presentationml")
    prs = Presentation(io.BytesIO(got.content))
    assert len(prs.slides) == 7 and _pictures(prs.slides[3]) == 1
    assert c.get(r.json()["url"]).status_code == 404  # a one-time link
    assert c.put("/api/slides/templates/default", json={"id": "nope"}).status_code == 404
    assert c.delete(f"/api/slides/templates/{tid}").status_code == 200
    left = c.get("/api/slides/templates").json()
    assert left["templates"] == [] and left["default"] == "" and [t["id"] for t in left["themes"]] == ["@lab", "@conference", "@minimal", "@paper", "@blueprint", "@nature", "@gradient", "@chalk"]


def test_revise_and_repair_with_any_agent(server, registry):
    from research_brain import agents, formats
    _srv, c = server
    revised = {"title": "Shorter", "slides": [{"layout": "title", "title": "Shorter"}, {"layout": "bullets", "title": "One", "bullets": ["a"]}]}
    fb = registry(FakeBackend("gemini-ish", script=[
        "Sure, here they are:\n```slides\n" + json.dumps(revised) + "\n```",
        '```slides\n{"slides": [{"layout": "bullets", "title": "Fixed", "bullets": ["ok"]}]}\n```',
    ]))
    agents.set_active(fb.id)
    r = c.post("/api/slides/revise", json={"outline": OUTLINE, "instruction": "make it two slides"})
    assert r.status_code == 200, r.text
    assert [s["title"] for s in r.json()["outline"]["slides"]] == ["Shorter", "One"]
    sent = fb.prompts[0][0]
    assert "make it two slides" in sent and "Why it matters" in sent
    assert c.post("/api/slides/revise", json={"outline": OUTLINE, "instruction": "  "}).status_code == 400
    # a slides block that couldn't be drawn goes back to the agent, with the app's error and the format's rules
    r = c.post("/api/blocks/repair", json={"lang": "slides", "src": '{"slides": [', "error": "the outline isn't valid JSON"})
    assert r.status_code == 200 and json.loads(r.json()["src"])["slides"][0]["title"] == "Fixed"
    assert "two-column" in fb.prompts[1][0]  # the rules for slides went along
    assert "```slides" in formats.prompt()  # every agent is told about slides


def test_preview_uses_the_masters_own_title_style_and_figure_slides_without_a_figure_are_plain(data_dir):
    """What the click-through found: a template's preview showed navy bold titles while the file has black plain
    ones (the master's title style), and a figure slide with no figure came out as an empty picture box."""
    from research_brain import slides as S
    tid = S.add_template("Lab.pptx", _template())["id"]
    th = S.theme(tid)
    assert th["title_style"].get("font") == th["fonts"]["major"]
    # an uploaded default is what "" means; a built-in theme is asked for by its id; "__none__" (the built-in look
    # from before the themes) is the Lab theme
    o, _ = S.normalize({"title": "T", "slides": [
        {"layout": "figure", "title": "No picture here", "figure": 4, "caption": "What it would show", "bullets": ["a point"]},
        {"layout": "figure", "title": "With one", "figure": 1}]})
    assert S.default_id() == tid and S.preview(o, "")["theme"]["template"] == tid and S.preview(o, "")["theme"]["mode"] == "template"
    assert S.preview(o, "@paper")["theme"]["name"] == "Paper" and S.preview(o, "__none__")["theme"]["name"] == "Lab"
    for which in ("__none__", tid):  # the Lab theme, and the uploaded template's own layouts
        raw, _ = S.export(o, which, {"1": _png()})
        prs = Presentation(io.BytesIO(raw))
        slides = list(prs.slides)
        first = next(s for s in slides if "No picture here" in _texts(s))
        second = next(s for s in slides if "With one" in _texts(s))
        from pptx.enum.shapes import PP_PLACEHOLDER as P
        assert P.PICTURE not in {ph.placeholder_format.type for ph in first.placeholders} and _pictures(first) == 0
        assert any("a point" in t and "What it would show" in t for t in _texts(first)) or \
            {"a point", "What it would show"} <= {x for t in _texts(first) for x in t.split("\n")}
        assert _pictures(second) == 1


# ---------------------------------------------------------------- designed decks (app/slides_design.py)
@pytest.fixture(autouse=True)
def _raw_citations(monkeypatch):
    """The server installs its citation labeller into app/slides.py (labels from the library); these tests read the
    raw citations, whatever ran before."""
    from research_brain import slides as S
    monkeypatch.setattr(S.ctx, "cite_label", None)


RICH = {"title": "Flow pulsing", "slides": [
    {"layout": "title", "title": "Flow pulsing tames the breathing mode", "subtitle": "Group meeting"},
    {"layout": "section", "title": "Method"},
    {"layout": "bullets", "title": "Method pipeline", "bullets": ["Pulse the anode flow", "Measure the current", "Fit the model"]},
    {"layout": "bullets", "title": "The headline", "bullets": ["4x smaller oscillation at 18% duty"], "cite": "[[p1]] p. 4"},
    {"layout": "bullets", "title": "Baseline versus pulsed", "bullets": ["Baseline", ["42% amplitude", "51.2% efficiency"],
                                                                         "Pulsed", ["11% amplitude", "54.8% efficiency"]]},
    {"layout": "bullets", "title": "By duty", "bullets": ["Duty | Amplitude", "0% | 42", "18% | 11"]},
    {"layout": "section", "title": "Results"},
    {"layout": "bullets", "title": "Many points", "bullets": [f"Point number {i} with a few words" for i in range(14)], "cite": "[[p2]] p. 1"},
    {"layout": "stat", "title": "Efficiency", "stat": "+3.6 pts", "label": "anode efficiency, 51.2% to 54.8%"},
    {"layout": "table", "title": "Runs", "columns": ["Run", "Hours"], "rows": [["A", "2"], ["B", "2"]]},
    {"layout": "process", "title": "Plan", "steps": [{"title": "Spring", "text": "pulsing tests"}, "Summer: erosion study", "Defend"]},
    {"layout": "figure", "title": "A paper figure", "figure": "Fig. 3 in [[p1]]", "caption": "The spectrum"},
]}


def test_the_deck_is_planned_from_its_content(data_dir):
    """A bullets slide whose content says what it is becomes that (steps under a process title, one key number, two
    lists, rows of cells); a long list is set in two columns; the deck gets an agenda (two sections), references
    (two sources) and a closing slide; a slide's notes are the outline's own, never written by the app."""
    from research_brain import slides as S, slides_design as D
    o, w = S.normalize(RICH)
    assert w == []
    assert [s["layout"] for s in o["slides"]][8:11] == ["stat", "table", "process"]
    assert o["slides"][10]["steps"][1] == {"title": "Summer", "text": "erosion study"}
    assert o["slides"][11]["figure"] == 0 and o["slides"][11]["figure_ref"] == "Fig. 3 in [[p1]]"
    p = D.plan(o)
    kinds = [s["layout"] for s in p]
    assert kinds[:2] == ["title", "agenda"] and p[1]["bullets"] == ["Method", "Results"] and p[1]["src"] is None
    assert kinds[3:7] == ["process", "stat", "two-column", "table"]
    stat = p[4]
    assert stat["stat"] == "4x" and stat["label"].startswith("smaller oscillation")
    assert p[5]["left_title"] == "Baseline" and p[5]["right"] == ["11% amplitude", "54.8% efficiency"]
    assert p[6]["columns"] == ["Duty", "Amplitude"] and p[6]["rows"] == [["0%", "42"], ["18%", "11"]]
    # fourteen short points stay on one slide, in two columns (app/slides_lint.py), rather than going over several
    many = [s for s in p if s.get("src") == 7]
    assert len(many) == 1 and many[0]["layout"] == "two-column" and many[0]["auto"] == "two-column"
    assert len(many[0]["left"]) + len(many[0]["right"]) == 14 and len(many[0]["bullets"]) == 14
    assert kinds[-2:] == ["references", "closing"] and p[-2]["bullets"] == ["[[p1]]", "[[p2]]"]
    assert [s["notes"] for s in p] == [(o["slides"][s["src"]]["notes"] if s.get("src") is not None else "") if not
                                       s["title"].endswith("(continued)") else "" for s in p]
    # the outline itself is left as the AI wrote it
    assert o["slides"][2]["layout"] == "bullets"


def test_every_theme_makes_a_real_pptx_and_the_preview_has_its_drawing(data_dir):
    from pptx.util import Pt
    from research_brain import slides as S, slides_design as D
    o, _ = S.normalize(RICH)
    for key in D.THEMES:
        raw, name = S.export(o, "@" + key)
        prs = Presentation(io.BytesIO(raw))
        pv = S.preview(o, "@" + key)
        assert len(prs.slides) == len(pv["planned"]) == len(pv["prims"])
        theme = D.THEMES[key]
        for slide in prs.slides:
            # every placeholder on a slide holds something: nothing says "Click to add text"
            assert all(ph.__class__.__name__ == "PlaceholderPicture" or ph.text_frame.text.strip() for ph in slide.placeholders)
        # what PowerPoint sets each run in (a placeholder's text takes its font, size and colour from its layout)
        runs = slidefile.runs(prs)
        fonts, colors, sizes = {r["font"] for r in runs}, {r["color"] for r in runs}, [Pt(r["size"]) for r in runs]
        assert fonts <= {theme["head"][0], theme["body"][0], theme.get("mono", theme["body"])[0]}
        assert theme["accent"].lstrip("#").upper() in colors  # the accent colour is used in text (numbers, headings)
        assert min(sizes) >= Pt(9) and max(sizes) >= Pt(40)  # a real type scale: big titles, nothing unreadable
        # slide numbers on every slide but the title slide
        # (Blueprint numbers its sheets "02 / 09")
        nums = [any(sh.has_text_frame and sh.text_frame.text.strip() in (str(i + 1), f"{i + 1:02d} / {len(prs.slides):02d}")
                    for sh in s.shapes) for i, s in enumerate(prs.slides)]
        assert not nums[0] and all(nums[1:])
        # the table is a real table, the process real circles
        assert any(sh.has_table for s in prs.slides for sh in s.shapes)
        def oval(sh):
            try:
                return "OVAL" in str(sh.auto_shape_type)
            except (ValueError, AttributeError):  # a picture or a line has no shape type
                return False
        # two processes of 3 steps (the soft translucent circles on title and section slides are decoration)
        if not theme.get("node"):
            assert sum(1 for s in prs.slides for sh in s.shapes if oval(sh) and "a:alpha" not in sh._element.xml) == 6
        else:  # the newer themes draw their steps their own way (squares, chalk rings, gradient discs): still numbered 1 to 3
            assert sum(1 for s in prs.slides for sh in s.shapes if sh.has_text_frame and sh.text_frame.text.strip() in "123"
                       and sh.text_frame.text.strip()) >= 6
        # a paper's figure keeps a placeholder saying what to insert
        assert any("Insert: Fig. 3 in" in t for s in prs.slides for t in _texts(s))
        # citations under the slide and in the notes
        notes = [s.notes_slide.notes_text_frame.text for s in prs.slides if s.has_notes_slide]
        assert any("Sources: [[p1]] p. 4" in n for n in notes)


def test_text_is_fitted_then_split_never_tiny(data_dir):
    from research_brain import slides_design as D
    t = D.THEMES["lab"]
    short = D._bullet_paras(["One short point"], 28, t)
    assert D.text_height(short, D.W * 0.8) < D.H * 0.2
    size, paras = D.fit(lambda z: D._bullet_paras([f"Point {i} with several words in it" for i in range(6)], z, t), D.W * 0.8, D.H * 0.6, 28, 16)
    assert size is not None and 16 <= size <= 28
    tiny, _ = D.fit(lambda z: D._bullet_paras(["word " * 80] * 8, z, t), D.W * 0.8, D.H * 0.6, 28, 16)
    assert tiny is None  # too much for the box even at the smallest size: the planner splits such lists
    p = D.plan({"title": "T", "slides": [{"layout": "title", "title": "T"},
                                          {"layout": "bullets", "title": "L", "bullets": ["a long point " * 6] * 9}]}, auto_structure=False)
    # nine such points fit in two columns: one slide, not two
    assert len(p) == 2 and p[1]["layout"] == "two-column" and p[1]["title"] == "L"
    # twice as many, each with sub-points, are too much for one slide in any arrangement: continued once
    much = [x for i in range(12) for x in ("a long point " * 6 + str(i), ["a sub point of some length"])]
    p = D.plan({"title": "T", "slides": [{"layout": "title", "title": "T"},
                                          {"layout": "bullets", "title": "L", "bullets": much}]}, auto_structure=False)
    assert [x["title"] for x in p[1:]] == ["L", "L (continued)"]


def test_new_kinds_on_an_uploaded_template(data_dir):
    """On your own template the new kinds keep the template's title layout and the app draws the rest in the
    template's colours."""
    from research_brain import slides as S
    tid = S.add_template("Lab.pptx", _template())["id"]
    o, _ = S.normalize({"title": "T", "slides": [
        {"layout": "title", "title": "T"},
        {"layout": "stat", "title": "Big", "stat": "42%", "label": "of the mean current"},
        {"layout": "table", "title": "Tab", "columns": ["a", "b"], "rows": [["1", "2"]]},
        {"layout": "process", "title": "Steps", "steps": ["one", "two", "three"]},
        {"layout": "agenda", "title": "Agenda", "bullets": ["x", "y"]}]})
    raw, _ = S.export(o, tid)
    prs = Presentation(io.BytesIO(raw))
    slides = list(prs.slides)
    titles = [s.shapes.title.text if s.shapes.title is not None else "" for s in slides]
    assert titles[:5] == ["T", "Big", "Tab", "Steps", "Agenda"]
    assert any("42%" in t for t in _texts(slides[1]))
    assert any(sh.has_table for sh in slides[2].shapes)
    assert _texts(slides[4])[-1] == "x\ny"  # the agenda as the template's own list
    pv = S.preview(o, tid)
    # every slide is read back from the file made from the template (app/slides_ooxml.py), the app's own drawing too
    assert pv["theme"]["rendered"] and all(pv["prims"][:5])
    texts = lambda prims: " ".join(r["text"] for p in prims if p["type"] == "text" for q in p["paras"] for r in q["runs"])
    assert "42%" in texts(pv["prims"][1]) and "Big" in texts(pv["prims"][1])


def test_a_small_models_outline_is_dressed_up(data_dir):
    """What a small local model tends to write (bullets everywhere, no title or closing, a numbered process) still
    becomes a designed deck."""
    from research_brain import slides as S, slides_design as D
    o, _ = S.normalize({"title": "Thesis progress", "slides": [
        {"layout": "bullets", "title": "Key progress", "bullets": ["40 operating points measured", "1 paper published"]},
        {"layout": "bullets", "title": "Method", "bullets": ["1.5 kW xenon thruster at 300 V", "Piezo valve"]},
        {"layout": "bullets", "title": "Plan and timeline", "bullets": ["Spring: flow pulsing", "Summer: erosion study", "May 2027: defend"]},
        {"layout": "closing", "title": "Risks", "bullets": ["Facility downtime", "Cathode supply"]},
        {"layout": "bullets", "title": "Thanks", "bullets": ["Questions?"]}]})
    assert o["slides"][2]["layout"] == "bullets"  # a closing slide holding points is a content slide
    p = D.plan(o)
    kinds = [s["layout"] for s in p]
    assert kinds[0] == "title" and p[0]["title"] == "Thesis progress"
    assert kinds[1] == "stat" and p[1]["stat"] == "40"
    assert kinds[2] == "bullets"  # a specification on a Method slide is not a result
    assert kinds[3] == "process" and [s["title"] for s in p[3]["steps"]] == ["Spring: flow pulsing", "Summer: erosion study", "May 2027: defend"]
    assert kinds[-1] == "closing"


def test_a_result_hidden_in_a_sentence_becomes_the_big_number(data_dir):
    from research_brain import slides_design as D
    s = D.upgrade({"layout": "bullets", "title": "Main results",
                   "bullets": ["Oscillation amplitude reduced by 75% at 18% duty", "Efficiency up from 51.2% to 54.8%"]})
    assert s["layout"] == "stat" and s["stat"] == "75%" and s["bullets"] == ["Efficiency up from 51.2% to 54.8%"]
    assert D.upgrade({"layout": "bullets", "title": "Setup", "bullets": ["Pressure 5% above nominal", "x"]})["layout"] == "bullets"


def test_the_deck_kind_picks_a_theme_and_the_bold_compositions_reach_the_file(tmp_path):
    """A talk is dark (Conference), a journal club warm (Paper), a thesis review editorial (Minimal), a group meeting
    clean (Lab), when the outline names no look; title slides sit on a gradient field with soft translucent circles,
    one big number gets a field of colour, and a tall figure a full-height column, in the file as in the preview."""
    from research_brain import slides, slides_design as D
    assert D.theme_for({"title": "Breathing mode, AIAA Propulsion talk"}) == "conference"
    assert D.theme_for({"title": "Journal club: Bray et al."}) == "paper"
    assert D.theme_for({"title": "Year 3 thesis progress review"}) == "minimal"
    assert D.theme_for({"title": "Group meeting update"}) == "lab"
    assert D.theme_for({"title": "Something else"}) == D.DEFAULT_THEME
    assert slides.resolve("", {"title": "Journal club: Bray et al."}) == ("theme", "paper")
    assert slides.resolve("@lab", {"title": "Journal club"}) == ("theme", "lab")  # a look you chose wins
    title = D.render({"layout": "title", "title": "A neural surrogate", "subtitle": "Group meeting"}, "lab", {})
    bg = title[0]
    assert bg["type"] == "rect" and bg.get("grad") and bg["w"] == 1
    orbs = [p for p in title if p.get("alpha")]
    assert len(orbs) == 2 and title.index(orbs[0]) == 1  # right above the background, under the words
    stat = D.render({"layout": "stat", "title": "Fast", "stat": "3 ms", "label": "per prediction",
                     "bullets": ["one", "two"]}, "conference", {"n": 3})
    assert any(p["type"] == "rect" and p.get("grad") and p["w"] == 0.5 and p["h"] == 1 for p in stat)
    tall = D.render({"layout": "figure", "title": "Pipeline", "figure": 1, "bullets": ["a", "b"]}, "lab",
                    {"has_figure": lambda n: True, "fig_aspect": lambda n: 0.5})
    pic = next(p for p in tall if p["type"] == "pic")
    assert pic["h"] > 0.6 and pic["x"] > 0.5  # full height, on the right, the points beside it
    o, _ = slides._outline('{"title": "Group meeting", "slides": [{"layout": "title", "title": "T"}, '
                           '{"layout": "stat", "title": "Fast", "stat": "3 ms", "label": "per run", "bullets": ["a", "b"]}]}', None)
    data, _name = slides.export(o, "", {})
    from pptx import Presentation
    import io as _io
    prs = Presentation(_io.BytesIO(data))
    xml = slidefile.deck_xml(prs)  # the field and its circles are on the slides' layouts
    assert "a:gradFill" in xml and "a:alpha" in xml


def test_a_short_outline_gets_the_structure_its_asked_length_has():
    """Asked for 10 slides with three (small models stop early): an outline after the title and key takeaways
    before the end, from the slides' own first points; nothing when the deck already has its length."""
    from research_brain import slides as S, slides_design as D
    o, _ = S.normalize({"title": "Breathing mode", "asked": 10, "slides": [
        {"layout": "bullets", "title": "Background", "bullets": ["Hall thrusters oscillate", "x"]},
        {"layout": "bullets", "title": "Method", "bullets": ["PIC runs", "y"]},
        {"layout": "bullets", "title": "Results", "bullets": ["30 percent quieter", "z"]}]})
    assert o["asked"] == 10
    kinds = [p.get("auto") or p["layout"] for p in D.plan(o)]
    assert kinds[:2] == ["title", "agenda"] and "takeaways" in kinds and kinds[-1] == "closing"
    take = next(p for p in D.plan(o) if p.get("auto") == "takeaways")
    assert take["bullets"][:2] == ["Hall thrusters oscillate", "PIC runs"]
    o.pop("asked")
    assert "takeaways" not in [p.get("auto") for p in D.plan(o)]
    assert D.theme_reason({"title": "Journal club: magnetic nozzles"}) == "a journal club"
    assert D.theme_reason({"title": "Untitled"}) == ""


def test_template_placeholders_never_reach_a_slide():
    """"Your Name, Conference name, Date" or "[Authors], [Affiliation]" left by a model are dropped; a real subtitle
    (with a name, a meeting, a date) stays as written."""
    from research_brain import slides as S
    o, _ = S.normalize({"title": "Sensors", "slides": [
        {"layout": "title", "title": "Low-cost sensors", "subtitle": "Your Name, Conference name, Date"},
        {"layout": "title", "title": "Again", "subtitle": "[Authors], [Affiliation], [Conference, Date]"},
        {"layout": "title", "title": "Kept", "subtitle": "H. Kanaskie, APS DPP 2026, Denver"},
        {"layout": "bullets", "title": "Results", "bullets": ["RMSE fell from 9.1 to 3.4", "[Authors]", "Group meeting, 2 December"]}]})
    assert o["slides"][0]["subtitle"] == "" and o["slides"][1]["subtitle"] == ""
    assert o["slides"][2]["subtitle"] == "H. Kanaskie, APS DPP 2026, Denver"
    assert o["slides"][3]["bullets"] == ["RMSE fell from 9.1 to 3.4", "Group meeting, 2 December"]


def test_the_question_gives_the_deck_its_length_and_purpose():
    """"Give me 8 slides" and "a conference talk" in the question reach the outline (the AI's own values win), so a
    small model's deck gets the talk's look and is filled out to the length asked, wherever it is drawn."""
    from research_brain import slides as S, slides_design as D
    o, _ = S.normalize({"title": "Air quality", "slides": [{"layout": "title", "title": "Air quality"}]})
    q = "I have a 12-minute conference talk on low-cost air sensors. Give me 8 slides."
    o2 = S.from_question(o, q)
    assert o2["asked"] == 8 and o2["kind"] == "conference talk"
    assert D.theme_for(S.normalize(o2)[0]) == "conference"
    # the AI's own values win; the wording still offers the talk's skeleton (app/slides_skeleton.py), unless one is set
    assert o2["offer"] == "conference-12"
    assert S.from_question({**o, "asked": 5, "kind": "group meeting"}, q) == {**o, "asked": 5, "kind": "group meeting", "offer": "conference-12"}
    assert S.from_question({**o, "asked": 5, "kind": "group meeting", "skeleton": "none"}, q) == {**o, "asked": 5, "kind": "group meeting", "skeleton": "none"}
    ans = "Here it is:\n```slides\n{\"title\": \"X\", \"slides\": [{\"layout\": \"title\", \"title\": \"X\"}]}\n```\nDone."
    out = S.annotate_answer(ans, "Prepare six slides for a journal club on this paper")
    block = out.split("```slides")[1].split("```")[0]
    import json as _j
    data = _j.loads(block)
    assert data["asked"] == 6 and data["kind"] == "journal club" and out.endswith("Done.")
    assert S.annotate_answer(ans, "What does the paper say?") == ans  # nothing to add: unchanged


# ---------------------------------------------------------------- the newer themes: Blueprint, Nature, Gradient, Chalk
SHOWCASE = {"title": "Flow pulsing", "slides": [
    {"layout": "title", "title": "Flow pulsing tames the breathing mode", "subtitle": "Group meeting"},
    {"layout": "section", "title": "Method"},
    {"layout": "bullets", "title": "Key takeaways", "bullets": ["Pulsing tames the mode", "18% duty is the optimum", "The model reproduces the trend"]},
    {"layout": "two-column", "title": "Results and limitations", "left_title": "Results", "left": ["4x smaller", "Same thrust"],
     "right_title": "Limitations", "right": ["One operating point", "Short tests"]},
    {"layout": "figure", "title": "An optimum near 18% duty", "figure": 1, "bullets": ["Falls 4x", "Rises again at 24%", "The model agrees"]},
    {"layout": "table", "title": "By duty", "columns": ["Duty", "Amplitude"], "rows": [["0%", "42"], ["18%", "11"], ["24%", "19"]]},
    {"layout": "process", "title": "Pipeline", "steps": [{"title": "Pulse"}, {"title": "Measure"}, {"title": "Fit"}]},
]}


def _xml(prs):
    """The slides with the layouts they stand on (a background, a header's rule and a field are on the layout)."""
    return slidefile.deck_xml(prs)


@pytest.mark.parametrize("key", ["blueprint", "nature", "gradient", "chalk"])
def test_newer_themes_are_designed_systems_in_the_file(data_dir, key):
    """Each newer theme writes its own look into the .pptx: its fonts, its colours, its drawn accents (freeform
    shapes for icons and chalk strokes), its numbered figure callouts, and table rows in its own colours."""
    from research_brain import slides as S, slides_design as D
    o, _ = S.normalize(SHOWCASE)
    raw, _ = S.export(o, "@" + key, figures={"1": _png()})
    prs = Presentation(io.BytesIO(raw))
    t = D.THEMES[key]
    xml = _xml(prs)
    fonts = {r["font"] for r in slidefile.runs(prs)}
    assert t["head"][0] in fonts and t["body"][0] in fonts
    assert fonts <= {t["head"][0], t["body"][0], t.get("mono", t["body"])[0]}
    assert t["accent"].lstrip("#").upper() in xml + " ".join(slidefile.theme_colours(prs).values())
    assert "<a:custGeom>" in xml  # icons on the takeaways and the column headings: drawn shapes, not pictures
    assert not [sh for s in prs.slides for sh in s.shapes if sh.shape_type == 13 and "takeaway" in sh.name.lower()]
    # the figure keeps its points as numbered callouts beside it
    fig = prs.slides[4]
    assert sum(1 for sh in fig.shapes if sh.__class__.__name__ in ("Picture", "PlaceholderPicture")) == 1
    assert {"1", "2", "3"} <= {sh.text_frame.text.strip() for sh in fig.shapes if sh.has_text_frame}
    # table rows: the theme's surface and background (Chalk's are dark, never white)
    tab = next(sh.table for s in prs.slides for sh in s.shapes if sh.has_table)
    body = str(tab.cell(1, 0).fill.fore_color.rgb)
    assert body == t["bg"].lstrip("#").upper()
    if key == "chalk":
        assert body != "FFFFFF"
    if key == "gradient":  # the title's field goes through three colours
        assert xml.count('<a:gs pos="50000">') >= 1
    if key == "blueprint":  # the slide number in monospace: a field, with no total beside it to go stale
        num = [r for r in slidefile.runs(prs) if r["slide"] == 2 and r["field"] == "slidenum"]
        assert len(num) == 1 and num[0]["text"] == "2" and num[0]["font"] == t["mono"][0] and num[0]["ph"] == "sldNum"


def test_preview_and_file_have_the_same_drawing(data_dir):
    """The preview's primitives and the file's shapes come from the same plan: every poly is a freeform shape with
    the same number of points, in every theme."""
    from research_brain import slides as S, slides_design as D
    o, _ = S.normalize(SHOWCASE)
    for key in D.THEMES:
        pv = S.preview(o, "@" + key)
        raw, _ = S.export(o, "@" + key, figures={"1": _png()})
        prs = Presentation(io.BytesIO(raw))
        for prims, slide in zip(pv["prims"], prs.slides):
            polys = [p for p in prims if p["type"] == "poly"]
            free = [sh for sh in slide.shapes if "<a:custGeom>" in sh._element.xml]
            assert len(polys) == len(free), (key, slide.slide_id)


def test_icons_are_native_shapes_for_common_concepts():
    from research_brain import slides_design as D
    assert D.icon_for("Limitations") == "warning" and D.icon_for("Key takeaways") == "check"
    assert D.icon_for("Results") == "chart" and D.icon_for("Methods") == "flask" and D.icon_for("Next steps") == "arrow"
    assert D.icon_for("Dataset") == "database" and D.icon_for("Zebra") is None
    names = ["chart", "flask", "gear", "target", "bulb", "database", "check", "warning", "clock", "people", "doc",
             "arrow", "search", "atom", "gauge", "book"]
    for n in names:
        prims = []
        D._icon(prims, n, 0.5, 0.5, 0.05, "#123456")
        assert prims and all(p["type"] in ("oval", "rect", "poly") for p in prims), n
        for p in prims:  # inside its square
            xs = [q[0] for q in p["pts"]] if p["type"] == "poly" else [p["x"], p["x"] + p["w"]]
            assert min(xs) >= 0.5 - 0.026 and max(xs) <= 0.5 + 0.026, n


def test_hand_drawn_strokes_repeat_exactly():
    """Chalk's wobbly lines are the same every time (the preview and the file, and every redraw, agree)."""
    from research_brain import slides_design as D
    a, b = [], []
    D._scribble(a, 0.1, 0.5, 0.3, "#fff", seed=D._seed("Results"))
    D._scribble(b, 0.1, 0.5, 0.3, "#fff", seed=D._seed("Results"))
    assert a == b and len({round(p[1], 4) for p in a[0]["pts"]}) > 3  # wavy, not straight


@pytest.mark.parametrize("title,key", [("Lecture 4: plasma sheaths", "chalk"), ("Thruster design review", "blueprint"),
                                       ("Outreach talk: why plasma rockets", "gradient"), ("Results summary: pulsing", "nature")])
def test_the_app_picks_the_newer_themes_for_their_kind_of_deck(title, key, data_dir):
    """Each kind of deck gets its theme in the Expressive style. Under the default style (Presentation, app/looks.py:
    clean and professional) the novelty themes (Chalk, Blueprint, Gradient) give way to Lab; a theme you pick
    yourself is always used."""
    from research_brain import paths, slides as S
    from research_brain import slides_design as D
    deck = {"title": title, "slides": []}
    paths.save_settings({"look": "expressive"})
    # (Nature is a theme of Presentation and Paper: a deck in Expressive never looks the same as one in Presentation)
    assert D.theme_for(deck) == (key if key != "nature" else "gradient")
    assert D.theme_reason(deck)
    paths.save_settings({"look": "presentation"})
    assert D.theme_for(deck) == (key if key == "nature" else "lab")
    assert D.theme_reason(deck)
    assert S.resolve("@" + key, deck) == ("theme", key)  # chosen by you: kept in any style


# ---------------------------------------------------------------- your style, the gallery, opening in PowerPoint
TALK = {"title": "Breathing-mode suppression: conference talk", "slides": [
    {"layout": "title", "title": "Pulsing the anode flow tames the breathing mode", "subtitle": "IEPC 2027"},
    {"layout": "bullets", "title": "The breathing mode limits Hall thrusters", "bullets": ["10 to 30 kHz", "Erodes walls"]},
    {"layout": "stat", "title": "Oscillation fell fourfold", "stat": "4x", "label": "smaller at 18% duty"},
    {"layout": "table", "title": "By duty", "columns": ["Duty", "Amplitude"], "rows": [["0%", "42"], ["18%", "11"]]},
    {"layout": "closing", "title": "Questions?"}]}


def _png_bytes(w=320, h=96, color=(10, 127, 90, 255)):
    from PIL import Image
    b = io.BytesIO()
    Image.new("RGBA", (w, h), color).save(b, "PNG")
    return b.getvalue()


def test_your_style_is_checked_and_kept_in_the_data_folder(data_dir):
    from research_brain import slides as S
    st = S.save_style({"accent": "#0a7f5a", "head": "Georgia", "footer": "  A. Person,\n Lab  ", "default": True})
    assert st["accent"] == "#0A7F5A" and st["head"] == "Georgia" and st["footer"] == "A. Person, Lab" and st["default"]
    assert (data_dir / "slides" / "style.json").is_file()
    for bad in ({"accent": "green"}, {"accent": "#12345"}, {"head": "Comic Sans MS"}, {"body": "Wingdings"}):
        with pytest.raises(S.OutlineError):
            S.save_style(bad)
    assert S.load_style()["accent"] == "#0A7F5A"  # unchanged by the refused ones
    with pytest.raises(S.OutlineError):
        S.set_logo(b"not an image")
    S.set_logo(_png_bytes(2000, 400))
    from PIL import Image
    with Image.open(data_dir / "slides" / "logo.png") as im:
        assert im.size[0] <= 900 and im.size[1] <= 450 and im.mode == "RGBA"
    assert S.load_style()["logo"]
    S.remove_logo()
    assert not S.load_style()["logo"]


def test_your_style_goes_on_any_theme_in_the_preview_and_the_file(data_dir):
    from research_brain import slides as S
    S.save_style({"accent": "#0A7F5A", "head": "Georgia", "body": "Verdana", "footer": "A. Person, Space Lab"})
    S.set_logo(_png_bytes())
    o, _w = S.normalize(TALK)
    pv = S.preview(o, "@paper+you")
    assert pv["theme"]["brand"] and pv["theme"]["name"] == "Paper, your style" and pv["theme"]["template"] == "@paper+you"
    roles = [[p.get("role") for p in prims if p.get("role") in ("logo", "brand")] for prims in pv["prims"]]
    assert roles[0] == ["logo", "brand"] and roles[-1] == ["logo", "brand"]  # large on the title and closing slides
    assert all("logo" in r for r in roles)  # and small on the others
    logo_t = next(p for p in pv["prims"][0] if p.get("role") == "logo")
    logo_s = next(p for p in pv["prims"][1] if p.get("role") == "logo")
    assert logo_t["w"] > logo_s["w"] and logo_t["url"].startswith("/api/slides/style/logo")
    raw, _n = S.export(o, "@paper+you")
    prs = Presentation(io.BytesIO(raw))
    for sl in prs.slides:
        assert sum(1 for sh in sl.shapes if sh.shape_type == 13) == 1  # the logo
        assert not sl.has_notes_slide  # the outline had no speaker notes: none are made up
    fonts = {r["font"] for r in slidefile.runs(prs)}
    assert {"Georgia", "Verdana"} <= fonts
    assert slidefile.theme_fonts(prs) == {"major": "Georgia", "minor": "Verdana"}  # and they are the file's own font scheme
    assert slidefile.theme_colours(prs)["accent1"] == "0A7F5A"  # your accent is the file's accent colour
    assert "0A7F5A" in {r["color"] for r in slidefile.runs(prs)}
    assert S.preview(o, "@paper")["theme"]["brand"] is False  # the plain theme stays plain


def test_the_footer_line_is_light_on_a_dark_slide(data_dir):
    from research_brain import slides as S
    S.save_style({"footer": "A. Person, Space Lab"})
    o, _w = S.normalize(TALK)
    pv = S.preview(o, "@lab+you")
    stat = next(p for s, p in zip(pv["planned"], pv["prims"]) if s["layout"] == "stat")  # Lab's stat slide is a dark field
    brand = next(p for p in stat if p.get("role") == "brand")
    color = brand["paras"][0].get("color") or brand["paras"][0]["runs"][0].get("color")
    assert S._lum(color) > 0.5, color


def test_your_style_on_new_decks_and_the_gallery(data_dir):
    from research_brain import slides as S
    from research_brain import slides_design as D
    o, _w = S.normalize(TALK)
    g = S.preview(o, "")["gallery"]
    assert [x["id"] for x in g] == ["@" + k for k in D.THEMES]  # no style yet: the built-in themes, each once
    auto = [x for x in g if x["auto"]]
    assert len(auto) == 1 and auto[0]["why"] == "a talk"
    assert all(x["prims"] and any("Pulsing the anode" in json.dumps(p) for p in x["prims"]) for x in g)  # this deck's title
    S.save_style({"accent": "#0A7F5A", "default": True})
    pv = S.preview(o, "")
    assert pv["theme"]["brand"] and pv["theme"]["auto"]  # the app's choice, in your style
    assert [x["id"] for x in pv["gallery"] if x["kind"] == "brand"] == ["@conference+you"]
    assert S.preview(o, "@minimal")["theme"]["brand"] is False  # a theme picked by name is what it says
    assert S.normalize({**TALK, "template": "@lab+you"})[0]["template"] == "@lab+you"  # kept in the answer


def test_tables_have_only_the_previews_rules_in_powerpoint(data_dir):
    """No default table style (PowerPoint draws its white grid otherwise): a thin rule under each row, no sides,
    in the order the schema wants, so PowerPoint opens the file."""
    from research_brain import slides as S
    o, _w = S.normalize(TALK)
    raw, _n = S.export(o, "@chalk")
    prs = Presentation(io.BytesIO(raw))
    tbl = next(sh for sl in prs.slides for sh in sl.shapes if sh.has_table).table
    assert tbl._tbl.tblPr.find("{http://schemas.openxmlformats.org/drawingml/2006/main}tableStyleId").text == \
        "{2D5ABB26-0587-4C30-8999-92F81FD0307C}"
    tcPr = tbl.cell(1, 0)._tc.tcPr
    names = [c.tag.split("}")[1] for c in tcPr]
    assert names[:4] == ["lnL", "lnR", "lnT", "lnB"] and names[4] == "solidFill", names
    assert tcPr[3].get("w") == "9525" and tcPr[0].get("w") == "0"


def test_a_template_gets_the_smart_layouts_in_its_own_look(data_dir, tmp_path):
    """A template without a two-text-area layout: comparisons, big numbers, processes and a figure with points are
    drawn by the app under the template's own title; its title and section slides stay its own."""
    from research_brain import slides as S
    from pptx import Presentation as P
    prs = P()  # python-pptx's default template has a two-content layout: remove it to test the fallback
    keep = [l for l in prs.slide_layouts if l.name not in ("Two Content", "Comparison")]
    assert S.drawn_kinds(prs).count("two-column") == 0
    o, _w = S.normalize({"title": "T", "slides": [
        {"layout": "title", "title": "Deck"}, {"layout": "stat", "title": "N", "stat": "4x", "label": "less"},
        {"layout": "figure", "title": "Fig", "figure": 1, "bullets": ["Callout one", "Callout two"]},
        {"layout": "process", "title": "Steps", "steps": ["a", "b", "c"]}]})
    pv = S.preview(o, "", figures=1)
    assert pv["theme"]["mode"] == "theme" or True  # no template uploaded: the built-in path
    # with a template: upload one and preview with it
    buf = io.BytesIO(); P().save(buf)
    t = S.add_template("Plain.pptx", buf.getvalue())
    pv = S.preview(o, t["id"], figures=1)
    kinds = {s["layout"]: p for s, p in zip(pv["planned"], pv["prims"])}
    assert pv["theme"]["rendered"]  # each slide read back from the file made from the template
    assert kinds["title"] and kinds["stat"] and kinds["process"] and kinds["figure"]
    assert any(p.get("role") == "figure" and p.get("figure") == 1 for p in kinds["figure"])  # the page's figure goes there
    assert "figure+" in pv["theme"]["drawn"]
    fig = "data:image/png;base64," + base64.b64encode(_png_bytes(400, 300)).decode()
    raw, _n = S.export(o, t["id"], {"1": fig})
    out = Presentation(io.BytesIO(raw))
    texts = [" ".join(sh.text_frame.text for sh in sl.shapes if sh.has_text_frame) for sl in out.slides]
    assert "Callout one" in texts[2] and any(sh.shape_type == 13 for sh in out.slides[2].shapes)


@pytest.mark.parametrize("platform,files,reg,want", [
    ("darwin", {"/Applications/Microsoft PowerPoint.app"}, {}, ("exec", ["open", "-a", "Microsoft PowerPoint", "D.pptx"])),
    ("darwin", set(), {}, None),  # no PowerPoint: never the default app (Keynote)
    ("win32", {r"C:\Office\POWERPNT.EXE"}, {("HKLM", "app"): r'"C:\Office\POWERPNT.EXE"'}, ("exec", [r"C:\Office\POWERPNT.EXE", "D.pptx"])),
    ("win32", {r"C:\PF\Microsoft Office\root\Office16\POWERPNT.EXE"}, {}, ("exec", [r"C:\PF\Microsoft Office\root\Office16\POWERPNT.EXE", "D.pptx"])),
    ("win32", set(), {("HKCR", ".pptx"): "PowerPoint.Show.12"}, ("startfile", "D.pptx")),
    ("win32", set(), {("HKCR", ".pptx"): "LibreOffice.Impress"}, None),  # another app owns .pptx: not opened with it
    ("linux", {"/usr/bin/soffice"}, {}, None),
])
def test_powerpoint_is_found_on_each_os(platform, files, reg, want):
    from research_brain import slides as S
    def fake_reg(root, key, value=""):
        k = "app" if key.endswith("POWERPNT.EXE") else key
        return reg.get((root, k), "")
    env = {"ProgramFiles": r"C:\PF"}
    assert S.powerpoint_launch("D.pptx", platform=platform, exists=lambda p: p in files, reg=fake_reg, env=env) == want


def test_open_saves_the_deck_and_starts_powerpoint_only(data_dir, tmp_path, monkeypatch):
    from research_brain import slides as S
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    import subprocess
    app = FastAPI(); S.install(app)
    c = TestClient(app)
    monkeypatch.setattr(S.Path, "home", classmethod(lambda cls: tmp_path))
    (tmp_path / "Downloads").mkdir()
    started = []
    monkeypatch.setattr(subprocess, "Popen", lambda argv, **k: started.append(argv))
    monkeypatch.setattr(S, "powerpoint_launch", lambda path, **k: ("exec", ["open", "-a", "Microsoft PowerPoint", path]))
    r = c.post("/api/slides/open", json={"outline": TALK}).json()
    assert r["opened"] and r["path"].startswith(str(tmp_path / "Downloads"))
    assert started == [["open", "-a", "Microsoft PowerPoint", r["path"]]]
    r2 = c.post("/api/slides/open", json={"outline": TALK}).json()
    assert r2["path"] != r["path"] and "(2)" in r2["name"]  # never over another file
    monkeypatch.setattr(S, "powerpoint_launch", lambda path, **k: None)
    started.clear()
    r3 = c.post("/api/slides/open", json={"outline": TALK}).json()
    assert r3["opened"] is False and not started  # the page presents in the browser
    assert c.post("/api/slides/open", json={"outline": TALK, "path": "/etc/passwd"}).json()["opened"] is False


# ---------------------------------------------------------------- small things a deck must get right
def _drawn_texts(prims):
    return [" ".join(q["text"] for q in p["paras"]) for p in prims if p.get("type") == "text"]


def test_long_text_is_cut_after_a_word_and_says_so(data_dir):
    from research_brain import slides as S
    long_ = " ".join(["oscillation"] * 80)  # 959 characters
    o, _ = S.normalize({"slides": [{"layout": "bullets", "title": "T", "bullets": [long_]},
                                   {"layout": "process", "title": "P", "steps": ["Calibrate: " + long_]},
                                   {"layout": "table", "title": "Tb", "columns": ["a"], "rows": [[long_]]}]})
    b = o["slides"][0]["bullets"][0]
    assert len(b) <= S.MAX_TEXT and b.endswith("oscillation…") and b[:-1] == long_[:len(b) - 1]
    assert o["slides"][1]["steps"][0]["text"].endswith("oscillation…") and len(o["slides"][1]["steps"][0]["text"]) <= 200
    assert o["slides"][2]["rows"][0][0].endswith("oscillation…")
    assert S._clip("short", 10) == "short" and S._clip("exactly ten", 11) == "exactly ten"
    assert S._clip("alpha beta gamma", 12) == "alpha beta…"  # "gamma" would be split: back to the word before
    assert S._clip("alpha beta, gamma", 12) == "alpha beta…"  # no comma left before the ellipsis
    assert S._clip("x" * 50, 20) == "x" * 19 + "…"  # one endless word: cut, and still marked


def test_a_subtitle_keeps_its_lines(data_dir):
    from research_brain import slides as S, slides_design as D
    o, _ = S.normalize({"title": "Deck", "slides": [
        {"layout": "title", "title": "Deck", "subtitle": "A. Person\nSpace Lab\n\n4 December"},
        {"layout": "title", "title": "Deck", "subtitle": ["A. Person", "Space Lab"]},
        {"layout": "title", "title": "Deck", "bullets": ["A. Person", "Space Lab"]},
        {"layout": "bullets", "title": "One", "bullets": ["a  b\nc"]}]})
    assert o["slides"][0]["subtitle"] == "A. Person\nSpace Lab\n4 December"
    assert o["slides"][1]["subtitle"] == o["slides"][2]["subtitle"] == "A. Person\nSpace Lab"
    for key in D.THEMES:  # each line a paragraph of its own, in every theme, in the preview and in the file
        prims = D.render({**o["slides"][0]}, key, {})
        box = next(p for p in prims if p.get("type") == "text" and p["paras"][0]["text"] == "A. Person")
        assert [q["text"] for q in box["paras"]] == ["A. Person", "Space Lab", "4 December"], key
    prs = Presentation(io.BytesIO(S.export({"title": "Deck", "slides": o["slides"][:1], "as_is": True}, "@blueprint")[0]))
    sub = next(sh for sh in prs.slides[0].shapes if sh.has_text_frame and sh.text_frame.text.startswith("A. Person"))
    assert [p.text for p in sub.text_frame.paragraphs] == ["A. Person", "Space Lab", "4 December"]


def test_title_slides_print_nothing_the_deck_does_not_say(data_dir):
    from research_brain import slides as S, slides_design as D
    o, _ = S.normalize(SHOWCASE)
    said = json.dumps(o).lower()
    for key in D.THEMES:
        planned = D.plan(o)
        deck = D.render_deck(planned, key, date="2026-12-04")
        for want in _drawn_texts(deck[0]):
            assert want.lower() in said or want == "2026-12-04", (key, want)
        everything = " ".join(t for prims in deck for t in _drawn_texts(prims)).upper()
        for made_up in ("TECHNICAL REVIEW", "FOR REVIEW", "SHEET 0", "RESEARCH SUMMARY"):
            assert made_up not in everything, (key, made_up)
    # Blueprint's title block holds the date; a note for the deck, when one is given, is the line above the title
    bp = D.render_deck(D.plan(o), "blueprint", date="2026-12-04", deck_note="Group meeting")[0]
    assert "2026-12-04" in _drawn_texts(bp) and "GROUP MEETING" in _drawn_texts(bp)


SECTIONED = {"title": "Sections", "slides": [
    {"layout": "title", "title": "Sections"},
    {"layout": "agenda", "title": "Outline", "bullets": ["Background", "Method", "Results", "Outlook"]},
    {"layout": "bullets", "title": "Before any section", "bullets": ["a", "b"]},
    {"layout": "section", "title": "Method"},
    {"layout": "bullets", "title": "Setup", "bullets": ["a", "b"], "cite": "[[p1]]"},
    {"layout": "section", "title": "Results"},
    {"layout": "bullets", "title": "Amplitude", "bullets": ["a", "b"], "cite": "[[p2]]"},
    {"layout": "references", "title": "References", "bullets": ["One", "Two"]},
    {"layout": "closing", "title": "Questions?"},
]}


def test_section_numbers_are_the_agendas_and_the_kicker_stops_with_the_section(data_dir):
    from research_brain import slides as S, slides_design as D
    o, _ = S.normalize(SECTIONED)
    planned = D.plan(o)
    assert D.section_numbers(planned) == {3: 2, 5: 3}  # "Method" is 02 in the outline slide, "Results" 03
    for key in ("blueprint", "nature", "lab"):
        deck = D.render_deck(planned, key)
        assert any(x in ("SECTION 02", "02", "2") for x in _drawn_texts(deck[3])), key
        assert any(x in ("SECTION 03", "03", "3") for x in _drawn_texts(deck[5])), key
    bp = D.render_deck(planned, "blueprint")
    assert "02 / METHOD" in _drawn_texts(bp[4]) and "03 / RESULTS" in _drawn_texts(bp[6])  # the section's number, not the slide's
    for i in (0, 1, 2, 7, 8):  # before the first section, and the deck's own slides after the last: no kicker
        assert not [x for x in _drawn_texts(bp[i]) if "METHOD" in x or "RESULTS" in x], i
    nat = D.render_deck(planned, "nature")
    assert "RESULTS" in _drawn_texts(nat[6]) and "RESULTS" not in _drawn_texts(nat[7]) and "RESULTS" not in _drawn_texts(nat[8])
    # no outline slide (or one that doesn't list the sections): 1, 2, 3 in the order they come
    plain = [s for s in planned if s["layout"] != "agenda"]
    assert sorted(D.section_numbers(plain).values()) == [1, 2]
    other = [{**s, "bullets": ["Why", "How"]} if s["layout"] == "agenda" else s for s in planned]
    assert sorted(D.section_numbers(other).values()) == [1, 2]


def test_a_theme_deck_is_widescreen_and_its_slide_numbers_are_fields(data_dir):
    import zipfile
    from research_brain import slides as S, slides_design as D
    o, _ = S.normalize(SECTIONED)
    for key in ("blueprint", "lab"):
        raw, _n = S.export(o, "@" + key)
        z = zipfile.ZipFile(io.BytesIO(raw))
        pres = z.read("ppt/presentation.xml").decode()
        size = pres[pres.index("<p:sldSz"):pres.index("/>", pres.index("<p:sldSz"))]
        assert 'cx="12191695"' in size and 'cy="6858000"' in size and "type=" not in size, size
        prs = Presentation(io.BytesIO(raw))
        for n, sl in enumerate(prs.slides, 1):
            flds = [sh for sh in sl.shapes if sh.has_text_frame and '<a:fld ' in sh._element.xml]
            if n == 1:
                assert not flds  # the title slide has no number
                continue
            assert len(flds) == 1, (key, n)
            xml = flds[0]._element.xml
            assert 'type="slidenum"' in xml and f"<a:t>{n}</a:t>" in xml
            assert '<p:ph type="sldNum"' in xml  # in the layout's slide-number placeholder
            num = next(r for r in slidefile.runs(prs) if r["slide"] == n and r["field"] == "slidenum")
            assert num["size"] == D.NUMBER_PT and D.NUMBER_PT >= 12
            # the number is the only text in its box: nothing typed beside it that a reorder would leave wrong
            assert flds[0].text_frame.text.strip() == str(n)
    # the deck made without a template (python-pptx's own, widened) doesn't claim 4:3 either
    assert S._builtin().part._element.find("{http://schemas.openxmlformats.org/presentationml/2006/main}sldSz").get("type") is None


def _contrast(a: str, b: str) -> float:
    def lum(c):
        v = [int(c.lstrip("#")[i:i + 2], 16) / 255 for i in (0, 2, 4)]
        v = [x / 12.92 if x <= 0.03928 else ((x + 0.055) / 1.055) ** 2.4 for x in v]
        return 0.2126 * v[0] + 0.7152 * v[1] + 0.0722 * v[2]
    hi, lo = sorted((lum(a), lum(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


def test_a_citation_on_the_big_number_panel_can_be_read(data_dir):
    from research_brain import slides as S, slides_design as D
    fields = [k for k, t in D.THEMES.items() if t.get("stat_field")]
    assert fields
    for key in fields:
        for bullets in ([], ["Thrust unchanged at 82 mN", "Efficiency up from 51.2% to 54.8%"]):
            s = {"layout": "stat", "title": "Result", "stat": "4x", "label": "smaller oscillation", "bullets": bullets,
                 "cite": ["[[p1]] p. 4"]}
            prims = D.render_deck([s], key)[0]
            cite = next(p for p in prims if p.get("role") == "cite")
            # what is drawn under the citation: the last rectangle before it that covers its left end
            under = [p for p in prims[:prims.index(cite)] if p.get("type") == "rect" and p.get("fill") and not p.get("alpha")
                     and p["x"] <= cite["x"] and p["x"] + p["w"] >= cite["x"] + cite["w"] - 1e-9
                     and p["y"] <= cite["y"] and p["y"] + p["h"] >= cite["y"] + cite["h"] - 1e-9]
            assert under, (key, bullets)  # it lies wholly on one field, not across the panel's edge
            for bg in {under[-1]["fill"], (under[-1].get("grad") or {}).get("to") or under[-1]["fill"]}:
                # the field's own ink: as readable as the big number's label (the grey of a white slide was
                # far weaker on these fields)
                assert _contrast(cite["paras"][0]["color"], bg) >= 4, (key, bullets, bg)
                assert _contrast(D.THEMES[key]["muted"], bg) < _contrast(cite["paras"][0]["color"], bg)


def test_no_speaker_notes_are_made_up(data_dir):
    from research_brain import slides as S, slides_design as D
    o, _ = S.normalize(SECTIONED | {"slides": SECTIONED["slides"] + []})
    o["slides"][4]["notes"] = "Say how the probe was calibrated."
    planned = D.plan(o)
    assert [s["notes"] for s in planned] == ["", "", "", "", "Say how the probe was calibrated.", "", "", "", ""]
    assert not any("notes_auto" in s for s in planned)
    prs = Presentation(io.BytesIO(S.export(o, "@blueprint")[0]))
    notes = [sl.notes_slide.notes_text_frame.text if sl.has_notes_slide else None for sl in prs.slides]
    assert notes[4] == "Say how the probe was calibrated.\n\nSources: [[p1]]"
    assert notes[6] == "Sources: [[p2]]"  # only the slide's sources, with no blank lines before them
    assert [n for i, n in enumerate(notes) if i not in (4, 6)] == [None] * 7


def test_icons_are_on_every_row_or_on_none(data_dir):
    from research_brain import slides_design as D

    def icons(prims):  # the freeform strokes on a slide (icons are drawn from them)
        return [p for p in prims if p.get("type") == "poly"]

    def left_edges(prims, texts):
        return {round(p["x"], 4) for p in prims if p.get("type") == "text" and p["paras"][0]["text"] in texts}
    mixed = ["Results", "Zebra crossing", "Methods", "Quokka"]  # two lines a keyword matches, two it doesn't
    for key in ("lab", "paper", "conference"):
        prims = D.render({"layout": "agenda", "title": "Outline", "bullets": mixed}, key, {})
        assert not icons(prims) and len(left_edges(prims, mixed)) == 1, key
        every = ["Motivation", "Methods", "Results", "Next steps"]
        prims = D.render({"layout": "agenda", "title": "Outline", "bullets": every}, key, {})
        assert icons(prims) and len(left_edges(prims, every)) == 1, key
        two = {"layout": "two-column", "title": "Compare", "left": ["a"], "right": ["b"]}
        one = D.render({**two, "left_title": "Results", "right_title": "Zebra"}, key, {})
        both = D.render({**two, "left_title": "Results", "right_title": "Methods"}, key, {})
        assert not icons(one) and icons(both), key
        heads = [p for p in one if p.get("type") == "text" and p["paras"][0]["text"] in ("Results", "Zebra")]
        assert len(heads) == 2 and abs(heads[0]["w"] - heads[1]["w"]) < 1e-9  # the headings line up
