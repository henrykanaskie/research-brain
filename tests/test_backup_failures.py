"""What can go wrong during a backup (app/snapshots.py), and what must be true afterwards.

The backup drive fills up; the app is killed in the middle; a lock is left by a process that is gone; a second
window backs up at the same time; a file is locked by another program; a large file is read. In every case: a
snapshot that exists is a whole, checked one, a half one is never listed or used as the base of the next, the
earlier snapshots still check out, and the next run puts things right. Also: the first check after a start
catches up a missed day (on the scheduler's own thread), a folder of the user's called "exports" in the documents
folder is copied, and a restored library does not go on backing up by itself.

Run:  .venv/bin/python -m pytest -q tests/test_backup_failures.py
"""
from __future__ import annotations

import datetime as dt
import errno
import json
import os
import socket
import subprocess
import sys
import textwrap
import time
import tracemalloc
from pathlib import Path

import pytest

from research_brain import snapshots as S

ROOT = Path(__file__).resolve().parents[1]
PDF = b"%PDF-1.4\n" + bytes(range(256)) * 9000  # about 2.3 MB


@pytest.fixture()
def lib(tmp_path, monkeypatch):
    monkeypatch.delenv("RB_DOCUMENTS_DIR", raising=False)
    vault, docs = tmp_path / "lib" / "vault", tmp_path / "lib" / "My documents"
    for d in (vault / "state", vault / "exports", docs / "Notes", docs / "PDFs", docs / "exports"):
        d.mkdir(parents=True)
    (vault / "state" / "library.json").write_text(json.dumps({"documents": str(docs)}))
    (vault / "state" / "review.json").write_text('{"a": 1}')
    (vault / "exports" / "made-by-the-app.zip").write_bytes(b"zip")
    (docs / "Notes" / "Idea.md").write_text("---\nid: note-a\n---\nidea\n")
    (docs / "exports" / "mine.md").write_text("a folder of the user's own")
    (docs / "PDFs" / "paper-a.pdf").write_bytes(PDF)
    (docs / "PDFs" / "paper-b.pdf").write_bytes(PDF[::-1])
    return S.library_of(vault)


def _dest(tmp_path) -> Path:
    d = tmp_path / "drive"
    d.mkdir(exist_ok=True)
    return d


def _partials(store: Path) -> list[str]:
    return sorted(str(p.relative_to(store)) for p in store.rglob("*.partial"))


# ---------------------------------------------------------------- the drive fills up
class _Full:
    """A file on a drive that takes `room` more bytes and then is full."""

    def __init__(self, f, box):
        self.f, self.box = f, box

    def write(self, data):
        if self.box["room"] < len(data):
            self.f.write(data[:max(0, self.box["room"])])  # a short write, as a full disk leaves
            self.box["room"] = 0
            raise OSError(errno.ENOSPC, "No space left on device")
        self.box["room"] -= len(data)
        return self.f.write(data)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.f.close()

    def __getattr__(self, name):
        return getattr(self.f, name)


def test_a_full_backup_drive_stops_the_backup_and_no_snapshot_is_made(lib, tmp_path, monkeypatch):
    dest = _dest(tmp_path)
    S.set_destination(lib, dest)
    first = S.run(lib)
    store = Path(first["store"])
    (lib.roots["documents"] / "PDFs" / "paper-c.pdf").write_bytes(PDF + b"c")
    (lib.roots["documents"] / "PDFs" / "paper-d.pdf").write_bytes(PDF + b"d")
    box = {"room": len(PDF) + (1 << 20)}  # room for one of the two new PDFs and part of the other

    def full_open(path, mode="r", *a, **k):
        f = open(path, mode, *a, **k)
        return _Full(f, box) if "w" in mode and str(path).endswith(".partial") else f
    monkeypatch.setattr(S, "open", full_open, raising=False)
    with pytest.raises(S.BackupError) as e:
        S.run(lib)
    monkeypatch.undo()
    assert "is full" in str(e.value) and "earlier backups are untouched" in str(e.value)
    assert not isinstance(e.value, S.Skipped)
    # no second snapshot, nothing half made, the first one still checks out file by file
    assert S.snapshot_ids(store) == [first["id"]] and _partials(store) == []
    assert S.verify(store, first["id"])["ok"]
    st = S.status(lib)
    assert st["error"] and "is full" in st["error"]["why"] and st["last"]["id"] == first["id"]
    assert st["last"]["left_out"]["unreadable"] == 0
    # room again: the next run makes a whole snapshot with both PDFs, copying only what the store lacks
    second = S.run(lib)
    assert S.verify(store, second["id"])["ok"] and S.status(lib)["error"] is None
    paths = {f["path"] for f in S.read_manifest(store, second["id"])["files"]}
    assert {"PDFs/paper-c.pdf", "PDFs/paper-d.pdf"} <= paths
    assert len(PDF) <= second["copied_bytes"] <= 2 * len(PDF) + 4096


