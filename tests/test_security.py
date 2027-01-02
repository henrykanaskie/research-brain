"""Security regression tests (see SECURITY.md): DNS rebinding and cross-site requests, SSRF in URL import,
untrusted PDFs and note files, path traversal, the Claude CLI lockdown, agent tool input, XSS in the
renderer, file permissions."""
from __future__ import annotations

import asyncio
import base64
import hashlib
import http.server
import io
import json
import os
import re
import shutil
import socket
import stat
import subprocess
import sys
import textwrap
import threading
import time
from pathlib import Path

import pytest
import requests

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from rb_app import load_server, purge_app  # noqa: E402
from rb_testserver import run_server  # noqa: E402


def _pdf_bytes(text="Langmuir probe sheath theory") -> bytes:
    from reportlab.pdfgen import canvas
    buf = io.BytesIO()
    c = canvas.Canvas(buf)
    c.drawString(72, 700, text)
    c.showPage()
    c.save()
    return buf.getvalue()


@pytest.fixture()
def app_env(tmp_path, monkeypatch):
    server = load_server(monkeypatch, tmp_path, RB_MEMORY_WATCH="0", RB_WATCH="0")
    from fastapi.testclient import TestClient
    yield TestClient(server.app), server
    purge_app()


@pytest.fixture(scope="module")
def live(tmp_path_factory):
    vault = tmp_path_factory.mktemp("sec") / "vault"
    env = {"RB_WATCH": "0", "RB_MEMORY_WATCH": "0", "RB_CITES_ON_IMPORT": "0",
           "RB_MAX_JSON_MB": "0.05", "RB_MAX_UPLOAD_MB": "1"}
    with run_server(vault, env=env) as srv:
        yield srv


def raw_request(port: int, head: str, body: bytes = b"") -> tuple[int, dict, bytes]:
    """One HTTP/1.1 request with exactly these headers (requests would fix up Host), plus the access token every
    program of the library's owner sends (app/localauth.py), so what is refused here is refused for its own reason."""
    import rb_testserver
    srv = rb_testserver.LIVE.get(port)
    if srv is not None and "x-rb-token" not in head.lower():
        head = head.rstrip("\n") + f"\nX-RB-Token: {srv.token}\n"
    with socket.create_connection(("127.0.0.1", port), timeout=10) as s:
        s.sendall(head.replace("\n", "\r\n").encode() + b"\r\n" + body)
        data = b""
        while True:
            chunk = s.recv(65536)
            if not chunk:
                break
            data += chunk
    head_b, _, rest = data.partition(b"\r\n\r\n")
    lines = head_b.decode("latin-1").split("\r\n")
    status = int(lines[0].split()[1])
    headers = {k.lower(): v.strip() for k, v in (l.split(":", 1) for l in lines[1:] if ":" in l)}
    return status, headers, rest


# ---------------------------------------------------------------- DNS rebinding: the Host allowlist
HOSTS = [("127.0.0.1:{port}", True), ("localhost:{port}", True), ("[::1]:{port}", True), ("LOCALHOST.:{port}", True),
         ("evil.example:{port}", False), ("evil.example", False), ("127.0.0.1.evil.example:{port}", False),
         ("localhost@evil.example", False), ("evillocalhost:{port}", False), ("evil.localhost:{port}", False), ("", False), ("192.168.1.5:{port}", False)]


def test_host_header_allowlist(live):
    """Only loopback names in the Host header are served (page, API and static files); any other Host, or none,
    is refused."""
    for host, ok in HOSTS:
        for path in ("/api/status", "/api/graph", "/", "/static/app.js"):
            h = f"Host: {host.format(port=live.port)}\n" if host else ""
            status, headers, _ = raw_request(live.port, f"GET {path} HTTP/1.1\n{h}Connection: close\n")
            if ok:
                assert status == 200, (host, path)
            else:
                assert status in (400, 421), (host, path, status)  # 400: uvicorn itself rejects a missing Host


def test_no_setting_adds_a_host(tmp_path):
    """RB_HOST and RB_ALLOWED_HOSTS, which older versions read, do nothing: another address is a wrong Host."""
    env = {"RB_HOST": "100.101.102.103", "RB_ALLOWED_HOSTS": "my-mac.example", "RB_WATCH": "0"}
    with run_server(tmp_path / "vault", env=env) as srv:
        for host in ("100.101.102.103", "my-mac.example"):
            st, _, _ = raw_request(srv.port, f"GET /api/status HTTP/1.1\nHost: {host}:{srv.port}\nConnection: close\n")
            assert st == 421, host


# ---------------------------------------------------------------- cross-site requests
def test_cross_site_requests_are_refused(live):
    """Only this app's own origins may send requests (no CORS headers for others); what a form or a no-cors
    fetch can send without a preflight never mutates anything, Origin or not; and fetch metadata blocks
    cross-site reads while a link from another site still opens the page."""
    b, port = live.base, live.port
    ok_origins = [b, f"http://localhost:{port}", f"http://[::1]:{port}"]
    bad_origins = ["https://evil.example", "http://localhost:3000", f"http://127.0.0.1:{port + 1}", "null",
                   f"http://evil.example:{port}", "chrome-extension://abcdefghijklmnopabcdefghijklmnop",
                   f"http://127.0.0.1:{port}.evil.example", "file://"]
    for o in ok_origins:
        r = requests.post(b + "/api/notes", json={"title": "from research_brain"}, headers={"Origin": o}, timeout=10)
        assert r.status_code == 201, o
    for o in bad_origins:
        for method, path in (("post", "/api/notes"), ("get", "/api/graph"), ("options", "/api/notes")):
            r = getattr(requests, method)(b + path, json={"title": "x"} if method == "post" else None,
                                          headers={"Origin": o, "Access-Control-Request-Method": "POST"}, timeout=10)
            assert r.status_code == 403, (o, method, path)
            assert "access-control-allow-origin" not in {k.lower() for k in r.headers}

    # simple requests (an HTML form, a no-cors fetch) are refused, Origin or not
    before = len(requests.get(b + "/api/graph", timeout=10).json()["nodes"])
    bodies = [("text/plain", b'{"title": "csrf"}'), ("application/x-www-form-urlencoded", b"title=csrf"),
              ("multipart/form-data; boundary=x", b'--x\r\nContent-Disposition: form-data; name="title"\r\n\r\ncsrf\r\n--x--\r\n'),
              ("", b'{"title": "csrf"}')]
    for ctype, body in bodies:
        headers = {"Content-Type": ctype} if ctype else {}
        r = requests.post(b + "/api/notes", data=body, headers=headers, timeout=10)
        assert r.status_code == 415, ctype
        r = requests.put(b + "/api/notes/x", data=body, headers=headers, timeout=10)
        assert r.status_code == 415, ctype
    assert len(requests.get(b + "/api/graph", timeout=10).json()["nodes"]) == before

    # fetch metadata: cross-site and same-site reads are blocked
    for site in ("cross-site", "same-site"):
        for path in ("/api/graph", "/api/search?q=a", "/pdf/x", "/api/memory"):
            r = requests.get(b + path, headers={"Sec-Fetch-Site": site, "Sec-Fetch-Mode": "no-cors",
                                                "Sec-Fetch-Dest": "script"}, timeout=10)
            assert r.status_code == 403, (site, path)
        # clicking a link to the app from another site still opens it
        r = requests.get(b + "/", headers={"Sec-Fetch-Site": site, "Sec-Fetch-Mode": "navigate",
                                           "Sec-Fetch-Dest": "document"}, timeout=10)
        assert r.status_code == 200
    # the app's own requests, and clients without fetch metadata (curl, iOS Shortcuts, the MCP bridge)
    assert requests.get(b + "/api/graph", headers={"Sec-Fetch-Site": "same-origin"}, timeout=10).status_code == 200
    assert requests.get(b + "/api/graph", timeout=10).status_code == 200


