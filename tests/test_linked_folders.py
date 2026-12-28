"""Folders of papers kept where they are (app/linked.py, app/linked_api.py): subfolders become topics, the files
are never moved, copied, changed or deleted, and the library follows new, moved and deleted PDFs."""
import time
from pathlib import Path

import pytest

from test_api import client, make_pdf  # noqa: F401  (fixture)


def _tree(root: Path) -> dict[str, bytes]:
    files = {
        "Plasma/Sheaths/bohm.pdf": make_pdf("Bohm criterion revisited in sheaths", "Ions enter the sheath at the sound speed."),
        "Plasma/Sheaths/debye.pdf": make_pdf("Debye length and sheath thickness", "Collisionless sheath scaling."),
        "Plasma/Thrusters/hall.pdf": make_pdf("Breathing mode in Hall thrusters", "Low frequency oscillations."),
        "Atomic/cross.pdf": make_pdf("Electron impact cross sections of argon", "R-matrix calculations."),
        "loose.pdf": make_pdf("A loose paper about plasma diagnostics", "Langmuir probes."),
    }
    for rel, data in files.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)
    return files


def _wait(client, job):
    for _ in range(200):
        if job["state"] not in ("running", "paused"):
            return job
        time.sleep(0.05)
        job = client.get(f"/api/linked-folders/jobs/{job['id']}").json()
    raise AssertionError(f"job still running: {job}")


def _topic_members(client, name):
    t = next((t for t in client.get("/api/topics").json() if t["name"] == name), None)
    return set(client.get(f"/api/topics/{t['slug']}").json()["members"]) if t else set()


def test_folders_of_papers_stay_where_they_are(client, tmp_path, monkeypatch):
    """A followed folder's subfolders become topics (named after the folders, or by AI from folder and file names
    only); the files are never moved, copied or changed; moved, new and deleted PDFs are followed; deleting a paper
    or no longer following the folder leaves the files alone."""
    from research_brain import linked_api, server
    root = tmp_path / "OneDrive" / "Research"
    files = _tree(root)

    pv = client.post("/api/linked-folders/preview", json={"path": str(root)}).json()
    assert pv["pdfs"] == 5 and pv["known"] == 0
    names = {f["dir"]: f["topic"] for f in pv["folders"]}
    assert names == {"": "Research", "Atomic": "Atomic", "Plasma/Sheaths": "Sheaths", "Plasma/Thrusters": "Thrusters"}

    # AI names see folder and file names, never the PDFs' text
    seen = {}

    def ask(instruction, context, purpose):
        seen["context"] = context
        return '{"names": {"Sheaths": "Plasma sheaths", "Atomic": "Atomic data", "Research": "General"}}'
    monkeypatch.setattr(linked_api.ctx, "ask", ask)
    r = client.post("/api/linked-folders/suggest-names", json={"path": str(root)}).json()
    assert r["names"] == {"Plasma/Sheaths": "Plasma sheaths", "Atomic": "Atomic data", "": "General"}
    assert "bohm" in seen["context"] and "Ions enter" not in seen["context"]  # names, never the PDFs' text

    r = client.post("/api/linked-folders", json={"path": str(root), "names": {"Atomic": "Cross sections", "": ""}})
    assert r.status_code == 201, r.text
    job = _wait(client, r.json()["job"])
    assert job["state"] == "done" and job["added"] == 5, job

    # every file is still there, byte for byte, and nothing was copied into the papers folder
    for rel, data in files.items():
        assert (root / rel).read_bytes() == data
    assert list(Path(server.store.pdf_dir).glob("*.pdf")) == []

    links = server.store.links.linked_ids()
    by_rel = {p.relative_to(root).as_posix(): nid for nid, p in links.items()}
    assert set(by_rel) == set(files)
    bohm = by_rel["Plasma/Sheaths/bohm.pdf"]
    n = client.get(f"/api/notes/{bohm}").json()
    assert n["has_pdf"] and server.store.pdf_path(bohm) == root / "Plasma/Sheaths/bohm.pdf"
    assert client.get(f"/pdf/{bohm}").content == files["Plasma/Sheaths/bohm.pdf"]  # the viewer opens it where it is

    assert _topic_members(client, "Sheaths") == {by_rel["Plasma/Sheaths/bohm.pdf"], by_rel["Plasma/Sheaths/debye.pdf"]}
    assert _topic_members(client, "Cross sections") == {by_rel["Atomic/cross.pdf"]}
    assert not any(t["name"] == "Research" for t in client.get("/api/topics").json())  # cleared: no topic

    # a PDF moved to another folder keeps its paper and changes topic; a new PDF is added to its folder's topic
    (root / "Plasma/Thrusters/debye.pdf").write_bytes((root / "Plasma/Sheaths/debye.pdf").read_bytes())
    (root / "Plasma/Sheaths/debye.pdf").unlink()
    (root / "Plasma/Thrusters/new.pdf").write_bytes(make_pdf("Anomalous transport in thrusters", "Bohm diffusion."))
    job = _wait(client, client.post(f"/api/linked-folders/{pv and server.store.links.folders()[0]['id']}/check").json()["job"])
    assert job["moved"] == 1 and job["added"] == 1, job
    debye = by_rel["Plasma/Sheaths/debye.pdf"]
    assert server.store.pdf_path(debye) == root / "Plasma/Thrusters/debye.pdf"
    assert debye in _topic_members(client, "Thrusters") and debye not in _topic_members(client, "Sheaths")

    # deleting a paper leaves its PDF in the folder (whatever was asked) and doesn't add it back
    hall = by_rel["Plasma/Thrusters/hall.pdf"]
    assert client.delete(f"/api/notes/{hall}?pdf=trash").status_code == 200
    assert (root / "Plasma/Thrusters/hall.pdf").read_bytes() == files["Plasma/Thrusters/hall.pdf"]
    fid = server.store.links.folders()[0]["id"]
    job = _wait(client, client.post(f"/api/linked-folders/{fid}/check").json()["job"])
    assert job["added"] == 0, job

    # a PDF deleted from the folder: its paper stays, without a PDF
    (root / "loose.pdf").unlink()
    server.store.meta.sync(force=True) if getattr(server.store, "meta", None) else None
    loose = by_rel["loose.pdf"]
    assert client.get(f"/api/notes/{loose}").json()["has_pdf"] is False

    # stop following: the papers stay, without their PDFs; the folder is untouched
    assert client.delete(f"/api/linked-folders/{fid}").json()["ok"]
    assert client.get(f"/api/notes/{bohm}").json()["has_pdf"] is False
    assert (root / "Plasma/Sheaths/bohm.pdf").exists()


