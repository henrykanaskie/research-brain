"""Reading an answer while it is written: scroll up and the log stays where you put it (no pull back to the
bottom, nor up onto your question), the paragraph you're reading doesn't move while more is written below it or
when the answer finishes, a held scrollbar drag counts as yours however long it lasts, and "Jump to latest" brings
you back to following the answer.

Run:  python -m pytest -q tests/e2e/test_chat_scroll_e2e.py
"""
from __future__ import annotations

import json
import urllib.request

import pytest

pytest.importorskip("playwright.sync_api")
from playwright.sync_api import expect  # noqa: E402

# a long answer streamed slowly, with math, so there is time to scroll while it is written
SLOW = r"""
(() => {
  const real = window.fetch.bind(window);
  window.fetch = async (url, opts) => {
    if (!String(url).includes('/api/chat/stream')) return real(url, opts);
    const enc = new TextEncoder();
    const paras = [];
    for (let k = 0; k < 50; k++) paras.push(`Paragraph ${k}: ` + 'the breathing mode oscillates '.repeat(9)
      + (k % 6 === 2 ? '\n\n$$\\int_0^1 x^2\\,dx = \\frac13$$' : ''));
    const full = paras.join('\n\n');
    let i = 0;
    const body = new ReadableStream({ async pull(c) {
      if (i >= full.length) { c.enqueue(enc.encode('event: done\ndata: ' + JSON.stringify({ answer: full }) + '\n\n')); c.close(); return; }
      await new Promise((r) => setTimeout(r, 25));
      c.enqueue(enc.encode('event: delta\ndata: ' + JSON.stringify({ text: full.slice(i, i + 30) }) + '\n\n')); i += 30;
    } });
    return new Response(body, { status: 200, headers: { 'content-type': 'text/event-stream' } });
  };
})();
"""

WATCH = """(label) => { const L = document.querySelector('#chat-log'), t0 = L.getBoundingClientRect().top;
  window.__pos = [];
  const find = () => [...L.querySelectorAll('.msg-body p')].find((p) => p.textContent.startsWith(label));
  const tick = () => { const p = find(); if (p) window.__pos.push(Math.round(p.getBoundingClientRect().top - t0));
    if (window.__watch) requestAnimationFrame(tick); };
  window.__watch = true; tick(); }"""


def _open(ctx, server):
    req = urllib.request.Request(server["base"] + "/api/notes", method="POST", headers={"Content-Type": "application/json"},
                                 data=json.dumps({"type": "note", "title": "Hall thrusters", "body": "Breathing mode."}).encode())
    urllib.request.urlopen(req, timeout=30).close()
    page = ctx.new_page()
    page.add_init_script(SLOW)
    page.goto(server["base"] + "/")
    page.wait_for_function("window.__rb && window.__rb.S")
    page.evaluate("localStorage.setItem('rb.chatMode', JSON.stringify('quick'))")
    page.locator("#btn-chat").click()
    expect(page.locator("#chat")).to_be_visible()
    page.locator("#chat-input").fill("Tell me about the breathing mode")
    page.keyboard.press("Enter")
    page.wait_for_function("document.querySelectorAll('#chat-log .chat-live p').length > 12", timeout=20000)
    return page


def _log_top(page):
    return page.evaluate("document.querySelector('#chat-log').scrollTop")


def test_scrolled_up_stays_put_while_it_writes_and_when_it_finishes(ctx, server):
    page = _open(ctx, server)
    box = page.locator("#chat-log").bounding_box()
    page.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
    for _ in range(3):
        page.mouse.wheel(0, -250)
        page.wait_for_timeout(50)
    page.wait_for_timeout(300)
    assert page.evaluate("window.__rb.chatFollowing()") is False
    expect(page.locator(".chat-jump")).to_be_visible()
    label = page.evaluate("""() => { const L = document.querySelector('#chat-log'), t = L.getBoundingClientRect().top;
      const p = [...L.querySelectorAll('.msg-body p')].find((x) => x.getBoundingClientRect().top > t + 40);
      return p.textContent.slice(0, 13); }""")
    page.evaluate(WATCH, label)
    page.wait_for_function("() => !window.__rb.S.chatBusy", timeout=60000)
    page.wait_for_timeout(1500)
    page.evaluate("window.__watch = false")
    pos = page.evaluate("window.__pos")
    assert len(pos) > 20 and max(pos) - min(pos) <= 1, f"the paragraph being read moved: {sorted(set(pos))}"
    # the jump button follows again, to the very end
    page.locator(".chat-jump").click()
    assert page.evaluate("window.__rb.chatFollowing()") is True
    # it glides there (a few frames), not a jump
    page.wait_for_function("(L => L.scrollHeight - L.scrollTop - L.clientHeight < 4)(document.querySelector('#chat-log'))", timeout=3000)
    expect(page.locator(".chat-jump")).to_be_hidden()


