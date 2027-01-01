"""Where research_brain keeps your data, and which library (vault) this run uses.

Standard library only, so the backup script and the CLI can use it before any dependency is installed.

Data lives outside the app folder, in a per-user directory, so updating or reinstalling the app never
touches it:

    macOS    ~/Library/Application Support/research_brain/
    Linux    $XDG_DATA_HOME/research_brain/   (default ~/.local/share/research_brain/)
    Windows  %APPDATA%\\research_brain\\

    <data dir>/settings.json        which profile is active, optional custom profile paths
    <data dir>/profiles/<name>/     one vault per profile (notes/, pdfs/, text/, state/, ...)

Which vault a run uses, first match wins:

    1. an explicit vault: `--vault PATH` or RB_VAULT        (pinned: profile switching is off)
    2. an explicit profile: `--profile NAME` or RB_PROFILE
    3. settings.json "active_profile"
    4. "default": the legacy ./vault inside a source checkout, if it holds notes and the default
       profile has no notes yet (kept working in place; `research-brain move-legacy-vault` moves it),
       otherwise <data dir>/profiles/default.

RB_DATA_DIR overrides the data directory itself (tests use it; also handy for a portable install).
"""
from __future__ import annotations

import errno
import json
import os
import re
import sys
import tempfile
import threading
from dataclasses import dataclass, field
from pathlib import Path

APP_NAME = "research_brain"
DEFAULT_PROFILE = "default"
PROFILE_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,39}$")

PKG_DIR = Path(__file__).resolve().parent


def app_root() -> Path:
    """The folder holding static/, extension/ and scripts/: the repo root in a source checkout, the
    package folder itself when installed from a wheel (pyproject.toml copies them in)."""
    for candidate in (PKG_DIR.parent, PKG_DIR.parent.parent):
        if (candidate / "static" / "index.html").is_file():
            return candidate
    return PKG_DIR


def is_source_checkout() -> bool:
    return app_root() != PKG_DIR


def static_dir() -> Path:
    return app_root() / "static"


def legacy_vault() -> Path:
    """The pre-0.6 location: ./vault next to the app code (source checkouts only). RB_LEGACY_VAULT
    overrides it (tests)."""
    env = os.environ.get("RB_LEGACY_VAULT", "").strip()
    return Path(env).expanduser() if env else app_root() / "vault"


def user_data_dir() -> Path:
    env = os.environ.get("RB_DATA_DIR", "").strip()
    if env:
        return Path(env).expanduser()
    home = Path.home()
    if sys.platform == "darwin":
        return home / "Library" / "Application Support" / APP_NAME
    if sys.platform == "win32":
        base = os.environ.get("APPDATA") or str(home / "AppData" / "Roaming")
        return Path(base) / APP_NAME
    base = os.environ.get("XDG_DATA_HOME", "").strip() or str(home / ".local" / "share")
    return Path(base) / APP_NAME


def settings_path() -> Path:
    return user_data_dir() / "settings.json"


CHOOSE_AGAIN = "choose_ai_again"  # in settings.json, when new ones took the place of lost ones: until you choose an AI (agents.active)


def settings_lost() -> bool:
    """Whether there were settings and their file is gone: the lock beside it says that there were (_note_saved)."""
    p = settings_path()
    try:
        return not os.path.lexists(p) and p.with_name(p.name + ".lock").stat().st_size > 0
    except FileNotFoundError:
        return False


def _note_saved() -> None:
    """There are settings now: note it in the lock beside them (settings_writer)."""
    p = settings_path()
    lock = p.with_name(p.name + ".lock")
    try:
        if p.exists() and not (lock.exists() and lock.stat().st_size):
            with open(lock, "a") as f:
                f.write("settings.json was saved\n")
    except OSError:  # the next time
        pass


LIBRARIES = "libraries.json"  # beside settings.json: a copy of what it says of your libraries (_LIBRARY_KEYS), for when it is lost
_LIBRARY_KEYS = ("active_profile", "profile_paths", "legacy_vault_moved")


def _keep_libraries(settings: dict) -> None:
    copy = settings_path().with_name(LIBRARIES)
    try:
        now = {k: settings[k] for k in _LIBRARY_KEYS if settings.get(k)}
        if _kept_libraries() != now:
            write_json_atomic(copy, now)
    except ImportError:  # (loaded on its own, outside the package: the app writes it)
        pass
    except OSError as e:
        log(f"{copy} could not be written: {type(e).__name__}")


