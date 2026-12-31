"""Fast unit and integration tests for immutable side-by-side slots and atomic restarter (app/slots.py, app/update_run.py)."""
from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import time
import zipfile
from pathlib import Path

import pytest

from research_brain import slots, updates


def _make_wheel(path: Path, version: str, *, broken: bool = False, requires: list[str] | None = None,
                cli: str = "sys.exit(0)", server: str = "APP = 1\n") -> Path:
    """Create a minimal installable research_brain wheel (pure stdlib, <5 ms)."""
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("research_brain/__init__.py", f'__version__ = "{version}"\n')
        if broken:
            zf.writestr("research_brain/cli.py", "raise SystemExit(2)\n")
        else:
            zf.writestr(
                "research_brain/cli.py",
                "import sys\n"
                "from research_brain import __version__\n"
                "if '--version' in sys.argv:\n"
                "    print(f'research_brain {__version__}')\n"
                "    sys.exit(0)\n"
                + cli + "\n",
            )
        zf.writestr("research_brain/server.py", server)
        zf.write(Path(slots.__file__).with_name("fsio.py"), "research_brain/fsio.py")  # (the launcher goes back with it)
        zf.writestr("research_brain/static/index.html", "<!doctype html><title>rb</title>\n")
        meta = [f"Metadata-Version: 2.1", "Name: research-brain", f"Version: {version}"]
        for r in requires or []:
            meta.append(f"Requires-Dist: {r}")
        zf.writestr(f"research_brain-{version}.dist-info/METADATA", "\n".join(meta) + "\n")
    return path


def _link_current_runtime(dhash: str) -> Path:
    """Point runtimes/env-<dhash>/bin/python (or Scripts/python.exe) at sys.executable for fast unit tests."""
    rdir = slots.runtime_dir(dhash)
    sub = rdir / ("Scripts" if os.name == "nt" else "bin")
    sub.mkdir(parents=True, exist_ok=True)
    py = sub / ("python.exe" if os.name == "nt" else "python")
    if not py.exists():
        os.symlink(sys.executable, py)
    return rdir


@pytest.fixture()
def slot_env(monkeypatch, tmp_path):
    monkeypatch.setenv("RB_DATA_DIR", str(tmp_path / "data"))
    (tmp_path / "data").mkdir()
    return tmp_path


def test_deps_hash_is_normalized_and_sensitive_to_changes(tmp_path):
    c1 = tmp_path / "c1.txt"
    c2 = tmp_path / "c2.txt"
    c3 = tmp_path / "c3.txt"
    c1.write_text("# comment\nfastapi==0.162.2\n\nnumpy==2.5.3  # inline\n", encoding="utf-8")
    c2.write_text("numpy==2.5.3\nfastapi==0.162.2\n", encoding="utf-8")
    c3.write_text("numpy==2.5.4\nfastapi==0.162.2\n", encoding="utf-8")
    assert slots.deps_hash(c1) == slots.deps_hash(c2)
    assert slots.deps_hash(c1) != slots.deps_hash(c3)
    assert slots.deps_hash(c1, extras=("embeddings",)) != slots.deps_hash(c1)


def test_extract_wheel_guards_against_zip_slip(slot_env):
    bad = slot_env / "evil.whl"
    with zipfile.ZipFile(bad, "w") as zf:
        zf.writestr("../escape.txt", "nope")
    with pytest.raises(slots.SlotError, match="Unsafe path"):
        slots.extract_wheel(bad, "1.0.0")
    assert not (slot_env / "data" / "app" / "escape.txt").exists()


