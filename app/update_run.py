"""Installs an update while research brain is stopped, then starts it again. Copied into the data folder's update/
and run from there by the Python underneath research brain's own (the one its environment was made from), so nothing it
needs is being replaced. Standard library only; it must not import the package.

    pythonw -I -S update_run.py job.json

The scripts this replaced could wait for ever on the wrong process, left a version that doesn't start in place, and on
Windows replaced files still in use and never opened the window again (the server they started held app.log open, and
Windows refuses a second redirect into an open file). On a Mac the window stays open and reloads by itself. On Windows
the window has to close (it runs from the files being replaced), so this shows a window of its own in its place,
"Updating research brain to X" with what it's doing, from before that one closes until the new one is on the screen
(Splash), and opens the new one where the old one was (RB_WINDOW_PLACE, app/winwindow.py).

 1. wait for research brain to end: the processes it was told about, and any program run from the folder being replaced
    (uv's launchers, an AI agent's tools server, which is ended a few seconds after research brain itself has stopped);
    after a while, end what is left;
 2. install, trying again if a file was still in use (antivirus looks at new files for a moment);
 3. the new version must run; if it doesn't, or never answers once started, put the old one back;
 4. whatever happens: say how it went (exit-code), clear updating.json, start research brain (its window, if it was open).
"""
import json
import os
import subprocess
import sys
import threading
import time
import urllib.request

NO_WINDOW = 0x08000000 if os.name == "nt" else 0


def main(path):
    with open(path, encoding="utf-8") as f:
        job = json.load(f)
    d = os.path.dirname(os.path.abspath(path))
    log = open(os.path.join(d, "update.log"), "a", encoding="utf-8", errors="backslashreplace", buffering=1)

    def say(msg):
        log.write(time.strftime("%Y-%m-%d %H:%M:%S  ") + str(msg) + "\n")

    def finish(code, installed=False):
        if installed and os.name != "nt":
            return  # the Mac's window waits for the marker to go: that's once the new version answers (or the old one is back)
        tmp = os.path.join(d, "exit-code")
        with open(tmp, "w", encoding="ascii") as f:
            f.write("%d\n" % code)
        try:
            os.unlink(job["marker"])
        except OSError:
            pass

    code = 1
    splash = Splash.open(job, say)
    step = splash.step if splash else (lambda *a: None)
    try:
        say("updating %s to %s" % (job["from"], job["to"]))
        step(1, "Closing research brain\u2026")
        stop_all(job, say, each=splash.watch if splash else None)
        step(1, "Installing %s\u2026" % job["to"])
        code = install(job, job["install"], log, say)
        if code == 0:
            step(1, "Checking %s\u2026" % job["to"])
        if code == 0 and not runs(job, say):
            say("the new version doesn't run")
            code = 97
        if code and not runs(job, say):
            step(1, "%s didn't install here. Putting %s back\u2026" % (job["to"], job["from"]))
            put_back(job, log, say)
        finish(code, installed=True)
        step(2, "Starting %s\u2026" % (job["to"] if code == 0 else job["from"]))
        new = start(job, say, splash)
        if not answers(job, 120, new):
            say("it stopped, or didn't answer within 2 minutes")
            if code == 0:
                code = 98
                step(1, "%s didn't start. Putting %s back\u2026" % (job["to"], job["from"]))
                end(new)
                stop_all(job, say, patience=2)
                put_back(job, log, say)
                finish(code, installed=True)
                step(2, "Starting %s\u2026" % job["from"])
                new = start(job, say, splash)
                answers(job, 120, new)
        finish(code)
        say("done (%d)" % code)
    except BaseException as e:  # noqa: BLE001  (whatever happened, research brain must open again)
        import traceback
        say("it stopped: %r\n%s" % (e, traceback.format_exc()))
        finish(code or 99)
        if not answers(job, 3):
            start(job, say, splash)
    finally:
        if splash:
            splash.close(wait=30)  # once the new window is on the screen


