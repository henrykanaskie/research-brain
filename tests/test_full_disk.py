"""The disk is full, or a file is held, in the middle of work that takes several files: it is all done or not at all, or it
is finished (or undone) by the next start, and what is said about it is true. Deleting works on a full disk."""
from __future__ import annotations

import errno
import json
import re

import pytest
from fastapi.testclient import TestClient

from rb_app import load_server


@pytest.fixture()
def srv(monkeypatch, tmp_path):
    monkeypatch.setenv("RB_DATA_DIR", str(tmp_path / "data"))
    return load_server(monkeypatch, tmp_path, RB_MEMORY_WATCH="0", RB_WATCH="0")


@pytest.fixture()
def client(srv):
    with TestClient(srv.app) as c:
        yield c


@pytest.fixture()
def full(srv, monkeypatch):
    """full(pattern): from the first file whose path has it, nothing more can be written, as on a full disk."""
    from research_brain import fsio
    state, real = {"at": None, "on": False}, fsio.write_atomic

    def write(path, data, tmp=None):
        if state["at"] and re.search(state["at"], path.as_posix()):
            state["on"] = True
        if state["on"]:
            raise OSError(errno.ENOSPC, "No space left on device", str(path))
        return real(path, data, tmp)
    monkeypatch.setattr(fsio, "write_atomic", write)
    return lambda at: state.update(at=at, on=False)


def paper(client, srv, title):
    s = srv.store
    nid = client.post("/api/notes", json={"type": "paper", "title": title, "body": f"on {title}"}).json()["id"]
    s.pdf_path(nid).write_bytes(b"%PDF-1.4 stand-in")
    s.text_path(nid).write_text("[[page 1]]\ntext", encoding="utf-8")
    kid = client.post("/api/notes", json={"type": "fragment", "parent": nid, "title": "hl", "quote": "a passage", "body": "mine"}).json()["id"]
    return nid, kid


def names(srv):
    return sorted(p.relative_to(srv.store.root).as_posix() for p in srv.store.root.rglob("*")
                  if p.is_file() and not {".index", "state", "memory"} & set(p.relative_to(srv.store.root).parts))


def record(srv):
    f = srv.store.root / "state" / "unfinished.json"
    return json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}


def restart(srv):
    """What the start does with work that was not finished."""
    from research_brain import unfinished
    srv.store.notices.clear()
    unfinished.finish(srv.store, {"delete": srv._finish_delete, "restore": srv._finish_restore, "rename": srv._finish_rename,
                                  "merge": srv._finish_merge, "regions": srv._finish_regions})
    return " ".join(srv.store.notices)


@pytest.mark.parametrize("pdf", ["", "keep"])
def test_a_paper_is_deleted_on_a_full_disk(client, srv, full, pdf):
    """It answered "Nothing was lost" with the PDF, the text and the highlights gone and the paper still there."""
    s = srv.store
    nid, kid = paper(client, srv, "Sheaths")
    other = client.post("/api/notes", json={"type": "note", "title": "Linked"}).json()["id"]
    client.post(f"/api/notes/{nid}/link", json={"target": other})
    full(".")
    r = client.delete(f"/api/notes/{nid}", params={"pdf": pdf} if pdf else {})
    assert r.status_code == 200, r.json()
    assert not s.exists(nid) and not s.exists(kid) and s.exists(other) and not s.pdf_path(nid).exists()
    assert bool(list((s.pdf_dir / "Removed from library").glob("*.pdf"))) == (pdf == "keep")
    full(None)
    assert client.get(f"/api/notes/{other}").status_code == 200


def test_a_deletion_that_a_held_file_stops_leaves_everything(client, srv, monkeypatch):
    s = srv.store
    nid, kid = paper(client, srv, "Sheaths")
    before = names(srv)
    from research_brain import fsio
    real = fsio.move
    for stop in range(1, 5):  # each of the four files in turn: two notes, the PDF, its text
        n = [0]

        def move(src, dst):
            n[0] += 1
            if n[0] == stop:
                raise PermissionError(errno.EACCES, "held", str(src))
            return real(src, dst)
        monkeypatch.setattr(fsio, "move", move)
        r = client.delete(f"/api/notes/{nid}", params={"pdf": "keep"})
        assert r.status_code == 503 and "Nothing in it was changed" in r.json()["detail"], (stop, r.json())
        assert names(srv) == before and s.exists(kid) and client.get(f"/api/notes/{nid}").json()["has_pdf"], stop
    assert not record(srv) and not list(s.trash_dir.iterdir())
    monkeypatch.setattr(fsio, "move", real)
    out = client.delete(f"/api/notes/{nid}").json()
    assert client.post("/api/notes/restore", json=out["restore"]).status_code == 201 and names(srv) == before


