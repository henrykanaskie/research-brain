"""Two windows on the same thing, and files that change under the app (a sync program, another editor): nothing you
wrote is overwritten without your being told, and it is still there to take back.

Run:  python -m pytest -q tests/e2e/test_two_windows_e2e.py
"""
from __future__ import annotations

import pytest

pytest.importorskip("playwright.sync_api")
from playwright.sync_api import expect  # noqa: E402

from test_data_safety_e2e import _body, _call, _page, _wait_body  # noqa: E402


def _note(server, title, body="", **kw):
    return _call(server["base"], "POST", "/api/notes", {"type": "note", "title": title, "body": body, **kw})[1]["id"]


def _file(server, title):
    return next((server["vault"]).rglob(f"{title}.md"))


def _open(page, nid):
    page.evaluate("id => window.__rb.openNote(id)", nid)


def test_a_copy_made_by_a_sync_program_is_said_once(ctx, server):
    _note(server, "Synced plan", "written here")
    own = _file(server, "Synced plan")
    own.with_name("Synced plan 2.md").write_text(own.read_text(encoding="utf-8").replace("here", "elsewhere"), encoding="utf-8")
    page = _page(ctx, server)
    page.evaluate("fetch('/api/graph').then(() => window.__rb.loadStatus())")  # as it asks by itself every 30 seconds
    told = page.locator(".toast", has_text="is a second copy of the note in “Synced plan.md”")
    expect(told).to_contain_text("“Synced plan 2.md”")
    page.close()
    page = _page(ctx, server)  # the app opened again
    page.evaluate("window.__rb.loadStatus()")
    expect(page.locator(".toast", has_text="is a second copy")).to_have_count(0)
    assert not page.errors, page.errors