def test_a_file_that_cannot_be_read_is_counted_and_keeps_its_last_copy(lib, tmp_path, monkeypatch):
    """Windows: a PDF open in another program can be locked. That is the file's problem, not the drive's: the
    backup is made, says so, and goes on listing the copy it has."""
    first = S.run(lib, _dest(tmp_path))
    store = Path(first["store"])
    idea = lib.roots["documents"] / "Notes" / "Idea.md"
    real = S._hash_file

    def locked(path):
        if str(path).endswith("Idea.md"):
            raise PermissionError(errno.EACCES, "locked")
        return real(path)
    monkeypatch.setattr(S, "_hash_file", locked)
    idea.write_text("changed, but locked just now")
    second = S.run(lib, _dest(tmp_path))
    monkeypatch.undo()
    assert second["ok"] and second["left_out"]["unreadable"] == 1
    entry = next(f for f in S.read_manifest(store, second["id"])["files"] if f["path"] == "Notes/Idea.md")
    assert entry["kept_from"] == first["id"]
    rep = S.restore(store, second["id"], tmp_path / "restored")
    assert rep["ok"] and (tmp_path / "restored" / "documents" / "Notes" / "Idea.md").read_text().endswith("idea\n")
    third = S.run(lib, _dest(tmp_path))                     # readable again: the new text is backed up
    assert third["left_out"]["unreadable"] == 0 and third["copied_files"] >= 1


# ---------------------------------------------------------------- the app is closed in the middle
KILLED = """
import os, sys
from pathlib import Path
from research_brain import snapshots as S
lib = S.library_of(Path(sys.argv[1]))
real = S._finish
def finish(store, work, *a, **k):
    # everything is copied and the work folder has its files; the manifest is half written when the app dies
    (work / "manifest.json").write_text('{"files": [')
    os._exit(9)
S._finish = finish
S.run(lib, sys.argv[2])
"""


def _killed_backup(lib, dest):
    env = {**os.environ, "PYTHONPATH": str(ROOT / "src")}
    env.pop("RB_DOCUMENTS_DIR", None)
    p = subprocess.run([sys.executable, "-c", textwrap.dedent(KILLED), str(lib.vault), str(dest)], env=env, cwd=ROOT,
                       capture_output=True, text=True, timeout=120)
    assert p.returncode == 9, p.stderr


