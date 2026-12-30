"""A backup never deletes the last good copy of anything because of something it could not see or check
(app/snapshots.py), a person hears about a backup that is not made, and a restore that is cut off points nowhere else.

Run:  .venv/bin/python -m pytest -q tests/test_backup_keeps.py
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import shutil
from pathlib import Path

import pytest

from research_brain import acquire, fsio
from research_brain import snapshots as S

DAY0 = dt.datetime(2026, 6, 1, 9, 0).astimezone()   # a Monday


@pytest.fixture()
def lib(tmp_path, monkeypatch):
    monkeypatch.delenv("RB_DOCUMENTS_DIR", raising=False)
    monkeypatch.setattr(fsio, "NOTICES", [])
    vault, docs = tmp_path / "lib" / "vault", tmp_path / "lib" / "docs"
    for d in (vault / "state", docs / "Notes", docs / "PDFs", tmp_path / "drive"):
        d.mkdir(parents=True)
    (vault / "state" / "library.json").write_text(json.dumps({"documents": str(docs)}))
    (docs / ".research-brain.json").write_text(json.dumps({"library": str(vault), "what": "x"}))
    for i in range(5):
        (docs / "Notes" / f"n{i}.md").write_text(f"note {i} v1")
        (docs / "PDFs" / f"p{i}.pdf").write_bytes(b"%PDF" + bytes([i]) * 3000)
    return S.library_of(vault)


def _run(lib, tmp_path, days=0, hours=0):
    return S.run(S.library_of(lib.vault), tmp_path / "drive", now=DAY0 + dt.timedelta(days=days, hours=hours))


def _docs(lib) -> Path:
    return lib.roots["documents"]


def _sha(data) -> str:
    return hashlib.sha256(data if isinstance(data, bytes) else data.encode()).hexdigest()


def _listed(store, sid) -> dict:
    return {f"{f['root']}/{f['path']}": f for f in S.read_manifest(Path(store), sid)["files"]}


def _spoil(store, sha) -> Path:
    p = S._obj(Path(store), sha)
    os.chmod(p, 0o600)
    p.write_bytes(b"#" + p.read_bytes()[1:])
    return p


# ---------------------------------------------------------------- a folder of the library that is away
def test_a_missing_documents_folder_stops_the_backup_and_nothing_is_thinned(lib, tmp_path):
    first = _run(lib, tmp_path)
    away = _docs(lib).rename(tmp_path / "unplugged")
    for days, hours in ((0, 5), (9, 0), (70, 0)):
        with pytest.raises(S.BackupError) as e:
            _run(lib, tmp_path, days, hours)
        assert str(_docs(lib)) in str(e.value) and "drive" in str(e.value) and not isinstance(e.value, S.Skipped)
    assert S.snapshot_ids(Path(first["store"])) == [first["id"]] and S.verify(Path(first["store"]), first["id"])["ok"]
    away.rename(_docs(lib))                                  # back again: nothing else is needed
    assert _run(lib, tmp_path, 71)["files"] == first["files"]


def test_a_missing_papers_folder_stops_the_backup_too(lib, tmp_path):
    pdfs = tmp_path / "my pdfs"
    shutil.move(_docs(lib) / "PDFs", pdfs)
    (lib.vault / "state" / "papers.json").write_text(json.dumps({"folder": str(pdfs)}))
    first = _run(lib, tmp_path)
    shutil.move(pdfs, tmp_path / "unplugged")
    with pytest.raises(S.BackupError, match="PDFs"):
        _run(lib, tmp_path, 40)
    assert S.snapshot_ids(Path(first["store"])) == [first["id"]]


@pytest.mark.parametrize("marked", [False, True])
def test_a_documents_folder_the_app_made_anew_is_not_taken_for_the_library(lib, tmp_path, marked):
    """The app makes the folder again when it is missing: at once without its mark, and with it at the next start."""
    first = _run(lib, tmp_path)
    shutil.move(_docs(lib), tmp_path / "unplugged")
    (_docs(lib) / "Notes").mkdir(parents=True)
    if marked:
        (_docs(lib) / ".research-brain.json").write_text(json.dumps({"library": str(lib.vault), "what": "x"}))
        (_docs(lib) / "Notes" / "written since.md").write_text("new")
    with pytest.raises(S.BackupError) as e:
        _run(lib, tmp_path, 0, 5)
    assert "another folder for the backups" in str(e.value) or "start research brain again" in str(e.value)
    assert S.snapshot_ids(Path(first["store"])) == [first["id"]]
    (tmp_path / "drive 2").mkdir()                           # it was meant: a new backup folder takes it as it is
    assert S.run(S.library_of(lib.vault), tmp_path / "drive 2", now=DAY0)["ok"]


def test_deleting_and_renaming_in_a_small_library_is_no_reason_to_stop(lib, tmp_path):
    for i in range(1, 5):
        (_docs(lib) / "Notes" / f"n{i}.md").unlink()
        (_docs(lib) / "PDFs" / f"p{i}.pdf").unlink()
    (_docs(lib) / "PDFs" / "p0.pdf").unlink()
    _run(lib, tmp_path)
    (_docs(lib) / "Notes" / "n0.md").unlink()
    (_docs(lib) / "Notes" / "another title.md").write_text("and other words")
    assert _run(lib, tmp_path, 1)["ok"]
    (lib.vault / ".trash" / "n0-1").mkdir(parents=True)       # deleted in the app: it is in the trash
    (_docs(lib) / "Notes" / "another title.md").rename(lib.vault / ".trash" / "n0-1" / "n0.md")
    assert _run(lib, tmp_path, 2)["ok"]


# ---------------------------------------------------------------- what can't be seen just now
def test_what_is_in_a_folder_that_cannot_be_listed_stays_in_the_backup(lib, tmp_path, monkeypatch):
    first = _run(lib, tmp_path)
    real = os.scandir

    def scandir(p):
        if str(p).endswith(f"docs{os.sep}Notes"):
            raise PermissionError(13, "Permission denied")
        return real(p)
    monkeypatch.setattr(S.os, "scandir", scandir)
    for days in (1, 9, 40, 70):
        r = _run(lib, tmp_path, days)
        got = _listed(r["store"], r["id"])
        assert got["documents/Notes/n0.md"]["kept_from"] == first["id"] and r["left_out"]["kept"] == 5
    assert S.verify(Path(r["store"]), r["id"])["ok"]


def test_a_pdf_that_became_online_only_stays_in_the_backup(lib, tmp_path, monkeypatch):
    first = _run(lib, tmp_path)
    os.utime(_docs(lib) / "PDFs" / "p0.pdf", ns=(10**18, 10**18))  # (Windows lists files without their number)
    monkeypatch.setattr(acquire, "cloud_only", lambda st: st.st_mtime_ns == 10**18)
    for days in (1, 9, 40, 70):
        r = _run(lib, tmp_path, days)
    assert _listed(r["store"], r["id"])["documents/PDFs/p0.pdf"]["kept_from"] == first["id"]
    assert r["left_out"]["online_only"] == 1 and r["left_out"]["kept"] == 1


# ---------------------------------------------------------------- what is renamed meanwhile
@pytest.mark.parametrize("was,to", [("n1.md", "n1 renamed.md"), ("n1.md", "A folder/n1.md"), ("A folder/n1.md", "n1.md")])
def test_a_note_renamed_while_the_backup_runs_is_in_it_once(lib, tmp_path, monkeypatch, was, to):
    real, notes = S._hash_file, _docs(lib) / "Notes"
    (notes / "A folder").mkdir()
    (notes / "n1.md").rename(notes / was)
    _run(lib, tmp_path)

    def hash_file(p):
        if str(p).endswith("n0.md") and (notes / was).exists():
            (notes / was).rename(notes / to)
        return real(p)
    monkeypatch.setattr(S, "_hash_file", hash_file)
    r = _run(lib, tmp_path, 0, 1)
    names = [k for k in _listed(r["store"], r["id"]) if "n1" in k]
    assert names == [f"documents/Notes/{to}"]


def test_a_note_whose_name_never_stands_still_keeps_its_last_copy(lib, tmp_path, monkeypatch):
    _run(lib, tmp_path)
    real, names = S._hash_file, iter(range(1000))

    def hash_file(p):
        if "n1" in str(p):
            Path(p).rename(Path(p).with_name(f"n1 {next(names)}.md"))
        return real(p)
    monkeypatch.setattr(S, "_hash_file", hash_file)
    r = _run(lib, tmp_path, 0, 1)
    assert "documents/Notes/n1.md" in _listed(r["store"], r["id"]) and r["left_out"]["changed_while_reading"] >= 1
    assert r["removed"] == []


# ---------------------------------------------------------------- thinning acts only on lists that check out
def _list(store, sid) -> Path:
    p = Path(store) / "snapshots" / sid / "manifest.json"
    os.chmod(p, 0o600)
    return p


def test_a_wrong_hash_in_an_older_list_deletes_nothing_and_is_said(lib, tmp_path):
    first = _run(lib, tmp_path)
    store, old = Path(first["store"]), _sha("note 0 v1")
    (_docs(lib) / "Notes" / "n0.md").write_text("note 0 v2")
    m = _list(store, first["id"])
    m.write_text(m.read_text().replace(old, old[:-1] + ("0" if old[-1] != "0" else "1")))
    r = _run(lib, tmp_path, 1)
    assert S._obj(store, old).exists() and r["damaged_lists"] == [first["id"]]
    assert [s.get("damaged", False) for s in S.snapshots(store)] == [False, True]
    _run(lib, tmp_path, 2)
    said = [n for n in fsio.NOTICES if "list of files" in n]
    assert len(said) == 1 and str(store / "snapshots" / first["id"]) in said[0]
    S._rmtree(store / "snapshots" / first["id"])              # what it says to do: then the thinning goes on
    r = _run(lib, tmp_path, 3)
    assert r["damaged_lists"] == [] and not S._obj(store, old).exists()


def test_a_damaged_list_takes_no_whole_backups_place(lib, tmp_path):
    first, second = _run(lib, tmp_path), _run(lib, tmp_path, 1)   # one week
    (_docs(lib) / "Notes" / "n0.md").unlink()
    m = _list(first["store"], second["id"])
    m.write_text(m.read_text()[:-40])
    r = _run(lib, tmp_path, 12)
    assert first["id"] not in r["removed"] and "documents/Notes/n0.md" in _listed(first["store"], first["id"])


def test_the_newest_list_being_damaged_the_one_before_says_what_there_was(lib, tmp_path):
    first, second = _run(lib, tmp_path), _run(lib, tmp_path, 1)
    m = _list(first["store"], second["id"])
    m.write_text(m.read_text()[:-40])
    shutil.rmtree(_docs(lib) / "Notes")
    shutil.rmtree(_docs(lib) / "PDFs")
    with pytest.raises(S.BackupError):
        _run(lib, tmp_path, 2)
    assert first["id"] in S.snapshot_ids(Path(first["store"]))


def test_a_list_that_does_not_read_back_right_is_not_kept(lib, tmp_path, monkeypatch):
    first = _run(lib, tmp_path)
    real = fsio.replace

    def replace(a, b, *more, **k):
        real(a, b, *more, **k)
        if Path(b).parent.name == "snapshots":               # the drive wrote something else than it was given
            m = Path(b) / "manifest.json"
            m.write_bytes(m.read_bytes()[:-1] + b"#")
    monkeypatch.setattr(fsio, "replace", replace)
    with pytest.raises(S.BackupError, match="not what was written"):
        _run(lib, tmp_path, 0, 5)
    assert S.snapshot_ids(Path(first["store"])) == [first["id"]]


def test_restoring_without_naming_a_backup_takes_the_newest_whole_one(lib, tmp_path, capsys):
    from research_brain import cli
    first, second = _run(lib, tmp_path), _run(lib, tmp_path, 1)
    m = _list(first["store"], second["id"])
    m.write_text(m.read_text()[:-40])
    assert cli.main(["restore", "--from", str(tmp_path / "drive"), "--into", str(tmp_path / "back")]) == 0
    said = capsys.readouterr()
    assert first["id"] in said.out and "damaged" in said.err


# ---------------------------------------------------------------- what is said about damage
def test_a_bad_earlier_version_is_not_called_the_loss_of_the_file(lib, tmp_path):
    first = _run(lib, tmp_path)
    (_docs(lib) / "Notes" / "n0.md").write_text("v2")
    _spoil(first["store"], _sha("note 0 v1"))
    r = _run(lib, tmp_path, 1)
    assert r["damaged"] == [] and r["damaged_version"] == ["documents/Notes/n0.md"]
    assert "No good copy" not in fsio.NOTICES[-1] and "one version" in fsio.NOTICES[-1].lower() and "n0.md" in fsio.NOTICES[-1]


def test_a_stored_file_missing_from_an_older_backup_is_said(lib, tmp_path):
    first = _run(lib, tmp_path)
    (_docs(lib) / "Notes" / "n0.md").write_text("v2")
    (_docs(lib) / "Notes" / "n1.md").unlink()
    for i in (0, 1):
        stored = S._obj(Path(first["store"]), _sha(f"note {i} v1"))
        os.chmod(stored, 0o600)  # (Windows deletes no read-only file)
        stored.unlink()
    r = _run(lib, tmp_path, 1)
    assert r["damaged_version"] == ["documents/Notes/n0.md"] and r["damaged"] == ["documents/Notes/n1.md"]


@pytest.mark.parametrize("missing", [False, True])
def test_a_stored_file_made_good_again_is_good_in_the_older_backups_folder_too(lib, tmp_path, missing):
    first = _run(lib, tmp_path)
    if not first["browsable"]:
        pytest.skip("no hard links here")
    p = _spoil(first["store"], _sha("note 0 v1"))
    if missing:
        p.unlink()
    r = _run(lib, tmp_path, 1)
    assert r["mended"] == ["documents/Notes/n0.md"]
    notes = Path(first["store"]) / "snapshots" / first["id"] / "files" / "documents" / "Notes"
    assert (notes / "n0.md").read_text() == "note 0 v1" and len(list(notes.iterdir())) == 5


# ---------------------------------------------------------------- a backup that is not made is said
def test_a_backup_that_fails_is_said_once_for_as_long_as_it_lasts(lib, tmp_path, monkeypatch):
    S.set_destination(lib, tmp_path / "drive")
    assert S.overdue(lib.vault) is None
    S.run(lib)
    assert S.overdue(lib.vault) is None
    real = S._copy_in
    monkeypatch.setattr(S, "_copy_in", lambda *a: (_ for _ in ()).throw(S._DestError(OSError(28, "No space left on device"))))
    said = set()
    for i in range(3):
        (_docs(lib) / "Notes" / "n0.md").write_text(f"more {i}")
        with pytest.raises(S.BackupError):
            S.run(lib, now=S._now() + dt.timedelta(hours=i))
        said.add(S.overdue(lib.vault))
    assert len(said) == 1 and "is full" in next(iter(said))
    monkeypatch.setattr(S, "_copy_in", real)
    S.run(lib)
    assert S.overdue(lib.vault) is None


def test_a_drive_that_is_away_is_said_after_a_week(lib, tmp_path):
    S.set_destination(lib, tmp_path / "drive")
    S.run(lib)
    (tmp_path / "drive").rename(tmp_path / "unplugged")
    now = S._now()
    for days, said in ((2, False), (8, True), (100, True)):
        with pytest.raises(S.Skipped):
            S.run(lib, now=now + dt.timedelta(days=days))
        got = S.overdue(lib.vault, now + dt.timedelta(days=days))
        assert bool(got) is said
    assert "has not been backed up since" in got and str(tmp_path / "drive") in got
    assert S.overdue(lib.vault, now + dt.timedelta(days=9)) == got   # the same words: told once
    S.set_choice(lib, "off")
    assert S.overdue(lib.vault, now + dt.timedelta(days=100)) is None


def test_the_window_is_told(monkeypatch, tmp_path):
    from fastapi.testclient import TestClient
    from rb_app import load_server
    monkeypatch.setenv("RB_DATA_DIR", str(tmp_path / "data"))
    srv = load_server(monkeypatch, tmp_path, RB_MEMORY_WATCH="0", RB_WATCH="0", RB_BACKUP_SCHEDULER="0")
    with TestClient(srv.app) as c:
        S.save_config(srv.store.root, {"choice": "set", "destination": str(tmp_path / "gone"), "last": {"at": S._iso(S._now() - dt.timedelta(days=100))},
                                       "skipped": {"at": S._iso(S._now()), "why": "The folder can't be reached."}})
        told = [n for n in c.get("/api/status").json()["told"] if "backed up since" in n["text"]]
        assert len(told) == 1 and told == [n for n in c.get("/api/status").json()["told"] if "backed up since" in n["text"]]
        assert c.get("/api/backup").json()["overdue"] == told[0]["text"]


# ---------------------------------------------------------------- a drive that is away
def test_the_folder_an_unplugged_drive_leaves_behind_is_not_the_drive(lib, tmp_path, monkeypatch):
    """Linux: the folder a drive was mounted on stays when the drive is gone, and is then on the computer's own disk."""
    away = []
    monkeypatch.setattr(S, "same_volume", lambda a, b: bool(away))
    S.set_destination(lib, tmp_path / "drive")
    S.run(lib)
    shutil.move(tmp_path / "drive", tmp_path / "unplugged")
    (tmp_path / "drive" / S.FOLDER).mkdir(parents=True)
    away.append(True)
    with pytest.raises(S.Skipped, match="drive"):
        S.run(lib)
    assert S.status(lib)["reachable"] is False and not list((tmp_path / "drive" / S.FOLDER).iterdir())
    S.set_destination(lib, tmp_path / "drive")               # chosen again: it is meant
    assert S.run(lib)["ok"]