def test_stage_activate_rollback_and_cleanup(slot_env):
    cons = slot_env / "constraints.txt"
    cons.write_text("numpy==2.5.3\n", encoding="utf-8")
    dhash = slots.deps_hash(cons)
    _link_current_runtime(dhash)

    w1 = _make_wheel(slot_env / "research_brain-2.9.0-py3-none-any.whl", "2.9.0")
    w2 = _make_wheel(slot_env / "research_brain-2.9.1-py3-none-any.whl", "2.9.1")
    w3 = _make_wheel(slot_env / "research_brain-2.9.2-py3-none-any.whl", "2.9.2")

    s1 = slots.stage_update(w1, "2.9.0", cons)
    assert s1 == {"version": "2.9.0", "deps_hash": dhash}
    slots.activate("2.9.0", dhash)
    assert slots.read_current() == {"version": "2.9.0", "deps_hash": dhash}

    # Code-only update reuses existing runtime in milliseconds
    s2 = slots.stage_update(w2, "2.9.1", cons)
    assert s2["deps_hash"] == dhash
    slots.activate("2.9.1", dhash)
    assert slots.read_current() == {
        "version": "2.9.1", "deps_hash": dhash, "previous": "2.9.0", "previous_deps_hash": dhash
    }

    # Instant 1 ms rollback
    rolled = slots.rollback()
    assert rolled == {"version": "2.9.0", "deps_hash": dhash}
    assert slots.read_current()["version"] == "2.9.0"

    # Re-activate 2.9.1, then 2.9.2 -> cleanup_old drops 2.9.0 (keeps current 2.9.2 and previous 2.9.1)
    slots.activate("2.9.1", dhash)
    slots.back_file().unlink()  # 2.9.1 started (started_well)
    slots.stage_update(w3, "2.9.2", cons)
    slots.activate("2.9.2", dhash)
    slots.cleanup_old()
    kept = sorted(p.name for p in slots.versions_dir().iterdir())
    assert kept == ["2.9.1", "2.9.2"]


def test_a_version_half_deleted_when_the_app_was_closed_is_not_taken_for_a_whole_one(slot_env, monkeypatch):
    """The app deletes old versions and runtimes as it starts. Closed in the middle of that, what was left of one still had
    its name, and going back to that version (or a release with those dependencies) used it and failed for good."""
    import shutil
    cons = slot_env / "constraints.txt"
    cons.write_text("numpy==2.5.3\n", encoding="utf-8")
    dhash = slots.deps_hash(cons)
    _link_current_runtime(dhash)
    old = _make_wheel(slot_env / "research_brain-2.9.0-py3-none-any.whl", "2.9.0")
    slots.stage_update(old, "2.9.0", cons)
    slots.write_current("2.9.2", "a" * 12, previous="2.9.1", previous_deps_hash="b" * 12)

    def closed_midway(folder, ignore_errors=False):
        for name in ("research_brain/cli.py", "pyvenv.cfg"):   # the first files went, then the program ended
            (Path(folder) / name).unlink(missing_ok=True)
    monkeypatch.setattr(shutil, "rmtree", closed_midway)
    slots.cleanup_old()
    monkeypatch.undo()
    monkeypatch.setenv("RB_DATA_DIR", str(slot_env / "data"))
    assert not slots.version_dir("2.9.0").exists() and not slots.runtime_dir(dhash).exists()
    _link_current_runtime(dhash)
    slots.stage_update(old, "2.9.0", cons)        # whole again
    slots.write_current("2.9.0", dhash)
    slots.cleanup_old()                           # and the next start deletes the rest
    assert [p.name for p in slots.versions_dir().iterdir()] == ["2.9.0"]
    assert [p.name for p in slots.runtimes_dir().iterdir()] == [f"env-{dhash}"]


def test_broken_wheel_is_rejected_without_touching_current_slot(slot_env):
    cons = slot_env / "constraints.txt"
    cons.write_text("numpy==2.5.3\n", encoding="utf-8")
    dhash = slots.deps_hash(cons)
    _link_current_runtime(dhash)

    good = _make_wheel(slot_env / "research_brain-2.9.0-py3-none-any.whl", "2.9.0")
    slots.stage_update(good, "2.9.0", cons)
    slots.activate("2.9.0", dhash)

    broken = _make_wheel(slot_env / "research_brain-2.9.9-py3-none-any.whl", "2.9.9", broken=True)
    with pytest.raises(slots.SlotError, match="failed its startup check"):
        slots.stage_update(broken, "2.9.9", cons)
    assert not slots.version_dir("2.9.9").exists()
    assert slots.read_current()["version"] == "2.9.0"


