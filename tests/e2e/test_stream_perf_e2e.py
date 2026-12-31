"""Streaming a long answer stays smooth (static/app.js paintLiveMD): finished blocks of the answer are rendered once
(their equations typeset once), only the block being written is redrawn, and the chat log isn't measured after
every repaint. Before, every frame re-rendered the whole answer (each equation typeset again), compared every
paragraph's HTML and forced a layout of the whole log: on a long answer that was 2 to 3 frames per paint in
Chromium and about every other frame dropped in WebKit (the Mac window's engine).

Structural checks (typesetting count, forced measurements) catch a regression on any machine; the frame budget is
generous for CI runners.

Run:  python -m pytest -q tests/e2e/test_stream_perf_e2e.py
"""
from __future__ import annotations

import json
import os
import urllib.request
import warnings

import pytest

pytest.importorskip("playwright.sync_api")
from playwright.sync_api import sync_playwright  # noqa: E402

from rb_testserver import run_server  # noqa: E402

pytestmark = pytest.mark.timing  # measures speed: runs alone, after the parallel tests (scripts/run_tests.py)

SECTION = r"""## Part {k}

The **breathing mode** oscillates at $10$ to $30$ kHz, set by the neutral density $n_n$ and the ion density $n_i$, with a rate $v_n / L$ for the neutrals and $\beta n_i$ for ionization. The amplitude depends on the field, the flow and the circuit, and it can exceed $100\%$ of the mean current in some regimes.

- The ionization front moves upstream at about $v_n$.
- Anomalous transport sets the response, with $\nu \approx \omega_{ce}/16$.

$$f \approx \frac{\sqrt{v_i v_n}}{2\pi L}$$

| Parameter | Value |
|---|---|
| Voltage | 300 V |

```python
print({k} * 2)
```

"""
ANSWER = "".join(SECTION.replace("{k}", str(k)) for k in range(1, 7))
EQUATIONS = ANSWER.count("$") // 2  # inline pairs plus display ($$ counts twice, close enough as a bound)

FAKE = r"""
(() => {
  const real = window.fetch.bind(window);
  window.fetch = async (url, opts) => {
    if (!String(url).includes('/api/chat/stream')) return real(url, opts);
    const enc = new TextEncoder(), full = %s;
    let i = 0, seed = 3;
    const rnd = () => { seed = (seed * 16807) %% 2147483647; return seed / 2147483647; };
    const body = new ReadableStream({ async pull(c) {
      if (i === 0) window.__firstAt = performance.now();
      if (i >= full.length) { window.__doneAt = performance.now(); c.enqueue(enc.encode('event: done\ndata: ' + JSON.stringify({ answer: full }) + '\n\n')); c.close(); return; }
      await new Promise((r) => setTimeout(r, 12 + rnd() * 20));
      const n = 12 + Math.floor(rnd() * 30);
      c.enqueue(enc.encode('event: delta\ndata: ' + JSON.stringify({ text: full.slice(i, i + n) }) + '\n\n')); i += n;
    } });
    return new Response(body, { status: 200, headers: { 'content-type': 'text/event-stream' } });
  };
})();
""" % json.dumps(ANSWER)

PROBE = """() => {
  window.__f = []; window.__ft = []; let last = performance.now();
  const tick = (now) => { window.__f.push(now - last); window.__ft.push(now); last = now; if (!window.__stop) requestAnimationFrame(tick); };
  requestAnimationFrame(tick);
  // typesetting: every equation the page renders while the answer streams
  window.__tex = 0;
  const k = window.katex, r = k.renderToString.bind(k);
  k.renderToString = (...a) => { window.__tex++; return r(...a); };
  // measuring the log in the same task right after nodes were added to or removed from it (a forced layout of the
  // log): adding or removing marks the log changed until the task's microtasks run
  window.__forced = 0; let dirty = false;
  const log = document.querySelector('#chat-log');
  const mark = (n) => { if (!dirty && n && n.isConnected && log.contains(n)) { dirty = true; queueMicrotask(() => { dirty = false; }); } };
  for (const name of ['append', 'prepend', 'replaceChildren', 'remove', 'replaceWith', 'before', 'after']) {
    const orig = Element.prototype[name];
    Element.prototype[name] = function (...a) { const p = this.parentNode; const r = orig.apply(this, a); mark(name === 'remove' || name === 'replaceWith' || name === 'before' || name === 'after' ? p : this); return r; };
  }
  for (const name of ['appendChild', 'insertBefore', 'removeChild', 'replaceChild']) {
    const orig = Node.prototype[name];
    Node.prototype[name] = function (...a) { const r = orig.apply(this, a); mark(this); return r; };
  }
  const g = Element.prototype.getBoundingClientRect;
  Element.prototype.getBoundingClientRect = function () { if (dirty && log.contains(this)) window.__forced++; return g.call(this); };
}"""


