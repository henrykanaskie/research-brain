"""Stopping an answer (app/cancel.py): the chat's Stop button ends the AI's work on the server, not only the page's
reading of it. A stateless agent process is killed (and reaped: no zombie), one started after the stop (a later
round) is killed as it starts, and a live Claude session (app/chat_session.py) is sent an interrupt that ends the
turn and keeps the conversation for the next question.

The agent here is tests/fake_claude_cli.py, a real process that writes slowly, notes its pid and whether it was
interrupted. No AI, no network, no real library.
"""
from __future__ import annotations

import base64
import json
import os
import sys
import threading
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
from rb_app import load_server  # noqa: E402

FAKE = Path(__file__).parent / "fake_claude_cli.py"
pytestmark = pytest.mark.skipif(os.name != "posix", reason="the fake CLI is started through its #! line")


def _events(path: Path) -> list[dict]:
    try:
        return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()]
    except OSError:
        return []


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    try:  # a zombie still answers kill(0): it is dead for us only once reaped, so ask ps
        import subprocess
        st = subprocess.run(["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True).stdout.strip()
        return bool(st) and not st.startswith("Z")
    except OSError:
        return True


def _wait(cond, timeout=10.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if cond():
            return True
        time.sleep(0.05)
    return False


@pytest.fixture()
def cli(tmp_path, monkeypatch):
    srv = load_server(monkeypatch, tmp_path, fake_claude=False, RB_CLAUDE_BIN=str(FAKE), FAKECLI_LOG=str(tmp_path / "cli.log"),
                      FAKECLI_DELAY="0.05", RB_DATA_DIR=tmp_path / "data", RB_MEMORY_WATCH="0", RB_WATCH="0",
                      RB_AUTO_EXPORT="0", RB_AGENT="claude", RB_LIVE_CHAT=None)
    from research_brain import cancel, chat_session
    chat_session.close_all()
    yield srv, cancel, chat_session, tmp_path / "cli.log"
    chat_session.close_all()


def test_stopping_a_live_session_interrupts_the_turn_and_keeps_the_session(cli):
    srv, cancel, chat_session, logf = cli
    s = chat_session.LiveSession("library", "claude", "", "system")
    pid = s.proc.pid
    got: list[str] = []
    st = cancel.begin("live-1")

    def consume():
        with cancel.bound(st):
            for piece in s.turn("FAKE-SLOW tell me everything", heartbeat=0.2):
                got.append(piece)
    th = threading.Thread(target=consume)
    th.start()
    assert _wait(lambda: len("".join(got)) > 30), "the answer never started"
    t0 = time.monotonic()
    assert cancel.cancel("live-1") is True
    th.join(5)
    assert not th.is_alive(), "the turn didn't end after the stop"
    assert time.monotonic() - t0 < 1.5
    shown = len("".join(got))
    time.sleep(0.3)
    assert len("".join(got)) == shown  # nothing more after the stop
    assert any(e["event"] == "interrupt" and e["pid"] == pid for e in _events(logf)), _events(logf)
    # the conversation is kept: the same process answers the next question, in full
    assert not s.dead and s.proc.poll() is None
    want = "Second answer, complete."
    b64 = base64.urlsafe_b64encode(want.encode()).decode().rstrip("=")
    with cancel.bound(cancel.begin("live-2")):
        text = "".join(s.turn(f"next FAKE-ANSWER:{b64}", heartbeat=0.2))
    assert text == want
    assert [e["pid"] for e in _events(logf) if e["event"] == "turn"] == [pid, pid]
    s.close()
    assert _wait(lambda: not _alive(pid), 5)


def test_a_turn_closed_by_the_stop_before_its_hook_ran_is_interrupted_not_killed(cli):
    """cancel.stop marks the answer stopped, then runs its hooks (the session's interrupt). The answer's thread
    (server._sse) can see the mark in between and close the turn: the turn interrupts the session itself then, and
    the session is kept, as when the hook runs first (Linux build of 0063388: the live session was killed)."""
    srv, cancel, chat_session, logf = cli
    s = chat_session.LiveSession("library", "claude", "", "system")
    pid = s.proc.pid
    st = cancel.begin("early-close")
    got: list[str] = []
    with cancel.bound(st):
        gen = s.turn("FAKE-SLOW tell me everything", heartbeat=0.2)
        for piece in gen:
            got.append(piece)
            if len("".join(got)) > 30:
                break
    with cancel._lock:
        st.event.set()  # what cancel.stop does first; its hooks have not run yet
    with cancel.bound(st):
        gen.close()  # what server._sse does on seeing the answer stopped
    assert _wait(lambda: any(e["event"] == "interrupt" and e["pid"] == pid for e in _events(logf))), _events(logf)
    assert not s.dead and s.proc.poll() is None
    cancel.stop(st)  # the hook runs late, now: nothing more is sent to the session (it was interrupted once)
    want = "Second answer, complete."
    b64 = base64.urlsafe_b64encode(want.encode()).decode().rstrip("=")
    with cancel.bound(cancel.begin("early-close-2")):
        text = "".join(s.turn(f"next FAKE-ANSWER:{b64}", heartbeat=0.2))
    assert text == want
    assert [e["pid"] for e in _events(logf) if e["event"] == "turn"] == [pid, pid]
    assert sum(e["event"] == "interrupt-asked" for e in _events(logf)) == 1
    s.close()


def test_a_stop_that_comes_late_does_not_interrupt_the_next_answer(cli):
    """cancel.stop runs its hooks after it has marked the answer stopped, in a thread of its own. The turn can be
    over by then (it interrupts itself, the test above) and the next question on its way: the late hook is the
    stopped turn's, and the answer being written now is left alone (it used to be interrupted: an answer after a
    Stop that ended by itself after a few words)."""
    srv, cancel, chat_session, logf = cli
    s = chat_session.LiveSession("library", "claude", "", "system")
    pid = s.proc.pid
    st = cancel.begin("late-1")
    got: list[str] = []
    with cancel.bound(st):
        gen = s.turn("FAKE-SLOW tell me everything", heartbeat=0.2)
        for piece in gen:
            got.append(piece)
            if len("".join(got)) > 30:
                break
    with cancel._lock:
        st.event.set()  # cancel.stop: marked stopped,
        late = list(st.hooks)  # its hooks taken, not yet run
    assert late
    with cancel.bound(st):
        gen.close()
    assert _wait(lambda: any(e["event"] == "interrupt" and e["pid"] == pid for e in _events(logf))), _events(logf)
    # the next question, a long answer: the late hooks run while it is being written
    second: list[str] = []
    with cancel.bound(cancel.begin("late-2")):
        for piece in s.turn("again FAKE-SLOW the whole of it", heartbeat=0.2):
            second.append(piece)
            if late and len("".join(second)) > 30:
                for fn in late:
                    fn()
                late = []
    text = "".join(second)
    assert text.startswith("word0 word1") and text.rstrip().endswith("word399"), text[-80:]
    assert sum(e["event"] == "interrupt-asked" for e in _events(logf)) == 1
    assert [e["pid"] for e in _events(logf) if e["event"] == "turn"] == [pid, pid]
    assert not s.dead and s.proc.poll() is None
    s.close()


def test_a_stopped_answer_whose_reader_has_gone_is_closed_by_the_stop(cli, monkeypatch):
    """The page aborts its request when you press Stop. If a piece of the answer was on its way to it just then, the
    stream is left where it was, and nobody advances it again. The stop closes it: the turn ends, and the session
    answers the next question. (It was closed only when Python came to free the stream; if that took longer than
    INTERRUPT_GRACE the session was closed as one that didn't stop, and the next question went to a new process
    with the whole conversation sent again: the Linux run of everything on a23f666, turns by [65441, 65473].)"""
    import asyncio
    srv, cancel, chat_session, logf = cli
    monkeypatch.setattr(chat_session, "INTERRUPT_GRACE", 1.0)
    s = chat_session.LiveSession("library", "claude", "", "system")
    pid = s.proc.pid

    class Reader:  # the page's request, as server._sse sees it
        headers = {"x-rb-stream": "gone-1"}

        async def is_disconnected(self):
            return False

    def answer():
        turn = s.turn("FAKE-SLOW tell me everything", heartbeat=0.2)
        try:
            for piece in turn:
                if piece:
                    yield "data: " + json.dumps({"text": piece}) + "\n\n"
        finally:
            turn.close()  # as the app's own answer does: Python 3.12.3 closes it only when it is freed
    body = srv._sse(answer(), Reader()).body_iterator
    loop = asyncio.new_event_loop()
    try:
        assert "word0" in loop.run_until_complete(body.__anext__())  # one piece is read, and then no more:
        over = s._turn_over
        assert cancel.cancel("gone-1") is True                        # stopped, with the stream left as it is
        assert _wait(lambda: over.is_set(), 0.9), "the stopped turn was not ended by the stop"
        time.sleep(1.2)  # past INTERRUPT_GRACE: a turn still open would have had its session closed
        assert not s.dead and s.proc.poll() is None
        assert not cancel.running()
        want = "Second answer, complete."
        b64 = base64.urlsafe_b64encode(want.encode()).decode().rstrip("=")
        with cancel.bound(cancel.begin("gone-2")):
            assert "".join(s.turn(f"next FAKE-ANSWER:{b64}", heartbeat=0.2)) == want
        assert [e["pid"] for e in _events(logf) if e["event"] == "turn"] == [pid, pid]
        # the reader, had it stayed, is told the answer was stopped, and nothing more
        assert "event: stopped" in loop.run_until_complete(body.__anext__())
        with pytest.raises(StopAsyncIteration):
            loop.run_until_complete(body.__anext__())
    finally:
        loop.close()
        s.close()


def test_a_session_that_ignores_the_interrupt_is_closed(cli, monkeypatch):
    srv, cancel, chat_session, logf = cli
    monkeypatch.setattr(chat_session, "INTERRUPT_GRACE", 0.5)
    monkeypatch.setenv("FAKECLI_DEAF", "1")  # this one goes on writing whatever it is sent
    s = chat_session.LiveSession("library", "claude", "", "system")
    got: list[str] = []
    st = cancel.begin("deaf-1")

    def consume():
        with cancel.bound(st):
            try:
                for piece in s.turn("FAKE-SLOW go on", heartbeat=0.2):
                    got.append(piece)
            except Exception:
                pass
    th = threading.Thread(target=consume)
    th.start()
    assert _wait(lambda: got)
    cancel.cancel("deaf-1")
    th.join(5)
    assert not th.is_alive()
    assert _wait(lambda: s.proc.poll() is not None, 5)  # killed after the grace period: no runaway turn


def test_stopping_a_stateless_answer_kills_its_process_and_any_later_one(cli):
    srv, cancel, chat_session, logf = cli
    from research_brain import claude_cli
    got: list[str] = []
    st = cancel.begin("plain-1")
    errors: list = []

    def consume():
        with cancel.bound(st):
            try:
                for piece in claude_cli.ask_stream("answer", "FAKE-SLOW context", "sys", heartbeat=0.2):
                    got.append(piece)
            except claude_cli.ClaudeError as e:
                errors.append(e)
    th = threading.Thread(target=consume)
    th.start()
    assert _wait(lambda: len("".join(got)) > 20)
    pid = next(e["pid"] for e in _events(logf) if e["event"] == "start")
    t0 = time.monotonic()
    cancel.cancel("plain-1")
    th.join(5)
    assert not th.is_alive() and time.monotonic() - t0 < 1.5
    assert _wait(lambda: not _alive(pid), 3), "the agent process is still running (or a zombie)"
    # a later round of the same answer (a loop going on after the stop) is killed as it starts
    with cancel.bound(st):
        with pytest.raises(claude_cli.ClaudeError):
            "".join(claude_cli.ask_stream("again", "FAKE-SLOW more", "sys", heartbeat=0.2))
    later = [e["pid"] for e in _events(logf) if e["event"] == "start" and e["pid"] != pid]
    assert all(_wait(lambda p=p: not _alive(p), 3) for p in later)
    assert not [e for e in _events(logf) if e["event"] == "done"]  # nothing was answered in full


def test_a_cancel_before_the_stream_starts_stops_it_at_once(cli):
    srv, cancel, chat_session, logf = cli
    assert cancel.cancel("early-1") is False  # not running yet: remembered
    st = cancel.begin("early-1")
    assert st.cancelled
    cancel.end(st)
    assert cancel.begin("early-1").cancelled is False  # only once


def test_the_chat_stream_stops_through_the_cancel_endpoint(cli):
    """The whole server path: /api/chat/stream with an X-RB-Stream id, stopped by POST /api/stream/cancel."""
    srv, cancel, chat_session, logf = cli
    from fastapi.testclient import TestClient
    with TestClient(srv.app) as c:
        c.post("/api/notes", json={"type": "note", "title": "Hall thrusters", "body": "Breathing mode."})
        out: dict = {}

        def ask():
            r = c.post("/api/chat/stream", headers={"X-RB-Stream": "srv-1"},
                       json={"question": "FAKE-SLOW explain", "history": [], "thread": "library"})
            out["text"] = r.text
        th = threading.Thread(target=ask)
        th.start()
        assert _wait(lambda: any(e["event"] == "turn" for e in _events(logf)), 15)
        time.sleep(0.4)
        assert c.post("/api/stream/cancel", json={"id": "srv-1"}).json() == {"stopped": True}
        th.join(10)
        assert not th.is_alive()
    assert "event: stopped" in out["text"] and "event: done" not in out["text"], out["text"][-300:]
    assert any(e["event"] == "interrupt" for e in _events(logf))  # the live session was interrupted, not killed
    # AI usage: what was sent, and what came back before the stop (no more)
    shown = sum(len(json.loads(x[6:])["text"]) for x in out["text"].splitlines() if x.startswith("data: {\"text\""))
    state = Path(srv.store.root) / "state"
    sends = [json.loads(x) for x in (state / "ai_log.jsonl").read_text().splitlines()]
    replies = [json.loads(x) for x in (state / "ai_replies.jsonl").read_text().splitlines()]
    assert sends and sends[-1].get("purpose") == "chat"
    assert replies and 0 < replies[-1]["chars"] <= shown + 20, (replies[-1], shown)


def test_a_general_answer_stops_its_process_through_the_endpoint(cli):
    srv, cancel, chat_session, logf = cli
    from fastapi.testclient import TestClient
    with TestClient(srv.app) as c:
        out: dict = {}

        def ask():
            out["text"] = c.post("/api/general/stream", headers={"X-RB-Stream": "gen-1"},
                                 json={"question": "FAKE-SLOW explain", "history": []}).text
        th = threading.Thread(target=ask)
        th.start()
        assert _wait(lambda: any(e["event"] == "turn" for e in _events(logf)), 15)
        time.sleep(0.4)
        pid = next(e["pid"] for e in _events(logf) if e["event"] == "start")
        t0 = time.monotonic()
        assert c.post("/api/stream/cancel", json={"id": "gen-1"}).json() == {"stopped": True}
        th.join(10)
        assert not th.is_alive() and time.monotonic() - t0 < 2
    assert "event: stopped" in out["text"] and "event: done" not in out["text"]
    assert _wait(lambda: not _alive(pid), 3)
    assert not [e for e in _events(logf) if e["event"] == "done"]


def test_any_named_request_that_waits_on_the_ai_can_be_stopped(cli):
    """The owner, 2026-12-15: "for everything that takes time, there should be a stop/exit". Not only a streamed
    answer: every request the page names (X-RB-Stream) is stopped by the same POST /api/stream/cancel, and the AI
    process working for it is killed. Here a block repair, which says it was stopped (and is not remembered as a
    repair that failed), and the plain chat request, whose handler has no code about stopping at all."""
    srv, cancel, chat_session, logf = cli
    from fastapi.testclient import TestClient
    with TestClient(srv.app) as c:
        c.post("/api/notes", json={"type": "note", "title": "Hall thrusters", "body": "Breathing mode."})
        for sid, path, body in (
                ("rep-1", "/api/blocks/repair", {"lang": "chart", "src": '{"kind": "bar", "title": "FAKE-SLOW"}', "error": "no data"}),
                ("plain-1", "/api/chat", {"question": "FAKE-SLOW explain", "history": []})):
            before = len([e for e in _events(logf) if e["event"] == "start"])
            out: dict = {}

            def ask():
                r = c.post(path, headers={"X-RB-Stream": sid}, json=body)
                out["status"], out["text"] = r.status_code, r.text
            th = threading.Thread(target=ask)
            th.start()
            assert _wait(lambda: len([e for e in _events(logf) if e["event"] == "start"]) > before, 15), path
            time.sleep(0.4)
            pid = [e["pid"] for e in _events(logf) if e["event"] == "start"][-1]
            assert sid in cancel.running()
            t0 = time.monotonic()
            assert c.post("/api/stream/cancel", json={"id": sid}).json() == {"stopped": True}
            th.join(10)
            assert not th.is_alive() and time.monotonic() - t0 < 3, path
            assert _wait(lambda: not _alive(pid), 3), path
            assert sid not in cancel.running()
            if path.endswith("repair"):
                assert out["status"] == 200 and json.loads(out["text"]) == {"src": "", "stopped": True}
            else:
                assert out["status"] != 200       # no answer came back, and none is made up
        # a request nobody named is left alone, and the stopped repair may be asked for again
        assert cancel.running() == []
        r = c.post("/api/blocks/repair", json={"lang": "chart", "src": '{"kind": "bar", "title": "x"}', "error": "no data"})
        assert r.status_code == 200 and "error" not in r.json()
