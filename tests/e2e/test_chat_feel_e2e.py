"""An answer arrives calmly in the chat (static/app.js holdTail, heldMD, softNew, paintLiveMD; static/style.css):

- a [[link]] being written is never shown as its raw name first (a citation's long id ran across the line, then
  shrank into the paper's title);
- a table's row fills in cell by cell while it is written (held back whole, a table of long rows stood still for
  seconds, then grew by a row at once), and what has been drawn never goes away;
- a table wider than the chat is fitted while it is written, so it does not shrink when the answer finishes and
  nothing under it moves;
- the waiting line says "thinking" once the AI has the question and thinks (it said "reading your library" until
  the first word);
- in a finished answer the headings are larger than the text, and paragraphs and list items have air between them;
- from the first word to the finished answer nothing that has been drawn moves or changes size, the answer keeps its
  place in the log, and the log is not scrolled in jerks (measured between every two frames, narrow and wide);
- new words come in with a short fade that a repaint does not start over (softNew), nothing in the chat animates
  once the answer is there, and with reduced motion nothing fades or turns at all;
- an answer you stop keeps what was on screen, not a table's bare header line or half an equation as raw text.

Run:  python -m pytest -q tests/e2e/test_chat_feel_e2e.py
"""
from __future__ import annotations

import json
import urllib.request

import pytest

pytest.importorskip("playwright.sync_api")
from playwright.sync_api import expect, sync_playwright  # noqa: E402

from rb_testserver import run_server  # noqa: E402

ROW = "| {a} | Experiment on a 1.5 kW thruster with xenon at 5 mg/s, current sampled at 2 MHz, and a predator-prey model of the neutrals and ions | 12.1 to 21.8 kHz, rising with the discharge voltage from 200 V to 400 V | The model has no damping term and cannot say anything about the amplitude $A$ |"
ANSWER = "\n\n".join([
    "## Comparison",
    "The frequency was **17.4 kHz** at 300 V [[hall-thrusters]], close to the model [[hall-thrusters]] p. 2.",
    "| | Method | Frequency range | Limits |\n|---|---|---|---|\n" + "\n".join(ROW.format(a=a) for a in ("**Marin**", "**Tanaka**", "**Duarte**")),
    "After the table, a sentence that must not move once it is drawn, whatever happens above it later on.",
    "$$f = \\frac{\\sqrt{v_i v_n}}{2\\pi L}$$",
    "### Limits",
    "- The first point, with a citation [[hall-thrusters]].\n- The second point.",
    "A last paragraph, long enough to take a little while to write out in full, word after word.",
])

# the chat stream, from the page: an optional wait and "thinking" note, then the answer a few characters at a time
FAKE = r"""
(() => {
  const real = window.fetch.bind(window);
  window.fetch = async (url, opts) => {
    if (!String(url).includes('/api/chat/stream')) return real(url, opts);
    const enc = new TextEncoder(); const full = window.__answer; const o = window.__stream || {};
    const ev = (name, d) => enc.encode('event: ' + name + '\ndata: ' + JSON.stringify(d) + '\n\n');
    const wait = (ms) => new Promise((r) => setTimeout(r, ms));
    let i = 0, n = 0, started = false, ctl = null;
    const sig = opts && opts.signal;
    const body = new ReadableStream({ start(c) { ctl = c; }, async pull(c) {
      if (!started) { started = true;
        if (o.think) { await wait(o.before || 0); c.enqueue(ev('status', { phase: 'thinking' })); await wait(o.think); } }
      if (i >= full.length) { c.enqueue(ev('done', { answer: full, sources: o.sources || [] })); c.close(); return; }
      if (o.stall && i >= o.stall) await new Promise(() => {});  // the AI goes quiet here: only Stop ends it
      // o.sizes and o.gaps: uneven pieces with uneven pauses, as an agent sends them
      const k = o.sizes ? o.sizes[n % o.sizes.length] : (o.step || 9);
      await wait(o.gaps ? o.gaps[n % o.gaps.length] : (o.gap || 12)); n++;
      if (sig && sig.aborted) return;
      c.enqueue(ev('delta', { text: full.slice(i, i + k) })); i += k;
    } });
    if (sig) sig.addEventListener('abort', () => { try { ctl.error(new DOMException('Aborted', 'AbortError')); } catch (e) { /* closed already */ } });
    return new Response(body, { status: 200, headers: { 'content-type': 'text/event-stream' } });
  };
})();
"""

