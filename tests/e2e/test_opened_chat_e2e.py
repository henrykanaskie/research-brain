"""What a chat may do by itself when it is opened: it can be an old one, or have come with somebody's library zip
(static/blocks.js, visuals.js, pages.js). Nothing in it goes to the AI until you press its button; only the blocks of an
answer just written in this window are fixed by themselves, once. Fake AI, no network."""
import base64
import json
import time
import urllib.request

import pytest

playwright_api = pytest.importorskip("playwright.sync_api")
from playwright.sync_api import TimeoutError as PlaywrightTimeoutError, expect, sync_playwright  # noqa: E402

from rb_testserver import run_server  # noqa: E402

BROKEN = {  # one of every kind of block that is drawn, each with a mistake
    "chart": '{"type": "line", "data": [',
    "diagram": '{"nodes": [',
    "slides": '{"slides": [',
    "mermaid": "flowchart TD\n A --> --> B[",
    "svg": '<svg xmlns="http://www.w3.org/2000/svg"><g></svg>',
    "explore": '{"f": ',
    "page": "<!doctype html><html><body><p>before</p><script>undefinedFn()</script></body></html>",
}

MARKS = "Object.keys(localStorage).filter((k) => k.startsWith('rbmark.'))"   # what is being drawn, or never ended (static/blocks.js hang)


@pytest.fixture(scope="module")
def srv(tmp_path_factory):
    with run_server(tmp_path_factory.mktemp("opened") / "vault", env={"RB_WATCH": "0", "RB_CITES_ON_IMPORT": "0"}) as s:
        req = urllib.request.Request(s.base + "/api/notes", method="POST", headers={"Content-Type": "application/json"},
                                     data=json.dumps({"type": "note", "title": "Sheaths", "body": "Line ratios."}).encode())
        urllib.request.urlopen(req, timeout=30).close()
        yield s


@pytest.fixture(scope="module", params=["chromium", "webkit"])
def engine(request):
    with sync_playwright() as pw:
        try:
            b = getattr(pw, request.param).launch()
        except Exception as e:  # noqa: BLE001
            pytest.skip(f"no {request.param} for Playwright: {str(e).splitlines()[0]}")
        yield b
        b.close()


@pytest.fixture()
def page(engine, srv):
    ctx = engine.new_context(viewport={"width": 1300, "height": 900}, service_workers="block", bypass_csp=True)
    ctx.set_default_timeout(20_000)
    p = ctx.new_page()
    p.asked = []

    def answer(route):
        p.asked.append(route.request.post_data_json)
        route.fulfill(json={"src": getattr(p, "gives", "")})
    p.route("**/api/blocks/repair", answer)
    p.route("**/api/blocks/polish", lambda r: (p.asked.append("polish"), r.fulfill(status=409, json={"detail": "no"}))
            if r.request.method == "POST" else r.fulfill(json={"auto": True, "agent": "x"}))
    saves = set()
    p.on("request", lambda r: saves.add(r) if r.method != "GET" and "/api/chats/" in r.url else None)
    for done in ("requestfinished", "requestfailed"):
        p.on(done, saves.discard)
    _open(p, srv)
    yield p
    until = time.monotonic() + 15  # (a save on its way as the window closes brought its conversation back in the next test)
    while saves and not p.is_closed() and time.monotonic() < until:
        p.wait_for_timeout(50)
    ctx.close()


def _open(p, srv):
    p.goto(srv.base + "/")
    p.wait_for_function("window.__rb && window.__rb.S && window.RBBlocks && window.RBBlocks.get('page')")
    p.evaluate("() => { if (document.querySelector('#chat').hidden) document.querySelector('#btn-chat').click(); }")


def _show(p, md):
    p.evaluate("""(md) => { const rb = window.__rb; rb.S.chat = [{ role: 'user', content: 'q' }, { role: 'assistant', content: md }];
      rb.renderChat(); }""", md)


