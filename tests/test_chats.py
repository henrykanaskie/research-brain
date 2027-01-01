"""Remembered conversations (app/chats.py) and Past chats kept as <key>~<stamp>, asking about the papers in a topic
or two, the general chat (attachments, web search and the papers a web answer names, app/finder.py from_answer),
the folder chooser, and continuing a conversation on the phone.

Run:  .venv/bin/python -m pytest -q tests/test_chats.py
"""
import pytest

from rb_app import add_paper as paper, load_server


@pytest.fixture()
def server(tmp_path, monkeypatch):
    srv = load_server(monkeypatch, tmp_path, RB_CITES_ON_IMPORT="0", RB_RECS_AUTO="0")
    monkeypatch.setattr(srv.scholar, "lookup", lambda q: None)
    return srv


@pytest.fixture()
def client(server):
    from fastapi.testclient import TestClient
    return TestClient(server.app)


def test_a_conversation_is_remembered_older_turns_condensed_and_past_chats_kept(client, server):
    """A long conversation keeps the last KEEP messages (trimmed) plus a summary that goes to the agent; a new
    conversation forgets it; earlier conversations are kept under a stamped key, with long abstracts cut."""
    from research_brain import chats
    msgs = []
    for i in range(30):
        msgs += [{"role": "user", "content": f"Question number {i} about sheaths?"},
                 {"role": "assistant", "content": f"Answer {i}. The sheath forms because ions accelerate. " + "x " * 50,
                  "sources": [{"id": "a", "title": "A", "score": 1}], "passages": [{"text": "big" * 1000}]}]
    r = client.put("/api/chats/library", json={"messages": msgs, "title": "Whole library"})
    assert r.status_code == 200
    d = client.get("/api/chats/library").json()
    assert len(d["messages"]) == chats.KEEP and d["messages"][0]["role"] == "user"
    assert d["messages"][-1]["content"].startswith("Answer 29")
    assert "passages" not in d["messages"][-1] and d["messages"][-1]["sources"] == [{"id": "a", "title": "A"}]
    assert "Question number 0" in d["summary"] and "→ A: Answer 0." in d["summary"]
    assert len(d["summary"]) <= chats.SUMMARY_CHARS
    # the list says what's there
    rows = client.get("/api/chats").json()
    assert rows[0]["key"] == "library" and rows[0]["summarised"] and rows[0]["count"] == chats.KEEP
    # the summary goes to the agent with the recent messages
    paper(client, "Sheath paper", "sheath ions")
    instruction, context, _ = server._chat_prompt(server.ChatIn(question="And now?", history=d["messages"][-4:], thread="library"))
    assert "Earlier in this conversation, condensed" in context and "Question number 0" in context
    # New conversation: empty, and the one that was is in Past chats
    client.put("/api/chats/library", json={"messages": []})
    assert client.get("/api/chats/library").json()["messages"] == []
    assert [(t["key"][:8], t["count"]) for t in client.get("/api/chats").json()] == [("library~", chats.KEEP)]

    # Past chats: the earlier conversation is kept as <key>~<stamp>
    msgs = [{"role": "user", "content": "What is a cross section?"},
            {"role": "assistant", "content": "An effective area.", "papers": [
                {"id": "x1", "key": "external:doi:10.1000/aaa", "title": "Paper A", "paper": {"doi": "10.1000/aaa", "abstract": "y" * 5000},
                 "status": "deck", "library_id": ""}]}]
    assert client.put("/api/chats/general", json={"messages": msgs, "title": "General"}).status_code == 200
    assert client.put("/api/chats/general~lx3k9a01", json={"messages": msgs[:1] + [{"role": "assistant", "content": "Old."}],
                                                            "title": "General"}).status_code == 200
    keys = {t["key"] for t in client.get("/api/chats").json()}
    assert {"general", "general~lx3k9a01"} <= keys
    got = client.get("/api/chats/general").json()["messages"][1]
    assert got["papers"][0]["title"] == "Paper A" and len(got["papers"][0]["paper"]["abstract"]) == 1500
    assert client.delete("/api/chats/general~lx3k9a01").status_code == 200
    assert "general~lx3k9a01" not in {t["key"] for t in client.get("/api/chats").json()}


def _msgs(*said, **v):
    """("u1", "a1") or ("a1", "its text"): messages by their ids, a question or an answer by its first letter."""
    return [{"role": "user" if i[0] == "u" else "assistant", "id": i, "content": t, **({"v": v[i]} if i in v else {})}
            for i, t in ((x, f"say {x}") if isinstance(x, str) else x for x in said)]


def _ids(d):
    return [m["id"] for m in d["messages"]]


def test_two_windows_on_one_conversation_keep_what_both_said(client):
    """Each window saves its whole conversation: the second one's save took out what the first had asked meanwhile."""
    def put(*said, gone=(), **v):
        return client.put("/api/chats/library", json={"messages": _msgs(*said, **v), "gone": list(gone)}).json()

    put("u1", "a1")
    put("u1", "a1", "u2", "a2")
    r = put("u1", "a1", "u3", "a3")
    assert _ids(r) == ["u1", "a1", "u2", "a2", "u3", "a3"] and r["names"] == {}
    # A goes on without knowing of B's: again both, each once
    r = put("u1", "a1", "u2", "a2", "u4", "a4")
    assert _ids(r) == ["u1", "a1", "u2", "a2", "u3", "a3", "u4", "a4"] == _ids(client.get("/api/chats/library").json())
    # a deck changed in one window, and a question taken out: the other window, which only asks on, brings neither back
    put("u1", ("a1", "a deck, edited"), gone=["u2", "a2"], a1={"A": 1})
    r = put("u1", "a1", "u2", "a2", "u3", "a3", "u5", "a5")
    assert _ids(r) == ["u1", "a1", "u3", "a3", "u4", "a4", "u5", "a5"] and r["messages"][1]["content"] == "a deck, edited"


def test_the_later_edit_counts_and_only_two_from_one_text_are_both_kept(client):
    """An edit of an answer was told from its text: edited in turn in two windows, a deck was there once for every turn."""
    def put(text, **v):
        return client.put("/api/chats/library", json={"messages": _msgs("u1", ("a1", text), a1=v), "gone": []}).json()

    def kept():
        return [(m["id"], m["content"]) for m in client.get("/api/chats/library").json()["messages"][1:]]
    put("made")
    put("A", A=1)
    put("A, B", A=1, B=2)
    put("A, B, A", A=3, B=2)
    assert kept() == [("a1", "A, B, A")]
    put("A, B", A=1, B=2)                       # an older one, sent again or late
    assert kept() == [("a1", "A, B, A")]
    for text, n in (("mine", 4), ("mine too", 5), ("mine too", 5)):  # made from "A, B" as the other window had it, and its replies were lost
        r = put(text, A=1, B=n)
        assert kept() == [("a1", "A, B, A"), ("a1.B", text)] and r["names"] == {"a1": "a1.B"}
    # both edit the first one again: the one that B had put beside it stays as it is
    put("A again", A=7, B=2)
    for _ in range(2):
        assert put("B again", A=3, B=6)["names"] == {"a1": "a1.B-"}
        assert sorted(kept()) == [("a1", "A again"), ("a1.B", "mine too"), ("a1.B-", "B again")]
    put("the same change", A=8, B=2)
    assert put("the same change", A=7, B=8)["names"] == {} and kept()[0] == ("a1", "the same change") and len(kept()) == 3
    put("the same change, and A goes on", A=9, B=2)   # with its reply still to come
    assert kept()[0] == ("a1", "the same change, and A goes on") and len(kept()) == 3


