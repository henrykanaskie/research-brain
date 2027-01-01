"""A text box you are in stays where it is, in every part of the app, while what is around it is drawn again: because a fetch
was answered, a timer went off or something changed elsewhere (static/commands.js RB.later). What is new is shown once you
have left it, and what another window wrote is never saved over without asking. The open note: test_note_redraw_e2e.py.

Run:  python -m pytest -q tests/e2e/test_box_kept_e2e.py
"""
from __future__ import annotations

import re

import pytest

pytest.importorskip("playwright.sync_api")
from playwright.sync_api import expect  # noqa: E402

from test_notes_e2e import _call  # noqa: E402

READY = "window.__rb && window.__rb.openNote && window.__rb.S.loaded && window.RBDrafts.lib && window.__rb.topics && window.__rbMemory && window.__rbWeeks"


def _page(ctx, server):
    page = ctx.new_page()
    page.goto(server["base"] + "/")
    page.wait_for_function(READY)
    page.wait_for_timeout(500)  # (the settings have loaded)
    return page


def _paper(server, title="A paper", **fields):
    return _call(server["base"], "POST", "/api/notes", {"type": "paper", "title": title, "year": 2020, **fields})["id"]


def _goes_on(ctx, page, box, again):
    """You type in `box`, then choose characters with an input method (no text yet until they are chosen), while again()
    has what is around it drawn again."""
    box.click()
    page.keyboard.press("End")
    had = box.input_value()
    page.keyboard.type("one ")
    input_method = ctx.new_cdp_session(page)
    input_method.send("Input.imeSetComposition", {"text": "ni", "selectionStart": 2, "selectionEnd": 2})
    again()
    page.wait_for_timeout(300)
    input_method.send("Input.imeSetComposition", {"text": "nihao", "selectionStart": 5, "selectionEnd": 5})
    input_method.send("Input.insertText", {"text": "你好"})
    expect(box).to_be_focused()
    assert box.input_value() == had + "one 你好"


def _leave(page):
    page.evaluate("document.activeElement.blur()")


def _asked(page, path, n=1):
    """Waits for n more answers of the server to `path`, and for what they have drawn."""
    for _ in range(n):
        with page.expect_response(lambda r: path in r.url):
            pass
    page.wait_for_timeout(100)


# ---------------------------------------------------------------- idea cards
def _suggesting(page, pid):
    """Ideas are being suggested: the panel looks how far it is every 0.7 s."""
    state = {"n": 0, "over": False}

    def job(route):
        state["n"] += 1
        route.fulfill(json={"state": "done", "added": 0, "message": "Done"} if state["over"] else {"state": "running", "message": f"Reading part {state['n']}"})
    page.route("**/api/cards/jobs/j1", job)
    page.route(f"**/api/papers/{pid}/cards/extract", lambda r: r.fulfill(json={"job_id": "j1"}))
    sec = page.locator("#ideas-sec")
    sec.locator("[data-act=ideas-suggest]").evaluate("b => { b.disabled = false; b.click(); }")
    expect(sec).to_contain_text("Reading part")
    return state


def _card(server, pid, text="The sheath matters."):
    return _call(server["base"], "POST", f"/api/papers/{pid}/cards", {"kind": "claim", "text": text})["id"]


@pytest.mark.parametrize("new", [True, False])
def test_an_idea_can_be_written_while_others_are_suggested(ctx, server, new):
    pid = _paper(server)
    cid = None if new else _card(server, pid)
    page = _page(ctx, server)
    page.evaluate("id => window.__rb.openNote(id)", pid)
    sec = page.locator("#ideas-sec")
    if new:
        sec.locator("[data-act=ideas-add]").click()
    else:
        sec.locator(f'[data-card="{cid}"]').get_by_role("button", name="Edit").click()
    state = _suggesting(page, pid)
    box = sec.locator("form.ic-form textarea").first
    _goes_on(ctx, page, box, lambda: _asked(page, "/api/cards/jobs/"))
    other = sec.get_by_label("Quote")
    _goes_on(ctx, page, other, lambda: _asked(page, "/api/cards/jobs/"))
    state["over"] = True
    expect(sec).not_to_contain_text("Reading part")
    expect(other).to_be_focused()
    expect(box).to_have_value("one 你好" if new else "The sheath matters.one 你好")


