"""A built-in look in the .pptx is a real slide master with slide layouts, and the slides stand on them.

For every built-in theme: one master with a background, the theme's colours and bundled fonts in the theme part and
title, body, date, footer and slide-number placeholders; a named layout for each of the app's layouts; every slide on
one of them with its title and body in placeholders and no background rectangle of its own; a package whose
relationships all resolve; and equations, notes, slide numbers, alternative text and embedded fonts as before.
"""
from __future__ import annotations

import base64
import io
import posixpath
import re
import sys
import zipfile
from pathlib import Path

import pytest
from lxml import etree

pytest.importorskip("pptx")
from pptx import Presentation  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent))
import slidefile  # noqa: E402
from test_agents import data_dir  # noqa: E402,F401  (fixture)

from research_brain import slides as S  # noqa: E402
from research_brain import slides_design as D  # noqa: E402
from research_brain import slides_fonts as Fo  # noqa: E402
from research_brain import slides_master as M  # noqa: E402

A = slidefile.A
P = slidefile.P
REL = "{http://schemas.openxmlformats.org/package/2006/relationships}"
CT = "{http://schemas.openxmlformats.org/package/2006/content-types}"
CAPTION = "Peak-to-peak amplitude against duty cycle at 1.5 kW"

DECK = {"title": "Pulsed anode flow for breathing-mode control", "slides": [
    {"layout": "title", "title": "Pulsed anode flow tames the breathing mode", "subtitle": "A. Researcher, Plasma Lab",
     "notes": "Say the one-sentence result first."},
    {"layout": "agenda", "title": "Outline", "bullets": ["Motivation", "Method", "Results"]},
    {"layout": "section", "title": "Motivation"},
    {"layout": "bullets", "title": "Why the breathing mode limits lifetime", "bullets": [
        "Discharge current oscillates at 10 to 30 kHz", ["Predator and prey between neutrals and ions"],
        "Power units must be oversized"], "notes": "A predator-prey cycle.", "cite": ["Boeuf 1998"]},
    {"layout": "bullets", "title": "Model of the oscillation", "bullets": [
        r"Frequency scales as $f \approx \sqrt{v_i v_n}/(2\pi L)$", r"$$\frac{dn_n}{dt} = -k_i n_n n_e + \frac{n_n v_n}{L}$$"]},
    {"layout": "two-column", "title": "Passive and active control", "left_title": "Passive filter",
     "left": ["Simple and flight proven", "Adds mass"], "right_title": "Pulsed flow", "right": ["Follows the operating point", "Needs a fast valve"]},
    {"layout": "process", "title": "Method", "steps": ["Measure the current", "Find the phase", "Pulse the valve"]},
    {"layout": "table", "title": "Operating points tested", "columns": ["Point", "Power (kW)", "Amplitude (A)"],
     "rows": [["Low", "0.6", "1.8"], ["Nominal", "1.5", "4.2"]], "caption": "Amplitude at each point"},
    {"layout": "stat", "title": "Oscillation amplitude fell", "stat": "4x", "label": "smaller amplitude at 18% duty cycle"},
    {"layout": "figure", "title": "Amplitude against duty cycle", "figure": 1, "figure_layout": "full", "caption": CAPTION},
    {"layout": "figure", "title": "Amplitude and duty cycle", "figure": 1, "figure_layout": "takeaway",
     "takeaway": "Above 15% duty the amplitude drops fourfold", "caption": CAPTION},
    {"layout": "figure", "title": "Pulsing the anode flow cuts the oscillation amplitude fourfold", "figure": 1,
     "figure_layout": "assertion", "caption": CAPTION},
    {"layout": "figure", "title": "What the curve shows", "figure": 1, "figure_layout": "callouts",
     "bullets": ["Flat below 10% duty", "Sharp drop near 15%"]},
    {"layout": "image", "title": "The test stand", "figure": 1, "caption": "Thruster on the stand"},
    {"layout": "quote", "quote": "The breathing mode is the heartbeat of the Hall thruster.", "by": "J. P. Boeuf"},
    {"layout": "timeline", "title": "Path to flight", "today": True, "events": [
        {"date": "2026-03", "title": "First pulsed tests"}, {"date": "2027-02", "title": "Life test"}, {"date": "2029", "title": "Flight"}]},
    {"layout": "matrix", "title": "Ways to damp the mode", "options": ["Passive filter", "Pulsed flow"], "criteria": ["No added mass", "Flight proven"],
     "cells": [["no", "yes"], ["yes", "partial"]], "emphasis": 2},
    {"layout": "references", "title": "References", "bullets": ["Boeuf and Garrigues, J. Appl. Phys. 84, 1998", "Smith, IEPC 2021"]},
    {"layout": "closing", "title": "Thank you", "subtitle": "Questions?"},
]}
BODY_OF = {"Why the breathing mode limits lifetime": "Discharge current oscillates at 10 to 30 kHz",
           "References": "Boeuf and Garrigues, J. Appl. Phys. 84, 1998"}


