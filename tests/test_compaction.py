"""Compacting a long conversation (app/compaction.py), only near what the AI can hold and only after you review it:
the thresholds follow the model's context window; the AI's draft goes through the privacy check and the send log
with any agent; once compacted, the AI is sent the summary, the messages you kept word for word and the recent
ones (every message stays on screen); it can be undone until a message uses it; it is kept with the conversation
and in Past chats. The hard limit is never silent (tests/test_chat_session.py)."""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from test_cards import FakeAgent  # noqa: E402
from test_chat_session import _ask, _library, _use, live  # noqa: E402,F401  (live: the fixture)


def _history(n_exchanges: int) -> list[dict]:
    h = []
    for k in range(n_exchanges):
        h.append({"role": "user", "content": f"Question {k}: tell me OLDFACT-{k} about iodine lines."})
        h.append({"role": "assistant", "content": f"Answer {k}: the iodine line ratio is 0.{k} at OLDANS-{k}."})
    h[0]["content"] = "Question 0: my thruster runs at PINNED-ONE 250 V, remember that."
    return h


def _agent(srv, monkeypatch):
    def reply(prompt):
        if "Write a summary of the EARLIER CONVERSATION" in prompt:
            return "- SUMMARY-MARK: iodine line ratios rise with voltage."
        return "An answer about iodine."
    return _use(srv, monkeypatch, FakeAgent(reply, id="fakecompact", kind="cli"))


def test_thresholds_follow_the_context_window_and_the_setting(live):
    from research_brain import compaction as cp
    st = cp.status(150_000, 200_000)
    assert st["soft"] == 150_000 and st["hard"] == 180_000 and st["over_soft"] and not st["over_hard"]
    assert cp.status(185_000, 200_000)["over_hard"]
    cp.save_level("later")
    assert cp.status(150_000, 200_000)["over_soft"] is False
    cp.save_level("off")
    assert cp.status(199_000, 200_000)["soft"] is None and cp.status(199_000, 200_000)["over_hard"]
    cp.save_level("default")
    srv, c, _ = live
    assert c.get("/api/compact-settings").json()["level"] == "default"
    assert c.put("/api/compact-settings", json={"level": "earlier"}).json()["level"] == "earlier"
    assert c.put("/api/compact-settings", json={"level": "never"}).status_code == 400
    # a local model's window is its own (small); a hosted agent without a report gets a conservative one
    local = FakeAgent("x", id="fakelocalwin", kind="local-server")
    assert cp.window_for(local) == srv.LOCAL_CONTEXT_CHARS // 4
    assert cp.window_for(FakeAgent("x", id="fakehosted")) == cp.HOSTED_WINDOW


def test_review_compact_and_what_the_ai_is_sent_afterwards_with_any_agent(live, monkeypatch):
    srv, c, cs = live
    from research_brain import agents, privacy
    agent = _agent(srv, monkeypatch)
    try:
        _library(srv, c)
        hist = _history(5)  # 10 messages: the last 3 exchanges (6 messages) always stay in full
        d = c.post("/api/chats/library/compact/draft", json={"history": hist}).json()
        assert d["covers"] == 4 and [m["i"] for m in d["messages"]] == [0, 1, 2, 3]
        assert d["summary"] == "- SUMMARY-MARK: iodine line ratios rise with voltage."
        assert d["after_tokens"] < d["before_tokens"]
        draft_prompt = agent.prompts[-1]
        assert "OLDFACT-1" in draft_prompt and "OLDFACT-4" not in draft_prompt  # only the older messages
        assert any(e.get("purpose") == "chat compact" for e in privacy.read_log(50))  # checked and logged
        r = c.post("/api/chats/library/compact", json={"history": hist, "summary": d["summary"] + "\n- edited by me",
                                                       "covers": d["covers"], "pinned": [0]}).json()
        assert r == {"ok": True, "compacted": 4, "can_undo": True}
        loc = c.post("/api/chats/library/compact/locate", json={"history": hist}).json()
        assert loc["compacted"] == 4 and loc["pinned"] == [0] and loc["can_undo"]
        # the next question: summary (as edited), the pinned message word for word, the recent messages
        meta, done = _ask(c, "And at 300 V?", hist)
        sent = agent.prompts[-1]
        assert "SUMMARY-MARK" in sent and "edited by me" in sent and "PINNED-ONE 250 V" in sent
        assert all(f"OLDFACT-{k}" in sent and f"OLDANS-{k}" in sent for k in (2, 3, 4))  # the last 3 exchanges: in full
        assert "OLDFACT-1" not in sent and "OLDANS-1" not in sent and "OLDANS-0" not in sent  # summarised (still on screen)
        assert done["answer"]
        comp = srv.chats_mod.compaction(srv.store, "library")
        assert comp["used"] is True  # a message went out with it: no undo now
        assert c.post("/api/chats/library/compact/undo").status_code == 409
    finally:
        agents.unregister(agent.id)


