"""Text recognition for scanned PDFs, in the page (static/ocr.js, app/ocr_api.py), with the stand-in recogniser:
the Settings control, "Recognise text" on a scanned paper's page (progress, then the recognised-text marker with
the low-confidence page), the offer when a scan is added, and what a computer with no recogniser shows.

Run:  python -m pytest -q tests/e2e/test_ocr_e2e.py        (RB_E2E_SHOTS=<folder> keeps screenshots)
"""
from __future__ import annotations

import json
import os
import sys
import time
import urllib.request
from pathlib import Path

import pytest

pytest.importorskip("playwright.sync_api")
pytest.importorskip("reportlab")
from playwright.sync_api import expect, sync_playwright  # noqa: E402

from rb_testserver import run_server  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from ocr_fixture import LEFT, RIGHT, TITLE, make_scanned_pdf  # noqa: E402

ENGINES = ["chromium", "webkit"]
SHOTS = os.environ.get("RB_E2E_SHOTS")
PAGE1 = TITLE + "\n" + LEFT + "\n" + RIGHT
PAGE2 = "Section two describes the vacuum chamber and the turbomolecular pumps that keep the base pressure low."


def _call(base, method, path, body=None):
    req = urllib.request.Request(base + path, method=method, data=None if body is None else json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.load(r)


def _paper(srv, root: Path, name: str, title: str) -> str:
    """A paper with a scanned PDF attached (through the API; the page then opens it)."""
    import requests
    nid = _call(srv.base, "POST", "/api/notes", {"type": "paper", "title": title, "abstract": "A scanned paper."})["id"]
    pdf = make_scanned_pdf(root / name)
    r = requests.post(srv.base + f"/api/notes/{nid}/pdf", files={"file": (name, pdf.read_bytes(), "application/pdf")},
                      headers=srv.headers(), timeout=60)
    assert r.ok, r.text
    return nid


@pytest.fixture(scope="module")
def srv(tmp_path_factory):
    root = tmp_path_factory.mktemp("ocr")
    spec = root / "fake-ocr.json"
    spec.write_text(json.dumps({"pages": {"1": {"text": PAGE1, "conf": 0.97}, "2": {"text": PAGE2, "conf": 0.41}}, "delay": 0.7}))
    with run_server(root / "vault", env={"RB_WATCH": "0", "RB_CITES_ON_IMPORT": "0", "RB_OCR_ENGINE": "fake",
                                         "RB_OCR_FAKE": str(spec)}) as s:
        s.root = root
        yield s


@pytest.fixture()
def slow_second_page(srv):
    """Page 2 takes until it is stopped: with 0.7 s for it, a busy machine finished it before Stop was clicked."""
    spec = srv.root / "fake-ocr.json"
    was = spec.read_text()
    slow = json.loads(was)
    slow["pages"]["2"]["delay"] = 600
    spec.write_text(json.dumps(slow))
    yield
    for nid in _call(srv.base, "GET", "/api/ocr")["running"]:  # (a test that failed before its Stop)
        _call(srv.base, "DELETE", f"/api/ocr/paper/{nid}")
    spec.write_text(was)


@pytest.fixture(scope="module")
def bare(tmp_path_factory):
    """A computer with no recogniser."""
    root = tmp_path_factory.mktemp("ocr-none")
    with run_server(root / "vault", env={"RB_WATCH": "0", "RB_CITES_ON_IMPORT": "0", "RB_OCR_ENGINE": "none"}) as s:
        s.root = root
        yield s


def _open(pw, engine, srv):
    try:
        b = getattr(pw, engine).launch()
    except Exception as e:  # noqa: BLE001
        pytest.skip(f"no {engine} for Playwright: {str(e).splitlines()[0]}")
    page = b.new_context(viewport={"width": 1400, "height": 900}, service_workers="block").new_page()
    page.errors = []
    page.on("pageerror", lambda e: page.errors.append(str(e)))
    page.goto(srv.base + "/")
    page.wait_for_function("!!(window.__rb && window.__rb.openNote && window.__rbOcr && window.__rbSettings)", timeout=30000)
    return b, page


def _shot(page, name):
    if SHOTS:
        os.makedirs(SHOTS, exist_ok=True)
        page.screenshot(path=f"{SHOTS}/{name}.png")


def _clean(text: str):
    assert "\u2014" not in text and "\u2013" not in text and "topic" not in text.lower(), text


@pytest.mark.parametrize("engine", ENGINES)
def test_a_late_answer_to_an_earlier_change_does_not_undo_the_switch_you_just_pressed(srv, engine):
    """Saving the languages and pressing the switch right after: the answer to the first save (which still says "on")
    arrives after the press and must not put the switch back. (A slow runner showed this: the switch looked unpressed.)"""
    with sync_playwright() as pw:
        b, page = _open(pw, engine, srv)
        page.evaluate("window.__rbSettings.open('scans')")
        sec = page.locator("#ls-ocr")
        sw = sec.locator("#ocr-auto")
        expect(sec.locator("#ocr-state")).to_contain_text("Off")
        sw.check()
        expect(sec.locator("#ocr-state")).to_contain_text("On")
        held = []

        def slow(route):
            if route.request.method == "PUT" and "languages" in (route.request.post_data or ""):
                held.append((route, route.fetch()))  # saved now (it says "on"); the page hears of it after the press
            else:
                route.continue_()
        page.route("**/api/ocr", slow)
        sec.locator("#ocr-langs").fill("fr")
        sec.locator("#ocr-langs").press("Enter")
        for _ in range(100):
            if held:
                break
            page.wait_for_timeout(50)
        assert held, "the languages were not saved on Enter"
        sw.uncheck()
        expect(sec.locator("#ocr-state")).to_contain_text("Off")
        for route, answer in held:
            route.fulfill(response=answer)
        page.wait_for_timeout(600)
        assert not sw.is_checked(), "the late answer to the languages' save switched it back on"
        expect(sec.locator("#ocr-state")).to_contain_text("Off")
        page.unroute("**/api/ocr")
        st = _call(srv.base, "GET", "/api/ocr")
        assert st["auto"] is False and st["languages"] == ["fr"], st
        _call(srv.base, "PUT", "/api/ocr", {"languages": []})
        assert not page.errors, page.errors
        b.close()


@pytest.mark.parametrize("engine", ENGINES)
def test_settings_has_the_switch_off_until_you_turn_it_on(srv, engine):
    with sync_playwright() as pw:
        b, page = _open(pw, engine, srv)
        page.evaluate("window.__rbSettings.open('scans')")
        sec = page.locator("#ls-ocr")
        expect(sec).to_be_visible()
        expect(sec.locator(".ls-check")).to_contain_text("Recognise text in scanned PDFs on this computer")
        sw = sec.locator("#ocr-auto")
        expect(sec.locator("#ocr-state")).to_contain_text("Off")
        assert not sw.is_checked() and sw.is_enabled()
        expect(sec.locator("#ocr-how")).to_contain_text("Done by")
        _clean(sec.inner_text())
        _shot(page, f"ocr-settings-off-{engine}")
        sw.check()
        expect(sec.locator("#ocr-state")).to_contain_text("On")
        assert _call(srv.base, "GET", "/api/ocr")["auto"] is True
        sec.locator("#ocr-langs").fill("en, de")
        sec.locator("#ocr-langs").press("Enter")
        sec.locator("#ocr-langs").blur()
        for _ in range(50):
            if _call(srv.base, "GET", "/api/ocr")["languages"] == ["en", "de"]:
                break
            time.sleep(0.1)
        assert _call(srv.base, "GET", "/api/ocr")["languages"] == ["en", "de"]
        _shot(page, f"ocr-settings-on-{engine}")
        sw.uncheck()
        expect(sec.locator("#ocr-state")).to_contain_text("Off")
        assert _call(srv.base, "PUT", "/api/ocr", {"languages": []})["auto"] is False
        assert not page.errors, page.errors
        b.close()


@pytest.mark.parametrize("engine", ENGINES)
def test_a_scanned_paper_offers_recognise_text_and_then_says_what_was_recognised(srv, engine):
    nid = _paper(srv, srv.root, f"scan-{engine}.pdf", f"Bench scan for {engine}")
    with sync_playwright() as pw:
        b, page = _open(pw, engine, srv)
        page.evaluate("(id) => window.__rb.openNote(id)", nid)
        line = page.locator("#ocr-line")
        expect(line).to_be_visible()
        expect(line).to_contain_text("This PDF is a scan: its pages have no text")
        start = line.locator("[data-act=ocr-start]")
        expect(start).to_have_text("Recognise text")
        assert "nothing is sent" in start.get_attribute("title")
        _clean(line.inner_text())
        _shot(page, f"ocr-paper-scan-{engine}")
        start.click()
        expect(line).to_contain_text("Recognising text on this computer")
        expect(line.locator("[data-act=ocr-stop]")).to_be_visible()
        expect(line.locator("progress")).to_be_visible()
        _shot(page, f"ocr-paper-running-{engine}")
        expect(page.locator("#ocr-line")).to_contain_text("Recognised text.", timeout=30000)
        line = page.locator("#ocr-line")
        expect(line).to_contain_text("pp. 1 to 2")
        expect(line).to_contain_text("may contain errors")
        expect(line.locator(".ocr-low")).to_have_text("Low confidence: p. 2.")
        expect(line.locator("[data-act=ocr-start]")).to_have_count(0)      # nothing left to recognise
        _clean(line.inner_text())
        # the note changed, so its page is drawn again (static/live.js): the line is there from the first moment of
        # the new page, not hidden until the server answers again (it went away and came back, and Windows caught it)
        assert page.evaluate("async () => { await window.__rb.reloadCur(); const l = document.querySelector('#ocr-line'); return !l.hidden && l.textContent.includes('Recognised text.'); }")
        # measured in the page, in one step: the page may be drawn again between finding the line and measuring it
        left, right = page.evaluate("() => { const b = document.querySelector('#ocr-line').getBoundingClientRect(); return [b.left, b.right]; }")
        assert 0 <= left < right <= 1400
        _shot(page, f"ocr-paper-recognised-{engine}")
        st = _call(srv.base, "GET", f"/api/ocr/paper/{nid}")
        assert st["recognised"] == [1, 2] and st["low"] == [2]
        assert _call(srv.base, "GET", f"/api/notes/{nid}")["has_text"]
        assert not page.errors, page.errors
        b.close()


@pytest.mark.parametrize("engine", ENGINES)
def test_stop_keeps_the_pages_read_and_offers_the_rest(srv, slow_second_page, engine):
    nid = _paper(srv, srv.root, f"stop-{engine}.pdf", f"Stopped scan for {engine}")
    with sync_playwright() as pw:
        b, page = _open(pw, engine, srv)
        page.evaluate("(id) => window.__rb.openNote(id)", nid)
        line = page.locator("#ocr-line")
        line.locator("[data-act=ocr-start]").click()
        for _ in range(100):
            if (_call(srv.base, "GET", f"/api/ocr/paper/{nid}")["job"] or {}).get("done", 0) >= 1:
                break
            time.sleep(0.05)
        page.locator("#ocr-line [data-act=ocr-stop]").click()
        expect(page.locator("#ocr-line [data-act=ocr-start]")).to_have_text("Recognise the rest", timeout=15000)
        expect(page.locator("#ocr-line")).to_contain_text("The text of p. 1 was read")
        expect(page.locator("#ocr-line")).to_contain_text("One page still has no text")
        assert _call(srv.base, "GET", f"/api/ocr/paper/{nid}")["missing"] == [2]
        assert not page.errors, page.errors
        b.close()


@pytest.mark.parametrize("engine", ENGINES)
def test_a_page_the_recogniser_refused_can_be_tried_again(srv, engine):
    """The recogniser can fail on a page it reads a moment later (macOS, on a busy computer). The line says what went
    wrong and that you can try again, and trying again reads the rest."""
    spec = srv.root / "fake-ocr.json"
    was = spec.read_text()
    bad = json.loads(was)
    bad["pages"]["2"] = {"error": "macOS could not read this page"}
    spec.write_text(json.dumps(bad))
    try:
        nid = _paper(srv, srv.root, f"refused-{engine}.pdf", f"Refused scan for {engine}")
        with sync_playwright() as pw:
            b, page = _open(pw, engine, srv)
            page.evaluate("(id) => window.__rb.openNote(id)", nid)
            page.locator("#ocr-line [data-act=ocr-start]").click()
            line = page.locator("#ocr-line")
            expect(line).to_contain_text("It stopped: macOS could not read this page. You can try again.", timeout=30000)
            expect(line).to_contain_text("The text of p. 1 was read")
            spec.write_text(was)
            page.locator("#ocr-line [data-act=ocr-start]", has_text="Recognise the rest").click()
            expect(line).to_contain_text("pp. 1 to 2", timeout=30000)
            expect(line).not_to_contain_text("It stopped")
            assert not page.errors, page.errors
            b.close()
    finally:
        spec.write_text(was)


@pytest.mark.parametrize("engine", ENGINES)
def test_stop_pressed_as_the_progress_changes_still_stops(srv, slow_second_page, engine):
    """The line is drawn again every 700 ms while pages are read. Drawn again between the press and the release of
    a click on Stop, it took the pressed button away, and the click was lost."""
    nid = _paper(srv, srv.root, f"press-{engine}.pdf", f"Pressed scan for {engine}")
    with sync_playwright() as pw:
        b, page = _open(pw, engine, srv)
        page.evaluate("(id) => window.__rb.openNote(id)", nid)
        page.locator("#ocr-line [data-act=ocr-start]").click()
        expect(page.locator("#ocr-line")).to_contain_text("Page 2 of 2", timeout=30000)
        page.wait_for_load_state("networkidle")  # (its page drawn again with the text of page 1)
        page.locator("#ocr-line [data-act=ocr-stop]").hover()
        page.mouse.down()
        page.wait_for_timeout(2000)  # an answer comes while the button is down (one that has just come is held till it is up, and no other)
        page.mouse.up()
        expect(page.locator("#ocr-line [data-act=ocr-start]")).to_have_text("Recognise the rest", timeout=15000)
        assert _call(srv.base, "GET", f"/api/ocr/paper/{nid}")["missing"] == [2]
        assert not page.errors, page.errors
        b.close()


@pytest.mark.parametrize("engine", ENGINES)
def test_the_progress_goes_on_after_an_answer_that_failed(srv, slow_second_page, engine):
    nid = _paper(srv, srv.root, f"blip-{engine}.pdf", f"Interrupted scan for {engine}")
    with sync_playwright() as pw:
        b, page = _open(pw, engine, srv)
        page.evaluate("(id) => window.__rb.openNote(id)", nid)
        page.locator("#ocr-line [data-act=ocr-start]").click()
        expect(page.locator("#ocr-line")).to_contain_text("Page 2 of 2", timeout=30000)
        url = f"**/api/ocr/paper/{nid}"
        with page.expect_event("requestfailed", lambda r: r.url.endswith(nid)):
            page.route(url, lambda r: r.abort())
        with page.expect_response(lambda r: r.url.endswith(f"/api/ocr/paper/{nid}"), timeout=10000):  # it asks again
            page.unroute(url)
        page.locator("#ocr-line [data-act=ocr-stop]").click()
        expect(page.locator("#ocr-line [data-act=ocr-start]")).to_have_text("Recognise the rest", timeout=15000)
        b.close()


@pytest.mark.parametrize("engine", ENGINES)
def test_a_button_pressed_as_the_papers_page_is_drawn_again_still_works(srv, engine):
    """The whole page of a paper is drawn again when the paper changed (its text was recognised). The same as Stop
    above, for every button on it."""
    nid = _paper(srv, srv.root, f"redraw-{engine}.pdf", f"Redrawn paper for {engine}")
    with sync_playwright() as pw:
        b, page = _open(pw, engine, srv)
        page.evaluate("(id) => window.__rb.openNote(id)", nid)
        ask = page.get_by_role("button", name="Ask about this paper")
        expect(ask).to_be_visible()
        page.wait_for_load_state("networkidle")
        ask.hover()
        page.mouse.down()
        with page.expect_response(lambda r: r.url.endswith(f"/api/notes/{nid}")):
            page.evaluate("() => { window.__rb.reloadCur(); }")
        page.wait_for_timeout(300)  # the page has the answer, the button is still down
        page.mouse.up()
        page.wait_for_function("(id) => window.__rb.chatKey() === 'paper-' + id", arg=nid, timeout=5000)
        assert not page.errors, page.errors
        b.close()


@pytest.mark.parametrize("engine", ENGINES)
def test_adding_a_scan_offers_to_recognise_it(srv, engine):
    pdf = make_scanned_pdf(srv.root / f"dropped-{engine}.pdf", pages=2 if engine == "chromium" else 3)
    with sync_playwright() as pw:
        b, page = _open(pw, engine, srv)
        page.locator("#pdf-input").set_input_files(str(pdf))
        toast = page.locator("#toasts .toast", has_text="is a scan with no text")
        expect(toast).to_be_visible(timeout=30000)
        expect(toast).to_contain_text("Recognise its text on this computer?")
        _clean(toast.inner_text())
        _shot(page, f"ocr-import-offer-{engine}")
        # the paper is opened after the library has been read again, the offer is made as soon as the server has
        # said it is a scan: on a slow machine the offer was there first, and no paper was open yet (None here)
        page.wait_for_function("!!(window.__rb.S.cur && window.__rb.S.cur.id)", timeout=30000)
        nid = page.evaluate("window.__rb.S.cur && window.__rb.S.cur.id")
        toast.locator("button", has_text="Recognise text").click()
        assert nid
        for _ in range(300):
            st = _call(srv.base, "GET", f"/api/ocr/paper/{nid}")
            if st["job"] and st["job"]["state"] == "done":
                break
            time.sleep(0.1)
        assert st["job"]["state"] == "done" and st["missing"] == [] and st["recognised"][:2] == [1, 2]
        expect(page.locator("#ocr-line")).to_contain_text("Recognised text.", timeout=15000)
        assert not page.errors, page.errors
        b.close()


@pytest.mark.parametrize("engine", ENGINES)
def test_with_the_setting_on_a_scan_is_recognised_as_it_is_added(srv, engine):
    pdf = make_scanned_pdf(srv.root / f"auto-{engine}.pdf", pages=4 if engine == "chromium" else 5)
    _call(srv.base, "PUT", "/api/ocr", {"auto": True})
    try:
        with sync_playwright() as pw:
            b, page = _open(pw, engine, srv)
            page.locator("#pdf-input").set_input_files(str(pdf))
            toast = page.locator("#toasts .toast", has_text="its text is being recognised on this computer")
            expect(toast).to_be_visible(timeout=30000)
            expect(page.locator("#toasts .toast", has_text="Recognise its text")).to_have_count(0)
            expect(page.locator("#ocr-line")).to_contain_text("Recognised text.", timeout=40000)
            assert not page.errors, page.errors
            b.close()
    finally:
        _call(srv.base, "PUT", "/api/ocr", {"auto": False})


@pytest.mark.parametrize("engine", ENGINES)
def test_a_computer_with_no_recogniser_says_so_and_offers_nothing(bare, engine):
    nid = _paper(bare, bare.root, f"scan-{engine}.pdf", f"Scan nobody can read {engine}")
    with sync_playwright() as pw:
        b, page = _open(pw, engine, bare)
        page.evaluate("window.__rbSettings.open('scans')")
        sec = page.locator("#ls-ocr")
        expect(sec.locator("#ocr-state")).to_have_text("Not available.")
        assert sec.locator("#ocr-auto").is_disabled() and not sec.locator("#ocr-auto").is_checked()
        expect(sec.locator("#ocr-how")).not_to_be_empty()
        expect(sec.locator(".ocr-langs")).to_be_hidden()
        _shot(page, f"ocr-settings-none-{engine}")
        page.keyboard.press("Escape")
        page.evaluate("(id) => window.__rb.openNote(id)", nid)
        line = page.locator("#ocr-line")
        expect(line).to_contain_text("This PDF is a scan")
        expect(line.locator("button")).to_have_count(0)
        page.locator("#pdf-input").set_input_files(str(make_scanned_pdf(bare.root / f"dropped-{engine}.pdf", pages=3)))
        expect(page.locator("#toasts .toast", has_text="Added")).to_be_visible(timeout=30000)
        page.wait_for_timeout(800)
        expect(page.locator("#toasts .toast", has_text="scan")).to_have_count(0)
        assert not page.errors, page.errors
        b.close()
