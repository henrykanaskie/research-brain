"""The local access token (app/localauth.py, enforced in app/security.py): every request from this computer needs
it, apart from a short list of public paths, each with a reason.

The clients in these tests get the token the way real ones do: `owner` reads the token file (tests/conftest.py makes
the in-process client do what the command line does), a browser trades a launcher ticket for the cookie at /enter,
the extension trades a one-time code for its own key. `stranger` is any other program on the computer: no token.
"""
from __future__ import annotations

import errno
import os
import re
import shutil
import socket
import stat
import subprocess
import sys
import time
import types
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest

from rb_app import load_server, purge_app

ROOT = Path(__file__).resolve().parents[1]
EXT_ORIGIN = "chrome-extension://jjgkmeojpgkgonllpcgmoldlmbckaaia"

# The whole list of what answers without the token. A new entry in localauth.PUBLIC must be added here too, with
# its reason there: that is the point of this list.
EXPECTED_PUBLIC = {
    ("/static", "GET"), ("/static", "HEAD"),
    ("/enter", "GET"),
    ("/api/local/unlock", "POST"),
    ("/api/extension/connect", "POST"),
    ("/api/status", "GET"),
    ("/api/heartbeat", "GET"),
    ("/api/agent/tools/{name}", "POST"),
    ("/pageframe", "GET"),
    ("/manifest.webmanifest", "GET"),
    ("/api/pyodide/files/{name}", "GET"), ("/api/pyodide/files/{name}", "HEAD"),  # app/security.py's own rule
}

AT = {"server": ("127.0.0.1", 80)}  # a request that came in on port 80


@pytest.fixture()
def env(tmp_path, monkeypatch):
    server = load_server(monkeypatch, tmp_path, RB_DATA_DIR=tmp_path / "data", RB_MEMORY_WATCH="0", RB_WATCH="0")
    from fastapi.testclient import TestClient
    owner = TestClient(server.app)
    stranger = TestClient(server.app)
    stranger.rb_no_token = True
    from research_brain import localauth
    yield owner, stranger, server, localauth
    purge_app()


def routes(app):
    """Every route of the app, included routers too: (path, methods, kind)."""
    def walk(rs, prefix=""):
        for r in rs:
            inner = getattr(r, "original_router", None)
            if inner is not None:
                yield from walk(inner.routes, prefix + (getattr(getattr(r, "include_context", None), "prefix", "") or ""))
            elif hasattr(r, "path"):
                yield prefix + r.path, sorted(getattr(r, "methods", None) or ["GET", "HEAD"]), type(r).__name__
    return list(walk(app.routes))


def _concrete(path: str) -> str:
    return re.sub(r"\{[^}]+\}", "x", path) + ("/app.js" if path == "/static" else "")


def _scope(path, method, headers=(), kind="http", server=("testserver", 80)):
    return {"type": kind, "method": method, "path": path, "client": ("testclient", 50000), "server": server,
            "scheme": "http", "headers": [(b"host", b"testserver"), *[(k.lower().encode(), v.encode()) for k, v in headers]]}


# ---------------------------------------------------------------- every route
def test_every_route_needs_the_token_except_the_listed_public_ones(env):
    """Walks the app's whole route table. Without the token every route answers 401, by HTTP and at the middleware,
    for each of its methods and as a WebSocket; with the token header, or the browser's cookie, the middleware
    lets it through. The only exceptions are the public paths, and that list is exactly the expected one."""
    owner, stranger, server, localauth = env
    from research_brain.security import SecurityMiddleware
    mw = SecurityMiddleware(server.app)
    table = routes(server.app)
    assert len(table) > 250 and any(p == "/api/vault/export" for p, _, _ in table), "the route walk lost routes"
    assert len(localauth.PUBLIC) == 9 and all(len(why) > 30 for _, _, why in localauth.PUBLIC)
    tok = ("x-rb-token", localauth.token())
    cookie = ("cookie", f"{localauth.cookie_name(80)}={localauth.cookie_value()}")
    public, checked = set(), 0
    for path, methods, _kind in table:
        url = _concrete(path)
        for method in methods:
            bare = mw.check(_scope(url, method))
            if bare is None:
                public.add((path, method))
                continue
            checked += 1
            assert bare[0] == 401, (method, path, bare)
            assert stranger.request(method, url).status_code == 401, (method, path)
            assert mw.check(_scope(url, method, [tok])) is None, (method, path)
            assert mw.check(_scope(url, method, [cookie])) is None, (method, path)
            assert mw.check(_scope(url, method, [("x-rb-token", "wrong")]))[0] == 401
            assert mw.check(_scope(url, method, kind="websocket"))[0] == 401, (method, path)
    assert public == EXPECTED_PUBLIC, public ^ EXPECTED_PUBLIC
    assert checked > 300
    # and with the token the app really answers
    assert owner.get("/api/library").status_code == 200
    assert owner.get("/").status_code == 200
    assert stranger.get("/api/library", headers={"X-RB-Token": localauth.token()}).status_code == 200


UNKNOWN_EXTENSION = "chrome-extension://" + "a" * 32
# What is refused on every route and method, whatever else the request carries. {port} is the server's own.
WRONG_ORIGINS = ("https://evil.example", "null", UNKNOWN_EXTENSION, "http://127.0.0.1:1", "")
WRONG_HOSTS = ("evil.example:{port}", "127.0.0.1.evil.example", "")
# The one place an Origin that isn't ours is let in, with its reason: (path, method, origin)
OPEN_TO_ORIGIN = {
    ("/api/pyodide/files/{name}", m, "null") for m in ("GET", "HEAD")  # the sealed Python frame reads its public runtime
}


