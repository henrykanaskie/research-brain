"""A chart of the answer in the .pptx as PowerPoint's own chart (app/slides_chart.py).

For each kind PowerPoint has (bars, grouped, stacked and horizontal bars, a line over categories, over numbers and
over dates, an area, a scatter): the file holds a chart part whose XML is well formed and points at an embedded
workbook with exactly the spec's values, series names and categories (and the uncertainties the error bars use),
the series are in the theme's colours in the app's order, the text is in the theme's bundled font, and python-pptx
reads it back as a chart with those series. A kind PowerPoint cannot draw the same way stays the picture it was;
so does every chart when the deck, or the slide, says "pictures". The package stays whole: every relationship
resolves and every part has a content type.
"""
from __future__ import annotations

import base64
import io
import json
import posixpath
import re
import sys
import zipfile
from pathlib import Path

import pytest
from lxml import etree

pytest.importorskip("pptx")
from pptx import Presentation  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_agents import data_dir  # noqa: E402,F401  (fixture)

from research_brain import slides as S  # noqa: E402
from research_brain import slides_chart as C  # noqa: E402
from research_brain import slides_design as D  # noqa: E402

CN = "{http://schemas.openxmlformats.org/drawingml/2006/chart}"
AN = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
SS = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
REL = "{http://schemas.openxmlformats.org/package/2006/relationships}"
CT = "{http://schemas.openxmlformats.org/package/2006/content-types}"

BAR = {"kind": "bar", "x": "group", "y": {"field": "rate", "title": "Firing rate", "unit": "Hz"},
       "data": [{"group": "Control", "rate": "4.1 ± 0.3"}, {"group": "Treatment", "rate": "6.8 ± 0.5"}, {"group": "Sham", "rate": "3.9 ± 0.4"}]}
GROUPED = {"kind": "grouped", "x": {"field": "q", "title": "Quarter"}, "y": {"field": "n", "title": "Samples"}, "series": "site",
           "data": [{"q": "Q1", "site": "North", "n": 120}, {"q": "Q2", "site": "North", "n": 150}, {"q": "Q1", "site": "South", "n": 90},
                    {"q": "Q2", "site": "South", "n": 1310}, {"q": "Q1", "site": "East", "n": 45}, {"q": "Q2", "site": "East", "n": 60}]}
STACKED = {**GROUPED, "kind": "stacked"}
HBAR = {"kind": "hbar", "x": {"field": "m", "title": "Method"}, "y": {"field": "s", "title": "Score"},
        "data": [{"m": "Alpha method", "s": 0.71}, {"m": "Beta", "s": 0.64}, {"m": "Gamma", "s": 0.52}]}
LINE = {"kind": "line", "x": {"field": "t", "title": "Time", "unit": "h"}, "y": {"field": "v", "title": "Signal", "unit": "mV"}, "series": "arm",
        "data": [{"t": t, "v": v, "arm": a} for a, pts in (("Alpha", [(0, 1.2), (1, 1.9), (2, 2.7), (4, 3.1)]),
                                                            ("Beta", [(0, 1.0), (1, 1.3), (2, 1.4), (4, 1.8)]),
                                                            ("Gamma", [(0, 0.8), (1, 0.9), (2, 1.6), (4, 2.2)])) for t, v in pts]}
LINE_CAT = {"kind": "line", "x": "phase", "y": {"field": "score", "title": "Score"}, "error": "sd",
            "data": [{"phase": "Before", "score": 3.1, "sd": 0.2}, {"phase": "During", "score": 4.4, "sd": 0.3}, {"phase": "After", "score": 4.0, "sd": 0.25}]}
LINE_DATE = {"kind": "line", "x": "month", "y": {"field": "papers", "title": "Papers"},
             "data": [{"month": "2023-01", "papers": 3}, {"month": "2023-02", "papers": 5}, {"month": "2023-03", "papers": 4}]}
