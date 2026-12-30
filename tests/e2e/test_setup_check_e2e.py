"""Setup check in the page (static/setupcheck.js, app/programs_api.py): Settings, About lists the programs the app
starts with where each was found; Check again looks anew; Locate points at a file (pasted where the computer has
no file chooser) and Stop using this file goes back to looking. Agent Video Studio, when the sandbox runtime is
missing, offers Check again and Locate instead of "open this again"."""
from __future__ import annotations

import pytest

pytest.importorskip("playwright.sync_api")
from playwright.sync_api import expect  # noqa: E402


def _listing(srt="", chosen=""):
    row = lambda i, n, path="", how="", **k: {"id": i, "name": n, "kind": "tool", "what": f"What {n} is for.", "get": "",  # noqa: E731
                                              "path": path, "how": how, "refused": [], "chosen": "", "version": "",
                                              "verified": "", "newer": False, **k}
    return {"shell": "zsh", "shell_note": "", "searched": ["/usr/bin", "/Users/me/.local/bin"], "programs": [
        row("agy", "Antigravity CLI", "/Users/me/.local/bin/agy", "on your PATH", kind="ai", version="1.5.30", verified="1.5.27", newer=True),
        row("srt", "Sandbox runtime", srt, "chosen by you" if chosen else ("on your PATH" if srt else ""), chosen=chosen,
            get="npm install -g @anthropic-ai/sandbox-runtime"),
    ]}


def test_settings_lists_programs_and_locate_check_again_and_stop_work(ctx, server):
    state = {"now": _listing(), "puts": [], "refreshed": 0}
    ctx.route("**/api/programs", lambda r: r.fulfill(json=state["now"]))

    def refresh(r):
        state["refreshed"] += 1
        r.fulfill(json=state["now"])
    ctx.route("**/api/programs/refresh", refresh)
    ctx.route("**/api/programs/pick-file", lambda r: r.fulfill(status=501, json={"detail": "No file chooser on this computer."}))

    def put(r):
        path = r.request.post_data_json["path"]
        state["puts"].append(path)
        if path == "/nope":
            return r.fulfill(status=400, json={"detail": "There is no file at /nope."})
        state["now"] = _listing(srt=path, chosen=path)
        r.fulfill(json=state["now"])
    ctx.route("**/api/programs/srt", put)

    page = ctx.new_page()
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(server["base"])
    page.wait_for_function("window.__rb && window.__rbSettings && window.__rbSetup")
    page.evaluate("window.__rbSettings.open('setup')")
    sec = page.locator("#library-settings #ls-setup")
    expect(sec).to_be_visible()
    expect(page.locator("#ls-tab-checks")).to_have_class("ls-tab on")
    # Checks holds AI checks + setup check, separate from the restored About tab, in a vertical left sidebar
    dlg = page.locator("#library-settings")
    assert page.locator(".ls-tab").all_inner_texts()[-2:] == ["Checks", "About"] and page.locator("#ls-tab-about").count() == 1
    assert dlg.locator("#ls-panel section:not([hidden])").evaluate_all("(s) => s.map((x) => x.id)") == ["ls-ai-checks", "ls-setup"]
    assert len(set(page.evaluate("[...document.querySelectorAll('.ls-tab')].map((t) => Math.round(t.getBoundingClientRect().left))"))) == 1  # vertical sidebar nav
    agy, srt = sec.locator("li[data-id=agy]"), sec.locator("li[data-id=srt]")
    expect(agy.locator(".su-st")).to_have_text("found")
    expect(agy).to_contain_text("/Users/me/.local/bin/agy (on your PATH)")
    expect(agy).to_contain_text("Version 1.5.30: newer than 1.5.27, the version research brain was checked with")
    expect(srt.locator(".su-st")).to_have_text("not found")           # what was seen, not "not installed"
    expect(srt).to_contain_text("npm install -g @anthropic-ai/sandbox-runtime")
    sec.locator("#su-where summary").click()
    expect(sec.locator("#su-where")).to_contain_text("The folders your shell (zsh) lists, as Terminal has them")
    expect(sec.locator("#su-where li")).to_have_count(2)
    for bad in ("—", "–", "not installed"):
        assert bad not in sec.inner_text()

    sec.get_by_role("button", name="Check again").click()
    page.wait_for_function("true")
    expect(page.locator("#library-settings")).to_contain_text("Looked again.")
    assert state["refreshed"] == 1

    # no file chooser here: Locate opens a box to paste the path into; a wrong path says why and changes nothing
    srt.get_by_role("button", name="Locate Sandbox runtime").click()
    box = sec.locator("li[data-id=srt] .su-paste input")
    expect(box).to_be_visible()
    box.fill("/nope")
    box.press("Enter")
    expect(page.locator("#library-settings")).to_contain_text("There is no file at /nope.")
    expect(sec.locator("li[data-id=srt] .su-st")).to_have_text("not found")
    box = sec.locator("li[data-id=srt] .su-paste input")
    box.fill("/odd/place/srt")
    sec.locator("li[data-id=srt]").get_by_role("button", name="Use this file").click()
    row = sec.locator("li[data-id=srt]")
    expect(row.locator(".su-st")).to_have_text("found")
    expect(row).to_contain_text("/odd/place/srt (chosen by you)")
    expect(row.locator(".su-paste")).to_have_count(0)
    state["now"] = _listing()
    ctx.unroute("**/api/programs/srt")
    ctx.route("**/api/programs/srt", lambda r: (state["puts"].append(r.request.post_data_json["path"]), r.fulfill(json=state["now"]))[1])
    row.get_by_role("button", name="Stop using the chosen file for Sandbox runtime").click()
    expect(sec.locator("li[data-id=srt] .su-st")).to_have_text("not found")
    assert state["puts"] == ["/nope", "/odd/place/srt", ""]
    assert not errors, errors


