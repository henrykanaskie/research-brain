"""One conversation in several windows, the PDF window too: an edit of an answer goes to that answer and is there once,
whoever made it and however late it is saved. Both versions are kept only when two windows edited the same text.

Run:  python -m pytest -q tests/e2e/test_one_conversation_e2e.py
"""
from __future__ import annotations

import json
import time

import pytest

pytest.importorskip("playwright.sync_api")
from playwright.sync_api import TimeoutError, expect  # noqa: E402

from test_notes_e2e import _call  # noqa: E402
from test_question_kept_e2e import _until  # noqa: E402
from test_slide_text_e2e import DECK_ANSWER, HEADINGS, MORE_ABOVE, _heading  # noqa: E402
from test_slide_typing_e2e import LAST, STRAY, TWICE, _ask, _decks, _ended, _in_slide, _kept, _type, _window, empty  # noqa: E402, F401

DECK = [{"role": "user", "content": "Make slides"}, {"role": "assistant", "content": DECK_ANSWER}]
# what is asked of the conversations takes ms() milliseconds longer
SLOW = """([methods, ms]) => { const real = window.fetch, wait = new Function('return ' + ms);
  window.fetch = async (u, o) => { if (String(u).includes('/api/chats/') && methods.includes((o && o.method) || 'GET')) await new Promise((r) => setTimeout(r, wait())); return real(u, o); }; }"""


def _put(server, messages, key="library"):
    _call(server["base"], "PUT", f"/api/chats/{key}", {"messages": messages})


def _paper(server, messages=DECK):
    pid = _call(server["base"], "POST", "/api/notes", {"type": "paper", "title": "Flow pulsing", "body": "x"})["id"]
    _put(server, messages, f"paper-{pid}")
    return pid


def _about(page, pid, decks=1):
    page.evaluate("id => window.__rb.chatAboutPaper(id)", pid)
    expect(page.locator("#chat-log .md-visual-slides")).to_have_count(decks)
    page.wait_for_timeout(500)
    return page


def _kept_here(page, pid):
    """As an earlier version left it: the paper's conversation in this browser's storage too."""
    page.evaluate("([id, had]) => localStorage.setItem(window.RBDrafts.at('paperChat.' + id), JSON.stringify(had))", [pid, DECK])


def _pdf(ctx, server, pid):
    page = ctx.new_page()
    page.goto(f"{server['base']}/viewer/{pid}?tab=ask")
    page.wait_for_function("window.RBDrafts && window.RBDrafts.lib")
    page.locator("#tabAsk").click()
    page.evaluate(STRAY)
    expect(page.locator("#askLog .am.ai").first).to_be_visible()
    return page


def _in_slide_beside_the_pdf(page):
    page.bring_to_front()
    deck = page.locator("#askLog .md-visual-slides").last
    expect(deck.locator(".sl-th").nth(1)).to_be_visible()
    page.wait_for_timeout(300)
    if not deck.locator("textarea:visible").count():
        deck.locator(".sl-th").nth(1).click()
    deck.locator("textarea:visible").first.click()
    page.keyboard.press("Control+End")


def _shown(page):
    """The line typed in of each version of the slides in an app window."""
    return page.evaluate("last => window.__rb.S.chat.map((m) => m.content || '').filter((t) => t.includes(last)).map((t) => t.split(last)[1].split('\"')[0])", LAST)


def test_slides_edited_beside_the_pdf_are_kept_and_shown_in_the_app(ctx, server):
    """Nothing in the PDF window heard of the edit: it was on the screen, and gone with the window."""
    pid = _paper(server)
    app, pdf = _about(_window(ctx, server), pid), _pdf(ctx, server, pid)
    _in_slide_beside_the_pdf(pdf)
    _type(pdf, " beside the PDF")
    _until(lambda: _decks(server, f"paper-{pid}") == [" beside the PDF"], pdf)
    _until(lambda: _shown(app) == [" beside the PDF"], app)
    _type(pdf, " and closed")
    pdf.close()
    pdf = _pdf(ctx, server, pid)
    _until(lambda: _decks(server, f"paper-{pid}") == [" beside the PDF and closed"], pdf)
    _in_slide_beside_the_pdf(pdf)
    assert pdf.evaluate("document.activeElement.value").endswith(" beside the PDF and closed")


