"""Private items and what the app derives from them: names, maps, chats and evidence. What is private is in nothing sent
to an AI, whether it was private from the start or was made private after the app had already used it.
tests/test_private_markers.py checks the same for every route at once; these say which rule failed.

The fixture and the recording AI are tests/test_privacy.py's.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest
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


def _emptied(c, how: str, slug: str, nid: str) -> None:
    """The one note of the region called Quokka region leaves it."""
    apply = lambda *changes: c.post("/api/regions/changes/apply", json={"changes": list(changes)})
    r = {"taken out": lambda: c.delete(f"/api/topics/{slug}/notes/{nid}"),
         "moved by hand": lambda: c.post(f"/api/notes/{nid}/region", json={"to": "shared-region", "out_of": [slug]}),
         "moved from the chat": lambda: apply({"op": "move", "ids": [nid], "to": "Shared region"}),
         "split": lambda: apply({"op": "move", "ids": [nid], "from": "Quokka region", "to": "Quokka part"}),
         "reorganized": lambda: c.post("/api/topics/reorganize", json={"groups": [{"name": "Quokka region", "ids": []}, {"name": "Shared region", "ids": [nid]}],
                                                                       "replace": [slug]}),
         "merged with another paper": lambda: c.post(f"/api/notes/{_add(c, title='Zq10')}/merge-duplicate", json={"from": nid}),
         "renamed after": lambda: (c.delete(f"/api/topics/{slug}/notes/{nid}"), c.patch(f"/api/topics/{slug}", json={"name": "Quokka two"}))[1]}[how]()
    assert r.status_code == 200, r.text


@pytest.mark.parametrize("how", ["taken out", "moved by hand", "moved from the chat", "split", "reorganized", "merged with another paper", "renamed after"])
def test_a_region_emptied_of_its_private_notes_is_still_not_named(server, how):  # noqa: F811
    srv, c = server
    fb = _use(srv, FakeBackend(script=['{"topics": []}'] * 9))
    ids = [_add(c, title=f"Krypton plume {w}", abstract=f"The krypton plume {w}.") for w in ("density", "width")]
    secret = _add(c, title="Zq9", private=True)
    c.post("/api/topics", json={"name": "Shared region", "members": ids})
    made = c.post("/api/topics", json={"name": "Quokka region", "members": [secret]}).json()["slug"]
    once = c.post("/api/topics", json={"name": "Once shared", "members": [ids[0]]}).json()["slug"]
    c.delete(f"/api/topics/{once}/notes/{ids[0]}")
    _emptied(c, how, made, secret)

    def told() -> str:
        at = len(fb.prompts)
        c.post("/api/topics/auto-sort", json={"ids": ids})
        c.post("/api/topics/reorganize/plan", json={"ids": ids})
        c.post("/api/chat/stream", json={"question": "Sort my krypton papers into regions", "history": []})
        assert len(fb.prompts) == at + 3
        return "\n".join([*fb.prompts[at:], srv.agent_tools.call("list_topics", {}, srv.agent_mod.open_run("q")), srv._build_core()])
    text = told()
    assert "Once shared" in text and "Shared region" in text and "Quokka" not in text
    if how == "taken out":  # until you say otherwise
        c.post(f"/api/notes/{secret}/privacy", json={"private": False})
        assert "Quokka region" in told()


def test_the_text_for_another_ai_names_no_private_paper_an_answer_drew_on(server):  # noqa: F811
    """Continue on your phone: also when the answer itself says nothing of the paper, and in the short form of what came
    earlier, which is kept beside the messages."""
    from research_brain import chats
    srv, c = server
    open_, hidden = (_add(c, title=f"Krypton {w}", abstract=f"The plume is {w} shaped.") for w in ("cone", "quokka"))
    talk = [{"role": "user", "content": "How wide?"}, {"role": "assistant", "content": "Two metres.", "sources": [{"id": open_}, {"id": hidden}]}]
    chats.save(srv.store, "library", talk)
    chats._write(srv.store, "library", {**chats.load(srv.store, "library"), "summary": f"- You asked about cones.\n- See [[{hidden}]]."})
    hand = lambda: c.post("/api/chats/library/handoff", json={"messages": talk}).json()["text"]
    assert "Krypton quokka" in hand() and hidden in hand()
    _hide(c, hidden)
    assert "Krypton cone" in hand() and "asked about cones" in hand() and "quokka" not in hand().lower()


def test_a_region_is_counted_for_the_ai_without_its_private_notes(server):  # noqa: F811
    srv, c = server
    ids = [_add(c, title="Krypton cone"), _add(c, title="Krypton quokka", private=True)]
    c.post("/api/topics", json={"name": "Plumes", "members": ids, "written": True})
    assert srv.agent_tools.call("list_topics", {}, srv.agent_mod.open_run("q")) == "Plumes (1 notes)"


def test_a_region_named_after_a_private_title_has_no_name_for_the_ai(server):  # noqa: F811
    from research_brain.regions import name_for_ai
    auto = {"label": "Quokka Thruster", "name_source": "auto"}
    assert name_for_ai(auto, ["Krypton plume"]) == ""
    assert name_for_ai(auto, ["A quokka study"]) == "", "one of its words may still be from a private note"
    assert name_for_ai(auto, ["A quokka thruster study"]) == "Quokka Thruster"
    assert name_for_ai({**auto, "name_source": "custom"}, ["Krypton plume"]) == "Quokka Thruster"


def _told_of_regions(srv, c, fb) -> str:
    """Everything a hosted AI is given that names regions."""
    n = len(fb.prompts)
    slugs = [t["slug"] for t in c.get("/api/topics").json()]
    ids = [i for i, x in srv.index()["by_id"].items() if x["type"] == "paper"]
    c.post("/api/chat/stream", json={"question": "Sort my krypton papers into regions", "history": []})
    c.post("/api/chat/stream", json={"question": "What is in these regions?", "history": [], "topics": slugs})
    c.post("/api/topics/auto-sort", json={"ids": ids, "existing_only": True})
    c.post("/api/topics/reorganize/plan", json={"ids": ids})
    for s in slugs:
        c.post(f"/api/topics/{s}/directions", json={})
    run = srv.agent_mod.open_run("q")
    talk = [{"role": "user", "content": "Which is best?"}, {"role": "assistant", "content": "The first."}]
    hand = c.post(f"/api/chats/topics-{'+'.join(slugs)}/handoff", json={"messages": talk}).json()["text"]
    assert len(fb.prompts) >= n + 4 + len(slugs), [p[:60] for p in fb.prompts[n:]]
    return "\n".join([*fb.prompts[n:], srv.agent_tools.call("list_topics", {}, run), srv._build_core(), hand])


def _named_on_the_map_by_private_titles(srv, c) -> tuple[dict, list[str]]:
    """The region the map made of shareable papers and private notes, whose automatic name is in the private titles only."""
    ids = [_add(c, title=f"Krypton plume {w}", abstract=f"{t}. " * 4) for w, t in
           (("density", "cathode erosion lifetime of the barium emitter"), ("width", "barium emitter lifetime and cathode erosion"),
            ("shape", "cathode lifetime set by barium emitter erosion"))]
    for w in ("Sourdough hydration", "Flour protein", "Bread crumb structure"):
        _add(c, title=w, abstract=f"{w} bread flour. " * 4)
    for w in ("one", "two", "three", "four"):
        _add(c, type="note", title=f"Quokka emitter {w}", body="cathode erosion lifetime barium emitter quokka " * 4, private=True)
    [r] = [r for r in srv._graph_data()["clusters"] if "quokka" in r["label"].lower()]
    assert r["name_source"] == "auto"
    return r, ids


@pytest.mark.parametrize("how", ["moved on the map", "kept", "sorted without a usable answer", "reorganized", "renamed to it",
                                 "made a subsection and back"])
def test_a_region_keeps_that_its_name_came_from_private_titles(server, how):  # noqa: F811
    srv, c = server
    fb = _use(srv, FakeBackend(script=["No idea."] * 60))
    r, ids = _named_on_the_map_by_private_titles(srv, c)
    everything = [n["id"] for n in srv._graph_data()["nodes"] if n["cluster"] == r["id"]]
    apply = lambda *changes: c.post("/api/regions/changes/apply", json={"changes": list(changes)}).json()
    if how == "moved on the map":
        c.post("/api/topics", json={"name": r["label"][:1].upper() + r["label"][1:], "members": everything})
    elif how == "kept":
        c.post("/api/regions/name", json={"region": r["id"], "name": r["label"]})
    elif how == "sorted without a usable answer":
        c.post("/api/topics/auto-sort", json={"ids": ids})
    elif how == "reorganized":
        c.post("/api/topics/reorganize", json={"groups": [{"name": r["label"], "ids": ids}]})
    elif how == "renamed to it":
        c.post("/api/topics", json={"name": "Plumes", "members": ids})
        apply({"op": "subsections", "region": "Plumes", "subsections": [{"name": "Part", "ids": ids[:2]}]},
              {"op": "rename", "region": "Plumes", "to": r["label"]})
        apply({"op": "subrename", "region": r["label"], "subsection": "Part", "to": r["label"]})
        [sub] = srv.subsections_mod.load(srv.store)
        assert sub["name"] == r["label"] and sub["automatic"], sub
    else:
        c.post("/api/regions/name", json={"region": r["id"], "name": r["label"]})
        big = c.post("/api/topics", json={"name": "Shared region", "members": [_add(c, title="Sourdough", abstract="Bread flour.")]}).json()
        apply({"op": "nest", "region": r["label"], "to": big["name"]})
        assert "quokka" in str(c.get("/api/subsections").json()).lower()
        assert "quokka" not in _told_of_regions(srv, c, fb).lower()
        apply({"op": "unnest", "subsection": r["label"], "region": big["name"]})
    [t] = [t for t in c.get("/api/topics").json() if "quokka" in t["name"].lower()]
    told = _told_of_regions(srv, c, fb).lower()
    assert "krypton plume" in told and "quokka" not in told
    # the region says so, and once you say it may be used it is a name like any other
    assert c.get(f"/api/topics/{t['slug']}").json()["name_hidden"]
    # what you wrote of it says what is in it too: it stays with the name
    c.patch(f"/api/topics/{t['slug']}", json={"description": "Where the wolverine coating belongs"})
    assert "wolverine" not in _told_of_regions(srv, c, fb).lower()
    assert c.post(f"/api/topics/{t['slug']}/directions", json={"dry": True}).json()["name_sent"] is False
    assert not c.patch(f"/api/topics/{t['slug']}", json={"name": t["name"]}).json()["name_hidden"]
    told = _told_of_regions(srv, c, fb).lower()
    assert t["name"].lower() in told and "wolverine" in told
    assert c.post(f"/api/topics/{t['slug']}/directions", json={"dry": True}).json()["name_sent"] is True


def test_a_name_you_write_is_yours_even_if_the_map_uses_it_too(server):  # noqa: F811
    srv, c = server
    fb = _use(srv, FakeBackend(script=["No idea."] * 60))
    r, ids = _named_on_the_map_by_private_titles(srv, c)
    c.post("/api/topics", json={"name": r["label"], "members": ids, "written": True})
    assert r["label"].lower() in _told_of_regions(srv, c, fb).lower()


def test_a_region_of_shareable_papers_only_keeps_its_name_for_the_ai(server):  # noqa: F811
    """Also when the name stands in no title: the map takes it from the papers' tags and summaries too."""
    srv, c = server
    fb = _use(srv, FakeBackend(script=["No idea."] * 60))
    for w in ("density", "width", "shape"):
        _add(c, title=f"Erosion of the cathode: {w}", abstract="cathode erosion lifetime barium emitter. " * 4)
    for w in ("Sourdough", "Rye", "Crumb"):
        _add(c, title=w, tags=["bread baking"], abstract="Flour and water in the oven. " * 4)
    names = {r["label"]: [n["id"] for n in srv._graph_data()["nodes"] if n["cluster"] == r["id"]] for r in srv._graph_data()["clusters"]}
    assert set(names) == {"Erosion", "Bread Baking"}  # (no title has the second)
    c.post("/api/chat/stream", json={"question": "Sort my papers into regions", "history": []})
    for told in (fb.prompts[-1], srv._build_core()):  # as the map found them
        assert all(name in told for name in names), told
    for name, ids in names.items():  # as regions of yours
        assert not c.post("/api/topics", json={"name": name, "members": ids}).json()["name_hidden"]
    _told_of_regions(srv, c, fb)
    sorting = [p for p in fb.prompts if p.startswith(("EXISTING TOPICS", "CURRENT TOPICS"))]
    assert len(sorting) == 2 and all(name in p.split("PAPERS:")[0] for name in names for p in sorting), sorting


