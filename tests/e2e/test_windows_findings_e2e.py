"""Findings from clicking through 2.6.0 in the real Windows window, fixed for every window:

- a save the window blocked (WebView2 after one blocked "Download multiple files" prompt) did nothing, silently:
  the page now says the file wasn't saved (static/blocks.js saveFile, GET /api/save-file/{token}/status);
- editing a figure changed the same figure in every other answer too (rb:block-repaired now carries the answer);
- charts drawn for a wide chat stayed scaled down (6 px labels) after the chat was made narrower, until a reload;
- the compaction divider pushed a 320 px chat sideways;
- the window narrowing into the phone layout closed the chat, and the Ask tab then opened at the end of the
  conversation instead of where you were reading.

Run:  python -m pytest -q tests/e2e/test_windows_findings_e2e.py
"""
from __future__ import annotations


import contextlib
import pytest

pytest.importorskip("playwright.sync_api")

from rb_shared import app_page, call, library_server, wait_until

ENGINES = ["chromium", "webkit"]
CHART = ('{"kind": "bar", "title": "Yield by method", "x": "method", "y": "yield", "data": [{"method": "Batch", "yield": 62},'
         ' {"method": "Flow", "yield": 81}, {"method": "Microwave", "yield": 74}, {"method": "Sonication", "yield": 58},'
         ' {"method": "Enzymatic", "yield": 69}, {"method": "Photochemical", "yield": 77}]}')
PARA = ("The flow method gave the highest yield of the six, and the batch method the lowest; the difference held across "
        "three repeats and both catalysts, so it isn't noise. ")


@pytest.fixture(scope="module")
def srv(tmp_path_factory):
    with library_server(tmp_path_factory) as s:
        call(s.base, "POST", "/api/notes", {"type": "note", "title": "Yields", "body": "Flow wins."})
        yield s


@contextlib.contextmanager
def _open(engine, srv, **size):
    with app_page(engine, srv.base, "window.__rb && window.__rb.S && window.RBBlocks && window.RBVisuals", 30_000, **{"width": 1500, **size}) as page:
        page.locator("#btn-chat").click()
        yield page


def _chat(page, msgs, charts):
    page.evaluate("(m) => { window.__rb.S.chat = m; window.__rb.renderChat(); }", msgs)
    assert _wait(page, f"document.querySelectorAll('#chat-log .md-visual-chart svg').length >= {charts}", 30000)
    page.wait_for_timeout(300)


def _wait(page, expr, timeout=15_000):
    return wait_until(page, expr, timeout)


@pytest.mark.parametrize("engine", ENGINES)
def test_a_save_the_window_blocked_is_reported(srv, engine):
    with _open(engine, srv) as page:
        # a save that works: the download starts and nothing is said
        with page.expect_download() as dl:
            page.evaluate("window.RBBlocks.saveFile('fine.svg', 'image/svg+xml', '<svg xmlns=\"http://www.w3.org/2000/svg\"/>')")
        assert dl.value.suggested_filename == "fine.svg"
        # the window blocks it (the link is clicked but no download starts): after a moment, the page says so
        page.evaluate("""() => { const c = HTMLAnchorElement.prototype.click;
          HTMLAnchorElement.prototype.click = function () { if (this.download && /save-file/.test(this.href)) return; return c.call(this); }; }""")
        page.evaluate("window.RBBlocks.saveFile('Yield by method.svg', 'image/svg+xml', '<svg xmlns=\"http://www.w3.org/2000/svg\"/>')")
        assert _wait(page, "[...document.querySelectorAll('#toasts .toast')].some((t) => /wasn.t saved/.test(t.textContent))", 9000)
        msgs = page.evaluate("[...document.querySelectorAll('#toasts .toast')].map((t) => t.textContent)")
    assert any("Yield by method.svg" in m and "Allow" in m for m in msgs), msgs
    assert sum("wasn" in m for m in msgs) == 1, msgs  # the save that worked said nothing
    assert not page.errors, page.errors


