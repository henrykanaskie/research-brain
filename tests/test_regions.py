"""Regions on the map: how papers group (app/server.py _clusters) and what the regions are called (app/regions.py).

Grouping: a paper you put in a topic groups with it, similar or not, and papers matching an open question
group with it. With a neural embedding model, a library in one field must still split into its sub-areas:
neural cosine similarities in a single-field library are nearly all high, so the plain threshold chained every
paper into one region (while TF-IDF, which discounts shared words, found three). The region code compares
papers by what sets them apart: embeddings minus the library's average.

Names: yours, else the AI's, else the matching topic's, else automatic.
"""
from __future__ import annotations

from types import SimpleNamespace

import numpy as np

from research_brain import regions, topics
from rb_app import load_server
from test_questions import Recorder, server  # noqa: F401


# ---------------------------------------------------------------- grouping
def test_a_paper_added_to_a_topic_joins_its_region(server):
    """A paper with no similar neighbours still groups with its topic on the map."""
    srv, c = server
    ids = [c.post("/api/notes", json={"type": "paper", "title": f"Collisional radiative model for krypton plasma {i}",
                                      "abstract": "collisional radiative model krypton plasma emission line ratios"}).json()["id"] for i in range(4)]
    odd = c.post("/api/notes", json={"type": "paper", "title": "Gardening with tomatoes",
                                     "abstract": "soil compost watering"}).json()["id"]
    g = c.get("/api/graph").json()
    cl = {n["id"]: n["cluster"] for n in g["nodes"]}
    assert cl[ids[0]] >= 0 and cl[odd] != cl[ids[0]]
    c.post("/api/topics", json={"name": "CRMs", "members": ids + [odd]})
    g = c.get("/api/graph").json()
    cl = {n["id"]: n["cluster"] for n in g["nodes"]}
    assert cl[odd] == cl[ids[0]] >= 0


def test_a_save_compares_the_note_it_saved_and_the_map_compares_them_all(server, monkeypatch):
    """Every save compared every note with every other one, seconds in a library of thousands, to answer with the notes
    most like the one that was saved. That note is compared with the library, and shows what it would have shown."""
    srv, c = server
    about = ["krypton line ratios in a plume", "hall thruster breathing mode", "soil and compost for tomatoes"]
    ids = [c.post("/api/notes", json={"type": "paper", "title": f"Study {i} of {about[i % 3]}",
                                      "abstract": f"{about[i % 3]} measured w{i} w{i + 1} w{i * 7 % 13}"}).json()["id"] for i in range(20)]
    c.post("/api/notes", json={"type": "fragment", "parent": ids[0], "quote": f"{about[0]} measured"})  # its own family
    whole = []
    blocks = srv.dot_blocks
    monkeypatch.setattr(srv, "dot_blocks", lambda a, b: whole.append(len(a)) or blocks(a, b))
    saved = c.put(f"/api/notes/{ids[0]}", json={"body": "krypton again"}).json()
    opened = {i: c.get(f"/api/notes/{i}").json()["similar"] for i in ids}
    assert whole == [] and saved["similar"] == opened[ids[0]]
    c.get("/api/graph")
    c.get("/api/graph")
    assert whole == [21]
    for i in ids:  # (what the map worked out is what a note shows from then on)
        now = c.get(f"/api/notes/{i}").json()["similar"]
        assert opened[i] and {x["id"]: x["score"] for x in opened[i]} == {x["id"]: x["score"] for x in now}


def test_moving_a_paper_to_another_region_moves_it_and_a_main_region_decides_between_two(server):
    """"Put in region" used to add a paper to the other region and leave it in its own, where the bigger region kept
    it: it never moved. Moving takes it out of the region it's in; a paper you keep in two regions is drawn in the
    one you make its main region; taking it out of every region gives it back to similarity."""
    srv, c = server
    def mk(title, abstract):
        return c.post("/api/notes", json={"type": "paper", "title": title, "abstract": abstract}).json()["id"]
    krs = [mk(f"Collisional radiative model for krypton plasma {i}", "collisional radiative model krypton plasma emission")
           for i in range(5)]
    hal = [mk(f"Hall thruster breathing mode oscillation {i}", "hall thruster breathing mode discharge oscillation")
           for i in range(3)]
    c.post("/api/topics", json={"name": "Krypton models", "members": krs})
    c.post("/api/topics", json={"name": "Hall thrusters", "members": hal})
    slug = {t["name"]: t["slug"] for t in c.get("/api/topics").json()}
    kr, ha = slug["Krypton models"], slug["Hall thrusters"]
    p = krs[0]

    def where():
        cl = {n["id"]: n["cluster"] for n in c.get("/api/graph").json()["nodes"]}
        return "kr" if cl[p] == cl[krs[1]] else "ha" if cl[p] == cl[hal[0]] else cl[p]
    assert where() == "kr"
    # the old "Put in region": added, not moved, so the bigger region keeps it
    c.post(f"/api/topics/{ha}/notes", json={"ids": [p]})
    assert where() == "kr"
    # main region: drawn in the region you choose, in both still
    r = c.put(f"/api/notes/{p}/main-region", json={"slug": ha}).json()
    assert r["main_region"] == ha and where() == "ha"
    r = c.put(f"/api/notes/{p}/main-region", json={"slug": None}).json()
    assert r["main_region"] is None and where() == "kr"
    assert c.put(f"/api/notes/{p}/main-region", json={"slug": "no-such-region"}).status_code == 400
    # move: out of Krypton models, into Hall thrusters (only there now, so no main region needed)
    c.delete(f"/api/topics/{ha}/notes/{p}")
    r = c.post(f"/api/notes/{p}/region", json={"to": ha, "out_of": [kr]}).json()
    assert [t["slug"] for t in r["topics"]] == [ha] and r["main_region"] is None
    assert where() == "ha"
    # move while it stays in another region too: the one it moved to becomes its main one
    c.post(f"/api/topics/{kr}/notes", json={"ids": [p]})
    r = c.post(f"/api/notes/{p}/region", json={"to": ha, "out_of": []}).json()
    assert r["main_region"] == ha and where() == "ha"
    # out of every region: the main region goes too
    r = c.post(f"/api/notes/{p}/region", json={"to": "", "out_of": [kr, ha]}).json()
    assert r["topics"] == [] and r["main_region"] is None


