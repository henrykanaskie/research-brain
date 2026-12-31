"""The backup that holds everything (app/snapshots.py, app/backup_api.py).

A backup includes the PDFs and the note versions; a second one copies no unchanged bytes again; old snapshots are
thinned (a day for a week, a week for a month, a month after); a destination inside the library is refused and
one on the same drive only warned about; a missing destination is skipped without an error; a damaged file is
caught by its checksum; a restore goes into a new folder, reproduces the library byte for byte, points the
restored library at the restored folders and never touches the live one; the schedule catches up a missed run;
a drive without hard links works the same, without the browsable folders.

Run:  .venv/bin/python -m pytest -q tests/test_backup_full.py
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import time
from pathlib import Path

import pytest

from research_brain import snapshots as S

PDF = b"%PDF-1.4\n" + bytes(range(256)) * 9000  # about 2.3 MB: over the size where an unchanged file is not read


@pytest.fixture()
def lib(tmp_path, monkeypatch):
    """A library with its documents folder elsewhere, PDFs, state, note versions, and things a backup leaves out."""
    monkeypatch.delenv("RB_DOCUMENTS_DIR", raising=False)
    vault, docs = tmp_path / "lib" / "vault", tmp_path / "lib" / "My documents"
    for d in (vault / "state", vault / ".versions" / "note-a", vault / ".index", vault / "text", vault / ".trash",
              vault / "exports", docs / "Papers", docs / "Notes", docs / "PDFs", docs / "Topics"):
        d.mkdir(parents=True)
    (vault / "state" / "library.json").write_text(json.dumps({"documents": str(docs)}))
    (vault / "state" / "review.json").write_text('{"a": 1}')
    (vault / ".versions" / "note-a" / "20260101-000000-000000-auto.rbv").write_text("an earlier version")
    (vault / ".index" / "big.bin").write_bytes(b"derived" * 1000)
    (vault / "exports" / "out.zip").write_bytes(b"zip")
    (vault / "text" / "paper-a.txt").write_text("extracted text")
    (vault / "state" / "writing.tmp").write_text("half")
    (docs / "Papers" / "Paper A (2020).md").write_text("---\nid: paper-a\n---\nSummary\n")
    (docs / "Notes" / "Idea.md").write_text("---\nid: note-a\n---\nidea\n")
    (docs / "Topics" / "plasma.md").write_text("region")
    (docs / "PDFs" / "paper-a.pdf").write_bytes(PDF)
    (docs / "PDFs" / "paper-b.pdf").write_bytes(PDF[::-1])
    (docs / ".research-brain.json").write_text(json.dumps({"library": str(vault), "what": "x"}))
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "secret.txt").write_text("not part of the library")
    try:
        os.symlink(outside, docs / "Notes" / "link-out", target_is_directory=True)
        os.symlink(outside / "secret.txt", docs / "Notes" / "secret-link.txt")
    except OSError:
        pass  # Windows without the right to make links
    return S.library_of(vault)


def _tree(root: Path) -> dict:
    return {str(p.relative_to(root)).replace(os.sep, "/"): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(root.rglob("*")) if p.is_file() and not p.is_symlink()}


def _dest(tmp_path) -> Path:
    d = tmp_path / "drive"
    d.mkdir(exist_ok=True)
    return d


def test_backup_holds_pdfs_versions_and_state_and_leaves_links_and_derived_data_out(lib, tmp_path):
    assert set(lib.roots) == {"library", "documents"}
    before = _tree(tmp_path / "lib")
    r = S.run(lib, _dest(tmp_path))
    store = Path(r["store"])
    assert store.parent.name == "research brain backups" and r["verified"] and r["ok"]
    m = S.read_manifest(store, r["id"])
    have = {f"{f['root']}/{f['path']}" for f in m["files"]}
    assert {"documents/PDFs/paper-a.pdf", "documents/PDFs/paper-b.pdf", "documents/Papers/Paper A (2020).md",
            "library/.versions/note-a/20260101-000000-000000-auto.rbv", "library/state/review.json",
            "library/state/library.json", "library/text/paper-a.txt", "documents/Topics/plasma.md"} <= have
    assert not any(".index/" in p or "exports/" in p or p.endswith(".tmp") or "link" in p or "secret" in p for p in have)
    if (lib.roots["documents"] / "Notes" / "link-out").is_symlink():
        assert m["left_out"]["links"] == 2
    assert not list(store.rglob("secret.txt")), "a link out of the library was followed"
    # every file is in the backup under its hash, and the snapshot folder shows the library as files
    for f in m["files"]:
        assert hashlib.sha256((store / "objects" / f["sha256"][:2] / f["sha256"]).read_bytes()).hexdigest() == f["sha256"]
    assert m["browsable"] and (store / "snapshots" / r["id"] / "files" / "documents" / "PDFs" / "paper-a.pdf").read_bytes() == PDF
    assert r["copied_bytes"] >= 2 * len(PDF) and r["files"] == len(have)
    # the library itself: nothing written in it but the backup's own settings
    after = _tree(tmp_path / "lib")
    assert {k for k in after if after[k] != before.get(k)} - {"vault/text/.rb-folder"} == {"vault/state/backup.json"}
    assert S.load_config(lib.vault)["last"]["id"] == r["id"]


def test_research_directions_and_ai_links_are_in_the_backup(lib, tmp_path):
    """They are kept in .index/, which a backup left out as something the app makes again: these two it can't."""
    index = lib.vault / ".index"
    made = {n: json.dumps({"n": n}) for n in ("directions.json", "ai-links.json")}
    for n, text in made.items():
        (index / n).write_text(text)
    (index / "deep").mkdir()
    (index / "deep" / "directions.json").write_text("{}")
    r = S.run(lib, _dest(tmp_path))
    S.restore(Path(r["store"]), r["id"], tmp_path / "back")
    assert {p.name: p.read_text() for p in (tmp_path / "back" / "library" / ".index").iterdir()} == made


