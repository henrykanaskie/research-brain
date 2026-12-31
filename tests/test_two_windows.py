"""Two windows on the same thing: a save that never saw what is there now does not replace it without a word. The page's
side is tests/e2e/test_two_windows_words_e2e.py; a note's six long texts are in test_data_safety.py."""
from __future__ import annotations

import datetime as dt

import pytest
from fastapi.testclient import TestClient

from rb_app import load_server


@pytest.fixture()
def client(monkeypatch, tmp_path):
    monkeypatch.setenv("RB_DATA_DIR", str(tmp_path / "data"))
    with TestClient(load_server(monkeypatch, tmp_path, RB_MEMORY_WATCH="0", RB_WATCH="0").app) as c:
        yield c


def test_tags_given_in_two_windows_are_all_there(client):
    seen = client.post("/api/notes", json={"type": "note", "title": "N", "tags": ["one", "two"]}).json()
    url = f"/api/notes/{seen['id']}"

    def save(was, tags):
        return client.put(url, json={"tags": tags, "tags_was": was, "base_revs": seen["revs"]}).json()["tags"]
    assert save(["one", "two"], ["one", "two", "from a"]) == ["one", "two", "from a"]
    assert save(["one", "two"], ["two", "from b"]) == ["two", "from a", "from b"]
    assert save(["two", "from a", "from b"], ["two"]) == ["two"]
    assert save(["two"], ["b", "two"]) == ["b", "two"]           # nobody else changed them: as they were put
    assert save(["two"], ["two", "B"]) == ["b", "two"]           # the same tag twice is one
    assert client.put(url, json={"tags": ["only"]}).json()["tags"] == ["only"]  # a program that says nothing: as before


@pytest.mark.parametrize("field,a,b,shown", [
    ("saved_because", "reason a", "reason b", "reason a"), ("venue", "Venue A", "Venue B", "Venue A"), ("year", 2001, 2002, 2001),
    ("authors", ["Ann Other", "Bo Third"], ["Bo Third"], ["Ann Other", "Bo Third"]), ("url", "https://a.test", "https://b.test", "https://a.test")])
def test_a_line_of_a_paper_s_details_is_not_saved_over(client, field, a, b, shown):
    seen = client.post("/api/notes", json={"type": "paper", "title": "P", "body": "text"}).json()
    url = f"/api/notes/{seen['id']}"
    assert client.put(url, json={field: a, "base_revs": seen["revs"]}).status_code == 200
    r = client.put(url, json={field: b, "base_revs": seen["revs"]})
    assert r.status_code == 409 and r.json()["code"] == "stale_note" and r.json()["theirs"] == {field: shown}
    assert client.get(url).json()[field] == shown
    # mine after all: the other one is under Versions, and comes back whole
    assert client.put(url, json={field: b, "base_revs": seen["revs"], "force": True}).json()[field] == b
    v = client.get(url + "/versions").json()["versions"][0]
    assert client.get(f"{url}/versions/{v['id']}").json()["other"] == {field: shown}
    assert client.post(f"{url}/versions/{v['id']}/restore").json()[field] == shown
    # theirs: mine is kept the same way
    client.post(url + "/versions", json={"fields": {field: b}})
    v = client.get(url + "/versions").json()["versions"][0]
    assert client.get(f"{url}/versions/{v['id']}").json()["other"] == {field: b}


def test_a_title_given_up_is_what_its_version_shows(client):
    seen = client.post("/api/notes", json={"type": "note", "title": "First", "body": "same text"}).json()
    url = f"/api/notes/{seen['id']}"
    client.post(url + "/versions", json={"fields": {"title": "A title I thought about"}})
    v = client.get(url + "/versions").json()["versions"][0]
    assert v["preview"] == "A title I thought about"
    assert client.get(f"{url}/versions/{v['id']}").json()["other"] == {"title": "A title I thought about"}
    assert client.post(f"{url}/versions/{v['id']}/restore").json()["title"] == "A title I thought about"


def _about(client):
    x = client.post("/api/memory/about", json={"text": "I am one"}).json()
    return f"/api/memory/about/{x['id']}", "I am one", lambda: next(i["text"] for i in client.get("/api/memory/about").json()["items"])


def _finding(client):
    from research_brain import server
    nid = client.post("/api/notes", json={"type": "note", "title": "N", "body": "b", "private": False}).json()["id"]
    f = server.memory.remember("A finding of one", [nid])
    return f"/api/memory/findings/{f['id']}", "A finding of one", lambda: client.get("/api/memory").json()["findings"][0]["text"]


