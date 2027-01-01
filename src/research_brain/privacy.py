"""Privacy of your own ideas: which items may be sent to an AI agent, and the one check every send passes.

Data leaves this computer in two ways only: through an AI agent (the CLI or model server the user chose,
which may talk to a cloud provider) and through exports the user makes. GitHub never sees the vault.
This module decides what is *private* and enforces it.

What is private
---------------
    is_private(item)   `private: true` in the item (frontmatter), or the item's type is in the library's
                       "private by default" set and it has no explicit `private: false`. Defaults:
                       {"question", "note", "fragment"}: what you write as an item of its own (notes, also
                       ones attached to a paper, questions, highlights) is private until you mark it shareable;
                       papers (published work) are shareable, with what you write in their own panel (Your summary,
                       Notes): that belongs to the paper, goes with it, and is private when the paper is. A fragment or note attached to a private parent is private too (the
                       parent wins over the child's own `private: false`). If the check itself can't be made
                       (the library couldn't be read), everything counts as private and nothing is sent.
    allow_ai(item, agent)   False for a private item, unless the agent is a local model server
                       (kind "local-server") and the setting `private_ok_for_local_ai` is on (default off).
    filter_for_ai(items, agent)   the items allow_ai lets through, in order (a convenience; the context
                       builders and agent tools call allow_ai / is_private_id item by item).

Settings live in the library (vault/state/privacy.json), so they move with it and survive a browser change:
    {"private_by_default": ["fragment", "note", "question"], "private_ok_for_local_ai": false, "defaults": 2}
A library saved with the first defaults (["note", "question"], no "defaults") gets the current ones.

The choke point
---------------
    guard_prompt(text, agent, *, sources=None)
        Raises PrivacyError ("This includes private notes…") if any private item's id or text is in `text`.
        Called by the agents layer (app/agents/__init__.py) on every outgoing prompt, whatever path built
        it: plain asks, streams, every turn of the universal Research loop, the Claude native Research
        path's context and each tool result it hands the model. Context builders filter first
        (allow_ai, is_private_id), so the guard is the backstop that catches what they missed.

        How it detects a leak, fast (a 50k-character prompt against 2,000 private items in well under
        20 ms), using an index that is rebuilt when the library changes:
          ids      a private id inside [[...]] (a wikilink or a context heading), or bare when the id has
                   at least three hyphen-separated parts (a bare one-word id such as "plasma" would match
                   ordinary prose);
          text     every private item's text (title, summary, notes, properties, quote, its own full text)
                   is normalised (words(): one form for wrapped, hyphenated, accented or marked-up text) and cut into overlapping 8-word shingles, which are
                   hashed. The outgoing text is shingled the same way; two or more NON-overlapping matching
                   shingles from the same private item (so at least 16 copied words, or two separate 8-word
                   runs) is a leak. Shingles with fewer than 4 specific words (stop words and generic
                   academic words such as "paper", "propose", "method", "results" don't count) are never
                   indexed, so shared stock phrases ("in this paper we propose a novel method …") don't
                   trigger it. A fragment's quote from a
                   shareable paper is the paper's text, not the user's, and is not fingerprinted. Words of a shareable
                   paper that a private note, highlight or idea card quotes are the paper's too: see _unpublished().
    scrub(text)   replaces [[links]] to private notes (by id or title) with "[[a private note]]", so a shareable
                   note that links to a private idea doesn't reveal its title or id. The agents layer scrubs
                   before it guards.

Audit log
---------
    log_send(agent, purpose, item_ids, n_chars)   one JSON line per send in vault/state/ai_log.jsonl: time,
        agent id/name/kind, model, purpose, the library ids in the prompt, and its size. Never any content.
        Rotated at 5 MB (ai_log.1.jsonl keeps the previous file). GET /api/privacy/log reads it.
    log_reply(agent, n_chars)   one JSON line per answer in vault/state/ai_replies.jsonl: time, agent id,
        the purpose of that agent's latest send (its request), and the answer's size. Never any content.
        Rotated like the audit log. AI usage (app/budget.py) counts what came back from it.

Nothing here imports numpy or the web stack.
"""
from __future__ import annotations

import array
import base64
import bisect
import collections
import contextlib
import datetime as dt
import errno
import functools
import hashlib
import html
import itertools
import json
import os
import re
import sys
import threading
import time
import unicodedata
from pathlib import Path
from urllib.parse import parse_qsl, unquote

from . import applog, paths

SETTINGS_FILE = "privacy.json"
LOG_FILE = "ai_log.jsonl"
REPLY_FILE = "ai_replies.jsonl"
SEEN_FILE = "private_seen.json"  # what was private when last seen: {id: the names links use for it}, see _rebuild()
LOST_FILE = "private_lost.json"  # hashes of the words of private items whose files went away, see files_changed()
CARDS_AWAY = "cards/ is away"  # in the list of what the library has (note_had), while the folder of private idea cards is not there
UNKNOWN = "?"  # in it, once it was damaged or lost: there were more, and which is not known
LOG_MAX_BYTES = int(os.environ.get("RB_AI_LOG_MAX_BYTES", str(5 * 1024 * 1024)))
DEFAULT_PRIVATE = ("fragment", "note", "question")
OLD_DEFAULT_PRIVATE = ["note", "question"]  # before "defaults": 2: attached notes and highlights were shareable
DEFAULTS_VERSION = 2
# web_search: the agent may search the web when you turn on the globe by a question (any chat); off by default
# web_with_attachments: you confirmed once that attached library items may share a session with web search
DEFAULTS = {"private_by_default": list(DEFAULT_PRIVATE), "private_ok_for_local_ai": False, "web_search": False,
            "web_with_attachments": False}
# Kinds the settings page offers. "note" = a standalone note. Other agents may add types; any type in the
# library is offered too (see kinds()).
KNOWN_KINDS = ("note", "question", "paper", "fragment")
# what holds while the settings can't be read, and after they were damaged: nothing that needs a permission
CLOSED = {**DEFAULTS, "private_by_default": sorted(KNOWN_KINDS)}
SHINGLE = 8
MIN_MATCHES = 2
MAX_EXPLAIN = 40            # shareable papers looked in for the words of one match, see _unpublished()
MAX_NAMES = 20              # names remembered for links to one private item
RECHECK_SECONDS = 2.0       # how often the full library signature is re-read when nothing else changed
REDACTED = "[[a private note]]"


try:  # PrivacyError is an AgentError, so every path that already reports agent errors reports this one
    from .agents.base import AgentError as _AgentError
except Exception:  # pragma: no cover
    _AgentError = RuntimeError


class PrivacyError(_AgentError):
    """An outgoing prompt contained private material; nothing was sent."""

    def __init__(self, message: str, ids: list[str] | None = None):
        super().__init__(message)
        self.ids = list(ids or [])


# ---------------------------------------------------------------- configuration
_lock = threading.RLock()
_store = None
_settings_cache: dict | None = None
_settings_rev = 0
_held_at: float | None = None  # when the settings could last not be read (tried again after RECHECK_SECONDS)
_missing = False            # they could not be read because their file is not there, though this library had one
_odd = ""                   # what to tell when they could not because it holds something else than settings
_settings_last: dict | None = None  # as they were last read or saved
_settings_file: tuple | None = None  # the time and size of their file then
_settings_at = 0.0          # when that was last looked at
_index: dict = {}           # see _rebuild()
_folders_were: list | None = None  # see _look_now()
_item_cache: dict = {}      # id -> (key, frozenset of shingle hashes)
_checked_at = 0.0
_log_lock = threading.Lock()
_lost_read: tuple = ((), {}, None, None)  # which private_lost.json was read last, what it holds, what of it is still lost, and the words of that (_lost_index)
_against_cache: dict = {}  # (lost id, id) -> what _against() found, and for which texts
_lost_lock = threading.RLock()  # (not _lock: the index calls files_changed while it holds its own)


def configure(store) -> None:
    """Point the module at the library being served (app/server.py does this at start-up)."""
    global _store, _settings_cache, _settings_last, _held_at, _index, _item_cache, _checked_at, _folders_were, _settings_file
    with _lock:
        _store = store
        _settings_cache = _settings_last = _settings_file = _held_at = _folders_were = None
        _index = {}
        _item_cache = {}
        _against_cache.clear()
        _checked_at = 0.0


def configured() -> bool:
    return _store is not None


def _state_dir() -> Path | None:
    if _store is None:
        return None
    d = Path(_store.root) / "state"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _had(state: Path, name: str) -> bool:
    """Whether this library has had the state file `name` (_mark): when it is not there now, it was lost."""
    return name in _strings(paths.read_known(state / "meta.json").get("had")) or any(state.glob(f"{name}.corrupt-*"))


def _mark(state: Path, name: str) -> None:
    """Remember in meta.json that the library has the state file `name`."""
    note_had(state, lambda had: had if name in had else [*had, name])


def note_had(state: Path, change) -> None:
    """Change the list in meta.json of what the library has (change: the list -> the new one)."""
    p = state / "meta.json"
    try:
        meta = paths.read_known(p)
        if "schema" in meta and (now := change(had := _strings(meta.get("had")))) != had:
            paths.write_json_atomic(p, {**meta, "had": now})
    except OSError as e:  # the next time it is read or saved
        print(f"[research_brain] privacy: couldn't note in meta.json what the library has: {type(e).__name__}")


def folder_had(root: Path, name: str) -> bool:
    """Whether the library's folder `name` (Topics, PDFs) held something of yours when last looked at, or whatever else
    note_folder was told of. (Not known: it did.)"""
    try:
        return _had(Path(root) / "state", name)
    except OSError:
        return True


def note_folder(root: Path, name: str, held: bool) -> None:
    """Remember that it does, or no more."""
    note_had(Path(root) / "state", lambda had: had if (name in had) == held else [n for n in had if n != name] + [name] * held)


def cards_had(root: Path) -> list[str]:
    """The papers whose files had private idea cards in them when last read (_private_cards)."""
    try:
        return [n[6:-5] for n in _strings(paths.read_known(Path(root) / "state" / "meta.json").get("had")) if n.startswith("cards/") and n != CARDS_AWAY]
    except OSError:
        return []


def _settings_there() -> tuple | None:
    if _store is None:
        return None
    try:
        st = os.stat(Path(_store.root) / "state" / SETTINGS_FILE)
        return st.st_mtime_ns, st.st_size
    except OSError:
        return None


def _look_at_settings() -> None:
    """Have the settings read again when their file is another one than was read, is gone, or could not be read."""
    global _settings_cache, _settings_rev, _settings_at, _held_at
    with _lock:
        _settings_at = time.monotonic()
        if _settings_cache is not None and _settings_there() != _settings_file:
            _settings_cache = None
            _settings_rev += 1
        if _settings_cache is None:
            _held_at = None


def settings() -> dict:
    """The library's privacy settings, defaults filled in. While their file can't be read (on_hold), the closed ones: not
    kept, so that yours hold again as soon as it can."""
    global _settings_cache, _settings_last, _settings_file, _held_at, _missing, _odd, _checked_at
    with _lock:
        if _settings_cache is not None and time.monotonic() - _settings_at >= RECHECK_SECONDS:
            _look_at_settings()
        if _settings_cache is None and (_held_at is None or time.monotonic() - _held_at >= RECHECK_SECONDS):
            try:
                there = _settings_there()
                _settings_cache = _settings_last = _read_settings()
                _settings_file, _held_at, _checked_at = there, None, 0.0
            except OSError as e:
                print(f"[research_brain] privacy: {SETTINGS_FILE} can't be read: {applog.why(e)}")
                _held_at, _missing = time.monotonic(), e.errno in (errno.ENOENT, errno.ENOSPC)  # (set aside, disk full)
                _odd = str(e) if isinstance(e, paths.Odd) else ""
        out = CLOSED if _settings_cache is None else _settings_cache
        return dict(out, private_by_default=list(out["private_by_default"]))


def unread() -> str:
    """What to tell you while idea cards, or the text of a private paper, can't be read, or "" (as of the last look: this one
    doesn't wait)."""
    return _index.get("unread", "")


def on_hold() -> str:
    """What to tell you while the settings can't be read (then everything is private and nothing is sent), or ""."""
    settings()
    if _held_at is None:
        return ""
    if _odd:
        return f"{_odd} It holds your permissions: until then everything counts as private, nothing goes to an AI and nothing is searched on the web."
    if _missing:
        return (f"Your permissions are not there: {SETTINGS_FILE} is missing from {Path(_store.root) / 'state'}. Until it is back, "
                "everything counts as private: nothing goes to an AI and nothing is searched on the web. Put it back from a backup "
                "or your cloud service, or choose your permissions again in Settings, Permissions.")
    return (f"Your permissions can't be read just now: research brain can't open {SETTINGS_FILE} in {Path(_store.root) / 'state'}. "
            "Another program may be using it, or your cloud folder has not downloaded it yet. Until it can be opened, "
            "everything counts as private: nothing goes to an AI and nothing is searched on the web. Then your own "
            "settings hold again.")


def _read_settings() -> dict:
    """The settings as their file has them. Raises OSError when it is there and can't be opened, FileNotFoundError when this
    library had one and it is gone. A damaged one is set aside, and the closed settings take its place (when they can't be
    saved, it is gone): what you had marked as private by default is not known any more."""
    d = _state_dir()
    if d is None:
        return _settings_from({})
    from . import fsio
    p = d / SETTINGS_FILE
    there = p.exists() or fsio.evicted(p)
    if not there and (_settings_file or _had(d, SETTINGS_FILE)):  # (meta.json may have gone with it)
        raise FileNotFoundError(errno.ENOENT, "it is not there any more", str(p))
    data = fsio.load_json(p)
    if not p.exists() and (there or _had(d, SETTINGS_FILE)):  # (or it came, damaged, since the look above)
        there, data = True, dict(CLOSED, defaults=DEFAULTS_VERSION)
        from .paths import write_json_atomic
        write_json_atomic(p, data)
        getattr(_store, "notices", []).append(
            f"Your permissions ({SETTINGS_FILE}) were damaged. Until you choose them again in Settings, Permissions, every "
            "kind of item is private by default, and the AI may not search the web.")
    if there:
        _mark(d, SETTINGS_FILE)
    return _settings_from(data)