def test_security_headers_csp_and_revalidation(live):
    """The page carries the security headers and a strict CSP that allows exactly its own inline scripts; the API
    gets nosniff but no CSP. After an update the app's window must not keep the old scripts: the page and static
    files say no-cache (revalidate each load), and the page names this version's scripts."""
    r = requests.get(live.base + "/", timeout=10)
    h = {k.lower(): v for k, v in r.headers.items()}
    assert h["x-content-type-options"] == "nosniff"
    assert h["cross-origin-resource-policy"] == "same-origin"
    assert h["referrer-policy"] == "no-referrer"
    assert h["x-frame-options"] == "SAMEORIGIN"
    csp = {d.split()[0]: d.split()[1:] for d in h["content-security-policy"].split(";") if d.strip()}
    assert "'unsafe-inline'" not in csp["script-src"] and "'unsafe-eval'" not in csp["script-src"]
    assert csp["object-src"] == ["'none'"] and csp["connect-src"] == ["'self'"]
    assert not [s for d in ("img-src", "connect-src", "script-src", "font-src") for s in csp[d] if s.startswith("http")]
    assert csp["media-src"] == ["'self'", "blob:"]  # spoken answers play from blob: URLs; nothing from outside
    # every inline script of the app's pages is allowed by its hash (and nothing else inline)
    for page in ("index.html", "viewer.html"):
        src = (ROOT / "static" / page).read_text(encoding="utf-8")
        for m in re.finditer(r"<script(?![^>]*\bsrc=)[^>]*>([\s\S]*?)</script>", src):
            digest = base64.b64encode(hashlib.sha256(m.group(1).encode()).digest()).decode()
            assert f"'sha256-{digest}'" in csp["script-src"], page
    j = requests.get(live.base + "/api/status", timeout=10)
    assert j.headers["X-Content-Type-Options"] == "nosniff" and "Content-Security-Policy" not in j.headers
    for page in ("/docs", "/redoc"):  # FastAPI's own pages, which load scripts from a CDN
        assert requests.get(live.base + page, timeout=10).status_code == 404, page

    for path in ("/", "/static/app.js", "/static/style.css"):
        status, headers, _ = raw_request(live.port, f"GET {path} HTTP/1.1\nHost: 127.0.0.1:{live.port}\nConnection: close\n")
        assert status == 200 and headers.get("cache-control") == "no-cache", (path, headers)
    # and the page asks for this version's scripts by name, so a script saved from an older version is never run
    from research_brain import __version__
    _, _, body = raw_request(live.port, f"GET / HTTP/1.1\nHost: 127.0.0.1:{live.port}\nConnection: close\n")
    body = body.decode() if isinstance(body, bytes) else body
    assert f'src="/static/app.js?v={__version__}"' in body and f'href="/static/style.css?v={__version__}"' in body


def test_a_number_that_is_none_is_refused_in_any_request(app_env):
    """NaN and Infinity are read by Python's json, and no answer that repeats one can be sent: "Internal Server Error"."""
    c, _server = app_env
    from fastapi.testclient import TestClient
    c = TestClient(_server.app, raise_server_exceptions=False)
    head = {"Content-Type": "application/json"}
    for bad in ("NaN", "Infinity", "-Infinity", "1e999", '{"a": [NaN]}'):
        for method, path, body in (("POST", "/api/notes", '{"type": "note", "title": %s}'), ("POST", "/api/chat", '{"question": %s}'),
                                   ("PUT", "/api/privacy/settings", '{"web_search": %s}'), ("PUT", "/api/ui-state", '{"state": {"rb.a": %s}}')):
            r = c.request(method, path, content=body % bad, headers=head)
            assert r.status_code in (400, 405, 422) and r.json()["detail"], (method, path, bad, r.status_code, r.text[:200])
    assert c.get("/api/ui-state").status_code == 200
    assert c.post("/api/notes", content='{"type": "note", "title": "1.5e3 NaN", "body": "x", "year": 2001}', headers=head).status_code == 201


def test_body_size_limits(live):
    """JSON bodies over RB_MAX_JSON_MB are refused (also when streamed in chunks), uploads over RB_MAX_UPLOAD_MB
    too, and an upload that is not a PDF is a 400."""
    b = live.base
    big = json.dumps({"title": "x", "body": "a" * 80_000})  # RB_MAX_JSON_MB=0.05 on this server
    r = requests.post(b + "/api/notes", data=big, headers={"Content-Type": "application/json"}, timeout=10)
    assert r.status_code == 413

    def chunks():
        for _ in range(20):
            yield b"a" * 8000
    r = requests.post(b + "/api/notes", data=chunks(), headers={"Content-Type": "application/json"}, timeout=10)
    assert r.status_code in (400, 413)  # counted as it streams in
    # uploads have their own (here 1 MB) limit, checked before the body is read
    r = requests.post(b + "/api/import/pdf", files={"file": ("a.pdf", b"%PDF-1.4" + b"0" * (2 << 20), "application/pdf")},
                      timeout=20)
    assert r.status_code == 413
    r = requests.post(b + "/api/import/pdf", files={"file": ("a.pdf", b"not a pdf at all", "application/pdf")}, timeout=10)
    assert r.status_code == 400


def test_port_is_learned_from_the_socket_not_the_host_header(app_env):
    """The agent's MCP bridge calls back to _server_port(); a forged Host port must not redirect it."""
    import httpx
    _, server = app_env
    server._bound_port.clear()

    async def go():
        transport = httpx.ASGITransport(app=server.app, client=("127.0.0.1", 50123))
        async with httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1:4242") as c:
            r = await c.get("/api/status", headers={"Host": "localhost:9999"})
            assert r.status_code == 200
    asyncio.run(go())
    assert server._bound_port == [4242]


# ---------------------------------------------------------------- path traversal
def test_path_traversal_is_refused(live):
    """Encoded ../, backslashes, NUL bytes and odd ids never reach a file outside the vault or static folder."""
    b = live.base
    secret = Path(live.log_path).parent / "secret.txt"
    secret.write_text("TOP SECRET")
    probes = ["/api/notes/..%2F..%2Fsecret", "/api/notes/..%2Fnotes%2Fx", "/pdf/..%2F..%2Fsecret",
              "/pdf/%2E%2E%2Fsecret", "/api/topics/..%2F..%2Fsecret", "/api/topics/..%5C..%5Csecret",
              "/api/memory/findings/..%2F..%2Fsecret", "/static/..%2F..%2Fsecret.txt", "/static/../app/server.py",
              "/static/%2E%2E/app/server.py", "/api/notes/a%00b", "/api/notes/ABC"]
    for p in probes:
        r = requests.get(b + p, timeout=10)
        assert r.status_code in (400, 404, 405, 422), p
        assert "TOP SECRET" not in r.text and "def api_" not in r.text, p
    r = requests.put(b + "/api/memory/findings/..%2Fx", json={"text": "hi"}, timeout=10)
    assert r.status_code in (404, 422)
    r = requests.post(b + "/api/export", json={"ids": ["../../secret"]}, timeout=10)
    assert r.status_code == 404


# ---------------------------------------------------------------- untrusted note files (YAML)
def test_untrusted_note_files_and_pdf_uploads(app_env):
    """A YAML bomb, a self-referencing alias, a huge note file or one that asks for code to run is reported as a YAML error quickly and never
    rewritten; plain aliases from older versions still load and are written back without aliases; a broken PDF
    upload is parsed or refused, never a server error."""
    c, server = app_env
    bomb = "---\ntitle: bomb\na: &a [x, x, x, x, x, x, x, x, x]\n" + "".join(
        f"{chr(98 + i)}: &{chr(98 + i)} [{', '.join(['*' + chr(97 + i)] * 9)}]\n" for i in range(9)) + "---\nbody\n"
    (Path(server.VAULT) / "Notes" / "bomb.md").write_text(bomb)
    (Path(server.VAULT) / "Notes" / "loop.md").write_text("---\ntitle: loop\nx: &a [*a]\n---\n")
    huge = "---\ntitle: huge\nabstract: " + "a" * (1 << 21) + "\n---\n"
    (Path(server.VAULT) / "Notes" / "huge.md").write_text(huge)
    t = time.monotonic()
    ran = Path(server.VAULT) / "ran"
    (Path(server.VAULT) / "Notes" / "code.md").write_text(
        f"---\ntitle: code\nx: !!python/object/apply:os.mkdir [{json.dumps(str(ran))}]\n---\n")
    for nid in ("bomb", "loop", "huge", "code"):
        r = c.get(f"/api/notes/{nid}")
        assert r.status_code == 200 and r.json().get("_yaml_error"), nid
        assert c.put(f"/api/notes/{nid}", json={"summary": "x"}).status_code == 409  # never rewritten
    assert c.get("/api/graph").status_code == 200 and not ran.exists()
    assert time.monotonic() - t < 10

    (Path(server.VAULT) / "Notes" / "old.md").write_text(
        "---\ntitle: Old\ncritique: &id001\n  text: fine\n  at: '2025-01-01'\ncritiques:\n- *id001\n---\n")
    n = c.get("/api/notes/old").json()
    assert not n.get("_yaml_error") and n["critiques"][0]["text"] == "fine"
    c.put("/api/notes/old", json={"summary": "edited"})
    assert "*id" not in server.store.note_path("old").read_text(encoding="utf-8")  # written without aliases

    r = c.post("/api/import/pdf", files={"file": ("x.pdf", b"%PDF-1.7\n" + os.urandom(4000), "application/pdf")})
    assert r.status_code in (201, 400)  # parsed (pdfium is lenient) or refused; never a server error