# every frame while the answer is written: raw link text on screen, the first table's rows and size, and where the
# sentence under the table sits in the answer
WATCH = r"""() => {
  const L = document.querySelector('#chat-log'); window.__w = { raw: [], rows: [], table: [], after: [], labels: [] };
  const W = window.__w;
  // the waiting line's words, at every change of the log (a busy machine can skip frames)
  const label = () => {
    const ms = L.querySelectorAll('.msg.assistant'); const m = ms[ms.length - 1];
    if (window.__rb.S.chatBusy) W.on = true;
    const lab = m && W.on ? ((m.querySelector('.working, .machine-head') || {}).textContent || '').replace(/\d+s$/, '').trim() : '';
    if (lab && W.labels[W.labels.length - 1] !== lab) W.labels.push(lab);
  };
  new MutationObserver(label).observe(L, { childList: true, subtree: true, characterData: true });
  const tick = () => {
    const ms = L.querySelectorAll('.msg.assistant'); const m = ms[ms.length - 1];
    if (window.__rb.S.chatBusy) W.on = true;  // (an earlier test's conversation may still be in the log)
    if (m && W.on) {
      const live = m.querySelector('.chat-live'); const b = live || m.querySelector('.msg-body');
      if (b) {
        const c = b.cloneNode(true);
        for (const x of c.querySelectorAll('.katex, pre, code')) x.remove();
        if (/\[\[|\]\]|\[$/.test(c.textContent.trim())) W.raw.push(c.textContent.slice(-60));
        const box = b.querySelector('.md-table'), t = box && box.querySelector('table');
        if (t) {
          const last = t.rows[t.rows.length - 1];
          W.rows.push([t.rows.length, [...last.cells].map((x) => x.textContent.trim().length), last.cells.length, t.rows[0].cells.length]);
          const p = [...b.children].find((x) => x.textContent.startsWith('After the table'));
          W.table.push([Math.round(box.getBoundingClientRect().height), t.style.fontSize, !!live, !!p]);
          if (p) W.after.push(Math.round(p.getBoundingClientRect().top - b.getBoundingClientRect().top));
        }
      }
    }
    if (!window.__stop) requestAnimationFrame(tick);
  };
  requestAnimationFrame(tick);
}"""


@pytest.fixture(scope="module")
def srv(tmp_path_factory):
    vault = tmp_path_factory.mktemp("feel") / "vault"
    with run_server(vault, env={"RB_WATCH": "0", "RB_CITES_ON_IMPORT": "0"}) as s:
        req = urllib.request.Request(s.base + "/api/notes", method="POST", headers={"Content-Type": "application/json"},
                                     data=json.dumps({"type": "note", "id": "hall-thrusters", "title": "Hall thrusters", "body": "Breathing mode."}).encode())
        urllib.request.urlopen(req, timeout=30).close()
        yield s


def _page(pw, srv, engine, stream=None, answer=ANSWER, width=1300, chat_w=None, reduce=False, hold_library=False):
    try:
        b = getattr(pw, engine).launch()
    except Exception as e:  # noqa: BLE001
        pytest.skip(f"no {engine} for Playwright: {str(e).splitlines()[0]}")
    ctx = b.new_context(viewport={"width": width, "height": 900}, bypass_csp=True, service_workers="block",
                        reduced_motion="reduce" if reduce else "no-preference")
    srv.sign_in(ctx)
    page = ctx.new_page()
    page.add_init_script(f"window.__answer = {json.dumps(answer)}; window.__stream = {json.dumps(stream or {})};" + FAKE)
    if hold_library:  # the library (/api/graph) is not in until the test calls __letLibrary()
        page.add_init_script("""(() => { const f = window.fetch; const gate = new Promise((r) => { window.__letLibrary = r; });
          window.fetch = (u, o) => (String(u).split('?')[0].endsWith('/api/graph') ? gate.then(() => f(u, o)) : f(u, o)); })()""")
    page.goto(srv.base + "/")
    page.wait_for_function("window.__rb && window.__rb.S && window.katex")
    if not hold_library:  # what an answer cites is known: a note's title, not its id
        page.wait_for_function("window.__rb.S.nodes.has('hall-thrusters')")
    page.evaluate("localStorage.setItem('rb.chatMode', JSON.stringify('quick'))")
    page.locator("#btn-chat").click()
    if chat_w:  # the chat at that width, as after dragging its edge
        page.evaluate("(w) => document.documentElement.style.setProperty('--chat-w', w + 'px')", chat_w)
        page.wait_for_timeout(300)
    return b, page