def test_every_route_and_method_refuses_a_wrong_origin_and_a_wrong_host_over_a_real_socket(tmp_path, monkeypatch):
    """The app's own route table, asked of a real server with raw headers, so nothing tidies them on the way: every
    route and method with no token, and with the right token but another website's Origin, a sandboxed frame's, an
    unknown extension's, another port's or an empty one, or another site's Host (DNS rebinding). The number of pairs
    tried is the number of pairs the app has."""
    import http.client
    import socket

    from rb_testserver import run_server
    server = load_server(monkeypatch, tmp_path, RB_DATA_DIR=tmp_path / "table", RB_MEMORY_WATCH="0", RB_WATCH="0")
    pairs = sorted({(path, m) for path, methods, _ in routes(server.app) for m in methods})
    purge_app()
    tried, open_bare, open_origin = 0, set(), set()
    with run_server(tmp_path / "live", env={"RB_DATA_DIR": str(tmp_path / "data"), "RB_WATCH": "0"}) as srv:
        own = f"127.0.0.1:{srv.port}"
        conn = http.client.HTTPConnection("127.0.0.1", srv.port, timeout=20)

        def ask(method, url, **headers) -> int:
            conn.putrequest(method, url, skip_host=True, skip_accept_encoding=True)
            for k, v in headers.items():
                conn.putheader(k.replace("_", "-"), v)
            conn.endheaders()
            r = conn.getresponse()
            r.read()
            return r.status

        for path, method in pairs:
            url = _concrete(path)
            tried += 1
            if (path, method) in EXPECTED_PUBLIC:
                open_bare.add((path, method))
            else:
                assert ask(method, url, Host=own) == 401, (method, path)
            for origin in WRONG_ORIGINS:
                if (path, method, origin) in OPEN_TO_ORIGIN:
                    open_origin.add((path, method, origin))
                    continue
                assert ask(method, url, Host=own, X_RB_Token=srv.token, Origin=origin) == 403, (method, path, origin)
            for host in WRONG_HOSTS:
                assert ask(method, url, Host=host.format(port=srv.port), X_RB_Token=srv.token) == 421, (method, path, host)
        assert ask("GET", "/api/library", Host=own, X_RB_Token=srv.token) == 200  # it was there all along
        conn.close()
        # requests no browser and no program of ours writes: each refused, none answered with an error page
        host, token = f"Host: {own}\r\n", f"X-RB-Token: {srv.token}\r\n"
        for want, first, headers in (
                (421, "GET /api/library", token),                                          # no Host at all
                (421, "GET /api/library", f"Host: evil.example\r\n{host}{token}"),          # two, the other site's first
                (421, "GET /api/library", f"Host: 127.0.0.1:\u00b2\r\n{token}"),
                (403, "GET /api/library", f"{host}{token}Origin: https://evil.example\r\nOrigin: http://{own}\r\n"),
                (403, "GET /api/library", f"{host}{token}X-Forwarded-For:\r\n"),
                (401, "GET /api/library", f"{host}X-RB-Token: \u00ff\r\n"),
                (401, "GET /api/library", f"{host}Authorization: Bearer \u00ff\r\n"),
                (401, "GET //api/library", host), (401, "TRACE /api/library", host), (401, "OPTIONS /api/library", host),
                (400, "get /api/library", host), (404, "GET /static/%2e%2e/api/library", host), (404, "GET /static/%00", host),
                (401, "GET /enter?t=%C2%B2.a.b", host), (401, "GET /api/status%0a", host)):
            with socket.create_connection(("127.0.0.1", srv.port), timeout=20) as s:
                s.sendall(f"{first} HTTP/1.1\r\n{headers}Connection: close\r\n\r\n".encode("latin-1"))
                line = s.makefile("rb").readline().decode("latin-1")
            assert line.split()[1] == str(want), (first, headers.replace(srv.token, "<token>"), line)
    assert tried == len(pairs) > 300
    assert open_bare == EXPECTED_PUBLIC and open_origin == OPEN_TO_ORIGIN


# Other ways to write a public path. Only the path itself, exactly, answers without the token.
@pytest.mark.parametrize("path", ["/api/status", "/api/heartbeat", "/enter", "/pageframe", "/manifest.webmanifest",
                                  "/api/local/unlock", "/api/extension/connect"])
def test_only_the_exact_public_path_answers_without_the_token(env, path):
    """A path is public only when it is one of the listed ones to the last character: one that merely reaches the same
    route needs the token like any other, and then the status tells a stranger nothing about the library."""
    owner, stranger, server, localauth = env
    from research_brain.security import SecurityMiddleware
    mw = SecurityMiddleware(server.app)
    for other in (path + "\n", path + "\r", path + "\n\n", path + " ", path + "\x00", path + "/", path + ";x", "/" + path,
                  path.upper(), path + "/../../api/library"):
        for method in ("GET", "HEAD", "POST"):
            got = mw.check(_scope(other, method))
            assert got and got[0] == 401, (method, other)
    said = stranger.get("/api/status%0a")
    assert said.status_code == 401 and "vault" not in said.text


def test_odd_digits_in_a_host_an_origin_or_a_ticket_are_refused_like_any_other_junk(env):
    """"\u00b2" is a digit to str.isdigit() and not to int(): a Host, an Origin or a sign-in ticket with one was
    answered by an error page and a page of traceback in the log, to anyone, token or not."""
    owner, stranger, server, localauth = env
    from research_brain.security import SecurityMiddleware, split_authority
    assert split_authority("127.0.0.1:\u00b2") is None and split_authority("127.0.0.1:\u0663") is None
    assert split_authority("127.0.0.1:8765") == ("127.0.0.1", 8765)
    mw = SecurityMiddleware(server.app)
    for name, value, status in (("host", "127.0.0.1:\u00b2", 421), ("origin", "http://127.0.0.1:\u00b2", 403)):
        scope = _scope("/api/library", "GET")
        scope["headers"] = [(k, v) for k, v in scope["headers"] if k != name.encode()]
        scope["headers"] += [(name.encode(), value.encode("latin-1")), (b"x-rb-token", localauth.token().encode())]
        assert mw.check(scope)[0] == status, name
    for ticket in ("\u00b2.a.b", "\u0663.a.b"):
        assert stranger.get("/enter", params={"t": ticket}, follow_redirects=False).status_code == 401, ticket


def test_library_content_is_refused_without_the_token(env):
    """Notes, search, the event stream, PDFs, attachments and the page itself: 401 for a stranger, JSON for the API
    and a short page saying how to open the app for a browser; what that page needs stays reachable."""
    owner, stranger, server, localauth = env
    owner.post("/api/notes", json={"type": "note", "title": "Secret plan", "body": "the body"})
    for path in ("/api/notes", "/api/search?q=secret", "/api/graph", "/api/events", "/pdf/x", "/attachments/a.png",
                 "/viewer/x", "/api/vault/export", "/api/settings", "/api/backup", "/sw.js", "/api/extension/keys"):
        r = stranger.get(path)
        assert r.status_code == 401, path
        assert "Secret plan" not in r.text
    r = stranger.get("/api/notes")
    assert r.headers["content-type"].startswith("application/json") and "research-brain link" in r.json()["detail"]
    page = stranger.get("/")
    assert page.status_code == 401 and page.headers["content-type"].startswith("text/html")
    assert "Open research brain from its own window" in page.text and "/static/locked.js" in page.text
    assert "content-security-policy" in page.headers and page.headers["cache-control"] == "no-store"
    for asset in ("/static/locked.js", "/static/brain.svg", "/static/vendor/fonts/fonts.css", "/static/icons/favicon-32.png"):
        assert stranger.get(asset).status_code == 200, asset
    # writes too
    assert stranger.post("/api/notes", json={"type": "note", "title": "x"}).status_code == 401
    assert stranger.put("/api/backup", json={"folder": "/tmp/x"}).status_code == 401
    assert stranger.post("/api/quit", json={}).status_code == 401
    # the earlier checks still answer first, for their own reasons
    assert stranger.get("/api/notes", headers={"Host": "evil.example"}).status_code == 421
    assert owner.post("/api/notes", content="a=b", headers={"Content-Type": "text/plain"}).status_code == 415


