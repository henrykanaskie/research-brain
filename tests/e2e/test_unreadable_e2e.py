"""A note, paper or region whose file has properties that can't be read (a slip in a text editor): the page says so in
one line, with the reason and where the file is, and nothing in it can be typed into. Before, it looked like any other
note, and what you typed was lost after "Save failed".

Run:  python -m pytest -q tests/e2e/test_unreadable_e2e.py
"""
from __future__ import annotations

import pytest

pytest.importorskip("playwright.sync_api")
from playwright.sync_api import expect, sync_playwright  # noqa: E402

from rb_testserver import run_server  # noqa: E402

FIELDS = "input:visible:enabled, textarea:visible:enabled, [contenteditable=true]:visible"
NOTE = "---\ntitle: Plasma: sheaths\ntype: {}\n---\nWhat **I** wrote.\n\n- [ ] a box\n"
WHY = "mapping values are not allowed here on line 2"


@pytest.fixture(scope="module")
def srv(tmp_path_factory):
    vault = tmp_path_factory.mktemp("unreadable") / "vault"
    with run_server(vault, env={"RB_WATCH": "0", "RB_CITES_ON_IMPORT": "0"}) as s:
        s.vault = vault
        yield s


@pytest.fixture(params=["chromium", "webkit"])
def page(request, srv):
    with sync_playwright() as pw:
        try:
            b = getattr(pw, request.param).launch()
        except Exception as e:  # noqa: BLE001
            pytest.skip(f"no {request.param} for Playwright: {str(e).splitlines()[0]}")
        ctx = b.new_context(service_workers="block")
        srv.sign_in(ctx)
        yield ctx.new_page()
        b.close()


@pytest.mark.parametrize("kind", ["note", "paper", "fragment", "question"])
def test_a_note_whose_properties_cant_be_read_says_so_and_takes_no_typing(page, srv, kind):
    file = srv.vault / "Notes" / f"torn {kind}.md"
    file.write_text(NOTE.format(kind), encoding="utf-8")
    page.goto(srv.base + f"/#note=torn-{kind}")
    note = page.locator("#panel-body .unreadable")
    expect(note).to_contain_text(f"properties can’t be read ({WHY})")
    expect(note).to_contain_text(str(file))
    expect(note).to_contain_text("can’t be changed here")
    expect(page.locator("#panel-body")).to_contain_text("What I wrote.")
    expect(page.locator("#panel-body").locator(FIELDS)).to_have_count(0)
    expect(page.locator("#panel-body #status-row")).to_have_count(0)
    page.evaluate("window.__rb.queueSave({ status: 'later' })")  # a command that would change it (Shift P, a status key)
    page.wait_for_timeout(1500)
    expect(page.locator(".toast.error, .toast.err")).to_have_count(0)
    assert file.read_text(encoding="utf-8") == NOTE.format(kind)
    # mended in the editor, it is an ordinary note again
    file.write_text(NOTE.format(kind).replace("Plasma: sheaths", "Plasma sheaths"), encoding="utf-8")
    page.evaluate("window.__rb.reloadCur()")
    expect(note).to_have_count(0)
    expect(page.locator("#panel-body .title-input")).to_have_value("Plasma sheaths")


def test_a_wiped_note_and_damaged_idea_cards_say_so(page, srv):
    post = lambda url, data: page.request.post(srv.base + url, data=data, headers={"Origin": srv.base}).json()  # noqa: E731
    nid = post("/api/notes", {"type": "paper", "title": "Wiped paper", "body": "What I wrote."})["id"]
    post(f"/api/papers/{nid}/cards", {"kind": "claim", "text": "A nozzle"})
    file = next(f for f in (srv.vault / "Papers").glob("Wiped paper*.md") if f"id: {nid}\n" in f.read_text(encoding="utf-8"))  # (one for each browser)
    cards = srv.vault / "cards" / f"{nid}.json"
    whole, all_cards = file.read_bytes(), cards.read_bytes()
    cards.write_bytes(all_cards[:-20])
    page.goto(srv.base + f"/#note={nid}")
    expect(page.locator("#ideas-sec .unreadable")).to_contain_text(str(cards))
    expect(page.locator("#ideas-sec button")).to_have_count(0)
    cards.write_bytes(all_cards)
    file.write_bytes(b"")
    page.evaluate("window.__rb.reloadCur()")
    note = page.locator("#panel-body .unreadable").first
    expect(note).to_contain_text("You see it as it was last read")
    expect(note).to_contain_text(str(file))
    expect(page.locator("#panel-body")).to_contain_text("What I wrote.")
    assert file.read_bytes() == b""
    file.write_bytes(whole)
    page.evaluate("window.__rb.reloadCur()")
    expect(page.locator("#panel-body .title-input")).to_have_value("Wiped paper")


