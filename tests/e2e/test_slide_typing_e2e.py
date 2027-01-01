"""Typing in a slide of an answer while the conversation goes on around it: another question is answered, or another window
has the same conversation open. Every letter stays, the cursor too, and nothing is lost when the window closes.

Run:  python -m pytest -q tests/e2e/test_slide_typing_e2e.py
"""
from __future__ import annotations

import json

import pytest

pytest.importorskip("playwright.sync_api")
from playwright.sync_api import expect  # noqa: E402

from test_chat_feel_e2e import FAKE  # noqa: E402
from test_notes_e2e import _call  # noqa: E402
from test_question_kept_e2e import HOLD, _until  # noqa: E402
from test_slide_text_e2e import DECK_ANSWER  # noqa: E402

LAST = "Pulsing damps it"   # the last line of the slide that is typed in
STRAY = """window.__stray = ''; document.addEventListener('keydown', (e) => {
  if (!e.target.matches('input, textarea') && e.key.length === 1) window.__stray += e.key; }, true)"""


@pytest.fixture(autouse=True)
def empty(server):
    for t in _call(server["base"], "GET", "/api/chats"):
        _call(server["base"], "DELETE", "/api/chats/" + t["key"])
    _call(server["base"], "POST", "/api/notes", {"type": "note", "title": "Hall", "body": "Breathing mode"})


def _window(ctx, server, key="library"):
    page = ctx.new_page()
    page.goto(server["base"] + "/")
    page.wait_for_function("window.__rb && window.__rb.S.loaded && window.RBDrafts.lib")
    page.evaluate("localStorage.setItem('rb.chatMode', JSON.stringify('quick'))")
    page.locator("#btn-chat").click()
    page.evaluate(STRAY)
    return page


def _kept(server, key="library"):
    return [m["content"] for m in _call(server["base"], "GET", f"/api/chats/{key}")["messages"]]


def _deck(ctx, server):
    """A window on a conversation with a deck in it, as it is opened again."""
    _call(server["base"], "PUT", "/api/chats/library", {"messages": [
        {"role": "user", "content": "Make slides"}, {"role": "assistant", "content": DECK_ANSWER}]})
    page = _window(ctx, server)
    expect(page.locator("#chat-log .md-visual-slides .sl-th").nth(1)).to_be_visible()
    return page


def _in_slide(page):
    """The cursor at the end of the second slide's text."""
    page.bring_to_front()
    deck = page.locator("#chat-log .md-visual-slides").last
    page.wait_for_timeout(300)
    expect(deck.locator(".sl-th").nth(1)).to_be_visible()   # (being drawn again it opens by itself, and a click would close it)
    if not deck.locator("textarea:visible").count():   # (else it is open still)
        deck.locator(".sl-th").nth(1).click()
    box = deck.locator("textarea:visible").first
    box.click()
    page.keyboard.press("Control+End")


def _type(page, text, delay=40):
    page.keyboard.type(text, delay=delay)


def _notes(server):
    return len(_call(server["base"], "GET", "/api/graph")["nodes"])


def _all_there(page, server, words, notes):
    assert page.evaluate("window.__stray") == ""
    box = page.locator("#chat-log textarea:focus")
    expect(box).to_have_count(1)
    assert box.input_value().endswith(LAST + words)
    _until(lambda: any(LAST + words in t for t in _kept(server)), page)
    assert _notes(server) == notes


