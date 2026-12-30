"""Setup check (app/programs_api.py) and what an AI's row says when no sign-in was seen (app/agents/_cli.py)."""
from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from research_brain import agents, programs, programs_api

pytestmark = pytest.mark.skipif(os.name == "nt", reason="the stand-in programs are scripts with a #! line")


def _program(folder: Path, name: str, body: str = "exit 0") -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    f = folder / name
    f.write_text(f"#!/bin/sh\n{body}\n", encoding="utf-8")
    f.chmod(0o755)
    return f


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("RB_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("PATH", f"{tmp_path / 'bin'}:/usr/bin:/bin")
    monkeypatch.delenv("RB_HIDE_PROGRAMS", raising=False)   # the stand-ins here are found by looking, as real ones are
    monkeypatch.setattr("research_brain.procs.install_dirs", lambda: [])
    monkeypatch.setattr(programs, "_state", {"adopted": True, "shell": [], "shell_note": "", "base": os.environ["PATH"]})
    agents.forget_detection()
    app = FastAPI()
    picked = {"path": ""}
    programs_api.install(app, pick_file_cmd=lambda prompt: [sys.executable, "-c", f"print({picked['path']!r}, end='')"] if picked["path"] != "none" else None)
    c = TestClient(app)
    c.picked = picked
    yield c
    agents.forget_detection()


def _row(data: dict, pid: str) -> dict:
    return next(r for r in data["programs"] if r["id"] == pid)


def test_the_list_says_where_each_program_is_and_where_it_looked(client, tmp_path):
    node = _program(tmp_path / "bin", "node")
    data = client.get("/api/programs").json()
    ids = [r["id"] for r in data["programs"]]
    assert {"claude", "agy", "codex", "copilot", "node", "srt", "ffmpeg", "tesseract", "git"} <= set(ids)
    assert "gemini" not in ids and "ollama" not in ids          # retired; and a server reached over HTTP
    row = _row(data, "node")
    assert row["path"] == str(node) and row["how"] == "on your PATH" and row["chosen"] == ""
    missing = _row(data, "srt")
    assert missing["path"] == "" and "sandbox-runtime" in missing["get"] and missing["what"]
    assert str(tmp_path / "bin") in data["searched"]


def test_another_program_called_srt_is_named_and_not_used(client, tmp_path):
    other = _program(tmp_path / "bin", "srt")
    row = _row(client.get("/api/programs").json(), "srt")
    assert row["path"] == "" and row["refused"] == [str(other)]


def test_locate_points_at_a_file_and_stop_goes_back_to_looking(client, tmp_path):
    mine = _program(tmp_path / "odd place" / "lib" / "sandbox-runtime", "cli.js")
    client.picked["path"] = str(mine)
    assert client.post("/api/programs/pick-file").json() == {"path": str(mine)}
    data = client.put("/api/programs/srt", json={"path": str(mine)}).json()
    row = _row(data, "srt")
    assert row["path"] == str(mine) and row["how"] == "chosen by you" and row["chosen"] == str(mine)
    from research_brain import agent_video
    assert agent_video._which("srt") == str(mine)               # the studio starts the same file
    r = client.put("/api/programs/srt", json={"path": str(tmp_path / "nothing")})
    assert r.status_code == 400 and "no file" in r.json()["detail"]
    assert client.put("/api/programs/rm", json={"path": "/bin/rm"}).status_code == 404   # only programs the app uses
    row = _row(client.put("/api/programs/srt", json={"path": ""}).json(), "srt")
    assert row["path"] == "" and row["chosen"] == ""
    client.picked["path"] = ""                                   # the chooser was cancelled
    assert client.post("/api/programs/pick-file").json() == {"path": None}
    client.picked["path"] = "none"                               # no chooser on this computer
    assert client.post("/api/programs/pick-file").status_code == 501


def _npm_srt(tmp_path, body: str) -> Path:
    cli = _program(tmp_path / "lib" / "sandbox-runtime" / "dist", "cli.js", body)
    (tmp_path / "bin").mkdir(exist_ok=True)
    (tmp_path / "bin" / "srt").symlink_to(cli)
    return cli


def test_on_linux_the_sandboxs_parts_are_listed_and_one_that_cannot_start_says_so(client, tmp_path, monkeypatch):
    """Setup check said "Sandbox runtime: found" while Agent Video Studio said that it does not start."""
    from research_brain import agent_video
    monkeypatch.setattr(sys, "platform", "linux")
    real = programs.report
    here = lambda name, *a, **k: {**real(name, *a, **k), **({} if (tmp_path / "bin" / str(name)).exists() else {"path": "", "how": ""})}  # noqa: E731
    monkeypatch.setattr(programs, "report", here)    # (this computer may have bubblewrap or ripgrep of its own)
    srt = _npm_srt(tmp_path, "echo 'Error: made up' >&2; exit 1")
    data = client.get("/api/programs").json()
    for pid in ("bwrap", "socat", "rg"):
        assert _row(data, pid)["path"] == "" and "sudo apt-get install" in _row(data, pid)["get"]
    said = _row(data, "srt")["problem"]
    assert said.startswith("It can't start without") and all(m in said for m in agent_video.sandbox_missing())
    for name in ("bwrap", "socat", "rg"):
        _program(tmp_path / "bin", name, "exit 1" if name == "bwrap" else "exit 0")
    data = client.post("/api/programs/refresh").json()
    assert _row(data, "srt")["problem"] == agent_video.sandbox_blocked() != ""          # the studio's own words
    assert "does not let it start" in _row(data, "bwrap")["problem"] and _row(data, "socat")["problem"] == ""
    _program(tmp_path / "bin", "bwrap")
    srt.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    data = client.post("/api/programs/refresh").json()                                  # put right: Check again finds it
    assert _row(data, "srt")["path"] and not any(r["problem"] for r in data["programs"])
    picked = _program(tmp_path / "elsewhere", "socat")
    assert client.put("/api/programs/socat", json={"path": str(picked)}).status_code == 200
    assert str(picked.parent) in agent_video._claude_env(tmp_path)["PATH"].split(":")   # the runtime finds the chosen one too


@pytest.mark.parametrize("platform", ["darwin", "win32"])
def test_what_only_linux_needs_is_listed_only_there(monkeypatch, platform):
    monkeypatch.setattr(programs_api.sys, "platform", platform)
    ids = {t[0] for t in programs_api.tools()}
    assert "srt" in ids and not ids & {"bwrap", "socat", "rg"}


def test_check_again_finds_what_was_installed_meanwhile(client, tmp_path):
    assert _row(client.get("/api/programs").json(), "agy")["path"] == ""
    agy = _program(tmp_path / "bin", "agy", 'echo "1.5.27"')
    row = _row(client.post("/api/programs/refresh").json(), "agy")
    assert row["path"] == str(agy) and row["version"] == "1.5.27" and row["verified"] == "1.5.27" and row["newer"] is False


def test_no_sign_in_seen_says_what_was_seen_and_whose_fault_a_newer_version_makes_it(client, tmp_path):
    """The sign-in check runs inside the app's locked setup. "None seen" there is not "you are signed out":
    Antigravity 1.5.30 kept its sign-in somewhere new and a signed-in user was told to sign in. The row now says
    what was seen, and when the program is newer than the version the app was checked with, that the fault is
    likely the app's."""
    _program(tmp_path / "bin", "agy", 'case "$1" in --version) echo "1.5.30";; *) echo "Error: Please sign in to view available models." >&2; exit 1;; esac')
    b = agents.get("antigravity")
    det = agents.detection(b, fresh=True)
    assert det.available and det.signed_in is False and det.newer is True and det.verified == "1.5.27"
    assert "saw none" in det.note and "the fault is research brain's" in det.note
    assert "1.5.30 is newer than 1.5.27" in det.note and "Update research brain" in det.note
    assert b.signin_hint in det.note                             # and still how to sign in, if that is it
    row = _row(client.get("/api/programs").json(), "agy")
    assert row["newer"] is True and row["version"] == "1.5.30"
    # the version it was checked with: no claim about whose fault it is
    _program(tmp_path / "bin", "agy", 'case "$1" in --version) echo "1.5.27";; *) echo "Error: Please sign in." >&2; exit 1;; esac')
    det = agents.detection(b, fresh=True)
    assert det.signed_in is False and det.newer is False and "saw none" in det.note and "is newer than" not in det.note


def test_requests_that_arrive_together_start_an_ais_program_once(client, monkeypatch):
    """The page asked for the list of AIs several times as it opened, and each request probed every AI again:
    four `agy models` at once, four connections held for as long. One probe runs; the others take its answer.
    A fresh look that is asked for while one runs is answered by that one too, and a later one probes again."""
    import threading
    import time
    from research_brain.agents.base import Detection
    b = agents.get("antigravity")
    calls = []

    def slow_detect():
        calls.append(time.monotonic())
        time.sleep(0.4)
        return Detection(True, version="1.5.27", path="/x/agy", signed_in=True)
    monkeypatch.setattr(b, "detect", slow_detect)
    agents.forget_detection()
    got = []
    ts = [threading.Thread(target=lambda fresh=fresh: got.append(agents.detection(b, fresh=fresh))) for fresh in (False, False, True, True, False)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    assert len(calls) == 1 and len(got) == 5 and all(d.available for d in got)
    agents.detection(b)                       # kept: no new probe
    assert len(calls) == 1
    agents.detection(b, fresh=True)           # asked to look again, after the last probe ended: it does
    assert len(calls) == 2


def test_the_setup_check_asks_every_ai_at_the_same_time(client, monkeypatch):
    """Setup check asked one AI after another, so Check again took the sum of them (5.7 s on the owner's Mac,
    3 s of it Antigravity's sign-in check). They are asked together: the wait is the slowest one's."""
    import threading
    import time
    from research_brain.agents.base import Detection
    running, most = [0], [0]
    lock = threading.Lock()

    def slow_detect():
        with lock:
            running[0] += 1
            most[0] = max(most[0], running[0])
        time.sleep(0.3)
        with lock:
            running[0] -= 1
        return Detection(False, note="not here")
    several = agents.all_backends()[:4]
    for b in several:
        monkeypatch.setattr(b, "detect", slow_detect)
    agents.forget_detection()
    t = time.monotonic()
    assert client.get("/api/programs").status_code == 200
    assert most[0] == len(several) and time.monotonic() - t < 0.3 * len(several)
