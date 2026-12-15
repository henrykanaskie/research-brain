"""Work the app does in the background is listed while it runs and can be stopped (app/cancel.py job()). The owner,
2026-12-15: "for everything that takes time, there should be a stop/exit and also a progress indicator of some kind".
The page shows each listed job with its time and a Stop (static/slow.js, tests/e2e/test_slow_requests_e2e.py).

Run:  python -m pytest -q tests/test_stop_jobs.py
"""
from __future__ import annotations

import socket
import threading
import time

import pytest

from rb_app import load_server


def _wait(cond, secs=5.0):
    t0 = time.monotonic()
    while time.monotonic() - t0 < secs:
        if cond():
            return True
        time.sleep(0.02)
    return False


def test_a_background_job_is_listed_while_it_runs_and_stops_by_its_id(tmp_path, monkeypatch):
    srv = load_server(monkeypatch, tmp_path)
    from fastapi.testclient import TestClient
    from research_brain import cancel
    told: list = []
    srv.event_bus.listen(lambda e: told.append(e) if e.get("type") == "jobs" else None)
    go, seen = threading.Event(), {}

    def work():
        with cancel.job("job-1", "Suggesting ideas"):
            go.wait(5)
            seen["cancelled"] = cancel.cancelled()

    with TestClient(srv.app) as c:
        assert c.get("/api/jobs").json() == {"jobs": []}
        th = threading.Thread(target=work)
        th.start()
        assert _wait(lambda: c.get("/api/jobs").json()["jobs"])
        (j,) = c.get("/api/jobs").json()["jobs"]
        assert (j["id"], j["name"]) == ("job-1", "Suggesting ideas") and 0 <= j["seconds"] < 5
        assert told and told[-1]["jobs"][0]["id"] == "job-1"                 # the page hears of it at once
        assert c.post("/api/stream/cancel", json={"id": "job-1"}).json() == {"stopped": True}
        go.set()
        th.join(5)
        assert seen == {"cancelled": True}
        assert c.get("/api/jobs").json() == {"jobs": []} and told[-1]["jobs"] == []   # ...and of its end


def test_a_download_that_hangs_ends_when_its_job_is_stopped(monkeypatch):
    """A site that answers and then sends nothing kept a download waiting for its read timeout (60 s). A Stop shuts
    the connection: the wait ends at once, with "Stopped.", and no later source is tried."""
    from research_brain import cancel, urlfetch
    lis = socket.socket()
    lis.bind(("127.0.0.1", 0))
    lis.listen(2)
    conns: list = []

    def serve():
        while True:
            try:
                s, _ = lis.accept()
            except OSError:
                return
            conns.append(s)
            s.recv(4096)
            s.sendall(b"HTTP/1.1 200 OK\r\nContent-Type: application/pdf\r\nContent-Length: 500000\r\n\r\n%PDF-1.7\n")
    threading.Thread(target=serve, daemon=True).start()
    port = lis.getsockname()[1]
    monkeypatch.setattr(urlfetch, "check_url", lambda url: ["127.0.0.1"])
    monkeypatch.setattr(urlfetch, "_public", lambda addr: True)   # (the stand-in site is on this machine)
    out: dict = {}

    def work():
        with cancel.job("dl-1", "Looking for a free PDF"):
            try:
                urlfetch.download_pdf(f"http://papers.example:{port}/a.pdf")
                out["got"] = "a file"
            except urlfetch.FetchError as e:
                out["got"] = (str(e), e.status)
    try:
        th = threading.Thread(target=work)
        th.start()
        assert _wait(lambda: conns, 5)
        time.sleep(0.4)                     # it is waiting on the rest of the file now
        assert th.is_alive(), out
        t0 = time.monotonic()
        assert cancel.cancel("dl-1") is True
        th.join(5)
        assert not th.is_alive() and time.monotonic() - t0 < 2
        assert out == {"got": ("Stopped.", 499)}
        assert len(conns) == 1              # nothing was tried again
    finally:
        lis.close()
        for s in conns:
            s.close()


def test_stopping_the_ideas_job_keeps_what_was_read_and_asks_nothing_more(tmp_path):
    from research_brain import cancel, cards
    from test_cards import PAPER_A, cards_json
    quote = "The electron temperature was 20 eV at the channel exit for the 300 V operating condition."
    reply = cards_json({"kind": "claim", "text": "Te is 20 eV at the exit.", "quote": quote})
    asked: list = []

    def ask(i, c):
        asked.append(i)
        cancel.cancel("ideas-1")            # Stop is pressed while the AI reads this part
        raise RuntimeError("the AI's process was killed")
    with cancel.job("ideas-1", "Suggesting ideas"):
        res = cards.extract(cards.CardStore(tmp_path), {"id": "p1", "abstract": ""}, PAPER_A, None, ask=ask)
    assert res.get("stopped") is True and len(asked) == 1 and res["added"] == [] and res["errors"] == []
    # not stopped: the same reply is taken as before, and an error of the AI is still an error
    res = cards.extract(cards.CardStore(tmp_path), {"id": "p1", "abstract": ""}, PAPER_A, None, ask=lambda i, c: reply)
    assert "stopped" not in res and len(res["added"]) == 1

    def broken(i, c):
        raise RuntimeError("no answer")
    with pytest.raises(RuntimeError, match="no answer"):
        cards.extract(cards.CardStore(tmp_path / "b"), {"id": "p2", "abstract": ""}, PAPER_A, None, ask=broken)
