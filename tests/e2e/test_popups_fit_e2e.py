"""Popups are as tall as their content, up to the room the window gives them, in Chromium and WebKit; and the
chat's few red accents are readable in light and dark.

- "Why are these connected?" (the explanation of a link): with a long explanation it grows to the window (it was
  held to 62% of it, or 580 px), scrolls only inside its body, keeps its title and Close in view, and the two
  titles wrap instead of being cut.
- The hover card on the map shows a paper's whole title (it was cut after three lines).
- The region picker and the attach sheet of the chat: their list grows into the sheet's room (it was held to half
  the window and scrolled with room to spare), titles wrap, the search box and the buttons stay in view, and the
  sheet stays under the top bar and inside the window.
- The AI menu (the agent picker in the top bar) scrolls inside a short window instead of running off it.
- The chat's accents: the title's leading mark, the send button once there is something to send, the chosen
  answer mode's tick and the chosen scope's icon, and a source's underline when pointed at. Each is the app's red,
  at least 3:1 against what it sits on (4.5:1 for the send arrow on the red), and the send button is not red
  with nothing to send.

Run:  python -m pytest -q tests/e2e/test_popups_fit_e2e.py   (RB_SHOT_DIR=<dir> saves screenshots)
"""
from __future__ import annotations

import json
import os
import urllib.request
from pathlib import Path

import pytest

pytest.importorskip("playwright.sync_api")
from playwright.sync_api import expect  # noqa: E402

from rb_testserver import run_server  # noqa: E402

LONG = ("A remarkably long paper title about magnetised plasma sheath formation near biased electrodes in low "
        "temperature discharges, with kinetic simulations and experiments")


