"""Two things a status deck has, drawn by the app in every theme and on every template:

  a gantt chart     a "timeline" slide whose events have an "end" (two or more of them): each event is a bar from
                    its "date" to its "end" under a ruler of weeks, months, quarters or years, one line for each
                    "row" (events with the same row share a line; without a row, each event has its own), an event
                    without an end a milestone, and a line for today when the slide asks.
  a priority column a table column whose cells all read High, Medium, Low (or Critical, P0 to P4): each cell is
                    filled with the colour of its level. The slide can name the column ("priority": "Risk").

Both are part of what app/slides_design.py draws (its _timeline and _table call in here), so the preview, the .pptx
and the PDF show the same.
"""
from __future__ import annotations

import datetime
import re

from . import slides_design as D
from . import slides_system as G

MAX_ROWS = 14
LEVELS = {  # fill, text
    "high": ("#C62828", "#FFFFFF"), "medium": ("#F2A900", "#1A1A1A"), "low": ("#2E7D32", "#FFFFFF"),
}
_LEVEL_OF = {"critical": "high", "urgent": "high", "blocker": "high", "highest": "high", "high": "high", "major": "high",
             "p0": "high", "p1": "high", "must": "high",
             "medium": "medium", "med": "medium", "mid": "medium", "normal": "medium", "moderate": "medium", "p2": "medium", "should": "medium",
             "low": "low", "lowest": "low", "minor": "low", "p3": "low", "p4": "low", "could": "low"}
_PRIORITY_HEAD = re.compile(r"^\W*(priority|prio|severity|urgency|risk|importance|criticality)\W*$", re.I)


def level_of(text) -> str | None:
    """"high", "medium" or "low" for a cell that names a priority, else None."""
    return _LEVEL_OF.get(" ".join(str(text or "").lower().replace("*", "").split()))


def priority_column(cols: list, rows: list, named=None) -> int | None:
    """Which column of a table is its priority column (from 0), else None: the one the slide names, or one whose
    cells (two or more) all name a level."""
    n = max([len(cols)] + [len(r) for r in rows] + [0])

    def levels(ci):
        cells = [str(r[ci]).strip() for r in rows if ci < len(r) and str(r[ci]).strip()]
        return cells, [c for c in cells if level_of(c)]

    if isinstance(named, int) and not isinstance(named, bool) and 1 <= named <= n:
        return named - 1 if levels(named - 1)[1] else None
    if isinstance(named, str) and named.strip():
        for ci, c in enumerate(cols):
            if str(c).strip().lower() == named.strip().lower():
                return ci if levels(ci)[1] else None
    best = None
    for ci in range(n):
        cells, good = levels(ci)
        if len(good) >= 2 and len(good) == len(cells):
            if ci < len(cols) and _PRIORITY_HEAD.match(str(cols[ci])):
                return ci
            best = ci if best is None else best
    return best


def priority_cells(cols: list, rows: list, named=None) -> dict:
    """{"row_column": {"fill", "color"}} for the cells of a table's priority column (rows count from 1: the header
    is row 0), {} for a table without one."""
    ci = priority_column(cols, rows, named)
    if ci is None:
        return {}
    out = {}
    for ri, r in enumerate(rows):
        lv = level_of(r[ci]) if ci < len(r) else None
        if lv:
            fill, ink = LEVELS[lv]
            out[f"{ri + 1}_{ci}"] = {"fill": fill, "color": ink}
    return out


# ---------------------------------------------------------------- a gantt chart
_MONTH_ONLY = re.compile(r"^\s*(?:\d{4}[-/]\d{1,2}|[A-Za-z]{3,9}\.?,?\s+\d{4})\s*$")
_QUARTER = re.compile(r"^\s*(?:q([1-4])[\s,/-]*(\d{4})|(\d{4})[\s,/-]*q([1-4]))\s*$", re.I)
_YEAR = re.compile(r"^\s*(?:fy\s*)?(\d{4})\s*$", re.I)


def day_of(text, end: bool = False) -> float | None:
    """A bar's start or end as a day number: a date that names only a month, a quarter or a year starts on its first
    day and ends on its last."""
    d = D.parse_date(text)
    if d is None:
        return None
    t = str(text or "")
    day = datetime.date.fromordinal(int(d))
    m = _QUARTER.match(t)
    if m:
        q, y = int(m.group(1) or m.group(4)), int(m.group(2) or m.group(3))
        first = datetime.date(y, 3 * q - 2, 1)
        last = (datetime.date(y + (q == 4), 3 * q % 12 + 1, 1) - datetime.timedelta(days=1))
        return float((last if end else first).toordinal())
    if _YEAR.match(t):
        return float(datetime.date(day.year, 12, 31).toordinal() if end else datetime.date(day.year, 1, 1).toordinal())
    if _MONTH_ONLY.match(t):
        first = day.replace(day=1)
        nxt = datetime.date(first.year + (first.month == 12), first.month % 12 + 1, 1)
        return float((nxt - datetime.timedelta(days=1)).toordinal() if end else first.toordinal())
    return d


def is_gantt(events: list[dict]) -> bool:
    """Two or more events with a start and an end that can be read: the slide is drawn as bars."""
    days = [(day_of(e.get("date")), day_of(e.get("end"), True)) for e in events or []]
    return sum(1 for a, b in days if a is not None and b is not None and b >= a) >= 2