def _blocks(kinds):
    return "\n\n".join(f"```{lang}\n{src}\n```" for lang, src in kinds)


def test_opening_a_chat_sends_none_of_its_broken_blocks_to_the_ai(page):
    """Every block that can't be drawn used to go to the AI as soon as it was on the screen: a chat of 150 was 150
    requests, each time it was opened in a new window."""
    _show(page, _blocks([*BROKEN.items(), *((k, f"{v} {i}") for i in range(4) for k, v in BROKEN.items() if k != "page")]))
    fix = page.locator("#chat-log").get_by_role("button", name="Fix it")
    expect(fix).to_have_count(len(BROKEN) + 4 * (len(BROKEN) - 1), timeout=30_000)
    page.evaluate("window.dispatchEvent(new CustomEvent('rb:ai-done'))")   # an answer elsewhere has just ended
    page.wait_for_timeout(1500)
    assert page.asked == []
    # one click, one request
    page.gives = "flowchart TD\n A --> B"
    box = page.locator("#chat-log .md-visual").nth(list(BROKEN).index("mermaid"))
    box.get_by_role("button", name="Fix it").click()
    expect(box.locator(".md-visual-fig svg")).to_be_visible()
    assert len(page.asked) == 1 and page.asked[0]["asked"] is True and page.asked[0]["lang"] == "mermaid"


def test_an_answer_just_written_is_fixed_once_and_what_the_ai_gave_is_not_sent_again(page):
    """A page that fails again after it was fixed used to be sent again, without end."""
    page.gives = BROKEN["page"].replace("before", "after")
    md = _blocks([("page", BROKEN["page"]), ("chart", BROKEN["chart"])])
    page.evaluate("localStorage.setItem('rb.chatMode', JSON.stringify('quick'))")
    q = "Make it FAKE-ANSWER:" + base64.urlsafe_b64encode(md.encode()).decode()
    page.locator("#chat-input").fill(q)
    page.locator("#chat-input").press("Enter")
    expect(page.locator("#chat-log .pg-err").get_by_role("button", name="Fix it")).to_be_visible(timeout=40_000)
    page.wait_for_timeout(6000)  # past the moment a polish goes out
    fixes = [a for a in page.asked if a != "polish"]  # (a figure just written may be polished once too: static/harness.js)
    assert sorted(a["lang"] for a in fixes) == ["chart", "page"], [a["lang"] for a in fixes]
    assert not any(a["asked"] for a in fixes)
    assert page.asked.count("polish") <= 2, page.asked  # once each


def test_a_picture_in_an_answer_asks_the_app_for_nothing_but_pictures(page, srv):
    """A picture is asked for as soon as it is shown: one with the address of a search or an export did that."""
    sent = []
    page.on("request", lambda r: sent.append(r.url.replace(srv.base, "")) if "/api/" in r.url or "/attachments/" in r.url else None)
    _show(page, "![one](/api/references/lineage?doi=10.1/secret) ![two](/static/../api/vault/export) ![three](/%61pi/vault/export)"
                " ![mine](/attachments/none.png) done")
    expect(page.locator("#chat-log .msg.assistant").last).to_contain_text("done")
    page.wait_for_timeout(700)
    assert not [u for u in sent if "lineage" in u or "vault" in u], sent
    assert any("/attachments/none.png" in u for u in sent)
    assert page.locator("#chat-log .msg.assistant img").count() == 1
    # and the server says no by itself, whatever makes the picture, in both engines
    tried = page.evaluate("""async () => { const seen = [];
      for (const u of ['/api/status', '/static/icons/favicon-32.png']) seen.push(await new Promise((r) => { const i = new Image(); i.onload = () => r('shown'); i.onerror = () => r('no'); i.src = u + '?x=1'; }));
      return seen; }""")
    assert tried == ["no", "shown"]


