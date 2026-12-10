"""A deck made from your PowerPoint template is the template (app/slides.py template_deck, app/slides_ooxml.py):
realistic templates are built here (a logo and a coloured bar on the master, a line, custom theme fonts and colours,
footer, date and slide-number placeholders, several layouts, 4:3 and 16:9, with and without sample slides) and a
deck made from each is checked in the .pptx itself: every slide on one of the template's layouts, the master's
artwork there, the theme's fonts and colours carried over, slide numbers that count 1, 2, 3 ..., the footer and date
text, placeholders where the layout has them, the slide size. The preview is read back from the same file.
"""
from __future__ import annotations

import copy
import io
import re
import shutil
import subprocess

import pytest

pytest.importorskip("pptx")
from pptx import Presentation  # noqa: E402
from pptx.dml.color import RGBColor  # noqa: E402
from pptx.enum.dml import MSO_THEME_COLOR  # noqa: E402
from pptx.enum.shapes import MSO_CONNECTOR, MSO_SHAPE  # noqa: E402
from pptx.opc.constants import RELATIONSHIP_TYPE as RT  # noqa: E402
from pptx.util import Emu, Pt  # noqa: E402

from test_agents import data_dir  # noqa: E402,F401  (fixture)

A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
P = "{http://schemas.openxmlformats.org/presentationml/2006/main}"
R = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"


def _png(w, h, color) -> bytes:
    from PIL import Image
    buf = io.BytesIO()
    Image.new("RGBA", (w, h), color).save(buf, "PNG")
    return buf.getvalue()


def _widen(prs) -> None:
    """16:9, with every position on the master and layouts scaled (as PowerPoint's Slide Size does)."""
    old_w, new_w = prs.slide_width, Emu(int(13.333 * 914400))
    k = new_w / old_w
    for part in [prs.slide_master] + list(prs.slide_layouts):
        for off in part.element.iter(f"{A}off"):
            off.set("x", str(int(int(off.get("x", "0")) * k)))
        for ext in part.element.iter(f"{A}ext"):
            if ext.get("cx") is not None:
                ext.set("cx", str(int(int(ext.get("cx")) * k)))
    prs.slide_width = new_w


def _theme(prs, heading: str, body: str, colors: dict) -> None:
    part = prs.slide_master.part.part_related_by(RT.THEME)
    xml = part.blob.decode("utf-8")
    xml = re.sub(r'(<a:majorFont><a:latin typeface=")[^"]*"', rf'\g<1>{heading}"', xml)
    xml = re.sub(r'(<a:minorFont><a:latin typeface=")[^"]*"', rf'\g<1>{body}"', xml)
    for name, val in colors.items():
        xml = re.sub(rf"<a:{name}>.*?</a:{name}>", f'<a:{name}><a:srgbClr val="{val}"/></a:{name}>', xml, count=1, flags=re.S)
    part._blob = xml.encode("utf-8")


def _to_master(prs, make) -> None:
    """A shape made on a scratch slide by make(slide), moved onto the master (behind its placeholders)."""
    scratch = prs.slides.add_slide(prs.slide_layouts[6])
    shp = make(scratch)
    el = copy.deepcopy(shp._element)
    master = prs.slide_master
    blip = el.find(f".//{A}blip")
    if blip is not None:
        rid = master.part.relate_to(scratch.part.related_part(blip.get(f"{R}embed")), RT.IMAGE)
        blip.set(f"{R}embed", rid)
    tree = master.shapes._spTree
    tree.insert(2, el)  # after nvGrpSpPr and grpSpPr: drawn first
    lst = prs.slides._sldIdLst
    prs.part.drop_rel(lst[-1].rId)
    lst.remove(lst[-1])


