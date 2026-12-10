"""Device pairing for phones and tablets (app/pairing.py, app/mobile_api.py, enforced in app/security.py).

Requests from this computer (loopback peer + loopback Host, or the server's own address) need nothing.
Everything else needs a paired device's token, or gets 401; codes are single use, expire, are rate limited;
revoking locks the device out; paired devices can't reach the computer-only endpoints.
"""
from __future__ import annotations

import json
import time
import urllib.request

import pytest

from rb_app import load_server, purge_app
from rb_testserver import run_server

PHONE = ("100.101.102.7", 51000)
NAME = "my-mac.tail1234.ts.net"


@pytest.fixture()
def env(tmp_path, monkeypatch):
    server = load_server(monkeypatch, tmp_path, RB_DATA_DIR=tmp_path / "data", RB_MEMORY_WATCH="0", RB_WATCH="0",
                         RB_ALLOWED_HOSTS=NAME)
    from fastapi.testclient import TestClient
    laptop = TestClient(server.app)  # in-process client: counts as this computer
    phone = TestClient(server.app, base_url=f"https://{NAME}", client=PHONE)
    other = TestClient(server.app, base_url=f"https://{NAME}", client=("100.101.102.9", 51000))
    yield laptop, phone, other, server
    purge_app()


def pair(laptop, phone, name="Test phone"):
    code = laptop.post("/api/pair/start").json()["code"]
    r = phone.post("/api/pair/claim", json={"code": code, "name": name})
    assert r.status_code == 201, r.text
    return r


def test_unpaired_device_gets_401(env):
    """This computer needs no pairing; an unpaired device gets 401 (a pairing page for documents) for the API,
    the page, the app code and PDFs, while what the pairing page itself needs stays open."""
    laptop, phone, *_ = env
    assert laptop.get("/api/graph").status_code == 200        # this computer: no pairing needed
    r = phone.get("/api/graph")
    assert r.status_code == 401
    assert "Pair this device" in r.json()["detail"]
    page = phone.get("/", headers={"Sec-Fetch-Dest": "document"})
    assert page.status_code == 401
    assert page.headers["content-type"].startswith("text/html")
    assert "Pair this device from your computer" in page.text
    assert phone.get("/static/app.js").status_code == 401     # not even the app code
    assert phone.get("/pdf/x").status_code == 401
    # what the pairing page needs is open
    assert phone.get("/pair").status_code == 200
    assert phone.get("/static/pair.js").status_code == 200
    assert phone.get("/static/icons/icon-192.png").status_code == 200
    assert phone.get("/manifest.webmanifest").status_code == 200


def test_pairing_codes_work_once_are_rate_limited_and_expire(env, monkeypatch):
    """A pairing code pairs one device (a strict HttpOnly cookie, the token stored hashed outside the vault) and
    is refused the second time; too many wrong codes from one client are a 429 even for a good code; and a code
    past its lifetime is refused."""
    laptop, phone, other, server = env
    start = laptop.post("/api/pair/start").json()
    assert start["expires_in"] == 600
    assert any(u["pair_url"].startswith(f"https://{NAME}/pair?code=") for u in start["urls"])
    r = phone.post("/api/pair/claim", json={"code": start["code"], "name": "Pixel"})
    assert r.status_code == 201
    cookie = r.headers["set-cookie"]
    assert "rb_device=" in cookie and "HttpOnly" in cookie and "SameSite=strict" in cookie.replace("Strict", "strict")
    assert "Secure" in cookie and "Max-Age=2592000" in cookie  # https (tailscale serve): Secure, 30 days
    assert phone.get("/api/graph").status_code == 200
    assert phone.get("/api/device").json()["device"]["name"] == "Pixel"
    # the same code again: refused
    r2 = other.post("/api/pair/claim", json={"code": start["code"]})
    assert r2.status_code in (400, 410)
    assert other.get("/api/graph").status_code == 401
    # devices are listed (no hashes) and the token is stored hashed, not in the vault
    devs = laptop.get("/api/devices").json()["devices"]
    assert [d["name"] for d in devs] == ["Pixel"]
    assert "hash" not in devs[0]
    from research_brain import pairing, paths
    raw = json.dumps(paths.load_settings())
    token = phone.cookies.get("rb_device")
    assert token and token not in raw

    # rate limit: a client of its own, so only its failures count against it
    from fastapi.testclient import TestClient
    guesser = TestClient(server.app, base_url=f"https://{NAME}", client=("100.101.102.11", 51000))
    for _ in range(pairing.FAIL_PER_CLIENT):
        assert guesser.post("/api/pair/claim", json={"code": "wrong"}).status_code == 400
    good = laptop.post("/api/pair/start").json()["code"]
    assert guesser.post("/api/pair/claim", json={"code": good}).status_code == 429

    # expiry, on a device that never paired
    late = TestClient(server.app, base_url=f"https://{NAME}", client=("100.101.102.12", 51000))
    code = laptop.post("/api/pair/start").json()["code"]
    real = time.monotonic
    monkeypatch.setattr(pairing.time, "monotonic", lambda: real() + pairing.CODE_TTL + 5)
    r = late.post("/api/pair/claim", json={"code": code})
    assert r.status_code in (400, 410)
    assert late.get("/api/graph").status_code == 401


