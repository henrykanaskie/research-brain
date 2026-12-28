"""Private notes that match a question (app/private_notice.py): a hosted AI is told that notes exist and are
private, without a title, an id, a word of them or a number; the page is told how many and which; when nothing
private matches there is no notice; and a local model that may read private notes gets the notes and no notice."""
from __future__ import annotations

from test_privacy import IDEA, FakeBackend, _library, _sse, _use, server  # noqa: F401  (server: the fixture)


def _ask(c, q, url="/api/general/stream", **more):
    r = c.post(url, json={"question": q, "history": [], **more})
    assert r.status_code == 200, r.text
    ev = _sse(r.text)
    assert ev[-1][0] == "done", ev[-1]
    return ev[-1][1]


def _nothing_private(prompt, idea, secret):
    from research_brain import private_notice
    rest = prompt
    for n in private_notice.NOTICES:
        rest = rest.replace(n, "")
    asked = rest.split("QUESTION:")[-1]
    before = rest[:len(rest) - len(asked)]
    assert idea["id"] not in rest and secret["id"] not in rest
    assert "Pulsed cathode idea" not in before and "My unpublished draft" not in before
    assert IDEA[:40] not in rest and "my own result" not in rest
    return rest


def test_a_hosted_ai_is_told_matching_notes_are_private_and_nothing_of_them(server):  # noqa: F811
    from research_brain import private_notice
    srv, c = server
    paper, idea, secret = _library(c)
    fb = _use(srv, FakeBackend(script=["An answer."] * 8))
    try:
        # "my notes": said at the start of the answer; the page learns how many and which
        d = _ask(c, "Make an interactive page from my notes on the pulsed cathode and anomalous electron transport")
        p = fb.prompts[-1]
        assert private_notice.NOTICE_OWN in p and private_notice.NOTICE_MATCH not in p
        assert p.index("PRIVATE NOTES:") > p.index("QUESTION:")
        _nothing_private(p, idea, secret)
        assert d["withheld"]["n"] >= 1 and idea["id"] in d["withheld"]["ids"]
        # the notice is the same fixed words whatever matched: no number, no title
        assert not any(ch.isdigit() for ch in "".join(private_notice.NOTICES)) and len(private_notice.NOTICES) == 3
        assert all("lock in its header" in n and "Private to Shareable" in n for n in private_notice.NOTICES)
        assert "lock in its header" in private_notice.NOTICE_OWN and "Shareable" in private_notice.NOTICE_OWN
        # named by its title, without "my": the closing-sentence form
        d = _ask(c, "What does Pulsed cathode idea imply for thruster lifetime?")
        p = fb.prompts[-1]
        assert private_notice.NOTICE_MATCH in p and private_notice.NOTICE_OWN not in p
        assert idea["id"] in d["withheld"]["ids"]
        assert idea["id"] not in p and IDEA[:40] not in p
        # the same on the library chat
        d = _ask(c, "Summarise my notes on the pulsed cathode", url="/api/chat/stream")
        assert private_notice.NOTICE_OWN in fb.prompts[-1] and d["withheld"]["n"] >= 1
        _nothing_private(fb.prompts[-1], idea, secret)
        # nothing private matches: no notice, no field
        d = _ask(c, "What is the capital of France?")
        assert "PRIVATE NOTES" not in fb.prompts[-1] and "withheld" not in d
        d = _ask(c, "What does the Hall thruster oscillations paper say?")
        assert "PRIVATE NOTES" not in fb.prompts[-1] and "withheld" not in d
        # the send log names no private item for any of these
        log = c.get("/api/privacy/log").json()
        assert log["entries"] and all(not e["private_items"] for e in log["entries"])
        assert all(idea["id"] not in e["items"] and secret["id"] not in e["items"] for e in log["entries"])
    finally:
        from research_brain import agents
        agents.unregister(fb.id)


