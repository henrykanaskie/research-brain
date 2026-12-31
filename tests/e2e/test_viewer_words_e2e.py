"""What a person types beside a PDF (static/viewer.html), and what is kept in the browser with the library it is of
(static/drafts.js): a note on a highlight is never lost with its window, and nothing of one library is shown or saved in another.

Run:  python -m pytest -q tests/e2e/test_viewer_words_e2e.py
"""
from __future__ import annotations

import json

import pytest

pytest.importorskip("playwright.sync_api")
from playwright.sync_api import expect  # noqa: E402

from test_data_safety_e2e import _call, _page  # noqa: E402
from test_note_draft_e2e import _unaware, pytestmark, server  # noqa: E402,F401  (the fixture: research brain at one address, which can stop)

NOTE = "twenty words of thought about this line"


def _paper(server):
    return _call(server.base, "POST", "/api/notes", {"type": "paper", "title": "Sheath", "body": "x"})[1]["id"]


def _highlight(server, pid, quote="Ions enter the sheath"):
    return _call(server.base, "POST", "/api/notes", {"type": "fragment", "parent": pid, "quote": quote, "page": 1, "locator": "p. 1"})[1]["id"]


def _body(server, nid):
    return _call(server.base, "GET", f"/api/notes/{nid}")[1]["body"]


def _viewer(ctx, server, pid):
    page = ctx.new_page()
    page.asked = []
    page.on("dialog", lambda d: (page.asked.append(d.type), d.accept()))
    page.goto(f"{server.base}/viewer/{pid}")
    page.wait_for_function("window.RBDrafts.lib")
    return page


def _type(page, fid, text=NOTE):
    page.locator(f'.frag[data-id="{fid}"]').get_by_role("button", name="Add note").click()
    page.keyboard.type(text)


def _close(page):
    page.close(run_before_unload=True)
    next(p for p in page.context.pages if p is not page).wait_for_timeout(700)


def _new_highlight(page, text):
    """The box a selection on a page opens (without a PDF there is no page to select on)."""
    page.evaluate("""() => {
      const d = document.createElement('div'); d.className = 'page'; d.dataset.page = '1'; d.textContent = 'Ions enter the sheath';
      document.querySelector('#pages').append(d); document.querySelector('#status').remove();
      const r = document.createRange(); r.selectNodeContents(d); getSelection().removeAllRanges(); getSelection().addRange(r);
    }""")
    page.keyboard.press("n")
    page.locator("#pBody").fill(text)


@pytest.mark.parametrize("how", ["reload", "close"])
def test_a_note_on_a_highlight_is_back_when_its_window_was_closed(ctx, server, how):
    pid = _paper(server)
    fid, other = _highlight(server, pid), _highlight(server, pid, "Bohm speed")
    first = ctx.new_page()
    page = _viewer(ctx, server, pid)
    _type(page, fid)
    _type(page, other, "the other thought")
    if how == "reload":
        page.reload()
    else:
        _close(page)
    assert page.asked == ["beforeunload"]
    page = page if how == "reload" else _viewer(ctx, server, pid)
    box = page.locator(f'.frag[data-id="{fid}"] textarea')
    expect(box).to_have_value(NOTE)
    expect(page.locator(f'.frag[data-id="{other}"] textarea')).to_have_value("the other thought")
    expect(page.locator("#toast")).to_contain_text("had not been saved")
    box.focus()
    page.keyboard.press("Control+Enter")
    expect(page.locator(f'.frag[data-id="{fid}"] .b')).to_have_text(NOTE)
    expect(page.locator(f'.frag[data-id="{other}"] textarea')).to_have_value("the other thought")
    page.locator(f'.frag[data-id="{other}"]').get_by_role("button", name="Cancel").click()
    assert _body(server, fid) == NOTE and _body(server, other) == ""
    page.asked.clear()
    page.reload()
    page.wait_for_function("window.RBDrafts.lib")
    page.wait_for_timeout(600)
    assert page.asked == [] and page.locator("#fragItems textarea").count() == 0
    assert first.context.pages


def test_a_note_on_a_highlight_when_research_brain_is_not_there(ctx, server):
    pid = _paper(server)
    fid = _highlight(server, pid)
    page = _viewer(ctx, server, pid)
    _type(page, fid)
    server.crash()
    page.get_by_role("button", name="Save").first.click()
    expect(page.locator("#toast")).to_contain_text("Your text is kept in this browser. Open research brain again, then press Save.")
    server.start()
    page.locator(f'.frag[data-id="{fid}"]').get_by_role("button", name="Save").click()
    expect(page.locator(f'.frag[data-id="{fid}"] .b')).to_have_text(NOTE)
    assert _body(server, fid) == NOTE