def test_the_same_pdf_twice_is_one_paper_and_unsafe_folders_are_refused(client, tmp_path):
    """The same PDF in two subfolders is one paper in both topics; a folder overlapping a followed one, the
    library's own documents folder and a missing folder are refused."""
    from research_brain import server
    root = tmp_path / "Papers"
    data = make_pdf("One paper in two folders", "Same bytes.")
    for d in ("Reading", "Thesis"):
        (root / d).mkdir(parents=True)
        (root / d / "same.pdf").write_bytes(data)
    job = _wait(client, client.post("/api/linked-folders", json={"path": str(root)}).json()["job"])
    assert job["added"] == 1 and job["duplicate"] == 1, job
    assert len(_topic_members(client, "Reading") | _topic_members(client, "Thesis")) == 1
    assert _topic_members(client, "Reading") == _topic_members(client, "Thesis")

    root = tmp_path / "Research"
    (root / "Inner").mkdir(parents=True)
    (root / "Inner" / "a.pdf").write_bytes(make_pdf("Overlap test paper", "Text."))
    assert client.post("/api/linked-folders", json={"path": str(root)}).status_code == 201
    r = client.post("/api/linked-folders", json={"path": str(root / "Inner")})
    assert r.status_code == 400 and "overlaps" in r.json()["detail"]
    r = client.post("/api/linked-folders/preview", json={"path": str(server.store.docs)})
    assert r.status_code == 400
    r = client.post("/api/linked-folders/preview", json={"path": str(tmp_path / "nope")})
    assert r.status_code == 400