def test_second_backup_copies_nothing_unchanged_and_only_what_changed(lib, tmp_path, monkeypatch):
    dest = _dest(tmp_path)
    t0 = dt.datetime(2026, 12, 1, 9, 0, 0).astimezone()
    r1 = S.run(lib, dest, now=t0)
    read = []
    real = S._hash_file
    monkeypatch.setattr(S, "_hash_file", lambda p: (read.append(str(p)), real(p))[1])
    r2 = S.run(lib, dest, now=t0 + dt.timedelta(days=1))
    # only the backup's own settings file changed (it holds the last report): a few hundred bytes, no PDF
    assert r2["copied_files"] == 1 and r2["copied_bytes"] < 5000, r2
    assert not any(p.endswith(".pdf") for p in read), "an unchanged PDF was read again"
    # one changed note and one new PDF: exactly those bytes
    docs = lib.roots["documents"]
    (docs / "Notes" / "Idea.md").write_text("---\nid: note-a\n---\na better idea\n")
    (docs / "PDFs" / "paper-c.pdf").write_bytes(PDF + b"c")
    os.replace(docs / "PDFs" / "paper-b.pdf", docs / "PDFs" / "renamed.pdf")  # a renamed PDF costs nothing
    r3 = S.run(lib, dest, now=t0 + dt.timedelta(days=2))
    assert r3["copied_files"] == 3 and len(PDF) < r3["copied_bytes"] < len(PDF) + 5000, r3
    store = Path(r3["store"])
    assert len([p for p in (store / "objects").rglob("*") if p.is_file()]) == r1["files"] + 1 + 3
    # the first snapshot still has the old note, the third the new one
    old = store / "snapshots" / r1["id"] / "files" / "documents" / "Notes" / "Idea.md"
    assert "idea\n" in old.read_text() and "better" not in old.read_text()
    assert S.verify(store, r1["id"])["ok"] and S.verify(store, r3["id"])["ok"]