def _settings_from(data: dict) -> dict:
    """What a privacy.json holds, defaults filled in."""
    out = {"private_by_default": list(DEFAULTS["private_by_default"]),
           "private_ok_for_local_ai": bool(DEFAULTS["private_ok_for_local_ai"]),
           "web_search": bool(DEFAULTS["web_search"])}
    if isinstance(data.get("web_search"), bool):
        out["web_search"] = data["web_search"]
    out["web_with_attachments"] = bool(data.get("web_with_attachments", False))
    kinds = data.get("private_by_default")
    if isinstance(kinds, list):
        kinds = sorted({str(k).strip().lower() for k in kinds if str(k).strip()})
        # saved with the first defaults and never changed since: those were the defaults, not a choice
        if not (kinds == OLD_DEFAULT_PRIVATE and data.get("defaults") is None):
            out["private_by_default"] = kinds
    if isinstance(data.get("private_ok_for_local_ai"), bool):
        out["private_ok_for_local_ai"] = data["private_ok_for_local_ai"]
    return out


def confirm_again(state: Path) -> None:
    """Takes "my own writing may go along with a web search" and "send my weeks to the AI without asking" out of a
    library that comes from a file: the app asks each person that once, and whoever said yes there may be someone else.
    The rest of its settings stay."""
    from . import fsio
    for p, answer in ((state / SETTINGS_FILE, "web_with_attachments"), (state / "weeks" / "settings.json", "hosted_ok")):
        data = fsio.load_json(p)
        if data.pop(answer, None):
            fsio.write_atomic(p, json.dumps(data, indent=1))


def settings_in(state: Path) -> dict:
    """The settings in a library's state folder, for one that is not the library in use."""
    from . import fsio
    return _settings_from(fsio.load_json(state / SETTINGS_FILE))


def more_open(state: Path) -> list[str]:
    """What the privacy.json in a library's state folder allows beyond a new library's settings, in plain words: told
    when a library comes from a file, since the person who opened it to all this may be someone else."""
    s = settings_in(state)
    words = {"note": "notes", "question": "questions", "fragment": "highlights"}
    shared = [words[k] for k in ("note", "question", "fragment") if k not in s["private_by_default"]]
    return ([f"the AI may read new {' and '.join(shared)} of yours unless you mark them private"] if shared else []) + [
        said for key, said in (("web_search", "the AI may search the web"),
                               ("private_ok_for_local_ai", "an AI on this computer may read private items")) if s[key]]


def save_settings(private_by_default=None, private_ok_for_local_ai=None, web_search=None, web_with_attachments=None) -> dict:
    """Change the settings (None keeps a value). Returns the new settings. Raises OSError, with nothing changed, when the
    ones you have can't be read: what is saved is those with the change. When their file is gone, the last ones known, else the
    closed ones, take its place."""
    global _settings_cache, _settings_last, _settings_file, _settings_rev, _held_at
    with _lock:
        try:
            cur = _read_settings()
        except FileNotFoundError:
            cur = _settings_from(_settings_last or CLOSED)
        if private_by_default is not None:
            if not isinstance(private_by_default, (list, tuple, set)):
                raise ValueError("private_by_default must be a list of types")
            kinds = sorted({str(k).strip().lower() for k in private_by_default if str(k).strip()})
            if any(not re.fullmatch(r"[a-z][a-z0-9_-]{0,30}", k) for k in kinds):
                raise ValueError("private_by_default holds type names such as note, question, paper, fragment")
            cur["private_by_default"] = kinds
        if private_ok_for_local_ai is not None:
            cur["private_ok_for_local_ai"] = bool(private_ok_for_local_ai)
        if web_search is not None:
            cur["web_search"] = bool(web_search)
        if web_with_attachments is not None:
            cur["web_with_attachments"] = bool(web_with_attachments)
        cur["defaults"] = DEFAULTS_VERSION
        d = _state_dir()
        if d is not None:
            from .paths import write_json_atomic
            write_json_atomic(d / SETTINGS_FILE, cur)
            _mark(d, SETTINGS_FILE)
        _settings_cache = _settings_last = cur
        _settings_file, _held_at = _settings_there(), None
        _settings_rev += 1
        _approved.clear()
        return settings()


def kinds() -> list[str]:
    """Types the settings page offers: the known ones plus any other type in the library."""
    seen = list(KNOWN_KINDS)
    for t in sorted((_fresh_index().get("types") or set())):
        if t not in seen:
            seen.append(t)
    return seen


def version() -> tuple:
    """Changes whenever what counts as private may have changed (for caches such as /api/graph)."""
    idx = _fresh_index()
    return (_settings_rev, idx.get("key"), len(idx.get("private") or ()))


# ---------------------------------------------------------------- is it private?
_FALSE = {"false", "no", "n", "0", "off", "shared", "shareable", "public"}


def explicit_flag(item: dict) -> bool | None:
    """The item's own `private` value (True/False), or None when it doesn't say. A value that is not understood is a yes: you
    wrote it to lock something. `Private:` in a file is the same word (as Obsidian has it)."""
    if not isinstance(item, dict):
        return None
    v = item["private_explicit"] if "private_explicit" in item else item.get("private")
    if v is None:
        ex = item.get("_extra")
        if isinstance(ex, dict):
            v = ex.get("private")
            said = {_yes(x) for k, x in ex.items() if str(k).lower() == "private"} - {None}
            return None if not said else True in said
    return _yes(v)


def _yes(v) -> bool | None:
    if v is None or isinstance(v, bool):
        return v
    if isinstance(v, (int, float)):
        return bool(v)
    if isinstance(v, str):
        s = v.strip().lower()
        return None if not s else s not in _FALSE
    if isinstance(v, (list, tuple, set)):
        said = {_yes(x) for x in v} - {None}
        return None if not said else True in said
    return True


def _own(item: dict, kinds_set: set) -> bool:
    """Private by the item's own flag or type default, ignoring its parent."""
    if item.get("_yaml_error"):  # its properties can't be read, so nor can whether you marked it private
        return True
    flag = explicit_flag(item)
    if flag is not None:
        return flag
    # a note of yours from Zotero hangs on its paper as a fragment, but it is a note, not a highlight; and what you typed on
    # a paper here without a quote is a note too, shareable only when highlights are as well
    typ = str(item.get("type") or "note").lower()
    typed = typ == "fragment" and not str(item.get("quote") or "").strip() and not item.get("zotero_key")
    kinds = {"note"} if item.get("zotero_note") else {typ, "note"} if typed else {typ}
    return not kinds.isdisjoint(kinds_set)


def _compute(item: dict, by_id: dict, kinds_set: set, depth: int = 0) -> bool:
    parent = str(item.get("parent") or "").strip()
    if parent and depth < 4:
        p = by_id.get(parent)
        if p is not None and _compute(p, by_id, kinds_set, depth + 1):
            return True
    return _own(item, kinds_set)


def alone(root: Path, item: dict) -> bool:
    """Private by what the item itself says and is in the library at `root`, whatever it hangs on. When that can't be told: yes."""
    try:
        return _own(item, set(_settings_from(paths.read_known(Path(root) / "state" / SETTINGS_FILE))["private_by_default"]))
    except OSError:
        return True


def seen(root: Path, nid: str) -> bool:
    """Whether this id was private when the library was last looked at (see _rebuild). When that can't be told: yes."""
    try:
        known = paths.read_known(Path(root) / "state" / SEEN_FILE)
        return nid in known or UNKNOWN in known
    except OSError:
        return True


def is_private(note_or_item: dict) -> bool:
    """True if the item must not be sent to an AI agent or exported by default (see the module docstring)."""
    if not isinstance(note_or_item, dict):
        return False
    kinds_set = set(settings()["private_by_default"])
    if _held_at is not None:
        return True
    parent = str(note_or_item.get("parent") or "").strip()
    if parent:
        idx = _fresh_index()
        if parent in (idx.get("private") or ()):
            return True
        if not idx.get("by_id") and _store is not None:  # no index (yet): read the parent itself
            try:
                if _compute(_store.get(parent), {}, kinds_set, 1):
                    return True
            except Exception:
                pass
    return _own(note_or_item, kinds_set)


def is_private_id(nid: str) -> bool:
    idx = _fresh_index()
    if str(nid or "") in (idx.get("private") or ()):
        return True
    if idx.get("failed"):  # couldn't tell: everything but a paper counts as private
        n = (idx.get("by_id") or {}).get(str(nid or ""))
        return not (n and n.get("type") == "paper" and explicit_flag(n) is not True)
    return False


def private_ids() -> frozenset:
    return frozenset(_fresh_index().get("private") or ())


def was_private(store, nid: str) -> bool:
    """Whether a new item of this id takes the place of one that was private when it was deleted (see _rebuild)."""
    try:
        return store is _store and nid in _load_seen()
    except OSError:  # can't tell: private until you say otherwise
        return True


def gone_titles() -> list[str]:
    """The titles of private items that are in the library no more (see _rebuild)."""
    idx = _fresh_index()
    by_id = idx.get("by_id") or {}
    return [t for t, i in (idx.get("titles") or {}).items() if i not in by_id]


def local_exception(agent) -> bool:
    """True when this agent may see private items: a model that runs on this computer, with the setting on."""
    return settings()["private_ok_for_local_ai"] and on_this_computer(agent)


def on_this_computer(agent) -> bool:
    """Whether the agent's model runs here, so that nothing asked of it leaves (Backend.runs_here)."""
    try:
        return getattr(agent, "kind", "") == "local-server" and getattr(agent, "runs_here", lambda: True)()
    except Exception:  # can't tell
        return False


def allow_ai(item, agent) -> bool:
    """May this item (a note dict, or a note id) go to this agent?"""
    if isinstance(item, str):
        priv = is_private_id(item)
    else:
        priv = is_private(item)
    return not priv or local_exception(agent)


def filter_for_ai(items, agent) -> list:
    """The items (note dicts or ids) that allow_ai lets through, in order."""
    if local_exception(agent):
        return list(items)
    return [x for x in items if allow_ai(x, agent)]


# ---------------------------------------------------------------- fingerprints
# A private text is compared with an outgoing one in one normal form, made by words(): the same passage goes through a
# PDF's columns, an editor, TeX or a JSON string on its way, and none of that may make it look like another text.
#   - compatibility forms and accents (NFKD, combining marks dropped): ligatures, full-width letters, an accented letter
#     written as one character or as two;
#   - characters with no width (soft hyphens, zero-width spaces, direction marks): dropped;
#   - a word broken at the end of a line (also after a quote mark, also with the line break turned into a space): joined;
#   - TeX commands: dropped, their arguments kept;
#   - HTML tags and entities, an address's %20 and JSON's \\u0020: read as what they stand for;
#   - Cyrillic letters that look like Latin ones: the Latin ones;
#   - numbers (line numbers, times, citation numbers like [12]): not counted, see _counted();
#   - _ is not a letter (emphasis, subscripts), and "a" and "i" are the only words of one letter (not list labels, nor
#     the T and e of T_e and $T_{e}$).
# Chinese and Japanese are written without spaces, so there each character counts as a word; such a match weighs half
# (find_leaks), because eight characters say less than eight words.
_CJK = "\u3041-\u30ff\u3400-\u4dbf\u4e00-\u9fff\U00020000-\U000323af"
_ASCII_WORD_RE = re.compile(r"[a-z0-9]{2,}|(?<![a-z0-9])[ai](?![a-z0-9])")
_WORD_RE = re.compile(rf"[{_CJK}]|[^\W_{_CJK}]{{2,}}|(?<![^\W_])[ai](?![^\W_])")
_MARKS_RE = re.compile("[\u0300-\u036f\u0483-\u0487\u0591-\u05bd\u064b-\u065f\u3099\u309a\u1ab0-\u1aff\u1dc0-\u1dff\u20d0-\u20ff\ufe00-\ufe2f]")
_NO_WIDTH_RE = re.compile("\u00ad\\s*|[\u061c\u180e\u200b-\u200f\u202a-\u202e\u2060-\u2064\ufeff]")
_BROKEN_RE = re.compile(r"(?<=[^\W\d_])[-\u2010]\s+(?:>\s*)*(?=[^\W\d_])")
_TEX_ACCENT_RE = re.compile(r"\\['\"`^~=.]\{?([a-z])\}?")
_TEX_NEWLINE_RE = re.compile(r"\\n(?!(?:abla|u|e|eq|eg|ot|otin|ewline|onumber|oindent|ormalsize|ewcommand)(?![a-z]))")
_TAG_RE = re.compile(r"</?([a-z][a-z0-9]*)(?:\s+[a-z][a-z:-]*(?:=(?:\"[^\"<>]*\"|'[^'<>]*'|[^\s\"'<>]+))?)*\s*/?>")
_IN_WORD_TAGS = frozenset("a b code del em font i ins mark s small span strong sub u wbr".split())  # one can stand inside a word
_PERCENT_RE = re.compile(r"(?:%[0-9A-Fa-f]{2})+")
_JSON_RE = re.compile(r"\\u([0-9A-Fa-f]{4})")
_LOOKALIKES = str.maketrans("\u0430\u0432\u0435\u043a\u043c\u043d\u043e\u0440\u0441\u0442\u0443\u0445\u0455\u0456\u0458\u04bb\u0501\u051b\u051d", "abekmhopctyxsijhdqw")
_TEX_COMMAND_RE = re.compile(r"\\[a-z]+")
_LINK_RE = re.compile(r"\[\[([^\[\]\n|]+?)(?:\|([^\[\]\n]*))?\]\]")
# Starts only at the beginning of a run: without the lookbehind a long unbroken run (a pasted protein or DNA
# sequence, a hash) was retried from every character, quadratic: 18 s on 50 kb, holding the GIL, so the whole
# server stopped answering (and the Windows window took it for dead). Same matches, linear time.
_BARE_ID_RE = re.compile(r"(?<![a-z0-9])[a-z0-9]+(?:-[a-z0-9]+){2,}")
STOP = frozenset("""a an and are as at be been being but by can could did do does for from had has have he her
his how i if in into is it its may might more most no not of on one or our she should so some such than that
the their them then there these they this those to too was we were what when where which while who will with
would you your also all any each other only very just about over under between both same own here out up
we us me my his hers its ours theirs let lets get got make made use used using based show shown shows see seen
paper papers work works study studies propose proposed novel new method methods approach approaches result
results problem problems case cases hand clear fact way ways figure fig table section et al data model models
present presented given number first second however therefore thus hence well many much like further eg ie""".split())
# STOP also holds generic academic words: an 8-word shingle needs at least MIN_CONTENT other words to be
# indexed, so boilerplate ("in this paper we propose a novel method for the problem") never counts as a copy.
MIN_CONTENT = 4
TEXT_FIELDS = ("title", "summary", "body", "abstract", "saved_because", "locator", "answer")


