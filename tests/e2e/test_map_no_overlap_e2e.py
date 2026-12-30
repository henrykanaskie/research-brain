"""No two dots of the map ever sit on top of each other, in regions of any size, in Chromium and WebKit.

A user on 2.8.11: "there are papers in some sections that aren't spaced, they're actually all clumped together into
one line". Their two small regions had been dragged beside a region with subsections, whose disc (sized for its
subsections' columns) reached over both. A paper must be inside its own region and out of every other one; for those
papers the two can't both hold. Clean up settled it by putting every paper of the small region on the same short
stretch of the big one's rim, on top of each other in a row; the pile was then kept as "where the dots are" (and
written over the pins of the dots the user had placed), so it came back on every load.

Checked here from the page, on what is drawn:
- regions of 1, 2, 7, 50 and 500 papers (papers that are the same in everything, papers with no similarity to
  anything, papers in no region): no two dots overlap on screen, every paper is inside its region, and a reload shows
  the same map;
- papers that really are identical or have no abstract, through the server's own regions;
- a small region lying in a bigger one's disc: the layout spreads its papers in it, and Clean up keeps them apart;
- a pile kept by an earlier version (with pins in it) is taken apart on load, a pin of a dot now in another region is
  let go, and a sound pin stays exactly where it was.
"""
from __future__ import annotations

import json
import math
import time

import pytest

from test_e2e import api, clear_vault

pytest.importorskip("playwright.sync_api", reason="playwright is not installed")

WAIT = 60_000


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


# every dot as drawn: its place on screen and in the map, the radius it is drawn with at this zoom, its region's disc
DOTS = """() => { const rb = window.__rb, fg = rb.fg, rf = fg.d3Force('regions'), k = fg.zoom(), out = [];
  for (const n of rb.S.nodes.values()) {
    if (n.type === 'fragment') continue;
    const p = fg.graph2ScreenCoords(n.x, n.y), a = n.cluster >= 0 ? rf.regionAt(n.cluster) : null;
    out.push({ id: n.id, x: n.x, y: n.y, sx: p.x, sy: p.y, r: rb.nodeRadius(n), px: rb.drawnRadius(n, k) * k, cluster: n.cluster,
      pin: !!n.__userPin, region: a ? [a.x, a.y, a.r] : null });
  }
  return { k, dots: out }; }"""


def _node(i, cluster, **kw):
    return {"id": f"p{i:04d}", "type": "paper", "title": kw.get("title", f"Paper {i}"), "year": kw.get("year", 1990 + i % 30),
            "authors": [kw.get("author", f"Author{i}")], "tags": [], "parent": "", "quote": "", "degree": 0, "cluster": cluster,
            "sub": -1, "mass": kw.get("mass", 120), "opens": 0, "has_pdf": False, "status": "", "source": "", "url": "",
            "private": False, "cards": 0}


def _graph(sizes, loose=0, same=(), unlinked=()):
    """A library as /api/graph gives it: one region per size, `loose` papers in none. Regions in `same` hold papers
    that are the same in everything (title, year, author, length, every pair as similar as can be); regions in
    `unlinked` have no similarity lines at all (papers nothing is known about)."""
    nodes, similar, clusters, i = [], [], [], 0
    for cid, size in enumerate(sizes):
        mem = []
        for _ in range(size):
            kw = {"title": "The same paper", "year": 2001, "author": "Same", "mass": 80} if cid in same else {}
            nodes.append(_node(i, cid, **kw))
            mem.append(nodes[-1]["id"])
            i += 1
        clusters.append({"id": cid, "label": f"Region {cid} of {size}", "size": size, "topic": None, "near": []})
        if cid in unlinked:
            continue
        if cid in same:
            similar += [{"source": a, "target": b, "score": 1.0, "tree": j == k + 1}
                        for k, a in enumerate(mem) for j, b in enumerate(mem) if j > k and j - k <= 6]
        else:  # a chain (the server's tree) and a few closer pairs
            similar += [{"source": mem[k], "target": mem[k + 1], "score": 0.3 + (k % 5) * 0.1, "tree": True} for k in range(size - 1)]
            similar += [{"source": mem[k], "target": mem[k + 3], "score": 0.5} for k in range(0, size - 3, 4)]
    for _ in range(loose):
        nodes.append(_node(i, -1))
        i += 1
    return {"nodes": nodes, "links": [], "similar": similar, "clusters": clusters, "embedder": "tfidf", "subsections": [],
            "question_links": [], "card_links": []}