@pytest.mark.parametrize("how", ["sorted", "changed in the chat"])
def test_a_name_from_an_ai_that_read_private_items_is_not_told_to_a_hosted_one(server, how):  # noqa: F811
    srv, c = server
    ids = [_add(c, **p) for p in PAPERS]
    secret = _add(c, title="Quokka", private=True)
    c.put("/api/privacy/settings", json={"private_ok_for_local_ai": True})
    change = {"changes": [{"op": "move", "ids": ids, "to": "Quokka plumes"}]}
    fb = _use(srv, FakeBackend("plocal", kind="local-server", script=[
        json.dumps({"topics": [{"name": "Quokka plumes", "ids": ids + [secret]}]}) if how == "sorted" else
        f"Done.\n```rb-regions\n{json.dumps(change)}\n```"]))
    if how == "sorted":
        c.post("/api/topics/auto-sort", json={"ids": [*ids, secret]})
    else:
        c.post("/api/chat/stream", json={"question": "Sort my krypton papers into regions", "history": []})
        c.post("/api/regions/changes/apply", json=change)
    assert fb.prompts and "Quokka plumes" in [t["name"] for t in c.get("/api/topics").json()]
    told = _told_of_regions(srv, c, _use(srv, FakeBackend(script=["No idea."] * 60)))
    assert "Krypton plume" in told and "Quokka" not in told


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


