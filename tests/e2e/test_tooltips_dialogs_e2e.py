"""The app's own tooltip and dialogs in place of the computer's plain ones (static/tooltip.js, static/dialogs.js,
static/app.js confirmDialog), and the number by a region's name on the map (app/regions.py apply).

Tooltip: shown after the mouse rests on an element with a title, and on keyboard focus; hidden on Escape, a press
and a scroll; while shown the element has no title attribute (so the plain tooltip cannot show too) and keeps its
accessible name; it works for elements added later and stays inside the window at its edges; code that reads or
changes the title meanwhile sees no difference.
Dialogs: deleting a region, turning on Scout or Agent search and naming an imported library use the app's dialogs:
confirm and cancel paths, Escape cancels, focus goes back, a stray Enter does not confirm.
Chromium and WebKit.

Run:  python -m pytest -q tests/e2e/test_tooltips_dialogs_e2e.py   (RB_E2E_SHOTS=<dir> saves screenshots)
"""
from __future__ import annotations

import json
import os
import urllib.request

import pytest

pytest.importorskip("playwright.sync_api")
from playwright.sync_api import expect  # noqa: E402

SHOTS = os.environ.get("RB_E2E_SHOTS")


@pytest.fixture(scope="module", params=["chromium", "webkit"])
def browser(request):
    from playwright.sync_api import sync_playwright
    with sync_playwright() as pw:
        try:
            b = getattr(pw, request.param).launch()
        except Exception as e:  # noqa: BLE001
            pytest.skip(f"no {request.param} for Playwright: {str(e).splitlines()[0]}")
        yield b
        b.close()