def _open(ctx, server, graph=None, storage=None, want=None):
    """The app with this graph as its library, and (first load only) this localStorage."""
    page = ctx.new_page()
    page.set_default_timeout(WAIT)
    page.errors = []
    # (WebKit reports a request that was under way when the page was left for the next load as an error of the page)
    # with where it was thrown: "The provided value is non-finite" once in a full run on a Mac (WebKit, after a
    # second Clean up) named no line, and no call of the map's own code that refuses such a number was found
    page.on("pageerror", lambda e: None if "due to access control checks" in str(e)
            else page.errors.append(f"{e} (thrown at: {str(getattr(e, 'stack', '') or 'no stack given')[:1500]})"))
    if graph is not None:
        # answered in the page itself: a route isn't asked in WebKit once the app's service worker is there (the
        # second load), and the real, empty library came through
        page.add_init_script("(() => { const g = %s, real = window.fetch; window.fetch = (u, o) => (/\\/api\\/graph(\\?|$)/.test(String((u && u.url) || u))"
                             " ? Promise.resolve(new Response(g, { status: 200, headers: { 'Content-Type': 'application/json' } })) : real(u, o)); })()"
                             % json.dumps(json.dumps(graph)))
    if storage:
        page.add_init_script("(() => { if (localStorage.getItem('rb.__seeded')) return; const d = %s;"
                             " for (const k in d) localStorage.setItem(k, d[k]); localStorage.setItem('rb.__seeded', '1'); })()"
                             % json.dumps({"rb." + k: json.dumps(v) for k, v in storage.items()}))
    page.goto(server["base"] + "/")
    _settled(page, want if want is not None else len(graph["nodes"]))
    return page


def _reload(page, server):
    page.goto(server["base"] + "/")


def _settled(page, n):
    # asked with evaluate, not wait_for_function: that one is run with eval, which the app's CSP refuses in WebKit
    # after a reload (tests/e2e/conftest.py), and there it waits out its whole time
    end = time.monotonic() + WAIT / 1000
    while not page.evaluate("(n) => !!(window.__rb && window.__rb.fg && window.__rb.S.nodes.size >= n && (window.__rb.S.stops || 0) >= 1)", n):
        assert time.monotonic() < end, "the map didn't load"
        page.wait_for_timeout(200)
    # the glide and the framing of the view are over when two looks a moment apart show the same picture
    last = None
    for _ in range(60):
        page.wait_for_timeout(500)
        now = page.evaluate("() => { const rb = window.__rb; let s = rb.fg.zoom(); for (const n of rb.S.nodes.values()) s += n.x * 3 + n.y; return s; }")
        if last is not None and abs(now - last) < 1e-6:
            return
        last = now
    raise AssertionError("the map never came to rest")


def _check(page, what, inside=0.5):
    """No two dots overlap as drawn (nor in the map's own units, whatever the zoom), and each paper is in its region."""
    d = page.evaluate(DOTS)
    dots = sorted(d["dots"], key=lambda p: p["x"])
    assert all(math.isfinite(p["x"]) and math.isfinite(p["y"]) for p in dots), f"{what}: a dot without a place"
    on_screen, in_map = [], []
    for i, a in enumerate(dots):
        for b in dots[i + 1:]:
            if b["x"] - a["x"] > 8:
                break
            if math.hypot(b["x"] - a["x"], b["y"] - a["y"]) < a["r"] + b["r"] + 1:
                in_map.append((a["id"], b["id"], round(math.hypot(b["x"] - a["x"], b["y"] - a["y"]), 2)))
            if math.hypot(b["sx"] - a["sx"], b["sy"] - a["sy"]) < a["px"] + b["px"] + 0.5:
                on_screen.append((a["id"], b["id"], round(math.hypot(b["sx"] - a["sx"], b["sy"] - a["sy"]), 1), round(a["px"] + b["px"], 1)))
    assert not in_map, f"{what}: {len(in_map)} pairs of dots on top of each other in the map, e.g. {in_map[:5]}"
    assert not on_screen, f"{what}: {len(on_screen)} pairs of dots overlap on screen at zoom {d['k']:.2f}, e.g. {on_screen[:5]}"
    if inside is not None:
        out = [(p["id"], p["cluster"]) for p in dots if p["region"] and not p["pin"]
               and math.hypot(p["x"] - p["region"][0], p["y"] - p["region"][1]) > p["region"][2] + inside]
        assert not out, f"{what}: {len(out)} papers outside their region, e.g. {out[:5]}"
    assert not page.errors, page.errors
    return {p["id"]: p for p in dots}


