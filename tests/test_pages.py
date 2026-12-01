"""Interactive pages (```page blocks, static/pages.js; app/pages_api.py): the sealed frame's own policy, the
server refusing what a sandboxed page could send, the format going to every AI agent, and a page that
doesn't run being fixed by whichever agent is connected (here a non-Claude one).

Run:  python -m pytest -q tests/test_pages.py
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
from rb_app import load_server  # noqa: E402
from test_agents import FakeBackend, data_dir  # noqa: E402,F401  (data_dir: the fixture)


@pytest.fixture()
def server(tmp_path, monkeypatch, data_dir):  # noqa: F811
    srv = load_server(monkeypatch, tmp_path, fake_claude=False, RB_MEMORY_WATCH="0", RB_WATCH="0")
    from fastapi.testclient import TestClient
    with TestClient(srv.app) as c:
        yield srv, c


def test_the_frame_has_its_own_sealed_policy(server):
    _srv, c = server
    r = c.get("/pageframe")
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/html")
    csp = r.headers["content-security-policy"]
    # its own policy, not the app's: no network of any kind, scripts only inline, sandboxed even when opened directly
    for d in ("default-src 'none'", "script-src 'unsafe-inline'", "connect-src 'none'", "frame-src 'none'",
              "form-action 'none'", "object-src 'none'", "base-uri 'none'", "frame-ancestors 'self'", "sandbox allow-scripts"):
        assert d in csp, d
    assert "'self'" not in csp.replace("frame-ancestors 'self'", "")  # it can't load anything from the app
    assert "img-src data: blob:" in csp and "font-src data:" in csp
    assert r.headers.get("cache-control") == "no-store"
    # the shell's script isn't cut short by the reporter's own </script> (it's escaped inside the string)
    body = r.text
    assert body.count("</script>") == 1 and "<\\/script>" in body
    # the app's own pages keep the app's policy (nothing loosened there)
    app_csp = c.get("/").headers["content-security-policy"]
    assert "'unsafe-inline'" not in app_csp.split("script-src", 1)[1].split(";", 1)[0]
    assert "frame-src 'self' blob:" in app_csp


def test_requests_from_a_sandboxed_page_are_refused(server):
    """A page runs with an opaque origin: its requests carry Origin: null, which the server refuses (a third lock
    besides the sandbox and connect-src 'none')."""
    _srv, c = server
    assert c.post("/api/notes", json={"type": "note", "title": "x"}, headers={"Origin": "null"}).status_code == 403
    assert c.get("/api/notes", headers={"Origin": "null"}).status_code == 403


def test_every_agent_is_told_about_pages(server):
    srv, _c = server
    from app import formats
    f = formats.get("page")
    assert f and "inline" in f["how"] and "offline" in f["how"]
    p = formats.prompt()
    assert "```page" in p and "<script>" in p
    assert len(f["when"]) + len(f["how"]) + len(f["example"]) < 600  # short: it goes out with chat requests
    # the chat's instructions carry it for every backend (not only Claude)
    from types import SimpleNamespace
    assert "```page" in srv._extras(SimpleNamespace(voice=False))
    assert "```page" not in srv._extras(SimpleNamespace(voice=True))  # spoken answers draw nothing


def test_a_broken_page_is_fixed_by_any_agent(server):
    """POST /api/blocks/repair with a page that threw: the connected agent (a non-Claude one here) gets the page,
    the error and what a page must be, and its corrected block comes back without the fence."""
    srv, c = server
    from app import agents
    fixed = "<!doctype html><html><body><p id=ok>fixed</p></body></html>"
    fb = FakeBackend("local-fake", script=[f"Here you go:\n```page\n{fixed}\n```\n"])
    agents.register(fb)
    try:
        assert c.put("/api/agents/active", json={"id": "local-fake"}).status_code == 200
        broken = "<!doctype html><html><body><script>undefinedFn()</script></body></html>"
        r = c.post("/api/blocks/repair", json={"lang": "page", "src": broken,
                                                "error": "ReferenceError: undefinedFn is not defined (line 1)"})
        assert r.status_code == 200 and r.json()["src"] == fixed
        prompt, _system = fb.prompts[-1]
        assert "undefinedFn is not defined" in prompt and broken in prompt
        assert "```page" in prompt and "offline" in prompt  # the rules for a page went with it
        # nothing to fix is refused; an unknown language is still answered (the agent fixes what it can)
        assert c.post("/api/blocks/repair", json={"lang": "page", "src": "  "}).status_code == 400
    finally:
        agents.unregister("local-fake")


def test_the_page_format_asks_for_sub_and_sup_not_latex():
    """Math in a page isn't typeset (no KaTeX in the sealed frame): T_e came out flat."""
    from app import formats
    how = formats.get("page")["how"]
    assert "<sub>" in how and "LaTeX" in how
    assert "—" not in how and "–" not in how
