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
    # and Cmd+Shift+Z makes it again: the same note, open in the panel
    page.keyboard.press(f"{MOD}+Shift+z")
    page.wait_for_function("() => window.RB.undo.size().undo === 1")
    assert _exists(server, nid)
    page.wait_for_function("(id) => window.__rb.S.cur && window.__rb.S.cur.id === id", arg=nid)
    page.evaluate("() => document.activeElement && document.activeElement.blur()")
    page.keyboard.press(f"{MOD}+z")
    page.wait_for_function("() => window.RB.undo.size().undo === 0")
    assert not _exists(server, nid)
    page.evaluate("() => window.RB.undo.clear()")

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


def test_a_deleted_note_comes_back_with_its_text_highlight_link_and_region(ctx, server):
    clear_vault(server)
    for t in api(server, "GET", "/api/topics"):
        api(server, "DELETE", f"/api/topics/{t['slug']}")
    nid = api(server, "POST", "/api/notes", {"type": "note", "title": "Sheath entry condition", "body": "Ions reach the sound speed at the sheath edge."})["id"]
    other = api(server, "POST", "/api/notes", {"type": "paper", "title": "Hall thruster wall erosion", "abstract": "A study."})["id"]
    fid = api(server, "POST", "/api/notes", {"type": "fragment", "parent": nid, "title": "Bohm", "quote": "the Bohm criterion"})["id"]
    api(server, "POST", f"/api/notes/{other}/link", {"target": nid})
    slug = api(server, "POST", "/api/topics", {"name": "Sheaths", "members": [nid, other]})["slug"]

    def state():
        n = api(server, "GET", f"/api/notes/{nid}")
        return ({k: n[k] for k in ("id", "title", "body", "created", "updated")}, sorted(f["id"] for f in n["fragments"]),
                nid in _links(server, other), _regions(server, nid)[0])

    before = state()
    assert before[1:] == ([fid], True, [slug])
    page = ctx.new_page()
    page.errors = []
    page.on("pageerror", lambda e: page.errors.append(str(e)))
    page.goto(server["base"] + "/")
    page.wait_for_function("() => window.__rb && window.__rb.fg && window.__rb.S.nodes.size >= 2 && window.RB && window.RB.undo")
    _still(page)
    page.evaluate("(id) => window.__rb.openNote(id)", nid)
    page.wait_for_selector("#panel .danger-zone .btn-danger")
    page.locator("#panel .danger-zone .btn-danger").click()
    page.wait_for_selector("#modal:not([hidden])")
    page.locator("#modal-ok").click()
    page.wait_for_function("() => window.RB.undo.size().undo === 1")
    assert not _exists(server, nid) and not _exists(server, fid)
    assert nid not in _links(server, other)
    page.evaluate("() => document.activeElement && document.activeElement.blur()")

    page.keyboard.press(f"{MOD}+z")
    page.wait_for_function("() => window.RB.undo.size().redo === 1")
    assert state() == before, "Cmd+Z did not bring the note back as it was"
    assert page.evaluate(TOASTS)[-1] == "Undid: deleted “Sheath entry condition”"
    page.wait_for_function("(id) => window.__rb.S.cur && window.__rb.S.cur.id === id && window.__rb.S.nodes.has(id)", arg=nid)  # on the map and open again
    page.evaluate("() => document.activeElement && document.activeElement.blur()")
    page.keyboard.press(f"{MOD}+Shift+z")
    page.wait_for_function("() => window.RB.undo.size().undo === 1")
    assert not _exists(server, nid)
    page.keyboard.press(f"{MOD}+z")
    page.wait_for_function("() => window.RB.undo.size().redo === 1")
    assert state() == before
    # restored elsewhere meanwhile is not the case here, but a note with that id made again is: nothing is overwritten
    page.keyboard.press(f"{MOD}+Shift+z")
    page.wait_for_function("() => window.RB.undo.size().undo === 1")
    api(server, "POST", "/api/notes", {"type": "note", "title": "Sheath entry condition", "body": "a different note"})
    page.keyboard.press(f"{MOD}+z")
    page.wait_for_function("() => window.RB.undo.size().undo === 0")
    assert page.evaluate(TOASTS)[-1] == "That can’t be undone any more"
    assert api(server, "GET", f"/api/notes/{nid}")["body"] == "a different note"
    assert not page.errors, page.errors



