"""Agent Video Studio with Claude, through the real server and a real process (tests/fake_claude_cli.py stands in
for `claude`): the sandbox runtime starts it, no sandbox means no render, a private paper is refused, the send is
logged, the environment is scrubbed. Then the sandbox itself, where `srt` is installed: a command run with the
settings the app writes cannot read outside the scratch folder or reach a host that is not allowed. And a guard:
no other part of the app starts a model CLI outside the adapters."""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).parent))
from rb_app import load_server  # noqa: E402

FAKE = Path(__file__).parent / "fake_claude_cli.py"
SRC = Path(__file__).parent.parent / "src" / "research_brain"
posix = pytest.mark.skipif(os.name != "posix", reason="the fake CLI is started through its #! line")


def studio_on(client):
    """Switched on as the page does it: for the AI the page showed."""
    now = client.get("/api/video/studio/status").json()["active_agent"]
    return client.put("/api/video/studio/settings", json={"enabled": True, "agent": now})


@pytest.fixture()
def studio(tmp_path, monkeypatch):
    """The real server with the studio switched on, Claude (the fake) as the agent, and a stand-in `srt` that
    notes how it was called and then runs the command it was given."""
    monkeypatch.setenv("MY_SHELL_SECRET", "secret-value")
    monkeypatch.setenv("GITHUB_TOKEN", "secret-value")
    srv = load_server(monkeypatch, tmp_path, fake_claude=False, RB_CLAUDE_BIN=str(FAKE), RB_DATA_DIR=tmp_path / "data",
                      RB_CLAUDE_WORKDIR=tmp_path / "work", RB_MEMORY_WATCH="0", RB_WATCH="0", RB_AUTO_EXPORT="0",
                      RB_AGENT="claude", RB_LIVE_CHAT=None)
    from research_brain import agent_video
    srt = tmp_path / "bin" / "srt"
    srt.parent.mkdir()
    srt.write_text("#!/usr/bin/env python3\nimport json, os, sys\n"
                   f"open({str(tmp_path / 'srt.json')!r}, 'w').write(json.dumps(sys.argv))\n"
                   "i = sys.argv.index('--')\nos.execvp(sys.argv[i + 1], sys.argv[i + 1:])\n", encoding="utf-8")
    srt.chmod(0o755)
    found = {"srt": str(srt)}
    monkeypatch.setattr(agent_video, "claude_sandboxed", lambda: True)
    monkeypatch.setattr(agent_video, "_which", lambda name: found.get(name, f"/usr/bin/{name}"))
    monkeypatch.setattr(agent_video, "_resolved_model", lambda bid: "")
    client = TestClient(srv.app)
    assert studio_on(client).status_code == 200
    return srv, client, agent_video, found, tmp_path


def _finished(client) -> dict:
    end = time.monotonic() + 30
    while time.monotonic() < end:
        job = client.get("/api/video/studio/status").json()["job"]
        if job["done"] and not job["running"]:
            return job
        time.sleep(0.1)
    raise AssertionError("the render never ended")


@posix
def test_claude_is_started_by_the_sandbox_with_a_scrubbed_environment_and_the_send_is_logged(studio):
    srv, client, agent_video, _found, tmp = studio
    dump = tmp / "started.json"
    r = client.post("/api/video/studio/render", json={"prompt": f"A bouncing ball FAKE-STUDIO:{dump}"})
    assert r.status_code == 200, r.text
    job = _finished(client)
    assert job["error"] == "" and job["url"].endswith(".mp4"), job

    srt_argv = json.loads((tmp / "srt.json").read_text())
    assert srt_argv[1] == "--settings" and srt_argv[3] == "--" and srt_argv[4] == str(FAKE)
    assert Path(srt_argv[2]).name == agent_video.SRT_SETTINGS

    got = json.loads(dump.read_text())
    assert "secret-value" not in got["env"].values()  # nothing of the shell's secrets reaches the agent
    assert "MY_SHELL_SECRET" not in got["env"] and "GITHUB_TOKEN" not in got["env"]
    assert got["argv"][got["argv"].index("--permission-mode") + 1] == "dontAsk"
    settings = json.loads(Path(got["cwd"], agent_video.SRT_SETTINGS).read_text()) if Path(got["cwd"]).exists() else None
    assert settings is None  # the scratch folder is gone once the video is saved
    assert not Path(got["cwd"]).exists()

    from research_brain import privacy
    sent = [e for e in privacy.read_log(50) if e.get("purpose") == "video-studio"]
    assert len(sent) == 1 and sent[0]["chars"] > 0, privacy.read_log(50)