def test_a_paper_is_never_drawn_alone_and_a_subsection_stays_in_its_region(server):
    """A small region whose other papers are all in a bigger one too is still a region of its own on the map, and a
    paper dropped into it is drawn there with another of its papers, never alone; and a paper in a subsection is
    drawn in that subsection's region even when its regions would put it elsewhere."""
    srv, c = server
    def mk(title, abstract):
        return c.post("/api/notes", json={"type": "paper", "title": title, "abstract": abstract}).json()["id"]
    big = [mk(f"Electron impact excitation of argon {i}", "electron impact excitation cross section argon") for i in range(6)]
    loner = mk("Tomato gardening in clay soil", "soil compost watering tomato garden")
    other = [mk(f"Hall thruster breathing mode {i}", "hall thruster breathing mode discharge oscillation") for i in range(4)]
    c.post("/api/topics", json={"name": "Cross sections", "members": big})
    c.post("/api/topics", json={"name": "Hall thrusters", "members": other})
    c.post("/api/topics", json={"name": "Excitation", "members": big[:3]})
    ex = {t["name"]: t["slug"] for t in c.get("/api/topics").json()}["Excitation"]
    c.post(f"/api/notes/{loner}/region", json={"to": ex, "out_of": []})  # dropped into the small one
    g = c.get("/api/graph").json()
    cl = {n["id"]: n["cluster"] for n in g["nodes"]}
    # the small region is a region of its own on the map (every region you made is), named Excitation, and the paper
    # is drawn in it with another of its papers, never alone
    names = {x["id"]: x["label"] for x in g["clusters"]}
    assert cl[loner] >= 0 and names[cl[loner]] == "Excitation", (cl, names)
    assert sum(1 for i in big[:3] if cl[i] == cl[loner]) >= 1
    s = c.post("/api/subsections", json={"name": "Odd ones", "ids": [other[0], other[1], big[5]]}).json()
    g = c.get("/api/graph").json()
    nodes = {n["id"]: n for n in g["nodes"]}
    named = next(x for x in g["subsections"] if x["id"] == s["id"])
    assert nodes[big[5]]["cluster"] == nodes[other[0]]["cluster"] and nodes[big[5]]["sub"] == named["sub"]


def test_papers_matching_an_open_question_group_with_it(server):
    """Papers on an open question's subject share its region even when they barely match each other."""
    srv, c = server
    q = c.post("/api/notes", json={"type": "question", "title": "How accurate are atomic cross sections for krypton ionization?"}).json()["id"]
    # three papers on the question's subject, worded differently enough that they barely match each other
    ps = [c.post("/api/notes", json={"type": "paper", "title": t, "abstract": a}).json()["id"] for t, a in [
        ("Krypton ionization cross sections measured", "electron beam apparatus absolute measurement krypton ionization"),
        ("Atomic cross sections benchmark", "accurate atomic cross sections compared across databases"),
        ("Uncertainty in krypton atomic data", "accurate krypton atomic data uncertainty propagation")]]
    other = [c.post("/api/notes", json={"type": "paper", "title": f"Tomato gardening {i}", "abstract": "soil compost watering tomato garden"}).json()["id"] for i in range(3)]
    g = c.get("/api/graph").json()
    cl = {n["id"]: n["cluster"] for n in g["nodes"]}
    assert cl[q] >= 0 and all(cl[p] == cl[q] for p in ps), cl
    assert all(cl[o] != cl[q] for o in other)


def _one_field_library(n_per_group=5, groups=3, seed=0):
    """Unit vectors sharing a strong common direction (the field) plus a weaker group direction and noise:
    every pair has a plain cosine well above 0.42, but each group is distinct once the field is removed."""
    rng = np.random.default_rng(seed)
    dim = 64
    field = rng.normal(size=dim)
    field /= np.linalg.norm(field)
    centres = [rng.normal(size=dim) for _ in range(groups)]
    ids, rows, truth = [], [], {}
    for g, c in enumerate(centres):
        c = c / np.linalg.norm(c)
        for k in range(n_per_group):
            v = 3.0 * field + 1.0 * c + 0.06 * rng.normal(size=dim)
            rows.append(v / np.linalg.norm(v))
            nid = f"p{g}-{k}"
            ids.append(nid)
            truth[nid] = g
    m = np.vstack(rows)
    by_id = {i: {"id": i, "type": "paper", "title": i} for i in ids}
    return ids, m, by_id, truth


def _neighbours(m, ids):
    sims = m @ m.T
    np.fill_diagonal(sims, -1.0)
    return {ids[r]: [(ids[c], float(sims[r, c])) for c in np.argsort(-sims[r])[:8]] for r in range(len(ids))}


