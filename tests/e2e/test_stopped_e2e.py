"""Stop on something slow is no fault, and a library whose loading was stopped or failed can be loaded again.

Run:  python -m pytest -q tests/e2e/test_stopped_e2e.py
"""
from __future__ import annotations

import pytest

pytest.importorskip("playwright.sync_api")
from playwright.sync_api import expect  # noqa: E402

from test_data_safety_e2e import _call, _page  # noqa: E402


@pytest.mark.parametrize("how", ["stopped", "failed"])
def test_a_library_that_was_not_loaded_says_so_and_is_loaded_again(ctx, server, how):
    """It said research brain was closed, and then "still loading" for good."""
    _call(server["base"], "POST", "/api/notes", {"type": "note", "title": f"Zirconium {how}", "body": "x"})
    held = []
    ctx.route("**/api/graph*", lambda r: held.append(r) if how == "stopped" else r.abort())
    page = ctx.new_page()
    page.goto(server["base"] + "/")
    if how == "stopped":
        page.get_by_role("button", name="Stop: Loading the map").click(timeout=20000)
    note = page.locator(".toast", has_text="Your library is not loaded")
    expect(note).to_be_visible(timeout=20000)
    if how == "stopped":
        expect(page.locator(".toast", has_text="is not answering")).to_have_count(0)
    page.wait_for_function("window.__rb.nothing('x') === 'Your library is not loaded.'")
    ctx.unroute("**/api/graph*")
    if how == "stopped":
        note.get_by_role("button", name="Load again").click()
    else:
        page.locator("#search-input").fill("zirconium failed")   # asking for something in it loads it too
        expect(page.locator("#search-count")).to_have_text("1", timeout=15000)
    page.wait_for_function("window.__rb.S.nodes.size >= 1")


def test_stop_is_not_told_as_research_brain_being_gone(ctx, server):
    qid = _call(server["base"], "POST", "/api/notes", {"type": "question", "title": "Why do plumes diverge?"})[1]["id"]
    page = _page(ctx, server)
    page.evaluate("id => window.__rb.openNote(id)", qid)
    expect(page.locator("#oq-ai .oq-tools")).to_be_visible()
    assert "null" not in page.locator("#oq-ai").inner_text()
    ctx.route(f"**/api/questions/{qid}/evidence?slow", lambda r: None)
    page.evaluate("""(id) => { window.__rb.api('GET', `/api/questions/${id}/evidence?slow`).catch((e) => window.__rb.toastErr(e, 'Could not do it')); }""", qid)
    page.locator("#tasks .t-stop").first.click(timeout=20000)
    expect(page.locator(".toast", has_text="Stopped.")).to_be_visible()
    expect(page.locator(".toast", has_text="Could not do it")).to_have_count(0)
    assert page.evaluate("window.__rb.S.online")
