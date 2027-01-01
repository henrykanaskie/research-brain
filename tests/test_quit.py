"""`research-brain quit` says what it did, and stops a research brain that is still starting or is started again just then.
Closing the window then is quick, and leaves none running for good."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
import urllib.request

import pytest

from rb_testserver import OFFLINE_ENV, free_socket, read_token, run_server


@pytest.fixture
def port():
    with free_socket() as s:
        return s.getsockname()[1]


@pytest.fixture
def serve(tmp_path, monkeypatch, port):
    """serve(*args, **env): `research-brain serve` on `port`; ended at the end of the test, with its server."""
    monkeypatch.setenv("RB_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("RB_LEGACY_VAULT", str(tmp_path / "none"))
    monkeypatch.setenv("RB_DOCUMENTS_DIR", str(tmp_path / "documents"))
    started = []

    def start(*args, **env):
        with open(tmp_path / "log", "ab") as log:
            started.append(subprocess.Popen([sys.executable, "-m", "research_brain.cli", "serve", "--no-open", "--port", str(port), *args],
                                            env={**os.environ, **OFFLINE_ENV, **env}, stdout=log, stderr=log))
        return started[-1]
    yield start
    for p in started:
        if p.poll() is None:
            quit_(port)
            p.terminate()
            p.wait(30)


def quit_(port, *args):
    r = subprocess.run([sys.executable, "-m", "research_brain.cli", "quit", "--port", str(port), *args], capture_output=True, text=True,
                       timeout=200)
    return r.returncode, r.stdout, r.stderr


def until(what, seconds=60):
    end = time.monotonic() + seconds
    while not what():
        assert time.monotonic() < end
        time.sleep(0.05)


def runs(port):
    from research_brain import launcher
    return launcher._status_ok(f"http://127.0.0.1:{port}")


def switch_library(port, data):
    """Another library is chosen in the app: the server stops, and `serve` starts it again."""
    for path, body in (("/api/profiles", {"name": "two"}), ("/api/profiles/switch", {"name": "two"})):
        urllib.request.urlopen(urllib.request.Request(f"http://127.0.0.1:{port}{path}", json.dumps(body).encode(), {
            "X-RB-Token": read_token(data), "Content-Type": "application/json"}), timeout=20).read()


def test_quit_says_that_it_stopped_nothing(tmp_path, monkeypatch, port, capsys):
    monkeypatch.setenv("RB_DATA_DIR", str(tmp_path / "data"))
    from research_brain import cli, serving
    assert cli.main(["quit", "--port", str(port)]) == 3
    said = capsys.readouterr()
    assert not said.out and f"nothing answers on port {port}" in said.err and "another port" in said.err
    with serving.on(8123):
        assert cli.main(["quit", "--port", str(port)]) == 3
        assert "Yours runs on port 8123" in capsys.readouterr().err
    assert serving.ports() == []


@pytest.mark.parametrize("after", [0.3, 0.8])
def test_quit_stops_one_that_is_still_starting(serve, port, after):
    """Nothing answers on the port yet: quit ended as if none ran, and it came up and stayed."""
    proc = serve()
    time.sleep(after)
    code, out, err = quit_(port)
    assert code == 0 and out.endswith("research brain was stopped.\n") and not err
    proc.wait(5)
    assert not runs(port)


@pytest.mark.parametrize("after", [0, 0.7])
def test_quit_stops_one_that_is_started_again_for_another_library(serve, port, tmp_path, after):
    proc = serve()
    until(lambda: runs(port))
    switch_library(port, tmp_path / "data")
    time.sleep(after)
    assert quit_(port)[0] == 0
    proc.wait(5)
    assert not runs(port)


def test_quit_does_not_wait_for_ever_for_one_that_starts(tmp_path, monkeypatch, port, capsys):
    monkeypatch.setenv("RB_DATA_DIR", str(tmp_path / "data"))
    from research_brain import cli, serving
    with serving.on(port):
        assert cli.main(["quit", "--port", str(port), "--wait", "1"]) == 1
    said = capsys.readouterr()
    assert "is starting" in said.out and "still starting, and was not stopped" in said.err


def test_an_update_is_done_before_the_new_version_is_stopped(tmp_path, monkeypatch):
    """What restarts research brain waits for the new version to answer, and goes back to the old one when it doesn't."""
    from research_brain import launcher, macwindow, updates
    with run_server(tmp_path / "library") as srv:
        monkeypatch.setenv("RB_DATA_DIR", str(srv.data_dir))
        done = time.monotonic() + 2
        monkeypatch.setattr(updates, "in_progress", lambda: {"to": "9"} if time.monotonic() < done else None)
        macwindow._quit_server(srv.base)  # the window: leaves it
        assert runs(srv.port)
        assert launcher.stop(srv.port, 60) == (0, "research brain was stopped.") and time.monotonic() > done


def test_what_quit_says_when_an_update_takes_longer_than_it_waits(monkeypatch, port, capsys):
    from research_brain import cli, updates
    monkeypatch.setattr(updates, "in_progress", lambda: {"to": "9"})
    assert cli.main(["quit", "--port", str(port), "--wait", "1"]) == 1
    out = capsys.readouterr()
    assert "still being updated" in out.err and "starting" not in out.out + out.err


def test_ctrl_c_while_quit_waits_is_answered_in_words(monkeypatch, port, capsys):
    from research_brain import cli, launcher

    def interrupted(*a):
        raise KeyboardInterrupt
    monkeypatch.setattr(launcher, "stop", interrupted)
    assert cli.main(["quit", "--port", str(port)]) == 130 and "No longer waiting" in capsys.readouterr().err


@pytest.mark.parametrize("when", ["starting", "started again"])
def test_a_window_closed_meanwhile_is_quick_and_leaves_none_running_for_good(serve, port, tmp_path, when):
    from research_brain import launcher, macwindow, serving
    proc = serve("--quit-when-closed", RB_IDLE_EXIT="4")
    if when == "starting":
        until(lambda: port in serving.ports())
    else:
        until(lambda: runs(port))
        switch_library(port, tmp_path / "data")
        until(lambda: not launcher._port_busy(port))
    t0 = time.monotonic()
    macwindow._quit_server(f"http://127.0.0.1:{port}")
    assert time.monotonic() - t0 < 4
    until(lambda: launcher._port_busy(port))  # it comes up all the same
    assert proc.wait(60) == 0 and not runs(port)


def test_a_port_that_refuses_slowly_is_not_a_busy_one(monkeypatch, capsys):
    """Windows says only after two seconds that nobody listens on a port."""
    import http.client
    from research_brain import launcher
    monkeypatch.setattr(launcher, "_listener_mine", lambda *a: None)

    def slowly(address, timeout, *a):
        raise TimeoutError("timed out") if timeout < 2.1 else ConnectionRefusedError("refused")
    monkeypatch.setattr(http.client.socket, "create_connection", slowly)
    assert launcher.not_ours(8123) == "" and launcher.quit_server("http://127.0.0.1:8123") == ""
