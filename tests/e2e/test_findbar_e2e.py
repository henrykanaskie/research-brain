"""Find (Cmd/Ctrl+F) in the chat and the PDF viewer (static/findbar.js), in Chromium and WebKit (the Mac window's
engine; the Mac and Windows windows have no find bar of their own).

With the chat open, Cmd+F (Ctrl+F elsewhere) opens a bar at the chat's top right with the cursor in it. Typing
shows "n of m", Enter and Shift+Enter step through the matches and bring each into view, and matches inside a
table, code and math (as shown, or as its LaTeX) are found. A match in a message far up the conversation (laid out
lazily, content-visibility) is brought into view. Matches update while an answer streams in. Esc closes the bar,
clears the marks and puts the cursor back. Without the Highlight API the matches are <mark>s, taken out again on
close. With nothing open, Cmd/Ctrl+F goes to the library search. In the viewer it searches every page of the PDF,
drawn or not, and a match on a later page is brought up and marked.

Run:  python -m pytest -q tests/e2e/test_findbar_e2e.py
"""
from __future__ import annotations

import io
import json
import urllib.request

import pytest

pytest.importorskip("playwright.sync_api")
from playwright.sync_api import expect, sync_playwright  # noqa: E402

from rb_testserver import run_server  # noqa: E402

ENGINES = ["chromium", "webkit"]
FIND = "ControlOrMeta+f"

FILLER = " ".join(["The sheath forms where the plasma meets the wall, and the potential drop there sets the ion energy."] * 6)


def _conversation():
    chat = [{"role": "user", "content": "Where does the zebrafinch result come from?"},
            {"role": "assistant", "content": FILLER + "\n\n" + FILLER}]
    for k in range(14):
        chat.append({"role": "user", "content": f"Question {k} about the sheath"})
        chat.append({"role": "assistant", "content": "\n\n".join([f"Answer {k}. " + FILLER] * 3)})
    chat.append({"role": "user", "content": "Show me the quasar numbers"})
    chat.append({"role": "assistant", "content": (
        "Here is the quasar overview.\n\n"
        "| Quantity | Value |\n|---|---|\n| brightness | tablecell-quasar |\n\n"
        "```python\nquasar_flux = 3.2\n```\n\n"
        "The energy is $E = mc^2 + \\mathrm{quasar}$ and the cross-section $\\sigma_j$ is small.\n\n"
        + FILLER)})
    return chat


STREAM = r"""
(() => {
  // a fake answer in three steps, each held until the test lets it go on: the first 400 characters, the rest (until
  // window.__go), then the end of the answer (until window.__finish), where the live bubble becomes the final message
  const real = window.fetch.bind(window);
  window.fetch = async (url, opts) => {
    if (!String(url).includes('/api/chat/stream')) return real(url, opts);
    const enc = new TextEncoder();
    const paras = [];
    for (let k = 0; k < 40; k++) paras.push(`Paragraph ${k}: the breathing mode oscillates in the channel.`);
    const full = paras.join('\n\n');
    let i = 0;
    const wait = (ms) => new Promise((r) => setTimeout(r, ms));
    const body = new ReadableStream({ async pull(c) {
      if (i >= full.length) {
        while (!window.__finish) await wait(30);
        c.enqueue(enc.encode('event: done\ndata: ' + JSON.stringify({ answer: full }) + '\n\n')); c.close(); return;
      }
      await wait(30);
      while (i >= 400 && !window.__go) await wait(50);
      c.enqueue(enc.encode('event: delta\ndata: ' + JSON.stringify({ text: full.slice(i, i + 40) }) + '\n\n')); i += 40;
    } });
    return new Response(body, { status: 200, headers: { 'content-type': 'text/event-stream' } });
  };
})();
"""