def _cloud_tree(tmp_path):
    root = tmp_path / "OneDrive" / "Reading"
    (root / "Sheaths").mkdir(parents=True)
    (root / "Sheaths" / "Kinetic theory of the plasma sheath.pdf").write_bytes(make_pdf("Kinetic theory of the plasma sheath", "The Bohm criterion from kinetic theory."))
    (root / "Sheaths" / "10.1103_PhysRevA.106.032809.pdf").write_bytes(make_pdf("Bethe stopping power formula", "Stopping power of matter."))
    return root


def test_online_only_pdfs_are_read_one_at_a_time_and_sent_back(client, tmp_path, monkeypatch):
    """Online-only PDFs (OneDrive, space freed up) are each downloaded, read and sent straight back online, so every
    paper has its full text and only the text stays on the computer."""
    from research_brain import acquire, diskspace, server
    root = _cloud_tree(tmp_path)
    monkeypatch.setattr(acquire, "cloud_only", lambda st: True)
    events = []
    real_extract = server.extract
    monkeypatch.setattr(server, "extract", lambda p, *a, **kw: events.append(("read", Path(p).name)) or real_extract(p, *a, **kw))
    monkeypatch.setattr(diskspace, "give_back", lambda p, confirm=4.0: events.append(("back", Path(p).name)) or True)

    pv = client.post("/api/linked-folders/preview", json={"path": str(root)}).json()
    assert pv["online"] == 2
    job = _wait(client, client.post("/api/linked-folders", json={"path": str(root)}).json()["job"])
    assert job["added"] == 2 and job["unread"] == 0, job
    # each one read, then sent back, before the next is touched
    assert [e[0] for e in events] == ["read", "back", "read", "back"]
    assert events[0][1] == events[1][1] and events[2][1] == events[3][1]
    for nid in server.store.links.linked_ids():
        assert server.store.text_path(nid).exists()
    assert server.held_bytes() == 0


def test_with_no_room_a_paper_waits_and_is_read_when_needed(client, tmp_path, monkeypatch):
    from research_brain import acquire, diskspace, server
    root = _cloud_tree(tmp_path)
    monkeypatch.setattr(acquire, "cloud_only", lambda st: True)
    monkeypatch.setattr(diskspace, "give_back", lambda p, confirm=4.0: True)
    real_room = diskspace.ensure_room
    room = {"pdf": False}

    def no_room_for_pdfs(path, need, what="this PDF"):  # room for text, not for downloading a PDF
        if what == "this PDF" and not room["pdf"]:
            raise diskspace.DiskFull("no room")
        return real_room(path, need, what)
    monkeypatch.setattr(diskspace, "ensure_room", no_room_for_pdfs)
    job = _wait(client, client.post("/api/linked-folders", json={"path": str(root)}).json()["job"])
    assert job["added"] == 2 and job["unread"] == 2, job
    by_rel = {p.relative_to(root).as_posix(): nid for nid, p in server.store.links.linked_ids().items()}
    kin = server.store.get(by_rel["Sheaths/Kinetic theory of the plasma sheath.pdf"])
    assert kin["title"] == "Kinetic theory of the plasma sheath"  # from its file name, for now
    assert server.store.get(by_rel["Sheaths/10.1103_PhysRevA.106.032809.pdf"])["doi"].lower() == "10.1103/physreva.106.032809"

    # room again: asking about it reads it on the spot; the next check reads the rest
    room["pdf"] = True
    assert "Bohm criterion" in server._fulltext_needed(kin["id"])
    fid = server.store.links.folders()[0]["id"]
    job = _wait(client, client.post(f"/api/linked-folders/{fid}/check").json()["job"])
    assert job["read"] == 1, job
    assert all(server.store.text_path(n).exists() for n in by_rel.values())


