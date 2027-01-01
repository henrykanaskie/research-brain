"""Open research brain like an app, only when you ask for it.

`research-brain open` (what the dock / Start menu / app-menu entry runs):
- if research brain is already running, it just opens a window on it;
- otherwise it starts the server in the background, waits for it, and opens a window;
- the window is an app window (no tabs or address bar) in Chrome, Edge, Brave or Chromium when one is
  installed, else a tab in your default browser (RB_APP_WINDOW=0 always uses the default browser);
- a server started this way stops by itself once no research brain window has been open for a few
  minutes (RB_IDLE_EXIT seconds, default 180), unless an agent search or another background job is
  still running. Nothing starts when the computer starts.

`research-brain install-app` adds the entry: on macOS an app in /Applications, or ~/Applications when
/Applications isn't writable ("research brain.app",
made on this computer, so Gatekeeper has nothing to quarantine and no developer account is needed); on
Windows a Start-menu shortcut; on Linux an app-menu entry. `--remove` takes it away again (`research-brain uninstall`,
app/uninstall.py, the whole program).
"""
from __future__ import annotations

import contextlib
import http.client
import json
import os
import secrets
import shutil
import socket
import subprocess
import sys
import threading
import time
import urllib.parse
import urllib.request
import webbrowser
from pathlib import Path

from . import __version__, localauth, paths

APP_NAME = "research brain"


def _status_ok(url: str, timeout: float = 1.0) -> bool:
    try:
        with urllib.request.urlopen(url + "/api/status", timeout=timeout) as r:
            return r.status == 200
    except OSError:
        return False


def not_ours(port: int) -> str:
    """What to say when what answers on this port is not known to be this copy's: another person's on a shared computer,
    or another copy of one's own. "" when it is, and when nothing answers. Versions up to 3.1.0 can't prove it (one may
    still run after an update): such a one counts when the system says that this account runs it, and that is said."""
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=2)
    try:
        _connect(conn)
        shown = _shows_it_is_ours(conn)
    except ConnectionRefusedError:  # nothing there
        return ""
    except OSError:
        shown = "busy"
    finally:
        conn.close()
    why = "" if shown == "ours" else _why_not_ours(port, shown)
    if shown == "older" and not why:
        print(f"The research brain running on port {port} is of an older version. Quit it and open it again to use version "
              f"{__version__}.", file=sys.stderr)
    return why


def _shows_it_is_ours(conn: http.client.HTTPConnection) -> str:
    """What the one at the other end of this connection answers to a question made up now: "ours" (the proof is right),
    "wrong", "older" (an answer without a proof, as versions up to 3.1.0 give) or "busy" (no answer to read: also one that
    is stopping). Sends nothing that is secret, and takes no longer than the connection's timeout in all."""
    asked = secrets.token_urlsafe(16)
    sock = conn.sock

    def enough():  # (an answer that comes drop by drop would go on for ever)
        with contextlib.suppress(OSError):
            sock.shutdown(socket.SHUT_RDWR)
    timer = threading.Timer(conn.timeout, enough)
    timer.daemon = True
    timer.start()
    try:
        conn.request("GET", f"/api/status?asked={asked}")
        r = conn.getresponse()
        got = json.loads(r.read(1_000_000))
        if r.status != 200 or not isinstance(got, dict):
            return "busy"
    except (OSError, ValueError, http.client.HTTPException):
        return "busy"
    finally:
        timer.cancel()
    if not got.get("proof"):
        return "older"
    return "ours" if localauth.same(str(got["proof"]), localauth.proof(asked, conn.port)) else "wrong"


def _why_not_ours(port: int, shown: str, limit: float = 20) -> str:
    """What to say of one that did not show that it is ours. "" when the system says that this account runs it, and it
    gave no wrong proof. limit: seconds for asking the system."""
    mine = _listener_mine(port, limit)
    if mine and shown != "wrong":
        return ""
    free = next((p for p in range(port + 1, min(port + 50, 65536)) if not _port_busy(p)), port + 1)
    other = f"open this one on a port of its own:  research-brain open --port {free}"
    if mine is False:
        return (f"The research brain running on port {port} is not this one: it is another person's on this computer. To use yours, "
                f"{other}")
    if shown == "wrong":
        whose = "another copy of yours" if mine else "another person's or another copy of yours"
        return (f"The research brain running on port {port} is not this one, or its access token was replaced while it ran (the file "
                f"{localauth.TOKEN_FILE} was deleted). If it is the one you use, quit it and open it again. If it is "
                f"{whose}, {other}")
    return (f"What answers on port {port} can't show that it is yours. If an older version of research brain is still running there, "
            f"quit it and open it again. If it is another person's, {other}")


class NotOurs(OSError):
    """What holds the port is not known to be this copy's research brain: nothing was sent to it."""


@contextlib.contextmanager
def request(base: str, path: str, body: bytes, ctype: str, timeout: float, patience: float = 5, accept: str = "*/*"):
    """POST to the research brain at `base` with the access token; gives the answer (http.client.HTTPResponse). The one way this
    program sends the token: first the other end shows that it is ours, and the token goes over that same connection, so no
    other program can take the port in between. One that can't show it (busy, or up to 3.1.0) gets it when the system says
    that this account runs it; else NotOurs. patience: seconds for showing it. A TimeoutError says that the request was sent, and
    no answer came in `timeout` seconds."""
    port = urllib.parse.urlsplit(base).port or 80
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=patience)
    try:
        _connect(conn)
        if (shown := _shows_it_is_ours(conn)) != "ours":
            conn.close()
            _connect(conn)  # first, so that what the system says is of the one at the other end
            if why := _why_not_ours(port, shown, 10):  # (Windows takes seconds to say it)
                raise NotOurs(why)
        conn.auto_open = 0  # never a new connection to who knows whom
        if conn.sock is not None:
            conn.sock.settimeout(timeout)
        conn.request("POST", path, body, localauth.headers({"Content-Type": ctype, "Accept": accept}))
        yield conn.getresponse()
    except http.client.HTTPException as e:
        raise ConnectionResetError(f"the connection broke off ({type(e).__name__})") from None
    finally:
        conn.close()