@pytest.mark.parametrize("what", ["style", "edit", "caption"])
def test_a_figure_changed_beside_the_pdf_is_kept(ctx, server, what):
    chart = {"kind": "line", "title": "Thrust vs power", "data": [{"P": 1, "T": 52}, {"P": 2, "T": 98}, {"P": 3, "T": 141}],
             "x": {"field": "P", "title": "Power (kW)"}, "y": {"field": "T", "title": "Thrust (mN)"}}
    pid = _paper(server, [DECK[0], {"role": "assistant", "content": f"Here:\n\n```chart\n{json.dumps(chart)}\n```\n"}])
    pdf = _pdf(ctx, server, pid)
    box = pdf.locator("#askLog .md-visual-chart")
    expect(box.locator(".md-visual-fig svg")).to_be_visible(timeout=30000)
    pdf.wait_for_timeout(500)
    box.scroll_into_view_if_needed()
    box.hover()
    if what == "style":
        box.locator(".lk-btn").click()
        pdf.locator('.lk-menu [data-look="paper"]').click()
        said = '"look":"paper"'
    elif what == "caption":
        box.get_by_role("button", name="Caption").click()
        pdf.keyboard.type("Thrust rises")
        pdf.keyboard.press("Enter")
        said = "Thrust rises"
    else:
        box.locator(".fe-edit").click()
        sheet = pdf.locator(".fe-sheet")
        sheet.locator('.fe-words label:has(small:text-is("Thrust vs power")) input').fill("Force")
        sheet.get_by_role("button", name="Save").click()
        said = '"Force"'
    _until(lambda: said in _kept(server, f"paper-{pid}")[1].replace('": ', '":'), pdf)
    expect(box.locator(".md-visual-fig svg")).to_be_visible()


@pytest.mark.parametrize("about", ["library", "paper"])
@pytest.mark.parametrize("leaves", [True, False])
def test_slides_edited_in_turn_in_two_windows_are_there_once(ctx, server, about, leaves):
    """Each turn left another deck, and said that the answer had been changed in another window too."""
    if about == "library":
        key = "library"
        _put(server, DECK)
        pages = [_window(ctx, server) for _ in range(2)]
    else:
        pid = _paper(server)
        key = f"paper-{pid}"
        pages = [_about(_window(ctx, server), pid) for _ in range(2)]
    want = ""
    for turn in range(5):
        page = pages[turn % 2]
        _in_slide(page)
        assert page.evaluate("document.activeElement.value").endswith(LAST + want)
        _type(page, f" {turn}")
        want += f" {turn}"
        _until(lambda: _decks(server, key) == [want], page)
        if leaves:
            page.evaluate("document.activeElement.blur()")
        _until(lambda: pages[1 - turn % 2].evaluate("s => { const S = window.__rb.S; return S.chat.some((m) => m.content.includes(s)); }", want) or not leaves, page)
        page.wait_for_timeout(700)
    for page in pages:
        page.evaluate("document.activeElement.blur()")
        _until(lambda: _shown(page) == [want], page)
        expect(page.locator("#chat-log .md-visual-slides")).to_have_count(1)
        expect(page.locator(".toast", has_text=TWICE)).to_have_count(0)


def test_a_question_asked_before_the_library_s_copy_has_come(ctx, server):
    """One window: the slides edited in it stood beside the ones the library had."""
    pid = _paper(server)
    page = _window(ctx, server)
    _kept_here(page, pid)
    page.evaluate(SLOW, [["GET"], "1500"])
    page.locator("#btn-chat").click()
    page.evaluate("id => window.__rb.chatAboutPaper(id)", pid)
    _in_slide(page)
    _type(page, " mine", 20)
    _ask(page, "And the cost?")
    _ended(page)
    page.wait_for_timeout(2000)
    assert _decks(server, f"paper-{pid}") == [" mine"] == _shown(page)
    assert len(_kept(server, f"paper-{pid}")) == 4
    # asked while the conversation is still to come: it goes along to the AI, and the question comes after it
    page.reload()
    page.wait_for_function("window.__rb && window.__rb.S.loaded && window.RBDrafts.lib")
    page.evaluate(SLOW, [["GET"], "1500"])
    page.locator("#btn-chat").click()
    with page.expect_request("**/api/chat/stream") as sent:
        page.evaluate("id => { window.__rb.chatAboutPaper(id); void window.__rb.sendChat('And now?'); }", pid)
    assert [m["content"] for m in sent.value.post_data_json["history"]][::2] == ["Make slides", "And the cost?"]
    _ended(page)
    _until(lambda: _kept(server, f"paper-{pid}")[::2] == ["Make slides", "And the cost?", "And now?"], page)


def test_slides_about_a_paper_edited_while_the_browser_s_storage_is_full(ctx, server):
    pid = _paper(server)
    page = _window(ctx, server)
    _kept_here(page, pid)
    _about(page, pid)
    _in_slide(page)
    page.evaluate("""() => { let s = 'x'.repeat(1 << 20); for (let k = 0; s.length; ) { try { localStorage.setItem('fill' + k, s); k++; } catch { s = s.slice(0, s.length >> 1); } } }""")
    _type(page, " some words", 60)
    page.wait_for_timeout(1200)
    _type(page, " more", 60)
    page.evaluate("document.activeElement.blur()")
    page.wait_for_timeout(1500)
    page.evaluate("Object.keys(localStorage).filter((k) => k.startsWith('fill')).forEach((k) => localStorage.removeItem(k))")
    assert _decks(server, f"paper-{pid}") == [" some words more"] == _shown(page)