def test_links_to_a_deleted_note_are_taken_out_when_there_is_room_again(client, srv, full):
    nid, _ = paper(client, srv, "Sheaths")
    other = client.post("/api/notes", json={"type": "note", "title": "Linked"}).json()["id"]
    client.post(f"/api/notes/{nid}/link", json={"target": other})
    full("Notes/")
    assert client.delete(f"/api/notes/{nid}").status_code == 200
    assert srv.store.get(other)["links"] == [nid] and record(srv)
    full(None)
    assert "Sheaths" in restart(srv)
    assert srv.store.get(other)["links"] == [] and not record(srv)


def test_a_highlight_deleted_on_a_full_disk(client, srv, full):
    _, kid = paper(client, srv, "Sheaths")
    full(".")
    r = client.delete(f"/api/fragments/{kid}")
    assert r.status_code == 200 and r.json() == {"deleted": kid} and not srv.store.exists(kid)  # (no room for its Undo)
    full(None)


def test_a_rename_that_runs_out_of_room_is_said_and_finished(client, srv, full):
    """The note had its new name, the links to it said the old one, and the answer was that nothing had changed."""
    n = client.post("/api/notes", json={"type": "note", "title": "Plan"}).json()["id"]
    a, b = (client.post("/api/notes", json={"type": "question", "title": t, "body": "see [[Plan]]"}).json()["id"] for t in ("Who", "Why"))
    full("Questions/")
    r = client.put(f"/api/notes/{n}", json={"title": "Schedule"})
    said = r.json()["detail"]
    assert r.status_code == 507 and "stopped halfway" in said and "finishes it the next time it starts" in said
    assert srv.store.get(n)["title"] == "Schedule" and record(srv)
    full(None)
    assert "The links to it" in restart(srv)
    assert {srv.store.get(i)["body"].strip() for i in (a, b)} == {"see [[Schedule]]"} and not record(srv)


def test_a_linked_articles_text_is_the_old_one_or_the_new_one(client, srv, monkeypatch):
    """The longer text was written over the one that was here: a disk that filled up halfway left a part of it, and the
    answer was that nothing had changed."""
    import builtins
    import io
    page = {"url": "https://pub.example/a1", "title": "Linked paper", "authors": ["A B"]}
    old = "The coefficient is 42. " * 300
    nid = client.post("/api/import/linked", json={**page, "text": old}).json()["id"]
    before = srv.store.text_path(nid).read_text(encoding="utf-8")
    real = io.open

    class Full:
        """A file on a disk with room for 4 KB more."""
        def __init__(self, f):
            self.f = f

        def __enter__(self):
            return self

        def __exit__(self, *a):
            self.f.close()

        def write(self, data):
            self.f.write(data[:4096])
            raise OSError(errno.ENOSPC, "No space left on device")

        def __getattr__(self, k):
            return getattr(self.f, k)

    def opened(file, mode="r", *a, **k):
        f = real(file, mode, *a, **k)
        return Full(f) if "w" in mode and f"{nid}.txt" in str(file) else f
    monkeypatch.setattr(io, "open", opened)
    monkeypatch.setattr(builtins, "open", opened)
    r = client.post("/api/import/linked", json={**page, "text": old * 3})
    monkeypatch.setattr(io, "open", real)
    monkeypatch.setattr(builtins, "open", real)
    assert r.status_code == 507 and "unchanged" in r.json()["detail"]
    assert srv.store.text_path(nid).read_text(encoding="utf-8") == before
    assert client.post("/api/import/linked", json={**page, "text": old * 3}).json()["text_attached"]
    assert len(srv.store.text_path(nid).read_text(encoding="utf-8")) > 2 * len(before)


def test_work_that_cannot_be_written_down_is_not_begun(client, srv, full):
    n = client.post("/api/notes", json={"type": "note", "title": "Plan"}).json()["id"]
    client.post("/api/notes", json={"type": "question", "title": "Who", "body": "see [[Plan]]"})
    full("unfinished.json")
    r = client.put(f"/api/notes/{n}", json={"title": "Schedule"})
    assert r.status_code == 507 and "Nothing was lost" in r.json()["detail"] and srv.store.get(n)["title"] == "Plan"
    full(None)


def test_two_copies_joined_with_no_room_are_joined_later(client, srv, full):
    """What the other copy had in regions, cards and links was left out without a word when it could not be written."""
    a, _ = paper(client, srv, "Sheaths")
    b, kid = paper(client, srv, "Sheaths again")
    client.post(f"/api/papers/{b}/cards", json={"kind": "claim", "text": "A claim of the copy"})
    full("cards/")
    from research_brain import pdfmerge, unfinished
    with pytest.raises(unfinished.CutShort, match="disk is full"):
        pdfmerge.merge(a, b, duplicate=True)
    assert srv.store.exists(b) and record(srv)
    full(None)
    assert "joining two copies" in restart(srv)
    assert not srv.store.exists(b) and srv.store.get(kid)["parent"] == a
    assert "A claim of the copy" in json.dumps(client.get(f"/api/papers/{a}/cards").json())


