"""research-brain uninstall (app/uninstall.py, app/uninstall_run.py): the program goes, and nothing of the person's."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

from research_brain import uninstall_run

SRC = Path(__file__).resolve().parent.parent / "src"
HASH = "aabbccddeeff"


def _put(path: Path, text: str = "x") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def _files(*folders: Path) -> dict[str, bytes]:
    return {str(p): p.read_bytes() for f in folders for p in f.rglob("*") if p.is_file() and not p.is_symlink()}


def _link(to: Path, at: Path) -> None:
    """A symbolic link, or a junction on Windows (which needs no rights)."""
    if os.name == "nt":
        import _winapi
        _winapi.CreateJunction(str(to), str(at))
    else:
        at.symlink_to(to, target_is_directory=True)


class Installed:
    """What the installers leave (install.sh, install.ps1), and a library beside it, in a home of its own."""

    def __init__(self, tmp: Path):
        self.home = tmp / "Émile home"
        self.data = self.home / "data folder" / "research_brain"
        self.app = self.data / "app"
        self.docs = self.home / "Documents" / "research brain"
        self.library = self.data / "profiles" / "default"
        for v in ("3.0.0", "3.1.0"):
            _put(self.app / "versions" / v / "research_brain" / "__init__.py")
            _put(self.app / "versions" / v / f"research_brain-{v}.dist-info" / "METADATA")
        _put(self.app / "versions" / ".3.2.0.abc" / "research_brain" / "half.py")
        _put(self.app / "runtimes" / f"env-{HASH}" / "lib" / "package.py").chmod(0o444)
        _put(self.app / "runtimes" / ".env-0011223344.gone" / "lib" / "package.py")
        self.shim = _put(self.app / "bin" / "shim.py")
        for name in ("icon.ico", "icon-512.png"):
            _put(self.app / "bin" / name)
        _put(self.app / "back.json", "{}")
        _put(self.app / "current.json", json.dumps({"version": "3.1.0", "deps_hash": HASH}))
        _put(self.docs / "Notes" / "one.md", "my note")
        _put(self.library / "text" / "one.txt")
        _put(self.library / "state" / "library.json", json.dumps({"documents": str(self.docs)}))
        _put(self.data / "settings.json", json.dumps({"active_profile": "default"}))
        name, text = (("research-brain.cmd", f'@echo off\r\n"python" "{self.shim}" %*\r\n') if os.name == "nt" else
                      ("research-brain", f'#!/bin/sh\nAPP_DIR="{self.app}"\nexec python "$APP_DIR/bin/shim.py" "$@"\n'))
        self.command = _put(self.home / ".local" / "bin" / name, text)
        self.other = _put(self.home / ".local" / "bin" / "another-program")
        self.entry = _put(self.home / "Programs" / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "research brain.lnk"
                          if os.name == "nt" else self.home / "share" / "applications" / "research-brain.desktop")
        self.env = {**os.environ, "HOME": str(self.home), "USERPROFILE": str(self.home), "APPDATA": str(self.home / "Programs"),
                    "XDG_DATA_HOME": str(self.home / "share"), "XDG_CONFIG_HOME": str(self.home / "config"),
                    "RB_MAC_APP_DIR": str(self.home / "Apps"), "RB_DATA_DIR": str(self.data), "RB_SLOT_INSTALL": "1", "RB_NO_ALERT": "1",
                    "PYTHONPATH": os.pathsep.join([str(SRC), *(p for p in sys.path if p)]), "RB_PORT": "8797"}
        self.temp = tmp / "temp"
        self.temp.mkdir()
        self.env["TMPDIR"] = str(self.temp)
        for k in ("RB_VAULT", "RB_PROFILE", "RB_DOCUMENTS_DIR"):
            self.env.pop(k, None)

    def yours(self) -> dict[str, bytes]:
        return _files(self.docs, self.library, self.other.parent / "none") | {str(p): p.read_bytes() for p in (self.data / "settings.json", self.other)}

    def uninstall(self, python=sys.executable) -> subprocess.CompletedProcess:
        r = subprocess.run([str(python), "-m", "research_brain.cli", "uninstall"], env=self.env, cwd=self.home, capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=120)
        end = time.monotonic() + 60
        while any(self.temp.glob("rb-uninstall-*")) and time.monotonic() < end:
            time.sleep(0.2)  # there it goes on after the command has returned
        return r


@pytest.fixture()
def installed(tmp_path):
    return Installed(tmp_path)


def test_the_program_goes_and_the_library_stays(installed):
    """Run by the Python that is to be deleted, as when it is installed: on Windows that one can't delete itself."""
    before = installed.yours()
    env = installed.app / "runtimes" / f"env-{HASH}"
    subprocess.run([sys.executable, "-m", "venv", "--without-pip", str(env)], check=True, timeout=120)
    r = installed.uninstall(env / ("Scripts/python.exe" if os.name == "nt" else "bin/python"))
    assert r.returncode == 0, r.stderr + r.stdout
    assert not installed.app.exists() and not installed.command.exists() and not installed.entry.exists()
    assert installed.yours() == before
    assert "removed" in r.stdout and str(installed.docs) in r.stdout


