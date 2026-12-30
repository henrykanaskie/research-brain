"""A deck as PDF, and handouts (POST /api/slides/pdf): the same drawing primitives the preview and the .pptx are made
from (app/slides_design.py, app/slides_ooxml.py), drawn into a PDF with reportlab.

Why here and not the browser's print: the Mac window (pywebview) and the Windows window (WebView2) have no print
dialog the page can rely on, a printed page depends on each browser's margins and scaling, and its fonts are whatever
that browser embeds. Drawn here, every computer makes the same file: one page per slide at the slide's own shape
(960 pt wide, as the preview's 960 units), words as words in the bundled fonts (static/slidefonts, embedded as
subsets, so they copy and search), shapes as vectors, equations set as vectors from the same LaTeX tree the .pptx
uses (app/slides_math.py), and figures as vectors when the page sends their SVG (drawn by app/figpdf.py's drawer,
a picture when that can't draw one).

    deck_pdf(view, figures)                 -> (bytes, notes)   one slide per page, backup slides after the closing
                                               slide as the plan has them (their divider, then B1, B2, ...)
    handout_pdf(view, figures, per, ...)    -> (bytes, notes)   1, 2, 3 (with note lines), 4 or 6 slides per page,
                                               slide numbers, speaker notes when asked, A4 or Letter, a header with
                                               the deck's title and the date, page numbers

view is what app/slides.py preview() returns (theme, planned, prims). figures is {"1": {"svg": text, "png": data
URL, "bg": colour}}: each figure of the answer as the page shows it on the slides.
"""
from __future__ import annotations

import base64
import datetime
import io
import math
import re
import threading
from functools import lru_cache

from . import applog
from . import slides_fonts as Fo
from . import slides_math as Mx

SLIDE_W = 960.0  # a slide is 960 pt wide (13.333 in); its height follows its shape
PAPER = {"a4": (595.276, 841.89), "letter": (612.0, 792.0)}
PER_PAGE = (1, 2, 3, 4, 6)
LETTER_COUNTRIES = {"US", "CA", "MX", "PH", "CL", "CO", "VE", "GT", "CR", "PA", "DO", "PR"}
_lock = threading.RLock()
_registered: dict = {}   # (family lower, bold, italic) -> (reportlab font name, whether it is the font asked for)
_pil: dict = {}          # reportlab font name -> Pillow font at 1000 px (glyph heights, line metrics)
_sources: dict = {}      # reportlab font name -> the file (or bytes) it was read from


# ---------------------------------------------------------------- fonts
def _register(name: str, src) -> str | None:
    """A TrueType file (a path, or bytes) as a reportlab font called name; None when reportlab can't embed it."""
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    with _lock:
        if name in _sources:
            return name
        try:
            if isinstance(src, tuple):  # (path, index in a collection)
                font = TTFont(name, src[0], subfontIndex=int(src[1] or 0))
            else:
                font = TTFont(name, io.BytesIO(src) if isinstance(src, bytes) else str(src))
            pdfmetrics.registerFont(font)
        except Exception:  # noqa: BLE001 (an OpenType font with PostScript outlines, a broken file)
            return None
        _sources[name] = src
        return name


def _bundled(fam: str, bold: bool, italic: bool) -> str | None:
    p = Fo.bundled_file(fam, bold, italic)
    return _register("RBS-" + p.stem, p) if p is not None else None


def _family(css_or_name: str) -> str:
    """The first family of a CSS font stack (or the name itself)."""
    first = (css_or_name or "").split(",")[0]
    return first.strip().strip("'\"").strip()


class Fonts:
    """The faces of one PDF: each family, weight and style as a reportlab font, and which had to be replaced."""

    def __init__(self, faces: list | None = None):
        self.replaced: dict[str, str] = {}
        self.embedded = {}
        for f in faces or []:  # a template's own embedded fonts (app/slides_ooxml.py keeps their bytes)
            try:
                key = (str(f["family"]).lower(), int(f.get("weight") or 400) >= 600, f.get("style") == "italic")
                self.embedded[key] = str(f["url"]).rsplit("/", 1)[-1]
            except Exception:  # noqa: BLE001
                continue

    def face(self, family: str, bold: bool = False, italic: bool = False) -> str:
        fam = _family(family) or Fo.SANS_FONT
        key = (fam.lower(), bool(bold), bool(italic))
        with _lock:
            hit = _registered.get(key)
        if hit is None or (key in self.embedded and not hit[1]):
            hit = self._find(fam, bool(bold), bool(italic))
            with _lock:
                _registered[key] = hit
        if not hit[1]:
            self.replaced[fam] = hit[2]
        return hit[0]

    def _find(self, fam: str, bold: bool, italic: bool) -> tuple:
        if Fo.bundled_name(fam):
            name = _bundled(fam, bold, italic)
            if name:
                return name, True, fam
        key = (fam.lower(), bold, italic)
        if key in self.embedded:
            try:
                from . import slides_ooxml as X
                hit = X.asset(self.embedded[key])
                name = _register(f"RBT-{self.embedded[key]}", hit[1]) if hit else None
                if name:
                    return name, True, fam
            except Exception:  # noqa: BLE001
                pass
        try:  # the font installed on this computer, when it is one a PDF can hold (TrueType outlines)
            Fo.installed()
            faces = Fo._files.get(fam.lower()) or []
            want = lambda st: (("bold" in st) == bold) and (("italic" in st or "oblique" in st) == italic)
            for path, index, style in sorted(faces, key=lambda f: 0 if want(str(f[2])) else 1)[:1]:
                if want(str(style)):
                    name = _register(f"RBI-{fam}-{int(bold)}{int(italic)}", (path, index))
                    if name:
                        return name, True, fam
        except Exception:  # noqa: BLE001
            pass
        kind = Fo.kind(fam)
        alt = Fo.SERIF_FONT if kind == "serif" else Fo.MONO_FONT if kind == "monospace" else Fo.SANS_FONT
        return _bundled(alt, bold, italic) or _bundled(Fo.SANS_FONT, False, False), False, alt

    def note(self) -> str:
        if not self.replaced:
            return ""
        parts = [f"{a} as {b}" for a, b in sorted(self.replaced.items())]
        return "Set in a bundled font, since a PDF can't hold the original here: " + ", ".join(parts) + "."


def _symbols() -> str:
    return _bundled(Fo.SYMBOL_FONT, False, False)


def _has(font: str, ch: str) -> bool:
    from reportlab.pdfbase import pdfmetrics
    try:
        return ord(ch) in pdfmetrics.getFont(font).face.charToGlyph
    except Exception:  # noqa: BLE001
        return True


def _split(text: str, font: str) -> list[tuple[str, str]]:
    """[(text, font)]: a character the font lacks is set in the symbols font when that has it (as the browser falls
    back, character by character)."""
    if text.isascii():
        return [(text, font)]
    sym = _symbols()
    out: list[tuple[str, str]] = []
    for ch in text:
        f = font if (ch.isspace() or _has(font, ch) or not sym or not _has(sym, ch)) else sym
        if out and out[-1][1] == f:
            out[-1] = (out[-1][0] + ch, f)
        else:
            out.append((ch, f))
    return out


def _w(text: str, font: str, size: float, spacing: float = 0.0) -> float:
    from reportlab.pdfbase import pdfmetrics
    return sum(pdfmetrics.stringWidth(t, f, size) for t, f in _split(text, font)) + spacing * len(text)


def _pil_font(font: str):
    with _lock:
        if font in _pil:
            return _pil[font]
        out = None
        try:
            from PIL import ImageFont
            src = _sources.get(font)
            if isinstance(src, tuple):
                out = ImageFont.truetype(src[0], 1000, index=int(src[1] or 0), layout_engine=ImageFont.Layout.BASIC)
            else:
                out = ImageFont.truetype(io.BytesIO(src) if isinstance(src, bytes) else str(src), 1000,
                                         layout_engine=ImageFont.Layout.BASIC)
        except Exception:  # noqa: BLE001
            out = None
        _pil[font] = out
        return out


@lru_cache(maxsize=512)
def _vmetrics(font: str) -> tuple[float, float]:
    """(ascent, descent) of a font in ems, as a browser's line box takes them."""
    f = _pil_font(font)
    try:
        a, d = f.font.ascent / 1000.0, f.font.descent / 1000.0
        if 0.5 <= a <= 1.4 and 0.05 <= d <= 0.7:
            return a, d
    except Exception:  # noqa: BLE001
        pass
    return 0.95, 0.25


@lru_cache(maxsize=8192)
def _ink(font: str, text: str) -> tuple[float, float]:
    """(height above the baseline, depth below it) of the ink of text, in ems."""
    f = _pil_font(font)
    try:
        b = f.getbbox(text, anchor="ls")
        return max(0.0, -b[1] / 1000.0), max(0.0, b[3] / 1000.0)
    except Exception:  # noqa: BLE001
        return 0.7, 0.2