def test_a_mac_that_cannot_send_pdfs_back_pauses_then_goes_on(client, tmp_path, monkeypatch):
    """If sending a read PDF back online doesn't take, research brain stops downloading once a little is held, says
    so, and goes on by itself when you free space on the folder."""
    from research_brain import acquire, diskspace, linked_api, server
    root = _cloud_tree(tmp_path)
    downloaded = set()  # inodes read (so now on the computer) until the user frees space
    monkeypatch.setattr(acquire, "cloud_only", lambda st: st.st_ino not in downloaded)
    real_extract = server.extract
    monkeypatch.setattr(server, "extract", lambda p, *a, **kw: downloaded.add(Path(p).stat().st_ino) or real_extract(p, *a, **kw))
    monkeypatch.setattr(diskspace, "give_back", lambda p, confirm=4.0: False)
    monkeypatch.setattr(linked_api, "HOLD_LIMIT", 1)  # pause after the first one
    real_sleep = time.sleep
    monkeypatch.setattr(linked_api.time, "sleep", lambda s: real_sleep(0.05))
    job = client.post("/api/linked-folders", json={"path": str(root)}).json()["job"]
    for _ in range(200):
        job = client.get(f"/api/linked-folders/jobs/{job['id']}").json()
        if job["state"] == "paused":
            break
        real_sleep(0.05)
    assert job["state"] == "paused" and "Free up space" in job["message"], job
    assert job["done"] == 1 and server.held_bytes() > 0
    downloaded.clear()  # Finder › Free up space: the read PDF is online only again
    job = _wait(client, job)
    assert job["state"] == "done" and job["added"] == 2, job


def test_the_background_checks_run_only_while_the_app_does(client):
    """The regular check of the followed folders and the wait before the first OCR sweep start with the app and end
    when it stops. They used to start when the server was imported and never end: every server a test imported
    left a thread behind (hundreds by the end of a run), and a stopped app could still start a sweep."""
    import threading

    from fastapi.testclient import TestClient

    from research_brain import server

    def running():
        return {t for t in threading.enumerate()
                if t.is_alive() and (t.name == "rb-linked-folders" or isinstance(t, threading.Timer))}
    before = running()  # importing the server (the client fixture) started none of its own
    with TestClient(server.app):
        mine = running() - before
        assert sorted(t.name for t in mine if t.name == "rb-linked-folders") == ["rb-linked-folders"]
        assert any(isinstance(t, threading.Timer) for t in mine)  # the OCR sweep, 45 s after the start
    for t in mine:
        t.join(5)
    assert not [t.name for t in mine if t.is_alive()]
    with TestClient(server.app):  # started again, it checks again
        again = running() - before
        assert len([t for t in again if t.name == "rb-linked-folders"]) == 1
    for t in again:
        t.join(5)
    assert not [t.name for t in again if t.is_alive()]


def test_the_question_matcher_stays_stopped_when_a_note_changes_after_the_app_stopped(client):
    """The thread that matches open questions ends with the app. A note saved after that (an import still
    finishing) used to start it again, and nothing ended that one."""
    import threading

    from fastapi.testclient import TestClient

    from research_brain import server

    def running():
        return [t for t in threading.enumerate() if t.is_alive() and t.name == "rb-questions"]
    before = running()
    matcher = server.questions_api.ctx.matcher
    with TestClient(server.app):
        assert len(running()) == len(before) + 1
    matcher._thread.join(5)
    assert len(running()) == len(before)
    matcher.on_store("saved", "n1")  # what the store tells it when a note is written
    matcher.poke()
    assert len(running()) == len(before), "the matcher's thread was started again after the app had stopped"
    assert matcher.wait_idle(1)  # and nothing is left waiting for a thread that will not come
    with TestClient(server.app):  # the app started again: it matches again
        assert len(running()) == len(before) + 1
    matcher._thread.join(5)


