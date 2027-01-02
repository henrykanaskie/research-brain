"""The in-process way for tests to get a research_brain server: a freshly imported app.server on a temporary
vault, with the TF-IDF embedder and no background work, plus small helpers to add notes through the API.

    srv = load_server(monkeypatch, tmp_path)                       # the fake Claude on
    srv = load_server(monkeypatch, tmp_path, fake_claude=False,    # no fake Claude, extra settings
                      RB_MEMORY_WATCH="0", RB_AGENT=None)          # None removes a variable

For a real server process (a port, a browser), use rb_testserver.run_server instead.
"""
from __future__ import annotations

import asyncio
import contextlib
import importlib
import inspect
import sys
import threading


def close_app(server=None) -> None:
    """Stop what an imported app.server left running, the way quitting the app does: its shutdown handlers (the
    question matcher, the watchers, the live chat sessions, ...). An app made with TestClient(app) and no `with`
    never shuts down, so each freshly imported server used to leave its background threads behind for the rest of
    the test run: some 600 by the end of the serial run, and a test process that took 40 s to 9 minutes to end.
    The app can still be used afterwards (what it needs starts again when asked)."""
    server = server if server is not None else sys.modules.get("research_brain.server")
    for stop in reversed(server._on_shutdown if hasattr(server, "app") else []):  # (as the app's _lifespan does)
        try:
            done = stop()
            if inspect.iscoroutine(done):
                asyncio.run(done)
        except Exception:  # noqa: BLE001  a part that was never started has nothing to stop
            pass
    # the matcher's thread ends at its next look: wait for that, so asking it again starts a new one
    matcher = getattr(getattr(getattr(server, "questions_api", None), "ctx", None), "matcher", None)
    thread = getattr(matcher, "_thread", None)
    if thread is not None and thread is not threading.current_thread():
        thread.join(5)


def purge_app(prefix: str = "research_brain") -> None:
    """Forget every imported app module, so the next import reads the environment again. The server that was
    imported is stopped first (close_app)."""
    close_app(sys.modules.get(prefix + ".server"))
    for m in [m for m in sys.modules if m == prefix or m.startswith(prefix + ".")]:
        del sys.modules[m]


def load_server(monkeypatch, tmp_path, *, fake_claude: bool = True, vault=None, offline_scholar=False, **env):
    """Import a fresh app.server on tmp_path/'vault' (or `vault`). Each keyword sets an environment variable
    (None removes it). With offline_scholar, paper lookups and citation fetches never touch the network."""
    monkeypatch.setenv("RB_VAULT", str(vault if vault is not None else tmp_path / "vault"))
    monkeypatch.setenv("RB_EMBEDDER", "tfidf")
    if fake_claude:
        monkeypatch.setenv("RB_FAKE_CLAUDE", "1")
    else:
        monkeypatch.delenv("RB_FAKE_CLAUDE", raising=False)
    for k, v in env.items():
        if v is None:
            monkeypatch.delenv(k, raising=False)
        else:
            monkeypatch.setenv(k, str(v))
    purge_app()
    try:
        srv = importlib.import_module("research_brain.server")
    except RuntimeError as e:  # a thread that the last app left was importing the same modules just then (_DeadlockError)
        if "deadlock detected" not in str(e):
            raise
        purge_app()
        srv = importlib.import_module("research_brain.server")
    if offline_scholar:
        monkeypatch.setattr(srv.scholar, "lookup", lambda q: None)
        monkeypatch.setattr(srv.scholar, "s2_paper", lambda pid: None)
        monkeypatch.setattr(srv.citations, "_sleep", lambda s: None)
    return srv


def load_client(monkeypatch, tmp_path, **env):
    """(load_server(...), a client of it); its start-up work isn't done."""
    from fastapi.testclient import TestClient
    srv = load_server(monkeypatch, tmp_path, **env)
    return srv, TestClient(srv.app)


@contextlib.contextmanager
def running(monkeypatch, tmp_path, **env):
    """(load_server(...), a client of it), started, and stopped again at the end of the block."""
    srv, client = load_client(monkeypatch, tmp_path, **env)
    with client:
        yield srv, client


def add_note(client, **fields) -> str:
    """Create a note through the API (a paper unless `type` says otherwise) and return its id."""
    fields.setdefault("type", "paper")
    r = client.post("/api/notes", json=fields)
    assert r.status_code == 201, r.text
    return r.json()["id"]


def add_paper(client, title, abstract="", **fields) -> str:
    """Create a paper with this title and abstract through the API and return its id."""
    return add_note(client, type="paper", title=title, abstract=abstract, **fields)