def test_letters_of_a_closed_window_go_to_their_own_conversation(ctx, server):
    """New chat in another window, and the same question asked there: the conversation was listed twice, with and without them."""
    _put(server, DECK)
    a, b = _window(ctx, server), _window(ctx, server)
    expect(b.locator("#chat-log .md-visual-slides")).to_have_count(1)
    a.evaluate(SLOW, [["PUT"], "60000"])
    _in_slide(a)
    _type(a, " last letters", 30)
    a.close()
    b.bring_to_front()
    b.locator("#btn-chat-clear").click()
    _until(lambda: _kept(server) == [], b)
    _ask(b, "Make slides")
    _ended(b)
    b.close()
    page = _window(ctx, server)
    past = lambda: [_decks(server, t["key"]) for t in _call(server["base"], "GET", "/api/chats") if "~" in t["key"]]  # noqa: E731
    _until(lambda: past() == [[" last letters"]], page)
    assert _kept(server)[0] == "Make slides" and len(_kept(server)) == 2 and _decks(server) == []


def test_every_letter_beside_the_pdf_stays_while_the_app_edits_the_same_slides(ctx, server):
    """The PDF window drew its conversation again, and the letters went to the page."""
    pid = _paper(server)
    app, pdf = _about(_window(ctx, server), pid), _pdf(ctx, server, pid)
    _in_slide_beside_the_pdf(pdf)
    _in_slide(app)
    _type(app, " app")
    _until(lambda: _decks(server, f"paper-{pid}") == [" app"], app)
    pdf.bring_to_front()
    _type(pdf, " mine and more")
    assert pdf.evaluate("window.__stray") == ""
    assert pdf.evaluate("document.activeElement.value").endswith(LAST + " mine and more")
    _until(lambda: _decks(server, f"paper-{pid}") == [" app", " mine and more"], pdf)
    pdf.evaluate("document.activeElement.blur()")
    expect(pdf.locator("#askLog .md-visual-slides")).to_have_count(2)


def test_saves_whose_replies_are_lost_leave_one_version(ctx, server):
    """Each of them left another deck, also once another window had edited it meanwhile."""
    _put(server, DECK)
    a, b = _window(ctx, server), _window(ctx, server)
    _in_slide(a)
    _in_slide(b)
    _type(b, " theirs")
    _until(lambda: _decks(server) == [" theirs"], b)
    a.evaluate("""() => { const real = window.fetch; window.__lost = true;
      window.fetch = async (u, o) => { const r = await real(u, o); if (window.__lost && o && o.method === 'PUT' && String(u).includes('/api/chats/')) throw new TypeError('Failed to fetch'); return r; }; }""")
    a.bring_to_front()
    for w in " one", " two", " three":
        _type(a, w)
        a.wait_for_timeout(700)
    a.evaluate("window.__lost = false")
    _type(a, " four")
    _until(lambda: sorted(_decks(server)) == [" one two three four", " theirs"], a)
    a.evaluate("document.activeElement.blur()")
    _until(lambda: sorted(_shown(a)) == sorted(_shown(b)) == [" one two three four", " theirs"], a)


def test_an_edit_goes_to_its_answer_while_saves_are_slow(ctx, server):
    """Two answers with the same slides, and messages put in above them while a save is under way: all of it was there twice."""
    _put(server, [*DECK, {"role": "user", "content": "Again"}, DECK[1]])
    page = _window(ctx, server)
    decks = page.locator("#chat-log .msg.assistant .md-visual-slides")
    expect(decks).to_have_count(2)
    page.evaluate(SLOW, [["PUT"], "300 + Math.random() * 1700"])
    page.wait_for_timeout(500)
    _heading(decks.first, "Cambria")
    page.evaluate(MORE_ABOVE)
    _heading(decks.nth(1), "Georgia")
    page.wait_for_timeout(6000)
    assert page.evaluate(HEADINGS) == ["", "Cambria", "Georgia"]
    assert [("Cambria" in t, "Georgia" in t) for t in _kept(server)[1::2]] == [(False, False), (True, False), (False, True)]
    assert _kept(server)[::2] == ["Asked in another window", "Make slides", "Again"]


def test_a_question_asked_as_an_answer_arrives_goes_after_it(ctx, server):
    """It stood between the other window's question and the answer to that, and was saved so."""
    asked = [{"role": "user", "content": "Asked there", "id": "w.1"}, {"role": "assistant", "content": "Answered there", "id": "w.2"}]
    _call(server["base"], "PUT", "/api/chats/library", {"messages": asked[:1], "gone": []})
    page = _window(ctx, server)
    _until(lambda: page.evaluate("window.__rb.S.chat.length") == 1, page)
    page.wait_for_timeout(500)
    page.evaluate(SLOW, [["GET"], "1200"])
    _call(server["base"], "PUT", "/api/chats/library", {"messages": asked, "gone": []})   # (the window reads it again)
    page.wait_for_timeout(400)
    _ask(page, "Asked here")
    _ended(page)
    page.wait_for_timeout(1500)
    shown = page.evaluate("window.__rb.S.chat.map((m) => m.content)")
    assert shown[:3] == ["Asked there", "Answered there", "Asked here"] and len(shown) == 4
    _until(lambda: _kept(server) == shown, page)


