"""A deck made from a template holds nothing that is fetched from outside it when it is opened (src/research_brain/slides_links.py)."""
from __future__ import annotations

import base64
import io
import re
import zipfile

import pytest

pytest.importorskip("pptx")
from lxml import etree  # noqa: E402
from pptx import Presentation  # noqa: E402
from pptx.opc.package import Part  # noqa: E402
from pptx.opc.packuri import PackURI  # noqa: E402

from test_agents import data_dir  # noqa: E402,F401  (fixture)

NS = ('xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main" '
      'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" xmlns:p14="http://schemas.microsoft.com/office/powerpoint/2010/main" '
      'xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006" xmlns:asvg="http://schemas.microsoft.com/office/drawing/2016/SVG/main"')
REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/"
AT = "https://pictures.example/"
PNG = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==")
DECK = {"title": "Made up", "slides": [{"layout": "title", "title": "Made up", "subtitle": "x"},
                                       {"layout": "bullets", "title": "Points", "bullets": ["one", "two"]}]}


def _el(xml):
    return etree.fromstring(re.sub(r"^<([\w:]+)", rf"<\1 {NS}", xml, count=1))


def _pic(n, blip, extra="", click=""):
    return (f'<p:pic><p:nvPicPr><p:cNvPr id="{n}" name="Thing {n}">{click}</p:cNvPr><p:cNvPicPr/><p:nvPr>{extra}</p:nvPr></p:nvPicPr>'
            f'<p:blipFill>{blip}<a:stretch><a:fillRect/></a:stretch></p:blipFill><p:spPr><a:xfrm><a:off x="{n * 10000}" y="0"/>'
            '<a:ext cx="900000" cy="900000"/></a:xfrm><a:prstGeom prst="rect"><a:avLst/></a:prstGeom></p:spPr></p:pic>')


def _template(also=()):
    """A template whose layouts and master show things by their address only. also: kinds of them."""
    prs = Presentation()
    lay, title = prs.slide_layouts[1], prs.slide_layouts[0]
    tree, part = lay._element.cSld.spTree, lay.part
    ext = lambda p, kind, name, at=AT: p.relate_to(at + name, kind if "/" in kind else REL + kind, is_external=True)  # noqa: E731
    inside = part.get_or_add_image_part(io.BytesIO(PNG))[1]
    link = ext(part, "hyperlink", "page")
    tree.append(_el(_pic(90, f'<a:blip r:embed="{inside}"/>', click=f'<a:hlinkClick r:id="{link}"/>')))
    if "picture" in also:
        tree.append(_el(_pic(101, f'<a:blip r:link="{ext(part, "image", "logo.png")}"/>')))
        tree.append(_el(_pic(102, f'<a:blip r:embed="{inside}" r:link="{ext(part, "image", "copy.png")}"><a:extLst><a:ext uri="{{96DAC541-7B7A-43D3-8B79-37D633B846F1}}">'
                                  f'<asvg:svgBlip r:link="{ext(part, "image", "copy.svg")}"/></a:ext></a:extLst></a:blip>')))
        tree.append(_el('<p:sp><p:nvSpPr><p:cNvPr id="103" name="Strip"/><p:cNvSpPr/><p:nvPr/></p:nvSpPr><p:spPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="9000" cy="9000"/></a:xfrm>'
                        f'<a:prstGeom prst="rect"><a:avLst/></a:prstGeom><a:blipFill><a:blip r:link="{ext(part, "image", "strip.png")}"/><a:stretch/></a:blipFill></p:spPr></p:sp>'))
        bg = f'<p:bg><p:bgPr><a:blipFill><a:blip r:link="%s"/><a:stretch/></a:blipFill><a:effectLst/></p:bgPr></p:bg>'  # noqa: F541
        title._element.cSld.insert(0, _el(bg % ext(title.part, "image", "title.png")))
        master = prs.slide_master
        for old in master._element.cSld.findall("{http://schemas.openxmlformats.org/presentationml/2006/main}bg"):
            master._element.cSld.remove(old)
        master._element.cSld.insert(0, _el(bg % ext(master.part, "image", "back.png")))
        theme = next(r.target_part for r in master.part.rels.values() if r.reltype.endswith("/theme"))
        rid = theme.rels.get_or_add_ext_rel(REL + "image", AT + "fill.png")
        root = etree.fromstring(theme.blob)
        fills = next(root.iter("{*}bgFillStyleLst"))
        fills.replace(fills[2], _el(f'<a:blipFill><a:blip r:link="{rid}"/><a:stretch/></a:blipFill>'))
        theme._blob = etree.tostring(root)
    if "video" in also:
        v, m = ext(part, "video", "film.mp4"), ext(part, "http://schemas.microsoft.com/office/2007/relationships/media", "film.mp4")
        tree.append(_el(_pic(104, f'<a:blip r:embed="{inside}"/>', click='<a:hlinkClick r:id="" action="ppaction://media"/>',
                             extra=f'<a:videoFile r:link="{v}"/><p:extLst><p:ext uri="{{DAA4B4D4-6D71-4841-9C94-3DE7FCFB9230}}"><p14:media r:link="{m}"/></p:ext></p:extLst>')))
        lay._element.append(_el('<p:timing><p:tnLst><p:par><p:cTn id="1" dur="indefinite" restart="never" nodeType="tmRoot"><p:childTnLst><p:video>'
                                '<p:cMediaNode vol="80000"><p:cTn id="2" fill="hold" display="0"/><p:tgtEl><p:spTgt spid="104"/></p:tgtEl></p:cMediaNode></p:video>'
                                '</p:childTnLst></p:cTn></p:par></p:tnLst></p:timing>'))
    if "object" in also:
        o, b = ext(part, "oleObject", "table.xlsx", "file:///C:/shared/"), f'<a:blip r:embed="{inside}"/>'
        ole = '<p:oleObj name="Worksheet" r:id="%s" imgW="1" imgH="1" progId="Excel.Sheet.12"><p:link updateAutomatic="1"/>%s</p:oleObj>'
        tree.append(_el('<p:graphicFrame><p:nvGraphicFramePr><p:cNvPr id="105" name="The table"/><p:cNvGraphicFramePr/><p:nvPr/></p:nvGraphicFramePr>'
                        '<p:xfrm><a:off x="70000" y="80000"/><a:ext cx="500000" cy="600000"/></p:xfrm><a:graphic><a:graphicData uri="http://schemas.openxmlformats.org/presentationml/2006/ole">'
                        f'<mc:AlternateContent><mc:Choice Requires="v">{ole % (o, "")}</mc:Choice><mc:Fallback>{ole % (o, _pic(0, b))}</mc:Fallback></mc:AlternateContent>'
                        '</a:graphicData></a:graphic></p:graphicFrame>'))
    if "other" in also:
        ext(prs.part, "attachedTemplate", "house.potx")
        prs.part.package._rels.get_or_add_ext_rel(REL + "image", AT + "cover.png")
        raw = (f'<dgm:dataModel xmlns:dgm="http://schemas.openxmlformats.org/drawingml/2006/diagram" {NS}><a:blip r:link="rId1"/></dgm:dataModel>').encode()
        odd = Part(PackURI("/ppt/diagrams/data1.xml"), "application/vnd.openxmlformats-officedocument.drawingml.diagramData+xml", prs.part.package, raw)
        assert odd.rels.get_or_add_ext_rel(REL + "image", AT + "node.png") == "rId1"
        part.relate_to(odd, REL + "diagramData")
    buf = io.BytesIO()
    prs.save(buf)
    return buf.getvalue()


