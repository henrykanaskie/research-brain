"""Text typed in a note that could not be saved is kept in the browser (static/app.js, as the chat box does): research
brain stopping, or a window that is loaded again meanwhile, never loses it, and it never replaces newer text unasked.

Run:  python -m pytest -q tests/e2e/test_note_draft_e2e.py
"""
from __future__ import annotations

import os
import re
import subprocess
import sys
import time

import pytest

pytest.importorskip("playwright.sync_api")
from playwright.sync_api import expect  # noqa: E402

from rb_testserver import OFFLINE_ENV, _die_with_parent, free_socket, known_server  # noqa: E402
from test_data_safety_e2e import _body, _call, _page, _wait_body  # noqa: E402

pytestmark = pytest.mark.skipif(os.name != "posix", reason="starts research brain again at the same address")
LONG = "word " * 14000  # more than a request sent by a closing window can carry
NOTE = "() => { const c = window.__rb.S.cur; return c && c.id; }"


class App:
    """research brain at one address, which can stop as in a crash and be there again."""

    def __init__(self, folder):
        with free_socket() as s:
            self.port = s.getsockname()[1]
        self.folder, self.base, self.proc = folder, f"http://127.0.0.1:{self.port}", None

    def start(self, library="vault"):
        env = {**os.environ, **OFFLINE_ENV, "RB_VAULT": str(self.folder / library), "RB_DATA_DIR": str(self.folder / "data"),
               "RB_CLAUDE_WORKDIR": str(self.folder / "work"), "RB_FAKE_CLAUDE": "1", "RB_EMBEDDER": "tfidf", "RB_OCR_ENGINE": "none",
               "RB_BACKUP_ASK": "0", "RB_UI_RESTORE": "0", "RB_PORT": str(self.port)}
        with open(self.folder / "log", "a") as log:
            self.proc = subprocess.Popen([sys.executable, "-m", "uvicorn", "research_brain.server:app", "--host", "127.0.0.1", "--port",
                                          str(self.port), "--log-level", "warning"], env=env, stdout=log, stderr=log, preexec_fn=_die_with_parent)
        for _ in range(200):
            try:
                return _call(self.base, "GET", "/api/status")
            except OSError:
                time.sleep(0.2)
        raise AssertionError((self.folder / "log").read_text())

    def crash(self):
        self.proc.kill()
        self.proc.wait(10)

    def __getitem__(self, key):  # what the shared fixtures and helpers read
        return getattr(self, key)


@pytest.fixture()
def server(tmp_path):
    app = App(tmp_path)
    with known_server(app.port, tmp_path / "data"):
        app.start()
        yield app
        app.crash()


def _note(server, body="old"):
    return _call(server.base, "POST", "/api/notes", {"type": "note", "title": "Plan", "body": body})[1]["id"]


def _opened(ctx, server, nid):
    page = _page(ctx, server)
    page.on("dialog", lambda d: d.accept())
    page.evaluate("(id) => window.__rb.openNote(id)", nid)
    return page, _body(page)


def _unsaved(page, server, ta, text):
    """`text`, typed while research brain is not there."""
    server.crash()
    ta.fill(text)
    expect(page.locator("#save-indicator")).to_have_text("Not saved")


def _unaware(page):
    """A window that has not noticed yet that another library is open: once it has, it is covered and nothing can be typed in it."""
    page.evaluate("window.__rbOther = null")


def _loaded_again(page):
    page.reload()
    page.wait_for_function("window.__rb && window.__rb.openNote && window.__rbSafety")


def test_the_dot_says_at_once_that_research_brain_stopped_and_what_was_typed_is_saved_when_it_is_back(ctx, server):
    nid = _note(server)
    page, ta = _opened(ctx, server, nid)
    page.wait_for_function("window.RBEvents.live")
    server.crash()
    expect(page.locator("#status")).to_have_class(re.compile("down"), timeout=5000)
    ta.fill("a new thought")
    expect(page.locator(".toast", has_text="Open it again").first).to_be_visible()
    server.start()
    _wait_body(page, server, nid, "a new thought")
    expect(page.locator("#save-indicator")).to_have_text("Saved")
    expect(page.locator("#status")).not_to_have_class(re.compile("down"))
    assert page.evaluate("Object.keys(localStorage).filter((k) => /draft/.test(k))") == []