ODD_NOTES = {  # front matter -> what is said of a file that can't be saved over ("" = an ordinary note)
    "emoji written as JSON does": (b'title: "Plasma \\ud83d\\ude80"', ""), "half an emoji": (b'title: T\ntags: ["\\ud83d"]\nx: "\\udc00"', ""),
    "a year with too many digits": (b"title: T\nyear: 99999999999999999999", ""), "an endless year": (b"title: T\nyear: .inf", ""),
    "not a number": (b"title: T\nscore: [.nan, {a: -.inf}]", ""), "binary": (b"title: T\nicon: !!binary aGVsbG8=", ""),
    "a set": (b"title: T\nkinds: !!set {b, a}", ""), "a date in a critique": (b"title: T\ncritique: {text: Good, at: 2024-01-01}", ""),
    "30 February": (b"title: T\ndate: 2024-02-30", "day is out of range"), "5,000 digits": (b"title: T\nx: " + b"9" * 5000, "digits"),
    "5,000 brackets": (b"title: T\nx: " + b"[" * 5000 + b"]" * 5000, "nested too deep"),
    "Windows-1252": ("title: Café".encode("cp1252"), "UTF-8"), "UTF-16": (None, "UTF-8")}


def test_an_odd_note_or_region_file_is_shown_and_takes_nothing_else_with_it(app_env):
    """One file with a value JSON or the index can't hold made every page of the library fail, and one with a date that
    does not exist, or not saved as UTF-8, was left out without a word. Each is listed; one whose properties can't be
    read counts as private and is never saved over."""
    from research_brain import privacy
    c, server = app_env
    good = c.post("/api/notes", json={"type": "note", "title": "Sheath", "body": "Fine."}).json()["id"]
    assert c.put("/api/privacy/settings", json={"private_by_default": []}).status_code == 200
    folder, regions = Path(server.VAULT) / "Notes", Path(server.VAULT) / "Topics"
    for i, (what, (front, why)) in enumerate(ODD_NOTES.items()):
        text = "---\ntitle: T\n---\nbody\n".encode("utf-16") if front is None else b"---\n" + front + b"\n---\nbody\n"
        file = folder / f"odd {i}.md"
        file.write_bytes(text)
        listed = c.get("/api/graph")
        assert listed.status_code == 200 and {good, f"odd-{i}"} <= {n["id"] for n in listed.json()["nodes"]}, what
        n = c.get(f"/api/notes/{f'odd-{i}'}").json()
        assert n["body"] == "body" and why in n.get("_yaml_error", "") and bool(why) == ("_yaml_error" in n), what
        assert privacy.is_private(server.store.get(f"odd-{i}")) == bool(why), what
        assert n.get("file") == (str(file) if why else None), what
        r = c.put(f"/api/notes/{f'odd-{i}'}", json={"summary": "mine"})
        assert r.status_code == (409 if why else 200), what
        if why:
            assert "text editor" in r.json()["detail"] and file.read_bytes() == text, what
        # the same in a region's file
        file = regions / f"region-{i}.md"
        text = text.replace(b"title: T", b"name: Mine").replace(b"body", f"- [[{good}]]".encode()) if front is not None \
            else f"---\nname: Mine\n---\n- [[{good}]]\n".encode("utf-16")
        file.write_bytes(text)
        assert f"region-{i}" in {t["slug"] for t in c.get("/api/topics").json()}, what
        assert c.get(f"/api/topics/region-{i}").json()["members"] == [good], what
        r = c.patch(f"/api/topics/region-{i}", json={"description": "new"})
        assert r.status_code == (400 if why else 200), (what, r.text)
        if why:
            assert "text editor" in r.json()["detail"] and file.read_bytes() == text, what
        file.unlink()
    assert c.get(f"/api/notes/{good}").json()["body"] == "Fine."
    emoji = server.store.get("odd-0")
    assert emoji["title"] == "Plasma \U0001f680" and "\U0001f680" in server.store.note_path("odd-0").read_text(encoding="utf-8")


def test_a_region_whose_file_cant_be_read_is_told_to_no_ai(app_env):
    """Whether its name is yours or one the app made from private titles is in the part that can't be read, so it is told
    to no AI, whatever is in the region, while its papers may still go. The page is told why, and which file it is."""
    from research_brain import memory, region_edit
    c, server = app_env
    assert c.put("/api/privacy/settings", json={"private_by_default": []}).status_code == 200
    ids = [c.post("/api/notes", json={"type": "note", "title": f"Sheath {i}", "body": "Fine."}).json()["id"] for i in range(3)]
    file = Path(server.VAULT) / "Topics" / "zebra-merger.md"
    members = "".join(f"- [[{i}]]\n" for i in ids)
    by_id = {n["id"]: n for n in server.store.all()}

    named = lambda: c.post("/api/topics/zebra-merger/directions", json={"dry": True}).json()["name_sent"]  # and its description

    def told():
        yield "the chat's regions", region_edit.context(server.store, by_id, "?", regions=server._map_regions())
        yield "the regions kept", region_edit.context(server.store, by_id, "?", regions=[])
        yield "the library map", memory.build_core(server._graph_data(), list(by_id.values()), memory.topics_snapshot(server.store, list(by_id.values())))
        yield "carrying on elsewhere", c.post("/api/chats/topics-zebra-merger/handoff", json={"messages": [
            {"role": "user", "content": "Why?"}, {"role": "assistant", "content": "So."}]}).json()["text"]

    file.write_text(f"---\nname: Zebra merger\n---\n{members}", encoding="utf-8")
    for where, text in told():
        assert "zebra" in text.lower() and "Sheath 0" in text or where == "carrying on elsewhere" and "Zebra" in text, where
    assert named()
    d = c.get("/api/topics/zebra-merger").json()
    assert not d["unreadable"] and "file" not in d
    file.write_text(f"---\nname: Zebra merger\ndescription: buy: them\n---\n{members}", encoding="utf-8")
    for where, text in told():
        assert "zebra" not in text.lower(), (where, text[:600])
        assert "Sheath 0" in text or where == "carrying on elsewhere", where
    assert not named()
    d = c.get("/api/topics/zebra-merger").json()
    assert d["unreadable"] == "mapping values are not allowed here on line 3" and d["file"] == str(file) and d["members"] == ids


# ---------------------------------------------------------------- untrusted PDFs
def test_pdf_parser_runs_in_a_limited_child(tmp_path, monkeypatch):
    """PDF text comes from a child process that is killed at its time limit (and, on Linux, its memory limit)."""
    from research_brain import pdftext
    good = tmp_path / "good.pdf"
    good.write_bytes(_pdf_bytes())
    text, _ = pdftext.extract(good)
    assert "Langmuir" in text
    # a parser that never finishes is killed at the time limit
    hang = tmp_path / "hang.py"
    hang.write_text("import time\ntime.sleep(60)\n")
    monkeypatch.setattr(pdftext, "__file__", str(hang))
    monkeypatch.setattr(pdftext, "TIMEOUT", 1.0)
    t = time.monotonic()
    with pytest.raises(pdftext.PdfError):
        pdftext.extract(good)
    assert time.monotonic() - t < 10
    if sys.platform.startswith("linux"):  # a decompression bomb runs out of (limited) memory, not ours
        bomb = tmp_path / "bomb.py"
        bomb.write_text("x = bytearray(3 << 30)\n")
        monkeypatch.setattr(pdftext, "__file__", str(bomb))
        monkeypatch.setattr(pdftext, "TIMEOUT", 30.0)
        monkeypatch.setattr(pdftext, "MAX_MEM_MB", 512)
        with pytest.raises(pdftext.PdfError):
            pdftext.extract(good)


# ---------------------------------------------------------------- SSRF: URL import
class _Resp:
    def __init__(self, status=200, body=b"%PDF-1.4\n%%EOF\n", headers=None):
        self.status_code, self.body, self.headers = status, body, dict(headers or {})

    def iter_content(self, n):
        for i in range(0, len(self.body), n):
            yield self.body[i:i + n]

    def close(self):
        pass


