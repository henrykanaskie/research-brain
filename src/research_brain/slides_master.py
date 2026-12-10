"""A built-in theme as a real PowerPoint template: one slide master and a slide layout for each kind of slide.

app/slides_design.py draws a slide as primitives; some of them say what they are in the file: "deco" (a background,
a header band, the rule under a title: what belongs to the layout, not to the slide's content), "ph" (a text or a
picture a placeholder holds: the title, the subtitle, the body, a column's heading, a big number, a caption, a
figure) and the footer's roles (the citation or your footer line, the slide number). This module makes, for one deck:

- the theme part: the theme's colours as the file's colour scheme and its fonts as the font scheme, so text typed in
  PowerPoint, a new slide and "Reset" all use them, and another theme or colour variant applied in PowerPoint
  recolours the deck;
- the slide master: the theme's background and what every content slide carries (Paper's strip, Chalk's board frame,
  Blueprint's grid), title and body placeholders with the type scale's sizes as the master text styles, and the
  date, footer and slide-number placeholders;
- the slide layouts: one for every kind of slide the app makes ("Title", "Section", "Bullets", "Two columns", "Big
  number", "Table", "Process", "Timeline", "Comparison", four figure layouts, "Picture", "Quote", "References", "Statement", "Closing", "Backup"), each
  with its background, its decoration and its placeholders where the design puts them. A kind the deck uses is made
  from the deck's own slides (the commonest arrangement gets the plain name, a different one, say a title on two
  lines with the rule lower, a numbered variant); a kind it does not use is made from a sample slide;
- each slide: on its layout, its texts and figure in the layout's placeholders, written with only what differs from
  the layout (a box that is elsewhere, a size the fitting chose); everything else it shows (cards, icons, a table,
  a process) is drawn on the slide as before.

The file that comes out is what an uploaded template is: app/slides.py reads its masters, layouts and placeholders
with the same code (choose_layouts, _add_hf, the renderer in app/slides_ooxml.py).
"""
from __future__ import annotations

import copy
import json

from lxml import etree

A = "http://schemas.openxmlformats.org/drawingml/2006/main"
P = "http://schemas.openxmlformats.org/presentationml/2006/main"
R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
NSMAP = {"a": A, "p": P, "r": R}


def _a(tag: str) -> str:
    return f"{{{A}}}{tag}"


def _p(tag: str) -> str:
    return f"{{{P}}}{tag}"


# kind (as app/slides_design.py render() names it), the layout's name in PowerPoint, PowerPoint's own type for it,
# and a slide of that kind to draw the layout from when the deck has none
KINDS = (
    ("title", "Title", "title", {"layout": "title", "title": "Title of the talk", "subtitle": "Name, place and date"}),
    ("section", "Section", "secHead", {"layout": "section", "title": "Section title"}),
    ("bullets", "Bullets", "obj", {"layout": "bullets", "title": "Slide title",
                                   "bullets": ["First point", ["A detail"], "Second point", "Third point"]}),
    ("agenda", "Outline", None, {"layout": "agenda", "title": "Outline", "bullets": ["First part", "Second part", "Third part"]}),
    ("two-column", "Two columns", "twoObj", {"layout": "two-column", "title": "Slide title", "left_title": "One side",
                                             "left": ["A point", "Another point"], "right_title": "The other side",
                                             "right": ["A point", "Another point"]}),
    ("stat", "Big number", None, {"layout": "stat", "title": "What the number is", "stat": "42%", "label": "What it means"}),
    ("table", "Table", None, {"layout": "table", "title": "Slide title", "columns": ["Column", "Column", "Column"],
                              "rows": [["Row", "1", "2"], ["Row", "3", "4"]], "caption": "What the table shows"}),
    ("process", "Process", None, {"layout": "process", "title": "Slide title", "steps": ["First step", "Second step", "Third step"]}),
    ("timeline", "Timeline", None, {"layout": "timeline", "title": "Slide title", "events": [
        {"date": "2026-01", "title": "First event", "text": ""}, {"date": "2026-06", "title": "Second event", "text": ""},
        {"date": "2027-01", "title": "Third event", "text": ""}]}),
    ("matrix", "Comparison", None, {"layout": "matrix", "title": "Slide title", "options": ["Option", "Option", "Option"],
                                    "criteria": ["Criterion", "Criterion"], "cells": [["yes", "partial", "no"], ["no", "yes", "yes"]]}),
    ("figure-full", "Figure", None, {"layout": "figure", "title": "Slide title", "figure": 1, "figure_layout": "full",
                                     "caption": "What the figure shows"}),
    ("figure-takeaway", "Figure and takeaway", None, {"layout": "figure", "title": "Slide title", "figure": 1,
                                                      "figure_layout": "takeaway", "takeaway": "The one thing to see",
                                                      "caption": "What the figure shows"}),
    ("figure-assertion", "Figure with claim", None, {"layout": "figure", "title": "The figure shows that the claim holds",
                                                     "figure": 1, "figure_layout": "assertion",
                                                     "caption": "What the figure shows"}),
    ("figure-callouts", "Figure with callouts", None, {"layout": "figure", "title": "Slide title", "figure": 1,
                                                       "figure_layout": "callouts",
                                                       "bullets": ["First thing to see", "Second thing to see", "Third thing to see"]}),
    ("image", "Picture", None, {"layout": "image", "title": "Slide title", "figure": 1, "caption": "What the picture shows"}),
    ("quote", "Quote", None, {"layout": "quote", "quote": "The words quoted", "by": "Who said them"}),
    ("references", "References", None, {"layout": "references", "title": "References",
                                        "bullets": ["First reference", "Second reference"]}),
    ("statement", "Statement", None, {"layout": "statement", "title": "One statement"}),
    ("closing", "Closing", None, {"layout": "closing", "title": "Thank you", "subtitle": "Questions"}),
    ("backup", "Backup", None, {"layout": "backup", "title": "Backup", "subtitle": "Slides for the questions"}),
)
KIND_NAMES = {k: name for k, name, _t, _s in KINDS}

