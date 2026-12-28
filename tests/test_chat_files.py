"""A PDF given to a chat (paperclip, drop or paste: static/chatimg.js, app/chatfiles.py). The owner, 2026-12-15:
"i also need to be able to upload a pdf to a chat, not just images". Its text is read once and held for the chat,
it goes to the AI just before the question on every chat path, follow-up questions still carry it, nothing joins
the library, and a file the app no longer holds is said so instead of silently left out.

Run:  python -m pytest -q tests/test_chat_files.py
"""
from __future__ import annotations

import io

import pytest

from rb_app import add_note, load_server


def _pdf(lines_by_page) -> bytes:
    from reportlab.pdfgen import canvas
    buf = io.BytesIO()
    c = canvas.Canvas(buf)
    for lines in lines_by_page:
        y = 780
        for line in lines:
            c.drawString(60, y, line)
            y -= 18
        c.showPage()
    c.save()
    return buf.getvalue()


PAGES = [["Anomalous transport in a magnetic nozzle", "We measure a cross-field mobility of 0.37 m2/Vs at 300 gauss."] + ["Filler sentence about the experiment and its setup."] * 8,
         ["Section 2. The zebra-striped probe reads 41.5 eV at the throat."] + ["More filler on the second page."] * 8]


@pytest.fixture()
def client(tmp_path, monkeypatch):
    srv = load_server(monkeypatch, tmp_path, RB_AGENT="claude", RB_FAKE_STREAM_DELAY="0")
    from fastapi.testclient import TestClient
    c = TestClient(srv.app)
    add_note(c, title="Breathing mode in Hall thrusters", abstract="Ionization oscillations near 20 kHz.")
    sent = []
    real = srv.agents.guard_send   # everything sent to an AI passes this (the privacy check)

    def guard(b, purpose, *parts, **kw):
        if len(parts) == 2:  # (instruction, context); the backend's own wrapper checks the two joined once more
            sent.append(parts)
        return real(b, purpose, *parts, **kw)
    monkeypatch.setattr(srv.agents, "guard_send", guard)
    return srv, c, sent


def _give(c, data=None, name="nozzle.pdf"):
    r = c.post("/api/chat/file", files={"file": (name, data or _pdf(PAGES), "application/pdf")})
    assert r.status_code == 200, r.text
    return r.json()


def test_a_pdf_given_to_a_chat_is_read_by_the_ai_on_every_chat_path(client):
    srv, c, sent = client
    before = len(c.get("/api/graph").json()["nodes"])
    f = _give(c)
    assert f["name"] == "nozzle.pdf" and f["pages"] == 2 and f["scanned"] is False and f["chars"] > 300
    assert len(c.get("/api/graph").json()["nodes"]) == before          # not added to the library
    for path in ("/api/general/stream", "/api/chat/stream", "/api/chat"):
        sent.clear()
        r = c.post(path, json={"question": "What mobility do they measure?", "files": [f["id"]]})
        assert r.status_code == 200, (path, r.text)
        instruction, context = sent[-1]
        assert "ATTACHED FILE: nozzle.pdf, 2 pages" in context, path
        assert "cross-field mobility of 0.37 m2/Vs" in context and "[[page 2]]" in context and "41.5 eV" in context, path
        # the file sits just before the question, and the AI is told what it is
        assert context.index("ATTACHED FILE") < context.rindex("QUESTION:"), path
        assert "The user attached 1 file to this conversation" in instruction and "not in their library" in instruction, path
    # a follow-up question in the same chat still has it; a question without it does not
    sent.clear()
    assert c.post("/api/general/stream", json={"question": "And on page 2?", "files": [f["id"]],
                                               "history": [{"role": "user", "content": "What mobility?"}, {"role": "assistant", "content": "0.37."}]}).status_code == 200
    assert "zebra-striped probe" in sent[-1][1]
    sent.clear()
    assert c.post("/api/general/stream", json={"question": "Something else"}).status_code == 200
    assert "ATTACHED FILE" not in sent[-1][1] and "attached 1 file" not in sent[-1][0]


def test_a_long_pdf_is_cut_to_what_a_paper_chat_sends_and_says_so(client):
    srv, c, sent = client
    f = _give(c, _pdf([[f"Line {p}-{i} of a very long report with many words in it to fill the page." for i in range(40)] for p in range(60)]))
    cap = srv.budget.get("paper_full_chars")
    assert c.post("/api/general/stream", json={"question": "Summarise", "files": [f["id"]]}).status_code == 200
    context = sent[-1][1]
    assert f"(the first {cap:,} of " in context and "left out for length" in context
    assert "Line 0-0 of" in context and "Line 59-39 of" not in context


