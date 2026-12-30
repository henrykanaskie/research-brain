"""The one program finder (app/programs.py): the app sees what Terminal sees.

An app started from the Dock has a PATH of four system folders. These tests start from exactly that PATH, the
state every "not installed" report of a program that was installed came from, and check that a program on the
login shell's PATH is found, that a broken or slow shell costs nothing but the shell's folders, that a path
chosen by hand wins, and that the report says where it looked.
"""
from __future__ import annotations

import os
import stat
import sys
from pathlib import Path

import pytest

from research_brain import paths, procs, programs

pytestmark = pytest.mark.skipif(os.name == "nt", reason="the gap is a POSIX one: on Windows the PATH belongs to the account")

BARE = "/usr/bin:/bin:/usr/sbin:/sbin"   # what launchd gives an app started from the Dock


def _program(folder: Path, name: str) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    f = folder / name
    f.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    f.chmod(f.stat().st_mode | stat.S_IXUSR)
    return f


@pytest.fixture
def desktop(tmp_path, monkeypatch):
    """A process as the Dock starts it: the bare PATH, a home with nothing in it, no install folder that helps,
    and a login shell whose startup files put `tmp/shellbin` on the PATH. Returns a helper to write that shell."""
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("RB_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("PATH", BARE)
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: home))
    monkeypatch.setattr(procs, "install_dirs", lambda: [])
    monkeypatch.setattr(programs, "_state", {"adopted": False, "shell": [], "shell_note": "", "base": None})

    def shell(body: str) -> Path:
        sh = tmp_path / "fakeshell"
        sh.write_text("#!/bin/sh\n" + body + "\n", encoding="utf-8")
        sh.chmod(0o755)
        monkeypatch.setenv("SHELL", str(sh))
        monkeypatch.setenv("RB_SHELL_PATH", "1")
        return sh

    shell(f'PATH="{tmp_path / "shellbin"}:$PATH"\nshift\neval "$1"')   # $0 -ilc '<printf>'
    return shell


def test_a_program_on_the_shells_path_is_found_from_a_dock_start(desktop, tmp_path):
    tool = _program(tmp_path / "shellbin", "rbtool")
    assert programs.find("rbtool") == str(tool)
    rep = programs.report("rbtool")
    assert rep["how"] == "on your PATH" and rep["shell_note"] == ""
    assert str(tmp_path / "shellbin") in rep["searched"]
    # and whatever the app starts sees it too: a script that begins `#!/usr/bin/env node` needs node there
    assert str(tmp_path / "shellbin") in os.environ["PATH"].split(os.pathsep)
    assert os.environ["PATH"].split(os.pathsep)[:4] == BARE.split(":")   # the app's own folders stay first


def test_startup_files_that_print_do_not_break_the_answer(desktop, tmp_path):
    desktop(f'echo "Welcome back!"\nPATH="{tmp_path / "shellbin"}:$PATH"\nshift\neval "$1"\necho "bye"')
    tool = _program(tmp_path / "shellbin", "rbtool")
    assert programs.find("rbtool") == str(tool)


@pytest.mark.parametrize("body, said", [("sleep 30", "did not answer"), ("exit 3", "gave no PATH")])
def test_a_shell_that_hangs_or_fails_costs_only_its_folders(desktop, tmp_path, monkeypatch, body, said):
    desktop(body)
    monkeypatch.setattr(programs, "SHELL_TIMEOUT", 1.0 if body.startswith("sleep") else 30.0)  # (a busy computer)
    local = tmp_path / "localbin"
    tool = _program(local, "rbtool")
    monkeypatch.setattr(procs, "install_dirs", lambda: [local])
    rep = programs.report("rbtool")
    assert rep["path"] == str(tool) and rep["how"] == "on your PATH"   # the install folders are adopted as before
    assert said in rep["shell_note"]
    assert programs.report("nothere")["path"] == ""


def test_the_shell_is_asked_once_and_again_on_refresh(desktop, tmp_path):
    count = tmp_path / "count"
    desktop(f'echo x >> "{count}"\nPATH="{tmp_path / "shellbin"}:$PATH"\nshift\neval "$1"')
    assert programs.find("rbtool") == ""
    programs.find("rbtool")
    programs.find("other")
    assert count.read_text().count("x") == 1
    tool = _program(tmp_path / "later", "rbtool")     # installed while the app is open, in a new folder
    desktop(f'echo x >> "{count}"\nPATH="{tmp_path / "later"}:$PATH"\nshift\neval "$1"')
    assert programs.find("rbtool") == ""              # not until asked again
    programs.refresh()
    assert programs.find("rbtool") == str(tool) and count.read_text().count("x") == 2