def test_pruning_keeps_a_day_for_a_week_a_week_for_a_month_a_month_after():
    now = dt.datetime(2026, 12, 4, 12, 0, 0)
    ids = []
    for days in range(0, 200):
        for hour in (3, 15):
            ids.append((now - dt.timedelta(days=days)).replace(hour=hour).strftime("%Y%m%d-%H%M%S"))
    keep = S.keep_ids(ids, now)
    kept = sorted(keep, reverse=True)
    assert kept[0] == max(ids)                                   # the newest, always
    week = [k for k in kept if (now - S._snap_time(k)).days < 7]
    assert len({k[:8] for k in week}) == len(week) >= 7           # one a day, the day's newest
    assert all(k.endswith("-150000") for k in week)
    month = [k for k in kept if 8 <= (now - S._snap_time(k)).days <= 30]
    assert 3 <= len(month) <= 5 and len({S._snap_time(k).isocalendar()[:2] for k in month}) == len(month)
    older = [k for k in kept if (now - S._snap_time(k)).days > 31]
    assert len({k[:6] for k in older}) == len(older) and 5 <= len(older) <= 7  # one a month
    assert len(keep) < 25


def test_prune_deletes_old_snapshots_and_only_bytes_no_snapshot_lists(lib, tmp_path):
    dest = _dest(tmp_path)
    docs = lib.roots["documents"]
    base = dt.datetime(2026, 11, 1, 10, 0, 0).astimezone()
    (docs / "PDFs" / "gone-later.pdf").write_bytes(b"old pdf" * 1000)
    gone_sha = hashlib.sha256(b"old pdf" * 1000).hexdigest()
    r1 = S.run(lib, dest, now=base)
    (docs / "PDFs" / "gone-later.pdf").unlink()
    r2 = S.run(lib, dest, now=base + dt.timedelta(hours=2))       # the same day: the earlier one goes
    store = Path(r2["store"])
    assert r2["removed"] == [r1["id"]] and S.snapshot_ids(store) == [r2["id"]]
    assert not (store / "objects" / gone_sha[:2] / gone_sha).exists() and r2["freed"] >= 7000
    r3 = S.run(lib, dest, now=base + dt.timedelta(days=1))
    r4 = S.run(lib, dest, now=base + dt.timedelta(days=40))
    assert S.snapshot_ids(store) == [r4["id"], r3["id"]]          # r2 and r3 are one week of a month ago: the newer stays
    assert S.verify(store, r3["id"])["ok"] and S.verify(store, r4["id"])["ok"]


def test_destination_inside_the_library_is_refused_and_the_same_drive_is_a_warning(lib, tmp_path):
    for inside in (lib.vault, lib.vault / "backups", lib.roots["documents"] / "PDFs" / "new folder"):
        with pytest.raises(S.BackupError, match="inside"):
            S.set_destination(lib, inside)
        with pytest.raises(S.BackupError, match="inside"):
            S.run(lib, inside)
    link = tmp_path / "looks-outside"
    try:
        os.symlink(lib.vault, link, target_is_directory=True)
    except OSError:
        link = None
    if link:
        with pytest.raises(S.BackupError, match="inside"):   # a link to the library is the library
            S.set_destination(lib, link / "b")
    assert "choice" not in S.load_config(lib.vault)
    info = S.set_destination(lib, _dest(tmp_path))            # the same drive as the library: allowed, said
    assert info["same_volume"] and "same drive" in info["warning"]
    assert S.status(lib)["same_volume"] and S.status(lib)["choice"] == "set"
    with pytest.raises(S.BackupError):
        S.set_destination(lib, "relative/folder")