def _ask(page):
    page.locator("#chat-input").fill("Compare the papers")
    page.keyboard.press("Enter")
    page.wait_for_function("() => !window.__rb.S.chatBusy && window.__rb.S.chat.length > 1 && !window.__rb.S.chat[window.__rb.S.chat.length - 1].pending",
                           timeout=120000)


@pytest.mark.parametrize("engine", ["chromium", "webkit"])
def test_links_tables_and_what_is_under_them_arrive_without_a_jump(srv, engine):
    with sync_playwright() as pw:
        b, page = _page(pw, srv, engine)
        page.evaluate(WATCH)
        _ask(page)
        page.wait_for_timeout(600)  # the finished answer is drawn, fitted and settled
        page.evaluate("window.__stop = true")
        w = page.evaluate("window.__w")
        b.close()
    # a link's name is never on screen as text
    assert not w["raw"], f"raw link text shown while it was written: {w['raw'][:3]}"
    # the row being written fills in: its first cells have text while its last cell is still empty, and it always
    # has as many cells as the header
    rows = w["rows"]
    assert any(r[0] >= 2 and r[1][0] > 0 and r[1][-1] == 0 for r in rows), "no row was seen being filled in"
    assert all(r[2] == r[3] for r in rows), "a row with fewer cells than the header was drawn"
    # nothing drawn goes away: the number of rows never drops, nor does the text in a row's first cell
    counts = [r[0] for r in rows]
    assert all(b2 >= a for a, b2 in zip(counts, counts[1:])), counts
    assert max(counts) == 4
    # the table is wider than the chat: it is fitted while it is written, and from the moment the sentence under it
    # is drawn neither the table's height nor that sentence's place changes, also when the answer finishes
    done = [t for t in w["table"] if t[3]]
    assert done and any(t[2] for t in done) and any(not t[2] for t in done), "the sentence under the table was not seen live and finished"
    assert all(t[1] for t in done), f"the table was not fitted while it was written: {done[:3]}"
    heights = {t[0] for t in done}
    assert max(heights) - min(heights) <= 1, f"the table changed height after it was finished: {sorted(heights)}"
    assert max(w["after"]) - min(w["after"]) <= 1, f"the sentence under the table moved: {sorted(set(w['after']))}"


@pytest.mark.parametrize("engine", ["chromium", "webkit"])
def test_every_prefix_of_an_answer_hides_an_unfinished_link_and_keeps_its_rows(srv, engine):
    with sync_playwright() as pw:
        b, page = _page(pw, srv, engine)
        bad = page.evaluate(r"""() => {
          const full = window.__answer; const box = document.createElement('div'); document.body.append(box);
          const out = []; let prev = 0;
          for (let i = 1; i <= full.length; i++) {
            box.innerHTML = window.__rb.partialMD(full.slice(0, i));
            for (const x of box.querySelectorAll('.katex, pre, code')) x.remove();
            const t = box.textContent;
            if (/\[\[|\]\]/.test(t) || /\[$/.test(t.trim())) out.push(['raw link', i, t.slice(-40)]);
            const n = box.querySelectorAll('tr').length;
            if (n < prev) out.push(['row gone', i, prev, n]);
            prev = n;
            for (const r of box.querySelectorAll('tr')) if (r.cells.length !== 4) out.push(['cells', i, r.cells.length]);
          }
          // the whole answer, once it is all there, is what it always was
          box.innerHTML = window.__rb.partialMD(full);
          if (box.querySelectorAll('tr').length !== 4 || box.querySelectorAll('.cite').length !== 3) out.push(['whole', box.innerHTML.slice(0, 200)]);
          box.remove();
          return out.slice(0, 6);
        }""")
        b.close()
    assert not bad, bad