AREA = {"kind": "area", "x": "year", "y": {"field": "n", "title": "Papers"},
        "data": [{"year": 2019, "n": 3}, {"year": 2020, "n": 5}, {"year": 2021, "n": 9}, {"year": 2022, "n": 14}]}
SCATTER = {"kind": "scatter", "x": {"field": "dose", "unit": "mg"}, "y": {"field": "resp", "title": "Response"}, "lo": "low", "hi": "high",
           "data": [{"dose": 1.0, "resp": 2.1, "low": 1.8, "high": 2.6}, {"dose": 2.0, "resp": 3.9, "low": 3.5, "high": 4.1},
                    {"dose": 3.5, "resp": 7.2, "low": 6.6, "high": 8.0}, {"dose": 7.5, "resp": 15.1, "low": 14.0, "high": 16.5}]}
# kind, what PowerPoint calls it, categories (None: an x of numbers), {series: values}
KINDS = [
    ("bar", BAR, "barChart", ["Control", "Treatment", "Sham"], {"Firing rate (Hz)": [4.1, 6.8, 3.9]}),
    ("grouped", GROUPED, "barChart", ["Q1", "Q2"], {"North": [120, 150], "South": [90, 1310], "East": [45, 60]}),
    ("stacked", STACKED, "barChart", ["Q1", "Q2"], {"North": [120, 150], "South": [90, 1310], "East": [45, 60]}),
    ("hbar", HBAR, "barChart", ["Alpha method", "Beta", "Gamma"], {"Score": [0.71, 0.64, 0.52]}),
    ("line over numbers", LINE, "scatterChart", None, {"Alpha": [1.2, 1.9, 2.7, 3.1], "Beta": [1.0, 1.3, 1.4, 1.8], "Gamma": [0.8, 0.9, 1.6, 2.2]}),
    ("line over categories", LINE_CAT, "lineChart", ["Before", "During", "After"], {"Score": [3.1, 4.4, 4.0]}),
    ("line over dates", LINE_DATE, "lineChart", None, {"Papers": [3, 5, 4]}),
    ("area", AREA, "areaChart", ["2019", "2020", "2021", "2022"], {"Papers": [3, 5, 9, 14]}),
    ("scatter", SCATTER, "scatterChart", None, {"Response": [2.1, 3.9, 7.2, 15.1]}),
]


def _png(w=760, h=456):
    from PIL import Image
    b = io.BytesIO()
    Image.new("RGB", (w, h), (236, 236, 236)).save(b, "PNG")
    return "data:image/png;base64," + base64.b64encode(b.getvalue()).decode()


def _deck(n=1, theme="lab", **more):
    return {"title": "Charts", "template": "@" + theme, **more,
            "slides": [{"layout": "figure", "title": f"What figure {i} shows", "figure": i, "figure_layout": "full"} for i in range(1, n + 1)]}


def _export(specs, theme="lab", deck=None, **kw):
    outline, _w = S.normalize(deck or _deck(len(specs), theme))
    charts = {str(i + 1): (c if isinstance(c, str) else json.dumps(c)) for i, c in enumerate(specs)}
    raw, _name = S.export(outline, outline.get("template", ""), {k: _png() for k in charts}, None, charts=charts, **kw)
    return raw


def _chart_parts(raw) -> list[tuple[str, bytes]]:
    z = zipfile.ZipFile(io.BytesIO(raw))
    return [(n, z.read(n)) for n in sorted(z.namelist(), key=lambda n: (len(n), n)) if re.fullmatch(r"ppt/charts/chart\d+\.xml", n)]


def _rels(z, part: str) -> dict:
    d, f = posixpath.split(part)
    name = f"{d}/_rels/{f}.rels"
    if name not in z.namelist():
        return {}
    return {r.get("Id"): (posixpath.normpath(posixpath.join(d, r.get("Target"))) if r.get("TargetMode") != "External" else None, r.get("Type"))
            for r in etree.fromstring(z.read(name))}


