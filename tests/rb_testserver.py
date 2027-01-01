"""One way for tests to run a real research_brain server: a truly free port, a readiness check that it is
*our* server, and guaranteed teardown.

    with run_server(vault, env={...}) as srv:      # srv.base, srv.port, srv.proc, srv.log_path
        ...

- The port: the test binds 127.0.0.1:0 itself and hands the listening socket to uvicorn (`--fd`), so no
  other process can take the port between "found a free one" and "the server bound it".
- Ready: /api/status answers *and* reports this vault (a stray server on a reused port can't pass).
- The access token (app/localauth.py): the test process reads the server's token from its data folder, as the
  launcher does. urllib requests to a server started here carry it (srv.headers() for other clients), and
  srv.sign_in(context) signs a Playwright context in through the launcher's one-time address.
- Teardown: SIGTERM, then SIGKILL after a few seconds; on Linux the server also gets SIGKILL if the test
  process dies (PR_SET_PDEATHSIG), so a killed or timed-out run leaves no orphan servers behind.
"""
from __future__ import annotations

import contextlib
import json
import os
import re
import signal
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

# Requests the server makes to the internet go to a dead proxy, so they fail fast instead of hanging.
OFFLINE_ENV = {
    "HTTP_PROXY": "http://127.0.0.1:9", "HTTPS_PROXY": "http://127.0.0.1:9",
    "http_proxy": "http://127.0.0.1:9", "https_proxy": "http://127.0.0.1:9",
    "NO_PROXY": "127.0.0.1,localhost", "no_proxy": "127.0.0.1,localhost",
}


def free_socket() -> socket.socket:
    """A listening socket on a free 127.0.0.1 port (kept open, so the port stays ours)."""
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    if os.name == "posix":  # Linux: without it, the connections this socket served block the port for a minute
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)  # after the server stops (TIME_WAIT inherits it)
    s.bind(("127.0.0.1", 0))
    s.listen(128)
    return s


def _die_with_parent():  # runs in the child between fork and exec
    if sys.platform.startswith("linux"):
        try:
            import ctypes
            ctypes.CDLL("libc.so.6", use_errno=True).prctl(1, signal.SIGKILL)  # PR_SET_PDEATHSIG
        except Exception:
            pass


TOKEN_HEADER = "X-RB-Token"
LIVE: dict[int, "Server"] = {}  # port -> the server this test process started there


def read_token(data_dir) -> str:
    """The access token of the research brain whose data folder this is, read from its file the way the launcher
    and the command line read it (app/localauth.py); "" until the server has made it."""
    try:
        return (Path(data_dir) / "local-token").read_text(encoding="ascii").strip()
    except OSError:
        return ""


def _ticket(token: str, port: int) -> str:
    """A one-time ticket for /enter, made from the token as the launcher makes it (app/localauth.make_ticket)."""
    import hashlib
    import hmac
    import secrets
    exp, nonce = int(time.time()) + 90, f"{port}:{secrets.token_urlsafe(12)}"
    return f"{exp}.{nonce}.{hmac.new(token.encode(), f'rb-enter|{exp}|{nonce}'.encode(), hashlib.sha256).hexdigest()}"


def entry_url(base: str, token: str, path: str = "/") -> str:
    """The address the launcher opens in a browser: it signs the browser in and lands on `path`."""
    import urllib.parse
    return f"{base}/enter?" + urllib.parse.urlencode({"t": _ticket(token, urllib.parse.urlsplit(base).port), "next": path})


def sign_in(context, base: str, token: str) -> None:
    """Sign a Playwright browser context in to a server the way a real browser is: one request to the launcher's
    one-time address, which sets the HttpOnly cookie in the context."""
    r = context.request.get(entry_url(base, token), max_redirects=0)
    assert r.status == 303, f"/enter answered {r.status}"


