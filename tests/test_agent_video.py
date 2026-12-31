"""Tests for the opt-in sandboxed Agent Video Studio (src/research_brain/agent_video.py)."""
from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from research_brain import agent_video, manim_api, paths


def studio_on(client):
    """Switched on as the page does it: for the AI the page showed."""
    now = client.get("/api/video/studio/status").json()["active_agent"]
    return client.put("/api/video/studio/settings", json={"enabled": True, "agent": now})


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
    r = studio_on(client)
    assert r.status_code == 200
    assert r.json()["enabled"] is True

    # Opt back out
    r = client.put("/api/video/studio/settings", json={"enabled": False})
    assert r.status_code == 200
    assert r.json()["enabled"] is False


def test_build_cmd_isolation_flags(tmp_path, monkeypatch):
    scratch = tmp_path / "scratch"
    scratch.mkdir()

    monkeypatch.setattr(agent_video, "claude_sandboxed", lambda: True)
    monkeypatch.setattr(agent_video, "_which", lambda name: f"/opt/sandbox/bin/{name}")
    for bid in ("claude", "antigravity", "codex"):
        cmd, env, stdin_text = agent_video._build_cmd(bid, f"/usr/bin/{bid}", "test-model", scratch, "brief",
                                                      ["/lib/vault", "/lib/papers"])
        joined = " ".join(cmd)
        assert "--dangerously-skip-permissions" not in cmd
        assert "bypassPermissions" not in cmd
        assert "danger-full-access" not in joined

        if bid == "claude":
            # the whole process is started by the sandbox runtime, always with a settings file of ours
            settings_file = scratch / agent_video.SRT_SETTINGS
            assert cmd[:5] == ["/opt/sandbox/bin/srt", "--settings", str(settings_file), "--", "/usr/bin/claude"]
            s = json.loads(settings_file.read_text(encoding="utf-8"))
            # nothing but these: a setting that is added (sockets, Apple events, a weaker sandbox) would open more
            assert set(s) == {"network", "filesystem"}
            assert s["network"] == {"allowedDomains": ["api.anthropic.com", "claude.ai", "platform.claude.com"], "deniedDomains": []}
            fs = s["filesystem"]
            assert set(fs) == {"denyRead", "allowRead", "allowWrite", "denyWrite"}
            home = str(Path.home())
            assert home in fs["denyRead"] and "/lib/vault" in fs["denyRead"] and "/lib/papers" in fs["denyRead"]
            assert str(paths.user_data_dir()) in fs["denyRead"]  # the access token and settings
            assert str(Path.home() / ".claude" / "projects") in fs["denyRead"]  # earlier conversations
            assert str(scratch.resolve()) in fs["allowRead"]
            # nothing of Claude's own configuration is writable: it would load in the user's later sessions
            assert fs["allowWrite"][0] == str(scratch.resolve())
            assert not any(w in (home, str(Path.home() / ".claude"), str(Path.home() / ".claude.json"))
                           for w in fs["allowWrite"])
            assert "--no-session-persistence" in cmd
            assert cmd[cmd.index("--setting-sources") + 1] == ""
            assert cmd[cmd.index("--permission-mode") + 1] == "dontAsk"  # nothing can prompt or be approved
            assert cmd[cmd.index("--tools") + 1] == "Bash,Read,Write,Edit,Glob,Grep"
            assert "--strict-mcp-config" in cmd
            assert "ANTHROPIC_API_KEY" not in env
        elif bid == "antigravity":
            assert "--disable-slash-commands" in cmd
            settings_file = scratch / ".rb-studio-settings.json"
            assert settings_file.exists()
            s = json.loads(settings_file.read_text(encoding="utf-8"))
            assert s == {"toolPermission": "auto", "allowNonWorkspaceAccess": False, "enableTerminalSandbox": True,
                         "permissions": {"deny": ["read_url(*)", "execute_url(*)", "mcp(*)"], "allow": [], "ask": []},
                         "disableSlashCommands": True, "notifications": False}
            assert str(scratch) in env["HOME"]
        elif bid == "codex":
            assert "--ephemeral" in cmd
            assert "--ignore-user-config" in cmd
            assert "--ignore-rules" in cmd
            assert cmd[cmd.index("--sandbox") + 1] == "workspace-write" and cmd[cmd.index("--cd") + 1] == str(scratch)
            assert {cmd[i + 1] for i, a in enumerate(cmd) if a == "-c"} == {
                'approval_policy="never"', 'web_search="disabled"', "mcp_servers={}", 'history.persistence="none"',
                "analytics.enabled=false", "feedback.enabled=false", "check_for_update_on_startup=false"}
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
        id = "codex"
        name = "Codex CLI"

    monkeypatch.setattr(agent_video.agents_mod, "active", lambda: _FakeBackend())
    monkeypatch.setattr(agent_video, "_find_cli_binary", lambda bid: str(fake_cli))
    monkeypatch.setattr(agent_video, "_resolved_model", lambda bid: "opus")

    orig_build = agent_video._build_cmd

    def _patched_build(bid, bin_path, model, scratch_dir, brief_text, protect=()):
        _cmd, env, stdin_text = orig_build(bid, bin_path, model, scratch_dir, brief_text)
        return [sys.executable, str(fake_cli)], env, ""

    monkeypatch.setattr(agent_video, "_build_cmd", _patched_build)

    client = _make_app(tmp_path)
    assert studio_on(client).status_code == 200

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
        id = "codex"
        name = "Codex CLI"

    monkeypatch.setattr(agent_video.agents_mod, "active", lambda: _FakeBackend())
    monkeypatch.setattr(agent_video, "_find_cli_binary", lambda bid: str(fake_cli))
    monkeypatch.setattr(agent_video, "_resolved_model", lambda bid: "opus")
    monkeypatch.setattr(agent_video, "_build_cmd", lambda *a: ([sys.executable, str(fake_cli)], dict(os.environ), ""))
    client = _make_app(tmp_path)
    assert studio_on(client).status_code == 200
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
        id = "codex"
        name = "Codex CLI"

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
    assert studio_on(client).status_code == 200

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