# The two things a frame of the stream is judged by, measured in the same run, on this computer and in this browser,
# once the answer is finished:
# - a frame that changes a few words at the end of the answer (a word added to its last paragraph, 60 frames): the
#   95th percentile, in ms. What drawing costs here whatever the app does (GitHub's Linux machines draw WebKit in
#   software: 43 to 116 ms a frame from one build to the next with the same app);
# - redoing the whole answer: the finished answer drawn again from its Markdown in a live answer's place (paintLiveMD
#   with nothing kept) and laid out, three times, the shortest, in ms. The old way did that on every frame.
REDO = """async (md) => { const frame = () => new Promise((r) => requestAnimationFrame(r)), work = [], base = [];
  const host = [...document.querySelectorAll('#chat-log .msg.assistant .msg-body')].pop();
  const last = [...host.querySelectorAll('p')].pop() || host, word = document.createTextNode('');
  last.append(word); await frame(); let t = performance.now();
  for (let n = 0; n < 60; n++) { word.data += ' word'; await frame(); const now = performance.now(); base.push(now - t); t = now; }
  word.remove();
  for (let n = 0; n < 3; n++) { await frame(); await new Promise((r) => setTimeout(r, 150)); await frame();
    const el = document.createElement('div'); el.className = 'msg-body md chat-live'; host.after(el);
    const t0 = performance.now(); window.__rb.paintLiveMD(el, md); el.getBoundingClientRect();
    work.push(performance.now() - t0); await frame(); el.remove(); }
  base.sort((a, b) => a - b);
  return [base[Math.floor(base.length * 0.95)], Math.min(...work)]; }"""


@pytest.fixture(scope="module")
def srv(tmp_path_factory):
    vault = tmp_path_factory.mktemp("perf") / "vault"
    with run_server(vault, env={"RB_WATCH": "0", "RB_CITES_ON_IMPORT": "0"}) as s:
        req = urllib.request.Request(s.base + "/api/notes", method="POST", headers={"Content-Type": "application/json"},
                                     data=json.dumps({"type": "note", "title": "Hall thrusters", "body": "Breathing mode."}).encode())
        urllib.request.urlopen(req, timeout=30).close()
        yield s