@pytest.mark.parametrize("engine", ["chromium", "webkit"])
def test_the_waiting_line_says_thinking_once_the_ai_thinks(srv, engine):
    with sync_playwright() as pw:
        b, page = _page(pw, srv, engine, stream={"before": 500, "think": 900}, answer="It is **17.4 kHz**.")
        page.evaluate(WATCH)
        _ask(page)
        page.evaluate("window.__stop = true")
        labels = page.evaluate("window.__w.labels")
        b.close()
    reading = next((i for i, x in enumerate(labels) if "is reading your library" in x), -1)
    thinking = next((i for i, x in enumerate(labels) if x.endswith("is thinking")), -1)
    writing = next((i for i, x in enumerate(labels) if "writing" in x), -1)
    assert 0 <= reading < thinking < writing, labels


@pytest.mark.parametrize("engine", ["chromium", "webkit"])
def test_a_finished_answer_has_a_type_scale_and_air(srv, engine):
    with sync_playwright() as pw:
        b, page = _page(pw, srv, engine, stream={"step": 400, "gap": 1}, width=1700)
        _ask(page)
        # the chat dragged wide: the text fills it. (It kept a 46em measure until 2026-12-15, when the owner said:
        # "when i widen the ai panel, the text doesn't fill it like it should, and the equations get all wonky":
        # paragraphs stopped on the left while equations were centred in the whole panel.)
        page.evaluate("() => { const c = document.querySelector('#chat'); c.style.width = '1100px'; c.style.maxWidth = 'none'; window.dispatchEvent(new Event('resize')); }")
        page.wait_for_timeout(400)
        m = page.evaluate("""() => { const b = [...document.querySelectorAll('#chat-log .msg.assistant .msg-body')].pop();
          const cs = (sel) => getComputedStyle(b.querySelector(sel)); const px = (v) => parseFloat(v);
          const p = b.querySelector('p');
          return { p: px(cs('p').fontSize), h2: px(cs('h2').fontSize), h3: px(cs('h3').fontSize), pGap: px(cs('p').marginBottom),
                   li: px(cs('li').marginTop), h2w: cs('h2').fontWeight, firstTop: px(getComputedStyle(b.firstElementChild).marginTop),
                   pw: p.getBoundingClientRect().width, bw: b.getBoundingClientRect().width, lh: px(cs('p').lineHeight) }; }""")
        b.close()
    assert m["h2"] > m["h3"] > m["p"] >= 15, m  # headings were 15 and 14 px beside 16 px text
    assert m["pGap"] >= 0.8 * m["p"] and m["li"] >= 4 and m["firstTop"] == 0, m
    # (headings are the display serif at weight 500 since 6f40151; they were the text face at 600)
    assert int(m["h2w"]) >= 500 and 1.5 * m["p"] <= m["lh"] <= 1.75 * m["p"], m
    assert m["bw"] > 900 and m["pw"] >= m["bw"] - 1, m  # a paragraph is as wide as the answer, which fills the chat


# ------------------------------------------------------------------------------------------ nothing drawn moves
# an answer with every kind of block, sent the way an agent sends it: uneven pieces with uneven pauses
LONG = ANSWER + "\n\n" + "\n\n".join([
    "A short script that estimates it:",
    "```python\nimport math\n\ndef breathing(v_i, v_n, L):\n    return math.sqrt(v_i * v_n) / (2 * math.pi * L)\n\nprint(breathing(15000, 300, 0.025))\n```",
    "1. One numbered point with inline math $v_i$.\n2. Another, with a citation [[hall-thrusters]].",
    "So the model gets the frequency right and says nothing reliable about the amplitude.",
])
BURSTS = {"sizes": [12, 40, 6, 90, 22, 9, 60, 4, 35, 18], "gaps": [60, 180, 40, 380, 90, 30, 250, 60, 140, 80], "before": 200, "think": 300,
          "sources": [{"id": "hall-thrusters", "title": "Hall thrusters", "score": 0.62}]}