def test_an_idea_another_window_changed_is_not_saved_over_and_is_shown_once_you_leave(ctx, server):
    pid = _paper(server)
    cid = _card(server, pid)
    page = _page(ctx, server)
    page.evaluate("id => window.__rb.openNote(id)", pid)
    sec = page.locator("#ideas-sec")
    sec.locator(f'[data-card="{cid}"]').get_by_role("button", name="Edit").click()
    box = sec.locator("form.ic-form textarea").first
    expect(box).to_be_focused()
    _call(server["base"], "PATCH", f"/api/cards/{cid}", {"text": "Theirs."})
    state = _suggesting(page, pid)
    box.click()
    state["over"] = True
    _asked(page, f"/api/papers/{pid}/cards")
    expect(box).to_be_focused()
    expect(box).to_have_value("The sheath matters.")
    _leave(page)
    expect(box).to_have_value("Theirs.")


def test_the_filter_of_the_ideas_view_keeps_what_is_being_composed(ctx, server):
    pid = _paper(server)
    _card(server, pid)
    page = _page(ctx, server)
    page.evaluate("window.RB.commands.run('ideas.open')")
    view = page.locator("section.iv")
    view.get_by_role("button", name="Claims").click()
    expect(view).to_contain_text("The sheath matters.")
    box = view.get_by_label("Filter ideas")
    _goes_on(ctx, page, box, lambda: _asked(page, "/api/cards?"))
    page.keyboard.press("ControlOrMeta+z")
    assert box.input_value() != "one 你好"  # undo goes on working


# ---------------------------------------------------------------- questions
def _question(server):
    base = server["base"]
    q = _call(base, "POST", "/api/notes", {"type": "question", "title": "Does pulsing damp the breathing oscillation?", "body": ""})["id"]
    for k in range(2):
        _call(base, "POST", "/api/notes", {"type": "note", "title": f"Pulsing {k}", "body": f"Pulsing the anode damps the breathing oscillation strongly, run {k}."})
    _call(base, "POST", f"/api/questions/{q}/rescan")
    return q


def _evidence(server, q):
    return _call(server["base"], "GET", f"/api/questions/{q}/evidence")["items"]


def _looking(page, q):
    """An agent is looking for evidence: the list is asked for again every few seconds."""
    def running(route):
        d = route.fetch().json()
        d["agent"] = {**(d.get("agent") or {}), "running": True}
        d["question"]["reach"] = "agent"
        route.fulfill(json=d)
    page.route(f"**/api/questions/{q}/evidence", running)


def test_a_note_on_evidence_can_be_written_while_evidence_comes_in(ctx, server):
    q = _question(server)
    page = _page(ctx, server)
    _looking(page, q)
    page.evaluate("id => window.__rb.openNote(id)", q)
    box = page.locator(".oq-note").first
    expect(box).to_be_visible()
    _goes_on(ctx, page, box, lambda: page.wait_for_timeout(9000))
    page.keyboard.press("ControlOrMeta+z")
    assert box.input_value() != "one 你好"  # undo goes on working


def test_a_note_on_evidence_another_window_wrote_is_shown_once_you_leave_and_not_saved_over(ctx, server):
    q = _question(server)
    page = _page(ctx, server)
    _looking(page, q)
    page.evaluate("id => window.__rb.openNote(id)", q)
    row = page.locator(".oq-ev").first
    box = row.locator(".oq-note")
    eid = row.get_attribute("data-eid")
    note = lambda: next(i for i in _evidence(server, q) if i["id"] == eid)["user_note"]  # noqa: E731
    box.click()
    _call(server["base"], "PUT", f"/api/questions/{q}/evidence/{eid}", {"user_note": "theirs"})
    page.wait_for_timeout(9000)  # the list is read again
    expect(box).to_be_focused()
    page.keyboard.type("mine")  # based on the empty one that is shown
    expect(row).to_contain_text("theirs")
    expect(box).to_be_focused()
    assert note() == "theirs"
    row.get_by_role("button", name="Keep that").click()
    expect(box).to_have_value("theirs")
    box.click()
    _call(server["base"], "PUT", f"/api/questions/{q}/evidence/{eid}", {"user_note": "theirs again"})
    page.wait_for_timeout(9000)
    expect(box).to_have_value("theirs")
    _leave(page)
    expect(box).to_have_value("theirs again")