def test_one_escape_does_not_throw_a_typed_note_away(ctx, server):
    pid = _paper(server)
    fid = _highlight(server, pid)
    page = _viewer(ctx, server, pid)
    _type(page, fid)
    page.keyboard.press("Escape")
    expect(page.locator("#toast")).to_contain_text("Press Esc again")
    expect(page.locator("#fragItems textarea")).to_have_value(NOTE)
    page.keyboard.press("Escape")
    expect(page.locator("#fragItems textarea")).to_have_count(0)
    _new_highlight(page, "about the sheath")
    page.wait_for_timeout(2100)
    page.keyboard.press("Escape")
    expect(page.locator("#pBody")).to_have_value("about the sheath")
    page.keyboard.press("Escape")
    expect(page.locator("#pop")).to_be_hidden()
    assert page.evaluate("RBDrafts.all()") == []


def test_a_new_highlight_with_a_note_is_back_when_its_window_was_closed(ctx, server):
    pid = _paper(server)
    page = _viewer(ctx, server, pid)
    _new_highlight(page, NOTE)
    page.reload()
    assert page.asked == ["beforeunload"]
    expect(page.locator("#pBody")).to_have_value(NOTE)
    expect(page.locator("#pQuote")).to_have_value("Ions enter the sheath")
    page.locator("#pSave").click()
    expect(page.locator(".frag .b")).to_have_text(NOTE)
    made = _call(server.base, "GET", f"/api/notes/{pid}")[1]["fragments"]
    assert [(f["quote"], f["body"], f["page"]) for f in made] == [("Ions enter the sheath", NOTE, 1)]
    page.reload()
    page.wait_for_timeout(600)
    assert page.asked == ["beforeunload"]
    expect(page.locator("#pop")).to_be_hidden()


def test_a_note_on_a_highlight_deleted_meanwhile_is_there_to_copy(ctx, server):
    pid = _paper(server)
    fid = _highlight(server, pid)
    page = _viewer(ctx, server, pid)
    _type(page, fid)
    ctx.new_page()
    _close(page)
    _call(server.base, "DELETE", f"/api/fragments/{fid}")
    page = _viewer(ctx, server, pid)
    box = page.locator("#fragItems .edit")
    expect(box).to_contain_text("This highlight was deleted: “Ions enter the sheath”")
    expect(box.locator("textarea")).to_have_value(NOTE)
    box.get_by_role("button", name="Save").click()
    expect(page.locator("#toast")).to_contain_text("Copy it if you need it")
    box.get_by_role("button", name="Cancel").click()
    expect(box).to_have_count(0)


def test_the_app_says_that_a_note_beside_a_pdf_was_not_saved(ctx, server):
    pid = _paper(server)
    fid = _highlight(server, pid)
    page = _viewer(ctx, server, pid)
    ctx.new_page()
    _type(page, fid)
    _close(page)
    app = _page(ctx, server)
    said = app.locator(".toast", has_text="What you typed on a highlight in “Sheath” has not been saved")
    with ctx.expect_page() as opened:
        said.get_by_role("button", name="Open the PDF").click()
    expect(opened.value.locator("#fragItems textarea")).to_have_value(NOTE)


def test_a_note_on_a_highlight_is_not_saved_into_another_library(ctx, server):
    pid = _paper(server)
    fid = _highlight(server, pid)
    page = _viewer(ctx, server, pid)
    _type(page, fid)
    server.crash()
    server.start("other")
    assert (_paper(server), _highlight(server, pid)) == (pid, fid)
    page.locator("#fragItems").get_by_role("button", name="Save").click()
    expect(page.locator("#toast")).to_contain_text("another library open now")
    assert _body(server, fid) == ""
    other = _viewer(ctx, server, pid)
    other.wait_for_timeout(600)
    expect(other.locator("#fragItems textarea")).to_have_count(0)


# ---------------------------------------------------------------- two libraries with the same paper
SECRET = "My doubt about the sheath paper"


def _paper_chat(ctx, server, pid):
    page = _page(ctx, server)
    page.evaluate("async (id) => { await window.__rb.openNote(id); window.__rb.chatAboutPaper(id); }", pid)
    page.wait_for_function("id => (window.__rb.S.chatPaper || {}).id === id", arg=pid)
    return page