# ---------------------------------------------------------------- Claude: the sandbox, the environment, the guards
def test_claude_gets_none_of_the_shells_secrets(tmp_path, monkeypatch):
    monkeypatch.setattr(agent_video, "_which", lambda name: f"/opt/sandbox/bin/{name}")
    for k in ("GITHUB_TOKEN", "AWS_SECRET_ACCESS_KEY", "ANTHROPIC_API_KEY", "MY_OWN_SECRET", "NODE_OPTIONS"):
        monkeypatch.setenv(k, "secret-value")
    _cmd, env, _stdin = agent_video._build_cmd("claude", "/usr/bin/claude", "", tmp_path, "brief")
    assert "secret-value" not in env.values()
    assert set(env) <= (set(agent_video.CLAUDE_ENV_KEEP) | set(agent_video.CLAUDE_ENV_KEEP_WINDOWS)
                        | set(agent_video.claude_cli.ENV_FORCE)
                        | {"CLAUDE_CODE_TMPDIR", "MPLBACKEND", "MPLCONFIGDIR", "PYTHONUTF8"})
    assert env["CLAUDE_CODE_TMPDIR"].startswith(str(tmp_path))  # Claude's temp files stay in the scratch folder


def test_without_the_sandbox_there_is_no_render(tmp_path, monkeypatch):
    client = _studio(tmp_path, monkeypatch, MP4)
    claude = type("B", (), {"id": "claude", "name": "Claude Code"})()
    monkeypatch.setattr(agent_video.agents_mod, "active", lambda: claude)
    monkeypatch.setattr(agent_video, "claude_sandboxed", lambda: True)
    monkeypatch.setattr(agent_video, "_which", lambda name: "")  # nothing of the sandbox is installed
    r = client.post("/api/video/studio/render", json={"prompt": "x"})
    assert r.status_code == 400
    assert "npm install -g @anthropic-ai/sandbox-runtime" in r.json()["detail"] and "Nothing was run" in r.json()["detail"]
    st = client.get("/api/video/studio/status").json()
    assert st["job"]["running"] is False and st["sandboxed"] is True and st["sandbox_missing"]