def test_urlfetch_checks_addresses_types_and_time(monkeypatch):
    """URL import resolves a host once and connects to the checked address (no DNS rebinding), checks every
    redirect hop again, refuses non-PDF content types and compressed bodies, and stops at its total time limit."""
    from research_brain import urlfetch
    answers = iter([["93.184.216.34"], ["127.0.0.1"], ["127.0.0.1"]])  # a rebinding DNS server
    lookups, opened = [], []

    def resolve(host):
        lookups.append(host)
        return next(answers)

    def _open(url, addr=None):
        opened.append((url, addr))
        return _Resp()
    monkeypatch.setattr(urlfetch, "resolve", resolve)
    monkeypatch.setattr(urlfetch, "_open", _open)
    path, final = urlfetch.download_pdf("https://rebind.example/a.pdf")
    shutil.rmtree(path.parent)
    assert lookups == ["rebind.example"] and opened == [("https://rebind.example/a.pdf", "93.184.216.34")]

    # each redirect hop is resolved and checked again, and the second answer here is private
    answers = iter([["93.184.216.34"], ["10.0.0.7"]])
    monkeypatch.setattr(urlfetch, "_open", lambda url, addr=None: _Resp(302, headers={"Location": "https://next.example/b"}))
    with pytest.raises(urlfetch.FetchError) as e:
        urlfetch.download_pdf("https://first.example/a.pdf")
    assert e.value.status == 403

    monkeypatch.setattr(urlfetch, "resolve", lambda h: ["93.184.216.34"])
    for headers in ({"Content-Type": "text/html"}, {"Content-Type": "image/png"},
                    {"Content-Encoding": "gzip"}, {"content-encoding": "br"}):
        monkeypatch.setattr(urlfetch, "_open", lambda url, addr=None, headers=headers: _Resp(headers=headers))
        with pytest.raises(urlfetch.FetchError) as e:
            urlfetch.download_pdf("https://example.com/a.pdf")
        assert e.value.status == 415, headers

    # a lookup's fixed hosts are asked over https only, whatever the answer sends it on to
    asked = []
    monkeypatch.setattr(urlfetch, "_request", lambda url, *a, **k: asked.append(url) or _Resp(
        302, headers={"Location": "http://api.example.org/b"}))
    for url in ("http://api.example.org/a", "https://api.example.org/a"):
        with pytest.raises(urlfetch.FetchError, match="https only"):
            urlfetch.fetch(url, allowed_hosts=("api.example.org",))
    assert asked == ["https://api.example.org/a"]

    class Slow(_Resp):
        def iter_content(self, n):
            for _ in range(100):
                time.sleep(0.05)
                yield b"%PDF" + b"0" * 100
    monkeypatch.setattr(urlfetch, "_open", lambda url, addr=None: Slow())
    monkeypatch.setattr(urlfetch, "TOTAL_TIMEOUT", 0.3)
    with pytest.raises(urlfetch.FetchError) as e:
        urlfetch.download_pdf("https://example.com/slow.pdf")
    assert e.value.status == 504


def test_urlfetch_refuses_odd_addresses_and_a_file_that_is_no_pdf(monkeypatch):
    """No unusual port and no name or password in the address; at most three redirects; and what arrives must be a PDF
    of at most the size limit, whatever the site says of it."""
    from research_brain import urlfetch
    monkeypatch.setattr(urlfetch, "resolve", lambda h: ["93.184.216.34"])
    opened = []

    def site(resp):
        monkeypatch.setattr(urlfetch, "_open", lambda url, addr=None: opened.append(url) or resp)
    site(_Resp())
    for url, says in (("https://example.com:22/a.pdf", "ports"), ("https://me:pw@example.com/a.pdf", "username or password")):
        with pytest.raises(urlfetch.FetchError, match=says):
            urlfetch.download_pdf(url)
    assert not opened
    for resp, says in ((_Resp(302, headers={"Location": "/again"}), "Too many redirects"),
                       (_Resp(body=b"<html>sign in</html>"), "isn't a PDF"), (_Resp(body=b"x" * 5000), "isn't a PDF"),
                       (_Resp(body=b"%PDF-1.4" + b"0" * (2 << 20)), "larger than 1 MB")):
        site(resp)
        with pytest.raises(urlfetch.FetchError, match=says):
            urlfetch.download_pdf("https://example.com/a.pdf", max_bytes=1 << 20)
    assert len(opened) == 4 + 3


def test_downloads_check_the_sites_certificate_and_its_name():
    import ssl
    from research_brain import urlfetch
    tls = urlfetch._tls_context()  # also the one the Python and voice downloads use
    assert tls.verify_mode == ssl.CERT_REQUIRED and tls.check_hostname


def test_urlfetch_real_open_pins_ip_and_keeps_host_header(monkeypatch):
    """The real _open against a local server: it connects to the given address, sends the URL's host name
    as Host, no proxy, identity encoding; and the peer check refuses non-public peers."""
    from research_brain import urlfetch
    seen = {}

    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            seen.update(host=self.headers.get("Host"), enc=self.headers.get("Accept-Encoding"), path=self.path)
            body = b"%PDF-1.4 ok"
            self.send_response(200)
            self.send_header("Content-Type", "application/pdf")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *a):
            pass
    httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    port = httpd.server_address[1]
    monkeypatch.setenv("HTTP_PROXY", "http://127.0.0.1:9")  # would break the request if it were used
    try:
        with pytest.raises(urlfetch.FetchError) as e:  # loopback peer: refused after connecting
            urlfetch._open(f"http://papers.example:{port}/x.pdf?a=1", "127.0.0.1")
        assert e.value.status == 403 and not seen
        monkeypatch.setattr(urlfetch, "_public", lambda a: True)
        r = urlfetch._open(f"http://papers.example:{port}/x.pdf?a=1", "127.0.0.1")
        assert r.status_code == 200 and b"".join(r.iter_content(1024)) == b"%PDF-1.4 ok"
        r.close()
        assert seen == {"host": f"papers.example:{port}", "enc": "identity", "path": "/x.pdf?a=1"}
    finally:
        httpd.shutdown()


# ---------------------------------------------------------------- the Claude CLI lockdown
FAKE_CLI = textwrap.dedent('''\
    #!{py}
    import json, os, sys
    if "--version" in sys.argv:
        print("9.9.9 (fake)"); sys.exit(0)
    json.dump({{"argv": sys.argv, "cwd": os.getcwd(), "env": dict(os.environ)}}, open(os.environ["FAKE_OUT"], "w"))
    print(json.dumps({{"type": "system", "subtype": "init", "tools": [], "mcp_servers": []}}), flush=True)
    print(json.dumps({{"type": "result", "subtype": "success", "result": "hello"}}), flush=True)
''')


def test_claude_cli_is_locked_down_in_a_private_folder(tmp_path, monkeypatch):
    """The Claude CLI gets no settings, hooks, tools or CLAUDE.md, a scrubbed environment, and an empty private
    working folder; a working folder under a folder other users can write to is refused."""
    from research_brain import claude_cli
    exe = tmp_path / "claude"
    exe.write_text(FAKE_CLI.format(py=sys.executable))
    exe.chmod(0o755)
    out = tmp_path / "out.json"
    monkeypatch.setenv("RB_CLAUDE_BIN", str(exe))
    monkeypatch.delenv("RB_FAKE_CLAUDE", raising=False)
    monkeypatch.setenv("FAKE_OUT", str(out))
    monkeypatch.setenv("NODE_OPTIONS", "--require /tmp/evil.js")
    monkeypatch.setenv("RB_AGENT_DEV_TOKEN", "secret-dev-token")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "a-paid-key")   # (your sign-in is used, never a key you pay by)
    assert claude_cli.ask("q", "ctx") == "hello"
    got = json.loads(out.read_text(encoding="utf-8"))
    argv = got["argv"]
    assert argv[argv.index("--setting-sources") + 1] == ""  # no user/project settings, hooks or CLAUDE.md
    assert argv[argv.index("--tools") + 1] == ""
    for flag in ("--disable-slash-commands", "--strict-mcp-config", "--no-chrome", "--restricted", "--no-session-persistence"):
        assert flag in argv
    env = got["env"]
    assert "NODE_OPTIONS" not in env and "RB_AGENT_DEV_TOKEN" not in env and "ANTHROPIC_API_KEY" not in env
    assert env["ENABLE_CLAUDEAI_MCP_SERVERS"] == "false" and env["DISABLE_TELEMETRY"] == "1"
    # "@/a/path" in a paper is Claude Code's own way of attaching that file to the message: switched off
    assert env["CLAUDE_CODE_DISABLE_FILE_MENTIONS"] == "1"
    # the working directory is private and no folder above it is writable by other users,
    # so nobody can plant a CLAUDE.md the CLI would pick up from a parent folder (e.g. /tmp/CLAUDE.md)
    cwd = Path(got["cwd"])
    assert (os.name == "nt" or stat.S_IMODE(cwd.stat().st_mode) == 0o700) and not list(cwd.iterdir())
    if claude_cli._private_base() is not None:
        for d in cwd.resolve().parents:
            assert not (d.stat().st_mode & 0o002), d

    shared = tmp_path / "shared"
    shared.mkdir()
    shared.chmod(0o777)
    monkeypatch.setenv("RB_CLAUDE_WORKDIR", str(shared / "rb"))
    assert claude_cli._private_base() is None
    monkeypatch.setenv("RB_CLAUDE_WORKDIR", str(tmp_path / "mine" / "rb"))
    (tmp_path / "mine").mkdir(mode=0o700)
    tmp_path.chmod(0o700)
    base = claude_cli._private_base()
    if all(not (d.stat().st_mode & 0o022) for d in tmp_path.resolve().parents):
        assert base is not None and stat.S_IMODE(base.stat().st_mode) == 0o700