def _ask(page, q):
    page.locator("#chat-input").fill(q)
    page.keyboard.press("Enter")
    page.wait_for_function("q => !window.__rb.S.chatBusy && window.__rb.S.chat.some((m) => m.content === q)", arg=q)
    page.wait_for_timeout(500)


def _ask_tab(ctx, server, pid):
    page = _viewer(ctx, server, pid)
    page.locator("#tabAsk").click()
    page.wait_for_timeout(700)
    return page


def test_a_paper_s_conversation_stays_in_its_library(ctx, server):
    pid = _paper(server)
    page = _paper_chat(ctx, server, pid)
    _ask(page, SECRET)
    page.close()
    page = _ask_tab(ctx, server, pid)
    expect(page.locator("#askLog")).to_contain_text(SECRET)
    page.locator("#askInput").fill("a half typed question")
    page.close()
    server.crash()
    server.start("other")
    assert _paper(server) == pid
    page = _ask_tab(ctx, server, pid)
    expect(page.locator("#askInput")).to_have_value("")
    expect(page.locator("#askLog")).not_to_contain_text(SECRET)
    app = _paper_chat(ctx, server, pid)
    with app.expect_request("**/api/chat/stream") as sent:
        _ask(app, "What is it about?")
    assert SECRET not in sent.value.post_data
    assert not [f for f in (server.folder / "other").rglob("*") if f.is_file() and SECRET.encode() in f.read_bytes()]
    server.crash()
    server.start()
    page = _ask_tab(ctx, server, pid)
    expect(page.locator("#askInput")).to_have_value("a half typed question")
    expect(page.locator("#askLog")).to_contain_text(SECRET)
    expect(page.locator("#askLog")).not_to_contain_text("What is it about?")


def _from_before(ctx, server, pid):
    """What an earlier version left: a question asked in the app (saved with its library), one asked beside the PDF, one half typed."""
    kept = [{"role": "user", "content": "In the app"}, {"role": "assistant", "content": "Yes."}]
    _call(server.base, "PUT", f"/api/chats/paper-{pid}", {"messages": kept})
    page = ctx.new_page()
    page.goto(server.base)
    page.evaluate("([id, chat]) => { localStorage.setItem('rb.paperChat.' + id, chat); localStorage.setItem('rb.draft.ask.' + id, 'half typed'); }",
                  [pid, json.dumps([*kept, {"role": "user", "content": SECRET}, {"role": "assistant", "content": "It may be."}])])
    page.close()


@pytest.mark.parametrize("where", ["viewer", "app"])
def test_what_an_earlier_version_kept_of_a_paper_goes_where_you_say(ctx, server, where):
    pid = _paper(server)
    _from_before(ctx, server, pid)
    server.crash()
    server.start("other")
    _paper(server)
    page = _ask_tab(ctx, server, pid)
    said = page.locator("#askBefore")
    expect(said).to_contain_text("without saying of which library")
    expect(page.locator("#askLog")).not_to_contain_text(SECRET)
    said.get_by_role("button", name="Of another library").click()
    expect(said).to_be_hidden()
    page.reload()
    page.wait_for_timeout(700)
    expect(said).to_be_hidden()
    assert not [f for f in (server.folder / "other").rglob("*") if f.is_file() and SECRET.encode() in f.read_bytes()]
    server.crash()
    server.start()
    if where == "app":
        app = _paper_chat(ctx, server, pid)
        app.locator(".toast", has_text="An earlier version kept").get_by_role("button", name="Add to this library").click()
        expect(app.locator("#chat-log .msg.user")).to_have_count(2)
        app.wait_for_timeout(500)
        assert [m["content"] for m in _call(server.base, "GET", f"/api/chats/paper-{pid}")[1]["messages"]] == ["In the app", "Yes.", SECRET, "It may be."]
    page = _ask_tab(ctx, server, pid)
    expect(page.locator("#askLog")).to_contain_text("In the app")
    if where == "viewer":
        said = page.locator("#askBefore")
        said.get_by_role("button", name="Add to this library").click()
        expect(said).to_be_hidden()
    expect(page.locator("#askLog .am.you")).to_have_count(2)
    expect(page.locator("#askInput")).to_have_value("half typed")
    page.reload()
    page.wait_for_timeout(700)
    expect(page.locator("#askBefore")).to_be_hidden()
    expect(page.locator("#askLog .am.you")).to_have_count(2)


