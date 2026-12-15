"""Open viewer tabs (app/viewers.py): a citation reuses the tab already showing the paper."""
from research_brain import viewers
from test_api import client  # noqa: F401  (fixture)


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


def test_open_papers_and_the_tab_you_used_last():
    c = Clock()
    r = viewers.Registry(clock=c, stale_after=25)
    r.hello("tabaaaaaa1", "khakoo-1996")
    c.t += 1
    r.hello("tabbbbbbb2", "khakoo-1996", focused=True)
    c.t += 1
    r.hello("tabccccccc3", "chiu-2006")
    assert r.papers() == {"khakoo-1996": 2, "chiu-2006": 1}
    assert r.tab_for("khakoo-1996") == "tabbbbbbb2"  # focused most recently
    c.t += 1
    r.hello("tabaaaaaa1", "khakoo-1996", focused=True)
    assert r.tab_for("khakoo-1996") == "tabaaaaaa1"
    assert r.tab_for("nope") is None


def test_closed_and_silent_tabs_are_forgotten():
    c = Clock()
    r = viewers.Registry(clock=c, stale_after=25)
    r.hello("tabaaaaaa1", "a")
    r.hello("tabbbbbbb2", "b")
    r.bye("tabaaaaaa1")
    assert r.papers() == {"b": 1}
    c.t += 30  # no hello for 30 s: a crashed tab or a sleeping laptop
    assert r.papers() == {} and r.tab_for("b") is None


def test_a_tab_that_moves_to_another_paper_counts_once():
    r = viewers.Registry(clock=Clock())
    r.hello("tabaaaaaa1", "a")
    r.hello("tabaaaaaa1", "b")
    assert r.papers() == {"b": 1}


