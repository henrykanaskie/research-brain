"""research-brain uninstall (app/uninstall.py, app/uninstall_run.py): the program goes, and nothing of the person's."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import time
import zipfile
from pathlib import Path

import pytest

from research_brain import launcher, macwindow, uninstall_run

SRC = Path(__file__).resolve().parent.parent / "src"
HASH = "aabbccddeeff"


def _put(path: Path, text: str = "x") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode())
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

    def __init__(self, tmp: Path, mac=sys.platform == "darwin"):
        self.mac, self.home = mac, tmp / "Émile home"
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
        self.command = _put(self.home / ".local" / "bin" / ("research-brain.cmd" if os.name == "nt" else "research-brain"), self.starts(self.app))
        self.other = _put(self.home / ".local" / "bin" / "another-program")
        if mac:  # the app, as launcher makes it, but not told to macOS
            with pytest.MonkeyPatch.context() as m:
                m.setenv("RB_MAC_APP_DIR", str(self.home / "Apps"))
                m.setenv("RB_DATA_DIR", str(self.data))
                m.setattr(macwindow, "available", lambda: True)
                m.setattr(launcher, "_command", lambda: str(self.command))
                m.setattr(launcher, "_mac_register", lambda app: None)
                launcher._mac_app(False)
            self.entry = self.home / "Apps" / "research brain.app"
            assert (self.entry / "Contents" / "MacOS" / "research-brain").is_file()
        else:
            self.entry = _put(self.home / "Programs" / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "research brain.lnk"
                              if os.name == "nt" else self.home / "share" / "applications" / "research-brain.desktop")
        self.env = {**os.environ, "HOME": str(self.home), "USERPROFILE": str(self.home), "APPDATA": str(self.home / "Programs"),
                    "XDG_DATA_HOME": str(self.home / "share"), "XDG_CONFIG_HOME": str(self.home / "config"),
                    "RB_MAC_APP_DIR": str(self.home / "Apps"), "RB_DATA_DIR": str(self.data), "RB_SLOT_INSTALL": "1", "RB_NO_ALERT": "1",
                    "PYTHONPATH": os.pathsep.join([str(SRC), *(p for p in sys.path if p)]), "RB_LAUNCHD_DRY_RUN": "1"}
        for k in ("RB_VAULT", "RB_PROFILE", "RB_DOCUMENTS_DIR"):
            self.env.pop(k, None)

    @staticmethod
    def starts(app) -> str:
        """The research-brain command, as the installers write it."""
        return (f'@echo off\r\n"python" "{app}\\bin\\shim.py" %*\r\n' if os.name == "nt" else
                f'#!/bin/sh\nif [ -n "${{RB_DATA_DIR:-}}" ]; then APP_DIR="$RB_DATA_DIR/app"; else APP_DIR="{app}"; fi\n'
                f'exec "{sys.executable}" "$APP_DIR/bin/shim.py" "$@"\n')

    def yours(self) -> dict[str, bytes]:
        return _files(self.docs, self.library, self.other.parent / "none") | {str(p): p.read_bytes() for p in (self.data / "settings.json", self.other)}

    def uninstall(self, python=sys.executable, first="") -> subprocess.CompletedProcess:
        run = (first + "import sys; from research_brain import cli; " + ("sys.platform = 'darwin'; " if self.mac else "")
               + "sys.exit(cli.main(['uninstall']))")
        r = subprocess.run([str(python), "-c", run], env=self.env, cwd=self.home, capture_output=True, text=True, encoding="utf-8",
                           errors="replace", timeout=120)
        end = time.monotonic() + 60
        while os.name == "nt" and r.returncode == 0 and self.entry.exists() and time.monotonic() < end:
            time.sleep(0.2)  # there it goes on after the command has returned, and the entry goes last
        return r


@pytest.fixture()
def installed(tmp_path):
    return Installed(tmp_path)


@pytest.fixture()
def another(installed):
    """A second install, with another RB_DATA_DIR, from before the one that `installed` is: its folder, and its command, which
    says what it was asked."""
    app = installed.home / "first one" / "app"
    _put(app / "current.json", "{}")
    _put(app / "bin" / "shim.py", f"import os, sys\nopen({str(installed.home / 'asked')!r}, 'a').write(os.environ['RB_DATA_DIR'] + ' ' + sys.argv[1])\n")
    return app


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
    if os.name != "nt" and not at.endswith("lib"):  # (deep in a folder it is taken away with it)
        said = r.stdout.split("the rest of the program")
        assert len(said) == 2 and str(real) in said[1] and "not part of the program" not in r.stdout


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
    plan = {"app": str(installed.app), "commands": [], "files": [str(installed.command)], "other": None, "wait": 0.5, "said": "", "window": False}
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
    plan = {"app": str(installed.app), "commands": [], "files": [str(installed.command)], "other": None, "wait": 0, "said": "", "window": False}
    code, text, tell = uninstall_run.main(plan)
    assert code == 1 and tell and "not removed completely" in text and "current.json" in text and not installed.command.exists()
    monkeypatch.undo()
    assert uninstall_run.main(plan)[0] == 0 and not installed.app.exists()


@pytest.mark.skipif(os.name == "nt", reason="a full disk is played, with a file size limit")
def test_it_works_on_a_full_disk(installed):
    """The backup and the app's entry went, and then it stopped: its last step was written to a file first."""
    import resource
    before = installed.yours()
    r = subprocess.run([sys.executable, "-m", "research_brain.cli", "uninstall"], env=installed.env, cwd=installed.home, capture_output=True,
                       text=True, timeout=120, preexec_fn=lambda: resource.setrlimit(resource.RLIMIT_FSIZE, (0, 0)))
    assert r.returncode == 0 and not installed.app.exists() and installed.yours() == before, r.stderr