def _sheet(raw, chart_name: str) -> dict:
    """The embedded workbook of a chart as {"A1": value}."""
    z = zipfile.ZipFile(io.BytesIO(raw))
    target = next(t for t, typ in _rels(z, chart_name).values() if typ.endswith("/package"))
    assert target in z.namelist() and target.endswith(".xlsx")
    x = zipfile.ZipFile(io.BytesIO(z.read(target)))
    strings = []
    if "xl/sharedStrings.xml" in x.namelist():
        strings = ["".join(t.text or "" for t in si.iter(f"{SS}t")) for si in etree.fromstring(x.read("xl/sharedStrings.xml")).iter(f"{SS}si")]
    out = {}
    for c in etree.fromstring(x.read("xl/worksheets/sheet1.xml")).iter(f"{SS}c"):
        v = c.find(f"{SS}v")
        if v is None:
            continue
        out[c.get("r")] = strings[int(v.text)] if c.get("t") == "s" else float(v.text)
    return out


def _range(sheet: dict, ref: str) -> list:
    m = re.fullmatch(r"Sheet1!\$([A-Z]+)\$(\d+)(?::\$([A-Z]+)\$(\d+))?", ref)
    assert m, ref
    col, a, b = m.group(1), int(m.group(2)), int(m.group(4) or m.group(2))
    assert (m.group(3) or col) == col
    return [sheet.get(f"{col}{r}") for r in range(a, b + 1)]


def _is_picture(sh) -> bool:
    """A picture on the slide, in a picture placeholder of the layout or on its own."""
    return sh._element.tag.endswith("}pic")


def _well_formed(raw) -> None:
    """Every relationship of the package resolves and every part has a content type."""
    z = zipfile.ZipFile(io.BytesIO(raw))
    names = set(z.namelist())
    ct = etree.fromstring(z.read("[Content_Types].xml"))
    defaults = {d.get("Extension").lower() for d in ct.findall(f"{CT}Default")}
    overrides = {o.get("PartName") for o in ct.findall(f"{CT}Override")}
    for n in names:
        if n.endswith("/") or n == "[Content_Types].xml":
            continue
        assert "/" + n in overrides or n.rsplit(".", 1)[-1].lower() in defaults, f"{n} has no content type"
        if n.endswith(".xml") or n.endswith(".rels"):
            etree.fromstring(z.read(n))
    for n in [n for n in names if n.endswith(".rels")]:
        d = posixpath.dirname(posixpath.dirname(n))
        for r in etree.fromstring(z.read(n)):
            if r.get("TargetMode") == "External":
                continue
            t = r.get("Target")
            t = t[1:] if t.startswith("/") else posixpath.normpath(posixpath.join(d, t))
            assert t in names, f"{n}: {r.get('Target')} is not in the file"


