"""A scanned paper for the text recognition tests (app/ocr.py): pages drawn as text, then turned into pictures
inside a PDF, so there is no text layer, as a scanner makes it. Page 1 is set in two columns under a title that
spans both; LEFT and RIGHT are the words of each column, in reading order."""
from __future__ import annotations

import textwrap
from pathlib import Path

TITLE = "Excitation of xenon by electron impact: a benchmark"
LEFT = ("Electron impact excitation of xenon was measured at incident energies from ten to eighty electron volts. "
        "The crossed beam apparatus used a hemispherical analyser and a movable gas nozzle to subtract background. "
        "Differential cross sections were normalised against the elastic scattering standard for helium. "
        "Each spectrum was recorded at fixed scattering angle while the residual energy was swept slowly.")
RIGHT = ("Our results agree with the relativistic distorted wave calculation above thirty electron volts. "
         "Below threshold resonances the measured ratios depart from theory by nearly forty percent. "
         "We attribute the remaining discrepancy to cascade contributions from the upper manifold. "
         "A quokka resonance near 23.7 kHz appeared whenever the cathode heater current was modulated.")
PAGE2 = ("Section two describes the vacuum chamber and the turbomolecular pumps that keep the base pressure low. "
         "The magnetic field was compensated by three orthogonal pairs of Helmholtz coils around the chamber.")


def _draw(c, two_column: bool = True, pages: int = 2):
    from reportlab.lib.pagesizes import letter
    W, H = letter
    c.setFont("Times-Bold", 15)
    c.drawCentredString(W / 2, H - 72, TITLE)
    c.setFont("Times-Roman", 10)
    cols = ((54, LEFT), (318, RIGHT)) if two_column else ((72, LEFT + " " + RIGHT),)
    for x, txt in cols:
        y = H - 110
        for ln in textwrap.wrap(txt, 52 if two_column else 95):
            c.drawString(x, y, ln)
            y -= 12.5
    c.showPage()
    for p in range(2, pages + 1):
        c.setFont("Times-Roman", 11)
        y = H - 80
        for ln in textwrap.wrap(f"Page {p}. " + PAGE2, 90):
            c.drawString(72, y, ln)
            y -= 15
        c.showPage()


def make_text_pdf(path: Path, two_column: bool = True, pages: int = 2) -> Path:
    """The paper with its text layer."""
    from reportlab.lib.pagesizes import letter
    from reportlab.pdfgen import canvas
    c = canvas.Canvas(str(path), pagesize=letter)
    _draw(c, two_column, pages)
    c.save()
    return path


def make_scanned_pdf(path: Path, two_column: bool = True, pages: int = 2, dpi: int = 150, keep_text: tuple = ()) -> Path:
    """The same paper as pictures of its pages: no text layer. keep_text: pages (from 1) left as they are, for a
    PDF that is only partly scanned."""
    import pypdfium2 as pdfium
    src = make_text_pdf(path.with_name(path.stem + "-vector.pdf"), two_column, pages)
    doc = pdfium.PdfDocument(str(src))
    images = [doc[i].render(scale=dpi / 72).to_pil().convert("RGB") for i in range(len(doc))]
    doc.close()
    if not keep_text:
        images[0].save(path, "PDF", resolution=dpi, save_all=True, append_images=images[1:])
        return path
    from pypdf import PdfReader, PdfWriter
    scan = path.with_name(path.stem + "-scan.pdf")
    images[0].save(scan, "PDF", resolution=dpi, save_all=True, append_images=images[1:])
    a, b, w = PdfReader(str(src)), PdfReader(str(scan)), PdfWriter()
    for i in range(len(a.pages)):
        w.add_page(a.pages[i] if i + 1 in keep_text else b.pages[i])
    with open(path, "wb") as f:
        w.write(f)
    return path


def make_garbage_pdf(path: Path) -> Path:
    """A PDF whose text layer is broken: what a reader extracts from its page is glyph debris (rows of squares,
    as a font with no usable character map leaves), not words."""
    from reportlab.lib.pagesizes import letter
    from reportlab.pdfgen import canvas
    c = canvas.Canvas(str(path), pagesize=letter)
    c.setFont("Helvetica", 11)
    for k, y in enumerate((700, 680, 660)):
        c.drawString(72, y, "".join(chr(0xE000 + (i * (7 + k)) % 200) for i in range(90)))
    c.showPage()
    c.save()
    return path