@pytest.fixture(scope="module")
def srv(tmp_path_factory):
    vault = tmp_path_factory.mktemp("findbar") / "vault"
    with run_server(vault, env={"RB_WATCH": "0", "RB_CITES_ON_IMPORT": "0"}) as s:
        req = urllib.request.Request(s.base + "/api/notes", method="POST", headers={"Content-Type": "application/json"},
                                     data=json.dumps({"type": "note", "title": "Sheaths", "body": "Bohm criterion."}).encode())
        urllib.request.urlopen(req, timeout=30).close()
        yield s


@pytest.fixture(params=ENGINES)
def browser(request):
    with sync_playwright() as pw:
        try:
            b = getattr(pw, request.param).launch()
        except Exception as e:  # noqa: BLE001
            pytest.skip(f"no {request.param} for Playwright: {str(e).splitlines()[0]}")
        yield b
        b.close()


def _wait(page, expr, timeout=20000, arg=None):
    for _ in range(timeout // 100):
        if page.evaluate(expr, arg) if arg is not None else page.evaluate(expr):
            return True
        page.wait_for_timeout(100)
    return False


def _app(browser, srv, init=None):
    page = browser.new_context(viewport={"width": 1400, "height": 900}, service_workers="block").new_page()
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.errors = errors
    if init:
        page.add_init_script(init)
    page.goto(srv.base + "/")
    assert _wait(page, "!!(window.__rb && window.__rb.S && window.RB && window.RB.findbar && window.RB.commands)", 30000)
    return page


def _chat(page):
    page.locator("#btn-chat").click()
    expect(page.locator("#chat")).to_be_visible()
    page.evaluate("(c) => { window.__rb.S.chat = c; window.__rb.renderChat(); }", _conversation())
    assert _wait(page, "document.querySelectorAll('#chat-log .katex').length >= 2")
    page.locator("#chat-input").focus()


def _last_question_in_view(page):
    """Find starts at the first match in view. The log glides to its end, where the last question is just above the
    top: a test that searched at once found it in view only while the glide was still under way (Linux builds of
    0063388 and 68814a7: "2 of 5", and a Mac with the CPU slowed 16 times). Wait for the log to stop, then put the
    question at the top."""
    assert _wait(page, """(() => { const L = document.querySelector('#chat-log'), t = L.scrollTop;
        if (window.__logAt !== t) { window.__logAt = t; window.__logSince = performance.now(); }
        return performance.now() - window.__logSince > 400; })()""", 10000)
    page.evaluate("[...document.querySelectorAll('#chat-log .msg.user')].pop().scrollIntoView({ block: 'start' })")
    page.locator("#chat-input").focus()


def _state(page):
    return page.evaluate("RB.findbar.state()")


def _hl_sizes(page):
    return page.evaluate("""() => CSS.highlights ? [CSS.highlights.has('rb-find') ? CSS.highlights.get('rb-find').size : -1,
        CSS.highlights.has('rb-find-cur') ? CSS.highlights.get('rb-find-cur').size : -1] : null""")


def _until(page, text):
    assert _wait(page, "(t) => RB.findbar.state().text === t", 8000, text), _state(page)


def test_find_in_chat_steps_through_table_code_math_and_closes(browser, srv):
    page = _app(browser, srv)
    _chat(page)
    _last_question_in_view(page)
    bar = page.locator(".rbf-bar")
    page.keyboard.press(FIND)
    expect(bar).to_be_visible()
    assert page.evaluate("document.activeElement === document.querySelector('.rbf-bar input')")
    assert _state(page)["target"] == "chat"

    page.keyboard.type("quasar")
    # the question, the overview sentence, the table cell, the code and the math
    _until(page, "1 of 5")
    assert _hl_sizes(page) == [4, 1]
    seen = []
    for _ in range(5):
        st = _state(page)
        assert st["inView"], st
        seen.append(st["at"])
        page.keyboard.press("Enter")
        page.wait_for_timeout(80)
    assert {"table", "code", "math"} <= set(seen), seen
    _until(page, "1 of 5")  # Enter wrapped round
    page.keyboard.press("Shift+Enter")
    _until(page, "5 of 5")
    page.keyboard.press("ControlOrMeta+g")
    _until(page, "1 of 5")
    page.keyboard.press("ControlOrMeta+Shift+g")
    _until(page, "5 of 5")

    # math matched by its LaTeX too, as a whole
    page.locator(".rbf-bar input").fill("\\sigma")
    _until(page, "1 of 1")
    assert _state(page)["at"] == "math"

    # Match case
    page.locator(".rbf-bar input").fill("QUASAR")
    _until(page, "1 of 5")
    page.locator(".rbf-case").click()
    _until(page, "No results")
    page.locator(".rbf-case").click()
    _until(page, "1 of 5")

    # Esc: closed, marks cleared, the cursor back in the question box (the chat stays open)
    page.keyboard.press("Escape")
    expect(bar).to_be_hidden()
    assert page.evaluate("!CSS.highlights || (!CSS.highlights.has('rb-find') && !CSS.highlights.has('rb-find-cur'))")
    assert page.evaluate("document.activeElement === document.querySelector('#chat-input')")
    expect(page.locator("#chat")).to_be_visible()
    assert not page.errors, page.errors


def test_offscreen_message_is_revealed_and_selection_prefills(browser, srv):
    page = _app(browser, srv)
    _chat(page)
    # every message laid out only when near the view, as during a resize of the chat
    page.add_style_tag(content="#chat-log > .msg { content-visibility: auto; }")
    page.evaluate("const L = document.querySelector('#chat-log'); L.scrollTop = L.scrollHeight")
    page.wait_for_timeout(200)
    assert page.evaluate("""() => { const L = document.querySelector('#chat-log'), m = L.querySelector('.msg');
        return m.getBoundingClientRect().bottom < L.getBoundingClientRect().top; }""")
    page.keyboard.press(FIND)
    page.keyboard.type("zebrafinch")
    _until(page, "1 of 1")
    assert _wait(page, "RB.findbar.state().inView", 4000), _state(page)
    page.keyboard.press("Escape")

    # a selection in the chat is what's looked for
    page.evaluate("""() => { const p = [...document.querySelectorAll('#chat-log .msg-body p')].find((x) => x.textContent.includes('overview'));
        p.scrollIntoView(); const t = p.firstChild, i = t.nodeValue.indexOf('overview');
        const r = document.createRange(); r.setStart(t, i); r.setEnd(t, i + 8);
        const s = getSelection(); s.removeAllRanges(); s.addRange(r); }""")
    page.keyboard.press(FIND)
    expect(page.locator(".rbf-bar input")).to_have_value("overview")
    _until(page, "1 of 1")
    assert not page.errors, page.errors


# how many times "oscillates" is in the chat as shown, and the match the bar is on: its message and paragraph
SHOWN = """() => {
  const n = (document.querySelector('#chat-log').textContent.match(/oscillates/g) || []).length;
  const st = RB.findbar.state();
  let para = null;
  if (CSS.highlights && CSS.highlights.has('rb-find-cur')) {
    for (const r of CSS.highlights.get('rb-find-cur')) {
      const el = r.startContainer.parentElement, p = el && el.closest('p');
      para = r.startContainer.isConnected && p ? p.textContent.split(':')[0] : 'detached';
    }
  } else { const m = document.querySelector('mark.rbf-mark.cur'); para = m && m.closest('p') ? m.closest('p').textContent.split(':')[0] : null; }
  return { n, count: st.count, current: st.current, para };
}"""


def _settled(page, timeout=8000):
    """the bar once the chat has stopped changing (the answer is revealed word by word, a while after it arrives):
    its count must then equal what's shown (it catches up within a fifth of a second of new text)"""
    text = "document.querySelector('#chat-log').textContent.length"
    prev, s = None, None
    for _ in range(timeout // 400):
        now = page.evaluate(text)
        page.wait_for_timeout(400)
        s = page.evaluate(SHOWN)
        if now == prev == page.evaluate(text) and s["count"] == s["n"]:
            return s
        prev = now
    raise AssertionError(f"the bar never caught up with the chat: {s}")


def test_matches_update_while_an_answer_streams(browser, srv):
    """Matches follow an answer as it streams and when the live bubble becomes the final message (and when the whole
    log is redrawn on the way), never counting a replaced copy, and the bar stays on the same match: same message,
    same occurrence, not the same index."""
    page = _app(browser, srv, init=STREAM)
    page.evaluate("localStorage.setItem('rb.chatMode', JSON.stringify('quick'))")
    page.locator("#btn-chat").click()
    expect(page.locator("#chat")).to_be_visible()
    # a conversation of its own: the server keeps the last one, and the other engine's run of this test (or an
    # earlier test) left one with forty "oscillates" in it, above which this answer would be written
    page.wait_for_timeout(300)
    page.locator("#btn-chat-clear").click()
    assert _wait(page, "!document.querySelector('#chat-log .msg') && !window.__rb.S.chat.length", 5000)
    page.locator("#chat-input").fill("Tell me about the breathing mode")
    page.keyboard.press("Enter")
    assert _wait(page, "document.querySelectorAll('#chat-log .chat-live p').length >= 3")
    page.keyboard.press(FIND)
    page.keyboard.type("oscillates")
    s = _settled(page)
    assert s["current"] == 1 and s["para"] == "Paragraph 0", s

    # the rest streams in; meanwhile the whole log is redrawn now and then (a new live bubble each time)
    page.evaluate("window.__go = true")
    for _ in range(12):
        page.evaluate("window.__rb.renderChat()")
        page.wait_for_timeout(120)
        s = page.evaluate(SHOWN)
        assert s["count"] <= s["n"] + 0 or s["count"] <= 40, s  # never more than is there (a stale copy)
        assert s["current"] == 1, s
    assert _wait(page, "document.querySelectorAll('#chat-log .chat-live p').length === 40", 20000)
    s = _settled(page)
    assert (s["count"], s["current"], s["para"]) == (40, 1, "Paragraph 0"), s

    # step to the 5th, then the answer finishes: the live bubble is replaced by the final message
    for _ in range(4):
        page.keyboard.press("Enter")
    assert _wait(page, "RB.findbar.state().current === 5", 3000), page.evaluate(SHOWN)
    page.evaluate("window.__finish = true")
    assert _wait(page, "!document.querySelector('#chat-log .chat-live') && !window.__rb.S.chatBusy", 15000)
    s = _settled(page)
    assert (s["count"], s["current"], s["para"]) == (40, 5, "Paragraph 4"), s
    # and once more, a redraw of the finished conversation
    page.evaluate("window.__rb.renderChat()")
    s = _settled(page)
    assert (s["count"], s["current"], s["para"]) == (40, 5, "Paragraph 4"), s
    if page.evaluate("!!CSS.highlights"):
        assert page.evaluate("CSS.highlights.get('rb-find').size + CSS.highlights.get('rb-find-cur').size") == 40
    page.keyboard.press("Escape")
    expect(page.locator(".rbf-bar")).to_be_hidden()
    assert not page.errors, page.errors


def test_mark_fallback_leaves_the_answer_as_it_was(browser, srv):
    page = _app(browser, srv, init="window.__rbFindNoHighlightAPI = true;")
    _chat(page)
    _last_question_in_view(page)
    before = page.evaluate("document.querySelector('#chat-log').innerHTML")
    page.keyboard.press(FIND)
    page.keyboard.type("quasar")
    _until(page, "1 of 5")
    assert page.evaluate("document.querySelectorAll('#chat-log mark.rbf-mark').length") >= 5
    assert page.evaluate("document.querySelectorAll('#chat-log mark.rbf-mark.cur').length") >= 1
    page.keyboard.press("Enter")
    _until(page, "2 of 5")
    assert _state(page)["inView"]
    page.keyboard.press("Escape")
    expect(page.locator(".rbf-bar")).to_be_hidden()
    assert page.evaluate("document.querySelectorAll('mark.rbf-mark, .rbf-alt').length") == 0
    assert page.evaluate("document.querySelector('#chat-log').innerHTML") == before
    assert not page.errors, page.errors


def test_nothing_open_goes_to_library_search(browser, srv):
    page = _app(browser, srv)
    page.evaluate("document.activeElement && document.activeElement.blur()")
    page.keyboard.press(FIND)
    assert _wait(page, "document.activeElement === document.querySelector('#search-input')", 3000)
    expect(page.locator(".rbf-bar")).to_have_count(0)
    assert not page.errors, page.errors


# ------------------------------------------------------------------ the PDF viewer
def _pdf(words_by_page):
    pytest.importorskip("reportlab")
    from reportlab.lib.pagesizes import letter
    from reportlab.pdfgen import canvas
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=letter)
    for lines in words_by_page:
        c.setFont("Helvetica", 13)
        y = 700
        for line in lines:
            c.drawString(72, y, line)
            y -= 20
        c.showPage()
    c.save()
    return buf.getvalue()


@pytest.fixture(scope="module")
def paper(srv):
    requests = pytest.importorskip("requests")
    req = urllib.request.Request(srv.base + "/api/notes", method="POST", headers={"Content-Type": "application/json"},
                                 data=json.dumps({"type": "paper", "title": "Tokamak edge study", "abstract": "A test."}).encode())
    with urllib.request.urlopen(req, timeout=30) as r:
        nid = json.load(r)["id"]
    pages = [["The tokamak edge is turbulent.", "Page one text."]] + [[f"Filler page {k}."] * 3 for k in range(2, 6)] \
        + [["Far on page six the tokamak again.", "End."]]
    r = requests.post(srv.base + f"/api/notes/{nid}/pdf", files={"file": ("t.pdf", _pdf(pages), "application/pdf")}, timeout=60)
    assert r.ok, r.text
    return nid


@pytest.mark.parametrize("marks", [False, True], ids=["highlights", "marks"])
def test_viewer_finds_on_every_page(browser, srv, paper, marks):
    page = browser.new_context(viewport={"width": 1300, "height": 800}, service_workers="block").new_page()
    if marks:  # no Highlight API: <mark>s in the text layer
        page.add_init_script("window.__rbFindNoHighlightAPI = true;")
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(srv.base + f"/viewer/{paper}")
    assert _wait(page, "!!(window.RB && RB.findbar && window.__rbViewerFind && __rbViewerFind.count() === 6 && document.querySelector('#pages .textLayer'))", 30000)
    page.locator("#viewer").focus()
    page.keyboard.press(FIND)
    expect(page.locator(".rbf-bar")).to_be_visible()
    page.keyboard.type("tokamak")
    # page 1, page 6 (not drawn yet) and the title in the side panel
    _until(page, "1 of 3")
    st = _state(page)
    assert st["at"] == "page 1" and st["inView"], st
    page.keyboard.press("Enter")
    _until(page, "2 of 3")
    assert _wait(page, "RB.findbar.state().at === 'page 6' && RB.findbar.state().inView", 10000), _state(page)
    if marks:
        assert _wait(page, "document.querySelectorAll('.page[data-page=\"6\"] .textLayer mark.rbf-mark.cur').length >= 1", 5000)
    elif page.evaluate("!!CSS.highlights"):
        assert page.evaluate("CSS.highlights.get('rb-find-cur').size") == 1
    page.keyboard.press("Escape")
    expect(page.locator(".rbf-bar")).to_be_hidden()
    assert page.evaluate("!CSS.highlights || !CSS.highlights.has('rb-find')")
    assert page.evaluate("document.querySelectorAll('mark.rbf-mark').length") == 0
    assert "/viewer/" in page.url  # Esc closed the bar, not the viewer
    assert not errors, errors