def test_no_finding_is_kept_from_a_private_paper(server):  # noqa: F811
    """What the AI proposed is checked again when you keep it: its paper can have been made private in between."""
    from research_brain import memory
    srv, c = server
    open_, hidden = _add(c, title="Krypton cone"), _add(c, title="Krypton quokka")
    waiting = srv.memory.propose("The plume leaves the thruster as a cone.", [hidden])
    _hide(c, hidden)
    for keep in (lambda: srv.memory.accept(waiting["id"]), lambda: srv.memory.remember("The plume is a cone.", [open_, hidden])):
        with pytest.raises(memory.MemoryError, match="private"):
            keep()
    assert srv.memory.findings()[0] == []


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


def _gone(srv, c, how: str, nid: str) -> None:
    if how == "deleted here":
        assert c.delete(f"/api/notes/{nid}").status_code == 200
    else:  # its file is taken away by another program, while the app is closed
        path = srv.store.note_path(nid)
        path.rename(srv.store.root.parent / f"{nid}.md")
        srv.store.layout.forget(nid)
        srv.privacy.configure(srv.store)


@pytest.mark.parametrize("how", ["deleted here", "file removed"])
def test_a_private_item_stays_private_when_it_is_gone(server, monkeypatch, how):  # noqa: F811
    """Answers, findings, live chats and links about it are still there after it. So the library remembers which ids and
    titles were private."""
    srv, c = server
    monkeypatch.setenv("RB_LIVE_CHAT", "1")
    fb = _use(srv, FakeBackend(script=["It is an answer."] * 30))
    [_add(c, **p) for p in PAPERS]
    later = _add(c, title="Krypton quokka", abstract="The krypton plume is quokka shaped.")
    linked = _add(c, type="note", title="Krypton notes", body="The krypton plume builds on [[Krypton quokka]].", private=False)
    srv.memory.remember("The krypton plume is quokka shaped.", [later])
    c.post("/api/chat/stream", json={"question": "How wide is the krypton plume?", "history": [], "thread": "library"})
    assert "quokka" in fb.prompts[-1].lower()
    _hide(c, later)
    srv.privacy.private_ids()
    _gone(srv, c, how, later)
    past = [{"role": "user", "content": "How wide is the krypton plume?"}, {"role": "assistant", "content": f"It is quokka shaped [[{later}]]."}]
    n = len(fb.prompts)
    c.post("/api/chat/stream", json={"question": "Why?", "history": past, "thread": "library"})
    c.post("/api/chat", json={"question": "Why?", "history": past})
    c.post("/api/general/stream", json={"question": "Why?", "history": past, "attach": [linked]})
    c.post("/api/research/stream", json={"question": "krypton plume shape?", "history": past})
    assert len(fb.prompts) >= n + 4 and any("builds on [[a private note]]" in p for p in fb.prompts[n:])
    for text in fb.prompts[n:]:
        assert "quokka" not in text.lower()


