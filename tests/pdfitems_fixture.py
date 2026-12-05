"""Paper pages with tables and displayed equations, drawn with reportlab the way LaTeX sets them, for the tests
of app/pdftables.py and app/pdfequations.py. Each maker returns what it drew (the table's rows as text, the
equations' boxes), so a test can compare what was extracted cell for cell.

Boxes are (left, bottom, right, top) in PDF points, origin at the bottom left.
"""
from __future__ import annotations

import textwrap
from pathlib import Path

PROSE = ("The discharge was operated at constant mass flow while the anode potential was stepped upward in equal "
         "increments. Each operating point was held for ten minutes before the thrust stand reading was recorded, "
         "and the cathode keeper was left floating throughout the campaign so that the coupling voltage could be "
         "followed. Uncertainties combine the calibration drift of the stand with the scatter of repeated runs.")

BOOKTABS = [["Propellant", "Power (kW)", "Thrust (mN)", "Efficiency (%)"],
            ["Xenon", "1.35", "83.1 ± 0.4", "52.3 ± 1.1"],
            ["Krypton", "1.35", "64.7 ± 0.6", "41.0 ± 1.4"],
            ["Argon", "1.50", "48.2 ± 0.9", "28.6 ± 2.0"],
            ["Iodine", "1.20", "79.5 ± 0.5", "49.8 ± 1.2"],
            ["Bismuth", "2.00", "101.3 ± 1.8", "44.1 ± 2.6"]]
BOOKTABS_CAPTION = "Table 2: Thruster performance by propellant at the nominal operating point."

GRID = [["Sample", "Anneal (°C)", "Grain size (nm)", "Remarks"],
        ["A1", "450", "12.4", "as deposited"],
        ["A2", "600", "18.9", "partly recrystallised film"],
        ["B1", "750", "31.0", "cracked"],
        ["B2", "900", "47.5", "delaminated at the edge"]]
GRID_CAPTION = "Table 1. Grain size after annealing."

NARROW = [["Gas", "Mass (u)", "Ei (eV)"],
          ["Xe", "131.29", "12.13"],
          ["Kr", "83.80", "14.00"],
          ["Ar", "39.95", "15.76"],
          ["Ne", "20.18", "21.56"]]
NARROW_CAPTION = "Table 3: Propellant properties."

# what a reader makes of the merged header: the spanning cell goes with each column under it
MERGED = [["Gas", "Thrust (mN) Mean", "Thrust (mN) Std", "Isp (s) Mean", "Isp (s) Std"],
          ["Xenon", "83.1", "0.4", "1620", "25"],
          ["Krypton", "64.7", "0.6", "1410", "31"],
          ["Argon", "48.2", "0.9", "1180", "44"]]
MERGED_CAPTION = "Table 4: Thrust and specific impulse, mean and standard deviation of five runs."

PLAIN = [["Run", "Pressure (Pa)", "Current (A)", "Voltage (V)"],
         ["1", "0.012", "4.50", "300"],
         ["2", "0.015", "4.62", "300"],
         ["3", "0.019", "4.81", "350"],
         ["4", "0.024", "5.02", "350"]]
PLAIN_CAPTION = "Table 5: Operating points of the second campaign."

MESSY_CAPTION = "Table 6: Notes on each run."


def _canvas(path: Path):
    from reportlab.lib.pagesizes import letter
    from reportlab.pdfgen import canvas
    return canvas.Canvas(str(path), pagesize=letter), letter[0], letter[1]


def _para(c, x, y, width, text=PROSE, size=10, lead=12, font="Times-Roman", indent=0):
    """A paragraph set flush left (words per line from the width); returns the y under it."""
    from reportlab.pdfbase.pdfmetrics import stringWidth
    c.setFont(font, size)
    words, line, first = text.split(), [], True
    for w in words + [None]:
        trial = " ".join(line + [w]) if w is not None else None
        room = width - (indent if first else 0)
        if w is None or stringWidth(trial, font, size) > room:
            if line:
                c.drawString(x + (indent if first else 0), y, " ".join(line))
                y -= lead
                first = False
            line = [w] if w is not None else []
        else:
            line.append(w)
    return y


def _booktabs(c, x, y, widths, rows, size=9, lead=13, header_rows=1, align=None, font="Times-Roman"):
    """Rows between three rules; returns (box, y under the table). align: per column 'l', 'c' or 'r'."""
    total = sum(widths)
    align = align or ["l"] + ["r"] * (len(widths) - 1)
    top = y
    c.setLineWidth(0.8)
    c.line(x, y, x + total, y)
    y -= lead
    for k, row in enumerate(rows):
        cx = x
        c.setFont(font, size)
        for j, cell in enumerate(row):
            if align[j] == "l":
                c.drawString(cx + 4, y + 3, cell)
            elif align[j] == "r":
                c.drawRightString(cx + widths[j] - 4, y + 3, cell)
            else:
                c.drawCentredString(cx + widths[j] / 2, y + 3, cell)
            cx += widths[j]
        if k == header_rows - 1:
            c.setLineWidth(0.5)
            c.line(x, y - 2, x + total, y - 2)
            y -= 3
        y -= lead
    y += lead - 3
    c.setLineWidth(0.8)
    c.line(x, y, x + total, y)
    return (x, y, x + total, top), y - 16