def _rgb(v):
    """A colour as (r, g, b) in 0..1, None for none."""
    if not v or not isinstance(v, str):
        return None
    s = v.strip()
    m = re.fullmatch(r"#?([0-9a-fA-F]{6})(?:[0-9a-fA-F]{2})?", s)
    if m:
        n = int(m.group(1), 16)
        return ((n >> 16) / 255.0, ((n >> 8) & 255) / 255.0, (n & 255) / 255.0)
    m = re.fullmatch(r"#?([0-9a-fA-F]{3})", s)
    if m:
        return tuple(int(ch * 2, 16) / 255.0 for ch in m.group(1))
    m = re.match(r"rgba?\(\s*([\d.]+)[,\s]+([\d.]+)[,\s]+([\d.]+)", s)
    if m:
        return tuple(min(255.0, float(g)) / 255.0 for g in m.groups())
    return {"white": (1.0, 1.0, 1.0), "black": (0.0, 0.0, 0.0)}.get(s.lower())


# ---------------------------------------------------------------- equations
# An equation is laid out as a box: (width, height above the baseline, depth below it, what to draw). Sizes in
# points. The rules are TeX's, simplified; letters are Source Serif 4 italic, everything else Libertinus Math.
class _Box:
    __slots__ = ("w", "a", "d", "ops")

    def __init__(self, w=0.0, a=0.0, d=0.0, ops=None):
        self.w, self.a, self.d, self.ops = w, a, d, ops or []

    def draw(self, c, x, y):
        for op in self.ops:
            op(c, x, y)


_SP = {" ": 0.17, " ": 0.22, " ": 0.28, " ": 0.3, " ": 1.0, " ": 0.5, Mx.ZW: 0.0, " ": 0.25}
_ACC = {"̂": "ˆ", "̃": "˜", "̇": "˙", "̈": "¨", "̌": "ˇ",
        "̆": "˘", "́": "´", "̀": "`", "̊": "˚"}
_DS = {"C": "ℂ", "H": "ℍ", "N": "ℕ", "P": "ℙ", "Q": "ℚ", "R": "ℝ", "Z": "ℤ"}
_SC = {"B": "ℬ", "E": "ℰ", "F": "ℱ", "H": "ℋ", "I": "ℐ", "L": "ℒ", "M": "ℳ", "R": "ℛ"}
_FR = {"C": "ℭ", "H": "ℌ", "I": "ℑ", "R": "ℜ", "Z": "ℨ"}
AXIS = 0.25


