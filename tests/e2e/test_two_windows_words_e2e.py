"""Two windows open on the same tags, details, line about you, idea card or line of your week, in both browser engines:
what one saved is never replaced by the other without a word. The server's side is tests/test_two_windows.py.

Run:  python -m pytest -q tests/e2e/test_two_windows_words_e2e.py
"""
from __future__ import annotations

import re

import pytest

pw_api = pytest.importorskip("playwright.sync_api")
from playwright.sync_api import expect  # noqa: E402

from test_data_safety_e2e import _body, _call, _page  # noqa: E402


@pytest.fixture(scope="module", params=["chromium", "webkit"])
def browser(request):
    with pw_api.sync_playwright() as pw:
        try:
            b = getattr(pw, request.param).launch()
        except Exception as e:  # noqa: BLE001
            pytest.skip(f"no {request.param} for Playwright: {str(e).splitlines()[0]}")
        yield b
        b.close()


def _two(ctx, server, nid=None):
    a, b = _page(ctx, server), _page(ctx, server)
    for p in (a, b) if nid else ():
        p.evaluate("id => window.__rb.openNote(id)", nid)
        expect(p.locator("#panel .tags-box")).to_be_visible()
    return a, b


def _saved(page):
    page.evaluate("window.__rb.flushSave()")


def _make(server, **kw):
    return _call(server["base"], "POST", "/api/notes", kw)[1]["id"]


def _get(server, path):
    return _call(server["base"], "GET", path)[1]


def test_tags_given_in_two_windows(ctx, server):
    nid = _make(server, type="note", title="Tagged twice", tags=["one", "two"])
    a, b = _two(ctx, server, nid)
    for p, tag in ((a, "from the first"), (b, "from the second")):
        p.locator("#panel .tags-box input").fill(tag)
        p.keyboard.press("Enter")
        _saved(p)
    assert _get(server, f"/api/notes/{nid}")["tags"] == ["one", "two", "from the first", "from the second"]
    expect(b.locator("#panel .tags-box .chip")).to_have_text(["one×", "two×", "from the first×", "from the second×"])
    b.keyboard.type("typed on")  # the box is still the one being typed in
    expect(b.locator("#panel .tags-box input")).to_have_value("typed on")
    b.locator("#panel .tags-box input").fill("")
    a.get_by_role("button", name="Remove tag one").click()
    _saved(a)
    assert _get(server, f"/api/notes/{nid}")["tags"] == ["two", "from the first", "from the second"]
    assert not a.errors and not b.errors


def test_the_venue_in_two_windows_is_asked_about(ctx, server):
    nid = _make(server, type="paper", title="Details twice", body="x")
    a, b = _two(ctx, server, nid)
    for p in (a, b):
        p.locator("#panel summary", has_text="Edit details").click()
    a.get_by_label("Venue").fill("Venue of the first")
    _saved(a)
    b.locator("#panel .tags-box input").fill("t")   # another field first: what it answers does not count as seen
    b.keyboard.press("Enter")
    _saved(b)
    b.get_by_label("Venue").fill("Venue of the second")
    _saved(b)
    box = b.get_by_role("dialog", name="This note was changed somewhere else")
    expect(box).to_contain_text("Venue of the first")
    expect(box).to_contain_text("Venue of the second")
    box.get_by_role("button", name="Take theirs").click()
    expect(b.locator(".toast", has_text="Your text is under Versions")).to_be_visible()
    assert _get(server, f"/api/notes/{nid}")["venue"] == "Venue of the first"
    b.locator("#panel .ns-versions-btn").click()
    expect(b.locator(".ns-v").first).to_contain_text("Venue of the second")
    assert not a.errors and not b.errors


def _conflict(b, box, text, save, there):
    """Window two's save is refused: its words stay in the box, what is there is shown, and Save again replaces it."""
    box.fill(text)
    save.click()
    line = b.locator(".changed-now")
    expect(line).to_contain_text(there)
    expect(box).to_have_value(text)
    save.click()
    expect(line).to_have_count(0)


