"""The weekly memory (app/weeks.py, app/weeks_api.py): an option that is off until turned on; while off nothing is
logged; a week (Monday 00:00 to Sunday 24:00, this computer's time) is gathered by code from the library's own
dates and the activity log; your own entries, removing, putting back and rewriting lines; freezing two days after
the week ends; a broken file is an empty week. The clock is set by the tests. No AI.
"""
from __future__ import annotations

import datetime as dt
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from rb_app import add_note, add_paper, load_server  # noqa: E402

WEEK = "2026-W50"  # Monday 7 to Sunday 13 December 2026


@pytest.fixture()
def server(tmp_path, monkeypatch):
    srv = load_server(monkeypatch, tmp_path, RB_DATA_DIR=tmp_path / "data", RB_MEMORY_WATCH="0", RB_WATCH="0")
    from fastapi.testclient import TestClient
    with TestClient(srv.app) as c:
        yield srv, c


def _clock(monkeypatch, *at):
    from research_brain import weeks
    monkeypatch.setattr(weeks, "_now", lambda: dt.datetime(*at))
    return weeks


def _dated(srv, nid, created, updated=None):
    """Give a note the dates of a week (this computer's time), as if it had been written then."""
    n = srv.store.get(nid)
    n["created"] = dt.datetime.fromisoformat(created).astimezone().isoformat(timespec="seconds")
    n["updated"] = dt.datetime.fromisoformat(updated or created).astimezone().isoformat(timespec="seconds")
    srv.store.save(n, touch=False)


def _log_file(srv) -> Path:
    return Path(srv.store.root) / "state" / "weeks" / "activity.jsonl"


def test_week_names_bounds_and_the_weeks_a_question_means(monkeypatch):
    from research_brain import weeks
    monkeypatch.setattr(weeks, "_now", lambda: dt.datetime(2026, 12, 9, 12, 0))
    assert weeks.week_key(dt.datetime(2026, 12, 13, 23, 59)) == WEEK        # Sunday night is still this week
    assert weeks.week_key(dt.datetime(2026, 12, 14, 0, 0)) == "2026-W51"    # Monday 00:00 is the next
    a, b = weeks.bounds(WEEK)
    assert a == dt.datetime(2026, 12, 7) and b == dt.datetime(2026, 12, 14)
    assert weeks.week_key(dt.date(2026, 12, 31)) == "2026-W53" and weeks.week_key(dt.date(2027, 1, 3)) == "2026-W53"
    assert weeks.week_key(dt.date(2027, 1, 4)) == "2027-W01"
    assert weeks.shift("2026-W53", 1) == "2027-W01" and weeks.shift("2027-W01", -1) == "2026-W53"
    assert weeks.label(WEEK) == "Week of 7 Dec" and weeks.span(WEEK) == "7 to 13 Dec 2026"
    assert weeks.span("2026-W49") == "30 Nov to 6 Dec 2026" and weeks.span("2026-W53") == "28 Dec 2026 to 3 Jan 2027"
    for bad in ("2026-W54", "2025-W53", "2026-W00", "2026-50", "", "../x", None):
        with pytest.raises(ValueError):
            weeks.valid_key(bad)
    assert weeks.named("Make my status slides for this week") == [WEEK]
    assert weeks.named("slides for the weekly meeting") == [WEEK] and weeks.named("a status update deck") == [WEEK]
    assert weeks.named("what we did last week") == ["2026-W49"]
    assert weeks.named("slides on the last 3 weeks") == ["2026-W48", "2026-W49", WEEK]
    assert weeks.named("the past twenty weeks") == []  # not a number it knows: nothing is guessed
    assert len(weeks.named("the last 30 weeks")) == weeks.MAX_WEEKS
    assert weeks.named("what is a breathing mode?") == []
    m = weeks.ADD_RE.match("Add to this week: we moved the probe\nand it held")
    assert m and m.group(1) == "this" and m.group(2) == "we moved the probe\nand it held"
    assert weeks.ADD_RE.match("add to last week, the pump failed").group(1) == "last"
    assert not weeks.ADD_RE.match("please add to this week: x") and not weeks.ADD_RE.match("add to this week")