class _Math:
    def __init__(self, fonts: Fonts, color):
        self.color = color
        self.sym = _symbols()
        self.it = fonts.face(Fo.SERIF_FONT, False, True)
        self.bd = fonts.face(Fo.SERIF_FONT, True, False)
        self.bi = fonts.face(Fo.SERIF_FONT, True, True)
        self.sans = fonts.face(Fo.SANS_FONT)
        self.mono = fonts.face(Fo.MONO_FONT)

    # -- glyphs
    def _pick(self, ch: str, style: str) -> tuple[str, str]:
        flags, _, script = style.partition(":")
        if script and ch.isascii() and ch.isalpha():
            if script == "double-struck":
                return (_DS.get(ch) or chr((0x1D538 if ch.isupper() else 0x1D552) + ord(ch) - ord("A" if ch.isupper() else "a"))), self.sym
            if script == "script" and ch.isupper():
                return (_SC.get(ch) or chr(0x1D49C + ord(ch) - 65)), self.sym
            if script == "fraktur":
                return (_FR.get(ch) or chr((0x1D504 if ch.isupper() else 0x1D51E) + ord(ch) - ord("A" if ch.isupper() else "a"))), self.sym
            if script == "sans-serif":
                return ch, self.sans
            if script == "monospace":
                return ch, self.mono
        letter = ch.isalpha()
        italic = "i" in flags or (not flags and letter and ch not in Mx._UP_GREEK)
        bold = "b" in flags
        if letter and (italic or bold):
            f = self.bi if (bold and italic) else self.bd if bold else self.it
            if _has(f, ch):
                return ch, f
        return ch, self.sym

    def glyphs(self, text: str, size: float, style: str = "", upright: bool = False) -> _Box:
        """A run of characters on the baseline."""
        from reportlab.pdfbase import pdfmetrics
        parts: list = []  # (x, text, font)
        x = a = d = 0.0
        for ch in text:
            if ch in _SP:
                x += _SP[ch] * size
                continue
            if 0x300 <= ord(ch) < 0x370 or 0x20d0 <= ord(ch) < 0x2100:
                continue
            g, f = self._pick(ch, "p" if upright and not style else style)
            if not _has(f, g):
                g, f = ch, self.sym
            w = pdfmetrics.stringWidth(g, f, size)
            if g == "f" and f in (self.it, self.bi):
                w += 0.07 * size  # an italic f leans over what follows it
            ia, idp = _ink(f, g)
            a, d = max(a, ia * size), max(d, idp * size)
            if parts and parts[-1][2] == f and abs(parts[-1][0] + parts[-1][3] - x) < 1e-6:
                parts[-1] = (parts[-1][0], parts[-1][1] + g, f, parts[-1][3] + w)
            else:
                parts.append((x, g, f, w))
            x += w
        color = self.color

        def op(c, ox, oy, parts=parts, size=size):
            c.setFillColorRGB(*color)
            for px, t, f, _w0 in parts:
                c.setFont(f, size)
                c.drawString(ox + px, oy, t)
        return _Box(x, a, d, [op] if parts else [])

    def rule(self, x0, y0, x1, y1, t) -> callable:
        color = self.color

        def op(c, ox, oy):
            c.setStrokeColorRGB(*color)
            c.setLineWidth(t)
            c.setLineCap(0)
            c.line(ox + x0, oy + y0, ox + x1, oy + y1)
        return op

    @staticmethod
    def at(box: _Box, dx: float, dy: float) -> list:
        return [(lambda c, ox, oy, op=op: op(c, ox + dx, oy + dy)) for op in box.ops]

    def tall(self, ch: str, size: float, a: float, d: float) -> _Box:
        """A bracket as tall as what it holds (from d below the baseline to a above it)."""
        if not ch:
            return _Box()
        from reportlab.pdfbase import pdfmetrics
        f = self.sym
        w = pdfmetrics.stringWidth(ch, f, size)
        ia, idp = _ink(f, ch)
        ia, idp = ia * size, idp * size
        if a + d <= (ia + idp) * 1.08 or ia + idp <= 0:
            return _Box(w, ia, idp, self.glyphs(ch, size, "p").ops)
        sy = (a + d) / (ia + idp)
        sx = min(1.25, 1 + 0.08 * (sy - 1))
        color = self.color

        def op(c, ox, oy):
            c.saveState()
            c.translate(ox, oy + idp * sy - d)
            c.scale(sx, sy)
            c.setFillColorRGB(*color)
            c.setFont(f, size)
            c.drawString(0, 0, ch)
            c.restoreState()
        return _Box(w * sx, a, d, [op])

    # -- the tree
    def row(self, items: list, size: float, disp: bool, sc: float) -> _Box:
        out = _Box()
        prev = None
        for it in items:
            cls = it[3] if it[0] == "run" and len(it) > 3 else "ord"
            b = self.node(it, size, disp, sc)
            gap = 0.0
            if sc >= 1 and prev is not None:
                if cls == "bin" and prev not in ("bin", "rel", "open", "punct", "space0"):
                    gap = 0.22
                elif cls == "rel" or prev == "rel":
                    gap = 0.28
                elif prev == "bin":
                    gap = 0.22
                elif prev == "punct":
                    gap = 0.17
                elif it[0] in ("func", "nary", "d") or prev in ("func", "frac", "nary", "d"):  # a thin space, as TeX
                    gap = 0.17 if not (it[0] == "run" and cls in ("close", "punct", "open")) else 0.0
                if cls == "space" or prev == "space":
                    gap = 0.0
            if sc >= 1 and prev is None and cls == "rel" and len(items) > 1:
                gap = 0.28  # a line that starts at its relation (after the & of an aligned equation)
            if cls == "bin" and prev in (None, "bin", "rel", "open", "punct"):
                cls = "ord"  # a sign, not an operation: no room after it
            x = out.w + gap * size
            out.ops += self.at(b, x, 0)
            out.w, out.a, out.d = x + b.w, max(out.a, b.a), max(out.d, b.d)
            prev = cls if it[0] == "run" else it[0] if it[0] in ("func", "frac", "nary", "d") else "ord"
        return out

    def e(self, node, size: float, disp: bool, sc: float) -> _Box:
        if node is None:
            return _Box()
        return self.row(Mx._flat(node), size, disp, sc)

    def node(self, n, size: float, disp: bool, sc: float) -> _Box:
        k = n[0]
        em = size
        ratio = Mx.SCRIPT if sc * Mx.SCRIPT >= 0.49 else 1.0  # scripts of scripts stay readable
        small, ssc = size * ratio, sc * ratio
        if k == "row":
            return self.row(n[1], size, disp, sc)
        if k == "run":
            return self.glyphs(n[1], size, n[2] or "", upright=n[3] in ("op",) if len(n) > 3 else False)
        if k == "txt":
            return self.glyphs(n[1], size, "p" + ("b" if "b" in (n[2] or "") else "") + ("i" if "i" in (n[2] or "") else ""))
        if k == "frac":
            cs, csc = (size, sc) if disp else (small, ssc)
            num, den = self.e(n[1], cs, False, csc), self.e(n[2], cs, False, csc)
            t = 0.045 * em
            gap = (0.2 if disp else 0.12) * em
            axis = AXIS * em
            w = max(num.w, den.w) + 0.24 * em
            up, down = axis + t / 2 + gap + num.d, axis - t / 2 - gap - den.a
            ops = self.at(num, (w - num.w) / 2, up) + self.at(den, (w - den.w) / 2, down)
            if len(n) < 4 or n[3]:
                ops.append(self.rule(0.05 * em, axis, w - 0.05 * em, axis, t))
            return _Box(w, up + num.a, max(0.0, den.d - down), ops)
        if k in ("sub", "sup", "subsup"):
            base = self.e(n[1], size, disp, sc)
            sub = self.e(n[2], small, False, ssc) if k in ("sub", "subsup") else None
            sup = self.e(n[2] if k == "sup" else n[3], small, False, ssc) if k in ("sup", "subsup") else None
            return self.scripts(base, sub, sup, em)
        if k == "rad":
            body = self.e(n[2], size, disp, sc)
            t = 0.05 * em
            clear = 0.1 * em
            top = max(body.a, 0.5 * em) + clear + t / 2
            bottom = -max(body.d, 0.02 * em)
            sw = 0.5 * em
            deg = self.e(n[1], small * 0.8, False, ssc) if n[1] is not None else None
            lead = max(0.0, (deg.w - 0.3 * em)) if deg is not None else 0.0
            color = self.color

            def surd(c, ox, oy):
                c.setStrokeColorRGB(*color)
                c.setLineWidth(t)
                c.setLineJoin(1)
                c.setLineCap(0)
                p = c.beginPath()
                x0 = ox + lead
                mid = oy + bottom + (top - bottom) * 0.42
                p.moveTo(x0 + 0.04 * em, mid - 0.04 * em)
                p.lineTo(x0 + 0.14 * em, mid + 0.03 * em)
                p.lineTo(x0 + 0.3 * em, oy + bottom + t / 2)
                p.lineTo(x0 + sw, oy + top)
                p.lineTo(x0 + sw + body.w + 0.06 * em, oy + top)
                c.drawPath(p, stroke=1, fill=0)
            ops = [surd] + self.at(body, lead + sw + 0.02 * em, 0)
            if deg is not None:
                ops += self.at(deg, max(0.0, 0.3 * em - deg.w) + 0.02 * em, bottom + (top - bottom) * 0.55)
            return _Box(lead + sw + body.w + 0.1 * em, top + t, -bottom, ops)
        if k == "nary":
            _, ch, sub, sup, body, integral = n
            big = disp and sc >= 1
            gs = em * ((1.9 if integral else 1.55) if big else (1.25 if integral else 1.0))
            g = self.glyphs(ch, gs, "p")
            shift = AXIS * em - (g.a - g.d) / 2  # centred on the axis
            op = _Box(g.w, g.a + shift, g.d - shift, self.at(g, 0, shift))
            lo = self.e(sub, small, False, ssc) if sub is not None else None
            hi = self.e(sup, small, False, ssc) if sup is not None else None
            if big and not integral:
                w = max(op.w, lo.w if lo else 0.0, hi.w if hi else 0.0)
                ops = self.at(op, (w - op.w) / 2, 0)
                a, d = op.a, op.d
                if hi:
                    ops += self.at(hi, (w - hi.w) / 2, a + 0.12 * em + hi.d)
                    a += 0.12 * em + hi.d + hi.a
                if lo:
                    ops += self.at(lo, (w - lo.w) / 2, -d - 0.12 * em - lo.a)
                    d += 0.12 * em + lo.a + lo.d
                head = _Box(w, a, d, ops)
            else:
                ops = list(op.ops)
                w, a, d = op.w, op.a, op.d
                if hi:
                    y = op.a - hi.a * 0.6
                    ops += self.at(hi, op.w + 0.04 * em, y)
                    w, a = max(w, op.w + 0.04 * em + hi.w), max(a, y + hi.a)
                if lo:
                    y = -op.d + lo.d * 0.2
                    x = op.w - (0.22 * gs if integral else 0.0) + 0.04 * em
                    ops += self.at(lo, x, y)
                    w, d = max(w, x + lo.w), max(d, lo.d - y)
                head = _Box(w, a, d, ops)
            rest = self.e(body, size, disp, sc)
            gap = 0.17 * em if rest.w else 0.0
            return _Box(head.w + gap + rest.w, max(head.a, rest.a), max(head.d, rest.d), head.ops + self.at(rest, head.w + gap, 0))
        if k == "d":
            _, beg, end, parts, sep = n
            boxes = [self.e(p, size, disp, sc) for p in parts]
            a = max([b.a for b in boxes] + [0.0])
            d = max([b.d for b in boxes] + [0.0])
            axis = AXIS * em
            half = max(a - axis, d + axis)
            tall = half * 2 > 1.05 * em
            ta, td = (half + axis + 0.04 * em, half - axis + 0.04 * em) if tall else (0.0, 0.0)
            out = _Box()
            lb = self.tall(beg, size, ta, td) if beg else None
            rb = self.tall(end, size, ta, td) if end else None
            if lb:
                out.ops += lb.ops
                out.w, out.a, out.d = lb.w, lb.a, lb.d
            for i, b in enumerate(boxes):
                if i and sep:
                    sb = self.tall(sep, size, ta, td)
                    out.ops += self.at(sb, out.w + 0.1 * em, 0)
                    out.w += sb.w + 0.2 * em
                out.ops += self.at(b, out.w, 0)
                out.w, out.a, out.d = out.w + b.w, max(out.a, b.a), max(out.d, b.d)
            if rb:
                out.ops += self.at(rb, out.w, 0)
                out.w, out.a, out.d = out.w + rb.w, max(out.a, rb.a), max(out.d, rb.d)
            return out
        if k == "acc":
            body = self.e(n[2], size, disp, sc)
            ch = n[1]
            rise = max(0.0, body.a - 0.47 * em)
            if ch == "̅":
                y = body.a + 0.1 * em
                return _Box(body.w, y + 0.05 * em, body.d, body.ops + [self.rule(0.02 * em, y, body.w - 0.02 * em, y, 0.045 * em)])
            if ch in ("⃗", "⃖"):
                g = self.glyphs("→" if ch == "⃗" else "←", size * 0.6, "p")
                y = body.a + 0.08 * em - AXIS * 0.6 * em + 0.1 * em
                return _Box(max(body.w, g.w), y + g.a, body.d, body.ops + self.at(g, (body.w - g.w) / 2 + 0.04 * em, y))
            g = self.glyphs(_ACC.get(ch, "ˆ"), size, "p")
            return _Box(max(body.w, 0.3 * em), max(body.a, rise + g.a), body.d,
                        body.ops + self.at(g, (body.w - g.w) / 2 + 0.05 * em, rise))
        if k == "bar":
            body = self.e(n[2], size, disp, sc)
            if n[1] == "top":
                y = body.a + 0.12 * em
                return _Box(body.w, y + 0.06 * em, body.d, body.ops + [self.rule(0, y, body.w, y, 0.045 * em)])
            y = -body.d - 0.12 * em
            return _Box(body.w, body.a, -y + 0.06 * em, body.ops + [self.rule(0, y, body.w, y, 0.045 * em)])
        if k == "grp":
            body = self.e(n[3], size, disp, sc)
            top = n[2] == "top"
            t = 0.045 * em
            h = 0.22 * em
            y0 = body.a + 0.1 * em if top else -body.d - 0.1 * em
            sgn = 1 if top else -1
            color = self.color
            w = max(body.w, 0.8 * em)

            def brace(c, ox, oy):
                c.setStrokeColorRGB(*color)
                c.setLineWidth(t)
                c.setLineCap(1)
                p = c.beginPath()
                y, m = oy + y0, ox + w / 2
                p.moveTo(ox, y)
                p.curveTo(ox, y + sgn * h * 0.6, ox + h * 0.2, y + sgn * h * 0.5, ox + h, y + sgn * h * 0.5)
                p.lineTo(m - h, y + sgn * h * 0.5)
                p.curveTo(m - h * 0.3, y + sgn * h * 0.5, m, y + sgn * h * 0.6, m, y + sgn * h)
                p.curveTo(m, y + sgn * h * 0.6, m + h * 0.3, y + sgn * h * 0.5, m + h, y + sgn * h * 0.5)
                p.lineTo(ox + w - h, y + sgn * h * 0.5)
                p.curveTo(ox + w - h * 0.2, y + sgn * h * 0.5, ox + w, y + sgn * h * 0.6, ox + w, y)
                c.drawPath(p, stroke=1, fill=0)
            ops = self.at(body, (w - body.w) / 2, 0) + [brace]
            return _Box(w, body.a + (0.1 * em + h + t if top else 0.0), body.d + (0.0 if top else 0.1 * em + h + t), ops)
        if k in ("low", "upp"):
            base = self.e(n[1], size, disp, sc)
            lim = self.e(n[2], small, False, ssc)
            w = max(base.w, lim.w)
            ops = self.at(base, (w - base.w) / 2, 0)
            if k == "low":
                y = -base.d - 0.1 * em - lim.a
                return _Box(w, base.a, lim.d - y, ops + self.at(lim, (w - lim.w) / 2, y))
            y = base.a + 0.1 * em + lim.d
            return _Box(w, y + lim.a, base.d, ops + self.at(lim, (w - lim.w) / 2, y))
        if k == "func":
            name, arg = self.e(n[1], size, disp, sc), self.e(n[2], size, disp, sc)
            first = Mx._flat(n[2])[0] if Mx._flat(n[2]) else None
            tight = first is not None and first[0] == "run" and len(first) > 3 and first[3] == "open"
            gap = 0.0 if tight else 0.17 * em
            return _Box(name.w + gap + arg.w, max(name.a, arg.a), max(name.d, arg.d), name.ops + self.at(arg, name.w + gap, 0))
        if k in ("mat", "eqarr"):
            rows = n[1]
            lines = k == "eqarr"
            align = n[2] if not lines and len(n) > 2 else ""
            cells = [[self.e(cell, size, disp if lines else False, sc) for cell in r] for r in rows]
            cols = max((len(r) for r in cells), default=0)
            widths = [max((r[j].w for r in cells if j < len(r)), default=0.0) for j in range(cols)]
            gap = 0.0 if lines else 1.0 * em
            heights = []
            for r in cells:
                a = max([b.a for b in r] + [0.7 * em])
                d = max([b.d for b in r] + [0.2 * em])
                heights.append((a, d))
            lead = 0.3 * em
            total = sum(a + d for a, d in heights) + lead * (len(heights) - 1)
            top = total / 2 + AXIS * em
            ops, y = [], top
            for r, (a, d) in zip(cells, heights):
                base = y - a
                x = 0.0
                for j, b in enumerate(r):
                    how = ("r" if j % 2 == 0 else "l") if lines else (align[j] if j < len(align) else "c")
                    dx = 0.0 if how == "l" else widths[j] - b.w if how == "r" else (widths[j] - b.w) / 2
                    ops += self.at(b, x + dx, base)
                    x += widths[j] + gap
                y -= a + d + lead
            return _Box(sum(widths) + gap * max(0, cols - 1), top, max(0.0, total - top), ops)
        if k == "box":
            body = self.e(n[1], size, disp, sc)
            pad = 0.3 * em
            color = self.color

            def frame(c, ox, oy):
                c.setStrokeColorRGB(*color)
                c.setLineWidth(0.045 * em)
                c.rect(ox, oy - body.d - pad, body.w + 2 * pad, body.a + body.d + 2 * pad, stroke=1, fill=0)
            return _Box(body.w + 2 * pad, body.a + pad, body.d + pad, self.at(body, pad, 0) + [frame])
        if k == "phant":
            body = self.e(n[1], size, disp, sc)
            return _Box(body.w, body.a, body.d)
        raise Mx.Unsupported(k)

    def scripts(self, base: _Box, sub, sup, em: float) -> _Box:
        ops = list(base.ops)
        w, a, d = base.w, base.a, base.d
        up = max(0.4 * em, base.a - 0.3 * em)
        down = max(0.18 * em, base.d + 0.08 * em)
        if sup is not None and sub is not None:
            room = (up - sup.d) - (sub.a - down)
            if room < 0.1 * em:
                up += (0.1 * em - room) / 2
                down += (0.1 * em - room) / 2
        if sup is not None:
            ops += self.at(sup, base.w + 0.04 * em, up)
            w, a = max(w, base.w + 0.04 * em + sup.w), max(a, up + sup.a)
        if sub is not None:
            ops += self.at(sub, base.w + 0.01 * em, -down)
            w, d = max(w, base.w + 0.01 * em + sub.w), max(d, down + sub.d)
        return _Box(w + 0.03 * em, a, d, ops)


