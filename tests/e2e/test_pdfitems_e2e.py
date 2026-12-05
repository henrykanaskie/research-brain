"""A paper's tables and equations in the page (static/pdfitems.js, app/pdfitems_api.py): the list on the
paper's page, Copy as CSV and as markdown, a chart from a table, the equation's picture and its jump to the
page in the viewer, a table of low confidence shown as its picture, a scan that says it is not searched, and
an anchor in an answer that opens the item.

Run:  python -m pytest -q tests/e2e/test_pdfitems_e2e.py        (RB_E2E_SHOTS=<folder> keeps screenshots)
"""
from __future__ import annotations

import csv
import io
import json
import os
import sys
import urllib.request
from pathlib import Path

import pytest

pytest.importorskip("playwright.sync_api")
pytest.importorskip("reportlab")
from playwright.sync_api import expect, sync_playwright  # noqa: E402

from rb_testserver import run_server  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import pdfitems_fixture as fx  # noqa: E402
from ocr_fixture import make_scanned_pdf  # noqa: E402

ENGINES = ["chromium", "webkit"]
SHOTS = os.environ.get("RB_E2E_SHOTS")

# what a copy wrote (the clipboard API is turned off so the copy event carries it, the path the Mac window takes)
RECORD = """() => {
  try { Object.defineProperty(navigator, 'clipboard', { value: undefined, configurable: true }); } catch (e) {}
  window.__clip = {};
  const set = DataTransfer.prototype.setData;
  DataTransfer.prototype.setData = function (t, v) { window.__clip[t] = v; return set.call(this, t, v); };
}"""


