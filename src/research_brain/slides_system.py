"""The design system of the built-in slides: one grid, one type scale, text measured in its own font, and colours
that can be read. app/slides_design.py lays every slide out with these and nothing else.

  the grid       12 columns between fixed side margins with a fixed gutter, a top and a bottom margin, and one
                 padding inside a card. col(c) and span(c, n) give a box's place; on_grid(x, w) says whether a box
                 starts and ends on column edges (a box inside a card: on the edges moved in by the padding).
  the type scale STEPS (text) and NUMERALS (big numbers): the only sizes a built-in slide is set in. scale(theme)
                 gives each kind of text its range on it; steps(hi, lo) the sizes a fit tries, largest first.
  measurement    lines(text, size, width, css, bold): the lines text wraps to, measured with the font itself: the
                 app's own font for the built-in themes (app/slides_fonts.py, static/slidefonts), else the font
                 or its stand-in on this computer. When no font file is here the estimate from the average
                 character width is used instead, so a deck is always laid out.
  contrast       readable(prims, theme): every text against what is drawn under it (WCAG AA: 4.5 to 1, 3 to 1 for
                 large text); text that fails is set in the theme's ink or its paper colour, whichever reads.
"""
from __future__ import annotations

import re
from functools import lru_cache

W, H = 960.0, 540.0  # a 13.333 x 7.5 in slide, in points

# ---------------------------------------------------------------- the grid
COLS = 12
MARGIN = 60.0   # left and right, in points
GUTTER = 20.0   # between columns
COL = (W - 2 * MARGIN - (COLS - 1) * GUTTER) / COLS
PAD = 16.0      # inside a card, on every side
MX = MARGIN / W  # the side margin as a fraction of the width
MY = 0.05        # the top and the bottom margin as a fraction of the height
PADX, PADY = PAD / W, PAD / H
BOTTOM = 0.885   # where a slide's content ends: the footer (citation, slide number) has the row under it
FOOT_Y, FOOT_H = 0.905, 0.045  # the footer row: it ends on the bottom margin


def col(c: int) -> float:
    """The left edge of column c (1 to 12), as a fraction of the width."""
    return (MARGIN + (c - 1) * (COL + GUTTER)) / W


def right(c: int) -> float:
    """The right edge of column c."""
    return (MARGIN + (c - 1) * (COL + GUTTER) + COL) / W


def span(c: int, n: int = 1) -> tuple[float, float]:
    """(x, w) of n columns from column c."""
    return col(c), right(c + n - 1) - col(c)


def on_grid(x: float, w: float, tol: float = 0.0008) -> bool:
    """Whether a box starts on a column's left edge and ends on a column's right edge (or on those edges moved in
    by the card padding)."""
    lefts = [col(c) for c in range(1, COLS + 1)]
    rights = [right(c) for c in range(1, COLS + 1)]
    a = any(abs(x - e) <= tol or abs(x - e - PADX) <= tol for e in lefts)
    b = any(abs(x + w - e) <= tol or abs(x + w - e + PADX) <= tol for e in rights)
    return a and b


def in_margins(x: float, y: float, w: float, h: float, tol: float = 0.0008) -> bool:
    return x >= MX - tol and x + w <= 1 - MX + tol and y >= MY - tol and y + h <= 1 - MY + tol


# ---------------------------------------------------------------- the type scale
STEPS = (9.5, 10.5, 12.0, 14.0, 16.0, 18.0, 20.0, 24.0, 28.0, 32.0, 36.0, 44.0, 54.0)
NUMERALS = (64.0, 80.0, 96.0, 120.0, 150.0)  # a big number, a section's number, a quotation mark
SIZES = STEPS + NUMERALS
FOOT, LABEL = 9.5, 12.0  # a citation; a slide number, a caption, a tag, a kicker
# each kind of text and the range it is fitted in (largest, smallest)
ROLES = {
    "foot": (FOOT, FOOT),
    "label": (LABEL, LABEL),
    "caption": (LABEL, LABEL),
    "table": (18.0, 10.5),
    "refs": (16.0, 10.5),
    "note": (18.0, 12.0),      # a callout, a step's detail
    "body": (28.0, 14.0),      # points, columns, an agenda's lines
    "lead": (24.0, 16.0),      # a column's heading, a big number's label, a takeaway, a subtitle
    "heading": (32.0, 24.0),   # a content slide's title
    "display": (54.0, 28.0),   # a title slide, a section, a closing slide, a statement, a quotation
    "numeral": (150.0, 44.0),  # a big number, on one line
}