def test_missing_destination_is_skipped_calmly_and_tried_again_later(lib, tmp_path):
    dest = _dest(tmp_path)
    S.set_destination(lib, dest)
    dest.rmdir()                                             # the drive is unplugged
    before = _tree(tmp_path / "lib")
    sched = S.Scheduler(lambda: lib)
    now = dt.datetime.now().astimezone()
    assert sched.tick(now) == "skipped"
    assert not dest.exists(), "a missing destination must not be made (it would be a folder on the wrong drive)"
    st = S.status(lib)
    assert st["skipped"] and "can't be reached" in st["skipped"]["why"] and st["error"] is None and st["reachable"] is False
    assert sched.tick(now + dt.timedelta(minutes=10)) is None          # not hammered
    after = _tree(tmp_path / "lib")
    assert {k for k in after if after[k] != before.get(k)} - {"vault/text/.rb-folder"} == {"vault/state/backup.json"}
    dest.mkdir()                                             # plugged in again
    assert sched.tick(now + dt.timedelta(minutes=61)) == "done"
    assert S.status(lib)["skipped"] is None and S.status(lib)["last"]["ok"]


def test_scheduler_runs_daily_and_catches_up_a_missed_run(lib, tmp_path):
    S.set_destination(lib, _dest(tmp_path))
    sched = S.Scheduler(lambda: lib)
    t = dt.datetime(2026, 12, 1, 9, 0, 0).astimezone()
    assert sched.due(t) and sched.tick(t) == "done"          # none yet: at once
    assert sched.tick(t + dt.timedelta(hours=23)) is None
    assert sched.tick(t + dt.timedelta(hours=24, minutes=1)) == "done"
    # the app was closed for three days: the first check after the start catches up, once
    back = t + dt.timedelta(days=4)
    assert sched.due(back) and sched.tick(back) == "done" and sched.tick(back + dt.timedelta(minutes=5)) is None
    assert S.status(lib)["next"] == (back + dt.timedelta(days=1)).isoformat(timespec="seconds")
    # off, or not chosen yet: never
    S.set_choice(lib, "off")
    assert sched.tick(back + dt.timedelta(days=9)) is None and S.status(lib)["next"] is None


def test_scheduler_thread_backs_up_without_blocking(lib, tmp_path):
    S.set_destination(lib, _dest(tmp_path))
    done = []
    sched = S.Scheduler(lambda: lib, first=0.05, every=0.05, on_done=lambda kind, rep: done.append(kind))
    sched.start()
    try:
        deadline = time.time() + 20
        while not done and time.time() < deadline:
            time.sleep(0.05)
    finally:
        sched.stop()
    assert done == ["done"] and S.status(lib)["last"]["files"] > 5


def test_a_damaged_file_is_caught_by_its_checksum(lib, tmp_path):
    r = S.run(lib, _dest(tmp_path))
    store = Path(r["store"])
    assert S.verify(store, r["id"]) == {"ok": True, "id": r["id"], "files": r["files"], "damaged": [], "missing": []}
    sha = hashlib.sha256(PDF).hexdigest()
    obj = store / "objects" / sha[:2] / sha
    os.chmod(obj, 0o600)
    raw = bytearray(obj.read_bytes())
    raw[5000] ^= 0xFF                                         # one flipped byte, the same size
    obj.write_bytes(bytes(raw))
    v = S.verify(store, r["id"])
    assert not v["ok"] and v["damaged"] == ["documents/PDFs/paper-a.pdf"] and v["missing"] == []
    # a restore of it says which file is not right, and restores the rest
    rep = S.restore(store, r["id"], tmp_path / "restored", live=list(lib.roots.values()))
    assert not rep["ok"] and [f["file"] for f in rep["failed"]] == ["documents/PDFs/paper-a.pdf"]
    assert rep["verified"] == rep["files"] - 1
    # a manifest that was changed is refused outright
    mp = store / "snapshots" / r["id"] / "manifest.json"
    mp.write_bytes(mp.read_bytes().replace(b"paper-b.pdf", b"paper-x.pdf"))
    with pytest.raises(S.BackupError, match="damaged"):
        S.verify(store, r["id"])


