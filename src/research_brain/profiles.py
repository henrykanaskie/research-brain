"""Profiles: separate libraries (vaults) on one computer, e.g. "thesis" and "teaching", or two people
sharing a computer. A profile is only a folder; there are no accounts or passwords (the computer's
own user account is the identity, see docs/storage-and-distribution.md).

    <data dir>/profiles/<name>/      one vault per profile
    <data dir>/settings.json         {"active_profile": "thesis", "profile_paths": {"shared": "/Volumes/x"}}

The running server serves one vault. Switching writes "active_profile" and restarts the server process
(app/cli.py supervises it); without the supervisor (plain uvicorn) the switch applies on the next start.
"""
from __future__ import annotations

import os
from pathlib import Path

from . import paths


class ProfileError(ValueError):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


def _count_notes(vault: Path) -> int:
    """Note files of the library at `vault`: in its documents folder (app/layout.py), or the older notes/."""
    from .layout import TYPE_DIRS
    n = 0
    try:
        docs = paths.documents_dir(vault)
        for name in TYPE_DIRS.values():
            if (docs / name).is_dir():
                n += sum(1 for p in (docs / name).rglob("*.md") if not p.name.startswith("."))
        # an older library's notes/ (its real name: on a case-insensitive disk "notes" also finds Notes/)
        if "notes" in os.listdir(vault):
            n += sum(1 for _ in (vault / "notes").glob("*.md"))
    except OSError:
        pass
    return n


def names(settings: dict | None = None) -> list[str]:
    settings = paths.load_settings() if settings is None else settings
    found = {paths.DEFAULT_PROFILE}
    root = paths.user_data_dir() / "profiles"
    try:
        for d in root.iterdir():
            if d.is_dir() and paths.valid_profile(d.name):
                found.add(d.name)
    except OSError:
        pass
    for n in (settings.get("profile_paths") or {}):
        if paths.valid_profile(n):
            found.add(n)
    return sorted(found, key=lambda n: (n != paths.DEFAULT_PROFILE, n))


def list_profiles(current: "paths.Resolved | None" = None) -> dict:
    settings = paths.known_settings()
    selected = str(settings.get("active_profile") or paths.DEFAULT_PROFILE)
    out = []
    for n in names(settings):
        p = paths.profile_path(n, settings)
        out.append({"name": n, "path": str(p), "exists": p.exists(), "notes": _count_notes(p),
                    "current": bool(current and not current.pinned and current.profile == n),
                    "selected": n == selected,
                    "legacy": n == paths.DEFAULT_PROFILE and p == paths.legacy_vault()})
    return {"profiles": out, "current": current.profile if current else "", "pinned": bool(current and current.pinned),
            "vault": str(current.vault) if current else "", "data_dir": str(paths.user_data_dir())}


def create(name: str, path: str | None = None) -> dict:
    name = (name or "").strip().lower()
    if not paths.valid_profile(name):
        raise ProfileError("Profile names use lowercase letters, digits, - and _ (at most 40 characters)")
    settings = paths.known_settings()
    if name in names(settings) and paths.profile_path(name, settings).exists():
        raise ProfileError(f"A profile named {name!r} already exists", 409)
    if path:
        p = Path(path).expanduser().resolve()
        if p.exists() and any(p.iterdir()) and not ((p / "notes").is_dir() or (p / "state" / "meta.json").exists()):
            raise ProfileError(f"{p} isn't empty and doesn't look like a research_brain library", 409)
        custom = dict(settings.get("profile_paths") or {})
        custom[name] = str(p)
        paths.save_settings({"profile_paths": custom})
    else:
        p = paths.user_data_dir() / "profiles" / name
    for sub in ("text", "state"):
        (p / sub).mkdir(parents=True, exist_ok=True)
    from .layout import Layout
    docs = paths.documents_dir(p)  # Papers/, Notes/, Questions/, ... where you can see them at once
    paths.remember_documents_dir(p, docs)
    Layout(docs).ensure()
    from . import migrate
    migrate.run(p, log=lambda m: None)  # stamps state/meta.json
    paths.log(f"created profile {name} at {p}")
    return {"name": name, "path": str(p)}


def for_folder(path: str, like: str) -> str:
    """The profile of the library in this folder; when it has none, one is made under the first free name of like, like-2, like-3."""
    settings = paths.known_settings()
    taken, at = names(settings), Path(path).expanduser().resolve()
    for n in taken:
        if paths.profile_path(n, settings).resolve() == at:
            return n
    return create(next(n for i in range(1, len(taken) + 2) if (n := like if i == 1 else f"{like}-{i}") not in taken), str(at))["name"]


def select(name: str) -> dict:
    """Make `name` the profile used from the next (re)start on."""
    settings = paths.known_settings()
    if name not in names(settings):
        raise ProfileError(f"No profile named {name!r}", 404)
    paths.check(paths.profile_path(name, settings))
    paths.save_settings({"active_profile": name})
    paths.log(f"selected profile {name}")
    return {"name": name, "path": str(paths.profile_path(name))}
