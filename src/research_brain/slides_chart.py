"""A chart of the answer as a real PowerPoint chart in the .pptx: a chart part with its embedded workbook, so the
user can click it in PowerPoint, edit the numbers and restyle it.

read(src) reads the chart block the way the page does (static/figures.js expandSimple: the simple spec's kind,
data rows, x, y, series, error) and gives the chart as PowerPoint can hold it, or says why it stays a picture:

    {"kind": "bar" | "hbar" | "grouped" | "stacked" | "line" | "area" | "scatter",
     "xy": the x axis is a scale of numbers (PowerPoint's XY chart) and not a row of categories,
     "cats": [...], "series": [{"name", "values": [...], "x": [...] (xy), "plus": [...], "minus": [...]}],
     "x_title", "y_title", "title", "x_log", "y_log", "x_format", "y_format" (Excel number formats),
     "legend": "top" | "ends" | "", "labels": the value on each bar, "markers", "smooth", "dates", "fit"}

Only what PowerPoint draws the way the app does is a chart there: bars (grouped, stacked, horizontal), lines,
areas and scatters, with error bars. Heat maps, panels, box plots, histograms, timelines, raw Vega-Lite, a chart
with annotations or with the user's own styling from Edit figure stay the picture they are (why() says which).

add(slide, model, box, look) puts the chart on a slide. python-pptx writes the chart part (the DrawingML chart
XML as PowerPoint writes it); the workbook is written here with XlsxWriter (which python-pptx itself needs) in
the same layout, with the uncertainties in columns of their own that the error bars point at; then the chart is
styled like the app's: the series in the theme's colours in the app's order, the bundled font, the axis titles
with their units, the legend above the plot or each line named at its end, gridlines across only, a dash and a
marker per series.
"""
from __future__ import annotations

import datetime
import io
import json
import math
import re

# static/figures.js PAL.light.cat (tests/test_figure_palette.py): the series' colours after the theme's two accents
PALETTE = ("#215CBE", "#B4861C", "#86091A", "#478456", "#703E72", "#018ECC", "#6F6E0F", "#1E3E41")
MAX_SERIES = 8
FIG_WIDTH = 760.0     # the width a chart is drawn at for a slide (static/slides.js themedPromise), in px

KINDS = {
    "bar": "bar", "bars": "bar", "column": "bar", "columns": "bar", "bar chart": "bar", "bar-chart": "bar", "vbar": "bar",
    "hbar": "hbar", "horizontal bar": "hbar", "horizontal-bar": "hbar", "barh": "hbar",
    "grouped": "grouped", "grouped bar": "grouped", "grouped-bar": "grouped", "clustered": "grouped",
    "stacked": "stacked", "stacked bar": "stacked", "stacked-bar": "stacked",
    "line": "line", "lines": "line", "line chart": "line", "time series": "line", "timeseries": "line", "time-series": "line",
    "area": "area", "scatter": "scatter", "scatter plot": "scatter", "points": "scatter", "point": "scatter", "xy": "scatter",
    "heatmap": "heatmap", "heat map": "heatmap", "matrix": "heatmap", "histogram": "histogram", "hist": "histogram",
    "box": "box", "boxplot": "box", "box plot": "box", "dot": "dot", "lollipop": "dot", "timeline": "timeline",
    "field": "heatmap", "field map": "heatmap", "continuous heatmap": "heatmap", "filled contour": "heatmap",
    "contour map": "heatmap", "contour": "heatmap", "contourf": "heatmap", "surface": "heatmap", "3d": "heatmap",
    "mesh": "heatmap", "color map": "heatmap", "colormap": "heatmap", "density": "heatmap", "grid": "heatmap",
    "imshow": "heatmap", "pcolormesh": "heatmap",
    "line plot": "line", "plot": "auto", "chart": "auto", "scatterplot": "scatter", "bubble": "scatter", "column_chart": "bar",
    "errorbar": "bar", "error bar": "bar", "error bars": "bar", "violin": "box", "step": "line", "spline": "line", "curve": "line",
    "events": "timeline", "chronology": "timeline", "bar-chart-horizontal": "hbar", "horizontal": "hbar", "auto": "auto",
}
NOT_NATIVE = {"heatmap": "a heat map", "histogram": "a histogram", "box": "a box plot", "dot": "a dot plot",
              "timeline": "a timeline", "panels": "a figure of several panels"}

SEQUENCES = [
    ["before", "during", "after"], ["pre", "post"], ["pre-treatment", "post-treatment"], ["baseline", "follow-up", "followup", "end"],
    ["control", "treatment", "treated"], ["placebo", "drug"], ["old", "new"], ["past", "present", "future"],
    ["none", "very low", "low", "low-medium", "medium", "moderate", "medium-high", "high", "very high", "extreme"],
    ["small", "medium", "large", "extra large"], ["min", "mean", "median", "max"], ["first", "second", "third", "fourth", "fifth"],
    ["morning", "afternoon", "evening", "night"], ["spring", "summer", "autumn", "fall", "winter"],
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"],
    ["january", "february", "march", "april", "may", "june", "july", "august", "september", "october", "november", "december"],
    ["mon", "tue", "wed", "thu", "fri", "sat", "sun"], ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"],
    ["q1", "q2", "q3", "q4"], ["h1", "h2"], ["train", "validation", "val", "test"], ["training", "validation", "testing", "test"],
]
_PM = re.compile(r"^\s*([-+]?\d[\d,]*\.?\d*(?:e[-+]?\d+)?)\s*(?:±|\+/-|\+-|\+/−)\s*(\d[\d,]*\.?\d*(?:e[-+]?\d+)?)\s*([%a-zA-Zµμ/^\d]*)\s*$", re.I)
_NUM = re.compile(r"^([-+]?)\$?\s*(\d[\d,]*\.?\d*|\.\d+)(?:e([-+]?\d+))?\s*(%|[a-zA-Zµμ/]{0,6})?$", re.I)
_UNIT_END = re.compile(r"\d\s*(%|[a-zA-Zµμ/]{1,6})$")
_CALC = re.compile(r"\b(np|numpy|math)\.|\b(log|ln|log10|log2|exp|sqrt)\s*\(|\*\*")
_ERR_NAME = re.compile(r"^(err(or)?|sd|std|stdev|sem|se|uncertainty|ci|sigma|±)$", re.I)
_MONTHS = {"jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6, "jul": 7, "aug": 8, "sep": 9, "sept": 9, "oct": 10,
           "nov": 11, "dec": 12}
# what a chart may say that PowerPoint's own chart has no place for: with any of these it stays a picture
_EXTRAS = ("annotations", "annotate", "label", "labels", "pointSize", "bands", "band", "spans", "regions", "lines",
           "refLines", "reference", "references", "threshold", "thresholds", "highlight", "facet", "transform")


class NotNative(Exception):
    """The chart stays a picture: str(e) says what it is ("a heat map", "a chart with annotations")."""


