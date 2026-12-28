"""One paper, one PDF, in the browser (static/pdfmerge.js): a paper added without its PDF and the PDF imported later
as a separate paper are joined from either paper's panel: pick the other one, confirm, and the first has the PDF."""
from __future__ import annotations

import urllib.error

import pytest
import requests

from test_e2e import TIMEOUT, api, clear_vault, open_app

try:
    from playwright.sync_api import expect
except ImportError:  # pragma: no cover
    pytest.skip("playwright is not installed", allow_module_level=True)
pytest.importorskip("reportlab")


def _pdf(title: str, line: str) -> bytes:
    import io
    from reportlab.pdfgen import canvas
    buf = io.BytesIO()
    c = canvas.Canvas(buf)
    c.setTitle(title)
    c.drawString(72, 720, title)
    c.drawString(72, 700, line)
    c.showPage()
    c.save()
    return buf.getvalue()


def _two_papers(server):
    clear_vault(server)
    a = api(server, "POST", "/api/notes", {"type": "paper", "title": "Kinetic simulations of plasma sheath formation",
                                           "authors": ["Kenta Kajita"], "year": 2025, "doi": "10.1000/kajita"})
    r = requests.post(server["base"] + "/api/import/pdf",
                      files={"file": ("download.pdf", _pdf("kajita_preprint_final_v3", "Sheaths form in a few plasma periods."),
                                      "application/pdf")}, timeout=30)
    assert r.status_code == 201, r.text
    b = r.json()
    assert b["has_pdf"] and b["id"] != a["id"]
    hl = api(server, "POST", "/api/notes", {"type": "fragment", "parent": b["id"], "quote": "Sheaths form", "body": "fast"})
    return a, b, hl


def _gone(server, nid):
    try:
        api(server, "GET", f"/api/notes/{nid}")
    except urllib.error.HTTPError as e:
        return e.code == 404
    return False


def _join(page, server, a, b, hl, pick):
    page.locator("#pdf-merge-picker li[data-id='%s']" % pick["id"]).click()
    expect(page.locator("#modal-text")).to_contain_text("Kajita 2025 gets this PDF")
    page.locator("#modal-ok").click()
    # the app says so when the server has finished joining them. The open paper showing a PDF is not that moment:
    # the server gives the paper the file first and removes the other paper last, and a page that read the paper
    # again in between (the library's watcher saw the file move) already showed the PDF while the other paper was
    # still there (the Linux build: "assert _gone" false right after this wait).
    expect(page.locator("#toasts .toast", has_text="has its PDF now")).to_be_visible(timeout=TIMEOUT)
    page.wait_for_function("(id) => window.__rb.S.cur && window.__rb.S.cur.id === id && window.__rb.S.cur.has_pdf",
                           arg=a["id"], timeout=TIMEOUT)
    assert api(server, "GET", f"/api/notes/{a['id']}")["has_pdf"]
    assert _gone(server, b["id"])
    assert api(server, "GET", f"/api/notes/{hl['id']}")["parent"] == a["id"]
    page.wait_for_function("([a, b]) => window.__rb.S.nodes.has(a) && !window.__rb.S.nodes.has(b)", arg=[a["id"], b["id"]])
    expect(page.locator("#panel [data-act='pdf-of']")).to_be_visible()  # it has a PDF now


def test_this_is_the_pdf_of(ctx, server):
    a, b, hl = _two_papers(server)
    page = open_app(ctx, server)
    page.evaluate("(id) => window.__rb.openNote(id)", b["id"])
    page.locator("#panel [data-act='pdf-of']").click()
    rows = page.locator("#pdf-merge-picker li[data-id]")
    expect(rows.first).to_have_attribute("data-id", a["id"])
    expect(rows.first).to_contain_text("Kenta Kajita · 2025")
    _join(page, server, a, b, hl, pick=a)
    assert not page.errors, page.errors


