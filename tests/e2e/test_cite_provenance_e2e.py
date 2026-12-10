"""The Cite list says where each paper's details came from (static/cite.js, app/provenance.py), in Chromium and
WebKit: a drawn mark and a word on every entry ("verified" with the registry on hover, "from the PDF", "from the
page", "from Zotero", "unconfirmed"), Unconfirmed lists only the entries no registry confirmed, and Look up asks the
registries for one (the Refresh metadata path) and the entry turns verified. The registries are a stub in the
server: nothing touches the network.

Run:  python -m pytest -q tests/e2e/test_cite_provenance_e2e.py   (RB_E2E_SHOTS=<dir> saves pictures)
"""
from __future__ import annotations

import os
from pathlib import Path

import pytest

from rb_testserver import run_server

try:
    from playwright.sync_api import expect, sync_playwright
except ImportError:  # pragma: no cover
    pytest.skip("playwright is not installed", allow_module_level=True)

ROOT = Path(__file__).resolve().parents[2]
SHOTS = os.environ.get("RB_E2E_SHOTS")

# the app with a library of six papers, one of each kind, and registries that know two DOIs and nothing else
MOCK = '''
import sys
sys.path.insert(0, {root!r})
from research_brain.server import app, store  # noqa: E402,F401
from research_brain import metadata  # noqa: E402

KNOWN = {{"10.1000/kinetic": "Kinetic simulations of Hall thrusters", "10.1000/typed": "Typed by hand with a DOI"}}


class Registry:
    def resolve(self, ids, **kw):
        t = KNOWN.get(ids.get("doi") or "")
        if not t:
            return None
        return {{"csl": {{"type": "article-journal", "title": t, "DOI": ids["doi"], "container-title": "Physics of Plasmas",
                          "author": [{{"family": "Boeuf", "given": "Jean-Pierre"}}], "issued": {{"date-parts": [[2018]]}}}},
                 "source": "crossref", "errors": []}}


metadata.resolver_for = lambda s: Registry()
if not store.all():
    a = store.create({{"type": "paper", "title": KNOWN["10.1000/kinetic"], "authors": ["Jean-Pierre Boeuf"], "year": 2018, "doi": "10.1000/kinetic"}})
    metadata.refresh(store, a["id"], force=True)
    store.create({{"type": "paper", "title": KNOWN["10.1000/typed"], "authors": ["Gus Gamma"], "year": 2004, "doi": "10.1000/typed"}})
    store.create({{"type": "paper", "title": "No registry has this one", "authors": ["Nell Nobody"], "year": 2006, "doi": "10.9999/unknown"}})
    p = store.create({{"type": "paper", "title": "Read from its own PDF", "authors": ["Pat Pdf"], "year": 2005}})
    store.pdf_path(p["id"]).parent.mkdir(parents=True, exist_ok=True)
    store.pdf_path(p["id"]).write_bytes(b"%PDF-1.4\\n%%EOF\\n")
    g = store.create({{"type": "paper", "title": "Scraped from the page", "authors": ["Bob Beta"], "year": 2002}})
    metadata.apply(store, g["id"], {{"csl": {{"type": "article", "title": "Scraped from the page"}}, "source": "page"}})
    store.create({{"type": "paper", "title": "Kept as Zotero has it", "authors": ["Zed Zotero"], "year": 2003, "zotero_key": "ABCD1234", "meta_source": "zotero"}})
'''


