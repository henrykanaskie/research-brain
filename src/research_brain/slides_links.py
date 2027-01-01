"""What a slide template links to outside its own file: left out of the decks made from it.

A template can show a picture, a video, a sound, an object of another program or a chart's numbers that are not in it, only
their address (on the web, or on somebody's computer). In a deck made from it PowerPoint would fetch them from there when the
deck is opened, and whoever keeps that address would know. leave_out() takes them out and leaves what the file itself has of
them: the still picture of a video, the last look of a linked object, the numbers a chart shows. Links that you click stay.
"""
from __future__ import annotations

from lxml import etree

A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
P = "{http://schemas.openxmlformats.org/presentationml/2006/main}"
R = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
KINDS = {"image": "picture", "video": "video", "media": "video", "audio": "sound", "oleObject": "linked object", "package": "linked object"}
# a fill of a theme's lists: each has a set number of them
_LISTS = ("fillStyleLst", "bgFillStyleLst")


def _name(el) -> str:
    return el.tag.rsplit("}", 1)[-1] if isinstance(el.tag, str) else ""


def _out(el) -> None:
    if el is not None and el.getparent() is not None:
        el.getparent().remove(el)


def _up(el, *names):
    """The nearest element around `el` (or itself) of one of these names."""
    while el is not None and _name(el) not in names:
        el = el.getparent()
    return el


def _solid(scheme: str):
    fill = etree.Element(f"{A}solidFill")
    etree.SubElement(fill, f"{A}schemeClr").set("val", scheme)
    return fill


def _swap(el, new) -> None:
    new.tail = None
    el.getparent().replace(el, new)


def _ground(root):
    """A plain background that the titles of this master or layout can be read on, when it gives them a colour: they can be
    white for the picture that was behind them. None: it says nothing of it."""
    titles = [s.find(f"{P}txBody") for s in root.iter(f"{P}sp") if any(ph.get("type") in ("title", "ctrTitle") for ph in s.iter(f"{P}ph"))]
    for place in [t for t in titles if t is not None] + root.findall(f"{P}txStyles/{P}titleStyle"):
        colour = next((c for f in place.iter(f"{A}solidFill") if _name(f.getparent()) in ("defRPr", "rPr") for c in f), None)
        if colour is None:
            continue
        if _name(colour) == "schemeClr":
            return _solid("tx1" if colour.get("val") in ("bg1", "bg2", "lt1", "lt2") else "bg1")
        if _name(colour) == "srgbClr" and len(colour.get("val", "")) == 6:
            r, g, b = (int(colour.get("val")[i:i + 2], 16) for i in (0, 2, 4))
            fill = etree.Element(f"{A}solidFill")
            etree.SubElement(fill, f"{A}srgbClr").set("val", "1F2328" if 0.3 * r + 0.59 * g + 0.11 * b > 140 else "FFFFFF")
            return fill
    return None


def _picture(blip) -> None:
    """A picture of which the file holds only the address."""
    holder = blip.getparent()
    if holder is None:
        return
    if _name(holder) == "buBlip":  # a list's mark
        mark = etree.Element(f"{A}buChar")
        mark.set("char", "\u2022")
        _swap(holder, mark)
        return
    around = holder.getparent()
    if around is None:
        return
    if _name(around) == "pic":
        frame = _up(around, "oleObj")
        _object(frame) if frame is not None else _out(around)
    elif _name(around) == "bgPr":
        root = around.getroottree().getroot()
        plain = _ground(root)
        if plain is None and _name(root) in ("sldLayout", "sld"):
            _out(around.getparent())  # its master's background
        else:
            _swap(holder, plain if plain is not None else _solid("bg1"))
    elif _name(around) in _LISTS:
        _swap(holder, _solid("phClr"))
    elif _name(around).endswith("Pr") and "rPr" in _name(around).replace("RPr", "rPr"):  # words
        _out(holder)
    else:
        _swap(holder, etree.Element(f"{A}noFill"))


def _object(ole) -> None:
    """An object of another program, kept in its own file: the picture of it stays, as a picture."""
    import copy
    frame = _up(ole, "graphicFrame")
    if frame is None:
        _out(ole)
        return
    pic = next((p for p in frame.iter(f"{P}pic") if any(b.get(f"{R}embed") for b in p.iter(f"{A}blip"))), None)
    if pic is None:
        _out(frame)
        return
    pic = copy.deepcopy(pic)
    own, now = frame.find(f"{P}nvGraphicFramePr/{P}cNvPr"), pic.find(f"{P}nvPicPr/{P}cNvPr")
    if own is not None and now is not None:
        for k in ("id", "name", "descr"):
            if own.get(k):
                now.set(k, own.get(k))
    place, props = frame.find(f"{P}xfrm"), pic.find(f"{P}spPr")
    if place is not None and props is not None:
        for old in props.findall(f"{A}xfrm"):
            props.remove(old)
        xfrm = etree.Element(f"{A}xfrm", dict(place.attrib))
        xfrm.extend(copy.deepcopy(list(place)))
        props.insert(0, xfrm)
    _swap(frame, pic)