def test_a_sandbox_that_is_there_and_cannot_start_is_not_only_called_found(ctx, server):
    why = "The sandbox runtime needs Node.js 22.12.0 or newer, and finds 18.19.1 here (/usr/bin/node)."
    now = _listing(srt="/usr/local/bin/srt")
    now["programs"][1]["problem"] = why
    ctx.route("**/api/programs", lambda r: r.fulfill(json=now))
    ctx.route("**/api/programs/refresh", lambda r: r.fulfill(json=_listing(srt="/usr/local/bin/srt")))
    page = ctx.new_page()
    page.goto(server["base"])
    page.wait_for_function("window.__rb && window.__rbSettings && window.__rbSetup")
    page.evaluate("window.__rbSettings.open('setup')")
    row = page.locator("#ls-setup li[data-id=srt]")
    expect(row.locator(".su-st")).to_have_text("found, but it can’t start")
    expect(row).to_contain_text(why)
    page.locator("#ls-setup").get_by_role("button", name="Check again").click()
    expect(row.locator(".su-st")).to_have_text("found")
    expect(row).not_to_contain_text(why)


def test_video_studio_offers_check_again_and_locate_when_the_sandbox_is_missing(ctx, server):
    job = {"running": False, "done": False, "stage": "", "elapsed": 0, "error": "", "log": [], "url": "", "vid": ""}
    st = {"enabled": True, "active_agent": "claude", "active_name": "Claude Code", "supported": True, "sandboxed": True,
          "supported_backends": ["claude"], "model": "opus", "job": job,
          "sandbox_missing": ["the sandbox runtime (`npm install -g @anthropic-ai/sandbox-runtime`)"]}
    now = {"s": st, "asked": 0}

    def status(r):
        now["asked"] += 1
        r.fulfill(json=now["s"])
    ctx.route("**/api/video/studio/status", status)
    ctx.route("**/api/programs/pick-file", lambda r: r.fulfill(json={"path": "/odd/place/srt"}))
    ctx.route("**/api/programs/srt", lambda r: r.fulfill(json=_listing(srt="/odd/place/srt", chosen="/odd/place/srt")))
    page = ctx.new_page()
    page.goto(server["base"])
    page.wait_for_function("!!window.__rbVideoStudio && !!window.__rbSetup")
    page.evaluate("window.__rbVideoStudio.open('A bouncing ball')")
    sheet = page.get_by_role("dialog", name="Agent Video Studio")
    expect(sheet).to_contain_text("then press Check again. Installed already? Locate points at it.")
    expect(sheet.get_by_role("button", name="Generate video")).to_be_disabled()
    before = now["asked"]
    sheet.get_by_role("button", name="Check again").click()
    page.wait_for_function("true")
    expect(sheet.get_by_role("button", name="Check again")).to_be_enabled()
    assert now["asked"] == before + 1                              # asked the server now, not at the next opening
    now["s"] = {**st, "sandbox_missing": []}                       # what the server says once the file is chosen
    sheet.get_by_role("button", name="Locate…").click()
    expect(sheet.get_by_role("button", name="Generate video")).to_be_enabled()
    expect(sheet.get_by_role("button", name="Check again")).to_be_hidden()
    expect(sheet.get_by_role("button", name="Locate…")).to_be_hidden()


