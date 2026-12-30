"""Figures as vector PDF (POST /api/figures/pdf): the figure editor's PDF export (static/figedit.js).

A figure saved as PDF used to be a picture of it at the chosen DPI: fine to look at, but a paper's PDF wants lines that
stay sharp at any zoom and words that are words (selectable, searchable, printed by the printer's own rasteriser). The
page makes the figure a standalone SVG first (static/figexport.js: every style written on its element, no stylesheet,
no HTML labels, ids its own), so what arrives here is a small, known part of SVG, and it is drawn into a PDF with
reportlab, as vectors:

  - shapes: path (every command, arcs as Béziers), line, polyline, polygon, rect (rounded), circle, ellipse; fill,
    stroke, widths, dashes, caps, joins, opacity (an element's or group's opacity is multiplied into what it paints),
    fill rules; markers (arrowheads, oriented on the path); clip paths; linear and radial gradients; use and symbol;
    images given as data: URIs;
  - text: real text in embedded TrueType fonts (subsets, with a ToUnicode map, so it copies and searches), placed
    the way a browser places it: text-anchor over each text chunk (a tspan with its own x or y starts a chunk),
    dx/dy, dominant-baseline and alignment-baseline (central, middle, hanging, text edges), baseline-shift (sub,
    super), letter-spacing, xml:space, stroked text (the halo behind a label), font weight and style;
  - fonts: Liberation Sans, Serif and Mono (metric-compatible with Helvetica/Arial, Times and Courier, which the
    figures name, so a label is as wide as on screen), with DejaVu Sans for any character a font lacks (Greek, μ,
    superscripts and subscripts, arrows, maths operators), all bundled in static/vendor/fonts/pdf (SIL OFL and the
    Bitstream Vera licence), so every computer makes the same file;
  - not drawn: filters (the soft drop shadow of the Expressive style) and masks; everything else on the element is.

    to_pdf(svg_text, width_pt=None, height_pt=None, title=None) -> bytes    (ValueError when it can't be drawn)

The page falls back to a picture PDF when this fails (and says so).

The same drawing as EPS (POST /api/figures/eps), for journals that ask for it: to_eps() runs the same drawer over a
small PostScript writer (_EpsCanvas) instead of reportlab's canvas, so an EPS has what the PDF has, as vectors:
PostScript language level 2, a BoundingBox of the print size, lines and fills as paths, gradients as bands of flat
colour, pictures as pictures. Two things PostScript cannot hold are flattened, and the answer says how many
(X-RB-Flattened):
  - text is drawn as outlines (the glyphs' own curves from the bundled fonts): it looks the same everywhere and needs
    no font in the file, but it is no longer text to select or edit;
  - there is no transparency: a see-through fill or line is drawn solid, in the colour it has over the page; a pale
    tint (under half opaque: a shaded span, an error band) is put beneath the marks it lay over, so they still show.

    to_eps(svg_text, width_pt=None, height_pt=None, title=None) -> (bytes, how many see-through paints were made solid)
"""
from __future__ import annotations

import base64
import io
import math
import re
from pathlib import Path

from defusedxml import ElementTree as SafeET
from fastapi import APIRouter, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel

SVGNS = "http://www.w3.org/2000/svg"
XLINK = "http://www.w3.org/1999/xlink"
MAX_SVG = 15 * 1024 * 1024
MAX_ELEMENTS = 250_000

# ---------------------------------------------------------------- fonts
_FONT_FILES = {
    "RB-Sans": "LiberationSans-Regular.ttf", "RB-Sans-Bold": "LiberationSans-Bold.ttf",
    "RB-Sans-Italic": "LiberationSans-Italic.ttf", "RB-Sans-BoldItalic": "LiberationSans-BoldItalic.ttf",
    "RB-Serif": "LiberationSerif-Regular.ttf", "RB-Serif-Bold": "LiberationSerif-Bold.ttf",
    "RB-Serif-Italic": "LiberationSerif-Italic.ttf", "RB-Serif-BoldItalic": "LiberationSerif-BoldItalic.ttf",
    "RB-Mono": "LiberationMono-Regular.ttf",
    "RB-Fallback": "DejaVuSans.ttf", "RB-Fallback-Bold": "DejaVuSans-Bold.ttf",
}
_registered: dict[str, object] = {}
# x-height (em) of each kind, for dominant-baseline: middle (the browser's fonts: Helvetica/Arial .52, Times .45)
_XHEIGHT = {"sans": 0.519, "serif": 0.448, "mono": 0.53}
_SERIF = ("times", "georgia", "stix", "palatino", "garamond", "cambria", "cmu", "computer modern", "newsreader",
          "baskerville", "book antiqua", "charter", "libre caslon", "minion", "constantia", "literata", "source serif",
          "noto serif", "dejavu serif", "liberation serif", "serif")
_MONO = ("mono", "courier", "consol", "menlo", "monaco", "sfmono", "source code", "fira code", "jetbrains", "monospace")


def _fonts_dir() -> Path:
    from . import paths
    return paths.static_dir() / "vendor" / "fonts" / "pdf"


def _font(name: str):
    """The registered reportlab TTFont of this name (registered on first use)."""
    f = _registered.get(name)
    if f is None:
        from reportlab.pdfbase import pdfmetrics
        from reportlab.pdfbase.ttfonts import TTFont
        f = TTFont(name, str(_fonts_dir() / _FONT_FILES[name]))
        pdfmetrics.registerFont(f)
        _registered[name] = f
    return f


def _kind(family: str) -> str:
    """sans, serif or mono, from a CSS font-family list: the first family that says which."""
    for fam in (family or "").split(","):
        f = fam.strip().strip("'\"").lower()
        if not f:
            continue
        if any(m in f for m in _MONO):
            return "mono"
        if f in ("sans-serif", "system-ui", "ui-sans-serif", "-apple-system", "blinkmacsystemfont") or "sans" in f:
            return "sans"
        if any(s == f or f.startswith(s) for s in _SERIF):
            return "serif"
        return "sans"  # a named face we don't have (Helvetica Neue, Arial, Trebuchet, Archivo): the sans
    return "sans"


def _face(kind: str, bold: bool, italic: bool) -> str:
    if kind == "mono":
        return "RB-Mono"
    base = "RB-Serif" if kind == "serif" else "RB-Sans"
    return base + ("-BoldItalic" if bold and italic else "-Bold" if bold else "-Italic" if italic else "")


_INVISIBLE = re.compile("[​‌‍⁠﻿­]")


def _glyph_runs(text: str, face: str, bold: bool) -> list[tuple[str, str]]:
    """The text in runs of one font each: the face where it has the glyph, else DejaVu Sans (Greek, arrows, maths)."""
    main = _font(face).face.charToGlyph
    fb_name = "RB-Fallback-Bold" if bold else "RB-Fallback"
    fb = _font(fb_name).face.charToGlyph
    out: list[tuple[str, str]] = []
    for ch in text:
        o = ord(ch)
        name = face if (o in main or o < 32) else fb_name if o in fb else face
        if out and out[-1][1] == name:
            out[-1] = (out[-1][0] + ch, name)
        else:
            out.append((ch, name))
    return out


def _width(runs: list[tuple[str, str]], size: float, spacing: float) -> float:
    from reportlab.pdfbase import pdfmetrics
    w = sum(pdfmetrics.stringWidth(t, n, size) for t, n in runs)
    return w + spacing * sum(len(t) for t, _ in runs)


# ---------------------------------------------------------------- values
_NUM = re.compile(r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?")
_UNITS_PX = {"px": 1.0, "pt": 96 / 72, "pc": 16.0, "in": 96.0, "cm": 96 / 2.54, "mm": 96 / 25.4, "q": 96 / 101.6}
_COLORS: dict[str, tuple[float, float, float]] | None = None


def _length(v, ref: float = 0.0, font: float = 16.0, default: float = 0.0) -> float:
    if v is None:
        return default
    s = str(v).strip().lower()
    if not s or s in ("auto", "none", "normal"):
        return default
    m = re.match(r"^([-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:e[-+]?\d+)?)\s*(px|pt|pc|in|cm|mm|q|em|ex|rem|%)?$", s)
    if not m:
        return default
    n, u = float(m.group(1)), m.group(2) or "px"
    if u == "%":
        return n * ref / 100.0
    if u in ("em", "rem"):
        return n * font
    if u == "ex":
        return n * font * 0.5
    return n * _UNITS_PX[u]


def _numbers(s) -> list[float]:
    return [float(x) for x in _NUM.findall(str(s or ""))]


def _named() -> dict[str, tuple[float, float, float]]:
    global _COLORS
    if _COLORS is None:
        from reportlab.lib import colors as rlc
        _COLORS = {k.lower(): (c.red, c.green, c.blue) for k, c in rlc.getAllNamedColors().items()}
    return _COLORS


def _color(v: str | None, current: str | None = None):
    """(r, g, b, a) in 0..1, or None for none/transparent/unknown, or ('url', id) for a gradient."""
    if v is None:
        return None
    s = str(v).strip()
    low = s.lower()
    if not low or low in ("none", "transparent"):
        return None
    if low.startswith("url("):
        m = re.match(r"url\(\s*['\"]?#([^'\")\s]+)['\"]?\s*\)\s*(.*)$", s)
        if not m:
            return None
        return ("url", m.group(1), _color(m.group(2), current) if m.group(2).strip() else None)
    if low == "currentcolor":
        return _color(current or "#000000")
    if low.startswith("#"):
        h = low[1:]
        if len(h) in (3, 4):
            h = "".join(c * 2 for c in h)
        if len(h) not in (6, 8) or not re.fullmatch(r"[0-9a-f]+", h):
            return None
        r, g, b = (int(h[i:i + 2], 16) / 255 for i in (0, 2, 4))
        return (r, g, b, int(h[6:8], 16) / 255 if len(h) == 8 else 1.0)
    m = re.match(r"^(rgba?|hsla?)\((.*)\)$", low)
    if m:
        parts = [p for p in re.split(r"[\s,/]+", m.group(2).strip()) if p]
        if len(parts) < 3:
            return None
        def comp(p, scale):
            return float(p[:-1]) / 100 * scale if p.endswith("%") else float(p)
        try:
            if m.group(1).startswith("rgb"):
                r, g, b = (comp(p, 255) / 255 for p in parts[:3])
            else:
                hh = float(parts[0].rstrip("deg")) / 360 % 1
                ss, ll = comp(parts[1], 1), comp(parts[2], 1)
                import colorsys
                r, g, b = colorsys.hls_to_rgb(hh, ll, ss)
            a = comp(parts[3], 1) if len(parts) > 3 else 1.0
        except ValueError:
            return None
        return (max(0, min(1, r)), max(0, min(1, g)), max(0, min(1, b)), max(0, min(1, a)))
    c = _named().get(low)
    return (c[0], c[1], c[2], 1.0) if c else None


# ---------------------------------------------------------------- geometry
def _mul(a, b):
    """Affine matrices (a, b, c, d, e, f) multiplied: a then b applied after? a * b (b first, then a)."""
    return (a[0] * b[0] + a[2] * b[1], a[1] * b[0] + a[3] * b[1],
            a[0] * b[2] + a[2] * b[3], a[1] * b[2] + a[3] * b[3],
            a[0] * b[4] + a[2] * b[5] + a[4], a[1] * b[4] + a[3] * b[5] + a[5])


IDENT = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)


