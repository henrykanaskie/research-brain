"""Request-level defences for the local server (an ASGI middleware), plus process hardening.

research_brain listens on 127.0.0.1:<port>, which every page in your browser and every program on the computer
can reach, so every request passes these checks before any endpoint runs:

1. Host allowlist (DNS rebinding). A page on evil.example can point its DNS name at 127.0.0.1; the
   browser then treats our server as evil.example (same origin, no CORS needed). The Host header still
   says evil.example, so we refuse any Host that isn't 127.0.0.1, localhost or [::1].
   Applies to every path, static files included.
2. Origin. A request that carries an Origin must come from this app's own origin (scheme://<allowed
   host>:<our port>) or from the research_brain Chrome extension (its pinned id; RB_EXTENSION_IDS adds
   more). Other localhost ports are other apps and are refused.
3. Fetch metadata. Without an Origin, a browser request whose Sec-Fetch-Site is cross-site or same-site
   is refused unless it is a top-level navigation (someone clicking a link to the app). That covers
   <img>/<script>/no-cors GETs from other sites and other localhost ports, which carry no Origin.
4. Body type. POST/PUT/PATCH/DELETE with a body must be application/json, or multipart/form-data on the
   upload endpoints in UPLOAD_PATHS; RAW_BODY_PATHS fixes the one type a raw-body endpoint takes (application/pdf,
   application/zip: neither can be sent cross-origin without a CORS preflight). text/plain and urlencoded bodies (what an HTML form or a "simple" no-cors
   fetch can send without a CORS preflight) are refused.
5. Body size. JSON bodies at most RB_MAX_JSON_MB (default 16), uploads at most RB_MAX_UPLOAD_MB
   (default 300). Content-Length is checked up front; chunked bodies are counted as they arrive.
6. Response headers. nosniff, no referrer, same-origin resource policy (other sites can't embed our
   PDFs or JSON), no framing by other sites, and a Content-Security-Policy on HTML pages: scripts only
   from this app (inline scripts by hash), no plugins, no connections or images from the internet.

7. The local access token (app/localauth.py). A request from this computer that passed 1 to 5 must also carry
   the token only the owner's account can read (a header for programs, an HttpOnly SameSite=Strict cookie for
   browsers the app opened, the extension's own key), or it gets 401; the few paths that answer without it are
   listed there with their reasons.
8. This computer only. The server binds to 127.0.0.1, and a request that still comes from elsewhere (a proxy or
   tunnel on this computer that passes other devices' requests on, a server started by hand on another address) is
   refused with 403 whatever it carries: no other device can sign in.

Clients without a browser (scripts, curl, the agent's MCP bridge) send no Origin and no
Sec-Fetch-* headers, so they pass 2 and 3; they still need a valid Host, a JSON body, and 7.

harden_process() sets a private umask (new files 0600, folders 0700) and makes the vault folder 0700.
"""
from __future__ import annotations

import base64
import hashlib
import ipaddress
import json
import os
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LOOPBACK = ("127.0.0.1", "localhost", "::1")
SAFE_METHODS = ("GET", "HEAD", "OPTIONS")
PYODIDE_FILES = re.compile(r"^/api/pyodide/files/[A-Za-z0-9._+-]+$")  # public Python runtime files (app/pyrun.py)
UPLOAD_PATHS = re.compile(r"^/api/(import/pdf|chat/file|notes/[^/]+/pdf|import/notes|import/handwritten|slides/templates|slides/style/logo)$")  # slides: a .pptx template, your logo (app/slides.py)
# Raw-body endpoints (app/storage_api.py): the body type is fixed per path, and neither type can be sent
# cross-origin without a CORS preflight. path -> (allowed content types, size limit env, default MB)
RAW_BODY_PATHS = {
    "/api/import/pdf-bytes": (("application/pdf",), "RB_MAX_UPLOAD_MB", 300),
    "/api/vault/import": (("application/zip", "application/x-zip-compressed"), "RB_MAX_IMPORT_MB", 50 * 1024),
    "/api/notes/image": (("image/jpeg", "image/png", "image/webp", "image/gif"), "RB_MAX_PHOTO_MB", 25),  # a figure in a note
    "/api/voice/stt": (("audio/wav", "audio/x-wav", "audio/wave"), "RB_MAX_VOICE_MB", 12),  # voice mode: what you said
}
MB = 1 << 20

