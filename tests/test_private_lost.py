"""A private item whose file goes away outside the app: nobody can tell a loss from a deletion, so its words stay out of
what is sent until it is back or you say that you deleted it. The fixture and the recording AI are tests/test_privacy.py's."""
from __future__ import annotations

import json
import os
import shutil
import time

import pytest
from test_privacy import FakeBackend, _use, server  # noqa: F401  (server is a fixture)

IDEA = "Pulse the anode at half the breathing mode so that the quokka plume locks to the drive and stays narrow for hours"
OTHER = "Coat the channel wall with wolverine carbide because sputtering then falls below what any magnet topology has reached"

SECOND = "Something else entirely: marmot colonies hibernate underneath granite boulders throughout Himalayan winters without drinking or eating anything"


def _add(c, **fields) -> str:
    return c.post("/api/notes", json={"type": "note", "title": "Quokka drive", "body": IDEA, **fields}).json()["id"]


def _restart(srv, monkeypatch):
    """The library opened again, with what this run knew in memory forgotten."""
    from research_brain.store import Store
    monkeypatch.setattr(srv.privacy, "RECHECK_SECONDS", 0.0)
    store = Store(srv.store.root)
    srv.store.meta = store.meta
    srv.store.layout = store.layout
    store.meta.store = srv.store
    srv.privacy.configure(srv.store)


def _sent(srv, c, text: str) -> bool:
    fb = _use(srv, FakeBackend())
    r = c.post("/api/general/stream", json={"question": f"What do you make of this: {text}?"})
    assert r.status_code == 200 or "private notes" in r.text
    return bool(fb.prompts)


@pytest.mark.parametrize("running", [True, False])
def test_the_words_of_a_private_note_whose_file_is_gone_stay_out(server, monkeypatch, running):  # noqa: F811
    srv, c = server
    monkeypatch.setattr(srv.privacy, "RECHECK_SECONDS", 0.0)
    nid = _add(c)
    shared = _add(c, title="Shared", body=OTHER, private=False)
    assert not _sent(srv, c, IDEA) and _sent(srv, c, OTHER)
    f = srv.store.note_path(nid)
    raw = f.read_bytes()
    srv.store.note_path(shared).unlink()
    f.unlink()
    if not running:
        _restart(srv, monkeypatch)
    for _ in range(2):  # as it goes, and after the next start
        assert not _sent(srv, c, IDEA), "its words went along"
        assert _sent(srv, c, OTHER), "a shareable one was not private before"
        _restart(srv, monkeypatch)
    with pytest.raises(srv.privacy.PrivacyError, match="“Quokka drive” is gone from your library. If you deleted it yourself"):
        srv.privacy.guard_prompt(IDEA, None)
    kept = (srv.store.root / "state" / "private_lost.json").read_text(encoding="utf-8").lower()
    assert "breathing" not in kept and "narrow" not in kept, "the text itself is not kept"
    assert [x["id"] for x in c.get("/api/privacy").json()["lost"]] == [nid]
    [told] = [n for n in c.get("/api/status").json()["told"] if "gone from your library" in n["text"]]
    assert "“Quokka drive”" in told["text"] and told["id"] in [n["id"] for n in c.get("/api/status").json()["told"]]
    # a new note of the same name doesn't end it
    again = _add(c, body=SECOND)
    assert again == nid and not _sent(srv, c, IDEA)
    srv.store.note_path(nid).unlink()
    _restart(srv, monkeypatch)
    assert not _sent(srv, c, IDEA) and not _sent(srv, c, SECOND), "nor does losing that one too"
    # it is back: it has its own lock again
    f.write_bytes(raw)
    _restart(srv, monkeypatch)
    [left] = c.get("/api/privacy").json()["lost"]
    assert not _sent(srv, c, IDEA) and not _sent(srv, c, SECOND)
    assert c.post("/api/privacy/let-go", json={"ids": [left["id"]]}).json()["lost"] == []
    c.post(f"/api/notes/{nid}/privacy", json={"private": False})
    assert _sent(srv, c, IDEA)


def test_you_can_say_that_you_deleted_it(server, monkeypatch):  # noqa: F811
    srv, c = server
    nid, other = _add(c), _add(c, title="Wolverine wall", body=OTHER)
    for i in (nid, other):
        srv.store.note_path(i).unlink()
    _restart(srv, monkeypatch)
    assert len(c.get("/api/privacy").json()["lost"]) == 2
    assert [x["id"] for x in c.post("/api/privacy/let-go", json={"ids": [nid]}).json()["lost"]] == [other]
    for _ in range(2):
        assert _sent(srv, c, IDEA) and not _sent(srv, c, OTHER)
        assert srv.privacy.scrub(f"See [[{nid}]].") == "See [[a private note]].", "its name stays out"
        _restart(srv, monkeypatch)