@pytest.mark.parametrize("engine", ENGINES)
def test_editing_a_figure_changes_only_that_answer(srv, engine):
    block = "```chart\n" + CHART + "\n```"
    msgs = [{"role": "user", "content": "Plot it"}, {"role": "assistant", "content": "First.\n\n" + block},
            {"role": "user", "content": "Again"}, {"role": "assistant", "content": "Second.\n\n" + block}]
    with _open(engine, srv) as page:
        _chat(page, msgs, 2)
        # what the figure editor and the Style button do on Save: the new block, from the box it was made in
        page.evaluate("""(src) => {
          const box = document.querySelectorAll('#chat-log .md-visual-chart')[1];
          const next = src.replace('"Yield by method"', '"Yield by method (edited)"');
          window.RBBlocks.repaired('chart', src, next, box);
        }""", CHART)
        out = page.evaluate("window.__rb.S.chat.map((m) => m.content)")
        # an AI's fix of a block that couldn't be drawn (no answer given) still reaches every copy
        page.evaluate("(src) => window.RBBlocks.repaired('chart', src, src.replace('Yield by', 'Yields by'))", CHART)
        after_fix = page.evaluate("window.__rb.S.chat.map((m) => m.content)")
    assert "(edited)" not in out[1] and "(edited)" in out[3], out
    assert "Yields by method" in after_fix[1] and "(edited)" in after_fix[3], after_fix
    assert not page.errors, page.errors


def _scales(page):
    """How much each chart on screen is shrunk from the size it was drawn at (1 = drawn for its room)."""
    return page.evaluate("""() => [...document.querySelectorAll('#chat-log .md-visual-chart svg')].filter((s) => {
        const r = s.getBoundingClientRect(), l = document.getElementById('chat-log').getBoundingClientRect();
        return r.bottom > l.top && r.top < l.bottom; })
      .map((s) => s.getBoundingClientRect().width / (parseFloat(s.getAttribute('width')) || s.getBoundingClientRect().width))""")


@pytest.mark.parametrize("engine", ENGINES)
def test_charts_are_drawn_again_when_the_chat_gets_narrower(srv, engine):
    msgs = []
    for k in range(6):
        msgs += [{"role": "user", "content": f"Question {k}?"},
                 {"role": "assistant", "content": PARA * 3 + "\n\n```chart\n" + CHART + "\n```\n\n" + PARA}]
    with _open(engine, srv) as page:
        page.evaluate("document.documentElement.style.setProperty('--chat-w', '820px')")
        page.wait_for_timeout(400)
        _chat(page, msgs, 6)
        wide = page.evaluate("Math.max(...[...document.querySelectorAll('#chat-log .md-visual-chart svg')].map((s) => parseFloat(s.getAttribute('width')) || 0))")
        # scrolled up to read the third answer, then the chat is made narrow (the grip, with the keyboard)
        page.evaluate("""() => { const log = document.getElementById('chat-log');
          const el = log.querySelectorAll(':scope > .msg.assistant')[2].querySelector('.msg-body > p');
          el.scrollIntoView({ block: 'start' }); log.dispatchEvent(new WheelEvent('wheel', { deltaY: -1 }));
          el.id = 'rb-reading'; }""")
        page.wait_for_timeout(300)
        before = page.evaluate("document.getElementById('rb-reading').getBoundingClientRect().top - document.getElementById('chat-log').getBoundingClientRect().top")
        page.evaluate("document.querySelectorAll('#chat-log .md-visual-chart svg').forEach((s) => { s.__wide = 1; })")
        page.locator("#chat-resizer").focus()
        for _ in range(6):
            page.keyboard.press("Shift+ArrowRight")  # narrower by 80 px each
        # the charts on screen are drawn again once the resize stops (250 ms after the last step, then a task each):
        # wait for that, not just for charts to be there (the wide ones still were, and on a slow runner the view was
        # measured while those on screen were mid-redraw, with none drawn: [] in release run 48463984407). If they
        # are never drawn again this gives up, and the check below says so.
        _wait(page, """() => { const log = document.getElementById('chat-log'), l = log.getBoundingClientRect();
          if (log.classList.contains('chat-resizing') || log.querySelector('.md-visual-wait, pre > code.language-chart')) return false;
          return [...log.querySelectorAll('.md-visual-chart svg')].some((s) => { const r = s.getBoundingClientRect();
            return !s.__wide && r.bottom > l.top && r.top < l.bottom; }); }""")
        assert _wait(page, "() => { const s = [...document.querySelectorAll('#chat-log .md-visual-chart svg')]; "
                           "return s.length >= 6 && !document.querySelector('#chat-log .md-visual-wait'); }")
        page.wait_for_timeout(800)
        scales = _scales(page)
        narrow = page.evaluate("document.getElementById('chat-log').clientWidth")
        # the answer you were reading is still where it was (the same paragraph, the same height in the log)
        el_ok = page.evaluate("!!document.getElementById('rb-reading')")
        after = page.evaluate("(() => { const e = document.getElementById('rb-reading') || document.querySelectorAll('#chat-log > .msg.assistant')[2].querySelector('.msg-body > p'); "
                              "return e.getBoundingClientRect().top - document.getElementById('chat-log').getBoundingClientRect().top; })()")
    assert narrow < 450 and wide > 600, (narrow, wide)
    assert scales and min(scales) > 0.9, f"charts on screen still shrunk after the chat got narrower: {scales}"
    assert el_ok and abs(after - before) < 6, (before, after)
    assert not page.errors, page.errors