def test_a_backup_cut_off_by_a_killed_app_is_never_a_snapshot_and_the_next_one_is_whole(lib, tmp_path):
    dest = _dest(tmp_path)
    first = S.run(lib, dest)
    store = Path(first["store"])
    (lib.roots["documents"] / "PDFs" / "paper-c.pdf").write_bytes(PDF + b"c")
    _killed_backup(lib, dest)
    # what the killed run left: its lock, the new PDF's bytes, a work folder with half a manifest
    assert (store / ".lock").exists()
    half = [d for d in (store / "snapshots").iterdir() if d.name.endswith(".partial")]
    assert len(half) == 1 and (half[0] / "manifest.json").exists()
    assert S.snapshot_ids(store) == [first["id"]], "a half snapshot must not be listed"
    assert [s["id"] for s in S.snapshots(store)] == [first["id"]]
    with pytest.raises(S.BackupError):
        S.restore(store, half[0].name, tmp_path / "nope")
    with pytest.raises(S.BackupError):
        S.restore(store, half[0].name.strip(".").removesuffix(".partial"), tmp_path / "nope")
    assert S.verify(store, first["id"])["ok"]
    # the next run: the dead process's lock is cleared at once, the copied bytes are reused after being read back
    second = S.run(lib, dest)
    assert second["ok"] and second["copied_bytes"] == 0 and S.verify(store, second["id"])["ok"]
    assert "PDFs/paper-c.pdf" in {f["path"] for f in S.read_manifest(store, second["id"])["files"]}
    assert not (store / ".lock").exists()
    # a half folder goes once it is old enough to be nobody's work in progress (this one may already have been
    # replaced by the run above, when both started within one second)
    stale, fresh = store / "snapshots" / ".20200101-000000.partial", store / "snapshots" / ".20200102-000000.partial"
    for d in (stale, fresh):
        (d / "files").mkdir(parents=True)
    old = time.time() - 2 * 3600
    for d in (stale, half[0]):
        if d.exists():
            os.utime(d, (old, old))
    S.prune(store)
    assert not half[0].exists() and not stale.exists() and fresh.exists()
    assert S.snapshot_ids(store) == [second["id"]]            # (one a day is kept: the newest)


def test_bytes_left_by_a_cut_off_run_are_read_back_before_a_snapshot_lists_them(lib, tmp_path):
    dest = _dest(tmp_path)
    first = S.run(lib, dest)
    store = Path(first["store"])
    new = lib.roots["documents"] / "PDFs" / "paper-c.pdf"
    new.write_bytes(PDF + b"c")
    _killed_backup(lib, dest)
    sha = S._hash_file(new)
    obj = S._obj(store, sha)
    assert obj.exists()
    os.chmod(obj, 0o600)
    obj.write_bytes(b"\0" * obj.stat().st_size)             # the power went before the drive had the bytes
    with pytest.raises(S.BackupError) as e:
        S.run(lib, dest)
    assert "was not what was written" in str(e.value)
    assert S.snapshot_ids(store) == [first["id"]] and not obj.exists()
    second = S.run(lib, dest)                                # copied again, from the library
    assert len(PDF) + 1 <= second["copied_bytes"] < len(PDF) + 4096 and S.verify(store, second["id"])["ok"]


def test_a_snapshot_folder_with_a_damaged_list_is_not_the_base_of_the_next_backup(lib, tmp_path):
    dest = _dest(tmp_path)
    first = S.run(lib, dest, now=dt.datetime(2026, 12, 1, 9, 0).astimezone())
    store = Path(first["store"])
    m = store / "snapshots" / first["id"] / "manifest.json"
    data = json.loads(m.read_text())
    for f in data["files"]:                                  # a list that says every file is some other file
        f["sha256"] = data["files"][0]["sha256"]
    m.write_text(json.dumps(data))
    second = S.run(lib, dest, now=dt.datetime(2026, 12, 2, 9, 0).astimezone())
    assert S.verify(store, second["id"])["ok"]
    rep = S.restore(store, second["id"], tmp_path / "restored")
    assert rep["ok"] and (tmp_path / "restored" / "documents" / "PDFs" / "paper-a.pdf").read_bytes() == PDF
    with pytest.raises(S.BackupError):
        S.restore(store, first["id"], tmp_path / "restored-damaged")


# ---------------------------------------------------------------- locks: a dead process, a live one, another computer
def _lock(store: Path, pid: int, host: str | None = None) -> Path:
    store.mkdir(parents=True, exist_ok=True)
    p = store / ".lock"
    p.write_text(f"{pid} 2026-12-01T09:00:00+00:00 {host or socket.gethostname()}")
    return p


def _dead_pid() -> int:
    p = subprocess.Popen([sys.executable, "-c", "pass"])
    p.wait()
    return p.pid


def test_a_lock_left_by_a_dead_process_is_cleared_at_once(lib, tmp_path):
    dest = _dest(tmp_path)
    S.set_destination(lib, dest)
    store = S.store_dir(lib, dest)
    _lock(store, _dead_pid())
    r = S.run(lib)
    assert r["ok"] and not (store / ".lock").exists()


