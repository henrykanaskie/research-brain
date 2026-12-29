"""AI requests nobody pressed a button for, and telling research brain's use of your plan from everything else.

- The buffer (ask before the last N% of a window) is yours to set from 0 (off) to 50%, checked on the server.
- GET /api/ai-usage names research brain's last AI request (when, what for), and each answer is counted under the
  purpose of its own request, not under whatever another thread sent last.
- Paper details: the check of the whole library at startup, and papers a linked folder picks up by itself, use no
  AI; an import you start, or Check details, may.
- Region names are asked for once per set of papers, ever (a restart doesn't ask again); a figure that couldn't be
  drawn is sent to the AI once, ever (reopening the chat doesn't send it again).
- Automatic figure polish runs only when you turned it on, and is logged apart from the Polish button.
See tests/test_idle_ai.py for a whole server left idle.
"""
from __future__ import annotations

import base64

import pytest

from rb_app import load_server
from test_agents import FakeBackend, data_dir, server  # noqa: F401  (fixtures)

FIXED = '{"data": {"values": [{"a": 1}]}, "mark": "bar", "encoding": {"x": {"field": "a", "type": "quantitative"}}}'


@pytest.fixture()
def fake(server):  # noqa: F811
    srv, c = server
    from research_brain import agents
    fb = FakeBackend("fake-bg")
    agents.register(fb)
    assert c.put("/api/agents/active", json={"id": "fake-bg"}).status_code == 200
    yield srv, c, fb
    agents.unregister("fake-bg")


# ---------------------------------------------------------------- the buffer
def test_the_buffer_is_yours_from_off_to_half_a_window(server):  # noqa: F811
    _srv, c = server
    put = lambda b: c.put("/api/plan-usage/settings", json={"buffer": b})  # noqa: E731
    assert c.get("/api/plan-usage").json()["settings"]["buffer"] == 0.1  # the default
    for b in (0, 0.01, 0.33, 0.5):
        r = put(b)
        assert r.status_code == 200 and r.json()["settings"]["buffer"] == b, r.text
    for b in (-0.01, 0.51, 1, 50):
        r = put(b)
        assert r.status_code == 400 and "50%" in r.json()["detail"], (b, r.text)
    assert c.get("/api/plan-usage").json()["settings"]["buffer"] == 0.5  # a refused value changes nothing
    assert put("lots").status_code in (400, 422)
    # a value saved by hand out of range is read as the nearest allowed one
    from research_brain import paths, planlimits
    paths.save_settings({"plan_usage": {"buffer": 0.9}})
    assert planlimits.settings_out()["buffer"] == 0.5


def test_the_buffer_holds_back_at_the_level_you_set(tmp_path, monkeypatch):
    monkeypatch.setenv("RB_DATA_DIR", str(tmp_path / "data"))
    from research_brain import planlimits as pl
    pl.reset_for_tests()
    import time
    pl.observe({"type": "rate_limit_event", "rate_limit_info": {"unifiedWindows": {
        "five_hour": {"utilization": 0.6, "resetsAt": int(time.time() + 3600), "status": "allowed"}}}}, "claude")
    assert pl.check("claude") is None  # 60% used, asked at 90%
    pl.save_settings(buffer=0.45)
    assert pl.check("claude")["window"] == "five_hour"  # asked from 55% used
    pl.save_settings(buffer=0)
    assert pl.check("claude") is None  # off
    pl.reset_for_tests()


# ---------------------------------------------------------------- the last request, and answers counted under their own purpose
def test_the_last_request_and_each_answer_under_its_own_purpose(fake):
    srv, c, fb = fake
    from research_brain import agents, privacy
    assert c.get("/api/ai-usage").json()["usage"]["last"] is None

    def answer(prompt):
        # while this answer is being written, another feature sends something on another thread
        privacy.log_send(fb, "chat", [], 10)
        return "Sure: {}"
    fb.script.append(answer)
    agents.ask_parts("Name the regions", "GROUP 1: ...", purpose="region names")
    replies = privacy.read_replies(10)
    assert replies[0]["purpose"] == "region names", replies  # not "chat", the latest send
    u = c.get("/api/ai-usage").json()["usage"]
    assert u["last"]["purpose"] == "chat" and u["last"]["agent"] == fb.name and u["last"]["ts"] > 0
    names = {p["purpose"]: p for p in u["by_purpose"]}
    assert names["region names"]["requests"] == 1 and names["region names"]["received"] > 0
    fb.script.append("```chart\n" + FIXED + "\n```")
    assert c.post("/api/blocks/repair", json={"lang": "chart", "src": '{"mark": "x"}', "error": "x"}).json()["src"] == FIXED
    assert c.get("/api/ai-usage").json()["usage"]["last"]["purpose"] == "block repair"


