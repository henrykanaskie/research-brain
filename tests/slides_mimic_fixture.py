"""An old status deck built in code, for the tests of "mimic an old deck" (app/slides_mimic.py): a title, an outline,
two sections, slides of points, a gantt chart as a table under month headers, a priority table (High, Medium, Low),
a picture with a caption, a closing slide, and a logo pasted on every slide (not on the master).

Every text of it holds CANARY, every date YEAR, every layout name LAYOUT_CANARY, and its document properties,
speaker notes, slide titles list and section names hold CANARY too: none of them may reach the AI or the new file.
"""
from __future__ import annotations

import io
import re
import zipfile

from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.util import Emu, Inches, Pt

CANARY = "ZEBRAFISH"
YEAR = "2031"
LAYOUT_CANARY = "QUOKKA"
FILE_CANARY = "Walrus"          # in the file's name
HEAD_FILL, HEAD_INK, BAND_FILL = "1F3864", "FFFFFF", "DCE6F2"
LOGO_BOX = (0.86, 0.04, 0.10, 0.09)  # x, y, w, h as fractions of the slide
PIC_BOX = (0.25, 0.26, 0.50, 0.52)
KINDS = ["title", "outline", "section", "bullets", "gantt", "priority", "figure", "section", "bullets", "closing"]
MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun"]
TITLES = [f"Quarterly status {CANARY}", f"Outline {CANARY}", f"Progress {CANARY}", f"What we finished {CANARY}",
          f"Schedule {CANARY}", f"Open items {CANARY}", f"The rig {CANARY}", f"Next {CANARY}", f"What comes next {CANARY}",
          f"Questions {CANARY}"]


def png(w: int, h: int, color) -> bytes:
    from PIL import Image
    buf = io.BytesIO()
    Image.new("RGB", (w, h), color).save(buf, "PNG")
    return buf.getvalue()


def _fill(cell, hexc: str) -> None:
    cell.fill.solid()
    cell.fill.fore_color.rgb = RGBColor.from_string(hexc)


def _points(slide, items) -> None:
    tf = slide.placeholders[1].text_frame
    tf.text = items[0]
    for it in items[1:]:
        tf.add_paragraph().text = it