def test_my_notes_with_only_unrelated_private_notes_still_says_they_are_private(server):  # noqa: F811
    from research_brain import private_notice
    srv, c = server
    paper, idea, secret = _library(c)
    fb = _use(srv, FakeBackend(script=["An answer."] * 4))
    try:
        d = _ask(c, "Build a page from my notes on protein folding kinetics")
        # told that the notes are private, and not that any of them matches: none did
        assert private_notice.NOTICE_NONE in fb.prompts[-1] and "that match" not in private_notice.NOTICE_NONE
        assert private_notice.NOTICE_OWN not in fb.prompts[-1] and private_notice.NOTICE_MATCH not in fb.prompts[-1]
        assert d["withheld"] == {"n": 0, "ids": []}
        _nothing_private(fb.prompts[-1], idea, secret)
        # "my homework", "our lab": not a request for the notes, so nothing is said when nothing matched
        for q in ("Help me with my homework on protein folding kinetics",
                  "In our lab we use a spectrometer; how does a diffraction grating work?"):
            d = _ask(c, q)
            assert "PRIVATE NOTES" not in fb.prompts[-1] and "withheld" not in d, q
        # once the notes are shareable they are sent, and there is no notice
        assert c.post(f"/api/notes/{idea['id']}/privacy", json={"private": False}).status_code == 200
        assert c.post(f"/api/notes/{secret['id']}/privacy", json={"private": False}).status_code == 200
        d = _ask(c, "Summarise my notes on the pulsed cathode", url="/api/chat/stream")
        assert "PRIVATE NOTES" not in fb.prompts[-1] and "withheld" not in d
        assert idea["id"] in fb.prompts[-1]
    finally:
        from research_brain import agents
        agents.unregister(fb.id)


def test_a_local_model_that_may_read_private_notes_gets_them_and_no_notice(server):  # noqa: F811
    srv, c = server
    paper, idea, secret = _library(c)
    assert c.put("/api/privacy/settings", json={"private_ok_for_local_ai": True}).status_code == 200
    fb = _use(srv, FakeBackend(id="plocal2", kind="local-server", script=["An answer."] * 3))
    try:
        d = _ask(c, "Summarise my notes on the pulsed cathode", url="/api/chat/stream")
        p = fb.prompts[-1]
        assert "PRIVATE NOTES" not in p and "withheld" not in d
        assert idea["id"] in p and IDEA[:40] in p
    finally:
        from research_brain import agents
        agents.unregister(fb.id)
        c.put("/api/privacy/settings", json={"private_ok_for_local_ai": False})


def test_a_local_model_without_the_setting_is_treated_like_a_hosted_one(server):  # noqa: F811
    from research_brain import private_notice
    srv, c = server
    paper, idea, secret = _library(c)
    fb = _use(srv, FakeBackend(id="plocal3", kind="local-server", script=["An answer."] * 2))
    try:
        d = _ask(c, "Summarise my notes on the pulsed cathode", url="/api/chat/stream")
        assert private_notice.NOTICE_OWN in fb.prompts[-1] and d["withheld"]["n"] >= 1
        _nothing_private(fb.prompts[-1], idea, secret)
    finally:
        from research_brain import agents
        agents.unregister(fb.id)


def test_what_counts_as_the_users_own_writing_and_a_failure_is_silent(capsys):
    from research_brain import private_notice as pn
    for q in ("from my notes", "use my project report", "My CFD lab report on the cavity", "what I wrote about sheaths",
              "our draft", "the notes I took in class", "What did I write about electron transport?"):
        assert pn.refers_to_own(q), q
    for q in ("What is a note in music?", "Explain the report by Smith", "notes on plasma sheaths", "myopia"):
        assert not pn.refers_to_own(q), q

    def boom():
        raise RuntimeError("Secret title of a private note")
    extra = {}
    assert pn.apply("QUESTION: x", "from my notes", extra, boom, None, object()) == "QUESTION: x"
    assert "withheld" not in extra
    assert "Secret title" not in capsys.readouterr().out
    assert pn.apply("QUESTION: x", "from my notes", extra, boom, None, None) == "QUESTION: x"  # no agent: nothing


