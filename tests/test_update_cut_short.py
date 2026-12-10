"""An update that is cut short (the power goes, an antivirus ends the installer) never leaves a computer without research
brain: app/update_run.py sets the installed version aside whole before the installer runs, and it is put back, with no
network, by the guard process, by `--recover` (Windows at the next sign-in, the Mac app when clicked) or by the updater
itself. Here with a made-up install (a folder with a version file and a command) and a made-up installer that takes the
old version away first, as uv does; on real installs: tests/windows_update.py and tests/mac_update.py.
"""
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

import app.update_run as ur

WEB_STANDIN = str(Path(__file__).with_name("web_standin.py"))  # what the updater starts in place of research brain
STAGES = ("start", "stopped", "kept", "installing", "installed", "started")

# takes the installed version away, puts half of the new one in, waits, then the rest: what `uv tool install --force` does
INSTALLER = """
import os, shutil, sys, time
env, slow = sys.argv[1], float(sys.argv[2])
shutil.rmtree(env, ignore_errors=True)
os.makedirs(env)
open(os.path.join(env, "half"), "w").write("half")
time.sleep(slow)
open(os.path.join(env, "version.txt"), "w").write("new")
"""


def _install(tmp_path, **kw):
    """An installed 'old' version in tools/research-brain with a command on the PATH folder, and the job that updates it."""
    import socket
    with socket.socket() as k:
        k.bind(("127.0.0.1", 0))
        port = k.getsockname()[1]
    env, bin_, web, d = tmp_path / "uv" / "tools" / "research-brain", tmp_path / "bin", tmp_path / "web", tmp_path / "update"
    for p in (env, bin_, web / "api", d):
        p.mkdir(parents=True, exist_ok=True)
    (env / "version.txt").write_text("old")
    (env / "research-brain").write_text("the command of old")
    cmd = bin_ / "research-brain"
    if os.name == "nt":
        cmd.write_text("the command of old")
    else:
        cmd.symlink_to(env / "research-brain")
    (env / "uv-receipt.toml").write_text('[tool]\nentrypoints = [\n    { name = "research-brain", install-path = "%s", from = "research-brain" },\n]\n' % cmd.as_posix(), encoding="utf-8")
    (web / "api" / "heartbeat").write_text("{}")
    (d / "updating.json").write_text("{}")
    (d / "pending.json").write_text(json.dumps({"from": "1.0.0", "to": "9.0.0"}))
    job = {"from": "1.0.0", "to": "9.0.0", "pids": [], "port": port, "cwd": str(tmp_path), "folder": str(env), "home": str(tmp_path),
           "keep": str(tmp_path / "uv" / "research-brain-kept"), "watch": True, "hold": "", "run_once": TEST_KEY,
           "marker": str(d / "updating.json"), "applog": str(tmp_path / "app.log"), "open": None, "previous": None,
           "install": [sys.executable, "-c", INSTALLER, str(env), "1.5"],
           "check": [sys.executable, "-c", f"import sys; sys.exit(0 if open({str(env / 'version.txt')!r}).read() in ('old', 'new') else 1)"],
           "serve": [sys.executable, WEB_STANDIN, str(port), str(web)], **kw}
    (d / "job.json").write_text(json.dumps(job))
    return d, job, env, cmd


def _start(d):
    return subprocess.Popen([sys.executable, "-I", "-S", str(Path(ur.__file__)), str(d / "job.json")])


def _stage(d):
    return ur.read_json(str(d / "stage.json"))


def _until(what, cond, limit=120):
    t0 = time.monotonic()
    while time.monotonic() - t0 < limit:
        got = cond()
        if got:
            return got
        time.sleep(0.05)
    raise AssertionError(f"never: {what}")


def _end(*pids):
    for p in pids:
        if p:
            ur.kill(int(p))


def _stop(job, *procs):
    for p in procs:
        try:
            p.kill()
            p.wait(10)
        except OSError:
            pass
    if os.name == "nt":
        subprocess.run(["powershell", "-NoProfile", "-Command", f"Get-NetTCPConnection -LocalPort {job['port']} -State Listen -ErrorAction SilentlyContinue | % {{ Stop-Process -Id $_.OwningProcess -Force }}"], check=False)
    else:
        subprocess.run(["pkill", "-f", f"web_standin.py {job['port']}"], check=False)