def test_a_line_about_you_in_two_windows(ctx, server):
    x = _call(server["base"], "POST", "/api/memory/about", {"text": "I study one thing"})[1]
    a, b = _two(ctx, server)
    rows = []
    for p in (a, b):
        p.locator("#btn-chat").click()  # the Memory button is in the chat's own bar
        p.locator("#btn-memory").click()
        p.locator(".mm-ab", has_text="I study one thing").get_by_role("button", name="Edit").click()
        rows.append(p.locator(".mm-ab", has=p.locator("input")))
    rows[0].locator("input").fill("I study iodine Hall thrusters")
    rows[0].get_by_role("button", name="Save").click()
    expect(a.locator(".mm-ab", has_text="I study iodine Hall thrusters")).to_be_visible()
    _conflict(b, rows[1].locator("input"), "I study krypton", rows[1].get_by_role("button", name="Save"), "I study iodine Hall thrusters")
    expect(b.locator(".mm-ab", has_text="I study krypton")).to_be_visible()
    assert [i["text"] for i in _get(server, "/api/memory/about")["items"] if i["id"] == x["id"]] == ["I study krypton"]
    _call(server["base"], "DELETE", f"/api/memory/about/{x['id']}")
    assert not a.errors and not b.errors


def test_a_line_being_edited_stays_while_other_things_are_done(ctx, server):
    """Adding a line, a save in another window, or closing Memory drew the list again, and what was being typed was gone."""
    base = server["base"]
    _call(base, "PUT", "/api/weeks/settings", {"on": True})
    wk = _get(server, "/api/weeks")["current"]
    title = _engine(ctx, "first line")
    e = _call(base, "POST", f"/api/weeks/{wk}/entries", {"text": title})[1]["entry"]
    x = _call(base, "POST", "/api/memory/about", {"text": f"I study {title}"})[1]
    p = _page(ctx, server)
    p.evaluate("window.RB.commands.run('weeks.open')")
    p.locator(".wk-entry", has_text=title).hover()
    p.locator(".wk-entry", has_text=title).locator(".wk-edit").click()
    p.locator(".mm-ab", has_text=title).get_by_role("button", name="Edit").click()
    line, about = p.locator(".wk-entry textarea"), p.locator(".mm-ab input")
    line.fill("ten minutes of rewriting")
    about.fill("I study iodine now")
    p.locator(".wk-add-in").fill(f"another in {title}")
    p.locator(".wk-add-btn").click()
    expect(p.locator(".wk-entry", has_text=f"another in {title}")).to_be_visible()
    add = p.get_by_placeholder("Add something for it to remember")
    add.fill(f"I like short answers, {title}")
    add.press("Enter")
    expect(p.locator(".mm-ab", has_text="I like short answers")).to_be_visible()
    expect(line).to_have_value("ten minutes of rewriting")
    expect(about).to_have_value("I study iodine now")
    # changed elsewhere meanwhile: said, and the warning stays too
    _call(base, "PUT", f"/api/weeks/{wk}/entries/{e['id']}", {"text": "from the other window"})
    row = p.locator(".wk-entry", has=p.locator("textarea"))
    row.get_by_role("button", name="Save").click()
    expect(row.locator(".changed-now")).to_contain_text("from the other window")
    p.locator(".wk-add-in").fill(f"a third in {title}")
    p.locator(".wk-add-btn").click()
    expect(p.locator(".wk-entry", has_text=f"a third in {title}")).to_be_visible()
    expect(row.locator(".changed-now")).to_contain_text("from the other window")
    # Memory closed and opened again
    p.locator(".mm-head").get_by_role("button", name="Close").click()
    p.evaluate("window.RB.commands.run('weeks.open')")
    expect(line).to_have_value("ten minutes of rewriting")
    row.get_by_role("button", name="Save").click()
    expect(line).to_have_count(0)
    assert "ten minutes of rewriting" in [i["text"] for i in _get(server, f"/api/weeks/{wk}")["entries"]]
    # deleted elsewhere: told in plain words, and the text stays
    _call(base, "DELETE", f"/api/memory/about/{x['id']}")
    mine = p.locator(".mm-ab", has=p.locator("input"))
    mine.get_by_role("button", name="Save").click()
    expect(p.locator(".toast", has_text="deleted somewhere else")).to_be_visible()
    p.evaluate("window.__rbMemory.reload()")
    p.wait_for_timeout(500)
    expect(about).to_have_value("I study iodine now")
    mine.get_by_role("button", name="Cancel").click()
    expect(about).to_have_count(0)
    assert not p.errors