def _png() -> str:
    from PIL import Image
    b = io.BytesIO()
    Image.new("RGB", (640, 400), "white").save(b, "PNG")
    return "data:image/png;base64," + base64.b64encode(b.getvalue()).decode()


_made: dict = {}


def _export(key: str) -> bytes:
    if key not in _made:
        o, _ = S.normalize(DECK)
        _made[key] = S.export({**o, "as_is": True}, "@" + key, figures={"1": _png()})[0]
    return _made[key]


def _phs(el) -> dict:
    """{placeholder type (with #idx): its shape} of a slide, layout or master."""
    out = {}
    for sp in el.iter(f"{P}sp", f"{P}pic"):
        ph = sp.find(f".//{P}nvPr/{P}ph")
        if ph is not None:
            out[(ph.get("type") or "body") + (f"#{ph.get('idx')}" if ph.get("idx") else "")] = sp
    return out


def _kinds(el) -> set:
    return {k.split("#")[0] for k in _phs(el)}


@pytest.mark.parametrize("key", list(D.THEMES))
def test_a_built_in_look_is_one_master_with_its_background_and_placeholders(data_dir, key):
    prs = Presentation(io.BytesIO(_export(key)))
    assert len(prs.slide_masters) == 1
    master = prs.slide_master.element
    bg = master.find(f"{P}cSld/{P}bg")
    assert bg is not None and bg.find(f"{P}bgPr") is not None and len(bg.find(f"{P}bgPr"))  # a real fill, not a reference
    assert _kinds(master) == {"title", "body", "dt", "ftr", "sldNum"}
    assert 'type="slidenum"' in etree.tostring(_phs(master)["sldNum#12"], encoding="unicode")
    # default text styles: a title and five levels of body text, each with its size
    st = master.find(f"{P}txStyles")
    title = st.find(f"{P}titleStyle/{A}lvl1pPr/{A}defRPr")
    body = [st.find(f"{P}bodyStyle/{A}lvl{n}pPr/{A}defRPr") for n in range(1, 6)]
    assert title is not None and int(title.get("sz")) >= 2400 and all(b is not None and int(b.get("sz")) >= 900 for b in body)
    assert int(title.get("sz")) > int(body[0].get("sz")) >= int(body[1].get("sz"))
    assert title.find(f"{A}latin").get("typeface") == "+mj-lt" and body[0].find(f"{A}latin").get("typeface") == "+mn-lt"
    assert master.find(f"{P}clrMap") is not None


