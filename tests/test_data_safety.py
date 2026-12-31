"""Data safety that needs no decision from you.

1. Durable writes: a note, a state file and settings are flushed to the disk (fsync) before they are swapped in,
   and the folder is flushed after (not on Windows, which has no such call).
2. Stale saves: a save based on an older version than the one on disk is answered 409 and saves nothing; "keep
   mine" then overwrites and keeps theirs as a version, "take theirs" keeps mine as a version.
3. Versions: each note keeps its newest versions (pruned), spaced while you type, and one can be restored.
4. Offline: one gate (app/netgate.py) in front of every request the app sends out; with Offline on, none of the
   callers reaches the network layer.
5. Uploads are written to disk as they arrive (never whole in memory), with the size limit kept.
6. A finding the AI proposes waits for your approval: not in memory, not searched, until accepted.

Run:  .venv/bin/python -m pytest -q tests/test_data_safety.py
"""
from __future__ import annotations

import asyncio
import datetime as dt
import errno
import io
import json
import os
import threading
import tracemalloc
import zipfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from rb_app import load_server


@pytest.fixture()
def srv(monkeypatch, tmp_path):
    monkeypatch.setenv("RB_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.delenv("RB_OFFLINE", raising=False)
    return load_server(monkeypatch, tmp_path, RB_MEMORY_WATCH="0", RB_WATCH="0")


@pytest.fixture()
def client(srv):
    with TestClient(srv.app) as c:
        yield c


# ---------------------------------------------------------------- 1. durable writes
def _record(monkeypatch, fsio):
    """Record the order of fsync and replace calls made through app/fsio.py."""
    calls = []
    real_fsync, real_replace = os.fsync, os.replace

    def fsync(fd):
        try:
            kind = "dir" if os.path.isdir(f"/dev/fd/{fd}") or _is_dir(fd) else "file"
        except OSError:
            kind = "file"
        calls.append(("fsync", kind))
        return real_fsync(fd)

    def replace(src, dst):
        calls.append(("replace", os.path.basename(str(dst))))
        return real_replace(src, dst)

    monkeypatch.setattr(fsio.os, "fsync", fsync)
    monkeypatch.setattr(fsio.os, "replace", replace)
    return calls


def _is_dir(fd) -> bool:
    import stat
    return stat.S_ISDIR(os.fstat(fd).st_mode)


def test_a_note_and_a_state_file_are_flushed_before_they_are_swapped_in(srv, monkeypatch):
    from research_brain import fsio
    note = srv.store.create({"type": "note", "title": "Durable", "body": "first"})
    calls = _record(monkeypatch, fsio)
    srv.store.update(note["id"], {"body": "second"})
    mine = [c for c in calls if c[0] == "fsync" or c[1].startswith("Durable")]
    i = mine.index(("replace", "Durable.md"))
    assert ("fsync", "file") in mine[:i], mine          # the file's bytes first
    if os.name != "nt":
        assert ("fsync", "dir") in mine[i + 1:], mine   # then the folder that holds the rename
    assert srv.store.get(note["id"])["body"] == "second"

    calls.clear()
    srv.store.save_json("engagement.json", {"a": 1})
    assert calls[0] == ("fsync", "file") and calls[1] == ("replace", "engagement.json"), calls
    assert srv.store.load_json("engagement.json") == {"a": 1}


def test_everything_you_made_is_flushed_before_it_is_swapped_in(srv, monkeypatch, tmp_path):
    """Regions, idea cards, chats, the deck and the rest went through a temporary file that was not flushed: after a
    power cut the swap could be on the disk and the text not, an empty file. All go through fsio.write_atomic now."""
    from research_brain import (ai_summary, cards, chats, cite, finder, fsio, novelty, papers, placing, questions, regions,
                                slides, subsections, topics, webapp_api)
    s = srv.store
    note = s.create({"type": "paper", "title": "Durable"})["id"]
    import slide_template_fixtures as decks
    png = b"\x89PNG\r\n\x1a\n" + b"0" * 40
    csl = ('<style xmlns="http://purl.org/net/xbiblio/csl" version="1.0"><info><title>Durable</title>'
           '<id>durable</id></info><bibliography><layout><text variable="title"/></layout></bibliography></style>')
    saves = {
        "region": lambda: topics.create_topic(s, "Durable region", members=[note]),
        "subsection": lambda: subsections.create(s, "Part", [note]),
        "region names": lambda: regions._save(s, [{"members": [note], "name": "x"}]),
        "names the app made": lambda: regions.remember_made(s, ["y"]),
        "placed": lambda: placing._save(s, {"seen": []}),
        "evidence": lambda: questions._save(s, "why", {"items": []}),
        "cards": lambda: cards.CardStore(s.root).save(note, {"cards": []}),
        "chat": lambda: chats.save(s, "library", [{"role": "user", "content": "hi"}]),
        "novelty": lambda: (novelty._save(s, {"runs": []}), novelty._save_ckpt(s, "r1", {})),
        "searches": lambda: finder._save(s, {}),
        "papers folder": lambda: papers.set_online_only(s, False),
        "AI summary": lambda: ai_summary.save(s.root, note, "text", agent="t", paper_chars=1, source="pdf"),
        "citation style": lambda: cite.save_user_style(s.root, "durable.csl", csl.encode()),
        "deck template and logo": lambda: (slides.add_template("t.pptx", decks.build("photo")), slides.set_logo(decks._photo_png())),
        "picture": lambda: webapp_api.save_image(png, "figure"),
    }
    for what, save in saves.items():
        calls = _record(monkeypatch, fsio)
        save()
        flushed = 0
        for kind, name in calls:
            if kind == "replace":
                assert flushed, f"{what}: {name} was swapped in before it was flushed ({calls})"
                flushed = 0
            elif name == "file":
                flushed += 1
        assert any(k == "replace" for k, _ in calls), f"{what}: {calls}"


def test_settings_are_flushed_and_a_failed_write_leaves_the_old_file(monkeypatch, tmp_path):
    from research_brain import fsio, paths
    calls = _record(monkeypatch, fsio)
    p = tmp_path / "settings.json"
    paths.write_json_atomic(p, {"a": 1})
    assert json.loads(p.read_text()) == {"a": 1}
    if os.name != "nt":
        assert calls[-1] == ("fsync", "dir") and ("replace", "settings.json") in calls

    def full(fd):
        raise OSError(28, "No space left on device")
    monkeypatch.setattr(fsio.os, "fsync", full)
    with pytest.raises(OSError):
        fsio.write_atomic(p, "{broken")
    assert json.loads(p.read_text()) == {"a": 1}                       # the old, whole file
    assert [x.name for x in tmp_path.iterdir()] == ["settings.json"]   # and no temporary file left


def test_windows_flushes_the_file_but_never_opens_the_folder(monkeypatch, tmp_path):
    from research_brain import fsio
    monkeypatch.setattr(fsio, "_NT", True)
    opened = []
    monkeypatch.setattr(fsio.os, "open", lambda *a, **k: opened.append(a) or (_ for _ in ()).throw(AssertionError("opened a folder")))
    calls = _record(monkeypatch, fsio)
    fsio.write_atomic(tmp_path / "a.md", "text\n")
    assert (tmp_path / "a.md").read_bytes() == b"text\n" and not opened
    assert calls == [("fsync", "file"), ("replace", "a.md")]


# ---------------------------------------------------------------- 2. stale saves
def test_a_save_based_on_an_older_version_is_refused_and_nothing_is_lost(client, srv):
    nid = client.post("/api/notes", json={"type": "note", "title": "Shared", "body": "the first text"}).json()["id"]
    mine = client.get(f"/api/notes/{nid}").json()
    assert set(mine["revs"]) >= {"body", "title"}

    # another window saves first
    r = client.put(f"/api/notes/{nid}", json={"body": "their text", "base_revs": mine["revs"]})
    assert r.status_code == 200 and r.json()["revs"]["body"] != mine["revs"]["body"]

    # my save is based on the first text: refused, with what is on disk, and the disk is untouched
    r = client.put(f"/api/notes/{nid}", json={"body": "my text", "base_revs": mine["revs"]})
    assert r.status_code == 409, r.text
    d = r.json()
    assert d["code"] == "stale_note" and d["fields"] == ["body"] and d["theirs"] == {"body": "their text"}
    assert client.get(f"/api/notes/{nid}").json()["body"] == "their text"

    # a field nobody else touched still saves (tags), and saving the same text as theirs is no conflict
    assert client.put(f"/api/notes/{nid}", json={"tags": ["x"], "base_revs": mine["revs"]}).status_code == 200
    assert client.put(f"/api/notes/{nid}", json={"body": "their text", "base_revs": mine["revs"]}).status_code == 200

    # keep mine: saved over it, and theirs is kept as a version
    r = client.put(f"/api/notes/{nid}", json={"body": "my text", "base_revs": mine["revs"], "force": True})
    assert r.status_code == 200 and r.json()["body"] == "my text"
    vs = client.get(f"/api/notes/{nid}/versions").json()["versions"]
    assert vs[0]["why"] == "Replaced by your version" and vs[0]["preview"] == "their text"

    # take theirs: my text is kept as a version before it is given up
    r = client.post(f"/api/notes/{nid}/versions", json={"fields": {"body": "what I was typing"}})
    assert r.status_code == 201 and r.json()["id"]
    vs = client.get(f"/api/notes/{nid}/versions").json()["versions"]
    assert vs[0]["why"] == "Your text, not saved" and vs[0]["preview"] == "what I was typing"
    assert client.get(f"/api/notes/{nid}").json()["body"] == "my text"  # the note itself is as it was

    # a save without base_revs (an older page, another program's API call) works as before
    assert client.put(f"/api/notes/{nid}", json={"body": "plain"}).status_code == 200


def test_a_change_made_outside_the_app_also_counts(client, srv):
    """Obsidian (or any editor) changed the file on disk while the note was open here."""
    nid = client.post("/api/notes", json={"type": "note", "title": "Outside", "body": "as opened"}).json()["id"]
    mine = client.get(f"/api/notes/{nid}").json()
    p = srv.store.note_path(nid)
    p.write_text(p.read_text(encoding="utf-8").replace("as opened", "edited in Obsidian"), encoding="utf-8")
    r = client.put(f"/api/notes/{nid}", json={"body": "edited here", "base_revs": mine["revs"]})
    assert r.status_code == 409 and r.json()["theirs"]["body"].strip() == "edited in Obsidian"
    assert "edited in Obsidian" in p.read_text(encoding="utf-8")


# ---------------------------------------------------------------- 3. versions
def test_versions_are_kept_spaced_pruned_and_restored(client, srv, monkeypatch):
    from research_brain import versions
    nid = client.post("/api/notes", json={"type": "note", "title": "History", "body": "v0", "tags": ["a"]}).json()["id"]
    assert client.get(f"/api/notes/{nid}/versions").json() == {"versions": [], "keep": versions.KEEP}

    client.put(f"/api/notes/{nid}", json={"body": "v1"})   # the first edit keeps what was there
    client.put(f"/api/notes/{nid}", json={"body": "v2"})   # typing on: within the gap, no new version
    client.put(f"/api/notes/{nid}", json={"status": ""})   # bookkeeping: the text is the same
    vs = client.get(f"/api/notes/{nid}/versions").json()["versions"]
    assert [v["preview"] for v in vs] == ["v0"] and vs[0]["why"] == "Before an edit" and vs[0]["words"] == 1

    monkeypatch.setattr(versions, "GAP", 0)                # every edit a version from here on
    for i in range(3, 3 + versions.KEEP + 5):
        client.put(f"/api/notes/{nid}", json={"body": f"v{i}"})
    vs = client.get(f"/api/notes/{nid}/versions").json()["versions"]
    assert len(vs) == versions.KEEP                        # pruned to the newest
    assert vs[0]["preview"] == f"v{versions.KEEP + 6}" and "v0" not in [v["preview"] for v in vs]
    assert len(list(versions.folder(srv.store, nid).iterdir())) == versions.KEEP
    assert [v["at"] for v in vs] == sorted((v["at"] for v in vs), reverse=True)

    old = vs[5]
    full = client.get(f"/api/notes/{nid}/versions/{old['id']}").json()
    assert full["body"] == old["preview"] and full["title"] == "History" and full["tags"] == ["a"]
    now = client.get(f"/api/notes/{nid}").json()["body"]
    r = client.post(f"/api/notes/{nid}/versions/{old['id']}/restore")
    assert r.status_code == 200 and r.json()["body"] == full["body"]
    assert client.get(f"/api/notes/{nid}").json()["body"] == full["body"]
    vs = client.get(f"/api/notes/{nid}/versions").json()["versions"]
    assert vs[0]["why"] == "Before a restore" and vs[0]["preview"] == now  # what was there can come back too

    assert client.get(f"/api/notes/{nid}/versions/nope").status_code == 404
    assert client.get(f"/api/notes/{nid}/versions/../../x").status_code in (404, 405)
    assert client.post(f"/api/notes/{nid}/versions/20200101-000000-000000-auto/restore").status_code == 404
    assert client.get("/api/notes/no-such-note/versions").status_code == 404


def test_a_version_that_cannot_be_written_never_stops_a_save(client, srv, monkeypatch):
    from research_brain import versions
    nid = client.post("/api/notes", json={"type": "note", "title": "Safe", "body": "one"}).json()["id"]
    monkeypatch.setattr(versions, "keep", lambda *a, **k: (_ for _ in ()).throw(OSError("disk full")))
    assert client.put(f"/api/notes/{nid}", json={"body": "two"}).status_code == 200
    assert client.get(f"/api/notes/{nid}").json()["body"] == "two"


# ---------------------------------------------------------------- 4. the gate
class _Net:
    """Stands in for the network layer; any call is recorded (and fails the test at the end)."""

    def __init__(self):
        self.calls = []

    def __call__(self, name):
        def hit(*a, **k):
            self.calls.append(name)
            raise AssertionError(f"{name} reached the network")
        return hit


@pytest.fixture()
def net(monkeypatch, tmp_path):
    """Every way out patched: requests, urllib, and app/urlfetch. Lookups are ON (RB_METADATA=1), so only the
    gate can be what stops a request."""
    monkeypatch.setenv("RB_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("RB_METADATA", "1")
    monkeypatch.delenv("RB_OFFLINE", raising=False)
    monkeypatch.delenv("RB_UPDATE_CHECK", raising=False)
    monkeypatch.delenv("RB_UPDATE_SOURCE", raising=False)
    import urllib.request

    import requests

    from research_brain import urlfetch
    n = _Net()
    for name in ("get", "post", "request", "head"):
        monkeypatch.setattr(requests, name, n(f"requests.{name}"))
    monkeypatch.setattr(requests.Session, "request", n("requests.Session.request"))
    monkeypatch.setattr(urllib.request, "urlopen", n("urlopen"))
    for name in ("fetch", "download_pdf", "_request"):
        if hasattr(urlfetch, name):
            monkeypatch.setattr(urlfetch, name, n(f"urlfetch.{name}"))
    return n


def _callers(tmp_path):
    """(name, call) for every place the app sends a request out."""
    from research_brain import acquire, citations, deepsearch, metadata, openalex, paperlink, pyrun, scholar, scout, updates
    since = dt.date(2020, 1, 1)
    return [
        ("scholar._get", lambda: scholar._get("https://api.semanticscholar.org/graph/v1/paper/x")),
        ("scholar.s2_paper", lambda: scholar.s2_paper("DOI:10.1/x")),
        ("scholar.references", lambda: scholar.references("DOI:10.1/x")),
        ("scholar.recommend_for_papers", lambda: scholar.recommend_for_papers(["DOI:10.1/x"])),
        ("citations._fetch", lambda: citations._fetch("DOI:10.1/x")),
        ("scout.lookup_work", lambda: scout.lookup_work(doi="10.1/x")),
        ("scout.search_openalex", lambda: scout.search_openalex("hall thruster", since)),
        ("scout.search_arxiv", lambda: scout.search_arxiv("hall thruster", since)),
        ("openalex._get", lambda: openalex._get("/works/doi:10.1/x")),
        ("acquire._unpaywall", lambda: acquire._unpaywall("10.1/x", "a@b.org")),
        ("acquire._download", lambda: acquire._download("https://example.org/a.pdf", 1 << 20)),
        ("deepsearch.read", lambda: _deep_read(deepsearch)),
        ("metadata.Resolver.http", lambda: metadata.Resolver().http("https://api.crossref.org/works/10.1/x")),
        ("paperlink._page", lambda: paperlink._page("https://journals.aps.org/pre/abstract/x")),
        ("updates.fetch", updates.fetch),
        ("updates.fetch_version", lambda: updates.fetch_version("9.0.0")),
        ("updates._download", lambda: updates._download("https://github.com/x/y.whl", tmp_path / "y.whl")),
        ("pyrun._fetch", lambda: pyrun._fetch("https://cdn.jsdelivr.net/x", tmp_path / "x.bin", "0" * 64)),
    ]


def _deep_read(deepsearch):
    from research_brain import freecopy
    fn = next(v for k, v in vars(deepsearch).items() if callable(v) and getattr(v, "__code__", None)
              and "download_pdf" in v.__code__.co_names)
    orig = freecopy.find
    freecopy.find = lambda p, email="", sources=None: {"url": "https://example.org/free.pdf"}
    try:
        return fn({"title": "A paper", "doi": "10.1/x"}, None) if fn.__code__.co_argcount >= 2 else fn({"title": "A paper"})
    finally:
        freecopy.find = orig


def test_with_offline_on_no_caller_reaches_the_network(net, monkeypatch, tmp_path):
    from research_brain import acquire, metadata, netgate, updates
    # first: the callers really do go out when Offline is off (so the test would notice a missing gate)
    assert netgate.allowed() and metadata.enabled()
    reached = 0
    for name, call in _callers(tmp_path):
        before = len(net.calls)
        try:
            call()
        except BaseException:
            pass
        reached += len(net.calls) > before
        assert len(net.calls) > before, f"{name} made no request with Offline off: the test proves nothing for it"
    assert reached == len(_callers(tmp_path))

    # Offline on, from Settings
    assert netgate.set_offline(True)["offline"] is True
    net.calls.clear()
    for name, call in _callers(tmp_path):
        try:
            call()
        except AssertionError:
            raise
        except Exception as e:  # each says so in its own error type
            assert "reached the network" not in str(e)
        assert net.calls == [], f"{name} sent a request with Offline on: {net.calls}"
    assert not metadata.enabled() and not acquire.enabled() and not updates.enabled() and not netgate.lookups_on()
    with pytest.raises(netgate.Offline) as e:
        netgate.check("a test")
    assert "Offline is on" in str(e.value)

    # off again: requests go out again (the switch is read from settings.json, not remembered)
    assert netgate.set_offline(False)["offline"] is False
    with pytest.raises(BaseException):
        _callers(tmp_path)[0][1]()
    assert net.calls

    # RB_OFFLINE=1 wins over the setting, and Settings shows it can't be changed there
    monkeypatch.setenv("RB_OFFLINE", "1")
    assert netgate.status()["offline"] and netgate.status()["env"] and not netgate.allowed()


def test_with_offline_on_no_host_name_is_looked_up(srv, client, net, monkeypatch):
    """Finding a host's address is a request too (to the DNS server): a link to import and a page for the local
    translation server are not resolved with Offline on, and are with it off."""
    from research_brain import metadata, urlfetch
    asked: list[str] = []
    monkeypatch.setattr(urlfetch, "resolve", lambda host: asked.append(host) or ["93.184.216.34"])
    monkeypatch.setattr(urlfetch, "fetch_local", net("urlfetch.fetch_local"))

    def both():
        asked.clear()
        r = None
        for call in (lambda: client.post("/api/import/url", json={"url": "https://papers.example.org/a.pdf"}),
                     lambda: metadata.Resolver(ts_port=1969).resolve(url="https://pages.example.org/a")):
            try:
                got = call()
                r = r or got
            except AssertionError:  # the request after the lookup, with Offline off
                pass
        return r, sorted(set(asked))

    assert both()[1] == ["pages.example.org", "papers.example.org"]
    client.put("/api/offline", json={"on": True})
    net.calls.clear()
    r, looked_up = both()
    assert r.status_code == 503 and looked_up == [] and net.calls == []


def test_rb_metadata_0_still_turns_lookups_off_but_is_not_offline(monkeypatch, tmp_path):
    from research_brain import metadata, netgate
    monkeypatch.setenv("RB_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.delenv("RB_OFFLINE", raising=False)
    monkeypatch.setenv("RB_METADATA", "0")
    assert not metadata.enabled() and not netgate.lookups_on() and netgate.allowed() and not netgate.offline()


def test_rb_metadata_0_turns_off_the_paper_lookups_and_nothing_else(net, srv, monkeypatch):
    """No Semantic Scholar, arXiv, Crossref, OpenAlex or Unpaywall request leaves; update checks and the AI's names for
    regions have switches of their own (RB_UPDATE_CHECK, RB_REGION_AI)."""
    from research_brain import acquire, openalex, scholar, updates
    monkeypatch.setenv("RB_METADATA", "0")
    for call in (lambda: scholar.lookup("10.1103/PhysRevLett.1.1"), lambda: scholar.lookup("Sheath formation at a wall"),
                 lambda: scholar.references("DOI:10.1/x"), lambda: scholar.discover("DOI:10.1/x"),
                 lambda: scholar.recommend_for_papers(["DOI:10.1/x"]), lambda: openalex._get("/works/doi:10.1/x")):
        try:
            call()
        except (scholar.ScholarError, openalex.OpenAlexError) as e:
            assert "turned off" in str(e) and "Offline" not in str(e)
    assert acquire._unpaywall("10.1/x", "a@b.org") is None
    assert net.calls == []
    assert updates.enabled()
    monkeypatch.setenv("RB_UPDATE_CHECK", "0")
    assert not updates.enabled()

    # the AI's names for regions: asked for, unless their own switch or Offline is on
    ids = [srv.store.create({"type": "paper", "title": t}) for t in ("Krypton cross sections", "Xenon cross sections")]
    by_id = {n["id"]: n for n in ids}

    def named(**env):
        for k, v in {"RB_REGION_AI": "1", "RB_OFFLINE": "0", **env}.items():
            monkeypatch.setenv(k, v)
        namer, asked = srv._RegionNamer(), []
        namer._run = lambda todo, by_id: asked.append(len(todo))
        namer.maybe([{"id": 0, "label": "cross sections", "size": 2, "name_source": "auto"}], {0: list(by_id)}, by_id)
        for t in threading.enumerate():
            if t.name == "rb-region-names":
                t.join(10)
        return asked == [1]
    assert named() and not named(RB_REGION_AI="0") and not named(RB_OFFLINE="1")


def test_offline_setting_over_http_and_the_endpoints_it_stops(srv, client, net):
    """PUT /api/offline; importing a PDF from a link, a region's recommendations and a paper lookup then send nothing."""
    s = client.get("/api/offline").json()
    assert s["offline"] is False and s["covers"] and "AI" in s["not_covered"]
    assert client.put("/api/offline", json={"on": True}).json()["offline"] is True
    assert json.loads((srv.paths.settings_path() if hasattr(srv, "paths") else _settings()).read_text())["offline"] is True

    r = client.post("/api/import/url", json={"url": "https://example.org/paper.pdf"})
    assert r.status_code == 503 and "Offline is on" in r.json()["detail"]

    from research_brain import topics
    a = client.post("/api/notes", json={"type": "paper", "title": "Hall thruster plume", "doi": "10.1/a"}).json()["id"]
    b = client.post("/api/notes", json={"type": "paper", "title": "Hall thruster erosion", "doi": "10.1/b"}).json()["id"]
    t = topics.create_topic(srv.store, "Thrusters")
    topics.add_notes(srv.store, t["slug"], [a, b])
    res = topics.compute_recs(srv.store, srv.index(), srv.embedder if hasattr(srv, "embedder") else None, t["slug"])
    assert res["items"] == [] and net.calls == []

    r = client.post("/api/import/lookup", json={"query": "10.1103/PhysRevE.1.1"})
    assert r.status_code >= 400 and net.calls == []
    assert client.put("/api/offline", json={"on": False}).json()["offline"] is False


def _settings():
    from research_brain import paths
    return paths.settings_path()


# ---------------------------------------------------------------- 5. uploads go to disk
class _Upload:
    """An upload of `total` bytes handed out in pieces, like Starlette's UploadFile."""

    def __init__(self, total: int, filename: str = "big.zip"):
        self.left, self.filename, self.asked = total, filename, []

    async def read(self, n: int = -1) -> bytes:
        self.asked.append(n)
        take = min(self.left, n if n > 0 else self.left)
        self.left -= take
        return b"\0" * take


def test_an_upload_is_written_to_disk_piece_by_piece_and_the_limit_holds(monkeypatch, tmp_path):
    from fastapi import HTTPException

    from research_brain import uploads
    total = 48 << 20
    up = _Upload(total)
    tracemalloc.start()
    try:
        path = asyncio.run(uploads.spool(up, 64 << 20))
        _, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    try:
        assert path.stat().st_size == total
        assert peak < 8 << 20, f"{peak >> 20} MB held in memory for a {total >> 20} MB upload"
        assert up.asked and max(up.asked) == uploads.CHUNK and -1 not in up.asked  # never "read it all"
    finally:
        uploads.remove(path)
    assert not path.parent.exists()

    # past the limit: 413 as before, reading stops there, and nothing is left on disk. (A temporary folder of this
    # test's own: the shared one also holds the uploads of whatever other test runs at the same moment.)
    import tempfile
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    up = _Upload(40 << 20, "notes.zip")
    with pytest.raises(HTTPException) as e:
        asyncio.run(uploads.spool(up, 5 << 20))
    assert e.value.status_code == 413 and "notes.zip is larger than 5 MB" in e.value.detail
    assert up.left >= (40 - 7) << 20
    assert os.listdir(tmp_path) == []


def test_a_pdf_import_that_fails_midway_leaves_no_temporary_folder(client, srv, monkeypatch, tmp_path):
    """The upload is spooled to a folder of its own before the paper is looked up and stored. Whatever goes wrong
    after that (here the lookup blows up), the folder is removed."""
    import tempfile
    spool = tmp_path / "spool"
    spool.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(spool))

    def boom(*a, **k):
        raise RuntimeError("the lookup broke")
    monkeypatch.setattr(srv.scholar, "lookup", boom)
    import io

    from reportlab.pdfgen import canvas
    buf = io.BytesIO()
    c = canvas.Canvas(buf)
    c.drawString(72, 720, "A paper whose import fails midway")
    c.drawString(72, 700, "Its text is long enough to be read as a paper with a title and a body.")
    c.save()
    pdf = buf.getvalue()
    try:
        r = client.post("/api/import/pdf", files={"file": ("p.pdf", pdf, "application/pdf")})
        assert r.status_code >= 500
    except RuntimeError:
        pass  # the test client hands the server's own error on
    assert [d for d in os.listdir(spool) if d.startswith("rb_upload_")] == []
    monkeypatch.undo()
    monkeypatch.setattr(tempfile, "tempdir", str(spool))
    r = client.post("/api/import/pdf?quick=1", files={"file": ("p.pdf", pdf, "application/pdf")})   # and when it works
    assert r.status_code == 201, r.text
    assert [d for d in os.listdir(spool) if d.startswith("rb_upload_")] == []


def test_notes_are_imported_from_an_uploaded_zip_read_from_disk(client, srv, monkeypatch):
    from research_brain import noteimport
    seen = []
    real = noteimport.notes_from_file
    monkeypatch.setattr(noteimport, "notes_from_file", lambda name, data: seen.append(data) or real(name, data))
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("vault/One.md", "# One\n\nfirst note")
        z.writestr("vault/Two.txt", "second note")
        z.writestr("vault/skip.bin", "x")
    r = client.post("/api/import/notes", files=[("files", ("vault.zip", buf.getvalue(), "application/zip")),
                                                ("files", ("Three.md", b"third note", "text/markdown"))])
    assert r.status_code == 201, r.text
    assert sorted(n["title"] for n in r.json()["created"]) == ["One", "Three", "Two"]
    assert seen and all(not isinstance(d, (bytes, bytearray)) for d in seen)   # paths, not the bytes
    assert all(not os.path.exists(str(d)) for d in seen)                        # and removed afterwards
    assert not hasattr(srv, "_read_upload")

    # a single file over the size a note may have is skipped without being read; the upload limit still answers 413
    monkeypatch.setattr(noteimport, "MAX_FILE", 10)
    r = client.post("/api/import/notes", files=[("files", ("Long.md", b"x" * 50, "text/markdown"))])
    assert r.status_code in (201, 400) and "Long" not in json.dumps(r.json().get("created", []))
    monkeypatch.setattr(srv, "MAX_NOTE_UPLOAD", 1 << 20)
    r = client.post("/api/import/notes", files=[("files", ("huge.zip", b"0" * (2 << 20), "application/zip"))])
    assert r.status_code == 413 and "larger than 1 MB" in r.json()["detail"]


# ---------------------------------------------------------------- 6. findings wait for approval
TEXT = "Krypton line ratios gave an electron temperature of 4.2 eV near the plume."


def test_a_proposed_finding_is_not_in_memory_until_you_keep_it(tmp_path):
    from research_brain import memory as M
    mem = M.Memory(tmp_path / "memory", note_exists=lambda i: i in ("kr-cr-2021", "bohm-2009"), page_count=lambda i: 9)
    mem.ensure_layout()
    e = mem.propose(TEXT, ["[[kr-cr-2021]] p. 7"])
    assert e["id"].startswith("p-") and e["sources"] == [{"id": "kr-cr-2021", "page": 7}]
    assert mem.findings()[0] == [] and TEXT not in mem.read("findings.md")
    assert mem.search("krypton temperature") == []                       # not searched, so never sent to the AI
    assert [p["text"] for p in mem.pending()] == [TEXT]
    with pytest.raises(M.MemoryError):                                    # the same checks as a saved finding
        mem.propose("def f(x): return x", ["bohm-2009"])
    with pytest.raises(M.MemoryError):
        mem.propose(TEXT, ["no-such-note"])
    with pytest.raises(M.MemoryError):                                    # already waiting
        mem.propose(TEXT, ["bohm-2009"])

    other = mem.propose("The Bohm speed for krypton at 4 eV is about 2.1 km/s.", ["bohm-2009"])
    mem.discard(other["id"])
    assert [p["id"] for p in mem.pending()] == [e["id"]] and "Bohm speed" not in mem.read("findings.md")
    with pytest.raises(KeyError):
        mem.discard(other["id"])

    kept = mem.accept(e["id"])
    assert kept["id"].startswith("f-") and kept["sources"] == [{"id": "kr-cr-2021", "page": 7}]
    assert mem.pending() == [] and [x["text"] for x in mem.findings()[0]] == [TEXT]
    assert mem.search("krypton temperature")[0]["where"] == "finding"
    with pytest.raises(KeyError):
        mem.accept(e["id"])
    with pytest.raises(M.MemoryError):                                    # already kept: not proposed again
        mem.propose(TEXT, ["bohm-2009"])


def test_the_ai_tool_proposes_and_the_api_keeps_or_discards(client, srv):
    nid = client.post("/api/notes", json={"type": "paper", "title": "Krypton collisional radiative model",
                                           "abstract": "Line ratios."}).json()["id"]
    run = srv.agent_mod.open_run("q")
    out = srv.agent_tools.call("remember", {"text": TEXT, "sources": [nid]}, run)
    assert out.startswith("Saved finding p-") and "approval" in out
    assert client.get("/api/memory").json()["findings"] == []            # not kept yet
    assert "4.2 eV" not in srv.agent_tools.call("memory_search", {"query": "krypton temperature"}, run)

    waiting = client.get("/api/memory/pending").json()["pending"]
    assert len(waiting) == 1 and waiting[0]["text"] == TEXT
    assert waiting[0]["sources"] == [{"id": nid, "page": None, "title": "Krypton collisional radiative model", "exists": True}]

    second = srv.agent_tools.call("remember", {"text": "The Bohm speed for krypton at 4 eV is about 2.1 km/s.", "sources": [nid]}, run)
    pid2 = second.split()[2]
    assert client.delete(f"/api/memory/pending/{pid2}").json() == {"ok": True}
    assert client.delete(f"/api/memory/pending/{pid2}").status_code == 404

    r = client.post(f"/api/memory/pending/{waiting[0]['id']}/accept", json={})
    assert r.status_code == 200 and r.json()["text"] == TEXT and r.json()["sources"][0]["title"].startswith("Krypton")
    assert [f["text"] for f in client.get("/api/memory").json()["findings"]] == [TEXT]
    assert client.get("/api/memory/pending").json()["pending"] == []
    assert "4.2 eV" in srv.agent_tools.call("memory_search", {"query": "krypton temperature"}, run)
    assert client.post("/api/memory/pending/p-0000000000/accept", json={}).status_code == 404


# ---------------------------------------------------------------- reading a linked PDF, and very long properties
def test_details_found_while_a_linked_pdf_is_read_are_kept(srv, tmp_path, monkeypatch):
    """The text of a linked PDF is being written when a lookup finishes and saves the paper's title and authors: both
    stay, whichever is first."""
    import threading
    folder = tmp_path / "Papers"
    folder.mkdir()
    pdf = folder / "scan.pdf"
    pdf.write_bytes(b"%PDF-1.4 stand-in")
    fid = srv.store.links.add_folder(folder, {})["id"]
    monkeypatch.setattr(srv, "extract", lambda path, info=None: ("[[page 1]]\nSome text of the paper", ""))
    monkeypatch.setattr(srv, "_resolve_meta", lambda *a, **k: None)
    monkeypatch.setattr(srv.details_mod, "later", lambda nid: None)
    real, lookups = srv.store.write_text, []

    def write_text(nid, text, note=None):  # the lookup answers right here, between the read of the note and its save
        t = threading.Thread(target=lambda: srv.store.update(nid, {"title": "Looked up", "authors": ["Ada Physicist"]}))
        t.start()
        t.join(0.5)
        lookups.append(t)
        return real(nid, text, note=note)
    monkeypatch.setattr(srv.store, "write_text", write_text)
    nid, how, _ = srv._import_linked(pdf, fid, "scan.pdf", pdf.stat().st_size)
    for t in lookups:
        t.join(10)
    assert how == "added" and len(lookups) == 1
    n = srv.store.get(nid)
    assert n["title"] == "Looked up" and n["authors"] == ["Ada Physicist"] and n["source"] == "pdf"

    lookups.clear()
    srv.store.update(nid, {"title": "scan", "authors": []})
    assert srv._read_pdf_now(nid)
    for t in lookups:
        t.join(10)
    assert lookups and srv.store.get(nid)["title"] == "Looked up"


def test_properties_too_large_to_read_back_are_not_saved(client, srv):
    """A note whose properties pass the reader's limit could be saved and then never opened: the save is refused, the
    note stays as it was, and the reason is said."""
    n = srv.store.create({"type": "note", "title": "Long", "body": "mine"})
    r = client.put(f"/api/notes/{n['id']}", json={"summary": "x" * 1_300_000})
    assert r.status_code == 409 and "larger than 1 MB" in r.text
    kept = srv.store.get(n["id"])
    assert kept["body"] == "mine" and not kept.get("summary")
    assert client.put(f"/api/notes/{n['id']}", json={"summary": "x" * 900_000}).status_code == 200
    assert len(srv.store.get(n["id"])["summary"]) == 900_000


# ---------------------------------------------------------------- a file that is there and can't be opened just now
@pytest.fixture()
def held(srv, monkeypatch):
    """held(name): files of that name can't be read, as a cloud folder's before it has them or one a program holds."""
    names, real = set(), srv.fsio._read_once

    def read(path, encoding="utf-8"):
        if Path(path).name in names:
            raise OSError(errno.ETIMEDOUT, "Operation timed out", str(path))
        return real(path, encoding)
    monkeypatch.setattr(srv.fsio, "_read_once", read)
    return names




@pytest.mark.parametrize("name", ["library.json", "ui.json", "engagement.json", "not-duplicates", "style.json", "ai-links.json"])
def test_what_is_in_a_file_that_cannot_be_read_just_now_is_not_replaced(client, srv, held, name):
    """It counted as an empty one, and the next save wrote that over everything in it."""
    from research_brain import connect_api, duplicates, slides
    s = srv.store
    chat = lambda w: client.put("/api/chats/library", json={"messages": [{"role": "user", "content": w}, {"role": "assistant", "content": "a"}]})
    save = {"library.json": chat,
            "ui.json": lambda w: client.put("/api/ui-state", json={"state": {w: 1}}),
            "engagement.json": lambda w: s.save_json("engagement.json", {**s.load_json("engagement.json"), w: 1}),
            "not-duplicates": lambda w: duplicates.not_same(s, w, "b"),
            "ai-links.json": lambda w: connect_api._save_cache({**connect_api._load_cache(), w: {"v": 1}}),
            "style.json": lambda w: slides.save_style({"footer": w})}[name]
    save("first")
    f = {"library.json": lambda: s.root / "state" / "chats" / "library.json", "ui.json": lambda: s.root / "state" / "ui.json",
         "engagement.json": lambda: s._json_path("engagement.json"), "not-duplicates": lambda: duplicates._path(s),
         "ai-links.json": lambda: s.index_dir / connect_api.CACHE,
         "style.json": lambda: slides.style_dir() / "style.json"}[name]()
    before = f.read_bytes()
    assert b"first" in before
    held.add(f.name)
    try:
        r = save("second")
    except OSError:
        pass
    else:
        assert not hasattr(r, "status_code") or r.status_code == 503 and "can't be opened just now" in r.json()["detail"]
    assert f.read_bytes() == before
    held.clear()
    save("third")
    assert b"third" in f.read_bytes()


def test_a_library_that_is_read_only_can_be_read_and_says_so_when_something_is_saved(client, srv, monkeypatch):
    """A read-only folder was "Internal Server Error"."""
    n = client.post("/api/notes", json={"type": "note", "title": "Plan", "body": "old"}).json()

    def refused(src, dst, *a, **kw):
        raise PermissionError(errno.EROFS, "Read-only file system", str(dst))
    monkeypatch.setattr(srv.fsio, "replace", refused)
    r = client.put(f"/api/notes/{n['id']}", json={"body": "new"})
    assert r.status_code == 503 and "may not write in" in r.json()["detail"] and "still in the window" in r.json()["detail"]
    for r in (client.delete(f"/api/notes/{n['id']}"), client.post("/api/topics", json={"name": "Lab"})):  # nothing was typed
        assert r.status_code == 503 and "may not write in" in r.json()["detail"] and "window" not in r.json()["detail"]
    assert client.get(f"/api/notes/{n['id']}").json()["body"] == "old"


def test_a_summary_given_up_for_another_window_s_can_be_seen_and_brought_back(client, srv):
    """The file that is kept had it, but the list of versions showed and restored the text only."""
    nid = client.post("/api/notes", json={"type": "paper", "title": "Sheaths", "body": "same text", "summary": "first"}).json()["id"]
    client.put(f"/api/notes/{nid}", json={"summary": "theirs"})
    vid = client.post(f"/api/notes/{nid}/versions", json={"fields": {"summary": "mine, an hour of work"}}).json()["id"]
    v = client.get(f"/api/notes/{nid}/versions").json()["versions"][0]
    assert v["id"] == vid and v["preview"] == "mine, an hour of work"
    assert client.get(f"/api/notes/{nid}/versions/{vid}").json()["other"] == {"summary": "mine, an hour of work"}
    n = client.post(f"/api/notes/{nid}/versions/{vid}/restore").json()
    assert n["summary"] == "mine, an hour of work" and n["body"] == "same text"
    back = next(v for v in client.get(f"/api/notes/{nid}/versions").json()["versions"] if v["why"] == "Before a restore")
    assert client.post(f"/api/notes/{nid}/versions/{back['id']}/restore").json()["summary"] == "theirs"


@pytest.mark.parametrize("change", ["words written on the laptop", None])
def test_what_a_sync_program_writes_between_the_read_and_the_write_is_kept(client, srv, monkeypatch, change):
    """It was replaced, and a version of it was kept only when the last one was more than five minutes old."""
    s = srv.store
    nid = client.post("/api/notes", json={"type": "note", "title": "Plan", "body": "one"}).json()["id"]
    client.put(f"/api/notes/{nid}", json={"body": "two"})  # (keeps a version, so the next one is not due)
    target, path = s.layout.target, s.note_path(nid)

    def meanwhile(note, current=None):
        if change:
            path.write_text(path.read_text(encoding="utf-8").replace("two", change), encoding="utf-8")
        return target(note, current)
    monkeypatch.setattr(s.layout, "target", meanwhile)
    assert client.put(f"/api/notes/{nid}", json={"body": "three"}).json()["body"].strip() == "three"
    kept = [v["preview"] for v in client.get(f"/api/notes/{nid}/versions").json()["versions"]]
    assert kept == ([change] if change else []) + ["one"]
    assert any("under Versions" in x for x in s.notices) == bool(change)


def test_a_library_on_a_disk_that_cannot_be_written_opens_as_it_is(tmp_path, monkeypatch):
    """Also when not even the lock of its upgrade can be made (a read-only drive, not only a folder without the right)."""
    import errno

    from research_brain import migrate
    migrate.run(tmp_path / "vault")

    def refuse(self):
        raise OSError(errno.EROFS, "Read-only file system", str(self.path))
    monkeypatch.setattr(migrate._Lock, "__enter__", refuse)
    assert migrate.run(tmp_path / "vault")["applied"] == []
    with pytest.raises(OSError):
        migrate.run(tmp_path / "new")
