"""Subsections (app/subsections.py): named groups of papers inside a region, whose names show only while that region
is focused; the focus bar's Subsections sheet renames and deletes them and asks the AI to organize the region, and the
AI's proposal is a card with Apply. Also: the legend fits again when a side window closes.

Run:  python -m pytest -q tests/e2e/test_subsections_e2e.py
"""
from __future__ import annotations

import json

import pytest

pytest.importorskip("playwright.sync_api")
from playwright.sync_api import expect  # noqa: E402

from test_e2e import api, clear_vault, open_app  # noqa: E402
from test_region_edit_e2e import _ask_for  # noqa: E402


def test_subsection_names_show_only_in_their_focused_region_and_the_ai_proposes_them(ctx, server):
    clear_vault(server)
    kr = [api(server, "POST", "/api/notes", {"type": "paper", "title": f"Krypton collisional radiative model {i}",
                                             "abstract": "collisional radiative model krypton emission"})["id"] for i in range(8)]
    ha = [api(server, "POST", "/api/notes", {"type": "paper", "title": f"Hall thruster breathing mode {i}",
                                             "abstract": "hall thruster breathing oscillation discharge"})["id"] for i in range(4)]
    api(server, "POST", "/api/topics", {"name": "Krypton models", "members": kr})
    api(server, "POST", "/api/topics", {"name": "Hall thrusters", "members": ha})
    s = api(server, "POST", "/api/subsections", {"name": "Metastable levels", "ids": kr[:4]})
    page = open_app(ctx, server)
    page.wait_for_function("window.__rb.S.nodes.size >= 12 && (window.__rb.S.subsections || []).length === 1")
    page.wait_for_timeout(1500)
    assert page.evaluate("window.__rb.S.subShown") == []  # the whole-map view: no subsection names
    cid = page.evaluate(f"window.__rb.S.nodes.get('{kr[0]}').cluster")
    other = page.evaluate(f"window.__rb.S.nodes.get('{ha[0]}').cluster")
    page.evaluate(f"window.__rb.focusRegion({other})")
    page.wait_for_timeout(900)
    assert page.evaluate("window.__rb.S.subShown") == []  # another region focused: still none
    page.evaluate(f"window.__rb.focusRegion({cid})")
    page.wait_for_function("(window.__rb.S.subShown || []).includes('Metastable levels')")
    page.wait_for_timeout(1500)  # the zoom to it has finished
    page.screenshot(path=str(server["vault"].parent / "subsections-focused.png"))

    # pick it (its name in the sheet, or on the map): its papers lead and the region's others step back
    page.click("#rf-subs")
    page.locator(".rf-chooser .rf-sub-pick").click()
    sub = page.evaluate(f"window.__rb.S.nodes.get('{kr[0]}').sub")
    assert page.evaluate("window.__rb.S.focusSub") == sub
    page.wait_for_timeout(600)
    box = page.evaluate("window.__rb.S.subBoxes[0].box")
    g = page.locator("#graph").bounding_box()
    page.mouse.click(g["x"] + (box[0] + box[2]) / 2, g["y"] + (box[1] + box[3]) / 2)  # on the map: let it go
    page.wait_for_function("window.__rb.S.focusSub == null")
    page.mouse.move(g["x"] + (box[0] + box[2]) / 2, g["y"] + (box[1] + box[3]) / 2)
    page.wait_for_function(f"window.__rb.S.hoverSub === {sub}")
    page.mouse.move(g["x"] + 5, g["y"] + 5)
    page.wait_for_function("window.__rb.S.hoverSub == null")

    # the sheet: rename, then delete
    page.click("#rf-subs")
    sheet = page.locator(".rf-chooser")
    expect(sheet).to_contain_text("Subsections of Krypton models")
    expect(sheet.locator(".rf-sub")).to_contain_text("Metastable levels")
    sheet.get_by_role("button", name="Rename").click()
    sheet.locator(".rf-input").fill("Metastables")
    page.keyboard.press("Enter")
    expect(page.locator(".rf-chooser .rf-sub")).to_contain_text("Metastables")
    assert [x["name"] for x in api(server, "GET", "/api/subsections")] == ["Metastables"]
    page.locator(".rf-chooser").get_by_role("button", name="Delete").click()
    expect(page.locator(".rf-chooser")).to_contain_text("None yet")
    assert api(server, "GET", "/api/subsections") == []
    page.wait_for_function("(window.__rb.S.subShown || []).length === 0")

    # Organize with AI asks the library chat (which sees the region's papers), quick, even in Research mode
    page.evaluate("localStorage.setItem('rb.chatMode', JSON.stringify('research'))")
    page.reload()
    page.wait_for_function("window.__rb && window.__rb.S.nodes.size >= 12")
    page.evaluate(f"window.__rb.focusRegion({cid})")
    page.click("#rf-subs")
    with page.expect_request("**/api/chat/stream") as req:
        page.locator(".rf-chooser").get_by_role("button", name="Organize with AI").click()
    assert "Organize the region “Krypton models” into subsections." in req.value.post_data_json["question"]
    expect(page.locator("#chat-log .msg.assistant").last).not_to_have_class("pending", timeout=20_000)
    page.wait_for_function("!window.__rb.S.chatBusy")

    # the AI proposes subsections: a card, nothing changes until Apply
    page.evaluate("localStorage.setItem('rb.chatMode', JSON.stringify('quick'))")
    page.reload()
    page.wait_for_function("window.__rb && window.__rb.S.nodes.size >= 12")
    block = json.dumps({"changes": [{"op": "subsections", "region": "Krypton models", "subsections": [
        {"name": "Models", "ids": kr[:5]}, {"name": "Measurements", "ids": kr[5:]}]}]})
    page.keyboard.press("Escape")
    page.locator("#btn-chat").click()
    page.locator("#chat-input").fill(_ask_for(f"Two subsections.\n\n```rb-regions\n{block}\n```"))
    page.keyboard.press("Enter")
    card = page.locator("#chat-log .msg.assistant").last.locator(".re-card")
    expect(card).to_contain_text("Subsections for “Krypton models”: 2")
    expect(card).to_contain_text("Measurements (3)")
    assert api(server, "GET", "/api/subsections") == []
    card.get_by_role("button", name="Apply").click()
    expect(card).to_contain_text("Applied.")
    assert sorted(x["name"] for x in api(server, "GET", "/api/subsections")) == ["Measurements", "Models"]
    page.wait_for_function("(window.__rb.S.subsections || []).length === 2")
    card.get_by_role("button", name="Undo").click()
    expect(card).to_contain_text("Undone.")
    assert api(server, "GET", "/api/subsections") == []
    assert not page.errors


