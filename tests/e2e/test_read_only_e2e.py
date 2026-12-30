"""A library in a folder that can't be written (a read-only disk, a folder of someone else's): it opens, everything in it
can be read, and what can't be saved is said and stays in the window.

Run:  python -m pytest -q tests/e2e/test_read_only_e2e.py
"""
from __future__ import annotations

import os

import pytest

pytest.importorskip("playwright.sync_api")
from playwright.sync_api import expect  # noqa: E402

from rb_testserver import run_server  # noqa: E402
from test_data_safety_e2e import _body, _call, _page, _wait_body  # noqa: E402

pytestmark = pytest.mark.skipif(os.name == "nt" or not hasattr(os, "geteuid") or os.geteuid() == 0,
                                reason="needs a folder this user can't write in")


def _writable(vault, on):
    for d, _, _ in os.walk(vault):
        os.chmod(d, 0o700 if on else 0o500)


@pytest.fixture()
def server(tmp_path):
    vault = tmp_path / "vault"
    with run_server(vault, env={"RB_WATCH": "0"}) as s:
        _call(s.base, "POST", "/api/notes", {"type": "note", "title": "Plan", "body": "written before, with a rare word: zyzzyva"})
    _writable(vault, False)
    try:
        with run_server(vault, env={"RB_WATCH": "0"}) as s:
            yield {"base": s.base, "vault": vault}
    finally:
        _writable(vault, True)


def test_a_read_only_library_is_read_and_what_is_typed_stays_until_it_can_be_saved(ctx, server):
    page = _page(ctx, server)
    page.evaluate("window.__rb.loadStatus()")
    expect(page.locator(".toast", has_text="You can read everything")).to_be_visible()
    assert [n["id"] for n in _call(server["base"], "GET", "/api/search?q=zyzzyva")[1]] == ["plan"]
    page.evaluate("window.__rb.openNote('plan')")
    expect(_body(page)).to_have_value("written before, with a rare word: zyzzyva")
    _body(page).fill("an hour of work")
    expect(page.locator(".toast", has_text="What you typed is still in the window").first).to_be_visible()
    page.wait_for_timeout(1500)
    expect(_body(page)).to_have_value("an hour of work")
    assert not [p for p in server["vault"].rglob("*.tmp")]
    _writable(server["vault"], True)
    _body(page).press("End")
    _body(page).type(".")
    _wait_body(page, server, "plan", "an hour of work.")
