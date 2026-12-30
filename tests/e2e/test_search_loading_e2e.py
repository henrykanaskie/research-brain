"""Searching while a large library is still coming in: the count said 0, and Enter "Nothing matches that search".

Run:  python -m pytest -q tests/e2e/test_search_loading_e2e.py
"""
from __future__ import annotations

import pytest

pytest.importorskip("playwright.sync_api")
from playwright.sync_api import expect  # noqa: E402

from test_data_safety_e2e import _call  # noqa: E402


@pytest.mark.parametrize("width", [1280, 390])
def test_a_search_before_the_library_is_there_says_so_and_counts_when_it_is(ctx, server, width):
    _call(server["base"], "POST", "/api/notes", {"type": "note", "title": "Zirconium notes", "body": "x"})
    held = []
    ctx.route("**/api/graph*", lambda r: held.append(r))
    page = ctx.new_page()
    page.set_viewport_size({"width": width, "height": 800})
    page.goto(server["base"] + "/")
    page.wait_for_function("window.__rb && window.__rb.S")
    if width > 600:
        page.locator("#search-input").fill("zirconium")
        expect(page.locator("#search-count")).to_have_text("loading")
        page.locator("#search-input").press("Enter")
        expect(page.locator(".toast", has_text="still loading")).to_be_visible()
    else:
        expect(page.locator(".m-empty")).to_contain_text("still loading")
    expect(page.get_by_text("Nothing matches that search.")).to_have_count(0)
    expect(page.get_by_text("Your library is empty.").locator("visible=true")).to_have_count(0)
    ctx.unroute("**/api/graph*")
    for r in held:
        r.continue_()
    if width > 600:
        expect(page.locator("#search-count")).to_have_text("1", timeout=15000)
    else:
        expect(page.locator(".m-empty")).to_have_count(0, timeout=15000)
