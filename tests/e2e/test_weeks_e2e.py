"""The weekly memory on screen (static/weeks.js, app/weeks.py, app/weeks_api.py), in Chromium and WebKit.

A new library: the option is off, the Memory view says what it would keep, and nothing is recorded. Turned on: this
week with its empty state; then a week with lines (written, read, asked, made), your own lines (add, lock, edit,
delete), a line taken out and put back, a line rewritten, grouping by kind and by region, the arrows to an earlier
week and back, and a line opening the note it names. "Make status slides" opens the library chat with Slides picked,
the question typed and the week as a chip; the first send shows exactly what would go and Cancel sends nothing; Send
carries `weeks` and `make: slides` through the ordinary chat request, and the prompt the AI receives holds the shared
lines and none of the private ones. Under the answer a line says what was used. "add to this week: ..." is stored with
no AI call and can be undone. A long week, a narrow window and dark mode stay inside the window.

The AI is the stand-in CLI (tests/fake_claude_cli.py), which writes down the whole prompt it was sent.

Run:  python -m pytest -q tests/e2e/test_weeks_e2e.py   (RB_E2E_SHOTS=<dir> saves screenshots)
"""
from __future__ import annotations

import base64
import datetime as dt
import json
import os
import re
import sys
import urllib.request
from pathlib import Path

import pytest

pytest.importorskip("playwright.sync_api")
from playwright.sync_api import expect  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from rb_testserver import run_server  # noqa: E402

FAKE = Path(__file__).resolve().parents[1] / "fake_claude_cli.py"
pytestmark = pytest.mark.skipif(os.name != "posix", reason="the fake CLI is started through its #! line")
SHOTS = os.environ.get("RB_E2E_SHOTS")

SECRET_TITLE = "Zebrafish quokka budget plan"
SECRET_BODY = "the heron committee will cut our beam time allocation in half next spring and nobody outside the group knows"
LOCKED = "AXOLOTL: talked about my salary with the group lead."
CANARIES = ("zebrafish", "quokka", "heron committee", "beam time allocation", "AXOLOTL", "salary")
DECK = "Here it is.\n\n```slides\n" + json.dumps({"title": "Status, this week", "slides": [
    {"title": "Done", "bullets": ["Read the Hall thruster oscillations paper", "Aligned the probe: run 14 gave a clean trace"]},
    {"title": "Next", "bullets": ["Sweep the discharge voltage"]}]}) + "\n```\n"
DASHES = (chr(0x2014), chr(0x2013))  # no long dashes in what the app says
SPY = """
(() => {
  const real = window.fetch.bind(window);
  window.__sent = [];
  window.fetch = (url, opts) => {
    const u = String(url);
    if (opts && opts.body && /\\/api\\/(chat|general)(\\/stream)?$/.test(u)) {
      try { window.__sent.push({ url: u.replace(/^.*\\/api/, '/api'), body: JSON.parse(opts.body) }); } catch (e) {}
    }
    return real(url, opts);
  };
  try { localStorage.removeItem('rb.make.keep'); localStorage.removeItem('rb.weeks.by'); } catch (e) {}
})();
"""


def _key(day: dt.date) -> str:
    y, w, _ = day.isocalendar()
    return f"{y}-W{w:02d}"


THIS = _key(dt.date.today())
LAST = _key(dt.date.today() - dt.timedelta(days=7))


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


@pytest.fixture(scope="module")
def server(tmp_path_factory, browser):  # (a library of its own for each browser)
    root = tmp_path_factory.mktemp("weeks")
    prompts = root / "prompts.jsonl"
    env = {"RB_FAKE_CLAUDE": "", "RB_CLAUDE_BIN": str(FAKE), "FAKECLI_PROMPTS": str(prompts), "RB_AGENT": "claude",
           "RB_WATCH": "0", "RB_CITES_ON_IMPORT": "0"}
    with run_server(root / "vault", env=env, log_path=root / "server.log") as s:
        yield {"base": s.base, "vault": root / "vault", "prompts": prompts, "ids": {}}


