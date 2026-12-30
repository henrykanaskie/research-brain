"""A region is one thing with one name: rename it on the map and the same name is in the Regions drawer, the chat's
region picker and the citation export list; a region the map only suggests says so and Keep as region keeps it.

Run:  python -m pytest -q tests/e2e/test_region_names_e2e.py
"""
from __future__ import annotations

import os

import pytest

pytest.importorskip("playwright.sync_api")
from playwright.sync_api import expect  # noqa: E402

from test_e2e import api, clear_vault, open_app  # noqa: E402


def _papers(server, title, abstract, n):
    return [api(server, "POST", "/api/notes", {"type": "paper", "title": f"{title} {i}", "abstract": abstract})["id"]
            for i in range(n)]


def _cluster(page, slug):
    return page.evaluate("(s) => (window.__rb.S.clusters || []).find((c) => c.topic && c.topic.slug === s)", slug)


def test_a_region_renamed_on_the_map_has_that_name_everywhere(ctx, server):
    clear_vault(server)
    ids = _papers(server, "Langmuir probe sheath", "langmuir probe sheath electron temperature plasma diagnostics", 3)
    _papers(server, "Stellar spectra of cool dwarfs", "cool dwarf stellar spectra metallicity exoplanet hosts", 3)
    t = api(server, "POST", "/api/topics", {"name": "Probes", "members": ids})
    page = open_app(ctx, server)
    page.wait_for_function("(s) => (window.__rb.S.clusters || []).some((c) => c.topic && c.topic.slug === s)", arg=t["slug"])
    c = _cluster(page, t["slug"])
    assert c["label"] == "Probes" and c["count"] == 3
    page.evaluate("(cid) => window.__rb.focusRegion(cid)", c["id"])
    bar = page.locator("#region-focus")
    expect(bar.locator(".rf-name")).to_have_text("Probes")
    expect(bar.locator("#rf-keep")).to_be_hidden()  # one of yours: nothing to keep
    bar.locator("#rf-rename").click()
    bar.locator(".rf-input").fill("Electric probes")
    bar.get_by_role("button", name="Save").click()
    expect(bar.locator(".rf-name")).to_have_text("Electric probes")
    # the Regions drawer
    page.locator("#btn-topics").click()
    expect(page.locator(".td-topic .t-name", has_text="Electric probes")).to_be_visible()
    expect(page.locator(".td-topic .t-name", has_text="Probes").filter(has_not_text="Electric")).to_have_count(0)
    page.keyboard.press("Escape")
    # the chat's region picker
    page.locator("#btn-chat").click()
    page.locator("#btn-chat-scope").click()
    page.locator(".cmp-scope-menu .chat-modes button[data-mode='topics']").click()
    expect(page.locator(".tp-sheet .tp-name", has_text="Electric probes")).to_be_visible()
    expect(page.locator(".tp-sheet .tp-n").first).to_contain_text("3 paper")
    page.keyboard.press("Escape")
    # the citation export list (Library settings > Citations)
    names = [r["name"] for r in api(server, "GET", "/api/topics")]
    assert "Electric probes" in names and "Probes" not in names


def test_a_suggested_region_says_so_and_keep_makes_it_one_of_yours(ctx, server):
    clear_vault(server)
    _papers(server, "Tokamak disruption prediction", "tokamak disruption prediction neural network", 4)
    page = open_app(ctx, server)
    page.wait_for_function("(window.__rb.S.clusters || []).some((c) => !c.topic && c.label)")
    c = page.evaluate("(window.__rb.S.clusters || []).find((c) => !c.topic && c.label)")
    page.evaluate("(cid) => window.__rb.focusRegion(cid)", c["id"])
    bar = page.locator("#region-focus")
    expect(bar.locator("#rf-sugg")).to_be_visible()
    expect(bar.locator("#rf-keep")).to_be_visible()
    name = bar.locator(".rf-name").inner_text()
    bar.locator("#rf-keep").click()
    page.wait_for_function("(window.__rb.S.clusters || []).some((c) => c.topic)")
    expect(bar.locator("#rf-keep")).to_be_hidden()
    expect(bar.locator(".rf-name")).to_have_text(name)
    assert name in [r["name"] for r in api(server, "GET", "/api/topics")]  # (clear_vault keeps regions from other tests)