def test_a_conversation_the_library_has_already_is_not_asked_about(ctx, server):
    pid = _paper(server)
    app = _paper_chat(ctx, server, pid)
    _ask(app, "In the app")
    app.evaluate("id => { const k = RBDrafts.at('paperChat.' + id); localStorage.setItem('rb.paperChat.' + id, localStorage.getItem(k)); localStorage.removeItem(k); }", pid)
    app.close()
    page = _ask_tab(ctx, server, pid)
    expect(page.locator("#askLog .am.you")).to_have_count(1)
    expect(page.locator("#askBefore")).to_be_hidden()
    page.locator("#askNew").click()  # New: the library's copy does not come back here
    page.reload()
    page.wait_for_timeout(700)
    expect(page.locator("#askBefore")).to_be_hidden()
    expect(page.locator("#askLog .am.you")).to_have_count(0)


def test_saved_views_and_what_is_attached_stay_in_their_library(ctx, server):
    pid = _paper(server)
    page = _page(ctx, server)
    page.locator(".gv-btn").click()
    page.get_by_label("View name").fill("my doubts")
    page.get_by_label("View name").press("Enter")
    page.evaluate("id => { localStorage.setItem(RBDrafts.at('generalAttach'), JSON.stringify([{ kind: 'paper', key: id, title: 'Sheath' }])); }", pid)
    page.wait_for_function("async () => JSON.stringify(await (await fetch('/api/ui-state')).json()).includes('my doubts')")
    page.close()
    server.crash()
    server.start("other")
    page = _page(ctx, server)
    page.locator(".gv-btn").click()
    expect(page.get_by_label("View name")).to_be_visible()
    page.wait_for_timeout(3500)  # (sent to the library every 3 seconds)
    expect(page.locator(".gv-view")).to_have_count(0)
    assert page.evaluate("window.__rb.S.chatAttach") == []
    assert "my doubts" not in json.dumps(_call(server.base, "GET", "/api/ui-state")[1])
    page.close()
    server.crash()
    server.start()
    page = _page(ctx, server)
    page.locator(".gv-btn").click()
    expect(page.locator(".gv-view")).to_contain_text("my doubts")
    assert [a["title"] for a in page.evaluate("window.__rb.S.chatAttach")] == ["Sheath"]


def test_saved_views_that_come_after_the_filter_was_opened_are_shown_and_kept(ctx, server):
    page = _page(ctx, server)
    page.locator(".gv-btn").click()
    page.get_by_label("View name").fill("my doubts")
    page.get_by_label("View name").press("Enter")
    page.wait_for_function("async () => JSON.stringify(await (await fetch('/api/ui-state')).json()).includes('my doubts')")
    held = []
    ctx.route("**/api/ui-state", lambda r: held.append(r))
    page = _page(ctx, server)
    page.locator(".gv-btn").click()
    page.get_by_label("View name").fill("early")
    page.get_by_label("View name").press("Enter")
    page.get_by_label("View name").fill("half a na")
    ctx.unroute("**/api/ui-state")
    for r in held:
        r.continue_()
    expect(page.locator(".gv-view")).to_have_count(2)
    expect(page.get_by_label("View name")).to_have_value("half a na")
    assert page.evaluate("JSON.parse(localStorage.getItem(RBDrafts.at('graphViews'))).map((v) => v.name)") == ["early", "my doubts"]


# ---------------------------------------------------------------- windows left open while the library changes
def test_a_window_left_open_does_not_save_its_conversation_into_another_library(ctx, server):
    page = _page(ctx, server)
    page.locator("#btn-chat").click()
    _ask(page, "asked in the first library")
    _unaware(page)
    server.crash()
    server.start("other")
    _ask(page, "asked with another one open")
    expect(page.locator(".toast", has_text="another library open now").first).to_contain_text("Open the library it belongs to")
    assert _call(server.base, "GET", "/api/chats")[1] == []
    server.crash()
    server.start()
    page.evaluate("window.__rb.loadStatus()")
    page.wait_for_function("async () => (await (await fetch('/api/chats/library')).json()).messages.some((m) => m.content === 'asked with another one open')")


def test_the_cover_over_a_window_goes_when_research_brain_is_there_again(ctx, server):
    page = _page(ctx, server)
    page.wait_for_function("window.RBEvents.live && window.RBDrafts.lib")  # (it knows whose window it is)
    server.crash()
    page.evaluate("window.__rbStopped()")
    cover = page.locator("#rb-stopped")
    expect(cover).to_contain_text("research brain has stopped")
    server.start("other")
    expect(cover).to_contain_text("another library open now")
    server.crash()
    server.start()
    expect(cover).to_have_count(0, timeout=10000)
    page.wait_for_function("window.RBEvents.live")
    server.crash()
    page.evaluate("window.__rbStopped()")
    server.start("other")
    page.get_by_role("button", name="Show the library that is open").click()
    page.wait_for_function("window.RBDrafts && window.RBDrafts.lib.endsWith('other')")


