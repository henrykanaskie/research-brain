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
    # New conversation: forgotten
    client.put("/api/chats/library", json={"messages": []})
    assert client.get("/api/chats/library").json()["messages"] == []
    assert client.get("/api/chats").json() == []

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


def test_two_windows_on_one_conversation_keep_what_both_said(client):
    """Each window saves its whole conversation: the second one's save took out what the first had asked meanwhile."""
    def put(msgs, seen):
        return client.put("/api/chats/library", json={"messages": [{"role": r, "content": c} for r, c in msgs], "seen": seen}).json()

    def text(d):
        return [m["content"] for m in d["messages"]]
    first = [("user", "q1"), ("assistant", "a deck, as made")]
    seen = put(first, [])["seen"]
    a = first + [("user", "asked in A"), ("assistant", "answered in A")]
    b = first + [("user", "asked in B"), ("assistant", "answered in B")]
    ra, rb = put(a, seen), put(b, seen)
    assert "merged" not in ra and [m["content"] for m in rb["merged"]] == text(rb)
    assert text(rb) == ["q1", "a deck, as made", "asked in A", "answered in A", "asked in B", "answered in B"]
    # A goes on without knowing of B's: again both, each once
    r = put(a + [("user", "more in A"), ("assistant", "yes")], ra["seen"])
    assert text(r) == text(rb) + ["more in A", "yes"] and text(client.get("/api/chats/library").json()) == text(r)
    # a deck changed in one window, and a question taken out: the other window, which only asks on, brings neither back
    seen = r["seen"]
    changed = [("user", "q1"), ("assistant", "a deck, edited")] + [(m["role"], m["content"]) for m in r["messages"][4:]]
    old = [(m["role"], m["content"]) for m in r["messages"]]
    assert "merged" not in put(changed, seen)
    r = put(old + [("user", "last"), ("assistant", "ok")], seen)
    assert text(r) == ["q1", "a deck, edited", "asked in B", "answered in B", "more in A", "yes", "last", "ok"]


def test_a_new_chat_puts_away_what_another_window_went_on_with(client):
    one = client.put("/api/chats/library", json={"messages": [{"role": "user", "content": "q"}, {"role": "assistant", "content": "a"}]}).json()
    more = one["messages"] + [{"role": "user", "content": "in the other window"}, {"role": "assistant", "content": "yes"}]
    client.put("/api/chats/library", json={"messages": more, "seen": one["seen"]})
    client.put("/api/chats/library", json={"messages": [], "seen": one["seen"]})
    assert client.get("/api/chats/library").json()["messages"] == []
    assert [t["count"] for t in client.get("/api/chats").json()] == [4]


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


def test_conversation_names_are_checked_and_space_is_capped(client, server, monkeypatch):
    """Bad conversation keys are refused, and only the newest MAX_THREADS conversations are kept."""
    for key in ("../../etc", "Library", "paper-", "topics-a+b+c+d+e+f+g+h+i+j"):
        assert client.put(f"/api/chats/{key}", json={"messages": []}).status_code in (400, 404), key
    assert client.get("/api/chats/paper-..").status_code in (400, 404)
    assert client.put("/api/chats/general~BAD", json={"messages": [{"role": "user", "content": "q"}]}).status_code == 400

    from research_brain import chats
    monkeypatch.setattr(chats, "MAX_THREADS", 3)
    for i in range(5):
        client.put(f"/api/chats/paper-p{i}", json={"messages": [{"role": "user", "content": f"q{i}"}]})
    keys = {t["key"] for t in client.get("/api/chats").json()}
    assert len(keys) == 3 and "paper-p4" in keys and "paper-p0" not in keys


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
    q, a = (lambda t: {"role": "user", "content": t}), (lambda t: {"role": "assistant", "content": t})
    start = [q("yes"), a("one")]
    seen = chats.marks(start)
    got = chats.merge(start + [q("and this?"), a("theirs")], start + [q("yes"), a("two")], seen)
    assert [m["content"] for m in got] == ["yes", "one", "and this?", "theirs", "yes", "two"]
    assert chats.merge(start + [q("yes"), a("two")], start + [q("yes"), a("two")], seen) is None


def test_an_answer_goes_under_its_question_when_another_window_asked_meanwhile():
    """A question is saved as it is asked (static/app.js saveAsked), so another window's can come after it before it is answered."""
    from research_brain import chats
    q, a = (lambda t: {"role": "user", "content": t}), (lambda t: {"role": "assistant", "content": t})
    mine, theirs = [q("mine")], [q("theirs"), a("to theirs")]
    got = chats.merge(mine + theirs, mine + [a("to mine")], chats.marks(mine))
    assert got == [q("mine"), a("to mine"), *theirs]
    got = chats.merge(mine + theirs, mine + [a("to mine"), q("more"), a("to more")], chats.marks(mine))
    assert got == [q("mine"), a("to mine"), *theirs, q("more"), a("to more")]


def test_what_each_window_did_to_a_message_is_kept():
    """A pin in one window took away the one another window had put on another message."""
    from research_brain import chats
    def m(role, text, **kw):
        return {"role": role, "content": text, **kw}
    start = [m("user", "q1"), m("assistant", "one"), m("user", "q2"), m("assistant", "two")]
    seen = chats.marks(start)
    theirs = [start[0], {**start[1], "pin": {"b": 0}}, *start[2:]]
    mine = [*start[:3], {**start[3], "pin": {"b": 2}}]
    both = [theirs[0], theirs[1], start[2], mine[3]]
    assert chats.merge(theirs, mine, seen) == both
    more = [m("user", "q3"), m("assistant", "three")]
    assert chats.merge(theirs + more, mine, seen) == both + more
    assert chats.merge(theirs, mine + more, seen) == both + more
    assert chats.merge(both, theirs[:1] + start[1:2] + both[2:], chats.marks(both)) is None   # unpinned here: it stays so
    assert chats.merge(both, start, chats.marks(start)) == both                 # nothing done here: as the other left it
    assert chats.merge(theirs, mine, [s.split("~")[0] for s in seen]) is None   # a page from before the update: as it was