def test_what_an_older_copy_of_the_conversation_lacks_is_saved_again(ctx, server):
    """A sync program can bring one. The window had the rest and knew it was not kept, but saved it only the next time you came to it."""
    _put(server, DECK[:1])
    page = _window(ctx, server)
    _until(lambda: page.evaluate("window.__rb.S.chat.length") == 1, page)
    file = server["vault"] / "state" / "chats" / "library.json"
    before = file.read_bytes()
    _ask(page, "And then?")
    _ended(page)
    had = _kept(server)
    assert len(had) == 3
    file.write_bytes(before)
    page.evaluate("window.dispatchEvent(new Event('focus'))")
    _until(lambda: _kept(server) == had, page)


def _said_since(page):
    """The notices shown from now on, also those that are gone again."""
    page.evaluate("""() => { window.__said = []; new MutationObserver((ms) => ms.forEach((m) => { const t = m.target.closest && m.target.closest('#toast, .toast'); if (t) window.__said.push(t.innerText);
      m.addedNodes.forEach((n) => n.matches && n.matches('.toast') && window.__said.push(n.innerText)); })).observe(document.body, { childList: true, subtree: true }); }""")
    return lambda: page.evaluate("window.__said")


@pytest.mark.parametrize("how", ["New chat", "Delete"])
def test_a_conversation_ended_in_another_window_stays_and_goes_on_here(ctx, server, how):
    """It was gone from this window without a word, and after the next question there "this conversation went on in another window"."""
    _put(server, DECK)
    a, b = _window(ctx, server), _window(ctx, server)
    expect(b.locator("#chat-log .md-visual-slides")).to_have_count(1)
    said = _said_since(b)
    if how == "New chat":
        a.locator("#btn-chat-clear").click()
    else:
        a.locator("#btn-chat-history").click()
        a.locator(".pc-row.now .pc-del").click()
        a.keyboard.press("Escape")
    _until(lambda: a.evaluate("window.__rb.S.chat.length") == 0, a)
    _ask(a, "Something new")
    _ended(a)
    b.wait_for_timeout(500)
    assert b.evaluate("window.__rb.S.chat.map((m) => m.content)") == [m["content"].strip() for m in DECK] and said() == []
    _ask(b, "And then?")
    _ended(b)
    there = lambda: sorted(_kept(server, t["key"])[::2] for t in _call(server["base"], "GET", "/api/chats"))  # noqa: E731
    _until(lambda: there() == [["Make slides", "And then?"], ["Something new"]], b)
    assert b.evaluate("window.__rb.S.chat.filter((m) => m.role === 'user').map((m) => m.content)") == ["Make slides", "And then?"]
    now = _kept(server)[0]
    assert [x for x in said() if "Past chats" in x] == (["A new conversation was begun in another window. This one is kept in Past chats."] if now == "Something new" else [])
    _ask(a, "More of it")
    _ended(a)
    _until(lambda: there() == [["Make slides", "And then?"], ["Something new", "More of it"]], a)


def test_what_takes_the_place_of_a_conversation_does_so_while_it_is_saved(ctx, server):
    page = _window(ctx, server)
    page.evaluate(SLOW, [["PUT"], "700"])
    for name in ("First", "Second"):
        page.evaluate("""(name) => { const S = window.__rb.S; S.chat = [{ role: 'user', content: name }, { role: 'assistant', content: name + ' answer', passages: [] }];
          window.__rb.renderChat(); window.__rb.persistChat(); }""", name)
        page.wait_for_timeout(200)
    _until(lambda: _kept(server) == ["Second", "Second answer"], page)
    page.wait_for_timeout(900)
    assert page.evaluate("window.__rb.S.chat.map((m) => m.content)") == ["Second", "Second answer"] == _kept(server)


@pytest.mark.parametrize("does", ["Open", "Open, edited", "Delete the other", "Delete this"])
def test_past_chats_says_which_conversation_this_window_has(ctx, server, does):
    """The one begun in another window was said to be open here: a click on it did nothing, and Delete emptied this screen."""
    _put(server, DECK)
    a, b = _window(ctx, server), _window(ctx, server)
    b.locator("#btn-chat-clear").click()
    _until(lambda: b.evaluate("window.__rb.S.chat.length") == 0, b)
    _ask(b, "Something new")
    _ended(b)
    b.close()
    a.bring_to_front()
    a.wait_for_timeout(500)
    a.locator("#btn-chat-history").click()
    now, other = a.locator(".pc-row.now"), a.locator(".pc-row:not(.now)")
    expect(now).to_have_count(1)
    expect(now).to_contain_text("Make slides")
    expect(other).to_contain_text("Something new")
    here = lambda: a.evaluate("window.__rb.S.chat.filter((m) => m.role === 'user').map((m) => m.content)")  # noqa: E731
    there = lambda: sorted(x for t in _call(server["base"], "GET", "/api/chats") for x in _kept(server, t["key"])[:1])  # noqa: E731
    if does.startswith("Open"):
        if "edited" in does:  # (what is not saved yet makes this one the current one first)
            a.evaluate("() => { const m = window.__rb.S.chat[1]; m.content += ' Edited.'; }")
        other.click()
        _until(lambda: here() == ["Something new"], a)
        assert there() == ["Make slides", "Something new"]
        if "edited" in does:
            assert any(x.endswith("Edited.") for t in _call(server["base"], "GET", "/api/chats") for x in _kept(server, t["key"]))
        _ask(a, "More of it")
        _ended(a)
        _until(lambda: sorted(len(_kept(server, t["key"])) for t in _call(server["base"], "GET", "/api/chats")) == [2, 4], a)
    elif does == "Delete the other":
        other.locator(".pc-del").click()
        _until(lambda: there() == ["Make slides"], a)
        assert here() == ["Make slides"]
    else:
        now.locator(".pc-del").click()
        _until(lambda: there() == ["Something new"] and here() == [], a)
        a.keyboard.press("Escape")
        _ask(a, "A third")
        _ended(a)
        _until(lambda: there() == ["A third", "Something new"], a)