def make_booktabs(path: Path) -> dict:
    """One column: prose, the caption, a booktabs table with units and ± values, prose."""
    c, W, H = _canvas(path)
    y = _para(c, 72, H - 80, W - 144, indent=12)
    y -= 10
    c.setFont("Times-Roman", 9)
    c.drawString(72, y, BOOKTABS_CAPTION)
    box, y = _booktabs(c, 110, y - 8, [90, 80, 100, 110], BOOKTABS)
    _para(c, 72, y - 6, W - 144, indent=12)
    c.showPage()
    c.save()
    return {"rows": BOOKTABS, "caption": BOOKTABS_CAPTION, "box": box, "page": 1}


def make_grid(path: Path) -> dict:
    """A fully ruled table (every cell boxed) with a cell whose text takes two lines; the caption is under it."""
    c, W, H = _canvas(path)
    y = _para(c, 72, H - 80, W - 144)
    widths, x, top = [60, 80, 90, 110], 100, y - 14
    heights = [18, 18, 28, 18, 28]
    c.setLineWidth(0.6)
    yy = top
    ys = [top]
    for h in heights:
        yy -= h
        ys.append(yy)
    xs = [x]
    for w in widths:
        xs.append(xs[-1] + w)
    for v in xs:
        c.line(v, ys[0], v, ys[-1])
    for h in ys:
        c.line(xs[0], h, xs[-1], h)
    c.setFont("Helvetica", 9)
    for i, row in enumerate(GRID):
        for j, cell in enumerate(row):
            parts = textwrap.wrap(cell, 22) if heights[i] > 20 else [cell]
            for k, part in enumerate(parts):
                c.drawString(xs[j] + 4, ys[i] - 12 - 10 * k, part)
    c.drawString(x, ys[-1] - 14, GRID_CAPTION)
    _para(c, 72, ys[-1] - 40, W - 144)
    c.showPage()
    c.save()
    return {"rows": GRID, "caption": GRID_CAPTION, "box": (xs[0], ys[-1], xs[-1], ys[0]), "page": 1}


def make_two_column(path: Path) -> dict:
    """Two columns of prose with a narrow table in the right one."""
    c, W, H = _canvas(path)
    c.setFont("Times-Bold", 14)
    c.drawCentredString(W / 2, H - 60, "Propellant choice for low power Hall thrusters")
    cw = 240
    xl, xr = 54, 54 + cw + 24
    y = H - 90
    for _ in range(4):
        y = _para(c, xl, y, cw, indent=10) - 2
    y = _para(c, xr, H - 90, cw, indent=10) - 8
    c.setFont("Times-Roman", 9)
    c.drawString(xr, y, NARROW_CAPTION)
    box, y = _booktabs(c, xr + 10, y - 8, [60, 80, 80], NARROW)
    for _ in range(2):
        y = _para(c, xr, y - 4, cw, indent=10)
    c.showPage()
    c.save()
    return {"rows": NARROW, "caption": NARROW_CAPTION, "box": box, "page": 1}


def make_merged(path: Path) -> dict:
    """A header cell that spans two columns, each with its own short rule under it (\\cmidrule), over a second
    header row."""
    c, W, H = _canvas(path)
    y = _para(c, 72, H - 80, W - 144)
    y -= 10
    c.setFont("Times-Roman", 9)
    c.drawString(72, y, MERGED_CAPTION)
    x, widths, lead = 110, [80, 70, 60, 70, 60], 13
    total = sum(widths)
    top = y - 8
    y = top
    c.setLineWidth(0.8)
    c.line(x, y, x + total, y)
    y -= lead
    c.drawCentredString(x + 80 + 65, y + 3, "Thrust (mN)")
    c.drawCentredString(x + 80 + 130 + 65, y + 3, "Isp (s)")
    c.setLineWidth(0.4)
    c.line(x + 86, y - 1, x + 80 + 130 - 6, y - 1)
    c.line(x + 80 + 130 + 6, y - 1, x + total - 4, y - 1)
    y -= lead
    for j, cell in enumerate(["Gas", "Mean", "Std", "Mean", "Std"]):
        cx = x + sum(widths[:j])
        (c.drawString(cx + 4, y + 3, cell) if j == 0 else c.drawRightString(cx + widths[j] - 4, y + 3, cell))
    c.setLineWidth(0.5)
    c.line(x, y - 2, x + total, y - 2)
    y -= lead + 3
    for row in MERGED[1:]:
        for j, cell in enumerate(row):
            cx = x + sum(widths[:j])
            (c.drawString(cx + 4, y + 3, cell) if j == 0 else c.drawRightString(cx + widths[j] - 4, y + 3, cell))
        y -= lead
    y += lead - 3
    c.setLineWidth(0.8)
    c.line(x, y, x + total, y)
    _para(c, 72, y - 22, W - 144)
    c.showPage()
    c.save()
    return {"rows": MERGED, "caption": MERGED_CAPTION, "box": (x, y, x + total, top), "page": 1}