def test_long_text_not_saved_is_back_when_the_window_loads_again(ctx, server):
    nid = _note(server)
    page, ta = _opened(ctx, server, nid)
    _unsaved(page, server, ta, LONG + "and the end")
    page.close()  # the window goes, with research brain not there to take anything
    server.start()
    page = _page(ctx, server)
    page.wait_for_function(NOTE)
    expect(page.locator(".toast", has_text="not been saved")).to_be_visible()
    expect(_body(page)).to_have_value(LONG + "and the end")
    _wait_body(page, server, nid, LONG + "and the end")
    page.wait_for_function("!window.__rb.unsaved()")
    _loaded_again(page)
    page.wait_for_timeout(1500)
    assert page.evaluate(NOTE) is None  # told once: it is saved


@pytest.mark.parametrize("pick, stays", [("#ns-theirs", "newer"), ("#ns-mine", "mine")])
def test_text_kept_is_not_put_over_newer_text_without_asking(ctx, server, pick, stays):
    nid = _note(server)
    page, ta = _opened(ctx, server, nid)
    _unsaved(page, server, ta, "mine")
    page.close()
    server.start()
    _call(server.base, "PUT", f"/api/notes/{nid}", {"body": "newer"})
    page = _page(ctx, server)
    expect(page.locator(".ns-card")).to_contain_text("changed somewhere else")
    expect(page.locator(".ns-card")).to_contain_text("newer")
    assert page.evaluate("window.__rb.S.cur.body").strip() == "newer"
    page.wait_for_timeout(1500)
    assert _call(server.base, "GET", f"/api/notes/{nid}")[1]["body"].strip() == "newer"
    page.locator(pick).click()
    _wait_body(page, server, nid, stays)
    expect(_body(page)).to_have_value(re.compile(rf"^{stays}\s*$"))
    gone, end = ({"newer", "mine"} - {stays}).pop(), time.monotonic() + 15
    while not any(gone in v["preview"] for v in _call(server.base, "GET", f"/api/notes/{nid}/versions")[1]["versions"]):
        assert time.monotonic() < end, "what was given up is in the note's versions"   # (sent after the press)
        page.wait_for_timeout(200)
    page.wait_for_function("!Object.keys(localStorage).some((k) => /draft/.test(k))")


def test_text_kept_is_not_shown_where_another_library_is_opened_and_is_back_in_its_own(ctx, server):
    nid = _note(server)
    page, ta = _opened(ctx, server, nid)
    page.locator("#btn-chat").click()
    page.locator("#chat-input").fill("a question of mine")
    _unsaved(page, server, ta, "mine alone")
    page.close()
    server.start("other")
    assert _note(server, "of somebody else") == nid
    page = _page(ctx, server)
    page.wait_for_function("window.__rb.S.online")
    page.evaluate("(id) => window.__rb.openNote(id)", nid)
    expect(_body(page)).to_have_value(re.compile("of somebody else"))
    page.wait_for_timeout(1500)
    assert _call(server.base, "GET", f"/api/notes/{nid}")[1]["body"].strip() == "of somebody else"
    expect(page.locator("#chat-input")).to_have_value("")
    page.close()
    server.crash()
    server.start()  # one's own again: nothing was lost
    page = _page(ctx, server)
    _wait_body(page, server, nid, "mine alone")
    expect(page.locator("#chat-input")).to_have_value("a question of mine")


def test_text_that_became_a_new_note_as_its_window_closed_is_not_offered_again(ctx, server):
    nid = _note(server)
    _call(server.base, "PUT", f"/api/notes/{nid}", {"title": "Renamed"})  # the new note has an id of its own then
    page, ta = _opened(ctx, server, nid)
    next((server.folder / "vault").rglob("Renamed.md")).unlink()
    ta.fill("a page of work")
    expect(page.locator(".toast", has_text="not in the library any more")).to_be_visible()
    other = ctx.new_page()
    page.close(run_before_unload=True)
    for _ in range(50):
        notes = [n for n in _call(server.base, "GET", "/api/graph")[1]["nodes"] if n["title"] == "Renamed"]
        if notes:
            break
        other.wait_for_timeout(100)  # (the closing window's question is answered meanwhile)
    assert len(notes) == 1 and notes[0]["id"] != nid
    page = _page(ctx, server)
    page.wait_for_function("window.__rb.S.online && !Object.keys(localStorage).some((k) => /draft/.test(k))")
    expect(page.locator(".toast", has_text="had not been saved")).to_have_count(0)