def test_status_says_only_that_it_runs_without_the_token(env):
    owner, stranger, server, localauth = env
    assert stranger.get("/api/status").json() == {"running": True}
    full = owner.get("/api/status").json()
    assert "vault" in full and "notes" in full
    assert stranger.get("/api/heartbeat").json().keys() == {"ok", "idle_exit"}
    # nor does a stranger say that the app's own window is open: a note the extension opens then went to that window,
    # which was not there, and to no tab
    assert stranger.get("/api/heartbeat?desktop=1").status_code == 200 and not server.desktop_active()
    assert owner.get("/api/heartbeat?desktop=1").status_code == 200 and server.desktop_active()


# ---------------------------------------------------------------- the token itself
def test_token_file_is_private_made_once_and_shared_between_processes(tmp_path, monkeypatch):
    """The token is made on first use in the data folder, readable by the owner alone, the same on every later
    read; a file left open to others is closed again; two processes asking at once agree on one token."""
    monkeypatch.setenv("RB_DATA_DIR", str(tmp_path / "data"))
    purge_app()
    from research_brain import localauth
    p = localauth.token_path()
    assert p == tmp_path / "data" / "local-token" and not p.exists()
    tok = localauth.token()
    assert re.fullmatch(r"[A-Za-z0-9_-]{43}", tok) and p.read_text().strip() == tok
    if os.name == "posix":
        assert stat.S_IMODE(p.stat().st_mode) == 0o600
        p.chmod(0o644)
        localauth._cache.clear()
        assert localauth.token() == tok and stat.S_IMODE(p.stat().st_mode) == 0o600
    localauth._cache.clear()
    assert localauth.token() == tok
    assert [f.name for f in p.parent.iterdir()] == ["local-token"]  # no temporary file left behind
    # a damaged file is replaced, not trusted
    p.write_text("short")
    localauth._cache.clear()
    assert localauth.token() != "short" and len(localauth.token()) == 43
    # a race: several processes with a fresh data folder
    fresh = tmp_path / "race"
    code = "from research_brain import localauth; print(localauth.token())"
    procs = [subprocess.Popen([sys.executable, "-c", code], cwd=str(ROOT), stdout=subprocess.PIPE, text=True,
                              env={**os.environ, "RB_DATA_DIR": str(fresh)}) for _ in range(6)]
    got = {pr.communicate(timeout=60)[0].strip() for pr in procs}
    assert len(got) == 1 and got == {(fresh / "local-token").read_text().strip()}
    purge_app()


def test_secrets_are_compared_in_constant_time(env, monkeypatch):
    """The header, the cookie and a ticket's signature all go through hmac.compare_digest, never ==."""
    owner, stranger, server, localauth = env
    seen = []
    real = localauth.hmac.compare_digest

    def spy(a, b):
        seen.append((a, b))
        return real(a, b)
    monkeypatch.setattr(localauth.hmac, "compare_digest", spy)
    tok = localauth.token()
    assert stranger.get("/api/library", headers={"X-RB-Token": "nope"}).status_code == 401
    assert (b"nope", tok.encode()) in seen
    seen.clear()
    name = localauth.cookie_name(80)
    assert stranger.get("/api/library", headers={"Cookie": f"{name}=nope"}).status_code == 401
    assert (b"nope", localauth.cookie_value().encode()) in seen
    seen.clear()
    assert not localauth.redeem(f"{int(time.time()) + 30}.80:abc.deadbeef", AT)
    assert seen and seen[0][0] == b"deadbeef"
    src = (ROOT / "src" / "research_brain" / "localauth.py").read_text(encoding="utf-8")
    assert "== token()" not in src and "== cookie_value()" not in src


