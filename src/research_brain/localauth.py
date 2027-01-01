"""The local access token: who on this computer may use research brain.

The server listens on 127.0.0.1, where every program and every account on the computer can reach it. The checks
in app/security.py keep other websites out; this adds a secret that only your own account holds, so that another
account on the computer, or a program that merely knows the port, is refused too.

- The token is 256 random bits, made the first time research brain runs, kept in the file `local-token` in the
  per-user data folder (beside settings.json, never inside a library, so no export or backup carries it). The file
  is created readable by you alone (0600 inside a 0700 folder; on Windows the folder is in your user profile).
- Every request from this computer must carry it, in one of three forms, each compared in constant time:
    X-RB-Token: <token>            programs you run: the launcher, the command line, scripts (they read the file)
    Cookie: rb_local_<port>=<v>    browsers: v is HMAC-SHA256(token, "rb-local-cookie-v1"), HttpOnly, SameSite=Strict,
                                   30 days, renewed while in use. Given only by /enter (below).
    Authorization: Bearer <key>    the browser extension: its own key (app/extkeys.py), which you can revoke in
                                   Library settings; it may save and look up what the extension does, and
                                   ask for a one-time address that opens a research brain page in a tab
                                   (POST /api/extension/open). It gets the key by trading a one-time code you
                                   copy from Library settings, Adding papers (POST /api/extension/connect).
                                   In a browser that holds the cookie the extension works without the key, and
                                   may do no more than with it (_from_extension).
  Requests from other devices are refused before any of this is looked at (app/security.py).
- How a browser gets the cookie. The launcher, which can read the file, opens
  /enter?t=<ticket>&next=<path>: the ticket is "<expiry>.<port>:<nonce>.<HMAC-SHA256(token, ...)>", good for 90 seconds,
  on that port alone (what is listening on another port can't use it on your research brain)
  and once (also across a restart: used tickets are noted in `used-tickets` until they expire). Linux shows every account the address a
  browser was started with, so there a ticket made for a browser that research brain starts works for your account alone (other_account);
  one that is printed works for any. /enter checks it, sets the cookie and redirects to the path. research brain's own window, the browser
  window it opens, the PDF viewer it opens in your browser and `research-brain link` all go this way.
- Typing the address by hand, with no cookie, shows a short page (401). Its button asks the server to open
  research brain in your default browser itself (POST /api/local/unlock): the server runs as you, so the window
  opens in your session, and whoever pressed the button learns nothing. `research-brain link` prints a one-time
  address for any other browser.
- PUBLIC lists the few paths that answer without the token, each with its reason. tests/test_localauth.py walks
  every route of the app and fails if one outside this list answers without the token.

What this protects against: other accounts and their programs on this computer, pages on other websites (on top of
the Host, Origin and fetch-metadata checks), and DNS rebinding (a rebound page has neither the cookie, which is
tied to the 127.0.0.1 host name, nor the token). What it does not: a program running as you, which can read the
file (and your library) directly. One limit of cookies: a browser sends them to every port of 127.0.0.1, so
another program on this computer that you open at 127.0.0.1 in the same browser sees the cookie value (not the
token). Deleting `local-token` and starting research brain again makes a new token, which signs every browser out.
"""
from __future__ import annotations

import hashlib
import hmac
import os
import re
import secrets
import socket
import sys
import threading
import time
import urllib.parse
from pathlib import Path

from . import paths

TOKEN_FILE = "local-token"
USED_FILE = "used-tickets"          # tickets used in the last 90 seconds, so a restart doesn't make one work twice
HEADER = "X-RB-Token"
COOKIE = "rb_local"                 # the cookie is named rb_local_<port>: two research brains on two ports keep their own
COOKIE_AGE = 30 * 86400
TICKET_TTL = 90
OWN = "~"                           # before the nonce of a ticket for this account's browsers only
UNLOCK_EVERY = 5.0                  # the locked page's button opens a browser window at most this often (seconds),
UNLOCK_MAX = 6                      # and at most this many times in ten minutes
_TOKEN_RE = re.compile(r"^[A-Za-z0-9_-]{40,128}$")
_GET = ("GET", "HEAD")