def _set_text(ph_el, text: str | None = None, field: str | None = None) -> None:
    """A placeholder element's text: plain, or a field (slidenum, datetime1) as PowerPoint writes one."""
    tx = ph_el.find(f"{P}txBody")
    for p in tx.findall(f"{A}p"):
        tx.remove(p)
    p = tx.makeelement(f"{A}p", {})
    if field:
        f = p.makeelement(f"{A}fld", {"id": "{1D2C3B4A-0000-4000-8000-000000000001}", "type": field})
        f.append(f.makeelement(f"{A}rPr", {"lang": "en-US"}))
        t = f.makeelement(f"{A}t", {})
        t.text = "‹#›" if field == "slidenum" else "1/1/2026"
        f.append(t)
        p.append(f)
    elif text:
        r = p.makeelement(f"{A}r", {})
        r.append(r.makeelement(f"{A}rPr", {"lang": "en-US"}))
        t = r.makeelement(f"{A}t", {})
        t.text = text
        r.append(t)
        p.append(r)
    tx.append(p)


def _hf_placeholders(part):
    out = {}
    for el in part.element.find(f"{P}cSld/{P}spTree"):
        ph = el.find(f"{P}nvSpPr/{P}nvPr/{P}ph")
        if ph is not None and ph.get("type") in ("dt", "ftr", "sldNum"):
            out[ph.get("type")] = el
    return out