def _num(v):
    if isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return v if math.isfinite(v) else None
    if not isinstance(v, str):
        return None
    s = v.strip().replace("\u2212", "-").replace("\u2013", "-")  # a minus sign or a dash written for one
    if not s:
        return None
    m = _NUM.match(s) if len(s) <= 100 else None
    if not m or ("," in m.group(2) and not re.match(r"^\d{1,3}(,\d{3})+(\.\d*)?$", m.group(2))):
        return None
    try:
        x = float(m.group(1) + m.group(2).replace(",", "") + ("e" + m.group(3) if m.group(3) else ""))
    except ValueError:
        return None
    if not math.isfinite(x):
        return None
    return int(x) if x == int(x) and "." not in m.group(2) and not m.group(3) else x


def _iso(v):
    if not isinstance(v, str):
        return None
    s = v.strip()
    m = re.match(r"^(\d{4})[-/](\d{1,2})(?:[-/](\d{1,2}))?(?:[T ].*)?$", s)
    if m:
        return f"{m.group(1)}-{int(m.group(2)):02d}-{int(m.group(3) or 1):02d}"
    m = re.match(r"^([A-Za-z]{3,9})\.?\s+(\d{1,2},?\s+)?(\d{4})$", s)
    if m:
        mo = _MONTHS.get(m.group(1)[:4].lower()) or _MONTHS.get(m.group(1)[:3].lower())
        if mo:
            return f"{m.group(3)}-{mo:02d}-{int(re.sub(r'[^0-9]', '', m.group(2))) if m.group(2) else 1:02d}"
    return None


def _is_year(x) -> bool:
    return isinstance(x, (int, float)) and not isinstance(x, bool) and float(x).is_integer() and 1000 <= x <= 2999


def _clean(rows: list) -> tuple[list[dict], set, dict]:
    """static/figures.js cleanRows: numbers written as text become numbers, "4.1 ± 0.3" splits into the value and
    <field>__err, dates become ISO dates; the unit each column was written with."""
    err_fields, written = set(), {}
    out = []
    for r in rows:
        if not isinstance(r, dict):
            continue
        o = {}
        for k, v in r.items():
            k = str(k)
            if isinstance(v, str):
                pm = _PM.match(v) if len(v) <= 100 else None
                if pm:
                    o[k] = float(pm.group(1).replace(",", ""))
                    o[k + "__err"] = float(pm.group(2).replace(",", ""))
                    err_fields.add(k)
                    continue
                n = _num(v)
                if n is not None and not re.match(r"^\d{4}[-/]\d", v.strip()):
                    o[k] = n
                    u = _UNIT_END.search(v.strip())
                    if u:
                        w = written.setdefault(k, {"labels": {}, "units": set()})
                        w["labels"][n] = v.strip()
                        w["units"].add(u.group(1))
                    continue
                if _CALC.search(v):
                    raise NotNative("a chart whose numbers are written as arithmetic")
                o[k] = _iso(v) or v
            elif isinstance(v, (list, dict)):
                raise NotNative("a chart whose rows hold lists")
            else:
                o[k] = v
        out.append(o)
    units = {}
    for k, w in written.items():
        every = all(r.get(k) in (None, "") or (isinstance(r.get(k), (int, float)) and r.get(k) in w["labels"]) for r in out)
        units[k] = {"labels": w["labels"], "unit": next(iter(w["units"])) if every and len(w["units"]) == 1 else None}
    return out, err_fields, units


def _kind_of(rows: list[dict], f: str) -> str:
    vals = [r.get(f) for r in rows if r.get(f) not in (None, "")]
    if not vals:
        return "cat"
    if all(isinstance(x, (int, float)) and not isinstance(x, bool) for x in vals):
        return "year" if all(_is_year(x) for x in vals) else "num"
    if all(isinstance(x, str) and _iso(x) for x in vals):
        return "date"
    return "cat"


def _seq_key(v) -> str:
    return re.sub(r"(?<![.\s])[.\s]+$", "", str(v).strip().lower())


def cat_order(values: list) -> list:
    """static/figures.js catOrder: first appearance in the data, unless the values are a known sequence (before /
    after, months, Q1 to Q4) or the same words told apart by a number ("Site 2" before "Site 10")."""
    seen = []
    for v in values:
        if v is not None and v != "" and not any(type(x) is type(v) and x == v for x in seen):
            seen.append(v)
    if len(seen) < 2:
        return seen
    keys = [_seq_key(v) for v in seen]
    for seq in SEQUENCES:
        def rank(k):
            if k in seq:
                return seq.index(k)
            return next((i for i, q in enumerate(seq) if k.startswith(q + " ") or k.endswith(" " + q)), -1)
        if all(rank(k) >= 0 for k in keys):
            return [v for v, _r, _i in sorted(((v, rank(keys[i]), i) for i, v in enumerate(seen)), key=lambda x: (x[1], x[2]))]
    m = [re.match(r"^(.*?)(\d+(?:\.\d+)?)(\D*)$", str(v)) for v in seen]
    if all(x and x.group(1) == m[0].group(1) and x.group(3) == m[0].group(3) for x in m):
        return [v for v, _n, _i in sorted(((v, float(m[i].group(2)), i) for i, v in enumerate(seen)), key=lambda x: (x[1], x[2]))]
    return seen


def _human(f: str) -> str:
    s = re.sub(r"\s+", " ", re.sub(r"_+", " ", re.sub(r"__err$", "", str(f)))).strip()
    return s[:1].upper() + s[1:]


def _field(v):
    if isinstance(v, str) and v:
        return {"field": v}
    if isinstance(v, dict) and v.get("field"):
        return dict(v)
    return None


def _title(fs, fallback: str = "") -> str:
    if not fs:
        return fallback
    base = str(fs["title"]) if fs.get("title") is not None else _human(fs["field"])
    return f"{base} ({fs['unit']})" if fs.get("unit") and "(" not in base else base


def _name(v) -> str:
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return str(v)


def _step(lo: float, hi: float, n: float) -> float:
    """The round step between about n ticks from lo to hi (1, 2 or 5 times a power of ten), as d3 picks it."""
    raw = (hi - lo) / max(1.0, n)
    mag = 10 ** math.floor(math.log10(raw))
    e = raw / mag
    return (10 if e >= 7.0711 else 5 if e >= 3.1623 else 2 if e >= 1.4142 else 1) * mag


def _nice(lo: float, hi: float, n: float, log: bool = False) -> tuple[float, float, float | None]:
    """(low end, high end, step between ticks) of an axis as the page's charts round it for about n ticks (Vega's
    "nice" scale): the step is None on a log axis."""
    if log:
        return 10 ** math.floor(math.log10(lo)), 10 ** math.ceil(math.log10(hi)), None
    if not hi > lo:
        return lo - 1, hi + 1, None
    st = _step(lo, hi, n)
    a, b = round(math.floor(lo / st + 1e-9) * st, 12), round(math.ceil(hi / st - 1e-9) * st, 12)
    return a, b, _step(a, b, n)


