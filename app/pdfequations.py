"""The displayed equations of a PDF page: where each one is, and its number (app/pdflayout.py gives the words).

Text extraction mangles a displayed equation (a fraction comes out as three loose lines, symbols as whatever
their font maps them to), so the app keeps each one as a picture cropped from the page, and the paper's text
holds a short anchor in its place: [Eq. (7), p. 4].

What counts as a displayed equation: lines set apart from the running text of their column that are mostly
not words, with a relation sign or characters from a maths font, and either
- an equation number in brackets at the column's right (or left) margin, or
- no number, but centred in the column, in the body's type size, with a relation sign.
Lines one under the other (a numerator, the fraction's line, a denominator; the rows of an aligned group) are
one equation; a group with several numbers is cut into one equation for each number. Inline maths stays in
its sentence. What is not sure enough is left as text: a missed equation costs nothing, a paragraph cut out
of the text would.
"""
from __future__ import annotations

import re
import sys

try:
    from . import pdflayout as _lay
except ImportError:  # in the limited child process the modules are loaded by path (pdflayout.sibling)
    _lay = sys.modules["rb_pdflayout"]

NUMBER = re.compile(r"^[(\[]\s*((?:[A-Z]\.?\s?)?\d{1,3}(?:[.\-\u2013]\d{1,3})?[a-z]?)\s*[)\]]$")
REL = set("=≈≤≥≠∝≡∼≃≅→⇒∈<>≲≳≪≫≔")
FUNC = {"sin", "cos", "tan", "cot", "sec", "csc", "exp", "log", "max", "min", "det", "lim", "sup", "inf", "arg",
        "mod", "sinh", "cosh", "tanh", "erf", "sgn", "sign", "tr", "div", "curl", "grad", "ln", "rot", "diag",
        "rank", "dim", "ker", "var", "cov", "argmax", "argmin", "const", "arcsin", "arccos", "arctan"}
MAX_PER_PAGE = 60


def _mathch(ch: str) -> bool:
    o = ord(ch)
    return (0x370 <= o <= 0x3FF or 0x2200 <= o <= 0x22FF or 0x2A00 <= o <= 0x2AFF or 0x1D400 <= o <= 0x1D7FF
            or 0x27C0 <= o <= 0x27EF or 0x2190 <= o <= 0x21FF or ch in "±×÷′″∞∂∇")


class _Row:
    __slots__ = ("words", "num", "l", "b", "r", "t", "n_all", "n_prose", "n_math", "rel", "size", "kind")

    def __init__(self, words, L, R, width):
        words = sorted(words, key=lambda w: w.l)
        self.num = None
        # the equation number: a bracketed number set off at the column's margin
        if words:
            last, first = words[-1], words[0]
            m = NUMBER.match(last.text)
            if m and abs(last.r - R) <= max(6.0, 0.03 * width) and (len(words) == 1 or last.l - words[-2].r >= 0.8 * last.size):
                self.num = (m.group(1).replace(" ", ""), last)
                words = words[:-1]
            else:
                m = NUMBER.match(first.text)
                if m and len(words) > 1 and abs(first.l - L) <= 4 and words[1].l - first.r >= 1.5 * first.size:
                    self.num = (m.group(1).replace(" ", ""), first)
                    words = words[1:]
        self.words = words
        every = words + ([self.num[1]] if self.num else [])
        self.l, self.r = min(w.l for w in every), max(w.r for w in every)
        self.b, self.t = min(w.b for w in every), max(w.t for w in every)
        self.size = max((w.size for w in words), default=every[0].size)
        self.n_all = self.n_prose = self.n_math = 0
        self.rel = False
        for w in words:
            text = w.text
            self.n_all += len(text)
            maths = sum(1 for c in w.chars if c[7] or _mathch(c[1]))
            self.n_math += maths
            if any(c[1] in REL for c in w.chars):
                self.rel = True
            core = text.strip(".,;:()[]“”\"'")
            if len(core) >= 3 and core.isalpha() and not maths and core.lower() not in FUNC \
                    and len({c[6] for c in w.chars}) == 1:
                self.n_prose += len(text)
        if not words:
            self.kind = "number"
        elif self.n_prose > 0.45 * self.n_all or not (self.rel or self.n_math):
            self.kind = "prose" if self.n_prose > 0.45 * self.n_all else "other"
        else:
            self.kind = "math"

    @property
    def content(self):
        """(left, right) of the equation itself, without its number."""
        return (min(w.l for w in self.words), max(w.r for w in self.words)) if self.words else (self.l, self.r)