def test_suggested_names_leave_out_private_papers(client, tmp_path, monkeypatch):
    """A PDF that is a private paper in the library (this very file, a copy of it, or its title) is not named to the
    AI, nor is a folder that holds nothing else; with only private papers there is nothing to ask."""
    from research_brain import linked_api, server
    root = tmp_path / "Papers"
    files = _tree(root)
    (root / "Secret plans").mkdir()
    (root / "Secret plans/patent-draft.pdf").write_bytes(make_pdf("Our patent draft on a new cathode", "Unpublished."))
    (root / "Atomic/Smith 2024 - Argon metastable quenching.pdf").write_bytes(make_pdf("Another print of it", "Other bytes."))

    def private(**fields):
        return server.store.create({"type": "paper", "private": True, **fields})["id"]
    linked = private(title="Patent draft")
    fid = server.store.links.add_folder(root / "Secret plans", {})["id"]
    server.store.links.link(linked, fid, "patent-draft.pdf", 1)
    copied = private(title="Named otherwise here")
    server.store.pdf_dir.mkdir(parents=True, exist_ok=True)
    (server.store.pdf_dir / f"{copied}.pdf").write_bytes(files["Plasma/Sheaths/debye.pdf"])
    private(title="Argon metastable quenching")

    seen = []
    monkeypatch.setattr(linked_api.ctx, "ask", lambda i, c, p: seen.append(c) or '{"names": {"Atomic": "Atomic data"}}')
    r = client.post("/api/linked-folders/suggest-names", json={"path": str(root)})
    assert r.json() == {"names": {"Atomic": "Atomic data"}}
    sent = seen.pop()
    for name in ("Secret plans", "patent", "debye", "quenching"):
        assert name not in sent, sent
    assert "bohm" in sent and "cross" in sent and "loose" in sent
    assert 'FOLDER "Plasma/Sheaths" (1 PDFs)' in sent  # and the number doesn't count them

    r = client.post("/api/linked-folders/suggest-names", json={"path": str(root / "Secret plans")})
    assert r.status_code == 403 and "private" in r.json()["detail"] and not seen


# ---------------------------------------------------------------- a private paper's file under another name
TEXT = [f"The okapi idea number {i} concerns alpha{i} heating of beta{i} cathodes" for i in range(30)]


def _private_paper(client, root, lines=TEXT):
    """A followed folder with one private paper, that has a highlight: (check(), the paper's id, its PDF's path)."""
    p = root / "Reports" / "internal.pdf"
    p.parent.mkdir(parents=True)
    p.write_bytes(make_pdf("Zorilla cathode report", "\n".join(lines)))
    r = client.post("/api/linked-folders", json={"path": str(root)}).json()
    assert _wait(client, r["job"])["added"] == 1
    nid = next(n["id"] for n in client.get("/api/graph").json()["nodes"] if n["type"] == "paper")
    client.post(f"/api/notes/{nid}/privacy", json={"private": True})
    client.post("/api/notes", json={"type": "fragment", "parent": nid, "quote": "okapi", "body": "mine"})
    return lambda: _wait(client, client.post(f"/api/linked-folders/{r['folder']['id']}/check").json()["job"]), nid, p


def _papers(client) -> dict[str, bool]:
    return {n["id"]: client.get(f"/api/notes/{n['id']}").json()["private"] for n in client.get("/api/graph").json()["nodes"] if n["type"] == "paper"}


def test_a_renamed_file_is_still_the_same_paper(client, tmp_path):
    """Renamed, moved to another subfolder under another name, and copied with the first one deleted: known by its
    content, so its notes, highlights and lock stay."""
    from research_brain import server
    check, nid, p = _private_paper(client, tmp_path / "Papers")
    for new in ("Reports/internal report v2.pdf", "Archive/2026/final.pdf"):
        to = tmp_path / "Papers" / new
        to.parent.mkdir(parents=True, exist_ok=True)
        p = p.rename(to)
        job = check()
        assert (job["moved"], job["added"], job["missing"]) == (1, 0, 0), job
        assert _papers(client) == {nid: True}
        n = client.get(f"/api/notes/{nid}").json()
        assert n["has_pdf"] and [f["body"] for f in n["fragments"]] == ["mine"]
        assert server.store.pdf_path(nid) == p
    assert _topic_members(client, "2026") == {nid} and _topic_members(client, "Reports") == set()
    copy = p.with_name("a copy.pdf")
    copy.write_bytes(p.read_bytes())
    assert check()["duplicate"] == 1
    p.unlink()
    assert check()["moved"] == 1 and _papers(client) == {nid: True}


def test_a_scan_or_a_file_from_before_hashes_were_kept_is_known_too(client, tmp_path):
    from research_brain import server
    check, nid, p = _private_paper(client, tmp_path / "Papers", lines=[])  # next to no text: known by its bytes
    p = p.rename(p.with_name("scan.pdf"))
    assert check()["moved"] == 1 and _papers(client) == {nid: True}
    server.store.delete(nid)
    p.write_bytes(make_pdf("Zorilla second report", "\n".join(TEXT)))
    (p.parent / "b.pdf").write_bytes(p.read_bytes())
    p.unlink()
    assert check()["added"] == 1
    nid = next(iter(_papers(client)))
    client.post(f"/api/notes/{nid}/privacy", json={"private": True})
    (server.store.index_dir / "pdf_hashes.json").unlink()  # known by its text
    (p.parent / "b.pdf").rename(p.parent / "c.pdf")
    assert check()["moved"] == 1 and _papers(client) == {nid: True}