def _kept_libraries() -> dict | None:
    """What the copy says; None when there is none that can be read."""
    copy = settings_path().with_name(LIBRARIES)
    try:
        return read_known(copy) if copy.exists() else None
    except Unreadable:
        return None


def known_settings() -> dict:
    """What settings.json holds (read_known), and when it was lost, what the copy says of your libraries: yours is opened, not
    the default one."""
    return (_kept_libraries() or {}) if settings_lost() else read_known(settings_path())


def _not_listed() -> str:
    """The same for a person, when the copy is lost as well."""
    return "" if _kept_libraries() is not None else (
        " Which libraries you had is not known either: one in a folder of its own is not in the list any more, and "
        "research-brain profiles create NAME --path FOLDER adds it again, with all that is in it.")


def settings_gone() -> str:
    """What to tell a person while that is so."""
    return (f"Your settings are not there: {settings_path()} is missing. So which AI you chose and whether Offline was on is not known: "
            "nothing goes to an AI, and Offline is on. Put the file back from a backup, or choose your AI again in Settings, AI agent." + _not_listed())


# what each file that says where things are says, for what a person is told when it can't be read
SAYS = {"settings.json": "which library is yours, which AI you chose and whether Offline is on",
        "library.json": "where your papers and notes are", "papers.json": "where your PDFs are",
        "linked.json": "which PDFs are in your own folders of papers", "meta.json": "which version of research brain the library is of"}
# and what to do when it is damaged and there is no earlier copy
WITHOUT = {"settings.json": "delete it to start with new settings (your library stays where it is). Offline is on then until you "
                            "turn it off, and nothing goes to an AI until you choose one again in Settings, AI agent. Which library "
                            "is yours is taken from libraries.json beside it. If that is gone too, the default library opens, and a "
                            "library in a folder of its own is no longer in the list: research-brain profiles create NAME --path "
                            "FOLDER adds it again, with all that is in it",
           "library.json": 'write this into it: {"documents": "the full path of the folder with Papers and Notes in it, with / '
                           'between its parts"}',
           "papers.json": 'write this into it: {"folder": "the full path of the folder with your PDFs, with / between its parts"}',
           "linked.json": "delete it, and add your folders of papers again in Settings",
           "meta.json": "delete it (your notes are not in it)"}


NOT_OURS = "is not what research brain keeps there"


class Unreadable(OSError):
    """A file that says how things are is there and can't be read: nothing may be taken for what it says, and nothing may
    be saved over it. held: it can't be opened just now; otherwise what is in it is damaged (wrong: how, when it is JSON
    all the same). str() is for a person."""

    def __init__(self, path: Path, held: bool, wrong: str = "can't be read"):
        super().__init__(errno.EBUSY if held else errno.EILSEQ, "can't be read", str(path))
        self.path, self.held, self.wrong = Path(path), held, wrong

    def __str__(self) -> str:
        said = SAYS.get(self.path.name)
        return ((f"research brain can't open {self.path} just now. Another program may be using it, or your cloud folder "
                 "has not downloaded it yet." if self.held else f"{self.path} is damaged: what is in it {self.wrong}.")
                + (f" It says {said}." if said else ""))

    def at_start(self) -> str:
        """Why the app does not start, and what to do."""
        return f"{self} So research brain does not start, and nothing was changed. " + (
            "Close the other program, or let your cloud folder finish, then open research brain again." if self.held else
            "Put back an earlier copy of it, from a backup or from your cloud service, and open research brain again. If there is "
            f"none, {WITHOUT.get(self.path.name, 'delete it')}.")


class Odd(Unreadable):
    """A file of the library is JSON, but not what the app keeps in it (stateshape.as_ours): someone else's, or changed by hand."""

    def __init__(self, path: Path):
        super().__init__(path, held=False, wrong=NOT_OURS)

    def __str__(self) -> str:
        return (f"{super().__str__()} It is left as it is, and nothing is saved over it. Put back an earlier copy of it, from a backup or "
                "your cloud service. If there is none, move it somewhere else: research brain then starts a new one.")


