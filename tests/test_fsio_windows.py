"""Saving settings on Windows survives a held target, and a read that can't open the file never wipes them."""
import json

import pytest

from research_brain import fsio, paths


def test_replace_retries_a_held_target_on_windows(monkeypatch, tmp_path):
    calls = {"n": 0}
    real = fsio.os.replace

    def flaky(src, dst):
        calls["n"] += 1
        if calls["n"] <= 2:
            raise PermissionError(5, "Access is denied")
        return real(src, dst)

    monkeypatch.setattr(fsio, "WINDOWS", True)
    monkeypatch.setattr(fsio.os, "replace", flaky)
    monkeypatch.setattr(fsio.time, "sleep", lambda s: None)
    a, b = tmp_path / "a", tmp_path / "b"
    a.write_text("new")
    b.write_text("old")
    fsio.replace(a, b)
    assert b.read_text() == "new" and calls["n"] == 3


def test_a_save_never_writes_over_settings_it_could_not_read(monkeypatch, tmp_path):
    monkeypatch.setattr(paths, "settings_path", lambda: tmp_path / "settings.json")
    (tmp_path / "settings.json").write_text(json.dumps({"keep": 1}))

    def denied(path, *a, **k):
        raise PermissionError(13, "sharing violation")

    monkeypatch.setattr(fsio, "read_text", denied)
    assert paths.load_settings() == {}  # a plain read still degrades gracefully
    with pytest.raises(PermissionError):
        paths.save_settings({"x": 2})  # but a save refuses rather than write {"x": 2} over {"keep": 1}
    assert json.loads((tmp_path / "settings.json").read_text()) == {"keep": 1}


def test_read_bytes_and_text_read_the_file(tmp_path):
    p = tmp_path / "f.json"
    p.write_text('{"a": "σ"}', encoding="utf-8")
    assert json.loads(fsio.read_text(p)) == {"a": "σ"}
    with pytest.raises(FileNotFoundError):
        fsio.read_text(tmp_path / "missing")
