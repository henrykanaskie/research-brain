"""Cmd+Z in the main window: one list of your last actions (static/undo.js), undone and redone by key.

The owner: "There should also be like command z undo options for moving nodes, creating notes, etc...". Before, a
dot or a region you dragged, "Let every dot move freely", a link, a new note and a deleted note could not be taken
back at all, and Clean up only from its message for eight seconds.
"""
from __future__ import annotations

import json

import pytest

from test_e2e import api, clear_vault

pw_api = pytest.importorskip("playwright.sync_api", reason="playwright is not installed")

REGIONS = {
    "Plasma": ["Hall thruster wall erosion", "Hollow cathode plume oscillations", "Magnetic nozzle detachment",
               "Sheath electron emission", "Ion beam neutralization", "Sputter yield of boron nitride"],
    "Neuroscience": ["Hippocampal place cells", "Dopamine reward prediction", "Cortical synaptic plasticity",
                     "Oscillations in memory consolidation", "Prefrontal working memory", "Long term potentiation"],
    "Machine learning": ["Transformer attention", "Diffusion image generation", "Policy gradient methods",
                         "Graph neural networks", "Scaling laws for language models", "Contrastive representations"],
}
TOL = 0.6  # map units: under a pixel at the zoom the map opens at
POS = "() => { const o = {}; for (const n of window.__rb.S.nodes.values()) o[n.id] = [n.x, n.y]; return o; }"
PINS = "() => JSON.parse(localStorage.getItem('rb.pinsRel') || '{}')"
REGPOS = "() => JSON.parse(localStorage.getItem('rb.regionPos') || '{}')"
SIZE = "() => window.RB.undo.size()"
TOASTS = "() => [...document.querySelectorAll('#toasts .toast .t-msg')].map((t) => t.textContent)"
MOD = "ControlOrMeta"


@pytest.fixture(scope="module", params=["chromium", "webkit"])
def browser(request):
    with pw_api.sync_playwright() as pw:
        try:
            b = getattr(pw, request.param).launch()
        except Exception as e:  # noqa: BLE001
            pytest.skip(f"no {request.param} for Playwright: {str(e).splitlines()[0]}")
        yield b
        b.close()