def test_off_until_turned_on_and_nothing_is_logged_while_off(server, monkeypatch):
    srv, c = server
    weeks = _clock(monkeypatch, 2026, 12, 9, 12, 0)
    pid = add_paper(c, "Breathing mode in Hall thrusters", "An ionisation instability at 10 to 30 kHz.")
    got = c.get("/api/weeks").json()
    assert got["on"] is False and got["hosted_ok"] is False and "week" not in got and got["current"] == WEEK
    # everything that would be logged, done while the option is off
    assert c.post(f"/api/notes/{pid}/opened").status_code == 200
    assert c.put(f"/api/notes/{pid}", json={"status": "read"}).status_code == 200
    assert c.post("/api/chat", json={"question": "what is a breathing mode?"}).status_code == 200
    assert c.post("/api/save-file", json={"name": "Deck.pptx", "mime": "text/plain", "text": "x"}).status_code == 200
    assert weeks.log("asked", "library", text="a question") is False
    assert not _log_file(srv).exists()
    assert not list((Path(srv.store.root) / "state" / "weeks").glob("*"))  # not even a settings file
    # the week's own API says it is off, and stores nothing
    for r in (c.get(f"/api/weeks/{WEEK}"), c.post(f"/api/weeks/{WEEK}/entries", json={"text": "x"}),
              c.get(f"/api/weeks/{WEEK}/markdown"), c.get("/api/weeks/preview", params={"weeks": WEEK})):
        assert r.status_code == 409 and "off" in r.json()["detail"]
    # "add to this week:" is an ordinary question while off
    assert c.post("/api/weeks/chat-add", json={"question": "add to this week: x"}).json() == {"added": None}
    # on: the same things are logged; off again: nothing more
    assert c.put("/api/weeks/settings", json={"on": True}).json()["on"] is True
    c.post(f"/api/notes/{pid}/opened")
    c.post(f"/api/notes/{pid}/opened")  # once per note per day
    c.put(f"/api/notes/{pid}", json={"status": "reading"})
    c.post("/api/save-file", json={"name": "Deck.pptx", "mime": "text/plain", "text": "x"})
    c.post("/api/chat", json={"question": "what is a breathing mode?"})
    rows = [json.loads(x) for x in _log_file(srv).read_text(encoding="utf-8").splitlines()]
    assert [(r["kind"], r["id"] if r["kind"] != "saved" else r["name"]) for r in rows] == [
        ("opened", pid), ("status", pid), ("saved", "Deck.pptx"), ("asked", "library")]
    assert rows[3]["text"] == "what is a breathing mode?" and "make" not in rows[3] and rows[1]["to"] == "reading"
    assert all(set(r) <= {"at", "kind", "id", "to", "text", "make", "p", "name", "type"} for r in rows)
    c.put("/api/weeks/settings", json={"on": False})
    c.put(f"/api/notes/{pid}", json={"status": "read"})
    c.post("/api/chat", json={"question": "and its frequency?"})
    assert len(_log_file(srv).read_text(encoding="utf-8").splitlines()) == 4
    # what was recorded can be deleted
    c.put("/api/weeks/settings", json={"on": True})
    assert c.delete("/api/weeks/activity").status_code == 200 and not _log_file(srv).exists()


def test_a_long_question_is_kept_to_its_first_characters(server, monkeypatch):
    srv, c = server
    weeks = _clock(monkeypatch, 2026, 12, 9, 12, 0)
    weeks.save_settings(on=True)
    assert weeks.log("asked", "library", text="word " * 100, make="slides")
    row = json.loads(_log_file(srv).read_text(encoding="utf-8").splitlines()[-1])
    assert len(row["text"]) <= weeks.ASKED_CHARS and row["make"] == "slides"