def bars(events: list[dict]) -> tuple[list[str], list[dict]]:
    """(the lines' names in order, the bars: {"row" (its line), "a", "b" (days; b None for a milestone), "title"})."""
    rows: list[str] = []
    out = []
    for e in events:
        a = day_of(e.get("date"))
        b = day_of(e.get("end"), True) if e.get("end") else None
        if a is None and b is None:
            continue
        if a is None:
            a, b = b, None
        if b is not None and b < a:
            a, b = b, a
        name = str(e.get("row") or e.get("title") or "").strip()
        if name not in rows:
            if len(rows) >= MAX_ROWS:
                continue
            rows.append(name)
        out.append({"row": rows.index(name), "a": a, "b": b, "title": str(e.get("title") or ""), "own": not e.get("row")})
    return rows, out


def draw(prims: list, s: dict, t: dict, ctx: dict, events: list[dict], y: float) -> bool:
    """The gantt chart under the slide's title (y: where the content starts, a fraction of the height)."""
    W, H = D.W, D.H
    x, w = G.span(1, 12)
    cp, cap_h = D._caption(s, t, w)
    room = G.BOTTOM - y - cap_h
    names, items = bars(events)
    n = max(1, len(names))
    css = t["body"][1]
    band = D.TIMELINE_BAND / H
    row_h = min(0.095, (room - band - 0.012) / n)
    size = 10.5
    widest = lambda z: max((G.width(nm, z, css) for nm in names), default=0.0) / W
    for z in (18.0, 16.0, 14.0, 12.0, 10.5):
        if z * 1.5 / H <= row_h and widest(z) <= w * 0.30:
            size = z
            break
    label_w = max(min(w * 0.30, widest(size) + 14.0 / W), w * 0.12)
    gx, gw = x + label_w, w - label_w
    total = band + 0.012 + row_h * n
    top = D._middle(y, G.BOTTOM - cap_h, total)
    d0 = min(b["a"] for b in items)
    d1 = max((b["b"] if b["b"] is not None else b["a"]) for b in items)
    today, d0, d1 = D._with_today(s, D.parse_date(ctx.get("date")) or datetime.date.today().toordinal(), d0, d1)
    span_ = max(d1 - d0, 1.0)
    a0, a1 = d0 - span_ * 0.02, d1 + span_ * 0.02
    X = lambda d: gx + (d - a0) / (a1 - a0) * gw
    outline = t.get("card") in ("outline", "board")
    ground = t["bg"] if outline else t["surface"]
    # the lines, every other one tinted, and their names
    ry = top + band + 0.012
    for i, nm in enumerate(names):
        if i % 2 == 0:
            prims.append(D._rect(x, ry + i * row_h, w, row_h, None if outline else t["surface"], line=t["rule"] if outline else None,
                                 lw=0.5, role="gantt-row"))
        long = G.width(nm, size, css, False) / W > label_w - 12.0 / W + 0.0005 or size * 1.5 / H > row_h  # only then is it shrunk
        prims.append(D._text(x + 6.0 / W, ry + i * row_h, label_w - 12.0 / W, row_h, [D._para(nm, size, t, line=1.1)], valign="m",
                             role="gantt-label", **({"fit": True} if long else {})))
    # the ruler: the finest unit whose labels fit beside each other, its ticks drawn down through the lines
    prims.append(D._rect(gx, top, gw, band, None if outline else t["surface"], line=t["rule"], lw=0.75, role="axis"))
    grid = lambda at: [{**D._line(at, top, at, ry + n * row_h, t["rule"], 0.5), "role": "gantt-grid"}] if at > gx + 1.0 / W else []
    tag = D._ruler(prims, t, a0, a1, X, (gx, gx + gw), (gx, gx + gw), top, today, grid)
    # the bars
    fill = G.pick(t["accent"], [t["bg"], ground], G.AA_LARGE, [t.get("deep") or "", t["ink"]])
    mark = G.pick(t["accent2"], [ground, t["bg"]], G.AA_LARGE, [t["accent"], t["ink"]])
    on = "#FFFFFF" if G.luminance(fill) < 0.45 else "#1A1A1A"
    bh = row_h * 0.56
    for b in items:
        by = ry + b["row"] * row_h + (row_h - bh) / 2
        if b["b"] is None:  # a milestone: a dot on its day
            r = bh * 0.42
            rw = r * H / W
            prims.append(D._oval(X(b["a"]) - rw, by + bh / 2 - r, 2 * rw, 2 * r, mark, mark, lw=1.0, role="gantt-milestone"))
            continue
        bx, bw = X(b["a"]), max(X(b["b"]) - X(b["a"]), 3.0 / W)
        prims.append(D._rect(bx, by, bw, bh, fill, radius=0.28, role="gantt-bar"))
        if not b["own"] and b["title"]:  # several bars on a line: each says what it is, when its words fit in it
            lz = min(size, 12.0)
            if G.width(b["title"], lz, css, True) / W + 10.0 / W <= bw and lz * 1.25 / H <= bh:
                prims.append(D._text(bx + 5.0 / W, by, bw - 10.0 / W, bh, [D._para(b["title"], lz, t, color=on, bold=True, line=1.0)],
                                     valign="m", role="gantt-bar-label"))
    if today is not None:
        D._mark_today(prims, t, X(today), top - 0.012, ry + n * row_h + 0.008, tag, top, mark)
    if cp:
        prims.append(D._text(x, G.BOTTOM - cap_h + 0.012, w, cap_h - 0.012, cp, role="caption"))
    return False