def make_plain(path: Path) -> dict:
    """A table with no rules at all: the caption, then columns lined up by white space."""
    c, W, H = _canvas(path)
    y = _para(c, 72, H - 80, W - 144)
    y -= 12
    c.setFont("Times-Roman", 9)
    c.drawString(72, y, PLAIN_CAPTION)
    y -= 18
    top = y + 10
    xs = [120, 190, 300, 400]
    for row in PLAIN:
        for j, cell in enumerate(row):
            c.drawString(xs[j], y, cell)
        y -= 13
    bottom = y + 10
    _para(c, 72, y - 22, W - 144)
    c.showPage()
    c.save()
    from reportlab.pdfbase.pdfmetrics import stringWidth
    right = xs[-1] + max(stringWidth(r[-1], "Times-Roman", 9) for r in PLAIN)
    return {"rows": PLAIN, "caption": PLAIN_CAPTION, "box": (xs[0], bottom + 2, right, top - 3), "page": 1}


def make_messy(path: Path) -> dict:
    """A table whose cells do not line up: each row's text starts and ends at other places, so there is no
    column a reader could trust."""
    c, W, H = _canvas(path)
    y = _para(c, 72, H - 80, W - 144)
    y -= 12
    c.setFont("Times-Roman", 9)
    c.drawString(72, y, MESSY_CAPTION)
    x, total = 100, 380
    top = y - 8
    y = top
    c.setLineWidth(0.8)
    c.line(x, y, x + total, y)
    y -= 13
    rows = [(0, "Run 1 nominal 300 V"), (150, "4.5 A stable"), (290, "no arcs seen"),
            (40, "Run 2 after venting the chamber twice"), (250, "4.62"), (330, "arcs 3"),
            (10, "Run 3"), (90, "350 V 4.81 A"), (200, "drifting upward slowly"), (340, "7"),
            (60, "Run 4 repeated"), (180, "350"), (230, "5.02 A and"), (300, "stable again 0")]
    per = [3, 3, 4, 4]
    k = 0
    for n in per:
        for dx, text in rows[k:k + n]:
            c.drawString(x + dx, y + 3, text)
        k += n
        y -= 13
    y += 10
    c.line(x, y, x + total, y)
    _para(c, 72, y - 22, W - 144)
    c.showPage()
    c.save()
    return {"caption": MESSY_CAPTION, "box": (x, y, x + total, top), "page": 1}


def _equation_page(c, W, H, x, width, y, first=7):
    """Prose, a displayed equation with its number, prose with inline maths, a displayed fraction with its
    number, prose. Returns [{"n", "box"}] of the two equations (the box holds the equation and its number)."""
    from reportlab.pdfbase.pdfmetrics import stringWidth
    out = []
    y = _para(c, x, y, width, indent=12)
    y = _para(c, x, y, width, "The thrust follows from the momentum of the accelerated ions, which gives", indent=12)
    # ---- equation 1: T = m v_e + (p_e - p_a) A, centred, number at the right margin
    y -= 10
    parts = [("Times-Italic", "T"), ("Times-Roman", " = "), ("Times-Italic", "m v"), ("Times-Roman", " + ("),
             ("Times-Italic", "p"), ("Times-Roman", " \u2212 "), ("Times-Italic", "q"), ("Times-Roman", ") "),
             ("Times-Italic", "A")]
    size = 11
    wsum = sum(stringWidth(t, f, size) for f, t in parts)
    cx = x + (width - wsum) / 2
    left = cx
    for f, t in parts:
        c.setFont(f, size)
        c.drawString(cx, y, t)
        cx += stringWidth(t, f, size)
    c.setFont("Times-Roman", 10)
    c.drawRightString(x + width, y, f"({first})")
    out.append({"n": str(first), "box": (left, y - 3, x + width, y + 9), "eq": (left, y - 3, cx, y + 9)})
    y -= 22
    y = _para(c, x, y, width, "where m is the mass flow rate and v = 2eV / M is the exhaust speed, so that E = mc "
                              "would be the wrong scale here. The anode efficiency compares the jet power with the "
                              "electrical power drawn by the discharge and is defined by")
    # ---- equation 2: eta = T^2 / (2 m P), a fraction with a bar
    y -= 16
    c.setFont("Symbol", size)
    eta_w = stringWidth("\u03b7", "Symbol", size)
    num, den = "T", "2 m P"
    fw = max(stringWidth(num, "Times-Italic", size), stringWidth(den, "Times-Italic", size)) + 6
    eqw = eta_w + stringWidth(" = ", "Times-Roman", size) + fw
    cx = x + (width - eqw) / 2
    left = cx
    c.drawString(cx, y, "\u03b7")
    cx += eta_w
    c.setFont("Times-Roman", size)
    c.drawString(cx, y, " = ")
    cx += stringWidth(" = ", "Times-Roman", size)
    c.setFont("Times-Italic", size)
    c.drawCentredString(cx + fw / 2, y + 8, num)
    c.setFont("Times-Roman", 7)
    c.drawString(cx + fw / 2 + 4, y + 13, "2")
    c.setFont("Times-Italic", size)
    c.drawCentredString(cx + fw / 2, y - 9, den)
    c.setLineWidth(0.5)
    c.line(cx, y + 4, cx + fw, y + 4)
    c.setFont("Times-Roman", 10)
    c.drawRightString(x + width, y, f"({first + 1})")
    out.append({"n": str(first + 1), "box": (left, y - 12, x + width, y + 19), "eq": (left, y - 12, cx + fw, y + 19)})
    y -= 28
    y = _para(c, x, y, width, "with P the discharge power. Both quantities were evaluated at every operating point "
                              "of the campaign, and the values are collected in the table.")
    return out, y