def test_shim_launches_active_slot_and_follows_current_json(slot_env):
    cons = slot_env / "constraints.txt"
    cons.write_text("numpy==2.5.3\n", encoding="utf-8")
    dhash = slots.deps_hash(cons)
    _link_current_runtime(dhash)

    w1 = _make_wheel(slot_env / "research_brain-2.9.0-py3-none-any.whl", "2.9.0")
    w2 = _make_wheel(slot_env / "research_brain-2.9.1-py3-none-any.whl", "2.9.1")
    slots.stage_update(w1, "2.9.0", cons)
    slots.stage_update(w2, "2.9.1", cons)
    shim = slots.write_shim()

    slots.activate("2.9.0", dhash)
    r1 = subprocess.run([sys.executable, str(shim), "--version"], capture_output=True, text=True, check=True)
    assert "2.9.0" in r1.stdout

    slots.activate("2.9.1", dhash)
    r2 = subprocess.run([sys.executable, str(shim), "--version"], capture_output=True, text=True, check=True)
    assert "2.9.1" in r2.stdout


def _free_port() -> int:
    import socket
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _standin_server_script(tmp_path: Path, name: str, port: int, version: str) -> Path:
    p = tmp_path / f"{name}.py"
    p.write_text(
        "import http.server, json, os, threading\n"
        f"PORT = {port}\n"
        "class H(http.server.BaseHTTPRequestHandler):\n"
        "    def do_GET(self):\n"
        "        self.send_response(200)\n"
        "        self.end_headers()\n"
        "        if self.path == '/shutdown':\n"
        "            self.wfile.write(b'ok')\n"
        "            threading.Thread(target=lambda: os._exit(0), daemon=True).start()\n"
        "            return\n"
        f"        self.wfile.write(json.dumps({{'version': '{version}'}}).encode())\n"
        "    def log_message(self, *a): pass\n"
        "class S(http.server.HTTPServer):\n"
        "    allow_reuse_address = True\n"
        "    def server_bind(self):\n"
        "        http.server.socketserver.TCPServer.server_bind(self)\n"
        "        self.server_name, self.server_port = '127.0.0.1', self.server_address[1]\n"
        "threading.Timer(30, lambda: os._exit(0)).start()\n"
        "S(('127.0.0.1', PORT), H).serve_forever()\n",
        encoding="utf-8",
    )
    return p


def _stop_standin(port: int) -> None:
    import urllib.request
    try:
        urllib.request.urlopen(f"http://127.0.0.1:{port}/shutdown", timeout=2).close()
    except OSError:
        pass


