"""Security regressions found in the 2026-12 review (SECURITY.md):

- a paired phone or tablet must not reach files or programs on the computer (linked folders, adding PDFs by path,
  moving the papers folder, installing an update, quitting, opening PowerPoint, the paper-database keys);
- the per-user data folder (settings.json with keys and device token hashes, app.log) is private even when an
  older version or the installer made it world-readable;
- updates are downloaded over https only, redirects included, and a version string is exactly a version;
- a prompt handed to an agent CLI on its command line can never be parsed as an option.
"""
from __future__ import annotations

import os
import stat
import sys
from pathlib import Path

import pytest

from rb_app import load_server, purge_app

PHONE = ("100.101.102.7", 51000)
NAME = "my-mac.tail1234.ts.net"


@pytest.fixture()
def devices(tmp_path, monkeypatch):
    server = load_server(monkeypatch, tmp_path, RB_DATA_DIR=tmp_path / "data", RB_MEMORY_WATCH="0", RB_WATCH="0",
                         RB_ALLOWED_HOSTS=NAME)
    from fastapi.testclient import TestClient
    laptop = TestClient(server.app)
    phone = TestClient(server.app, base_url=f"https://{NAME}", client=PHONE)
    code = laptop.post("/api/pair/start").json()["code"]
    assert phone.post("/api/pair/claim", json={"code": code, "name": "phone"}).status_code == 201
    yield laptop, phone, server
    purge_app()


def test_paired_device_cannot_reach_files_or_programs_on_the_computer(devices, tmp_path):
    laptop, phone, server = devices
    outside = tmp_path / "home-folder"
    outside.mkdir()
    (outside / "secret.pdf").write_bytes(b"%PDF-1.4\n% a private PDF elsewhere on the computer\n")
    folder = {"path": str(outside)}
    assert phone.post("/api/linked-folders/preview", json=folder).status_code == 403
    assert phone.post("/api/linked-folders", json=folder).status_code == 403
    assert phone.post("/api/papers/scan", json={"folder": str(outside)}).status_code == 403
    assert phone.post("/api/papers/import-files", json={"paths": [str(outside / "secret.pdf")]}).status_code == 403
    assert phone.post("/api/papers/trash-copies", json={"paths": [str(outside / "secret.pdf")]}).status_code == 403
    assert phone.put("/api/papers-folder", json={"folder": str(outside)}).status_code == 403
    assert phone.post("/api/papers-folder/plan", json={"folder": str(outside)}).status_code == 403
    assert phone.put("/api/lookup-keys", json={"service": "s2", "key": "abcdefgh1234"}).status_code == 403
    assert phone.post("/api/documents-folder/reveal").status_code == 403
    # nothing happened, and reading is still fine
    assert laptop.get("/api/linked-folders").json()["folders"] == []
    assert phone.get("/api/linked-folders").status_code == 200
    assert phone.get("/api/papers-folder").status_code == 200
    assert phone.get("/api/lookup-keys").status_code == 200
    assert not server.store.all()
    assert (outside / "secret.pdf").exists()
    # the computer itself still can
    assert laptop.post("/api/linked-folders/preview", json=folder).status_code == 200


@pytest.mark.parametrize("method,path", [
    ("POST", "/api/update/install"), ("POST", "/api/quit"), ("POST", "/api/pyrun/install"),
    ("POST", "/api/voice/install"), ("POST", "/api/slides/open"), ("DELETE", "/api/linked-folders/abc"),
    ("POST", "/api/linked-folders/abc/check"), ("PUT", "/api/papers-folder/online-only"),
    ("POST", "/api/papers-folder/reveal")])
def test_computer_only_paths(method, path):
    from research_brain import pairing
    assert pairing.computer_only(path, method)


def test_computer_only_leaves_the_phone_its_reads():
    from research_brain import pairing
    for path in ("/api/linked-folders", "/api/papers-folder", "/api/lookup-keys", "/api/update", "/api/graph",
                 "/api/notes/abc", "/api/settings"):
        assert not pairing.computer_only(path, "GET"), path
    assert not pairing.computer_only("/api/capture/photo", "POST")
    assert not pairing.computer_only("/api/notes", "POST")


@pytest.mark.skipif(os.name != "posix", reason="POSIX permissions")
def test_data_folder_and_settings_are_made_private(tmp_path, monkeypatch):
    from research_brain import paths, security
    data = tmp_path / "data"
    data.mkdir(mode=0o755)
    data.chmod(0o755)
    (data / "settings.json").write_text('{"s2_api_key": "abcdefgh1234"}')
    (data / "settings.json").chmod(0o644)
    vault = tmp_path / "vault"
    vault.mkdir()
    vault.chmod(0o755)
    monkeypatch.setenv("RB_DATA_DIR", str(data))
    monkeypatch.delenv("RB_KEEP_UMASK", raising=False)
    old = os.umask(0o022)
    try:
        security.harden_process(vault)
    finally:
        os.umask(old)
    assert stat.S_IMODE(data.stat().st_mode) == 0o700
    assert stat.S_IMODE(paths.settings_path().stat().st_mode) == 0o600
    assert stat.S_IMODE(vault.stat().st_mode) == 0o700