def make_equations(path: Path) -> dict:
    """One page: two numbered displayed equations, (7) and (8), between paragraphs that hold inline maths."""
    c, W, H = _canvas(path)
    eqs, y = _equation_page(c, W, H, 72, W - 144, H - 80)
    _para(c, 72, y - 4, W - 144, indent=12)
    c.showPage()
    c.save()
    return {"equations": eqs, "page": 1, "margins": (72, W - 72)}


def make_paper(path: Path) -> dict:
    """A three page paper: p. 1 two columns with a table in the right one, p. 2 equations (7) and (8), p. 3 a
    booktabs table and a table with a merged header."""
    c, W, H = _canvas(path)
    c.setFont("Times-Bold", 14)
    c.drawCentredString(W / 2, H - 60, "Propellant choice for low power Hall thrusters")
    cw = 240
    xl, xr = 54, 54 + cw + 24
    y = H - 90
    for _ in range(4):
        y = _para(c, xl, y, cw, indent=10) - 2
    y = _para(c, xr, H - 90, cw, indent=10) - 8
    c.setFont("Times-Roman", 9)
    c.drawString(xr, y, NARROW_CAPTION)
    _box, y = _booktabs(c, xr + 10, y - 8, [60, 80, 80], NARROW)
    for _ in range(2):
        y = _para(c, xr, y - 4, cw, indent=10)
    c.showPage()
    eqs, y = _equation_page(c, W, H, 72, W - 144, H - 80)
    _para(c, 72, y - 4, W - 144, indent=12)
    c.showPage()
    y = _para(c, 72, H - 80, W - 144, indent=12) - 10
    c.setFont("Times-Roman", 9)
    c.drawString(72, y, BOOKTABS_CAPTION)
    _box, y = _booktabs(c, 110, y - 8, [90, 80, 100, 110], BOOKTABS)
    y = _para(c, 72, y - 6, W - 144, indent=12) - 10
    c.setFont("Times-Roman", 9)
    c.drawString(72, y, PLAIN_CAPTION)
    y -= 18
    for row in PLAIN:
        for j, cell in enumerate(row):
            c.drawString([120, 190, 300, 400][j], y, cell)
        y -= 13
    _para(c, 72, y - 12, W - 144, indent=12)
    c.showPage()
    c.save()
    return {"tables": {"3": NARROW, "2": BOOKTABS, "5": PLAIN}, "equations": eqs}


SUPER = [["Gas", "Pressure (Pa)", "Rate (s^−1)"],
         ["Xenon", "1.2×10^−3", "4.10^a"],
         ["Krypton", "3.4×10^−3", "5.25"],
         ["Argon", "5.6×10^−2", "6.75"]]
SUPER_CAPTION = "Table 7: Pressures and rates; a: extrapolated."


