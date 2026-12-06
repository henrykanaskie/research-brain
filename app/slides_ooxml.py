"""A PowerPoint slide as the page's drawing primitives, read from the .pptx itself (OOXML), so the preview of a deck
made from your template is the file: the same master, layout and slide shapes in the same places, colours, fonts,
sizes, bullets and spacing, with slide numbers, dates and footers filled in.

  render_slide(prs, slide, number)  primitives for one slide (static/slides.js drawPrims draws them)
  text_style(prs, layout, ph, lvl)  the size, font and colour a placeholder's text has at a level, after the slide
                                    master and layout's inheritance (app/slides.py fits text with it)
  date_text(fmt)                    a date field's text, as PowerPoint writes it for today

What is read: backgrounds (solid, gradient, picture; the theme's background styles), the master's and layout's
artwork (rectangles, rounded rectangles, ovals, lines and connectors, freeforms, a few preset shapes, pictures with
their cropping, groups, tables), each shape's fill, outline, rotation and flips, theme colours through the colour
map with their tints and shades, the theme's fill and line styles (p:style), and text with the full inheritance of
PowerPoint: the run, the paragraph, the shape's list style, the layout's and master's placeholder, the master's
title, body and other text styles and the presentation's default text style. Fields (slide number, date) are filled
in. Charts, SmartArt, video and 3D effects are not drawn; shadows, glows and reflections are left out.

Primitives are fractions of the slide (x, y, w, h) and sizes in points on a 960 pt wide slide (as
app/slides_design.py draws), so a 4:3 slide's text is scaled the same way as its width.
"""
from __future__ import annotations

import colorsys
import datetime as _dt
import hashlib
import io
import math
import re
import sys
import threading
from collections import OrderedDict

from . import slides_fonts as F

A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
P = "{http://schemas.openxmlformats.org/presentationml/2006/main}"
R = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
MC = "{http://schemas.openxmlformats.org/markup-compatibility/2006}"
EMU_PT = 12700
SINGLE = 1.2  # PowerPoint's single line spacing, in font sizes

# ---------------------------------------------------------------- pictures, served to the page by URL
_assets: "OrderedDict[str, tuple[str, bytes]]" = OrderedDict()
_assets_lock = threading.Lock()
_ASSET_BYTES = 120 * 1024 * 1024
_by_blob: dict[str, str | None] = {}


def asset(key: str) -> tuple[str, bytes] | None:
    with _assets_lock:
        hit = _assets.get(key)
        if hit:
            _assets.move_to_end(key)
        return hit


def _keep(mime: str, data: bytes, ext: str) -> str:
    key = hashlib.sha1(data).hexdigest()[:24] + "." + ext
    with _assets_lock:
        if key not in _assets:
            _assets[key] = (mime, data)
            total = sum(len(v[1]) for v in _assets.values())
            while total > _ASSET_BYTES and len(_assets) > 1:
                _k, v = _assets.popitem(last=False)
                total -= len(v[1])
    return f"/api/slides/asset/{key}"


def picture_url(blob: bytes, max_px: int = 1800) -> str | None:
    """A URL the page can show the picture at (PNG or JPEG, at most max_px wide), None for a kind the browser can't
    show and this computer can't convert (EMF and WMF without Windows)."""
    h = hashlib.sha1(blob).hexdigest()
    if h in _by_blob:
        return _by_blob[h]
    url = None
    try:
        if blob[:8] == b"\x89PNG\r\n\x1a\n" or blob[:3] == b"\xff\xd8\xff" or blob[:6] in (b"GIF87a", b"GIF89a"):
            from PIL import Image
            im = Image.open(io.BytesIO(blob))
            if im.width <= max_px and len(blob) < 3_000_000:
                mime = "image/png" if blob[:4] == b"\x89PNG" else ("image/gif" if blob[:3] == b"GIF" else "image/jpeg")
                url = _keep(mime, blob, mime.split("/")[1])
            else:
                url = _convert(im, max_px)
        elif blob.lstrip()[:5] in (b"<?xml", b"<svg ") or b"<svg" in blob[:400]:
            url = None  # never served (a picture that could run script); PowerPoint keeps a PNG copy beside it
        else:
            from PIL import Image
            im = Image.open(io.BytesIO(blob))  # TIFF, BMP, WMF/EMF where Pillow can read them
            im.load()
            url = _convert(im, max_px)
    except Exception:
        url = None
    _by_blob[h] = url
    return url


def _convert(im, max_px: int) -> str:
    if im.width > max_px:
        im = im.resize((max_px, max(1, round(im.height * max_px / im.width))))
    alpha = im.mode in ("RGBA", "LA", "PA") or (im.mode == "P" and "transparency" in im.info)
    buf = io.BytesIO()
    if alpha:
        im.convert("RGBA").save(buf, "PNG", optimize=True)
        return _keep("image/png", buf.getvalue(), "png")
    im.convert("RGB").save(buf, "JPEG", quality=86)
    return _keep("image/jpeg", buf.getvalue(), "jpeg")


_duo: dict = {}


def _duotone(blob: bytes, dark: str, light: str) -> str | None:
    """A picture recoloured from one colour (its darks) to another (its lights), as PowerPoint's duotone."""
    key = (hashlib.sha1(blob).hexdigest(), dark, light)
    if key in _duo:
        return _duo[key]
    url = None
    try:
        from PIL import Image, ImageOps
        im = Image.open(io.BytesIO(blob))
        im.load()
        if im.width > 1600:
            im = im.resize((1600, max(1, round(im.height * 1600 / im.width))))
        g = im.convert("L")
        out = ImageOps.colorize(g, "#" + dark, "#" + light)
        buf = io.BytesIO()
        out.convert("RGB").save(buf, "JPEG", quality=86)
        url = _keep("image/jpeg", buf.getvalue(), "jpeg")
    except Exception:
        url = None
    _duo[key] = url
    return url


def font_url(data: bytes) -> str:
    return _keep("font/ttf", data, "ttf")


# ---------------------------------------------------------------- colours
PRESET = {"black": "000000", "white": "FFFFFF", "red": "FF0000", "green": "008000", "blue": "0000FF",
          "yellow": "FFFF00", "gray": "808080", "grey": "808080", "darkGray": "A9A9A9", "lightGray": "D3D3D3",
          "orange": "FFA500", "navy": "000080", "silver": "C0C0C0", "maroon": "800000", "purple": "800080"}
SYS = {"windowText": "000000", "window": "FFFFFF", "btnFace": "F0F0F0", "highlight": "0078D7"}


def _local(tag) -> str:
    return tag.split("}")[1] if isinstance(tag, str) and "}" in tag else str(tag)


def _hex(r: float, g: float, b: float) -> str:
    c = lambda v: max(0, min(255, int(round(v))))
    return f"{c(r):02X}{c(g):02X}{c(b):02X}"


def _rgb(h: str) -> tuple[int, int, int]:
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def _linear(c: float) -> float:
    """An sRGB channel (0 to 255) as linear light (0 to 1)."""
    v = max(0.0, min(1.0, c / 255))
    return v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4


def _gamma(v: float) -> float:
    """Linear light (0 to 1) as an sRGB channel (0 to 255)."""
    v = max(0.0, min(1.0, v))
    return 255 * (v * 12.92 if v <= 0.0031308 else 1.055 * v ** (1 / 2.4) - 0.055)


def _mods(base: str, el) -> tuple[str, float]:
    r, g, b = _rgb(base)
    alpha = 1.0
    for m in el:
        t, v = _local(m.tag), m.get("val")
        try:
            x = int(v) / 100000 if v is not None else None
        except ValueError:
            continue
        if x is None:
            continue
        if t == "alpha":
            alpha = x
        elif t == "tint":  # towards white, in linear light as PowerPoint mixes (half a tint of black is #BCBCBC)
            r, g, b = (_gamma(_linear(c) * x + (1 - x)) for c in (r, g, b))
        elif t == "shade":  # towards black, in linear light (half a shade of white is #BCBCBC too)
            r, g, b = (_gamma(_linear(c) * x) for c in (r, g, b))
        elif t in ("lumMod", "lumOff", "satMod", "satOff", "hueOff", "hueMod"):
            h, l, s = colorsys.rgb_to_hls(r / 255, g / 255, b / 255)
            if t == "lumMod":
                l *= x
            elif t == "lumOff":
                l += x
            elif t == "satMod":
                s *= x
            elif t == "satOff":
                s += x
            elif t == "hueOff":
                h = (h + int(v) / 60000 / 360) % 1
            elif t == "hueMod":
                h = (h * x) % 1
            l, s = max(0, min(1, l)), max(0, min(1, s))
            r, g, b = (c * 255 for c in colorsys.hls_to_rgb(h, l, s))
        elif t == "inv":
            r, g, b = 255 - r, 255 - g, 255 - b
        elif t == "gray":
            y = 0.299 * r + 0.587 * g + 0.114 * b
            r = g = b = y
    return _hex(r, g, b), alpha