def test_a_file_no_longer_held_and_other_refusals_are_said(client):
    srv, c, sent = client
    f = _give(c)
    assert c.delete(f"/api/chat/file/{f['id']}").json() == {"ok": True}
    r = c.post("/api/general/stream", json={"question": "What mobility?", "files": [f["id"]]})
    assert r.status_code == 410 and "attach it again" in r.json()["detail"]
    ids = [_give(c)["id"] for _ in range(4)]
    r = c.post("/api/chat/stream", json={"question": "Compare them", "files": ids})
    assert r.status_code == 400 and "at most 3 files" in r.json()["detail"]
    r = c.post("/api/chat/file", files={"file": ("x.pdf", b"just some text, not a pdf", "application/pdf")})
    assert r.status_code == 400 and "isn't a PDF" in r.json()["detail"]
    # a scan with no text layer is said to be one, to you (the chip) and to the AI
    blank = _give(c, _pdf([[], []]), "scan.pdf")
    assert blank["scanned"] is True
    sent.clear()
    assert c.post("/api/general/stream", json={"question": "What is this?", "files": [blank["id"]]}).status_code == 200
    assert "No text could be read from this PDF" in sent[-1][1]


def test_uploaded_chat_pdf_also_sends_visual_page_images(client):
    srv, c, sent = client
    slides_pdf = _pdf([[f"Slide {i}: Hall thruster visual"] for i in range(1, 13)])
    f = _give(c, slides_pdf, "my_slides.pdf")
    assert f["pages"] == 12
    # General question about the uploaded slides PDF sends rendered page images alongside the text layer
    r = c.post("/api/general/stream", json={"question": "Review my slides", "files": [f["id"]]})
    assert r.status_code == 200, r.text
    assert "saw 10 images" in r.text  # MAX_IMAGES = 10 sampled across the 12 slides
    assert "ATTACHED FILE VISUALS, SHOWN AS IMAGES" in sent[-1][1]
    # Asking about specific slides renders those exact slide pages
    sent.clear()
    r2 = c.post("/api/chat/stream", json={"question": "Check slide 3 and slide 7", "files": [f["id"]]})
    assert r2.status_code == 200, r2.text
    assert "saw 2 images" in r2.text
    assert "p. 3 of “my_slides.pdf”" in sent[-1][1] and "p. 7 of “my_slides.pdf”" in sent[-1][1]


def _pptx_with_figures_and_notes() -> bytes:
    from PIL import Image
    from pptx import Presentation
    from pptx.util import Inches

    def _png(color):
        b = io.BytesIO()
        Image.new("RGB", (240, 160), color).save(b, format="PNG")
        b.seek(0)
        return b

    prs = Presentation()
    logo_bytes = _png((10, 20, 30)).getvalue()
    for i, (title, note, fig_color) in enumerate([
        ("Hall Thruster Overview", "Mention the 20 kHz breathing mode in our talk.", (31, 111, 191)),
        ("Ionization Zone", "Highlight electron temperature peaking at 28 eV.", (192, 57, 43)),
        ("Plume Divergence", "Discuss cathode coupling and efficiency.", None),
        ("Summary", "Wrap up with next steps.", (40, 140, 80)),
    ], start=1):
        sl = prs.slides.add_slide(prs.slide_layouts[5])
        sl.shapes.title.text = title
        # Repeating logo on all 4 slides (should be filtered out as a template logo!)
        sl.shapes.add_picture(io.BytesIO(logo_bytes), Inches(0.2), Inches(0.2), width=Inches(0.8))
        if fig_color is not None:
            sl.shapes.add_picture(_png(fig_color), Inches(1.5), Inches(1.5), width=Inches(4.0))
        sl.notes_slide.notes_text_frame.text = note
    out = io.BytesIO()
    prs.save(out)
    return out.getvalue()


def test_uploaded_pptx_reads_slides_speaker_notes_and_figures(client):
    srv, c, sent = client
    raw = _pptx_with_figures_and_notes()
    r = c.post("/api/chat/file", files={"file": ("seminar.pptx", raw, "application/vnd.openxmlformats-officedocument.presentationml.presentation")})
    assert r.status_code == 200, r.text
    f = r.json()
    assert f["kind"] == "pptx" and f["pages"] == 4 and f["figures"] == 3 and f["scanned"] is False
    # General question gets all 3 real figures (repeating 4-slide logo filtered out) + full text & speaker notes
    sent.clear()
    r1 = c.post("/api/general/stream", json={"question": "Review my slides and speaker notes", "files": [f["id"]]})
    assert r1.status_code == 200, r1.text
    assert "saw 3 images" in r1.text
    ctx = sent[-1][1]
    assert "ATTACHED PRESENTATION: seminar.pptx, 4 slides, 3 figures" in ctx
    assert "Mention the 20 kHz breathing mode in our talk." in ctx
    assert "Highlight electron temperature peaking at 28 eV." in ctx
    assert "Figure on slide 1 of “seminar.pptx”" in ctx and "Figure on slide 2 of “seminar.pptx”" in ctx
    # Asking about slide 2 specifically sends only slide 2's figure
    sent.clear()
    r2 = c.post("/api/chat/stream", json={"question": "Look closely at slide 2", "files": [f["id"]]})
    assert r2.status_code == 200, r2.text
    assert "saw 1 image" in r2.text
    assert "Figure on slide 2 of “seminar.pptx”" in sent[-1][1]
