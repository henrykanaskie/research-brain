"""The tables of a PDF page as rows and columns (app/pdflayout.py gives the words and the rules).

What is found:
- a table set between horizontal rules (booktabs: a rule above, one under the header, one below), columns
  lined up by white space between them;
- a fully ruled table (a grid: every cell boxed), whose cells are read from the boxes, so a cell's text on
  two lines is one cell;
- with a "Table N" caption and no rules at all, rows whose columns line up by white space.
A table needs its caption ("Table 2: ...", above or below it) unless it is a full grid: rules alone are also
what a plot's axes are.

What is kept: the caption, the page, the box on the page, and the rows. A cell's text is the page's own
characters in reading order: nothing is reformatted, units and "±" stay, and a raised or lowered run is
written after ^ or _ (10^-3, a footnote mark) so that it is never read as more digits. A header on two rows
(a cell that spans columns over a second row) becomes one row: "Thrust (mN) Mean".

Honesty: a table whose columns can't be told with confidence (cells that cross the gaps between columns, rows
with different numbers of cells in a table without rules, characters with no meaning) is "low": its rows are
not given at all, only where it is, so the app shows the picture of it instead of numbers that may be wrong.
"""
from __future__ import annotations

import csv
import io
import re
import sys

try:
    from . import pdflayout as _lay
except ImportError:  # in the limited child process the modules are loaded by path (pdflayout.sibling)
    _lay = sys.modules["rb_pdflayout"]

CAPTION = re.compile(r"^(?:Table|TABLE|Tab\.|TAB\.)\s*((?:[A-Z]\.?)?\d{1,3}|[IVXL]{1,6})\b\s*([.:]|\(cont|$|[A-Z]|\u2014|-)?")
_NUMERIC = re.compile(r"^[\s\d.,+\-−±%()<>~\u2013eE×x^*/]+$")
MAX_ROWS, MAX_COLS = 400, 40


def _numeric(s: str) -> bool:
    return bool(s) and any(ch.isdigit() for ch in s) and bool(_NUMERIC.match(s))


def _cell(words) -> str:
    return " ".join(w.marked for w in words).strip()


def _join_rows(lines) -> str:
    return " ".join(" ".join(w.text for w in ln.words) for ln in lines).strip()


# ---------------------------------------------------------------- captions
def captions(L) -> list[dict]:
    """The "Table N" captions of a page: {"n", "text", "box", "line": index of its first line}."""
    out = []
    gap = max(9.0, 1.6 * L.body)
    for i, ln in enumerate(L.lines):
        for seg in ln.segments(gap):
            m = CAPTION.match(seg.text)
            if not m or m.group(2) is None:
                continue
            if len(seg.words) < 2:
                continue
            l, b, r, t = seg.box
            parts = [seg]
            # the lines of the caption under its first: close under it, set in the same place, until a rule
            for nxt in L.lines[i + 1:i + 8]:
                under = [s for s in nxt.segments(gap) if s.l < r + 2 and s.r > l - 2 and s.l >= l - 3]
                if not under:
                    continue
                s = under[0]
                if b - s.t > 0.75 * seg.size or s.t > b + 1 or abs(s.size - seg.size) > 0.6:
                    break
                if any(b > y > s.t - 1 and x0 < s.r and x1 > s.l for y, x0, x1 in L.hrules):
                    break
                if len(parts) >= 2 and not parts[-1].text.rstrip().endswith((",", ";", "-")) and s.r < r - 0.5 * (r - l) \
                        and parts[-1].r < r - 0.3 * (r - l):
                    break
                parts.append(s)
                b, r = s.b, max(r, s.r)
                if len(parts) >= 6:
                    break
            n = m.group(1).rstrip(".")
            out.append({"n": n, "text": " ".join(p.text for p in parts)[:600], "box": (l, b, r, t), "line": i})
    return out