def build_template(*, wide=True, heading="Georgia", body="Verdana", accent="C8102E", dark="1B2A41", light="FFFFFF",
                   footer="Acme Lab, internal", date="March 2026", hf=True, samples=0, title_dark=True,
                   rename=None, bar_on_top=True, title_size=40, body_size=22) -> bytes:
    """A realistic template: theme fonts and colours, a coloured bar and a thin line and a logo on the master, the
    master's title and body styles (sizes, a coloured square bullet), the footer, date and slide number filled in on
    every layout, a dark title layout (its colours mapped light on dark), optionally its own sample slides."""
    prs = Presentation()
    if wide:
        _widen(prs)
    sw, sh = prs.slide_width, prs.slide_height
    _theme(prs, heading, body, {"dk1": "111111", "lt1": light, "dk2": dark, "accent1": accent, "accent2": "2E7D32",
                                "hlink": "0B5394"})
    master = prs.slide_master
    # the master's text: titles in the theme heading font at title_size, body text at body_size with a square bullet
    tx = master.element.find(f"{P}txStyles")
    t1 = tx.find(f"{P}titleStyle/{A}lvl1pPr/{A}defRPr")
    t1.set("sz", str(title_size * 100))
    t1.set("b", "1")
    b1 = tx.find(f"{P}bodyStyle/{A}lvl1pPr")
    b1.find(f"{A}defRPr").set("sz", str(body_size * 100))
    for el in list(b1):
        if el.tag in (f"{A}buChar", f"{A}buFont", f"{A}buClr"):
            b1.remove(el)
    clr = b1.makeelement(f"{A}buClr", {})
    clr.append(clr.makeelement(f"{A}schemeClr", {"val": "accent1"}))
    b1.insert(list(b1).index(b1.find(f"{A}lnSpc")) + 2 if b1.find(f"{A}lnSpc") is not None else 0, clr)
    b1.insert(list(b1).index(clr) + 1, b1.makeelement(f"{A}buFont", {"typeface": "Arial"}))
    b1.insert(list(b1).index(clr) + 2, b1.makeelement(f"{A}buChar", {"char": "■"}))
    # artwork: a bar in the accent colour, a thin line under the title area, the logo at the top right
    bar_h = int(sh * 0.035)

    def bar(s):
        shp = s.shapes.add_shape(MSO_SHAPE.RECTANGLE, 0, 0 if bar_on_top else sh - bar_h, sw, bar_h)
        shp.name = "Brand bar"
        shp.fill.solid()
        shp.fill.fore_color.theme_color = MSO_THEME_COLOR.ACCENT_1
        shp.line.fill.background()
        return shp
    _to_master(prs, bar)

    def line(s):
        ln = s.shapes.add_connector(MSO_CONNECTOR.STRAIGHT, int(sw * 0.05), int(sh * 0.86), int(sw * 0.95), int(sh * 0.86))
        ln.name = "Footer rule"
        ln.line.color.rgb = RGBColor(0x99, 0x99, 0x99)
        ln.line.width = Pt(1)
        return ln
    _to_master(prs, line)

    def logo(s):
        pic = s.shapes.add_picture(io.BytesIO(_png(120, 60, (20, 60, 140, 255))), int(sw * 0.86), int(sh * 0.05),
                                   int(sw * 0.1), int(sw * 0.05))
        pic.name = "Logo"
        return pic
    _to_master(prs, logo)
    # footer, date and slide number on the master and every layout (as PowerPoint's Header and Footer fills them)
    for part in [master] + list(prs.slide_layouts):
        hfs = _hf_placeholders(part)
        if "ftr" in hfs:
            _set_text(hfs["ftr"], footer)
        if "dt" in hfs:
            _set_text(hfs["dt"], date)
        if "sldNum" in hfs:
            _set_text(hfs["sldNum"], field="slidenum")
    if hf:  # Header and Footer: slide number, footer and date on (the header is for notes pages)
        hfel = master.element.makeelement(f"{P}hf", {"hdr": "0"})
        master.element.find(f"{P}txStyles").addprevious(hfel)
    title_layout = prs.slide_layouts[0]
    if title_dark:
        fill = title_layout.background.fill
        fill.solid()
        fill.fore_color.rgb = RGBColor.from_string(dark)
        ov = title_layout.element.find(f"{P}clrMapOvr")
        if ov is None:
            ov = title_layout.element.makeelement(f"{P}clrMapOvr", {})
            title_layout.element.append(ov)
        for c in list(ov):
            ov.remove(c)
        ov.append(ov.makeelement(f"{A}overrideClrMapping", {
            "bg1": "dk1", "tx1": "lt1", "bg2": "dk2", "tx2": "lt2", "accent1": "accent1", "accent2": "accent2",
            "accent3": "accent3", "accent4": "accent4", "accent5": "accent5", "accent6": "accent6", "hlink": "hlink",
            "folHlink": "folHlink"}))
    if rename:
        for layout in prs.slide_layouts:
            if layout.name in rename:
                layout.element.find(f"{P}cSld").set("name", rename[layout.name])
    # the template's own sample slides, as a deck made in PowerPoint has them: footer and number on content
    # slides, none on the title slide
    for i in range(samples):
        layout = prs.slide_layouts[0 if i == 0 else 1]
        s = prs.slides.add_slide(layout)
        s.shapes.title.text = "Sample title" if i == 0 else f"Sample content {i}"
        if i:
            for t, el in _hf_placeholders(layout).items():
                cp = copy.deepcopy(el)
                sppr = cp.find(f"{P}spPr")
                for c in list(sppr):
                    sppr.remove(c)
                cp.find(f"{P}nvSpPr/{P}cNvPr").set("id", str(100 + len(list(s.shapes._spTree))))
                if t == "ftr":
                    _set_text(cp, footer + " (sample)")
                s.shapes._spTree.append(cp)
    buf = io.BytesIO()
    prs.save(buf)
    return buf.getvalue()


DECK = {"title": "Plasma breathing", "as_is": True, "slides": [
    {"layout": "title", "title": "Plasma breathing modes", "subtitle": "Group meeting"},
    {"layout": "bullets", "title": "Why it matters", "bullets": ["Oscillates at 10 to 30 kHz", ["sub point"], "Limits efficiency"],
     "notes": "Start with the spectrum."},
    {"layout": "two-column", "title": "Two models", "left": ["predator prey", "zero-D"], "right": ["fluid", "PIC"]},
    {"layout": "section", "title": "Results"},
    {"layout": "bullets", "title": "What we found", "bullets": ["Pulsing tames it", "18% duty is best"]},
]}

