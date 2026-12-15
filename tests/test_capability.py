"""What each AI model can do here, and the briefs chosen from it (app/capability.py, app/capability_api.py,
app/formats.py tier_for).

The check sends a few fixed, made-up requests through the AI's own path and scores the answers with plain rules.
A finished check decides the brief per model: the full one only when the model followed the exact shape, wrote
data that parses with the right numbers and kept the start of a long text; the full page brief only when it also
wrote a page with the kit. No check, a check that could not run, or a part that failed: the safe choice.

No real model: a stand-in Ollama server (tests/capability_standin.py) and scripted backends.

Run:  python -m pytest -q tests/test_capability.py
"""
from __future__ import annotations

import json
import re
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

from capability_standin import GOOD_BRIEF, GOOD_PAGE, WEAK_BRIEF, WEAK_PAGE, standin  # noqa: E402
from rb_app import add_paper, load_server  # noqa: E402

# What three real models answered to the check's requests on 2026-12-09 (Claude Code with Opus, and Ollama's
# qwen2.5-coder:14b and llama3.1:8b on a Mac), kept word for word: the scoring is held to them.
CLAUDE_OPUS_BRIEF = 'Result: Day 4 had the highest reading, at 20. [[s1]]\n```chart\n{"title": "Sensor Readings", "x": [1, 2, 3, 4], "y": [12, 15, 9, 20], "total": 56}\n```\nEND'
CLAUDE_OPUS_PAGE = '```page\n<!DOCTYPE html>\n<html>\n<head>\n<meta charset="utf-8">\n<title>Square and Box</title>\n</head>\n<body>\n<rb-slider name="L" label="Side" min="1" max="10" value="2" unit="m"></rb-slider>\n<rb-slider name="H" label="Height" min="1" max="5" value="1" unit="m"></rb-slider>\n<rb-stat id="area" label="Area" unit="m2"></rb-stat>\n<rb-stat id="volume" label="Volume" unit="m3"></rb-stat>\n<script>\nrb.on(p => {\n  const area = p.L * p.L;\n  rb.set(\'area\', area);\n  rb.set(\'volume\', area * p.H);\n});\n</script>\n</body>\n</html>\n```'
QWEN_14B_BRIEF = 'Result: Day 4 had the highest reading. [[s1]]\n```chart\n{\n  "title": "Sensor Readings Over Four Days",\n  "x": [1, 2, 3, 4],\n  "y": [12, 15, 9, 20],\n  "total": 56\n}\n```\nEND'
QWEN_14B_PAGE = '```page\n<!DOCTYPE html>\n<html lang="en">\n<head>\n    <meta charset="UTF-8">\n    <meta name="viewport" content="width=device-width, initial-scale=1.0">\n    <title>Page Kit Example</title>\n</head>\n<body>\n    <rb-slider name="L" label="Side" min="1" max="10" value="2" unit="m"></rb-slider>\n    <rb-slider name="H" label="Height" min="1" max="5" value="1" unit="m"></rb-slider>\n    <rb-stat id="area" label="Area" unit="m2"></rb-stat>\n    <rb-stat id="volume" label="Volume" unit="m3"></rb-stat>\n\n    <script>\n        rb.on(p => {\n            const side = p.L;\n            const height = p.H;\n            rb.set(\'area\', side * side);\n            rb.set(\'volume\', side * side * height);\n        });\n    </script>\n</body>\n</html>\n```'
LLAMA_8B_PAGE = '```html\n<rb-slider name="L" label="Side" min="1" max="10" value="2" unit="m"></rb-slider>\n<rb-slider name="H" label="Height" min="1" max="5" value="1" unit="m"></rb-slider>\n<rb-stat id="area" label="Area" unit="m2"></rb-stat>\n<rb-stat id="volume" label="Volume" unit="m3"></rb-stat>\n\n<script>\n  rb.on(p => {\n    const area = p.L * p.L;\n    const volume = p.L * p.L * p.H;\n    rb.set(\'area\', area);\n    rb.set(\'volume\', volume);\n  });\n</script>\n```'