def test_the_server_refuses_what_a_picture_asks_for(page, srv):
    with page.expect_response(lambda r: "/api/status?picture" in r.url) as got:
        page.evaluate("() => { const i = new Image(); i.src = '/api/status?picture'; document.body.append(i); }")
    assert got.value.status == 403


def test_an_explorer_block_draws_and_follows_its_slider(page):
    """It was drawn as "Couldn't draw this": its draw waited for a place to draw in, which no block is given."""
    _show(page, _blocks([("explore", json.dumps({"title": "Debye length", "equation": "\\lambda_D", "params": [
        {"id": "T", "label": "Te", "min": 1, "max": 9, "step": 1, "value": 2, "unit": "eV"}], "x": {"id": "n", "label": "n", "min": 1, "max": 10},
        "curves": [{"label": "length", "expr": "exp(-n/T)"}], "readout": [{"label": "twice T", "expr": "2*T"}]}))]))
    box = page.locator("#chat-log .md-visual")
    expect(box.locator(".rb-exp-svg path").first).to_be_attached()
    expect(box.locator(".rb-exp-ro b")).to_have_text("4")
    # (dragged and read at once: a chat just opened is drawn once more when the look of its figures has loaded)
    before, reads, after = box.evaluate("""(b) => { const line = () => b.querySelector('.rb-exp-svg path').getAttribute('d'), was = line(), e = b.querySelector('input[type=range]');
      e.value = '5'; e.dispatchEvent(new Event('input', { bubbles: true })); return [was, b.querySelector('.rb-exp-ro b').textContent, line()]; }""")
    assert reads == "10" and after != before
    assert page.asked == []


# ---------------------------------------------------------------- drawings that never end
def _uses(depth, times):
    groups = "".join(f'<g id="a{i}">' + f'<use href="#a{i - 1}"/>' * times + "</g>" for i in range(1, depth))
    return ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100"><defs><g id="a0"><rect width="9" height="9"/></g>'
            f'{groups}</defs><use href="#a{depth - 1}"/></svg>')


MARKERS = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100"><style>.w { marker-mid: url(#m9) }</style><defs>' + "".join(
    f'<marker id="m{i}" markerWidth="9" markerHeight="9"><path d="M0 0{" L1 1 L0 0" * 10}" marker-mid="url(#m{i - 1})"/></marker>'
    for i in range(1, 10)) + '</defs><path class="w" d="M0 0 L1 1 L2 2 L3 3"/></svg>')
GANTT = "gantt\ndateFormat YYYY-MM-DD\n{}\naxisFormat %Y-%m-%d\nsection A\nT :a1, {}, {}"
VL = {"$schema": "https://vega.github.io/schema/vega-lite/v6.json", "mark": "line",
      "encoding": {"x": {"field": "x", "type": "quantitative"}, "y": {"field": "x", "type": "quantitative"}}}