def test_a_new_chat_puts_away_what_another_window_went_on_with(client):
    def put(*said, **kw):
        return client.put("/api/chats/library", json={"messages": _msgs(*said), "gone": [], **kw}).json()

    def there():
        return {t["key"].partition("~")[0] + "~" * ("~" in t["key"]): _ids(client.get(f"/api/chats/{t['key']}").json()) for t in client.get("/api/chats").json()}
    put("u1", "a1")
    put("u1", "a1", "u2", "a2")
    assert client.post("/api/chats/library/put-away", json={"ids": ["u1", "a1"]}).json()["key"]
    assert there() == {"library~": ["u1", "a1", "u2", "a2"]}
    # a window that had not heard goes on: it is the current one again; not when another was begun, which it does not get into
    assert _ids(put("u1", "a1", "u3", "a3")) == ["u1", "a1", "u2", "a2", "u3", "a3"]
    assert list(there()) == ["library"]
    client.post("/api/chats/library/put-away", json={"ids": ["u1"]})
    put("u8", "a8")
    r = put("u1", "a1", "u4", "a4")
    assert r["key"].startswith("library~") and _ids(r)[-2:] == ["u4", "a4"]
    assert there()["library"] == ["u8", "a8"]
    assert put("u1", "a1")["key"] == "library"                   # nothing new: it is told what is here now
    assert client.post("/api/chats/library/put-away", json={"ids": ["u1"]}).json()["key"] == ""   # New chat in it: this one stays
    assert _ids(put("u9", begun=True)) == ["u9"] and ["u8", "a8"] in [_ids(client.get(f"/api/chats/{t['key']}").json()) for t in client.get("/api/chats").json()]
    # one of Past chats is the current one again, and this one goes there
    away = next(t["key"] for t in client.get("/api/chats").json() if t["first"] == "say u8")
    assert _ids(client.post(f"/api/chats/{away}/reopen").json()) == ["u8", "a8"] == _ids(client.get("/api/chats/library").json())
    assert client.post(f"/api/chats/{away}/reopen").status_code == 400
    assert sorted(t["first"] for t in client.get("/api/chats").json()) == ["say u1", "say u8", "say u9"]


def test_a_conversation_kept_by_an_earlier_version(client, server):
    """Its messages have no ids: they get the same ones wherever it is read. A window of that version sends them without."""
    import json
    old = [{"role": r, "content": c} for r, c in (("user", "go on"), ("assistant", "one"), ("user", "go on"), ("assistant", "two\n```slides\n# A\n- b\n```"))]
    client.put("/api/chats/library", json={"messages": old})
    f = next(server.store.root.rglob("state/chats/library.json"))
    f.write_text(json.dumps({"title": "t", "summary": "", "messages": old, "updated": 1000.0}), encoding="utf-8")
    one, two = (client.get("/api/chats/library").json()["messages"] for _ in range(2))
    assert one == two and len({m["id"] for m in one}) == 4
    a = [*one[:1], {**one[1], "content": "one, edited", "v": {"A": 1}}, *one[2:]]
    client.put("/api/chats/library", json={"messages": a, "gone": []})
    r = client.put("/api/chats/library", json={"messages": [*one, *_msgs("u5", "a5")], "gone": []}).json()
    assert [m["content"] for m in r["messages"]] == ["go on", "one, edited", "go on", old[3]["content"], "say u5", "say a5"]
    # the window of the earlier version: what it edits and asks is kept, and its ids stay for the others
    plain = [{"role": m["role"], "content": m["content"]} for m in r["messages"]]
    plain[3]["content"] = there = "two\n```slides\n# A\n- b, edited there\n```"
    got = client.put("/api/chats/library", json={"messages": plain + [{"role": "user", "content": "more"}]}).json()["messages"]
    assert [m["id"] for m in got[:6]] == [m["id"] for m in r["messages"]] and got[3]["content"] == there and len(got) == 7
    late = client.put("/api/chats/library", json={"messages": r["messages"], "gone": []}).json()["messages"]
    assert late == got
    # its New chat: a copy for Past chats, then nothing. What another window had said meanwhile is not lost with it
    client.put("/api/chats/library", json={"messages": [*got, *_msgs("u6")], "gone": []})
    client.put("/api/chats/library~lx3k9a01", json={"messages": [{"role": m["role"], "content": m["content"]} for m in got]})
    client.put("/api/chats/library", json={"messages": []})
    assert client.get("/api/chats/library").json()["messages"] == []
    assert sorted(t["count"] for t in client.get("/api/chats").json()) == [7, 8]


def _earlier(client, *said, key="library"):
    """A window of an earlier version saves: the whole conversation as it has it, without ids."""
    r = client.put(f"/api/chats/{key}", json={"messages": [{k: m[k] for k in ("role", "content", "pin") if k in m} for m in _msgs(*said)]})
    assert r.status_code == 200
    return r.json()


def _kept(client):
    """{the conversation: what is said in it}, those in Past chats by their number."""
    keys = sorted(t["key"] for t in client.get("/api/chats").json())
    return {k if "~" not in k else f"past {i}": [m["content"] for m in client.get(f"/api/chats/{k}").json()["messages"]] for i, k in enumerate(keys)}


def test_the_same_words_twice_in_a_window_of_an_earlier_version_are_two_messages(client):
    """The second "go on" had the id of the first: it was shown in its place, and asked again it took the first one away."""
    first, more = [("u", "go on"), ("a", "A1")], [("u", "x"), ("a", "A2"), ("u", "go on")]
    _earlier(client, *first)
    got = _earlier(client, *first, *more)["messages"]
    assert [m["content"] for m in got] == ["go on", "A1", "x", "A2", "go on"] and len({m["id"] for m in got}) == 5
    again = client.put("/api/chats/library", json={"messages": [*got[:4], *_msgs(("u9", "go on"), "a9")], "gone": [got[4]["id"]]}).json()
    assert [m["content"] for m in again["messages"]] == ["go on", "A1", "x", "A2", "go on", "say a9"]


def test_the_same_words_again_and_again_in_a_long_conversation_of_an_earlier_version(client):
    from research_brain import chats
    said = []
    for i in range(chats.KEEP):
        said += [("u", "go on"), ("a", f"part {i}.")]
        got = _earlier(client, *said)
        assert [m["content"] for m in got["messages"]] == [t for _, t in said][-chats.KEEP:] and len(set(_ids(got))) == len(got["messages"]), i
    assert got["summary"].count("go on") == chats.KEEP // 2
    # a window that has the last of it only, and says the same words
    tail = [(m["role"][0], m["content"]) for m in got["messages"]]
    assert [m["content"] for m in _earlier(client, *tail, ("u", "go on"))["messages"]][-2:] == [tail[-1][1], "go on"]


