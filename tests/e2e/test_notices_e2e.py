"""What the window has to tell you (static/app.js showNotice): a notice stays until it is closed, one at a
time, and leaves the page free.

Run:  python -m pytest -q tests/e2e/test_notices_e2e.py
"""
from __future__ import annotations

import json

import pytest

pytest.importorskip("playwright.sync_api")
from playwright.sync_api import expect  # noqa: E402

from test_data_safety_e2e import _call, _page  # noqa: E402

LONG = "The last time, research brain did not get to the end of what it was doing. " * 8


def _told(ctx, server, notices):
    """A window of a library that has these to tell."""
    def status(route):
        got = route.fetch()
        route.fulfill(status=got.status, content_type="application/json", body=json.dumps({**got.json(), "told": notices}))
    ctx.route("**/api/status", status)
    return _page(ctx, server)


@pytest.mark.parametrize("width", [1280, 390])
def test_notices_stay_until_closed_and_leave_the_page_free(ctx, server, width):
    page = _told(ctx, server, [{"id": f"n{k}", "text": f"Notice {k}. {LONG}", "note": ""} for k in range(5, -1, -1)])
    page.set_viewport_size({"width": width, "height": 800})
    card = page.locator("#notice")
    expect(card).to_contain_text("Notice 0.")
    expect(page.locator("#toasts .toast")).to_have_count(1)
    if width < 600:  # it is not on the question box
        page.evaluate("document.querySelector('#btn-chat').click()")
        expect(card).to_be_hidden()
        page.locator(".m-tab", has_text="Library").click()
        expect(card).to_be_visible()
    else:            # nor on the buttons of the regions
        page.locator("#btn-topics").click()
        page.locator(".td").wait_for()
        assert card.bounding_box()["x"] > page.locator(".td").bounding_box()["width"]
        page.locator("#btn-topics").click()
    assert card.bounding_box()["height"] < 800 * 0.25
    card.get_by_role("button", name="Show all of it").click()
    assert card.bounding_box()["height"] < 800 * 0.5
    page.evaluate("for (let i = 0; i < 9; i++) window.__rb.toast('something else ' + i)")
    page.evaluate("window.__rb.loadStatus()")
    card.locator(".t-msg").click()
    expect(card).to_contain_text("5 more after this")
    for k in range(1, 6):
        card.get_by_role("button", name="Next").click()
        expect(card).to_contain_text(f"Notice {k}.")
        assert card.bounding_box()["height"] < 800 * 0.25
    card.get_by_role("button", name="Close").click()
    expect(card).to_have_count(0)
    page.evaluate("window.__rb.loadStatus()")
    page.wait_for_timeout(300)
    expect(card).to_have_count(0)
    assert not page.errors, page.errors


def test_a_notice_goes_once_it_is_no_longer_so(ctx, server):
    """"can't be read" stayed beside "The text is back in its file"."""
    told = [{"id": "e", "text": "Something happened.", "note": "", "now": False}, {"id": "h", "text": "A folder is not there.", "note": "", "now": True}]
    page = _told(ctx, server, told)
    card = page.locator("#notice")
    expect(card).to_contain_text("A folder is not there.")
    expect(card).to_contain_text("1 more after this")
    told.clear()
    expect(card).to_contain_text("Something happened.", timeout=12000)  # (what happened stays until it is closed)
    expect(card.locator(".n-next")).to_have_text("Close")
    card.locator(".n-next").click()
    expect(card).to_have_count(0)


def test_a_notice_told_before_the_map_is_there_opens_its_note(ctx, server):
    nid = _call(server["base"], "POST", "/api/notes", {"type": "note", "title": "Wiped note", "body": "x"})[1]["id"]
    held = []
    ctx.route("**/api/graph*", lambda r: held.append(r))
    page = _told(ctx, server, [{"id": "w1", "text": "“Wiped note” can't be read.", "note": nid}])
    expect(page.locator("#notice")).to_contain_text("can't be read")
    assert page.evaluate("window.__rb.S.nodes.size") == 0
    page.locator("#notice").get_by_role("button", name="Open the note").click()
    expect(page.locator("#panel .title-input")).to_have_value("Wiped note")
    for r in held:
        r.abort()


def test_what_just_happened_is_shown_before_what_is_still_to_be_closed(ctx, server):
    told = [{"id": "old", "text": "An older notice.", "note": ""}]
    page = _told(ctx, server, told)
    card = page.locator("#notice")
    expect(card).to_contain_text("An older notice.")
    told.append({"id": "new", "text": "Something just now.", "note": ""})
    page.evaluate("window.__rb.loadStatus()")
    expect(card).to_contain_text("Something just now.")
    card.get_by_role("button", name="Next").click()
    expect(card).to_contain_text("An older notice.")
