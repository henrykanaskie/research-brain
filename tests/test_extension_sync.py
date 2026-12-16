"""The browser extension's folder (app/extension_sync.py): one place that the app keeps the same as the extension
it carries, so reloading the extension in Chrome takes the app's current one.

The owner, 2026-12-15: the extension still said 0.5.0 after a reload, with 0.5.1 in the app. Chrome was loading a
folder unzipped from an old installer, which nothing ever updated.
"""
from __future__ import annotations

import json

from research_brain import extension_sync, paths


def _ext(root, version, files):
    root.mkdir(parents=True, exist_ok=True)
    (root / "manifest.json").write_text(json.dumps({"manifest_version": 3, "version": version}), encoding="utf-8")
    for rel, text in files.items():
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text(text, encoding="utf-8")


def _tree(root):
    return {p.relative_to(root).as_posix(): p.read_text(encoding="utf-8") for p in root.rglob("*") if p.is_file()}


def test_the_folder_follows_the_extension_the_app_carries(monkeypatch, tmp_path):
    app, data = tmp_path / "app", tmp_path / "data"
    monkeypatch.setattr(paths, "app_root", lambda: app)
    monkeypatch.setenv("RB_DATA_DIR", str(data))
    assert extension_sync.sync() is False and extension_sync.version() == ""   # an app that carries none: nothing made
    assert not extension_sync.folder().exists()
    _ext(app / "extension", "0.5.1", {"background.js": "one", "icons/a.txt": "icon", "old.js": "gone soon"})
    assert extension_sync.folder() == data / "extension" and extension_sync.version() == "0.5.1"
    assert extension_sync.sync() is True
    assert _tree(data / "extension") == _tree(app / "extension")
    assert extension_sync.sync() is False                                      # the same already: nothing is written
    stamp = (data / "extension" / "background.js").stat().st_mtime_ns
    # the app updates: a file changed, one added, one dropped, and the version moved on
    (app / "extension" / "old.js").unlink()
    _ext(app / "extension", "0.5.2", {"icons/a.txt": "icon, redrawn", "new.js": "new"})
    assert extension_sync.sync() is True
    assert _tree(data / "extension") == _tree(app / "extension")
    assert json.loads((data / "extension" / "manifest.json").read_text())["version"] == "0.5.2"
    assert (data / "extension" / "background.js").stat().st_mtime_ns == stamp  # what did not change is left alone
    assert set(_tree(data / "extension")) == {"manifest.json", "background.js", "icons/a.txt", "new.js"}  # no leftovers


def test_the_real_extension_is_put_in_the_data_folder(monkeypatch, tmp_path):
    monkeypatch.setenv("RB_DATA_DIR", str(tmp_path))
    assert extension_sync.sync() is True
    made = json.loads((tmp_path / "extension" / "manifest.json").read_text(encoding="utf-8"))
    assert made["version"] == extension_sync.version() and (tmp_path / "extension" / "background.js").is_file()
