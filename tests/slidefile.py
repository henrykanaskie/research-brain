"""What a .pptx made by the app says, read as PowerPoint reads it.

A slide's text in a placeholder names only what differs from its slide layout: its font, size, weight and colour
come from the run, else the placeholder's own list style, else the layout's placeholder, else the master's, else the
master's text styles; a font "+mj-lt" or "+mn-lt" is the theme's heading or body font and a scheme colour is the
theme's, through the master's colour map. runs() gives every run of a deck with those worked out; deck_xml() the
XML of the slides with the layouts and master they stand on (a background or a header band is on the layout).
"""
from __future__ import annotations

from lxml import etree

A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
P = "{http://schemas.openxmlformats.org/presentationml/2006/main}"
MC = "{http://schemas.openxmlformats.org/markup-compatibility/2006}"


def _theme(master):
    part = next(r.target_part for r in master.part.rels.values() if r.reltype.endswith("/theme"))
    return etree.fromstring(part.blob)


def theme_fonts(prs) -> dict:
    root = _theme(prs.slide_master)
    fs = root.find(f".//{A}fontScheme")
    return {"major": fs.find(f"{A}majorFont/{A}latin").get("typeface"), "minor": fs.find(f"{A}minorFont/{A}latin").get("typeface")}


def theme_colours(prs) -> dict:
    """{dk1, lt1, ..., and tx1, bg1, tx2, bg2 through the master's colour map: "RRGGBB"}."""
    root = _theme(prs.slide_master)
    cs = root.find(f".//{A}clrScheme")
    out = {}
    for el in cs:
        c = el[0]
        out[etree.QName(el).localname] = (c.get("val") or c.get("lastClr") or "").upper()
    cm = prs.slide_master.element.find(f"{P}clrMap")
    for k in ("bg1", "tx1", "bg2", "tx2"):
        out[k] = out.get(cm.get(k), "")
    return out


def _ph(sp):
    return sp.find(f".//{P}nvPr/{P}ph")


def _match(tree_owner, ph):
    """The placeholder of a layout or master a placeholder inherits from: the same idx, else the same kind."""
    if ph is None:
        return None
    cands = [sp for sp in tree_owner.iter(f"{P}sp") if _ph(sp) is not None]
    idx, typ = ph.get("idx"), ph.get("type") or "body"
    for sp in cands:
        if idx is not None and _ph(sp).get("idx") == idx:
            return sp
    kinds = {"ctrTitle": "title", "subTitle": "body"}
    want = kinds.get(typ, typ)
    for sp in cands:
        t = _ph(sp).get("type") or "body"
        if t == typ or kinds.get(t, t) == want:
            return sp
    return None


def _chain(prs, slide, sp, lvl: int) -> list:
    """The a:lvlNpPr elements a paragraph of a shape inherits from, nearest first."""
    out = []
    tag = f"{A}lvl{lvl + 1}pPr"
    def own(el):
        if el is None:
            return
        lst = el.find(f"{P}txBody/{A}lstStyle")
        lv = lst.find(tag) if lst is not None else None
        if lv is not None:
            out.append(lv)
    own(sp)
    ph = _ph(sp)
    if ph is None:
        return out
    layout = slide.slide_layout
    lsp = _match(layout.element, ph)
    own(lsp)
    master = layout.slide_master
    msp = _match(master.element, _ph(lsp) if lsp is not None else ph)
    own(msp)
    typ = (ph.get("type") or "body")
    style = "titleStyle" if typ in ("title", "ctrTitle") else "bodyStyle" if typ in ("body", "subTitle", "obj") else "otherStyle"
    st = master.element.find(f"{P}txStyles/{P}{style}")
    lv = st.find(tag) if st is not None else None
    if lv is not None:
        out.append(lv)
    return out


def runs(prs) -> list[dict]:
    """Every run of text on the deck's slides (an equation's own runs aside), with what PowerPoint sets it in:
    {"slide" (from 1), "shape" (its element), "ph" (its placeholder type, None for a text box), "text", "font",
    "size" (points), "bold", "italic", "color" ("RRGGBB"), "level", "spacing" (line spacing, a share of single),
    "field"}."""
    fonts, colours = theme_fonts(prs), theme_colours(prs)
    out = []
    for n, slide in enumerate(prs.slides, 1):
        for sp in slide.element.iter(f"{P}sp"):
            if any(a.tag == f"{MC}Fallback" for a in sp.iterancestors()):
                continue  # the plain-character copy of a shape with equations
            tx = sp.find(f"{P}txBody")
            if tx is None:
                continue
            ph = _ph(sp)
            for p in tx.findall(f"{A}p"):
                ppr = p.find(f"{A}pPr")
                lvl = int(ppr.get("lvl") or 0) if ppr is not None else 0
                chain = _chain(prs, slide, sp, lvl)
                def para(name, child=None):
                    for el in ([ppr] if ppr is not None else []) + chain:
                        v = el.find(f"{A}{child}") if child else el.get(name)
                        if v is not None:
                            return v
                    return None
                ln = para(None, "lnSpc")
                spacing = int(ln[0].get("val")) / 100000 if ln is not None and ln[0].tag == f"{A}spcPct" else None
                for r in p:
                    if r.tag not in (f"{A}r", f"{A}fld"):
                        continue
                    rpr = r.find(f"{A}rPr")
                    props = ([rpr] if rpr is not None else []) + [d for d in (c.find(f"{A}defRPr") for c in chain) if d is not None]
                    def attr(name):
                        return next((e.get(name) for e in props if e.get(name) is not None), None)
                    def child(name):
                        return next((e.find(f"{A}{name}") for e in props if e.find(f"{A}{name}") is not None), None)
                    lat, fill = child("latin"), child("solidFill")
                    font = lat.get("typeface") if lat is not None else None
                    font = {"+mj-lt": fonts["major"], "+mn-lt": fonts["minor"]}.get(font, font)
                    color = None
                    if fill is not None and len(fill):
                        c = fill[0]
                        color = c.get("val").upper() if c.tag == f"{A}srgbClr" else colours.get(c.get("val"), "")
                    size = attr("sz")
                    out.append({"slide": n, "shape": sp, "ph": None if ph is None else (ph.get("type") or "body"),
                                "text": "".join(t.text or "" for t in r.iter(f"{A}t")), "font": font,
                                "size": int(size) / 100 if size else None, "bold": attr("b") in ("1", "true"),
                                "italic": attr("i") in ("1", "true"), "color": color, "level": lvl, "spacing": spacing,
                                "field": r.get("type") if r.tag == f"{A}fld" else None,
                                "align": para("algn"), "para": p})
    return out


def deck_xml(prs) -> str:
    """The XML of the deck's slides, of the layouts they stand on and of the master."""
    parts = [s.element for s in prs.slides]
    layouts = []
    for s in prs.slides:
        if s.slide_layout not in layouts:
            layouts.append(s.slide_layout)
    parts += [l.element for l in layouts] + [prs.slide_master.element]
    return "".join(etree.tostring(p, encoding="unicode") for p in parts)


def placeholders(slide) -> dict:
    """{placeholder type (with its idx when it has one): its text} of a slide."""
    out = {}
    for sp in slide.element.iter(f"{P}sp", f"{P}pic"):
        if any(a.tag == f"{MC}Fallback" for a in sp.iterancestors()):
            continue
        ph = _ph(sp)
        if ph is None:
            continue
        key = (ph.get("type") or "body") + (f"#{ph.get('idx')}" if ph.get("idx") else "")
        out[key] = "\n".join("".join(t.text or "" for t in p.iter(f"{A}t")) for p in sp.iter(f"{A}p"))
    return out