def test_a_window_still_open_does_not_save_into_another_library(ctx, server):
    nid = _note(server)
    page, ta = _opened(ctx, server, nid)
    _unsaved(page, server, ta, "mine alone")
    server.start("other")
    assert _note(server, "old") == nid  # the same words, in a library that is another
    page.wait_for_function("window.__rb.S.online")
    page.wait_for_timeout(1500)
    assert _call(server.base, "GET", f"/api/notes/{nid}")[1]["body"].strip() == "old"
    expect(ta).to_have_value("mine alone")


def test_text_discarded_or_of_a_note_that_is_gone(ctx, server):
    nid = _note(server)
    page, ta = _opened(ctx, server, nid)
    _unsaved(page, server, ta, "a page of work")
    page.close()
    server.start()
    _call(server.base, "DELETE", f"/api/notes/{nid}")
    page = _page(ctx, server)
    page.locator(".toast", has_text="not in the library any more").get_by_role("button", name="Save as a new note").click()
    page.wait_for_function(NOTE)
    new = page.evaluate(NOTE)
    assert _call(server.base, "GET", f"/api/notes/{new}")[1]["body"].strip() == "a page of work"
    ta = _body(page)
    _unsaved(page, server, ta, "a slip")
    page.evaluate("void window.__rb.askBeforeClose()")
    page.get_by_role("button", name="Close without saving").click()
    page.wait_for_function("!Object.keys(localStorage).some((k) => /draft/.test(k))")


def _closed(ctx, page):
    """The window is closed and "Leave" chosen, right after the last key."""
    other = ctx.new_page()  # (the browser stays)
    page.close(run_before_unload=True)
    other.wait_for_timeout(1500)
    other.close()


def _kept(page):
    return page.evaluate("Object.keys(localStorage).filter((k) => /draft/.test(k))")


def _asks_nothing(ctx, server):
    page = _page(ctx, server)
    page.wait_for_function("window.__rb.S.online")
    page.wait_for_timeout(1500)
    expect(page.locator(".ns-card")).to_have_count(0)
    expect(page.locator(".toast", has_text="had not been saved")).to_have_count(0)
    assert _kept(page) == []


@pytest.mark.parametrize("then", ["changed", "deleted"])
def test_text_that_was_saved_as_its_window_closed_is_not_brought_up_again(ctx, server, then):
    nid = _note(server)
    page, ta = _opened(ctx, server, nid)
    ta.fill("first idea")
    _closed(ctx, page)
    assert _call(server.base, "GET", f"/api/notes/{nid}")[1]["body"].strip() == "first idea"
    if then == "changed":
        _call(server.base, "PUT", f"/api/notes/{nid}", {"body": "first idea, much improved"})
    else:
        _call(server.base, "DELETE", f"/api/notes/{nid}")
    server.crash()
    server.start()  # the next day
    _asks_nothing(ctx, server)


def test_text_of_a_note_that_is_gone_can_be_given_up(ctx, server):
    nid = _note(server)
    page, ta = _opened(ctx, server, nid)
    _unsaved(page, server, ta, "a page of work")
    page.close()
    server.start()
    _call(server.base, "DELETE", f"/api/notes/{nid}")
    page = _page(ctx, server)
    told = page.locator(".toast", has_text="had not been saved: “a page of work”")
    told.get_by_role("button", name="Discard").click()
    expect(told).to_have_count(0)
    page.close()
    _asks_nothing(ctx, server)