@pytest.mark.skipif(os.name == "nt", reason="the stand-in sandbox is a script with a #! line")
def test_a_sandbox_that_is_installed_and_cannot_start_is_said_before_a_render(tmp_path, monkeypatch):
    """Ubuntu installs bubblewrap and stops it from starting (AppArmor): everything is there, and a render would end
    in an error of the sandbox's own."""
    client = _studio(tmp_path, monkeypatch, MP4)
    monkeypatch.setattr(agent_video.agents_mod, "active", lambda: type("B", (), {"id": "claude", "name": "Claude Code"})())
    monkeypatch.setattr(agent_video, "claude_sandboxed", lambda: True)
    monkeypatch.setattr(agent_video.sys, "platform", "linux")
    srt = tmp_path / "srt"
    srt.write_text("#!/bin/sh\necho 'bwrap: setting up uid map: Permission denied' >&2; exit 1\n", encoding="utf-8")
    srt.chmod(0o755)
    monkeypatch.setattr(agent_video, "_which", lambda name: str(srt))
    st = client.get("/api/video/studio/status").json()
    assert st["sandbox_missing"] == [] and "does not let it start" in st["sandbox_blocked"], st
    r = client.post("/api/video/studio/render", json={"prompt": "x"})
    assert r.status_code == 400 and "does not let it start" in r.json()["detail"] and "Nothing was run" in r.json()["detail"]
    srt.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")  # the system was changed: Check again finds it
    assert client.get("/api/video/studio/status").json()["sandbox_blocked"] == ""


def _sandbox_of(tmp_path, monkeypatch, said: str, node: str):
    """All of the sandbox installed as npm and apt leave it: the runtime with its package.json, which ends with `said`,
    and a Node of version `node`. Returns the runtime's file."""
    package = tmp_path / "lib" / "node_modules" / "@anthropic-ai" / "sandbox-runtime"
    (package / "dist").mkdir(parents=True)
    (package / "package.json").write_text(json.dumps({"engines": {"node": ">=22.12.0"}}), encoding="utf-8")
    files = {"srt": package / "dist" / "cli.js", "node": tmp_path / "bin" / "node", "bwrap": tmp_path / "bin" / "bwrap"}
    files["node"].parent.mkdir()
    files["srt"].write_text(f"#!/bin/sh\ncat >&2 <<'EOF'\n{said}\nEOF\nexit 1\n", encoding="utf-8")
    files["node"].write_text(f"#!/bin/sh\necho {node}\n", encoding="utf-8")
    files["bwrap"].write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    for f in files.values():
        f.chmod(0o755)
    monkeypatch.setattr(agent_video, "claude_sandboxed", lambda: True)
    monkeypatch.setattr(agent_video, "_which", lambda name: str(files.get(name, files["bwrap"])))
    monkeypatch.setattr(agent_video.renderbox.programs, "find", lambda name, *a, **k: str(files.get(name, "")))
    monkeypatch.setattr(agent_video.sys, "platform", "linux")
    return files


OLD_NODE_SAYS = """file:///x/dist/cli.js:2
import pkg from '../package.json' with { type: 'json' };
SyntaxError: Unexpected token 'with'
    at async link (node:internal/modules/esm/module_job:67:21)

Node.js v18.19.1"""