def test_a_drive_that_goes_away_during_a_backup_gets_none_made_in_its_place(lib, tmp_path, monkeypatch):
    away, real = [], S._check_stored
    monkeypatch.setattr(S, "same_volume", lambda a, b: bool(away))
    monkeypatch.setattr(S, "_check_stored", lambda *a: (away.append(True), real(*a))[1])
    S.set_destination(lib, tmp_path / "drive")
    with pytest.raises(S.Skipped, match="went away"):
        S.run(lib)
    assert S.snapshot_ids(S.store_dir(lib, tmp_path / "drive")) == [] and S.status(lib)["skipped"]


# ---------------------------------------------------------------- a restore that is cut off
def test_a_restore_cut_off_at_any_point_never_points_at_the_live_library(lib, tmp_path, monkeypatch):
    pdfs = tmp_path / "my pdfs"
    shutil.move(_docs(lib) / "PDFs", pdfs)
    (lib.vault / "state" / "papers.json").write_text(json.dumps({"folder": str(pdfs)}))
    moving = ["papers folder", {"to": str(pdfs)}]             # (cut short here, and finished by the next start)
    (lib.vault / "state" / "unfinished.json").write_text(json.dumps({json.dumps(moving): moving}))
    S.set_destination(lib, tmp_path / "drive")
    _run(lib, tmp_path)
    r = _run(lib, tmp_path, 1)

    class Cut(BaseException):
        pass

    def look(into):
        from research_brain import papers, paths
        vault = into / "library"
        if vault.is_dir():
            assert into in paths.documents_dir(vault).parents and into in papers.folder_for(vault).parents
            assert S.load_config(vault).get("choice") is None
            jobs = fsio.load_json(vault / "state" / "unfinished.json")
            assert all(job == ["papers folder", {"to": str(into / "papers")}] for job in jobs.values())
        if not (into / "restore-report.json").exists():
            assert any("NOT FINISHED" in p.name for p in into.iterdir())

    for name in ("open", "_hash_file", "fsio.replace", "paths.write_json_atomic"):
        for stop in range(200):
            into, calls = tmp_path / f"r-{name}-{stop}", [0]
            owner, attr = (getattr(S, name.split(".")[0]), name.split(".")[1]) if "." in name else (S, name)
            real = getattr(owner, attr, open)

            def cut(*a, **k):
                calls[0] += 1
                if calls[0] > stop:
                    raise Cut
                return real(*a, **k)
            with monkeypatch.context() as mp:
                mp.setattr(owner, attr, cut, raising=False)
                try:
                    S.restore(Path(r["store"]), r["id"], into)
                    done = True
                except Cut:
                    done = False
            if into.exists():
                look(into)
            if done:
                break
        assert done
    assert not any("NOT FINISHED" in p.name or p.name.endswith(".restoring") for p in into.rglob("*"))
    cut_off = tmp_path / "r-open-3"
    with pytest.raises(S.BackupError, match="cut off"):
        S.restore(Path(r["store"]), r["id"], cut_off)
