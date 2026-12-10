"""The AI goes further only when it needs to (app/libctx.py more_instruction, server _more_block / _more_wanted): a
question is answered at once from what came with it; when that can't answer it, the AI asks once for more of the
library ([[search:]]), published papers ([[papers:]], only with online lookups on), the web ([[web:]], General
chat only and only when Settings allow it) or suggests a deep research run ([[deep research:]], a button). The
page asks again with what was found; that second look can't ask for more."""
from __future__ import annotations

from test_privacy import FakeBackend, _sse, _use, server  # noqa: F401  (server: the fixture)


def _post(c, url, q, **more):
    r = c.post(url, json={"question": q, "history": [], **more})
    assert r.status_code == 200, r.text
    ev = _sse(r.text)
    assert ev[-1][0] == "done", ev[-1]
    return ev[-1][1]


def _lib(c):
    a = c.post("/api/notes", json={"type": "paper", "title": "Hall thruster oscillations",
                                   "abstract": "Breathing mode oscillations in Hall thrusters."}).json()
    b = c.post("/api/notes", json={"type": "paper", "title": "Cathode coupling in ion engines",
                                   "abstract": "Hollow cathode plume mode and spot mode transitions in gridded ion engines."}).json()
    return a, b


def test_the_ai_answers_at_once_or_asks_once_for_more_of_the_library_and_says_what_it_searched(server):  # noqa: F811
    srv, c = server
    a, b = _lib(c)
    fb = _use(srv, FakeBackend(script=[
        "The breathing mode is an ionization instability.",
        "Let me look.\n[[search: hollow cathode plume mode]]\n[[papers: plume mode transition]]\n[[web: cathode vendor]]",
        "From the library: plume mode is a cathode instability.\n[[search: again]]\n[[deep research: cathode plume mode]]",
    ]))
    try:
        # answered at once: nothing more asked for, and the instruction says to answer at once when it can
        d = _post(c, "/api/chat/stream", "What is the breathing mode?")
        assert "more" not in d and d["answer"].startswith("The breathing mode")
        p = fb.prompts[-1]
        assert "GOING FURTHER, ONLY WHEN NEEDED" in p and "[[search: <words>]]" in p
        assert "[[papers:" not in p  # online lookups are off in tests: not offered
        assert "[[web:" not in p     # the library chat has no web search
        # asks for more: the library search comes back to the page (papers off, web not offered here), markers hidden
        d = _post(c, "/api/chat/stream", "What is plume mode?")
        assert d["more"] == {"search": ["hollow cathode plume mode"]}, d
        assert "[[" not in d["answer"] and d["answer"].strip() == "Let me look."
        # the second look: the library searched for those words, told to answer now; it can't ask again,
        # but a deep research run it suggests is still offered
        d = _post(c, "/api/chat/stream", "What is plume mode?", searches=["hollow cathode plume mode"])
        p = fb.prompts[-1]
        assert "YOU SEARCHED THE LIBRARY FOR “hollow cathode plume mode”" in p and f"[[{b['id']}]]" in p
        assert "This is your second look" in p and "GOING FURTHER" not in p
        assert d.get("more") == {"deep": "cathode plume mode"}, d
        assert "[[" not in d["answer"]
    finally:
        from research_brain import agents
        agents.unregister(fb.id)


def test_published_papers_are_looked_up_only_with_online_lookups_and_cited_ones_become_cards(server, monkeypatch):  # noqa: F811
    srv, c = server
    _lib(c)
    from research_brain import metadata, scout, finder
    monkeypatch.setattr(metadata, "enabled", lambda: True)
    found = [{"title": "Plume mode onset in hollow cathodes", "abstract": "We map plume mode onset.", "year": 2022,
              "authors": ["C. Author"], "venue": "J. Prop.", "doi": "10.9/plume", "arxiv": "", "url": "https://doi.org/10.9/plume"}]
    monkeypatch.setattr(scout, "search_openalex", lambda q, since, limit=25: list(found))
    monkeypatch.setattr(scout, "search_arxiv", lambda q, since, limit=25: [])
    asked = []

    def cards(store, q, text, **kw):
        asked.append((q, text))
        return {"search": "s1", "items": [{"id": "i1", "title": "Plume mode onset in hollow cathodes", "why": "x"}]}
    monkeypatch.setattr(finder, "from_answer", cards)
    fb = _use(srv, FakeBackend(script=[
        "Let me look.\n[[papers: hollow cathode plume mode onset]]",
        "Onset is mapped in [Author 2022](https://doi.org/10.9/plume).",
    ]))
    try:
        d = _post(c, "/api/chat/stream", "Has anyone mapped plume mode onset?")
        assert "[[papers:" in fb.prompts[-1]  # offered now that lookups are on
        assert d["more"] == {"papers": ["hollow cathode plume mode onset"]}, d
        d = _post(c, "/api/chat/stream", "Has anyone mapped plume mode onset?", paper_searches=["hollow cathode plume mode onset"])
        p = fb.prompts[-1]
        assert "PUBLISHED PAPERS YOU LOOKED UP ON “hollow cathode plume mode onset”" in p
        assert "Plume mode onset in hollow cathodes" in p and "https://doi.org/10.9/plume" in p
        # the papers its answer cites become cards with Open and Add to library
        assert asked and asked[-1][0] == "Has anyone mapped plume mode onset?"
        assert d["papers"]["items"][0]["title"] == "Plume mode onset in hollow cathodes"
    finally:
        from research_brain import agents
        agents.unregister(fb.id)


def test_general_chat_may_ask_for_the_web_only_when_settings_allow_it(server):  # noqa: F811
    srv, c = server
    _lib(c)
    fb = _use(srv, FakeBackend(script=["Let me check.\n[[web: latest Hall thruster news]]"] * 2))
    try:
        c.put("/api/privacy/settings", json={"web_search": False})
        d = _post(c, "/api/general/stream", "Any news on Hall thrusters?", web=False)
        assert "[[web:" not in fb.prompts[-1] and "more" not in d
        # allowed, but web search runs through Claude Code only: this fake agent isn't Claude, so it isn't offered
        c.put("/api/privacy/settings", json={"web_search": True})
        d = _post(c, "/api/general/stream", "Any news on Hall thrusters?", web=False)
        assert "[[web:" not in fb.prompts[-1] and "more" not in d
    finally:
        c.put("/api/privacy/settings", json={"web_search": False})
        from research_brain import agents
        agents.unregister(fb.id)


def test_web_requests_pass_through_for_claude_and_the_instruction_lists_only_open_ways():
    from research_brain import libctx
    from research_brain import server as S
    assert S._more_wanted("x [[web: news]]", False, web_ok=True) == {"web": "news"}
    assert S._more_wanted("x [[web: news]]", False, web_ok=False) == {}
    assert S._more_wanted("x [[web: news]] [[deep research: y]]", True, web_ok=True) == {"deep": "y"}
    t = libctx.more_instruction(papers=True, web=True)
    assert "[[papers:" in t and "[[web:" in t and "[[deep research:" in t and "Never ask for more just to be thorough" in t
    assert libctx.strip("a\n[[web: x]]\n[[deep research: y]]\nb") == "a\n\nb"