def _call(server, method, path, body=None):
    req = urllib.request.Request(server["base"] + path, method=method, data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.load(r)


def _open(ctx, server):
    page = ctx.new_page()
    page.errors = []
    page.on("pageerror", lambda e: page.errors.append(str(e)))
    page.goto(server["base"] + "/")
    page.wait_for_function("window.__rb && window.__rb.S && window.__rbTooltip && window.__rb.promptDialog && window.__rb.topics")
    return page


def _shot(page, name):
    if SHOTS:
        os.makedirs(SHOTS, exist_ok=True)
        page.screenshot(path=os.path.join(SHOTS, f"{name}-{page.context.browser.browser_type.name}.png"))


REAL_TITLE = "Element.prototype.hasAttribute.call(document.querySelector(%r), 'title')"
TIP = "#rb-tip"


def _box(page, sel):
    return page.evaluate("(s) => { const r = document.querySelector(s).getBoundingClientRect(); return [r.left, r.top, r.right, r.bottom]; }", sel)


def test_the_tooltip_on_hover_focus_and_its_name(ctx, server):
    page = _open(ctx, server)
    tip = page.locator(TIP)
    # an icon button added after the page loaded, named only by its title
    page.evaluate("""() => {
        const b = document.createElement('button'); b.id = 'icon-x'; b.className = 'btn btn-icon'; b.title = 'Close this panel';
        b.innerHTML = '<svg width="16" height="16" viewBox="0 0 16 16" aria-hidden="true"><path d="M3 3l10 10M13 3L3 13" stroke="currentColor"/></svg>';
        Object.assign(b.style, { position: 'fixed', left: '300px', top: '300px', zIndex: 99 });
        document.body.appendChild(b);
    }""")
    expect(tip).to_be_hidden()
    page.hover("#icon-x")
    expect(tip).to_be_visible(timeout=3000)
    expect(tip).to_have_text("Close this panel")
    assert page.evaluate(REAL_TITLE % "#icon-x") is False  # the plain tooltip has nothing to show
    expect(page.get_by_role("button", name="Close this panel")).to_have_count(1)  # the name is kept
    # code that reads or changes the title meanwhile sees no difference, and the card follows it
    assert page.evaluate("document.querySelector('#icon-x').title") == "Close this panel"
    assert page.evaluate("document.querySelector('#icon-x').getAttribute('title')") == "Close this panel"
    page.evaluate("document.querySelector('#icon-x').title = 'Close it now'")
    expect(tip).to_have_text("Close it now")
    # below the button, inside the window
    t, b = _box(page, TIP), _box(page, "#icon-x")
    assert t[1] >= b[3] and abs((t[0] + t[2]) / 2 - (b[0] + b[2]) / 2) < 2, (t, b)
    # Escape hides it; leaving gives the title back and takes the borrowed name off
    page.keyboard.press("Escape")
    expect(tip).to_be_hidden()
    page.mouse.move(5, 600)
    assert page.evaluate(REAL_TITLE % "#icon-x") is True
    assert page.evaluate("document.querySelector('#icon-x').getAttribute('title')") == "Close it now"
    assert page.evaluate("document.querySelector('#icon-x').hasAttribute('aria-label')") is False

    # a press hides it
    page.hover("#icon-x")
    expect(tip).to_be_visible(timeout=3000)
    page.mouse.down()
    expect(tip).to_be_hidden()
    page.mouse.up()
    page.mouse.move(5, 600)

    # a button with words of its own: the title is its description, not its name
    page.evaluate("""() => {
        const b = document.createElement('button'); b.id = 'word-b'; b.className = 'btn'; b.textContent = 'Rename'; b.title = 'Name this region';
        const i = document.createElement('input'); i.id = 'before-b';
        for (const [el, top] of [[i, 360], [b, 400]]) { Object.assign(el.style, { position: 'fixed', left: '300px', top: top + 'px', zIndex: 99 }); document.body.appendChild(el); }
    }""")
    # the keyboard: Tab onto it shows the card, Escape hides it
    # (WebKit on a Mac reaches buttons with Option+Tab, as Safari does)
    tab = "Alt+Tab" if page.context.browser.browser_type.name == "webkit" else "Tab"
    page.focus("#before-b")
    page.keyboard.press(tab)
    expect(page.locator("#word-b")).to_be_focused()
    expect(tip).to_be_visible(timeout=3000)
    expect(tip).to_have_text("Name this region")
    # focus never shows the plain tooltip, so the title stays where it is (and is the description, as before)
    assert page.evaluate(REAL_TITLE % "#word-b") is True
    expect(page.get_by_role("button", name="Rename")).to_have_count(1)
    page.keyboard.press("Escape")
    expect(tip).to_be_hidden()
    page.keyboard.press(tab)
    expect(page.locator("#word-b")).not_to_be_focused()
    # the mouse on it: the title is off while the card shows and is the description meanwhile
    page.hover("#word-b")
    expect(tip).to_be_visible(timeout=3000)
    assert page.evaluate(REAL_TITLE % "#word-b") is False
    assert "rb-tip" in (page.get_attribute("#word-b", "aria-describedby") or "")
    expect(page.get_by_role("button", name="Rename")).to_have_count(1)
    page.mouse.move(5, 600)
    assert page.evaluate(REAL_TITLE % "#word-b") is True
    assert page.get_attribute("#word-b", "aria-describedby") is None

    # a scroll hides it
    page.hover("#word-b")
    expect(tip).to_be_visible(timeout=3000)
    page.evaluate("document.dispatchEvent(new Event('scroll'))")
    expect(tip).to_be_hidden()
    page.mouse.move(5, 600)
    assert not page.errors, page.errors
    page.close()


def test_the_tooltip_stays_inside_the_window_and_follows_the_looks(ctx, server):
    page = _open(ctx, server)
    tip = page.locator(TIP)
    vw, vh = page.evaluate("[document.documentElement.clientWidth, document.documentElement.clientHeight]")
    # the Settings icon at the right end of the top bar: the card is moved in from the edge
    gear = "#btn-view-menu"
    page.hover(gear)
    expect(tip).to_be_visible(timeout=3000)
    t = _box(page, TIP)
    assert t[0] >= 6 and t[2] <= vw - 6 + 0.5 and t[1] >= 0, (t, vw)
    assert page.evaluate(REAL_TITLE % gear) is False
    expect(page.get_by_role("button", name="Settings")).to_have_count(1)
    page.wait_for_timeout(250)
    bg_light = page.evaluate("getComputedStyle(document.querySelector('#rb-tip')).backgroundColor")
    _shot(page, "tooltip-edge-light")
    page.evaluate("document.documentElement.dataset.theme = 'dark'")
    page.mouse.move(5, 600)
    page.hover(gear)
    expect(tip).to_be_visible(timeout=3000)
    page.wait_for_timeout(250)
    bg_dark = page.evaluate("getComputedStyle(document.querySelector('#rb-tip')).backgroundColor")
    assert bg_light != bg_dark, (bg_light, bg_dark)  # the app's ink, light or dark
    _shot(page, "tooltip-edge-dark")
    page.evaluate("document.documentElement.dataset.theme = 'light'")
    page.mouse.move(5, 600)
    # at the bottom edge: above the element
    page.evaluate("""() => {
        const b = document.createElement('button'); b.id = 'low-b'; b.className = 'btn'; b.textContent = 'Low'; b.title = 'A button at the very bottom of the window, with a longer tip';
        Object.assign(b.style, { position: 'fixed', left: '2px', bottom: '0px', zIndex: 99 }); document.body.appendChild(b);
    }""")
    page.hover("#low-b")
    expect(tip).to_be_visible(timeout=3000)
    t, b = _box(page, TIP), _box(page, "#low-b")
    assert t[3] <= b[1] and t[0] >= 6 and t[3] <= vh, (t, b)
    page.wait_for_timeout(250)
    _shot(page, "tooltip-bottom-left")
    # touch does nothing: a touch over a titled element leaves its title alone
    page.mouse.move(5, 300)
    page.evaluate("""() => { const b = document.querySelector('#low-b');
        b.dispatchEvent(new PointerEvent('pointerover', { bubbles: true, pointerType: 'touch' })); }""")
    page.wait_for_timeout(700)
    expect(tip).to_be_hidden()
    assert page.evaluate(REAL_TITLE % "#low-b") is True
    assert not page.errors, page.errors
    page.close()


def _press(page, loc):
    """A dialog button: the pointer in Chromium; focus and Enter in WebKit, whose headless pointer can land far from
    where it was aimed (tests/e2e/test_vault_export_e2e.py)."""
    if page.context.browser.browser_type.name == "webkit":
        loc.focus()
        page.keyboard.press("Enter")
    else:
        loc.click()


def test_deleting_a_region_asks_in_the_apps_dialog(ctx, server):
    ids = [_call(server, "POST", "/api/notes", {"type": "paper", "title": f"Langmuir probe sheath {i}", "abstract": "probe sheath plasma"})["id"]
           for i in range(2)]
    slug = _call(server, "POST", "/api/topics", {"name": "Probe sheaths", "members": ids})["slug"]
    page = _open(ctx, server)
    native = []
    page.on("dialog", lambda d: (native.append(d.type), d.dismiss()))
    page.evaluate("(s) => window.__rb.topics.open(s)", slug)
    del_btn = page.get_by_role("button", name="Delete region")
    expect(del_btn).to_be_visible()
    modal = page.locator("#modal")

    # cancel with the Cancel button: nothing happens, focus goes back
    _press(page, del_btn)
    expect(modal).to_be_visible()
    expect(page.locator("#modal-title")).to_have_text("Delete the region “Probe sheaths”?")
    expect(page.locator("#modal-text")).to_have_text("Its papers stay in your library.")
    expect(page.locator("#modal-ok")).to_have_text("Delete region")
    expect(page.locator("#modal-cancel")).to_be_focused()
    _shot(page, "confirm-delete-region")
    page.keyboard.press("Enter")  # a stray Enter lands on Cancel, the button that has focus
    expect(modal).to_be_hidden()
    expect(del_btn).to_be_focused()
    assert any(t["slug"] == slug for t in _call(server, "GET", "/api/topics"))
    # Escape cancels
    _press(page, del_btn)
    expect(modal).to_be_visible()
    page.keyboard.press("Escape")
    expect(modal).to_be_hidden()
    assert any(t["slug"] == slug for t in _call(server, "GET", "/api/topics"))
    # confirm deletes it
    _press(page, del_btn)
    expect(page.locator("#modal-cancel")).to_be_focused()  # (it gets the focus a moment after the box shows)
    _press(page, page.locator("#modal-ok"))
    expect(modal).to_be_hidden()
    page.wait_for_function("(s) => fetch('/api/topics').then(r => r.json()).then(ts => !ts.some(t => t.slug === s))", arg=slug)
    assert native == [] and not page.errors, (native, page.errors)
    page.close()


def test_turning_on_scout_and_agent_search_asks_in_the_apps_dialog(ctx, server):
    q = _call(server, "POST", "/api/notes", {"type": "question", "title": "Does the sheath thicken at low density?", "body": "Probe data."})
    page = _open(ctx, server)
    native = []
    page.on("dialog", lambda d: (native.append(d.type), d.dismiss()))
    page.wait_for_function("window.__rbQuestions")
    page.evaluate("(id) => window.__rb.openNote(id)", q["id"])
    reach = page.locator("#oq-status .oq-reach")
    expect(reach.locator("[data-reach=private]")).to_have_attribute("aria-checked", "true")
    modal = page.locator("#modal")
    reach_of = lambda: _call(server, "GET", f"/api/questions/{q['id']}/evidence")["question"].get("reach")
    # Scout: cancel keeps it private
    _press(page, reach.locator("[data-reach=scout]"))
    expect(modal).to_be_visible()
    expect(page.locator("#modal-title")).to_have_text("Turn on Scout?")
    expect(page.locator("#modal-text")).to_contain_text("Scout sends this question’s key words to OpenAlex and arXiv once a day")
    expect(page.locator("#modal-ok")).to_have_text("Turn on Scout")
    expect(page.locator("#modal-ok")).to_have_class("btn btn-primary")  # not the red of a delete
    _shot(page, "confirm-scout")
    _press(page, page.locator("#modal-cancel"))
    expect(modal).to_be_hidden()
    expect(reach.locator("[data-reach=private]")).to_have_attribute("aria-checked", "true")
    assert reach_of() in (None, "private")
    # Scout: confirm turns it on
    _press(page, reach.locator("[data-reach=scout]"))
    expect(modal).to_be_visible()
    _press(page, page.locator("#modal-ok"))
    expect(reach.locator("[data-reach=scout]")).to_have_attribute("aria-checked", "true")
    # Agent search: Escape cancels, then confirm
    _press(page, reach.locator("[data-reach=agent]"))
    expect(page.locator("#modal-title")).to_have_text("Turn on Agent search?")
    page.keyboard.press("Escape")
    expect(modal).to_be_hidden()
    expect(reach.locator("[data-reach=scout]")).to_have_attribute("aria-checked", "true")
    _press(page, reach.locator("[data-reach=agent]"))
    expect(modal).to_be_visible()
    _press(page, page.locator("#modal-ok"))
    expect(reach.locator("[data-reach=agent]")).to_have_attribute("aria-checked", "true")
    # back to private: no question asked
    _press(page, reach.locator("[data-reach=private]"))
    expect(reach.locator("[data-reach=private]")).to_have_attribute("aria-checked", "true")
    expect(modal).to_be_hidden()
    assert native == [] and not page.errors, (native, page.errors)
    page.close()


def test_the_reach_buttons_keep_the_keyboards_place_when_they_are_drawn_again(ctx, server):
    """Private / Library / Scout / Agent search are drawn again whenever the server answers (the evidence after a
    change, the agent's progress). The button the keyboard is on stays the one in focus, so Enter still chooses it.
    Before, the focus fell to the page: on a slow machine the answer after "Agent search" came in between the focus
    and the Enter of the test above (WebKit, Linux build: Private stayed unchecked), and for someone using the
    keyboard the choice they had tabbed to did nothing."""
    q = _call(server, "POST", "/api/notes", {"type": "question", "title": "Is the presheath collisional here?", "body": "Probe data."})
    page = _open(ctx, server)
    page.wait_for_function("window.__rbQuestions")
    page.evaluate("(id) => window.__rb.openNote(id)", q["id"])
    reach = page.locator("#oq-status .oq-reach")
    expect(reach.locator("[data-reach=private]")).to_have_attribute("aria-checked", "true")
    page.wait_for_timeout(500)  # the evidence asked for on opening has come
    reach.locator("[data-reach=library]").focus()
    # an answer of the server comes in now: the buttons are drawn again, as they are
    page.evaluate("() => document.querySelector('#oq-status .oq-reach').__set('private')")
    assert page.evaluate("() => document.activeElement && document.activeElement.dataset.reach") == "library", "the focus left the button when the buttons were drawn again"
    page.keyboard.press("Enter")
    expect(reach.locator("[data-reach=library]")).to_have_attribute("aria-checked", "true")
    assert _call(server, "GET", f"/api/questions/{q['id']}/evidence")["question"].get("reach") == "library"
    # and the button stays in focus after its own change is drawn
    assert page.evaluate("() => document.activeElement && document.activeElement.dataset.reach") == "library"
    assert not page.errors, page.errors
    page.close()


def test_the_prompt_dialog_answers_cancels_and_gives_focus_back(ctx, server):
    page = _open(ctx, server)
    native = []
    page.on("dialog", lambda d: (native.append(d.type), d.dismiss()))
    page.evaluate("""() => { const b = document.createElement('button'); b.id = 'asker'; b.textContent = 'Ask';
        Object.assign(b.style, { position: 'fixed', left: '300px', top: '300px', zIndex: 99 }); document.body.appendChild(b); b.focus(); }""")
    ask = "window.__rbAnswer = 'pending'; window.__rb.promptDialog('Name for the imported library (a new profile):', { value: 'imported', okLabel: 'Import' }).then((v) => { window.__rbAnswer = v; }); null"
    # Enter in the field answers with what is typed
    page.evaluate(ask)
    box = page.locator(".rb-prompt input")
    expect(box).to_be_focused()
    expect(box).to_have_value("imported")
    _shot(page, "prompt-dialog")
    box.fill("lab notes")
    page.keyboard.press("Enter")
    page.wait_for_function("window.__rbAnswer !== 'pending'")
    assert page.evaluate("window.__rbAnswer") == "lab notes"
    expect(page.locator(".rb-prompt")).to_have_count(0)
    expect(page.locator("#asker")).to_be_focused()
    # Escape cancels (null), and so does Cancel
    page.evaluate(ask)
    expect(box).to_be_focused()
    page.keyboard.press("Escape")
    page.wait_for_function("window.__rbAnswer !== 'pending'")
    assert page.evaluate("window.__rbAnswer") is None
    page.evaluate(ask)
    _press(page, page.locator(".rb-prompt button", has_text="Cancel"))
    page.wait_for_function("window.__rbAnswer !== 'pending'")
    assert page.evaluate("window.__rbAnswer") is None
    page.evaluate(ask)
    _press(page, page.locator(".rb-prompt button", has_text="Import"))
    page.wait_for_function("window.__rbAnswer !== 'pending'")
    assert page.evaluate("window.__rbAnswer") == "imported"
    assert native == [] and not page.errors, (native, page.errors)
    page.close()


def test_the_number_by_a_region_is_the_papers_drawn_there(ctx, server):
    name = "Argon cross sections " + ctx.browser.browser_type.name  # both browsers use one library
    mk = lambda t, a, k="paper": _call(server, "POST", "/api/notes", {"type": k, "title": t, "abstract": a, "body": a})["id"]
    xs = [mk(f"Electron impact cross sections of argon {i}", "electron impact excitation ionization cross section argon") for i in range(4)]
    note = mk("My notes on argon cross sections", "electron impact excitation ionization cross section argon", "note")
    gone = mk("Electron impact cross sections of argon, old", "electron impact excitation ionization cross section argon")
    _call(server, "POST", "/api/topics", {"name": name, "members": xs + [note, gone]})
    _call(server, "DELETE", f"/api/notes/{gone}")
    page = _open(ctx, server)
    page.wait_for_function("(n) => (window.__rb.S.regionLabels || []).some((r) => r.label === n)", arg=name, timeout=20000)
    got = page.evaluate("(n) => window.__rb.S.regionLabels.find((r) => r.label === n).count", name)
    assert got == 4, got  # not 6: the note and the deleted paper are not counted
    page.wait_for_timeout(1500)
    _shot(page, "region-count")
    assert not page.errors, page.errors
    page.close()