@pytest.mark.parametrize("engine", ENGINES)
def test_the_compaction_divider_fits_a_narrow_chat(srv, engine):
    with _open(engine, srv) as page:
        page.evaluate("document.documentElement.style.setProperty('--chat-w', '320px')")
        page.evaluate("(m) => { window.__rb.S.chat = m; window.__rb.renderChat(); }",
                      [{"role": "user", "content": "Hi"}, {"role": "assistant", "content": PARA}])
        page.wait_for_timeout(300)
        # the divider as static/compact.js draws it, in the log
        page.evaluate("""() => { const d = document.createElement('div'); d.className = 'cmp-divider'; d.setAttribute('role', 'separator');
          const s = document.createElement('span'); s.textContent = 'Earlier messages are summarised for Claude. They stay here for you.';
          const btn = document.createElement('button'); btn.className = 'btn btn-text btn-sm'; btn.textContent = 'See the summary';
          d.append(s, btn); document.getElementById('chat-log').prepend(d); }""")
        page.wait_for_timeout(100)
        over, inside = page.evaluate("""() => { const log = document.getElementById('chat-log'), d = log.querySelector('.cmp-divider');
          const l = log.getBoundingClientRect();
          return [log.scrollWidth - log.clientWidth,
                  [...d.children].every((c) => { const r = c.getBoundingClientRect(); return r.left >= l.left - 1 && r.right <= l.right + 1; })]; }""")
    assert over <= 0, f"the divider pushes the log {over} px sideways"
    assert inside
    assert not page.errors, page.errors


@pytest.mark.parametrize("engine", ENGINES)
def test_narrowing_into_the_phone_layout_keeps_your_place_in_the_chat(srv, engine):
    msgs = []
    for k in range(8):
        msgs += [{"role": "user", "content": f"Question {k}?"}, {"role": "assistant", "content": (PARA * 2 + "\n\n") * 4}]
    with _open(engine, srv, width=1400) as page:
        page.evaluate("(m) => { window.__rb.S.chat = m; window.__rb.renderChat(); }", msgs)
        page.wait_for_timeout(500)
        page.evaluate("""() => { const log = document.getElementById('chat-log');
          const el = log.querySelectorAll(':scope > .msg.assistant')[3].querySelectorAll('.msg-body > p')[2];
          el.scrollIntoView({ block: 'start' }); log.dispatchEvent(new WheelEvent('wheel', { deltaY: -1 })); }""")
        page.wait_for_timeout(300)
        page.set_viewport_size({"width": 820, "height": 900})
        assert _wait(page, "document.body.classList.contains('rb-m')")
        page.wait_for_timeout(700)
        state = page.evaluate("""() => { const log = document.getElementById('chat-log');
          const ps = log.querySelectorAll(':scope > .msg.assistant')[3].querySelectorAll('.msg-body > p');
          const top = log.getBoundingClientRect().top;
          return { tab: document.body.dataset.mtab, open: !document.getElementById('chat').hidden,
                   off: ps[2].getBoundingClientRect().top - top, atEnd: log.scrollHeight - log.scrollTop - log.clientHeight < 40 }; }""")
    assert state["tab"] == "ask" and state["open"], state
    assert not state["atEnd"] and abs(state["off"]) < 6, state
    assert not page.errors, page.errors