def test_a_deleted_private_item_can_come_back(server):  # noqa: F811
    """Restored it is as private as it was; made shareable, or with an item of its id that is shareable, it is not private."""
    srv, c = server
    nid = _add(c, title="Krypton quokka", abstract="Quokka shaped.", private=True)
    cut = "A line about [[Krypton quokka]]"
    assert srv.privacy.is_private_id(nid)
    undo = c.delete(f"/api/notes/{nid}").json()
    assert srv.privacy.is_private_id(nid) and "a private note" in srv.privacy.scrub(cut)
    assert c.get("/api/privacy").json()["counts"] == {"private": 0, "total": 0}
    assert c.post("/api/notes/restore", json=undo["restore"]).status_code == 201
    assert c.get(f"/api/notes/{nid}").json()["private"] and "a private note" in srv.privacy.scrub(cut)
    c.post(f"/api/notes/{nid}/privacy", json={"private": False})
    assert not srv.privacy.is_private_id(nid) and srv.privacy.scrub(cut) == cut
    c.delete(f"/api/notes/{nid}")
    assert not srv.privacy.is_private_id(nid) and srv.privacy.scrub(cut) == cut


def test_a_deleted_private_card_stays_private(server):  # noqa: F811
    srv, c = server
    pid = _add(c, **PAPERS[0])
    cid = c.post(f"/api/papers/{pid}/cards", json={"kind": "claim", "text": "The krypton plume is quokka shaped.", "private": True}).json()["id"]
    c.delete(f"/api/cards/{cid}")
    srv.privacy.refresh()
    assert srv.privacy.is_private_id(cid)


