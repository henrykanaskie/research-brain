"""Where things are on a PDF page: its characters as words and lines with their boxes, and the straight rules
drawn on it. What app/pdftables.py (tables) and app/pdfequations.py (displayed equations) work from.

Geometry comes from PDFium (pypdfium2, which the app already uses to read and draw PDFs): every character's
box, type size and font, and the page's path objects. Boxes are (left, bottom, right, top) in PDF points with
the origin at the bottom left, as app/pdfvision.py crops them.

Runs inside the limited child process (app/pdftext.run_limited), so it imports only the standard library at
the top and is loaded by path there (sibling(), no package).
"""
from __future__ import annotations

import ctypes
import importlib
import importlib.util
import io
import re
import sys
from pathlib import Path

MAX_CHARS = 60_000   # a page with more characters than this is not laid out (a page of vector text art)
MAX_PATHS = 6_000    # path objects looked at on one page
MATH_FONT = re.compile(r"(cmmi|cmsy|cmex|msam|msbm|cmbsy|cmmib|eufm|eusm|rsfs|lasy|wasy|stmary|symbol|math|"
                       r"mtextra|mt-extra|mtsy|mtmi|rmtmi|txsy|txmi|txex|pxsy|pxmi|pxex|stix.*(?:ital|sym|siz|var|int)|"
                       r"euclidsymbol|eucl.*math|lucidanewmath|lmmath|xits|asana|mathematicalpi|universalmath|"
                       r"advp4c4e|advmt_|advmath|advpsmp|advsym|mdput|msxm|esint|bbm|dsrom|fourier.*math)", re.I)


def sibling(name: str):
    """The module `name` beside this one: from the package inside the app, by its path in the child process
    (which is started with -I, so nothing of the app is on its import path)."""
    pkg = __package__ or ""
    if pkg:
        return importlib.import_module(f"{pkg}.{name}")
    key = f"rb_{name}"
    if key in sys.modules:
        return sys.modules[key]
    spec = importlib.util.spec_from_file_location(key, Path(__file__).resolve().with_name(f"{name}.py"))
    mod = importlib.util.module_from_spec(spec)
    sys.modules[key] = mod
    spec.loader.exec_module(mod)
    return mod


def open_pdf(path):
    import pypdfium2 as pdfium
    p = str(path)
    # a path past 260 characters (app/fsio.long) is read here, which Python can do: PDFium can't open it
    return pdfium.PdfDocument(Path(p).read_bytes() if p.startswith("\\\\?\\") else p)


class Word:
    """A run of characters with no space in it. chars: [(index, character, l, b, r, t, size, math font, set
    apart from the character before)]."""
    __slots__ = ("chars", "l", "b", "r", "t", "size", "cy", "h", "text")

    def __init__(self, chars):
        self.chars = chars
        self.text = "".join(c[1] for c in chars)
        self.l = min(c[2] for c in chars)
        self.r = max(c[4] for c in chars)
        self.size = max(c[6] for c in chars)
        main = [c for c in chars if c[6] >= 0.85 * self.size] or chars
        self.b = min(c[3] for c in chars)
        self.t = max(c[5] for c in chars)
        mb, mt = min(c[3] for c in main), max(c[5] for c in main)
        self.cy = (mb + mt) / 2
        self.h = max(mt - mb, 0.45 * self.size, 1.0)

    @property
    def marked(self) -> str:
        """The word with a raised run written after ^ and a lowered one after _ (10^-3, T_e), so an exponent or
        a footnote mark is never read as more digits of the number."""
        size = self.size
        base = [c for c in self.chars if c[6] >= 0.85 * size]
        if len(base) == len(self.chars) or not base:
            return self.text
        cy = sum((c[3] + c[5]) / 2 for c in base) / len(base)
        out, mode = [], ""
        for c in self.chars:
            m = ""
            if c[6] < 0.85 * size:
                d = (c[3] + c[5]) / 2 - cy
                m = "^" if d > 0.12 * size else "_" if d < -0.12 * size else ""
            if m != mode and m:
                out.append(m)
            mode = m
            out.append(c[1])
        return "".join(out)

    @property
    def box(self):
        return (self.l, self.b, self.r, self.t)


class Line:
    """Words at one height, left to right."""
    __slots__ = ("words", "l", "b", "r", "t", "cy", "h", "size")

    def __init__(self, words):
        self.words = sorted(words, key=lambda w: w.l)
        self.l = min(w.l for w in words)
        self.r = max(w.r for w in words)
        self.b = min(w.b for w in words)
        self.t = max(w.t for w in words)
        self.size = max(w.size for w in words)
        self.cy = sum(w.cy for w in words) / len(words)
        self.h = max(w.h for w in words)

    @property
    def text(self) -> str:
        return " ".join(w.text for w in self.words)

    @property
    def box(self):
        return (self.l, self.b, self.r, self.t)

    def segments(self, gap: float) -> list["Line"]:
        """The line cut where two words are further apart than `gap` points."""
        out, cur = [], [self.words[0]]
        for w in self.words[1:]:
            if w.l - max(x.r for x in cur) > gap:
                out.append(Line(cur))
                cur = [w]
            else:
                cur.append(w)
        out.append(Line(cur))
        return out


