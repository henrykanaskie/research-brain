"""research brain answers only the computer it runs on (app/security.py), and the browser extension's key does only
what the extension does (app/extkeys.py).

Other devices: no address but 127.0.0.1 to listen on, and every route refuses a request from elsewhere, whatever it
carries (the local token, the extension's key, a phone's cookie or a Shortcut's token from a version before 3.1).
The extension's key: EXTENSION_OK and nothing else, including any route added later."""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
import time

import pytest

from rb_app import load_server, purge_app

EXT = {"Origin": "chrome-extension://jjgkmeojpgkgonllpcgmoldlmbckaaia"}
PHONE = ("100.101.102.7", 51000)
NAME = "my-mac.tail1234.ts.net"
OLD_COOKIE, OLD_SHORTCUT, OLD_EXTENSION = "c" * 43, "s" * 43, "e" * 43


def sha(s: str) -> str:
    return hashlib.sha256(s.encode()).hexdigest()


def old_devices() -> list:
    """settings.json as a version before 3.1 left it: a phone, a Shortcut, a browser, and entries damaged by hand."""
    row = {"created": "2026-12-01T00:00:00+00:00", "last_seen": "2026-12-20T00:00:00+00:00"}
    return [{"id": "p1", "name": "iPhone", "hash": sha(OLD_COOKIE), "ua": "Mozilla/5.0 (iPhone)", "kind": "cookie", **row},
            {"id": "s1", "name": "iOS Shortcut", "hash": sha(OLD_SHORTCUT), "ua": "token", "kind": "token", **row},
            {"id": "p0", "name": "From before kinds", "hash": sha("k" * 43), "ua": "token", **row},
            {"id": "x1", "name": "Browser extension", "hash": sha(OLD_EXTENSION), "ua": "extension", "kind": "extension", **row},
            "junk", None, 7, {"kind": "extension"}, {"kind": "extension", "id": "x2", "hash": None}]


@pytest.fixture()
def env(tmp_path, monkeypatch):
    data = tmp_path / "data"
    data.mkdir()
    (data / "settings.json").write_text(json.dumps({"paired_devices": old_devices(), "keep": 1}), encoding="utf-8")
    # what an older setup may still export: it opens nothing now
    server = load_server(monkeypatch, tmp_path, RB_DATA_DIR=data, RB_MEMORY_WATCH="0", RB_WATCH="0",
                         RB_HOST="0.0.0.0", RB_ALLOWED_HOSTS=NAME)
    from fastapi.testclient import TestClient
    owner, stranger = TestClient(server.app), TestClient(server.app)
    stranger.rb_no_token = True
    yield server, owner, stranger
    purge_app()


def test_the_extension_may_do_these_things_and_nothing_else():
    """The whole list, so that a route added to it has to be added here too: what the key opens is decided, not drifted into."""
    from research_brain import extkeys
    assert sorted(extkeys.EXTENSION_OK.split("\n")[1:-1]) == sorted([
        "GET /api/search",
        "GET /api/match",
        "GET /api/topics",
        "POST /api/topics",
        "POST /api/topics/{slug}/notes",
        "POST /api/clip",
        "GET /api/fragments",
        "PATCH /api/fragments/{fid}",
        "DELETE /api/fragments/{fid}",
        "POST /api/fragments/restore",
        "POST /api/import/linked",
        "GET /api/import/linked/prefs",
        "POST /api/import/url",
        "POST /api/import/pdf-bytes",
        "GET /api/cite/search",
        "GET /api/cite/styles",
        "PUT /api/cite/settings",
        "POST /api/cite/keys",
        "POST /api/cite/format",
        "POST /api/extension/open",
    ])


def routes(app) -> set[tuple[str, str]]:
    """(method, path) of every route the running app has, included routers and mounts too."""
    out = set()

    def walk(rs, prefix=""):
        for r in rs:
            inner = getattr(r, "original_router", None)
            if inner is not None:
                walk(inner.routes, prefix + (getattr(getattr(r, "include_context", None), "prefix", "") or ""))
            else:
                out.update((m, prefix + r.path) for m in (getattr(r, "methods", None) or {"GET"}))
    walk(app.routes)
    return out