# static/figures.js PLACEHOLDER: a title that says nothing ("X", "Group", "Chart of results"). The page drops one
# over categories or dates, and as the chart's own title
_PLACEHOLDER = re.compile("^(" + "|".join([
    r"x|y|z|val|vals|value|values|data|var|variable|cat|category|categories|group|groups|item|items|label|labels|name|names|field|series",
    r"col(umn)? ?\d*|[xyz][- ]?(axis|label|value|values|title)|(x|y|value|data|series|group|category) ?\d+",
    r"title|untitled|chart|figure|plot|graph|histogram|heatmap|results?|(chart|figure|plot|graph|axis) title",
    r"(my|new|sample|example|test|untitled|a|the) (chart|plot|graph|figure)",
    r"(bar|line|scatter|area|pie|column) ?(chart|plot|graph)",
    r"((bar |line )?chart|plot|graph|figure|summary|overview) of (the )?(results?|data|values?)",
    r"(x|y|val|value|values|data) (vs\.?|versus|by|over|against|per) (x|y|val|value|category|group|time|name|label)",
]) + ")$", re.I)


def is_placeholder(t) -> bool:
    return bool(_PLACEHOLDER.match(re.sub(r"\s+", " ", re.sub(r"(?<![.:!])[.:!]+$", "", str(t or "").strip()))))


def excel_format(fmt) -> str:
    """A d3 number format (",.1f", ".0%", "d", "$,.2f") as an Excel one; "" when it has no plain equivalent."""
    if not isinstance(fmt, str) or not fmt:
        return ""
    if fmt == "d":
        return "0"
    m = re.match(r"^(\$)?(,)?(?:\.(\d))?(~)?([f%])$", fmt)
    if not m:
        return ""
    money, comma, dec, trim, typ = m.groups()
    d = int(dec) if dec is not None else (6 if typ == "f" else 0)
    body = ("#,##0" if comma else "0") + (("." + ("#" if trim else "0") * d) if d else "")
    return ("$" if money else "") + body + ("%" if typ == "%" else "")


def _label_format(vals: list) -> str:
    """static/figures.js numFmt as an Excel format: about three significant figures of the smallest value, and
    no more decimals than the values themselves have."""
    nums = [float(v) for v in vals if isinstance(v, (int, float)) and math.isfinite(v)]
    a = [abs(v) for v in nums if v != 0]
    lo, hi = (min(a), max(a)) if a else (1, 1)
    if lo < 1e-3 or hi >= 1e9:
        return "0.00E+00"
    d = max(0, min(3, 2 - math.floor(math.log10(lo))))
    while d and all(round(v, d - 1) == round(v, d) for v in nums):
        d -= 1
    return "#,##0" + ("." + "0" * d if d else "")


def _axis_format(lo: float, hi: float, step: float | None = None) -> str:
    """Tick labels as the page writes them: thousands separated, as many decimals as the step between ticks needs
    (never "3." or "1,200.0")."""
    span = abs(hi - lo) or abs(hi) or 1
    if max(abs(lo), abs(hi)) >= 1e9 or span < 1e-3:
        return "General"
    step = step or _step(0, span, 8)
    d = max(0, min(4, -math.floor(math.log10(step) + 1e-9))) if step < 1 else 0
    return "#,##0" + ("." + "0" * d if d else "")


def parse(src):
    """The chart block's JSON as a dict, or None when it is not one."""
    if isinstance(src, dict):
        return src
    if not isinstance(src, str):
        return None
    t = src.strip()
    t = re.sub(r"^```[^\n]*\n|\n?```\s*$", "", t)
    try:
        d = json.loads(t)
    except ValueError:
        return None
    return d if isinstance(d, dict) else None


def is_simple(s: dict) -> bool:
    if any(k in s for k in ("mark", "layer", "hconcat", "vconcat", "concat", "facet", "repeat", "spec")):
        return False
    data = s.get("data")
    return bool(s.get("kind") or s.get("chart") or isinstance(data, list) or isinstance(s.get("events"), list)
                or isinstance(s.get("panels"), list) or (isinstance(data, dict) and isinstance(data.get("values"), list)))


