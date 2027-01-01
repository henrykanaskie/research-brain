"""What is typed in a form (a fragment, an idea card, a line of memory, a week, a search, a recall) is kept in the browser with
the library it is of until it is saved or cancelled (static/drafts.js typing), nothing of one library is written into another,
and what lies under the cover "another library open now" takes no keys (static/live.js).

Run:  python -m pytest -q tests/e2e/test_typed_kept_e2e.py
"""
from __future__ import annotations

import pytest

pytest.importorskip("playwright.sync_api")
from playwright.sync_api import expect  # noqa: E402

from test_data_safety_e2e import _call, _page  # noqa: E402
from test_note_draft_e2e import _loaded_again, pytestmark, server  # noqa: E402,F401
from test_viewer_words_e2e import _paper  # noqa: E402

WORDS = "an hour of thought about this passage"
KEPT = "w => Object.entries(localStorage).some(([k, v]) => k.startsWith('rb.draft.') && v.includes(w))"


def _open(page, pid):
    page.wait_for_function("window.RBDrafts.lib && window.__rb.S.loaded")
    page.evaluate("id => window.__rb.openNote(id)", pid)
    expect(page.locator("#panel .ic-sec [data-act=ideas-add]")).to_be_visible()


def _fragment(page):
    page.locator("#panel button", has_text="Add fragment").first.click()
    form = page.locator("form.frag-form")
    expect(form).to_be_visible()
    return form, form.locator("textarea").nth(0), form.locator("input"), form.locator("textarea").nth(1)


def _type_fragment(page):
    form, quote, where, note = _fragment(page)
    quote.fill("Ions enter the sheath")
    where.fill("p. 4")
    note.fill(WORDS)
    return form


def _fragments(server, pid):
    return _call(server.base, "GET", f"/api/notes/{pid}")[1].get("fragments") or []


def _other(server, page, pid):
    """Another library, which has a paper with the same id, is opened under the window."""
    server.crash()
    server.start("other")
    assert _paper(server) == pid
    expect(page.locator("#rb-stopped")).to_contain_text("another library open now", timeout=40000)


def _nowhere(server, library, words=WORDS):
    return not [p for p in (server.folder / library).rglob("*") if p.is_file() and words.encode() in p.read_bytes()]


def test_a_fragment_being_typed_is_back_after_a_reload_until_it_is_added(ctx, server):
    pid = _paper(server)
    page = _page(ctx, server)
    _open(page, pid)
    _type_fragment(page)
    _loaded_again(page)
    expect(page.locator(".toast", has_text="has not been saved")).to_contain_text("Sheath")
    _open(page, pid)
    form, quote, where, note = _fragment(page)
    expect(note).to_have_value(WORDS)
    expect(quote).to_have_value("Ions enter the sheath")
    expect(where).to_have_value("p. 4")
    form.locator("button[type=submit]").click()
    expect(page.locator(".toast", has_text="Fragment added")).to_be_visible()
    assert [f["body"].strip() for f in _fragments(server, pid)] == [WORDS]
    assert not page.evaluate(KEPT, WORDS)
    _loaded_again(page)
    _open(page, pid)
    expect(_fragment(page)[3]).to_have_value("")
    assert not page.errors


def test_a_fragment_that_was_cancelled_is_not_kept_and_one_that_was_put_aside_is(ctx, server):
    pid = _paper(server)
    page = _page(ctx, server)
    _open(page, pid)
    form = _type_fragment(page)
    note = form.locator("textarea").nth(1)
    note.evaluate("el => { window.__box = el; }")
    page.evaluate("window.__rb.reloadCur()")  # the panel is drawn again, as when the paper changes somewhere else
    assert page.evaluate("document.activeElement === window.__box"), "the box being typed in went away"
    page.locator("#search-input").click()
    page.wait_for_function("!window.__box.isConnected")  # drawn once you are out of it: the form is there with its words
    expect(note).to_be_visible()
    expect(note).to_have_value(WORDS)
    form.get_by_role("button", name="Cancel").click()
    assert not page.evaluate(KEPT, WORDS)
    expect(_fragment(page)[3]).to_have_value("")