def _call(base, method, path, body=None):
    req = urllib.request.Request(base + path, method=method, data=None if body is None else json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.load(r)


def _paper(srv, pdf: Path, title: str) -> str:
    import requests
    nid = _call(srv.base, "POST", "/api/notes", {"type": "paper", "title": title, "abstract": "A paper with tables."})["id"]
    r = requests.post(srv.base + f"/api/notes/{nid}/pdf", files={"file": (pdf.name, pdf.read_bytes(), "application/pdf")},
                      headers=srv.headers(), timeout=60)
    assert r.ok, r.text
    return nid


@pytest.fixture(scope="module")
def srv(tmp_path_factory):
    root = tmp_path_factory.mktemp("pdfitems")
    with run_server(root / "vault", env={"RB_WATCH": "0", "RB_CITES_ON_IMPORT": "0"}) as s:
        fx.make_paper(root / "paper.pdf")
        fx.make_messy(root / "messy.pdf")
        make_scanned_pdf(root / "scan.pdf")
        s.paper = _paper(s, root / "paper.pdf", "Propellant choice for low power Hall thrusters")
        s.messy = _paper(s, root / "messy.pdf", "Notes on each run")
        s.scan = _paper(s, root / "scan.pdf", "A scanned benchmark")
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
    page.wait_for_function("!!(window.__rb && window.__rb.openNote && window.__rbPdfItems && window.RBFigures)", timeout=30000)
    return b, page


def _section(page, nid):
    page.evaluate("(id) => window.__rb.openNote(id)", nid)
    sec = page.locator(f"#pi-sec[data-paper='{nid}']")
    expect(sec).to_be_visible()
    expect(sec.locator("summary")).to_contain_text("Tables and equations")
    return sec


def _shot(page, name):
    if SHOTS:
        os.makedirs(SHOTS, exist_ok=True)
        page.screenshot(path=f"{SHOTS}/{name}.png")


def _clean(text: str):
    assert "\u2014" not in text and "\u2013" not in text and "topic" not in text.lower(), text


@pytest.mark.parametrize("engine", ENGINES)
def test_the_list_on_a_papers_page(srv, engine):
    with sync_playwright() as pw:
        b, page = _open(pw, engine, srv)
        page.evaluate(RECORD)
        sec = _section(page, srv.paper)
        assert sec.get_attribute("open") is None                 # closed until you open it
        sec.locator("summary").click()
        expect(sec).to_have_attribute("data-state", "ready", timeout=30000)
        assert (sec.get_attribute("data-tables"), sec.get_attribute("data-equations")) == ("3", "2")
        expect(sec.locator("summary .n")).to_have_text("5")
        items = sec.locator(".pi-item")
        assert items.evaluate_all("els => els.map(e => e.querySelector('.pi-label').textContent + ' ' + e.querySelector('.pi-page').textContent)") == [
            "Table 3 p. 1", "Eq. (7) p. 2", "Eq. (8) p. 2", "Table 2 p. 3", "Table 5 p. 3"]
        # a table: its caption and its rows as the PDF prints them
        t2 = sec.locator(".pi-item", has=page.locator(".pi-label", has_text="Table 2"))
        expect(t2.locator(".pi-cap")).to_have_text(fx.BOOKTABS_CAPTION)
        cells = t2.locator(".pi-table tr").evaluate_all("rows => rows.map(r => [...r.children].map(c => c.textContent))")
        assert cells == fx.BOOKTABS
        # Copy as CSV, Copy as markdown
        t2.locator("[data-act='pi-copy-csv']").click()
        page.wait_for_function("window.__clip['text/plain']")
        assert list(csv.reader(io.StringIO(page.evaluate("window.__clip['text/plain']")))) == fx.BOOKTABS
        page.evaluate("window.__clip = {}")
        t2.locator("[data-act='pi-copy-md']").click()
        page.wait_for_function("window.__clip['text/plain']")
        md = page.evaluate("window.__clip['text/plain']")
        assert md.splitlines()[0] == "| Propellant | Power (kW) | Thrust (mN) | Efficiency (%) |" and "| Xenon | 1.35 | 83.1 ± 0.4 | 52.3 ± 1.1 |" in md
        # Save CSV hands the same text to the app's one way of saving a file
        page.evaluate("window.__saved = null; window.RBBlocks.saveFile = (name, mime, data) => { window.__saved = { name, mime, data }; return true; }")
        t2.locator("[data-act='pi-save-csv']").click()
        saved = page.evaluate("window.__saved")
        assert saved["name"] == "Table-2.csv" and saved["mime"] == "text/csv"
        assert list(csv.reader(io.StringIO(saved["data"]))) == fx.BOOKTABS
        # a chart drawn from the table by the figures code
        t2.locator("[data-act='pi-chart']").click()
        expect(t2.locator(".pi-chart svg").first).to_be_visible(timeout=20000)
        assert t2.locator(".pi-chart").inner_text().count("Xenon") >= 1
        _shot(page, f"pdfitems-list-{engine}")
        # an equation: the picture cropped from the page, and the jump to its page
        e7 = sec.locator(".pi-item", has=page.locator(".pi-label", has_text="Eq. (7)"))
        e7.scroll_into_view_if_needed()
        img = e7.locator("img.pi-img")
        page.wait_for_function("(i) => i.complete && i.naturalWidth > 200", arg=img.element_handle())
        w, h = img.evaluate("i => [i.naturalWidth, i.naturalHeight]")
        assert w > 4 * h                                           # one line of an equation with its number, not a page
        jump = e7.locator("[data-act='pi-page']")
        assert jump.get_attribute("href") == f"/viewer/{srv.paper}#page=2"
        with page.context.expect_page() as popup:
            jump.click()
        viewer = popup.value
        viewer.wait_for_url(f"**/viewer/{srv.paper}#page=2")
        _clean(sec.inner_text())
        assert page.errors == []
        # opened again, the list comes from what was kept: the count shows before the section is opened
        page.evaluate("(id) => window.__rb.openNote(id)", srv.messy)
        sec = _section(page, srv.paper)
        expect(sec.locator("summary .n")).to_have_text("5")
        b.close()


@pytest.mark.parametrize("engine", ENGINES)
def test_a_table_of_low_confidence_is_its_picture_and_a_scan_says_so(srv, engine):
    with sync_playwright() as pw:
        b, page = _open(pw, engine, srv)
        sec = _section(page, srv.messy)
        sec.locator("summary").click()
        expect(sec).to_have_attribute("data-state", "ready", timeout=30000)
        item = sec.locator(".pi-item")
        expect(item).to_have_count(1)
        expect(item).to_have_attribute("data-confidence", "low")
        expect(item.locator(".pi-low")).to_have_text("Low confidence")
        expect(item.locator(".pi-table")).to_have_count(0)                  # no numbers that may be wrong
        expect(item.locator("[data-act='pi-copy-csv']")).to_have_count(0)
        expect(item).to_contain_text("could not be read with confidence")
        img = item.locator("img.pi-img")
        page.wait_for_function("(i) => i.complete && i.naturalWidth > 300", arg=img.element_handle())
        assert item.locator("[data-act='pi-page']").get_attribute("href") == f"/viewer/{srv.messy}#page=1"
        _shot(page, f"pdfitems-low-{engine}")
        _clean(sec.inner_text())
        # opened while the page's first look at what is kept is still out (a slow answer): it is read all the same
        page.evaluate("""() => {
          const f = window.fetch;
          window.fetch = (u, o) => (String(u).includes('/api/pdfitems/') && !String(u).includes('build=1')
            ? new Promise((r) => setTimeout(r, 800)).then(() => f(u, o)) : f(u, o));
        }""")
        sec = _section(page, srv.scan)
        sec.locator("summary").click()
        expect(sec).to_have_attribute("data-state", "ready", timeout=30000)
        expect(sec.locator(".pi-item")).to_have_count(0)
        expect(sec).to_contain_text("This PDF is a scan")
        expect(sec).to_contain_text("no text layer")
        _clean(sec.inner_text())
        assert page.errors == []
        b.close()


@pytest.mark.parametrize("engine", ENGINES)
def test_an_anchor_in_an_answer_opens_the_item(srv, engine):
    """[Eq. (7), p. 2] in an answer (the paper's text holds it in place of the equation) is a link; it shows the
    equation's picture under the line, with the jump to the page. The paper is the one cited beside it."""
    with sync_playwright() as pw:
        b, page = _open(pw, engine, srv)
        page.locator("#btn-chat").click()
        expect(page.locator("#chat-log")).to_be_visible()
        page.evaluate("""(id) => {
          const log = document.getElementById('chat-log');
          const msg = document.createElement('div');
          msg.className = 'msg assistant';
          msg.innerHTML = '<div class="machine"><div class="msg-body md"><p>The thrust is given by [Eq. (7), p. 2] '
            + '<a class="cite linked" data-cid="' + id + '" data-cpage="2" href="/viewer/' + id + '#page=2">the paper</a>, and the values are in [Table 2, p. 3].</p>'
            + '<p><code>[Eq. (8), p. 2]</code> in code stays as it is.</p></div></div>';
          log.appendChild(msg);
        }""", srv.paper)
        anchors = page.locator("#chat-log a.pi-anchor")
        expect(anchors).to_have_count(2)
        assert anchors.all_inner_texts() == ["[Eq. (7), p. 2]", "[Table 2, p. 3]"]
        text = page.locator("#chat-log .msg-body").inner_text()
        assert "given by [Eq. (7), p. 2] the paper, and the values are in [Table 2, p. 3]." in " ".join(text.split())
        anchors.nth(0).click()
        pop = page.locator("#chat-log .pi-pop").first
        expect(pop.locator(".pi-label")).to_have_text("Eq. (7)", timeout=30000)
        img = pop.locator("img.pi-img")
        page.wait_for_function("(i) => i.complete && i.naturalWidth > 200", arg=img.element_handle())
        assert pop.locator("[data-act='pi-page']").get_attribute("href") == f"/viewer/{srv.paper}#page=2"
        anchors.nth(1).click()
        table = page.locator("#chat-log .pi-pop[data-label='Table 2']")
        expect(table.locator(".pi-table tr")).to_have_count(len(fx.BOOKTABS), timeout=30000)
        _shot(page, f"pdfitems-anchor-{engine}")
        anchors.nth(0).click()                                     # again: it closes
        expect(page.locator("#chat-log .pi-pop")).to_have_count(1)
        assert page.errors == []
        b.close()