def test_a_private_note_deleted_at_once_stays_private(server):  # noqa: F811
    """Nothing asked which items are private between its making and its end."""
    srv, c = server
    nid = _add(c, type="note", title="Quokka valve", body="x", private=True)
    c.delete(f"/api/notes/{nid}")
    assert srv.privacy.scrub("on [[Quokka valve]]") == "on [[a private note]]"
    assert srv.weeks_api.weeks._ask_private("Worked on the quokka valve"), "a line of the weekly memory that names it"


LINKS = ["[[Quoll cathode]]", "[[quoll cathode#Shape|this]]", "[[Second quoll]]", "[[quoll file]]", "[[Notes/quoll file.md]]",
         "| [[Quoll cathode\\|this]] |", "[a quoll](secret-plan.md)", "[a quoll](secret-plan)", "[a quoll](<Secret plan.md>)",
         "[a quoll](Secret%20plan.md#Shape)", "[a quoll](../Notes/quoll%20file.md \"quoll\")", "[a quoll](Quoll%20cathode.md)",
         "[a quoll](obsidian://open?vault=Lab&file=Notes%2Fquoll%20file)", "[1]: quoll%20file.md"]


@pytest.mark.parametrize("link", LINKS)
def test_any_link_to_a_private_note_is_taken_out(server, tmp_path, link):  # noqa: F811
    """By an alias (Obsidian's front matter), by its file's name, and written as a Markdown link."""
    srv, c = server
    fb = _use(srv, FakeBackend())
    nid = _add(c, type="note", title="Secret plan", body="Not for others.", private=True)
    path = srv.store.note_path(nid)
    path.write_text(path.read_text(encoding="utf-8").replace("---\n", "---\naliases:\n  - Quoll cathode\nalias: Second quoll, Other\n", 1), encoding="utf-8", newline="\n")
    path.rename(path.with_name("quoll file.md"))
    srv.store.layout.forget(nid)
    srv.privacy.refresh()
    assert srv.privacy.is_private_id(nid), srv.store.layout.names()
    keep = "[a site](https://example.org/a.md) and [other](krypton-plume.md) and [[Krypton plume]] and f[x](t)"
    shared = _add(c, type="paper", title="Krypton plume", summary=f"Krypton plume, see\n{link}\nand {keep}.", private=False)
    c.post("/api/general/stream", json={"question": "krypton plume?", "attach": [shared]})
    assert "a private note" in fb.prompts[-1] and "quoll" not in fb.prompts[-1].lower() and keep in fb.prompts[-1]
    assert srv.privacy.find_leaks(link) == [nid]
    assert "a private note" in srv.privacy.scrub(link), "also when it is the only link in the text"
    out = c.post("/api/export", json={"ids": [shared]}).json()["path"]
    pages = "".join(p.read_text(encoding="utf-8").lower() for p in Path(out).rglob("*") if p.suffix in (".html", ".md", ".json"))
    assert "krypton plume" in pages and "quoll" not in pages and "secret" not in pages
    path.with_name("quoll file.md").unlink()
    srv.store.layout.forget(nid)
    srv.privacy.refresh()
    assert srv.privacy.find_leaks(link) == [nid], "also once it is deleted"


