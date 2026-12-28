"""The server log (app.log) says what went wrong, never what you typed, dropped or named: SECURITY.md promises it.

Run:  .venv/bin/python -m pytest -q tests/test_app_log.py
"""
from __future__ import annotations

import re
import time
from pathlib import Path

import pytest

from rb_app import add_note, load_server

SRC = Path(__file__).resolve().parent.parent / "src" / "research_brain"
SECRET = "zanzibar quokka cathode"


@pytest.fixture()
def server(tmp_path, monkeypatch):
    srv = load_server(monkeypatch, tmp_path, RB_METADATA="1")
    from fastapi.testclient import TestClient
    with TestClient(srv.app) as c:
        yield srv, c


def _boom(*a, **kw):
    raise RuntimeError(f"no answer from https://api.example.org/?q={SECRET}")


def test_what_you_type_drop_and_name_stays_out_of_the_log(server, monkeypatch, tmp_path, capfd):
    srv, c = server
    from research_brain import finder, linked_api, metadata, paperlink, scholar, topics
    monkeypatch.setattr(scholar, "lookup", lambda *a, **kw: None)
    monkeypatch.setattr(metadata.Resolver, "resolve", _boom)
    monkeypatch.setattr(paperlink, "find", _boom)
    c.post("/api/import/lookup", json={"query": SECRET})  # a title typed in Add
    c.post("/api/import/lookup", json={"query": f"https://example.org/{SECRET.replace(' ', '-')}"})  # a dropped link
    metadata.schedule(srv.store, add_note(c, title="A paper"), wait=5)
    finder.from_answer(srv.store, "q", f"See [one](https://example.org/{SECRET.replace(' ', '-')}) and doi 10.1234/abc",
                       lookup=_boom, resolve_link=_boom)
    srv._attach_downloaded("a-paper", tmp_path / f"{SECRET}.pdf")  # a file name in Downloads

    def refuse(*a, **kw):  # as a region name the library doesn't take, and an AI refusal naming a private note
        raise topics.TopicError(f"“{SECRET}” can't be a region name")
    with monkeypatch.context() as m:
        m.setattr(topics, "create_topic", refuse)
        m.setattr(srv, "_ask", lambda *a, **kw: (_ for _ in ()).throw(srv.HTTPException(403, f"private notes (“{SECRET}”)")))
        m.setattr(srv, "_region_groups", lambda ids: [(SECRET, list(ids))])
        r = c.post("/api/topics/auto-sort", json={"ids": ["a-paper", add_note(c, title="Another paper")]})
        assert r.status_code == 200 and r.json()["topics"] == []
    folder = tmp_path / SECRET
    folder.mkdir()
    (folder / f"{SECRET}.pdf").write_bytes(b"%PDF-1.4")
    monkeypatch.setattr(linked_api.ctx, "import_one", _boom)
    fid = srv.store.links.add_folder(folder, {})["id"]
    job = linked_api.start(fid)
    for _ in range(200):
        if linked_api._jobs[job["id"]]["state"] not in ("running", "paused"):
            break
        time.sleep(0.05)
    assert linked_api._jobs[job["id"]]["failed"]
    said = "".join(capfd.readouterr())
    assert said.count("RuntimeError") >= 5, said  # it still says what failed, and where
    assert re.search(r"RuntimeError at \w+\.py:\d+", said), said
    for word in SECRET.split():
        assert word not in said, said


def test_errors_are_logged_by_kind_and_place():
    from research_brain import applog
    try:
        open("/nowhere/" + SECRET, encoding="utf-8")
    except OSError as e:
        assert SECRET not in applog.why(e) and "FileNotFoundError (No such file or directory)" in applog.why(e)
    from fastapi import HTTPException
    assert applog.why(HTTPException(409, SECRET)) == "HTTPException (409)"


@pytest.mark.parametrize("name", ["server", "finder", "metadata", "details", "citations", "cards_api", "regions",
                                  "regions_api", "linked_api"])
def test_these_files_never_print_an_errors_own_text(name):
    """An error's text can hold the query, link, file or note title it was about."""
    src = (SRC / f"{name}.py").read_text(encoding="utf-8")
    bad = [ln.strip() for ln in src.splitlines() if "print(" in ln and re.search(r"\{e(!r)?\}", ln)]
    assert not bad and "traceback.print_exc" not in src, bad