def test_a_file_that_comes_back_in_the_place_of_another_of_its_name_ends_it(server, monkeypatch):  # noqa: F811
    srv, c = server
    nid = _add(c)
    f = srv.store.note_path(nid)
    raw = f.read_bytes()
    f.unlink()
    _restart(srv, monkeypatch)
    assert _add(c, body=SECOND) == nid
    srv.store.note_path(nid).write_bytes(raw)
    _restart(srv, monkeypatch)
    assert not _sent(srv, c, IDEA) and c.get("/api/privacy").json()["lost"] == []


@pytest.mark.parametrize("noticed", ["here", "by another program", "after a crash"])
def test_a_private_note_deleted_in_the_app_holds_nothing_back(server, monkeypatch, noticed):  # noqa: F811
    """The index may find the file gone before, or without, being told of the deletion."""
    srv, c = server
    monkeypatch.setattr(srv.privacy, "RECHECK_SECONDS", 0.0)
    nid = _add(c)
    assert not _sent(srv, c, IDEA)
    if noticed != "here":
        from research_brain.store import Store
        index = srv.store.root / ".index"
        known = srv.store.root.parent / "index as it was"
        srv.store.meta.conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        shutil.copytree(index, known)
        second = Store(srv.store.root) if noticed == "by another program" else None
        c.delete(f"/api/notes/{nid}")
        if second:
            second.all()
        else:
            shutil.copy(known / "meta.sqlite", index / "meta.sqlite")
            _restart(srv, monkeypatch)
    else:
        c.delete(f"/api/notes/{nid}")
    assert c.get("/api/privacy").json()["lost"] == [] and _sent(srv, c, IDEA)


def test_a_file_renamed_while_the_app_is_closed_is_not_gone(server, monkeypatch):  # noqa: F811
    """A note written in another program has no id in it: it is known by its file's name."""
    srv, c = server
    f = srv.store.notes_dir / "Quokka drive.md"
    f.write_text(f"{IDEA}\n", encoding="utf-8")
    _restart(srv, monkeypatch)
    assert not _sent(srv, c, IDEA)
    os.rename(f, f.with_name("Plume drive.md"))
    _restart(srv, monkeypatch)
    assert not _sent(srv, c, IDEA) and c.get("/api/privacy").json()["lost"] == []


def test_what_was_read_from_a_lost_private_paper_stays_out_and_a_quote_of_a_shared_one_does_not(server, monkeypatch):  # noqa: F811
    srv, c = server
    paper = _add(c, type="paper", title="Locked", body="", private=True)
    srv.store.text_path(paper).write_text(f"[[page 1]]\n{IDEA}\n", encoding="utf-8")
    shared = _add(c, type="paper", title="Shared", body="")
    srv.store.text_path(shared).write_text(f"[[page 1]]\n{OTHER}\n{IDEA}\n", encoding="utf-8")
    note = _add(c, title="On it", body=f"See [[{shared}]]: {OTHER}")
    _restart(srv, monkeypatch)
    for i in (paper, note):
        srv.store.note_path(i).unlink()
    _restart(srv, monkeypatch)
    assert srv.privacy.find_leaks(OTHER) == [], "the shareable paper says it"
    assert srv.privacy.find_leaks(IDEA) == [paper], "also when a shareable copy of it is there"


def test_a_loss_that_cannot_be_written_down_keeps_the_note_in_the_index(server, monkeypatch):  # noqa: F811
    srv, c = server
    from research_brain import paths
    monkeypatch.setattr(srv.privacy, "RECHECK_SECONDS", 0.0)
    nid = _add(c)
    write = paths.write_json_atomic

    def full(p, data, *a, **kw):
        if p.name == "private_lost.json":
            raise OSError(28, "No space left on device")
        return write(p, data, *a, **kw)
    monkeypatch.setattr(paths, "write_json_atomic", full)
    srv.store.note_path(nid).unlink()
    assert not _sent(srv, c, IDEA)
    monkeypatch.setattr(paths, "write_json_atomic", write)
    assert not _sent(srv, c, IDEA)
    assert list(json.loads((srv.store.root / "state" / "private_lost.json").read_text(encoding="utf-8"))) == [nid]
    _restart(srv, monkeypatch)
    assert not _sent(srv, c, IDEA)


MORE = "Meanwhile the pelican cathode keeps its emission steady because xenon reaches every pore before barium has left the tungsten matrix"


def _by_hand(srv, name: str, text: str):
    f = srv.store.notes_dir / f"{name}.md"
    f.write_text(f"{text}\n", encoding="utf-8")
    srv.store.meta.sync(force=True)
    return f


def _lost(c) -> list[tuple]:
    return [(x["title"], x["part"]) for x in c.get("/api/privacy").json()["lost"]]


@pytest.mark.parametrize("warm", [True, False])
def test_a_rename_seen_in_two_steps_is_no_loss(server, monkeypatch, warm):  # noqa: F811
    """The new name is there, and seen, before the old one goes: what some sync programs do."""
    srv, c = server
    monkeypatch.setattr(srv.privacy, "RECHECK_SECONDS", 0.0)
    old = _by_hand(srv, "Wall", OTHER)
    _by_hand(srv, "Coating", OTHER)
    assert not _sent(srv, c, OTHER)
    if not warm:
        _restart(srv, monkeypatch)
        srv.privacy._item_cache.clear()
    old.unlink()
    assert not _sent(srv, c, OTHER) and _lost(c) == [], "the other one has its words, and its lock"
    c.post("/api/notes/coating/privacy", json={"private": False})
    assert _sent(srv, c, OTHER), "you said that it may be sent"