def test_update_run_switches_to_new_slot_and_rolls_back_if_new_slot_dies(slot_env):
    run_py = Path(updates.__file__).with_name("update_run.py")
    upd_dir = updates.update_dir()
    upd_dir.mkdir(parents=True, exist_ok=True)
    applog = slot_env / "data" / "app.log"
    dhash = "aabbccddeeff"
    slots.write_current("2.9.1", dhash, previous="2.9.0", previous_deps_hash=dhash)

    # 1. Happy path: new slot answers /api/heartbeat -> exit-code 0
    port = _free_port()
    srv_new = _standin_server_script(slot_env, "srv_new", port, "2.9.1")
    marker = upd_dir / "updating.json"
    marker.write_text("{}", encoding="utf-8")
    job = {
        "from": "2.9.0", "to": "2.9.1", "pids": [], "port": port,
        "serve": [sys.executable, str(srv_new)], "version_dir": "",
        "previous_serve": None, "previous_version_dir": "", "previous_deps_hash": dhash,
        "current_file": str(slots.current_file()), "marker": str(marker),
        "applog": str(applog), "home": str(slot_env), "wait_seconds": 10,
    }
    job_file = upd_dir / "job.json"
    job_file.write_text(json.dumps(job), encoding="utf-8")
    try:
        r = subprocess.run([sys.executable, "-I", "-S", str(run_py), str(job_file)], timeout=20)
        assert r.returncode == 0
        assert (upd_dir / "exit-code").read_text().strip() == "0"
        assert not marker.exists()
        assert slots.read_current()["version"] == "2.9.1"
    finally:
        _stop_standin(port)

    # 2. Failure path: new slot exits immediately -> flips current.json back to 2.9.0 and starts previous
    port2 = _free_port()
    srv_old = _standin_server_script(slot_env, "srv_old", port2, "2.9.0")
    marker.write_text("{}", encoding="utf-8")
    job2 = {
        "from": "2.9.0", "to": "2.9.2", "pids": [], "port": port2,
        "serve": [sys.executable, "-c", "import sys; sys.exit(1)"], "version_dir": "",
        "previous_serve": [sys.executable, str(srv_old)], "previous_version_dir": "",
        "previous_deps_hash": dhash, "current_file": str(slots.current_file()),
        "marker": str(marker), "applog": str(applog), "home": str(slot_env), "wait_seconds": 10,
    }
    job_file.write_text(json.dumps(job2), encoding="utf-8")
    try:
        r = subprocess.run([sys.executable, "-I", "-S", str(run_py), str(job_file)], timeout=20)
        assert r.returncode == 0
        assert (upd_dir / "exit-code").read_text().strip() == "98"
        assert not marker.exists()
        assert slots.read_current()["version"] == "2.9.0"
    finally:
        _stop_standin(port2)


# ---------------------------------------------------------------- a version that never started well, and a full disk
@pytest.fixture()
def two(slot_env):
    """2.9.0, which works, is installed; two(cli) installs 2.9.1, which does `cli` when it is started."""
    cons = slot_env / "constraints.txt"
    cons.write_text("numpy==2.5.3\n", encoding="utf-8")
    dhash = slots.deps_hash(cons)
    _link_current_runtime(dhash)

    def install(version, cli):
        slots.stage_update(_make_wheel(slot_env / f"research_brain-{version}-py3-none-any.whl", version, cli=cli), version, cons)
        slots.activate(version, dhash)
    install("2.9.0", "print('2.9.0 runs', sys.argv[1:])")
    slots.write_shim()
    return lambda cli, version="2.9.1": install(version, cli)


def _start(*args):
    r = subprocess.run([sys.executable, str(slots.bin_dir() / "shim.py"), *args], capture_output=True, text=True, timeout=60)
    return r.returncode, r.stdout, r.stderr


def test_a_version_that_never_started_goes_back_at_the_next_start(two):
    """The update was ended (the computer went off) before it went back: every start failed from then on."""
    two("sys.exit('made-up fault')")
    code, out, err = _start("--version")
    assert "2.9.1" in out and slots.read_current()["version"] == "2.9.1"   # only a start decides
    code, out, err = _start("serve", "--no-open")
    assert code == 0 and "2.9.0 runs ['serve', '--no-open']" in out and "goes back to 2.9.0" in err
    assert slots.read_current()["version"] == "2.9.0" and not slots.back_file().exists()
    assert "2.9.0 runs" in _start()[1]


def test_a_version_that_started_once_stays(two, monkeypatch):
    two("sys.exit('made-up fault')")
    monkeypatch.setattr(slots, "__version__", "2.9.1")
    monkeypatch.setenv("RB_SLOT_INSTALL", "1")
    (slots.bin_dir() / "shim.py").write_text(slots.SHIM_SOURCE + "# an older one\n", encoding="utf-8")
    slots.started_well()
    assert (slots.bin_dir() / "shim.py").read_text(encoding="utf-8") == slots.SHIM_SOURCE
    assert _start("serve")[0] == 1 and slots.read_current()["version"] == "2.9.1"