def test_backup_that_does_not_read_back_right_is_not_kept(lib, tmp_path, monkeypatch):
    dest = _dest(tmp_path)
    S.set_destination(lib, dest)
    real = S._copy_in

    def bad_copy(store, src):
        sha, n = real(store, src)
        if str(src).endswith("paper-a.pdf"):   # the drive wrote something else than it was given
            p = S._obj(store, sha)
            os.chmod(p, 0o600)
            p.write_bytes(b"\0" * n)
        return sha, n
    monkeypatch.setattr(S, "_copy_in", bad_copy)
    with pytest.raises(S.BackupError, match="not what was written"):
        S.run(lib, dest)
    store = S.store_dir(lib, dest)
    assert S.snapshot_ids(store) == [] and S.status(lib)["error"]
    monkeypatch.setattr(S, "_copy_in", real)
    r = S.run(lib, dest)                                      # the next one is whole
    assert S.verify(store, r["id"])["ok"] and S.status(lib)["error"] is None


def test_restore_into_a_new_folder_is_byte_for_byte_and_never_touches_the_live_library(lib, tmp_path):
    r = S.run(lib, _dest(tmp_path))
    store = Path(r["store"])
    live = _tree(tmp_path / "lib")
    live_times = {p: p.stat().st_mtime_ns for p in (tmp_path / "lib").rglob("*") if p.is_file()}
    # never over the live library, into it, around it, into the backup folder, or into a folder with things in it
    full = tmp_path / "full"
    full.mkdir()
    (full / "x").write_text("mine")
    for bad in (lib.vault, lib.roots["documents"], lib.vault / "new", tmp_path / "lib", tmp_path, store / "x", full):
        with pytest.raises(S.BackupError):
            S.restore(store, r["id"], bad, live=list(lib.roots.values()))
    assert (full / "x").read_text() == "mine"
    into = tmp_path / "restored"
    rep = S.restore(store, r["id"], into, live=list(lib.roots.values()))
    assert rep["ok"] and rep["verified"] == rep["files"] == r["files"] and rep["failed"] == []
    assert json.loads((into / "restore-report.json").read_text())["ok"]
    # every file, by its hash, against the manifest and against the live library as it was backed up
    m = S.read_manifest(store, r["id"])
    adjusted = set(rep["adjusted"])
    assert adjusted == {"library/state/library.json", "documents/.research-brain.json"}
    for f in m["files"]:
        key = f"{f['root']}/{f['path']}"
        if key in adjusted:
            continue
        got = hashlib.sha256((into / f["root"] / f["path"]).read_bytes()).hexdigest()
        src = lib.roots[f["root"]] / f["path"]
        assert got == f["sha256"], key
        if key != "library/state/backup.json":  # (the live one now also holds this backup's report)
            assert got == hashlib.sha256(src.read_bytes()).hexdigest(), key
            assert (into / f["root"] / f["path"]).stat().st_mtime_ns == f["mtime_ns"]
    restored = {k for k in _tree(into) if k != "restore-report.json"}
    assert restored == {f"{f['root']}/{f['path']}" for f in m["files"]}, "something extra or missing in the restore"
    # the restored library points at its own folders, not the live ones
    assert json.loads((into / "library/state/library.json").read_text()) == {"documents": str(into / "documents")}
    assert json.loads((into / "documents/.research-brain.json").read_text())["library"] == str(into / "library")
    from research_brain import paths
    assert paths.documents_dir(into / "library") == into / "documents"
    # the live library: not one byte, not one time changed
    assert _tree(tmp_path / "lib") == live
    assert {p: p.stat().st_mtime_ns for p in (tmp_path / "lib").rglob("*") if p.is_file()} == live_times
    # an earlier snapshot can be chosen, and a second restore needs another new folder
    with pytest.raises(S.BackupError, match="already has things"):
        S.restore(store, r["id"], into, live=list(lib.roots.values()))
    with pytest.raises(S.BackupError):
        S.restore(store, "20200101-000000", tmp_path / "r2")