@pytest.mark.parametrize("engine", ["chromium", "webkit"])
def test_a_long_answer_streams_without_redoing_the_whole_answer(srv, engine):
    with sync_playwright() as pw:
        try:
            b = getattr(pw, engine).launch()
        except Exception as e:  # noqa: BLE001
            pytest.skip(f"no {engine} for Playwright: {str(e).splitlines()[0]}")
        ctx = b.new_context(viewport={"width": 1300, "height": 900}, bypass_csp=True, service_workers="block")
        page = ctx.new_page()
        page.add_init_script(FAKE)
        page.goto(srv.base + "/")
        page.wait_for_function("window.__rb && window.__rb.S && window.katex")
        page.evaluate("localStorage.setItem('rb.chatMode', JSON.stringify('quick'))")
        page.locator("#btn-chat").click()
        page.evaluate(PROBE)
        page.locator("#chat-input").fill("Explain the breathing mode")
        page.keyboard.press("Enter")
        page.wait_for_function("() => window.__rb.S.chatBusy", timeout=30_000)  # (not at once after Enter)
        page.wait_for_function("() => !window.__rb.S.chatBusy", timeout=120000)
        page.evaluate("window.__stop = true")
        tex, forced = page.evaluate("window.__tex"), page.evaluate("window.__forced")
        f = sorted(page.evaluate("window.__f")[5:])
        # the frames while the answer was being written: from its first words to its last (not the final drawing
        # of the finished answer, which is done once, and not the frames before the first words)
        ft, first, done = page.evaluate("[window.__f.map((d, i) => [window.__ft[i], d]), window.__firstAt, window.__doneAt]")
        live = sorted(d for t, d in ft if first < t - d and t <= done)
        base, redo = page.evaluate(REDO, ANSWER)
        b.close()
    # each equation is typeset about once while it streams (its block re-renders only while being written), plus
    # the final drawing; redrawing the whole answer on every paint typeset each of them hundreds of times
    assert tex < EQUATIONS * 12, f"{tex} typesetting calls for {EQUATIONS} equations"
    # the log isn't measured right after every repaint (that forced a layout of the whole log per frame)
    assert forced < 60, f"{forced} measurements of the log right after it changed"
    # the frames: under a generous budget; or, on a computer where every frame is slow, the frames while the answer
    # was written cost no more than a frame that changes a few words costs there plus half of redoing the whole answer
    # once (the old way paid all of it on most of those frames). A limit in ms alone measured the computer: 43 to 116 ms
    # for WebKit on GitHub's Linux machines from one build to the next with the same app. There, 58 frames in all, so the
    # 95th percentile is the third longest: one hiccup of the machine (607 ms) or the final drawing, not the stream;
    # the 90th percentile of the frames while it was written is what the old way made slow (shown with Chromium slowed
    # 4 to 16 times on a Mac: redrawing every block on every frame fails, the app as it is passes).
    p95 = f[int(len(f) * 0.95)]
    p90 = live[int(len(live) * 0.9)] if live else float("inf")
    said = (f"{len(f)} frames, median {f[len(f) // 2]:.0f} ms, 90th percentile {f[int(len(f) * 0.9)]:.0f}, 95th {p95:.0f}, "
            f"longest {f[-1]:.0f}; while it was written {len(live)} frames, median "
            f"{live[len(live) // 2] if live else 0:.0f}, 90th percentile {p90:.0f}, longest {live[-1] if live else 0:.0f}; "
            f"a frame of a few words here {base:.0f} ms (95th percentile), the whole answer redone once {redo:.0f} ms")
    if os.environ.get("CI"):   # (kept in the build's log also when it passes: what the limit is judged by)
        warnings.warn(f"streaming, {engine}: {said}", stacklevel=1)
    assert len(live) >= 10, said
    assert p95 < (60 if engine == "chromium" else 90) or p90 < base + redo / 2, f"95th percentile frame {p95:.0f} ms: {said}"


CHART_JSON = '{"kind": "bar", "x": "k", "y": "v", "data": [{"k": "a", "v": 1}, {"k": "b", "v": 2}]}'
CASES = [
    ANSWER,
    # lists: loose items, continuation paragraphs, a fence inside an item (with a blank line in the code)
    "Intro\n\n1. one\n2. two\n\n   more about two\n\n3. three\n\nAfter the list.",
    "- a\n- b\n\n- c (loose)\n\n* other marker\n\nEnd.",
    "1. step\n\n   ```bash\n   ls\n\n   pwd\n   ```\n\n2. next\n\n    indented code\n\n    more indented code\n\nDone.",
    # fences: blank lines inside, tildes, a longer fence holding a shorter one, a stray fence line inside a chart
    # block (only a line holding the same fence alone closes it), trailing spaces on the close, an unclosed fence
    "```js\nconst x = 1;\n\nconst y = 2;\n```\n\n~~~\na\n\nb\n~~~\n\nEnd.",
    "````md\n```python\nx = 1\n\n```\n````\n\nAfter.",
    "Before\n\n```chart\n" + CHART_JSON + "\n```json\n\n```\n\n```diagram\n{\"nodes\": [{\"id\": \"a\"}], \"edges\": []}\n```\n\nAfter",
    "```chart\n" + CHART_JSON + "\n```   \n\ntext ```not a fence``` here\n\n```a```\n\nstill code\n```\n\nEnd",
    "Text\n\n```python\nx = 1\n\ny = 2",
    "A chart:\n\n```chart\n```\n\nText after an empty fence\n\n```\nx\n```\n\nEnd",
    "```chart\n" + CHART_JSON + "\n```\n```chart\n" + CHART_JSON + "\n```\n\n```mermaid\nflowchart TD\n  A --> B\n```",
    # math: $$ across blank lines, an odd $$, \[ \] and \( \) across blank lines, $$ inside inline code
    "$$\na = b\n\nc = d\n$$\n\nText with $x$ and `code $y$`.\n\n> quote\n> more",
    "costs $$5 today\n\nmore text\n\n$$x^2$$ and after",
    "\\[\na\n\nb\n\\]\n\nthen \\(x\n\ny\\) done",
    "`$$` then $$\n\nx\n\n$$ end",
    # inline code across blank lines, a stray backtick, HTML blocks that run past blank lines
    "a `b\n\nc` d\n\ne",
    "one ` stray\n\ntwo $x$\n\nthree",
    "<!-- note\n\nstill comment -->\n\nText\n\n<pre>\nraw\n\nraw2\n</pre>\n\nEnd",
    # tables, headings, rules, setext, CRLF, reference links
    "| a | b |\n|---|---|\n| 1 | 2 |\n\n## Heading\n\nPara one\nline two\n\n---\n\nTitle\n=====\n\nLast",
    "Line one\r\n\r\nLine two with $y$\r\n\r\n```py\r\nx\r\n```\r\n",
    "See [the paper][p].\n\n[p]: https://example.org",
]


