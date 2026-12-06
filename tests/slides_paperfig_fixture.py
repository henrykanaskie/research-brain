"""A paper with numbered figures, drawn with reportlab the way journals set them, for the tests of
app/slides_paperfig.py: a figure across a one-column page with its caption under it, a two-column page with a
picture in the left column and a figure of two panels in the right one, and a page whose caption stands over
its figure. build() returns where each thing was drawn, so a test can check a crop against it.

Boxes are (left, bottom, right, top) in PDF points, origin at the bottom left.
"""
from __future__ import annotations

import io
import textwrap
from pathlib import Path

PROSE = ("The discharge was operated at constant mass flow while the anode potential was stepped upward in equal "
         "increments. Each operating point was held for ten minutes before the thrust stand reading was recorded, "
         "and the cathode keeper was left floating throughout the campaign so that the coupling voltage could be "
         "followed. Uncertainties combine the calibration drift of the stand with the scatter of repeated runs. ")
CAPTIONS = {
    "1": "Figure 1. Thrust against anode potential for the three propellants at the nominal mass flow.",
    "2": "Fig. 2: Photograph of the plume at 300 V.",
    "3": "Figure 3. Ion current density (a) along the channel axis and (b) across the exit plane; the shaded band is one standard deviation of five runs.",
    "4": "FIG. 4. Electron temperature measured with the triple probe.",
}


def _para(c, text: str, x: float, y: float, width: float, size: float = 10, lead: float = 12.5, font: str = "Times-Roman"):
    """Text set in lines that fill `width`; returns (the y under the last line, the box of what was set)."""
    c.setFont(font, size)
    per = max(10, int(width / (size * 0.44)))
    top = y + size * 0.8
    right = x
    for ln in textwrap.wrap(text, per):
        c.drawString(x, y, ln)
        right = max(right, x + c.stringWidth(ln, font, size))
        y -= lead
    return y, (x, y + lead - size * 0.25, right, top)


def _plot(c, x: float, y: float, w: float, h: float, letter: str = "", bars: bool = False, band: bool = False):
    """A small plot with its axes, numbers and titles; returns the box of everything drawn for it."""
    c.setStrokeColorRGB(0, 0, 0)
    c.setLineWidth(0.8)
    ax, ay = x + 34, y + 30                 # the axes' corner: room for the numbers and titles
    pw, ph = w - 42, h - 44
    c.line(ax, ay, ax + pw, ay)
    c.line(ax, ay, ax, ay + ph)
    c.setFont("Helvetica", 7)
    for k in range(5):
        tx = ax + pw * k / 4
        c.line(tx, ay, tx, ay - 3)
        c.drawCentredString(tx, ay - 11, str(100 * k))
        ty = ay + ph * k / 4
        c.line(ax, ty, ax - 3, ty)
        c.drawRightString(ax - 5, ty - 2.5, f"{k * 0.5:.1f}")
    c.drawCentredString(ax + pw / 2, y + 6, "Anode potential (V)")
    c.saveState()
    c.translate(x + 8, ay + ph / 2)
    c.rotate(90)
    c.drawCentredString(0, 0, "Thrust (mN)")
    c.restoreState()
    if band:
        c.setFillColorRGB(0.8, 0.86, 0.95)
        p = c.beginPath()
        p.moveTo(ax + 4, ay + ph * 0.2)
        p.lineTo(ax + pw - 4, ay + ph * 0.7)
        p.lineTo(ax + pw - 4, ay + ph * 0.9)
        p.lineTo(ax + 4, ay + ph * 0.4)
        p.close()
        c.drawPath(p, stroke=0, fill=1)
    if bars:
        c.setFillColorRGB(0.13, 0.36, 0.75)
        for k in range(4):
            c.rect(ax + pw * (0.08 + 0.23 * k), ay, pw * 0.15, ph * (0.3 + 0.2 * k), stroke=0, fill=1)
    else:
        c.setStrokeColorRGB(0.13, 0.36, 0.75)
        c.setLineWidth(1.4)
        p = c.beginPath()
        p.moveTo(ax + 4, ay + ph * 0.3)
        for k in range(1, 9):
            p.lineTo(ax + pw * k / 8 - 2, ay + ph * (0.3 + 0.07 * k))
        c.drawPath(p, stroke=1, fill=0)
    c.setFillColorRGB(0, 0, 0)
    c.setStrokeColorRGB(0, 0, 0)
    if letter:
        c.setFont("Helvetica-Bold", 9)
        c.drawString(x + 2, y + h - 9, f"({letter})")
    return (x, y, x + w, y + h)