class Ctx:
    """What a shape's colours, fonts and styles are read against: the theme, the colour map, the slide number."""

    def __init__(self, deck: "Deck", master, clrmap: dict, number: int = 0, part=None):
        self.deck, self.master, self.clrmap, self.number, self.part = deck, master, clrmap, number, part
        self.theme = deck.theme(master)

    def scheme(self, v: str) -> str | None:
        v = self.clrmap.get(v, v)
        return self.theme["colors"].get(v)

    def color(self, parent, ph: tuple[str, float] | None = None) -> tuple[str, float] | None:
        """(RRGGBB, alpha) of the colour element inside parent."""
        if parent is None:
            return None
        for c in parent:
            t = _local(c.tag)
            base = None
            if t == "srgbClr":
                base = (c.get("val") or "").upper()
            elif t == "schemeClr":
                v = c.get("val") or ""
                if v == "phClr":
                    if ph is None:
                        continue
                    hx, a0 = ph
                    out, a = _mods(hx, c)
                    return out, a * a0
                base = self.scheme(v)
            elif t == "sysClr":
                base = (c.get("lastClr") or SYS.get(c.get("val") or "", "000000")).upper()
            elif t == "prstClr":
                base = PRESET.get(c.get("val") or "")
            elif t == "scrgbClr":
                lin = lambda v: 255 * (12.92 * v if v <= 0.0031308 else 1.055 * v ** (1 / 2.4) - 0.055)
                try:
                    base = _hex(*(lin(int(c.get(k, "0")) / 100000) for k in ("r", "g", "b")))
                except ValueError:
                    base = None
            elif t == "hslClr":
                try:
                    h = int(c.get("hue", "0")) / 60000 / 360
                    s, l = int(c.get("sat", "0")) / 100000, int(c.get("lum", "0")) / 100000
                    base = _hex(*(x * 255 for x in colorsys.hls_to_rgb(h, l, s)))
                except ValueError:
                    base = None
            else:
                continue
            if not base or not re.fullmatch(r"[0-9A-F]{6}", base):
                return None
            return _mods(base, c)
        return None


def css_color(c: tuple[str, float] | None) -> str | None:
    if c is None:
        return None
    hx, a = c
    if a >= 0.999:
        return "#" + hx
    return "#" + hx + f"{max(0, min(255, int(round(a * 255)))):02X}"


# ---------------------------------------------------------------- the deck: themes, masters, text styles
class Deck:
    def __init__(self, prs):
        self.prs = prs
        self.sw, self.sh = int(prs.slide_width), int(prs.slide_height)
        self.k = 960.0 / (self.sw / EMU_PT)  # points on this slide -> points on a 960 pt wide slide
        self._themes: dict = {}
        el = prs.part._element
        self.default_style = el.find(f"{P}defaultTextStyle")
        try:
            self.first_number = int(el.get("firstSlideNum") or 1)
        except ValueError:
            self.first_number = 1
        self.fonts_used: set[str] = set()

    def theme(self, master) -> dict:
        key = id(master.part)
        if key in self._themes:
            return self._themes[key]
        from pptx.opc.constants import RELATIONSHIP_TYPE as RT
        out = {"colors": {}, "major": {}, "minor": {}, "fills": [], "bgfills": [], "lines": [], "part": None}
        try:
            from lxml import etree
            tpart = master.part.part_related_by(RT.THEME)
            out["part"] = tpart  # a theme's picture fills point into the theme's own relationships
            th = etree.fromstring(tpart.blob, etree.XMLParser(resolve_entities=False, no_network=True))
        except Exception:
            th = None
        if th is not None:
            cs = th.find(f".//{A}clrScheme")
            if cs is not None:
                for c in cs:
                    srgb, sysc = c.find(f"{A}srgbClr"), c.find(f"{A}sysClr")
                    val = srgb.get("val") if srgb is not None else (sysc.get("lastClr") if sysc is not None else None)
                    if val and re.fullmatch(r"[0-9A-Fa-f]{6}", val):
                        out["colors"][_local(c.tag)] = val.upper()
            fs = th.find(f".//{A}fontScheme")
            if fs is not None:
                for key2, tag in (("major", "majorFont"), ("minor", "minorFont")):
                    f = fs.find(f"{A}{tag}")
                    if f is None:
                        continue
                    for script in ("latin", "ea", "cs"):
                        e = f.find(f"{A}{script}")
                        if e is not None and e.get("typeface"):
                            out[key2][script] = e.get("typeface")
            fm = th.find(f".//{A}fmtScheme")
            if fm is not None:
                for key2, tag in (("fills", "fillStyleLst"), ("bgfills", "bgFillStyleLst"), ("lines", "lnStyleLst")):
                    lst = fm.find(f"{A}{tag}")
                    if lst is not None:
                        out[key2] = list(lst)
        self._themes[key] = out
        return out

    def face(self, typeface: str | None, theme: dict, text: str = "") -> str | None:
        """A typeface as written (+mj-lt is the theme's heading font, +mn-lt its body font ...)."""
        if not typeface:
            return None
        m = re.fullmatch(r"\+(mj|mn)-(lt|ea|cs)", typeface)
        if m:
            fam = theme["major" if m.group(1) == "mj" else "minor"]
            typeface = fam.get({"lt": "latin", "ea": "ea", "cs": "cs"}[m.group(2)]) or fam.get("latin")
        return typeface or None


def _clrmap(el) -> dict | None:
    if el is None:
        return None
    return {k: v for k, v in el.attrib.items()}


def _ph(el):
    """The p:ph of a shape element, else None."""
    nv = None
    for tag in ("nvSpPr", "nvPicPr", "nvGraphicFramePr", "nvCxnSpPr", "nvGrpSpPr"):
        nv = el.find(f"{P}{tag}")
        if nv is not None:
            break
    if nv is None:
        return None
    return nv.find(f"{P}nvPr/{P}ph")


TITLES = ("title", "ctrTitle")
HF = ("dt", "ftr", "sldNum", "hdr")


def _ph_type(ph) -> str:
    return ph.get("type") or "obj"


def _match_ph(tree, ph, master_level: bool = False):
    """The placeholder on a layout (by idx, then type) or master (by type) that ph inherits from."""
    if tree is None or ph is None:
        return None
    t, idx = _ph_type(ph), ph.get("idx")
    cands = []
    for el in tree.iter(f"{P}sp", f"{P}pic", f"{P}graphicFrame"):
        p2 = _ph(el)
        if p2 is not None:
            cands.append((el, p2))
    if not master_level and idx is not None:
        for el, p2 in cands:
            if p2.get("idx") == idx:
                return el
    want = t
    if master_level:
        want = "title" if t in TITLES else (t if t in HF else "body")
    for el, p2 in cands:
        t2 = _ph_type(p2)
        if t2 == want or (want == "title" and t2 in TITLES) or (t in TITLES and t2 in TITLES):
            return el
    if not master_level:
        for el, p2 in cands:
            t2 = _ph_type(p2)
            if t in ("body", "obj", "subTitle") and t2 in ("body", "obj"):
                return el
    return None


# ---------------------------------------------------------------- fills, lines, geometry
def _style_entry(lst: list, idx: int):
    if idx <= 0:
        return None
    if idx >= 1000:
        idx -= 1000
    return lst[idx - 1] if 0 < idx <= len(lst) else (lst[-1] if lst else None)


def _blip_url(blip, related, cx: "Ctx", ph=None) -> str | None:
    """The URL of a picture as the file recolours it (a:duotone, a:grayscl); None when it can't be shown."""
    try:
        blob = related(blip.get(f"{R}embed")).blob
        duo = blip.find(f"{A}duotone")
        cols = [cx.color([c], ph) for c in (list(duo) if duo is not None else [])]
        if duo is not None and len(cols) == 2 and all(cols):
            return _duotone(blob, cols[0][0], cols[1][0])
        lum = blip.find(f"{A}lum")
        if lum is not None:
            try:
                bright, contrast = int(lum.get("bright") or 0) / 100000, int(lum.get("contrast") or 0) / 100000
            except ValueError:
                bright = contrast = 0.0
            if bright or contrast:
                return _lum(blob, bright, contrast, blip.find(f"{A}grayscl") is not None)
        url = picture_url(blob)
        if blip.find(f"{A}grayscl") is not None and url:
            url = _duotone(blob, "000000", "FFFFFF")
        return url
    except Exception:
        return None


_lums: dict = {}


def _lum(blob: bytes, bright: float, contrast: float, gray: bool = False) -> str | None:
    """A picture made lighter or darker and flatter or harsher (a:lum bright, contrast), as PowerPoint's Picture
    Corrections: the contrast about middle grey, then the brightness towards white (or black)."""
    key = (hashlib.sha1(blob).hexdigest(), round(bright, 3), round(contrast, 3), gray)
    if key in _lums:
        return _lums[key]
    url = None
    try:
        from PIL import Image
        im = Image.open(io.BytesIO(blob))
        im.load()
        if im.width > 1600:
            im = im.resize((1600, max(1, round(im.height * 1600 / im.width))))
        alpha = im.convert("RGBA").getchannel("A") if (im.mode in ("RGBA", "LA", "PA") or "transparency" in im.info) else None
        rgb = im.convert("L").convert("RGB") if gray else im.convert("RGB")
        c = max(0.0, 1 + contrast) if contrast <= 0 else 1 / max(0.02, 1 - contrast)

        def f(v):
            x = (v / 255 - 0.5) * c + 0.5
            x = x + bright * (1 - x) if bright >= 0 else x * (1 + bright)
            return max(0, min(255, round(x * 255)))
        rgb = rgb.point([f(v) for v in range(256)] * 3)
        buf = io.BytesIO()
        if alpha is not None:
            rgb.putalpha(alpha)
            rgb.save(buf, "PNG", optimize=True)
            url = _keep("image/png", buf.getvalue(), "png")
        else:
            rgb.save(buf, "JPEG", quality=86)
            url = _keep("image/jpeg", buf.getvalue(), "jpeg")
    except Exception:
        url = None
    _lums[key] = url
    return url