def test_text_a_closed_window_left_outlives_what_another_window_types(ctx, server):
    nid = _note(server)
    a, ta = _opened(ctx, server, nid)
    b, tb = _opened(ctx, server, nid)
    _unsaved(a, server, ta, "an hour in the first window")
    a.close()
    tb.fill("a word in the second")
    expect(b.locator("#save-indicator")).to_have_text("Not saved")
    b.close()
    server.start()
    page = _page(ctx, server)
    ask = page.get_by_role("dialog", name="This note was changed somewhere else")  # the one, and then the other
    expect(ask).to_contain_text("an hour in the first window")
    expect(ask).to_contain_text("a word in the second")
    ask.get_by_role("button", name="Keep mine").click()
    _wait_body(page, server, nid, "a word in the second")
    page.wait_for_function("!Object.keys(localStorage).some((k) => /draft/.test(k))")
    assert any("an hour in the first" in v["preview"] for v in _call(server.base, "GET", f"/api/notes/{nid}/versions")[1]["versions"])


def test_a_window_does_not_bring_up_what_another_one_is_still_typing(ctx, server):
    nid = _note(server)
    a, ta = _opened(ctx, server, nid)
    ta.press("Control+End")
    b = ctx.new_page()
    b.goto(server.base + "/", wait_until="commit")
    for _ in range(40):
        ta.press_sequentially("x")
        b.wait_for_timeout(60)
    _wait_body(a, server, nid, "old" + "x" * 40)
    expect(a.locator(".ns-card")).to_have_count(0)
    assert b.evaluate(NOTE) is None
    expect(b.locator(".toast", has_text="had not been saved")).to_have_count(0)


def test_nothing_is_saved_into_another_library_opened_under_a_window(ctx, server):
    nid = _note(server)
    page, ta = _opened(ctx, server, nid)
    _unaware(page)
    server.crash()
    server.start("other")
    ta.fill("a thought of the first library")
    expect(page.locator(".toast", has_text="another library open now").first).to_contain_text("Your text is kept in this browser")
    server.crash()
    server.start()  # its own again, with the window still open
    _wait_body(page, server, nid, "a thought of the first library")
    page.wait_for_function("!window.__rb.unsaved()")  # (the window has heard that it is saved, too)
    server.crash()
    server.start("other")
    ta.fill("another thought of it")
    _closed(ctx, page)
    assert _call(server.base, "GET", "/api/graph")[1]["nodes"] == []
    assert _call(server.base, "GET", "/api/status")[1]["told"] == []
    server.crash()
    server.start()
    _wait_body(_page(ctx, server), server, nid, "another thought of it")


def test_a_comment_on_a_highlight_that_was_deleted_is_kept_with_its_quote(ctx, server):
    paper = _call(server.base, "POST", "/api/notes", {"type": "paper", "title": "A paper"})[1]["id"]
    for gone in ("fragment", "paper"):
        nid = _call(server.base, "POST", "/api/notes", {"type": "fragment", "title": "Marked", "parent": paper, "quote": "the marked words", "locator": "p. 3"})[1]["id"]
        page = _page(ctx, server)
        page.on("dialog", lambda d: d.accept())
        page.evaluate("(id) => window.__rb.openNote(id)", nid)
        page.wait_for_function(NOTE)
        _call(server.base, "DELETE", f"/api/notes/{nid if gone == 'fragment' else paper}")
        page.evaluate("window.__rb.queueSave({ body: 'my comment on it' })")
        _closed(ctx, page)
        new = [n["id"] for n in _call(server.base, "GET", "/api/graph")[1]["nodes"] if n["title"] == "Marked"]
        n = _call(server.base, "GET", f"/api/notes/{new[0]}")[1]
        assert (n["type"], n["quote"], n["locator"], n["body"].strip()) == ("fragment", "the marked words", "p. 3", "my comment on it") \
            if gone == "fragment" else (n["type"], n["body"].strip()) == ("note", "> the marked words\n\nmy comment on it"), n


def test_choosing_to_stay_is_not_told_as_a_window_that_was_closed(ctx, server):
    nid = _note(server)
    page = _page(ctx, server)
    page.evaluate("(id) => window.__rb.openNote(id)", nid)
    ta = _body(page)
    _call(server.base, "PUT", f"/api/notes/{nid}", {"body": "theirs"})
    ta.fill("mine")
    page.locator("#ns-later").click()
    page.on("dialog", lambda d: d.dismiss())
    page.close(run_before_unload=True)
    page.wait_for_timeout(1000)
    page.evaluate("window.__rb.loadStatus()")
    told = page.locator(".toast", has_text="was changed somewhere else")
    expect(told).to_contain_text("A copy of that text is under Versions")
    assert "closed" not in told.inner_text()