def scale(t: dict | None) -> dict:
    """The ranges of a theme: the one scale, with a serif-titled theme's headings one step larger."""
    t = t or {}
    if t.get("editorial") or t.get("header") == "kicker":
        return {**ROLES, "heading": (36.0, 24.0)}
    return ROLES


def steps(hi: float, lo: float) -> list[float]:
    """The sizes a fit tries between hi and lo, largest first: hi and lo themselves (a size the user asked for may be
    off the scale) and every step of the scale between them."""
    hi, lo = float(hi), float(lo)
    if lo > hi:
        lo = hi
    out = [hi] + [s for s in reversed(SIZES) if lo < s < hi]
    if lo < hi:
        out.append(lo)
    return out


def below(size: float) -> float:
    """The next step down the scale (a sub-point under its point, the text under a heading)."""
    down = [s for s in SIZES if s < float(size) - 0.01]
    return down[-1] if down else float(size)


def at_most(size: float) -> float:
    """The largest step of the scale that is not larger than size (the smallest step for anything below it)."""
    ok = [s for s in SIZES if s <= float(size) + 0.01]
    return ok[-1] if ok else SIZES[0]


# ---------------------------------------------------------------- measurement
SAFE = 0.985  # a line set in a font the app does not carry is taken as this much narrower: the preview may draw
#               it in another font of the stack


def families(css: str) -> list[str]:
    return [f.strip().strip("'\"") for f in str(css or "").split(",") if f.strip()]


def estimate(css: str, bold: bool = False) -> float:
    """Average character width as a fraction of the type size, per family: the fallback when no font file is here."""
    first = str(css or "").split(",")[0].strip("'\" ")
    base = (0.53 if first in ("Georgia", "Source Serif 4") else 0.55 if first.startswith("Arial")
            else 0.6 if first in ("Consolas", "Source Code Pro") else 0.52 if "Trebuchet" in first else 0.49)
    return base * (1.06 if bold else 1.0)


def bundled(css: str) -> bool:
    """Whether a stack starts with a font the app carries (and its file is here): the preview, the layout and the
    file then all use that one font."""
    from . import slides_fonts as Fo
    fams = families(css)
    return bool(fams) and Fo.bundled_file(fams[0]) is not None


@lru_cache(maxsize=256)
def _measurer(css: str, bold: bool):
    """width(text, size) for text set in a font stack, None when none of its fonts (nor a stand-in) is on this
    computer. A stack that starts with a font the app carries is measured with that font alone: the preview loads
    it and the file embeds it. Any other stack (a font the user picked, an uploaded template's): the file names
    its first font and PowerPoint uses it where it is installed, while the preview draws with the first font of
    the stack the browser can load, which may be a later one (Calibri that only PowerPoint carries is not the
    browser's). So that text is measured in every font of the stack that is here and the widest counts."""
    from . import slides_fonts as Fo
    generic = ("serif", "sans-serif", "monospace", "system-ui")
    fams = [f for f in families(css) if f not in generic]
    if bundled(css):
        try:
            m = Fo.measurer(fams[0], bold)
        except Exception:
            m = None
        if m is not None:
            return m
    found = []
    for fam in fams:
        if Fo.bundled_name(fam) == Fo.SYMBOL_FONT:
            continue  # only ever a fallback for single characters
        try:
            m = Fo.measurer(fam, bold) if Fo.has(fam) else None
        except Exception:
            m = None
        if m is not None and m not in found:
            found.append(m)
    if not found and fams:
        try:
            m = Fo.measurer(fams[0], bold)  # a stand-in the stack does not name
        except Exception:
            m = None
        if m is not None:
            found.append(m)
    if not found:
        return None
    if len(found) == 1:
        return found[0]
    return lambda text, size: max(m(text, size) for m in found)