def build(logo: bool = True, closing: bool = True, outline: bool = True, sections_xml: bool = True) -> bytes:
    prs = Presentation()
    prs.slide_width, prs.slide_height = Inches(13.333), Inches(7.5)
    k = 13.333 / 10.0
    A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
    for part in [prs.slide_master] + list(prs.slide_layouts):
        for off in part.element.iter(f"{A}off"):
            off.set("x", str(int(int(off.get("x", "0")) * k)))
        for ext in part.element.iter(f"{A}ext"):
            if ext.get("cx") is not None:
                ext.set("cx", str(int(int(ext.get("cx")) * k)))
    for lay in prs.slide_layouts:
        lay.name = f"{lay.name} {LAYOUT_CANARY}"
    sw, sh = int(prs.slide_width), int(prs.slide_height)
    L = prs.slide_layouts
    made = []

    def add(layout, title):
        s = prs.slides.add_slide(layout)
        s.shapes.title.text = title
        s.notes_slide.notes_text_frame.text = f"Speaker note {CANARY} for {title}"
        made.append(s)
        return s

    s = add(L[0], TITLES[0])
    s.placeholders[1].text = f"Group meeting {CANARY}, March {YEAR}"
    if outline:
        s = add(L[1], TITLES[1])
        _points(s, [f"Progress {CANARY}", f"Schedule {CANARY}", f"Next {CANARY}"])
    s = add(L[2], TITLES[2])
    for title in (TITLES[3],):
        s = add(L[1], title)
        _points(s, [f"The {CANARY} probe was calibrated against the reference", f"Two {CANARY} runs reached steady state in a day",
                    f"The {CANARY} mesh study closed at four levels", f"A {CANARY} draft of the methods went to the group"])
        s.shapes.title.left, s.shapes.title.top = Emu(int(sw * 0.05)), Emu(int(sh * 0.03))  # moved off its layout
        s.shapes.title.width, s.shapes.title.height = Emu(int(sw * 0.72)), Emu(int(sh * 0.14))
    # a gantt chart: a table, the months across, a filled cell where the task runs
    s = add(L[5], TITLES[4])
    rows = [(f"Probe {CANARY}", 0, 2), (f"Runs {CANARY}", 1, 4), (f"Mesh {CANARY}", 2, 3), (f"Paper {CANARY}", 3, 6),
            (f"Review {CANARY}", 5, 6)]
    gf = s.shapes.add_table(len(rows) + 1, len(MONTHS) + 1, Emu(int(sw * 0.06)), Emu(int(sh * 0.26)), Emu(int(sw * 0.88)), Emu(int(sh * 0.6)))
    tb = gf.table
    tb.cell(0, 0).text = f"Task {CANARY}"
    for j, m in enumerate(MONTHS):
        tb.cell(0, j + 1).text = f"{m} {YEAR}"
    for i, (name, a, b) in enumerate(rows):
        tb.cell(i + 1, 0).text = name
        for j in range(len(MONTHS)):
            _fill(tb.cell(i + 1, j + 1), "2E75B6" if a <= j < b else "FFFFFF")
    for j in range(len(MONTHS) + 1):
        _fill(tb.cell(0, j), HEAD_FILL)
    # a priority table, in the deck's own table style: a dark header, white words, banded rows
    s = add(L[5], TITLES[5])
    items = [("Seal leak", "Ana", "High", "Open"), ("Mesh at the lip", "Ben", "Medium", "In work"), ("Probe drift", "Cy", "Low", "Watch"),
             ("Licence", "Di", "High", "Blocked"), ("Draft figures", "Eli", "Medium", "In work"), ("Archive", "Flo", "Low", "Done")]
    gf = s.shapes.add_table(len(items) + 1, 4, Emu(int(sw * 0.06)), Emu(int(sh * 0.26)), Emu(int(sw * 0.88)), Emu(int(sh * 0.6)))
    tb = gf.table
    for j, h in enumerate((f"Item {CANARY}", f"Owner {CANARY}", f"Priority {CANARY}", f"Status {CANARY}")):
        c = tb.cell(0, j)
        c.text = h
        _fill(c, HEAD_FILL)
        for r in c.text_frame.paragraphs[0].runs:
            r.font.color.rgb = RGBColor.from_string(HEAD_INK)
            r.font.bold = True
    for i, row in enumerate(items):
        for j, v in enumerate(row):
            c = tb.cell(i + 1, j)
            c.text = v if j == 2 else f"{v} {CANARY}"
            _fill(c, BAND_FILL if i % 2 == 0 else "FFFFFF")
    # a picture with its caption under it
    s = add(L[5], TITLES[6])
    x, y, w, h = PIC_BOX
    s.shapes.add_picture(io.BytesIO(png(400, 277, (90, 140, 90))), Emu(int(sw * x)), Emu(int(sh * y)), Emu(int(sw * w)), Emu(int(sh * h)))
    cap = s.shapes.add_textbox(Emu(int(sw * x)), Emu(int(sh * (y + h + 0.01))), Emu(int(sw * w)), Emu(int(sh * 0.06)))
    cap.text_frame.text = f"Figure: the {CANARY} rig on the stand"
    s = add(L[2], TITLES[7])
    s = add(L[1], TITLES[8])
    _points(s, [f"Run the {CANARY} sweep at three more flow rates", f"Close the {CANARY} seal leak before the review",
                f"Send the {CANARY} draft to the committee", f"Plan the {CANARY} campaign for the summer"])
    s.shapes.title.left, s.shapes.title.top = Emu(int(sw * 0.05)), Emu(int(sh * 0.03))
    s.shapes.title.width, s.shapes.title.height = Emu(int(sw * 0.72)), Emu(int(sh * 0.14))
    if closing:
        s = add(L[5], TITLES[9])
    if logo:  # pasted on every slide, the same picture at the same place
        blob = png(120, 60, (200, 30, 60))
        x, y, w, h = LOGO_BOX
        for s in made:
            s.shapes.add_picture(io.BytesIO(blob), Emu(int(sw * x)), Emu(int(sh * y)), Emu(int(sw * w)), Emu(int(sh * h)))
    cp = prs.core_properties
    cp.title, cp.author, cp.subject = f"Old title {CANARY}", f"Author {CANARY}", f"Subject {CANARY}"
    cp.keywords, cp.comments, cp.category, cp.last_modified_by = f"kw {CANARY}", f"about {CANARY}", f"cat {CANARY}", f"Editor {CANARY}"
    buf = io.BytesIO()
    prs.save(buf)
    # what PowerPoint itself writes and python-pptx doesn't: the slide titles in docProps/app.xml, named sections
    zin = zipfile.ZipFile(io.BytesIO(buf.getvalue()))
    out = io.BytesIO()
    titles = "".join(f"<vt:lpstr>{t}</vt:lpstr>" for t in TITLES)
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for item in zin.infolist():
            data = zin.read(item.filename)
            if item.filename == "docProps/app.xml":
                data = re.sub(rb"<TitlesOfParts>.*?</TitlesOfParts>",
                              (f'<TitlesOfParts><vt:vector size="{len(TITLES)}" baseType="lpstr">{titles}</vt:vector></TitlesOfParts>'
                               f"<Company>Company {CANARY}</Company><Manager>Manager {CANARY}</Manager>").encode(), data, flags=re.S)
                data = data.replace(b"<Manager></Manager><Company></Company>", b"")
            elif item.filename == "ppt/presentation.xml" and sections_xml:
                ext = (b'<p:extLst><p:ext uri="{521415D9-36F7-43E2-AB2F-B90AF26B5E84}"><p14:sectionLst '
                       b'xmlns:p14="http://schemas.microsoft.com/office/powerpoint/2010/main"><p14:section name="Section '
                       + CANARY.encode() + b'" id="{11111111-2222-3333-4444-555555555555}"><p14:sldIdLst/></p14:section>'
                       b"</p14:sectionLst></p:ext></p:extLst>")
                if b"<p:extLst>" not in data:
                    data = data.replace(b"</p:presentation>", ext + b"</p:presentation>")
            z.writestr(item, data)
    return out.getvalue()