# What answers without the token, to a request from this computer: (path, methods, why).
PUBLIC = (
    (re.compile(r"^/static/.*$"), _GET,
     "the app's own code and artwork, the same in every install; the page that says how to open the app needs it, "
     "and so do the sealed frames (Python, AI-written pages), which carry no cookies by design"),
    (re.compile(r"^/enter$"), _GET, "trades a one-time ticket made with the token for this browser's cookie"),
    (re.compile(r"^/api/local/unlock$"), ("POST",),
     "the locked page's button: the server opens research brain in the owner's own browser; the caller gets nothing"),
    (re.compile(r"^/api/extension/connect$"), ("POST",),
     "the browser extension trades a one-time code shown in the app for its own key (rate limited, app/extkeys.py)"),
    (re.compile(r"^/api/status$"), _GET,
     "is it running: the launcher, the installer and the Dock app ask this before any window exists; without the "
     "token it says only that, and answers the launcher's question whether it is of the same account (proof)"),
    (re.compile(r"^/api/heartbeat$"), _GET,
     "is it answering: the update script of the version being replaced asks this of the new one, and puts the old "
     "version back when there is no answer"),
    (re.compile(r"^/api/agent/tools/[^/]+$"), ("POST",),
     "the AI agent's tool bridge (app/agent_mcp.py), which carries the run's own one-time token instead"),
    (re.compile(r"^/manifest\.webmanifest$"), _GET,
     "the app's name and icons for the browser, the same in every install; browsers fetch a page's manifest "
     "without cookies"),
    (re.compile(r"^/pageframe$"), _GET,
     "the empty sealed frame AI-written pages run in: it holds nothing until the app posts a page into it, and a "
     "sealed frame carries no cookies"),
)

_lock = threading.Lock()
_cache: dict[str, str] = {}            # token file path -> token
_used: dict[str, float] = {}           # ticket nonce -> its expiry (a ticket works once)
_loaded: list[bool] = []               # the used tickets of an earlier run were read from USED_FILE
_unlocks: list[float] = []


# ---------------------------------------------------------------- the token
def token_path() -> Path:
    return paths.user_data_dir() / TOKEN_FILE


def _read(p: Path) -> str:
    try:
        v = p.read_text(encoding="ascii").strip()
    except (OSError, ValueError):
        return ""
    return v if _TOKEN_RE.match(v) else ""


def _private(p: Path) -> None:
    """Readable by the owner alone (a file left open by an older umask, or copied here)."""
    if os.name != "posix":
        return
    try:
        st = p.stat()
        if st.st_uid == os.getuid() and st.st_mode & 0o077:
            p.chmod(0o600)
    except OSError:
        pass


def token() -> str:
    """This computer's token: read from the data folder, made on first use. Whoever asks first (the launcher or
    the server) makes it; the file appears whole or not at all, so the other one reads the same value."""
    p = token_path()
    key = str(p)
    got = _cache.get(key)
    if got:
        return got
    with _lock:
        tok = _read(p)
        if not tok:
            p.parent.mkdir(parents=True, exist_ok=True)
            new = secrets.token_urlsafe(32)
            tmp = p.with_name(f".{TOKEN_FILE}.{os.getpid()}.{secrets.token_hex(4)}")
            fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            try:
                with os.fdopen(fd, "w", encoding="ascii") as f:
                    f.write(new + "\n")
                if p.exists() and not _read(p):  # an empty or damaged file: replace it
                    from . import fsio
                    fsio.replace(tmp, p)
                else:
                    try:
                        os.link(tmp, p)          # fails if another process made it meanwhile: then theirs is the token
                    except FileExistsError:
                        raise
                    except (AttributeError, NotImplementedError, OSError):  # a drive without links (Windows says EINVAL on exFAT)
                        os.rename(tmp, p)        # on Windows rename also fails when the file exists
            except FileExistsError:
                pass
            finally:
                try:
                    os.unlink(tmp)
                except OSError:
                    pass
            tok = _read(p)
            if not tok:
                raise OSError(f"couldn't make research brain's access token at {p}")
        _private(p)
        _cache[key] = tok
        return tok


def headers(extra: dict | None = None) -> dict:
    """The header a program on this computer sends with every request to the server."""
    return {HEADER: token(), **(extra or {})}


