"""The backup, as the page shows it (static/backupui.js; the server side is app/snapshots.py, app/backup_api.py).

The question appears once the library has something in it, and once: "Not now" puts it off for a week (not to the
next start), "Don't back up" is a state Settings shows and the question never comes back. Settings > Library >
Backup shows the folder, the last backup and the next, refuses a folder inside the library, "Back up now" makes a
snapshot that holds the PDFs, and Restore puts it into a new folder and reports every file checked.

Run:  python -m pytest -q tests/e2e/test_backup_e2e.py   (RB_E2E_SHOTS=<dir> saves screenshots)
"""
from __future__ import annotations

import datetime as dt
import json
import os
import time
import urllib.request
from pathlib import Path

import pytest

pytest.importorskip("playwright.sync_api")
from playwright.sync_api import expect  # noqa: E402

from rb_testserver import run_server  # noqa: E402

SHOTS = os.environ.get("RB_E2E_SHOTS")
PDF = b"%PDF-1.4\n" + b"research brain backup test " * 4000


@pytest.fixture(scope="module")
def server(tmp_path_factory):
    vault = tmp_path_factory.mktemp("vault")
    # RB_BACKUP_ASK: the question is shown to this (driven) browser too. No schedule: the tests say when.
    with run_server(vault, log_path=vault.parent / "server.log", env={"RB_BACKUP_ASK": "1", "RB_BACKUP_SCHEDULER": "0"}) as srv:
        yield {"base": srv.base, "vault": vault, "drive": tmp_path_factory.mktemp("drive"), "tmp": vault.parent}


