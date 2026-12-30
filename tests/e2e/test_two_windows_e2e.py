"""Two windows on the same thing, and files that change under the app (a sync program, another editor): nothing you
wrote is overwritten without your being told, and it is still there to take back.

Run:  python -m pytest -q tests/e2e/test_two_windows_e2e.py
"""
from __future__ import annotations

import pytest

pytest.importorskip("playwright.sync_api")
from playwright.sync_api import expect  # noqa: E402

from test_data_safety_e2e import _body, _call, _page, _wait_body  # noqa: E402


def _note(server, title, body="", **kw):
    return _call(server["base"], "POST", "/api/notes", {"type": "note", "title": title, "body": body, **kw})[1]["id"]


def _file(server, title):
    return next((server["vault"]).rglob(f"{title}.md"))


def _open(page, nid):
    page.evaluate("id => window.__rb.openNote(id)", nid)


def test_a_copy_made_by_a_sync_program_is_said_once(ctx, server):
    _note(server, "Synced plan", "written here")
    own = _file(server, "Synced plan")
    own.with_name("Synced plan 2.md").write_text(own.read_text(encoding="utf-8").replace("here", "elsewhere"), encoding="utf-8")
    page = _page(ctx, server)
    page.evaluate("fetch('/api/graph').then(() => window.__rb.loadStatus())")  # as it asks by itself every 30 seconds
    told = page.locator(".toast", has_text="is a second copy of the note in “Synced plan.md”")
    expect(told).to_contain_text("“Synced plan 2.md”")
    page.close()
    page = _page(ctx, server)  # the app opened again
    page.evaluate("window.__rb.loadStatus()")
    expect(page.locator(".toast", has_text="is a second copy")).to_have_count(0)
    assert not page.errors, page.errors


def test_closing_a_window_with_unsaved_text_keeps_what_another_window_saved(ctx, server):
    """The text a closing window sends was saved over whatever was there. It is kept under Versions, and said."""
    nid = _note(server, "Two windows", "as first written")
    a, b = _page(ctx, server), _page(ctx, server)
    for p in (a, b):
        _open(p, nid)
        expect(_body(p)).to_have_value("as first written")
    _body(a).fill("a long paragraph written in the first window")
    _wait_body(a, server, nid, "a long paragraph written in the first window")
    b.on("dialog", lambda d: d.accept())
    b.route("**/api/notes/" + nid, lambda r: r.abort() if r.request.method == "PUT" and "leaving" not in (r.request.post_data or "") and r.request.post_data_json.get("base_revs") else r.continue_())
    b.evaluate("""() => { const t = document.querySelector('#panel textarea.body-field'); t.value = 'an old window typing';
                          t.dispatchEvent(new Event('input', { bubbles: true })); }""")
    b.close(run_before_unload=True)
    a.wait_for_timeout(1500)
    assert _call(server["base"], "GET", f"/api/notes/{nid}")[1]["body"].rstrip() == "a long paragraph written in the first window"
    vs = _call(server["base"], "GET", f"/api/notes/{nid}/versions")[1]["versions"]
    assert any(v["preview"] == "an old window typing" and v["why"] == "Your text, not saved" for v in vs), vs
    a.evaluate("window.__rb.loadStatus()")
    expect(a.locator(".toast", has_text="“Two windows” was changed somewhere else")).to_contain_text("under Versions")
    assert not a.errors, a.errors


def test_closing_a_window_with_a_long_text_put_off_keeps_it(ctx, server):
    """"Decide later" on a text of more than 64 KB, and the window closed: it was nowhere any more."""
    nid = _note(server, "Two long windows", "as first written")
    a, b = _page(ctx, server), _page(ctx, server)
    for p in (a, b):
        _open(p, nid)
    _body(a).fill("from the first window")
    _wait_body(a, server, nid, "from the first window")
    _body(b).fill("A long text. " * 6000)
    b.locator("#ns-later").click()
    b.on("dialog", lambda d: d.accept())
    b.close(run_before_unload=True)
    a.wait_for_timeout(1500)
    v = _call(server["base"], "GET", f"/api/notes/{nid}/versions")[1]["versions"][0]
    assert v["why"] == "Your text, not saved" and v["words"] == 18000
    assert not a.errors, a.errors


