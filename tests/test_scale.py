"""Scale + metadata-index tests: 2,000 synthetic notes and 300 fragments in a temp vault.

Run:  .venv/bin/python -m pytest -q tests/test_scale.py
Latency budgets (warm, measured on the dev machine): GET /api/graph < 150 ms, GET /api/search < 30 ms.
Set RB_SCALE_SLACK=2 to loosen them on a slow CI box. The search budget is also held against what the machine can
do at that moment (_machine_factor: a fixed piece of SQLite and Python work timed in the same run), so a computer
busy with something else doesn't fail it; a search that reads the files instead of the index still does.
"""
import os
import sqlite3
import sys
import time
from pathlib import Path

import pytest

pytestmark = pytest.mark.timing  # measures speed: runs alone, after the parallel tests (scripts/run_tests.py)

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))
from rb_app import load_server  # noqa: E402
from scale_data import write_library  # noqa: E402

# shared CI runners (GitHub sets CI=true) are slower and vary from run to run; a computer of your own is held to the plain limits
SLACK = float(os.environ.get("RB_SCALE_SLACK", "2.5" if os.environ.get("CI") else "2" if os.name == "nt" else "1"))


def _load(vault: Path, monkeypatch):
    server = load_server(monkeypatch, vault.parent, vault=vault)
    from fastapi.testclient import TestClient
    return TestClient(server.app), server


@pytest.fixture(scope="module")
def big_vault(tmp_path_factory):
    vault = tmp_path_factory.mktemp("scale") / "vault"
    write_library(vault, n_notes=2000, n_fragments=300)
    return vault


@pytest.fixture()
def small(tmp_path, monkeypatch):
    vault = tmp_path / "vault"
    write_library(vault, n_notes=40, n_fragments=6)
    return _load(vault, monkeypatch)


def _best_ms(client, path, n=5, **kw):
    best = 1e9
    for _ in range(n):
        t = time.perf_counter()
        r = client.get(path, **kw)
        best = min(best, (time.perf_counter() - t) * 1000)
        assert r.status_code == 200, r.text
    return best


MACHINE_REF_MS = 4.6   # _machine_ms() on the dev machine with nothing else running (best of 5)
MACHINE_MAX = 8.0      # however busy the machine, the budget is never stretched further than this


def _machine_ms(n=5, _db=[]):
    """Milliseconds this machine takes now for a fixed piece of work of the kind a search does (a full-text query
    over 2,000 rows in SQLite, its rows sorted and counted in Python): the best of n, as _best_ms. Nothing of the
    app is in it, so a slower search can't hide behind it."""
    if not _db:
        db = sqlite3.connect(":memory:")
        db.execute("CREATE VIRTUAL TABLE t USING fts5(title, body)")
        words = ["plasma", "thruster", "sheath", "attention", "study", "probe", "flux", "mode", "wave", "ion"]
        db.executemany("INSERT INTO t VALUES (?, ?)",
                       [(f"{words[i % 10]} study {i}", " ".join(words[(i + k) % 10] for k in range(40))) for i in range(2000)])
        _db.append(db)
    best = 1e9
    for _ in range(n):
        t = time.perf_counter()
        for q in ("plasma*", "thrus*", "attention study"):
            rows = _db[0].execute("SELECT rowid, title, bm25(t) FROM t WHERE t MATCH ? ORDER BY bm25(t) LIMIT 200", (q,)).fetchall()
            sorted(((r[2], r[1].lower().split()) for r in rows), key=lambda r: r[0])
        best = min(best, (time.perf_counter() - t) * 1000)
    return best


def _machine_factor():
    """How many times slower than the dev machine at rest this machine is right now (1 to MACHINE_MAX)."""
    return min(MACHINE_MAX, max(1.0, _machine_ms() / MACHINE_REF_MS))


def test_latency_at_2000_notes(big_vault, monkeypatch):
    client, server = _load(big_vault, monkeypatch)
    g = client.get("/api/graph").json()  # cold: builds the index
    assert len(g["nodes"]) == 2300 and sum(1 for l in g["links"] if l["kind"] == "part") == 300
    graph_ms = _best_ms(client, "/api/graph", n=3)
    before = _machine_factor()
    search_ms = max(_best_ms(client, "/api/search", params={"q": q}) for q in ("plasma", "thrus", "attention study"))
    empty_ms = _best_ms(client, "/api/search")
    # the machine's speed while the searches were timed: measured before and after them, the slower of the two
    factor = max(before, _machine_factor())
    limit = 30 * max(SLACK, factor)  # 30 ms on the dev machine at rest; more only as far as this machine is slower now
    note_ms = _best_ms(client, "/api/notes/syn-00010")
    print(f"\n[scale] graph {graph_ms:.1f} ms, search {search_ms:.1f} ms, recent {empty_ms:.1f} ms, note {note_ms:.1f} ms; "
          f"this machine now {factor:.1f} times the dev machine at rest, so the search limit is {limit:.0f} ms")
    assert graph_ms < 150 * SLACK, f"warm /api/graph took {graph_ms:.0f} ms"
    assert search_ms < limit, f"/api/search took {search_ms:.0f} ms (limit {limit:.0f})"
    assert empty_ms < limit, f"/api/search with no words took {empty_ms:.0f} ms (limit {limit:.0f})"
    # the limit still means something at its most stretched: a search that reads the 2,300 files instead of the
    # index (SQLite unusable) is slower than the budget of the busiest machine allowed
    server.store.meta.ok = False
    slow_ms = _best_ms(client, "/api/search", n=1, params={"q": "plasma"})
    assert slow_ms > 30 * max(SLACK, MACHINE_MAX), f"a search without the index took only {slow_ms:.0f} ms: the limit would pass it"


