"""The app is killed (SIGKILL, a real server process) before each file step of a piece of work in turn, and started
again on the same library: it opens, every file is the old one or the new one, and work that takes several files is
finished or undone, never left in between without a word.

Run:  .venv/bin/python -m pytest -q tests/test_killed_midway.py
"""
import json
import os
import shutil
import urllib.error
import urllib.request
from pathlib import Path

import pytest

from rb_testserver import run_server


class Library:
    def __init__(self, tmp_path):
        self.tmp, self.vault, self.arm, self.srv = tmp_path, tmp_path / "vault", tmp_path / "arm.json", None

    def open(self):
        path = [str(Path(__file__).parent), os.environ.get("PYTHONPATH", "")]  # crash_app.py is beside this file
        return run_server(self.vault, app="crash_app:app",
                          env={"RB_CRASH_ARM": str(self.arm), "PYTHONPATH": os.pathsep.join(filter(None, path))})

    def ask(self, method, path, body=None):
        data = None if body is None else json.dumps(body).encode()
        req = urllib.request.Request(self.srv.base + path, data=data, method=method, headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=30) as r:
            return json.load(r)

    def killed(self, nth, at, *request, half=False) -> bool:
        """The request, with the server killed just before the nth step that `at` is found in. False: it was done."""
        self.arm.write_text(json.dumps({"at": at, "half": half, "nth": nth}), encoding="utf-8")
        try:
            self.ask(*request)
            return False
        except urllib.error.HTTPError:
            raise
        except OSError:
            assert self.srv.proc.wait(10) != 0
            return True
        finally:
            self.arm.unlink()

    def at_each_step(self, prepare, at, request, check, half=False, steps=range(1, 100)):
        """`check(ids)` holds after a kill before each step in turn, each time on the library that prepare() made."""
        seed = self.tmp / "seed"
        with self.open() as self.srv:
            ids = prepare()
        shutil.copytree(self.vault, seed)
        for n in steps:
            shutil.rmtree(self.vault)
            shutil.copytree(seed, self.vault)
            with self.open() as self.srv:
                if not self.killed(n, at, *request(ids), half=half):
                    assert n > 1, "no step was found"
                    return
            with self.open() as self.srv:
                check(ids)

    def files(self, folder):
        return sorted(p.relative_to(self.vault / folder).as_posix() for p in (self.vault / folder).rglob("*") if p.is_file())


@pytest.fixture()
def lib(tmp_path):
    return Library(tmp_path)


OLD, NEW = "old words " * 500 + "end", "new words " * 500 + "end"


@pytest.mark.parametrize("half", [False, True])
def test_a_note_is_the_old_one_or_the_new_one(lib, half):
    """Also when its temporary file was half written. What the kill leaves goes with the next save."""
    def check(nid):
        assert lib.ask("GET", f"/api/notes/{nid}")["body"] in (OLD, NEW)
        assert lib.ask("PUT", f"/api/notes/{nid}", {"body": "after"})["body"] == "after"
        assert lib.files("Notes") == ["Plan.md"]
    lib.at_each_step(lambda: lib.ask("POST", "/api/notes", {"type": "note", "title": "Plan", "body": OLD})["id"],
                     r"rename .*\.tmp -> .*Notes/" if half else r"Notes/", lambda nid: ("PUT", f"/api/notes/{nid}", {"body": NEW}), check, half)


@pytest.mark.parametrize("title", ["Another plan", "PLAN of the week"])
def test_a_note_being_renamed_is_there_once_under_one_name(lib, title):
    """The new file was written beside the old one, which was removed after: killed in between, there were two notes
    with one id, and the older could be the one shown. A change of capitals went through a hidden name, and the note
    was gone."""
    def check(nid):
        assert len([f for f in lib.files("Notes") if not f.endswith(".tmp")]) == 1, lib.files("Notes")
        assert lib.ask("GET", f"/api/notes/{nid}")["title"] in (title, "Plan of the week")
    lib.at_each_step(lambda: lib.ask("POST", "/api/notes", {"type": "note", "title": "Plan of the week", "body": "text"})["id"],
                     "Notes/", lambda nid: ("PUT", f"/api/notes/{nid}", {"title": title}), check)