def test_a_slow_scrollbar_drag_up_is_not_undone(ctx, server):
    """Held past the old 0.8 s window, a drag up used to be pulled back down by the next line of the answer."""
    page = _open(ctx, server)
    log = page.locator("#chat-log")
    page.evaluate("document.querySelector('#chat-log').dispatchEvent(new PointerEvent('pointerdown', { bubbles: true }))")
    page.wait_for_timeout(1200)  # pressed, not yet moved
    for _ in range(6):  # the thumb dragged up, slowly (a drag moves scrollTop and sends no wheel event)
        page.evaluate("(L => { L.scrollTop = L.scrollTop - 60; })(document.querySelector('#chat-log'))")
        page.wait_for_timeout(120)
    page.evaluate("window.dispatchEvent(new PointerEvent('pointerup'))")
    before = _log_top(page)
    page.wait_for_timeout(800)  # more of the answer is written meanwhile
    assert page.evaluate("window.__rb.S.chatBusy")
    assert page.evaluate("window.__rb.chatFollowing()") is False
    assert abs(_log_top(page) - before) <= 1
    expect(log.locator(".chat-live")).to_be_attached()


# an answer with the markdown that changes shape while it's written (a table, a list, display math), sent in
# uneven bursts like a real agent
BURSTY = r"""
(() => {
  const real = window.fetch.bind(window);
  window.fetch = async (url, opts) => {
    if (!String(url).includes('/api/chat/stream')) return real(url, opts);
    const block = '## Breathing mode\n\nThe **breathing mode** is an ionization oscillation at $10$ to $30$ kHz.\n\n'
      + '$$f \\approx \\frac{\\sqrt{v_i v_n}}{2\\pi L}$$\n\n1. **Ionization front**: it moves upstream.\n2. **Mobility**: anomalous transport.\n\n'
      + '| Parameter | Value | Effect |\n|---|---|---|\n| Voltage | 300 V | weak |\n| Mass flow | 5 mg/s | strong |\n\n'
      + 'In practice the amplitude depends on the field topology and the external circuit.\n\n';
    const full = block.repeat(4);
    const enc = new TextEncoder();
    let i = 0, seed = 11;
    const rnd = () => { seed = (seed * 16807) % 2147483647; return seed / 2147483647; };
    const body = new ReadableStream({ async pull(c) {
      if (i >= full.length) { c.enqueue(enc.encode('event: done\ndata: ' + JSON.stringify({ answer: full }) + '\n\n')); c.close(); return; }
      await new Promise((r) => setTimeout(r, 15 + rnd() * 45));
      const n = 2 + Math.floor(rnd() * 14);
      c.enqueue(enc.encode('event: delta\ndata: ' + JSON.stringify({ text: full.slice(i, i + n) }) + '\n\n')); i += n;
    } });
    return new Response(body, { status: 200, headers: { 'content-type': 'text/event-stream' } });
  };
})();
"""


def test_following_the_answer_glides_and_never_jumps_back(ctx, server):
    """Following an answer: the log moves a few pixels a frame (each new line used to snap it up 20-60 px), never
    up, and the answer never gets shorter on the way (half-written tables and math used to show, then collapse),
    including when it finishes."""
    req = urllib.request.Request(server["base"] + "/api/notes", method="POST", headers={"Content-Type": "application/json"},
                                 data=json.dumps({"type": "note", "title": "Hall thrusters", "body": "Breathing mode."}).encode())
    urllib.request.urlopen(req, timeout=30).close()
    page = ctx.new_page()
    page.add_init_script(BURSTY)
    page.goto(server["base"] + "/")
    page.wait_for_function("window.__rb && window.__rb.S")
    page.evaluate("localStorage.setItem('rb.chatMode', JSON.stringify('quick'))")
    page.locator("#btn-chat").click()
    page.evaluate("""() => { const L = document.querySelector('#chat-log'); window.__f = [];
      const tick = () => { window.__f.push([L.scrollTop, L.scrollHeight]); if (!window.__stop) requestAnimationFrame(tick); };
      requestAnimationFrame(tick); }""")
    page.locator("#chat-input").fill("Explain the breathing mode")
    page.keyboard.press("Enter")
    page.wait_for_function("document.querySelectorAll('#chat-log .chat-live p').length > 0", timeout=20000)
    start = page.evaluate("window.__f.length")
    page.wait_for_function("() => !window.__rb.S.chatBusy", timeout=60000)
    page.wait_for_timeout(1000)
    page.evaluate("window.__stop = true")
    f = page.evaluate("window.__f")[start:]
    moves = [b[0] - a[0] for a, b in zip(f, f[1:])]
    shrinks = [(a[1], b[1]) for a, b in zip(f, f[1:]) if b[1] < a[1] - 1]
    assert sum(1 for m in moves if m > 0.5) > 50  # it did follow, a little at a time
    assert max(moves) <= 30, f"the log jumped {max(moves):.0f} px in one frame"
    assert min(moves) >= -0.5, "the log moved up while following"
    assert not shrinks, f"the answer got shorter while being written: {shrinks[:5]}"
    assert page.evaluate("window.__rb.chatFollowing()") is True