def _logs(tmp_path, d):
    """What the updater, its guard and what they started wrote: said when research brain wasn't opened again."""
    out = []
    for f in (d / "update.log", tmp_path / "app.log", d / "stage.json"):
        try:
            out.append("--- %s:\n%s" % (f.name, f.read_text(encoding="utf-8", errors="replace")[-3000:]))
        except OSError as e:
            out.append("--- %s: %r" % (f.name, e))
    return "\n".join(out)


def _as_before(d, job, env, cmd):
    assert (env / "version.txt").read_text() == "old" and not (env / "half").exists(), sorted(p.name for p in env.iterdir())
    assert not Path(job["keep"]).exists() and not (env / ur.BIN).exists()
    assert cmd.read_text() == "the command of old"
    assert (d / "exit-code").read_text().strip() == "94" and not (d / "updating.json").exists()
    assert not (d / "recover.json").exists() and not (d / "recover.sh").exists()


TEST_KEY = r"Software\ResearchBrainTests\RunOnce"  # never the real RunOnce: Windows would run what a failed test left there


@pytest.fixture(scope="module", autouse=True)
def _no_test_key_left():
    yield
    if os.name == "nt":
        import winreg
        for key in (TEST_KEY, TEST_KEY.rsplit("\\", 1)[0]):
            try:
                winreg.DeleteKey(winreg.HKEY_CURRENT_USER, key)
            except OSError:
                pass


@pytest.mark.parametrize("stage", STAGES)
def test_the_updater_ended_at_any_stage_leaves_the_old_version_whole_and_open(tmp_path, stage):
    """The updating process is ended (not its guard) while it is held at each stage: before anything is touched, with
    the installed version set aside, in the middle of the installer, after it, and with the new version started but
    not yet known to answer. Each time the old version is back as it was, research brain is opened again, and the
    result says the update was interrupted."""
    d, job, env, cmd = _install(tmp_path, hold=stage)
    p = _start(d)
    try:
        _until(f"held at {stage}", lambda: _stage(d).get("stage") == stage)
        if stage in ("kept", "installing"):
            assert Path(job["keep"], "version.txt").read_text() == "old"  # whole, beside the folder of tools
            assert not (env / "version.txt").exists()  # and its place is empty or half filled
        if stage == "installing":
            _until("the installer is half way", lambda: (env / "half").exists())
        p.kill()
        _until("the guard has finished", lambda: (d / "exit-code").exists() and "done (94)" in (d / "update.log").read_text(), 90)
        _as_before(d, job, env, cmd)
        assert ur.answers(job, 30), "research brain was not opened again\n" + _logs(tmp_path, d)
        assert "cut short at '%s'" % stage in (d / "update.log").read_text()
    finally:
        _stop(job, p)


@pytest.mark.parametrize("stage", ("kept", "installing", "installed"))
def test_after_a_power_cut_the_step_run_at_the_next_start_puts_the_old_version_back(tmp_path, stage):
    """Everything of the update ends at once (no handler runs): the installed version's place is empty or half filled.
    The step Windows runs at the next sign-in and the Mac app runs when clicked (`--recover`) puts the kept version
    back, needs no network, starts nothing, and does nothing the second time."""
    d, job, env, cmd = _install(tmp_path, hold=stage)
    p = _start(d)
    try:
        _until(f"held at {stage}", lambda: _stage(d).get("stage") == stage and _stage(d).get("guard"))
        if stage == "installing":
            _until("the installer is half way", lambda: (env / "half").exists())
        st = _stage(d)
        _end(p.pid, st.get("guard"), st.get("installer"))
        p.wait(10)
        time.sleep(0.5)
        assert Path(job["keep"]).is_dir() and not (d / "exit-code").exists() and (d / "updating.json").exists()
        if stage != "installed":
            assert not (env / "version.txt").exists()  # nothing that runs is installed
        argv = json.loads((d / "recover.json").read_text())["argv"]
        assert argv[-2:] == ["--recover", str(d / "job.json")]
        if os.name != "nt":
            assert subprocess.run(["/bin/sh", str(d / "recover.sh")], timeout=120).returncode == 0  # what the Mac app's script runs
        else:
            assert subprocess.run(argv, timeout=120).returncode == 0
        _as_before(d, job, env, cmd)
        assert not ur.answers(job, 1)  # nothing is opened at sign-in
        before = (d / "update.log").read_text()
        assert subprocess.run(argv, timeout=120).returncode == 0 and (d / "update.log").read_text() == before
    finally:
        _stop(job, p)