ENDLESS = {   # a few hundred characters each, and each froze the window for minutes or for good; what it says now
    "gantt ticks": (_blocks([("mermaid", GANTT.format("tickInterval 1millisecond", "0001-01-01", "9999-12-31"))]), ""),
    "gantt ticks twice": (_blocks([("mermaid", GANTT.format("tickInterval 1000month\ntickInterval 1second", "0001-01-01", "9999-12-31"))]), ""),
    "gantt settings": (_blocks([("mermaid", '%%{init: {"gantt": {"tickInterval": "1second"}}}%%\n' + GANTT.format("", "0001-01-01", "9999-12-31"))]), ""),
    "gantt excludes": (_blocks([("mermaid", GANTT.format("excludes weekends", "0001-01-01", "3000000d"))]), "Couldn’t draw this diagram"),
    "use": (_blocks([("svg", _uses(9, 10))]), "repeats its own parts"),
    "markers": (_blocks([("svg", MARKERS)]), "repeats its own parts"),
    "style sheet": (_blocks([("svg", _uses(2, 2).replace("<defs>", "<style>" + "a " * 200_000 + "</style><defs>"))]), ""),
    "chain": (_blocks([("svg", _uses(20_000, 1))]), ""),
    "ticks": (_blocks([("chart", json.dumps({**VL, "data": {"values": [{"x": 0}, {"x": 1e9}]}, "encoding": {
        **VL["encoding"], "x": {"field": "x", "type": "quantitative", "axis": {"tickCount": 1e8}}}}))]), ""),
    "sequence": (_blocks([("chart", json.dumps({**VL, "data": {"sequence": {"start": 0, "stop": 1e10, "as": "x"}}}))]), "more than a million rows"),
    "sequence in words": (_blocks([("chart", json.dumps({**VL, "data": {"sequence": {"start": 0, "stop": "1e10", "as": "x"}}}))]), "more than a million rows"),
    "diagram line": (_blocks([("mermaid", "flowchart LR\n A" + "\t" * 6_000 + "x!")]), "Couldn’t draw this diagram"),
    "selectors": (_blocks([("svg", '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 9 9"><style>' + "".join(
        f"g:has(~ g:nth-last-child({i}n) i){{fill:url(#x)}}" for i in range(2, 202)) + '</style><g id="x"/>' + "<g/>" * 5000 + "</svg>")]), "repeats its own parts"),
    "stars": ("*" * 60_000 + "z", ""),
    "emphasis": ("*a " * 20_000, ""),
    "formulas": ("\\(" * 100_000, ""),
    "slides formulas": (_blocks([("slides", json.dumps({"title": "Talk", "slides": [{"title": "One", "bullets": ["\\(" * 90_000]}]}))]), ""),
    "page numbers": ("([[a]] " + "1." * 29 + "! [[b]])", ""),
    "macros": ("$$\\def\\a{" + "x" * 8000 + "}" + "\\a" * 900 + "$$", ""),
    "doubling": ("$$\\def\\a{xxxxxxxx}" + "\\edef\\a{\\a\\a}" * 40 + "\\a$$", ""),
}


@pytest.mark.parametrize("what", list(ENDLESS))
def test_a_small_block_that_asks_for_too_much_does_not_freeze_the_app(page, what):
    md, says = ENDLESS[what]
    _show(page, md + "\n\nEND")
    log = page.locator("#chat-log .msg.assistant")
    expect(log).to_contain_text("END", timeout=15_000)
    expect(log.locator(".md-visual-wait")).to_have_count(0, timeout=15_000)
    if says:
        expect(log.locator(".md-visual-err")).to_contain_text(says)
    elif what in ("gantt ticks", "gantt ticks twice", "gantt settings", "ticks"):
        expect(log.locator(".md-visual-fig svg").first).to_be_attached()
    assert log.get_attribute("class", timeout=8000)   # the app still answers


def test_ordinary_figures_keep_what_they_ask_for(page):
    """A Gantt chart's weekly ticks and days left out, an SVG that uses its parts again, macros in a formula."""
    svg = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100"><style>path { marker-end: url(#tip) }</style><defs>'
           '<marker id="tip" markerWidth="4" markerHeight="4"><path d="M0 0L4 2L0 4z"/></marker><g id="cell"><rect width="4" height="4"/></g></defs>'
           + "".join(f'<use href="#cell" x="{5 * i}"/><path d="M0 {i}L50 {i}"/>' for i in range(20)) + "</svg>")
    _show(page, _blocks([("mermaid", GANTT.format("tickInterval 1week\nexcludes weekends", "2026-01-05", "40d")), ("svg", svg)])
          + "\n\n$$\\newcommand{\\vb}[1]{\\mathbf{#1}} \\vb{E} = -\\nabla\\phi$$")
    expect(page.locator("#chat-log .md-visual-svg img")).to_be_visible()
    gantt = page.locator("#chat-log .md-visual-mermaid .md-visual-fig svg")
    expect(gantt).to_be_visible()
    days = gantt.locator(".grid .tick text").all_text_contents()
    assert 7 <= len(days) <= 9 and "2026-01-11" in days, days
    assert page.locator("#chat-log .katex-error, #chat-log .md-visual-err").count() == 0