@pytest.mark.parametrize("cli, code", [("sys.exit(3)", 3), ("sys.exit(0)", 0), ("import os, signal; os.kill(os.getpid(), signal.SIGTERM)", -15)])
def test_a_start_that_ends_for_another_reason_does_not_go_back(two, cli, code):
    """3: the library can't be opened, which no other version could; or the start was ended by somebody."""
    if code < 0 and os.name == "nt":
        pytest.skip("no signals")
    two(cli)
    assert _start("serve")[0] in (code, 256 + code) and slots.read_current()["version"] == "2.9.1"


@pytest.mark.skipif(os.name == "nt", reason="needs a pseudo-terminal")
def test_a_typing_mistake_in_a_terminal_does_not_go_back(two):
    """`serve --prot 9` right after an update undid it. Without a terminal nobody typed it: then the version is at fault."""
    two("sys.exit(2)")
    main, end = os.openpty()
    try:
        r = subprocess.run([sys.executable, str(slots.bin_dir() / "shim.py"), "serve", "--prot", "9"], stdin=end, stdout=end,
                           stderr=end, timeout=60)
    finally:
        os.close(main)
        os.close(end)
    assert r.returncode == 2 and slots.read_current()["version"] == "2.9.1"
    assert "goes back to 2.9.0" in _start("serve")[2]


def test_the_version_to_go_back_to_is_the_last_one_that_started(two):
    two("sys.exit(1)")
    two("sys.exit(1)", "2.9.2")
    slots.cleanup_old()
    assert slots.untried()["version"] == "2.9.0" and "2.9.0 runs" in _start("open")[1]


def test_the_window_that_says_it_did_not_start_goes_back(two, monkeypatch, slot_env):
    from research_brain import launcher
    monkeypatch.setenv("RB_VAULT", str(slot_env / "vault"))
    two("sys.exit(0)")
    assert "goes back to 2.9.0" in launcher.why_not_started()
    assert slots.read_current()["version"] == "2.9.0"


@pytest.mark.parametrize("holds", ["", '{"version": "3.', "[]", '{"version": 5, "deps_hash": 5}', '{"version": "2.9.0", "deps_hash": "0123456789ab"}'])
def test_a_damaged_pointer_is_said_in_plain_words(two, holds):
    slots.current_file().write_text(holds, encoding="utf-8")
    code, out, err = _start("open")
    assert code == 1 and "Traceback" not in err and "Run the installer again" in err and "leaves your library as it is" in err


@pytest.mark.parametrize("hurt", ["emptied", "gone", "changed", "only what is made from it"])
def test_installing_again_repairs_a_damaged_version(two, hurt):
    two("print('2.9.1 runs')")
    pkg = slots.version_dir("2.9.1") / "research_brain"
    for f in (pkg.glob("__pycache__/cli.*.pyc") if hurt.startswith("only") else [pkg / "server.py"]):
        if hurt == "gone":
            f.unlink()
        else:
            f.write_bytes({"emptied": b"", "changed": b"raise SystemExit(4)"}.get(hurt, f.read_bytes()[:40]))
    two("print('2.9.1 runs')")
    assert (pkg / "server.py").read_text() == "APP = 1\n" and "2.9.1 runs" in _start("serve")[1]
    assert not [p.name for p in slots.versions_dir().iterdir() if p.name.startswith(".")]