def _tile(blob: bytes, tile, k: float) -> dict:
    """How a picture fill is tiled (a:tile): {tsize: [w, h] of one tile in points on a 960 pt wide slide, talign}."""
    out: dict = {}
    try:
        from PIL import Image
        im = Image.open(io.BytesIO(blob))
        dpi = im.info.get("dpi") or (96, 96)
        dx, dy = (float(dpi[0]) or 96.0), (float(dpi[1]) or 96.0)
        sx, sy = int(tile.get("sx") or 100000) / 100000, int(tile.get("sy") or 100000) / 100000
        out["tsize"] = [round(im.width / dx * 72 * sx * k, 2), round(im.height / dy * 72 * sy * k, 2)]
        out["talign"] = tile.get("algn") or "tl"
    except Exception:
        pass
    return out


def _path_gradient(path, tile=None) -> dict:
    """Where a path gradient (from a corner, from the centre ...) starts, as fractions of the shape: {at: [x, y]}.
    Measured against PowerPoint's own drawing: the first stop is at the middle of the focus rectangle
    (a:fillToRect, in the shape's box) and the last on the true circle through the shape's four corners, whatever
    a:tileRect says; between them each colour is a circle that shrinks from that one towards the focus (so from a
    corner the colours reach as far along the long side as along the short one). The colours are mixed as sRGB.
    The page (static/slides.js radial) and the PDF (app/slides_pdf.py) draw it from this one point."""
    out = []
    ftr = path.find(f"{A}fillToRect")
    for key in ("l", "t", "r", "b"):
        try:
            out.append(int(ftr.get(key) or 0) / 100000 if ftr is not None else 0.0)
        except ValueError:
            out.append(0.0)
    fl, ft, fr, fb = out
    return {"at": [round((fl + (1 - fr)) / 2, 4), round((ft + (1 - fb)) / 2, 4)]}


def fill_of(el, cx: Ctx, ph=None, part=None):
    """The fill in el (spPr, bgPr, a style entry): None when el has none (inherit), {} for no fill, else
    {fill, grad?, img?}."""
    if el is None:
        return None
    if _local(el.tag) in ("solidFill", "gradFill", "blipFill", "noFill", "pattFill", "grpFill"):
        items = [el]
    else:
        items = list(el)
    for f in items:
        t = _local(f.tag)
        if t == "noFill":
            return {}
        if t == "solidFill":
            c = cx.color(f, ph)
            return {"fill": css_color(c)} if c else {}
        if t == "gradFill":
            stops = []
            for gs in f.iter(f"{A}gs"):
                c = cx.color(gs, ph)
                if c:
                    try:
                        pos = int(gs.get("pos") or 0) / 1000
                    except ValueError:
                        pos = 0
                    stops.append((pos, css_color(c)))
            if not stops:
                return {}
            stops.sort()
            lin, path = f.find(f"{A}lin"), f.find(f"{A}path")
            ang = 0.0
            if lin is not None:
                try:
                    ang = int(lin.get("ang") or 0) / 60000
                except ValueError:
                    ang = 0.0
            g = {"angle": ang, "to": stops[-1][1], "stops": [f"{c} {p:.1f}%" for p, c in stops]}
            if path is not None:
                g["radial"] = True
                g.update(_path_gradient(path, f.find(f"{A}tileRect")))
            return {"fill": stops[0][1], "grad": g}
        if t == "blipFill":
            blip = f.find(f"{A}blip")
            rid = blip.get(f"{R}embed") if blip is not None else None
            url = None
            if rid and part is not None:
                url = _blip_url(blip, part.related_part, cx, ph)
            out = {"img": url} if url else {}
            if blip is not None and url:
                a = blip.find(f"{A}alphaModFix")
                if a is not None:
                    try:
                        out["alpha"] = int(a.get("amt") or 100000) / 100000
                    except ValueError:
                        pass
            if f.find(f"{A}tile") is not None:
                out["tile"] = True
                if url and rid and part is not None:
                    try:
                        out.update(_tile(part.related_part(rid).blob, f.find(f"{A}tile"), cx.deck.k))
                    except Exception:
                        pass
            return out
        if t == "pattFill":
            fg, bg = cx.color(f.find(f"{A}fgClr"), ph), cx.color(f.find(f"{A}bgClr"), ph)
            if fg and bg:  # a pattern, seen from afar: its two colours mixed
                a, b = _rgb(fg[0]), _rgb(bg[0])
                return {"fill": "#" + _hex(*((x + y) / 2 for x, y in zip(a, b)))}
            return {"fill": css_color(fg or bg)} if (fg or bg) else {}
        if t == "grpFill":
            return {"group": True}
    return None


def _ref_color(ref, cx: Ctx):
    return cx.color(ref) if ref is not None else None


def shape_fill(sp_pr, style, cx: Ctx, part, inherited=None):
    f = fill_of(sp_pr, cx, part=part)
    if f is None and inherited is not None:
        f = inherited
    if f is None and style is not None:
        ref = style.find(f"{A}fillRef")
        if ref is not None:
            try:
                idx = int(ref.get("idx") or 0)
            except ValueError:
                idx = 0
            entry = _style_entry(cx.theme["bgfills"] if idx >= 1000 else cx.theme["fills"], idx)
            f = fill_of(entry, cx, ph=_ref_color(ref, cx), part=cx.theme.get("part") or part) if entry is not None else {}
    return f or {}


DASHES = {"dash", "lgDash", "sysDash", "sysDot", "dot", "dashDot", "lgDashDot", "lgDashDotDot", "sysDashDot",
          "sysDashDotDot"}


def line_of(sp_pr, style, cx: Ctx, inherited=None) -> dict:
    """{color, w (pt), dash} of a shape's outline, {} for none."""
    ln = sp_pr.find(f"{A}ln") if sp_pr is not None else None
    if ln is None and inherited is not None:
        return inherited
    base: dict = {}
    if style is not None:
        ref = style.find(f"{A}lnRef")
        if ref is not None:
            try:
                idx = int(ref.get("idx") or 0)
            except ValueError:
                idx = 0
            entry = _style_entry(cx.theme["lines"], idx)
            if entry is not None:
                base = _ln(entry, cx, _ref_color(ref, cx))
    if ln is None:
        return base
    own = _ln(ln, cx, None)
    if own.get("none"):
        return {}
    out = {**base, **{k: v for k, v in own.items() if v is not None}}
    return out if out.get("color") else {}


def _ln(ln, cx: Ctx, ph) -> dict:
    out: dict = {}
    if ln.get("w"):
        try:
            out["w"] = int(ln.get("w")) / EMU_PT
        except ValueError:
            pass
    for c in ln:
        t = _local(c.tag)
        if t == "noFill":
            return {"none": True}
        if t == "solidFill":
            out["color"] = css_color(cx.color(c, ph))
        elif t == "gradFill":
            gs = c.find(f".//{A}gs")
            if gs is not None:
                out["color"] = css_color(cx.color(gs, ph))
        elif t == "prstDash" and c.get("val") in DASHES:
            out["dash"] = True
        elif t in ("headEnd", "tailEnd") and c.get("type") not in (None, "none"):
            out["head" if t == "headEnd" else "tail"] = c.get("type")
    if "w" not in out and out.get("color"):
        out["w"] = 0.75
    return out


def _xfrm(el):
    """(x, y, w, h, rot (degrees), flipH, flipV) in EMU from an a:xfrm or p:xfrm, else None."""
    if el is None:
        return None
    off, ext = el.find(f"{A}off"), el.find(f"{A}ext")
    if off is None or ext is None:
        return None
    try:
        x, y = int(off.get("x") or 0), int(off.get("y") or 0)
        w, h = int(ext.get("cx") or 0), int(ext.get("cy") or 0)
        rot = int(el.get("rot") or 0) / 60000
    except ValueError:
        return None
    return [x, y, w, h, rot, el.get("flipH") in ("1", "true"), el.get("flipV") in ("1", "true")]