HANGS = {   # how each kind is made to hang here (whatever makes one hang, the caps above can't know them all)
    "chart": ("chart", json.dumps({"kind": "bar", "data": [{"k": "A", "v": 5}], "x": "k", "y": "v"}), "window.RBBlocks.get('chart').draw = LOOP"),
    "diagram": ("diagram", '{"nodes": [{"id": "a", "label": "A"}, {"id": "b", "label": "B"}], "edges": [{"from": "a", "to": "b"}]}',
                "window.RBBlocks.get('diagram').draw = LOOP"),
    "explore": ("explore", '{"params": [], "x": {"id": "x", "min": 0, "max": 1}, "curves": [{"label": "a", "expr": "x"}]}',
                "window.RBBlocks.get('explore').draw = LOOP"),
    "mermaid": ("mermaid", "pie\n \"a\" : 3\n \"b\" : 5", "window.mermaid = { initialize() {}, parse: async () => true, render: LOOP }"),
    "text": (None, "**Long.** $x^2$ " + "words and " * 120, "window.katex.renderToString = LOOP"),
    # what is done before anything is drawn: the check of an SVG, what a kind fetches first, the reading of a diagram's
    # code, and what the chat does with an answer besides its text
    "svg check": ("svg", _uses(2, 3), "DOMParser.prototype.parseFromString = LOOP"),
    "chart fetch": ("chart", json.dumps({"kind": "bar", "data": [{"k": "B", "v": 5}], "x": "k", "y": "v"}), "window.RBBlocks.get('chart').ready = LOOP"),
    "mermaid reading": ("mermaid", "flowchart TD\n A --> B", "window.RBFigures.fromMermaid = LOOP"),
    "message": (None, "**Long.** $y^2$ " + "words and " * 120, "window.RBVisuals.draw = LOOP"),
}


@pytest.mark.parametrize("kind", list(HANGS))
def test_a_drawing_that_hung_the_app_waits_for_a_click(page, srv, kind):
    lang, src, breaks = HANGS[kind]
    md = f"```{lang}\n{src}\n```" if lang else src
    deck = "```slides\n" + json.dumps({"title": "Talk", "slides": [{"title": "One", "bullets": ["a"]}]}) + "\n```\n\n"
    page.route("**/api/slides/preview", lambda r: None)   # still waiting for the server when the other one hangs
    p = page.context.new_page()
    p.set_default_timeout(20_000)
    p.goto(srv.base + "/static/icons/favicon-32.png")
    page.evaluate(breaks.replace("LOOP", "() => { localStorage.setItem('hung', '1'); for (;;) {} }") + "; 0")   # (a function given back would be called)
    page.evaluate("(md) => { setTimeout(() => { const rb = window.__rb; rb.S.chat = [{ role: 'user', content: 'q' }, { role: 'assistant', content: md }]; rb.renderChat(); }, 50); }", deck + md)
    for _ in range(300):
        if p.evaluate("localStorage.getItem('hung')"):
            break
        time.sleep(0.1)
    time.sleep(2.1)   # (a younger mark is a window at it right now)
    with pytest.raises(PlaywrightTimeoutError):   # it does hang
        page.locator("#chat").get_attribute("id", timeout=1000)
    _open(p, srv)
    other = "```svg\n" + _uses(2, 2) + "\n```"
    _show(p, deck + md + "\n\n" + other)
    off = p.locator("#chat-log .md-visual-held, #chat-log .le-held")
    expect(off).to_have_count(1)
    expect(off).to_contain_text("did not finish drawing last time")
    expect(p.locator("#chat-log .md-visual-slides .sl-slide").first).to_be_attached()
    if lang:   # (the text held whole: the figure in it is among what it shows as written)
        expect(p.locator("#chat-log .md-visual-svg img")).to_be_visible()
    off.get_by_role("button", name="Draw it").click()
    drawn = p.locator("#chat-log .katex" if not lang else "#chat-log .md-visual-fig svg" if kind == "mermaid reading" else   # (drawn as a diagram)
                      f"#chat-log .md-visual-{lang} .md-visual-fig " + ("img" if lang == "svg" else "svg")).first
    expect(drawn).to_be_visible()
    expect(off).to_have_count(0)
    p.wait_for_function("(k) => !localStorage.getItem('rbmark.' + k)",
                        arg=p.evaluate("([l, s]) => window.RBBlocks.hang.keyOf(l, s)", [lang or "text", src]))
    q = p.context.new_page()   # it did end: drawn by itself again
    _open(q, srv)
    _show(q, md)
    expect(q.locator("#chat-log .katex" if not lang else "#chat-log .md-visual-fig " + ("img" if lang == "svg" else "svg")).first).to_be_visible()