def test_every_endpoint_is_in_the_api_doc(env):
    norm = lambda t: re.sub(r"\{[^}]*\}", "{}", t)  # noqa: E731
    doc = norm((Path(__file__).resolve().parents[1] / "API.md").read_text(encoding="utf-8"))
    missing = sorted(f"{m} {p}" for m, p in routes(env[0].app) if p.startswith("/api/")
                     and not re.search(re.escape(norm(p)) + r"(?![\w/-])", doc))
    assert not missing, f"add these to API.md: {missing}"


def concrete(path: str) -> str:
    return re.sub(r"\{[^}]+\}", "x", path)


def scope(method, path, client=("127.0.0.1", 50000), host="127.0.0.1:8765", headers=None, kind="http"):
    h = {"host": host, **(headers or {})}
    return {"type": kind, "method": method, "path": path, "scheme": "http", "client": client, "server": ("127.0.0.1", 8765),
            "headers": [(k.lower().encode(), v.encode()) for k, v in h.items()]}


# ---------------------------------------------------------------- other devices
def test_no_other_device_gets_anything_on_any_route(env):
    """Every route, asked for straight over a network, through a proxy on this computer, and under another name:
    refused, with each credential there is or ever was."""
    from research_brain import localauth
    from research_brain.security import SecurityMiddleware
    server, _owner, _stranger = env
    mw = SecurityMiddleware(server.app)
    carried = [{}, {"x-rb-token": localauth.token()}, {"cookie": f"rb_local_8765={localauth.cookie_value()}"},
               {"authorization": f"Bearer {OLD_EXTENSION}"}, {"authorization": f"Bearer {OLD_SHORTCUT}"},
               {"cookie": f"rb_device={OLD_COOKIE}"}]
    table = routes(server.app)
    assert len(table) > 300, "the route walk lost routes"
    for method, path in table:
        p = concrete(path)
        for cred in carried:
            for sc in (scope(method, p, client=PHONE, headers=cred),
                       scope(method, p, headers={**cred, "x-forwarded-for": "100.101.102.7", "x-forwarded-proto": "https"}),
                       scope(method, p, headers={**cred, "tailscale-user-login": "me@example.com"}),
                       scope(method, p, client=PHONE, headers=cred, kind="websocket")):
                assert mw.check(sc)[0] == 403, (method, path, sc)
            assert mw.check(scope(method, p, host=NAME, headers=cred))[0] == 421, (method, path)


def test_the_pairing_routes_are_gone_and_old_keys_open_nothing_here_either(env):
    server, owner, stranger = env
    for method, path in (("POST", "/api/pair/start"), ("POST", "/api/pair/claim"), ("DELETE", "/api/pair/codes"),
                         ("GET", "/api/device"), ("POST", "/api/device/forget"), ("GET", "/api/devices"),
                         ("POST", "/api/devices/token"), ("GET", "/pair"), ("GET", "/share"), ("POST", "/api/capture/photo")):
        assert owner.request(method, path, json={} if method == "POST" else None).status_code in (404, 405), path
    # on this computer itself, a phone's cookie or a Shortcut's token is nothing
    for h in ({"Cookie": f"rb_device={OLD_COOKIE}"}, {"Authorization": f"Bearer {OLD_COOKIE}"},
              {"Authorization": f"Bearer {OLD_SHORTCUT}"}, {"Authorization": f"Bearer {'k' * 43}"}):
        assert stranger.get("/api/graph", headers=h).status_code == 401
        assert stranger.post("/api/clip", json={"quote": "x"}, headers=h).status_code == 401
        assert stranger.get("/api/search?q=x", headers=h).status_code == 401


