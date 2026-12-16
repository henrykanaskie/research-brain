"""Security mode in the page, in Chromium and WebKit (static/aimode.js, app/agents/policy.py).

Settings, Permissions, "What the AI may do": three presets read off three switches, Barebones on a new install, each
saying what it can and cannot do. Choosing Normal asks first, in the app's own dialog, which starts on Cancel
and says what changes; Cancel leaves secure. After "Switch to normal mode" a "Normal mode" chip stands by the
globe in the chat box, a web answer shows each search with its words while it runs and keeps them under the
answer, and a search redirect link is marked as a search result. Choosing Secure again asks nothing and takes
effect at once: the chip goes, and the same question is answered without the AI's own search.

The AI is a stand-in `agy` found through RB_ANTIGRAVITY_BIN: it searches only when its agent file allows
search_web, as the real one does (the lockdown itself: tests/test_agent_cli_adapters.py).

Run:  python -m pytest -q tests/e2e/test_ai_mode_e2e.py   (RB_E2E_SHOTS=<dir> saves screenshots)
"""
from __future__ import annotations

import json
import os
import sys
import urllib.request
from pathlib import Path

import pytest

pytest.importorskip("playwright.sync_api")
from playwright.sync_api import expect  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from rb_testserver import run_server  # noqa: E402

SHOTS = os.environ.get("RB_E2E_SHOTS")
REDIRECT = "https://vertexaisearch.cloud.google.com/grounding-api-redirect/AUZIYQE-stand-in"

STANDIN = r'''#!__PY__
import json, os, sys, time
argv = sys.argv[1:]
if argv[:1] == ["--version"]:
    print("1.5.27"); sys.exit(0)
if argv[:1] == ["models"]:
    print("Fetching available models...\ngemini-4-hydrogen-high\tGemini 4 Hydrogen (High)"); sys.exit(0)
sys.stdin.reconfigure(encoding="utf-8")
sys.stdin.read()
def out(o):
    print(json.dumps(o), flush=True)
try:
    web = "tools: [search_web]" in open(os.path.join(".agents", "agents", "rb.md"), encoding="utf-8").read()
except OSError:
    web = False
out({"event": "init", "init": {"agent": "rb", "permission_mode": "strict", "tools": ["manage_task", "search_web"]}})
if web:
    for n, q in ((1, "sheath edge ion speed"), (2, "Bohm criterion review")):
        step = {"step_index": n, "step_type": "tool", "tool_name": "search_web",
                "tool_info": {"name": "search_web", "parameters": {"query": q}}}
        out({"event": "step_update", "step_update": dict(step, state="ACTIVE")})
        time.sleep(1.5)
        out({"event": "step_update", "step_update": dict(step, state="DONE")})
    text = "The ion speed at the sheath edge is the sound speed [aps.org](__REDIRECT__)."
else:
    text = "Answered without a search of its own."
out({"event": "step_update", "step_update": {"step_type": "agent_response", "text_delta": text}})
out({"event": "result", "result": {"status": "SUCCESS", "response": text}})
'''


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
def server(tmp_path_factory):
    d = tmp_path_factory.mktemp("agy-bin")
    exe = d / "agy.py"
    exe.write_text(STANDIN.replace("__PY__", sys.executable).replace("__REDIRECT__", REDIRECT), encoding="utf-8")
    exe.chmod(0o755)
    vault = tmp_path_factory.mktemp("vault")
    env = {"RB_ANTIGRAVITY_BIN": str(exe), "RB_FAKE_CLAUDE": "", "RB_AGENT": "antigravity", "RB_LIVE_CHAT": "0"}
    with run_server(vault, env=env, log_path=vault.parent / "server.log") as srv:
        yield {"base": srv.base, "vault": vault}