@pytest.mark.parametrize("name,spec,tag,cats,series", KINDS, ids=[k[0] for k in KINDS])
def test_each_kind_powerpoint_has_is_a_real_chart_with_the_specs_values(data_dir, name, spec, tag, cats, series):
    raw = _export([spec])
    parts = _chart_parts(raw)
    assert len(parts) == 1, "one chart part for the one chart"
    cname, xml = parts[0]
    root = etree.fromstring(xml)                                  # well formed
    assert root.tag == f"{CN}chartSpace"
    plot = root.find(f"{CN}chart/{CN}plotArea")
    assert plot.find(f"{CN}{tag}") is not None, [c.tag for c in plot]
    assert root.find(f"{CN}externalData") is not None, "the chart points at its workbook"
    sheet = _sheet(raw, cname)
    sers = plot.find(f"{CN}{tag}").findall(f"{CN}ser")
    assert len(sers) == len(series)
    for ser, (sname, values) in zip(sers, series.items()):
        # the name and the numbers the chart shows are cells of the workbook, and exactly the spec's
        assert _range(sheet, ser.find(f"{CN}tx/{CN}strRef/{CN}f").text) == [sname]
        vref = ser.find(f"{CN}val/{CN}numRef/{CN}f") if ser.find(f"{CN}val") is not None else ser.find(f"{CN}yVal/{CN}numRef/{CN}f")
        assert _range(sheet, vref.text) == [float(v) for v in values]
        cache = ser.find(f"{CN}val/{CN}numRef/{CN}numCache") if ser.find(f"{CN}val") is not None else ser.find(f"{CN}yVal/{CN}numRef/{CN}numCache")
        assert [float(p.find(f"{CN}v").text) for p in cache.findall(f"{CN}pt")] == [float(v) for v in values]
        if cats is not None:
            cref = ser.find(f"{CN}cat")[0].find(f"{CN}f").text
            got = _range(sheet, cref)
            assert [str(int(c)) if isinstance(c, float) else c for c in got] == cats
    # python-pptx reads it as a chart with those series
    prs = Presentation(io.BytesIO(raw))
    frames = [sh for sl in prs.slides for sh in sl.shapes if getattr(sh, "has_chart", False) and sh.has_chart]
    assert len(frames) == 1
    got = {s.name: [float(v) for v in s.values] for s in frames[0].chart.plots[0].series}
    assert got == {k: [float(v) for v in vs] for k, vs in series.items()}
    assert frames[0].name == "Figure 1"
    # no picture of the chart beside it
    assert not [sh for sl in prs.slides for sh in sl.shapes if _is_picture(sh)]
    _well_formed(raw)


def test_x_values_of_a_line_over_numbers_and_of_a_scatter_are_the_specs(data_dir):
    for spec, xs in ((LINE, [0, 1, 2, 4]), (SCATTER, [1.0, 2.0, 3.5, 7.5])):
        raw = _export([spec])
        cname, xml = _chart_parts(raw)[0]
        sheet = _sheet(raw, cname)
        for ser in etree.fromstring(xml).iter(f"{CN}ser"):
            assert _range(sheet, ser.find(f"{CN}xVal/{CN}numRef/{CN}f").text) == [float(x) for x in xs]


def test_dates_are_a_date_axis_with_the_dates_in_the_workbook(data_dir):
    raw = _export([LINE_DATE])
    cname, xml = _chart_parts(raw)[0]
    root = etree.fromstring(xml)
    assert root.find(f".//{CN}dateAx") is not None
    import datetime
    sheet = _sheet(raw, cname)
    days = _range(sheet, root.find(f".//{CN}ser/{CN}cat/{CN}numRef/{CN}f").text)
    assert [datetime.date(1899, 12, 30) + datetime.timedelta(days=int(d)) for d in days] == [datetime.date(2023, m, 1) for m in (1, 2, 3)]


def test_error_bars_point_at_the_uncertainties_in_the_workbook(data_dir):
    for spec, plus, minus in ((BAR, [0.3, 0.5, 0.4], [0.3, 0.5, 0.4]), (LINE_CAT, [0.2, 0.3, 0.25], [0.2, 0.3, 0.25]),
                              (SCATTER, [0.5, 0.2, 0.8, 1.4], [0.3, 0.4, 0.6, 1.1])):
        raw = _export([spec])
        cname, xml = _chart_parts(raw)[0]
        sheet = _sheet(raw, cname)
        eb = etree.fromstring(xml).find(f".//{CN}ser/{CN}errBars")
        assert eb is not None and eb.find(f"{CN}errValType").get("val") == "cust" and eb.find(f"{CN}errBarType").get("val") == "both"
        for which, want in (("plus", plus), ("minus", minus)):
            got = _range(sheet, eb.find(f"{CN}{which}/{CN}numRef/{CN}f").text)
            assert got == pytest.approx(want), (spec["kind"], which)
            cached = [float(p.find(f"{CN}v").text) for p in eb.find(f"{CN}{which}/{CN}numRef/{CN}numCache").findall(f"{CN}pt")]
            assert cached == pytest.approx(want)
        # where the schema wants it: after the labels, before the data
        ser = eb.getparent()
        order = [etree.QName(c).localname for c in ser]
        first_data = min(order.index(t) for t in ("cat", "val", "xVal", "yVal") if t in order)
        assert order.index("errBars") < first_data


