"""The open note is read and drawn again while you type in it: settings that load, a PDF attached, a click on it in a list, a
closed window's text (static/app.js renderPanel). The box you are in stays; what is new is shown once you have left it, and what
another window wrote is never saved over without asking.

Run:  python -m pytest -q tests/e2e/test_note_redraw_e2e.py
"""
from __future__ import annotations

import pytest

pytest.importorskip("playwright.sync_api")
from playwright.sync_api import expect  # noqa: E402

from test_notes_e2e import _body, _call, _saved  # noqa: E402

PAPER = {"type": "paper", "title": "A paper", "year": 2020, "authors": ["Smith"]}


def _open(ctx, server, **fields):
    n = _call(server["base"], "POST", "/api/notes", {"type": "note", "title": "Flux", "body": "", **fields})
    page = ctx.new_page()
    page.goto(server["base"] + "/")
    page.wait_for_function("window.__rb && window.__rb.openNote && window.NotesEditor && window.RBDrafts.lib && window.__rb.S.loaded")
    page.evaluate("id => window.__rb.openNote(id)", n["id"])
    expect(page.locator("#panel .title-wrap")).to_be_visible()
    page.wait_for_timeout(500)  # (the settings have loaded)
    return page, n["id"]


def _again(page, nid):
    """It is read and drawn again, by both ways there are."""
    page.evaluate("async id => { await window.__rb.openNote(id); await window.__rb.reloadCur(); }", nid)
    page.wait_for_timeout(100)


def _note(server, nid):
    return _call(server["base"], "GET", f"/api/notes/{nid}")


def _wait(page, server, nid, key, want):
    for _ in range(80):
        if _note(server, nid).get(key) == want:
            return
        page.wait_for_timeout(100)
    assert _note(server, nid).get(key) == want


def _leave(page):
    page.locator("#search-input").click()


@pytest.mark.parametrize("field,label", [("summary", "Your summary"), ("body", "Notes")])
def test_text_another_window_emptied_is_not_put_back_by_typing_on(ctx, server, field, label):
    page, nid = _open(ctx, server, **{**PAPER, field: "the old text"})
    box = _body(page) if field == "body" else page.get_by_label(label, exact=True)
    box.click()
    page.keyboard.press("ControlOrMeta+End")
    _call(server["base"], "PUT", f"/api/notes/{nid}", {field: ""})
    _again(page, nid)
    page.keyboard.type(".")
    ask = page.locator(".ns-card")
    if box.input_value() != ".":  # (the old text is there yet: then it is not saved without a question)
        expect(ask).to_be_visible()
        assert _note(server, nid)[field] == ""
        page.click("#ns-theirs")
        expect(ask).to_have_count(0)
        expect(box).to_have_value("")
        expect(box).to_be_focused()
        page.keyboard.type("new")
    _wait(page, server, nid, field, box.input_value())
    assert "old" not in _note(server, nid)[field]


def test_what_another_window_wrote_is_shown_once_you_leave_the_box(ctx, server):
    page, nid = _open(ctx, server, **PAPER, summary="mine")
    box = page.get_by_label("Your summary", exact=True)
    box.click()
    _call(server["base"], "PUT", f"/api/notes/{nid}", {"summary": "theirs", "venue": "A journal"})
    _again(page, nid)
    expect(box).to_be_focused()
    _leave(page)
    expect(box).to_have_value("theirs")
    expect(page.locator("#panel .meta .venue")).to_have_text("A journal")


def test_half_a_tag_stays_half_a_tag(ctx, server):
    page, nid = _open(ctx, server, tags=["a"])
    page.get_by_label("Add tags").click()
    page.keyboard.type("plas")
    _again(page, nid)
    page.wait_for_timeout(1200)
    assert _note(server, nid)["tags"] == ["a"]
    page.keyboard.type("ma,")
    _wait(page, server, nid, "tags", ["a", "plasma"])


def test_half_a_tag_stays_so_when_a_tag_of_another_window_comes_in(ctx, server):
    page, nid = _open(ctx, server, tags=["a"])
    page.get_by_label("Add tags").click()
    _call(server["base"], "PUT", f"/api/notes/{nid}", {"tags": ["a", "there"]})
    page.keyboard.type("b,plas")
    _wait(page, server, nid, "tags", ["a", "there", "b"])
    expect(page.locator("#panel .tags-box .chip")).to_have_count(3)
    page.wait_for_timeout(1200)
    assert sorted(_note(server, nid)["tags"]) == ["a", "b", "there"]
    page.keyboard.type("ma,")
    page.wait_for_timeout(1500)
    assert sorted(_note(server, nid)["tags"]) == ["a", "b", "plasma", "there"]