@pytest.mark.parametrize("how", ["answered", "answered as the cursor rests", "failed", "written out"])
def test_every_letter_stays_while_another_question_is_answered(ctx, server, how):
    page = _deck(ctx, server)
    notes = _notes(server)
    if how == "written out":
        page.evaluate("window.__answer = 'The breathing mode is an oscillation of the plasma. '.repeat(12); window.__stream = { think: 500, gap: 60 }")
        page.evaluate(FAKE)
    elif how == "failed":
        page.route("**/api/chat", lambda r: r.fulfill(status=500, json={"detail": "boom"}))
        page.route("**/api/chat/stream", lambda r: r.fulfill(status=500, json={"detail": "boom"}))
    page.evaluate(HOLD)
    page.locator("#chat-input").fill("What is it?")
    page.keyboard.press("Enter")
    page.wait_for_function("window.__rb.S.chatBusy")
    _in_slide(page)
    _type(page, " quite")
    if "rests" in how:
        page.wait_for_timeout(700)
    page.evaluate("window.__release()")
    if "rests" in how:
        page.wait_for_function("!window.__rb.S.chatBusy")
        page.wait_for_timeout(600)
    _type(page, " often, in the tests of the quench", 60)
    page.wait_for_function("!window.__rb.S.chatBusy")
    _type(page, " and after")
    _all_there(page, server, " quite often, in the tests of the quench and after", notes)
    page.evaluate("document.activeElement.blur()")
    said = {"failed": "boom", "written out": "an oscillation of the plasma"}.get(how, "")
    expect(page.locator("#chat-log .msg").last).to_contain_text(said)   # shown, at the latest once you have left the slide
    expect(page.locator("#chat-log .msg")).to_have_count(4)
    expect(page.locator("#chat-log .md-visual-slides")).to_have_count(1)


def test_what_you_typed_in_a_slide_stays_when_you_stop_an_answer(ctx, server):
    page = _deck(ctx, server)
    page.evaluate("window.__answer = 'The breathing mode is an oscillation. '.repeat(50); window.__stream = { gap: 60 }")
    page.evaluate(FAKE)
    page.locator("#chat-input").fill("What is it?")
    page.keyboard.press("Enter")
    page.wait_for_function("window.__rb.S.chatBusy")
    _in_slide(page)
    _type(page, " quite")
    page.locator("#btn-chat-send").click()
    page.wait_for_function("!window.__rb.S.chatBusy")
    _in_slide(page)
    _type(page, " often")
    _all_there(page, server, " quite often", _notes(server))
    assert sum(DECK_ANSWER[:30] in t for t in _kept(server)) == 1


def _decks(server, key="library"):
    """The line typed in of each version of the slides that is kept."""
    return [t.split(LAST)[1].split('"')[0] for t in _kept(server, key) if LAST in t]


def _ask(page, text):
    page.bring_to_front()
    page.locator("#chat-input").fill(text)
    page.keyboard.press("Enter")


def _ended(page):
    page.wait_for_function("!window.__rb.S.chatBusy && !window.__rb.S.chat.some((m) => m.pending)")
    page.wait_for_timeout(700)


TWICE = "This answer was changed in another window too"


def _both(page, server, mine, theirs, notes):
    """Both versions are there, each once, and that was said once."""
    _all_there(page, server, mine, notes)
    _until(lambda: sorted(_decks(server)) == sorted([mine, theirs]), page)
    page.evaluate("document.activeElement.blur()")
    expect(page.locator("#chat-log .md-visual-slides")).to_have_count(2)
    expect(page.locator(".toast", has_text=TWICE)).to_have_count(1)
    page.reload()
    page.wait_for_function("window.__rb && window.__rb.S.loaded && window.RBDrafts.lib")
    page.locator("#btn-chat").click()
    expect(page.locator("#chat-log .md-visual-slides")).to_have_count(2)
    page.wait_for_timeout(700)
    assert sorted(_decks(server)) == sorted([mine, theirs])


def test_one_slide_typed_in_in_two_windows(ctx, server):
    a, b = _deck(ctx, server), None
    b = _window(ctx, server)
    expect(b.locator("#chat-log .md-visual-slides .sl-th").nth(1)).to_be_visible()
    notes = _notes(server)
    _in_slide(b)
    _in_slide(a)
    _type(a, " AAA")
    _until(lambda: _decks(server) == [" AAA"], a)
    b.bring_to_front()
    _type(b, " BBB from the other one", 70)
    _both(b, server, " BBB from the other one", " AAA", notes)