@pytest.mark.parametrize("theme", ["lab", "chalk", "paper"])
def test_series_are_in_the_themes_colours_in_the_apps_order_and_the_bundled_font(data_dir, theme):
    raw = _export([GROUPED], theme)
    t = D.THEMES[theme]
    root = etree.fromstring(_chart_parts(raw)[0][1])
    fills = []
    for ser in root.iter(f"{CN}ser"):
        f = ser.find(f"{CN}spPr/{AN}solidFill")
        fills.append(f[0].get("val") if f[0].tag == f"{AN}schemeClr" else "#" + f[0].get("val"))
    # the theme's accent and second accent as the file's theme colours (they follow a change of theme in
    # PowerPoint), then the app's palette
    assert fills[:2] == ["accent1", "accent2"]
    assert fills[2].upper() == next(p for p in C.PALETTE if p.upper() not in (t["accent"].upper(), (t.get("accent2") or "").upper())).upper()
    prs = Presentation(io.BytesIO(raw))
    import slidefile
    cols = slidefile.theme_colours(prs)
    assert cols["accent1"] == t["accent"].lstrip("#").upper() and cols["accent2"] == t["accent2"].lstrip("#").upper()
    # every text of the chart is set in the theme's body font, which is one of the fonts in the file
    faces = {el.get("typeface") for el in root.iter(f"{AN}latin")}
    assert faces == {t["body"][0]}, faces
    assert root.find(f"{CN}txPr") is not None
    z = zipfile.ZipFile(io.BytesIO(raw))
    pres = z.read("ppt/presentation.xml").decode()
    assert f'typeface="{t["body"][0]}"' in pres and "embeddedFont" in pres
    # the muted ink for the axis text, the theme's own rule under the bars
    assert t["muted"].lstrip("#").upper() in etree.tostring(root).decode().upper()


def test_the_chart_looks_like_the_apps(data_dir):
    root = etree.fromstring(_chart_parts(_export([LINE]))[0][1])
    val = [a for a in root.iter(f"{CN}valAx")]
    assert len(val) == 2                                           # numbers on both axes
    titles = ["".join(t.text for t in a.find(f"{CN}title").iter(f"{AN}t")) for a in val]
    assert titles == ["Time (h)", "Signal (mV)"], titles          # the axis titles carry their units
    y = val[1]
    assert y.find(f"{CN}majorGridlines") is not None and val[0].find(f"{CN}majorGridlines") is None   # gridlines across only
    sc = y.find(f"{CN}scaling")
    assert (float(sc.find(f"{CN}min").get("val")), float(sc.find(f"{CN}max").get("val"))) == (0.8, 3.2)   # not from zero, rounded as the app does
    assert root.find(f"{CN}chart/{CN}legend") is None             # each line is named at its end instead
    sers = list(root.iter(f"{CN}ser"))
    for i, ser in enumerate(sers):
        lab = ser.find(f"{CN}dLbls/{CN}dLbl")
        assert lab.find(f"{CN}showSerName").get("val") == "1" and int(lab.find(f"{CN}idx").get("val")) == 3
    assert [s.find(f"{CN}spPr/{AN}ln/{AN}prstDash").get("val") for s in sers] == list(C.DASHES[:3])   # a dash per series
    assert [s.find(f"{CN}marker/{CN}symbol").get("val") for s in sers] == list(C.MARKERS[:3])        # and a marker
    # bars: a legend above for several series; the value on each bar of a single series, in its number format
    g = etree.fromstring(_chart_parts(_export([GROUPED]))[0][1])
    assert g.find(f"{CN}chart/{CN}legend/{CN}legendPos").get("val") == "t"
    assert g.find(f".//{CN}valAx/{CN}numFmt").get("formatCode") == "#,##0"
    h = etree.fromstring(_chart_parts(_export([HBAR]))[0][1])
    assert h.find(f".//{CN}barChart/{CN}barDir").get("val") == "bar"
    assert h.find(f".//{CN}barChart/{CN}dLbls/{CN}numFmt").get("formatCode") == "#,##0.00"
    assert h.find(f".//{CN}catAx/{CN}scaling/{CN}orientation").get("val") == "maxMin"   # the first bar at the top
    s = etree.fromstring(_chart_parts(_export([STACKED]))[0][1])
    assert s.find(f".//{CN}barChart/{CN}grouping").get("val") == "stacked" and s.find(f".//{CN}barChart/{CN}overlap").get("val") == "100"


