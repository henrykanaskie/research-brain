"""Images in the chat, like Claude: paste one into the question (a screenshot), it shows as a thumbnail with a ×,
goes along with the question and shows small in your message; the (fake) agent answers from it. A big image is
made smaller before it's sent.

Run:  python -m pytest -q tests/e2e/test_chat_images_e2e.py
"""
from __future__ import annotations

import json
import urllib.request

import pytest

pytest.importorskip("playwright.sync_api")
from playwright.sync_api import expect  # noqa: E402

# make an image on a canvas and paste it into the question as a real paste event with a file
PASTE = """async ([w, h, n]) => {
  const c = document.createElement('canvas'); c.width = w; c.height = h;
  const g = c.getContext('2d'); g.fillStyle = '#c33'; g.fillRect(0, 0, w, h); g.fillStyle = '#36c'; g.fillRect(0, 0, w / 2, h / 2);
  const blob = await new Promise((r) => c.toBlob(r, 'image/png'));
  const dt = new DataTransfer();
  for (let i = 0; i < n; i++) dt.items.add(new File([blob], 'image.png', { type: 'image/png' }));
  const ta = document.querySelector('#chat-input');
  ta.focus();
  ta.dispatchEvent(new ClipboardEvent('paste', { clipboardData: dt, bubbles: true, cancelable: true }));
}"""


def _open_chat(ctx, server):
    req = urllib.request.Request(server["base"] + "/api/notes", method="POST", headers={"Content-Type": "application/json"},
                                 data=json.dumps({"type": "note", "title": "Hall thrusters", "body": "Breathing mode."}).encode())
    urllib.request.urlopen(req, timeout=30).close()
    page = ctx.new_page()
    page.goto(server["base"] + "/")
    page.wait_for_function("window.__rb && window.__rb.S && window.__rbChatImages")
    page.evaluate("localStorage.setItem('rb.chatMode', JSON.stringify('quick'))")
    page.locator("#btn-chat").click()
    expect(page.locator("#chat")).to_be_visible()
    return page


def test_paste_an_image_and_ask_about_it(ctx, server):
    page = _open_chat(ctx, server)
    expect(page.locator("#btn-chat-image")).to_be_visible()  # the paperclip
    sent = []
    page.on("request", lambda r: sent.append(r.post_data_json) if r.url.endswith("/api/chat/stream") else None)
    page.evaluate(PASTE, [3000, 2000, 2])
    tray = page.locator(".cmp-images .cmp-img:not(.pending) img")
    expect(tray).to_have_count(2)
    # remove one with its ×
    page.locator(".cmp-images .cmp-img-x").first.click()
    expect(tray).to_have_count(1)
    page.locator("#chat-input").fill("What does this plot show?")
    page.keyboard.press("Enter")
    log = page.locator("#chat-log")
    expect(log.locator(".msg.user .msg-images img")).to_have_count(1)
    expect(log.locator(".msg.assistant").last).to_contain_text("saw 1 image", timeout=20_000)
    expect(page.locator(".cmp-images")).to_be_hidden()  # the tray is empty again
    body = sent[-1]
    assert len(body["images"]) == 1
    im = body["images"][0]
    assert im["media_type"] == "image/jpeg" and "thumb" not in im  # made smaller (3000 px wide), no transparency
    dims = page.evaluate("""(d) => new Promise((r) => { const i = new Image(); i.onload = () => r([i.naturalWidth, i.naturalHeight]); i.src = 'data:image/jpeg;base64,' + d; })""", im["data"])
    assert max(dims) == 1568
    # the saved conversation keeps only how many images there were
    page.wait_for_function("() => !window.__rb.S.chatBusy")


def test_text_paste_still_pastes_text_and_non_images_are_refused(ctx, server):
    page = _open_chat(ctx, server)
    page.evaluate("""() => { const dt = new DataTransfer(); dt.setData('text/plain', 'hello there');
      const ta = document.querySelector('#chat-input'); ta.focus();
      const ev = new ClipboardEvent('paste', { clipboardData: dt, bubbles: true, cancelable: true }); ta.dispatchEvent(ev);
      window.__prevented = ev.defaultPrevented; }""")
    assert page.evaluate("window.__prevented") is False
    expect(page.locator(".cmp-images")).to_be_hidden()
    page.locator("#chat-image-file").set_input_files({"name": "notes.txt", "mimeType": "text/plain", "buffer": b"hi"})
    expect(page.locator(".toast", has_text="Images (PNG, JPEG, GIF or WebP) and PDFs can go with a question.")).to_be_visible()
    expect(page.locator(".cmp-images")).to_be_hidden()


