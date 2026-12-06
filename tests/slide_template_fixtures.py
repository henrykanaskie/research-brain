"""PowerPoint templates built in code, each hard for a preview in its own way (tests/test_slides_template_accuracy.py
and tests/e2e/test_slides_template_accuracy_e2e.py check the preview of a deck made from each against the .pptx):

  photo     a picture as the master's background, a logo picture and a bar on the master, 16:9
  dark43    4:3, a dark background with light text (the colour map turned over), a gradient from a corner
  odd       a custom slide size (16:10), the title at the bottom, two text areas of unequal width in unusual places,
            a picture layout with its picture on the right
  bullets   the master's own bullets (a Wingdings square in the accent colour at 80%, a dash), deep indents, 130%
            line spacing, 18 pt before each paragraph, a title set right and at the bottom of its box, text in the
            middle of its box
  nofont    theme fonts that are on no computer
  hf        footer, date and slide number on every slide
  shrink    a short text area with "shrink text on overflow", and a drop shadow on the title

SPECS says what each one is, for the checks: the fonts, sizes and colours of its title and body text.
"""
from __future__ import annotations

import io
import re

from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.util import Emu

from test_slide_template_fidelity import A, P, R, _hf_placeholders, _png, _set_text, _theme, _to_master, _widen  # noqa: F401
from pptx.opc.constants import RELATIONSHIP_TYPE as RT

DECK = {"title": "Plasma breathing", "as_is": True, "slides": [
    {"layout": "title", "title": "Plasma breathing modes", "subtitle": "Group meeting"},
    {"layout": "bullets", "title": "Why it matters",
     "bullets": ["Oscillates at 10 to 30 kHz", ["sub point one", "sub point two"], "Limits efficiency"]},
    {"layout": "two-column", "title": "Two models", "left": ["predator prey", "zero-D"], "right": ["fluid", "PIC"]},
    {"layout": "section", "title": "Results"},
    {"layout": "figure", "title": "The spectrum", "figure": 1, "caption": "Fig. 1: the measured spectrum"},
    {"layout": "quote", "quote": "The mode is a predator and prey cycle.", "by": "Fife, 1998"},
    {"layout": "closing", "title": "Questions?"},
]}
LONG = ["The breathing mode is a low frequency ionisation instability of the discharge, seen in nearly every thruster",
        "It oscillates at 10 to 30 kHz depending on the voltage, the mass flow rate and the magnetic field shape",
        ["predator and prey models capture the frequency but not the amplitude"],
        "Its amplitude can reach the mean discharge current, which stresses the power processing unit",
        "Pulsing the anode voltage at the breathing frequency locks the mode and tames it in our experiments",
        "An 18 percent duty cycle gave the best efficiency in every case we ran, across three thruster sizes",
        "Next we test whether the same holds with krypton, where the ionisation length is longer"]
LONG_SLIDE = {"layout": "bullets", "title": "A long slide", "bullets": LONG}

# what each fixture is: the fonts the theme names, the master's title and body sizes (points), the text colours
SPECS = {
    "photo": dict(wide=True, heading="Georgia", body="Verdana", title_size=40, body_size=22, ink="111111", accent="C8102E"),
    "dark43": dict(wide=False, heading="Trebuchet MS", body="Arial", title_size=36, body_size=20, ink="F4F1EA", accent="E0A100",
                   paper="0B1F33"),
    "odd": dict(wide=True, heading="Arial", body="Arial", title_size=32, body_size=20, ink="111111", accent="0F6B5E",
                size=(10.0, 6.25)),
    "bullets": dict(wide=True, heading="Times New Roman", body="Tahoma", title_size=38, body_size=24, ink="111111",
                    accent="7A1FA2"),
    "nofont": dict(wide=True, heading="Zzyzx Grotesk Display", body="Qwfp Text", title_size=40, body_size=22, ink="111111",
                   accent="2E7D32"),
    "hf": dict(wide=True, heading="Georgia", body="Verdana", title_size=40, body_size=22, ink="111111", accent="C8102E",
               footer="Acme Lab, internal", date="March 2026"),
    "shrink": dict(wide=True, heading="Arial", body="Arial", title_size=36, body_size=28, ink="111111", accent="0B5394"),
}
NAMES = tuple(SPECS)


def _body_style(master, lvl: int):
    return master.element.find(f"{P}txStyles/{P}bodyStyle/{A}lvl{lvl}pPr")