def _scratch(srv, c, monkeypatch):
    """A week of work: dated notes, a paper read and opened on two days, highlights, a chat that made slides, a
    novelty run, a question, a review."""
    weeks = _clock(monkeypatch, 2026, 12, 8, 10, 0)
    weeks.save_settings(on=True)
    old = add_paper(c, "Sheath theory", "Old paper.")
    _dated(srv, old, "2026-11-02T09:00:00")
    new = add_paper(c, "Breathing mode in Hall thrusters", "An ionisation instability.")
    _dated(srv, new, "2026-12-07T00:00:00")                      # Monday 00:00: in
    late = add_paper(c, "Next week's paper", "Later.")
    _dated(srv, late, "2026-12-14T00:00:00")                     # the next Monday 00:00: out
    note = add_note(c, type="note", title="Probe alignment", body="Moved it 2 mm.")
    _dated(srv, note, "2026-12-13T23:59:00")                     # Sunday 23:59: in
    edited = add_note(c, type="note", title="Lab log", body="Running notes.")
    _dated(srv, edited, "2026-10-01T09:00:00", "2026-12-09T09:00:00")
    untouched = add_note(c, type="note", title="Old thoughts", body="Nothing new.")
    _dated(srv, untouched, "2026-10-01T09:00:00")
    q = add_note(c, type="question", title="Does the mode depend on the field?")
    _dated(srv, q, "2026-12-08T09:00:00")
    for i in range(2):
        f = add_note(c, type="fragment", parent=old, quote=f"a sentence {i}", title=f"h{i}")
        _dated(srv, f, f"2026-12-0{8 + i}T11:00:00")
    c.post(f"/api/notes/{old}/opened")                           # Tuesday
    c.put(f"/api/notes/{old}", json={"status": "reading"})
    _clock(monkeypatch, 2026, 12, 9, 15, 0)
    c.post(f"/api/notes/{old}/opened")                           # Wednesday
    c.post(f"/api/notes/{old}/opened")
    c.put(f"/api/notes/{old}", json={"status": "read"})
    c.put(f"/api/notes/{q}", json={"question_status": "answered", "answer": "Yes."})
    _dated(srv, edited, "2026-10-01T09:00:00", "2026-12-09T09:00:00")
    deck = "Here.\n\n```slides\n" + json.dumps({"title": "Status", "slides": [{"title": "Done", "bullets": ["a"]}]}) + "\n```\n"
    monkeypatch.setattr(srv.claude_cli, "_fake", lambda i, ctx: deck)
    assert c.post("/api/chat", json={"question": "slides on the breathing mode", "make": "slides"}).status_code == 200
    monkeypatch.setattr(srv.claude_cli, "_fake", lambda i, ctx: "It oscillates.")
    assert c.post("/api/chat", json={"question": "why does it oscillate?"}).status_code == 200
    state = Path(srv.store.root) / "state"
    (state / "novelty.json").write_text(json.dumps({"runs": [
        {"id": "abc123", "kind": "novelty", "depth": "quick", "note_id": note, "title": "Pulsed probe", "started_at": "2026-12-10T10:00:00"},
        {"id": "def456", "kind": "topic", "depth": "thorough", "note_id": "", "title": "Wall erosion", "started_at": "2026-12-11T10:00:00"},
        {"id": "old999", "kind": "novelty", "depth": "quick", "note_id": "", "title": "Before", "started_at": "2026-11-11T10:00:00"}]}),
        encoding="utf-8")
    srv.store.save_json("review.json", {"items": {old: {"history": [{"at": "2026-12-09", "grade": 3}, {"at": "2026-11-09", "grade": 3}]}}})
    return weeks, {"old": old, "new": new, "late": late, "note": note, "edited": edited, "untouched": untouched, "q": q}