def test_a_one_field_library_splits_into_its_sub_areas_with_a_neural_model(tmp_path, monkeypatch):
    """Plain cosines in a one-field library are all high; centred neighbours keep each paper's strong neighbours
    inside its own group, and the regions come out as the three groups. TF-IDF and small libraries keep the
    plain neighbours."""
    server = load_server(monkeypatch, tmp_path)
    ids, m, by_id, truth = _one_field_library()
    sims = m @ m.T
    off = sims[~np.eye(len(ids), dtype=bool)]
    assert off.min() > 0.42  # the old neural threshold keeps every pair: one region
    idx = {"ids": ids, "m": m, "by_id": by_id, "neighbours": _neighbours(m, ids)}
    # TF-IDF and small libraries keep plain neighbours
    monkeypatch.setattr(server.embedder, "kind", "tfidf")
    assert server._centred_neighbours(idx, sorted(ids)) is None
    monkeypatch.setattr(server.embedder, "kind", "sentence-transformers:test")
    assert server._centred_neighbours(idx, sorted(ids)[:5]) is None
    # centred neighbours separate the groups
    out = server._centred_neighbours(idx, sorted(ids))
    assert out is not None
    neigh, mc = out
    assert mc.shape == m.shape
    for i, ns in neigh.items():
        strong = [j for j, s in ns if s >= 0.15]
        assert strong, i
        assert all(truth[j] == truth[i] for j in strong), (i, strong)
    # and the regions split the library into its three groups
    monkeypatch.setattr(server, "_question_ties", lambda idx, thr: {})
    monkeypatch.setattr(server, "_cluster_names", lambda groups: [f"region {k}" for k in range(len(groups))])
    cluster_of, clusters = server._clusters(idx, [])
    assert len(clusters) == 3
    for g in range(3):
        assert len({cluster_of[i] for i in ids if truth[i] == g}) == 1, g


# ---------------------------------------------------------------- names
def _store(root):
    root.mkdir(parents=True, exist_ok=True)
    s = SimpleNamespace(root=root, docs=root / "docs")
    s.all = lambda: [{"id": i, "type": "paper"} for i in "abcdefgh"]
    s.get = lambda i: {"id": i, "type": "paper"}
    return s


def test_region_names_topic_custom_reset_ai_and_following_the_region(tmp_path):
    """A region takes its topic's name, else the automatic one; renaming a region renames its topic
    (one thing, one name); where an older version left them different, the region's name wins; AI names show until you
    rename, and your name follows a region as it grows and shrinks but not one that only brushes it."""
    s = _store(tmp_path / "topic")
    t = topics.create_topic(s, "Plasma waves", members=["a", "b", "c"])
    clusters = [{"id": 0, "label": "alfven, wave", "size": 3}, {"id": 1, "label": "lasers", "size": 2}]
    mem = {0: ["a", "b", "c"], 1: ["e", "f"]}
    out = regions.apply(s, clusters, mem)
    assert out[0]["label"] == "Plasma waves" and out[0]["name_source"] == "topic"
    assert out[0]["topic"]["slug"] == t["slug"]
    assert out[1]["label"] == "lasers" and out[1]["name_source"] == "auto" and out[1]["topic"] is None

    # left different by an older version: the region's name wins, and its topic takes it
    regions._save(s, [{"members": ["a", "b", "c"], "name": "Waves", "at": 1}])
    out = regions.apply(s, clusters, mem)
    assert out[0]["label"] == "Waves" and out[0]["topic"]["name"] == "Waves"
    assert topics.get_topic(s, t["slug"])["name"] == "Waves" and not regions._load(s)
    # not when another topic has that name, or the topic is only partly the same papers: nothing is overwritten
    other = topics.create_topic(s, "Beams", members=["h"])
    regions._save(s, [{"members": ["a", "b", "c"], "name": "Beams", "at": 1}])
    for _ in range(2):
        out = regions.apply(s, clusters, mem)
        assert out[0]["label"] == "Beams" and topics.get_topic(s, t["slug"])["name"] == "Waves"
    topics.update_topic(s, other["slug"], name="Ion beams")
    regions._save(s, [])

    # a slightly different membership is still the same region
    out = regions.apply(s, clusters, {0: ["a", "b", "c", "d"], 1: ["e", "f"]})
    assert out[0]["label"] == "Waves"

    # renaming either one renames both
    regions.rename(s, ["a", "b", "c"], "Alfvén waves", t["slug"])
    assert topics.get_topic(s, t["slug"])["name"] == "Alfvén waves"
    assert regions.apply(s, clusters, mem)[0]["label"] == "Alfvén waves"
    topics.update_topic(s, t["slug"], name="Kinetic waves")
    assert regions.apply(s, clusters, mem)[0]["label"] == "Kinetic waves"

    # a region without a topic just keeps its name, until you reset it
    regions.rename(s, ["e", "f"], "Laser physics", None)
    assert regions.apply(s, clusters, mem)[1]["label"] == "Laser physics"
    regions.reset(s, ["e", "f"])
    assert regions.apply(s, clusters, mem)[1]["label"] == "lasers"

    # a fresh library: AI names, then yours, which follows the region and beats AI and topics
    s = _store(tmp_path / "follow")
    clusters = [{"id": 0, "label": "cross, section", "size": 4}, {"id": 1, "label": "crm", "size": 3}]
    regions.save_ai_names(s, [(["a", "b", "c", "d"], "Atomic Cross Sections"), (["e", "f", "g"], "Collisional-Radiative Models")])
    out = regions.apply(s, clusters, {0: ["a", "b", "c", "d"], 1: ["e", "f", "g"]})
    assert [o["label"] for o in out] == ["Atomic Cross Sections", "Collisional-Radiative Models"]
    assert out[0]["name_source"] == "ai"
    regions.rename(s, ["e", "f", "g"], "My CRM work", None)
    # the region grows and loses a paper, step by step: the name stays with it
    for mem in (["e", "f", "g", "h"], ["f", "g", "h"], ["f", "g", "h", "a", "b"]):
        out = regions.apply(s, [clusters[1]], {1: mem})
        assert out[0]["label"] == "My CRM work" and out[0]["name_source"] == "custom", mem
    # a region that only brushes against it doesn't take it
    out = regions.apply(s, [{"id": 5, "label": "x", "size": 6}], {5: ["h", "c", "d", "x1", "x2", "x3"]})
    assert out[0]["name_source"] != "custom"