# The same three regions, set in the page itself. In Playwright's WebKit a page.route() answer is used for the first
# request to an address only: every later GET /api/graph goes to the server untouched, so the three regions of _open
# became the test library's automatic ones at the first refresh, and every dot moved.
THREE_REGIONS = """(() => {
  const REGIONS = %s, real = window.fetch.bind(window);
  const of = {};
  Object.values(REGIONS).forEach((titles, i) => titles.forEach((t) => { of[t] = i; }));
  window.fetch = async (u, o) => {
    const r = await real(u, o);
    if (!String(u).endsWith('/api/graph') || (o && o.method && o.method !== 'GET') || !r.ok) return r;
    const g = await r.json();
    for (const n of g.nodes) { n.cluster = n.title in of ? of[n.title] : -1; n.sub = -1; }
    g.clusters = Object.entries(REGIONS).map(([label, ts], id) => ({ id, label, size: ts.length, topic: null, near: [] }));
    return new Response(JSON.stringify(g), { status: 200, headers: { 'Content-Type': 'application/json' } });
  };
})()""" % json.dumps(REGIONS)


def _delete_open_note(page, ok="#modal-ok"):
    page.wait_for_selector("#panel .danger-zone .btn-danger")
    page.locator("#panel .danger-zone .btn-danger").click()
    page.wait_for_selector("#modal:not([hidden])")
    page.locator(ok).click()


def test_undo_of_a_delete_opens_the_note_while_a_map_refresh_is_under_way(ctx, server):
    """The map refreshes itself after a change (a second or so after the library's live event). A refresh asked for
    while one is under way used to be answered by that one, which read the library before the note came back: Undo
    brought it back but didn't open it (Linux build of 0063388: the wait for the note open again ran out)."""
    clear_vault(server)
    nid = api(server, "POST", "/api/notes", {"type": "note", "title": "Sheath entry condition", "body": "Ions at the sound speed."})["id"]
    api(server, "POST", "/api/notes", {"type": "paper", "title": "Hall thruster wall erosion", "abstract": "A study."})
    page = ctx.new_page()
    page.errors = []
    page.on("pageerror", lambda e: page.errors.append(str(e)))
    page.goto(server["base"] + "/")
    page.wait_for_function("() => window.__rb && window.__rb.fg && window.__rb.S.nodes.size >= 2 && window.RB && window.RB.undo")
    _still(page)
    page.evaluate("(id) => window.__rb.openNote(id)", nid)
    page.wait_for_selector("#panel .danger-zone .btn-danger")
    page.locator("#panel .danger-zone .btn-danger").click()
    page.wait_for_selector("#modal:not([hidden])")
    page.locator("#modal-ok").click()
    page.wait_for_function("() => window.RB.undo.size().undo === 1")
    page.wait_for_function("(id) => !window.__rb.S.nodes.has(id)", arg=nid)
    # a refresh of the map is under way, its answer (read now, without the note) slow to arrive
    page.evaluate("""() => { const f = window.fetch; window.__graphReads = 0;
      window.fetch = async (u, o) => { const r = await f(u, o);
        if (String(u).includes('/api/graph')) { window.__graphReads++; await new Promise((ok) => setTimeout(ok, 1500)); }
        return r; };
      window.__rb.refreshGraph(); }""")
    page.wait_for_function("() => window.__graphReads === 1")
    page.evaluate("() => document.activeElement && document.activeElement.blur()")
    page.keyboard.press(f"{MOD}+z")
    page.wait_for_function("() => window.RB.undo.size().redo === 1")
    assert _exists(server, nid)
    page.wait_for_function("(id) => window.__rb.S.cur && window.__rb.S.cur.id === id && window.__rb.S.nodes.has(id)", arg=nid, timeout=15_000)
    assert not page.errors, page.errors