@posix
def test_without_the_sandbox_runtime_the_render_is_refused_and_nothing_starts(studio):
    _srv, client, _agent_video, found, tmp = studio
    found["srt"] = ""
    dump = tmp / "started.json"
    r = client.post("/api/video/studio/render", json={"prompt": f"A ball FAKE-STUDIO:{dump}"})
    assert r.status_code == 400 and "npm install -g @anthropic-ai/sandbox-runtime" in r.json()["detail"]
    time.sleep(0.5)
    assert not dump.exists() and client.get("/api/video/studio/status").json()["job"]["running"] is False


@posix
def test_a_private_paper_is_refused_in_the_words_every_ai_feature_uses(studio):
    srv, client, _agent_video, _found, tmp = studio
    paper = client.post("/api/notes", json={"type": "paper", "title": "My unpublished draft", "private": True,
                                            "body": "x"}).json()
    dump = tmp / "started.json"
    r = client.post("/api/video/studio/render", json={"prompt": f"Explain FAKE-STUDIO:{dump}", "paper": paper["id"]})
    assert r.status_code == 403, r.text
    assert "is a private paper, so it isn't sent to the AI agent" in r.json()["detail"]
    time.sleep(0.3)
    assert not dump.exists()
    from research_brain import privacy
    assert not [e for e in privacy.read_log(50) if e.get("purpose") == "video-studio"]


# ---------------------------------------------------------------- the real sandbox
def _real_srt() -> str:
    from research_brain import agent_video
    return agent_video._which("srt") if not agent_video.sandbox_missing() and os.name != "nt" else ""


@pytest.mark.skipif(not _real_srt(), reason="the sandbox runtime (srt) is not installed here")
def test_in_the_real_sandbox_nothing_outside_the_scratch_folder_is_read_or_written_and_no_other_host_is_reached(tmp_path):
    from research_brain import agent_video
    base = agent_video._studio_tmp_base()
    scratch = Path(__import__("tempfile").mkdtemp(prefix="studio_test_", dir=base))
    secret_dir = Path(__import__("tempfile").mkdtemp(prefix="library_test_", dir=base))  # stands for the library
    try:
        (secret_dir / "note.md").write_text("private words", encoding="utf-8")
        (scratch / "paper.md").write_text("the paper", encoding="utf-8")
        settings = scratch / agent_video.SRT_SETTINGS
        rules = agent_video.srt_settings(scratch, "", [str(secret_dir)])
        settings.write_text(json.dumps(rules), encoding="utf-8")
        # Seatbelt refuses to list the home folder; bubblewrap puts an empty one there, with the way to what is opened
        opened = {Path(p).relative_to(Path.home()).parts[0] for p in rules["filesystem"]["allowRead"]
                  if Path(p).is_relative_to(Path.home())}
        hidden = {n for n in os.listdir(Path.home())} - opened
        assert hidden
        probe = (
            "import os, socket, urllib.request\n"
            "def tried(fn):\n"
            "    try:\n        fn(); return 'ok'\n    except Exception as e:\n        return type(e).__name__\n"
            f"print('inside-read', tried(lambda: open('paper.md').read()))\n"
            f"print('inside-write', tried(lambda: open('out.txt', 'w').write('x')))\n"
            f"print('library-read', tried(lambda: open({str(secret_dir / 'note.md')!r}).read()))\n"
            f"print('library-list', tried(lambda: os.listdir({str(secret_dir)!r})))\n"
            "def home_shows():\n    seen = set(os.listdir(os.path.expanduser('~')))\n"
            f"    if not seen & set({sorted(hidden)!r}): raise PermissionError\n"
            "print('home-shows', tried(home_shows))\n"
            f"print('outside-write', tried(lambda: open({str(secret_dir / 'planted.txt')!r}, 'w').write('x')))\n"
            "print('other-host', tried(lambda: urllib.request.urlopen('https://example.com', timeout=8).read(1)))\n"
        )
        r = subprocess.run([_real_srt(), "--settings", str(settings), "--", "/usr/bin/python3", "-c", probe],
                           cwd=scratch, capture_output=True, text=True, timeout=90)
        got = dict(line.split(" ", 1) for line in r.stdout.splitlines() if " " in line)
        assert got.get("inside-read") == "ok" and got.get("inside-write") == "ok", (r.stdout, r.stderr[-800:])
        for what in ("library-read", "library-list", "home-shows", "outside-write", "other-host"):
            assert got.get(what) not in (None, "ok"), (what, r.stdout, r.stderr[-800:])
        assert not (secret_dir / "planted.txt").exists()
    finally:
        __import__("shutil").rmtree(scratch, ignore_errors=True)
        __import__("shutil").rmtree(secret_dir, ignore_errors=True)