def test_a_version_whose_server_does_not_load_is_not_switched_to(slot_env, two, monkeypatch):
    """Only `--version` was tried. And the trial never opens the library in use."""
    monkeypatch.setenv("RB_VAULT", str(slot_env / "mine"))
    seen = slot_env / "seen.txt"
    look = f"import os\nopen({str(seen)!r}, 'w').write(os.environ['RB_VAULT'] + '|' + os.environ['RB_DATA_DIR'])\nraise RuntimeError('made-up fault')\n"
    w = _make_wheel(slot_env / "research_brain-2.9.5-py3-none-any.whl", "2.9.5", server=look)
    with pytest.raises(slots.SlotError, match="made-up fault$"):
        slots.stage_update(w, "2.9.5", slot_env / "constraints.txt")
    vault, data = seen.read_text().split("|")
    assert str(slot_env / "mine") not in vault and data != str(slot_env / "data") and not Path(data).exists()
    assert not slots.version_dir("2.9.5").exists() and slots.read_current()["version"] == "2.9.0"


def _full(*names):
    """open() on a disk that is full: nothing can be written to a new file or to the end of one. (names: only these)"""
    import builtins
    import errno

    def refuse(path, mode="r", *a, **k):
        if set(mode) & set("wa+") and str(path) != os.devnull and (not names or any(n in str(path) for n in names)):
            raise OSError(errno.ENOSPC, "No space left on device", str(path))
        return builtins.open(path, mode, *a, **k)
    return refuse


@pytest.mark.parametrize("kept_room", [True, False])
def test_the_old_version_is_started_again_on_a_full_disk(slot_env, monkeypatch, kept_room):
    """Going back needed room on the disk too, and failed before the old server was started: nothing ran."""
    from research_brain import update_run
    dhash = "aabbccddeeff"
    slots.write_current("2.9.0", dhash)
    slots.activate("2.9.1", dhash)
    if not kept_room:   # (an update prepared by an older version left no back.json)
        slots.back_file().unlink()
    d = updates.update_dir()
    d.mkdir(parents=True)
    port = _free_port()
    old = _standin_server_script(slot_env, "srv_old", port, "2.9.0")
    (d / "updating.json").write_text("{}", encoding="utf-8")
    (d / "job.json").write_text(json.dumps({
        "from": "2.9.0", "to": "2.9.1", "pids": [], "port": port, "serve": [sys.executable, "-c", "raise SystemExit(1)"],
        "version_dir": "", "previous_serve": [sys.executable, str(old)], "previous_version_dir": "", "previous_deps_hash": dhash,
        "current_file": str(slots.current_file()), "back_file": str(slots.back_file()), "marker": str(d / "updating.json"),
        "applog": str(slot_env / "data" / "app.log"), "home": str(slot_env), "wait_seconds": 15}), encoding="utf-8")
    monkeypatch.setattr(update_run, "open", _full(), raising=False)

    def full(*a, **k):
        raise OSError(28, "No space left on device")
    monkeypatch.setattr(update_run.tempfile, "mkstemp", full)
    try:
        update_run.main(str(d / "job.json"))
        assert update_run.answers(port, 1)
        assert not (d / "updating.json").exists()
        assert slots.read_current()["version"] == ("2.9.0" if kept_room else "2.9.1")
    finally:
        _stop_standin(port)


