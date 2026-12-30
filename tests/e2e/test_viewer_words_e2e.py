"""What a person types beside a PDF (static/viewer.html), and what is kept in the browser with the library it is of
(static/drafts.js): a note on a highlight is never lost with its window, and nothing of one library is shown or saved in another.

Run:  python -m pytest -q tests/e2e/test_viewer_words_e2e.py
"""
from __future__ import annotations

import json

import pytest

pytest.importorskip("playwright.sync_api")
from playwright.sync_api import expect  # noqa: E402

from test_data_safety_e2e import _call, _page  # noqa: E402
from test_note_draft_e2e import pytestmark, server  # noqa: E402,F401  (the fixture: research brain at one address, which can stop)

NOTE = "twenty words of thought about this line"


def _paper(server):
    return _call(server.base, "POST", "/api/notes", {"type": "paper", "title": "Sheath", "body": "x"})[1]["id"]


def _highlight(server, pid, quote="Ions enter the sheath"):
    return _call(server.base, "POST", "/api/notes", {"type": "fragment", "parent": pid, "quote": quote, "page": 1, "locator": "p. 1"})[1]["id"]


def _body(server, nid):
    return _call(server.base, "GET", f"/api/notes/{nid}")[1]["body"]


def _viewer(ctx, server, pid):
    page = ctx.new_page()
    page.asked = []
    page.on("dialog", lambda d: (page.asked.append(d.type), d.accept()))
    page.goto(f"{server.base}/viewer/{pid}")
    page.wait_for_function("window.RBDrafts.lib")
    return page


def _type(page, fid, text=NOTE):
    page.locator(f'.frag[data-id="{fid}"]').get_by_role("button", name="Add note").click()
    page.keyboard.type(text)


def _close(page):
    page.close(run_before_unload=True)
    next(p for p in page.context.pages if p is not page).wait_for_timeout(700)


def _new_highlight(page, text):
    """The box a selection on a page opens (without a PDF there is no page to select on)."""
    page.evaluate("""() => {
      const d = document.createElement('div'); d.className = 'page'; d.dataset.page = '1'; d.textContent = 'Ions enter the sheath';
      document.querySelector('#pages').append(d); document.querySelector('#status').remove();
      const r = document.createRange(); r.selectNodeContents(d); getSelection().removeAllRanges(); getSelection().addRange(r);
    }""")
    page.keyboard.press("n")
    page.locator("#pBody").fill(text)


@pytest.mark.parametrize("how", ["reload", "close"])
def test_a_note_on_a_highlight_is_back_when_its_window_was_closed(ctx, server, how):
    pid = _paper(server)
    fid, other = _highlight(server, pid), _highlight(server, pid, "Bohm speed")
    first = ctx.new_page()
    page = _viewer(ctx, server, pid)
    _type(page, fid)
    _type(page, other, "the other thought")
    if how == "reload":
        page.reload()
    else:
        _close(page)
    assert page.asked == ["beforeunload"]
    page = page if how == "reload" else _viewer(ctx, server, pid)
    box = page.locator(f'.frag[data-id="{fid}"] textarea')
    expect(box).to_have_value(NOTE)
    expect(page.locator(f'.frag[data-id="{other}"] textarea')).to_have_value("the other thought")
    expect(page.locator("#toast")).to_contain_text("had not been saved")
    box.focus()
    page.keyboard.press("Control+Enter")
    expect(page.locator(f'.frag[data-id="{fid}"] .b')).to_have_text(NOTE)
    expect(page.locator(f'.frag[data-id="{other}"] textarea')).to_have_value("the other thought")
    page.locator(f'.frag[data-id="{other}"]').get_by_role("button", name="Cancel").click()
    assert _body(server, fid) == NOTE and _body(server, other) == ""
    page.asked.clear()
    page.reload()
    page.wait_for_function("window.RBDrafts.lib")
    page.wait_for_timeout(600)
    assert page.asked == [] and page.locator("#fragItems textarea").count() == 0
    assert first.context.pages


