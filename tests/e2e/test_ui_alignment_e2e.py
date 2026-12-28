"""Toolbars and button rows line up, in Chromium and WebKit (the Mac window is WebKit), light and dark.

For every row in ROWS, with the screen in the state the row names:
  - every visible button's vertical centre agrees within 1 px, so nothing has wrapped to another line;
  - nothing in the row reaches outside it, and no button's content is wider than the button (a word written into
    an icon button, as "Memory" was in 2.8.9);
  - an icon is drawn (an svg), not a font glyph standing in for one, and an icon button is never left empty;
  - every icon sits inside its button and at the button's vertical centre;
  - the icon-only buttons of a row share one icon size and one stroke weight on screen;
  - no icon-only button is smaller than 24 x 24 px.

To add a row: one line in ROWS (state, name, the row's selector). A new state is a function in STATES that
brings the page to it. RB_E2E_APP_ROOT=<a checkout> runs the same checks against another copy of the app (an
older release), and RB_E2E_SHOTS=<dir> saves a picture of each row.

Run:  python -m pytest -q tests/e2e/test_ui_alignment_e2e.py
"""
from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.request
from pathlib import Path

import pytest

pytest.importorskip("playwright.sync_api")
from playwright.sync_api import expect  # noqa: E402

from rb_testserver import run_server  # noqa: E402

SHOTS = os.environ.get("RB_E2E_SHOTS")
APP_ROOT = os.environ.get("RB_E2E_APP_ROOT")  # another checkout of the app to check instead of this one
NOTE = "Alignment note"

# (state, name, selector of the row[, selector of buttons to leave out[, selector of other controls that are items of
# the row too: a select beside its buttons]]). Every visible button (and a.btn) inside the row is one of its items,
# except those in a menu the row opens.
ROWS = [
    # the Settings gear is the app's own mark (a toothed ring with the red core), not one of the line icons
    ("main", "top bar", "#topbar .tb-group:has(#btn-chat)", ".tb-settings"),
    ("main", "graph tools", "#stage .graph-tools"),
    ("chat", "chat header", "#chat .ch-tools"),
    ("chat", "composer bar", "#chat-form .cmp-bar"),
    ("chat-research", "composer bar, Research", "#chat-form .cmp-bar"),
    # web search allowed in Settings: the globe in a library chat and a paper chat (on), wide and at 320 px
    ("chat-web", "composer bar, library chat with the globe", "#chat-form .cmp-bar"),
    ("chat-web-paper", "composer bar, paper chat with the globe", "#chat-form .cmp-bar"),
    ("chat-web-320", "composer bar, library chat with the globe at 320 px", "#chat-form .cmp-bar"),
    ("chat-web-paper-320", "composer bar, paper chat with the globe at 320 px", "#chat-form .cmp-bar"),
    ("chat-narrow", "chat header, narrow chat", "#chat .ch-tools"),
    ("chat-narrow", "composer bar, narrow chat", "#chat-form .cmp-bar"),
    ("chat-waiting", "chat header, findings waiting", "#chat .ch-tools"),
    ("phone", "chat header, narrow window", "#chat .ch-tools"),
    ("phone", "composer bar, narrow window", "#chat-form .cmp-bar"),
    ("answer", "code block head", "#chat-log .msg.assistant .code-head"),
    # the small caret is the second half of Copy (a split button), not an icon of its own
    ("answer", "answer actions", "#chat-log .msg.assistant .machine-head", ".rb-copy-more"),
    ("note", "panel head", "#panel .panel-head"),
    ("note", "note formatting bar", "#panel .ne-bar"),
    ("note", "notes edit or preview", "#panel .sec-head .seg"),
    # a chart's row at the chat's own width: Polish, Style, Edit figure, Edit caption, Larger, and the rest in More
    ("chart", "chart toolbar", "#chat-log .md-visual-chart .md-visual-tools"),
    ("slides", "slides toolbar", "#chat-log .md-visual-slides .sl-bar"),
    ("slides-narrow", "slides toolbar, narrow chat", "#chat-log .md-visual-slides .sl-bar"),
    # the same row with Presenter view and Export in it, at the chat's usual 780 px and in a wide chat (names shown)
    ("slides-780", "slides toolbar at 780 px", "#chat-log .md-visual-slides .sl-bar"),
    ("slides-wide", "slides toolbar, wide chat", "#chat-log .md-visual-slides .sl-bar"),
    # the offer of a talk skeleton under the toolbar: Use that skeleton, No thanks
    ("slides", "talk skeleton offer", "#chat-log .md-visual-slides .sl-talksum"),
    # the Talk plan panel's head (the kind of talk, Close) and the handout's choices (Make the handout, Close)
    ("slides-panels", "talk plan head", "#chat-log .md-visual-slides .sl-talk .sl-gal-h", None, "select"),
    ("slides-panels", "handout actions", "#chat-log .md-visual-slides .sl-hand .sl-hand-acts"),
    # the presenter view (here in the one window): Pause, Restart timer, Black screen, End; the notes' size
    # a paper's figure on a slide: which figure it is, with Change and Remove
    ("slides-paperfig", "paper figure of a slide", "#chat-log .md-visual-slides .sl-pfrow"),
    ("slides-presenter", "presenter view bar", ".sl-pv .sl-pv-top"),
    ("slides-presenter", "presenter notes size", ".sl-pv .sl-pv-h:has(button)"),
    # Settings, Library, Backup with a folder set: Back up now, Restore, Change folder, Turn backups off (words, one line)
    ("settings-backup", "backup actions", "#ls-backup .ls-row:has(#bk-now)"),
    # Settings, Creations: the project style's row (Use for this project; locked: Unlock beside the lock)
    ("settings-project", "project style row", "#ls-creations .lk-proj-row"),
    ("settings-project-locked", "project style row, locked", "#ls-creations .lk-proj-row"),
    # a paper's Tables and equations: Copy as CSV, Copy as markdown, Save CSV, Make a chart, Open the page
    ("paper-items", "a table's tools", "#panel .pi-item[data-kind='table'] .pi-tools"),
    # a deep run's full report, What was examined: Copy paragraph, Copy flow table, Save methods, Save data, Save searches
    ("deep-run", "methods record", ".nv-sheet .nv-cov .nv-rec"),
    # the Cite list with an entry no registry confirmed: its copy buttons (Unconfirmed beside the search and an entry's
    # Look up are each a row's only button, which the checks here leave out)
    ("cite", "cite copy buttons", "#cite-picker .ct-bar:has(button)"),
    ("viewer", "viewer zoom", "#bar .ctl:has(#zIn)"),
    ("viewer", "viewer pages", "#bar .ctl:has(#pNextBtn)"),
]