# ---------------------------------------------------------------- text
_BUL_MAP = {  # Wingdings and Symbol bullets as the Unicode characters they show
    ("wingdings", "§"): "▪", ("wingdings", "Ø"): "➢", ("wingdings", "ü"): "✓", ("wingdings", "q"): "❑",
    ("wingdings", "v"): "❖", ("wingdings", "l"): "●", ("wingdings", "n"): "■", ("wingdings", "o"): "□",
    ("wingdings", "ú"): "▫", ("wingdings", "à"): "➔", ("wingdings", "è"): "➔", ("wingdings", "Ÿ"): "•",
    ("wingdings", "w"): "◆", ("wingdings", "u"): "◆", ("wingdings", "®"): "◆", ("wingdings", "¨"): "◻",
    ("wingdings", "ð"): "⇨", ("wingdings", "p"): "□", ("wingdings", "x"): "☒", ("wingdings", "þ"): "☑",
    ("wingdings", "û"): "✗", ("wingdings", "J"): "☺", ("wingdings", "F"): "☞", ("wingdings", "¡"): "○",
    ("wingdings", "¤"): "◉", ("wingdings", "t"): "⧫", ("wingdings", "ý"): "☒", ("wingdings", "ñ"): "⇧",
    ("wingdings 2", "\x96"): "•", ("wingdings 2", "\x97"): "•", ("wingdings 2", "\x98"): "●", ("wingdings 2", "\x99"): "●",
    ("wingdings 2", "\x9e"): "⬥", ("wingdings 2", "\x9f"): "◆", ("wingdings 2", "¡"): "■", ("wingdings 2", "¢"): "■",
    ("wingdings 2", "£"): "□", ("wingdings 2", "P"): "✓", ("wingdings 2", "R"): "☑", ("wingdings 2", "O"): "✗",
    ("wingdings 2", "\x90"): "▫", ("wingdings 2", "\x91"): "▪", ("wingdings 2", "\x95"): "•", ("wingdings 2", "\x9a"): "○",
    ("wingdings 2", "¿"): "◆", ("wingdings 2", "À"): "◇", ("wingdings 2", "\x9c"): "○", ("wingdings 2", "\x9d"): "◆",
    ("wingdings 3", "p"): "▲", ("wingdings 3", "q"): "▼", ("wingdings 3", "r"): "△", ("wingdings 3", "s"): "▽",
    ("wingdings 3", "t"): "◀", ("wingdings 3", "u"): "▶", ("wingdings 3", "v"): "◁", ("wingdings 3", "w"): "▷",
    ("wingdings 3", "x"): "◣", ("wingdings 3", "y"): "◢", ("wingdings 3", "z"): "◤", ("wingdings 3", "{"): "◥",
    ("wingdings 3", "|"): "◀", ("wingdings 3", "}"): "▶", ("wingdings 3", "~"): "▲", ("wingdings 3", "\x7f"): "▼",
    ("wingdings 3", "\x80"): "◀", ("wingdings 3", "\x81"): "▶", ("wingdings 3", "\x82"): "▲", ("wingdings 3", "\x83"): "▼",
    ("wingdings 3", "g"): "←", ("wingdings 3", "h"): "→", ("wingdings 3", "i"): "↑", ("wingdings 3", "j"): "↓",
    ("wingdings 3", "\x84"): "◂", ("wingdings 3", "\x85"): "▸", ("wingdings 3", "\x86"): "▴", ("wingdings 3", "\x87"): "▾",
    ("symbol", "·"): "•", ("symbol", "-"): "\u2013", ("symbol", "Þ"): "⇒", ("symbol", "®"): "→", ("symbol", "¨"): "♦",
    ("symbol", "à"): "◊", ("symbol", "Ñ"): "∇", ("symbol", "*"): "∗", ("symbol", "\u00b0"): "°",
}
_SYMBOL_FONTS = ("wingdings", "webdings", "symbol", "zapf dingbats", "monotype sorts")


def _bullet_char(ch: str, bfont: str | None) -> str:
    """A bullet character as the Unicode character PowerPoint draws: a symbol font (Wingdings, Symbol) keeps its
    pictures at the codes of ordinary letters, and writes them as U+F0xx in the file."""
    ch = ch or "•"
    low = (bfont or "").strip().lower()
    if not low.startswith(_SYMBOL_FONTS):
        return ch
    c0 = ch[0]
    if 0xF000 <= ord(c0) <= 0xF0FF:  # the font's private codes: the same pictures as 0x00 to 0xFF
        c0 = chr(ord(c0) - 0xF000)
    hit = _BUL_MAP.get((low, c0))
    if hit is None and 0x80 <= ord(c0) <= 0x9F:  # read as Windows-1252 by some writers
        try:
            hit = _BUL_MAP.get((low, c0.encode("latin-1").decode("cp1252")))
        except (UnicodeError, ValueError):
            hit = None
    if hit is None and 0x100 <= ord(c0):
        try:
            hit = _BUL_MAP.get((low, c0.encode("cp1252").decode("latin-1")))
        except (UnicodeError, ValueError):
            hit = None
    if hit is not None:
        return hit
    return "▪" if ord(c0) > 0x7f else "•"


def _merge_ppr(d: dict, el) -> None:
    """A paragraph's properties (a:pPr or a:lvlNpPr) on top of d."""
    if el is None:
        return
    for k in ("marL", "indent", "algn", "rtl"):
        if el.get(k) is not None:
            d[k] = el.get(k)
    for c in el:
        t = _local(c.tag)
        if t in ("lnSpc", "spcBef", "spcAft"):
            pct, pts = c.find(f"{A}spcPct"), c.find(f"{A}spcPts")
            try:
                if pct is not None:
                    d[t] = ("pct", int(pct.get("val") or 0) / 100000)
                elif pts is not None:
                    d[t] = ("pts", int(pts.get("val") or 0) / 100)
            except ValueError:
                pass
        elif t in ("buNone", "buChar", "buAutoNum", "buBlip"):
            d["bu"] = (t, c.get("char"), c.get("type"), c.get("startAt"))
        elif t == "buClrTx":
            d.pop("buClr", None)
        elif t == "buClr":
            d["buClr"] = c
        elif t == "buSzTx":
            d.pop("buSz", None)
        elif t == "buSzPct":
            d["buSz"] = ("pct", c.get("val"))
        elif t == "buSzPts":
            d["buSz"] = ("pts", c.get("val"))
        elif t == "buFontTx":
            d.pop("buFont", None)
        elif t == "buFont":
            d["buFont"] = c.get("typeface")
        elif t == "defRPr":
            _merge_rpr(d.setdefault("r", {}), c)


def _merge_rpr(r: dict, el) -> None:
    if el is None:
        return
    for k in ("sz", "b", "i", "u", "strike", "cap", "spc", "baseline", "lang"):
        if el.get(k) is not None:
            r[k] = el.get(k)
    for c in el:
        t = _local(c.tag)
        if t in ("solidFill", "gradFill"):
            r["fill"] = c
        elif t == "noFill":
            r["fill"] = None
        elif t in ("latin", "ea", "cs", "sym"):
            if c.get("typeface"):
                r[t] = c.get("typeface")
        elif t == "hlinkClick":
            r["link"] = True


def _merge_bodypr(d: dict, el) -> None:
    if el is None:
        return
    for k in ("lIns", "tIns", "rIns", "bIns", "anchor", "anchorCtr", "wrap", "vert", "rot", "numCol"):
        if el.get(k) is not None:
            d[k] = el.get(k)
    na = el.find(f"{A}normAutofit")
    if na is not None:
        d["fontScale"] = na.get("fontScale")
        d["lnSpcReduction"] = na.get("lnSpcReduction")
    elif el.find(f"{A}noAutofit") is not None or el.find(f"{A}spAutoFit") is not None:
        d["fontScale"] = None
        d["lnSpcReduction"] = None


def _roman(n: int) -> str:
    vals = ((1000, "m"), (900, "cm"), (500, "d"), (400, "cd"), (100, "c"), (90, "xc"), (50, "l"), (40, "xl"),
            (10, "x"), (9, "ix"), (5, "v"), (4, "iv"), (1, "i"))
    out = ""
    for v, s in vals:
        while n >= v:
            out, n = out + s, n - v
    return out


def _autonum(kind: str, n: int) -> str:
    kind = kind or "arabicPeriod"
    if kind.startswith("arabic"):
        core = str(n)
    elif kind.startswith("romanUc"):
        core = _roman(n).upper()
    elif kind.startswith("romanLc"):
        core = _roman(n)
    elif kind.startswith("alphaUc"):
        core = chr(64 + (n - 1) % 26 + 1)
    elif kind.startswith("alphaLc"):
        core = chr(96 + (n - 1) % 26 + 1)
    else:
        core = str(n)
    if kind.endswith("ParenBoth"):
        return f"({core})"
    if kind.endswith("ParenR"):
        return f"{core})"
    if kind.endswith("Plain"):
        return core
    if kind.endswith("Minus"):
        return f"- {core} -"
    return f"{core}."


_MONTHS = ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
           "November", "December")
_DAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")


def date_text(fmt: str | None, today: _dt.date | None = None) -> str:
    """A date field's text (PowerPoint's datetime1 .. datetime13, in US English as PowerPoint writes them)."""
    d = today or _dt.date.today()
    now = _dt.datetime.now()
    m, day, y = d.month, d.day, d.year
    f = {
        # the short date: PowerPoint for Mac writes the year in two digits, PowerPoint for Windows in four
        "datetime1": f"{m}/{day}/{str(y)[2:] if sys.platform == 'darwin' else y}",
        "datetime2": f"{_DAYS[d.weekday()]}, {_MONTHS[m - 1]} {day}, {y}",
        "datetime3": f"{day} {_MONTHS[m - 1]} {y}",
        "datetime4": f"{_MONTHS[m - 1]} {day}, {y}",
        "datetime5": f"{day}-{_MONTHS[m - 1][:3]}-{str(y)[2:]}",
        "datetime6": f"{_MONTHS[m - 1]} {str(y)[2:]}",
        "datetime7": f"{_MONTHS[m - 1][:3]}-{str(y)[2:]}",
        "datetime8": f"{m}/{day}/{y} {now.strftime('%I:%M %p').lstrip('0')}",
        "datetime9": f"{m}/{day}/{y} {now.strftime('%I:%M:%S %p').lstrip('0')}",
        "datetime10": now.strftime("%H:%M"),
        "datetime11": now.strftime("%H:%M:%S"),
        "datetime12": now.strftime("%I:%M %p").lstrip("0"),
        "datetime13": now.strftime("%I:%M:%S %p").lstrip("0"),
    }
    return f.get(fmt or "", f["datetime1"])


class TextChain:
    """Where a shape's text takes its style from, the strongest first: the shape's list style, then (for a
    placeholder) the layout's and master's placeholder, the master's text style, the presentation's default."""

    def __init__(self, deck: Deck, cx: Ctx, styles: list, bodies: list, font_ref=None, kind: str = "other"):
        self.deck, self.cx, self.styles, self.bodies, self.font_ref, self.kind = deck, cx, styles, bodies, font_ref, kind

    def level(self, lvl: int) -> dict:
        d: dict = {}
        for src in reversed(self.styles):
            if src is None:
                continue
            if isinstance(src, dict):
                if "r" in src:
                    d.setdefault("r", {}).update(src["r"])
                continue
            _merge_ppr(d, src.find(f"{A}lvl{lvl + 1}pPr"))
        return d

    def body(self) -> dict:
        d: dict = {}
        for b in reversed(self.bodies):
            _merge_bodypr(d, b)
        return d