def measured(css: str, bold: bool = False) -> bool:
    """Whether text in this stack is measured with a real font here (False: estimated)."""
    return _measurer(css, bool(bold)) is not None


def _pieces(text):
    """text in pieces when it holds maths (app/slides_math.py split), else None."""
    from . import slides_math as Mx
    if not Mx.has(text):
        return None
    parts = Mx.split(text)
    return parts if any(k != "t" for k, _ in parts) else None


def _words(parts, size: float, css: str, bold: bool) -> list:
    """The widths of the words of text with maths in it, in points (None: a line break). An equation is one piece
    that never breaks, joined to the text that touches it ("($x^2$),")."""
    from . import slides_math as Mx
    out, cur, open_ = [], 0.0, False
    for kind, v in parts:
        if kind != "t":
            cur += Mx.box(v, kind == "d")[0] * size
            open_ = True
            continue
        for c in re.split(r"(\s+)", v):
            if not c:
                continue
            if c.isspace():
                if open_:
                    out.append(cur)
                    cur, open_ = 0.0, False
                if "\n" in c:
                    out.append(None)
            else:
                cur += width(c, size, css, bold)
                open_ = True
    if open_:
        out.append(cur)
    return out


def word_widths(text: str, size: float, css: str, bold: bool = False) -> list[float]:
    """The width of each word of text (an equation counts whole), in points."""
    parts = _pieces(text)
    if parts is None:
        return [width(x, size, css, bold) for x in str(text or "").split()]
    return [x for x in _words(parts, size, css, bold) if x is not None]


def width(text: str, size: float, css: str, bold: bool = False) -> float:
    """The width of text on one line, in points (its equations measured as maths)."""
    parts = _pieces(text)
    if parts is not None:
        from . import slides_math as Mx
        return sum(width(v, size, css, bold) if k == "t" else Mx.box(v, k == "d")[0] * size for k, v in parts)
    m = _measurer(css, bool(bold))
    if m is None:
        return len(text or "") * size * estimate(css, bold) * 1.04
    return m(text or "", size)


def _estimated_lines(text: str, size: float, width_pt: float, css: str, bold: bool) -> int:
    per = max(4, int(width_pt / (size * estimate(css, bold))))
    n = 0
    for part in str(text).split("\n"):
        cur, rows = 0, 1
        for w in part.split():
            L = len(w)
            if cur == 0:
                cur = L
            elif cur + 1 + L <= per:
                cur += 1 + L
            else:
                rows += 1
                cur = L
            while cur > per:  # a very long word wraps by itself
                rows += 1
                cur -= per
        n += rows
    return n


def lines(text: str, size: float, width_pt: float, css: str, bold: bool = False) -> int:
    """How many lines text wraps to in a box width_pt wide: measured (app/slides_fonts.py lines), else estimated."""
    if not text:
        return 1
    parts = _pieces(text)
    if parts is not None:
        room = max(1.0, width_pt * (1.0 if bundled(css) else SAFE))
        space = width(" ", size, css, bold)
        rows, cur = 1, 0.0
        for lw in _words(parts, size, css, bool(bold)):
            if lw is None:
                rows, cur = rows + 1, 0.0
            elif cur and cur + space + lw > room:
                rows, cur = rows + 1, lw
            else:
                cur = cur + space + lw if cur else lw
        return rows
    if _measurer(css, bool(bold)) is not None:
        from . import slides_fonts as Fo
        safe = 1.0 if bundled(css) else SAFE
        n = Fo.lines(text, "", size, max(1.0, width_pt * safe), bool(bold), measure=_measurer(css, bool(bold)))
        if n is not None:
            return n
    return _estimated_lines(text, size, width_pt, css, bool(bold))


def hang(p: dict) -> float:
    """What a paragraph's bullet and level take from its line, in points (as the preview and the file set them)."""
    return (p["size"] * 1.05 if p.get("bullet") else 0.0) + 18.0 * (p.get("level") or 0)