# ---------------------------------------------------------------- regions
def test_a_new_region_can_be_named_while_the_list_changes(ctx, server):
    page = _page(ctx, server)
    page.evaluate("window.__rb.topics.open()")
    box = page.locator("#new-topic-input")

    def again():
        _call(server["base"], "POST", "/api/topics", {"name": "Made elsewhere", "written": True})
        page.evaluate("window.dispatchEvent(new CustomEvent('rb:topics-changed'))")
        page.wait_for_timeout(1200)
    _goes_on(ctx, page, box, again)
    _leave(page)
    expect(page.locator(".td-topic", has_text="Made elsewhere").first).to_be_visible()
    expect(box).to_have_value("one 你好")
    box.press("Enter")
    page.wait_for_function("fetch('/api/topics').then(r => r.text()).then(t => t.includes('one 你好'))")


def test_taking_the_last_region_away_keeps_you_in_the_box(ctx, server):
    pid = _paper(server)
    _call(server["base"], "POST", "/api/topics", {"name": "Plasma", "members": [pid], "written": True})
    page = _page(ctx, server)
    page.evaluate("id => window.__rb.openNote(id)", pid)
    box = page.locator("#topic-add")
    box.click()
    page.evaluate("window.__was = document.activeElement")
    page.keyboard.press("Backspace")
    expect(page.locator("#topic-row .tp-chip")).to_have_count(0)
    page.keyboard.type("gn")  # (G then N is a shortcut of the app)
    expect(box).to_be_focused()
    assert box.input_value() == "gn" and page.evaluate("document.activeElement === window.__was")


# ---------------------------------------------------------------- memory and weeks
def test_a_line_about_you_can_be_typed_while_an_answer_ends(ctx, server):
    page = _page(ctx, server)
    page.evaluate("window.__rbMemory.open()")
    box = page.locator(".mm-about input.mm-ab-in").last
    expect(box).to_be_visible()

    def again():
        with page.expect_response("**/api/memory/pending"):
            page.evaluate("window.dispatchEvent(new CustomEvent('rb:ai-done'))")
    _goes_on(ctx, page, box, again)


def test_a_line_of_the_week_can_be_typed_while_it_loads(ctx, server):
    _call(server["base"], "PUT", "/api/weeks/settings", {"on": True})
    page = _page(ctx, server)
    page.evaluate("window.RB.commands.run('weeks.open')")
    box = page.locator(".mm .wk .wk-add textarea")
    expect(box).to_be_visible()
    page.wait_for_timeout(500)
    page.evaluate("window.__rbMemory.close()")
    held, slow = [], [True]
    page.route(re.compile("/api/weeks"), lambda r: held.append(r) if slow else r.continue_())  # opened again, on a slow computer
    page.evaluate("window.RB.commands.run('weeks.open')")

    def again():
        page.wait_for_timeout(200)
        assert held
        slow.clear()
        for r in held:
            r.continue_()
    _goes_on(ctx, page, box, again)
    page.locator(".mm .wk .wk-add").get_by_role("button", name="Add").click()
    expect(page.locator(".mm .wk .wk-entry", has_text="one 你好")).to_be_visible()
    expect(box).to_have_value("")
    expect(box).to_be_focused()


def test_an_arrow_to_another_week_counts_while_this_one_still_loads(ctx, server):
    """The week put off while you typed was shown after you had gone to the one before, and the arrow seemed to do nothing."""
    _call(server["base"], "PUT", "/api/weeks/settings", {"on": True})
    page = _page(ctx, server)
    page.evaluate("window.RB.commands.run('weeks.open')")
    expect(page.locator(".mm .wk .wk-add textarea")).to_be_visible()
    page.wait_for_timeout(500)
    page.evaluate("window.__rbMemory.close()")
    page.evaluate("""() => { const f = window.fetch; window.fetch = async (u, o) => { const r = await f(u, o);
        if (/\\/api\\/weeks/.test(String(u))) await new Promise((x) => setTimeout(x, 500)); return r; }; }""")
    page.evaluate("window.RB.commands.run('weeks.open')")
    page.locator(".mm .wk .wk-add textarea").click()
    page.keyboard.type("Ran the probe", delay=60)
    page.wait_for_timeout(300)
    page.locator(".mm .wk .wk-prev").click()
    page.wait_for_timeout(1800)
    expect(page.locator(".mm .wk .wk-now")).to_have_count(0)