def test_delete_in_past_chats_is_of_the_one_in_the_list(ctx, server):
    """The list was open as another window began a new conversation, and that one was deleted."""
    _put(server, DECK)
    a, b = _window(ctx, server), _window(ctx, server)
    a.locator("#btn-chat-history").click()
    expect(a.locator(".pc-row.now")).to_have_count(1)
    b.locator("#btn-chat-clear").click()
    _until(lambda: b.evaluate("window.__rb.S.chat.length") == 0, b)
    _ask(b, "Something new")
    _ended(b)
    a.bring_to_front()
    a.locator(".pc-row.now .pc-del").click()
    expect(a.locator(".toast", has_text="Nothing was deleted")).to_be_visible()
    there = lambda: sorted(x for t in _call(server["base"], "GET", "/api/chats") for x in _kept(server, t["key"])[:1])  # noqa: E731
    expect(a.locator(".pc-row")).to_have_count(2)   # the list as it is now
    assert there() == ["Make slides", "Something new"] and a.evaluate("window.__rb.S.chat.length") == 2
    expect(a.locator(".pc-row.now")).to_contain_text("Make slides")
    # the reply comes after the next question is asked: that one begins a conversation of its own
    a.evaluate("() => { const real = window.fetch; window.fetch = async (u, o) => { const r = await real(u, o); if ((o || {}).method === 'DELETE') await new Promise((f) => setTimeout(f, 3000)); return r; }; }")
    a.locator(".pc-row.now .pc-del").click()
    _until(lambda: there() == ["Something new"], a)
    assert a.evaluate("window.__rb.S.chat.length") == 0
    a.keyboard.press("Escape")
    _ask(a, "A third")
    _ended(a)
    _until(lambda: there() == ["A third", "Something new"], a)


@pytest.mark.parametrize("more", [False, True])
def test_two_old_conversations_that_begin_alike_stay_two(ctx, server, more):
    """One was opened from Past chats as another window showed the other one: they were put together for good."""
    begin = [{"role": "user", "content": "Summarize my library"}] + ([{"role": "assistant", "content": "It is about thrusters."}, {"role": "user", "content": "Go on"}] if more else [])
    folder = server["vault"] / "state" / "chats"   # (as 3.1 left them)
    for key, ends in (("library~aaaa", ["On anodes"]), ("library", ["On walls", *(["And then?", "More walls"] if more else [])])):
        said = [*begin, *({"role": "user" if x == "And then?" else "assistant", "content": x} for x in ends)]
        (folder / f"{key}.json").write_text(json.dumps({"key": key, "title": "", "summary": "", "messages": said, "updated": time.time() - 60}), encoding="utf-8")
    a, b = _window(ctx, server), _window(ctx, server)
    there = lambda: sorted("|".join(_kept(server, t["key"])) for t in _call(server["base"], "GET", "/api/chats"))  # noqa: E731
    had = there()
    a.bring_to_front()
    a.locator("#btn-chat-history").click()
    a.locator(".pc-row:not(.now)").click()
    _until(lambda: a.evaluate("window.__rb.S.chat.at(-1).content") == "On anodes", a)
    b.bring_to_front()
    b.wait_for_timeout(1500)
    assert there() == had and b.evaluate("window.__rb.S.chat.some((m) => m.content === 'On walls') && !window.__rb.S.chat.some((m) => m.content === 'On anodes')")
    _ask(b, "More on walls")
    _ended(b)
    _until(lambda: [("More on walls" in t, "On walls" in t, "On anodes" in t) for t in there()] in ([(False, False, True), (True, True, False)], [(True, True, False), (False, False, True)]), b)