def test_ai_names_regions_from_titles_without_private_ones(tmp_path, monkeypatch):
    """The region namer sends only shareable titles to the AI, logged as region names; your name still wins."""
    srv = load_server(monkeypatch, tmp_path, fake_claude=False, RB_DATA_DIR=tmp_path / "data")
    by_id = {}
    for i, t in enumerate(["Krypton cross sections", "Xenon cross sections", "Secret unpublished idea"]):
        n = srv.store.create({"type": "paper", "title": t})
        by_id[n["id"]] = n
    ids = list(by_id)
    srv.store.update(ids[2], {"private": True})
    sent = {}

    def fake_ask(instruction, context, system="", backend=None, purpose="", sources=None):
        sent.update(context=context, purpose=purpose, sources=list(sources or []))
        return 'Sure: {"1": "Atomic Cross Sections"}'
    monkeypatch.setattr(srv.agents, "ask_parts", fake_ask)
    monkeypatch.setattr(srv, "_ai_agent", lambda: Recorder())
    priv = srv.privacy.private_ids()
    srv._region_namer._run([(frozenset(ids), [i for i in ids if i not in priv])], by_id)
    assert "Krypton cross sections" in sent["context"] and "Secret" not in sent["context"] and ids[2] not in sent["sources"]
    assert sent["purpose"] == "region names"
    out = srv.regions_mod.apply(srv.store, [{"id": 0, "label": "cross sections", "size": 3}], {0: ids})
    assert out[0]["label"] == "Atomic Cross Sections" and out[0]["name_source"] == "ai"
    srv.regions_mod.rename(srv.store, ids, "Mine", None)
    out = srv.regions_mod.apply(srv.store, [{"id": 0, "label": "cross sections", "size": 3}], {0: ids})
    assert out[0]["label"] == "Mine"


# ---------------------------------------------------------------- region changes the chat proposes (app/region_edit.py)
def test_region_changes_from_the_chat_preview_apply_and_undo(server):
    """The chat proposes changes as JSON; nothing changes until Apply. Apply moves, adds, takes out, renames, makes a
    new region for a new name and sets main regions; Undo puts every region and main region back."""
    from research_brain import region_edit
    srv, c = server
    mk = lambda t: c.post("/api/notes", json={"type": "paper", "title": t, "abstract": t}).json()["id"]
    a, b, d = mk("Krypton cross sections"), mk("Xenon cross sections"), mk("Hall thruster erosion")
    c.post("/api/topics", json={"name": "Cross sections", "members": [a, b]})
    c.post("/api/topics", json={"name": "Thrusters", "members": [d]})
    before = {t["name"]: t["count"] for t in c.get("/api/topics").json()}
    changes = [
        {"op": "move", "ids": [a], "to": "Thrusters", "from": "Cross sections"},
        {"op": "add", "ids": [b], "to": "Noble gases"},              # a new region
        {"op": "main", "ids": [b], "region": "Noble gases"},
        {"op": "rename", "region": "Thrusters", "to": "Hall thrusters"},
        {"op": "remove", "ids": ["no-such-paper"], "from": "Cross sections"},  # can't: shown, skipped
        {"op": "explode", "ids": [a]},
    ]
    prev = c.post("/api/regions/changes/preview", json={"changes": changes}).json()["changes"]
    assert [bool(r["problem"]) for r in prev] == [False, False, True, False, True, True]  # main: Noble gases isn't there yet
    assert prev[0]["papers"][0]["title"] == "Krypton cross sections" and prev[1]["new"] is True
    assert {t["name"]: t["count"] for t in c.get("/api/topics").json()} == before  # a preview changes nothing
    r = c.post("/api/regions/changes/apply", json={"changes": changes[:2] + changes[3:]}).json()
    topics = {t["name"]: t["slug"] for t in c.get("/api/topics").json()}
    assert set(topics) == {"Cross sections", "Hall thrusters", "Noble gases"}
    regions = lambda i: sorted(t["name"] for t in c.get(f"/api/notes/{i}/regions").json()["topics"])
    assert regions(a) == ["Hall thrusters"] and regions(b) == ["Cross sections", "Noble gases"]
    assert len(r["skipped"]) == 2
    # main region, now that b is in Noble gases: then undo all of it
    r2 = c.post("/api/regions/changes/apply", json={"changes": [{"op": "main", "ids": [b], "region": "Noble gases"}]}).json()
    assert c.get(f"/api/notes/{b}/regions").json()["main_region"] == topics["Noble gases"]
    c.post("/api/regions/changes/undo", json={"token": r2["token"]})
    assert c.get(f"/api/notes/{b}/regions").json()["main_region"] is None
    c.post("/api/regions/changes/undo", json={"token": r["token"]})
    assert {t["name"]: t["count"] for t in c.get("/api/topics").json()} == before
    assert regions(a) == ["Cross sections"]
    assert c.post("/api/regions/changes/undo", json={"token": "../../etc"}).status_code == 400
    assert c.post("/api/regions/changes/apply", json={"changes": [{"op": "explode"}]}).status_code == 400

    # the chat sees the regions (and may propose) only when asked about them
    assert region_edit.wants_regions("move the krypton papers into Cross sections")
    assert region_edit.wants_regions("Rename Downloads to Probe diagnostics")
    assert not region_edit.wants_regions("What is the Bohm criterion?")
    by_id = {n["id"]: n for n in srv.store.all()}
    ctx = region_edit.context(srv.store, by_id, "move krypton")
    assert "## Cross sections" in ctx and f"[[{a}]] Krypton cross sections" in ctx
    hidden = {k: v for k, v in by_id.items() if k != a}  # a private paper: not listed
    assert f"[[{a}]]" not in region_edit.context(srv.store, hidden, "move krypton")


# ---------------------------------------------------------------- subsections (app/subsections.py)
def _krypton_and_hall(c):
    mk = lambda t, a: c.post("/api/notes", json={"type": "paper", "title": t, "abstract": a}).json()["id"]
    kr = [mk(f"Collisional radiative model for krypton plasma {i}", "collisional radiative model krypton plasma emission")
          for i in range(8)]
    ha = [mk(f"Hall thruster breathing mode oscillation {i}", "hall thruster breathing mode discharge oscillation")
          for i in range(4)]
    c.post("/api/topics", json={"name": "Krypton models", "members": kr})
    c.post("/api/topics", json={"name": "Hall thrusters", "members": ha})
    return kr, ha