# ---------------------------------------------------------------- rules into groups
def _rule_groups(L, caps) -> list[dict]:
    """Horizontal rules that belong together: the same place across, one under the other, nothing but rows
    between them. {"x0", "x1", "ys": [top .. bottom], "rules": [(y, x0, x1)]}."""
    wide = []
    for r in sorted((r for r in L.hrules if r[2] - r[1] >= 40), key=lambda r: -r[0]):
        # a double rule (two lines a few points apart, as some journals close a table) is one rule
        if wide and wide[-1][0] - r[0] <= 3.5 and abs(wide[-1][1] - r[1]) <= 3 and abs(wide[-1][2] - r[2]) <= 3:
            continue
        wide.append(r)
    groups: list[dict] = []
    for y, x0, x1 in wide:
        best = None
        for g in groups:
            ov = min(x1, g["x1"]) - max(x0, g["x0"])
            if ov < 0.7 * min(x1 - x0, g["x1"] - g["x0"]):
                continue
            last = g["rules"][-1][0]
            if last - y > 0.6 * L.H:
                continue
            if _breaks(L, caps, g["x0"], g["x1"], y, last):
                continue
            best = g
            break
        if best is None:
            groups.append({"x0": x0, "x1": x1, "rules": [(y, x0, x1)]})
        else:
            best["rules"].append((y, x0, x1))
            best["x0"], best["x1"] = min(best["x0"], x0), max(best["x1"], x1)
    for g in groups:
        g["ys"] = [r[0] for r in g["rules"]]
    return [g for g in groups if len(g["rules"]) >= 2]


def _breaks(L, caps, x0, x1, lo, hi) -> bool:
    """Whether what lies between two rules (heights lo < hi) is not the inside of one table: a caption, running
    text, or nothing at all over a long way."""
    for c in caps:
        cy = (c["box"][1] + c["box"][3]) / 2
        if lo < cy < hi and c["box"][0] < x1 and c["box"][2] > x0:
            return True
    inside = [ln for ln in L.lines if lo < ln.cy < hi]
    rows = [[w for w in ln.words if x0 - 2 <= (w.l + w.r) / 2 <= x1 + 2] for ln in inside]
    rows = [r for r in rows if r]
    if not rows:
        return hi - lo > 40
    prose = 0
    for r in rows:
        r.sort(key=lambda w: w.l)
        gaps = [b.l - a.r for a, b in zip(r, r[1:])]
        if len(r) >= 8 and (r[-1].r - r[0].l) > 0.8 * (x1 - x0) and max(gaps) < 0.9 * r[0].size:
            prose += 1
            if prose >= 3:
                return True
        else:
            prose = 0
    return False


# ---------------------------------------------------------------- rows and columns
def _rows(words) -> list[list]:
    """Words into rows by height (top first), each row left to right."""
    return [ln.words for ln in _lay.lines_of(words)]


def _gutters(rows, x0, x1, size, allow: int = 0):
    """The gaps that run down through `rows` between x0 and x1: stretches at least 0.6 of the type size wide
    that the words of at most `allow` rows touch. [(left, right)]."""
    step = 0.5
    n = int((x1 - x0) / step) + 1
    cover = [0] * n
    for r in rows:
        seen = set()
        for w in r:
            a, b = int((w.l - x0) / step), int((w.r - x0) / step)
            for k in range(max(0, a), min(n, b + 1)):
                seen.add(k)
        for k in seen:
            cover[k] += 1
    out, start = [], None
    for k in range(n + 1):
        free = k < n and cover[k] <= allow
        if free and start is None:
            start = k
        elif not free and start is not None:
            a, b = x0 + start * step, x0 + k * step
            if b - a >= 0.6 * size and start > 0 and k < n:
                out.append((a, b))
            start = None
    # the white space before the first word and after the last is not a gap between columns
    used = [k for k in range(n) if cover[k] > allow]
    if not used:
        return []
    lo, hi = x0 + used[0] * step, x0 + (used[-1] + 1) * step
    return [(a, b) for a, b in out if a >= lo and b <= hi]


def _columns(gutters, x0, x1):
    edges = [x0 - 1e6] + [(a + b) / 2 for a, b in gutters] + [x1 + 1e6]
    return list(zip(edges, edges[1:]))


def _place(row, cols):
    """A row's words in their columns: (cells: list of lists of words, crossings: words that lie across a
    boundary between two columns)."""
    cells = [[] for _ in cols]
    crossing = 0
    for w in row:
        cx = (w.l + w.r) / 2
        for j, (a, b) in enumerate(cols):
            if a <= cx < b:
                cells[j].append(w)
                if (w.l < a - 0.5 and j > 0) or (w.r > b + 0.5 and j < len(cols) - 1):
                    crossing += 1
                break
    return cells, crossing