def test_a_note_on_evidence_is_saved_once_research_brain_is_there_again(ctx, server):
    text = "The plume divergence of a krypton thruster grows with discharge voltage and background pressure."
    _call(server.base, "POST", "/api/notes", {"type": "note", "title": "Plume divergence", "body": text})
    qid = _call(server.base, "POST", "/api/notes", {"type": "question", "title": "What makes the plume of a krypton thruster diverge?", "body": text})[1]["id"]
    _call(server.base, "POST", f"/api/questions/{qid}/rescan")
    page = _page(ctx, server)
    page.evaluate("id => window.__rb.openNote(id)", qid)
    expect(page.locator(".oq-note").first).to_be_visible()
    _unaware(page)

    def saved():
        return _call(server.base, "GET", f"/api/questions/{qid}/evidence")[1]["items"][0]["user_note"]
    for library, words in (("other", "with another library open"), ("vault", "after an outage")):
        server.crash()
        if library == "other":
            server.start("other")
        page.locator(".oq-note").first.fill(words)
        expect(page.locator(".toast", has_text="Could not save your note").last).to_be_visible()
        if library == "other":
            server.crash()
        server.start()
        page.evaluate("window.__rb.loadStatus()")
        page.wait_for_function("() => !RBDrafts.all().length")
        assert saved() == words


def test_a_window_that_missed_the_stop_says_that_another_library_is_open(ctx, server):
    """A second window sometimes heard nothing of the change, and looked as if its library were still the open one."""
    page = _page(ctx, server)
    page.wait_for_function("window.RBDrafts.lib && window.__rb.S.loaded")  # (it knows whose window it is)
    own = page.evaluate("window.RBDrafts.lib")
    page.evaluate("window.RBEvents.close()")  # hears nothing
    server.crash()
    server.start("other")
    page.evaluate("window.__rb.loadStatus()")  # (every 30 seconds, and when the window is looked at again)
    cover = page.locator("#rb-stopped")
    assert page.evaluate("window.RBDrafts.lib") == own != page.evaluate("window.__rb.S.status.vault")
    expect(cover).to_contain_text("another library open now", timeout=1500)
    expect(cover).not_to_contain_text("has stopped")
    page.evaluate("window.__rb.loadStatus()")
    expect(cover).to_have_count(1)
    server.crash()
    server.start()
    expect(cover).to_have_count(0, timeout=10000)


def test_a_paper_window_of_another_library_sends_nothing_of_its_conversation(ctx, server):
    """Left open while another library with the same paper was opened: its conversation went to the AI with the next question."""
    pid = _paper(server)
    page = _ask_tab(ctx, server, pid)
    page.locator("#askInput").fill("My own idea about the sheath is quokka")
    with page.expect_response("**/api/chat/stream") as first:
        page.locator("#askSend").click()
    assert first.value.status == 200
    page.locator("#askInput").fill("And what follows from it?")
    expect(page.locator("#askSend")).to_be_enabled()
    page.wait_for_timeout(500)
    server.crash()
    server.start("other")
    assert _paper(server) == pid
    with page.expect_response("**/api/chat/stream") as second:
        page.locator("#askSend").click()
    assert second.value.status == 409
    expect(page.locator("#askPane")).to_contain_text("another library open now")
    expect(page.locator("#askInput")).to_be_disabled()
    server.crash()
    server.start()
    page.evaluate("window.dispatchEvent(new Event('focus'))")
    expect(page.locator("#askInput")).to_be_enabled()


def test_a_line_kept_about_you_beside_a_pdf_is_said(ctx, server):
    """The app's own chat says "Remembered" when an answer adds a line to Memory; the chat beside a PDF kept quiet."""
    page = _ask_tab(ctx, server, _paper(server))
    done = {"answer": "Noted.", "sources": [], "remembered": ["I work on Hall thrusters."]}
    page.route("**/api/chat/stream", lambda r: r.fulfill(status=200, content_type="text/event-stream", body=f"event: done\ndata: {json.dumps(done)}\n\n"))
    page.locator("#askInput").fill("A question")
    page.locator("#askSend").click()
    expect(page.get_by_text("Remembered in Memory › About you: I work on Hall thrusters.")).to_be_visible()