@pytest.mark.parametrize("front, body, released", [
    ("private: false", OTHER, True),                           # the same note, which you marked shareable before the old name went
    ("private: false", f"{OTHER}\n\n{SECOND}\n\n{MORE}", False),  # a longer text of yours that quotes it
    ("private: false", OTHER[:90], False),                     # one that quotes a part
    ("type: paper", OTHER, False),                             # shareable, but nobody said so of this one
])
def test_a_shareable_note_ends_it_only_when_you_shared_the_same_text(server, monkeypatch, front, body, released):  # noqa: F811
    srv, c = server
    monkeypatch.setattr(srv.privacy, "RECHECK_SECONDS", 0.0)
    old = _by_hand(srv, "Wall", OTHER)
    _by_hand(srv, "Coating", f"---\n{front}\n---\n{body}")
    assert not _sent(srv, c, OTHER)
    old.unlink()
    assert _sent(srv, c, OTHER) is released and _lost(c) == ([] if released else [("wall", False)])


def test_what_did_not_come_back_with_an_older_copy_stays_out(server, monkeypatch):  # noqa: F811
    srv, c = server
    monkeypatch.setattr(srv.privacy, "RECHECK_SECONDS", 0.0)
    nid = _add(c, body=f"{IDEA}\n\n{OTHER}")
    f = srv.store.note_path(nid)
    early = f.read_bytes()
    c.put(f"/api/notes/{nid}", json={"body": f"{IDEA}\n\n{OTHER}\n\n{SECOND}"})
    f = srv.store.note_path(nid)
    full = f.read_bytes()
    f.unlink()
    assert not _sent(srv, c, SECOND)
    f.write_bytes(early)
    for _ in range(2):
        assert not _sent(srv, c, SECOND) and not _sent(srv, c, OTHER) and _lost(c) == [("Quokka drive", True)]
        _restart(srv, monkeypatch)
    with pytest.raises(srv.privacy.PrivacyError, match="Part of what “Quokka drive” said is missing from its file"):
        srv.privacy.guard_prompt(SECOND, None)
    assert any("Part of what this private item said" in n["text"] for n in c.get("/api/status").json()["told"])
    f.write_bytes(full)
    srv.store.meta.sync(force=True)
    assert _lost(c) == [] and not _sent(srv, c, SECOND), "all of it is back"
    f.unlink()
    srv.store.meta.sync(force=True)
    f.write_bytes(early)
    srv.store.meta.sync(force=True)
    assert c.post("/api/privacy/let-go", json={"ids": [nid]}).json()["lost"] == []
    assert _sent(srv, c, SECOND) and not _sent(srv, c, OTHER), "you took it out; the rest has its lock"


def test_a_note_that_has_a_part_of_a_lost_one_does_not_stand_in_for_it(server, monkeypatch):  # noqa: F811
    srv, c = server
    monkeypatch.setattr(srv.privacy, "RECHECK_SECONDS", 0.0)
    old = _by_hand(srv, "Wall", f"{OTHER}\n\n{IDEA}\n\n{SECOND}")
    _by_hand(srv, "Coating", f"{OTHER}\n\n{IDEA}")
    assert not _sent(srv, c, SECOND)
    old.unlink()
    assert not _sent(srv, c, SECOND) and _lost(c) == [("wall", False)]
    [told] = [n["text"] for n in c.get("/api/status").json()["told"] if "“wall”" in n["text"]]
    assert "is gone from your library" in told and "copy" not in told, "nothing took its place"
    c.post("/api/notes/coating/privacy", json={"private": False})
    with pytest.raises(srv.privacy.PrivacyError, match="The file of “wall” is gone .* say so in Settings"):
        srv.privacy.guard_prompt(OTHER, None)
    assert not _sent(srv, c, SECOND)
    c.post("/api/privacy/let-go", json={"ids": ["wall"]})
    assert _sent(srv, c, OTHER) and _sent(srv, c, SECOND)


def _rewrite(srv, c, nid: str, how: str) -> None:
    if how == "deleted in the app":
        c.delete(f"/api/notes/{nid}")
    elif how == "rewritten in the app":
        c.put(f"/api/notes/{nid}", json={"body": MORE})
    else:
        f = srv.store.note_path(nid)
        f.write_text(f.read_text(encoding="utf-8").replace(OTHER, MORE), encoding="utf-8")
        srv.store.meta.sync(force=True)