def test_a_backup_running_in_another_window_is_waited_for_not_reported_as_a_failure(lib, tmp_path):
    dest = _dest(tmp_path)
    S.set_destination(lib, dest)
    store = S.store_dir(lib, dest)
    other = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    try:
        lock = _lock(store, other.pid)
        with pytest.raises(S.Busy):
            S.run(lib)
        assert lock.exists(), "a live process's lock must be left alone"
        sched = S.Scheduler(lambda: lib)
        now = dt.datetime.now().astimezone()
        assert sched.tick(now) == "busy"
        st = S.status(lib)
        assert st["error"] is None and st["skipped"] is None and st["last"] is None
        assert S.snapshot_ids(store) == []
        assert sched.due(now + dt.timedelta(minutes=1)), "still due: tried again at the next check, not an hour later"
    finally:
        other.kill()
        other.wait()
    assert sched.tick(now + dt.timedelta(minutes=1)) == "done"    # the other one is gone: its lock is cleared
    # this process's own lock is never taken for a dead one's
    lock = _lock(store, os.getpid())
    with pytest.raises(S.Busy):
        S.run(lib)
    lock.unlink()


@pytest.mark.skipif(os.name != "nt", reason="Windows keeps an ended process's number while a handle to it is open")
def test_on_windows_an_ended_process_someone_still_holds_a_handle_to_counts_as_gone():
    live = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    try:
        assert S._win_process_gone(live.pid) is False
    finally:
        live.kill()
        live.wait()
    assert S._win_process_gone(live.pid) is True, "ended, but this test still holds its handle: it must count as gone"
    assert S._win_process_gone(os.getpid()) is False


def test_another_computers_lock_on_a_shared_drive_waits_until_it_is_old(lib, tmp_path):
    dest = _dest(tmp_path)
    S.set_destination(lib, dest)
    store = S.store_dir(lib, dest)
    lock = _lock(store, _dead_pid(), host="another-computer")  # that pid means nothing here
    with pytest.raises(S.Busy):
        S.run(lib)
    old = time.time() - S.LOCK_STALE - 60
    os.utime(lock, (old, old))
    assert S.run(lib)["ok"]
    lock = _lock(store, 0, host="")                            # a lock that can't be read: left to its age too
    lock.write_text("garbage")
    with pytest.raises(S.Busy):
        S.run(lib)


def test_two_backups_at_once_in_one_app_make_one_snapshot(lib, tmp_path, monkeypatch):
    import threading
    dest = _dest(tmp_path)
    S.set_destination(lib, dest)
    gate, inside = threading.Event(), threading.Event()
    real = S._finish

    def slow(*a, **k):
        inside.set()
        gate.wait(20)
        return real(*a, **k)
    monkeypatch.setattr(S, "_finish", slow)
    sched = S.Scheduler(lambda: lib)
    out = []
    t = threading.Thread(target=lambda: out.append(sched.backup()[0]))
    t.start()
    assert inside.wait(20)
    assert sched.backup()[0] == "busy"                       # the same scheduler (Back up now, twice)
    with pytest.raises(S.Busy):                              # another caller in this process
        S.run(lib)
    gate.set()
    t.join(20)
    assert out == ["done"] and len(S.snapshot_ids(S.store_dir(lib, dest))) == 1 and S.status(lib)["error"] is None


# ---------------------------------------------------------------- the schedule after a start
def _started(lib, last_ago: dt.timedelta | None, wait: float = 1.5) -> list:
    """Start the scheduler's own thread, as the app does at its start, and say what it did."""
    if last_ago is not None:
        S.save_config(lib.vault, {"last": {"at": S._iso(S._now() - last_ago), "id": "x", "ok": True}})
    done = []
    sched = S.Scheduler(lambda: lib, first=0.05, every=0.05, on_done=lambda kind, rep: done.append(kind))
    sched.start()
    try:
        deadline = time.time() + (20 if last_ago is None or last_ago > dt.timedelta(days=1) else wait)
        while time.time() < deadline and not (done and last_ago != dt.timedelta(0)):
            time.sleep(0.05)
        time.sleep(0.3)   # more checks pass: a caught-up backup is made once
    finally:
        sched.stop()
    return done


