"""Private items and what the app derives from them: names, maps, chats and evidence. What is private is in nothing sent
to an AI, whether it was private from the start or was made private after the app had already used it.
tests/test_private_markers.py checks the same for every route at once; these say which rule failed.

The fixture and the recording AI are tests/test_privacy.py's.
"""
from __future__ import annotations

from test_privacy import FakeBackend, _sse, _use, server  # noqa: F401  (server is a fixture)

PAPERS = [{"type": "paper", "title": f"Krypton plume {w}", "abstract": f"The plume {w} was measured."} for w in ("density", "width")]


def _add(c, **fields) -> str:
    return c.post("/api/notes", json={"type": "paper", **fields}).json()["id"]


def _hide(c, nid: str) -> None:
    assert c.post(f"/api/notes/{nid}/privacy", json={"private": True}).status_code == 200


def test_a_region_of_private_papers_only_is_not_named_to_the_ai(server):  # noqa: F811
    srv, c = server
    fb = _use(srv, FakeBackend(script=['{"topics": []}'] * 9))
    ids = [_add(c, **p) for p in PAPERS]
    secret = _add(c, title="Quokka", private=True)
    c.post("/api/topics", json={"name": "Quokka thruster", "members": [secret]})
    c.post("/api/topics", json={"name": "Shared region", "members": ids})
    c.post("/api/topics", json={"name": "Empty region"})
    c.post("/api/topics/auto-sort", json={"ids": ids})
    c.post("/api/topics/auto-sort", json={"ids": ids, "existing_only": True})
    c.post("/api/topics/reorganize/plan", json={"ids": ids})
    c.post("/api/chat/stream", json={"question": "Sort my krypton papers into regions", "history": []})
    run = srv.agent_mod.open_run("q")
    told = fb.prompts + [srv.agent_tools.call("list_topics", {}, run), srv._build_core()]
    assert len(told) == 6, [p[:60] for p in fb.prompts]
    for text in told:
        assert "Shared region" in text and "Quokka" not in text
        assert "Empty region" in text


def test_a_region_named_after_a_private_title_has_no_name_for_the_ai(server):  # noqa: F811
    from research_brain.regions import name_for_ai
    auto = {"label": "Quokka Thruster", "name_source": "auto"}
    assert name_for_ai(auto, ["Krypton plume"]) == ""
    assert name_for_ai(auto, ["A quokka thruster study"]) == "Quokka Thruster"
    assert name_for_ai({**auto, "name_source": "custom"}, ["Krypton plume"]) == "Quokka Thruster"


def test_the_library_map_an_ai_reads_follows_the_lock_at_once(server):  # noqa: F811
    """The map (memory/core.md) is written again in the background; a question asked before that must not send the old one."""
    srv, c = server
    fb = _use(srv, FakeBackend(script=['{"action": "answer", "text": "Yes."}'] * 4))
    for p in PAPERS:
        _add(c, **p)
    later = _add(c, title="Krypton quokka", abstract="The plume is quokka shaped.")
    c.post("/api/research/stream", json={"question": "krypton plume?"})
    assert "quokka" in fb.prompts[-1].lower() and "quokka" in srv.memory.read("core.md").lower()
    _hide(c, later)
    c.post("/api/research/stream", json={"question": "krypton plume?"})
    run = srv.agent_mod.open_run("q")
    for text in (fb.prompts[-1], srv.agent_tools.call("memory_map", {}, run), srv.agent_tools.call("memory_search", {"query": "krypton plume"}, run)):
        assert "density" in text.lower() and "quokka" not in text.lower()


def test_an_earlier_finding_from_a_paper_made_private_stays_out(server, monkeypatch):  # noqa: F811
    """Old findings are rolled into one line each, with their sources in the line."""
    srv, c = server
    fb = _use(srv, FakeBackend(script=['{"action": "answer", "text": "Yes."}'] * 4))
    ids = [_add(c, **p) for p in PAPERS]
    srv.memory.remember("The krypton plume is quokka shaped.", [ids[1], ids[0], _add(c, title="Third")])
    srv.memory.remember("The krypton plume is wide.", [ids[1]])
    monkeypatch.setattr("research_brain.memory.FINDINGS_MAX_BYTES", 10)
    srv.memory.remember("The krypton plume is bright.", [ids[1]])
    assert any("quokka" in line for line in srv.memory.findings()[1])
    _hide(c, "third")
    c.post("/api/research/stream", json={"question": "krypton plume wide or quokka?"})
    run = srv.agent_mod.open_run("q")
    for text in (fb.prompts[-1], srv.agent_tools.call("memory_search", {"query": "krypton plume wide or quokka"}, run)):
        assert "is wide" in text and "quokka shaped" not in text


def _talked(ids: list[str], turns: int = 5) -> list[dict]:
    """A conversation whose first answer was drawn from ids[0], and says "quokka shaped", and the others from ids[1]."""
    out = []
    for i in range(turns):
        out += [{"role": "user", "content": f"Question {i}?"},
                {"role": "assistant", "content": f"It is quokka shaped. {'Then a long answer. ' * 20} [[{ids[0]}]] p. 1" if not i
                 else f"The width is {i} mm [[{ids[1]}]]."}]
    return out