def test_a_fragment_is_not_added_to_another_library_and_is_back_in_its_own(ctx, server):
    pid = _paper(server)
    page = _page(ctx, server)
    _open(page, pid)
    form = _type_fragment(page)
    _other(server, page, pid)
    assert page.evaluate(KEPT, WORDS)
    assert page.evaluate("document.querySelector('#rb-stopped').contains(document.activeElement)")
    page.keyboard.press("Control+Enter")
    page.keyboard.press("n")
    page.keyboard.press("Tab")
    assert not page.evaluate("document.querySelector('form.frag-form').contains(document.activeElement)")
    # (and when the window has not noticed yet)
    with page.expect_response(lambda r: r.request.method == "POST" and r.url.endswith("/api/notes")) as sent:
        form.evaluate("f => f.requestSubmit()")
    assert sent.value.status == 409 and "another library open" in sent.value.json()["detail"]
    assert _nowhere(server, "other") and not _fragments(server, pid)
    # opening its own library again, or stopping, is not held back
    assert page.evaluate("['profiles/switch', 'quit', 'notes'].map((x) => Object.keys(RBDrafts.says('POST', '/api/' + x)).length)") == [0, 0, 1]
    page.get_by_role("button", name="Show the library that is open").click()
    page.wait_for_function("window.RBDrafts && window.RBDrafts.lib.endsWith('other')")
    _open(page, pid)
    expect(_fragment(page)[3]).to_have_value("")  # not shown in the other one
    server.crash()
    server.start()
    _loaded_again(page)
    _open(page, pid)
    expect(_fragment(page)[3]).to_have_value(WORDS)


def test_the_window_takes_keys_again_once_its_library_is_back(ctx, server):
    pid = _paper(server)
    page = _page(ctx, server)
    _open(page, pid)
    form = _type_fragment(page)
    _other(server, page, pid)
    server.crash()
    server.start()
    expect(page.locator("#rb-stopped")).to_have_count(0, timeout=15000)
    note = form.locator("textarea").nth(1)
    expect(note).to_be_focused()
    page.keyboard.press("Control+Enter")
    expect(page.locator(".toast", has_text="Fragment added")).to_be_visible()
    assert len(_fragments(server, pid)) == 1


def test_an_idea_card_being_written_is_back_after_a_reload_until_it_is_saved(ctx, server):
    pid = _paper(server)
    page = _page(ctx, server)
    _open(page, pid)
    form = page.locator("form.ic-form")
    page.locator("[data-act=ideas-add]").click()
    form.locator("select").select_option("quantity")
    form.locator("textarea").first.fill(WORDS)
    form.get_by_label("Unit").fill("eV")
    _loaded_again(page)
    _open(page, pid)
    page.locator("[data-act=ideas-add]").click()
    expect(form.locator("textarea").first).to_have_value(WORDS)
    expect(form.locator("select")).to_have_value("quantity")
    expect(form.get_by_label("Unit")).to_have_value("eV")
    form.locator("select").select_option("claim")
    form.get_by_role("button", name="Add card").click()
    expect(page.locator(".toast", has_text="Card added")).to_be_visible()
    assert not page.evaluate(KEPT, WORDS)
    page.locator("[data-act=ideas-add]").click()
    expect(form.locator("textarea").first).to_have_value("")
    form.locator("textarea").first.fill("given up")
    form.get_by_role("button", name="Cancel").click()
    assert not page.evaluate(KEPT, "given up")