def _cjk(text: str) -> bool:
    return any("　" <= ch <= "鿿" or "가" <= ch <= "힯" or "＀" <= ch <= "￯" for ch in text)


def _rtl(text: str) -> bool:
    return any("֐" <= ch <= "ࣿ" for ch in text)


def text_prim(tx_body, chain: TextChain, box, part, rot: float = 0.0) -> dict | None:
    """A text box's paragraphs and runs, sized and styled as PowerPoint shows them."""
    deck, cx = chain.deck, chain.cx
    bp = chain.body()
    k = deck.k
    scale = 1.0
    red = 0.0
    try:
        if bp.get("fontScale"):
            scale = int(bp["fontScale"]) / 100000
        if bp.get("lnSpcReduction"):
            red = int(bp["lnSpcReduction"]) / 100000
    except ValueError:
        pass

    def ins(key, dflt):
        try:
            return int(bp.get(key) or dflt) / EMU_PT * k
        except ValueError:
            return dflt / EMU_PT * k
    inset = [round(ins("lIns", 91440), 2), round(ins("tIns", 45720), 2), round(ins("rIns", 91440), 2),
             round(ins("bIns", 45720), 2)]
    lst = tx_body.find(f"{A}lstStyle")
    paras_out = []
    counters: dict[int, int] = {}
    any_text = False
    for pi, p in enumerate(tx_body.findall(f"{A}p")):
        ppr = p.find(f"{A}pPr")
        try:
            lvl = int(ppr.get("lvl") or 0) if ppr is not None else 0
        except ValueError:
            lvl = 0
        lvl = max(0, min(8, lvl))
        d = TextChain(deck, cx, chain.styles, chain.bodies).level(lvl)
        if chain.font_ref is not None:  # the shape's theme font and colour (p:style): under its own list style
            fr_color = cx.color(chain.font_ref)
            r0 = d.setdefault("r", {})
            if fr_color is not None:
                r0.pop("fill", None)
                r0["_color"] = fr_color
            fr_face = chain.font_ref.get("idx")
            if fr_face in ("major", "minor"):
                r0["latin"] = "+mj-lt" if fr_face == "major" else "+mn-lt"
        if lst is not None:
            _merge_ppr(d, lst.find(f"{A}lvl{lvl + 1}pPr"))
        _merge_ppr(d, ppr)
        base_r = dict(d.get("r") or {})
        runs = []
        first_size = None
        exact = 0.0
        for r in p:
            t = _local(r.tag)
            if t not in ("r", "fld", "br"):
                continue
            rd = dict(base_r)
            _merge_rpr(rd, r.find(f"{A}rPr"))
            if t == "br":
                text = "\n"
            else:
                tt = r.find(f"{A}t")
                text = (tt.text or "") if tt is not None else ""
                if t == "fld":
                    ft = r.get("type") or ""
                    if ft == "slidenum" and cx.number:
                        text = str(cx.number)
                    elif ft.startswith("datetime"):
                        text = date_text(ft)
            runs.append(_run(text, rd, deck, cx, scale))
            if first_size is None:
                first_size = runs[-1]["size"]
                exact = _size(rd) * scale * k  # before PowerPoint rounds it to a whole point: its lines are this far apart
        end = dict(base_r)
        _merge_rpr(end, p.find(f"{A}endParaRPr"))
        end_size = _scaled(_size(end), scale)
        if first_size is None:
            first_size = end_size * k
            exact = _size(end) * scale * k
        if any(r["text"].strip() for r in runs):
            any_text = True
        size = first_size
        out = {"runs": runs, "size": round(size, 2), "text": "".join(r["text"] for r in runs)}
        algn = d.get("algn") or "l"
        out["align"] = {"ctr": "c", "r": "r", "just": "j", "dist": "j"}.get(algn, "l")
        try:
            out["ml"] = round(int(d.get("marL") or 0) / EMU_PT * k, 2)
            out["ind"] = round(int(d.get("indent") or 0) / EMU_PT * k, 2)
        except ValueError:
            out["ml"], out["ind"] = 0, 0
        ls = d.get("lnSpc")
        if ls and ls[0] == "pts":
            out["linePt"] = round(ls[1] * k * scale, 2)
        else:
            f = (ls[1] if ls else 1.0) - red
            out["line"] = round(max(0.5, f) * SINGLE * (exact / size if size else 1.0), 3)
        for key in ("spcBef", "spcAft"):
            v = d.get(key)
            if not v:
                continue
            # a space in points stays as it is when autofit shrinks the text (only sizes and line spacing shrink)
            pts = v[1] * k if v[0] == "pts" else v[1] * size * SINGLE
            if key == "spcBef" and pi == 0:
                continue  # PowerPoint leaves no space before a box's first paragraph
            out["before" if key == "spcBef" else "after"] = round(pts, 2)
        bu = d.get("bu")
        has_text = bool(out["text"].strip())
        if bu and bu[0] in ("buChar", "buAutoNum") and has_text:
            bfont = d.get("buFont")
            if bu[0] == "buChar":
                ch = _bullet_char(bu[1] or "•", bfont)
                counters.pop(lvl, None)
            else:
                try:
                    start = int(bu[3] or 1)
                except ValueError:
                    start = 1
                counters[lvl] = counters.get(lvl, start - 1) + 1
                for deeper in [x for x in counters if x > lvl]:
                    counters.pop(deeper)
                ch = _autonum(bu[2], counters[lvl])
            bcol = css_color(cx.color(d["buClr"])) if d.get("buClr") is not None else None
            bsz = size
            sz = d.get("buSz")
            try:
                if sz and sz[0] == "pct":
                    bsz = size * int(sz[1]) / 100000
                elif sz and sz[0] == "pts":
                    bsz = int(sz[1]) / 100 * k * scale
            except (TypeError, ValueError):
                pass
            b = {"bullet": ch, "bsize": round(bsz, 2)}
            if bcol:
                b["bcolor"] = bcol
            if bfont and not bfont.strip().lower().startswith(_SYMBOL_FONTS) and bu[0] == "buChar":
                b["bcss"] = F.css(deck.face(bfont, cx.theme) or bfont)
            out.update(b)
        elif not has_text:
            counters.pop(lvl, None)
        paras_out.append(out)
    if not any_text:
        return None
    x, y, w, h = box
    anchor = bp.get("anchor") or "t"
    pr = {"type": "text", **_frac(deck, (x, y, w, h)),
          "valign": {"ctr": "m", "b": "b"}.get(anchor, "t"), "inset": inset, "paras": paras_out, "ov": 1}
    if bp.get("wrap") == "none":
        pr["nowrap"] = 1
    if bp.get("anchorCtr") in ("1", "true"):
        pr["hcenter"] = 1
    if rot:
        pr["rot"] = round(rot, 2)
    if bp.get("vert") in ("vert", "eaVert", "wordArtVert"):
        pr["vert"] = 1
    elif bp.get("vert") == "vert270":
        pr["vert"] = -1
    return pr


def _size(rd: dict) -> float:
    try:
        return int(rd.get("sz") or 1800) / 100
    except ValueError:
        return 18.0


def _scaled(pt: float, scale: float) -> float:
    """A size shrunk by a text box's autofit (a:normAutofit fontScale): PowerPoint sets the whole point nearest to
    it (20 pt at 77.5% is drawn at 16 pt, not 15.5)."""
    return pt if scale == 1.0 else max(1.0, math.floor(pt * scale + 0.5))


def _run(text: str, rd: dict, deck: Deck, cx: Ctx, scale: float) -> dict:
    size = _scaled(_size(rd), scale) * deck.k
    face = None
    if text and _cjk(text) and rd.get("ea"):
        face = rd.get("ea")
    elif text and _rtl(text) and rd.get("cs"):
        face = rd.get("cs")
    face = deck.face(face or rd.get("latin") or "+mn-lt", cx.theme) or "Calibri"
    deck.fonts_used.add(face)
    col = None
    if "fill" in rd:
        col = cx.color(rd["fill"]) if rd["fill"] is not None else ("FFFFFF", 0.0)
    if col is None and rd.get("_color"):
        col = rd["_color"]
    if rd.get("link"):
        hl = cx.scheme("hlink")
        if hl and "fill" not in rd:
            col = (hl, 1.0)
    if col is None:
        tx = cx.scheme("tx1") or "000000"
        col = (tx, 1.0)
    out = {"text": text, "size": round(size, 2), "css": F.css(face), "font": face, "color": css_color(col)}
    if rd.get("b") in ("1", "true"):
        out["bold"] = True
    if rd.get("i") in ("1", "true"):
        out["italic"] = True
    if (rd.get("u") and rd.get("u") != "none") or rd.get("link"):
        out["u"] = True
    if rd.get("strike") and rd.get("strike") != "noStrike":
        out["strike"] = True
    if rd.get("cap") == "all":
        out["caps"] = "all"
    elif rd.get("cap") == "small":
        out["caps"] = "small"
    try:
        if rd.get("spc"):
            out["spc"] = round(int(rd["spc"]) / 100 * deck.k * scale, 2)
        if rd.get("baseline") and int(rd["baseline"]) != 0:
            out["base"] = int(rd["baseline"]) / 1000
    except ValueError:
        pass
    return out