def _apply(m, x, y):
    return (m[0] * x + m[2] * y + m[4], m[1] * x + m[3] * y + m[5])


def _transform(s: str | None):
    m = IDENT
    if not s:
        return m
    for name, args in re.findall(r"(matrix|translate|scale|rotate|skewX|skewY)\s*\(([^)]*)\)", s[:s.rfind(")") + 1]):
        a = _numbers(args)
        if name == "matrix" and len(a) == 6:
            t = tuple(a)
        elif name == "translate" and a:
            t = (1, 0, 0, 1, a[0], a[1] if len(a) > 1 else 0)
        elif name == "scale" and a:
            t = (a[0], 0, 0, a[1] if len(a) > 1 else a[0], 0, 0)
        elif name == "rotate" and a:
            r = math.radians(a[0]); c, sn = math.cos(r), math.sin(r)
            t = (c, sn, -sn, c, 0, 0)
            if len(a) >= 3:
                t = _mul(_mul((1, 0, 0, 1, a[1], a[2]), t), (1, 0, 0, 1, -a[1], -a[2]))
        elif name == "skewX" and a:
            t = (1, 0, math.tan(math.radians(a[0])), 1, 0, 0)
        elif name == "skewY" and a:
            t = (1, math.tan(math.radians(a[0])), 0, 1, 0, 0)
        else:
            continue
        m = _mul(m, t)
    return m


def _arc(x1, y1, rx, ry, phi, large, sweep, x2, y2):
    """An SVG arc as cubic Béziers: [(c1x, c1y, c2x, c2y, x, y), ...]."""
    if rx == 0 or ry == 0 or (x1 == x2 and y1 == y2):
        return [(x1, y1, x2, y2, x2, y2)] if (x1, y1) != (x2, y2) else []
    rx, ry = abs(rx), abs(ry)
    p = math.radians(phi)
    cp, sp = math.cos(p), math.sin(p)
    dx, dy = (x1 - x2) / 2, (y1 - y2) / 2
    x1p, y1p = cp * dx + sp * dy, -sp * dx + cp * dy
    lam = (x1p * x1p) / (rx * rx) + (y1p * y1p) / (ry * ry)
    if lam > 1:
        k = math.sqrt(lam); rx *= k; ry *= k
    num = rx * rx * ry * ry - rx * rx * y1p * y1p - ry * ry * x1p * x1p
    den = rx * rx * y1p * y1p + ry * ry * x1p * x1p
    co = math.sqrt(max(0.0, num / den)) if den else 0.0
    if large == sweep:
        co = -co
    cxp, cyp = co * rx * y1p / ry, -co * ry * x1p / rx
    cx = cp * cxp - sp * cyp + (x1 + x2) / 2
    cy = sp * cxp + cp * cyp + (y1 + y2) / 2

    def ang(ux, uy, vx, vy):
        a = math.atan2(ux * vy - uy * vx, ux * vx + uy * vy)
        return a
    t1 = ang(1, 0, (x1p - cxp) / rx, (y1p - cyp) / ry)
    dt = ang((x1p - cxp) / rx, (y1p - cyp) / ry, (-x1p - cxp) / rx, (-y1p - cyp) / ry)
    if not sweep and dt > 0:
        dt -= 2 * math.pi
    elif sweep and dt < 0:
        dt += 2 * math.pi
    n = max(1, int(math.ceil(abs(dt) / (math.pi / 2) - 1e-9)))
    d = dt / n
    k = 4 / 3 * math.tan(d / 4)
    out = []
    for i in range(n):
        a1, a2 = t1 + i * d, t1 + (i + 1) * d
        c1, s1, c2, s2 = math.cos(a1), math.sin(a1), math.cos(a2), math.sin(a2)
        pts = [(c1 - k * s1, s1 + k * c1), (c2 + k * s2, s2 - k * c2), (c2, s2)]
        seg = []
        for ux, uy in pts:
            X, Y = rx * ux, ry * uy
            seg += [cp * X - sp * Y + cx, sp * X + cp * Y + cy]
        out.append(tuple(seg))
    return out


_CMD = re.compile(r"[MmZzLlHhVvCcSsQqTtAa]|[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?")


def _path(d: str):
    """SVG path data as absolute segments: ('M', x, y), ('L', x, y), ('C', x1, y1, x2, y2, x, y), ('Z',)."""
    toks = _CMD.findall(d or "")
    segs: list[tuple] = []
    i, cmd = 0, None
    x = y = sx = sy = 0.0
    lc = lq = None  # last cubic / quadratic control point (for S, T)

    def nums(n):
        nonlocal i
        if i + n > len(toks) or any(not re.match(r"[-+.\d]", t) for t in toks[i:i + n]):
            raise ValueError("bad path data")
        v = [float(t) for t in toks[i:i + n]]
        i += n
        return v

    def flag():
        # arc flags may be written without separators ("a1 1 0 00 1 1")
        nonlocal i
        t = toks[i]
        if t in ("0", "1"):
            i += 1
            return int(t)
        if re.fullmatch(r"[01]\d*(\.\d*)?", t) and t[0] in "01":
            toks[i] = t[1:]
            return int(t[0])
        raise ValueError("bad arc flag")

    while i < len(toks):
        t = toks[i]
        if re.match(r"[A-Za-z]", t):
            cmd = t
            i += 1
            if cmd in "Zz":
                segs.append(("Z",))
                x, y = sx, sy
                lc = lq = None
                continue
        elif cmd is None:
            raise ValueError("path data starts with a number")
        rel = cmd.islower()
        C = cmd.upper()
        if C == "M":
            a, b = nums(2)
            x, y = (x + a, y + b) if rel else (a, b)
            sx, sy = x, y
            segs.append(("M", x, y))
            cmd = "l" if rel else "L"
            lc = lq = None
        elif C == "L":
            a, b = nums(2)
            x, y = (x + a, y + b) if rel else (a, b)
            segs.append(("L", x, y)); lc = lq = None
        elif C == "H":
            (a,) = nums(1)
            x = x + a if rel else a
            segs.append(("L", x, y)); lc = lq = None
        elif C == "V":
            (a,) = nums(1)
            y = y + a if rel else a
            segs.append(("L", x, y)); lc = lq = None
        elif C == "C":
            v = nums(6)
            if rel:
                v = [v[0] + x, v[1] + y, v[2] + x, v[3] + y, v[4] + x, v[5] + y]
            segs.append(("C", *v)); lc = (v[2], v[3]); lq = None
            x, y = v[4], v[5]
        elif C == "S":
            v = nums(4)
            if rel:
                v = [v[0] + x, v[1] + y, v[2] + x, v[3] + y]
            c1 = (2 * x - lc[0], 2 * y - lc[1]) if lc else (x, y)
            segs.append(("C", c1[0], c1[1], v[0], v[1], v[2], v[3])); lc = (v[0], v[1]); lq = None
            x, y = v[2], v[3]
        elif C in "QT":
            if C == "Q":
                v = nums(4)
                if rel:
                    v = [v[0] + x, v[1] + y, v[2] + x, v[3] + y]
                q = (v[0], v[1]); e = (v[2], v[3])
            else:
                v = nums(2)
                e = (v[0] + x, v[1] + y) if rel else (v[0], v[1])
                q = (2 * x - lq[0], 2 * y - lq[1]) if lq else (x, y)
            segs.append(("C", x + 2 / 3 * (q[0] - x), y + 2 / 3 * (q[1] - y),
                         e[0] + 2 / 3 * (q[0] - e[0]), e[1] + 2 / 3 * (q[1] - e[1]), e[0], e[1]))
            lq, lc = q, None
            x, y = e
        elif C == "A":
            rx, ry, phi = nums(3)
            la, sw = flag(), flag()
            a, b = nums(2)
            ex, ey = (x + a, y + b) if rel else (a, b)
            for c in _arc(x, y, rx, ry, phi, la, sw, ex, ey):
                segs.append(("C", *c))
            x, y = ex, ey
            lc = lq = None
        else:
            raise ValueError("bad path command")
    return segs


def _points(s):
    v = _numbers(s)
    return [(v[k], v[k + 1]) for k in range(0, len(v) - 1, 2)]


def _ellipse(cx, cy, rx, ry):
    k = 0.5522847498
    return [("M", cx + rx, cy), ("C", cx + rx, cy + k * ry, cx + k * rx, cy + ry, cx, cy + ry),
            ("C", cx - k * rx, cy + ry, cx - rx, cy + k * ry, cx - rx, cy),
            ("C", cx - rx, cy - k * ry, cx - k * rx, cy - ry, cx, cy - ry),
            ("C", cx + k * rx, cy - ry, cx + rx, cy - k * ry, cx + rx, cy), ("Z",)]


def _rect(x, y, w, h, rx, ry):
    if w <= 0 or h <= 0:
        return []
    if rx <= 0 and ry <= 0:
        return [("M", x, y), ("L", x + w, y), ("L", x + w, y + h), ("L", x, y + h), ("Z",)]
    rx = rx if rx > 0 else ry
    ry = ry if ry > 0 else rx
    rx, ry = min(rx, w / 2), min(ry, h / 2)
    k = 0.5522847498
    return [("M", x + rx, y), ("L", x + w - rx, y),
            ("C", x + w - rx + k * rx, y, x + w, y + ry - k * ry, x + w, y + ry), ("L", x + w, y + h - ry),
            ("C", x + w, y + h - ry + k * ry, x + w - rx + k * rx, y + h, x + w - rx, y + h), ("L", x + rx, y + h),
            ("C", x + rx - k * rx, y + h, x, y + h - ry + k * ry, x, y + h - ry), ("L", x, y + ry),
            ("C", x, y + ry - k * ry, x + rx - k * rx, y, x + rx, y), ("Z",)]


def _bbox(segs):
    xs, ys = [], []
    for s in segs:
        if s[0] in "ML":
            xs.append(s[1]); ys.append(s[2])
        elif s[0] == "C":
            xs += [s[1], s[3], s[5]]; ys += [s[2], s[4], s[6]]
    if not xs:
        return (0.0, 0.0, 0.0, 0.0)
    return (min(xs), min(ys), max(xs), max(ys))


