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


# ---------------------------------------------------------------- one folder inside the documents folder that is gone
def test_the_notes_of_a_folder_that_is_gone_stay_in_the_backup_until_a_new_one_is_made(lib, tmp_path):
    first = _run(lib, tmp_path)
    notes = _docs(lib) / "Notes"
    away = notes.rename(tmp_path / "Notes.away")
    for days, hours in ((0, 5), (1, 0), (9, 0), (40, 0), (70, 0)):
        r = _run(lib, tmp_path, days, hours)
        assert r["away"] == [str(notes)] and r["left_out"]["kept"] == 5
        assert _listed(r["store"], r["id"])["documents/Notes/n0.md"]["kept_from"] == first["id"]
    assert S.verify(Path(r["store"]), r["id"])["ok"]
    away.rename(notes)
    r = _run(lib, tmp_path, 71)
    assert r["away"] == [] and r["left_out"]["kept"] == 0 and r["files"] == first["files"]
    shutil.rmtree(notes)
    notes.mkdir()                                            # as the window says, to go on without them
    r = _run(lib, tmp_path, 72)
    assert r["away"] == [] and not any("Notes/" in k for k in _listed(r["store"], r["id"]))


def test_a_folder_of_notes_that_is_gone_stays_in_the_backup_of_a_library_in_one_folder(tmp_path, monkeypatch):
    monkeypatch.delenv("RB_DOCUMENTS_DIR", raising=False)
    vault = tmp_path / "vault"
    for d in ("state", "Notes", "Highlights/A paper", "PDFs"):
        (vault / d).mkdir(parents=True)
    (vault / "state" / "library.json").write_text(json.dumps({"documents": str(vault)}))
    (vault / "Notes" / "a.md").write_text("a note")
    (vault / "Highlights" / "A paper" / "b.md").write_text("a highlight")
    lib = S.library_of(vault)
    (tmp_path / "drive").mkdir()
    S.run(lib, tmp_path / "drive", now=DAY0)
    shutil.rmtree(vault / "Highlights")
    r = S.run(lib, tmp_path / "drive", now=DAY0 + dt.timedelta(hours=1))
    assert r["away"] == [str(vault / "Highlights")] and "library/Highlights/A paper/b.md" in _listed(r["store"], r["id"])