@pytest.mark.parametrize("key", list(D.THEMES))
def test_the_theme_part_names_the_bundled_fonts_and_the_looks_colours(data_dir, key):
    t = D.THEMES[key]
    prs = Presentation(io.BytesIO(_export(key)))
    assert slidefile.theme_fonts(prs) == {"major": t["head"][0], "minor": t["body"][0]}
    assert Fo.embedded_names(prs) >= {t["head"][0], t["body"][0]}  # and those fonts travel in the file
    col = slidefile.theme_colours(prs)
    hx = lambda c: c.lstrip("#").upper()
    assert col["bg1"] == hx(t["bg"]) and col["tx1"] == hx(t["ink"]) and col["accent1"] == hx(t["accent"])
    assert col["accent2"] == hx(t.get("accent2") or t["accent"])
    scheme, dark = M.colour_scheme(t)
    assert set(scheme) == {"dk1", "lt1", "dk2", "lt2", "accent1", "accent2", "accent3", "accent4", "accent5", "accent6", "hlink", "folHlink"}
    cm = prs.slide_master.element.find(f"{P}clrMap")
    assert (cm.get("bg1"), cm.get("tx1")) == (("dk1", "lt1") if dark else ("lt1", "dk1"))


@pytest.mark.parametrize("key", list(D.THEMES))
def test_there_is_a_layout_for_each_of_the_apps_layouts_with_real_placeholders(data_dir, key):
    prs = Presentation(io.BytesIO(_export(key)))
    layouts = {l.name: l for l in prs.slide_layouts}
    names = [k[1] for k in M.KINDS]
    assert len(names) >= 20 and set(names) <= set(layouts) and {"Timeline", "Comparison", "Backup"} <= set(names)
    assert not {"Blank", "Title Slide", "Title and Content"} & set(layouts)  # none of an empty file's own
    for name, lay in layouts.items():
        kinds = _kinds(lay.element)
        assert {"ftr", "sldNum"} <= kinds, name
        for sp in _phs(lay.element).values():  # each placeholder says where it is
            if sp.tag == f"{P}sp" and sp.find(f".//{P}ph").get("type") not in ("dt", "ftr", "sldNum"):
                assert sp.find(f"{P}spPr/{A}xfrm/{A}ext") is not None, name
    want = {"Title": {"ctrTitle", "subTitle"}, "Bullets": {"title", "body"}, "Two columns": {"title", "body"}, "Figure": {"title", "pic"},
            "Figure and takeaway": {"title", "pic", "body"}, "Picture": {"title", "pic"}, "Quote": {"body"}, "Section": {"title"},
            "References": {"title", "body"}, "Closing": {"ctrTitle"}, "Big number": {"title", "body"}, "Table": {"title"},
            "Timeline": {"title"}, "Comparison": {"title"}, "Backup": {"title", "subTitle"}}
    for name, kinds in want.items():
        assert kinds <= _kinds(layouts[name].element), (name, _kinds(layouts[name].element))
    assert len(_phs(layouts["Two columns"].element)) >= 4 + 3  # two headings and two lists, the title, footer and number