@pytest.mark.parametrize("restart", [False, True])
@pytest.mark.parametrize("more", ["", SECOND])
@pytest.mark.parametrize("how", ["deleted in the app", "rewritten in the app", "rewritten in an editor"])
def test_a_lost_note_stays_held_when_its_double_goes_too(server, monkeypatch, how, more, restart):  # noqa: F811
    srv, c = server
    monkeypatch.setattr(srv.privacy, "RECHECK_SECONDS", 0.0)
    first, double = _add(c, title="Drive", body=f"{OTHER}\n\n{more}"), _add(c, title="Drive (copy)", body=OTHER)
    srv.store.note_path(first).unlink()
    assert not _sent(srv, c, OTHER) and _lost(c) == ([("Drive", False)] if more else []), "nothing is missing while the double has it all"
    if restart:
        _restart(srv, monkeypatch)
    _rewrite(srv, c, double, how)
    for _ in range(2):
        assert not _sent(srv, c, OTHER) and _lost(c) == [("Drive", False)]
        assert len([n for n in c.get("/api/status").json()["told"] if "“Drive”" in n["text"]]) == 1
        _restart(srv, monkeypatch)
    c.post("/api/privacy/let-go", json={"ids": [first]})
    assert _sent(srv, c, OTHER)


@pytest.mark.parametrize("looks", [1, 2])
@pytest.mark.parametrize("own_id", [True, False])
@pytest.mark.parametrize("order", ["before", "after"])
def test_two_notes_merged_outside_the_app_are_one_note(server, monkeypatch, own_id, looks, order):  # noqa: F811
    srv, c = server
    monkeypatch.setattr(srv.privacy, "RECHECK_SECONDS", 0.0)
    texts = {"Wall": OTHER, "Plan": IDEA}
    for name, text in texts.items():
        _by_hand(srv, name, (f"---\nid: {name.lower()}\ntitle: The {name.lower()} of the thruster\n---\n" if own_id else "") + text)
    srv.store.note_path("wall").unlink()
    if looks == 2:
        srv.store.meta.sync(force=True)
    f = srv.store.note_path("plan")
    f.write_text(f.read_text(encoding="utf-8").replace(IDEA, f"{IDEA}\n\n{OTHER}" if order == "after" else f"{OTHER}\n\n{IDEA}"), encoding="utf-8")
    srv.store.meta.sync(force=True)
    assert not _sent(srv, c, OTHER) and _lost(c) == []
    _restart(srv, monkeypatch)
    c.post("/api/notes/plan/privacy", json={"private": False})
    assert _sent(srv, c, OTHER) and _sent(srv, c, IDEA), "you said that this note may be sent"


def test_a_copy_that_grew_may_be_sent_once_you_share_it(server, monkeypatch):  # noqa: F811
    srv, c = server
    monkeypatch.setattr(srv.privacy, "RECHECK_SECONDS", 0.0)
    first = _add(c, body=OTHER)
    copy = _add(c, title="Quokka drive, newer", body=OTHER)
    srv.store.note_path(first).unlink()
    srv.store.meta.sync(force=True)
    c.put(f"/api/notes/{copy}", json={"body": f"{OTHER}\n\n{SECOND}"})
    assert _lost(c) == []
    c.post(f"/api/notes/{copy}/privacy", json={"private": False})
    assert _sent(srv, c, OTHER) and _sent(srv, c, SECOND) and _lost(c) == []


def _damage(f, how: str) -> None:
    if how == "missing":
        f.unlink()
    else:
        f.write_text("" if how == "empty" else f.read_text(encoding="utf-8")[:-40], encoding="utf-8")


def _told_of_the_list(c) -> list[str]:
    return [n["text"] for n in c.get("/api/status").json()["told"] if "private_lost.json, in the folder" in n["text"]]


@pytest.mark.parametrize("how", ["missing", "empty", "cut short"])
@pytest.mark.parametrize("running", [True, False])
def test_a_lost_note_stays_held_when_the_list_of_them_goes(server, monkeypatch, how, running):  # noqa: F811
    srv, c = server
    monkeypatch.setattr(srv.privacy, "RECHECK_SECONDS", 0.0)
    nid = _add(c)
    srv.store.note_path(nid).unlink()
    assert not _sent(srv, c, IDEA)
    f = srv.store.root / "state" / "private_lost.json"
    _damage(f, how)
    if not running:
        _forget(srv, monkeypatch)
    assert not _sent(srv, c, IDEA) and _lost(c) == [("Quokka drive", False)] and _told_of_the_list(c) == []
    assert nid in json.loads(f.read_text(encoding="utf-8"))


def _forget(srv, monkeypatch):
    """As _restart, with what was read of the list forgotten as well."""
    monkeypatch.setattr(srv.privacy, "_lost_read", ((), {}, None, None))
    _restart(srv, monkeypatch)