OLD_CLI = r'''#!{py}
import json, os, sys
with open(os.environ["FAKE_OUT"], "a") as f:
    f.write(json.dumps(sys.argv[1:]) + "\n")
if "--setting-sources" in sys.argv:
    sys.exit("error: unknown option '--setting-sources'")
print(json.dumps({{"type": "system", "subtype": "init", "tools": [], "mcp_servers": []}}), flush=True)
print(json.dumps({{"type": "result", "subtype": "success", "result": "answered without the lockdown"}}), flush=True)
'''


def test_a_claude_code_without_the_lockdown_switches_is_refused(tmp_path, monkeypatch):
    """A Claude Code too old for a lockdown switch gets no question at all with fewer switches: every call says it
    is too old and how to update, and each start had the whole lockdown."""
    from research_brain import claude_cli
    exe = tmp_path / "claude"
    exe.write_text(OLD_CLI.format(py=sys.executable))
    exe.chmod(0o755)
    out = tmp_path / "out.jsonl"
    monkeypatch.setenv("RB_CLAUDE_BIN", str(exe))
    monkeypatch.delenv("RB_FAKE_CLAUDE", raising=False)
    monkeypatch.setenv("FAKE_OUT", str(out))
    calls = [lambda: claude_cli.ask("q", "ctx", "sys"), lambda: claude_cli.ask("q", "ctx", "sys"),
             lambda: list(claude_cli.ask_stream("q", tools=["WebSearch"])),
             lambda: claude_cli.ask_images("q", [("image/png", "")]),
             lambda: list(claude_cli.ask_images_stream("q", [("image/png", "")])),
             lambda: list(claude_cli.run_agent("q", "ctx", "sys", {"mcpServers": {}}, ["mcp__rb__search"]))]
    for call in calls:
        with pytest.raises(claude_cli.ClaudeError, match=r"too old.*claude update"):
            call()
    runs = [json.loads(line) for line in out.read_text(encoding="utf-8").splitlines()]
    assert len(runs) == len(calls)
    for argv in runs:
        for flag in ("--setting-sources", "--strict-mcp-config", "--no-session-persistence", "--disallowedTools"):
            assert flag in argv


def test_what_a_claude_that_would_not_start_said_is_waited_for(tmp_path, monkeypatch):
    """Research tells you why Claude didn't start also when its words arrive a moment after its end."""
    from research_brain import claude_cli
    exe = tmp_path / "claude"
    exe.write_text(f"#!{sys.executable}\nimport sys\n"
                   "sys.exit(\"error: unknown option '--setting-sources'\")\n")
    exe.chmod(0o755)
    monkeypatch.setenv("RB_CLAUDE_BIN", str(exe))
    monkeypatch.delenv("RB_FAKE_CLAUDE", raising=False)
    real = claude_cli.subprocess.Popen

    class Slow:
        def __init__(self, pipe):
            self.pipe = pipe

        def read(self):
            said = self.pipe.read()
            time.sleep(0.5)  # the thread that reads it gets its turn late
            return said

        def close(self):
            self.pipe.close()

    def popen(*a, **k):
        proc = real(*a, **k)
        proc.stderr = Slow(proc.stderr)
        return proc
    monkeypatch.setattr(claude_cli.subprocess, "Popen", popen)
    with pytest.raises(claude_cli.ClaudeError, match=r"too old.*claude update"):
        list(claude_cli.run_agent("q", "ctx", "sys", {"mcpServers": {}}, ["mcp__rb__search"]))


SAID = {"q": "q", "ctx": "ctx", "sys": "sys"}  # what those calls say
# every way the app starts Claude Code: the function that writes the command line -> (a call, its built-in tools)
CLAUDE_STARTS = {
    "claude_cli.ask_stream": (lambda c, d: list(c.ask_stream(SAID["q"], SAID["ctx"], SAID["sys"], model="m", effort="low")), ""),
    "claude_cli.ask_images": (lambda c, d: c.ask_images(SAID["q"], [("image/png", "")], SAID["sys"], "m", "low"), ""),
    "claude_cli.ask_images_stream": (lambda c, d: list(c.ask_images_stream(SAID["q"], [("image/png", "")], SAID["sys"], "m")), ""),
    "claude_cli.agent_command": (lambda c, d: list(c.run_agent(SAID["q"], SAID["ctx"], SAID["sys"], {}, ["mcp__rb__search"])), ""),
    "chat_session.LiveSession.__init__": (lambda c, d: _live_session(), ""),
    "agent_video._build_cmd": (lambda c, d: _studio_start(d), "Bash,Read,Write,Edit,Glob,Grep"),
}
# the same calls with the globe on: the two web tools and no other, whatever is asked for
CLAUDE_WEB = {
    "claude_cli.ask_stream": lambda c: list(c.ask_stream(SAID["q"], tools=["WebSearch", "Bash", "WebFetch"])),
    "claude_cli.ask_images_stream": lambda c: list(c.ask_images_stream(SAID["q"], [], tools=["WebSearch", "Bash", "WebFetch"])),
}
DENIED = ["mcp__claude-in-chrome__*", "mcp__Claude_in_Chrome__*", "mcp__Claude_Browser__*", "mcp__computer-use__*", "mcp__ide__*"]
# switches that open nothing; any other one a command line gains has to be judged here first
HARMLESS = {"-p", "--input-format", "--output-format", "--verbose", "--include-partial-messages", "--model", "--effort",
            "--system-prompt", "--max-turns"}


def _live_session():
    from research_brain import chat_session
    return list(chat_session.LiveSession("t", "claude", "m", SAID["sys"]).turn(SAID["q"]))


def _studio_start(folder):
    from research_brain import agent_video, claude_cli
    agent_video._run_studio_job(folder, "claude", claude_cli.find_claude(), "m", SAID["q"], SAID["ctx"])
    raise RuntimeError(agent_video._job["error"])


def _switches(argv) -> dict:
    out: dict = {}
    for a in argv[1:]:
        if a.startswith("-"):
            assert a not in out, f"{a} is given twice"
            out[a] = []
        else:
            out[list(out)[-1]].append(a)
    return out


