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
    from .slides_design import parse_date
    d = parse_date(text)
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
    n = 0
    for e in events or []:
        a, b = day_of(e.get("date")), day_of(e.get("end"), True)
        if a is not None and b is not None and b >= a:
            n += 1
    return n >= 2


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
    from . import slides_design as D
    from . import slides_system as G
    W, H = D.W, D.H
    x, w = G.span(1, 12)
    cap = s.get("caption") or ""
    cp = [D._para(cap, G.LABEL, t, color=t["muted"], italic=True)] if cap else []
    cap_h = min(0.09, D.text_height(cp, W * w) / H + 0.02) if cap else 0.0
    room = G.BOTTOM - y - cap_h
    names, items = bars(events)
    n = max(1, len(names))
    css = t["body"][1]
    band = D.TIMELINE_BAND / H
    row_h = min(0.095, (room - band - 0.012) / n)
    size = 10.5
    for z in (18.0, 16.0, 14.0, 12.0, 10.5):
        widest = max((G.width(nm, z, css, False) for nm in names), default=0.0) / W
        if z * 1.5 / H <= row_h and widest <= w * 0.30:
            size = z
            break
    label_w = min(w * 0.30, max((G.width(nm, size, css, False) for nm in names), default=0.0) / W + 14.0 / W)
    label_w = max(label_w, w * 0.12)
    gx, gw = x + label_w, w - label_w
    total = band + 0.012 + row_h * n
    top = D._middle(y, G.BOTTOM - cap_h, total)
    d0 = min(b["a"] for b in items)
    d1 = max((b["b"] if b["b"] is not None else b["a"]) for b in items)
    today = None
    if s.get("today"):
        if s["today"] is True:
            today = D.parse_date(ctx.get("date")) or float(datetime.date.today().toordinal())
            today = float(int(today))
        else:
            today = D.parse_date(s["today"])
    span_ = max(d1 - d0, 1.0)
    if today is not None and d0 - span_ * 0.5 <= today <= d1 + span_ * 0.5:
        d0, d1 = min(d0, today), max(d1, today)
    else:
        today = None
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
    tz = G.LABEL
    tick_w = lambda lab: G.width(lab, tz, css) / W + 6.0 / W
    fits = lambda labs: sum(tick_w(lab) + 8.0 / W for lab in labs) <= gw
    ticks = D._axis_ticks(a0, a1, fits)
    tag_w = G.width("Today", tz, css, True) / W + 8.0 / W
    today_box = None
    if today is not None:
        tx = X(today)
        left = tx + tag_w > gx + gw
        today_box = (tx - tag_w, tx) if left else (tx, tx + tag_w)
    last, year = gx, None
    for d, short, long_ in ticks:
        tx_ = X(d)
        if tx_ > gx + 1.0 / W:
            prims.append({**D._line(tx_, top, tx_, ry + n * row_h, t["rule"], 0.5), "role": "gantt-grid"})
        yr = datetime.date.fromordinal(int(d)).year
        lab = long_ if yr != year else short
        tw = tick_w(lab)
        if tx_ + 4.0 / W < last or tx_ + tw > gx + gw - 2.0 / W:
            continue
        if today_box and not (tx_ + tw < today_box[0] - 2.0 / W or tx_ > today_box[1] + 2.0 / W):
            continue
        year = yr
        prims.append(D._text(tx_ + 4.0 / W, top, tw, band, [D._para(lab, tz, t, color=t["muted"], line=1.0)], valign="m", role="tick"))
        last = tx_ + tw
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
            prims.append({"type": "oval", "x": X(b["a"]) - rw, "y": by + bh / 2 - r, "w": 2 * rw, "h": 2 * r, "fill": mark, "line": mark,
                          "lw": 1.0, "role": "gantt-milestone"})
            continue
        bx, bw = X(b["a"]), max(X(b["b"]) - X(b["a"]), 3.0 / W)
        prims.append(D._rect(bx, by, bw, bh, fill, radius=0.28, role="gantt-bar"))
        if not b["own"] and b["title"]:  # several bars on a line: each says what it is, when its words fit in it
            lz = min(size, 12.0)
            if G.width(b["title"], lz, css, True) / W + 10.0 / W <= bw and lz * 1.25 / H <= bh:
                prims.append(D._text(bx + 5.0 / W, by, bw - 10.0 / W, bh, [D._para(b["title"], lz, t, color=on, bold=True, line=1.0)],
                                     valign="m", role="gantt-bar-label"))
    if today is not None:
        tx = X(today)
        prims.append({**D._line(tx, top - 0.012, tx, ry + n * row_h + 0.008, mark, 2.0), "role": "today"})
        prims.append(D._text(today_box[0] + 4.0 / W, top, tag_w - 4.0 / W, band, [D._para("Today", tz, t, color=mark, bold=True, line=1.0)],
                             valign="m", role="today-tag"))
    if cap:
        prims.append(D._text(x, G.BOTTOM - cap_h + 0.012, w, cap_h - 0.012, cp, role="caption"))
    return False