@pytest.mark.parametrize("how", ["missing", "empty", "cut short"])
def test_you_are_told_when_the_list_and_its_copy_are_gone(server, monkeypatch, how):  # noqa: F811
    srv, c = server
    monkeypatch.setattr(srv.privacy, "RECHECK_SECONDS", 0.0)
    f, copy = srv.store.root / "state" / "private_lost.json", srv.store.root / ".index" / "private_lost.json"
    assert _sent(srv, c, SECOND) and _told_of_the_list(c) == [] and not f.exists(), "there never was one"
    for title, body in (("Wall", OTHER), ("Quokka drive", IDEA)):
        nid = _add(c, title=title, body=body)
        srv.store.note_path(nid).unlink()
        assert not _sent(srv, c, body)
    _damage(f, how)
    copy.unlink(missing_ok=True)
    _forget(srv, monkeypatch)
    assert len(_told_of_the_list(c)) == 1 and c.get("/api/privacy").json()["lost_unknown"] is True
    assert _sent(srv, c, OTHER), "no part of a damaged list counts"
    nid = _add(c, title="Another", body=MORE)
    srv.store.note_path(nid).unlink()
    for _ in range(2):
        assert not _sent(srv, c, MORE) and len(_told_of_the_list(c)) == 1, "a new list doesn't hide that the old one went"
        _forget(srv, monkeypatch)
    assert c.post("/api/privacy/let-go", json={"ids": ["?"]}).json()["lost_unknown"] is False
    for _ in range(2):
        assert _told_of_the_list(c) == []
        _forget(srv, monkeypatch)


def _second_computer(srv, tmp_path, whole_seconds: bool = False):
    """A copy of the library as a sync program makes it: without .index, and maybe with times to the second."""
    there = tmp_path / "second" / "vault"
    _sync(srv.store.root, there, whole_seconds)
    return there


def _sync(a, b, whole_seconds: bool = False) -> None:
    files = {p.relative_to(a) for p in a.rglob("*") if p.is_file() and p.relative_to(a).parts[0] != ".index" and p.name != "library.json" and p.suffix != ".tmp"}
    for r in files:
        if not (b / r).exists() or (b / r).read_bytes() != (a / r).read_bytes():
            (b / r).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(a / r, b / r)
            if whole_seconds:
                os.utime(b / r, (int((a / r).stat().st_mtime),) * 2)
    for p in [p for p in b.rglob("*") if p.is_file()]:
        if p.relative_to(b).parts[0] != ".index" and p.name != "library.json" and p.relative_to(b) not in files:
            p.unlink()


def _open(srv, monkeypatch, root):
    from research_brain.store import Store
    monkeypatch.setattr(srv.privacy, "RECHECK_SECONDS", 0.0)
    monkeypatch.setattr(srv.privacy, "_lost_read", ((), {}, None, None))
    store = Store(root)
    srv.privacy.configure(store)
    store.meta.sync(force=True)
    srv.privacy.refresh()
    return store


@pytest.fixture
def two(server, monkeypatch, tmp_path):  # noqa: F811
    srv, c = server
    yield srv, c, lambda root: _open(srv, monkeypatch, root)
    srv.privacy.configure(srv.store)


@pytest.mark.parametrize("whole_seconds", [True, False])
def test_what_you_delete_in_the_app_is_not_lost_on_your_other_computer(two, tmp_path, whole_seconds):
    srv, c, opened = two
    nid = _add(c)
    there = _second_computer(srv, tmp_path, whole_seconds)
    opened(there).delete(nid)
    _sync(there, srv.store.root, whole_seconds)
    opened(srv.store.root)
    assert srv.privacy.lost_items() == [] and srv.privacy.find_leaks(IDEA) == []


def test_what_you_let_go_stays_so_on_your_other_computer_until_it_is_back(two, tmp_path):
    srv, c, opened = two
    nid = _add(c)
    there = _second_computer(srv, tmp_path)
    opened(there)
    opened(srv.store.root)
    f = srv.store.note_path(nid)
    raw = f.read_bytes()
    f.unlink()
    opened(srv.store.root)
    assert [x["id"] for x in srv.privacy.lost_items()] == [nid]
    srv.privacy.let_go([nid])
    _sync(srv.store.root, there)
    opened(there)
    assert srv.privacy.lost_items() == [] and srv.privacy.find_leaks(IDEA) == []
    for root in (there, srv.store.root):
        store = opened(root)
        g = store.notes_dir / f.name
        g.write_bytes(raw)
        store.meta.sync(force=True)
        g.unlink()
        store.meta.sync(force=True)
        srv.privacy.refresh()
        assert srv.privacy.find_leaks(IDEA), "it was back, private, and is lost again"


def test_losses_are_not_forgotten_when_the_other_computers_list_wins(two, tmp_path):
    srv, c, opened = two
    one, other = _add(c), _add(c, title="Wall", body=OTHER)
    there = _second_computer(srv, tmp_path)
    opened(there).note_path(other).unlink()
    opened(there)
    here = opened(srv.store.root)
    here.note_path(one).unlink()
    opened(srv.store.root)
    here.note_path(other).unlink()
    shutil.copy2(there / "state" / "private_lost.json", srv.store.root / "state" / "private_lost.json")
    opened(srv.store.root)
    assert {x["id"] for x in srv.privacy.lost_items()} == {one, other}
    assert srv.privacy.find_leaks(IDEA) and srv.privacy.find_leaks(OTHER)