def test_the_legend_fits_again_after_the_chat_closes(ctx, server):
    """Worked out while the chat was open (the map reloaded then), the legend stayed that narrow after the chat closed
    and showed only "Paper, un". Without room it now drops whole entries, never half a word."""
    clear_vault(server)
    for i in range(3):
        api(server, "POST", "/api/notes", {"type": "paper", "title": f"Langmuir probe sheath {i}", "abstract": "probe sheath"})
    page = open_app(ctx, server)
    page.wait_for_function("window.__rb.S.nodes.size >= 3")
    first = page.locator("#legend > div").first
    expect(first).to_be_visible()
    wide = page.evaluate("document.querySelector('#legend').clientWidth")
    page.locator("#btn-chat").click()
    page.evaluate("window.__rb.refreshGraph()")
    page.wait_for_timeout(500)
    page.evaluate("window.__rb.closeChat()")
    page.wait_for_timeout(600)
    assert page.evaluate("document.querySelector('#legend').clientWidth") >= wide - 2
    cut = page.evaluate("""() => { const lg = document.querySelector('#legend'), r = lg.getBoundingClientRect();
        return [...lg.children].filter(el => el.offsetParent && el.getBoundingClientRect().right > r.right + 1).length; }""")
    assert cut == 0
    page.set_viewport_size({"width": 760, "height": 800})
    page.wait_for_timeout(400)
    cut = page.evaluate("""() => { const lg = document.querySelector('#legend'), r = lg.getBoundingClientRect();
        return [...lg.children].filter(el => el.offsetParent && el.getBoundingClientRect().right > r.right + 1).length; }""")
    assert cut == 0
    assert not page.errors