def test_a_question_asked_in_one_window_while_a_slide_is_typed_in_in_the_other(ctx, server):
    a = _deck(ctx, server)
    b = _window(ctx, server)
    expect(b.locator("#chat-log .md-visual-slides .sl-th").nth(1)).to_be_visible()
    notes = _notes(server)
    _in_slide(b)
    _type(b, " BBB")
    _ask(a, "Asked in A?")
    b.bring_to_front()
    _type(b, " from the other one", 120)
    _ended(a)
    b.bring_to_front()
    _type(b, " too")
    _all_there(b, server, " BBB from the other one too", notes)
    _ask(a, "And again?")
    _ended(a)
    _until(lambda: _decks(server) == [" BBB from the other one too"], b)
    assert [t for t in _kept(server) if t.endswith("?")] == ["Asked in A?", "And again?"]
    expect(a.locator("#chat-log .md-visual-slides")).to_have_count(1)


@pytest.mark.parametrize("types", [True, False])
def test_the_cursor_rests_in_a_slide_that_was_changed_in_the_other_window(ctx, server, types):
    a = _deck(ctx, server)
    b = _window(ctx, server)
    expect(b.locator("#chat-log .md-visual-slides .sl-th").nth(1)).to_be_visible()
    notes = _notes(server)
    b.evaluate(HOLD)
    _ask(b, "Asked in B?")
    b.wait_for_function("window.__rb.S.chatBusy")
    _until(lambda: "Asked in B?" in _kept(server), b)
    _in_slide(a)
    _type(a, " AAA")
    _until(lambda: _decks(server) == [" AAA"], a)
    _in_slide(b)
    b.evaluate("window.__release()")
    _ended(b)
    expect(b.locator("#chat-log textarea:focus")).to_have_count(1)
    if types:
        _type(b, " BBB")
        _both(b, server, " BBB", " AAA", notes)
        return
    assert b.locator("#chat-log .md-visual-slides").count() == 1
    b.evaluate("document.activeElement.blur()")
    b.wait_for_function("window.__rb.S.chat.some((m) => m.content.includes(' AAA'))")
    b.wait_for_timeout(700)
    assert _decks(server) == [" AAA"]
    expect(b.locator("#chat-log .md-visual-slides")).to_have_count(1)
    expect(b.locator(".toast", has_text="another window")).to_have_count(0)


def test_a_slow_save_of_a_slide_does_not_take_out_the_other_window_s(ctx, server):
    """What is saved next was put together before the answer to the save under way, which brings the other window's version."""
    a = _deck(ctx, server)
    b = _window(ctx, server)
    expect(b.locator("#chat-log .md-visual-slides .sl-th").nth(1)).to_be_visible()
    notes = _notes(server)
    _in_slide(b)
    _in_slide(a)
    _type(a, " AAA")
    _until(lambda: _decks(server) == [" AAA"], a)
    held = []
    b.route("**/api/chats/library", lambda r: held.append(r) if r.request.method == "PUT" and not held else r.fallback())
    b.bring_to_front()
    _type(b, " BBB")
    b.wait_for_timeout(900)
    held[0].fallback()
    b.wait_for_timeout(900)
    _both(b, server, " BBB", " AAA", notes)


def _paper_decks(ctx, server):
    """Two windows on the conversation about a paper, with a deck in it."""
    pid = _call(server["base"], "POST", "/api/notes", {"type": "paper", "title": "Flow pulsing", "body": "x"})["id"]
    _call(server["base"], "PUT", f"/api/chats/paper-{pid}", {"messages": [
        {"role": "user", "content": "Make slides"}, {"role": "assistant", "content": DECK_ANSWER}]})
    pages = []
    for _ in range(2):
        p = _window(ctx, server)
        p.evaluate("id => window.__rb.chatAboutPaper(id)", pid)
        expect(p.locator("#chat-log .md-visual-slides .sl-th").nth(1)).to_be_visible()
        p.wait_for_timeout(500)
        pages.append(p)
    return f"paper-{pid}", *pages


def test_a_slide_about_a_paper_typed_in_in_two_windows(ctx, server):
    key, a, b = _paper_decks(ctx, server)
    _in_slide(b)
    a.bring_to_front()
    _in_slide(a)
    a.evaluate("document.querySelector('#chat-log textarea:focus').setRangeText(' AAA', 1e6, 1e6, 'end'); document.activeElement.dispatchEvent(new Event('input', { bubbles: true }))")
    _until(lambda: _decks(server, key) == [" AAA"], a)
    b.bring_to_front()
    _type(b, " BBB", 100)
    assert b.evaluate("window.__stray") == ""
    assert b.locator("#chat-log textarea:focus").input_value().endswith(LAST + " BBB")
    _until(lambda: sorted(_decks(server, key)) == [" AAA", " BBB"], b)