# ---------------------------------------------------------------- paper details
def test_paper_details_use_the_ai_only_for_something_you_did(fake, monkeypatch):
    srv, c, fb = fake
    dm = srv.details_mod
    store = srv.store
    n = store.create({"type": "paper", "title": "Plasma Propulsion Laboratory, Imperial College London", "authors": []})
    nid = n["id"]
    store.write_text(nid, "[[page 1]]\nMeasurements of krypton cross sections\n\nA. Author and B. Writer\n\nAbstract. We measure.",
                     note=store.get(nid))
    assert dm.suspect(store.get(nid))
    asked = []
    monkeypatch.setattr(dm.ctx, "ask", lambda *a, **k: asked.append(a) or "{}")
    monkeypatch.setattr(dm.ctx, "ready", lambda: True)
    monkeypatch.setattr(dm.ctx, "refresh", None)
    queued = []
    monkeypatch.setattr(dm, "later", lambda i, delay=None, ai=None: queued.append((i, ai)))
    # the startup check of the library: queued without the AI ...
    assert dm.check_library()["queued"] == 1 and queued == [(nid, False)]
    dm.check_quietly(nid, ai=False)
    assert asked == []
    # ... and remembered, so the next start doesn't look at it again
    queued.clear()
    assert dm.check_library()["queued"] == 0
    # Check details for every paper: with the AI
    assert dm.check_all()["queued"] == 1 and queued == [(nid, True)]
    dm.check_quietly(nid, ai=True)
    assert len(asked) == 1 and asked[0][2] == "paper details"


def test_the_details_queue_knows_who_asked(tmp_path, monkeypatch):
    """later() outside no_ai() may use the AI (an import you started); inside (a linked folder's own check) not; a
    paper queued both ways gets the AI."""
    monkeypatch.setenv("RB_DETAILS_AUTO", "1")
    from research_brain import details as dm
    monkeypatch.setattr(dm, "_queue", [])

    class Alive:  # a worker "running": nothing is started, the queue is only looked at
        def is_alive(self):
            return True
    monkeypatch.setattr(dm, "_worker", Alive())
    with dm.no_ai():
        dm.later("p1", delay=999)
        with dm.no_ai():
            dm.later("p2", delay=999)
        dm.later("p3", delay=999)
    dm.later("p4", delay=999)
    assert [(q[1], q[2]) for q in dm._queue] == [("p1", False), ("p2", False), ("p3", False), ("p4", True)]
    dm.later("p1", delay=999)  # you imported it again yourself
    assert dict((q[1], q[2]) for q in dm._queue)["p1"] is True


def test_a_linked_folders_own_check_adds_papers_without_the_ai(tmp_path, monkeypatch):
    srv = load_server(monkeypatch, tmp_path, RB_MEMORY_WATCH="0", RB_WATCH="0")
    from research_brain import details, linked_api
    seen = []
    ran = []

    def fake_run(job):
        seen.append(details._ai_allowed_here())
        ran.append(job["id"])
    monkeypatch.setattr(linked_api, "_run", fake_run)
    folder = tmp_path / "pdfs"
    folder.mkdir()
    fid = srv.store.links.add_folder(folder, {})["id"]
    import time
    linked_api.start(fid)               # you pressed Check now (or added the folder)
    for _ in range(100):
        if len(seen) == 1:
            break
        time.sleep(0.02)
    linked_api._running.clear()
    linked_api.start(fid, auto=True)    # the app's own check every few minutes
    for _ in range(100):
        if len(seen) == 2:
            break
        time.sleep(0.02)
    assert seen == [True, False]