def test_a_lock_on_one_idea_card_reaches_what_was_told_of_it(server, monkeypatch):  # noqa: F811
    """A live chat and a Research run that were given a card, on a paper that stays shareable."""
    srv, c = server
    monkeypatch.setenv("RB_LIVE_CHAT", "1")
    ids = [_add(c, **p) for p in PAPERS]
    cards = [c.post(f"/api/papers/{ids[0]}/cards", json={"kind": "claim", "text": f"The krypton plume is {w}, see [[{ids[1]}]].", "private": False}).json()["id"]
             for w in ("quokka shaped", "dense")]
    fb = _use(srv, FakeBackend())

    def ask(q: str, *before: str) -> str:
        history = [m for b in before for m in ({"role": "user", "content": b}, {"role": "assistant", "content": "An answer."})]
        c.post("/api/chat/stream", json={"question": q, "history": history, "thread": "library"})
        return fb.prompts[-1]

    def lock(private: bool) -> None:
        assert c.patch(f"/api/cards/{cards[0]}", json={"private": private}).status_code == 200
    first, more = "How is the krypton plume shaped?", "And why?"
    assert "plume is quokka shaped" in ask(first) and "plume is quokka shaped" in ask(more, first)
    lock(True)
    again = ask("How dense is the krypton plume?", first, more)
    assert "quokka" not in again and "plume is dense" in again
    lock(False)

    class Slow(FakeBackend):
        def ask_stream(self, prompt, *, system="", timeout=180):
            yield from super().ask_stream(prompt, system=system, timeout=timeout)
            if len(self.prompts) == 2:
                lock(True)
    fb = _use(srv, Slow(script=['{"action": "cards", "query": "krypton plume"}', '{"action": "search", "query": "krypton"}'] * 5))
    events = _sse(c.post("/api/research/stream", json={"question": "How wide is the krypton plume?"}).text)
    assert "plume is quokka shaped" in fb.prompts[1] and len(fb.prompts) == 2
    assert events[-1][0] == "error" and "was made private" in events[-1][1]["detail"]


def test_an_answer_that_drew_on_a_private_item_without_citing_it_is_left_out(server):  # noqa: F811
    """Its sources say what it was given (static/app.js sends their ids with the conversation), an idea card too."""
    srv, c = server
    fb = _use(srv, FakeBackend(script=['{"action": "answer", "text": "Yes."}'] * 40))
    ids = [_add(c, **p) for p in PAPERS]
    card = c.post(f"/api/papers/{ids[1]}/cards", json={"kind": "claim", "text": "The krypton plume is wide.", "private": False}).json()["id"]
    got = c.post("/api/chat", json={"question": "How wide is the krypton plume?", "history": []}).json()
    assert set(got["given"]) == {card, *ids}
    done = _sse(c.post("/api/research/stream", json={"question": "How wide is the krypton plume?"}).text)[-1][1]
    assert set(done["given"]) == set(ids), "the card was not given to it"

    def talk(sources: list, **kw) -> list[dict]:
        return [m for i in range(30) for m in ({"role": "user", "content": f"Question {i}?"}, {
            "role": "assistant", "content": f"It is {'quokka shaped' if not i else 'plain'}.", **({"sources": sources, **kw} if not i else {})})]
    for told, private in ((talk([ids[1], ids[0]]), ids[0]), (talk([ids[1]], given=[card]), card)):
        fb.prompts.clear()
        stored = [{**m, **({"sources": [{"id": i, "title": "It"} for i in m["sources"]]} if "sources" in m else {})} for m in told]
        c.put("/api/chats/library", json={"messages": stored})  # its first turns are folded into the summary
        assert srv.chats_mod.load(srv.store, "library")["summary"].count("quokka") == 1
        c.put("/api/chats/general", json={"messages": stored[:4]})
        assert c.get("/api/chats/general").json()["messages"][1].get("given") == told[1].get("given")
        c.post("/api/chats/general/compact", json={"history": told[:12], "covers": 2, "pinned": [1], "summary": "- Something."})

        def ask_all() -> list[str]:
            fb.prompts.clear()
            c.post("/api/chat", json={"question": "Why?", "history": told[:4]})
            c.post("/api/chat", json={"question": "Why?", "history": told[2:6], "thread": "library"})
            c.post("/api/chat", json={"question": "Why?", "history": told[:12], "thread": "general"})
            c.post("/api/research/stream", json={"question": "Why?", "history": told[:4]})
            c.post("/api/chats/topics-x/compact/draft", json={"history": told[:20]})
            assert len(fb.prompts) == 5
            return list(fb.prompts)
        before = ask_all()
        assert all("quokka shaped" in t for t in before) and not any(card in t for t in before)
        _hide(c, private) if private != card else c.patch(f"/api/cards/{card}", json={"private": True})
        assert all("quokka" not in t and "plain" in t for t in ask_all())
        out = srv.chats_mod.history_for_ai(told[:4], srv._ai_agent())
        assert out[1]["fp"] == srv.compaction_mod.fp("assistant", told[1]["content"]) and srv.chats_mod.history_for_ai(out, srv._ai_agent()) == out
        c.delete("/api/chats/library")
        c.delete("/api/chats/general")
        srv.store.update(ids[0], {"private": False})


