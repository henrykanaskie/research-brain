"""A file that is there and can't be opened just now (a cloud folder that has not downloaded it, another program holding
it) is not a missing one and not an empty one: nothing leaves for a permission that can't be read, the app never opens
another library, and what was in the file is still there afterwards."""
from __future__ import annotations

import errno
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from rb_app import load_server

QUESTION = {"question": "What is the zyzzyva coefficient of the thruster?", "scope": "library",
            "messages": [{"role": "user", "content": "What is the zyzzyva coefficient of the thruster?"}]}


@pytest.fixture()
def srv(monkeypatch, tmp_path):
    monkeypatch.setenv("RB_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.delenv("RB_OFFLINE", raising=False)
    return load_server(monkeypatch, tmp_path, RB_MEMORY_WATCH="0", RB_WATCH="0")


@pytest.fixture()
def client(srv):
    with TestClient(srv.app) as c:
        yield c


@pytest.fixture()
def held(srv, monkeypatch):
    """held.add(name): files of that name can't be opened until it is taken out again."""
    from research_brain import fsio, layout
    names, real, real_id = set(), fsio._read_once, layout.read_id

    def refuse(path):
        if Path(path).name in names:
            raise OSError(errno.ETIMEDOUT, "Operation timed out", str(path))

    def read(path, encoding="utf-8"):
        refuse(path)
        return real(path, encoding)

    def read_id(path):
        refuse(path)
        return real_id(path)
    monkeypatch.setattr(fsio, "_read_once", read)
    monkeypatch.setattr(layout, "read_id", read_id)
    return names


def notices(client):
    return " ".join(client.get("/api/status").json()["notices"])


# ---------------------------------------------------------------- permissions
def test_while_the_permissions_cannot_be_read_everything_is_private(client, srv, held, monkeypatch):
    """They counted as the defaults for as long as the app ran: papers went to the AI though they were set private."""
    privacy = srv.privacy
    monkeypatch.setattr(privacy, "RECHECK_SECONDS", 0.0)
    paper = client.post("/api/notes", json={"type": "paper", "title": "Secret thruster draft",
                                            "body": "The zyzzyva coefficient is 42."}).json()["id"]
    mine = {"private_by_default": ["note", "question", "fragment", "paper"], "web_search": False}
    client.put("/api/privacy/settings", json=mine)
    held.add("privacy.json")
    privacy.configure(srv.store)  # a start
    assert privacy.is_private_id(paper) and paper in privacy.private_ids()
    assert not privacy.settings()["web_search"] and not privacy.settings()["private_ok_for_local_ai"]
    with pytest.raises(privacy.PrivacyError, match="can't open privacy.json"):
        privacy.guard_prompt("What is a plasma?", None)
    said = notices(client)
    assert "can't open privacy.json" in said and "everything counts as private" in said
    r = client.put("/api/privacy/settings", json={"web_search": True})
    assert r.status_code == 503 and "privacy.json can't be opened just now" in r.json()["detail"]
    held.clear()
    now = client.get("/api/privacy").json()
    assert now["on_hold"] == "" and set(now["settings"]["private_by_default"]) == set(mine["private_by_default"])
    assert "privacy.json" not in notices(client) and privacy.is_private_id(paper)
    r = client.put("/api/privacy/settings", json={"private_by_default": ["note"]})  # saved again, without a new start
    assert r.status_code == 200 and not privacy.is_private_id(paper)
    assert not json.loads((srv.store.root / "state" / "privacy.json").read_text(encoding="utf-8"))["web_search"]


def test_damaged_permissions_do_not_become_the_open_defaults(client, srv):
    privacy = srv.privacy
    f = srv.store.root / "state" / "privacy.json"
    f.write_text('{"private_by_default": ["pap', encoding="utf-8")
    privacy.configure(srv.store)
    assert privacy.settings()["private_by_default"] == sorted(privacy.KNOWN_KINDS) and not privacy.settings()["web_search"]
    assert "were damaged" in notices(client) and list(f.parent.glob("privacy.json.corrupt-*"))
    privacy.configure(srv.store)  # and at the next start
    assert "paper" in privacy.settings()["private_by_default"]


def test_damaged_permissions_that_arrive_while_they_are_looked_for_are_not_the_open_defaults(client, srv, monkeypatch):
    """A sync program puts them there between the look whether there are any and the reading."""
    from research_brain import fsio
    privacy, real, came = srv.privacy, fsio.load_json, []
    f = srv.store.root / "state" / "privacy.json"
    assert not f.exists()  # a new library

    def arrives(p, *a):
        if p == f and not came:
            came.append(1)
            f.write_text('{"private_by_default": ["pap', encoding="utf-8")
        return real(p, *a)
    monkeypatch.setattr(fsio, "load_json", arrives)
    privacy.configure(srv.store)
    assert privacy.settings()["private_by_default"] == sorted(privacy.KNOWN_KINDS) and came
    assert "were damaged" in notices(client)


def test_permissions_that_are_gone_hold_everything_until_they_are_back_or_chosen_again(client, srv, monkeypatch):
    """At a start without the file the open defaults held, and the file was not read when it was back."""
    privacy = srv.privacy
    monkeypatch.setattr(privacy, "RECHECK_SECONDS", 0.0)
    f = srv.store.root / "state" / "privacy.json"
    privacy.guard_prompt("What is a plasma?", None)  # a new library, which never had any
    assert not f.exists() and "permissions" not in notices(client)
    paper = client.post("/api/notes", json={"type": "paper", "title": "Secret thruster draft"}).json()["id"]
    client.put("/api/privacy/settings", json={"private_by_default": ["paper"], "web_search": True})
    mine = f.read_bytes()
    f.unlink()
    privacy.configure(srv.store)  # a start
    assert privacy.is_private_id(paper) and not privacy.settings()["web_search"] and "privacy.json is missing" in notices(client)
    with pytest.raises(privacy.PrivacyError, match="privacy.json is missing"):
        privacy.guard_prompt("What is a plasma?", None)
    f.write_bytes(mine)
    assert privacy.settings()["web_search"] and "permissions" not in notices(client)
    privacy.guard_prompt("What is a plasma?", None)
    f.unlink()
    privacy.configure(srv.store)
    client.put("/api/privacy/settings", json={"private_by_default": ["note"]})
    assert "permissions" not in notices(client) and not privacy.is_private_id(paper) and not privacy.settings()["web_search"]
    privacy.guard_prompt("What is a plasma?", None)
    f.unlink()  # while the app runs: what you had is still known, and stays
    client.put("/api/privacy/settings", json={"web_search": True})
    assert json.loads(f.read_text())["private_by_default"] == ["note"]


def test_damaged_permissions_on_a_full_disk_do_not_become_the_open_defaults(client, srv, monkeypatch):
    from research_brain import fsio
    privacy = srv.privacy
    monkeypatch.setattr(privacy, "RECHECK_SECONDS", 0.0)
    f = srv.store.root / "state" / "privacy.json"
    f.write_text('{"private_by_default": ["pap', encoding="utf-8")
    with monkeypatch.context() as m:
        def full(path, data, tmp=None):
            raise OSError(errno.ENOSPC, "No space left on device", str(path))
        m.setattr(fsio, "write_atomic", full)
        privacy.configure(srv.store)
        for _ in range(3):
            assert privacy.settings()["private_by_default"] == sorted(privacy.KNOWN_KINDS) and privacy.on_hold()
    assert privacy.on_hold() and not f.exists()  # and with room again: until you choose
    client.put("/api/privacy/settings", json={"private_by_default": ["note"]})
    assert not privacy.on_hold() and privacy.settings()["private_by_default"] == ["note"]


def test_the_permissions_of_a_library_to_import_are_read_or_the_import_stops(srv, held, tmp_path):
    from research_brain import privacy
    (tmp_path / "privacy.json").write_text(json.dumps({"private_ok_for_local_ai": True}), encoding="utf-8")
    held.add("privacy.json")
    for read in (privacy.settings_in, privacy.confirm_again):
        with pytest.raises(OSError):
            read(tmp_path)


def test_idea_cards_that_cannot_be_read_hold_what_goes_to_the_ai(client, srv, held, monkeypatch):
    """A private card's words were not looked for in what is sent while its file could not be read."""
    monkeypatch.setattr(srv.privacy, "RECHECK_SECONDS", 0.0)
    paper = client.post("/api/notes", json={"type": "paper", "title": "Sheaths"}).json()["id"]
    card = client.post(f"/api/papers/{paper}/cards", json={"kind": "claim", "text": "The magnetic nozzle could be segmented in nine rings"}).json()
    assert card.get("id"), card
    held.add(f"{paper}.json")
    srv.privacy.configure(srv.store)
    with pytest.raises(srv.privacy.PrivacyError):
        srv.privacy.guard_prompt("What is a plasma?", None)
    held.clear()
    srv.privacy.guard_prompt("What is a plasma?", None)


@pytest.mark.parametrize("left", ['{"paper": "x", "cards": [{"id": "c_1', "", "{}", "\0\0\0\0"])
def test_damaged_idea_cards_are_said_to_be_so_and_hold_what_goes_to_the_ai(client, srv, monkeypatch, left):
    """The paper looked as if it had no cards, and the words of a private one went along in what is sent."""
    monkeypatch.setattr(srv.privacy, "RECHECK_SECONDS", 0.0)
    paper = client.post("/api/notes", json={"type": "paper", "title": "Sheaths"}).json()["id"]
    client.post(f"/api/papers/{paper}/cards", json={"kind": "claim", "text": "A segmented nozzle", "private": True})
    f = srv.store.root / "cards" / f"{paper}.json"
    whole = f.read_bytes()
    f.write_text(left, encoding="utf-8")
    with pytest.raises(srv.privacy.PrivacyError, match="idea cards is damaged"):
        srv.privacy.guard_prompt("What is a plasma?", None)
    assert "idea cards is damaged" in notices(client)
    assert str(f) in client.get(f"/api/papers/{paper}/cards").json()["unreadable"]
    assert client.post(f"/api/papers/{paper}/cards", json={"kind": "claim", "text": "Another"}).status_code >= 400
    assert f.read_text(encoding="utf-8") == left
    f.write_bytes(whole)
    srv.privacy.guard_prompt("What is a plasma?", None)
    assert "idea cards" not in notices(client) and not client.get(f"/api/papers/{paper}/cards").json()["unreadable"]


# ---------------------------------------------------------------- regions
def _region(client, srv):
    ids = [client.post("/api/notes", json={"type": "paper", "title": t}).json()["id"] for t in ("Sheaths", "Nozzles")]
    slug = client.post("/api/topics", json={"name": "Plasma walls", "members": ids}).json()["slug"]
    f = srv.store.docs / "Topics" / f"{slug}.md"
    assert [t["count"] for t in client.get("/api/topics").json()] == [2] and "region" not in notices(client)
    return slug, f


def test_a_region_that_cannot_be_opened_is_said_to_be_so_and_no_second_one_of_its_name_is_made(client, srv, held):
    slug, f = _region(client, srv)
    held.add(f.name)
    assert client.get("/api/topics").json() == []
    assert "“Plasma walls” can't be opened just now" in notices(client)
    r = client.post("/api/topics", json={"name": "plasma walls"})
    assert r.status_code == 503 and [p.name for p in f.parent.glob("*.md")] == [f.name]
    assert client.post("/api/topics", json={"name": "Another"}).status_code < 300
    held.clear()
    assert len(client.get("/api/topics").json()) == 2 and "region" not in notices(client)


@pytest.mark.parametrize("left", [lambda b: b"", lambda b: b"\0" * len(b), lambda b: b[:20], lambda b: b[:-6], lambda b: b[:b.rfind(b"[")]],
                         ids=["emptied", "zeros", "cut", "cut in its list", "cut at the start of a line"])
def test_a_region_whose_file_was_wiped_or_cut_short_is_not_saved_over(client, srv, left):
    """It showed fewer papers, or none, and the next change was saved over what was left."""
    slug, f = _region(client, srv)
    whole = f.read_bytes()
    f.write_bytes(left(whole))
    was = f.read_bytes()
    assert client.get(f"/api/topics/{slug}").json()["unreadable"]
    assert "“Plasma walls” can't be read" in notices(client)
    assert client.patch(f"/api/topics/{slug}", json={"description": "d"}).status_code == 400 and f.read_bytes() == was
    f.write_bytes(whole)
    assert client.patch(f"/api/topics/{slug}", json={"description": "d"}).status_code == 200 and "region" not in notices(client)


def test_a_folder_of_regions_that_is_gone_is_said_to_be_so_and_not_made_anew(client, srv):
    slug, f = _region(client, srv)
    away = f.parent.with_name("Topics.away")
    f.parent.rename(away)
    assert client.get("/api/topics").json() == [] and "Topics, where research brain had notes or regions of yours, is not there" in notices(client)
    r = client.post("/api/topics", json={"name": "Another"})
    assert r.status_code == 503 and "make a new folder of that name" in r.json()["detail"] and not f.parent.exists()
    away.rename(f.parent)
    assert [t["count"] for t in client.get("/api/topics").json()] == [2] and "region" not in notices(client)


# ---------------------------------------------------------------- Offline and the AI you chose
@pytest.mark.parametrize("damaged", [False, True])
def test_offline_holds_while_the_settings_cannot_be_read(client, srv, held, damaged):
    from research_brain import netgate, paths
    f = paths.settings_path()
    paths.save_settings({"offline": True, "agent": "codex"})
    if damaged:
        f.write_text('{"offline": tr', encoding="utf-8")
    else:
        held.add("settings.json")
    netgate._seen = None  # a start
    assert netgate.offline()
    held.clear()
    paths.save_settings({"look": "x"})
    assert netgate.offline()
    if damaged:
        assert "Offline is on until you turn it off" in notices(client)
        return
    paths.save_settings({"offline": None})
    assert not netgate.offline()


def test_no_other_ai_is_asked_while_the_chosen_one_cannot_be_read(srv, held, monkeypatch):
    from research_brain import agents, paths
    monkeypatch.delenv("RB_AGENT", raising=False)
    paths.save_settings({"agent": "ollama"})
    assert agents.active().id == "ollama"
    held.add("settings.json")
    with pytest.raises(agents.AgentError, match="which AI you chose"):
        agents.active()
    held.clear()
    assert agents.active().id == "ollama"


@pytest.mark.parametrize("how", ["damaged", "gone"])
def test_when_the_settings_are_lost_no_ai_is_asked_until_you_choose_one(client, srv, monkeypatch, how):
    """After the next save, or at once when the file was gone, questions went to the first AI found, and Offline was off."""
    from research_brain import agents, netgate, paths
    monkeypatch.delenv("RB_AGENT", raising=False)
    f = paths.settings_path()
    agents.active()  # a first start, without any settings
    assert not f.exists() and not netgate.offline()
    agents.set_active("ollama")
    paths.save_settings({"offline": True})
    mine = f.read_bytes()

    def lose():
        f.write_text('{"agent": "oll', encoding="utf-8") if how == "damaged" else f.unlink()

    def nothing():
        assert netgate.offline()
        with pytest.raises(agents.AgentError, match="which AI you chose"):
            agents.active()
    lose()
    nothing()
    if how == "gone":
        assert "settings.json is missing" in notices(client)
    f.write_bytes(mine)  # back
    assert agents.active().id == "ollama" and "settings" not in notices(client)
    lose()
    for look in ("a", "b"):
        paths.save_settings({"look": look})
        nothing()
    assert "nothing goes to an AI until you choose one" in notices(client)
    agents.set_active("codex")
    assert agents.active().id == "codex" and netgate.offline()


# ---------------------------------------------------------------- the files that say where things are
def _hold(monkeypatch, how, f):
    """The file at `f` damaged, or not to be opened. Returns what makes it well again."""
    from research_brain import fsio
    text = f.read_text(encoding="utf-8")
    if how == "damaged":
        f.write_text(text[: len(text) // 2], encoding="utf-8")
        return lambda: f.write_text(text, encoding="utf-8")
    real = fsio._read_once

    def read(path, encoding="utf-8"):
        if Path(path) == f:
            raise OSError(errno.ETIMEDOUT, "Operation timed out", str(path))
        return real(path, encoding)
    monkeypatch.setattr(fsio, "_read_once", read)
    return lambda: monkeypatch.setattr(fsio, "_read_once", real)


@pytest.mark.parametrize("how", ["held", "damaged"])
@pytest.mark.parametrize("name", ["library.json", "papers.json", "linked.json", "meta.json"])
def test_the_app_does_not_open_a_library_whose_places_cannot_be_read(tmp_path, monkeypatch, name, how):
    """It opened the default folder, with none of your notes in it, and recorded that one as yours for good."""
    monkeypatch.setenv("RB_DATA_DIR", str(tmp_path / "data"))
    from research_brain import launcher, linked, macwindow, migrate, papers, paths
    from research_brain.store import Store
    lib = tmp_path / "vault"
    monkeypatch.setenv("RB_VAULT", str(lib))
    migrate.run(lib, log=lambda m: None)
    docs, pdfs = tmp_path / "My notes", tmp_path / "My PDFs"
    paths.write_json_atomic(lib / "state" / "library.json", {"documents": str(docs)})
    paths.write_json_atomic(lib / "state" / "papers.json", {"folder": str(pdfs)})
    paths.write_json_atomic(lib / "state" / "linked.json", {"folders": [], "files": {}, "ignored": {}})
    s = Store(lib)
    nid = s.create({"type": "paper", "title": "Sheaths", "body": "x"})["id"]
    assert s.pdf_dir == pdfs and docs in s.note_path(nid).parents
    f = lib / "state" / name
    well = _hold(monkeypatch, how, f)
    before = f.read_bytes()
    with pytest.raises((paths.Unreadable, migrate.SchemaError)):
        migrate.run(lib, log=lambda m: None)  # what the server does before it opens anything
    said = launcher.why_not_started()
    assert str(f) in said and "nothing was changed" in said and ("damaged" in said) == (how == "damaged")
    page = launcher.not_started_page(macwindow.LOADING)
    assert "didn't start" in page and str(f) in page and "{more}" not in page
    if name == "library.json":
        with pytest.raises(paths.Unreadable):
            paths.documents_dir(lib)
        with pytest.raises(paths.Unreadable):
            paths.remember_documents_dir(lib, lib)
    if name == "papers.json":
        with pytest.raises(paths.Unreadable):
            papers.folder_for(lib)
        assert papers.online_only(lib) is False
    assert f.read_bytes() == before and not list(f.parent.glob("*.corrupt-*"))
    well()  # the next try
    migrate.run(lib, log=lambda m: None)
    s = Store(lib)
    assert s.pdf_dir == pdfs and [n["title"] for n in s.all()] == ["Sheaths"] and not linked.Links(lib).folders()
    assert "What it said" in launcher.why_not_started()


@pytest.mark.parametrize("how", ["held", "damaged"])
def test_another_profile_is_not_opened_while_the_settings_cannot_be_read(tmp_path, monkeypatch, how):
    from research_brain import launcher, paths, profiles
    monkeypatch.setenv("RB_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.delenv("RB_VAULT", raising=False)
    monkeypatch.delenv("RB_PROFILE", raising=False)
    paths.save_settings({"active_profile": "thesis", "profile_paths": {"thesis": str(tmp_path / "Thesis")}})
    assert paths.resolve().vault == tmp_path / "Thesis"
    well = _hold(monkeypatch, how, paths.settings_path())
    for ask in (paths.resolve, lambda: paths.resolve(profile="thesis"), lambda: profiles.select("thesis")):
        with pytest.raises(paths.Unreadable):
            ask()
    assert "which library is yours" in launcher.why_not_started()
    well()
    assert paths.resolve().vault == tmp_path / "Thesis"


@pytest.mark.parametrize("how", ["held", "damaged"])
def test_linked_folders_stay_as_they_were_while_the_app_runs(srv, tmp_path, monkeypatch, how):
    """Every linked paper had no PDF, and the next change was saved over the list."""
    links = srv.store.links
    for d in ("One", "Two"):
        (tmp_path / d).mkdir()
    links.add_folder(tmp_path / "One", {})
    f = links.path
    well = _hold(monkeypatch, how, f)
    links._stamp = None  # (as when a sync program has written it)
    assert len(links.folders()) == 1
    if how == "held":
        with pytest.raises(OSError):
            links.add_folder(tmp_path / "Two", {})
        assert len(links.folders()) == 1
        well()
    links.add_folder(tmp_path / "Two", {})
    assert len(json.loads(f.read_text(encoding="utf-8"))["folders"]) == 2


# ---------------------------------------------------------------- what the AI remembers
@pytest.mark.parametrize("name", ["about.md", "findings.md", "pending.json"])
def test_what_is_remembered_is_not_replaced_while_it_cannot_be_read(client, srv, held, name):
    """It counted as empty: the next line added was all that was left of it."""
    mem = srv.memory
    s = client.post("/api/notes", json={"type": "paper", "title": "Sheaths"}).json()["id"]
    add = {"about.md": lambda t: client.post("/api/memory/about", json={"text": t}).status_code,
           "findings.md": lambda t: mem.remember(t, [s]), "pending.json": lambda t: mem.propose(t, [s])}[name]
    page = {"about.md": "/api/memory/about", "findings.md": "/api/memory", "pending.json": "/api/memory/pending"}[name]
    add("The first line that was kept here")
    f = mem.root / name
    before = f.read_bytes()
    held.add(name)
    try:
        assert add("The second line that was kept here") == 503
    except OSError:
        pass
    assert f.read_bytes() == before
    r = client.get(page)
    assert r.status_code == 503 and name in r.json()["detail"]
    assert srv._memory_block() == "" and isinstance(mem.search("sheaths"), list)  # an answer goes on without it
    held.clear()
    add("The third line that was kept here")
    text = f.read_text(encoding="utf-8")
    assert "The first line" in text and "The third line" in text


def test_your_own_lines_in_the_memory_file_are_kept(srv):
    """A line written in it by hand went at the next change."""
    mem = srv.memory
    mem.add_about("I study iodine Hall thrusters")
    f = mem.root / "about.md"
    f.write_text(f.read_text(encoding="utf-8") + "My own line, without the prefix\n", encoding="utf-8")
    mem.add_about("I prefer derivations step by step")
    mem.set_about_on(False)
    text = f.read_text(encoding="utf-8")
    assert text.count("My own line, without the prefix") == 1 and len(mem.about()["items"]) == 2


def test_nothing_is_remembered_while_it_is_not_known_what_is_private(srv, monkeypatch):
    def no(*a):
        raise RuntimeError("no index")
    monkeypatch.setattr(srv.privacy, "private_ids", no)
    with pytest.raises(srv.memory_mod.MemoryError, match="can't tell just now"):
        srv.memory.add_about("I study iodine Hall thrusters")


# ---------------------------------------------------------------- a note's own file
def test_a_note_whose_file_cannot_be_opened_stays_with_its_lock(client, srv, held, monkeypatch):
    """It went from the library, and with it its lock and what the check of outgoing text knew of it."""
    monkeypatch.setattr(srv.privacy, "RECHECK_SECONDS", 0.0)
    s = srv.store
    nid = client.post("/api/notes", json={"type": "paper", "title": "Grid erosion", "body": "Secret sputter yields", "private": True}).json()["id"]
    f = s.note_path(nid)
    held.add(f.name)
    f.write_text(f.read_text(encoding="utf-8").replace("Secret", "Very secret"), encoding="utf-8")  # changed elsewhere
    assert [n["title"] for n in s.all()] == ["Grid erosion"] and srv.privacy.is_private_id(nid)
    assert f.name in notices(client)
    held.clear()
    assert "Very secret" in s.all()[0]["body"] and f.name not in notices(client)

    renamed = f.with_name("Another name.md")  # at the next start, renamed meanwhile: which note it is is not known yet
    f.rename(renamed)
    held.add(renamed.name)
    fresh = type(s)(s.root)
    assert [n["id"] for n in fresh.all()] == [nid] and srv.privacy.explicit_flag(fresh.all()[0]) is True
    with pytest.raises(OSError):
        fresh.get(nid)
    assert fresh.new_id("Grid erosion") != nid
    held.clear()
    assert "Very secret" in fresh.get(nid)["body"] and [n["id"] for n in fresh.all()] == [nid]


# ---------------------------------------------------------------- what the app notes for itself, and conversations
@pytest.mark.parametrize("name", ["acquire.json", "access.json", "details-checked.json", "asked"])
def test_what_the_app_noted_stays_while_it_cannot_be_read(client, srv, held, name):
    from research_brain import access, acquire, details
    path = {"acquire.json": acquire._status_path(srv.store), "access.json": access._path(srv.store),
            "details-checked.json": details._checked_path(), "asked": srv._region_namer._asked_path()}[name]
    path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps(["old"] if name == "asked" else {"old": {"state": "x"}}))
    before = path.read_bytes()
    nid = client.post("/api/notes", json={"type": "paper", "title": "New"}).json()["id"]
    note = {"acquire.json": lambda: acquire._record(srv.store, nid, {"state": "y"}),
            "access.json": lambda: access._save(srv.store, nid, {"state": "y"}),
            "details-checked.json": lambda: details._remember(nid),
            "asked": lambda: srv._region_namer._remember([(nid,)])}[name]
    real = Path.read_text
    held.add(path.name)
    with pytest.MonkeyPatch.context() as m:
        def read(self, *a, **k):
            if self.name in held:
                raise OSError(errno.ETIMEDOUT, "Operation timed out", str(self))
            return real(self, *a, **k)
        m.setattr(Path, "read_text", read)
        note()
    assert path.read_bytes() == before
    held.clear()
    note()
    after = json.loads(path.read_text())
    assert "old" in after and len(after) == 2


def test_a_conversation_that_cannot_be_opened_is_not_taken_for_an_empty_one(client, held):
    said = [{"role": "user", "content": "hello"}, {"role": "assistant", "content": "yes"}]
    client.put("/api/chats/library", json={"messages": said, "title": "Mine"})
    held.add("library.json")
    with pytest.MonkeyPatch.context() as m:
        m.setattr(Path, "read_text", lambda self, *a, **k: (_ for _ in ()).throw(OSError(errno.ETIMEDOUT, "x", str(self))))
        r = client.post("/api/chats/library/put-away")
    assert r.status_code == 503 and "library.json can't be opened just now" in r.json()["detail"]
    held.clear()
    assert client.post("/api/chats/library/put-away").json()["key"].startswith("library~")


def test_a_conversation_that_cannot_be_opened_is_neither_shown_empty_nor_deleted(client, srv, held):
    said = [{"role": "user", "content": "hello"}, {"role": "assistant", "content": "yes"}]
    client.put("/api/chats/library", json={"messages": said, "title": "Mine"})
    client.post("/api/notes", json={"type": "paper", "title": "Sheaths", "body": "x"})
    f = srv.store.root / "state" / "chats" / "library.json"
    before = f.read_bytes()
    held.add("library.json")
    for r in (client.get("/api/chats/library"), client.put("/api/chats/library", json={"messages": [], "seen": []}),
              client.put("/api/chats/library", json={"messages": said[:1], "seen": []}),
              client.put("/api/chats/library~abc123", json={"messages": said})):  # (its compaction would not go along)
        assert r.status_code == 503 and "library.json can't be opened just now" in r.json()["detail"]
    listed = client.get("/api/chats").json()
    assert [(t["key"], t.get("held")) for t in listed] == [("library", True)]
    assert client.post("/api/chat", json={**QUESTION, "thread": "library"}).status_code == 200  # a question goes on
    assert f.read_bytes() == before and not (f.parent / "library~abc123.json").exists()
    held.clear()
    assert [m["content"] for m in client.get("/api/chats/library").json()["messages"]] == ["hello", "yes"]
    assert not client.get("/api/chats").json()[0].get("held")


def test_a_deleted_note_whose_record_cannot_be_opened_is_not_called_gone(client, held):
    nid = client.post("/api/notes", json={"type": "note", "title": "Plan"}).json()["id"]
    token = client.delete(f"/api/notes/{nid}").json()["restore"]["token"]
    held.add("restore.json")
    with pytest.MonkeyPatch.context() as m:
        real = Path.read_text

        def read(self, *a, **k):
            if self.name == "restore.json":
                raise OSError(errno.ETIMEDOUT, "x", str(self))
            return real(self, *a, **k)
        m.setattr(Path, "read_text", read)
        r = client.post("/api/notes/restore", json={"token": token})
    assert r.status_code == 503
    held.clear()
    assert client.post("/api/notes/restore", json={"token": token}).status_code == 201


# ---------------------------------------------------------------- folders that are not there, and places that are no place
@pytest.fixture()
def lib(tmp_path, monkeypatch):
    """A library whose papers and notes, and whose PDFs, are in folders of their own, with one note in it."""
    monkeypatch.setenv("RB_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("RB_DOCUMENTS_DIR", str(tmp_path / "Drive" / "My notes"))
    from research_brain import migrate, paths
    from research_brain.store import Store
    vault = tmp_path / "vault"
    monkeypatch.setenv("RB_VAULT", str(vault))
    migrate.run(vault, log=lambda m: None)   # a new library, whose folder never was there, starts
    s = Store(vault)
    s.create({"type": "note", "title": "Sheaths", "body": "x"})
    paths.write_json_atomic(vault / "state" / "papers.json", {"folder": str(tmp_path / "Drive2" / "My PDFs")})
    (tmp_path / "Drive2" / "My PDFs").mkdir(parents=True)
    migrate.run(vault, log=lambda m: None)
    return vault


def _refused(lib, *words):
    from research_brain import launcher, migrate, paths
    with pytest.raises((paths.Unreadable, migrate.SchemaError)):
        migrate.run(lib, log=lambda m: None)
    said = launcher.why_not_started()
    for w in (*words, "nothing was changed"):
        assert w in said, said
    return said


@pytest.mark.parametrize("left", ["nothing", "an empty folder"])
def test_a_library_whose_folder_is_not_there_does_not_open_as_an_empty_one(lib, tmp_path, left):
    """Its drive was not connected, or it was moved: the folder was made anew, and new notes went into it."""
    from research_brain import migrate
    from research_brain.store import Store
    docs = tmp_path / "Drive" / "My notes"
    docs.rename(tmp_path / "elsewhere")
    if left == "an empty folder":   # what a drive leaves behind on Linux
        docs.mkdir()
    said = _refused(lib, str(docs), "Connect", str(lib / "state" / "library.json"))
    assert "damaged" not in said
    assert not docs.exists() or not list(docs.iterdir())
    if docs.exists():
        docs.rmdir()
    (tmp_path / "elsewhere").rename(docs)   # connected again
    migrate.run(lib, log=lambda m: None)
    assert [n["title"] for n in Store(lib).all()] == ["Sheaths"]


def test_a_folder_of_notes_that_is_gone_at_the_start_is_not_made_anew(lib, tmp_path):
    """A new empty one hid that the notes were gone, and what was private among them went for deleted."""
    from research_brain import paths
    from research_brain.store import Store
    docs = tmp_path / "Drive" / "My notes"
    s = Store(lib)
    s.create({"type": "paper", "title": "A paper", "body": "x"})
    note = next(n["id"] for n in s.all() if n["type"] == "note")
    (docs / "Notes").rename(docs / "Notes.away")
    for _ in range(3):   # however often it is started meanwhile
        s = Store(lib)
        s.all()
        assert s.layout.gone == [docs / "Notes"] and not (docs / "Notes").exists() and s.exists(note)
        with pytest.raises(paths.FolderGone):
            s.create({"type": "note", "title": "Later", "body": "x"})
    (docs / "Notes.away").rename(docs / "Notes")
    s = Store(lib)
    assert s.layout.gone == [] and sorted(n["title"] for n in s.all()) == ["A paper", "Sheaths"]


def test_the_folder_can_be_told_or_started_anew(lib, tmp_path):
    from research_brain import migrate, paths
    from research_brain.store import Store
    docs = tmp_path / "Drive" / "My notes"
    docs.rename(tmp_path / "elsewhere")
    paths.write_json_atomic(lib / "state" / "library.json", {"documents": str(tmp_path / "elsewhere")})
    migrate.run(lib, log=lambda m: None)
    assert [n["title"] for n in Store(lib).all()] == ["Sheaths"]
    paths.write_json_atomic(lib / "state" / "library.json", {"documents": str(docs)})
    (docs / "Notes").mkdir(parents=True)   # as the message says
    migrate.run(lib, log=lambda m: None)
    assert Store(lib).all() == []


def test_a_papers_folder_that_is_not_there_is_not_made_anew(lib, tmp_path):
    from research_brain import migrate
    pdfs = tmp_path / "Drive2" / "My PDFs"
    pdfs.rmdir()
    _refused(lib, str(pdfs), str(lib / "state" / "papers.json"))
    assert not pdfs.exists()
    pdfs.mkdir()
    migrate.run(lib, log=lambda m: None)


def test_a_profile_in_a_folder_that_is_not_there_does_not_open_as_a_new_one(tmp_path, monkeypatch):
    from research_brain import migrate, paths, profiles
    monkeypatch.setenv("RB_DATA_DIR", str(tmp_path / "data"))
    for k in ("RB_VAULT", "RB_PROFILE"):
        monkeypatch.delenv(k, raising=False)
    mine = tmp_path / "Drive" / "Thesis"
    profiles.create("thesis", str(mine))
    profiles.select("thesis")
    mine.rename(tmp_path / "elsewhere")
    _refused(mine, str(mine), str(paths.settings_path()))
    assert not mine.exists()
    (tmp_path / "elsewhere").rename(mine)
    migrate.run(mine, log=lambda m: None)


def test_a_folder_that_goes_away_while_the_app_runs_is_not_made_anew_by_a_save(lib, tmp_path):
    from research_brain.store import Store
    s = Store(lib)
    docs = tmp_path / "Drive" / "My notes"
    docs.rename(tmp_path / "elsewhere")
    with pytest.raises(OSError, match="My notes"):
        s.create({"type": "note", "title": "Later", "body": "x"})
    assert not docs.exists()
    (tmp_path / "elsewhere").rename(docs)
    s.create({"type": "note", "title": "Later", "body": "x"})


@pytest.mark.parametrize("name, holds", [
    ("library.json", {"documents": "Documents/research brain"}), ("library.json", {"documents": 5}),
    ("library.json", {"documents": ["a"]}), ("papers.json", {"folder": "My PDFs"}), ("papers.json", {"folder": 4}),
    ("linked.json", {"folders": 3, "files": {}}), ("linked.json", {"folders": [], "files": [1]}),
    ("linked.json", {"folders": ["a"]}), ("meta.json", {"schema": "2"}), ("meta.json", {})])
def test_json_of_another_kind_is_not_taken_for_a_place(lib, tmp_path, monkeypatch, name, holds):
    """A path that is not whole was a folder inside the app's own, which a later update deletes with the notes in it."""
    from research_brain import migrate
    monkeypatch.chdir(tmp_path)
    f = lib / "state" / name
    before = f.read_text(encoding="utf-8") if f.exists() else None
    f.write_text(json.dumps(holds), encoding="utf-8")
    _refused(lib, str(f))
    assert not (tmp_path / "Documents").exists() and json.loads(f.read_text(encoding="utf-8")) == holds
    f.unlink() if before is None else f.write_text(before, encoding="utf-8")
    migrate.run(lib, log=lambda m: None)


@pytest.mark.parametrize("holds", [{"active_profile": ["a"]}, {"profile_paths": 3}, {"profile_paths": {"default": 7}},
                                   {"profile_paths": {"default": "Thesis"}}])
def test_settings_of_another_kind_open_no_other_library(tmp_path, monkeypatch, holds):
    from research_brain import launcher, paths
    monkeypatch.setenv("RB_DATA_DIR", str(tmp_path / "data"))
    for k in ("RB_VAULT", "RB_PROFILE"):
        monkeypatch.delenv(k, raising=False)
    paths.write_json_atomic(paths.settings_path(), holds)
    with pytest.raises(paths.Unreadable):
        paths.resolve()
    said = launcher.why_not_started()
    assert str(paths.settings_path()) in said
    for w in ("Offline is on", "the default library opens", "folder of its own"):   # what deleting it comes to
        assert w in said


def test_a_relative_folder_given_at_the_start_is_kept_whole(tmp_path, monkeypatch, capsys):
    """The server runs in another folder than the command that starts it."""
    import os
    from research_brain import cli, paths
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("RB_DATA_DIR", "data")
    monkeypatch.setenv("RB_VAULT", "mine")
    monkeypatch.setenv("RB_DOCUMENTS_DIR", "notes")
    assert cli.main(["where"]) == 0
    assert os.environ["RB_VAULT"] == str(tmp_path / "mine") and paths.user_data_dir() == tmp_path / "data"
    assert paths.documents_dir(tmp_path / "mine") == tmp_path / "notes"


@pytest.mark.parametrize("how", ["cut", "zeros", "gone"])
def test_deleted_private_items_stay_private_when_the_list_of_them_is_damaged_or_lost(client, srv, monkeypatch, how):
    """The list was set aside and an empty one started: links to them went along in what is sent."""
    privacy = srv.privacy
    monkeypatch.setattr(privacy, "RECHECK_SECONDS", 0.0)
    here = client.post("/api/notes", json={"type": "paper", "title": "Sheaths"}).json()["id"]
    gone = [client.post("/api/notes", json={"type": "paper", "title": t, "private": True}).json()["id"] for t in ("Quiet lattice", "Loud lattice")]
    privacy.private_ids()
    for i in gone:
        client.delete(f"/api/notes/{i}")
    asked = f"See [[{gone[0]}]], [[{gone[1]}]], [[{here}]] and [[page 3]]."
    want = f"See [[a private note]], [[a private note]], [[{here}]] and [[page 3]]."
    assert privacy.scrub(asked) == want
    f = srv.store.root / "state" / "private_seen.json"
    raw = f.read_bytes()
    f.unlink() if how == "gone" else f.write_bytes(raw[:-5] if how == "cut" else b"\0" * len(raw))
    for _ in range(2):
        privacy.configure(srv.store)  # a start
        assert privacy.scrub(asked) == want
        privacy.guard_prompt("What is a plasma?", None)
    assert how != "cut" or gone[0] in privacy.private_ids()


# ---------------------------------------------------------------- a note's file wiped or cut short, a folder that is away
WHOLE = "Cobalt lanthanide zirconium emitters quench whenever magnetron sidebands resonate near ninety kelvin inside annular discharge chambers"


def _locked_paper(client, srv, monkeypatch):
    monkeypatch.setattr(srv.privacy, "RECHECK_SECONDS", 0.0)
    client.put("/api/privacy/settings", json={"private_by_default": ["question"]})
    nid = client.post("/api/notes", json={"type": "paper", "title": "Emitter quenching", "year": 1996, "body": WHOLE, "private": True}).json()["id"]
    srv.store.text_path(nid).write_text(f"[[page 1]]\n{WHOLE}\n", encoding="utf-8")
    return nid, srv.store.note_path(nid)


WIPED = {"emptied": lambda b: b"", "zeros": lambda b: b"\0" * len(b), "cut": lambda b: b[:60], "dashes": lambda b: b[:4]}


@pytest.mark.parametrize("how", WIPED)
def test_a_note_whose_file_was_wiped_or_cut_short_stays_private_and_is_not_saved_over(client, srv, monkeypatch, how):
    """It was read as an ordinary note of yours without a lock: its whole text went to the AI, and a save replaced it."""
    nid, f = _locked_paper(client, srv, monkeypatch)
    whole = f.read_bytes()
    f.write_bytes(WIPED[how](whole))
    left = f.read_bytes()

    def held():
        n = client.get(f"/api/notes/{nid}").json()
        assert n["private"] and n["type"] == "paper" and n["title"] == "Emitter quenching" and n["body"] == WHOLE
        assert srv.privacy.is_private_id(nid)
        with pytest.raises(srv.privacy.PrivacyError):
            srv.privacy.guard_prompt(f"What about this: {WHOLE}", None)
        assert "Emitter quenching" in notices(client) and "nothing is saved over it" in notices(client)
        r = client.put(f"/api/notes/{nid}", json={"summary": "x"})
        assert r.status_code == 409 and "Put back an earlier copy" in r.json()["detail"]
        assert f.read_bytes() == left
    held()
    fresh = type(srv.store)(srv.store.root)  # and after a new start, when the file's name is all there is to go by
    assert [(n["id"], bool(n.get("_yaml_error")), n["body"]) for n in fresh.all()] == [(nid, True, WHOLE)]
    f.write_bytes(whole)
    assert not client.get(f"/api/notes/{nid}").json().get("_yaml_error") and "Emitter" not in notices(client)
    assert client.put(f"/api/notes/{nid}", json={"summary": "x"}).status_code == 200


@pytest.mark.parametrize("how", WIPED)
def test_the_text_a_wiped_note_had_can_be_put_back(client, srv, monkeypatch, how):
    """It was shown, and could only be copied out by hand; deleting the note and Undo gave the wiped file back."""
    nid, f = _locked_paper(client, srv, monkeypatch)
    client.put(f"/api/notes/{nid}", json={"summary": "My summary", "tags": ["laser"]})
    part = client.post("/api/notes", json={"type": "fragment", "parent": nid, "title": "p. 1", "quote": "made up", "body": "On it"}).json()["id"]
    before, kid = client.get(f"/api/notes/{nid}").json(), srv.store.note_path(part)
    left = WIPED[how](f.read_bytes())
    aside = lambda: [p.read_bytes() for p in srv.store.trash_dir.glob("*/*.damaged")]  # noqa: E731

    def whole():
        n = client.get(f"/api/notes/{nid}").json()
        assert not n.get("_yaml_error") and {k: n[k] for k in ("title", "year", "body", "summary", "tags", "private", "updated")} == \
            {k: before[k] for k in ("title", "year", "body", "summary", "tags", "private", "updated")}
        assert "Emitter" not in notices(client) and WHOLE.encode() in srv.store.note_path(nid).read_bytes()
    f.write_bytes(left)
    client.get(f"/api/notes/{nid}")
    if how == "zeros":  # also after a new start
        srv.store.meta.sync()
        monkeypatch.setattr(srv.safety_api.ctx, "store", type(srv.store)(srv.store.root))
    assert client.post(f"/api/notes/{nid}/put-back").json()["body"] == WHOLE and aside() == [left]
    whole()
    assert client.post(f"/api/notes/{nid}/put-back").status_code == 200 and len(aside()) == 1  # an ordinary note stays as it is
    f.write_bytes(left), kid.write_bytes(b"")
    client.get(f"/api/notes/{nid}")
    token = client.delete(f"/api/notes/{nid}").json()["restore"]["token"]
    assert WHOLE in (srv.store.trash_dir / token / f"{nid}.md").read_text(encoding="utf-8") and "Emitter" not in notices(client)
    assert client.post("/api/notes/restore", json={"token": token}).status_code == 201
    whole()
    assert client.get(f"/api/notes/{part}").json()["body"] == "On it"


def test_a_wiped_note_can_be_deleted(client, srv, monkeypatch):
    nid, f = _locked_paper(client, srv, monkeypatch)
    f.write_bytes(b"")
    assert client.get(f"/api/notes/{nid}").json()["_yaml_error"]
    assert client.delete(f"/api/notes/{nid}").status_code == 200 and "Emitter" not in notices(client)


def test_a_wiped_note_can_be_set_to_one_of_its_versions(client, srv, monkeypatch):
    nid, f = _locked_paper(client, srv, monkeypatch)
    url = f"/api/notes/{nid}"
    client.put(url, json={"body": "The later text"})
    old = client.get(url + "/versions").json()["versions"][0]["id"]
    f.write_bytes(b"")
    r = client.post(f"{url}/versions/{old}/restore")
    assert r.status_code == 200 and r.json()["body"] == WHOLE and r.json()["private"] and not r.json().get("_yaml_error")
    assert "The later text" in [client.get(f"{url}/versions/{v['id']}").json()["body"] for v in client.get(url + "/versions").json()["versions"]]
    f.write_bytes(b"\0" * 40)  # and when the library's index is gone too, so that all that is known are its versions
    s = srv.store
    monkeypatch.setattr(s.meta, "notes", {}), monkeypatch.setattr(s.meta, "stat", {})
    assert client.get(url).json()["_lost"] and "Versions" in notices(client)
    r = client.post(url + "/put-back")
    assert r.status_code == 409 and "Look under Versions" in r.json()["detail"] and f.read_bytes() == b"\0" * 40
    r = client.post(f"{url}/versions/{old}/restore")
    assert r.status_code == 200 and r.json()["body"] == WHOLE and r.json()["private"] and r.json()["year"] == 1996


def test_a_file_you_put_in_the_notes_folder_without_properties_is_an_ordinary_note(client, srv, monkeypatch):
    monkeypatch.setattr(srv.privacy, "RECHECK_SECONDS", 0.0)
    client.put("/api/privacy/settings", json={"private_by_default": ["question"]})
    texts = {"plain": "Words of mine\n", "blank": "", "rule": "---\nWords under a line\n", "two": "---\nWords\n---\nmore\n",
             "meeting": "---\nAgenda: speak with Bob\n\nThe long text of my meeting\n", "todo": "---\nTODO:\n- a\n- b\n"}
    for name, text in texts.items():
        (srv.store.notes_dir / f"{name}.md").write_text(text, encoding="utf-8")
    for again in (False, True):
        for name in texts:
            n = client.get(f"/api/notes/{name}").json()
            assert not n["private"] and not n.get("_yaml_error"), (name, again)
            assert name not in ("meeting", "todo") or n["body"] == texts[name].rstrip()
        (srv.store.notes_dir / "plain.md").write_text("", encoding="utf-8")
    for name in texts:
        assert client.put(f"/api/notes/{name}", json={"body": "new"}).status_code == 200
    assert not [n for n in client.get("/api/status").json()["notices"] if "can't be read" in n]


def test_a_locked_note_that_lost_its_properties_or_was_saved_with_a_byte_order_mark_stays_locked(client, srv, monkeypatch):
    nid, f = _locked_paper(client, srv, monkeypatch)
    f.write_bytes(b"\xef\xbb\xbf" + f.read_bytes())  # (what some Windows editors put first)
    n = client.get(f"/api/notes/{nid}").json()
    assert n["private"] and n["type"] == "paper" and n["title"] == "Emitter quenching"
    f.write_text("Only words now\n", encoding="utf-8")
    assert client.get(f"/api/notes/{nid}").json()["private"]
    f.write_text("Only words, changed again\n", encoding="utf-8")
    n = client.get(f"/api/notes/{nid}").json()
    assert n["private"] and not n.get("_yaml_error") and srv.privacy.is_private_id(nid)
    assert client.post(f"/api/notes/{nid}/privacy", json={"private": False}).status_code == 200  # yours to unlock
    assert not client.get(f"/api/notes/{nid}").json()["private"]


@pytest.mark.parametrize("how", ["closed", "gone"])
def test_while_a_folder_of_notes_cannot_be_seen_its_private_ones_go_to_no_ai(client, srv, monkeypatch, how):
    """They were no longer known: neither shown, nor looked for in what is sent."""
    nid, f = _locked_paper(client, srv, monkeypatch)
    folder, away = f.parent, f.parent.with_name("Papers.away")
    real = {k: getattr(__import__("os"), k) for k in ("stat", "scandir")}
    if how == "gone":
        folder.rename(away)
    else:
        def refuse(call):
            def look(path=".", *a, **k):
                if Path(path) == folder or folder in Path(path).parents:
                    raise PermissionError(errno.EACCES, "Permission denied", str(path))
                return real[call](path, *a, **k)
            return look
        for k in real:
            monkeypatch.setattr(f"os.{k}", refuse(k))
    with pytest.raises(srv.privacy.PrivacyError):
        srv.privacy.guard_prompt(f"What about this: {WHOLE}", None)
    if how == "closed":
        assert [n["id"] for n in srv.store.all()] == [nid] and srv.store.exists(nid)
        assert client.get(f"/api/notes/{nid}").status_code == 503
    assert str(folder) in notices(client) and ("as it was last read" if how == "closed" else "is not there") in notices(client)
    if how == "gone":  # a new folder of that name would hide that yours is away
        r = client.post("/api/notes", json={"type": "paper", "title": "New"})
        assert r.status_code == 503 and "make a new folder of that name" in r.json()["detail"] and not folder.exists()
        away.rename(folder)
    else:
        for k in real:
            monkeypatch.setattr(f"os.{k}", real[k])
    assert client.get(f"/api/notes/{nid}").status_code == 200 and str(folder) not in notices(client)
    assert client.post("/api/notes", json={"type": "paper", "title": "New"}).status_code == 201


@pytest.mark.parametrize("name", ["Notes", "Questions"])
def test_a_folder_that_goes_while_the_app_runs_stops_the_next_send_and_no_other(client, srv, name):
    """The app said that nothing goes to an AI, and the AI answered until something else was saved."""
    for t in ("paper", "note", "question"):
        client.post("/api/notes", json={"type": t, "title": f"A {t}", "body": "made up"})
    ask = lambda text: srv.privacy.check_send(None, "chat", [text])  # noqa: E731
    ask("What is a plasma?")
    d = srv.store.docs / name
    d.rename(d.with_name("away"))
    for text in ("What is a plasma?", "What is a sheath?"):  # (the first was let through a moment ago)
        with pytest.raises(srv.privacy.PrivacyError, match="is not there"):
            ask(text)
    assert "nothing goes to an AI" in notices(client)
    d.with_name("away").rename(d)
    ask("What is a plasma?")
    assert not notices(client)


def test_permissions_that_go_or_are_damaged_while_the_app_runs_hold_the_next_send(client, srv):
    """They were read once, at the start: a missing or damaged file, and one from another computer, changed nothing."""
    privacy, f = srv.privacy, srv.store.root / "state" / "privacy.json"
    paper = client.post("/api/notes", json={"type": "paper", "title": "Thruster draft"}).json()["id"]
    client.put("/api/privacy/settings", json={"private_by_default": ["note"], "web_search": True})
    privacy.guard_prompt("What is a plasma?", None)
    state, mine = f.parent, f.read_bytes()
    for lose, back in ((f.unlink, lambda: f.write_bytes(mine)),
                       (lambda: state.rename(state.with_name("away")), lambda: (__import__("shutil").rmtree(state), state.with_name("away").rename(state)))):
        lose()
        with pytest.raises(privacy.PrivacyError, match="privacy.json is missing"):
            privacy.guard_prompt("What is a plasma?", None)
        assert privacy.is_private_id(paper) and not privacy.settings()["web_search"]
        back()
        privacy.guard_prompt("What is a plasma?", None)
        assert privacy.settings()["web_search"] and not privacy.is_private_id(paper) and not notices(client)
    f.write_text(json.dumps({"private_by_default": ["note", "paper"], "defaults": 2}), encoding="utf-8")  # by a sync program
    privacy.guard_prompt("What is a plasma?", None)
    assert privacy.is_private_id(paper)
    f.write_bytes(mine[:-9])
    privacy.guard_prompt("What is a plasma?", None)
    assert "were damaged" in notices(client) and privacy.is_private_id(paper) and not privacy.settings()["web_search"]


def test_idea_cards_that_are_damaged_or_go_hold_the_very_next_send(client, srv):
    paper = client.post("/api/notes", json={"type": "paper", "title": "Thruster draft"}).json()["id"]
    client.post(f"/api/papers/{paper}/cards", json={"kind": "claim", "text": "A nozzle", "private": True})
    f = srv.store.root / "cards" / f"{paper}.json"
    whole = f.read_bytes()
    srv.privacy.guard_prompt("What is a plasma?", None)
    for lose, back in ((lambda: f.write_bytes(whole[:-20]), lambda: f.write_bytes(whole)),
                       (lambda: f.parent.rename(f.parent.with_name("away")), lambda: f.parent.with_name("away").rename(f.parent))):
        lose()
        with pytest.raises(srv.privacy.PrivacyError, match="cards"):
            srv.privacy.guard_prompt("What is a plasma?", None)
        back()
        srv.privacy.guard_prompt("What is a plasma?", None)


def test_a_folder_that_cannot_be_opened_and_of_which_nothing_is_known_holds_what_goes_to_the_ai(client, srv, monkeypatch):
    monkeypatch.setattr(srv.privacy, "RECHECK_SECONDS", 0.0)
    s = srv.store
    monkeypatch.setattr(s.layout, "scan", lambda: setattr(s.layout, "unread", [s.layout.type_dir("note")]) or {})
    s.meta.gen += 1
    with pytest.raises(srv.privacy.PrivacyError, match="which of your notes are private is not known"):
        srv.privacy.guard_prompt("What is a plasma?", None)


@pytest.mark.parametrize("name", ["library.json", "papers.json"])
def test_when_the_file_that_says_where_your_folders_are_is_gone_they_are_still_found(tmp_path, monkeypatch, name):
    """The default folder was opened, with none of your notes in it, and recorded as yours, and nothing was said."""
    monkeypatch.setenv("RB_DATA_DIR", str(tmp_path / "data"))
    from research_brain import fsio, migrate, papers
    from research_brain.store import Store
    monkeypatch.setattr(fsio, "NOTICES", [])
    lib, docs, pdfs = tmp_path / "vault", tmp_path / "My notes", tmp_path / "My PDFs"
    monkeypatch.setenv("RB_DOCUMENTS_DIR", str(docs))
    migrate.run(lib, log=lambda m: None)
    s = Store(lib)
    assert not fsio.NOTICES
    monkeypatch.delenv("RB_DOCUMENTS_DIR")
    papers.move_folder(s, str(pdfs))
    nid = s.create({"type": "paper", "title": "Sheaths"})["id"]
    f = lib / "state" / name
    was = f.read_bytes()
    f.unlink()
    migrate.run(lib, log=lambda m: None)  # a start
    again = Store(lib)
    assert [n["id"] for n in again.all()] == [nid] and again.pdf_dir == pdfs and again.docs == docs
    assert json.loads(f.read_bytes()) == json.loads(was) and f"{name} was gone" in " ".join(fsio.NOTICES)


# ---------------------------------------------------------------- what iCloud has taken off the computer (macOS 11 to 13)
def _evict(f):
    """As iCloud does before macOS 14: a small hidden file stands where the file was. Returns what brings it back."""
    away = f.with_name("." + f.name + ".icloud")
    f.rename(away)
    return lambda: away.rename(f)


@pytest.mark.parametrize("start", [False, True])
def test_a_note_that_icloud_has_taken_off_the_computer_stays_with_its_lock_and_its_words(client, srv, monkeypatch, start):
    """It went from the library unsaid, and its words were not looked for in what is sent."""
    nid, f = _locked_paper(client, srv, monkeypatch)
    part = client.post("/api/notes", json={"type": "fragment", "parent": nid, "title": "p. 1", "quote": "a highlight of it"}).json()["id"]
    back = [_evict(f), _evict(srv.store.note_path(part))]
    s = srv.store
    if start:
        s = type(s)(s.root)
        assert not s.layout.unsure
    assert sorted(n["id"] for n in s.all()) == sorted([nid, part]) and s.exists(nid)
    with pytest.raises(OSError):
        s.get(nid)
    if not start:
        with pytest.raises(srv.privacy.PrivacyError):
            srv.privacy.guard_prompt(f"What about this: {WHOLE}", None)
        assert srv.privacy.is_private_id(nid) and f.name in notices(client)
        assert client.get(f"/api/notes/{nid}").status_code == 503 and client.put(f"/api/notes/{nid}", json={"body": "x"}).status_code == 503
    assert s.create({"type": "paper", "title": "Emitter quenching", "year": 1996})["id"] != nid and not f.exists()  # no other file of its name
    for b in back:
        b()
    assert len(s.all()) == 3 and s.get(nid)["body"] == WHOLE and s.exists(part)
    assert start or f.name not in notices(client)


def test_a_region_a_card_or_a_state_file_that_icloud_has_taken_off_the_computer_is_not_a_missing_one(client, srv, monkeypatch):
    from research_brain import fsio
    slug, f = _region(client, srv)
    monkeypatch.setattr(srv.privacy, "RECHECK_SECONDS", 0.0)
    paper = client.post("/api/notes", json={"type": "paper", "title": "Walls"}).json()["id"]
    client.post(f"/api/papers/{paper}/cards", json={"kind": "claim", "text": "A segmented nozzle", "private": True})
    cards = srv.store.root / "cards" / f"{paper}.json"
    back = [_evict(f), _evict(cards)]
    assert client.get("/api/topics").json() == [] and "“Plasma walls” can't be opened just now" in notices(client)
    assert client.post("/api/topics", json={"name": "plasma walls"}).status_code == 503 and not f.exists()
    with pytest.raises(srv.privacy.PrivacyError, match="idea cards just now"):
        srv.privacy.guard_prompt("What is a plasma?", None)
    assert client.post(f"/api/papers/{paper}/cards", json={"kind": "claim", "text": "Another"}).status_code >= 400 and not cards.exists()
    for b in back:
        b()
    srv.privacy.guard_prompt("What is a plasma?", None)
    assert len(client.get("/api/topics").json()) == 1 and "just now" not in notices(client)
    p = srv.store.root / "state" / "own.json"
    p.write_text("{}")
    back = _evict(p)
    with pytest.raises(OSError):
        fsio.load_json(p)
    with pytest.raises(OSError):
        fsio.write_atomic(p, "{}")
    back()
    assert fsio.load_json(p) == {}


@pytest.mark.parametrize("start", [False, True])
def test_a_note_deleted_by_hand_goes_from_the_list_while_another_can_not_be_opened(client, srv, held, start):
    ids = [client.post("/api/notes", json={"type": "note", "title": t}).json()["id"] for t in ("Grid", "Wall", "Twin", "Twin")]
    s, files = srv.store, [srv.store.note_path(i) for i in ids]
    held.add(files[0].name)
    files[0].write_text(files[0].read_text(encoding="utf-8") + "more\n", encoding="utf-8")
    if start:
        s = type(s)(s.root)
    assert len(s.all()) == 4 and s.layout.unread == [files[0]]
    files[1].unlink()
    assert sorted(n["id"] for n in s.all()) == sorted([ids[0], *ids[2:]]) and not s.exists(ids[1])
    held.add(files[2].name)  # two have this name: after a start which one it is can't be told
    if start:
        text = files[3].read_bytes()
        files[3].unlink()
        s = type(s)(s.root)
        assert {ids[2], ids[3]} <= {n["id"] for n in s.all()}
        files[3].write_bytes(text)  # but by the other one, once it has a file beside it
        s = type(s)(s.root)
        s.all()
        files[3].unlink()
        assert {n["id"] for n in s.all()} == {ids[0], ids[2]}


# ---------------------------------------------------------------- private idea cards, and the text of a private paper, that are gone
def _private_card(client, srv, monkeypatch, title="Sheaths"):
    monkeypatch.setattr(srv.privacy, "RECHECK_SECONDS", 0.0)
    paper = client.post("/api/notes", json={"type": "paper", "title": title}).json()["id"]
    client.post(f"/api/papers/{paper}/cards", json={"kind": "claim", "text": WHOLE, "private": True})
    srv.privacy.guard_prompt("What is a plasma?", None)
    return paper, srv.store.root / "cards" / f"{paper}.json"


@pytest.mark.parametrize("start", [False, True])
@pytest.mark.parametrize("gone", ["folder", "file"])
def test_private_idea_cards_that_are_gone_hold_what_goes_to_the_ai(client, srv, monkeypatch, gone, start):
    """The words of a private one went along in what is sent, and nothing was said."""
    privacy = srv.privacy
    paper, f = _private_card(client, srv, monkeypatch)
    other, g = _private_card(client, srv, monkeypatch, "Nozzles")
    was = f.parent if gone == "folder" else f
    away = was.with_name("away")
    was.rename(away)
    if start:
        privacy.configure(srv.store)
    for text in ("What is a plasma?", WHOLE):
        with pytest.raises(privacy.PrivacyError, match="is not there"):
            privacy.guard_prompt(text, None)
    assert str(was) in notices(client) and "nothing goes to an AI" in notices(client)
    if gone == "folder":  # as for notes: no new one of its name is made, until you make it
        assert client.post(f"/api/papers/{paper}/cards", json={"kind": "claim", "text": "New"}).status_code == 503 and not was.exists()
    away.rename(was)
    privacy.guard_prompt("What is a plasma?", None)
    with pytest.raises(privacy.PrivacyError, match="includes private notes"):
        privacy.guard_prompt(WHOLE, None)
    assert "idea cards" not in notices(client)
    was.rename(away)  # and going on without them, as the message says
    with pytest.raises(privacy.PrivacyError, match="make a new folder" if gone == "folder" else "add an idea card to that paper"):
        privacy.guard_prompt("What is a plasma?", None)
    if gone == "folder":
        was.mkdir()
    else:
        assert client.post(f"/api/papers/{paper}/cards", json={"kind": "claim", "text": "New"}).status_code < 300
    privacy.guard_prompt("What is a plasma?", None)
    assert "idea cards" not in notices(client)


def test_idea_cards_that_were_deleted_hold_nothing(client, srv, monkeypatch):
    """In the app, with their paper, a damaged file as its message says to, or ones that were never private."""
    ask = lambda: srv.privacy.guard_prompt("What is a plasma?", None)  # noqa: E731
    paper, f = _private_card(client, srv, monkeypatch)
    f.write_text("{", encoding="utf-8")
    with pytest.raises(srv.privacy.PrivacyError, match="If there is none, delete it"):
        ask()
    f.unlink()
    ask()
    client.post(f"/api/papers/{paper}/cards", json={"kind": "claim", "text": "Private", "private": True})
    ask()
    token = client.delete(f"/api/notes/{paper}").json()["restore"]["token"]
    ask()
    client.post("/api/notes/restore", json={"token": token})
    assert f.exists()
    ask()
    f.unlink()
    with pytest.raises(srv.privacy.PrivacyError):
        ask()
    client.delete(f"/api/notes/{paper}")
    ask()
    shared = client.post("/api/notes", json={"type": "paper", "title": "Walls"}).json()["id"]
    client.post(f"/api/papers/{shared}/cards", json={"kind": "claim", "text": "Shared", "private": False})
    ask()
    __import__("shutil").rmtree(f.parent)
    ask()
    assert not notices(client)


def test_while_papers_whose_files_have_just_gone_are_still_listed_their_idea_cards_are_not_said_to_be_missing(client, srv, monkeypatch):
    """Many at once stay in the list until a second look (app/meta.py _confirm_missing). Their cards are there, with the lock."""
    monkeypatch.setattr("research_brain.meta.MetaIndex.MISSING_CONFIRM_S", 600.0)
    papers = [_private_card(client, srv, monkeypatch, f"Sheaths {i}")[0] for i in range(6)]
    files = [srv.store.note_path(p) for p in papers]
    for f in files:
        f.unlink()
    assert {n["id"] for n in srv.store.all()} == set(papers)
    srv.privacy.configure(srv.store)
    srv.privacy.guard_prompt("What is a plasma?", None)
    assert "idea cards" not in notices(client)
    with pytest.raises(srv.privacy.PrivacyError, match="includes private notes"):
        srv.privacy.guard_prompt(WHOLE, None)
    (srv.store.root / "cards" / f"{papers[0]}.json").unlink()   # and a file that is gone is said
    with pytest.raises(srv.privacy.PrivacyError, match="is not there any more"):
        srv.privacy.guard_prompt("What is a plasma?", None)
    assert "is not there any more" in notices(client)


def test_the_text_of_a_private_paper_that_cannot_be_opened_holds_what_goes_to_the_ai_until_its_words_are_known(client, srv, monkeypatch):
    nid, _ = _locked_paper(client, srv, monkeypatch)
    words = "Rubidium feedlines corrode slowly around hafnium orifice plates because sodium vapour migrates through sintered alumina during prolonged standby periods"
    text = srv.store.text_path(nid)
    text.write_text(words, encoding="utf-8")
    real, shut = Path.stat, [True]

    def stat(self, *a, **k):
        if shut and self == text:
            raise PermissionError(errno.EACCES, "Permission denied", str(self))
        return real(self, *a, **k)
    monkeypatch.setattr(Path, "stat", stat)
    monkeypatch.setattr(srv.store, "text_path", lambda i, f=srv.store.text_path: type("P", (type(text),), {"exists": lambda self: True})(f(i)))
    srv.privacy.configure(srv.store)
    with pytest.raises(srv.privacy.PrivacyError, match="text of a private paper can't be opened"):
        srv.privacy.guard_prompt(words, None)
    assert str(text) in notices(client)
    shut.clear()
    with pytest.raises(srv.privacy.PrivacyError, match="includes private notes"):
        srv.privacy.guard_prompt(words, None)
    srv.privacy.guard_prompt("What is a plasma?", None)
    shut.append(True)  # known by now: only what copies it is held
    srv.store.rev += 1
    srv.privacy.guard_prompt("What is a plasma?", None)
    with pytest.raises(srv.privacy.PrivacyError, match="includes private notes"):
        srv.privacy.guard_prompt(words, None)


# ---------------------------------------------------------------- folders that are gone, or were tidied away
@pytest.fixture()
def tidied(tmp_path, monkeypatch):
    """A library with something in every folder, whose documents and papers folders are beside it."""
    from research_brain import migrate, papers, paths, privacy
    from research_brain.store import Store
    monkeypatch.setenv("RB_DATA_DIR", str(tmp_path / "data"))
    lib, docs = tmp_path / "library", tmp_path / "Research"
    paths.write_json_atomic(lib / "state" / "library.json", {"documents": str(docs)})
    docs.mkdir()
    paths.write_json_atomic(docs / paths.DOCS_MARKER, {"library": str(lib)})
    migrate.run(lib, log=lambda m: None)
    monkeypatch.setattr(privacy, "RECHECK_SECONDS", 0.0)

    def start():
        paths.check(lib)
        s = Store(lib)
        s.all()
        privacy.configure(s)
        return s

    def pdf(s, nid):
        src = tmp_path / "in.pdf"
        src.write_bytes(b"%PDF-1.4 made up")
        s.put_pdf(nid, src)
        s.rev += 1
        s.all()
    s = start()
    for t in ("paper", "note", "question"):
        s.create({"type": t, "title": f"A {t}", "body": "made up"})
    start.docs, start.pdf, start.papers = docs, pdf, papers
    return start


@pytest.mark.parametrize("running", [False, True])
def test_an_empty_folder_you_removed_stops_nothing(tidied, running):
    """Everything in Questions moved to Notes by hand, and the empty folder deleted: the AI was off until there was one again."""
    from research_brain import privacy
    s, q = tidied(), tidied.docs / "Questions"
    for f in q.iterdir():
        f.rename(tidied.docs / "Notes" / f.name)
    q.rmdir()
    s = s if running else tidied()
    assert len(s.all()) == 3 and not s.away() and not s.layout.gone
    privacy.guard_prompt("What is a plasma?", None)
    s.create({"type": "question", "title": "Another", "body": "x"})
    assert (q / "Another.md").exists()
    s.delete("another")   # the last one in it, deleted here
    q.rmdir()
    s.all()
    assert not s.away() and not tidied().away()


@pytest.mark.parametrize("running", [False, True])
@pytest.mark.parametrize("name", ["Topics", "PDFs"])
def test_regions_and_pdfs_whose_folder_is_gone_are_not_made_anew(tidied, monkeypatch, name, running):
    from research_brain import paths, topics
    s = tidied()
    topics.create_topic(s, "Sheaths")
    tidied.pdf(s, "a-paper")
    assert topics.list_topics(s)
    d = tidied.docs / name
    if not running:
        topics._names.clear(), topics._held.clear()
    d.rename(d.with_name("away"))
    for _ in range(2):  # however often it is started
        s = s if running else tidied()
        topics.list_topics(s)
        said = [*map(str, s.away()), *topics.unread(s)]
        assert len(said) == 1 and str(d) in said[0] and "make a new folder of that name" in said[0] and not d.exists()
        with pytest.raises(paths.FolderGone):
            topics.create_topic(s, "Nozzles") if name == "Topics" else tidied.pdf(s, "a-paper")
        assert not d.exists()
    if name == "PDFs" and running:  # nor by Undo, whose PDF then has nowhere to go
        import types
        from research_brain import server
        monkeypatch.setattr(server, "store", s)
        t = s._trash_folder("a-paper-2")
        (t / "restore.json").write_text(json.dumps({"id": "a-paper-2"}))
        (t / "a-paper-2.md").write_text("---\nid: a-paper-2\ntype: paper\ntitle: A paper 2\n---\n")
        (t / "a-paper-2.pdf").write_bytes(b"%PDF")
        with pytest.raises(paths.FolderGone):
            server._restore_note(t.name, types.SimpleNamespace())
        assert not d.exists() and (t / "a-paper-2.pdf").exists()
    d.mkdir()  # as it says, to go on without
    for _ in range(2):
        topics.list_topics(s), s.all()
        assert not s.away() and not topics.unread(s)
        s = s if running else tidied()
    d.rmdir(), d.with_name("away").rename(d)
    assert topics.list_topics(s) and next(n for n in s.all() if n["type"] == "paper")["has_pdf"]


def test_a_papers_folder_of_yours_that_is_empty_where_your_pdfs_were_is_not_opened(tidied, tmp_path):
    """What a drive that is not connected leaves behind. The papers just had no PDFs any more."""
    from research_brain import paths
    s, mine = tidied(), tmp_path / "My PDFs"
    tidied.papers.move_folder(s, str(mine))
    s = tidied()  # nothing was in it yet: it opens
    tidied.pdf(s, "a-paper")
    mine.rename(tmp_path / "away")
    with pytest.raises(paths.Away):
        tidied.pdf(s, "a-paper")
    assert not mine.exists() and "PDFs" in str(s.away()[0])
    mine.mkdir()
    (mine / ".DS_Store").write_text("x")
    s.all()
    with pytest.raises(paths.Away, match="My PDFs") as e:
        tidied()
    assert "with a folder named Removed from library in it" in e.value.at_start()
    (mine / tidied.papers.REMOVED).mkdir()  # as it says
    tidied().all(), tidied()
    (mine / tidied.papers.REMOVED).rmdir()
    tidied()
    s = tidied()
    tidied.pdf(s, "a-paper")
    s.delete("a-paper")  # the last PDF went with its paper
    assert not any(mine.glob("*.pdf"))
    tidied()


def test_the_documents_folder_that_goes_away_while_the_app_runs_is_told_once(srv, tidied, monkeypatch):
    """There was one notice for each folder in it, each with advice of its own, and a save blamed another program."""
    from research_brain import diskspace, topics
    s = tidied()
    topics.create_topic(s, "Sheaths")
    (tidied.docs / "Questions" / "A question.md").rename(tidied.docs / "Notes" / "A question.md")
    assert len(s.all()) == 3
    monkeypatch.setattr(srv, "store", s)
    tidied.docs.rename(tidied.docs.with_name("away"))
    assert len(s.all()) == 3 and topics.list_topics(s) == []
    said = [n["text"] for n in srv._notices() if str(tidied.docs) in n["text"]]
    assert len(said) == 1 and "The folder with your papers and notes is not where it was" in said[0] and "nothing goes to an AI" in said[0]
    for do in (lambda: s.get("a-note"), lambda: s.update("a-note", {"body": "x"}), lambda: s.create({"type": "note", "title": "New"})):
        with pytest.raises(OSError) as e:
            do()
        assert "is not where it was" in diskspace.not_saved(e.value) and not tidied.docs.exists()
    tidied.docs.with_name("away").rename(tidied.docs)
    s.all(), topics.list_topics(s)
    assert not [n for n in srv._notices() if str(tidied.docs) in n["text"]] and s.update("a-note", {"body": "x"})["body"] == "x"


def test_a_folder_that_holds_other_things_is_not_called_empty(tidied, tmp_path):
    from research_brain import paths
    tidied.docs.rename(tmp_path / "away")
    tidied.docs.mkdir()
    (tidied.docs / "my list.txt").write_text("x")
    with pytest.raises(paths.Away, match="has no folder named Notes in it"):
        tidied()
    (tidied.docs / "my list.txt").unlink()
    with pytest.raises(paths.Away, match="is empty"):
        tidied()


# ---------------------------------------------------------------- settings that are gone, and which library is yours
@pytest.fixture()
def two(tmp_path, monkeypatch):
    """A default library, and the one in use, "work", in a folder of its own."""
    from research_brain import fsio, paths, profiles
    monkeypatch.setenv("RB_DATA_DIR", str(tmp_path / "data"))
    for k in ("RB_VAULT", "RB_PROFILE"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setattr(fsio, "NOTICES", [])
    profiles.create("work", str(tmp_path / "Work"))
    profiles.select("work")
    paths.save_settings({"offline": False})
    return tmp_path / "Work"


@pytest.mark.parametrize("how", ["gone", "damaged while it runs", "damaged at a start"])
def test_the_library_you_chose_opens_also_when_the_settings_are_lost(two, how):
    """The default one was opened, unsaid, and the next saved setting dropped yours from the list."""
    from research_brain import fsio, paths, profiles
    f = paths.settings_path()
    if how == "gone":
        f.unlink()
        assert paths.resolve().vault == two and paths.settings_lost() and "adds it again" not in paths.settings_gone()
    else:
        f.write_bytes(b"\0" * 40)
    if how == "damaged at a start":
        with pytest.raises(paths.Unreadable) as e:
            paths.resolve()
        assert "delete it" in e.value.at_start()
        f.unlink()  # as it says
        assert paths.resolve().vault == two
    assert how != "gone" or [(p["name"], p["path"]) for p in profiles.list_profiles()["profiles"]][1] == ("work", str(two))
    paths.save_settings({"compact_level": "later"})
    assert paths.resolve().vault == two and "work" in profiles.names()
    assert paths.load_settings()["offline"] is True and "adds it again" not in fsio.NOTICES[-1]
    two.rename(two.with_name("Moved"))
    f.unlink()
    with pytest.raises(paths.Away) as e:  # says where to write the new place: in what is there
        paths.check(paths.resolve().vault)
    copy = f.with_name("libraries.json")
    assert str(copy) in e.value.at_start()
    copy.write_text(copy.read_text(encoding="utf-8").replace(two.name, "Moved"), encoding="utf-8")
    said = str(two.with_name("Moved"))
    assert str(paths.resolve().vault) == said


def test_when_the_list_of_libraries_is_lost_too_it_is_said_and_one_can_be_added_again(two):
    from research_brain import fsio, paths, profiles
    paths.settings_path().unlink()
    paths.settings_path().with_name("libraries.json").write_text("{", encoding="utf-8")
    assert paths.resolve().profile == "default" and "adds it again" in paths.settings_gone()
    assert profiles.create("work", str(two))["path"] == str(two)   # as it says
    assert "adds it again" in fsio.NOTICES[-1]
    profiles.select("work")
    assert paths.resolve().vault == two


def test_a_library_that_was_dropped_from_the_settings_does_not_come_back(two):
    from research_brain import paths
    paths.save_settings({"profile_paths": None, "active_profile": None})
    paths.settings_path().unlink()
    assert paths.resolve().profile == "default"


def test_memory_about_you_that_was_turned_off_stays_off_when_its_file_is_gone_or_wiped(client, srv):
    on = lambda: client.get("/api/memory/about").json()["on"]  # noqa: E731
    mem = srv.memory
    f = mem.root / "about.md"
    assert on()
    f.write_bytes(b"")
    assert on()  # it was never off
    client.put("/api/memory/about-on", json={"on": False})
    for lose in (f.unlink, lambda: f.write_bytes(b""), lambda: f.write_bytes(b"\0" * 90)):
        lose()
        assert not on() and not type(mem)(mem.root).about()["on"]   # also after a new start
    mem.add_about("Works on nozzles")
    assert not on() and mem.about_for_ai() == ""
    client.put("/api/memory/about-on", json={"on": True})
    f.unlink()
    assert on()


@pytest.mark.parametrize("left", [b"", b"\0" * 90, b"# About you\n\nWhat the AI rem", None])
def test_what_is_remembered_about_you_and_was_wiped_is_not_shown_as_nothing(client, srv, left):
    """The list was empty, nothing said why, and the next chat added its line to the wiped file, or started a new one."""
    from research_brain import memory
    mem, about = srv.memory, lambda: client.get("/api/memory/about").json()  # noqa: E731
    assert "error" not in about() and "remembers" not in notices(client)
    client.post("/api/memory/about", json={"text": "Studies iodine thrusters"})
    client.delete(f"/api/memory/about/{about()['items'][0]['id']}")
    assert "error" not in about() and "remembers" not in notices(client)  # nothing in it, and not wiped
    client.post("/api/memory/about", json={"text": "Studies iodine thrusters"})
    f = mem.root / "about.md"
    whole = f.read_bytes()
    lose = f.unlink if left is None else lambda: f.write_bytes(left)
    lose()
    assert "error" in type(mem)(mem.root).about(), "also after a new start"
    assert str(f) in about()["error"] and "remembers about you is not in its file" in notices(client)
    with pytest.raises(memory.MemoryError):
        mem.add_about("I study nozzles for my thesis", auto=True)
    assert not f.exists() if left is None else f.read_bytes() == left
    f.write_bytes(whole)
    assert [i["text"] for i in about()["items"]] == ["Studies iodine thrusters"] and "remembers" not in notices(client)
    lose()
    client.post("/api/memory/about", json={"text": "Works on nozzles"})  # as it says, to start anew
    assert "error" not in about() and "remembers" not in notices(client)