@pytest.mark.skipif(os.name == "nt", reason="the stand-in programs are scripts with a #! line")
@pytest.mark.parametrize("platform", ["linux", "darwin"])
def test_a_node_too_old_for_the_sandbox_is_named_as_the_cause(tmp_path, monkeypatch, platform):
    """Ubuntu 24.04's own Node is 18, and the sandbox runtime needs 22.12: the app blamed AppArmor."""
    files = _sandbox_of(tmp_path, monkeypatch, OLD_NODE_SAYS, "v18.19.1")
    monkeypatch.setattr(agent_video.sys, "platform", platform)
    why = agent_video.sandbox_blocked()
    assert "needs Node.js 22.12.0 or newer" in why and "18.19.1" in why and "nodejs.org" in why and "Locate" in why
    assert "AppArmor" not in why
    files["node"].write_text("#!/bin/sh\necho v22.24.0\n", encoding="utf-8")   # a newer one was installed
    files["srt"].write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    assert agent_video.sandbox_blocked() == ""


@pytest.mark.skipif(os.name == "nt", reason="the stand-in programs are scripts with a #! line")
def test_apparmor_is_named_only_where_it_stops_the_sandbox_and_with_what_to_do(tmp_path, monkeypatch):
    box, says = agent_video.renderbox, "bwrap: No permissions to create new namespace"
    files = _sandbox_of(tmp_path, monkeypatch, says, "v22.24.0")
    limit, rule = tmp_path / "limit", tmp_path / "rule"
    monkeypatch.setattr(box, "APPARMOR_LIMIT", limit)
    monkeypatch.setattr(box, "APPARMOR_BWRAP", rule)
    files["bwrap"].write_text("#!/bin/sh\nexit 1\n", encoding="utf-8")
    why = agent_video.sandbox_blocked()      # refused on a Linux without Ubuntu's setting
    assert "does not let it start" in why and "AppArmor" not in why and "allow them" in why
    limit.write_text("1\n", encoding="ascii")
    why = agent_video.sandbox_blocked()
    assert "AppArmor" in why and "sudo sysctl -w kernel.apparmor_restrict_unprivileged_userns=0" in why and "apparmor_parser" not in why
    assert "kernel.apparmor_restrict_unprivileged_userns=0" in box.missing_note()   # Render video says the same
    files["bwrap"].write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")   # newer Ubuntu: bubblewrap starts, what is in it is stopped
    rule.write_text("", encoding="utf-8")
    files["srt"].write_text("#!/bin/sh\necho 'apply-seccomp: write /proc/self/uid_map: Operation not permitted' >&2; exit 1\n", encoding="utf-8")
    assert f"sudo apparmor_parser -R {rule}" in agent_video.sandbox_blocked()
    files["srt"].write_text("#!/bin/sh\nprintf 'Error: settings: permission denied\\n  at x\\n' >&2; exit 1\n", encoding="utf-8")
    why = agent_video.sandbox_blocked()      # something else: its own words, and nobody is blamed
    assert "(Error: settings: permission denied)" in why and "AppArmor" not in why


def test_the_claude_command_cannot_be_built_without_the_sandbox(tmp_path, monkeypatch):
    monkeypatch.setattr(agent_video, "claude_sandboxed", lambda: True)
    monkeypatch.setattr(agent_video, "_which", lambda name: "")
    with pytest.raises(ValueError, match="sandbox-runtime"):
        agent_video._build_cmd("claude", "/usr/bin/claude", "", tmp_path, "brief")


def test_srt_is_the_sandbox_runtime_not_another_program_of_that_name(tmp_path, monkeypatch):
    """Manim's Python has a subtitle tool called srt: it must never be taken for the sandbox."""
    other = tmp_path / "venv" / "bin"
    real = tmp_path / "node" / "lib" / "node_modules" / "@anthropic-ai" / "sandbox-runtime" / "dist"
    link = tmp_path / "node" / "bin"
    for d in (other, real, link):
        d.mkdir(parents=True)
    (other / "srt").write_text("#!/bin/sh\n", encoding="utf-8")
    (other / "srt").chmod(0o755)
    monkeypatch.delenv("RB_SRT_BIN", raising=False)
    monkeypatch.setenv("PATH", str(other))
    monkeypatch.setattr("research_brain.procs.install_dirs", lambda: [])
    assert agent_video._which("srt") == ""
    if os.name != "nt":
        (real / "cli.js").write_text("#!/bin/sh\n", encoding="utf-8")
        (real / "cli.js").chmod(0o755)
        (link / "srt").symlink_to(real / "cli.js")
        monkeypatch.setenv("PATH", os.pathsep.join([str(other), str(link)]))
        assert agent_video._which("srt") == str(link / "srt")


