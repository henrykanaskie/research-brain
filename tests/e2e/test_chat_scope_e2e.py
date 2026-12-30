"""What the chat asks about, in the question box (static/chatscope.js), in Chromium and WebKit: no band under the
header or above the box; the first icon in the box's bar is the scope (the library's icon alone, or the icon and a
short word: General, Region, Paper, with the full name as its label) and its menu switches Library, a region and
General (each keeping its own conversation); a globe in the bar turns web search on and the question goes with
web=true (in General here; the other scopes: test_chat_web_scopes_e2e.py); the paperclip there adds images or papers and notes, which show as small chips at the top of
the box; nothing spills out of the chat at 320 px."""
from __future__ import annotations

import json
import re
import urllib.request

import pytest

pytest.importorskip("playwright.sync_api")
from playwright.sync_api import expect  # noqa: E402


@pytest.fixture(scope="module", params=["chromium", "webkit"])
def browser(request):
    from playwright.sync_api import sync_playwright
    with sync_playwright() as pw:
        try:
            b = getattr(pw, request.param).launch()
        except Exception as e:  # noqa: BLE001
            pytest.skip(f"no {request.param} for Playwright: {str(e).splitlines()[0]}")
        yield b
        b.close()


def api(server, method, path, body=None):
    req = urllib.request.Request(server["base"] + path, method=method,
                                 data=None if body is None else json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.load(r)


@pytest.fixture(scope="module")
def library(server):
    a = api(server, "POST", "/api/notes", {"type": "paper", "title": "Scope test: sheath formation at a floating wall",
                                           "abstract": "Bohm criterion"})["id"]
    t = api(server, "POST", "/api/topics", {"name": "Scope test sheaths", "members": [a]})["slug"]
    api(server, "PUT", "/api/privacy/settings", {"web_search": True})
    for key in ("library", "general", f"topics-{t}"):
        api(server, "PUT", f"/api/chats/{key}", {"messages": []})
    return {"paper": a, "topic": t}


def _open(ctx, server, width=420):
    page = ctx.new_page()
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.errors = errors
    page.goto(server["base"] + "/")
    page.wait_for_function("window.__rb && window.__rb.S && window.__rbChatScope")
    page.evaluate("localStorage.removeItem(window.RBDrafts.at('generalAttach'))")
    page.evaluate("document.querySelector('#btn-chat').click()")
    expect(page.locator("#btn-chat-scope")).to_be_visible()
    page.evaluate(f"document.querySelector('#chat').style.width = '{width}px'")
    page.wait_for_timeout(200)
    return page


def _pick(page, mode):
    page.locator("#btn-chat-scope").click()
    menu = page.locator(".cmp-scope-menu")
    expect(menu).to_be_visible()
    menu.locator(f".chat-modes button[data-mode={mode}]").click()


def test_no_band_and_the_scope_menu_switches_scope_and_conversations(ctx, server, library):
    page = _open(ctx, server)
    # nothing under the header: the old band and General's panel are gone from view
    expect(page.locator("#chat .chat-modes")).to_be_hidden()
    expect(page.locator("#chat-general")).to_be_hidden()
    head = page.locator("#chat .chat-head").bounding_box()
    log = page.locator("#chat-log").bounding_box()
    assert log["y"] - (head["y"] + head["height"]) < 4, (head, log)
    chip = page.locator("#btn-chat-scope")
    expect(chip).to_have_attribute("aria-label", "Ask about: Library")
    expect(chip.locator(".cmp-scope-lbl")).to_be_hidden()  # the whole library (the default) is its icon alone
    # the scope is the first control in the box's bottom row, and nothing sits between the log and the box
    expect(page.locator("#chat-form .composer .cmp-bar .cmp-left > :first-child #btn-chat-scope")).to_have_count(1)
    box = page.locator("#chat-form .composer").bounding_box()
    cb, bar = chip.bounding_box(), page.locator("#chat-form .cmp-bar").bounding_box()
    assert box["y"] < cb["y"] and cb["y"] + cb["height"] <= box["y"] + box["height"], (cb, box)
    assert abs((cb["y"] + cb["height"] / 2) - (bar["y"] + bar["height"] / 2)) < 2, (cb, bar)
    expect(page.locator("#chat-form .rs-mode")).to_have_count(0)
    expect(page.locator("#chat-form > .cmp-context")).to_have_count(0)
    # General: its own conversation and title
    _pick(page, "general")
    expect(page.locator(".cmp-scope-menu")).to_be_hidden()
    expect(chip).to_have_text("General")
    expect(page.locator("#chat .chat-title")).to_have_text("Ask anything")
    expect(page.locator("#btn-chat-web")).to_be_visible()
    # Regions…: the picker opens by the question box
    _pick(page, "topics")
    sheet = page.locator(".tp-sheet")
    expect(sheet).to_be_visible()
    sb = sheet.bounding_box()
    assert sb["y"] + sb["height"] <= page.locator("#chat-form .composer").bounding_box()["y"] + 1, sb
    sheet.locator(".tp-row", has_text="Scope test sheaths").click()
    sheet.locator(".tp-acts .btn-primary").click()
    expect(chip).to_have_text("Region")
    expect(chip).to_have_attribute("aria-label", re.compile(r"Region: Scope test sheaths"))
    expect(page.locator("#chat-scope .cs-title")).to_have_text("Scope test sheaths")
    expect(page.locator("#btn-chat-web")).to_be_visible()  # in every scope, when Settings allow web search
    # by keyboard: the menu opens on the choice in use, arrows move, Esc closes back to the chip
    chip.focus()
    page.keyboard.press("ArrowUp")
    expect(page.locator(".cmp-scope-menu")).to_be_visible()
    expect(page.locator(".cmp-scope-menu .chat-modes button.on")).to_be_focused()
    page.keyboard.press("Escape")
    expect(page.locator(".cmp-scope-menu")).to_be_hidden()
    expect(chip).to_be_focused()
    expect(page.locator("#chat")).to_be_visible()  # Esc closed only the menu
    # back to the library
    _pick(page, "library")
    expect(chip).to_have_attribute("aria-label", "Ask about: Library")
    expect(page.locator("#chat .chat-title")).to_have_text("Ask your library")
    assert not page.errors, page.errors
    page.close()


def test_a_paper_scope_shows_in_the_chip_and_its_menu_has_the_paper_switches(ctx, server, library):
    page = _open(ctx, server)
    # the paper's title comes from the map's data, which a busy machine loads a moment after the page
    page.wait_for_function(f"window.__rb.S.nodes && window.__rb.S.nodes.has('{library['paper']}')")
    page.evaluate(f"window.__rb.chatAboutPaper('{library['paper']}')")
    chip = page.locator("#btn-chat-scope")
    expect(chip).to_have_text("Paper")
    expect(chip).to_have_attribute("aria-label", re.compile("Paper: Scope test: sheath formation"))
    expect(chip).to_have_attribute("title", re.compile("Paper: Scope test: sheath formation"))
    chip.click()
    menu = page.locator(".cmp-scope-menu")
    expect(menu.locator("#cs-related")).to_be_visible()
    menu.locator("#cs-related").check()
    assert page.evaluate("window.__rb.S.chatRelated") is True
    menu.locator("#cs-clear").click()  # Whole library
    expect(menu).to_be_hidden()
    expect(chip).to_have_attribute("aria-label", "Ask about: Library")
    page.close()


def test_the_globe_turns_web_search_on_and_the_question_says_so(ctx, server, library):
    page = _open(ctx, server)
    _pick(page, "general")
    page.wait_for_function("window.__rb.S.webAllowed === true")  # the privacy settings have loaded
    web = page.locator("#btn-chat-web")
    expect(web).to_have_attribute("aria-pressed", "false")
    web.click()
    expect(web).to_have_attribute("aria-pressed", "true")
    expect(page.locator("#cs-web")).to_be_checked()
    sent = []
    page.on("request", lambda r: sent.append(r.post_data_json) if r.url.endswith("/api/general/stream") else None)
    page.fill("#chat-input", "Recent reviews on sheaths?")
    page.click("#btn-chat-send")
    expect(page.locator("#chat .msg.assistant").last).to_contain_text("fake Claude", timeout=20_000)
    assert sent and sent[0]["web"] is True, sent
    page.wait_for_function("!window.__rb.S.chatBusy")
    web.click()
    expect(web).to_have_attribute("aria-pressed", "false")
    # off in Settings: the globe stays but says how to turn it on
    api(server, "PUT", "/api/privacy/settings", {"web_search": False})
    page.close()
    page = _open(ctx, server)
    _pick(page, "general")
    expect(page.locator("#btn-chat-web")).to_have_attribute("title", re.compile("Settings"))
    page.locator("#btn-chat-web").click()
    expect(page.locator("#btn-chat-web")).to_have_attribute("aria-pressed", "false")
    api(server, "PUT", "/api/privacy/settings", {"web_search": True})
    page.close()


def test_the_paperclip_attaches_papers_as_small_chips_in_general(ctx, server, library):
    page = _open(ctx, server, 520)  # wide enough for the paperclip itself (narrower, it is in the "+" menu)
    _pick(page, "general")
    page.locator("#btn-chat-image").click()
    menu = page.locator(".cmp-attach-menu")
    expect(menu).to_be_visible()
    menu.get_by_role("menuitem", name="Add papers or notes").click()
    sheet = page.locator(".ca-sheet")
    expect(sheet).to_be_visible()
    # the search runs 150 ms after typing and redraws the list: wait for the rows it draws, or a click can land on a
    # row that is being replaced (pressed on the old row, released on the new one: no click). The list as first
    # drawn, before typing, can already hold only these rows, so mark those: the search's rows are new ones.
    page.wait_for_function("document.querySelectorAll('.ca-sheet .ca-row, .ca-sheet .ca-empty').length > 0")
    page.evaluate("document.querySelectorAll('.ca-sheet .ca-list > *').forEach((n) => { n.dataset.before = '1'; })")
    page.fill(".ca-sheet .ca-q", "Scope test")
    page.wait_for_function("(() => { const r = [...document.querySelectorAll('.ca-sheet .ca-row')];"
                           " return r.length && r.every((b) => !b.dataset.before && /scope test/i.test(b.textContent)); })()")
    row = sheet.locator(".ca-row", has_text="Scope test: sheath formation").first
    row.click()
    expect(row).to_have_class(re.compile(r"\bon\b"))  # added (the row shows it)
    page.click(".ca-sheet button:has-text('Done')")
    chips = page.locator(".cmp-context .cs-chip")
    expect(chips).to_have_count(1)
    expect(chips.first.locator("button")).to_be_visible()  # its × is never cut off
    # the chips sit at the top of the box, above the question
    cr, box, ta = chips.first.bounding_box(), page.locator("#chat-form .composer").bounding_box(), page.locator("#chat-input").bounding_box()
    assert box["y"] < cr["y"] and cr["y"] + cr["height"] <= ta["y"] + 1, (cr, box, ta)
    chips.first.locator("button").click()
    expect(chips).to_have_count(0)
    # elsewhere the paperclip adds images straight away
    _pick(page, "library")
    with page.expect_file_chooser():
        page.locator("#btn-chat-image").click()
    expect(menu).to_be_hidden()
    page.close()


@pytest.mark.parametrize("scope", ["library", "general"])
def test_nothing_spills_out_of_a_320_px_chat(ctx, server, library, scope):
    page = _open(ctx, server, 320)
    if scope == "general":
        page.evaluate(f"window.__rb.S.chatAttach = [{{kind: 'note', key: '{library['paper']}', title: 'A long attached paper title that has to truncate somewhere'}}]")
        n0 = page.evaluate("+document.querySelector('#chat-form .cmp-bar').dataset.fitN || 0")
        _pick(page, "general")
        # the switch changes the scope's word, and the bar refits for it (fitN counts fits): wait for that, not a fixed time
        page.wait_for_function(f"(+document.querySelector('#chat-form .cmp-bar').dataset.fitN || 0) > {n0}", timeout=10000)
        _fitted(page)
    bad = page.evaluate("""() => {
      const chat = document.getElementById('chat').getBoundingClientRect(), out = [];
      const bar = document.querySelector('#chat-form .cmp-bar'), br = bar.getBoundingClientRect();
      const shown = (e) => e.getClientRects().length && getComputedStyle(e).visibility !== 'hidden' && !e.closest('.cmp-pop');
      const els = [...document.querySelectorAll('#chat-form .cmp-context *, #chat-form .cmp-bar button')].filter(shown);
      for (const e of els) { const r = e.getBoundingClientRect(); if (r.left < chat.left - 1 || r.right > chat.right + 1) out.push('outside: ' + (e.id || e.className)); }
      const btns = [...bar.querySelectorAll('button')].filter(shown).map((b) => [b.id || b.className, b.getBoundingClientRect()]).sort((a, b) => a[1].left - b[1].left);
      for (let i = 1; i < btns.length; i++) if (btns[i - 1][1].right > btns[i][1].left + 0.5) out.push(btns[i - 1][0] + ' over ' + btns[i][0]);
      const log = document.getElementById('chat-log'); if (log.scrollWidth > log.clientWidth + 1) out.push('log scrolls sideways');
      return out; }""")
    state = page.evaluate("""() => { const b = document.querySelector('#chat-form .cmp-bar');
      return { fit: b.dataset.fit, cls: b.className, w: b.clientWidth, left: b.querySelector('.cmp-left').scrollWidth, right: b.querySelector('.cmp-right').scrollWidth }; }""")
    assert not bad, (bad, state)
    page.close()


def _fitted(page, timeout=10000):
    """Waits until the bar has been fitted for its current width (static/chatui.js fitBar records it), not a fixed
    time: on a busy machine a fixed wait could look before the refit."""
    page.wait_for_function("(() => { const b = document.querySelector('#chat-form .cmp-bar');"
                           " return b && b.dataset.fitW === String(b.clientWidth); })()", timeout=timeout)
    # and two frames: a scope switch at the same width shows or hides a control in the next frame (static/chatscope.js
    # paints in a requestAnimationFrame), and the bar refits then; fitW alone was already right and let a check run early
    page.evaluate("new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r)))")


# What is actually drawn in the bar: every icon (svg) and every run of text, by its own rendered box (not the
# buttons' boxes: an icon or a label can spill out of its button).
INK = """() => {
  const bar = document.querySelector('#chat-form .cmp-bar'), br = bar.getBoundingClientRect(), out = [], marks = [];
  const shown = (e) => { for (let n = e; n && n !== bar; n = n.parentElement) { const cs = getComputedStyle(n);
    if (cs.display === 'none' || cs.visibility === 'hidden' || n.classList.contains('cmp-pop')) return false; } return true; };
  for (const s of bar.querySelectorAll('svg')) if (shown(s)) { const r = s.getBoundingClientRect(); if (r.width && r.height) marks.push(['svg in ' + (s.closest('button') || {}).id, r]); }
  const walk = document.createTreeWalker(bar, NodeFilter.SHOW_TEXT);
  for (let t = walk.nextNode(); t; t = walk.nextNode()) {
    if (!t.textContent.trim() || !shown(t.parentElement)) continue;
    const rg = document.createRange(); rg.selectNodeContents(t);
    for (const r of rg.getClientRects()) if (r.width && r.height) marks.push(['"' + t.textContent.trim() + '"', r]);
  }
  for (const [n, r] of marks) if (r.left < br.left - 1 || r.right > br.right + 1) out.push('outside the bar: ' + n);
  for (let i = 0; i < marks.length; i++) for (let j = i + 1; j < marks.length; j++) {
    const a = marks[i][1], b = marks[j][1];
    const ox = Math.min(a.right, b.right) - Math.max(a.left, b.left), oy = Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top);
    if (ox > 1 && oy > 1) out.push(marks[i][0] + ' on ' + marks[j][0]);
  }
  return out;
}"""


def test_what_the_bar_draws_never_collides_in_any_scope_at_any_width(ctx, server, library):
    page = _open(ctx, server, 420)
    page.evaluate(f"window.__rb.S.chatAttach = [{{kind: 'note', key: '{library['paper']}', title: 'A long attached paper title'}}]")
    try:
        for scope in ("library", "general", "topics", "paper"):
            if scope == "topics":
                page.evaluate(f"window.__rb.chatAboutTopics([{{slug: '{library['topic']}', name: 'Scope test sheaths'}}])")
            elif scope == "paper":
                page.evaluate(f"window.__rb.chatAboutPaper('{library['paper']}')")
            else:
                page.evaluate("(m) => document.querySelector(`.chat-modes button[data-mode=${m}]`).click()", scope)
            for state in ("off", "on"):  # the globe is in every scope (web search is allowed in this library)
                if state == "on":
                    page.locator("#btn-chat-web").click()
                for w in (320, 360, 420, 520, 700):
                    page.evaluate(f"document.querySelector('#chat').style.width = '{w}px'")
                    _fitted(page)
                    bad = page.evaluate(INK)
                    assert not bad, (scope, state, w, bad)
                # switching scope at a narrow width refits too (the globe comes and goes)
            page.evaluate("document.querySelector('#chat').style.width = '320px'")
    finally:
        page.close()


def test_the_bar_refits_when_the_globe_appears(ctx, server, library):
    """When the globe appears without the chat's width changing (web search allowed, or Quick mode again), the bar must fit again
    (it once kept the layout it had without the globe, and Make's icon landed on "Quick")."""
    page = _open(ctx, server, 420)
    _pick(page, "general")
    try:
        for w in (320, 340, 360, 380):
            page.evaluate("document.getElementById('btn-chat-web').hidden = true")
            page.evaluate(f"document.querySelector('#chat').style.width = '{w}px'")
            _fitted(page)  # fitted without the globe
            page.evaluate("window.__rbChatScope.paint()")  # the real repaint brings the globe back
            # a refit after the globe comes back is scheduled for the next frame: two frames later it has run
            page.evaluate("() => new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r)))")
            # the globe shows, or the narrowest bar has folded it behind "+" with Make
            assert page.evaluate("""() => { const b = document.querySelector('#chat-form .cmp-bar'), g = document.getElementById('btn-chat-web');
              return !g.hidden && (b.classList.contains('cmp-min') ? getComputedStyle(g).visibility === 'hidden' : g.getBoundingClientRect().width > 0); }"""), w
            assert not page.evaluate(INK), (w, page.evaluate(INK))
    finally:
        page.close()


@pytest.mark.parametrize("width", [320, 700])
def test_the_scope_menu_opens_from_the_bar_and_stays_in_the_chat(ctx, server, library, width):
    page = _open(ctx, server, width)
    page.evaluate(f"window.__rb.chatAboutTopics([{{slug: '{library['topic']}', name: 'Scope test sheaths'}}])")
    chip = page.locator("#btn-chat-scope")
    expect(chip).to_have_text("Region")
    _fitted(page)
    chip.click()
    menu = page.locator(".cmp-scope-menu")
    expect(menu).to_be_visible()
    expect(chip).to_have_attribute("aria-expanded", "true")
    m, c, cb = menu.bounding_box(), page.locator("#chat").bounding_box(), chip.bounding_box()
    vw = page.viewport_size["width"]
    assert m["x"] >= c["x"] - 1 and m["x"] + m["width"] <= c["x"] + c["width"] + 1, (m, c)  # inside the chat
    assert m["x"] >= 0 and m["x"] + m["width"] <= vw + 1 and m["y"] >= 0, m  # on screen
    assert m["y"] + m["height"] <= cb["y"], (m, cb)  # above the scope button, not over it
    assert m["x"] <= cb["x"] + 1, (m, cb)  # hanging from the bar's left edge, where the scope is
    page.keyboard.press("Escape")
    expect(menu).to_be_hidden()
    expect(chip).to_be_focused()
    page.close()


def test_a_remembered_conversation_drawn_before_the_library_loads_gets_its_citations_once_it_does(ctx, server, library):
    # the chat opening with a remembered conversation while the library is still on its way: its citations showed as
    # notes not made yet ("click to create it"), and stayed so; they are drawn again as links once the library is in
    api(server, "PUT", "/api/chats/library", {"title": "Whole library", "messages": [
        {"role": "user", "content": "What sets the sheath edge?"},
        {"role": "assistant", "content": f"The ions reach the sound speed there [[{library['paper']}]]."}]})
    page = ctx.new_page()
    # the library's map (/api/graph) waits until the test lets it through
    page.add_init_script("""(() => { const f = window.fetch.bind(window); let go; const gate = new Promise((r) => { go = r; });
      window.__rbLetGraph = go; window.__rbGraphAsked = 0;
      window.fetch = (u, o) => (String(u).split('?')[0].endsWith('/api/graph') ? (window.__rbGraphAsked++, gate.then(() => f(u, o))) : f(u, o)); })()""")
    try:
        page.goto(server["base"] + "/")
        page.wait_for_function("window.__rb && window.__rb.S && window.__rbChatScope")
        page.evaluate("document.querySelector('#btn-chat').click()")
        msg = page.locator("#chat .msg.assistant")
        expect(msg.locator(".cite.unresolved")).to_have_count(1)  # drawn before the library is in
        # the page has asked for the library by now or soon after (on the Windows build of df3e77d it had not yet when
        # the chat was drawn: "assert 0"); the gate holds the answer either way
        page.wait_for_function("window.__rbGraphAsked > 0")
        assert not page.evaluate("window.__rb.S.nodes.size")
        page.evaluate("window.__rbLetGraph()")
        expect(msg.locator(f".cite[data-open='{library['paper']}']")).to_have_count(1)
        expect(msg.locator(".cite.unresolved")).to_have_count(0)
    finally:
        page.close()
        api(server, "PUT", "/api/chats/library", {"messages": []})