def math_box(latex: str, size: float, display: bool, fonts: Fonts, color) -> _Box | None:
    """One equation at a text size of `size` points; None when it can't be set (the caller writes its characters)."""
    try:
        tree = Mx.parse(latex)
        return _Math(fonts, color or (0, 0, 0)).e(tree, size * 1.1, display, 1.0)  # 1.1: as the preview sets maths
    except Exception:  # noqa: BLE001 (LaTeX the parser refuses, a glyph that can't be measured)
        return None


# ---------------------------------------------------------------- text
class _Item:
    """A piece of a line: a word, a space or an equation."""
    __slots__ = ("kind", "text", "font", "size", "color", "w", "a", "d", "box", "rise", "spc", "under", "strike")

    def __init__(self, kind, text="", font="", size=0.0, color=None, w=0.0, a=0.0, d=0.0, box=None, rise=0.0, spc=0.0,
                 under=False, strike=False):
        self.kind, self.text, self.font, self.size, self.color = kind, text, font, size, color
        self.w, self.a, self.d, self.box, self.rise, self.spc = w, a, d, box, rise, spc
        self.under, self.strike = under, strike


def _words(text: str, font: str, size: float, color, **kw) -> list[_Item]:
    out = []
    for part in re.split(r"(\n| +)", text):
        if not part:
            continue
        if part == "\n":
            out.append(_Item("br"))
        elif part.isspace():
            out.append(_Item("sp", part, font, size, color, _w(part, font, size, kw.get("spc", 0.0)), **kw))
        else:
            a, d = _vmetrics(font)
            out.append(_Item("w", part, font, size, color, _w(part, font, size, kw.get("spc", 0.0)), a * size, d * size, **kw))
    return out


def _wrap(items: list[_Item], width: float, first: float = 0.0, nowrap: bool = False) -> list[list[_Item]]:
    """Lines of items no wider than width (the first one shorter by `first`); a word longer than a line is cut."""
    lines: list[list[_Item]] = [[]]
    used = first
    for it in items:
        if it.kind == "br":
            lines.append([])
            used = 0.0
            continue
        if it.kind == "sp":
            if lines[-1]:
                lines[-1].append(it)
                used += it.w
            continue
        if not nowrap and used + it.w > width + 0.01 and any(x.kind != "sp" for x in lines[-1]):
            while lines[-1] and lines[-1][-1].kind == "sp":
                lines[-1].pop()
            lines.append([])
            used = 0.0
        if not nowrap and it.kind == "w" and it.w > width + 0.01 and width > it.size:  # cut where it fills the line
            text = it.text
            while text:
                n = len(text)
                while n > 1 and _w(text[:n], it.font, it.size, it.spc) > width - used:
                    n -= 1
                piece = _Item("w", text[:n], it.font, it.size, it.color, _w(text[:n], it.font, it.size, it.spc), it.a, it.d,
                              rise=it.rise, spc=it.spc, under=it.under, strike=it.strike)
                lines[-1].append(piece)
                used += piece.w
                text = text[n:]
                if text:
                    lines.append([])
                    used = 0.0
            continue
        lines[-1].append(it)
        used += it.w
    for ln in lines:
        while ln and ln[-1].kind == "sp":
            ln.pop()
    return lines


def _draw_line(c, items: list[_Item], x: float, y: float) -> None:
    """Items from x on the baseline y (canvas coordinates, y up). Words that follow each other in one look are one
    string with their spaces, so the line copies and searches as a sentence."""
    run: list[_Item] = []
    start = x

    def flush():
        if not run:
            return
        it = run[0]
        c.setFillColorRGB(*(it.color or (0, 0, 0)))
        px = start
        for t, f in _split("".join(r.text for r in run), it.font):
            c.setFont(f, it.size)
            c.drawString(px, y + it.rise, t, charSpace=it.spc) if it.spc else c.drawString(px, y + it.rise, t)
            px += _w(t, f, it.size, it.spc)
        if it.under or it.strike:
            width = sum(r.w for r in run)
            c.setStrokeColorRGB(*(it.color or (0, 0, 0)))
            c.setLineWidth(max(0.5, it.size / 18))
            if it.under:
                c.line(start, y - it.size * 0.12, start + width, y - it.size * 0.12)
            if it.strike:
                c.line(start, y + it.size * 0.26, start + width, y + it.size * 0.26)
        run.clear()

    for it in items:
        if it.kind in ("w", "sp"):
            same = run and (run[0].font, run[0].size, run[0].color, run[0].rise, run[0].spc, run[0].under, run[0].strike) == \
                (it.font, it.size, it.color, it.rise, it.spc, it.under, it.strike)
            if run and not same:
                flush()
            if not run:
                start = x
            run.append(it)
        else:
            flush()
            if it.kind == "m" and it.box is not None:
                it.box.draw(c, x, y)
        x += it.w
    flush()


class _Block:
    """A paragraph laid out: its height, and how to draw it with its top at a y (slide coordinates, y down)."""

    def __init__(self, height: float, draw, after: float = 0.0, before: float = 0.0):
        self.h, self.draw, self.after, self.before = height, draw, after, before