def test_subsections_group_papers_inside_their_region_and_live_only_in_the_app(server):
    """A subsection is a name and a set of papers in <library>/state, never a file in your documents. On the map it
    belongs to the region holding most of its papers, and its papers are one sub-group there: a paper of it from another
    region is drawn in it too (you put it there). Renaming and deleting show on the map at once."""
    srv, c = server
    kr, ha = _krypton_and_hall(c)
    docs = {p.relative_to(srv.store.root) for p in __import__("pathlib").Path(srv.store.root).rglob("*") if p.is_file()}
    s = c.post("/api/subsections", json={"name": "Line ratios", "ids": kr[:3] + [ha[0], "no-such-paper"]}).json()
    assert s["members"] == kr[:3] + [ha[0]]
    assert c.post("/api/subsections", json={"name": "  ", "ids": kr}).status_code == 400
    after = {p.relative_to(srv.store.root) for p in __import__("pathlib").Path(srv.store.root).rglob("*") if p.is_file()}
    assert {p.as_posix() for p in after - docs} <= {"state/subsections.json", "state/subsections.json.tmp"}
    g = c.get("/api/graph").json()
    node = {n["id"]: n for n in g["nodes"]}
    (info,) = g["subsections"]
    assert info["name"] == "Line ratios" and info["id"] == s["id"] and info["size"] == 4
    assert info["region"] == node[kr[0]]["cluster"] >= 0
    assert {node[i]["sub"] for i in kr[:3] + [ha[0]]} == {info["sub"]}
    assert all(node[i]["sub"] != info["sub"] for i in kr[3:])
    # a paper in two subsections of one region is drawn in the smaller
    small = c.post("/api/subsections", json={"name": "Metastables", "ids": kr[:2]}).json()
    g = c.get("/api/graph").json()
    node = {n["id"]: n for n in g["nodes"]}
    sub = {x["id"]: x["sub"] for x in g["subsections"]}
    assert node[kr[0]]["sub"] == node[kr[1]]["sub"] == sub[small["id"]] and node[kr[2]]["sub"] == sub[s["id"]]
    c.patch(f"/api/subsections/{s['id']}", json={"name": "Line-ratio diagnostics"})
    assert {x["name"] for x in c.get("/api/graph").json()["subsections"]} == {"Line-ratio diagnostics", "Metastables"}
    c.post(f"/api/subsections/{small['id']}/remove", json={"ids": kr[:2]})
    c.post(f"/api/subsections/{s['id']}/notes", json={"ids": [kr[5]]})
    assert [x["name"] for x in c.get("/api/graph").json()["subsections"]] == ["Line-ratio diagnostics"]
    assert c.delete(f"/api/subsections/{small['id']}").json()["ok"]
    assert c.delete(f"/api/subsections/{small['id']}").status_code == 404
    assert [x["size"] for x in c.get("/api/graph").json()["subsections"]] == [5]


def test_the_chat_structures_a_region_into_subsections_and_undo_puts_them_back(server):
    from research_brain import region_edit
    srv, c = server
    kr, ha = _krypton_and_hall(c)
    old = c.post("/api/subsections", json={"name": "Old split", "ids": kr[:4]}).json()
    by_id = {n["id"]: n for n in srv.store.all()}
    ctx = region_edit.context(srv.store, by_id, "organize Krypton models into subsections")
    assert "## Krypton models (8, kept)" in ctx and "### subsection: Old split (4)" in ctx and "### (in no subsection)" in ctx
    assert region_edit.wants_regions("Organize the region “Krypton models” into subsections.")
    assert region_edit.wants_regions("split this into subsections")
    changes = [
        {"op": "subsections", "region": "Krypton models",
         "subsections": [{"name": "Models", "ids": kr[:5]}, {"name": "Measurements", "ids": kr[5:] + ["nope"]},
                         {"name": "", "ids": kr[:1]}]},
        {"op": "subadd", "ids": [kr[0]], "to": "Benchmarks", "region": "Krypton models"},
        {"op": "subadd", "ids": [kr[1]], "to": "Benchmarks"},       # the one the change before makes
        {"op": "subrename", "subsection": "Measurements", "to": "Spectroscopy"},   # can't: not made yet
        {"op": "subsections", "region": "No such region", "subsections": []},
    ]
    prev = c.post("/api/regions/changes/preview", json={"changes": changes}).json()["changes"]
    assert [bool(r["problem"]) for r in prev] == [False, False, False, True, True]
    assert prev[0]["replaces"] == ["Old split"] and [x["name"] for x in prev[0]["subsections"]] == ["Models", "Measurements"]
    assert prev[0]["skipped"] == ["nope"] and prev[1]["new"] is True
    r = c.post("/api/regions/changes/apply", json={"changes": changes}).json()
    subs = {x["name"]: x for x in c.get("/api/subsections").json()}
    assert set(subs) == {"Models", "Measurements", "Benchmarks"}
    assert subs["Measurements"]["members"] == kr[5:] and subs["Benchmarks"]["members"] == [kr[0], kr[1]]
    r2 = c.post("/api/regions/changes/apply", json={"changes": [
        {"op": "subrename", "subsection": "Measurements", "to": "Spectroscopy", "region": "Krypton models"},
        {"op": "subremove", "ids": [kr[0]], "from": "Benchmarks"},
        {"op": "subdelete", "subsection": "Models"}]}).json()
    subs = {x["name"]: x for x in c.get("/api/subsections").json()}
    assert set(subs) == {"Spectroscopy", "Benchmarks"} and subs["Benchmarks"]["members"] == [kr[1]]
    c.post("/api/regions/changes/undo", json={"token": r2["token"]})
    assert {x["name"] for x in c.get("/api/subsections").json()} == {"Models", "Measurements", "Benchmarks"}
    c.post("/api/regions/changes/undo", json={"token": r["token"]})
    assert [(x["id"], x["members"]) for x in c.get("/api/subsections").json()] == [(old["id"], kr[:4])]
    # regions found by the map (not kept) can have subsections too
    c.delete(f"/api/topics/{next(t['slug'] for t in c.get('/api/topics').json() if t['name'] == 'Hall thrusters')}")
    g = c.get("/api/graph").json()
    hall = next(x for x in g["clusters"] if not x.get("topic") and any(n["cluster"] == x["id"] for n in g["nodes"] if n["id"] in ha))
    p = c.post("/api/regions/changes/preview", json={"changes": [
        {"op": "subsections", "region": hall["label"], "subsections": [{"name": "Breathing", "ids": ha[:2]}]}]}).json()
    assert not p["changes"][0]["problem"]