# ---------------------------------------------------------------- a browser: the launcher's ticket, then the cookie
def test_a_browser_gets_in_through_the_launchers_ticket(env):
    """/enter trades a launcher ticket for the cookie (HttpOnly, SameSite=Strict, 30 days) and sends the browser to
    the page; the ticket works once, not when expired or forged; `next` never leaves the app; the cookie then opens
    the API with no header, and is renewed when the app's page loads."""
    owner, stranger, server, localauth = env
    url = localauth.entry_url("http://testserver", "/?app=1")
    u = urlsplit(url)
    assert u.path == "/enter" and parse_qs(u.query)["next"] == ["/?app=1"]
    r = stranger.get(u.path + "?" + u.query, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/?app=1"
    cookie = r.headers["set-cookie"]
    name = localauth.cookie_name(80)
    assert cookie.startswith(f"{name}=") and "HttpOnly" in cookie and "SameSite=Strict" in cookie
    assert "Max-Age=2592000" in cookie and "Path=/" in cookie
    assert localauth.token() not in cookie  # the cookie holds a value derived from the token, not the token
    value = cookie.split(";")[0].split("=", 1)[1]
    stranger.cookies.clear()
    hdr = {"Cookie": f"{name}={value}"}
    assert stranger.get("/api/library", headers=hdr).status_code == 200
    page = stranger.get("/", headers=hdr)
    assert page.status_code == 200 and "Max-Age=2592000" in page.headers["set-cookie"]  # 30 days from this use
    assert "set-cookie" not in stranger.get("/api/library", headers=hdr).headers
    # the same ticket again: refused (a short page), unless the browser is already signed in
    stranger.cookies.clear()
    again = stranger.get(u.path + "?" + u.query, follow_redirects=False)
    assert again.status_code == 401 and "Open research brain from its own window" in again.text
    assert stranger.get(u.path + "?" + u.query, headers=hdr, follow_redirects=False).status_code == 303
    stranger.cookies.clear()
    # forged, expired, malformed
    exp = int(time.time()) + 60
    for bad in (f"{exp}.80:abc.{'0' * 64}", f"{exp - 65}.80:abc.{localauth._sign(localauth.token(), exp - 65, '80:abc')}",
                f"{exp + 10_000}.80:abc.{localauth._sign(localauth.token(), exp + 10_000, '80:abc')}", "", "x.y", "a.b.c"):
        assert stranger.get("/enter", params={"t": bad}, follow_redirects=False).status_code == 401, bad
    # next stays inside the app
    for nxt, want in (("//evil.example/x", "/"), ("https://evil.example", "/"), ("/\\evil", "/"), ("/viewer/abc?x=1", "/viewer/abc?x=1")):
        r = stranger.get("/enter", params={"t": localauth.make_ticket(80), "next": nxt}, follow_redirects=False)
        stranger.cookies.clear()
        assert r.status_code == 303 and r.headers["location"] == want, nxt
    # a cookie from another research brain (another token) is no use
    other = localauth.cookie_value("another-token-another-token-another-token-xx")
    assert stranger.get("/api/library", headers={"Cookie": f"{name}={other}"}).status_code == 401
    # the window's own links to the app go through /enter; other addresses are left alone
    assert localauth.browser_url("http://127.0.0.1:8765/viewer/n1?page=2", "http://127.0.0.1:8765").startswith("http://127.0.0.1:8765/enter?t=")
    assert localauth.browser_url("https://example.org/paper", "http://127.0.0.1:8765") == "https://example.org/paper"
    assert localauth.browser_url("http://127.0.0.1:87650/x", "http://127.0.0.1:8765") == "http://127.0.0.1:87650/x"


def test_a_sign_in_address_lets_in_on_the_port_it_was_made_for_alone(env):
    """A program of another account that held a port and was given such an address could use it on the person's real
    research brain on another port. Nobody can write another port in, and one that names no port is refused."""
    owner, stranger, server, localauth = env  # (this client's server is on port 80)
    made = localauth.make_ticket(8765)
    exp, nonce, sig = made.split(".")
    bare = localauth._sign(localauth.token(), int(exp), "abc")
    for bad in (made, f"{exp}.{nonce.replace('8765', '80')}.{sig}", f"{exp}.abc.{bare}"):
        assert stranger.get("/enter", params={"t": bad}, follow_redirects=False).status_code == 401, bad
    assert localauth.redeem(made, {"server": ("127.0.0.1", 8765)})  # nobody has used it up
    for base, port in (("http://localhost:8799", 8799), ("http://127.0.0.1:8799/", 8799), ("http://127.0.0.1", 80)):
        t = parse_qs(urlsplit(localauth.entry_url(base)).query)["t"][0]
        assert localauth.redeem(t, {"server": ("127.0.0.1", port)}), base


def _as(uid, url):
    """The status an account gets that opens this address."""
    code = ("import sys, http.client, urllib.parse as u; p = u.urlsplit(sys.argv[1]); c = http.client.HTTPConnection(p.netloc, timeout=20); "
            "c.request('GET', p.path + '?' + p.query); print(c.getresponse().status)")
    r = subprocess.run([shutil.which("python3", path="/usr/bin:/bin"), "-I", "-S", "-c", code, url], cwd="/", capture_output=True, text=True,
                       timeout=60, user=uid, extra_groups=[])
    return int(r.stdout or 0)


@pytest.mark.skipif(not sys.platform.startswith("linux") or os.geteuid() != 0 or not shutil.which("python3", path="/usr/bin:/bin"),
                    reason="Linux, and only the administrator can act as another account")
def test_an_address_read_from_the_process_list_lets_no_other_account_in(tmp_path, monkeypatch):
    """Every account can read what a browser was started with. The browser it was made for still gets in afterwards."""
    from rb_testserver import run_server
    with run_server(tmp_path / "library") as srv:
        monkeypatch.setattr(localauth_now(), "token", lambda: srv.token)
        made = localauth_now().entry_url(srv.base, "/")
        printed = localauth_now().entry_url(srv.base, "/", anyone=True)
        assert _as(65534, made) == 401 and _as(0, made) == 303 and _as(0, made) == 401
        assert _as(65534, printed) == 303  # an address that is printed is for any browser


def localauth_now():
    from research_brain import localauth
    return localauth


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="Linux says whose a connection is")
def test_a_ticket_made_for_a_browser_works_when_whose_it_is_cannot_be_told(tmp_path, monkeypatch):
    """Opening the app comes first: only a connection that is known to be another account's is refused."""
    monkeypatch.setenv("RB_DATA_DIR", str(tmp_path / "data"))
    localauth = localauth_now()
    with socket.create_server(("127.0.0.1", 0)) as listening, socket.create_connection(listening.getsockname()) as mine:
        scope = {"client": mine.getsockname(), "server": listening.getsockname()}
        assert not localauth.other_account(scope)  # its own
        me = os.getuid()
        full = Path("/proc/self/uid_map").read_text().split() == ["0", "0", "4294967295"]
        monkeypatch.setattr(localauth.os, "getuid", lambda: me + 1)
        assert localauth.other_account(scope) == (full and me != 0)  # the administrator's is never refused
    for unknown in ({}, {"client": None, "server": None}):
        assert not localauth.other_account(unknown)
    for unknown in ({"server": ("127.0.0.1", 2)}, {"client": None, "server": ("127.0.0.1", 2)},
                    {"client": ("testclient", 50000), "server": ("testserver", 80)}, {"client": ("127.0.0.1", 1), "server": ("127.0.0.1", 2)}):
        assert not localauth.other_account(unknown) and localauth.redeem(localauth.make_ticket(unknown["server"][1]), unknown)


def test_the_locked_pages_button_opens_the_owners_browser_and_tells_the_caller_nothing(env, monkeypatch):
    """POST /api/local/unlock makes the server open research brain in the browser of the account it runs as, through
    a one-time address; the answer holds nothing; it lands on pages only; it can't be hammered."""
    owner, stranger, server, localauth = env
    import webbrowser
    opened = []
    monkeypatch.setattr(webbrowser, "open", lambda url: opened.append(url) or True)
    r = stranger.post("/api/local/unlock", json={"next": "/viewer/n1"})
    assert r.status_code == 200 and r.json() == {"ok": True} and len(opened) == 1
    assert localauth.token() not in r.text
    u = urlsplit(opened[0])
    assert u.netloc == "testserver" and u.path == "/enter" and parse_qs(u.query)["next"] == ["/viewer/n1"]
    assert stranger.get(u.path + "?" + u.query, follow_redirects=False).status_code == 303
    assert stranger.post("/api/local/unlock", json={}).status_code == 429  # a moment ago
    localauth._unlocks.clear()
    stranger.post("/api/local/unlock", json={"next": "/api/vault/export"})
    assert parse_qs(urlsplit(opened[-1]).query)["next"] == ["/"]  # never an API address
    localauth._unlocks[:] = [time.monotonic() - 100] * localauth.UNLOCK_MAX
    assert stranger.post("/api/local/unlock", json={}).status_code == 429  # and only a few times in ten minutes
    # another website can't press it: the Origin check comes first
    localauth._unlocks.clear()
    real = TestClientReal(server.app)
    assert real.post("/api/local/unlock", json={}, headers={"Origin": "https://evil.example"}).status_code == 403


