"""Privacy of the weekly memory (app/weeks.py for_ai, app/weeks_api.py route): a week reaches an AI only on a
request that carries it, with the option on and, for a hosted AI, after the dialog (or "Don't ask again"). Canary
words stand in a private note's title and text, a highlight, a locked entry, an entry copied from the note, an
entry and a chat question that name or quote it: none of them, and no private id or count, is in what a hosted AI
is given, in the prompt the agent receives, or in the send log; the shared lines are. No network, no real AI.
"""
from __future__ import annotations

import datetime as dt
import json
from pathlib import Path

import pytest

from test_privacy import FakeBackend, _sse, _use, server  # noqa: F401  (server: the fixture)

WEEK = "2026-W50"
SECRET_TITLE = "Zebrafish quokka budget plan"
SECRET = ("the heron committee will cut our beam time allocation in half next spring and nobody outside the group "
          "knows the cathode supplier is leaving the market soon")
QUOTE = "wombat plasma sheath collapses under the narwhal electrode at eleven kilovolts every single morning"
CANARIES = ("zebrafish", "quokka", "heron committee", "beam time allocation", "cathode supplier", "narwhal", "wombat plasma",
            "AXOLOTL", "salary", "My unpublished draft", "suppression by pulsing", "ocelot")
DECK = "Here.\n\n```slides\n" + json.dumps({"title": "Status", "slides": [{"title": "Done", "bullets": ["a"]}]}) + "\n```\n"


def _clock(monkeypatch, *at):
    from research_brain import weeks
    monkeypatch.setattr(weeks, "_now", lambda: dt.datetime(*at))
    return weeks


def _dated(srv, nid, created):
    n = srv.store.get(nid)
    n["created"] = n["updated"] = dt.datetime.fromisoformat(created).astimezone().isoformat(timespec="seconds")
    srv.store.save(n, touch=False)


def _week(srv, c, monkeypatch):
    weeks = _clock(monkeypatch, 2026, 12, 9, 12, 0)
    weeks.save_settings(on=True)
    mk = lambda **f: c.post("/api/notes", json=f).json()["id"]  # noqa: E731
    paper = mk(type="paper", title="Hall thruster oscillations", abstract="Breathing mode oscillations in Hall thrusters.")
    secret = mk(type="note", title=SECRET_TITLE, body=SECRET + ". " + QUOTE + ".")
    draft = mk(type="paper", title="My unpublished draft", private=True, summary="Breathing mode suppression by pulsing, my own result.")
    hl = mk(type="fragment", parent=paper, quote=QUOTE, title="ocelot highlight")
    shared_note = mk(type="note", title="Probe mount drawings", body="Dimensions of the new mount.", private=False)
    for nid in (paper, secret, draft, hl, shared_note):
        _dated(srv, nid, "2026-12-08T10:00:00")
    for nid in (paper, draft, secret):
        c.post(f"/api/notes/{nid}/opened")
        c.put(f"/api/notes/{nid}", json={"status": "read"})
    for nid in (paper, secret, draft, hl, shared_note):
        _dated(srv, nid, "2026-12-08T10:00:00")
    # chat questions as the log keeps them: an ordinary one, one about the private paper, one that quotes the private
    # note past the part that is kept, one that names its title in plain words
    weeks.log("asked", "library", text="how does the breathing mode scale with voltage?", make="slides")
    weeks.log("asked", f"paper-{draft}", text="what is missing from this draft?")  # the key the page sends for a paper's chat
    weeks.log("asked", "general", text="Check my reasoning. " + "Really. " * 14 + SECRET)
    weeks.log("asked", "general~1", text=f"what should go in the {SECRET_TITLE.lower()}?")
    e = {}
    add = lambda text, **k: c.post(f"/api/weeks/{WEEK}/entries", json={"text": text, **k}).json()["entry"]["id"]  # noqa: E731
    e["shared"] = add("I also aligned the probe: KOOKABURRA run 14 gave a clean trace. See [[Hall thruster oscillations]].")
    e["locked"] = add("AXOLOTL: talked about my salary with the group lead.", locked=True)
    e["copied"] = add("Noted that " + SECRET)
    e["named"] = add(f"Worked on the {SECRET_TITLE}.")
    e["linked"] = add(f"More on [[{secret}]] today.")
    return weeks, {"paper": paper, "secret": secret, "draft": draft, "hl": hl, "shared_note": shared_note}, e


