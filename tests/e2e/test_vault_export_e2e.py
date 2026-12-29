"""Exporting the library from Library settings, as the page does it (static/settings.js; app/vaultcrypt.py).

The export dialog says what the file holds and who can read it, and offers an optional passphrase typed twice:
two different ones are refused in the dialog, Esc cancels, Enter confirms. With a passphrase the download is an
encrypted file (.rbvault); importing it asks for the passphrase, says so when it is wrong and asks again, and then
works. Without one the download is the plain zip, as before. The passphrase is never in an address.
Chromium and WebKit (the Mac window's engine).

Run:  python -m pytest -q tests/e2e/test_vault_export_e2e.py   (RB_E2E_SHOTS=<dir> saves screenshots)
"""
from __future__ import annotations

import json
import os
import urllib.request
import zipfile

import pytest

pytest.importorskip("playwright.sync_api")
from playwright.sync_api import expect, sync_playwright  # noqa: E402

from rb_testserver import run_server  # noqa: E402

ENGINES = ["chromium", "webkit"]
SHOTS = os.environ.get("RB_E2E_SHOTS")
PASS = "plasma sheath 42 é"
MAGIC = b"RBVAULT\x00"
IMPORT_WAIT = 90000  # ms: one import of the encrypted file, key derivation included, on a very busy computer


@pytest.fixture(scope="module")
def srv(tmp_path_factory):
    vault = tmp_path_factory.mktemp("vaultexport") / "vault"
    with run_server(vault, env={"RB_WATCH": "0", "RB_CITES_ON_IMPORT": "0"}) as s:
        req = urllib.request.Request(s.base + "/api/notes", method="POST", headers={"Content-Type": "application/json"},
                                     data=json.dumps({"title": "Sheath idea", "type": "note",
                                                      "body": "The sheath forms at the wall."}).encode())
        urllib.request.urlopen(req, timeout=30).read()
        yield s


def _shot(page, name):
    if SHOTS:
        os.makedirs(SHOTS, exist_ok=True)
        page.screenshot(path=f"{SHOTS}/{name}.png")


def _press(button):
    """Press a button far down in Library settings. Not a pointer click: the card scrolls inside a fixed layer with
    a sticky footer, and WebKit under Playwright keeps finding the footer or the page under the pointer instead.
    The dialogs this file is about are driven with the real keyboard and pointer."""
    button.evaluate("""(e) => { const c = e.closest('.modal-card'); const r = e.getBoundingClientRect(), k = c.getBoundingClientRect();
      c.scrollTop += r.top - k.top - c.clientHeight / 2; e.focus(); e.click(); }""")


def _profiles(srv):
    return {p["name"]: p for p in json.load(urllib.request.urlopen(srv.base + "/api/profiles"))["profiles"]}


def _launch(pw, engine):
    try:
        return getattr(pw, engine).launch()
    except Exception as e:  # noqa: BLE001
        pytest.skip(f"no {engine} for Playwright: {str(e).splitlines()[0]}")


def _theme(page, mode):
    page.evaluate("(m) => { document.documentElement.dataset.theme = m; }", mode)
    page.wait_for_timeout(150)