def test_a_saved_conversation_keeps_the_count_and_ids_only():
    from research_brain import chats
    clean = next(getattr(chats, n) for n in ("_clean_message", "clean_message", "_clean") if hasattr(chats, n))
    out = clean({"role": "assistant", "content": "An answer.", "withheld": {"n": 2, "ids": ["a", "b", 3], "title": "T"}})
    assert out["withheld"] == {"n": 2, "ids": ["a", "b"]}
    assert "withheld" not in clean({"role": "user", "content": "q", "withheld": {"n": 2, "ids": []}})
    assert "withheld" not in clean({"role": "assistant", "content": "a", "withheld": "x"})


def test_what_is_a_match_decided_on_this_computer(monkeypatch):
    """matches() with a hand-made library: nothing private means nothing to say, whatever the question; a title of
    everyday words is not "named"; highlights are not counted; and a note of the user's that was sent stops the
    "your notes are private" line."""
    from research_brain import private_notice as pn, privacy
    by_id = {"todo": {"type": "note", "title": "To do"}, "cav": {"type": "note", "title": "Cavity solver"},
             "hl": {"type": "fragment", "title": "Cavity solver"}, "open": {"type": "note", "title": "Shared plan"},
             "p1": {"type": "paper", "title": "A paper"}}
    idx = {"by_id": by_id}
    monkeypatch.setattr(privacy, "private_ids", lambda: frozenset())
    for q in ("Summarise my notes", "What does Cavity solver do?", "what I wrote about To do"):
        assert pn.matches(q, idx, None) is None, q  # nothing is private: never a notice
    monkeypatch.setattr(privacy, "private_ids", lambda: frozenset({"hl"}))
    assert pn.matches("Summarise my notes on the Cavity solver", idx, None) is None  # only a highlight is private
    monkeypatch.setattr(privacy, "private_ids", lambda: frozenset({"todo", "cav", "hl", "gone"}))
    assert pn.matches("What should I do next to do well in the exam?", idx, None) is None
    assert pn.matches("How does the cavity solver converge?", idx, None) == {"n": 1, "ids": ["cav"], "own": False}
    assert pn.matches("Summarise my notes on turbulence", idx, None) == {"n": 0, "ids": [], "own": True}
    assert pn.matches("Summarise my notes on turbulence", idx, None, ["p1"]) == {"n": 0, "ids": [], "own": True}
    assert pn.matches("Summarise my notes on turbulence", idx, None, ["open"]) is None  # a note of theirs was sent
    assert pn.matches("Help with my project on turbulence", idx, None) is None  # their own work, not their notes


def test_the_page_is_told_when_what_you_wrote_on_a_paper_went_with_it(server):  # noqa: F811
    """Your summary and the Notes box belong to the paper and go with it. The page is told so, and the AI isn't told that
    your notes are private when it has them."""
    from research_brain import chats
    srv, c = server
    paper, _idea, _secret = _library(c)
    c.put(f"/api/notes/{paper['id']}", json={"body": "The numbat remark of mine on this paper.", "summary": ""})
    bare = c.post("/api/notes", json={"type": "paper", "title": "Sourdough hydration", "abstract": "Bread flour and water."}).json()
    fb = _use(srv, FakeBackend(script=["An answer."] * 9))
    try:
        for url, more in (("/api/chat/stream", {"paper": paper["id"]}), ("/api/chat/stream", {}), ("/api/general/stream", {"attach": [paper["id"]]})):
            d = _ask(c, "What did I write in my notes on the Hall thruster oscillations?", url=url, **more)
            assert "numbat remark" in fb.prompts[-1], (url, more)
            assert d["sent"] == {"notes": [paper["id"]]}, (url, more)
            assert "They have notes that are marked private" not in fb.prompts[-1]  # NOTICE_NONE
        kept = chats._clean({"role": "assistant", "content": "It is.", "sent": {**d["sent"], "x": 1}})
        assert kept["sent"] == {"notes": [paper["id"]]}
        d = _ask(c, "How much water?", url="/api/chat/stream", paper=bare["id"])
        assert "sent" not in d and "numbat remark" not in fb.prompts[-1]
    finally:
        from research_brain import agents
        agents.unregister(fb.id)