def test_the_page_says_when_no_sandbox_can_hold_a_video_script(ctx, server, tmp_path):
    """On Linux and Windows a script or an agent may have nothing around it: said before it is started."""
    note = ("There is no sandbox around the script on this computer: it is checked first, but one that gets past the check can "
            "read your files and reach the internet. Installing bubblewrap adds one (sudo apt install bubblewrap).")
    blocked = "The sandbox is installed, but this system does not let it start (bwrap: Permission denied). On Ubuntu, AppArmor stops it."
    manim = {"ready": True, "has_latex": True, "sandbox": "", "sandbox_note": note}
    ctx.route("**/api/manim/status", lambda r: r.fulfill(json=manim))
    ctx.route("**/api/video/studio/status", lambda r: r.fulfill(json={
        "enabled": True, "active_agent": "claude", "active_name": "Claude Code", "supported": True, "sandboxed": True,
        "sandbox_missing": [], "sandbox_blocked": blocked, "supported_backends": ["claude"], "model": "opus",
        "job": {"running": False, "done": False, "stage": "", "elapsed": 0, "error": "", "log": [], "url": "", "vid": ""}}))
    page = ctx.new_page()
    page.goto(server["base"])
    page.wait_for_function("!!window.__rbVideoStudio && !!window.RBBlocks && !!window.RBBlocks.get('manim')")
    page.evaluate("""() => { const d = document.createElement('div'); d.id = 'probe';
      d.style.cssText = 'position:fixed;top:120px;left:120px;width:640px;z-index:50';
      d.append(window.RBBlocks.get('manim').draw('class Fall(Scene):\\n    pass')); document.body.append(d); }""")
    expect(page.locator("#probe")).to_contain_text(note)
    page.locator("#probe").screenshot(path=str(tmp_path / "manim.png"))
    manim.update(sandbox="bubblewrap", sandbox_note="")            # it was installed, or let start
    page.locator("#probe").get_by_role("button", name="Check again").click()
    expect(page.locator("#probe")).not_to_contain_text(note)
    page.evaluate("window.__rbVideoStudio.open('A bouncing ball')")
    sheet = page.get_by_role("dialog", name="Agent Video Studio")
    expect(sheet).to_contain_text(blocked)
    sheet.screenshot(path=str(tmp_path / "studio.png"))
    expect(sheet.get_by_role("button", name="Generate video")).to_be_disabled()
    expect(sheet.get_by_role("button", name="Check again")).to_be_visible()


def test_the_page_asks_for_the_list_of_ais_once_as_it_opens(ctx, server):
    """The list of AIs takes seconds (each AI's program is started). The model picker, the AI menu and Directions
    each asked for it as the page opened and each held one of the browser's six connections until it came, so
    the first clicks in the Mac window waited behind them (a switch pressed in Settings looked unpressed for
    seconds). While the list is on its way there is one request, and a click is answered at once."""
    held = []
    ctx.route("**/api/agents", lambda route: held.append(route))   # (answered below: a handler that waits would stop the test too)
    page = ctx.new_page()
    try:
        page.goto(server["base"])
        page.wait_for_function("window.__rb && window.__rb.S && window.__rbSettings")
        page.wait_for_timeout(2500)               # past the AI menu's own delayed start
        assert len(held) == 1, [r.request.url for r in held]
        t = page.evaluate("(async () => { const t = performance.now(); await fetch('/api/status'); return performance.now() - t; })()")
        assert t < 1500, t                        # not queued behind the list
    finally:
        for route in held:
            route.continue_()
        ctx.unroute("**/api/agents")
    page.wait_for_timeout(300)
    assert len(held) == 1, [r.request.url for r in held]


def test_settings_shows_the_folder_the_extension_is_kept_in(ctx, server):
    """(the owner, 2026-12-15: the extension was "0.5.0 still" after a reload.) Settings names the one folder the app
    keeps the extension in (app/extension_sync.py), not a zip to unzip somewhere, and can open it."""
    asked = []
    ctx.route("**/api/extension/reveal", lambda r: (asked.append(r.request.method), r.fulfill(json={"ok": True, "folder": "x"})))
    page = ctx.new_page()
    page.goto(server["base"])
    page.wait_for_function("window.__rb && window.__rbSettings")
    page.evaluate("window.__rbSettings.open('lookup')")
    sec = page.locator("#library-settings #ls-extension")
    expect(sec).to_be_visible()
    folder = page.evaluate("fetch('/api/status').then((r) => r.json()).then((s) => s.extension.folder)")
    assert folder.replace("\\", "/").endswith("/extension")
    expect(sec.locator("#ls-ext-folder")).to_have_text(folder)
    expect(sec).to_contain_text("which research brain keeps up to date")
    assert "unzip" not in sec.inner_text().lower().replace("unzipped from the installer", "")
    # the folder is there, with the extension in it, as soon as the app is up
    page.wait_for_function("""() => fetch('/api/status').then((r) => r.json()).then((s) => !!s.extension.version)""")
    sec.locator("#ls-ext-show").click()
    page.wait_for_function("() => true")
    for _ in range(50):
        if asked:
            break
        page.wait_for_timeout(100)
    assert asked == ["POST"]
    box, row = sec.bounding_box(), sec.locator("#ls-ext-folder").bounding_box()
    assert row["x"] >= box["x"] and row["x"] + row["width"] <= box["x"] + box["width"] + 1  # a long path wraps inside


def test_on_a_phone_the_chosen_tab_of_settings_is_on_the_screen(ctx, server):
    page = ctx.new_page()
    page.set_viewport_size({"width": 390, "height": 800})
    page.goto(server["base"])
    page.wait_for_function("window.__rb && window.__rbSettings && window.__rbSetup")
    page.evaluate("window.__rbSettings.open('checks')")
    tab = page.locator(".ls-tab.on")
    expect(tab).to_have_text("Checks")
    box = tab.bounding_box()
    assert box["x"] >= 0 and box["x"] + box["width"] <= 390, box