def _moved(a, b, tol=0.5):
    return sorted(((k, round(math.hypot(b[k]["x"] - p["x"], b[k]["y"] - p["y"]), 2)) for k, p in a.items()
                   if k in b and math.hypot(b[k]["x"] - p["x"], b[k]["y"] - p["y"]) > tol), key=lambda t: -t[1])


def _spread(dots, cluster):
    """How far apart the two furthest papers of a region are, in map units."""
    mem = [p for p in dots.values() if p["cluster"] == cluster]
    return max((math.hypot(a["x"] - b["x"], a["y"] - b["y"]) for a in mem for b in mem), default=0.0)


def test_regions_of_1_2_7_50_and_500_papers_have_every_dot_apart(ctx, server):
    # region 2: seven papers the same in everything; region 5: seven nothing is known about; 9 papers in no region
    g = _graph([500, 50, 7, 2, 1, 7], loose=9, same={2}, unlinked={5})
    page = _open(ctx, server, g)
    first = _check(page, "first load")
    assert len(first) == 576
    for cid in (2, 5):
        assert _spread(first, cid) > 20, f"the seven papers of region {cid} are bunched together ({_spread(first, cid):.1f} map units)"
    _reload(page, server)
    _settled(page, 576)
    again = _check(page, "after a reload")
    assert _moved(first, again) == [], "the map came back different after a reload"
    # the same library opened afresh (nothing kept from last time) gives the same map: where a dot sits doesn't
    # depend on chance
    page.evaluate("localStorage.clear()")
    _reload(page, server)
    _settled(page, 576)
    fresh = _check(page, "opened afresh")
    assert _moved(first, fresh) == [], "the same library laid out twice gave two different maps"


def test_identical_papers_and_papers_without_an_abstract_sit_apart(ctx, server):
    """Through the server's own regions and similarities: seven copies of one paper, seven with only a title (two
    of them the same title), and a pair."""
    clear_vault(server)
    for i in range(7):
        api(server, "POST", "/api/notes", {"type": "paper", "title": "Electron impact ionization cross sections of xenon", "year": 1980,
                                           "authors": ["A. Vriens"], "abstract": "Binary encounter cross sections for ionization of xenon by electron impact."})
    for t in ["Hall thruster plume model", "Hall thruster plume model", "Hollow cathode model", "Ion optics erosion",
              "Magnetic nozzle", "Plume neutralization", "Thruster lifetime"]:
        api(server, "POST", "/api/notes", {"type": "paper", "title": t})
    for t in ["Hippocampal place cells in the rat", "Grid cells in entorhinal cortex"]:
        api(server, "POST", "/api/notes", {"type": "paper", "title": t, "abstract": t + ". Neurons that code for position."})
    page = _open(ctx, server, want=16)
    first = _check(page, "identical papers")
    assert len(first) == 16
    _reload(page, server)
    _settled(page, 16)
    assert _moved(first, _check(page, "identical papers, reloaded")) == [], "the map came back different after a reload"
    clear_vault(server)


def _vault(server):
    return api(server, "GET", "/api/status")["vault"]


def test_a_region_lying_in_another_ones_disc_keeps_its_papers_apart_also_after_clean_up(ctx, server):
    """Two regions you dragged together: the smaller one's middle is inside the bigger one's disc. Its papers are
    spread in their own region (not pushed out onto the big one's rim in a row), Clean up leaves no dot on another,
    pressing it again changes nothing, and it all comes back the same after a reload."""
    g = _graph([60, 7, 5, 3])
    keys = [f"l:region {i} of {n}" for i, n in enumerate((60, 7, 5, 3))]
    # the big region is about 67 map units across its radius: 7 and 5 well inside it, side by side; 3 on its rim
    storage = {"regionPos": {keys[0]: [0, 0], keys[1]: [-17, 40], keys[2]: [23, 38], keys[3]: [70, 0]}}
    page = _open(ctx, server, g, storage)
    # every paper inside its own region, as everywhere else: the step that moves a dot off a line it isn't part of
    # used to move it out of its region too, by up to 20 map units here (how far depended on how fast the computer was)
    first = _check(page, "regions dragged together")
    for cid in (1, 2, 3):
        assert _spread(first, cid) > 12, f"region {cid}'s papers are bunched together ({_spread(first, cid):.1f} map units)"
    page.click("#btn-cleanup")
    _settled(page, 75)
    tidy = _check(page, "after Clean up")
    for cid in (1, 2, 3):
        assert _spread(tidy, cid) > 12, f"Clean up bunched region {cid}'s papers together ({_spread(tidy, cid):.1f} map units)"
    assert _regions_over(page) == [], "Clean up left regions over each other"
    page.click("#btn-cleanup")
    _settled(page, 75)
    assert _moved(tidy, _check(page, "after a second Clean up"), 1e-6) == [], "a second Clean up moved dots"
    _reload(page, server)
    _settled(page, 75)
    assert _moved(tidy, _check(page, "after a reload")) == [], "the tidied map came back different after a reload"