def test_the_text_of_a_wiped_note_is_put_back_with_one_click_or_from_its_versions_and_undo_brings_it_back(page, srv):
    send = lambda m, url, data: getattr(page.request, m)(srv.base + url, data=data, headers={"Origin": srv.base}).json()  # noqa: E731
    nid = send("post", "/api/notes", {"type": "note", "title": "Emptied note", "body": "The first text."})["id"]
    send("put", f"/api/notes/{nid}", {"body": "The latest text."})
    file = next(f for f in (srv.vault / "Notes").glob("Emptied note*.md") if f"id: {nid}\n" in f.read_text(encoding="utf-8"))  # (one for each browser)
    panel = page.locator("#panel-body")

    def wipe():
        file.write_bytes(b"")
        page.evaluate("window.__rb.reloadCur()")
        expect(panel.locator(".unreadable")).to_contain_text("Put this text back")
    page.goto(srv.base + f"/#note={nid}")
    expect(panel.locator(".title-input")).to_have_value("Emptied note")
    wipe()
    panel.get_by_role("button", name="Put this text back").click()
    expect(panel.locator(".title-input")).to_have_value("Emptied note")
    assert "The latest text." in file.read_text(encoding="utf-8")
    wipe()
    panel.get_by_role("button", name="Versions").click()
    page.locator(".ns-v", has_text="The first text.").locator(".ns-restore").click()
    expect(panel.locator(".title-input")).to_have_value("Emptied note")
    assert "The first text." in file.read_text(encoding="utf-8")
    wipe()
    panel.get_by_role("button", name="Delete").click()
    page.locator("#confirm-ok, .confirm .btn-danger, [role=dialog] .btn-danger").first.click()
    page.get_by_role("button", name="Undo").first.click()
    expect(panel.locator(".title-input")).to_have_value("Emptied note")
    assert "The first text." in file.read_text(encoding="utf-8")


def test_a_region_whose_file_cant_be_read_says_so_and_takes_no_typing(page, srv):
    nid = page.request.post(srv.base + "/api/notes", data={"type": "note", "title": "In the region"},
                            headers={"Origin": srv.base}).json()["id"]
    file = srv.vault / "Topics" / "torn-region.md"
    text = f"---\nname: Plasma: sheaths\n---\n- [[{nid}]]\n"
    file.write_text(text, encoding="utf-8")
    page.goto(srv.base + "/")
    page.locator("#btn-topics").click()
    page.locator(".td .t-name", has_text="torn-region").click()
    note = page.locator(".td .unreadable")
    expect(note).to_contain_text(f"properties can’t be read ({WHY})")
    expect(note).to_contain_text(str(file))
    expect(page.locator(".td .g-open", has_text="In the region")).to_have_count(1)
    expect(page.locator(".td").locator("input:visible:not([readonly]), textarea:visible")).to_have_count(0)
    expect(page.locator(".td .g-x")).to_have_count(0)
    assert file.read_text(encoding="utf-8") == text
    file.unlink()


def test_a_region_whose_file_was_wiped_is_not_said_to_be_empty(page, srv):
    file = srv.vault / "Topics" / "wiped-region.md"
    file.write_bytes(b"\0" * 300)
    page.goto(srv.base + "/")
    page.locator("#btn-topics").click()
    row = page.locator(".td .td-topic", has_text="wiped-region")
    expect(row).to_contain_text("can’t be read")
    expect(row).not_to_contain_text("0 papers")
    row.click()
    note = page.locator(".td .unreadable")
    expect(note).to_contain_text("This region can’t be read: its file holds zeros where it was. Nothing is saved over it. Put back an earlier copy")
    expect(note).to_contain_text("or delete the region")
    expect(note).not_to_contain_text("text editor")
    page.get_by_role("button", name="Delete region").click()  # what it says can be done
    with page.expect_response(lambda r: r.request.method == "DELETE"):
        page.locator("#modal-ok").click()
    expect(page.locator(".td .td-topic", has_text="wiped-region")).to_have_count(0)
    assert not file.exists()
