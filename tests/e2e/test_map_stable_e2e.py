"""The map holds still: dots move only when you move them (or ask for a fresh layout), never on their own.

A user on 2.8.2: "the nodes randomly shift around". Every refresh of the map that changed anything at all (a note
edited on disk, so its similarities were worked out again; the window coming back to the front; a new paper) laid
the whole map out again from where the dots were, and every dot glided a few pixels (up to hundreds when the regions
were arranged afresh). After a reload the map came out different again. Now a dot already on the map stays exactly
where it is, a new paper finds a place without moving the others, and a reload shows the map as it was left.
"""
from __future__ import annotations

import time

import pytest
from rb_testserver import note_file

from test_e2e import api, clear_vault, expect

pytest.importorskip("playwright.sync_api", reason="playwright is not installed")

REGIONS = {
    "Plasma": ["Hall thruster wall erosion", "Hollow cathode plume oscillations", "Magnetic nozzle detachment",
               "Sheath electron emission", "Ion beam neutralization", "Sputter yield of boron nitride",
               "Electron impact ionization of xenon", "Anomalous electron transport", "Langmuir probe diagnostics",
               "Thruster lifetime modeling", "Helicon plasma source", "Plume divergence"],
    "Neuroscience": ["Hippocampal place cells", "Dopamine reward prediction", "Cortical synaptic plasticity",
                     "Oscillations in memory consolidation", "Prefrontal working memory", "Long term potentiation",
                     "Grid cells in entorhinal cortex", "Sensory cortex coding", "Replay during sleep",
                     "Neuromodulation of learning", "Spiking network dynamics", "Astrocytes and transmission"],
    "Machine learning": ["Transformer attention", "Diffusion image generation", "Policy gradient methods",
                         "Graph neural networks", "Scaling laws for language models", "Contrastive representations",
                         "Vision transformers", "Proximal policy optimization", "Optimizers for deep networks",
                         "Instruction fine tuning", "Diffusion sampling", "Self supervised learning"],
}
TOL = 0.5  # map units: well under a pixel at the zoom the map opens at

POS = "() => { const o = {}; for (const n of window.__rb.S.nodes.values()) o[n.id] = [n.x, n.y]; return o; }"


def _moved(before, after, skip=()):
    out = []
    for k, (x, y) in before.items():
        if k in skip or k not in after:
            continue
        d = ((after[k][0] - x) ** 2 + (after[k][1] - y) ** 2) ** 0.5
        if d > TOL:
            out.append((k, round(d, 2)))
    return sorted(out, key=lambda t: -t[1])


def _settled(page):
    """No glide under way (the layout and the view's framing are done)."""
    page.wait_for_function("() => (window.__rb.S.stops || 0) >= 1", timeout=30000)
    page.wait_for_timeout(1800)  # a glide is 1.4 s