# every frame from the question to the finished answer: where each block of the answer sits in it and how tall it
# is, where the answer sits in the log, how far the log is scrolled, and what is fading or otherwise animating
FRAMES = r"""() => {
  const L = document.querySelector('#chat-log'); const W = window.__w = { f: [] };
  const tick = () => {
    const ms = L.querySelectorAll('.msg.assistant'); const m = ms[ms.length - 1];
    if (window.__rb.S.chatBusy) W.on = true;
    if (m && W.on) {
      const live = m.querySelector('.chat-live'); const b = live || m.querySelector('.msg-body');
      const lt = L.getBoundingClientRect().top, mr = m.getBoundingClientRect();
      const row = { t: performance.now(), live: !!live, busy: !!window.__rb.S.chatBusy, st: Math.round(L.scrollTop), mtop: Math.round(mr.top - lt + L.scrollTop), mh: Math.round(mr.height),
        anims: L.getAnimations ? L.getAnimations({ subtree: true }).filter((a) => a.playState === 'running').length : 0 };
      if (b) {
        const bt = b.getBoundingClientRect().top;
        row.tops = [...b.children].map((x) => Math.round(x.getBoundingClientRect().top - bt));
        row.hs = [...b.children].map((x) => Math.round(x.getBoundingClientRect().height));
        row.table = [...b.children].map((x) => x.classList.contains('md-table'));
        const soft = [...b.querySelectorAll('.rb-new')];
        row.soft = soft.length;
        row.named = soft.filter((x) => getComputedStyle(x).animationName === 'rbNew').length;
        row.carried = soft.filter((x) => parseFloat(x.style.animationDelay) <= -30).length;
        row.len = b.textContent.length;
      }
      W.f.push(row);
    }
    if (!window.__stop) requestAnimationFrame(tick);
  };
  requestAnimationFrame(tick);
}"""


def _frames(page, settle=700):
    page.evaluate(FRAMES)
    _ask(page)
    page.wait_for_timeout(settle)  # the finished answer is drawn, fitted and settled
    page.evaluate("window.__stop = true")
    return page.evaluate("window.__w.f")


@pytest.mark.parametrize("width", [420, 900])
@pytest.mark.parametrize("engine", ["chromium", "webkit"])
def test_nothing_already_drawn_moves_while_an_answer_is_written(srv, engine, width):
    """From the first word to the finished answer, in a narrow and a wide chat: a block that has been drawn keeps
    its place and its size, the answer keeps its place in the log and never gets shorter, and the log is not
    scrolled under you. Measured between every two frames."""
    with sync_playwright() as pw:
        b, page = _page(pw, srv, engine, stream=BURSTS, answer=LONG, width=1500, chat_w=width)
        f = _frames(page)
        b.close()
    live = [r for r in f if r["live"]]
    assert len(live) >= 40 and not f[-1]["live"] and "tops" in f[-1], f"the answer was not seen being written and finished ({len(live)} frames)"
    assert max(len(r["tops"]) for r in live) >= 10, "not every block was seen while it was written"
    moved = []
    for a, c in zip(f, f[1:]):
        if "tops" not in a or "tops" not in c:
            continue
        # every block there was keeps its top (also the one being written, which only grows downwards); all but
        # the one being written keep their height. The same holds when the finished answer takes the live one's place.
        # (A table being written, with nothing under it yet, may lose a few px while a new cell's text takes width
        # from the other columns and their lines wrap again: the browser's own table layout.)
        n = min(len(a["tops"]), len(c["tops"]))
        for i in range(n):
            if abs(a["tops"][i] - c["tops"][i]) > 1:
                moved.append(("top", i, a["tops"][i], c["tops"][i], a["live"], c["live"]))
            last = a["live"] and i == len(a["tops"]) - 1
            if last and a["table"][i]:
                if c["hs"][i] < a["hs"][i] - 30:
                    moved.append(("table", i, a["hs"][i], c["hs"][i], a["live"], c["live"]))
            elif (abs(a["hs"][i] - c["hs"][i]) > 1) if not last else (c["hs"][i] < a["hs"][i] - 1):
                moved.append(("height", i, a["hs"][i], c["hs"][i], a["live"], c["live"]))
        assert len(c["tops"]) >= len(a["tops"]), "a block went away"
    assert not moved, f"blocks already drawn moved or changed size: {moved[:5]}"
    with_body = [r for r in f if "tops" in r]
    places = {r["mtop"] for r in with_body}
    assert max(places) - min(places) <= 1, f"the answer moved in the log: {sorted(places)}"
    assert all(c["mh"] >= a["mh"] - (30 if a["live"] and a["table"][-1:] == [True] else 1) for a, c in zip(with_body, with_body[1:])), "the answer got shorter"
    # your message glides to the top when you send it (before the first word); once the answer is being written
    # the log is not moved under you, and never back up. Counted from the first word: the answer's empty place is
    # there before it ("thinking"), and on a machine that stalls for half a second as the question is sent the
    # glide's one late step can land beside it. (That the glide is over by the first word when every frame is
    # slow is the next test.)
    written = [r for r in with_body if r.get("len", 0) > 0]
    steps = [c["st"] - a["st"] for a, c in zip(written, written[1:])]
    assert max(steps) <= 40 and min(steps) >= -1, f"the log was scrolled while the answer was written: {max(steps)} and {min(steps)} px in a frame"
    # the text comes a few words at a time: never more than a line or so in one frame (an equation or a citation
    # is shown whole), and it does not stand still for long while the AI is still sending
    adds = [c["len"] - a["len"] for a, c in zip(live, live[1:])]
    assert max(adds) <= 120, f"{max(adds)} characters appeared in one frame"
    assert sum(1 for x in adds if x > 0) >= 25, "the text came in a few big pieces"