def _api(server, method, path, body=None):
    req = urllib.request.Request(server["base"] + path, method=method, data=None if body is None else json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.load(r)


def _prompts(server) -> list[str]:
    try:
        return [json.loads(x)["prompt"] for x in server["prompts"].read_text(encoding="utf-8").splitlines() if x.strip()]
    except OSError:
        return []


def _shot(page, name, full=False, el=None):
    if not SHOTS:
        return
    Path(SHOTS).mkdir(parents=True, exist_ok=True)
    path = str(Path(SHOTS) / f"{name}-{page.context.browser.engine}.png")
    (el or page).screenshot(path=path, **({} if el else {"full_page": full}))


def _open(ctx, server, size=None):
    page = ctx.new_page()
    if size:
        page.set_viewport_size({"width": size[0], "height": size[1]})
    page.add_init_script(SPY)
    page.goto(server["base"] + "/")
    page.wait_for_function("window.__rb && window.__rb.S && window.__rbMake && window.__rbWeeks && window.__rbMemory && window.RB && window.RB.commands")
    return page


def _week(page):
    """The week section of the Memory view, opened from the palette command."""
    page.evaluate("window.RB.commands.run('weeks.open')")
    sec = page.locator(".mm .wk")
    expect(sec).to_be_visible()
    return sec


def _seed(server):
    """A week with something of every kind, once per library: a paper read and highlighted, a note that is private
    (as notes are) with canary words, a shared note, questions asked in the chat, slides made, and lines last week."""
    if server["ids"]:
        return server["ids"]
    mk = lambda **f: _api(server, "POST", "/api/notes", f)["id"]  # noqa: E731
    paper = mk(type="paper", title="Hall thruster oscillations", abstract="Breathing mode oscillations in Hall thrusters near 20 kHz.")
    secret = mk(type="note", title=SECRET_TITLE, body=SECRET_BODY + ".")
    shared = mk(type="note", title="Probe mount drawings", body="Dimensions of the new mount.", private=False)
    mk(type="fragment", parent=paper, quote="The breathing mode is a predator and prey cycle of neutrals and ions.", title="a highlight")
    for nid in (paper, secret):
        _api(server, "POST", f"/api/notes/{nid}/opened")
        _api(server, "PUT", f"/api/notes/{nid}", {"status": "read"})
    # what the chat log would hold (the same lines app/weeks.py log writes), this week and last week
    now = dt.datetime.now().replace(microsecond=0)
    before = now - dt.timedelta(days=7)
    log = server["vault"] / "state" / "weeks" / "activity.jsonl"
    rows = [
        {"at": now.isoformat(), "kind": "asked", "id": "library", "text": "how does the breathing mode scale with voltage?", "make": "slides"},
        {"at": now.isoformat(), "kind": "asked", "id": f"paper-{paper}", "text": "what sets the oscillation frequency?"},
        {"at": before.isoformat(), "kind": "asked", "id": "library", "text": "which cathodes run on iodine?"},
        {"at": before.isoformat(), "kind": "status", "id": paper, "to": "reading"},
    ]
    with open(log, "a", encoding="utf-8") as f:
        f.write("".join(json.dumps(r) + "\n" for r in rows))
    server["ids"].update(paper=paper, secret=secret, shared=shared)
    return server["ids"]


def _inside(page, sel):
    """Nothing in the Memory view runs off the window sideways."""
    m = page.evaluate("""(sel) => { const v = document.querySelector('.mm'), s = document.querySelector(sel);
      const r = s.getBoundingClientRect();
      const wide = [...s.querySelectorAll('*')].filter((n) => n.getBoundingClientRect().right > innerWidth + 1).length;
      return { sw: v.scrollWidth, cw: v.clientWidth, left: r.left, right: r.right, vw: innerWidth, wide }; }""", sel)
    assert m["sw"] <= m["cw"] + 1 and m["right"] <= m["vw"] + 1 and m["left"] >= -1 and m["wide"] == 0, m


def test_a_new_library_has_the_option_off_and_says_what_it_would_keep(ctx, server):
    page = _open(ctx, server)
    assert _api(server, "GET", "/api/weeks")["on"] is False
    # a way in that is always on screen: "This week" in the Settings menu
    page.locator("#btn-view-menu").click()
    item = page.locator("#btn-week")
    expect(item).to_be_visible()
    item.click()
    sec = page.locator(".mm .wk")
    expect(sec).to_be_visible()
    expect(sec).to_have_attribute("data-state", "off")
    expect(sec.locator(".wk-off")).to_contain_text("The weekly memory is off")
    expect(sec.locator(".wk-off")).to_contain_text("private notes never go along")
    expect(sec.locator(".wk-slides")).to_have_count(0)
    text = sec.inner_text()
    assert "topic" not in text.lower() and not any(d in text for d in DASHES)
    page.wait_for_timeout(250)  # (the view fades in)
    _shot(page, "week-off")
    # the palette knows it, by its name and by other words
    names = page.evaluate("window.RB.commands.list().filter((c) => c.id.startsWith('weeks.')).map((c) => c.title)")
    assert sorted(names) == ["Add to this week", "Make weekly status deck", "Open this week", "Put this week on your next question"]
    # on: this week, empty, and nothing to make slides from yet
    sec.locator(".wk-turn").click()
    expect(sec).to_have_attribute("data-state", "on")
    expect(sec).to_have_attribute("data-week", THIS)
    expect(sec.locator(".wk-title")).to_have_text(_api(server, "GET", f"/api/weeks/{THIS}")["label"])
    expect(sec.locator(".wk-now")).to_have_text("This week")
    expect(sec.locator(".wk-empty")).to_contain_text("Nothing recorded yet this week")
    expect(sec.locator(".wk-slides")).to_be_disabled()
    expect(sec.locator(".wk-copy")).to_be_disabled()
    expect(sec.locator(".wk-next")).to_be_disabled()
    assert _api(server, "GET", "/api/weeks")["on"] is True
    _shot(page, "week-empty")
    # an earlier week with nothing in it says so, and the way back is there
    sec.locator(".wk-prev").click()
    expect(sec).to_have_attribute("data-week", LAST)
    expect(sec.locator(".wk-empty")).to_have_text("Nothing was recorded this week.")
    expect(sec.locator(".wk-now")).to_have_count(0)
    sec.locator(".wk-today").click()
    expect(sec).to_have_attribute("data-week", THIS)
    # Esc closes the view
    page.keyboard.press("Escape")
    expect(page.locator(".mm")).to_have_count(0)


def test_a_week_shows_what_was_done_and_each_line_opens_what_it_names(ctx, server):
    _api(server, "PUT", "/api/weeks/settings", {"on": True})
    ids = _seed(server)
    page = _open(ctx, server)
    page.wait_for_function("(id) => window.__rb.S.nodes.get(id)", arg=ids["paper"])
    sec = _week(page)
    expect(sec).to_have_attribute("data-week", THIS)
    line = lambda lid: sec.locator(f'.wk-line[data-id="{lid}"]')  # noqa: E731
    # written, read, asked and made, in plain words
    expect(line(f"read:{ids['paper']}")).to_contain_text("Read “Hall thruster oscillations”")
    expect(line(f"added:{ids['paper']}")).to_contain_text("Added the paper “Hall thruster oscillations”")
    expect(line(f"highlights:{ids['paper']}")).to_contain_text("(1 highlight)")
    expect(line(f"note:{ids['shared']}")).to_contain_text("Wrote the note “Probe mount drawings”")
    expect(line("chat:library")).to_contain_text("Library chat: “how does the breathing mode scale with voltage?”")
    expect(line(f"chat:paper-{ids['paper']}")).to_contain_text("Chat about “Hall thruster oscillations”")
    expect(sec.locator('.wk-line[data-kind="made"]')).to_contain_text("Made slides")
    heads = sec.locator(".wk-g h4").all_inner_texts()
    assert heads[:4] == ["Written", "Papers read and added", "Asked", "Made"], heads
    # a private note's line is shown here, marked, and the shared one is not marked
    expect(line(f"note:{ids['secret']}").locator(".wk-priv")).to_have_text("Private")
    expect(line(f"note:{ids['shared']}").locator(".wk-priv")).to_have_count(0)
    # your own line: added with the keyboard, kept word for word, listed under "In your words"
    box = sec.locator(".wk-add-in")
    box.fill("I also aligned the probe: run 14 gave a clean trace. See [[Hall thruster oscillations]].")
    box.press("ControlOrMeta+Enter")
    entry = sec.locator(".wk-entry").first
    expect(entry).to_contain_text("I also aligned the probe: run 14 gave a clean trace.")
    expect(entry.locator(".wk-you")).to_have_text("You")
    expect(entry.locator(".wk-link")).to_have_text("Hall thruster oscillations")
    expect(box).to_have_value("")
    # a second one, kept on this computer from the start; the lock on the first goes on and off
    box.fill(LOCKED)
    sec.locator(".wk-keep input").check()
    sec.locator(".wk-add-btn").click()
    expect(sec.locator(".wk-entry")).to_have_count(2)
    expect(sec.locator(".wk-entry").nth(1).locator(".wk-lock")).to_have_attribute("aria-pressed", "true")
    expect(sec.locator(".wk-entry").nth(1)).to_contain_text("Kept on this computer")
    entry.locator(".wk-lock").click()
    expect(entry.locator(".wk-lock")).to_have_attribute("aria-pressed", "true")
    entry.locator(".wk-lock").click()
    expect(entry.locator(".wk-lock")).to_have_attribute("aria-pressed", "false")
    got = _api(server, "GET", f"/api/weeks/{THIS}")["entries"]
    assert [e["locked"] for e in got] == [False, True] and got[1]["text"] == LOCKED
    # edit your line
    entry.locator(".wk-edit").click()
    ta = entry.locator("textarea")
    ta.fill("I also aligned the probe: KOOKABURRA run 14 gave a clean trace. See [[Hall thruster oscillations]].")
    entry.get_by_role("button", name="Save").click()
    expect(sec.locator(".wk-entry").first).to_contain_text("KOOKABURRA run 14")
    # a recorded line taken out stays out, is counted at the foot, and comes back
    line(f"added:{ids['paper']}").locator(".wk-rm").click()
    expect(line(f"added:{ids['paper']}")).to_have_count(0)
    gone = sec.locator(".wk-removed-btn")
    expect(gone).to_have_text("Removed (1)")
    gone.click()
    sec.locator(".wk-removed .wk-back").click()
    expect(line(f"added:{ids['paper']}")).to_be_visible()
    expect(sec.locator(".wk-removed-btn")).to_have_count(0)
    # a recorded line rewritten in your words, marked, and taken back
    line("chat:library").locator(".wk-edit").click()
    inp = line("chat:library").locator("input")
    inp.fill("Asked how the breathing mode scales with voltage")
    inp.press("Enter")
    expect(line("chat:library")).to_contain_text("Asked how the breathing mode scales with voltage")
    expect(line("chat:library").locator(".wk-ed")).to_have_text("edited by you")
    _shot(page, "week-light", full=True)
    _inside(page, ".mm .wk")
    # by region: the same lines under the regions of the map (or "Not in a region")
    sec.locator('.wk-seg button[data-by="region"]').click()
    expect(sec.locator('.wk-seg button[data-by="region"]')).to_have_attribute("aria-pressed", "true")
    assert sec.locator(".wk-g h4").all_inner_texts()[-1] == "Not in a region"
    expect(line(f"read:{ids['paper']}")).to_be_visible()
    _shot(page, "week-by-region", full=True)
    sec.locator('.wk-seg button[data-by="kind"]').click()
    # an earlier week: what was asked and started then, and back
    sec.locator(".wk-prev").click()
    expect(sec).to_have_attribute("data-week", LAST)
    expect(line("chat:library")).to_contain_text("which cathodes run on iodine?")
    expect(line(f"reading:{ids['paper']}")).to_contain_text("Started reading “Hall thruster oscillations”")
    expect(sec.locator(".wk-entry")).to_have_count(0)
    _shot(page, "week-earlier")
    sec.locator(".wk-next").click()
    expect(sec).to_have_attribute("data-week", THIS)
    expect(sec.locator(".wk-entry")).to_have_count(2)
    text = sec.inner_text()
    assert "topic" not in text.lower() and not any(d in text for d in DASHES)
    # a line opens the note it names: the view closes and the note is open
    line(f"read:{ids['paper']}").locator(".wk-open").click()
    expect(page.locator(".mm")).to_have_count(0)
    page.wait_for_function("(id) => window.__rb.S.cur && window.__rb.S.cur.id === id", arg=ids["paper"])
    # a chat line opens that chat
    sec = _week(page)
    sec.locator(f'.wk-line[data-id="chat:paper-{ids["paper"]}"] .wk-open').click()
    expect(page.locator(".mm")).to_have_count(0)
    expect(page.locator("#chat-input")).to_be_visible()
    page.wait_for_function("(id) => window.__rb.chatKey() === 'paper-' + id", arg=ids["paper"])


@pytest.mark.parametrize("answer", ["/api/weeks", "/api/memory/pending"])
def test_a_line_pressed_as_the_view_is_drawn_again_still_opens(ctx, server, answer):
    """The view opens with what it showed last and is drawn again when the server answers (the week, then the rest
    of Memory). An answer that comes between the press and the release of a click took the pressed line away, and
    the click was lost: the view stayed open."""
    _api(server, "PUT", "/api/weeks/settings", {"on": True})
    ids = _seed(server)
    page = _open(ctx, server)
    page.wait_for_function("(id) => window.__rb.S.nodes.get(id)", arg=ids["paper"])
    line = _week(page).locator(f'.wk-line[data-id="chat:paper-{ids["paper"]}"] .wk-open')
    expect(line).to_be_visible()
    page.wait_for_load_state("networkidle")
    page.evaluate("window.__rbMemory.close()")
    held = []
    url = re.compile(re.escape(answer) + "$")
    page.route(url, lambda r: held.append(r))
    _week(page)
    expect(line).to_be_visible()  # as it was last time, before the answer
    for _ in range(100):
        if held:
            break
        page.wait_for_timeout(50)
    assert held, "the view asked for nothing"
    line.scroll_into_view_if_needed()
    page.wait_for_timeout(300)  # (the view fades in)
    line.hover()
    page.mouse.down()
    with page.expect_response(url) as got:
        held[0].continue_()
    got.value.finished()
    page.wait_for_timeout(300)  # the page has the answer, the button is still down
    page.mouse.up()
    expect(page.locator(".mm")).to_have_count(0)
    page.wait_for_function("(id) => window.__rb.chatKey() === 'paper-' + id", arg=ids["paper"])


def test_make_status_slides_sends_the_week_through_make_and_leaves_private_lines_out(ctx, server):
    _api(server, "PUT", "/api/weeks/settings", {"on": True, "hosted_ok": False})
    ids = _seed(server)
    if not any(e["text"] == LOCKED for e in _api(server, "GET", f"/api/weeks/{THIS}")["entries"]):  # (run alone)
        _api(server, "POST", f"/api/weeks/{THIS}/entries", {"text": "I also aligned the probe: KOOKABURRA run 14 gave a clean trace."})
        _api(server, "POST", f"/api/weeks/{THIS}/entries", {"text": LOCKED, "locked": True})
    page = _open(ctx, server, size=(1024, 640))
    page.wait_for_function("(id) => window.__rb.S.nodes.get(id) && window.__rb.S.claudeOK", arg=ids["paper"])
    sec = _week(page)
    label = sec.locator(".wk-title").inner_text()
    sec.locator(".wk-slides").click()
    # the library chat, Slides picked, the question typed, the week on it
    expect(page.locator(".mm")).to_have_count(0)
    ta = page.locator("#chat-input")
    expect(ta).to_be_visible()
    expect(ta).to_have_value("Make my status slides for this week")
    assert page.evaluate("window.__rbMake.get()") == "slides" and page.evaluate("window.__rb.chatKey()") == "library"
    chip = page.locator(".cmp-week .cmp-week-chip")
    expect(chip).to_have_count(1)
    expect(chip.locator(".cmp-week-name")).to_have_text(label)
    _shot(page, "chip", el=page.locator("#chat-form"))
    before = len(_prompts(server))
    ta.fill("Make my status slides for this week FAKE-ANSWER:" + base64.urlsafe_b64encode(DECK.encode()).decode())
    ta.press("Enter")
    # the first time: exactly what would go, shown before anything is sent
    modal = page.locator("#modal")
    expect(modal).to_be_visible()
    expect(page.locator("#modal-title")).to_contain_text("Send your weekly memory to")
    shown = page.locator("#modal .wk-send").inner_text()
    assert shown.strip() == _api(server, "GET", f"/api/weeks/preview?weeks={THIS}")["text"]
    assert "WORK LOG, week of" in shown and "KOOKABURRA run 14" in shown and "Read “Hall thruster oscillations”" in shown
    for w in CANARIES:
        assert w.lower() not in modal.inner_text().lower(), w
    expect(page.locator("#modal-text")).to_contain_text("private lines stay on this computer")
    expect(page.locator("#modal-cancel")).to_be_focused()  # it starts on Cancel
    m = page.locator("#modal .modal-card").evaluate("""(c) => { const r = c.getBoundingClientRect(), ok = document.querySelector('#modal-ok').getBoundingClientRect();
      return { top: r.top, bottom: r.bottom, left: r.left, right: r.right, vw: innerWidth, vh: innerHeight, okBottom: ok.bottom, okTop: ok.top }; }""")
    assert m["top"] >= 0 and m["bottom"] <= m["vh"] and m["left"] >= 0 and m["right"] <= m["vw"] and 0 <= m["okTop"] and m["okBottom"] <= m["vh"], m
    _shot(page, "send-dialog")
    # Cancel: nothing is sent, the question is back in the box, the week is still on it
    page.locator("#modal-cancel").click()
    expect(modal).to_be_hidden()
    page.wait_for_timeout(300)
    assert page.evaluate("window.__sent.length") == 0 and len(_prompts(server)) == before
    assert ta.input_value().startswith("Make my status slides for this week")
    expect(chip).to_have_count(1)
    # Send: the ordinary chat request, with Slides and the week
    ta.press("Enter")
    expect(modal).to_be_visible()
    expect(page.locator(".wk-send")).to_have_count(1)
    page.locator("#modal-ok").click()
    page.wait_for_function("window.__sent.length > 0")
    page.wait_for_function("!window.__rb.S.chatBusy", timeout=30000)
    sent = page.evaluate("window.__sent[window.__sent.length - 1]")
    assert sent["url"] == "/api/chat/stream" and sent["body"]["make"] == "slides"
    assert sent["body"]["weeks"] == [THIS] and sent["body"]["weeks_ok"] is True
    expect(chip).to_have_count(0)  # it went with the question
    assert _api(server, "GET", "/api/weeks")["hosted_ok"] is False  # "Send" is for this once
    # what the AI was sent: the shared lines, and nothing of the private note or the locked line
    got = _prompts(server)[before:]
    assert got, "the AI was not asked"
    prompt = "\n".join(got)
    assert "WORK LOG, week of" in prompt and "KOOKABURRA run 14" in prompt
    assert f"Read “Hall thruster oscillations” [[{ids['paper']}]]" in prompt
    assert "Wrote the note “Probe mount drawings”" in prompt
    for w in CANARIES:
        assert w.lower() not in prompt.lower(), w
    assert ids["secret"] not in prompt
    assert "private notes, which stay on their computer" in prompt  # the one fixed sentence, with no count
    # the deck is drawn, and the line under it says what was used
    last = page.locator("#chat-log .msg.assistant").last
    expect(last.locator(".md-visual-slides")).to_be_visible()
    foot = last.locator(".msg-week")
    expect(foot).to_contain_text("Weekly memory")
    expect(foot).to_contain_text(f"Used: {label.replace('Week', 'week', 1)},")
    expect(foot).to_contain_text("private lines not sent")
    for w in CANARIES:
        assert w.lower() not in page.locator("#chat-log").inner_text().lower(), w
    if SHOTS:
        page.set_viewport_size({"width": 1400, "height": 900})
        page.wait_for_timeout(900)
        page.evaluate("(() => { const l = document.querySelector('#chat-log'); l.scrollTop = l.scrollHeight; })()")
        page.wait_for_timeout(300)
        _shot(page, "status-deck")
    # the line survives a reload (it is kept with the conversation), and opens the week
    page.wait_for_timeout(600)
    page.reload()
    page.wait_for_function("window.__rb && window.__rb.S && window.__rbWeeks && window.__rbMemory")
    page.evaluate("document.querySelector('#btn-chat').click()")
    foot = page.locator("#chat-log .msg.assistant").last.locator(".msg-week")
    expect(foot).to_contain_text("private lines not sent")
    foot.get_by_role("button", name="Open the week").click()
    expect(page.locator(".mm .wk")).to_have_attribute("data-week", THIS)
    page.keyboard.press("Escape")
    # "Send, and don't ask again": the choice is kept, and the next week goes without the dialog
    page.evaluate("window.RB.commands.run('weeks.attach')")
    expect(page.locator(".cmp-week .cmp-week-chip")).to_have_count(1)
    ta = page.locator("#chat-input")
    ta.fill("What did I do this week?")
    ta.press("Enter")
    expect(page.locator("#modal")).to_be_visible()
    page.locator("#modal-alt").click()
    page.wait_for_function("window.__sent.length > 0")
    page.wait_for_function("!window.__rb.S.chatBusy", timeout=30000)
    assert _api(server, "GET", "/api/weeks")["hosted_ok"] is True
    assert page.evaluate("window.__sent[window.__sent.length - 1]")["body"]["weeks"] == [THIS]
    page.evaluate("window.RB.commands.run('weeks.attach')")
    ta.fill("And what is next?")
    ta.press("Enter")
    page.wait_for_function("window.__sent.length > 1")
    page.wait_for_function("!window.__rb.S.chatBusy", timeout=30000)
    expect(page.locator("#modal")).to_be_hidden()
    assert page.evaluate("window.__sent[window.__sent.length - 1]")["body"]["weeks_ok"] is True
    # the x takes a week off the question, and then nothing of it is sent
    page.evaluate("window.RB.commands.run('weeks.attach')")
    page.locator(".cmp-week .cmp-week-x").click()
    expect(page.locator(".cmp-week")).to_be_hidden()
    n = len(_prompts(server))
    ta.fill("What is a Hall thruster?")
    ta.press("Enter")
    page.wait_for_function("window.__sent.length > 2")
    page.wait_for_function("!window.__rb.S.chatBusy", timeout=30000)
    assert "weeks" not in page.evaluate("window.__sent[window.__sent.length - 1]")["body"]
    assert all("WORK LOG" not in p for p in _prompts(server)[n:])


def test_add_to_this_week_in_the_chat_is_stored_with_no_ai_and_can_be_undone(ctx, server):
    _api(server, "PUT", "/api/weeks/settings", {"on": True})
    _seed(server)
    page = _open(ctx, server)
    page.wait_for_function("window.__rb.S.claudeOK")
    page.evaluate("document.querySelector('#btn-chat').click()")
    ta = page.locator("#chat-input")
    expect(ta).to_be_visible()
    n = len(_prompts(server))
    ta.fill("add to this week: the vacuum pump was replaced on Thursday")
    ta.press("Enter")
    page.wait_for_function("window.__sent.length > 0")
    page.wait_for_function("!window.__rb.S.chatBusy", timeout=30000)
    last = page.locator("#chat-log .msg.assistant").last
    expect(last).to_contain_text("No AI was used")
    assert len(_prompts(server)) == n
    has = lambda: any(e["text"] == "the vacuum pump was replaced on Thursday" for e in _api(server, "GET", f"/api/weeks/{THIS}")["entries"])  # noqa: E731
    assert has()
    foot = last.locator(".msg-week")
    expect(foot).to_contain_text("Added to week of")
    _shot(page, "added-in-chat", el=last)
    foot.locator(".wk-undo").click()
    expect(last.locator(".msg-week")).to_contain_text("Taken out again")
    assert not has()


@pytest.mark.parametrize("theme", ["dark"])
def test_a_long_week_in_a_narrow_window_and_in_dark_mode_stays_inside(ctx, server, theme):
    _api(server, "PUT", "/api/weeks/settings", {"on": True})
    _seed(server)
    long = "A very long title about the dependence of the breathing mode frequency on discharge voltage, magnetic field and anode mass flow rate"
    have = sum(1 for ln in _api(server, "GET", f"/api/weeks/{THIS}")["lines"] if "A very long title" in ln["text"])
    for i in range(have, 36):
        _api(server, "POST", "/api/notes", {"type": "paper", "title": f"{long}, part {i + 1}", "abstract": "Oscillations."})
    _api(server, "POST", f"/api/weeks/{THIS}/entries", {"text": "A long line of my own. " * 40})
    page = _open(ctx, server, size=(880, 800))
    page.emulate_media(color_scheme=theme)
    page.evaluate("(t) => { document.documentElement.dataset.theme = t; }", theme)
    sec = _week(page)
    # a long group shows its first lines and how many there are; "Show all" opens it
    papers = sec.locator('.wk-g[data-group="Papers read and added"]')
    expect(papers.locator(".wk-line")).to_have_count(8)
    more = papers.locator(".wk-more")
    assert more.inner_text().startswith("Show all ")
    _inside(page, ".mm .wk")
    _shot(page, "week-long-880-dark")
    more.click()
    expect(papers.locator(".wk-line").nth(30)).to_be_attached()
    expect(papers.locator(".wk-more")).to_have_text("Show fewer")
    _inside(page, ".mm .wk")
    page.set_viewport_size({"width": 700, "height": 800})  # the phone layout
    _inside(page, ".mm .wk")
    # one column in a narrow window: your words above what was recorded
    cols = sec.locator(".wk-cols").evaluate("(c) => [c.children[0].getBoundingClientRect(), c.children[1].getBoundingClientRect()].map((r) => [r.left, r.top, r.right, r.bottom])")
    assert cols[1][1] >= cols[0][3] - 1 and abs(cols[0][0] - cols[1][0]) < 2, cols
    # the head wraps and its controls stay in the window
    for sel in (".wk-prev", ".wk-next", ".wk-on", ".wk-slides", ".wk-copy"):
        r = sec.locator(sel).bounding_box()
        assert r and r["x"] >= 0 and r["x"] + r["width"] <= 700, (sel, r)
    _shot(page, "week-long-narrow-dark")
    sec.locator(".wk-slides").scroll_into_view_if_needed()
    _shot(page, "week-long-narrow-dark-foot")
    page.set_viewport_size({"width": 1400, "height": 900})
    _inside(page, ".mm .wk")
    sec.locator(".wk-g").nth(1).scroll_into_view_if_needed()
    _shot(page, "week-long-wide-dark")