def make_superscript(path: Path) -> dict:
    """A booktabs table whose numbers carry raised exponents and a footnote mark."""
    from reportlab.pdfbase.pdfmetrics import stringWidth
    c, W, H = _canvas(path)
    y = _para(c, 72, H - 80, W - 144) - 10
    c.setFont("Times-Roman", 9)
    c.drawString(72, y, SUPER_CAPTION)
    x, widths, lead = 110, [90, 110, 90], 13
    total = sum(widths)
    top = y - 8
    y = top
    c.setLineWidth(0.8)
    c.line(x, y, x + total, y)
    y -= lead
    for k, row in enumerate(SUPER):
        cx = x
        for cell in row:
            base, _, sup = cell.partition("^")
            c.setFont("Times-Roman", 9)
            c.drawString(cx + 4, y + 3, base)
            if sup:
                c.setFont("Times-Roman", 6)
                c.drawString(cx + 4 + stringWidth(base, "Times-Roman", 9), y + 7, sup)
            cx += widths[row.index(cell)]
        if k == 0:
            c.setLineWidth(0.5)
            c.line(x, y - 2, x + total, y - 2)
            y -= 3
        y -= lead
    y += lead - 3
    c.setLineWidth(0.8)
    c.line(x, y, x + total, y)
    _para(c, 72, y - 22, W - 144)
    c.showPage()
    c.save()
    return {"rows": SUPER, "caption": SUPER_CAPTION, "box": (x, y, x + total, top), "page": 1}


# ---------------------------------------------------------------- three papers in other layouts
# Laid out as journals do (not as the makers above): what the reading was not shaped on. Each returns
# (path, {"tables": [(number, rows, where)], "equations": [what is displayed, in order]}).
def _sw(text, font, size):
    from reportlab.pdfbase.pdfmetrics import stringWidth
    return stringWidth(text, font, size)


T = ("Measurements of the ion velocity distribution were taken along the channel centreline with laser induced "
     "fluorescence. The metastable population was probed near 834.7 nm and the signal was demodulated with a "
     "lock in amplifier referenced to the chopper. Background emission was subtracted shot by shot, and the "
     "saturation broadening was kept below the natural linewidth by attenuating the probe beam.")

def seq(c, x, y, parts, size=10):
    for f, t, dy, s in parts:
        c.setFont(f, s or size); c.drawString(x, y + dy, t); x += _sw(t, f, s or size)
    return x

def width(parts, size=10):
    return sum(_sw(t, f, s or size) for f, t, dy, s in parts)

def eq_line(c, x, w, y, parts, num, size=10):
    wd = width(parts, size); seq(c, x + (w - wd) / 2, y, parts, size)
    if num:
        c.setFont("Times-Roman", 10); c.drawRightString(x + w, y, f"({num})")

I, R, S = "Times-Italic", "Times-Roman", "Symbol"