def test_a_deleted_papers_dot_comes_back_where_it_was_and_the_message_has_undo(ctx, server):
    """Undo of a delete puts the dot back on its spot (one the layout gave it, and one you gave it), with no other
    dot moved. The "Moved to trash" message has an Undo button that takes the same entry off the list."""
    page, ids = _open(ctx, server, init=THREE_REGIONS)
    free, placed = ids["Magnetic nozzle detachment"], ids["Dopamine reward prediction"]
    _drag_dot(page, placed, 30, -24)
    _still(page)
    page.evaluate("() => window.RB.undo.clear()")
    pos0, pins0 = page.evaluate(POS), page.evaluate(PINS)
    assert placed in pins0 and free not in pins0

    for nid in (free, placed):
        page.evaluate("(id) => window.__rb.openNote(id)", nid)
        page.wait_for_function("(id) => window.__rb.S.cur && window.__rb.S.cur.id === id", arg=nid)
        _delete_open_note(page)
        page.wait_for_function("(id) => !window.__rb.S.nodes.has(id) && window.RB.undo.size().undo === 1", arg=nid)
        assert not _exists(server, nid)
        _still(page)
        page.evaluate("() => document.activeElement && document.activeElement.blur()")
        if nid == free:
            _key(page, f"{MOD}+z")
        else:  # from the message's own button
            toast = page.locator("#toasts .toast", has_text="Moved to trash")
            toast.locator("button", has_text="Undo").click()  # the one message: the first went when Cmd+Z took its entry
        page.wait_for_function("(id) => window.__rb.S.nodes.has(id) && window.RB.undo.size().undo === 0", arg=nid)
        _still(page)
        page.wait_for_timeout(600)
        assert _exists(server, nid)
        assert page.evaluate(SIZE) == {"undo": 0, "redo": 1}
        moved = _moved(pos0, page.evaluate(POS))
        assert sorted(page.evaluate(POS)) == sorted(pos0) and not moved, f"dots moved after the delete of {nid} was undone: {moved[:5]}"
        assert _pins_match(page.evaluate(PINS), pins0)
        page.evaluate("() => { window.RB.undo.clear(); window.__rb.S.cur && window.__rb.closePanel && window.__rb.closePanel(); }")
    assert not page.errors, page.errors