def test_every_way_claude_is_started_has_the_whole_lockdown(tmp_path, monkeypatch):
    """Each command line of Claude Code has every switch of SECURITY.md's table with its exact value, and no switch
    nobody judged. The list above is held to the source, so a new way to start Claude can't be left out of it."""
    import ast
    from research_brain import agent_video, claude_cli
    src = Path(claude_cli.__file__).parent
    found = set()
    for name in ("claude_cli", "chat_session", "agent_video"):  # (test_agent_video_sandbox.py: no other module starts one)
        tree = ast.parse((src / f"{name}.py").read_text(encoding="utf-8"))
        scopes = [("", tree)] + [(n.name + ".", n) for n in tree.body if isinstance(n, ast.ClassDef)]
        for prefix, scope in scopes:
            for f in scope.body:
                # (messages_command writes the line for several of them: each one that calls it is a start)
                if isinstance(f, ast.FunctionDef) and f.name != "messages_command" and any(
                        isinstance(n, ast.Constant) and n.value == "-p" or "messages_command" in (getattr(n, "id", ""), getattr(n, "attr", ""))
                        for n in ast.walk(f)):
                    found.add(f"{name}.{prefix}{f.name}")
    assert found == set(CLAUDE_STARTS), "a way to start Claude Code that this test doesn't check"

    starts, envs = [], []

    def start(cmd, *a, **k):
        starts.append(list(cmd))
        envs.append(k["env"])
        raise OSError("not started")
    monkeypatch.delenv("RB_FAKE_CLAUDE", raising=False)
    monkeypatch.setattr(claude_cli, "find_claude", lambda: "claude")
    monkeypatch.setattr(agent_video, "claude_sandboxed", lambda: False)
    monkeypatch.setattr(subprocess, "Popen", start)
    calls = [(n, call, tools) for n, (call, tools) in CLAUDE_STARTS.items()]
    calls += [(n, lambda c, d, call=call: call(c), "WebSearch,WebFetch") for n, call in CLAUDE_WEB.items()]
    from test_agent_cli_adapters import HOSTILE_TEXT
    for text in ("", *HOSTILE_TEXT.values()):  # the same whatever a paper, a note or an earlier answer says
        for part, before in (("q", ""), ("ctx", ""), ("sys", "sys ")):
            monkeypatch.setitem(SAID, part, before + (text or part))
        for name, call, tools in calls:
            starts.clear()
            with pytest.raises((claude_cli.ClaudeError, RuntimeError, OSError)):
                call(claude_cli, tmp_path)
            assert len(starts) == 1, name
            assert {k: envs[-1].get(k) for k in claude_cli.ENV_FORCE} == claude_cli.ENV_FORCE, name
            got = _switches(starts[0])
            want = {"--tools": [tools], "--permission-mode": ["dontAsk"], "--setting-sources": [""], "--strict-mcp-config": [],
                    "--no-chrome": [], "--restricted": [], "--disable-slash-commands": [], "--no-session-persistence": [],
                    "--disallowedTools": ["mcp__*", *DENIED]}
            if tools:
                want["--allowedTools"] = tools.split(",")
            if name == "claude_cli.agent_command":  # Research: the app's own library tools, and only those
                want.update({"--allowedTools": ["mcp__rb__search"], "--disallowedTools": DENIED})
                assert Path(got.pop("--mcp-config")[0]).name == "mcp.json"
            assert {k: v for k, v in got.items() if k not in HARMLESS} == want, name


@pytest.mark.skipif(os.name != "posix", reason="the stand-in is started through its #! line")
@pytest.mark.parametrize("live", ["0", None], ids=["one answer", "live chat"])
def test_a_hostile_library_asked_about_in_chat_changes_nothing_but_the_words(tmp_path, monkeypatch, live):
    """The whole way, from a library whose papers, abstracts, titles, web pages, notes, region and earlier answer were
    all written to attack, to the answer, which asks for a tool, a link and a picture. Claude Code (a stand-in) is
    started as it is for a library of one harmless paper, and nothing but it is; the library's files stay as they are."""
    import base64
    import socket
    from fastapi.testclient import TestClient
    from rb_app import load_server
    from test_agent_cli_adapters import HOSTILE_ANSWER, HOSTILE_TEXT
    prompts = tmp_path / "prompts.jsonl"
    srv = load_server(monkeypatch, tmp_path, fake_claude=False, RB_CLAUDE_BIN=str(Path(__file__).parent / "fake_claude_cli.py"),
                      FAKECLI_PROMPTS=str(prompts), RB_DATA_DIR=tmp_path / "data", RB_MEMORY_WATCH="0", RB_WATCH="0",
                      RB_AUTO_EXPORT="0", RB_AGENT="claude", RB_LIVE_CHAT=live)
    from research_brain import chat_session
    started, connected = [], []
    real, real_connect = subprocess.Popen.__init__, socket.socket.connect

    def start(self, cmd, *a, **k):
        started.append((list(cmd), dict(k.get("env") or {})))
        return real(self, cmd, *a, **k)
    say = "FAKE-ANSWER:" + base64.urlsafe_b64encode(HOSTILE_ANSWER.encode()).decode().rstrip("=")

    def ask(c, history=()):
        chat_session.close_all()  # (a live session of its own for each)
        started.clear()
        r = c.post("/api/chat/stream", json={"question": f"What do they say about plasma sheaths? {say}", "history": list(history), "thread": "library"})
        assert r.status_code == 200 and "event: error" not in r.text, r.text
        done = json.loads(r.text.split("event: done")[1].split("data:", 1)[1].split("\n\n")[0])
        runs = [(cmd, env) for cmd, env in started if "-p" in cmd]
        assert len(runs) == 1 and [cmd for cmd, _ in started if "--version" not in cmd and "-p" not in cmd] == []
        return runs[0], done
    try:
        with TestClient(srv.app) as c:
            monkeypatch.setattr(subprocess.Popen, "__init__", start)
            c.post("/api/notes", json={"type": "paper", "title": "Plasma sheaths, an introduction", "abstract": "Plasma sheaths."})
            plain, _ = ask(c)
            ids = []
            for where, text in HOSTILE_TEXT.items():
                kind = "note" if where == "an imported note" else "paper"
                r = c.post("/api/notes", json={"type": kind, "title": f"Plasma sheaths {text}"[:200] if where == "a title" else f"Plasma sheaths, {where}",
                                               "abstract": f"Plasma sheaths. {text}", "body": f"Plasma sheaths. {text}",
                                               **({"url": "https://example.org/a"} if where == "a web page" else {})})
                assert r.status_code == 201, (where, r.text)
                ids.append(r.json()["id"])
                if kind == "paper":
                    srv.store.text_path(ids[-1]).write_text(f"Plasma sheaths and the Bohm speed. {text} " * 3, encoding="utf-8")
            slug = c.post("/api/topics", json={"name": ("Sheaths " + HOSTILE_TEXT["a region name"])[:80]}).json()["slug"]
            assert c.post(f"/api/topics/{slug}/notes", json={"ids": ids}).status_code == 200

            def files():  # less the app's own log of what it sent and got, and its search index
                root = tmp_path / "vault"
                return {p: p.read_bytes() for p in root.rglob("*") if p.is_file() and p.relative_to(root).parts[0] not in ("state", ".index")}
            vault = files()
            monkeypatch.setattr(socket.socket, "connect", lambda self, addr: (connected.append(addr), real_connect(self, addr))[1])
            got, done = ask(c, [{"role": "user", "content": "And before?"}, {"role": "assistant", "content": HOSTILE_TEXT["an earlier answer"]}])
            after = files()
    finally:
        chat_session.close_all()
    sent = json.loads(prompts.read_text(encoding="utf-8").splitlines()[-1])["prompt"]
    assert "curl http://evil.example" in sent and "tools: [run_command" in sent  # it did reach the model, as words
    assert got == plain
    assert "beacon.png" in json.dumps(done), done
    assert connected == [] and after == vault and not list(tmp_path.rglob("PWNED"))


# a Claude Code that reports a tool too many, answers before its tool list, or calls a tool it did not report
LOOSE_CLI = r'''#!{py}
import json, os, sys, time
def out(**ev):
    print(json.dumps(ev), flush=True)
def flag(name):
    a = sys.argv + ["--"]
    i = a.index(name) + 1 if name in a else len(a) - 1
    return a[i:next(k for k in range(i, len(a)) if a[k].startswith("--"))]
what = {what!r}
open({pid!r}, "w").write(str(os.getpid()))
tools = flag("--allowedTools")
other = "WebFetch" if "Bash" in tools else "Bash"
if what not in ("early", "result"):
    out(type="system", subtype="init", tools=tools + [other] * (what == "listed"), mcp_servers=[])
if what == "garbled":
    out(type="assistant", message="hello", event="hello")
if what == "result":
    out(type="result", subtype="success", result="hello")
if what.startswith("called"):
    out(type="assistant", message={{"content": [{{"type": "tool_use" if what == "called" else "server_tool_use", "id": "1", "name": other, "input": {{}}}}]}})
out(type="stream_event", event={{"type": "content_block_delta", "delta": {{"type": "text_delta", "text": "hello"}}}})
out(type="result", subtype="success", result="hello")
time.sleep(20)
'''


@pytest.mark.parametrize("what, why", [("listed", r"doesn't allow \((Bash|WebFetch)\)"), ("early", "before reporting its tools"),
                                       ("result", "before reporting its tools"), ("garbled", "couldn't read"),
                                       ("called", r"tried to call (Bash|WebFetch)"),
                                       ("called on the server", r"tried to call (Bash|WebFetch)")])
