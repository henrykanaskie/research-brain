"""A library folder that is opened as it is, whose JSON files hold something else than the app's own do: each such file is left
as it is and named, and no page fails. (What a library zip brings is checked by the same rules: tests/test_storage.py.)"""
from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from rb_app import load_server
from test_storage import FITS, MADE

Q, P, F = "a", "b", "c"   # a question, a paper and a highlight on it
AT = "2026-01-01T00:00:00+00:00"
CARD = {"id": "c_0123abcd", "paper": P, "kind": "quantity", "text": "t", "latex": "", "quantity": {"name": "speed", "symbol": "v", "value": 2.0, "uncertainty": None, "unit": "m/s", "conditions": ""},
        "locator": {"quote": "q", "verified": True, "page": 1}, "status": "confirmed", "origin": "ai", "private": False, "created": AT, "updated": AT}
FILES = {**{f"state/{n}": x for n, x in FITS.items() if n.endswith(".json")}, **{f".index/{n}": x for n, x in MADE.items()},
         "state/questions/a.json": {"items": [{"id": "0123456789ab", "key": "doi:10.1/a", "kind": "paper", "verdict": "new", "score": 0.5, "found_at": AT, "ref": {"doi": "10.1/a"}, "title": "T",
                                               "why": "w", "paper": {"title": "T", "year": 2001, "authors": ["A"]}}], "scout": {}, "agent": {}},
         "state/ai-summaries/b.json": {"text": "A summary", "at": AT, "agent": "x", "paper_chars": 5, "source": "text"},
         "state/linked.json": {"folders": [{"id": "0123456789", "path": "/nowhere/papers", "added": AT, "names": {"": "R"}}],
                               "files": {P: {"f": "0123456789", "rel": "b.pdf", "size": 3}}, "ignored": {"0123456789": ["x.pdf"]}},
         "state/backup.json": {"id": "0123abcd", "choice": "set", "destination": "/nowhere/backups", "last": {"at": AT, "files": 3, "same_volume": False}, "skipped": None, "error": {"at": AT, "why": "x"},
                               "last_try": AT, "ask_after": None, "by": "x"},
         "state/unfinished.json": {},
         "cards/b.json": {"paper": P, "cards": [CARD], "extractions": [{"at": AT, "agent": "x", "cards": 1}]},
         "memory/pending.json": [{"id": "p-0123456789", "date": "2026-01-01", "sources": [{"id": P, "page": 1}], "text": "A finding"}],
         ".index/topic-recs.json": {"r": {"items": [{"kind": "rec", "key": "k", "s2_id": "k", "title": "T", "year": 2001, "authors": ["A"], "reason": "w", "score": 0.1, "sources": ["cited"], "cited_by": 2}],
                                          "at": 1.5, "sig": "0", "error": "", "offline": False, "tried": 1.5}},
         ".index/refs-cache.json": {"DOI:10.1/a": {"at": 1.5, "refs": [{"title": "T"}]}},
         ".index/explanations.json": {"a|b": {"sig": "0", "text": "t", "at": AT}},
         ".index/copies-seen.json": {"/x/Plan 2.md": 1.5}, ".index/kept-saved.json": {"abc": 1}}
NOTES = {"Questions/Why.md": f"---\nid: {Q}\ntype: question\ntitle: Why\nlinks: [b]\n---\nx", "Papers/T.md": f"---\nid: {P}\ntype: paper\ntitle: Tides\ndoi: 10.1/a\n---\nabout",
         "Highlights/H.md": f"---\nid: {F}\ntype: fragment\ntitle: H\nparent: {P}\nquote: q\npage: 1\n---\nx", "Topics/r.md": "---\nname: R\n---\n\n- [[b]]\n"}


def library(root, files):
    for name, x in {**NOTES, **files}.items():
        p = root / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(x) if name.endswith(".json") else x, encoding="utf-8")


def routes(server):
    """Every page's own request, for the notes above."""
    fill = {"nid": P, "qid": Q, "slug": "r", "key": "library", "pid": P, "rid": "0f", "a": Q, "b": P, "page": "1", "doi": "10.1/a", "topic": "r"}
    out = []
    for path, ways in server.app.openapi()["paths"].items():
        if "get" in ways and not any(x in path for x in ("/events", "/stream", "/shutdown", "/voice")):
            ps = [p["name"] for p in ways["get"].get("parameters", []) if p.get("required") and p["in"] == "query"]
            for nid in ((Q, P) if "{nid}" in path else (P,)):
                url = path
                for k, v in {**fill, "nid": nid}.items():
                    url = url.replace("{%s}" % k, v)
                if "{" not in url:
                    out.append((url, {n: fill.get(n, "tides") for n in ps}))
    return out


