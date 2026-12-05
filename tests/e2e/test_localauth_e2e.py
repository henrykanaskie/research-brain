"""The local access token in real browsers (Chromium and WebKit, the engine of the Mac window): a browser that
research brain didn't open is refused; the launcher's one-time address signs it in and the whole app works (pages,
API, the event stream, PDFs); the refused page's button makes the server open the owner's browser; and a phone
that tries to pair over plain http is told what to do instead.

RB_E2E_SHOTS=<dir> saves screenshots of the refused page and the pairing refusal.
"""
from __future__ import annotations

import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path

import pytest

from rb_testserver import run_server

try:
    from playwright.sync_api import expect, sync_playwright
except ImportError:  # pragma: no cover
    pytest.skip("playwright is not installed", allow_module_level=True)

SHOTS = os.environ.get("RB_E2E_SHOTS")
TIMEOUT = 30_000 if os.environ.get("PYTEST_XDIST_WORKER") else 15_000


def shot(page, name):
    if SHOTS:
        Path(SHOTS).mkdir(parents=True, exist_ok=True)
        page.screenshot(path=str(Path(SHOTS) / f"{name}.png"))


@pytest.fixture(scope="module")
def srv(tmp_path_factory):
    """A server whose "default browser" is a script that writes down the address it is asked to open (the standard
    BROWSER variable Python's webbrowser reads): what the server opens when the refused page's button is pressed."""
    tmp = tmp_path_factory.mktemp("la")
    opened = tmp / "opened.txt"
    script = tmp / "browser.py"
    script.write_text("import sys\nopen(sys.argv[1], 'a', encoding='utf-8').write(sys.argv[2] + '\\n')\n", encoding="utf-8")
    browser = f'"{Path(sys.executable).as_posix()}" "{script.as_posix()}" "{opened.as_posix()}" %s'
    with run_server(tmp / "vault", env={"BROWSER": browser, "RB_WATCH": "0", "RB_MEMORY_WATCH": "0"}) as s:
        req = urllib.request.Request(s.base + "/api/notes", method="POST", headers={"Content-Type": "application/json"},
                                     data=json.dumps({"type": "note", "title": "Sheath notes", "body": "Bohm speed."}).encode())
        with urllib.request.urlopen(req, timeout=30) as r:
            s.note = json.load(r)["id"]
        s.opened = opened
        yield s


@pytest.fixture(scope="module", params=["chromium", "webkit"])
def engine(request):
    with sync_playwright() as pw:
        try:
            b = getattr(pw, request.param).launch()
        except Exception as e:  # noqa: BLE001
            pytest.skip(f"no {request.param} for Playwright: {str(e).splitlines()[0]}")
        yield b
        b.close()


def stranger(engine, **kw):
    """A browser research brain never opened: no cookie."""
    c = engine.new_context(viewport={"width": 1100, "height": 760}, **kw)
    c.clear_cookies()
    c.set_default_timeout(TIMEOUT)
    return c


def test_a_browser_is_refused_until_the_launcher_opens_it_then_the_app_works(engine, srv):
    c = stranger(engine)
    p = c.new_page()
    # typed by hand: a short page, no app, no data
    r = p.goto(srv.base + "/")
    assert r.status == 401
    expect(p.locator("h1")).to_have_text("Open research brain from its own window")
    expect(p.locator("#go")).to_be_visible()
    expect(p.locator("#more")).to_contain_text("research-brain link")
    assert p.evaluate("fetch('/api/graph').then(r => r.status)") == 401
    assert p.evaluate("fetch('/api/library').then(r => r.status)") == 401
    assert p.goto(f"{srv.base}/viewer/{srv.note}").status == 401
    shot(p, f"refused-{engine.browser_type.name}")
    # the launcher's one-time address: signed in, and on the page that was asked for
    p.goto(srv.entry_url("/?app=1"))
    p.wait_for_function("window.RB && document.querySelector('#graph, #map, canvas, svg')")
    assert p.url.startswith(srv.base + "/") and "/enter" not in p.url and "t=" not in p.url  # no ticket left in the address
    cookies = [k for k in c.cookies() if k["name"] == f"rb_local_{srv.port}"]
    assert len(cookies) == 1 and cookies[0]["httpOnly"] and cookies[0]["sameSite"] == "Strict"
    assert cookies[0]["value"] != srv.token and 29 * 86400 < cookies[0]["expires"] - __import__("time").time() <= 30 * 86400 + 60
    assert p.evaluate("document.cookie") == ""  # page scripts can't read it
    # the whole app answers: API reads and writes, search, the event stream, a file route
    found = p.evaluate("fetch('/api/search?q=sheath').then(r => r.json())")
    assert any(n["title"] == "Sheath notes" for n in found)
    made = p.evaluate("""fetch('/api/notes', {method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({type: 'note', title: 'Made in the browser', body: 'x'})}).then(r => r.status)""")
    assert made == 201
    assert p.evaluate("""new Promise((ok) => { const es = new EventSource('/api/events');
        es.onopen = () => { es.close(); ok('open'); }; es.onerror = () => { es.close(); ok('error'); }; })""") == "open"
    assert p.evaluate("fetch('/api/search?q=sheath').then(r => r.status)") == 200
    assert p.evaluate("fetch('/pdf/nope').then(r => r.status)") == 404  # reached the route (not refused)
    # the app's own page keeps working after a reload, and the ticket can't be used again by someone else
    p.reload()
    p.wait_for_function("window.RB")
    other = stranger(engine)
    q = other.new_page()
    assert q.goto(srv.entry_url("/").replace("&next=", "0&next=")).status == 401  # a damaged ticket
    used = srv.entry_url("/")
    p.goto(used)
    assert q.goto(used).status == 401                                        # a used ticket
    assert q.evaluate("fetch('/api/graph').then(r => r.status)") == 401
    assert q.goto(srv.base + "/").status == 401
    other.close()
    c.close()