NOT_NATIVE = [
    ("heatmap", {"kind": "heatmap", "x": "a", "y": "b", "value": "v", "data": [{"a": "p", "b": "q", "v": 1}, {"a": "p", "b": "r", "v": 2}]}, "a heat map"),
    ("panels", {"panels": [BAR, HBAR]}, "a figure of several panels"),
    ("box", {"kind": "box", "x": "g", "y": "v", "data": [{"g": "a", "v": 1}, {"g": "a", "v": 2}]}, "a box plot"),
    ("histogram", {"kind": "histogram", "x": "v", "data": [{"v": 1}, {"v": 2}, {"v": 2}]}, "a histogram"),
    ("timeline", {"kind": "timeline", "events": [{"date": "2003", "label": "First light"}]}, "a timeline"),
    ("vega-lite", {"mark": "bar", "data": {"values": [{"a": 1, "b": 2}]}, "encoding": {"x": {"field": "a"}, "y": {"field": "b"}}}, "a chart written as Vega-Lite"),
    ("annotated", {**BAR, "annotations": [{"x": "Control", "text": "baseline"}]}, "a chart with annotations"),
    ("restyled", {**BAR, "rbStyle": {"colors": ["#000000"]}}, "a chart you restyled in Edit figure"),
    ("mermaid", "graph TD; A-->B", "a figure that is not a chart of the app's"),
    ("calculated", {"kind": "bar", "x": "g", "y": "v", "data": [{"g": "a", "v": "np.log(2)"}, {"g": "b", "v": "2**3"}]}, "a chart whose numbers are written as arithmetic"),
    ("twice", {"kind": "bar", "x": "g", "y": "v", "data": [{"g": "a", "v": 1}, {"g": "a", "v": 2}]}, "a chart with two rows for the same bar or point"),
]


@pytest.mark.parametrize("name,spec,why", NOT_NATIVE, ids=[k[0] for k in NOT_NATIVE])
def test_what_powerpoint_cannot_draw_the_same_way_stays_a_picture(data_dir, name, spec, why):
    assert C.why_not(spec if isinstance(spec, str) else json.dumps(spec)) == why
    raw = _export([spec])
    assert _chart_parts(raw) == []
    prs = Presentation(io.BytesIO(raw))
    pics = [sh for sl in prs.slides for sh in sl.shapes if _is_picture(sh) and sh.name == "Figure 1"]
    assert len(pics) == 1, "its picture is on the slide"
    assert S.export_chart_note() == f"Figure 1 stays a picture ({why})."
    _well_formed(raw)