def test_restore_repoints_a_papers_folder_and_a_library_that_holds_its_documents(tmp_path, monkeypatch):
    monkeypatch.delenv("RB_DOCUMENTS_DIR", raising=False)
    vault, pdfs = tmp_path / "v", tmp_path / "Research papers"
    for d in (vault / "state", vault / "Papers", pdfs):
        d.mkdir(parents=True)
    (vault / "state" / "library.json").write_text(json.dumps({"documents": str(vault)}))
    (vault / "state" / "papers.json").write_text(json.dumps({"folder": str(pdfs), "online_only": False}))
    (vault / "Papers" / "A.md").write_text("a")
    (pdfs / "a.pdf").write_bytes(b"%PDF a")
    lib = S.library_of(vault)
    assert set(lib.roots) == {"library", "papers"}
    r = S.run(lib, _dest(tmp_path))
    into = tmp_path / "back"
    rep = S.restore(Path(r["store"]), r["id"], into, live=list(lib.roots.values()))
    assert rep["ok"] and (into / "papers" / "a.pdf").read_bytes() == b"%PDF a"
    assert json.loads((into / "library/state/library.json").read_text()) == {"documents": str(into / "library")}
    assert json.loads((into / "library/state/papers.json").read_text()) == {"folder": str(into / "papers"), "online_only": False}
    from research_brain import papers
    assert papers.folder_for(into / "library") == into / "papers"


def test_a_drive_without_hard_links_backs_up_and_restores_the_same(lib, tmp_path, monkeypatch):
    def no_links(src, dst):
        raise OSError(1, "Operation not permitted")          # exFAT, FAT, many network shares
    monkeypatch.setattr(S, "_link", no_links)
    dest = _dest(tmp_path)
    r1 = S.run(lib, dest, now=dt.datetime(2026, 12, 1, 9).astimezone())
    store = Path(r1["store"])
    assert r1["ok"] and not r1["browsable"] and not (store / "snapshots" / r1["id"] / "files").exists()
    r2 = S.run(lib, dest, now=dt.datetime(2026, 12, 2, 9).astimezone())
    assert r2["copied_bytes"] < 5000, "without hard links an unchanged PDF must still not be copied again"
    assert S.verify(store, r2["id"])["ok"]
    rep = S.restore(store, r2["id"], tmp_path / "restored", live=list(lib.roots.values()))
    assert rep["ok"] and (tmp_path / "restored" / "documents" / "PDFs" / "paper-a.pdf").read_bytes() == PDF


def test_a_hostile_manifest_cannot_write_outside_the_restore_folder(lib, tmp_path):
    r = S.run(lib, _dest(tmp_path))
    store = Path(r["store"])
    mp = store / "snapshots" / r["id"] / "manifest.json"
    m = json.loads(mp.read_text())
    m["files"][0]["path"] = "../../escaped.txt"
    raw = json.dumps(m).encode()
    mp.write_bytes(raw)
    (mp.parent / "manifest.sha256").write_text(hashlib.sha256(raw).hexdigest())
    with pytest.raises(S.BackupError, match="should not"):
        S.restore(store, r["id"], tmp_path / "restored")
    assert not (tmp_path / "escaped.txt").exists() and not (tmp_path / "restored").exists()


def test_choices_not_now_asks_again_in_a_week_and_off_stays_off(lib):
    assert S.status(lib, notes=0)["ask"] is False            # an empty library: nothing to ask about yet
    assert S.status(lib, notes=3)["ask"] is True and S.status(lib)["choice"] is None
    S.set_choice(lib, "later")
    st = S.status(lib, notes=3)
    assert st["choice"] == "later" and st["ask"] is False
    after = dt.datetime.fromisoformat(st["ask_after"])
    assert dt.timedelta(days=6, hours=23) < after - dt.datetime.now().astimezone() <= dt.timedelta(days=7)
    S.save_config(lib.vault, {"ask_after": (dt.datetime.now().astimezone() - dt.timedelta(minutes=1)).isoformat()})
    assert S.status(lib, notes=3)["ask"] is True             # a week later: once more
    S.set_choice(lib, "off")
    st = S.status(lib, notes=3)
    assert st["choice"] == "off" and st["ask"] is False and st["next"] is None