def _title_style(master):
    return master.element.find(f"{P}txStyles/{P}titleStyle/{A}lvl1pPr")


def _sizes(master, title: int, body: int) -> None:
    _title_style(master).find(f"{A}defRPr").set("sz", str(title * 100))
    for lvl in range(1, 6):
        el = _body_style(master, lvl)
        if el is not None:
            el.find(f"{A}defRPr").set("sz", str(max(12, body - 2 * (lvl - 1)) * 100))


def _move(shape_el, sw: int, sh: int, x: float, y: float, w: float, h: float) -> None:
    """A layout placeholder at (x, y, w, h) as fractions of the slide."""
    sp_pr = shape_el.find(f"{P}spPr")
    xf = sp_pr.find(f"{A}xfrm")
    if xf is None:
        xf = sp_pr.makeelement(f"{A}xfrm", {})
        sp_pr.insert(0, xf)
        xf.append(xf.makeelement(f"{A}off", {}))
        xf.append(xf.makeelement(f"{A}ext", {}))
    xf.find(f"{A}off").set("x", str(int(x * sw)))
    xf.find(f"{A}off").set("y", str(int(y * sh)))
    xf.find(f"{A}ext").set("cx", str(int(w * sw)))
    xf.find(f"{A}ext").set("cy", str(int(h * sh)))


def _ph(layout, idx: int):
    for shp in layout.placeholders:
        if shp.placeholder_format.idx == idx:
            return shp._element
    raise KeyError(idx)


def _bg(part, xml: str) -> None:
    """The part's background (p:bg), from its XML."""
    from lxml import etree
    c_sld = part.element.find(f"{P}cSld")
    old = c_sld.find(f"{P}bg")
    if old is not None:
        c_sld.remove(old)
    ns = ('xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main" '
          'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
          'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"')
    c_sld.insert(0, etree.fromstring(xml.replace("<p:bg>", f"<p:bg {ns}>", 1)))


def _photo_png(w: int = 320, h: int = 180) -> bytes:
    """A picture with a clear look: blue at the top left to sand at the bottom right."""
    from PIL import Image
    im = Image.new("RGB", (w, h))
    px = im.load()
    for y in range(h):
        for x in range(w):
            t = (x / w + y / h) / 2
            px[x, y] = (int(40 + 190 * t), int(90 + 120 * t), int(150 + 40 * t))
    buf = io.BytesIO()
    im.save(buf, "PNG")
    return buf.getvalue()


def _base(spec: dict):
    prs = Presentation()
    if spec.get("size"):
        w_in, h_in = spec["size"]
        old_w, old_h = prs.slide_width, prs.slide_height
        kx, ky = w_in * 914400 / old_w, h_in * 914400 / old_h
        for part in [prs.slide_master] + list(prs.slide_layouts):
            for off in part.element.iter(f"{A}off"):
                off.set("x", str(int(int(off.get("x", "0")) * kx)))
                off.set("y", str(int(int(off.get("y", "0")) * ky)))
            for ext in part.element.iter(f"{A}ext"):
                if ext.get("cx") is not None:
                    ext.set("cx", str(int(int(ext.get("cx")) * kx)))
                    ext.set("cy", str(int(int(ext.get("cy")) * ky)))
        prs.slide_width, prs.slide_height = Emu(int(w_in * 914400)), Emu(int(h_in * 914400))
    elif spec.get("wide"):
        _widen(prs)
    colors = {"dk1": spec["ink"] if not spec.get("paper") else "111111", "lt1": "FFFFFF", "dk2": "1B2A41",
              "accent1": spec["accent"], "accent2": "2E7D32", "hlink": "0B5394"}
    if spec.get("paper"):  # dark: the background is the theme's dark colour, the text its light one
        colors["dk1"], colors["lt1"] = spec["paper"], spec["ink"]
    _theme(prs, spec["heading"], spec["body"], colors)
    _sizes(prs.slide_master, spec["title_size"], spec["body_size"])
    return prs


def _hf_on(prs, footer: str, date: str) -> None:
    master = prs.slide_master
    for part in [master] + list(prs.slide_layouts):
        hfs = _hf_placeholders(part)
        if "ftr" in hfs:
            _set_text(hfs["ftr"], footer)
        if "dt" in hfs:
            _set_text(hfs["dt"], date)
        if "sldNum" in hfs:
            _set_text(hfs["sldNum"], field="slidenum")
    master.element.find(f"{P}txStyles").addprevious(master.element.makeelement(f"{P}hf", {"hdr": "0"}))