def _clean(text, ids):
    low = text.lower()
    for w in CANARIES:
        assert w.lower() not in low, w
    for k in ("secret", "draft", "hl"):
        assert ids[k] not in text, k


def test_what_a_hosted_ai_is_given_of_a_week(server, monkeypatch):  # noqa: F811
    srv, c = server
    weeks, ids, e = _week(srv, c, monkeypatch)
    hosted = FakeBackend()
    block, info = weeks.for_ai([WEEK], hosted)
    _clean(block, ids)
    # the shared lines are there, in your words first, with links
    assert block.index("IN THE USER'S OWN WORDS") < block.index("RECORDED BY THE APP:")
    assert "KOOKABURRA run 14 gave a clean trace" in block
    assert f"- Read “Hall thruster oscillations” [[{ids['paper']}]]" in block
    assert f"- Added the paper “Hall thruster oscillations” [[{ids['paper']}]]" in block
    assert f"- Wrote the note “Probe mount drawings” [[{ids['shared_note']}]]" in block
    assert "how does the breathing mode scale with voltage?" in block
    assert "WORK LOG, week of 7 to 13 Dec 2026" in block and weeks.AFTER in block
    # a highlight on a shareable paper: "highlighted", no count and no quote
    assert f"- Highlighted “Hall thruster oscillations” [[{ids['paper']}]]" in block and "highlight)" not in block
    # private work: one fixed sentence, and no number of lines
    assert block.count(weeks.PRIVATE_NOTE) == 1 and not any(ch.isdigit() for ch in weeks.PRIVATE_NOTE)
    assert info["private"] >= 10 and f"{info['private']} " not in block.replace("run 14", "")
    assert info["used"] == [{"week": WEEK, "label": "Week of 7 Dec", "lines": block.count("\n- ")}]
    # the whole block passes the check every prompt passes
    from research_brain import privacy
    privacy.guard_prompt(block, hosted)
    assert privacy.find_leaks(block, 1) == []
    # what this computer's page shows keeps everything, with the private lines marked
    v = c.get(f"/api/weeks/{WEEK}").json()
    marked = {ln["id"] for ln in v["lines"] if ln.get("private")}
    assert {f"note:{ids['secret']}", f"read:{ids['secret']}", f"added:{ids['draft']}", f"chat:paper-{ids['draft']}", "chat:general",
            "chat:general~1"} <= marked and f"read:{ids['paper']}" not in marked and "chat:library" not in marked
    assert len(v["entries"]) == 5
    # a week with nothing but private work says only the fixed sentence
    for x in ("shared",):
        c.delete(f"/api/weeks/{WEEK}/entries/{e[x]}")
    for ln in v["lines"]:
        if not ln.get("private"):
            c.post(f"/api/weeks/{WEEK}/lines/remove", json={"id": ln["id"]})
    block, info = weeks.for_ai([WEEK], hosted)
    assert info["used"][0]["lines"] == 0 and weeks.NOTHING in block and weeks.PRIVATE_NOTE in block
    _clean(block, ids)


def test_a_private_item_named_with_one_word_stays_out_of_a_week_also_once_deleted(server, monkeypatch):  # noqa: F811
    """One word is no title to look for in running text ("Notes" would match everything): the line itself says whose
    it is, and the rest of the week still goes."""
    srv, c = server
    weeks = _clock(monkeypatch, 2026, 12, 9, 12, 0)
    weeks.save_settings(on=True)
    for title, private in (("Pangolins", True), ("Mounts", False)):
        nid = c.post("/api/notes", json={"type": "note", "title": title, "body": "Short.", "private": private}).json()["id"]
        _dated(srv, nid, "2026-12-08T10:00:00")
        gone = nid if private else gone
    assert "Pangolins" in str(c.get(f"/api/weeks/{WEEK}").json()["lines"])
    for delete in (False, True):
        if delete:
            monkeypatch.setattr(weeks, "_now", lambda: dt.datetime(2027, 1, 20, 12, 0))
            c.get(f"/api/weeks/{WEEK}")  # (the week is over: kept as it was)
            c.delete(f"/api/notes/{gone}")
            assert "Pangolins" in str(c.get(f"/api/weeks/{WEEK}").json()["lines"])
        block, _info = weeks.for_ai([WEEK], FakeBackend())
        assert "Mounts" in block and "Pangolins" not in block and weeks.PRIVATE_NOTE in block


