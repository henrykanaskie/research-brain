"""A small paper PDF with a drawn figure (bars and axes) under its caption, a table with rules, and in-text
mentions of both before them: what app/pdfvision.py has to find and crop."""
from pathlib import Path


def make_paper(path: Path, two_column: bool = False) -> Path:
    from reportlab.lib.pagesizes import letter
    from reportlab.pdfgen import canvas
    W, H = letter
    c = canvas.Canvas(str(path), pagesize=letter)
    c.setFont("Helvetica", 11)
    y = H - 72
    for line in ["Flow pulsing in Hall thrusters", "", "As shown in Figure 1, thrust grows with power.",
                 "Table 1 lists the efficiencies we measured.", "This page has only text."]:
        c.drawString(72, y, line)
        y -= 16
    c.showPage()
    # page 2: the figure (axes and four bars) with its caption under it
    c.setFont("Helvetica", 11)
    c.drawString(72, H - 72, "Results")
    x0, y0 = (72, 380) if not two_column else (330, 380)
    c.setLineWidth(1)
    c.line(x0, y0, x0 + 220, y0)
    c.line(x0, y0, x0, y0 + 220)
    for k, h in enumerate((60, 110, 150, 190)):
        c.setFillColorRGB(0.1, 0.3, 0.7)
        c.rect(x0 + 20 + k * 50, y0, 30, h, stroke=0, fill=1)
    c.setFillColorRGB(0, 0, 0)
    c.setFont("Helvetica", 9)
    c.drawString(x0, y0 - 24, "Figure 1. Thrust rises with discharge power for all four gases.")
    c.drawString(72, 200, "Body text continues below the figure, far from it.")
    c.showPage()
    # page 3: the table, caption above, rules
    c.setFont("Helvetica", 9)
    c.drawString(72, H - 100, "Table 1: Efficiency by gas.")
    for k in range(4):
        c.line(72, H - 110 - k * 20, 400, H - 110 - k * 20)
        c.drawString(80, H - 125 - k * 20, f"Gas {k}    {50 + k}%")
    c.showPage()
    c.save()
    return path


def make_scan(path: Path, two_column: bool = False, dpi: int = 110) -> Path:
    """The same paper as pictures only (no text layer), as a scanner or a phone would make it."""
    import pypdfium2 as pdfium
    src = make_paper(path.with_name(path.stem + "-vector.pdf"), two_column)
    doc = pdfium.PdfDocument(str(src))
    pages = [doc[i].render(scale=dpi / 72).to_pil().convert("RGB") for i in range(len(doc))]
    doc.close()
    pages[0].save(path, "PDF", resolution=dpi, save_all=True, append_images=pages[1:])
    return path
