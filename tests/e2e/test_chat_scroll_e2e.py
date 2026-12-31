"""Reading an answer while it is written: scroll up and the log stays where you put it (no pull back to the
bottom, nor up onto your question), the paragraph you're reading doesn't move while more is written below it or
when the answer finishes, a held scrollbar drag counts as yours however long it lasts, and "Jump to latest" brings
you back to following the answer.

Run:  python -m pytest -q tests/e2e/test_chat_scroll_e2e.py
"""
from __future__ import annotations

import json
import os
import urllib.request

import pytest

pytest.importorskip("playwright.sync_api")
from playwright.sync_api import expect  # noqa: E402

# a long answer streamed slowly, with math, so there is time to scroll while it is written
# glides and following are checked against frame-time budgets: these run alone, after the parallel tests
# (scripts/run_tests.py), where a busy machine can't make an animation late
pytestmark = pytest.mark.timing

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


USER_TOP = """() => { const L = document.querySelector('#chat-log'); const u = [...L.querySelectorAll(':scope > .msg.user')].pop();
  return u.getBoundingClientRect().top - L.getBoundingClientRect().top - parseFloat(getComputedStyle(L).paddingTop); }"""


def _bursty_chat(ctx, server):
    req = urllib.request.Request(server["base"] + "/api/notes", method="POST", headers={"Content-Type": "application/json"},
                                 data=json.dumps({"type": "note", "title": "Hall thrusters", "body": "Breathing mode."}).encode())
    urllib.request.urlopen(req, timeout=30).close()
    page = ctx.new_page()
    page.add_init_script(BURSTY)
    page.goto(server["base"] + "/")
    page.wait_for_function("window.__rb && window.__rb.S")
    page.evaluate("localStorage.setItem('rb.chatMode', JSON.stringify('quick'))")
    page.locator("#btn-chat").click()
    return page


def test_sending_puts_your_message_at_the_top_and_the_answer_writes_below_it_still(ctx, server):
    """As in Claude: sending glides your message to the top of the chat, and the answer is then written below it
    with the view standing still (no following, no jumps, nothing getting shorter), also when it finishes. The
    answer runs past the bottom: Jump to latest shows, and from there it follows."""
    page = _bursty_chat(ctx, server)
    page.locator("#chat-input").fill("Explain the breathing mode")  # an earlier exchange, so there is history above
    page.keyboard.press("Enter")
    page.wait_for_function("() => window.__rb.S.chatBusy", timeout=30_000)  # (not at once after Enter)
    page.wait_for_function("() => !window.__rb.S.chatBusy", timeout=60000)
    page.evaluate("""() => { const L = document.querySelector('#chat-log'); window.__f = [];
      const tick = () => { window.__f.push([L.scrollTop, L.scrollHeight]); if (!window.__stop) requestAnimationFrame(tick); };
      requestAnimationFrame(tick); }""")
    page.locator("#chat-input").fill("And how does the magnetic field change it?")
    page.keyboard.press("Enter")
    # it glides there (a few frames), then your message sits at the top
    page.wait_for_function(f"Math.abs(({USER_TOP})()) < 0.6", timeout=3000)  # arrived: the glide has settled
    begin = page.evaluate("window.__f.length")
    glide = page.evaluate("window.__f")[:begin]
    assert len({round(x[0]) for x in glide}) > 3, "it jumped to your message instead of gliding there"
    assert page.evaluate("window.__rb.chatFollowing()") is False
    page.wait_for_function("() => !window.__rb.S.chatBusy", timeout=60000)
    page.wait_for_timeout(1200)  # the answer finishing, and its drawing settling
    f = page.evaluate("window.__f")[begin:]
    tops = {round(x[0]) for x in f}
    shrinks = [(a[1], b[1]) for a, b in zip(f, f[1:]) if b[1] < a[1] - 1]
    # still: a 1 px spread is sub-pixel rounding (Windows scales scroll positions to fractions), not movement
    assert max(tops) - min(tops) <= 1, f"the view moved while the answer was written: {sorted(tops)[:8]}"
    assert not shrinks, f"the answer got shorter while being written: {shrinks[:5]}"
    assert abs(page.evaluate(USER_TOP)) < 3  # your message is still at the top once it has finished
    # the answer ran past the bottom: Jump to latest, and from there it follows
    jump = page.locator(".chat-jump")
    expect(jump).to_be_visible()
    jump.click()
    page.wait_for_function("(L => L.scrollHeight - L.scrollTop - L.clientHeight < 4)(document.querySelector('#chat-log'))", timeout=3000)
    assert page.evaluate("window.__rb.chatFollowing()") is True
    page.evaluate("window.__stop = true")


