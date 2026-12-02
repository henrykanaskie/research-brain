"""Research brain left alone uses none of your AI plan.

A real server on a library that gives every background job something to do (papers whose title and authors look
wrong, with their text; regions without names; an open question), with Claude Code as the agent, but a fake
`claude` (RB_CLAUDE_BIN) that writes down every time it is started. The startup checks are brought forward
(RB_DETAILS_STARTUP_DELAY, RB_QUESTIONS_POLL), the server is left idle, and nothing may start the agent except
`claude --version` (finding out whether it is installed, which sends nothing). The map being drawn again, and a
restart, ask nothing either: what was asked once is remembered (app/server.py _RegionNamer).

Run:  python -m pytest -q tests/test_idle_ai.py
"""
from __future__ import annotations

import json
import os
import sys
import textwrap
import time
import urllib.request
from pathlib import Path

import pytest

from rb_app import load_server, purge_app
from rb_testserver import run_server

FAKE = textwrap.dedent('''\
    #!{py}
    import json, os, sys
    if "--version" in sys.argv:
        print("9.9.9 (fake)"); sys.exit(0)
    with open(os.environ["FAKE_CALLS"], "a", encoding="utf-8") as f:
        f.write(json.dumps(sys.argv[1:4]) + "\\n")
    try:
        sys.stdin.read()
    except Exception:
        pass
    def out(ev): print(json.dumps(ev), flush=True)
    out({{"type": "system", "subtype": "init", "tools": []}})
    out({{"type": "stream_event", "event": {{"type": "content_block_delta", "delta": {{"type": "text_delta", "text": "{{}}"}}}}}})
    out({{"type": "result", "subtype": "success", "result": "{{}}", "num_turns": 1}})
''')

PAGE = ("Journal of Plasma Physics, vol. 12\n\nMeasurements of {subject}\n\nA. Author and B. Writer\n\n"
        "Abstract. We report measurements of {subject} in a laboratory discharge, with the methods described "
        "below and a comparison with earlier work.\n")
SUBJECTS = {
    "Krypton electron impact cross sections": "krypton xenon electron impact ionization cross sections measured",
    "Xenon electron impact cross sections": "xenon krypton electron impact excitation cross sections measured",
    "Argon ionization cross sections by electrons": "argon electron impact ionization cross sections measured",
    "Neon excitation cross sections": "neon electron impact excitation cross sections measured",
    "Hall thruster breathing mode oscillations": "hall thruster discharge breathing mode oscillations anode",
    "Hall thruster erosion of the channel walls": "hall thruster channel wall erosion discharge anode",
    "Anomalous transport in Hall thrusters": "hall thruster anomalous electron transport discharge anode",
    "Hall thruster plume divergence": "hall thruster plume divergence discharge anode",
}


def _calls(path: Path) -> list:
    try:
        return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    except OSError:
        return []


def _get(base: str, path: str):
    with urllib.request.urlopen(base + path, timeout=60) as r:
        return json.load(r)


def _wait_for(pred, timeout: float, step: float = 0.25) -> bool:
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if pred():
            return True
        time.sleep(step)
    return pred()


@pytest.fixture()
def library(tmp_path, monkeypatch):
    """A library with work for every background job, made in this process (no server running)."""
    vault = tmp_path / "vault"
    data = tmp_path / f"rb-data-{vault.name}"  # rb_testserver's RB_DATA_DIR for this vault
    srv = load_server(monkeypatch, tmp_path, vault=vault, RB_DATA_DIR=data, RB_DETAILS_AUTO="0", RB_MEMORY_WATCH="0",
                      RB_QUESTIONS_MATCH="0", RB_REGION_AI="0")
    suspects = []
    for i, (title, words) in enumerate(SUBJECTS.items()):
        # half of them look wrong: no authors and a title that is an affiliation (app/details.py suspect)
        bad = i % 2 == 0
        n = srv.store.create({"type": "paper", "title": "Plasma Propulsion Laboratory, Imperial College London" if bad else title,
                              "abstract": f"{title}. {words}.", "authors": [] if bad else ["A. Author"]})
        srv.store.write_text(n["id"], "[[page 1]]\n" + PAGE.format(subject=title) + words, note=srv.store.get(n["id"]))
        if bad:
            suspects.append(n["id"])
    srv.store.create({"type": "question", "title": "What drives the breathing mode?", "body": "Ionization fronts?"})
    assert all(srv.details_mod.suspect(srv.store.get(i)) for i in suspects)
    purge_app()
    exe = tmp_path / "claude"
    exe.write_text(FAKE.format(py=sys.executable), encoding="utf-8")
    exe.chmod(0o755)
    return {"vault": vault, "exe": exe, "calls": tmp_path / "calls.jsonl", "suspects": suspects}


def _env(lib) -> dict:
    return {"RB_FAKE_CLAUDE": "", "RB_AGENT": "claude", "RB_CLAUDE_BIN": str(lib["exe"]), "FAKE_CALLS": str(lib["calls"]),
            "RB_DETAILS_STARTUP_DELAY": "0.5", "RB_QUESTIONS_POLL": "1", "RB_QUESTIONS_DEBOUNCE": "0.2",
            "RB_LIVE_CHAT_IDLE": "2", "PYTHONUNBUFFERED": "1",
            # every background job on, as in the app (the test suite turns some off, and the library fixture more)
            "RB_DETAILS_AUTO": "1", "RB_METADATA": "1", "RB_REGION_AI": "1", "RB_QUESTIONS_MATCH": "1", "RB_MEMORY_WATCH": "1"}


@pytest.mark.skipif(os.name == "nt", reason="the fake claude is a #! script")
def test_an_idle_server_never_starts_the_agent(library):
    lib = library
    with run_server(lib["vault"], env=_env(lib), log_path=lib["vault"].parent / "idle-1.log") as srv:
        # the startup check of the library's papers runs (without the AI) and the question matcher polls
        assert _wait_for(lambda: "details: 4 papers to check" in srv.log(), 30), srv.log()
        assert _get(srv.base, "/api/agents")  # the agent is found (claude --version), and that's all
        time.sleep(6)
        assert _calls(lib["calls"]) == [], "the agent was started while research brain sat idle"
        log = _get(srv.base, "/api/ai-usage?days=7")["usage"]
        assert log["requests"] == 0 and log["last"] is None

        # the map is opened: regions with no name yet are named, in one request (logged as region names) ...
        _get(srv.base, "/api/graph")
        _wait_for(lambda: len(_calls(lib["calls"])) > 0, 15)
        time.sleep(1.5)
        first = len(_calls(lib["calls"]))
        usage = _get(srv.base, "/api/ai-usage?days=7")["usage"]
        assert {p["purpose"] for p in usage["by_purpose"]} <= {"region names"}, usage["by_purpose"]
        assert first == 1, _calls(lib["calls"])  # one call names every region that needs it
        assert usage["requests"] == 1 and usage["last"]["purpose"] == "region names", usage
        # ... and drawn again (the window comes back to the front), nothing more
        for _ in range(3):
            _get(srv.base, "/api/graph")
        time.sleep(3)
        assert len(_calls(lib["calls"])) == first

    # a restart, the map drawn again, then idle: nothing is asked again
    with run_server(lib["vault"], env=_env(lib), log_path=lib["vault"].parent / "idle-2.log") as srv:
        _get(srv.base, "/api/graph")
        time.sleep(5)
        _get(srv.base, "/api/graph")
        time.sleep(2)
        assert len(_calls(lib["calls"])) == first, _calls(lib["calls"])