def test_a_fragment_deleted_in_the_panel_comes_back_and_a_pdf_in_the_computers_trash_is_not_offered(ctx, server):
    clear_vault(server)
    pid = api(server, "POST", "/api/notes", {"type": "paper", "title": "Hall thruster wall erosion", "abstract": "A study."})["id"]
    other = api(server, "POST", "/api/notes", {"type": "note", "title": "Erosion thoughts"})["id"]
    fid = api(server, "POST", "/api/notes", {"type": "fragment", "parent": pid, "title": "Rate", "quote": "erosion rate of 1 micron per hour", "body": "check this"})["id"]
    api(server, "POST", f"/api/notes/{other}/link", {"target": fid})
    frag0 = api(server, "GET", f"/api/notes/{fid}")
    page = ctx.new_page()
    page.errors = []
    page.on("pageerror", lambda e: page.errors.append(str(e)))
    page.goto(server["base"] + "/")
    page.wait_for_function("() => window.__rb && window.__rb.fg && window.__rb.S.nodes.size >= 2 && window.RB && window.RB.undo")
    _still(page)

    # ---- the fragment, opened in the panel and deleted there
    page.evaluate("(id) => window.__rb.openNote(id)", fid)
    page.wait_for_function("(id) => window.__rb.S.cur && window.__rb.S.cur.id === id", arg=fid)
    assert page.locator("#panel .danger-zone .btn-danger").inner_text() == "Delete fragment"
    _delete_open_note(page)
    page.wait_for_function("() => window.RB.undo.size().undo === 1")
    assert not _exists(server, fid) and fid not in _links(server, other)
    page.wait_for_function("(id) => window.__rb.S.cur && window.__rb.S.cur.id === id", arg=pid)  # its paper is shown
    page.evaluate("() => document.activeElement && document.activeElement.blur()")
    page.keyboard.press(f"{MOD}+z")
    page.wait_for_function("() => window.RB.undo.size().redo === 1")
    assert page.evaluate(TOASTS) == ["Undid: deleted “Rate”"]  # "Moved to trash" went with it
    assert api(server, "GET", f"/api/notes/{fid}") == frag0 and fid in _links(server, other)
    page.wait_for_function("(id) => (window.__rb.S.cur.fragments || []).some((f) => f.id === id)", arg=fid)  # listed under its paper again
    page.evaluate("() => document.activeElement && document.activeElement.blur()")
    page.keyboard.press(f"{MOD}+Shift+z")
    page.wait_for_function("() => window.RB.undo.size().undo === 1")
    assert not _exists(server, fid)
    page.keyboard.press(f"{MOD}+z")
    page.wait_for_function("() => window.RB.undo.size().redo === 1")
    assert api(server, "GET", f"/api/notes/{fid}") == frag0
    page.evaluate("() => window.RB.undo.clear()")

    # ---- a paper whose PDF goes to the computer's Trash: nothing on the list, and the message says why. (The
    # answers are stood in for: the test server has no PDF here, and a real one would land in this Mac's Trash.)
    page.evaluate("""(pid) => {
      const real = window.fetch.bind(window);
      window.__asked = [];
      window.fetch = async (u, o) => {
        const m = (o && o.method) || 'GET';
        if (m === 'DELETE' && String(u).includes('/api/notes/' + pid)) {
          window.__asked.push(String(u));
          return new Response(JSON.stringify({ ok: true, pdf: 'trash' }), { status: 200, headers: { 'Content-Type': 'application/json' } });
        }
        const r = await real(u, o);
        if (m !== 'GET' || !String(u).endsWith('/api/notes/' + pid)) return r;
        return new Response(JSON.stringify({ ...(await r.json()), has_pdf: true }), { status: 200, headers: { 'Content-Type': 'application/json' } });
      };
    }""", pid)
    page.evaluate("(id) => window.__rb.openNote(id)", other)
    page.wait_for_function("(id) => window.__rb.S.cur && window.__rb.S.cur.id === id", arg=other)
    page.evaluate("(id) => window.__rb.openNote(id)", pid)
    page.wait_for_function("(id) => window.__rb.S.cur && window.__rb.S.cur.id === id && window.__rb.S.cur.has_pdf", arg=pid)
    _delete_open_note(page)  # "Delete the PDF too"
    page.wait_for_function("() => [...document.querySelectorAll('#toasts .toast .t-msg')].some((t) => t.textContent.startsWith('Deleted, and the PDF is in your computer'))")
    asked = page.evaluate("() => window.__asked")
    assert len(asked) == 1 and asked[0].endswith("?pdf=trash")
    msg = [t for t in page.evaluate(TOASTS) if t.startswith("Deleted, and the PDF")][-1]
    assert "Undo can’t bring this one back" in msg
    assert page.locator("#toasts .toast", has_text="Deleted, and the PDF").locator("button").count() == 0
    assert page.evaluate(SIZE) == {"undo": 0, "redo": 0}
    page.evaluate("() => document.activeElement && document.activeElement.blur()")
    page.keyboard.press(f"{MOD}+z")
    page.wait_for_function("() => [...document.querySelectorAll('#toasts .toast .t-msg')].some((t) => t.textContent === 'Nothing to undo')")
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