def test_the_deck_can_keep_every_chart_a_picture_and_a_slide_can_say_otherwise(data_dir):
    def count(deck):
        raw = _export([BAR, HBAR], deck=deck)
        prs = Presentation(io.BytesIO(raw))
        kinds = []
        for sl in prs.slides:
            for sh in sl.shapes:
                if sh.name.startswith("Figure "):
                    kinds.append((sh.name, "chart" if getattr(sh, "has_chart", False) and sh.has_chart else "picture"))
        _well_formed(raw)
        return kinds, len(_chart_parts(raw))
    assert count(_deck(2)) == ([("Figure 1", "chart"), ("Figure 2", "chart")], 2)                      # editable where supported
    assert S.export_chart_note() == "2 charts are editable in PowerPoint (click one, then Edit Data)."
    assert count(_deck(2, charts="pictures")) == ([("Figure 1", "picture"), ("Figure 2", "picture")], 0)
    assert S.export_chart_note() == ""
    d = _deck(2, charts="pictures")
    d["slides"][1]["chart_as"] = "editable"
    assert count(d) == ([("Figure 1", "picture"), ("Figure 2", "chart")], 1)
    d = _deck(2)
    d["slides"][0]["chart_as"] = "picture"
    assert count(d) == ([("Figure 1", "picture"), ("Figure 2", "chart")], 1)
    # the choices are kept with the outline
    o, _w = S.normalize(d)
    assert o["slides"][0]["chart_as"] == "pictures" and "charts" not in o
    assert S.normalize(_deck(1, charts="Pictures"))[0]["charts"] == "pictures"
    # without the chart's block (an older page), the picture as before
    o, _w = S.normalize(_deck(1))
    raw, _n = S.export(o, "@lab", {"1": _png()}, None)
    assert _chart_parts(raw) == []


def test_the_chart_takes_the_place_its_picture_would(data_dir):
    o, _w = S.normalize(_deck(1))
    pic_raw, _n = S.export(o, "@lab", {"1": _png()}, None)
    named = lambda raw: next(sh for sl in Presentation(io.BytesIO(raw)).slides for sh in sl.shapes if sh.name == "Figure 1")
    pic, ch = named(pic_raw), named(_export([BAR]))
    assert (ch.left, ch.top, ch.width, ch.height) == (pic.left, pic.top, pic.width, pic.height)
    # what a screen reader says for it is the picture's
    descr = lambda sh: sh._element.xpath(".//p:cNvPr")[0].get("descr")
    assert descr(ch) == descr(pic) and descr(ch)


def test_a_deck_from_an_uploaded_template_gets_the_chart_too(data_dir):
    from test_slide_templates import _template
    t = S.add_template("Lab.pptx", _template())
    o, _w = S.normalize({**_deck(1), "template": t["id"]})
    raw, _n = S.export(o, t["id"], {"1": _png()}, None, charts={"1": json.dumps(GROUPED)})
    parts = _chart_parts(raw)
    assert len(parts) == 1
    root = etree.fromstring(parts[0][1])
    # the app's palette as it is (a template has no accents of the app's), on white as its picture was
    assert [s.find(f"{CN}spPr/{AN}solidFill/{AN}srgbClr").get("val") for s in root.iter(f"{CN}ser")] == [p.lstrip("#") for p in C.PALETTE[:3]]
    assert root.find(f"{CN}spPr/{AN}solidFill/{AN}srgbClr").get("val") == "FFFFFF"
    prs = Presentation(io.BytesIO(raw))
    assert [sh.name for sl in prs.slides for sh in sl.shapes if getattr(sh, "has_chart", False) and sh.has_chart] == ["Figure 1"]
    assert not [sh for sl in prs.slides for sh in sl.shapes if sh.is_placeholder and sh.placeholder_format.type == 18], "no empty picture box left"
    _well_formed(raw)