def test_a_name_made_from_private_titles_says_so_and_can_be_let_out(ctx, server):
    clear_vault(server)
    for i in ("one", "two", "three", "four"):
        api(server, "POST", "/api/notes", {"type": "note", "title": f"Quokka paste {i}", "body": "cathode quokka paste " * 9, "private": True})
    paper = api(server, "POST", "/api/notes", {"type": "paper", "title": "Bread flour", "abstract": "Bread is baked from flour."})["id"]
    page = open_app(ctx, server)
    page.wait_for_function("(window.__rb.S.clusters || []).some((c) => !c.topic && /quokka/i.test(c.label))")
    c = page.evaluate("(window.__rb.S.clusters || []).find((c) => /quokka/i.test(c.label))")
    page.evaluate("(cid) => window.__rb.focusRegion(cid)", c["id"])
    page.locator("#rf-keep").click()
    page.wait_for_function("(window.__rb.S.clusters || []).some((c) => c.topic && /quokka/i.test(c.label))")
    [slug] = [t["slug"] for t in api(server, "GET", "/api/topics") if "quokka" in t["name"].lower()]
    api(server, "POST", f"/api/topics/{slug}/notes", {"ids": [paper]})
    page.locator("#btn-topics").click()
    page.locator(".td-topic .t-name", has_text="uokka").click()
    said = page.locator("#td-name-hidden")
    expect(said).to_contain_text("a hosted AI isn’t told it, nor the region’s description")
    # what would be sent with Suggest directions: neither is in it, and it says so
    page.locator("#td-directions").click()
    sent = page.locator(".dr-body")
    expect(sent).to_contain_text("Never sent (5)")  # the four notes, and the name with the description
    expect(sent).to_contain_text("The region’s name and description · the name may come from private titles")
    if os.environ.get("RB_E2E_SHOTS"):
        page.screenshot(path=os.path.join(os.environ["RB_E2E_SHOTS"], "directions-name-hidden.png"))
    page.get_by_role("button", name="Cancel", exact=True).click()
    said.get_by_role("button", name="Let AI use this name").click()
    expect(said).to_have_count(0)
    assert api(server, "GET", f"/api/topics/{slug}")["name_hidden"] is False


def test_the_page_opens_without_asking_for_each_region(ctx, server):
    """The page asked for every region by itself as it opened, and nothing else was answered meanwhile: seven seconds
    with sixty regions of 5,000 papers. Which papers a region holds comes with the list, and the graph's filter works."""
    clear_vault(server)
    slugs = {}
    for name in ("Probes", "Stars", "Cells"):
        ids = _papers(server, name, f"{name.lower()} measured", 2)
        slugs[api(server, "POST", "/api/topics", {"name": f"About {name}", "members": ids})["slug"]] = ids
    asked = []
    ctx.on("request", lambda r: asked.append(r.url.split("/api/topics/")[1]) if "/api/topics/" in r.url else None)
    page = open_app(ctx, server)
    page.wait_for_function("(n) => window.__rb.topicSets && window.__rb.topicSets.size >= n", arg=len(slugs))
    page.wait_for_load_state("networkidle")
    assert [a for a in asked if a.split("?")[0] in slugs] == []
    held = page.evaluate("() => Object.fromEntries([...window.__rb.topicSets].map(([k, v]) => [k, [...v].sort()]))")
    assert {k: held[k] for k in slugs} == {k: sorted(v) for k, v in slugs.items()}
    assert not page.errors
