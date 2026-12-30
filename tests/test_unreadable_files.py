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