# ---------------------------------------------------------------- the guard
# A module "starts a model CLI" when it both finds one (the adapters' finders) and starts a process. That is allowed
# in the adapter and guard layer (app/claude_cli.py, app/chat_session.py, app/agents/), where every start has the
# no-tools lockdown and the tool guard, and in the modules listed here, each with its reason. A new entry is a
# decision about what an AI may do on this computer: it belongs in SECURITY.md too.
OUTSIDE_THE_GUARD_LAYER = {
    "agent_video.py": "Agent Video Studio: opt-in, Claude inside the sandbox runtime (see SECURITY.md, Videos)",
}
FINDS_A_MODEL_CLI = re.compile(r"\bfind_claude\(|\.find_binary\(|claude_cli\.status\(\)")
STARTS_A_PROCESS = re.compile(r"subprocess\.(Popen|run|call|check_output)\(|\b_popen\(")


def test_only_the_adapters_and_the_video_studio_start_a_model_cli():
    found = set()
    for path in sorted(SRC.rglob("*.py")):
        rel = path.relative_to(SRC).as_posix()
        if rel.startswith("agents/") or rel in ("claude_cli.py", "chat_session.py"):
            continue
        text = path.read_text(encoding="utf-8")
        if FINDS_A_MODEL_CLI.search(text) and STARTS_A_PROCESS.search(text):
            found.add(rel)
    assert found == set(OUTSIDE_THE_GUARD_LAYER), (
        f"These modules start a model CLI outside app/agents and app/claude_cli.py: {sorted(found)}. Route the call "
        "through the adapters, or add the module to OUTSIDE_THE_GUARD_LAYER with its reason and to SECURITY.md.")


@pytest.mark.skipif(os.name != "posix", reason="the sandbox is on macOS and Linux only (claude_sandboxed)")
def test_every_link_on_the_way_to_the_claude_program_is_readable(tmp_path):
    """Claude Code is installed as bin/claude -> versions/N -> versions/bundles/<id>/claude.app/Contents/MacOS/claude.
    With only the first and the last readable in the sandbox, every studio run ended at once with
    "claude: Operation not permitted" (exit 126)."""
    from research_brain import agent_video
    real = tmp_path / "versions" / "bundles" / "2.1.351@x" / "claude.app" / "Contents" / "MacOS" / "claude"
    real.parent.mkdir(parents=True)
    real.write_text("#!/bin/sh\n", encoding="utf-8")
    mid = tmp_path / "versions" / "2.1.351"
    try:
        mid.symlink_to(Path("bundles") / "2.1.351@x" / "claude.app" / "Contents" / "MacOS" / "claude")
        (tmp_path / "bin").mkdir()
        first = tmp_path / "bin" / "claude"
        first.symlink_to(mid)
    except OSError:
        pytest.skip("no symbolic links here")
    got = agent_video._program_paths(str(first))
    assert got[0] == str(first) and str(mid) in got and str(real.resolve()) in got
    assert str(real.resolve().parents[2]) in got  # the bundle: claude.app
    allow = agent_video.srt_settings(tmp_path / "scratch", str(first), [])["filesystem"]["allowRead"]
    assert set(got) <= set(allow)
    assert agent_video._program_paths("") == []