def test_a_region_put_in_another_becomes_its_subsection_and_comes_back_out_as_a_region(server):
    """A whole region into another: its papers join that region in a subsection under its name, and the region
    itself goes. The subsection taken out again is a region of its own, and its papers leave the one it was in.
    Each is one change, undone in one step. A region the map found (not kept) can be either end."""
    srv, c = server
    kr, ha = _krypton_and_hall(c)
    names = lambda: {t["name"]: t for t in c.get("/api/topics").json()}
    members = lambda name: c.get(f"/api/topics/{names()[name]['slug']}").json()["members"]
    inner = c.post("/api/subsections", json={"name": "Breathing mode", "ids": ha[:2]}).json()
    bad = c.post("/api/regions/changes/preview", json={"changes": [
        {"op": "nest", "region": "Hall thrusters", "to": "Hall thrusters"},
        {"op": "nest", "region": "No such", "to": "Krypton models"},
        {"op": "nest", "region": "Hall thrusters", "to": "No such"},
        {"op": "unnest", "subsection": "No such"}]}).json()["changes"]
    assert all(r["problem"] for r in bad)
    r = c.post("/api/regions/changes/apply", json={"changes": [
        {"op": "nest", "region": "Hall thrusters", "to": "Krypton models"}]}).json()
    assert r["done"][0]["ids"] == ha and not r["skipped"]
    assert set(names()) == {"Krypton models"} and members("Krypton models") == kr + ha
    subs = {x["name"]: x for x in c.get("/api/subsections").json()}
    assert subs["Hall thrusters"]["members"] == ha and subs["Breathing mode"]["id"] == inner["id"]
    g = c.get("/api/graph").json()
    node = {n["id"]: n for n in g["nodes"]}
    assert len({node[i]["cluster"] for i in kr + ha}) == 1 and node[kr[0]]["cluster"] >= 0
    assert {x["name"]: x["region"] for x in g["subsections"]} == {
        "Hall thrusters": node[kr[0]]["cluster"], "Breathing mode": node[kr[0]]["cluster"]}
    # undone in one step: the region is back with its papers, the subsection made for it is gone
    c.post("/api/regions/changes/undo", json={"token": r["token"]})
    assert set(names()) == {"Krypton models", "Hall thrusters"} and members("Krypton models") == kr
    assert members("Hall thrusters") == ha and [x["name"] for x in c.get("/api/subsections").json()] == ["Breathing mode"]
    # in again, then out: a region of its own once more
    c.post("/api/regions/changes/apply", json={"changes": [{"op": "nest", "region": "Hall thrusters", "to": "Krypton models"}]})
    p = c.post("/api/regions/changes/preview", json={"changes": [
        {"op": "unnest", "subsection": "Hall thrusters", "region": "Krypton models"}]}).json()["changes"][0]
    assert not p["problem"] and p["ids"] == ha and p["new"] is True and p["region"] == "Krypton models"
    r = c.post("/api/regions/changes/apply", json={"changes": [
        {"op": "unnest", "subsection": "Hall thrusters", "region": "Krypton models"}]}).json()
    assert members("Hall thrusters") == ha and members("Krypton models") == kr
    assert [x["name"] for x in c.get("/api/subsections").json()] == ["Breathing mode"]
    node = {n["id"]: n for n in c.get("/api/graph").json()["nodes"]}
    assert {node[i]["cluster"] for i in ha}.isdisjoint({node[i]["cluster"] for i in kr})
    # a subsection can't come out under the name of a region there already is
    c.post("/api/subsections", json={"name": "Krypton models", "ids": kr[:2]})
    p = c.post("/api/regions/changes/preview", json={"changes": [{"op": "unnest", "subsection": "Krypton models"}]}).json()
    assert "already a region" in p["changes"][0]["problem"]
    # a region the map found, not kept, into a kept one and the other way
    c.delete(f"/api/topics/{names()['Hall thrusters']['slug']}")
    g = c.get("/api/graph").json()
    found = next(x for x in g["clusters"] if not x.get("topic") and any(n["cluster"] == x["id"] for n in g["nodes"] if n["id"] in ha))
    drawn = [n["id"] for n in g["nodes"] if n["cluster"] == found["id"] and n["type"] != "fragment"]
    r = c.post("/api/regions/changes/apply", json={"changes": [
        {"op": "nest", "region": "Krypton models", "to": found["label"]}]}).json()
    assert set(names()) == {found["label"]} and set(members(found["label"])) == set(drawn) | set(kr)
    assert next(x for x in c.get("/api/subsections").json() if x["name"] == "Krypton models")["members"][:2] == kr[:2]
    c.post("/api/regions/changes/undo", json={"token": r["token"]})
    assert set(names()) == {"Krypton models"}


