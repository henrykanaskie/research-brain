"""A private note whose file went away outside the app: the window says so, and Settings, Permissions is where you say that
you deleted it (static/privacy.js).

Run:  python -m pytest -q tests/e2e/test_private_lost_e2e.py   (RB_E2E_SHOTS=<dir> saves screenshots)
"""
from __future__ import annotations

import json
import os
import urllib.request

import pytest

pytest.importorskip("playwright.sync_api")
from playwright.sync_api import expect  # noqa: E402

SHOTS = os.environ.get("RB_E2E_SHOTS")
# (each its own text: what another private note says as well is not lost)
BODIES = {"Quokka plan": "marmot colonies hibernate underneath granite boulders throughout Himalayan winters without drinking or eating anything until spring",
          "Okapi plan": "pelican cathodes keep their emission steady because xenon reaches every pore before barium has left the tungsten matrix",
          "Stays": "wolverine carbide coats the channel wall so that sputtering falls below what any magnet topology has reached so far"}


def _note(server, title: str) -> str:
    req = urllib.request.Request(server["base"] + "/api/notes", method="POST", headers={"Content-Type": "application/json"},
                                 data=json.dumps({"type": "note", "title": title, "body": BODIES[title]}).encode())
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.load(r)["id"]


@pytest.mark.parametrize("width", [1400, 390])
def test_you_are_told_of_a_lost_private_note_and_can_say_that_you_deleted_it(ctx, server, width):
    for title in ("Quokka plan", "Okapi plan", "Stays"):
        _note(server, title)
    for title in ("Quokka plan", "Okapi plan"):
        next(server["vault"].parent.rglob(f"{title}.md")).unlink()
    page = ctx.new_page()
    page.set_viewport_size({"width": width, "height": 860})
    page.goto(server["base"] + "/")
    expect(page.locator("#notice")).to_contain_text("2 private items are gone from your library")
    page.locator("#notice .n-next").click()
    page.evaluate("window.__rbSettings.open('privacy')")
    lost = page.locator("#pv-lost")
    expect(lost).to_contain_text("“Quokka plan”")
    lost.scroll_into_view_if_needed()
    if SHOTS:
        page.screenshot(path=os.path.join(SHOTS, f"lost-{width}.png"))
    lost.locator("p", has_text="Quokka plan").get_by_role("button").click()
    expect(lost).not_to_contain_text("Quokka plan")
    expect(lost).to_contain_text("Okapi plan")
    lost.get_by_role("button", name="I deleted it").click()
    expect(lost).to_be_empty()


@pytest.mark.parametrize("width", [1400, 390])
def test_you_can_go_on_without_the_list_when_it_was_lost_itself(ctx, server, width):
    page = ctx.new_page()
    page.set_viewport_size({"width": width, "height": 860})

    def without_the_list(route):
        got = route.fetch()
        route.fulfill(response=got, json={**got.json(), "lost_unknown": True})
    page.route("**/api/privacy", without_the_list)  # (a running app puts it back by itself)
    page.goto(server["base"] + "/")
    page.evaluate("window.__rbSettings.open('privacy')")
    lost = page.locator("#pv-lost")
    expect(lost).to_contain_text("This list (private_lost.json")
    lost.scroll_into_view_if_needed()
    if SHOTS:
        page.screenshot(path=os.path.join(SHOTS, f"list-{width}.png"))
    lost.get_by_role("button", name="Go on without the list").click()
    expect(lost).to_be_empty()