def test_a_week_is_gathered_from_the_library_and_the_log(server, monkeypatch):
    srv, c = server
    weeks, ids = _scratch(srv, c, monkeypatch)
    v = c.get(f"/api/weeks/{WEEK}").json()
    assert v["label"] == "Week of 7 Dec" and v["span"] == "7 to 13 Dec 2026" and v["current"] and not v["frozen"]
    assert v["prev"] == "2026-W49" and v["next"] == "2026-W51" and v["entries"] == [] and v["removed"] == []
    got = {ln["id"]: ln for ln in v["lines"]}
    made = [k for k in got if k.startswith("made:")]
    assert sorted(k for k in got if not k.startswith("made:")) == sorted([
        f"added:{ids['new']}", f"note:{ids['note']}", f"edited:{ids['edited']}", f"question:{ids['q']}",
        f"answered:{ids['q']}", f"highlights:{ids['old']}", f"read:{ids['old']}", f"opened:{ids['old']}",
        "chat:library", "run:abc123", "run:def456", "reviews:week"])
    assert len(made) == 1 and got[made[0]]["text"] == "Made slides: “slides on the breathing mode”"
    assert got[f"read:{ids['old']}"]["text"] == "Read “Sheath theory”" and got[f"read:{ids['old']}"]["ref"] == ids["old"]
    assert got[f"opened:{ids['old']}"]["text"] == "Opened “Sheath theory” on 2 days"
    assert got[f"highlights:{ids['old']}"]["text"] == "Highlighted “Sheath theory” (2 highlights)"
    assert got["chat:library"]["text"] == "Library chat: “slides on the breathing mode” (and 1 more question)"
    assert got["run:def456"]["text"] == "Deep research: “Wall erosion”" and got["run:abc123"]["ref"] == ids["note"]
    assert got["reviews:week"]["text"] == "Reviewed 1 card"
    assert got[f"note:{ids['note']}"]["private"] is True and "private" not in got[f"added:{ids['new']}"]
    assert [ln["group"] for ln in v["lines"]] == sorted((ln["group"] for ln in v["lines"]), key=weeks.GROUPS.index)
    # the same library gives the same week
    assert c.get(f"/api/weeks/{WEEK}").json()["lines"] == v["lines"]
    # the weeks beside it hold their own
    nxt = {ln["id"] for ln in c.get("/api/weeks/2026-W51").json()["lines"]}
    assert nxt == {f"added:{ids['late']}"}
    prev = {ln["id"] for ln in c.get("/api/weeks/2026-W45").json()["lines"]}   # before the switch: from the files' dates
    assert prev == {f"added:{ids['old']}"}
    md = c.get(f"/api/weeks/{WEEK}/markdown").json()["markdown"]
    assert md.startswith("# Week of 7 Dec (7 to 13 Dec 2026)") and "## Papers" in md and "- Read “Sheath theory”" in md
    assert not list((Path(srv.store.root) / "state" / "weeks").glob("*.md"))  # no Markdown file is kept


def test_your_entries_and_removing_putting_back_and_rewriting_lines(server, monkeypatch):
    srv, c = server
    weeks, ids = _scratch(srv, c, monkeypatch)
    text = "I also rebuilt the probe mount.\n  It took two days, see [[Probe alignment]]."
    r = c.post(f"/api/weeks/{WEEK}/entries", json={"text": text})
    assert r.status_code == 200
    e = r.json()["entry"]
    assert e["text"] == text.strip() and e["locked"] is False and e["id"].startswith("e-")   # word for word
    assert c.post(f"/api/weeks/{WEEK}/entries", json={"text": "  "}).status_code == 400
    assert c.post(f"/api/weeks/{WEEK}/entries", json={"text": "x" * 2001}).status_code == 400
    assert c.post("/api/weeks/2026-W54/entries", json={"text": "x"}).status_code == 404
    e2 = c.post(f"/api/weeks/{WEEK}/entries", json={"text": "The pump failed on Thursday.", "locked": True}).json()["entry"]
    r = c.put(f"/api/weeks/{WEEK}/entries/{e2['id']}", json={"text": "The pump failed on Friday."}).json()
    assert r["entry"]["text"] == "The pump failed on Friday." and r["entry"]["locked"] is True and r["entry"]["edited"]
    assert c.put(f"/api/weeks/{WEEK}/entries/{e2['id']}", json={"locked": False}).json()["entry"]["locked"] is False
    assert c.put(f"/api/weeks/{WEEK}/entries/e-nope", json={"text": "x"}).status_code == 404
    v = c.delete(f"/api/weeks/{WEEK}/entries/{e['id']}").json()
    assert [x["id"] for x in v["entries"]] == [e2["id"]]
    assert c.delete(f"/api/weeks/{WEEK}/entries/{e['id']}").status_code == 404
    # an entry said in the chat: stored, answered by the app
    monkeypatch.setattr(srv.claude_cli, "_fake", lambda i, ctx: pytest.fail("an AI was called"))
    r = c.post("/api/chat", json={"question": "add to this week: we moved the probe 2 mm"}).json()
    assert r["week"]["added"]["week"] == WEEK and "No AI was used" in r["answer"]
    r = c.post("/api/chat", json={"question": "Add to last week: the order arrived"}).json()
    assert r["week"]["added"]["week"] == "2026-W49"
    assert [x["text"] for x in c.get(f"/api/weeks/{WEEK}").json()["entries"]] == ["The pump failed on Friday.", "we moved the probe 2 mm"]
    assert [x["text"] for x in c.get("/api/weeks/2026-W49").json()["entries"]] == ["the order arrived"]
    # a recorded line removed stays out when the week is gathered again, and comes back
    lid = f"read:{ids['old']}"
    v = c.post(f"/api/weeks/{WEEK}/lines/remove", json={"id": lid}).json()
    assert lid not in [ln["id"] for ln in v["lines"]] and [ln["id"] for ln in v["removed"]] == [lid]
    v = c.get(f"/api/weeks/{WEEK}").json()
    assert lid not in [ln["id"] for ln in v["lines"]] and len(v["removed"]) == 1
    assert "Read “Sheath theory”" not in c.get(f"/api/weeks/{WEEK}/markdown").json()["markdown"]
    v = c.post(f"/api/weeks/{WEEK}/restore", json={"id": lid}).json()
    assert lid in [ln["id"] for ln in v["lines"]] and v["removed"] == []
    # a rewrite survives a new gather and keeps its link; "" takes it back
    v = c.put(f"/api/weeks/{WEEK}/lines", json={"id": lid, "text": "Read Sheath theory twice, properly"}).json()
    ln = next(x for x in c.get(f"/api/weeks/{WEEK}").json()["lines"] if x["id"] == lid)
    assert ln["text"] == "Read Sheath theory twice, properly" and ln["edited"] is True and ln["ref"] == ids["old"]
    assert ln["was"] == "Read “Sheath theory”"
    v = c.put(f"/api/weeks/{WEEK}/lines", json={"id": lid, "text": ""}).json()
    assert next(x for x in v["lines"] if x["id"] == lid)["text"] == "Read “Sheath theory”"
    # a broken file is an empty week, not an error
    p = Path(srv.store.root) / "state" / "weeks" / f"{WEEK}.json"
    p.write_text("{ not json", encoding="utf-8")
    v = c.get(f"/api/weeks/{WEEK}").json()
    assert v["entries"] == [] and v["removed"] == [] and len(v["lines"]) >= 10
    p.write_text(json.dumps({"entries": "x", "removed": {"a": 1}, "edited": [1], "lines": "no"}), encoding="utf-8")
    assert c.get(f"/api/weeks/{WEEK}").json()["entries"] == []