def test_you_are_told_when_earlier_answers_were_left_out(server):  # noqa: F811
    srv, c = server
    _use(srv, FakeBackend(script=['{"action": "answer", "text": "Yes."}'] * 9))
    ids = [_add(c, **p) for p in PAPERS]
    past = _talked(ids)

    def told() -> list:
        body = {"question": "Why?", "history": past}
        out = [c.post("/api/chat", json=body).json()]
        return [x.get("left_out") for x in out + [_sse(c.post(f"/api/{u}/stream", json=body).text)[-1][1] for u in ("chat", "general", "research")]]
    assert told() == [None] * 4
    _hide(c, ids[0])
    assert told() == [1] * 4
    c.put("/api/chats/library", json={"messages": [{"role": "user", "content": "Why?"}, {"role": "assistant", "content": "Yes.", "left_out": 1}]})
    assert c.get("/api/chats/library").json()["messages"][1]["left_out"] == 1


def test_a_note_named_like_a_deleted_private_one_is_private(server):  # noqa: F811
    """Its version history still offers the private one's text. Saying that it may be shared is followed."""
    srv, c = server
    c.put("/api/privacy/settings", json={"private_by_default": []})
    old = _add(c, type="note", title="Quokka plan", body="The okapi idea.", private=True)
    c.put(f"/api/notes/{old}", json={"body": "The okapi idea, second text."})
    assert c.delete(f"/api/notes/{old}").status_code == 200
    new = _add(c, type="note", title="Quokka plan")
    assert new == old
    kept = [v for v in c.get(f"/api/notes/{new}/versions").json()["versions"] if "okapi" in str(c.get(f"/api/notes/{new}/versions/{v['id']}").json())]
    assert kept and c.post(f"/api/notes/{new}/versions/{kept[0]['id']}/restore").status_code == 200
    n = c.get(f"/api/notes/{new}").json()
    assert "okapi" in n["body"] and n["private"] is True
    assert c.get(f"/api/notes/{_add(c, type='note', title='Another plan')}").json()["private"] is False
    c.delete(f"/api/notes/{new}")
    assert c.get(f"/api/notes/{_add(c, type='note', title='Quokka plan', private=False)}").json()["private"] is False


def test_a_library_tool_result_is_checked_before_the_model_reads_it(server):  # noqa: F811
    """A shareable note may hold a private note's words, or a link to it, which no choice of items leaves out."""
    srv, c = server
    idea = "Pulse the anode at half the breathing mode so that the quokka plume locks to the drive and stays narrow for hours"
    secret = _add(c, type="note", title="Quokka drive", body=idea, private=True)
    copied = _add(c, type="note", title="Meeting", body=f"We said: {idea}.", private=False)
    links = _add(c, type="note", title="Agenda", body=f"First [[{secret}]], then lunch.", private=False)
    run = srv.agent_mod.open_run("q")
    assert srv.agent_tools.call("read_note", {"id": copied}, run).startswith("Withheld: this result included private notes")
    out = srv.agent_tools.call("read_note", {"id": links}, run)
    assert "First [[a private note]], then lunch." in out and "quokka" not in out.lower()