def test_you_make_subsections_by_hand_in_the_sheet_and_from_a_papers_menu(ctx, server):
    """New subsection: a name and the region's papers ticked; Papers changes which are in it; right-click a paper to
    put it in one, take it out, or start a new one with it."""
    clear_vault(server)
    kr = [api(server, "POST", "/api/notes", {"type": "paper", "title": f"Krypton collisional radiative model {i}",
                                             "abstract": "collisional radiative model krypton emission"})["id"] for i in range(8)]
    api(server, "POST", "/api/topics", {"name": "Krypton spectra", "members": kr})
    page = open_app(ctx, server)
    page.wait_for_function("window.__rb.S.nodes.size >= 8")
    page.wait_for_timeout(1500)
    cid = page.evaluate(f"window.__rb.S.nodes.get('{kr[0]}').cluster")
    page.evaluate(f"window.__rb.focusRegion({cid})")
    page.click("#rf-subs")
    page.locator(".rf-chooser").get_by_role("button", name="New subsection").click()
    ed = page.locator(".rf-editor")
    expect(ed).to_contain_text("New subsection of Krypton spectra")
    expect(ed.locator(".rf-pick")).to_have_count(8)
    ed.locator(".rf-sub-name").fill("Metastables")
    for t in ("model 0", "model 1", "model 2"):
        ed.locator(".rf-pick", has_text=t).locator("input").check()
    expect(ed).to_contain_text("3 papers")
    ed.locator(".rf-filter").fill("model 7")
    expect(ed.locator(".rf-pick:visible")).to_have_count(1)
    ed.locator(".rf-filter").fill("")
    ed.get_by_role("button", name="Make subsection").click()
    expect(page.locator(".rf-chooser .rf-sub")).to_contain_text("Metastables")
    (s,) = api(server, "GET", "/api/subsections")
    assert s["name"] == "Metastables" and sorted(s["members"]) == sorted(kr[:3])
    page.wait_for_function("(window.__rb.S.subShown || []).includes('Metastables')")

    # Papers: one out, one in
    page.locator(".rf-chooser .rf-sub").get_by_role("button", name="Papers").click()
    ed = page.locator(".rf-editor")
    ed.locator(".rf-pick", has_text="model 0").locator("input").uncheck()
    ed.locator(".rf-pick", has_text="model 5").locator("input").check()
    ed.get_by_role("button", name="Save").click()
    expect(page.locator(".rf-chooser .rf-sub")).to_be_visible()
    (s,) = api(server, "GET", "/api/subsections")
    assert sorted(s["members"]) == sorted([kr[1], kr[2], kr[5]])
    page.keyboard.press("Escape")

    def right_click(i):
        for _ in range(40):  # the layout settles after a change: wait until the dot stays put
            a = page.evaluate("(id) => { const n = window.__rb.S.nodes.get(id); return [n.x, n.y]; }", i)
            page.wait_for_timeout(250)
            b = page.evaluate("(id) => { const n = window.__rb.S.nodes.get(id); return [n.x, n.y]; }", i)
            if abs(a[0] - b[0]) + abs(a[1] - b[1]) < 0.05:
                break
        sx, sy = page.evaluate("(id) => { const fg = window.__rb.fg, n = window.__rb.S.nodes.get(id); const q = fg.graph2ScreenCoords(n.x, n.y); return [q.x, q.y]; }", i)
        box = page.locator("#graph").bounding_box()
        page.mouse.move(box["x"] + sx - 30, box["y"] + sy - 20)
        page.mouse.move(box["x"] + sx, box["y"] + sy, steps=6)
        page.wait_for_timeout(200)
        page.mouse.click(box["x"] + sx, box["y"] + sy, button="right")
        menu = page.locator(".node-menu")
        expect(menu.locator(".menu-subs .menu-label")).to_be_visible()
        return menu

    menu = right_click(kr[6])
    menu.locator(".menu-subs .menu-item", has_text="Put in Metastables").click()
    page.wait_for_timeout(500)
    assert kr[6] in api(server, "GET", "/api/subsections")[0]["members"]
    menu = right_click(kr[6])
    menu.locator(".menu-subs .menu-item", has_text="Take out of Metastables").click()
    page.wait_for_timeout(500)
    assert kr[6] not in api(server, "GET", "/api/subsections")[0]["members"]
    menu = right_click(kr[7])
    menu.locator(".menu-subs .menu-item", has_text="New subsection").click()
    ed = page.locator(".rf-editor")
    expect(ed.locator(".rf-pick input:checked")).to_have_count(1)
    ed.locator(".rf-sub-name").fill("Benchmarks")
    page.keyboard.press("Enter")
    expect(page.locator(".rf-chooser .rf-sub", has_text="Benchmarks")).to_be_visible()
    assert {x["name"]: x["members"] for x in api(server, "GET", "/api/subsections")}["Benchmarks"] == [kr[7]]
    assert not page.errors