# ---------------------------------------------------------------- paper A: two columns, A4
def make_paper_a(path: Path):
    """Two columns on A4, as a physics journal sets it: three numbered equations (two of them an aligned
    pair), one without a number, a fraction; a table in a column; a table across the page between double rules
    with a header on two rows."""
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas
    p = path; c = canvas.Canvas(str(p), pagesize=A4); W, H = A4
    truth = {"tables": [], "equations": []}
    c.setFont("Times-Bold", 15); c.drawCentredString(W / 2, H - 55, "Ion acceleration in a magnetically shielded thruster")
    c.setFont(R, 10); c.drawCentredString(W / 2, H - 72, "A. Author and B. Author")
    y = _para(c, 80, H - 95, W - 160, "Abstract. " + T, size=9, lead=11)
    cw = 236; xl = 50; xr = xl + cw + 23
    y0 = y - 14
    y = _para(c, xl, y0, cw, T, indent=10)
    y = _para(c, xl, y, cw, "The axial momentum balance for the ions reads", indent=10)
    y -= 10
    eq_line(c, xl, cw, y, [(I, "m", 0, 0), (I, "i", -2, 7), (I, " n u", 0, 0), (R, " (", 0, 0), (I, "du", 0, 0), (R, "/", 0, 0), (I, "dz", 0, 0), (R, ") = ", 0, 0), (I, "e n E", 0, 0), (R, " − ", 0, 0), (I, "m", 0, 0), (I, "i", -2, 7), (I, " S u", 0, 0)], 1)
    truth["equations"].append("(1) p1")
    y -= 20
    y = _para(c, xl, y, cw, "where S is the ionisation source. Energy conservation and the continuity of the ion flux give the pair")
    y -= 10
    eq_line(c, xl, cw, y, [(I, "u", 0, 0), (R, "2", 4, 7), (R, " = 2", 0, 0), (I, "e", 0, 0), (S, "φ", 0, 0), (R, " / ", 0, 0), (I, "m", 0, 0), (I, "i", -2, 7), (R, ",", 0, 0)], 2)
    y -= 15
    eq_line(c, xl, cw, y, [(I, "n u A", 0, 0), (R, " = ", 0, 0), (S, "Γ", 0, 0), (R, "0", -2, 7), (R, " + ", 0, 0), (S, "∫", 0, 12), (I, " S A dz", 0, 0), (R, ".", 0, 0)], 3)
    truth["equations"] += ["(2) p1", "(3) p1"]
    y -= 20
    for _ in range(3):
        y = _para(c, xl, y, cw, T, indent=10)
    # right column: table then text then unnumbered equation
    y = _para(c, xr, y0, cw, T, indent=10) - 8
    cap = "TABLE I. Operating conditions of the three test cases."
    c.setFont(R, 9); c.drawString(xr, y, cap)
    rows = [["Case", "Vd (V)", "Id (A)", "B (mT)"], ["A", "300", "4.50", "16.2"], ["B", "400", "4.48", "18.9"], ["C", "600", "4.61", "22.4"]]
    box, y = _booktabs(c, xr + 8, y - 8, [50, 55, 55, 55], rows)
    truth["tables"].append(("I", rows, "p1"))
    y = _para(c, xr, y - 2, cw, T, indent=10)
    y = _para(c, xr, y, cw, "The electron temperature is taken as isothermal along a field line, so that", indent=10)
    y -= 10
    eq_line(c, xr, cw, y, [(S, "φ", 0, 0), (R, " − ", 0, 0), (I, "T", 0, 0), (I, "e", -2, 7), (R, " ln ", 0, 0), (I, "n", 0, 0), (R, " = const", 0, 0)], None)
    truth["equations"].append("unnumbered p1")
    y -= 20
    y = _para(c, xr, y, cw, "holds, with T = 25 eV at the channel exit and n = 2 in arbitrary units upstream. " + T)
    c.showPage()
    # page 2: a wide table across both columns with a merged header, then two columns
    cap = "TABLE II. Peak ion velocity and its axial position, measured and simulated, for each case."
    c.setFont(R, 9); c.drawString(xl, H - 60, cap)
    x, widths = xl + 40, [60, 80, 80, 80, 80]; total = sum(widths); y = H - 68; top = y
    c.setLineWidth(0.8); c.line(x, y, x + total, y); c.line(x, y - 2, x + total, y - 2)   # double rule, as REVTeX
    y -= 15
    c.drawCentredString(x + 60 + 80, y + 3, "Measured"); c.drawCentredString(x + 60 + 160 + 80, y + 3, "Simulated")
    c.setLineWidth(0.4); c.line(x + 66, y - 1, x + 60 + 154, y - 1); c.line(x + 60 + 166, y - 1, x + total - 6, y - 1)
    y -= 13
    hdr = ["Case", "u (km/s)", "z (mm)", "u (km/s)", "z (mm)"]
    data = [["A", "17.2 ± 0.3", "4.1", "17.9", "3.6"], ["B", "20.4 ± 0.3", "4.8", "21.0", "4.4"], ["C", "25.1 ± 0.5", "6.0", "25.8", "5.2"]]
    for j, cell in enumerate(hdr):
        c.drawCentredString(x + sum(widths[:j]) + widths[j] / 2, y + 3, cell)
    c.setLineWidth(0.5); c.line(x, y - 2, x + total, y - 2); y -= 16
    for r in data:
        for j, cell in enumerate(r):
            c.drawCentredString(x + sum(widths[:j]) + widths[j] / 2, y + 3, cell)
        y -= 13
    y += 10; c.setLineWidth(0.8); c.line(x, y, x + total, y); c.line(x, y - 2, x + total, y - 2)
    truth["tables"].append(("II", [["Case", "Measured u (km/s)", "Measured z (mm)", "Simulated u (km/s)", "Simulated z (mm)"]] + data, "p2"))
    y -= 22
    ya = y
    for _ in range(2):
        y = _para(c, xl, y, cw, T, indent=10)
    y = _para(c, xl, y, cw, "The thrust then follows from", indent=10)
    y -= 16
    # fraction: T = (Gamma m u) / (1 + beta)
    parts_l = [(I, "F", 0, 0), (R, " = ", 0, 0)]
    wl = width(parts_l); num = [(S, "Γ", 0, 0), (I, " m", 0, 0), (I, "i", -2, 7), (I, " u", 0, 0)]; den = [(R, "1 + ", 0, 0), (S, "β", 0, 0)]
    fw = max(width(num), width(den)) + 6
    x0 = xl + (cw - wl - fw) / 2
    seq(c, x0, y, parts_l); seq(c, x0 + wl + (fw - width(num)) / 2, y + 8, num); seq(c, x0 + wl + (fw - width(den)) / 2, y - 9, den)
    c.setLineWidth(0.5); c.line(x0 + wl, y + 3.5, x0 + wl + fw, y + 3.5)
    c.setFont(R, 10); c.drawRightString(xl + cw, y, "(4)")
    truth["equations"].append("(4) p2 fraction")
    y -= 26
    y = _para(c, xl, y, cw, "with β the divergence loss factor. " + T)
    y = ya
    for _ in range(3):
        y = _para(c, xr, y, cw, T, indent=10)
    c.setFont(R, 8)
    for k, ref in enumerate(["[1] A. Author, J. Appl. Phys. 101, 123456 (2007).", "[2] B. Author and C. Author, Phys. Plasmas 15, 1 (2008).", "[3] D. Author, Plasma Sources Sci. Technol. 20, 045001 (2011)."]):
        c.drawString(xr, y - 14 - 10 * k, ref)
    c.showPage(); c.save()
    return p, truth

