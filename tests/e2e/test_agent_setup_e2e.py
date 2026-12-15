"""Settings, AI agent, Antigravity CLI: the same on Windows, macOS and Linux (app/agents/antigravity.py,
static/settings.js). With a stand-in `agy` that is installed but signed out, the row says so, the steps for this
system are open (its own install command and window), "If it does not work" lists what each message means, and
nothing calls it experimental or for a Mac only. After the sign-in, Check again says "installed, signed in" and
Test asks one small question and shows the answer.

The stand-in is a Python script found through RB_ANTIGRAVITY_BIN; it answers `--version`, `models` and a request
the way the real program does (the lockdown itself is tested in tests/test_agent_cli_adapters.py).

Run:  python -m pytest -q tests/e2e/test_agent_setup_e2e.py   (RB_E2E_SHOTS=<dir> saves a screenshot)
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

pytest.importorskip("playwright.sync_api")
from playwright.sync_api import expect  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from rb_testserver import run_server  # noqa: E402

SHOTS = os.environ.get("RB_E2E_SHOTS")

STANDIN = r'''#!__PY__
import json, os, sys
argv = sys.argv[1:]
flag = os.path.join(os.path.dirname(os.path.abspath(__file__)), "signed-in")
if argv[:1] == ["--version"]:
    print("1.5.27"); sys.exit(0)
if argv[:1] == ["models"]:
    if not os.path.exists(flag):
        print("Error: Please sign in to view available models. Launch the CLI without arguments to sign in.", file=sys.stderr)
        sys.exit(1)
    print("Fetching available models...\ngemini-4-hydrogen-high\tGemini 4 Hydrogen (High)"); sys.exit(0)
sys.stdin.reconfigure(encoding="utf-8")
sys.stdin.read()
def out(o):
    print(json.dumps(o), flush=True)
out({"event": "init", "init": {"agent": "rb", "permission_mode": "strict", "tools": ["manage_task"]}})
out({"event": "step_update", "step_update": {"step_type": "agent_response", "text_delta": "ready"}})
out({"event": "result", "result": {"status": "SUCCESS", "response": "ready"}})
'''


@pytest.fixture(scope="module")
def standin(tmp_path_factory):
    d = tmp_path_factory.mktemp("agy bin")   # a folder with a space in its name
    exe = d / "agy.py"
    exe.write_text(STANDIN.replace("__PY__", sys.executable), encoding="utf-8")
    exe.chmod(0o755)
    return exe


@pytest.fixture(scope="module")
def server(tmp_path_factory, standin):
    vault = tmp_path_factory.mktemp("vault")
    env = {"RB_ANTIGRAVITY_BIN": str(standin), "RB_EXPERIMENTAL_AGENTS": ""}
    with run_server(vault, env=env, log_path=vault.parent / "server.log") as srv:
        yield {"base": srv.base, "vault": vault}


def test_antigravity_setup_steps_messages_check_again_and_test(ctx, server, standin):
    page = ctx.new_page()
    page.goto(server["base"] + "/")
    page.wait_for_function("window.__rb && window.__rb.fg !== undefined")
    page.evaluate("window.__rbSettings.open()")
    dlg = page.locator("#library-settings")
    dlg.locator("#ls-tab-ai").click()
    row = dlg.locator(".ls-agents li", has=page.locator(".nm", has_text="Antigravity CLI")).first
    expect(row.locator(".st")).to_contain_text("installed, no sign-in seen", timeout=60_000)   # every AI is looked for
    expect(row.locator(".st")).to_contain_text("1.5.27")
    expect(row).not_to_contain_text("xperimental")
    expect(row).not_to_contain_text("macOS only")
    expect(row).not_to_contain_text("RB_EXPERIMENTAL_AGENTS")
    # the steps for this system, open while it is not ready
    steps = row.locator("details.ag-setup:not(.ag-trouble)")
    expect(steps).to_have_attribute("open", "")
    items = steps.locator("ol > li")
    linux = sys.platform.startswith("linux")
    expect(items).to_have_count(7 if linux else 6)
    if os.name == "nt":
        expect(items.nth(0)).to_contain_text("PowerShell")
        expect(items.nth(0).locator("code")).to_have_text("irm https://antigravity.google/cli/install.ps1 | iex")
        expect(items.nth(1)).to_contain_text("LOCALAPPDATA")
        expect(steps).not_to_contain_text("Terminal")
    else:
        expect(items.nth(0)).to_contain_text("Terminal")
        expect(items.nth(0).locator("code")).to_have_text("curl -fsSL https://antigravity.google/cli/install.sh | bash")
        expect(items.nth(1).locator("code").nth(1)).to_have_text("~/.local/bin/agy --version")
        expect(steps).not_to_contain_text("PowerShell")
    expect(items.nth(2)).to_contain_text("Google OAuth")
    expect(items.last).to_contain_text("Check again")
    # what each message means and what to do
    trouble = row.locator("details.ag-trouble")
    expect(trouble.locator("summary")).to_have_text("If it does not work")
    trouble.locator("summary").click()
    expect(trouble.locator("ul > li")).to_have_count(7)
    for words in ("Couldn't find agy", "no sign-in seen", "Signed in, but Test shows an error", "usage limit reached"):
        expect(trouble).to_contain_text(words)
    box = trouble.bounding_box()
    assert box and box["width"] <= dlg.bounding_box()["width"]   # the list stays inside the dialog
    if SHOTS:
        Path(SHOTS).mkdir(parents=True, exist_ok=True)
        dlg.screenshot(path=str(Path(SHOTS) / f"antigravity-setup-{sys.platform}.png"))
    # choosing and setting up only: testing an AI is in the Checks tab (the owner, 2026-12-15: "Checks should be in a
    # Checks tab")
    expect(row.locator("button", has_text="Test")).to_have_count(0)
    expect(dlg.locator("#ls-agent .ag-cap")).to_have_count(0)
    # the sign-in is done: Check again says so, and Test shows the answer
    (standin.parent / "signed-in").write_text("x")
    dlg.locator("button", has_text="Check again").first.click()
    row = dlg.locator(".ls-agents li", has=page.locator(".nm", has_text="Antigravity CLI")).first
    expect(row.locator(".st")).to_contain_text("installed, signed in", timeout=60_000)
    expect(row.locator("details.ag-setup:not(.ag-trouble)")).not_to_have_attribute("open", "")
    dlg.locator("#ls-tab-checks").click()
    row = dlg.locator(".ls-checks li", has=page.locator(".nm", has_text="Antigravity CLI")).first
    expect(row.locator(".st")).to_contain_text("installed, signed in")
    row.locator("button", has_text="Test").click()
    expect(row.locator(".ag-test-out")).to_contain_text("It works: answered “ready”", timeout=60_000)
    if SHOTS:
        dlg.screenshot(path=str(Path(SHOTS) / f"antigravity-ready-{sys.platform}.png"))