# ---------------------------------------------------------------- the HTTP side
@pytest.fixture()
def client(monkeypatch, tmp_path):
    from fastapi.testclient import TestClient
    from rb_app import load_server
    monkeypatch.setenv("RB_DATA_DIR", str(tmp_path / "data"))
    srv = load_server(monkeypatch, tmp_path, RB_MEMORY_WATCH="0", RB_WATCH="0", RB_BACKUP_SCHEDULER="0")
    with TestClient(srv.app) as c:
        c.srv = srv
        yield c


def _wait(c, key, timeout=30):
    deadline = time.time() + timeout
    while time.time() < deadline:
        st = c.get("/api/backup").json()
        if key(st):
            return st
        time.sleep(0.05)
    raise AssertionError(f"timed out: {st}")


def test_api_set_run_list_and_restore(client, tmp_path):
    c = client
    st = c.get("/api/backup").json()
    assert st["choice"] is None and st["ask"] is False and st["destination"] is None   # an empty library
    assert c.post("/api/backup/run").status_code == 400
    c.post("/api/notes", json={"type": "note", "title": "Something worth keeping", "body": "text"})
    assert c.get("/api/backup").json()["ask"] is True
    vault = Path(c.srv.store.root)
    r = c.put("/api/backup", json={"destination": str(vault / "inside")})
    assert r.status_code == 400 and "inside" in r.json()["detail"]
    assert c.put("/api/backup", json={"choice": "later"}).json()["ask"] is False
    assert c.put("/api/backup", json={"choice": "off"}).json()["choice"] == "off"
    dest = tmp_path / "drive"
    dest.mkdir()
    st = c.put("/api/backup", json={"destination": str(dest)}).json()
    assert st["choice"] == "set" and st["destination"] == str(dest) and st["due"] and "same drive" in st["warning"]
    assert c.post("/api/backup/run").status_code == 202
    st = _wait(c, lambda s: s["last"] and not s["running"])
    assert st["last"]["ok"] and st["last"]["files"] >= 1 and st["due"] is False and st["next"]
    snaps = c.get("/api/backup/snapshots").json()
    assert [s["id"] for s in snaps["snapshots"]] == [st["last"]["id"]]
    assert c.post("/api/backup/restore", json={"snapshot": st["last"]["id"], "into": str(vault)}).status_code == 400
    assert c.post("/api/backup/restore", json={"snapshot": "nope", "into": str(tmp_path / "r")}).status_code == 400
    into = tmp_path / "restored"
    assert c.post("/api/backup/restore", json={"snapshot": st["last"]["id"], "into": str(into)}).status_code == 202
    job = _wait(c, lambda s: s["job"] and not s["job"]["running"])["job"]
    assert job["report"]["ok"] and job["report"]["verified"] == job["report"]["files"] == st["last"]["files"]
    assert any(p.name == "Something worth keeping.md" for p in into.rglob("*.md"))


def test_fig_target_follows_the_library():
    """The journal a figure is drawn for (rb.figTarget) is one of the keys the page keeps in the library."""
    import re
    src = (Path(__file__).resolve().parents[1] / "static" / "settings.js").read_text(encoding="utf-8")
    sync = re.search(r"const SYNC = /(\^\(.*?\)\$)/;", src).group(1)
    assert re.fullmatch(sync.replace("\\.", r"\."), "figTarget") and re.fullmatch(sync, "theme")
    assert not re.fullmatch(sync, "figTargetX")


def test_ui_state_keeps_the_figure_target(client):
    tgt = {"venue": "nature", "col": "single"}
    assert client.put("/api/ui-state", json={"state": {"figTarget": tgt}}).json()["state"]["figTarget"] == tgt
    assert client.get("/api/ui-state").json()["state"]["figTarget"] == tgt
    assert json.loads((Path(client.srv.store.root) / "state" / "ui.json").read_text())["figTarget"] == tgt


# ---------------------------------------------------------------- what was stored long ago goes bad on the drive
def _spoil(store: Path, sha: str) -> Path:
    p = store / "objects" / sha[:2] / sha
    os.chmod(p, 0o600)
    p.write_bytes(b"x" + p.read_bytes()[1:])  # as long as it was: only reading it can tell
    os.utime(p, (1, 1))
    return p


