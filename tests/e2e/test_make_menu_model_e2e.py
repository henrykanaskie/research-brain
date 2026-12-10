"""The Make menu per model, in Chromium and WebKit (static/makepicker.js, app/capability.py make_menu).

The menu says, for the chosen AI and model, what the saved record of its check found: a capable model gets the menu
as it always was; a weak model on this computer keeps every choice, and the ones it makes in a simpler form say so
in a few words, with why in the app's own tooltip; a model not checked yet gets the menu as it was and one quiet line
with a link to Settings. The menu follows a change of AI or model, while it is open and between openings, and never
starts a check or sends anything to an AI.

The AIs: the test server's stand-in Claude (a record of a check that passed everything is written into the app's
settings) and a stand-in Ollama server (tests/capability_standin.py) with a weak model, checked through the app's
own route, and a capable one that is never checked.

Run:  python -m pytest -q tests/e2e/test_make_menu_model_e2e.py   (RB_E2E_SHOTS=<dir> saves screenshots)
"""
from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

import pytest

pytest.importorskip("playwright.sync_api")
from playwright.sync_api import expect  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from capability_standin import standin  # noqa: E402
from rb_testserver import run_server  # noqa: E402

SHOTS = os.environ.get("RB_E2E_SHOTS")
CAPABLE = {"brief": True, "json": True, "page": True, "context": True, "images": True}


@pytest.fixture(scope="module", params=["chromium", "webkit"])
def browser(request):
    from playwright.sync_api import sync_playwright
    with sync_playwright() as pw:
        try:
            b = getattr(pw, request.param).launch()
        except Exception as e:  # noqa: BLE001
            pytest.skip(f"no {request.param} for Playwright: {str(e).splitlines()[0]}")
        b.engine = request.param
        yield b
        b.close()


@pytest.fixture(scope="module")
def server(tmp_path_factory, browser):
    vault = tmp_path_factory.mktemp("vault")
    with standin("good") as st:
        st.models = ["able-model:14b", "weak-model:1b"]
        st.modes = {"weak-model:1b": "weak"}
        st.vision = False
        with run_server(vault, env={"RB_OLLAMA_URL": st.url, "RB_AGENT": ""}, log_path=vault.parent / "server.log") as srv:
            yield {"base": srv.base, "data": Path(srv.data_dir), "standin": st}


@pytest.fixture()
def ctx(browser):
    c = browser.new_context(viewport={"width": 1280, "height": 860})
    yield c
    c.close()


def _shot(page, target, name, engine):
    if not SHOTS:
        return
    Path(SHOTS).mkdir(parents=True, exist_ok=True)
    for theme in ("light", "dark"):
        page.emulate_media(color_scheme=theme)
        page.wait_for_timeout(150)
        target.screenshot(path=str(Path(SHOTS) / f"make-menu-{name}-{engine}-{theme}.png"))
    page.emulate_media(color_scheme="light")


def _api(page, method, path, body=None):
    return page.evaluate("""async ([m, p, b]) => { const r = await fetch(p, b ? { method: m, headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(b) } : { method: m }); return { status: r.status, body: await r.json().catch(() => null) }; }""", [method, path, body])


def _use(page, agent, model=None):
    body = {"id": agent} if model is None else {"id": agent, "model": model}
    assert _api(page, "PUT", "/api/agents/active", body)["status"] == 200
    page.evaluate("window.__rb.loadStatus()")


def _menu(page):
    btn = page.locator("#btn-chat-make")
    if not page.locator(".mk-menu").count() or page.locator(".mk-menu").is_hidden():
        btn.click()
    menu = page.locator(".mk-menu")
    expect(menu).to_be_visible()
    return menu