def test_a_restore_with_no_room_is_finished_later(client, srv, full):
    nid, kid = paper(client, srv, "Sheaths")
    tok = client.delete(f"/api/notes/{nid}").json()["restore"]
    full("Highlights/")
    r = client.post("/api/notes/restore", json=tok)
    assert r.status_code == 507 and "stopped halfway" in r.json()["detail"]
    full(None)
    assert "bringing back" in restart(srv) and srv.store.exists(kid) and srv.store.exists(nid)


@pytest.mark.parametrize("what", ["fragments", "notes"])
def test_a_restore_that_stopped_halfway_can_be_asked_for_again(client, srv, full, what):
    """The answer said to do it again, and doing it again said that the note exists."""
    nid, kid = paper(client, srv, "Sheaths")
    other = client.post("/api/notes", json={"type": "note", "title": "Linked"}).json()["id"]
    it = kid if what == "fragments" else nid
    client.post(f"/api/notes/{it}/link", json={"target": other})
    token = client.delete(f"/api/{what}/{it}").json()["restore"]
    full("Notes/")
    r = client.post(f"/api/{what}/restore", json=token)
    assert r.status_code == 507 and "do it again" in r.json()["detail"] and record(srv)
    full(None)
    assert client.post(f"/api/{what}/restore", json=token).status_code == 201 and not record(srv)
    assert srv.store.get(other)["links"] == [it]
    assert client.post(f"/api/{what}/restore", json=token).status_code == 404


def test_a_note_that_was_saved_is_not_said_to_be_lost_when_only_the_index_has_no_room(client, srv, monkeypatch):
    """The note was written, and the index beside it had no room for its row: the answer was that nothing had been saved,
    and the library could not be read any more."""
    n = client.post("/api/notes", json={"type": "note", "title": "Plan", "body": "old"}).json()["id"]
    meta = srv.store.meta
    pages, connect = meta.conn.execute("PRAGMA page_count").fetchone()[0], type(meta)._connect

    def small(self):  # no file of it can grow, also one that is made anew
        conn = connect(self)
        if conn.execute("PRAGMA database_list").fetchone()[2]:
            conn.execute(f"PRAGMA max_page_count = {pages}")
        return conn
    monkeypatch.setattr(type(meta), "_connect", small)
    meta.conn.execute(f"PRAGMA max_page_count = {pages}")
    long = "a new sheath " * 20000 + "end"
    r = client.put(f"/api/notes/{n}", json={"body": long})
    assert r.status_code == 200 and srv.store.get(n)["body"] == long
    assert [x["id"] for x in client.get("/api/search?q=sheath").json()] == [n]
    assert client.get("/api/graph").status_code == 200


def test_a_disk_still_full_at_the_start_keeps_the_work(client, srv, full):
    test_a_rename = client.post("/api/notes", json={"type": "note", "title": "Plan"}).json()["id"]
    client.post("/api/notes", json={"type": "question", "title": "Who", "body": "see [[Plan]]"})
    full("Questions/")
    client.put(f"/api/notes/{test_a_rename}", json={"title": "Schedule"})
    full("Questions/")
    assert "tries again at the next start" in restart(srv) and record(srv)
    full(None)
    assert "The links to it" in restart(srv) and not record(srv)


def test_a_new_version_opens_the_library_on_a_full_disk(srv, full, monkeypatch):
    """Only which version was here last could not be written down, and the new version ended, as did the old one after it."""
    from research_brain import migrate
    root = srv.store.root
    monkeypatch.setattr(migrate, "__version__", "99.0.0")
    full(r"meta\.json$")
    assert migrate.run(root)["applied"] == []
    assert migrate.read_meta(root)["app_version"] != "99.0.0"
    full(None)
    migrate.run(root)
    assert migrate.read_meta(root)["app_version"] == "99.0.0"


def test_a_pdf_that_was_attached_is_not_said_to_be_lost(client, srv, monkeypatch):
    """Its paper had it, and only the DOI found in it had no room: "couldn't save that, try again" was not true."""
    from test_api import make_pdf
    nid = client.post("/api/notes", json={"type": "paper", "title": "Sheath physics"}).json()["id"]
    monkeypatch.setattr(srv, "_resolve_meta", lambda *a, **k: None)

    def no_room(*a, **k):
        raise OSError(errno.ENOSPC, "No space left on device")
    monkeypatch.setattr(srv.store, "set_fields", no_room)
    r = client.post(f"/api/notes/{nid}/pdf", files={"file": ("a.pdf", make_pdf("Sheath physics", "doi:10.1000/sheath.1 Ions enter the sheath."), "application/pdf")})
    assert r.status_code == 200 and r.json()["has_pdf"], r.text


def test_a_notice_opens_only_a_note_that_is_there(client, srv):
    from research_brain import fsio
    nid = client.post("/api/notes", json={"type": "note", "title": "Plan"}).json()["id"]
    srv.store.notices += [fsio.Notice("About one that is here.", nid), fsio.Notice("About one that is gone.", "gone")]
    told = {t["text"]: t["note"] for t in client.get("/api/status").json()["told"]}
    assert told["About one that is here."] == nid and told["About one that is gone."] == ""