def test_the_endpoints(monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    events = []
    monkeypatch.setattr(viewers, "registry", viewers.Registry())
    app = FastAPI()
    viewers.install(app, publish=events.append)
    c = TestClient(app)
    assert c.post("/api/viewers/goto", json={"paper": "p1", "hash": "page=3"}).json() == {"reused": False}
    c.post("/api/viewers/hello", json={"tab": "tab123456", "paper": "p1", "focused": True})
    c.post("/api/viewers/hello", json={"tab": "bad tab!", "paper": "p1"})  # ignored
    c.post("/api/viewers/hello", json={"tab": "tab999999", "paper": "../etc"})  # ignored
    assert c.get("/api/viewers").json() == {"papers": {"p1": 1}}
    # the tab confirms (here before the goto, as a viewer in the same browser can): reused
    c.post("/api/viewers/went", json={"tab": "tab123456", "n": "abc123"})
    r = c.post("/api/viewers/goto", json={"paper": "p1", "hash": "#page=3&hl=the%20sheath", "n": "abc123"}).json()
    assert r == {"reused": True, "tab": "tab123456"}
    assert events[-1] == {"type": "viewer-goto", "tab": "tab123456", "paper": "p1", "hash": "page=3&hl=the%20sheath", "n": "abc123"}
    c.post("/api/viewers/goto", json={"paper": "p1", "hash": "page=1\"><script>"})  # no nonce: no wait
    assert events[-1]["hash"] == "" and events[-1]["n"] == ""  # nothing odd passes through
    c.post("/api/viewers/select", json={"paper": "p2"})
    assert events[-1] == {"type": "viewer-select", "paper": "p2"}
    # a link to a paper's note clicked in a viewer (the owner, 2026-12-15: it "took me to the web browser when it
    # should have taken me to the app"): with research brain's own window open, that window opens the note and
    # comes forward; without it the viewer is told so, and opens the note where it is
    from research_brain import viewers as V
    monkeypatch.setattr(V, "_app_window", lambda: False)
    assert c.post("/api/viewers/hello", json={"tab": "tab123456", "paper": "p1"}).json() == {"ok": True, "app": False}
    assert c.post("/api/viewers/select", json={"paper": "p2", "show": True}).json() == {"ok": True, "shown": False}
    assert events[-1] == {"type": "viewer-select", "paper": "p2"}
    monkeypatch.setattr(V, "_app_window", lambda: True)
    assert c.post("/api/viewers/hello", json={"tab": "tab123456", "paper": "p1"}).json() == {"ok": True, "app": True}
    assert c.post("/api/viewers/select", json={"paper": "smith-2020"}).json() == {"ok": True, "shown": False}
    assert events[-1] == {"type": "viewer-select", "paper": "smith-2020"}      # a citation with a page: as before
    assert c.post("/api/viewers/select", json={"paper": "smith-2020", "show": True}).json() == {"ok": True, "shown": True}
    assert events[-1] == {"type": "desktop-open", "next": "/#note=smith-2020"}
    n = len(events)
    assert c.post("/api/viewers/select", json={"paper": "../etc", "show": True}).json() == {"ok": True, "shown": False}
    assert len(events) == n
    c.post("/api/viewers/bye", json={"tab": "tab123456"})
    assert c.get("/api/viewers").json() == {"papers": {}}


def test_a_tab_that_never_confirms_is_forgotten(monkeypatch):
    """A browser that quit without saying goodbye: the citation must open a fresh tab, not vanish."""
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    monkeypatch.setattr(viewers, "registry", viewers.Registry())
    monkeypatch.setattr(viewers, "CONFIRM_WITHIN", 0.3)
    app = FastAPI()
    viewers.install(app, publish=lambda e: None)
    c = TestClient(app)
    c.post("/api/viewers/hello", json={"tab": "ghost12345", "paper": "p1"})
    assert c.post("/api/viewers/goto", json={"paper": "p1", "hash": "page=2", "n": "n1"}).json() == {"reused": False}
    assert c.get("/api/viewers").json() == {"papers": {}}


def test_a_confirmation_while_waiting():
    import threading
    r = viewers.Registry()
    ev = r.expect("n2")
    threading.Timer(0.05, lambda: r.went("n2")).start()
    assert ev.wait(2)


def test_a_cited_quote_keeps_its_place():
    """The page encodes the quote with encodeURIComponent, which leaves ! ' ( ) * as they are: such a quote used to
    be dropped, so the viewer was never moved (and never confirmed)."""
    h = "page=4&hl=the%20sheath%20(Fig.%203)%20it's%20*thin*!&near=1"
    assert viewers._clean_hash(h) == h
    assert viewers._clean_hash("#page=2") == "page=2"
    assert viewers._clean_hash('page=7&hl="><img src=x>') == "page=7"  # anything odd: still the page
    assert viewers._clean_hash('page=1"><script>') == ""


def _hit(hits):
    import time
    for _ in range(40):
        if hits:
            return
        time.sleep(0.05)


def test_closing_the_app_window_leaves_the_server_to_open_viewers(client, monkeypatch):  # noqa: F811
    """The app's window closed (app/macwindow.py, app/winwindow.py post {"window_closed": true}): a PDF viewer open
    in your browser still uses the server, so it stays; with none open it stops, and Quit always stops it."""
    import signal
    import time

    from research_brain import server
    hits = []
    monkeypatch.setattr(signal, "raise_signal", lambda s: hits.append(s))
    monkeypatch.setattr(server.viewers_mod, "registry", viewers.Registry())
    try:
        client.post("/api/viewers/hello", json={"tab": "tab123456", "paper": "p1"})
        r = client.post("/api/quit", json={"window_closed": True}).json()
        assert r["stopping"] is False and r["viewers"] == 1
        time.sleep(0.6)
        assert hits == [] and not server.STOPPING[0]
        assert server._viewers_open() == 1  # the idle exit waits for it too (server._idle_watch)
        # the last viewer closed: the window's close stops it now
        client.post("/api/viewers/bye", json={"tab": "tab123456"})
        assert client.post("/api/quit", json={"window_closed": True}).json()["stopping"] is True
        _hit(hits)
        assert hits == [signal.SIGINT]
        # Quit (Cmd+Q, the Dock, the menu) stops it with viewers open
        hits.clear()
        server.STOPPING[0] = False
        client.post("/api/viewers/hello", json={"tab": "tab123456", "paper": "p1"})
        assert client.post("/api/quit", json={}).json()["stopping"] is True
        _hit(hits)
        assert hits == [signal.SIGINT]
    finally:
        server.STOPPING[0] = False