def api(server, method, path, body=None):
    req = urllib.request.Request(server["base"] + path, method=method,
                                 data=None if body is None else json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.load(r)


def _shot(target, name, engine):
    if SHOTS:
        Path(SHOTS).mkdir(parents=True, exist_ok=True)
        target.screenshot(path=str(Path(SHOTS) / f"ai-mode-{name}-{engine}.png"))


def _settings(page):
    page.evaluate("window.__rbSettings.open()")
    dlg = page.locator("#library-settings")
    dlg.locator("#ls-tab-privacy").click()
    box = dlg.locator("#ls-ai-mode")
    expect(box).to_be_visible()
    return dlg, box


def _ask(page, text):
    box = page.locator("#chat-input")
    box.fill(text)
    box.press("Enter")


@pytest.mark.skipif(os.name == "nt", reason="the stand-in CLI is a script with a #! line")
def test_settings_choice_confirmation_chip_and_search_steps(ctx, server, browser):
    engine = getattr(browser, "engine", "chromium")
    api(server, "PUT", "/api/agents/mode", {"mode": "secure"})
    api(server, "PUT", "/api/privacy/settings", {"web_search": False, "web_with_attachments": True})
    api(server, "PUT", "/api/video/studio/settings", {"enabled": False})
    api(server, "PUT", "/api/pages/settings", {"internet": False})
    assert api(server, "GET", "/api/agents")["active"] == "antigravity"
    page = ctx.new_page()
    page.set_viewport_size({"width": 1180, "height": 860})
    errors = []
    page.on("pageerror", lambda e: "EvalError" in str(e) or errors.append(str(e)))
    page.goto(server["base"] + "/")
    page.wait_for_function("window.__rb && window.__rb.S && window.__rbAiMode && window.__rbSettings")

    # ---- Settings, Permissions: three presets and the four switches they are read from; Barebones on a new install
    dlg, box = _settings(page)
    expect(box.locator(".ls-h")).to_have_text("What the AI may do")
    bare, adv, custom = (box.locator(f"input[value={v}]") for v in ("barebones", "advanced", "custom"))
    web, own, studio, pagenet = (box.locator(f"#am-{k}") for k in ("web", "own", "studio", "pagenet"))
    expect(bare).to_be_checked()
    for c in (web, own, studio, pagenet):
        expect(c).not_to_be_checked()
    labels = box.locator("label.ls-check")
    expect(labels).to_have_count(7)
    expect(labels.nth(0)).to_contain_text("Barebones (recommended)")
    expect(labels.nth(0)).to_contain_text("The AI only writes text. It cannot open, change or send your files, run programs or use add-ons.")
    expect(labels.nth(1)).to_contain_text("Advanced")
    expect(labels.nth(2)).to_contain_text("Custom")
    expect(labels.nth(3)).to_contain_text("For other AIs the app searches published papers.")
    expect(labels.nth(4)).to_contain_text("Antigravity searches the web itself")
    expect(labels.nth(4)).to_contain_text("stops the answer if the AI tries anything but a web search")
    expect(labels.nth(5)).to_contain_text("inside a sandbox held to one temporary folder")
    # (added 2026-12-15, the owner: a setting to "have full features, and assume the same risk")
    expect(labels.nth(6)).to_contain_text("Interactive pages may use the internet")
    expect(labels.nth(6)).to_contain_text("it cannot read your library, your files or this app")
    expect(labels.nth(6)).to_contain_text("could send what is written in it")
    for bad in ("\u2014", "\u2013", "topic", "artifact"):
        assert bad not in box.inner_text()
    expect(own).to_be_disabled()                                  # nothing to search with until the globe may be used
    box.scroll_into_view_if_needed()
    _shot(dlg, "settings-secure", engine)

    # ---- a mix of your own: web search is switched on at once, and the choice reads Custom
    web.check()
    expect(custom).to_be_checked()
    expect(own).to_be_enabled()
    page.wait_for_function("window.__rbAiMode.on.web === true")
    assert api(server, "GET", "/api/privacy")["settings"]["web_search"] is True
    assert api(server, "GET", "/api/agents/mode")["mode"] == "secure"

    # ---- Antigravity's own search asks first; the dialog starts on Cancel and says what changes
    own.click()
    modal = page.locator("#modal")
    expect(modal).to_be_visible()
    expect(page.locator("#modal-title")).to_have_text("Let Antigravity search the web itself?")
    said = page.locator("#modal-text").inner_text()
    for words in ("What changes: with the globe on, Antigravity may search the web itself",
                  "stops the answer if the AI tries anything but a web search",
                  "What stays the same: no AI can open, change or send your files, run programs, open a web address, "
                  "use add-ons or start other agents", "Private notes are never sent", "switch it off at any time"):
        assert words in said, words
    assert "\u2014" not in said and "\u2013" not in said
    expect(page.locator("#modal-ok")).to_have_text("Let it search")
    page.wait_for_function("document.activeElement && document.activeElement.id === 'modal-cancel'")
    expect(own).not_to_be_checked()                               # nothing has changed yet
    assert api(server, "GET", "/api/agents/mode")["mode"] == "secure"
    card = modal.locator(".modal-card")
    vb, cb = page.viewport_size, card.bounding_box()
    assert cb["x"] >= 0 and cb["y"] >= 0 and cb["x"] + cb["width"] <= vb["width"] and cb["y"] + cb["height"] <= vb["height"]
    _shot(page, "confirm", engine)
    page.keyboard.press("Enter")                                  # Enter on the focused button: Cancel
    expect(modal).to_be_hidden()
    expect(own).not_to_be_checked()
    assert api(server, "GET", "/api/agents/mode")["mode"] == "secure"
    own.click()                                                   # Escape cancels too
    expect(modal).to_be_visible()
    page.keyboard.press("Escape")
    expect(modal).to_be_hidden()
    assert api(server, "GET", "/api/agents/mode")["mode"] == "secure"

    # ---- yes: Antigravity may search (the app's normal mode)
    own.click()
    expect(modal).to_be_visible()
    page.locator("#modal-ok").click()
    expect(modal).to_be_hidden()
    expect(own).to_be_checked()
    expect(custom).to_be_checked()
    page.wait_for_function("window.__rbAiMode.mode === 'normal'")
    assert api(server, "GET", "/api/agents/mode")["mode"] == "normal"
    _shot(dlg, "settings-normal", engine)
    page.keyboard.press("Escape")
    expect(dlg).to_be_hidden()

    # ---- the globe tooltip reflects normal/advanced mode, with no floating pill cluttering the composer
    page.evaluate("window.__rb.chatGeneral()")
    globe = page.locator("#btn-chat-web")
    expect(globe).to_be_visible()
    assert page.locator("#chat-mode-chip").count() == 0
    if globe.get_attribute("aria-pressed") != "true":
        globe.click()
    expect(globe).to_have_attribute("aria-pressed", "true")
    assert "may search the web" in (globe.get_attribute("title") or "") and "Settings" in (globe.get_attribute("title") or "")
    _shot(page.locator("#chat-form"), "chip", engine)
    _ask(page, "How fast are ions at the sheath edge?")
    log = page.locator("#chat-log")
    expect(log).to_contain_text("Searching the web: sheath edge ion speed", timeout=30_000)
    expect(log).to_contain_text("Searching the web: Bohm criterion review", timeout=30_000)
    _shot(page, "searching", engine)
    answer = log.locator(".msg.assistant").last
    expect(answer).to_contain_text("The ion speed at the sheath edge is the sound speed", timeout=60_000)
    link = answer.locator(f"a[href='{REDIRECT}']")
    expect(link).to_have_text("aps.org (search result)")          # named for the site, marked as what it is
    expect(answer).not_to_contain_text("grounding-api-redirect")  # the redirect's address is not shown as the page's
    expect(answer).to_contain_text("searched the web 2 times")
    expect(answer).to_contain_text("sheath edge ion speed")
    expect(answer).to_contain_text("Bohm criterion review")
    _shot(page, "answer", engine)

    # ---- switched off again: no question asked, at once
    dlg, box = _settings(page)
    box.locator("#am-own").click()
    page.wait_for_function("window.__rbAiMode.mode === 'secure'")
    expect(page.locator("#modal")).to_be_hidden()
    assert api(server, "GET", "/api/agents/mode")["mode"] == "secure"
    page.keyboard.press("Escape")
    expect(dlg).to_be_hidden()
    assert page.locator("#chat-mode-chip").count() == 0
    _ask(page, "And at a floating wall?")
    answer = log.locator(".msg.assistant").last
    expect(answer).to_contain_text("Answered without a search of its own.", timeout=60_000)
    expect(answer).not_to_contain_text("searched the web")
    assert not errors, errors


@pytest.mark.skipif(os.name == "nt", reason="the stand-in CLI is a script with a #! line")
def test_presets_switch_everything_and_the_globe_asks_on_first_use(ctx, server, browser):
    """Advanced asks once and turns all four switches on, Barebones turns them all off at once, and a switch
    changed by hand reads Custom. With web search off, pressing the globe asks instead of sending you to Settings:
    Cancel changes nothing, yes switches web search on and turns the globe on for the question."""
    api(server, "PUT", "/api/agents/mode", {"mode": "secure"})
    api(server, "PUT", "/api/privacy/settings", {"web_search": False})
    api(server, "PUT", "/api/video/studio/settings", {"enabled": False})
    api(server, "PUT", "/api/pages/settings", {"internet": False})
    page = ctx.new_page()
    page.set_viewport_size({"width": 1180, "height": 860})
    errors = []
    page.on("pageerror", lambda e: "EvalError" in str(e) or errors.append(str(e)))
    page.goto(server["base"] + "/")
    page.wait_for_function("window.__rb && window.__rb.S && window.__rbAiMode && window.__rbSettings")
    on = lambda: (api(server, "GET", "/api/privacy")["settings"]["web_search"],            # noqa: E731
                  api(server, "GET", "/api/agents/mode")["mode"] == "normal",
                  api(server, "GET", "/api/video/studio/status")["enabled"],
                  api(server, "GET", "/api/pages/settings")["internet"])
    modal = page.locator("#modal")

    def settled(want):
        """The switches on the server, once the saves a click started have landed (a radio shows checked at once,
        its saves take a moment), and still so a moment later (no save from before landing after them)."""
        for _ in range(100):
            if on() == want:
                break
            page.wait_for_timeout(100)
        page.wait_for_timeout(300)
        assert on() == want

    # ---- the globe, first use
    page.evaluate("window.__rb.chatGeneral()")
    globe = page.locator("#btn-chat-web")
    expect(globe).to_be_visible()
    globe.click()
    expect(modal).to_be_visible()
    expect(page.locator("#modal-title")).to_have_text("Let the AI search the web?")
    assert "Private items never go along" in page.locator("#modal-text").inner_text()
    page.wait_for_function("document.activeElement && document.activeElement.id === 'modal-cancel'")
    page.keyboard.press("Enter")
    expect(modal).to_be_hidden()
    expect(globe).to_have_attribute("aria-pressed", "false")
    settled((False, False, False, False))
    globe.click()
    page.locator("#modal-ok").click()
    expect(modal).to_be_hidden()
    expect(globe).to_have_attribute("aria-pressed", "true")
    settled((True, False, False, False))
    globe.click()                                                 # allowed now: no question, it just turns off
    expect(modal).to_be_hidden()
    expect(globe).to_have_attribute("aria-pressed", "false")

    # ---- Settings shows that as a mix; Advanced asks, then everything is on
    dlg, box = _settings(page)
    bare, adv, custom = (box.locator(f"input[value={v}]") for v in ("barebones", "advanced", "custom"))
    expect(custom).to_be_checked()
    expect(box.locator("#am-web")).to_be_checked()
    adv.click()
    expect(modal).to_be_visible()
    expect(page.locator("#modal-title")).to_have_text("Switch everything on?")
    expect(custom).to_be_checked()                                # nothing has changed yet
    page.keyboard.press("Escape")
    expect(modal).to_be_hidden()
    settled((True, False, False, False))
    adv.click()
    page.locator("#modal-ok").click()
    expect(modal).to_be_hidden()
    expect(adv).to_be_checked()
    for k in ("web", "own", "studio", "pagenet"):
        expect(box.locator(f"#am-{k}")).to_be_checked()
    settled((True, True, True, True))

    # ---- one switch off by hand: Custom; web search off takes Antigravity's own search with it
    box.locator("#am-studio").uncheck()
    expect(custom).to_be_checked()
    settled((True, True, False, True))
    box.locator("#am-pagenet").uncheck()                         # off at once, no question
    expect(modal).to_be_hidden()
    settled((True, True, False, False))
    box.locator("#am-web").uncheck()
    expect(bare).to_be_checked()
    expect(box.locator("#am-own")).not_to_be_checked()
    expect(box.locator("#am-own")).to_be_disabled()
    settled((False, False, False, False))

    # ---- pages on the internet asks first, and Cancel changes nothing
    box.locator("#am-pagenet").click()
    expect(modal).to_be_visible()
    expect(page.locator("#modal-title")).to_have_text("Let interactive pages use the internet?")
    said = page.locator("#modal-text").inner_text()
    for words in ("could send what is written in it to a server on the internet",
                  "It cannot read your library, your files, this app or anything else on this computer"):
        assert words in said, words
    page.keyboard.press("Escape")
    expect(modal).to_be_hidden()
    expect(box.locator("#am-pagenet")).not_to_be_checked()
    settled((False, False, False, False))
    box.locator("#am-pagenet").click()
    page.locator("#modal-ok").click()
    expect(custom).to_be_checked()
    settled((False, False, False, True))

    # ---- Barebones from a mix: at once, no question
    box.locator("#am-studio").check()
    expect(custom).to_be_checked()
    bare.click()
    expect(modal).to_be_hidden()
    expect(bare).to_be_checked()
    expect(box.locator("#am-studio")).not_to_be_checked()
    settled((False, False, False, False))
    assert not errors, errors