def _vertices(segs):
    """Each vertex with the directions in and out (radians), for markers: [(x, y, a_in, a_out), ...]."""
    out = []
    cur = (0.0, 0.0)
    start = (0.0, 0.0)
    start_idx = None
    for s in segs:
        if s[0] == "M":
            cur = start = (s[1], s[2])
            out.append([s[1], s[2], None, None])
            start_idx = len(out) - 1
        elif s[0] in ("L", "C", "Z"):
            if s[0] == "Z":
                end, c1, c2 = start, start, cur
            elif s[0] == "L":
                end, c1, c2 = (s[1], s[2]), (s[1], s[2]), cur
            else:
                end, c1, c2 = (s[5], s[6]), (s[1], s[2]), (s[3], s[4])
            first = c1 if c1 != cur else (c2 if s[0] == "C" and (s[3], s[4]) != cur else end)
            last = c2 if s[0] == "C" and (s[3], s[4]) != end else (c1 if s[0] == "C" and c1 != end else cur)
            a_out = math.atan2(first[1] - cur[1], first[0] - cur[0]) if first != cur else None
            a_in = math.atan2(end[1] - last[1], end[0] - last[0]) if end != last else a_out
            if out and out[-1][3] is None:
                out[-1][3] = a_out
                if out[-1][2] is None:
                    out[-1][2] = a_out
            out.append([end[0], end[1], a_in, None])
            if s[0] == "Z" and start_idx is not None:
                out[-1][3] = out[start_idx][3]
            cur = end
    for v in out:
        if v[3] is None:
            v[3] = v[2]
        if v[2] is None:
            v[2] = v[3]
    return [tuple(v) for v in out]


def _emit(p, segs, m=None):
    """Segments into a reportlab path, through matrix m (for clip paths, whose shapes carry their own transform)."""
    f = (lambda x, y: _apply(m, x, y)) if m else (lambda x, y: (x, y))
    for s in segs:
        if s[0] == "M":
            p.moveTo(*f(s[1], s[2]))
        elif s[0] == "L":
            p.lineTo(*f(s[1], s[2]))
        elif s[0] == "C":
            p.curveTo(*f(s[1], s[2]), *f(s[3], s[4]), *f(s[5], s[6]))
        else:
            p.close()


# ---------------------------------------------------------------- styles
INHERITED = {"fill", "fill-opacity", "fill-rule", "stroke", "stroke-width", "stroke-opacity", "stroke-dasharray",
             "stroke-dashoffset", "stroke-linecap", "stroke-linejoin", "stroke-miterlimit", "font-family", "font-size",
             "font-weight", "font-style", "text-anchor", "letter-spacing", "visibility", "marker-start", "marker-mid",
             "marker-end", "color", "dominant-baseline", "xml:space", "paint-order", "clip-rule"}
OWN = {"opacity", "alignment-baseline", "baseline-shift", "display", "clip-path", "stop-color", "stop-opacity",
       "transform", "filter", "mask"}
DEFAULTS = {"fill": "#000000", "fill-opacity": "1", "fill-rule": "nonzero", "stroke": "none", "stroke-width": "1",
            "stroke-opacity": "1", "stroke-dasharray": "none", "stroke-dashoffset": "0", "stroke-linecap": "butt",
            "stroke-linejoin": "miter", "stroke-miterlimit": "4", "font-family": "sans-serif", "font-size": "16",
            "font-weight": "400", "font-style": "normal", "text-anchor": "start", "letter-spacing": "normal",
            "visibility": "visible", "color": "#000000", "dominant-baseline": "auto", "xml:space": "default"}


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1] if isinstance(tag, str) else ""


def _own_props(e) -> dict[str, str]:
    """The element's presentation attributes and its style attribute (the style wins)."""
    out = {}
    for k, v in e.attrib.items():
        k = k.replace("{http://www.w3.org/XML/1998/namespace}", "xml:")
        lk = _local(k) if not k.startswith("xml:") else k
        if lk in INHERITED or lk in OWN:
            out[lk] = v
    st = e.attrib.get("style")
    if st:
        for decl in st.split(";"):
            if ":" in decl:
                k, v = decl.split(":", 1)
                k, v = k.strip().lower(), re.sub(r"(?:(?<!\s)\s+)?!important\s*$", "", v.strip())
                if k in INHERITED or k in OWN:
                    out[k] = v
    return out


def _style(parent: dict, e) -> dict:
    """The element's computed properties: the inherited ones from its parent, its own on top."""
    s = {k: v for k, v in parent.items() if k in INHERITED}
    own = _own_props(e)
    for k, v in own.items():
        if v.strip().lower() == "inherit":
            if k in parent:
                s[k] = parent[k]
            continue
        s[k] = v
    # font-size relative to the parent's
    fs = own.get("font-size")
    if fs:
        s["_fs"] = _font_size(fs, parent.get("_fs", 16.0))
    else:
        s["_fs"] = parent.get("_fs", 16.0)
    return s


_SIZE_WORDS = {"xx-small": 9, "x-small": 10, "small": 13, "medium": 16, "large": 18, "x-large": 24, "xx-large": 32}


def _font_size(v, parent_px: float) -> float:
    s = str(v).strip().lower()
    if s in _SIZE_WORDS:
        return float(_SIZE_WORDS[s])
    if s == "smaller":
        return parent_px / 1.2
    if s == "larger":
        return parent_px * 1.2
    return _length(s, ref=parent_px, font=parent_px, default=parent_px)


