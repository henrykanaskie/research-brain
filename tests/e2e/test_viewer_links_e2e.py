"""The PDF's own links work in the viewer, and the side panel has a close button of its own.

The owner, 2026-12-15, reading a PDF opened from the browser extension: "i also don't think links in pdfs work when
using the extension viewer, and there is no way to close the side panel either", "links as in hyperlinks but also
section links". The viewer drew a page and its text and none of the PDF's link annotations, so nothing in the
contents, no citation and no web address could be pressed; the panel could only be closed from "Notes" in the top bar.
"""
from __future__ import annotations

import io
import json
import urllib.request

import pytest

pytest.importorskip("playwright")
from playwright.sync_api import expect  # noqa: E402


def _pdf() -> bytes:
    from reportlab.lib.pagesizes import letter
    from reportlab.pdfgen import canvas
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=letter)
    c.setTitle("Links in a synthetic paper about drift tubes")
    for p in range(1, 7):
        c.setFont("Helvetica", 11)
        c.drawString(72, 720, f"Page {p} of a synthetic paper about electron swarms in drift tubes and their transport.")
        if p == 1:
            c.drawString(72, 690, "4 Results, later in this paper")
            c.linkAbsolute("4 Results", "results", (72, 686, 260, 702))
            c.drawString(72, 660, "https://example.org/data")
            c.linkURL("https://example.org/data", (72, 656, 220, 672))
            c.linkURL("javascript:window.__pwned=1", (72, 626, 220, 642))
        if p == 5:
            c.drawString(72, 300, "4 Results. The measured drift velocity rises with the reduced field.")
            c.bookmarkPage("results", fit="XYZ", left=72, top=320)
        c.showPage()
    c.save()
    return buf.getvalue()


@pytest.fixture()
def paper(server):
    b = "rblinkstest"
    body = (f"--{b}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"links.pdf\"\r\n"
            "Content-Type: application/pdf\r\n\r\n").encode() + _pdf() + f"\r\n--{b}--\r\n".encode()
    req = urllib.request.Request(server["base"] + "/api/import/pdf", method="POST", data=body,
                                 headers={"Content-Type": f"multipart/form-data; boundary={b}"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.load(r)


def _open(ctx, server, paper):
    page = ctx.new_page()
    page.errors = []
    page.on("pageerror", lambda e: page.errors.append(str(e)))
    page.goto(f"{server['base']}/viewer/{paper['id']}")
    page.wait_for_selector(".page[data-label] .textLayer, .page .textLayer", timeout=30000)
    return page


def test_a_section_link_goes_there_and_a_web_link_opens_in_a_new_tab(ctx, server, paper):
    page = _open(ctx, server, paper)
    links = page.locator(".page .linkLayer a")
    expect(links).to_have_count(2)  # (the third, which would run a script, is no link)
    # each link lies over its own words on the page
    place = page.evaluate("""() => {
      const out = {};
      for (const a of document.querySelectorAll('.linkLayer a')) {
        const r = a.getBoundingClientRect();
        const hit = [...a.closest('.page').querySelectorAll('.textLayer span')].find((s) => { const q = s.getBoundingClientRect(); return q.width && q.top < r.bottom && q.bottom > r.top && q.left < r.right && q.right > r.left; });
        out[a.dataset.dest ? 'dest' : 'web'] = hit ? hit.textContent : null;
      }
      return out;
    }""")
    assert place["dest"].startswith("4 Results") and place["web"].startswith("https://example.org"), place
    web = page.locator(".linkLayer a:not([data-dest])")
    assert web.get_attribute("href") == "https://example.org/data"
    assert web.get_attribute("target") == "_blank" and "noopener" in web.get_attribute("rel")

    assert page.evaluate("+document.querySelector('#pageIn').value") == 1
    page.locator(".linkLayer a[data-dest]").click()
    page.wait_for_function("+document.querySelector('#pageIn').value === 5")
    # the place itself, not only the top of its page: the heading is in view
    page.wait_for_function("""() => { const v = document.querySelector('#viewer').getBoundingClientRect();
      const s = [...document.querySelectorAll('.page .textLayer span')].find((x) => x.textContent.startsWith('4 Results. The measured'));
      if (!s) return false; const r = s.getBoundingClientRect(); return r.top > v.top && r.bottom < v.bottom; }""", timeout=15000)
    # and the way back
    back = page.locator("#toast button")
    expect(back).to_have_text("Back to page 1")
    back.click()
    page.wait_for_function("+document.querySelector('#pageIn').value === 1 && document.querySelector('#viewer').scrollTop < 40")
    assert page.errors == []


def test_the_side_panel_has_a_close_button_and_notes_opens_it_again(ctx, server, paper):
    page = _open(ctx, server, paper)
    side = page.locator("#side")
    expect(side).to_be_visible()
    page.get_by_role("button", name="Close the side panel").click()
    expect(side).to_be_hidden()
    expect(page.locator("#sideBtn")).to_be_focused()
    page.locator("#sideBtn").click()
    expect(side).to_be_visible()
    assert page.errors == []


def test_a_link_to_a_paper_opens_in_the_app_window_when_it_is_open(ctx, server, paper):
    """The owner, 2026-12-15: "i clicked a link to a paper in the ai extension and it took me to the web browser when
    it should have taken me to the app". A paper the viewer's AI names without a page links to its note (/#note=):
    with research brain's own Mac or Windows window open, that window opens the note and comes forward, and no
    browser tab opens. Without that window the link opens in a tab, as before (tests/test_viewers.py: the server)."""
    selected: list = []
    app_open = {"v": True}
    page = ctx.new_page()
    page.route("**/api/viewers/hello", lambda r: r.fulfill(content_type="application/json",
                                                           body=json.dumps({"ok": True, "app": app_open["v"]})))
    page.route("**/api/viewers/select", lambda r: (selected.append(json.loads(r.request.post_data)),
                                                   r.fulfill(content_type="application/json", body='{"ok": true, "shown": true}')))
    page.goto(f"{server['base']}/viewer/{paper['id']}")
    page.wait_for_selector(".page .textLayer", timeout=30000)
    page.evaluate("window.dispatchEvent(new Event('focus'))")      # registers now (else within 8 s)
    page.wait_for_timeout(600)
    # a paper named in an answer, as static/viewer.html citeSub writes it
    page.evaluate("""() => { const a = document.createElement('a'); a.className = 'cite'; a.id = 'other-paper';
      a.href = '/#note=smith-2020'; a.target = '_blank'; a.rel = 'noopener'; a.textContent = 'Smith 2020';
      a.style.cssText = 'position: fixed; left: 300px; top: 300px; z-index: 2147483647; background: #fff; padding: 8px';
      document.body.append(a); }""")
    pages = len(ctx.pages)
    page.click("#other-paper")
    page.wait_for_timeout(800)
    assert selected == [{"paper": "smith-2020", "show": True}]
    assert len(ctx.pages) == pages                                  # no browser tab
    expect(page.locator("text=Opened in research brain.")).to_be_visible()
    # no app window: the link opens in a tab, as before
    app_open["v"] = False
    page.evaluate("window.dispatchEvent(new Event('focus'))")
    page.wait_for_timeout(600)
    with ctx.expect_page(timeout=10000) as tab:
        page.click("#other-paper")
    assert tab.value.url.split("#")[1] == "note=smith-2020" or "note%3Dsmith-2020" in tab.value.url
    assert len(selected) == 1
    tab.value.close()