def paths_in(x, at=()):
    yield at
    for k, v in (x.items() if isinstance(x, dict) else enumerate(x) if isinstance(x, list) else ()):
        yield from paths_in(v, (*at, k))


def put(x, at, v):
    if not at:
        return v
    x = copy.deepcopy(x)
    y = x
    for k in at[:-1]:
        y = y[k]
    y[at[-1]] = v
    return x


def wrong(name):
    """The file with a wrong thing in each of its places, one at a time, as far as the app depends on what is there."""
    from research_brain import stateshape
    for at in paths_in(FILES[name]):
        for v in (5, "x", [5], {"q": 5}):
            if not stateshape.as_ours(name, x := put(FILES[name], at, v)):
                yield x


SHAPED = [n for n in FILES if n != ".index/kept-saved.json"]


def client(monkeypatch, tmp_path, files):
    lib = tmp_path / "v"
    library(lib, files)
    s = load_server(monkeypatch, tmp_path, vault=lib, offline_scholar=True, RB_OFFLINE="1")
    return s, TestClient(s.app, raise_server_exceptions=False), lib


@pytest.mark.timeout(600)
def test_no_page_fails_on_an_odd_file_and_none_is_changed(tmp_path, monkeypatch):
    """One number where a list belongs was an error 500 in every page that reads the file."""
    s, c, lib = client(monkeypatch, tmp_path, FILES)
    slow = ("/api/slides/", "/api/plan", "/api/agents", "/api/video", "/api/manim", "/api/programs", "/api/py", "/api/update", "/api/cite", "/api/zotero", "/api/vault", "/viewer", "/pageframe")
    gets = [(u, q) for u, q in routes(s) if not u.startswith(slow)] + [("/api/weeks/2026-W50", {}), ("/api/weeks/2026-W50/markdown", {})]
    assert len(gets) > 60
    bad = []
    for name in SHAPED:
        odd = list(wrong(name))
        for x in (odd[0], odd[-1]):   # (the whole of it, and something deep in it)
            (lib / name).write_text(text := json.dumps(x))
            bad += [(name, text[:80], u) for u, q in gets if c.get(u, params=q).status_code == 500]
            assert all(c.get(u).status_code == 200 for u in ("/api/graph", "/api/library", "/api/topics")), name
            if name != ".index/copies-seen.json" and not name.startswith(".index/"):
                assert (lib / name).read_text() == text, name
        (lib / name).write_text(json.dumps(FILES[name]))
    assert not bad
    for name, at in {"memory/pending.json": (0, "id"), "cards/b.json": ("cards", 0, "created"), "state/novelty.json": ("runs", 0, "status"),
                     "state/review.json": ("items", next(iter(FILES["state/review.json"]["items"])), "due")}.items():
        x = copy.deepcopy(FILES[name])
        y = x
        for k in at[:-1]:
            y = y[k]
        del y[at[-1]]              # (something missing in it)
        (lib / name).write_text(json.dumps(x))
        bad += [(name, at, u) for u, q in gets if c.get(u, params=q).status_code == 500]
        (lib / name).write_text(json.dumps(FILES[name]))
    assert not bad


@pytest.mark.parametrize("name", [n for n in SHAPED if not n.startswith(".index/")])
def test_an_odd_file_is_never_saved_over_and_is_named(tmp_path, name):
    from research_brain import fsio, paths
    p = tmp_path / name
    p.parent.mkdir(parents=True)
    kind = type(FILES[name])
    for x in wrong(name):
        p.write_text(text := json.dumps(x))
        with pytest.raises(paths.Odd):
            fsio.load_json(p, kind)
        with pytest.raises(paths.Odd):
            fsio.write_atomic(p, "{}")
        assert p.read_text() == text and [f.name for f in p.parent.iterdir()] == [p.name]
        assert any(str(p) in said and "nothing is saved over it" in said for said in fsio.odd())
    p.write_text(json.dumps(FILES[name]))          # put right
    assert fsio.load_json(p, kind) == FILES[name] and not fsio.odd()
    p.write_text(text)
    with pytest.raises(paths.Odd):
        fsio.load_json(p, kind)
    p.unlink()                                     # or moved away: a new one is started
    assert not fsio.odd() and fsio.load_json(p, kind) == kind()
    fsio.write_atomic(p, "{}")
    assert p.read_text() == "{}"