REGIONS = """() => { const rb = window.__rb, rf = rb.fg.d3Force('regions');
  return rb.S.clusters.map((c) => { const a = rf.regionAt(c.id); return a ? [c.id, a.x, a.y, a.r] : null; }).filter(Boolean); }"""


def _regions_over(page):
    """Pairs of regions whose discs overlap."""
    r = page.evaluate(REGIONS)
    return [(a[0], b[0]) for i, a in enumerate(r) for b in r[i + 1:] if math.hypot(a[1] - b[1], a[2] - b[2]) < a[3] + b[3] - 0.01]


def test_clean_up_moves_overlapping_regions_apart_and_undo_puts_them_back(ctx, server, tmp_path):
    """Regions dragged onto each other: Clean up moves them apart (each with its own dots, every dot still inside its
    region, none on another), says so, leaves regions that only sit near each other where they are, does nothing
    the second time, keeps it after a reload, and Undo puts regions and dots back."""
    import os
    g = _graph([40, 12, 9, 6])
    keys = [f"l:region {i} of {n}" for i, n in enumerate((40, 12, 9, 6))]
    storage = {"regionPos": {keys[0]: [0, 0], keys[1]: [30, 10], keys[2]: [-20, -25], keys[3]: [400, 300]}}
    page = _open(ctx, server, g, storage)
    shots = os.environ.get("RB_SHOTS")
    before_r, before = page.evaluate(REGIONS), page.evaluate(DOTS)
    assert len(_regions_over(page)) >= 2, before_r
    if shots:
        page.screenshot(path=f"{shots}/regions-overlap-before.png")
    page.click("#btn-cleanup")
    _settled(page, 67)
    page.wait_for_timeout(900)
    assert "regions moved apart" in page.locator(".toast").last.inner_text()
    after_r = page.evaluate(REGIONS)
    assert _regions_over(page) == [], after_r
    far_b, far_a = [r for r in before_r if r[0] == 3][0], [r for r in after_r if r[0] == 3][0]
    assert math.hypot(far_b[1] - far_a[1], far_b[2] - far_a[2]) < 0.01, "a region clear of the others moved"
    tidy = _check(page, "after Clean up of overlapping regions", inside=1)
    if shots:
        page.screenshot(path=f"{shots}/regions-overlap-after.png")
    page.click("#btn-cleanup")
    _settled(page, 67)
    page.wait_for_timeout(300)
    assert _moved(tidy, _check(page, "after a second Clean up", inside=1), 1e-6) == [], "a second Clean up moved dots"
    assert [r[:3] for r in page.evaluate(REGIONS)] == [r[:3] for r in after_r]
    _reload(page, server)
    _settled(page, 67)
    assert _regions_over(page) == [], "the regions came back over each other after a reload"
    assert _moved(tidy, _check(page, "after a reload", inside=1)) == [], "the tidied map came back different after a reload"
    # Undo: on the same overlap again (the regions put back where they were dragged to)
    page.evaluate("(pos) => { localStorage.setItem('rb.regionPos', JSON.stringify(pos)); localStorage.removeItem('rb.__seeded'); }",
                  {"__none": [0, 0]})
    page.close()
    page = _open(ctx, server, g, storage)
    before_r, before = page.evaluate(REGIONS), {p["id"]: p for p in page.evaluate(DOTS)["dots"]}
    assert len(_regions_over(page)) >= 2, before_r
    page.click("#btn-cleanup")
    _settled(page, 67)
    page.wait_for_timeout(900)
    assert _regions_over(page) == []
    page.locator(".toast").last.get_by_text("Undo").click()
    _settled(page, 67)
    page.wait_for_timeout(900)
    back_r, back = page.evaluate(REGIONS), {p["id"]: p for p in page.evaluate(DOTS)["dots"]}
    assert all(math.hypot(a[1] - b[1], a[2] - b[2]) < 0.2 for a, b in zip(before_r, back_r)), (before_r, back_r)
    assert _moved(before, back, 0.3) == [], "Undo did not put the dots back"
    assert not page.errors, page.errors