def _logo(prs, color=(20, 60, 140, 255)) -> None:
    sw, sh = prs.slide_width, prs.slide_height

    def logo(s):
        pic = s.shapes.add_picture(io.BytesIO(_png(120, 60, color)), int(sw * 0.86), int(sh * 0.05), int(sw * 0.1), int(sw * 0.05))
        pic.name = "Logo"
        return pic
    _to_master(prs, logo)


def _bar(prs, y: float = 0.0, h: float = 0.035) -> None:
    from pptx.enum.dml import MSO_THEME_COLOR
    from pptx.enum.shapes import MSO_SHAPE
    sw, sh = prs.slide_width, prs.slide_height

    def bar(s):
        shp = s.shapes.add_shape(MSO_SHAPE.RECTANGLE, 0, int(sh * y), sw, int(sh * h))
        shp.name = "Brand bar"
        shp.fill.solid()
        shp.fill.fore_color.theme_color = MSO_THEME_COLOR.ACCENT_1
        shp.line.fill.background()
        shp.shadow.inherit = False
        return shp
    _to_master(prs, bar)


def build(name: str) -> bytes:
    spec = SPECS[name]
    prs = _base(spec)
    master = prs.slide_master
    sw, sh = prs.slide_width, prs.slide_height
    if name == "photo":
        # the master's background is a picture; a logo and a bar sit on top of it
        img_part, rid = master.part.get_or_add_image_part(io.BytesIO(_photo_png()))
        _bg(master, f'<p:bg><p:bgPr><a:blipFill dpi="0" rotWithShape="1"><a:blip r:embed="{rid}"/><a:srcRect/>'
                    f'<a:stretch><a:fillRect/></a:stretch></a:blipFill><a:effectLst/></p:bgPr></p:bg>')
        _bar(prs)
        _logo(prs, (250, 250, 250, 255))
    elif name == "dark43":
        # light on dark: the colour map turned over, and a gradient from the bottom right corner on the title layout
        cm = master.element.find(f"{P}clrMap")
        for k, v in (("bg1", "dk1"), ("tx1", "lt1"), ("bg2", "dk2"), ("tx2", "lt2")):
            cm.set(k, v)
        _bg(prs.slide_layouts[0],
            '<p:bg><p:bgPr><a:gradFill rotWithShape="1"><a:gsLst><a:gs pos="0"><a:schemeClr val="accent1"/></a:gs>'
            '<a:gs pos="60000"><a:schemeClr val="bg1"/></a:gs><a:gs pos="100000"><a:schemeClr val="bg1"/></a:gs></a:gsLst>'
            '<a:path path="circle"><a:fillToRect l="100000" t="100000"/></a:path></a:gradFill><a:effectLst/></p:bgPr></p:bg>')
        _bar(prs, y=0.965)
    elif name == "odd":
        # the title at the bottom of content slides; two text areas, the left one narrow and low, the right one wide
        for i in (1, 3):
            _move(_ph(prs.slide_layouts[i], 0), sw, sh, 0.06, 0.78, 0.88, 0.14)
        _move(_ph(prs.slide_layouts[1], 1), sw, sh, 0.06, 0.08, 0.88, 0.64)
        _move(_ph(prs.slide_layouts[3], 1), sw, sh, 0.06, 0.30, 0.26, 0.42)
        _move(_ph(prs.slide_layouts[3], 2), sw, sh, 0.38, 0.08, 0.56, 0.64)
        # the picture layout: the picture on the right, its title and caption on the left
        pic = prs.slide_layouts[8]
        _move(_ph(pic, 1), sw, sh, 0.46, 0.10, 0.48, 0.74)
        _move(_ph(pic, 0), sw, sh, 0.06, 0.20, 0.34, 0.20)
        _move(_ph(pic, 2), sw, sh, 0.06, 0.44, 0.34, 0.30)
        _bar(prs, y=0.0, h=0.02)
    elif name == "bullets":
        b1, b2 = _body_style(master, 1), _body_style(master, 2)
        for el, mar, ind in ((b1, 685800, -457200), (b2, 1257300, -342900)):
            el.set("marL", str(mar))
            el.set("indent", str(ind))
            for c in list(el):
                if c.tag in (f"{A}spcBef", f"{A}lnSpc", f"{A}buFont", f"{A}buChar", f"{A}buClr", f"{A}buSzPct"):
                    el.remove(c)
            first = el.find(f"{A}defRPr")
            ln = el.makeelement(f"{A}lnSpc", {})
            ln.append(ln.makeelement(f"{A}spcPct", {"val": "130000"}))
            bef = el.makeelement(f"{A}spcBef", {})
            bef.append(bef.makeelement(f"{A}spcPts", {"val": "1800"}))
            first.addprevious(ln)
            first.addprevious(bef)
        clr = b1.makeelement(f"{A}buClr", {})
        clr.append(clr.makeelement(f"{A}schemeClr", {"val": "accent1"}))
        d = b1.find(f"{A}defRPr")
        d.addprevious(clr)
        d.addprevious(b1.makeelement(f"{A}buSzPct", {"val": "80000"}))
        d.addprevious(b1.makeelement(f"{A}buFont", {"typeface": "Wingdings", "pitchFamily": "2", "charset": "2"}))
        d.addprevious(b1.makeelement(f"{A}buChar", {"char": "§"}))
        d2 = b2.find(f"{A}defRPr")
        d2.addprevious(b2.makeelement(f"{A}buFont", {"typeface": "Arial"}))
        d2.addprevious(b2.makeelement(f"{A}buChar", {"char": "\u2013"}))
        _title_style(master).set("algn", "r")  # the title flush right, at the bottom of its box
        for shp in master.placeholders:
            bp = shp._element.find(f"{P}txBody/{A}bodyPr")
            if shp.placeholder_format.idx == 0:
                bp.set("anchor", "b")
            elif shp.placeholder_format.idx == 1:
                bp.set("anchor", "ctr")
    elif name == "nofont":
        _bar(prs)
    elif name == "hf":
        _bar(prs)
        _logo(prs)
        _hf_on(prs, spec["footer"], spec["date"])
    elif name == "shrink":
        # a short text area that shrinks its text, and a title with a drop shadow
        lay = prs.slide_layouts[1]
        _move(_ph(lay, 1), sw, sh, 0.05, 0.25, 0.60, 0.42)
        bp = _ph(lay, 1).find(f"{P}txBody/{A}bodyPr")
        for c in list(bp):
            bp.remove(c)
        bp.append(bp.makeelement(f"{A}normAutofit", {}))
        from lxml import etree
        tp = [s for s in master.placeholders if s.placeholder_format.idx == 0][0]._element.find(f"{P}spPr")
        tp.append(etree.fromstring(
            '<a:effectLst xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"><a:outerShdw blurRad="50800" '
            'dist="38100" dir="2700000" algn="tl" rotWithShape="0"><a:srgbClr val="000000"><a:alpha val="40000"/></a:srgbClr>'
            '</a:outerShdw></a:effectLst>'))
        _bar(prs)
    buf = io.BytesIO()
    prs.save(buf)
    return buf.getvalue()