def test_the_make_menu_says_what_the_chosen_model_can_do(ctx, server, browser):
    st = server["standin"]
    page = ctx.new_page()
    page.goto(server["base"] + "/")
    page.wait_for_function("window.__rb && window.__rb.S && window.__rbMake && window.__rbSettings")
    page.evaluate("document.querySelector('#btn-chat').click()")
    expect(page.locator("#btn-chat-make")).to_be_visible()

    # the weak model is checked once, through the app's own route (as the Settings button does)
    _use(page, "ollama", "weak-model:1b")
    assert _api(page, "POST", "/api/agents/capability/check", {"id": "ollama"})["status"] == 200
    end = time.monotonic() + 30
    while time.monotonic() < end:
        v = _api(page, "GET", "/api/agents/capability?id=ollama")["body"]
        if not v["running"] and v["source"] == "check":
            break
        page.wait_for_timeout(200)
    assert v["source"] == "check" and v["tier"] == "lite", v
    sent = len(st.seen)
    assert sent == 3                                    # the three made-up requests of the check, and nothing else
    # the hosted AI has a record of a check that passed everything
    f = server["data"] / "settings.json"
    s = json.loads(f.read_text(encoding="utf-8"))
    s.setdefault("agent_capabilities", {})["claude||"] = {"v": 1, "agent": "claude", "model": "", "can": CAPABLE,
                                                         "at": "2026-12-09T10:00:00", "requests": 4, "seconds": 6.0}
    f.write_text(json.dumps(s), encoding="utf-8")
    _use(page, "claude")
    assert _api(page, "GET", "/api/agents/capability")["body"]["source"] == "check"

    # a capable AI: the menu as it always was, nothing added
    menu = _menu(page)
    expect(menu.locator(".mk-item")).to_have_count(6)
    page.wait_for_timeout(400)
    expect(menu.locator(".mk-note")).to_have_count(0)
    expect(menu.locator(".mk-line")).to_have_count(0)
    expect(menu.locator('.mk-item[data-state="simpler"]')).to_have_count(0)
    _shot(page, menu, "capable", browser.engine)
    page.keyboard.press("Escape")
    expect(menu).to_be_hidden()

    # between openings: the weak model on this computer, chosen in the AI menu of the top bar
    page.locator("#status").click()
    page.locator(".agent-menu .am-row", has_text="Ollama").click()
    expect(page.locator("#status")).to_contain_text("weak-model:1b")
    menu = _menu(page)
    for kind, words in (("chart", "Fewer kinds of chart"), ("diagram", "Plain boxes and arrows"),
                        ("page", "Built by the app from a description, so simpler"), ("slides", "A short outline that the app designs")):
        item = menu.locator(f'.mk-item[data-make="{kind}"]')
        expect(item).to_have_attribute("data-state", "simpler")
        expect(item.locator(".mk-note")).to_contain_text(words)
    for kind in ("", "python"):
        expect(menu.locator(f'.mk-item[data-make="{kind}"] .mk-note')).to_have_count(0)
    expect(menu.locator(".mk-item")).to_have_count(6)
    expect(menu.locator(".mk-item[disabled], .mk-item[aria-disabled='true']")).to_have_count(0)  # nothing turned off
    expect(menu.locator('.mk-line[data-line="images"]')).to_have_text("This model does not read pictures you attach.")
    assert menu.locator("[title]").count() == 0                                               # never the plain tooltip
    # why, in the app's own tooltip
    menu.locator('.mk-item[data-make="page"]').hover()
    tip = page.locator("#rb-tip")
    expect(tip).to_be_visible()
    expect(tip).to_contain_text("the app builds it")
    _shot(page, menu, "weak", browser.engine)
    page.mouse.move(5, 5)
    # it is still a choice like any other
    menu.locator('.mk-item[data-make="page"]').click()
    expect(page.locator(".mk-chip")).to_contain_text("Interactive page")
    page.evaluate("window.__rbMake.set('')")

    # while the menu is open: a model nobody checked; the menu as it was and one quiet line
    menu = _menu(page)
    expect(menu.locator(".mk-note")).to_have_count(4)
    _use(page, "ollama", "able-model:14b")
    expect(menu.locator(".mk-note")).to_have_count(0)
    line = menu.locator('.mk-line[data-line="unchecked"]')
    expect(line).to_contain_text("Not checked yet what this model does well.")
    expect(menu).to_be_visible()
    box, btn = menu.bounding_box(), page.locator("#btn-chat-make").bounding_box()
    assert box["y"] + box["height"] <= btn["y"] + 1 or box["y"] >= btn["y"] + btn["height"] - 1   # placed again, off the button
    _shot(page, menu, "unchecked", browser.engine)
    text = menu.inner_text()
    assert "topic" not in text.lower() and chr(0x2014) not in text and chr(0x2013) not in text
    # the link opens Settings at the AI agent; nothing was checked or sent on the way
    line.locator(".mk-go").click()
    expect(menu).to_be_hidden()
    expect(page.locator("#library-settings")).to_be_visible()
    page.wait_for_timeout(800)
    assert len(st.seen) == sent, [(b.get("model"), str(b.get("messages"))[-120:]) for b in st.seen]
    v = _api(page, "GET", "/api/agents/capability?id=ollama")["body"]
    assert v["source"] == "known" and v["running"] is None
