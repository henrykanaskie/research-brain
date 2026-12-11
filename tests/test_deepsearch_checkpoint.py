"""Checkpointed resume for interrupted Deep Research / Novelty runs."""
from __future__ import annotations

import json
from research_brain import deepsearch, novelty
from research_brain.store import Store


def test_deepsearch_checkpoints_and_resumes_skipping_completed_phases(tmp_path):
    store = Store(tmp_path / "vault")
    calls = {"search": 0, "cites": 0, "read": 0}

    def fake_source(query, since, limit=50):
        calls["search"] += 1
        return [
            {"title": "Hall thruster breathing mode suppression", "abstract": "Flow pulsing cuts oscillation 4x.",
             "year": 2024, "authors": ["A. Smith"], "doi": "10.1000/hall1"},
            {"title": "Anode oscillation control in plasmas", "abstract": "Feedback control of discharge current.",
             "year": 2023, "authors": ["B. Jones"], "doi": "10.1000/hall2"},
        ]

    def fake_cites(p, direction):
        calls["cites"] += 1
        return []

    fail_first = [True]

    def fake_read(p, store=None):
        calls["read"] += 1
        if fail_first[0]:
            fail_first[0] = False
            raise RuntimeError("simulated crash during full-text reading")
        return "Full text of the Hall thruster paper showing 4x suppression.", "test"

    def fake_ask(instruction, context):
        if "Screen each paper" in instruction:
            return json.dumps({"papers": [{"paper": "P1", "rel": "high", "aspects": [1]},
                                          {"paper": "P2", "rel": "some", "aspects": [1]}]})
        if "Propose new searches" in instruction:
            return json.dumps({"queries": []})
        if "FULL TEXT" in instruction:
            return json.dumps({"notes": [{"paper": "P1", "note": "Pulsing cuts oscillations 4x."}]})
        return "## Overview\nPulsing reduces breathing mode oscillations [P1]."

    parts = [{"name": "Mechanism", "text": "Breathing mode suppression by flow pulsing"}]
    row = novelty.start(
        store, note_id="", title="Breathing mode", idea="How flow pulsing suppresses Hall thruster breathing mode",
        parts=parts, queries=["hall thruster breathing mode"], online=True, ask=fake_ask,
        kind="topic", depth="thorough", wait=True,
        sources={"fake": fake_source}, cites=fake_cites, read=fake_read,
    )
    rid = row["id"]

    # First run failed during read_full (caught per-paper, so simulate an interrupted run at snowball checkpoint)
    ckpt = novelty._load_ckpt(store, rid)
    assert ckpt is None or ckpt["step"] == "read_full"

    # Now simulate a real hard crash right after the "snowball" checkpoint (before read_full):
    # save a snowball checkpoint and mark the run as interrupted ("error")
    pool, published = novelty._library_pool(store, novelty.get(store, rid))
    srch1 = deepsearch.Search(
        topic="Breathing mode", aspects=parts, queries=["hall thruster breathing mode"],
        depth=deepsearch.depth_of("thorough"), pool=pool, published=published,
        ask=fake_ask, sources={"fake": fake_source}, cites=fake_cites, read=fake_read,
        online=True,
    )
    calls["search"] = calls["cites"] = calls["read"] = 0
    srch1.search(srch1.queries, "your searches")
    srch1.screen(srch1._budget(), "your searches")
    snap = srch1.snapshot("snowball")
    novelty._save_ckpt(store, rid, snap)
    novelty._update(store, rid, status="error", error="Stopped when the app closed.")

    before = novelty.get(store, rid)
    assert before["status"] == "error" and before["resumable"] is True

    # Resume from the snowball checkpoint: search & cites must NOT run again; only read_full + report run!
    calls["search"] = calls["cites"] = calls["read"] = 0
    after = novelty.resume(
        store, rid, ask=fake_ask, wait=True,
        sources={"fake": fake_source}, cites=fake_cites, read=fake_read,
    )
    assert after["status"] == "done"
    assert after["resumable"] is False
    assert calls["search"] == 0 and calls["cites"] == 0
    assert calls["read"] >= 1
    assert not novelty._ckpt_path(store, rid).exists()
