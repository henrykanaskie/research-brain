"""The search box finds what is written in a note, not only its title (static/app.js findWords)."""
from __future__ import annotations

import json
import urllib.request

import pytest

pytest.importorskip("playwright.sync_api")
from playwright.sync_api import expect  # noqa: E402


@pytest.fixture()
def notes(server):
    made = []

    def add(**note):
        req = urllib.request.Request(server["base"] + "/api/notes", json.dumps({"type": "note", **note}).encode(), {"Content-Type": "application/json"})
        made.append(json.load(urllib.request.urlopen(req))["id"])
        return made[-1]
    add(title="Drift of the second probe", body="The xylograph drifted by two millimetres.")
    add(title="Why this one", body="Nothing here.", saved_because="for its zymurgy table")
    add(title="Xylograph manual", body="A manual.")
    yield made
    for nid in made:
        urllib.request.urlopen(urllib.request.Request(f"{server['base']}/api/notes/{nid}", method="DELETE"))


def _open(ctx, server, notes, width=1300):
    page = ctx.new_page()
    page.set_viewport_size({"width": width, "height": 800})
    page.goto(server["base"])
    page.wait_for_function("id => window.__rb && window.__rb.S.loaded && window.__rb.S.nodes.has(id)", arg=notes[2])
    return page


def test_words_in_a_note_are_found_after_those_in_a_title(ctx, server, notes):
    page = _open(ctx, server, notes)
    box = page.locator("#search-input")
    box.fill("xylograph")
    expect(page.locator("#search-count")).to_have_text("2")
    assert page.evaluate("window.__rb.S.ranked.map((n) => n.id)") == [notes[2], notes[0]]
    box.fill("zymurgy")
    expect(page.locator("#search-count")).to_have_text("1")
    box.fill("no such word at all")
    expect(page.locator("#search-count")).to_have_text("0")
    # Enter at once, before the answer has come
    box.fill("millimetres")
    box.press("Enter")
    page.wait_for_function("id => window.__rb.S.cur && window.__rb.S.cur.id === id", arg=notes[0])
    box.fill("")
    page.wait_for_timeout(400)
    expect(page.locator("#search-count")).to_have_text("")


def test_the_list_on_a_phone_has_them_too(ctx, server, notes):
    page = _open(ctx, server, notes, width=390)
    page.locator("#m-search").fill("xylograph")
    expect(page.locator("#m-list")).to_contain_text("Drift of the second probe")


def test_it_does_not_say_that_nothing_matches_before_it_knows(ctx, server, notes):
    page = _open(ctx, server, notes)
    held, toast = [], page.locator("#toasts, .toast").last
    page.route("**/api/search?**", lambda r: held.append(r))
    box = page.locator("#search-input")
    box.fill("millimetres")
    page.wait_for_timeout(400)
    box.press("ArrowDown")
    expect(toast).to_contain_text("Still searching")
    held.pop().abort()
    page.wait_for_function("window.__rb.nothingFound().includes('could not be searched just now')")
    page.unroute("**/api/search?**")
    box.fill("no such word at all")
    page.wait_for_function("window.__rb.nothingFound() === 'Nothing matches that search.'")