def _deck(raw):
    from research_brain import slides as S
    t = S.add_template("House.pptx", raw)
    o, _w = S.normalize(DECK)
    out, _n = S.export(o, t["id"], {})
    return S, t, o, out


def _outside(out):
    """[(part, kind, address)] of what the file names outside itself."""
    got = []
    with zipfile.ZipFile(io.BytesIO(out)) as z:
        for n in z.namelist():
            if n.endswith(".rels"):
                got += [(n, r.get("Type").rsplit("/", 1)[-1], r.get("Target")) for r in etree.fromstring(z.read(n)) if r.get("TargetMode") == "External"]
    return got


def _sound(out):
    """Every relationship that is named in a part is one of its own, and every part is read."""
    with zipfile.ZipFile(io.BytesIO(out)) as z:
        names = set(z.namelist())
        for n in names:
            if not n.endswith(".xml"):
                continue
            root = etree.fromstring(z.read(n))
            d, _, f = n.rpartition("/")
            rels = {r.get("Id") for r in etree.fromstring(z.read(f"{d}/_rels/{f}.rels"))} if f"{d}/_rels/{f}.rels" in names else set()
            used = {v for e in root.iter() if isinstance(e.tag, str) for k, v in e.attrib.items() if k.startswith("{" + REL.rstrip("/") + "}") and v}
            assert used <= rels, (n, used - rels)
    return Presentation(io.BytesIO(out))


def test_pictures_named_by_their_address_are_left_out(data_dir):
    S, t, o, out = _deck(_template({"picture"}))
    assert [(k, a) for _p, k, a in _outside(out)] == [("hyperlink", AT + "page")]   # a link that you click stays
    prs = _sound(out)
    lay = prs.slide_layouts[1]
    names = [s.name for s in lay.shapes]
    assert "Thing 101" not in names and {"Thing 90", "Thing 102", "Strip"} <= set(names)   # what the file has a copy of stays
    assert lay._element.find(".//{*}svgBlip") is None and lay._element.find(".//{*}noFill") is not None
    assert prs.slide_layouts[0]._element.cSld.find("{*}bg") is None                         # its master's background
    assert prs.slide_master._element.cSld.find("{*}bg/{*}bgPr/{*}solidFill") is not None    # a plain one
    theme = next(r.target_part for r in prs.slide_master.part.rels.values() if r.reltype.endswith("/theme"))
    assert len(next(etree.fromstring(theme.blob).iter("{*}bgFillStyleLst"))) == 3
    said = "The template links to 5 pictures outside its own file. They are left out of your decks"
    assert t["link_note"].startswith(said) and S.export_link_note() == t["link_note"]
    assert S.preview(o, t["id"])["theme"]["link_note"] == t["link_note"]