def test_a_pile_kept_by_an_earlier_version_is_taken_apart_and_sound_pins_stay(ctx, server):
    """What the user's computer held: every paper of two regions kept on a short row far outside its region, some of
    them as pins (Clean up wrote the pile over the places the user had given those dots), and a pin of a paper that
    has since moved to another region. On load the pile is spread in its region and those pins are let go; a dot
    placed by hand elsewhere stays exactly where it was put, and stays a pin."""
    g = _graph([40, 5, 3, 6])
    ids = {cid: [n["id"] for n in g["nodes"] if n["cluster"] == cid] for cid in range(4)}
    keys = [f"l:region {i} of {n}" for i, n in enumerate((40, 5, 3, 6))]
    regions = {"keys": "|".join(sorted(keys)), "at": [[keys[0], [0, 0]], [keys[1], [-20, 110]], [keys[2], [60, 110]], [keys[3], [150, 0]]]}
    dots = {}
    for k, nid in enumerate(ids[0]):  # the big region as a sound layout left it
        ang, rr = k * 2.39996, 7.6 * math.sqrt(k + 0.5)
        dots[nid] = [keys[0], round(math.cos(ang) * rr, 3), round(math.sin(ang) * rr, 3)]
    pile1 = [[-18, 72], [-12, 73.5], [-18, 73.5], [-13.5, 73.5], [-16.5, 73.5]]
    pile2 = [[19.5, 73.5], [24, 72], [21, 72]]
    for nid, p in zip(ids[1], pile1):
        dots[nid] = [keys[1], *p]
    for nid, p in zip(ids[2], pile2):
        dots[nid] = [keys[2], *p]
    sound = {ids[3][0]: [-9, 6], ids[3][1]: [9, 3], ids[3][2]: [-1.5, -12], ids[3][3]: [0, 14], ids[3][4]: [12, -9]}
    for nid, p in sound.items():
        dots[nid] = [keys[3], *p]
    # ids[3][5] was in region 1's pile when it was kept and pinned, and is in region 3 now
    dots[ids[3][5]] = [keys[1], -15, 72]
    good = ids[3][0]
    pins = {ids[1][2]: pile1[2], ids[1][3]: pile1[3], ids[1][4]: pile1[4], ids[2][0]: pile2[0], ids[2][2]: pile2[2],
            ids[3][5]: [-15, 72], good: sound[good]}
    storage = {"layout": {"lib": _vault(server), "dots": dots, "regions": regions}, "pinsRel": pins}
    page = _open(ctx, server, g, storage)
    now = _check(page, "a kept pile")
    for cid in (1, 2):
        assert _spread(now, cid) > 12, f"region {cid}'s papers are still in a pile ({_spread(now, cid):.1f} map units)"
    kept = page.evaluate("JSON.parse(localStorage.getItem('rb.pinsRel'))")
    assert kept == {good: sound[good]}, f"the pins kept: {kept}"
    assert [p["id"] for p in now.values() if p["pin"]] == [good]
    at = now[good]
    assert math.hypot(at["x"] - (at["region"][0] + sound[good][0]), at["y"] - (at["region"][1] + sound[good][1])) < 0.01, "the pinned dot moved"
    # dots whose kept spot was sound are exactly where they were
    for nid, p in list(sound.items())[1:]:
        q = now[nid]
        assert math.hypot(q["x"] - (q["region"][0] + p[0]), q["y"] - (q["region"][1] + p[1])) < 0.01, f"{nid} moved though its spot was fine"
    _reload(page, server)
    _settled(page, 54)
    assert _moved(now, _check(page, "a kept pile, reloaded")) == [], "the repaired map came back different after a reload"


def test_a_new_layout_works_out_each_dots_size_a_few_times_not_once_a_pair(ctx, server):
    """Each save lays the map out again, and that worked out both sizes anew for every pair of dots in every round:
    with 5,000 papers the page stood still for twenty seconds, and the save waited for it."""
    page = _open(ctx, server, _graph([200, 100, 100], loose=20))
    asked = page.evaluate("""() => { const real = Math.log2; let n = 0; Math.log2 = (x) => { n++; return real(x); };
      try { window.__rb.relayout(); } finally { Math.log2 = real; } return n; }""")
    assert asked < 20_000_000, asked   # 420 dots: about 7 million in all the rounds; asked for every pair it was 45 to 53 million
    assert not page.errors
    page.close()