def test_a_path_chosen_by_hand_wins_and_a_wrong_one_is_refused(desktop, tmp_path):
    on_path = _program(tmp_path / "shellbin", "rbtool")
    mine = _program(tmp_path / "elsewhere", "rbtool-2")
    programs.set_path("rbtool", str(mine))
    assert programs.report("rbtool")["path"] == str(mine) and programs.report("rbtool")["how"] == "chosen by you"
    assert paths.load_settings()[programs.SETTING] == {"rbtool": str(mine)}
    with pytest.raises(ValueError, match="no file"):
        programs.set_path("rbtool", str(tmp_path / "missing"))
    notes = tmp_path / "notes.txt"
    notes.write_text("x", encoding="utf-8")
    with pytest.raises(ValueError, match="not a program"):
        programs.set_path("rbtool", str(notes))
    assert programs.find("rbtool") == str(mine)       # a refused choice changes nothing
    mine.unlink()                                     # the chosen file is gone: back to the PATH, not "missing"
    assert programs.find("rbtool") == str(on_path)
    programs.set_path("rbtool", "")
    assert programs.SETTING not in paths.load_settings() or paths.load_settings()[programs.SETTING] == {}


def test_a_program_beside_a_node_that_is_a_link_is_found(desktop, tmp_path, monkeypatch):
    """`npm install -g` puts a package's programs beside the real node. A Homebrew node is a link from
    /usr/local/bin into its own folder, which is on no list: the sandbox runtime was "not installed" there."""
    desktop("exit 3")   # even with no shell to ask
    monkeypatch.setenv("PATH", str(tmp_path / "empty"))   # (this computer may have a node of its own in /usr/bin)
    cellar = tmp_path / "Cellar" / "node" / "bin"
    _program(cellar, "node")
    tool = _program(cellar, "rbtool")
    local = tmp_path / "usr-local-bin"
    local.mkdir()
    (local / "node").symlink_to(cellar / "node")
    monkeypatch.setattr(procs, "install_dirs", lambda: [local])
    rep = programs.report("rbtool")
    assert Path(rep["path"]).resolve() == tool.resolve() and rep["how"] == "beside node"


def test_a_same_named_program_can_be_turned_down(desktop, tmp_path):
    other = _program(tmp_path / "shellbin", "srt")    # Manim's Python has a subtitle tool of that name
    rep = programs.report("srt", accept=lambda p: "sandbox-runtime" in str(Path(p).resolve()))
    assert rep["path"] == "" and rep["refused"] == [str(other)]


def test_tests_never_start_the_developers_shell():
    """The suite sets RB_SHELL_PATH=0 (tests/conftest.py): a test's result must not depend on this computer's
    startup files, and no test waits for them."""
    assert os.environ.get("RB_SHELL_PATH") == "0"
    assert sys.modules["research_brain.programs"]._ask_shell() == ([], "not asked (RB_SHELL_PATH=0)")


def test_a_hidden_program_is_not_looked_for_but_a_named_one_is_used(desktop, tmp_path, monkeypatch):
    """A test run started the owner's own `agy` several hundred times, each one asking Google for the account's
    models. The tests hide every AI program (tests/conftest.py): the finder does not look for a hidden one on the
    PATH or in an install folder, and still uses a path that an environment variable or the user names."""
    real = _program(tmp_path / "shellbin", "agy")
    monkeypatch.setattr(procs, "install_dirs", lambda: [tmp_path / "shellbin"])
    monkeypatch.delenv("RB_HIDE_PROGRAMS")
    assert programs.find("agy", "RB_ANTIGRAVITY_BIN") == str(real)            # looked for, as the app does
    monkeypatch.setenv("RB_HIDE_PROGRAMS", "claude, agy")
    assert programs.find("agy", "RB_ANTIGRAVITY_BIN") == ""
    assert programs.find(["agy-preview", "agy"]) == ""                         # under any of its names
    tool = _program(tmp_path / "shellbin", "rbtool")
    assert programs.find("rbtool") == str(tool)                                # other programs are untouched
    stand_in = _program(tmp_path / "standins", "agy")
    monkeypatch.setenv("RB_ANTIGRAVITY_BIN", str(stand_in))
    assert programs.find("agy", "RB_ANTIGRAVITY_BIN") == str(stand_in)
    monkeypatch.delenv("RB_ANTIGRAVITY_BIN")
    programs.set_path("agy", str(stand_in))
    assert programs.find("agy") == str(stand_in)


def test_the_tests_hide_every_ai_program_the_app_knows():
    """A new AI's program must be added to RB_HIDE_PROGRAMS in tests/conftest.py, or the tests would start the
    owner's copy of it."""
    from research_brain import agents
    hidden = {n.strip() for n in os.environ["RB_HIDE_PROGRAMS"].split(",")}
    names = {n for b in agents.all_backends() for n in (getattr(b, "bin_names", ()) or ())} | {"claude"}
    assert names <= hidden, sorted(names - hidden)