def all_text(pptx: bytes) -> str:
    """Every part of a .pptx as one text (XML parts as they are, others decoded loosely), for a search for a word."""
    z = zipfile.ZipFile(io.BytesIO(pptx))
    return "\n".join(f"<<{n}>>" + z.read(n).decode("utf-8", "ignore") for n in z.namelist())


def parts_with(pptx: bytes, word: str) -> list[str]:
    z = zipfile.ZipFile(io.BytesIO(pptx))
    return [n for n in z.namelist() if word.encode() in z.read(n)]


NEW = {"title": "Thruster campaign status", "slides": [
    {"layout": "title", "title": "Thruster campaign status", "subtitle": "Lab meeting"},
    {"layout": "section", "title": "Where we are"},
    {"layout": "bullets", "title": "Done since last time", "bullets": ["Cathode swapped and conditioned", "Twelve firings logged",
                                                                      "Thrust stand recalibrated", "Data pipeline rebuilt"]},
    {"layout": "timeline", "title": "Schedule", "today": "2026-12-09", "events": [
        {"title": "Cathode tests", "date": "2026-10-01", "end": "2026-11-15"},
        {"title": "Firing campaign", "date": "2026-11-01", "end": "2027-01-31"},
        {"title": "Analysis", "date": "2026-12-15", "end": "2027-02-28"},
        {"title": "Paper draft", "date": "2027-02-01", "end": "2027-03-31"}]},
    {"layout": "table", "title": "Open items", "columns": ["Item", "Owner", "Priority", "Status"],
     "rows": [["Vacuum gauge", "Sam", "High", "Open"], ["Plume probe", "Rui", "Medium", "In work"], ["Scripts", "Kai", "Low", "Done"]]},
    {"layout": "section", "title": "What is next"},
    {"layout": "bullets", "title": "Next month", "bullets": ["Finish the firing campaign", "Start the analysis", "Outline the paper"]},
]}