def test_the_step_for_a_power_cut_waits_out_an_update_that_is_still_running(tmp_path):
    d, job, env, cmd = _install(tmp_path, hold="kept")
    p = _start(d)
    try:
        _until("held", lambda: _stage(d).get("stage") == "kept")
        argv = json.loads((d / "recover.json").read_text())["argv"]
        assert subprocess.run(argv, timeout=60).returncode == 0
        assert Path(job["keep"]).is_dir() and (d / "updating.json").exists() and not (d / "exit-code").exists()  # left alone
        (d / "go").write_text("")
        assert p.wait(120) == 0
        assert (env / "version.txt").read_text() == "new" and (d / "exit-code").read_text().strip() == "0"
    finally:
        _stop(job, p)


def test_an_update_that_goes_through_leaves_nothing_of_this_behind(tmp_path):
    d, job, env, cmd = _install(tmp_path)
    p = _start(d)
    try:
        assert p.wait(120) == 0
        assert (env / "version.txt").read_text() == "new" and (d / "exit-code").read_text().strip() == "0"
        assert _stage(d)["stage"] == "done" and not (d / "updating.json").exists()
        _until("the guard is gone", lambda: not ur.alive(_stage(d)["guard"]), 30)
        assert not Path(job["keep"]).exists() and not Path(job["keep"] + "-old").exists()
        assert not (d / "recover.json").exists() and not (d / "recover.sh").exists()
        assert "kept 1.0.0 whole" in (d / "update.log").read_text()
    finally:
        _stop(job, p)


def test_a_new_version_that_does_not_install_or_start_is_undone_by_moving_the_kept_one_back(tmp_path):
    """No `previous` command (nothing to download or reinstall): the kept folder is the way back."""
    d, job, env, cmd = _install(tmp_path)
    job["install"] = [sys.executable, "-c", INSTALLER.replace('open(os.path.join(env, "version.txt"), "w").write("new")', "sys.exit(3)"), str(env), "0"]
    (d / "job.json").write_text(json.dumps(job))
    p = _start(d)
    try:
        assert p.wait(120) == 0
        assert (env / "version.txt").read_text() == "old" and not (env / "half").exists() and cmd.read_text() == "the command of old"
        assert (d / "exit-code").read_text().strip() == "3" and not Path(job["keep"]).exists()
        assert "put 1.0.0 back as it was" in (d / "update.log").read_text() and ur.answers(job, 10)
    finally:
        _stop(job, p)


def test_the_app_says_what_happened_and_a_version_that_runs_settles_what_nothing_undid(tmp_path, monkeypatch):
    from app import __version__
    from app import updates as upd
    monkeypatch.setenv("RB_DATA_DIR", str(tmp_path / "data"))
    d = upd.update_dir()
    d.mkdir(parents=True)
    (d / "pending.json").write_text(json.dumps({"from": __version__, "to": "9.0.0", "started": "2026-01-01T00:00:00+00:00"}))
    (d / "exit-code").write_text("94\n")
    r = upd.last_result()
    assert not r["ok"] and "was interrupted" in r["error"] and f"put {__version__} back" in r["error"] and "9.0.0" in r["error"]
    assert "\u2014" not in r["error"] and "\u2013" not in r["error"]
    # cut short with the new version in place, the guard gone, nobody signed in since: this version runs, so it stays
    (d / "exit-code").unlink()
    keep = tmp_path / "kept"
    keep.mkdir()
    (keep / "version.txt").write_text("old")
    (d / "job.json").write_text(json.dumps({"from": "1.0.0", "to": __version__, "keep": str(keep), "watch": False, "marker": str(d / "updating.json")}))
    (d / "updating.json").write_text("{}")
    (d / "recover.json").write_text("{}")
    lock = ur.Lock(str(d))
    assert lock.take()
    assert upd.settle(wait=0) == "running" and keep.is_dir()  # an update holds the lock: left alone
    lock.free()
    assert upd.settle(wait=0) == "settled"
    assert not keep.exists() and not Path(str(keep) + "-old").exists() and not (d / "updating.json").exists() and not (d / "recover.json").exists()
    assert (d / "exit-code").read_text().strip() == "0"
    assert upd.settle(wait=0) == ""


