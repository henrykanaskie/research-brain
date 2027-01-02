"""A private note, highlight or idea card that quotes a paper: the quoted sentences are the paper's own published words,
so they don't stop the AI from reading that paper (app/privacy.py _unpublished). Your own words beside them do."""
from __future__ import annotations

import pytest

from rb_app import load_server
from fake_ai import FakeAI as FakeBackend
from test_privacy import IDEA, lib  # noqa: F401

QUOTE = ("We measured the erosion rate of the boron nitride channel wall using laser profilometry after two thousand hours "
         "of xenon operation in vacuum")
PAGE = f"Wear of the discharge channel limits the lifetime of the thruster. {QUOTE}. The profile was recorded every hundred hours."


def paper(s, **fields) -> str:
    text = fields.pop("text", PAGE)
    nid = s.create({"type": "paper", "title": "Channel wall erosion", **fields})["id"]
    s.text_path(nid).parent.mkdir(exist_ok=True)
    s.text_path(nid).write_text(f"[[page 1]]\n{text}\n", encoding="utf-8")
    return nid


def leaks(P, text: str, **kw) -> list[str]:
    P.refresh()
    return P.find_leaks(text, **kw)


@pytest.mark.parametrize("how", ["parent", "links", "cites", "a link in it", "named in the text", "a source of the text", "abstract", "highlight", "highlight without its paper"])
def test_words_of_a_shareable_paper_are_not_the_users(lib, how):  # noqa: F811
    s, P = lib
    pid = paper(s, **({"text": "", "abstract": PAGE} if how == "abstract" else {}))
    note = {"type": "note", "title": "On profilometry", "body": f"Good line: “{QUOTE}”"}
    note |= {"links": {"links": [pid]}, "cites": {"cites": [pid]}, "a link in it": {"body": f"[[{pid}]] says: {QUOTE}"},
             "highlight": {"type": "fragment", "parent": pid, "quote": QUOTE}, "named in the text": {}, "a source of the text": {},
             "highlight without its paper": {"type": "fragment", "quote": QUOTE, "links": [pid]}}.get(how, {"parent": pid})
    linked = note.pop("links", [])
    nid = s.create(note)["id"]
    for other in linked:
        s.link(nid, other)
    P.refresh()
    assert P.is_private_id(nid)
    text = f"### [[{pid}]] p. 1\n{PAGE}" if how == "named in the text" else PAGE
    assert leaks(P, text, sources=[pid] if how == "a source of the text" else ()) == []
    assert P.copies_private(f"[[{pid}]] {PAGE}") == []
    # nothing but the paper explains them: the words alone, from who knows where, still count
    if how in ("named in the text", "a source of the text"):
        assert leaks(P, PAGE) == [nid]


def test_the_users_own_words_beside_a_quote_are_still_refused(lib):  # noqa: F811
    s, P = lib
    pid = paper(s)
    nid = s.create({"type": "note", "title": "Idea", "parent": pid, "body": f"“{QUOTE}”. {IDEA}"})["id"]
    assert leaks(P, PAGE) == []
    assert leaks(P, f"{PAGE}\n{IDEA}") == [nid]
    assert leaks(P, f"[[{pid}]] {QUOTE}. {' '.join(IDEA.split()[:12])}") == [nid]  # the note's own run of words, quote and all
    with pytest.raises(P.PrivacyError):
        P.guard_prompt(f"[[{pid}]] {PAGE}\n{IDEA}", FakeBackend(), sources=[pid])


def test_only_the_document_of_a_shareable_paper_makes_words_published(lib):  # noqa: F811
    s, P = lib
    pid = paper(s, body=IDEA, summary=IDEA)  # what you wrote about the paper is not the paper
    shared = s.create({"type": "note", "title": "Shared", "private": False, "body": IDEA})["id"]
    nid = s.create({"type": "note", "title": "Idea", "parent": pid, "body": IDEA})["id"]
    s.link(nid, shared)
    assert leaks(P, f"[[{pid}]] [[{shared}]] {IDEA}", sources=[pid, shared]) == [nid]
    # a paper you lock explains nothing any more
    quoting = s.create({"type": "note", "title": "Quote", "parent": pid, "private": True, "body": QUOTE})["id"]
    assert quoting not in leaks(P, PAGE)
    s.update(pid, {"private": True})
    assert {pid, quoting} <= set(leaks(P, PAGE))


def test_a_private_paper_is_not_excused_by_a_shareable_copy(lib):  # noqa: F811
    """Papers are shareable until you lock them, so the other copy may be one you forgot."""
    s, P = lib
    mine = paper(s, title="Draft", private=True)
    mark = s.create({"type": "fragment", "parent": mine, "quote": QUOTE, "title": "Highlight"})["id"]
    copy = paper(s, title="Draft, added again")
    s.link(mine, copy)
    assert set(leaks(P, f"[[{copy}]] {PAGE}", sources=[copy])) == {mine, mark}


def test_a_private_idea_card_that_quotes_its_paper(lib):  # noqa: F811
    s, P = lib
    from research_brain import cards
    pid = paper(s)
    cards.configure(s)
    cid = cards.card_store().add(pid, {"kind": "claim", "text": f"{QUOTE}. {IDEA}"}, private=True)["id"]
    assert leaks(P, PAGE) == []
    assert leaks(P, IDEA) == [cid]


def test_the_ai_reads_a_paper_that_a_private_note_quotes(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    srv = load_server(monkeypatch, tmp_path)
    from research_brain import agents
    with TestClient(srv.app) as c:
        fb = FakeBackend()
        agents.register(fb)
        agents.set_active(fb.id)
        pid = c.post("/api/notes", json={"type": "paper", "title": "Channel wall erosion", "abstract": "Erosion of channel walls."}).json()["id"]
        srv.store.text_path(pid).write_text(f"[[page 1]]\n{PAGE}\n", encoding="utf-8")
        body = f"“{QUOTE}”\n\nnumbat {IDEA}"
        c.post("/api/notes", json={"type": "note", "title": "On profilometry", "parent": pid, "body": body})
        for url, ask in (("/api/chat/stream", {"question": "How was the erosion measured?", "paper": pid}),
                         ("/api/chat/stream", {"question": "How was channel wall erosion measured by laser profilometry?"}),
                         ("/api/research/stream", {"question": "How was channel wall erosion measured by laser profilometry?"}),
                         (f"/api/notes/{pid}/ai-summary", {})):
            before = len(fb.prompts)
            r = c.post(url, json=ask)
            sent = "\n".join(fb.prompts[before:])
            assert r.status_code == 200 and "event: error" not in r.text, (url, r.text[-300:])
            assert "laser profilometry" in sent and "numbat" not in sent, url
        agents.unregister(fb.id)