def _photo(w: int = 300, h: int = 200):
    from PIL import Image, ImageDraw
    from reportlab.lib.utils import ImageReader
    im = Image.new("RGB", (w, h), (20, 24, 40))
    d = ImageDraw.Draw(im)
    for k in range(12):
        d.ellipse((w // 2 - 12 * k, h // 2 - 7 * k, w // 2 + 12 * k, h // 2 + 7 * k), outline=(60 + 15 * k, 120, 255 - 10 * k))
    buf = io.BytesIO()
    im.save(buf, "PNG")
    buf.seek(0)
    return ImageReader(buf)


def build(path: Path) -> dict:
    """The paper at `path`. Returns {"figures": {n: {"page", "graphic": box, "caption": box}}, "body": {page: [boxes
    of running text]}, "size": (W, H)}."""
    from reportlab.lib.pagesizes import letter
    from reportlab.pdfgen import canvas
    W, H = letter
    c = canvas.Canvas(str(path), pagesize=letter)
    out = {"figures": {}, "body": {1: [], 2: [], 3: []}, "size": (W, H)}
    M = 72

    # ---- page 1: one column; text, Figure 1 across the column, its caption under it, text
    c.setFont("Times-Bold", 14)
    c.drawString(M, H - 80, "Thrust of a Hall thruster on three propellants")
    y, box = _para(c, PROSE * 2, M, H - 110, W - 2 * M)
    out["body"][1].append(box)
    g = _plot(c, M + 60, y - 215, W - 2 * M - 120, 200, bars=True)
    y2, cap = _para(c, CAPTIONS["1"], M, g[1] - 16, W - 2 * M, size=9, lead=11)
    out["figures"]["1"] = {"page": 1, "graphic": g, "caption": cap}
    y3, box = _para(c, "Figure 9 shows nothing here, since there is no ninth figure in this paper; see Fig. 7 for the same. " + PROSE * 2,
                    M, y2 - 14, W - 2 * M)
    out["body"][1].append(box)
    c.showPage()

    # ---- page 2: two columns; a photograph in the left one, a figure of two panels in the right one
    colw = (W - 2 * M - 18) / 2
    xl, xr = M, M + colw + 18
    y, box = _para(c, PROSE, xl, H - 90, colw)
    out["body"][2].append(box)
    ph_h = colw * 2 / 3
    c.drawImage(_photo(), xl, y - ph_h - 4, colw, ph_h)
    g = (xl, y - ph_h - 4, xl + colw, y - 4)
    y2, cap = _para(c, CAPTIONS["2"], xl, g[1] - 14, colw, size=9, lead=11)
    out["figures"]["2"] = {"page": 2, "graphic": g, "caption": cap}
    _yy, box = _para(c, PROSE * 2, xl, y2 - 12, colw)
    out["body"][2].append(box)
    y, box = _para(c, PROSE * 2, xr, H - 90, colw)
    out["body"][2].append(box)
    half = colw / 2
    ga = _plot(c, xr, y - 150, half, 140, letter="a")
    gb = _plot(c, xr + half, y - 150, half, 140, letter="b", band=True)
    g = (ga[0], ga[1], gb[2], ga[3])
    y2, cap = _para(c, CAPTIONS["3"], xr, g[1] - 14, colw, size=9, lead=11)
    out["figures"]["3"] = {"page": 2, "graphic": g, "caption": cap, "panels": [ga, gb]}
    _yy, box = _para(c, PROSE, xr, y2 - 12, colw)
    out["body"][2].append(box)
    c.showPage()

    # ---- page 3: the caption stands over its figure
    y, box = _para(c, PROSE * 2, M, H - 90, W - 2 * M)
    out["body"][3].append(box)
    y2, cap = _para(c, CAPTIONS["4"], M, y - 10, W - 2 * M, size=9, lead=11)
    g = _plot(c, M + 80, y2 - 200, W - 2 * M - 160, 190)
    out["figures"]["4"] = {"page": 3, "graphic": g, "caption": cap}
    _yy, box = _para(c, PROSE * 2, M, g[1] - 22, W - 2 * M)
    out["body"][3].append(box)
    c.showPage()
    c.save()
    return out