def test_nothing_older_to_compact_and_an_empty_summary_are_refused(live, monkeypatch):
    srv, c, _ = live
    from research_brain import agents
    agent = _agent(srv, monkeypatch)
    try:
        r = c.post("/api/chats/library/compact/draft", json={"history": _history(3)})
        assert r.status_code == 400 and "last 3 exchanges" in r.json()["detail"]
        r = c.post("/api/chats/library/compact", json={"history": _history(5), "summary": "  ", "covers": 4})
        assert r.status_code == 400
    finally:
        agents.unregister(agent.id)


def test_undo_before_a_message_uses_it_and_a_second_compaction_keeps_the_first(live, monkeypatch):
    srv, c, _ = live
    from research_brain import agents
    agent = _agent(srv, monkeypatch)
    try:
        hist = _history(5)
        c.post("/api/chats/library/compact", json={"history": hist, "summary": "- first summary", "covers": 4, "pinned": [0]})
        assert c.post("/api/chats/library/compact/undo").json() == {"ok": True}
        assert srv.chats_mod.compaction(srv.store, "library") is None
        c.post("/api/chats/library/compact", json={"history": hist, "summary": "- first summary", "covers": 4, "pinned": [0]})
        longer = hist + _history(8)[10:]  # 6 more messages
        d = c.post("/api/chats/library/compact/draft", json={"history": longer}).json()
        assert d["done"] == 4 and d["covers"] == 10
        assert "first summary" in agent.prompts[-1] and "OLDFACT-1" not in agent.prompts[-1]  # builds on it
        c.post("/api/chats/library/compact", json={"history": longer, "summary": "- second summary", "covers": 10})
        comp = srv.chats_mod.compaction(srv.store, "library")
        assert [p["content"] for p in comp["pinned"]] == [hist[0]["content"]]  # still kept word for word
        assert c.post("/api/chats/library/compact/locate", json={"history": longer}).json()["compacted"] == 10
        c.post("/api/chats/library/compact/undo")
        assert srv.chats_mod.compaction(srv.store, "library")["summary"] == "- first summary"
    finally:
        agents.unregister(agent.id)


def test_kept_with_the_conversation_after_saves_and_in_past_chats(live, monkeypatch):
    srv, c, _ = live
    from research_brain import agents
    agent = _agent(srv, monkeypatch)
    try:
        hist = _history(5)
        c.put("/api/chats/library", json={"messages": hist, "title": "Iodine"})
        c.post("/api/chats/library/compact", json={"history": hist, "summary": "- kept", "covers": 4})
        c.put("/api/chats/library", json={"messages": hist + _history(6)[10:], "title": "Iodine"})  # the page saves again
        assert srv.chats_mod.compaction(srv.store, "library")["summary"] == "- kept"
        c.put("/api/chats/library~abc123", json={"messages": hist, "title": "Iodine"})  # New chat keeps it in Past chats
        assert srv.chats_mod.compaction(srv.store, "library~abc123")["summary"] == "- kept"
        c.put("/api/chats/library", json={"messages": [], "title": ""})  # the new conversation starts clean
        assert srv.chats_mod.compaction(srv.store, "library") is None
    finally:
        agents.unregister(agent.id)


