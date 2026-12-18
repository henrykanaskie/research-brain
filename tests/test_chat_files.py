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

    def guard(b, purpose, instruction, context, **kw):
        sent.append((instruction, context))
        return real(b, purpose, instruction, context, **kw)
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
    slides_pdf = _pdf([[f"Slide {i}: Hall thruster visual"] for i in range(1, 9)])
    f = _give(c, slides_pdf, "my_slides.pdf")
    assert f["pages"] == 8
    # General question about the uploaded slides PDF sends rendered page images alongside the text layer
    r = c.post("/api/general/stream", json={"question": "Review my slides", "files": [f["id"]]})
    assert r.status_code == 200, r.text
    assert "saw 6 images" in r.text  # MAX_IMAGES = 6 sampled across the 8 slides
    assert "ATTACHED PDF PAGES, SHOWN AS IMAGES" in sent[-1][1]
    # Asking about specific slides renders those exact slide pages
    sent.clear()
    r2 = c.post("/api/chat/stream", json={"question": "Check slide 3 and slide 7", "files": [f["id"]]})
    assert r2.status_code == 200, r2.text
    assert "saw 2 images" in r2.text
    assert "p. 3 of “my_slides.pdf”" in sent[-1][1] and "p. 7 of “my_slides.pdf”" in sent[-1][1]
