"""Figures any AI can make (app/formats.py, POST /api/blocks/repair, app/savefile_api.py): the chart and diagram
formats go to every agent with the chat's instructions; a block the app couldn't draw is fixed by whichever
agent is connected (here a scripted non-Claude agent), with the privacy log like any other request; files the
page makes are handed back as attachments, once."""
from __future__ import annotations

import base64

import pytest

from test_agents import FakeBackend, data_dir, server  # noqa: F401  (fixtures)

FIXED = '{"data": {"values": [{"a": 1}]}, "mark": "bar", "encoding": {"x": {"field": "a", "type": "quantitative"}}}'


def test_formats_prompt_names_chart_and_diagram():
    """Every agent is told about charts and diagrams; capable models get the full brief (the simple spec the app
    designs from, and full Vega-Lite when the kinds don't fit), small local models a short version."""
    from research_brain import formats
    rich, lite = formats.prompt("rich"), formats.prompt("lite")
    for text in (rich, lite):
        assert "```chart" in text and "```diagram" in text and '"kind"' in text
        assert "—" not in text and "–" not in text  # no em or en dashes in what the AI is told
    assert "Vega-Lite" in rich and "annotations" in rich and '"sub"' in rich and "cycle" in rich
    assert "never a URL" in lite
    # the short versions stay short: they go out with every chat request to a small model
    chart, diagram = formats.get("chart"), formats.get("diagram")
    assert len(chart["tiers"]["lite"]["how"]) < 500 and len(diagram["tiers"]["lite"]["how"]) < 400
    assert len(chart["how"]) < 300 and len(diagram["how"]) < 400
    r = formats.repair_instruction("chart")
    assert "ONLY the corrected block" in r and "```chart" in r


def test_repair_uses_the_connected_agent_whatever_it_is(server):
    srv, c = server
    from research_brain import agents
    fb = FakeBackend("fake-local", script=[f"Here is the fix:\n```chart\n{FIXED}\n```\nIt was the mark."])
    agents.register(fb)
    try:
        assert c.put("/api/agents/active", json={"id": "fake-local"}).status_code == 200
        r = c.post("/api/blocks/repair", json={"lang": "chart", "src": '{"mark": "barr"}',
                                               "error": '"barr" is not a mark Vega-Lite knows'})
        assert r.status_code == 200 and r.json()["src"] == FIXED
        prompt, system = fb.prompts[-1]
        assert '"barr" is not a mark' in prompt and '{"mark": "barr"}' in prompt and "ONLY the corrected block" in prompt
        log = c.get("/api/privacy/log?limit=10").json()["entries"]
        assert log[0]["purpose"] == "block repair" and log[0]["agent"] == "fake-local"
        # an answer without a fence is taken as the block itself; nothing to fix is a 400
        fb.script.append(FIXED)
        assert c.post("/api/blocks/repair", json={"lang": "chart", "src": "{}", "error": "x"}).json()["src"] == FIXED
        assert c.post("/api/blocks/repair", json={"lang": "chart", "src": "  "}).status_code == 400
    finally:
        agents.unregister("fake-local")


def test_save_file_is_an_attachment_fetched_once(server):
    _, c = server
    r = c.post("/api/save-file", json={"name": "Thrust: vs/power.svg", "mime": "image/svg+xml", "text": "<svg/>"})
    url = r.json()["url"]
    got = c.get(url)
    assert got.status_code == 200 and got.content == b"<svg/>" and got.headers["content-type"].startswith("image/svg+xml")
    disp = got.headers["content-disposition"]
    assert disp.startswith("attachment;") and "/" not in disp.split("filename=")[1].split(";")[0]
    assert c.get(url).status_code == 404  # once
    png = b"\x89PNG\r\n\x1a\n" + b"\0" * 20
    r = c.post("/api/save-file", json={"name": "f.png", "mime": "image/png", "data": base64.b64encode(png).decode()})
    assert c.get(r.json()["url"]).content == png
    assert c.post("/api/save-file", json={"name": "x.exe", "mime": "application/x-msdownload", "text": "MZ"}).status_code == 400
    assert c.post("/api/save-file", json={"name": "x.png", "mime": "image/png", "data": "!!not base64"}).status_code == 400
    assert c.post("/api/save-file", json={"name": "x.svg", "mime": "image/svg+xml"}).status_code == 400


@pytest.mark.parametrize("name", ["", "...", "a" * 300])
def test_save_file_names_are_made_safe(name):
    from research_brain.savefile_api import _safe_name
    n = _safe_name(name)
    assert n and len(n) <= 120 and not n.startswith(".")


def test_the_page_can_tell_whether_a_save_really_started(server):
    # a window can block the download silently (WebView2 after one blocked "Download multiple files" prompt)
    _, c = server
    url = c.post("/api/save-file", json={"name": "f.svg", "mime": "image/svg+xml", "text": "<svg/>"}).json()["url"]
    assert c.get(url + "/status").json() == {"fetched": False, "waiting": True}
    c.get(url)
    assert c.get(url + "/status").json() == {"fetched": True, "waiting": False}
    assert c.get("/api/save-file/nope/status").json() == {"fetched": False, "waiting": False}


def test_the_windows_window_allows_its_own_saves_in_a_row():
    from pathlib import Path
    src = (Path(__file__).resolve().parent.parent / "src" / "research_brain" / "winwindow.py").read_text(encoding="utf-8")
    assert "MultipleAutomaticDownloads" in src