def words(text: str) -> list[str]:
    """The words of `text` in the normal form both sides of the check are compared in (see above)."""
    text = text or ""
    if "%" in text:
        text = _PERCENT_RE.sub(lambda m: unquote(m.group(0)), text)
    if "\\u" in text:
        text = _JSON_RE.sub(lambda m: chr(int(m.group(1), 16)), text)
    if "&" in text:
        text = html.unescape(text)
    text = text.lower()
    if "<" in text:
        text = _TAG_RE.sub(lambda m: "" if m.group(1) in _IN_WORD_TAGS else " ", text)
    plain = text.isascii()
    if not plain:
        text = _MARKS_RE.sub("", unicodedata.normalize("NFKD", _NO_WIDTH_RE.sub("", text))).translate(_LOOKALIKES)
    if "- " in text or "-\n" in text or "-\r" in text or not plain:
        text = _BROKEN_RE.sub("", text)
    if "\\" in text:
        text = _TEX_COMMAND_RE.sub(" ", _TEX_NEWLINE_RE.sub(" ", _TEX_ACCENT_RE.sub(r"\1", text.replace("\\-", ""))))
    return (_ASCII_WORD_RE if plain else _WORD_RE).findall(text)


def _counted(text: str) -> list[str]:
    """The words a copy is known by: not the numbers, which text gets and loses on its way (line numbers, times, [12])."""
    return [w for w in words(text) if not w.isdigit()]


def _kept_hash(run: tuple) -> int:
    """A hash of 8 words that is the same after a restart (hash() is not), and that they can't be read back from."""
    return int.from_bytes(hashlib.blake2b(" ".join(run).encode("utf-8", "surrogatepass"), digest_size=8).digest(), sys.byteorder)


def _both_hashes(run: tuple) -> tuple[int, int]:
    return hash(run), _kept_hash(run)


def _shingle_hashes(ws: list[str], index_side: bool, of=hash) -> list:
    n = SHINGLE
    if len(ws) < n:
        return []
    out = []
    if index_side:
        stop = [w in STOP for w in ws]
        run = sum(stop[:n])
        for i in range(len(ws) - n + 1):
            if i:
                run += stop[i + n - 1] - stop[i - 1]
            if run <= n - MIN_CONTENT:  # enough specific words in the 8
                out.append(of(tuple(ws[i:i + n])))
    else:
        out = [of(tuple(ws[i:i + n])) for i in range(len(ws) - n + 1)]
    return out


def _title_key(s: str) -> str:
    return re.sub(r"\s+", " ", unicodedata.normalize("NFKC", s or "").strip()).casefold()


# An address that only works on this computer: another program's (obsidian:, vscode:, file:, ...), or this computer's own server.
# Every other one is a web address, and is left alone. Nobody can list every scheme there is, so one that is in neither list here
# goes by what stands after the ://. A name on a network (a domain, git@..., a port) is a web address; "open", "x" or nothing is a
# program's. In what is still unclear (hdfs://cluster/data, and http://localhost:3000/api/users, which any program may serve) a
# plain word is no name of a note: see _PLAIN_RE
_HERE_HOST = r"(?:localhost|127(?:\.\d{1,3}){3}|0\.0\.0\.0|\[::1\])(?::\d+)?(?![\w.@-])"
_FAR = r"(?:ftps?|sftp|ssh|git|svn|wss?|doi|arxiv|urn|ircs?|news|nntp|gopher|telnet|ldaps?|imaps?|rtsps?|s3|gs|mailto)://"
_PROGRAM = (r"(?:obsidian|file|app(?=://obsidian\.md)|vscod[a-z-]{0,12}|cursor|windsurf|zed|typora|zotero|things|logseq|bear|notion|joplin|evernote"
            r"|craftdocs|ulysses|drafts|x-devonthink-item|ms-[a-z]{1,12})")
_ON_A_NETWORK = (rf"(?!(?:[^\s/?#@\"'<>]{{0,200}}@)?{_HERE_HOST})(?:[^\s/?#@\"'<>]{{0,200}}@|[\w.-]{{1,200}}:\d"
                 r"|(?!(?:com|org|net|io)\.)(?:[\w-]{1,63}\.){1,8}(?!md(?![\w-]))[a-z]{2,63}(?![\w.-])|\d{1,3}(?:\.\d{1,3}){3}(?![\w.-]))")   # (obsidian.md is a file's name as well, com.a.notes a program's)
_HERE = (rf"(?:(?<![a-z0-9+.-])file:/(?!/)|{_PROGRAM}://|(?<![a-z0-9+.-])(?!{_FAR})[a-z][a-z0-9+.-]{{0,20}}(?<!http)(?<!https)(?<!obsidian)://(?!{_ON_A_NETWORK})"
         rf"|(?:https?://|(?<![\w.@/=&-])){_HERE_HOST}(?=[/?#]))")
_PROGRAM_RE = re.compile(rf"(?i)[a-z0-9+.-]{{0,20}}?{_PROGRAM}:/|obsidian:|[a-z][a-z0-9+.-]{{0,20}}:///")   # ("seevscode://": a space was lost)
_PLAIN_RE = re.compile(r"[a-z0-9_]+")   # "users", "main", "index"
_HERE_RE = re.compile(f"(?i){_HERE}")
# What can hold a link that is not a [[link]]: (target), (<target with spaces> "title") after a [text], a [label]: target line
# further down, <file.md>, an address on this computer, href or src in HTML, and \\href{target}{text} and \\input{file} in LaTeX
_MD_LINK_RE = re.compile(r"(?im)\][ ]?\((?P<in>(?:[ \t]*\n[ \t]*)?[^()\n]*(?:\([^()\n]*\)[^()\n]*)*(?:\n[ \t]*(?:\"[^\"\n]*\"|'[^'\n]*'|\([^()\n]*\))\s*)?)\)|^(?:[ \t>]|[-*+][ \t]|\d{1,3}[.)][ \t]){0,9}\[(?!\^)[^\[\]\n]+(?:\n[^\[\]\n]+)*\]:[ \t]*(?:\n[ \t]*)?(?P<ref><[^<>\n]+>|[^\s<>]+)(?:[ \t]+(?:\"[^\"\n]*\"|'[^'\n]*'|\([^()\n]*\)))?"
                         r"|<(?P<auto>[^<>\n\"'=]+\.md(?:#[^<>\n]*)?)>|\b(?:href|src)[ \t]*=[ \t]*(?P<attr>\"[^\"\n]*\"|'[^'\n]*'|[^\s\"'<>]+)"
                         r"|\\href[ \t]*\{(?P<tex>[^{}\n]*)\}(?:[ \t]*\{(?:[^{}\n]|\{[^{}\n]*\})*\})?"
                         r"|\\(?:[a-z]{0,20}input|include(?!graphics)|subfile)[a-z]{0,20}\*?[ \t]*(?:\[[^\[\]\n:]*\][ \t]*)?\{(?P<file>[^{}\[\]\n:]*)\}"
                         r"|(?P<here>" + _HERE + r"(?:[^\s<>()\[\]\"']|'(?=\w{0,3}%20))+(?:(?<=%20)\([\w%.-]*\)(?:%20[\w%.-]+)*)*)")
_MD_HINT_RE = re.compile(r"(?i)\][ ]?[(:]|\.md|://|file:/|\\(?:[a-z]{0,20}input|include|subfile)|localhost|127\.|0\.0\.0\.0|\[::1|href|src")
_ADDRESS_RE = re.compile(rf"(?i)\.md|%[0-9a-f]{{2}}|obsidian:|[?#&]note=|{_HERE}")   # written like this it is an address, and no word in brackets
_MD_TITLE_RE = re.compile(r"(?<=\S)\s+(?:\"[^\"\n]*\"|'[^'\n]*'|\([^()\n]*\))\s*$")


def _linked(target: str, ids, links: dict) -> str | None:
    """Which of the items (`ids`, and `links`: what else they are called) a [[target]] names, by id, title, alias or file name, in any form a link takes: with a heading or
    a block ([[note#heading]], [[note#^block]]), a folder, the file's name (Obsidian writes all of these), %20 for a space,
    and the \\ before the | of a link in a table."""
    t = (target or "").strip().rstrip("\\").strip()
    for t in dict.fromkeys((t, unquote(t), html.unescape(t), unquote(unquote(t)), unquote(t.replace("+", " ")))):
        bare = re.sub(r"(?i)(\.md)\?.*", r"\1", t.split("#", 1)[0], flags=re.S).strip()
        for c in dict.fromkeys((t, bare, re.sub(r"(?i)\.md$", "", re.split(r"[/\\]", bare)[-1]).strip(), re.sub(r"(?i)\.md$", "", bare))):
            if c and c.lower() in ids:
                return c.lower()
            if c and (hit := links.get(_title_key(c))):
                return hit
    return None


def _linked_private(idx: dict, target: str) -> str | None:
    return _linked(target, idx["private"], idx["links"])


def _text_starts(text: str) -> dict[int, int]:
    """Where the [text] of a Markdown link begins (the ! of a picture too), for each ] in the text: it can hold brackets, a picture
    that is a link itself, and a line break, in 2000 characters. A ] without one is not in it."""
    out, opened = {}, []
    for m in re.finditer(r"\n(?=\n)|[\[\]]", text):
        i = m.start()
        if m[0] == "\n":
            opened.clear()
            continue
        shown = i > 0 and (text[i - 1] == "\\" or text[i - 1:i + 2] in ("`[`", "`]`"))   # a bracket that is only that
        if m[0] == "[" and not shown:
            opened.append(i)
        elif m[0] == "]" and opened:
            at = opened[-1] if shown else opened.pop()
            if i - at < 2000:
                out[i] = at - (at > 0 and text[at - 1] == "!")
    return out


def _names_in(t: str) -> list[str]:
    """What an address on this computer can name: the file, title, ... it asks for, and what stands after its last /."""
    known, own = _PROGRAM_RE.match(t), _own_server(t)
    path, _, query = re.sub(r"(?i)^[a-z][a-z0-9+.-]*:", "", t.split("#", 1)[0]).partition("?")
    path = path[2:].partition("/")[2] if path.startswith("//") else path
    names = [v for k, v in parse_qsl(query) if k.lower() in ("file", "filepath", "filename", "path", "name", "query", "title", "page")
              and not (own and _PLAIN_RE.fullmatch(v))]
    names += re.findall(r"(?i)\b(?:href|src)=([^&]+)", t) + re.findall(r"(?i)\\href\{([^{}]+)", t)
    last = path.rsplit("/", 1)[-1]
    names += [x for x in (last, re.sub(r"(?::\d+){1,2}$", "", last)) if known or not _PLAIN_RE.fullmatch(x)]   # (an editor's address ends with the line)
    return names + (_own_names(t) if own else [])


def _own_names(t: str) -> list[str]:
    """What an address of this app goes to."""
    path = r"|/(?:viewer|pdf|notes|questions)/([^/?#]+)" if _own_server(t) else "|(?!)()"
    return [a or b for x in (t, unquote(t)) for a, b in re.findall(rf"[?#&]note=([\w%-]+){path}", x)]


def _own_server(t: str) -> bool:
    return not re.match(r"(?i)(?!https?:)[a-z][a-z0-9+.-]*:/", t)


def _md_targets(m: re.Match) -> list[str]:
    """What a Markdown link (_MD_LINK_RE) goes to, as [[target]]s; a web address goes to nothing here. An address on this computer
    names it by file, path or another word, or after its last /; one of this app's after note= or /viewer/ too, on any port: it
    can have another one at each start, or be reached through a tunnel."""
    t = (m[m.lastgroup] or "").strip()
    t = t.strip("\"'") if m.lastgroup == "attr" else _MD_TITLE_RE.sub("", t).strip("<>")
    here = _HERE_RE.match(t) or t.lower().startswith("obsidian:")
    if not here and re.match(r"(?i)[a-z][a-z0-9+.-]*://|mailto:", t):
        return []
    if m.lastgroup == "file" and _PLAIN_RE.fullmatch(re.split(r"[/\\]", t)[-1]):   # \\input{sections/results}
        return []
    out = [] if here else [t]
    if here or t[:1] in "/#":
        out += _own_names(t)
    if not here:
        return out
    ways = dict.fromkeys(re.sub(r"[\t\r\n]", "", x) for x in (t, html.unescape(t)))
    if m.lastgroup == "here":   # in the middle of a sentence what comes right after the address can be taken for the end of it
        t = html.unescape(t)
        starts = [x.start() for x in _HERE_RE.finditer(t)]
        for x in (t[i:j] for i, j in zip(starts, [*starts[1:], None])):
            ways |= dict.fromkeys((*_said_as(x), *(x[:k.start()] for k in itertools.islice(_MARK_RE.finditer(x), 8))))
    names = [n for x in ways for n in _names_in(x)]
    short = m.lastgroup == "here" and not m[0].lower().startswith("obsidian:")   # (a letter or a page is no name in a sentence)
    return out + [x for x in names if x and not (short and re.fullmatch(r"\w{1,3}", x))]