def test_half_a_tag_is_kept_when_you_go_to_another_note(ctx, server):
    page, nid = _open(ctx, server, tags=["a"])
    other = _call(server["base"], "POST", "/api/notes", {"type": "note", "title": "Another", "body": ""})["id"]
    page.get_by_label("Add tags").click()
    page.keyboard.type("plasma")
    page.evaluate("id => window.__rb.openNote(id)", other)
    expect(page.locator("#panel textarea.title-input")).to_have_value("Another")
    assert _note(server, nid)["tags"] == ["a", "plasma"] and not _note(server, other)["tags"]


def test_a_title_cleared_to_type_another_is_the_other(ctx, server):
    page, nid = _open(ctx, server)
    title = page.locator("#panel textarea.title-input")
    title.click()
    page.keyboard.press("ControlOrMeta+a")
    page.keyboard.press("Delete")
    _again(page, nid)
    page.keyboard.type("New")
    assert title.input_value() == "New"
    _wait(page, server, nid, "title", "New")


@pytest.mark.parametrize("where,typed", [("body", "Main\n\n"), ("title", "Main ")])
def test_space_at_the_end_is_there_to_type_on_after(ctx, server, where, typed):
    page, nid = _open(ctx, server)
    box = _body(page) if where == "body" else page.locator("#panel textarea.title-input")
    box.click()
    page.keyboard.press("ControlOrMeta+a")
    page.keyboard.type(typed)
    _wait(page, server, nid, where, "Main")  # the file has it without
    _again(page, nid)
    page.keyboard.type("idea")
    assert box.input_value() == typed + "idea"
    _wait(page, server, nid, where, typed + "idea")


@pytest.mark.parametrize("label,had,more,key,want", [("Year", "20", "24", "year", 2024), ("Authors", "Smith; Jo", "nes", "authors", ["Smith", "Jones"])])
def test_the_details_stay_open_and_keep_the_cursor(ctx, server, label, had, more, key, want):
    page, nid = _open(ctx, server, **PAPER)
    page.locator("#panel .disclose summary", has_text="Edit details").click()
    box = page.get_by_label(label, exact=True)
    box.fill(had)
    _again(page, nid)
    page.keyboard.type(more)
    _wait(page, server, nid, key, want)
    _leave(page)
    page.wait_for_timeout(1000)  # drawn now
    expect(box).to_be_visible()


def test_a_title_with_maths_keeps_the_cursor(ctx, server):
    page, nid = _open(ctx, server)
    page.locator("#panel textarea.title-input").click()
    page.keyboard.press("End")
    page.keyboard.type(" $E_0$ in ")
    _again(page, nid)
    page.keyboard.type("gas")
    _wait(page, server, nid, "title", "Flux $E_0$ in gas")


def test_a_fragment_being_written_keeps_the_cursor_and_the_form(ctx, server):
    page, nid = _open(ctx, server, **PAPER)
    page.get_by_role("button", name="Add fragment").first.click()
    page.keyboard.type("quote te")
    _again(page, nid)
    page.keyboard.type("xt")
    form = page.locator("#panel form.frag-form")
    expect(form.locator("textarea").first).to_have_value("quote text")
    _leave(page)
    page.wait_for_timeout(1000)  # drawn now
    expect(form.locator("textarea").first).to_be_visible()
    expect(form.locator("textarea").first).to_have_value("quote text")
    form.locator("input").click()
    page.keyboard.type("p. 4")
    _again(page, nid)
    page.keyboard.press("Enter")
    expect(page.locator("#panel .frag .frag-quote")).to_have_text("quote text")
    expect(form).to_be_hidden()


def test_a_note_on_evidence_keeps_the_cursor(ctx, server):
    base = server["base"]
    q = _call(base, "POST", "/api/notes", {"type": "question", "title": "Does pulsing damp the breathing oscillation?", "body": ""})["id"]
    for k in range(2):
        _call(base, "POST", "/api/notes", {"type": "note", "title": f"Pulsing {k}", "body": f"Pulsing the anode damps the breathing oscillation strongly, run {k}."})
    _call(base, "POST", f"/api/questions/{q}/rescan")
    page, _ = _open(ctx, server)
    page.evaluate("id => window.__rb.openNote(id)", q)
    box = page.locator(".oq-note").nth(1)
    box.click()
    page.keyboard.type("beca")
    _again(page, q)
    page.wait_for_timeout(700)
    page.keyboard.type("use")
    expect(box).to_have_value("because")


def test_words_being_composed_come_out_whole(ctx, server):
    """Chinese, Japanese and the like: what is typed is no text yet until you have chosen the characters."""
    page, nid = _open(ctx, server, body="abc")
    box = _body(page)
    box.click()
    page.keyboard.press("ControlOrMeta+End")
    page.keyboard.type(" ")
    input_method = ctx.new_cdp_session(page)
    input_method.send("Input.imeSetComposition", {"text": "ni", "selectionStart": 2, "selectionEnd": 2})
    _again(page, nid)
    input_method.send("Input.imeSetComposition", {"text": "nihao", "selectionStart": 5, "selectionEnd": 5})
    input_method.send("Input.insertText", {"text": "你好"})
    assert box.input_value() == "abc 你好"
    _wait(page, server, nid, "body", "abc 你好")