def test_a_window_of_an_earlier_version_keeps_what_others_said(client):
    """It sends the conversation as it has it: what newer windows said in it meanwhile was gone with that."""
    _earlier(client, "u1", "a1")
    had = client.get("/api/chats/library").json()["messages"]
    client.put("/api/chats/library", json={"messages": [*had, *_msgs("u2", "a2")], "gone": []})
    for _ in range(2):
        _earlier(client, "u1", "a1", "u3")
        _earlier(client, "u1", "a1", "u3", "a3")
    assert _kept(client) == {"library": ["say u1", "say a1", "say u2", "say a2", "say u3", "say a3"]}


@pytest.mark.parametrize("asked", ["u7", "u1"])
def test_another_conversation_from_a_window_of_an_earlier_version_goes_beside_the_one_that_is_there(client, asked):
    """Version 3.1.0 starts a paper's conversation empty when it is not in the browser: the first question there, also when
    it is one that had been asked, took the place of the whole conversation."""
    client.put("/api/chats/paper-p", json={"messages": _msgs("u1", "a1", "u2", "a2"), "gone": []})
    _earlier(client, (asked, f"say {asked}"), key="paper-p")
    for n in (7, 8, 9):
        _earlier(client, (asked, f"say {asked}"), *(f"a{i}" for i in range(7, n + 1)), key="paper-p")
    assert _kept(client) == {"paper-p": [f"say {asked}", "say a7", "say a8", "say a9"], "past 1": ["say u1", "say a1", "say u2", "say a2"]}


@pytest.mark.parametrize("more", [0, 30])   # (30: it is in the condensed part)
def test_the_same_answer_to_another_question_is_another_one(client, more):
    there = ["u3", ("a3", "Yes."), *(x for i in range(4, 4 + more) for x in (f"u{i}", f"a{i}"))]
    _earlier(client, *there)
    for said in (["u1"], ["u1", ("a1", "Yes.")], ["u1", ("a1", "Yes."), "u2"]):
        _earlier(client, *said)
    kept = _kept(client)
    assert kept["library"] == ["say u1", "Yes.", "say u2"] and len(kept) == 2 and kept["past 1"][-1] == (f"say a{3 + more}" if more else "Yes.")


def test_two_windows_of_an_earlier_version_with_a_conversation_each(client):
    for i in range(1, 4):
        for w in (10, 20):
            _earlier(client, *(f"{x}{w + n}" for n in range(1, i + 1) for x in "ua"))
    assert sorted(_kept(client).values()) == [[f"say {x}{w + n}" for n in (1, 2, 3) for x in "ua"] for w in (10, 20)]


def test_past_chats_in_a_window_of_an_earlier_version(client):
    """It opens one: a copy of the one that is there, then the other in its place, and that is deleted in Past chats."""
    one, two = ("u1", "a1"), ("u2", "a2")
    _earlier(client, *one, key="library~lx3k9a01")
    _earlier(client, *two)
    client.put("/api/chats/library", json={"messages": [*client.get("/api/chats/library").json()["messages"], *_msgs("u3")], "gone": []})
    _earlier(client, *two, key="library~lx3k9a02")
    _earlier(client, *one)
    client.delete("/api/chats/library~lx3k9a01")
    there = _kept(client)
    assert there.pop("library") == ["say u1", "say a1"] and ["say u2", "say a2", "say u3"] in there.values()
    # New chat there, with nothing in it: what another window asked meanwhile is not gone with it
    _earlier(client)
    assert client.get("/api/chats/library").json()["messages"] == [] and ["say u1", "say a1"] in _kept(client).values()


def test_an_edited_answer_and_a_window_of_an_earlier_version(client):
    """It has the slides from before the edit: they do not take the edited ones' place, nor stand beside them. What is edited there too does."""
    deck = "Here\n```slides\n# One\n- a\n- b\n```"
    _earlier(client, "u1", ("a", deck))
    q, a = client.get("/api/chats/library").json()["messages"]
    new = deck.replace("- b", "- b new")
    client.put("/api/chats/library", json={"messages": [q, {**a, "content": new, "v": {"W": 5}, "pin": {"b": 0}, "did": 5}], "gone": []})
    for _ in range(2):
        got = _earlier(client, "u1", ("a", deck), "u2")["messages"]
        assert [m["content"] for m in got] == ["say u1", new, "say u2"] and got[1]["pin"] == {"b": 0}
    for there in ("- a there", "- a there, and more"):
        got = _earlier(client, "u1", ("a", deck.replace("- a", there)), "u2")["messages"]
        assert [m["content"] for m in got] == ["say u1", new, deck.replace("- a", there), "say u2"]


def test_what_is_pinned_in_a_condensed_part_comes_back_with_its_question(client):
    from research_brain import chats
    had = _msgs(*(x for i in range(chats.KEEP) for x in (f"u{i}", f"a{i}")))
    client.put("/api/chats/library", json={"messages": had, "gone": []})
    for i, both in ((5, ["u2", "a2"]), (8, ["u4", "a4"])):   # an answer, and a question
        had[i].update(pin={"b": 0}, did=i)
        got = _ids(client.put("/api/chats/library", json={"messages": had, "gone": []}).json())
        assert [x for x in got if x in both] == both, got
    assert got[:4] == ["u2", "a2", "u4", "a4"] and len(got) == chats.KEEP + 4


def test_a_conversation_an_earlier_version_saved_meanwhile(client):
    """It takes the ids off the file. A window of this version that was open all the while has every message once."""
    import json

    from research_brain import chats, server
    had = _msgs(*(x for i in range(chats.KEEP) for x in (f"u{i}", f"a{i}")))
    client.put("/api/chats/library", json={"messages": had, "gone": []})
    f = next(server.store.root.rglob("state/chats/library.json"))
    d = json.loads(f.read_text(encoding="utf-8"))
    plain = [{"role": m["role"], "content": m["content"]} for m in d["messages"]]
    f.write_text(json.dumps({"title": "", "summary": d["summary"] + "\n- Q: say u20 → A: say a20", "updated": d["updated"],
                             "messages": [*plain[2:], {"role": "user", "content": "asked there"}, {"role": "assistant", "content": "answered there"}]}), encoding="utf-8")
    mine, names = [*had, *_msgs("u99", "a99")], {}
    for _ in range(2):
        mine = [{**m, "id": names.get(m["id"], m["id"])} for m in mine]
        r = client.put("/api/chats/library", json={"messages": mine, "gone": []}).json()
        names = r["names"]
        said = [m["content"] for m in r["messages"]]
        assert len(said) == len(set(said)) == chats.KEEP and {"asked there", "answered there", "say u99", "say a99"} <= set(said)
        assert sorted(ln for ln in set(r["summary"].splitlines()) if r["summary"].splitlines().count(ln) > 1) == []


def test_what_the_windows_need_does_not_reach_an_ai(client):
    """The id of a message and what is known of its edits are for the windows only."""
    client.put("/api/chats/library", json={"messages": _msgs("u1", ("a1", "text"), a1={"window77": 5}), "gone": []})
    msgs = client.get("/api/chats/library").json()["messages"]
    assert msgs[1]["v"] == {"window77": 5}
    text = client.post("/api/chats/library/handoff", json={"messages": msgs}).json()["text"]
    assert "say u1" in text and "window77" not in text and "a1" not in text