def _same(page, texts):
    """Each text rendered block by block and in one go: the indices of those that differ."""
    return page.evaluate("""(texts) => {
      // top-level nodes exactly (elements as their HTML, text trimmed): only the whitespace between blocks may differ
      const norm = (html) => { const d = document.createElement('div'); d.innerHTML = html;
        return [...d.childNodes].map((n) => (n.nodeType === 1 ? n.outerHTML : n.textContent.trim())).filter(Boolean).join('\\n'); };
      const bad = [];
      texts.forEach((s, i) => { if (norm(window.__rb.renderMD(s)) !== norm(window.__rb.renderAnswerMD(s))) bad.push(i); });
      return bad;
    }""", texts)


def test_an_answer_drawn_block_by_block_matches_the_whole_answer(srv):
    """The answer drawn block by block (paintLiveMD while it streams, renderAnswerMD when it's finished) is exactly
    the answer rendered in one go: the same figures, code and math, for the whole text and for every point it can
    stop at while being written (each line), on inputs that are easy to cut wrongly."""
    with sync_playwright() as pw:
        b = pw.chromium.launch()
        page = b.new_page()
        page.goto(srv.base + "/")
        page.wait_for_function("window.__rb && window.__rb.renderAnswerMD && window.katex")
        for src in CASES:
            lines = src.split("\n")
            prefixes = ["\n".join(lines[:n]) for n in range(1, len(lines) + 1)] if src is not ANSWER else [src]
            bad = _same(page, prefixes)
            assert not bad, f"differs at line {bad[0] + 1} of: {src[:80]!r}"
        b.close()


# ---------------------------------------------------------------------------------------------- resizing a long chat
RSEC = r"""## Part {k}

Inline $n_i$ and $v_n / L$, then a display equation:

$$f_{\mathrm{br}} \approx \frac{\sqrt{v_i v_n}}{2\pi L} + \sum_{j=1}^{N} \alpha_j \int_0^T E_j(t)\,dt$$

| Parameter | Typical value | Effect | Notes on measurement |
|---|---|---|---|
| Voltage | 300 V | weak | probe in the plume |
"""
RCHART = '```chart\n{"kind": "line", "title": "Amplitude", "x": "duty", "y": "amp", "data": [{"duty": 0, "amp": 4}, {"duty": 6, "amp": 3}, {"duty": 12, "amp": 2}]}\n```\n'


def _long_chat():
    hist = []
    for k in range(12):
        body = "\n".join(RSEC.replace("{k}", str(k * 3 + j)) for j in range(3)) + "\n" + RCHART
        hist += [{"role": "user", "content": f"Question {k}?"}, {"role": "assistant", "content": body}]
    return hist


RPROBE = """() => {
  window.__f = []; let last = performance.now(); window.__stop = false;
  // each frame: how long it took and when it ended, and when the edge was pressed and let go (to tell the steps of
  // the drag from the one frame at its start and the ones after its end)
  window.__ft = []; window.__press = null; window.__release = null;
  const tick = (now) => { window.__f.push(now - last); last = now; window.__ft.push(performance.now()); if (!window.__stop) requestAnimationFrame(tick); };
  requestAnimationFrame(tick);
  window.addEventListener('pointerdown', () => { if (window.__press === null) window.__press = performance.now(); }, true);
  window.addEventListener('pointerup', () => { window.__release = performance.now(); }, true);
  // the page's root restyled (a variable set on it): every element of the page was restyled each step
  window.__rootW = 0;
  new MutationObserver(() => { window.__rootW++; }).observe(document.documentElement, { attributes: true, attributeFilter: ['style'] });
  // charts working out where the pointer is (a layout each) for moves that aren't theirs
  window.__ctm = 0;
  const g = SVGGraphicsElement.prototype.getScreenCTM;
  SVGGraphicsElement.prototype.getScreenCTM = function () { window.__ctm++; return g.call(this); };
  // wide equations and tables measured again (fitWide: an equation's or a table's natural width)
  window.__sw = 0;
  const d = Object.getOwnPropertyDescriptor(Element.prototype, 'scrollWidth');
  const fitted = '#chat-log .katex-display .katex, #chat-log .md-table table';
  Object.defineProperty(Element.prototype, 'scrollWidth', { configurable: true, get() { if (this.matches(fitted)) window.__sw++; return d.get.call(this); } });
}"""