@pytest.mark.parametrize("where", ["library", "documents", "linked", "a link to it"])
def test_a_folder_of_yours_in_the_programs_folder_stops_it(installed, where):
    own = installed.app / "runtimes" / f"env-{HASH}" / "my papers"
    _put(own / "paper.pdf")
    if where == "library":
        _put(installed.data / "settings.json", json.dumps({"profile_paths": {"lab": str(own)}}))
    elif where == "linked":
        _put(installed.library / "state" / "linked.json", json.dumps({"folders": [{"id": "a", "path": str(own)}]}))
    else:
        named = own
        if where == "a link to it":
            named = installed.home / "elsewhere"
            _link(own, named)
        _put(installed.library / "state" / "library.json", json.dumps({"documents": str(named)}))
    before = _files(installed.home)
    r = installed.uninstall()
    assert r.returncode == 1 and "Nothing was removed" in r.stderr and "folder of yours" in r.stderr
    assert _files(installed.home) == before


def test_what_is_not_the_programs_is_left_also_when_no_setting_names_it(installed):
    lost = [_put(installed.app / "my library" / "Notes" / "a.md"), _put(installed.app / "versions" / "old notes" / "Notes" / "b.md"),
            _put(installed.app / "versions" / "3.1.0" / "Notes" / "c.md"), _put(installed.app / "runtimes" / "mine" / "d.md")]
    r = installed.uninstall()
    assert r.returncode == 0, r.stderr
    assert all(p.read_text() == "x" for p in lost) and _files(installed.app).keys() == {str(p) for p in lost}
    if os.name != "nt":  # (there a message box says it)
        assert "Left as it was" in r.stdout and "my library" in r.stdout


@pytest.mark.parametrize("at", ["app", "versions", "runtimes", "versions/3.1.0", f"runtimes/env-{HASH}", "versions/3.1.0/research_brain",
                                f"runtimes/env-{HASH}/lib"])
def test_nothing_is_deleted_through_a_link(installed, at):
    where = installed.app if at == "app" else installed.app / at
    real = installed.home / "another disk"
    where.rename(real)
    _link(real, where)
    before = _files(real)
    r = installed.uninstall()
    assert r.returncode == 0, r.stderr
    assert before and _files(real) == before and not os.path.lexists(where) and not installed.command.exists()


def test_settings_that_cannot_be_read_stop_it_unless_the_copy_says_where_things_are(installed):
    _put(installed.data / "settings.json", "{half")
    before = _files(installed.home)
    r = installed.uninstall()
    assert r.returncode == 1 and "Nothing was removed" in r.stderr and "settings.json is damaged" in r.stderr
    assert _files(installed.home) == before
    _put(installed.data / "libraries.json", json.dumps({"active_profile": "default"}))
    assert installed.uninstall().returncode == 0 and not installed.app.exists()