@pytest.mark.skipif(not hasattr(time, "tzset"), reason="the time zone can't be changed here")
def test_the_newest_loss_is_the_newest_in_any_time_zone(server, monkeypatch):  # noqa: F811
    srv, c = server
    monkeypatch.setattr(srv.privacy, "RECHECK_SECONDS", 0.0)
    try:
        for zone, title, body in (("UTC-9", "Tokyo", OTHER), ("UTC+5", "New York", IDEA)):
            nid = _add(c, title=title, body=body)
            monkeypatch.setenv("TZ", zone)
            time.tzset()
            srv.store.note_path(nid).unlink()
            srv.store.meta.sync(force=True)
        assert [t for t, _ in _lost(c)] == ["New York", "Tokyo"]
    finally:
        monkeypatch.delenv("TZ")
        time.tzset()


def test_what_may_be_a_rename_is_told_once_the_words_are_gone(server, monkeypatch):  # noqa: F811
    """Two files without an id that say the same: one renamed in two steps, or a copy, and nobody can tell."""
    srv, c = server
    monkeypatch.setattr(srv.privacy, "RECHECK_SECONDS", 0.0)
    old, _new = _by_hand(srv, "Wall", OTHER), _by_hand(srv, "Coating", OTHER)
    old.unlink()
    srv.store.meta.sync(force=True)
    f = srv.store.notes_dir / "Coating.md"
    os.rename(f, f.with_name("Plume.md"))
    srv.store.meta.sync(force=True)
    assert not _sent(srv, c, OTHER) and _lost(c) == []
    c.delete("/api/notes/plume")
    assert not _sent(srv, c, OTHER) and _lost(c) == [("wall", False)]


def test_a_file_that_goes_while_the_library_is_read_is_not_back(server, monkeypatch):  # noqa: F811
    """The items were read, the file went, and the list of what is gone was compared with what had been read."""
    srv, c = server
    monkeypatch.setattr(srv.privacy, "RECHECK_SECONDS", 0.0)
    f, read = _by_hand(srv, "Wall", OTHER), srv.store.all
    assert not _sent(srv, c, OTHER)

    def and_it_goes():
        notes = read()
        if f.exists():
            f.unlink()
            srv.store.meta.sync(force=True)
        return notes
    monkeypatch.setattr(srv.store, "all", and_it_goes)
    srv.privacy.refresh()
    assert not f.exists()
    for _ in range(2):
        assert not _sent(srv, c, OTHER) and _lost(c) == [("wall", False)]


def test_what_came_back_before_you_let_it_go_counts_anew(server, monkeypatch):  # noqa: F811
    srv, c = server
    monkeypatch.setattr(srv.privacy, "RECHECK_SECONDS", 0.0)
    f = _by_hand(srv, "Wall", OTHER)
    for _ in range(2):
        f.unlink()
        srv.store.meta.sync(force=True)
        assert _lost(c) == [("wall", False)]
        _by_hand(srv, "Wall", OTHER)
        srv.privacy.refresh()
        srv.privacy._end_lost({"wall"})
    f.unlink()
    assert not _sent(srv, c, OTHER) and _lost(c) == [("wall", False)]


@pytest.mark.parametrize("own_id", [True, False])
def test_a_new_note_begun_from_the_old_one_is_no_rename_when_it_has_an_id(server, monkeypatch, own_id):  # noqa: F811
    srv, c = server
    monkeypatch.setattr(srv.privacy, "RECHECK_SECONDS", 0.0)
    old = _by_hand(srv, "Week 1", ("---\nid: week-1\n---\n" if own_id else "") + f"{OTHER}\n\n{IDEA}\n\n{SECOND}")
    with srv.store.meta.lock:  # (the app's own look at the folder doesn't come between the two)
        old.unlink()
        _by_hand(srv, "Week 2", ("---\nid: week-2\n---\n" if own_id else "") + f"{OTHER}\n\n{IDEA}\n\n{MORE}")
    assert _lost(c) == ([("week-1", False)] if own_id else []), "without one it may be renamed and edited"
    assert _sent(srv, c, SECOND) is not own_id


def test_many_notes_renamed_at_once_and_then_edited_are_not_lost(server, monkeypatch):  # noqa: F811
    srv, c = server
    monkeypatch.setattr(srv.privacy, "RECHECK_SECONDS", 0.0)
    monkeypatch.setattr(srv.store.meta, "MISSING_CONFIRM_S", 1000.0)
    for i in range(6):
        (srv.store.notes_dir / f"Old {i}.md").write_text(" ".join(f"{w}{i}" for w in OTHER.split()), encoding="utf-8")
    srv.store.meta.sync(force=True)
    with srv.store.meta.lock:  # (the app's own look at the folder doesn't come in between)
        for i in range(6):
            os.rename(srv.store.notes_dir / f"Old {i}.md", srv.store.notes_dir / f"New {i}.md")
        srv.store.meta.sync(force=True)
    assert {"old-1", "new-1"} <= srv.store.meta.notes.keys(), "looked at again before they count as gone"
    monkeypatch.setattr(srv.store.meta, "MISSING_CONFIRM_S", 0.0)
    srv.store.meta.sync(force=True)
    assert "old-1" not in srv.store.meta.notes and _lost(c) == []
    _by_hand(srv, "New 1", SECOND)
    assert _lost(c) == []