# The whole chat laid out at another width and drawn, twice (wider, and back): the shorter of the two, in ms, and
# never under two frames of a 60 Hz screen (a fast computer waits for the screen, not for the work).
WHOLE = """async () => { const chat = document.getElementById('chat'), took = [];
  const frame = () => new Promise((r) => requestAnimationFrame(r));
  for (const wider of [30, 0]) { await frame(); const t0 = performance.now();
    chat.style.width = wider ? (chat.getBoundingClientRect().width + wider) + 'px' : ''; chat.getBoundingClientRect();
    await frame(); await frame(); took.push(performance.now() - t0);
    await new Promise((r) => setTimeout(r, 700)); }
  return Math.max(34, Math.min(...took)); }"""


@pytest.mark.parametrize("engine", ["chromium", "webkit"])
def test_dragging_the_chat_wider_with_a_long_chat_stays_smooth(srv, engine):
    with sync_playwright() as pw:
        try:
            b = getattr(pw, engine).launch()
        except Exception as e:  # noqa: BLE001
            pytest.skip(f"no {engine} for Playwright: {str(e).splitlines()[0]}")
        page = b.new_context(viewport={"width": 1500, "height": 900}, bypass_csp=True, service_workers="block").new_page()
        page.goto(srv.base + "/")
        page.wait_for_function("window.__rb && window.__rb.S && window.katex")
        page.locator("#btn-chat").click()
        page.evaluate("(m) => { window.__rb.S.chat = m; window.__rb.renderChat(); }", _long_chat())
        page.wait_for_function("document.querySelectorAll('#chat-log .rb-chart svg').length >= 12", timeout=30000)
        page.wait_for_timeout(500)
        # a narrow chat is marked as one (it was a container query): the default 420 px is narrow
        assert page.evaluate("document.getElementById('chat').classList.contains('chat-narrow')")
        # what this computer and this browser need to lay the whole chat out at another width and draw it, with no
        # drag: the measure the drag's frames are held against (a build computer that draws WebKit in software
        # takes two to three times as long for everything, and a limit in milliseconds measured the computer)
        whole = page.evaluate(WHOLE)
        page.wait_for_timeout(700)
        # scrolled up to read: the paragraph you're reading stays where it is through the resize
        anchor = page.evaluate("""() => { const log = document.getElementById('chat-log');
          const el = log.querySelectorAll(':scope > .msg.assistant')[6].querySelector('.msg-body > p');
          el.scrollIntoView({ block: 'start' }); log.dispatchEvent(new WheelEvent('wheel', { deltaY: -1 }));
          el.id = 'rb-anchor-under-test'; return el.getBoundingClientRect().top - log.getBoundingClientRect().top; }""")
        page.wait_for_timeout(300)
        page.evaluate(RPROBE)
        rz = page.locator("#chat-resizer").bounding_box()
        x, y = rz["x"] + rz["width"] / 2, rz["y"] + rz["height"] / 2
        page.mouse.move(x, y)
        page.mouse.down()
        for dx in range(0, -360, -6):
            page.mouse.move(x + dx, y)
        page.mouse.up()
        page.wait_for_timeout(600)
        page.evaluate("window.__stop = true")
        root_w, ctm, sw = page.evaluate("[window.__rootW, window.__ctm, window.__sw]")
        ft, press, release = page.evaluate("[window.__ft, window.__press, window.__release]")
        after = page.evaluate("""() => { const log = document.getElementById('chat-log');
          return document.getElementById('rb-anchor-under-test').getBoundingClientRect().top - log.getBoundingClientRect().top; }""")
        wide = page.evaluate("[parseFloat(getComputedStyle(document.documentElement).getPropertyValue('--chat-w')), document.getElementById('chat').classList.contains('chat-narrow')]")
        b.close()
    # the root got the new width once, when the drag ended (not on every step: that restyled the whole page)
    assert root_w <= 2, f"the page's root was restyled {root_w} times during the drag"
    # no chart worked out the pointer's place for moves that weren't on it (a layout each, a dozen charts a move)
    assert ctm < 20, f"{ctm} getScreenCTM calls during the drag"
    # wide equations and tables aren't measured again on every step (each measurement laid the log out)
    assert sw < 60, f"{sw} scrollWidth reads during the drag"
    assert abs(after - anchor) < 4, f"what you were reading moved from {anchor:.0f} to {after:.0f} px"
    assert wide[0] >= 700 and wide[1] is False, wide  # dragged wider: no longer narrow
    # The frames, by when they ended: the first after the press (the messages off screen are set aside, once), the
    # steps of the drag, and the frames after the release (everything is laid out at the new width and the figures in
    # view are drawn again, once). The old check took the 95th percentile of all of them together: with the 15 to 30
    # frames a WebKit drag has, that is the third longest frame, so one of the frames at the start and the end, never
    # a step (on a Mac: steps of 33 ms, 136 ms at the start, 210 and 105 ms at the end, "95th percentile 111 ms").
    assert press is not None and release is not None and release > press, (press, release)
    took = [(ft[i], ft[i] - ft[i - 1]) for i in range(1, len(ft))]
    dragging = [d for t, d in took if press < t <= release]
    steps, once = sorted(dragging[1:]), dragging[:1] + [d for t, d in took if release < t <= release + 600]
    said = (f"steps {[round(x) for x in steps]}, at the start and the end {[round(x) for x in once]}, "
            f"the whole chat laid out once {whole:.0f} ms")
    if os.environ.get("CI"):   # (kept in the build's log also when it passes: the numbers the limits are judged by)
        warnings.warn(f"chat drag, {engine}: {said}", stacklevel=1)
    # a step of the drag: under the old limit, or at least cheaper than laying the whole chat out once
    if steps:
        p95 = steps[int(len(steps) * 0.95)]
        assert p95 < (60 if engine == "chromium" else 250) or p95 < whole, f"95th percentile step {p95:.0f} ms during the drag: {said}"
    # the frames at the start and the end do their work once: none costs more than laying the whole chat out three times
    assert once and max(once) < 3 * whole, f"a frame of {max(once):.0f} ms at the start or the end of the drag: {said}"