def test_the_server_can_only_be_started_on_this_computer(tmp_path, monkeypatch, capsys):
    """No --host, and RB_HOST does nothing: what `serve` starts listens on 127.0.0.1."""
    monkeypatch.setenv("RB_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("RB_HOST", "0.0.0.0")
    monkeypatch.setenv("RB_VAULT", str(tmp_path / "vault"))
    purge_app()
    from research_brain import cli
    with pytest.raises(SystemExit):
        cli.main(["serve", "--host", "0.0.0.0", "--no-open"])
    started = []

    class Child:
        returncode = 0

        def __init__(self, args, **kw):
            started.append(args)

        def wait(self, *a, **k):
            return 0

        def poll(self):
            return 0
    monkeypatch.setattr(cli, "_port_in_use", lambda host, port: False)
    monkeypatch.setattr(cli.subprocess, "Popen", Child)
    monkeypatch.setattr(cli.signal, "signal", lambda *a: None)
    cli.main(["serve", "--port", "8799", "--no-open"])
    args = next(a for a in started if "uvicorn" in a)
    assert args[args.index("--host") + 1] == "127.0.0.1" and "0.0.0.0" not in args
    purge_app()


def test_what_counts_as_this_computer():
    from research_brain.security import on_this_computer
    here = scope("GET", "/")
    assert on_this_computer(here, {}) and on_this_computer({"client": ("::1", 1)}, {})
    for client in (("100.64.0.1", 2), ("192.168.1.5", 2), ("0.0.0.0", 2), ("", 0), ("unix", 0), None):
        assert not on_this_computer({"client": client, "server": ("100.64.0.1", 8765)}, {}), client
    for h in ("x-forwarded-for", "forwarded", "x-real-ip", "x-forwarded-host", "tailscale-user-login"):
        assert not on_this_computer(here, {h: "127.0.0.1"}), h


# ---------------------------------------------------------------- what an older version stored
def test_old_stored_devices_are_passed_over_and_kept(env):
    """The library opens with them there; only the browser's key is one; connecting, using and revoking a browser
    leaves the others exactly as they were."""
    from research_brain import extkeys, paths
    _server, owner, stranger = env
    others = [d for d in old_devices() if not (isinstance(d, dict) and d.get("id") == "x1")]
    kept = lambda: [d for d in paths.load_settings()["paired_devices"] if not extkeys._is_key(d)]  # noqa: E731
    assert [k["name"] for k in owner.get("/api/extension/keys").json()["keys"]] == ["Browser extension"]
    # a browser connected before keeps working
    assert stranger.get("/api/search?q=x", headers={**EXT, "Authorization": f"Bearer {OLD_EXTENSION}"}).status_code == 200
    assert kept() == others
    code = owner.post("/api/extension/code").json()["code"]
    assert stranger.post("/api/extension/connect", json={"code": code}, headers=EXT).status_code == 201
    assert len(owner.get("/api/extension/keys").json()["keys"]) == 2 and kept() == others
    assert owner.delete("/api/extension/keys/p1").status_code == 404  # not a key any more
    assert owner.delete("/api/extension/keys/x1").status_code == 200 and kept() == others
    assert stranger.get("/api/search?q=x", headers={**EXT, "Authorization": f"Bearer {OLD_EXTENSION}"}).status_code == 401
    assert paths.load_settings()["keep"] == 1


@pytest.mark.parametrize("stored", ["junk", 7, {"id": "x"}, None, [[]]])
def test_a_damaged_list_is_no_key_and_no_error(tmp_path, monkeypatch, stored):
    monkeypatch.setenv("RB_DATA_DIR", str(tmp_path))
    (tmp_path / "settings.json").write_text(json.dumps({"paired_devices": stored}), encoding="utf-8")
    purge_app()
    from research_brain import extkeys
    assert extkeys.list_keys() == [] and extkeys.key_for({"authorization": "Bearer x"}) is None
    _key, tok = extkeys.claim(extkeys.new_code()[0], "here")
    assert extkeys.key_for({"authorization": f"Bearer {tok}"})
    purge_app()


# ---------------------------------------------------------------- the extension's key
def test_the_extensions_key_reaches_its_own_list_and_nothing_else(env):
    from research_brain import extkeys, localauth
    from research_brain.security import SecurityMiddleware
    server, _owner, _stranger = env
    mw = SecurityMiddleware(server.app)
    key = {"authorization": f"Bearer {OLD_EXTENSION}"}
    ok = {tuple(line.split()) for line in extkeys.EXTENSION_OK.split("\n") if line}
    live = routes(server.app)
    assert not ok - live, "these routes no longer exist"
    for method, path in live:
        p = concrete(path)
        if localauth.is_public(p, method) or p.startswith("/api/pyodide/files/") or path == "/static":
            continue
        got = mw.check(scope(method, p, headers=key))
        if (method, path) in ok:
            assert got is None, (method, path)
        else:
            assert got and got[0] == 403, (method, path)
        assert mw.check(scope(method, p, headers=key, kind="websocket"))[0] == 403, (method, path)


@pytest.mark.parametrize("path", ["/api/topics/x/../../manim/render", "/api/fragments/x/../../notes/n", "/api/fragments/x\n",
                                  "/api/topics/x/notes/", "//api/clip", "/api/clip/", "/API/clip", "/api/clip;x=1", "/api/clip\x00"])
def test_no_way_around_the_list_by_spelling_a_path_differently(path):
    from research_brain import extkeys
    for method in ("GET", "POST", "PATCH", "DELETE", "PUT", "HEAD"):
        assert not extkeys.allowed(path, method), (method, path)
    assert extkeys.allowed("/api/clip", "POST") and not extkeys.allowed("/api/clip", "OPTIONS")
    assert extkeys.allowed("/api/search", "HEAD") and not extkeys.allowed("/api/clip", "HEAD")


def test_what_the_extension_asks_for_works_with_its_key(env):
    """The calls extension/*.js make, start to end; and every /api path named there is in the list."""

    from research_brain import extkeys, localauth
    _server, _owner, stranger = env
    h = {**EXT, "Authorization": f"Bearer {OLD_EXTENSION}"}
    for path in ("/api/status", "/api/search?q=x", "/api/match?url=https://example.org", "/api/topics",
                 "/api/fragments?url=https://example.org", "/api/import/linked/prefs", "/api/cite/styles", "/api/cite/search?q=x"):
        assert stranger.get(path, headers=h).status_code == 200, path
    clip = stranger.post("/api/clip", json={"quote": "ions enter at the sound speed", "url": "https://example.org/a",
                                            "page_title": "A page", "note": "", "locator": ""}, headers=h)
    assert clip.status_code == 201, clip.text
    fid, nid = clip.json()["fragment"]["id"], clip.json()["parent"]["id"]
    assert stranger.patch(f"/api/fragments/{fid}", json={"note": "check"}, headers=h).status_code == 200
    slug = stranger.post("/api/topics", json={"name": "Sheaths"}, headers=h).json()["slug"]
    assert stranger.post(f"/api/topics/{slug}/notes", json={"ids": [nid]}, headers=h).status_code == 200
    assert stranger.put("/api/cite/settings", json={"copy": "citekey"}, headers=h).status_code == 200
    gone = stranger.delete(f"/api/fragments/{fid}", headers=h)
    assert gone.status_code == 200
    assert stranger.post("/api/fragments/restore", json=gone.json()["restore"], headers=h).status_code in (200, 201)
    # named in the extension's own code
    named = set()
    for f in (Path(__file__).resolve().parents[1] / "extension").glob("*.js"):
        named |= set(re.findall(r"""["'`](/api/[^"'`?]*)""", f.read_text(encoding="utf-8")))
    assert len(named) > 15
    for p in named:
        p = re.sub(r"\$\{[^}]*\}", "x", p)
        assert any(extkeys.allowed(p, m) or localauth.is_public(p, m) for m in ("GET", "POST", "PUT", "PATCH", "DELETE")), p


def test_codes_work_once_expire_and_cannot_be_guessed_in_bulk(env, monkeypatch):
    from research_brain import extkeys
    _server, owner, stranger = env
    connect = lambda code: stranger.post("/api/extension/connect", json={"code": code}, headers=EXT)  # noqa: E731
    made = owner.post("/api/extension/code")
    assert made.status_code == 201 and made.json()["expires_in"] == 600 and made.headers["cache-control"] == "no-store"
    assert connect(made.json()["code"]).status_code == 201
    assert connect(made.json()["code"]).status_code == 400          # once
    code = owner.post("/api/extension/code").json()["code"]
    real = time.monotonic
    monkeypatch.setattr(extkeys.time, "monotonic", lambda: real() + extkeys.CODE_TTL + 5)
    assert connect(code).status_code == 410                          # too late
    monkeypatch.setattr(extkeys.time, "monotonic", real)
    extkeys._fails.clear()
    for _ in range(extkeys.FAIL_PER_CLIENT):
        assert connect("wrong").status_code == 400
    assert connect(owner.post("/api/extension/code").json()["code"]).status_code == 429
    # and in all: wrong codes sent from many addresses use up one count
    now = extkeys.time.monotonic()
    extkeys._fails[:] = [(now, f"address {i}") for i in range(extkeys.FAIL_TOTAL)]
    assert connect(owner.post("/api/extension/code").json()["code"]).status_code == 429