def _connect(conn: http.client.HTTPConnection) -> None:
    """Windows tries a port where nobody listens again and again, and refuses after some 2 seconds: wait for that answer,
    or nobody there would be taken for one that is busy."""
    patience = conn.timeout
    conn.timeout = max(patience, 5)
    try:
        conn.connect()
        conn.sock.settimeout(patience)
    except TimeoutError:
        raise ConnectionAbortedError("it takes no connection") from None
    finally:
        conn.timeout = patience


def quit_server(base: str, window_closed: bool = False, wait: float = 3) -> str:
    """Ask the server to stop: "" when it was asked, or none runs; else why it may still be running. Its answer comes in
    milliseconds (it stops afterwards, in the background), and from then on it says it's stopping, so an app opened again
    right away starts a fresh one. wait: seconds for the answer of a busy one, which drops the request when nobody waits for it.

    window_closed: only the window closed (not Quit): the server stays while PDF viewers in your browser still use
    it, and stops by itself a while after the last one closes (app/server.py api_quit)."""
    try:
        with request(base, "/api/quit", json.dumps({"window_closed": True} if window_closed else {}).encode(), "application/json",
                     timeout=wait, patience=1) as r:
            if r.status in (200, 503):  # 503: it is stopping already
                return ""
            why = f"It answered with HTTP {r.status}."
    except ConnectionRefusedError:  # none runs
        return ""
    except TimeoutError:
        why = "It is busy, and did not answer. Try again in a moment."
    except OSError as e:
        why = str(e)
    return f"research brain was not stopped. {why}"


def stop(port: int, wait: float) -> tuple[int, str]:
    """`research-brain quit`: stop the research brain of this account on this port, and wait until it is gone. One that is
    starting, or started again after the library was switched or an update, is stopped once it runs, within `wait` seconds.
    The code to end with, and what to say: 0 stopped, 1 not stopped, 3 nothing there to stop."""
    from . import serving, updates
    begun, asked, told = time.monotonic(), False, False
    while True:
        # an update first sees the new version answer: one stopped before that would be taken for one that doesn't start
        updating = updates.in_progress() is not None
        if not updating and _port_busy(port):
            if why := quit_server(f"http://127.0.0.1:{port}", wait=5):
                time.sleep(0.3)
                if _port_busy(port):
                    return 1, why
                continue  # it was stopping just then
            asked, until = True, min(time.monotonic() + 10, begun + wait)
            while _port_busy(port) and time.monotonic() < until:
                time.sleep(0.1)
        elif not updating and port not in (at := serving.ports()):
            if asked:
                return 0, "research brain was stopped."
            if time.monotonic() - begun > 1.5:  # (one that is started this moment has not said so yet)
                return 3, (f"Nothing was stopped: nothing answers on port {port}. "
                           + (f"Yours runs on port {at[0]}. To stop it:  research-brain quit --port {at[0]}" if at else
                              "If you gave research brain another port, give the same one here: research-brain quit --port 8991."))
        elif not (asked or told):
            told = True
            print("research brain is being updated. It is stopped once that is done." if updating else
                  "research brain is starting. It is stopped as soon as it runs.", flush=True)
        if time.monotonic() - begun > wait:
            return 1, ("research brain was asked to stop, and is still finishing." if asked else
                       "research brain is still being updated, and nothing was stopped. Try again once that is done." if updating else
                       "research brain is still starting, and was not stopped. Try again in a moment.")
        time.sleep(0.2)


def _listener_mine(port: int, limit: float = 20) -> bool | None:
    """Whether the program listening on this port runs as this account, as the system says it. None when that can't be told."""
    try:
        if sys.platform.startswith("linux"):
            at = f"{int.from_bytes(socket.inet_aton('127.0.0.1'), sys.byteorder):08X}:{port:04X}"
            rows = [r.split() for r in Path("/proc/net/tcp").read_text().splitlines()[1:]]
            uids = {int(r[7]) for r in rows if r[1] == at and r[3] == "0A"}  # 0A: listening
            return uids == {os.getuid()} if uids else None
        if os.name == "nt":  # whose another account's program is, Windows tells administrators only
            ps = ("$me = [Security.Principal.WindowsIdentity]::GetCurrent().User.Value; $ErrorActionPreference = 'Stop'; "
                  f"$p = @(Get-NetTCPConnection -State Listen -LocalAddress 127.0.0.1 -LocalPort {port} | ForEach-Object OwningProcess); "
                  "$sid = @($p | ForEach-Object { Get-CimInstance Win32_Process -Filter \"ProcessId=$_\" | "
                  "Invoke-CimMethod -MethodName GetOwnerSid | ForEach-Object Sid }); "
                  "if ($p.Count -and $sid.Count -eq $p.Count -and -not ($sid -ne $me)) { 'mine' }")
            r = subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True, text=True, errors="replace",
                               timeout=limit, creationflags=0x08000000)
            return r.stdout.strip() == "mine" or None
        # a Mac: lsof shows this account its own programs only
        r = subprocess.run(["/usr/sbin/lsof", "-nP", "-a", "-u", str(os.getuid()), f"-iTCP@127.0.0.1:{port}", "-sTCP:LISTEN", "-t"],
                           capture_output=True, text=True, timeout=limit)
        return bool(r.stdout.strip()) or None
    except (OSError, ValueError, IndexError, subprocess.SubprocessError):
        return None