def test_closing_a_window_before_it_knows_that_the_file_is_gone_keeps_the_rest_of_the_note_too(ctx, server):
    """The new note had the text, and none of the tags, authors and summary."""
    nid = _note(server, "Moved unseen", "v0", tags=["kept"], summary="In short.", private=True)
    a, b = _page(ctx, server), _page(ctx, server)
    _open(b, nid)
    _body(b)
    _file(server, "Moved unseen").unlink()
    b.route("**/api/notes/" + nid, lambda r: r.abort() if "leaving" not in (r.request.post_data or "") else r.continue_())
    _body(b).fill("typed, and closed at once")
    b.on("dialog", lambda d: d.accept())
    b.close(run_before_unload=True)
    a.evaluate("window.__rb.loadStatus()")
    a.wait_for_timeout(1500)
    n = next(n for n in _call(server["base"], "GET", "/api/graph")[1]["nodes"] if n["title"] == "Moved unseen")
    n = _call(server["base"], "GET", f"/api/notes/{n['id']}")[1]
    assert (n["body"].strip(), n["tags"], n["summary"]) == ("typed, and closed at once", ["kept"], "In short.")


def test_closing_a_window_on_a_note_whose_file_is_gone_keeps_the_text_as_a_new_note(ctx, server):
    nid = _note(server, "Moved away", "v0", tags=["kept"], private=True)
    a, b = _page(ctx, server), _page(ctx, server)
    _open(b, nid)
    _body(b)
    _file(server, "Moved away").unlink()
    _body(b).fill("an hour of work")
    expect(b.locator(".toast", has_text="is not in the library any more")).to_be_visible()
    b.on("dialog", lambda d: d.accept())
    b.close(run_before_unload=True)
    a.wait_for_timeout(1500)
    a.evaluate("window.__rb.loadStatus()")
    expect(a.locator(".toast", has_text="it is a new note now")).to_contain_text("“Moved away”")
    ids = [n["id"] for n in _call(server["base"], "GET", "/api/graph")[1]["nodes"] if n["title"] == "Moved away"]
    assert len(ids) == 1
    n = _call(server["base"], "GET", f"/api/notes/{ids[0]}")[1]
    assert (n["body"].strip(), n["tags"], n["private"]) == ("an hour of work", ["kept"], True)


def test_leaving_a_note_changed_somewhere_else_asks_one_thing(ctx, server):
    """Two questions lay on top of each other, and the lower one offered to throw away what the upper one had just saved."""
    nid, other = _note(server, "Asked once", "v0"), _note(server, "The other one", "o")
    b = _page(ctx, server)
    ask, box = b.get_by_role("dialog", name="This note was changed somewhere else"), b.locator("#modal")

    def clash(text):
        _open(b, nid)
        _body(b)
        _call(server["base"], "PUT", f"/api/notes/{nid}", {"body": f"elsewhere, before {text}"})
        _body(b).fill(text)

    def on(title):
        expect(b.locator("#panel .title-input")).to_have_value(title)
    clash("one")
    b.evaluate("id => { window.__rb.openNote(id); }", other)
    expect(ask).to_be_visible()
    b.wait_for_timeout(500)
    expect(box).to_be_hidden()
    ask.get_by_role("button", name="Decide later").click()
    expect(b.locator(".toast", has_text="“Asked once” stays open")).to_be_visible()
    on("Asked once")
    expect(_body(b)).to_have_value("one")
    stays = b.locator(".toast", has_text="“Asked once” stays open")
    stays.evaluate_all("ts => ts.forEach((t) => t.remove())")
    b.evaluate("() => { window.__rb.closePanel(); }")          # the panel does not close over it either
    ask.get_by_role("button", name="Decide later").click()
    expect(stays).to_be_visible()  # (until then it is still the closing that was asked about)
    expect(b.locator("#panel")).to_be_visible()
    b.evaluate("id => { window.__rb.openNote(id); }", other)
    ask.get_by_role("button", name="Keep mine").click()
    on("The other one")
    expect(box).to_be_hidden()
    assert _call(server["base"], "GET", f"/api/notes/{nid}")[1]["body"].strip() == "one"
    clash("two")
    b.evaluate("() => { window.__rb.closePanel(); }")
    ask.get_by_role("button", name="Take theirs").click()
    expect(b.locator("#panel")).to_be_hidden()
    assert _call(server["base"], "GET", f"/api/notes/{nid}")[1]["body"].strip() == "elsewhere, before two"
    assert not b.errors, b.errors