def _columns(L):
    """The columns of running text on the page: [(left margin, right margin)]."""
    wide = max(9.0, 2.2 * L.body)
    segs = []
    for ln in L.lines:
        for s in ln.segments(wide):
            if len(s.words) < 6 or s.r - s.l < 90:
                continue
            letters = sum(len(w.text) for w in s.words if w.text.strip(".,;:()").isalpha())
            if letters >= 0.6 * sum(len(w.text) for w in s.words):
                segs.append(s)
    # lines that start at the same margin (a paragraph's first line may start a little to the right of it)
    groups: list[list] = []
    for s in sorted(segs, key=lambda s: s.l):
        if groups and s.l - groups[-1][0].l <= 25:
            groups[-1].append(s)
        else:
            groups.append([s])
    out = []
    for g in groups:
        # ...and end at the same margin: the widest set of lines whose right ends agree (a caption or an
        # abstract across the page that starts at the same margin is another, wider, set)
        rest = sorted(g, key=lambda s: -s.r)
        need = max(3, 0.25 * len(g))
        while rest:
            top = rest[0].r
            width = top - min(s.l for s in rest)
            same = [s for s in rest if top - s.r <= 0.14 * width]
            if len(same) >= need:
                lefts: dict[int, int] = {}
                for s in same:
                    lefts[round(s.l)] = lefts.get(round(s.l), 0) + 1
                common = [k for k, v in lefts.items() if v >= max(2, 0.25 * len(same))]
                out.append((float(min(common)) if common else min(s.l for s in same), top))
            rest = rest[len(same):]
    return out


def equations(L, page: int, avoid=()) -> list[dict]:
    """The displayed equations on a page (page: its number from 1; avoid: boxes of tables, where nothing is an
    equation): [{"kind": "equation", "n" ("" without a number), "label", "anchor", "page", "box", "span": (first,
    last character index on the page, or None when its characters are not one run of the page's text),
    "text": what text extraction makes of it}], top to bottom."""
    if not L.words or L.rotation:
        return []
    found: list[dict] = []
    for left, right in _columns(L):
        width = right - left
        rows = []
        for ln in L.lines:
            words = [w for w in ln.words if left - 3 <= (w.l + w.r) / 2 <= right + 3]
            if not words:
                continue
            row = _Row(words, left, right, width)
            cx, cy = (row.l + row.r) / 2, (row.b + row.t) / 2
            if any(a[0] - 2 <= cx <= a[2] + 2 and a[1] - 2 <= cy <= a[3] + 2 for a in avoid):
                row.kind = "prose"
            rows.append(row)
        rows.sort(key=lambda r: -r.t)
        block: list[_Row] = []
        for row in rows + [None]:
            # a line that is neither words nor maths by itself (a numerator, a limit under a sum) joins only
            # when it is right against the lines of the equation
            near = 0.9 * L.body if row is not None and row.kind != "other" and (not block or block[-1].kind != "other") \
                else 0.5 * L.body
            joins = (row is not None and row.kind != "prose" and (not block or block[-1].b - row.t <= near))
            if joins:
                block.append(row)
                continue
            if block:
                found.extend(_blocks(L, block, left, right))
            block = [row] if row is not None and row.kind != "prose" else []
    # the same equation found in two overlapping columns: the numbered one, then the first
    found.sort(key=lambda e: (not e["n"], -e["box"][3]))
    kept: list[dict] = []
    for e in found:
        l, b, r, t = e["box"]
        if any(_overlap((l, b, r, t), k["box"]) > 0.3 for k in kept):
            continue
        kept.append(e)
    kept.sort(key=lambda e: (-e["box"][3], e["box"][0]))
    kept = kept[:MAX_PER_PAGE]
    loose = 0
    for e in kept:
        if e["n"]:
            e["label"] = f"Eq. ({e['n']})"
        else:
            loose += 1
            e["label"] = f"Eq. #{loose}"
        e["anchor"] = f"[{e['label']}, p. {page}]"
        e["page"] = page
    return kept