class Drawer:
    """One slide's primitives on a canvas, in a box of w x h points whose top left is at (ox, top) in the canvas's
    own coordinates (y up); k scales a slide of 960 pt to the box."""

    def __init__(self, c, fonts: Fonts, figures: dict, missing: set, drawable: set | None = None):
        self.c, self.fonts, self.figures, self.missing = c, fonts, figures or {}, missing
        self._drawable = drawable if drawable is not None else set()  # the SVG figures known to draw

    # the slide is drawn in its own points (960 wide, y down): Y() turns a slide y into the canvas's
    def slide(self, prims: list, W: float, H: float) -> None:
        self.W, self.H = W, H
        for p in prims or []:
            try:
                self.prim(p)
            except Exception as e:  # noqa: BLE001 (one shape that can't be drawn never loses the page)
                print(f"[research_brain] slide PDF: a {p.get('type')} was left out: {applog.why(e)}")

    def Y(self, y: float) -> float:
        return self.H - y

    def _turn(self, p: dict, x, y, w, h) -> bool:
        if not (p.get("rot") or p.get("flipH") or p.get("flipV")):
            return False
        c = self.c
        c.saveState()
        cx, cy = x + w / 2, self.Y(y + h / 2)
        c.translate(cx, cy)
        if p.get("rot"):
            c.rotate(-float(p["rot"]))
        c.scale(-1 if p.get("flipH") else 1, -1 if p.get("flipV") else 1)
        c.translate(-cx, -cy)
        return True

    def prim(self, p: dict) -> None:
        t = p.get("type")
        c, W, H = self.c, self.W, self.H
        if t in ("rect", "oval"):
            x, y, w, h = p["x"] * W, p["y"] * H, p["w"] * W, p["h"] * H
            turned = self._turn(p, x, y, w, h)
            self.shape(p, x, y, w, h)
            if turned:
                c.restoreState()
        elif t == "line":
            col = _rgb(p.get("color"))
            if col is None:
                return
            c.saveState()
            c.setStrokeColorRGB(*col)
            c.setLineWidth(float(p.get("lw") or 1))
            if p.get("dash"):
                c.setDash(6, 4)
            c.line(p["x1"] * W, self.Y(p["y1"] * H), p["x2"] * W, self.Y(p["y2"] * H))
            c.restoreState()
        elif t == "poly":
            pts = p.get("pts") or []
            if len(pts) < 2:
                return
            c.saveState()
            path = c.beginPath()
            path.moveTo(pts[0][0] * W, self.Y(pts[0][1] * H))
            for px, py in pts[1:]:
                path.lineTo(px * W, self.Y(py * H))
            if p.get("closed"):
                path.close()
            self._paint(path, p, round_ends=True, default_lw=1.0)
            c.restoreState()
        elif t == "path":
            self.path(p)
        elif t == "text":
            x, y, w, h = p["x"] * W, p["y"] * H, p["w"] * W, p["h"] * H
            turned = self._turn(p, x, y, w, h)
            self.text(p, x, y, w, h)
            if turned:
                c.restoreState()
        elif t == "pic":
            x, y, w, h = p["x"] * W, p["y"] * H, p["w"] * W, p["h"] * H
            turned = self._turn(p, x, y, w, h)
            self.pic(p, x, y, w, h)
            if turned:
                c.restoreState()
        elif t == "table":
            self.table(p)

    # -- shapes
    def _paint(self, path, p: dict, round_ends: bool = False, default_lw: float = 0.75) -> None:
        c = self.c
        fill, line = _rgb(p.get("fill")), _rgb(p.get("line"))
        alpha = p.get("alpha")
        if alpha is not None:
            c.setFillAlpha(max(0.0, min(1.0, float(alpha))))
            c.setStrokeAlpha(max(0.0, min(1.0, float(alpha))))
        if fill:
            c.setFillColorRGB(*fill)
        if line:
            c.setStrokeColorRGB(*line)
            c.setLineWidth(float(p.get("lw") or default_lw))
            if round_ends:
                c.setLineCap(1)
                c.setLineJoin(1)
            if p.get("dash"):
                c.setDash(4, 3)
        if fill or line:
            c.drawPath(path, stroke=1 if line else 0, fill=1 if fill else 0)

    def _outline(self, p: dict, x, y, w, h, inset: float = 0.0):
        """The shape's outline as a path (a rectangle, a rounded one, an oval), drawn smaller by inset."""
        c = self.c
        path = c.beginPath()
        x, y, w, h = x + inset, y + inset, max(0.01, w - 2 * inset), max(0.01, h - 2 * inset)
        if p.get("type") == "oval" or p.get("oval"):
            path.ellipse(x, self.Y(y + h), w, h)
            return path
        r = float(p["rpt"]) if p.get("rpt") else (min(w, h) * float(p["radius"]) if p.get("radius") else 0.0)
        r = max(0.0, min(r - inset if r else 0.0, w / 2, h / 2))
        if r > 0.05:
            path.roundRect(x, self.Y(y + h), w, h, r)
        else:
            path.rect(x, self.Y(y + h), w, h)
        return path

    def shape(self, p: dict, x, y, w, h) -> None:
        c = self.c
        if w <= 0 or h <= 0:
            return
        c.saveState()
        alpha = p.get("alpha")
        if alpha is not None:
            c.setFillAlpha(max(0.0, min(1.0, float(alpha))))
            c.setStrokeAlpha(max(0.0, min(1.0, float(alpha))))
        grad = p.get("grad") if isinstance(p.get("grad"), dict) else None
        fill = _rgb(p.get("fill"))
        if grad:
            stops = grad.get("stops") if isinstance(grad.get("stops"), list) and len(grad.get("stops")) > 2 else [p.get("fill"), grad.get("to")]
            cols = [_rgb(s if isinstance(s, str) else "") for s in stops]
            cols = [col for col in cols if col]
            if len(cols) >= 2:
                from reportlab.lib.colors import Color
                c.saveState()
                c.clipPath(self._outline(p, x, y, w, h), stroke=0, fill=0)
                colors = [Color(*col) for col in cols]
                cx, cy = x + w / 2, y + h / 2
                at = grad.get("at")
                if grad.get("radial") and isinstance(at, list) and len(at) == 2:
                    # from a point (a template's path gradient), as PowerPoint draws it: the last colour on the circle
                    # through the shape's corners, the colours between on circles shrunk from it towards the point
                    from reportlab.pdfbase.pdfdoc import PDFRadialShading
                    from reportlab.pdfgen.canvas import _buildColorFunction, _normalizeColors
                    pos = []
                    for st in stops:
                        m = re.search(r"(?<![\d.])([\d.]+)%\s*$", st) if isinstance(st, str) else None
                        pos.append(min(1.0, max(0.0, float(m.group(1)) / 100)) if m else None)
                    ok = len(pos) == len(colors) and all(v is not None for v in pos) and pos == sorted(pos) \
                        and pos[0] == 0.0 and pos[-1] == 1.0
                    space, ncolors = _normalizeColors(colors)
                    k = 0.998  # a hair inside the circle: a corner lies on it
                    fx = x + (0.5 + (float(at[0]) - 0.5) * k) * w
                    fy = y + (0.5 + (float(at[1]) - 0.5) * k) * h
                    c.shade(PDFRadialShading(fx, self.Y(fy), 0.0, cx, self.Y(cy), math.hypot(w, h) / 2,
                                             Function=_buildColorFunction(ncolors, pos if ok else None),
                                             ColorSpace=space, Extend="[true true]"))
                elif grad.get("radial"):
                    c.translate(cx, self.Y(cy))
                    c.scale(1, h / w if w else 1)
                    c.radialGradient(0, 0, w / math.sqrt(2), colors, extend=True)
                else:
                    th = math.radians(90 + float(grad.get("angle") or 0))  # as CSS: clockwise from "to top"
                    dx, dy = math.sin(th), -math.cos(th)
                    half = (abs(w * math.sin(th)) + abs(h * math.cos(th))) / 2
                    c.linearGradient(cx - dx * half, self.Y(cy - dy * half), cx + dx * half, self.Y(cy + dy * half), colors, extend=True)
                c.restoreState()
                fill = None
        if fill:
            c.setFillColorRGB(*fill)
            c.drawPath(self._outline(p, x, y, w, h), stroke=0, fill=1)
        if p.get("img"):
            im = self._image(p["img"])
            if im is not None:
                c.saveState()
                c.clipPath(self._outline(p, x, y, w, h), stroke=0, fill=0)
                c.drawImage(im, x, self.Y(y + h), w, h, mask="auto")
                c.restoreState()
        line = _rgb(p.get("line"))
        if line:
            lw = max(0.5, float(p.get("lw") or 0.75))
            c.setStrokeColorRGB(*line)
            c.setLineWidth(lw)
            if p.get("dash"):
                c.setDash(3 * lw, 2 * lw)
            c.drawPath(self._outline(p, x, y, w, h, lw / 2), stroke=1, fill=0)  # a border is inside its box
        c.restoreState()

    def path(self, p: dict) -> None:
        """A freeform from a template (an SVG path in the slide's 960 x 540 box): through the figure drawer."""
        from . import figpdf
        from xml.sax.saxutils import quoteattr
        attrs = f'd={quoteattr(str(p.get("d") or ""))} fill={quoteattr(p.get("fill") or "none")}'
        if p.get("line"):
            attrs += f' stroke={quoteattr(p["line"])} stroke-width="{float(p.get("lw") or 1)}"'
        if p.get("alpha") is not None:
            attrs += f' opacity="{float(p["alpha"])}"'
        svg = f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 960 540" preserveAspectRatio="none"><path {attrs}/></svg>'
        root = figpdf._root_of(svg)
        self.c.saveState()
        try:
            figpdf._draw_on(self.c, root, self.W, self.H, [0.0, 0.0, 960.0, 540.0])
        finally:
            self.c.restoreState()

    # -- pictures
    def _image(self, src: str):
        """A picture (a data: URL, or one of a template's kept in app/slides_ooxml.py) for the canvas, or None."""
        from reportlab.lib.utils import ImageReader
        raw = None
        try:
            if isinstance(src, bytes):
                raw = src
            elif src.startswith("data:image/svg"):
                return None
            elif src.startswith("data:"):
                head, _, body = src.partition(",")
                raw = base64.b64decode(body) if ";base64" in head else None
            elif "/api/slides/asset/" in src:
                from . import slides_ooxml as X
                hit = X.asset(src.rsplit("/", 1)[-1].split("?")[0])
                raw = hit[1] if hit else None
            elif "/api/slides/style/logo" in src:
                from . import slides as S
                raw = S._logo_path().read_bytes()
            if not raw:
                return None
            if raw[:5] == b"<?xml" or raw[:4] == b"<svg":
                return None
            return ImageReader(io.BytesIO(raw))
        except Exception:  # noqa: BLE001
            return None

    def _svg(self, text: str, x, y, w, h, bg=None) -> bool:
        """An SVG drawn as vectors, fitted inside the box and centred; False when the figure drawer can't."""
        from . import figpdf
        try:
            if text not in self._drawable:  # the whole drawing once first: nothing half drawn is left on a slide
                figpdf.to_pdf(text)
                self._drawable.add(text)
            root = figpdf._root_of(text)
            fw, fh, vb = figpdf._page_size(root, None, None)
        except Exception:  # noqa: BLE001
            return False
        k = min(w / fw, h / fh)
        pw, ph = fw * k, fh * k
        px, py = x + (w - pw) / 2, y + (h - ph) / 2
        c = self.c
        c.saveState()
        try:
            if bg:
                c.setFillColorRGB(*bg)
                c.rect(px, self.Y(py + ph), pw, ph, stroke=0, fill=1)
            c.translate(px, self.Y(py + ph))
            figpdf._draw_on(c, root, pw, ph, vb)
        finally:
            c.restoreState()
        return True

    def _fit(self, im, x, y, w, h, bg=None) -> None:
        iw, ih = im.getSize()
        k = min(w / iw, h / ih)
        pw, ph = iw * k, ih * k
        px, py = x + (w - pw) / 2, y + (h - ph) / 2
        if bg:
            self.c.setFillColorRGB(*bg)
            self.c.rect(px, self.Y(py + ph), pw, ph, stroke=0, fill=1)
        self.c.drawImage(im, px, self.Y(py + ph), pw, ph, mask="auto")

    def pic(self, p: dict, x, y, w, h) -> None:
        c = self.c
        if p.get("src"):  # a template's own picture: stretched over its box, cropped as the file crops it
            im = self._image(p["src"])
            if im is None:
                return
            crop = p.get("crop") or [0, 0, 0, 0]
            cw, ch = 1 - crop[0] - crop[2], 1 - crop[1] - crop[3]
            c.saveState()
            if p.get("alpha") is not None:
                c.setFillAlpha(max(0.0, min(1.0, float(p["alpha"]))))
            c.clipPath(self._outline(p, x, y, w, h), stroke=0, fill=0)
            fw, fh = w / (cw or 1), h / (ch or 1)
            c.drawImage(im, x - fw * crop[0], self.Y(y - fh * crop[1] + fh), fw, fh, mask="auto")
            c.restoreState()
            line = _rgb(p.get("line"))
            if line:
                c.saveState()
                c.setStrokeColorRGB(*line)
                c.setLineWidth(max(0.5, float(p.get("lw") or 0.75)))
                c.drawPath(self._outline(p, x, y, w, h, 0.4), stroke=1, fill=0)
                c.restoreState()
            return
        if p.get("url") or p.get("figure") == "logo":
            im = self._image(p.get("url") or "/api/slides/style/logo")
            if im is not None:
                self._fit(im, x, y, w, h)
            return
        key = str(p.get("figure"))
        fig = self.figures.get(key)
        if not fig:
            self.missing.add(key)
            return
        bg = None if str(fig.get("bg") or "").strip().lower() in ("transparent", "none") else (_rgb(fig.get("bg")) or (1.0, 1.0, 1.0))
        if fig.get("svg") and self._svg(fig["svg"], x, y, w, h, bg):
            return
        im = self._image(fig.get("png") or "")
        if im is None:
            self.missing.add(key)
            return
        self._fit(im, x, y, w, h, bg)

    # -- text
    def _para(self, q: dict, width: float, nowrap: bool = False) -> _Block:
        """A paragraph of a built-in theme (app/slides_design.py _para): one font, a size, a line pitch."""
        size = float(q.get("size") or 18)
        font = self.fonts.face(q.get("font") or _family(q.get("css") or ""), bool(q.get("bold")), bool(q.get("italic")))
        color = _rgb(q.get("color")) or (0.07, 0.07, 0.07)
        level = int(q.get("level") or 0)
        indent = 18.0 * level
        hang = size * 1.05 if q.get("bullet") else 0.0
        col_w = max(1.0, width - indent - hang)
        after = float(q.get("after") or 0)
        asc, desc = _vmetrics(font)
        text = str(q.get("text") or "")
        segs = q.get("segs")
        if q.get("display") and segs:
            latex = next((s.get("m") for s in segs if s.get("m")), "")
            box = math_box(latex, size, True, self.fonts, color)
            if box is not None:
                height = max(float(q.get("mh") or 0) * size, box.a + box.d)
                align = q.get("align") or "c"

                def draw_eq(top, x0, box=box, height=height, align=align):
                    x = x0 + indent + (0 if align == "l" else col_w - box.w if align == "r" else (col_w - box.w) / 2)
                    mid = top + height / 2
                    box.draw(self.c, x, self.Y(mid + (box.a - box.d) / 2))
                return _Block(height, draw_eq, after)
        items: list[_Item] = []
        if segs:
            for s in segs:
                if s.get("t") is not None:
                    items += _words(str(s["t"]), font, size, color)
                    continue
                box = math_box(s.get("m") or "", size, False, self.fonts, color)
                if box is None:
                    items += _words(str(s.get("p") or s.get("m") or ""), font, size, color)
                else:
                    items.append(_Item("m", w=box.w, a=box.a, d=box.d, box=box))
        else:
            items = _words(text, font, size, color)
        lines = _wrap(items, col_w, nowrap=nowrap)
        pitch = float(q.get("line") or 1.15) * size
        heights = []
        for ln in lines:  # a tall equation in a line makes that line taller, as in the browser
            a = max([it.a for it in ln if it.kind == "m"] + [0.0])
            d = max([it.d for it in ln if it.kind == "m"] + [0.0])
            half = (pitch - (asc + desc) * size) / 2
            top_room, bottom_room = half + asc * size, half + desc * size
            extra_top, extra_bottom = max(0.0, a - top_room), max(0.0, d - bottom_room)
            heights.append((pitch + extra_top + extra_bottom, top_room + extra_top))
        total = sum(h for h, _ in heights)
        align = q.get("align") or "l"
        bullet = q.get("bullet")

        def draw(top, x0):
            y = top
            for i, (ln, (lh, base)) in enumerate(zip(lines, heights)):
                lw = sum(it.w for it in ln)
                x = x0 + indent + hang + (0 if align == "l" else col_w - lw if align == "r" else (col_w - lw) / 2)
                if i == 0 and bullet:
                    self.c.setFillColorRGB(*color)
                    bx = x0 + indent
                    for t, f in _split(str(bullet), font):
                        self.c.setFont(f, size)
                        self.c.drawString(bx, self.Y(y + base), t)
                        bx += _w(t, f, size)
                _draw_line(self.c, ln, x, self.Y(y + base))
                y += lh
        return _Block(total, draw, after)

    def _ox_para(self, q: dict, width: float, nowrap: bool = False) -> _Block:
        """A paragraph read back from a template's file (app/slides_ooxml.py): runs, each with its own look."""
        size = float(q.get("size") or 18)
        ml, ind = float(q.get("ml") or 0), float(q.get("ind") or 0)
        items: list[_Item] = []
        first_font = None
        for r in q.get("runs") or []:
            text = str(r.get("text") or "")
            if text == "\n":
                items.append(_Item("br"))
                continue
            rs = float(r.get("size") or size)
            fs = rs * 0.66 if r.get("base") else rs
            font = self.fonts.face(_family(r.get("css") or "") or r.get("font") or "", bool(r.get("bold")), bool(r.get("italic")))
            first_font = first_font or font
            if r.get("caps") == "all":
                text = text.upper()
            elif r.get("caps") == "small":
                text, fs = text.upper(), fs * 0.8
            rise = (rs * 0.35 if r["base"] > 0 else -rs * 0.15) if r.get("base") else 0.0
            items += _words(text, font, fs, _rgb(r.get("color")) or (0, 0, 0), rise=rise, spc=float(r.get("spc") or 0),
                            under=bool(r.get("u")), strike=bool(r.get("strike")))
        first_font = first_font or self.fonts.face(Fo.SANS_FONT)
        bullet = None
        bw = 0.0
        if q.get("bullet"):
            r0 = next((r for r in q.get("runs") or [] if str(r.get("text") or "").strip()), None) or {}
            bfont = self.fonts.face(_family(q.get("bcss") or r0.get("css") or ""), False, False)
            bsize = float(q.get("bsize") or size)
            bullet = (str(q["bullet"]), bfont, bsize, _rgb(q.get("bcolor") or r0.get("color")) or (0, 0, 0))
            bw = max(_w(bullet[0], bfont, bsize), max(0.0, -ind))
        col_w = max(1.0, width - ml)
        lines = _wrap(items, col_w, first=ind + bw, nowrap=nowrap)
        pitch = float(q["linePt"]) if q.get("linePt") else float(q.get("line") or 1.2) * size
        asc, desc = _vmetrics(first_font)
        align = q.get("align") or "l"
        before, after = float(q.get("before") or 0), float(q.get("after") or 0)
        n = max(1, len(lines))

        def draw(top, x0):
            y = top
            for i, ln in enumerate(lines):
                big = max([it.size for it in ln if it.kind == "w"] + [size])
                base = (pitch - (asc + desc) * big) / 2 + asc * big
                lw = sum(it.w for it in ln)
                lead = (ind + bw) if i == 0 else 0.0
                room = col_w - lead
                x = x0 + ml + lead + (0 if align in ("l", "j") else room - lw if align == "r" else (room - lw) / 2)
                if i == 0 and bullet:
                    self.c.setFillColorRGB(*bullet[3])
                    self.c.setFont(bullet[1], bullet[2])
                    self.c.drawString(x - bw, self.Y(y + base), bullet[0])
                _draw_line(self.c, ln, x, self.Y(y + base))
                y += pitch
        return _Block(n * pitch, draw, after, before)

    def text(self, p: dict, x, y, w, h) -> None:
        inset = p.get("inset") or [0, 0, 0, 0]  # [l, t, r, b]
        il, it, ir, ib = (float(v or 0) for v in (list(inset) + [0, 0, 0, 0])[:4])
        if p.get("vert"):  # sideways text: laid out along the box's height, then turned
            c = self.c
            c.saveState()
            cx, cy = x + w / 2, self.Y(y + h / 2)
            c.translate(cx, cy)
            c.rotate(-90 if p["vert"] > 0 else 90)
            c.translate(-cx, -cy)
            x, y, w, h = x + w / 2 - h / 2, y + h / 2 - w / 2, h, w
        width = max(1.0, w - il - ir)
        blocks = [self._ox_para(q, width, bool(p.get("nowrap"))) if q.get("runs") is not None else self._para(q, width, bool(p.get("nowrap")))
                  for q in p.get("paras") or []]
        total = sum(b.before + b.h + b.after for b in blocks)
        room = h - it - ib
        top = y + it + (0 if p.get("valign", "t") == "t" else (room - total) if p.get("valign") == "b" else (room - total) / 2)
        for b in blocks:
            top += b.before
            b.draw(top, x + il)
            top += b.h + b.after
        if p.get("vert"):
            self.c.restoreState()

    # -- tables
    def table(self, p: dict) -> None:
        c, W, H = self.c, self.W, self.H
        x, y, w, h = p["x"] * W, p["y"] * H, p["w"] * W, p["h"] * H
        cols = p.get("columns") or []
        rows = [cols] + [list(r) for r in (p.get("rows") or [])]
        n = max(1, len(cols))
        widths = p.get("widths") if len(p.get("widths") or []) == n else [1.0 / n] * n
        heights = [f * H for f in p["heights"]] if len(p.get("heights") or []) == len(rows) else [h / max(1, len(rows))] * len(rows)
        size = float(p.get("size") or 16)
        aligns, emph = p.get("align") or [], int(p.get("emph") or 0)
        rule = _rgb(p.get("rule"))
        segs = p.get("segs") or {}
        ty = y
        for r_i, row in enumerate(rows):
            strong = bool(emph) and r_i == emph
            fill = _rgb(p.get("head_fill") if r_i == 0 else (p.get("emph_fill") or p.get("stripe")) if strong
                        else (p.get("stripe") if r_i % 2 == 0 else p.get("base") or "#FFFFFF"))
            color = _rgb(p.get("head_color") if r_i == 0 else p.get("ink")) or (0, 0, 0)
            font = self.fonts.face(p.get("font") or _family(p.get("css") or ""), r_i == 0 or strong, False)
            asc, desc = _vmetrics(font)
            rh = heights[r_i]
            tx = x
            row_fill, row_color, row_font = fill, color, font
            for c_i in range(n):
                cw = widths[c_i] * w
                own = (p.get("cells") or {}).get(f"{r_i}_{c_i}") or {}  # a priority cell: its level's colour
                fill = _rgb(own.get("fill")) or row_fill
                color = _rgb(own.get("color")) or row_color
                font = self.fonts.face(p.get("font") or _family(p.get("css") or ""), True, False) if own else row_font
                if fill:
                    c.setFillColorRGB(*fill)
                    c.rect(tx, self.Y(ty + rh), cw + 0.05, rh, stroke=0, fill=1)
                text = str(row[c_i]) if c_i < len(row) else ""
                seg = segs.get(f"{r_i}_{c_i}")
                items: list[_Item] = []
                if seg:
                    for s in seg:
                        if s.get("t") is not None:
                            items += _words(str(s["t"]), font, size, color)
                        else:
                            box = math_box(s.get("m") or "", size, False, self.fonts, color)
                            items += [_Item("m", w=box.w, a=box.a, d=box.d, box=box)] if box is not None else _words(str(s.get("p") or ""), font, size, color)
                else:
                    items = _words(text, font, size, color)
                pad = 8.0
                lines = _wrap(items, max(1.0, cw - 2 * pad))
                pitch = 1.2 * size
                top = ty + (rh - pitch * len(lines)) / 2
                for ln in lines:
                    lw = sum(it.w for it in ln)
                    lx = tx + (cw - pad - lw if c_i < len(aligns) and aligns[c_i] == "r" else pad)
                    base = (pitch - (asc + desc) * size) / 2 + asc * size
                    _draw_line(c, ln, lx, self.Y(top + base))
                    top += pitch
                tx += cw
            if rule:
                c.setStrokeColorRGB(*rule)
                c.setLineWidth(0.75)
                c.line(x, self.Y(ty + rh), x + w, self.Y(ty + rh))
            ty += rh