@pytest.mark.skipif(os.name == "nt", reason="the Mac app's script")
def test_the_mac_app_runs_the_step_before_it_opens_and_an_older_app_is_given_the_line(tmp_path, monkeypatch):
    from app import launcher
    monkeypatch.setenv("RB_DATA_DIR", str(tmp_path / "data"))
    upd = tmp_path / "data" / "update"
    upd.mkdir(parents=True)
    rb = Path(sys.prefix) / "bin" / "no-such-research-brain"
    script = launcher._mac_window_script(str(rb))
    line = launcher._mac_recover_line(str(upd))
    assert line in script and script.index("pgrep -f update_run.py") < script.index("recover.sh") < script.index('! -x "$RB"')
    # the step runs when it is there, and the app goes on to open (here: the command is missing, so it stops with 1)
    (upd / "recover.sh").write_text(f"#!/bin/sh\ntouch '{tmp_path}/ran'\n")
    exe = tmp_path / "research brain.app" / "Contents" / "MacOS" / "research-brain"
    exe.parent.mkdir(parents=True)
    old = script.replace(line + "\n", "")  # as a version from before this made it
    assert "recover.sh" not in old
    exe.write_text(old)
    exe.chmod(0o755)
    assert launcher.renew_mac_apps([exe.parents[2]]) == [exe.parents[2]] and exe.read_text() == script and os.access(exe, os.X_OK)
    assert launcher.renew_mac_apps([exe.parents[2]]) == []  # once
    r = subprocess.run(["/bin/sh", str(exe)], env=dict(os.environ, RB_NO_ALERT="1"), timeout=30)
    assert r.returncode == 1 and (tmp_path / "ran").exists()
    # an app from before 1.0.70, whose script has no line that waits for a running update: the same
    older = "\n".join(ln for ln in old.splitlines() if "pgrep -f update_run.py" not in ln and not ln.startswith("# clicked while")) + "\n"
    exe.write_text(older)
    assert launcher.renew_mac_apps([exe.parents[2]]) == [exe.parents[2]]
    assert exe.read_text().index(line) < exe.read_text().index('! -x "$RB"') and exe.read_text().replace(line + "\n", "") == older
    # an app that opens another install is not this one's to change
    exe.write_text(old.replace(str(rb), "/opt/other/bin/research-brain"))
    assert launcher.renew_mac_apps([exe.parents[2]]) == [] and "recover.sh" not in exe.read_text()


@pytest.mark.skipif(os.name != "nt", reason="Windows: the RunOnce entry")
def test_windows_is_asked_to_finish_at_the_next_sign_in_only_while_an_update_runs(tmp_path):
    import winreg
    d, job, env, cmd = _install(tmp_path, hold="kept")

    def entry():
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, TEST_KEY) as k:
                return winreg.QueryValueEx(k, ur.RUN_ONCE_NAME)[0]
        except OSError:
            return None
    assert ur.RUN_ONCE == r"Software\Microsoft\Windows\CurrentVersion\RunOnce" and entry() is None
    p = _start(d)
    try:
        _until("held", lambda: _stage(d).get("stage") == "kept")
        line = entry()
        assert line and "--recover" in line and "update_run.py" in line and len(line) <= 259
        (d / "go").write_text("")
        assert p.wait(120) == 0 and entry() is None  # gone once the update has finished
    finally:
        (d / "go").write_text("")
        _stop(job, p)
    assert "too long" in ur.at_sign_in(["C:\\" + "x" * 300 + "\\py.exe", "--recover"], TEST_KEY) and entry() is None