def test_the_command_of_another_install_is_left(installed, another):
    """With what runs it: the app's entry, and a nightly backup that an earlier version set up."""
    _put(installed.command, installed.starts(another))
    timer = _put(installed.home / "config" / "systemd" / "user" / "research-brain-backup.timer")
    _put(timer.with_suffix(".service"), f"[Service]\nExecStart={installed.command} backup\n")
    r = installed.uninstall()
    assert r.returncode == 0 and not installed.app.exists(), r.stderr
    assert installed.command.read_bytes().decode() == installed.starts(another) and os.path.lexists(installed.entry) and timer.exists()
    assert str(another.parent) in r.stdout and "opens that one," in r.stdout


@pytest.mark.skipif(os.name == "nt", reason="there it goes on after the command has returned")
def test_the_command_goes_back_to_the_install_it_was_taken_from(installed, another):
    kept = _put(installed.command.with_name(".research-brain.other"), installed.starts(another))
    kept.chmod(0o755)
    r = installed.uninstall()
    assert r.returncode == 0 and not installed.app.exists() and not kept.exists(), r.stderr
    assert installed.command.read_bytes().decode() == installed.starts(another) and "opens that one again" in r.stdout
    assert (installed.home / "asked").read_text(encoding="utf-8") == f"{another.parent} install-app"  # the entry opens it too


@pytest.mark.skipif(sys.platform != "linux", reason="the timer of systemd")
@pytest.mark.parametrize("whose", ["its own", "the other's", "nobody's"])
def test_the_nightly_backup_is_the_one_copys_that_set_it_up(installed, another, whose):
    units = installed.home / "config" / "systemd" / "user"
    app = {"its own": installed.app, "the other's": another, "nobody's": None}[whose]
    if app:
        _put(units / "research-brain-backup.timer")
        _put(units / "research-brain-backup.service", f'[Service]\nExecStart=python "{app}/bin/shim.py" backup\n')
    _put(installed.command, installed.starts(another))
    r = installed.uninstall()
    assert r.returncode == 0 and not installed.app.exists(), r.stderr
    assert (units / "research-brain-backup.timer").exists() == (whose == "the other's")
    assert ("nightly backup is the other copy's" in r.stdout) == (whose == "the other's")
    assert ("Removed the nightly" in r.stdout) == (whose == "its own")