def test_every_chat_asked_to_sort_a_region_gets_its_papers(server):
    """Organize with AI once went to the General chat, which got only the question ("I can't see the contents of
    the region"). The library chat, the General chat and Research all get the regions, their papers and their
    subsections when asked to change them."""
    from research_brain import agents
    from test_questions import Recorder
    srv, c = server
    kr, ha = _krypton_and_hall(c)
    c.post("/api/subsections", json={"name": "Metastables", "ids": kr[:3]})
    fb = Recorder(replies=["Here.", "Here.", '{"action":"answer","text":"Here."}'] + ["more"] * 10)
    agents.register(fb)
    agents.set_active(fb.id)
    try:
        q = "Organize the region “Krypton models” into subsections."
        c.post("/api/chat/stream", json={"question": q, "history": []})
        c.post("/api/general/stream", json={"question": q, "history": []})
        c.post("/api/research/stream", json={"question": q})
    finally:
        agents.unregister(fb.id)
    assert len(fb.prompts) >= 3
    for p in fb.prompts[:3]:
        assert "## Krypton models (8, kept)" in p and f"[[{kr[0]}]]" in p and "### subsection: Metastables (3)" in p
        assert "rb-regions" in p


def test_a_paper_moved_into_any_region_is_drawn_in_the_region_named_so(server):
    """Like a real library: one big topic sharing papers with most of the others. Moving a paper between every pair of
    regions (what dropping it on the map does) draws it in the group the map names after the region it went to. It
    used to land at that region's own home, left nearly empty by the big one, and make a new region there with any
    other paper sent the same way."""
    srv, c = server
    words = {"Krypton": "krypton collisional radiative emission", "Argon": "argon excitation cross section beam",
             "Hall": "hall thruster breathing oscillation", "Nitrogen": "nitrogen molecule dissociation attachment",
             "Iodine": "iodine gridded ion thruster"}
    ids = {k: [c.post("/api/notes", json={"type": "paper", "title": f"{w} study {i}", "abstract": w}).json()["id"]
               for i in range(5)] for k, w in words.items()}
    c.post("/api/topics", json={"name": "Long talk", "members": ids["Krypton"][:3] + ids["Argon"][:2] + ids["Nitrogen"][:2]
                                + ids["Hall"][:2] + [c.post("/api/notes", json={"type": "paper", "title": f"Talk {i}"}).json()["id"]
                                                     for i in range(4)]})
    for k in words:
        c.post("/api/topics", json={"name": k, "members": ids[k]})

    def regions():
        g = c.get("/api/graph").json()
        topic = {cl["id"]: (cl.get("topic") or {}).get("slug") for cl in g["clusters"]}
        return {n["id"]: topic.get(n["cluster"]) for n in g["nodes"]}, {v for v in topic.values() if v}
    where, shown = regions()
    moved = 0
    for a, b in [(a, b) for _ in range(3) for a in sorted(shown) for b in sorted(shown)]:
        if True:
            if a == b:
                continue
            p = next((i for i, t in sorted(where.items(), reverse=bool(moved % 2)) if t == a), None)
            if not p or b not in set(where.values()):
                continue
            c.post(f"/api/notes/{p}/region", json={"to": b, "out_of": [a]})
            where, now = regions()
            assert where[p] == b, (p, a, b, where[p], now)
            moved += 1
    assert moved >= 12, shown


# ---------------------------------------------------------------- a region IS a topic: one name, one count, everywhere
def _regions_seen(c):
    """{name on the map: count} and {name in the Regions drawer: count}."""
    g = c.get("/api/graph").json()
    on_map = {x["label"]: x.get("count", x["size"]) for x in g["clusters"] if x.get("topic")}
    drawer = {t["name"]: t["count"] for t in c.get("/api/topics").json()}
    return on_map, drawer


def test_every_region_is_on_the_map_under_its_own_name_even_where_regions_overlap(server):
    """Regions overlap (a paper can be in several); the map draws each paper once. Every region you made is still a
    region on the map, named as in the Regions drawer, with the drawer's count; a paper shared by two is drawn in the
    one it fits best (or its main region). Before, the biggest region took shared papers and a library with most
    papers in two regions showed 6 of its 9, two of them under other names."""
    srv, c = server
    mk = lambda t, a: c.post("/api/notes", json={"type": "paper", "title": t, "abstract": a}).json()["id"]
    xs = [mk(f"Electron impact cross sections of argon {i}", "electron impact excitation ionization cross section argon") for i in range(5)]
    hs = [mk(f"Hall thruster breathing mode {i}", "hall thruster breathing mode discharge oscillation xenon") for i in range(4)]
    talk = c.post("/api/topics", json={"name": "Long talk", "members": xs + hs}).json()          # an umbrella over both
    c.post("/api/topics", json={"name": "Cross sections", "members": xs})
    c.post("/api/topics", json={"name": "Thrusters", "members": hs[:3]})
    c.post("/api/topics", json={"name": "Tiny", "members": [hs[3]]})                            # one paper, shared
    for i in xs + hs:  # every paper's main region is the umbrella: the others would vanish but must not
        assert c.put(f"/api/notes/{i}/main-region", json={"slug": talk["slug"]}).status_code == 200
    on_map, drawer = _regions_seen(c)
    assert set(on_map) == set(drawer), (on_map, drawer)
    assert set(drawer) == {"Long talk", "Cross sections", "Thrusters", "Tiny"}
    g = c.get("/api/graph").json()
    assert all(x.get("topic") for x in g["clusters"])  # nothing on the map pretends to be a region it isn't
    drawn = lambda cid: sum(1 for n in g["nodes"] if n["cluster"] == cid and n["type"] == "paper")
    assert all(x["count"] == drawn(x["id"]) for x in g["clusters"])  # the number by each name: the papers drawn there
    assert sum(x["count"] for x in g["clusters"]) == len(xs + hs)  # each paper counted once, where it is drawn
    assert c.get("/api/topics/suggest").json() == []