@pytest.mark.parametrize("key", list(D.THEMES))
def test_every_slide_stands_on_a_layout_with_its_words_in_placeholders(data_dir, key):
    t = D.THEMES[key]
    prs = Presentation(io.BytesIO(_export(key)))
    o, _ = S.normalize(DECK)
    names = dict((k[0], k[1]) for k in M.KINDS)
    W, H = prs.slide_width, prs.slide_height
    for s, slide in zip(o["slides"], prs.slides):
        kind = f"figure-{D.figure_layout(s)}" if s["layout"] == "figure" else s["layout"]
        base = re.sub(r" \d+$", "", slide.slide_layout.name)  # "Bullets 2": the same layout for a title of two lines
        assert base == names[kind], (s["layout"], slide.slide_layout.name)
        phs = slidefile.placeholders(slide)
        if s.get("title") and s["layout"] != "quote":  # python-pptx reads the title where PowerPoint does
            assert slide.shapes.title is not None and slide.shapes.title.text_frame.text == s["title"]
            assert any(k in phs for k in ("title", "ctrTitle"))
        if s["title"] in BODY_OF:
            assert BODY_OF[s["title"]] in phs["body#1"]
        if s["layout"] == "quote":
            assert s["quote"] in " ".join(phs.values())
        if s.get("figure"):
            assert "pic#18" in phs
        # no rectangle covering the slide among its shapes: the background is the layout's or the master's
        for sh in slide.shapes:
            assert not (sh.width >= W * 0.98 and sh.height >= H * 0.98 and sh.shape_type != 13 and not sh.is_placeholder), (s["layout"], sh.name)
        own_bg = slide.element.find(f"{P}cSld/{P}bg")
        assert own_bg is None
    # the decoration of a slide with a header (its rule or band) is on its layout, not among the slide's shapes
    bullets = next(sl for sl in prs.slides if sl.slide_layout.name.startswith("Bullets"))
    # (what is the slide's own stays on it: its section's name above the title in Blueprint and Nature, and Chalk's
    # hand-drawn line, as long as the title is)
    loose = [sh.name for sh in bullets.shapes if not sh.is_placeholder]
    assert len(loose) <= (1 if key in ("blueprint", "nature", "chalk") else 0), loose
    lay = bullets.slide_layout.element
    deco = [sp for sp in lay.iter(f"{P}sp", f"{P}cxnSp") if sp.find(f".//{P}nvPr/{P}ph") is None]
    master_deco = [sp for sp in prs.slide_master.element.iter(f"{P}sp", f"{P}cxnSp") if sp.find(f".//{P}nvPr/{P}ph") is None]
    assert deco or master_deco or key == "minimal" or not t.get("rule", True)
    # a slide says only what differs: its title carries no font, size or colour of its own
    title = bullets.shapes.title._element
    assert title.find(f".//{A}latin") is None and title.find(f".//{A}rPr[@sz]") is None and title.find(f"{P}spPr/{A}xfrm") is None
    run = next(r for r in slidefile.runs(prs) if r["shape"] is title)
    assert run["font"] == t["head"][0] and run["size"] >= 20 and run["color"]


@pytest.mark.parametrize("key", list(D.THEMES))
def test_the_package_is_well_formed(data_dir, key):
    raw = _export(key)
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        names = set(z.namelist())
        assert len(names) == len(z.namelist())  # no part twice
        types = etree.fromstring(z.read("[Content_Types].xml"))
        defaults = {d.get("Extension").lower() for d in types.findall(f"{CT}Default")}
        overrides = {d.get("PartName"): d.get("ContentType") for d in types.findall(f"{CT}Override")}
        for n in names - {"[Content_Types].xml"}:
            assert "/" + n in overrides or n.rsplit(".", 1)[-1].lower() in defaults, n
        assert all(p.lstrip("/") in names for p in overrides)
        for n in names:
            if n.endswith(".xml") or n.endswith(".rels"):
                etree.fromstring(z.read(n))  # parses
            if not n.endswith(".rels"):
                continue
            folder = posixpath.dirname(posixpath.dirname(n))
            ids = set()
            for r in etree.fromstring(z.read(n)).findall(f"{REL}Relationship"):
                assert r.get("Id") not in ids
                ids.add(r.get("Id"))
                if r.get("TargetMode") == "External":
                    continue
                tgt = r.get("Target")
                path = tgt.lstrip("/") if tgt.startswith("/") else posixpath.normpath(posixpath.join(folder, tgt))
                assert path in names, (n, tgt)
            src = posixpath.join(folder, posixpath.basename(n)[:-5])
            if src in names and src.endswith(".xml"):  # every r:id a part uses is one of its relationships
                used = set(re.findall(r'r:(?:id|embed|link)="([^"]+)"', z.read(src).decode("utf-8")))
                assert used <= ids, (src, used - ids)
        lays = [n for n in names if re.fullmatch(r"ppt/slideLayouts/slideLayout\d+\.xml", n)]
        for n in lays:
            assert overrides["/" + n].endswith("slideLayout+xml")
            rels = z.read(n.replace("slideLayouts/", "slideLayouts/_rels/") + ".rels").decode()
            assert "slideMaster1.xml" in rels
        master = etree.fromstring(z.read("ppt/slideMasters/slideMaster1.xml"))
        ids = master.findall(f"{P}sldLayoutIdLst/{P}sldLayoutId")
        assert len(ids) == len(lays) and len({i.get("id") for i in ids}) == len(ids)
    prs = Presentation(io.BytesIO(raw))  # python-pptx opens it, and saves it again
    out = io.BytesIO()
    prs.save(out)
    assert len(Presentation(io.BytesIO(out.getvalue())).slides) == len(DECK["slides"])