def test_an_idea_card_in_two_windows(ctx, server):
    pid = _make(server, type="paper", title="Cards twice", body="x")
    _call(server["base"], "POST", f"/api/papers/{pid}/cards", {"kind": "claim", "text": "as first written"})
    a, b = _two(ctx, server, pid)
    b.locator("[data-act=edit]").first.click()
    form = b.locator("form.ic-form")
    expect(form).to_be_visible()
    cid = _get(server, f"/api/papers/{pid}/cards")["cards"][0]["id"]
    _call(server["base"], "PATCH", f"/api/cards/{cid}", {"text": "what the first window wrote"})
    _conflict(b, form.locator("textarea").first, "what the second wrote", form.get_by_role("button", name="Save"), "what the first window wrote")
    assert _get(server, f"/api/papers/{pid}/cards")["cards"][0]["text"] == "what the second wrote"
    assert not b.errors


def test_the_note_on_a_piece_of_evidence_in_two_windows(ctx, server):
    text = "The breathing mode frequency of a Hall thruster depends on electron temperature and krypton density."
    _make(server, type="note", title=_engine(ctx, "Breathing mode"), body=text)
    qid = _make(server, type="question", title="What sets the breathing mode frequency of a Hall thruster?", body=text)
    _call(server["base"], "POST", f"/api/questions/{qid}/rescan")
    a, b = _page(ctx, server), _page(ctx, server)
    for p in (a, b):
        p.evaluate("id => window.__rb.openNote(id)", qid)
    note = [p.locator(".oq-note").first for p in (a, b)]
    eid = a.locator(".oq-ev").first.get_attribute("data-eid")

    def kept():
        return next(i["user_note"] for i in _get(server, f"/api/questions/{qid}/evidence")["items"] if i["id"] == eid)
    expect(note[1]).to_be_visible()
    note[0].press_sequentially("A careful sentence", delay=60)   # several saves of its own: nobody to ask about
    expect(a.locator(".changed-now")).to_have_count(0)
    a.wait_for_timeout(1200)
    note[1].fill("window two")
    line = b.locator(".changed-now")
    expect(line).to_contain_text("A careful sentence")
    note[1].press_sequentially(" goes on")
    b.wait_for_timeout(1000)
    expect(note[1]).to_have_value("window two goes on")
    assert kept() == "A careful sentence"
    line.get_by_role("button", name="Save mine").click()
    expect(line).to_have_count(0)
    b.wait_for_timeout(500)
    assert kept() == "window two goes on"
    note[0].fill("A sentence given up")
    a.locator(".changed-now").get_by_role("button", name="Keep that").click()
    expect(note[0]).to_have_value("window two goes on")
    a.wait_for_timeout(900)
    assert kept() == "window two goes on"
    assert not a.errors and not b.errors


def test_a_notice_is_told_each_time_it_happens_and_opens_the_note(ctx, server):
    title = _engine(ctx, "Told twice")
    nid = _make(server, type="note", title=title, body="v0")
    page = _page(ctx, server)
    page.wait_for_function("id => window.__rb.S.nodes.has(id)", arg=nid)
    toast = page.locator(".toast", has_text=f"“{title}” was changed somewhere else")
    for k in (1, 2):
        old = _get(server, f"/api/notes/{nid}")["revs"]
        _call(server["base"], "PUT", f"/api/notes/{nid}", {"body": f"written elsewhere {k}"})
        _call(server["base"], "PUT", f"/api/notes/{nid}", {"body": f"text of a closing window {k}", "base_revs": old, "leaving": {}})
        page.evaluate("window.__rb.loadStatus()")
        expect(toast).to_have_count(1)
        page.evaluate("window.__rb.loadStatus()")
        expect(toast).to_have_count(1)
        toast.get_by_role("button", name="Open the note").click()
        expect(toast).to_have_count(0)
        expect(page.locator("#panel .title-input")).to_have_value(title)
        page.evaluate("window.__rb.closePanel && window.__rb.closePanel()")
    assert not page.errors


def _engine(ctx, title):
    """(both engines share a server, and so its library)"""
    return f"{title} in {ctx.browser.browser_type.name}"