def test_an_answer_about_a_paper_made_private_leaves_the_conversation(server):  # noqa: F811
    """Everything that sends an earlier conversation: chats, Research, a compaction and its draft, the folded summary."""
    srv, c = server
    fb = _use(srv, FakeBackend(script=['{"action": "answer", "text": "Yes."}'] * 30))
    ids = [_add(c, **p) for p in PAPERS]
    past = _talked(ids)
    c.put("/api/chats/library", json={"messages": _talked(ids, 30)})  # its first turns are folded into the summary
    assert "quokka" in c.get("/api/chats/library").json()["summary"]

    def ask_all() -> list[str]:
        fb.prompts.clear()
        c.post("/api/chat", json={"question": "Why?", "history": past})
        c.post("/api/chat", json={"question": "Why?", "history": past[2:], "thread": "library"})
        c.post("/api/general/stream", json={"question": "Why?", "history": past})
        c.post("/api/research/stream", json={"question": "Why?", "history": past})
        c.post("/api/chats/general/compact/draft", json={"history": past})
        c.post("/api/chat", json={"question": "Why?", "history": past, "thread": "general"})
        assert len(fb.prompts) == 6
        return list(fb.prompts)

    c.post("/api/chats/general/compact", json={"history": past, "covers": 2, "pinned": [1],
                                               "summary": f"- It is quokka shaped [[{ids[0]}]]\n- The width was given [[{ids[1]}]]"})
    assert all("quokka shaped" in t for t in ask_all())
    _hide(c, ids[0])
    for text in ask_all():
        assert "quokka" not in text and "width" in text.lower()
    assert srv.compaction_mod.locate(past, srv.chats_mod.compaction(srv.store, "general")) == 2


def test_a_live_chat_starts_again_once_something_it_was_told_is_private(server, monkeypatch):  # noqa: F811
    """A live chat holds all that was said in it. Asked again, a new one is started, without what is private now."""
    srv, c = server
    monkeypatch.setenv("RB_LIVE_CHAT", "1")
    fb = _use(srv, FakeBackend())
    ids = [_add(c, **p) for p in PAPERS]
    later = _add(c, title="Quokka plume", abstract="The krypton plume is quokka shaped.")

    def ask(q: str, *before: str) -> str:
        history = [m for b in before for m in ({"role": "user", "content": b}, {"role": "assistant", "content": "An answer."})]
        c.post("/api/chat/stream", json={"question": q, "history": history, "thread": "library"})
        return fb.prompts[-1]
    first, more = "How wide is the krypton plume?", "And why?"
    assert "quokka" in ask(first).lower()
    assert "=== YOU ===\nAn answer." in ask(more, first), "the live chat goes on"
    _hide(c, later)
    again = ask("Go on", first, more)
    assert "quokka" not in again.lower() and first in again and ids[0] in again


def test_research_stops_when_something_it_read_is_made_private(server):  # noqa: F811
    """Each step sends all it has read so far again."""
    srv, c = server
    [_add(c, **p) for p in PAPERS]
    later = _add(c, title="Quokka plume", abstract="The krypton plume is quokka shaped.")

    class Slow(FakeBackend):
        def ask_stream(self, prompt, *, system="", timeout=180):
            yield from super().ask_stream(prompt, system=system, timeout=timeout)
            if len(self.prompts) == 1:
                _hide(c, later)
    fb = _use(srv, Slow(script=['{"action": "search", "query": "krypton"}'] * 9))
    events = _sse(c.post("/api/research/stream", json={"question": "How wide is the krypton plume?"}).text)
    assert "quokka" in fb.prompts[0].lower() and len(fb.prompts) == 1
    assert events[-1][0] == "error" and "was made private" in events[-1][1]["detail"]
    c.post("/api/research/stream", json={"question": "How wide is the krypton plume?"})
    assert len(fb.prompts) > 1 and all("quokka" not in p.lower() for p in fb.prompts[1:])


def test_a_private_idea_card_kept_as_evidence_is_not_sent(server):  # noqa: F811
    """A card has a lock of its own: on a shareable paper it may still be private."""
    from research_brain import questions as Q
    srv, c = server
    fb = _use(srv, FakeBackend(script=["{}"] * 9))
    ids = [_add(c, **p) for p in PAPERS]
    q = c.post("/api/notes", json={"type": "question", "title": "Is the krypton plume quokka shaped or dense?", "private": False}).json()["id"]
    cards = [c.post(f"/api/papers/{pid}/cards", json={"kind": "claim", "text": text, "private": private}).json()["id"]
             for pid, text, private in zip(ids, ("The krypton plume is quokka shaped.", "The krypton plume is dense."), (True, False))]
    c.post(f"/api/questions/{q}/rescan")
    data = Q.load(srv.store, q)
    kept = {i["ref"]["card"]: i for i in data["items"] if i["kind"] == "card"}
    assert set(cards) <= set(kept)
    for i in data["items"]:
        assert c.put(f"/api/questions/{q}/evidence/{i['id']}", json={"verdict": "supports"}).status_code == 200
    assert c.post(f"/api/questions/{q}/summarize").json()["left_out"] == 1
    c.post(f"/api/questions/{q}/directions", json={})
    assert len(fb.prompts) == 2
    for text in fb.prompts:
        assert "plume is dense" in text and "plume is quokka" not in text.replace("Is the krypton plume quokka", "")