TEMPLATES = {
    "wide-hf": dict(wide=True, heading="Georgia", body="Verdana", accent="C8102E", hf=True, samples=0),
    "standard-samples": dict(wide=False, heading="Trebuchet MS", body="Arial", accent="0F6B5E", dark="22313F", hf=False,
                             samples=3, footer="Oak Ridge seminar", date="2 Dec 2026", bar_on_top=False),
    "renamed-layouts": dict(wide=True, heading="Times New Roman", body="Tahoma", accent="E0A100", hf=True, samples=0,
                            rename={"Title Slide": "Cover", "Title and Content": "Content", "Section Header": "Divider",
                                    "Two Content": "Two columns"}),
}


def _texts_of(prims, role=None) -> list[str]:
    return ["".join(r["text"] for q in p["paras"] for r in q["runs"]) for p in prims
            if p["type"] == "text" and (role is None or p.get("role") == role)]


def _make(name):
    from research_brain import slides as S
    raw = build_template(**TEMPLATES[name])
    t = S.add_template(f"{name}.pptx", raw)
    o, _w = S.normalize(DECK)
    out, _n = S.export(o, t["id"])
    return S, t, raw, Presentation(io.BytesIO(raw)), Presentation(io.BytesIO(out)), out


@pytest.mark.parametrize("name", list(TEMPLATES))
def test_a_deck_made_from_a_template_is_the_template(data_dir, name):
    from research_brain import slides_ooxml as X
    spec = TEMPLATES[name]
    S, t, raw, tpl, prs, out = _make(name)
    slides = list(prs.slides)
    assert len(slides) == 5
    # the slide size of the template
    assert (prs.slide_width, prs.slide_height) == (tpl.slide_width, tpl.slide_height)
    assert abs(prs.slide_width / prs.slide_height - (16 / 9 if spec["wide"] else 4 / 3)) < 0.01
    # every slide on one of the template's own layouts, of its one master (nothing else added)
    names = [l.name for l in tpl.slide_layouts]
    assert len(prs.slide_masters) == len(tpl.slide_masters) == 1
    assert [l.name for l in prs.slide_layouts] == names
    used = [s.slide_layout.name for s in slides]
    assert all(u in names for u in used)
    ren = spec.get("rename") or {}
    want = [ren.get(n, n) for n in ("Title Slide", "Title and Content", "Two Content", "Section Header", "Title and Content")]
    assert used == want, used
    # the master's artwork: the bar, the rule and the logo, untouched
    shapes = {sh.name: sh for sh in prs.slide_master.shapes}
    assert {"Brand bar", "Footer rule", "Logo"} <= set(shapes)
    assert shapes["Brand bar"]._element.find(f".//{A}schemeClr").get("val") == "accent1"
    assert shapes["Logo"].image.blob[:4] == b"\x89PNG"
    # the theme's fonts and colours
    th = prs.slide_master.part.part_related_by(RT.THEME).blob.decode()
    assert f'<a:majorFont><a:latin typeface="{spec["heading"]}"' in th and f'<a:minorFont><a:latin typeface="{spec["body"]}"' in th
    assert f'<a:accent1><a:srgbClr val="{spec["accent"]}"/>' in th
    # the text inherits them: no font, size or colour written over the template's on the slides' own text
    for s in slides:
        for sh in s.placeholders:
            for r in sh._element.iter(f"{A}rPr"):
                assert r.get("sz") is None and r.find(f"{A}latin") is None and r.find(f"{A}solidFill") is None, (s.slide_layout.name, sh.name)
    # slide numbers: a slidenum field on each slide (where the template shows them) that reads 1, 2, 3 ...
    nums = []
    for i, s in enumerate(slides):
        flds = s.shapes._spTree.findall(f".//{A}fld[@type='slidenum']")
        if flds:
            assert len(flds) == 1
            nums.append((i + 1, flds[0].find(f"{A}t").text))
    if spec["samples"]:  # like its sample slides: numbered content slides, an unnumbered title slide
        assert [n for n, _ in nums] == [2, 3, 4, 5]
    else:
        assert [n for n, _ in nums] == [1, 2, 3, 4, 5]
    assert all(str(n) == txt for n, txt in nums)
    # the footer and date text, in the template's own footer and date placeholders
    footer = spec.get("footer", "Acme Lab, internal") + (" (sample)" if spec["samples"] else "")
    date = spec.get("date", "March 2026")
    for i, s in enumerate(slides):
        hf = {ph.placeholder_format.type.name: ph for ph in s.placeholders}
        if spec["samples"] and i == 0:
            assert "FOOTER" not in hf and "SLIDE_NUMBER" not in hf
            continue
        assert hf["FOOTER"].text_frame.text == footer
        if not spec["samples"]:
            assert hf["DATE"].text_frame.text == date
    # placeholders where the layout has them: inherited (no position of their own) or exactly the layout's
    for s in slides:
        for ph in s.placeholders:
            if ph.__class__.__name__ == "PlaceholderPicture":
                continue
            xf = ph._element.find(f"{P}spPr/{A}xfrm")
            lay = X._match_ph(s.slide_layout.element, X._ph(ph._element))
            assert lay is not None, ph.name
            if xf is not None:
                lx = lay.find(f"{P}spPr/{A}xfrm")
                assert X._xfrm(xf)[:4] == X._xfrm(lx)[:4]
    # notes in the notes page
    assert slides[1].notes_slide.notes_text_frame.text == "Start with the spectrum."

    # the preview: read back from the same file, slide by slide
    pv = S.preview(S.normalize(DECK)[0], t["id"])
    assert pv["theme"]["rendered"] and len(pv["prims"]) == 5
    assert abs(pv["theme"]["aspect"] - prs.slide_width / prs.slide_height) < 0.001
    for i, prims in enumerate(pv["prims"]):
        bg = prims[0]
        assert bg["role"] == "bg"
        if i == 0:  # the dark title layout
            assert bg["fill"].upper() == "#" + spec.get("dark", "1B2A41")
            assert _texts_of(prims, "ctrTitle") == ["Plasma breathing modes"]
            title = next(p for p in prims if p.get("role") == "ctrTitle")
            assert title["paras"][0]["runs"][0]["color"].upper() == "#FFFFFF"  # light on dark: the colour map
        else:
            assert bg["fill"].upper() == "#FFFFFF"
        acc = "#" + spec["accent"]
        assert any(p["type"] == "rect" and (p.get("fill") or "").upper() == acc for p in prims), "the bar"
        assert any(p["type"] == "pic" and p.get("src", "").startswith("/api/slides/asset/") for p in prims), "the logo"
        assert any(p["type"] == "line" for p in prims), "the rule"
        shown = _texts_of(prims, "sldNum")
        assert shown == ([str(i + 1)] if (not spec["samples"] or i) else [])
    heads = [p for p in pv["prims"][1] if p.get("role") == "title"]
    run = heads[0]["paras"][0]["runs"][0]
    assert run["font"] == spec["heading"] and run.get("bold")
    k = 960 / (prs.slide_width / 12700)
    assert abs(run["size"] - 40 * k) < 0.01
    body = next(p for p in pv["prims"][1] if p.get("role") == "obj")
    para = body["paras"][0]
    assert para["runs"][0]["font"] == spec["body"] and para["bullet"] == "■"
    assert para["bcolor"].upper() == "#" + spec["accent"]
    assert abs(para["runs"][0]["size"] - 22 * k) < 0.01
    # the same boxes as the layout
    lay_title = X._match_ph(prs.slides[1].slide_layout.element, X._ph(prs.slides[1].shapes.title._element))
    lx = X._xfrm(lay_title.find(f"{P}spPr/{A}xfrm"))
    if lx is None:  # the layout's title is where the master's is
        m = X._match_ph(prs.slide_master.element, X._ph(lay_title), master_level=True)
        lx = X._xfrm(m.find(f"{P}spPr/{A}xfrm"))
    assert abs(heads[0]["x"] - lx[0] / prs.slide_width) < 1e-4 and abs(heads[0]["w"] - lx[2] / prs.slide_width) < 1e-4