# What a page loads just by showing something: a picture, a sound, a style. An answer or a note can hold a picture with
# any address, so such a request gets only what is there to be shown this way, and every other route refuses it
# (tests/test_security.py goes through the app's own list of routes). A browser without Sec-Fetch-Dest (Safari before
# 16.4) isn't held by this; there static/latex-editor.js leaves out pictures from other addresses of the app.
SHOWN = {"image", "audio", "video", "track", "object", "embed", "style", "font", "script", "xslt",
         "audioworklet", "paintworklet"}
SHOWABLE = (
    (re.compile(r"/static/.+"), SHOWN),
    (re.compile(r"/attachments/[^/]+"), {"image"}),                       # a picture in a note
    (re.compile(r"/api/notes/[^/]+/scan/[^/]+\.png"), {"image"}),        # a page of handwriting
    (re.compile(r"/api/pdfitems/[^/]+/image/[^/]+"), {"image"}),          # a figure or table kept from a PDF
    (re.compile(r"/api/slides/asset/[^/]+"), {"image", "font"}),          # a deck template's pictures and its fonts
    (re.compile(r"/api/slides/(?:style/logo|paperfig/[^/]+/image)"), {"image"}),
    (re.compile(r"/api/manim/video/[^/]+\.mp4"), {"video"}),
)

# The pinned id of the research_brain extension: derived from the public "key" in extension/manifest.json
# (Chrome computes the same id from it, wherever the unpacked folder lives). Fallback if the file is missing.
DEFAULT_EXTENSION_ID = "jjgkmeojpgkgonllpcgmoldlmbckaaia"


def _env_list(name: str) -> list[str]:
    return [x.strip().lower() for x in os.environ.get(name, "").split(",") if x.strip()]


# What a proxy or tunnel adds when it passes on a request that came from somewhere else
PROXY_HEADERS = ("x-forwarded-for", "forwarded", "x-real-ip", "x-forwarded-host", "tailscale-user-login",
                 "tailscale-user-name")


def on_this_computer(scope, headers: dict) -> bool:
    """True when the request comes from this computer itself, not through a proxy or tunnel."""
    client = (scope.get("client") or ("", 0))[0]
    if client == "testclient":  # Starlette's in-process TestClient (never a real socket)
        return True
    try:
        peer = ipaddress.ip_address((client or "").split("%")[0])
    except ValueError:
        return False
    return peer.is_loopback and not any(h in headers for h in PROXY_HEADERS)


def extension_id_from_key(key_b64: str) -> str:
    """Chrome's extension id for a manifest "key": sha256 of the DER public key, first 32 hex digits as a-p."""
    digest = hashlib.sha256(base64.b64decode(key_b64)).hexdigest()[:32]
    return "".join(chr(ord("a") + int(c, 16)) for c in digest)


def _manifest_extension_id() -> str:
    for p in (ROOT / "extension" / "manifest.json", Path(__file__).resolve().parent / "extension" / "manifest.json"):
        try:
            key = json.loads(p.read_text(encoding="utf-8")).get("key")
            if key:
                return extension_id_from_key(key)
        except (OSError, ValueError):
            continue
    return DEFAULT_EXTENSION_ID


def _norm_host(h: str) -> str:
    h = (h or "").strip().lower().rstrip(".")
    if h.startswith("[") and h.endswith("]"):
        h = h[1:-1]
    return h


def split_authority(value: str) -> tuple[str, int | None] | None:
    """'127.0.0.1:8765' -> ('127.0.0.1', 8765); '[::1]:80' -> ('::1', 80); 'localhost' -> ('localhost', None).
    None when malformed (userinfo, junk ports, spaces)."""
    v = (value or "").strip()
    if not v or any(c in v for c in " /\\@?#") or len(v) > 300:
        return None
    if v.startswith("["):
        end = v.find("]")
        if end == -1:
            return None
        host, rest = v[1:end], v[end + 1:]
        if rest and not rest.startswith(":"):
            return None
        port_s = rest[1:] if rest else ""
    elif v.count(":") == 1:
        host, port_s = v.split(":")
    elif ":" in v:  # a bare IPv6 address isn't a valid Host header
        return None
    else:
        host, port_s = v, ""
    port = None
    if port_s:
        if not re.fullmatch(r"[0-9]{1,5}", port_s):
            return None
        port = int(port_s)
    return _norm_host(host), port