def read(src) -> dict:
    """The chart as PowerPoint can hold it (the module docstring). Raises NotNative with what it is instead."""
    s = parse(src)
    if s is None:
        raise NotNative("a figure that is not a chart of the app's")
    if not is_simple(s):
        raise NotNative("a chart written as Vega-Lite")
    if isinstance(s.get("panels"), list):
        raise NotNative(NOT_NATIVE["panels"])
    own = s.get("rbStyle")
    if isinstance(own, dict) and any(k not in ("look", "caption", "size", "type") for k in own):
        raise NotNative("a chart you restyled in Edit figure")
    raw = str(s.get("kind") or s.get("chart") or "").lower().strip()
    kind = KINDS.get(raw) or KINDS.get(re.sub(r"[ _-]?(chart|plot|graph)$", "", raw)) or "auto"
    if kind in NOT_NATIVE:
        raise NotNative(NOT_NATIVE[kind])
    if raw in ("bubble", "violin", "step"):
        raise NotNative(f"a {raw} chart")
    data = s.get("data")
    rows0 = data if isinstance(data, list) else data.get("values") if isinstance(data, dict) else None
    if not isinstance(rows0, list) or not any(isinstance(r, dict) for r in rows0):
        raise NotNative("a chart without data rows")
    for k in _EXTRAS:
        v = s.get(k)
        if v not in (None, False, "", [], {}):
            raise NotNative("a chart with annotations" if k.startswith("annot") else f"a chart with \"{k}\"")
    rows, err_fields, units = _clean(rows0)
    cols = []
    for r in rows:
        for c in r:
            if c not in cols and not c.endswith("__err"):
                cols.append(c)
    kinds = {c: _kind_of(rows, c) for c in cols}
    numeric = [c for c in cols if kinds[c] in ("num", "year")]
    for k in ("x", "y"):
        if isinstance(s.get(k), list):
            raise NotNative("a chart with several value columns")
    x, y = _field(s.get("x")), _field(s.get("y"))
    series = _field(s.get("series") or s.get("color") or s.get("group") or s.get("groupBy"))
    if _field(s.get("value") or s.get("z")):
        raise NotNative(NOT_NATIVE["heatmap"])
    size = _field(s.get("size"))
    if size and size["field"] in cols:
        raise NotNative("a bubble chart")
    used = {f["field"] for f in (x, y, series) if f}
    if not x:
        c = next((c for c in cols if c not in used and kinds[c] != "num"), None) or next((c for c in cols if c not in used), None)
        if c:
            x = {"field": c}
            used.add(c)
    if not y:
        c = next((c for c in numeric if c not in used), None)
        if c:
            y = {"field": c}
            used.add(c)
    if not x or not y:
        raise NotNative("a chart without an x and a y column")
    for f in (x, y, series):
        if f and f["field"] not in cols:
            raise NotNative("a chart that names a column its data does not have")
    xk, yk = kinds[x["field"]], kinds[y["field"]]
    if yk not in ("num", "year"):
        raise NotNative("a chart whose y column is not numbers")
    if kind == "auto":
        third = next((c for c in numeric if c not in (x["field"], y["field"])), None)
        grid = third and len({_name(r.get(x["field"])) for r in rows}) * len({_name(r.get(y["field"])) for r in rows}) == len(rows) and len(rows) >= 4
        if grid:
            raise NotNative(NOT_NATIVE["heatmap"])
        kind = "scatter" if xk == "num" and yk == "num" else "line" if xk in ("date", "year") else "grouped" if series else "bar"
    if kind == "bar" and series:
        kind = "grouped"
    if kind in ("line", "area") and len(rows) < 2:
        raise NotNative("a line with one point")

    def as_written(f):
        u = units.get(f["field"]) if f else None
        if not u or kinds[f["field"]] not in ("num", "year"):
            return False
        for r in rows:
            v = r.get(f["field"])
            if isinstance(v, (int, float)) and v in u["labels"]:
                r[f["field"]] = u["labels"][v]
        kinds[f["field"]] = "cat"
        return True
    as_written(series)
    if kind in ("bar", "hbar", "grouped", "stacked") and as_written(x):
        xk = "cat"
    for f in (x, y):
        u = units.get(f["field"])
        if u and u["unit"] and not f.get("unit") and kinds[f["field"]] != "cat":
            if not re.search(r"(^|[^A-Za-z])" + re.escape(u["unit"]) + r"($|[^A-Za-z])", str(f.get("title") or "")):
                f["unit"] = u["unit"]
    err = s.get("error") if isinstance(s.get("error"), str) else (s.get("error") or {}).get("field") if isinstance(s.get("error"), dict) else None
    if not err and y["field"] in err_fields:
        err = y["field"] + "__err"
    if not err:
        err = next((c for c in cols if c != y["field"] and _ERR_NAME.match(c) and kinds[c] == "num"), None)
    if err and not any(err in r for r in rows):
        err = None
    lo, hi = _field(s.get("lo") or s.get("low") or s.get("lower")), _field(s.get("hi") or s.get("high") or s.get("upper"))
    if not (lo and hi and lo["field"] in cols and hi["field"] in cols):
        lo = hi = None
    xf, yf = x["field"], y["field"]
    rows = [r for r in rows if r.get(xf) not in (None, "")]
    cats = cat_order([r[xf] for r in rows])
    if kind in ("bar", "hbar") and len(cats) > 24:
        raise NotNative("a chart of more than 24 bars (the app draws the 20 largest)")
    if kind == "bar" and (len(cats) > 10 or (len(cats) > 3 and any(len(str(c)) > 14 for c in cats))):
        kind = "hbar"
    if kind == "scatter" and xk not in ("num", "year"):
        raise NotNative("a scatter whose x column is not numbers")
    names = cat_order([r.get(series["field"]) for r in rows]) if series else [None]
    if series and not names:
        series, names = None, [None]
    if len(names) > MAX_SERIES:
        raise NotNative(f"a chart of {len(names)} series (more than its {MAX_SERIES} colours)")
    quant_x = kind in ("scatter", "line", "area") and xk in ("num", "year")
    dates = kind in ("line", "area") and xk == "date"
    if kind == "area" and quant_x:
        xs = sorted({float(r[xf]) for r in rows})
        steps = [b - a for a, b in zip(xs, xs[1:])]
        if steps and max(steps) - min(steps) > 1e-9 * max(1.0, abs(xs[-1])):
            raise NotNative("an area over unevenly spaced numbers")
        quant_x = False  # evenly spaced: a row of categories reads the same
    sort = str(s.get("sort") or "").lower()
    if kind in ("bar", "hbar", "grouped", "stacked") and sort in ("desc", "descending", "asc", "ascending"):
        tot = {}
        for r in rows:
            if isinstance(r.get(yf), (int, float)):
                tot[_name(r[xf])] = tot.get(_name(r[xf]), 0) + r[yf]
        cats = sorted(cats, key=lambda c: tot.get(_name(c), 0), reverse=sort.startswith("desc"))
    elif kind in ("line", "area") and not quant_x and xk in ("num", "year", "date"):
        cats = sorted(cats)

    def val(r, f):
        v = r.get(f)
        return v if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) else None

    def spread(r, v):
        """(plus, minus) of a row whose value is v."""
        if v is None:
            return None, None
        if err:
            e = val(r, err)
            return (abs(e), abs(e)) if e is not None else (None, None)
        if lo:
            a, b = val(r, lo["field"]), val(r, hi["field"])
            return (max(0.0, b - v) if b is not None else None, max(0.0, v - a) if a is not None else None)
        return None, None
    has_err = bool(err or lo)
    out_series = []
    for nm in names:
        own_rows = [r for r in rows if not series or (type(r.get(series["field"])) is type(nm) and r.get(series["field"]) == nm)]
        one = {"name": _name(nm) if series else _title(y, _human(yf))}
        if quant_x:
            pts = sorted(((r[xf], val(r, yf), r) for r in own_rows if val(r, yf) is not None), key=lambda p: p[0]) \
                if kind != "scatter" else [(r[xf], val(r, yf), r) for r in own_rows if val(r, yf) is not None]
            one["x"] = [p[0] for p in pts]
            one["values"] = [p[1] for p in pts]
            sp = [spread(p[2], p[1]) for p in pts]
        else:
            by = {}
            for r in own_rows:
                k = (type(r[xf]).__name__, r[xf])
                if k in by:
                    raise NotNative("a chart with two rows for the same bar or point")
                by[k] = r
            got = [by.get((type(c).__name__, c)) for c in cats]
            one["values"] = [val(r, yf) if r else None for r in got]
            sp = [spread(r, v) if r else (None, None) for r, v in zip(got, one["values"])]
        if has_err and any(p[0] is not None or p[1] is not None for p in sp):
            one["plus"], one["minus"] = [p[0] for p in sp], [p[1] for p in sp]
        if not any(v is not None for v in one["values"]):
            raise NotNative("a chart with a series that has no numbers")
        out_series.append(one)
    per = len(rows) / max(1, len(names))
    if kind in ("line", "area") and has_err and per > 30:
        raise NotNative("a line with a band of uncertainty along it")
    if kind == "area" and has_err:
        raise NotNative("an area with its uncertainty")
    fit = s.get("fit") or s.get("trend") or s.get("regression")
    if fit and kind != "scatter":
        fit = None
    method = ""
    if fit:
        method = {"linear": "linear", "line": "linear", "true": "linear", "quadratic": "poly", "quad": "poly", "poly": "poly",
                  "exp": "exp", "exponential": "exp", "log": "log", "pow": "power", "power": "power"}.get(str(fit).lower(), "linear")
        if method == "linear":
            method = "power" if x.get("log") and y.get("log") else "log" if x.get("log") else "exp" if y.get("log") else "linear"
    m = {
        "kind": kind, "xy": bool(quant_x), "dates": bool(dates),
        "cats": [] if quant_x else [(_iso(c) if dates else _name(c)) for c in cats],
        "series": out_series, "has_series": bool(series),
        "x_title": _title(x, _human(xf)), "y_title": _title(y, _human(yf)),
        "title": str(s.get("title") or "").strip(), "subtitle": str(s.get("subtitle") or "").strip(),
        "x_log": bool(x.get("log")) and quant_x, "y_log": bool(y.get("log")),
        "x_format": excel_format(x.get("format")) or ("0" if xk == "year" and quant_x else ""),
        "y_format": excel_format(y.get("format")),
        "legend": "", "labels": False, "markers": False, "smooth": bool(s.get("smooth")), "fit": method,
    }
    vals = [v for one in out_series for v in one["values"] if v is not None]
    if m["y_log"] and min(vals) <= 0:
        raise NotNative("a log axis with a value at or below zero")
    if m["x_log"] and min(v for one in out_series for v in one.get("x", [])) <= 0:
        raise NotNative("a log axis with a value at or below zero")
    if kind in ("bar", "hbar", "grouped", "stacked"):
        m["legend"] = "top" if series else ""
        if not series and not has_err and len(rows) <= 14:
            m["labels"] = True
            m["label_format"] = m["y_format"] or _label_format(vals)
    elif kind in ("line", "area"):
        m["markers"] = per <= 30
        m["legend"] = ("ends" if len(names) <= 8 else "top") if series else ""
    else:
        m["legend"] = "top" if series else ""
        m["markers"] = True
    # the value axis of a line or a scatter does not start at zero: its ends as the page rounds them
    lo_v = min(v - (mi or 0) for one in out_series for v, mi in zip(one["values"], one.get("minus") or [None] * len(one["values"])) if v is not None)
    hi_v = max(v + (pl or 0) for one in out_series for v, pl in zip(one["values"], one.get("plus") or [None] * len(one["values"])) if v is not None)
    if not quant_x and is_placeholder(m["x_title"]):
        m["x_title"] = ""           # categories and dates speak for themselves
    if is_placeholder(m["title"]):
        m["title"] = "" if is_placeholder(m["subtitle"]) else m["subtitle"]
    if kind in ("line", "scatter"):
        a, b, st = _nice(lo_v, hi_v, 8.5, m["y_log"])
        m["y_range"], m["y_step"] = [a, b], st
    if quant_x:
        xs = [v for one in out_series for v in one["x"]]
        if kind == "scatter" or m["x_log"]:
            a, b, st = _nice(min(xs), max(xs), 17.0, m["x_log"])
        else:
            a, b = min(xs), max(xs)
            st = _step(a, b, 7.0) if b > a else None
        m["x_range"], m["x_step"] = [a, b], st
    if not m["y_format"]:
        a, b = m.get("y_range") or (min(0, lo_v), max(0, hi_v))
        m["y_format"] = _axis_format(a, b, m.get("y_step"))
    if quant_x and not m["x_format"]:
        m["x_format"] = _axis_format(*m["x_range"], m.get("x_step"))
    return m