def test_the_joined_paper_opens_even_when_the_removed_copy_is_reported_changed_first(ctx, server):
    # the copy's removal comes back as a live update ("notes changed") while the joined paper is still being fetched:
    # the update reopened the copy, which was gone ("No note with id ..."), in place of the joined paper
    a, b, hl = _two_papers(server)
    ctx.add_init_script("""(() => { const f = window.fetch.bind(window); let go; const gate = new Promise((r) => { go = r; });
      window.__rbLetA = go;
      window.fetch = (u, o) => (window.__rbHoldA && String(u).split('?')[0] === window.__rbHoldA ? gate.then(() => f(u, o)) : f(u, o)); })()""")
    page = open_app(ctx, server)
    page.evaluate("(id) => window.__rb.openNote(id)", b["id"])
    page.locator("#panel [data-act='pdf-of']").click()
    page.locator("#pdf-merge-picker li[data-id='%s']" % a["id"]).click()
    expect(page.locator("#modal-text")).to_contain_text("Kajita 2025 gets this PDF")
    page.evaluate("(id) => { window.__rbHoldA = '/api/notes/' + encodeURIComponent(id); }", a["id"])
    page.locator("#modal-ok").click()
    page.wait_for_function("(b) => !window.__rb.S.nodes.has(b)", arg=b["id"])  # the copy is gone (the update is in)
    page.wait_for_timeout(1000)  # and the live reload has had its moment (it waits 150 ms)
    page.evaluate("window.__rbLetA()")
    page.wait_for_function("(id) => window.__rb.S.cur && window.__rb.S.cur.id === id && window.__rb.S.cur.has_pdf",
                           arg=a["id"], timeout=TIMEOUT)
    expect(page.locator("#panel-body")).not_to_contain_text("No note with id")
    assert not page.errors, page.errors


def test_use_a_pdf_already_in_your_library(ctx, server):
    a, b, hl = _two_papers(server)
    page = open_app(ctx, server)
    page.evaluate("(id) => window.__rb.openNote(id)", a["id"])
    page.locator("#panel [data-act='pdf-from-library']").click()
    page.locator("#pdf-merge-picker input").fill("preprint")
    expect(page.locator("#pdf-merge-picker li[data-id]")).to_have_count(1)
    _join(page, server, a, b, hl, pick=b)
    assert not page.errors, page.errors


def test_joining_a_private_paper_says_that_the_result_is_private(ctx, server):
    a, b, _hl = _two_papers(server)
    api(server, "POST", f"/api/notes/{b['id']}/privacy", {"private": True})
    twin = {"type": "paper", "title": "Kinetic simulations of plasma sheath formation", "authors": ["Kenta Kajita"], "year": 2024}
    twin = api(server, "POST", "/api/notes", {**twin, "private": True})
    page = open_app(ctx, server)
    page.evaluate("(id) => window.__rb.openNote(id)", a["id"])
    expect(page.locator(".dup-box", has_text="Looks like the same paper").get_by_role("button", name="Merge (stays private)")).to_be_visible()
    page.evaluate("(id) => window.__rb.openNote(id)", b["id"])
    page.locator("#panel [data-act='pdf-of']").click()
    page.locator("#pdf-merge-picker li[data-id='%s']" % a["id"]).click()
    expect(page.locator("#modal-text")).to_contain_text("One of them is private, so the paper will be private.")
    expect(page.locator("#modal-ok")).to_have_text("Join them (stays private)")
    page.locator("#modal-ok").click()
    expect(page.locator("#toasts .toast", has_text="has its PDF now")).to_be_visible(timeout=TIMEOUT)
    assert api(server, "GET", f"/api/notes/{a['id']}")["private"] is True
    assert not page.errors, page.errors


def test_directions_saved_as_a_note_are_a_private_note(ctx, server):
    """As the button says, also when new notes are shareable in this library."""
    clear_vault(server)
    q = api(server, "POST", "/api/notes", {"type": "question", "title": "Why do sheaths form?", "private": False})
    before = api(server, "GET", "/api/privacy")["settings"]["private_by_default"]
    api(server, "PUT", "/api/privacy/settings", {"private_by_default": []})
    try:
        page = open_app(ctx, server)
        run = {"at": "2026-01-02T03:04:05Z", "text": "Measure the quokka gap.", "used": 1, "focus": ""}
        page.route("**/directions", lambda r: r.fulfill(json={"used": [], "left_out": [], "tokens": 0, "level": "normal", "runs": [run]}))
        page.evaluate("(id) => window.__rbDirections.open('question', id, 'Why do sheaths form?')", q["id"])
        page.locator(".dr-runs button").first.click()
        page.get_by_role("button", name="Save as a note").click()
        expect(page.locator("#toasts .toast", has_text="Saved as a private note.")).to_be_visible(timeout=TIMEOUT)
    finally:
        api(server, "PUT", "/api/privacy/settings", {"private_by_default": before})
    n = next(n for n in api(server, "GET", "/api/graph")["nodes"] if n["title"].startswith("Directions:"))
    assert api(server, "GET", f"/api/notes/{n['id']}")["private"] is True