def test_closing_the_window_in_the_middle_of_a_drawing_is_no_hang(page, srv):
    lang, src, _ = HANGS["chart"]
    page.evaluate("window.RBBlocks.get('chart').draw = () => { window.atIt = true; return new Promise(() => {}); }; 0")   # still at it
    _show(page, _blocks([(lang, src)]))
    page.wait_for_function("window.atIt")   # (what it fetches first is marked too, for a moment)
    assert page.evaluate("([l, s]) => !!localStorage.getItem('rbmark.' + window.RBBlocks.hang.keyOf(l, s))", [lang, src])
    page.goto(srv.base + "/static/icons/favicon-32.png")
    assert page.evaluate(MARKS) == []


@pytest.mark.parametrize("age, held", [(500, 0), (60_000, 1)])
def test_a_mark_of_this_moment_is_another_windows(page, age, held):
    """Two windows with the same chat open draw it at the same time: neither waits for a click because of the other."""
    lang, src, _ = HANGS["diagram"]
    page.evaluate("""([l, s, age]) => { const H = window.RBBlocks.hang; localStorage.setItem('rbmark.' + H.keyOf(l, s), Date.now() - age); }""", [lang, src, age])
    _show(page, _blocks([(lang, src)]))
    expect(page.locator("#chat-log .md-visual-held, #chat-log .md-visual-fig svg").first).to_be_visible()
    assert page.locator("#chat-log .md-visual-held").count() == held


def test_a_long_title_that_hung_the_app_is_shown_as_written(page, srv):
    """A title is on the screen as soon as the app is, so a click could not come first."""
    title = "Drift in $x^2$ " + "and sheaths " * 40
    p = page.context.new_page()
    p.set_default_timeout(20_000)
    p.goto(srv.base + "/static/icons/favicon-32.png")
    page.evaluate("(t) => { window.katex.renderToString = () => { localStorage.setItem('hung', '1'); for (;;) {} }; setTimeout(() => window.RBTitle.html(t), 50); }", title)
    p.wait_for_function("localStorage.getItem('hung')")
    time.sleep(2.1)
    _open(p, srv)
    assert p.evaluate("(t) => window.RBTitle.html(t)", title) == title
    assert "katex" in p.evaluate("(t) => window.RBTitle.html(t)", title + "again")
    # and one no title is that long is never looked into
    wall = "\\(" * 150_000
    assert p.evaluate("(t) => { const t0 = performance.now(); const same = window.RBTitle.html(t) === t && window.RBTitle.text(t) === t; return same && performance.now() - t0 < 1000; }", wall)


def _no_marks(p):
    for _ in range(100):
        if not p.evaluate(MARKS):
            return
        p.wait_for_timeout(100)
    raise AssertionError(p.evaluate(MARKS))