MEASURE = r"""([sel, skip, more]) => {
  const row = document.querySelector(sel);
  if (!row) return { missing: true };
  const vis = (e) => e.getClientRects().length && getComputedStyle(e).visibility !== 'hidden';
  const inMenu = (e) => { const m = e.closest('[hidden], .cmp-pop, .menu, [role="menu"], [role="listbox"]'); return m && row.contains(m) && m !== row; };
  const rr = row.getBoundingClientRect();
  const out = [];
  const items = [...row.querySelectorAll('button, a.btn' + (more ? ', ' + more : ''))].filter((b) => vis(b) && !inMenu(b) && !(skip && b.matches(skip))).map((b) => {
    const r = b.getBoundingClientRect(), cs = getComputedStyle(b);
    const svg = [...b.querySelectorAll('svg')].find((s) => vis(s) && !s.matches('.cmp-chev, .chev'));
    const text = parseFloat(cs.fontSize) > 0 ? (b.tagName === 'SELECT' ? (b.selectedOptions[0] || {}).text || 'select' : (b.innerText || '')).trim() : '';
    const it = { name: b.id || b.getAttribute('aria-label') || b.className || text, text, w: r.width, h: r.height,
      cy: r.top + r.height / 2, left: r.left, right: r.right, top: r.top, bottom: r.bottom,
      cut: b.scrollWidth > b.clientWidth + 1, icon: null };
    if (svg) {
      const s = svg.getBoundingClientRect(), vb = svg.viewBox && svg.viewBox.baseVal;
      const mark = svg.querySelector('path, rect, circle, line, polyline') || svg;
      const sw = parseFloat(getComputedStyle(mark).strokeWidth) || 0;
      it.icon = { w: s.width, h: s.height, cy: s.top + s.height / 2, left: s.left, right: s.right, top: s.top, bottom: s.bottom,
        stroke: vb && vb.width ? sw * s.width / vb.width : sw };
    }
    return it;
  });
  return { row: { left: rr.left, right: rr.right, top: rr.top, bottom: rr.bottom }, items };
}"""


