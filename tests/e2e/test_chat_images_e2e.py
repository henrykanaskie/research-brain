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
    expect(page.locator(".toast", has_text="Only images")).to_be_visible()
    expect(page.locator(".cmp-images")).to_be_hidden()
