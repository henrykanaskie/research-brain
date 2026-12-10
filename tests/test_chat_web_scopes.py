"""Web search in every kind of chat (the globe by the question): the whole library, a region, a paper, an open
question, and General with attachments. With it on, the library passages go along as always and Claude Code gets
exactly the two web tools; a private item's text never goes; your own writing needs the one-time confirmation
first (409); the setting has to be on (403); another agent answers without searching and says so. The answer's
[[note]] citations go through the same citation check, apart from its web links. No real AI, no network.

Run:  .venv/bin/python -m pytest -q tests/test_chat_web_scopes.py
"""
import json

import pytest

from rb_app import add_paper as paper, load_server

SECRET = "quokka-zebra unpublished resonance trick"          # in private items only
OWN = "MY OWN IDEA about presheath ion acoustic turbulence"  # your own writing, marked shareable
PUBLISHED = "The Bohm criterion sets the ion speed at the sheath edge of a floating wall."
ANSWER = "The library says the sheath edge is sonic [[{a}]]. Newer work: [A 2025 study](https://doi.org/10.1000/xyz).\n\nWeb sources\n- [A 2025 study](https://doi.org/10.1000/xyz)"


@pytest.fixture()
def server(tmp_path, monkeypatch):
    srv = load_server(monkeypatch, tmp_path, RB_CITES_ON_IMPORT="0", RB_RECS_AUTO="0", RB_METADATA="0", RB_LIVE_CHAT="0")
    monkeypatch.setattr(srv.scholar, "lookup", lambda q: None)
    return srv


@pytest.fixture()
def client(server):
    from fastapi.testclient import TestClient
    return TestClient(server.app)


def _sse(text):
    out = []
    for block in text.split("\n\n"):
        ev = next((l[7:] for l in block.splitlines() if l.startswith("event: ")), None)
        data = next((l[6:] for l in block.splitlines() if l.startswith("data: ")), None)
        if ev and data:
            out.append((ev, json.loads(data)))
    return out


def _library(client):
    """A published paper in a region, a shareable note of yours and a shareable open question, and private things
    everywhere: a private note, a private note on the paper, a private paper in the same region."""
    a = paper(client, "Sheath formation at a floating wall", PUBLISHED, body=PUBLISHED + " Sheath sheath sheath.")
    own = client.post("/api/notes", json={"type": "note", "title": "My presheath idea", "body": OWN + " near the sheath."}).json()["id"]
    client.put(f"/api/notes/{own}", json={"private": False})
    q = client.post("/api/notes", json={"type": "question", "title": "Why is the sheath edge sonic?",
                                        "body": "An open question of mine about the sheath."}).json()["id"]
    client.put(f"/api/notes/{q}", json={"private": False})
    priv = client.post("/api/notes", json={"type": "note", "title": "Private sheath note", "body": f"{SECRET} for the sheath."}).json()["id"]
    on_paper = client.post("/api/notes", json={"type": "note", "parent": a, "title": "Private note on the sheath paper",
                                               "body": f"{SECRET}, noted on the sheath paper."}).json()["id"]
    hidden = paper(client, "Private sheath draft", f"{SECRET} in a draft about the sheath.")
    client.put(f"/api/notes/{hidden}", json={"private": True})
    slug = client.post("/api/topics", json={"name": "Sheaths", "members": [a, hidden]}).json()["slug"]
    assert client.get(f"/api/notes/{priv}").json().get("private") is not False
    return {"a": a, "own": own, "q": q, "priv": priv, "on_paper": on_paper, "hidden": hidden, "slug": slug}


def _scopes(L):
    return {"library": ("/api/chat/stream", {}),
            "region": ("/api/chat/stream", {"topics": [L["slug"]]}),
            "paper": ("/api/chat/stream", {"paper": L["a"]}),
            "question": ("/api/chat/stream", {"paper": L["q"]}),
            "general": ("/api/general/stream", {"attach": [L["a"], L["own"]]})}


@pytest.fixture()
def sent(server, monkeypatch):
    """What reaches Claude Code (the real privacy check runs first: agents.guard_send is not replaced)."""
    class Calls(list):
        fake = None
    calls = Calls()
    server.agents.set_active("claude")
    assert server._ai_agent().id == "claude"

    def fake(instruction, context="", system="", heartbeat=None, model=None, tools=None, effort=None):
        calls.append({"instruction": instruction, "context": context, "tools": tools})
        yield ANSWER.format(a=fake.cite)
    fake.cite = "none"
    monkeypatch.setattr(server.claude_cli, "ask_stream", fake)
    calls.fake = fake
    return calls


def _ask(client, url, scope, web, q="What sets the ion speed at the sheath edge?"):
    return client.post(url, json={"question": q, "history": [], **scope, **({"web": True} if web else {})})