def test_a_model_on_this_computer_you_allowed_private_notes_gets_them_but_never_a_locked_entry(server, monkeypatch):  # noqa: F811
    srv, c = server
    weeks, ids, e = _week(srv, c, monkeypatch)
    local = FakeBackend(id="plocal", kind="local-server")
    block, info = weeks.for_ai([WEEK], local)   # a local model, the exception off: as a hosted one
    _clean(block, ids)
    c.put("/api/privacy/settings", json={"private_ok_for_local_ai": True})
    block, info = weeks.for_ai([WEEK], local)
    assert SECRET_TITLE in block and "My unpublished draft" in block and "(1 highlight)" in block
    assert "AXOLOTL" not in block and "salary" not in block and info["private"] == 1
    block, info = weeks.for_ai([WEEK], FakeBackend())   # the exception is for local models only
    _clean(block, ids)


def _ask(c, q, url="/api/chat/stream", **more):
    r = c.post(url, json={"question": q, "history": [], **more})
    assert r.status_code == 200, r.text
    ev = _sse(r.text)
    assert ev[-1][0] == "done", ev[-1]
    return ev[-1][1]


def test_a_week_is_sent_only_on_a_request_that_carries_it_and_after_the_dialog(server, monkeypatch):  # noqa: F811
    srv, c = server
    weeks, ids, e = _week(srv, c, monkeypatch)
    fb = _use(srv, FakeBackend(script=[DECK] * 40))
    try:
        # no week asked for: nothing of it, whatever the question
        d = _ask(c, "what is a breathing mode?")
        assert "WORK LOG" not in fb.prompts[-1] and "week" not in d
        # the chip without the dialog's Send: nothing is sent, and the page is told why
        d = _ask(c, "Make my status slides for this week", make="slides", weeks=[WEEK])
        assert "WORK LOG" not in fb.prompts[-1] and "KOOKABURRA" not in fb.prompts[-1] and d["week"] == {"needs_ok": True}
        # words alone, before "Don't ask again": nothing
        d = _ask(c, "Make my status slides for this week", make="slides")
        assert "WORK LOG" not in fb.prompts[-1] and "week" not in d
        # what the dialog shows is what is then sent
        pv = c.get("/api/weeks/preview", params={"weeks": WEEK}).json()
        assert pv["needs_ok"] is True and pv["hosted"] is True and "KOOKABURRA" in pv["text"] and pv["private"] >= 10
        _clean(pv["text"], ids)
        d = _ask(c, "Make my status slides for this week", make="slides", weeks=[WEEK], weeks_ok=True)
        p = fb.prompts[-1]
        assert pv["text"] in p and p.index("WORK LOG") > p.index("QUESTION:")
        _clean(p, ids)
        assert d["week"]["used"] == pv["used"] and d["week"]["private"] == pv["private"] and d["intent"] == "slides"
        assert "```slides" in d["answer"]
        # the chip works with any question, and in the general chat and the plain endpoint
        d = _ask(c, "what did I get done?", weeks=[WEEK], weeks_ok=True)
        assert "KOOKABURRA" in fb.prompts[-1] and d["week"]["used"][0]["lines"] > 0
        d = _ask(c, "what did I get done?", url="/api/general/stream", weeks=[WEEK], weeks_ok=True)
        assert "KOOKABURRA" in fb.prompts[-1]
        _clean(fb.prompts[-1].split("QUESTION:")[-1], ids)
        r = c.post("/api/chat", json={"question": "what did I get done?", "weeks": [WEEK], "weeks_ok": True})
        assert r.status_code == 200 and "KOOKABURRA" in fb.prompts[-1] and r.json()["week"]["private"] >= 10
        # a week that does not exist, and more than eight, are not an error
        d = _ask(c, "status", weeks=["2026-W54", "nope"], weeks_ok=True)
        assert "WORK LOG" not in fb.prompts[-1]
        # "Don't ask again": now words alone attach the week, but only when slides are made
        assert c.put("/api/weeks/settings", json={"hosted_ok": True}).json()["hosted_ok"] is True
        d = _ask(c, "Make my status slides for this week", make="slides")
        assert "WORK LOG, week of 7 to 13 Dec 2026" in fb.prompts[-1] and d["week"]["used"][0]["week"] == WEEK
        d = _ask(c, "slides for the weekly meeting covering the last 2 weeks", make="slides")
        assert "week of 30 Nov to 6 Dec 2026" not in fb.prompts[-1]   # an empty week adds nothing
        assert "week of 7 to 13 Dec 2026" in fb.prompts[-1]
        d = _ask(c, "what did I do this week?")
        assert "WORK LOG" not in fb.prompts[-1] and "week" not in d
        d = _ask(c, "Make slides about the breathing mode", make="slides")
        assert "WORK LOG" not in fb.prompts[-1]
        # no prompt of this whole test held a canary after the question, and the send log names no private item
        for p in fb.prompts:
            _clean(p.split("QUESTION:")[-1], ids)
        log = c.get("/api/privacy/log").json()
        assert log["entries"] and all(not x["private_items"] for x in log["entries"])
        for x in log["entries"]:
            assert not {ids["secret"], ids["draft"], ids["hl"]} & set(x["items"])
        _clean(json.dumps(log), ids)
        # the option off: nothing goes, even with the chip and the choice set
        c.put("/api/weeks/settings", json={"on": False})
        d = _ask(c, "Make my status slides for this week", make="slides", weeks=[WEEK], weeks_ok=True)
        assert "WORK LOG" not in fb.prompts[-1] and "week" not in d
    finally:
        from research_brain import agents
        agents.unregister(fb.id)