def test_a_short_answer_still_leaves_your_message_at_the_top(ctx, server):
    """With a short answer there is room below it (the rest of the view), so your message can still reach the
    top; the room stays once the answer is finished, so nothing moves then either."""
    page = _bursty_chat(ctx, server)
    page.evaluate("""() => { const real = window.fetch; window.fetch = async (url, opts) => {
      if (!String(url).includes('/api/chat/stream')) return real(url, opts);
      const enc = new TextEncoder(), full = 'A short answer.';
      return new Response(new ReadableStream({ start(c) { c.enqueue(enc.encode('event: delta\\ndata: ' + JSON.stringify({ text: full }) + '\\n\\n'));
        c.enqueue(enc.encode('event: done\\ndata: ' + JSON.stringify({ answer: full }) + '\\n\\n')); c.close(); } }),
        { status: 200, headers: { 'content-type': 'text/event-stream' } }); }; }""")
    for q in ("First question", "Second question"):
        page.locator("#chat-input").fill(q)
        page.keyboard.press("Enter")
        page.wait_for_function("() => window.__rb.S.chatBusy", timeout=30_000)  # (not at once after Enter)
        page.wait_for_function("() => !window.__rb.S.chatBusy", timeout=20000)
    page.wait_for_timeout(2500)
    print("DBG", page.evaluate(f"""() => {{ const L = document.querySelector('#chat-log'); return [({USER_TOP})(), L.scrollTop, L.scrollHeight - L.clientHeight, [...L.children].map(c => c.className + ':' + c.getBoundingClientRect().height.toFixed(2) + ':' + (c.style.minHeight||''))]; }}"""))
    page.wait_for_function(f"Math.abs(({USER_TOP})()) < 0.6", timeout=3000)  # arrived: the glide has settled
    top = page.evaluate("document.querySelector('#chat-log').scrollTop")
    page.wait_for_timeout(600)
    assert abs(page.evaluate("document.querySelector('#chat-log').scrollTop") - top) < 1
    assert page.evaluate(USER_TOP) < 3
    expect(page.locator(".chat-jump")).to_be_hidden()  # nothing below to jump to


def test_enter_sends_at_once_in_a_long_conversation(ctx, server):
    """Enter puts your message on screen and the request on its way at once, however long the conversation:
    the messages already there are kept, not drawn and typeset again (that took up to a second)."""
    page = _bursty_chat(ctx, server)
    long = ("## Breathing mode\n\nIt oscillates at $10$ to $30$ kHz.\n\n$$f \\approx \\frac{\\sqrt{v_i v_n}}{2\\pi L}$$\n\n"
            "| A | B |\n|---|---|\n| 1 | 2 |\n\n") * 6
    msgs = []
    for k in range(40):
        msgs += [{"role": "user", "content": f"Question {k}?"}, {"role": "assistant", "content": long}]
    page.evaluate("(m) => { window.__rb.S.chat = m; window.__rb.renderChat(); }", msgs)
    page.wait_for_timeout(800)
    page.evaluate("""() => { window.__t = {}; const real = window.fetch;
      window.fetch = (url, opts) => { if (String(url).includes('/api/chat/stream') && !window.__t.req) window.__t.req = performance.now(); return real(url, opts); };
      window.addEventListener('keydown', (e) => { if (e.key === 'Enter' && !window.__t.down) window.__t.down = performance.now(); }, true);
      new MutationObserver(() => { if (window.__t.down && !window.__t.shown && [...document.querySelectorAll('#chat-log .msg.user .msg-body')].some((b) => b.textContent.includes('MEASURE')))
        window.__t.shown = performance.now(); }).observe(document.querySelector('#chat-log'), { childList: true, subtree: true }); }""")
    page.locator("#chat-input").fill("MEASURE this")
    page.keyboard.press("Enter")
    page.wait_for_function("window.__t.shown && window.__t.req", timeout=10000)
    t = page.evaluate("window.__t")
    # 8-12 ms on a Mac; GitHub's runners are several times slower and uneven (206 ms once). Drawing the 80 messages
    # again, the bug this guards against, took ~350 ms on a Mac (~1 s on a runner), so either limit still catches it.
    limit = 400 if os.environ.get("CI") else 100
    assert t["shown"] - t["down"] < limit, f"your message took {t['shown'] - t['down']:.0f} ms to show"
    assert t["req"] - t["down"] < limit, f"the request left after {t['req'] - t['down']:.0f} ms"
    # the earlier answers were kept, not drawn again
    assert page.evaluate("document.querySelectorAll('#chat-log > [data-mi]').length") == 82