def test_an_edited_idea_card_that_was_kept_is_not_saved_over_a_newer_one(ctx, server):
    pid = _paper(server)
    _call(server.base, "POST", f"/api/papers/{pid}/cards", {"kind": "claim", "text": "as first written"})
    cid = _call(server.base, "GET", f"/api/papers/{pid}/cards")[1]["cards"][0]["id"]
    page = _page(ctx, server)
    _open(page, pid)
    form = page.locator("form.ic-form")
    page.locator("[data-act=edit]").click()
    form.locator("textarea").first.fill(WORDS)
    _call(server.base, "PATCH", f"/api/cards/{cid}", {"text": "written somewhere else"})
    _loaded_again(page)
    _open(page, pid)
    page.locator("[data-act=edit]").click()
    expect(form.locator("textarea").first).to_have_value(WORDS)
    form.get_by_role("button", name="Save").click()
    expect(page.locator(".changed-now")).to_contain_text("written somewhere else")
    # the card is gone: the words can still become a note
    _call(server.base, "DELETE", f"/api/cards/{cid}")
    _loaded_again(page)
    page.locator(".toast", has_text=WORDS).get_by_role("button", name="Save as a new note").click()
    page.wait_for_function("window.__rb.S.cur")
    assert WORDS in page.evaluate("window.__rb.S.cur.body") and not page.evaluate(KEPT, WORDS)


def test_what_was_typed_is_shown_also_when_its_window_takes_long_to_close(ctx, server):
    """A window that is closing counts as open for a while on a slow computer, and the box looked once."""
    base = server.base
    _call(base, "PUT", "/api/weeks/settings", {"on": True})
    wk = _call(base, "GET", "/api/weeks")[1]["current"]
    _call(base, "POST", f"/api/weeks/{wk}/entries", {"text": "slowly closing"})

    def box(page):
        page.wait_for_function("window.RBDrafts.lib && window.__rb.S.loaded")
        page.evaluate("window.RB.commands.run('weeks.open')")
        page.locator(".wk-entry", has_text="slowly closing").hover()
        page.locator(".wk-entry", has_text="slowly closing").locator(".wk-edit").click()
        return page.locator(".wk-entry textarea")
    a, b = _page(ctx, server), _page(ctx, server)
    box(a).fill(WORDS)
    there = box(b)
    b.wait_for_timeout(3500)
    expect(there).to_have_value("slowly closing")   # the window is open, so these are its words
    a.close()
    expect(there).to_have_value(WORDS)
    b.locator(".wk-entry", has=b.locator("textarea")).get_by_role("button", name="Cancel").click()
    assert not b.evaluate(KEPT, WORDS)


def test_the_cursor_does_not_go_back_to_a_box_that_was_just_opened(ctx, server):
    """What was typed in the next box went into the first one, when that took a moment to open."""
    page = _page(ctx, server)
    page.wait_for_function("window.RBDrafts.lib && window.__rb.S.loaded")
    page.locator("#chat-input, #btn-finder").first.focus()
    there = page.evaluate("""async () => { document.querySelector('#btn-finder').click();
      while (!document.querySelector('.fp-form textarea')) await null;
      document.querySelector('.fp-form textarea').focus();
      await new Promise((r) => setTimeout(r, 300)); return document.activeElement.tagName; }""")
    assert there == "TEXTAREA"
    page.keyboard.press("Escape")
    expect(page.locator("#fp-topic")).to_have_count(0)
    page.locator("#btn-finder").click()
    expect(page.locator("#fp-topic")).to_be_focused()   # it is where you begin