def _gone(ctx, server, title, **kw):
    """A note open in a window, whose file goes away while it is being written in."""
    nid = _make(server, type="note", title=title, body="before", tags=["kept"], **kw)
    page = _page(ctx, server)
    page.evaluate("id => window.__rb.openNote(id)", nid)
    _body(page).fill("an hour of work")
    _saved(page)
    next(server["vault"].rglob(f"{title}.md")).unlink()
    _body(page).fill("an hour of work, and more")
    expect(page.locator(".toast", has_text=f"“{title}” is not in the library any more")).to_be_visible()
    expect(_body(page)).to_have_value("an hour of work, and more")
    return page


def test_a_note_whose_file_is_gone_is_saved_as_a_new_one(ctx, server):
    title = _engine(ctx, "Taken away")
    page = _gone(ctx, server, title, private=True)
    page.locator(".toast", has_text=title).get_by_role("button", name="Save as a new note").click()
    expect(page.locator(".toast", has_text="Saved as a new note")).to_be_visible()
    expect(_body(page)).to_have_value("an hour of work, and more")
    new = _get(server, "/api/notes/" + page.evaluate("window.__rb.S.cur.id"))
    assert (new["title"], new["body"].strip(), new["tags"], new["private"]) == (title, "an hour of work, and more", ["kept"], True)
    assert not page.errors


def test_leaving_a_note_whose_file_is_gone_offers_the_same(ctx, server):
    other = _make(server, type="note", title="Another", body="x")
    title = _engine(ctx, "Taken too")
    page = _gone(ctx, server, title)
    page.evaluate("id => { window.__rb.openNote(id); }", other)
    page.locator("#modal").get_by_role("button", name="Save as a new note").click()
    expect(page.locator("#panel .title-input")).to_have_value("Another")
    found = [n for n in _get(server, "/api/graph")["nodes"] if n["title"] == title]
    assert len(found) == 1 and _get(server, f"/api/notes/{found[0]['id']}")["body"].strip() == "an hour of work, and more"
    assert not page.errors


def test_names_of_a_region_and_a_subsection_in_two_windows(ctx, server):
    title = _engine(ctx, "Probes")
    ids = [_make(server, type="paper", title=f"Langmuir probe sheath {i} {title}", abstract="langmuir probe sheath electron temperature") for i in range(4)]
    t = _call(server["base"], "POST", "/api/topics", {"name": title, "members": ids})[1]
    s = _call(server["base"], "POST", "/api/subsections", {"name": f"Sub {title}", "ids": ids[:2]})[1]
    p = _page(ctx, server)
    p.wait_for_function("(s) => (window.__rb.S.clusters || []).some((c) => c.topic && c.topic.slug === s) && (window.__rb.S.subsections || []).length", arg=t["slug"])
    p.evaluate("(s) => window.__rb.focusRegion(window.__rb.S.clusters.find((c) => c.topic && c.topic.slug === s).id)", t["slug"])
    bar = p.locator("#region-focus")
    bar.locator("#rf-rename").click()
    _call(server["base"], "PATCH", f"/api/topics/{t['slug']}", {"name": f"{title} of one"})
    _conflict(p, bar.locator(".rf-input"), f"{title} of two", bar.get_by_role("button", name="Save"), f"{title} of one")
    assert _get(server, f"/api/topics/{t['slug']}")["name"] == f"{title} of two"
    p.locator("#rf-subs").click()
    sheet = p.locator(".rf-chooser")
    sheet.get_by_role("button", name="Rename").click()
    _call(server["base"], "PATCH", f"/api/subsections/{s['id']}", {"name": "Sub of one"})
    box = sheet.locator(".rf-input")
    box.fill("Sub of two")
    box.press("Enter")
    expect(sheet.locator(".changed-now")).to_contain_text("Sub of one")
    box.press("Enter")
    expect(sheet.locator(".rf-sub")).to_contain_text("Sub of two")
    assert [x["name"] for x in _get(server, "/api/subsections") if x["id"] == s["id"]] == ["Sub of two"]
    assert not p.errors


