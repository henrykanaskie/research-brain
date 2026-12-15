"""Settings, AI agent: what each AI model can do here, in Chromium and WebKit (static/capability.js,
app/capability.py).

Under an AI that is ready, Settings says what the app knows of its model. Before a check: "Not checked yet" and
which instructions it gets until then. "Check what it can do" runs the check and shows its steps, then one line per
ability in plain words (Yes or No), the instructions the model therefore gets, when it was checked and that nothing
from the library was sent. Choosing a model that has no record checks it once without a click; choosing one that
has a record sends nothing.

The AI is a stand-in Ollama server (tests/capability_standin.py) with a capable and a weak model.

Run:  python -m pytest -q tests/e2e/test_capability_e2e.py   (RB_E2E_SHOTS=<dir> saves screenshots)
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

pytest.importorskip("playwright.sync_api")
from playwright.sync_api import expect  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from capability_standin import standin  # noqa: E402
from rb_testserver import run_server  # noqa: E402

SHOTS = os.environ.get("RB_E2E_SHOTS")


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
def server(tmp_path_factory, browser):   # one library and one stand-in per engine: each starts unchecked
    vault = tmp_path_factory.mktemp("vault")
    with standin("good") as st:
        st.models = ["able-model:14b", "weak-model:1b"]
        st.modes = {"weak-model:1b": "weak"}
        st.vision = False
        st.delay = 0.5
        with run_server(vault, env={"RB_OLLAMA_URL": st.url, "RB_AGENT": ""}, log_path=vault.parent / "server.log") as srv:
            yield {"base": srv.base, "vault": vault, "standin": st}


def _shot(page, target, name, engine):
    if not SHOTS:
        return
    Path(SHOTS).mkdir(parents=True, exist_ok=True)
    for theme in ("light", "dark"):
        page.emulate_media(color_scheme=theme)
        page.wait_for_timeout(150)
        target.screenshot(path=str(Path(SHOTS) / f"capability-{name}-{engine}-{theme}.png"))
    page.emulate_media(color_scheme="light")


def _pick_model(dlg, page, value):
    """The model is chosen where the AI is chosen (the AI tab); what it can do is read in Checks."""
    dlg.locator("#ls-tab-ai").click()
    dlg.locator("#ls-agent .ls-agents li", has=page.locator(".nm", has_text="Ollama")).first.locator("select").select_option(value)
    dlg.locator("#ls-tab-checks").click()


def _row(page):
    page.evaluate("window.__rbSettings.open()")
    dlg = page.locator("#library-settings")
    dlg.locator("#ls-tab-checks").click()   # every check is in the Checks tab
    row = dlg.locator(".ls-checks li", has=page.locator(".nm", has_text="Ollama")).first
    expect(row.locator(".st").first).to_contain_text("running", timeout=60_000)
    return dlg, row


def test_a_model_is_checked_on_the_button_and_settings_says_what_it_can_do(ctx, server, browser):
    st = server["standin"]
    page = ctx.new_page()
    page.goto(server["base"] + "/")
    page.wait_for_function("window.__rb && window.__rb.fg !== undefined")
    dlg, row = _row(page)
    cap = row.locator(".ag-cap")
    # before any check: what it gets until then, and what the check would send
    expect(cap).to_have_attribute("data-state", "unchecked")
    expect(cap.locator(".ag-cap-head")).to_contain_text("What it can do here")
    expect(cap.locator(".ag-cap-sum")).to_contain_text("Not checked yet. Until it is, it gets the app's short instructions")
    expect(cap.locator(".ag-cap-foot")).to_contain_text("Nothing from your library is sent.")
    expect(cap.locator(".ag-cap-lines li")).to_have_count(0)
    assert st.seen == []                                          # opening Settings asked the model nothing
    # an AI nobody checked that runs at a provider keeps the full instructions
    other = dlg.locator(".ls-checks li", has=page.locator(".nm", has_text="Claude Code")).first.locator(".ag-cap")
    expect(other.locator(".ag-cap-sum")).to_contain_text("Not checked yet. Until it is, it gets the app's full instructions")
    _shot(page, row, "unchecked", browser.engine)

    btn = cap.locator("button", has_text="Check what it can do")
    btn.click()
    out = cap.locator(".ag-cap-out")
    expect(out).to_contain_text("Checking:")
    expect(out).to_contain_text("of 3")                           # its steps are named while it runs
    expect(cap.locator("button")).to_be_disabled()
    expect(cap).to_have_attribute("data-state", "checked", timeout=30_000)
    expect(cap).to_have_attribute("data-tier", "rich")
    lines = cap.locator(".ag-cap-lines li")
    expect(lines).to_have_count(5)
    for part, mark, words in (("brief", "Yes", "Follows exact instructions"), ("json", "Yes", "Writes data the app can read"),
                              ("page", "Yes", "Its real pages are still built by the app"),
                              ("context", "Yes", "Holds a long request"), ("images", "No", "Does not read pictures")):
        li = cap.locator(f'.ag-cap-lines li[data-part="{part}"]')
        expect(li.locator(".ag-cap-mark")).to_have_text(mark)
        expect(li).to_contain_text(words)
    expect(cap.locator(".ag-cap-head .ag-cap-model")).to_have_text("able-model:14b")
    expect(cap.locator(".ag-cap-sum")).to_contain_text("full instructions for answers, charts, diagrams and slides")
    expect(cap.locator(".ag-cap-foot")).to_contain_text("with 3 short made-up requests")
    expect(cap.locator(".ag-cap-foot")).to_contain_text("Nothing from your library was sent.")
    expect(cap.locator("button", has_text="Check again")).to_be_enabled()
    assert len(st.seen) == 3
    # plain words, no native tooltip, and it stays inside the dialog
    text = cap.inner_text()
    assert "topic" not in text.lower() and chr(0x2014) not in text and chr(0x2013) not in text
    assert cap.locator("[title]").count() == 0
    box, outer = cap.bounding_box(), dlg.bounding_box()
    assert box and outer and box["x"] >= outer["x"] and box["x"] + box["width"] <= outer["x"] + outer["width"]
    _shot(page, row, "checked-able", browser.engine)

    # choosing the weak model: it has no record, so it is checked once without a click
    _pick_model(dlg, page, "weak-model:1b")
    row = dlg.locator(".ls-checks li", has=page.locator(".nm", has_text="Ollama")).first
    cap = row.locator(".ag-cap")
    expect(cap).to_have_attribute("data-state", "checked", timeout=30_000)
    expect(cap).to_have_attribute("data-tier", "lite")
    expect(cap.locator(".ag-cap-head .ag-cap-model")).to_have_text("weak-model:1b")
    expect(cap.locator('.ag-cap-lines li[data-part="brief"] .ag-cap-mark')).to_have_text("No")
    expect(cap.locator('.ag-cap-lines li[data-part="brief"]')).to_contain_text("it kept 0 of 5 rules")
    expect(cap.locator('.ag-cap-lines li[data-part="page"]')).to_contain_text("the app builds it")
    expect(cap.locator('.ag-cap-lines li[data-part="json"] .ag-cap-mark')).to_have_text("Yes")
    expect(cap.locator(".ag-cap-sum")).to_contain_text("So it gets the app's short instructions")
    assert len(st.seen) == 6
    _shot(page, row, "checked-weak", browser.engine)

    # back to the model that has a record (the server's default one): it is shown at once and nothing is sent
    _pick_model(dlg, page, "")
    cap = dlg.locator(".ls-checks li", has=page.locator(".nm", has_text="Ollama")).first.locator(".ag-cap")
    expect(cap).to_have_attribute("data-state", "checked")
    expect(cap).to_have_attribute("data-tier", "rich")
    expect(cap.locator(".ag-cap-head .ag-cap-model")).to_have_text("able-model:14b")
    page.wait_for_timeout(800)
    assert len(st.seen) == 6