def _chat(page):
    page.evaluate("localStorage.setItem('rb.chatMode', JSON.stringify('quick'))")
    page.locator("#btn-chat").click()
    expect(page.locator("#chat")).to_be_visible()


def _ask(page, question):
    page.locator("#chat-input").fill(question)
    page.keyboard.press("Enter")
    expect(page.locator("#chat-log .msg.user", has_text=question)).to_be_visible()
    page.wait_for_function("!window.__rb.S.chatBusy")


def test_one_conversation_in_two_windows_keeps_what_both_asked(ctx, server):
    _note(server, "Hall thrusters", "Breathing mode.")  # chat needs something in the library to answer from
    a, b = _page(ctx, server), _page(ctx, server)
    _chat(a)
    _chat(b)
    _ask(a, "asked in the first window")
    _ask(b, "asked in the second window")
    expect(b.locator(".toast", has_text="went on in another window")).to_be_visible()
    expect(b.locator("#chat-log .msg.user")).to_have_count(2)
    _ask(a, "and one more")
    expect(a.locator("#chat-log .msg.user")).to_have_count(3)
    for _ in range(50):  # (the question is saved when it is sent, and once more with its answer)
        kept = _call(server["base"], "GET", "/api/chats/library")[1]["messages"]
        if kept[-1]["role"] == "assistant" and kept[-2]["content"] == "and one more":
            break
        a.wait_for_timeout(100)
    assert sorted(m["content"] for m in kept if m["role"] == "user") == ["and one more", "asked in the first window", "asked in the second window"]
    assert len(kept) == 6
    assert not a.errors + b.errors, a.errors + b.errors


def test_a_pin_in_each_of_two_windows(ctx, server):
    _note(server, "Hall thruster pins", "Breathing mode.")
    said = [{"role": r, "content": c} for r, c in (("user", "q1"), ("assistant", "the first answer"), ("user", "q2"), ("assistant", "the second answer"))]
    _call(server["base"], "PUT", "/api/chats/library", {"messages": said})
    a, b = _page(ctx, server), _page(ctx, server)
    for p in (a, b):
        _chat(p)
        expect(p.locator("#chat-log .msg.assistant")).to_have_count(2)
    for p, text in ((a, "the first answer"), (b, "the second answer")):
        p.locator("#chat-log .msg.assistant p", has_text=text).click(button="right")
        p.locator(".node-menu .menu-item", has_text="Pin this part").click()
        p.wait_for_timeout(600)
    pins = b.locator("#chat-pins .chat-pin")
    expect(pins).to_have_count(2)
    assert b.locator(".toast", has_text="went on in another window").count() == 0  # nothing was said there
    pins.first.get_by_role("button", name="Unpin").click()
    expect(pins).to_have_count(1)
    b.wait_for_timeout(600)
    assert ["pin" in m for m in _call(server["base"], "GET", "/api/chats/library")[1]["messages"]] == [False, False, False, True]
    assert not a.errors + b.errors, a.errors + b.errors


def test_a_conversation_that_cannot_be_saved_says_so_and_is_not_let_go(ctx, server):
    """A full disk: the window said nothing, and New chat emptied the conversation that Past chats could not take."""
    _note(server, "Hall thruster plumes", "Breathing mode.")
    _call(server["base"], "DELETE", "/api/chats/library")
    page = _page(ctx, server)
    page.route("**/api/chats/**", lambda r: r.fulfill(status=507, json={"detail": "The disk is full."}) if r.request.method == "PUT" else r.continue_())
    _chat(page)
    _ask(page, "a question that took an hour")
    expect(page.locator(".toast", has_text="This conversation could not be saved")).to_contain_text("The disk is full.")
    page.locator("#btn-chat-clear").click()
    expect(page.locator(".toast", has_text="could not be kept in Past chats")).to_be_visible()
    expect(page.locator("#chat-log .msg.user")).to_have_text(["a question that took an hour"], use_inner_text=True)
    assert not page.errors, page.errors


