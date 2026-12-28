"""Stopping an answer: the chat's Stop button (and Esc) end the AI's work, not just the page's reading of it.

The page names each answer it streams (the X-RB-Stream header). POST /api/stream/cancel {id}, or the page dropping
the connection, stops that answer (server._sse):
  * every agent process started for it (claude -p, codex, agy, ...) is killed with its children, and one that
    starts after the stop (a later round of a loop) is killed as it starts, so nothing goes on costing tokens;
  * hooks registered for it run: a live chat session (app/chat_session.py) is sent an interrupt instead, which
    ends the turn and keeps the conversation for the next question; the heartbeat thread stops waiting;
  * the stream yields nothing more and its generators are closed (their finally blocks count what came back).
    They are closed by the stop itself (Stream.closers), not only by whoever was reading the stream: a reader that
    went away leaves the stream where it was, and it used to be closed only when Python came to free it. Until
    then a live session's turn was not over: the session stayed busy, and 3 s later it was closed as one that
    had not stopped, so the next question started a new session with everything sent again.

Which answer a process belongs to: the thread working on the stream is bound to it (bound()) while it advances
the answer's generator, and threads started for it (agents.with_heartbeat) bind themselves too, so track() and
on_cancel() called anywhere below know the answer without it being passed down.
Any other request the page names the same way can be stopped too (the owner, 2026-12-15: "for everything that takes
time, there should be a stop/exit"): the server binds every named request that is not a stream to a Stream of its
own for as long as its handler runs (server._stoppable_request, through request_stream below), so an AI process
started anywhere under it is killed by the same POST /api/stream/cancel. That binding travels with the request's
context into the worker thread that runs the handler; a thread bound by hand (bound()) comes first.
Work the app does in a thread of its own (suggesting ideas, Find papers, an import) is stoppable the same way and
is listed while it runs (job() and jobs() below): the page shows each one with its time and a Stop, wherever the
user is (static/slow.js), so no job has to build a Stop of its own.
A cancel that arrives before its stream has started (Stop pressed while the library is still being searched) is
remembered for a minute, and the stream starts stopped.
"""
from __future__ import annotations

import os
import signal
import threading
import time
from contextlib import contextmanager
from contextvars import ContextVar

from . import applog

_lock = threading.Lock()
_streams: dict[str, "Stream"] = {}
_early: dict[str, float] = {}  # id -> when: cancelled before the stream began
_local = threading.local()
_request: ContextVar["Stream | None"] = ContextVar("rb_request_stream", default=None)
EARLY_SECONDS = 60.0


class Stream:
    def __init__(self, sid: str):
        self.id = sid
        self.event = threading.Event()
        self.procs: list = []
        self.hooks: list = []
        self.closers: list = []  # run after the hooks and the kills, in a thread of their own (server._sse)

    @property
    def cancelled(self) -> bool:
        return self.event.is_set()


def begin(sid: str = "") -> Stream:
    """A stream for answer `sid` ("" for one nobody can name: it can still be stopped by its connection)."""
    st = Stream(sid or "")
    early = False
    with _lock:
        if sid:
            early = _early.pop(sid, None) is not None
            _streams[sid] = st
    if early:
        st.event.set()
    return st


def end(st: Stream) -> None:
    with _lock:
        if st.id and _streams.get(st.id) is st:
            del _streams[st.id]
        st.procs.clear()
        st.hooks.clear()
        st.closers.clear()


def current() -> Stream | None:
    return getattr(_local, "stream", None) or _request.get()


@contextmanager
def request_stream(sid: str):
    """The request named `sid` is one stoppable piece of work, for as long as the block lasts. Entered in the
    request's own context (an async dependency), so the handler sees it in whichever thread runs it."""
    st = begin(sid)
    token = _request.set(st)
    try:
        yield st
    finally:
        try:
            _request.reset(token)
        except ValueError:  # left in another context than it was entered in: that context is gone with the request
            pass
        end(st)