def test_paired_device_cannot_manage_computer_and_can_be_revoked(env):
    """A paired device can read settings but not pair others, list devices, write auto-exports, switch agents
    or export the vault; revoking it from the computer locks it out, and a device can unpair itself."""
    laptop, phone, *_ = env
    pair(laptop, phone)
    assert phone.get("/api/graph").status_code == 200
    assert phone.post("/api/pair/start").status_code == 403
    assert phone.get("/api/devices").status_code == 403
    assert phone.post("/api/cite/auto-exports", json={"path": "/tmp/x.bib"}).status_code == 403
    assert phone.put("/api/agents/active", json={"id": "claude"}).status_code == 403
    assert phone.get("/api/vault/export").status_code == 403
    assert phone.get("/api/settings").status_code == 200  # reading is fine
    # revoked from the computer
    did = laptop.get("/api/devices").json()["devices"][0]["id"]
    assert laptop.delete(f"/api/devices/{did}").status_code == 200
    assert phone.get("/api/graph").status_code == 401
    assert laptop.get("/api/devices").json()["devices"] == []
    # the phone can unpair itself
    pair(laptop, phone)
    assert phone.post("/api/device/forget").status_code == 200
    assert laptop.get("/api/devices").json()["devices"] == []


def test_phone_photo_capture_and_shortcut_token(env):
    """A paired phone uploads a photo as a note with its attachment (PNG only, content checked); a Shortcut token
    lets a device clip with a Bearer header, a wrong token is a 401, and the token can't make more tokens."""
    laptop, phone, other, _ = env
    pair(laptop, phone)
    png = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64
    r = phone.post("/api/capture/photo?title=Whiteboard%20equation", content=png, headers={"Content-Type": "image/png"})
    assert r.status_code == 201, r.text
    d = r.json()
    note = phone.get(f"/api/notes/{d['id']}").json()
    assert d["attachment"] in note["body"] and note["title"] == "Whiteboard equation"
    assert phone.get(d["attachment"]).content == png
    assert phone.post("/api/capture/photo", content=b"<svg/>", headers={"Content-Type": "image/png"}).status_code == 415
    assert phone.post("/api/capture/photo", content=png, headers={"Content-Type": "text/plain"}).status_code == 415
    assert laptop.get("/attachments/..%2Fnotes").status_code == 404

    r = laptop.post("/api/devices/token", json={"name": "iOS Shortcut"})
    assert r.status_code == 201
    tok = r.json()["token"]
    body = {"quote": "Bohm criterion", "url": "", "page_title": "Phone inbox", "note": ""}
    assert other.post("/api/clip", json=body).status_code == 401
    ok = other.post("/api/clip", json=body, headers={"Authorization": f"Bearer {tok}"})
    assert ok.status_code == 201, ok.text
    assert other.post("/api/clip", json=body, headers={"Authorization": "Bearer nope"}).status_code == 401
    assert phone.post("/api/devices/token", json={}, headers={"Authorization": f"Bearer {tok}"}).status_code == 403


