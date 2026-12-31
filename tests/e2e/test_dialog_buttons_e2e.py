"""The window's own dialogs (static/app.js confirmDialog): the button that loses something is the one that looks it.

Run:  python -m pytest -q tests/e2e/test_dialog_buttons_e2e.py
"""
from __future__ import annotations

import json

import pytest

pytest.importorskip("playwright.sync_api")
from playwright.sync_api import expect  # noqa: E402

from test_data_safety_e2e import _body, _call, _page  # noqa: E402


def test_the_button_that_loses_your_changes_is_the_red_one(ctx, server):
    nid = _call(server["base"], "POST", "/api/notes", {"type": "note", "title": "Kept text", "body": "x"})[1]["id"]
    page = _page(ctx, server)
    page.evaluate("id => window.__rb.openNote(id)", nid)
    why = "This was not saved: the folder is read-only. Make it writable, then try again."
    page.route(f"**/api/notes/{nid}", lambda r: r.fulfill(status=403, content_type="application/json", body=json.dumps({"detail": why}))
               if r.request.method == "PUT" else r.fallback())
    _body(page).fill("an hour of work")
    page.evaluate("() => { window.__rb.closePanel(); }")
    box = page.locator("#modal")
    expect(box).to_contain_text(f"The save didn’t go through. {why} Your changes are still here.")
    red = "e => e.classList.contains('btn-danger')"
    assert page.locator("#modal-alt").inner_text() == "Discard changes" and page.locator("#modal-alt").evaluate(red)
    assert not page.locator("#modal-ok").evaluate(red)
    page.locator("#modal-cancel").click()
    page.evaluate("id => window.__rb.openNote(id)", nid)   # (read again, as when another program touched its file)
    page.evaluate("() => { window.__rb.askBeforeClose(); }")
    expect(box).to_contain_text(f"The last save didn’t go through. {why} Your changes are still here.")
    assert page.locator("#modal-alt").inner_text() == "Close without saving" and page.locator("#modal-alt").evaluate(red)
    assert not page.locator("#modal-ok").evaluate(red)
    page.locator("#modal-cancel").click()
    page.evaluate("() => { window.__rb.confirmDialog('Another?', '', 'Delete', 'Something else'); }")
    assert page.locator("#modal-ok").evaluate(red) and not page.locator("#modal-alt").evaluate(red)