def shadow_of(sp_pr, cx: Ctx) -> dict | None:
    """A shape's drop shadow (a:effectLst/a:outerShdw) as {dx, dy, blur, color}, in points on a 960 pt wide slide;
    None when it has none. {} when the shape says it has no effects (an empty a:effectLst)."""
    if sp_pr is None:
        return None
    lst = sp_pr.find(f"{A}effectLst")
    if lst is None:
        return None
    sh = lst.find(f"{A}outerShdw")
    if sh is None:
        return {}
    try:
        dist = int(sh.get("dist") or 0) / EMU_PT
        blur = int(sh.get("blurRad") or 0) / EMU_PT
        ang = math.radians(int(sh.get("dir") or 0) / 60000)
    except ValueError:
        return {}
    col = cx.color(sh) or ("000000", 1.0)
    k = cx.deck.k
    return {"dx": round(dist * math.cos(ang) * k, 2), "dy": round(dist * math.sin(ang) * k, 2),
            "blur": round(blur * k, 2), "color": css_color(col)}


# ---------------------------------------------------------------- shapes
GEOM_PATHS = {  # preset shapes as polygons in the unit square (the rest are drawn as their box)
    "triangle": [(0.5, 0), (1, 1), (0, 1)],
    "rtTriangle": [(0, 0), (1, 1), (0, 1)],
    "diamond": [(0.5, 0), (1, 0.5), (0.5, 1), (0, 0.5)],
    "parallelogram": [(0.25, 0), (1, 0), (0.75, 1), (0, 1)],
    "trapezoid": [(0.25, 0), (0.75, 0), (1, 1), (0, 1)],
    "homePlate": [(0, 0), (0.8, 0), (1, 0.5), (0.8, 1), (0, 1)],
    "chevron": [(0, 0), (0.8, 0), (1, 0.5), (0.8, 1), (0, 1), (0.2, 0.5)],
    "pentagon": [(0.5, 0), (1, 0.38), (0.81, 1), (0.19, 1), (0, 0.38)],
    "hexagon": [(0.25, 0), (0.75, 0), (1, 0.5), (0.75, 1), (0.25, 1), (0, 0.5)],
    "rightArrow": [(0, 0.25), (0.7, 0.25), (0.7, 0), (1, 0.5), (0.7, 1), (0.7, 0.75), (0, 0.75)],
    "leftArrow": [(1, 0.25), (0.3, 0.25), (0.3, 0), (0, 0.5), (0.3, 1), (0.3, 0.75), (1, 0.75)],
    "flowChartOffpageConnector": [(0, 0), (1, 0), (1, 0.8), (0.5, 1), (0, 0.8)],
    "snip1Rect": [(0, 0), (0.83, 0), (1, 0.17), (1, 1), (0, 1)],
}
LINES = ("line", "straightConnector1", "bentConnector2", "bentConnector3", "curvedConnector3")
NOT_A_BOX = ("arc", "blockArc", "chord", "pie", "donut", "noSmoking", "leftBracket", "rightBracket", "leftBrace",
             "rightBrace", "bracketPair", "bracePair", "curvedRightArrow", "curvedLeftArrow")


class Transform:
    """A group's child coordinates to the slide's (EMU)."""

    def __init__(self, parent=None, grp=None):
        self.parent = parent
        self.a = (0, 0, 1.0, 1.0, 0, 0)  # (offx, offy, sx, sy, choffx, choffy)
        if grp is not None:
            xf = grp.find(f"{A}xfrm")
            if xf is not None:
                off, ext, cho, che = (xf.find(f"{A}{t}") for t in ("off", "ext", "chOff", "chExt"))
                try:
                    ox, oy = int(off.get("x")), int(off.get("y"))
                    cx, cy = int(ext.get("cx")), int(ext.get("cy"))
                    chx, chy = int(cho.get("x")), int(cho.get("y"))
                    ccx, ccy = int(che.get("cx")) or cx, int(che.get("cy")) or cy
                    self.a = (ox, oy, cx / ccx if ccx else 1.0, cy / ccy if ccy else 1.0, chx, chy)
                except (AttributeError, TypeError, ValueError):
                    pass

    def box(self, x, y, w, h):
        ox, oy, sx, sy, chx, chy = self.a
        x, y, w, h = ox + (x - chx) * sx, oy + (y - chy) * sy, w * sx, h * sy
        return self.parent.box(x, y, w, h) if self.parent else (x, y, w, h)


def _frac(deck: Deck, box) -> dict:
    x, y, w, h = box
    return {"x": round(x / deck.sw, 5), "y": round(y / deck.sh, 5), "w": round(w / deck.sw, 5), "h": round(h / deck.sh, 5)}


def _poly_d(deck: Deck, pts_abs, closed: bool) -> str:
    """An SVG path in the page's 960 x 540 drawing box."""
    parts = []
    for i, (x, y) in enumerate(pts_abs):
        parts.append(("M" if i == 0 else "L") + f"{x / deck.sw * 960:.2f},{y / deck.sh * 540:.2f}")
    return " ".join(parts) + (" Z" if closed else "")


def _rotate(pts, cx0, cy0, rot):
    if not rot:
        return pts
    a = math.radians(rot)
    ca, sa = math.cos(a), math.sin(a)
    return [(cx0 + (x - cx0) * ca - (y - cy0) * sa, cy0 + (x - cx0) * sa + (y - cy0) * ca) for x, y in pts]


def _cust_path(deck: Deck, geom, box, rot, flip_h, flip_v) -> list[tuple[str, bool]]:
    """A freeform's paths as SVG path data (curves kept as curves), each with whether it is filled."""
    x0, y0, w, h = box
    out = []
    for path in geom.iter(f"{A}path"):
        try:
            pw = int(path.get("w") or 0) or w or 1
            ph = int(path.get("h") or 0) or h or 1
        except ValueError:
            pw, ph = w or 1, h or 1
        filled = path.get("fill") != "none"

        def pt(e):
            px, py = int(e.get("x") or 0), int(e.get("y") or 0)
            fx, fy = px / pw, py / ph
            if flip_h:
                fx = 1 - fx
            if flip_v:
                fy = 1 - fy
            ax, ay = x0 + fx * w, y0 + fy * h
            (ax, ay), = _rotate([(ax, ay)], x0 + w / 2, y0 + h / 2, rot)
            return f"{ax / deck.sw * 960:.2f},{ay / deck.sh * 540:.2f}"
        d = []
        try:
            for c in path:
                t = _local(c.tag)
                pts = c.findall(f"{A}pt")
                if t == "moveTo" and pts:
                    d.append("M" + pt(pts[0]))
                elif t == "lnTo" and pts:
                    d.append("L" + pt(pts[0]))
                elif t == "cubicBezTo" and len(pts) == 3:
                    d.append("C" + " ".join(pt(p) for p in pts))
                elif t == "quadBezTo" and len(pts) == 2:
                    d.append("Q" + " ".join(pt(p) for p in pts))
                elif t == "close":
                    d.append("Z")
        except (TypeError, ValueError):
            continue
        if d:
            out.append((" ".join(d), filled))
    return out