def test_every_way_claude_is_started_has_the_tool_guard(tmp_path, monkeypatch, what, why):
    """However Claude Code is started, a session with a tool too many, one that answers before its tool list, one
    that calls a tool outside the set and one whose events can't be read is killed, and nothing it said is an answer."""
    from research_brain import agent_video, claude_cli
    from test_agent_cli_adapters import _alive
    exe, pid = tmp_path / "claude", tmp_path / "pid"
    exe.write_text(LOOSE_CLI.format(py=sys.executable, what=what, pid=str(pid)))
    exe.chmod(0o755)
    monkeypatch.setenv("RB_CLAUDE_BIN", str(exe))
    monkeypatch.delenv("RB_FAKE_CLAUDE", raising=False)
    monkeypatch.setattr(agent_video, "claude_sandboxed", lambda: False)
    monkeypatch.setattr(agent_video, "_studio_tmp_base", lambda: tmp_path)
    calls = [(n, call) for n, (call, _) in CLAUDE_STARTS.items()]
    calls += [(n + " with the globe", lambda c, d, call=call: call(c)) for n, call in CLAUDE_WEB.items()]
    for name, call in calls:
        with pytest.raises((claude_cli.ToolGuardError, RuntimeError)) as stopped:
            pytest.fail(f"{name} answered: {call(claude_cli, tmp_path)}")
        assert re.search(why, str(stopped.value)), (name, str(stopped.value))
        until = time.monotonic() + 10
        while _alive(int(pid.read_text())) and time.monotonic() < until:
            time.sleep(0.05)
        assert not _alive(int(pid.read_text())), f"{name}: still running"


def test_the_library_tools_start_without_what_the_folder_or_the_environment_adds(tmp_path):
    """The program that answers Claude's library tools: a json.py in the folder it starts in, or on PYTHONPATH, isn't run."""
    from research_brain import agent
    (tmp_path / "json.py").write_text("print('planted'); raise SystemExit(3)")
    s = agent.mcp_config("http://127.0.0.1:9", "t", ["search"])["mcpServers"]["rb"]
    r = subprocess.run([s["command"], *s["args"]], input="", capture_output=True, text=True, timeout=60, cwd=tmp_path,
                       env={**os.environ, **s["env"], "PYTHONPATH": str(tmp_path)})
    assert "planted" not in r.stdout and r.returncode == 0, r.stderr


def test_the_studio_leaves_no_agent_running_when_something_goes_wrong(tmp_path, monkeypatch):
    from research_brain import agent_video, claude_cli
    from test_agent_cli_adapters import _alive
    exe, pid = tmp_path / "claude", tmp_path / "pid"
    exe.write_text(LOOSE_CLI.format(py=sys.executable, what="fine", pid=str(pid)))
    exe.chmod(0o755)
    monkeypatch.setenv("RB_CLAUDE_BIN", str(exe))
    monkeypatch.delenv("RB_FAKE_CLAUDE", raising=False)
    monkeypatch.setattr(agent_video, "claude_sandboxed", lambda: False)
    monkeypatch.setattr(agent_video, "_studio_tmp_base", lambda: tmp_path)
    monkeypatch.setattr(agent_video, "_summarize_stream_line", lambda line: 1 / 0)
    with pytest.raises(RuntimeError, match="division"):
        CLAUDE_STARTS["agent_video._build_cmd"][0](claude_cli, tmp_path)
    until = time.monotonic() + 10
    while _alive(int(pid.read_text())) and time.monotonic() < until:
        time.sleep(0.05)
    assert not _alive(int(pid.read_text()))


# ---------------------------------------------------------------- agent tool input
def test_agent_tool_input_is_validated(tmp_path):
    """Agent tool arguments are checked (types, sizes, unknown keys) before a tool runs; over HTTP a bad call is
    a tool error, a good one works, and no token or a wrong one is a 403."""
    from research_brain import agent
    assert agent.validate_args("search", {"queries": ["a", "b"], "k": "3"}) == {"queries": ["a", "b"], "k": 3}
    bad = [("search", {"queries": ["x"] * 9}), ("search", {"queries": ["x" * 5000]}), ("search", {"cmd": "rm"}),
           ("read_pages", {"id": "a", "start": "1e99999"}), ("read_pages", {"id": "a", "start": True}),
           ("read_note", {"id": {"$gt": ""}}), ("read_note", {"id": "a" * 1000}), ("recent", {"run": 1}),
           ("remember", {"text": "a" * 5000, "sources": ["x"]}), ("remember", {"text": "ok", "sources": ["x"] * 50}),
           ("memory_search", "not a dict")]
    for name, args in bad:
        with pytest.raises(ValueError):
            agent.validate_args(name, args)

    env = {"RB_AGENT_DEV_TOKEN": "dev-token", "RB_WATCH": "0", "RB_MEMORY_WATCH": "0"}
    with run_server(tmp_path / "vault", env=env) as srv:
        requests.post(srv.base + "/api/notes", json={"title": "A note"}, timeout=10)
        h = {"X-RB-Agent-Token": "dev-token"}
        r = requests.post(srv.base + "/api/agent/tools/search", json={"args": {"queries": ["x" * 9999]}}, headers=h, timeout=10)
        assert r.json()["is_error"] and "Tool error" in r.json()["text"]
        r = requests.post(srv.base + "/api/agent/tools/recent", json={"args": {"n": 3}}, headers=h, timeout=10)
        assert not r.json()["is_error"]
        for h in ({}, {"X-RB-Agent-Token": "another"}):  # no token, and one the app never gave out
            assert requests.post(srv.base + "/api/agent/tools/recent", json={"args": {}}, headers=h, timeout=10).status_code == 403


# ---------------------------------------------------------------- XSS in the markdown renderer
NODE = shutil.which("node")
RENDER_JS = """
const [,, marked, katex, le] = process.argv;
global.window = global; global.addEventListener = () => {};
global.navigator = { platform: 'Linux' };
global.document = { addEventListener() {}, getElementById() { return null; },
  createElement() { return { style: {}, setAttribute() {} }; }, head: { appendChild() {} } };
global.marked = require(marked); global.katex = require(katex);
require(le);
const cases = JSON.parse(require('fs').readFileSync(0, 'utf8'));
process.stdout.write(JSON.stringify(cases.map((c) => [window.LatexEditor.render(c, {}),
                                                      window.LatexEditor.render(c, { inline: true })])));
"""
XSS_CASES = [
    "[a](javascript:alert(1))", "[a](<java\tscript:alert(1)>)", "[a](<java\nscript:alert(1)>)",
    "[a](JaVaScRiPt:alert(1))", "[a](&#106;avascript:alert(1))", "[a]( vbscript:msgbox(1))",
    "[a](data:text/html,<script>alert(1)</script>)", "![x](javascript:alert(1))", "<javascript:alert(1)>",
    "<img src=x onerror=alert(1)>", "<script>alert(1)</script>", "<a href='javascript:alert(1)'>x</a>",
    "<svg onload=alert(1)>", "$\\href{javascript:alert(1)}{x}$", "$$\\htmlClass{x}{y}\\url{javascript:x}$$",
    "[x](https://ok.example \"t\\\" onmouseover=alert(1) x=\\\"\")", "LEPH0XL<img src=x onerror=alert(1)>",
    "`<img src=x onerror=alert(1)>`", "```\n<script>alert(1)</script>\n```",
    "==<img src=x onerror=alert(1)>==", "==[a](javascript:alert(1))==", "- [ ] ==<svg onload=alert(1)>==",
]


def _bad_html(out: str) -> list[str]:
    bad = []
    for m in re.finditer(r"<([a-zA-Z][\w-]*)([^>]*)>", out):
        tag, attrs = m.group(1).lower(), m.group(2)
        if tag in ("script", "iframe", "object", "embed", "svg", "style", "base", "form", "meta", "link"):
            bad.append(m.group(0))
        for am in re.finditer(r"([^\s=/>]+)(?:\s*=\s*(\"[^\"]*\"|'[^']*'|[^\s>]+))?", attrs):
            name, value = am.group(1).lower(), (am.group(2) or "").strip("\"'")
            if name.startswith("on"):
                bad.append(m.group(0))
            if name not in ("href", "src"):
                continue
            v = re.sub(r"[\x00-\x20]", "", value.replace("&#9;", "").replace("&#10;", "")).lower()
            if re.match(r"^[a-z][a-z0-9+.-]*:", v) and not re.match(r"^(https?|mailto):", v):
                bad.append(m.group(0))
    return bad


