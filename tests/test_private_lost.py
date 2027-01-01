"""A private item whose file goes away outside the app: nobody can tell a loss from a deletion, so its words stay out of
what is sent until it is back or you say that you deleted it. The fixture and the recording AI are tests/test_privacy.py's."""
from __future__ import annotations

import json
import os
import shutil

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


def test_many_lost_notes_do_not_slow_the_app(server, monkeypatch):  # noqa: F811
    import random
    import time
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
