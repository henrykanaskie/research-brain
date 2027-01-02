"""PDFs read by several threads at once (app/pdfone.py): the PDF engine can't, and took the whole server down with it.

Run:  .venv/bin/python -m pytest -q tests/test_pdf_threads.py
"""
from __future__ import annotations

import re
import os
import subprocess
import sys
from pathlib import Path

import pytest

pytest.importorskip("reportlab")
SRC = Path(__file__).resolve().parents[1] / "src"
WORK = """
import sys, threading, time
from pathlib import Path
from research_brain import annotate_pdf, chatfiles, noteimport, pdftext, pdfvision, slides_paperfig
pdf, scan, stop, bad = Path(sys.argv[1]), Path(sys.argv[2]), time.monotonic() + 4, []
jpeg = Path(sys.argv[3]).read_bytes()

def look(k):
    n = 0
    while time.monotonic() < stop:
        n += 1
        try:
            assert pdfvision.find(pdf, "figure", 2)[0] == 1
            pdfvision.render(pdf, n % 3, long_side=400 + 10 * n + k)
            assert "Page 1" in pdfvision.page_text(pdf, 0)
            assert chatfiles._pdf_page_count(pdf.read_bytes()) == 3
            assert annotate_pdf.annotate(pdf, [{"quote": "Page 1 says", "page": 1}])[1] == []
            assert noteimport.images_to_pdf([jpeg], scan.with_name(f"{k}.pdf")) == 1
            assert "Page 1" in pdftext.extract_inprocess(pdf)[0]
            assert slides_paperfig.locate_inprocess(pdf)["pages"] == 3
        except Exception as e:
            bad.append(repr(e))
            return
threads = [threading.Thread(target=look, args=(k,)) for k in range(6)]
[t.start() for t in threads]
[t.join() for t in threads]
print("bad:", bad)
"""


def test_pdfs_are_read_by_several_threads_at_once(tmp_path):
    from PIL import Image
    from reportlab.pdfgen import canvas
    pdf = tmp_path / "p.pdf"
    c = canvas.Canvas(str(pdf))
    for i in range(1, 4):
        c.drawString(72, 700, f"Page {i} says something")
        c.rect(100, 300, 300, 200, fill=1)
        c.drawString(100, 280, f"Figure {i}. A block")
        c.showPage()
    c.save()
    Image.new("RGB", (60, 40), "white").save(tmp_path / "p.jpg")
    r = subprocess.run([sys.executable, "-c", WORK, str(pdf), str(tmp_path / "s.pdf"), str(tmp_path / "p.jpg")], capture_output=True,
                       text=True, timeout=100, env={**os.environ, "PYTHONPATH": str(SRC), "RB_DATA_DIR": str(tmp_path / "data")})
    assert (r.returncode, r.stdout.strip()) == (0, "bad: []"), r.stderr[-800:]


def test_everything_that_opens_a_pdf_here_waits_its_turn():
    """A new place that opens one in the app's own process has to be @alone (or run in a child process)."""
    known = {"pdfvision.py", "annotate_pdf.py", "chatfiles.py", "noteimport.py", "pdftext.py", "ocr.py", "pdflayout.py",
             "pdfitems.py", "slides_paperfig.py"}  # (the last two through pdflayout.open_pdf)
    found = {p.name for p in (SRC / "research_brain").glob("*.py") if re.search(r"PdfDocument|\bopen_pdf\b", p.read_text(encoding="utf-8"))}
    assert found == known, "opens a PDF: see app/pdfone.py"