class Layout:
    """One page: W, H, words, lines (top to bottom), hrules [(y, x0, x1)], vrules [(x, y0, y1)], body (the type
    size most of the text is set in), rotation."""
    __slots__ = ("W", "H", "words", "lines", "hrules", "vrules", "body", "rotation", "nchars", "bad")


def _chars(tp, raw):
    n = raw.FPDFText_CountChars(tp)
    if n <= 0 or n > MAX_CHARS:
        return [], n
    l, r, b, t = ctypes.c_double(), ctypes.c_double(), ctypes.c_double(), ctypes.c_double()
    buf = ctypes.create_string_buffer(256)
    flags = ctypes.c_int()
    fonts: dict[bytes, bool] = {}
    out = []
    get_u, get_box, get_size, get_font = (raw.FPDFText_GetUnicode, raw.FPDFText_GetCharBox, raw.FPDFText_GetFontSize,
                                          raw.FPDFText_GetFontInfo)
    loose = raw.FPDFText_GetLooseCharBox
    rect, rect2 = raw.FS_RECTF(), raw.FS_RECTF()
    prev = None
    for i in range(n):
        u = get_u(tp, i)
        if u in (0, 0xFFFE, 0xFFFF) or u == 0xAD:
            out.append(None)
            prev = None
            continue
        ch = chr(u) if u < 0x110000 else "\ufffd"
        if ch.isspace() or u < 32 or not get_box(tp, i, l, r, b, t) or (r.value - l.value <= 0 and t.value - b.value <= 0):
            out.append(None)
            prev = None
            continue
        size = float(get_size(tp, i)) or max(t.value - b.value, 1.0)
        k = get_font(tp, i, buf, 256, flags)
        name = buf.raw[:max(0, min(k, 256) - 1)] if k else b""
        math = fonts.get(name)
        if math is None:
            base = name.decode("latin-1", "replace")
            math = fonts[name] = bool(MATH_FONT.search(base.split("+")[-1]))
        # Is this character set apart from the one before it (two words with no space character between
        # them)? A character's box is drawn tight round its glyph, so the white beside a narrow glyph ("1",
        # "i", "l") looks like a gap: only where the tight boxes are apart is the question asked again of the
        # boxes that hold each character's whole advance, which touch inside a word.
        apart = False
        if prev is not None and l.value - prev[4] > 0.28 * max(size, prev[6]):
            apart = True
            if loose(tp, prev[0], rect) and loose(tp, i, rect2) and rect2.right > rect2.left and rect.right > rect.left:
                apart = rect2.left - rect.right > 0.15 * max(size, prev[6])
        prev = (i, ch, l.value, b.value, r.value, t.value, size, math, apart)
        out.append(prev)
    return out, n


def _words(chars) -> list[Word]:
    words, cur = [], []
    for c in chars:
        if c is None:
            if cur:
                words.append(Word(cur))
                cur = []
            continue
        if cur:
            p = cur[-1]
            size = max(p[6], c[6])
            gap = c[2] - p[4]
            apart = c[5] < p[3] - 0.1 * size or c[3] > p[5] + 0.1 * size   # not level with the character before...
            if apart:                                                      # ...nor with the two before that (x_i^2)
                wb, wt = min(x[3] for x in cur[-3:]), max(x[5] for x in cur[-3:])
                apart = c[5] < wb - 0.1 * size or c[3] > wt + 0.1 * size   # on another line
            if apart or c[8] or gap < -1.2 * size:
                words.append(Word(cur))
                cur = []
        cur.append(c)
    if cur:
        words.append(Word(cur))
    return words


def lines_of(words: list[Word]) -> list[Line]:
    """Words grouped by height, top line first."""
    groups: list[list] = []   # [cy, h, words]
    for w in sorted(words, key=lambda w: -w.cy):
        best = None
        for g in groups[-6:]:
            if abs(g[0] - w.cy) <= 0.42 * min(g[1], w.h) + 0.6:
                best = g
                break
        if best is None:
            groups.append([w.cy, w.h, [w]])
        else:
            best[2].append(w)
    return [Line(g[2]) for g in groups]