def test_the_first_check_after_a_start_catches_up_a_missed_day_once(lib, tmp_path):
    S.set_destination(lib, _dest(tmp_path))
    assert _started(lib, dt.timedelta(days=3)) == ["done"]
    last = S.status(lib)["last"]
    assert last["ok"] and last["id"] != "x" and S.status(lib)["due"] is False


def test_a_start_within_a_day_of_the_last_backup_makes_none(lib, tmp_path):
    S.set_destination(lib, _dest(tmp_path))
    assert _started(lib, dt.timedelta(hours=2)) == []
    assert S.snapshot_ids(S.store_dir(lib, _dest(tmp_path))) == []


def test_a_start_with_the_drive_away_skips_once_and_does_not_keep_trying(lib, tmp_path):
    dest = _dest(tmp_path)
    S.set_destination(lib, dest)
    dest.rmdir()
    assert _started(lib, dt.timedelta(days=3)) == ["skipped"]
    assert not dest.exists() and S.status(lib)["error"] is None


def test_the_scheduler_survives_a_backup_that_blows_up(lib, tmp_path, monkeypatch):
    S.set_destination(lib, _dest(tmp_path))
    monkeypatch.setattr(S, "_run", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom")))
    sched = S.Scheduler(lambda: lib)
    now = dt.datetime.now().astimezone()
    assert sched.tick(now) == "failed" and sched.running is None
    assert "RuntimeError" in S.status(lib)["error"]["why"]
    monkeypatch.undo()
    assert sched.tick(now + dt.timedelta(minutes=61)) == "done" and S.status(lib)["error"] is None


# ---------------------------------------------------------------- what is copied, and how
def test_a_folder_of_yours_named_exports_in_the_documents_folder_is_copied(lib, tmp_path):
    r = S.run(lib, _dest(tmp_path))
    got = {(f["root"], f["path"]) for f in S.read_manifest(Path(r["store"]), r["id"])["files"]}
    assert ("documents", "exports/mine.md") in got
    assert not any(root == "library" and path.startswith("exports/") for root, path in got)


def test_a_large_file_is_hashed_and_copied_in_pieces(tmp_path, monkeypatch):
    monkeypatch.delenv("RB_DOCUMENTS_DIR", raising=False)
    vault = tmp_path / "vault"
    (vault / "PDFs").mkdir(parents=True)
    with open(vault / "PDFs" / "big.pdf", "wb") as f:
        for i in range(48):
            f.write(bytes([i]) * (1 << 20))
    lib = S.library_of(vault)
    tracemalloc.start()
    try:
        r = S.run(lib, _dest(tmp_path))
        _, peak = tracemalloc.get_traced_memory()
        rep = S.restore(Path(r["store"]), r["id"], tmp_path / "restored")
        _, peak2 = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    assert r["copied_bytes"] >= 48 << 20 and rep["ok"]
    assert max(peak, peak2) < 8 << 20, f"{max(peak, peak2) >> 20} MB held in memory for a 48 MB file"


def test_a_restored_library_asks_where_to_back_up_instead_of_carrying_on(lib, tmp_path):
    dest = _dest(tmp_path)
    S.set_destination(lib, dest)
    S.run(lib)
    r = S.run(lib)                                           # this one holds backup.json with the folder set
    store = Path(r["store"])
    rep = S.restore(store, r["id"], tmp_path / "restored", live=list(lib.roots.values()))
    assert rep["ok"] and "library/state/backup.json" in rep["adjusted"]
    restored = S.library_of(tmp_path / "restored" / "library")
    st = S.status(restored, notes=3)
    assert st["choice"] is None and st["destination"] is None and st["next"] is None and st["ask"] is True
    assert S.Scheduler(lambda: restored).tick() is None
    assert S.load_config(restored.vault) == {"id": S.load_config(lib.vault)["id"]}
    assert S.status(lib)["choice"] == "set" and S.snapshot_ids(store) == [r["id"]]   # the live one: untouched