def why_not(src) -> str:
    """"" when the chart can be a PowerPoint chart, else what it is ("a heat map")."""
    try:
        read(src)
        return ""
    except NotNative as e:
        return str(e)
    except Exception:  # noqa: BLE001 (a spec the page itself can't draw: its picture, if there is one)
        return "a chart the app could not read"


# ---------------------------------------------------------------- the workbook
def _col(n: int) -> str:
    """Column n (from 1) as Excel names it."""
    s = ""
    while n:
        n, r = divmod(n - 1, 26)
        s = chr(65 + r) + s
    return s


def workbook(m: dict) -> tuple[bytes, dict]:
    """(the .xlsx, where each series' uncertainties are: {series index: {"plus": ref, "minus": ref}}). The layout
    is python-pptx's own (the chart's references point into it): categories in column A and a series per column
    from B, or, for a chart of x and y numbers, each series as a block of two columns under the one before; the
    uncertainties stand in columns of their own to the right."""
    import xlsxwriter
    buf = io.BytesIO()
    wb = xlsxwriter.Workbook(buf, {"in_memory": True})
    ws = wb.add_worksheet()
    refs: dict[int, dict] = {}
    try:
        if m["xy"]:
            row = 0
            for i, one in enumerate(m["series"]):
                n = len(one["values"])
                ws.write(row, 0, m["x_title"])
                ws.write(row, 1, one["name"])
                ws.write_column(row + 1, 0, one["x"])
                ws.write_column(row + 1, 1, one["values"])
                if one.get("plus"):
                    same = one["plus"] == one["minus"]
                    ws.write(row, 2, "± " + one["name"] if same else "+ " + one["name"])
                    ws.write_column(row + 1, 2, one["plus"])
                    refs[i] = {"plus": f"Sheet1!$C${row + 2}:$C${row + n + 1}"}
                    if same:
                        refs[i]["minus"] = refs[i]["plus"]
                    else:
                        ws.write(row, 3, "- " + one["name"])
                        ws.write_column(row + 1, 3, one["minus"])
                        refs[i]["minus"] = f"Sheet1!$D${row + 2}:$D${row + n + 1}"
                row += n + 2
        else:
            n = len(m["cats"])
            if m["dates"]:
                fmt = wb.add_format({"num_format": "yyyy-mm-dd"})
                ws.set_column(0, 0, 12)
                for k, c in enumerate(m["cats"]):
                    ws.write_datetime(k + 1, 0, datetime.date.fromisoformat(c), fmt)
            else:
                ws.write_column(1, 0, m["cats"])
            for i, one in enumerate(m["series"]):
                ws.write(0, 1 + i, one["name"])
                ws.write_column(1, 1 + i, one["values"])
            col = 2 + len(m["series"])
            for i, one in enumerate(m["series"]):
                if not one.get("plus"):
                    continue
                same = one["plus"] == one["minus"]
                for which in (("plus",) if same else ("plus", "minus")):
                    ws.write(0, col - 1, ("± " if same else "+ " if which == "plus" else "- ") + one["name"])
                    ws.write_column(1, col - 1, one[which])
                    refs.setdefault(i, {})[which] = f"Sheet1!${_col(col)}$2:${_col(col)}${n + 1}"
                    col += 1
                if same:
                    refs[i]["minus"] = refs[i]["plus"]
    finally:
        wb.close()
    return buf.getvalue(), refs


# ---------------------------------------------------------------- the chart on a slide
C_NS = "http://schemas.openxmlformats.org/drawingml/2006/chart"
A_NS = "http://schemas.openxmlformats.org/drawingml/2006/main"
MARKERS = ("circle", "square", "triangle", "diamond", "x", "plus", "star", "dash")   # static/figures.js SERIES_SHAPES
DASHES = ("solid", "dash", "sysDot", "dashDot", "lgDash", "lgDashDotDot", "sysDash", "lgDashDot")  # seriesDashes


def _c(tag: str) -> str:
    return f"{{{C_NS}}}{tag}"


def _el(xml: str):
    from lxml import etree
    return etree.fromstring(f'<r xmlns:c="{C_NS}" xmlns:a="{A_NS}">{xml}</r>')[0]


def _hex(c: str) -> str:
    return str(c or "#000000").lstrip("#").upper()[:6]


def _lum(c: str) -> float:
    h = _hex(c)
    v = [int(h[i:i + 2], 16) / 255 for i in (0, 2, 4)]
    v = [x / 12.92 if x <= 0.03928 else ((x + 0.055) / 1.055) ** 2.4 for x in v]
    return 0.2126 * v[0] + 0.7152 * v[1] + 0.0722 * v[2]


