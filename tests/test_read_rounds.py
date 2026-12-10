"""The AI asking to read a paper ([[read: ...]], app/libctx.py) or see a page ([[show: ...]], app/pdfvision.py) is
answered in a follow-up round of the same answer, never as a message of yours. It used to be sent, saved and
shown as a question you had asked ("Here is what you asked to read: ..."), and sent back to the AI as one.

Here: the markers never reach what is saved or sent as history; conversations saved before are tidied (the
follow-up turn goes, its answer takes the place of the first, with a note of what was read); a round through
the live session is a turn of the same conversation, not a question of it.
"""
from __future__ import annotations

import base64
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
from rb_app import load_server  # noqa: E402


def test_markers_are_stripped_whatever_they_say():
    from research_brain import libctx
    text = ("The apparatus is a crossed beam.\n\n[[read: Khakoo 1996 p. 2]]\n[[show: [[abc-123]] figure 2]]\n"
            "[[read: some paper section 2.3 results, the long bit]]")
    assert libctx.strip_markers(text) == "The apparatus is a crossed beam."
    assert libctx.strip("See [[abc-123]] p. 4.") == "See [[abc-123]] p. 4."  # citations stay


def test_old_follow_up_turns_are_tidied_away():
    from research_brain import chats
    msgs = [{"role": "user", "content": "How did they measure it?"},
            {"role": "assistant", "content": "I need the apparatus.\n\n[[read: Khakoo 1996 p. 2]]"},
            {"role": "user", "content": "Here is what you asked to read: Differential cross sections, p. 2."},
            {"role": "assistant", "content": "They used a crossed-beam spectrometer [[abc]] p. 2."},
            {"role": "user", "content": "Here is what you asked to see from the paper."},
            {"role": "assistant", "content": "Figure 2 shows the analyser."},
            {"role": "user", "content": "And the resolution?"}]
    t = chats.tidy(msgs)
    assert [m["role"] for m in t] == ["user", "assistant", "user"]
    assert t[1]["content"] == "Figure 2 shows the analyser."
    assert t[1]["notes"] == ["Read Differential cross sections, p. 2", "Looked at pages of the paper"]
    h = chats.tidy_history(msgs)
    assert not [m for m in h if m["role"] == "user" and "what you asked" in m["content"].lower()]
    assert h[1]["content"].startswith("[Read Differential cross sections, p. 2; Looked at pages of the paper]\n")
    assert chats.round_note("Here is what you asked to see from the paper.") == "Looked at pages of the paper"
    assert chats.round_note("Here is what you asked to read about in the intro, can you explain more?") is None
    assert chats.round_note("What did you read?") is None


def test_saved_and_listed_conversations_have_no_follow_up_turn(tmp_path, monkeypatch):
    srv = load_server(monkeypatch, tmp_path, RB_DATA_DIR=tmp_path / "data", RB_MEMORY_WATCH="0", RB_WATCH="0",
                      RB_AUTO_EXPORT="0")
    from research_brain import chats
    old = [{"role": "user", "content": "Q1"}, {"role": "assistant", "content": "A1 [[read: X p. 2]]"},
           {"role": "user", "content": "Here is what you asked to read: X, p. 2."}, {"role": "assistant", "content": "A2"}]
    p = Path(srv.store.root) / "state" / "chats"
    p.mkdir(parents=True, exist_ok=True)
    (p / "general.json").write_text(json.dumps({"key": "general", "messages": old, "summary":
                                                "- Q: Here is what you asked to read: Y. → A: B1\n- Q: Q0 → A: A0"}))
    d = chats.load(srv.store, "general")
    assert [(m["role"], m["content"]) for m in d["messages"]] == [("user", "Q1"), ("assistant", "A2")]
    assert d["messages"][1]["notes"] == ["Read X, p. 2"]
    assert "what you asked" not in d["summary"] and "- A: B1" in d["summary"]
    assert [t["count"] for t in chats.list_threads(srv.store)] == [2]
    saved = chats.save(srv.store, "library", old + [{"role": "assistant", "content": "x", "stopped": True}])
    assert [m["role"] for m in saved["messages"]] == ["user", "assistant", "assistant"]
    assert "[[read:" not in json.dumps(saved) and saved["messages"][-1].get("stopped") is True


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


def _b64(s: str) -> str:
    return base64.urlsafe_b64encode(s.encode()).decode().rstrip("=")


def _stream(c, url, body):
    r = c.post(url, json=body)
    assert r.status_code == 200, r.text
    out = {}
    for frame in r.text.split("\n\n"):
        ev, data = "message", []
        for line in frame.split("\n"):
            if line.startswith("event:"):
                ev = line[6:].strip()
            elif line.startswith("data:"):
                data.append(line[5:].strip())
        if data:
            out.setdefault(ev, []).append(json.loads("\n".join(data)))
    assert "error" not in out, out.get("error")
    return out


def test_a_read_round_in_the_live_session_is_not_a_question_of_the_conversation(live):
    srv, c, chat_session = live
    nid = c.post("/api/notes", json={"type": "paper", "title": "Differential cross sections for electron impact excitation",
                                     "authors": ["M A Khakoo"], "year": 1996}).json()["id"]
    srv.store.text_path(nid).write_text("[[page 1]]\nIntro.\n[[page 2]]\nThe crossed-beam spectrometer.", encoding="utf-8")
    q1 = (f"How did they measure it? FAKE-ANSWER:{_b64('Let me read it. [[read: Khakoo 1996 p. 2]]')} "
          f"FAKE-READ-ANSWER:{_b64('With a crossed beam.')}")
    first = _stream(c, "/api/chat/stream", {"question": q1, "history": [], "thread": "library"})
    done = first["done"][0]
    assert "[[read:" not in done["answer"] and done["read"][0]["paper"] == nid
    # the round: the same question, the conversation before it, and what it asked to read
    second = _stream(c, "/api/chat/stream", {"question": q1, "history": [], "thread": "library", "reads": done["read"]})
    assert second["meta"][0]["turn"] == 2  # the same session
    assert second["done"][0]["answer"] == "With a crossed beam." and not second["done"][0].get("read")
    sent = [m for k, m in chat_session.FakeSession.log if k == "library"]
    assert "WHAT YOU ASKED TO READ" in sent[1] and "Here is what you asked" not in sent[1]
    # the next question goes on in the same session: the round didn't become a question of the conversation
    hist = [{"role": "user", "content": q1}, {"role": "assistant", "content": "[Read page 2 of Khakoo]\nWith a crossed beam."}]
    third = _stream(c, "/api/chat/stream", {"question": "FAKE-ANSWER:" + _b64("ok") + " and the resolution?",
                                            "history": hist, "thread": "library"})
    assert third["meta"][0]["turn"] == 3
    # an older page sending the follow-up as a question of yours: tidied, so the session still matches
    legacy = [{"role": "user", "content": q1}, {"role": "assistant", "content": "Let me read it."},
              {"role": "user", "content": "Here is what you asked to read: Differential cross sections, p. 2."},
              {"role": "assistant", "content": "With a crossed beam."},
              {"role": "user", "content": "FAKE-ANSWER:" + _b64("ok") + " and the resolution?"}, {"role": "assistant", "content": "ok"}]
    fourth = _stream(c, "/api/chat/stream", {"question": "FAKE-ANSWER:" + _b64("fine") + " thanks", "history": legacy,
                                             "thread": "library"})
    assert fourth["meta"][0]["turn"] == 4
    assert all("Here is what you asked" not in m for _, m in chat_session.FakeSession.log)