def test_delete_of_one_that_was_put_away_meanwhile_says_so(ctx, server):
    _put(server, DECK)
    a, b = _window(ctx, server), _window(ctx, server)
    a.locator("#btn-chat-history").click()
    expect(a.locator(".pc-row.now")).to_have_count(1)
    b.locator("#btn-chat-clear").click()
    _until(lambda: b.evaluate("window.__rb.S.chat.length") == 0, b)
    a.bring_to_front()
    a.locator(".pc-row.now .pc-del").click()
    expect(a.locator(".toast", has_text="Nothing was deleted")).to_be_visible()
    expect(a.locator(".pc-row.now")).to_have_count(1)
    assert a.evaluate("window.__rb.S.chat.length") == 2
    a.locator(".pc-row.now .pc-del").click()
    _until(lambda: _call(server["base"], "GET", "/api/chats") == [], a)


@pytest.mark.parametrize("pause", [0, 250])
def test_a_double_click_on_delete_deletes_one(ctx, server, pause):
    """Conversations of an earlier version that begin with the same question."""
    for answer in ("One", "Two", "Three"):
        _put(server, [{"role": "user", "content": "Summarize my library"}, {"role": "assistant", "content": answer}])
        _call(server["base"], "POST", "/api/chats/library/put-away", {"ids": [_call(server["base"], "GET", "/api/chats/library")["messages"][0]["id"]]})
    page = _window(ctx, server)
    page.locator("#btn-chat-history").click()
    expect(page.locator(".pc-row")).to_have_count(3)
    box = page.locator(".pc-row").nth(1).locator(".pc-del").bounding_box()
    page.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
    for n in (1, 2):
        page.mouse.down(click_count=n)
        page.mouse.up(click_count=n)
        page.wait_for_timeout(pause)
    page.wait_for_timeout(1000)
    assert sorted(_kept(server, t["key"])[1] for t in _call(server["base"], "GET", "/api/chats")) == ["One", "Three"]
    expect(page.locator(".pc-row")).to_have_count(2)


def test_what_is_deleted_while_it_is_saved_stays_deleted(ctx, server):
    _put(server, DECK)
    page = _window(ctx, server)
    page.evaluate(SLOW, [["PUT"], "2500"])
    page.evaluate("() => { window.__rb.S.chat.push({ role: 'user', content: 'More' }, { role: 'assistant', content: 'Of it', passages: [] }); window.__rb.persistChat(); }")
    page.locator("#btn-chat-history").click()
    page.locator(".pc-row.now .pc-del").click()
    _until(lambda: _call(server["base"], "GET", "/api/chats") == [], page)
    page.wait_for_timeout(3500)
    assert _call(server["base"], "GET", "/api/chats") == [] and page.evaluate("window.__rb.S.chat.length") == 0


@pytest.mark.parametrize("how", ["New chat", "Delete"])
def test_new_chat_says_where_the_last_one_is(ctx, server, how):
    """"The last one is in Past chats" was said of one that was deleted in another window."""
    _put(server, DECK)
    a, b = _window(ctx, server), _window(ctx, server)
    for p in (a, b):
        _until(lambda p=p: p.evaluate("window.__rb.S.chat.length") == 2, p)
    a.locator("#btn-chat-history" if how == "Delete" else "#btn-chat-clear").click()
    if how == "Delete":
        a.locator(".pc-row.now .pc-del").click()
    _until(lambda: a.evaluate("window.__rb.S.chat.length") == 0, a)
    said = _said_since(b)
    b.locator("#btn-chat-clear").click()
    _until(lambda: b.evaluate("window.__rb.S.chat.length") == 0, b)
    _until(lambda: any("Started a new conversation" in x for x in said()), b)
    assert any("is in Past chats" in x for x in said()) == (how == "New chat") == bool(_call(server["base"], "GET", "/api/chats"))


def test_new_chat_in_the_app_leaves_the_paper_s_conversation_beside_its_pdf(ctx, server):
    pid = _paper(server)
    app, pdf = _about(_window(ctx, server), pid), _pdf(ctx, server, pid)
    app.locator("#btn-chat-clear").click()
    _until(lambda: app.evaluate("window.__rb.S.chat.length") == 0, app)
    pdf.wait_for_timeout(700)
    expect(pdf.locator("#askLog .md-visual-slides")).to_have_count(1)
    _in_slide_beside_the_pdf(pdf)
    _type(pdf, " goes on")
    _until(lambda: [_decks(server, t["key"]) for t in _call(server["base"], "GET", "/api/chats") if "paper-" + pid in t["key"]] == [[" goes on"]], pdf)


CHART = [{"role": "user", "content": "Plot it"}, {"role": "assistant", "content": "Here:\n\n```chart\n" + json.dumps({
    "kind": "line", "title": "Thrust vs power", "data": [{"P": 1, "T": 52}, {"P": 2, "T": 98}, {"P": 3, "T": 141}],
    "x": {"field": "P", "title": "Power (kW)"}, "y": {"field": "T", "title": "Thrust (mN)"}}) + "\n```\n"}]