def colours(look: dict, n: int) -> list[tuple[str, str]]:
    """The first n series' colours, in the app's order (static/slides.js figTheme): the theme's accent, its second
    accent, then the palette. Each is (hex, the theme colour it is in the file: "accent1", "accent2" or "")."""
    out, seen = [], set()
    for hexc, name in [(look.get("accent"), "accent1"), (look.get("accent2"), "accent2")] + [(p, "") for p in PALETTE]:
        if not hexc or _hex(hexc) in seen:
            continue
        seen.add(_hex(hexc))
        out.append((_hex(hexc), name if look.get("scheme") else ""))
    while len(out) < n:
        out += out
    return out[:n]


def _fill_xml(c: tuple[str, str], alpha: float | None = None) -> str:
    a = f'<a:alpha val="{int(alpha * 100000)}"/>' if alpha is not None else ""
    inner = f'<a:schemeClr val="{c[1]}">{a}</a:schemeClr>' if c[1] else f'<a:srgbClr val="{c[0]}">{a}</a:srgbClr>'
    return f"<a:solidFill>{inner}</a:solidFill>"


def _ln_xml(c: tuple[str, str] | None, w_pt: float, dash: str = "solid", cap: str = "rnd") -> str:
    if c is None:
        return "<a:ln><a:noFill/></a:ln>"
    return (f'<a:ln w="{int(round(w_pt * 12700))}" cap="{cap}">{_fill_xml(c)}'
            f'<a:prstDash val="{dash}"/><a:round/></a:ln>')


def _txpr(size: float, colour: str, font: str, bold: bool = False, rot: int | None = None) -> str:
    r = f' rot="{rot}" vert="horz"' if rot is not None else ""
    return (f"<c:txPr><a:bodyPr{r}/><a:lstStyle/><a:p><a:pPr><a:defRPr sz=\"{int(round(size * 100))}\" b=\"{1 if bold else 0}\">"
            f'<a:solidFill><a:srgbClr val="{_hex(colour)}"/></a:solidFill><a:latin typeface="{_esc(font)}"/>'
            f'<a:cs typeface="{_esc(font)}"/></a:defRPr></a:pPr><a:endParaRPr lang="en-US"/></a:p></c:txPr>')


def _esc(s: str) -> str:
    return str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")


def _rich(text: str, size: float, colour: str, font: str, bold: bool, rot: int | None = None) -> str:
    r = f' rot="{rot}" vert="horz"' if rot is not None else ""
    rpr = (f'sz="{int(round(size * 100))}" b="{1 if bold else 0}"><a:solidFill><a:srgbClr val="{_hex(colour)}"/></a:solidFill>'
           f'<a:latin typeface="{_esc(font)}"/><a:cs typeface="{_esc(font)}"/>')
    return (f"<c:tx><c:rich><a:bodyPr{r}/><a:lstStyle/><a:p><a:pPr><a:defRPr {rpr}</a:defRPr></a:pPr>"
            f'<a:r><a:rPr lang="en-US" {rpr}</a:rPr><a:t>{_esc(text)}</a:t></a:r></a:p></c:rich></c:tx>')


def _replace(parent, tag: str, new, before: tuple[str, ...]):
    """Put `new` in `parent` in place of its child `tag`, or before the first of the children named in `before`
    (the order the schema wants), or last."""
    old = parent.find(_c(tag))
    if old is not None:
        parent.replace(old, new)
        return new
    for b in before:
        at = parent.find(_c(b))
        if at is not None:
            at.addprevious(new)
            return new
    parent.append(new)
    return new


_AX_AFTER_TITLE = ("numFmt", "majorTickMark", "minorTickMark", "tickLblPos", "spPr", "txPr", "crossAx")
_AX_AFTER_GRID = ("minorGridlines", "title") + _AX_AFTER_TITLE
_SER_AFTER_SPPR = ("invertIfNegative", "pictureOptions", "marker", "dPt", "dLbls", "trendline", "errBars", "cat", "val",
                   "xVal", "yVal", "smooth", "shape", "extLst")


def _cache(vals: list) -> str:
    pts = "".join(f'<c:pt idx="{i}"><c:v>{v!r}</c:v></c:pt>' for i, v in enumerate(vals) if v is not None)
    return f'<c:numCache><c:formatCode>General</c:formatCode><c:ptCount val="{len(vals)}"/>{pts}</c:numCache>'


def _err_bars(one: dict, ref: dict, colour: str, w_pt: float, xy: bool, horiz: bool) -> str:
    plus = f'<c:plus><c:numRef><c:f>{ref["plus"]}</c:f>{_cache(one["plus"])}</c:numRef></c:plus>'
    minus = f'<c:minus><c:numRef><c:f>{ref["minus"]}</c:f>{_cache(one["minus"])}</c:numRef></c:minus>'
    direction = '<c:errDir val="y"/>' if xy else ""
    return (f'<c:errBars>{direction}<c:errBarType val="both"/><c:errValType val="cust"/>'
            f'<c:noEndCap val="0"/>{plus}{minus}<c:spPr><a:ln w="{int(round(w_pt * 12700))}" cap="flat">'
            f'<a:solidFill><a:srgbClr val="{_hex(colour)}"/></a:solidFill><a:round/></a:ln></c:spPr></c:errBars>')


def chart_type(m: dict):
    from pptx.enum.chart import XL_CHART_TYPE as T
    k = m["kind"]
    if k == "scatter":
        return T.XY_SCATTER
    if m["xy"]:
        return T.XY_SCATTER_LINES if m["markers"] else T.XY_SCATTER_LINES_NO_MARKERS
    return {"bar": T.COLUMN_CLUSTERED, "grouped": T.COLUMN_CLUSTERED, "stacked": T.COLUMN_STACKED, "hbar": T.BAR_CLUSTERED,
            "line": T.LINE_MARKERS if m["markers"] else T.LINE, "area": T.AREA}[k]


def default_look() -> dict:
    return {"accent": PALETTE[0], "accent2": PALETTE[1], "ink": "#15181B", "muted": "#4A5055", "rule": "#C9CCC5",
            "grid": "#E6E7E2", "bg": "#FFFFFF", "font": "Arial", "scheme": False, "fill": "#FFFFFF"}