def test_the_library_changing_never_makes_the_next_question_draw_the_conversation_again(ctx, server):
    """Why the test above failed now and then (154 ms on a Mac, 2026-12-17): the library came in after the chat was
    drawn (or a paper was added while you read), every message drawn so far counted as changed, and the next thing
    to draw them was your question: all 80 again before it showed. They are drawn again when the library changes,
    and sending keeps every one of them."""
    page = _bursty_chat(ctx, server)
    long = "## Breathing mode\n\nIt oscillates at $10$ to $30$ kHz.\n\n| A | B |\n|---|---|\n| 1 | 2 |\n\n"
    msgs = []
    for k in range(40):
        msgs += [{"role": "user", "content": f"Question {k}?"}, {"role": "assistant", "content": long}]
    page.wait_for_function("window.__rb.S.nodes.size > 0")
    page.evaluate("(m) => { window.__rb.S.chat = m; window.__rb.renderChat(); }", msgs)
    was = page.evaluate("window.__rb.S.nodes.size")
    req = urllib.request.Request(server["base"] + "/api/notes", method="POST", headers={"Content-Type": "application/json"},
                                 data=json.dumps({"type": "note", "title": "Added while reading", "body": "A new note."}).encode())
    urllib.request.urlopen(req, timeout=30).close()
    page.evaluate("window.__rb.refreshGraph()")
    page.wait_for_function("(n) => window.__rb.S.nodes.size > n", arg=was)
    page.evaluate("window.__drawn = [...document.querySelectorAll('#chat-log > [data-mi]')]")
    assert page.evaluate("window.__drawn.length") == 80
    page.locator("#chat-input").fill("One more question")
    page.keyboard.press("Enter")
    expect(page.locator("#chat-log .msg.user .msg-body", has_text="One more question")).to_be_visible()
    assert page.evaluate("window.__drawn.filter((e) => e.isConnected).length") == 80   # none of them drawn again


def test_a_streamed_table_or_equation_never_appears_then_vanishes(ctx, server):
    """The Windows "answer got shorter while being written" flake (v2.4.0, v2.5.0; reproduced 14 of 40 runs on a
    windows-latest runner at v2.5.0, 0 of 45 now): a half-written table was drawn as a one-row table, then dropped
    when the next piece arrived (45 px shorter). Every prefix of a streamed answer: what has been drawn (tables and
    their rows, display equations, list items) never goes away in the next prefix."""
    page = ctx.new_page()
    page.goto(server["base"] + "/")
    page.wait_for_function("window.__rb && window.__rb.partialMD && window.katex")
    bad = page.evaluate(r"""() => {
      const block = '## Breathing mode\n\nThe **breathing mode** is an ionization oscillation at $10$ to $30$ kHz.\n\n'
        + '$$f \\approx \\frac{\\sqrt{v_i v_n}}{2\\pi L}$$\n\n1. **Ionization front**: it moves upstream.\n2. **Mobility**: anomalous transport.\n\n'
        + '| Parameter | Value | Effect |\n|---|---|---|\n| Voltage | 300 V | weak |\n| Mass flow | 5 mg/s | strong |\n\n'
        + 'In practice the amplitude depends on the field topology and the external circuit.\n\n';
      const full = block.repeat(2);
      const box = document.createElement('div'); document.body.append(box);
      const count = () => [box.querySelectorAll('table').length, box.querySelectorAll('tr').length,
        box.querySelectorAll('.katex-display').length, box.querySelectorAll('li').length];
      let prev = [0, 0, 0, 0]; const out = [];
      for (let i = 1; i <= full.length; i++) {
        box.innerHTML = window.__rb.partialMD(full.slice(0, i));
        const c = count();
        if (c.some((v, k) => v < prev[k])) out.push([i, JSON.stringify(full.slice(Math.max(0, i - 30), i)), prev, c]);
        prev = c;
      }
      box.remove();
      return out.slice(0, 5);
    }""")
    page.close()
    assert not bad, f"drawn, then gone a moment later: {bad}"