def test_a_region_with_subsections_is_laid_out_in_order_and_holds_still(ctx, server):
    """Focused, each subsection is a block of columns under its name, oldest paper first; left, its papers close
    into a round cluster in the same place. The spots come from who is in what alone: a refresh moves nothing."""
    clear_vault(server)
    kr = [api(server, "POST", "/api/notes", {"type": "paper", "title": f"Krypton collisional radiative model {i}",
                                             "year": 2000 + (7 - i), "abstract": "collisional radiative model krypton"})["id"]
          for i in range(8)]
    api(server, "POST", "/api/topics", {"name": "Argon line models", "members": kr})
    api(server, "POST", "/api/subsections", {"name": "Metastable levels", "ids": kr[:5]})
    api(server, "POST", "/api/subsections", {"name": "Line ratios", "ids": kr[5:7]})
    page = open_app(ctx, server)
    page.wait_for_function("window.__rb.S.nodes.size >= 8 && (window.__rb.S.subsections || []).length === 2")
    page.wait_for_timeout(3500)
    pos = "(ids) => ids.map((i) => { const n = window.__rb.S.nodes.get(i); return [Math.round(n.x * 10) / 10, Math.round(n.y * 10) / 10]; })"
    loose = page.evaluate(pos, kr)
    cid = page.evaluate(f"window.__rb.S.nodes.get('{kr[0]}').cluster")
    page.evaluate(f"window.__rb.focusRegion({cid})")
    page.wait_for_timeout(2000)
    cols = page.evaluate(pos, kr)
    meta = cols[:5]
    assert len({x for x, _ in meta}) == 1, meta  # five papers: one column
    assert [y for _, y in meta] == sorted([y for _, y in meta], reverse=True), meta  # oldest (kr[4], 2003) at the top
    gap = lambda a, b: min(abs(p[1] - q[1]) + abs(p[0] - q[0]) for p in a for q in b)  # noqa: E731
    assert gap(meta, cols[5:7]) > 10 and gap(meta + cols[5:7], cols[7:]) > 10  # each block apart (the rest too)
    page.evaluate("window.__rb.refreshGraph()")
    page.wait_for_timeout(2500)
    assert page.evaluate(pos, kr) == cols  # a refresh moves nothing
    page.evaluate("window.__rb.unfocusRegion()")
    page.wait_for_timeout(2000)
    assert page.evaluate(pos, kr) == loose  # back as they were


def _drag(page, nid, to_id):
    """Drag dot nid onto dot to_id's spot (in screen pixels, through the real pointer)."""
    xy = """(i) => { const rb = window.__rb, n = rb.S.nodes.get(i), p = rb.fg.graph2ScreenCoords(n.x, n.y);
                     const r = document.querySelector('#graph canvas').getBoundingClientRect(); return [r.left + p.x, r.top + p.y]; }"""
    a, b = page.evaluate(xy, nid), page.evaluate(xy, to_id)
    page.mouse.move(*a)
    page.mouse.down()
    for k in range(1, 13):
        page.mouse.move(a[0] + (b[0] + 6 - a[0]) * k / 12, a[1] + (b[1] + 6 - a[1]) * k / 12)
        page.wait_for_timeout(30)
    page.mouse.up()


