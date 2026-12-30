"""The app is killed (SIGKILL, a real process) in the middle of a backup, a library export, a library import, a website
export and an upgrade of the library's format. Afterwards the library opens with everything in it, and no half file has a
finished file's name.

Run:  .venv/bin/python -m pytest -q tests/test_killed_moving.py
"""
import errno
import json
import os
import re
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest

from research_brain import fsio
from test_killed_midway import Library

HERE = Path(__file__).parent
PASS = "a pass phrase"
TEXT = {f"note-{i}": " ".join([f"words of note {i}"] * 200) for i in range(4)}


class Program:
    """The command line, killed just before the nth step that `at` is found in."""

    def __init__(self, tmp_path):
        self.tmp, self.data, self.docs, self.arm = tmp_path, tmp_path / "data", tmp_path / "documents", tmp_path / "arm.json"
        self.vault, self.temp = self.data / "profiles" / "default", tmp_path / "temp"
        self.temp.mkdir()
        for nid, text in TEXT.items():
            self.write(self.vault / "Notes" / f"{nid}.md", f"---\nid: {nid}\ntype: note\ntitle: {nid}\n---\n{text}\n")
        self.write(self.vault / "Papers" / "a.md", "---\nid: a\ntype: paper\ntitle: A\n---\nabout it\n")
        (self.vault / "PDFs").mkdir()
        (self.vault / "PDFs" / "a.pdf").write_bytes(b"%PDF-1.4 " + os.urandom(300_000))
        self.write(self.vault / "state" / "meta.json", '{"schema": 2}')
        self.write(self.vault / "state" / "library.json", json.dumps({"documents": str(self.vault)}))

    @staticmethod
    def write(path, text):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def run(self, *args, code="from research_brain import cli; sys.exit(cli.main(sys.argv[1:]))", kill=None, half=False, **env):
        """The finished process, or None when it was killed."""
        if kill:
            self.write(self.arm, json.dumps({"at": kill[0], "nth": kill[1], "half": half}))
        full = {k: v for k, v in os.environ.items() if not k.startswith("RB_") or k == "RB_IMPACT_HOOK"}
        full.update(RB_DATA_DIR=str(self.data), RB_LEGACY_VAULT=str(self.tmp / "none"), RB_CRASH_ARM=str(self.arm), RB_FAKE_CLAUDE="1",
                    RB_CLAUDE_WORKDIR=str(self.data / "work"),
                    TMPDIR=str(self.temp), TEMP=str(self.temp), TMP=str(self.temp),
                    PYTHONPATH=os.pathsep.join([str(HERE), os.environ.get("PYTHONPATH") or str(HERE.parent / "src")]), **env)
        r = subprocess.run([sys.executable, "-c", "import sys, crash_hook; " + code, *map(str, args)], env=full, cwd=self.tmp,
                           capture_output=True, text=True, timeout=60, input=PASS + "\n")
        self.arm.unlink(missing_ok=True)
        if kill and r.returncode in (-9, 9):
            return None
        assert r.returncode == 0, r.stdout + r.stderr
        return r

    def at_each_step(self, at, *args, steps=range(1, 200), before=lambda: None, after, **k):
        """after(n) holds after a kill before each of the steps in turn."""
        killed = 0
        for n in steps:
            before()
            if self.run(*args, kill=(at, n), **k) is not None:
                break
            killed += 1
            after(n)
        assert killed, "no step was found"

    def notes(self, vault, docs=None):
        """{id: text} of what the app sees in a library when it opens it."""
        r = self.run(vault, code="import json; from pathlib import Path; from research_brain import migrate, store; v = Path(sys.argv[1]); "
                                 "migrate.run(v, log=lambda m: None); s = store.Store(v); "
                                 "print(json.dumps({n['id']: [s.get(n['id'])['body'], s.pdf_path(n['id']).is_file() and "
                                 "s.pdf_path(n['id']).stat().st_size] for n in s.all()}))",
                     **({"RB_DOCUMENTS_DIR": str(docs)} if docs else {}))
        return json.loads(r.stdout.splitlines()[-1])