def proof(asked: str, port) -> str:
    """What a research brain of this account answers on `port` to a question made up for the purpose (GET /api/status?asked=):
    the launcher sees whether the one that runs there is its own. The question lets nobody in. The address the launcher opens
    or prints after it does (make_ticket), so it makes one only for a research brain that is its own (launcher.not_ours)."""
    return hmac.new(token().encode(), f"rb-status|{port}|{asked[:100]}".encode("utf-8", "replace"), hashlib.sha256).hexdigest()


def same(a: str, b: str) -> bool:
    """Constant-time comparison of two secrets (bytes, so any header value can be compared)."""
    return hmac.compare_digest((a or "").encode("utf-8", "surrogatepass"), (b or "").encode("utf-8", "surrogatepass"))


def cookie_value(tok: str | None = None) -> str:
    return hmac.new((tok or token()).encode(), b"rb-local-cookie-v1", hashlib.sha256).hexdigest()


def cookie_name(port) -> str:
    return f"{COOKIE}_{int(port)}" if str(port or "").isdigit() else COOKIE


def set_cookie_header(port) -> str:
    return (f"{cookie_name(port)}={cookie_value()}; Max-Age={COOKIE_AGE}; Path=/; HttpOnly; SameSite=Strict")


# ---------------------------------------------------------------- tickets (a browser's way in)
def _sign(tok: str, exp: int, nonce: str) -> str:
    return hmac.new(tok.encode(), f"rb-enter|{exp}|{nonce}".encode(), hashlib.sha256).hexdigest()


def make_ticket(port, anyone: bool = False) -> str:
    """For the research brain on this port alone. The port is in the nonce, which versions up to 3.1.0 take as it is, so a
    command of this version also opens one of those that is still running.
    anyone: also for another account's browser (an address that is printed), else only for this account's."""
    exp = int(time.time()) + TICKET_TTL
    nonce = f"{'' if anyone else OWN}{int(port)}:{secrets.token_urlsafe(12)}"
    return f"{exp}.{nonce}.{_sign(token(), exp, nonce)}"


def other_account(scope) -> bool:
    """Linux: whether the browser at the other end of this connection is known to run as another account (not the
    administrator's: on WSL the system hands the connection on as that one). False when that can't be told."""
    client, server = scope.get("client") or ("", 0), scope.get("server") or ("", 0)
    try:
        if Path("/proc/self/uid_map").read_text().split() != ["0", "0", "4294967295"]:
            return False  # in a container that numbers the accounts in its own way
        ends = [f"{int.from_bytes(socket.inet_aton(ip), sys.byteorder):08X}:{port:04X}" for ip, port in (client, server)]
    except (OSError, TypeError, ValueError):
        return False
    for table in ("tcp", "tcp6"):
        try:
            rows = Path("/proc/net", table).read_text().splitlines()[1:]
        except OSError:
            continue
        for row in map(str.split, rows):
            if row[1].endswith(ends[0]) and row[2].endswith(ends[1]):
                return int(row[7]) not in (0, os.getuid())
    return False


def redeem(ticket: str, scope) -> bool:
    """True once for a ticket made with this computer's token, for the port this request (scope) came in on, that hasn't
    expired. One that another account shows, though it was made for this account's browser, is refused and still works
    for that browser."""
    parts = (ticket or "").split(".")
    if len(parts) != 3 or len(ticket) > 200 or not re.fullmatch(r"[0-9]+", parts[0]):
        return False
    exp, nonce, sig = int(parts[0]), parts[1], parts[2]
    if not same(sig, _sign(token(), exp, nonce)):
        return False
    port = (scope.get("server") or (None, None))[1]
    if nonce.removeprefix(OWN).partition(":")[:2] != (str(port), ":"):
        return False
    now = time.time()
    if exp < now or exp > now + TICKET_TTL + 5 or (nonce.startswith(OWN) and other_account(scope)):
        return False
    with _lock:
        _load_used(now)
        for k in [k for k, e in _used.items() if e < now]:
            del _used[k]
        if nonce in _used:
            return False
        _used[nonce] = exp
        _save_used()
    return True


def used_path() -> Path:
    return paths.user_data_dir() / USED_FILE