def test_an_old_question_is_condensed_once_however_often_the_chat_is_saved(client, server):
    """An open window sends its whole conversation with every save. Every message past the newest KEEP was added to the
    summary again each time, and soon the summary was a few of them over and over, and the first ones were gone."""
    from research_brain import chats
    msgs = [{"role": "user" if i % 2 == 0 else "assistant", "content": f"message {i}."} for i in range(chats.KEEP + 4)]
    for more in range(6):
        msgs += [{"role": "user", "content": f"later {more}?"}, {"role": "assistant", "content": f"answer {more}!"}]
        r = client.put("/api/chats/library", json={"messages": msgs}).json()
    assert len(r["messages"]) == chats.KEEP
    assert [r["summary"].count(f"Q: message {i}.") for i in range(0, 16, 2)] == [1] * 8, r["summary"]


def test_conversation_names_are_checked(client):
    for key in ("../../etc", "Library", "paper-", "topics-a+b+c+d+e+f+g+h+i+j"):
        assert client.put(f"/api/chats/{key}", json={"messages": []}).status_code in (400, 404), key
    assert client.get("/api/chats/paper-..").status_code in (400, 404)
    assert client.put("/api/chats/general~BAD", json={"messages": [{"role": "user", "content": "q"}]}).status_code == 400


def test_no_conversation_goes_without_you(server):
    """Past 150 conversations, or 3 million characters in all, the oldest were deleted without a word, and one that was longer
    than that by itself deleted every other and then itself."""
    from research_brain import chats
    for i in range(160):
        chats.save(server.store, f"paper-p{i}", _msgs("u1", "a1"), gone=[])
    page = "```page\n" + "x" * 390_000 + "\n```"
    said = [x for i in range(9) for x in (f"u{i}", (f"a{i}", page))]
    assert len(chats.save(server.store, "library", _msgs(*said), gone=[])["messages"]) == 18
    assert {t["key"]: t["count"] for t in chats.list_threads(server.store)} == {**{f"paper-p{i}": 2 for i in range(160)}, "library": 18}


def test_asking_about_topics_uses_only_their_papers(client, server):
    """A chat about topics sees only their papers (your summary standing for a paper), through the API too,
    and an empty topic is refused."""
    a = paper(client, "Sheath formation at a floating wall", "ion acceleration sheath presheath Bohm criterion")
    b = paper(client, "Secondary electron emission in Hall thrusters", "wall material secondary electron emission sheath")
    c = paper(client, "Transformers for language modelling", "attention tokens sheath")  # another topic
    client.put(f"/api/notes/{a}", json={"summary": "Ions reach the Bohm speed before the wall."})
    t1 = client.post("/api/topics", json={"name": "Sheaths", "members": [a]}).json()["slug"]
    t2 = client.post("/api/topics", json={"name": "Thruster walls", "members": [b]}).json()["slug"]
    client.post("/api/topics", json={"name": "Language models", "members": [c]})
    instruction, context, extra = server._chat_prompt(server.ChatIn(question="What do these say about the sheath?",
                                                                     topics=[t1, t2]))
    assert "“Sheaths”" in instruction and "“Thruster walls”" in instruction
    assert "PAPERS IN SCOPE (2 in the regions Sheaths, Thruster walls)" in context
    assert f"[[{a}]]" in context and f"[[{b}]]" in context and f"[[{c}]]" not in context
    assert "Ions reach the Bohm speed" in context  # your summary stands for the paper in the overview
    assert {s["id"] for s in extra["sources"]} <= {a, b}
    # through the API, too
    r = client.post("/api/chat", json={"question": "Compare them", "topics": [t1, t2], "thread": f"topics-{t1}+{t2}"})
    assert r.status_code == 200 and r.json()["topics"] == [t1, t2]
    # an empty topic says so
    t3 = client.post("/api/topics", json={"name": "Empty"}).json()["slug"]
    assert client.post("/api/chat", json={"question": "Anything?", "topics": [t3]}).status_code == 400


def _sse(text):
    import json as _j
    out = []
    for block in text.split("\n\n"):
        ev = next((l[7:] for l in block.splitlines() if l.startswith("event: ")), None)
        data = next((l[6:] for l in block.splitlines() if l.startswith("data: ")), None)
        if ev and data:
            out.append((ev, _j.loads(data)))
    return out


def test_general_chat_leaves_out_the_library_and_web_search_is_off_until_turned_on(client, server):
    """The general chat sends no library content, refuses a private attachment, and refuses web search until
    the setting is on (then needs Claude Code); the setting can be turned off again."""
    paper(client, "Secret sheath paper", "a very particular phrase about sheaths")
    r = client.post("/api/general/stream", json={"question": "What is a Debye length?"})
    evs = _sse(r.text)
    done = [d for e, d in evs if e == "done"]
    assert done and done[0]["web"] is False
    assert "particular phrase" not in done[0]["answer"]  # no library content goes along

    note = client.post("/api/notes", json={"type": "note", "title": "Private idea", "body": "secret"}).json()["id"]
    client.put(f"/api/notes/{note}", json={"private": True})
    assert client.post("/api/general/stream", json={"question": "Thoughts?", "attach": [note]}).status_code == 403

    r = client.post("/api/general/stream", json={"question": "Latest on Hall thrusters?", "web": True})
    assert r.status_code == 403 and "Web search is off" in r.json()["detail"]
    s = client.put("/api/privacy/settings", json={"web_search": True}).json()
    assert s["settings"]["web_search"] is True
    r = client.post("/api/general/stream", json={"question": "Latest on Hall thrusters?", "web": True})
    if server._ai_agent() and server._ai_agent().id == "claude":
        assert r.status_code == 200 and any(e == "done" for e, _ in _sse(r.text))
    else:
        assert r.status_code == 400 and "Claude Code" in r.json()["detail"]
    client.put("/api/privacy/settings", json={"web_search": False})
    assert client.get("/api/privacy").json()["settings"]["web_search"] is False


def test_web_calls_get_exactly_the_web_tools(monkeypatch):
    """A web call passes only WebSearch and WebFetch to Claude Code and the session guard allows only those;
    an ordinary call has no tools at all."""
    from research_brain import claude_cli
    seen = {}

    def fake_run(cmd, stdin, env, state, heartbeat):
        seen["cmd"], seen["allowed"] = cmd, state.get("allowed")
        state["ok"] = True
        yield "answer"
    monkeypatch.delenv("RB_FAKE_CLAUDE", raising=False)
    monkeypatch.setattr(claude_cli, "find_claude", lambda: "/usr/bin/claude")
    monkeypatch.setattr(claude_cli, "_run_stream", fake_run)
    assert "".join(claude_cli.ask_stream("i", "c", tools=["WebSearch", "WebFetch", "Bash"])) == "answer"
    cmd = seen["cmd"]
    assert cmd[cmd.index("--tools") + 1] == "WebSearch,WebFetch"  # Bash is never passed through
    assert seen["allowed"] == frozenset({"WebSearch", "WebFetch"})
    # the guard: the session may report only those
    claude_cli.check_init({"tools": ["WebSearch", "WebFetch"]}, seen["allowed"])
    with pytest.raises(claude_cli.ToolGuardError):
        claude_cli.check_init({"tools": ["WebSearch", "Bash"]}, seen["allowed"])
    # and an ordinary call still has no tools at all
    list(claude_cli.ask_stream("i", "c"))
    assert seen["cmd"][seen["cmd"].index("--tools") + 1] == "" and seen["allowed"] is None


