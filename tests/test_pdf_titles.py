"""The title a PDF gets on import (app/pdftext.py): the PDF's Title field when it is plausible, else the lines set
in the largest type near the top of page 1, never an author list, an affiliation, a journal header, a template's
placeholder or a section heading.

Measured on the 118 arXiv PDFs of the Windows test set: the old first-plausible-line guess was right 8 times in 40;
this is right 111 times in 118.
"""
from __future__ import annotations

import pytest

from research_brain import pdftext as P


@pytest.mark.parametrize("line", [
    "Kazuma Emoto,1 Kazunori Takahashi,2",
    "Kazuma Emoto,1,a) Kazunori Takahashi,2",
    "and S. Putvinskii2",
    ", and the EAST Team",
    "Peng Shi1,2,3, Yuhan Wang2",
    "José Leonardo Ferreira, Daniela Andrade Raslan, Guilherme Morais de Carvalho",
])
def test_author_lines_are_not_titles(line):
    assert not P.title_ok(line)


@pytest.mark.parametrize("line", [
    "1Center for Theoretical Physics, Massachusetts Institute of Technology, Cambridge, MA 02139",
    "Landau Institute for Theoretical Physics RAS,",
    "Manuscript",
    "Sample HTPD article for RSI",
    "Type of the Paper (Article",
    "1. Introduction",
    "a) PipeGCN (full-graph)",
])
def test_affiliations_headers_and_placeholders_are_not_titles(line):
    assert not P.title_ok(line)


@pytest.mark.parametrize("line", [
    "Dynamics of twisted electron impact ionization of CH4 and NH3 molecule",  # formulas aren't author marks
    "Numerical investigation of internal plasma currents in a magnetic nozzle",
    "Plasma sheath physics: A circuital description, amelioration, and application",
    "and a Power Processing Unit",  # the second line of a title that wraps
])
def test_real_titles_pass(line):
    assert P.title_ok(line)


def test_the_title_field_wins_when_plausible_else_the_page():
    assert P.best_title("Breathing Mode in Hall Thrusters", "A Different Line Set Large") == "Breathing Mode in Hall Thrusters"
    assert P.best_title("Microsoft Word - draft3.docx", "Breathing Mode in Hall Thrusters") == "Breathing Mode in Hall Thrusters"
    assert P.best_title("Type of the Paper (Article", "Breathing Mode in Hall Thrusters") == "Breathing Mode in Hall Thrusters"
    assert P.best_title("", "Kazuma Emoto,1 Kazunori Takahashi,2") == ""


def test_a_wrapped_title_in_large_type_is_read_from_the_page(tmp_path):
    reportlab = pytest.importorskip("reportlab")  # noqa: F841
    from reportlab.lib.pagesizes import letter
    from reportlab.pdfgen import canvas
    f = tmp_path / "paper.pdf"
    c = canvas.Canvas(str(f), pagesize=letter)
    c.setTitle("")  # no Title field: the page decides
    c.setFont("Helvetica", 9); c.drawString(72, 760, "Physics of Plasmas, Vol. 31 (2024)")
    c.setFont("Helvetica-Bold", 20); c.drawString(72, 700, "Simulation Study of Coupling Effects Between")
    c.drawString(72, 676, "a Hall Thruster and a Power Processing Unit")
    c.setFont("Helvetica", 12); c.drawString(72, 640, "Zirui Fan1, Yinjian Zhao1,*, Jingjing Li2")
    c.setFont("Helvetica", 9); c.drawString(72, 620, "1School of Energy Science, Harbin Institute of Technology, China")
    c.setFont("Helvetica", 10); c.drawString(72, 580, "Abstract. Hall thrusters couple to their power processing units.")
    c.showPage(); c.save()
    text, title = P.extract_inprocess(f, max_pages=1)
    assert title == "Simulation Study of Coupling Effects Between a Hall Thruster and a Power Processing Unit"