def test_your_text_settings_go_on_top_of_the_template(data_dir):
    """"Titles bigger", "Garamond for the body": only what you asked changes, the rest stays the template's."""
    from research_brain import slides as S
    t = S.add_template("Lab.pptx", build_template(**TEMPLATES["wide-hf"]))
    o, _w = S.normalize({**DECK, "type": {"heading": {"scale": 1.25}, "body": {"font": "Garamond"}}})
    prs = Presentation(io.BytesIO(S.export(o, t["id"])[0]))
    s = prs.slides[1]
    title_runs = [r for p in s.shapes.title.text_frame.paragraphs for r in p.runs]
    assert all(abs(r.font.size.pt - 50) < 0.01 for r in title_runs)  # 1.25 x the template's own 40 pt
    assert all(r.font.name is None for r in title_runs)  # still the template's heading font
    body = next(ph for ph in s.placeholders if ph.placeholder_format.idx == 1)
    runs = [r for p in body.text_frame.paragraphs for r in p.runs]
    assert runs and all(r.font.name == "Garamond" and r.font.size is None for r in runs)  # its own size kept
    # the theme, the master and the footer are the template's
    assert {"Brand bar", "Logo"} <= {sh.name for sh in prs.slide_master.shapes}
    pv = S.preview(o, t["id"])
    head = next(p for p in pv["prims"][1] if p.get("role") == "title")["paras"][0]["runs"][0]
    assert head["font"] == "Georgia" and abs(head["size"] - 50) < 0.01
    bod = next(p for p in pv["prims"][1] if p.get("role") == "obj")["paras"][0]["runs"][0]
    assert bod["font"] == "Garamond" and abs(bod["size"] - 22) < 0.01