# ---------------------------------------------------------------- the documents
def slide_label(p: dict, j: int) -> str:
    """A slide's number as the deck shows it: backup slides are numbered on their own (B1, B2)."""
    if p.get("backup") and p.get("backup_no"):
        return f"B{p['backup_no']}"
    if p.get("layout") == "backup":
        return "Backup"
    return str(j + 1)


def _canvas(buf, size, title: str, fonts: Fonts):
    from reportlab.pdfgen import canvas as rl_canvas
    start = fonts.face(Fo.SANS_FONT)  # started on an embedded font: no page names one the file doesn't hold
    c = rl_canvas.Canvas(buf, pagesize=size, pageCompression=1, initialFontName=start, initialFontSize=10)
    c.setCreator("research brain")
    c.setProducer("research brain")
    if title:
        c.setTitle(title[:200])
    return c


def _prims_of(view: dict, i: int) -> list:
    prims = (view.get("prims") or [])
    return prims[i] if i < len(prims) and prims[i] else []


def _notes(missing: set, fonts: Fonts, undrawn: int) -> list[str]:
    out = []
    if missing:
        nums = sorted(missing, key=lambda v: (not v.isdigit(), int(v) if v.isdigit() else 0))
        out.append(f"Figure {', '.join(nums)} couldn't be added.")
    if undrawn:
        out.append(f"{undrawn} slide{'' if undrawn == 1 else 's'} of this template can't be drawn in a PDF: download the .pptx for {'it' if undrawn == 1 else 'them'}.")
    if fonts.note():
        out.append(fonts.note())
    return out