def test_attachments_in_general_chat(client, server, monkeypatch):
    """Attached items go along in full without web search; with web search only a published paper's public
    parts go along, and your own writing needs a confirmation setting first."""
    sent = {}

    def fake_sse(instruction, context, finish, purpose="ask", sources=None, typed=0):
        sent.update(instruction=instruction, context=context, web=False)
        yield "event: done\ndata: {}\n\n"

    def fake_web(instruction, context, system="", heartbeat=None, model=None, tools=None, effort=None):
        sent.update(instruction=instruction, context=context, web=True, tools=tools)
        yield "answer"
    monkeypatch.setattr(server, "_claude_sse", fake_sse)
    monkeypatch.setattr(server.claude_cli, "ask_stream", fake_web)

    class Claude:
        id, name = "claude", "Claude Code"
    monkeypatch.setattr(server, "_ai_agent", lambda: Claude())
    monkeypatch.setattr(server.agents, "guard_send", lambda b, purpose, i, c, **k: [i, c])

    a = paper(client, "Sheath formation at a floating wall", "Published abstract about the Bohm criterion.")
    client.put(f"/api/notes/{a}", json={"summary": "MY OWN SUMMARY of the sheath paper."})
    note = client.post("/api/notes", json={"type": "note", "title": "My idea", "body": "MY OWN IDEA about presheaths."}).json()["id"]
    client.put(f"/api/notes/{note}", json={"private": False})  # notes are private by default; this one is shared

    # nothing attached: just the question
    client.post("/api/general/stream", json={"question": "What is a sheath?"})
    assert "Bohm criterion" not in sent["context"] and "MY OWN" not in sent["context"]
    # attached, no web: everything, your summary too
    client.post("/api/general/stream", json={"question": "Explain the sheath", "attach": [a, note]})
    assert "MY OWN SUMMARY" in sent["context"] and "MY OWN IDEA" in sent["context"] and f"[[{a}]]" in sent["context"]
    assert "ATTACHED" in sent["context"] and "attached items" in sent["instruction"]

    client.put("/api/privacy/settings", json={"web_search": True})
    # web + a published paper only: no confirmation, and only the published parts go along
    r = client.post("/api/general/stream", json={"question": "Newer work on this?", "web": True, "attach": [a]})
    assert r.status_code == 200 and sent["web"] and sent["tools"] == ["WebSearch", "WebFetch"]
    assert "Bohm criterion" in sent["context"] and "MY OWN SUMMARY" not in sent["context"]
    # web + your own note: asks you to confirm first
    r = client.post("/api/general/stream", json={"question": "Is my idea new?", "web": True, "attach": [note]})
    assert r.status_code == 409
    # confirmed: your writing goes along too
    client.put("/api/privacy/settings", json={"web_with_attachments": True})
    r = client.post("/api/general/stream", json={"question": "Is my idea new?", "web": True, "attach": [a, note]})
    assert r.status_code == 200 and "MY OWN IDEA" in sent["context"] and "MY OWN SUMMARY" in sent["context"]


def _row(title, doi="", arxiv=""):
    return {"title": title, "doi": doi, "arxiv": arxiv, "year": 2024, "authors": ["A. Author"], "venue": "J. Test",
            "access": "closed", "url": f"https://doi.org/{doi}" if doi else "", "abstract": "An abstract."}


def test_papers_named_in_a_web_answer_go_on_deck(client, server):
    """DOIs and arXiv ids are found in an answer's text (deduplicated); the papers named go On deck, linked to the
    library copy when there is one; dismissed ones aren't shown again and a repeat makes no new search."""
    from research_brain import finder
    text = ("See [Bray](https://doi.org/10.1103/PhysRevA.65.042708), arXiv:2401.01234v2, "
            "https://arxiv.org/abs/2401.01234 again, iopscience.iop.org/article/10.1088/1361-6455/ab1234/pdf, "
            "and https://doi.org/10.48550/arXiv.2312.00001.")
    assert finder.ids_in(text) == [("doi", "10.1103/PhysRevA.65.042708"), ("arxiv", "2401.01234"),
                                   ("doi", "10.1088/1361-6455/ab1234"), ("arxiv", "2312.00001")]
    assert finder.ids_in("no papers here") == []

    known = {("doi", "10.1000/aaa"): _row("Paper A", doi="10.1000/aaa"), ("arxiv", "2401.00001"): _row("Paper B", arxiv="2401.00001")}
    lib = client.post("/api/notes", json={"type": "paper", "title": "Paper C", "doi": "10.1000/ccc"}).json()["id"]
    known[("doi", "10.1000/ccc")] = _row("Paper C", doi="10.1000/ccc")
    text = "Read https://doi.org/10.1000/aaa, arXiv:2401.00001, 10.1000/ccc and 10.1000/unknown."
    r = finder.from_answer(server.store, "iodine cross sections", text, lookup=lambda k, v: known.get((k, v)),
                           copies=[], wait=True)
    titles = {i["title"]: i for i in r["items"]}
    assert set(titles) == {"Paper A", "Paper B", "Paper C"}
    assert titles["Paper C"]["library_id"] == lib and titles["Paper A"]["library_id"] == ""
    deck = client.get("/api/finder").json()
    assert {i["title"] for i in deck["items"] if i["status"] == "deck"} == {"Paper A", "Paper B"}
    assert deck["searches"][0]["topic"] == "From a web search: iodine cross sections"
    # dismissed papers aren't shown again; a repeat shows the same card without a new search
    a = titles["Paper A"]["id"]
    client.put(f"/api/finder/items/{a}", json={"status": "dismissed"})
    r2 = finder.from_answer(server.store, "again", text, lookup=lambda k, v: known.get((k, v)), copies=[], wait=True)
    assert {i["title"] for i in r2["items"]} == {"Paper B", "Paper C"} and r2["search"] == ""
    assert finder.from_answer(server.store, "q", "nothing named", lookup=lambda k, v: None) is None