class Renderer:
    def __init__(self, deck: Deck, number: int):
        self.deck = deck
        self.number = number
        self.out: list[dict] = []

    # one shape tree (a master's, a layout's or a slide's)
    def tree(self, sp_tree, cx: Ctx, part, chain_for, skip_placeholders: bool, tr: Transform | None = None,
             group_fill=None):
        for el in sp_tree:
            t = _local(el.tag)
            if t == "AlternateContent":
                alt = el.find(f"{MC}Fallback")
                if alt is None:
                    alt = el.find(f"{MC}Choice")
                if alt is not None:
                    self.tree(alt, cx, part, chain_for, skip_placeholders, tr, group_fill)
                continue
            ph = _ph(el) if t in ("sp", "pic", "graphicFrame", "cxnSp") else None
            if ph is not None and skip_placeholders:
                continue
            try:
                if t == "sp" or t == "cxnSp":
                    self.shape(el, cx, part, chain_for, ph, tr, group_fill)
                elif t == "pic":
                    self.picture(el, cx, part, chain_for, ph, tr)
                elif t == "grpSp":
                    gpr = el.find(f"{P}grpSpPr")
                    gf = fill_of(gpr, cx, part=part) if gpr is not None else None
                    self.tree(el, cx, part, chain_for, skip_placeholders, Transform(tr, gpr), gf or group_fill)
                elif t == "graphicFrame":
                    self.frame(el, cx, part, chain_for, ph, tr)
            except Exception:  # one odd shape never costs the slide
                continue

    def _geom(self, el, sp_pr, ph, chain_for, tr):
        xf = _xfrm(sp_pr.find(f"{A}xfrm")) if sp_pr is not None else None
        if xf is None and ph is not None:
            for inh in chain_for(ph)["elements"]:
                ipr = inh.find(f"{P}spPr")
                if ipr is None:
                    ipr = inh.find(f"{P}xfrm")
                    xf = _xfrm(ipr)
                else:
                    xf = _xfrm(ipr.find(f"{A}xfrm"))
                if xf is not None:
                    break
        if xf is None:
            return None
        x, y, w, h, rot, fh, fv = xf
        if tr is not None:
            x, y, w, h = tr.box(x, y, w, h)
        return [x, y, w, h, rot, fh, fv]

    def shape(self, el, cx: Ctx, part, chain_for, ph, tr, group_fill):
        deck = self.deck
        sp_pr = el.find(f"{P}spPr")
        style = el.find(f"{P}style")
        g = self._geom(el, sp_pr, ph, chain_for, tr)
        if g is None:
            return
        x, y, w, h, rot, fh, fv = g
        inh = chain_for(ph) if ph is not None else {"elements": []}
        inh_fill = inh_line = None
        for ie in inh["elements"]:  # a placeholder's fill and outline come from the layout's or master's
            ipr = ie.find(f"{P}spPr")
            if inh_fill is None:
                f = fill_of(ipr, cx, part=part) if ipr is not None else None
                if f is not None:
                    inh_fill = f
            if inh_line is None and ipr is not None and ipr.find(f"{A}ln") is not None:
                inh_line = line_of(ipr, ie.find(f"{P}style"), cx)
        fill = shape_fill(sp_pr, style, cx, part, inh_fill)
        if fill.get("group"):
            fill = group_fill or {}
        ln = line_of(sp_pr, style, cx, inh_line)
        shadow = shadow_of(sp_pr, cx)
        for ie in inh["elements"]:  # a placeholder's shadow is its layout's or master's too
            if shadow is None:
                shadow = shadow_of(ie.find(f"{P}spPr"), cx)
        first = len(self.out)
        geom = sp_pr.find(f"{A}prstGeom") if sp_pr is not None else None
        cust = sp_pr.find(f"{A}custGeom") if sp_pr is not None else None
        prst = geom.get("prst") if geom is not None else ("cust" if cust is not None else "rect")
        k = deck.k
        if prst in LINES or (_local(el.tag) == "cxnSp" and prst not in GEOM_PATHS):
            if ln.get("color"):
                x1, y1, x2, y2 = x, y, x + w, y + h
                if fh:
                    x1, x2 = x2, x1
                if fv:
                    y1, y2 = y2, y1
                (x1, y1), (x2, y2) = _rotate([(x1, y1), (x2, y2)], x + w / 2, y + h / 2, rot)
                self.out.append({"type": "line", "x1": x1 / deck.sw, "y1": y1 / deck.sh, "x2": x2 / deck.sw,
                                 "y2": y2 / deck.sh, "color": ln["color"], "lw": round(ln.get("w", 0.75) * k, 2),
                                 "dash": bool(ln.get("dash")), "role": "art"})
        elif prst == "cust" and cust is not None:
            for d, filled in _cust_path(deck, cust, (x, y, w, h), rot, fh, fv):
                pr = {"type": "path", "d": d, "fill": fill.get("fill") if filled else None, "role": "art"}
                if fill.get("grad") and filled:
                    pr["fill"] = fill["grad"]["stops"][0].split(" ")[0]
                if ln.get("color"):
                    pr["line"], pr["lw"] = ln["color"], round(ln.get("w", 0.75) * k, 2)
                if pr.get("fill") or pr.get("line"):
                    self.out.append(pr)
        elif prst in GEOM_PATHS:
            pts = [(x + (1 - px if fh else px) * w, y + (1 - py if fv else py) * h) for px, py in GEOM_PATHS[prst]]
            pts = _rotate(pts, x + w / 2, y + h / 2, rot)
            pr = {"type": "path", "d": _poly_d(deck, pts, True), "fill": fill.get("fill"), "role": "art"}
            if ln.get("color"):
                pr["line"], pr["lw"] = ln["color"], round(ln.get("w", 0.75) * k, 2)
            if pr.get("fill") or pr.get("line"):
                self.out.append(pr)
        elif prst not in NOT_A_BOX and (fill or ln.get("color")):
            pr = {"type": "oval" if prst == "ellipse" else "rect", **_frac(deck, (x, y, w, h)), "role": "art"}
            if fill.get("fill"):
                pr["fill"] = fill["fill"]
            if fill.get("grad"):
                pr["grad"] = fill["grad"]
            if fill.get("img"):
                pr["img"] = fill["img"]
                if fill.get("tile"):
                    pr["tile"] = 1
                    pr.update({k2: fill[k2] for k2 in ("tsize", "talign") if fill.get(k2)})
            if fill.get("alpha") is not None:
                pr["alpha"] = fill["alpha"]
            if ln.get("color"):
                pr["line"], pr["lw"] = ln["color"], round(ln.get("w", 0.75) * k, 2)
                if ln.get("dash"):
                    pr["dash"] = 1
            if prst in ("roundRect", "round2SameRect", "round1Rect"):
                adj = 16667
                gd = geom.find(f"{A}avLst/{A}gd") if geom is not None else None
                if gd is not None:
                    m = re.search(r"val\s+(\d+)", gd.get("fmla") or "")
                    adj = int(m.group(1)) if m else adj
                pr["rpt"] = round(min(w, h) * adj / 100000 / EMU_PT * k, 2)
            if rot:
                pr["rot"] = round(rot, 2)
            if pr.get("fill") or pr.get("grad") or pr.get("img") or pr.get("line"):
                self.out.append(pr)
        tx = el.find(f"{P}txBody")
        if tx is not None:
            chain = chain_for(ph) if ph is not None else chain_for(None)
            font_ref = style.find(f"{A}fontRef") if style is not None else None
            tc = TextChain(deck, cx, chain["styles"], [tx.find(f"{A}bodyPr")] + chain["bodies"], font_ref)
            tp = text_prim(tx, tc, (x, y, w, h), part, rot)
            if tp is not None:
                if ph is not None:
                    tp["role"] = _ph_type(ph)
                self.out.append(tp)
        if shadow:  # cast by the shape; by its text when the shape itself is not drawn (no fill, no outline)
            drawn = self.out[first:]
            body = [d for d in drawn if d.get("type") != "text"]
            for d in (body or drawn):
                if d.get("type") != "line":
                    d["shadow"] = shadow

    def picture(self, el, cx: Ctx, part, chain_for, ph, tr):
        deck = self.deck
        sp_pr = el.find(f"{P}spPr")
        g = self._geom(el, sp_pr, ph, chain_for, tr)
        if g is None:
            return
        x, y, w, h, rot, fh, fv = g
        bf = el.find(f"{P}blipFill")
        blip = bf.find(f"{A}blip") if bf is not None else None
        rid = blip.get(f"{R}embed") if blip is not None else None
        nv = el.find(f"{P}nvPicPr/{P}cNvPr")
        name = (nv.get("name") if nv is not None else "") or ""
        m = re.fullmatch(r"Figure (\d+)", name)
        pr = {"type": "pic", **_frac(deck, (x, y, w, h)), "role": "art"}
        # the answer's own figure: a picture this app named "Figure n" on a slide (its description is its alternative
        # text: the caption); a template's own artwork on a layout or a master is never taken for one
        on_slide = "/slides/slide" in str(getattr(part, "partname", ""))
        if m and nv is not None and (on_slide or (nv.get("descr") or "").startswith("rb-figure")):
            pr["figure"] = int(m.group(1))  # the page draws the answer's own figure here
            pr["role"] = "figure"
        else:
            url = None
            if rid:
                url = _blip_url(blip, part.related_part, cx)
            if not url:
                return
            pr["src"] = url
        src = bf.find(f"{A}srcRect") if bf is not None else None
        if src is not None:
            try:
                crop = [int(src.get(k) or 0) / 100000 for k in ("l", "t", "r", "b")]
                if any(crop):
                    pr["crop"] = [round(c, 5) for c in crop]
            except ValueError:
                pass
        if blip is not None:
            a = blip.find(f"{A}alphaModFix")
            if a is not None:
                try:
                    pr["alpha"] = int(a.get("amt") or 100000) / 100000
                except ValueError:
                    pass
        if rot:
            pr["rot"] = round(rot, 2)
        if fh:
            pr["flipH"] = 1
        if fv:
            pr["flipV"] = 1
        ln = line_of(sp_pr, el.find(f"{P}style"), cx)
        if ln.get("color"):
            pr["line"], pr["lw"] = ln["color"], round(ln.get("w", 0.75) * deck.k, 2)
        geom = sp_pr.find(f"{A}prstGeom") if sp_pr is not None else None
        if geom is not None and geom.get("prst") == "ellipse":
            pr["oval"] = 1
        shadow = shadow_of(sp_pr, cx)
        if shadow:
            pr["shadow"] = shadow
        self.out.append(pr)

    def frame(self, el, cx: Ctx, part, chain_for, ph, tr):
        """A table (each cell's fill, borders and text); charts and diagrams are not drawn."""
        deck = self.deck
        xf = _xfrm(el.find(f"{P}xfrm"))
        if xf is None:
            return
        x, y, w, h = xf[:4]
        if tr is not None:
            x, y, w, h = tr.box(x, y, w, h)
        tbl = el.find(f".//{A}tbl")
        if tbl is None:
            return
        cols = []
        for gc in tbl.findall(f"{A}tblGrid/{A}gridCol"):
            try:
                cols.append(int(gc.get("w") or 0))
            except ValueError:
                cols.append(0)
        sx = w / sum(cols) if sum(cols) else 1.0
        rows = tbl.findall(f"{A}tr")
        cy = y
        k = deck.k
        for tr_el in rows:
            try:
                rh = int(tr_el.get("h") or 0)
            except ValueError:
                rh = 0
            cx0 = x
            for ci, tc in enumerate(tr_el.findall(f"{A}tc")):
                cw = int(cols[ci] * sx) if ci < len(cols) else 0
                try:
                    span = int(tc.get("gridSpan") or 1)
                    for extra in range(1, span):
                        if ci + extra < len(cols):
                            cw += int(cols[ci + extra] * sx)
                except ValueError:
                    pass
                if tc.get("hMerge") in ("1", "true") or tc.get("vMerge") in ("1", "true"):
                    cx0 += cw
                    continue
                tcpr = tc.find(f"{A}tcPr")
                f = fill_of(tcpr, cx, part=part) if tcpr is not None else None
                if f and f.get("fill"):
                    self.out.append({"type": "rect", **_frac(deck, (cx0, cy, cw, rh)), "fill": f["fill"], "role": "art"})
                if tcpr is not None:
                    for side in ("lnB", "lnT", "lnL", "lnR"):
                        lne = tcpr.find(f"{A}{side}")
                        if lne is None:
                            continue
                        lo = _ln(lne, cx, None)
                        if lo.get("none") or not lo.get("color"):
                            continue
                        x1, y1, x2, y2 = {"lnB": (cx0, cy + rh, cx0 + cw, cy + rh), "lnT": (cx0, cy, cx0 + cw, cy),
                                          "lnL": (cx0, cy, cx0, cy + rh), "lnR": (cx0 + cw, cy, cx0 + cw, cy + rh)}[side]
                        self.out.append({"type": "line", "x1": x1 / deck.sw, "y1": y1 / deck.sh, "x2": x2 / deck.sw,
                                         "y2": y2 / deck.sh, "color": lo["color"], "lw": round(lo.get("w", 0.75) * k, 2),
                                         "role": "art"})
                tx = tc.find(f"{A}txBody")
                if tx is not None:
                    body = {}
                    if tcpr is not None:
                        for key, attr in (("lIns", "marL"), ("rIns", "marR"), ("tIns", "marT"), ("bIns", "marB")):
                            if tcpr.get(attr) is not None:
                                body[key] = tcpr.get(attr)
                        if tcpr.get("anchor"):
                            body["anchor"] = tcpr.get("anchor")
                    bp = tx.find(f"{A}bodyPr")
                    from lxml import etree
                    fake = etree.Element(f"{A}bodyPr", {k2: v for k2, v in body.items()})
                    chain = chain_for(None)
                    tp = text_prim(tx, TextChain(deck, cx, chain["styles"], [fake, bp]), (cx0, cy, cw, rh), part)
                    if tp is not None:
                        self.out.append(tp)
                cx0 += cw
            cy += rh