def test_many_lost_notes_do_not_slow_the_app(server, monkeypatch):  # noqa: F811
    import random
    srv, c = server
    P, rnd = srv.privacy, random.Random(3)
    monkeypatch.setattr(P, "RECHECK_SECONDS", 0.0)
    vocabulary = ["".join(rnd.choices("abcdefghijk", k=7)) for _ in range(20000)]
    texts = [" ".join(rnd.choices(vocabulary, k=1000)) for _ in range(300)]
    of = [{"id": f"n-{i}", "type": "note", "title": f"N {i}", "body": t} for i, t in enumerate(texts)]
    assert P.files_changed(srv.store, of, [], {n["id"]: n for n in of}, {}) == set()
    P.refresh()
    assert P.find_leaks(" ".join(texts[7].split()[100:140])) == ["n-7"]
    took = []
    for i in range(5):
        srv.store.create({"type": "note", "title": f"Another {i}", "body": "x"})
        began = time.process_time()
        assert P.find_leaks("hello") == []
        took.append(time.process_time() - began)
    assert min(took) < 0.1, "what was lost is read again at each change"   # (0.4 s before)


@pytest.mark.parametrize("how", ["by hand", "in the app"])
@pytest.mark.parametrize("looked", [True, False])
def test_what_you_let_go_counts_anew_once_the_whole_file_was_back(server, monkeypatch, how, looked):  # noqa: F811
    srv, c = server
    monkeypatch.setattr(srv.privacy, "RECHECK_SECONDS", 0.0)
    nid = _add(c, body=f"{IDEA}\n\n{OTHER}")
    f = srv.store.note_path(nid)
    full = f.read_text(encoding="utf-8")
    f.unlink()
    assert not _sent(srv, c, OTHER)
    f.write_text(full.replace(OTHER, ""), encoding="utf-8")
    assert _lost(c) == [("Quokka drive", True)]
    c.post("/api/privacy/let-go", json={"ids": [nid]})
    assert _sent(srv, c, OTHER) and not _sent(srv, c, IDEA)
    if how == "by hand":
        f.write_text(full, encoding="utf-8")
        srv.store.meta.sync(force=True)
    else:
        srv.store.update(nid, {"body": f"{IDEA}\n\n{OTHER}"})
    if looked:
        assert not _sent(srv, c, OTHER) and _lost(c) == []
    f.unlink()
    srv.store.meta.sync(force=True)
    for _ in range(2):
        assert not _sent(srv, c, OTHER) and not _sent(srv, c, IDEA) and _lost(c) == [("Quokka drive", False)]
        _restart(srv, monkeypatch)


@pytest.mark.parametrize("there_is", ["still there", "there again"])
def test_a_file_on_one_computer_ends_no_loss_on_the_other(two, tmp_path, there_is):
    srv, c, opened = two
    nid = _add(c)
    there, here = _second_computer(srv, tmp_path), srv.store.root
    lists = [root / "state" / "private_lost.json" for root in (here, there)]
    f = opened(there).note_path(nid)
    raw = f.read_bytes()
    opened(here).note_path(nid).unlink()
    opened(here)
    if there_is == "there again":
        f.unlink()
        opened(there)
        f.write_bytes(raw)
    shutil.copy2(*lists)
    opened(there)
    assert srv.privacy.lost_items() == [] and srv.privacy.find_leaks(IDEA), "here it has its own lock"
    shutil.copy2(*reversed(lists))
    for _ in range(2):
        opened(here)
        assert [x["id"] for x in srv.privacy.lost_items()] == [nid] and srv.privacy.find_leaks(IDEA)
    f.unlink()
    opened(there)
    assert [x["id"] for x in srv.privacy.lost_items()] == [nid] and srv.privacy.find_leaks(IDEA)


@pytest.mark.parametrize("where", ["state", ".index", "both"])
@pytest.mark.parametrize("text", ["[1]", '{"a": 5}', '{"a": {"words": null}}', '{"a": {"title": 5, "words": "AAAAAAAAAAA="}}', '{"a": {"in": 5, "words": ""}}'])
def test_a_list_that_holds_something_else_is_a_damaged_one(server, monkeypatch, where, text):  # noqa: F811
    srv, c = server
    monkeypatch.setattr(srv.privacy, "RECHECK_SECONDS", 0.0)
    nid = _add(c)
    srv.store.note_path(nid).unlink()
    assert not _sent(srv, c, IDEA)
    for folder in ("state", ".index") if where == "both" else (where,):
        (srv.store.root / folder / "private_lost.json").write_text(text, encoding="utf-8")
    for _ in range(2):
        _forget(srv, monkeypatch)
        assert _sent(srv, c, SECOND), "the rest goes on"
        assert _sent(srv, c, IDEA) is (where == "both") and len(_told_of_the_list(c)) == (where == "both")
        assert _lost(c) == ([] if where == "both" else [("Quokka drive", False)])
    if where == ".index":
        return
    f = srv.store.root / "state" / "private_lost.json"
    assert f.read_text(encoding="utf-8") == text, "it is left as it is, and you are told"
    assert len([n for n in c.get("/api/status").json()["told"] if str(f) in n["text"]]) == 1
    another = _add(c, title="Wall", body=OTHER)
    srv.store.note_path(another).unlink()
    assert not _sent(srv, c, OTHER)
    r = c.post("/api/privacy/let-go", json={"ids": [nid, "?"]})
    assert r.status_code == 409 and "move it somewhere else" in r.json()["detail"]
    f.unlink()
    assert not _sent(srv, c, OTHER) and ("Wall", False) in _lost(c)
    assert c.post("/api/privacy/let-go", json={"ids": [nid, "?"]}).json()["lost_unknown"] is False and _sent(srv, c, IDEA)