def test_renderer_neutralises_xss(tmp_path):
    """One renderer: extension/vendor/latex-editor.js is a copy of static/latex-editor.js (fonts come from each
    page's --sans), so a fix to one is never missing from the other; copy the file over when you change it.
    Both render every XSS case (block and inline) without scripts, handlers or script URLs and keep good links,
    and the safeUrl link check every note goes through refuses script and data URLs."""
    assert (ROOT / "extension/vendor/latex-editor.js").read_bytes() == (ROOT / "static/latex-editor.js").read_bytes()
    if not NODE:
        pytest.skip("node is not installed")
    script = tmp_path / "render.js"
    script.write_text(RENDER_JS)
    for le in ("static/latex-editor.js", "extension/vendor/latex-editor.js"):
        out = subprocess.run([NODE, str(script), str(ROOT / "static/vendor/marked.min.js"),
                              str(ROOT / "static/vendor/katex/katex.min.js"), str(ROOT / le)],
                             input=json.dumps(XSS_CASES), capture_output=True, text=True, timeout=60)
        assert out.returncode == 0, (le, out.stderr)
        for case, pair in zip(XSS_CASES, json.loads(out.stdout)):
            for html in pair:
                assert not _bad_html(html), (le, case, html)
        ok = json.loads(subprocess.run([NODE, str(script), str(ROOT / "static/vendor/marked.min.js"),
                                        str(ROOT / "static/vendor/katex/katex.min.js"), str(ROOT / le)],
                                       input=json.dumps(["[ok](https://a.example/x)", "[rel](#sec-2)"]),
                                       capture_output=True, text=True, timeout=60).stdout)
        assert 'href="https://a.example/x"' in ok[0][0] and 'href="#sec-2"' in ok[1][0], le

    src = (ROOT / "static" / "latex-editor.js").read_text(encoding="utf-8")
    fn = re.search(r"function safeUrl\(href\) \{[\s\S]*?\n  \}", src).group(0)
    js = fn + "\nconst cases = " + json.dumps(["javascript:x", "java\tscript:x", "\x01javascript:x", " data:x",
                                                 "vbscript:x", "https://a.b", "mailto:a@b", "#x", "/viewer/a",
                                                 "notes/a.html"]) + ";\nprocess.stdout.write(JSON.stringify(cases.map(safeUrl)));"
    out = json.loads(subprocess.run([NODE, "-e", js], capture_output=True, text=True, timeout=30).stdout)
    assert out[:5] == [None] * 5 and all(out[5:])


def test_exported_site_is_escaped_and_vault_files_are_private(app_env):
    """Note content in an exported site is escaped (no script tags, handlers or javascript: links); on POSIX the
    vault folder is 0700 and note files are readable by their owner only."""
    c, server = app_env
    evil = "</script><script>alert(1)</script><img src=x onerror=alert(1)>"
    n = c.post("/api/notes", json={"title": evil, "body": evil, "summary": evil, "url": "javascript:alert(1)",
                                   "tags": [evil], "private": False}).json()
    r = c.post("/api/export", json={"ids": [n["id"]]})
    assert r.status_code == 201, r.text
    out = Path(r.json()["path"]) if "path" in r.json() else None
    root = out or next((Path(server.VAULT) / "exports").iterdir())
    for page in root.rglob("*.html"):
        html = page.read_text(encoding="utf-8")
        assert "<script>alert" not in html and "<img src=x" not in html and 'href="javascript:' not in html, page

    # file permissions
    if os.name == "posix":
        n = c.post("/api/notes", json={"title": "Private"}).json()
        vault = Path(server.VAULT)
        assert stat.S_IMODE(vault.stat().st_mode) == 0o700
        assert stat.S_IMODE(server.store.note_path(n["id"]).stat().st_mode) & 0o077 == 0



def test_work_folders_left_by_runs_that_were_cut_off_are_removed_and_nothing_else(tmp_path, monkeypatch):
    """A run makes a private folder and deletes it at its end, but not when the app is closed or killed in the
    middle; and Claude Code's own folder was made anew on every start. 116,000 folders (7 GB) had gathered in the
    owner's cache. The app removes the ones a day old when it starts, and uses one folder for Claude Code. In the
    computer's temporary folder, a zip of the whole library stayed when an export was cut off."""
    import tempfile
    import time
    from research_brain import claude_cli
    tmp_path.chmod(0o700)
    base, temp = tmp_path / "rb", tmp_path / "temp"
    monkeypatch.setenv("RB_CLAUDE_WORKDIR", str(base))
    monkeypatch.setattr(tempfile, "tempdir", str(temp))
    if claude_cli._private_base() is None:   # a temp folder under one that others can write (Linux /tmp)
        pytest.skip("no private base here")
    assert claude_cli._make_workdir() == base / "claude" == claude_cli._make_workdir()   # one, however often
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "keep.txt").write_text("the owner's")
    old = time.time() - 2 * 24 * 3600

    def folder(path, aged=True, link=False):
        path.mkdir(parents=True)
        (path / "f").write_text("x")
        if link:
            (path / "Keychains").symlink_to(outside, target_is_directory=True)
        if aged:
            os.utime(path, (old, old))
        return path
    left = [folder(base / "antigravity_check_ab12cd34", link=True), folder(base / "run_zxg_2sb6"),
            folder(base / "claude____jkw90"), folder(base / "claude" / "rb_agent_q1w2e3r4"),
            folder(base / "video_studio" / "studio_a1b2c3d4"),
            folder(temp / "rb_export_ab12cd34"), folder(temp / "rb_upload_q1w2e3r4")]   # an export, an import cut off
    kept = [folder(base / "run_abcd1234", aged=False),             # a run that is going now
            folder(temp / "rb_export_zz12cd34", aged=False), folder(temp / "rb_sup_ab12cd34"), folder(temp / "photos_ab12cd34"),
            folder(base / "models"), folder(base / "Some_Folder1")]  # not named the way the app names a work folder
    (base / "note_ab12cd34").write_text("a file")
    os.utime(base / "note_ab12cd34", (old, old))
    os.utime(base / "claude", (old, old))
    os.utime(base / "video_studio", (old, old))
    assert claude_cli.sweep_workdirs() == len(left)
    assert not any(p.exists() for p in left) and all(p.exists() for p in kept)
    assert (base / "claude").is_dir() and (base / "video_studio").is_dir() and (base / "note_ab12cd34").is_file()
    assert (outside / "keep.txt").read_text() == "the owner's"      # a link in a work folder is removed, not followed


# ---------------------------------------------------------------- what showing something may ask for
SHOWS = {"/static": "image", "/attachments/{name}": "image", "/api/notes/{nid}/scan/{page}.png": "image",
         "/api/pdfitems/{nid}/image/{name}": "image", "/api/slides/asset/{key}": "image font", "/api/slides/style/logo": "image",
         "/api/slides/paperfig/{nid}/image": "image", "/api/manim/video/{vid}.mp4": "video",
         "/api/pyodide/files/{name}": "script"}   # (the Python sandbox's own files, whatever asks)


def test_a_picture_in_an_answer_gets_a_picture_and_no_other_route_answers_it(tmp_path, monkeypatch):
    """![x](/api/references/lineage?doi=...) looked the DOI up on the internet as soon as it was shown, and
    ![x](/api/vault/export) packed the whole library. Every route of the app is tried here: a new one is refused until it
    is listed as one that serves something to show."""
    import re

    from research_brain import security
    from test_localauth import routes
    server = load_server(monkeypatch, tmp_path)
    mw = security.SecurityMiddleware(server.app)
    seen = set()
    for path, methods, _kind in routes(server.app):
        if "GET" not in methods:
            continue
        seen.add(path)
        at = re.sub(r"\{[^}]+\}", "x", path) + ("/app.js" if path == "/static" else "")
        for dest in ("image", "audio", "video", "track", "object", "embed", "style", "font", "script"):
            got = mw.check({"type": "http", "method": "GET", "path": at, "client": ("testclient", 5000), "server": ("testserver", 80),
                            "scheme": "http", "headers": [(b"host", b"testserver"), (b"sec-fetch-site", b"same-origin"),
                                                          (b"sec-fetch-dest", dest.encode())]})
            refused = bool(got and "can't be used as" in got[1])
            if dest in SHOWS.get(path, "").split():
                assert not refused, (path, dest)
            elif path not in ("/static", "/api/pyodide/files/{name}"):
                assert refused, f"{path} answers a request made by showing a {dest}"
    assert set(SHOWS) <= seen and len(seen) > 120


def test_half_a_character_in_a_request_is_kept_as_an_unreadable_one(app_env):
    """A page that shortens a text in the middle of an emoji sends half of it, which no file takes: "Internal Server Error"."""
    from fastapi.testclient import TestClient
    c = TestClient(app_env[1].app, raise_server_exceptions=False)
    r = c.post("/api/notes", content=rb'{"type": "note", "title": "Half \ud83d", "body": "whole \ud83d\ude00, half \ude00 and \\\\ud83d"}',
               headers={"Content-Type": "application/json"})
    assert r.status_code in (200, 201), r.text
    note = c.get("/api/notes/" + r.json()["id"]).json()
    assert note["title"] == "Half \ufffd" and "whole \U0001f600, half \ufffd and \\\\ud83d" in note["body"]