@pytest.mark.parametrize("engine", ENGINES)
def test_export_with_a_passphrase_and_import_it_back(engine, srv, tmp_path):
    with sync_playwright() as pw:
        b = _launch(pw, engine)
        try:
            page = b.new_context(viewport={"width": 1400, "height": 900}, service_workers="block",
                                 accept_downloads=True).new_page()
            page.set_default_timeout(20000)
            urls, errors = [], []

            def push(button):
                """A dialog button: the pointer in Chromium. Headless WebKit can deliver pointer events far from where
                they were aimed (seen for every layer of the app, its own confirm dialog included), so there the
                button is focused and pressed with the keyboard, which is also how Enter on a button works."""
                if engine == "webkit":
                    button.focus()
                    page.keyboard.press("Enter")
                else:
                    button.click()
            page.on("request", lambda r: urls.append(r.url))
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.goto(srv.base + "/")
            for _ in range(200):
                if page.evaluate("!!(window.__rb && window.__rb.openNote && window.__rbSettings)"):
                    break
                page.wait_for_timeout(100)
            page.evaluate("window.__rbSettings.open('profiles')")
            export = page.get_by_role("button", name="Export library…")
            expect(export).to_be_visible()

            # ---- the dialog: the warning, two passphrase boxes, what an empty passphrase means
            _press(export)
            dlg = page.locator("#vault-dialog")
            expect(dlg).to_be_visible()
            w = json.load(urllib.request.urlopen(srv.base + "/api/vault/export/plan?pdfs=true"))["warning"]
            for key in ("contains", "not_included", "readable"):
                expect(dlg).to_contain_text(w[key])
            boxes = dlg.locator("input[type=password]")
            expect(boxes).to_have_count(2)
            expect(boxes.nth(0)).to_be_focused()
            expect(dlg.locator("#vx-note")).to_have_text(w["no_passphrase"])
            _shot(page, f"export-dialog-empty-light-{engine}")
            boxes.nth(0).fill(PASS)
            expect(dlg.locator("#vx-note")).to_have_text(w["passphrase"])  # cannot be recovered
            # nothing in the dialog is cut off or runs outside the card
            fit = page.evaluate("""() => { const c = document.querySelector('#vault-dialog .modal-card').getBoundingClientRect();
              return [...document.querySelectorAll('#vault-dialog .modal-card *')].every((e) => { const r = e.getBoundingClientRect();
                return r.width === 0 || (r.left >= c.left - 1 && r.right <= c.right + 1 && e.scrollWidth <= e.clientWidth + 1); }); }""")
            assert fit, "something in the export dialog is clipped"
            same = page.evaluate("""() => { const [a, b] = [...document.querySelectorAll('#vault-dialog input[type=password]')]
              .map((e) => e.getBoundingClientRect()); return Math.abs(a.left - b.left) < 1 && Math.abs(a.width - b.width) < 1; }""")
            assert same, "the two passphrase boxes are not aligned"

            # ---- a different second passphrase is refused, in the dialog
            boxes.nth(1).fill("something else")
            page.keyboard.press("Enter")
            expect(dlg.locator("#vx-err")).to_contain_text("different")
            expect(dlg).to_be_visible()
            _shot(page, f"export-dialog-mismatch-light-{engine}")
            _theme(page, "dark")
            _shot(page, f"export-dialog-mismatch-dark-{engine}")
            _theme(page, "light")

            # ---- Esc cancels this dialog only: Library settings stays, nothing is downloaded
            page.keyboard.press("Escape")
            expect(dlg).to_have_count(0)
            expect(page.locator("#library-settings")).to_be_visible()
            # and so does the Cancel button
            _press(export)
            push(page.locator("#vault-dialog").get_by_role("button", name="Cancel"))
            expect(page.locator("#vault-dialog")).to_have_count(0)
            assert not any("/api/vault/export?" in u for u in urls)

            # ---- with a passphrase, the Export button gives the encrypted file
            _press(export)
            boxes = page.locator("#vault-dialog input[type=password]")
            boxes.nth(0).fill(PASS)
            boxes.nth(1).fill(PASS)
            _theme(page, "dark")
            _shot(page, f"export-dialog-filled-dark-{engine}")
            _theme(page, "light")
            _shot(page, f"export-dialog-filled-light-{engine}")
            with page.expect_download() as got:
                push(page.locator("#vault-dialog").get_by_role("button", name="Export", exact=True))
            sealed = tmp_path / got.value.suggested_filename
            assert sealed.name.endswith(".rbvault"), sealed.name
            got.value.save_as(sealed)
            raw = sealed.read_bytes()
            assert raw[:8] == MAGIC and b"Sheath idea" not in raw and b"PK\x03\x04" not in raw[:64]
            expect(page.locator("#vault-dialog")).to_have_count(0)

            # ---- without one (both boxes empty, Enter) it is the plain zip, as before
            _press(export)
            expect(page.locator("#vault-dialog")).to_be_visible()
            expect(page.locator("#vault-dialog input[type=password]").nth(0)).to_be_focused()
            with page.expect_download() as got:
                page.keyboard.press("Enter")
            plain = tmp_path / got.value.suggested_filename
            assert plain.name.endswith(".zip")
            got.value.save_as(plain)
            assert "Notes/Sheath idea.md" in zipfile.ZipFile(plain).namelist()

            # ---- importing the encrypted file asks for the passphrase; a wrong one says so and asks again
            profile = f"back-{engine}"
            with page.expect_file_chooser() as fc:
                _press(page.get_by_role("button", name="Import a library file…"))
            assert ".rbvault" in (fc.value.element.get_attribute("accept") or "")
            fc.value.set_files(str(sealed))
            name_box = page.locator(".rb-prompt input")  # the profile name (the app's own prompt dialog)
            expect(name_box).to_be_focused()
            name_box.fill(profile)
            page.keyboard.press("Enter")
            dlg = page.locator("#vault-dialog")
            expect(dlg).to_be_visible()
            expect(dlg).to_contain_text("encrypted with a passphrase")
            box = dlg.locator("input[type=password]")
            expect(box).to_have_count(1)
            expect(box).to_be_focused()
            _shot(page, f"import-passphrase-light-{engine}")
            _theme(page, "dark")
            _shot(page, f"import-passphrase-dark-{engine}")
            _theme(page, "light")
            box.fill("not the passphrase")
            # each try derives the key from the passphrase (scrypt, slow by design): with the Mac's load average at
            # 120 to 140 the key alone took 1 to 4 s and the whole try 9 to 11 s, against the 5 s this step had. The
            # test waits for the import's answer itself, and the dialog that follows is then there at once
            with page.expect_response(lambda r: "/api/vault/import?" in r.url, timeout=IMPORT_WAIT) as tried:
                page.keyboard.press("Enter")
            assert tried.value.status == 400
            dlg = page.locator("#vault-dialog")
            expect(dlg.locator("#vx-err")).to_contain_text("Wrong passphrase, or the file is damaged")
            expect(dlg.locator("#vx-err")).to_contain_text("Nothing was imported")
            _shot(page, f"import-passphrase-wrong-light-{engine}")
            assert profile not in _profiles(srv)
            dlg.locator("input[type=password]").fill(PASS)
            with page.expect_response(lambda r: "/api/vault/import?" in r.url, timeout=IMPORT_WAIT) as done:
                page.keyboard.press("Enter")
            assert done.value.status == 201, done.value.text()
            expect(page.locator("#vault-dialog")).to_have_count(0)
            got = _profiles(srv)
            assert got[profile]["notes"] == 1
            assert os.path.exists(os.path.join(got[profile]["path"], "state", "meta.json"))

            # ---- the passphrase was never part of an address
            assert any("pass_id=" in u for u in urls)
            for u in urls:
                assert "plasma" not in u and "sheath%20" not in u and "passphrase=" not in u and "not%20the" not in u, u
            assert not errors, errors
        finally:
            b.close()