def test_what_counts_as_this_computer(tmp_path):
    """is_local: a loopback peer with a loopback Host, or the server's own address, is this computer; a ts.net
    Host or proxy headers are not. On a real socket loopback works unpaired, and the same socket with a proxy's
    Host and headers needs pairing."""
    from research_brain.pairing import is_local
    loop = {"client": ("127.0.0.1", 1), "server": ("127.0.0.1", 8765)}
    assert is_local(loop, {"host": "127.0.0.1:8765"})
    assert is_local(loop, {"host": "localhost:8765"})
    # tailscale serve: loopback peer, but the ts.net Host and proxy headers -> not this computer
    assert not is_local(loop, {"host": NAME})
    assert not is_local(loop, {"host": "127.0.0.1:8765", "x-forwarded-for": "100.1.2.3"})
    assert not is_local(loop, {"host": "127.0.0.1:8765", "tailscale-user-login": "me@example.com"})
    # a browser on the laptop opening its own Tailscale address (RB_HOST=100.x)
    own = {"client": ("100.64.0.1", 2), "server": ("100.64.0.1", 8765)}
    assert is_local(own, {"host": "100.64.0.1:8765"})
    assert not is_local({"client": ("100.64.0.2", 2), "server": ("100.64.0.1", 8765)}, {"host": "100.64.0.1:8765"})
    assert not is_local({"client": ("0.0.0.0", 2), "server": ("0.0.0.0", 8765)}, {"host": "x"})

    vault = tmp_path / "vault"
    with run_server(vault, env={"RB_ALLOWED_HOSTS": NAME, "RB_WATCH": "0", "RB_MEMORY_WATCH": "0"}) as srv:
        with urllib.request.urlopen(srv.base + "/api/graph", timeout=10) as r:
            assert r.status == 200
        req = urllib.request.Request(srv.base + "/api/graph", headers={"Host": NAME, "X-Forwarded-For": "100.9.9.9"})
        with pytest.raises(urllib.error.HTTPError) as e:
            urllib.request.urlopen(req, timeout=10)
        assert e.value.code == 401
        req = urllib.request.Request(srv.base + "/api/pair/start", method="POST", headers={"Host": NAME, "X-Forwarded-For": "100.9.9.9"})
        with pytest.raises(urllib.error.HTTPError) as e:
            urllib.request.urlopen(req, timeout=10)
        assert e.value.code == 401


def test_qr_encoder_decodes(tmp_path):
    """static/vendor/qr.js (the offline QR encoder) produces codes a standard decoder reads."""
    import shutil
    import subprocess
    cv2 = pytest.importorskip("cv2")
    np = pytest.importorskip("numpy")
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    from pathlib import Path
    qr = Path(__file__).resolve().parents[1] / "static" / "vendor" / "qr.js"
    texts = ["https://my-mac.tail1234.ts.net/pair?code=Ab3_dEf-ghIJklMNopQRst", "http://100.101.102.103:8765/pair?code=x", "x" * 200]
    js = ("const Q=require(process.argv[1]);console.log(JSON.stringify(process.argv.slice(2).map(t=>{const q=Q.encode(t);"
          "const r=[];for(let y=0;y<q.size;y++){let s='';for(let x=0;x<q.size;x++)s+=q.get(x,y)?'1':'0';r.push(s)}return r})))")
    out = json.loads(subprocess.run([node, "-e", js, str(qr), *texts], capture_output=True, text=True, check=True).stdout)
    for text, rows in zip(texts, out):
        n, q, s = len(rows), 4, 6
        img = np.full(((n + 2 * q) * s, (n + 2 * q) * s), 255, np.uint8)
        for y, row in enumerate(rows):
            for x, c in enumerate(row):
                if c == "1":
                    img[(y + q) * s:(y + q + 1) * s, (x + q) * s:(x + q + 1) * s] = 0
        got, _, _ = cv2.QRCodeDetector().detectAndDecode(img)
        assert got == text