# the log's place frame by frame after a question is sent, with each frame made to take `slow` ms, and how much of
# the new answer is written (-1 until it has a body)
GLIDE = r"""([slow, had]) => {
  const L = document.querySelector('#chat-log'); const W = window.__g = [];
  const tick = () => {
    const t = performance.now(); while (performance.now() - t < slow) {}
    const ms = L.querySelectorAll('.msg.assistant'); const m = ms.length > had ? ms[ms.length - 1] : null;
    const b = m && (m.querySelector('.chat-live') || m.querySelector('.msg-body'));
    W.push({ t: Math.round(performance.now()), st: Math.round(L.scrollTop), len: b ? b.textContent.length : -1 });
    if (!window.__stop) requestAnimationFrame(tick);
  };
  requestAnimationFrame(tick);
}"""


@pytest.mark.parametrize("engine", ["chromium", "webkit"])
def test_the_glide_to_your_message_is_over_before_the_first_word_on_a_slow_computer(srv, engine):
    """Sending a second question in a chat that already fills the view: the log glides until the question is at its
    top. On a computer that takes 120 ms to draw a frame (a busy Linux runner's WebKit takes that and more) the glide
    takes the same half second as anywhere, so it is over when the answer's first word is written (0.5 s after
    sending at the earliest here). Counted in frames it took 25 frames, 3 s there, and the first words were written
    into a log that was still moving (41 to 76 px in a frame on the build computer)."""
    with sync_playwright() as pw:
        b, page = _page(pw, srv, engine, stream=BURSTS, answer=LONG)
        _ask(page)
        page.wait_for_timeout(700)
        page.evaluate(GLIDE, [120, page.locator("#chat-log .msg.assistant").count()])
        _ask(page)
        page.evaluate("window.__stop = true")
        g = page.evaluate("window.__g")
        b.close()
    written = [i for i, r in enumerate(g) if r["len"] > 0]
    assert len(written) >= 8, f"the answer was not seen being written ({len(written)} frames)"
    first = written[0]
    assert g[first]["st"] - g[0]["st"] > 300, f"the log did not glide to the question: {g[0]['st']} to {g[first]['st']}"
    after = [c["st"] - a["st"] for a, c in zip(g[first - 1:], g[first:])]
    assert max(abs(x) for x in after) <= 1, (
        f"the log was still moving when the answer was being written: steps of {[x for x in after if x][:8]} px, "
        f"first word {g[first]['t'] - g[0]['t']} ms after sending; before it {[(r['t'] - g[0]['t'], r['st']) for r in g[:first]][:12]}")


