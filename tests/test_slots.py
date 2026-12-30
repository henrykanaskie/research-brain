"""Fast unit and integration tests for immutable side-by-side slots and atomic restarter (app/slots.py, app/update_run.py)."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
import zipfile
from pathlib import Path

import pytest

from research_brain import slots, updates


def _make_wheel(path: Path, version: str, *, broken: bool = False, requires: list[str] | None = None) -> Path:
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
                "sys.exit(0)\n",
            )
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