def _load_used(now: float) -> None:
    """Once per process: the tickets used before a restart that haven't expired yet. A ticket sits in the address a
    browser was opened with (the process list and the log show it), so "once" has to outlive the process."""
    if _loaded:
        return
    _loaded.append(True)
    try:
        for line in used_path().read_text(encoding="ascii").splitlines()[-2000:]:
            exp, _, nonce = line.partition(" ")
            if exp.isdigit() and nonce and now <= int(exp) <= now + TICKET_TTL + 5:
                _used.setdefault(nonce, int(exp))
    except (OSError, ValueError):
        pass


def _save_used() -> None:
    """The unexpired used tickets, written whole (a few lines; they are spent, so they are no secret)."""
    p = used_path()
    tmp = p.with_name(f".{USED_FILE}.{os.getpid()}.{secrets.token_hex(4)}")
    try:
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w", encoding="ascii") as f:
            f.write("".join(f"{int(e)} {n}\n" for n, e in _used.items()))
        from . import fsio
        fsio.replace(tmp, p)  # retried on Windows, where a scanner can hold the file for a moment
    except OSError:  # a ticket still works once in this process; never fail a sign-in over the record
        try:
            os.unlink(tmp)
        except OSError:
            pass


def safe_next(path: str) -> str:
    """Where /enter sends the browser: a path of this app, never another site."""
    p = path or "/"
    if not p.startswith("/") or p.startswith(("//", "/\\")) or any(ord(c) < 32 or c == "\\" for c in p) or len(p) > 2000:
        return "/"
    return p


def entry_url(base: str, path: str = "/", anyone: bool = False) -> str:
    """The address the launcher opens: one use, it leaves the browser signed in at `path`. anyone: see make_ticket."""
    q = urllib.parse.urlencode({"t": make_ticket(urllib.parse.urlsplit(base).port or 80, anyone), "next": safe_next(path)})
    return f"{base.rstrip('/')}/enter?{q}"


def browser_url(url: str, base: str) -> str:
    """`url` as research brain's window hands it to your browser: a page of this app (the PDF viewer) goes through
    /enter, since that browser may never have opened research brain; any other address is left alone."""
    base = base.rstrip("/")
    for b in {base, base.replace("//127.0.0.1", "//localhost"), base.replace("//localhost", "//127.0.0.1")}:
        if url == b or url.startswith((b + "/", b + "?", b + "#")):
            return entry_url(b, url[len(b):] or "/")
    return url


# ---------------------------------------------------------------- the check (called by app/security.py)
def is_public(path: str, method: str) -> bool:
    return any(rx.fullmatch(path) and method in methods for rx, methods, _why in PUBLIC)


def _cookie(headers: dict, name: str) -> str:
    for part in headers.get("cookie", "").split(";"):
        k, _, v = part.strip().partition("=")
        if k == name:
            return v.strip()
    return ""


def _from_extension(headers: dict) -> bool:
    """A browser extension's own request. Chrome sends this browser's cookie with it, so in a browser that is signed
    in the extension works without its key, but it may still do only what the key may (app/extkeys.py). A write names
    the extension in Origin; a read says it came from no site and is not a page being opened, which no page of the
    app and no typed address says."""
    return (headers.get("origin", "").startswith("chrome-extension://")
            or (headers.get("sec-fetch-site") == "none" and headers.get("sec-fetch-mode") == "cors"))


def how(scope, headers: dict) -> str | None:
    """How this request from this computer proves itself: "token", "cookie", "extension" (its key, or
    the cookie of the browser it runs in), or None."""
    sent = headers.get(HEADER.lower(), "")
    if sent and same(sent, token()):
        return "token"
    port = (scope.get("server") or (None, None))[1]
    c = _cookie(headers, cookie_name(port))
    if c and same(c, cookie_value()):
        return "extension" if _from_extension(headers) else "cookie"
    from . import extkeys
    if extkeys.key_for(headers) is not None:
        return "extension"
    return None


MESSAGE = ("Open research brain from its own window (its icon in the Dock, Launchpad or Start menu), or run "
           "`research-brain link` for an address that works in any browser.")


