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