def _chart(page):
    """The figure, drawn, with the pointer on it."""
    page.bring_to_front()
    box = page.locator("#chat-log .md-visual-chart, #askLog .md-visual-chart").first
    expect(box.locator(".md-visual-fig svg")).to_be_visible(timeout=30000)
    page.wait_for_timeout(500)
    box.scroll_into_view_if_needed()
    box.hover()
    return box


def _sheet(page):
    """Edit figure, with another title typed in it."""
    _chart(page).locator(".fe-edit").click()
    sheet = page.locator(".fe-sheet")
    sheet.locator('.fe-words label:has(small:text-is("Thrust vs power")) input').fill("My own title")
    return sheet


@pytest.mark.parametrize("about", ["library", "paper"])
def test_a_figure_edited_while_another_window_gave_it_a_caption(ctx, server, about):
    """Save said "Figure saved" and closed, and the edit was nowhere: the answer no longer had the figure it was made from."""
    if about == "library":
        key = "library"
        _put(server, CHART)
        a, b = _window(ctx, server), _window(ctx, server)
    else:
        pid = _paper(server, CHART)
        key = f"paper-{pid}"
        a, b = _pdf(ctx, server, pid), _window(ctx, server)
        b.evaluate("id => window.__rb.chatAboutPaper(id)", pid)
    sheet = _sheet(b)
    _chart(a).get_by_role("button", name="Caption").click()
    a.keyboard.type("Said elsewhere")
    a.keyboard.press("Enter")
    _until(lambda: "Said elsewhere" in _kept(server, key)[1], a)
    _until(lambda: b.evaluate("window.__rb.S.chat[1].content").count("Said elsewhere") == 1, b)
    b.bring_to_front()
    sheet.get_by_role("button", name="Save").click()
    _until(lambda: [("My own title" in t, "Said elsewhere" in t) for t in _kept(server, key)[1:]] == [(False, True), (True, False)], b)
    expect(sheet).to_have_count(0)
    expect(b.locator(".toast", has_text=TWICE)).to_contain_text("Yours is the second")
    expect(b.locator("#chat-log .md-visual-chart")).to_have_count(2)


def test_a_figure_s_edit_stays_in_its_sheet_when_the_answer_cannot_take_it(ctx, server):
    _put(server, CHART)
    b = _window(ctx, server)
    sheet = _sheet(b)
    b.evaluate("window.__rb.S.chat.length = 0; window.__rb.renderChat()")   # (the answer is gone)
    sheet.get_by_role("button", name="Save").click()
    expect(b.locator(".toast", has_text="That edit wasn’t kept")).to_be_visible()
    assert b.locator(".toast", has_text="Figure saved").count() == 0
    expect(sheet.locator('.fe-words label:has(small:text-is("Thrust vs power")) input')).to_have_value("My own title")


@pytest.mark.parametrize("beside", [False, True])   # (in the app, and beside the PDF)
def test_the_cursor_stays_where_it_was_as_another_window_types_in_the_same_slide(ctx, server, beside):
    """It went to the end of the text, and what was typed next landed there."""
    pid = _paper(server)
    a = _about(_window(ctx, server), pid)
    b = _pdf(ctx, server, pid) if beside else _about(_window(ctx, server), pid)
    (_in_slide_beside_the_pdf if beside else _in_slide)(b)
    b.evaluate("document.hasFocus = () => false")   # (you are in the other window meanwhile)
    at = lambda: b.evaluate("(() => { const t = document.activeElement; return [t.value.slice(0, t.selectionStart), t.value.slice(t.selectionEnd)]; })()")  # noqa: E731
    for _ in range(len("damps it")):
        b.keyboard.press("ArrowLeft")
    before, after = at()
    assert after == "damps it"
    _in_slide(a)
    _type(a, " at the end")
    _until(lambda: at() == [before, "damps it at the end"], b)
    a.keyboard.press("Control+Home")
    _type(a, "First. ")
    _until(lambda: at() == ["First. " + before, "damps it at the end"], b)
    b.bring_to_front()
    _type(b, "now ")
    _until(lambda: "Pulsing now damps it at the end" in _kept(server, f"paper-{pid}")[1], b)


@pytest.mark.parametrize("beside", [False, True])
def test_the_box_you_type_in_stays_in_sight_as_an_answer_comes_from_another_window(ctx, server, beside):
    """The chat followed its end, and the slide being typed in was far above it."""
    said = [x for i in range(4) for x in ({"role": "user", "content": f"Question {i}"}, {"role": "assistant", "content": f"Answer {i}. " + "The breathing mode is an oscillation. " * 12})]
    pid = _paper(server, [*said, *DECK])
    b = _pdf(ctx, server, pid) if beside else _about(_window(ctx, server), pid)
    (_in_slide_beside_the_pdf if beside else _in_slide)(b)
    _type(b, " typed")
    b.wait_for_timeout(1200)
    top = lambda: b.evaluate("document.activeElement.getBoundingClientRect().top")  # noqa: E731
    was, key = top(), f"paper-{pid}"
    _until(lambda: _decks(server, key) == [" typed"], b)
    there = _call(server["base"], "GET", f"/api/chats/{key}")["messages"]
    _call(server["base"], "PUT", f"/api/chats/{key}", {"gone": [], "messages": [*there, {"role": "user", "content": "Asked there", "id": "x.1"},
                                                        {"role": "assistant", "content": "And so on.\n\n" * 40, "id": "x.2"}]})
    expect(b.locator("#chat-log, #askLog").get_by_text("Asked there")).to_have_count(1)
    b.wait_for_timeout(1500)
    _type(b, " more")
    b.wait_for_timeout(1000)
    assert abs(top() - was) < 40, (was, top())


