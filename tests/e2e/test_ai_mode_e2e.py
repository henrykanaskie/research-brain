"""Security mode in the page, in Chromium and WebKit (static/aimode.js, app/agents/policy.py).

Settings, AI and privacy, "What the AI may do": two choices, Secure (chosen on a new install) and Normal, each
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
    dlg.locator(".ls-tab", has_text="AI and privacy").click()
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
    api(server, "PUT", "/api/privacy/settings", {"web_search": True, "web_with_attachments": True})
    assert api(server, "GET", "/api/agents")["active"] == "antigravity"
    page = ctx.new_page()
    page.set_viewport_size({"width": 1180, "height": 860})
    errors = []
    page.on("pageerror", lambda e: "EvalError" in str(e) or errors.append(str(e)))
    page.goto(server["base"] + "/")
    page.wait_for_function("window.__rb && window.__rb.S && window.__rbAiMode && window.__rbSettings")

    # ---- Settings: two choices in plain words, secure chosen
    dlg, box = _settings(page)
    expect(box.locator(".ls-h")).to_have_text("What the AI may do")
    secure, normal = box.locator("input[value=secure]"), box.locator("input[value=normal]")
    expect(secure).to_be_checked()
    expect(normal).not_to_be_checked()
    labels = box.locator("label.ls-check")
    expect(labels).to_have_count(2)
    expect(labels.nth(0)).to_contain_text("Secure (recommended)")
    expect(labels.nth(0)).to_contain_text("The AI only writes text. It cannot open, change or send your files, run programs or use add-ons.")
    expect(labels.nth(0)).to_contain_text("For other AIs the app searches published papers.")
    expect(labels.nth(1)).to_contain_text("Normal")
    expect(labels.nth(1)).to_contain_text("an AI with its own web search may use it when you turn on the globe (now: Antigravity)")
    expect(labels.nth(1)).to_contain_text("stops the answer if the AI tries anything but a web search")
    for bad in ("\u2014", "\u2013", "topic"):
        assert bad not in box.inner_text()
    box.scroll_into_view_if_needed()
    _shot(dlg, "settings-secure", engine)

    # ---- choosing Normal asks first; the dialog starts on Cancel and says what changes
    normal.click()
    modal = page.locator("#modal")
    expect(modal).to_be_visible()
    expect(page.locator("#modal-title")).to_have_text("Switch to normal mode?")
    said = page.locator("#modal-text").inner_text()
    for words in ("What changes: with the globe on, Antigravity may search the web itself",
                  "stops the answer if the AI tries anything but a web search",
                  "What stays the same: no AI can open, change or send your files, run programs, open a web address, "
                  "use add-ons or start other agents", "Private notes are never sent", "switch back to secure at any time"):
        assert words in said, words
    assert "\u2014" not in said and "\u2013" not in said
    expect(page.locator("#modal-ok")).to_have_text("Switch to normal mode")
    page.wait_for_function("document.activeElement && document.activeElement.id === 'modal-cancel'")
    expect(secure).to_be_checked()                                # nothing has changed yet
    assert api(server, "GET", "/api/agents/mode")["mode"] == "secure"
    card = modal.locator(".modal-card")
    vb, cb = page.viewport_size, card.bounding_box()
    assert cb["x"] >= 0 and cb["y"] >= 0 and cb["x"] + cb["width"] <= vb["width"] and cb["y"] + cb["height"] <= vb["height"]
    _shot(page, "confirm", engine)
    page.keyboard.press("Enter")                                  # Enter on the focused button: Cancel
    expect(modal).to_be_hidden()
    expect(secure).to_be_checked()
    expect(normal).not_to_be_checked()
    assert api(server, "GET", "/api/agents/mode")["mode"] == "secure"
    normal.click()                                                # Escape cancels too
    expect(modal).to_be_visible()
    page.keyboard.press("Escape")
    expect(modal).to_be_hidden()
    assert api(server, "GET", "/api/agents/mode")["mode"] == "secure"

    # ---- yes: normal mode
    normal.click()
    expect(modal).to_be_visible()
    page.locator("#modal-ok").click()
    expect(modal).to_be_hidden()
    expect(normal).to_be_checked()
    page.wait_for_function("window.__rbAiMode.mode === 'normal'")
    assert api(server, "GET", "/api/agents/mode")["mode"] == "normal"
    _shot(dlg, "settings-normal", engine)
    page.keyboard.press("Escape")
    expect(dlg).to_be_hidden()

    # ---- the chip by the globe, and a web answer with its searches
    page.evaluate("window.__rb.chatGeneral()")
    globe = page.locator("#btn-chat-web")
    expect(globe).to_be_visible()
    chip = page.locator("#chat-mode-chip")
    expect(chip).to_be_visible()
    expect(chip).to_have_text("Normal mode")
    if globe.get_attribute("aria-pressed") != "true":
        globe.click()
    expect(globe).to_have_attribute("aria-pressed", "true")
    assert "may search the web" in chip.get_attribute("title") and "Settings" in chip.get_attribute("title")
    gb, cb = globe.bounding_box(), chip.bounding_box()
    assert abs(cb["x"] - gb["x"]) <= 2 and 0 <= gb["y"] - (cb["y"] + cb["height"]) <= 16, (gb, cb)   # just above the globe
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

    # ---- back to secure: no question asked, at once
    dlg, box = _settings(page)
    box.locator("input[value=secure]").click()
    page.wait_for_function("window.__rbAiMode.mode === 'secure'")
    expect(page.locator("#modal")).to_be_hidden()
    assert api(server, "GET", "/api/agents/mode")["mode"] == "secure"
    page.keyboard.press("Escape")
    expect(dlg).to_be_hidden()
    expect(chip).to_be_hidden()
    _ask(page, "And at a floating wall?")
    answer = log.locator(".msg.assistant").last
    expect(answer).to_contain_text("Answered without a search of its own.", timeout=60_000)
    expect(answer).not_to_contain_text("searched the web")
    assert not errors, errors