@pytest.mark.skipif(os.name == "nt", reason="accounts are kept apart there")
def test_with_sudo_nothing_of_another_account_is_touched(installed, monkeypatch, capsys):
    """It looked in the administrator's home for the command and the entry, and left the person's, dead."""
    from research_brain import uninstall
    before = _files(installed.home)
    for k in ("HOME", "RB_DATA_DIR", "RB_SLOT_INSTALL"):
        monkeypatch.setenv(k, installed.env[k])
    monkeypatch.setattr(uninstall.os, "geteuid", lambda: os.stat(installed.app).st_uid + 1)
    monkeypatch.setattr(uninstall.updates, "how_installed", lambda: "slots")
    monkeypatch.setattr(uninstall.os, "execv", lambda *a: pytest.fail("it went on"))
    whose = "without sudo" if os.stat(installed.app).st_uid else "was installed with sudo"
    assert uninstall.cmd_uninstall(None) == 1 and whose in capsys.readouterr().err and _files(installed.home) == before


@pytest.mark.skipif(os.name == "nt", reason="sudo")
@pytest.mark.parametrize("whose", ["of this copy", "of another copy"])
def test_with_sudo_the_command_and_the_entry_go_from_the_home_of_whoever_typed_it(installed, another, whose):
    """Installed with sudo -E they are in that home, and plain sudo looked for them in the administrator's."""
    admin = installed.home.parent / "administrator"
    admin.mkdir()
    accounts = f"import pwd; from types import SimpleNamespace; pwd.getpwuid = lambda n: SimpleNamespace(pw_dir={{4321: {str(installed.home)!r}}}[n]); "
    installed.env.update(HOME=str(admin), SUDO_UID="4321")
    installed.env.pop("XDG_DATA_HOME")
    if not installed.mac:
        installed.entry = _put(installed.home / ".local" / "share" / "applications" / "research-brain.desktop")
    if whose == "of another copy":
        _put(installed.command, installed.starts(another))
    before = installed.yours()
    r = installed.uninstall(first=accounts)
    assert r.returncode == 0 and not installed.app.exists() and installed.yours() == before, r.stderr
    other = whose == "of another copy"
    assert installed.command.exists() == other and not list(admin.iterdir())
    # (on a Mac the entry says itself that it is this copy's, and its folder is named here)
    assert os.path.lexists(installed.entry) == (other and not installed.mac)


@pytest.mark.skipif(os.name == "nt", reason="sudo")
def test_a_copy_installed_with_sudo_says_how_to_remove_it(installed, monkeypatch, capsys):
    """It said to run this as the administrator's account, without sudo."""
    from research_brain import uninstall
    for k in ("HOME", "RB_DATA_DIR", "RB_SLOT_INSTALL"):
        monkeypatch.setenv(k, installed.env[k])
    monkeypatch.setattr(uninstall.updates, "how_installed", lambda: "slots")
    monkeypatch.setattr(uninstall.os, "geteuid", lambda: 4321)
    monkeypatch.setattr(uninstall.slots, "app_dir", lambda: type("Path", (type(installed.app),), {"stat": lambda p, **k: os.stat_result((0o40755, 1, 1, 1, 0, 0, 0, 0, 0, 0))})(installed.app))
    assert uninstall.cmd_uninstall(None) == 1
    said = capsys.readouterr().err
    assert "was installed with sudo" in said and f"sudo {installed.command} uninstall" in said


@pytest.mark.skipif(os.name == "nt", reason="install.sh")
def test_the_installer_says_which_copy_the_command_does_not_go_back_to(tmp_path):
    """install.sh itself, in a home of its own, with a stand-in for the program that it installs."""
    home, programs = tmp_path / "home", tmp_path / "programs"
    wheel = tmp_path / "research_brain-9.9.9.whl"
    with zipfile.ZipFile(wheel, "w") as z:
        z.writestr("research_brain/__init__.py", "")
        z.writestr("research_brain/slots.py", "import os, pathlib\n\ndef install(*a):\n    app = pathlib.Path(os.environ['RB_DATA_DIR'], 'app')\n"
                   "    (app / 'bin').mkdir(parents=True, exist_ok=True)\n    (app / 'current.json').write_text('{}')\n"
                   "    (app / 'bin' / 'shim.py').write_text('print(9)')\n")
    _put(programs / "python3.13", f'#!/bin/sh\ncase "$*" in *ensurepip*) exit 0 ;; esac\nexec "{sys.executable}" "$@"\n').chmod(0o755)
    (home / ".local").mkdir(parents=True)

    def install(name) -> str:
        r = subprocess.run(["bash", str(SRC.parent / "install.sh")], capture_output=True, text=True, timeout=60, cwd=tmp_path, env={
            "HOME": str(home), "PATH": f"{programs}:/usr/bin:/bin", "RB_NO_UV": "1", "RB_NO_DESKTOP": "1", "RB_SOURCE": str(wheel),
            "RB_DATA_DIR": str(tmp_path / name), "TMPDIR": str(tmp_path)})
        assert r.returncode == 0, r.stderr
        return r.stdout
    assert "no longer to your copy" not in install("first") + install("second") + install("second")
    said = install("third")
    assert f'RB_DATA_DIR="{tmp_path / "second"}" research-brain open' in said
    assert f"no longer to your copy in {tmp_path / 'first'}." in said and "no longer to your copy" not in install("third")


