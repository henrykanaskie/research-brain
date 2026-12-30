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