@pytest.mark.parametrize("at", ["pending.json", "updating.json", "job.json", "update_run.py", "back.json", "current.json", "the program"])
def test_an_update_that_cannot_be_prepared_changes_nothing(slot_env, monkeypatch, at):
    """The app said that nothing was lost, and current.json named the new version already, with nothing to go back."""
    dhash = "aabbccddeeff"
    monkeypatch.setenv("RB_SLOT_INSTALL", "1")
    monkeypatch.setenv("RB_VAULT", str(slot_env / "vault"))
    py = slots.runtime_python(dhash)
    py.parent.mkdir(parents=True)
    py.write_text("")
    for v in ("2.9.0", "2.9.1"):
        slots.version_dir(v).mkdir(parents=True)
    slots.write_current("2.9.0", dhash)
    before = slots.current_file().read_bytes()
    from research_brain import fsio
    write, copy, started = fsio.write_atomic, updates.shutil.copyfile, []

    def full(path):
        if Path(path).name == at:
            raise OSError(28, "No space left on device", str(path))
    monkeypatch.setattr(fsio, "write_atomic", lambda path, data, tmp=None: full(path) or write(path, data, tmp))
    monkeypatch.setattr(updates.shutil, "copyfile", lambda a, b, **k: full(b) or copy(a, b, **k))

    def popen(cmd, **k):
        full("the program")
        started.append(cmd)
    monkeypatch.setattr(updates.subprocess, "Popen", popen)
    with pytest.raises(updates.UpdateError, match="disk is full"):
        updates.start_install({}, staged={"version": "2.9.1", "deps_hash": dhash}, port=1, pids=[])
    assert json.loads(slots.current_file().read_bytes())["version"] == "2.9.0" and not started
    assert at == "the program" or slots.current_file().read_bytes() == before
    assert updates.in_progress() is None and updates.last_result() is None and not slots.untried()
    at = ""   # room again
    updates.start_install({}, staged={"version": "2.9.1", "deps_hash": dhash}, port=1, pids=[])
    assert started and slots.read_current()["version"] == "2.9.1" and slots.untried()["version"] == "2.9.0"


def test_an_update_is_not_started_when_the_library_would_not_open_again(slot_env, monkeypatch):
    """The app that runs has read library.json: damaged since, the new version stopped, and so did the old one."""
    vault = slot_env / "vault"
    (vault / "state").mkdir(parents=True)
    (vault / "state" / "library.json").write_text('{"docu', encoding="utf-8")
    monkeypatch.setenv("RB_SLOT_INSTALL", "1")
    monkeypatch.setenv("RB_VAULT", str(vault))
    slots.write_current("2.9.0", "aabbccddeeff")
    with pytest.raises(updates.UpdateError, match="library.json is damaged"):
        updates.start_install({}, staged={"version": "2.9.1", "deps_hash": "aabbccddeeff"}, port=1, pids=[])
    assert slots.read_current()["version"] == "2.9.0"


def test_what_the_new_version_said_is_in_the_log_the_window_shows(slot_env):
    d = updates.update_dir()
    d.mkdir(parents=True)
    slots.write_current("2.9.1", "aabbccddeeff", previous="2.9.0", previous_deps_hash="aabbccddeeff")
    (slot_env / "data" / "app.log").write_text("from an earlier start\n", encoding="utf-8")
    (d / "pending.json").write_text(json.dumps({"from": "2.9.0", "to": "2.9.1"}), encoding="utf-8")
    (d / "job.json").write_text(json.dumps({
        "from": "2.9.0", "to": "2.9.1", "pids": [], "port": _free_port(), "serve": [sys.executable, "-c", "raise SystemExit('library.json is damaged')"],
        "previous_serve": None, "previous_deps_hash": "aabbccddeeff", "current_file": str(slots.current_file()), "marker": str(d / "updating.json"),
        "applog": str(slot_env / "data" / "app.log"), "home": str(slot_env), "wait_seconds": 15}), encoding="utf-8")
    subprocess.run([sys.executable, "-I", "-S", str(Path(updates.__file__).with_name("update_run.py")), str(d / "job.json")], timeout=30, check=True)
    said = updates.last_result()
    assert not said["ok"] and "library.json is damaged" in said["log"] and "earlier start" not in said["log"]