# ---------------------------------------------------------------- https only, and 30 days from the last use
def test_pairing_is_refused_over_plain_http_and_allowed_over_https(env):
    """A phone can't pair over plain http across a network: 403 with what to do instead, and the code is not used
    up, so it still works at the https address. https directly, or through `tailscale serve` (a loopback peer that
    says X-Forwarded-Proto: https), pairs with a Secure cookie; the header counts for nothing from elsewhere; a
    connection that never left this computer may pair (tests), without Secure."""
    laptop, phone, other, server = env
    from fastapi.testclient import TestClient
    start = laptop.post("/api/pair/start").json()
    assert {u["url"]: u["secure"] for u in start["urls"]} == {f"https://{NAME}": True, f"http://{NAME}:8765": False}
    plain = TestClient(server.app, base_url=f"http://{NAME}", client=PHONE)
    r = plain.post("/api/pair/claim", json={"code": start["code"], "name": "Plain"})
    assert r.status_code == 403 and "set-cookie" not in r.headers
    assert "plain http is refused" in r.json()["detail"] and "tailscale serve" in r.json()["detail"]
    # claiming to be https doesn't help from another machine
    r = plain.post("/api/pair/claim", json={"code": start["code"]}, headers={"X-Forwarded-Proto": "https"})
    assert r.status_code == 403
    # a plain-http proxy on this computer is still plain http
    proxied = TestClient(server.app, base_url=f"http://{NAME}", client=("127.0.0.1", 50001))
    r = proxied.post("/api/pair/claim", json={"code": start["code"]}, headers={"X-Forwarded-For": "100.101.102.7"})
    assert r.status_code == 403
    assert laptop.get("/api/devices").json()["devices"] == []
    # the same code, over https through tailscale serve: paired, Secure
    r = proxied.post("/api/pair/claim", json={"code": start["code"], "name": "Served"},
                     headers={"X-Forwarded-For": "100.101.102.7", "X-Forwarded-Proto": "https"})
    assert r.status_code == 201, r.text
    c = r.headers["set-cookie"]
    assert "Secure" in c and "HttpOnly" in c and "SameSite=Strict" in c and "Max-Age=2592000" in c and "Path=/" in c
    # https directly
    r = pair(laptop, phone, "Direct")
    assert "Secure" in r.headers["set-cookie"]
    # never left this computer (no proxy in front): may pair, and the cookie can't be Secure over http
    here = TestClient(server.app, base_url=f"http://{NAME}", client=("127.0.0.1", 50002))
    code = laptop.post("/api/pair/start").json()["code"]
    r = here.post("/api/pair/claim", json={"code": code, "name": "Loopback"})
    assert r.status_code == 201 and "Secure" not in r.headers["set-cookie"]
    assert [d["name"] for d in laptop.get("/api/devices").json()["devices"]] == ["Served", "Direct", "Loopback"]


def test_a_phones_cookie_lasts_30_days_from_its_last_use(env):
    """The cookie is sent again with a new 30 days while the phone uses the app over https (about hourly, not on
    every request); a phone not seen for 30 days is forgotten whatever its cookie says; a phone paired before, on
    plain http, keeps working but gets no new cookie there; a Shortcut token doesn't age."""
    laptop, phone, other, server = env
    import datetime as dt
    from fastapi.testclient import TestClient
    from research_brain import pairing, paths
    pair(laptop, phone, "Pixel")
    token = phone.cookies.get("rb_device")
    pairing._renewed.clear()
    r = phone.get("/api/graph")
    c = r.headers["set-cookie"]
    assert r.status_code == 200 and c.startswith(f"rb_device={token};")
    assert "Max-Age=2592000" in c and "Secure" in c and "HttpOnly" in c and "SameSite=Strict" in c
    assert "set-cookie" not in phone.get("/api/graph").headers            # not again within the hour
    real = time.monotonic
    pairing.time.monotonic = lambda: real() + pairing.RENEW_EVERY + 5
    try:
        assert "Max-Age=2592000" in phone.get("/api/graph").headers["set-cookie"]
    finally:
        pairing.time.monotonic = real
    # the same phone over plain http (paired before this rule): still let in, no cookie sent in the clear
    pairing._renewed.clear()
    old = TestClient(server.app, base_url=f"http://{NAME}", client=PHONE)
    r = old.get("/api/graph", headers={"Cookie": f"rb_device={token}"})
    assert r.status_code == 200 and "set-cookie" not in r.headers
    # a Shortcut token made long ago still works; a phone last seen 31 days ago doesn't
    tok = laptop.post("/api/devices/token", json={"name": "Shortcut"}).json()["token"]
    long_ago = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=31)).replace(microsecond=0).isoformat()
    devs = paths.load_settings()["paired_devices"]
    for d in devs:
        d["created"] = long_ago
        d["last_seen"] = long_ago if d["name"] == "Pixel" else d["last_seen"]
    paths.save_settings({"paired_devices": devs})
    assert other.get("/api/graph", headers={"Authorization": f"Bearer {tok}"}).status_code == 200
    assert phone.get("/api/graph").status_code == 401
    assert [d["name"] for d in laptop.get("/api/devices").json()["devices"]] == ["Shortcut"]
    # 29 days is still fine
    pair(laptop, phone, "Pixel again")
    recent = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=29)).replace(microsecond=0).isoformat()
    devs = paths.load_settings()["paired_devices"]
    for d in devs:
        if d["name"] == "Pixel again":
            d["last_seen"] = recent
    paths.save_settings({"paired_devices": devs})
    assert phone.get("/api/graph").status_code == 200
