"""Tests for the opt-in sandboxed Agent Video Studio (src/research_brain/agent_video.py)."""
from __future__ import annotations

import json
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
