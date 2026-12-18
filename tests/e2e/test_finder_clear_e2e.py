"""Find papers: "Clear all" empties the queue in one click. The papers on deck go to Dismissed, where any can be put
back; the finished searches go. (Before, each search was forgotten and each paper dismissed one at a time.)"""
from __future__ import annotations

import json

from playwright.sync_api import expect

from test_e2e import clear_vault, open_app


def _item(i, search, status="deck"):
    return {"id": f"i{i}", "key": f"k{i}", "search": search, "status": status, "title": f"Proposed paper {i}", "why": "fits",
            "library_id": "", "paper": {"abstract": "An abstract.", "authors": ["A. Author"], "year": 2024, "doi": f"10.1/p{i}"}}


def test_clear_all_empties_the_queue_and_a_paper_can_be_put_back(ctx, server):
    clear_vault(server)
    state = {"searches": [{"id": "s1", "topic": "breathing mode", "status": "done", "added": 2, "started_at": "2026-12-01T10:00:00"},
                          {"id": "s2", "topic": "krypton models", "status": "done", "added": 1, "started_at": "2026-12-02T10:00:00"},
                          {"id": "s3", "topic": "a failed one", "status": "error", "error": "No AI.", "added": 0, "started_at": "2026-12-03T10:00:00"}],
             "items": [_item(1, "s1"), _item(2, "s1"), _item(3, "s2")]}
    calls = []

    def view():
        deck = sum(1 for i in state["items"] if i["status"] == "deck")
        return {**state, "deck": deck, "running": 0}

    def finder(route):
        req = route.request
        path = req.url.split("/api/finder", 1)[1].split("?")[0]
        calls.append((req.method, path))
        if req.method == "POST" and path == "/clear":
            n = 0
            for i in state["items"]:
                if i["status"] == "deck":
                    i["status"] = "dismissed"
                    n += 1
            state["searches"] = []
            return route.fulfill(json={"dismissed": n, "deck": 0})
        if req.method == "PUT" and path.startswith("/items/"):
            it = next(i for i in state["items"] if i["id"] == path.rsplit("/", 1)[1])
            it["status"] = json.loads(req.post_data)["status"]
            return route.fulfill(json={"item": it, "deck": view()["deck"]})
        return route.fulfill(json=view())

    ctx.route("**/api/finder**", finder)
    page = open_app(ctx, server)
    page.click("#btn-finder")
    deck = page.locator(".rbk-sheet .fp-deck")
    expect(deck.locator(".fp-search")).to_have_count(3)
    expect(deck.locator(".fp-paper")).to_have_count(3)
    clear = deck.locator(".fp-deck-h button", has_text="Clear all")
    expect(clear).to_be_visible()
    clear.click()
    # one click, one request: nothing left to review, and no search left to forget
    expect(deck.locator(".fp-search")).to_have_count(0)
    expect(deck.locator(".fp-deck-h .n")).to_have_text("")
    assert [c for c in calls if c[0] != "GET"] == [("POST", "/clear")]
    expect(deck.locator(".fp-deck-h button", has_text="Clear all")).to_have_count(0)  # nothing to clear: no button
    # the papers are under Dismissed; one put back is on deck again, though its search is gone
    gone = deck.locator("details.fp-dismissed")
    expect(gone.locator("summary")).to_have_text("Dismissed (3)")
    gone.locator("summary").click()
    # the list stays open when the queue is read and drawn again (it shut itself, and the button under the
    # pointer was gone: the release build of 3.0.7 failed here)
    page.evaluate("window.__rbFinder.refresh()")
    expect(deck.locator("details.fp-dismissed[open] .fp-paper")).to_have_count(3)
    gone = deck.locator("details.fp-dismissed")
    gone.locator(".fp-paper", has_text="Proposed paper 2").locator("button", has_text="Put back on deck").click()
    back = deck.locator(".fp-loose .fp-paper")
    expect(back).to_have_count(1)
    expect(back.locator(".fp-title")).to_have_text("Proposed paper 2")
    expect(deck.locator(".fp-deck-h .n")).to_have_text("1 to review")
    expect(deck.locator("details.fp-dismissed summary")).to_have_text("Dismissed (2)")
    assert not page.errors