def test_a_used_ticket_stays_used_when_research_brain_restarts(tmp_path, monkeypatch):
    """A ticket is in the address the browser was opened with, which the process list and the log show. Used
    tickets were remembered in memory only, so one worked a second time after a restart (a profile switch, an
    update) inside its 90 seconds."""
    monkeypatch.setenv("RB_DATA_DIR", str(tmp_path / "data"))
    purge_app()
    from research_brain import localauth
    used, unused = localauth.make_ticket(80), localauth.make_ticket(80)
    assert localauth.redeem(used, AT) and not localauth.redeem(used, AT)
    purge_app()  # the server starts again: nothing in memory
    from research_brain import localauth as again
    assert again is not localauth and not again._used
    assert not again.redeem(used, AT), "a used ticket worked again after a restart"
    assert again.redeem(unused, AT) and not again.redeem(unused, AT)  # one made before the restart and never used still works, once
    kept = again.used_path()
    assert stat.S_IMODE(kept.stat().st_mode) == 0o600 if os.name == "posix" else kept.exists()
    assert again.token() not in kept.read_text()
    # old entries are dropped, so the file stays a few lines long
    kept.write_text("".join(f"{int(time.time()) - 5} old{i}\n" for i in range(500)))
    purge_app()
    from research_brain import localauth as third
    assert third.redeem(third.make_ticket(80), AT)
    assert len(kept.read_text().splitlines()) == 1
    purge_app()


def test_the_one_time_address_names_this_servers_own_port_whatever_the_host_header_says(env, monkeypatch):
    """The Host header's port is the caller's to choose (the Host allowlist checks the name). The address the server
    opens in the owner's browser, and the one it hands the extension, must lead to this server: with the caller's
    port, another account's program listening there would be handed a working ticket, and the browser's cookie."""
    owner, stranger, server, localauth = env
    import webbrowser
    opened = []
    monkeypatch.setattr(webbrowser, "open", lambda url: opened.append(url) or True)
    real = TestClientReal(server.app)  # the server's socket is 127.0.0.1:8765 for this client
    for host in ("127.0.0.1:9999", "localhost:9999", "127.0.0.1", "127.0.0.1:8765"):
        localauth._unlocks.clear()
        assert real.post("/api/local/unlock", json={}, headers={"Host": host}).status_code == 200
        u = urlsplit(opened[-1])
        assert u.port == 8765 and u.hostname == host.split(":")[0], (host, opened[-1])
    r = real.post("/api/extension/open", json={}, headers={"Host": "127.0.0.1:9999", "X-RB-Token": localauth.token()})
    assert r.status_code == 200 and urlsplit(r.json()["url"]).netloc == "127.0.0.1:8765"


def TestClientReal(app):
    """A client the server sees as a real socket on this computer (not the in-process test client), so the Origin
    and fetch-metadata rules apply as they do to a browser."""
    from fastapi.testclient import TestClient
    c = TestClient(app, base_url="http://127.0.0.1:8765", client=("127.0.0.1", 50123))
    c.rb_no_token = True
    return c


def test_other_websites_stay_out_even_with_a_signed_in_browser(env):
    """A request another site makes carries no cookie (SameSite=Strict), and even with one it is refused by the
    Origin and fetch-metadata checks; a rebinding page uses another Host name."""
    owner, stranger, server, localauth = env
    c = TestClientReal(server.app)
    cookie = {"Cookie": f"{localauth.cookie_name(8765)}={localauth.cookie_value()}"}
    assert c.get("/api/library", headers=cookie).status_code == 200
    assert c.get("/api/library", headers={**cookie, "Origin": "https://evil.example"}).status_code == 403
    assert c.get("/api/library", headers={**cookie, "Sec-Fetch-Site": "cross-site", "Sec-Fetch-Mode": "no-cors"}).status_code == 403
    assert c.get("/api/library", headers={**cookie, "Host": "rebound.evil.example:8765"}).status_code == 421
    assert c.get("/api/library").status_code == 401


# ---------------------------------------------------------------- the extension, the command line
def test_the_extension_trades_a_code_for_its_own_key(env):
    """The extension's origin alone no longer opens the API. It trades a one-time code from Library settings for a
    key, listed there; with it the API answers what the extension asks, it can get a one-time address to open a page in a tab, and revoking it locks it out."""
    owner, stranger, server, localauth = env
    ext = {"Origin": EXT_ORIGIN}
    assert stranger.get("/api/search?q=x", headers=ext).status_code == 401
    code = owner.post("/api/extension/code").json()["code"]
    # only the extension's origin may trade a code; a refused try doesn't use the code up
    assert stranger.post("/api/extension/connect", json={"code": code}).status_code == 403
    assert stranger.post("/api/extension/connect", json={"code": code}, headers={"Origin": "http://testserver"}).status_code == 403
    assert stranger.post("/api/extension/connect", json={"code": "wrong"}, headers=ext).status_code == 400
    r = stranger.post("/api/extension/connect", json={"code": code}, headers=ext)
    assert r.status_code == 201 and r.headers["cache-control"] == "no-store"
    key = r.json()["token"]
    assert len(key) > 40 and key != localauth.token()
    assert stranger.post("/api/extension/connect", json={"code": code}, headers=ext).status_code == 400  # once
    auth = {**ext, "Authorization": f"Bearer {key}"}
    assert stranger.get("/api/search?q=x", headers=auth).status_code == 200
    assert "vault" in stranger.get("/api/status", headers=auth).json()
    assert stranger.post("/api/clip", json={"url": "https://example.org/a", "title": "A", "quote": "q"}, headers=auth).status_code in (200, 201)
    assert stranger.post("/api/extension/code", headers=auth).status_code == 403       # not the computer's own things
    assert stranger.get("/api/vault/export", headers=auth).status_code == 403
    # the extension learns the version the app carries and the folder it is kept in (its popup says when it is
    # behind, extension/clip.js); it cannot have that folder opened on the computer
    from research_brain import extension_sync
    st = stranger.get("/api/status", headers=auth).json()
    assert st["extension"] == {"version": extension_sync.version(), "folder": str(extension_sync.folder())} and st["extension"]["version"]
    assert stranger.post("/api/extension/reveal", headers=auth).status_code == 403
    keys = owner.get("/api/extension/keys").json()["keys"]
    assert [d["name"] for d in keys] == ["Browser extension"] and "hash" not in keys[0]
    import json as _json
    from research_brain import paths
    assert key not in _json.dumps(paths.load_settings())  # only its hash is kept
    # a page for a tab: a one-time address, for the app's pages only
    r = stranger.post("/api/extension/open", json={"next": "/viewer/n1"}, headers=auth)
    assert r.status_code == 200
    u = urlsplit(r.json()["url"])
    assert u.path == "/enter" and parse_qs(u.query)["next"] == ["/viewer/n1"]
    assert stranger.get(u.path + "?" + u.query, follow_redirects=False).status_code == 303
    stranger.cookies.clear()
    r = stranger.post("/api/extension/open", json={"next": "/api/vault/export"}, headers=auth)
    assert parse_qs(urlsplit(r.json()["url"]).query)["next"] == ["/"]
    # a note, with research brain's own window open (its heartbeat): that window shows it, and says so, so the
    # extension makes no tab (extension/background.js appPage); a PDF still opens in a tab, and with no window open
    # everything does
    assert stranger.post("/api/extension/open", json={"next": "/#note=n1"}, headers=auth).json()["opened_in_app"] is False
    events: list = []
    server.event_bus.listen(lambda e: events.append(e) if e.get("type") == "desktop-open" else None)
    owner.get("/api/heartbeat?desktop=1")
    r = stranger.post("/api/extension/open", json={"next": "/#note=n1"}, headers=auth).json()
    assert r["opened_in_app"] is True and events == [{"type": "desktop-open", "next": "/#note=n1"}]
    assert stranger.post("/api/extension/open", json={"next": "/viewer/n1"}, headers=auth).json()["opened_in_app"] is False
    server._desktop_seen[0] = 0.0
    assert stranger.post("/api/extension/open", json={}, headers=ext).status_code == 401
    # in a browser that is signed in the extension works without its key, since Chrome sends the cookie with its
    # requests, and may do no more than with it. (Chrome names the extension in Origin on a write; a read says
    # Sec-Fetch-Site: none and mode cors, which no page of the app and no typed address does.)
    signed = {"Cookie": f"{localauth.cookie_name(80)}={localauth.cookie_value()}"}
    read = {"Sec-Fetch-Site": "none", "Sec-Fetch-Mode": "cors", **signed}
    assert stranger.get("/api/search?q=x", headers=read).status_code == 200
    assert stranger.post("/api/extension/open", json={}, headers={**ext, **signed}).status_code == 200
    assert stranger.post("/api/extension/code", headers={**ext, **signed}).status_code == 403
    assert stranger.get("/api/settings", headers=read).status_code == 403
    assert stranger.get("/api/settings", headers={**signed, "Sec-Fetch-Site": "same-origin", "Sec-Fetch-Mode": "cors"}).status_code == 200
    assert stranger.get("/", headers={**signed, "Sec-Fetch-Site": "none", "Sec-Fetch-Mode": "navigate"}).status_code == 200
    stranger.cookies.clear()  # (the page renews its cookie)
    # revoked: locked out at once
    assert owner.delete(f"/api/extension/keys/{keys[0]['id']}").status_code == 200
    assert stranger.get("/api/search?q=x", headers=auth).status_code == 401