def _overlap(a, b) -> float:
    """How much of the smaller of two boxes lies in the other (0 to 1)."""
    w, h = min(a[2], b[2]) - max(a[0], b[0]), min(a[3], b[3]) - max(a[1], b[1])
    if w <= 0 or h <= 0:
        return 0.0
    small = min((a[2] - a[0]) * (a[3] - a[1]), (b[2] - b[0]) * (b[3] - b[1]))
    return w * h / small if small > 0 else 0.0


def _blocks(L, block, left, right) -> list[dict]:
    """A run of display lines as equations: one, or one for each number in it."""
    width = right - left
    if not any(r.kind == "math" for r in block):
        return []
    numbered = [r for r in block if r.num]
    parts: list[list[_Row]] = []
    if len(numbered) >= 2:
        parts = [[] for _ in numbered]
        for r in block:
            cy = (r.b + r.t) / 2
            k = min(range(len(numbered)), key=lambda i: abs((numbered[i].num[1].b + numbered[i].num[1].t) / 2 - cy))
            parts[k].append(r)
    else:
        parts = [block]
    out = []
    for part in parts:
        if not any(r.kind == "math" for r in part):
            continue
        ms = [r for r in part if r.words]
        num = next((r.num for r in part if r.num), None)
        cl, cr = min(r.content[0] for r in ms), max(r.content[1] for r in ms)
        chars = sum(r.n_all for r in ms)
        if not num:
            centred = abs((cl + cr) / 2 - (left + right) / 2) <= 0.08 * width
            if not (centred and any(r.rel for r in ms) and cr - cl >= 24 and chars >= 3
                    and max(r.size for r in ms) >= 0.85 * L.body and cl - left >= 12):
                continue
        elif not (any(r.rel for r in ms) or sum(r.n_math for r in ms) >= 2) or chars < 2:
            continue
        words = [w for r in part for w in r.words] + [r.num[1] for r in part if r.num]
        l, b = min(w.l for w in words), min(w.b for w in words)
        r_, t = max(w.r for w in words), max(w.t for w in words)
        for y, x0, x1 in L.hrules:     # a fraction's line, the bar of a root
            if b - 3 <= y <= t + 3 and x0 >= l - 3 and x1 <= r_ + 3:
                b, t = min(b, y - 0.5), max(t, y + 0.5)
        idx = sorted(c[0] for w in words for c in w.chars)
        mine = set(idx)
        others = sum(1 for w in L.words for c in w.chars if idx[0] <= c[0] <= idx[-1] and c[0] not in mine)
        span = (idx[0], idx[-1]) if others <= 0.1 * len(idx) else None
        text = " ".join(ln.text for ln in _lay.lines_of([w for r in ms for w in r.words]))
        out.append({"kind": "equation", "n": num[0] if num else "", "box": [round(v, 2) for v in (l - 2, b - 2, r_ + 2, t + 2)],
                    "span": span, "text": text[:300]})
    return out


def with_anchors(tp, L, eqs: list[dict]) -> str | None:
    """The page's text with each equation's mangled run replaced by its anchor. tp: the pypdfium2 text page.
    None when nothing is replaced."""
    spans = sorted((e["span"][0], e["span"][1], e["anchor"]) for e in eqs if e.get("span"))
    if not spans:
        return None
    out, at = [], 0
    for a, b, anchor in spans:
        if a < at:
            continue
        if a > at:
            piece = tp.get_text_range(at, a - at) or ""
            out.append(piece.lstrip("\r\n") if out else piece)
        if out and not out[-1].endswith("\n"):   # line ends as PDFium writes them, so the anchor is a line like any other
            out.append("\r\n")
        out.append(anchor + "\r\n")
        at = b + 1
    if at < L.nchars:
        out.append((tp.get_text_range(at, L.nchars - at) or "").lstrip("\r\n"))
    return "".join(out)