def problems(m: dict) -> list[str]:
    """What is wrong with one measured row (an empty list: nothing)."""
    if m.get("missing"):
        return ["the row is not on the page"]
    items, row, out = m["items"], m["row"], []
    if len(items) < 2:
        return [f"fewer than two buttons in the row ({[i['name'] for i in items]})"]
    cys = [i["cy"] for i in items]
    mid = sorted(cys)[len(cys) // 2]
    for i in items:
        n = i["name"]
        if abs(i["cy"] - mid) > 1:
            out.append(f"{n}: centre {i['cy']:.1f} is off the row's {mid:.1f} (wrapped or misaligned)")
        if i["left"] < row["left"] - 1 or i["right"] > row["right"] + 1 or i["top"] < row["top"] - 1 or i["bottom"] > row["bottom"] + 1:
            out.append(f"{n}: reaches outside its row")
        if i["cut"]:
            out.append(f"{n}: its content is wider than the button ({i['text']!r})")
        ic = i["icon"]
        if ic:
            if abs(ic["cy"] - i["cy"]) > 1:
                out.append(f"{n}: icon centre {ic['cy']:.1f} is off the button's {i['cy']:.1f}")
            if ic["left"] < i["left"] - 0.5 or ic["right"] > i["right"] + 0.5 or ic["top"] < i["top"] - 0.5 or ic["bottom"] > i["bottom"] + 0.5:
                out.append(f"{n}: icon is clipped by its button")
        elif not i["text"]:
            out.append(f"{n}: an icon button with no drawn icon")
        elif len(i["text"]) <= 2 and not any(c.isalnum() for c in i["text"]):
            out.append(f"{n}: a font glyph ({i['text']!r}) where the row's icons are drawn")
        if ic and not i["text"] and (i["w"] < 24 or i["h"] < 24):
            out.append(f"{n}: {i['w']:.0f} x {i['h']:.0f} px is too small to hit")
    # a later item never starts before the one before it ends
    line = sorted(items, key=lambda i: i["left"])
    for a, b in zip(line, line[1:]):
        if a["right"] > b["left"] + 0.5:
            out.append(f"{a['name']} overlaps {b['name']}")
    only = [i for i in items if i["icon"] and not i["text"]]
    if len(only) > 1:
        sizes = {(round(i["icon"]["w"]), round(i["icon"]["h"])) for i in only}
        if len(sizes) > 1:
            out.append("icon sizes differ: " + ", ".join(f"{i['name']} {i['icon']['w']:.0f}x{i['icon']['h']:.0f}" for i in only))
        strokes = [i["icon"]["stroke"] for i in only if i["icon"]["stroke"]]
        if strokes and max(strokes) - min(strokes) > 0.12:
            out.append("stroke weights differ: " + ", ".join(f"{i['name']} {i['icon']['stroke']:.2f}" for i in only))
    return out


# ---------------------------------------------------------------- the server, the browsers, the themes
def _call(base, method, path, body=None):
    req = urllib.request.Request(base + path, method=method, data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.load(r)


@pytest.fixture(scope="module")
def server(tmp_path_factory):
    vault = tmp_path_factory.mktemp("vault")
    with run_server(vault, cwd=APP_ROOT or None, log_path=vault.parent / "server.log") as srv:
        note = _call(srv.base, "POST", "/api/notes", {"type": "note", "title": NOTE, "body": "First line.\n\n- one\n- two"})
        paper = None
        try:
            from test_passages_citations import make_long_pdf
            b = "rbalign"
            body = (f"--{b}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"p.pdf\"\r\n"
                    "Content-Type: application/pdf\r\n\r\n").encode() + make_long_pdf() + f"\r\n--{b}--\r\n".encode()
            req = urllib.request.Request(srv.base + "/api/import/pdf", method="POST", data=body,
                                         headers={"Content-Type": f"multipart/form-data; boundary={b}"})
            with urllib.request.urlopen(req, timeout=60) as r:
                paper = json.load(r)["id"]
        except ImportError:  # no reportlab: the viewer's rows are skipped
            pass
        yield {"base": srv.base, "vault": vault, "note": note["id"], "paper": paper}


@pytest.fixture(scope="module", params=["chromium", "webkit"])
def browser(request):
    from playwright.sync_api import sync_playwright
    with sync_playwright() as pw:
        try:
            b = getattr(pw, request.param).launch()
        except Exception as e:  # noqa: BLE001
            pytest.skip(f"no {request.param} for Playwright: {str(e).splitlines()[0]}")
        b.engine = request.param
        yield b
        b.close()


def _page(browser, server, theme, width=1400, path="/", before=None):
    # (no service worker: once the app's has taken a page over, WebKit sends the page's requests through it and a
    # stand-in answer set with page.route is never asked: the real server answers instead)
    c = browser.new_context(viewport={"width": width, "height": 900}, color_scheme=theme, bypass_csp=True, service_workers="block")
    c.set_default_timeout(20_000)
    c.route("**/*", lambda r: r.continue_() if r.request.url.startswith((server["base"], "data:", "blob:")) else r.abort())
    page = c.new_page()
    if before:
        before(page)
    page.goto(server["base"] + path)
    return page


def _app(browser, server, theme, width=1400, before=None):
    page = _page(browser, server, theme, width, before=before)
    page.wait_for_function("window.__rb && window.__rb.S && window.__rbMake && window.__rbResearch")
    return page


def _chat(page, width=None):
    page.evaluate("document.querySelector('#btn-chat').click()")
    expect(page.locator("#btn-chat-mode")).to_be_visible()
    if width:
        page.evaluate(f"document.querySelector('#chat').style.width = '{width}px'")
    # the bar is fitted for its width (static/chatui.js records it)
    page.wait_for_function("(() => { const b = document.querySelector('#chat-form .cmp-bar');"
                           " return b && b.dataset.fitW === String(b.clientWidth); })()", timeout=10_000)
    return page


def s_main(browser, server, theme):
    return _app(browser, server, theme)


def s_chat(browser, server, theme):
    return _chat(_app(browser, server, theme))


def s_chat_research(browser, server, theme):
    page = _chat(_app(browser, server, theme))
    page.evaluate("window.__rbResearch.setMode('research')")
    expect(page.locator("#btn-chat-fast")).to_be_visible()
    page.wait_for_timeout(300)  # the bar fits itself again for Research's faster-model button
    return page


def _chat_web(browser, server, theme, width=None, paper=False):
    """Web search allowed (as Settings would answer): the globe shows in the library chat or a paper chat, turned on."""
    page = _app(browser, server, theme, before=lambda p: p.route(
        "**/api/privacy", lambda r: r.fulfill(json={"settings": {"web_search": True}})))
    page.wait_for_function("window.__rb.S.webAllowed === true")
    _chat(page, width)
    if paper:
        page.evaluate("(id) => window.__rb.chatAboutPaper(id)", server["note"])
        expect(page.locator("#btn-chat-scope")).to_have_attribute("data-mode", "paper")
    page.evaluate("document.getElementById('btn-chat-web').click()")
    page.wait_for_function("document.getElementById('btn-chat-web').getAttribute('aria-pressed') === 'true'")
    page.wait_for_timeout(300)  # the bar fits itself again
    if not width:
        expect(page.locator("#btn-chat-web")).to_be_visible()
    return page


def s_chat_web(browser, server, theme):
    return _chat_web(browser, server, theme)


def s_chat_web_paper(browser, server, theme):
    return _chat_web(browser, server, theme, paper=True)


def s_chat_web_320(browser, server, theme):
    return _chat_web(browser, server, theme, width=320)


def s_chat_web_paper_320(browser, server, theme):
    return _chat_web(browser, server, theme, width=320, paper=True)


def s_chat_narrow(browser, server, theme):
    return _chat(_app(browser, server, theme), width=340)


def s_chat_waiting(browser, server, theme):
    """Two findings wait for approval: the Memory button shows it without losing its icon."""
    waiting = [{"id": f"w{i}", "date": "2026-01-01", "text": "A finding.", "sources": []} for i in range(2)]
    page = _app(browser, server, theme,
                before=lambda p: p.route("**/api/memory/pending", lambda r: r.fulfill(json={"pending": waiting})))
    _chat(page)
    page.wait_for_function("document.querySelector('#btn-memory').title.includes('2 findings')")
    return page


def s_phone(browser, server, theme):
    return _chat(_app(browser, server, theme, width=720))


def s_answer(browser, server, theme):
    page = _chat(_app(browser, server, theme), width=560)
    page.evaluate("""() => { const rb = window.__rb;
      rb.S.chat = [{ role: 'user', content: 'Code please' },
                   { role: 'assistant', content: 'Some code:\\n\\n```python\\nprint(1)\\n```\\n\\nDone.', sources: [], passages: [] }];
      rb.renderChat(); }""")
    expect(page.locator("#chat-log .msg.assistant .code-head")).to_be_visible()
    page.wait_for_timeout(600)  # Run and the answer's actions are added after the answer is drawn
    return page


def s_note(browser, server, theme):
    page = _app(browser, server, theme)
    page.evaluate("(id) => window.__rb.openNote(id)", server["note"])
    page.locator("#panel .sec-head .seg button", has_text="Edit").first.click()
    expect(page.locator("#panel .ne-bar")).to_be_visible()
    page.locator("#panel .ne-bar").scroll_into_view_if_needed()
    return page


def s_chart(browser, server, theme):
    """A chart with a caption in an answer, in a chat of the usual width."""
    page = _chat(_app(browser, server, theme))
    chart = {"kind": "bar", "title": "Counts", "caption": "Counts at each site.", "x": "site", "y": {"field": "n", "title": "Count (n)"},
             "data": [{"site": "A", "n": 3}, {"site": "B", "n": 5}, {"site": "C", "n": 4}]}
    page.evaluate("""(a) => { const rb = window.__rb;
      rb.S.chat = [{ role: 'user', content: 'A chart please' }, { role: 'assistant', content: a, sources: [], passages: [] }];
      rb.renderChat(); }""", "```chart\n" + json.dumps(chart) + "\n```\n")
    expect(page.locator("#chat-log .md-visual-chart .rb-chart svg")).to_be_visible()
    expect(page.locator("#chat-log .md-visual-chart .rb-figcap-btn")).to_have_text("Edit caption")
    page.wait_for_timeout(600)  # Style and Polish join the row after the chart is drawn
    return page


def s_slides(browser, server, theme, width=640, before=None):
    """A deck in an answer: its toolbar (the count, the look, Text, then Revise, Present and Download)."""
    page = _chat(_app(browser, server, theme, before=before), width=width)
    deck = {"title": "Talk", "slides": [{"layout": "title", "title": "A talk"}, {"layout": "bullets", "title": "Points", "bullets": ["One", "Two"]}]}
    page.evaluate("""(a) => { const rb = window.__rb;
      rb.S.chat = [{ role: 'user', content: 'Make slides for my conference talk' }, { role: 'assistant', content: a, sources: [], passages: [] }];
      rb.renderChat(); }""", "```slides\n" + json.dumps(deck) + "\n```\n")
    expect(page.locator("#chat-log .md-visual-slides .sl-th").first).to_be_visible()
    expect(page.locator("#chat-log .md-visual-slides .sl-look")).to_contain_text("chosen for")  # the planned look is named
    return page


def s_slides_narrow(browser, server, theme):
    return s_slides(browser, server, theme, width=340)


def s_slides_780(browser, server, theme):
    return s_slides(browser, server, theme, width=780)


def s_slides_wide(browser, server, theme):
    """A chat wide enough for the toolbar's actions to keep their names."""
    page = s_slides(browser, server, theme, width=1150)
    page.wait_for_function("!document.querySelector('#chat-log .md-visual-slides .sl-bar').classList.contains('w1')")
    return page


def s_slides_panels(browser, server, theme):
    """The Talk plan panel and the handout's choices, both open under the toolbar."""
    page = s_slides(browser, server, theme)
    box = page.locator("#chat-log .md-visual-slides")
    if not box.locator(".sl-exportbtn").count():
        pytest.fail("the app has no Export menu")
    box.locator(".sl-talkbtn").click()
    expect(box.locator(".sl-talk")).to_be_visible()
    box.locator(".sl-exportbtn").click()
    box.locator(".sl-menu").get_by_role("menuitem", name="Handout").click()
    expect(box.locator(".sl-hand")).to_be_visible()
    return page


def s_slides_paperfig(browser, server, theme):
    """A slide whose figure is a paper's ("Fig. 3 in [[a note]]"), open in the editor."""
    page = _chat(_app(browser, server, theme), width=640)
    deck = {"title": "Talk", "slides": [{"layout": "title", "title": "A talk"},
                                        {"layout": "figure", "title": "What the paper shows", "figure": "Fig. 3 in [[a-paper-that-is-not-here]]"}]}
    page.evaluate("""(a) => { const rb = window.__rb;
      rb.S.chat = [{ role: 'user', content: 'Make slides for my conference talk' }, { role: 'assistant', content: a, sources: [], passages: [] }];
      rb.renderChat(); }""", "```slides\n" + json.dumps(deck) + "\n```\n")
    box = page.locator("#chat-log .md-visual-slides")
    expect(box.locator(".sl-th").first).to_be_visible()
    box.locator(".sl-th").nth(1).click()
    expect(box.locator(".sl-th").nth(1)).to_have_class(re.compile(r"\bon\b"))
    if not box.locator(".sl-pfrow").count():
        pytest.fail("the app has no paper figures on slides")
    expect(box.locator(".sl-pfrow button")).to_have_count(2)
    return page


def s_slides_presenter(browser, server, theme):
    """The presenter view in the one window (no second window: as in the Mac and Windows app windows)."""
    page = s_slides(browser, server, theme)
    box = page.locator("#chat-log .md-visual-slides")
    if not box.locator(".sl-presbtn").count():
        pytest.fail("the app has no presenter view")
    page.evaluate("window.open = () => null")
    box.locator(".sl-presbtn").click()
    expect(page.locator(".sl-pv")).to_be_visible()
    return page


def s_settings(browser, server, theme):
    page = _app(browser, server, theme)
    page.evaluate("window.__rbSettings.open()")
    expect(page.locator(".ls-tabs")).to_be_visible()
    return page


def s_settings_backup(browser, server, theme):
    drive = server["vault"].parent / "alignment-backup-drive"
    drive.mkdir(exist_ok=True)
    try:
        _call(server["base"], "PUT", "/api/backup", {"destination": str(drive)})
    except urllib.error.HTTPError as e:
        if e.code == 404:
            pytest.fail("the app has no backup section")
        raise
    page = _app(browser, server, theme)
    page.evaluate("window.__rbSettings.open('backup')")
    expect(page.locator("#ls-backup #bk-now")).to_be_visible()
    return page


def s_settings_project(browser, server, theme, locked=False):
    """Settings, Creations: the project style (static/looks.js). Locked in this page only: its saves to the library
    are held back, so the other states keep a library with no project style."""
    def before(page):
        if not locked:
            return
        page.route("**/api/ui-state", lambda r: r.fulfill(json={"ok": True}) if r.request.method == "PUT" else r.continue_())
        page.add_init_script("""try { localStorage.setItem('rb.projStyle', JSON.stringify({ look: 'paper', target: null, theme: 'nature', locked: true })); } catch (e) {}""")
    page = _app(browser, server, theme, before=before)
    page.evaluate("window.__rbSettings.open('creations')")
    row = page.locator("#ls-creations .lk-proj-row")
    if not page.locator("#ls-creations").count() or not row.count():
        pytest.fail("the app has no project style")
    expect(row.locator(".lk-proj-unlock" if locked else ".lk-proj-use")).to_be_visible()
    row.scroll_into_view_if_needed()
    return page


def s_settings_project_locked(browser, server, theme):
    return s_settings_project(browser, server, theme, locked=True)


def s_paper_items(browser, server, theme):
    """A paper whose PDF has a table, with its Tables and equations section open (static/pdfitems.js)."""
    if "tables" not in server:
        import pdfitems_fixture
        pdf = server["vault"].parent / "tables.pdf"
        try:
            pdfitems_fixture.make_booktabs(pdf)
        except ImportError:
            pytest.skip("reportlab is not installed: no PDF with a table")
        b = "rbalign"
        body = (f"--{b}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"tables.pdf\"\r\n"
                "Content-Type: application/pdf\r\n\r\n").encode() + pdf.read_bytes() + f"\r\n--{b}--\r\n".encode()
        req = urllib.request.Request(server["base"] + "/api/import/pdf", method="POST", data=body,
                                     headers={"Content-Type": f"multipart/form-data; boundary={b}"})
        with urllib.request.urlopen(req, timeout=60) as r:
            server["tables"] = json.load(r)["id"]
    page = _app(browser, server, theme)
    if not page.evaluate("!!window.__rbPdfItems"):
        pytest.fail("the app has no Tables and equations")
    page.evaluate("(id) => window.__rb.openNote(id)", server["tables"])
    sec = page.locator("#panel #pi-sec")
    sec.locator("summary").click()
    expect(sec).to_have_attribute("data-state", "ready", timeout=30_000)
    sec.locator(".pi-tools").first.scroll_into_view_if_needed()
    return page


def s_deep_run(browser, server, theme):
    """The full report of a finished deep research run, with What was examined open (static/novelty.js)."""
    run = {"id": "align1", "kind": "topic", "depth": "thorough", "note_id": "", "status": "done", "online": True, "ai": True, "title": "",
           "idea": "Breathing mode in Hall thrusters", "started_at": "2026-12-03T10:00:00+00:00", "finished_at": "2026-12-03T10:14:00+00:00",
           "examined": 12, "errors": [], "parts": [], "queries": ["breathing mode"], "counts": {"examined": 12, "relevant": 1, "high": 1},
           "report": "## Overview\nAn ionization instability [P1].", "papers": [{"title": "Breathing mode paper", "handle": "P1", "rel": "high", "year": 2012}],
           "coverage": {"funnel": {"found": 12, "from_searches": 12, "screened_by_ai": 12, "relevant": 1, "high": 1, "read_in_full": 0},
                        "sources": ["OpenAlex"], "searches": [{"query": "breathing mode", "source": "OpenAlex", "found": 12, "new": 12, "error": "", "stage": "your searches"}],
                        "rounds": [], "read": [], "unread": []}}
    page = _app(browser, server, theme)
    if not page.evaluate("!!(window.__rbNovelty && window.__rbNovelty.openRun)"):
        pytest.fail("the app has no deep research report")
    page.route("**/api/novelty/runs/align1", lambda r: r.fulfill(json={**run, "running": False, "tokens": 0}))
    page.evaluate("window.__rbNovelty.openRun('align1')")
    cov = page.locator(".nv-sheet details.nv-cov")
    cov.locator("summary").click()
    if not cov.locator(".nv-rec").count():
        pytest.fail("the app has no methods record")
    cov.locator(".nv-rec").scroll_into_view_if_needed()
    return page


def s_cite(browser, server, theme):
    """The Cite list (static/cite.js) with a paper whose details no registry confirmed."""
    if "typed" not in server:
        req = urllib.request.Request(server["base"] + "/api/notes", method="POST", headers={"Content-Type": "application/json"},
                                     data=json.dumps({"type": "paper", "title": "Typed by hand", "authors": ["Gus Gamma"], "year": 2004}).encode())
        with urllib.request.urlopen(req, timeout=30) as r:
            server["typed"] = json.load(r)["id"]
    page = _app(browser, server, theme)
    if not page.evaluate("!!(window.__rbCite && window.__rbCite.open)"):
        pytest.fail("the app has no Cite list")
    page.evaluate("window.__rbCite.open()")
    expect(page.locator("#cite-picker .ct-list li[data-id]").first).to_be_visible()
    if not page.locator("#cite-picker .ct-find").count():
        pytest.fail("the Cite list has no Unconfirmed filter")
    expect(page.locator("#cite-picker .ct-list li[data-meta='unconfirmed'] .ct-look").first).to_be_visible()
    return page


def s_viewer(browser, server, theme):
    if not server["paper"]:
        pytest.skip("reportlab is not installed: no PDF to open in the viewer")
    page = _page(browser, server, theme, path=f"/viewer/{server['paper']}")
    expect(page.locator("#pageTot")).not_to_have_text("of –")
    return page


STATES = {"main": s_main, "chat": s_chat, "chat-research": s_chat_research, "chat-narrow": s_chat_narrow,
          "chat-web": s_chat_web, "chat-web-paper": s_chat_web_paper, "chat-web-320": s_chat_web_320,
          "chat-web-paper-320": s_chat_web_paper_320,
          "chat-waiting": s_chat_waiting, "phone": s_phone, "answer": s_answer, "note": s_note,
          "settings": s_settings, "settings-backup": s_settings_backup, "settings-project": s_settings_project,
          "settings-project-locked": s_settings_project_locked, "viewer": s_viewer, "slides": s_slides, "slides-narrow": s_slides_narrow, "chart": s_chart,
          "slides-780": s_slides_780, "slides-wide": s_slides_wide, "slides-panels": s_slides_panels, "slides-presenter": s_slides_presenter,
          "slides-paperfig": s_slides_paperfig,
          "paper-items": s_paper_items, "deep-run": s_deep_run, "cite": s_cite}


@pytest.mark.parametrize("theme", ["light", "dark"])
@pytest.mark.parametrize("state", list(STATES))
def test_rows_line_up(browser, server, state, theme):
    page = STATES[state](browser, server, theme)
    try:
        wrong = {}
        for st, name, sel, *skip in ROWS:
            if st != state:
                continue
            page.wait_for_timeout(200)  # hover and focus fades are over
            m = page.evaluate(MEASURE, [sel, skip[0] if skip else None, skip[1] if len(skip) > 1 else None])
            if SHOTS and not m.get("missing"):
                Path(SHOTS).mkdir(parents=True, exist_ok=True)
                page.locator(sel).first.screenshot(path=f"{SHOTS}/{browser.engine}-{theme}-{state}-{name.replace(' ', '-').replace(',', '')}.png")
            bad = problems(m)
            if bad:
                wrong[name] = bad
        assert not wrong, f"{browser.engine}, {theme}: " + json.dumps(wrong, indent=1, ensure_ascii=False)
    finally:
        page.context.close()


def test_a_deck_stays_drawn_when_the_library_comes_in(browser, server):
    """A deck drawn before the library was in was built again once it was: its toolbar and slides went away while it
    was drawn once more (test_rows_line_up, on a busy computer: "the row is not on the page"), with what was open."""
    held = []
    page = s_slides(browser, server, "light", before=lambda p: p.route("**/api/graph", lambda r: held.append(r)))
    try:
        assert page.evaluate("window.__rb.S.nodes.size") == 0
        page.evaluate("window.__row = document.querySelector('#chat-log .md-visual-slides .sl-bar'), 1")
        for _ in range(100):
            if held:
                break
            page.wait_for_timeout(100)
        held[0].continue_()
        page.unroute("**/api/graph")
        page.wait_for_function("window.__rb.S.nodes.size > 0")
        page.wait_for_timeout(300)
        assert page.evaluate("window.__row.isConnected"), "the deck was drawn again"
    finally:
        page.context.close()


def test_the_memory_button_keeps_its_icon_and_counts_what_waits(browser, server):
    page = s_chat_waiting(browser, server, "light")
    try:
        b = page.locator("#btn-memory")
        expect(b).to_have_attribute("data-n", "2")
        expect(b.locator("svg")).to_have_count(1)
        assert b.inner_text().strip() == ""
        assert "2" in (b.get_attribute("aria-label") or "")
        box = b.bounding_box()
        assert round(box["width"]) == 32 and round(box["height"]) == 32, box
        assert page.evaluate("getComputedStyle(document.querySelector('#btn-memory'), '::after').content") == '"2"'
    finally:
        page.context.close()


def test_the_check_itself_catches_each_kind_of_fault():
    """problems() on made-up rows: a clean row passes, and each fault is named."""
    def item(name, x, **kw):
        i = {"name": name, "text": "", "w": 32, "h": 32, "cy": 100, "left": x, "right": x + 32, "top": 84, "bottom": 116, "cut": False,
             "icon": {"w": 18, "h": 18, "cy": 100, "left": x + 7, "right": x + 25, "top": 91, "bottom": 109, "stroke": 1.35}}
        i.update(kw)
        return i
    row = {"left": 0, "right": 200, "top": 80, "bottom": 120}
    assert problems({"row": row, "items": [item("a", 0), item("b", 40)]}) == []
    def bad(**kw):
        return " ".join(problems({"row": row, "items": [item("a", 0), item("b", 40, **kw)]}))
    assert "off the row" in bad(cy=140, top=124, bottom=156) and "outside its row" in bad(cy=140, top=124, bottom=156)
    assert "wider than the button" in bad(cut=True, text="Memory")
    assert "no drawn icon" in bad(icon=None)
    assert "font glyph" in bad(icon=None, text="☐")
    assert "icon sizes differ" in bad(icon={"w": 15, "h": 15, "cy": 100, "left": 48, "right": 63, "top": 92, "bottom": 108, "stroke": 1.35})
    assert "stroke weights differ" in bad(icon={"w": 18, "h": 18, "cy": 100, "left": 47, "right": 65, "top": 91, "bottom": 109, "stroke": 1.1})
    assert "icon centre" in bad(icon={"w": 18, "h": 18, "cy": 97, "left": 47, "right": 65, "top": 88, "bottom": 106, "stroke": 1.35})
    assert "clipped" in bad(icon={"w": 40, "h": 18, "cy": 100, "left": 36, "right": 76, "top": 91, "bottom": 109, "stroke": 1.35})
    assert "too small" in bad(w=18, h=18)
    assert "overlaps" in bad(left=20, right=52)
