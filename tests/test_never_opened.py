"""A note file the app has never been able to open may be any note that is missing, so a missing one stays on the list. Not one
that had a file of its own while that one lay there: you deleted it."""
from __future__ import annotations

import errno
import os
from pathlib import Path

import pytest


@pytest.fixture()
def shut(monkeypatch):
    """shut.add(name): files of that name can't be opened."""
    from research_brain import fsio, layout
    names, once, read_id = set(), fsio._read_once, layout.read_id

    def refusing(real):
        def read(path, *a, **k):
            if Path(path).name in names:
                raise OSError(errno.EACCES, "Permission denied", str(path))
            return real(path, *a, **k)
        return read
    monkeypatch.setattr(fsio, "_read_once", refusing(once))
    monkeypatch.setattr(layout, "read_id", refusing(read_id))
    return names


@pytest.fixture()
def lib(tmp_path, shut):
    from research_brain.store import Store
    (tmp_path / "v" / "Notes").mkdir(parents=True)
    (tmp_path / "v" / "Notes" / "sealed.md").write_text("---\nid: sealed\n---\nx", encoding="utf-8")
    shut.add("sealed.md")
    s = Store(tmp_path / "v")
    for t in ("One", "Two", "Three"):
        s.create({"type": "note", "title": t})
    assert listed(s) == ["One", "Three", "Two"]
    return s


def listed(s):
    return sorted(n["title"] for n in s.all())


def again(s):
    return type(s)(s.root)


@pytest.mark.parametrize("when", ["open", "closed"])
def test_a_note_deleted_in_the_file_manager_goes_though_another_file_was_never_opened(lib, when):
    s = lib
    (s.docs / "Notes" / "One.md").unlink()
    s = again(s) if when == "closed" else s
    assert listed(s) == ["Three", "Two"]
    assert listed(again(s)) == ["Three", "Two"]
    (s.docs / "Notes" / "Two.md").unlink()   # and after that start
    assert listed(again(s)) == ["Three"]


@pytest.mark.parametrize("when", ["open", "closed"])
def test_a_note_whose_file_may_be_the_one_that_cannot_be_opened_stays(lib, shut, when):
    """Renamed, and then shut; or put in the place of the file that always was."""
    s = lib
    (s.docs / "Notes" / "One.md").rename(s.docs / "Notes" / "other.md")
    os.replace(s.docs / "Notes" / "Two.md", s.docs / "Notes" / "sealed.md")
    shut.add("other.md")
    s = again(s) if when == "closed" else s
    assert listed(s) == ["One", "Three", "Two"] and listed(again(s)) == ["One", "Three", "Two"]
    s = again(s)
    (s.docs / "Notes" / "Three.md").unlink()   # this one had its file beside both of them
    assert listed(s) == ["One", "Two"] and listed(again(s)) == ["One", "Two"]


def test_while_a_folder_cannot_be_opened_every_missing_note_stays(lib, monkeypatch):
    s, real = lib, os.scandir
    (s.docs / "Notes" / "deep").mkdir()
    assert len(listed(s)) == 3
    (s.docs / "Notes" / "One.md").rename(s.docs / "Notes" / "deep" / "One.md")

    def scandir(d="."):
        if str(d).endswith("deep"):
            raise PermissionError(errno.EACCES, "Permission denied", str(d))
        return real(d)
    monkeypatch.setattr(os, "scandir", scandir)
    assert listed(s) == ["One", "Three", "Two"] and listed(again(s)) == ["One", "Three", "Two"]
    monkeypatch.undo()