def test_a_highlight_s_note_in_two_windows(ctx, server):
    """The reader's list of highlights was drawn again for every change made in another window, and the note being typed
    in it was gone. Saving one over a note written elsewhere meanwhile said nothing."""
    base = server["base"]
    nid = _call(base, "POST", "/api/notes", {"type": "paper", "title": "Sheath paper"})[1]["id"]
    pytest.importorskip("reportlab")
    from io import BytesIO
    from reportlab.pdfgen import canvas
    buf = BytesIO()
    c = canvas.Canvas(buf)
    c.drawString(72, 700, "Ions enter the sheath at the Bohm speed.")
    c.save()
    r = ctx.request.post(f"{base}/api/notes/{nid}/pdf", multipart={"file": {"name": "a.pdf", "mimeType": "application/pdf", "buffer": buf.getvalue()}})
    assert r.ok, r.text()
    f1, f2 = (_call(base, "POST", "/api/notes", {"type": "fragment", "parent": nid, "quote": q, "page": 1, "locator": "p. 1"})[1]["id"]
              for q in ("Ions enter", "Bohm speed"))
    a = ctx.new_page()
    a.goto(f"{base}/viewer/{nid}")
    card = a.locator(f'#fragItems .frag[data-id="{f1}"]')
    card.get_by_role("button", name="Add note").click()
    a.keyboard.type("half a thou")
    _call(base, "PATCH", f"/api/fragments/{f2}", {"color": "green"})     # in another window: another highlight
    expect(a.locator(f'#fragItems .frag[data-id="{f2}"] .q.c-green')).to_be_visible()
    a.keyboard.type("ght")
    expect(card.locator("textarea")).to_have_value("half a thought")
    _call(base, "PATCH", f"/api/fragments/{f1}", {"body": "written in the other window"})   # and this very note
    a.wait_for_timeout(600)
    card.get_by_role("button", name="Save").click()
    expect(a.locator("#toast")).to_contain_text("under Versions")
    expect(card.locator(".b")).to_have_text("half a thought")
    assert _call(base, "GET", f"/api/notes/{f1}/versions")[1]["versions"][0]["preview"] == "written in the other window"
    app = _page(ctx, server)   # where the message says it is
    _open(app, f1)
    app.locator("#panel .ns-versions-btn").click()
    expect(app.locator(".ns-v").first).to_contain_text("written in the other window")
    app.locator(".ns-restore").first.click()
    expect(app.locator(".toast", has_text="Restored the version")).to_be_visible()
    assert _call(base, "GET", f"/api/notes/{f1}")[1]["body"].strip() == "written in the other window"


def test_a_region_s_description_in_two_windows(ctx, server):
    slug = _call(server["base"], "POST", "/api/topics", {"name": "Sheaths", "description": "as made"})[1]["slug"]
    page = _page(ctx, server)
    page.locator("#btn-topics").click()
    page.locator(".td-topic", has_text="Sheaths").click()
    desc = page.get_by_label("Region description")
    expect(desc).to_have_value("as made")
    _call(server["base"], "PATCH", f"/api/topics/{slug}", {"description": "from the other window"})
    desc.fill("typed here")
    desc.press("Enter")
    expect(page.locator(".toast", has_text="“from the other window”")).to_be_visible()
    expect(desc).to_have_value("typed here")
    assert _call(server["base"], "GET", f"/api/topics/{slug}")[1]["description"] == "from the other window"
    desc.focus()
    desc.press("Enter")
    page.wait_for_timeout(500)
    assert _call(server["base"], "GET", f"/api/topics/{slug}")[1]["description"] == "typed here"
    assert not page.errors, page.errors