def test_the_number_by_a_region_on_the_map_is_the_papers_drawn_there(server):
    """The owner saw a bigger number by a region than the papers in it: it counted the region's notes, its papers
    drawn in another region and notes deleted since. It is now the papers you see there, for every region."""
    srv, c = server
    mk = lambda t, a, k="paper": c.post("/api/notes", json={"type": k, "title": t, "abstract": a, "body": a}).json()["id"]
    xs = [mk(f"Electron impact cross sections of argon {i}", "electron impact excitation ionization cross section argon") for i in range(5)]
    hs = [mk(f"Hall thruster breathing mode {i}", "hall thruster breathing mode discharge oscillation xenon") for i in range(4)]
    note = mk("My notes on argon cross sections", "electron impact excitation ionization cross section argon", "note")
    gone = mk("Electron impact cross sections of argon, old", "electron impact excitation ionization cross section argon")
    shared = hs[0]
    a = c.post("/api/topics", json={"name": "Cross sections", "members": xs + [note, gone, shared]}).json()
    b = c.post("/api/topics", json={"name": "Thrusters", "members": hs}).json()
    assert c.put(f"/api/notes/{shared}/main-region", json={"slug": b["slug"]}).status_code == 200
    assert c.delete(f"/api/notes/{gone}").status_code == 200
    g = c.get("/api/graph").json()
    by = {(x.get("topic") or {}).get("slug"): x for x in g["clusters"]}
    drawn = lambda cid: [n["id"] for n in g["nodes"] if n["cluster"] == cid and n["type"] == "paper"]
    ra, rb = by[a["slug"]], by[b["slug"]]
    assert sorted(drawn(ra["id"])) == sorted(xs) and ra["count"] == 5, ra   # not 8: no note, no deleted one, no shared one
    assert sorted(drawn(rb["id"])) == sorted(hs) and rb["count"] == 4, rb
    assert all(x["count"] == len(drawn(x["id"])) for x in g["clusters"])
    assert {t["name"]: t["count"] for t in c.get("/api/topics").json()}["Cross sections"] == 7  # the drawer lists all it holds


def test_renaming_a_region_from_anywhere_renames_the_one_region(server):
    """On the map (its focus bar), in the Regions drawer and through the chat's region changes: the same record, so
    the map and the drawer always show the same name."""
    srv, c = server
    mk = lambda t, a: c.post("/api/notes", json={"type": "paper", "title": t, "abstract": a}).json()["id"]
    ids = [mk(f"Probe diagnostics {i}", "langmuir probe plasma diagnostics electron temperature") for i in range(3)]
    t = c.post("/api/topics", json={"name": "Probes", "members": ids}).json()
    cid = lambda: next(x["id"] for x in c.get("/api/graph").json()["clusters"] if (x.get("topic") or {}).get("slug") == t["slug"])
    # on the map
    assert c.post("/api/regions/name", json={"region": cid(), "name": "Langmuir probes"}).status_code == 200
    on_map, drawer = _regions_seen(c)
    assert on_map == drawer and "Langmuir probes" in drawer
    # in the drawer
    c.patch(f"/api/topics/{t['slug']}", json={"name": "Probe diagnostics"})
    on_map, drawer = _regions_seen(c)
    assert on_map == drawer and "Probe diagnostics" in drawer
    # through the chat's region changes
    r = c.post("/api/regions/changes/apply", json={"changes": [{"op": "rename", "region": "Probe diagnostics", "to": "Electric probes"}]})
    assert r.status_code == 200, r.text
    on_map, drawer = _regions_seen(c)
    assert on_map == drawer and "Electric probes" in drawer and len(drawer) == 1


def test_naming_or_keeping_a_suggested_region_makes_it_one_of_yours(server):
    """A group the map found by similarity (papers in no region) is a suggestion: named or kept, it becomes a region,
    under that name, in the drawer too. Nothing is kept as a map-only name any more."""
    srv, c = server
    mk = lambda t, a: c.post("/api/notes", json={"type": "paper", "title": t, "abstract": a}).json()["id"]
    ids = [mk(f"Tokamak disruption prediction {i}", "tokamak disruption prediction neural network plasma") for i in range(4)]
    g = c.get("/api/graph").json()
    sug = next(x for x in g["clusters"] if not x.get("topic"))
    assert c.get("/api/topics/suggest").json()
    r = c.post("/api/regions/name", json={"region": sug["id"], "name": "Disruptions"}).json()
    assert r["kept"] and r["name"] == "Disruptions"
    on_map, drawer = _regions_seen(c)
    assert on_map == drawer == {"Disruptions": 4}
    # a suggestion named like a region you have already joins it
    more = [mk(f"Disruption mitigation {i}", "tokamak disruption mitigation shattered pellet injection runaway") for i in range(3)]
    g = c.get("/api/graph").json()
    sug = [x for x in g["clusters"] if not x.get("topic")]
    if sug:
        c.post("/api/regions/name", json={"region": sug[0]["id"], "name": "disruptions"})
        on_map, drawer = _regions_seen(c)
        assert on_map == drawer and len(drawer) == 1


def test_section_or_group_words_alone_dont_bring_in_region_editing():
    """The region-edit instructions go only with a region word or a change to papers, notes or the library: a page
    where you "switch sections on and off", "group the data by site" or "which sections of the paper ..." isn't a
    request to change regions (a small model wrote a stray "Region changes" section for one)."""
    from research_brain import region_edit
    for q in ["Move the krypton papers into Cross sections", "Rename Downloads to Probe diagnostics",
              "split this into subsections", "sort my notes into groups", "put these papers in the main region",
              "reorganize my library"]:
        assert region_edit.wants_regions(q), q
    for q in ["Exam scores for four sections. Make me something where I can switch sections on and off.",
              "group the data by site and plot it", "put the results in a table", "how do I sort a list in python",
              "move the slider to change the frequency", "which sections of the paper discuss the method?",
              "Summarise the method section of this paper"]:
        assert not region_edit.wants_regions(q), q