def test_a_version_in_use_is_whole_and_writes_no_compiled_files(two, slot_env, monkeypatch):
    """On a full disk Python left a compiled file cut in two, and the app didn't start again, with room on the disk too."""
    from research_brain import cli
    pkg = slots.version_dir("2.9.0") / "research_brain"
    assert len(list(pkg.rglob("*.pyc"))) == len(list(pkg.rglob("*.py")))   # all of it, when it is installed
    monkeypatch.setenv("RB_SLOT_INSTALL", "1")
    monkeypatch.setenv("PYTHONDONTWRITEBYTECODE", "")
    monkeypatch.setattr(sys, "dont_write_bytecode", False)
    cli.main(["where"])
    assert sys.dont_write_bytecode and os.environ["PYTHONDONTWRITEBYTECODE"] == "1"
    broken = slot_env / "cut"
    (broken / "__pycache__").mkdir(parents=True)
    (broken / "a.py").write_text("x = 1\n", encoding="utf-8")
    ok = [sys.executable, "-c", slots.COMPILE, str(broken)]
    assert subprocess.run(ok).returncode == 0
    (broken / "__pycache__" / "b.pyc").write_bytes(next(broken.rglob("a.*.pyc")).read_bytes()[:20])
    assert subprocess.run(ok, capture_output=True).returncode != 0


def test_going_back_waits_for_a_program_that_holds_the_file(monkeypatch, tmp_path):
    """On Windows a scanner or a sync client can hold current.json for a moment just when the old version should return."""
    from research_brain import update_run
    (tmp_path / "back.json").write_text('{"version": "2.9.0", "deps_hash": "abc", "instead_of": "2.9.1"}', encoding="utf-8")
    (tmp_path / "current.json").write_text('{"version": "2.9.1", "deps_hash": "abc"}', encoding="utf-8")
    real, held = os.replace, [1, 1, 1]

    def replace(a, b):
        if held:
            held.pop()
            raise PermissionError(13, "held")
        real(a, b)
    job = {"current_file": str(tmp_path / "current.json"), "back_file": str(tmp_path / "back.json"), "from": "2.9.0", "to": "2.9.1",
           "previous_deps_hash": "abc"}
    with monkeypatch.context() as m:
        m.setattr(update_run.os, "replace", replace)
        m.setattr(update_run.os, "name", "nt")
        update_run.rollback_pointer(job, lambda text: None)
    assert json.loads((tmp_path / "current.json").read_text(encoding="utf-8"))["version"] == "2.9.0"
    assert not (tmp_path / "back.json").exists() and not held


def test_a_new_version_that_never_answers_is_ended_with_the_server_it_started(slot_env):
    """`serve` runs the server as a process of its own: on Windows only `serve` was ended, and the version just rolled
    back kept the port and went on writing the library."""
    port = _free_port()
    server = "import socket, time; s = socket.socket(); s.bind(('127.0.0.1', %d)); s.listen(); time.sleep(60)" % port
    serve = f"import subprocess, sys; subprocess.Popen([sys.executable, '-c', {server!r}]).wait()"
    from research_brain import update_run
    proc = update_run.start_slot([sys.executable, "-c", serve], "", str(slot_env / "app.log"), "", lambda _m: None)

    def held():
        with socket.socket() as s:
            return s.connect_ex(("127.0.0.1", port)) == 0
    end = time.time() + 20
    while not held() and time.time() < end:
        time.sleep(0.1)
    assert held()
    update_run.end_proc(proc)
    end = time.time() + 5
    while held() and time.time() < end:
        time.sleep(0.1)
    assert not held()


def test_going_back_from_the_app_needs_no_room_on_the_disk(slot_env, monkeypatch):
    dhash = "aabbccddeeff"
    slots.write_current("2.9.0", dhash)
    slots.activate("2.9.1", dhash)
    slots.version_dir("2.9.0").mkdir(parents=True, exist_ok=True)
    slots.runtime_python(dhash).parent.mkdir(parents=True, exist_ok=True)
    slots.runtime_python(dhash).touch()

    def full(*a, **k):
        raise OSError(28, "No space left on device")
    monkeypatch.setattr(slots, "write_current", full)
    assert slots.rollback() == {"version": "2.9.0", "deps_hash": dhash}
    assert slots.read_current()["version"] == "2.9.0"