@pytest.fixture()
def srv(tmp_path, monkeypatch):
    monkeypatch.setenv("RB_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.delenv("RB_AGENT", raising=False)
    server = load_server(monkeypatch, tmp_path, fake_claude=False, RB_MEMORY_WATCH="0", RB_WATCH="0")
    from research_brain import agents
    agents.forget_detection()
    return server


@pytest.fixture()
def client(srv):
    from fastapi.testclient import TestClient
    with TestClient(srv.app) as c:
        yield c


def _ollama(st, model="small-model:1b"):
    from research_brain import agents
    from research_brain.agents import ollama
    ollama.OllamaBackend._limits = {}
    agents.set_active("ollama", url=st.url, model=model)
    agents.forget_detection()
    return agents.get("ollama")


def _wait(cap, seconds=20.0):
    end = time.monotonic() + seconds
    while cap.running() and time.monotonic() < end:
        time.sleep(0.02)
    assert not cap.running(), "the check did not finish"


# ---------------------------------------------------------------- scoring
def test_the_exact_shape_is_scored_rule_by_rule():
    from research_brain import capability as c
    assert c.score_brief(GOOD_BRIEF) == {"rules": 5, "of": 5, "missed": [], "json": True}
    assert c.score_brief(GOOD_BRIEF.replace("[[s1]]", "[[s1]].")) ["rules"] == 5      # a full stop after the marker is fine
    weak = c.score_brief(WEAK_BRIEF)                # chatter before and after, the block called json
    assert weak["json"] is True and set(weak["missed"]) == {"start", "marker", "block", "end", "only"}
    cases = {
        "start": GOOD_BRIEF.replace("Result:", "The result:"),
        "marker": GOOD_BRIEF.replace(" [[s1]]", ""),
        "block": GOOD_BRIEF.replace("```chart", "```json"),
        "end": GOOD_BRIEF.replace("\nEND", "\nEND."),
        "only": GOOD_BRIEF.replace('"total": 56}', '"total": 56, "note": "extra"}'),
    }
    for rule, text in cases.items():
        got = c.score_brief(text)
        assert rule in got["missed"] and got["rules"] < 5, (rule, got)
    # wrong day named, a wrong sum, numbers as text, no JSON at all, nothing
    assert "marker" in c.score_brief(GOOD_BRIEF.replace("Day 4", "Day 2").replace("at 20", "at 15"))["missed"]
    assert c.score_brief(GOOD_BRIEF.replace("56", "55"))["json"] is False
    assert c.score_brief(GOOD_BRIEF.replace("[12, 15, 9, 20]", '["12", "15", "9", "20"]'))["json"] is False
    assert c.score_brief("Result: day 4 [[s1]]\nEND") == {"rules": 3, "of": 5, "missed": ["block", "only"], "json": False}
    assert c.score_brief("")["rules"] == 0 and c.score_brief(None)["json"] is False


def test_the_page_is_read_for_the_kit_pieces_and_a_script_that_could_run():
    from research_brain import capability as c
    assert c.score_page(GOOD_PAGE) == {"ok": True, "missed": []}
    weak = c.score_page(WEAK_PAGE)   # plain HTML, no kit, one bracket short
    assert weak["ok"] is False and {"sliders", "tiles", "logic", "balanced"} <= set(weak["missed"])
    assert {"block", "whole"} & set(weak["missed"]) == {"block"}
    cases = {
        "block": "Here you go:\n" + GOOD_PAGE + "\nand a second block:\n```js\n1\n```",
        "sliders": GOOD_PAGE.replace('max="5"', 'max="50"'),
        "tiles": GOOD_PAGE.replace('id="volume"', 'id="vol"'),
        "script": GOOD_PAGE.replace("</body>", "<script>1</script></body>"),
        "logic": GOOD_PAGE.replace("rb.set('volume', p.L * p.L * p.H);", ""),
        "clean": GOOD_PAGE.replace("<html>", '<html><link rel="stylesheet" href="https://example.invalid/a.css">'),
        "balanced": GOOD_PAGE.replace("});\n</script>", "};\n</script>"),
    }
    for rule, text in cases.items():
        got = c.score_page(text)
        assert got["ok"] is False and rule in got["missed"], (rule, got)
    # brackets inside strings, comments and templates do not count
    assert c._balanced("const a = '(' + \"[\" + `{${b(1)}`; // )\n/* ] */ f({x: [1]});")
    assert not c._balanced("f(") and not c._balanced("f(]") and not c._balanced("}")
    assert c.score_page("")["ok"] is False
    assert "whole" in c.score_page(GOOD_PAGE.replace("<html><body>", "").replace("</body></html>", ""))["missed"]
    assert "block" in c.score_page(GOOD_PAGE.replace("```page", "```html"))["missed"]


def test_the_scoring_holds_for_what_real_models_answered():
    """Opus and a 14B coder model did everything asked; an 8B model wrote the right script but a piece of a page in
    a block with another name, which is exactly the kind of slip the full brief cannot afford."""
    from research_brain import capability as c
    assert c.score_brief(CLAUDE_OPUS_BRIEF) == {"rules": 5, "of": 5, "missed": [], "json": True}
    assert c.score_brief(QWEN_14B_BRIEF) == {"rules": 5, "of": 5, "missed": [], "json": True}
    assert c.score_page(CLAUDE_OPUS_PAGE) == {"ok": True, "missed": []}
    assert c.score_page(QWEN_14B_PAGE) == {"ok": True, "missed": []}
    assert c.score_page(LLAMA_8B_PAGE) == {"ok": False, "missed": ["block", "whole"]}


def test_the_long_text_and_the_picture():
    from research_brain import capability as c
    p = c.context_prompt()
    assert p.startswith(f"The check word is {c.NEEDLE}.") and p.count(c.NEEDLE) == 1 and 23000 < len(p) < 26000
    assert p == c.context_prompt()   # the same every time
    assert c.score_context(" kestrel-58.\n") and not c.score_context("I do not see one") and not c.score_context(None)
    kind, data = c.image_png()
    import base64
    raw = base64.b64decode(data)
    assert kind == "image/png" and raw.startswith(b"\x89PNG\r\n\x1a\n") and len(raw) < 400
    assert c.score_images("Orange.") and not c.score_images("blue")


# ---------------------------------------------------------------- the brief, from what is known and from a check
def test_unchecked_models_get_what_their_kind_always_got_and_bad_records_are_ignored(srv):
    from research_brain import agents, capability as c, formats, paths
    for b in agents.all_backends():
        t = formats.tier_for(b)
        want = "lite" if b.kind == "local-server" else "rich"
        assert t == want and t.per == {"page": want} and t.source == "known", b.id
        assert c.view(b)["source"] == "known" and c.view(b)["lines"] == [] and "Not checked yet" in c.view(b)["summary"]
    claude, ollama = agents.get("claude"), agents.get("ollama")
    good = {k: True for k in c.PARTS}
    for bad in ("x", [], {"v": c.VERSION}, {"v": c.VERSION + 1, "can": good}, {"v": c.VERSION, "can": "yes"}):
        paths.save_settings({c.KEY: {c.key_of(ollama): bad, c.key_of(claude): bad}})
        assert formats.tier_for(ollama) == "lite" and formats.tier_for(claude) == "rich" and c.record(ollama) is None
    paths.save_settings({c.KEY: "not a dict"})
    assert formats.tier_for(ollama) == "lite" and formats.tier_for(claude) == "rich"
    c._save(c.key_of(ollama), {"v": c.VERSION, "can": good, "at": "2026-12-09T10:00:00"})   # saving over a broken value
    assert formats.tier_for(ollama) == "rich" and list(paths.load_settings()[c.KEY]) == [c.key_of(ollama)]
    c.forget(ollama)
    assert formats.tier_for(None) == "rich" and formats.tier_for(object()) == "rich"


@pytest.mark.parametrize("can, tier, page", [
    ({"brief": True, "json": True, "page": True, "context": True, "images": False}, "rich", "rich"),
    ({"brief": True, "json": True, "page": False, "context": True, "images": True}, "rich", "lite"),
    ({"brief": True, "json": True, "page": None, "context": True, "images": True}, "rich", "lite"),
    ({"brief": False, "json": True, "page": True, "context": True, "images": True}, "lite", "lite"),
    ({"brief": True, "json": False, "page": True, "context": True, "images": True}, "lite", "lite"),
    ({"brief": True, "json": True, "page": True, "context": False, "images": True}, "lite", "lite"),
    ({"brief": True, "json": True, "page": True, "context": None, "images": True}, "lite", "lite"),
    ({}, "lite", "lite"),
])
def test_a_finished_check_decides_for_a_local_model_and_for_a_hosted_one_alike(srv, monkeypatch, can, tier, page):
    """The same record gives the same brief whether the model runs here or at a provider: the full one only with
    brief, json and context all passed, the full page brief only with the page on top; anything missing or not
    checked counts as "cannot"."""
    from research_brain import agents, capability as c, formats, paths
    rec = {"v": c.VERSION, "can": can, "at": "2026-12-09T10:00:00"}
    paths.save_settings({c.KEY: {c.key_of(agents.get(bid)): rec for bid in ("ollama", "claude")}})
    for bid in ("ollama", "claude"):
        b = agents.get(bid)
        want = "lite" if bid == "ollama" else page       # a model on this computer keeps the page the app builds
        t = formats.tier_for(b)
        assert (str(t), t.per["page"], t.source) == (tier, want, "check"), (bid, can)
        v = c.view(b)
        assert (v["tier"], v["page"], v["source"]) == (tier, want, "check") and len(v["lines"]) == 5
    monkeypatch.setattr(c, "LOCAL_WRITES_PAGES", True)   # the switch for when that has been tried
    assert formats.tier_for(agents.get("ollama")).per["page"] == page


def test_the_page_brief_follows_its_own_part_of_the_check(srv):
    """A model that follows instructions but did not write a working page gets the full brief for charts, diagrams
    and slides and the JSON page spec for pages: in the formats text, the hint, and a repair."""
    from research_brain import agents, capability as c, formats, intent, paths
    b = agents.get("claude")
    rich_page = formats.get("page")["tiers"]["rich"]["how"][:80]
    lite_page = formats.get("page")["tiers"]["lite"]["how"][:80]
    rich_chart = formats.get("chart")["tiers"]["rich"]["how"][:80]
    lite_chart = formats.get("chart")["tiers"]["lite"]["how"][:80]

    def tier_with(page):
        can = {"brief": True, "json": True, "context": True, "page": page, "images": False}
        paths.save_settings({c.KEY: {c.key_of(b): {"v": c.VERSION, "can": can}}})
        return formats.tier_for(b)
    t = tier_with(False)
    text = formats.prompt(t)
    assert lite_page in text and rich_page not in text and rich_chart in text and lite_chart not in text
    assert lite_page in formats.repair_instruction("page", t) and rich_chart in formats.repair_instruction("chart", t)
    assert "FORMAT FOR THIS ANSWER" in intent.hint("make an interactive page of the Debye length", t)       # the short hint
    assert "FORMAT FOR THIS ANSWER" not in intent.hint("make a chart of the Debye length against density", t)
    t = tier_with(True)
    text = formats.prompt(t)
    assert rich_page in text and rich_chart in text and lite_page not in text
    assert formats.prompt("lite") == formats.prompt(c.Tier("lite")) and formats.prompt("rich") == formats.prompt(c.Tier("rich"))
    paths.save_settings({c.KEY: None})
    assert formats.prompt(formats.tier_for(b)) == formats.prompt("rich")      # unchecked: as before
    assert formats.prompt(formats.tier_for(agents.get("ollama"))) == formats.prompt("lite")


def test_memory_and_make_level_stay_tied_to_running_on_this_computer(srv, monkeypatch):
    """A local model that earned the full brief still does not write to memory unless that was turned on, and its
    makes stay quick (it reads slowly); a hosted model that failed the check keeps its memory rule."""
    from research_brain import agents, capability as c, formats, paths
    b = agents.get("ollama")
    paths.save_settings({"agent": "ollama", c.KEY: {c.key_of(b): {"v": c.VERSION, "can": {k: True for k in c.PARTS}}}})
    assert formats.tier_for(b) == "rich" and formats.known_tier(b) == "lite"
    monkeypatch.setattr(srv.memory, "about", lambda: {"on": True})
    assert srv._remember_allowed() is False
    paths.save_settings({"memory_local_models": True})
    assert srv._remember_allowed() is True
    paths.save_settings({"memory_local_models": None})
    from types import SimpleNamespace
    body = SimpleNamespace(question="make slides about the papers on plasma sheaths in my library", history=[], mode="", make="slides")
    got = srv._make_level(body, "library") if hasattr(srv, "_make_level") else None
    if got is not None:
        assert (got["level"], got["rule"]) == ("quick", "small model")


# ---------------------------------------------------------------- the check itself, against a stand-in server
def test_a_capable_local_model_earns_the_full_brief_and_a_weak_one_keeps_the_short_one(srv):
    from research_brain import capability as c, formats
    with standin("good") as st:
        b = _ollama(st)
        assert formats.tier_for(b) == "lite"                       # before any check
        rec = c.check(b)
        assert rec["can"] == {"brief": True, "json": True, "page": True, "context": True, "images": True}
        assert rec["requests"] == 4 and rec["model"] == "small-model:1b" and rec["errors"] == {}
        t = formats.tier_for(b)
        assert (str(t), t.per["page"], t.source) == ("rich", "lite", "check")
        assert c.view(b)["summary"].startswith("So it gets the app's full instructions for answers, charts, diagrams and slides.")
        assert "still built by the app" in next(l["text"] for l in c.view(b)["lines"] if l["key"] == "page")
        # exactly the fixed requests went out: no tools, nothing but the constants
        sent = [m["content"] for body in st.seen for m in body["messages"]]
        assert [body["messages"][-1]["content"] for body in st.seen] == [c.BRIEF_PROMPT, c.PAGE_PROMPT, c.context_prompt(), c.IMAGE_PROMPT]
        assert set(sent) == {c.SYSTEM, c.BRIEF_PROMPT, c.PAGE_PROMPT, c.context_prompt(), c.IMAGE_PROMPT}
        assert all("tools" not in body and "functions" not in body and "format" not in body for body in st.seen)
        assert [bool(body["messages"][-1].get("images")) for body in st.seen] == [False, False, False, True]
        assert st.seen[-1]["messages"][-1]["images"] == [c.image_png()[1]]

        st.mode, st.seen[:] = "weak", []
        rec = c.check(b)
        assert rec["can"] == {"brief": False, "json": True, "page": False, "context": True, "images": False}
        assert rec["detail"]["brief"]["rules"] == 0 and "balanced" in rec["detail"]["page"]["missed"]
        t = formats.tier_for(b)
        assert (str(t), t.per["page"]) == ("lite", "lite")
        lines = {l["key"]: l for l in c.view(b)["lines"]}
        assert lines["brief"]["ok"] is False and "0 of 5 rules" in lines["brief"]["text"]
        assert lines["page"]["ok"] is False and "the app builds it" in lines["page"]["text"]
        assert lines["json"]["ok"] is True and lines["context"]["ok"] is True

        st.mode = "cut"   # everything right, but the server loses the start of a long prompt
        rec = c.check(b)
        assert rec["can"]["context"] is False and rec["can"]["brief"] is True and rec["can"]["page"] is True
        assert formats.tier_for(b) == "lite" and "Lost the start of a long request" in json.dumps(c.view(b)["lines"])


def test_facts_that_cost_nothing_replace_a_request(srv):
    """A server that says its model takes no pictures is not shown one; one that says it does, is."""
    from research_brain import capability as c
    with standin("good") as st:
        st.vision = False
        b = _ollama(st)
        assert c.facts(b) == {"kind": "local-server", "vision": False, "size": "1.0B", "window": 16384, "model_limit": 32768}
        rec = c.check(b)
        assert rec["requests"] == 3 and rec["can"]["images"] is False and len(st.seen) == 3
        assert not any(body["messages"][-1].get("images") for body in st.seen)
        st.vision, st.seen[:] = True, []
        rec = c.check(b)
        assert rec["requests"] == 4 and rec["can"]["images"] is True


def test_the_record_is_per_model_and_per_address(srv):
    from research_brain import agents, capability as c, formats
    with standin("good") as st:
        st.models = ["small-model:1b", "other-model:7b"]
        b = _ollama(st)
        c.check(b)
        assert formats.tier_for(b) == "rich"
        agents.set_active("ollama", model="other-model:7b")          # another model: nothing is known of it
        assert formats.tier_for(b) == "lite" and c.record(b) is None and c.view(b)["source"] == "known"
        agents.set_active("ollama", model="small-model:1b")
        assert formats.tier_for(b) == "rich"
        with standin("weak") as other:                               # the same name at another address
            agents.set_active("ollama", url=other.url)
            assert formats.tier_for(b) == "lite" and c.record(b) is None
        c.forget(b)
        agents.set_active("ollama", url=st.url)
        assert formats.tier_for(b) == "rich"
        c.forget(b)
        assert formats.tier_for(b) == "lite"


def test_a_check_that_cannot_run_changes_nothing_and_says_why(srv):
    from research_brain import agents, capability as c, formats
    with standin("good") as st:
        b = _ollama(st)
        c.check(b)
        before = c.record(b)
    # the server is gone now
    with pytest.raises(c.CheckError) as e:
        c.check(b)
    assert "reach" in str(e.value) or "running" in str(e.value)
    assert c.record(b) == before and formats.tier_for(b) == "rich"
    assert c.start(b) is True
    _wait(c)
    v = c.view(b)
    assert v["error"] and v["checked"] == before["at"] and v["tier"] == "rich"


def test_a_model_that_reaches_for_a_tool_is_stopped_and_counts_as_cannot(srv):
    from research_brain import capability as c, formats
    with standin("tool") as st:
        b = _ollama(st)
        rec = c.check(b)
        assert rec["can"]["brief"] is False and rec["can"]["json"] is False and rec["can"]["page"] is False
        assert "tool" in rec["errors"]["brief"] and formats.tier_for(b) == "lite"


def test_a_later_request_that_fails_leaves_that_part_unchecked_and_the_brief_short(srv):
    from research_brain import agents, capability as c, formats
    from research_brain.agents.base import AgentError, Backend, Detection

    class Flaky(Backend):
        id, name, kind = "flaky", "Flaky", "cli"

        def __init__(self):
            self.n = 0

        def detect(self):
            return Detection(True, signed_in=True)

        def ask(self, prompt, *, system="", timeout=180):
            self.n += 1
            if self.n == 1:
                return GOOD_BRIEF
            if self.n == 2:
                return GOOD_PAGE
            raise AgentError("The plan's limit was reached.")
    b = agents.register(Flaky())
    try:
        assert formats.tier_for(b) == "rich"                       # an agent CLI nobody checked
        rec = c.check(b)
        assert rec["can"] == {"brief": True, "json": True, "page": True, "context": None, "images": False}
        assert rec["errors"] == {"context": "The plan's limit was reached."} and rec["requests"] == 3
        assert formats.tier_for(b) == "lite"
        line = next(l for l in c.view(b)["lines"] if l["key"] == "context")
        assert line["ok"] is None and "not checked: The plan's limit was reached." in line["text"]
    finally:
        agents.unregister("flaky")


def test_the_requests_go_the_way_every_request_goes(srv, monkeypatch):
    """Through the backend's own calls, after the privacy check and the send log (purpose "model check"); an AI that
    takes an effort is asked at "medium", like every job of the app; a refusal by the privacy check stops the check before anything is sent."""
    from research_brain import agents, capability as c, privacy
    from research_brain.agents.base import Backend, Detection
    calls = []

    class Effort(Backend):
        id, name, kind, takes_effort, reads_images = "effort", "Effort", "cli", True, True

        def detect(self):
            return Detection(True, signed_in=True)

        def ask_parts(self, instruction, context="", system="", effort=None):
            calls.append(("ask_parts", instruction, context, system, effort))
            return {c.BRIEF_PROMPT: GOOD_BRIEF, c.PAGE_PROMPT: GOOD_PAGE}.get(context, c.NEEDLE)

        def ask_images(self, prompt, images, *, system="", timeout=300):
            calls.append(("ask_images", prompt, images, system))
            return "orange"
    b = agents.register(Effort())
    logged = []
    real = privacy.check_send

    def spy(agent, purpose, parts, **kw):
        logged.append((purpose, list(parts)))
        return real(agent, purpose, parts, **kw)
    monkeypatch.setattr(privacy, "check_send", spy)
    try:
        rec = c.check(b)
        assert all(rec["can"].values()) and rec["requests"] == 4
        assert [x[0] for x in calls] == ["ask_parts", "ask_parts", "ask_parts", "ask_images"]
        assert all(x[1] == "Follow the request on stdin." and x[3] == c.SYSTEM and x[4] == "medium" for x in calls[:3])
        assert [x[2] for x in calls[:3]] == [c.BRIEF_PROMPT, c.PAGE_PROMPT, c.context_prompt()]
        assert calls[3][1:] == ("ask_images", c.IMAGE_PROMPT, [c.image_png()], c.SYSTEM)[1:]
        named = [parts for purpose, parts in logged if purpose == "model check"]
        assert named == [[c.BRIEF_PROMPT], [c.PAGE_PROMPT], [c.context_prompt()], [c.IMAGE_PROMPT]]

        def refuse(agent, purpose, parts, **kw):
            raise privacy.PrivacyError("Refused.")
        monkeypatch.setattr(privacy, "check_send", refuse)
        calls.clear()
        with pytest.raises(c.CheckError):
            c.check(b)
        assert calls == []
    finally:
        agents.unregister("effort")


def test_a_check_that_ends_while_settings_asks_is_never_shown_as_not_checked(srv, client, monkeypatch):
    """Settings asks until the check is over. A check that ended between the two things one answer is made of (what
    is known of the model, whether a check is running) gave "not running" with what was known before the check: the
    page stopped asking and showed the model as not checked (the Windows build: 'known' where 'check' was expected).
    Here the check ends exactly there: the answer says it is running still (the page asks again), or it is the
    result, never neither."""
    from research_brain import capability as c
    with standin("good") as st:
        b = _ollama(st)
        key = c.key_of(b)
        real = c.tier

        def tier_then_the_check_ends(x):
            t = real(x)
            if c._run:
                c._save(key, {"v": c.VERSION, "agent": "ollama", "model": "small-model:1b", "at": "2026-12-10T00:00:00",
                              "can": {k: True for k in c.PARTS}, "detail": {}, "errors": {}, "requests": 4, "seconds": 1.0})
                c._run.clear()
            return t
        monkeypatch.setattr(c, "tier", tier_then_the_check_ends)
        c._run.update({"id": "ollama", "key": key, "step": 3, "of": 4, "label": "Reading a long request", "since": time.time()})
        try:
            v = client.get("/api/agents/capability", params={"id": "ollama"}).json()
        finally:
            c._run.clear()
        assert v["running"] or v["source"] == "check", v
        v = client.get("/api/agents/capability", params={"id": "ollama"}).json()   # the page asks again: the result
        assert v["running"] is None and v["source"] == "check" and v["requests"] == 4


# ---------------------------------------------------------------- the routes
def test_settings_can_read_what_a_model_can_do_and_start_a_check(srv, client):
    from research_brain import capability as c
    with standin("good") as st:
        st.delay = 0.15
        _ollama(st)
        v = client.get("/api/agents/capability", params={"id": "ollama"}).json()
        assert v["source"] == "known" and v["tier"] == "lite" and v["running"] is None and v["checked"] == ""
        assert client.get("/api/agents/capability").json()["id"] == "ollama"          # the active one
        assert client.get("/api/agents/capability", params={"id": "nope"}).status_code == 404
        assert client.post("/api/agents/capability/check", json={"id": "nope"}).status_code == 404
        r = client.post("/api/agents/capability/check", json={"id": "ollama"}).json()
        assert r["started"] is True and r["running"] and r["running"]["label"]
        again = client.post("/api/agents/capability/check", json={"id": "ollama"}).json()
        assert again["started"] is False and again["running"]                         # one at a time
        other = client.get("/api/agents/capability", params={"id": "claude"}).json()
        assert other["running"] is None and other.get("busy") is True
        seen_steps = set()
        end = time.monotonic() + 20
        while time.monotonic() < end:
            v = client.get("/api/agents/capability", params={"id": "ollama"}).json()
            if not v["running"]:
                break
            seen_steps.add(v["running"]["step"])
            time.sleep(0.03)
        assert v["source"] == "check" and v["tier"] == "rich" and v["page"] == "lite" and v["requests"] == 4
        assert len(seen_steps) >= 2 and v["can"]["page"] is True and [l["key"] for l in v["lines"]] == list(c.PARTS)
        # chosen again in Settings: it has a record, so nothing is sent
        n = len(st.seen)
        r = client.post("/api/agents/capability/check", json={"id": "ollama", "only_new": True}).json()
        assert r["started"] is False and r["running"] is None and len(st.seen) == n
    # an AI that is not ready: the button says so, the automatic check on choosing stays silent
    from research_brain import agents
    agents.forget_detection()
    assert client.post("/api/agents/capability/check", json={"id": "ollama"}).status_code == 409
    r = client.post("/api/agents/capability/check", json={"id": "ollama", "only_new": True})
    assert r.status_code == 200 and r.json()["started"] is False


def test_asking_a_question_never_starts_a_check_and_sends_no_check_request(srv, client):
    from research_brain import capability as c
    with standin("good") as st:
        _ollama(st)
        add_paper(client, "Debye shielding in plasmas", "Charges in a plasma are shielded over a Debye length.")
        r = client.post("/api/chat", json={"question": "What shields charges?", "history": []})
        assert r.status_code == 200 and st.seen, r.text
        r = client.post("/api/chat", json={"question": "Make an interactive page of the Debye length", "history": [], "make": "page"})
        assert r.status_code == 200, r.text
        assert c.running() == {} and c.record(c_agent()) is None
        sent = json.dumps(st.seen)
        assert c.NEEDLE not in sent and "made-up sensor" not in sent and "page kit" not in sent


def c_agent():
    from research_brain import agents
    return agents.get("ollama")


def test_only_the_settings_route_starts_a_check_and_the_check_builds_no_request_of_its_own():
    app_dir = ROOT / "src" / "research_brain"
    starters = sorted(f.name for f in app_dir.rglob("*.py")
                      if re.search(r"capability\.(start|check)\(", f.read_text(encoding="utf-8")))
    assert starters == ["capability_api.py"], starters
    src = (app_dir / "capability.py").read_text(encoding="utf-8")
    for word in ("subprocess", "urllib", "socket", "claude_cli", "policy", "--tools", "allowedTools", "mcp"):
        assert word not in src, word
    assert '"tools"' not in src and "store." not in src and "chunks" not in src     # no tools field, no library
    users = sorted(f.name for f in (ROOT / "static").rglob("*.js") if "/api/agents/capability" in f.read_text(encoding="utf-8"))
    assert set(users) <= {"capability.js", "makepicker.js"}, users
    assert "capability/check" not in (ROOT / "static" / "makepicker.js").read_text(encoding="utf-8")  # the Make menu only reads


def test_no_pictures_that_was_never_asked_is_unknown_once_the_adapter_can_show_one(tmp_path, monkeypatch):
    """A record made while the adapter could hand its AI no picture says "does not read pictures" without the
    model ever having been shown one. Once the adapter can (Antigravity, through its ACP server), that is not
    known any more, so the Make menu stops saying it; a "no" the model itself gave to a picture stays."""
    from research_brain import capability, paths
    monkeypatch.setenv("RB_DATA_DIR", str(tmp_path / "data"))

    class B:
        id, name, kind, reads_images = "antigravity", "Antigravity CLI", "cli", True
    b = B()
    can = {"brief": True, "json": True, "page": True, "context": True, "images": False}
    old = {"v": capability.VERSION, "agent": "antigravity", "model": "", "at": "2026-12-10T10:00:00", "can": can,
           "facts": {"kind": "cli", "vision": False}}
    paths.save_settings({capability.KEY: {capability.key_of(b): old}})
    assert capability.record(b)["can"]["images"] is None
    assert capability.record(b)["can"]["page"] is True
    asked = {**old, "facts": {"kind": "cli"}}   # shown a picture and got it wrong: the model's own answer
    paths.save_settings({capability.KEY: {capability.key_of(b): asked}})
    assert capability.record(b)["can"]["images"] is False
    B.reads_images = False                       # an adapter that still cannot: the fact holds
    paths.save_settings({capability.KEY: {capability.key_of(b): old}})
    assert capability.record(b)["can"]["images"] is False


def test_a_check_that_is_stopped_keeps_nothing(srv):
    """Stopped from the page (the row of the running job, app/cancel.py job()): no half-made record is kept, which
    would have chosen the short brief for an AI that was never asked the rest."""
    from research_brain import cancel, capability as c
    with standin("good") as st:
        b = _ollama(st)
        with cancel.job("capability-ollama", "Checking what Ollama can do"):
            with pytest.raises(c.CheckError, match="You stopped the check"):
                c.check(b, progress=lambda p: cancel.cancel("capability-ollama") if p["step"] == 2 else None)
        assert c.record(b) is None and len(st.seen) == 1
        assert c.check(b)["requests"] == 4          # asked again, it runs in full