def _far(a, b):
    return ((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2) ** 0.5


def _moved(before, after):
    return sorted(((k, round(_far(before[k], after[k]), 2)) for k in before if k in after and _far(before[k], after[k]) > TOL), key=lambda t: -t[1])


def _pins_match(a, b):
    """The same dots placed, at the same spots (a drop keeps a tenth of a map unit, a glide back a thousandth)."""
    return sorted(a) == sorted(b) and all(_far(a[k], b[k]) < 0.08 for k in a)


def _still(page):
    """No glide under way."""
    page.wait_for_function("() => (window.__rb.S.stops || 0) >= 1", timeout=30000)
    page.wait_for_function("() => !window.__rb.motionState.tween", timeout=30000)
    page.wait_for_timeout(250)


def _open(ctx, server, init=None):
    """A library of three fixed regions of six papers (the test library's automatic regions change with every paper)."""
    clear_vault(server)
    region_of, ids = {}, {}
    for ri, (name, titles) in enumerate(REGIONS.items()):
        for t in titles:
            nid = api(server, "POST", "/api/notes", {"type": "paper", "title": t, "abstract": f"{t}. A study in {name.lower()}."})["id"]
            region_of[nid], ids[t] = ri, nid
    clusters = [{"id": i, "label": name, "size": len(ts), "topic": None, "near": []} for i, (name, ts) in enumerate(REGIONS.items())]

    def three_regions(route):
        resp = route.fetch()
        g = resp.json()
        for n in g["nodes"]:
            n["cluster"], n["sub"] = region_of.get(n["id"], -1), -1
        g["clusters"] = clusters
        route.fulfill(response=resp, json=g)

    page = ctx.new_page()
    page.errors = []
    page.on("pageerror", lambda e: page.errors.append(str(e)))
    if init:
        page.add_init_script(init)
    page.route("**/api/graph", three_regions)
    page.goto(server["base"] + "/")
    page.wait_for_function("(n) => window.__rb && window.__rb.fg && window.__rb.S.nodes.size >= n && window.RB && window.RB.undo", arg=18)
    _still(page)
    page.wait_for_timeout(1500)
    return page, ids


def _drag_dot(page, nid, dx, dy):
    sx, sy = page.evaluate("(id) => { const fg = window.__rb.fg, n = window.__rb.S.nodes.get(id); const p = fg.graph2ScreenCoords(n.x, n.y); return [p.x, p.y]; }", nid)
    box = page.locator("#graph").bounding_box()
    page.mouse.move(box["x"] + sx, box["y"] + sy)
    page.mouse.down()
    for i in range(1, 11):
        page.mouse.move(box["x"] + sx + dx * i / 10, box["y"] + sy + dy * i / 10)
    page.mouse.up()
    page.wait_for_timeout(500)


def _key(page, combo):
    page.keyboard.press(combo)
    page.wait_for_timeout(120)
    _still(page)
    page.wait_for_timeout(500)


def test_a_dragged_dot_goes_back_with_cmd_z_and_forward_with_cmd_shift_z_and_a_reload_keeps_it(ctx, server):
    page, ids = _open(ctx, server)
    dot = ids["Hall thruster wall erosion"]
    p0, pins0 = page.evaluate(POS), page.evaluate(PINS)
    assert page.evaluate(SIZE) == {"undo": 0, "redo": 0}
    # nothing to take back yet: the key says so and changes nothing
    _key(page, f"{MOD}+z")
    assert page.evaluate(TOASTS)[-1] == "Nothing to undo"
    assert _moved(p0, page.evaluate(POS)) == []

    _drag_dot(page, dot, 34, -22)
    _still(page)
    p1, pins1 = page.evaluate(POS), page.evaluate(PINS)
    assert [k for k, _ in _moved(p0, p1)] == [dot], _moved(p0, p1)
    assert dot in pins1 and dot not in pins0
    assert page.evaluate(SIZE) == {"undo": 1, "redo": 0}

    _key(page, f"{MOD}+z")
    assert _moved(p0, page.evaluate(POS)) == [], "Cmd+Z did not put the dot back where it was"
    assert page.evaluate(PINS) == pins0  # and it is no longer a dot you placed
    assert page.evaluate("(id) => !!window.__rb.S.nodes.get(id).__userPin", dot) is False
    said = page.evaluate(TOASTS)[-1]
    assert said == "Undid: moved “Hall thruster wall erosion”", said
    assert page.locator("#toasts .toast button", has_text="Redo").count() == 1
    assert page.evaluate(SIZE) == {"undo": 0, "redo": 1}

    _key(page, f"{MOD}+Shift+z")
    assert _moved(p1, page.evaluate(POS)) == [], "Cmd+Shift+Z did not put the dot where you had dragged it"
    assert _pins_match(page.evaluate(PINS), pins1)
    assert page.evaluate(TOASTS)[-1] == "Redid: moved “Hall thruster wall erosion”"
    assert page.evaluate(SIZE) == {"undo": 1, "redo": 0}

    # the message's own button does what the key does
    page.locator("#toasts .toast button", has_text="Undo").click()
    _still(page)
    page.wait_for_timeout(500)
    assert _moved(p0, page.evaluate(POS)) == []
    page.locator("#toasts .toast button", has_text="Redo").click()
    _still(page)
    page.wait_for_timeout(700)
    assert _moved(p1, page.evaluate(POS)) == []

    # kept like any arrangement: a reload shows the map as it was left, and starts with an empty list
    page.reload()
    page.wait_for_function("(n) => window.__rb && window.__rb.fg && window.__rb.S.nodes.size >= n && window.RB && window.RB.undo", arg=18)
    _still(page)
    page.wait_for_timeout(1500)
    assert _pins_match(page.evaluate(PINS), pins1)
    if ctx.browser.browser_type.name == "chromium":
        # (WebKit under Playwright lays this three-region test library out afresh on every reload, with no drag and
        # no undo involved, so where the dots are after a reload is compared in Chromium only)
        assert _moved(p1, page.evaluate(POS)) == []
    assert page.evaluate(SIZE) == {"undo": 0, "redo": 0}
    assert not page.errors, page.errors


def test_a_dragged_region_clean_up_and_free_dots_are_each_taken_back(ctx, server):
    page, ids = _open(ctx, server)
    p0, r0 = page.evaluate(POS), page.evaluate(REGPOS)
    # ---- a region dragged by its cloud (a spot in it with no dot under the pointer)
    spot = page.evaluate("""() => { const rb = window.__rb, fg = rb.fg, rf = fg.d3Force('regions'), a = rf.regionAt(0);
      const dots = [...rb.S.nodes.values()];
      for (let k = 0; k < 720; k++) { const t = k * 0.7, rad = a.r * (0.25 + 0.6 * ((k * 37) % 100) / 100), x = a.x + Math.cos(t) * rad, y = a.y + Math.sin(t) * rad;
        if (dots.every((n) => Math.hypot(n.x - x, n.y - y) > 14)) { const p = fg.graph2ScreenCoords(x, y); return [p.x, p.y]; } }
      return null; }""")
    assert spot, "no free spot in the region's cloud"
    box = page.locator("#graph").bounding_box()
    page.mouse.move(box["x"] + spot[0], box["y"] + spot[1])
    page.wait_for_timeout(200)
    page.mouse.down()
    for i in range(1, 11):
        page.mouse.move(box["x"] + spot[0] - 6 * i, box["y"] + spot[1] - 4 * i)
    page.mouse.up()
    _still(page)
    p1, r1 = page.evaluate(POS), page.evaluate(REGPOS)
    plasma = {ids[t] for t in REGIONS["Plasma"]}
    assert {k for k, _ in _moved(p0, p1)} == plasma, "the region's papers did not come with it"
    assert len(r1) == len(r0) + 1
    assert page.evaluate(SIZE) == {"undo": 1, "redo": 0}
    _key(page, f"{MOD}+z")
    assert _moved(p0, page.evaluate(POS)) == []
    assert page.evaluate(REGPOS) == r0
    assert page.evaluate(TOASTS)[-1] == "Undid: moved the region “Plasma”"
    _key(page, f"{MOD}+Shift+z")
    assert _moved(p1, page.evaluate(POS)) == []
    assert page.evaluate(REGPOS) == r1
    _key(page, f"{MOD}+z")
    assert _moved(p0, page.evaluate(POS)) == [] and page.evaluate(REGPOS) == r0

    # ---- Clean up: Cmd+Z does what its message's Undo does, and that button then has nothing left to do
    a, b = ids["Transformer attention"], ids["Graph neural networks"]
    page.evaluate("([a, b]) => { const S = window.__rb.S, n = S.nodes.get(a), m = S.nodes.get(b); n.x = m.x + 1; n.y = m.y + 0.5; window.__rb.kick(200); }", [a, b])
    page.wait_for_timeout(300)
    messy = page.evaluate(POS)
    page.locator("#btn-cleanup").click()
    _still(page)
    page.wait_for_timeout(900)
    tidy = page.evaluate(POS)
    assert _moved(messy, tidy), "Clean up moved nothing"
    assert page.evaluate(SIZE)["undo"] == 1
    _key(page, f"{MOD}+z")
    assert _moved(messy, page.evaluate(POS)) == []
    assert page.evaluate(TOASTS)[-1] == "Undid: tidied the map"
    _key(page, f"{MOD}+Shift+z")
    assert _moved(tidy, page.evaluate(POS)) == []
    # its own Undo button (a fresh Clean up message) takes the same entry off the list
    _key(page, f"{MOD}+z")
    page.locator("#btn-cleanup").click()
    _still(page)
    page.wait_for_timeout(900)
    assert page.evaluate(SIZE) == {"undo": 1, "redo": 0}
    page.locator("#toasts .toast", has_text="Tidied the map").last.locator("button", has_text="Undo").click()
    _still(page)
    page.wait_for_timeout(900)
    assert _moved(messy, page.evaluate(POS)) == []
    assert page.evaluate(SIZE) == {"undo": 0, "redo": 1}

    # ---- Let every dot move freely: the dots you placed are yours again
    dot = ids["Hippocampal place cells"]
    _drag_dot(page, dot, 30, 18)
    _still(page)
    placed, pins = page.evaluate(POS), page.evaluate(PINS)
    assert dot in pins
    page.evaluate("() => window.RB.commands.run('graph.unpinAll')")
    page.wait_for_timeout(2200)
    _still(page)
    assert page.evaluate(PINS) == {}
    _key(page, f"{MOD}+z")
    assert page.evaluate(TOASTS)[-1] == "Undid: let every dot move freely"
    assert _pins_match(page.evaluate(PINS), pins)
    assert _moved(placed, page.evaluate(POS)) == []
    assert not page.errors, page.errors


def test_typing_keeps_its_own_undo_the_figure_editor_its_own_and_the_list_holds_fifty(ctx, server):
    page, ids = _open(ctx, server)
    dot = ids["Dopamine reward prediction"]
    _drag_dot(page, dot, 28, 20)
    _still(page)
    p1 = page.evaluate(POS)
    assert page.evaluate(SIZE) == {"undo": 1, "redo": 0}
    # ---- with the cursor in a text field the key is the field's: the map and the list are left alone
    box = page.locator("#search-input")
    box.click()
    page.keyboard.type("zzqq")
    assert box.input_value() == "zzqq"
    page.keyboard.press(f"{MOD}+z")
    page.wait_for_timeout(400)
    assert page.evaluate(SIZE) == {"undo": 1, "redo": 0}
    assert _moved(p1, page.evaluate(POS)) == []
    assert box.input_value() != "zzqq", "the field's own undo did not undo the typing"
    box.fill("")
    page.keyboard.press("Escape")
    page.evaluate("() => document.activeElement && document.activeElement.blur()")

    # ---- the figure editor is open: the key is its own undo, not the map's
    page.evaluate("""async () => { window.__fe = await window.RBFigEdit.open('chart', JSON.stringify({ kind: 'line', title: 'T', x: [1, 2, 3], y: [2, 4, 3] }), { title: 't' }); }""")
    page.wait_for_selector(".fe-exp")
    page.evaluate("() => document.activeElement && document.activeElement.blur()")
    page.keyboard.press(f"{MOD}+z")
    page.wait_for_timeout(400)
    assert page.evaluate(SIZE) == {"undo": 1, "redo": 0}
    page.evaluate("() => window.__fe.close(true)")
    page.wait_for_timeout(200)

    # ---- the list holds your last 50 actions: the oldest goes first, and a new action empties what could be redone
    page.evaluate("""() => { window.__log = []; for (let i = 1; i <= 51; i++) window.RB.undo.push({ label: 'action ' + i, undo: () => { window.__log.push('u' + i); }, redo: () => { window.__log.push('r' + i); } }); }""")
    assert page.evaluate(SIZE) == {"undo": 50, "redo": 0}
    labels = page.evaluate("() => window.RB.undo.labels().undo")
    assert labels[0] == "action 2" and labels[-1] == "action 51"  # the dot's move and action 1 fell off the end
    page.keyboard.press(f"{MOD}+z")
    page.keyboard.press(f"{MOD}+z")
    page.wait_for_timeout(300)
    assert page.evaluate("() => window.__log") == ["u51", "u50"]
    page.keyboard.press(f"{MOD}+Shift+z")
    page.wait_for_timeout(300)
    assert page.evaluate("() => window.__log") == ["u51", "u50", "r50"]
    assert page.evaluate(SIZE) == {"undo": 49, "redo": 1}
    page.evaluate("() => window.RB.undo.push({ label: 'a new action', undo: () => {} })")
    assert page.evaluate(SIZE) == {"undo": 50, "redo": 0}
    page.keyboard.press(f"{MOD}+Shift+z")
    page.wait_for_timeout(300)
    assert page.evaluate(TOASTS)[-1] == "Nothing to redo"
    # an action that can't be taken back any more (its note is gone) is dropped, and the message says so
    page.evaluate("() => { window.RB.undo.clear(); window.RB.undo.push({ label: 'gone', undo: () => { throw new Error('No note with id x'); } }); }")
    page.keyboard.press(f"{MOD}+z")
    page.wait_for_timeout(300)
    assert page.evaluate(TOASTS)[-1] == "That can’t be undone any more"
    assert page.evaluate(SIZE) == {"undo": 0, "redo": 0}
    # both are commands, with their keys, in the sheet and the palette
    cmds = page.evaluate("() => ['general.undo', 'general.redo'].map((id) => { const c = window.RB.commands.get(id); return c && [c.title, window.RB.commands.keysText(id)]; })")
    assert cmds[0][0] == "Undo" and cmds[1][0] == "Redo" and all(c[1] for c in cmds), cmds
    assert not page.errors, page.errors


def _regions(server, nid):
    r = api(server, "GET", f"/api/notes/{nid}/regions")
    subs = sorted(x["name"] for x in api(server, "GET", "/api/subsections") if nid in x["members"])
    return sorted(t["slug"] for t in r["topics"]), r["main_region"], subs


def _links(server, nid):
    return sorted(api(server, "GET", f"/api/notes/{nid}")["links"])


def test_a_paper_moved_to_another_region_and_a_link_made_or_removed_are_taken_back(ctx, server):
    clear_vault(server)
    for t in api(server, "GET", "/api/topics"):
        api(server, "DELETE", f"/api/topics/{t['slug']}")
    for x in api(server, "GET", "/api/subsections"):
        api(server, "DELETE", f"/api/subsections/{x['id']}")
    ids = [api(server, "POST", "/api/notes", {"type": "paper", "title": t, "abstract": t + ". A study."})["id"]
           for t in ("Hall thruster wall erosion", "Sputter yield of boron nitride", "Thruster lifetime modeling",
                     "Hollow cathode plume oscillations", "Cathode insert depletion", "Hippocampal place cells")]
    a, b, c, d = ids[0], ids[1], ids[3], ids[4]
    thr = api(server, "POST", "/api/topics", {"name": "Thrusters", "members": ids[:3]})["slug"]
    cat = api(server, "POST", "/api/topics", {"name": "Cathodes", "members": ids[3:5]})["slug"]
    api(server, "POST", "/api/subsections", {"name": "Erosion", "ids": [a, b]})
    was = _regions(server, a)
    assert was == ([thr], None, ["Erosion"])
    page = ctx.new_page()
    page.errors = []
    page.on("pageerror", lambda e: page.errors.append(str(e)))
    page.goto(server["base"] + "/")
    page.wait_for_function("(n) => window.__rb && window.__rb.fg && window.__rb.S.nodes.size >= n && window.RB && window.RB.undo", arg=6)
    _still(page)

    # ---- moved to another region (the right-click menu's Move to; a dot dropped on a region makes the same call)
    page.evaluate("([id, slug, out]) => window.__rb.moveToRegion(window.__rb.S.nodes.get(id), { name: 'Cathodes', slug }, [out])", [a, cat, thr])
    page.wait_for_function("() => window.RB.undo.size().undo === 1")
    assert _regions(server, a) == ([cat], None, [])  # out of its region, and out of the subsection it had there
    page.keyboard.press(f"{MOD}+z")
    page.wait_for_function("() => window.RB.undo.size().redo === 1")
    assert _regions(server, a) == was, "Cmd+Z did not put the paper back in its region and subsection"
    assert page.evaluate(TOASTS)[-1] == "Undid: moved “Hall thruster wall erosion” to Cathodes"
    page.wait_for_function("([id, n]) => (window.__rb.S.clusters.find((c) => c.id === window.__rb.S.nodes.get(id).cluster) || {}).label === n", arg=[a, "Thrusters"])
    page.keyboard.press(f"{MOD}+Shift+z")
    page.wait_for_function("() => window.RB.undo.size().undo === 1")
    assert _regions(server, a) == ([cat], None, [])
    page.keyboard.press(f"{MOD}+z")
    page.wait_for_function("() => window.RB.undo.size().redo === 1")
    assert _regions(server, a) == was

    # ---- a link made, then removed
    page.evaluate("([x, y]) => window.__rb.linkNotes(x, y)", [a, c])
    page.wait_for_function("() => window.RB.undo.size().undo === 1")
    assert c in _links(server, a)
    page.keyboard.press(f"{MOD}+z")
    page.wait_for_function("() => window.RB.undo.size().undo === 0")
    assert c not in _links(server, a) and a not in _links(server, c)
    assert page.evaluate(TOASTS)[-1].startswith("Undid: linked “Hall thruster wall erosion” and “Hollow cathode")
    page.keyboard.press(f"{MOD}+Shift+z")
    page.wait_for_function("() => window.RB.undo.size().undo === 1")
    assert c in _links(server, a)
    page.evaluate("([x, y]) => window.__rb.unlinkNotes(x, y)", [a, c])
    page.wait_for_function("() => window.RB.undo.size().undo === 2")
    assert c not in _links(server, a)
    page.keyboard.press(f"{MOD}+z")
    page.wait_for_function("() => window.RB.undo.size().undo === 1")
    assert c in _links(server, a)
    assert page.evaluate(TOASTS)[-1].startswith("Undid: unlinked “Hall thruster wall erosion”")
    # a paper deleted elsewhere since: its move can't be taken back, and the key says so instead of failing
    page.evaluate("([id, slug, out]) => window.__rb.moveToRegion(window.__rb.S.nodes.get(id), { name: 'Thrusters', slug }, [out])", [d, thr, cat])
    page.wait_for_function("() => window.RB.undo.size().undo === 2")
    api(server, "DELETE", f"/api/notes/{d}")
    page.keyboard.press(f"{MOD}+z")
    page.wait_for_function("() => window.RB.undo.size().undo === 1")
    assert page.evaluate(TOASTS)[-1] == "That can’t be undone any more"
    assert not page.errors, page.errors


def _exists(server, nid):
    import urllib.error
    try:
        api(server, "GET", f"/api/notes/{nid}")
        return True
    except urllib.error.HTTPError as e:
        assert e.code == 404
        return False


def test_a_new_note_is_taken_back_at_once_while_empty_and_asks_once_you_have_written_in_it(ctx, server):
    clear_vault(server)
    api(server, "POST", "/api/notes", {"type": "paper", "title": "Hall thruster wall erosion", "abstract": "A study."})
    page = ctx.new_page()
    page.errors = []
    page.on("pageerror", lambda e: page.errors.append(str(e)))
    page.goto(server["base"] + "/")
    page.wait_for_function("() => window.__rb && window.__rb.fg && window.__rb.S.nodes.size >= 1 && window.RB && window.RB.undo")
    _still(page)

    def new_note():
        page.evaluate("() => window.__rb.newNote()")
        page.wait_for_function("() => window.__rb.S.cur && window.__rb.S.cur.type === 'note' && window.RB.undo.size().undo === 1")
        return page.evaluate("() => window.__rb.S.cur.id")

    # ---- as it was made: Cmd+Z in its title field is the field's own; from the map it takes the note back, no question
    nid = new_note()
    page.keyboard.press(f"{MOD}+z")
    page.wait_for_timeout(300)
    assert _exists(server, nid) and page.evaluate(SIZE) == {"undo": 1, "redo": 0}
    page.evaluate("() => document.activeElement && document.activeElement.blur()")
    page.keyboard.press(f"{MOD}+z")
    page.wait_for_function("() => window.RB.undo.size().undo === 0")
    assert not _exists(server, nid)
    assert page.evaluate(TOASTS)[-1] == "Undid: made the note “Untitled note”"
    assert page.locator("#modal").is_hidden()
    assert page.evaluate("() => !window.__rb.S.cur")  # its panel closed with it
    assert (server["vault"] / ".trash").is_dir() and any(server["vault"].joinpath(".trash").rglob(f"{nid}.md"))  # recoverable, as a delete

    # ---- written in since: it asks first, and No leaves the note and the list as they were
    nid = new_note()
    page.evaluate("() => document.activeElement && document.activeElement.blur()")
    api(server, "PUT", f"/api/notes/{nid}", {"body": "Sheath potentials set the ion energy at the wall."})
    page.keyboard.press(f"{MOD}+z")
    page.wait_for_selector("#modal:not([hidden])")
    assert "you have written in it" in page.locator("#modal-text").inner_text()
    page.locator("#modal-cancel").click()
    page.wait_for_timeout(300)
    assert _exists(server, nid) and page.evaluate(SIZE) == {"undo": 1, "redo": 0}
    page.evaluate("() => document.activeElement && document.activeElement.blur()")
    page.keyboard.press(f"{MOD}+z")
    page.wait_for_selector("#modal:not([hidden])")
    page.locator("#modal-ok").click()
    page.wait_for_function("() => window.RB.undo.size().undo === 0")
    assert not _exists(server, nid)
    assert not page.errors, page.errors


MAC_WINDOW = """(() => {
  // research brain's Mac window (app/macwindow.py), as the page sees it: the message channel to the window, and
  // pywebview's key handler, which runs after the page and only when the page left the key alone. Given Cmd+Z
  // (also with Shift: it reads the key as "z" either way) it undoes typing itself (cocoa.py, WebKitHost.keyDown_).
  window.webkit = window.webkit || {};
  window.webkit.messageHandlers = Object.assign(window.webkit.messageHandlers || {}, { rb: { postMessage() {} } });
  window.__native = [];
  window.addEventListener('keydown', (e) => {
    if (!e.metaKey || e.key.toLowerCase() !== 'z') return;
    setTimeout(() => { if (!e.defaultPrevented) { window.__native.push(e.shiftKey ? 'shift+z' : 'z'); document.execCommand('undo'); } }, 0);
  });
})();"""


def test_in_the_mac_window_cmd_z_reaches_the_map_and_a_text_field_keeps_undo_and_redo_of_typing(ctx, server):
    if ctx.browser.browser_type.name != "webkit":
        pytest.skip("the Mac window is WebKit")
    page, ids = _open(ctx, server, init=MAC_WINDOW)
    dot = ids["Policy gradient methods"]
    p0 = page.evaluate(POS)
    _drag_dot(page, dot, -30, 24)
    _still(page)
    p1 = page.evaluate(POS)
    assert [k for k, _ in _moved(p0, p1)] == [dot]
    # on the map: the page takes the key, so the window's own handler never undoes anything behind its back
    _key(page, "Meta+z")
    assert _moved(p0, page.evaluate(POS)) == []
    _key(page, "Meta+Shift+z")
    assert _moved(p1, page.evaluate(POS)) == []
    assert page.evaluate("() => window.__native") == []
    # in a field: the typing is undone, and Cmd+Shift+Z brings it back (the window's own handler undid once more)
    box = page.locator("#search-input")
    box.click()
    page.keyboard.type("plasma")
    page.keyboard.press("Meta+z")
    page.wait_for_timeout(300)
    assert box.input_value() == ""
    page.keyboard.press("Meta+Shift+z")
    page.wait_for_timeout(300)
    assert box.input_value() == "plasma"
    assert page.evaluate("() => window.__native") == []
    assert page.evaluate(SIZE) == {"undo": 1, "redo": 0} and _moved(p1, page.evaluate(POS)) == []
    assert not page.errors, page.errors