# ---------------------------------------------------------------- the chat
def test_the_name_of_a_model_can_be_typed_while_the_status_is_read(ctx, server):
    page = _page(ctx, server)
    page.locator("#btn-chat").click()
    page.locator(".cmp-model-btn").click()
    box = page.get_by_label("Other model name")

    def again():
        with page.expect_response("**/api/ai-usage"):
            page.evaluate("window.dispatchEvent(new CustomEvent('rb:status', { detail: {} }))")
    _goes_on(ctx, page, box, again)


def test_the_searches_of_a_check_can_be_written_while_papers_are_found(ctx, server):
    page = _page(ctx, server)
    page.locator("#btn-chat").click()
    page.evaluate("""() => { const rb = window.__rb; rb.S.chat = [
      { role: 'user', content: 'Papers?' }, { role: 'assistant', content: 'These.', papers: [{ title: 'Another paper', s2_id: 'x1' }] },
      { role: 'assistant', content: '', mode: 'novelty', stage: 'preview', idea: 'An idea', depth: 'quick', kind: 'novelty',
        plan: { parts: [{ name: 'Part 1', text: 'a thing' }], queries: ['first search'], online: true, ai: false, ai_why: 'none' } }]; rb.renderChat(); }""")
    box = page.get_by_label("Search 1", exact=True)
    _goes_on(ctx, page, box, lambda: page.evaluate("window.dispatchEvent(new Event('rb:finder-changed'))"))
    _leave(page)
    page.wait_for_timeout(600)
    expect(box).to_have_value("first searchone 你好")


def test_a_script_can_be_written_while_manim_is_installed(ctx, server):
    page = _page(ctx, server)
    n = {"n": 0}

    def status(route):
        n["n"] += 1
        route.fulfill(json={"ready": False, "installing": True, "install_stage": f"Step {n['n']}", "install_log": [], "has_latex": True})
    page.route("**/api/manim/status", status)
    page.locator("#btn-chat").click()
    page.evaluate("""() => { const rb = window.__rb; rb.S.chat = [{ role: 'user', content: 'A video' },
      { role: 'assistant', content: '```manim\\nclass A(Scene):\\n    pass\\n```\\n', sources: [], passages: [] }]; rb.renderChat(); }""")
    page.locator(".mn-card").get_by_role("button", name="Edit script").click()
    box = page.locator(".mn-editor")
    _goes_on(ctx, page, box, lambda: _asked(page, "/api/manim/status"))


# ---------------------------------------------------------------- the map, references, settings
def test_a_view_can_be_named_while_the_saved_ones_come(ctx, server):
    page = _page(ctx, server)
    page.locator("#btn-filter, .gv-btn").first.click()
    _goes_on(ctx, page, page.get_by_label("View name"), lambda: page.evaluate("window.dispatchEvent(new CustomEvent('rb:graph-kept'))"))


def test_the_filter_of_the_reference_explorer_stays_while_regions_load(ctx, server):
    _paper(server, doi="10.1000/one")
    page = _page(ctx, server)
    held = []
    page.route("**/api/topics*", lambda r: held.append(r))
    page.evaluate("window.__rbRefExplorer.openPicker()")
    page.wait_for_timeout(300)
    assert held
    _goes_on(ctx, page, page.locator(".rx-pick-search"), lambda: [r.continue_() for r in held])


PLAN = {"provider": "claude", "name": "Claude", "plans": [], "windows": [{"kind": "reported", "window": "five_hour", "used": 0.2}]}


def test_your_own_limits_stay_while_the_part_to_ask_before_is_saved(ctx, server):
    page = _page(ctx, server)

    def plan(route):
        d = route.fetch().json()
        route.fulfill(json={**d, "active": "claude", "agents": [PLAN]})
    page.route("**/api/plan-usage", plan)
    page.route("**/api/plan-usage/settings", plan)
    page.evaluate("window.__rbSettings.open('usage')")
    buffer, week = page.locator("#ls-plan-buffer"), page.locator("#ls-plan-seven_day")
    page.locator(".ls-plan-own summary").click()
    buffer.fill("20")
    with page.expect_response("**/api/plan-usage/settings"):
        week.click()
        page.keyboard.type("50")
    page.wait_for_timeout(200)
    page.keyboard.type("00")
    expect(week).to_have_value("5000")
    expect(buffer).to_have_value("20")