def test_on_windows_claude_runs_unwrapped_and_the_status_says_it_is_not_sandboxed(tmp_path, monkeypatch):
    client = _studio(tmp_path, monkeypatch, MP4)
    claude = type("B", (), {"id": "claude", "name": "Claude Code"})()
    monkeypatch.setattr(agent_video.agents_mod, "active", lambda: claude)
    monkeypatch.setattr(agent_video, "claude_sandboxed", lambda: False)
    st = client.get("/api/video/studio/status").json()
    assert st["sandboxed"] is False and st["sandbox_missing"] == []
    monkeypatch.undo()
    monkeypatch.setattr(agent_video, "claude_sandboxed", lambda: False)
    cmd, _env, _stdin = agent_video._build_cmd("claude", "/usr/bin/claude", "", tmp_path, "brief")
    assert cmd[0] == "/usr/bin/claude" and not (tmp_path / agent_video.SRT_SETTINGS).exists()


def test_other_agents_report_their_own_sandbox(tmp_path, monkeypatch):
    client = _studio(tmp_path, monkeypatch, MP4)  # Codex
    monkeypatch.setattr(agent_video, "claude_sandboxed", lambda: False)
    st = client.get("/api/video/studio/status").json()
    assert st["sandboxed"] is True and st["sandbox_missing"] == []


def test_only_tool_folders_under_home_are_readable_in_the_sandbox(tmp_path, monkeypatch):
    home = tmp_path / "home"
    venv = home / "data" / "manim-venv"
    base = home / "pythons" / "3.12"
    (base / "bin").mkdir(parents=True)
    venv.mkdir(parents=True)
    (venv / "pyvenv.cfg").write_text(f"home = {base / 'bin'}\nversion = 3.12\n", encoding="utf-8")
    monkeypatch.setattr(agent_video.Path, "home", classmethod(lambda cls: home))
    monkeypatch.setattr(manim_api, "managed_venv_dir", lambda: venv)
    monkeypatch.setattr(manim_api, "managed_tinytex_dir", lambda: home / "data" / "tinytex")  # not installed
    assert agent_video._tool_dirs() == sorted([str(venv.resolve()), str(base.resolve())])

    # a venv made from a system Python, or from one in the home folder itself, opens nothing more
    (venv / "pyvenv.cfg").write_text(f"home = {home}\n", encoding="utf-8")
    assert agent_video._tool_dirs() == [str(venv.resolve())]


def test_a_claude_session_with_any_other_tool_is_stopped_at_its_first_event(tmp_path, monkeypatch):
    init = {"type": "system", "subtype": "init", "tools": ["Bash", "Read", "Write", "Edit", "Glob", "Grep", "WebFetch"]}
    client = _studio(tmp_path, monkeypatch, "import json, time\n"
                     f"print(json.dumps({init!r}), flush=True)\n" + MP4 + "time.sleep(30)\n")
    monkeypatch.setattr(agent_video.agents_mod, "active", lambda: type("B", (), {"id": "claude", "name": "Claude Code"})())
    monkeypatch.setattr(agent_video, "sandbox_missing", lambda: [])
    monkeypatch.setattr(agent_video, "sandbox_blocked", lambda: "")
    assert studio_on(client).status_code == 200  # (on Windows it is agreed to for Claude Code by itself)
    assert client.post("/api/video/studio/render", json={"prompt": "x"}).status_code == 200
    job = _finished(client)
    assert "WebFetch" in job["error"] and job["url"] == "", job

    # Codex and Antigravity have their own sandbox: what they print is not held to Claude's tools
    monkeypatch.setattr(agent_video.agents_mod, "active", lambda: type("B", (), {"id": "codex", "name": "Codex CLI"})())
    (tmp_path / "fake_cli.py").write_text(f"import json, pathlib\nprint(json.dumps({init!r}), flush=True)\n" + MP4, encoding="utf-8")
    assert client.post("/api/video/studio/render", json={"prompt": "x"}).status_code == 200
    assert _finished(client)["error"] == ""


