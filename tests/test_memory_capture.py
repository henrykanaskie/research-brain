"""What the AI may add to Memory (app/memory.py about.md, app/server.py _take_memory).

A small local model once kept eight "about you" lines in one chat, most of them facts about papers and physics,
and they came back in every later answer. So a line the AI tags with <remember> is kept only when it is about the
user (their field, project, level or preferences), is not a near duplicate, fits while memory isn't full, and is
the first from that conversation; models running on this computer don't add to memory unless you allow it.
"""
from __future__ import annotations

import pytest

from test_agents import FakeBackend, data_dir, server  # noqa: F401  (fixtures)


@pytest.mark.parametrize("text", [
    "The user is a PhD student working on Hall thruster breathing-mode oscillations.",
    "Prefers derivations step by step with SI units.",
    "They are a second-year graduate student in astrophysics.",
    "User wants answers with Python examples.",
])
def test_facts_about_the_user_are_kept(text):
    from research_brain import memory
    assert memory.about_fact_ok(text) == ""


@pytest.mark.parametrize("text", [
    "The breathing mode oscillates at 20 kHz.",           # physics, with units
    "Xenon is a noble gas used in thrusters.",            # a fact, no person
    "Plasma physics is the study of ionized gases.",
    "The model is a transformer with 12 layers.",
    "This conversation is about the Debye sheath.",       # the chat itself
    "The paper by Bray reports a 17 percent gain.",       # a paper
    "[[n-abc123]] measured the plume angle.",             # a citation
    "ok",
])
def test_facts_about_the_material_are_not(text):
    from research_brain import memory
    assert memory.about_fact_ok(text) != ""


def test_near_duplicates_and_a_full_memory_are_refused_for_the_ai_but_not_for_you(data_dir, tmp_path):
    from research_brain import memory as M
    mem = M.Memory(tmp_path / "mem")
    mem.ensure_layout()
    mem.add_about("The user is a PhD student working on Hall thrusters.", auto=True)
    with pytest.raises(M.MemoryError, match="already"):
        mem.add_about("The user is a PhD student who works on Hall thrusters.", auto=True)
    for i in range(M.ABOUT_MAX - 1):
        mem.add_about(f"You added line number {i} by hand", auto=False)
    assert mem.about()["full"]
    with pytest.raises(M.MemoryError, match="full"):
        mem.add_about("The user prefers short answers with equations.", auto=True)
    # you can still add your own: the oldest line goes, as before
    mem.add_about("I teach a plasma course this term", auto=False)
    assert len(mem.about()["items"]) == M.ABOUT_MAX


def test_one_line_per_conversation_and_never_about_papers(server):
    srv, c = server
    from research_brain import agents
    fb = FakeBackend("fake-big", script=[
        "Answer one.\n<remember>The breathing mode oscillates at 20 kHz.</remember>",
        "Answer two.\n<remember>The user is a PhD student working on Hall thruster oscillations.</remember>",
        "Answer three.\n<remember>The user prefers derivations step by step.</remember>",
        "Answer four.\n<remember>The user prefers derivations step by step.</remember>",
    ])
    agents.register(fb)
    try:
        c.put("/api/agents/active", json={"id": "fake-big"})
        c.post("/api/notes", json={"type": "paper", "title": "Breathing mode", "abstract": "Oscillations near 20 kHz."})
        # a follow-up in the same thread (it has history); a chat with no history starts a new conversation
        ask = lambda q, thread: c.post("/api/chat", json={"question": q, "thread": thread,  # noqa: E731
                                                          "history": [{"role": "user", "content": "earlier"}]}).json()
        r1 = ask("What frequency?", "library")
        assert "<remember>" not in r1["answer"] and not r1.get("remembered")  # physics: not kept, tag still removed
        r2 = ask("Who am I?", "library")
        assert r2.get("remembered") == ["The user is a PhD student working on Hall thruster oscillations."]
        r3 = ask("Go on", "library")
        assert not r3.get("remembered")  # this conversation already added its line
        r4 = ask("Hello", "paper-xyz")
        assert r4.get("remembered") == ["The user prefers derivations step by step."]  # another conversation may
        items = c.get("/api/memory/about").json()["items"]
        assert [i["text"] for i in items] == ["The user is a PhD student working on Hall thruster oscillations.",
                                              "The user prefers derivations step by step."]
        assert "<remember>" in fb.prompts[-1][0] or "<remember>" in fb.prompts[-1][1]  # a hosted model is told
    finally:
        agents.unregister("fake-big")


def test_models_on_this_computer_add_nothing_unless_allowed(server):
    srv, c = server
    from research_brain import agents
    fb = FakeBackend("fake-local", script=["A.\n<remember>The user studies iodine Hall thrusters.</remember>"] * 3)
    fb.kind = "local-server"
    agents.register(fb)
    try:
        c.put("/api/agents/active", json={"id": "fake-local"})
        c.post("/api/notes", json={"type": "paper", "title": "Iodine", "abstract": "Iodine propellant."})
        r = c.post("/api/chat", json={"question": "Tell me", "history": [], "thread": "t-local-1"}).json()
        assert not r.get("remembered") and "<remember>" not in r["answer"]
        assert "<remember>" not in fb.prompts[-1][0] and "<remember>" not in fb.prompts[-1][1]  # not even asked
        assert c.get("/api/memory/about").json()["local_models"] is False
        assert c.put("/api/memory/about-local", json={"on": True}).json()["local_models"] is True
        r = c.post("/api/chat", json={"question": "Tell me", "history": [], "thread": "t-local-2"}).json()
        assert r.get("remembered") == ["The user studies iodine Hall thrusters."]
    finally:
        agents.unregister("fake-local")
        c.put("/api/memory/about-local", json={"on": False})