# ---------------------------------------------------------------- region names and figure fixes: once, ever
def test_region_names_are_asked_for_once_even_after_a_restart(tmp_path, monkeypatch):
    srv = load_server(monkeypatch, tmp_path, fake_claude=False, RB_REGION_AI="1", RB_MEMORY_WATCH="0", RB_WATCH="0")
    by_id = {}
    for t in ("Krypton cross sections", "Xenon cross sections"):
        n = srv.store.create({"type": "paper", "title": t})
        by_id[n["id"]] = n
    ids = sorted(by_id)
    calls = []

    def fake_ask(instruction, context, system="", backend=None, purpose="", sources=None):
        calls.append(purpose)
        return "I can't name these."  # no usable names: the old namer asked again after every restart

    class B:
        id, name = "fake", "Fake"
    monkeypatch.setattr(srv.agents, "ask_parts", fake_ask)
    monkeypatch.setattr(srv, "_ai_agent", lambda: B())
    monkeypatch.setattr(srv.agents, "detection", lambda b: type("D", (), {"available": True})())
    clusters = [{"id": 0, "label": "cross sections", "size": 2, "name_source": "auto"}]
    members = {0: ids}

    def run(namer):
        namer.last = None
        namer.maybe(clusters, members, by_id)
        for _ in range(200):
            if not namer.running:
                break
            import time
            time.sleep(0.01)
    run(srv._region_namer)
    assert calls == ["region names"]
    run(srv._region_namer)  # drawn again
    run(srv._RegionNamer())  # the app started again: a new namer, the same library
    assert calls == ["region names"]
    # papers change (an import): that set is new, and is asked about
    n = srv.store.create({"type": "paper", "title": "Argon cross sections"})
    by_id[n["id"]] = n
    members[0] = ids + [n["id"]]
    run(srv._RegionNamer())
    assert calls == ["region names", "region names"]
    # a call that fails isn't repeated until the app starts again
    calls.clear()

    def broken(*a, **k):
        calls.append("broken")
        raise srv.agents.AgentError("signed out")
    monkeypatch.setattr(srv.agents, "ask_parts", broken)
    members[0] = ids[:1] + [n["id"]]
    namer = srv._RegionNamer()
    run(namer)
    run(namer)
    assert calls == ["broken"]


def test_the_map_the_memory_builds_never_names_regions(tmp_path, monkeypatch):
    srv = load_server(monkeypatch, tmp_path, RB_MEMORY_WATCH="0", RB_WATCH="0")
    called = []
    monkeypatch.setattr(srv._region_namer, "maybe", lambda *a: called.append(1))
    for t in ("Krypton cross sections", "Xenon cross sections", "Hall thruster erosion", "Hall thruster plumes"):
        srv.store.create({"type": "paper", "title": t, "abstract": t})
    srv._build_core()
    srv._graph_data()
    assert called == []
    srv._graph_data(name_regions=True)
    assert called == [1]


def test_a_figure_that_couldnt_be_drawn_is_sent_once_ever(fake, tmp_path, monkeypatch):
    srv, c, fb = fake
    fb.script.append(f"```chart\n{FIXED}\n```")
    body = {"lang": "chart", "src": '{"mark": "barr"}', "error": "barr is not a mark"}
    assert c.post("/api/blocks/repair", json=body).json()["src"] == FIXED
    n = len(fb.prompts)
    # the chat opened again (a reload): the same block, the same fix, no request
    r = c.post("/api/blocks/repair", json={**body, "error": "a different message"}).json()
    assert r["src"] == FIXED and r.get("cached") and len(fb.prompts) == n
    # an answer with nothing usable is remembered too
    fb.script.append("I don't know.")
    body2 = {"lang": "diagram", "src": "nonsense", "error": "x"}
    first = c.post("/api/blocks/repair", json=body2).json()["src"]
    assert c.post("/api/blocks/repair", json=body2).json()["src"] == first and len(fb.prompts) == n + 1
    # after a restart (the cache is on disk, in the library's state folder)
    srv._repairs_failed.clear()
    monkeypatch.setattr(srv, "_repairs", None)
    assert c.post("/api/blocks/repair", json=body).json()["src"] == FIXED and len(fb.prompts) == n + 1
    log = [e["purpose"] for e in c.get("/api/privacy/log?limit=10").json()["entries"]]
    assert log.count("block repair") == 2


# ---------------------------------------------------------------- automatic figure polish
def test_automatic_polish_only_when_turned_on_and_logged_as_automatic(fake):
    srv, c, fb = fake
    fb.reads_images = True
    png = "data:image/png;base64," + base64.b64encode(b"\x89PNG\r\n\x1a\n" + b"0" * 64).decode()
    fb.ask_images = lambda prompt, images, system="", timeout=300: f"```chart\n{FIXED}\n```"
    body = {"lang": "chart", "src": '{"mark": "bar"}', "image": png}
    r = c.post("/api/blocks/polish", json={**body, "auto": True})
    assert r.status_code == 409 and "off" in r.json()["detail"]
    assert c.put("/api/blocks/polish", json={"auto": True}).json()["auto"] is True
    r = c.post("/api/blocks/polish", json={**body, "auto": True})
    assert r.status_code == 200, r.text
    r = c.post("/api/blocks/polish", json={**body, "src": '{"mark": "line"}'})  # the Polish button, another figure
    assert r.status_code == 200, r.text
    log = [e["purpose"] for e in c.get("/api/privacy/log?limit=10").json()["entries"]]
    assert log[:2] == ["polish", "auto polish"], log