@pytest.mark.parametrize("engine", ["chromium", "webkit"])
def test_new_words_come_in_softly_and_nothing_animates_afterwards(srv, engine):
    with sync_playwright() as pw:
        b, page = _page(pw, srv, engine, stream=BURSTS, answer=LONG)
        f = _frames(page, settle=1200)
        left = page.evaluate("document.querySelectorAll('#chat-log .rb-new').length")
        b.close()
    live = [r for r in f if r["live"]]
    # On a machine whose frames are slow the app shows new words plain (the next test): the fade is
    # asked for where the frames of this run were quick, nine in ten under 34 ms, which is where the app fades.
    took = sorted(c["t"] - a["t"] for a, c in zip(live, live[1:]))
    quick = took[int(len(took) * 0.9)] < 34
    if not quick:
        import warnings
        warnings.warn(f"new words fading in, {engine}: not asked for, this machine's frames are slow "
                      f"(median {took[len(took) // 2]:.0f} ms, 90th percentile {took[int(len(took) * 0.9)]:.0f})", stacklevel=1)
    assert not quick or max(r["soft"] for r in live) > 0, "no new text was marked to come in softly"
    assert all(r["named"] == r["soft"] for r in live), "new text without its fade"
    # a repaint does not start a fade over: stretches drawn again carry the time they have been on screen
    assert not quick or any(r["carried"] for r in live), "every fade started from the beginning on each repaint"
    # the fade is short: only the last few words are in it, never the whole answer
    assert max(r["soft"] for r in live) <= 120, max(r["soft"] for r in live)
    # the finished answer is plain, and nothing in the chat is animating once it is there
    assert left == 0 and f[-1]["soft"] == 0, "the finished answer kept fading text"
    assert f[-1]["anims"] == 0, f"{f[-1]['anims']} animations still running in the chat after the answer"


@pytest.mark.parametrize("engine", ["chromium", "webkit"])
def test_on_a_computer_that_draws_slowly_new_words_are_shown_plain(srv, engine):
    """Frames of 80 ms (twelve a second): after the first few of them nothing is wrapped to fade in any more, so a
    frame has only the text to draw; the answer still arrives a few words at a time and whole. On a fast computer
    the fade is there (the test above)."""
    with sync_playwright() as pw:
        b, page = _page(pw, srv, engine, stream=BURSTS, answer=LONG)
        page.evaluate("""() => { const tick = () => { const t = performance.now(); while (performance.now() - t < 80) {}
          if (!window.__stop) requestAnimationFrame(tick); }; requestAnimationFrame(tick); }""")
        f = _frames(page)
        text = page.evaluate("[...document.querySelectorAll('#chat-log .msg.assistant .msg-body')].pop().textContent.length")
        b.close()
    live = [r for r in f if r["live"] and "soft" in r]
    assert len(live) >= 12, len(live)
    assert max(r["soft"] for r in live[8:]) == 0, f"new text still wrapped to fade in with slow frames: {[r['soft'] for r in live[:40]]}"
    assert sum(1 for a, c in zip(live, live[1:]) if c["len"] > a["len"]) >= 8 and text > 900


@pytest.mark.parametrize("engine", ["chromium", "webkit"])
def test_with_reduced_motion_nothing_fades_or_turns(srv, engine):
    with sync_playwright() as pw:
        b, page = _page(pw, srv, engine, stream=BURSTS, answer=LONG, reduce=True)
        f = _frames(page)
        text = page.evaluate("[...document.querySelectorAll('#chat-log .msg.assistant .msg-body')].pop().textContent.length")
        b.close()
    live = [r for r in f if r["live"]]
    assert len(live) >= 40
    assert max(r["soft"] for r in live) == 0, "text was marked to fade in with reduced motion"
    assert max(r["anims"] for r in f) == 0, "something in the chat was animating with reduced motion"
    # the answer itself arrives the same way: a few words at a time, all of it there at the end
    assert sum(1 for a, c in zip(live, live[1:]) if c["len"] > a["len"]) >= 25 and text > 900