def test_choose_folder_uses_the_computers_own_dialog(client, server, monkeypatch, tmp_path):
    """The folder chooser runs the computer's own dialog (osascript on a Mac), handles cancel and a computer
    without one, and the browser extension can never open it."""
    import subprocess
    import sys
    from research_brain import extkeys
    assert not extkeys.allowed("/api/pick-folder", "POST")
    if sys.platform == "darwin":
        cmd = server.pick_folder_command('Pick "this"')
        assert cmd[0] == "/usr/bin/osascript" and "choose folder" in cmd[-1] and '"Pick \'this\'"' in cmd[-1]

    picked = tmp_path / "Lab Drive" / "research-brain"
    picked.mkdir(parents=True)
    calls = []

    def fake_run(cmd, **kw):
        calls.append(cmd)
        return subprocess.CompletedProcess(cmd, 0, stdout=str(picked) + "/\n", stderr="")
    monkeypatch.setattr(subprocess, "run", fake_run)
    monkeypatch.setattr(server, "pick_folder_command", lambda prompt: ["chooser", prompt])
    r = client.post("/api/pick-folder", json={"prompt": "Choose your lab folder"})
    assert r.status_code == 200 and r.json() == {"path": str(picked)}
    assert calls and calls[0] == ["chooser", "Choose your lab folder"]
    # cancelled
    monkeypatch.setattr(subprocess, "run", lambda cmd, **kw: subprocess.CompletedProcess(cmd, 1, stdout="", stderr="User canceled"))
    assert client.post("/api/pick-folder", json={}).json() == {"path": None}
    # no chooser on this computer
    monkeypatch.setattr(server, "pick_folder_command", lambda prompt: None)
    assert client.post("/api/pick-folder", json={}).status_code == 501


def test_continue_on_phone_writes_one_prompt_without_private_notes_and_condenses(client, server):
    """Handoff writes the conversation as one prompt with the papers cited in full, leaves out private notes
    (saying so), refuses an empty conversation, and condenses a long one to fit."""
    pid = paper(client, "Sheath formation in plasmas", "How ions reach the wall.", authors=["Ada Bray", "Ben Cole"], year=2002, doi="10.1/x")
    secret = client.post("/api/notes", json={"type": "note", "title": "My secret idea",
                                             "body": "the wall potential secretly depends on the purple electron mood ring"}).json()["id"]
    msgs = [{"role": "user", "content": "Why does a sheath form?"},
            {"role": "assistant", "content": "Because electrons are faster than ions.", "sources": [{"id": pid, "title": "Sheath"}]},
            {"role": "user", "content": "Compare with the wall potential secretly depends on the purple electron mood ring idea"},
            {"role": "assistant", "content": f"See [[{secret}]] for that."}]
    r = client.post(f"/api/chats/paper-{pid}/handoff", json={"messages": msgs, "title": "Sheath"})
    assert r.status_code == 200, r.text
    d = r.json()
    t = d["text"]
    assert "Why does a sheath form?" in t and "electrons are faster" in t
    assert '"Sheath formation in plasmas" (Bray and Cole, 2002), doi:10.1/x' in t and "How ions reach the wall." in t
    assert "purple electron" not in t and secret not in t and "My secret idea" not in t
    assert d["left_out"] == 1 and "a private note" in t
    # nothing to continue
    assert client.post("/api/chats/library/handoff", json={"messages": []}).status_code == 400

    from research_brain import chats
    msgs = []
    for i in range(40):
        msgs += [{"role": "user", "content": f"Question {i}?"}, {"role": "assistant", "content": f"Answer {i}. " + "word " * 800}]
    d = client.post("/api/chats/general/handoff", json={"messages": msgs}).json()
    assert len(d["text"]) <= chats.HANDOFF_CHARS + 500 and d["condensed"] > 0
    assert "Answer 39." in d["text"] and "Earlier in the conversation" in d["text"]


def test_continue_on_phone_names_no_private_paper_or_region(client, server):
    """What the conversation was about is said first: a private paper's title, abstract and summary aren't, nor the
    name of a region that holds only private items, nor a private source of an answer."""
    pid = client.post("/api/notes", json={"type": "paper", "title": "Zebra title", "abstract": "Zebra abstract.", "summary": "Zebra summary.",
                                          "authors": ["Zebra Author"], "private": True}).json()["id"]
    client.post("/api/notes", json={"type": "note", "title": "Zebracorn", "body": "An idea.", "private": True})
    slug = client.post("/api/topics", json={"name": "Zebra region", "members": [pid]}).json()["slug"]
    msgs = [{"role": "user", "content": "Why?"},
            {"role": "assistant", "content": "So, see [[Zebracorn]].", "sources": [{"id": pid, "title": "Source"}]}]
    for key, about in ((f"paper-{pid}", "its details are private"), (f"topics-{slug}", "some of my regions"), ("library", "my research library")):
        text = client.post(f"/api/chats/{key}/handoff", json={"messages": msgs}).json()["text"]
        assert about in text and "zebra" not in text.lower(), key


def test_what_was_asked_for_is_kept_with_the_answer(tmp_path):
    """The format a question asked for (app/intent.py) is saved with its answer, so "Show as chart" is still offered
    after a restart; anything else in that field is dropped."""
    from research_brain import chats
    assert chats._clean({"role": "assistant", "content": "x", "intent": "chart"})["intent"] == "chart"
    assert "intent" not in chats._clean({"role": "assistant", "content": "x", "intent": "<script>"})


def test_a_dismissed_region_change_stays_dismissed(client, server):
    """Dismiss (or Apply) on the chat's region changes (static/regionedit.js) is kept with the answer, so after a
    reload or a restart the card says what you chose instead of proposing the same changes again; anything else in
    that field is dropped."""
    from research_brain import chats
    block = '```rb-regions\n{"changes": [{"op": "move", "ids": ["a"], "to": "Hall thrusters"}]}\n```'
    msgs = [{"role": "user", "content": "Move it"},
            {"role": "assistant", "content": "I'd move it.\n\n" + block, "regionEdit": {"state": "dismissed"}}]
    assert client.put("/api/chats/library", json={"messages": msgs, "title": "Whole library"}).status_code == 200
    assert client.get("/api/chats/library").json()["messages"][-1]["regionEdit"] == {"state": "dismissed"}
    applied = {"state": "applied", "token": "20261202-101010-abc123",
               "rows": [{"op": "move", "to": "Hall thrusters", "papers": [{"id": "a", "title": "A"}]}]}
    assert chats._clean({"role": "assistant", "content": "x", "regionEdit": applied})["regionEdit"] == applied
    undone = chats._clean({"role": "assistant", "content": "x", "regionEdit": {"state": "undone", "token": "../x"}})
    assert undone["regionEdit"] == {"state": "undone"}
    assert "regionEdit" not in chats._clean({"role": "assistant", "content": "x", "regionEdit": {"state": "<script>"}})
    assert "regionEdit" not in chats._clean({"role": "assistant", "content": "x", "regionEdit": "dismissed"})