def test_a_long_damaged_list_does_not_hold_up_the_start(server, monkeypatch):  # noqa: F811
    srv, c = server
    (srv.store.root / "state" / "private_lost.json").write_text('{"a": {"words": "' + '\\"' * 60_000, encoding="utf-8")
    began = time.process_time()
    _forget(srv, monkeypatch)
    assert srv.privacy.lost_unknown() and time.process_time() - began < 1


@pytest.mark.parametrize("fields", [{"summary": OTHER, "body": "{}"}, {"summary": "{}", "body": OTHER}])
def test_a_short_part_counts_when_another_note_has_the_rest(server, monkeypatch, fields):  # noqa: F811
    srv, c = server
    monkeypatch.setattr(srv.privacy, "RECHECK_SECONDS", 0.0)
    short = "the reviewer is secretly professor marmotson"
    first = _add(c, **{k: v.format(short) for k, v in fields.items()})
    rest = _add(c, title="The rest", **{k: v.format("ok") for k, v in fields.items()})
    both = " ".join(v.format(short) for v in fields.values())
    srv.store.note_path(first).unlink()
    assert not _sent(srv, c, both) and _lost(c) == [("Quokka drive", False)]
    c.post(f"/api/notes/{rest}/privacy", json={"private": False})
    assert not _sent(srv, c, both) and _lost(c) == [("Quokka drive", False)]


@pytest.mark.parametrize("restart", [False, True])
def test_the_words_stay_out_when_the_lost_note_was_the_only_private_one(server, monkeypatch, restart):  # noqa: F811
    srv, c = server
    monkeypatch.setattr(srv.privacy, "RECHECK_SECONDS", 0.0)
    srv.privacy.save_settings(private_by_default=[])
    nid = _add(c, body=IDEA + "\n\n" + OTHER, private=True)
    f = srv.store.note_path(nid)
    f.unlink()
    assert not _sent(srv, c, OTHER)
    _by_hand(srv, f.stem, f"---\nid: {nid}\ntype: note\ntitle: Quokka drive\nprivate: false\n---\n{IDEA}\n")
    if restart:
        _restart(srv, monkeypatch)
    assert not _sent(srv, c, OTHER) and _sent(srv, c, SECOND)
    assert _lost(c) == [("Quokka drive", True)]


def test_a_part_is_said_to_be_missing_also_beside_a_shareable_item(server, monkeypatch):  # noqa: F811
    srv, c = server
    monkeypatch.setattr(srv.privacy, "RECHECK_SECONDS", 0.0)
    _add(c, title="Shared", body=SECOND, private=False)
    nid = _add(c, body=IDEA + "\n\n" + OTHER)
    f = srv.store.note_path(nid)
    f.unlink()
    assert _lost(c) == [("Quokka drive", False)]
    _by_hand(srv, f.stem, f"---\nid: {nid}\ntype: note\ntitle: Quokka drive\n---\n{IDEA}\n")
    assert _lost(c) == [("Quokka drive", True)]
    with pytest.raises(srv.privacy.PrivacyError, match="[Pp]art of what"):
        srv.privacy.guard_prompt(OTHER, None)


@pytest.mark.parametrize("edited", [False, True])
@pytest.mark.parametrize("first", ["removal", "trash"])
def test_a_note_deleted_in_the_app_is_not_lost_once_its_trash_has_come(two, tmp_path, first, edited):
    """On the other computer the file may go before the trash comes, and the edit made just before it was deleted may not come at all."""
    srv, c, opened = two
    nid = _add(c)
    _add(c, title="Another", body=SECOND)
    there = _second_computer(srv, tmp_path)
    f = opened(there).note_path(nid)
    store = opened(srv.store.root)
    if edited:
        store.update(nid, {"body": IDEA + "\n\n" + OTHER})
    store.delete(nid)
    if first == "removal":
        f.unlink()
        opened(there)
        assert [x["id"] for x in srv.privacy.lost_items()] == [nid]
    _sync(srv.store.root, there)
    for root in (there, srv.store.root):
        opened(root)
        assert srv.privacy.lost_items() == [] and srv.privacy.find_leaks(IDEA) == []
        _sync(there, srv.store.root)