def test_search_ranking_shape_and_deletes(small):
    """Search ranks title over body, matches prefixes, authors and tags, leaves fragments out unless asked,
    survives FTS syntax, lists recent notes for an empty query, and drops a deleted note from the index."""
    client, server = small
    s = server.store
    a = s.create({"type": "paper", "title": "Breathing mode oscillations", "tags": ["magnetohydro"], "authors": ["Q. Writer"]})
    b = s.create({"type": "note", "title": "Unrelated title", "body": "talks about breathing in the body text"})
    f = s.create({"type": "fragment", "parent": a["id"], "quote": "the breathing frequency scales", "title": "Frag"})
    res = client.get("/api/search", params={"q": "breath"}).json()  # prefix match
    ids = [r["id"] for r in res]
    assert ids[0] == a["id"] and b["id"] in ids and f["id"] not in ids  # title beats body; fragments excluded
    assert set(res[0]) == {"id", "title", "type", "year"}
    withf = [r["id"] for r in client.get("/api/search", params={"q": "breathing frequency", "fragments": 1}).json()]
    assert f["id"] in withf
    assert [r["id"] for r in client.get("/api/search", params={"q": "writer"}).json()] == [a["id"]]  # authors
    assert client.get("/api/search", params={"q": "magnetoh"}).json()[0]["id"] == a["id"]  # tags
    assert client.get("/api/search", params={"q": "\"(*"}).status_code == 200  # FTS syntax can't break it
    assert client.get("/api/search").json()[0]["id"] in (a["id"], b["id"])  # empty q: most recently updated
    # a deleted note and its fragment leave the full-text index
    n = server.store.create({"type": "note", "title": "Perihelion precession notes", "body": "mercury orbit"})
    f = server.store.create({"type": "fragment", "parent": n["id"], "quote": "precession of the perihelion"})
    assert client.get("/api/search", params={"q": "perihelion", "fragments": 1}).json()
    assert client.delete(f"/api/notes/{n['id']}").json()["ok"] is True  # and a restore token (tests/test_note_restore.py)
    assert client.get("/api/search", params={"q": "perihelion", "fragments": 1}).json() == []
    with sqlite3.connect(server.store.index_dir / "meta.sqlite") as c:
        assert c.execute("SELECT count(*) FROM notes_fts WHERE notes_fts MATCH 'perihelion'").fetchone()[0] == 0


def test_external_edits_are_reflected_and_files_work_without_sqlite(small):
    """Edits, new files and removals made outside the app show in search, notes and the graph; with SQLite
    unusable the store falls back to reading the files."""
    client, server = small
    p = server.store.note_path("syn-00003")
    p.write_text(p.read_text(encoding="utf-8").replace("study 3", "study 3 zanzibarian"), encoding="utf-8")
    assert [r["id"] for r in client.get("/api/search", params={"q": "zanzibar"}).json()] == ["syn-00003"]
    assert "zanzibarian" in client.get("/api/notes/syn-00003").json()["title"]
    assert any("zanzibarian" in n["title"] for n in client.get("/api/graph").json()["nodes"])
    # a brand-new file dropped into Notes/ and one removed outside the app
    (server.store.notes_dir / "hand-made.md").write_text("---\ntitle: Quixotic hand note\n---\nbody\n", encoding="utf-8")
    server.store.note_path("syn-00004").unlink()
    ids = {n["id"] for n in server.store.all()}
    assert "hand-made" in ids and "syn-00004" not in ids
    assert client.get("/api/search", params={"q": "quixotic"}).json()[0]["id"] == "hand-made"
    # without SQLite the store reads the files (40 notes + 6 fragments, one note removed and one added above)
    server.store.meta.ok = False  # e.g. SQLite unusable on this machine
    assert len(server.store.all()) == 46
    assert client.get("/api/search", params={"q": "study"}).status_code == 200
    assert server.store.find_duplicate(doi="10.1000/syn.1")["id"] == "syn-00001"