@pytest.mark.skipif(sys.platform != "linux", reason="the timer of systemd")
def test_the_nightly_backup_goes_also_where_systemctl_is_gone(installed):
    units = installed.home / "config" / "systemd" / "user"
    for name in ("research-brain-backup.timer", "research-brain-backup.service"):
        _put(units / name)
    installed.env["PATH"] = str(installed.home)
    r = installed.uninstall()
    assert r.returncode == 0 and not list(units.iterdir()) and "crontab" not in r.stdout


def test_a_kept_command_that_starts_nothing_any_more_does_not_come_back(installed, another):
    kept = _put(installed.command.with_name(".research-brain.other"), installed.starts(installed.home / "deleted" / "app"))
    assert installed.uninstall().returncode == 0 and not installed.command.exists() and not installed.entry.exists() and kept.exists()


@pytest.mark.skipif(os.name == "nt", reason="the command of install.sh")
@pytest.mark.parametrize("how", ["{}//app", "{}/./app", "{}/../data folder/research_brain/app"])
def test_the_command_goes_however_its_folder_is_written(installed, how):
    """An installer that was given RB_DATA_DIR with a slash at its end wrote it so."""
    installed.command.write_text(installed.starts(how.replace("{}/../data folder", str(installed.data.parent)).format(installed.data)), encoding="utf-8")
    installed.env["RB_DATA_DIR"] += "/"
    r = installed.uninstall()
    assert r.returncode == 0 and not installed.command.exists() and not installed.app.exists(), r.stderr


def test_the_research_brain_of_somebody_else_does_not_stop_it(installed):
    """On a shared computer it can be the one at the port."""
    import http.server
    import threading

    class Theirs(http.server.BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b'{"running": true}')
    s = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Theirs)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    try:
        installed.env["RB_PORT"] = str(s.server_port)
        r = installed.uninstall()
        assert r.returncode == 0 and not installed.app.exists(), r.stderr
    finally:
        s.shutdown()


@pytest.mark.skipif(os.name == "nt", reason="sys.platform is played")
def test_on_a_mac_the_app_goes_and_what_starts_another_copy_at_login_stays(tmp_path):
    import plistlib
    it = Installed(tmp_path, mac=True)
    agents = it.home / "Library" / "LaunchAgents"
    agents.mkdir(parents=True)
    checkout = _put(tmp_path / "checkout" / "scripts" / "vault_backup.sh")
    for kind, runs in (("server", it.app / "versions" / "3.1.0" / "research_brain" / "run.sh"), ("backup", checkout)):
        (agents / f"com.research_brain.{kind}.plist").write_bytes(plistlib.dumps({"ProgramArguments": ["/bin/bash", str(runs)]}))
    r = it.uninstall()
    assert r.returncode == 0 and not it.app.exists() and not it.entry.exists() and f"Removed {it.entry}" in r.stdout, r.stderr
    assert [f.name for f in agents.iterdir()] == ["com.research_brain.backup.plist"]


def test_it_says_removed_only_of_what_was_there(installed):
    (shutil.rmtree if installed.entry.is_dir() else os.unlink)(installed.entry)
    if os.name != "nt":
        assert f"Removed {installed.entry}" not in installed.uninstall().stdout
    assert "Removed" not in launcher._remove(installed.home / "none")


def test_the_plan_fits_in_a_command_of_windows():
    assert len(subprocess.list2cmdline([Path(uninstall_run.__file__).read_text(encoding="ascii")])) < 24000  # of 32767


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