# ---------------------------------------------------------------- paper B: one column, a figure, a table with group rows, caption below
def make_paper_b(path: Path):
    """One column in Helvetica: a plot (axes, grid lines, tick labels, a legend that reads "T = 300 K"), an
    equation numbered (2.1), and a table with its caption under it: headings for groups of rows, a first cell
    on two lines, labels wider than their values, a negative number, an empty cell, "118" in narrow digits."""
    p = path; c, W, H = _canvas(p)
    truth = {"tables": [], "equations": []}
    x, w = 90, W - 180
    c.setFont("Helvetica-Bold", 13); c.drawString(x, H - 70, "2  Materials and methods")
    y = _para(c, x, H - 92, w, T, font="Helvetica", size=10, lead=13)
    # a figure: axes, grid lines, tick labels, a legend with "T = 300 K"
    fx0, fy0 = x + 60, y - 170
    c.setLineWidth(0.8); c.line(fx0, fy0, fx0 + 260, fy0); c.line(fx0, fy0, fx0, fy0 + 150)
    c.setLineWidth(0.3)
    for k in range(1, 6):
        c.line(fx0, fy0 + 25 * k, fx0 + 260, fy0 + 25 * k)
        c.setFont("Helvetica", 7); c.drawRightString(fx0 - 4, fy0 + 25 * k - 2, f"{k * 0.2:.1f}")
    for k in range(6):
        c.drawCentredString(fx0 + 52 * k, fy0 - 10, str(k * 100))
    c.setFont("Helvetica", 8); c.drawString(fx0 + 170, fy0 + 132, "T = 300 K"); c.drawString(fx0 + 170, fy0 + 120, "T = 450 K")
    c.drawCentredString(fx0 + 130, fy0 - 22, "Anneal time (min)")
    c.setFont("Helvetica", 9); c.drawString(x, fy0 - 40, "Figure 3: Normalised grain growth against anneal time at two temperatures.")
    y = _para(c, x, fy0 - 62, w, "Grain growth was fitted with the usual power law", font="Helvetica", size=10, lead=13)
    y -= 8
    parts = [("Helvetica-Oblique", "d", 0, 0), ("Helvetica", "n", 4, 7), ("Helvetica", " − ", 0, 0), ("Helvetica-Oblique", "d", 0, 0), ("Helvetica", "0", -2, 7), ("Helvetica", "n", 4, 7),
             ("Helvetica", " = ", 0, 0), ("Helvetica-Oblique", "k t", 0, 0), ("Helvetica", " exp(−", 0, 0), ("Helvetica-Oblique", "Q", 0, 0), ("Helvetica", "/", 0, 0), ("Helvetica-Oblique", "RT", 0, 0), ("Helvetica", ")", 0, 0)]
    wd = width(parts); seq(c, x + (w - wd) / 2, y, parts)
    c.setFont("Helvetica", 10); c.drawRightString(x + w, y, "(2.1)")
    truth["equations"].append("(2.1) p1")
    y -= 22
    y = _para(c, x, y, w, "where n = 2 for ideal growth and Q is the activation energy. " + T, font="Helvetica", size=10, lead=13)
    c.showPage()
    # page 2: a table with group rows and a two-line cell, caption BELOW, hlines only
    y = _para(c, x, H - 80, w, T, font="Helvetica", size=10, lead=13) - 10
    cols = [x + 10, x + 120, x + 200, x + 290]; right = x + 400
    top = y
    c.setLineWidth(0.8); c.line(x, y, right, y); y -= 14
    c.setFont("Helvetica", 9)
    hdr = ["Film", "Thickness (nm)", "Roughness (nm)", "Resistivity (\u00b5\u2126 cm)"]   # the ohm sign, as the PDF has it
    hdr_drawn = ["Film", "Thickness (nm)", "Roughness (nm)", "Resistivity (µΩ cm)"]
    for j, t in enumerate(hdr_drawn[:3]):
        c.drawString(cols[j], y + 3, t)
    c.drawString(cols[3], y + 3, "Resistivity (µ")
    xx = cols[3] + _sw("Resistivity (µ", "Helvetica", 9); c.setFont("Symbol", 9); c.drawString(xx, y + 3, "Ω"); xx += _sw("Ω", "Symbol", 9)
    c.setFont("Helvetica", 9); c.drawString(xx, y + 3, " cm)")
    c.setLineWidth(0.5); c.line(x, y - 2, right, y - 2); y -= 16
    body = [["Sputtered"], ["Cu on Si", "120", "1.8", "2.31"], ["Cu on SiO2, annealed", "118", "−0.4", "2.05"],
            ["Evaporated"], ["Al on Si", "95", "0.9", "3.10"], ["Al on glass", "", "1.1", "3.42"]]
    for r in body:
        if len(r) == 1:
            c.setFont("Helvetica-Oblique", 9); c.drawString(cols[0] - 6, y + 3, r[0]); c.setFont("Helvetica", 9)
        else:
            for j, t in enumerate(r):
                if j == 0 and "," in t:
                    a, b = t.split(", "); c.drawString(cols[0], y + 3, a + ","); y -= 11; c.drawString(cols[0], y + 3, b)
                else:
                    c.drawString(cols[j], y + 3, t)
        y -= 13
    y += 10; c.setLineWidth(0.8); c.line(x, y, right, y)
    c.drawString(x, y - 14, "Table 4. Film properties. A negative roughness change means the film became smoother.")
    truth["tables"].append(("4", [hdr, ["Sputtered", "", "", ""], ["Cu on Si", "120", "1.8", "2.31"], ["Cu on SiO2, annealed", "118", "−0.4", "2.05"],
                                  ["Evaporated", "", "", ""], ["Al on Si", "95", "0.9", "3.10"], ["Al on glass", "", "1.1", "3.42"]], "p2"))
    _para(c, x, y - 40, w, T, font="Helvetica", size=10, lead=13)
    c.showPage(); c.save()
    return p, truth