@pytest.mark.parametrize("engine", ["chromium", "webkit"])
def test_a_citation_written_before_the_library_is_in_gets_its_title_once_it_is(srv, engine):
    """A question asked quickly: its answer is being written while the library is still loading. A citation in it
    showed the note's id, as a note not made yet, for as long as the answer was written, and changed into the title
    only when the answer ended or was stopped. It gets its title as soon as the library is in."""
    answer = "The frequency was measured [[hall-thrusters]] and it follows from the length of the channel in the end."
    with sync_playwright() as pw:
        b, page = _page(pw, srv, engine, stream={"stall": answer.index("length"), "step": 5}, answer=answer, hold_library=True)
        page.locator("#chat-input").fill("Compare the papers")
        page.keyboard.press("Enter")
        live = page.locator("#chat-log .chat-live")
        expect(live).to_contain_text("it follows from the")
        expect(live.locator(".cite.unresolved")).to_have_count(1)
        assert not page.evaluate("window.__rb.S.nodes.size")
        page.evaluate("window.__letLibrary()")
        expect(live.locator(".cite[data-open=hall-thrusters]")).to_have_count(1)
        expect(live.locator(".cite.unresolved")).to_have_count(0)
        shown = " ".join(live.text_content().split())
        assert shown == "The frequency was measured Hall thrusters and it follows from the", shown
        page.keyboard.press("Escape")
        page.wait_for_function("() => !window.__rb.S.chatBusy")
        kept = page.locator("#chat-log .msg.assistant .msg-body").last.text_content()
        b.close()
        assert " ".join(kept.split()) == shown


@pytest.mark.parametrize("engine", ["chromium", "webkit"])
def test_a_stopped_answer_keeps_what_was_on_screen(srv, engine):
    """Stop while a table's header line, a link or an equation is half written: the answer kept is what was on
    screen (the live view holds those back), not the raw characters that had arrived."""
    cases = [
        ("The first sentence is whole.\n\n| Paper | Method | Frequency |\n|---|---|---|\n| a | b | c |", "| Method", "The first sentence is whole."),
        ("The frequency was measured [[hall-thrusters]] and it follows from $f = \\frac{v}{L}$ in the end.", "frac", "The frequency was measured Hall thrusters and it follows from"),
    ]
    with sync_playwright() as pw:
        for answer, at, want in cases:
            b, page = _page(pw, srv, engine, stream={"stall": answer.index(at) + len(at), "step": 5}, answer=answer)
            page.locator("#chat-input").fill("Compare the papers")
            page.keyboard.press("Enter")
            page.wait_for_function("(n) => { const l = document.querySelector('#chat-log .chat-live'); return l && l.textContent.trim().length >= n; }", arg=len(want) - 2)
            page.wait_for_timeout(500)  # everything that was sent has been shown
            shown = page.evaluate("document.querySelector('#chat-log .chat-live').textContent.trim()")
            page.keyboard.press("Escape")
            page.wait_for_function("() => !window.__rb.S.chatBusy")
            got = page.evaluate("""() => { const m = window.__rb.S.chat[window.__rb.S.chat.length - 1];
              const el = [...document.querySelectorAll('#chat-log .msg.assistant')].pop();
              return { stopped: !!m.stopped, content: m.content, text: el.querySelector('.msg-body').textContent.trim(), mark: !!el.querySelector('.msg-stopped') }; }""")
            b.close()
            assert got["stopped"] and got["mark"], got
            assert " ".join(got["text"].split()) == " ".join(shown.split()) == want, (got, shown)
            assert "|" not in got["content"] and "$" not in got["content"], got["content"]


@pytest.mark.parametrize("engine", ["chromium", "webkit"])
def test_the_csv_button_of_a_wide_table_is_in_view_however_far_it_is_scrolled(srv, engine):
    """The button was placed past the right edge of the table's box: with a table wider than the chat it could not
    be seen until the table was scrolled to its end."""
    with sync_playwright() as pw:
        b, page = _page(pw, srv, engine)
        _ask(page)
        page.wait_for_timeout(600)
        seen = page.evaluate("""() => { const box = [...document.querySelectorAll('#chat-log .msg.assistant .md-table')].pop();
          const k = box.querySelector('.tbl-csv'); const out = [];
          for (const x of [0, 300, 99999]) { box.scrollLeft = x; const a = box.getBoundingClientRect(), c = k.getBoundingClientRect();
            out.push([box.scrollWidth > box.clientWidth, c.left >= a.left - 1 && c.right <= a.right + 1 && c.top >= a.top && c.bottom <= a.bottom + 1 && c.width > 20]); }
          return out; }""")
        b.close()
    assert seen == [[True, True]] * 3, seen