@pytest.mark.parametrize("name", ["state/privacy.json", "state/private_seen.json", "cards/b.json"])
def test_nothing_goes_to_an_ai_while_a_file_that_says_what_is_private_is_odd(tmp_path, monkeypatch, name):
    s, c, lib = client(monkeypatch, tmp_path, FILES)
    from research_brain import privacy
    privacy.guard_prompt("about the tides", "claude")   # (as it is, this goes)
    odd = list(wrong(name))
    for x in (odd[0], odd[len(odd) // 2], odd[-1]):
        (lib / name).write_text(text := json.dumps(x))
        s, c, _ = client(monkeypatch, tmp_path, {name: x})
        from research_brain import privacy
        with pytest.raises(privacy.PrivacyError):
            privacy.guard_prompt("about the tides", "claude")
        assert c.get("/api/graph").status_code == 200 and (lib / name).read_text() == text
    assert any((lib / name).name in n["text"] for n in s._notices())


@pytest.mark.parametrize("name", ["state/linked.json", "state/library.json", "state/papers.json", "state/meta.json"])
def test_a_library_whose_folders_are_not_known_says_which_file_it_is(tmp_path, monkeypatch, name):
    """Where your papers and notes are is in these: taken for empty ones, the papers would be gone from the list."""
    x = {"state/linked.json": {"folders": 5}, "state/library.json": {"documents": 5}, "state/papers.json": {"folder": [5]}, "state/meta.json": {"schema": 2, "had": 5}}[name]
    with pytest.raises(OSError) as e:
        client(monkeypatch, tmp_path, {**{n: v for n, v in FILES.items() if n != name}, name: x})
    assert name.split("/")[-1] in str(e.value) and (tmp_path / "v" / name).read_text() == json.dumps(x)


def test_a_deleted_paper_whose_list_of_what_to_restore_is_odd_stays_in_the_trash(tmp_path, monkeypatch):
    _s, c, lib = client(monkeypatch, tmp_path, {})
    token = c.delete(f"/api/notes/{P}").json()["restore"]["token"]
    f = lib / ".trash" / token / "restore.json"
    good = f.read_text()
    for x in ([], 5, {**json.loads(good), "links": 5}, {**json.loads(good), "children": 5}):
        f.write_text(json.dumps(x))
        r = c.post("/api/notes/restore", json={"token": token})
        assert r.status_code == 404 and "restore.json is damaged" in r.json()["detail"] and f.read_text() == json.dumps(x), x
    f.write_text(good)
    assert c.post("/api/notes/restore", json={"token": token}).status_code == 201


OLD = json.loads((Path(__file__).parent / "fixtures" / "old_libraries.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize("release", OLD)
def test_a_library_of_an_old_release_is_none_of_it_odd(tmp_path, monkeypatch, release):
    """What these releases themselves wrote when every feature of theirs was used once (lists and long texts cut short)."""
    lib = tmp_path / "vault"
    files = json.loads(json.dumps(OLD[release]).replace("/nowhere", tmp_path.as_posix()))   # (where its folders of papers and backups are)
    for folder in ("vault/PDFs", "my papers", "linked papers/Sub", "backups"):
        (tmp_path / folder).mkdir(parents=True)
    for name, x in files.items():
        (lib / name).parent.mkdir(parents=True, exist_ok=True)
        (lib / name).write_text(x if isinstance(x, str) else json.dumps(x), encoding="utf-8")
    s = load_server(monkeypatch, tmp_path, vault=lib, offline_scholar=True, RB_OFFLINE="1")
    from research_brain import fsio, privacy, stateshape
    for name, x in files.items():
        assert not name.endswith(".json") or stateshape.as_ours(lib / name, x), name
        assert not name.startswith("state/") or stateshape.fits(tuple(name.split("/")[1:]), (lib / name).read_bytes()), name
    c = TestClient(s.app, raise_server_exceptions=False)
    notes = s.store.all()
    pid, qid = (next(n["id"] for n in notes if n["type"] == kind) for kind in ("paper", "question"))
    topic = c.get("/api/topics").json()[0]["slug"]
    slow = ("/api/slides/", "/api/plan", "/api/agents", "/api/video", "/api/manim", "/api/programs", "/api/py", "/api/update", "/api/vault", "/viewer", "/pageframe")
    for u, q in routes(s):
        if not u.startswith(slow):
            u = "/".join({P: pid, Q: qid, "r": topic}.get(part, part) for part in u.split("/"))
            assert c.get(u, params=q).status_code != 500, u
    privacy.guard_prompt("about the plume", "claude")
    saves = [("PUT", "/api/privacy/settings", {"private_by_default": ["journal"]}), ("PUT", "/api/ui-state", {"state": {"theme": "dark"}}), ("POST", f"/api/notes/{pid}/opened", {}),
             ("PUT", "/api/chats/library", {"messages": [{"role": "user", "content": "Hi"}], "gone": []}), ("POST", f"/api/papers/{pid}/cards", {"kind": "claim", "text": "It swings at 30 kHz"}),
             ("POST", "/api/topics", {"name": "A region more", "members": [pid]}), ("POST", "/api/subsections", {"name": "Part", "ids": [pid]}), ("POST", "/api/chat/stream", {"question": "Why?", "thread": "library"})]
    saves += [("PUT", f"/api/questions/{qid}/evidence/{e['id']}", {"verdict": "supports"}) for e in c.get(f"/api/questions/{qid}/evidence").json()["items"][:1]]
    saves += [("PUT", f"/api/finder/items/{i['id']}", {"status": "dismissed"}) for i in c.get("/api/finder").json()["items"][:1]]
    saves += [("POST", f"/api/review/{i['id']}/grade", {"grade": 3}) for i in c.get("/api/review/queue").json()["items"][:1]]
    for way, u, body in saves:
        assert (r := c.request(way, u, json=body)).status_code < 300, (u, r.text)
    assert not fsio.odd() and not list(lib.rglob("*corrupt*"))
    for name, x in files.items():
        if name.startswith("state/") and name.endswith(".json"):   # (nothing that was in it is gone from it)
            now = json.loads((lib / name).read_text(encoding="utf-8"))
            assert type(now) is type(x) and (isinstance(x, list) or name == "state/ui.json" or set(x) <= set(now)), name


PASSED_OVER = {"state/region_names.json": (), "state/region_ai_names.json": (), "state/subsections.json": (), "state/finder.json": ("items",), "state/novelty.json": ("runs",),
               "state/chats/library.json": ("messages",), "state/questions/a.json": ("items",), "state/weeks/2026-W50.json": ("entries",), "memory/pending.json": ()}


@pytest.mark.timeout(300)
def test_an_entry_that_every_reader_passes_over_holds_no_file(tmp_path, monkeypatch):
    """One null in a list, and the whole file counted as one that can't be read."""
    s, c, lib = client(monkeypatch, tmp_path, FILES)
    from research_brain import fsio
    asks = {"state/finder.json": ["/api/finder"], "state/novelty.json": ["/api/novelty", "/api/novelty/runs/0f"], "state/chats/library.json": ["/api/chats", "/api/chats/library"],
            "state/questions/a.json": ["/api/questions", "/api/questions/a/evidence"], "state/weeks/2026-W50.json": ["/api/weeks/2026-W50"], "memory/pending.json": ["/api/memory/pending"]}
    for name, at in PASSED_OVER.items():
        for junk in (None, 5, "x", {})[:3 if "chats" in name else 4]:
            (lib / name).write_text(json.dumps(FILES[name]))
            was = [c.get(u).json() for u in asks.get(name, ["/api/subsections"])]
            x = copy.deepcopy(FILES[name])
            (x[at[0]] if at else x).append(junk)
            (lib / name).write_text(json.dumps(x))
            assert fsio.load_json(lib / name, type(x)) == x and not fsio.odd(), (name, junk)
            assert [c.get(u).json() for u in asks.get(name, ["/api/subsections"])] == was, (name, junk)
            fsio.write_atomic(lib / name, json.dumps(FILES[name]))


@pytest.mark.parametrize("title", ["Explanations", "Topic-recs", "Refs cache", "Copies seen", "Vectors of a flow", "Chunks of ice", "Card vectors", "Restore", "Main regions", "Privacy", "Linked", "Meta"])
def test_a_title_that_is_also_the_name_of_a_file_of_the_app_is_a_title_like_any_other(tmp_path, monkeypatch, title):
    """A question called Explanations lost what you had said of its evidence; the cards of a paper of that name stopped the AI."""
    from research_brain import fsio, stateshape
    library(tmp_path / "vault", {})
    server = load_server(monkeypatch, tmp_path, offline_scholar=True, RB_OFFLINE="1")
    with TestClient(server.app, headers={"Host": "127.0.0.1"}) as c:
        q = c.post("/api/notes", json={"type": "question", "title": title, "body": "Why tides?"}).json()["id"]
        f = tmp_path / "vault" / "state" / "questions" / f"{q}.json"
        evidence = {**FILES["state/questions/a.json"]["items"][0], "verdict": "supports", "user_note": "My own remark"}
        f.parent.mkdir(exist_ok=True)
        fsio.write_atomic(f, json.dumps({"items": [evidence], "scout": {}, "agent": {}}))
        assert fsio.load_json(f)["items"][0]["user_note"] == "My own remark" and not stateshape.made_again(f)
        assert "My own remark" in json.dumps(c.get(f"/api/questions/{q}/evidence").json()) and "My own remark" in f.read_text()
        p = c.post("/api/notes", json={"type": "paper", "title": title, "abstract": "x"}).json()["id"]
        assert c.post(f"/api/papers/{p}/cards", json={"kind": "claim", "text": "A card of mine"}).status_code in (200, 201)
        fsio.write_atomic(tmp_path / "vault" / "cards" / f"{q}.json", json.dumps({"paper": q, "cards": [{**CARD, "paper": q, "text": "Under the question's name"}]}))
        assert "A card of mine" in json.dumps(c.get(f"/api/papers/{p}/cards").json())
        for d in ("cards", "state/questions", "state/ai-summaries", "state/chats"):
            assert not stateshape.made_again(tmp_path / "vault" / d / f"{q}.json")
        assert not fsio.odd()


def test_an_odd_entry_in_what_is_made_again_goes_and_the_others_stay(tmp_path):
    """A number for an author's name from a service, and a region had no recommendations any more, whatever you pressed."""
    from research_brain import fsio, refexplorer
    made = {".index/topic-recs.json": {"items": [{"title": "T", "authors": [5]}], "at": 1.5}, ".index/refs-cache.json": {"at": "x"}, ".index/explanations.json": {"sig": "0"},
            ".index/copies-seen.json": None, ".index/metadata_cache.json": 5}
    for name, odd in made.items():
        good = FILES.get(name) or {"a": {"at": 1.5, "status": 200}}
        p = tmp_path / name
        p.parent.mkdir(exist_ok=True)
        p.write_text(json.dumps({**good, "odd": odd}))
        assert fsio.load_json(p) == fsio.load_made(p) == good and not fsio.odd(), name
        fsio.write_atomic(p, json.dumps(good))
    (tmp_path / "state").mkdir()
    store = type("S", (), {"root": tmp_path})
    good = FILES["state/ref-explorer-cache.json"]
    (tmp_path / "state" / "ref-explorer-cache.json").write_text(json.dumps({**good, "odd": {"at": 1.5, "references": [{"title": "T", "authors": [5]}]}}))
    assert refexplorer._load_cache(store) == good


def test_a_file_saved_by_hand_in_notepad_is_the_same_file(tmp_path, monkeypatch):
    """Notepad puts a mark before the first character (UTF-8 with BOM): every such file was called damaged and moved aside, and the
    one with your privacy settings stopped the AI."""
    _s, c, lib = client(monkeypatch, tmp_path, FILES)
    for name, x in FILES.items():
        (lib / name).write_bytes(b"\xef\xbb\xbf" + json.dumps(x, indent=2).replace("\n", "\r\n").encode())
    s, c, lib = client(monkeypatch, tmp_path, {})
    from research_brain import fsio, privacy
    for name, x in FILES.items():
        assert fsio.load_json(lib / name, type(x)) == x, name
    privacy.guard_prompt("about the tides", "claude")
    assert c.get("/api/privacy").status_code == 200 and c.get(f"/api/papers/{P}/cards").json()["cards"] and not fsio.odd() and not list(lib.rglob("*corrupt*"))