# ---------------------------------------------------------------- the drawing
class _Drawer:
    def __init__(self, root, c, vw: float, vh: float):
        self.root, self.c = root, c
        self.vw, self.vh = vw, vh
        self.ids = {}
        self.parent = {}
        n = 0
        for el in root.iter():
            n += 1
            if n > MAX_ELEMENTS:
                raise ValueError("the drawing is too large")
            i = el.attrib.get("id")
            if i:
                self.ids.setdefault(i, el)
            for ch in el:
                self.parent[ch] = el
        self.skipped: set[str] = set()
        self.depth = 0

    # styles of an element out of the tree (markers, gradients): from the root down to it
    def style_of(self, e) -> dict:
        chain = []
        n = e
        while n is not None:
            chain.append(n)
            n = self.parent.get(n)
        s = dict(DEFAULTS)
        s["_fs"] = 16.0
        for el in reversed(chain):
            s = _style(s, el)
        return s

    # ---- painting
    def _alpha(self, base_alpha, opacity, st_key, st):
        try:
            o = float(st.get(st_key, "1"))
        except ValueError:
            o = 1.0
        return max(0.0, min(1.0, base_alpha * o * opacity))

    def paint(self, segs, st, alpha: float, closed_hint=True):
        if not segs:
            return
        c = self.c
        fill = _color(st.get("fill"), st.get("color"))
        stroke = _color(st.get("stroke"), st.get("color"))
        sw = _length(st.get("stroke-width"), ref=math.hypot(self.vw, self.vh) / math.sqrt(2), font=st["_fs"], default=1.0)
        even = st.get("fill-rule", "nonzero").strip() == "evenodd"
        from reportlab.pdfgen.canvas import FILL_EVEN_ODD, FILL_NON_ZERO
        mode = FILL_EVEN_ODD if even else FILL_NON_ZERO
        if fill is not None and fill[0] == "url":
            self.gradient(segs, fill, st, alpha, mode)
            fill = None
        if stroke is not None and stroke[0] == "url":
            g = self.ids.get(stroke[1])
            stroke = self._grad_mean(g) if g is not None else stroke[2]
        do_fill = fill is not None and fill[3] > 0
        do_stroke = stroke is not None and stroke[3] > 0 and sw > 0
        if not (do_fill or do_stroke):
            return
        c.saveState()
        p = c.beginPath()
        _emit(p, segs)
        if do_fill:
            c.setFillColorRGB(*fill[:3])
            c.setFillAlpha(self._alpha(fill[3], alpha, "fill-opacity", st))
        if do_stroke:
            self.stroke_style(st, sw, stroke, alpha)
        c.drawPath(p, stroke=1 if do_stroke else 0, fill=1 if do_fill else 0, fillMode=mode)
        c.restoreState()

    def stroke_style(self, st, sw, stroke, alpha):
        c = self.c
        c.setStrokeColorRGB(*stroke[:3])
        c.setStrokeAlpha(self._alpha(stroke[3], alpha, "stroke-opacity", st))
        c.setLineWidth(sw)
        c.setLineCap({"butt": 0, "round": 1, "square": 2}.get(st.get("stroke-linecap", "butt").strip(), 0))
        c.setLineJoin({"miter": 0, "miter-clip": 0, "arcs": 0, "round": 1, "bevel": 2}.get(st.get("stroke-linejoin", "miter").strip(), 0))
        try:
            c.setMiterLimit(max(1.0, float(st.get("stroke-miterlimit", "4"))))
        except ValueError:
            pass
        da = st.get("stroke-dasharray", "none")
        dash = [abs(_length(x, font=st["_fs"])) for x in re.split(r"[\s,]+", da.strip())] if da and da.strip() != "none" else []
        if dash and sum(dash) > 0:
            if len(dash) % 2:
                dash = dash * 2
            c.setDash(dash, _length(st.get("stroke-dashoffset", "0"), font=st["_fs"]))
        else:
            c.setDash([], 0)

    def _stops(self, g):
        """A gradient's stops (following href to the gradient it extends): [(offset, (r, g, b, a)), ...]."""
        seen = set()
        while g is not None and not [ch for ch in g if _local(ch.tag) == "stop"]:
            href = g.attrib.get("href") or g.attrib.get(f"{{{XLINK}}}href") or ""
            if not href.startswith("#") or href in seen:
                break
            seen.add(href)
            g = self.ids.get(href[1:])
        if g is None:
            return []
        out = []
        for ch in g:
            if _local(ch.tag) != "stop":
                continue
            st = self.style_of(ch)
            off = ch.attrib.get("offset", "0").strip()
            o = float(off[:-1]) / 100 if off.endswith("%") else float(_numbers(off)[0] if _numbers(off) else 0)
            col = _color(st.get("stop-color", "#000000"), st.get("color")) or (0, 0, 0, 0)
            try:
                a = float(st.get("stop-opacity", "1"))
            except ValueError:
                a = 1.0
            out.append((max(0.0, min(1.0, o)), (col[0], col[1], col[2], col[3] * a)))
        return out

    def _grad_mean(self, g):
        st = self._stops(g)
        if not st:
            return None
        n = len(st)
        return tuple(sum(s[1][i] for s in st) / n for i in range(4))

    def gradient(self, segs, ref, st, alpha, mode):
        """A shape filled with a linear or radial gradient: clipped to the shape, the gradient painted in it."""
        from reportlab.lib.colors import Color
        g = self.ids.get(ref[1])
        stops = self._stops(g) if g is not None else []
        if not stops:
            fb = ref[2]
            if fb:
                st2 = dict(st, fill="#%02x%02x%02x" % tuple(int(v * 255) for v in fb[:3]))
                self.paint(segs, st2, alpha)
            return
        c = self.c
        x0, y0, x1, y1 = _bbox(segs)
        units = g.attrib.get("gradientUnits", "objectBoundingBox")
        gm = _transform(g.attrib.get("gradientTransform"))
        if units == "userSpaceOnUse":
            base = gm
            ref_w, ref_h = self.vw, self.vh
        else:
            base = _mul((x1 - x0, 0, 0, y1 - y0, x0, y0), gm)
            ref_w = ref_h = 1.0
        a = st.get("fill-opacity", "1")
        try:
            fo = float(a)
        except ValueError:
            fo = 1.0
        mean_a = sum(s[1][3] for s in stops) / len(stops)
        cols = [Color(s[1][0], s[1][1], s[1][2]) for s in stops]
        pos = [s[0] for s in stops]
        if len(cols) == 1:
            cols, pos = cols * 2, [0.0, 1.0]
        c.saveState()
        p = c.beginPath()
        _emit(p, segs)
        c.clipPath(p, stroke=0, fill=0, fillMode=mode)
        c.setFillAlpha(max(0.0, min(1.0, mean_a * fo * alpha)))
        c.transform(*base)
        if _local(g.tag) == "radialGradient":
            cx = _length(g.attrib.get("cx", "50%"), ref=ref_w); cy = _length(g.attrib.get("cy", "50%"), ref=ref_h)
            r = _length(g.attrib.get("r", "50%"), ref=ref_w)
            c.radialGradient(cx, cy, max(r, 1e-6), cols, pos, extend=True)
        else:
            gx0 = _length(g.attrib.get("x1", "0%"), ref=ref_w); gy0 = _length(g.attrib.get("y1", "0%"), ref=ref_h)
            gx1 = _length(g.attrib.get("x2", "100%"), ref=ref_w); gy1 = _length(g.attrib.get("y2", "0%"), ref=ref_h)
            if (gx0, gy0) == (gx1, gy1):
                gx1 += 1e-6
            c.linearGradient(gx0, gy0, gx1, gy1, cols, pos, extend=True)
        c.restoreState()

    # ---- markers
    def markers(self, segs, st, alpha):
        verts = None
        for which in ("marker-start", "marker-mid", "marker-end"):
            v = st.get(which)
            if not v or v.strip() == "none":
                continue
            m = re.match(r"url\(\s*['\"]?#([^'\")\s]+)", v.strip())
            mk = self.ids.get(m.group(1)) if m else None
            if mk is None or _local(mk.tag) != "marker":
                continue
            if verts is None:
                verts = _vertices(segs)
            if not verts:
                return
            pts = [verts[0]] if which == "marker-start" else [verts[-1]] if which == "marker-end" else verts[1:-1]
            for vx, vy, ain, aout in pts:
                self.marker(mk, vx, vy, ain, aout, which, st, alpha)

    def marker(self, mk, vx, vy, ain, aout, which, path_st, alpha):
        orient = (mk.attrib.get("orient") or "0").strip()
        if orient in ("auto", "auto-start-reverse"):
            if which == "marker-start":
                ang = aout or 0.0
                if orient == "auto-start-reverse":
                    ang += math.pi
            elif which == "marker-end":
                ang = ain or 0.0
            else:
                a1, a2 = ain or 0.0, aout or 0.0
                ang = math.atan2(math.sin(a1) + math.sin(a2), math.cos(a1) + math.cos(a2))
        else:
            n = _numbers(orient)
            ang = math.radians(n[0]) if n else 0.0
        units = (mk.attrib.get("markerUnits") or "strokeWidth").strip()
        sw = _length(path_st.get("stroke-width"), font=path_st["_fs"], default=1.0) if units == "strokeWidth" else 1.0
        mw = _length(mk.attrib.get("markerWidth", "3"), default=3.0)
        mh = _length(mk.attrib.get("markerHeight", "3"), default=3.0)
        vb = _numbers(mk.attrib.get("viewBox"))
        if len(vb) == 4 and vb[2] > 0 and vb[3] > 0:
            s = min(mw / vb[2], mh / vb[3])
            V = _mul((1, 0, 0, 1, (mw - vb[2] * s) / 2, (mh - vb[3] * s) / 2), _mul((s, 0, 0, s, 0, 0), (1, 0, 0, 1, -vb[0], -vb[1])))
        else:
            V = IDENT
        rx = _length(mk.attrib.get("refX", "0")); ry = _length(mk.attrib.get("refY", "0"))
        refp = _apply(V, rx, ry)
        T = _mul((1, 0, 0, 1, vx, vy), _mul((math.cos(ang), math.sin(ang), -math.sin(ang), math.cos(ang), 0, 0),
                                              _mul((sw, 0, 0, sw, 0, 0), _mul((1, 0, 0, 1, -refp[0], -refp[1]), V))))
        c = self.c
        c.saveState()
        c.transform(*T)
        st = self.style_of(mk)
        for ch in mk:
            self.draw(ch, st, alpha)
        c.restoreState()

    # ---- clip paths
    def clip(self, ref: str, st):
        m = re.match(r"url\(\s*['\"]?#([^'\")\s]+)", ref.strip())
        cp = self.ids.get(m.group(1)) if m else None
        if cp is None or _local(cp.tag) != "clipPath":
            return
        from reportlab.pdfgen.canvas import FILL_EVEN_ODD, FILL_NON_ZERO
        base = _transform(cp.attrib.get("transform"))
        p = self.c.beginPath()
        any_shape = False
        even = False
        for ch in cp.iter():
            if ch is cp:
                continue
            segs = self.geometry(ch)
            if not segs:
                continue
            # the shape's own transforms, up to the clipPath
            mtx = IDENT
            n = ch
            while n is not None and n is not cp:
                mtx = _mul(_transform(n.attrib.get("transform")), mtx)
                n = self.parent.get(n)
            _emit(p, segs, _mul(base, mtx))
            any_shape = True
            even = even or (_own_props(ch).get("clip-rule", "").strip() == "evenodd")
        if any_shape:
            self.c.clipPath(p, stroke=0, fill=0, fillMode=FILL_EVEN_ODD if even else FILL_NON_ZERO)
        else:
            # an empty clip path shows nothing
            q = self.c.beginPath(); q.rect(0, 0, 0, 0)
            self.c.clipPath(q, stroke=0, fill=0)

    # ---- shapes
    def geometry(self, e):
        t = _local(e.tag)
        a = e.attrib
        L = lambda k, ref, d=0.0: _length(a.get(k), ref=ref, default=d)
        if t == "path":
            try:
                return _path(a.get("d", ""))
            except (ValueError, IndexError):
                self.skipped.add("bad path data")
                return []
        if t == "rect":
            w, h = L("width", self.vw), L("height", self.vh)
            rx_a, ry_a = a.get("rx"), a.get("ry")
            rx = L("rx", self.vw) if rx_a not in (None, "auto") else None
            ry = L("ry", self.vh) if ry_a not in (None, "auto") else None
            rx = rx if rx is not None else (ry or 0.0)
            ry = ry if ry is not None else rx
            return _rect(L("x", self.vw), L("y", self.vh), w, h, rx, ry)
        if t == "circle":
            r = L("r", math.hypot(self.vw, self.vh) / math.sqrt(2))
            return _ellipse(L("cx", self.vw), L("cy", self.vh), r, r) if r > 0 else []
        if t == "ellipse":
            rx, ry = L("rx", self.vw), L("ry", self.vh)
            return _ellipse(L("cx", self.vw), L("cy", self.vh), rx, ry) if rx > 0 and ry > 0 else []
        if t == "line":
            return [("M", L("x1", self.vw), L("y1", self.vh)), ("L", L("x2", self.vw), L("y2", self.vh))]
        if t in ("polyline", "polygon"):
            pts = _points(a.get("points"))
            if not pts:
                return []
            segs = [("M", *pts[0])] + [("L", *p) for p in pts[1:]]
            return segs + [("Z",)] if t == "polygon" else segs
        return []

    # ---- walking the tree
    def draw(self, e, parent_st, alpha):
        t = _local(e.tag)
        if t in ("defs", "title", "desc", "metadata", "style", "script", "marker", "clipPath", "mask", "symbol",
                 "linearGradient", "radialGradient", "filter", "pattern", "foreignObject", "stop") or not t:
            if t in ("foreignObject",):
                self.skipped.add("HTML labels")
            return
        st = _style(parent_st, e)
        if st.get("display", "").strip() == "none":
            return
        self.depth += 1
        if self.depth > 200:
            self.depth -= 1
            raise ValueError("the drawing is nested too deeply")
        try:
            try:
                op = float(st.get("opacity", "1"))
            except ValueError:
                op = 1.0
            a2 = alpha * max(0.0, min(1.0, op))
            if a2 <= 0:
                return
            shadow = self.drop_shadow(st.get("filter", "none"))
            if st.get("mask", "none").strip() not in ("", "none"):
                self.skipped.add("masks")
            c = self.c
            c.saveState()
            m = _transform(e.attrib.get("transform"))
            if m != IDENT:
                c.transform(*m)
            cp = st.get("clip-path")
            if cp and cp.strip() != "none":
                self.clip(cp, st)
            if t in ("g", "a", "switch"):
                for ch in e:
                    self.draw(ch, st, a2)
            elif t == "svg":
                self.nested_svg(e, st, a2)
            elif t == "use":
                self.use(e, st, a2)
            elif t == "text":
                if st.get("visibility", "visible").strip() not in ("hidden", "collapse"):
                    self.text(e, st, a2)
            elif t == "image":
                self.image(e, a2)
            else:
                segs = self.geometry(e)
                if segs and st.get("visibility", "visible").strip() not in ("hidden", "collapse"):
                    if shadow:
                        self.paint_shadow(segs, shadow, a2)
                    self.paint(segs, st, a2)
                    if t in ("path", "line", "polyline", "polygon"):
                        self.markers(segs, st, a2)
            c.restoreState()
        finally:
            self.depth -= 1

    def drop_shadow(self, ref: str):
        """A filter that is a drop shadow (feDropShadow, or feOffset with feGaussianBlur): (dx, dy, blur, rgba); other
        filters aren't drawn (a PDF has no blur)."""
        if not ref or ref.strip() in ("", "none"):
            return None
        m = re.match(r"url\(\s*['\"]?#([^'\")\s]+)", ref.strip())
        f = self.ids.get(m.group(1)) if m else None
        if f is None or _local(f.tag) != "filter":
            self.skipped.add("filters")
            return None
        prims = {_local(ch.tag): ch for ch in f}
        ds = prims.get("feDropShadow")
        if ds is not None:
            dx, dy = _length(ds.attrib.get("dx", "2"), default=2.0), _length(ds.attrib.get("dy", "2"), default=2.0)
            blur = (_numbers(ds.attrib.get("stdDeviation", "2")) or [2.0])[0]
            col = _color(ds.attrib.get("flood-color", "black")) or (0, 0, 0, 1)
            try:
                op = float(ds.attrib.get("flood-opacity", "1"))
            except ValueError:
                op = 1.0
            return (dx, dy, blur, (col[0], col[1], col[2], col[3] * op))
        off, gb = prims.get("feOffset"), prims.get("feGaussianBlur")
        if off is not None or gb is not None:
            dx = _length(off.attrib.get("dx", "0")) if off is not None else 0.0
            dy = _length(off.attrib.get("dy", "0")) if off is not None else 0.0
            blur = (_numbers(gb.attrib.get("stdDeviation", "0")) or [0.0])[0] if gb is not None else 0.0
            fl = prims.get("feFlood")
            col = _color(fl.attrib.get("flood-color", "black")) if fl is not None else (0, 0, 0, 1)
            col = col or (0, 0, 0, 1)
            op = 0.35
            if fl is not None:
                try:
                    op = float(fl.attrib.get("flood-opacity", "1"))
                except ValueError:
                    pass
            return (dx, dy, blur, (col[0], col[1], col[2], col[3] * op))
        self.skipped.add("filters")
        return None

    def paint_shadow(self, segs, shadow, alpha):
        """A soft drop shadow without blur: the shape, offset, in the shadow colour, faded out in a few rings."""
        dx, dy, blur, col = shadow
        c = self.c
        base = col[3] * alpha
        if base <= 0:
            return
        c.saveState()
        c.translate(dx, dy)
        c.setFillColorRGB(*col[:3])
        c.setStrokeColorRGB(*col[:3])
        c.setLineJoin(1)
        rings = 4 if blur > 0 else 0
        for k in range(rings, 0, -1):
            p = c.beginPath(); _emit(p, segs)
            c.setLineWidth(2 * blur * k / rings)
            c.setStrokeAlpha(min(1.0, base * 0.2))
            c.drawPath(p, stroke=1, fill=0)
        p = c.beginPath(); _emit(p, segs)
        c.setFillAlpha(min(1.0, base * (0.5 if blur > 0 else 0.6)))
        c.drawPath(p, stroke=0, fill=1)
        c.restoreState()

    def nested_svg(self, e, st, alpha):
        x, y = _length(e.attrib.get("x"), ref=self.vw), _length(e.attrib.get("y"), ref=self.vh)
        w = _length(e.attrib.get("width", "100%"), ref=self.vw, default=self.vw)
        h = _length(e.attrib.get("height", "100%"), ref=self.vh, default=self.vh)
        c = self.c
        c.translate(x, y)
        vb = _numbers(e.attrib.get("viewBox"))
        if len(vb) == 4 and vb[2] > 0 and vb[3] > 0:
            s = min(w / vb[2], h / vb[3])
            c.translate((w - vb[2] * s) / 2, (h - vb[3] * s) / 2)
            c.scale(s, s)
            c.translate(-vb[0], -vb[1])
        for ch in e:
            self.draw(ch, st, alpha)

    def use(self, e, st, alpha):
        href = e.attrib.get("href") or e.attrib.get(f"{{{XLINK}}}href") or ""
        ref = self.ids.get(href[1:]) if href.startswith("#") else None
        if ref is None or ref is e:
            return
        c = self.c
        c.translate(_length(e.attrib.get("x"), ref=self.vw), _length(e.attrib.get("y"), ref=self.vh))
        if _local(ref.tag) == "symbol":
            vb = _numbers(ref.attrib.get("viewBox"))
            w = _length(e.attrib.get("width") or ref.attrib.get("width"), ref=self.vw, default=0)
            h = _length(e.attrib.get("height") or ref.attrib.get("height"), ref=self.vh, default=0)
            if len(vb) == 4 and vb[2] > 0 and vb[3] > 0 and w > 0 and h > 0:
                s = min(w / vb[2], h / vb[3])
                c.translate((w - vb[2] * s) / 2, (h - vb[3] * s) / 2)
                c.scale(s, s)
                c.translate(-vb[0], -vb[1])
            sst = _style(st, ref)
            for ch in ref:
                self.draw(ch, sst, alpha)
        else:
            self.draw(ref, st, alpha)

    def image(self, e, alpha):
        href = e.attrib.get("href") or e.attrib.get(f"{{{XLINK}}}href") or ""
        m = re.match(r"data:image/(png|jpe?g|gif);base64,(.*)$", href.strip(), re.S)
        if not m:
            self.skipped.add("images not inside the file")
            return
        from reportlab.lib.utils import ImageReader
        try:
            img = ImageReader(io.BytesIO(base64.b64decode(re.sub(r"\s+", "", m.group(2)))))
        except Exception:  # noqa: BLE001
            self.skipped.add("an image that could not be read")
            return
        x, y = _length(e.attrib.get("x"), ref=self.vw), _length(e.attrib.get("y"), ref=self.vh)
        iw, ih = img.getSize()
        w = _length(e.attrib.get("width"), ref=self.vw, default=iw)
        h = _length(e.attrib.get("height"), ref=self.vh, default=ih)
        par = (e.attrib.get("preserveAspectRatio") or "xMidYMid meet").strip()
        dx = dy = 0.0
        if par != "none" and iw and ih:
            s = min(w / iw, h / ih) if "slice" not in par else max(w / iw, h / ih)
            dx, dy = (w - iw * s) / 2, (h - ih * s) / 2
            w, h = iw * s, ih * s
        c = self.c
        c.saveState()
        if alpha < 1:
            c.setFillAlpha(alpha)
        c.translate(x + dx, y + dy + h)
        c.scale(1, -1)
        c.drawImage(img, 0, 0, w, h, mask="auto")
        c.restoreState()

    # ---- text
    def text(self, e, st, alpha):
        """A <text> and its <tspan>s as real text: chunks laid out, anchored and placed on their baselines."""
        runs: list[dict] = []
        self._collect(e, st, runs, top=True)
        if not runs:
            return
        self._whitespace(runs)
        # chunks: a run with an absolute x or y starts one
        chunks: list[list[dict]] = []
        for r in runs:
            if not chunks or r["x"] is not None or r["y"] is not None:
                chunks.append([r])
            else:
                chunks[-1].append(r)
        px = py = 0.0
        for ch in chunks:
            first = ch[0]
            if first["x"] is not None:
                px = first["x"]
            if first["y"] is not None:
                py = first["y"]
            # widths (dx inside the chunk counts)
            widths = []
            total = 0.0
            for i, r in enumerate(ch):
                w = _width(r["glyphs"], r["size"], r["spacing"]) if r["glyphs"] else 0.0
                widths.append(w)
                total += w + (r["dx"] if i else 0.0)
            anchor = first["anchor"]
            if anchor == "middle":
                px -= total / 2
            elif anchor == "end":
                px -= total
            for i, r in enumerate(ch):
                if i:
                    px += r["dx"]
                    py += r["dy"]
                else:
                    px += r["dx"]
                    py += r["dy"]
                if r["glyphs"]:
                    self._draw_run(r, px, py + r["shift"], alpha)
                px += widths[i]

    def _collect(self, e, st, runs, top=False):
        """The runs of a text element in order: [{text, x, y, dx, dy, style...}]; tspans recursively."""
        if not top:
            st = _style(st, e)
            if st.get("display", "").strip() == "none":
                return
        a = e.attrib
        size = st["_fs"]
        lens = lambda v, ref: [_length(t, ref=ref, font=size) for t in re.split(r"[\s,]+", v.strip()) if t] if v is not None and v.strip() else None
        xs, ys = lens(a.get("x"), self.vw), lens(a.get("y"), self.vh)
        dxs, dys = _numbers(a.get("dx")), _numbers(a.get("dy"))
        first = lambda v: re.split(r"[\s,]+", v.strip())[0] if v and v.strip() else None
        dx0 = _length(first(a.get("dx")), font=size) if dxs else 0.0
        dy0 = _length(first(a.get("dy")), font=size) if dys else 0.0
        pending = {"x": xs[0] if xs else None, "y": ys[0] if ys else None, "dx": dx0, "dy": dy0}

        def add(text, s):
            nonlocal pending
            if text is None or text == "":
                return
            runs.append(self._run(text, s, pending))
            pending = {"x": None, "y": None, "dx": 0.0, "dy": 0.0}

        add(e.text, st)
        for ch in e:
            t = _local(ch.tag)
            if t in ("tspan", "a", "textPath"):
                before = len(runs)
                sub: list[dict] = []
                self._collect(ch, st, sub)
                if sub and (pending["x"] is not None or pending["y"] is not None or pending["dx"] or pending["dy"]):
                    f = sub[0]
                    if f["x"] is None:
                        f["x"] = pending["x"]
                    if f["y"] is None:
                        f["y"] = pending["y"]
                    f["dx"] += pending["dx"]; f["dy"] += pending["dy"]
                    pending = {"x": None, "y": None, "dx": 0.0, "dy": 0.0}
                runs.extend(sub)
                del before
            add(ch.tail, st)

    def _run(self, text, st, pos):
        size = st["_fs"]
        kind = _kind(st.get("font-family", "sans-serif"))
        w = str(st.get("font-weight", "400")).strip().lower()
        bold = w in ("bold", "bolder") or (w.isdigit() and int(w) >= 600)
        italic = str(st.get("font-style", "normal")).strip().lower() in ("italic", "oblique")
        face = _face(kind, bold, italic)
        ls = st.get("letter-spacing", "normal")
        spacing = _length(ls, font=size) if ls and ls.strip() != "normal" else 0.0
        # where the baseline sits relative to y (y down): dominant-baseline, or the run's own alignment-baseline
        base = (st.get("alignment-baseline") or "auto").strip().lower()
        if base in ("auto", "baseline", "inherit", ""):
            base = (st.get("dominant-baseline") or "auto").strip().lower()
        f = _font(face).face
        asc, desc = f.ascent / 1000.0, abs(f.descent) / 1000.0
        xh = _XHEIGHT[kind]
        shift = {"central": (asc - desc) / 2, "middle": xh / 2, "mathematical": xh / 2, "hanging": asc * 0.8,
                 "text-before-edge": asc, "text-top": asc, "before-edge": asc,
                 "text-after-edge": -desc, "text-bottom": -desc, "after-edge": -desc, "ideographic": -desc}.get(base, 0.0) * size
        bs = (st.get("baseline-shift") or "").strip().lower()
        if bs == "super":
            shift -= 0.33 * size
        elif bs == "sub":
            shift += 0.2 * size
        elif bs and bs != "baseline":
            shift -= _length(bs, ref=size, font=size)
        fill = _color(st.get("fill"), st.get("color"))
        if fill is not None and fill[0] == "url":
            g = self.ids.get(fill[1])
            fill = self._grad_mean(g) if g is not None else fill[2]
        stroke = _color(st.get("stroke"), st.get("color"))
        if stroke is not None and stroke[0] == "url":
            g = self.ids.get(stroke[1])
            stroke = self._grad_mean(g) if g is not None else stroke[2]
        return {"text": text, "x": pos["x"], "y": pos["y"], "dx": pos["dx"], "dy": pos["dy"], "size": size,
                "face": face, "bold": bold, "spacing": spacing, "anchor": (st.get("text-anchor") or "start").strip(),
                "shift": shift, "fill": fill, "stroke": stroke, "st": st,
                "preserve": (st.get("xml:space") or "default").strip() == "preserve", "glyphs": None}

    def _whitespace(self, runs):
        """SVG's white space: newlines dropped, tabs as spaces, runs of spaces as one (unless xml:space="preserve"),
        and the text element's leading and trailing spaces dropped; then the runs split into one font each."""
        prev_space = True  # leading spaces of the text go
        for r in runs:
            t = _INVISIBLE.sub("", r["text"])
            if r["preserve"]:
                t = re.sub(r"[\n\r\t]", " ", t)
            else:
                t = re.sub(r"[\n\r]", "", t).replace("\t", " ")
                t = re.sub(r" +", " ", t)
                if prev_space and t.startswith(" "):
                    t = t[1:]
            if t:
                prev_space = t.endswith(" ")
            r["text"] = t
        for r in reversed(runs):
            if r["preserve"]:
                break
            stripped = r["text"].rstrip(" ")
            r["text"] = stripped
            if stripped:
                break
        for r in runs:
            r["glyphs"] = _glyph_runs(r["text"], r["face"], r["bold"]) if r["text"] else []

    def _draw_run(self, r, x, y, alpha):
        fill, stroke = r["fill"], r["stroke"]
        st = r["st"]
        sw = _length(st.get("stroke-width"), font=r["size"], default=1.0)
        do_fill = fill is not None and fill[3] > 0
        do_stroke = stroke is not None and stroke[3] > 0 and sw > 0
        if not (do_fill or do_stroke):
            return
        c = self.c
        c.saveState()
        c.translate(x, y)
        c.scale(1, -1)
        if do_fill:
            c.setFillColorRGB(*fill[:3])
            c.setFillAlpha(self._alpha(fill[3], alpha, "fill-opacity", st))
        if do_stroke:
            self.stroke_style(st, sw, stroke, alpha)
        mode = 2 if (do_fill and do_stroke) else 1 if do_stroke else 0
        # paint-order: stroke first (a halo under its own fill): two passes
        po = (st.get("paint-order") or "normal").strip().lower()
        passes = [1, 0] if (mode == 2 and po.startswith("stroke")) else [mode]
        for md in passes:
            # one text object, the font switched inside it where a character needs the fallback: readers then see
            # "10⁻¹⁷" as one word (separate strings came out as "10", "⁻", "¹⁷" on three lines when copied)
            t = c.beginText(0, 0)
            t.setTextRenderMode(md)
            if r["spacing"]:
                t.setCharSpace(r["spacing"])
            for text, name in r["glyphs"]:
                t.setFont(name, r["size"])
                t.textOut(text)
            c.drawText(t)
        c.restoreState()