def _call(base, method, path, body=None):
    req = urllib.request.Request(base + path, method=method, data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.load(r)


@pytest.fixture(scope="module")
def server(tmp_path_factory):
    vault = tmp_path_factory.mktemp("vault")
    with run_server(vault, log_path=vault.parent / "server.log") as srv:
        ids = [_call(srv.base, "POST", "/api/notes", {"type": "paper", "title": f"{LONG}, part {i}", "year": 2020,
                                                       "authors": ["Ada Lovelace", "B. Person"]})["id"] for i in range(10)]
        _call(srv.base, "POST", "/api/topics", {"name": "A region with a long name about sheaths and probes in plasmas", "members": ids[:6]})
        _call(srv.base, "POST", "/api/topics", {"name": "Second region", "members": ids[6:]})
        for k in range(16):  # more regions than the picker's list has room for
            x = _call(srv.base, "POST", "/api/notes", {"type": "paper", "title": f"Extra paper {k} on ion acoustic waves", "year": 2019})["id"]
            _call(srv.base, "POST", "/api/topics", {"name": f"Region {k} about ion acoustic waves and probes", "members": [x]})
        yield {"base": srv.base, "ids": ids}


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


def _wait(page, js, timeout=20_000):
    """Poll page.evaluate (WebKit may refuse wait_for_function's eval under the app's CSP)."""
    for _ in range(timeout // 100):
        if page.evaluate(js):
            return
        page.wait_for_timeout(100)
    raise AssertionError(f"timed out waiting for {js}")


def _app(browser, server, w, h, theme="light"):
    c = browser.new_context(viewport={"width": w, "height": h}, color_scheme=theme, bypass_csp=True)
    c.set_default_timeout(20_000)
    c.route("**/*", lambda r: r.continue_() if r.request.url.startswith((server["base"], "data:", "blob:")) else r.abort())
    page = c.new_page()
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.errors = errors
    page.goto(server["base"] + "/")
    _wait(page, "!!(window.__rb && window.__rb.S && window.__rb.S.nodes.size >= 26 && window.__rb.fg)")
    return page


def _shot(page, name):
    d = os.environ.get("RB_SHOT_DIR")
    if d:
        Path(d).mkdir(parents=True, exist_ok=True)
        page.screenshot(path=str(Path(d) / f"popup-{name}.png"))


BOX = """(el) => { const r = el.getBoundingClientRect(), cs = getComputedStyle(el);
  return { top: r.top, bottom: r.bottom, left: r.left, right: r.right, h: r.height, sh: el.scrollHeight, ch: el.clientHeight,
           oy: cs.overflowY, vw: innerWidth, vh: innerHeight }; }"""
# text meant to be read that is cut with an ellipsis (wider than its box) or clamped
CUT = """(el) => [...el.querySelectorAll('*')].filter((d) => { const c = getComputedStyle(d);
  return (c.textOverflow === 'ellipsis' && d.scrollWidth > d.clientWidth + 1); }).map((d) => d.textContent.slice(0, 50))"""


def _inside(m, name, top=0):
    assert m["top"] >= top - 0.5 and m["left"] >= -0.5 and m["bottom"] <= m["vh"] + 0.5 and m["right"] <= m["vw"] + 0.5, f"{name} runs off the window: {m}"


@pytest.mark.parametrize("size", [(1440, 900), (1100, 700), (390, 844)])
def test_the_explanation_of_a_link_grows_to_the_window(browser, server, size):
    page = _app(browser, server, *size)
    page.evaluate("""() => { const box = document.getElementById('explain'); box.hidden = false;
      document.getElementById('explain-pair').innerHTML = '<button type=button><span class=t>' + 'A long paper title '.repeat(12) + '</span></button>';
      document.getElementById('explain-body').replaceChildren(window.__rb.mdEl(Array.from({length: 12}, (_, i) =>
        'Paragraph ' + i + ': they share a method and measure the same sheath. '.repeat(5)).join('\\n\\n'))); }""")
    box = page.locator("#explain")
    page.wait_for_timeout(150)
    _shot(page, f"explain-{size[0]}")
    m, body = box.evaluate(BOX), page.locator("#explain-body").evaluate(BOX)
    topbar = page.evaluate("document.getElementById('topbar').getBoundingClientRect().bottom")
    _inside(m, "the explanation", topbar)
    # as tall as the room between the top bar and its place over the legend, within a small margin
    assert m["h"] >= m["vh"] - topbar - 64 - (60 if size[0] < 700 else 0) - 2, f"the explanation is shorter than the window allows: {m}"
    assert body["sh"] > body["ch"] and body["oy"] in ("auto", "scroll"), body  # the long text scrolls in the body
    assert m["sh"] <= m["ch"] + 1, f"the box itself is cut: {m}"
    expect(page.locator("#explain .explain-title")).to_be_in_viewport()
    expect(page.locator("#btn-explain-close, #explain .explain-head button").last).to_be_in_viewport()
    assert box.evaluate(CUT) == [], "a title in the explanation is cut short"
    assert not page.errors, page.errors
    page.context.close()


def test_the_hover_card_shows_the_whole_title(browser, server):
    page = _app(browser, server, 1440, 900)
    nid = server["ids"][3]
    page.wait_for_timeout(600)  # the map settles
    shown = f"window.__rb.cards.some((c) => c.id === {json.dumps(nid)} && c.p >= 1)"
    for _ in range(40):  # on a slow machine the map is still settling: point at where the dot is now, until its card is up
        pt = page.evaluate("""(id) => { const rb = window.__rb, n = rb.S.nodes.get(id), s = rb.fg.graph2ScreenCoords(n.x, n.y),
          g = document.querySelector('#graph canvas').getBoundingClientRect(); return [s.x + g.left, s.y + g.top]; }""", nid)
        page.mouse.move(pt[0] + 1, pt[1] + 1)
        page.mouse.move(pt[0], pt[1])
        page.wait_for_timeout(500)
        if page.evaluate(shown):
            break
    _wait(page, shown)
    _shot(page, "hover-card")
    card = page.evaluate("(id) => window.__rb.S.nodes.get(id).__card", nid)
    assert " ".join(card["lines"]) == f"{LONG}, part 3", card["lines"]
    assert not any(line.endswith("…") for line in card["lines"]), card["lines"]
    assert len(card["lines"]) > 3
    page.context.close()


def _chat(page, paper=None):
    if paper:
        page.evaluate("(id) => window.__rb.openNote(id)", paper)
    page.evaluate("document.querySelector('#btn-chat').click()")
    expect(page.locator("#chat .cmp-scope")).to_be_visible()


@pytest.mark.parametrize("size", [(1440, 900), (1100, 700)])
def test_the_region_picker_and_the_attach_sheet_use_the_room_they_have(browser, server, size):
    page = _app(browser, server, *size)
    _chat(page)
    topbar = page.evaluate("document.getElementById('topbar').getBoundingClientRect().bottom")
    # the region picker
    page.evaluate("document.querySelector('#chat .cmp-scope').click()")
    page.locator(".cmp-scope-menu .chat-modes button", has_text="Regions").click()
    sheet = page.locator(".tp-sheet")
    expect(sheet).to_be_visible()
    page.wait_for_timeout(150)
    _shot(page, f"regions-{size[0]}")
    m, lst = sheet.evaluate(BOX), sheet.locator(".tp-list").evaluate(BOX)
    _inside(m, "the region picker", topbar)
    assert lst["sh"] > lst["ch"], "the test needs more regions than fit"
    mh = sheet.evaluate("(e) => parseFloat(getComputedStyle(e).maxHeight)")
    assert m["h"] >= mh - 2, f"the region list scrolls while the sheet has room: {m} (max {mh})"
    assert m["sh"] <= m["ch"] + 1, f"the sheet itself scrolls: {m}"
    for b in ("Cancel",):
        expect(sheet.get_by_role("button", name=b)).to_be_in_viewport()
    page.keyboard.press("Escape")
    expect(sheet).to_have_count(0)
    # the attach sheet (a General chat)
    page.evaluate("document.querySelector('#chat .cmp-scope').click()")
    page.locator(".cmp-scope-menu .chat-modes button", has_text="General").click()
    page.evaluate("document.querySelector('#cs-attach').click()")
    sheet = page.locator(".ca-sheet")
    expect(sheet.locator(".ca-row").first).to_be_visible()
    page.wait_for_timeout(300)
    _shot(page, f"attach-{size[0]}")
    m = sheet.evaluate(BOX)
    _inside(m, "the attach sheet", topbar)
    expect(sheet.locator(".ca-q")).to_be_in_viewport()
    expect(sheet.get_by_role("button", name="Done")).to_be_in_viewport()
    assert m["sh"] <= m["ch"] + 1, f"the sheet itself scrolls: {m}"
    assert sheet.evaluate(CUT) == [], "a title in the attach sheet is cut short"
    assert not page.errors, page.errors
    page.context.close()


def test_the_ai_menu_scrolls_in_a_short_window(browser, server):
    page = _app(browser, server, 1024, 420)
    _wait(page, "!!document.querySelector('#status')")
    page.evaluate("document.querySelector('#status').click()")
    menu = page.locator(".agent-menu")
    expect(menu).to_be_visible()
    page.wait_for_timeout(300)
    m = menu.evaluate(BOX)
    _inside(m, "the AI menu")
    if m["sh"] > m["ch"] + 1:
        assert m["oy"] in ("auto", "scroll"), m
    page.context.close()


# ---------------------------------------------------------------- the chat's red accents
COLORS = """(sel) => {
  const parse = (s) => { const m = s.match(/rgba?\\(([^)]+)\\)/); if (m) { const p = m[1].split(/[ ,\\/]+/).filter(Boolean).map(Number); return [p[0], p[1], p[2], p.length > 3 ? p[3] : 1]; }
    const c = s.match(/color\\(srgb ([^)]+)\\)/); if (c) { const p = c[1].split(/[ \\/]+/).filter(Boolean).map(Number); return [p[0] * 255, p[1] * 255, p[2] * 255, p.length > 3 ? p[3] : 1]; }
    return [0, 0, 0, 0]; };
  const over = (top, under) => { const a = top[3]; return [0, 1, 2].map((i) => top[i] * a + under[i] * (1 - a)).concat(1); };
  // what an element sits on: its own and its ancestors' backgrounds, composited down to an opaque one
  const ground = (el) => { const layers = []; for (let e = el; e; e = e.parentElement) { const c = parse(getComputedStyle(e).backgroundColor); if (c[3] > 0) layers.push(c); if (c[3] >= 1) break; }
    let col = [255, 255, 255, 1]; for (let i = layers.length - 1; i >= 0; i--) col = over(layers[i], col); return col; };
  const lum = (c) => { const f = (v) => { v /= 255; return v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4; }; return 0.2126 * f(c[0]) + 0.7152 * f(c[1]) + 0.0722 * f(c[2]); };
  const ratio = (a, b) => { const x = lum(a), y = lum(b); return (Math.max(x, y) + 0.05) / (Math.min(x, y) + 0.05); };
  const red = parse(getComputedStyle(document.documentElement).getPropertyValue('--red').trim().replace(/^#(..)(..)(..)$/, (_, r, g, b) => `rgb(${parseInt(r, 16)}, ${parseInt(g, 16)}, ${parseInt(b, 16)})`));
  const same = (a, b) => a.slice(0, 3).every((v, i) => Math.abs(v - b[i]) < 2);
  const q = (s) => document.querySelector(s);
  const out = {};
  { const head = q('#chat .chat-head'), c = parse(getComputedStyle(head, '::before').backgroundColor); out.title = { red: same(c, red), ratio: ratio(c, ground(head)) }; }
  { const b = q('#btn-chat-send'), cs = getComputedStyle(b), bg = parse(cs.backgroundColor); out.send = { red: same(bg, red), icon: ratio(parse(cs.color), bg), edge: ratio(bg, ground(b.parentElement)) }; }
  { const b = q('#chat .cmp-mode-menu .rs-seg button[aria-pressed="true"]'); if (b && b.offsetParent) { const c = parse(getComputedStyle(b, '::before').borderLeftColor); out.mode = { red: same(c, red), ratio: ratio(c, ground(b)) }; } }
  { const i = q('#chat .cmp-scope-menu .chat-modes button.on .cmp-scope-item-ic'); if (i && i.offsetParent) { const c = parse(getComputedStyle(i).color); out.scope = { red: same(c, red), ratio: ratio(c, ground(i)) }; } }
  { const t = q('#chat-log .src:hover .t'); if (t) { const c = parse(getComputedStyle(t).textDecorationColor); out.source = { red: same(c, red), ratio: ratio(c, ground(t)) }; } }
  { const u = q('#chat-log .msg.user .msg-body'); if (u) { const cs = getComputedStyle(u), bg = ground(u), plain = ground(q('#chat-log')); out.mine = { tinted: bg[0] - bg[2] > plain[0] - plain[2] + 8, text: ratio(parse(cs.color), bg) }; } }
  const e = q('#chat-log .msg.error .msg-body'); if (e) out.error = getComputedStyle(e).backgroundColor;
  return out; }"""


@pytest.mark.parametrize("theme", ["light", "dark"])
def test_the_chats_red_accents_are_few_and_readable(browser, server, theme):
    page = _app(browser, server, 1280, 860, theme)
    ids = server["ids"]
    _chat(page)
    page.evaluate("""(ids) => { const rb = window.__rb; rb.S.chat = [{ role: 'user', content: 'How does the sheath scale with the bias?' },
      { role: 'assistant', content: 'As the Child law predicts [[' + ids[0] + ']].', sources: ids.slice(0, 3).map((id, i) => ({ id, title: 'Source ' + i, score: .8 })), passages: [] }];
      rb.renderChat(); }""", ids)
    page.locator("#chat-log .sources > summary").first.click()
    expect(page.locator("#chat-log .src").first).to_be_visible()
    c = page.evaluate(COLORS)
    assert c["title"]["red"] and c["title"]["ratio"] >= 3, c
    assert not c["send"]["red"], "the send button is red with nothing to send"
    assert c["mine"]["tinted"] and c["mine"]["text"] >= 7, c  # seen at rest: what you wrote sits on a red wash
    page.locator("#chat-input").fill("And for a magnetised plasma?")
    page.locator("#chat-log .src").first.hover()
    for _ in range(30):  # the button's colour eases in (and waits for the AI's status, like every needs-claude button)
        c = page.evaluate(COLORS)
        if c["send"]["red"]:
            break
        page.wait_for_timeout(100)
    assert c["send"]["red"] and c["send"]["icon"] >= 4.5 and c["send"]["edge"] >= 3, c
    assert c["source"]["red"] and c["source"]["ratio"] >= 3, c
    page.evaluate("document.querySelector('#chat .cmp-mode').click()")
    expect(page.locator("#chat .cmp-mode-menu")).to_be_visible()
    c = page.evaluate(COLORS)
    assert c["mode"]["red"] and c["mode"]["ratio"] >= 3, c
    _shot(page, f"chat-accents-mode-{theme}")
    page.keyboard.press("Escape")
    page.evaluate("document.querySelector('#chat .cmp-scope').click()")
    expect(page.locator("#chat .cmp-scope-menu")).to_be_visible()
    c = page.evaluate(COLORS)
    assert c["scope"]["red"] and c["scope"]["ratio"] >= 3, c
    _shot(page, f"chat-accents-scope-{theme}")
    assert not page.errors, page.errors
    page.context.close()


def test_the_chat_shows_a_turning_mark_while_the_ai_reads_and_writes(browser, server):
    """The mark is a living ferrofluid hub (7 beads + liquid threads) that moves continuously without resetting across
    redraws; and a message with a code block gets the chat's whole width."""
    page = _app(browser, server, 1280, 860, "light")
    _chat(page)
    page.evaluate("""() => { const rb = window.__rb; rb.S.chat = [
      { role: 'user', content: 'Run this:\\n```python\\nresult = some_function_with_a_long_name(argument_one, argument_two, argument_three)\\n```' },
      { role: 'assistant', content: 'Ok.' }, { role: 'user', content: 'How does the sheath scale with the bias?' },
      { role: 'assistant', pending: true, start: Date.now() }]; rb.renderChat(); }""")
    mark = page.locator("#chat-log .working.thinking .think")
    expect(mark).to_be_visible()
    expect(mark.locator("ellipse")).to_have_count(7)
    expect(mark.locator("path")).to_have_count(1)
    snap1 = page.evaluate("""() => ({
      d: document.querySelector('#chat-log .think path').getAttribute('d') || '',
      tr: [...document.querySelectorAll('#chat-log .think ellipse')].map((e) => e.getAttribute('transform') || ''),
      op: [...document.querySelectorAll('#chat-log .think ellipse')].map((e) => +getComputedStyle(e).opacity),
    })""")
    assert snap1["d"] and all(v > 0.99 for v in snap1["op"]), snap1
    page.wait_for_timeout(350)
    snap2 = page.evaluate("""() => ({
      d: document.querySelector('#chat-log .think path').getAttribute('d') || '',
      tr: [...document.querySelectorAll('#chat-log .think ellipse')].map((e) => e.getAttribute('transform') || ''),
    })""")
    assert snap2["d"] != snap1["d"] and snap2["tr"] != snap1["tr"], (snap1, snap2)
    page.evaluate("() => { const rb = window.__rb; const m = rb.S.chat[rb.S.chat.length - 1]; m.live = 'The sheath grows'; rb.renderChat(); }")
    expect(page.locator("#chat-log .machine.streaming .machine-head .think")).to_be_visible()
    w = page.evaluate("""() => { const u = [...document.querySelectorAll('#chat-log .msg.user')].map((e) => e.getBoundingClientRect().width), log = document.querySelector('#chat-log');
      const cs = getComputedStyle(log); return { code: u[0], plain: u[1], room: log.clientWidth - parseFloat(cs.paddingLeft) - parseFloat(cs.paddingRight) }; }""")
    assert w["code"] >= w["room"] - 2 and w["plain"] <= w["room"] * 0.87, w
    over = page.evaluate("[...document.querySelectorAll('#chat-log .msg.user .msg-body')].map((b) => b.scrollWidth - b.clientWidth)")
    assert max(over) <= 1, over
    assert not page.errors, page.errors
    page.context.close()