@pytest.mark.parametrize("engine", ["chromium", "webkit"])
def test_a_chart_that_is_gone_or_left_alone_listens_to_nothing(srv, engine):
    """A chart listened to the whole window for as long as the app ran: each time a chat was drawn again its old charts
    stayed in memory, and all of them answered every click. Now only while you press on it, for its zoom's drag."""
    with sync_playwright() as pw:
        try:
            b = getattr(pw, engine).launch()
        except Exception as e:  # noqa: BLE001
            pytest.skip(f"no {engine} for Playwright: {str(e).splitlines()[0]}")
        page = b.new_context(viewport={"width": 1500, "height": 900}, bypass_csp=True, service_workers="block").new_page()
        # every listener for the pointer that stands on the window, by what added it
        page.add_init_script("""(() => { const on = window.__on = new Map(), add = window.addEventListener, off = window.removeEventListener;
          const key = (t, o) => t + (o && (o === true || o.capture) ? '!' : '');
          window.addEventListener = function (t, f, o) { if (this === window && /^(mouse|pointer|touch)/.test(t)) { const s = on.get(key(t, o)) || new Set(); on.set(key(t, o), s.add(f)); } return add.call(this, t, f, o); };
          window.removeEventListener = function (t, f, o) { const s = this === window && on.get(key(t, o)); if (s) s.delete(f); return off.call(this, t, f, o); }; })()""")
        page.goto(srv.base + "/")
        page.wait_for_function("window.__rb && window.__rb.S && window.katex")
        page.locator("#btn-chat").click()
        page.wait_for_timeout(300)
        count = "[...window.__on.values()].reduce((n, s) => n + s.size, 0)"
        before = page.evaluate(count)
        for _ in range(2):
            page.evaluate("(m) => { window.__rb.S.chat = m; window.__rb.renderChat(); }", _long_chat()[:6])
            page.wait_for_function("document.querySelectorAll('#chat-log .rb-chart svg').length >= 3", timeout=30000)
            page.wait_for_timeout(500)
        assert page.evaluate(count) == before
        # while it is pressed it follows the pointer over the whole window, and lets go of it again
        page.evaluate("document.querySelector('#chat-log .rb-chart svg').scrollIntoView({ block: 'center' })")
        box = page.locator("#chat-log .rb-chart svg").first.bounding_box()
        page.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
        page.mouse.down()
        assert page.evaluate(count) > before
        page.mouse.up()
        page.wait_for_function(f"{count} === {before}")
        b.close()