def _page_size(root, width_pt, height_pt):
    """The page in points, and the viewBox (or the drawing's own size) it shows."""
    vb = _numbers(root.attrib.get("viewBox"))
    w_attr, h_attr = root.attrib.get("width"), root.attrib.get("height")
    w_px = _length(w_attr, default=0.0) if w_attr and not str(w_attr).strip().endswith("%") else 0.0
    h_px = _length(h_attr, default=0.0) if h_attr and not str(h_attr).strip().endswith("%") else 0.0
    if len(vb) == 4 and vb[2] > 0 and vb[3] > 0:
        if not w_px and not h_px:
            w_px, h_px = vb[2], vb[3]
        elif not h_px:
            h_px = w_px * vb[3] / vb[2]
        elif not w_px:
            w_px = h_px * vb[2] / vb[3]
    else:
        if not (w_px and h_px):
            raise ValueError("the drawing has no size")
        vb = [0.0, 0.0, w_px, h_px]
    W = float(width_pt) if width_pt else w_px * 0.75
    H = float(height_pt) if height_pt else h_px * 0.75
    if not (W > 0 and H > 0) or W > 14400 or H > 14400:
        raise ValueError("the page size is out of range")
    return W, H, vb


def _root_of(svg_text: str):
    """The SVG's root element (ValueError when it is not a drawing that can be read)."""
    if not svg_text or len(svg_text) > MAX_SVG:
        raise ValueError("no drawing, or one too large")
    text = re.sub(r"^\s*<\?xml[^>]*>\s*", "", svg_text)
    text = re.sub(r"<!DOCTYPE[^>]*>", "", text, flags=re.I)
    try:
        root = SafeET.fromstring(text)
    except Exception as e:  # noqa: BLE001
        raise ValueError(f"not a well-formed SVG: {e}") from e
    if _local(root.tag) != "svg":
        raise ValueError("not an SVG drawing")
    return root