def text_height(paras: list[dict], width_pt: float, default_css: str = "") -> float:
    """The height of paragraphs set in a box width_pt wide, in points."""
    from . import slides_math as Mx
    h = 0.0
    for i, p in enumerate(paras):
        text = p.get("text", "")
        own = Mx.display_only(text) if Mx.has(text) else None
        if own is not None:  # an equation on a line of its own: its own height, and it must fit the width
            w_eq = Mx.box(own, True)[0] * p["size"]
            h += Mx.display_height(own) * p["size"] * (1.0 if w_eq <= width_pt else max(1.0, w_eq / width_pt) * 50)
            if i < len(paras) - 1:
                h += p.get("after", 0)
            continue
        n = lines(text, p["size"], max(40.0, width_pt - hang(p)), p.get("css") or default_css, p.get("bold", False))
        h += n * p["size"] * p.get("line", 1.15)
        if Mx.has(text):  # a tall equation in the line (a fraction, a sum with limits) makes its line taller
            h += Mx.extra_height(text, p.get("line", 1.15)) * p["size"]
        if i < len(paras) - 1:
            h += p.get("after", 0)
    return h


# ---------------------------------------------------------------- contrast (WCAG 2)
AA, AA_LARGE = 4.5, 3.0


def _rgb(c: str) -> tuple[float, float, float]:
    c = str(c or "#000000").lstrip("#")
    if len(c) != 6:
        return 0.0, 0.0, 0.0
    try:
        return int(c[0:2], 16) / 255, int(c[2:4], 16) / 255, int(c[4:6], 16) / 255
    except ValueError:
        return 0.0, 0.0, 0.0


def _hex(rgb) -> str:
    return "#" + "".join(f"{max(0, min(255, round(v * 255))):02X}" for v in rgb)


def mix(a: str, b: str, f: float) -> str:
    """Colour a moved a fraction f of the way towards b."""
    x, y = a.lstrip("#"), b.lstrip("#")
    return "#" + "".join(f"{round(int(x[i:i + 2], 16) * (1 - f) + int(y[i:i + 2], 16) * f):02X}" for i in (0, 2, 4))


def brightness(c: str) -> float:
    """How light a colour looks, from 0 to 1, without WCAG's correction (luminance has it)."""
    r, g, b = _rgb(c)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def luminance(c: str) -> float:
    def lin(v):
        return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4
    r, g, b = (lin(v) for v in _rgb(c))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast(a: str, b: str) -> float:
    la, lb = luminance(a), luminance(b)
    return (max(la, lb) + 0.05) / (min(la, lb) + 0.05)


def is_large(size: float, bold: bool = False) -> bool:
    """Large text in WCAG's sense: 18 pt, or 14 pt bold."""
    return size >= 18 or (bold and size >= 14)


def needed(size: float, bold: bool = False) -> float:
    return AA_LARGE if is_large(size, bold) else AA


def _mix(under: str, over: str, alpha: float) -> str:
    a, b = _rgb(under), _rgb(over)
    return _hex(tuple(x * (1 - alpha) + y * alpha for x, y in zip(a, b)))


def _fill_at(p: dict, x: float, y: float) -> str | None:
    """The colour a filled shape has at a point of the slide (a gradient: where the point is along it), None when
    the point is outside it or it has no fill."""
    if p.get("type") not in ("rect", "oval") or not p.get("fill"):
        return None
    px, py, pw, ph = p["x"], p["y"], p["w"], p["h"]
    if pw <= 0 or ph <= 0 or not (px <= x <= px + pw and py <= y <= py + ph):
        return None
    u, v = (x - px) / pw, (y - py) / ph
    if p["type"] == "oval" and (u - 0.5) ** 2 + (v - 0.5) ** 2 > 0.25:
        return None
    g = p.get("grad")
    if not g:
        return p["fill"]
    import math
    stops = list(g.get("stops") or [p["fill"], g.get("to") or p["fill"]])
    a = math.radians(float(g.get("angle") or 0))
    # the gradient's line runs through the middle of the shape at its angle (clockwise from left to right), as
    # long as the shape is across it: the same line the preview's CSS gradient and PowerPoint draw
    ca, sa = math.cos(a), math.sin(a)
    length = abs(ca) * pw * W + abs(sa) * ph * H or 1.0
    k = ((u - 0.5) * pw * W * ca + (v - 0.5) * ph * H * sa) / length + 0.5
    k = max(0.0, min(1.0, k))
    seg = k * (len(stops) - 1)
    i = min(int(seg), len(stops) - 2)
    return _mix(stops[i], stops[i + 1], seg - i)