def test_a_note_whose_file_is_away_for_a_moment_keeps_what_is_typed(ctx, server):
    """A sync program takes a file away and puts it back: what was typed meanwhile is still there, and is saved then."""
    nid = _note(server, "Away for a moment", "before")
    page = _page(ctx, server)
    _open(page, nid)
    expect(_body(page)).to_have_value("before")
    f = _file(server, "Away for a moment")
    away = server["vault"].parent / "away.md"
    f.replace(away)
    _body(page).fill("typed while it was away")
    expect(page.locator(".toast", has_text="Save failed")).to_be_visible()
    expect(_body(page)).to_have_value("typed while it was away")
    away.replace(f)
    _body(page).press("End")
    _body(page).type(".")
    _wait_body(page, server, nid, "typed while it was away.")
    assert [p.name for p in f.parent.glob("Away for a moment*")] == [f.name]


def test_a_summary_given_up_is_shown_under_versions(ctx, server):
    nid = _note(server, "Given up", "the text", summary="saved")
    _call(server["base"], "POST", f"/api/notes/{nid}/versions", {"fields": {"summary": "an hour of work"}})
    page = _page(ctx, server)
    _open(page, nid)
    page.locator("#panel .ns-versions-btn").click()
    row = page.locator(".ns-v", has_text="an hour of work")
    row.get_by_role("button", name="Show").click()
    expect(row.locator("pre")).to_contain_text("Summary: an hour of work")
    row.get_by_role("button", name="Restore").click()
    expect(page.locator(".toast", has_text="Restored the version")).to_be_visible()
    assert _call(server["base"], "GET", f"/api/notes/{nid}")[1]["summary"] == "an hour of work"
    assert not page.errors, page.errors


def test_what_is_typed_on_while_a_question_opens_by_itself_answers_nothing(ctx, server):
    nid = _note(server, "Typed on", "v0")
    page = _page(ctx, server)
    ask = page.get_by_role("dialog", name="This note was changed somewhere else")

    def clash():
        _open(page, nid)
        _body(page).press("Control+End")
        _call(server["base"], "PUT", f"/api/notes/{nid}", {"body": "an hour of work from the other computer"})
        page.keyboard.type(" my next thought")
        expect(ask).to_be_visible()
    clash()
    count = len(_call(server["base"], "GET", "/api/graph")[1]["nodes"])
    page.wait_for_timeout(200)
    page.keyboard.type("no plasma is hot, which means a lot\nand then")
    page.wait_for_timeout(600)
    expect(ask).to_be_visible()
    assert _call(server["base"], "GET", f"/api/notes/{nid}")[1]["body"].strip() == "an hour of work from the other computer"
    assert len(_call(server["base"], "GET", "/api/graph")[1]["nodes"]) == count
    page.keyboard.press("Escape")  # by the keyboard alone: Esc puts it off, with the text still there
    expect(ask).to_be_hidden()
    expect(_body(page)).to_have_value("v0 my next thought")
    page.wait_for_function("!window.__rb.S.staleAsk")  # (it is put away under Versions first)
    page.evaluate("() => { window.__rb.saveNow(); }")
    expect(ask).to_be_visible()
    mine = ask.get_by_role("button", name="Keep mine")
    for _ in range(8):
        page.keyboard.press("Tab")
        if mine.evaluate("b => b === document.activeElement"):
            break
    page.keyboard.press("Enter")
    _wait_body(page, server, nid, "v0 my next thought")
    assert not page.errors, page.errors


@pytest.mark.parametrize("opens, asked", [("window.__rbUsageGate.ask({used: 0.9, label: 'session', name: 'AI'}).then((v) => { window.__went = v; })", ".ug-card"),
                                          ("window.__rbBackup.ask()", ".ns-card")])
def test_the_other_questions_that_open_by_themselves_are_not_answered_by_typing_on(ctx, server, opens, asked):
    page = _page(ctx, server)
    page.evaluate(f"() => {{ {opens}; }}")
    expect(page.locator(asked)).to_be_visible()
    page.wait_for_timeout(200)
    page.keyboard.type("no and so\non")
    page.wait_for_timeout(300)
    expect(page.locator(asked)).to_be_visible()
    assert page.evaluate("window.__went") is None
    page.keyboard.press("Escape")
    expect(page.locator(asked)).to_be_hidden()
