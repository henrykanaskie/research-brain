"""Figure captions and numbers in text that leaves the app (app/figcaptions.py), and in a note's export."""
import json
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from research_brain import figcaptions  # noqa: E402
from rb_app import load_server  # noqa: E402

CHART = {"kind": "bar", "title": "Thrust by gas", "caption": "Thrust at 400 W for each propellant.",
         "data": [{"gas": "Xe", "thrust": 15.8}, {"gas": "Kr", "thrust": 12.6}], "x": "gas", "y": "thrust"}
DIAGRAM = {"nodes": [{"id": "a", "label": "Measure"}, {"id": "b", "label": "Fit"}], "edges": [{"from": "a", "to": "b"}]}


def fence(lang, body):
    return f"```{lang}\n{body if isinstance(body, str) else json.dumps(body, indent=1)}\n```"


def test_the_caption_is_read_from_each_kind_of_block():
    assert figcaptions.caption_of("chart", json.dumps(CHART)) == "Thrust at 400 W for each propellant."
    assert figcaptions.caption_of("diagram", json.dumps(DIAGRAM)) == ""
    assert figcaptions.caption_of("diagram", json.dumps({**DIAGRAM, "caption": "  The fit\n loop. "})) == "The fit loop."
    assert figcaptions.caption_of("mermaid", "flowchart LR\n  A --> B\n%% caption: Who talks to whom\n%% rbStyle {\"look\": \"paper\"}") == "Who talks to whom"
    assert figcaptions.caption_of("mermaid", "flowchart LR\n  A[caption: no] --> B") == ""
    assert figcaptions.caption_of("svg", '<svg viewBox="0 0 1 1"><!-- caption: Levels of Xe &#45;- sketched --></svg>') == "Levels of Xe -- sketched"
    # JSON as an AI sometimes writes it (a trailing comma): the caption is still read; a caption that is no text is none
    assert figcaptions.caption_of("chart", '{"kind": "bar", "caption": "A \\"quoted\\" one", "data": [{"a": 1},]}') == 'A "quoted" one'
    assert figcaptions.caption_of("chart", '{"kind": "bar", "caption": 3, "data": []}') == ""
    assert figcaptions.caption_of("python", 'caption = "no"') == ""


def test_figures_are_numbered_in_order_and_every_figure_counts():
    text = "\n\n".join(["Intro.", fence("chart", CHART), "Then.", fence("diagram", DIAGRAM), fence("python", "x = 1"),
                        fence("mermaid", "sequenceDiagram\n  A->>B: hi\n%% caption: Who talks to whom"), "End."])
    out, n = figcaptions.number(text)
    assert n == 3
    assert out.count("**Figure") == 2
    assert fence("chart", CHART) + "\n\n**Figure 1.** Thrust at 400 W for each propellant.\n\nThen." in out
    assert "```\n\n**Figure 3.** Who talks to whom\n\nEnd." in out   # the diagram without a caption is Figure 2
    assert fence("python", "x = 1") + "\n\n```mermaid" in out      # code that is no figure is left alone
    # the same figures the other way round: the numbers follow the order, not the figure
    back = "\n\n".join([fence("mermaid", "sequenceDiagram\n  A->>B: hi\n%% caption: Who talks to whom"), fence("chart", CHART)])
    out, n = figcaptions.number(back)
    assert "**Figure 1.** Who talks to whom" in out and "**Figure 2.** Thrust at 400 W" in out and n == 2
    # a count carried on from an earlier text of the same page; text with no figure is unchanged
    assert figcaptions.number(fence("chart", CHART), 4)[0].endswith("**Figure 5.** Thrust at 400 W for each propellant.")
    assert figcaptions.number("No figures here.", 2) == ("No figures here.", 2)
    assert figcaptions.number("", 0) == ("", 0)


@pytest.fixture()
def env(tmp_path, monkeypatch):
    server = load_server(monkeypatch, tmp_path)
    from fastapi.testclient import TestClient
    return TestClient(server.app), server


def test_an_exported_note_carries_each_figures_caption_and_number(env):
    c, server = env
    body = "\n\n".join(["What was measured.", fence("diagram", DIAGRAM), fence("chart", CHART), "After the figures."])
    r = c.post("/api/notes", json={"type": "note", "private": False, "title": "Thruster results",
                                   "summary": fence("mermaid", "flowchart LR\n  A --> B\n%% caption: The chain"), "body": body})
    assert r.status_code == 201, r.text
    note = r.json()
    out = c.post("/api/export", json={"ids": [note["id"]]}).json()
    page = (Path(out["path"]) / "notes" / f"{note['id']}.html").read_text(encoding="utf-8")
    fields = json.loads(re.search(r'<script type="application/json" id="rb-data">(.*?)</script>', page, re.S).group(1))["fields"]
    # one count for the page, in the order its texts stand: the summary's figure is 1, the body's are 2 and 3
    assert fields["summary"].endswith("```\n\n**Figure 1.** The chain")
    assert "**Figure 2.**" not in fields["body"]   # (the diagram has no caption: counted, nothing written)
    assert "```\n\n**Figure 3.** Thrust at 400 W for each propellant.\n\nAfter the figures." in fields["body"]
    assert '"caption": "Thrust at 400 W for each propellant."' in fields["body"]   # and the block keeps it
    assert server.store.get(note["id"])["body"] == body   # the note itself is not changed by its export