# a placeholder for each thing the design marks: (its type in the file, its first idx, its name in the file, the
# words PowerPoint shows in it on the layout, whether those are its prompt on an empty slide too)
SLOTS = {
    "title": ("title", None, "Title", "Click to edit Master title style", False),
    "subtitle": ("subTitle", 1, "Subtitle", "Click to edit Master subtitle style", False),
    "body": ("body", 1, "Text Placeholder", "Click to edit Master text styles", False),
    "head": ("body", 13, "Heading Placeholder", "Heading", True),
    "caption": ("body", 15, "Caption Placeholder", "Caption", True),
    "stat": ("body", 16, "Number Placeholder", "Number", True),
    "by": ("body", 17, "Source Placeholder", "Who said it", True),
    "pic": ("pic", 18, "Picture Placeholder", "Click the icon to add a picture", False),
    "dt": ("dt", 10, "Date Placeholder", "", False),
    "ftr": ("ftr", 11, "Footer Placeholder", "", False),
    "sldNum": ("sldNum", 12, "Slide Number Placeholder", "", False),
}
CENTRED = ("title", "closing")  # their title is PowerPoint's "centred title" (a title slide's)
FIELD_ID = "{B6F15528-21DE-4FAA-801E-634DDDAF4B2B}"


def slot_of(prim: dict) -> str | None:
    """Which placeholder a primitive goes in (None: it is drawn on the slide)."""
    if prim.get("ph"):
        return prim["ph"]
    role = prim.get("role")
    if prim.get("type") == "text":
        return {"caption": "caption", "takeaway": "body", "cite": "ftr", "brand": "ftr", "number": "sldNum"}.get(role)
    return None


def slots(prims: list[dict]) -> list[tuple[tuple[str, int], dict]]:
    """[((placeholder, its number among the slide's placeholders of that name), primitive)] in drawing order."""
    out, seen = [], {}
    for pr in prims:
        name = slot_of(pr)
        if not name or pr.get("deco"):
            continue
        n = seen.get(name, 0)
        seen[name] = n + 1
        out.append(((name, n), pr))
    return out


def _sig(prim: dict):
    """What a decoration is, to tell two slides with the same decoration."""
    return json.dumps({k: v for k, v in prim.items() if k not in ("deco", "kind", "role")}, sort_keys=True, default=str)


def _full(pr: dict) -> bool:
    return (pr.get("type") == "rect" and abs(pr.get("x", 1)) < 1e-6 and abs(pr.get("y", 1)) < 1e-6 and pr.get("w", 0) >= 0.9999
            and pr.get("h", 0) >= 0.9999 and pr.get("fill") and pr.get("alpha") is None and not pr.get("radius"))


def split_deco(prims: list[dict]) -> tuple[dict | None, list[dict]]:
    """(the background: the last rectangle that covers the whole slide, the other decoration over it)."""
    deco = [p for p in prims if p.get("deco")]
    at = max((i for i, p in enumerate(deco) if _full(p)), default=None)
    if at is None:
        return None, deco
    return deco[at], deco[at + 1:]


def _lum(hexc: str) -> float:
    h = hexc.lstrip("#")
    r, g, b = (int(h[i:i + 2], 16) / 255 for i in (0, 2, 4))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def _mix(a: str, b: str, f: float) -> str:
    x, y = a.lstrip("#"), b.lstrip("#")
    return "#" + "".join(f"{round(int(x[i:i + 2], 16) * (1 - f) + int(y[i:i + 2], 16) * f):02X}" for i in (0, 2, 4))


def colour_scheme(t: dict) -> tuple[dict, bool]:
    """(the file's colour scheme for a theme: {dk1, lt1, dk2, lt2, accent1..6, hlink, folHlink: "RRGGBB"}, whether the
    theme is a dark one: light text on a dark background, which the master's colour map then says)."""
    ink, bg, muted, surface = t["ink"], t["bg"], t["muted"], t["surface"]
    dark = _lum(bg) < _lum(ink)
    acc, acc2 = t["accent"], t.get("accent2") or t["accent"]
    out = {
        "dk1": bg if dark else ink, "lt1": ink if dark else bg,
        "dk2": surface if dark else muted, "lt2": muted if dark else surface,
        "accent1": acc, "accent2": acc2,
        "accent3": t.get("deep") or t.get("dark") or _mix(acc, "#000000", 0.35),
        "accent4": t.get("rule") or _mix(ink, bg, 0.8),
        "accent5": t.get("dark2") or _mix(acc2, "#000000", 0.35),
        "accent6": t.get("on_dark_muted") or _mix(acc, bg, 0.6),
        "hlink": acc, "folHlink": muted,
    }
    return {k: str(v).lstrip("#").upper()[:6] for k, v in out.items()}, dark


def _canon(el) -> bytes:
    return etree.tostring(el, method="c14n", exclusive=True)


class _Level:
    """What a placeholder's text is at one list level on the layout: what a slide's paragraph need not repeat."""

    def __init__(self, ppr, rpr):
        self.attrs = dict(ppr.attrib)
        self.children = {c.tag: _canon(c) for c in ppr}
        self.run = {k: rpr.get(k) for k in ("sz", "b", "i")}
        fill, lat = rpr.find(_a("solidFill")), rpr.find(_a("latin"))
        self.fill = _canon(fill) if fill is not None else None
        self.latin = lat.get("typeface") if lat is not None else None


