"""Tests for the opt-in sandboxed Agent Video Studio (src/research_brain/agent_video.py)."""
from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient

from research_brain import agent_video, manim_api, paths


def _make_app(tmp_path: Path) -> TestClient:
    app = FastAPI()
    vault = tmp_path / "vault"
    vault.mkdir(parents=True, exist_ok=True)
    manim_api.install(app, root_of=lambda: vault)
    agent_video.install(app, root_of=lambda: vault)
    return TestClient(app)


def test_opt_in_default_and_toggle(tmp_path, monkeypatch):
    monkeypatch.setattr(paths, "user_data_dir", lambda: tmp_path / "data")
    client = _make_app(tmp_path)

    r = client.get("/api/video/studio/status")
    assert r.status_code == 200
    assert r.json()["enabled"] is False

    # Render refused when opt-in is off
    r = client.post("/api/video/studio/render", json={"prompt": "Atom cascade"})
    assert r.status_code == 403

    # Opt in
    r = client.put("/api/video/studio/settings", json={"enabled": True})
    assert r.status_code == 200
    assert r.json()["enabled"] is True

    # Opt back out
    r = client.put("/api/video/studio/settings", json={"enabled": False})
    assert r.status_code == 200
    assert r.json()["enabled"] is False


def test_build_cmd_isolation_flags(tmp_path):
    scratch = tmp_path / "scratch"
    scratch.mkdir()

    for bid in ("claude", "antigravity", "codex"):
        cmd, env, stdin_text = agent_video._build_cmd(bid, f"/usr/bin/{bid}", "test-model", scratch, "brief")
        joined = " ".join(cmd)
        assert "--dangerously-skip-permissions" not in cmd
        assert "danger-full-access" not in joined

        if bid == "claude":
            assert "--no-session-persistence" in cmd
            assert "--setting-sources" in cmd
            assert "--permission-mode" in cmd
            assert "acceptEdits" in cmd
            assert "ANTHROPIC_API_KEY" not in env
        elif bid == "antigravity":
            assert "--disable-slash-commands" in cmd
            settings_file = scratch / ".rb-studio-settings.json"
            assert settings_file.exists()
            s = json.loads(settings_file.read_text(encoding="utf-8"))
            assert s["allowNonWorkspaceAccess"] is False
            assert s["enableTerminalSandbox"] is True
            assert s["disableSlashCommands"] is True
            assert str(scratch) in env["HOME"]
        elif bid == "codex":
            assert "--ephemeral" in cmd
            assert "--ignore-user-config" in cmd
            assert "--ignore-rules" in cmd
            assert "--sandbox" in cmd
            assert "workspace-write" in cmd
            assert str(scratch) in cmd
            assert "OPENAI_API_KEY" not in env


def test_end_to_end_render_copies_mp4_and_cleans_scratch(tmp_path, monkeypatch):
    monkeypatch.setattr(paths, "user_data_dir", lambda: tmp_path / "data")
    monkeypatch.setattr(agent_video, "_studio_tmp_base", lambda: tmp_path / "studio_tmp")
    (tmp_path / "studio_tmp").mkdir(parents=True, exist_ok=True)

    # Mock CLI script that reads brief.md and writes a valid >1KB output.mp4 in cwd
    fake_cli = tmp_path / "fake_cli.py"
    fake_cli.write_text(
        "import json, pathlib, sys\n"
        "assert pathlib.Path('brief.md').exists()\n"
        "print(json.dumps({'type': 'assistant', 'message': {'content': [{'type': 'tool_use', 'name': 'Bash'}]}}), flush=True)\n"
        "pathlib.Path('output.mp4').write_bytes(b'\\x00\\x00\\x00\\x18ftypmp42' + b'A' * 4096)\n"
        "print(json.dumps({'type': 'result', 'is_error': False}), flush=True)\n",
        encoding="utf-8",
    )

    class _FakeBackend:
        id = "claude"
        name = "Claude Code"

    monkeypatch.setattr(agent_video.agents_mod, "active", lambda: _FakeBackend())
    monkeypatch.setattr(agent_video, "_find_cli_binary", lambda bid: str(fake_cli))
    monkeypatch.setattr(agent_video, "_resolved_model", lambda bid: "opus")

    orig_build = agent_video._build_cmd

    def _patched_build(bid, bin_path, model, scratch_dir, brief_text):
        _cmd, env, stdin_text = orig_build(bid, bin_path, model, scratch_dir, brief_text)
        return [sys.executable, str(fake_cli)], env, ""

    monkeypatch.setattr(agent_video, "_build_cmd", _patched_build)

    client = _make_app(tmp_path)
    assert client.put("/api/video/studio/settings", json={"enabled": True}).status_code == 200

    r = client.post("/api/video/studio/render", json={"prompt": "Atom cascade sputtering animation"})
    assert r.status_code == 200

    # Wait for background render to finish
    deadline = time.monotonic() + 15.0
    st = {}
    while time.monotonic() < deadline:
        st = client.get("/api/video/studio/status").json()
        if st["job"]["done"]:
            break
        time.sleep(0.1)

    assert st["job"]["done"] is True
    assert st["job"]["error"] == ""
    assert st["job"]["vid"]
    assert st["job"]["url"].endswith(".mp4")

    # Video is served by /api/manim/video/{vid}.mp4
    vr = client.get(st["job"]["url"])
    assert vr.status_code == 200
    assert vr.content.startswith(b"\x00\x00\x00\x18ftypmp42")

    # Scratch directory was cleaned up completely
    assert list((tmp_path / "studio_tmp").iterdir()) == []