class Away(Unreadable):
    """A folder of yours is not where `path` says it is: its drive is not connected, or it was moved. Nothing is made in its
    place: that would open as an empty library, and what you write next would go into it."""

    def __init__(self, folder: Path, what: str, path: Path, entry: str, inside: str = "", also: str = ""):
        super().__init__(path, held=True)
        self.folder, self.what, self.entry, self.inside, self.also = Path(folder), what, entry, inside, also

    def __str__(self) -> str:
        try:
            now = f"has no folder named {self.inside} in it" if any(self.folder.iterdir()) else "is empty"
        except OSError:
            now = "can't be found"
        return (f"{self.what} is not where it was: {self.folder} {now}. It may be on a drive that is not connected, or it was moved "
                "or renamed: put it back.")

    def at_start(self) -> str:
        return (f"{self} So research brain does not start, and nothing was changed. Connect the drive, or put the folder back, and "
                f"open research brain again. If it is somewhere else now, write its full path, with / between its parts, "
                f"in {self.path}, at {self.entry}.{self.also} Only if you want to start there with nothing: make that folder"
                + (f", with a folder named {self.inside} in it." if self.inside else "."))


def _whole(v) -> bool:
    """A full path, so that it names the same folder whatever folder the app runs in."""
    try:
        return isinstance(v, str) and Path(v).expanduser().is_absolute()
    except RuntimeError:  # (~somebody)
        return False


def _wrong(name: str, d: dict) -> str:
    """What is not as it should be in a file of SAYS that is JSON, or "". (Nothing, or null, is not set.)"""
    def bad(key, ok, should):
        return "" if not d.get(key) or ok(d[key]) else f'has "{key}": {json.dumps(d[key], ensure_ascii=False)[:200]}, which should be {should}'
    folder, table = "the full path of a folder", (lambda v: isinstance(v, dict))
    if name in ("settings.json", LIBRARIES):
        return (bad("active_profile", lambda v: isinstance(v, str), "a name")
                or bad("profile_paths", lambda v: table(v) and all(_whole(p) for p in v.values() if p), "names, each with the full path of a folder"))
    if name == LIBRARY_CONFIG:
        return bad("documents", _whole, folder)
    if name == "papers.json":
        return bad("folder", _whole, folder)
    if name == "linked.json":
        return (bad("folders", lambda v: isinstance(v, list) and all(map(table, v)), "a list of folders")
                or bad("files", table, "a table of files") or bad("ignored", table, "a table of files"))
    if name == "meta.json" and not isinstance(d.get("schema"), int):
        return 'has no whole number at "schema"'
    return ""


class FolderGone(Unreadable):
    """A folder that held your notes is not there: nothing is put in a new one of its name, which would hide that."""

    def __init__(self, path: Path):
        super().__init__(path, held=True)
        self.what = {"cards": "idea cards", "PDFs": "PDFs"}.get(self.path.name, "notes or regions")

    def __str__(self) -> str:
        return (f"The folder {self.path}, where research brain had {self.what} of yours, is not there. A cloud folder or a disk may "
                "not be connected: put it back. To go on without what was in it, make a new folder of that name there.")


def read_known(path: Path) -> dict:
    """What a file that says how things are holds: {} only when there is none. Raises Unreadable when it is there and
    can't be opened, is damaged or says no such thing (_wrong), and changes nothing (fsio.load_json, before a save, sets a damaged one aside)."""
    try:
        from . import fsio, stateshape  # (paths.py is also loaded on its own, outside the package: then a plain read)
        read = fsio.read_text
    except ImportError:
        stateshape = None

        def read(p):
            return p.read_text(encoding="utf-8")
    try:
        data = json.loads(read(path).removeprefix("\ufeff"))
    except FileNotFoundError:
        return {}
    except (ValueError, RecursionError):
        data = None
    except OSError as e:
        raise Unreadable(path, held=True) from e
    if not isinstance(data, dict):
        raise Unreadable(path, held=False)
    if wrong := _wrong(Path(path).name, data):
        raise Unreadable(path, held=False, wrong=wrong)
    if stateshape and not stateshape.as_ours(path, data):
        raise Unreadable(path, held=False, wrong=NOT_OURS)
    return data