def test_a_render_passes_the_privacy_check_and_gets_what_the_check_returned(tmp_path, monkeypatch):
    _studio(tmp_path, monkeypatch, "import pathlib\n" + MP4)
    papers = {"open": {"id": "open", "title": "Open", "text": "Public text."}}
    app = FastAPI()
    vault = tmp_path / "vault"
    manim_api.install(app, root_of=lambda: vault)
    agent_video.install(app, root_of=lambda: vault, paper_of=papers.get, protect_of=lambda: ["/lib/papers"])
    client = TestClient(app)
    sends = []

    def guard(backend, purpose, *parts, sources=None, approve=(), typed=0):
        sends.append({"purpose": purpose, "parts": parts, "sources": sources, "typed": typed})
        if "leak" in parts[0]:
            raise agent_video.privacy.PrivacyError("This includes private notes, so nothing was sent.")
        return [p.replace("Public", "Checked") for p in parts]

    monkeypatch.setattr(agent_video.agents_mod, "guard_send", guard)
    seen = {}
    real = agent_video._run_studio_job

    def job(root, bid, bin_path, model, prompt, brief, paper=None, protect=()):
        seen.update(brief=brief, paper=paper, protect=list(protect))
        return real(root, bid, bin_path, model, prompt, brief, paper, protect)

    monkeypatch.setattr(agent_video, "_run_studio_job", job)

    r = client.post("/api/video/studio/render", json={"prompt": "a leak", "context": "x"})
    assert r.status_code == 403 and "nothing was sent" in r.json()["detail"]
    assert client.get("/api/video/studio/status").json()["job"]["running"] is False

    assert client.post("/api/video/studio/render", json={"prompt": "Explain", "paper": "open"}).status_code == 200
    assert _finished(client)["error"] == ""
    last = sends[-1]
    assert last["purpose"] == "video-studio" and last["sources"] == ["open"] and last["typed"] == len("Explain")
    assert "Explain" in last["parts"][0] and last["parts"][1] == "Public text."
    assert seen["paper"]["text"] == "Checked text."  # what the agent gets is what the check returned
    assert seen["protect"] == [str(vault), "/lib/papers"]  # the library and its folders, for the sandbox to deny


def test_a_running_render_says_what_has_been_made_so_far(tmp_path, monkeypatch):
    """A render in the background showed only the tool the agent was using and a count of seconds. The agent's
    folder says more: the storyboard and its scenes, each scene's clip as it is rendered, the joined video."""
    client = _studio(tmp_path, monkeypatch,
                     "import pathlib, time\n"
                     "clip = b'\\x00\\x00\\x00\\x18ftypmp42' + b'A' * 4096\n"
                     "pathlib.Path('storyboard.md').write_text('# Storyboard\\n\\n## Scene 1: the problem\\n\\n## Scene 2: the idea\\n\\n### Scene 3: results\\n')\n"
                     "pathlib.Path('scenes').mkdir()\n"
                     "pathlib.Path('scenes/scene1.mp4').write_bytes(clip)\n"
                     "pathlib.Path('scenes/scene2.mp4').write_bytes(clip)\n"
                     "pathlib.Path('scenes/low').mkdir()\n"
                     "pathlib.Path('scenes/low/scene2.mp4').write_bytes(clip)\n"   # a draft of the same scene
                     "pathlib.Path('go').write_text('')\n"
                     "while not pathlib.Path('end').exists(): time.sleep(0.05)\n" + MP4)
    assert client.post("/api/video/studio/render", json={"prompt": "Three scenes"}).status_code == 200
    deadline = time.monotonic() + 20
    scratch = None
    while time.monotonic() < deadline and scratch is None:
        scratch = next((d for d in (tmp_path / "studio_tmp").iterdir() if (d / "go").exists()), None)
        time.sleep(0.05)
    assert scratch is not None
    job = client.get("/api/video/studio/status").json()["job"]
    assert job["running"] and job["made"] == {"storyboard": True, "planned": 3, "clips": 2, "joined": False}, job
    assert "scratch" not in job                   # where the agent works is not the page's business
    (scratch / "end").write_text("")
    done = _finished(client)
    assert done["url"].endswith(".mp4") and "made" not in done and "scratch" not in done