# What can stand right before or after a name or an address: the marks of a sentence, a quotation or Markdown, of any language
# (every character beyond ASCII that is no letter, digit or accent), and the place where Chinese or Japanese meets Latin letters.
# The ASCII ones that are often in a name themselves (- . ' & + @ # % $ _) are not among them; an address ends at $ and ^ too
_BEYOND = "[^\\w\x00-\x7f\u0300-\u036f\u2010\u2011]"
_AFTER = ".,:!?*_`~|}"
_MARK_RE = re.compile(rf"(?:[`'\"|(,;\\$^*!{{}}]|{_BEYOND})+|(?<=[!-~])(?=[{_CJK}])")
_BEFORE_RE = re.compile(rf"(?:[()\[\]{{}}`\"<>,;:!?*~|=]|{_BEYOND})+|(?<=[!-~])(?=[{_CJK}])|(?<=[{_CJK}])(?=[!-~])")
_BEYOND_RE, _NO_LETTER_RE = re.compile(_BEYOND), re.compile(r"[\W_]*")


def _end(x: str) -> int:
    """Where an address ends, without the marks after it."""
    n = len(x)
    while n and (x[n - 1] in _AFTER or _BEYOND_RE.match(x[n - 1])):
        n -= 1
    return n


def _said_as(x: str) -> tuple:
    """An address as it stands in a sentence, without what follows it there."""
    return x, x[:_end(x)], re.split(r"[`'\"|(,;]", x)[0]


def _md_private(idx: dict, text: str, m: re.Match, starts) -> str | None:
    """The private item a Markdown link goes to. What is written as an address is one wherever it stands. A plain word in brackets
    or after [x]: can be maths, code or a citation instead, also when a note is called that."""
    targets = _md_targets(m)
    hit = next(filter(None, (_linked_private(idx, t) for t in targets)), None)
    if not hit or m.lastgroup not in ("in", "ref") or _ADDRESS_RE.search(written := m[m.lastgroup].strip()):
        return hit
    if m.lastgroup == "ref":   # "[1]: Data from Smith"
        return None if re.fullmatch(r"\w+", targets[0]) and re.match(r"[ \t]*[^\s]", text[m.end():m.end() + 50]) else hit
    at = starts().get(m.start(), m.start())
    if m[0].startswith("] "):  # "In [12] (Bohm diffusion)", "[Smith] (2026-10-12)", "[12] (E/N)"
        path = re.search(r"[%/:]", written) or "-" in targets[0] and targets[0].lower() in idx["private"]
        no_word = (not re.search(r"[^\W\d_]{2}", written) and _title_key(written) in idx["links"]
                   and not _linked_private(idx, text[at:m.start()].lstrip("![")))
        return hit if path and not no_word else None
    # K[x](t) and img[0](data)
    return None if re.fullmatch(r"\w{1,8}", targets[0]) and at and re.match(r"[\w)\]}]", text[at - 1]) else hit


def _md_span(idx: dict, text: str, m: re.Match, starts) -> tuple[int, int, str]:
    """(start, end, what goes there) of all that says what a link to a private item is called: its text, its title, the HTML element."""
    if m.lastgroup == "in":
        return starts().get(m.start(), m.start()), m.end(), REDACTED
    if m.lastgroup == "tex":
        return m.start(), m.end(), REDACTED
    if m.lastgroup == "file":
        return m.start("file"), m.end("file"), "a private note"
    if m.lastgroup == "ref":
        at = m[0].index("[")
        label = m[0][at + 1:m[0].index("]")]
        return (m.start() + at, m.end(), REDACTED) if len(label) > 3 else (m.start("ref"), m.end(), "a private note")
    if m.lastgroup == "attr":
        start = text.rfind("<", max(0, m.start() - 2000), m.start())
        end = next((m.end() + k.start() for k in _TAG_END_RE.finditer(text[m.end():m.end() + 2000]) if k[0] == ">"), -1)
        if start < 0 or ">" in _QUOTED_RE.sub("", text[start:m.start()]):
            return m.start("attr"), m.end("attr"), '"a private note"'
        end = m.end() if end < 0 else end + 1
        if re.match(r"(?i)<a\b", text[start:start + 3]):
            close = re.compile(r"(?i)</a\s*>").search(text, end, end + 5000)
            line = text.find("\n", end)
            end = close.end() if close else len(text) if line < 0 else line
        return start, end, REDACTED
    if m.lastgroup == "here" and len(_HERE_RE.findall(m[0])) == 1:   # "obsidian://open?file=Marmot，然后": what follows is no part of it
        def hit(x: str) -> bool:
            return any(_linked_private(idx, n) for n in _names_in(x))
        at = [] if any(map(hit, _said_as(m[0]))) else [k.start() for k in itertools.islice(_MARK_RE.finditer(m[0]), 8) if hit(m[0][:k.start()])]
        if at and not re.search(r"(?i)[%/=&?#:\\]|\.md", m[0][at[-1]:]):
            return m.start(), m.start() + at[-1], "a private note"
    title = _TITLE_AFTER_RE.match(text, m.end()) if m.lastgroup == "here" else None
    return m.start(), title.end() if title else m.start() + _end(m[0]), "a private note"


_TITLE_AFTER_RE = re.compile(r"[ \t]+\"[^\"\n]*\"")
_QUOTED_RE = re.compile(r"\"[^\"]*\"|'[^']*'")
_TAG_END_RE = re.compile(_QUOTED_RE.pattern + "|>")   # (a > in quotes doesn't end it)
_URL_RE = re.compile(r"(?i)(?<![a-z0-9+.-])(?!file:)[a-z][a-z0-9+.-]{0,20}://[^\s\"'<>]*")
_URL_CUT_RE = re.compile(rf"[\[\]{{}}|\\^`]|{_BEYOND}")   # "https://a.org/x，Marmot.md": the address ends there
_FILE_END_RE = re.compile(r"(?i:\.md(?:own|wn|txt|text)?\b)|\.md(?!\d|[a-z](?![a-z0-9]))")   # ("plan.mdword" too: a space was lost. Not .mdb, .md5)
_FILE_CUT_RE = re.compile(r"(?i).*(?:[/\"<>\[\]{}=?#|\n]|\\(?! )|%(?:25)?2f)", re.S)   # what comes before the file's own name
_LETTERS_RE = re.compile(r"[A-Za-z0-9]{1,3}\Z")
_ENDS_LOOSE = frozenset(" \t\r\n\f\v\\.")   # a name is known without them
_FILE_WORD_RE = re.compile(r"(?i)(?:[^\s%+]|%(?!(?:25)?20)|\+(?=\+))+")


def _files_named(idx: dict, text: str) -> list[tuple[int, int, str]]:
    """Where the file of a private item is named by itself: "see Notes/Quokka plan.md". Its name is as many of the words before
    the .md as make one (at most 16, in 200 characters)."""
    out, seen = [], {}
    for m in _FILE_END_RE.finditer(text):
        start, far = max(0, m.start() - 200), max(0, m.start() - 500)
        urls = list(_URL_RE.finditer(text, far, m.end())) if text.find("://", far, m.start()) >= 0 else []
        if urls and urls[-1].end() >= m.start() and not _HERE_RE.match(urls[-1][0]) and not _URL_CUT_RE.search(text, urls[-1].start(), m.start()):
            continue  # a web address
        # (a path on this computer can have a space in it: "file:///n/Quokka plan.md")
        start = next((u.end() for u in reversed(urls) if start < u.end() < m.start() and (text[u.end()] != " " or not _HERE_RE.match(u[0]))), start)
        cut = _FILE_CUT_RE.match(text, start, m.start())
        start = cut.end() if cut else start
        before = text[start:m.start()]
        end = k[0].lower() if (k := _LETTERS_RE.search(before[-3:])) else before[-1:]
        if end.isascii() and end not in idx["ends"] and end not in _ENDS_LOOSE and not re.search("[%&+]", before):
            continue  # (no name of a private item ends like this)
        words_ = list(_FILE_WORD_RE.finditer(before))[-16:]
        marks = [w.start() + k.end() for w in words_ for k in (*_BEFORE_RE.finditer(w[0]), _NO_LETTER_RE.match(w[0]))][-16:]   # "(Quokka plan.md)", "“Quokka plan.md”"
        for name in dict.fromkeys(before[at:].lstrip(" \t+") for at in sorted({*(w.start() for w in words_), *marks})):
            if name not in seen:
                seen[name] = bool(re.search(r"\w", name) and not re.fullmatch(r"\w{1,3}", name) and _linked_private(idx, name.replace("\\ ", " ")))   # (a shell's "Quokka\\ plan.md")
            if seen[name]:
                out.append((m.start() - len(name), m.end(), "a private note"))
                break
    return out


def _link_names(n: dict, stem: str) -> list[str]:
    """What else a [[link]] can call a note than its id and title: its file's name, and its aliases (Obsidian)."""
    ex = n.get("_extra")
    ex = ex if isinstance(ex, dict) else {}
    out = [stem]
    for k, v in ex.items():
        if str(k).lower() in ("alias", "aliases"):
            for a in _strings(v):
                out += [a, *a.split(",")]  # one line of front matter can hold several
    return [_title_key(x) for x in out]


def _strings(v) -> list[str]:
    """Every text in a property's value, however deep it sits in lists and maps."""
    if isinstance(v, str):
        return [v]
    if isinstance(v, dict):
        v = v.values()
    elif not isinstance(v, (list, tuple)):
        return []
    return [s for x in v for s in _strings(x)]


def _item_parts(n: dict, parent_private: bool) -> list[str]:
    """What an item says, its title first."""
    parts = [str(n.get(k) or "") for k in TEXT_FIELDS]
    # a fragment's quote is the source's text; it is the user's only when the source is private too
    if n.get("type") != "fragment" or parent_private or not n.get("parent"):
        parts.append(str(n.get("quote") or ""))
    ex = n.get("_extra")
    if isinstance(ex, dict):  # properties other features (or Obsidian) add: idea cards, questions, ...
        parts += _strings(ex)
    return parts


def _item_text(n: dict, parent_private: bool) -> str:
    # [[links]] are left out: a link names ANOTHER note (its id is that note's title in slug form), so its
    # words are not this item's text; links to private notes are checked separately, by id and title
    return _LINK_SPAN_RE.sub(" ", "\n".join(p for p in _item_parts(n, parent_private) if p))


_LINK_SPAN_RE = re.compile(r"\[\[[^\[\]\n]*\]\]")


def _fulltext_file(nid: str):
    """(path, version) of an item's own extracted text (text/<id>.txt), or (None, 0). Raises OSError when there may be one that
    can't be opened just now."""
    if _store is None:
        return None, 0
    from . import fsio
    try:
        p = _store.text_path(nid)
        st = p.stat()
        return p, (st.st_mtime_ns, st.st_size)
    except KeyError:
        return None, 0
    except FileNotFoundError:
        if fsio.evicted(p):
            raise OSError(errno.EBUSY, "it is not downloaded", str(p)) from None
        return None, 0


def _text_unread(e: OSError) -> str:
    return (f"The text of a private paper can't be opened just now: {e.filename}. Another program may be using it, or your cloud folder "
            "has not downloaded it yet. Until it can be read, nothing goes to an AI.")


def _cheap_key():
    s = _store
    meta = getattr(s, "meta", None)
    from . import cards
    return (getattr(s, "rev", 0), getattr(meta, "gen", None), _settings_rev, getattr(getattr(cards, "_cs", None), "rev", 0))


def _folder_state(d: str) -> str:
    try:
        os.scandir(d).close()
        return "open"
    except OSError as e:
        return type(e).__name__


def _look_now() -> None:
    """Before each send, however short ago the library was looked at: whether what stops the AI while it is missing or can't
    be read (the permissions, a folder of notes, the idea cards) is still there. A few files and folders are asked after,
    not every note; the library is only gone through when one of them is not as it was."""
    global _checked_at, _folders_were
    _look_at_settings()
    if _index and (_index["failed"] or _index["key"][2] != _cards_sig()):
        _checked_at = 0.0
    layout = getattr(_store, "layout", None)
    if layout is not None:
        folders = [(d, _folder_state(d)) for d in sorted(list(layout.had))]
        if folders != _folders_were:
            layout.scan()
            _folders_were, _checked_at = [(d, _folder_state(d)) for d in sorted(list(layout.had))], 0.0


def _fresh_index(sending: bool = False) -> dict:
    """The private-items index, rebuilt if the library or the settings changed. sending: see _look_now."""
    global _checked_at
    if _store is None:
        return {}
    with _lock:
        if sending:
            _look_now()
        now = time.monotonic()
        ck = _cheap_key()
        if _index and _index.get("cheap") == ck and now - _checked_at < RECHECK_SECONDS:
            return _index
        try:
            sig = _store.signature()
        except Exception:
            sig = None
        _checked_at = now
        layout = getattr(_store, "layout", None)
        # (a folder that goes, or can't be opened, changes no note: they stay as they were last read)
        away = (*map(str, layout.gone), "|", *map(str, layout.unread)) if layout is not None else ()
        key = (sig, _settings_rev, _cards_sig(), away, _lost_file(_store.root))
        if _index and _index.get("key") == key and not _index.get("failed"):  # a failed reading is tried again
            _index["cheap"] = _cheap_key()
            return _index
        _rebuild(key)
        return _index