def load_settings(strict: bool = False) -> dict:
    """settings.json ({} when it's missing or not JSON). Read with delete sharing and retried on Windows (fsio), so
    a save in progress never makes it look empty. strict (what a save reads first): a file that can't be opened just
    now raises instead of reading as {}, and one that isn't JSON is set aside (fsio.set_aside), so that a save never
    writes {} plus its change over settings that are still there. In what takes the place of a damaged or lost one Offline is on
    and no AI is chosen: what you had is not known. (What must not take "can't be read" for "not set" asks read_known.)"""
    if strict:
        from . import fsio
        p = settings_path()
        there = p.exists()
        data = fsio.load_json(p)
        if (there and not p.exists()) or settings_lost():
            data.update({**(_kept_libraries() or {}), "offline": True, CHOOSE_AGAIN: True})
            fsio.NOTICES.append(f"Your settings were {'damaged' if there else 'gone'}, so you start with new ones. Offline is on until you "
                                "turn it off in Settings, Permissions, and nothing goes to an AI until you choose one in Settings, AI agent." + _not_listed())
        return data
    try:
        return known_settings()
    except Unreadable:
        return {}


def write_json_atomic(path: Path, data) -> None:
    from . import fsio as _fsio
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(data, ensure_ascii=False, indent=1)
    fd, tmp = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent))  # (only you may read it)
    os.close(fd)
    _fsio.write_atomic(path, text, tmp)


# One writer at a time: requests run on a thread pool, and two saves at once (the citation style while the page
# saved something else) each read the file, then the later write put back the other's old value. A lost update.
_SETTINGS_LOCK = threading.RLock()
_settings_depth = 0