def test_the_chart_is_read_the_way_the_page_draws_it():
    # "4.1 ± 0.3" is a value and its uncertainty; the unit of the axis goes into its title
    m = C.read(json.dumps(BAR))
    assert m["series"][0]["values"] == [4.1, 6.8, 3.9] and m["series"][0]["plus"] == [0.3, 0.5, 0.4]
    assert m["y_title"] == "Firing rate (Hz)" and m["x_title"] == "", "a title that says nothing over categories is dropped"
    # a known sequence is drawn in its order, whatever the rows' order
    m = C.read(json.dumps({"kind": "bar", "x": "when", "y": "v", "data": [{"when": "After", "v": 2}, {"when": "Before", "v": 1}]}))
    assert m["cats"] == ["Before", "After"] and m["series"][0]["values"] == [1, 2]
    # numbers written with a unit: the unit goes to the title; as categories they are drawn as written
    m = C.read(json.dumps({"kind": "line", "x": "t", "y": "p", "data": [{"t": 1, "p": "12 ms"}, {"t": 2, "p": "15 ms"}]}))
    assert m["y_title"] == "P (ms)" and m["series"][0]["values"] == [12, 15]
    m = C.read(json.dumps({"kind": "bar", "x": "v", "y": "n", "data": [{"v": "300 V", "n": 4}, {"v": "400 V", "n": 6}]}))
    assert m["cats"] == ["300 V", "400 V"]
    # many or long names read across: horizontal bars, as the page draws them
    long = {"kind": "bar", "x": "m", "y": "s", "data": [{"m": f"A rather long method name {i}", "s": i} for i in range(1, 5)]}
    assert C.read(json.dumps(long))["kind"] == "hbar"
    # no kind: from the data (numbers against numbers is a scatter, years a line, names bars)
    assert C.read(json.dumps({"data": [{"a": 1.5, "b": 2.5}, {"a": 2.5, "b": 3.1}]}))["kind"] == "scatter"
    assert C.read(json.dumps({"data": [{"year": 2020, "b": 2.5}, {"year": 2021, "b": 3.1}]}))["kind"] == "line"
    assert C.read(json.dumps({"data": [{"name": "a", "b": 2.5}, {"name": "b", "b": 3.1}]}))["kind"] == "bar"
    # sorted when asked; a series missing a category has a gap there, not a zero
    m = C.read(json.dumps({"kind": "bar", "sort": "desc", "x": "g", "y": "v", "data": [{"g": "a", "v": 1}, {"g": "b", "v": 3}, {"g": "c", "v": 2}]}))
    assert m["cats"] == ["b", "c", "a"]
    m = C.read(json.dumps({"kind": "grouped", "x": "g", "y": "v", "series": "s",
                           "data": [{"g": "a", "s": "x", "v": 1}, {"g": "b", "s": "x", "v": 3}, {"g": "a", "s": "y", "v": 2}]}))
    assert m["series"][1]["values"] == [2, None]
    # number formats: d3's become Excel's
    assert C.excel_format(",.1f") == "#,##0.0" and C.excel_format(".0%") == "0%" and C.excel_format("d") == "0"
    assert C.excel_format("$,.2f") == "$#,##0.00" and C.excel_format("~s") == ""
    # the axis of a scatter is rounded as the page rounds it
    m = C.read(json.dumps(SCATTER))
    assert m["x_range"] == [1.0, 7.5] and m["y_range"] == [0, 18] and m["x_title"] == "Dose (mg)"
    assert C.is_placeholder("Group") and C.is_placeholder("Y vs X") and not C.is_placeholder("Dose")


def test_the_workbook_has_the_layout_the_chart_points_at():
    m = C.read(json.dumps(GROUPED))
    blob, refs = C.workbook(m)
    x = zipfile.ZipFile(io.BytesIO(blob))
    assert "xl/worksheets/sheet1.xml" in x.namelist() and refs == {}
    m = C.read(json.dumps(SCATTER))
    _blob, refs = C.workbook(m)
    assert refs == {0: {"plus": "Sheet1!$C$2:$C$5", "minus": "Sheet1!$D$2:$D$5"}}
    assert C._col(1) == "A" and C._col(27) == "AA" and C._col(52) == "AZ"


def test_xlsxwriter_comes_with_python_pptx():
    """The workbook is written with XlsxWriter, which python-pptx itself needs for its charts (requirements.txt
    names python-pptx): no dependency of the app's own."""
    import importlib.metadata as md
    reqs = " ".join(md.requires("python-pptx") or []).lower()
    assert "xlsxwriter" in reqs
    assert "python-pptx" in (Path(__file__).resolve().parents[1] / "pyproject.toml").read_text()