class _TokenHandler(urllib.request.BaseHandler):
    """urllib requests from this test process to a server it started carry that server's token, as a program run
    by the library's owner does. Requests anywhere else are untouched."""
    handler_order = 400

    def http_request(self, req):
        try:
            port = int((req.host or "").rsplit(":", 1)[1])
        except (IndexError, ValueError):
            return req
        srv = LIVE.get(port)
        if srv is not None and not req.has_header(TOKEN_HEADER.capitalize()) and not getattr(req, "rb_no_token", False):
            tok = srv.token
            if tok:
                req.add_unredirected_header(TOKEN_HEADER, tok)
        return req


def install_token_opener() -> None:
    if not getattr(urllib.request, "_rb_token_opener", False):
        urllib.request.install_opener(urllib.request.build_opener(_TokenHandler()))
        urllib.request._rb_token_opener = True


    try:  # the same for the `requests` library, where tests use it
        import requests
        from urllib.parse import urlsplit
    except ImportError:
        return
    real = requests.Session.send
    if getattr(real, "_rb_token", False):
        return

    def send(self, request, **kw):
        try:
            srv = LIVE.get(urlsplit(request.url).port or 0)
        except ValueError:
            srv = None
        if srv is not None and TOKEN_HEADER not in request.headers and srv.token:
            request.headers[TOKEN_HEADER] = srv.token
        return real(self, request, **kw)

    send._rb_token = True
    requests.Session.send = send


install_token_opener()


class Server:
    def __init__(self, proc, port, log_path, data_dir=None, vault=None):
        self.proc, self.port, self.log_path, self.data_dir, self.vault = proc, port, log_path, data_dir, vault
        self.base = f"http://127.0.0.1:{port}"

    @property
    def token(self) -> str:
        return read_token(self.data_dir) if self.data_dir else ""

    def headers(self, extra: dict | None = None) -> dict:
        return {TOKEN_HEADER: self.token, **(extra or {})}

    def entry_url(self, path: str = "/") -> str:
        return entry_url(self.base, self.token, path)

    def sign_in(self, context) -> None:
        sign_in(context, self.base, self.token)

    def log(self) -> str:
        try:
            return Path(self.log_path).read_text(errors="replace")
        except OSError:
            return ""

    def stop(self, grace: float = 8.0) -> None:
        if self.proc.poll() is not None:
            return
        self.proc.terminate()
        try:
            self.proc.wait(grace)
        except subprocess.TimeoutExpired:
            self.proc.kill()
            self.proc.wait(5)


@contextlib.contextmanager
def known_server(port: int, data_dir):
    """A research brain a test started its own way (the command line, an installed copy): from here on this test
    process sends it the token from its data folder, as for servers started with run_server."""
    srv = Server(None, port, None, str(data_dir))
    LIVE[port] = srv
    try:
        yield srv
    finally:
        LIVE.pop(port, None)