@pytest.mark.parametrize("key", list(D.THEMES))
def test_equations_notes_numbers_alternative_text_and_fonts_are_still_there(data_dir, key):
    raw = _export(key)
    prs = Presentation(io.BytesIO(raw))
    slides = list(prs.slides)
    xml = [etree.tostring(s.element, encoding="unicode") for s in slides]
    assert sum(x.count("<m:oMath ") + x.count("<m:oMath>") for x in xml) >= 2 and "mc:AlternateContent" in xml[4]
    assert slides[0].has_notes_slide and "one-sentence result" in slides[0].notes_slide.notes_text_frame.text
    assert "predator-prey" in slides[3].notes_slide.notes_text_frame.text
    for n, s in enumerate(slides, 1):  # a slide-number field in the number placeholder, on every slide but the title
        flds = [r for r in slidefile.runs(prs) if r["slide"] == n and r["field"] == "slidenum"]
        assert len(flds) == (0 if n == 1 else 1), n
        if flds:
            assert flds[0]["ph"] == "sldNum" and flds[0]["text"] == str(n) and flds[0]["size"] >= 9
    assert "Boeuf 1998" in slidefile.placeholders(slides[3]).get("ftr#11", "")  # the citation is the slide's footer
    pics = [sh for s in slides for sh in s.shapes if sh.__class__.__name__ in ("Picture", "PlaceholderPicture")]
    assert len(pics) == 5
    descr = [p._element.xpath("./p:nvPicPr/p:cNvPr")[0].get("descr") for p in pics]
    assert descr[0] == CAPTION and all(descr)
    assert sum(1 for s in slides for sh in s.shapes if sh.has_table) == 1
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        assert [n for n in z.namelist() if n.startswith("ppt/fonts/")]
        assert "embeddedFontLst" in z.read("ppt/presentation.xml").decode()


def test_your_style_and_your_type_are_the_masters_own(data_dir):
    """Your colours and fonts on a built-in look go into the theme part and the master, not onto every run."""
    o, _ = S.normalize({**DECK, "type": {"heading": {"font": "Georgia", "size": 36}, "body": {"font": "Verdana", "size": 20}}})
    prs = Presentation(io.BytesIO(S.export({**o, "as_is": True}, "@lab", figures={"1": _png()})[0]))
    assert slidefile.theme_fonts(prs) == {"major": "Georgia", "minor": "Verdana"}
    title = next(sl for sl in prs.slides if sl.slide_layout.name.startswith("Bullets")).shapes.title._element
    assert title.find(f".//{A}latin") is None
    run = next(r for r in slidefile.runs(prs) if r["shape"] is title)
    assert (run["font"], run["size"]) == ("Georgia", 36)


def test_a_deck_made_by_the_app_works_as_an_uploaded_template(data_dir):
    """The file's layouts are real enough to be read back by the path that reads a lab's own template."""
    info = S.add_template("made by the app", _export("lab"))
    assert {"Title", "Section", "Bullets", "Quote", "Closing"} <= set(info["layouts"])
    o, _ = S.normalize(DECK)
    raw, _ = S.export({**o, "as_is": True}, info["id"], figures={"1": _png()})
    prs = Presentation(io.BytesIO(raw))
    assert len(prs.slides) == len(DECK["slides"])
    assert prs.slides[0].slide_layout.name == "Title" and prs.slides[2].slide_layout.name == "Section"
    assert prs.slides[3].shapes.title.text_frame.text == "Why the breathing mode limits lifetime"