def _week(client):
    client.put("/api/weeks/settings", json={"on": True})
    y, w, _ = dt.date.today().isocalendar()
    wk = f"{y}-W{w:02d}"
    e = client.post(f"/api/weeks/{wk}/entries", json={"text": "An entry of one"}).json()["entry"]
    return f"/api/weeks/{wk}/entries/{e['id']}", "An entry of one", lambda: client.get(f"/api/weeks/{wk}").json()["entries"][0]["text"]


def _evidence(client):
    from research_brain import questions, server
    qid = client.post("/api/notes", json={"type": "question", "title": "What sets it?"}).json()["id"]
    questions._save(server.store, qid, {"items": [{"id": "e1", "key": "k1", "verdict": "new", "user_note": "A note of one"}]})
    return f"/api/questions/{qid}/evidence/e1", "A note of one", lambda: questions.load(server.store, qid)["items"][0]["user_note"]


@pytest.mark.parametrize("make", [_about, _finding, _week, _evidence])
def test_a_line_is_not_saved_over_and_the_answer_says_what_is_there(client, make):
    url, was, now = make(client)
    text = "user_note" if make is _evidence else "text"
    assert client.put(url, json={text: "What window one wrote", "was": was}).status_code == 200
    r = client.put(url, json={text: "What window two wrote", "was": was})
    assert r.status_code == 409 and r.json()["code"] == "changed" and r.json()["now"] == "What window one wrote" == now()
    assert client.put(url, json={text: "What window two wrote", "was": r.json()["now"]}).status_code == 200
    assert client.put(url, json={text: "What window two wrote", "was": was}).status_code == 200  # the same words: nothing to ask
    assert now() == "What window two wrote"


def test_a_name_or_a_footer_is_not_saved_over(client):
    ids = [client.post("/api/notes", json={"type": "paper", "title": f"P{i}"}).json()["id"] for i in range(3)]
    sub = client.post("/api/subsections", json={"name": "Sub", "ids": ids[:2]}).json()["id"]
    client.put("/api/slides/style", json={"footer": "old"})
    for method, url, field, was_field, was in (("PATCH", f"/api/subsections/{sub}", "name", "was", "Sub"),
                                               ("PUT", "/api/slides/style", "footer", "footer_was", "old")):
        assert client.request(method, url, json={field: "of one", was_field: was}).status_code == 200
        r = client.request(method, url, json={field: "of two", was_field: was})
        assert r.status_code == 409 and (r.json()["code"], r.json()["now"]) == ("changed", "of one")
        assert client.request(method, url, json={field: "of two", was_field: "of one"}).status_code == 200
    assert client.put("/api/slides/style", json={"head": "Georgia"}).json()["style"]["footer"] == "of two"


def test_a_line_deleted_somewhere_else_is_said_in_plain_words(client):
    for make in (_about, _finding, _week):
        url, was, _ = make(client)
        assert client.delete(url).status_code == 200
        r = client.put(url, json={"text": "What window two wrote", "was": was})
        assert r.status_code == 404 and "deleted somewhere else" in r.json()["detail"]
    pid = client.post("/api/notes", json={"type": "paper", "title": "P"}).json()["id"]
    client.post(f"/api/papers/{pid}/cards", json={"kind": "claim", "text": "first"})
    url = "/api/cards/" + client.get(f"/api/papers/{pid}/cards").json()["cards"][0]["id"]
    client.delete(url)
    assert "deleted somewhere else" in client.patch(url, json={"text": "x"}).json()["detail"]


def test_an_idea_card_is_not_saved_over(client):
    pid = client.post("/api/notes", json={"type": "paper", "title": "P"}).json()["id"]
    c = client.post(f"/api/papers/{pid}/cards", json={"kind": "claim", "text": "first"}).json()
    c = client.get(f"/api/papers/{pid}/cards").json()["cards"][0]
    url = f"/api/cards/{c['id']}"
    assert client.patch(url, json={"text": "long careful text", "was": c["rev"]}).status_code == 200
    r = client.patch(url, json={"text": "other", "was": c["rev"]})
    assert r.status_code == 409 and r.json()["now"] == "long careful text"
    assert client.patch(url, json={"text": "other", "was": r.json()["rev"]}).json()["text"] == "other"