def test_long_text_shrinks_as_powerpoint_does_from_the_templates_sizes(data_dir):
    from research_brain import slides as S
    # a template with big body text (40 pt): what fits the app's own plan overflows the template's box
    t = S.add_template("Lab.pptx", build_template(**{**TEMPLATES["wide-hf"], "body_size": 40}))
    long = [f"Point number {i}, which runs well past the end of its first line" for i in range(5)]
    o, _w = S.normalize({"title": "T", "as_is": True, "slides": [{"layout": "bullets", "title": "Many", "bullets": long}]})
    prs = Presentation(io.BytesIO(S.export(o, t["id"])[0]))
    body = next(ph for ph in prs.slides[0].placeholders if ph.placeholder_format.idx == 1)
    na = body._element.find(f".//{A}bodyPr/{A}normAutofit")
    assert na is not None and 40000 <= int(na.get("fontScale")) < 100000
    assert all(r.font.size is None for p in body.text_frame.paragraphs for r in p.runs)  # the template's sizes
    pv = S.preview(o, t["id"])
    para = next(p for p in pv["prims"][0] if p.get("role") == "obj")["paras"][0]
    assert para["runs"][0]["size"] < 40 * 0.95


def test_fonts_missing_here_are_named_with_their_stand_in(data_dir, monkeypatch):
    from research_brain import slides as S, slides_fonts as F
    monkeypatch.setattr(F, "_installed", {"carlito", "arial", "georgia"})
    t = S.add_template("Corp.pptx", build_template(**{**TEMPLATES["wide-hf"], "heading": "Calibri", "body": "Aptos"}))
    rep = {r["font"]: r for r in t["font_report"]}
    assert rep["Calibri"]["shown_as"] == "Carlito" and rep["Calibri"]["metric"]
    assert rep["Aptos"]["shown_as"] == "Carlito" and not rep["Aptos"]["metric"]  # no font has Aptos's widths
    assert "Calibri (shown as Carlito, the same widths)" in t["font_note"] and "Aptos" in t["font_note"]
    pv = S.preview(S.normalize(DECK)[0], t["id"])
    assert "Aptos" in pv["theme"]["font_note"]
    assert F.css("Calibri").startswith("'Calibri', 'Carlito'")
    monkeypatch.setattr(F, "_installed", {"calibri", "aptos"})
    assert F.note(F.report(["Calibri", "Aptos"])) == ""