@pytest.mark.parametrize("types", [False, True])
def test_a_conversation_begun_anew_beside_the_pdf_does_not_come_back(ctx, server, types):
    """It stays on the screen of the other window, and is the current one again only once you do something in it there."""
    key, _, app = _paper_decks(ctx, server)
    pdf = ctx.new_page()
    pdf.goto(f"{server['base']}/viewer/{key[6:]}")
    pdf.wait_for_function("window.RBDrafts && window.RBDrafts.lib")
    pdf.wait_for_timeout(500)
    _in_slide(app)
    app.evaluate("window.__box = document.activeElement")
    pdf.evaluate("document.querySelector('#askNew').click()")
    app.wait_for_timeout(600)
    assert app.evaluate("document.activeElement === window.__box")
    if types:
        _type(app, " AAA")
        app.wait_for_timeout(600)
    app.evaluate("document.activeElement.blur()")
    app.wait_for_timeout(800)
    expect(app.locator("#chat-log .md-visual-slides")).to_have_count(1)
    if types:  # (the one begun there stays a new one only until something is said in it)
        assert [_decks(server, t["key"]) for t in _call(server["base"], "GET", "/api/chats")] == [[" AAA"]]
    else:
        assert _kept(server, key) == []


def test_a_question_about_a_paper_does_not_bring_back_slides_changed_in_the_other_window(ctx, server):
    key, a, b = _paper_decks(ctx, server)
    b.evaluate(HOLD)
    _ask(b, "Asked in B?")
    b.wait_for_function("window.__rb.S.chatBusy")
    _in_slide(a)
    _type(a, " AAA")
    _until(lambda: _decks(server, key) == [" AAA"], a)
    b.evaluate("window.__release()")
    _ended(b)
    _until(lambda: _decks(server, key) == [" AAA"] and len(_kept(server, key)) == 4, b)
    expect(b.locator("#chat-log .md-visual-slides")).to_have_count(1)
    b.reload()
    b.wait_for_function("window.__rb && window.__rb.S.loaded && window.RBDrafts.lib")
    assert [m["role"] for m in _call(server["base"], "GET", f"/api/chats/{key}")["messages"]] == ["user", "assistant"] * 2


@pytest.mark.parametrize("pause", [0, 150, 300])
def test_the_last_letters_in_a_slide_are_there_when_the_window_is_closed_at_once(ctx, server, pause):
    page = _deck(ctx, server)
    _in_slide(page)
    _type(page, " the last words")
    page.wait_for_timeout(pause)
    page.close()
    page = _window(ctx, server)
    expect(page.locator("#chat-log .md-visual-slides")).to_have_count(1)
    _until(lambda: _decks(server) == [" the last words"], page)
    assert page.evaluate("window.__rb.S.chat.some((m) => m.content.includes(' the last words'))")
    page.wait_for_timeout(700)
    assert page.evaluate("Object.keys(localStorage).filter((k) => k.includes('/answer.'))") == []


def test_the_last_letters_go_to_the_answer_they_were_typed_in(ctx, server):
    """The same question twice, with equal slides; and New chat in another window, before a window is opened again."""
    had = [{"role": "user", "content": "Make slides"}, {"role": "assistant", "content": DECK_ANSWER}]
    _call(server["base"], "PUT", "/api/chats/library", {"messages": had * 2})
    page = _window(ctx, server)
    decks = page.locator("#chat-log .md-visual-slides")
    expect(decks).to_have_count(2)
    decks.first.locator(".sl-th").nth(1).click()
    decks.first.locator("textarea:visible").first.click()
    page.keyboard.press("Control+End")
    _type(page, " typed in the first")
    page.close()
    page = _window(ctx, server)
    _until(lambda: _decks(server) == [" typed in the first", ""], page)
    other = _window(ctx, server)
    expect(other.locator("#chat-log .md-visual-slides")).to_have_count(2)
    page.bring_to_front()
    _in_slide(page)
    _type(page, " and the last")
    page.close()
    other.locator("#btn-chat-clear").click()
    _until(lambda: _kept(server) == [], other)
    other.close()
    page = _window(ctx, server)
    past = lambda: [_decks(server, t["key"]) for t in _call(server["base"], "GET", "/api/chats") if t["key"].startswith("library~")]  # noqa: E731
    _until(lambda: [" typed in the first", " and the last"] in past(), page)