# ---------------------------------------------------------------- paper C: a grid with a spanning cell, a table with no rules and ragged rows, long caption
def make_paper_c(path: Path):
    """A grid whose header cell spans three columns under a caption of two lines, a table with no rules and an
    empty cell, and an equation numbered (A1)."""
    p = path; c, W, H = _canvas(p)
    truth = {"tables": [], "equations": []}
    x, w = 72, W - 144
    y = _para(c, x, H - 80, w, T, indent=12) - 10
    cap1 = "Table 1: Detector settings used for the three campaigns. The gain was fixed after the first week,"
    cap2 = "and the integration time was doubled for the final campaign to recover the weaker lines."
    c.setFont(R, 9); c.drawString(x, y, cap1); c.drawString(x, y - 11, cap2)
    y -= 22
    xs = [x + 30, x + 130, x + 220, x + 310, x + 400]; ys = [y, y - 18, y - 36, y - 54, y - 72]
    c.setLineWidth(0.6)
    for yy in ys: c.line(xs[0], yy, xs[-1], yy)
    for k, xx in enumerate(xs):
        if k in (2, 3):
            c.line(xx, ys[1], xx, ys[-1])     # the top row's last three cells are one: "Integration time (ms)"
        else:
            c.line(xx, ys[0], xx, ys[-1])
    grid = [["Campaign", "Integration time (ms)"], ["First", "50", "50", "100"], ["Second", "50", "100", "100"], ["Third", "100", "200", "200"]]
    c.setFont(R, 9)
    c.drawString(xs[0] + 4, ys[0] - 12, "Campaign"); c.drawCentredString((xs[1] + xs[4]) / 2, ys[0] - 12, "Integration time (ms)")
    for i, r in enumerate(grid[1:], 1):
        for j, t in enumerate(r): c.drawString(xs[j] + 4, ys[i] - 12, t)
    truth["tables"].append(("1", [["Campaign"] + ["Integration time (ms)"] * 3] + grid[1:], "p1"))
    y = _para(c, x, ys[-1] - 22, w, T, indent=12) - 10
    c.drawString(x, y, "Table 2: Line identifications."); y -= 16
    rag = [["Line", "Wavelength (nm)", "Upper level", "Aki (1/s)"], ["Xe I", "823.16", "6p[3/2]2", "2.9e7"], ["Xe I", "828.01", "6p[1/2]0", "3.7e7"],
           ["Xe II", "484.43", "6p 4D", ""], ["Xe II", "529.22", "6p 4P", "8.9e7"]]
    cx = [x + 40, x + 110, x + 230, x + 340]
    for r in rag:
        for j, t in enumerate(r): c.drawString(cx[j], y, t)
        y -= 13
    truth["tables"].append(("2", rag, "p1 no rules, one empty cell"))
    y = _para(c, x, y - 10, w, "The line ratio model uses the corona balance", indent=12)
    y -= 12
    parts = [(I, "n", 0, 0), (I, "k", -2, 7), (S, " Σ", 0, 12), (I, " A", 0, 0), (I, "kj", -2, 7), (R, " = ", 0, 0), (I, "n", 0, 0), (I, "e", -2, 7), (I, " n", 0, 0), (R, "0", -2, 7), (I, " X", 0, 0), (I, "k", -2, 7), (R, "(", 0, 0), (I, "T", 0, 0), (I, "e", -2, 7), (R, ")", 0, 0)]
    eq_line(c, x, w, y, parts, "A1")
    truth["equations"].append("(A1) p1")
    y -= 22
    _para(c, x, y, w, "for each upper level k, where X is the excitation rate coefficient. " + T)
    c.showPage(); c.save()
    return p, truth
