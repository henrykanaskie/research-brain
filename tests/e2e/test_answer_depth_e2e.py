"""Library settings › AI usage › Answer depth, in Chromium (the Windows window is WebView2) and WebKit (the Mac
window is WKWebView): three choices, Fast, Standard (chosen when nothing was ever picked) and Deep, each with words
that say what it does; picking one is saved; a library saved with an old choice (Careful, Thorough) shows the one it
now means.

Run:  python -m pytest -q tests/e2e/test_answer_depth_e2e.py
"""
from __future__ import annotations

import json
import os
import urllib.request

import pytest

pytest.importorskip("playwright.sync_api")
from playwright.sync_api import expect, sync_playwright  # noqa: E402

from rb_testserver import run_server  # noqa: E402

SHOTS = os.environ.get("RB_E2E_SHOTS")  # a folder: a picture of the control is saved there


@pytest.fixture(scope="module")
def srv(tmp_path_factory):
    vault = tmp_path_factory.mktemp("depth") / "vault"
    with run_server(vault, env={"RB_WATCH": "0", "RB_CITES_ON_IMPORT": "0"}) as s:
        s.settings = vault.parent / f"rb-data-{vault.name}" / "settings.json"  # its app data folder (rb_testserver)
        yield s


@pytest.fixture(scope="module", params=["chromium", "webkit"])
def engine(request):
    with sync_playwright() as pw:
        try:
            b = getattr(pw, request.param).launch()
        except Exception as e:  # noqa: BLE001
            pytest.skip(f"no {request.param} for Playwright: {str(e).splitlines()[0]}")
        b.engine = request.param
        yield b
        b.close()


def _put(base, body):
    req = urllib.request.Request(base + "/api/ai-usage", method="PUT", headers={"Content-Type": "application/json"},
                                 data=json.dumps(body).encode())
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read())


def _open(engine, base):
    ctx = engine.new_context(viewport={"width": 1300, "height": 900}, service_workers="block")
    ctx.set_default_timeout(15_000)
    page = ctx.new_page()
    page.goto(base + "/")
    page.wait_for_function("window.__rb && window.__rb.S && window.__rbSettings")
    page.evaluate("window.__rbSettings.open('usage')")
    expect(page.locator("#ls-ai-usage")).to_be_visible()
    return ctx, page


def _choice(page, id_):
    return page.locator(f"#ls-answer-depth-{id_}")


def test_three_depths_standard_first_chosen_and_saved(engine, srv):
    base = srv.base
    _put(base, {"answer_depth": "standard"})
    ctx, page = _open(engine, base)
    try:
        radios = page.locator("input[name=ls-answer-depth]")
        expect(radios).to_have_count(3)
        assert radios.evaluate_all("rs => rs.map(r => r.value)") == ["fast", "standard", "deep"]
        expect(_choice(page, "standard")).to_be_checked()
        labels = {i: page.locator(f"label[for=ls-answer-depth-{i}]") for i in ("fast", "standard", "deep")}
        expect(labels["fast"]).to_contain_text("Fast")
        expect(labels["fast"]).to_contain_text("quickest")
        expect(labels["standard"]).to_contain_text("thinks a little before answering")
        expect(labels["deep"]).to_contain_text("reads more of your library first")
        for lab in labels.values():
            t = lab.inner_text()
            assert "\u2014" not in t and "\u2013" not in t and "topic" not in t.lower()
        for gone in ("careful", "thorough"):
            expect(_choice(page, gone)).to_have_count(0)
        if SHOTS:
            box = page.locator("#ls-ai-usage").locator("xpath=..")
            box.screenshot(path=os.path.join(SHOTS, f"answer-depth-{engine.engine}.png"))
        # picking one is saved, and the server then asks at that depth
        page.evaluate("window.__fast = document.querySelector('#ls-answer-depth-fast')")
        labels["deep"].click()
        expect(_choice(page, "deep")).to_be_checked()
        page.wait_for_function("fetch('/api/ai-usage').then(r => r.json()).then(j => j.answer_depth === 'deep')")
        # the controls are not drawn again by a save: one replaced under the next click chose nothing
        page.wait_for_timeout(300)  # (the page has its answer to the save by now)
        assert page.evaluate("window.__fast === document.querySelector('#ls-answer-depth-fast') && window.__fast.isConnected")
        labels["fast"].click()
        page.wait_for_function("fetch('/api/ai-usage').then(r => r.json()).then(j => j.answer_depth === 'fast')")
    finally:
        ctx.close()
        _put(base, {"answer_depth": "standard"})


def test_two_choices_in_quick_succession_keep_the_last(engine, srv):
    """Deep, then Fast before Deep's save came back: Fast is kept, on the server and on screen. (The two saves went
    out together and reached the server on two threads in either order; on GitHub's WebKit Deep was kept.) The first
    save is held here until the second choice is made, the order that lost."""
    base = srv.base
    _put(base, {"answer_depth": "standard"})
    ctx, page = _open(engine, base)
    held: list = []

    def hold_first(route):
        if route.request.method == "PUT" and not held:
            held.append(route)   # Deep's save, sent on when Fast has been picked
            return
        route.continue_()
    try:
        page.route("**/api/ai-usage", hold_first)
        labels = {i: page.locator(f"label[for=ls-answer-depth-{i}]") for i in ("fast", "deep")}
        labels["deep"].click()
        for _ in range(100):
            if held:
                break
            page.wait_for_timeout(50)
        assert held, "the first save was not sent"
        labels["fast"].click()
        page.wait_for_timeout(300)   # (Fast's save, sent now if nothing orders them, would get there first)
        held[0].continue_()
        now = lambda: json.loads(urllib.request.urlopen(base + "/api/ai-usage", timeout=5).read())["answer_depth"]  # noqa: E731
        for _ in range(50):
            if now() == "fast":
                break
            page.wait_for_timeout(100)
        page.wait_for_timeout(500)   # (and stays so: no late save after it)
        assert now() == "fast"
        expect(_choice(page, "fast")).to_be_checked()
    finally:
        page.unroute("**/api/ai-usage")
        ctx.close()
        _put(base, {"answer_depth": "standard"})


@pytest.mark.parametrize("old,now", [("thorough", "deep"), ("careful", "standard")])
def test_an_old_saved_depth_shows_what_it_now_means(engine, srv, old, now):
    base = srv.base
    _put(base, {"answer_depth": "fast"})  # (so the settings file exists)
    saved = json.loads(srv.settings.read_text(encoding="utf-8"))
    srv.settings.write_text(json.dumps({**saved, "answer_depth": old}), encoding="utf-8")  # as an older version left it
    ctx, page = _open(engine, base)
    try:
        expect(_choice(page, now)).to_be_checked()
    finally:
        ctx.close()
        _put(base, {"answer_depth": "standard"})