def _studio(tmp_path, monkeypatch, script: str) -> TestClient:
    """The studio, switched on, with `script` (Python, run in the scratch folder) standing in for the agent."""
    monkeypatch.setattr(paths, "user_data_dir", lambda: tmp_path / "data")
    monkeypatch.setattr(agent_video, "_studio_tmp_base", lambda: tmp_path / "studio_tmp")
    (tmp_path / "studio_tmp").mkdir(parents=True, exist_ok=True)
    fake_cli = tmp_path / "fake_cli.py"
    fake_cli.write_text(script, encoding="utf-8")

    class _FakeBackend:
        id = "claude"
        name = "Claude Code"

    monkeypatch.setattr(agent_video.agents_mod, "active", lambda: _FakeBackend())
    monkeypatch.setattr(agent_video, "_find_cli_binary", lambda bid: str(fake_cli))
    monkeypatch.setattr(agent_video, "_resolved_model", lambda bid: "opus")
    monkeypatch.setattr(agent_video, "_build_cmd", lambda *a: ([sys.executable, str(fake_cli)], dict(os.environ), ""))
    client = _make_app(tmp_path)
    assert client.put("/api/video/studio/settings", json={"enabled": True}).status_code == 200
    return client


def _finished(client: TestClient) -> dict:
    deadline = time.monotonic() + 20.0
    while time.monotonic() < deadline:
        job = client.get("/api/video/studio/status").json()["job"]
        if job["done"] and not job["running"]:
            return job
        time.sleep(0.1)
    raise AssertionError("the render never ended")


MP4 = "pathlib.Path('output.mp4').write_bytes(b'\\x00\\x00\\x00\\x18ftypmp42' + b'A' * 4096)\n"


def test_a_long_render_that_keeps_working_is_not_stopped(tmp_path, monkeypatch):
    """Longer than the stall limit, silent the whole time, but writing frames: it is left to finish. (A render
    was once stopped at a fixed 360 seconds whatever it was doing.)"""
    monkeypatch.setattr(agent_video, "STALL_TIMEOUT", 1)
    client = _studio(tmp_path, monkeypatch,
                     "import pathlib, time\n"
                     "for i in range(12):\n"
                     "    pathlib.Path(f'frame{i}.png').write_bytes(b'x')\n"
                     "    time.sleep(0.25)\n" + MP4)
    assert client.post("/api/video/studio/render", json={"prompt": "A long one"}).status_code == 200
    job = _finished(client)
    assert job["error"] == "" and job["url"].endswith(".mp4") and job["elapsed"] >= 3, job


def test_a_stalled_agent_is_stopped_and_says_why(tmp_path, monkeypatch):
    monkeypatch.setattr(agent_video, "STALL_TIMEOUT", 1)
    client = _studio(tmp_path, monkeypatch, "import time\ntime.sleep(60)\n")
    assert client.post("/api/video/studio/render", json={"prompt": "Never made"}).status_code == 200
    job = _finished(client)
    assert job["stage"] == "Stopped" and "stalled" in job["error"] and not job["url"], job
    assert list((tmp_path / "studio_tmp").iterdir()) == []