@pytest.mark.skipif(os.name == "nt", reason="there the files in use say so (the next test)")
def test_it_refuses_while_research_brain_runs(installed):
    python = installed.app / "runtimes" / f"env-{HASH}" / "bin" / "python"
    p = subprocess.Popen([str(python), "60"], executable="/bin/sleep")  # as `ps` shows the server
    try:
        before = _files(installed.home)
        r = installed.uninstall()
        assert r.returncode == 1 and "is running" in r.stderr and _files(installed.home) == before
    finally:
        p.kill()
        p.wait()
    assert installed.uninstall().returncode == 0


def test_files_in_use_stop_it_before_anything_is_deleted(installed, monkeypatch):
    """Windows renames no folder with a file in it that is open. Elsewhere that is played."""
    used = installed.app / "runtimes" / "env-ffeeddccbbaa" / "library.dll"
    _put(used)
    before = _files(installed.app)
    plan = {"app": str(installed.app), "commands": [], "files": [str(installed.command)], "wait": 0.5, "said": "", "window": False}
    real = os.rename
    if os.name != "nt":
        monkeypatch.setattr(uninstall_run.os, "rename", lambda a, b: real(a, b) if "ffeedd" not in str(a) else (_ for _ in ()).throw(PermissionError(13, "in use")))
    with open(used, "rb"):
        code, text, tell = uninstall_run.main(plan)
    assert code == 1 and tell and "Nothing was removed" in text and _files(installed.app) == before and installed.command.exists()
    monkeypatch.undo()
    assert uninstall_run.main(plan)[0] == 0 and not installed.app.exists()


def test_what_could_not_be_deleted_is_said_and_no_command_is_left_that_starts_nothing(installed, monkeypatch):
    real = os.unlink
    monkeypatch.setattr(uninstall_run.os, "unlink", lambda p, **k: (_ for _ in ()).throw(PermissionError(13, "Permission denied")) if "current.json" in str(p) else real(p, **k))
    plan = {"app": str(installed.app), "commands": [], "files": [str(installed.command)], "wait": 0, "said": "", "window": False}
    code, text, tell = uninstall_run.main(plan)
    assert code == 1 and tell and "not removed completely" in text and "current.json" in text and not installed.command.exists()
    monkeypatch.undo()
    assert uninstall_run.main(plan)[0] == 0 and not installed.app.exists()


def test_the_command_of_another_install_is_left(installed):
    installed.command.write_text(installed.command.read_text(encoding="utf-8").replace("data folder", "another folder"), encoding="utf-8")
    r = installed.uninstall()
    assert r.returncode == 0 and installed.command.exists()


@pytest.mark.skipif(os.name == "nt", reason="a stand-in for uv, in a shell script")
def test_a_copy_that_uv_put_there_goes_too(installed):
    tools = installed.home / "tools"
    _put(tools / "research-brain" / "bin" / "research-brain")
    uv = _put(installed.home / ".local" / "bin" / "uv", f'#!/bin/sh\ncase "$2" in dir) echo "{tools}";; uninstall) rm -r "{tools}/$3";; esac\n')
    uv.chmod(0o755)
    installed.env["PATH"] = f"{uv.parent}:/usr/bin:/bin"
    r = installed.uninstall()
    assert r.returncode == 0 and not (tools / "research-brain").exists() and not installed.app.exists(), r.stderr


def test_a_source_checkout_is_not_deleted(installed):
    del installed.env["RB_SLOT_INSTALL"]
    r = installed.uninstall()
    if (SRC.parent / ".git").exists():
        assert r.returncode == 1 and "source checkout" in r.stderr and installed.app.exists()