def add(slide, m: dict, box: tuple[int, int, int, int], look: dict | None = None, name: str = "", alt: str = ""):
    """The chart on the slide in `box` (EMU: left, top, width, height), as a graphic frame. `look` is the deck's:
    {"accent", "accent2", "ink", "muted", "rule", "grid", "font", "scheme": the file's theme has accent1 and accent2
    as these, "fill": a colour under the chart or "" for none}."""
    from pptx.chart.data import CategoryChartData, XyChartData
    from pptx.enum.chart import XL_LEGEND_POSITION, XL_TICK_LABEL_POSITION, XL_TICK_MARK
    from pptx.util import Emu
    look = {**default_look(), **(look or {})}
    font, ink, muted = look["font"], look["ink"], look["muted"]
    x0, y0, w, h = (int(v) for v in box)
    k = (w / 12700) / FIG_WIDTH          # a px of the app's drawing as points on the slide
    label = max(8.0, round(12.5 * k * 2) / 2)
    axis_title = max(8.5, round(13 * k * 2) / 2)
    line_w = max(1.25, 3 * k)
    kind = m["kind"]
    horiz = kind == "hbar"
    if m["xy"]:
        cd = XyChartData()
        for one in m["series"]:
            sr = cd.add_series(one["name"])
            for xv, yv in zip(one["x"], one["values"]):
                sr.add_data_point(xv, yv)
    else:
        cd = CategoryChartData()
        cd.categories = [datetime.date.fromisoformat(c) for c in m["cats"]] if m["dates"] else list(m["cats"])
        for one in m["series"]:
            cd.add_series(one["name"], list(one["values"]))
    gf = slide.shapes.add_chart(chart_type(m), Emu(x0), Emu(y0), Emu(w), Emu(h), cd)
    chart = gf.chart
    blob, refs = workbook(m)
    chart.part.chart_workbook.update_from_xlsx_blob(blob)
    cs = chart._chartSpace
    cols = colours(look, len(m["series"]))
    plot = chart.plots[0]
    plot_el = plot._element
    # ---- the series: colour, weight, dash, marker, uncertainty
    for i, (one, ser) in enumerate(zip(m["series"], plot_el.findall(_c("ser")))):
        col = cols[i]
        if kind in ("bar", "hbar", "grouped", "stacked"):
            sp = f"<c:spPr>{_fill_xml(col)}<a:ln><a:noFill/></a:ln></c:spPr>"
        elif kind == "area":
            sp = f"<c:spPr>{_fill_xml(col, 0.22)}{_ln_xml(col, max(1.0, 2.2 * k))}</c:spPr>"
        elif kind == "scatter":
            sp = "<c:spPr><a:ln w=\"19050\"><a:noFill/></a:ln></c:spPr>"
        else:
            sp = f"<c:spPr>{_ln_xml(col, line_w, DASHES[i % len(DASHES)] if m['has_series'] else 'solid')}</c:spPr>"
        _replace(ser, "spPr", _el(sp), _SER_AFTER_SPPR)
        if kind in ("line", "scatter") or m["xy"]:
            shape = MARKERS[i % len(MARKERS)] if m["has_series"] and (kind == "scatter" or m["markers"]) else "circle"
            size = max(3, min(12, int(round(6.6 * k * 1.25))))
            mk = (f'<c:marker><c:symbol val="{shape}"/><c:size val="{size}"/><c:spPr>{_fill_xml(col)}'
                  f'<a:ln w="9525"><a:solidFill><a:srgbClr val="{_hex(look["bg"])}"/></a:solidFill></a:ln></c:spPr></c:marker>'
                  if m["markers"] else '<c:marker><c:symbol val="none"/></c:marker>')
            _replace(ser, "marker", _el(mk), _SER_AFTER_SPPR[3:])
            sm = ser.find(_c("smooth"))
            if sm is None:
                sm = _el('<c:smooth val="0"/>')
                ext = ser.find(_c("extLst"))
                ext.addprevious(sm) if ext is not None else ser.append(sm)
            sm.set("val", "1" if m["smooth"] and kind != "scatter" else "0")
        first_data = next((ser.find(_c(t)) for t in ("cat", "val", "xVal", "yVal") if ser.find(_c(t)) is not None), None)
        if m["legend"] == "ends" and one["values"]:
            last = max((j for j, v in enumerate(one["values"]) if v is not None), default=0)
            dl = _el('<c:dLbls><c:dLbl><c:idx val="%d"/><c:spPr><a:noFill/><a:ln><a:noFill/></a:ln></c:spPr>%s'
                     '<c:dLblPos val="r"/><c:showLegendKey val="0"/><c:showVal val="0"/><c:showCatName val="0"/>'
                     '<c:showSerName val="1"/><c:showPercent val="0"/><c:showBubbleSize val="0"/></c:dLbl>'
                     '<c:spPr><a:noFill/><a:ln><a:noFill/></a:ln></c:spPr><c:showLegendKey val="0"/><c:showVal val="0"/>'
                     '<c:showCatName val="0"/><c:showSerName val="0"/><c:showPercent val="0"/><c:showBubbleSize val="0"/>'
                     '</c:dLbls>' % (last, _txpr(max(8.0, 11.5 * k), "#" + col[0], font, bold=True)))
            _replace(ser, "dLbls", dl, ("trendline", "errBars", "cat", "val", "xVal", "yVal", "smooth", "extLst"))
        if m["fit"] and kind == "scatter" and first_data is not None:
            tcol = cols[i] if m["has_series"] else colours(look, 3)[2]
            typ = {"linear": "linear", "exp": "exp", "log": "log", "power": "power", "poly": "poly"}[m["fit"]]
            order = '<c:order val="2"/>' if typ == "poly" else ""
            tl = _el(f'<c:trendline><c:spPr>{_ln_xml(tcol, max(1.0, 2 * k), "dash", cap="flat")}</c:spPr>'
                     f'<c:trendlineType val="{typ}"/>{order}'
                     f'<c:dispRSqr val="{0 if m["has_series"] else 1}"/><c:dispEq val="0"/></c:trendline>')
            at = ser.find(_c("errBars"))
            (at if at is not None else first_data).addprevious(tl)
        if one.get("plus") and i in refs and first_data is not None:
            dark = _lum(look["bg"]) < 0.2
            ecol = "#" + col[0] if (kind == "line" or (m["xy"] and kind != "scatter")) else look["muted"] if kind == "scatter" \
                else "#C9CCC8" if dark else "#30363B"
            first_data.addprevious(_el(_err_bars(one, refs[i], ecol,
                                                 max(0.75, 1.4 * k), m["xy"], horiz)))
    # ---- the plot: gaps, value labels
    if kind in ("bar", "hbar", "grouped", "stacked"):
        plot.gap_width = 34 if kind == "grouped" else 100
        plot.overlap = 100 if kind == "stacked" else -6 if kind == "grouped" else 0
        plot.vary_by_categories = False
        if m["labels"]:
            plot.has_data_labels = True
            dl = plot.data_labels
            dl.number_format, dl.number_format_is_linked = m.get("label_format") or "General", False
            dl.show_value = True
            from pptx.enum.chart import XL_LABEL_POSITION
            dl.position = XL_LABEL_POSITION.OUTSIDE_END
            dls = plot_el.find(_c("dLbls"))
            _replace(dls, "txPr", _el(_txpr(max(8.0, 11 * k), muted, font, bold=True)),
                     ("dLblPos", "showLegendKey", "showVal"))
    elif kind == "line" and not m["xy"]:
        mk = plot_el.find(_c("marker"))
        if mk is not None:
            mk.set("val", "1")
    # ---- the axes
    cat_ax, val_ax = chart.category_axis, chart.value_axis
    grid_ln = (f'<c:majorGridlines><c:spPr><a:ln w="{int(round(max(0.5, 1 * k) * 12700))}" cap="flat"><a:solidFill>'
               f'<a:srgbClr val="{_hex(look["grid"])}"/></a:solidFill><a:round/></a:ln></c:spPr></c:majorGridlines>')
    dom = (f'<c:spPr><a:ln w="{int(round(max(0.75, 1 * k) * 12700))}" cap="flat"><a:solidFill><a:srgbClr val="{_hex(look["rule"])}"/>'
           f"</a:solidFill><a:round/></a:ln></c:spPr>")
    none = "<c:spPr><a:ln><a:noFill/></a:ln></c:spPr>"
    for ax, is_val, title, fmt in ((cat_ax, bool(m["xy"]), m["x_title"], m["x_format"]), (val_ax, True, m["y_title"], m["y_format"])):
        el = ax._element
        value_side = ax is val_ax
        ax.major_tick_mark = XL_TICK_MARK.NONE
        ax.minor_tick_mark = XL_TICK_MARK.NONE
        ax.tick_label_position = XL_TICK_LABEL_POSITION.LOW
        # gridlines run across only: from the value axis (the y axis; a horizontal bar chart has none, as in the app)
        for g in el.findall(_c("majorGridlines")):
            el.remove(g)
        if value_side and not horiz:
            _replace(el, "majorGridlines", _el(grid_ln), _AX_AFTER_GRID)
        if title:
            rot = -5400000 if (value_side and not horiz) else None
            t = _el(f'<c:title>{_rich(title, axis_title, muted, font, True, rot)}<c:overlay val="0"/></c:title>')
            _replace(el, "title", t, _AX_AFTER_TITLE)
        if fmt and (is_val or m["dates"]):
            _replace(el, "numFmt", _el(f'<c:numFmt formatCode="{_esc(fmt)}" sourceLinked="0"/>'), _AX_AFTER_TITLE[1:])
        # the line along the bottom is drawn; the one up the side is not (static/figures.js: domain 'x')
        bottom = (not value_side) != horiz
        _replace(el, "spPr", _el(dom if bottom else none), ("txPr", "crossAx"))
        _replace(el, "txPr", _el(_txpr(label, muted, font)), ("crossAx",))
        rng = m.get("y_range") if value_side else m.get("x_range")
        log = m["y_log"] if value_side else m["x_log"]
        sc = el.find(_c("scaling"))
        if log:
            for old in sc.findall(_c("logBase")):
                sc.remove(old)
            sc.insert(0, _el('<c:logBase val="10"/>'))
        if rng and is_val:
            ax.minimum_scale, ax.maximum_scale = float(rng[0]), float(rng[1])
            st = m.get("y_step") if value_side else m.get("x_step")
            if st and not log:
                ax.major_unit = float(st)
    if m["dates"]:
        el = cat_ax._element
        _replace(el, "numFmt", _el('<c:numFmt formatCode="mmm yyyy" sourceLinked="0"/>'), _AX_AFTER_TITLE[1:])
        if all(c.endswith("-01") for c in m["cats"]):  # a point a month: a label a month, not one a day
            for tag in ("baseTimeUnit", "majorTimeUnit"):
                for old in el.findall(_c(tag)):
                    el.remove(old)
            at = next((el.find(_c(t)) for t in ("majorUnit", "majorTimeUnit", "minorUnit", "minorTimeUnit", "extLst") if el.find(_c(t)) is not None), None)
            for tag in ("baseTimeUnit", "majorTimeUnit") if at is None else ("baseTimeUnit",):
                new = _el(f'<c:{tag} val="months"/>')
                at.addprevious(new) if at is not None else el.append(new)
    if horiz:
        # the first bar at the top, as the app draws it, with the numbers still along the bottom
        cat_ax.reverse_order = True
        cr = val_ax._element.find(_c("crosses"))
        if cr is not None:
            cr.set("val", "max")
        val_ax.tick_label_position = XL_TICK_LABEL_POSITION.NEXT_TO_AXIS
    # a value axis that does not start at zero crosses the other at its low end (never in the middle of the plot)
    for ax, other, rng in ((cat_ax, val_ax, m.get("y_range")), (val_ax, cat_ax, m.get("x_range") if m["xy"] else None)):
        if rng:
            cr = ax._element.find(_c("crosses"))
            if cr is not None:
                ax._element.replace(cr, _el(f'<c:crossesAt val="{float(rng[0])!r}"/>'))
    # ---- legend, title, type, background
    if m["legend"] == "top":
        chart.has_legend = True
        chart.legend.position = XL_LEGEND_POSITION.TOP
        chart.legend.include_in_layout = False
        _replace(chart.legend._element, "txPr", _el(_txpr(label, muted, font)), ("extLst",))
    else:
        chart.has_legend = False
    ch = cs.find(_c("chart"))
    for old in ch.findall(_c("title")):
        ch.remove(old)
    atd = ch.find(_c("autoTitleDeleted"))
    if atd is None:
        atd = _el('<c:autoTitleDeleted val="1"/>')
        ch.insert(0, atd)
    if m["title"]:
        t = _el(f'<c:title>{_rich(m["title"], max(10.0, 17 * k), ink, font, True)}<c:overlay val="0"/></c:title>')
        ch.insert(0, t)
        atd.set("val", "0")
    else:
        atd.set("val", "1")
    pa = ch.find(_c("plotArea"))
    _replace(pa, "spPr", _el("<c:spPr><a:noFill/><a:ln><a:noFill/></a:ln></c:spPr>"), ("extLst",))
    if m["legend"] == "ends":
        # room on the right for the series' names at the ends of their lines
        longest = max(len(one["name"]) for one in m["series"])
        room = min(0.34, (longest * 11.5 * k * 0.56 + 14) / (w / 12700))
        lay = _el('<c:layout><c:manualLayout><c:layoutTarget val="inner"/><c:xMode val="edge"/><c:yMode val="edge"/>'
                  f'<c:x val="0.09"/><c:y val="0.05"/><c:w val="{0.89 - room:.4f}"/><c:h val="0.76"/></c:manualLayout></c:layout>')
        _replace(pa, "layout", lay, ())
        pa.insert(0, pa.find(_c("layout")))
    fill = look.get("fill")
    under = f'<a:solidFill><a:srgbClr val="{_hex(fill)}"/></a:solidFill>' if fill else "<a:noFill/>"
    bg = f"<c:spPr>{under}<a:ln><a:noFill/></a:ln></c:spPr>"
    _replace(cs, "spPr", _el(bg), ("txPr", "externalData", "printSettings", "userShapes", "extLst"))
    _replace(cs, "txPr", _el(_txpr(label, muted, font)), ("externalData", "printSettings", "userShapes", "extLst"))
    rc = cs.find(_c("roundedCorners"))
    if rc is None:
        rc = _el('<c:roundedCorners val="0"/>')
        (cs.find(_c("chart"))).addprevious(rc)
        d = cs.find(_c("date1904"))
        if d is not None:
            d.addnext(rc)
    rc.set("val", "0")
    try:  # what a screen reader says for it, and the name the preview knows the answer's figure by
        nv = gf._element.xpath("./p:nvGraphicFramePr/p:cNvPr")[0]
        if name:
            nv.set("name", name)
        if alt:
            nv.set("descr", alt)
    except Exception:  # noqa: BLE001
        pass
    return gf