def _title_of(root, title: str | None) -> str:
    if title:
        return title
    tt = next((el for el in root if _local(el.tag) == "title"), None)
    return (tt.text or "").strip() if tt is not None else ""


def _draw_on(c, root, W: float, H: float, vb) -> None:
    """The drawing on a canvas of W x H points whose y goes up (a PDF page, an EPS): flipped, then the viewBox fitted
    to the page (xMidYMid meet)."""
    c.translate(0, H)
    c.scale(1, -1)
    par = (root.attrib.get("preserveAspectRatio") or "xMidYMid meet").strip()
    sx, sy = W / vb[2], H / vb[3]
    if par.startswith("none"):
        c.scale(sx, sy)
    else:
        s = max(sx, sy) if "slice" in par else min(sx, sy)
        c.translate((W - vb[2] * s) / 2, (H - vb[3] * s) / 2)
        c.scale(s, s)
    c.translate(-vb[0], -vb[1])
    d = _Drawer(root, c, vb[2], vb[3])
    st = _style(dict(DEFAULTS, _fs=16.0), root)
    try:
        op = float(st.get("opacity", "1"))
    except ValueError:
        op = 1.0
    for ch in root:
        d.draw(ch, st, max(0.0, min(1.0, op)))


def to_pdf(svg_text: str, width_pt: float | None = None, height_pt: float | None = None, title: str | None = None) -> bytes:
    """A standalone SVG (static/figexport.js) as a one-page vector PDF of width_pt x height_pt (default: the
    drawing's own width and height, 96 px to the inch). Raises ValueError when it can't be drawn."""
    root = _root_of(svg_text)
    W, H, vb = _page_size(root, width_pt, height_pt)
    from reportlab.pdfgen import canvas as rl_canvas
    buf = io.BytesIO()
    _font("RB-Sans")
    # started on an embedded font: reportlab's default (Helvetica, not embedded) would be listed in the page's
    # resources, and journal checkers (IEEE PDF eXpress, PDF/X) reject a PDF naming a font it doesn't embed
    c = rl_canvas.Canvas(buf, pagesize=(W, H), pageCompression=1, invariant=1, initialFontName="RB-Sans", initialFontSize=10)
    c.setCreator("research_brain")
    c.setProducer("research_brain")
    t = _title_of(root, title)
    if t:
        c.setTitle(t[:200])
    _draw_on(c, root, W, H, vb)
    c.showPage()
    c.save()
    return buf.getvalue()


# ---------------------------------------------------------------- EPS
class _Outlines:
    """The glyph outlines of a TrueType font file (its glyf table), for text drawn as curves."""

    def __init__(self, path: Path):
        import struct
        self._u = struct.unpack_from
        d = self.d = path.read_bytes()
        n = self._u(">H", d, 4)[0]
        self.tab = {}
        for i in range(n):
            tag, _, off, ln = self._u(">4sIII", d, 12 + 16 * i)
            self.tab[tag.decode("latin-1")] = (off, ln)
        head = self.tab["head"][0]
        self.upm = self._u(">H", d, head + 18)[0]
        long_loca = self._u(">h", d, head + 50)[0] == 1
        self.n = self._u(">H", d, self.tab["maxp"][0] + 4)[0]
        lo = self.tab["loca"][0]
        if long_loca:
            self.loca = self._u(f">{self.n + 1}I", d, lo)
        else:
            self.loca = tuple(2 * v for v in self._u(f">{self.n + 1}H", d, lo))
        self.glyf = self.tab["glyf"][0]
        self.cache: dict[int, list] = {}

    def contours(self, gid: int, depth: int = 0) -> list:
        """The glyph's contours in font units: [[(x, y, on_curve), ...], ...]."""
        if gid in self.cache:
            return self.cache[gid]
        out: list = []
        if 0 <= gid < self.n and self.loca[gid + 1] > self.loca[gid] and depth < 8:
            d, u, at = self.d, self._u, self.glyf + self.loca[gid]
            nc = u(">h", d, at)[0]
            at += 10
            if nc >= 0:
                ends = u(f">{nc}H", d, at) if nc else ()
                at += 2 * nc
                at += 2 + u(">H", d, at)[0]  # the instructions
                npts = ends[-1] + 1 if ends else 0
                flags = []
                while len(flags) < npts:
                    f = d[at]; at += 1
                    flags.append(f)
                    if f & 8:
                        r = d[at]; at += 1
                        flags.extend([f] * r)
                flags = flags[:npts]
                xs, ys = [], []
                for coords, short, same in ((xs, 2, 16), (ys, 4, 32)):
                    v = 0
                    for f in flags:
                        if f & short:
                            dv = d[at]; at += 1
                            v += dv if f & same else -dv
                        elif not f & same:
                            v += u(">h", d, at)[0]; at += 2
                        coords.append(v)
                start = 0
                for e in ends:
                    out.append([(xs[i], ys[i], bool(flags[i] & 1)) for i in range(start, e + 1)])
                    start = e + 1
            else:
                while True:
                    fl, sub = u(">HH", d, at)
                    at += 4
                    if fl & 1:
                        a1, a2 = u(">hh", d, at); at += 4
                    else:
                        a1, a2 = u(">bb", d, at); at += 2
                    dx, dy = (a1, a2) if fl & 2 else (0, 0)
                    m = (1.0, 0.0, 0.0, 1.0)
                    if fl & 8:
                        k = u(">h", d, at)[0] / 16384; at += 2
                        m = (k, 0.0, 0.0, k)
                    elif fl & 0x40:
                        kx, ky = u(">hh", d, at); at += 4
                        m = (kx / 16384, 0.0, 0.0, ky / 16384)
                    elif fl & 0x80:
                        m = tuple(v / 16384 for v in u(">hhhh", d, at)); at += 8
                    for cont in self.contours(sub, depth + 1):
                        out.append([(m[0] * x + m[2] * y + dx, m[1] * x + m[3] * y + dy, on) for x, y, on in cont])
                    if not fl & 0x20:
                        break
        self.cache[gid] = out
        return out

    def path(self, gid: int) -> list:
        """The glyph as path segments in font units: ('M', x, y), ('L', x, y), ('C', six numbers), ('Z',)."""
        segs: list = []
        for cont in self.contours(gid):
            if len(cont) < 2:
                continue
            pts = list(cont)
            # started on a point of the curve (the middle of two control points when the contour has none first)
            if not pts[0][2]:
                if pts[-1][2]:
                    pts = [pts[-1]] + pts[:-1]
                else:
                    pts = [((pts[0][0] + pts[-1][0]) / 2, (pts[0][1] + pts[-1][1]) / 2, True)] + pts
            x0, y0 = pts[0][0], pts[0][1]
            segs.append(("M", x0, y0))
            px, py = x0, y0
            ctrl = None
            for x, y, on in pts[1:] + [pts[0]]:
                if on:
                    if ctrl is None:
                        segs.append(("L", x, y))
                    else:
                        segs.append(("C", px + 2 / 3 * (ctrl[0] - px), py + 2 / 3 * (ctrl[1] - py),
                                     x + 2 / 3 * (ctrl[0] - x), y + 2 / 3 * (ctrl[1] - y), x, y))
                        ctrl = None
                    px, py = x, y
                elif ctrl is None:
                    ctrl = (x, y)
                else:  # two control points in a row: a point of the curve halfway between them
                    mx, my = (ctrl[0] + x) / 2, (ctrl[1] + y) / 2
                    segs.append(("C", px + 2 / 3 * (ctrl[0] - px), py + 2 / 3 * (ctrl[1] - py),
                                 mx + 2 / 3 * (ctrl[0] - mx), my + 2 / 3 * (ctrl[1] - my), mx, my))
                    px, py = mx, my
                    ctrl = (x, y)
            segs.append(("Z",))
        return segs