def test_drawings_that_end_leave_no_mark(page, srv):
    every = _blocks([(k, s) for k, s, _ in HANGS.values() if k] + [("svg", _uses(2, 3))] * 2 + list(BROKEN.items())) + "\n\n" + HANGS["text"][1]
    for _ in range(3):
        _show(page, every)
    expect(page.locator("#chat-log .md-visual-wait")).to_have_count(0, timeout=30_000)
    _no_marks(page)
    _show(page, every + " again")
    page.reload()   # in the middle of it
    page.wait_for_function("window.__rb && window.__rb.S && window.RBBlocks && window.RBBlocks.get('page')")
    _show(page, every + " again")
    expect(page.locator("#chat-log .md-visual-wait")).to_have_count(0, timeout=30_000)
    assert page.locator("#chat-log .md-visual-held, #chat-log .le-held, #chat-log .pg-off").count() == 0


PARAGRAPH = "Long $x^2$ " + "words and " * 60
WHOLE = {   # a message the chat draws in one piece: (who wrote it, its text)
    "answer of one paragraph": ("assistant", PARAGRAPH),
    "short, with macros": ("assistant", "See $\\def\\a{x}\\a$"),
    "your own": ("user", PARAGRAPH + "\n\n" + PARAGRAPH + "two"),
    "with html": ("assistant", PARAGRAPH + "\n\n<details>a</details>\n\n" + PARAGRAPH),
    "with a link list": ("assistant", PARAGRAPH + " [1]\n\n[1]: https://example.org\n\n" + PARAGRAPH),
}


@pytest.mark.parametrize("what", list(WHOLE))
def test_a_message_that_hung_the_app_waits_for_a_click(page, srv, what):
    """The very same message again: its mark was made anew before it was looked at, so it hung at every opening."""
    role, text = WHOLE[what]
    chat = [{"role": role, "content": text}]
    p = page.context.new_page()
    p.set_default_timeout(20_000)
    p.goto(srv.base + "/static/icons/favicon-32.png")
    page.evaluate("window.katex.renderToString = () => { localStorage.setItem('hung', '1'); for (;;) {} }; 0")
    page.evaluate("(c) => { setTimeout(() => { window.__rb.S.chat = c; window.__rb.renderChat(); }, 50); }", chat)
    p.wait_for_function("localStorage.getItem('hung')")
    time.sleep(2.1)   # (a younger mark is a window at it right now)
    _open(p, srv)
    p.evaluate("(c) => { window.__rb.S.chat = c; window.__rb.renderChat(); }", chat)
    held = p.locator("#chat-log .le-held")
    expect(held).to_have_count(1)
    expect(p.locator("#chat-log .katex")).to_have_count(0)
    held.get_by_role("button", name="Draw it").click()
    expect(p.locator("#chat-log .katex").first).to_be_visible()
    expect(held).to_have_count(0)


def test_a_long_conversation_writes_each_mark_once(page, srv):
    """Each answer wrote the marks of all the others again: 200 of them stopped the window for a second or two."""
    took = page.evaluate("""async (n) => {
      let writes = 0;
      for (const f of ['setItem', 'removeItem']) {
        const was = Storage.prototype[f];
        Storage.prototype[f] = function (k, ...v) { if (/^rb(mark|now)\\./.test(k)) writes++; return was.call(this, k, ...v); };
      }
      window.__rb.S.chat = Array.from({ length: 2 * n }, (_, i) => (i % 2 ? { role: 'assistant', content: `Answer ${i}: ` + 'the wave **damps** in the sheath. '.repeat(20) } : { role: 'user', content: `Question ${i}` }));
      const t0 = performance.now();
      window.__rb.renderChat();
      const ms = Math.round(performance.now() - t0);
      await new Promise((r) => setTimeout(r, 2500));
      return { writes, ms };
    }""", 200)
    print(took)
    assert 200 <= took["writes"] <= 200 * 12, took
    _no_marks(page)
    assert page.evaluate("Object.keys(localStorage).filter((k) => k.startsWith('rbnow.'))") == []