def check(scope, headers: dict, method: str, path: str) -> tuple | None:
    """A request from this computer: None to let it pass, else (status, reason, "locked" | "json")."""
    if is_public(path, method):
        scope["rb_auth"] = how(scope, headers) or "none"  # some say or do more for a request that proves itself
        return None
    got = how(scope, headers)
    scope["rb_auth"] = got
    if got in ("token", "cookie"):
        return None
    if got == "extension":
        from . import extkeys
        if not extkeys.allowed(path, method, scope.get("type", "http")):
            return 403, "Available in research brain itself, not to its browser extension.", "json"
        return None
    page = (method in _GET and not path.startswith(("/api/", "/pdf/", "/attachments/"))
            and headers.get("sec-fetch-dest", "document") in ("document", ""))
    return 401, MESSAGE, "locked" if page else "json"


def signed_in(scope) -> bool:
    """False for a request from this computer that reached a public path without the token
    (anything that passed the check is signed in): such a route says less to it."""
    return scope.get("rb_auth") != "none"


# ---------------------------------------------------------------- the page a browser without the cookie sees
_PAGE = """<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<meta name="theme-color" content="#EEEFEB"><title>{title}</title>
<link rel="icon" type="image/png" sizes="32x32" href="/static/icons/favicon-32.png">
<link rel="icon" type="image/svg+xml" href="/static/favicon.svg">
<link rel="stylesheet" href="/static/vendor/fonts/fonts.css">
<style>
:root {{ --ground:#EEEFEB; --sheet:#F7F7F4; --ink:#15181B; --ink-2:#61676C; --rule:#D5D7D1; --red:#BD3A2C; color-scheme: light; }}
@media (prefers-color-scheme: dark) {{ :root {{ --ground:#121518; --sheet:#171B1F; --ink:#E5E6E1; --ink-2:#969CA0;
  --rule:#2A2F34; --red:#EC6A58; color-scheme: dark; }} }}
* {{ box-sizing: border-box; }}
body {{ margin:0; min-height:100vh; background:var(--ground); color:var(--ink); font:16px/1.55 "Archivo",-apple-system,sans-serif;
  display:flex; align-items:center; justify-content:center;
  padding: max(24px, env(safe-area-inset-top)) max(20px, env(safe-area-inset-right)) max(24px, env(safe-area-inset-bottom)) max(20px, env(safe-area-inset-left)); }}
main {{ width:min(440px,100%); }}
img {{ width:44px; height:38px; display:block; margin-bottom:28px; }}
h1 {{ font:italic 500 34px/1.1 "Newsreader",Georgia,serif; margin:0 0 14px; letter-spacing:-.01em; }}
p {{ color:var(--ink-2); margin:0 0 14px; }}
.mark {{ border-left:2px solid var(--red); padding-left:14px; }}
code {{ font:14px ui-monospace,"SF Mono",Menlo,Consolas,monospace; color:var(--ink); }}
[hidden] {{ display:none !important; }}
button {{ margin-top:16px; width:100%; height:50px; font:500 17px "Archivo",sans-serif; color:var(--ground); background:var(--ink);
  border:0; border-radius:2px; cursor:pointer; }}
button:disabled {{ opacity:.5; }}
#msg {{ min-height:24px; margin-top:14px; font-size:15px; }}
#msg.err {{ color:var(--red); }}
</style></head><body><main>
<img src="/static/brain.svg" alt="">
{body}
</main>{script}</body></html>"""

LOCKED_BODY = """<h1>Open research brain from its own window</h1>
<p class="mark">research brain answers only its own window and the browsers it has opened itself, so no other program
or person on this computer can read your library.</p>
<p id="how">Open it from its icon (the Dock, Launchpad or the Start menu). To use it in a browser instead, press the
button: research brain opens itself in your default browser.</p>
<p id="win" hidden>research brain was updated while this window was open. Quit it and open it again to carry on.</p>
<button id="go" type="button">Open research brain in my browser</button>
<div id="msg" role="status"></div>
<p id="more">For another browser, run <code>research-brain link</code> in a terminal and paste the address it prints.</p>"""
LOCKED_SCRIPT = '<script src="/static/locked.js"></script>'


def locked_page() -> bytes:
    return _PAGE.format(title="research brain", body=LOCKED_BODY, script=LOCKED_SCRIPT).encode("utf-8")