def test_the_boxes_of_memory_weeks_the_search_and_writing_help_keep_what_is_typed(ctx, server):
    base = server.base
    _call(base, "PUT", "/api/weeks/settings", {"on": True})
    wk = _call(base, "GET", "/api/weeks")[1]["current"]
    _call(base, "POST", f"/api/weeks/{wk}/entries", {"text": "first line"})
    _call(base, "POST", "/api/memory/about", {"text": "I study one thing"})
    nid = _call(base, "POST", "/api/notes", {"type": "note", "title": "Plan", "body": "x"})[1]["id"]
    page = _page(ctx, server)

    def boxes():
        page.wait_for_function("window.RBDrafts.lib && window.__rb.S.loaded")
        page.evaluate("window.RB.commands.run('weeks.open')")
        page.locator(".wk-entry", has_text="first line").hover()
        page.locator(".wk-entry", has_text="first line").locator(".wk-edit").click()
        page.locator(".mm-ab", has_text="I study one thing").get_by_role("button", name="Edit").click()
        yield page.locator(".wk-entry textarea")
        yield page.locator("li.mm-ab input")
        yield page.locator(".wk-add-in")
        yield page.get_by_placeholder("Add something for it to remember")
        page.locator(".mm-head").get_by_role("button", name="Close").click()
        page.locator("#btn-finder").click()
        yield page.locator("#fp-topic")
        yield page.locator(".fp-form textarea")
        page.keyboard.press("Escape")
        page.evaluate("id => window.__rb.openNote(id)", nid)
        yield page.locator("#wr-sec textarea")
    for i, box in enumerate(boxes()):
        box.fill(f"{WORDS} {i}")
        if i == 2:
            page.locator(".wk-keep input").check()
    _loaded_again(page)
    for i, box in enumerate(boxes()):
        expect(box).to_have_value(f"{WORDS} {i}")
        if i == 2:
            expect(page.locator(".wk-keep input")).to_be_checked()
    page.evaluate("window.RB.commands.run('weeks.open')")
    page.locator(".wk-add-btn").click()
    expect(page.locator(".wk-entry", has_text=f"{WORDS} 2")).to_be_visible()
    page.locator(".wk-entry", has=page.locator("textarea")).get_by_role("button", name="Save").click()
    expect(page.locator(".wk-entry", has_text=f"{WORDS} 0")).to_be_visible()
    page.locator("li.mm-ab").get_by_role("button", name="Cancel").click()
    page.get_by_placeholder("Add something for it to remember").press("Enter")
    expect(page.locator(".mm-ab", has_text=f"{WORDS} 3")).to_be_visible()
    for i in range(4):
        assert not page.evaluate(KEPT, f"{WORDS} {i}")
    assert not page.errors


def test_what_is_recalled_in_a_review_is_back_until_it_is_graded(ctx, server):
    _call(server.base, "POST", "/api/notes", {"type": "paper", "title": "Sheath", "body": "x", "summary": "The sheath accelerates ions to the Bohm speed."})
    page = _page(ctx, server)
    page.wait_for_function("window.RBDrafts.lib && window.__rb.S.loaded")
    page.evaluate("window.__rb.openReview()")
    page.locator("#rv-recall").fill(WORDS)
    _loaded_again(page)
    page.wait_for_function("window.RBDrafts.lib && window.__rb.S.loaded")
    page.evaluate("window.__rb.openReview()")
    expect(page.locator("#rv-recall")).to_have_value(WORDS)
    page.locator("#rv-recall").press("Control+Enter")
    page.locator(".rv-grade.good").click()
    expect(page.locator(".rv-done, #rv-recall").first).to_be_visible()
    page.wait_for_function(f"!({KEPT})({WORDS!r})")


def _start(page):
    _loaded_again(page)
    page.wait_for_function("window.RBDrafts.lib && window.__rb.S.loaded")


def _private_note(page, server, words):
    """The offer says that the note will be private; the note made of it is."""
    said = page.locator(".toast", has_text=words)
    expect(said).to_be_visible()
    told = said.inner_text()
    said.get_by_role("button", name="Save as a new note").click()
    page.wait_for_function("w => window.__rb.S.cur && window.__rb.S.cur.body.includes(w)", arg=words)
    note = _call(server.base, "GET", f"/api/notes/{page.evaluate('window.__rb.S.cur.id')}")[1]
    assert note["private"] is True and note["type"] == "note"
    assert "private" in told
    page.wait_for_function(f"!({KEPT})({words!r})")