def _pdf() -> bytes:
    import io
    from reportlab.pdfgen import canvas
    buf = io.BytesIO()
    c = canvas.Canvas(buf)
    c.drawString(60, 780, "Anomalous transport in a magnetic nozzle")
    for i in range(12):
        c.drawString(60, 750 - 18 * i, f"We measure a cross-field mobility of 0.37 m2/Vs at 300 gauss, line {i}.")
    c.showPage()
    c.save()
    return buf.getvalue()


# the conversation's last two messages are this question and its finished answer (the saved conversation is shared
# by this file's tests, so a count of messages says nothing)
ANSWERED = """(q) => { const c = window.__rb.S.chat, a = c[c.length - 1], u = c[c.length - 2];
  return !window.__rb.S.chatBusy && !!a && !!u && u.role === 'user' && u.content === q && a.role === 'assistant' && !a.pending && !!a.content; }"""


def test_a_pdf_goes_with_a_chat_and_stays_for_the_next_question(ctx, server):
    """The owner, 2026-12-15: "i also need to be able to upload a pdf to a chat, not just images". The paperclip
    takes a PDF: a chip with its name and page count, sent with the question and with the one after it, shown on
    your message, never added to the library; its x takes it off. And 2026-12-17: "when i send a pdf, it stays in
    the chat box when it should disappear with the message when it's sent": sent, the chip is on the message and
    the box is empty; the x on the message's chip takes the PDF off."""
    page = _open_chat(ctx, server)
    notes = len(json.loads(urllib.request.urlopen(server["base"] + "/api/graph", timeout=30).read())["nodes"])
    sent = []
    page.on("request", lambda r: sent.append(r.post_data_json) if r.url.endswith("/api/chat/stream") else None)
    assert "application/pdf" in page.locator("#chat-image-file").get_attribute("accept")
    page.locator("#chat-image-file").set_input_files({"name": "nozzle.pdf", "mimeType": "application/pdf", "buffer": _pdf()})
    chip = page.locator(".cmp-images .cmp-doc:not(.pending)")
    expect(chip).to_have_count(1)
    expect(chip.locator(".cmp-doc-name")).to_have_text("nozzle.pdf")
    expect(chip.locator(".cmp-doc-meta")).to_have_text("PDF, 1 page")
    page.locator("#chat-input").fill("What mobility do they measure?")
    page.keyboard.press("Enter")
    log = page.locator("#chat-log")
    sent_chip = log.locator(".msg.user .msg-file")
    expect(sent_chip).to_have_count(1)
    expect(sent_chip.locator(".msg-file-name")).to_have_text("nozzle.pdf")
    # it left the question box with the message
    expect(page.locator(".cmp-images")).to_be_hidden()
    expect(page.locator(".cmp-images .cmp-doc")).to_have_count(0)
    expect(log.locator(".msg.assistant").last).to_contain_text("fake Claude", timeout=20_000)
    fid = sent[-1]["files"]
    assert len(fid) == 1 and "images" not in sent[-1]
    # the next question carries the same file, and the box stays empty; the chip is on the first message only
    page.locator("#chat-input").fill("And at what field?")
    page.keyboard.press("Enter")
    page.wait_for_function(ANSWERED, arg="And at what field?")
    assert sent[-1]["files"] == fid
    expect(page.locator(".cmp-images")).to_be_hidden()
    expect(sent_chip).to_have_count(1)
    # taken off (the x on the message's chip): the next question goes without it, and the chip has no x any more
    sent_chip.locator(".msg-file-x").click()
    expect(sent_chip.locator(".msg-file-x")).to_have_count(0)
    expect(sent_chip.locator(".msg-file-name")).to_have_text("nozzle.pdf")
    page.locator("#chat-input").fill("What about the breathing mode?")
    page.keyboard.press("Enter")
    page.wait_for_function(ANSWERED, arg="What about the breathing mode?")
    assert "files" not in sent[-1]
    assert len(json.loads(urllib.request.urlopen(server["base"] + "/api/graph", timeout=30).read())["nodes"]) == notes