@pytest.mark.parametrize("bid", ["antigravity", "codex"])
def test_no_agent_gets_the_shells_secrets(tmp_path, monkeypatch, bid):
    for k in ("GITHUB_TOKEN", "AWS_SECRET_ACCESS_KEY", "OPENAI_API_KEY", "GEMINI_API_KEY", "MY_OWN_SECRET", "LD_PRELOAD"):
        monkeypatch.setenv(k, "secret-value")
    monkeypatch.setenv("CODEX_HOME", "/where/codex/signs/in")
    _cmd, env, _stdin = agent_video._build_cmd(bid, f"/usr/bin/{bid}", "", tmp_path, "brief")
    assert "secret-value" not in env.values() and env.get("PATH")
    assert (env.get("CODEX_HOME") == "/where/codex/signs/in") == (bid == "codex")


def test_claude_on_windows_is_off_until_you_agree_to_it(tmp_path, monkeypatch):
    """Turned on with Antigravity, which has a sandbox there, it was on for Claude Code too, which has none."""
    monkeypatch.setattr(paths, "user_data_dir", lambda: tmp_path)
    monkeypatch.setattr(agent_video, "claude_sandboxed", lambda: False)
    now = type("Backend", (), {"id": "antigravity", "name": "Antigravity"})()
    monkeypatch.setattr(agent_video.agents_mod, "active", lambda: now)
    client = _make_app(tmp_path)
    assert studio_on(client).json()["enabled"]
    now.id = "claude"
    assert not client.get("/api/video/studio/status").json()["enabled"]
    assert client.put("/api/video/studio/settings", json={"enabled": True}).status_code == 409
    assert studio_on(client).json()["enabled"]


def test_codex_is_off_until_you_agree_to_what_it_can_read(tmp_path, monkeypatch):
    """Turned on with Claude Code, whose sandbox hides your files, it was on for Codex too, and said the same of it."""
    monkeypatch.setattr(paths, "user_data_dir", lambda: tmp_path)
    now = type("Backend", (), {"id": "claude", "name": "Claude Code"})()
    monkeypatch.setattr(agent_video.agents_mod, "active", lambda: now)
    client = _make_app(tmp_path)

    def turn(on):
        return client.put("/api/video/studio/settings", json={"enabled": on, "agent": now.id}).json()
    assert turn(True)["enabled"] and not client.get("/api/video/studio/status").json()["reads_everything"]
    now.id = "codex"
    st = client.get("/api/video/studio/status").json()
    assert st["reads_everything"] and not st["enabled"]
    assert client.post("/api/video/studio/render", json={"prompt": "A ball"}).status_code == 403
    r = client.put("/api/video/studio/settings", json={"enabled": True, "agent": "claude"})  # (the page showed Claude Code's words)
    assert r.status_code == 409 and client.put("/api/video/studio/settings", json={"enabled": True}).status_code == 409
    assert not client.get("/api/video/studio/status").json()["enabled"]
    assert turn(True)["enabled"]
    now.id = "claude"
    assert turn(True)["enabled"] and turn(False)["enabled"] is False
    now.id = "codex"
    assert not client.get("/api/video/studio/status").json()["enabled"]