@pytest.mark.parametrize("white", ['<a:schemeClr val="bg1"/>', '<a:srgbClr val="FFFFFF"/>'])
def test_white_titles_over_a_linked_background_can_still_be_read(data_dir, white):
    prs = Presentation(io.BytesIO(_template({"picture"})))
    for part, where in ((prs.slide_master, prs.slide_master._element.find("{*}txStyles/{*}titleStyle/{*}lvl1pPr/{*}defRPr")),
                        (prs.slide_layouts[0], None)):
        fill = _el(f"<a:solidFill>{white}</a:solidFill>")
        if where is None:
            body = next(s for s in part.placeholders if "TITLE" in str(s.placeholder_format.type))._element.find("{*}txBody/{*}lstStyle")
            body.append(_el("<a:lvl1pPr><a:defRPr/></a:lvl1pPr>"))
            where = body[0][0]
        for old in where.findall("{*}solidFill"):
            where.remove(old)
        where.insert(0, fill)
    buf = io.BytesIO()
    prs.save(buf)
    _S, _t, _o, out = _deck(buf.getvalue())
    prs = _sound(out)
    for part in (prs.slide_master, prs.slide_layouts[0]):
        c = part._element.cSld.find("{*}bg/{*}bgPr/{*}solidFill")[0]
        assert c.get("val") in ("tx1", "1F2328")


def test_a_linked_video_and_a_linked_object_stay_as_their_pictures(data_dir):
    S, t, _o, out = _deck(_template({"video", "object"}))
    assert [k for _p, k, _a in _outside(out)] == ["hyperlink"]
    lay = _sound(out).slide_layouts[1]
    for tag in ("videoFile", "media", "timing", "graphicFrame", "oleObj"):
        assert lay._element.find(f".//{{*}}{tag}") is None, tag
    assert not [e for e in lay._element.iter("{*}hlinkClick") if "media" in e.get("action", "")]
    by = {s.name: s for s in lay.shapes}
    assert "Thing 104" in by and by["Thing 90"]._element.find(".//{*}hlinkClick") is not None
    s = by["The table"]
    assert s._element.tag.endswith("}pic") and (s.shape_id, s.left, s.top, s.width, s.height) == (105, 70000, 80000, 500000, 600000)
    assert "1 video and 1 linked object outside" in t["link_note"]


def test_nothing_else_outside_is_named(data_dir):
    _S, t, _o, out = _deck(_template({"other"}))
    assert [k for _p, k, _a in _outside(out)] == ["hyperlink"]
    _sound(out)
    assert "1 picture outside its own file. It is left out" in t["link_note"]


def test_a_template_with_all_it_shows_inside_is_as_it_was(data_dir):
    S, t, _o, out = _deck(_template())
    assert t["link_note"] == "" and S.export_link_note() == ""
    assert [k for _p, k, _a in _outside(out)] == ["hyperlink"]
    assert "Thing 90" in [s.name for s in _sound(out).slide_layouts[1].shapes]


def test_a_chart_keeps_its_numbers_without_the_workbook_it_links_to():
    from pptx.chart.data import CategoryChartData
    from pptx.enum.chart import XL_CHART_TYPE
    from pptx.util import Inches
    from research_brain import slides_links as L
    prs = Presentation()
    data = CategoryChartData()
    data.categories = ["a", "b"]
    data.add_series("s", (1, 2))
    chart = prs.slides.add_slide(prs.slide_layouts[6]).shapes.add_chart(XL_CHART_TYPE.BAR_CLUSTERED, 0, 0, Inches(4), Inches(3), data).chart
    part = chart.part
    e = part._element.find("{*}externalData")
    e.set("{" + REL.rstrip("/") + "}id", part.relate_to("file:///C:/shared/numbers.xlsx", REL + "oleObject", is_external=True))
    assert L.leave_out(prs) == {}   # nothing that was shown is gone
    buf = io.BytesIO()
    prs.save(buf)
    assert _outside(buf.getvalue()) == [] and part._element.find("{*}externalData") is None
    chart = [s for s in _sound(buf.getvalue()).slides[0].shapes if s.has_chart][0].chart
    assert [tuple(s.values) for s in chart.plots[0].series] == [(1.0, 2.0)]