def test_a_stored_file_gone_bad_is_found_and_made_again_from_the_library(lib, tmp_path):
    first = S.run(lib, _dest(tmp_path))
    store = Path(first["store"])
    sha = next(f["sha256"] for f in S.read_manifest(store, first["id"])["files"] if f["path"] == "PDFs/paper-a.pdf")
    p = _spoil(store, sha)
    r = S.run(lib, _dest(tmp_path), now=S._now() + S.dt.timedelta(days=1))
    assert r["ok"] and r["mended"] == ["documents/PDFs/paper-a.pdf"] and r["damaged"] == [] and r["verified"]
    assert hashlib.sha256(p.read_bytes()).hexdigest() == sha and not list(p.parent.glob("*.bad"))
    assert S.verify(store, r["id"])["ok"] and S.verify(store, first["id"])["ok"]
    assert "paper-a.pdf" in S.fsio.NOTICES[-1] and "may be failing" in S.fsio.NOTICES[-1]


def test_the_good_copy_stays_when_the_bad_one_cannot_be_deleted(lib, tmp_path, monkeypatch):
    first = S.run(lib, _dest(tmp_path))
    store = Path(first["store"])
    sha = next(f["sha256"] for f in S.read_manifest(store, first["id"])["files"] if f["path"] == "PDFs/paper-a.pdf")
    p, unlink = _spoil(store, sha), Path.unlink

    def held(self, *a, **k):
        if self.name.endswith(".bad"):
            raise PermissionError(13, "held by another program", str(self))
        return unlink(self, *a, **k)
    monkeypatch.setattr(Path, "unlink", held)
    r = S.run(lib, _dest(tmp_path), now=S._now() + S.dt.timedelta(days=1))
    assert hashlib.sha256(p.read_bytes()).hexdigest() == sha
    assert r["mended"] == ["documents/PDFs/paper-a.pdf"] and r["damaged"] == []
    assert S.verify(store, r["id"])["ok"]


def test_a_stored_file_gone_bad_that_the_library_no_longer_has_is_said(lib, tmp_path):
    first = S.run(lib, _dest(tmp_path))
    store = Path(first["store"])
    sha = next(f["sha256"] for f in S.read_manifest(store, first["id"])["files"] if f["path"] == "PDFs/paper-a.pdf")
    _spoil(store, sha)
    (lib.roots["documents"] / "PDFs" / "paper-a.pdf").unlink()
    r = S.run(lib, _dest(tmp_path), now=S._now() + S.dt.timedelta(days=1))
    assert r["ok"] and r["mended"] == [] and r["damaged"] == ["documents/PDFs/paper-a.pdf"]


def test_a_backup_reads_a_part_of_what_is_stored_in_turn_and_says_so(lib, tmp_path, monkeypatch):
    first = S.run(lib, _dest(tmp_path))
    assert first["checked_files"] == 0 and first["verified"]  # all of it was new, and read back
    monkeypatch.setattr(S, "CHECK", 1)
    objects = [p for p in (Path(first["store"]) / "objects").glob("??/*")]
    for i, p in enumerate(objects):
        os.utime(p, (i + 1, i + 1))
    for n in (1, 2):
        r = S.run(lib, _dest(tmp_path), now=S._now() + S.dt.timedelta(days=n))
        assert r["checked_files"] == 1 and r["checked_bytes"] == objects[n - 1].stat().st_size and not r["verified"]
        assert objects[n - 1].stat().st_mtime > 1000 and objects[n].stat().st_mtime < 1000
        assert S.read_manifest(Path(r["store"]), r["id"])["verified"] is False


def test_files_of_yours_that_a_backup_leaves_out_are_counted(lib, tmp_path):
    (lib.roots["documents"] / "Notes" / "data.tmp").write_text("a file of mine")
    r = S.run(lib, _dest(tmp_path))
    assert r["left_out"]["temporary"] == 1  # state/writing.tmp is the app's own