def test_a_private_papers_file_in_another_place_keeps_its_lock(client, tmp_path):
    """Moved to another folder you follow; its folder no longer followed and the file added by hand."""
    check, nid, p = _private_paper(client, tmp_path / "Papers")
    other = tmp_path / "Other"
    other.mkdir()
    p = p.rename(other / "moved.pdf")
    r = client.post("/api/linked-folders", json={"path": str(other)}).json()
    assert _wait(client, r["job"])["moved"] == 1 and _papers(client) == {nid: True}
    client.delete(f"/api/linked-folders/{r['folder']['id']}")
    up = client.post("/api/import/pdf?quick=1", files={"file": ("again.pdf", p.read_bytes(), "application/pdf")}).json()
    assert up["id"] == nid and up["has_pdf"] and _papers(client) == {nid: True}


def test_a_file_renamed_and_changed_at_once_is_a_private_paper(client, tmp_path):
    """Its content is another one, so it is a paper of its own; it copies the private one, so it is private too."""
    check, nid, p = _private_paper(client, tmp_path / "Papers")
    p.unlink()
    p.with_name("v3.pdf").write_bytes(make_pdf("Another name altogether", "\n".join(TEXT[:25] + ["a new last line"])))
    p.with_name("other.pdf").write_bytes(make_pdf("A published paper", "Something else entirely about plasma sheaths."))
    assert check()["added"] == 2
    got = _papers(client)
    assert got.pop(nid) is True and sorted(got.values()) == [False, True]


def test_an_online_only_file_renamed_with_no_room_to_read_it_is_the_same_paper(client, tmp_path, monkeypatch):
    check, nid, p = _private_paper(client, tmp_path / "Papers")
    p.rename(p.with_name("renamed.pdf"))
    _online_only_with_no_room(monkeypatch)
    assert check()["moved"] == 1 and _papers(client) == {nid: True}


@pytest.mark.parametrize("which", [0, 1])
def test_an_unread_file_that_can_be_either_of_two_papers_is_the_private_one(client, tmp_path, monkeypatch, which):
    """Two files of one size left their places: the new one can't be read to tell which it is."""
    from research_brain import server
    root = tmp_path / "Papers"
    root.mkdir()
    pdfs = [make_pdf(f"A paper of its own {i}", f"Plasma sheaths, part {i}, in a wall of its own.") for i in range(2)]
    for name, raw in zip(("a.pdf", "b.pdf"), pdfs):
        (root / name).write_bytes(raw.ljust(max(map(len, pdfs)), b"\n"))
    r = client.post("/api/linked-folders", json={"path": str(root)}).json()
    assert _wait(client, r["job"])["added"] == 2
    nid = list(server.store.links.linked_ids())[which]
    client.post(f"/api/notes/{nid}/privacy", json={"private": True})
    (root / "a.pdf").rename(root / "renamed.pdf")
    (root / "b.pdf").unlink()
    _online_only_with_no_room(monkeypatch)
    _wait(client, client.post(f"/api/linked-folders/{r['folder']['id']}/check").json()["job"])
    assert server.store.links.linked_ids()[nid].name == "renamed.pdf"


def _online_only_with_no_room(monkeypatch):
    from research_brain import acquire, diskspace
    monkeypatch.setattr(acquire, "cloud_only", lambda st: True)
    real = diskspace.ensure_room

    def full(folder, need, what=""):
        if what == "this PDF":
            raise diskspace.DiskFull("no room")
        return real(folder, need, what)
    monkeypatch.setattr(diskspace, "ensure_room", full)


def test_a_deleted_private_paper_whose_file_is_renamed_comes_back_private(client, tmp_path):
    check, nid, p = _private_paper(client, tmp_path / "Papers")
    assert client.delete(f"/api/notes/{nid}").status_code == 200
    p.rename(p.with_name("renamed.pdf"))
    assert check()["added"] == 1 and _papers(client) == {nid: True}