@pytest.mark.parametrize("kind", ["fragment", "card", "note", "highlight"])
def test_words_of_something_that_is_gone_become_a_private_note(ctx, server, kind):
    # (a paper and a note that may be shared: neither says that what is typed in them may be)
    nid = _call(server.base, "POST", "/api/notes", {"type": "note" if kind == "note" else "paper", "title": "Sheath", "body": "x", "private": False})[1]["id"]
    page = _page(ctx, server)
    page.wait_for_function("window.RBDrafts.lib && window.__rb.S.loaded")
    if kind in ("fragment", "card"):
        _open(page, nid)
    if kind == "fragment":
        _type_fragment(page)
    elif kind == "card":
        page.locator("[data-act=ideas-add]").click()
        page.locator("form.ic-form .chk input").uncheck()
        page.locator("form.ic-form textarea").first.fill(WORDS)
    else:  # as a window that was closed left it
        page.evaluate("([what, d]) => RBDrafts.set(what, d)", ["note." + nid, {"title": "Sheath", "type": "note", "private": False, "patch": {"body": WORDS}, "revs": {}}]
                      if kind == "note" else [f"hl.{nid}:new", {"title": "Sheath", "quote": "Ions", "text": WORDS}])
    _call(server.base, "DELETE", f"/api/notes/{nid}")
    _start(page)
    _private_note(page, server, WORDS)


def test_words_of_a_line_or_a_note_that_was_deleted_are_offered_as_the_app_opens(ctx, server):
    base = server.base
    _call(base, "PUT", "/api/weeks/settings", {"on": True})
    wk = _call(base, "GET", "/api/weeks")[1]["current"]
    lines = [_call(base, "POST", f"/api/weeks/{wk}/entries", {"text": t})[1]["entry"]["id"] for t in ("first line", "second line")]
    abouts = [_call(base, "POST", "/api/memory/about", {"text": t})[1]["id"] for t in ("I study one thing", "I like short answers")]
    nid = _call(base, "POST", "/api/notes", {"type": "note", "title": "Plan", "body": "x"})[1]["id"]
    _call(base, "POST", "/api/notes", {"type": "note", "title": "Stays", "body": "x"})
    page = _page(ctx, server)
    page.wait_for_function("window.RBDrafts.lib && window.__rb.S.loaded")
    page.evaluate("window.RB.commands.run('weeks.open')")
    for text, words in (("first line", "week words"), ("second line", "week stays")):
        page.locator(".wk-entry", has_text=text).hover()
        page.locator(".wk-entry", has_text=text).locator(".wk-edit").click()
        page.locator(".wk-entry textarea:focus").fill(words)
    page.locator(".mm-ab", has_text="I study one thing").get_by_role("button", name="Edit").click()
    page.locator("li.mm-ab input").fill("memory words")
    page.locator(".mm-ab", has_text="I like short answers").get_by_role("button", name="Edit").click()
    page.locator("li.mm-ab input:focus").fill("memory stays")
    page.locator(".mm-head").get_by_role("button", name="Close").click()
    page.evaluate("id => window.__rb.openNote(id)", nid)
    page.locator("#wr-sec textarea").fill("writing words")
    page.evaluate("id => RBDrafts.set('recall.' + id, { boxes: { text: 'recall words' } })", nid)
    _start(page)
    page.wait_for_timeout(1500)
    expect(page.locator(".toast", has_text="had not been saved")).to_have_count(0)  # each has its place still
    _call(base, "DELETE", f"/api/weeks/{wk}/entries/{lines[0]}")
    _call(base, "DELETE", f"/api/memory/about/{abouts[0]}")
    _call(base, "DELETE", f"/api/notes/{nid}")
    _start(page)
    offers = page.locator(".toast", has_text="had not been saved")
    expect(offers).to_have_count(4)
    page.locator(".toast", has_text="recall words").get_by_role("button", name="Discard").click()
    page.wait_for_function(f"!({KEPT})('recall words')")
    for words in ("memory words", "week words", "writing words"):
        _private_note(page, server, words)
    _start(page)
    page.wait_for_timeout(1500)
    expect(offers).to_have_count(0)
    assert page.evaluate(KEPT, "week stays") and page.evaluate(KEPT, "memory stays")
    assert not page.errors