def test_add_to_this_week_is_stored_and_calls_no_agent(server, monkeypatch):  # noqa: F811
    srv, c = server
    weeks = _clock(monkeypatch, 2026, 12, 9, 12, 0)
    weeks.save_settings(on=True)
    fb = _use(srv, FakeBackend(script=["An answer."] * 4))
    try:
        d = _ask(c, "add to this week: we moved the probe 2 mm")
        assert d["week"]["added"]["week"] == WEEK and d["no_ai"] is True
        d = _ask(c, "Add to last week, the order arrived", url="/api/general/stream")
        assert d["week"]["added"]["week"] == "2026-W49"
        r = c.post("/api/chat", json={"question": "add to this week: and again"}).json()
        assert r["week"]["added"]["label"] == "Week of 7 Dec"
        assert fb.prompts == []
        assert [x["text"] for x in weeks.load(WEEK)["entries"]] == ["we moved the probe 2 mm", "and again"]
        assert not (Path(srv.store.root) / "state" / "weeks" / "activity.jsonl").exists()  # not a question asked
        # Undo is deleting the entry
        eid = r["week"]["added"]["id"]
        assert c.delete(f"/api/weeks/{WEEK}/entries/{eid}").status_code == 200
        assert c.get("/api/privacy/log").json()["entries"] == []
        # with the option off it is a question like any other
        weeks.save_settings(on=False)
        c.post("/api/notes", json={"type": "paper", "title": "Hall thruster oscillations", "abstract": "Breathing mode."})
        d = _ask(c, "add to this week: something")
        assert "week" not in d and len(fb.prompts) == 1
    finally:
        from research_brain import agents
        agents.unregister(fb.id)


def test_nothing_of_a_week_is_in_a_reading_list_export_or_sent_in_the_background(server, monkeypatch):  # noqa: F811
    srv, c = server
    weeks, ids, e = _week(srv, c, monkeypatch)
    fb = _use(srv, FakeBackend(script=["An answer."] * 4))
    try:
        # opening, editing and listing the weeks calls no AI
        c.get("/api/weeks"), c.get(f"/api/weeks/{WEEK}"), c.get(f"/api/weeks/{WEEK}/markdown")
        c.get("/api/weeks/preview", params={"weeks": WEEK})
        assert fb.prompts == [] and c.get("/api/privacy/log").json()["entries"] == []
        out = c.post("/api/export", json={"ids": None}).json()
        text = "".join(p.read_text(encoding="utf-8", errors="replace") for p in Path(out["path"]).rglob("*") if p.is_file())
        for w in ("KOOKABURRA", "AXOLOTL", "salary", "heron committee", "how does the breathing mode scale"):
            assert w not in text, w
    finally:
        from research_brain import agents
        agents.unregister(fb.id)