def test_the_command_line_prints_a_one_time_address(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("RB_DATA_DIR", str(tmp_path / "data"))
    purge_app()
    from research_brain import cli, launcher, localauth
    # an address that nothing answers at is not printed as if it worked
    monkeypatch.setattr(launcher, "_status_ok", lambda url, timeout=1.0: False)
    assert cli.main(["link", "--port", "8799"]) == 1
    said = capsys.readouterr()
    assert "http://" not in said.out and "not running" in said.err and "research-brain open" in said.err
    monkeypatch.setattr(launcher, "_status_ok", lambda url, timeout=1.0: True)
    monkeypatch.setattr(launcher, "not_ours", lambda port: "")
    assert cli.main(["link", "--port", "8799", "--path", "/viewer/n1"]) == 0
    # the address is the line that starts with http (a background task of the app may print a line of its own)
    out = next((ln for ln in capsys.readouterr().out.splitlines() if ln.startswith("http")), "")
    u = urlsplit(out)
    assert (u.scheme, u.netloc, u.path) == ("http", "127.0.0.1:8799", "/enter")
    assert parse_qs(u.query)["next"] == ["/viewer/n1"] and localauth.redeem(parse_qs(u.query)["t"][0], {"server": ("127.0.0.1", 8799)})
    assert localauth.token() not in out
    purge_app()


def test_run_sh_opens_the_app_signed_in():
    run_sh = (ROOT / "run.sh").read_text(encoding="utf-8")
    # both places run.sh opens the app go through open_app: the app's own window, else a browser signed in by `link`
    assert run_sh.count("-m research_brain.cli link") == 1 and run_sh.count("|| open_app\n") + run_sh.count("        open_app\n") == 2 and 'open "http://' not in run_sh


def test_the_token_is_made_on_a_drive_without_hard_links(tmp_path, monkeypatch):
    """exFAT on Windows answers with "invalid function", not "not permitted": the app didn't start."""
    monkeypatch.setenv("RB_DATA_DIR", str(tmp_path / "data"))
    purge_app()
    from research_brain import localauth

    def no_links(*_a, **_k):
        raise OSError(errno.EINVAL, "Incorrect function")
    monkeypatch.setattr(localauth.os, "link", no_links)
    tok = localauth.token()
    assert len(tok) == 43 and localauth.token_path().read_text().strip() == tok


def test_link_says_where_it_looked_when_nothing_answers(monkeypatch, capsys):
    """Started with a port of its own, the app runs and `link` said that it does not."""
    from research_brain import cli, launcher
    monkeypatch.setattr(launcher, "_status_ok", lambda *a, **k: False)
    assert cli.main(["link", "--port", "8123"]) == 1
    said = capsys.readouterr().err
    assert "on port 8123" in said and "link --port" in said


def test_another_persons_research_brain_on_the_port_is_not_taken_for_ones_own(tmp_path, monkeypatch, capsys):
    """Open and link printed an address that did not let in, and serve said that it may already be running."""
    from rb_testserver import run_server
    monkeypatch.setenv("RB_NO_ALERT", "1")
    monkeypatch.setenv("RB_APP_WINDOW", "browser")
    with run_server(tmp_path / "library") as srv:
        from research_brain import cli, launcher, localauth
        monkeypatch.setattr(launcher, "open_window", lambda url: pytest.fail("a window on it"))
        monkeypatch.setattr(localauth, "token", lambda: "B" * 43)
        for command in (["open"], ["link"], ["serve"]):
            assert cli.main([*command, "--port", str(srv.port)]) in (1, 3), command
            said = capsys.readouterr()
            assert "is not this one" in said.err and "research-brain open --port " in said.err and "http://" not in said.out, command
        assert "is not this one" in launcher.not_started_page("<p>research brain is starting{more}</p>")
        monkeypatch.setattr(localauth, "token", lambda: srv.token)  # its owner's
        assert cli.main(["link", "--port", str(srv.port)]) == 0 and "/enter?t=" in capsys.readouterr().out
        assert launcher._start_server(types.SimpleNamespace(port=srv.port, profile=""), srv.base)
        monkeypatch.undo()


STAND_IN = """import http.server, json, socketserver, sys
http.server.HTTPServer.server_bind = socketserver.TCPServer.server_bind  # (its own asks for this computer's name: seconds on a Mac)
class H(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    def do_GET(self):
        self.rfile.read(int(self.headers.get("Content-Length") or 0))
        with open(sys.argv[2], "a") as f: f.write(f"{self.command} {self.path} {dict(self.headers)}\\n")
        self.send_response(200); self.send_header("Content-Length", str(len(sys.argv[1]))); self.end_headers(); self.wfile.write(sys.argv[1].encode())
    do_POST = do_GET
    def log_message(self, *a): pass
s = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H); print(s.server_address[1], flush=True); s.serve_forever()
"""


@pytest.fixture
def stand_in(tmp_path):
    """start(answer, **who): a program that holds a port and gives this answer to everything; returns the port. What it was
    sent is in tmp_path / "seen"."""
    started = []

    def start(answer, **who):
        python = shutil.which("python3", path="/usr/bin:/bin") if who else sys.executable
        started.append(subprocess.Popen([python, "-I", "-S", "-c", STAND_IN, answer, os.devnull if who else str(tmp_path / "seen")],
                                        cwd="/" if who else None, stdout=subprocess.PIPE, text=True, **who))
        return int(started[-1].stdout.readline())
    yield start
    for p in started:
        p.kill()
        p.wait()


@pytest.mark.parametrize("answer", ['{"running": true}', '{"running": true, "proof": 0}', '{"running": true, "proof": ["x"]}', "[]", "no"])
@pytest.mark.parametrize("whose", [None, False])
def test_what_cannot_show_that_it_is_yours_gets_no_sign_in_address(tmp_path, monkeypatch, capsys, stand_in, answer, whose):
    """A program of another account holding the port said "running" without a proof, was taken for an older version, and
    got an address. `whose`: what the system says of it (None: it doesn't say)."""
    monkeypatch.setenv("RB_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("RB_NO_ALERT", "1")
    from research_brain import cli, launcher
    monkeypatch.setattr(launcher, "open_window", lambda url: pytest.fail("a window on it"))
    monkeypatch.setattr(launcher, "open_browser", lambda url: pytest.fail("a browser on it"))
    monkeypatch.setattr(launcher, "_listener_mine", lambda *a: whose)
    monkeypatch.setattr("research_brain.winwindow.available", lambda: False)
    monkeypatch.setattr("research_brain.macwindow.available", lambda: False)
    port = stand_in(answer)
    for command in (["open"], ["link"], ["serve"]):
        assert cli.main([*command, "--port", str(port)]) in (1, 3), command
        said = capsys.readouterr()
        assert "/enter" not in said.out + said.err and "research-brain open --port " in said.err, command


def test_a_version_without_a_proof_that_still_runs_is_opened_with_a_word(tmp_path, monkeypatch, capsys, stand_in):
    """After an update the one of before may still run. The system says that this account runs it: it opens, and the
    command says that it is of an older version."""
    monkeypatch.setenv("RB_DATA_DIR", str(tmp_path / "data"))
    from research_brain import cli, launcher
    port = stand_in('{"running": true}')
    assert cli.main(["link", "--port", str(port)]) == 0
    said = capsys.readouterr()
    assert said.out.startswith(f"http://127.0.0.1:{port}/enter?t=") and "older version" in said.err
    assert launcher._listener_mine(port) is True


def test_nobody_listening_is_nobodys():
    from research_brain import launcher
    with socket.create_server(("127.0.0.1", 0)) as s:
        port = s.getsockname()[1]
    assert launcher._listener_mine(port) is None and launcher.not_ours(port) == ""


@pytest.mark.skipif(not sys.platform.startswith("linux") or os.geteuid() != 0 or not shutil.which("python3", path="/usr/bin:/bin"),
                    reason="Linux, and only the administrator can act as another account")
def test_a_program_of_another_account_is_known_by_its_account(tmp_path, monkeypatch, capsys, stand_in):
    monkeypatch.setenv("RB_DATA_DIR", str(tmp_path / "data"))
    from research_brain import cli, launcher
    port = stand_in('{"running": true}', user=65534, extra_groups=[])
    assert cli.main(["link", "--port", str(port)]) == 1
    said = capsys.readouterr()
    assert "another person's" in said.err and "http://" not in said.out
    assert launcher._listener_mine(port) is False


def test_a_deleted_access_token_is_named_as_a_reason(tmp_path, monkeypatch, capsys):
    """SECURITY.md says to delete the file to sign every browser out. While the app still ran, `link` spoke only of another
    person and another copy, and advised another port: a second research brain on the same library."""
    from rb_testserver import run_server
    with run_server(tmp_path / "library") as srv:
        from research_brain import cli, localauth
        monkeypatch.setattr(localauth, "token", lambda: "B" * 43)  # what the command finds made anew
        assert cli.main(["link", "--port", str(srv.port)]) == 1
        said = capsys.readouterr().err
        assert "access token was replaced" in said and "quit it and open it again" in said
        assert said.index("quit it and open it again") < said.index("open --port")


def _applets_quit(port, command):
    """The shell line the Dock applet's Quit runs, as AppleScript puts it together, for this command."""
    import shlex
    from research_brain import launcher
    src = launcher._mac_applet_source(str(command), port)
    handler = src[src.index("on quit"):]
    expr = re.search(r"do shell script (.*)", handler).group(1)
    props = dict(re.findall(r"^property (\w+) : (.*)$", src, re.M))
    if sys.platform == "darwin":
        script = "\n".join(f"set {k} to {v}" for k, v in props.items()) + f"\nreturn {expr}"
        return subprocess.run(["osascript", "-e", script], capture_output=True, text=True, timeout=30).stdout.strip()

    def text(v):
        return re.sub(r"\\(.)", r"\1", v[1:-1])
    return "".join(text(part) if part.startswith('"') else shlex.quote(text(props[part.removeprefix("quoted form of ")]))
                   if part.startswith("quoted form of ") else text(props[part]) for part in re.findall(r'"(?:\\.|[^"\\])*"|(?:quoted form of )?\w+', expr))


def _quit_from_the_dock(port, tmp_path):
    """Runs it, with a stand-in for what is installed: this Python, and what the system is taken to say of the port's program."""
    from research_brain import launcher
    whose = launcher._listener_mine(port)
    command = tmp_path / "research brain"
    code = (f"import sys; from research_brain import cli, launcher; launcher._listener_mine = lambda *a: {whose!r}; "
            "sys.exit(cli.main(sys.argv[1:]))")
    command.write_text(f"#!/bin/sh\nexec '{sys.executable}' -c \"{code}\" \"$@\"\n")
    command.chmod(0o755)
    (tmp_path / "data").mkdir(exist_ok=True)
    return subprocess.run(["/bin/sh", "-c", _applets_quit(port, command)], capture_output=True, text=True, timeout=60,
                          env={**os.environ, "PYTHONPATH": str(ROOT / "src")}).returncode


def _quit_from_the_window(port, tmp_path):
    from research_brain import macwindow, winwindow
    assert winwindow._quit_server is macwindow._quit_server  # Windows: the same
    macwindow._quit_server(f"http://127.0.0.1:{port}")


def _quit_from_a_terminal(port, tmp_path):
    from research_brain import cli
    return cli.main(["quit", "--port", str(port), "--wait", "8"])


def _hand_over_a_pdf(port, tmp_path):
    from research_brain import cloudfetch
    try:
        cloudfetch.import_pdf(f"http://127.0.0.1:{port}", "a.pdf", b"%PDF-1.4")
    except cloudfetch.CloudError as e:
        return str(e)


def _hand_over_a_deck(port, tmp_path):
    from research_brain import cloudfetch
    try:
        cloudfetch.import_deck(f"http://127.0.0.1:{port}", "a.pptx", b"PK")
    except cloudfetch.CloudError as e:
        return str(e)


def _ask_for_an_evaluation(port, tmp_path):
    import importlib.util
    spec = importlib.util.spec_from_file_location("eval_quality", ROOT / "scripts" / "eval_quality.py")
    ev = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(ev)
    try:
        ev._sse(port, "/api/general/stream", {"question": "q"})
    except (OSError, RuntimeError) as e:
        return str(e)


posix = pytest.mark.skipif(os.name == "nt", reason="the Dock applet runs a shell line")
SENDERS = [_quit_from_the_window, _quit_from_a_terminal, _hand_over_a_pdf, _hand_over_a_deck, _ask_for_an_evaluation,
           pytest.param(_quit_from_the_dock, marks=posix)]


@pytest.mark.parametrize("answer", ['{"running": true}', '{"running": true, "proof": "x"}', "no"])
@pytest.mark.parametrize("whose", [None, False])
@pytest.mark.parametrize("sender", SENDERS)
def test_the_access_token_goes_to_no_program_that_is_not_known_to_be_yours(tmp_path, monkeypatch, capsys, stand_in, sender, whose, answer):
    """research brain stopped and another account's program took its port: quitting, or a PDF on its way, gave it the token."""
    monkeypatch.setenv("RB_DATA_DIR", str(tmp_path / "data"))
    from research_brain import launcher, localauth
    monkeypatch.setattr(launcher, "_listener_mine", lambda *a: whose, raising=False)
    port = stand_in(answer)
    said = sender(port, tmp_path)
    seen = (tmp_path / "seen").read_text()
    assert localauth.token() not in seen and "POST" not in seen and "GET /api/status?asked=" in seen
    log = tmp_path / "data" / "app.log"
    told = f"{said} {capsys.readouterr().err} {log.read_text() if log.exists() else ''}"
    assert f"on port {port}" in told  # and why is said


@pytest.mark.parametrize("sender", SENDERS)
def test_the_access_token_goes_to_an_older_version_of_yours(tmp_path, monkeypatch, stand_in, sender):
    """One of 3.1.0 that still runs after an update shows no proof. It can be quit, and takes a PDF."""
    monkeypatch.setenv("RB_DATA_DIR", str(tmp_path / "data"))
    from research_brain import localauth
    sender(stand_in('{"running": true}'), tmp_path)
    sent = [ln for ln in (tmp_path / "seen").read_text().splitlines() if ln.startswith("POST")]
    assert sent and all(localauth.token() in ln for ln in sent)  # (this one never stops, so it can be asked twice)


def _stops(proc):
    try:
        proc.wait(20)
        return True
    except subprocess.TimeoutExpired:
        return False


@pytest.mark.parametrize("sender", [_quit_from_the_window, _quit_from_a_terminal, pytest.param(_quit_from_the_dock, marks=posix)])
def test_quit_stops_your_own_at_once(tmp_path, monkeypatch, capsys, sender):
    from rb_testserver import run_server
    with run_server(tmp_path / "library") as srv:
        monkeypatch.setenv("RB_DATA_DIR", str(srv.data_dir))
        from research_brain import launcher
        monkeypatch.setattr(launcher, "_listener_mine", lambda *a: None)  # its proof is enough
        t0 = time.monotonic()
        assert not sender(srv.port, tmp_path)
        assert time.monotonic() - t0 < (10 if sender is _quit_from_the_dock else 2)
        assert _stops(srv.proc)
    assert "not stopped" not in capsys.readouterr().err
    t0 = time.monotonic()
    # none runs: only the command in a terminal has something to say
    assert (sender(srv.port, tmp_path) or 0) == (3 if sender is _quit_from_a_terminal else 0) and time.monotonic() - t0 < 10


@pytest.mark.skipif(os.name == "nt", reason="stops a program for a while with a signal")
def test_a_busy_one_of_yours_is_quit_when_it_gets_to_it(tmp_path, monkeypatch):
    """It can't show that it is yours while it is busy. The system says so, and it must not go on running for that. The
    request was given up after half a second, and a server drops one that nobody waits for."""
    import signal
    import threading
    from rb_testserver import run_server
    with run_server(tmp_path / "library") as srv:
        monkeypatch.setenv("RB_DATA_DIR", str(srv.data_dir))
        from research_brain import launcher, macwindow
        try:
            srv.proc.send_signal(signal.SIGSTOP)
            t0 = time.monotonic()
            assert "It is busy" in launcher.quit_server(srv.base) and time.monotonic() - t0 < 7  # not for ever, and not without a word
            srv.proc.send_signal(signal.SIGCONT)
            time.sleep(1)
            srv.proc.send_signal(signal.SIGSTOP)
            threading.Timer(2, srv.proc.send_signal, [signal.SIGCONT]).start()
            macwindow._quit_server(srv.base)
        finally:
            srv.proc.send_signal(signal.SIGCONT)
        assert _stops(srv.proc)


def test_an_answer_that_never_ends_holds_up_no_quitting(tmp_path, monkeypatch):
    import threading
    monkeypatch.setenv("RB_DATA_DIR", str(tmp_path / "data"))
    from research_brain import launcher
    monkeypatch.setattr(launcher, "_listener_mine", lambda *a: None)
    with socket.create_server(("127.0.0.1", 0)) as s:
        def drip():
            c, _ = s.accept()
            try:
                c.sendall(b"HTTP/1.1 200 OK\r\n")
                for _ in range(200):
                    c.sendall(b"X-More: 1\r\n")
                    time.sleep(0.1)
            except OSError:
                pass
        threading.Thread(target=drip, daemon=True).start()
        t0 = time.monotonic()
        assert "was not stopped" in launcher.quit_server(f"http://127.0.0.1:{s.getsockname()[1]}")
        assert time.monotonic() - t0 < 5


def test_one_place_sends_the_access_token():
    """launcher.request, which lets the other end show that it is yours first."""
    found = {f.name for d in ("src/research_brain", "scripts", "packaging") for f in (ROOT / d).rglob("*") if f.suffix in (".py", ".sh", ".ps1", ".iss")
             and re.search(r"localauth\.(headers|HEADER|token_path)\b|X-RB-Token|[\"'/]local-token", f.read_text(encoding="utf-8", errors="replace"))}
    assert found == {"launcher.py", "localauth.py", "vaultzip.py"}  # (vaultzip.py: the names of files no export takes)
    assert (ROOT / "src" / "research_brain" / "launcher.py").read_text(encoding="utf-8").count("localauth.headers(") == 1