@pytest.fixture()  # a library of its own for each engine: looking a paper up changes it
def server(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("cite_prov")
    (tmp / "rb_mock_registry.py").write_text(MOCK.format(root=str(ROOT)), encoding="utf-8")
    env = {"RB_WATCH": "0", "RB_CITES_ON_IMPORT": "0", "RB_METADATA": "1", "RB_DETAILS_AUTO": "0",
           "PYTHONPATH": f"{tmp}{os.pathsep}{ROOT}"}
    with run_server(tmp / "vault", env=env, app="rb_mock_registry:app", cwd=tmp, log_path=tmp / "server.log") as srv:
        yield {"base": srv.base}


@pytest.mark.parametrize("engine", ["chromium", "webkit"])
def test_entries_show_where_their_details_came_from_and_the_unconfirmed_can_be_looked_up(server, engine):
    with sync_playwright() as pw:
        try:
            b = getattr(pw, engine).launch()
        except Exception as e:  # noqa: BLE001
            pytest.skip(f"no {engine} for Playwright: {str(e).splitlines()[0]}")
        ctx = b.new_context(viewport={"width": 1200, "height": 900}, bypass_csp=True)
        ctx.set_default_timeout(20_000)
        page = ctx.new_page()
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(server["base"] + "/")
        page.wait_for_function("window.__rb && window.__rb.S.nodes.size >= 6 && window.__rbCite")
        page.evaluate("window.__rbCite.open()")
        rows = page.locator("#cite-picker .ct-list li[data-id]")
        expect(rows).to_have_count(6)
        state = lambda title: rows.filter(has_text=title)  # noqa: E731
        # every entry has a mark and a word; the mark is drawn (an svg), never a letter or an emoji
        want = {"Kinetic simulations of Hall thrusters": ("verified", "verified"), "Typed by hand with a DOI": ("unconfirmed", "unconfirmed"),
                "No registry has this one": ("unconfirmed", "unconfirmed"), "Read from its own PDF": ("pdf", "from the PDF"),
                "Scraped from the page": ("page", "from the page"), "Kept as Zotero has it": ("zotero", "from Zotero")}
        for title, (st, label) in want.items():
            badge = state(title).locator(".ct-badge")
            expect(badge).to_have_attribute("data-state", st)
            expect(badge).to_have_text(label)
            expect(badge.locator("svg")).to_have_count(1)
            assert badge.locator("svg").bounding_box()["width"] >= 12
            expect(state(title).locator(".ct-look")).to_have_count(0 if st in ("verified", "zotero") else 1)
        # hovering says which registry confirmed it and when (the title, and the same words for a screen reader)
        tip = state("Kinetic simulations").locator(".ct-badge").get_attribute("title")
        assert tip.startswith("Details confirmed by Crossref on 20"), tip
        assert "Crossref" in state("Kinetic simulations").locator(".ct-badge").get_attribute("aria-label")
        assert "read from the PDF itself" in state("Read from its own PDF").locator(".ct-badge").get_attribute("title")
        unc = page.locator("#cite-picker .ct-unc")
        expect(unc).to_have_text("Unconfirmed4")
        expect(unc).to_have_attribute("aria-pressed", "false")
        if SHOTS:
            Path(SHOTS).mkdir(parents=True, exist_ok=True)
            page.locator("#cite-picker .ct-card").screenshot(path=f"{SHOTS}/cite-badges-{engine}.png")
        # the filter: only the entries no registry confirmed
        unc.click()
        expect(unc).to_have_attribute("aria-pressed", "true")
        expect(rows).to_have_count(4)
        expect(rows.locator(".ct-t")).to_have_text(["No registry has this one", "Read from its own PDF", "Scraped from the page", "Typed by hand with a DOI"])
        if SHOTS:
            page.locator("#cite-picker .ct-card").screenshot(path=f"{SHOTS}/cite-unconfirmed-{engine}.png")
        # Look up: the registries have this one, so it is confirmed and leaves the list; it was not selected by the click
        state("Typed by hand with a DOI").locator(".ct-look").click()
        expect(page.locator(".toast", has_text="was found: its details are confirmed")).to_be_visible()
        expect(rows).to_have_count(3)
        expect(unc).to_have_text("Unconfirmed3")
        expect(page.locator("#cite-picker .ct-n").first).to_have_text("Click papers to select them")
        # one no registry has stays, and says so
        state("No registry has this one").locator(".ct-look").click()
        expect(page.locator(".toast", has_text="No registry has “No registry has this one”")).to_be_visible()
        expect(rows).to_have_count(3)
        expect(state("No registry has this one").locator(".ct-look")).to_have_text("Look up")
        # back to every paper: the one looked up is verified now; typing still searches, with the filter off
        unc.click()
        expect(rows).to_have_count(6)
        expect(state("Typed by hand with a DOI").locator(".ct-badge")).to_have_attribute("data-state", "verified")
        page.locator("#cite-picker .ct-search").fill("Zotero")
        expect(rows).to_have_count(1)
        # the bibliography that is copied has no badge in it
        rows.first.click()
        prev = page.locator("#cite-picker .ct-prev")
        expect(prev).to_contain_text("Z. Zotero")
        assert "from Zotero" not in prev.inner_text() and "verified" not in prev.inner_text()
        if SHOTS:
            page.locator("#cite-picker .ct-card").screenshot(path=f"{SHOTS}/cite-after-{engine}.png")
        assert not errors, errors
        b.close()
