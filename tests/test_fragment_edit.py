"""Editing and deleting a highlight (fragment): PATCH /api/fragments/{id} (note, colour), DELETE with an undo
snapshot, POST /api/fragments/restore. Used by the browser extension's card and the PDF viewer's sidebar."""
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from rb_app import load_server  # noqa: E402

URL = "https://example.org/sheath"
SEL = {"exact": "the Bohm criterion", "prefix": "In a plasma, ", "suffix": " requires"}


@pytest.fixture()
def env(tmp_path, monkeypatch):
    server = load_server(monkeypatch, tmp_path, RB_CITES_ON_IMPORT="0")
    from fastapi.testclient import TestClient
    return TestClient(server.app), server


def _clip(c):
    r = c.post("/api/clip", json={"quote": "the Bohm criterion", "url": URL, "page_title": "Sheaths", "selector": SEL})
    assert r.status_code == 201, r.text
    return r.json()["fragment"]


def test_note_and_colour_change_and_show_up_everywhere(env):
    c, _ = env
    f = _clip(c)
    assert f["color"] == ""
    r = c.patch(f"/api/fragments/{f['id']}", json={"body": "  Key condition.  ", "color": "yellow"})
    assert r.status_code == 200, r.text
    assert r.json()["body"] == "Key condition." and r.json()["color"] == "yellow"
    page = c.get("/api/fragments", params={"url": URL}).json()["fragments"]
    assert page[0]["color"] == "yellow" and page[0]["body"] == "Key condition."
    parent = c.get(f"/api/notes/{f['parent']}").json()
    assert parent["fragments"][0]["color"] == "yellow" and parent["fragments"][0]["selector"]["exact"] == SEL["exact"]
    # back to the default red; the note can be cleared
    r = c.patch(f"/api/fragments/{f['id']}", json={"color": "", "body": ""})
    assert r.json()["color"] == "" and r.json()["body"] == ""


def test_bad_colour_and_non_highlights_are_refused(env):
    c, _ = env
    f = _clip(c)
    assert c.patch(f"/api/fragments/{f['id']}", json={"color": "neon"}).status_code == 400
    assert c.patch(f"/api/fragments/{f['parent']}", json={"color": "blue"}).status_code == 400  # the page's note
    assert c.delete(f"/api/fragments/{f['parent']}").status_code == 400
    assert c.patch("/api/fragments/nope", json={"color": "blue"}).status_code == 404


def test_delete_then_undo_restores_the_same_highlight(env):
    """Undo puts the very file back: same id, private flag, tags, created time, colour, note, and its links."""
    c, server = env
    f = _clip(c)
    c.patch(f"/api/fragments/{f['id']}", json={"body": "Note", "color": "green"})
    c.post(f"/api/notes/{f['id']}/privacy", json={"private": True})
    c.put(f"/api/notes/{f['id']}", json={"tags": ["sheath"]})
    other = c.post("/api/notes", json={"type": "note", "title": "Linked thoughts"}).json()
    assert c.post(f"/api/notes/{other['id']}/link", json={"target": f["id"]}).status_code == 200
    before = c.get(f"/api/notes/{f['id']}").json()
    r = c.delete(f"/api/fragments/{f['id']}")
    assert r.status_code == 200
    token = r.json()["restore"]["token"]
    assert token
    assert c.get("/api/fragments", params={"url": URL}).json()["fragments"] == []
    assert c.get(f"/api/notes/{f['id']}").status_code == 404
    assert f["id"] not in c.get(f"/api/notes/{other['id']}").json()["links"]
    r = c.post("/api/fragments/restore", json={"token": token})
    assert r.status_code == 201, r.text
    after = c.get(f"/api/notes/{f['id']}").json()
    for k in ("id", "quote", "body", "selector", "tags", "created", "private_explicit", "color"):
        assert after.get(k) == before.get(k), k
    assert after["private_explicit"] is True
    assert other["id"] in after["links"] and f["id"] in c.get(f"/api/notes/{other['id']}").json()["links"]
    assert not (server.store.trash_dir / token).exists()  # nothing left behind in the trash
    assert c.post("/api/fragments/restore", json={"token": token}).status_code == 404  # only once
    for bad in ("..", ".", "../x", ""):
        assert c.post("/api/fragments/restore", json={"token": bad}).status_code in (400, 404)


def test_the_same_id_deleted_twice_in_one_second_keeps_both_undos(env, monkeypatch):
    """A deleted highlight's id is free again, so the next highlight can get it. Deleting that one in the same
    second as the first went to the same trash folder: the second file replaced the first, and the delete returned
    an empty undo token, so "Restore" in the viewer's "Recently deleted" failed (400) and the highlight stayed
    gone (tests/e2e/test_highlights_e2e.py, step 9, flaky). Each delete now gets a folder of its own."""
    import datetime as dt
    c, server = env
    store_mod = sys.modules[type(server.store).__module__]

    class Frozen(dt.datetime):  # every delete in this test happens in the same second
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 12, 2, 13, 22, 12, tzinfo=tz)
    monkeypatch.setattr(store_mod, "dt", type("dt", (), {"datetime": Frozen, "date": dt.date}))

    f1 = _clip(c)
    c.patch(f"/api/fragments/{f1['id']}", json={"body": "first"})
    t1 = c.delete(f"/api/fragments/{f1['id']}").json()["restore"]["token"]
    f2 = _clip(c)
    assert f2["id"] == f1["id"]  # the freed id is used again
    c.patch(f"/api/fragments/{f2['id']}", json={"body": "second"})
    t2 = c.delete(f"/api/fragments/{f2['id']}").json()["restore"]["token"]
    assert t1 and t2 and t1 != t2
    r = c.post("/api/fragments/restore", json={"token": t2})
    assert r.status_code == 201, r.text
    assert r.json()["body"] == "second"
    # the first one is still in the trash, whole (restoring it now meets its id in use: refused, not lost)
    assert (server.store.trash_dir / t1 / f"{f1['id']}.md").read_text(encoding="utf-8").rstrip().endswith("first")
    assert c.post("/api/fragments/restore", json={"token": t1}).status_code == 409
    c.delete(f"/api/fragments/{f2['id']}")
    assert c.post("/api/fragments/restore", json={"token": t1}).json()["body"] == "first"


def test_a_note_longer_than_the_limit_is_cut_and_says_so(env):
    c, server = env
    f = _clip(c)
    r = c.patch(f"/api/fragments/{f['id']}", json={"body": "x" * (server.FRAGMENT_NOTE_MAX + 10)}).json()
    assert len(r["body"]) == server.FRAGMENT_NOTE_MAX and r["truncated"] == server.FRAGMENT_NOTE_MAX
    assert "truncated" not in c.patch(f"/api/fragments/{f['id']}", json={"body": "short"}).json()


def test_a_highlight_s_note_changed_somewhere_else_is_kept_when_it_is_replaced(env):
    c, _ = env
    f = _clip(c)["id"]
    edit = lambda text, was: c.patch(f"/api/fragments/{f}", json={"body": text, "was": was}).json()
    assert "replaced" not in edit("first", "")
    assert edit("from the viewer", "first")["body"] == "from the viewer"
    r = edit("from the web page", "first")  # it began before the viewer's
    assert r["replaced"] is True and r["body"] == "from the web page"
    v = c.get(f"/api/notes/{f}/versions").json()["versions"][0]
    assert v["preview"] == "from the viewer" and v["why"] == "Replaced by your version"
    assert "replaced" not in edit("on", "from the web page")