def _bg(part_el, cx: Ctx, part):
    bg = part_el.find(f"{P}cSld/{P}bg")
    if bg is None:
        return None
    pr = bg.find(f"{P}bgPr")
    if pr is not None:
        return fill_of(pr, cx, part=part) or {}
    ref = bg.find(f"{P}bgRef")
    if ref is not None:
        try:
            idx = int(ref.get("idx") or 0)
        except ValueError:
            idx = 0
        entry = _style_entry(cx.theme["bgfills"] if idx >= 1000 else cx.theme["fills"], idx)
        return (fill_of(entry, cx, ph=cx.color(ref), part=cx.theme.get("part") or part) or {}) if entry is not None else {}
    return None


def _chain(deck: Deck, master, layout, slide_el=None):
    """chain_for(ph) for shapes of a slide (or of a layout when slide_el is None): the elements a placeholder
    inherits from, its text styles strongest first, and its body properties."""
    m_el, l_el = master.element, layout.element if layout is not None else None
    tx = m_el.find(f"{P}txStyles")

    def chain_for(ph):
        if ph is None:
            return {"elements": [], "styles": [deck.default_style, tx.find(f"{P}otherStyle") if tx is not None else None],
                    "bodies": []}
        t = _ph_type(ph)
        elems = []
        lay = _match_ph(l_el, ph) if (l_el is not None and slide_el is not None) else None
        if lay is not None:
            elems.append(lay)
        lay_ph = _ph(lay) if lay is not None else None
        mas = _match_ph(m_el, lay_ph if lay_ph is not None else ph, master_level=True)
        if mas is not None:
            elems.append(mas)
        styles = []
        bodies = []
        for e in elems:
            txb = e.find(f"{P}txBody")
            styles.append(txb.find(f"{A}lstStyle") if txb is not None else None)
            bodies.append(txb.find(f"{A}bodyPr") if txb is not None else None)
        if tx is not None:
            which = "titleStyle" if t in TITLES else ("otherStyle" if t in HF else "bodyStyle")
            styles.append(tx.find(f"{P}{which}"))
        styles.append(deck.default_style)
        return {"elements": elems, "styles": styles, "bodies": bodies}
    return chain_for


def _ctx_for(deck: Deck, master, layout, slide, number: int, part) -> Ctx:
    cm = _clrmap(master.element.find(f"{P}clrMap")) or {"bg1": "lt1", "tx1": "dk1", "bg2": "lt2", "tx2": "dk2"}
    for p in (layout, slide):
        if p is None:
            continue
        ov = p.element.find(f"{P}clrMapOvr/{A}overrideClrMapping")
        if ov is not None:
            cm = _clrmap(ov)
    return Ctx(deck, master, cm, number, part)


def background(deck: Deck, master, layout, slide, cx: Ctx) -> dict:
    for p in (slide, layout, master):
        if p is None:
            continue
        cx2 = Ctx(deck, master, cx.clrmap, cx.number, p.part)
        f = _bg(p.element, cx2, p.part)
        if f is not None:
            return f
    return {"fill": "#" + (cx.scheme("bg1") or "FFFFFF")}


def _bg_prim(f: dict) -> dict:
    pr = {"type": "rect", "x": 0, "y": 0, "w": 1, "h": 1, "fill": f.get("fill") or ("#FFFFFF" if not f.get("grad") else None),
          "role": "bg"}
    if f.get("grad"):
        pr["grad"] = f["grad"]
        pr["fill"] = f.get("fill")
    if f.get("img"):
        pr["img"] = f["img"]
        pr["fill"] = pr.get("fill") or "#FFFFFF"
        if f.get("tile"):
            pr["tile"] = 1
            pr.update({k2: f[k2] for k2 in ("tsize", "talign") if f.get(k2)})
    return pr


def render_slide(prs, slide, number: int | None = None, deck: Deck | None = None) -> list[dict]:
    """The slide's primitives: background, the master's and layout's artwork, then the slide's own shapes."""
    deck = deck or Deck(prs)
    layout = slide.slide_layout
    master = layout.slide_master
    if number is None:
        number = list(prs.slides).index(slide) + deck.first_number
    cx = _ctx_for(deck, master, layout, slide, number, slide.part)
    r = Renderer(deck, number)
    r.out.append(_bg_prim(background(deck, master, layout, slide, cx)))
    show_master = slide.element.get("showMasterSp") not in ("0", "false")
    show_master_on_layout = layout.element.get("showMasterSp") not in ("0", "false")
    nochain = _chain(deck, master, None)
    if show_master and show_master_on_layout:
        r.tree(master.element.find(f"{P}cSld/{P}spTree"), Ctx(deck, master, cx.clrmap, number, master.part),
               master.part, nochain, True)
    if show_master:
        r.tree(layout.element.find(f"{P}cSld/{P}spTree"), Ctx(deck, master, cx.clrmap, number, layout.part),
               layout.part, nochain, True)
    r.tree(slide.element.find(f"{P}cSld/{P}spTree"), cx, slide.part, _chain(deck, master, layout, slide.element), False)
    return r.out


def render_layout(prs, layout, deck: Deck | None = None) -> list[dict]:
    """A layout as an empty slide made from it shows it: its background and artwork (placeholders are not drawn)."""
    deck = deck or Deck(prs)
    master = layout.slide_master
    cx = _ctx_for(deck, master, layout, None, 0, layout.part)
    r = Renderer(deck, 0)
    r.out.append(_bg_prim(background(deck, master, layout, None, cx)))
    if layout.element.get("showMasterSp") not in ("0", "false"):
        r.tree(master.element.find(f"{P}cSld/{P}spTree"), Ctx(deck, master, cx.clrmap, 0, master.part), master.part,
               _chain(deck, master, None), True)
    r.tree(layout.element.find(f"{P}cSld/{P}spTree"), cx, layout.part, _chain(deck, master, None), True)
    return r.out


def _gap(v, size: float) -> float:
    """Space before or after a paragraph in points (a percentage is of a line)."""
    if not v:
        return 0.0
    return v[1] if v[0] == "pts" else v[1] * size * SINGLE


def text_style(prs, layout, ph_el, lvl: int = 0, deck: Deck | None = None) -> dict:
    """{size (pt, on the slide), font, bold, color} a slide placeholder that inherits from ph_el's layout
    placeholder has at level lvl."""
    deck = deck or Deck(prs)
    master = layout.slide_master
    cx = _ctx_for(deck, master, layout, None, 0, layout.part)
    m_el = master.element
    tx = m_el.find(f"{P}txStyles")
    ph = _ph(ph_el)
    styles = []
    if ph is not None:
        txb = ph_el.find(f"{P}txBody")
        styles.append(txb.find(f"{A}lstStyle") if txb is not None else None)
        mas = _match_ph(m_el, ph, master_level=True)
        if mas is not None:
            txb = mas.find(f"{P}txBody")
            styles.append(txb.find(f"{A}lstStyle") if txb is not None else None)
        t = _ph_type(ph)
        if tx is not None:
            styles.append(tx.find(f"{P}{'titleStyle' if t in TITLES else ('otherStyle' if t in HF else 'bodyStyle')}"))
    styles.append(deck.default_style)
    d = TextChain(deck, cx, styles, []).level(lvl)
    rd = d.get("r") or {}
    face = deck.face(rd.get("latin") or "+mn-lt", cx.theme) or "Calibri"
    col = cx.color(rd["fill"]) if rd.get("fill") is not None else None
    ls = d.get("lnSpc")
    return {"size": _size(rd), "font": face, "bold": rd.get("b") in ("1", "true"),
            "color": css_color(col) if col else None,
            "line": (ls[1] if ls and ls[0] == "pct" else 1.0),
            "after": _gap(d.get("spcAft"), _size(rd)), "before": _gap(d.get("spcBef"), _size(rd)),
            "marL": int(d.get("marL") or 0) / EMU_PT, "bullet": bool(d.get("bu") and d["bu"][0] != "buNone")}
