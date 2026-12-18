"""A note that is already open and is opened again (clicked in a list) is read from the server again. A change made
while that read is on its way is kept and saved (static/app.js openNoteNow): it was thrown away, so a question's
status chosen in that moment silently went back (the release build of 3.0.7 failed on exactly that, in
test_questions_e2e.py, when the click landed inside the read).

Run:  python -m pytest -q tests/e2e/test_reopen_keeps_edit_e2e.py
"""
from __future__ import annotations

import pytest

pytest.importorskip("playwright.sync_api")

from test_e2e import api, clear_vault, open_app  # noqa: E402


def test_a_change_made_while_an_open_note_is_read_again_is_saved(ctx, server):
    clear_vault(server)
    nid = api(server, "POST", "/api/notes", {"type": "note", "title": "Breathing mode", "body": "Near 20 kHz."})["id"]
    page = open_app(ctx, server)
    page.evaluate("(id) => window.__rb.openNote(id)", nid)
    page.wait_for_function(f"window.__rb.S.cur && window.__rb.S.cur.id === '{nid}'")
    # the read of the second opening is held until the change has been made
    held = []
    ctx.route(f"**/api/notes/{nid}", lambda r: held.append(r) if r.request.method == "GET" and not held else r.continue_())
    page.evaluate("(id) => { window.__rb.openNote(id); }", nid)
    page.wait_for_timeout(50)
    for _ in range(100):
        if held:
            break
        page.wait_for_timeout(50)
    assert held, "the note was not read again"
    page.evaluate("window.__rb.queueSave({ title: 'Breathing mode, renamed' })")
    held[0].continue_()
    page.wait_for_function(f"fetch('/api/notes/{nid}').then(r => r.json()).then(n => n.title === 'Breathing mode, renamed')")
    assert page.evaluate("window.__rb.S.cur.title") == "Breathing mode, renamed"
    assert not page.errors