def slide_size(view: dict) -> tuple[float, float]:
    try:
        aspect = float((view.get("theme") or {}).get("aspect") or 16 / 9)
    except (TypeError, ValueError):
        aspect = 16 / 9
    aspect = aspect if 0.5 < aspect < 4 else 16 / 9
    return SLIDE_W, round(SLIDE_W / aspect, 2)


def deck_pdf(view: dict, figures: dict | None = None, title: str = "") -> tuple[bytes, list[str]]:
    """The deck, one slide per page at the slide's own shape."""
    W, H = slide_size(view)
    fonts = Fonts((view.get("theme") or {}).get("faces"))
    buf = io.BytesIO()
    c = _canvas(buf, (W, H), title, fonts)
    missing: set = set()
    drawable: set = set()
    planned = view.get("planned") or []
    undrawn = 0
    for i, s in enumerate(planned):
        prims = _prims_of(view, i)
        if not prims:
            undrawn += 1
        Drawer(c, fonts, figures or {}, missing, drawable).slide(prims, W, H)
        key = f"s{i}"
        c.bookmarkPage(key)
        c.addOutlineEntry(f"{slide_label(s, i)}  {Mx.plain_text(str(s.get('title') or s.get('layout') or 'Slide'))}"[:120], key, 0)
        c.showPage()
    c.save()
    return buf.getvalue(), _notes(missing, fonts, undrawn)