class Policy:
    """Which ports and extension ids are this app. Read from the environment once."""

    def __init__(self):
        self.extension_ids = frozenset({_manifest_extension_id(), *_env_list("RB_EXTENSION_IDS")})
        try:
            self.port = int(os.environ.get("RB_PORT", "8765"))
        except ValueError:
            self.port = 8765
        self.max_json = int(float(os.environ.get("RB_MAX_JSON_MB", "16")) * MB)
        self.max_upload = int(float(os.environ.get("RB_MAX_UPLOAD_MB", "300")) * MB)

    def limit_for(self, path: str) -> int:
        raw = RAW_BODY_PATHS.get(path)
        if raw:
            return int(float(os.environ.get(raw[1], str(raw[2]))) * MB)
        return self.max_upload if UPLOAD_PATHS.fullmatch(path) else self.max_json

    def host_ok(self, host: str, testclient: bool = False) -> bool:
        return host in LOOPBACK or (testclient and host == "testserver")

    def origin_ok(self, origin: str, server_port: int | None, testclient: bool = False) -> bool:
        m = re.fullmatch(r"chrome-extension://([a-p]{32})", origin or "")
        if m:
            return m.group(1) in self.extension_ids
        m = re.fullmatch(r"(https?)://([^/]+)", origin or "")
        if not m:
            return False  # includes "null" (sandboxed frames, file:// pages, data: URLs)
        auth = split_authority(m.group(2))
        if not auth or not self.host_ok(auth[0], testclient):
            return False
        port = auth[1] if auth[1] is not None else (443 if m.group(1) == "https" else 80)
        if testclient:
            return True
        return port in {p for p in (server_port, self.port) if p}


def _json(status: int, detail: str, extra: list | None = None):
    body = json.dumps({"detail": detail}).encode()
    headers = [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode()),
               *(extra or [])]
    return status, headers, body


# ---------------------------------------------------------------- CSP for the app's HTML pages
_INLINE_SCRIPT_RE = re.compile(r"<script(?![^>]*\bsrc=)[^>]*>([\s\S]*?)</script>", re.I)
_csp_cache: dict = {}


def _static_dir() -> Path:
    try:
        from .paths import static_dir
        return static_dir()
    except Exception:
        return ROOT / "static"


def inline_script_hashes(static: Path | None = None) -> list[str]:
    """sha256 sources for every inline <script> in the app's HTML pages (recomputed when a page changes)."""
    static = static or _static_dir()
    files = sorted(p for p in static.glob("*.html") if not p.name.startswith("."))
    key = tuple((str(p), p.stat().st_mtime_ns) for p in files if p.exists())
    if _csp_cache.get("key") == key:
        return _csp_cache["hashes"]
    hashes = []
    for p in files:
        try:
            src = p.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        for m in _INLINE_SCRIPT_RE.finditer(src):
            if m.group(0).lower().startswith('<script type="application/json"'):
                continue
            h = base64.b64encode(hashlib.sha256(m.group(1).encode("utf-8")).digest()).decode()
            hashes.append(f"'sha256-{h}'")
    _csp_cache.update(key=key, hashes=sorted(set(hashes)))
    return _csp_cache["hashes"]


def csp() -> str:
    scripts = " ".join(["'self'", "'wasm-unsafe-eval'", *inline_script_hashes()])
    return ("default-src 'self'; "
            f"script-src {scripts}; "
            "style-src 'self' 'unsafe-inline'; "
            "img-src 'self' data: blob:; "
            "media-src 'self' blob:; "  # spoken answers play from blob: URLs (static/voice.js)
            "font-src 'self' data:; "
            "connect-src 'self'; "
            "worker-src 'self' blob:; "
            "frame-src 'self'; "  # (no blob: a sealed page could move itself to one, a new page without its LOCK)
            "object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'self'")