_outlines: dict[str, _Outlines] = {}


def _outline_font(name: str) -> _Outlines:
    f = _outlines.get(name)
    if f is None:
        f = _outlines[name] = _Outlines(_fonts_dir() / _FONT_FILES[name])
    return f


def _n(v: float) -> str:
    """A number as PostScript writes it: three decimals at most, no trailing zeros."""
    s = f"{v:.3f}".rstrip("0").rstrip(".")
    return "0" if s in ("-0", "") else s


class _EpsPath:
    def __init__(self):
        self.segs: list = []

    def moveTo(self, x, y):
        self.segs.append(("M", x, y))

    def lineTo(self, x, y):
        self.segs.append(("L", x, y))

    def curveTo(self, x1, y1, x2, y2, x3, y3):
        self.segs.append(("C", x1, y1, x2, y2, x3, y3))

    def close(self):
        self.segs.append(("Z",))

    def rect(self, x, y, w, h):
        self.segs += [("M", x, y), ("L", x + w, y), ("L", x + w, y + h), ("L", x, y + h), ("Z",)]


class _EpsText:
    def __init__(self):
        self.mode, self.spacing, self.runs, self.font = 0, 0.0, [], None

    def setTextRenderMode(self, m):
        self.mode = m

    def setCharSpace(self, s):
        self.spacing = s

    def setFont(self, name, size):
        self.font = (name, size)

    def textOut(self, text):
        self.runs.append((text, self.font[0], self.font[1]))


def _ps_path(segs, m) -> tuple[str, tuple[float, float, float, float] | None, bool]:
    """Path segments through matrix m as PostScript, with its bounding box and whether it is a plain upright box."""
    out, xs, ys = [], [], []
    for sg in segs:
        if sg[0] == "Z":
            out.append("h")
            continue
        pts = [_apply(m, sg[i], sg[i + 1]) for i in range(1, len(sg), 2)]
        for x, y in pts:
            xs.append(x); ys.append(y)
        out.append(" ".join(_n(v) for pt in pts for v in pt) + {"M": " m", "L": " l", "C": " c"}[sg[0]])
    box = (min(xs), min(ys), max(xs), max(ys)) if xs else None
    kinds = [sg[0] for sg in segs if sg[0] != "Z"]
    upright = bool(box) and kinds in (["M", "L", "L", "L"], ["M", "L", "L", "L", "L"]) and all(
        min(abs(x - box[0]), abs(x - box[2])) < 0.01 and min(abs(y - box[1]), abs(y - box[3])) < 0.01 for x, y in zip(xs, ys))
    return " ".join(out), box, upright