def test_what_is_new_about_the_plan_is_shown_once_you_leave_the_number(ctx, server):
    page = _page(ctx, server)
    used = {"n": 0.2}

    def plan(route):
        d = route.fetch().json()
        w = {"window": "five_hour", "label": "5-hour session", "used": used["n"], "kind": "reported"}
        route.fulfill(json={**d, "active": "claude", "agents": [{**PLAN, "windows": [w]}]})
    page.route("**/api/plan-usage", plan)
    page.evaluate("document.querySelector('#btn-usage').click()")
    box = page.locator("#up-buffer")
    box.click()
    used["n"] = 0.61
    with page.expect_response("**/api/plan-usage"):
        page.evaluate("window.__rbUsage.refresh()")
    page.wait_for_timeout(200)
    expect(box).to_be_focused()
    _leave(page)
    expect(page.locator("#usage-pop")).to_contain_text("61")


def test_a_programs_path_can_be_typed_while_they_are_looked_for(ctx, server):
    page = _page(ctx, server)
    page.route("**/api/programs/pick-file", lambda r: r.fulfill(status=501, json={"detail": "No file chooser on this computer."}))
    page.evaluate("window.__rbSettings.open('setup')")
    sec = page.locator("#ls-setup")
    sec.locator("li .btn", has_text="Locate").first.click()
    box = sec.locator(".su-paste input")
    held = []
    page.route("**/api/programs/refresh", lambda r: held.append(r))
    sec.locator("#su-again").click()

    def again():
        assert held
        with page.expect_response("**/api/programs/refresh"):
            held[0].continue_()
    _goes_on(ctx, page, box, again)


def test_a_new_backup_folder_can_be_typed_while_a_backup_runs(ctx, server, tmp_path):
    page = _page(ctx, server)
    real = _call(server["base"], "GET", "/api/backup")
    n = {"n": 0}

    def state(route):
        n["n"] += 1
        route.fulfill(json={**real, "choice": "set", "destination": str(tmp_path), "ask": False, "reachable": True, "last": None,
                            "running": {"files": n["n"], "copied_bytes": 0}})
    page.route("**/api/backup", state)
    page.evaluate("window.__rbSettings.open('backup')")
    page.locator("#bk-change").click()
    _goes_on(ctx, page, page.locator("#bk-path"), lambda: _asked(page, "/api/backup", 2))


# ---------------------------------------------------------------- beside a PDF
def test_a_note_on_a_highlight_can_be_typed_while_another_window_highlights(ctx, server):
    pid = _paper(server)
    frag = {"type": "fragment", "parent": pid, "page": 1, "locator": "p. 1"}
    fid = _call(server["base"], "POST", "/api/notes", {**frag, "quote": "Ions enter the sheath"})["id"]
    other = _call(server["base"], "POST", "/api/notes", {**frag, "quote": "Bohm speed"})["id"]
    page = ctx.new_page()
    page.goto(f"{server['base']}/viewer/{pid}")
    box = page.locator(f'.frag[data-id="{fid}"] textarea')
    page.wait_for_function("window.RBDrafts.lib")
    page.locator(f'.frag[data-id="{fid}"]').get_by_role("button", name="Add note").click()
    page.wait_for_timeout(1500)  # (it listens to what other windows change)

    def again():
        _call(server["base"], "DELETE", f"/api/fragments/{other}")
        expect(page.locator("#fragItems .frag")).to_have_count(1)
    _goes_on(ctx, page, box, again)
    # and its own highlight is deleted: what is typed is there to copy, and to go on with
    box = page.locator("#fragItems .edit textarea")

    def gone():
        _call(server["base"], "DELETE", f"/api/fragments/{fid}")
        expect(page.locator("#fragItems .gone")).to_be_visible()
    _goes_on(ctx, page, box, gone)


def test_nothing_is_drawn_under_a_dialog_opened_from_the_box(ctx, server):
    """The cursor goes back to it."""
    page = _page(ctx, server)
    page.evaluate("window.__rb.topics.open()")
    page.locator("#new-topic-input").click()
    page.keyboard.type("one ")
    page.evaluate("window.dispatchEvent(new CustomEvent('rb:topics-changed'))")
    page.keyboard.press("ControlOrMeta+k")
    expect(page.locator(".rbk-palette")).to_be_visible()
    page.wait_for_timeout(1500)
    page.keyboard.press("Escape")
    page.keyboard.type("two")
    expect(page.locator("#new-topic-input")).to_have_value("one two")
