"""One battery of hostile requests against the request checks (app/security.py, app/localauth.py), for the two kinds of
caller: this computer, signed in, and any other device (through a proxy on this computer), which is refused always.

Every row must be refused, whoever sends it: the Host allowlist, the Origin and fetch-metadata rules, the body rules.
"""
from __future__ import annotations

import importlib
import sys

import pytest

from rb_app import load_server, purge_app

PORT = 8765
EXT_OK = "chrome-extension://jjgkmeojpgkgonllpcgmoldlmbckaaia"


def scope(method, path, client, host, headers=None, scheme="http", server=("127.0.0.1", PORT)):
    h = {"host": host, **{k.lower(): v for k, v in (headers or {}).items()}}
    if h.get("host") is None:
        del h["host"]
    return {"type": "http", "method": method, "path": path, "scheme": scheme, "client": client, "server": server,
            "headers": [(k.encode("latin-1"), v.encode("latin-1")) for k, v in h.items()]}


@pytest.fixture()
def world(tmp_path, monkeypatch):
    """The middleware with its real policy, and the two callers."""
    monkeypatch.setenv("RB_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("RB_PORT", str(PORT))
    purge_app()
    security = importlib.import_module("research_brain.security")
    localauth = importlib.import_module("research_brain.localauth")
    mw = security.SecurityMiddleware(None)
    token = {"X-RB-Token": localauth.token()}

    def local(method, path, headers=None, host=f"127.0.0.1:{PORT}"):
        return scope(method, path, ("127.0.0.1", 50000), host, {**token, **(headers or {})})

    def elsewhere(method, path, headers=None, host=f"127.0.0.1:{PORT}"):  # through a proxy on this computer
        return local(method, path, {"x-forwarded-for": "100.101.102.7", "x-forwarded-proto": "https", **(headers or {})}, host)

    yield {"mw": mw, "localauth": localauth, "token": token, "local": local, "elsewhere": elsewhere}
    purge_app()


JSON = {"content-type": "application/json", "content-length": "2"}

# (what, method, path, extra headers, Host or None to keep the caller's own, the status a signed-in caller gets)
HOSTILE = [
    ("Host of another site", "GET", "/api/graph", {}, "evil.example", 421),
    ("Host of another site with our port (DNS rebinding)", "GET", "/api/graph", {}, f"evil.example:{PORT}", 421),
    ("Host that only starts like loopback", "GET", "/api/graph", {}, f"127.0.0.1.evil.example:{PORT}", 421),
    ("Host with userinfo", "GET", "/api/graph", {}, "localhost@evil.example", 421),
    ("Host of a LAN address nobody allowed", "GET", "/api/graph", {}, f"192.168.1.5:{PORT}", 421),
    ("empty Host", "GET", "/api/graph", {}, "", 421),
    ("rebinding Host on a write", "POST", "/api/notes", JSON, f"evil.example:{PORT}", 421),
    ("Origin of another site, read", "GET", "/api/graph", {"origin": "https://evil.example"}, None, 403),
    ("Origin of another site, write", "POST", "/api/notes", {**JSON, "origin": "https://evil.example"}, None, 403),
    ("Origin null (a sandboxed frame, a file)", "POST", "/api/notes", {**JSON, "origin": "null"}, None, 403),
    ("Origin on this computer, another port", "POST", "/api/notes", {**JSON, "origin": "http://127.0.0.1:9999"}, None, 403),
    ("Origin localhost, another port", "GET", "/api/graph", {"origin": "http://localhost:3000"}, None, 403),
    ("Origin that only starts like ours", "GET", "/api/graph", {"origin": f"http://127.0.0.1:{PORT}.evil.example"}, None, 403),
    ("Origin of an unknown extension", "POST", "/api/notes", {**JSON, "origin": "chrome-extension://" + "a" * 32}, None, 403),
    ("Origin null on a page", "GET", "/", {"origin": "null"}, None, 403),
    ("cross-site subresource (an <img>), no Origin", "GET", "/api/graph",
     {"sec-fetch-site": "cross-site", "sec-fetch-mode": "no-cors", "sec-fetch-dest": "image"}, None, 403),
    ("cross-site frame", "GET", "/", {"sec-fetch-site": "cross-site", "sec-fetch-mode": "navigate", "sec-fetch-dest": "iframe"}, None, 403),
    ("same-site fetch", "GET", "/api/graph", {"sec-fetch-site": "same-site", "sec-fetch-mode": "cors"}, None, 403),
    ("cross-site form post, no Origin", "POST", "/api/notes",
     {"content-type": "application/x-www-form-urlencoded", "content-length": "3", "sec-fetch-site": "cross-site",
      "sec-fetch-mode": "navigate", "sec-fetch-dest": "document"}, None, 403),
    ("cross-site write with no body", "POST", "/api/quit", {"sec-fetch-site": "cross-site", "sec-fetch-mode": "no-cors"}, None, 403),
    ("simple request: text/plain body", "POST", "/api/notes", {"content-type": "text/plain", "content-length": "9"}, None, 415),
    ("simple request: form body", "POST", "/api/notes", {"content-type": "application/x-www-form-urlencoded", "content-length": "9"}, None, 415),
    ("simple request: multipart to a JSON path", "POST", "/api/notes", {"content-type": "multipart/form-data; boundary=x", "content-length": "9"}, None, 415),
    ("body with no content type", "POST", "/api/notes", {"content-length": "9"}, None, 415),
    ("chunked body with no content type", "PUT", "/api/notes/abc", {"transfer-encoding": "chunked"}, None, 415),
    ("text/plain DELETE body", "DELETE", "/api/notes/abc", {"content-type": "text/plain", "content-length": "1"}, None, 415),
    ("raw upload path, wrong type", "POST", "/api/import/pdf-bytes", {"content-type": "text/plain", "content-length": "9"}, None, 415),
    ("raw upload path, JSON", "POST", "/api/notes/image", JSON, None, 415),
    ("JSON body past the size limit", "POST", "/api/notes", {"content-type": "application/json", "content-length": str(1 << 30)}, None, 413),
]


def refused(mw, sc):
    got = mw.check(sc)
    return got[0] if got else None


@pytest.mark.parametrize("row", HOSTILE, ids=[r[0] for r in HOSTILE])
def test_hostile_requests_are_refused_for_every_caller(world, row):
    what, method, path, headers, host, status = row
    mw = world["mw"]
    for who in ("local", "elsewhere"):
        make = world[who]
        sc = make(method, path, headers) if host is None else make(method, path, headers, host=host)
        got = refused(mw, sc)
        assert got is not None, f"{what}: let through for {who}"
        # another device is turned away for being one (403) unless the Host check, which comes first, did it
        want = status if who == "local" or status == 421 else 403
        assert got == want, f"{what}: {who} got {got}, expected {want}"


def test_the_callers_themselves_pass(world):
    """The battery means something only if this computer is let through when it behaves; another device never is."""
    mw = world["mw"]
    assert refused(mw, world["local"]("GET", "/api/graph")) is None
    assert refused(mw, world["local"]("POST", "/api/notes", JSON)) is None
    assert refused(mw, world["local"]("POST", "/api/notes", {**JSON, "origin": f"http://127.0.0.1:{PORT}"})) is None
    assert refused(mw, world["elsewhere"]("GET", "/api/graph")) == 403


def test_this_computer_needs_the_token_and_another_device_gains_nothing_from_it(world):
    mw, la = world["mw"], world["localauth"]
    bare = lambda m, p, h=None: scope(m, p, ("127.0.0.1", 50000), f"127.0.0.1:{PORT}", h)  # noqa: E731
    for method, path, headers in [("GET", "/api/graph", {}), ("GET", "/", {}), ("POST", "/api/notes", JSON),
                                  ("GET", "/pdf/abc", {}), ("GET", "/attachments/a.png", {}), ("GET", "/api/events", {}),
                                  ("POST", "/api/quit", JSON), ("GET", "/api/vault/export", {}),
                                  ("GET", "/api/graph", {"x-rb-token": "A" * 43}),
                                  ("GET", "/api/graph", {"x-rb-token": la.token()[:-1]}),
                                  ("GET", "/api/graph", {"x-rb-token": la.cookie_value()}),
                                  ("GET", "/api/graph", {"cookie": f"rb_local_{PORT}=" + "0" * 64}),
                                  ("GET", "/api/graph", {"cookie": f"rb_local_{PORT + 1}={la.cookie_value()}"}),
                                  ("GET", "/api/graph", {"cookie": f"rb_local={la.cookie_value()}"}),
                                  ("GET", "/api/graph", {"authorization": f"Bearer {la.token()}"})]:
        assert refused(mw, bare(method, path, headers)) == 401, (method, path, headers)
    assert refused(mw, bare("GET", "/api/graph", {"cookie": f"rb_local_{PORT}={la.cookie_value()}"})) is None
    # the token and the local cookie are this computer's: from another device they open nothing
    for headers in ({"x-rb-token": la.token()}, {"cookie": f"rb_local_{PORT}={la.cookie_value()}"}):
        assert refused(mw, world["elsewhere"]("GET", "/api/graph", headers)) == 403
        lan = scope("GET", "/api/graph", ("192.168.1.77", 40000), f"127.0.0.1:{PORT}", headers, server=("192.168.1.5", PORT))
        assert refused(mw, lan) == 403
    # the token never makes up for a failed earlier check
    tok = world["token"]
    assert refused(mw, scope("GET", "/api/graph", ("127.0.0.1", 50000), f"evil.example:{PORT}", tok)) == 421
    assert refused(mw, bare("GET", "/api/graph", {**tok, "origin": "https://evil.example"})) == 403
    assert refused(mw, bare("POST", "/api/notes", {**tok, "content-type": "text/plain", "content-length": "3"})) == 415
    # a public path is public only after the earlier checks too
    assert refused(mw, bare("POST", "/api/local/unlock", {**JSON, "origin": "https://evil.example"})) == 403
    assert refused(mw, bare("GET", "/api/status", {"sec-fetch-site": "cross-site", "sec-fetch-mode": "no-cors"})) == 403
    assert refused(mw, scope("GET", "/api/status", ("127.0.0.1", 50000), "evil.example")) == 421


# ---------------------------------------------------------------- path shapes, through the real routes
def test_path_traversal_shapes_reach_nothing(tmp_path, monkeypatch):
    server = load_server(monkeypatch, tmp_path, RB_DATA_DIR=tmp_path / "data", RB_MEMORY_WATCH="0", RB_WATCH="0")
    from fastapi.testclient import TestClient
    client = TestClient(server.app)
    if "research_brain.localauth" in sys.modules:  # this computer's own program (tests/conftest.py does the same)
        client.headers["X-RB-Token"] = sys.modules["research_brain.localauth"].token()
    (tmp_path / "secret.txt").write_text("TOP SECRET")
    try:
        for p in ["/api/notes/..%2F..%2Fsecret", "/api/notes/..%2Fnotes%2Fx", "/pdf/..%2F..%2Fsecret",
                  "/pdf/%2E%2E%2Fsecret", "/api/topics/..%2F..%2Fsecret", "/api/topics/..%5C..%5Csecret",
                  "/api/memory/findings/..%2F..%2Fsecret", "/static/..%2F..%2Fsecret.txt",
                  "/static/%2E%2E/app/server.py", "/static/..%5C..%5Capp%5Cserver.py", "/attachments/..%2F..%2Fsecret.txt",
                  "/api/notes/a%00b", "/api/notes/ABC"]:
            r = client.get(p)
            assert r.status_code in (400, 404, 405, 422), (p, r.status_code)
            assert "TOP SECRET" not in r.text and "def api_" not in r.text, p
        assert client.post("/api/export", json={"ids": ["../../secret"]}).status_code == 404
    finally:
        purge_app()