def under(prims: list[dict], upto: int, x: float, y: float, base: str) -> str:
    """The colour under a point of the slide when the first upto primitives are drawn, on a slide of colour base."""
    col_ = base
    for p in prims[:upto]:
        f = _fill_at(p, x, y)
        if f is None:
            continue
        alpha = p.get("alpha")
        col_ = f if alpha is None else _mix(col_, f, max(0.0, min(1.0, float(alpha))))
    return col_


def backdrops(prims: list[dict], i: int, base: str) -> list[str]:
    """The colours under text primitive i: at its middle and towards its corners."""
    p = prims[i]
    x, y, w, h = p["x"], p["y"], p["w"], p["h"]
    pts = [(x + w * 0.5, y + h * 0.5), (x + w * 0.08, y + h * 0.5), (x + w * 0.92, y + h * 0.5),
           (x + w * 0.5, y + h * 0.15), (x + w * 0.5, y + h * 0.85)]
    seen: list[str] = []
    for px, py in pts:
        c = under(prims, i, min(max(px, 0.001), 0.999), min(max(py, 0.001), 0.999), base)
        if c not in seen:
            seen.append(c)
    return seen


def pick(color: str, grounds: list[str], want: float, choices: list[str]) -> str:
    """color when it reads on every ground at the ratio wanted, else the first of choices that does, else the one of
    them (or black, or white) that reads best."""
    worst = lambda c: min(contrast(c, g) for g in grounds)
    if worst(color) >= want:
        return color
    # the theme's colour nearest in lightness to the one that failed first (light text on a field stays light);
    # black and white last: between them one always reads (a mid-tone field no theme colour reads on)
    near = sorted([c for c in choices if c], key=lambda c: abs(luminance(c) - luminance(color)))
    for c in [*near, "#000000", "#FFFFFF"]:
        if c and worst(c) >= want:
            return c
    return max([c for c in choices if c] + ["#000000", "#FFFFFF"], key=worst)


def readable(prims: list[dict], t: dict, base: str | None = None, known_only: bool = False) -> int:
    """Every text of a slide against what is under it: one that does not reach AA is set in the theme's ink or its
    paper colour (in place). Returns how many colours were changed. known_only: only text that sits on a shape the
    slide itself draws (on an uploaded template the slide's own background is the template's)."""
    ink, paper = t.get("ink") or "#111111", t.get("bg") or "#FFFFFF"
    choices = [ink, paper, t.get("on_dark") or "", "#FFFFFF", "#111111"]
    base = base or paper
    changed = 0
    for i, p in enumerate(prims):
        if p.get("type") == "text":
            if known_only and not any(_fill_at(q, p["x"] + p["w"] / 2, p["y"] + p["h"] / 2) for q in prims[:i]):
                continue
            grounds = backdrops(prims, i, base)
            for q in p.get("paras") or []:
                if not (q.get("text") or "").strip():
                    continue
                new = pick(q.get("color") or ink, grounds, needed(q.get("size") or 12, bool(q.get("bold"))), choices)
                if new != q.get("color"):
                    q["color"] = new
                    changed += 1
        elif p.get("type") == "table":
            size = float(p.get("size") or 12)
            head = pick(p.get("head_color") or "#FFFFFF", [p.get("head_fill") or ink], needed(size, True), choices)
            if head != p.get("head_color"):
                p["head_color"] = head
                changed += 1
            grounds = [c for c in (p.get("stripe"), p.get("base") or paper) if c]
            body = pick(p.get("ink") or ink, grounds, needed(size, False), choices)
            if body != p.get("ink"):
                p["ink"] = body
                changed += 1
            if p.get("emph") and p.get("emph_fill") and contrast(p["ink"], p["emph_fill"]) < needed(size, True):
                p["emph_fill"] = p.get("stripe") or paper
                changed += 1
    return changed