def test_drag_a_paper_into_a_subsection_or_another_region_and_it_belongs_there(ctx, server):
    clear_vault(server)
    xe = [api(server, "POST", "/api/notes", {"type": "paper", "title": f"Xenon collisional radiative model {i}",
                                             "abstract": "collisional radiative model xenon emission"})["id"] for i in range(7)]
    ha = [api(server, "POST", "/api/notes", {"type": "paper", "title": f"Hall thruster anomalous transport {i}",
                                             "abstract": "hall thruster anomalous electron transport"})["id"] for i in range(4)]
    api(server, "POST", "/api/topics", {"name": "Xenon models", "members": xe})
    api(server, "POST", "/api/topics", {"name": "Hall transport", "members": ha})
    for name, words in (("Tokamak edges", "tokamak divertor detachment edge"), ("Dusty plasmas", "dusty plasma grain charging"),
                        ("Laser diagnostics", "laser induced fluorescence diagnostics"), ("Sheaths", "plasma sheath wall probe")):
        ids = [api(server, "POST", "/api/notes", {"type": "paper", "title": f"{words} study {i}", "abstract": words})["id"]
               for i in range(3)]
        api(server, "POST", "/api/topics", {"name": name, "members": ids})
    s = api(server, "POST", "/api/subsections", {"name": "Excited states", "ids": xe[:3]})
    page = open_app(ctx, server)
    page.wait_for_function("window.__rb.S.nodes.size >= 23 && (window.__rb.S.subsections || []).length === 1")
    page.wait_for_timeout(3000)
    cid = page.evaluate(f"window.__rb.S.nodes.get('{xe[0]}').cluster")
    page.evaluate(f"window.__rb.focusRegion({cid})")
    page.wait_for_timeout(2200)
    _drag(page, xe[5], xe[1])  # from "Not in a subsection" onto the subsection's papers
    page.wait_for_function(f"window.__rb.S.nodes.get('{xe[5]}').sub === window.__rb.S.nodes.get('{xe[0]}').sub", timeout=15000)
    assert xe[5] in next(x for x in api(server, "GET", "/api/subsections") if x["id"] == s["id"])["members"]
    page.evaluate("window.__rb.unfocusRegion()")
    page.wait_for_timeout(2200)
    at = "(() => { const f = window.__rb.fg.d3Force('regions'); return Object.fromEntries(window.__rb.S.clusters.map((c) => [c.label, [f.regionAt(c.id).x, f.regionAt(c.id).y]])); })()"
    before = page.evaluate(at)
    _drag(page, ha[0], xe[4])  # a paper of the other region, into this one
    page.wait_for_function(f"window.__rb.S.nodes.get('{ha[0]}').cluster === {cid}", timeout=15000)
    page.wait_for_timeout(1500)
    # the regions stay where they were: only the paper moves (they used to be laid out afresh, reshuffling the map)
    after = page.evaluate(at)
    assert len(before) == 6 and set(after) == set(before)
    for k, (x0, y0) in before.items():
        assert abs(after[k][0] - x0) + abs(after[k][1] - y0) < 12, (k, before, after)
    topics = {t["name"]: t for t in api(server, "GET", "/api/topics")}
    assert topics["Xenon models"]["count"] == 8 and topics["Hall transport"]["count"] == 3