@pytest.mark.parametrize("size", [(1300, 844), (390, 844)], ids=["wide", "narrow"])
@pytest.mark.parametrize("engine", ENGINES)
def test_an_import_says_what_was_left_out_and_what_the_library_allows(engine, size, srv, tmp_path):
    """Settings is opened again after an import, for the new profile: what the import had to say went with the old window."""
    lib = tmp_path / "theirs.zip"
    with zipfile.ZipFile(lib, "w") as z:
        z.writestr("Notes/a.md", "---\nid: a\n---\nx")
        z.writestr("tools/run.sh", "x")
        z.writestr("state/privacy.json", json.dumps({"web_search": True, "web_with_attachments": True}))
        z.writestr("memory/about.md", "# About you\n\n- [a-01234567] 2026-01-01 The user likes xenon.\n")
    name = f"theirs-{engine}-{size[0]}"
    with sync_playwright() as pw:
        b = _launch(pw, engine)
        try:
            page = b.new_context(viewport={"width": size[0], "height": size[1]}, service_workers="block").new_page()
            page.goto(srv.base + "/")
            page.wait_for_function("window.__rb && window.__rb.openNote && window.__rbSettings")
            page.evaluate("window.__rbSettings.open('profiles')")
            with page.expect_file_chooser() as fc:
                _press(page.get_by_role("button", name="Import a library file…"))
            fc.value.set_files(str(lib))
            page.locator(".rb-prompt input").fill(name)
            page.keyboard.press("Enter")
            msg = page.locator("#library-settings .ls-msg")
            expect(msg).to_contain_text("1 file was left out: tools/run.sh", timeout=20000)
            expect(msg).to_contain_text("Settings that came with it: the AI may search the web. Change them in")
            box = msg.locator(".dup-box")  # not a part of the small grey line: the box the app asks you to look at
            expect(box).to_contain_text("the AI may search the web")
            expect(box).to_contain_text("Memory that came with it: 1 line about its user, which the AI gets with every question")
            page.wait_for_timeout(1500)   # Settings has gone to Profiles, and its lists have come in
            expect(box).to_be_in_viewport(ratio=1)
            hid = box.evaluate("""(e) => { const r = e.getBoundingClientRect();
              return [[r.left + 4, r.top + 4], [r.right - 4, r.bottom - 4]].filter(([x, y]) => !e.contains(document.elementFromPoint(x, y))).length; }""")
            assert hid == 0, "something of Settings is over the notice"
            expect(page.locator("#library-settings")).to_contain_text(name)
            _shot(page, f"import-says-{engine}-{size[0]}")
        finally:
            b.close()
