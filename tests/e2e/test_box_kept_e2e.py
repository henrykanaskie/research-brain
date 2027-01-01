"""A text box you are in stays where it is, in every part of the app, while what is around it is drawn again: because a fetch
was answered, a timer went off or something changed elsewhere (static/commands.js RB.later). What is new is shown once you
have left it, and what another window wrote is never saved over without asking. The open note: test_note_redraw_e2e.py.

Run:  python -m pytest -q tests/e2e/test_box_kept_e2e.py
"""
from __future__ import annotations

import pytest

pytest.importorskip("playwright.sync_api")
from playwright.sync_api import expect  # noqa: E402

from test_notes_e2e import _call  # noqa: E402

READY = "window.__rb && window.__rb.openNote && window.__rb.S.loaded && window.RBDrafts.lib && window.__rb.topics && window.__rbMemory && window.__rbWeeks"


def _page(ctx, server):
    page = ctx.new_page()
    page.goto(server["base"] + "/")
    page.wait_for_function(READY)
    page.wait_for_timeout(500)  # (the settings have loaded)
    return page


def _paper(server, title="A paper", **fields):
    return _call(server["base"], "POST", "/api/notes", {"type": "paper", "title": title, "year": 2020, **fields})["id"]


def _goes_on(ctx, page, box, again):
    """You type in `box`, then choose characters with an input method (no text yet until they are chosen), while again()
    has what is around it drawn again."""
    box.click()
    page.keyboard.press("End")
    had = box.input_value()
    page.keyboard.type("one ")
    input_method = ctx.new_cdp_session(page)
    input_method.send("Input.imeSetComposition", {"text": "ni", "selectionStart": 2, "selectionEnd": 2})
    again()
    page.wait_for_timeout(300)
    input_method.send("Input.imeSetComposition", {"text": "nihao", "selectionStart": 5, "selectionEnd": 5})
    input_method.send("Input.insertText", {"text": "你好"})
    expect(box).to_be_focused()
    assert box.input_value() == had + "one 你好"


def _leave(page):
    page.evaluate("document.activeElement.blur()")


def _asked(page, path, n=1):
    """Waits for n more answers of the server to `path`, and for what they have drawn."""
    for _ in range(n):
        with page.expect_response(lambda r: path in r.url):
            pass
    page.wait_for_timeout(100)


# ---------------------------------------------------------------- idea cards
def _suggesting(page, pid):
    """Ideas are being suggested: the panel looks how far it is every 0.7 s."""
    state = {"n": 0, "over": False}

    def job(route):
        state["n"] += 1
        route.fulfill(json={"state": "done", "added": 0, "message": "Done"} if state["over"] else {"state": "running", "message": f"Reading part {state['n']}"})
    page.route("**/api/cards/jobs/j1", job)
    page.route(f"**/api/papers/{pid}/cards/extract", lambda r: r.fulfill(json={"job_id": "j1"}))
    sec = page.locator("#ideas-sec")
    sec.locator("[data-act=ideas-suggest]").evaluate("b => { b.disabled = false; b.click(); }")
    expect(sec).to_contain_text("Reading part")
    return state


def _card(server, pid, text="The sheath matters."):
    return _call(server["base"], "POST", f"/api/papers/{pid}/cards", {"kind": "claim", "text": text})["id"]


@pytest.mark.parametrize("new", [True, False])
def test_an_idea_can_be_written_while_others_are_suggested(ctx, server, new):
    pid = _paper(server)
    cid = None if new else _card(server, pid)
    page = _page(ctx, server)
    page.evaluate("id => window.__rb.openNote(id)", pid)
    sec = page.locator("#ideas-sec")
    if new:
        sec.locator("[data-act=ideas-add]").click()
    else:
        sec.locator(f'[data-card="{cid}"]').get_by_role("button", name="Edit").click()
    state = _suggesting(page, pid)
    box = sec.locator("form.ic-form textarea").first
    _goes_on(ctx, page, box, lambda: _asked(page, "/api/cards/jobs/"))
    other = sec.get_by_label("Quote")
    _goes_on(ctx, page, other, lambda: _asked(page, "/api/cards/jobs/"))
    state["over"] = True
    expect(sec).not_to_contain_text("Reading part")
    expect(other).to_be_focused()
    expect(box).to_have_value("one 你好" if new else "The sheath matters.one 你好")


def test_an_idea_another_window_changed_is_not_saved_over_and_is_shown_once_you_leave(ctx, server):
    pid = _paper(server)
    cid = _card(server, pid)
    page = _page(ctx, server)
    page.evaluate("id => window.__rb.openNote(id)", pid)
    sec = page.locator("#ideas-sec")
    sec.locator(f'[data-card="{cid}"]').get_by_role("button", name="Edit").click()
    box = sec.locator("form.ic-form textarea").first
    expect(box).to_be_focused()
    _call(server["base"], "PATCH", f"/api/cards/{cid}", {"text": "Theirs."})
    state = _suggesting(page, pid)
    box.click()
    state["over"] = True
    _asked(page, f"/api/papers/{pid}/cards")
    expect(box).to_be_focused()
    expect(box).to_have_value("The sheath matters.")
    _leave(page)
    expect(box).to_have_value("Theirs.")


def test_the_filter_of_the_ideas_view_keeps_what_is_being_composed(ctx, server):
    pid = _paper(server)
    _card(server, pid)
    page = _page(ctx, server)
    page.evaluate("window.RB.commands.run('ideas.open')")
    view = page.locator("section.iv")
    view.get_by_role("button", name="Claims").click()
    expect(view).to_contain_text("The sheath matters.")
    box = view.get_by_label("Filter ideas")
    _goes_on(ctx, page, box, lambda: _asked(page, "/api/cards?"))
    page.keyboard.press("ControlOrMeta+z")
    assert box.input_value() != "one 你好"  # undo goes on working