def test_right_click_a_regions_name_to_make_it_a_subsection_and_a_subsections_name_to_take_it_out(ctx, server):
    """A region's name on the map answers a right-click: the whole region goes into another one, where it is a
    subsection under its name. That subsection's name answers one too: it comes out as a region of its own. Undo
    puts each back."""
    clear_vault(server)
    kr = [api(server, "POST", "/api/notes", {"type": "paper", "title": f"Argon collisional radiative model {i}",
                                             "abstract": "collisional radiative model argon emission"})["id"] for i in range(8)]
    ha = [api(server, "POST", "/api/notes", {"type": "paper", "title": f"Hall thruster breathing mode {i}",
                                             "abstract": "hall thruster breathing oscillation discharge"})["id"] for i in range(4)]
    api(server, "POST", "/api/topics", {"name": "Argon models", "members": kr})
    api(server, "POST", "/api/topics", {"name": "Ion thrusters", "members": ha})
    page = open_app(ctx, server)
    page.wait_for_function("window.__rb.S.nodes.size >= 12 && (window.__rb.S.regionLabels || []).length >= 2")
    page.wait_for_timeout(1500)
    mine = ("Argon models", "Ion thrusters")  # the server is shared: other tests' regions are still there, empty
    regions = lambda: sorted(t["name"] for t in api(server, "GET", "/api/topics") if t["name"] in mine)
    subs = lambda: sorted(x["name"] for x in api(server, "GET", "/api/subsections") if x["name"] in mine)

    def right_click_region(name):
        at = page.evaluate("""async (name) => { const rb = window.__rb;
            const where = () => { const r = (rb.S.regionLabels || []).find((x) => x.label === name), b = r && r.box;
              const p = b && rb.fg.graph2ScreenCoords((b[0] + b[2]) / 2, (b[1] + b[3]) / 2); return p ? [p.x, p.y] : null; };
            // the map glides to where it shows everything: the name is clicked once it has stayed where it is for a second
            let at = where(), since = performance.now(); const end = since + 20000;
            while (performance.now() - since < 1000 && performance.now() < end) {
              await new Promise((f) => setTimeout(f, 50)); const now = where();
              if (!at || !now || Math.hypot(now[0] - at[0], now[1] - at[1]) > 0.5) { at = now; since = performance.now(); } }
            return at; }""", name)
        g = page.locator("#graph").bounding_box()
        page.mouse.click(g["x"] + at[0], g["y"] + at[1], button="right")

    right_click_region("Ion thrusters")
    menu = page.locator(".node-menu")
    expect(menu.locator(".menu-label").first).to_have_text("Ion thrusters")
    expect(menu.locator(".menu-label", has_text="Make it a subsection of")).to_be_visible()
    menu.locator(".menu-item", has_text="Argon models").click()
    page.wait_for_function("(window.__rb.S.subsections || []).some((x) => x.name === 'Ion thrusters')")
    assert regions() == ["Argon models"] and subs() == ["Ion thrusters"]
    cid = page.evaluate(f"window.__rb.S.nodes.get('{kr[0]}').cluster")
    assert page.evaluate(f"window.__rb.S.nodes.get('{ha[0]}').cluster") == cid

    # undo: two regions again; redo: one, with the subsection
    page.evaluate("window.RB.undo.undo()")
    page.wait_for_function("!(window.__rb.S.subsections || []).some((x) => x.name === 'Ion thrusters')")
    assert regions() == ["Argon models", "Ion thrusters"] and subs() == []
    page.evaluate("window.RB.undo.redo()")
    page.wait_for_function("(window.__rb.S.subsections || []).some((x) => x.name === 'Ion thrusters')")
    assert regions() == ["Argon models"]

    # the subsection's name (its region focused): out again, a region of its own
    cid = page.evaluate(f"window.__rb.S.nodes.get('{kr[0]}').cluster")
    page.evaluate(f"window.__rb.focusRegion({cid})")
    page.wait_for_function("(window.__rb.S.subShown || []).includes('Ion thrusters')")
    page.wait_for_timeout(1500)  # the zoom to it has finished
    box = page.evaluate("""() => { const rb = window.__rb, x = rb.S.subsections.find((y) => y.name === 'Ion thrusters');
        return rb.S.subBoxes.find((b) => b.sub === x.sub).box; }""")
    g = page.locator("#graph").bounding_box()
    page.mouse.click(g["x"] + (box[0] + box[2]) / 2, g["y"] + (box[1] + box[3]) / 2, button="right")
    expect(menu.locator(".menu-label").first).to_have_text("Ion thrusters")
    expect(menu.locator(".menu-item", has_text="Delete subsection")).to_be_visible()
    menu.locator(".menu-item", has_text="Take out of Argon models").click()
    page.wait_for_function("!(window.__rb.S.subsections || []).some((x) => x.name === 'Ion thrusters')")
    assert regions() == ["Argon models", "Ion thrusters"] and subs() == []
    members = lambda name: api(server, "GET", "/api/topics/" + next(t["slug"] for t in api(server, "GET", "/api/topics") if t["name"] == name))["members"]
    assert members("Ion thrusters") == ha and members("Argon models") == kr
    assert not page.errors, page.errors