def test_two_windows_drawing_at_once_leave_no_mark_behind(page, srv):
    """The windows kept their marks in one list, each writing back what it had read: a mark the other had just taken
    away came back for good, and what it stood for waited for a click though nothing was wrong with it."""
    other = page.context.new_page()
    _open(other, srv)
    many = """(who) => { window.busy = true; let n = 0; const H = window.RBBlocks.hang, until = Date.now() + 2500;
      const next = () => { for (let i = 0; i < 40; i++) H.begin(H.keyOf(who, String(n++)))();
        if (Date.now() < until) setTimeout(next, 0); else window.busy = false; }; setTimeout(next, 0); }"""
    page.evaluate(many, "one")
    other.evaluate(many, "two")
    for p in (page, other):
        p.wait_for_function("!window.busy")
    assert page.evaluate(MARKS) == []


SLOW = {   # formulas of a few hundred characters whose macros write out a book
    "of many": "\\def\\a{" + "x" * 150 + "}\\def\\b{" + "\\a" * 30 + "}" + "\\b" * 32,
    "short": "\\def\\a{" + "x" * 60 + "}\\def\\b{" + "\\a" * 25 + "}" + "\\b" * 40,
    "in arguments": "\\def\\a#1{#1#1#1#1}" + "\\a{" * 9 + "x" + "}" * 9,
    "a ladder": "".join(f"\\def\\{a}#1{{\\{b}{{#1#1}}}}" for a, b in zip("bcdefghijklmno", "cdefghijklmnop")) + "\\def\\p#1{#1#1}" + "\\b{x}" * 4,
    "a steep one": "".join(f"\\def\\{a}#1{{\\{b}{{{'#1' * 9}}}}}" for a, b in zip("bcde", "cdef")) + "\\def\\f#1{#1#1}" + "\\b{x}" * 4,
    "renamed": "".join(f"\\let\\{b.upper()}\\{b}\\def\\{a}#1{{\\{b.upper()}{{#1#1}}}}" for a, b in reversed(list(zip("bcdefghijklmno", "cdefghijklmnop")))) + "\\b{x}" * 4,
}


@pytest.mark.parametrize("what", list(SLOW))
def test_a_short_formula_whose_macros_multiply_is_soon_over(page, what):
    took = page.evaluate("(t) => { const a = performance.now(); window.LatexEditor.render(t); return performance.now() - a; }", f"${SLOW[what]}$")
    assert took < 2500, f"{took:.0f} ms"


def test_macros_as_people_write_them_still_work(page):
    many = "\\newcommand{\\E}{\\mathbf{E}}\\newcommand{\\dd}[2]{\\frac{\\partial #1}{\\partial #2}}" + "\\newcommand{\\comm}[2]{#1#2-#2#1}\\newcommand{\\anti}[2]{#1#2+#2#1}" + "+\\comm{\\E}{B}+\\anti{a}{b}" * 30 + "+".join(["\\dd{\\E}{t}"] * 12) + "+\\E" * 40
    html = page.evaluate("(t) => window.LatexEditor.render(t)", f"$${many}$$")
    assert "katex-error" not in html and html.count("mathbf") >= 1


def test_a_held_text_drawn_by_click_is_drawn_as_it_would_have_been(page):
    """A note's [[links]] stood there as they are typed after Draw it."""
    text = "See [[sheaths]] and " + "words " * 80
    page.evaluate("""(t) => { const H = window.RBBlocks.hang, box = document.createElement('div'); box.id = 'held-here';
      localStorage.setItem('rbmark.' + H.keyOf('text', t), Date.now() - 60000);
      const opts = { transform: (s, put) => s.replace(/\\[\\[(\\w+)\\]\\]/g, (m, id) => put(`<a class="mine">${id}</a>`)) };
      document.body.append(box); box.innerHTML = window.LatexEditor.render(t, opts); }""", text)
    box = page.locator("#held-here")
    expect(box.locator(".le-held")).to_have_count(1)
    page.evaluate("document.querySelector('#held-here .le-draw').click()")
    expect(box.locator("a.mine")).to_have_text("sheaths")