def test_undo_goes_on_working(ctx, server):
    page, nid = _open(ctx, server)
    box = _body(page)
    box.click()
    page.keyboard.type("one")
    _again(page, nid)
    page.keyboard.press("ControlOrMeta+z")
    assert box.input_value() in ("", "on")  # (letter by letter in some browsers)


def test_links_made_one_after_the_other(ctx, server):
    for t in ("First thing", "Second thing"):
        _call(server["base"], "POST", "/api/notes", {"type": "note", "title": t, "body": ""})
    page, nid = _open(ctx, server)
    page.locator("#panel .link-input").click()
    for n, t in enumerate(("First thing", "Second thing"), 1):
        page.keyboard.type(t)
        page.keyboard.press("Enter")
        expect(page.locator("#panel .links-sec .row")).to_have_count(n)
    _again(page, nid)
    expect(page.locator("#panel .link-input")).to_be_focused()


def test_going_on_with_tab_keeps_the_place(ctx, server):
    page, nid = _open(ctx, server, **PAPER, summary="Short.")
    page.get_by_label("Your summary", exact=True).click()
    _again(page, nid)
    for _ in range(4):
        page.keyboard.press("Tab")
        page.evaluate("window.__at = document.activeElement")
        page.wait_for_timeout(500)
        assert page.evaluate("document.activeElement === window.__at && document.querySelector('#panel-body').contains(window.__at)")


def test_a_dialog_opened_from_the_box_gives_the_cursor_back(ctx, server):
    page, nid = _open(ctx, server)
    box = _body(page)
    box.click()
    page.keyboard.type("one ")
    page.evaluate("id => window.__rb.openNote(id)", nid)
    page.keyboard.press("ControlOrMeta+k")
    expect(page.locator(".rbk-palette")).to_be_visible()
    page.wait_for_timeout(1000)
    page.keyboard.press("Escape")
    page.keyboard.type("two")
    assert box.input_value() == "one two"


def test_an_earlier_version_is_shown_at_once(ctx, server):
    page, nid = _open(ctx, server, body="first text")
    _call(server["base"], "PUT", f"/api/notes/{nid}", {"body": "second text"})
    page.evaluate("id => window.__rb.openNote(id)", nid)
    box = _body(page)
    expect(box).to_have_value("second text")
    box.click()
    page.evaluate("id => void window.__rbSafety.openVersions(id)", nid)
    page.locator(".ns-restore").first.click()
    expect(box).to_have_value("first text")
    expect(box).to_be_focused()
    page.keyboard.press("ControlOrMeta+End")
    page.keyboard.type(" and more")
    assert _saved(page, server, nid, "first text and more") is True


KEPT = """([id, patch, revs]) => localStorage.setItem(RBDrafts.key('note.' + id + '@closed'),
  JSON.stringify({ title: 'Flux', type: 'note', patch, revs, at: Date.now() - 5000 }))"""


def test_text_a_closed_window_left_comes_back_once_you_leave_the_box(ctx, server):
    """It went into the boxes under what was being typed there, or the next letter took its place."""
    page, nid = _open(ctx, server, body="base")
    page.evaluate(KEPT, [nid, {"body": "base and more"}, _note(server, nid)["revs"]])
    page.reload()
    page.wait_for_function("window.__rb && window.__rb.openNote && window.NotesEditor")
    page.evaluate("id => { window.__rb.openNote(id).then(() => { const t = document.querySelector('#panel textarea.title-input'); t.focus(); t.setSelectionRange(4, 4); }); }", nid)
    expect(page.locator("#panel textarea.title-input")).to_be_focused()
    page.keyboard.type(" here")
    page.wait_for_timeout(2500)
    expect(page.locator("#panel textarea.title-input")).to_be_focused()
    _leave(page)
    _wait(page, server, nid, "body", "base and more")
    assert _note(server, nid)["title"] == "Flux here"
    expect(page.locator(".toast", has_text="It is back")).to_be_visible()


def test_text_a_closed_window_left_is_back_in_a_note_opened_before_the_library_is_known(ctx, server):
    page, nid = _open(ctx, server, body="base")
    page.evaluate(KEPT, [nid, {"body": "base and more"}, _note(server, nid)["revs"]])
    held, slow = [], [True]
    page.route("**/api/status*", lambda r: held.append(r) if slow else r.fallback())
    page.reload()
    page.wait_for_function("window.__rb && window.__rb.openNote && window.NotesEditor")
    assert not page.evaluate("window.RBDrafts.lib")
    page.evaluate("id => window.__rb.openNote(id)", nid)
    expect(page.locator("#panel .title-wrap")).to_be_visible()
    slow.clear()
    for r in held:
        r.fallback()
    expect(page.locator(".toast", has_text="It is back")).to_be_visible(timeout=10_000)
    _wait(page, server, nid, "body", "base and more")