class settings_writer:
    """One writer of settings.json at a time, in this program and across programs: the app and the
    `research-brain` command share the file, and a lock in memory is one program's only. The lock is on
    settings.json.lock beside it (flock; on Windows a locked byte). A save inside a save does not wait for itself.
    If the lock file cannot be opened the save goes on under the lock in memory."""

    def __enter__(self):
        global _settings_depth
        _SETTINGS_LOCK.acquire()
        _settings_depth += 1
        self.fh = None
        if _settings_depth == 1:
            try:
                p = settings_path()
                p.parent.mkdir(parents=True, exist_ok=True)
                self.fh = open(p.with_name(p.name + ".lock"), "a+")
                if os.name == "nt":
                    import msvcrt
                    self.fh.seek(0)
                    while True:
                        try:
                            msvcrt.locking(self.fh.fileno(), msvcrt.LK_LOCK, 1)   # waits 10 s, then raises
                            break
                        except OSError as e:
                            if e.errno not in (errno.EDEADLK, errno.EACCES):
                                raise
                else:
                    import fcntl
                    fcntl.flock(self.fh, fcntl.LOCK_EX)
            except (OSError, ImportError):
                if self.fh is not None:
                    self.fh.close()
                self.fh = None
        return self

    def __exit__(self, *exc):
        global _settings_depth
        _settings_depth -= 1
        if self.fh is not None:
            try:
                if os.name == "nt":
                    import msvcrt
                    self.fh.seek(0)
                    msvcrt.locking(self.fh.fileno(), msvcrt.LK_UNLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(self.fh, fcntl.LOCK_UN)
            except OSError:
                pass
            finally:
                self.fh.close()
        _SETTINGS_LOCK.release()


def save_settings(updates: dict) -> dict:
    """Merge `updates` into settings.json (None deletes a key) and write it atomically."""
    with settings_writer():
        data = load_settings(strict=True)
        for k, v in updates.items():
            if v is None:
                data.pop(k, None)
            else:
                data[k] = v
        write_json_atomic(settings_path(), data)
        _keep_libraries(data)
    _note_saved()  # (not under the lock: Windows lets nobody write what is locked)
    return data


def valid_profile(name: str) -> bool:
    return bool(PROFILE_RE.match(name or ""))


def _has_notes(vault: Path) -> bool:
    try:
        return any((vault / "notes").glob("*.md"))
    except OSError:
        return False


def profile_path(name: str, settings: dict | None = None) -> Path:
    """Where profile `name` lives: a custom path from settings["profile_paths"], else <data>/profiles/<name>.
    The legacy ./vault is the default profile's path until it is moved (see resolve())."""
    if not valid_profile(name):
        raise ValueError("Profile names use lowercase letters, digits, - and _ (at most 40 characters)")
    settings = known_settings() if settings is None else settings
    custom = (settings.get("profile_paths") or {}).get(name)
    if custom:
        return Path(custom).expanduser()
    std = user_data_dir() / "profiles" / name
    if name == DEFAULT_PROFILE and use_legacy(settings, std):
        return legacy_vault()
    return std


def use_legacy(settings: dict, std_default: Path) -> bool:
    """Keep using ./vault (pre-0.6 layout) when it holds notes and the default profile has none yet."""
    if settings.get("legacy_vault_moved") or not is_source_checkout():
        return False
    return _has_notes(legacy_vault()) and not _has_notes(std_default)


@dataclass
class Resolved:
    vault: Path
    profile: str            # profile name, or "" when the vault was given explicitly
    source: str             # "vault" (RB_VAULT/--vault), "profile" (RB_PROFILE/--profile), "settings", "default"
    pinned: bool = False    # an explicit vault: profiles can't be switched from the UI
    legacy: bool = False    # the pre-0.6 ./vault in the app folder
    notices: list[str] = field(default_factory=list)

    def as_dict(self) -> dict:
        return {"vault": str(self.vault), "profile": self.profile, "source": self.source, "pinned": self.pinned,
                "legacy": self.legacy, "notices": list(self.notices), "data_dir": str(user_data_dir())}


def resolve(vault: str | os.PathLike | None = None, profile: str | None = None) -> Resolved:
    """Decide which vault this run uses (see the module docstring for the order). Raises Unreadable when the settings
    that say which are there and can't be read: another library than yours is not opened."""
    explicit = str(vault) if vault else os.environ.get("RB_VAULT", "").strip()
    if explicit:
        return Resolved(Path(explicit).expanduser(), "", "vault", pinned=True)
    _note_saved()  # (saved by an earlier version)
    settings = known_settings()
    if settings_path().exists():
        _keep_libraries(settings)
    name, source = (profile or os.environ.get("RB_PROFILE", "").strip()), "profile"
    if not name:
        name, source = str(settings.get("active_profile") or ""), "settings"
    if not name:
        name, source = DEFAULT_PROFILE, "default"
    notices: list[str] = []
    if not valid_profile(name):
        notices.append(f"Ignored invalid profile name {name!r}; using {DEFAULT_PROFILE!r}.")
        name = DEFAULT_PROFILE
    path = profile_path(name, settings)
    legacy = name == DEFAULT_PROFILE and path == legacy_vault()
    if legacy:
        notices.append(f"Using your library in the app folder ({path}). It keeps working there; to move it to "
                       f"{user_data_dir() / 'profiles' / DEFAULT_PROFILE} (safe from app updates), stop the app "
                       "and run: research-brain move-legacy-vault")
    return Resolved(path, name, source, legacy=legacy, notices=notices)


# ---------------------------------------------------------------- the documents folder
LIBRARY_CONFIG = "library.json"   # <library>/state/library.json: {"documents": "<folder>"}
DOCS_MARKER = ".research-brain.json"  # in the documents folder: which library it belongs to


def documents_folder() -> Path:
    """The user's Documents folder. On Windows it is asked of Windows: with OneDrive backing up Documents
    (on by default on many PCs) it is ~/OneDrive/Documents, and ~/Documents is missing or a leftover that File
    Explorer doesn't show as Documents. Elsewhere, ~/Documents."""
    if os.name == "nt":
        try:
            import ctypes
            from ctypes import wintypes

            class GUID(ctypes.Structure):
                _fields_ = [("Data1", wintypes.DWORD), ("Data2", wintypes.WORD), ("Data3", wintypes.WORD),
                            ("Data4", ctypes.c_ubyte * 8)]
            # FOLDERID_Documents {FDD39AD0-238F-46AF-ADB4-6C85480369C7}
            fid = GUID(0xFDD39AD0, 0x238F, 0x46AF, (ctypes.c_ubyte * 8)(0xAD, 0xB4, 0x6C, 0x85, 0x48, 0x03, 0x69, 0xC7))
            out = ctypes.c_wchar_p()
            shell32, ole32 = ctypes.windll.shell32, ctypes.windll.ole32
            if shell32.SHGetKnownFolderPath(ctypes.byref(fid), 0, None, ctypes.byref(out)) == 0:
                try:
                    if out.value:
                        return Path(out.value)
                finally:
                    ole32.CoTaskMemFree(out)
        except Exception:
            pass
    return Path.home() / "Documents"


def default_documents_dir(vault: Path) -> Path:
    """Where a library's documents (papers, notes, questions, highlights, topics, PDFs; app/layout.py) go
    when nothing was chosen: ~/Documents/research brain for a profile in the normal data folder ("research
    brain (<profile>)" for other profiles), so they are easy to find; the library folder itself otherwise
    (RB_DATA_DIR, RB_VAULT, a profile in a folder you chose, tests). RB_DOCUMENTS_DIR picks one outright."""
    env = os.environ.get("RB_DOCUMENTS_DIR", "").strip()
    if env:
        return Path(env).expanduser()
    vault = Path(vault)
    docs = documents_folder()
    managed = not os.environ.get("RB_DATA_DIR", "").strip() and not os.environ.get("RB_VAULT", "").strip()
    try:
        managed = managed and vault.resolve().parent == (user_data_dir() / "profiles").resolve()
    except OSError:
        managed = False
    if not managed or not docs.is_dir():
        return vault
    base = docs / ("research brain" if vault.name == DEFAULT_PROFILE else f"research brain ({vault.name})")
    cand, i = base, 2
    while _taken(cand, vault):  # a folder of that name that isn't this library's: pick another name
        cand, i = base.with_name(f"{base.name} {i}"), i + 1
    return cand


def _taken(folder: Path, vault: Path) -> bool:
    if not folder.exists():
        return False
    try:
        mark = json.loads((folder / DOCS_MARKER).read_text(encoding="utf-8"))
        return Path(mark.get("library", "")).resolve() != Path(vault).resolve()
    except FileNotFoundError:
        return any(folder.iterdir())
    except OSError as e:
        raise Unreadable(folder / DOCS_MARKER, held=True) from e
    except (ValueError, AttributeError):
        return any(folder.iterdir())  # an existing folder with things in it, not made by research brain


def documents_dir(vault: Path) -> Path:
    """The documents folder of the library at `vault`: as recorded in state/library.json, else the default. Raises
    Unreadable when that file is there and can't be read: the default is another folder, with none of your notes in it."""
    d = read_known(Path(vault) / "state" / LIBRARY_CONFIG).get("documents")
    return Path(d).expanduser() if d else default_documents_dir(vault)


def _holds(folder: Path, names) -> bool:
    return any(os.path.exists(os.path.join(folder, n)) for n in names)


PLACES = "places.json"  # <library>/.index/places.json: a copy of the two files that say where your own folders are


def keep_places(vault: Path) -> None:
    """Copy library.json and papers.json into .index, for put_back_places."""
    copy = Path(vault) / ".index" / PLACES
    try:
        now = {n: d for n in (LIBRARY_CONFIG, "papers.json") if (d := read_known(Path(vault) / "state" / n))}
        if not copy.exists() or read_known(copy) != now:
            write_json_atomic(copy, now)
    except OSError as e:
        log(f"{copy} could not be written: {type(e).__name__}")


def put_back_places(vault: Path) -> None:
    """At a start: when one of the two is gone, it is written again as it was. Without it the default folder would be opened,
    with none of your notes in it, and recorded as yours."""
    try:
        kept = read_known(Path(vault) / ".index" / PLACES)
    except Unreadable:
        return
    for name in (LIBRARY_CONFIG, "papers.json"):
        p = Path(vault) / "state" / name
        from . import fsio
        if isinstance(kept.get(name), dict) and not os.path.lexists(p) and not fsio.evicted(p):
            write_json_atomic(p, kept[name])
            said = f"{p} was gone. It says {SAYS[name]}, and was written again as it was."
            log(said)
            fsio.NOTICES.append(said)


def check(vault: Path) -> None:
    """Raises Unreadable when a file that says where the library's things are can't be read, or a folder it names is not
    there (before anything is opened, or made). A folder that was in use is never empty: the one a drive was mounted on is."""
    from . import papers, privacy
    from .layout import DOC_DIRS, PDFS_DIR
    vault = Path(vault)
    mine = (load_settings().get("profile_paths") or {}).items()
    name = next((n for n, p in mine if p and Path(p).expanduser() == vault), None)
    if name and not _holds(vault, ("state", "text", "notes")):
        raise Away(vault, f"The library {name}", settings_path().with_name(LIBRARIES) if settings_lost() else settings_path(), f'"profile_paths", "{name}"', "state",
                   ' If state/library.json in it has the old place too, at "documents", write the new one there as well.')
    known = {n: read_known(vault / "state" / n) for n in (LIBRARY_CONFIG, "papers.json", "linked.json", "meta.json")}
    docs, pdfs = known[LIBRARY_CONFIG].get("documents"), known["papers.json"].get("folder")
    if docs and Path(docs).expanduser() != vault and not _holds(Path(docs).expanduser(), (*DOC_DIRS, DOCS_MARKER)):
        raise Away(Path(docs).expanduser(), "The folder with your papers and notes", vault / "state" / LIBRARY_CONFIG, '"documents"', "Notes")
    if pdfs:
        folder, had = Path(pdfs).expanduser(), privacy.folder_had(vault, PDFS_DIR)
        if not os.path.isdir(folder) or had and not papers.holds_any(folder):
            raise Away(folder, papers.WHAT, vault / "state" / "papers.json", '"folder"', papers.REMOVED if had else "")


def remember_documents_dir(vault: Path, docs: Path) -> None:
    """Record the documents folder (so it never changes behind the user's back) and mark it as this
    library's."""
    vault, docs = Path(vault), Path(docs).absolute()
    cfg = vault / "state" / LIBRARY_CONFIG
    known = read_known(cfg).get("documents")
    if docs.resolve() != vault.resolve():
        docs.mkdir(parents=True, exist_ok=True)
        mark = docs / DOCS_MARKER
        if not mark.exists():
            write_json_atomic(mark, {"library": str(vault), "what": "research brain's papers, notes, questions "
                                     "and highlights. The app's own data is in the library folder named here."})
    if known != str(docs):  # last: a folder that is recorded has been there (check)
        write_json_atomic(cfg, {"documents": str(docs)})


# ---------------------------------------------------------------- storage log
def log(message: str) -> None:
    """Append one line to <data dir>/storage.log (vault moves, migrations, imports). Never raises."""
    import datetime as _dt
    try:
        d = user_data_dir()
        d.mkdir(parents=True, exist_ok=True)
        stamp = _dt.datetime.now().astimezone().isoformat(timespec="seconds")
        with (d / "storage.log").open("a", encoding="utf-8", newline="\n") as f:
            f.write(f"{stamp} {message}\n")
    except OSError:
        pass


# ---------------------------------------------------------------- moving the legacy ./vault
class MoveError(RuntimeError):
    pass


def _tree_stats(root: Path) -> tuple[int, int]:
    files = size = 0
    for p in root.rglob("*"):
        if p.is_file() and not p.is_symlink():
            files += 1
            size += p.stat().st_size
    return files, size


def move_legacy_vault() -> Path:
    """Move the pre-0.6 ./vault into <data dir>/profiles/default, safely:

    1. copy it to a temporary folder next to the destination,
    2. check the copy has the same number of files and bytes,
    3. rename the copy into place,
    4. rename the old folder to vault.moved-<timestamp> (kept, not deleted; remove it yourself later),
    5. record legacy_vault_moved in settings.json and log it.
    The server must not be running (the CLI checks the port first). Returns the new vault path."""
    import datetime as _dt
    import shutil
    src = legacy_vault()
    dst = user_data_dir() / "profiles" / DEFAULT_PROFILE
    if not _has_notes(src):
        raise MoveError(f"There is no library with notes at {src} to move.")
    if dst.exists():
        if _tree_stats(dst)[0]:
            raise MoveError(f"{dst} already holds files; not overwriting it. Move or rename it first.")
        shutil.rmtree(dst)  # only empty folders
    tmp = dst.with_name(f".{dst.name}.moving")
    if tmp.exists():
        shutil.rmtree(tmp)
    tmp.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(src, tmp, symlinks=True)
    if _tree_stats(src) != _tree_stats(tmp):
        shutil.rmtree(tmp, ignore_errors=True)
        raise MoveError("The copy doesn't match the original (file count or size differs); nothing was changed.")
    try:
        from . import fsio as _fsio  # Windows: retried while a scanner or sync client holds the file
        _fsio.replace(tmp, dst)
    except ImportError:  # loaded on its own, outside the package
        tmp.replace(dst)
    stamp = _dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    old = src.with_name(f"vault.moved-{stamp}")
    try:
        from . import fsio as _fsio  # Windows: retried while a scanner or sync client holds the folder
        _fsio.replace(src, old)
    except ImportError:  # loaded on its own, outside the package
        src.replace(old)
    save_settings({"legacy_vault_moved": str(dst), "move_legacy_on_start": None})
    log(f"moved legacy vault {src} -> {dst} (old copy kept at {old})")
    return dst


if __name__ == "__main__":  # used by scripts/vault_backup.sh:  python3 src/research_brain/paths.py [--documents VAULT]
    if len(sys.argv) == 3 and sys.argv[1] == "--documents":
        print(documents_dir(Path(sys.argv[2])))
    else:
        print(resolve().vault)
