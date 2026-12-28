"""Interactive pages (```page blocks, static/pages.js; app/pages_api.py): the sealed frame's own policy, the
server refusing what a sandboxed page could send, the format going to every AI agent, and a page that
doesn't run being fixed by whichever agent is connected (here a non-Claude one).

Run:  python -m pytest -q tests/test_pages.py
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
from rb_app import load_server  # noqa: E402
from test_agents import FakeBackend, data_dir  # noqa: E402,F401  (data_dir: the fixture)


@pytest.fixture()
def server(tmp_path, monkeypatch, data_dir):  # noqa: F811
    srv = load_server(monkeypatch, tmp_path, fake_claude=False, RB_MEMORY_WATCH="0", RB_WATCH="0")
    from fastapi.testclient import TestClient
    with TestClient(srv.app) as c:
        yield srv, c


def test_the_frame_has_its_own_sealed_policy(server):
    _srv, c = server
    r = c.get("/pageframe")
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/html")
    csp = r.headers["content-security-policy"]
    # its own policy, not the app's: no network of any kind, scripts only inline, sandboxed even when opened directly
    for d in ("default-src 'none'", "script-src 'unsafe-inline'", "connect-src 'none'", "frame-src 'none'",
              "form-action 'none'", "object-src 'none'", "base-uri 'none'", "frame-ancestors 'self'", "sandbox allow-scripts"):
        assert d in csp, d
    assert "'self'" not in csp.replace("frame-ancestors 'self'", "")  # it can't load anything from the app
    assert "img-src data: blob:" in csp and "font-src data:" in csp
    assert r.headers.get("cache-control") == "no-store"
    # the shell's script isn't cut short by the reporter's own </script> (it's escaped inside the string)
    body = r.text
    assert body.count("</script>") == 1 and "<\\/script>" in body
    # the app's own pages keep the app's policy (nothing loosened there)
    app_csp = c.get("/").headers["content-security-policy"]
    assert "'unsafe-inline'" not in app_csp.split("script-src", 1)[1].split(";", 1)[0]
    assert "frame-src 'self' blob:" in app_csp


def test_requests_from_a_sandboxed_page_are_refused(server):
    """A page runs with an opaque origin: its requests carry Origin: null, which the server refuses (a third lock
    besides the sandbox and connect-src 'none')."""
    _srv, c = server
    assert c.post("/api/notes", json={"type": "note", "title": "x"}, headers={"Origin": "null"}).status_code == 403
    assert c.get("/api/notes", headers={"Origin": "null"}).status_code == 403


def test_every_agent_is_told_about_pages(server):
    srv, _c = server
    from research_brain import formats
    f = formats.get("page")
    assert f and "inline" in f["how"] and "network" in f["how"]
    p = formats.prompt()
    assert "```page" in p and "<script>" in p
    # capable models get the full brief (the page kit, a design brief, an example); small local models a shorter,
    # spec-first version, so a modest model still produces a polished page
    rich, lite = formats.prompt("rich"), formats.prompt("lite")
    assert "rb-slider" in rich and "COMPUTE THE REAL THING" in rich and "JSON page spec" in rich
    assert "JSON page spec" in lite and "COMPUTE THE REAL THING" not in lite and len(lite) < len(rich)
    # the chat's instructions carry it for every backend (not only Claude)
    from types import SimpleNamespace
    making = SimpleNamespace(voice=False, question="Make an interactive page", make="page", history=[])
    assert "```page" in srv._extras(making)
    assert "```page" not in srv._extras(SimpleNamespace(voice=True))  # spoken answers draw nothing
    # a plain question gets no drawing rules at all (app/intent.py wants_formats)
    assert "```page" not in srv._extras(SimpleNamespace(voice=False, question="Why?", make="", history=[]))


def test_a_broken_page_is_fixed_by_any_agent(server):
    """POST /api/blocks/repair with a page that threw: the connected agent (a non-Claude one here) gets the page,
    the error and what a page must be, and its corrected block comes back without the fence."""
    srv, c = server
    from research_brain import agents
    fixed = "<!doctype html><html><body><p id=ok>fixed</p></body></html>"
    fb = FakeBackend("local-fake", script=[f"Here you go:\n```page\n{fixed}\n```\n"])
    agents.register(fb)
    try:
        assert c.put("/api/agents/active", json={"id": "local-fake"}).status_code == 200
        broken = "<!doctype html><html><body><script>undefinedFn()</script></body></html>"
        r = c.post("/api/blocks/repair", json={"lang": "page", "src": broken,
                                                "error": "ReferenceError: undefinedFn is not defined (line 1)"})
        assert r.status_code == 200 and r.json()["src"] == fixed
        prompt, _system = fb.prompts[-1]
        assert "undefinedFn is not defined" in prompt and broken in prompt
        assert "```page" in prompt and "network" in prompt  # the rules for a page went with it
        # nothing to fix is refused; an unknown language is still answered (the agent fixes what it can)
        assert c.post("/api/blocks/repair", json={"lang": "page", "src": "  "}).status_code == 400
    finally:
        agents.unregister("local-fake")


def test_maths_in_a_page_is_typeset_and_the_guidance_says_so():
    """KaTeX comes with the page kit now (static/pages.js hands it to the frame), so $...$ in a page is typeset."""
    from research_brain import formats
    for tier in ("rich", "lite"):
        how = formats.get("page")["tiers"][tier]["how"]
        assert "$" in how and "—" not in how and "–" not in how
    assert "typeset" in formats.get("page")["tiers"]["rich"]["how"]


def test_small_local_models_get_the_short_spec_first_guidance(server):
    """app/server.py _extras picks the guidance from the connected agent: a model on this computer (local-server)
    gets "lite" (page specs, short), a hosted one the full brief; the repair request follows the same tier."""
    srv, _c = server
    from types import SimpleNamespace
    from research_brain import formats
    assert formats.tier_for(SimpleNamespace(kind="local-server")) == "lite"
    assert formats.tier_for(SimpleNamespace(kind="cli")) == "rich" and formats.tier_for(None) == "rich"
    making = SimpleNamespace(voice=False, question="Make an interactive page", make="page", history=[])
    srv._ai_agent = lambda: SimpleNamespace(kind="local-server", id="ollama")
    lite = srv._extras(making)
    srv._ai_agent = lambda: SimpleNamespace(kind="cli", id="claude")
    rich = srv._extras(making)
    assert "COMPUTE THE REAL THING" in rich and "COMPUTE THE REAL THING" not in lite and "JSON page spec" in lite
    assert "JSON page spec" in formats.repair_instruction("page", "lite")


def test_katex_reaches_the_sealed_frame_with_its_fonts_inside(server):
    """The frame loads no fonts (font-src data: only), so the stylesheet handed to it has them inline."""
    _srv, c = server
    r = c.get("/api/pagekit/katex.css")
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/css")
    assert "url(fonts/" not in r.text and r.text.count("data:font/woff2;base64,") == 20


def test_the_brief_asks_for_a_real_model_and_names_the_kit_parts_for_one():
    """What every capable AI is told about a page: compute the real thing, speak to the user's own project, say
    what the page is and is not, put the boundary conditions and units on the visual, show the diagnostics with a
    state colour, and use the library's content. The kit parts that make that short to write are named, the example
    is a small running model that uses them, and the kit really has each one."""
    from research_brain import formats
    rich = formats.get("page")["tiers"]["rich"]
    how, example = rich["how"], rich["example"]
    for said in ("COMPUTE THE REAL THING", "coarse enough to step live", "what the page is and is not",
                 "boundary conditions", "diagnostics", "valid range", "Play, Reset and One step",
                 "USE THE USER'S MATERIAL", "library text"):
        assert said in how, said
    kit = (Path(__file__).parents[1] / "static" / "pagekit" / "kit.js").read_text(encoding="utf-8")
    css = (Path(__file__).parents[1] / "static" / "pagekit" / "kit.css").read_text(encoding="utf-8")
    for part, made in (("rb-select", "define('rb-select'"), ("rb-transport", "define('rb-transport'"),
                       ("rb.run(", "rb.run = function"), ("rb.field(", "rb.field = function"),
                       ("rb.grid(", "rb.grid = function"), ("rb-stat", "define('rb-stat'")):
        assert part in how and made in kit, part
    for cls in (".controls", ".stats"):
        assert cls in how and f":where({cls})" in css, cls
    for m in ("inferno", "viridis", "magma", "plasma", "diverging"):
        assert m in how and f"    {m}: '" in kit, m
    for used in ("rb.run(", "rb.field(", "rb.grid(", "<rb-transport>", "<rb-select", 'class="controls"', 'class="stats"',
                 ' ok="', "resets", "autoplay"):
        assert used in example, used
    assert "rb.on(" not in example and "Debye" not in example  # a running model, not a formula calculator
    # every chat request that makes something carries the brief: it stays within a known size
    # (8200 until 2026-12-14, the owner: pages are "not claude artifact level and it should be". The brief capped a
    # page at one visual, no styling and 60 to 120 lines; it now asks for a live picture of the system itself, tied to
    # a chart, presets, a sentence that follows the state, and design, which took 550 characters more)
    assert len(how) + len(example) < 8900, len(how) + len(example)
    for said in ("A PICTURE OF THE SYSTEM ITSELF", "a calculator, not an explanation", "named presets",
                 "words that change with the state", "never hand-built inputs"):
        assert said in how, said
    assert "ONE SCREEN, WRITTEN FAST" not in how and "60 to 120 lines" not in how
    # (20500 until 2026-12-14; 21500 until 2026-12-18: Expressive style guide, SVG_RICH and visual-first SLIDES_RICH
    # added ~500 chars; in practice _format_extras scopes formats.prompt(tier, only=only) per turn)
    assert len(formats.prompt("rich")) < 22500
    scoped = formats.prompt("rich", only=("page", "explore"))
    assert "```page" in scoped and "```explore" in scoped
    assert "```slides" not in scoped and "```chart" not in scoped
    assert "ARTIFACT CRAFT & GROUNDING" in scoped and "Canvas 2D" in scoped
    assert len(scoped) < len(formats.prompt("rich")) * 0.6
    for text in (how, example, formats.get("page")["tiers"]["lite"]["how"]):
        assert "\u2014" not in text and "\u2013" not in text
    # small local models keep the short, spec-first guidance, untouched by the model brief
    lite = formats.get("page")["tiers"]["lite"]
    assert "rb.run" not in lite["how"] and "JSON page spec" in lite["how"] and lite["example"].lstrip().startswith("{")


def test_pages_use_the_internet_only_when_the_owner_switched_it_on(server, monkeypatch):
    """The owner, 2026-12-15: a setting to "have full features, and assume the same risk". Off (the default), nothing
    changes: the frame is sealed even when asked for the open one. On, the frame may load over https only; it is still
    an opaque, scripts-only sandbox that cannot load from the app or this computer; and the AI is told it may."""
    from research_brain import formats, pages_api
    srv, c = server
    assert c.get("/api/pages/settings").json() == {"internet": False}
    for url in ("/pageframe", "/pageframe?net=1"):
        assert c.get(url).headers["content-security-policy"] == pages_api.PAGE_CSP, url
    body = type("B", (), {"question": "Make me an interactive page about drift tubes", "make": "page", "history": None})()
    assert "MAY USE THE INTERNET" not in srv._extras(body)

    assert c.put("/api/pages/settings", json={"internet": True}).json() == {"internet": True}
    assert c.get("/pageframe").headers["content-security-policy"] == pages_api.PAGE_CSP  # only a page that asks
    csp = c.get("/pageframe?net=1").headers["content-security-policy"]
    assert csp == pages_api.NET_CSP
    parts = dict(p.strip().split(" ", 1) for p in csp.split(";"))
    assert parts["connect-src"] == "https:" and "https:" in parts["script-src"]
    # still its own sealed document: nothing from the app, this computer or the local network (http), no frames, no forms
    assert "http:" not in csp and "'self'" not in csp.replace("frame-ancestors 'self'", "") and "*" not in csp
    assert "127.0.0.1" not in csp and "localhost" not in csp and "ws" not in parts["connect-src"]
    for d in ("default-src 'none'", "frame-src 'none'", "form-action 'none'", "object-src 'none'", "base-uri 'none'",
              "frame-ancestors 'self'", "sandbox allow-scripts"):
        assert d in csp, d
    assert pages_api.net_allowed() is True and "MAY USE THE INTERNET" in srv._extras(body)
    body.question, body.make = "Draw me a chart of the drift velocity", "chart"
    chart_extras = srv._extras(body)
    assert "MAY USE THE INTERNET" in chart_extras and "```page" in chart_extras  # figures/charts also unlock full libraries
    body.question, body.make = "Draw a diagram of the plasma thruster", "diagram"
    diag_extras = srv._extras(body)
    assert "MAY USE THE INTERNET" in diag_extras and "```page" in diag_extras
    body.question, body.make = "Make me an interactive page about drift tubes", "page"
    assert "MAY USE THE INTERNET" not in formats.prompt("rich")  # never in the rules everyone gets

    # Offline stops these pages too; the choice itself is kept for when Offline goes off again
    with monkeypatch.context() as m:
        m.setenv("RB_OFFLINE", "1")
        assert c.get("/pageframe?net=1").headers["content-security-policy"] == pages_api.PAGE_CSP
        assert "MAY USE THE INTERNET" not in srv._extras(body)
        assert c.get("/api/pages/settings").json() == {"internet": True}
    assert c.get("/pageframe?net=1").headers["content-security-policy"] == pages_api.NET_CSP

    assert c.put("/api/pages/settings", json={"internet": False}).json() == {"internet": False}
    assert c.get("/pageframe?net=1").headers["content-security-policy"] == pages_api.PAGE_CSP
    assert "MAY USE THE INTERNET" not in srv._extras(body)