class _EpsCanvas:
    """What the drawer (_Drawer) asks of reportlab's canvas, written as PostScript instead. The transform is kept
    here, so every path is written in the page's own points; what is painted is kept as a list (so a pale tint can be
    put under the marks it lay over) and written at the end, with its clip paths."""
    PROLOG = ("/m{moveto}bind def /l{lineto}bind def /c{curveto}bind def /h{closepath}bind def /n{newpath}bind def\n"
              "/f{fill}bind def /e{eofill}bind def /S{stroke}bind def /rg{setrgbcolor}bind def /w{setlinewidth}bind def\n"
              "/J{setlinecap}bind def /j{setlinejoin}bind def /M{setmiterlimit}bind def /d{setdash}bind def\n"
              "/q{gsave}bind def /Q{grestore}bind def /W{clip n}bind def /We{eoclip n}bind def\n"
              "/gl{exch matrix currentmatrix 3 1 roll concat exec setmatrix}bind def\n")

    def __init__(self, W: float, H: float):
        self.W, self.H = W, H
        self.ctm = IDENT
        self.gs = {"fill": (0.0, 0.0, 0.0), "fa": 1.0, "stroke": (0.0, 0.0, 0.0), "sa": 1.0, "lw": 1.0, "cap": 0, "join": 0,
                   "miter": 10.0, "dash": ((), 0.0), "clip": ()}
        self.stack: list = []
        self.items: list = []   # {"body", "clip", "box", "cover" (the colour of an opaque upright box, else None), "under"}
        self.clips: list = []   # (PostScript, bounding box)
        self.glyphs: dict = {}  # (font, glyph) -> its procedure's name
        self.defs: list = []
        self.flattened = 0

    # ---- state
    def saveState(self):
        self.stack.append((self.ctm, dict(self.gs)))

    def restoreState(self):
        self.ctm, self.gs = self.stack.pop()

    def transform(self, a, b, c, d, e, f):
        self.ctm = _mul(self.ctm, (a, b, c, d, e, f))

    def translate(self, x, y):
        self.transform(1, 0, 0, 1, x, y)

    def scale(self, x, y):
        self.transform(x, 0, 0, y, 0, 0)

    def setFillColorRGB(self, r, g, b):
        self.gs["fill"] = (r, g, b)

    def setStrokeColorRGB(self, r, g, b):
        self.gs["stroke"] = (r, g, b)

    def setFillAlpha(self, a):
        self.gs["fa"] = a

    def setStrokeAlpha(self, a):
        self.gs["sa"] = a

    def setLineWidth(self, w):
        self.gs["lw"] = w

    def setLineCap(self, v):
        self.gs["cap"] = v

    def setLineJoin(self, v):
        self.gs["join"] = v

    def setMiterLimit(self, v):
        self.gs["miter"] = v

    def setDash(self, array=(), phase=0):
        self.gs["dash"] = (tuple(array or ()), phase)

    def beginPath(self):
        return _EpsPath()

    def beginText(self, x=0, y=0):
        return _EpsText()

    # ---- painting
    def _scale(self) -> float:
        m = self.ctm
        return math.sqrt(abs(m[0] * m[3] - m[1] * m[2]))

    def _solid(self, rgb, alpha, over=(1.0, 1.0, 1.0)):
        """A see-through colour as the solid one it makes over `over` (the page: white)."""
        if alpha >= 0.999:
            return rgb
        self.flattened += 1
        return tuple(o + alpha * (v - o) for v, o in zip(rgb, over))

    @staticmethod
    def _rg(rgb) -> str:
        return " ".join(_n(max(0.0, min(1.0, v))) for v in rgb) + " rg"

    def _stroke_state(self) -> str:
        g, k = self.gs, self._scale()
        dash, phase = g["dash"]
        return (f"{_n(g['lw'] * k)} w {g['cap']} J {g['join']} j {_n(max(1.0, g['miter']))} M "
                f"[{' '.join(_n(v * k) for v in dash)}] {_n(phase * k)} d")

    def _add(self, body, box, cover=None, under=None):
        it = {"body": body, "clip": self.gs["clip"], "box": box, "cover": cover, "under": under is not None}
        if under is None:
            self.items.append(it)
            return
        # a pale tint: beneath what was painted since the last solid box that holds it (its background)
        at = 0
        for i in range(len(self.items) - 1, -1, -1):
            o = self.items[i]
            if o["cover"] is not None and o["box"] and box and o["box"][0] <= box[0] + 0.5 and o["box"][1] <= box[1] + 0.5 \
                    and o["box"][2] >= box[2] - 0.5 and o["box"][3] >= box[3] - 0.5:
                at = i + 1
                break
        while at < len(self.items) and self.items[at]["under"]:
            at += 1
        self.items.insert(at, it)

    def _backdrop(self, box):
        for o in reversed(self.items):
            if o["cover"] is not None and o["box"] and box and o["box"][0] <= box[0] + 0.5 and o["box"][1] <= box[1] + 0.5 \
                    and o["box"][2] >= box[2] - 0.5 and o["box"][3] >= box[3] - 0.5:
                return o["cover"]
        return (1.0, 1.0, 1.0)

    def drawPath(self, p, stroke=1, fill=1, fillMode=None):
        from reportlab.pdfgen.canvas import FILL_NON_ZERO
        d, box, upright = _ps_path(p.segs, self.ctm)
        if not d or box is None:
            return
        g = self.gs
        if fill and g["fa"] > 0.004:
            a = g["fa"]
            op = "f" if fillMode == FILL_NON_ZERO else "e"
            if a < 0.5:
                self._add(f"{self._rg(self._solid(g['fill'], a, self._backdrop(box)))} {d} {op}", box, under=True)
            else:
                rgb = self._solid(g["fill"], a)
                self._add(f"{self._rg(rgb)} {d} {op}", box, cover=rgb if upright else None)
        if stroke and g["sa"] > 0.004:
            self._add(f"{self._rg(self._solid(g['stroke'], g['sa']))} {self._stroke_state()} {d} S", box)

    def clipPath(self, p, stroke=0, fill=0, fillMode=None):
        from reportlab.pdfgen.canvas import FILL_EVEN_ODD
        d, box, _ = _ps_path(p.segs, self.ctm)
        self.clips.append(((d or "0 0 m") + (" We" if fillMode == FILL_EVEN_ODD else " W"), box or (0.0, 0.0, 0.0, 0.0)))
        self.gs["clip"] = self.gs["clip"] + (len(self.clips) - 1,)

    def _clip_box(self):
        """The box of what the clips leave, in the page's points."""
        x0, y0, x1, y1 = 0.0, 0.0, self.W, self.H
        for i in self.gs["clip"]:
            b = self.clips[i][1]
            x0, y0, x1, y1 = max(x0, b[0]), max(y0, b[1]), min(x1, b[2]), min(y1, b[3])
        return x0, y0, max(x0, x1), max(y0, y1)

    def _inverse(self):
        a, b, c, d, e, f = self.ctm
        det = a * d - b * c
        if abs(det) < 1e-12:
            return None
        return (d / det, -b / det, -c / det, a / det, (c * f - d * e) / det, (b * e - a * f) / det)

    @staticmethod
    def _ramp(cols, pos, t):
        if t <= pos[0]:
            c = cols[0]
            return (c.red, c.green, c.blue)
        for i in range(1, len(pos)):
            if t <= pos[i]:
                u = (t - pos[i - 1]) / (pos[i] - pos[i - 1]) if pos[i] > pos[i - 1] else 1.0
                a, b = cols[i - 1], cols[i]
                return (a.red + u * (b.red - a.red), a.green + u * (b.green - a.green), a.blue + u * (b.blue - a.blue))
        c = cols[-1]
        return (c.red, c.green, c.blue)

    def _steps(self, cols) -> int:
        far = max(max(abs(a.red - b.red), abs(a.green - b.green), abs(a.blue - b.blue)) for a, b in zip(cols, cols[1:]))
        return max(8, min(256, int(far * 255 * (len(cols) - 1)) + 1))

    def linearGradient(self, x0, y0, x1, y1, cols, pos, extend=True):
        """A gradient along (x0, y0) to (x1, y1) over what the clip leaves: bands of flat colour across it (each a
        step no eye sees), and the end colours beyond its ends."""
        inv = self._inverse()
        ux, uy = x1 - x0, y1 - y0
        ln = math.hypot(ux, uy)
        if inv is None or ln < 1e-9:
            return
        nx, ny = -uy / ln, ux / ln
        bx = self._clip_box()
        ts, ss = [], []
        for cx, cy in ((bx[0], bx[1]), (bx[2], bx[1]), (bx[2], bx[3]), (bx[0], bx[3])):
            px, py = _apply(inv, cx, cy)
            ts.append(((px - x0) * ux + (py - y0) * uy) / (ln * ln))
            ss.append((px - x0) * nx + (py - y0) * ny)
        t0, t1, s0, s1 = min(ts), max(ts), min(ss), max(ss)
        if t1 <= t0 or s1 <= s0:
            return
        a = self.gs["fa"]
        if a < 0.999:
            self.flattened += 1
        n = self._steps(cols)
        out = []

        def band(ta, tb, rgb):
            ta, tb = max(ta, t0), min(tb, t1)
            if tb <= ta:
                return
            rgb = tuple(1 + a * (v - 1) for v in rgb) if a < 0.999 else rgb
            q = [_apply(self.ctm, x0 + ux * t + nx * s, y0 + uy * t + ny * s) for t, s in ((ta, s0), (tb, s0), (tb, s1), (ta, s1))]
            out.append(f"{self._rg(rgb)} " + " ".join(_n(v) for pt in q for v in pt) + " B")  # (B: a filled four-sided shape)
        if t0 < 0:
            band(t0, 0.0, self._ramp(cols, pos, 0.0))
        for i in range(n):
            # each band reaches a little under the next, so no hairline of the page shows between them
            band(i / n, (i + 1.5) / n if i < n - 1 else 1.0, self._ramp(cols, pos, (i + 0.5) / n))
        if t1 > 1:
            band(1.0, t1, self._ramp(cols, pos, 1.0))
        self._add("\n".join(out), self._clip_box())

    def radialGradient(self, cx, cy, r, cols, pos, extend=True):
        a = self.gs["fa"]
        if a < 0.999:
            self.flattened += 1
        fade = (lambda rgb: tuple(1 + a * (v - 1) for v in rgb)) if a < 0.999 else (lambda rgb: rgb)
        bx = self._clip_box()
        out = [f"{self._rg(fade(self._ramp(cols, pos, 1.0)))} {_n(bx[0])} {_n(bx[1])} m {_n(bx[2])} {_n(bx[1])} l {_n(bx[2])} {_n(bx[3])} l {_n(bx[0])} {_n(bx[3])} l h f"]
        n = self._steps(cols)
        for i in range(n, 0, -1):
            d, _, _ = _ps_path(_ellipse(cx, cy, r * i / n, r * i / n), self.ctm)
            out.append(f"{self._rg(fade(self._ramp(cols, pos, (i - 0.5) / n)))} {d} f")
        self._add("\n".join(out), bx)

    def drawImage(self, img, x, y, w, h, mask=None):
        """A picture, as a picture (on white where it is see-through)."""
        from PIL import Image
        im = getattr(img, "_image", None)
        if im is None:
            return
        im = im.convert("RGBA")
        if max(im.size) > 4000:
            im.thumbnail((4000, 4000))
        flat = Image.new("RGB", im.size, (255, 255, 255))
        flat.paste(im, mask=im.split()[3])
        iw, ih = flat.size
        m = _mul(self.ctm, (w, 0, 0, h, x, y))
        data = base64.a85encode(flat.tobytes(), wrapcol=76, adobe=True).decode("ascii")[2:]  # (without the leading <~)
        body = (f"q [{' '.join(_n(v) if abs(v) >= 1 else f'{v:.6f}' for v in m)}] concat /DeviceRGB setcolorspace\n"
                f"<< /ImageType 1 /Width {iw} /Height {ih} /BitsPerComponent 8 /Decode [0 1 0 1 0 1] "
                f"/ImageMatrix [{iw} 0 0 -{ih} 0 {ih}] /DataSource currentfile /ASCII85Decode filter >> image\n{data}\nQ")
        box = [_apply(m, px, py) for px, py in ((0, 0), (1, 0), (1, 1), (0, 1))]
        self._add(body, (min(p[0] for p in box), min(p[1] for p in box), max(p[0] for p in box), max(p[1] for p in box)))

    def drawText(self, t):
        """Text as its glyphs' outlines: each glyph a procedure in the font's own units, placed by a matrix."""
        from reportlab.pdfbase import pdfmetrics
        g = self.gs
        x = 0.0
        parts = []
        for text, name, size in t.runs:
            font = _font(name)
            ol = _outline_font(name)
            k = size / ol.upm
            for ch in text:
                gid = font.face.charToGlyph.get(ord(ch))
                if gid is not None and ol.path(gid):
                    key = (name, gid)
                    proc = self.glyphs.get(key)
                    if proc is None:
                        proc = self.glyphs[key] = f"g{len(self.glyphs)}"
                        d, _, _ = _ps_path(ol.path(gid), IDENT)
                        self.defs.append(f"/{proc}{{{d}}}bind def")
                    m = _mul(self.ctm, (k, 0, 0, k, x, 0))
                    parts.append("[" + " ".join(f"{v:.6f}".rstrip("0").rstrip(".") if abs(v) < 10 else _n(v) for v in m) + f"]{{{proc}}}gl")
                x += pdfmetrics.stringWidth(ch, name, size) + t.spacing
        if not parts:
            return
        path = "n " + " ".join(parts)
        p0, p1 = _apply(self.ctm, 0, -0.3 * (t.runs[0][2])), _apply(self.ctm, x, t.runs[0][2])
        box = (min(p0[0], p1[0]), min(p0[1], p1[1]), max(p0[0], p1[0]), max(p0[1], p1[1]))
        if t.mode in (0, 2) and g["fa"] > 0.004:
            self._add(f"{self._rg(self._solid(g['fill'], g['fa']))} {path} f", box)
        if t.mode in (1, 2) and g["sa"] > 0.004:
            self._add(f"{self._rg(self._solid(g['stroke'], g['sa']))} {self._stroke_state()} {path} S", box)

    # ---- the file
    def save(self, title: str = "") -> bytes:
        W, H = self.W, self.H
        safe = re.sub(r"[^\x20-\x7e]", "?", title or "").replace("(", "").replace(")", "")[:120]
        head = ["%!PS-Adobe-3.0 EPSF-3.0", f"%%BoundingBox: 0 0 {math.ceil(W - 1e-6)} {math.ceil(H - 1e-6)}",
                f"%%HiResBoundingBox: 0 0 {W:.4f} {H:.4f}", "%%Creator: research_brain", *([f"%%Title: {safe}"] if safe else []),
                "%%LanguageLevel: 2", "%%Pages: 1", "%%EndComments", "%%BeginProlog", "/rbdict 400 dict def rbdict begin",
                self.PROLOG + "/B{m l l l h f}bind def", *self.defs, "end", "%%EndProlog", "%%Page: 1 1", "rbdict begin q",
                f"0 0 m {_n(W)} 0 l {_n(W)} {_n(H)} l 0 {_n(H)} l h W"]
        out, cur = head, ()
        for it in self.items:
            if it["clip"] != cur:
                if cur:
                    out.append("Q")
                if it["clip"]:
                    out.append("q " + " ".join("n " + self.clips[i][0] for i in it["clip"]))
                cur = it["clip"]
            out.append(it["body"])
        if cur:
            out.append("Q")
        out += ["Q end", "showpage", "%%Trailer", "%%EOF", ""]
        # no line longer than 255 characters (the document structuring conventions ask it of an EPS): broken at a space
        lines = []
        for ln in "\n".join(out).split("\n"):
            while len(ln) > 240 and not ln.startswith("%"):
                cut = ln.rfind(" ", 0, 240)
                if cut <= 0:
                    break
                lines.append(ln[:cut])
                ln = ln[cut + 1:]
            lines.append(ln)
        return "\n".join(lines).encode("ascii")


def to_eps(svg_text: str, width_pt: float | None = None, height_pt: float | None = None, title: str | None = None) -> tuple[bytes, int]:
    """A standalone SVG as an EPS of width_pt x height_pt (default: the drawing's own size, 96 px to the inch): the
    same drawing as to_pdf, as PostScript level 2 with its text as outlines. Returns the file and how many
    see-through paints were made solid (PostScript has no transparency). Raises ValueError when it can't be drawn."""
    root = _root_of(svg_text)
    W, H, vb = _page_size(root, width_pt, height_pt)
    c = _EpsCanvas(W, H)
    _draw_on(c, root, W, H, vb)
    return c.save(_title_of(root, title)), c.flattened


# ---------------------------------------------------------------- the endpoint
router = APIRouter()


class FigurePdfIn(BaseModel):
    svg: str
    width_pt: float | None = None
    height_pt: float | None = None
    title: str | None = None


@router.post("/api/figures/pdf")
def figure_pdf(body: FigurePdfIn):
    """The figure as a vector PDF (static/figedit.js exportAs('pdf')); 422 when it can't be drawn (the page then
    saves a picture PDF instead)."""
    try:
        pdf = to_pdf(body.svg, body.width_pt, body.height_pt, body.title)
    except ValueError as e:
        raise HTTPException(422, str(e)) from e
    except Exception as e:  # noqa: BLE001
        raise HTTPException(422, f"the figure could not be drawn as a PDF: {e}") from e
    return Response(pdf, media_type="application/pdf")


@router.post("/api/figures/eps")
def figure_eps(body: FigurePdfIn):
    """The figure as a vector EPS (static/figedit.js exportAs('eps')); 422 when it can't be drawn (the page then
    saves an EPS that holds a picture instead). X-RB-Flattened: how many see-through paints were made solid."""
    try:
        eps, flat = to_eps(body.svg, body.width_pt, body.height_pt, body.title)
    except ValueError as e:
        raise HTTPException(422, str(e)) from e
    except Exception as e:  # noqa: BLE001
        raise HTTPException(422, f"the figure could not be drawn as an EPS: {e}") from e
    return Response(eps, media_type="application/postscript", headers={"X-RB-Flattened": str(flat)})


def install(app) -> None:
    app.include_router(router)