def test_web_search_needs_the_setting_then_the_confirmation_in_every_scope(client, server, sent):
    L = _library(client)
    for name, (url, scope) in _scopes(L).items():
        r = _ask(client, url, scope, True)
        assert r.status_code == 403 and "Web search is off" in r.json()["detail"], name
    assert not sent
    client.put("/api/privacy/settings", json={"web_search": True})
    # your own writing would share the session with web search: asked first, and nothing is sent until then
    for name, (url, scope) in _scopes(L).items():
        r = _ask(client, url, scope, True)
        assert r.status_code == 409 and "Confirm first" in r.json()["detail"], name
    assert not sent
    # without the globe every scope answers as before, with no tools, and no confirmation is needed
    for name, (url, scope) in _scopes(L).items():
        r = _ask(client, url, scope, False)
        assert r.status_code == 200, (name, r.text)
        done = [d for e, d in _sse(r.text) if e == "done"]
        assert done and not done[0].get("web"), name
    assert sent and all(not c["tools"] for c in sent)
    assert all(SECRET not in c["instruction"] + c["context"] for c in sent)


def test_with_the_globe_on_the_library_goes_along_with_the_web_tools_and_private_text_never_does(client, server, sent, monkeypatch):
    L = _library(client)
    sent.fake.cite = L["a"]
    client.put("/api/privacy/settings", json={"web_search": True, "web_with_attachments": True})
    from research_brain import citecheck
    checked, real_check = [], citecheck.for_answer
    monkeypatch.setattr(citecheck, "for_answer", lambda answer, passages, *a: checked.append((answer, passages)) or real_check(answer, passages, *a))
    for name, (url, scope) in _scopes(L).items():
        del sent[:]
        del checked[:]
        r = _ask(client, url, scope, True)
        assert r.status_code == 200, (name, r.text)
        assert len(sent) == 1 and sent[0]["tools"] == ["WebSearch", "WebFetch"], name
        text = sent[0]["instruction"] + sent[0]["context"]
        # the library passages go along as in the same chat without web search...
        assert "Bohm criterion" in text or name == "question", name
        if name != "general":
            assert "Prefer the user's library" in sent[0]["instruction"] and "Web sources" in sent[0]["instruction"], name
        # ...and nothing private: not its text, not its id, not its title
        for k in ("priv", "on_paper", "hidden"):
            assert L[k] not in text, (name, k)
        assert SECRET not in text and "Private sheath" not in text and "Private note on" not in text, name
        done = [d for e, d in _sse(r.text) if e == "done"][0]
        assert done["web"] is True, name
        # the two kinds of source stay apart: the [[note]] citation is checked like any other, the link stays a link
        assert f"[[{L['a']}]]" in done["answer"] and "https://doi.org/10.1000/xyz" in done["answer"], name
        if name != "general":
            assert checked and checked[-1][0] == done["answer"], name  # the same citation check
            assert checked[-1][1] or name == "question", name      # against the passages that were sent
            assert all(s["id"] not in (L["priv"], L["on_paper"], L["hidden"]) for s in done.get("sources", [])), name
    # your own shareable writing does go along once confirmed (the whole library chat finds the note)
    del sent[:]
    _ask(client, "/api/chat/stream", {}, True, q="What about presheath ion acoustic turbulence?")
    assert OWN in sent[0]["context"]
    # the log of what was sent names no private item
    for e in client.get("/api/privacy/log").json()["entries"]:
        assert not e["private_items"] and not ({L["priv"], L["on_paper"], L["hidden"]} & set(e["items"]))
    assert any(e["purpose"] == "chat-web" for e in client.get("/api/privacy/log").json()["entries"])


def test_a_private_paper_or_note_cannot_be_asked_about_with_web_search(client, server, sent):
    L = _library(client)
    client.put("/api/privacy/settings", json={"web_search": True, "web_with_attachments": True})
    for nid in (L["hidden"], L["priv"]):
        r = _ask(client, "/api/chat/stream", {"paper": nid}, True)
        assert r.status_code == 403 and "private" in r.json()["detail"]
    assert not sent


def test_a_private_text_pasted_into_the_prompt_is_refused_by_the_privacy_check_with_web_search_on(client, server, sent, monkeypatch):
    """The last line of defence is unchanged: if private text got into a web prompt anyway, the send is refused."""
    L = _library(client)
    client.put("/api/privacy/settings", json={"web_search": True, "web_with_attachments": True})
    real = server._memory_block
    monkeypatch.setattr(server, "_memory_block", lambda: real() + f"See [[{L['priv']}]] and {L['hidden']}.\n")
    r = _ask(client, "/api/chat/stream", {}, True)
    assert r.status_code == 403 and not sent


def test_another_agent_answers_without_searching_and_says_so(client, server, monkeypatch):
    from test_privacy import FakeBackend, _use
    L = _library(client)
    client.put("/api/privacy/settings", json={"web_search": True})
    fb = _use(server, FakeBackend(script=["From the library only."] * 4))
    try:
        monkeypatch.setattr(server.claude_cli, "ask_stream", lambda *a, **k: pytest.fail("no web call for another agent"))
        for name, (url, scope) in list(_scopes(L).items())[:4]:
            r = _ask(client, url, scope, True)
            assert r.status_code == 200, (name, r.text)  # no confirmation either: nothing is searched
            done = [d for e, d in _sse(r.text) if e == "done"][0]
            assert done["answer"].startswith("*Fake pfake has no web search of its own") and not done.get("web"), name
            assert SECRET not in fb.prompts[-1], name
    finally:
        from research_brain import agents
        agents.unregister(fb.id)