WHOLE = {**{k: [v, False] for k, v in TEXT.items()}, "a": ["about it", 300_009]}


@pytest.fixture()
def prog(tmp_path):
    return Program(tmp_path)


def test_a_backup_cut_off_is_no_backup_and_the_next_one_is_whole(prog):
    """Before each step at the backup folder: what is listed there checks out, and a new backup can be made at once."""
    drives = []   # (a new one each time: the files of a backup are read-only, and Windows deletes no such file)

    def new_drive():
        drives.append(prog.tmp / "drive" / str(len(drives)))
        drives[-1].mkdir(parents=True)
        prog.write(prog.vault / "state" / "backup.json", json.dumps({"choice": "set", "destination": str(drives[-1])}))

    check = ("from pathlib import Path; from research_brain import snapshots as S; lib = S.library_of(Path(sys.argv[1])); "
             "store = S.store_dir(lib, sys.argv[2]); ids = S.snapshot_ids(store); assert all(S.verify(store, i)['ok'] for i in ids); "
             "S.run(lib); ids = S.snapshot_ids(store); assert S.verify(store, ids[0])['ok']; print(len(ids))")

    def after(n):
        prog.run(prog.vault, drives[-1], code=check)
        assert prog.notes(prog.vault) == WHOLE
    prog.at_each_step(r" .*/drive/", "backup", before=new_drive, after=after, steps=(1, 3, 6, 9, 12, 15, 20, 25, 30, 33, 35, 37, 38, 39, 40, 41, 42))
    prog.at_each_step(r"rename .*/drive/", "backup", before=new_drive, after=after, half=True, steps=(1, 4, 7))


@pytest.mark.parametrize("name, more", [("lib.zip", []), ("lib.rbvault", ["--encrypt"])])
def test_an_export_cut_off_leaves_no_file_of_that_name(prog, name, more):
    """The old file of that name stays whole. What an encrypted one is made from is never beside it, where a cloud
    folder or a USB stick would have it: it is in this computer's own temporary folder."""
    out = prog.tmp / "out"

    def fresh():
        shutil.rmtree(out, ignore_errors=True)
        out.mkdir()
        (out / name).write_bytes(b"the last one")

    def after(n):
        assert (out / name).read_bytes() == b"the last one"
        assert not [p.name for p in out.iterdir() if not p.name.endswith(".tmp") and p.name != name]
        for p in out.iterdir():
            assert not (more and zipfile.is_zipfile(p)) and not (more and b"words of note" in p.read_bytes()), p.name
    prog.at_each_step(r"^(write|rename) .*lib\.", "export", out / name, *more, before=fresh, after=after)


@pytest.mark.parametrize("disk", [False, True])
def test_an_import_cut_off_is_there_whole_or_not_at_all(prog, disk):
    """Also when the documents belong in another folder, or on another disk: stopped in between, the library was there and
    empty, and its papers and notes lay where nothing looks for them."""
    prog.run("export", prog.tmp / "l.zip")
    new, seen = prog.data / "profiles" / "new", []
    env = {"RB_DOCUMENTS_DIR": str(prog.docs), **({"RB_CRASH_DISK": "/documents/"} if disk else {})}

    def fresh():
        for d in (new, prog.docs):
            shutil.rmtree(d, ignore_errors=True)

    def after(n):
        if new.exists():
            seen.append(n)
            assert prog.notes(new, prog.docs) == WHOLE
        else:  # nothing of it is there, and it can be imported again
            assert not prog.docs.exists() or not [p for p in prog.docs.rglob("*") if p.is_file()]
            prog.run("import", prog.tmp / "l.zip", "--profile", "new", **env)
            assert prog.notes(new, prog.docs) == WHOLE
        assert not [p.name for p in new.parent.iterdir() if p.name.startswith(".")]
    prog.at_each_step(r"^(write|rename|remove) .*(profiles/\.?new|/documents/)", "import", prog.tmp / "l.zip", "--profile", "new",
                      before=fresh, after=after, **env)
    assert seen
    prog.at_each_step(r"^write .*/documents/(Papers|Notes|PDFs)/", "import", prog.tmp / "l.zip", "--profile", "new", before=fresh, after=after,
                      half=True, **env) if disk else None