class _Slot:
    def __init__(self, name: str, n: int, idx: int | None, kind: str):
        self.name, self.n, self.idx, self.kind = name, n, idx, kind
        self.box = None       # (x, y, cx, cy) in EMU
        self.body = {}        # the attributes of its a:bodyPr
        self.levels = {}      # {list level: _Level}

    @property
    def type(self) -> str:
        return "ctrTitle" if self.name == "title" and self.kind in CENTRED else SLOTS[self.name][0]

    def ph(self):
        el = etree.Element(_p("ph"), type=self.type)
        if self.name in ("dt", "ftr", "sldNum"):
            el.set("sz", "quarter" if self.name != "dt" else "half")
        if self.idx is not None:
            el.set("idx", str(self.idx))
        return el


class Layout:
    def __init__(self, layout, kind: str, name: str):
        self.layout, self.kind, self.name = layout, kind, name
        self.slots: dict[tuple[str, int], _Slot] = {}


def _xfrm(el):
    x = el.find(f".//{_a('xfrm')}")
    if x is None:
        return None
    off, ext = x.find(_a("off")), x.find(_a("ext"))
    if off is None or ext is None:
        return None
    return int(off.get("x")), int(off.get("y")), int(ext.get("cx")), int(ext.get("cy"))


def _runs(p):
    """The paragraph's own runs and fields (not the runs inside an equation)."""
    return [r for r in p if r.tag in (_a("r"), _a("fld"))]


def _indents(ppr) -> None:
    """A paragraph says its indents: a text box's default is none, a placeholder's is the master's hanging indent."""
    if ppr.get("marL") is None:
        ppr.set("marL", "0")
    if ppr.get("indent") is None:
        ppr.set("indent", "0")


def _skeleton(name: str, kind_type: str | None, show_master: bool) -> "etree._Element":
    el = etree.fromstring(
        f'<p:sldLayout xmlns:a="{A}" xmlns:r="{R}" xmlns:p="{P}" preserve="1" userDrawn="1">'
        '<p:cSld><p:spTree><p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr>'
        '<p:grpSpPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="0" cy="0"/><a:chOff x="0" y="0"/><a:chExt cx="0" cy="0"/></a:xfrm>'
        '</p:grpSpPr></p:spTree></p:cSld><p:clrMapOvr><a:masterClrMapping/></p:clrMapOvr></p:sldLayout>')
    el.find(_p("cSld")).set("name", name)
    if kind_type:
        el.set("type", kind_type)
    if not show_master:
        el.set("showMasterSp", "0")
    return el