def _library(tmp_path, monkeypatch):
    """A real one, looked at by the app: its index knows the notes."""
    from research_brain import migrate
    from research_brain.store import Store
    monkeypatch.setenv("RB_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("RB_DOCUMENTS_DIR", str(tmp_path / "docs"))
    migrate.run(tmp_path / "vault", log=lambda m: None)
    s = Store(tmp_path / "vault")
    s.create({"type": "paper", "title": "A paper", "body": "x"})
    note = s.create({"type": "note", "title": "Sheaths", "body": "mine", "tags": ["a"]})["id"]
    s.all()
    return s, note


def test_an_export_without_a_folder_of_notes_that_is_gone_is_refused(tmp_path, monkeypatch, capsys):
    from research_brain import cli, paths, vaultzip
    s, _note = _library(tmp_path, monkeypatch)
    notes = s.docs / "Notes"
    notes.rename(tmp_path / "Notes.away")
    for look in (lambda: vaultzip.plan_export(s.root), lambda: vaultzip.export_zip(s.root, tmp_path / "x.zip")):
        with pytest.raises(paths.FolderGone):
            look()
    assert cli.main(["export", str(tmp_path / "x.zip"), "--vault", str(s.root)]) == 1 and str(notes) in capsys.readouterr().err
    assert not (tmp_path / "x.zip").exists()
    notes.mkdir()                                            # as it says, to go on without them
    assert vaultzip.export_zip(s.root, tmp_path / "x.zip")["notes"] == 1
    (tmp_path / "drive").mkdir()
    notes.rmdir()                                            # a first backup has nothing of them to keep, and says so
    assert S.run(S.library_of(s.root), tmp_path / "drive")["away"] == [str(notes)]


def test_a_folder_of_notes_that_is_a_link_is_backed_up(lib, tmp_path):
    notes, real = _docs(lib) / "Notes", tmp_path / "elsewhere"
    notes.rename(real)
    try:
        notes.symlink_to(real, target_is_directory=True)
        (real / "further").symlink_to(tmp_path, target_is_directory=True)
    except OSError:
        pytest.skip("no links here")
    r = _run(lib, tmp_path)
    assert "documents/Notes/n0.md" in _listed(r["store"], r["id"]) and r["left_out"]["links"] == 1  # (the one further in)
    with pytest.raises(S.BackupError, match="inside"):
        S.check_destination(lib, real / "my backups")
    real.rename(tmp_path / "unplugged")
    r = _run(lib, tmp_path, 1)
    assert r["away"] == [str(notes)] and "documents/Notes/n0.md" in _listed(r["store"], r["id"])


def test_a_folder_whose_notes_were_moved_to_another_is_not_missed(tmp_path, monkeypatch):
    """Tidied by hand, the empty folder deleted: a restored library had those notes twice."""
    s, _ = _library(tmp_path, monkeypatch)
    s.create({"type": "question", "title": "Why"})
    lib = S.library_of(s.root)
    S.set_destination(lib, tmp_path / "drive")
    _run(lib, tmp_path)
    folder = s.docs / "Questions"
    for f in folder.glob("*.md"):
        f.rename(s.docs / "Notes" / f.name)
    folder.rmdir()
    assert S.folders_gone(s.root) == []
    r = _run(lib, tmp_path, 1)
    assert r["away"] == [] and "Notes/Why.md" in str(_listed(r["store"], r["id"])) and "Questions/Why.md" not in str(_listed(r["store"], r["id"]))


# ---------------------------------------------------------------- a note whose file was wiped or cut short
NOTE = "---\nid: n0\ntitle: Sheaths\n---\nwhat I know of them\n"


@pytest.mark.parametrize("left", ["", "\0" * 40, NOTE[:20], "---\n"], ids=["empty", "zeros", "cut", "dashes"])
def test_a_note_wiped_or_cut_short_does_not_take_the_place_of_its_last_good_copy(lib, tmp_path, left):
    f = _docs(lib) / "Notes" / "n0.md"
    f.write_text(NOTE)
    first = _run(lib, tmp_path)
    f.write_text(left)
    for hours in (1, 24, 24 * 9, 24 * 40):
        r = _run(lib, tmp_path, 0, hours)
        got = _listed(r["store"], r["id"])
        assert got["documents/Notes/n0.md"]["kept_from"] == first["id"] and r["torn"] == ["Notes/n0.md"]
        assert ("documents/Notes/n0.md.cut-short" in got) == (left == NOTE[:20])
    S.restore(Path(r["store"]), r["id"], tmp_path / "back")
    assert (tmp_path / "back" / "documents" / "Notes" / "n0.md").read_text() == NOTE
    f.write_text(NOTE + "more")
    r = _run(lib, tmp_path, 41)
    assert r["torn"] == [] and "kept_from" not in _listed(r["store"], r["id"])["documents/Notes/n0.md"]
    f.unlink()
    r = _run(lib, tmp_path, 42)
    assert not any("n0" in k for k in _listed(r["store"], r["id"]))


@pytest.mark.parametrize("name", ["memory/about.md", "attachments/plot.png", "text/p1.txt"])
def test_any_other_file_that_was_wiped_keeps_its_last_good_copy_too(lib, tmp_path, name):
    f = lib.vault / name
    f.parent.mkdir(exist_ok=True)
    f.write_bytes(b"what it held")
    first = _run(lib, tmp_path)
    for days, left in ((1, b""), (2, b"\0" * 12), (60, b"")):
        f.write_bytes(left)
        r = _run(lib, tmp_path, days)
        (path, got), = [(k, v) for k, v in _listed(r["store"], r["id"]).items() if k.endswith(name)]
        assert got["kept_from"] == first["id"] and S._obj(Path(r["store"]), got["sha256"]).read_bytes() == b"what it held", path


def test_an_empty_file_of_your_own_is_backed_up_as_it_is(lib, tmp_path):
    notes = _docs(lib) / "Notes"
    (notes / "new.md").write_text("")
    _run(lib, tmp_path)
    (notes / "n0.md").write_text("")                         # it never had properties
    r = _run(lib, tmp_path, 1)
    assert r["torn"] == [] and [_listed(r["store"], r["id"])[f"documents/Notes/{n}.md"]["size"] for n in ("new", "n0")] == [0, 0]


def test_a_folder_of_notes_that_is_gone_is_not_called_one_that_may_not_be_written_in(tmp_path, monkeypatch):
    from rb_app import load_server
    s, _note = _library(tmp_path, monkeypatch)
    (s.docs / "Notes").rename(tmp_path / "Notes.away")
    srv = load_server(monkeypatch, tmp_path, RB_MEMORY_WATCH="0", RB_WATCH="0", RB_BACKUP_SCHEDULER="0")
    assert srv.store.layout.gone and not [n for n in srv.store.notices if "may not write" in n]


def test_the_app_starts_while_the_folder_a_notes_folder_links_to_is_away(tmp_path, monkeypatch):
    from research_brain.store import Store
    s, note = _library(tmp_path, monkeypatch)
    notes, real = s.docs / "Notes", tmp_path / "elsewhere"
    notes.rename(real)
    try:
        notes.symlink_to(real, target_is_directory=True)
    except OSError:
        pytest.skip("no links here")
    assert len(Store(s.root).all()) == 2
    real.rename(tmp_path / "unplugged")
    s = Store(s.root)
    s.all()
    assert s.layout.gone == [notes] and s.exists(note)
    (tmp_path / "unplugged").rename(real)
    assert len(Store(s.root).all()) == 2


@pytest.mark.parametrize("left", [b"", bytes(3_000_000)], ids=["empty", "zeros"])
def test_a_pdf_or_a_chat_wiped_does_not_take_the_place_of_its_last_good_copy(lib, tmp_path, left):
    pdf, chat = _docs(lib) / "PDFs" / "p.pdf", lib.vault / "state" / "chats" / "library.json"
    chat.parent.mkdir(parents=True, exist_ok=True)
    pdf.write_bytes(b"%PDF my paper")
    chat.write_text('{"messages": []}')
    _run(lib, tmp_path)
    for f in (pdf, chat):
        f.write_bytes(left)
    for day in range(1, 40):
        r = _run(lib, tmp_path, day)
    kept = _listed(r["store"], r["id"])
    assert kept["documents/PDFs/p.pdf"]["sha256"] == _sha(b"%PDF my paper") and kept["library/state/chats/library.json"]["sha256"] == _sha('{"messages": []}')
    assert r["torn"] == ["PDFs/p.pdf", "state/chats/library.json"]


# ---------------------------------------------------------------- which backups are whose
def _restored(lib, tmp_path):
    S.set_destination(lib, tmp_path / "drive")
    _run(lib, tmp_path)
    r = _run(lib, tmp_path, 1)
    S.restore(Path(r["store"]), r["id"], tmp_path / "new computer")
    return r, S.library_of(tmp_path / "new computer" / "library")


def test_a_restored_library_goes_on_with_the_backups_it_came_from(lib, tmp_path):
    r, back = _restored(lib, tmp_path)
    shutil.rmtree(tmp_path / "lib")                          # the old computer is gone
    S.set_destination(back, tmp_path / "drive")
    again = S.run(back, now=DAY0 + dt.timedelta(days=2))
    assert again["store"] == r["store"] and again["snapshots"] == 3 and again["copied_bytes"] < 3000
    assert len(S.stores(tmp_path / "drive")) == 1


def test_a_restored_copy_beside_its_library_has_backups_of_its_own(lib, tmp_path):
    r, back = _restored(lib, tmp_path)
    S.set_destination(back, tmp_path / "drive")
    again = S.run(back, now=DAY0 + dt.timedelta(days=2))
    assert again["store"] != r["store"] and S.store_dir(lib, tmp_path / "drive") == Path(r["store"])
    assert len(S.snapshot_ids(Path(r["store"]))) == 2


def test_two_computers_with_the_same_library_do_not_thin_each_others_backups(lib, tmp_path, monkeypatch):
    """Restored on a laptop, the old computer still in use, one drive for both: only the later one of each day was kept."""
    r, laptop = _restored(lib, tmp_path)
    lib.vault.rename(tmp_path / "on the other one")
    monkeypatch.setattr("platform.node", lambda: "laptop")
    S.set_destination(laptop, tmp_path / "drive")
    (tmp_path / "on the other one").rename(lib.vault)
    stores = {}
    for day in range(2, 40):
        for name, one in (("old", lib), ("laptop", laptop)):
            monkeypatch.setattr("platform.node", lambda: name)
            (_docs(one) / "Notes" / f"only on {name}.md").write_text(f"day {day}")
            stores[name] = S.run(S.library_of(one.vault), now=DAY0 + dt.timedelta(days=day, hours=name == "laptop"))["store"]
    assert stores["laptop"] == r["store"] != stores["old"]                    # the restored one went on with them
    for name, store in stores.items():
        assert all(f"documents/Notes/only on {name}.md" in _listed(store, sid) for sid in S.snapshot_ids(Path(store))[:5])


def test_backups_are_found_again_after_their_settings_were_damaged(lib, tmp_path):
    S.set_destination(lib, tmp_path / "drive")
    r = _run(lib, tmp_path)
    (lib.vault / "state" / "backup.json").write_text('{"choice": "se')
    S.set_destination(lib, tmp_path / "drive")
    assert S.store_dir(lib, tmp_path / "drive") == Path(r["store"])


def test_the_backups_of_a_lost_computer_are_listed_and_restored_on_a_new_one(lib, tmp_path, monkeypatch):
    import time
    from fastapi.testclient import TestClient
    from rb_app import load_server
    r = _run(lib, tmp_path)
    monkeypatch.setenv("RB_DATA_DIR", str(tmp_path / "data"))
    srv = load_server(monkeypatch, tmp_path / "fresh", RB_MEMORY_WATCH="0", RB_WATCH="0", RB_BACKUP_SCHEDULER="0")
    with TestClient(srv.app) as c:
        c.put("/api/backup", json={"destination": str(tmp_path / "drive")})
        got = c.get("/api/backup/snapshots").json()
        assert got["snapshots"] == [] and [(o["library"], o["folder"]) for o in got["others"]] == [("vault", str(lib.vault))]
        snap = got["others"][0]["snapshots"][0]
        assert (snap["id"], snap["notes"], snap["pdfs"]) == (r["id"], 5, 5)
        ask = {"snapshot": snap["id"], "store": got["others"][0]["store"], "into": str(tmp_path / "back")}
        for store in ("", "..", "nothing-00000000"):
            assert c.post("/api/backup/restore", json={**ask, "store": store}).status_code == 400
        assert c.post("/api/backup/restore", json=ask).status_code == 202
        while (job := c.get("/api/backup").json()["job"])["running"]:
            time.sleep(0.05)
        assert job["report"]["ok"] and (tmp_path / "back" / "documents" / "Notes" / "n0.md").read_text() == "note 0 v1"


# ---------------------------------------------------------------- a full drive
def _no_room(*_a, **_k):
    raise OSError(28, "No space left on device")


def test_a_backup_that_does_not_fit_leaves_nothing_of_itself(lib, tmp_path, monkeypatch):
    first = _run(lib, tmp_path)
    before = S.store_bytes(Path(first["store"]))
    (_docs(lib) / "PDFs" / "new.pdf").write_bytes(b"%PDF new" * 500)
    (_docs(lib) / "PDFs" / "new 2.pdf").write_bytes(b"%PDF" * 700)
    damaged = Path(first["store"]) / "snapshots" / "20200101-000000"   # what is not listed by one that is damaged is not known
    damaged.mkdir()
    (damaged / "manifest.json").write_text("{")
    with monkeypatch.context() as mp:                        # the drive fills up while the list is written
        write = S.fsio.write_atomic
        mp.setattr(S.fsio, "write_atomic", lambda p, *a, **k: (_no_room if str(p).startswith(str(tmp_path / "drive")) else write)(p, *a, **k))
        with pytest.raises(S.BackupError, match="is full"):
            _run(lib, tmp_path, 1)
    assert S.store_bytes(Path(first["store"])) == before
    S._rmtree(damaged)
    with monkeypatch.context() as mp:                        # known before anything is copied
        mp.setattr(S.diskspace, "free_bytes", lambda p: 6000)
        mp.setattr(S, "_copy_in", lambda *a: pytest.fail("copied"))
        with pytest.raises(S.BackupError, match="too little room"):
            _run(lib, tmp_path, 1)
    monkeypatch.setattr(S.diskspace, "free_bytes", lambda p: 20000)
    assert _run(lib, tmp_path, 1)["ok"]


def test_a_restore_looks_for_room_first_and_says_when_the_drive_filled_up(lib, tmp_path, monkeypatch, capsys):
    from research_brain import cli
    r = _run(lib, tmp_path)
    ask = ["restore", "--from", str(tmp_path / "drive"), "--into", str(tmp_path / "back")]
    with monkeypatch.context() as mp:
        mp.setattr(shutil, "disk_usage", lambda p: shutil._ntuple_diskusage(10**9, 10**9, 100))
        assert cli.main(ask) == 1 and "not enough room" in capsys.readouterr().err and not (tmp_path / "back").exists()
    with monkeypatch.context() as mp:
        mp.setattr(S.shutil, "copyfileobj", _no_room)
        with pytest.raises(S.BackupError, match="is full.*delete that folder"):
            S.restore(Path(r["store"]), r["id"], tmp_path / "back")
    shutil.rmtree(tmp_path / "back")                         # as it says
    assert cli.main(ask) == 0


def test_the_command_line_says_what_is_wrong_with_an_export_or_import(tmp_path, monkeypatch, capsys):
    from research_brain import cli, diskspace, vaultzip
    s, _note = _library(tmp_path, monkeypatch)
    assert cli.main(["import", str(tmp_path / "nothing.zip"), "--profile", "a"]) == 1
    assert "there is no file" in capsys.readouterr().err
    ask = ["export", str(tmp_path / "x.zip"), "--vault", str(s.root)]
    with monkeypatch.context() as mp:
        mp.setattr(diskspace, "free_bytes", lambda p: 0)
        assert cli.main(ask) == 1 and "export: Not enough space" in capsys.readouterr().err
    assert cli.main(ask) == 0
    monkeypatch.setattr(vaultzip, "_new_file", _no_room)
    assert cli.main(["import", str(tmp_path / "x.zip"), "--profile", "a"]) == 1
    assert "the disk is full" in capsys.readouterr().err


# ---------------------------------------------------------------- names another system has no room for
def test_a_backup_with_names_windows_does_not_allow_is_restored_there(lib, tmp_path, monkeypatch):
    names = ["Meeting 10:30.md", "Meeting 10-30.md", "aux.md", "\\..\\..\\out.md", "why?.md"]
    if os.name != "nt":
        for n in names:
            (_docs(lib) / "Notes" / n).write_text(n)
    r = _run(lib, tmp_path)
    monkeypatch.setattr(S, "_local", lambda rel, real=S._local: real(rel, True))
    assert [S._local(f"Notes/{n}") for n in names] == [
        "Notes/Meeting 10-30.md", "Notes/Meeting 10-30.md", "Notes/_aux.md", "Notes/-..-..-out.md", "Notes/why-.md"]
    assert not any(s.get("damaged") for s in S.snapshots(Path(r["store"])))
    rep = S.restore(Path(r["store"]), r["id"], tmp_path / "back")
    assert rep["ok"] and rep["verified"] == rep["files"] == r["files"]
    if os.name != "nt":
        back = tmp_path / "back" / "documents" / "Notes"
        assert rep["renamed_count"] == 4 and {f["as"] for f in rep["renamed"]} == {
            f"documents/{n}" for n in ("Notes/Meeting 10-30 2.md", "Notes/_aux.md", "Notes/-..-..-out.md", "Notes/why-.md")}
        assert {p.read_text() for p in back.iterdir()} >= set(names)


def test_a_backup_dated_in_the_future_does_not_hold_up_the_next_ones():
    """Made while the clock was a year ahead: none was due for that year."""
    cfg = {"choice": "set", "destination": "/drive", "last": {"at": S._iso(DAY0 + dt.timedelta(days=365))}, "last_try": S._iso(DAY0 + dt.timedelta(days=365))}
    assert S.next_run(cfg, DAY0) == DAY0
    cfg["last"]["at"] = cfg["last_try"] = S._iso(DAY0)
    assert S.next_run(cfg, DAY0) == DAY0 + dt.timedelta(seconds=S.EVERY)


def test_what_stays_stored_stays_read_only_when_an_old_backup_is_deleted(lib, tmp_path, monkeypatch):
    """Windows deletes no read-only file, and that mark is shared by all links of one: taken off to delete an old backup,
    it was off the stored copy too, and an edit in a backup's folder could change every other backup."""
    _run(lib, tmp_path)
    store = next((tmp_path / "drive").rglob("objects")).parent
    real = os.unlink

    def as_windows(p, *a, **k):
        if not os.stat(p, **k).st_mode & 0o200:
            raise PermissionError(13, "Access is denied", str(p))
        return real(p, *a, **k)
    monkeypatch.setattr(S.os, "unlink", as_windows)
    _run(lib, tmp_path, hours=2)  # one of a day is kept
    assert len(list(S._lists(store))) == 1
    left = [st.st_mode & 0o222 for f, st in S._stored(store) if f.parent.name != "tmp"]
    assert left and not any(left)


@pytest.mark.parametrize("name", ["cards", "state/chats", "state/questions", "memory"])
@pytest.mark.parametrize("made_anew", [False, True])   # (as the app does when it starts)
def test_what_is_gone_with_a_folder_of_the_apps_own_stays_in_the_backup(lib, tmp_path, name, made_anew):
    f = lib.vault / name / "p1.json"
    f.parent.mkdir(parents=True)
    f.write_text('{"yours": 1}')
    kept = f"library/{name}/p1.json"
    (f.parent / "README.md").write_text("the app's")
    os.utime(f.parent / "README.md", (1e9, 1e9))
    _run(lib, tmp_path)
    shutil.move(f.parent, tmp_path / "away")
    if made_anew:
        f.parent.mkdir()
        (f.parent / "README.md").write_text("the app's")
    for days in (1, 9, 40, 60):
        r = _run(lib, tmp_path, days)
        assert r["lost"] == {name: 2 - made_anew} and kept in _listed(r["store"], r["id"])
        f.parent.mkdir(exist_ok=True)
        (f.parent / f"new{days}.json").write_text('{"since": 1}')   # work goes on in the new one
    shutil.copytree(tmp_path / "away", f.parent, dirs_exist_ok=True)   # put back
    r = _run(lib, tmp_path, 61)
    assert not r["lost"] and kept in _listed(r["store"], r["id"])
    f.unlink()   # deleted by you: the folder is the same
    r = _run(lib, tmp_path, 62)
    assert not r["lost"] and kept not in _listed(r["store"], r["id"])


@pytest.mark.parametrize("how", ["moved", "deleted"])   # (a folder deleted and made anew often gets its old place on the disk)
def test_a_lost_file_whose_name_is_used_again_stays_beside_the_new_one(lib, tmp_path, how):
    chats = lib.vault / "state" / "chats"
    chats.mkdir(parents=True)
    for n in ("general", "p1", "p2"):
        (chats / f"{n}.json").write_text(f'{{"old": "{n}"}}')
    _run(lib, tmp_path)
    shutil.copytree(chats, tmp_path / "away")
    shutil.rmtree(chats)
    chats.mkdir()
    (chats / "general.json").write_text('{"new": 1}')   # one question more in the same chat
    if how == "moved":
        shutil.copy2(tmp_path / "away" / "p1.json", chats)   # and one file is put back
    here = "library/state/chats/"
    kept = {f"{here}general.json.before-it-was-lost", here + "p2.json"} | ({here + "p1.json"} if how == "deleted" else set())
    for days in (1, 9, 40, 75):
        r = _run(lib, tmp_path, days)
        assert r["lost"] == {"state/chats": len(kept)} and kept <= set(_listed(r["store"], r["id"]))
        (chats / "general.json").write_text(f'{{"new": {days}}}')
    out = tmp_path / "restored"
    S.restore(Path(r["store"]), r["id"], out)
    assert (next(out.rglob("general.json.before-it-was-lost"))).read_text() == '{"old": "general"}'
    # what was lost is put back: nothing of it is missing any more
    for n in ("p1", "p2"):
        shutil.copy2(tmp_path / "away" / f"{n}.json", chats)
    shutil.copy2(tmp_path / "away" / "general.json", chats / "general-1.json")
    r = _run(lib, tmp_path, 76)
    assert not r["lost"] and f"{here}general.json.before-it-was-lost" not in _listed(r["store"], r["id"])
    # or the whole folder, over the new one: now it is the newer chat that is not there any more
    shutil.copytree(tmp_path / "away", chats, dirs_exist_ok=True)
    r = _run(lib, tmp_path, 77)
    out = tmp_path / "again"
    S.restore(Path(r["store"]), r["id"], out)
    assert next(out.rglob("general.json.before-it-was-lost")).read_text() == '{"new": 75}'


@pytest.mark.parametrize("name, file", [("cards", "p1.json"), ("state/chats", "p1.json"), ("state", "chats/p1.json")])
def test_a_folder_of_the_apps_that_is_a_link_to_one_elsewhere_is_copied(lib, tmp_path, name, file):
    f = lib.vault / name / file
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text("{}")
    _run(lib, tmp_path)
    shutil.move(lib.vault / name, tmp_path / "other disk")
    try:
        (lib.vault / name).symlink_to(tmp_path / "other disk", target_is_directory=True)
    except OSError:
        pytest.skip("no links here")
    r = _run(lib, tmp_path, 1)
    assert not r["lost"] and f"library/{f.relative_to(lib.vault).as_posix()}" in _listed(r["store"], r["id"])
    with pytest.raises(S.BackupError, match="own folders"):   # (each backup would take the ones before along)
        S.check_destination(lib, tmp_path / "other disk" / "backups")


def test_a_trash_folder_that_is_a_link_is_not_followed_and_is_named(lib, tmp_path):
    """What the link leads to may be anything, backups too. The report says that the trash is not in the backup."""
    far = tmp_path / "other disk"
    far.mkdir()
    (far / "secret.txt").write_text("not of the library")
    shutil.rmtree(lib.vault / ".trash", ignore_errors=True)
    try:
        (lib.vault / ".trash").symlink_to(far, target_is_directory=True)
    except OSError:
        pytest.skip("no links here")
    r = _run(lib, tmp_path)
    assert r["links"] == [".trash"] and r["left_out"]["links"] == 1
    assert not any("secret.txt" in p or ".trash" in p for p in _listed(r["store"], r["id"]))


@pytest.mark.parametrize("wiped", [b"", b"\0" * 17, b"\xff\xfe"])
def test_a_folder_whose_mark_was_wiped_is_the_same_folder(lib, tmp_path, wiped):
    cards = lib.vault / "cards"
    cards.mkdir()
    for n in ("p1", "p2", "p3"):
        (cards / f"{n}.json").write_text("{}")
    _run(lib, tmp_path)
    mark = (cards / S.MARK).read_text()
    (cards / S.MARK).write_bytes(wiped)
    (cards / "p1.json").unlink()   # deleted by you
    r = _run(lib, tmp_path, 1)
    assert not r["lost"] and "library/cards/p1.json" not in _listed(r["store"], r["id"])
    assert (cards / S.MARK).read_text() == mark


def test_only_what_was_said_to_be_lost_is_let_go(lib, tmp_path):
    for n in ("state/chats", "cards"):
        (lib.vault / n).mkdir(parents=True)
        (lib.vault / n / "p1.json").write_text(f'"{n}"')
    _run(lib, tmp_path)
    shutil.rmtree(lib.vault / "state" / "chats")
    assert _run(lib, tmp_path, 1)["lost"] == {"state/chats": 1}
    S.save_config(lib.vault, {"let_go": True})   # and the drive is away: that backup is skipped
    shutil.rmtree(lib.vault / "cards")
    r = _run(lib, tmp_path, 2)
    assert r["lost"] == {"cards": 1} and "library/cards/p1.json" in _listed(r["store"], r["id"])
    assert "library/state/chats/p1.json" not in _listed(r["store"], r["id"])


def test_the_last_chat_deleted_is_not_a_folder_that_is_gone_and_a_gone_one_can_be_let_go(lib, tmp_path):
    f = lib.vault / "state" / "chats" / "p1.json"
    f.parent.mkdir(parents=True)
    f.write_text("{}")
    _run(lib, tmp_path)
    f.unlink()
    r = _run(lib, tmp_path, 1)
    assert not r["lost"] and "library/state/chats/p1.json" not in _listed(r["store"], r["id"])
    f.write_text("{}")
    _run(lib, tmp_path, 2)
    shutil.move(f.parent, tmp_path / "away")
    assert _run(lib, tmp_path, 3)["lost"] == {"state/chats": 1}
    S.save_config(lib.vault, {"let_go": True})
    r = _run(lib, tmp_path, 4)
    assert not r["lost"] and "library/state/chats/p1.json" not in _listed(r["store"], r["id"])
    assert not _run(lib, tmp_path, 5)["lost"] and "let_go" not in S.load_config(lib.vault)


def test_the_indexs_own_files_behind_a_link_are_copied_and_kept_while_it_is_away(lib, tmp_path):
    (lib.vault / ".index").mkdir(exist_ok=True)
    (lib.vault / ".index" / "directions.json").write_text("{}")
    shutil.move(lib.vault / ".index", tmp_path / "other disk")
    try:
        (lib.vault / ".index").symlink_to(tmp_path / "other disk", target_is_directory=True)
    except OSError:
        pytest.skip("no links here")
    name = "library/.index/directions.json"
    r = _run(lib, tmp_path)
    assert name in _listed(r["store"], r["id"])
    S.check_destination(lib, tmp_path / "other disk" / "backups")   # (nothing else in there is copied)
    shutil.move(tmp_path / "other disk", tmp_path / "off")
    r = _run(lib, tmp_path, 1)
    assert name in _listed(r["store"], r["id"])


@pytest.mark.parametrize("name, file", [(".rb", "templates/t.json"), (".index", "directions.json")])
@pytest.mark.parametrize("left", ["nothing", "an empty folder"])   # (what an unplugged drive leaves, by system)
def test_what_is_behind_a_link_stays_in_the_backup_and_is_named_while_its_target_is_away(lib, tmp_path, name, file, left):
    f = lib.vault / name / file
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text("{}")
    (lib.vault / ".rb" / "manim").mkdir(parents=True, exist_ok=True)
    (lib.vault / ".rb" / "manim" / "a.py").write_text("x")
    disk, off = tmp_path / "other disk", tmp_path / "off"
    shutil.move(lib.vault / name, disk)
    try:
        (lib.vault / name).symlink_to(disk, target_is_directory=True)
    except OSError:
        pytest.skip("no links here")
    _run(lib, tmp_path)
    shutil.move(disk, off)
    if left != "nothing":
        disk.mkdir()
    for days in (1, 9, 70):
        r = _run(lib, tmp_path, days)
        assert f"library/{name}/{file}" in _listed(r["store"], r["id"])
        assert r["lost"] == ({".rb": 1, ".rb/manim": 1} if name == ".rb" else {".index": 1})
    shutil.rmtree(disk, ignore_errors=True)
    shutil.move(off, disk)   # back again, and one file deleted by you
    assert not _run(lib, tmp_path, 71)["lost"]
    f.unlink()
    r = _run(lib, tmp_path, 72)
    assert not r["lost"] and f"library/{name}/{file}" not in _listed(r["store"], r["id"])


def test_a_state_folder_whose_link_goes_nowhere_is_said_in_plain_words(lib, tmp_path):
    first = _run(lib, tmp_path)
    disk = tmp_path / "other disk"
    shutil.move(lib.vault / "state", disk)
    try:
        (lib.vault / "state").symlink_to(disk, target_is_directory=True)
    except OSError:
        pytest.skip("no links here")
    shutil.move(disk, tmp_path / "off")
    for dest in (tmp_path / "drive", None):   # (the folder set in Settings is not known either)
        with pytest.raises(S.BackupError) as e:
            S.run(lib, dest, now=DAY0 + dt.timedelta(days=1))
        assert str(lib.vault / "state") in str(e.value) and "connect the drive" in str(e.value) and S.KEPT in str(e.value)
    shutil.move(tmp_path / "off", disk)   # back again: the same history goes on
    r = _run(lib, tmp_path, 2)
    assert r["store"] == first["store"] and len(S.snapshot_ids(Path(r["store"]))) == 2


def test_a_link_that_goes_round_in_a_circle_does_not_end_the_backup(lib, tmp_path):
    (lib.vault / "notes.txt").write_text("x")
    try:
        (lib.vault / "cards").symlink_to("cards", target_is_directory=True)
    except OSError:
        pytest.skip("no links here")
    r = _run(lib, tmp_path)
    assert "library/notes.txt" in _listed(r["store"], r["id"])