def test_claude_live_session_starts_again_from_the_compacted_conversation(live):
    srv, c, cs = live
    _library(srv, c)
    hist = _history(5)
    _ask(c, "First question about iodine?", [])
    c.post("/api/chats/library/compact", json={"history": hist, "summary": "- LIVE-SUMMARY", "covers": 4, "pinned": [0]})
    meta, _ = _ask(c, "And at 300 V?", hist)
    first = cs.FakeSession.log[-1][1]
    assert meta["turn"] == 1  # a new session, seeded with the compacted conversation
    assert "LIVE-SUMMARY" in first and "PINNED-ONE 250 V" in first and "OLDANS-4" in first and "OLDANS-1" not in first


def test_the_stream_reports_the_conversation_size_first(live):
    srv, c, _ = live
    _library(srv, c)
    r = c.post("/api/chat/stream", json={"question": "What sets the line ratios?", "history": [], "thread": "library"})
    first = r.text.split("\n\n")[0]
    assert first.startswith("event: conversation")
    import json
    d = json.loads(first.split("data:", 1)[1])
    assert d["window"] > 0 and d["tokens"] > 0 and d["hard"] == int(d["window"] * 0.9) and d["compacted"] == 0


def test_locate_says_how_full_the_conversation_is_and_whether_it_can_be_compacted(live, monkeypatch):
    """The chat's header shows a Compact button any time, and a thin bar of how much of the AI's context the
    conversation uses: /compact/locate says both, for any conversation (not only one near the limit)."""
    srv, c, _ = live
    from research_brain import agents
    agent = _agent(srv, monkeypatch)
    try:
        short = c.post("/api/chats/library/compact/locate", json={"history": _history(3)}).json()
        assert short["can_compact"] is False and short["keep"] == 3  # the last 3 exchanges always stay
        s = short["status"]
        assert 0 < s["tokens"] < s["window"] and s["over_soft"] is False
        longer = c.post("/api/chats/library/compact/locate", json={"history": _history(5)}).json()
        assert longer["can_compact"] is True and longer["status"]["tokens"] > s["tokens"]
        # once compacted, the size is what the AI is sent now (the summary, not the older messages)
        hist = _history(5)
        d = c.post("/api/chats/library/compact/draft", json={"history": hist}).json()
        c.post("/api/chats/library/compact", json={"history": hist, "summary": "- short", "covers": d["covers"]})
        after = c.post("/api/chats/library/compact/locate", json={"history": hist}).json()
        assert after["compacted"] == 4 and after["can_compact"] is False
        assert after["status"]["tokens"] < longer["status"]["tokens"]
    finally:
        agents.unregister(agent.id)


def test_a_message_pinned_after_compacting_is_sent_word_for_word_again(live, monkeypatch):
    """A message above the divider is summarised for the AI. Pin a part of it in the chat and it is sent word for
    word again with the summary; Undo is as it was, and a message that is not summarised needs nothing."""
    srv, c, _ = live
    hist = _history(5)
    c.post("/api/chats/library/compact", json={"history": hist, "summary": "- the summary", "covers": 4})
    assert c.post("/api/chats/library/compact/keep", json={"history": hist, "index": 7}).json() == {"kept": False}
    assert c.post("/api/chats/library/compact/keep", json={"history": hist, "index": 99}).json() == {"kept": False}
    assert not srv.chats_mod.compaction(srv.store, "library")["pinned"]
    for _ in range(2):  # twice: kept once
        assert c.post("/api/chats/library/compact/keep", json={"history": hist, "index": 3}).json() == {"kept": True}
    comp = srv.chats_mod.compaction(srv.store, "library")
    assert [p["content"] for p in comp["pinned"]] == [hist[3]["content"]]
    block = srv.compaction_mod.summary_block(comp)
    assert "- the summary" in block and "OLDANS-1" in block and "OLDANS-0" not in block
    loc = c.post("/api/chats/library/compact/locate", json={"history": hist}).json()
    assert loc["compacted"] == 4 and loc["pinned"] == [3] and loc["can_undo"]
    assert c.post("/api/chats/library/compact/undo").json() == {"ok": True}
    assert srv.chats_mod.compaction(srv.store, "library") is None
    assert c.post("/api/chats/none-such-key!/compact/keep", json={"history": hist, "index": 3}).status_code in (400, 404)