def test_a_web_answers_paper_cards_say_what_the_answer_said_about_each_paper(server, monkeypatch):
    """The reason on a paper's card is the answer's own sentence or list item about it (links, DOIs and Markdown
    taken out), found by its id, its link or its first author and year; a paper the answer only cites gets the
    gist of its abstract instead."""
    from research_brain import finder, scholar

    def offline(*a, **k):
        raise scholar.ScholarError("nothing is asked online here")
    monkeypatch.setattr(scholar, "_get", offline)
    known = {("doi", "10.1063/5.0001234"): {**_row("Magnetic shielding of breathing modes", doi="10.1063/5.0001234"),
                                           "authors": ["A. Smith"], "year": 2021},
             ("doi", "10.1063/1.99999"): {**_row("Anomalous transport near the anode", doi="10.1063/1.99999"),
                                         "authors": ["B. Jones"], "year": 2019},
             ("arxiv", "2401.00042"): {**_row("Wall erosion", arxiv="2401.00042"),
                                      "abstract": "We measure wall erosion in a Hall thruster over 2000 hours. Erosion slows after 500 hours."}}
    text = ("Recent work on Hall thrusters:\n\n"
            "- **Breathing mode suppression**: Smith et al. (2021) showed that a magnetic shield cuts breathing-mode "
            "oscillations by 40% ([link](https://doi.org/10.1063/5.0001234)).\n"
            "- Jones 2019, Phys. Plasmas, doi:10.1063/1.99999\n\n"
            "The second paper models anomalous transport with a 2D PIC code and finds Bohm scaling fails near the "
            "anode (Jones 2019).\n\nSources: arXiv:2401.00042\n")
    r = finder.from_answer(server.store, "hall thrusters", text, lookup=lambda k, v: known.get((k, v)), copies=[], wait=True)
    why = {i["title"]: i["why"] for i in r["items"]}
    assert why["Magnetic shielding of breathing modes"] == ("The answer says: Breathing mode suppression: Smith et al. "
                                                           "(2021) showed that a magnetic shield cuts breathing-mode "
                                                           "oscillations by 40%."), why
    assert why["Anomalous transport near the anode"].startswith("The answer says: The second paper models anomalous transport"), why
    assert "Its abstract: We measure wall erosion in a Hall thruster over 2000 hours." in why["Wall erosion"], why
    assert "http" not in "".join(why.values()) and "10.1063" not in "".join(why.values())


def test_a_conversation_left_a_while_ago_is_put_away_as_it_was(client, server):
    """Opening the chat on a conversation left long ago starts a new one (static/app.js restoreChat): the old one
    goes to Past chats whole, with the time it was last used (not "just now"), and the scope is empty."""
    import json
    import time
    from research_brain import chats
    msgs = [{"role": "user", "content": "What limits the sheath?"}, {"role": "assistant", "content": "The Bohm criterion."}]
    client.put("/api/chats/library", json={"messages": msgs, "title": "Whole library"})
    p = chats._path(server.store, "library")
    d = json.loads(p.read_text(encoding="utf-8"))
    d["updated"] = when = time.time() - 3 * 86400
    p.write_text(json.dumps(d), encoding="utf-8")
    kept = client.post("/api/chats/library/put-away").json()["key"]
    assert kept.startswith("library~") and chats.valid_key(kept) == kept
    assert client.get("/api/chats/library").json()["messages"] == []
    old = client.get(f"/api/chats/{kept}").json()
    assert [m["content"] for m in old["messages"]] == ["What limits the sheath?", "The Bohm criterion."]
    assert old["updated"] == when and old["title"] == "Whole library"
    assert [t["key"] for t in client.get("/api/chats").json()] == [kept]
    # nothing to put away, and an earlier conversation is not put away again
    assert client.post("/api/chats/library/put-away").json() == {"key": ""}
    assert client.post(f"/api/chats/{kept}/put-away").status_code == 400


def test_a_pinned_part_of_a_message_is_kept_with_the_conversation():
    from research_brain import chats
    keep = chats._clean({"role": "assistant", "content": "An answer.", "pin": {"b": 4, "x": "no"}})
    assert keep["pin"] == {"b": 4}
    for bad in ({"b": -1}, {"b": "4"}, {"b": True}, {"b": 10 ** 9}, "yes", None):
        assert "pin" not in chats._clean({"role": "user", "content": "A question.", "pin": bad})


def test_a_message_with_a_pinned_part_is_never_folded_into_the_summary(client, server):
    """A long conversation keeps its last KEEP messages and folds the older ones into a summary. A message you
    pinned a part of stays in full, with the question it answers, however far the conversation goes on; unpinned,
    it is folded like any other."""
    from research_brain import chats
    store = server.store
    msgs = []
    for i in range(40):
        msgs += [{"role": "user", "content": f"question {i}"}, {"role": "assistant", "content": f"answer {i} " + "x" * 50}]
    msgs[5]["pin"] = {"b": 2}                       # answer 2
    msgs[10]["pin"] = {"b": 0}                      # question 5
    d = chats.save(store, "library", msgs)
    kept = [m["content"].split(" x")[0] for m in d["messages"]]
    assert kept[:4] == ["question 2", "answer 2", "question 5", "answer 5"] and kept[4] == "question 20"
    assert len(d["messages"]) == chats.KEEP + 4 and d["messages"][1]["pin"] == {"b": 2}
    assert "question 1" in d["summary"] and "question 2\n" not in d["summary"] + "\n" and "question 5\n" not in d["summary"] + "\n"
    # it goes on: still there, and only what is not pinned is folded
    more = d["messages"] + [{"role": "user", "content": "question 40"}, {"role": "assistant", "content": "answer 40"}]
    d = chats.save(store, "library", more)
    kept = [m["content"].split(" x")[0] for m in d["messages"]]
    assert kept[:5] == ["question 2", "answer 2", "question 5", "answer 5", "question 21"] and len(kept) == chats.KEEP + 4
    # unpinned: folded with the rest the next time
    back = [{k: v for k, v in m.items() if k != "pin"} for m in d["messages"]]
    d = chats.save(store, "library", back)
    assert len(d["messages"]) == chats.KEEP and d["messages"][0]["content"].startswith("question 21")
    chats.save(store, "library", [])


def test_a_long_answer_is_never_cut_inside_what_the_ai_made():
    """A page of 43 thousand characters was saved without the end of its script (every message was cut at 40
    thousand), and shown again it was "This page has an error: a script on the page threw an error as it ran"."""
    from research_brain import chats
    page = "<script>\n" + "const a = 1; // filler line of the page's code\n" * 1000 + "</script>"
    assert len(page) > chats.MSG_CHARS
    text = f"A live explainer.\n\n```page\n{page}\n```\n\nDrag the slider."
    assert chats.cut_text(text) == text  # the block ends past the cut: kept to its closing fence, and the rest fits
    tail = "word " * 20000
    got = chats.cut_text(text + "\n\n" + tail)
    assert got.startswith(f"A live explainer.\n\n```page\n{page}\n```\n") and got.endswith(" […]") and tail not in got
    # prose is cut as before
    prose = "word " * 20000
    got = chats.cut_text(prose)
    assert len(got) <= chats.MSG_CHARS + 5 and got.endswith(" […]")
    # a block that could never be kept is left out whole, not halved
    huge = "```page\n" + "x" * (chats.BLOCK_MSG_CHARS + 10) + "\n```"
    got = chats.cut_text("Before.\n\n" + huge)
    assert got == "Before.\n\n[…]"
    # a block still being written (no closing fence) is kept as far as it goes
    open_block = "Intro.\n\n```svg\n" + "<circle/>\n" * 5000
    assert chats.cut_text(open_block) == open_block


def test_the_same_words_said_again_are_a_message_of_their_own():
    """Two windows on one conversation: "yes" said a second time in one of them was taken for the first one, and lost."""
    from research_brain import chats
    start = _msgs(("u1", "yes"), ("a1", "one"))
    mine = start + _msgs(("u3", "yes"), ("a3", "two"))
    got = chats.merge(start + _msgs("u2", "a2"), mine)[0]
    assert [m["content"] for m in got] == ["yes", "one", "say u2", "say a2", "yes", "two"]
    assert chats.merge(mine, mine) == (mine, {})