def _played(el, root) -> None:
    """A video or sound: its still picture stays, without what would play it."""
    props = _up(el, "cNvPr", "nvPicPr", "nvSpPr", "pic", "sp")
    shape = _up(props, "pic", "sp") if props is not None else None
    _out(_up(el, "ext") if _name(el) == "media" else el)
    for click in list(shape.iter(f"{A}hlinkClick")) if shape is not None else ():
        if click.get("action", "").startswith("ppaction://media"):
            _out(click)
    for timing in root.findall(f"{P}timing"):
        if any(_name(x) in ("video", "audio") for x in timing.iter()):
            _out(timing)


def _drop(root, rid: str) -> bool:
    """Everything in a part that points at this relationship. Whether something that was shown is gone with it."""
    lost = False
    for el in [e for e in root.iter() if isinstance(e.tag, str) and any(k.startswith(R) and v == rid for k, v in e.attrib.items())]:
        if el is not root and _up(el, _name(root)) is not root:
            continue  # (gone with another one)
        name = _name(el)
        if name in ("blip", "svgBlip"):
            for k in [k for k, v in el.attrib.items() if k.startswith(R) and v == rid]:
                del el.attrib[k]
            if name == "svgBlip":
                if not el.get(f"{R}embed"):
                    _out(_up(el, "ext") if _up(el, "ext") is not None else el)
            elif not el.get(f"{R}embed"):  # (else the file has a copy of it)
                _picture(el)
                lost = True
            continue
        lost = True
        if name == "oleObj":
            _object(el)
        elif name in ("videoFile", "audioFile", "quickTimeFile", "media"):
            _played(el, root)
        elif name == "externalData":  # a chart's workbook: the chart has the numbers it shows
            _out(el)
            lost = False
        elif name == "snd":  # the sound of a slide change
            _out(_up(el, "sndAc") if _up(el, "sndAc") is not None else el)
        elif el is root:
            for k in [k for k, v in el.attrib.items() if k.startswith(R) and v == rid]:
                del el.attrib[k]
        else:
            _out(el)
    return lost


def leave_out(prs) -> dict:
    """Takes out everything the presentation would fetch from outside its file. {what it was: how many} of what it showed."""
    gone: dict = {}
    pkg = prs.part.package
    for rid in [k for k, rel in pkg._rels.items() if rel.is_external and not rel.reltype.endswith("/hyperlink")]:
        pkg._rels.pop(rid)
    for part in list(pkg.iter_parts()):
        links = {k: rel.reltype.rsplit("/", 1)[-1] for k, rel in part.rels.items() if rel.is_external and not rel.reltype.endswith("/hyperlink")}
        if not links:
            continue
        root, parsed = getattr(part, "_element", None), None
        if root is None:  # a part that python-pptx keeps as it is in the file: a theme, a drawing
            try:
                root = parsed = etree.fromstring(part.blob, etree.XMLParser(resolve_entities=False, no_network=True))
            except (etree.XMLSyntaxError, ValueError):
                root = None
        seen = set()
        for rid, kind in links.items():
            target = (kind in ("video", "media"), part.rels[rid].target_ref)
            if root is not None and _drop(root, rid) and target not in seen:  # (a video is named twice)
                what = KINDS.get(kind, "linked object")
                gone[what] = gone.get(what, 0) + 1
                seen.add(target)
            part.rels.pop(rid)
        if parsed is not None:
            part._blob = etree.tostring(parsed, xml_declaration=True, encoding="UTF-8", standalone=True)
    return gone


def note(gone: dict) -> str:
    """What the page says of them ("" when there were none)."""
    if not gone:
        return ""
    each = [f"{n} {what}{'s' if n > 1 else ''}" for what, n in gone.items()]
    what = " and ".join([", ".join(each[:-1]), each[-1]] if len(each) > 1 else each)
    one = sum(gone.values()) == 1
    return (f"The template links to {what} outside its own file. {'It is' if one else 'They are'} left out of your decks, so opening "
            f"one fetches nothing. To have {'it' if one else 'them'} on your slides, put {'it' if one else 'them'} in the template itself.")