@pytest.mark.parametrize("disk", [False, True])
def test_an_upgrade_of_the_library_cut_off_is_finished_at_the_next_start(prog, disk):
    """Every note and PDF is there once, whole, and the zip made before the upgrade opens."""
    old = prog.tmp / "old"

    def fresh():
        for d in (old, prog.docs):
            shutil.rmtree(d, ignore_errors=True)
        for nid, text in TEXT.items():
            prog.write(old / "notes" / f"{nid}.md", f"---\ntype: note\ntitle: {nid}\n---\n{text}\n")
        prog.write(old / "notes" / "a.md", "---\ntype: paper\ntitle: A\n---\nabout it\n")
        prog.write(old / ".index" / "review.json", '{"items": {}, "days": {}}')
        (old / "pdfs").mkdir()
        shutil.copyfile(prog.vault / "PDFs" / "a.pdf", old / "pdfs" / "a.pdf")

    def after(n):
        assert prog.notes(old, prog.docs) == WHOLE
        files = sorted(p.name for p in prog.docs.rglob("*") if p.is_file() and not p.name.startswith("."))
        assert files == sorted(["A.md", "a.pdf", *(f"{k}.md" for k in TEXT)]), files
        assert (old / "state" / "review.json").is_file()
        for z in (old / "backups").glob("*.zip"):
            assert zipfile.ZipFile(z).testzip() is None
    how = dict(before=fresh, after=after, RB_DOCUMENTS_DIR=str(prog.docs), **({"RB_CRASH_DISK": "/documents/"} if disk else {}),
               code="from pathlib import Path; from research_brain import migrate; migrate.run(Path(sys.argv[1]))")
    prog.at_each_step(r"^(write|rename|remove) .*(/old/|/documents/)", old, **how)
    prog.at_each_step(r"^write .*/documents/", old, half=True, **how)


def test_a_website_export_cut_off_is_not_in_the_list_of_exports(tmp_path):
    lib = Library(tmp_path)
    for n in (1, 5, 20, 60, 61):
        shutil.rmtree(lib.vault, ignore_errors=True)
        with lib.open() as lib.srv:
            lib.ask("POST", "/api/notes", {"type": "paper", "title": "Plan", "body": "text"})
            if not lib.killed(n, "/exports/", "POST", "/api/export", {"title": "All of it"}):
                break
        done = [p for p in (lib.vault / "exports").glob("*") if not p.name.startswith(".")]
        assert all(re.search("All of it", (p / "index.html").read_text(encoding="utf-8")) for p in done)
        with lib.open() as lib.srv:
            assert Path(lib.ask("POST", "/api/export", {"title": "All of it"})["index"]).is_file()


def test_a_file_that_cannot_be_written_to_moves_to_another_disk_too(tmp_path, monkeypatch):
    """A PDF marked read-only (as some downloads are): its copy is flushed to the disk, which needs it open for writing."""
    src, dst, real = tmp_path / "a.pdf", tmp_path / "other" / "a.pdf", os.replace
    src.write_bytes(b"%PDF-1.4 what it says")
    dst.parent.mkdir()
    src.chmod(0o444)

    def replace(a, b, **k):
        if Path(a).parent != Path(b).parent:
            raise OSError(errno.EXDEV, "Cross-device link")
        return real(a, b, **k)
    monkeypatch.setattr(os, "replace", replace)
    fsio.move(src, dst)
    assert dst.read_bytes() == b"%PDF-1.4 what it says" and not os.access(dst, os.W_OK)
    assert sorted(p.name for p in tmp_path.rglob("*")) == ["a.pdf", "other"]