def test_a_week_is_frozen_two_days_after_it_ends_and_keeps_a_deleted_notes_line(server, monkeypatch):
    srv, c = server
    weeks, ids = _scratch(srv, c, monkeypatch)
    p = Path(srv.store.root) / "state" / "weeks" / f"{WEEK}.json"
    _clock(monkeypatch, 2026, 12, 15, 23, 59)          # Tuesday night after: still gathered
    v = c.get(f"/api/weeks/{WEEK}").json()
    assert not v["frozen"] and not v["current"] and not p.exists()
    _clock(monkeypatch, 2026, 12, 16, 0, 0)            # two days after Sunday 24:00
    v = c.get(f"/api/weeks/{WEEK}").json()
    assert v["frozen"] and "lines" in json.loads(p.read_text(encoding="utf-8"))
    before = {ln["id"]: ln["text"] for ln in v["lines"]}
    assert c.delete(f"/api/notes/{ids['new']}").status_code == 200
    assert c.delete(f"/api/notes/{ids['note']}").status_code == 200
    v = c.get(f"/api/weeks/{WEEK}").json()
    assert {ln["id"]: ln["text"] for ln in v["lines"]} == before
    gone = {ln["id"]: ln for ln in v["lines"] if ln.get("missing")}
    assert set(gone) >= {f"added:{ids['new']}", f"note:{ids['note']}"}
    assert gone[f"note:{ids['note']}"]["private"] is True and "private" not in gone[f"added:{ids['new']}"]
    # an unfrozen week does lose the line of a deleted note
    assert c.get("/api/weeks/2026-W51").json()["lines"][0]["id"] == f"added:{ids['late']}"
    c.delete(f"/api/notes/{ids['late']}")
    assert c.get("/api/weeks/2026-W51").json()["lines"] == []


def test_a_long_title_is_cut_at_a_word_and_says_so():
    from research_brain import weeks
    long = "The dependence of the breathing mode frequency on discharge voltage, magnetic field and anode mass flow rate, part 31, with more"
    full = long + " words after it that do not fit in a line"
    t = weeks._title({"title": full})
    assert len(full) > 140 and len(t) <= 140 and t.endswith("…")
    assert full.startswith(t[:-1]) and full[len(t) - 1] == " " and not t[:-1].endswith((" ", ","))  # whole words only
    assert weeks._title({"title": "  Short   title "}) == "Short title" and weeks._title({}) == "Untitled"