@pytest.mark.parametrize("beside", [False, True])
def test_a_save_that_failed_is_tried_again_by_itself(ctx, server, beside):
    """It waited for the next letter, and the notice went while the words were not saved."""
    pid = _paper(server)
    page = _pdf(ctx, server, pid) if beside else _about(_window(ctx, server), pid)
    down = [True]
    page.route("**/api/chats/**", lambda r: r.fulfill(status=503, json={"detail": "The file can't be opened just now."}) if r.request.method == "PUT" and down else r.fallback())
    (_in_slide_beside_the_pdf if beside else _in_slide)(page)
    _type(page, " typed")
    notice = page.locator("#toast.show, .toast", has_text="could not be saved")
    expect(notice).to_be_visible()
    page.wait_for_timeout(13000)
    expect(notice).to_be_visible()
    assert _decks(server, f"paper-{pid}") == [""]
    down.clear()
    _until(lambda: _decks(server, f"paper-{pid}") == [" typed"], page)
    expect(notice).to_have_count(0, timeout=15000)


WORDS = "last => [...new Set(window.__rb.S.chat.map((m) => m.content || '').filter((t) => t.includes(last)).map((t) => t.split(last)[1].split('\"')[0]))].sort()"


@pytest.mark.parametrize("ms", [0, 900])
def test_three_windows_at_once_lose_nothing(ctx, server, ms):
    """The app twice and the PDF window, each typing in the same slides, asking, beginning anew and closing while saves are
    slow: every word and question is kept, once, in its own conversation, and the windows show what the library has."""
    pid = _paper(server)
    key = f"paper-{pid}"
    a, b, pdf = _about(_window(ctx, server), pid), _about(_window(ctx, server), pid), _pdf(ctx, server, pid)
    for page in (a, b, pdf):
        page.evaluate(SLOW, [["GET", "PUT", "POST"], str(ms)])
    log = lambda page: "#askLog" if page is pdf else "#chat-log"  # noqa: E731

    def type_in(page, n, words):
        page.bring_to_front()
        deck = page.locator(f"{log(page)} .md-visual-slides").nth(n)
        for _ in range(20):  # (it can be drawn again just then, with what another window typed)
            try:
                if not deck.locator("textarea:visible").count():
                    deck.locator(".sl-th").nth(1).click(timeout=1500)
                deck.locator("textarea:visible").first.click(timeout=1500)
                break
            except TimeoutError:
                continue
        page.keyboard.press("Control+End")
        _type(page, words, 20)
        assert words in page.evaluate("document.activeElement.value")

    def settled():
        for page in (a, b, pdf):
            page.evaluate("document.activeElement.blur()")
        _until(lambda: a.evaluate(WORDS, LAST) == b.evaluate(WORDS, LAST) == sorted(_decks(server, key)), a)
        a.wait_for_timeout(700 + 3 * ms)
        assert a.evaluate(WORDS, LAST) == b.evaluate(WORDS, LAST) == sorted(_decks(server, key))
        return _decks(server, key)
    type_in(pdf, 0, " p1")
    type_in(a, 0, " a1")       # of the same slides or of those with p1, as it comes
    type_in(pdf, 0, " p2")
    type_in(a, 0, " a2")
    type_in(pdf, 0, " p3")
    type_in(a, 0, " a3")
    decks = settled()
    assert all(any(w in d for d in decks) for w in (" p1", " p2", " p3", " a1", " a2", " a3")), decks
    words = [set(d.split()) for d in decks]
    assert not any(x <= y for i, x in enumerate(words) for j, y in enumerate(words) if i != j), decks
    _ask(b, "And the cost?")
    type_in(a, 0, " a4")
    _ended(b)
    decks = settled()
    assert sum(" a4" in d for d in decks) == 1 and _kept(server, key).count("And the cost?") == 1
    type_in(a, 0, " a5")
    a.locator("#btn-chat-clear").click()   # New chat, with the last letters on their way
    _until(lambda: a.evaluate("window.__rb.S.chat.length") == 0, a)
    a.close()
    b.evaluate("document.activeElement.blur()")
    there = lambda: {t["key"]: _kept(server, t["key"]) for t in _call(server["base"], "GET", "/api/chats")}  # noqa: E731
    _until(lambda: [sum(" a5" in t for t in said) for said in there().values()] == [1], b)
    [said] = there().values()
    assert said.count("And the cost?") == 1 and len([t for t in said if LAST in t]) == len(decks)
    assert pdf.evaluate("window.__stray") == ""
