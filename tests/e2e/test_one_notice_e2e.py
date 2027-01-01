"""One notice for each cause of errors (static/app.js causeToast), however much fails of it, with a Try again that works.

Run:  python -m pytest -q tests/e2e/test_one_notice_e2e.py
"""
from __future__ import annotations

import json
import re

import pytest

pytest.importorskip("playwright.sync_api")
from playwright.sync_api import expect  # noqa: E402

from test_data_safety_e2e import _call, _wait_body  # noqa: E402
from test_note_draft_e2e import _note, _opened, pytestmark, server  # noqa: E402,F401  (the fixture: research brain at one address, which can stop)

FULL = "This computer's disk is full, so research brain couldn't save that. Free up some space, then try again."


def _fail_all(page, nid):
    """Saving a note, opening one and another thing, each at once."""
    page.evaluate("""async (id) => { const rb = window.__rb, no = (what) => (e) => rb.toastErr(e, what);
        await Promise.all([rb.api('POST', '/api/notes', { type: 'note', title: 'x' }).catch(no('Could not add it')),
          rb.api('PUT', '/api/ui-state', { theme: 'dark' }).catch(no('Could not save that'))]); }""", nid)


def test_research_brain_gone_is_said_once_and_try_again_goes_on(ctx, server):
    nid = _note(server)
    page, ta = _opened(ctx, server, nid)
    server.crash()
    ta.fill("a new thought")
    expect(page.locator("#save-indicator")).to_have_text("Not saved")
    _fail_all(page, nid)
    told = page.locator("#toasts .toast", has_text="is not answering")
    expect(told).to_have_count(1)
    for what in ("Save failed", "Could not add it", "Could not save that"):
        expect(told).to_contain_text(what)
    assert told.inner_text().count("is not answering") == 1
    again = told.get_by_role("button", name="Try again")
    again.click()
    expect(again).to_be_enabled()   # not there yet: it stays, to be tried once more
    expect(told).to_have_count(1)
    server.start()   # (the window notices that by itself too; the button: the next test)
    _wait_body(page, server, nid, "a new thought")
    expect(told).to_have_count(0)
    expect(page.locator("#status")).not_to_have_class(re.compile("down"))


def test_try_again_finds_research_brain_there(ctx, server):
    page, _ta = _opened(ctx, server, _note(server))
    page.route("**/api/**", lambda r: r.abort())   # not there for this window only, so that nothing but the button finds it again
    _fail_all(page, "")
    told = page.locator("#toasts .toast", has_text="is not answering")
    expect(told).to_have_count(1)
    expect(page.locator("#status")).to_have_class(re.compile("down"))
    page.unroute("**/api/**")
    told.get_by_role("button", name="Try again").click()
    expect(page.locator(".toast", has_text="research brain is there again.")).to_be_visible()
    expect(told).to_have_count(0)
    expect(page.locator("#status")).not_to_have_class(re.compile("down"))


def test_a_full_disk_is_said_once_and_try_again_saves(ctx, server):
    nid = _note(server)
    page, ta = _opened(ctx, server, nid)
    page.route(re.compile(r"/api/(notes|ui-state)"), lambda r: r.fallback() if r.request.method == "GET" else r.fulfill(
        status=507, content_type="application/json", body=json.dumps({"detail": FULL, "disk_full": True})))
    _fail_all(page, nid)
    told = page.locator("#toasts .toast", has_text="disk is full")
    expect(told).to_have_count(1)
    expect(told.get_by_role("button")).to_have_count(0)   # nothing of it can be done again from here
    ta.fill("a new thought")
    expect(told).to_contain_text("Save failed")
    expect(told).to_have_count(1)
    told.get_by_role("button", name="Try again").click()
    expect(page.locator("#save-indicator")).to_have_text("Not saved")
    expect(told.get_by_role("button", name="Try again")).to_be_visible()   # still full: said again, once
    expect(told).to_have_count(1)
    page.unroute_all()
    told.get_by_role("button", name="Try again").click()
    _wait_body(page, server, nid, "a new thought")
    expect(told).to_have_count(0)


def _full(page):
    page.route(re.compile(r"/api/(notes|ui-state|chats)"), lambda r: r.fallback() if r.request.method == "GET" else r.fulfill(
        status=507, content_type="application/json", body=json.dumps({"detail": FULL, "disk_full": True})))


def test_the_notice_goes_once_what_it_named_is_saved(ctx, server):
    """It stayed for as long as it took to read, though the note had been saved by the next letter."""
    nid = _note(server)
    page, ta = _opened(ctx, server, nid)
    _full(page)
    ta.fill("a new thought")
    told = page.locator("#toasts .toast", has_text="disk is full")
    expect(told).to_contain_text("Save failed")
    page.evaluate("""() => { const rb = window.__rb; rb.S.chat = [{ role: 'user', content: 'q' }, { role: 'assistant', content: 'a', passages: [] }]; return rb.persistChat(); }""")
    expect(told).to_contain_text("This conversation could not be saved")
    page.unroute_all()
    ta.press("End")
    page.keyboard.type(" and more")
    _wait_body(page, server, nid, "a new thought and more")
    expect(told).not_to_contain_text("Save failed", timeout=3000)   # what is not saved yet is still said
    expect(told).to_contain_text("This conversation could not be saved")
    page.evaluate("window.__rb.persistChat()")
    expect(told).to_have_count(0, timeout=3000)


def test_try_again_says_what_it_does_again(ctx, server):
    page, ta = _opened(ctx, server, _note(server))
    _full(page)
    ta.fill("a new thought")
    told = page.locator("#toasts .toast", has_text="disk is full")
    expect(told.get_by_role("button")).to_have_text("Try again")   # all that is named
    _fail_all(page, "")
    expect(told).to_contain_text("Could not add it")
    expect(told.get_by_role("button")).to_have_text("Try again to save the note")   # not what was to be added
    page.evaluate("""() => { const rb = window.__rb; rb.S.chat = [{ role: 'user', content: 'q' }, { role: 'assistant', content: 'a', passages: [] }]; return rb.persistChat(); }""")
    expect(told.get_by_role("button")).to_have_text("Try again to save the note and the conversation")
    page.unroute_all()
    told.get_by_role("button").click()
    expect(page.locator("#save-indicator")).to_have_text("Saved")
    expect(told).to_have_count(0)
    page.wait_for_function("async () => (await (await fetch('/api/chats/library')).json()).messages.length === 2")


def test_two_causes_have_a_notice_each(ctx, server):
    page, _ta = _opened(ctx, server, _note(server))
    page.evaluate("""() => { const rb = window.__rb;
        for (const [what, why] of [['One', 'This is wrong'], ['Two', 'That is wrong']]) rb.toastErr(new Error(why), what); }""")
    expect(page.locator("#toasts .toast.error")).to_have_count(2)