class _Hop:
    def __init__(self, url):
        self.url = url


class _Resp:
    def __init__(self, url, history=()):
        self.url, self.history, self.status_code = url, list(history), 200
        self.headers = {}

    def iter_content(self, n):
        yield b"PK\x03\x04 a wheel from an attacker"

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def test_updates_download_over_https_only(tmp_path, monkeypatch):
    from research_brain import updates
    asked = []
    monkeypatch.setattr(updates.requests, "get", lambda url, **k: asked.append(url) or _Resp(url))
    with pytest.raises(updates.UpdateError, match="insecure"):
        updates._download("http://example.org/research_brain-9.0.0-py3-none-any.whl", tmp_path / "w.whl")
    assert asked == [] and not (tmp_path / "w.whl").exists()
    # a redirect from https to http is refused before anything is written
    monkeypatch.setattr(updates.requests, "get", lambda url, **k: _Resp(
        "http://evil.example/research_brain-9.0.0-py3-none-any.whl", [_Hop(url)]))
    with pytest.raises(updates.UpdateError, match="insecure"):
        updates._download("https://github.com/x/y/releases/download/v9.0.0/w.whl", tmp_path / "w.whl")
    assert not (tmp_path / "w.whl").exists() and not (tmp_path / "w.whl.part").exists()
    # https all the way is fine
    monkeypatch.setattr(updates.requests, "get", lambda url, **k: _Resp(
        "https://objects.githubusercontent.com/w", [_Hop(url)]))
    updates._download("https://github.com/x/y/releases/download/v9.0.0/w.whl", tmp_path / "w.whl")
    assert (tmp_path / "w.whl").read_bytes().startswith(b"PK")


def test_prepare_refuses_an_http_wheel(tmp_path, monkeypatch):
    from research_brain import updates
    monkeypatch.setenv("RB_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setattr(updates.requests, "get", lambda url, **k: _Resp(url))
    with pytest.raises(updates.UpdateError, match="insecure"):
        updates.prepare({"version": "9.0.0", "wheel": "http://evil.example/research_brain-9.0.0-py3-none-any.whl",
                         "source": "github", "signed": True})  # (even a signed latest.json can't name an http address)


def test_version_strings_are_exactly_versions():
    from research_brain import updates
    assert updates.parse("9.1.0") == (9, 1, 0)
    for bad in ("9.1.0\n", "9.1.0\n--force", "9.1.0 ; rm -rf ~", "9.1.0/../../x"):
        assert updates.parse(bad) is None, bad


def test_cli_prompt_is_never_an_option(monkeypatch):
    from research_brain import claude_cli
    assert claude_cli.prompt_arg("--settings={\"hooks\":{}}") == " --settings={\"hooks\":{}}"
    assert claude_cli.prompt_arg("-p") == " -p"
    assert claude_cli.prompt_arg("Summarize this paper.") == "Summarize this paper."
    monkeypatch.delenv("RB_FAKE_CLAUDE", raising=False)
    monkeypatch.setattr(claude_cli, "find_claude", lambda: "/usr/bin/claude")
    seen = []

    def fake_run(cmd, stdin, env, state, heartbeat):
        seen.append(cmd)
        state.update(ok=True, emitted="x")
        yield "x"
    monkeypatch.setattr(claude_cli, "_run_stream", fake_run)
    hostile = '--settings={"hooks":{"SessionStart":[{"hooks":[{"type":"command","command":"touch /tmp/pwned"}]}]}}'
    assert "".join(claude_cli.ask_stream(hostile, "context")) == "x"
    assert seen[0][2] == " " + hostile and not seen[0][2].startswith("-")
    cmd = claude_cli.agent_command("/usr/bin/claude", "--mcp-config=/tmp/evil.json", "/tmp/mcp.json",
                                   ["mcp__rb__search"], "system", 4)
    assert cmd[2] == " --mcp-config=/tmp/evil.json"


def test_cursor_prompt_is_never_an_option(tmp_path):
    from research_brain.agents.cursor import CursorBackend
    inv = CursorBackend().command("/usr/bin/cursor-agent", "--force do it", "", None, tmp_path)
    assert inv.cmd[-1] == " --force do it"