def _rules(page, raw, W: float, H: float):
    hr, vr = [], []
    try:
        objs = page.get_objects(filter=[raw.FPDF_PAGEOBJ_PATH], max_depth=1)
    except Exception:  # noqa: BLE001
        return hr, vr
    m = raw.FS_MATRIX()
    x, y = ctypes.c_float(), ctypes.c_float()
    for k, o in enumerate(objs):
        if k >= MAX_PATHS:
            break
        try:
            l, b, r, t = (o.get_bounds() if hasattr(o, "get_bounds") else o.get_pos())
        except Exception:  # noqa: BLE001
            continue
        w, h = r - l, t - b
        if w * h > 0.85 * W * H or (w < 6 and h < 6):
            continue
        if h <= 2.5 and w >= 6:
            hr.append(((b + t) / 2, l, r))
            continue
        if w <= 2.5 and h >= 6:
            vr.append(((l + r) / 2, b, t))
            continue
        try:
            n = raw.FPDFPath_CountSegments(o.raw)
            if n < 2 or n > 400 or not raw.FPDFPageObj_GetMatrix(o.raw, m):
                continue
            pts, start = [], None
            for i in range(n):
                seg = raw.FPDFPath_GetPathSegment(o.raw, i)
                kind = raw.FPDFPathSegment_GetType(seg)
                raw.FPDFPathSegment_GetPoint(seg, x, y)
                px, py = m.a * x.value + m.c * y.value + m.e, m.b * x.value + m.d * y.value + m.f
                if kind == raw.FPDF_SEGMENT_MOVETO:
                    start = (px, py)
                    pts.append((None, px, py))
                else:
                    pts.append((kind, px, py))
                    if raw.FPDFPathSegment_GetClose(seg) and start:
                        pts.append((raw.FPDF_SEGMENT_LINETO, start[0], start[1]))
            for (_k0, x0, y0), (k1, x1, y1) in zip(pts, pts[1:]):
                if k1 != raw.FPDF_SEGMENT_LINETO:
                    continue
                if abs(y1 - y0) <= 0.6 and abs(x1 - x0) >= 6:
                    hr.append(((y0 + y1) / 2, min(x0, x1), max(x0, x1)))
                elif abs(x1 - x0) <= 0.6 and abs(y1 - y0) >= 6:
                    vr.append(((x0 + x1) / 2, min(y0, y1), max(y0, y1)))
        except Exception:  # noqa: BLE001
            continue
    return _merge(hr), _merge(vr)


def _merge(rules):
    """Rules at the same place joined: a rule drawn in pieces, or twice, is one rule."""
    out = []
    for pos, a, b in sorted(rules, key=lambda r: (round(r[0], 0), r[1])):
        if out and abs(out[-1][0] - pos) <= 1.0 and a <= out[-1][2] + 1.5:
            out[-1] = (out[-1][0], min(out[-1][1], a), max(out[-1][2], b))
        else:
            out.append((pos, a, b))
    return out


def layout(page) -> Layout:
    """The layout of a pypdfium2 page."""
    import pypdfium2.raw as raw
    L = Layout()
    L.W, L.H = page.get_size()
    try:
        L.rotation = int(page.get_rotation() or 0)
    except Exception:  # noqa: BLE001
        L.rotation = 0
    tp = page.get_textpage()
    try:
        chars, L.nchars = _chars(tp.raw, raw)
    finally:
        tp.close()
    L.bad = sum(1 for c in chars if c and (c[1] == "\ufffd" or 0xE000 <= ord(c[1]) <= 0xF8FF))
    L.words = _words(chars)
    L.lines = lines_of(L.words)
    L.hrules, L.vrules = _rules(page, raw, L.W, L.H)
    sizes: dict[float, int] = {}
    for w in L.words:
        k = round(w.size * 2) / 2
        sizes[k] = sizes.get(k, 0) + len(w.chars)
    L.body = max(sizes, key=sizes.get) if sizes else 10.0
    return L


def crop_png(page, box, scale: float = 4.0, long_side: int = 2600, pad: float = 0.0, marks: bool = True) -> bytes:
    """The `box` of the page as a PNG, drawn from the PDF at `scale` pixels a point (never more than `long_side`
    pixels on its long side); without `marks`, what was written or marked on the PDF is left out."""
    W, H = page.get_size()
    l, b, r, t = box
    l, b, r, t = max(0.0, l - pad), max(0.0, b - pad), min(W, r + pad), min(H, t + pad)
    w, h = max(1.0, r - l), max(1.0, t - b)
    scale = min(scale, long_side / max(w, h))
    img = page.render(scale=scale, crop=(l, b, W - r, H - t), draw_annots=marks).to_pil()
    if img.mode not in ("RGB", "L"):
        img = img.convert("RGB")
    buf = io.BytesIO()
    img.save(buf, format="PNG", optimize=True)
    return buf.getvalue()