def test_corrupt_db_is_rebuilt(tmp_path, monkeypatch):
    vault = tmp_path / "vault"
    write_library(vault, n_notes=30, n_fragments=3)
    client, server = _load(vault, monkeypatch)
    assert len(server.store.all()) == 33
    db = vault / ".index" / "meta.sqlite"
    assert db.exists()
    server.store.meta._close()
    for suffix in ("-wal", "-shm"):
        Path(str(db) + suffix).unlink(missing_ok=True)
    db.write_bytes(b"this is not a sqlite database" * 100)
    client, server = _load(vault, monkeypatch)  # restart on the corrupt file
    assert server.store.meta.ok and server.store.meta.rebuilds >= 1
    assert len(server.store.all()) == 33
    assert client.get("/api/search", params={"q": "study"}).status_code == 200
    # where the rows went: meta.sqlite, or beside it when Windows still had the damaged file open
    with sqlite3.connect(server.store.meta.path) as c:
        assert c.execute("SELECT count(*) FROM notes").fetchone()[0] == 33
    # deleted while running: the next query rebuilds instead of failing
    server.store.meta.conn.close()
    server.store.meta.conn = sqlite3.connect(":memory:", check_same_thread=False)  # tables gone
    assert len(client.get("/api/search", params={"q": "study"}).json()) > 0


def test_the_map_of_a_library_with_many_words_takes_little_memory(tmp_path, monkeypatch):
    """Every note's words were written out as one full table, notes by terms: at 5,000 papers that is some 40 GB, and the
    map never came. The memory it takes goes with the words that are there."""
    import random
    import tracemalloc
    from scale_data import _write
    rng = random.Random(1)
    vault = tmp_path / "vault"
    (vault / "notes").mkdir(parents=True)
    for i in range(400):
        words = " ".join(["plasma"] + [f"w{rng.randrange(60)}x" for _ in range(8)] + [f"q{rng.randrange(10 ** 7)}" for _ in range(100)])
        _write(vault / "notes" / f"p{i}.md", {"type": "paper", "title": f"Paper {i} {words[:20]}", "abstract": words}, "")
    client, server = _load(vault, monkeypatch)
    tracemalloc.start()
    try:
        graph = client.get("/api/graph").json()
        peak = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()
    assert len(graph["nodes"]) == 400 and peak < 100e6, f"{peak / 1e6:.0f} MB"


def test_the_map_reads_how_often_notes_were_opened_once(small, monkeypatch):
    """That file was read again for every dot: 7,000 reads for one map of a library of 5,000 papers."""
    client, server = small
    n = len(client.get("/api/graph").json()["nodes"])
    read, real = [], server.store.load_json
    monkeypatch.setattr(server.store, "load_json", lambda name, *a, **k: read.append(name) or real(name, *a, **k))
    client.put(f"/api/notes/{client.get('/api/graph').json()['nodes'][0]['id']}", json={"body": "changed"})
    read.clear()
    assert len(client.get("/api/graph").json()["nodes"]) == n
    assert read.count("engagement.json") == 1, read.count("engagement.json")


def test_the_links_of_many_idea_cards_are_found_in_seconds(tmp_path):
    """Every card was compared with every other in plain Python after each change: a minute for 4,800 cards."""
    import random

    from research_brain import cards as C
    rnd, words = random.Random(3), [f"w{i}" for i in range(3000)]
    cards = []
    for i in range(3000):
        kind = rnd.choice(["claim", "claim", "method", "quantity"])
        cards.append({"id": f"c{i}", "paper": f"p{i // 12}", "kind": kind, "status": "confirmed", "latex": "", "locator": {},
                      "text": " ".join(rnd.choices(words, [1 / (k + 3) for k in range(3000)], k=18)),
                      **({"quantity": {"name": rnd.choice(["electron temperature", "thrust"]), "symbol": "", "unit": "eV",
                                       "value": str(rnd.randint(1, 90)), "conditions": ""}} if kind == "quantity" else {})})
    began = time.process_time()
    links = C.compute_links(cards, C.CardIndex(C.CardStore(tmp_path)))
    assert links and time.process_time() - began < 10


def test_the_papers_a_long_pasted_text_names_are_found_at_once():
    """Each run of a title's words was looked for by itself: a pasted page and 5,000 papers held the answer up for long."""
    import random

    from research_brain import libctx
    rnd = random.Random(1)
    words = ("plasma electron ion thruster cathode hall effect discharge magnetic field energy model simulation density wave "
             "sheath transport cross sections collision argon xenon neutral flow probe laser kinetic fluid particle").split()
    papers = [{"id": f"p{i}", "title": " ".join(rnd.choice(words) for _ in range(12)), "authors": [], "year": 2000} for i in range(3000)]
    text = " ".join(rnd.choice(words) for _ in range(600)) + " breathing oscillations, of the annular anode"
    began = time.process_time()
    assert libctx.resolve(text, papers)
    assert time.process_time() - began < 2
    one = [{"id": "named", "title": "Breathing oscillations of an annular anode in krypton and bismuth", "authors": [], "year": 2001}]
    assert libctx.resolve(text, one) == ["named"] and not libctx.resolve(text.replace("annular", "ring"), one)