def test_dots_stay_put_through_background_refreshes_a_new_paper_and_a_reload(ctx, server):
    clear_vault(server)
    region_of, ids = {}, {}
    for ri, (name, titles) in enumerate(REGIONS.items()):
        for t in titles:
            nid = api(server, "POST", "/api/notes", {"type": "paper", "title": t, "abstract": f"{t}. A study in {name.lower()}."})["id"]
            region_of[nid] = ri
            ids[t] = nid
    clusters = [{"id": i, "label": name, "size": len(ts), "topic": None, "near": []} for i, (name, ts) in enumerate(REGIONS.items())]
    fetched = []

    def three_regions(route):
        # three fixed regions (the test library's automatic ones change with every paper)
        resp = route.fetch()
        g = resp.json()
        for n in g["nodes"]:
            n["cluster"], n["sub"] = region_of.get(n["id"], -1), -1
        g["clusters"] = clusters
        fetched.append(time.monotonic())
        route.fulfill(response=resp, json=g)

    page = ctx.new_page()
    page.errors = []
    page.on("pageerror", lambda e: page.errors.append(str(e)))
    page.route("**/api/graph", three_regions)
    page.goto(server["base"] + "/")
    page.wait_for_function("(n) => window.__rb && window.__rb.fg && window.__rb.S.nodes.size >= n", arg=36)
    _settled(page)
    p0 = page.evaluate(POS)
    assert len(p0) == 36

    # idle: nothing moves
    page.wait_for_timeout(8000)
    assert _moved(p0, page.evaluate(POS)) == [], "dots moved while nobody touched the map"

    # a note edited outside the app (Obsidian, a sync): the server sends notes-changed, the map refreshes with new
    # similarities, so the map is laid out again (a stop), and still no dot moves
    stops = page.evaluate("window.__rb.S.stops")
    n0 = len(fetched)
    f = note_file(server["vault"], ids["Hall thruster wall erosion"])
    f.write_text(f.read_text(encoding="utf-8") + "\nSecondary electron emission and sputtering of the channel walls.\n", encoding="utf-8")
    deadline = time.monotonic() + 15
    while len(fetched) == n0 and time.monotonic() < deadline:
        page.wait_for_timeout(100)
    assert len(fetched) > n0, "the map wasn't refreshed after a note changed on disk"
    _settled(page)
    assert page.evaluate("window.__rb.S.stops") > stops, "the refresh didn't change the map (the test edits nothing)"
    assert _moved(p0, page.evaluate(POS)) == [], "dots moved when a note changed on disk"

    # the app's own refreshes: the window coming back to the front, another window of the app (its viewer
    # heartbeat), a resize, and an edit that changes similarities, then a refresh
    page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
    other = ctx.new_page()
    other.goto(server["base"] + "/")
    page.wait_for_timeout(9000)  # past a viewer heartbeat (8 s)
    other.close()
    page.set_viewport_size({"width": 1180, "height": 820})
    api(server, "PUT", f"/api/notes/{ids['Transformer attention']}", {"body": "Attention layers, sparse attention and long context transformers."})
    page.evaluate("window.__rb.refreshGraph()")
    _settled(page)
    assert _moved(p0, page.evaluate(POS)) == [], "dots moved on a background refresh"

    # a new paper: it finds a place in its region, and nothing else moves
    new = api(server, "POST", "/api/notes", {"type": "paper", "title": "Erosion of magnetically shielded thrusters", "abstract": "plasma"})["id"]
    region_of[new] = 0
    page.evaluate("window.__rb.refreshGraph()")
    page.wait_for_function("(id) => window.__rb.S.nodes.has(id)", arg=new)
    _settled(page)
    p1 = page.evaluate(POS)
    assert _moved(p0, p1) == [], "a new paper moved the dots already on the map"
    inside = page.evaluate("""(id) => { const n = window.__rb.S.nodes.get(id), a = window.__rb.fg.d3Force('regions').regionAt(0);
      return Math.hypot(n.x - a.x, n.y - a.y) <= a.r; }""", new)
    assert inside, "the new paper wasn't put in its region"

    # a reload shows the map as it was left
    page.reload()
    page.wait_for_function("(n) => window.__rb && window.__rb.fg && window.__rb.S.nodes.size >= n", arg=37)
    _settled(page)
    assert _moved(p1, page.evaluate(POS)) == [], "the map came back different after a reload"
    assert not page.errors


DOTS = """() => { const rb = window.__rb, rf = rb.fg.d3Force('regions'), o = {};
  for (const n of rb.S.nodes.values()) { if (n.type === 'fragment') continue; const a = rf.regionAt(n.cluster);
    o[n.id] = [n.x, n.y, n.cluster, rb.nodeRadius(n), a ? [a.x, a.y, a.r] : null]; }
  return o; }"""