def _spans(row, cols, extents, gap, short_rules=()):
    """A header row over other header rows: each run of words (cut at gaps wider than `gap`) with the columns
    it stands over. A short rule right under it says exactly which (the columns whose text is under that rule);
    otherwise the columns whose text it reaches over."""
    out = []
    for seg in _lay.Line(row).segments(gap):
        rule = None
        for y, a, b in short_rules:
            if a - 3 <= (seg.l + seg.r) / 2 <= b + 3:
                rule = (a, b)
        if rule:
            over = [j for j, (lo, hi) in enumerate(extents) if rule[0] - 2 <= (lo + hi) / 2 <= rule[1] + 2]
        else:
            over = [j for j, (lo, hi) in enumerate(extents) if min(seg.r, hi) - max(seg.l, lo) > 1.5]
        if not over:
            over = [j for j, (a, b) in enumerate(cols) if seg.l < b - 1.5 and seg.r > a + 1.5]
        out.append((seg, over))
    return out


def _build(L, words, x0, x1, header_y=None, short_rules=(), ruled=True) -> dict:
    """Rows and columns from the words of a table's region. header_y: the height of the rule under the header
    (rows above it are header rows). Returns {"rows", "confidence", "why"}."""
    why: list[str] = []
    rows = _rows(words)
    if len(rows) < 2:
        return {"rows": [], "confidence": "low", "why": ["too few rows"]}
    if len(rows) > MAX_ROWS:
        return {"rows": [], "confidence": "low", "why": ["too many rows"]}
    size = sorted(w.size for w in words)[len(words) // 2]
    head = [r for r in rows if header_y is not None and min(w.b for w in r) > header_y - 1]
    body = [r for r in rows if r not in head]
    if header_y is None or not body:
        head, body = rows[:1], rows[1:]
    if not body:
        return {"rows": [], "confidence": "low", "why": ["no rows under the header"]}
    # a row of the body that is one run of text (a heading for the rows under it) is not what columns are told from
    gap = max(0.65 * size, 4.0)
    plain = [r for r in body if len(_lay.Line(r).segments(gap)) > 1] or body
    gut = _gutters(plain, x0, x1, size, 0)
    # the header's last row has one label for each column (a label may be wider than the values under it), so
    # it takes part, unless that loses columns (then it spans them)
    with_head = _gutters(plain + head[-1:], x0, x1, size, 0)
    if gut and len(with_head) == len(gut):
        gut = with_head
    if not gut and len(plain) >= 4:
        gut = _gutters(plain, x0, x1, size, 1)
        if gut:
            why.append("a row crosses the gaps between columns")
    if not gut:
        return {"rows": [], "confidence": "low", "why": ["no columns could be told apart"]}
    cols = _columns(gut, x0, x1)
    if len(cols) > MAX_COLS:
        return {"rows": [], "confidence": "low", "why": ["too many columns"]}
    out_body, crossings = [], 0
    extents = [[1e9, -1e9] for _ in cols]
    tops = []
    for r in body:
        tops.append(sum(w.cy for w in r) / len(r))
        if len(_lay.Line(r).segments(gap)) == 1 and r not in plain:   # a heading for the rows under it
            out_body.append([_cell(sorted(r, key=lambda w: w.l))] + [""] * (len(cols) - 1))
            continue
        cells, cr = _place(r, cols)
        crossings += cr
        out_body.append([_cell(c) for c in cells])
        for j, c in enumerate(cells):
            for w in c:
                extents[j] = [min(extents[j][0], w.l), max(extents[j][1], w.r)]
    extents = [tuple(e) if e[0] <= e[1] else (max(a, x0), min(b, x1)) for e, (a, b) in zip(extents, cols)]
    # ---- the header: one row, or several joined column by column
    labels = [[] for _ in cols]
    for k, r in enumerate(head):
        last = k == len(head) - 1
        if last and len(head) == 1:
            cells, cr = _place(r, cols)
            if cr:
                why.append("a header cell crosses the gaps between columns")
            for j, c in enumerate(cells):
                if c:
                    labels[j].append(_cell(c))
            continue
        under = [s for s in short_rules if 0 < min(w.b for w in r) - s[0] + 4 < 2.2 * size]
        for seg, over in _spans(r, cols, extents, gap, under):
            for j in over:
                labels[j].append(_cell(seg.words))
    header = [" ".join(p for p in parts if p) for parts in labels]
    # ---- a cell's text that runs on to a second line: a row with nothing in the first column and only words
    pitches = sorted(a - b for a, b in zip(tops, tops[1:]))
    pitch = pitches[len(pitches) // 2] if pitches else 0.0
    merged: list[list[str]] = []
    carry = ""        # the first line of a first cell that goes on in the next row
    for k, r in enumerate(out_body):
        filled = [j for j, c in enumerate(r) if c]
        if carry:
            r = [(carry + " " + r[0]).strip()] + r[1:]
            carry = ""
        elif merged and filled and not r[0] and len(filled) <= max(1, len(cols) // 2) \
                and not any(_numeric(r[j]) for j in filled) and all(merged[-1][j] for j in filled):
            for j in filled:
                merged[-1][j] = (merged[-1][j] + " " + r[j]).strip()
            continue
        # only its first cell has text, and the next row is set closer under it than rows are: one cell on two lines
        if filled == [0] and k + 1 < len(out_body) and pitch and tops[k] - tops[k + 1] < 0.9 * pitch \
                and out_body[k + 1][0] and not _numeric(r[0]):
            carry = r[0]
            continue
        merged.append(r)
    out_body = merged
    table = [header] + out_body
    # ---- how far to trust it
    ncols = len(cols)
    if ncols < 2:
        why.append("only one column")
    if crossings:
        why.append("cells cross the gaps between columns")
    full_rows = [r for r in out_body if any(r[1:])]          # not the headings for the rows under them
    empty = sum(1 for r in full_rows for c in r if not c)
    if not full_rows or empty > 0.34 * ncols * len(full_rows):
        why.append("many empty cells")
    if not ruled:
        counts = {len([c for c in r if c]) for r in out_body}
        if len(counts) > 1 or (header and len([c for c in header if c]) != ncols):
            why.append("rows have different numbers of cells and there are no rules")
    if any("\ufffd" in c or any(0xE000 <= ord(ch) <= 0xF8FF for ch in c) for r in table for c in r):
        why.append("characters with no meaning in the text")
    if not any(any(ch.isalnum() for ch in c) for c in header):
        why.append("no header")
    return {"rows": table, "confidence": "low" if why else "high", "why": why}


def _grid(L, g, vr) -> dict | None:
    """A fully ruled table: the cells are the boxes between its rules. A cell with no rule between it and the
    next (a merged cell) spans both columns: in the header its text stands for each of them, in the body it is
    written once. None if the rules are not a grid."""
    ys = sorted({round(y, 1) for y in g["ys"]}, reverse=True)
    top, bottom = ys[0], ys[-1]
    lines = sorted((x, y0, y1) for x, y0, y1 in vr if g["x0"] - 3 <= x <= g["x1"] + 3 and y1 - y0 >= 0.3 * (top - bottom)
                   and y0 <= bottom + 3 and y1 <= top + 3)
    cols: list[float] = []
    reach: list[list] = []          # for each column line, the stretches it is drawn over
    for x, y0, y1 in lines:
        if cols and x - cols[-1] <= 3:
            reach[-1].append((y0, y1))
        else:
            cols.append(x)
            reach.append([(y0, y1)])
    if len(cols) < 3 or len(ys) < 3:
        return None
    full = [y for y in ys if any(abs(r[0] - y) < 0.6 and r[2] - r[1] >= 0.9 * (cols[-1] - cols[0]) for r in g["rules"])]
    if len(full) < 3:
        return None
    ys = full
    words = [w for w in L.words if cols[0] - 1 <= (w.l + w.r) / 2 <= cols[-1] + 1 and bottom - 1 <= w.cy <= top + 1]
    size = sorted(w.size for w in words)[len(words) // 2] if words else 10.0
    table, why = [], []
    for k, (hi, lo) in enumerate(zip(ys, ys[1:])):
        mid = (hi + lo) / 2
        drawn = [any(y0 - 1 <= mid <= y1 + 1 for y0, y1 in rs) for rs in reach]   # is each column line there in this row
        row, j = [], 0
        while j < len(cols) - 1:
            e = j + 1
            while e < len(cols) - 1 and not drawn[e]:
                e += 1
            a, b = cols[j], cols[e]
            inside = [w for w in words if a <= (w.l + w.r) / 2 < b and lo <= w.cy < hi]
            if any(w.l < a - 1 or w.r > b + 1 for w in inside):
                why.append("text crosses a rule between cells")
            cell_lines = _lay.lines_of(inside) if inside else []
            if any(len(ln.segments(max(2.0 * size, 9.0))) > 1 for ln in cell_lines):
                why.append("a cell holds text set far apart, as if it were several cells")
            text = " ".join(_cell(ln.words) for ln in cell_lines)
            row.extend([text] * (e - j) if k == 0 else [text] + [""] * (e - j - 1))
            j = e
        table.append(row)
    if len(table) < 2:
        return None
    if any("\ufffd" in c or any(0xE000 <= ord(ch) <= 0xF8FF for ch in c) for r in table for c in r):
        why.append("characters with no meaning in the text")
    if not any(c for c in table[0]):
        why.append("no header")
    return {"rows": table, "confidence": "low" if why else "high", "why": why,
            "box": (cols[0], ys[-1], cols[-1], ys[0])}


# ---------------------------------------------------------------- the tables of a page
def tables(L, page: int) -> list[dict]:
    """The tables on a page (page: its number from 1): [{"kind": "table", "n", "label", "caption", "page",
    "box", "rows" (header first; [] when the confidence is low), "confidence": "high" | "low", "why": [...],
    "ruled": bool}]."""
    if not L.words or L.rotation:
        return []
    caps = captions(L)
    groups = _rule_groups(L, caps)
    out, used_caps, used_groups = [], set(), set()
    reach = max(40.0, 4.5 * L.body)

    def near(c, g):
        """How far the caption is from the group (None: not beside it)."""
        cl, cb, cr, ct = c["box"]
        if min(cr, g["x1"]) - max(cl, g["x0"]) < 0.3 * min(cr - cl, g["x1"] - g["x0"]):
            return None
        top, bottom = g["ys"][0], g["ys"][-1]
        if cb >= top - 2 and cb - top <= reach:
            return cb - top
        if ct <= bottom + 2 and bottom - ct <= reach:
            return bottom - ct + 0.5
        return None

    pairs = sorted(((d, ci, gi) for ci, c in enumerate(caps) for gi, g in enumerate(groups)
                    if (d := near(c, g)) is not None), key=lambda p: p[0])
    for _d, ci, gi in pairs:
        if ci in used_caps or gi in used_groups:
            continue
        used_caps.add(ci)
        used_groups.add(gi)
        out.append(_from_rules(L, groups[gi], caps[ci], page))
    for gi, g in enumerate(groups):          # a grid with no caption is still a table
        if gi in used_groups:
            continue
        t = _grid(L, g, L.vrules)
        if t:
            out.append({"kind": "table", "n": "", "label": "Table", "caption": "", "page": page, "ruled": True, **t})
    for ci, c in enumerate(caps):            # a caption with no rules: columns lined up by white space
        if ci in used_caps:
            continue
        t = _from_space(L, c, page, [o["box"] for o in out])
        if t:
            out.append(t)
    out.sort(key=lambda t: -t["box"][3])
    for t in out:
        t["box"] = [round(v, 2) for v in t["box"]]
        if t["confidence"] == "low":
            t["rows"] = []
    return out


def _from_rules(L, g, cap, page: int) -> dict:
    base = {"kind": "table", "n": cap["n"], "label": f"Table {cap['n']}", "caption": cap["text"], "page": page,
            "ruled": True}
    grid = _grid(L, g, L.vrules)
    if grid:
        return {**base, **grid}
    top, bottom = g["ys"][0], g["ys"][-1]
    x0, x1 = g["x0"], g["x1"]
    width = x1 - x0
    full = [r for r in g["rules"] if r[2] - r[1] >= 0.9 * width]
    short = [r for r in g["rules"] if r[2] - r[1] < 0.9 * width]
    inner = [r[0] for r in full if bottom + 1 < r[0] < top - 1]
    words = [w for w in L.words if x0 - 3 <= (w.l + w.r) / 2 <= x1 + 3 and bottom < w.cy < top]
    box = (x0, bottom, x1, top)
    if not words:
        return {**base, "rows": [], "confidence": "low", "why": ["nothing between the rules"], "box": box}
    header_y = max(inner) if inner else None
    if header_y is not None:   # a rule under the header only if few rows are above it
        above = len(_rows([w for w in words if w.cy > header_y]))
        if above > 4:
            header_y = None
    t = _build(L, words, x0, x1, header_y, short, ruled=True)
    if L.bad and any(0xE000 <= ord(c[1]) <= 0xF8FF or c[1] == "\ufffd" for w in words for c in w.chars):
        t["why"].append("characters with no meaning in the text")
        t["confidence"] = "low"
    return {**base, **t, "box": box}


def _from_space(L, cap, page: int, taken) -> dict | None:
    """The rows under a caption that has no rules near it."""
    cl, cb, cr, ct = cap["box"]
    gap = max(0.65 * L.body, 4.0)
    wide = max(9.0, 2.2 * L.body)
    # the column of text the caption stands in: as wide as the running text over and under it
    lo, hi = cl, cr
    segs = [s for ln in L.lines for s in ln.segments(wide) if s.l < cr and s.r > cl and len(s.words) >= 6]
    if segs:
        widest = max(s.r - s.l for s in segs)
        col = [s for s in segs if s.r - s.l > 0.6 * widest]
        lo, hi = min(cl, min(s.l for s in col)), max(cr, max(s.r for s in col))
    rows, last = [], cb
    pitch = None
    x0 = x1 = None
    for ln in L.lines[cap["line"] + 1:]:
        if ln.t > cb + 1:
            continue
        words = [w for w in ln.words if w.r > lo - 4 and w.l < hi + 4]
        if not words:
            continue
        top = max(w.t for w in words)
        if last - top > (2.6 * (pitch or 1.6 * L.body)):
            break
        cells = _lay.Line(words).segments(gap)
        if len(cells) < 2:
            if rows:
                break
            if cb - top > 3 * L.body:
                break
            continue
        if rows:
            pitch = (rows[-1][0].cy - words[0].cy) if pitch is None else pitch
        rows.append(words)
        last = min(w.b for w in words)
        x0 = min(w.l for w in words) if x0 is None else min(x0, min(w.l for w in words))
        x1 = max(w.r for w in words) if x1 is None else max(x1, max(w.r for w in words))
        if len(rows) >= MAX_ROWS:
            break
    if len(rows) < 3:
        return None
    words = [w for r in rows for w in r]
    box = (x0, min(w.b for w in words), x1, max(w.t for w in words))
    if any(box[0] < b[2] and box[2] > b[0] and box[1] < b[3] and box[3] > b[1] for b in taken):
        return None
    t = _build(L, words, x0, x1, None, (), ruled=False)
    return {"kind": "table", "n": cap["n"], "label": f"Table {cap['n']}", "caption": cap["text"], "page": page,
            "ruled": False, **t, "box": box}


# ---------------------------------------------------------------- as CSV and as markdown
def to_csv(rows: list[list[str]]) -> str:
    """The rows as CSV (commas; a cell with a comma, a quote or a line break is quoted). The cells' text is
    written as it is."""
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    for r in rows:
        w.writerow(r)
    return buf.getvalue()


def to_markdown(rows: list[list[str]]) -> str:
    """The rows as a markdown table, the first row as its header."""
    if not rows:
        return ""
    n = max(len(r) for r in rows)

    def esc(c: str) -> str:
        return " ".join(str(c).split()).replace("\\", "\\\\").replace("|", "\\|")
    lines = []
    for k, r in enumerate(rows):
        cells = [esc(c) for c in r] + [""] * (n - len(r))
        lines.append("| " + " | ".join(cells) + " |")
        if k == 0:
            lines.append("|" + "|".join(" --- " for _ in range(n)) + "|")
    return "\n".join(lines) + "\n"