def test_embedded_fonts_are_read_for_the_preview(data_dir):
    """A font embedded in the .pptx (an EOT without compression, as PowerPoint embeds them) reaches the page."""
    import struct
    from research_brain import slides as S, slides_fonts as F
    ttf = b"\x00\x01\x00\x00" + b"\x00" * 60
    eot = struct.pack("<IIII", 0, len(ttf), 0x00020001, 0) + b"\x00" * 64
    eot = struct.pack("<IIII", len(eot) + len(ttf), len(ttf), 0x00020001, 0) + eot[16:] + ttf
    assert F._eot_to_sfnt(eot) == ttf
    assert F._eot_to_sfnt(struct.pack("<IIII", 200, 100, 0x00020001, 0x4) + b"\x00" * 200) is None  # compressed
    assert F._eot_to_sfnt(ttf) == ttf
    # in a template
    raw = build_template(**TEMPLATES["wide-hf"])
    prs = Presentation(io.BytesIO(raw))
    from pptx.opc.package import Part
    from pptx.opc.packuri import PackURI
    part = Part(PackURI("/ppt/fonts/font1.fntdata"), "application/x-fontdata", prs.part.package, eot)
    rid = prs.part.relate_to(part, "http://schemas.openxmlformats.org/officeDocument/2006/relationships/font")
    lst = prs.part._element.makeelement(f"{P}embeddedFontLst", {})
    ef = lst.makeelement(f"{P}embeddedFont", {})
    ef.append(ef.makeelement(f"{P}font", {"typeface": "Lab Sans"}))
    ef.append(ef.makeelement(f"{P}regular", {f"{R}id": rid}))
    lst.append(ef)
    prs.part._element.find(f"{P}notesSz").addnext(lst)
    buf = io.BytesIO()
    prs.save(buf)
    t = S.add_template("Embedded.pptx", buf.getvalue())
    faces = S.font_info(t["id"], ["Lab Sans"])["faces"]
    assert faces and faces[0]["family"] == "Lab Sans" and faces[0]["url"].startswith("/api/slides/asset/")
    from research_brain import slides_ooxml as X
    assert X.asset(faces[0]["url"].rsplit("/", 1)[1])[1] == ttf
    # the deck keeps the embedded font
    out = Presentation(io.BytesIO(S.export(S.normalize(DECK)[0], t["id"])[0]))
    assert out.part._element.find(f"{P}embeddedFontLst") is not None


def test_other_powerpoint_kinds_are_read_and_others_say_what_to_do(data_dir):
    from research_brain import slides as S
    raw = build_template(**TEMPLATES["wide-hf"])
    import zipfile
    zin = zipfile.ZipFile(io.BytesIO(raw))
    for main in S.OTHER_MAINS:
        out = io.BytesIO()
        with zipfile.ZipFile(out, "w") as z:
            for it in zin.infolist():
                d = zin.read(it.filename)
                if it.filename == "[Content_Types].xml":
                    d = d.replace(S.PPTX_MAIN, main)
                z.writestr(it.filename, d)
        Presentation(io.BytesIO(S.potx_to_pptx(out.getvalue())))  # opens: a .ppsx, .pptm, .potm, .ppsm


