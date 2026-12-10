"""The library list, papers pulled in by name and [[read:]] (app/libctx.py) keep the privacy rules (app/privacy.py):
for a cloud AI a private paper isn't listed, isn't found by its name, can't be read, and the "What was sent to AI"
log stays accurate (the list is one entry of titles, apart from the items whose text went). A local model server
with "private items OK for local AI" sees it all."""
from __future__ import annotations

import json

from test_privacy import FakeBackend, _library, _sse, _use, server  # noqa: F401  (server: the fixture)


def _general(c, q, **more):
    r = c.post("/api/general/stream", json={"question": q, "history": [], "web": False, **more})
    assert r.status_code == 200, r.text
    ev = _sse(r.text)
    assert ev[-1][0] == "done", ev[-1]
    return ev[-1][1]


def test_private_papers_stay_out_of_the_list_names_and_reads_for_a_cloud_ai(server):  # noqa: F811
    srv, c = server
    paper, idea, secret = _library(c)
    fb = _use(srv, FakeBackend(script=["An answer."] * 4 + ["Let me check.\n[[read: My unpublished draft p. 1]]"]))
    try:
        # the list: the shareable paper by title and id, never the private one (or the private-by-default note)
        _general(c, "What is the capital of France?")
        p = fb.prompts[-1]
        assert "THE STUDENT'S LIBRARY (1 papers" in p and f"[[{paper['id']}]]" in p and "Hall thruster oscillations" in p
        assert secret["id"] not in p and "My unpublished draft" not in p and idea["id"] not in p
        # named by its title: not found, nothing of it sent
        d = _general(c, "What does My unpublished draft say about breathing mode suppression by pulsing?")
        p = fb.prompts[-1]
        assert secret["id"] not in p and "my own result" not in p and "My unpublished draft" not in p.split("QUESTION:")[0]
        assert all(s["id"] != secret["id"] for s in d.get("sources", []))
        # named, the shareable one comes along with its text
        d = _general(c, "What does the Hall thruster oscillations paper say?")
        assert d["sources"] and d["sources"][0]["id"] == paper["id"]
        # a read request for it, sent by the page: ignored
        _general(c, "Here is what you asked to read", reads=[{"paper": secret["id"]}, {"paper": idea["id"]}])
        p = fb.prompts[-1]
        assert "WHAT YOU ASKED TO READ" not in p and "my own result" not in p
        # the AI asking to read it: no request comes back to the page, and the marker is hidden
        d = _general(c, "Anything else?")
        assert not d.get("read") and "[[read:" not in d["answer"]
        # the log: each send's items are what its text came from; the list is one entry of titles
        log = c.get("/api/privacy/log").json()
        for e in log["entries"]:
            assert secret["id"] not in e["items"] and secret["id"] not in e.get("library_list", [])
            assert not e["private_items"]
        lists = [e for e in log["entries"] if e.get("library_list")]
        assert lists and all(e["library_list"] == [paper["id"]] for e in lists)
        first = log["entries"][-1]  # oldest first in the file, newest first here: the France question is last
        assert first["items"] == [] and first["library_list"] == [paper["id"]]  # titles only: not an item
        assert log["titles"][paper["id"]] == "Hall thruster oscillations"
    finally:
        from research_brain import agents
        agents.unregister(fb.id)


def test_a_local_model_with_the_exception_sees_private_papers(server):  # noqa: F811
    srv, c = server
    paper, idea, secret = _library(c)
    assert c.put("/api/privacy/settings", json={"private_ok_for_local_ai": True}).status_code == 200
    fb = _use(srv, FakeBackend(id="plocal", kind="local-server", script=["An answer."] * 3))
    try:
        _general(c, "What is the capital of France?")
        assert f"[[{secret['id']}]]" in fb.prompts[-1] and "My unpublished draft" in fb.prompts[-1]
        d = _general(c, "What does My unpublished draft say about breathing mode suppression?")
        assert any(s["id"] == secret["id"] for s in d["sources"])
        log = c.get("/api/privacy/log").json()
        assert secret["id"] in log["entries"][0]["private_items"]  # the log says a private item went
    finally:
        from research_brain import agents
        agents.unregister(fb.id)
        c.put("/api/privacy/settings", json={"private_ok_for_local_ai": False})


def test_the_split_keeps_the_list_out_of_the_items():
    from research_brain import privacy
    text = ("WHAT YOU REMEMBER\n\n---\nTHE STUDENT'S LIBRARY (2 papers; ...):\n- [[a]] A\n- [[b]] B\n\n---\n"
            "RELEVANT PASSAGES\n### [[a]] p. 2\ntext\n\n---\nQUESTION: q")
    listed, rest = privacy.split_library_list(text)
    assert "[[b]]" in listed and "[[b]]" not in rest and "### [[a]] p. 2" in rest and "QUESTION: q" in rest
    assert privacy.split_library_list("no list") == ("", "no list")
    json.dumps(listed)