def _call(base, method, path, body=None):
    req = urllib.request.Request(base + path, method=method, data=None if body is None else json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.load(r)


def _until(server, ok, timeout=60, page=None):
    """Poll GET /api/backup until ok(state); the state. When it never comes: the whole state, and for `page` what it
    asked of /api/backup and what became of each request, its loads, its console and its errors. (Twice on the Linux
    build something done in the page, Esc on the question and a second "Back up now", never showed in the state,
    and nothing said whether the page had sent it: the page swallows a failed save of "not now" by design.)"""
    end = time.monotonic() + timeout
    while True:
        st = _call(server["base"], "GET", "/api/backup")
        if ok(st):
            return st
        if time.monotonic() >= end:
            said = f"the state never came. It is: {json.dumps(st)}"
            if page is not None:
                page.wait_for_timeout(300)  # what the page has reported meanwhile reaches its list
                log = server["tmp"] / "server.log"
                tail = log.read_text(encoding="utf-8", errors="replace")[-1500:] if log.exists() else "(no server log)"
                said += (f"\nthe page: {page.seen[-40:]}\nits errors: {page.errors}\non screen: the question {page.locator(ASK).count()}, "
                         f"Back up now {page.locator('#bk-now').evaluate_all('(b) => b.map((x) => [x.disabled, x.textContent])')}, "
                         f"its message {page.locator('#ls-backup .bk-msg').all_inner_texts()}\nthe server's log ends: {tail}")
            raise AssertionError(said)
        time.sleep(0.2)


def _shot(page, name):
    if SHOTS:
        os.makedirs(SHOTS, exist_ok=True)
        page.screenshot(path=f"{SHOTS}/{name}.png")


def _page(ctx, server):
    page = ctx.new_page()
    page.errors = []
    page.on("pageerror", lambda e: page.errors.append(str(e)))
    seen = page.seen = []  # for _until's message
    page.on("request", lambda r: seen.append(f"{r.method} {r.url.split('/api/')[-1]} asked") if "/api/backup" in r.url else None)
    page.on("requestfailed", lambda r: seen.append(f"{r.method} {r.url.split('/api/')[-1]} failed: {r.failure}") if "/api/backup" in r.url else None)
    page.on("response", lambda r: seen.append(f"{r.request.method} {r.url.split('/api/')[-1]} HTTP {r.status}") if "/api/backup" in r.url else None)
    page.on("framenavigated", lambda f: seen.append("page loaded") if f == page.main_frame else None)
    page.on("console", lambda m: seen.append(f"console {m.type}: {m.text[:200]}") if m.type in ("error", "warning") else None)
    page.goto(server["base"] + "/")
    page.wait_for_function("window.__rb && window.__rb.openNote && window.__rbBackup && window.__rbSettings")
    return page


def _library(server):
    """A note and a PDF in the library, once: the question is only asked of a library with something in it. (Each
    test after the first counted on the first one having put them there, and failed when run alone.)"""
    if not server.get("filled"):
        _call(server["base"], "POST", "/api/notes", {"type": "note", "title": "Sheath notes", "body": "worth keeping"})
        (server["vault"] / "PDFs").mkdir(exist_ok=True)
        (server["vault"] / "PDFs" / "a-paper.pdf").write_bytes(PDF)
        server["filled"] = True


def _forget(server):
    """the choice forgotten, in a library that has something in it"""
    _library(server)
    cfg = server["vault"] / "state" / "backup.json"
    if cfg.exists():
        cfg.unlink()


ASK = ".bk-card[aria-label='Back up your library']"


def test_question_waits_for_a_library_then_not_now_puts_it_off_for_a_week(ctx, server):
    page = _page(ctx, server)
    page.wait_for_timeout(3500)
    expect(page.locator(ASK)).to_have_count(0)                     # an empty library: nothing to ask yet
    _library(server)
    page.reload()
    card = page.locator(ASK)
    expect(card).to_be_visible()
    expect(card).to_contain_text("another drive")
    expect(card.locator(".bk-msg")).to_contain_text("Settings, Library, Backup")   # where to change one's mind
    expect(card.locator("button")).to_have_text(["Choose folder…", "Don’t back up", "Not now", "Back up to this folder"])
    assert "\u2014" not in card.inner_text() and "\u2013" not in card.inner_text() and "topic" not in card.inner_text().lower()
    _shot(page, "backup-1-question")
    card.locator("#bk-ask-use").click()                            # no folder yet: said, nothing set
    expect(card.locator(".bk-msg")).to_contain_text("Choose a folder first")
    card.locator("#bk-ask-later").click()
    expect(card).to_have_count(0)
    st = _call(server["base"], "GET", "/api/backup")
    assert st["choice"] == "later" and st["ask"] is False
    left = dt.datetime.fromisoformat(st["ask_after"]) - dt.datetime.now().astimezone()
    assert dt.timedelta(days=6) < left <= dt.timedelta(days=7)
    page.reload()                                                  # the next start: not asked again
    page.wait_for_function("window.__rbBackup")
    page.wait_for_timeout(3500)
    expect(page.locator(ASK)).to_have_count(0)
    # a week later it is asked once more
    cfg = server["vault"] / "state" / "backup.json"
    d = json.loads(cfg.read_text())
    d["ask_after"] = (dt.datetime.now().astimezone() - dt.timedelta(minutes=1)).isoformat()
    cfg.write_text(json.dumps(d))
    page.reload()
    expect(page.locator(ASK)).to_be_visible()
    page.keyboard.press("Escape")                                  # Esc is "not now" too
    expect(page.locator(ASK)).to_have_count(0)
    _until(server, lambda s: s["choice"] == "later" and not s["ask"], page=page)
    assert not page.errors, page.errors


def test_dont_back_up_is_a_state_in_settings_and_is_not_asked_again(ctx, server):
    _forget(server)
    page = _page(ctx, server)
    card = page.locator(ASK)
    expect(card).to_be_visible()
    card.locator("#bk-ask-off").click()
    expect(card).to_have_count(0)
    assert _call(server["base"], "GET", "/api/backup")["choice"] == "off"
    page.reload()
    page.wait_for_function("window.__rbBackup")
    page.wait_for_timeout(3500)
    expect(page.locator(ASK)).to_have_count(0)
    page.evaluate("window.__rbSettings.open('backup')")
    sec = page.locator("#ls-backup")
    expect(sec.locator("#bk-state")).to_contain_text("Backups are off")
    expect(sec.locator("#bk-use")).to_be_visible()                 # and can be turned on right there
    expect(sec.locator("#bk-off")).to_have_count(0)
    _shot(page, "backup-2-settings-off")
    assert not page.errors, page.errors


def test_settings_shows_the_state_and_back_up_now_makes_a_snapshot_and_restore_checks_it(ctx, server):
    _forget(server)
    _call(server["base"], "PUT", "/api/backup", {"choice": "later"})   # (keeps the question out of this test)
    page = _page(ctx, server)
    page.evaluate("window.__rbSettings.open('backup')")
    sec = page.locator("#ls-backup")
    expect(sec.locator("#bk-state")).to_contain_text("No backup folder yet")
    sec.locator("#bk-path").fill(str(server["vault"] / "backups-here"))
    sec.locator("#bk-use").click()
    expect(sec.locator(".bk-msg")).to_contain_text("inside the library")
    assert _call(server["base"], "GET", "/api/backup")["choice"] == "later"
    sec.locator("#bk-path").fill(str(server["drive"]))
    sec.locator("#bk-use").click()
    expect(sec.locator("#bk-state")).to_contain_text("Backups are on")
    expect(sec.locator("#bk-dest")).to_have_text(str(server["drive"]))
    expect(sec.locator("#bk-last")).to_have_text("None yet.")
    expect(sec).to_contain_text("same drive")                      # the test folder is on the library's drive: said, not refused
    sec.locator("#bk-now").click()
    expect(sec.locator("#bk-last")).to_contain_text("Today at")
    expect(sec.locator("#bk-last")).to_contain_text("Every copied file was read back and checked.")
    expect(sec.locator("#bk-next")).to_contain_text("Tomorrow at")
    expect(sec.locator("#bk-kept")).to_contain_text("1 backup,")
    _shot(page, "backup-3-settings-on")
    st = _call(server["base"], "GET", "/api/backup")
    store = Path(st["store"])
    assert store.parent.parent == server["drive"] and st["last"]["ok"]
    snap = store / "snapshots" / st["last"]["id"]
    m = json.loads((snap / "manifest.json").read_text())
    names = {f["path"] for f in m["files"]}
    assert "PDFs/a-paper.pdf" in names and any(n.endswith("Sheath notes.md") for n in names)
    assert (snap / "files" / "library" / "PDFs" / "a-paper.pdf").read_bytes() == PDF
    # a second one copies no PDF again
    sec.locator("#bk-now").click()
    st2 = _until(server, lambda s: s["last"]["id"] != st["last"]["id"] and not s["running"], page=page)
    snap = next(d for d in Path(st2["last"]["store"]).glob("snapshots/*") if d.name == st2["last"]["id"])
    now = {f["path"] for f in json.loads((snap / "manifest.json").read_text())["files"]}
    assert st2["last"]["copied_bytes"] < len(PDF) and st2["last"]["files"] == len(now)
    # (a file of the app's own, such as what it did this week, can be first written between the two)
    assert names <= now and not [n for n in now - names if not n.startswith(("state/", "memory/"))], now ^ names
    # Restore: into a new folder, with the report
    sec.locator("#bk-restore").click()
    dlg = page.locator(".bk-card[aria-label='Restore from a backup']")
    expect(dlg.locator(".bk-snaps li")).to_have_count(1)           # the two of today: the newer one is kept
    dlg.locator("#bk-restore-into").fill(str(server["vault"]))
    dlg.locator("#bk-restore-go").click()
    expect(dlg.locator(".bk-msg")).to_contain_text("never restored over the library")
    into = server["tmp"] / "restored-library"
    dlg.locator("#bk-restore-into").fill(str(into))
    dlg.locator("#bk-restore-go").click()
    rep = dlg.locator(".bk-report")
    expect(rep).to_have_attribute("data-ok", "true")
    expect(rep).to_contain_text("every one matches the backup’s checksum")
    expect(rep).to_contain_text("Your current library was not changed")
    _shot(page, "backup-4-restore-report")
    assert "research-brain" not in rep.inner_text()                 # no command to type: a button opens it
    rep.locator("#bk-open-restored").click()
    expect(rep.locator(".bk-msg")).to_contain_text("started with a fixed library")   # as this server was: said, and nothing is made
    expect(rep.locator("#bk-open-restored")).to_be_enabled()
    expect(dlg.locator("#bk-restore-go")).to_be_hidden()            # done: not offered a second time into that folder
    # the restored copy does not go on backing up by itself (it would land in the live library's backups)
    assert set(json.loads((into / "library" / "state" / "backup.json").read_text())) <= {"id"}
    assert (into / "library" / "PDFs" / "a-paper.pdf").read_bytes() == PDF
    assert json.loads((into / "library" / "state" / "library.json").read_text())["documents"] == str(into / "library")
    text = sec.inner_text() + dlg.inner_text()
    assert "\u2014" not in text and "\u2013" not in text and "topic" not in text.lower()
    dlg.locator("button", has_text="Close").click()
    assert not page.errors, page.errors


def test_choosing_a_folder_in_the_question_sets_it_and_backs_up(ctx, server):
    _forget(server)
    drive = server["tmp"] / "second-drive"
    drive.mkdir(exist_ok=True)
    page = _page(ctx, server)
    card = page.locator(ASK)
    expect(card).to_be_visible()
    card.locator("#bk-ask-path").fill(str(drive))
    card.locator("#bk-ask-use").click()
    expect(card).to_have_count(0)
    st = _until(server, lambda s: s["choice"] == "set" and s["last"] and s["last"]["ok"] and not s["running"])
    assert st["destination"] == str(drive) and st["ask"] is False and (Path(st["store"]) / "snapshots" / st["last"]["id"]).is_dir()
    page.reload()
    page.wait_for_function("window.__rbBackup")
    page.wait_for_timeout(3500)
    expect(page.locator(ASK)).to_have_count(0)
    assert not page.errors, page.errors


def test_backups_that_are_not_made_are_said_on_the_page_and_a_damaged_one_is_not_offered(ctx, server):
    _forget(server)
    drive = server["tmp"] / "a-drive"
    drive.mkdir()
    _call(server["base"], "PUT", "/api/backup", {"destination": str(drive)})
    _call(server["base"], "POST", "/api/backup/run")
    st = _until(server, lambda s: s["last"] and not s["running"])
    damaged = Path(st["store"]) / "snapshots" / "20990101-000000"       # newer than the whole one, its list cut short
    damaged.mkdir()
    (damaged / "manifest.json").write_text('{"files": [')
    page = _page(ctx, server)
    page.evaluate("window.__rbSettings.open('backup')")
    sec = page.locator("#ls-backup")
    sec.locator("#bk-restore").click()
    snaps = page.locator(".bk-snaps li")
    expect(snaps).to_have_count(2)
    expect(snaps.nth(0)).to_contain_text("damaged")
    expect(snaps.nth(0).locator("input")).to_be_disabled()
    expect(snaps.nth(1).locator("input")).to_be_checked()
    # the drive is away and the last backup is 100 days old
    cfg = server["vault"] / "state" / "backup.json"
    d = json.loads(cfg.read_text())
    now = dt.datetime.now().astimezone()
    d["last"]["at"] = (now - dt.timedelta(days=100)).isoformat(timespec="seconds")
    d["skipped"] = {"at": now.isoformat(timespec="seconds"), "why": "The backup folder can't be reached."}
    cfg.write_text(json.dumps(d))
    drive.rename(server["tmp"] / "a-drive-unplugged")
    page.reload()
    expect(page.locator("body")).to_contain_text("Your library has not been backed up since")
    page.wait_for_function("window.__rbBackup && window.__rbSettings")
    page.evaluate("window.__rbSettings.open('backup')")
    expect(page.locator("#bk-skip")).to_contain_text("The newest backup is from")
    expect(page.locator("#bk-skip")).not_to_contain_text("Nothing is wrong")
    _shot(page, "backup-5-not-made")
    assert not page.errors, page.errors


def test_the_backup_of_a_lost_computer_is_restored_on_a_new_one_by_clicks(ctx, server):
    """Choose the drive with the old backups, Restore: it said that there were none yet."""
    from research_brain import snapshots
    old, drive = server["tmp"] / "old computer", server["tmp"] / "old-drive"
    for d in (old / "state", old / "Notes", old / "PDFs", drive):
        d.mkdir(parents=True)
    (old / "state" / "library.json").write_text(json.dumps({"documents": str(old)}))
    (old / "Notes" / "Mine.md").write_text("---\nid: mine\ntitle: Mine\n---\nkept\n")
    (old / "PDFs" / "a.pdf").write_bytes(PDF)
    snapshots.run(snapshots.library_of(old), drive, now=dt.datetime(2026, 1, 5, 9, 0).astimezone())
    _forget(server)
    _call(server["base"], "PUT", "/api/backup", {"destination": str(drive)})
    page = _page(ctx, server)
    page.evaluate("window.__rbSettings.open('backup')")
    page.locator("#bk-restore").click()
    dlg = page.locator(".bk-card[aria-label='Restore from a backup']")
    expect(dlg.locator(".bk-other")).to_contain_text(f"Another library, “old-computer”, which was in {old}")
    expect(dlg.locator(".bk-snaps label")).to_have_count(1)
    expect(dlg.locator(".bk-snaps label")).to_contain_text("1 paper or note, 1 PDF")
    into = server["tmp"] / "the old library"
    dlg.locator("#bk-restore-into").fill(str(into))
    dlg.locator("#bk-restore-go").click()
    expect(dlg.locator(".bk-report")).to_have_attribute("data-ok", "true")
    assert (into / "library" / "Notes" / "Mine.md").read_text().endswith("kept\n")
    _shot(page, "backup-5-restore-from-another-library")
    assert not page.errors, page.errors


def test_a_folder_of_notes_that_is_gone_and_a_wiped_note_are_said_with_the_last_backup(ctx, server):
    _forget(server)
    drive = server["tmp"] / "keeps-drive"
    drive.mkdir()
    lib, extra = server["vault"], server["vault"] / "Highlights" / "A paper"
    extra.mkdir(parents=True, exist_ok=True)
    (extra / "h.md").write_text("---\nid: h-1\ntype: fragment\ntitle: H\n---\nx\n")
    note = next((lib / "Notes").glob("*.md"))
    text = note.read_text()
    _call(server["base"], "PUT", "/api/backup", {"destination": str(drive)})
    _call(server["base"], "POST", "/api/backup/run")
    first = _until(server, lambda s: s["last"] and not s["running"])["last"]
    away = (lib / "Highlights").rename(lib.parent / "Highlights.away")
    note.write_text("")
    try:
        page = _page(ctx, server)
        page.evaluate("window.__rbSettings.open('backup')")
        page.locator("#bk-now").click()
        expect(page.locator("#bk-away")).to_contain_text(f"This folder was not there at the last backup: {lib / 'Highlights'}")
        expect(page.locator("#bk-torn")).to_contain_text(note.name)
        _shot(page, "backup-6-away-and-torn")
        st = _call(server["base"], "GET", "/api/backup")["last"]
        assert st["id"] != first["id"] and st["left_out"]["kept"] == 2
    finally:
        away.rename(lib / "Highlights")
        note.write_text(text)
    assert not page.errors, page.errors


def test_chats_gone_with_their_folder_are_said_and_can_be_let_go(ctx, server):
    _library(server)
    page = _page(ctx, server)
    chats = server["vault"] / "state" / "chats"
    chats.mkdir(parents=True, exist_ok=True)
    (chats / "library.json").write_text('{"messages": []}', encoding="utf-8")
    _call(server["base"], "PUT", "/api/backup", {"destination": str(server["drive"])})

    def backed_up(act):
        before = (_call(server["base"], "GET", "/api/backup")["last"] or {}).get("id")
        act()
        return _until(server, lambda st: not st["running"] and st["last"] and st["last"]["id"] != before, page=page)["last"]
    backed_up(lambda: _call(server["base"], "POST", "/api/backup/run"))
    chats.rename(server["tmp"] / "chats-away")
    chats.mkdir()
    trash, real = server["vault"] / ".trash", server["tmp"] / "trash-elsewhere"
    trash.rename(real)
    try:
        trash.symlink_to(real, target_is_directory=True)
    except OSError:                                                 # Windows without the right to make links
        real.rename(trash)
    assert backed_up(lambda: _call(server["base"], "POST", "/api/backup/run"))["lost"] == {"state/chats": 1}
    page.evaluate("window.__rbSettings.open('backup')")
    if trash.is_symlink():
        expect(page.locator("#ls-backup")).to_contain_text("The trash of your library (.trash) is such a link, so what you deleted is not in the backup")
        _shot(page, "backup-7-trash-is-a-link")
        trash.unlink()
        real.rename(trash)
    sec = page.locator("#ls-backup")
    expect(sec.locator("#bk-lost")).to_contain_text("chats (1 file)")
    sec.locator("#bk-let-go").scroll_into_view_if_needed()
    _shot(page, "backup-lost")
    assert backed_up(lambda: sec.locator("#bk-let-go").click())["lost"] == {}
    expect(sec.locator("#bk-lost")).to_have_count(0)


def test_the_button_stays_put_once_a_backup_is_done(ctx, server):
    """The same state was drawn again half a second later: a click on "Back up now" just then went nowhere."""
    _forget(server)
    _call(server["base"], "PUT", "/api/backup", {"destination": str(server["drive"])})
    page = _page(ctx, server)
    page.evaluate("window.__rbSettings.open('backup')")
    sec = page.locator("#ls-backup")
    sec.locator("#bk-now").click()
    expect(sec.locator("#bk-last")).to_contain_text("Today at")
    expect(sec.locator("#bk-now")).to_be_enabled()
    page.evaluate("window.__button = document.getElementById('bk-now')")
    expect(page.get_by_text("Backed up", exact=False)).to_be_visible()   # (said when it was looked at again)
    assert page.evaluate("window.__button.isConnected")
    # the same folder chosen again changes nothing: the pane is drawn, and its button can be used the next time
    for _ in range(3):
        sec.locator("#bk-change").click()
        expect(sec.locator("#bk-use")).to_be_enabled()
        sec.locator("#bk-use").click()
        expect(sec.locator("#bk-use")).to_be_hidden()


def test_a_folder_being_chosen_stays_while_a_backup_ends(ctx, server):
    _forget(server)
    _call(server["base"], "PUT", "/api/backup", {"destination": str(server["drive"])})
    page = _page(ctx, server)
    page.evaluate("window.__rbSettings.open('backup')")
    sec = page.locator("#ls-backup")
    sec.locator("#bk-change").click()
    sec.locator("#bk-path").fill("/typed/half")
    sec.locator("#bk-now").evaluate("(b) => b.click()")
    expect(sec.locator("#bk-last")).to_contain_text("Today at")
    expect(page.get_by_text("Backed up", exact=False)).to_be_visible()
    expect(sec.locator("#bk-path")).to_be_visible()
    expect(sec.locator("#bk-path")).to_have_value("/typed/half")
    expect(sec.locator("#bk-path")).to_be_focused()
