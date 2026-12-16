"""The browser extension, kept current in one folder that never moves.

The extension is loaded into Chrome "unpacked", from a folder. It used to be unzipped once from the installer, and
that copy was never touched again: the app updated itself and the extension stayed as it was the day it was
unzipped, so a fix in the extension did not reach the browser (the owner, 2026-12-15: still 0.5.0 after reloading,
with 0.5.1 in the app). The app now keeps its own copy in <the app's data folder>/extension, brought up to date
each time the app starts (so after every update), and Settings says to load that folder. Reloading the extension
in Chrome then takes whatever the app has; its popup says when a newer one is waiting (extension/clip.js).

  folder()    where Chrome should load it from
  version()   the version the app carries ("" when it carries none)
  sync()      make the folder the same as the app's copy; True when something changed
"""
from __future__ import annotations

import json
from pathlib import Path

from . import fsio, paths


def source() -> Path:
    return paths.app_root() / "extension"


def folder() -> Path:
    return paths.user_data_dir() / "extension"


def version() -> str:
    try:
        return str(json.loads((source() / "manifest.json").read_text(encoding="utf-8")).get("version") or "")
    except (OSError, ValueError):
        return ""


def _files(root: Path) -> dict[str, Path]:
    return {p.relative_to(root).as_posix(): p for p in root.rglob("*") if p.is_file() and p.name != ".DS_Store"}


def sync() -> bool:
    """Files that differ are replaced, files the app no longer has are removed, the rest are left alone (Chrome
    reads them when the extension is reloaded). The manifest goes last: until it is there the folder still says the
    old version, so a copy cut short is made again."""
    src, dst = source(), folder()
    if not (src / "manifest.json").is_file() or src.resolve() == dst.resolve():
        return False
    want, have = _files(src), (_files(dst) if dst.is_dir() else {})
    changed = False
    for rel in sorted(want, key=lambda r: (r == "manifest.json", r)):
        a, b = want[rel], dst / rel
        if rel in have and a.stat().st_size == b.stat().st_size and a.read_bytes() == b.read_bytes():
            continue
        b.parent.mkdir(parents=True, exist_ok=True)
        # swapped in whole (Chrome may be reading the old one; retried on Windows), and not flushed to the disk file
        # by file as the library's own files are: this folder is a copy, made again at the next start if it is cut
        # short, and flushing its fifty files would hold every start up for nothing
        tmp = b.with_name(b.name + ".rb-new")
        tmp.write_bytes(a.read_bytes())
        fsio.replace(tmp, b)
        changed = True
    for rel in set(have) - set(want):  # (a ".rb-new" left by a copy that was cut short is one of these)
        have[rel].unlink(missing_ok=True)
        changed = True
    return changed