@pytest.mark.parametrize("about", ["library", "paper"])
def test_slides_typed_in_before_the_library_s_copy_has_come_are_there_once(ctx, server, about):
    """What the library had of the conversation then counted as said in another window: two decks, and both put away."""
    key = "library"
    if about == "paper":
        key = "paper-" + _call(server["base"], "POST", "/api/notes", {"type": "paper", "title": "Flow pulsing", "body": "x"})["id"]
    had = [{"role": "user", "content": "Make slides"}, {"role": "assistant", "content": DECK_ANSWER}]
    page = ctx.new_page()
    page.goto(server["base"] + "/")
    page.wait_for_function("window.__rb && window.__rb.S.loaded && window.RBDrafts.lib")
    if about == "paper":
        _call(server["base"], "PUT", f"/api/chats/{key}", {"messages": had})
    page.evaluate("""() => { const real = window.fetch; window.fetch = async (u, o) => { const r = await real(u, o);
      if ((!o || !o.method || o.method === 'GET') && String(u).includes('/api/chats/')) await new Promise((x) => setTimeout(x, 3000)); return r; }; }""")
    if about == "paper":
        page.evaluate("id => { document.querySelector('#btn-chat').click(); window.__rb.chatAboutPaper(id); }", key[6:])
    else:
        page.locator("#btn-chat").click()
        page.evaluate("(had) => { const rb = window.__rb; rb.S.chat = had; rb.renderChat(); void rb.persistChat(); }", had)
    _in_slide(page)
    _type(page, " to be put away", 20)
    page.wait_for_timeout(4000)
    _until(lambda: _decks(server, key) == [" to be put away"], page)
    page.locator("#btn-chat-clear").click()
    expect(page.locator("#chat-log .md-visual-slides")).to_have_count(0)
    _until(lambda: _kept(server, key) == [], page)
    past = [t["key"] for t in _call(server["base"], "GET", "/api/chats") if t["key"].startswith(key + "~")]
    assert [_decks(server, k) for k in past] == [[" to be put away"]]
    expect(page.locator(".toast", has_text="another window")).to_have_count(0)


def test_new_chat_right_after_typing_in_a_slide(ctx, server):
    page = _deck(ctx, server)
    _in_slide(page)
    _type(page, " to be put away")
    page.locator("#btn-chat-clear").click()
    expect(page.locator("#chat-log .md-visual-slides")).to_have_count(0)
    page.wait_for_timeout(1000)
    assert _kept(server) == []
    past = [t["key"] for t in _call(server["base"], "GET", "/api/chats") if t["key"].startswith("library~")]
    assert [_decks(server, k) for k in past] == [[" to be put away"]]


def test_typing_in_a_slide_of_a_long_deck_is_kept(ctx, server):
    """One of some thirty slides was too long for the pattern that looked for it in its answer: nothing typed in it was kept."""
    head, _, rest = DECK_ANSWER.partition("```slides\n")
    plan, _, tail = rest.partition("\n```")
    deck = json.loads(plan)
    deck["slides"] += [{"title": f"Slide {k}", "bullets": [f"Point {k}.{j} " + "words that fill the line (and more) " * 6 for j in range(6)]} for k in range(45)]
    answer = head + "```slides\n" + json.dumps(deck, indent=2) + "\n```" + tail
    assert len(answer) > 60_000
    _call(server["base"], "PUT", "/api/chats/library", {"messages": [{"role": "user", "content": "Make slides"}, {"role": "assistant", "content": answer}]})
    page = _window(ctx, server)
    expect(page.locator("#chat-log .md-visual-slides .sl-th").nth(1)).to_be_visible(timeout=20_000)
    _in_slide(page)
    _type(page, " and my own words")
    _until(lambda: any(LAST + " and my own words" in t for t in _kept(server)), page)
    page.close()