# ---------------------------------------------------------------- processes
def alive(pid):
    if os.name != "nt":
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return False
        except OSError:
            return True
        # ended, but not yet collected by whoever started it (the Mac window started this server, and stays open)
        try:
            return not subprocess.run(["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, timeout=5).stdout.strip().startswith(b"Z")
        except (OSError, subprocess.SubprocessError):
            return True
    import ctypes
    k = ctypes.windll.kernel32
    k.OpenProcess.restype = ctypes.c_void_p
    h = k.OpenProcess(0x1000, False, pid)
    if not h:
        return False
    try:
        c = ctypes.c_ulong()
        return bool(k.GetExitCodeProcess(ctypes.c_void_p(h), ctypes.byref(c))) and c.value == 259
    finally:
        k.CloseHandle(ctypes.c_void_p(h))


def kill(pid):
    if os.name != "nt":
        import signal
        try:
            os.kill(pid, signal.SIGKILL)
        except OSError:
            pass
        return
    import ctypes
    k = ctypes.windll.kernel32
    k.OpenProcess.restype = ctypes.c_void_p
    h = k.OpenProcess(0x0001, False, pid)
    if h:
        k.TerminateProcess(ctypes.c_void_p(h), 1)
        k.CloseHandle(ctypes.c_void_p(h))


def run_from(folder):
    """pids of programs whose file is in folder (Windows)."""
    if os.name != "nt" or not folder:
        return []
    import ctypes
    k, ps = ctypes.windll.kernel32, ctypes.windll.psapi
    k.OpenProcess.restype = ctypes.c_void_p
    arr = (ctypes.c_ulong * 8192)()
    got = ctypes.c_ulong()
    if not ps.EnumProcesses(ctypes.byref(arr), ctypes.sizeof(arr), ctypes.byref(got)):
        return []
    want, out = os.path.normcase(long_name(folder)).rstrip("\\") + "\\", []
    for pid in arr[: got.value // ctypes.sizeof(ctypes.c_ulong)]:
        if not pid or pid == os.getpid():
            continue
        h = k.OpenProcess(0x1000, False, pid)
        if not h:
            continue
        buf, n = ctypes.create_unicode_buffer(4096), ctypes.c_ulong(4096)
        ok = k.QueryFullProcessImageNameW(ctypes.c_void_p(h), 0, buf, ctypes.byref(n))
        k.CloseHandle(ctypes.c_void_p(h))
        if ok and os.path.normcase(long_name(buf.value)).startswith(want):
            out.append(int(pid))
    return out


def long_name(p):
    """C:\\Users\\RUNNER~1 as C:\\Users\\runneradmin."""
    if os.name != "nt":
        return p
    import ctypes
    buf = ctypes.create_unicode_buffer(4096)
    return buf.value if ctypes.windll.kernel32.GetLongPathNameW(p, buf, 4096) else p


def stop_all(job, say, patience=25, strays=4, each=None):
    """Wait for research brain's processes (job["pids"]) to end, and for every program run from the folder being replaced;
    once research brain itself has stopped, others still running from there (an AI agent's tools server) are given `strays`
    seconds, not the full `patience`: they don't stop by themselves."""
    t0, ours_gone, own, other = time.time(), None, [], []
    while True:
        own = sorted(p for p in job["pids"] if alive(p))
        other = sorted(set(run_from(job.get("folder"))) - set(own))
        if each is not None:
            each(own)
        if not own and not other:
            say("research brain has stopped (%.0f s)" % (time.time() - t0))
            return
        now = time.time()
        ours_gone = None if own else (ours_gone or now)
        if now - t0 > patience or (ours_gone is not None and now - ours_gone > strays):
            break
        time.sleep(0.25)
    left = own + other
    if own:
        say("still running after %d s, ending: %s" % (patience, left))
    else:
        say("research brain has stopped (%.0f s); ending what still runs from its folder: %s" % (ours_gone - t0, left))
    for p in left:
        kill(p)
    t0 = time.time()
    while time.time() - t0 < 10 and (any(alive(p) for p in left) or run_from(job.get("folder"))):
        time.sleep(0.25)


# ---------------------------------------------------------------- installing
def install(job, cmd, log, say):
    code = 1
    for turn in range(4):
        say("installing: " + " ".join(cmd))
        at = log.tell()
        try:
            code = subprocess.run(cmd, cwd=job.get("cwd") or None, stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
                                  creationflags=NO_WINDOW, timeout=1200).returncode
        except subprocess.TimeoutExpired:
            say("the install took longer than 20 minutes")
            code = 96
        except OSError as e:
            say("the installer couldn't be started: %r" % e)
            code = 95
        if code == 0:
            return 0
        with open(log.name, encoding="utf-8", errors="replace") as f:
            f.seek(0, 2)
            f.seek(max(0, f.tell() - 4000))
            said = f.read().lower()
        if not any(w in said for w in ("os error 5", "os error 32", "access is denied", "being used by another process", "winerror 5", "winerror 32")):
            break
        say("a file was still in use: trying again")
        stop_all(job, say, patience=3 + 4 * turn)
        time.sleep(2 + 3 * turn)
    say("the installer stopped with code %d" % code)
    return code


def runs(job, say):
    try:
        r = subprocess.run(job["check"], stdin=subprocess.DEVNULL, capture_output=True, creationflags=NO_WINDOW, timeout=120, cwd=job.get("home") or None)
    except (OSError, subprocess.SubprocessError) as e:
        say("couldn't run it: %r" % e)
        return False
    if r.returncode != 0:
        say("it said: " + (r.stderr or r.stdout or b"").decode("utf-8", "replace")[-1500:])
    return r.returncode == 0


def put_back(job, log, say):
    if job.get("previous"):
        say("putting %s back" % job["from"])
        code = install(dict(job, cwd=job.get("previous_cwd") or job.get("home")), job["previous"], log, say)
        if code and job.get("previous_unpinned") not in (None, job["previous"]):
            install(dict(job, cwd=job.get("home")), job["previous_unpinned"], log, say)


# ---------------------------------------------------------------- starting
def start(job, say, splash=None):
    cmd = job.get("open") or job["serve"]
    say("starting: " + " ".join(cmd))
    flags = (0x00000200 | NO_WINDOW) if os.name == "nt" else 0
    env = {k: v for k, v in os.environ.items() if k not in ("RB_RESTART_FILE", "RB_PORT", "RB_WINDOW_PLACE")}
    if job.get("open") and splash is not None and splash.place:
        env["RB_WINDOW_PLACE"] = json.dumps(splash.place)  # the new window opens where the old one was (app/winwindow.py)
    if splash is not None:
        splash.let_window_forward()
        threading.Thread(target=splash.close, kwargs={"wait": 120}, daemon=True).start()  # once the new window is up
    try:
        with open(job["applog"], "ab") as out:
            return subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT, env=env, cwd=job.get("home") or None,
                             close_fds=True, creationflags=flags, start_new_session=os.name != "nt")
    except OSError as e:
        say("couldn't start it: %r" % e)
    return None


def end(proc):
    """End what start() started, and what that started (Mac, Linux; on Windows stop_all finds them by their folder)."""
    if proc is not None and os.name != "nt":
        import signal
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except OSError:
            pass
        try:
            proc.wait(10)
        except subprocess.SubprocessError:
            pass


def answers(job, limit, proc=None):
    t0 = time.time()
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    while time.time() - t0 < limit:
        try:
            with opener.open("http://127.0.0.1:%d/api/heartbeat" % job["port"], timeout=3) as r:
                if r.status == 200:
                    return True
        except OSError:
            pass
        if proc is not None and os.name != "nt" and proc.poll() is not None:
            return False  # it has stopped (on Windows this is the launcher of a window, which may end by itself)
        time.sleep(0.5)
    return False



# ---------------------------------------------------------------- Windows: a window of its own while the window is closed
SPLASH_TITLE = "research brain: updating"  # app/winwindow.py waits for this window before it closes its own
APP_TITLE = "research brain"
APP_ID = "ResearchBrain.App"  # app/winshell.py: research brain's taskbar identity
STEPS = ("Download", "Install", "Restart")


def _rgb(hexcolor):
    h = hexcolor.lstrip("#")
    return int(h[0:2], 16) | int(h[2:4], 16) << 8 | int(h[4:6], 16) << 16  # COLORREF: 0x00BBGGRR


def _dark():
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize") as k:
            return winreg.QueryValueEx(k, "AppsUseLightTheme")[0] == 0
    except (OSError, ImportError):
        return False


def window_place(job):
    """Where research brain's window is ({"x", "y", "w", "h", "max"}, screen pixels: app/winwindow.py keeps it in
    window.json while it's open), or None."""
    try:
        with open(job.get("window") or "", encoding="utf-8") as f:
            place = json.load(f).get("place")
        return place if isinstance(place, dict) and all(isinstance(place.get(k), int) for k in ("x", "y", "w", "h")) else None
    except (OSError, ValueError, AttributeError):
        return None


class Splash:
    """Windows: "Updating research brain to X", the three steps and what it's doing now, in research brain's own colors, at
    the place and size of its window, which has to close while its files are replaced. Up before that window closes
    (it waits for this one), gone once the new window is on the screen. Plain Win32 through ctypes: nothing here may
    come from the folder being replaced."""

    def __init__(self, job, say):
        self.job, self.say = job, say
        self.place = window_place(job)
        self.title = "Updating research brain to %s" % job["to"]
        self.at, self.text = 1, "Closing research brain…"
        self.hwnd = None
        self.up = threading.Event()
        self.gone = threading.Event()
        self.old_gone = False
        self.frame = 0

    @classmethod
    def open(cls, job, say):
        if os.name != "nt" or not job.get("open"):  # the Mac's window stays open; no window was open: nothing to stand in for
            return None
        try:
            sp = cls(job, say)
            threading.Thread(target=sp._run, daemon=True).start()
            if not sp.up.wait(5):
                say("the update's window didn't come up")
            return sp
        except Exception as e:  # noqa: BLE001  (the update goes on without it)
            say("no update window: %r" % e)
            return None

    # -- from the updater's thread
    def step(self, at, text):
        self.at, self.text = at, text
        self._post(0x8001)  # WM_APP + 1: draw again

    def watch(self, own):
        """stop_all, each look: once research brain's window has gone this one stops being on top of everything."""
        place = window_place(self.job)
        if place:
            self.place = place
        if not self.old_gone and not own:
            self.old_gone = True
            self._post(0x8002)  # WM_APP + 2: an ordinary window again

    def let_window_forward(self):
        try:
            import ctypes
            ctypes.windll.user32.AllowSetForegroundWindow(-1)  # ASFW_ANY: the new window may come to the front
        except Exception:  # noqa: BLE001
            pass

    def close(self, wait=0.0):
        """Close once a research brain window is on the screen (or after `wait` seconds)."""
        t0 = time.time()
        while time.time() - t0 < wait and not self.gone.is_set():
            if self._app_window():
                time.sleep(0.4)  # its first paint
                break
            time.sleep(0.2)
        self._post(0x0010)  # WM_CLOSE
        self.gone.wait(3)

    # -- the window's own thread
    def _post(self, msg):
        if self.hwnd:
            try:
                self.u.PostMessageW(self.hwnd, msg, 0, 0)
            except Exception:  # noqa: BLE001
                pass

    def _app_window(self):
        try:
            import ctypes
            h = ctypes.windll.user32.FindWindowW(None, APP_TITLE)
            return bool(h) and bool(ctypes.windll.user32.IsWindowVisible(h))
        except Exception:  # noqa: BLE001
            return False

    def _run(self):
        try:
            self._make()
        except Exception as e:  # noqa: BLE001
            self.say("the update's window: %r" % e)
            self.up.set()
            self.gone.set()

    def _make(self):
        import ctypes
        from ctypes import wintypes as w
        u = ctypes.WinDLL("user32", use_last_error=True)
        g = ctypes.WinDLL("gdi32")
        k = ctypes.WinDLL("kernel32")
        self.u = u
        LRESULT = ctypes.c_ssize_t
        WNDPROC = ctypes.WINFUNCTYPE(LRESULT, w.HWND, w.UINT, w.WPARAM, w.LPARAM)

        class WNDCLASSEXW(ctypes.Structure):
            _fields_ = [("cbSize", w.UINT), ("style", w.UINT), ("lpfnWndProc", WNDPROC), ("cbClsExtra", ctypes.c_int),
                        ("cbWndExtra", ctypes.c_int), ("hInstance", w.HINSTANCE), ("hIcon", w.HICON), ("hCursor", w.HANDLE),
                        ("hbrBackground", w.HBRUSH), ("lpszMenuName", w.LPCWSTR), ("lpszClassName", w.LPCWSTR), ("hIconSm", w.HICON)]

        class PAINTSTRUCT(ctypes.Structure):
            _fields_ = [("hdc", w.HDC), ("fErase", w.BOOL), ("rcPaint", w.RECT), ("fRestore", w.BOOL), ("fIncUpdate", w.BOOL),
                        ("rgbReserved", ctypes.c_byte * 32)]

        class MONITORINFO(ctypes.Structure):
            _fields_ = [("cbSize", w.DWORD), ("rcMonitor", w.RECT), ("rcWork", w.RECT), ("dwFlags", w.DWORD)]

        u.DefWindowProcW.argtypes = [w.HWND, w.UINT, w.WPARAM, w.LPARAM]
        u.DefWindowProcW.restype = LRESULT
        u.CreateWindowExW.argtypes = [w.DWORD, w.LPCWSTR, w.LPCWSTR, w.DWORD, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                      w.HWND, w.HMENU, w.HINSTANCE, w.LPVOID]
        u.CreateWindowExW.restype = w.HWND
        u.RegisterClassExW.argtypes = [ctypes.POINTER(WNDCLASSEXW)]
        u.RegisterClassExW.restype = w.ATOM
        u.PostMessageW.argtypes = [w.HWND, w.UINT, w.WPARAM, w.LPARAM]
        u.SetWindowPos.argtypes = [w.HWND, w.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, w.UINT]
        u.BeginPaint.argtypes = [w.HWND, ctypes.POINTER(PAINTSTRUCT)]
        u.BeginPaint.restype = w.HDC
        u.EndPaint.argtypes = [w.HWND, ctypes.POINTER(PAINTSTRUCT)]
        u.GetClientRect.argtypes = [w.HWND, ctypes.POINTER(w.RECT)]
        u.FillRect.argtypes = [w.HDC, ctypes.POINTER(w.RECT), w.HBRUSH]
        u.DrawTextW.argtypes = [w.HDC, w.LPCWSTR, ctypes.c_int, ctypes.POINTER(w.RECT), w.UINT]
        u.InvalidateRect.argtypes = [w.HWND, w.LPVOID, w.BOOL]
        u.SetTimer.argtypes = [w.HWND, ctypes.c_size_t, w.UINT, w.LPVOID]
        u.SetTimer.restype = ctypes.c_size_t
        u.KillTimer.argtypes = [w.HWND, ctypes.c_size_t]
        u.LoadCursorW.argtypes = [w.HINSTANCE, w.LPVOID]
        u.LoadCursorW.restype = w.HANDLE
        u.LoadImageW.argtypes = [w.HINSTANCE, w.LPCWSTR, w.UINT, ctypes.c_int, ctypes.c_int, w.UINT]
        u.LoadImageW.restype = w.HANDLE
        u.MonitorFromPoint.argtypes = [w.POINT, w.DWORD]
        u.MonitorFromPoint.restype = w.HMONITOR
        u.MonitorFromRect.argtypes = [ctypes.POINTER(w.RECT), w.DWORD]
        u.MonitorFromRect.restype = w.HMONITOR
        u.GetMonitorInfoW.argtypes = [w.HMONITOR, ctypes.POINTER(MONITORINFO)]
        u.GetMessageW.argtypes = [ctypes.POINTER(w.MSG), w.HWND, w.UINT, w.UINT]
        u.TranslateMessage.argtypes = [ctypes.POINTER(w.MSG)]
        u.DispatchMessageW.argtypes = [ctypes.POINTER(w.MSG)]
        u.DispatchMessageW.restype = LRESULT
        u.DestroyWindow.argtypes = [w.HWND]
        u.ShowWindow.argtypes = [w.HWND, ctypes.c_int]
        u.UpdateWindow.argtypes = [w.HWND]
        u.GetDC.argtypes = [w.HWND]
        u.GetDC.restype = w.HDC
        u.ReleaseDC.argtypes = [w.HWND, w.HDC]
        g.CreateSolidBrush.argtypes = [w.COLORREF]
        g.CreateSolidBrush.restype = w.HBRUSH
        g.CreateFontW.argtypes = [ctypes.c_int] * 5 + [w.DWORD] * 8 + [w.LPCWSTR]
        g.CreateFontW.restype = w.HFONT
        g.SelectObject.argtypes = [w.HDC, w.HGDIOBJ]
        g.SelectObject.restype = w.HGDIOBJ
        g.DeleteObject.argtypes = [w.HGDIOBJ]
        g.DeleteDC.argtypes = [w.HDC]
        g.SetBkMode.argtypes = [w.HDC, ctypes.c_int]
        g.CreatePen.argtypes = [ctypes.c_int, ctypes.c_int, w.COLORREF]
        g.CreatePen.restype = w.HPEN
        g.Ellipse.argtypes = [w.HDC, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int]
        g.SetTextColor.argtypes = [w.HDC, w.COLORREF]
        g.GetDeviceCaps.argtypes = [w.HDC, ctypes.c_int]
        g.CreateCompatibleDC.argtypes = [w.HDC]
        g.CreateCompatibleDC.restype = w.HDC
        g.CreateCompatibleBitmap.argtypes = [w.HDC, ctypes.c_int, ctypes.c_int]
        g.CreateCompatibleBitmap.restype = w.HBITMAP
        g.BitBlt.argtypes = [w.HDC, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, w.HDC, ctypes.c_int, ctypes.c_int, w.DWORD]
        k.GetModuleHandleW.argtypes = [w.LPCWSTR]
        k.GetModuleHandleW.restype = w.HMODULE
        try:
            u.SetProcessDPIAware()  # the same pixels as research brain's window (pywebview), whose place this takes
        except Exception:  # noqa: BLE001
            pass
        try:  # research brain's taskbar button (app/winshell.py APP_ID): its icon, in its place, not Python's
            ctypes.WinDLL("shell32").SetCurrentProcessExplicitAppUserModelID(w.LPCWSTR(APP_ID))
        except Exception:  # noqa: BLE001
            pass

        dark = _dark()
        c = {"ground": "#121518", "ink": "#E5E6E1", "ink2": "#969CA0", "ink3": "#5B6267", "rule": "#2A2F34", "moss": "#86B48A"} if dark else \
            {"ground": "#EEEFEB", "ink": "#15181B", "ink2": "#61676C", "ink3": "#9A9EA0", "rule": "#D5D7D1", "moss": "#4F7A55"}
        brush = {n: g.CreateSolidBrush(_rgb(v)) for n, v in c.items()}
        screen = u.GetDC(None)
        scale = (g.GetDeviceCaps(screen, 90) or 96) / 96.0  # LOGPIXELSY
        u.ReleaseDC(None, screen)

        def font(px, weight=400, italic=0, face="Segoe UI"):
            return g.CreateFontW(-int(round(px * scale)), 0, 0, 0, weight, italic, 0, 0, 1, 0, 0, 5, 0, face)  # CLEARTYPE_QUALITY
        fonts = {"title": font(20, 500, 1, "Georgia"), "steps": font(12.5, 600), "text": font(13.5)}

        place = self.place
        if place:
            x, y, cw, ch = place["x"], place["y"], place["w"], place["h"]
            mi = MONITORINFO()
            mi.cbSize = ctypes.sizeof(mi)
            mon = u.MonitorFromRect(ctypes.byref(w.RECT(x, y, x + cw, y + ch)), 0)
            if not mon:
                place = None
            elif place.get("max") and u.GetMonitorInfoW(mon, ctypes.byref(mi)):
                r = mi.rcWork
                x, y, cw, ch = r.left, r.top, r.right - r.left, r.bottom - r.top
        if not place:
            mi = MONITORINFO()
            mi.cbSize = ctypes.sizeof(mi)
            mon = u.MonitorFromPoint(w.POINT(0, 0), 1)  # the main screen
            u.GetMonitorInfoW(mon, ctypes.byref(mi))
            r = mi.rcWork
            cw, ch = min(int(1400 * scale), r.right - r.left - 40), min(int(900 * scale), r.bottom - r.top - 40)
            x, y = r.left + (r.right - r.left - cw) // 2, r.top + (r.bottom - r.top - ch) // 2

        def paint(hwnd):
            ps = PAINTSTRUCT()
            hdc = u.BeginPaint(hwnd, ctypes.byref(ps))
            rc = w.RECT()
            u.GetClientRect(hwnd, ctypes.byref(rc))
            W, H = rc.right, rc.bottom
            mem = g.CreateCompatibleDC(hdc)  # drawn off screen, then copied: no flicker as the bar moves
            bmp = g.CreateCompatibleBitmap(hdc, W, H)
            old_bmp = g.SelectObject(mem, bmp)
            u.FillRect(mem, ctypes.byref(rc), brush["ground"])
            g.SetBkMode(mem, 1)  # TRANSPARENT
            mid = H // 2
            S = lambda v: int(round(v * scale))  # noqa: E731

            def text(s, fnt, color, top, bottom, left=0, right=None):
                g.SelectObject(mem, fonts[fnt])
                g.SetTextColor(mem, _rgb(c[color]))
                box = w.RECT(left, top, W if right is None else right, bottom)
                u.DrawTextW(mem, s, -1, ctypes.byref(box), 0x1 | 0x4 | 0x20 | 0x8000)  # CENTER|VCENTER|SINGLELINE|END_ELLIPSIS
            text(self.title, "title", "ink", mid - S(62), mid - S(30), S(16), W - S(16))
            # the steps, as the page draws them (static/updates.js): done filled, the one under way ringed, the rest hollow
            sw = S(104)
            x0 = W // 2 - (sw * len(STEPS)) // 2
            for i, name in enumerate(STEPS):
                cx = x0 + i * sw
                l, t, r, b = cx + S(9), mid - S(14), cx + S(19), mid - S(4)
                color = "ink2" if i < self.at else ("ink" if i == self.at else "ink3")
                pen = g.CreatePen(0, max(1, S(1.5)), _rgb(c["moss" if i <= self.at else "ink3"]))
                old_pen = g.SelectObject(mem, pen)
                g.SelectObject(mem, brush["moss" if i < self.at else "ground"])
                g.Ellipse(mem, l, t, r, b)
                if i == self.at:
                    g.SelectObject(mem, brush["moss"])
                    g.Ellipse(mem, l + S(3), t + S(3), r - S(3), b - S(3))
                g.SelectObject(mem, old_pen)
                g.DeleteObject(pen)
                text(name, "steps", color, mid - S(20), mid + S(2), cx + S(22), cx + sw)
            text(self.text, "text", "ink2", mid + S(10), mid + S(34), S(16), W - S(16))
            # a bar that keeps moving: it's working, not stuck
            bw, bh, bx, by = S(180), max(2, S(3)), W // 2 - S(90), mid + S(48)
            u.FillRect(mem, ctypes.byref(w.RECT(bx, by, bx + bw, by + bh)), brush["rule"])
            seg = S(54)
            pos = (self.frame * S(4)) % (bw + seg) - seg
            a, b = max(bx, bx + pos), min(bx + bw, bx + pos + seg)
            if b > a:
                u.FillRect(mem, ctypes.byref(w.RECT(a, by, b, by + bh)), brush["moss"])
            g.BitBlt(hdc, 0, 0, W, H, mem, 0, 0, 0x00CC0020)  # SRCCOPY
            g.SelectObject(mem, old_bmp)
            g.DeleteObject(bmp)
            g.DeleteDC(mem)
            u.EndPaint(hwnd, ctypes.byref(ps))

        def proc(hwnd, msg, wp, lp):
            try:
                if msg == 0x000F:  # WM_PAINT
                    paint(hwnd)
                    return 0
                if msg == 0x0014:  # WM_ERASEBKGND: all of it is painted in WM_PAINT
                    return 1
                if msg == 0x0113:  # WM_TIMER
                    self.frame += 1
                    u.InvalidateRect(hwnd, None, False)
                    return 0
                if msg == 0x8001:  # WM_APP + 1: a new step
                    u.InvalidateRect(hwnd, None, False)
                    return 0
                if msg == 0x8002:  # WM_APP + 2: research brain's window has gone: an ordinary window from now on
                    u.SetWindowPos(hwnd, w.HWND(-2), 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0010)  # HWND_NOTOPMOST; NOSIZE|NOMOVE|NOACTIVATE
                    return 0
                if msg == 0x0084:  # WM_NCHITTEST: it can be moved by its top, like the window it stands in for
                    r = u.DefWindowProcW(hwnd, msg, wp, lp)
                    return 2 if r == 1 else r  # HTCLIENT -> HTCAPTION
                if msg == 0x0002:  # WM_DESTROY
                    u.KillTimer(hwnd, 1)
                    u.PostQuitMessage(0)
                    return 0
            except Exception:  # noqa: BLE001  (never let a drawing problem stop the update)
                pass
            return u.DefWindowProcW(hwnd, msg, wp, lp)

        self._proc = WNDPROC(proc)  # kept referenced: Windows calls it
        hinst = k.GetModuleHandleW(None)
        icon = None
        ico = self.job.get("icon")
        if ico and os.path.isfile(ico):
            icon = u.LoadImageW(None, ico, 1, 0, 0, 0x10 | 0x40)  # IMAGE_ICON, LR_LOADFROMFILE|LR_DEFAULTSIZE
        wc = WNDCLASSEXW()
        wc.cbSize = ctypes.sizeof(WNDCLASSEXW)
        wc.style = 0x0002 | 0x0001 | 0x00020000  # CS_HREDRAW|CS_VREDRAW|CS_DROPSHADOW
        wc.lpfnWndProc = self._proc
        wc.hInstance = hinst
        wc.hIcon = icon
        wc.hIconSm = icon
        wc.hCursor = u.LoadCursorW(None, ctypes.c_void_p(32514))  # IDC_APPSTARTING: busy, but you can still click elsewhere
        wc.hbrBackground = brush["ground"]
        wc.lpszClassName = "ResearchBrainUpdate"
        if not u.RegisterClassExW(ctypes.byref(wc)):
            raise OSError("RegisterClassExW: %d" % ctypes.get_last_error())
        hwnd = u.CreateWindowExW(0x00040000 | 0x00000008, wc.lpszClassName, SPLASH_TITLE,  # WS_EX_APPWINDOW|WS_EX_TOPMOST
                                 0x80000000 | 0x00080000 | 0x00020000,  # WS_POPUP|WS_SYSMENU|WS_MINIMIZEBOX: its own taskbar button
                                 x, y, cw, ch, None, None, hinst, None)
        if not hwnd:
            raise OSError("CreateWindowExW: %d" % ctypes.get_last_error())
        self.hwnd = hwnd
        try:  # Windows 11: rounded corners, like research brain's window
            pref = ctypes.c_int(2)  # DWMWCP_ROUND
            ctypes.WinDLL("dwmapi").DwmSetWindowAttribute(w.HWND(hwnd), 33, ctypes.byref(pref), 4)
        except Exception:  # noqa: BLE001
            pass
        u.ShowWindow(hwnd, 4)  # SW_SHOWNOACTIVATE
        u.UpdateWindow(hwnd)
        u.SetTimer(hwnd, 1, 40, None)
        self.say("update window up at %s" % ([x, y, cw, ch],))
        self.up.set()
        msg = w.MSG()
        while u.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            u.TranslateMessage(ctypes.byref(msg))
            u.DispatchMessageW(ctypes.byref(msg))
        self.hwnd = None
        for b in brush.values():
            g.DeleteObject(b)
        for f in fonts.values():
            g.DeleteObject(f)
        self.gone.set()


if __name__ == "__main__":
    main(sys.argv[1])