class Template:
    """The deck being made: a presentation with the theme's master and layouts, and its slides as they are added."""

    def __init__(self, t: dict, draw, typ: dict | None = None, name: str = ""):
        from . import slides as S
        from . import slides_design as D
        from pptx.util import Emu
        self.t, self.draw, self.typ = t, draw, typ or {}
        # the file's heading and body font: the user's own (app/slidetype.py) where they chose one, else the theme's
        self.head = str((self.typ.get("heading") or {}).get("font") or t["head"][0])
        self.body = str((self.typ.get("body") or {}).get("font") or t["body"][0])
        self.name = name or t.get("name") or "Research Brain"
        size = (Emu(int(13.333 * S.EMU_PER_INCH)), Emu(int(7.5 * S.EMU_PER_INCH)))
        self.prs = S._open()
        self.prs.slide_width, self.prs.slide_height = size
        S._no_size_type(self.prs)
        # the shapes of the master and the layouts are drawn by the slide writer itself, on a slide of a deck of
        # their own, and moved here: a layout's title is written exactly as a slide's
        pad = S._open()
        pad.slide_width, pad.slide_height = size
        self._pad = pad.slides.add_slide(next((l for l in pad.slide_layouts if l.name == "Blank"), pad.slide_layouts[6]))
        for ph in list(self._pad.placeholders):
            S._remove(ph)
        self.sw, self.sh = int(self.prs.slide_width), int(self.prs.slide_height)
        self.faces: dict[str, set[str]] = {}   # every font the deck's text is set in, and in which faces
        self.colours, self.dark = colour_scheme(t)
        names = ("tx1", "bg1", "accent1", "accent2", "tx2", "bg2", "accent3", "accent4", "accent5", "accent6")
        mapped = {"tx1": "lt1" if self.dark else "dk1", "bg1": "dk1" if self.dark else "lt1",
                  "tx2": "lt2" if self.dark else "dk2", "bg2": "dk2" if self.dark else "lt2"}
        self._by_hex: dict[str, str] = {}
        for n in names:  # the first name of a colour wins: Minimal's accent is its ink
            self._by_hex.setdefault(self.colours[mapped.get(n, n)], n)
        self.layouts: dict[tuple[str, tuple], Layout] = {}
        self._made: dict[str, int] = {}   # how many layouts of a kind there are
        self._D = D
        self._date = None
        for lay in list(self.prs.slide_layouts):
            self.prs.slide_layouts.remove(lay)
        self._theme_part()
        self._master()

    # ------------------------------------------------------------------ drawing on the pad
    def _drawn(self, prims: list[dict]) -> list:
        """The primitives as the slide writer's own elements (taken off the pad)."""
        from . import slides_fonts as Fo
        tree = self._pad.shapes._spTree
        made = self.draw(self._pad, prims, self.sw, self.sh, {})
        out = []
        for _pr, el in made:
            Fo.faces_in(el, self.faces)
            tree.remove(el)
            out.append(el)
        return out

    def _themed(self, el, major: bool = False) -> None:
        """On the master and the layouts, a colour of the theme is written as the theme's (so another colour scheme
        recolours it) and the theme's two fonts as the heading and the body font."""
        head, body = self.head, self.body
        for c in list(el.iter(_a("srgbClr"))):
            name = self._by_hex.get((c.get("val") or "").upper())
            if name:
                c.tag = _a("schemeClr")
                c.set("val", name)
        for lat in el.iter(_a("latin")):
            face = lat.get("typeface")
            ref = "+mj-lt" if (major and face == head) else "+mn-lt" if face == body else "+mj-lt" if face == head else None
            if ref:
                for k in list(lat.attrib):
                    del lat.attrib[k]
                lat.set("typeface", ref)

    # ------------------------------------------------------------------ the theme part
    def _theme_part(self) -> None:
        for rel in self.prs.slide_master.part.rels.values():
            if not rel.reltype.endswith("/theme"):
                continue
            part = rel.target_part
            root = etree.fromstring(part.blob)
            root.set("name", f"Research Brain {self.name}")
            cs = root.find(f".//{_a('clrScheme')}")
            if cs is not None:
                cs.set("name", self.name)
                for child in list(cs):
                    cs.remove(child)
                for key in ("dk1", "lt1", "dk2", "lt2", "accent1", "accent2", "accent3", "accent4", "accent5", "accent6",
                            "hlink", "folHlink"):
                    etree.SubElement(etree.SubElement(cs, _a(key)), _a("srgbClr"), val=self.colours[key])
            fs = root.find(f".//{_a('fontScheme')}")
            if fs is not None:
                fs.set("name", self.name)
            part._blob = etree.tostring(root, xml_declaration=True, encoding="UTF-8", standalone=True)

    # ------------------------------------------------------------------ placeholders
    def _proto_paras(self, prim: dict, name: str) -> list[dict]:
        """The paragraphs a layout's placeholder shows: the first of each list level of the slide's own text, with
        PowerPoint's words in place of the slide's (a body's second level is the design's sub-point)."""
        D = self._D
        paras = [p for p in (prim.get("paras") or []) if not p.get("display")] or list(prim.get("paras") or [])
        prompt = SLOTS[name][3]
        first = next((p for p in paras if not int(p.get("level") or 0) and p.get("bullet")), None) or \
            next((p for p in paras if not int(p.get("level") or 0)), None) or (paras[0] if paras else None)
        if first is None:
            first = D._para(prompt, 18, self.t)
        clean = lambda p, text, lvl: {**{k: v for k, v in p.items() if k not in ("segs", "display", "mh", "start", "kind")},
                                      "text": text, "level": lvl}
        out = [clean(first, prompt or "Text", 0)]
        if name == "body" and first.get("bullet"):
            sub = next((p for p in paras if int(p.get("level") or 0) == 1), None)
            if sub is None:
                sub = D._bullet_paras([["Second level"]], first["size"], self.t)[0]
                if first.get("css") and self.typ:  # the user's body font on the sub-point too
                    sub = {**sub, "font": first["font"], "css": first["css"]}
            out.append(clean(sub, "Second level", 1))
        return out

    def _nv(self, sp, slot: _Slot, nid: int) -> None:
        nv = sp.find(_p("nvSpPr"))
        c = nv.find(_p("cNvPr"))
        c.set("id", str(nid))
        c.set("name", f"{SLOTS[slot.name][2]} {nid - 1}")
        cn = nv.find(_p("cNvSpPr"))
        for k in list(cn.attrib):
            del cn.attrib[k]
        for ch in list(cn):
            cn.remove(ch)
        etree.SubElement(cn, _a("spLocks"), noGrp="1")
        nvpr = nv.find(_p("nvPr"))
        for ch in list(nvpr):
            nvpr.remove(ch)
        ph = slot.ph()
        if SLOTS[slot.name][4]:
            ph.set("hasCustomPrompt", "1")
        nvpr.append(ph)

    def _slot_sp(self, slot: _Slot, prim: dict):
        """A layout's (or the master's) placeholder for a text primitive: where it is, how its text is set at each
        list level (as the layout's own list style), and PowerPoint's words in it."""
        name = slot.name
        q = {k: v for k, v in prim.items() if k not in ("fit", "ph", "role")}
        q["paras"] = self._proto_paras(prim, name)
        if name == "sldNum":
            q["paras"] = [{**q["paras"][0], "text": "0", "field": "slidenum"}]
        sp = self._drawn([q])[0]
        if name == "sldNum":
            for tt in sp.iter(_a("t")):
                tt.text = "‹#›"
        slot.box = _xfrm(sp)
        sppr = sp.find(_p("spPr"))
        for ch in list(sppr):
            if ch.tag not in (_a("xfrm"), _a("prstGeom")):
                sppr.remove(ch)
        tx = sp.find(_p("txBody"))
        body = tx.find(_a("bodyPr"))
        for ch in list(body):
            body.remove(ch)
        etree.SubElement(body, _a("normAutofit"))  # text typed in PowerPoint that is too long is made smaller
        slot.body = dict(body.attrib)
        lst = tx.find(_a("lstStyle"))
        if lst is None:
            lst = etree.Element(_a("lstStyle"))
            body.addnext(lst)
        for para, p in zip(q["paras"], tx.findall(_a("p"))):
            lvl = int(para.get("level") or 0)
            ppr = p.find(_a("pPr"))
            if ppr is None:
                ppr = etree.Element(_a("pPr"))
                p.insert(0, ppr)
            _indents(ppr)
            runs = _runs(p)
            rpr = runs[0].find(_a("rPr")) if runs else None
            if rpr is None:
                continue
            slot.levels[lvl] = _Level(ppr, rpr)
            lv = etree.SubElement(lst, _a(f"lvl{lvl + 1}pPr"), dict(ppr.attrib))
            for ch in ppr:
                lv.append(copy.deepcopy(ch))
            d = etree.SubElement(lv, _a("defRPr"), {k: v for k, v in rpr.attrib.items() if k in ("sz", "b", "i")})
            for ch in rpr:
                d.append(copy.deepcopy(ch))
            # the paragraph itself: PowerPoint's words, in the level's own style
            for k in list(ppr.attrib):
                del ppr.attrib[k]
            for ch in list(ppr):
                ppr.remove(ch)
            if lvl:
                ppr.set("lvl", str(lvl))
            for r in runs[1:]:
                p.remove(r)
            for k in list(rpr.attrib):
                del rpr.attrib[k]
            for ch in list(rpr):
                rpr.remove(ch)
            rpr.set("lang", "en-US")
            if name == "ftr":  # a footer is empty until one is typed
                p.remove(runs[0])
                etree.SubElement(p, _a("endParaRPr"), lang="en-US")
            elif name == "dt":
                import datetime
                day = datetime.date.today()
                fld = etree.Element(_a("fld"), id="{5BCAD085-E8A6-8845-BD4E-CB4CCA059FC4}", type="datetimeFigureOut")
                p.replace(runs[0], fld)
                fld.append(rpr)
                etree.SubElement(fld, _a("t")).text = f"{day.month}/{day.day}/{day.year}"
        self._nv(sp, slot, 2)
        self._themed(sp, major=name == "title")
        return sp

    def _pic_sp(self, slot: _Slot, prim: dict):
        """A layout's picture placeholder: the box the design gives the figure."""
        X = lambda f: int(round(f * self.sw))
        Y = lambda f: int(round(f * self.sh))
        slot.box = (X(prim["x"]), Y(prim["y"]), max(X(prim["w"]), 1), max(Y(prim["h"]), 1))
        muted = self._by_hex.get(str(self.t["muted"]).lstrip("#").upper())
        colour = f'<a:schemeClr val="{muted}"/>' if muted else f'<a:srgbClr val="{str(self.t["muted"]).lstrip("#").upper()}"/>'
        sp = etree.fromstring(
            f'<p:sp xmlns:a="{A}" xmlns:p="{P}"><p:nvSpPr><p:cNvPr id="2" name="Picture Placeholder 1"/><p:cNvSpPr>'
            '<a:spLocks noGrp="1" noChangeAspect="1"/></p:cNvSpPr><p:nvPr/></p:nvSpPr><p:spPr><a:xfrm>'
            f'<a:off x="{slot.box[0]}" y="{slot.box[1]}"/><a:ext cx="{slot.box[2]}" cy="{slot.box[3]}"/></a:xfrm>'
            '<a:prstGeom prst="rect"><a:avLst/></a:prstGeom></p:spPr><p:txBody><a:bodyPr anchor="ctr"><a:normAutofit/></a:bodyPr>'
            '<a:lstStyle><a:lvl1pPr marL="0" indent="0" algn="ctr"><a:buNone/><a:defRPr sz="1600" b="0" i="0">'
            f'<a:solidFill>{colour}</a:solidFill><a:latin typeface="+mn-lt"/></a:defRPr></a:lvl1pPr></a:lstStyle>'
            f'<a:p><a:r><a:rPr lang="en-US"/><a:t>{SLOTS["pic"][3]}</a:t></a:r></a:p></p:txBody></p:sp>')
        sp.find(_p("nvSpPr")).find(_p("nvPr")).append(slot.ph())
        return sp

    def _new_slot(self, lay: Layout, key: tuple[str, int], used: set) -> _Slot:
        name, n = key
        base = SLOTS[name][1]
        idx = None if base is None else base + n
        while idx is not None and idx in used:  # never two placeholders of one idx on a layout
            idx = max(used | {19}) + 1
        if idx is not None:
            used.add(idx)
        slot = _Slot(name, n, idx, lay.kind)
        lay.slots[key] = slot
        return slot

    def _foot(self, prims: list[dict], bg: dict | None) -> dict:
        """The footer's primitives for a layout (the footer line, the slide number and the date): the slide's own
        where it shows them, else as the design sets them on a slide of that background."""
        D, G = self._D, self._D.G
        have = {k[0]: pr for k, pr in slots(prims) if k[0] in ("ftr", "sldNum")}
        dark = bool(bg and bg.get("fill") and D._is_dark(bg["grad"]["to"] if bg.get("grad") else bg["fill"])) if bg else D._is_dark(self.t["bg"])
        made: list[dict] = []
        t = {**self.t, **({"_type": self.typ} if self.typ else {})}
        D._footer(made, {"layout": "bullets"}, t, {"cites": ["Footer"], "n": 1}, dark=dark)
        if self.typ:
            from .slidetype import apply as _apply_type
            _apply_type(made, {"layout": "bullets"}, self.typ, self.t["head"][0])
        for pr in made:
            name = slot_of(pr)
            have.setdefault(name, pr)
        ftr = have["ftr"]
        x, w = G.span(9, 3)
        para = {**ftr["paras"][0], "align": "r"}
        have["dt"] = {**ftr, "x": x, "w": w, "paras": [para], "role": "date"}
        return have

    # ------------------------------------------------------------------ the master
    def _master(self) -> None:
        D = self._D
        t = self.t
        master = self.prs.slide_master
        el = master.element
        proto = self.proto("bullets")
        base: list[dict] = []
        D._fill_bg(base, dict(t), "bg")  # the background of a content slide and what lies on it
        self._base = [_sig(p) for p in base[1:]]
        self._bg = _sig(base[0])
        cs = el.find(_p("cSld"))
        for ch in list(cs):
            cs.remove(ch)
        bg = etree.SubElement(cs, _p("bg"))
        bgpr = etree.SubElement(bg, _p("bgPr"))
        fill = etree.SubElement(bgpr, _a("solidFill"))
        etree.SubElement(fill, _a("schemeClr"), val="bg1")
        etree.SubElement(bgpr, _a("effectLst"))
        tree = etree.SubElement(cs, _p("spTree"))
        tree.append(etree.fromstring(f'<p:nvGrpSpPr xmlns:p="{P}"><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr>'))
        tree.append(etree.fromstring(
            f'<p:grpSpPr xmlns:p="{P}" xmlns:a="{A}"><a:xfrm><a:off x="0" y="0"/><a:ext cx="0" cy="0"/><a:chOff x="0" y="0"/>'
            '<a:chExt cx="0" cy="0"/></a:xfrm></p:grpSpPr>'))
        for sh in self._drawn(base[1:]):
            self._themed(sh)
            tree.append(sh)
        lay = Layout(None, "master", "master")
        used: set = set()
        by = dict(slots(proto))
        foot = self._foot(proto, base[0])
        styles = {}
        for key, prim in ((("title", 0), by.get(("title", 0))), (("body", 0), by.get(("body", 0))),
                          (("dt", 0), foot["dt"]), (("ftr", 0), foot["ftr"]), (("sldNum", 0), foot["sldNum"])):
            if prim is None:
                continue
            slot = self._new_slot(lay, key, used)
            sp = self._slot_sp(slot, prim)
            if key[0] in ("title", "body"):  # their list style is the master's text style
                lst = sp.find(_p("txBody")).find(_a("lstStyle"))
                styles[key[0]] = [copy.deepcopy(ch) for ch in lst]
                for ch in list(lst):
                    lst.remove(ch)
                ph = sp.find(_p("nvSpPr")).find(_p("nvPr")).find(_p("ph"))
                ph.set("type", key[0])  # the master's own title is a plain title
            tree.append(sp)
        self._renumber(tree)
        self.master_slots = lay.slots
        # the colour map: which of the scheme's colours are the text and the background
        cm = el.find(_p("clrMap"))
        if cm is not None:
            cm.set("bg1", "dk1" if self.dark else "lt1")
            cm.set("tx1", "lt1" if self.dark else "dk1")
            cm.set("bg2", "dk2" if self.dark else "lt2")
            cm.set("tx2", "lt2" if self.dark else "dk2")
        # the master text styles: the title's, the body's five levels, and plain text boxes
        tx = el.find(_p("txStyles"))
        if tx is None:
            tx = etree.SubElement(el, _p("txStyles"))
        for ch in list(tx):
            tx.remove(ch)
        ts = etree.SubElement(tx, _p("titleStyle"))
        for ch in styles.get("title") or []:
            ts.append(ch)
        bs = etree.SubElement(tx, _p("bodyStyle"))
        levels = styles.get("body") or []
        for ch in levels:
            bs.append(ch)
        if len(levels) >= 2:  # deeper levels: the second level's type, each a step further in
            step = int(18 * 12700)
            for n in range(3, 6):
                lv = copy.deepcopy(levels[1])
                lv.tag = _a(f"lvl{n}pPr")
                lv.set("marL", str(int(lv.get("marL") or 0) + step * (n - 2)))
                bs.append(lv)
        other = etree.SubElement(tx, _p("otherStyle"))
        body_pt = (self.master_slots.get(("body", 0)) and self.master_slots[("body", 0)].levels.get(0))
        size = (body_pt.run.get("sz") if body_pt else None) or "1800"
        other.append(etree.fromstring(
            f'<a:lvl1pPr xmlns:a="{A}" marL="0" algn="l"><a:defRPr sz="{size}"><a:solidFill><a:schemeClr val="tx1"/></a:solidFill>'
            '<a:latin typeface="+mn-lt"/><a:ea typeface="+mn-ea"/><a:cs typeface="+mn-cs"/></a:defRPr></a:lvl1pPr>'))
        hf = el.find(_p("hf"))
        if hf is None:  # the date is off until it is turned on in PowerPoint; the footer and the number are on
            tx.addprevious(etree.Element(_p("hf"), hdr="0", dt="0"))

    @staticmethod
    def _renumber(tree) -> None:
        n = 2
        for c in tree.iter(_p("cNvPr")):
            if c.getparent().tag == _p("nvGrpSpPr") and c.getparent().getparent() is tree:
                continue
            c.set("id", str(n))
            name = c.get("name") or ""
            head = name.rsplit(" ", 1)[0] if name.rsplit(" ", 1)[-1].isdigit() else name
            c.set("name", f"{head} {n - 1}".strip())
            n += 1

    # ------------------------------------------------------------------ layouts
    def proto(self, kind: str) -> list[dict]:
        """A sample slide of a kind, drawn in the theme."""
        D = self._D
        s = copy.deepcopy(next(x[3] for x in KINDS if x[0] == kind))
        if self._date is None:
            import datetime
            self._date = datetime.date.today().isoformat()
        ctx = {"n": 2, "total": 2, "section_no": 1 if kind == "section" else None, "cites": [],
               "has_figure": lambda n: True, "fig_aspect": lambda n: 1.6, "theme": self.t, "type": self.typ or None,
               "deck_note": "", "date": self._date}
        return D.render(s, "", ctx)

    def _layout(self, kind: str, name: str, prims: list[dict], proto: list[dict] | None) -> Layout:
        """A slide layout from a slide's primitives: its background, its decoration and a placeholder for each
        thing the slide (and a sample slide of the kind) holds in one."""
        from pptx.opc.constants import CONTENT_TYPE as CT, RELATIONSHIP_TYPE as RT
        from pptx.opc.packuri import PackURI
        from pptx.parts.slide import SlideLayoutPart
        bg, deco = split_deco(prims)
        sigs = [_sig(p) for p in deco]
        inherits = sigs[:len(self._base)] == self._base
        if inherits:
            deco = deco[len(self._base):]
        ptype = next((x[2] for x in KINDS if x[0] == kind), None)
        el = _skeleton(name, ptype if name == KIND_NAMES.get(kind) else None, inherits or not self._base)
        cs = el.find(_p("cSld"))
        if bg is not None and _sig(bg) != self._bg:
            shape = self._drawn([bg])[0]
            fill = next((c for c in shape.find(_p("spPr")) if c.tag in (_a("solidFill"), _a("gradFill"))), None)
            if fill is not None:
                b = etree.Element(_p("bg"))
                bgpr = etree.SubElement(b, _p("bgPr"))
                bgpr.append(fill)
                etree.SubElement(bgpr, _a("effectLst"))
                self._themed(b)
                cs.insert(0, b)
        tree = cs.find(_p("spTree"))
        for sh in self._drawn(deco):
            self._themed(sh)
            tree.append(sh)
        lay = Layout(None, kind, name)
        used: set = set()
        mine = slots(prims)
        have = {k for k, _ in mine}
        todo = [(k, pr) for k, pr in mine if k[0] not in ("ftr", "sldNum")]
        todo += [(k, pr) for k, pr in slots(proto or []) if k not in have and k[0] not in ("ftr", "sldNum")]
        foot = self._foot(prims, bg)
        todo += [(("dt", 0), foot["dt"]), (("ftr", 0), foot["ftr"]), (("sldNum", 0), foot["sldNum"])]
        for key, prim in todo:
            slot = self._new_slot(lay, key, used)
            tree.append(self._pic_sp(slot, prim) if key[0] == "pic" else self._slot_sp(slot, prim))
        self._renumber(tree)
        # the part, and its place among the master's layouts
        master = self.prs.slide_master
        package = self.prs.part.package
        n = len(master.slide_layouts) + 1
        blob = etree.tostring(el, xml_declaration=True, encoding="UTF-8", standalone=True)
        part = SlideLayoutPart.load(PackURI(f"/ppt/slideLayouts/slideLayout{n}.xml"), CT.PML_SLIDE_LAYOUT, package, blob)
        part.relate_to(master.part, RT.SLIDE_MASTER)
        rid = master.part.relate_to(part, RT.SLIDE_LAYOUT)
        lst = master.element.find(_p("sldLayoutIdLst"))
        if lst is None:
            lst = etree.Element(_p("sldLayoutIdLst"))
            master.element.find(_p("clrMap")).addnext(lst)
        ids = [int(x.get("id")) for x in lst if (x.get("id") or "").isdigit()]
        etree.SubElement(lst, _p("sldLayoutId"), {"id": str(max(ids + [2147483648]) + 1), f"{{{R}}}id": rid})
        lay.layout = part.slide_layout
        return lay

    @staticmethod
    def key(prims: list[dict]) -> tuple[str, tuple]:
        """(the kind of slide, its decoration): slides with the same key go on the same layout."""
        kind = (prims[0].get("kind") if prims else None) or "bullets"
        if kind not in KIND_NAMES:
            kind = "bullets"
        bg, deco = split_deco(prims)
        return kind, (_sig(bg) if bg else "",) + tuple(_sig(p) for p in deco)

    def plan(self, decks: list[list[dict]]) -> None:
        """Every layout of the deck, in PowerPoint's menu in the order of KINDS: for each kind the arrangement most
        of its slides have (the plain name), then its other arrangements, and a sample for a kind the deck lacks."""
        from collections import Counter
        by_kind: dict[str, Counter] = {}
        first: dict[tuple, list[dict]] = {}
        for prims in decks:
            if not prims:
                continue
            k = self.key(prims)
            by_kind.setdefault(k[0], Counter())[k] += 1
            first.setdefault(k, prims)
        for kind, name, _type, _s in KINDS:
            proto = self.proto(kind)
            seen = by_kind.get(kind)
            if not seen:
                self.layouts[self.key(proto)] = self._layout(kind, name, proto, None)
                continue
            order = sorted(seen, key=lambda k: (-seen[k], list(first).index(k)))
            for i, k in enumerate(order):
                self.layouts[k] = self._layout(kind, name if i == 0 else f"{name} {i + 1}", first[k], proto)

    def layout_for(self, prims: list[dict]) -> Layout:
        k = self.key(prims)
        lay = self.layouts.get(k)
        if lay is None:  # a slide plan() did not see
            kind = k[0]
            n = sum(1 for kk in self.layouts if kk[0] == kind)
            lay = self.layouts[k] = self._layout(kind, f"{KIND_NAMES[kind]} {n + 1}" if n else KIND_NAMES[kind], prims,
                                                 self.proto(kind))
        return lay

    # ------------------------------------------------------------------ slides
    def _minimise(self, sp, slot: _Slot, prim: dict) -> None:
        """A drawn text box as the slide's placeholder: it says only what differs from the layout's placeholder."""
        sppr = sp.find(_p("spPr"))
        same = _xfrm(sp) == slot.box
        for ch in list(sppr):
            if ch.tag != _a("xfrm") or same:
                sppr.remove(ch)
        tx = sp.find(_p("txBody"))
        body = tx.find(_a("bodyPr"))
        for ch in list(body):
            body.remove(ch)
        for k, v in list(body.attrib.items()):
            if slot.body.get(k) == v:
                del body.attrib[k]
        paras = prim.get("paras") or []
        ps = tx.findall(_a("p"))
        if len(ps) != len(paras):
            return
        for para, p in zip(paras, ps):
            lvl = int(para.get("level") or 0)
            ppr = p.find(_a("pPr"))
            if ppr is None:
                ppr = etree.Element(_a("pPr"))
                p.insert(0, ppr)
            _indents(ppr)
            if lvl:
                ppr.set("lvl", str(lvl))
            L = slot.levels.get(lvl)
            if L is None:
                continue
            for k in ("algn", "marL", "indent"):
                if ppr.get(k) is not None and ppr.get(k) == L.attrs.get(k):
                    del ppr.attrib[k]
            for ch in list(ppr):
                if L.children.get(ch.tag) == _canon(ch):
                    ppr.remove(ch)
            for r in _runs(p):
                rpr = r.find(_a("rPr"))
                if rpr is None:
                    continue
                for k in ("sz", "b", "i"):
                    if rpr.get(k) is not None and rpr.get(k) == L.run.get(k):
                        del rpr.attrib[k]
                fill = rpr.find(_a("solidFill"))
                if fill is not None and L.fill == _canon(fill):
                    rpr.remove(fill)
                lat = rpr.find(_a("latin"))
                if lat is not None and L.latin and lat.get("typeface") == L.latin:
                    rpr.remove(lat)

    def _as_placeholder(self, el, slot: _Slot, prim: dict) -> None:
        """A drawn text (a text box, or PowerPoint's two copies of one with equations in it) as a placeholder."""
        shapes = [el] if el.tag == _p("sp") else list(el.iter(_p("sp")))
        for sp in shapes:
            c = sp.find(_p("nvSpPr")).find(_p("cNvPr"))
            nid = int(c.get("id") or 2)
            self._minimise(sp, slot, prim)
            self._nv(sp, slot, nid)
            ph = sp.find(_p("nvSpPr")).find(_p("nvPr")).find(_p("ph"))
            if ph.get("hasCustomPrompt"):
                del ph.attrib["hasCustomPrompt"]

    @staticmethod
    def _as_picture(el, slot: _Slot) -> None:
        """A figure as the content of the layout's picture placeholder (at its own size: the whole figure shows)."""
        nv = el.find(_p("nvPicPr"))
        if nv is None:
            return
        cn = nv.find(_p("cNvPicPr"))
        locks = cn.find(_a("picLocks")) if cn is not None else None
        if locks is None and cn is not None:
            locks = etree.SubElement(cn, _a("picLocks"), noChangeAspect="1")
        if locks is not None:
            locks.set("noGrp", "1")
        nvpr = nv.find(_p("nvPr"))
        for ch in list(nvpr):
            nvpr.remove(ch)
        nvpr.append(slot.ph())

    def add_slide(self, prims: list[dict], figs: dict, number: int):
        """One slide on its layout: its texts and figure in the layout's placeholders, the rest drawn on it."""
        from . import slides as S
        from . import slides_fonts as Fo
        lay = self.layout_for(prims)
        slide = self.prs.slides.add_slide(lay.layout)
        for ph in list(slide.placeholders):
            S._remove(ph)
        tree = slide.shapes._spTree
        made = self.draw(slide, [p for p in prims if not p.get("deco")], self.sw, self.sh, figs)
        Fo.faces_in(slide._element, self.faces)
        el_of = {id(pr): el for pr, el in made}
        used = {s.idx for s in lay.slots.values() if s.idx is not None}
        hf, boxes, plain = {}, {}, set()
        for key, prim in slots(prims):
            el = el_of.get(id(prim))
            if el is None:
                continue
            slot = lay.slots.get(key)
            if slot is None:  # the layout was made from a slide without it: it gets the placeholder now
                slot = self._new_slot(lay, key, used)
                ltree = lay.layout.element.find(_p("cSld")).find(_p("spTree"))
                ltree.append(self._pic_sp(slot, prim) if key[0] == "pic" else self._slot_sp(slot, prim))
                self._renumber(ltree)
            if key[0] == "pic":
                self._as_picture(el, slot)
            elif key[0] in ("ftr", "sldNum"):
                if el.tag != _p("sp") or key[0] in hf:
                    continue  # (an equation in a citation: it stays a text box)
                # the date, footer and number placeholders are put on a slide the way they are on a slide made
                # from an uploaded template (app/slides.py _add_hf): the layout's own, with this slide's text
                boxes[key[0]] = _xfrm(el)
                self._minimise(el, slot, prim)
                hf[key[0]] = el.find(_p("txBody"))
                if prim.get("plain"):  # a backup slide's "B2": its own words, not PowerPoint's count
                    plain.add(key[0])
                tree.remove(el)
            else:
                self._as_placeholder(el, slot, prim)
        if hf:
            added = S._add_hf(slide, lay.layout, set(hf), {"hf_text": hf, "hf_plain": plain}, number)
            for sp in added:
                name = S._ph_el_type(sp)
                slot = lay.slots.get((name, 0))
                box = boxes.get(name)
                if slot is not None and box and box != slot.box:  # elsewhere than the layout puts it
                    sppr = sp.find(_p("spPr"))
                    x = etree.SubElement(sppr, _a("xfrm"))
                    etree.SubElement(x, _a("off"), x=str(box[0]), y=str(box[1]))
                    etree.SubElement(x, _a("ext"), cx=str(box[2]), cy=str(box[3]))
        return slide, lay