@contextlib.contextmanager
def run_server(vault, *, env: dict | None = None, app: str = "research_brain.server:app", cwd=None, log_path=None,
               offline: bool = True, startup_timeout: float = 45.0, graceful_timeout: int | None = 3):
    vault = Path(vault)
    log_path = Path(log_path or (vault.parent / f"server-{vault.name}.log"))
    sock = free_socket()
    port = sock.getsockname()[1]
    full_env = dict(os.environ)
    if offline:
        full_env.update(OFFLINE_ENV)
    # its own app data folder (templates, plan usage, voice, Python), named after the vault: test vaults share a
    # parent folder, so one "rb-data" beside them let a template uploaded in one test module change another's
    full_env.update({"RB_VAULT": str(vault), "RB_FAKE_CLAUDE": "1", "RB_EMBEDDER": "tfidf", "RB_PORT": str(port),
                     "RB_UI_RESTORE": "0", "RB_DATA_DIR": str(vault.parent / f"rb-data-{vault.name}")})
    # the AI's work folders, which the app sweeps as it starts: never the ones of whoever runs this (a script, too, that
    # has no conftest.py)
    full_env.setdefault("RB_CLAUDE_WORKDIR", str(vault.parent / f"rb-data-{vault.name}" / "work"))
    full_env["RB_BACKUP_ASK"] = "0"  # the first-run backup question stays out of every test that doesn't ask for it
    # no text recogniser (app/ocr.py) unless a test names one: whether this computer has one must not change what
    # a page shows after a scanned PDF is added
    full_env["RB_OCR_ENGINE"] = "none"
    full_env.update(env or {})
    hook = os.environ.get("RB_IMPACT_HOOK")  # scripts/build_impact_map.py: keep tracing a server given its own path
    if hook and hook not in full_env.get("PYTHONPATH", "").split(os.pathsep):
        full_env["PYTHONPATH"] = os.pathsep.join(p for p in (hook, full_env.get("PYTHONPATH", "")) if p)
    log = open(log_path, "w", encoding="utf-8")
    if os.name == "nt":  # Windows can't hand a socket to a child: let it bind the (just freed) port itself
        sock.close()
        args = [sys.executable, "-m", "uvicorn", app, "--host", "127.0.0.1", "--port", str(port), "--log-level", "warning"]
    else:
        args = [sys.executable, "-m", "uvicorn", app, "--fd", str(sock.fileno()), "--log-level", "warning"]
    # A connection left open for the next request is kept for 5 s by default. Playwright's own requests
    # (page.request, one set of connections for all of a test file's pages) use such a connection again, and when
    # that falls just as the 5 s run out the server has closed it under the request: "socket hang up (ECONNRESET)"
    # (the Linux build of 2e23100, a test's clean-up; made to happen here 3 times in 30 with two requests 4.986 to
    # 4.993 s apart). Kept for longer than a test leaves it alone; a browser asks again by itself, so no user sees it.
    args += ["--timeout-keep-alive", "120"]
    if graceful_timeout is not None:  # a backstop: open responses can't hold up teardown for longer
        args += ["--timeout-graceful-shutdown", str(graceful_timeout)]
    try:
        proc = subprocess.Popen(
            args,
            cwd=str(cwd or ROOT), env=full_env, stdout=log, stderr=subprocess.STDOUT,
            **({"pass_fds": (sock.fileno(),), "preexec_fn": _die_with_parent} if os.name == "posix" else {}))
    finally:
        sock.close()  # the child holds its own copy of the listening socket
    srv = Server(proc, port, log_path, full_env["RB_DATA_DIR"], vault)
    LIVE[port] = srv
    try:
        deadline = time.monotonic() + startup_timeout
        want = str(vault.resolve())
        while True:
            try:
                if not srv.token:  # the server makes its token as it starts: ask once it is there
                    raise OSError("no token yet")
                with urllib.request.urlopen(srv.base + "/api/status", timeout=2) as r:
                    got = json.load(r).get("vault", "")
                if str(Path(got).resolve()) != want:
                    raise RuntimeError(f"port {port} is answered by another server (vault {got})")
                break
            except OSError:
                if proc.poll() is not None or time.monotonic() > deadline:
                    over = proc.poll()
                    how = "still starting" if over is None else f"it ended with {over}"
                    raise RuntimeError(f"research_brain server didn't start ({how} after {time.monotonic() - deadline + startup_timeout:.0f} s, "
                                       f"token {'there' if srv.token else 'not made'}):\n{srv.log()}")
                time.sleep(0.2)
        yield srv
    finally:
        srv.stop()
        LIVE.pop(port, None)
        log.close()


def note_file(vault, nid: str):
    """The file of note `nid` in the test library's documents folder (app/layout.py: Papers/, Notes/, ...,
    named by title), or None. Read from the folder the server recorded in state/library.json."""
    import json
    vault = Path(vault)
    try:
        docs = Path(json.loads((vault / "state" / "library.json").read_text(encoding="utf-8"))["documents"])
    except (OSError, ValueError, KeyError):
        docs = vault
    for f in docs.rglob("*.md"):
        if any(part.startswith(".") for part in f.relative_to(docs).parts):
            continue  # .trash and other hidden folders
        try:
            head = f.read_text(encoding="utf-8")[:4000]
        except OSError:
            continue
        if re.search(rf"(?m)^id: {re.escape(nid)}\s*$", head):
            return f
    return None

