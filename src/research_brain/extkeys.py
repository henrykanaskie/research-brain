"""The browser extension's own key.

research brain answers only this computer (app/security.py), and only programs its owner let in (app/localauth.py).
The Chrome extension runs in your browser and can't read the token file, so it gets a key of its own:

1. Library settings > Adding papers > "Get connect code" asks for a one-time code (POST /api/extension/code): 128
   random bits, single use, valid for 10 minutes, and only its SHA-256 is kept (in memory).
2. You paste it into the extension's popup, which trades it for a key (POST /api/extension/connect, only from the
   extension's origin): 256 random bits, sent as "Authorization: Bearer". Only the key's SHA-256 is stored, in the
   per-user settings.json (never in the library, so a library zip carries no keys).
3. Library settings lists the connected browsers with when each was last used; Revoke deletes the hash, so that
   browser is locked out at once.

The key does what the extension does and nothing else: EXTENSION_OK lists every method and path it may use, and
anything not listed, including any endpoint added later, answers 403.

Tries are rate limited: at most 10 failed ones per client address and 30 in total per 10 minutes; past that every
try gets 429 until the window passes (so codes can't be guessed in bulk, on top of their 128 bits).
"""
from __future__ import annotations

import hashlib
import hmac
import re
import secrets
import threading
import time
from datetime import datetime, timezone

from . import paths

CODE_TTL = 600              # seconds a connect code stays valid
MAX_KEYS = 20
FAIL_WINDOW = 600
FAIL_PER_CLIENT = 10
FAIL_TOTAL = 30
SEEN_EVERY = 300            # write last_seen to settings.json at most this often per key
# The setting's name is from versions before 3.1, which kept other kinds of key in the same list. Those open nothing
# now: entries of any other kind are passed over, and written back as they are.
SETTINGS_KEY = "paired_devices"
KIND = "extension"

# What the extension's key may do (extension/*.js). {x} is one path segment.
EXTENSION_OK = """
GET /api/search
GET /api/match
GET /api/topics
POST /api/topics
POST /api/topics/{slug}/notes
POST /api/clip
GET /api/fragments
PATCH /api/fragments/{fid}
DELETE /api/fragments/{fid}
POST /api/fragments/restore
POST /api/import/linked
GET /api/import/linked/prefs
POST /api/import/url
POST /api/import/pdf-bytes
GET /api/cite/search
GET /api/cite/styles
PUT /api/cite/settings
POST /api/cite/keys
POST /api/cite/format
POST /api/extension/open
"""


def _patterns(table: str) -> dict[str, re.Pattern]:
    by: dict[str, list[str]] = {}
    for line in table.split("\n"):
        if line:
            method, path = line.split()
            by.setdefault(method, []).append(
                "".join(r"[^/\s]+" if p.startswith("{") else re.escape(p) for p in re.split(r"(\{[^}]+\})", path)))
    return {m: re.compile("|".join(ps)) for m, ps in by.items()}


_OK = _patterns(EXTENSION_OK)

_lock = threading.Lock()
_codes: dict[str, float] = {}          # sha256(code) -> expiry (monotonic)
_fails: list[tuple[float, str]] = []    # (time, client) of failed tries
_seen: dict[str, float] = {}            # key id -> last time written to settings


def _now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _h(s: str) -> str:
    return hashlib.sha256(s.encode("utf-8", "surrogatepass")).hexdigest()


# ---------------------------------------------------------------- the stored keys
def _is_key(d) -> bool:
    return (isinstance(d, dict) and d.get("kind") == KIND and isinstance(d.get("hash"), str)
            and isinstance(d.get("id"), str))


def _stored() -> list:
    d = paths.load_settings().get(SETTINGS_KEY)
    return d if isinstance(d, list) else []


def _keys() -> list[dict]:
    return [d for d in _stored() if _is_key(d)]


def _save(keys: list[dict]) -> None:
    paths.save_settings({SETTINGS_KEY: [d for d in _stored() if not _is_key(d)] + keys})


def key_for(headers: dict) -> dict | None:
    """The stored key this request carries ("Authorization: Bearer <key>"), or None."""
    auth = headers.get("authorization", "")
    tok = auth[7:].strip() if auth[:7].lower() == "bearer " else ""
    if not tok or len(tok) > 200:
        return None
    th = _h(tok).encode()
    for d in _keys():
        if hmac.compare_digest(d["hash"].encode("utf-8", "surrogatepass"), th):
            _touch(d["id"])
            return d
    return None


def _touch(kid: str) -> None:
    now = time.monotonic()
    with _lock:
        if now - _seen.get(kid, -1e9) < SEEN_EVERY:
            return
        _seen[kid] = now
        keys = _keys()
        for d in keys:
            if d["id"] == kid:
                d["last_seen"] = _now_iso()
        try:
            _save(keys)
        except OSError:
            pass


def allowed(path: str, method: str, kind: str = "http") -> bool:
    """May the extension's key do this? A HEAD goes with its GET; a WebSocket never."""
    rx = _OK.get("GET" if method == "HEAD" else method)
    return kind == "http" and rx is not None and rx.fullmatch(path) is not None


# ---------------------------------------------------------------- codes
def new_code() -> tuple[str, int]:
    code = secrets.token_urlsafe(16)
    with _lock:
        now = time.monotonic()
        for k in [k for k, exp in _codes.items() if exp < now]:
            del _codes[k]
        _codes[_h(code)] = now + CODE_TTL
    return code, CODE_TTL


class CodeError(Exception):
    def __init__(self, status: int, msg: str):
        super().__init__(msg)
        self.status = status


def _rate_limited(client: str) -> bool:
    now = time.monotonic()
    global _fails
    _fails = [(t, c) for t, c in _fails if now - t < FAIL_WINDOW]
    return len(_fails) >= FAIL_TOTAL or sum(1 for _, c in _fails if c == client) >= FAIL_PER_CLIENT


def claim(code: str, client: str) -> tuple[dict, str]:
    """Burn a connect code and store a new key. -> (the key without its hash, the key itself)."""
    with _lock:
        if _rate_limited(client):
            raise CodeError(429, "Too many tries. Wait 10 minutes, then get a new code in research brain.")
        exp = _codes.pop(_h(code or ""), None)
        if exp is None or exp < time.monotonic():
            _fails.append((time.monotonic(), client))
            raise CodeError(400 if exp is None else 410,
                            "This code has expired or was already used. In research brain, open Library settings, "
                            "Adding papers, Get connect code for a new one.")
        key = secrets.token_urlsafe(32)
        d = {"id": secrets.token_hex(6), "name": "Browser extension", "hash": _h(key), "created": _now_iso(),
             "last_seen": _now_iso(), "kind": KIND}
        _save((_keys() + [d])[-MAX_KEYS:])
        _seen[d["id"]] = time.monotonic()
    return public(d), key


def public(d: dict) -> dict:
    return {k: d.get(k) for k in ("id", "name", "created", "last_seen")}


def list_keys() -> list[dict]:
    return [public(d) for d in _keys()]


def revoke(kid: str) -> bool:
    with _lock:
        keys = _keys()
        keep = [d for d in keys if d["id"] != kid]
        if len(keep) == len(keys):
            return False
        _save(keep)
        _seen.pop(kid, None)
    return True