def test_an_agent_that_stalls_after_finishing_the_video_still_gives_it(tmp_path, monkeypatch):
    monkeypatch.setattr(agent_video, "STALL_TIMEOUT", 1)
    client = _studio(tmp_path, monkeypatch, "import pathlib, time\n" + MP4 + "time.sleep(60)\n")
    assert client.post("/api/video/studio/render", json={"prompt": "Made, then hung"}).status_code == 200
    job = _finished(client)
    assert job["error"] == "" and job["url"].endswith(".mp4"), job


def test_a_video_about_a_paper_gets_a_copy_of_its_text_and_a_longer_brief(tmp_path, monkeypatch):
    monkeypatch.setattr(paths, "user_data_dir", lambda: tmp_path / "data")
    monkeypatch.setattr(agent_video, "_studio_tmp_base", lambda: tmp_path / "studio_tmp")
    (tmp_path / "studio_tmp").mkdir(parents=True, exist_ok=True)
    seen = tmp_path / "seen.json"

    # the stand-in agent notes what it was given, then writes the video
    fake_cli = tmp_path / "fake_cli.py"
    fake_cli.write_text(
        "import json, pathlib\n"
        f"pathlib.Path({str(seen)!r}).write_text(json.dumps({{'brief': pathlib.Path('brief.md').read_text(),"
        " 'paper': pathlib.Path('paper.md').read_text(), 'files': sorted(p.name for p in pathlib.Path('.').iterdir())}))\n"
        "pathlib.Path('output.mp4').write_bytes(b'\\x00\\x00\\x00\\x18ftypmp42' + b'A' * 4096)\n",
        encoding="utf-8",
    )

    class _FakeBackend:
        id = "claude"
        name = "Claude Code"

    monkeypatch.setattr(agent_video.agents_mod, "active", lambda: _FakeBackend())
    monkeypatch.setattr(agent_video, "_find_cli_binary", lambda bid: str(fake_cli))
    monkeypatch.setattr(agent_video, "_resolved_model", lambda bid: "opus")
    monkeypatch.setattr(agent_video, "_build_cmd", lambda *a: ([sys.executable, str(fake_cli)], dict(__import__("os").environ), ""))

    papers = {"p1": {"id": "p1", "title": "Attention Is All You Need", "text": "We propose the Transformer. BLEU 28.4."},
              "scan": {"id": "scan", "title": "A scan", "text": "  "}}
    app = FastAPI()
    vault = tmp_path / "vault"
    vault.mkdir()
    manim_api.install(app, root_of=lambda: vault)
    agent_video.install(app, root_of=lambda: vault, paper_of=papers.get)
    client = TestClient(app)
    assert client.put("/api/video/studio/settings", json={"enabled": True}).status_code == 200

    assert client.post("/api/video/studio/render", json={"prompt": "Explain it", "paper": "gone"}).status_code == 404
    r = client.post("/api/video/studio/render", json={"prompt": "Explain it", "paper": "scan"})
    assert r.status_code == 400 and "no readable text" in r.json()["detail"]

    assert client.post("/api/video/studio/render", json={"prompt": "Explain it", "paper": "p1"}).status_code == 200
    deadline = time.monotonic() + 15.0
    st = {}
    while time.monotonic() < deadline:
        st = client.get("/api/video/studio/status").json()
        if st["job"]["done"]:
            break
        time.sleep(0.1)
    assert st["job"]["done"] is True and st["job"]["error"] == "", st["job"]

    got = json.loads(seen.read_text())
    assert got["paper"] == "We propose the Transformer. BLEU 28.4."
    assert got["files"] == ["brief.md", "paper.md"]  # the one paper, nothing else of the library
    assert "Attention Is All You Need" in got["brief"] and "./paper.md" in got["brief"] and "Explain it" in got["brief"]
    assert "60 to 150 seconds" in got["brief"] and "Never invent" in got["brief"]
    assert json.loads((manim_api._video_dir(vault) / f"{st['job']['vid']}.json").read_text())["paper"] == "p1"
    assert list((tmp_path / "studio_tmp").iterdir()) == []