# ---------------------------------------------------------------- the window
def _chromium() -> str | None:
    """A Chromium-family browser that can open an app window (--app=URL)."""
    if sys.platform == "darwin":
        for app in ("Google Chrome", "Microsoft Edge", "Brave Browser", "Chromium", "Arc"):
            for root in ("/Applications", str(Path.home() / "Applications")):
                exe = Path(root) / f"{app}.app" / "Contents" / "MacOS" / app
                if exe.exists():
                    return str(exe)
        return None
    if os.name == "nt":
        bases = [os.environ.get(k, "") for k in ("PROGRAMFILES", "PROGRAMFILES(X86)", "LOCALAPPDATA")]
        rels = [r"Google\Chrome\Application\chrome.exe", r"Microsoft\Edge\Application\msedge.exe",
                r"BraveSoftware\Brave-Browser\Application\brave.exe", r"Chromium\Application\chrome.exe"]
        for b in bases:
            for r in rels:
                p = Path(b) / r if b else None
                if p and p.exists():
                    return str(p)
        return None
    for name in ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser", "microsoft-edge",
                 "microsoft-edge-stable", "brave-browser"):
        p = shutil.which(name)
        if p:
            return p
    return None


def _no_screen() -> bool:
    """Linux without a display (a server, SSH), or without any browser. $BROWSER is taken at its word."""
    if os.name == "nt" or sys.platform == "darwin" or os.environ.get("BROWSER"):
        return False
    if not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
        return True
    if _chromium():
        return False
    try:
        webbrowser.get()
    except webbrowser.Error:
        return True
    return False


def open_browser(url: str) -> bool:
    """Open url in the default browser; False when there is none here."""
    return not _no_screen() and webbrowser.open(url) is not False


def no_window(base: str) -> str:
    """What to say when there is no screen or browser here for the window of the server at `base`."""
    port = urllib.parse.urlsplit(base).port
    return (f"research brain is running, but there is no screen or browser here to show it in. Open this address in a browser on this "
            f"computer within 90 seconds (research-brain link prints a new one):\n{localauth.entry_url(base, anyone=True)}\n"
            f"Connected with SSH? Connect with  ssh -L {port}:127.0.0.1:{port} you@this-computer  and open the address in the browser "
            "you have in front of you.")