# ---------------------------------------------------------------- input is what you typed; context what research brain added
def test_input_is_what_you_typed_and_context_what_research_brain_added(fake):
    srv, c, fb = fake
    from research_brain import budget, privacy
    for t in ("Hall thruster breathing mode", "Anomalous transport in Hall thrusters"):
        c.post("/api/notes", json={"type": "paper", "title": t, "abstract": t + ". " + "Ionization fronts oscillate. " * 40})
    q = "Why does the breathing mode happen? Here is what I pasted: ionization fronts move at 10 to 30 kHz."
    fb.script.append("Because the ionization front moves.")
    assert c.post("/api/chat", json={"question": q, "history": []}).status_code == 200
    e = privacy.read_log(1)[0]
    assert e["purpose"] == "chat" and e["typed_chars"] == len(q) and e["chars"] > len(q) * 3
    u = c.get("/api/ai-usage").json()["usage"]
    assert u["typed"] == budget.tokens(len(q)) and u["context"] == u["tokens"] - u["typed"] > u["typed"]
    assert u["total"] == u["typed"] + u["context"] + u["received"] and u["received"] > 0
    assert u["today"]["typed"] == u["typed"] and u["by_day"][-1]["context"] == u["context"]
    chat = next(p for p in u["by_purpose"] if p["purpose"] == "chat")
    assert chat["typed"] == u["typed"] and chat["total"] == chat["typed"] + chat["context"] + chat["received"]
    # something automatic: nothing typed, all context
    fb.script.append(f"```chart\n{FIXED}\n```")
    c.post("/api/blocks/repair", json={"lang": "chart", "src": '{"mark": "q"}', "error": "x"})
    assert privacy.read_log(1)[0]["typed_chars"] == 0
    assert c.get("/api/ai-usage").json()["usage"]["typed"] == u["typed"]


def test_region_names_run_on_a_machine_that_just_started(tmp_path, monkeypatch):
    """time.monotonic() counts from boot: a namer that had never run kept last = 0.0, so on a machine booted
    under MIN_GAP (10 min) ago it read as "ran moments ago" and named nothing (every CI runner, a laptop just
    restarted)."""
    srv = load_server(monkeypatch, tmp_path, fake_claude=False, RB_REGION_AI="1", RB_MEMORY_WATCH="0", RB_WATCH="0")
    namer = srv._RegionNamer()
    ids = [srv.store.create({"type": "paper", "title": t})["id"] for t in ("Neon cross sections", "Argon cross sections")]
    by_id = {i: srv.store.get(i) for i in ids}
    started = []
    monkeypatch.setattr(srv.threading, "Thread", lambda *a, **k: type("T", (), {"start": lambda self: started.append(k.get("name"))})())
    monkeypatch.setattr(srv.time, "monotonic", lambda: 5.0)  # booted 5 s ago
    namer.maybe([{"id": 0, "label": "cross sections", "size": 2, "name_source": "auto"}], {0: ids}, by_id)
    assert started == ["rb-region-names"]


def test_blocks_the_pages_send_by_themselves_are_counted_and_your_clicks_are_not(fake):
    """A page that asked without end (it did, once: hundreds of requests in seconds) is stopped by the server too."""
    srv, c, fb = fake
    fb.script.extend([f"```chart\n{FIXED}\n```"] * 13)
    n = len(fb.prompts)
    got = [c.post("/api/blocks/repair", json={"lang": "chart", "src": '{"mark": "a%d"}' % i, "error": "x"}).json() for i in range(30)]
    assert len(fb.prompts) - n == 12
    assert [bool(g.get("held")) for g in got] == [False] * 12 + [True] * 18
    assert c.post("/api/blocks/repair", json={"lang": "chart", "src": '{"mark": "a0"}', "error": "x"}).json()["src"] == FIXED  # kept
    clicked = c.post("/api/blocks/repair", json={"lang": "chart", "src": '{"mark": "a29"}', "error": "x", "asked": True}).json()
    assert clicked["src"] == FIXED
