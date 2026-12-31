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
    page.evaluate("window.__rb.reloadCur()")  # the panel is drawn again, as when the paper changes somewhere else
    expect(form).to_be_hidden()
    expect(_fragment(page)[3]).to_have_value(WORDS)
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