def test_a_second_copy_is_told_once_each_time_there_is_one(client, tmp_path):
    from research_brain import server
    client.post("/api/notes", json={"type": "note", "title": "Plan", "body": "mine"})
    client.post("/api/topics", json={"name": "Reg", "description": "mine"})
    client.post("/api/memory/about", json={"text": "I study one thing"})

    def told():
        server.store.layout.scan()
        return {t["id"]: t["text"] for t in client.get("/api/status").json()["told"] if "second copy" in t["text"]}
    assert told() == {}
    for own, name in (("Plan.md", "Plan 2.md"), ("reg.md", "reg (conflicted copy).md"), ("about.md", "about-DESKTOP-1.md")):
        own = next(server.VAULT.rglob(own))
        copy = own.with_name(name)
        copy.write_text(own.read_text(encoding="utf-8"), encoding="utf-8")
        one = told()
        assert len(one) == 1 and f"“{name}” is a second copy of" in str(one) and f"“{own.name}”" in str(one)
        copy.write_text(copy.read_text(encoding="utf-8") + "\nlooked at\n", encoding="utf-8")
        assert told() == one             # still that one
        copy.unlink()
        assert told() == {}
        copy.write_text(own.read_text(encoding="utf-8"), encoding="utf-8")
        again = told()
        assert list(again.values()) == list(one.values()) and list(again) != list(one)
        copy.unlink()
        assert told() == {}


def test_two_programs_that_write_the_same_memory_file_at_once_both_finish(tmp_path, monkeypatch):
    """Where there is no lock between programs (Windows), each writes under a name of its own before it swaps its file in."""
    from research_brain import fsio, memory
    monkeypatch.setattr(memory, "fcntl", None)
    one, two = (memory.Memory(tmp_path / "memory", note_exists=lambda i: True) for _ in range(2))
    replace, inside = fsio.replace, []

    def meanwhile(src, dst, *a, **k):
        if not inside:
            inside.append(1)
            two._write("about.md", "two\n")
        return replace(src, dst, *a, **k)
    monkeypatch.setattr(fsio, "replace", meanwhile)
    one._write("about.md", "one\n")
    assert one.read("about.md") == "one\n" and not list((tmp_path / "memory").glob(".*.tmp"))


def test_a_save_that_names_another_library_is_refused_and_a_closing_one_is_known_to_be_saved(client):
    lib = client.get("/api/status").json()["vault"]
    note = client.post("/api/notes", json={"title": "Which library", "body": "v0", "library": lib}).json()
    url = f"/api/notes/{note['id']}"
    for r in (client.put(url, json={"body": "v1", "library": "/elsewhere", "leaving": {}, "kept_as": "a1"}),
              client.put("/api/notes/of-that-one", json={"body": "v1", "library": "/elsewhere", "leaving": {}, "kept_as": "a1"}),
              client.post("/api/notes", json={"title": "Not here", "library": "/elsewhere"}),
              client.post(f"{url}/versions", json={"fields": {"body": "that one's"}, "library": "/elsewhere"})):
        assert r.status_code == 409 and "another library open" in r.json()["detail"]
    assert client.get(url).json()["body"].strip() == "v0" and not client.get("/api/kept/a1").json()["saved"]
    stale = {"body": "mine", "base_revs": {"body": "older"}, "leaving": {}, "kept_as": "a2", "library": lib}
    assert client.put(url, json=stale).status_code == 409
    assert not client.get("/api/kept/a2").json()["saved"]
    assert client.put(url, json={"body": "v1", "leaving": {}, "kept_as": "a3", "library": lib}).status_code == 200
    assert client.get("/api/kept/a3").json()["saved"]


def test_a_window_of_another_library_changes_nothing(client):
    """The window says which library it opened with each request that writes (static/drafts.js)."""
    from urllib.parse import quote
    lib = client.get("/api/status").json()["vault"]
    paper = client.post("/api/notes", json={"type": "paper", "title": "Sheath", "body": "x"}).json()["id"]
    frag = client.post("/api/notes", json={"type": "fragment", "parent": paper, "quote": "q", "body": "mine"}).json()["id"]
    client.post(f"/api/papers/{paper}/cards", json={"kind": "claim", "text": "mine"})
    card = client.get(f"/api/papers/{paper}/cards").json()["cards"][0]["id"]

    def write(headers):
        return [client.request(m, url, json=body, headers=headers).status_code for m, url, body in (
            ("POST", "/api/notes", {"type": "fragment", "parent": paper, "quote": "theirs"}),
            ("PUT", f"/api/notes/{frag}", {"body": "theirs"}),
            ("PATCH", f"/api/fragments/{frag}", {"body": "theirs"}),
            ("POST", f"/api/papers/{paper}/cards", {"kind": "claim", "text": "theirs"}),
            ("PATCH", f"/api/cards/{card}", {"text": "theirs"}),
            ("DELETE", f"/api/cards/{card}", None),
            ("DELETE", f"/api/notes/{frag}", None))]
    assert write({"X-RB-Library": quote("/elsewhere/é", safe="")}) == [409] * 7
    assert client.get(f"/api/notes/{frag}").json()["body"].strip() == "mine"
    assert [c["text"] for c in client.get(f"/api/papers/{paper}/cards").json()["cards"]] == ["mine"]
    assert all(s < 300 for s in write({"X-RB-Library": quote(lib, safe="")}))
