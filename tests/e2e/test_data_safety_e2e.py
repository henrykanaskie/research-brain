"""Data safety, as the page shows it (static/notesafe.js, static/memory.js; the server side is app/netgate.py,
app/versions.py, app/safety_api.py, app/memory.py).

Offline: the switch in Settings > Permissions says what it covers and what it does not (the AI), turns every
outbound request off (a PDF from a link is then refused with the reason), and can be turned off again.
Stale saves: a note changed somewhere else while it is open here is not overwritten: a dialog shows both texts;
"Keep mine" saves mine and keeps theirs under Versions, "Take theirs" shows theirs and keeps mine under Versions.
Versions: the list at the foot of a note, and Restore. Findings: what the AI proposed waits in Memory with the
paper it came from, with Keep and Discard.

Run:  python -m pytest -q tests/e2e/test_data_safety_e2e.py   (RB_E2E_SHOTS=<dir> saves screenshots)
"""
from __future__ import annotations

import json
import os
import urllib.error
import urllib.request

import pytest

pytest.importorskip("playwright.sync_api")
from playwright.sync_api import expect  # noqa: E402

SHOTS = os.environ.get("RB_E2E_SHOTS")


def _call(base, method, path, body=None):
    req = urllib.request.Request(base + path, method=method, data=None if body is None else json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status, json.load(r)
    except urllib.error.HTTPError as e:
        return e.code, json.load(e)


def _shot(page, name):
    if SHOTS:
        os.makedirs(SHOTS, exist_ok=True)
        page.screenshot(path=f"{SHOTS}/{name}.png")


def _page(ctx, server):
    page = ctx.new_page()
    page.errors = []
    page.on("pageerror", lambda e: page.errors.append(str(e)))
    page.goto(server["base"] + "/")
    page.wait_for_function("window.__rb && window.__rb.openNote && window.__rbSafety && window.__rbSettings")
    return page


def _body(page):
    ta = page.locator("#panel textarea.body-field")
    if not ta.is_visible():
        page.locator("#panel .section[data-sec='Notes'] .seg button", has_text="Edit").click()
    expect(ta).to_be_visible()
    return ta


def _wait_body(page, server, nid, want):
    for _ in range(150):
        if _call(server["base"], "GET", f"/api/notes/{nid}")[1]["body"].rstrip() == want:
            return
        page.wait_for_timeout(100)
    raise AssertionError(_call(server["base"], "GET", f"/api/notes/{nid}")[1]["body"])


def test_offline_switch_in_settings(ctx, server):
    page = _page(ctx, server)
    page.evaluate("window.__rbSettings.open('offline')")
    sec = page.locator("#ls-offline")
    expect(sec).to_be_visible()
    expect(sec).to_contain_text("What it turns off:")
    expect(sec).to_contain_text("Semantic Scholar, OpenAlex")
    expect(sec).to_contain_text("Checking for and downloading updates")
    expect(sec).to_contain_text("Not covered:")          # said plainly: the AI is separate
    expect(sec).to_contain_text("the AI you chose in Settings")
    sw = sec.locator("#ns-offline")
    expect(sw).not_to_be_checked()
    expect(sec.locator(".ns-off-state")).to_have_text("Off.")
    sec.scroll_into_view_if_needed()
    _shot(page, "offline-off")

    sw.check()
    expect(sec.locator(".ns-off-state")).to_have_text("On.")
    expect(page.locator("#library-settings .ls-msg")).to_contain_text("Offline is on")
    assert _call(server["base"], "GET", "/api/offline")[1]["offline"] is True
    st, d = _call(server["base"], "POST", "/api/import/url", {"url": "https://example.org/paper.pdf"})
    assert st == 503 and "Offline is on" in d["detail"]
    _shot(page, "offline-on")

    # it is still on after the page is loaded again (it is a setting, not a page state)
    page.reload()
    page.wait_for_function("window.__rbSafety && window.__rbSettings")
    page.evaluate("window.__rbSettings.open('offline')")
    sw = page.locator("#ls-offline #ns-offline")
    expect(sw).to_be_checked()
    sw.uncheck()
    expect(page.locator("#ls-offline .ns-off-state")).to_have_text("Off.")
    assert _call(server["base"], "GET", "/api/offline")[1]["offline"] is False
    assert not page.errors, page.errors


def test_try_again_right_after_decide_later_asks_again(ctx, server):
    """While your text was still being put under Versions, the button did nothing."""
    base = server["base"]
    nid = _call(base, "POST", "/api/notes", {"type": "note", "title": "Slow disk", "body": "As first written."})[1]["id"]
    page = _page(ctx, server)
    page.evaluate("id => window.__rb.openNote(id)", nid)
    expect(_body(page)).to_have_value("As first written.")
    held = []
    page.route("**/versions", lambda r: held.append(r) if r.request.method == "POST" else r.continue_())
    assert _call(base, "PUT", f"/api/notes/{nid}", {"body": "Changed elsewhere."})[0] == 200
    _body(page).fill("Still thinking.")
    card = page.locator(".ns-card")
    expect(card).to_be_visible()
    card.get_by_role("button", name="Decide later").click()
    expect(card).to_be_hidden()
    page.locator("#btn-save").click()
    page.wait_for_function("true")
    assert held
    held.pop(0).continue_()
    expect(card).to_be_visible(timeout=4000)


def test_a_note_changed_somewhere_else_asks_keep_mine_or_take_theirs(ctx, server):
    base = server["base"]
    nid = _call(base, "POST", "/api/notes", {"type": "note", "title": "Shared plan", "body": "The plan as first written."})[1]["id"]
    page = _page(ctx, server)
    page.evaluate("id => window.__rb.openNote(id)", nid)
    ta = _body(page)
    expect(ta).to_have_value("The plan as first written.")

    # another window (or Obsidian, or a phone) saves a different text while this one is open
    assert _call(base, "PUT", f"/api/notes/{nid}", {"body": "Changed on the phone."})[0] == 200
    ta.fill("My longer rewrite of the plan, typed here.")
    card = page.locator(".ns-card")
    expect(card).to_be_visible()
    expect(card).to_contain_text("This note was changed somewhere else")
    expect(card.locator(".ns-side").nth(0)).to_contain_text("My longer rewrite of the plan, typed here.")
    expect(card.locator(".ns-side").nth(1)).to_contain_text("Changed on the phone.")
    assert _call(base, "GET", f"/api/notes/{nid}")[1]["body"].rstrip() == "Changed on the phone."  # nothing overwritten
    _shot(page, "stale-choice")

    card.get_by_role("button", name="Keep mine").click()
    expect(card).to_be_hidden()
    _wait_body(page, server, nid, "My longer rewrite of the plan, typed here.")
    vs = _call(base, "GET", f"/api/notes/{nid}/versions")[1]["versions"]
    assert vs[0]["why"] == "Replaced by your version" and vs[0]["preview"] == "Changed on the phone."
    expect(page.locator("#save-indicator")).to_have_text("Saved")

    # again, and this time theirs is taken: the editor shows it, and my text is under Versions
    assert _call(base, "PUT", f"/api/notes/{nid}", {"body": "Changed on the phone, again."})[0] == 200
    ta = _body(page)
    ta.fill("A second rewrite I will give up.")
    expect(card).to_be_visible()
    card.get_by_role("button", name="Take theirs").click()
    expect(card).to_be_hidden()
    expect(_body(page)).to_have_value("Changed on the phone, again.")
    assert _call(base, "GET", f"/api/notes/{nid}")[1]["body"].rstrip() == "Changed on the phone, again."
    vs = _call(base, "GET", f"/api/notes/{nid}/versions")[1]["versions"]
    assert vs[0]["why"] == "Your text, not saved" and vs[0]["preview"] == "A second rewrite I will give up."

    # "Decide later" keeps the text in the editor, unsaved, and saves nothing
    assert _call(base, "PUT", f"/api/notes/{nid}", {"body": "A third change elsewhere."})[0] == 200
    ta = _body(page)
    ta.fill("Text I am still thinking about.")
    expect(card).to_be_visible()
    card.get_by_role("button", name="Decide later").click()
    expect(card).to_be_hidden()
    expect(_body(page)).to_have_value("Text I am still thinking about.")
    expect(page.locator("#save-indicator")).to_have_text("Not saved")
    assert _call(base, "GET", f"/api/notes/{nid}")[1]["body"].rstrip() == "A third change elsewhere."
    page.locator("#btn-save").click()   # Try again: asked again; this time mine
    expect(card).to_be_visible()
    card.get_by_role("button", name="Keep mine").click()
    _wait_body(page, server, nid, "Text I am still thinking about.")

    # Versions, at the foot of the note: the list, and Restore
    btn = page.locator("#panel .ns-versions-btn")
    btn.scroll_into_view_if_needed()
    btn.click()
    expect(card).to_be_visible()
    expect(card).to_contain_text("Versions of this note")
    rows = card.locator(".ns-v")
    assert rows.count() >= 4
    expect(rows.first).to_contain_text("A third change elsewhere.")
    _shot(page, "versions")
    row = card.locator(".ns-v", has_text="The plan as first written.")
    row.get_by_role("button", name="Show").click()
    expect(row.locator("pre")).to_have_text("The plan as first written.")
    row.get_by_role("button", name="Restore").click()
    expect(card).to_be_hidden()
    expect(_body(page)).to_have_value("The plan as first written.")
    assert _call(base, "GET", f"/api/notes/{nid}")[1]["body"].rstrip() == "The plan as first written."
    vs = _call(base, "GET", f"/api/notes/{nid}/versions")[1]["versions"]
    assert vs[0]["why"] == "Before a restore" and vs[0]["preview"] == "Text I am still thinking about."
    assert not page.errors, page.errors


def test_a_proposed_finding_waits_in_memory_for_keep_or_discard(ctx, server):
    base = server["base"]
    paper = _call(base, "POST", "/api/notes", {"type": "paper", "title": "Krypton collisional radiative model",
                                               "authors": ["Dressler"], "year": 2021, "abstract": "Line ratios."})[1]["id"]
    from research_brain import memory as M
    mem = M.Memory(server["vault"] / "memory", note_exists=lambda i: i == paper)
    mem.propose("Krypton line ratios gave an electron temperature of 4.2 eV near the plume.", [paper])
    mem.propose("The 811 to 826 nm ratio is the most temperature sensitive of the krypton lines.", [paper])

    page = _page(ctx, server)
    expect(page.locator("#btn-memory")).to_have_attribute("data-n", "2")  # a count on the icon, which stays
    expect(page.locator("#btn-memory svg")).to_have_count(1)
    page.evaluate("window.__rbMemory.open()")
    sec = page.locator(".mm-waiting")
    expect(sec).to_be_visible()
    expect(sec).to_contain_text("Waiting for your approval (2)")
    expect(sec.locator(".mm-pend")).to_have_count(2)
    first = sec.locator(".mm-pend").first
    expect(first).to_contain_text("4.2 eV")
    expect(first.locator(".mm-chip")).to_have_text("Krypton collisional radiative model")   # its source paper
    assert _call(base, "GET", "/api/memory")[1]["findings"] == []                            # nothing kept yet
    page.wait_for_timeout(300)  # the view fades in
    _shot(page, "findings-approval")

    first.get_by_role("button", name="Keep").click()
    expect(sec.locator(".mm-pend")).to_have_count(1)
    expect(page.locator(".mm-f:not(.mm-pend)", has_text="4.2 eV")).to_be_visible()
    assert [f["text"] for f in _call(base, "GET", "/api/memory")[1]["findings"]] == [
        "Krypton line ratios gave an electron temperature of 4.2 eV near the plume."]

    sec.locator(".mm-pend").first.get_by_role("button", name="Discard").click()
    expect(page.locator(".mm-waiting")).to_have_count(0)
    assert _call(base, "GET", "/api/memory/pending")[1]["pending"] == []
    assert len(_call(base, "GET", "/api/memory")[1]["findings"]) == 1
    expect(page.locator("#btn-memory")).not_to_have_attribute("data-n", __import__("re").compile(".*"))
    assert not page.errors, page.errors