def paper_for(choice: str = "", locale_name: str = "") -> str:
    """"a4" or "letter": the choice, else what the country of the locale uses (Letter in North America and a few
    others, A4 everywhere else)."""
    ch = (choice or "").strip().lower()
    if ch in PAPER:
        return ch
    loc = locale_name
    if not loc:
        try:
            import locale
            loc = locale.getlocale()[0] or ""
        except Exception:  # noqa: BLE001
            loc = ""
    m = re.search(r"[-_]([A-Za-z]{2})\b", loc or "")
    if m and m.group(1).upper() in LETTER_COUNTRIES:
        return "letter"
    if re.search(r"United States|Canada|Mexico", loc or "", re.I):
        return "letter"
    return "a4"


def date_text(day: datetime.date | None = None) -> str:
    d = day or datetime.date.today()
    months = ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
              "November", "December")
    return f"{d.day} {months[d.month - 1]} {d.year}"


def _fit_text(text: str, font: str, size: float, width: float) -> str:
    if _w(text, font, size) <= width:
        return text
    while text and _w(text + "…", font, size) > width:
        text = text[:-1]
    return text.rstrip() + "…"


def _notes_block(c, text: str, font: str, size: float, x: float, top: float, width: float, height: float, color) -> float:
    """Speaker notes from top (canvas y, going down) in a box; what doesn't fit ends in an ellipsis. Returns the y
    under the last line."""
    asc, _d = _vmetrics(font)
    pitch = size * 1.32
    room = int(max(0, height) // pitch)
    lines: list[list[_Item]] = []
    for para in str(text or "").split("\n"):
        if not para.strip():
            continue
        lines += _wrap(_words(para.strip(), font, size, color), width)
    cut = len(lines) > room
    lines = lines[:room]
    if cut and lines:
        last = "".join(it.text for it in lines[-1])
        lines[-1] = _words(_fit_text(last + " …", font, size, width) if _w(last + " …", font, size) <= width else _fit_text(last, font, size, width - _w(" …", font, size)) + " …", font, size, color)
    y = top
    for ln in lines:
        _draw_line(c, ln, x, y - asc * size - (pitch - size * 1.2) / 2)
        y -= pitch
    return y


def handout_pdf(view: dict, figures: dict | None = None, per: int = 3, notes: bool = False, paper: str = "",
                title: str = "", day: datetime.date | None = None) -> tuple[bytes, list[str]]:
    """Handouts: `per` slides on each page (1, 2, 3 with lines for notes, 4 or 6), each with its number, the speaker
    notes under it when asked (beside it at 3 per page, above the lines), a header with the deck's title and the
    date, page numbers. A4 or Letter, upright."""
    per = per if per in PER_PAGE else 3
    PW, PH = PAPER[paper_for(paper)]
    SW, SH = slide_size(view)
    aspect = SW / SH
    look = (view.get("theme") or {}).get("theme") or {}
    fonts = Fonts((view.get("theme") or {}).get("faces"))
    body_name = (look.get("fonts") or {}).get("body") or Fo.SANS_FONT
    head_name = (look.get("fonts") or {}).get("head") or body_name
    if not Fo.bundled_name(body_name):
        body_name = Fo.SERIF_FONT if Fo.kind(body_name) == "serif" else Fo.SANS_FONT
    if not Fo.bundled_name(head_name):
        head_name = body_name
    body, bold = fonts.face(body_name), fonts.face(head_name, True)
    ink, muted, rule = (0.09, 0.1, 0.12), (0.38, 0.4, 0.43), (0.78, 0.8, 0.82)
    accent = _rgb((look.get("colors") or {}).get("accent")) or (0.12, 0.37, 0.68)
    buf = io.BytesIO()
    c = _canvas(buf, (PW, PH), f"{title} (handout)" if title else "Handout", fonts)
    planned = view.get("planned") or []
    missing: set = set()
    drawable: set = set()
    undrawn = 0
    M = 42.0
    top, bottom = PH - 62.0, 48.0
    pages = max(1, math.ceil(len(planned) / per))
    cols = 2 if per in (4, 6) else 1
    rows_n = {1: 1, 2: 2, 3: 3, 4: 2, 6: 3}[per]
    gap_x, gap_y = 22.0, 16.0
    cell_w = (PW - 2 * M - gap_x * (cols - 1)) / cols
    cell_h = (top - bottom - gap_y * (rows_n - 1)) / rows_n
    num_h = 13.0
    for pg in range(pages):
        # header: the deck's title and the date; footer: the page
        c.setFillColorRGB(*ink)
        c.setFont(bold, 10.5)
        c.drawString(M, PH - 38, _fit_text(Mx.plain_text(title or "Slides"), bold, 10.5, PW - 2 * M - 130))
        c.setFillColorRGB(*muted)
        c.setFont(body, 9.5)
        c.drawRightString(PW - M, PH - 38, date_text(day))
        c.setStrokeColorRGB(*accent)
        c.setLineWidth(1.2)
        c.line(M, PH - 46, M + 36, PH - 46)
        c.setStrokeColorRGB(*rule)
        c.setLineWidth(0.5)
        c.line(M + 36, PH - 46, PW - M, PH - 46)
        c.setFillColorRGB(*muted)
        c.setFont(body, 9)
        c.drawCentredString(PW / 2, 28, f"Page {pg + 1} of {pages}")
        for k in range(per):
            i = pg * per + k
            if i >= len(planned):
                break
            s = planned[i]
            col, row = (k % cols, k // cols)
            cx = M + col * (cell_w + gap_x)
            cy_top = top - row * (cell_h + gap_y)  # canvas y of the cell's top
            text = str(s.get("notes") or "").strip() if notes else ""
            if per == 3:  # the slide on the left, lines for notes on the right (the speaker notes above them)
                sw = min(cell_w * 0.5, (cell_h - num_h) * aspect)
                sh = sw / aspect
                notes_x, notes_w = cx + sw + 20, cell_w - sw - 20
                notes_top, notes_h = cy_top - 2, cell_h
            else:
                room_notes = (cell_h - num_h) * (0.36 if per == 1 else 0.3) if notes else 0.0
                sw = min(cell_w, (cell_h - num_h - room_notes) * aspect)
                sh = sw / aspect
                cx += (cell_w - sw) / 2 if per in (1, 2) else 0.0
                notes_x, notes_w = cx, sw
                notes_top, notes_h = cy_top - sh - num_h - 4, cell_h - sh - num_h - 4
            # the slide, drawn as on its own page and scaled to its place
            prims = _prims_of(view, i)
            if not prims:
                undrawn += 1
            c.saveState()
            c.translate(cx, cy_top - sh)
            c.scale(sw / SW, sw / SW)
            clip = c.beginPath()
            clip.rect(0, 0, SW, SH)
            c.clipPath(clip, stroke=0, fill=0)
            Drawer(c, fonts, figures or {}, missing, drawable).slide(prims, SW, SH)
            c.restoreState()
            c.setStrokeColorRGB(*rule)
            c.setLineWidth(0.6)
            c.rect(cx, cy_top - sh, sw, sh, stroke=1, fill=0)
            # its number
            c.setFillColorRGB(*muted)
            c.setFont(bold, 8.5)
            c.drawString(cx, cy_top - sh - 10.5, slide_label(s, i))
            if s.get("backup") or s.get("layout") == "backup":
                c.setFont(body, 8.5)
                c.drawString(cx + _w(slide_label(s, i), bold, 8.5) + 5, cy_top - sh - 10.5, "backup" if s.get("backup") else "")
            y = notes_top
            if text:
                size = 9.0 if per <= 3 else 7.5
                y = _notes_block(c, text, body, size, notes_x, notes_top, notes_w, notes_h - (0 if per != 3 else 0), ink)
            if per == 3:  # ruled lines for the reader's own notes, in the room the speaker notes leave
                c.setStrokeColorRGB(*rule)
                c.setLineWidth(0.5)
                pitch = 21.0
                ly = min(y - 6, notes_top) - pitch + 6
                floor = cy_top - max(sh, cell_h - 4)
                while ly >= floor - 0.5:
                    c.line(notes_x, ly, notes_x + notes_w, ly)
                    ly -= pitch
        c.showPage()
    c.save()
    return buf.getvalue(), _notes(missing, fonts, undrawn)