def test_clean_up_tidies_the_map_as_you_arranged_it(ctx, server):
    """Clean up is a tidy of your own arrangement, not a fresh layout: dots on top of each other step apart, a dot
    dragged out of its region goes back in, and each dot moves as little as it can, so the order of the dots in
    each region (left to right, top to bottom) is kept and the regions stay where they are. A second Clean up
    changes nothing, the result is kept after a reload, and Undo puts the dots back."""
    import math
    clear_vault(server)
    region_of = {}
    for ri, (name, titles) in enumerate(REGIONS.items()):
        for t in titles[:8]:
            region_of[api(server, "POST", "/api/notes", {"type": "paper", "title": t, "abstract": t})["id"]] = ri
    clusters = [{"id": i, "label": name, "size": 8, "topic": None, "near": []} for i, name in enumerate(REGIONS)]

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
    page.route("**/api/graph", three_regions)
    page.goto(server["base"] + "/")
    page.wait_for_function("(n) => window.__rb && window.__rb.fg && window.__rb.S.nodes.size >= n", arg=24)
    _settled(page)

    # your own arrangement: one dot dragged across its region with the mouse, then a few dots put right on top of
    # (or almost on) others, and one dragged out past its region's edge (as a drop that lands there would)
    d0 = page.evaluate(DOTS)
    by = {}
    for i, v in d0.items():
        by.setdefault(v[2], []).append(i)
    mover = by[0][0]
    sx, sy = page.evaluate("(id) => { const fg = window.__rb.fg, n = window.__rb.S.nodes.get(id); const p = fg.graph2ScreenCoords(n.x, n.y); return [p.x, p.y]; }", mover)
    box = page.locator("#graph").bounding_box()
    page.mouse.move(box["x"] + sx, box["y"] + sy)
    page.mouse.down()
    for i in range(1, 11):
        page.mouse.move(box["x"] + sx + 3 * i, box["y"] + sy - 2 * i)
    page.mouse.up()
    page.wait_for_timeout(600)
    page.evaluate("""([pairs, out]) => { const rb = window.__rb, rf = rb.fg.d3Force('regions');
      const place = (n, x, y) => { const a = rf.regionAnchorOf(n); n.x = x; n.y = y; n.__home = [x, y]; n.__userPin = true; n.__pinRel = [x - a.x, y - a.y]; };
      for (const [a, b, dx, dy] of pairs) { const m = rb.S.nodes.get(b); place(rb.S.nodes.get(a), m.x + dx, m.y + dy); }
      const n = rb.S.nodes.get(out), a = rf.regionAnchorOf(n), d = Math.hypot(n.x - a.x, n.y - a.y) || 1;
      place(n, a.x + (n.x - a.x) / d * (a.r + 12), a.y + (n.y - a.y) / d * (a.r + 12)); rb.kick(200); }""",
                  [[[by[0][1], by[0][2], 0.6, 0.3], [by[1][1], by[1][2], 0, 0], [by[2][1], by[2][2], -1.2, 0.8],
                    [by[2][3], by[2][4], 2.0, -1.0]], by[1][5]])
    page.wait_for_timeout(300)
    before = page.evaluate(DOTS)
    anchors = {c: v[4] for v in before.values() for c in [v[2]]}

    def overlaps(d):
        ids = list(d)
        return [(a, b) for i, a in enumerate(ids) for b in ids[i + 1:]
                if math.hypot(d[a][0] - d[b][0], d[a][1] - d[b][1]) < d[a][3] + d[b][3]]
    assert overlaps(before), "the test's arrangement has no overlaps to tidy"

    page.locator("#btn-cleanup").click()
    expect(page.locator(".toast", has_text="Tidied the map")).to_be_visible()
    page.wait_for_timeout(1500)
    after = page.evaluate(DOTS)
    assert overlaps(after) == [], "dots still overlap after Clean up"
    for i, v in after.items():  # every dot inside its own region, and the regions where they were
        a = v[4]
        assert a == anchors[v[2]], ("a region moved", v[2], a, anchors[v[2]])
        assert math.hypot(v[0] - a[0], v[1] - a[1]) <= a[2] - v[3], ("a dot outside its region", i)
    # the order of the dots in each region is kept (pairs clearly apart before stay in the same order; the dot that
    # was out of its region comes straight back in, past others)
    inside = lambda i: math.hypot(before[i][0] - before[i][4][0], before[i][1] - before[i][4][1]) <= before[i][4][2]
    for c, mem in by.items():
        mem = [i for i in mem if inside(i)]
        for i, a in enumerate(mem):
            for b in mem[i + 1:]:
                for k in (0, 1):
                    gap = before[b][k] - before[a][k]
                    if abs(gap) > 3:
                        assert (after[b][k] - after[a][k]) * gap > 0, ("order changed", a, b, "xy"[k], gap, after[b][k] - after[a][k])
    moves = [math.hypot(after[i][0] - before[i][0], after[i][1] - before[i][1]) for i in before]
    mean_r = sum(a[2] for a in anchors.values()) / len(anchors)
    assert sum(moves) / len(moves) < 0.15 * mean_r, (sum(moves) / len(moves), mean_r)
    assert max(moves) < 0.6 * mean_r, (max(moves), mean_r)
    # the names have room: no two drawn names overlap (S.labelHits: each drawn name's box on screen, with 2 px of air round it and 3 under)
    page.wait_for_timeout(300)
    boxes = page.evaluate("() => (window.__rb.S.labelHits || []).map((b) => [b[1] + 2, b[2] + 2, b[3] - 2, b[4] - 5])")
    for i, a in enumerate(boxes):
        for b in boxes[i + 1:]:
            assert not (a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]), ("names overlap", a, b)

    # a second Clean up: nothing to do
    page.locator("#btn-cleanup").click()
    expect(page.locator(".toast", has_text="already tidy")).to_be_visible()
    page.wait_for_timeout(1000)
    assert _moved({k: v[:2] for k, v in after.items()}, page.evaluate(POS)) == []

    # kept after a reload
    page.reload()
    page.wait_for_function("(n) => window.__rb && window.__rb.fg && window.__rb.S.nodes.size >= n", arg=24)
    _settled(page)
    assert _moved({k: v[:2] for k, v in after.items()}, page.evaluate(POS)) == [], "Clean up wasn't kept after a reload"
    assert not page.errors