def emu_boxes(pptx: bytes) -> list[list[dict]]:
    """For each slide of a deck: its own shapes as {role, text, x, y, w, h (fractions of the slide), name}, with a
    placeholder's place read through its layout and master when the slide doesn't say (python-pptx's own reading of
    the inheritance, not the app's)."""
    prs = Presentation(io.BytesIO(pptx))
    sw, sh = prs.slide_width, prs.slide_height
    out = []
    for slide in prs.slides:
        shapes = []
        for shp in slide.shapes:
            role = ""
            if shp.is_placeholder:
                ph = shp._element.find(f".//{P}nvPr/{P}ph")
                role = ph.get("type") or "obj"
            if shp.left is None or shp.width is None:
                continue
            text = shp.text_frame.text if shp.has_text_frame else ""
            shapes.append({"role": role, "text": text, "name": shp.name, "x": shp.left / sw, "y": shp.top / sh,
                           "w": shp.width / sw, "h": shp.height / sh})
        out.append(shapes)
    return out


def norm(text: str) -> str:
    return re.sub(r"\s+", "", text or "")


def renamed_font(data: bytes, old: str, new: str) -> bytes:
    """A font file under another family name of the same length (its name table rewritten in place), for a font
    that no computer has under that name."""
    assert len(old) == len(new)
    out = data.replace(old.encode("utf-16-be"), new.encode("utf-16-be")).replace(old.encode("latin-1"), new.encode("latin-1"))
    o2, n2 = old.replace(" ", ""), new.replace(" ", "")  # the PostScript name has no spaces
    return out.replace(o2.encode("utf-16-be"), n2.encode("utf-16-be")).replace(o2.encode("latin-1"), n2.encode("latin-1"))