def refresh() -> None:
    """Rebuild now (after a privacy change that must take effect before the next check)."""
    global _checked_at
    with _lock:
        _checked_at = 0.0
        _index.clear()
        _approved.clear()
    _fresh_index()


def _cards_sig() -> str:
    try:
        from . import cards
        return cards.signature()
    except Exception:
        return ""


def _private_cards(private_notes: set, notes: dict | None = None) -> list[dict] | str:
    """Idea cards that are private; or, when the cards of a paper couldn't be read, or its file had private ones and is gone,
    why (then the check fails closed). notes: the library's, by id."""
    from . import cards, fsio
    if getattr(cards, "_cs", None) is None:  # no idea cards here (not set up): nothing to check
        return []
    try:
        cs = cards.card_store()
        notes, had = notes or {}, cards_had(cs.root)
        # (a paper whose own file has just gone is still in the list for a moment: its cards are where they were)
        there = [pid for pid in had if pid in notes and (os.path.lexists(cs.path(pid)) or fsio.evicted(cs.path(pid)))]
        found = {pid: cs.load(pid) for pid in dict.fromkeys([*cs.papers(), *there])}
        mine = {pid: [c for c in d["cards"] if c.get("private") or pid in private_notes] for pid, d in found.items()}
        folder, away = os.path.lexists(cs.dir), _had(_state_dir(), CARDS_AWAY)
        # (a new empty folder where there was none: you made it, as FolderGone says to, to go on without them)
        gone = [pid for pid in had if pid in notes and pid not in found] if found or not folder or not away else []
        # (a damaged file is not kept in the list: once it is deleted, as CardStore.why says to, its cards start anew)
        now = sorted({*gone, *(pid for pid, its in mine.items() if its), *(p for p in had if found.get(p, {}).get("_unreadable") == "held")})
        if notes and (now != had or away != (bool(gone) and not folder)):
            note_had(_state_dir(), lambda all_: [n for n in all_ if not n.startswith("cards/")] + [f"cards/{pid}.json" for pid in now]
                     + ([] if folder or not gone else [CARDS_AWAY]))
        if why := next(filter(None, map(cs.why, found.values())), ""):
            return why
        if gone and not folder:
            return str(paths.FolderGone(cs.dir))
        if gone:
            return (f"The file with the idea cards of “{notes[gone[0]].get('title')}” is not there any more: {cs.path(gone[0])}. Private "
                    "ones were in it. Put it back, from a backup or your cloud service. To go on without them, add an idea card to that "
                    "paper: its cards start anew." + (f" The same goes for {len(gone) - 1} more." if len(gone) > 1 else ""))
        return [c for its in mine.values() for c in its]
    except Exception as e:
        print(f"[research_brain] privacy: couldn't read the idea cards: {applog.why(e)}")
        return "Your idea cards can't be read just now."


def _load_seen() -> dict[str, list[str]]:
    """What the file holds. Of a damaged one, all that can still be read; then, and when it is lost, UNKNOWN is in it."""
    from . import fsio
    d = _state_dir()
    if d is None:
        return {}
    p = d / SEEN_FILE
    try:
        data = paths.read_known(p)
        if not data and not p.exists() and _had(d, SEEN_FILE):
            data = {UNKNOWN: []}
    except paths.Unreadable as e:
        if e.held:
            raise
        data, raw = {UNKNOWN: []}, fsio.read_bytes(p).decode("utf-8", "ignore")
        for m in _SEEN_RE.finditer(raw):
            try:
                data[json.loads(m.group(1))] = json.loads(m.group(2) or "[]")
            except ValueError:
                continue
        fsio.load_json(p)  # (set aside, or said to be another thing than the app's and left as it is: paths.Odd)
        _save_seen(data)
    return {i: [str(t) for t in v] for i, v in data.items() if isinstance(v, list)}


_SEEN_RE = re.compile(r'''("(?:[^"\\]|\\.)*")\s*:\s*(\[(?:[^"\]]|"(?:[^"\\]|\\.)*")*\])?''')


def _save_seen(seen: dict) -> None:
    from .paths import write_json_atomic
    try:
        write_json_atomic(_state_dir() / SEEN_FILE, seen)
        _mark(_state_dir(), SEEN_FILE)
    except OSError as e:
        print(f"[research_brain] privacy: couldn't write {SEEN_FILE}: {type(e).__name__}")


# ---------------------------------------------------------------- private items whose files went away
# A file that is gone may have been deleted by you, or lost: a sync program, a folder moved. The app can't tell, so the
# words of a private one are still looked for in what is sent. Kept of them are hashes, not the text, and always all of them:
# another private item may have the same words today and not tomorrow. It ends when all of it is back, when you mark the item that
# has its words, or a text that says just the same, shareable, or when you say that you deleted it (let_go). One deleted in the app
# is in its trash, and there you said so: its words count no more.
# state/private_lost.json is shared by all your computers: what is lost, and what you let go, which stays in it without its words
# (over). That an item is back is true of one computer, as another may not have its file yet, or no more: it is noted (back) only in
# this computer's copy of the list, in .index, which also knows what another computer's version of the list lacks (_merged).
def _read_lost(root: Path) -> dict[str, dict]:
    """{id: {title, at, t: when it was lost or let go, type, parent, links: what it may quote, words: the hashes, edge: those of them that
    run across its title or two of its parts, so that a note with its text need not have them, in: the items that have that text, over:
    "let go", was: what tells its words then, file, own: the time of its file, and one hash of what it said, back: when its own file was seen here with all of it since}}, and UNKNOWN when there were
    more, which are not known. (Older versions: renamed, for in; part: they kept only the words that were missing.) Not to be changed: it
    is kept until the file is another one. Raises OSError when that can't be opened."""
    global _lost_read
    from . import fsio
    p = Path(root) / "state" / LOST_FILE
    with _lost_lock:
        file = _lost_file(root)
        if file == _lost_read[0] and len(file) > 1:
            return _lost_read[1]
        disk = _list_in(p)
        try:
            mine = _lost_read[1] if _lost_read[0][:1] == file[:1] else _list_in(_lost_copy(root))
        except OSError:
            mine = None
        if disk is None and mine is None and len(file) == 1:
            return {UNKNOWN: {"words": ""}} if _had(p.parent, LOST_FILE) else {}  # (not written down: another computer's may be on its way)
        now = _merged(mine or {}, disk or {})
        # (a list that another computer missed doesn't matter to one that has its own)
        if (mine is None or UNKNOWN in mine) and (disk is None or UNKNOWN in disk):
            now[UNKNOWN] = {"words": ""}
        try:
            if disk is None:
                fsio.load_json(p)  # (a damaged one is set aside)
            if _to_share(now) != (disk or {}):
                _write_lost(root, now)
            elif now != mine and now:
                _keep_copy(root, now)
        except paths.Odd:  # (it holds something else: it is left as it is and named, and nothing new is written until you move it)
            _keep_copy(root, now)
        _lost_read = (file, now, None, None)
        return now


def _list_in(p: Path) -> dict | None:
    """What a file of the list holds; None when there is none, or it is damaged or something else."""
    try:
        return paths.read_known(p) if p.exists() else None
    except paths.Unreadable as e:
        if e.held:
            raise
        return None


def _lost_file(root: Path) -> tuple:
    """Which file it is now."""
    p = Path(root) / "state" / LOST_FILE
    try:
        s = p.stat()
        return str(p), s.st_ino, s.st_mtime_ns, s.st_size
    except OSError:
        return (str(p),)


def _lost_copy(root: Path) -> Path:
    return Path(root) / ".index" / LOST_FILE


def _keep_copy(root: Path, now: dict) -> None:
    global _lost_read
    _lost_read = (_lost_read[0], now, None, None)
    try:
        _lost_copy(root).parent.mkdir(exist_ok=True)
        paths.write_json_atomic(_lost_copy(root), now)
        _mark(Path(root) / "state", LOST_FILE)
    except OSError as e:
        print(f"[research_brain] privacy: couldn't copy {LOST_FILE}: {applog.why(e)}")


def _write_lost(root: Path, now: dict) -> None:
    (Path(root) / "state").mkdir(parents=True, exist_ok=True)
    paths.write_json_atomic(Path(root) / "state" / LOST_FILE, _to_share(now))
    _keep_copy(root, now)


def _to_share(now: dict) -> dict:
    return {i: {k: v for k, v in r.items() if k != "back"} for i, r in now.items()}


def _base(i: str) -> str:
    """The item's id, of the second lost one that had it ("plan (2)") too."""
    return re.sub(r" \(\d+\)$", "", i)


def _which(i: str, rec: dict) -> tuple[str, str]:
    """What tells one loss from another: the item's id and its words."""
    return _base(i), rec.get("was") or hashlib.blake2b(str(rec.get("words") or "").encode(), digest_size=8).hexdigest()


def _when(rec: dict) -> float:
    """When it last changed, whatever the time zone."""
    if isinstance(rec.get("t"), (int, float)):
        return rec["t"]
    try:
        return dt.datetime.fromisoformat(str(rec.get("at") or "")).timestamp()
    except (ValueError, OSError, OverflowError):
        return 0.0


def _after(rec: dict) -> float:
    return max(time.time(), _when(rec) + 0.001)


def _free(i: str, now: dict) -> str:
    return next(k for j in itertools.count(1) if (k := _base(i) + f" ({j})" * (j > 1)) not in now)


def _merged(mine: dict, disk: dict) -> dict:
    """The list as it is, with what this computer knows besides: what the list lacks, what was last said of each loss, and what is back here.
    (over "back": an earlier version wrote that for every computer.)"""
    now = {i: r for i, r in _to_share(disk).items() if i != UNKNOWN and r.get("over") != "back"}
    at = {_which(i, r): i for i, r in now.items()}
    for i, r in mine.items():
        if i == UNKNOWN or r.get("over") == "back":
            continue
        j = at.get(_which(i, r))
        if j is None:
            now[_free(i, now)] = r
        elif _when(r) > _when(now[j]):
            now[j] = r
        elif (r.get("back") or 0) > _when(now[j]):
            now[j] = {**now[j], "back": r["back"]}
    return now


def _still_lost(lost: dict) -> dict:
    """Those that you have not let go and that are not back here. Kept with what was read."""
    global _lost_read
    with _lost_lock:
        file, known, still, index = _lost_read
        if known is lost and still is not None:
            return still
        still = {i: r for i, r in lost.items() if i != UNKNOWN and not r.get("over") and not r.get("back")}
        if known is lost:
            _lost_read = (file, lost, still, None)
        return still


