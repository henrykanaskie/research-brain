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
    from app import slides as S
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
    from app import slides as S
    prs = Presentation(io.BytesIO(_template()))
    chosen = {k: l.name for k, l in S.choose_layouts(prs).items()}
    assert chosen["title"] == "Title Slide" and chosen["bullets"] == "Title and Content"
    assert chosen["two-column"] == "Two Content" and chosen["section"] == "Section Header"
    assert chosen["figure"] == "Picture with Caption"


def test_the_templates_look_for_the_preview(data_dir, tmp_path):
    from app import slides as S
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
    from app import slides as S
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
    from app import slides as S
    o, _ = S.normalize({"title": "No template", "slides": [{"layout": "figure", "title": "F", "figure": 2},
                                                            {"layout": "bullets", "title": "B", "bullets": ["x"]}]})
    raw, _ = S.export(o, "", {"1": _png(), "2": "data:image/gif;base64,R0lGOD"})  # not PNG or JPEG: left out
    prs = Presentation(io.BytesIO(raw))
    assert abs(prs.slide_width / prs.slide_height - 16 / 9) < 0.01  # the built-in one is 16:9
    assert len(prs.slides) == 2 and _pictures(prs.slides[0]) == 0 and _texts(prs.slides[1]) == ["B", "x"]


def test_templates_are_kept_and_one_is_the_default(data_dir):
    from app import slides as S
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
    assert c.get("/api/slides/templates").json() == {"templates": [], "default": ""}


def test_revise_and_repair_with_any_agent(server, registry):
    from app import agents, formats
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
    """What the click-through found: with the built-in template the preview showed navy bold titles while the
    file has black plain ones (the master's title style), and a figure slide with no figure came out as an
    empty picture box."""
    from app import slides as S
    th = S.theme("")
    assert th["title_style"].get("color") == "#000000" and not th["title_style"].get("bold")
    assert th["title_style"].get("font") == th["fonts"]["major"]
    assert th["body_style"].get("color") == "#000000"
    assert th["name"] == "Built-in (plain)"
    # an uploaded default: asking for the built-in look is "__none__", not filed under the default
    tid = S.add_template("Lab.pptx", _template())["id"]
    assert S.default_id() == tid and S.theme("")["template"] == tid and S.theme("__none__")["template"] == "__none__"
    o, _ = S.normalize({"title": "T", "slides": [
        {"layout": "figure", "title": "No picture here", "figure": 4, "caption": "What it would show", "bullets": ["a point"]},
        {"layout": "figure", "title": "With one", "figure": 1}]})
    raw, _ = S.export(o, "__none__", {"1": _png()})
    prs = Presentation(io.BytesIO(raw))
    first, second = prs.slides[0], prs.slides[1]
    ph_types = {ph.placeholder_format.type for ph in first.placeholders}
    from pptx.enum.shapes import PP_PLACEHOLDER as P
    assert P.PICTURE not in ph_types and _pictures(first) == 0
    assert _texts(first) == ["No picture here", "a point\nWhat it would show"]
    assert _pictures(second) == 1