def test_your_slide_style_in_two_windows(ctx, server):
    import json
    _make(server, type="note", title="Hall", body="Breathing mode")
    _call(server["base"], "PUT", "/api/slides/style", {"footer": "old footer", "head": ""})
    deck = json.dumps({"title": "Deck", "slides": [{"layout": "title", "title": "Deck"}, {"layout": "bullets", "title": "Why", "bullets": ["one"]}]})
    _call(server["base"], "PUT", "/api/chats/library", {"messages": [{"role": "user", "content": "Slides"},
                                                                      {"role": "assistant", "content": f"Slides:\n\n```slides\n{deck}\n```\n"}]})
    p = _page(ctx, server)
    p.locator("#btn-chat").click()

    def style():
        p.locator(".sl-look").first.click()
        p.locator(".sl-gal").get_by_text("Your style…").click()
        expect(p.locator("input[id$=-foot]").first).to_be_visible()
    save, foot = p.locator(".sl-style button.sl-main").first, p.locator("input[id$=-foot]").first
    now = lambda: _get(server, "/api/slides/style")["style"]
    style()
    _call(server["base"], "PUT", "/api/slides/style", {"footer": "Footer of one"})
    p.locator('select[id$="-title font"]').first.select_option(index=1)
    save.click()
    expect(p.locator(".sl-style").first).to_be_hidden()
    assert now()["footer"] == "Footer of one" and now()["head"]     # what was not touched here is as the other window left it
    style()
    _call(server["base"], "PUT", "/api/slides/style", {"footer": "Second footer of one"})
    _conflict(p, foot, "Footer of two", save, "Second footer of one")
    assert now()["footer"] == "Footer of two"
    assert not p.errors


def test_a_note_on_evidence_that_was_not_saved_is_kept_when_its_window_closes(ctx, server):
    text = "The plume divergence of a krypton thruster grows with discharge voltage and background pressure."
    _make(server, type="note", title=_engine(ctx, "Plume divergence"), body=text)
    title = _engine(ctx, "What makes the plume of a krypton thruster diverge?")
    qid = _make(server, type="question", title=title, body=text)
    _call(server["base"], "POST", f"/api/questions/{qid}/rescan")

    def opened():
        p = _page(ctx, server)
        p.on("dialog", lambda d: d.accept())
        p.evaluate("id => window.__rb.openNote(id)", qid)
        expect(p.locator(".oq-note").first).to_be_visible()
        return p, p.locator(".oq-note").first

    def closed(p):
        p.close(run_before_unload=True)
        a.wait_for_timeout(1200)

    def write(words):
        _call(server["base"], "PUT", f"/api/questions/{qid}/evidence/{eid}", {"user_note": words})

    def drafts():
        return a.evaluate("Object.keys(localStorage).filter((k) => /draft/.test(k))")
    a = _page(ctx, server)
    b, note = opened()
    eid = b.locator(".oq-ev").first.get_attribute("data-eid")
    write("from the first window")
    note.fill("twenty words of the second")
    expect(b.locator(".changed-now")).to_contain_text("from the first window")
    closed(b)
    b = _page(ctx, server)  # the app opened again: the question is there, with the text and the choice
    note = b.locator(".oq-note").first
    expect(note).to_have_value("twenty words of the second")
    b.locator(".changed-now").get_by_role("button", name="Save mine").click()
    b.wait_for_function("!Object.keys(localStorage).some((k) => /draft/.test(k))")
    note.fill("typed, and closed at once")  # this one is saved as the window closes: not brought up again
    b.on("dialog", lambda d: d.accept())
    closed(b)
    said = lambda: _get(server, f"/api/questions/{qid}/evidence")["items"][0]["user_note"]  # noqa: E731
    for _ in range(100):
        if said() == "typed, and closed at once":
            break
        a.wait_for_timeout(100)
    assert said() == "typed, and closed at once"
    write("written later")
    b, note = opened()
    expect(note).to_have_value("written later")
    expect(b.locator(".changed-now")).to_have_count(0)
    assert drafts() == []
    write("newer")
    note.fill("of a question that is gone")
    expect(b.locator(".changed-now")).to_be_visible()
    closed(b)
    _call(server["base"], "DELETE", f"/api/notes/{qid}")
    b = _page(ctx, server)
    b.locator(".toast", has_text="of a question that is gone").get_by_role("button", name="Save as a new note").click()
    b.wait_for_function("window.__rb.S.cur")
    expect(_body(b)).to_have_value(re.compile("of a question that is gone"))
    assert drafts() == []
    assert not a.errors, a.errors