def _lost_words(rec: dict, of: str = "words") -> array.array:
    try:
        raw = base64.b64decode(rec.get(of) or "")
    except ValueError:
        raw = b""
    return array.array("Q", raw[:len(raw) // 8 * 8])


def _ids(had: str | set) -> set:
    return had if isinstance(had, set) else {had}


def _lost_index(lost: dict) -> dict[int, str | set]:
    """Which lost item has each of the words: its id, or a set of ids. Kept with what was read, as there can be a million."""
    global _lost_read
    file, known, still, index = _lost_read
    if still is lost and index is not None:
        return index
    index = {}
    for i, r in lost.items():
        words = _lost_words(r)
        both = {h: index[h] for h in index.keys() & words}
        index.update(dict.fromkeys(words, i))
        for h, had in both.items():
            index[h] = {*_ids(had), i}
    with _lost_lock:
        if _lost_read[2] is lost:
            _lost_read = (*_lost_read[:3], index)
    return index


def _words_of(store, n: dict, parent_private: bool, of=_kept_hash) -> set:
    """The hashes of an item's words, and of the text read from it. Raises OSError when that can't be opened."""
    text = [_item_text(n, parent_private)]
    try:
        text.append(store.text_path(n["id"]).read_text(encoding="utf-8", errors="ignore"))
    except (KeyError, FileNotFoundError):
        pass
    return {h for t in text for h in _shingle_hashes(_counted(t), True, of)}


def _needed(store, n: dict, parent_private: bool, of=_kept_hash) -> set:
    """The hashes an item must have to hold all that n says: those of each of its parts but the title, and none that runs across two. (A part
    too short to have any goes with the one before or after it.)"""
    parts: list[list[str]] = [[]]
    for p in _item_parts(n, parent_private)[1:]:
        its = _counted(_LINK_SPAN_RE.sub(" ", p))
        if its and min(len(its), len(parts[-1])) < SHINGLE:
            parts[-1] = parts[-1] + its
        elif its:
            parts.append(its)
    try:
        parts.append(_counted(store.text_path(n["id"]).read_text(encoding="utf-8", errors="ignore")))
    except (KeyError, FileNotFoundError):
        pass
    return {h for p in parts for h in _shingle_hashes(p, True, of)}


def _words_here(store, n: dict, parent_private: bool) -> frozenset:
    """The hashes (hash()) of the words of an item that is in the library, of a note as the index has them."""
    text = _item_text(n, parent_private)
    ck = (hash(text), 0)
    plain = store is _store and not n.get("has_text") and n.get("type") != "paper"
    if plain and (hit := _item_cache.get(n["id"])) and hit[0] == ck:
        return hit[1]
    words = frozenset(_shingle_hashes(_counted(text), True))
    if plain:
        _item_cache[n["id"]] = (ck, words)  # (as _rebuild would)
    return words


def _against(store, i: str, rec: dict, n: dict, parent_private: bool) -> str:
    """What the item n has of a lost one: "all" that it said (its title, and words that ran across two parts, aside), "some" or "".
    Of one that you let go: "all" when its words are the same, else ""."""
    path, version = _fulltext_file(n["id"]) if n.get("has_text") or n.get("type") == "paper" else (None, 0)
    key = (rec.get("words") or rec.get("was"), hash(_item_text(n, parent_private)), version)
    hit = _against_cache.get((i, n["id"]))
    if not hit or hit[0] != key:
        words, its = set(_lost_words(rec)), _words_of(store, {**n, "title": str(rec.get("title") or "")}, parent_private)
        needed = words.difference(_lost_words(rec, "edge")) or words
        same = _which(i, rec) == _which(i, {"words": _packed(its)}) if rec.get("over") else needed <= its
        hit = _against_cache[i, n["id"]] = (key, "all" if same else "some" if needed & its else "")
    return hit[1]


_TRASHED_RE = re.compile(r"(.+)-\d{8}-\d{6}(?:-\d+)?")


def _settle(by_id: dict, private: set) -> tuple[dict, set, set]:
    """What the library says of the lost items now: (those that are still lost, the ids of those not to speak of, as a private item
    that is there has all they said, and of those whose own file is there, but without a part of what it said)."""
    lost = _still_lost(came_back(_store, by_id, lambda n: n.get("parent") in private, _is_there))
    # (deleted in the app on another computer, and its trash has come only now)
    trash = {m[1] for p in Path(_store.trash_dir).glob("*") if (m := _TRASHED_RE.fullmatch(p.name))} if lost else ()
    shared = {i for i, r in lost.items() if _base(i) in trash and r.get("file") and _in_trash(
        _store, _base(i), r["file"], r.get("own") or "", lambda n: _against(_store, i, r, n, n.get("parent") in private) == "all")}
    quiet, part = set(), set()

    def has(nid: str, i: str) -> str:
        n = by_id.get(nid)
        return _against(_store, i, lost[i], n, n.get("parent") in private) if n else ""
    for i, r in lost.items():
        if has(_base(i), i) or r.get("part") and _base(i) in by_id:
            part.add(i)
        full = [nid for nid in _holders(r) if has(nid, i) == "all"]
        if any(nid not in private and explicit_flag(by_id[nid]) is False for nid in full):
            shared.add(i)  # (you marked the item that has its words shareable)
        elif any(nid in private for nid in full):
            quiet.add(i)
    if shared:
        _end_lost(shared)
        lost = {i: r for i, r in lost.items() if i not in shared}
    return lost, quiet, part - shared


def _holders(rec: dict) -> list[str]:
    return rec.get("in") or [x for x in [rec.get("renamed")] if x]


def _end_lost(ids) -> None:
    """You let these go: of each only what tells its words stays. UNKNOWN: you go on without the list that was lost."""
    with _lost_lock:
        lost = _read_lost(_store.root)
        now = {i: {"title": r.get("title") or i, "at": r.get("at") or "", "t": _after(r), "over": "let go", "was": _which(i, r)[1], "words": ""}
               if i in ids and not r.get("over") and not r.get("back") else r for i, r in lost.items() if i != UNKNOWN or i not in ids}
        if now != lost:
            _write_lost(_store.root, now)


def _is_there(n: dict) -> bool:
    """Whether the index has this item as it is here. (Its file can have gone since the items were read.)"""
    meta = getattr(_store, "meta", None)
    if meta is None or not meta.ok:
        return True
    now = meta.notes.get(n["id"])
    return now is not None and _item_text(now, True) == _item_text(n, True)


def came_back(store, items: dict, under=lambda n: True, there=lambda n: True) -> dict:
    """These items ({id: item}) are in the library: what was lost of one that has all of it again is lost no more, and one that you let go counts
    anew when it goes the next time. (under: whether the item it is part of is private; there: whether it still is as in `items`.)
    Returns the list as it is then."""
    lost = _read_lost(store.root)
    back = {i: r for i, r in lost.items() if not r.get("back") and (n := items.get(_base(i))) and _against(store, i, r, n, under(n)) == "all"}
    if back:
        meta = getattr(store, "meta", None)
        with meta.lock if meta is not None else contextlib.nullcontext(), _lost_lock:  # (in this order, as the index has it: Meta.sync)
            lost = {i: {**r, "back": _after(r)} if back.get(i) == r and there(items[_base(i)]) else r for i, r in _read_lost(store.root).items()}
            _keep_copy(store.root, lost)
    return lost


def _own_hash(n: dict) -> str:
    return hashlib.blake2b(_item_text(n, True).encode("utf-8", "surrogatepass"), digest_size=8).hexdigest()


def _in_trash(store, i: str, was: float, own: str, has=None) -> bool:
    """Whether an item is in the library's trash, as the file the index knew (its time, and one hash of what it said) or as a later one that has all
    of its words: deleted in the app, here or on another computer. (A sync program may keep times to the second, or two.)"""
    for p in Path(store.trash_dir).glob(f"{i}-*/{i}.md"):
        try:
            there = p.stat().st_mtime_ns
            same = there == was or (there % 10**9 == 0 or was % 10**9 == 0) and abs(there - was) < 2 * 10**9
            if (same or there > was) and (_own_hash(n := store.read_file(i, p)) == own or has is not None and has(n)):
                return True
        except (OSError, ValueError):
            continue
    return False


def _named_by_file(store, n: dict) -> bool:
    """Whether an item is known by its file's name only, so that it may be another one renamed. (One with an id of its own in
    the file keeps that under any name.)"""
    from .layout import read_id
    try:
        return not n.get("_torn") and read_id(store.note_path(n["id"])) is None
    except (KeyError, FileNotFoundError):
        return False


def _renamed(store, went: dict, new: list[tuple[str, frozenset]]) -> dict[str, str]:
    """Which of the items that went (id: (item, its words)) is which of the new ones (id, words): {old id: new id}. A new file with at least
    half of the words, seen first as the old one went, is that one renamed, and maybe edited, which ends the words the edit took out.
    One file is one other, the most alike."""
    alike = sorted(((len(words.keys() & its) / len(its | words.keys()), i, nid) for i, (_n, words) in went.items() for nid, its in new
                    if len(words.keys() & its) * 2 >= len(words)), reverse=True)
    found: dict[str, str] = {}
    for _much, i, nid in alike:
        if i not in found and nid not in found.values():
            found[i] = nid
    return found


def files_changed(store, gone: list[dict], read: list[dict], notes: dict, stat: dict, came=()) -> set[str]:
    """The index found the files of the items in `gone` away, and has read those in `read`, new or changed (notes: all it knew until now,
    stat: their files' time and size, came: ids that are new since it began to miss those in `gone`). Keeps the words of the private ones that
    are gone, unless they were renamed, and which items have them. (What ends that: _settle.)
    Returns the ids whose words could not be kept: the index keeps those."""
    state = Path(store.root) / "state"
    away = {n["id"] for n in gone}
    here = {i: n for i, n in {**notes, **{n["id"]: n for n in read}}.items() if i not in away}
    with _lost_lock:
        try:
            lost = _read_lost(store.root)
            times = {n["id"]: stat[n["id"]][0] if stat.get(n["id"]) else 0 for n in gone}
            gone = [n for n in gone if not _in_trash(store, n["id"], times[n["id"]], _own_hash(n))]
            if not gone and not lost:
                return set()
            s = paths.read_known(state / SETTINGS_FILE)
            kinds_set = set((_settings_from(s) if s or not _had(state, SETTINGS_FILE) else CLOSED)["private_by_default"])
            known = paths.read_known(state / SEEN_FILE)
            every = {**{i: {"id": i, "private": True} for i in known}, **notes, **here}

            def private(n: dict) -> bool:
                return _compute(n, every, kinds_set)

            def under(n: dict) -> bool:
                return n.get("parent") in every and private(every[n["parent"]])
            new = {n["id"] for n in read if n["id"] not in notes} | set(came)
            lost = came_back(store, {n["id"]: n for n in read}, under)
            now = dict(lost)
            # what went: the hash() of its words, to compare them with what the index has, and the hash to keep
            went = {n["id"]: (n, words) for n in gone if (n["id"] in known or private(n)) and (words := dict(_words_of(store, n, under(n), _both_hashes)))}
            held = [(i, _words_here(store, n, under(n))) for i, n in here.items() if private(n)] if went else []
            renamed = _renamed(store, went, [(i, its) for i, its in held if i in new and _named_by_file(store, here[i])] if went else [])
            still = _still_lost(lost)
            index, have = _lost_index(still), {i: {renamed.get(x, x) for x in _holders(r)} for i, r in still.items()}
            for n in read if still else ():  # what was lost before may be in one of these
                if private(n):
                    for i in {i for h in index.keys() & _words_of(store, n, under(n)) for i in _ids(index[h])}:
                        if _against(store, i, still[i], n, under(n)) == "all":
                            have[i].add(n["id"])
            now.update({i: {**r, "in": sorted(have[i])} for i, r in still.items() if have[i] != set(_holders(r))})
            for i, (n, words) in went.items():
                needed = _needed(store, n, under(n), hash) or words.keys()
                if i in renamed or _shared_as_is(store, n, needed, words, here.values(), private, under):
                    continue
                _add_lost(now, i, {"title": str(n.get("title") or i), "type": str(n.get("type") or "note"), "parent": str(n.get("parent") or ""),
                                   "links": sorted({*(n.get("links") or []), *(n.get("cites") or []),
                                                    *(m[1].strip().lower() for m in _LINK_RE.finditer(str(n.get("body") or "")))} & notes.keys()),
                                   "in": [x for x, its in held if needed <= its], "words": _packed(words.values()),
                                   "edge": _packed(k for h, k in words.items() if h not in needed), "file": times[i], "own": _own_hash(n)})
            if now != lost:
                _write_lost(store.root, now)
        except OSError as e:
            print(f"[research_brain] privacy: couldn't keep the words of what is gone: {applog.why(e)}")
            return {n["id"] for n in gone}
    return set()


def _shared_as_is(store, old: dict, needed: set, words: dict, here, private, under) -> bool:
    """Whether an item that you marked shareable yourself says just what the old one did. Not one that quotes it, or is shareable by default:
    you may have forgotten that."""
    size = len(_item_text(old, True))
    return any(explicit_flag(n) is False and size / 2 <= len(_item_text(n, True)) <= size * 2 and not private(n)
               and needed <= _words_of(store, n, under(n), hash) and _needed(store, n, under(n), hash) <= words.keys() for n in here)


def _add_lost(now: dict, i: str, rec: dict) -> None:
    """Put a loss in the list, unless it is in it: then it is not told twice, and not at all when you let it go, here or on another computer,
    and it was not back here since. An older, shorter version of one that is lost doesn't count either."""
    words, same = set(_lost_words(rec)), _which(i, rec)
    rec |= {"at": dt.datetime.now().astimezone().isoformat(timespec="seconds"), "t": time.time()}
    for j, r in [(j, r) for j, r in now.items() if j != UNKNOWN and _base(j) == i]:
        if r.get("back"):
            if _which(j, r) == same:
                rec["t"] = _after(now.pop(j))
        elif _which(j, r) == same or not r.get("over") and words <= set(_lost_words(r)):
            return
    now[_free(i, now)] = rec


def _packed(words) -> str:
    return base64.b64encode(array.array("Q", sorted(words)).tobytes()).decode()


def lost_items() -> list[dict]:
    """The private items whose files went away and whose words are still held back: [{id, title, at, part: its file is there, but
    not all of what it said}], the newest first."""
    idx = _fresh_index()
    rest = sorted(((_when(r), i, r) for i, r in (idx.get("lost") or {}).items() if i not in idx["quiet"]), key=lambda x: x[:2], reverse=True)
    return [{"id": i, "title": str(r.get("title") or i), "at": str(r.get("at") or ""), "part": i in idx["part"]} for _t, i, r in rest]


def lost_unknown() -> bool:
    """Whether the list of them was lost or damaged itself, so that there may be more."""
    return bool(_fresh_index().get("lost_unknown"))


def let_go(ids) -> None:
    """You deleted these yourself: their words count no more, as with an item deleted in the app. (Their names still do: SEEN_FILE.)
    UNKNOWN: you go on without the list that was lost."""
    _end_lost(ids)
    refresh()


def _recall(idx: dict, ws: list[str]) -> None:
    """Put the runs of an outgoing text that a lost item held among the indexed ones: hash() of a run is not known before the
    run itself is there again."""
    for i in range(len(ws) - SHINGLE + 1):
        run = tuple(ws[i:i + SHINGLE])
        if (owners := idx["lost_words"].get(_kept_hash(run))) and (h := hash(run)) not in idx["public"]:
            owners = _ids(owners) - idx["quiet"]
            had = idx["shingles"].get(h, ())
            had = set(had if isinstance(had, tuple) else (had,))
            if not owners <= had:
                idx["shingles"][h] = tuple(had | owners)
                idx["documents"].clear()


def _unknown_notes(layout, notes: list[dict]) -> str:
    """Why there may be notes of which nothing is known, for a person, or "": a folder that held notes and is not there, one
    that can't be opened with none of its notes in the index, or any note file when there is no index. (Of the others the
    index has the lock and the words.)"""
    if layout is None:
        return ""
    known = {layout.type_dir(n["type"]) for n in notes} if _store._meta_ok() else set()
    if layout.gone:
        return str(_store.away()[0])
    for p in layout.unread:
        if not _store._meta_ok() or (p.suffix != ".md" and known.isdisjoint((p, *p.parents))):
            return (f"research brain can't open {p} just now, so which of your notes are private is not known. Another program may be "
                    "using it, or your computer does not let research brain in.")
    return ""


def _rebuild(key) -> None:
    """What is private now, and what was when it was last seen and is in the library no more (deleted here, or its file
    moved away, also while the app was closed): earlier answers, findings and links about it are still there. It stops
    counting once an item with its id is there again and shareable. That is its id and title; for its words see files_changed()."""
    global _index
    failed = False
    try:
        notes = list(_store.all())
    except Exception as e:  # fail closed: with no way to tell what's private, nothing goes to an AI
        print(f"[research_brain] privacy index failed: {applog.why(e)}")
        notes, failed = [], True
    kinds_set, held = set(settings()["private_by_default"]), _held_at is not None
    layout = getattr(_store, "layout", None)
    why = _unknown_notes(layout, notes)
    failed = failed or held or bool(why)
    by_id = {n["id"]: n for n in notes if isinstance(n, dict) and n.get("id")}
    try:
        seen = _load_seen()
    except OSError as e:
        print(f"[research_brain] privacy: couldn't read {SEEN_FILE}: {type(e).__name__}")
        seen, failed = {}, True
        if isinstance(e, paths.Odd):
            why = why or f"{e} It says which items were private: until then nothing goes to an AI."
    try:
        listed = _read_lost(_store.root)
        lost_unknown, lost = UNKNOWN in listed, _still_lost(listed)
    except OSError as e:
        print(f"[research_brain] privacy: couldn't read {LOST_FILE}: {type(e).__name__}")
        listed, lost, lost_unknown, failed = {}, {}, False, True
    saved = dict(seen)
    for i, r in lost.items():
        if _base(i) not in by_id:
            seen.setdefault(_base(i), [_title_key(r.get("title") or "")])
    gone = {i: {"id": i, "private": True} for i in seen if i not in by_id}  # what hangs on one of them stays private too
    hangs_on = {**gone, **by_id}
    private = {i for i, n in by_id.items() if held or _compute(n, hangs_on, kinds_set)}
    quiet, part = set(), set()
    try:
        if listed and not failed:
            lost, quiet, part = _settle(by_id, private)
    except OSError as e:  # (something can't be opened just now: then all of them are still lost)
        print(f"[research_brain] privacy: couldn't look for what was gone: {applog.why(e)}")
    shingles: dict[int, str | tuple] = {}  # hash -> the item's id, or a tuple of ids when several hold the words

    def index(h: int, owner: str) -> None:
        had = shingles.setdefault(h, owner)
        if had != owner and (had if isinstance(had, tuple) else (had,))[-1] != owner:
            shingles[h] = (had if isinstance(had, tuple) else (had,)) + (owner,)
    bare: set[str] = set()
    titles: dict[str, str] = {}
    links: dict[str, str] = {}  # titles, and every other name a link can use
    names: dict[str, list[str]] = {}  # to be remembered, see _load_seen
    keep: dict = {}
    unread = ""  # why the words of something private are not known, for a person
    stems = layout.names() if layout is not None else {}
    for nid in () if held else sorted(private):  # (nothing is sent meanwhile, so there is nothing to compare)
        n = by_id[nid]
        parent_private = str(n.get("parent") or "") in private
        item_text = _item_text(n, parent_private)
        hit = _item_cache.get(nid)
        try:
            own, version = _fulltext_file(nid) if n.get("has_text") or n.get("type") == "paper" else (None, 0)
        except OSError as e:  # its words as they were last read; when they never were, fail closed
            own, version = None, hit[0][1] if hit and hit[0] else None
            if version is None and (n.get("has_text") or n.get("has_pdf")):
                failed, unread = True, _text_unread(e)
        ck = (hash(item_text), version)  # by the words themselves: other programs don't touch `updated`
        if hit and hit[0] == ck:
            hs = hit[1]
        else:
            hs = set(_shingle_hashes(_counted(item_text), True))
            if hit and hit[0] and hit[0][1] and (not version or not version[1]) and n.get("type") == "paper":
                hs |= hit[1]  # its text is gone or was wiped while the app runs: what it said stays known
                version = hit[0][1]
                ck, own = (ck[0], version), None
            if own is not None:  # all of it (an import keeps 4 million characters at most)
                try:
                    hs.update(_shingle_hashes(_counted(own.read_text(encoding="utf-8", errors="ignore")), True))
                except OSError as e:  # fail closed: its words can't be told apart just now
                    print(f"[research_brain] privacy: couldn't read the text of a private item: {type(e).__name__}")
                    failed, ck, unread = True, None, _text_unread(e)
            hs = frozenset(hs)
        keep[nid] = (ck, hs)
        for h in hs:
            index(h, nid)
        tk = _title_key(n.get("title") or "")
        # its title first; then what else links call it, and what they called it before (someone's link may still)
        names[nid] = [] if n.get("type") == "fragment" else list(dict.fromkeys(
            [tk] + [x for x in _link_names(n, stems.get(nid, "")) + seen.get(nid, []) if x]))[:MAX_NAMES]
    # private idea cards (written by hand, or on a private paper) are fingerprinted too, so the guard
    # backs up the cards module's own filters
    cards_found = _private_cards(private | set(gone), {} if failed else by_id)
    if isinstance(cards_found, str):
        unread, failed, cards_found = f"{cards_found} Until then nothing goes to an AI: some may be private.", True, []
    for c in cards_found:
        cid = str(c.get("id") or "")
        if not cid:
            continue
        txt = " ".join(str(x) for x in (c.get("text"), c.get("latex"), (c.get("quantity") or {}).get("conditions")) if x)
        hs = frozenset(_shingle_hashes(_counted(txt), True))
        for h in hs:
            index(h, cid)
        names[cid] = []
        bare.add(cid)
    from . import cards
    try:
        known = by_id.keys() | (cards.card_store().ids() if getattr(cards, "_cs", None) is not None else set())
    except OSError:  # (their folder can't be opened, so nothing is sent)
        known = by_id.keys()
    names.update({i: v for i, v in seen.items() if i not in known})
    if names != saved and not failed:
        _save_seen(names)
    unknown = UNKNOWN in names
    for i, own_names in names.items():
        if i == UNKNOWN:
            continue
        private.add(i)
        if i.count("-") >= 2 and re.search("[a-z]", i):   # (not "2026-10-12", a date in any text)
            bare.add(i)
        for k, name in enumerate(own_names):
            if name:
                links.setdefault(name, i)
                if not k:
                    titles.setdefault(name, i)
    _item_cache.clear()
    _item_cache.update(keep)
    # a shareable item's title that equals a private one's: links by that title are not private
    for i, n in by_id.items():
        if i not in private and n.get("type") != "fragment":
            titles.pop(_title_key(n.get("title") or ""), None)
            links.pop(_title_key(n.get("title") or ""), None)
    # ...and its words aren't either: a thesis and its journal version (or a preprint and the paper) share a title,
    # and the shareable one is named in every library chat's paper list. Its title's shingles matched the private
    # one's, so every library and region question was refused. Text that is also a shareable item's title or
    # author list is public, so it doesn't count as a copy of the private item.
    public: set[int] = set()
    if shingles or lost:
        for i, n in by_id.items():
            if i in private or n.get("type") == "fragment":
                continue
            au = n.get("authors")
            au = " ".join(str(a) for a in au) if isinstance(au, list) else str(au or "")
            for said in (n.get("title") or "", au):
                ws = _counted(said)
                if len(ws) >= SHINGLE:
                    public.update(_shingle_hashes(ws, False))
        if public:
            shingles = {h: o for h, o in shingles.items() if h not in public}
    all_links: dict[str, str] = {}
    for i, n in by_id.items():
        if n.get("type") != "fragment":
            for name in (_title_key(n.get("title") or ""), *_link_names(n, stems.get(i, ""))):
                if name:
                    all_links.setdefault(name, i)
    _index = {"key": key, "cheap": _cheap_key(), "private": frozenset(private), "shingles": shingles,
              "bare": frozenset(bare), "titles": titles, "links": links, "ends": frozenset(x[-k:] for x in (*private, *links) for k in (1, 2, 3)), "all_links": all_links, "all_ids": frozenset(by_id), "by_id": by_id,
              "cards": {str(c.get("id") or ""): c for c in cards_found}, "documents": {},
              "types": {str(n.get("type") or "note") for n in by_id.values()}, "lost": lost, "lost_words": _lost_index(lost), "lost_unknown": lost_unknown, "quiet": quiet, "part": part, "public": public,
              "failed": failed, "why": why or unread, "unread": unread, "unknown": unknown, "known": known}


# ---------------------------------------------------------------- the check
def _document(idx: dict, pid: str) -> frozenset:
    """The indexed shingles that stand in the document of a paper: its title, its abstract and the text read from its pages,
    not what you wrote about it. Kept until the index is made again or the text is another one."""
    try:
        path, version = _fulltext_file(pid)
    except OSError:  # its words count as private ones then
        path, version = None, None
    hit = idx["documents"].get(pid)
    if hit and hit[0] == version:
        return hit[1]
    n = idx["by_id"][pid]
    out: set[int] = set()
    parts = [str(n.get("title") or ""), str(n.get("abstract") or "")]
    try:
        if path is not None:
            parts.append(_LINK_SPAN_RE.sub(" ", path.read_text(encoding="utf-8", errors="ignore")))  # without its [[page 3]]
    except OSError as e:  # its words count as private ones then
        print(f"[research_brain] privacy: couldn't read the text of a paper: {type(e).__name__}")
        version = None
    for part in parts:
        out.update(h for h in _shingle_hashes(_counted(part), False) if h in idx["shingles"])
    idx["documents"][pid] = (version, frozenset(out))
    return idx["documents"][pid][1]


def _unpublished(idx: dict, owner: str, hits: list, named) -> list:
    """The matches ([(place, shingle, weight)]) of a private item that are its own words, and not those of a shareable
    paper it quotes: a sentence that stands in the paper is published, and the paper may go to an AI, with or without the
    note. Only papers that can explain a match are read: the item's own paper, those it links to or cites, and those
    `named()` in what is being sent.
    Nothing excuses the text of a private paper, nor what hangs on one, also not a shareable copy of it: papers are
    shareable until you lock them, so such a copy is more likely one you forgot than one you chose to share."""
    by_id, private = idx["by_id"], idx["private"]
    n = by_id.get(owner) or idx["cards"].get(owner) or idx["lost"].get(owner) or {}
    parent = str(n.get("parent") or n.get("paper") or "")
    if n.get("type") == "paper" or (parent in private and (by_id.get(parent) or {}).get("type", "paper") == "paper"):
        return hits
    own = [parent, *(n.get("links") or []), *(n.get("cites") or []),
           *sorted(named_ids("\n".join(s for k in (*TEXT_FIELDS, "quote", "text") for s in _strings(n.get(k)))))]
    papers = (i for ids in (lambda: own, named) for i in ids()
              if i not in private and (by_id.get(i) or {}).get("type") == "paper")
    for pid in itertools.islice(dict.fromkeys(papers), MAX_EXPLAIN):
        published = _document(idx, pid)
        hits = [x for x in hits if x[1] not in published]
        if not hits:
            break
    return hits


def _copied(hits: list) -> float:
    """How many of an item's matches don't overlap, by weight."""
    end, n = 0, 0.0
    for i, _h, weight in hits:
        if i >= end:
            end, n = i + SHINGLE, n + weight
    return n


def find_leaks(text: str, min_matches: int = MIN_MATCHES, *, sources=()) -> list[str]:
    """Ids of private items whose id or text appears in `text` (empty = clean). `min_matches`: how many
    non-overlapping 8-word shingles of one item count as a copy (memory's short findings use 1). `sources`: ids of
    items the caller knows are in the text; what a private item quotes of a paper is looked for there too."""
    idx = _fresh_index()
    if not text or not (idx.get("private") or idx.get("lost_words")):
        return []
    found: dict[str, None] = {}
    if "[[" in text:
        for m in _LINK_RE.finditer(text):
            hit = _linked_private(idx, m.group(1))
            if hit:
                found[hit] = None
    if _MD_HINT_RE.search(text):
        starts = functools.cache(lambda: _text_starts(text))
        for m in _MD_LINK_RE.finditer(text):
            hit = _md_private(idx, text, m, starts)
            if hit:
                found[hit] = None
    low = text.lower()
    if idx["bare"]:
        for tok in set(_BARE_ID_RE.findall(low)):
            if tok in idx["bare"]:
                found[tok] = None
    sh = idx["shingles"]
    if sh or idx["lost_words"]:
        ws = _counted(text)
        if idx["lost_words"]:
            _recall(idx, ws)
        hits: dict[str, list] = {}
        n = SHINGLE
        for i in range(len(ws) - n + 1):
            h = hash(tuple(ws[i:i + n]))
            owners = sh.get(h)
            if owners is None:
                continue
            weight = 0.5 if sum(len(w) == 1 and w > "z" for w in ws[i:i + n]) > n // 2 else 1  # Chinese, Japanese: see words()
            for owner in owners if isinstance(owners, tuple) else (owners,):
                hits.setdefault(owner, []).append((i, h, weight))

        @functools.cache
        def named() -> list[str]:
            return [*(sources or ()), *mentioned_ids(split_library_list(text)[1])]
        for owner, own in hits.items():
            if owner not in found and _copied(own) >= min_matches and _copied(_unpublished(idx, owner, own, named)) >= min_matches:
                found[owner] = None
    return list(found)


def _agent_label(agent) -> str:
    if agent is None:
        return "the AI agent"
    return str(getattr(agent, "name", "") or getattr(agent, "id", "") or "the AI agent")


def guard_prompt(text: str, agent, *, sources=None) -> None:
    """Refuse (raise PrivacyError) if any private item's text or id is in `text`. `sources`: ids the caller
    knows went into the text (see find_leaks). No-op for the local-AI exception."""
    if local_exception(agent):
        return
    if _fresh_index(sending=True).get("failed"):
        if said := on_hold() or _index.get("why"):
            raise PrivacyError(f"Nothing was sent to {_agent_label(agent)}. {said}")
        raise PrivacyError(f"research brain couldn't check which of your notes are private just now, so nothing was "
                           f"sent to {_agent_label(agent)}. Try again in a moment; if it keeps happening, restart research brain.")
    leaks = find_leaks(text or "", sources=sources)
    if not leaks:
        return
    titles = []
    idx = _fresh_index()
    by_id, lost = idx.get("by_id") or {}, idx.get("lost") or {}
    for i in leaks[:3]:
        t = (by_id.get(i) or lost.get(i) or {}).get("title") or i
        titles.append(f"“{t[:60]}”")
    more = f" and {len(leaks) - 3} more" if len(leaks) > 3 else ""
    away = next((i for i in leaks if i in lost), None)
    name = f"“{str(lost[away].get('title') or away)[:60]}”" if away else ""
    gone = (f" Part of what {name} said is missing from its file. If you took it out yourself, say so in " if away and away in idx["part"]
            else f" The file of {name} is gone from your library. If you deleted it yourself, say so in ") + (
            "Settings, Permissions: then its words no longer count as private.") if away else ""
    raise PrivacyError(
        f"This includes private notes ({', '.join(titles)}{more}), so nothing was sent to {_agent_label(agent)}. "
        "Private notes stay on this computer. Leave them out, or mark them shareable (the lock in the note's "
        f"header) if you want the AI to read them.{gone}", ids=leaks)


def hide_ids(text: str) -> str:
    """Private ids written bare (e.g. in a model's own JSON request echoed back to it) become "(hidden)"."""
    idx = _fresh_index()
    priv = idx.get("private")
    if not text or not priv:
        return text
    return re.sub(r"[a-z0-9][a-z0-9-]*", lambda m: "(hidden)" if m.group(0) in priv else m.group(0), text)


_MARKER_RE = re.compile(r"(?i)\s*(?:page|section)\b")  # [[page 3]] in a paper's text (app/chunks.py)


def scrub(text: str, agent=None) -> str:
    """Links to private notes ([[id]], [[title]], [text](file.md), see _linked_private) become "[[a private note]]". When it
    is not known which deleted ones were private (UNKNOWN), so does every [[link]] to something that is not in the library."""
    if not text or not ("[[" in text or _MD_HINT_RE.search(text)) or local_exception(agent):
        return text
    idx = _fresh_index()
    private = idx.get("private")
    if not private and not idx.get("unknown"):
        return text

    def sub(m):
        t = m.group(1)
        lost = idx["unknown"] and not _MARKER_RE.match(t) and not _linked(t, idx["all_ids"], idx["all_links"]) and t.strip().lower() not in idx["known"]
        return REDACTED if lost or _linked_private(idx, t) else m.group(0)

    text = _LINK_RE.sub(sub, text)
    starts = functools.cache(lambda: _text_starts(text))
    spans, labels, lines = [], set(), {}   # lines: where the [label]: target lines are, and which of them go to a private item
    for m in _MD_LINK_RE.finditer(text):
        hit = bool(_md_private(idx, text, m, starts))
        if hit:
            spans.append(_md_span(idx, text, m, starts))
        if m.lastgroup == "ref":
            label = " ".join(m[0][m[0].index("[") + 1:m[0].index("]")].split()).casefold()
            ats, hits = lines.setdefault(label, ([], []))
            ats.append(m.start())
            hits.append(hit)
            if hit:
                labels.add(label)
    spans += _files_named(idx, text)
    if labels:  # [its title][1], [its title][] and [its title], whose line further down goes to it
        for m in re.finditer(r"!?\[([^\[\]\n]*(?:\n[^\[\]\n]+)?)\](?:[ ]?\[([^\[\]\n]*)\])?(?![:(])", text):
            label = " ".join((m[2] or m[1]).split()).casefold()
            if label in labels and (m[2] is not None or len(label) > 3) and (
                    # (the items of a request each have a [1] of their own. Which one a line belongs to can't be told: the next
                    # such line counts and the one before)
                    any(lines[label][1][max(0, (at := bisect.bisect(lines[label][0], m.start())) - 1):at + 1]) or _linked_private(idx, m[1])):
                spans.append((*m.span(), REDACTED))
    out, end = [], 0
    for start, stop, put in sorted(spans):
        if start >= end:  # (a link round another one goes with all that is in it)
            out += [text[end:start], put]
        end = max(end, stop)
    return "".join([*out, text[end:]]) if out else text


def copies_private(text: str) -> list[str]:
    """Private items a short text (a memory finding) names or copies at least 8 words of."""
    return find_leaks(text, min_matches=1)


def split_library_list(text: str) -> tuple[str, str]:
    """(the library list block, the text without it): the list names every paper by title (app/libctx.py
    catalog), which the log shows as one line instead of as items whose text was sent."""
    at = (text or "").find("THE STUDENT'S LIBRARY (")
    if at < 0:
        return "", text or ""
    end = text.find("\n\n---\n", at)
    end = len(text) if end < 0 else end
    return text[at:end], text[:at] + text[end:]


def mentioned_ids(text: str, limit: int = 200) -> list[str]:
    """Library ids the text names as [[id]] (for the audit log)."""
    ids = _fresh_index().get("all_ids") or frozenset()
    if not text or not ids or "[[" not in text:
        return []
    out: dict[str, None] = {}
    for m in _LINK_RE.finditer(text):
        t = m.group(1).strip().lower()
        if t in ids:
            out[t] = None
            if len(out) >= limit:
                break
    return list(out)


def named_ids(text: str) -> set[str]:
    """Library ids that any link in the text names, whatever form it has: what one who reads it has been told of."""
    idx = _fresh_index()
    if not text or not idx.get("all_ids"):
        return set()
    targets = {m.group(1) for m in _LINK_RE.finditer(text)} | {t for m in _MD_LINK_RE.finditer(text) for t in _md_targets(m)}
    return {i for t in targets if t and (i := _linked(t, idx["all_ids"], idx["all_links"]))}


# ---------------------------------------------------------------- audit log
def _log_path() -> Path | None:
    d = _state_dir()
    return None if d is None else d / LOG_FILE


def log_send(agent, purpose: str, item_ids, n_chars: int, library_list=None, typed_chars: int = 0,
             pictures: int = 0) -> dict | None:
    """Append one line to vault/state/ai_log.jsonl (no content). Never raises. `library_list`: the papers named
    only in the library list (titles, app/libctx.py catalog), kept apart from the items whose text was sent.
    `typed_chars`: how much of the send is what you typed (your question, a follow-up, text you pasted into the box);
    the rest is context research brain added (papers, notes, the conversation so far). 0 for anything automatic.
    AI usage shows the two apart (app/budget.py usage: input is what you typed, context what was added)."""
    p = _log_path()
    if p is None:
        return None
    model = ""
    try:
        from . import agents as _agents
        model = _agents.model_for(getattr(agent, "id", "")) if agent is not None else ""
    except Exception:
        model = ""
    ids = list(dict.fromkeys(str(i) for i in (item_ids or []) if i))[:200]
    _last_purpose[str(getattr(agent, "id", "") or "")] = str(purpose or "other")[:40]
    entry = {"at": dt.datetime.now().astimezone().isoformat(timespec="seconds"),
             "agent": str(getattr(agent, "id", "") or ""), "agent_name": str(getattr(agent, "name", "") or ""),
             "kind": str(getattr(agent, "kind", "") or ""), "model": model, "purpose": str(purpose or "other")[:40],
             "items": ids, "private_items": [i for i in ids if is_private_id(i)], "chars": int(n_chars or 0),
             "typed_chars": max(0, min(int(typed_chars or 0), int(n_chars or 0)))}
    if pictures:
        entry["pictures"] = int(pictures)
    lib = list(dict.fromkeys(str(i) for i in (library_list or []) if i and str(i) not in ids))[:2000]
    if library_list is not None:
        entry["library_list"] = lib
        entry["private_items"] += [i for i in lib if is_private_id(i)]
    line = json.dumps(entry, ensure_ascii=False) + "\n"
    try:
        with _log_lock:
            try:
                if p.stat().st_size + len(line) > LOG_MAX_BYTES:
                    from . import fsio as _fsio  # Windows: retried while a scanner or sync client holds the file
                    _fsio.replace(p, p.with_name("ai_log.1.jsonl"))
            except FileNotFoundError:
                pass
            fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
            with os.fdopen(fd, "a", encoding="utf-8", newline="\n") as f:
                f.write(line)
    except OSError as e:
        print(f"[research_brain] couldn't write the AI log: {applog.why(e)}")
        return None
    return entry


_last_purpose: dict[str, str] = {}  # agent id -> the purpose of its latest send (what its next answer is for)


def _append(p: Path, entry: dict) -> bool:
    line = json.dumps(entry, ensure_ascii=False) + "\n"
    try:
        with _log_lock:
            try:
                if p.stat().st_size + len(line) > LOG_MAX_BYTES:
                    from . import fsio as _fsio  # Windows: retried while a scanner or sync client holds the file
                    _fsio.replace(p, p.with_name(p.stem + ".1.jsonl"))
            except FileNotFoundError:
                pass
            fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
            with os.fdopen(fd, "a", encoding="utf-8", newline="\n") as f:
                f.write(line)
    except OSError as e:
        print(f"[research_brain] couldn't write {p.name}: {applog.why(e)}")
        return False
    return True


def log_reply(agent, n_chars: int, purpose: str | None = None) -> dict | None:
    """Append one line to vault/state/ai_replies.jsonl: how much an agent wrote back (no content). Never raises.
    The purpose is the one given, else that of the agent's latest send (an answer follows its request)."""
    d = _state_dir()
    if d is None or not n_chars:
        return None
    aid = str(getattr(agent, "id", "") or "")
    entry = {"at": dt.datetime.now().astimezone().isoformat(timespec="seconds"), "agent": aid,
             "purpose": str(purpose or _last_purpose.get(aid) or "other")[:40], "chars": int(n_chars)}
    return entry if _append(d / REPLY_FILE, entry) else None


def _read_jsonl(p: Path, limit: int) -> list[dict]:
    """The newest `limit` entries of p and its rotated copy, newest first."""
    out: list[dict] = []
    for f in (p, p.with_name(p.stem + ".1.jsonl")):
        try:
            lines = f.read_text(encoding="utf-8").splitlines()
        except OSError:
            continue
        for line in reversed(lines):
            try:
                e = json.loads(line)
            except ValueError:
                continue
            if isinstance(e, dict):
                out.append(e)
                if len(out) >= limit:
                    return out
    return out


def read_replies(limit: int = 5000) -> list[dict]:
    d = _state_dir()
    return [] if d is None else _read_jsonl(d / REPLY_FILE, max(1, min(int(limit or 5000), 20000)))


def read_log(limit: int = 200) -> list[dict]:
    """The most recent entries, newest first (both the current and the rotated file)."""
    p = _log_path()
    if p is None:
        return []
    limit = max(1, min(int(limit or 200), 5000))
    out: list[dict] = []
    for f in (p, p.with_name("ai_log.1.jsonl")):
        try:
            lines = f.read_text(encoding="utf-8").splitlines()
        except OSError:
            continue
        for line in reversed(lines):
            try:
                e = json.loads(line)
            except ValueError:
                continue
            if isinstance(e, dict):
                out.append(e)
                if len(out) >= limit:
                    return out
    return out


# ---------------------------------------------------------------- the agents layer's entry point
_approved: dict[tuple, float] = {}  # what was let through -> until when; the key holds the index it was checked with
APPROVE_TTL = 5.0


def _akey(agent, text: str, index_key) -> tuple:
    return (getattr(agent, "id", None), hash(text), len(text), index_key)


_UNSENDABLE = re.compile("[\x00\ud800-\udfff]")  # a zero byte, half a surrogate pair: no command line or file takes them


def check_send(agent, purpose: str, parts, *, sources=None, approve=(), typed: int = 0, pictures: int = 0) -> list[str]:
    """What the agents layer calls before anything reaches a model: scrub each of `parts` (the outgoing
    strings), guard them, log the send, and remember the strings it approved, plus `approve` (strings, or a
    function of the scrubbed parts returning the exact strings a nested call will see), so the backend's
    own wrapper doesn't check and log the same send twice. Returns the scrubbed parts. Raises PrivacyError.

    A nested call (a backend's own wrapper, purpose "other") whose longest part was approved a moment ago is the
    same send: only its other (short, e.g. a fixed instruction) parts are checked, and it isn't logged again. A
    caller that names its purpose is a request of its own and is always logged when anything in it is new (two
    figures polished one after the other share their long instruction, and both are requests)."""
    parts = [_UNSENDABLE.sub("", p) if isinstance(p, str) else "" for p in parts]
    if not configured() or not any(parts):
        return parts
    now = time.monotonic()
    with _lock:
        ikey = _fresh_index(sending=True).get("key")  # an item made private since then ends every approval
        for k in [k for k, t in _approved.items() if t < now]:
            _approved.pop(k, None)
        ok = [bool(p) and _akey(agent, p, ikey) in _approved for p in parts]
    longest = max(range(len(parts)), key=lambda i: len(parts[i]))
    if all(o or not p for o, p in zip(ok, parts)):
        return parts
    clean = [p if o else scrub(p, agent) for p, o in zip(parts, ok)]
    todo = "\n".join(c for c, o in zip(clean, ok) if not o)
    guard_prompt(todo, agent, sources=sources)
    if not ok[longest] or (purpose or "other") != "other":
        joined = "\n".join(clean)
        listed, rest = split_library_list(joined)
        log_send(agent, purpose, list(sources or []) + mentioned_ids(rest), len(joined),
                 library_list=mentioned_ids(listed, limit=2000) if listed else None, typed_chars=typed, pictures=pictures)
    extra = approve(clean) if callable(approve) else approve
    with _lock:
        for s in list(clean) + list(extra or ()):
            if s:
                _approved[_akey(agent, s, ikey)] = now + APPROVE_TTL
    return clean