def test_clean_up_can_be_undone(ctx, server):
    """Undo in Clean up's message puts every dot it moved back where it was."""
    clear_vault(server)
    ids = [api(server, "POST", "/api/notes", {"type": "paper", "title": t})["id"] for t in REGIONS["Plasma"][:5]]
    page = ctx.new_page()
    page.errors = []
    page.on("pageerror", lambda e: page.errors.append(str(e)))
    page.goto(server["base"] + "/")
    page.wait_for_function("(n) => window.__rb && window.__rb.fg && window.__rb.S.nodes.size >= n", arg=5)
    _settled(page)
    page.evaluate("(ids) => { const S = window.__rb.S, a = S.nodes.get(ids[0]), b = S.nodes.get(ids[1]); b.x = a.x + 0.4; b.y = a.y; }", ids)
    p0 = page.evaluate(POS)
    page.locator("#btn-cleanup").click()
    page.locator(".toast", has_text="Tidied the map").get_by_role("button", name="Undo").click()
    page.wait_for_timeout(1200)
    assert _moved(p0, page.evaluate(POS)) == []
    assert not page.errors


def test_fit_shows_a_map_too_large_for_the_usual_smallest_zoom(ctx, server):
    """Thousands of papers in no region lie on a wide ring: "Fit" stopped at its smallest zoom, on the empty middle."""
    clear_vault(server)
    for i in range(6):
        api(server, "POST", "/api/notes", {"type": "paper", "title": f"Paper number {i}"})
    page = ctx.new_page()
    page.goto(server["base"] + "/")
    page.wait_for_function("() => window.__rb && window.__rb.fg && window.__rb.S.nodes.size >= 6")
    _settled(page)
    page.evaluate("""() => { let i = 0; for (const n of window.__rb.S.nodes.values()) {
        const a = i++ * Math.PI / 3; n.x = n.fx = 9000 * Math.cos(a); n.y = n.fy = 9000 * Math.sin(a); } }""")
    page.click("#btn-zoom-fit")
    page.wait_for_function("""() => [...window.__rb.S.nodes.values()].every((n) => {
        const p = window.__rb.fg.graph2ScreenCoords(n.x, n.y); return p.x > 0 && p.y > 0 && p.x < innerWidth && p.y < innerHeight; })""", timeout=5000)


def _made_up_map(page, sizes, near):
    """The server's map swapped for one of made-up regions: sizes[i] papers each, near[i] = [[another region, how related]]."""
    def answer(route):
        resp = route.fetch()
        g = resp.json()
        paper = {"type": "paper", "year": 2020, "authors": [], "tags": [], "parent": "", "quote": "", "degree": 0, "sub": -1, "mass": 1,
                 "opens": 0, "has_pdf": False, "status": "", "source": "", "url": "", "private": False}
        g["nodes"] = [{**paper, "id": f"p{r}-{k}", "title": f"Paper {k}", "cluster": r} for r, n in enumerate(sizes) for k in range(n)]
        g["clusters"] = [{"id": r, "label": f"R{r}", "size": n, "topic": None, "near": near[r]} for r, n in enumerate(sizes)]
        g["links"], g["similar"], g["subsections"] = [], [], []
        route.fulfill(response=resp, json=g)
    page.route("**/api/graph", answer)


# where a new map puts twelve regions, as the versions up to 3.1.0 did
PLACES = [[-38.2, -5.07], [-162.02, 46.66], [83.07, 3.19], [58.67, 94.45], [-156.73, -45.52], [78.86, -85.79],
          [-49.82, 87.22], [-25.1, -95.72], [189.03, 0.43], [-270.38, 0.43], [178.21, -78.28], [160.9, 84.9]]


def test_a_new_map_puts_its_regions_where_earlier_versions_did(ctx, server):
    """The arrangement was made faster for hundreds of regions; it must come out the same."""
    page = ctx.new_page()
    sizes = [14, 11, 9, 8, 7, 6, 5, 4, 3, 3, 2, 2]
    _made_up_map(page, sizes, [[[(r * 5 + 1) % 12, 0.9], [(r + 3) % 12, 0.4]] if r % 3 else [] for r in range(12)])
    page.goto(server["base"] + "/")
    _settled(page)
    at = page.evaluate("() => [...Array(12).keys()].map((r) => { const a = window.__rb.fg.d3Force('regions').regionAt(r); return [a.x, a.y]; })")
    assert all(abs(a - b) < TOL for p, q in zip(at, PLACES) for a, b in zip(p, q)), at


def test_hundreds_of_small_regions_are_placed_without_measuring_every_pair_each_time(ctx, server):
    """5,000 papers in 840 automatic regions: every pair of regions was measured 300 times, and the page stood still for a
    minute. Counted here, not timed: exact distances are for the pairs that are near each other."""
    page = ctx.new_page()
    n = 200
    _made_up_map(page, [2] * n, [[[(r * 7 + 1) % n, 0.5]] for r in range(n)])
    page.add_init_script("window.__measured = 0; const h = Math.hypot; Math.hypot = (...a) => { window.__measured++; return h(...a); };")
    page.goto(server["base"] + "/")
    page.wait_for_function("() => window.__rb && window.__rb.S.stops >= 1", timeout=60000)
    measured = page.evaluate("window.__measured")
    assert measured < 300 * n * n / 4, measured