COMMON_HEADERS = [
    (b"x-content-type-options", b"nosniff"),
    (b"referrer-policy", b"no-referrer"),
    (b"cross-origin-resource-policy", b"same-origin"),
    (b"x-frame-options", b"SAMEORIGIN"),
    # no DNS look-ups for the hosts of links on a page (a link an AI answer wrote could carry data in its host name
    # to the attacker's DNS server without being clicked)
    (b"x-dns-prefetch-control", b"off"),
]
DOCUMENT_TYPES = (b"text/html", b"image/svg+xml", b"application/xhtml+xml", b"text/xml", b"application/xml")


class _TooLarge(Exception):
    pass


class SecurityMiddleware:
    """Pure ASGI, so it also covers streaming responses and the static mount."""

    def __init__(self, app, policy: Policy | None = None):
        self.app = app
        self.policy = policy or Policy()

    async def __call__(self, scope, receive, send):
        if scope["type"] not in ("http", "websocket"):
            return await self.app(scope, receive, send)
        refusal = self.check(scope)
        if refusal:
            if scope["type"] == "websocket":
                return await send({"type": "websocket.close", "code": 1008})
            if len(refusal) == 3 and refusal[2] == "locked":
                from . import localauth
                body = localauth.locked_page()  # a browser that research brain didn't open (app/localauth.py)
                headers = [(b"content-type", b"text/html; charset=utf-8"), (b"content-length", str(len(body)).encode()),
                           (b"cache-control", b"no-store"), (b"content-security-policy", csp().encode())]
                await send({"type": "http.response.start", "status": refusal[0], "headers": headers + COMMON_HEADERS})
                await send({"type": "http.response.body", "body": body})
                return
            status, headers, body = _json(*refusal[:2])
            await send({"type": "http.response.start", "status": status, "headers": headers + COMMON_HEADERS})
            await send({"type": "http.response.body", "body": body})
            return
        if scope["type"] == "websocket":
            return await self.app(scope, receive, send)

        limit = self.policy.limit_for(scope.get("path", ""))
        seen = 0
        started = False
        renew = self.renewals(scope)  # a cookie that lasts 30 days from its last use (app/localauth.py)

        async def counted_receive():
            nonlocal seen
            msg = await receive()
            if msg.get("type") == "http.request":
                seen += len(msg.get("body") or b"")
                if seen > limit:
                    raise _TooLarge()
            return msg

        async def secured_send(msg):
            nonlocal started
            if msg["type"] == "http.response.start":
                started = True
                headers = list(msg.get("headers") or [])
                names = {k.lower() for k, _ in headers}
                headers += [h for h in COMMON_HEADERS if h[0] not in names]
                ctype = next((v for k, v in headers if k.lower() == b"content-type"), b"")
                # an SVG or XML document opened on its own runs its scripts like a page does: same policy
                if ctype.startswith(DOCUMENT_TYPES) and b"content-security-policy" not in names:
                    headers.append((b"content-security-policy", csp().encode()))
                if renew and b"set-cookie" not in names:
                    headers += [(b"set-cookie", c.encode("latin-1")) for c in renew]
                msg = {**msg, "headers": headers}
            await send(msg)

        try:
            await self.app(scope, counted_receive, secured_send)
        except _TooLarge:
            if not started:
                status, headers, body = _json(413, f"Request body is larger than {limit // MB} MB")
                await send({"type": "http.response.start", "status": status, "headers": headers + COMMON_HEADERS})
                await send({"type": "http.response.body", "body": body})

    def renewals(self, scope) -> list[str]:
        """Set-Cookie values that push the browser cookie's 30 days on from this use: when it loads the app's page."""
        try:
            if scope.get("rb_auth") == "cookie" and scope.get("path") == "/" and scope.get("method") == "GET":
                from . import localauth
                return [localauth.set_cookie_header((scope.get("server") or (None, None))[1])]
        except Exception:  # never fail a request over a renewal
            pass
        return []

    def check(self, scope) -> tuple | None:
        """(status, reason[, "locked"|"json"]) to refuse the request, or None."""
        headers = {}
        for k, v in scope.get("headers") or []:
            headers.setdefault(k.decode("latin-1").lower(), v.decode("latin-1"))
        client = scope.get("client") or ("", 0)
        testclient = client[0] == "testclient"  # Starlette's in-process TestClient, never a real socket
        server = scope.get("server") or (None, None)
        auth = split_authority(headers.get("host", ""))
        if not auth or not self.policy.host_ok(auth[0], testclient):
            return 421, "This server only answers to 127.0.0.1 or localhost (wrong Host header)"
        origin = headers.get("origin")
        method = scope.get("method", "GET").upper()
        path = scope.get("path", "")
        if not on_this_computer(scope, headers):
            return 403, "research brain answers only the computer it runs on."
        # The Python sandbox (app/pyrun.py, static/runcode/) has an opaque origin ("null") on purpose, so it can't
        # reach the app's API; it may only read Pyodide's public files, with GET or HEAD, from this one path.
        if PYODIDE_FILES.fullmatch(path) and method in ("GET", "HEAD") and origin in (None, "null"):
            return None
        if origin is not None:
            if not self.policy.origin_ok(origin, server[1], testclient):
                return 403, f"Origin {origin[:100]} not allowed"
        else:
            site = headers.get("sec-fetch-site", "")
            if site in ("cross-site", "same-site"):
                navigation = (method in ("GET", "HEAD") and headers.get("sec-fetch-mode") == "navigate"
                              and headers.get("sec-fetch-dest", "document") in ("document", ""))
                if not navigation:
                    return 403, "Cross-site requests are not allowed"
        dest = headers.get("sec-fetch-dest", "").lower()
        if dest in SHOWN and not any(rx.fullmatch(path) and dest in kinds for rx, kinds in SHOWABLE):
            return 403, f"This address can't be used as {'an' if dest[0] in 'aeiou' else 'a'} {dest}"
        if method not in SAFE_METHODS:
            clen = headers.get("content-length", "")
            has_body = (clen.strip() not in ("", "0")) or "chunked" in headers.get("transfer-encoding", "").lower()
            if has_body:
                ctype = headers.get("content-type", "").split(";")[0].strip().lower()
                upload = UPLOAD_PATHS.fullmatch(path)
                raw = RAW_BODY_PATHS.get(path)
                if raw:
                    if ctype not in raw[0]:
                        return 415, f"Send the body as {raw[0][0]}"
                elif not (ctype == "application/json" or ctype.endswith("+json")
                          or (upload and ctype == "multipart/form-data")):
                    return 415, ("Send JSON (Content-Type: application/json)" if not upload
                                 else "Upload the PDF as multipart/form-data")
                limit = self.policy.limit_for(path)
                if clen.strip().isdigit() and int(clen) > limit:
                    return 413, f"Request body is larger than {limit // MB} MB"
        # The local access token (app/localauth.py): a request from this computer that passed everything above must
        # also prove it comes from the owner's own programs or browser.
        from . import localauth
        return localauth.check(scope, headers, method, path)


def install(app) -> None:
    """Add the middleware as the outermost layer (call after every other add_middleware)."""
    app.add_middleware(SecurityMiddleware)


def harden_process(vault: Path | None = None) -> None:
    """Private by default: files this process creates are 0600, folders 0700; the vault folder and the per-user data
    folder are 0700 and settings.json 0600."""
    if os.name != "posix" or os.environ.get("RB_KEEP_UMASK") == "1":
        return
    os.umask(0o077)
    # The per-user data folder holds settings.json (paper-database keys, the extension's key hash), app.log,
    # update.log and the default library. An older version, the installer or the launcher (which writes app.log
    # before this process starts) may have made it with the usual 0755/0644, readable by other accounts on Linux.
    try:
        from .paths import settings_path, user_data_dir
        folders, files = [user_data_dir()], [settings_path()]
    except Exception:
        folders, files = [], []
    if vault is not None:
        folders.append(Path(vault))
    for p, mode in [*((f, 0o700) for f in folders), *((f, 0o600) for f in files)]:
        try:
            if p.exists() and p.stat().st_uid == os.getuid() and p.stat().st_mode & 0o077:
                p.chmod(mode)
        except OSError:
            pass
