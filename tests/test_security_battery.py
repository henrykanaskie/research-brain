"""One battery of hostile requests against the request checks (app/security.py, app/pairing.py, app/localauth.py),
for the three kinds of caller: this computer, a paired phone, and a device that was never paired.

Every row must be refused, whoever sends it. The rows are the protections the middleware gave before the local
access token existed (the Host allowlist, the Origin and fetch-metadata rules, the body rules, pairing, the
computer-only paths), so this file also runs unchanged against that older code, where app.localauth is missing:
the comparison that shows no check was lost when the token was added. Rows that only the newer code knows
(the token itself, a phone not seen for 30 days) skip themselves there.
"""
from __future__ import annotations

import importlib
import sys
from datetime import datetime, timedelta, timezone

import pytest

from rb_app import load_server, purge_app

NAME = "my-mac.tail1234.ts.net"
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
    """The middleware with its real policy, a paired phone's cookie, and the three callers."""
    monkeypatch.setenv("RB_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("RB_ALLOWED_HOSTS", NAME)
    monkeypatch.setenv("RB_PORT", str(PORT))
    monkeypatch.delenv("RB_HOST", raising=False)
    purge_app()
    security = importlib.import_module("research_brain.security")
    pairing = importlib.import_module("research_brain.pairing")
    try:
        localauth = importlib.import_module("research_brain.localauth")
    except ImportError:  # the code from before the token
        localauth = None
    mw = security.SecurityMiddleware(None)
    code = pairing.new_code()[0]
    _dev, cookie = pairing.claim(code, "Test phone", "Mozilla/5.0 (iPhone)", "100.101.102.7")
    token = {"X-RB-Token": localauth.token()} if localauth else {}

    def local(method, path, headers=None, host=f"127.0.0.1:{PORT}"):
        return scope(method, path, ("127.0.0.1", 50000), host, {**token, **(headers or {})})

    def phone(method, path, headers=None, host=NAME):  # through `tailscale serve`: https, a loopback peer, proxy headers
        return scope(method, path, ("127.0.0.1", 50001), host,
                     {"x-forwarded-for": "100.101.102.7", "x-forwarded-proto": "https",
                      "cookie": f"rb_device={cookie}", **(headers or {})})

    def stranger(method, path, headers=None, host=NAME):  # the same road, never paired
        return scope(method, path, ("127.0.0.1", 50002), host,
                     {"x-forwarded-for": "100.101.102.9", "x-forwarded-proto": "https", **(headers or {})})

    yield {"mw": mw, "pairing": pairing, "localauth": localauth, "cookie": cookie, "token": token,
           "local": local, "phone": phone, "stranger": stranger}
    purge_app()


JSON = {"content-type": "application/json", "content-length": "2"}

# (what, method, path, extra headers, Host or None to keep the caller's own, the status a signed-in caller gets)
HOSTILE = [
    ("Host of another site", "GET", "/api/notes", {}, "evil.example", 421),
    ("Host of another site with our port (DNS rebinding)", "GET", "/api/notes", {}, f"evil.example:{PORT}", 421),
    ("Host that only starts like loopback", "GET", "/api/notes", {}, f"127.0.0.1.evil.example:{PORT}", 421),
    ("Host with userinfo", "GET", "/api/notes", {}, "localhost@evil.example", 421),
    ("Host of a LAN address nobody allowed", "GET", "/api/notes", {}, f"192.168.1.5:{PORT}", 421),
    ("empty Host", "GET", "/api/notes", {}, "", 421),
    ("rebinding Host on a write", "POST", "/api/notes", JSON, f"evil.example:{PORT}", 421),
    ("Origin of another site, read", "GET", "/api/notes", {"origin": "https://evil.example"}, None, 403),
    ("Origin of another site, write", "POST", "/api/notes", {**JSON, "origin": "https://evil.example"}, None, 403),
    ("Origin null (a sandboxed frame, a file)", "POST", "/api/notes", {**JSON, "origin": "null"}, None, 403),
    ("Origin on this computer, another port", "POST", "/api/notes", {**JSON, "origin": "http://127.0.0.1:9999"}, None, 403),
    ("Origin localhost, another port", "GET", "/api/notes", {"origin": "http://localhost:3000"}, None, 403),
    ("Origin that only starts like ours", "GET", "/api/notes", {"origin": f"http://127.0.0.1:{PORT}.evil.example"}, None, 403),
    ("Origin of an unknown extension", "POST", "/api/notes", {**JSON, "origin": "chrome-extension://" + "a" * 32}, None, 403),
    ("Origin null on a page", "GET", "/", {"origin": "null"}, None, 403),
    ("cross-site subresource (an <img>), no Origin", "GET", "/api/notes",
     {"sec-fetch-site": "cross-site", "sec-fetch-mode": "no-cors", "sec-fetch-dest": "image"}, None, 403),
    ("cross-site frame", "GET", "/", {"sec-fetch-site": "cross-site", "sec-fetch-mode": "navigate", "sec-fetch-dest": "iframe"}, None, 403),
    ("same-site fetch", "GET", "/api/notes", {"sec-fetch-site": "same-site", "sec-fetch-mode": "cors"}, None, 403),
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
    ("raw upload path, JSON", "POST", "/api/capture/photo", JSON, None, 415),
    ("JSON body past the size limit", "POST", "/api/notes", {"content-type": "application/json", "content-length": str(1 << 30)}, None, 413),
]


def refused(mw, sc):
    got = mw.check(sc)
    return got[0] if got else None


@pytest.mark.parametrize("row", HOSTILE, ids=[r[0] for r in HOSTILE])
def test_hostile_requests_are_refused_for_every_caller(world, row):
    what, method, path, headers, host, status = row
    mw = world["mw"]
    for who in ("local", "phone", "stranger"):
        make = world[who]
        sc = make(method, path, headers) if host is None else make(method, path, headers, host=host)
        got = refused(mw, sc)
        assert got is not None, f"{what}: let through for {who}"
        # the unpaired device is turned away for being unpaired (401) unless the Host check, which comes first, did it
        want = (status,) if who != "stranger" or status == 421 else (401,)
        if who == "phone" and status != 421 and path == "/api/quit":
            want = (403,)
        assert got in want, f"{what}: {who} got {got}, expected {want}"


def test_the_callers_themselves_pass(world):
    """The battery means something only if the same callers are let through when they behave."""
    mw = world["mw"]
    assert refused(mw, world["local"]("GET", "/api/notes")) is None
    assert refused(mw, world["local"]("POST", "/api/notes", JSON)) is None
    assert refused(mw, world["local"]("POST", "/api/notes", {**JSON, "origin": f"http://127.0.0.1:{PORT}"})) is None
    assert refused(mw, world["phone"]("GET", "/api/notes")) is None
    assert refused(mw, world["phone"]("POST", "/api/notes", {**JSON, "origin": f"https://{NAME}"})) is None
    assert refused(mw, world["stranger"]("GET", "/pair")) is None  # the pairing page is all a stranger gets


UNPAIRED = [
    ("no credential, API", "GET", "/api/notes", {}),
    ("no credential, page", "GET", "/", {"sec-fetch-dest": "document"}),
    ("no credential, a PDF", "GET", "/pdf/abc", {}),
    ("no credential, an attachment", "GET", "/attachments/a.png", {}),
    ("no credential, the app's code", "GET", "/static/app.js", {}),
    ("no credential, events stream", "GET", "/api/events", {}),
    ("no credential, write", "POST", "/api/notes", JSON),
    ("forged cookie", "GET", "/api/notes", {"cookie": "rb_device=" + "A" * 43}),
    ("empty cookie", "GET", "/api/notes", {"cookie": "rb_device="}),
    ("cookie of another name", "GET", "/api/notes", {"cookie": "rb_devicex=COOKIE; xrb_device=COOKIE"}),
    ("forged Bearer", "GET", "/api/notes", {"authorization": "Bearer " + "A" * 43}),
    ("oversized Bearer", "GET", "/api/notes", {"authorization": "Bearer " + "A" * 5000}),
    ("the cookie's hash instead of the cookie", "GET", "/api/notes", {"cookie": "rb_device=HASH"}),
    ("claims to be the computer by header", "GET", "/api/notes", {"x-rb-token": "A" * 43}),
    ("the local cookie name with junk", "GET", "/api/notes", {"cookie": f"rb_local_{PORT}=" + "a" * 64}),
]


@pytest.mark.parametrize("row", UNPAIRED, ids=[r[0] for r in UNPAIRED])
def test_an_unpaired_device_gets_nothing(world, row):
    import hashlib
    what, method, path, headers = row
    cookie = world["cookie"]
    headers = {k: v.replace("COOKIE", cookie).replace("HASH", hashlib.sha256(cookie.encode()).hexdigest())
               for k, v in headers.items()}
    mw = world["mw"]
    # through `tailscale serve`, straight over the LAN, and from this computer with a proxy header added
    roads = [world["stranger"](method, path, headers),
             scope(method, path, ("192.168.1.77", 40000), NAME, headers, server=("192.168.1.5", PORT)),
             scope(method, path, ("192.168.1.77", 40000), f"127.0.0.1:{PORT}", headers, server=("192.168.1.5", PORT)),
             scope(method, path, ("127.0.0.1", 40000), f"127.0.0.1:{PORT}", {**headers, "x-real-ip": "10.0.0.1"})]
    for sc in roads:
        assert refused(mw, sc) == 401, f"{what}: {sc['client']} {dict(sc['headers']).get(b'host')}"


def test_a_revoked_phone_is_locked_out_at_once(world):
    mw, pairing = world["mw"], world["pairing"]
    assert refused(mw, world["phone"]("GET", "/api/notes")) is None
    did = pairing.list_devices()[0]["id"]
    assert pairing.revoke(did)
    assert refused(mw, world["phone"]("GET", "/api/notes")) == 401
    sc = world["phone"]("GET", "/api/notes")
    refused(mw, sc)
    assert not sc.get("rb_device_cookie"), "a revoked phone's cookie must never be renewed"


COMPUTER_ONLY = [("POST", "/api/pair/start"), ("DELETE", "/api/pair/codes"), ("GET", "/api/devices"),
                 ("POST", "/api/devices/token"), ("DELETE", "/api/devices/abc"), ("GET", "/api/vault/export"),
                 ("POST", "/api/vault/import"), ("PUT", "/api/settings"), ("POST", "/api/profiles"),
                 ("PUT", "/api/agents/active"), ("POST", "/api/quit"), ("POST", "/api/update/install"),
                 ("POST", "/api/pick-folder"), ("POST", "/api/papers/import-files"), ("POST", "/api/linked-folders"),
                 ("POST", "/api/zotero/import"), ("POST", "/api/export"), ("PUT", "/api/lookup-keys"),
                 ("POST", "/api/slides/open"), ("POST", "/api/pyrun/install"), ("GET", "/api/cite/auto-exports")]


@pytest.mark.parametrize("method,path", COMPUTER_ONLY)
def test_a_paired_phone_cannot_change_the_computer(world, method, path):
    assert refused(world["mw"], world["phone"](method, path)) == 403
    # the Shortcut's kind of key (a Bearer token) is held to the same paths
    _dev, tok = world["pairing"].issue_token("Shortcut")
    sc = world["stranger"](method, path, {"authorization": f"Bearer {tok}"})
    assert refused(world["mw"], sc) == 403


# ---------------------------------------------------------------- only in the code with the access token
def test_this_computer_needs_the_token_and_a_phone_gains_nothing_from_it(world):
    if world["localauth"] is None:
        pytest.skip("the code from before the access token")
    mw, la = world["mw"], world["localauth"]
    bare = lambda m, p, h=None: scope(m, p, ("127.0.0.1", 50000), f"127.0.0.1:{PORT}", h)  # noqa: E731
    for method, path, headers in [("GET", "/api/notes", {}), ("GET", "/", {}), ("POST", "/api/notes", JSON),
                                  ("GET", "/pdf/abc", {}), ("GET", "/attachments/a.png", {}), ("GET", "/api/events", {}),
                                  ("POST", "/api/quit", JSON), ("GET", "/api/vault/export", {}),
                                  ("GET", "/api/notes", {"x-rb-token": "A" * 43}),
                                  ("GET", "/api/notes", {"x-rb-token": la.token()[:-1]}),
                                  ("GET", "/api/notes", {"x-rb-token": la.cookie_value()}),
                                  ("GET", "/api/notes", {"cookie": f"rb_local_{PORT}=" + "0" * 64}),
                                  ("GET", "/api/notes", {"cookie": f"rb_local_{PORT + 1}={la.cookie_value()}"}),
                                  ("GET", "/api/notes", {"cookie": f"rb_local={la.cookie_value()}"}),
                                  ("GET", "/api/notes", {"authorization": f"Bearer {la.token()}"})]:
        assert refused(mw, bare(method, path, headers)) == 401, (method, path, headers)
    assert refused(mw, bare("GET", "/api/notes", {"cookie": f"rb_local_{PORT}={la.cookie_value()}"})) is None
    # the token and the local cookie are this computer's: from another device they open nothing
    for headers in ({"x-rb-token": la.token()}, {"cookie": f"rb_local_{PORT}={la.cookie_value()}"}):
        assert refused(mw, world["stranger"]("GET", "/api/notes", headers)) == 401
        lan = scope("GET", "/api/notes", ("192.168.1.77", 40000), NAME, headers, server=("192.168.1.5", PORT))
        assert refused(mw, lan) == 401
    # a paired phone's cookie presented on this computer is still a phone: the computer-only paths stay shut
    cookie = {"cookie": f"rb_device={world['cookie']}"}
    assert refused(mw, bare("GET", "/api/notes", cookie)) is None
    assert refused(mw, bare("GET", "/api/vault/export", cookie)) == 403
    assert refused(mw, bare("POST", "/api/quit", cookie)) == 403
    # the token never makes up for a failed earlier check
    tok = world["token"]
    assert refused(mw, scope("GET", "/api/notes", ("127.0.0.1", 50000), f"evil.example:{PORT}", tok)) == 421
    assert refused(mw, bare("GET", "/api/notes", {**tok, "origin": "https://evil.example"})) == 403
    assert refused(mw, bare("POST", "/api/notes", {**tok, "content-type": "text/plain", "content-length": "3"})) == 415
    # a public path is public only after the earlier checks too
    assert refused(mw, bare("POST", "/api/local/unlock", {**JSON, "origin": "https://evil.example"})) == 403
    assert refused(mw, bare("GET", "/api/status", {"sec-fetch-site": "cross-site", "sec-fetch-mode": "no-cors"})) == 403
    assert refused(mw, scope("GET", "/api/status", ("127.0.0.1", 50000), "evil.example")) == 421


def test_a_phone_not_seen_for_thirty_days_is_forgotten(world):
    pairing = world["pairing"]
    if not hasattr(pairing, "COOKIE_AGE"):
        pytest.skip("the code from before the 30-day cookie")
    from research_brain import paths
    devs = paths.load_settings()[pairing.SETTINGS_KEY]
    old = (datetime.now(timezone.utc) - timedelta(days=31)).replace(microsecond=0).isoformat()
    for d in devs:
        d["last_seen"] = old
    paths.save_settings({pairing.SETTINGS_KEY: devs})
    assert refused(world["mw"], world["phone"]("GET", "/api/notes")) == 401
    assert pairing.list_devices() == []


def test_plain_http_cannot_pair_and_cannot_claim_to_be_https(world):
    pairing = world["pairing"]
    if not hasattr(pairing, "may_pair"):
        pytest.skip("the code from before https-only pairing")
    hdr = lambda sc: {k.decode(): v.decode() for k, v in sc["headers"]}  # noqa: E731
    lan = scope("POST", "/api/pair/claim", ("192.168.1.77", 40000), NAME, JSON, server=("192.168.1.5", PORT))
    assert not pairing.may_pair(lan, hdr(lan))
    # X-Forwarded-Proto counts only from a proxy on this computer, never from the network
    for extra in ({"x-forwarded-proto": "https"}, {"x-forwarded-proto": "https", "x-forwarded-for": "127.0.0.1"},
                  {"forwarded": "proto=https;for=127.0.0.1"}, {"x-forwarded-ssl": "on"}, {"x-scheme": "https"}):
        sc = scope("POST", "/api/pair/claim", ("192.168.1.77", 40000), NAME, {**JSON, **extra}, server=("192.168.1.5", PORT))
        assert not pairing.may_pair(sc, hdr(sc)), extra
        assert not pairing.secure_scope(sc, hdr(sc)), extra
    # a proxy on this computer that passes plain http on does not make it https
    sc = scope("POST", "/api/pair/claim", ("127.0.0.1", 40000), NAME, {**JSON, "x-forwarded-for": "192.168.1.77"})
    assert not pairing.may_pair(sc, hdr(sc))
    sc = scope("POST", "/api/pair/claim", ("127.0.0.1", 40000), NAME,
               {**JSON, "x-forwarded-for": "192.168.1.77", "x-forwarded-proto": "http, https"})
    assert not pairing.may_pair(sc, hdr(sc))
    ok = world["stranger"]("POST", "/api/pair/claim", JSON)
    assert pairing.may_pair(ok, hdr(ok))
    c = pairing.set_cookie("tok", True)
    assert all(a in c for a in ("HttpOnly", "SameSite=Strict", "Secure", "Path=/", f"Max-Age={30 * 86400}"))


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