def test_an_answer_of_a_closed_window_goes_under_its_question(client):
    """POST /api/chats/{key}/answer: what a window showed and could not save any more (static/app.js keepAnswer)."""
    q, a = (lambda t: {"role": "user", "content": t}), (lambda t: {"role": "assistant", "content": t})

    def put(msgs, key="library"):
        client.put(f"/api/chats/{key}", json={"messages": msgs})

    def add(key="library", **kw):
        return client.post(f"/api/chats/{key}/answer", json=kw).json()["added"]

    def kept(key="library"):
        return [m["content"] for m in client.get(f"/api/chats/{key}").json()["messages"]]
    put([q("one"), a("to one"), q("two"), q("three"), a("to three")])
    at = client.get("/api/chats/library").json()["updated"]
    assert add(question=q("two"), answer=a("to two"))
    whole = ["one", "to one", "two", "to two", "three", "to three"]
    assert kept() == whole and client.get("/api/chats/library").json()["updated"] == at   # as old as it was
    assert not add(question=q("two"), answer=a("to two"), fresh=True) and not add(question=q("two"), answer=a("other")) and kept() == whole
    assert not add(question=q("deleted"), answer=a("gone with it")) and not add(question=q("one"), answer=a(" ")) and kept() == whole
    assert add(question=q("two"), answer=a("to two, having read on"), instead="to two")   # a second round of the same answer
    assert kept()[3] == "to two, having read on" and len(kept()) == 6
    assert add(question=q("never saved"), answer=a("nor this"), fresh=True, title="General", key="general")
    assert kept("general") == ["never saved", "nor this"] and client.get("/api/chats/general").json()["title"] == "General"
    # an edit of an answer takes the place of any text it can have here, and stands beside one that was edited elsewhere too
    put([q("one"), a("slides, as saved last"), q("two"), a("to two")])
    assert add(question=q("one"), answer=a("slides, last letters"), instead=["slides", "slides, as saved last"])
    assert kept() == ["one", "slides, last letters", "two", "to two"]
    assert not add(question=q("one"), answer=a("slides, last letters"), instead=["slides"])
    assert add(question=q("one"), answer=a("slides, mine"), instead=["slides"])
    assert kept() == ["one", "slides, mine", "slides, last letters", "two", "to two"]
    assert add(question=q("one"), answer=a("slides, typed on"), instead=["slides, last letters"]) and kept()[1:3] == ["slides, mine", "slides, typed on"]
    # the same words asked twice: the answer it is an edit of is looked for under each of them before it stands beside another
    twice = [q("Go on"), a("first"), q("Go on"), a("second")]
    put(twice)
    assert add(question=q("Go on"), answer=a("first, edited"), instead=["first"])
    assert kept() == ["Go on", "first, edited", "Go on", "second"]
    assert add(question=q("Go on"), answer=a("first, again"), instead=["first"], turn=[0, 2])   # a second window's edit of it
    assert kept() == ["Go on", "first, again", "first, edited", "Go on", "second"]
    put(twice[:2] + twice[2:3])
    assert add(question=q("Go on"), answer=a("first, read on"), instead="first")   # (a round of it: not under the later question)
    assert kept() == ["Go on", "first, read on", "Go on"]
    put([q("Go on"), a("same"), q("Go on"), a("same")])   # two equal answers: the one that was edited
    assert add(question=q("Go on"), answer=a("same, edited"), instead=["same"], turn=[0, 2])
    assert not add(question=q("Go on"), answer=a("same, edited"), instead=["same"], turn=[0, 2])   # (it had been saved after all)
    assert kept() == ["Go on", "same, edited", "Go on", "same"]
    assert add(question=q("Go on"), answer=a("same, edited"), instead=["same"], turn=[1, 2]) and kept()[3] == "same, edited"
    put(twice[2:])   # the first was deleted, or is in the summary by now: the edit is not put under the other question
    assert not add(question=q("Go on"), answer=a("first, edited"), instead=["first"], turn=[0, 2]) and kept() == ["Go on", "second"]
    put(twice[:2])   # the second question was not saved either
    assert add(question=q("Go on"), answer=a("second, edited"), instead=["second"], turn=[1, 2], fresh=True)
    assert kept() == ["Go on", "first", "Go on", "second, edited"]
    # New chat in another window put it away, and the same was asked again there
    put([q("Slides"), a("deck")])
    away = client.post("/api/chats/library/put-away").json()["key"]
    was = client.get(f"/api/chats/{away}").json()["updated"]
    put([q("Slides"), a("another deck")])
    assert add(question=q("Slides"), answer=a("deck, last letters"), instead=["deck"], turn=[0, 1])
    assert kept(away) == ["Slides", "deck, last letters"] and kept() == ["Slides", "another deck"]
    assert client.get(f"/api/chats/{away}").json()["updated"] == was
    client.delete("/api/chats/library")
    assert not add(question=q("one"), answer=a("to one")) and kept() == []
    assert client.post("/api/chats/..x/answer", json={"question": q("one"), "answer": a("b")}).status_code == 400