def test_a_note_on_a_highlight_when_research_brain_is_not_there(ctx, server):
    pid = _paper(server)
    fid = _highlight(server, pid)
    page = _viewer(ctx, server, pid)
    _type(page, fid)
    server.crash()
    page.get_by_role("button", name="Save").first.click()
    expect(page.locator("#toast")).to_contain_text("Your text is kept in this browser. Open research brain again, then press Save.")
    server.start()
    page.locator(f'.frag[data-id="{fid}"]').get_by_role("button", name="Save").click()
    expect(page.locator(f'.frag[data-id="{fid}"] .b')).to_have_text(NOTE)
    assert _body(server, fid) == NOTE


def test_one_escape_does_not_throw_a_typed_note_away(ctx, server):
    pid = _paper(server)
    fid = _highlight(server, pid)
    page = _viewer(ctx, server, pid)
    _type(page, fid)
    page.keyboard.press("Escape")
    expect(page.locator("#toast")).to_contain_text("Press Esc again")
    expect(page.locator("#fragItems textarea")).to_have_value(NOTE)
    page.keyboard.press("Escape")
    expect(page.locator("#fragItems textarea")).to_have_count(0)
    _new_highlight(page, "about the sheath")
    page.wait_for_timeout(2100)
    page.keyboard.press("Escape")
    expect(page.locator("#pBody")).to_have_value("about the sheath")
    page.keyboard.press("Escape")
    expect(page.locator("#pop")).to_be_hidden()
    assert page.evaluate("RBDrafts.all()") == []


def test_a_new_highlight_with_a_note_is_back_when_its_window_was_closed(ctx, server):
    pid = _paper(server)
    page = _viewer(ctx, server, pid)
    _new_highlight(page, NOTE)
    page.reload()
    assert page.asked == ["beforeunload"]
    expect(page.locator("#pBody")).to_have_value(NOTE)
    expect(page.locator("#pQuote")).to_have_value("Ions enter the sheath")
    page.locator("#pSave").click()
    expect(page.locator(".frag .b")).to_have_text(NOTE)
    made = _call(server.base, "GET", f"/api/notes/{pid}")[1]["fragments"]
    assert [(f["quote"], f["body"], f["page"]) for f in made] == [("Ions enter the sheath", NOTE, 1)]
    page.reload()
    page.wait_for_timeout(600)
    assert page.asked == ["beforeunload"]
    expect(page.locator("#pop")).to_be_hidden()


def test_a_note_on_a_highlight_deleted_meanwhile_is_there_to_copy(ctx, server):
    pid = _paper(server)
    fid = _highlight(server, pid)
    page = _viewer(ctx, server, pid)
    _type(page, fid)
    ctx.new_page()
    _close(page)
    _call(server.base, "DELETE", f"/api/fragments/{fid}")
    page = _viewer(ctx, server, pid)
    box = page.locator("#fragItems .edit")
    expect(box).to_contain_text("This highlight was deleted: “Ions enter the sheath”")
    expect(box.locator("textarea")).to_have_value(NOTE)
    box.get_by_role("button", name="Save").click()
    expect(page.locator("#toast")).to_contain_text("Copy it if you need it")
    box.get_by_role("button", name="Cancel").click()
    expect(box).to_have_count(0)


def test_the_app_says_that_a_note_beside_a_pdf_was_not_saved(ctx, server):
    pid = _paper(server)
    fid = _highlight(server, pid)
    page = _viewer(ctx, server, pid)
    ctx.new_page()
    _type(page, fid)
    _close(page)
    app = _page(ctx, server)
    said = app.locator(".toast", has_text="What you typed on a highlight in “Sheath” has not been saved")
    with ctx.expect_page() as opened:
        said.get_by_role("button", name="Open the PDF").click()
    expect(opened.value.locator("#fragItems textarea")).to_have_value(NOTE)


def test_a_note_on_a_highlight_is_not_saved_into_another_library(ctx, server):
    pid = _paper(server)
    fid = _highlight(server, pid)
    page = _viewer(ctx, server, pid)
    _type(page, fid)
    server.crash()
    server.start("other")
    assert (_paper(server), _highlight(server, pid)) == (pid, fid)
    page.locator("#fragItems").get_by_role("button", name="Save").click()
    expect(page.locator("#toast")).to_contain_text("another library open now")
    assert _body(server, fid) == ""
    other = _viewer(ctx, server, pid)
    other.wait_for_timeout(600)
    expect(other.locator("#fragItems textarea")).to_have_count(0)