def test_an_answer_goes_under_its_question_when_another_window_asked_meanwhile():
    """A question is saved as it is asked (static/app.js saveAsked), so another window's can come after it before it is answered."""
    from research_brain import chats
    got = chats.merge(_msgs("u1", "u2", "a2"), _msgs("u1", "a1"))[0]
    assert got == _msgs("u1", "a1", "u2", "a2")
    got = chats.merge(_msgs("u1", "u2", "a2"), _msgs("u1", "a1", "u3", "a3"))[0]
    assert got == _msgs("u1", "a1", "u2", "a2", "u3", "a3")


def test_a_question_never_comes_between_another_and_its_answers():
    from research_brain import chats
    kept = _msgs("u1", "a1", "a1.w", "u2", "a2")
    both, _ = chats.merge(kept, _msgs("u1", "a1", "u3", "a3", "u2", "a2"))
    assert [m["id"] for m in both] == ["u1", "a1", "a1.w", "u3", "a3", "u2", "a2"]


def test_what_each_window_did_to_a_message_is_kept():
    """A pin in one window took away the one another window had put on another message."""
    from research_brain import chats
    start = _msgs("u1", "a1", "u2", "a2")
    theirs = [start[0], {**start[1], "pin": {"b": 0}, "did": 5}, *start[2:]]
    mine = [*start[:3], {**start[3], "pin": {"b": 2}, "did": 6}]
    both = [theirs[0], theirs[1], start[2], mine[3]]
    more = _msgs("u3", "a3")
    assert chats.merge(theirs, mine)[0] == both
    assert chats.merge(theirs + more, mine)[0] == both + more == chats.merge(theirs, mine + more)[0]
    unpinned = [both[0], {**start[1], "did": 7}, *both[2:]]
    assert chats.merge(both, unpinned)[0] == unpinned   # unpinned here: it stays so
    assert chats.merge(both, start)[0] == both          # nothing done here: as the other left it
    edited = [*start[:1], {**start[1], "content": "edited", "v": {"B": 1}}, *start[2:]]
    assert chats.merge(both, edited)[0][1] == {**both[1], "content": "edited", "v": {"B": 1}}


def test_an_answer_of_a_closed_window_goes_under_its_question(client):
    """POST /api/chats/{key}/answer: what a window showed and could not save any more (static/chatkeep.js journal)."""
    def put(*said, key="library"):
        client.put(f"/api/chats/{key}", json={"messages": _msgs(*said), "gone": []})

    def add(q, a, key="library", v=None, **kw):
        [a] = _msgs(a, **{a if isinstance(a, str) else a[0]: v or {}})
        return client.post(f"/api/chats/{key}/answer", json={"question": _msgs(q)[0], "answer": a, **kw}).json()["added"]

    def kept(key="library"):
        return [m["content"] if m["content"] != f"say {m['id']}" else m["id"] for m in client.get(f"/api/chats/{key}").json()["messages"]]
    put("u1", "a1", "u2", "u3", "a3")
    at = client.get("/api/chats/library").json()["updated"]
    assert add("u2", "a2")
    whole = ["u1", "a1", "u2", "a2", "u3", "a3"]
    assert kept() == whole and client.get("/api/chats/library").json()["updated"] == at   # as old as it was
    assert not add("u2", "a2", fresh=True) and not add("u2", "a7") and not add("u7", "a7") and not add("u1", ("a1", " ")) and kept() == whole
    assert add("u2", ("a2", "having read on"), v={"A": 1}) and kept()[3] == "having read on" and len(kept()) == 6   # a second round of it
    assert add("u8", "a8", key="general", fresh=True, title="General")
    assert kept("general") == ["u8", "a8"] and client.get("/api/chats/general").json()["title"] == "General"
    # an edit stands beside one that was made from the same text elsewhere
    assert add("u1", ("a1", "mine"), v={"A": 1}) and add("u1", ("a1", "theirs"), v={"B": 1}) and kept()[1:3] == ["mine", "theirs"]
    assert not add("u1", ("a1", "theirs"), v={"B": 1}) and not add("u1", "a1") and len(kept()) == 7
    # New chat in another window put it away, and the same was asked again there
    away = client.post("/api/chats/library/put-away").json()["key"]
    was = client.get(f"/api/chats/{away}").json()["updated"]
    put(("u9", "say u1"), ("a9", "another deck"))
    assert add("u1", ("a1", "mine, last letters"), v={"A": 2}) and kept(away)[1:3] == ["mine, last letters", "theirs"]
    assert client.get(f"/api/chats/{away}").json()["updated"] == was and len(kept()) == 2
    # taken out, or deleted with its conversation: it does not come back
    client.put("/api/chats/library", json={"messages": [], "gone": ["u9", "a9"]})
    assert not add("u9", "a9", fresh=True) and kept() == []
    client.delete(f"/api/chats/{away}")
    assert not add("u1", "a1") and kept() == []
    assert client.post("/api/chats/..x/answer", json={"question": _msgs("u1")[0], "answer": _msgs("a1")[0]}).status_code == 400


def test_delete_is_of_the_one_that_was_listed_or_of_none(server, client):
    """Two that begin with the same question, without ids, as an earlier version kept them."""
    from research_brain import chats
    say = lambda a: [{"role": "user", "content": "Summarize my library"}, {"role": "assistant", "content": a}]  # noqa: E731
    c = client
    for a in ("one", "two"):
        c.put("/api/chats/library", json={"messages": say(a)})
        c.post("/api/chats/library/put-away")
    c.put("/api/chats/library", json={"messages": say("three")})
    rows = c.get("/api/chats").json()
    assert len(rows) == 3
    c.post("/api/chats/library/put-away")
    c.put("/api/chats/library", json={"messages": say("four")})
    for code in (200, 409):
        assert c.delete("/api/chats/library", params={"updated": rows[0]["updated"]}).status_code == 409
        assert c.delete(f"/api/chats/{rows[1]['key']}", params={"updated": rows[1]["updated"]}).status_code == code
    left = [chats.load(server.store, t["key"])["messages"][1]["content"] for t in chats.list_threads(server.store)]
    assert left == ["four", "three", "one"]


def test_old_conversations_that_begin_alike_are_not_one():
    from research_brain import chats
    d = lambda *ids, **k: {"messages": [{"id": i} for i in ids], "gone": [], "folded": [], **k}  # noqa: E731
    walls = d("t:q.1", "t:walls.1")
    assert not chats._has(walls, ["t:q.1", "t:anodes.1"]) and not chats._has(walls, ["t:q.1", "t:anodes.1", "w.1", "w.2"])
    for same in (["t:q.1"], ["t:q.1", "t:walls.1", "w.1"], ["t:q.1", "w.1"], ["t:walls.1"]):
        assert chats._has(walls, same), same
    assert not chats._has(walls, []) and not chats._has(walls, ["w.1"])
    assert chats._has(d("t:q.1", "t:walls.1", "w.1"), ["t:q.1", "t:other.1", "w.1"])
    assert not chats._has(d("t:q.1", "t:a.1", "t:r.1", "t:b.1"), ["t:q.1", "t:a.1", "t:r.1", "t:c.1"])