# the background jobs running now: id -> {"id", "name", "t0"}. `announce` (set by the server) is called when the
# list changes, so the page hears of a job at once.
_jobs: dict[str, dict] = {}
announce = None


def _told() -> None:
    fn = announce
    if fn is not None:
        _run(fn)


@contextmanager
def job(sid: str, name: str):
    """The work of this thread, for as long as the block lasts, is the background job `sid`: it can be stopped by
    POST /api/stream/cancel {id: sid} (an AI process it started is killed, cancelled() turns true for its loop),
    and it is listed in jobs() under `name`, a few plain words that say what it is doing ("Suggesting ideas")."""
    with request_stream(sid) as st:
        with _lock:
            _jobs[sid] = {"id": sid, "name": name, "t0": time.monotonic()}
        _told()
        try:
            yield st
        finally:
            with _lock:
                _jobs.pop(sid, None)
            _told()


def jobs() -> list[dict]:
    """The background jobs running now, oldest first: [{"id", "name", "seconds": how long it has run}]."""
    now = time.monotonic()
    with _lock:
        return [{"id": j["id"], "name": j["name"], "seconds": int(now - j["t0"])} for j in _jobs.values()]


@contextmanager
def bound(st: Stream | None):
    """Work done in this thread inside the block belongs to stream `st`."""
    prev = current()
    _local.stream = st
    try:
        yield st
    finally:
        _local.stream = prev


def cancelled() -> bool:
    st = current()
    return bool(st is not None and st.cancelled)


def kill(proc) -> None:
    """Kill an agent process and everything it started (it leads its own process group), and reap it."""
    try:
        if proc.poll() is not None:
            return
    except Exception:
        return
    if os.name == "posix":
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except (OSError, ProcessLookupError):
            pass
    try:
        from . import procs
        procs.kill_tree(proc)
    except Exception:
        pass
    try:
        proc.wait(timeout=3)
    except Exception:
        pass


def track(proc) -> None:
    """A process started for the current answer: killed when the answer is stopped (at once if it already was)."""
    st = current()
    if st is None:
        return
    with _lock:
        st.procs.append(proc)
        stopped = st.cancelled
    if stopped:
        kill(proc)


def on_cancel(fn):
    """Run fn() when the current answer is stopped (at once if it already was). Returns a function that removes it."""
    st = current()
    if st is None:
        return lambda: None
    with _lock:
        if not st.cancelled:
            st.hooks.append(fn)

            def remove():
                with _lock:
                    try:
                        st.hooks.remove(fn)
                    except ValueError:
                        pass
            return remove
    _run(fn)
    return lambda: None


def _run(fn) -> None:
    try:
        fn()
    except Exception as e:  # a hook never stops the others
        print(f"[research_brain] stopping an answer: {applog.why(e)}")


def stop(st: Stream) -> None:
    """Stop the answer: hooks first (a live session's interrupt), then its processes."""
    with _lock:
        if st.cancelled:
            return
        st.event.set()
        hooks, procs, closers = list(st.hooks), list(st.procs), list(st.closers)
    for fn in hooks:
        _run(fn)
    for p in procs:
        kill(p)
    if closers:  # they wait for the answer's thread to finish its step: not in the caller's time
        threading.Thread(target=lambda: [_run(fn) for fn in closers], daemon=True, name="rb-stop-answer-close").start()


def cancel(sid: str) -> bool:
    """Stop answer `sid`. False when it isn't running (yet): then it starts stopped, if it comes within a minute."""
    sid = str(sid or "")[:100]
    if not sid:
        return False
    with _lock:
        st = _streams.get(sid)
        if st is None:
            now = time.monotonic()
            for k in [k for k, t in _early.items() if now - t > EARLY_SECONDS]:
                del _early[k]
            if len(_early) < 1000:
                _early[sid] = now
            return False
    stop(st)
    return True


def running() -> list[str]:
    with _lock:
        return [k for k, s in _streams.items() if not s.cancelled]
