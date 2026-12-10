"""Live chat sessions (app/chat_session.py): with Claude, a chat thread keeps one conversation open, so a
follow-up sends only the question and the library material the conversation hasn't had, not everything again.
A new conversation (New chat, other history, another thread) starts a new session; a session that fails before
answering falls back to the usual call with the whole context; every message still goes through the privacy
check and the send log, and each answer is counted once."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
from rb_app import load_server  # noqa: E402
from test_cards import FakeAgent  # noqa: E402


@pytest.fixture()
def live(tmp_path, monkeypatch):
    srv = load_server(monkeypatch, tmp_path, fake_claude=True, RB_DATA_DIR=tmp_path / "data", RB_MEMORY_WATCH="0",
                      RB_WATCH="0", RB_AUTO_EXPORT="0", RB_AGENT="claude", RB_FAKE_STREAM_DELAY="0", RB_LIVE_CHAT=None)
    from fastapi.testclient import TestClient
    from research_brain import chat_session
    chat_session.close_all()
    chat_session.FakeSession.log.clear()
    with TestClient(srv.app) as c:
        yield srv, c, chat_session
    chat_session.close_all()


def _paper(srv, c, title, text, **kw):
    nid = c.post("/api/notes", json={"type": "paper", "title": title, **kw}).json()["id"]
    srv.store.text_path(nid).write_text(text, encoding="utf-8")
    return nid


def _ask(c, question, history=(), thread="library", **kw):
    r = c.post("/api/chat/stream", json={"question": question, "history": list(history), "thread": thread, **kw})
    assert r.status_code == 200, r.text
    events = []
    for frame in r.text.split("\n\n"):
        ev, data = "message", []
        for line in frame.split("\n"):
            if line.startswith("event:"):
                ev = line[6:].strip()
            elif line.startswith("data:"):
                data.append(line[5:].strip())
        if data:
            events.append((ev, json.loads("\n".join(data))))
    meta = next((d for e, d in events if e == "meta"), None)
    done = next((d for e, d in events if e == "done"), None)
    err = next((d for e, d in events if e == "error"), None)
    assert err is None, err
    return meta, done


IODINE = "Electron impact excitation cross sections of iodine set the line ratios in iodine Hall thrusters. " * 12
STARS = "Molecular bands of titanium oxide dominate the stellar spectra of cool M dwarf stars. " * 12


def _library(srv, c):
    a = _paper(srv, c, "Electron impact excitation of iodine", IODINE, abstract="Iodine excitation cross sections.")
    b = _paper(srv, c, "Spectra of cool dwarf stars", STARS, abstract="Titanium oxide bands in M dwarfs.")
    return a, b


def test_a_follow_up_about_the_answer_sends_only_the_question(live):
    srv, c, cs = live
    _library(srv, c)
    q1 = "What sets the line ratios in iodine thrusters?"
    meta, done = _ask(c, q1)
    assert meta == {"library": True, "live": True, "turn": 1}
    first = cs.FakeSession.log[-1][1]
    assert "RELEVANT PASSAGES" in first and "TASK:" in first and "iodine" in first.lower()
    assert "live session, turn 1" in done["answer"]

    hist = [{"role": "user", "content": q1}, {"role": "assistant", "content": done["answer"]}]
    meta, done = _ask(c, "Explain that more simply", hist)
    assert meta["library"] is False and meta["turn"] == 2
    second = cs.FakeSession.log[-1][1]
    assert second == "QUESTION: Explain that more simply"  # no passages, no notes, no earlier conversation
    assert "live session, turn 2" in done["answer"]
    assert len(second) < len(first) / 20
    # the page still gets the passages it shows under the answer
    assert done["passages"]


def test_a_new_topic_sends_only_the_library_material_not_sent_before(live):
    srv, c, cs = live
    _library(srv, c)
    q1 = "What sets the line ratios in iodine thrusters?"
    _, d1 = _ask(c, q1)
    first = cs.FakeSession.log[-1][1]
    hist = [{"role": "user", "content": q1}, {"role": "assistant", "content": d1["answer"]}]
    meta, _ = _ask(c, "Which molecular bands dominate the spectra of cool M dwarf stars?", hist)
    second = cs.FakeSession.log[-1][1]
    assert meta["library"] is True
    assert second.startswith("MORE FROM THE STUDENT'S LIBRARY") and second.endswith(
        "QUESTION: Which molecular bands dominate the spectra of cool M dwarf stars?")
    assert "titanium oxide" in second.lower()
    # what the conversation already has isn't sent again
    sent_before = {b for b in first.split("\n\n### ") if "Electron impact excitation" in b}
    assert sent_before and not any(b in second for b in sent_before)
    assert "EARLIER CONVERSATION" not in second and "TASK:" not in second


def test_new_chat_other_history_or_another_thread_start_a_new_conversation(live):
    srv, c, cs = live
    a, _ = _library(srv, c)
    q1 = "What sets the line ratios in iodine thrusters?"
    _, d1 = _ask(c, q1)
    hist = [{"role": "user", "content": q1}, {"role": "assistant", "content": d1["answer"]}]
    _ask(c, "Why?", hist)
    # New chat: the page saves the thread empty, then asks with no history
    assert c.put("/api/chats/library", json={"messages": [], "title": "Whole library"}).status_code == 200
    meta, d = _ask(c, "Why?")
    assert meta["turn"] == 1 and "live session, turn 1" in d["answer"] and "TASK:" in cs.FakeSession.log[-1][1]
    # history the session wasn't part of (an earlier chat reopened): everything again, in a new session
    meta, d = _ask(c, "And the dwarfs?", [{"role": "user", "content": "Something else"},
                                          {"role": "assistant", "content": "..."}])
    assert meta["turn"] == 1 and "EARLIER CONVERSATION" in cs.FakeSession.log[-1][1]
    # another thread has its own conversation
    meta, _ = _ask(c, "What is this paper about?", thread=f"paper:{a}", paper=a)
    assert meta["turn"] == 1 and cs.FakeSession.log[-1][0] == f"paper:{a}"


def test_a_session_that_fails_falls_back_to_the_usual_call(live, monkeypatch):
    srv, c, cs = live
    _library(srv, c)
    monkeypatch.setenv("RB_FAKE_LIVE_FAIL", "1")
    meta, done = _ask(c, "What sets the line ratios in iodine thrusters?")
    assert "Responding to" in done["answer"] and "live session" not in done["answer"]  # the usual call
    assert done["passages"]
    monkeypatch.delenv("RB_FAKE_LIVE_FAIL")
    meta, done = _ask(c, "What sets the line ratios in iodine thrusters?")
    assert "live session, turn 1" in done["answer"]  # a fresh session next time


def test_live_turns_are_privacy_checked_logged_and_counted(live):
    srv, c, cs = live
    from research_brain import privacy
    from research_brain.store import set_private
    _library(srv, c)
    secret = c.post("/api/notes", json={"type": "note", "title": "Iodine line ratio idea",
                                         "body": "My unpublished idea: iodine line ratios track the sheath potential "
                                                 "through metastable quenching zebrafish."}).json()["id"]
    n = srv.store.get(secret)
    set_private(n, True)
    srv.store.save(n)
    privacy.refresh()
    sends = lambda: [e for e in privacy.read_log(500) if e.get("purpose") == "chat"]  # noqa: E731
    replies = lambda: [e for e in privacy.read_replies(500) if e.get("purpose") == "chat"]  # noqa: E731
    q1 = "What do iodine line ratios track?"
    _, d1 = _ask(c, q1)
    hist = [{"role": "user", "content": q1}, {"role": "assistant", "content": d1["answer"]}]
    _ask(c, "Explain that more simply", hist)
    assert len(sends()) == 2 and len(replies()) == 2  # each turn: one logged send, one counted answer
    assert all("zebrafish" not in m and secret not in m for _, m in cs.FakeSession.log)


def test_off_or_another_agent_uses_the_usual_call(live, monkeypatch):
    srv, c, cs = live
    _library(srv, c)
    monkeypatch.setenv("RB_LIVE_CHAT", "0")
    meta, done = _ask(c, "What sets the line ratios in iodine thrusters?")
    assert meta is None and "live session" not in done["answer"] and not cs.FakeSession.log


def test_plan_unit():
    from research_brain import chat_session as cs
    s = cs.FakeSession("k", "claude", "", "sys")
    ctx = ("WHAT YOU REMEMBER ABOUT THE USER (x):\nlikes plasma"
           "\n\n---\nRELEVANT PASSAGES (most relevant first):\n\n### [[a]] p. 1\nalpha\n\n### [[b]] p. 2\nbeta"
           "\n\n---\nHOW THESE ARE CONNECTED ON THE STUDENT'S MAP:\n\n[[a]] links to [[b]]"
           "\n\n---\nQUESTION: first?")
    m, lib = cs.plan(s, "Answer it.", ctx, "first?")
    assert lib and m.endswith("TASK: Answer it.") and "alpha" in m
    cs.commit(s, "first?")
    ctx2 = ctx.replace("### [[b]] p. 2\nbeta", "### [[b]] p. 2\nbeta\n\n### [[c]] p. 9\ngamma").replace("first?", "next?")
    m, lib = cs.plan(s, "Answer it.", ctx2, "What about the gamma result in the second study?")
    assert lib and "gamma" in m and "alpha" not in m and "WHAT YOU REMEMBER" not in m and "TASK:" not in m
    cs.commit(s, "next?")
    m, lib = cs.plan(s, "Answer it, out loud.", ctx2.replace("next?", "why?"), "why?")
    assert not lib and m == "QUESTION: why?\n\n---\nTASK: Answer it, out loud."  # the task changed: it goes again
    assert cs.conversational("Can you give an example of that?") and not cs.conversational(
        "Which papers in my library measure the sheath potential in xenon discharges at low pressure?")


# ---------------------------------------------------------------- any other agent: a stable prefix
def _use(srv, monkeypatch, agent):
    from research_brain import agents
    agents.register(agent)
    monkeypatch.setenv("RB_AGENT", agent.id)
    agents.forget_detection()
    return agent


def test_another_agent_gets_a_stable_prefix_and_a_follow_up_adds_only_the_question(live, monkeypatch):
    """Codex, Gemini, a local server...: each turn sends the conversation kept server-side, beginning exactly as
    the turn before (the library material that went with turn 1 isn't retrieved again or reordered), and a
    conversational follow-up adds only its question. Sent, logged and counted once per turn."""
    srv, c, cs = live
    from research_brain import agents, privacy
    agent = _use(srv, monkeypatch, FakeAgent(lambda p: "Answer %d." % p.count("=== STUDENT ==="), id="fakegeneric"))
    try:
        _library(srv, c)
        q1 = "What sets the line ratios in iodine thrusters?"
        meta, d1 = _ask(c, q1)
        assert meta["library"] is True and d1["answer"] == "Answer 1."
        p1 = agent.prompts[-1]
        assert "RELEVANT PASSAGES" in p1 and p1.endswith("=== YOU ===\n")
        hist = [{"role": "user", "content": q1}, {"role": "assistant", "content": d1["answer"]}]
        meta, d2 = _ask(c, "Explain that more simply", hist)
        p2 = agent.prompts[-1]
        assert meta["library"] is False and d2["answer"] == "Answer 2."
        assert p2.startswith(p1)  # the same beginning: a local server reuses its cache for it
        assert p2[len(p1):] == "Answer 1.\n\n=== STUDENT ===\nQUESTION: Explain that more simply\n\n=== YOU ===\n"
        assert p2.count("RELEVANT PASSAGES") == 1 and "EARLIER CONVERSATION" not in p2
        hist += [{"role": "user", "content": "Explain that more simply"}, {"role": "assistant", "content": "Answer 2."}]
        _ask(c, "Which molecular bands dominate the spectra of cool M dwarf stars?", hist)
        p3 = agent.prompts[-1]
        assert p3.startswith(p2) and "MORE FROM THE STUDENT'S LIBRARY" in p3[len(p2):]
        assert "titanium oxide" in p3[len(p2):].lower() and "Electron impact excitation" not in p3[len(p2):]
        assert not cs.FakeSession.log  # Claude's session wasn't involved
        chat_sends = [e for e in privacy.read_log(500) if e.get("purpose") == "chat" and e.get("agent") == "fakegeneric"]
        replies = [e for e in privacy.read_replies(500) if e.get("agent") == "fakegeneric"]
        assert len(agent.prompts) == 3 and len(chat_sends) == 3 and len(replies) == 3
        assert chat_sends[0]["chars"] == len(p3)  # newest first: what was sent, whole
    finally:
        agents.unregister(agent.id)


def test_a_conversation_past_the_agents_context_asks_then_starts_fresh(live, monkeypatch):
    """Once the conversation would outgrow the agent's context (local models: RB_LOCAL_CONTEXT_CHARS), the next
    question isn't sent silently: the server asks first (409 compact_required, app/compaction.py). Sent anyway,
    it starts a new conversation, the usual way: the summary and recent messages plus fresh library context."""
    srv, c, cs = live
    from research_brain import agents
    agent = _use(srv, monkeypatch, FakeAgent("A long answer. " * 40, id="fakelocal", kind="local-server"))
    try:
        _library(srv, c)
        monkeypatch.setattr(srv, "LOCAL_CONTEXT_CHARS", 10)
        q1 = "What sets the line ratios in iodine thrusters?"
        _, d1 = _ask(c, q1)
        p1 = agent.prompts[-1]
        hist = [{"role": "user", "content": q1}, {"role": "assistant", "content": d1["answer"]}]
        r = c.post("/api/chat/stream", json={"question": "Explain that more simply", "history": hist, "thread": "library"})
        assert r.status_code == 409 and r.json()["code"] == "compact_required" and r.json()["over_hard"]
        assert agent.prompts[-1] == p1  # nothing was sent
        meta, _ = _ask(c, "Explain that more simply", hist, long_ok=True)
        p2 = agent.prompts[-1]
        assert meta["turn"] == 1 and not p2.startswith(p1)
        assert "EARLIER CONVERSATION" in p2 and "RELEVANT PASSAGES" in p2
    finally:
        agents.unregister(agent.id)


def test_the_claude_session_gets_a_real_model_not_the_session_key(monkeypatch, tmp_path):
    """The server keys a session by "model@url"; only the model goes to the CLI. Passing the whole key gave the
    CLI `--model "@"` with the default settings, the CLI refused it, and every turn fell back to resending
    everything (found clicking through with real Claude)."""
    from research_brain import chat_session as cs, claude_cli
    seen = []

    class P:
        def __init__(self, cmd, *a, **kw):
            seen.append(list(cmd))
            self.stdin = self.stdout = self.stderr = None

        def poll(self):
            return None

    monkeypatch.setattr(claude_cli, "find_claude", lambda: "/bin/claude")
    monkeypatch.setattr(cs.subprocess, "Popen", P)
    monkeypatch.setattr(cs.LiveSession, "_pump", lambda self: None, raising=False)
    monkeypatch.setattr(cs.threading, "Thread", lambda *a, **kw: type("T", (), {"start": lambda self: None})())
    for key, want in (("@", None), ("@http://127.0.0.1:1234", None), ("sonnet@", "sonnet"), ("haiku@http://x", "haiku")):
        seen.clear()
        try:
            cs.LiveSession("t", "claude", key, "sys")
        except Exception:
            pass
        assert seen, key
        cmd = seen[0]
        if want is None:
            assert "--model" not in cmd, (key, cmd)
        else:
            assert cmd[cmd.index("--model") + 1] == want, (key, cmd)
        assert "@" not in " ".join(c for c in cmd if not c.startswith("mcp__"))
    assert cs.model_of("@") == "" and cs.model_of("opus@http://a@b") == "opus"