def test_a_review_that_was_closed_starts_with_an_empty_answer(ctx, server):
    _call(server.base, "POST", "/api/notes", {"type": "paper", "title": "Sheath", "body": "x", "summary": "The sheath accelerates ions to the Bohm speed."})
    page = _page(ctx, server)
    page.wait_for_function("window.RBDrafts.lib && window.__rb.S.loaded")
    page.evaluate("window.__rb.openReview()")
    page.locator("#rv-recall").fill("half an answer")
    page.locator(".rv-head").get_by_role("button", name="Close").click()
    assert not page.evaluate(KEPT, "half an answer")
    page.evaluate("window.__rb.openReview()")
    expect(page.locator("#rv-recall")).to_be_focused()
    expect(page.locator("#rv-recall")).to_have_value("")


def test_all_that_was_typed_in_a_form_is_in_the_note_made_of_it(ctx, server):
    """A quantity card without a sentence was offered as nothing, saved as an empty note, and given up."""
    nid = _call(server.base, "POST", "/api/notes", {"type": "paper", "title": "Sheath", "body": "x"})[1]["id"]
    page = _page(ctx, server)
    page.wait_for_function("window.RBDrafts.lib && window.__rb.S.loaded")
    boxes = {"kind": "quantity", "text": "", "latex": "", "quote": "", "page": "4", "priv": True, "name": "electron temperature", "symbol": "T_e", "value": "23.7",
             "plus": "2", "unit": "eV", "where": "300 V, xenon"}
    page.evaluate("([what, d]) => RBDrafts.set(what, d)", [f"card.{nid}:new", {"title": "Sheath", "boxes": boxes}])
    page.evaluate("([what, d]) => RBDrafts.set(what, d)", [f"frag.{nid}", {"title": "Sheath", "boxes": {"quote": "Ions enter", "where": "p. 7", "text": "why?"}}])
    _call(server.base, "DELETE", f"/api/notes/{nid}")
    _start(page)
    _private_note(page, server, "electron temperature (T_e) = 23.7 ± 2 eV, 300 V, xenon")
    assert page.evaluate("window.__rb.S.cur.body").strip().endswith("p. 4")
    _private_note(page, server, "why?")
    assert [x for x in page.evaluate("window.__rb.S.cur.body").split("\n") if x] == ["> Ions enter", "why?", "p. 7"]


def test_a_highlight_that_was_not_saved_keeps_where_it_is_and_an_equation_its_marks(ctx, server):
    nid = _call(server.base, "POST", "/api/notes", {"type": "paper", "title": "Sheath", "body": "x"})[1]["id"]
    page = _page(ctx, server)
    page.wait_for_function("window.RBDrafts.lib && window.__rb.S.loaded")
    page.evaluate("([what, d]) => RBDrafts.set(what, d)", [f"hl.{nid}:new", {"title": "Sheath", "page": 4, "was": "Ions", "quote": "Ions enter", "loc": "p.4, Fig. 2b", "text": "check it"}])
    page.evaluate("([what, d]) => RBDrafts.set(what, d)", [f"card.{nid}:new", {"title": "Sheath", "boxes": {"text": "the density", "latex": "$$n_e = n_0$$", "value": ""}}])
    _call(server.base, "DELETE", f"/api/notes/{nid}")
    _start(page)
    _private_note(page, server, "check it")
    assert [x for x in page.evaluate("window.__rb.S.cur.body").split("\n") if x] == ["> Ions enter", "check it", "p.4, Fig. 2b"]
    _private_note(page, server, "the density")
    assert [x for x in page.evaluate("window.__rb.S.cur.body").split("\n") if x] == ["the density", "$$n_e = n_0$$"]