def open_window(url: str) -> str:
    """Open url as an app window if possible. Returns "app", "browser", or "" when there is no screen or browser here."""
    if _no_screen():
        return ""
    exe = None if os.environ.get("RB_APP_WINDOW", "1") == "0" else _chromium()
    if exe:
        try:
            subprocess.Popen([exe, f"--app={url}"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                             **_detached())
            return "app"
        except OSError:
            pass
    return "browser" if open_browser(url) else ""


def _detached() -> dict:
    if os.name == "nt":
        flags = 0x00000008 | 0x00000200 | 0x08000000  # DETACHED_PROCESS | NEW_PROCESS_GROUP | NO_WINDOW
        return {"creationflags": flags, "close_fds": True}
    return {"start_new_session": True}


# ---------------------------------------------------------------- open
def _port_busy(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(0.3)
        return sock.connect_ex(("127.0.0.1", port)) == 0


def _start_server(a, url: str) -> bool:
    """Start the server in the background unless it's running; True once it answers. False also when what answers there
    is another person's."""
    _others[:] = [why] if (up := _started(a, url)) and (why := not_ours(a.port)) else []
    return up and not _others


_others: list[str] = []  # why the research brain that answers can't be opened (not_ours)


def _started(a, url: str) -> bool:
    """Up to two minutes: the first start builds the search index."""
    from . import updates
    if updates.wait_while_updating():  # the update script starts the new version itself: wait for it
        for _ in range(240):
            if _status_ok(url, 0.5):
                return True
            time.sleep(0.25)
    if _status_ok(url):
        return True
    if os.environ.get("RB_WV2_RETRY"):  # a window started again (app/winwindow.py): the first one started a server
        for _ in range(240):
            if _status_ok(url, 0.5):
                return True
            time.sleep(0.25)
    # one that is stopping (just quit) still holds the port and answers 503: let it go first
    for _ in range(150):
        if not _port_busy(a.port):
            break
        time.sleep(0.1)
    log = paths.user_data_dir() / "app.log"
    log.parent.mkdir(parents=True, exist_ok=True)
    args = [sys.executable, "-m", "research_brain.cli", "serve", "--no-open", "--port", str(a.port), "--quit-when-closed"]
    if a.profile:
        args += ["--profile", a.profile]
    with open(log, "ab") as out:
        proc = subprocess.Popen(args, stdout=out, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                                cwd=str(paths.app_root()), **_detached())
    for _ in range(480):
        if _status_ok(url, 0.5):
            return True
        # it stopped (what it said is in app.log): say so now, not minutes later, unless it stopped because
        # another research brain holds the port (that one may still be starting)
        if proc.poll() is not None and not _port_busy(a.port):
            return _status_ok(url, 1.0)
        time.sleep(0.25)
    return False


def why_not_started() -> str:
    """What to tell a person whose app did not start: what is wrong with a file of the library, or where to look."""
    from . import migrate, slots
    if why := migrate.why_not() or "".join(_others):
        return why
    back = slots.rollback() if slots.untried() else None
    return (f"This was the first start of version {__version__}. research brain goes back to {back['version']}: open it again. "
            if back else "") + (f"What it said is at the end of {paths.user_data_dir() / 'app.log'}")


NOT_STARTED_CSS = """p{max-width:34em;padding:0 24px;line-height:1.6;overflow-wrap:anywhere;-webkit-user-select:text;user-select:text;cursor:text}
button{display:block;margin-top:20px;height:32px;padding:0 14px;border:0;border-radius:3px;background:#15181B;color:#F7F7F4;font:inherit;cursor:pointer}
button:focus-visible{outline:2px solid #15181B;outline-offset:2px}button:disabled{opacity:.55;cursor:default}
p,button{app-region:no-drag;-webkit-app-region:no-drag}
@media (prefers-color-scheme:dark){button{background:#E4E7EA;color:#15181B}button:focus-visible{outline-color:#E4E7EA}}"""


def not_started_page(loading: str) -> str:
    """The window's first page (macwindow.py, winwindow.py LOADING), when the app did not start: why, to be read and copied,
    and Try again (start_again). Not after an update that is taken back: the version it goes back to is the one to open."""
    import html

    from . import migrate, slots
    again = bool(migrate.why_not()) or not slots.untried()
    button = ("""<button type="button" onclick="window.rbAgain=1;this.disabled=true;this.textContent='Trying again'">Try again</button>"""
              if again else "")
    return loading.replace("</style>", NOT_STARTED_CSS + "</style>", 1).replace(
        "is starting{more}", f"didn't start.<br><br>{html.escape(why_not_started())}{button}")


def start_or_say(win, start, loading: str, closed) -> bool:
    """Start the server behind the window's first page. When it doesn't start the page says why, and Try again on it starts
    it once more. False once the window was closed."""
    while not start():
        win.load_html(not_started_page(loading))
        while True:
            if closed.wait(0.3):
                return False
            try:
                if win.evaluate_js("window.rbAgain || 0"):
                    break
            except Exception as e:  # the page is not there yet, or the window is closing
                print(f"[research_brain] the page of a failed start: {type(e).__name__}", file=sys.stderr)
                if closed.wait(2):
                    return False
        win.load_html(loading.replace("{more}", ""))
    return True


def _window_log() -> None:
    """Opened from the Windows Start menu (pythonw) this process has no output, so what goes wrong with the window was
    said to nobody: keep it in window.log beside app.log (the last start's, and the one before)."""
    if os.name != "nt" or (sys.stderr is not None and Path(sys.executable).name.lower() != "pythonw.exe"):
        return
    try:
        f = paths.user_data_dir() / "window.log"
        f.parent.mkdir(parents=True, exist_ok=True)
        if f.exists():
            from . import fsio as _fsio  # Windows: retried while a scanner or sync client holds the file
            _fsio.replace(f, f.with_name("window-before.log"))
        sys.stderr = sys.stdout = open(f, "a", encoding="utf-8", errors="backslashreplace", buffering=1)
    except OSError:  # another window has it open: it hands over to that one anyway
        pass


def cmd_open(a) -> int:
    _window_log()
    if a.profile:  # for the server this starts, and for what is said when it does not start
        os.environ["RB_PROFILE"] = a.profile
    url = f"http://127.0.0.1:{a.port}"
    from . import macwindow, winwindow
    if winwindow.available():  # Windows: research brain's own window on WebView2 (app/winwindow.py)
        import threading
        box: dict = {}
        th = threading.Thread(target=lambda: box.update(ok=_start_server(a, url)), daemon=True)
        th.start()

        def started_win() -> bool:
            th.join()
            if box.pop("ok", False):
                return True
            return _start_server(a, url)
        code = winwindow.run(url, started_win)
        if code is not None:
            return code
        th.join()  # the window didn't come up: the Chrome/Edge window, as before
        if box.get("ok") or _start_server(a, url):
            open_window(localauth.entry_url(url, "/?app=1"))
            return 0
        _tell("research brain didn't start", why_not_started())
        return 1
    if macwindow.available():  # a Mac: research brain's own window, no title bar (app/macwindow.py)
        from . import updates
        if updates.wait_while_updating():  # its files are being replaced: wait, then run the new ones, not half of each
            os.execv(sys.executable, [sys.executable, "-m", "research_brain.cli", *sys.argv[1:]])
        # start the server now, while the window is made (about half a second each), not after it
        import threading
        box: dict = {}
        th = threading.Thread(target=lambda: box.update(ok=_start_server(a, url)), daemon=True)
        th.start()

        def started() -> bool:
            th.join()
            if box.pop("ok", False):
                return True
            return _start_server(a, url)  # a later restart (the window lost its server): start it again
        return macwindow.run(url, started)
    if _start_server(a, url):
        # /enter signs the browser in (app/localauth.py); ?app=1: the window closes itself when research brain stops
        how = open_window(localauth.entry_url(url, "/?app=1"))
        if not how:
            print(no_window(url) + "\nIt stops by itself when no window has been open for 3 minutes, unless "
                  "research-brain serve started it.")
        elif how == "browser":  # (what opens it may find no browser, and says nothing)
            print("research brain is running, and opens in your browser. If it doesn't: research-brain link prints an address to open.")
        return 0
    why = why_not_started()
    print(f"research brain didn't start. {why}", file=sys.stderr)
    _tell("research brain didn't start", why)
    from . import migrate
    return 3 if migrate.why_not() or _others else 1  # 3: no fault of this version (app/slots.py SHIM_SOURCE)


def _tell(title: str, msg: str) -> None:
    """Show an error when there's no terminal to print it in: opened from the Start menu or the app menu,
    a failed start would otherwise do nothing at all. The Mac app shows its own alert. RB_NO_ALERT=1 (tests)
    switches it off."""
    if sys.platform == "darwin" or os.environ.get("RB_NO_ALERT") == "1" or (sys.stderr and sys.stderr.isatty()):
        return
    if os.name == "nt":
        try:
            import ctypes
            ctypes.windll.user32.MessageBoxW(None, msg, title, 0x10)  # MB_ICONERROR
        except (AttributeError, OSError):
            pass
        return
    for cmd in (["zenity", "--error", f"--title={title}", f"--text={msg}"], ["kdialog", "--title", title, "--error", msg],
                ["notify-send", "--icon=dialog-error", title, msg]):
        if shutil.which(cmd[0]):
            subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **_detached())
            return


# ---------------------------------------------------------------- the dock / Start menu / app menu entry
def _command() -> str:
    """The installed research-brain command (absolute), so the entry works without PATH."""
    from . import slots
    found = slots.command()
    if found:
        return str(Path(found).resolve())
    here = Path(sys.argv[0]).resolve()
    return str(here)


LSREGISTER = "/System/Library/Frameworks/CoreServices.framework/Frameworks/LaunchServices.framework/Support/lsregister"


def _mac_dirs() -> list[Path]:
    """Where the app can go, best first: /Applications (what Finder's sidebar shows) when you can write
    there, else the Applications folder in your home folder. RB_MAC_APP_DIR picks one (tests use it)."""
    env = os.environ.get("RB_MAC_APP_DIR", "").strip()
    if env:
        return [Path(env).expanduser()]
    system = Path("/Applications")
    user = Path.home() / "Applications"
    return [system, user] if system.is_dir() and os.access(system, os.W_OK) else [user]


def _mac_script(cmd: str) -> str:
    """The app's executable. It runs `research-brain open`, writes what happens to app.log, and shows a
    dialog when something goes wrong, so a click never just does nothing."""
    log = paths.user_data_dir() / "app.log"
    alert = ("/usr/bin/osascript -e 'on run argv' -e 'display alert (item 1 of argv) message (item 2 of argv)' "
             "-e 'end run' \"$1\" \"$2\" >/dev/null 2>&1")
    return f"""#!/bin/sh
RB="{cmd}"
LOG="{log}"
alert() {{ [ -n "$RB_NO_ALERT" ] || {alert}; }}  # RB_NO_ALERT: tests
mkdir -p "$(dirname "$LOG")"
if [ ! -x "$RB" ]; then
  alert "research brain isn't installed where this app expects it" "It looked for $RB. Run ./install.sh again (it remakes this app), or run: research-brain install-app"
  exit 1
fi
echo "--- $(date): opened from the app" >>"$LOG"
# start it in the background and return at once: an app that sits waiting is "not responding" to macOS
/usr/bin/osascript -e 'display notification "Opening… the first start can take a minute." with title "research brain"' >/dev/null 2>&1 &
( "$RB" open >>"$LOG" 2>&1 || alert "research brain didn't start" "What it said is at the end of $LOG" ) </dev/null >/dev/null 2>&1 &
exit 0
"""


def _as_str(v) -> str:
    """An AppleScript string literal."""
    return '"' + str(v).replace("\\", "\\\\").replace('"', '\\"') + '"'


def _mac_applet_source(cmd: str, port: int) -> str:
    """A stay-open AppleScript app: a real Mac app, so it has a Dock icon (with the running dot) and answers
    the Dock, unlike a shell script. It starts `research-brain open` in the background and returns at once;
    clicking the Dock icon again opens another window; it quits by itself once research brain has stopped
    (its windows closed a few minutes ago), and Quit from the Dock stops research brain too."""
    data = paths.user_data_dir()
    return f"""property rbCmd : {_as_str(cmd)}
property logDir : {_as_str(data)}
property logPath : {_as_str(data / "app.log")}
property failFlag : {_as_str(data / "launch-failed")}
property base : {_as_str(f"http://127.0.0.1:{port}")}
property portNumber : "{port}"
property startedAt : missing value
property wasUp : false
property selfQuit : false

on run
	set startedAt to current date
	set wasUp to false
	set selfQuit to false
	try
		do shell script "test -x " & quoted form of rbCmd
	on error
		display alert "research brain isn't installed where this app expects it" message "It looked for " & rbCmd & ". Run ./install.sh again (it remakes this app), or run: research-brain install-app"
		set selfQuit to true
		quit
		return
	end try
	launchRB()
end run

on reopen
	if isUp() then launchRB()
end reopen

on launchRB()
	set L to quoted form of logPath
\tdo shell script "mkdir -p " & quoted form of logDir & "; rm -f " & quoted form of failFlag & "; date '+--- %c: opened from the app' >> " & L & "; (" & quoted form of rbCmd & " open >> " & L & " 2>&1 || touch " & quoted form of failFlag & ") </dev/null >/dev/null 2>&1 &"
end launchRB

on isUp()
	try
		do shell script "curl -sf -m 2 " & base & "/api/status >/dev/null"
		return true
	on error
		return false
	end try
end isUp

on idle
	try
		do shell script "test -e " & quoted form of failFlag
		do shell script "rm -f " & quoted form of failFlag
		display alert "research brain didn't start" message "What it said is at the end of " & logPath
		set selfQuit to true
		quit
		return 5
	end try
	if isUp() then
		set wasUp to true
	else if wasUp or ((current date) - startedAt) > 150 then
		set selfQuit to true
		quit
	end if
	return 5
end idle

on quit
	if not selfQuit then
		try
			-- the command makes sure that it is your research brain that it stops; 3: there is none
			do shell script quoted form of rbCmd & " quit --wait 5 --port " & portNumber & " >> " & quoted form of logPath & " 2>&1 </dev/null || [ $? = 3 ]"
		on error
			display notification "It may still be running. What it said is at the end of " & logPath with title "research brain"
		end try
	end if
	continue quit
end quit
"""


def _mac_places() -> list[Path]:
    """Where the app may be: both usual places, so an older copy counts too. RB_MAC_APP_DIR (tests) limits it to that folder."""
    return [d / f"{APP_NAME}.app" for d in (_mac_dirs() if os.environ.get("RB_MAC_APP_DIR", "").strip() else
                                           [Path("/Applications"), Path.home() / "Applications"])]


def has_entry() -> bool:
    """Whether the app has an entry: in Applications, the Start menu or the app menu."""
    places = _mac_places() if sys.platform == "darwin" else [windows_shortcut_path() if os.name == "nt" else _linux_entry()]
    return any(map(os.path.lexists, places))


def _mac_app(remove: bool) -> str:
    if remove:
        gone = []
        for app in _mac_places():
            if app.is_symlink():
                app.unlink()
            elif app.exists():
                shutil.rmtree(app)
            else:
                continue
            gone.append(str(app))
        return "Removed " + ", ".join(gone) if gone else "There was no research brain app to remove."
    last_err: OSError | None = None
    for d in _mac_dirs():
        try:
            return _mac_bundle(d / f"{APP_NAME}.app")
        except OSError as e:
            last_err = e
    raise last_err or OSError("no Applications folder to write to")


def _mac_icon(res: Path) -> Path | None:
    """rb.icns from static/icons/icon-mac.png: the brain as a Mac icon (a rounded square with Apple's margin
    and shadow, not the full-bleed square the web app uses), every size including Retina (@2x)."""
    icon = paths.app_root() / "static" / "icons" / "icon-mac.png"
    if not (icon.exists() and shutil.which("sips") and shutil.which("iconutil")):
        return None
    iconset = res / "rb.iconset"
    iconset.mkdir(parents=True, exist_ok=True)
    for s in (16, 32, 128, 256, 512):
        for name, px in ((f"icon_{s}x{s}.png", s), (f"icon_{s}x{s}@2x.png", s * 2)):
            subprocess.run(["sips", "-z", str(px), str(px), str(icon), "--out", str(iconset / name)], capture_output=True)
    out = res / "rb.icns"
    ok = subprocess.run(["iconutil", "-c", "icns", str(iconset), "-o", str(out)], capture_output=True).returncode == 0
    shutil.rmtree(iconset, ignore_errors=True)
    return out if ok else None


def _mac_register(app: Path) -> None:
    """Sign it for this computer only (no developer account), and tell Launch Services and Spotlight now."""
    for cmd in (["codesign", "--force", "--deep", "--sign", "-", str(app)], [LSREGISTER, "-f", str(app)], ["mdimport", str(app)]):
        if shutil.which(cmd[0]) or Path(cmd[0]).exists():
            subprocess.run(cmd, capture_output=True)


def _mac_applet(app: Path) -> str:
    """The Dock-icon app, compiled with osacompile (part of macOS)."""
    port = int(os.environ.get("RB_PORT", "8765"))
    src = app.parent / f".{APP_NAME}.applescript"
    src.write_text(_mac_applet_source(_command(), port), encoding="utf-8")
    tmp = app.parent / f".{APP_NAME}.building.app"
    shutil.rmtree(tmp, ignore_errors=True)
    try:
        r = subprocess.run(["osacompile", "-s", "-o", str(tmp), str(src)], capture_output=True, text=True)
        if r.returncode != 0:
            raise OSError(r.stderr.strip() or "osacompile failed")
    finally:
        src.unlink(missing_ok=True)
    res = tmp / "Contents" / "Resources"
    icns = _mac_icon(res)
    plist = tmp / "Contents" / "Info.plist"
    if icns:
        shutil.copyfile(icns, res / "applet.icns")
        icns.unlink(missing_ok=True)
        # osacompile also adds the script icon as an asset catalog (CFBundleIconName), which macOS
        # prefers over applet.icns: without this the Dock and Launchpad showed the script icon
        (res / "Assets.car").unlink(missing_ok=True)
        subprocess.run(["plutil", "-remove", "CFBundleIconName", str(plist)], capture_output=True)
    for key, val in (("CFBundleIdentifier", "local.research-brain.launcher"), ("CFBundleName", APP_NAME),
                     ("CFBundleDisplayName", APP_NAME)):
        subprocess.run(["plutil", "-replace", key, "-string", val, str(plist)], capture_output=True)
    shutil.rmtree(app, ignore_errors=True)
    tmp.rename(app)
    _mac_register(app)
    return f"Added {app}: open it from Launchpad or the Applications folder, and keep it in the Dock (right-click its icon > Options > Keep in Dock)."


def _mac_native() -> str:
    """The script line that runs the command as the processor research brain was installed for. macOS can take an app
    whose executable is a script for an Intel one, and under Rosetta a Python made for both (python.org's) then runs as
    Intel and can't load the Apple Silicon libraries: research brain never opened."""
    import platform
    import shlex
    arch, py = platform.machine(), shlex.quote(sys.executable)
    if sys.platform != "darwin" or arch not in ("arm64", "x86_64") or not os.path.exists("/usr/bin/arch"):
        return ""
    # its Python by name: what `arch` asks for doesn't reach the Python that a script's first line names
    return f'[ -x {py} ] && /usr/bin/arch -{arch} {py} -c "" 2>/dev/null && exec /usr/bin/arch -{arch} {py} "$RB" open >>"$LOG" 2>&1 </dev/null\n'


def _mac_window_script(cmd: str) -> str:
    """The native-window app's executable: it becomes `research-brain open` (exec), so the app in the Dock is
    the window itself (app/macwindow.py): it answers macOS at once, and Quit closes it."""
    log = paths.user_data_dir() / "app.log"
    marker = paths.user_data_dir() / "update" / "updating.json"
    from . import slots
    native = "" if slots.is_slot_install() else _mac_native()
    return f"""#!/bin/sh
RB="{cmd}"
LOG="{log}"
mkdir -p "$(dirname "$LOG")"
# clicked while an update restarts the server: wait a moment for the new version
n=0; while [ -f "{marker}" ] && pgrep -f update_run.py >/dev/null 2>&1 && [ $n -lt 120 ]; do sleep 0.25; n=$((n+1)); done
if [ ! -x "$RB" ]; then
  [ -n "$RB_NO_ALERT" ] || /usr/bin/osascript -e 'display alert "research brain is not installed where this app expects it" message "Run ./install.sh again (it remakes this app), or run: research-brain install-app"' >/dev/null 2>&1
  exit 1
fi
echo "--- $(date): opened from the app" >>"$LOG"
{native}exec "$RB" open >>"$LOG" 2>&1 </dev/null
"""


def _mac_window_app(app: Path) -> str:
    """research brain's own window (app/macwindow.py): no Chrome window, no title bar, one Dock icon."""
    tmp = app.parent / f".{APP_NAME}.building.app"
    shutil.rmtree(tmp, ignore_errors=True)
    macos, res = tmp / "Contents" / "MacOS", tmp / "Contents" / "Resources"
    macos.mkdir(parents=True)
    res.mkdir(parents=True)
    exe = macos / "research-brain"
    exe.write_text(_mac_window_script(_command()), encoding="utf-8", newline="\n")
    exe.chmod(0o755)
    icns = _mac_icon(res)
    plist = f"""<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>CFBundleName</key><string>{APP_NAME}</string>
  <key>CFBundleDisplayName</key><string>{APP_NAME}</string>
  <key>CFBundleIdentifier</key><string>local.research-brain.launcher</string>
  <key>CFBundleExecutable</key><string>research-brain</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleShortVersionString</key><string>3</string>
  <key>CFBundleVersion</key><string>3</string>
  <key>LSMinimumSystemVersion</key><string>11.0</string>
  <key>LSArchitecturePriority</key><array><string>arm64</string><string>x86_64</string></array>
  <key>NSHighResolutionCapable</key><true/>
  <key>NSMicrophoneUsageDescription</key><string>research brain listens in voice mode, so you can talk with the AI hands-free. What you say is transcribed on this computer.</string>
  <key>LSApplicationCategoryType</key><string>public.app-category.education</string>
  {'<key>CFBundleIconFile</key><string>rb</string>' if icns else ''}
</dict></plist>
"""
    (tmp / "Contents" / "Info.plist").write_text(plist, encoding="utf-8", newline="\n")
    shutil.rmtree(app, ignore_errors=True)
    tmp.rename(app)
    _mac_register(app)
    return f"Added {app}: open it from Launchpad or the Applications folder, and keep it in the Dock (right-click its icon > Options > Keep in Dock)."


def _mac_bundle(app: Path) -> str:
    from . import macwindow
    if macwindow.available() and os.environ.get("RB_MAC_SCRIPT_APP") != "1":
        return _mac_window_app(app)
    if shutil.which("osacompile") and os.environ.get("RB_MAC_SCRIPT_APP") != "1":
        return _mac_applet(app)
    # without osacompile (never on a real Mac): a background-only shell-script app
    macos, res = app / "Contents" / "MacOS", app / "Contents" / "Resources"
    macos.mkdir(parents=True, exist_ok=True)
    res.mkdir(parents=True, exist_ok=True)
    exe = macos / "research-brain"
    exe.write_text(_mac_script(_command()), encoding="utf-8", newline="\n")
    exe.chmod(0o755)
    icon = paths.app_root() / "static" / "icons" / "icon-512.png"
    has_icon = False
    if icon.exists() and shutil.which("sips") and shutil.which("iconutil"):
        iconset = res / "rb.iconset"
        iconset.mkdir(exist_ok=True)
        for s in (16, 32, 128, 256, 512):
            subprocess.run(["sips", "-z", str(s), str(s), str(icon), "--out", str(iconset / f"icon_{s}x{s}.png")], capture_output=True)
        has_icon = subprocess.run(["iconutil", "-c", "icns", str(iconset), "-o", str(res / "rb.icns")], capture_output=True).returncode == 0
        shutil.rmtree(iconset, ignore_errors=True)
    # LSUIElement: no Dock icon. The script returns at once (a notification shows it worked), and a script
    # can't answer the Dock's Apple events, so a Dock icon would only ever read "not responding".
    plist = f"""<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>CFBundleName</key><string>{APP_NAME}</string>
  <key>CFBundleDisplayName</key><string>{APP_NAME}</string>
  <key>CFBundleIdentifier</key><string>local.research-brain.launcher</string>
  <key>CFBundleExecutable</key><string>research-brain</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleShortVersionString</key><string>1</string>
  <key>CFBundleVersion</key><string>1</string>
  <key>LSMinimumSystemVersion</key><string>11.0</string>
  <key>LSUIElement</key><true/>
  {'<key>CFBundleIconFile</key><string>rb</string>' if has_icon else ''}
</dict></plist>
"""
    (app / "Contents" / "Info.plist").write_text(plist, encoding="utf-8", newline="\n")
    _mac_register(app)
    return f"Added {app}: open it from Launchpad or the Applications folder."


def _remove(entry: Path) -> str:
    try:
        entry.unlink()
    except FileNotFoundError:
        return f"There was no app entry to remove ({entry})."
    return f"Removed {entry}"


def windows_shortcut_path() -> Path:
    """The Start menu entry (app/winshell.py gives an older one research brain's taskbar ID)."""
    programs = Path(os.environ.get("APPDATA", str(Path.home()))) / "Microsoft" / "Windows" / "Start Menu" / "Programs"
    return programs / f"{APP_NAME}.lnk"


def _unicode_shortcut(lnk: Path, target: str, args: str, icon: Path) -> bool:
    """Make the entry with the shell's own Unicode interface (pywin32). WScript.Shell, used where pywin32 isn't
    installed, can't spell a path outside the code page: a user called Łukasz got no working entry."""
    try:
        import pythoncom
        from win32com.shell import shell
    except ImportError:
        return False
    try:
        pythoncom.CoInitialize()
        s = pythoncom.CoCreateInstance(shell.CLSID_ShellLink, None, pythoncom.CLSCTX_INPROC_SERVER, shell.IID_IShellLink)
        s.SetPath(target)
        s.SetArguments(args)
        s.SetShowCmd(7)
        s.SetDescription("research brain: your papers and notes")
        if icon.exists():
            s.SetIconLocation(str(icon), 0)
        s.QueryInterface(pythoncom.IID_IPersistFile).Save(str(lnk), 0)
        return lnk.exists()
    except Exception as e:  # noqa: BLE001  (any COM trouble: the older way is tried next)
        print(f"[research_brain] Start menu entry: {e!r}")
        return False


def _windows_shortcut(remove: bool) -> str:
    lnk = windows_shortcut_path()
    programs = lnk.parent
    if remove:
        return _remove(lnk)
    programs.mkdir(parents=True, exist_ok=True)
    icon = paths.app_root() / "static" / "icons" / "icon.ico"
    from . import slots
    if slots.is_slot_install():
        shim = slots.write_shim()
        if icon.exists():
            stable_icon = slots.bin_dir() / "icon.ico"
            try:
                shutil.copyfile(icon, stable_icon)
                icon = stable_icon
            except OSError:
                pass
        base_pyw = Path(sys.base_prefix) / "pythonw.exe"
        pyw = base_pyw if base_pyw.exists() else Path(sys.executable).with_name("pythonw.exe")
        target, args = (str(pyw), f'"{shim}" open') if pyw.exists() else (_command(), "open")
    else:
        pyw = Path(sys.executable).with_name("pythonw.exe")
        target, args = (str(pyw), "-m research_brain.cli open") if pyw.exists() else (_command(), "open")
    if _unicode_shortcut(lnk, target, args, icon):
        from . import winshell
        winshell.set_shortcut_app_id(lnk)
        return f"Added \"{APP_NAME}\" to the Start menu."
    q = lambda v: "'" + str(v).replace("'", "''") + "'"  # a PowerShell string, whatever the path holds
    ps = (f"$s=(New-Object -ComObject WScript.Shell).CreateShortcut({q(lnk)});"
          f"$s.TargetPath={q(target)};$s.Arguments={q(args)};$s.WindowStyle=7;"
          f"$s.Description='research brain: your papers and notes';"
          + (f"$s.IconLocation={q(icon)};" if icon.exists() else "") + "$s.Save()")
    r = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", ps], capture_output=True, text=True, errors="replace")
    if r.returncode != 0:
        raise OSError(r.stderr.strip() or "PowerShell couldn't make the shortcut")
    # research brain's taskbar ID (WScript.Shell can't set it): its window, this entry and a pinned button
    # are one taskbar button (app/winshell.py)
    from . import winshell
    winshell.set_shortcut_app_id(lnk)
    return f"Added \"{APP_NAME}\" to the Start menu."  # plain quotes: a Windows console shows curly ones as ?


def _linux_entry() -> Path:
    return Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share") / "applications" / "research-brain.desktop"


def _linux_icon() -> Path:
    """The entry's picture, in a place that stays: the folder of a version is deleted two updates later."""
    icon = paths.app_root() / "static" / "icons" / "icon-512.png"
    from . import slots
    if slots.is_slot_install() and icon.exists():
        kept = slots.bin_dir() / icon.name
        try:
            kept.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(icon, kept)
            return kept
        except OSError:
            pass
    return icon


def mend_linux_entry() -> None:
    """At a start: an entry whose picture is in the folder of a version (made by an older one) gets the one that stays."""
    from . import slots
    f = _linux_entry()
    if sys.platform != "linux" or not slots.is_slot_install():
        return
    try:
        text = f.read_text(encoding="utf-8")
        old = next((ln for ln in text.splitlines() if ln.startswith(f"Icon={slots.versions_dir()}{os.sep}")), None)
        if old:
            from . import fsio
            fsio.write_atomic(f, text.replace(old, f"Icon={_linux_icon()}"))
    except (OSError, ValueError):  # no entry, or not to be written: it opens the app all the same
        pass


def _linux_desktop(remove: bool) -> str:
    f = _linux_entry()
    apps = f.parent
    if remove:
        return _remove(f)
    apps.mkdir(parents=True, exist_ok=True)
    icon = _linux_icon()
    f.write_text("[Desktop Entry]\nType=Application\n"
                 f"Name={APP_NAME}\nComment=Your papers and notes\nExec=\"{_command()}\" open\n"
                 + (f"Icon={icon}\n" if icon.exists() else "") + "Terminal=false\nCategories=Education;Science;Office;\n",
                 encoding="utf-8", newline="\n")
    return f"Added “{APP_NAME}” to your app menu."


def cmd_install_app(a) -> int:
    try:
        if sys.platform == "darwin":
            msg = _mac_app(a.remove)
        elif os.name == "nt":
            msg = _windows_shortcut(a.remove)
        else:
            msg = _linux_desktop(a.remove)
    except OSError as e:
        print(f"Couldn't {'remove' if a.remove else 'add'} the app entry: {e}", file=sys.stderr)
        return 1
    print(msg)
    from . import slots
    if a.remove and slots.is_slot_install():
        print("The program itself is still installed: research-brain uninstall removes it.")
    return 0
