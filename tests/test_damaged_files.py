"""A JSON file that is there and can't be read is never saved over (app/fsio.py set_aside, load_json): it is kept
beside the new one as <name>.corrupt-<time>, and storage.log says so."""
from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

TORN = '{"review": {"kept": tr'


@pytest.fixture()
def data(tmp_path, monkeypatch):
    monkeypatch.setenv("RB_DATA_DIR", str(tmp_path / "data"))
    (tmp_path / "data").mkdir()
    return tmp_path / "data"


def kept(folder, name):
    return [p.read_text(encoding="utf-8") for p in sorted(folder.glob(name + ".corrupt-*"))]


def test_a_damaged_settings_file_is_kept_when_a_setting_is_saved(data):
    from research_brain import paths
    f = data / "settings.json"
    f.write_text(TORN, encoding="utf-8")
    assert paths.load_settings() == {} and f.read_text(encoding="utf-8") == TORN  # reading changes nothing
    paths.save_settings({"offline": True})
    assert json.loads(f.read_text(encoding="utf-8")) == {"offline": True, "choose_ai_again": True} and kept(data, "settings.json") == [TORN]
    assert "settings.json was damaged" in (data / "storage.log").read_text(encoding="utf-8")
    paths.save_settings({"x": 1})
    f.write_text("[1]", encoding="utf-8")  # JSON, but no settings
    paths.save_settings({"y": 2})
    assert sorted(kept(data, "settings.json")) == sorted([TORN, "[1]"])


def test_a_good_or_missing_file_is_left_alone(data):
    from research_brain import fsio
    f = data / "a.json"
    assert fsio.load_json(f) == {} and fsio.load_json(f, list) == [] and not list(data.iterdir())
    f.write_text('{"a": 1}', encoding="utf-8")
    assert fsio.load_json(f) == {"a": 1} and [p.name for p in data.iterdir()] == ["a.json"]


def test_a_good_file_saved_meanwhile_is_not_set_aside(data, monkeypatch):
    """Two threads read the same damaged file: the second one finds what the first has saved since, and leaves it."""
    from research_brain import fsio
    f = data / "a.json"
    f.write_text('{"a": 1}', encoding="utf-8")
    real, reads = fsio.read_text, []

    def read_text(path, **kw):
        reads.append(1)
        return TORN if len(reads) == 1 else real(path, **kw)
    monkeypatch.setattr(fsio, "read_text", read_text)
    assert fsio.load_json(f) == {"a": 1} and not kept(data, "a.json")


def test_a_damaged_file_that_cannot_be_moved_stops_the_save(data, monkeypatch):
    from research_brain import fsio, paths
    f = data / "settings.json"
    f.write_text(TORN, encoding="utf-8")

    def refuse(*a, **k):
        raise PermissionError("held")
    monkeypatch.setattr(fsio, "replace", refuse)
    with pytest.raises(OSError, match="could not be moved"):
        paths.save_settings({"offline": True})
    assert f.read_text(encoding="utf-8") == TORN


def test_each_file_of_the_library_you_made_is_kept(data, tmp_path):
    from research_brain import chats, finder, linked, novelty, privacy, questions, regions, snapshots, subsections
    from research_brain.store import Store
    s = Store(tmp_path / "vault")
    state = s.root / "state"
    state.mkdir(exist_ok=True)

    def damage(path, then):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(TORN, encoding="utf-8")
        then()
        assert kept(path.parent, path.name) == [TORN], path.name

    damage(state / "review.json", lambda: s.save_json("review.json", s.load_json("review.json")))
    links = linked.Links(s.root)
    damage(state / linked.CONFIG, lambda: links.save(links.data()))
    damage(state / "region_names.json", lambda: regions._save(s, regions._load(s)))
    damage(subsections.path(s), lambda: subsections.save(s, subsections.load(s)))
    damage(finder._path(s), lambda: finder._save(s, finder.load(s)))
    damage(novelty._path(s), lambda: novelty._save(s, novelty.load(s)))
    damage(questions._path(s, "q1"), lambda: questions.load(s, "q1"))
    damage(snapshots.config_path(s.root), lambda: snapshots.save_config(s.root, {"id": "0" * 8}))
    damage(chats._path(s, "library"), lambda: chats.save(s, "library", [{"role": "user", "content": "hi"}]))
    damage(chats._path(s, "general"), lambda: chats.set_compaction(s, "general", {"summary": "x"}))
    old = privacy._store
    try:
        privacy._store, privacy._settings_cache = SimpleNamespace(root=s.root), None
        damage(state / privacy.SETTINGS_FILE, lambda: privacy.save_settings(web_search=False))
    finally:
        privacy._store, privacy._settings_cache = old, None


def test_the_papers_it_cites_are_never_written_into_a_file_that_cannot_be_read_well(data, tmp_path):
    """A paper's file in an old Windows encoding is shown and never saved over (Store.save refuses it). The list of the
    papers it cites was written by a save of its own, which put its own reading of the file in place of the file."""
    from research_brain import citations
    from research_brain.store import Store
    s = Store(tmp_path / "vault")
    a, b = (s.create({"type": "paper", "title": t})["id"] for t in ("Schrödinger's equation", "Another paper"))
    f = s.note_path(a)
    f.write_bytes(f.read_text(encoding="utf-8").encode("cp1252"))
    before = f.read_bytes()
    assert citations._set_cites(s, a, [b]) is False
    assert f.read_bytes() == before
    was = s.get(b)["updated"]
    assert citations._set_cites(s, b, [a]) is True and s.get(b)["cites"] == [a] and s.get(b)["updated"] == was