def test_the_refused_pages_button_opens_research_brain_in_the_owners_browser(engine, srv):
    """Pressing the button tells the page nothing; the server asks the owner's default browser (here a script that
    notes the address) to open a one-time address, and that address signs a browser in."""
    import time
    time.sleep(5.2)  # the button works once every few seconds (the other engine's run pressed it just now)
    srv.opened.write_text("", encoding="utf-8")
    c = stranger(engine)
    p = c.new_page()
    p.goto(f"{srv.base}/viewer/{srv.note}")
    expect(p.locator("#go")).to_be_visible()
    with p.expect_response("**/api/local/unlock") as got:
        p.locator("#go").click()
    assert got.value.status == 200 and got.value.json() == {"ok": True}
    expect(p.locator("#msg")).to_contain_text("opened in your default browser")
    assert p.evaluate("fetch('/api/graph').then(r => r.status)") == 401      # this page learned nothing
    deadline = time.monotonic() + 10
    while not srv.opened.read_text(encoding="utf-8").strip() and time.monotonic() < deadline:
        time.sleep(0.1)
    url = srv.opened.read_text(encoding="utf-8").strip()
    assert url.startswith(srv.base + "/enter?t=")
    owner = stranger(engine)
    o = owner.new_page()
    o.goto(url)
    o.wait_for_url(f"{srv.base}/viewer/{srv.note}")                          # the page that was asked for
    assert o.evaluate("fetch('/api/graph').then(r => r.status)") == 200
    # pressed again at once: said in words, no second window
    p.reload()
    p.locator("#go").click()
    expect(p.locator("#msg")).to_contain_text("a moment ago")
    owner.close()
    c.close()


def test_programs_without_the_token_are_refused_and_with_it_answered(srv):
    """curl, a script, another account's program: 401 with what to do; the same request with the token from the
    data folder is answered; liveness answers only that it runs."""
    def get(path, headers=None, token=True):
        req = urllib.request.Request(srv.base + path, headers=headers or {})
        req.rb_no_token = not token
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                return r.status, r.read().decode()
        except urllib.error.HTTPError as e:
            return e.code, e.read().decode()
    code, body = get("/api/search?q=sheath", token=False)
    assert code == 401 and "research-brain link" in json.loads(body)["detail"] and "Sheath" not in body
    assert get("/api/search?q=sheath", {"X-RB-Token": "guess"}, token=False)[0] == 401
    assert get("/api/events", token=False)[0] == 401
    code, body = get("/api/search?q=sheath")
    assert code == 200 and "Sheath notes" in body
    assert json.loads(get("/api/status", token=False)[1]) == {"running": True}
    assert "vault" in json.loads(get("/api/status")[1])
    if os.name == "posix":
        assert (Path(srv.data_dir) / "local-token").stat().st_mode & 0o077 == 0


def test_a_phone_is_told_why_it_cannot_pair_over_plain_http(engine, srv):
    """The pairing page on a phone that came over plain http (through a proxy that isn't https): the refusal in
    words, no cookie, and the same code still pairs it over https."""
    req = urllib.request.Request(srv.base + "/api/pair/start", method="POST", data=b"{}", headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=30) as r:
        code = json.load(r)["code"]
    phone = engine.new_context(viewport={"width": 390, "height": 760}, extra_http_headers={"X-Forwarded-For": "100.101.102.7"})
    phone.clear_cookies()
    phone.set_default_timeout(TIMEOUT)
    p = phone.new_page()
    assert p.goto(srv.base + "/").status == 401
    expect(p.locator("h1")).to_have_text("Pair this device from your computer")
    p.goto(f"{srv.base}/pair?code={code}")
    p.fill("#name", "Plain phone")
    p.locator("#go").click()
    expect(p.locator("#msg")).to_contain_text("Pairing over plain http is refused")
    expect(p.locator("#msg")).to_contain_text("tailscale serve")
    box, view = p.locator("#msg").bounding_box(), p.viewport_size
    assert box["x"] >= 0 and box["x"] + box["width"] <= view["width"] + 1    # the message fits the phone
    shot(p, f"pairing-refused-{engine.browser_type.name}")
    assert not [k for k in phone.cookies() if k["name"] == "rb_device"]
    assert p.evaluate("fetch('/api/graph').then(r => r.status)") == 401
    phone.close()
    # the code was not used up: over https (as `tailscale serve` delivers it) the phone pairs
    secure = engine.new_context(extra_http_headers={"X-Forwarded-For": "100.101.102.7", "X-Forwarded-Proto": "https"})
    secure.clear_cookies()
    r = secure.request.post(srv.base + "/api/pair/claim", data={"code": code, "name": "Secure phone"})
    assert r.status == 201
    cookie = r.headers["set-cookie"]
    assert "Secure" in cookie and "HttpOnly" in cookie and "SameSite=Strict" in cookie and "Max-Age=2592000" in cookie
    secure.close()