def test_api_tells_keynote_and_pdf_apart(tmp_path, monkeypatch, data_dir):
    from rb_app import load_server
    from fastapi.testclient import TestClient
    srv = load_server(monkeypatch, tmp_path, fake_claude=False, RB_MEMORY_WATCH="0", RB_WATCH="0")
    with TestClient(srv.app) as c:
        r = c.post("/api/slides/templates", files={"file": ("Talk.key", b"PK..", "application/octet-stream")})
        assert r.status_code == 400 and "Export To" in r.json()["detail"]
        r = c.post("/api/slides/templates", files={"file": ("Talk.pdf", b"%PDF", "application/pdf")})
        assert r.status_code == 400 and ".pptx" in r.json()["detail"]
        r = c.post("/api/slides/templates", files={"file": ("Lab.pptx", build_template(**TEMPLATES["wide-hf"]), "application/octet-stream")})
        assert r.status_code == 200 and "font_report" in r.json()
        pv = c.post("/api/slides/preview", json={"outline": DECK}).json()
        logo = next(p for p in pv["prims"][1] if p["type"] == "pic")
        got = c.get(logo["src"])
        assert got.status_code == 200 and got.headers["content-type"] == "image/png" and got.content[:4] == b"\x89PNG"
        assert c.get("/api/slides/asset/../../etc").status_code == 404
        assert c.get("/api/slides/asset/0123456789abcdef01234567.svg").status_code == 404


# ---------------------------------------------------------------- against a real renderer, when there is one
def _soffice():
    for name in ("soffice", "libreoffice"):
        p = shutil.which(name)
        if p:
            return p
    for p in ("/Applications/LibreOffice.app/Contents/MacOS/soffice", r"C:\Program Files\LibreOffice\program\soffice.exe"):
        try:
            import os
            if os.path.exists(p):
                return p
        except Exception:
            pass
    return None


def _render_png(pptx: bytes, out_dir, stem: str):
    """The deck's first slide as a PNG by LibreOffice."""
    src = out_dir / f"{stem}.pptx"
    src.write_bytes(pptx)
    subprocess.run([_soffice(), "--headless", "--convert-to", "png", "--outdir", str(out_dir), str(src)],
                   capture_output=True, timeout=180)
    png = out_dir / f"{stem}.png"
    return png if png.exists() else None


def _only_slide(prs_bytes: bytes, index: int) -> bytes:
    prs = Presentation(io.BytesIO(prs_bytes))
    lst = prs.slides._sldIdLst
    for i, sld in enumerate(list(lst)):
        if i != index:
            prs.part.drop_rel(sld.rId)
            lst.remove(sld)
    buf = io.BytesIO()
    prs.save(buf)
    return buf.getvalue()


@pytest.mark.skipif(_soffice() is None, reason="LibreOffice isn't installed here")
def test_a_generated_slide_looks_like_the_templates_own(data_dir, tmp_path):
    """The template's sample content slide and a generated content slide, both rendered by LibreOffice: the same
    background, bar, logo and footer (the pixels outside the title and text differ little)."""
    from PIL import Image, ImageChops
    from research_brain import slides as S
    raw = build_template(**TEMPLATES["standard-samples"])
    t = S.add_template("Seminar.pptx", raw)
    o, _w = S.normalize(DECK)
    out = S.export(o, t["id"])[0]
    a = _render_png(_only_slide(raw, 1), tmp_path, "template")
    b = _render_png(_only_slide(out, 1), tmp_path, "generated")
    if a is None or b is None:
        pytest.skip("LibreOffice made no picture")
    ia, ib = Image.open(a).convert("L"), Image.open(b).convert("L")
    assert ia.size == ib.size
    w, h = ia.size
    # the frame: the top 12 % and the bottom 18 % (bar, logo, rule, footer, date), the slide number box aside
    for box in ((0, 0, w, int(h * 0.04)), (0, int(h * 0.84), int(w * 0.7), h)):
        diff = ImageChops.difference(ia.crop(box), ib.crop(box))
        mean = sum(i * n for i, n in enumerate(diff.histogram())) / max(1, diff.size[0] * diff.size[1])
        assert mean < 6, (box, mean)
