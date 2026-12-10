"""Updating the installed app on a real Windows machine, from its own Update button, and opening it whatever state an
update was left in. Run after research brain is installed (see tests/windows_installed.py, whose helpers this uses).

    python tests/windows_update.py real            the installed version updates to the newest release on GitHub
    python tests/windows_update.py local FOLDER    through made-up releases (tests/fake_releases.py): one that can't be
                                                   installed, one that doesn't start, killed half way, files in use
"""
from __future__ import annotations

import datetime as dt
import json
import os
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import windows_installed as W  # noqa: E402
from windows_installed import DATA, SHOTS, Parts, api, check, failed, log_tail, open_app, processes, pdf, upload  # noqa: E402

UPD = DATA / "update"


def version() -> str:
    return api("GET", "/api/update", timeout=20)["current"]


def mine() -> list[dict]:
    return [p for p in processes() if "research_brain" in (p.get("CommandLine") or "") or "research-brain" in (p.get("CommandLine") or "")]


def dump(tag: str) -> None:
    out = SHOTS / f"{tag}.txt"
    parts = [f"{f.name}:\n{f.read_text(encoding='utf-8', errors='replace')[-6000:]}" for f in sorted(UPD.glob("*")) if f.is_file() and f.suffix in (".log", ".json", ".cmd", "") and f.stat().st_size < 400_000]
    parts.append("app.log:\n" + log_tail(60))
    wl = DATA / "window.log"
    parts.append("window.log:\n" + (wl.read_text(encoding="utf-8", errors="replace")[-3000:] if wl.exists() else "(none)"))
    parts.append("processes:\n" + json.dumps(mine(), indent=1, ensure_ascii=False))
    out.write_text("\n\n".join(parts), encoding="utf-8")
    print(f"----- {tag}\n" + "\n\n".join(parts) + "\n-----", flush=True)


def hwnd() -> int:
    """research brain's own window (run by Python), not a browser's app window that has the same title."""
    import ctypes
    from ctypes import wintypes
    u, k = ctypes.windll.user32, ctypes.windll.kernel32
    k.OpenProcess.restype = ctypes.c_void_p
    found = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def each(h, _):
        buf = ctypes.create_unicode_buffer(64)
        if u.IsWindowVisible(h) and u.GetWindowTextW(h, buf, 64) and buf.value == "research brain":
            pid = wintypes.DWORD()
            u.GetWindowThreadProcessId(h, ctypes.byref(pid))
            ph = k.OpenProcess(0x1000, False, pid.value)
            name, n = ctypes.create_unicode_buffer(1024), wintypes.DWORD(1024)
            if ph and k.QueryFullProcessImageNameW(ctypes.c_void_p(ph), 0, name, ctypes.byref(n)) and "python" in name.value.lower():
                found.append(h)
            if ph:
                k.CloseHandle(ctypes.c_void_p(ph))
        return True
    u.EnumWindows(each, 0)
    return found[0] if found else 0


SPLASH_TITLE = "research brain: updating"  # app/update_run.py's own window while the window is closed


def splash() -> int:
    import ctypes
    u = ctypes.windll.user32
    h = u.FindWindowW(None, SPLASH_TITLE)
    return h if h and u.IsWindowVisible(h) else 0


def rect(h: int) -> tuple:
    import ctypes
    from ctypes import wintypes
    r = wintypes.RECT()
    ctypes.windll.user32.GetWindowRect(wintypes.HWND(h), ctypes.byref(r))
    return (r.left, r.top, r.right - r.left, r.bottom - r.top)


class Watch:
    """What's on the screen through an update, ten times a second: research brain's window, the update's own window in
    its place, or neither (the window had vanished with nothing said: what looked like a crash)."""

    def __init__(self):
        import threading
        self.seen: list = []
        self.stop = threading.Event()
        self.th = threading.Thread(target=self.run, daemon=True)

    def run(self):
        while not self.stop.is_set():
            try:
                self.seen.append((time.monotonic(), bool(hwnd()), bool(splash())))
            except Exception:  # noqa: BLE001
                pass
            time.sleep(0.1)

    def __enter__(self):
        self.th.start()
        return self

    def __exit__(self, *a):
        self.stop.set()
        self.th.join(5)

    def gaps(self) -> list[float]:
        """Every stretch with neither window, in seconds."""
        out, since = [], None
        for t, app, sp in self.seen:
            if not app and not sp:
                since = since or t
            elif since:
                out.append(t - since)
                since = None
        if since:
            out.append(self.seen[-1][0] - since)
        return out


def wait_window(limit=60) -> int:
    t0 = time.time()
    while time.time() - t0 < limit:
        if hwnd():
            return hwnd()
        time.sleep(1)
    raise AssertionError("no window")


def update(limit=300) -> str:
    """Press Update (what the button sends) and wait for the new version to answer."""
    before = version()
    r = api("POST", "/api/update/install", {}, timeout=120)
    t0, down, seen = time.time(), None, []
    while time.time() - t0 < limit:
        try:
            s = api("GET", "/api/update", timeout=4)
            if s["current"] != before and not s["installing"]:
                return f"{before} -> {s['current']} in {time.time() - t0:.0f} s (away {time.time() - (down or t0):.0f} s)"
            if down and not s["installing"]:
                raise AssertionError(f"it came back as {s['current']}: {s.get('result')}")
        except (OSError, AssertionError) as e:
            if "came back" in str(e):
                raise
            down = down or time.time()
        n = sorted({f"{p['Name']}:{p['ProcessId']}" for p in mine()})
        if n != (seen[-1][1] if seen else None):
            seen.append((round(time.time() - t0), n))
        time.sleep(1)
    raise AssertionError(f"not back after {limit} s; asked for {r}; processes over time: {seen[-8:]}")


def start_fresh():
    """As after switching the computer on: nothing of it running."""
    subprocess.run(["powershell", "-NoProfile", "-Command",
                    "Get-CimInstance Win32_Process | ? { ($_.CommandLine -match 'research_brain|research-brain|run-update') -and $_.ProcessId -ne $PID -and $_.CommandLine -notmatch 'windows_update|windows_speed' } | % { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }"],
                   capture_output=True)
    time.sleep(3)


def run_console_python() -> str:
    """The installed app's own python.exe (uv's launcher in the folder an update replaces)."""
    d = Path(os.environ.get("UV_TOOL_DIR") or Path(os.environ["APPDATA"]) / "uv" / "tools") / "research-brain" / "Scripts"
    real = Path(os.environ["RB_REAL_APPDATA"]) / "uv" / "tools" / "research-brain" / "Scripts" if os.environ.get("RB_REAL_APPDATA") else d
    for x in (d, real):
        if (x / "python.exe").exists():
            return str(x / "python.exe")
    raise AssertionError(f"no python.exe in {d}")


def offer(folder: str | None) -> None:
    """The release the app sees (it reads the folder each time it asks)."""
    (DATA).mkdir(parents=True, exist_ok=True)
    f = DATA / "settings.json"
    got = json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}
    got["update_source"] = folder
    if folder is None:
        got.pop("update_source")
    f.write_text(json.dumps(got), encoding="utf-8")
    (DATA / "update-check.json").unlink(missing_ok=True)


def opened() -> str:
    start_fresh()
    t = open_app(updates=True)
    wait_window()
    return t


def result() -> dict:
    return api("GET", "/api/update", timeout=20)["result"]


def shown(upd: Path | None = None) -> dict | None:
    """The last result the page showed and acknowledged, read from the file (the app keeps it there)."""
    try:
        return json.loads(((upd or UPD) / "last-result.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def put_back(upd: Path, to: str, first: str, current) -> dict:
    """Where an update to `to` that had to be undone stands, read from the update folder `upd` and from the server
    (current() gives the version that answers, or raises). "back" is true once the updater has said how it went and has
    finished, and `first` answers again; the other entries say which part is missing, for the message of a failure.

    The updater writes exit-code before it starts the old version again, and "done" in update.log once that answers.
    The reopened page then shows the result and acknowledges it, which removes exit-code and leaves last-result.json.
    That can be before or after "done" and before anybody looks, so either file counts: waiting for exit-code alone
    passed only when a look fell between "done" and the page's acknowledgement (tests/test_updates.py)."""
    st: dict = {"exit-code": None, "acknowledged": (shown(upd) or {}).get("to"), "marker": (upd / "updating.json").exists()}
    try:
        st["exit-code"] = (upd / "exit-code").read_text(encoding="utf-8").strip()
    except OSError:
        pass
    try:
        st["done"] = "done" in (upd / "update.log").read_text(encoding="utf-8", errors="replace")
    except OSError:
        st["done"] = False
    try:
        st["answers"] = current()
    except (OSError, AssertionError) as e:
        st["answers"] = f"nothing ({type(e).__name__}: {str(e)[:120]})"
    said = st["exit-code"] is not None or st["acknowledged"] == to
    st["back"] = bool(said and not st["marker"] and st["done"] and st["answers"] == first)
    return st


def real() -> None:
    """The installed version updates itself to the newest release on GitHub."""
    want = []

    @check("opens while a newer release is out")
    def _():
        t = open_app(updates=True)
        wait_window()
        s = api("GET", "/api/update?force=true", timeout=30)
        assert s["newer"], s
        want.append(s["latest"])
        for i in range(3):
            upload(f"u{i}.pdf", pdf(f"A paper from before the update number {i}", [f"marker before{i}"]))
        return f"{t}; {s['current']}, newer {s['latest']}, can install {s['can_install']} {s['reason']}"

    @check("closes and opens again with the newer release known")
    def _():
        t = opened()
        time.sleep(8)  # the page asks about updates 4 s after it opens
        assert hwnd(), "the window went away"
        return t

    @check("updates")
    def _():
        r = update()
        assert version() == want[0]
        return r

    @check("opens after it, with the library as it was")
    def _():
        t = opened()
        assert version() == want[0] and len(api("GET", "/api/graph")["nodes"]) == 3
        return t
    dump("after-real")


def local(root: Path) -> None:
    """root holds made-up releases: good (9.9.9), good2 (9.9.12), cant (9.9.10, needs a package that doesn't exist),
    dies (9.9.11, installs but its server doesn't start), and this version's own wheel in own/.

    The order: the first check (it opens the app and adds the papers the others count), then the eight checks that
    leave this version installed, those that failed most in the latest runs first (Parts: tests/failure_history.json),
    then the two updates, which change the version and so stay last, in their order."""
    first: list = []
    part = Parts("windows_update.py")

    @check("opens while a newer release is out")
    def _():
        offer(str(root / "good"))
        t = open_app(updates=True)
        wait_window()
        s = api("GET", "/api/update?force=true", timeout=30)
        assert s["newer"] and s["latest"] == "9.9.9" and s["can_install"], s
        first.append(s["current"])
        for i in range(3):
            upload(f"u{i}.pdf", pdf(f"A paper from before the update number {i}", [f"marker before{i}"]))
        return t

    @part.check("opens as quickly when the update source can't be reached (no internet, a firewall)")
    def _():
        offer("https://10.255.255.1/latest.json")  # nobody answers there
        t = opened()
        time.sleep(8)
        assert hwnd() and api("GET", "/api/status", timeout=5)
        return t

    @part.check("a release that can't be installed here: refused with a reason, and nothing was stopped")
    def _():
        offer(str(root / "cant"))
        opened()
        pid = {p["ProcessId"] for p in mine()}
        try:
            api("POST", "/api/update/install", {}, timeout=300)
        except AssertionError as e:
            assert "can't be installed on this computer" in str(e), e
        else:
            raise AssertionError("it was let through")
        assert version() == first[0] and hwnd() and pid & {p["ProcessId"] for p in mine()}
        assert not (UPD / "updating.json").exists()

    @part.check("a release whose server doesn't start: this version is put back, and opens", then=lambda: dump("after-dies"))
    def _():
        import shutil
        UPD.mkdir(parents=True, exist_ok=True)
        for w in (root / "own").glob("*.whl"):
            shutil.copy(w, UPD)
        offer(str(root / "dies"))
        opened()
        api("POST", "/api/update/install", {}, timeout=300)
        t0 = time.time()
        r, st, states = None, {}, []
        while time.time() - t0 < 400:
            st = put_back(UPD, "9.9.11", first[0], version)
            if not states or {**states[-1][1], "answers": 0} != {**st, "answers": 0}:
                states.append((round(time.time() - t0), st))  # each change, for the message below
            if st["back"]:
                try:
                    r = result()  # now, before the page acknowledges it (None once it has)
                except (OSError, AssertionError):
                    pass
                break
            time.sleep(2)
        else:
            raise AssertionError(f"not back after 400 s. Seconds and what was found, at each change: {states[-6:]}; at the end: {st}")
        wait_window(90)
        r = r or result() or api("GET", "/api/update", timeout=20).get("shown_result")  # shown and acknowledged by now
        assert r and not r["ok"] and r.get("to") == "9.9.11", r
        return f"{time.time() - t0:.0f} s"

    # this one and the three after it each start and end with a known good install of this version (whole), so they
    # stand alone, in any order
    @part.check("an update killed before it got anywhere (switched off, antivirus): opens at once, on this version")
    def _():
        whole(root, first[0])
        try:
            offer(str(root / "good"))
            st = held("start")  # the updater has started and touched nothing yet: ended there, not by the clock
            t0 = time.time()
            power_cut(st)
            assert (UPD / "updating.json").exists(), "the update finished before it could be killed"
            how = next_sign_in()
            t = open_app(timeout=60, updates=True)
            wait_window()
            time.sleep(8)
            assert hwnd(), "the window closed itself"
            assert version() == first[0], version()
            return f"{t}, version {version()}, {time.time() - t0:.0f} s in all; {how}; it says: {interrupted()}"
        finally:
            whole(root, first[0])

    @part.check("the power goes in the middle of the install: the version from before is back at the next sign-in, and opens")
    def _():
        whole(root, first[0])
        try:
            offer(str(root / "good"))
            st = held("kept")  # the installed version is set aside and nothing is in its place: as far from whole as it gets
            t0 = time.time()
            power_cut(st)
            job = json.loads((UPD / "job.json").read_text(encoding="utf-8"))
            assert Path(job["keep"]).is_dir(), f"the installed version was not set aside: {log_end()}"
            assert not Path(job["folder"]).exists(), "something is installed in its place: this is not the middle of an install"
            how = next_sign_in()
            t = open_app(timeout=120, updates=True)
            wait_window()
            assert version() == first[0], version()
            assert not Path(job["keep"]).exists(), "the set-aside copy was left behind"
            return f"{how}; opened in {t}, {time.time() - t0:.0f} s in all; it says: {interrupted()}"
        finally:
            whole(root, first[0])

    @part.check("the power goes after the install, before the new version has answered: back on the version from before, and opens")
    def _():
        whole(root, first[0])
        try:
            offer(str(root / "good"))
            st = held("installed")
            t0 = time.time()
            power_cut(st)
            job = json.loads((UPD / "job.json").read_text(encoding="utf-8"))
            assert Path(job["keep"]).is_dir(), f"the installed version was not set aside: {log_end()}"
            how = next_sign_in()
            t = open_app(timeout=120, updates=True)
            wait_window()
            assert version() == first[0], version()
            assert not Path(job["keep"]).exists(), "the set-aside copy was left behind"
            return f"{how}; opened in {t}, {time.time() - t0:.0f} s in all; it says: {interrupted()}"
        finally:
            whole(root, first[0])

    @part.check("only the installer is ended half way (an antivirus): the version from before comes back by itself, with its window")
    def _():
        whole(root, first[0])
        try:
            offer(str(root / "good"))
            st = held("installing")  # the installed version is set aside and the installer has just been started
            t0 = time.time()
            end_process(st["pid"])  # the updating process alone: its guard lives, and ends the installer
            while time.time() - t0 < 300:
                try:
                    if version() == first[0]:
                        break
                except (OSError, AssertionError):
                    pass
                time.sleep(1)
            else:
                raise AssertionError(f"it didn't come back: {log_end()}")
            wait_window(90)
            return f"back in {time.time() - t0:.0f} s; it says: {interrupted()}"
        finally:
            whole(root, first[0])

    @part.check("a leftover marker from an older version's dead update: opens at once")
    def _():
        start_fresh()
        now = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
        for extra in ({}, {"pid": 4, "starting": True}):  # none; and a number another program has now
            (UPD / "updating.json").write_text(json.dumps({"from": "1.0.60", "to": "99.0.0", "started": now, **extra}), encoding="utf-8")
            t = open_app(timeout=60, updates=True)
            wait_window()
            time.sleep(6)
            assert hwnd(), "the window closed itself"
            start_fresh()
        (UPD / "updating.json").unlink(missing_ok=True)
        (UPD / "pending.json").unlink(missing_ok=True)
        return t

    part.run()
    seen: dict = {}

    @check("updates with its window open and one of its programs left running (an AI's tools server)")
    def _():
        offer(str(root / "good"))
        opened()
        import ctypes
        ctypes.windll.user32.SetWindowPos(hwnd(), None, 37, 23, 1180, 760, 0x0004 | 0x0010)  # somewhere of its own
        time.sleep(1.5)  # the window notes where it is every second (window.json)
        seen["before"] = rect(hwnd())
        holder = subprocess.Popen([run_console_python(), "-c", "import numpy, lxml.etree, time; time.sleep(900)"])
        time.sleep(3)
        with Watch() as watch:
            r = update()
            wait_window(90)
            time.sleep(1)
        seen["watch"] = watch
        assert version() == "9.9.9"
        assert holder.poll() is not None, "it was left running from the replaced folder"
        log = (UPD / "update.log").read_text(encoding="utf-8", errors="replace")
        assert "still running after 25 s" not in log, "it waited the full 25 s for a program that doesn't stop by itself"
        return r

    @check("the window never vanished with nothing said: the update's own window stood in its place, then the new one")
    def _():
        watch = seen["watch"]
        assert any(sp for _, _, sp in watch.seen), "the update's own window never came up"
        gaps = watch.gaps()
        assert not gaps or max(gaps) < 1.0, f"no window at all for {max(gaps):.1f} s (gaps {[round(g, 1) for g in gaps]})"
        assert not splash(), "the update's window was left on the screen"
        return f"{len(watch.seen)} looks, longest gap {max(gaps or [0]):.2f} s"

    @check("its window comes back by itself, where it was and as big, with the library as it was")
    def _():
        wait_window(90)
        time.sleep(6)
        assert hwnd()
        after = rect(hwnd())
        assert all(abs(a - b) <= 2 for a, b in zip(after, seen["before"])), f"{seen['before']} before, {after} after"
        assert len(api("GET", "/api/graph")["nodes"]) == 3
        W.window_picture(hwnd()).save(SHOTS / "after-update.png")

    @check("it says it was updated, and the update left nothing behind")
    def _():
        left = [p for p in mine() if "update_run" in (p.get("CommandLine") or "") or "run-update" in (p.get("CommandLine") or "")]
        time.sleep(5)
        assert not (UPD / "updating.json").exists()
        left = [p for p in processes() if "update_run" in (p.get("CommandLine") or "")]
        assert not left, left
        log = (UPD / "update.log").read_text(encoding="utf-8", errors="replace")
        assert "done (0)" in log, log[-800:]
    dump("after-update")

    @check("updates again without a window (in the browser): the server comes back")
    def _():
        offer(str(root / "good2"))
        os.environ["RB_APP_WINDOW"] = "browser"
        try:
            start_fresh()
            open_app(updates=True)
            assert not hwnd()
            r = update()
            assert version() == "9.9.12"
        finally:
            os.environ.pop("RB_APP_WINDOW")
        return r

    @check("opens from the Start menu after all that, with the library as it was")
    def _():
        t = opened()
        assert version() == "9.9.12" and len(api("GET", "/api/graph")["nodes"]) == 3
        return t


def stage_now() -> dict:
    """How far the running update has got (update/stage.json: app/update_run.py)."""
    try:
        return json.loads((UPD / "stage.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def log_end() -> str:
    try:
        return (UPD / "update.log").read_text(encoding="utf-8", errors="replace")[-1200:]
    except OSError:
        return "(no update.log)"


def held(stage: str) -> dict:
    """Open research brain and press Update, with the updater told to wait at `stage` (the file update/hold, read once:
    app/updates.py), and wait until it is there. The update is then ended at a known point, not by the clock (a kill
    that depended on arriving within three seconds landed in the middle of the install on a busy machine)."""
    opened()
    UPD.mkdir(parents=True, exist_ok=True)
    (UPD / "hold").write_text(stage, encoding="utf-8")
    api("POST", "/api/update/install", {}, timeout=300)
    t0, st = time.time(), {}
    while time.time() - t0 < 300:
        st = stage_now()
        if st.get("stage") == stage:
            return st
        time.sleep(0.1)
    raise AssertionError(f"the update never got to '{stage}' (it is at {st}): {log_end()}")


def end_process(pid) -> None:
    import ctypes
    k = ctypes.windll.kernel32
    k.OpenProcess.restype = ctypes.c_void_p
    h = k.OpenProcess(0x0001, False, int(pid or 0))
    if h:
        k.TerminateProcess(ctypes.c_void_p(h), 1)
        k.CloseHandle(ctypes.c_void_p(h))


def power_cut(st: dict) -> None:
    """Everything of the update and of research brain ends at once, as when the power goes: no handler runs. The guard
    first, so that it is not it that mends things here."""
    for p in (st.get("guard"), st.get("installer"), st.get("pid")):
        if p:
            end_process(p)
    start_fresh()


def next_sign_in() -> str:
    """What Windows does at the next sign-in after that: it runs the RunOnce entry the update left (and forgets it)."""
    import winreg
    line = None
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\RunOnce", 0, winreg.KEY_READ | winreg.KEY_SET_VALUE) as k:
            line = winreg.QueryValueEx(k, "ResearchBrainFinishUpdate")[0]
            winreg.DeleteValue(k, "ResearchBrainFinishUpdate")
    except OSError:
        pass
    argv = json.loads((UPD / "recover.json").read_text(encoding="utf-8"))["argv"]
    t0 = time.time()
    r = subprocess.run(line or argv, capture_output=True, timeout=600)
    assert r.returncode in (0, 94), f"the step for the next sign-in stopped with {r.returncode}: {log_end()}"
    how = "Windows' own entry for the next sign-in" if line else "the step run by hand (this folder's path is too long for Windows' entry)"
    return f"{how}, {time.time() - t0:.0f} s"


def interrupted() -> str:
    """The app says the update was interrupted and which version it put back (shown by the page, or about to be)."""
    t0, r = time.time(), {}
    while time.time() - t0 < 40:
        s = api("GET", "/api/update", timeout=20)
        r = s.get("result") or s.get("shown_result") or {}
        if r.get("to") == "9.9.9" and "interrupted" in (r.get("error") or ""):
            api("POST", "/api/update/ack", {})  # as Dismiss in the window: the next check starts with nothing to tell
            return r["error"][:60] + "..."
        time.sleep(2)
    raise AssertionError(f"it doesn't say the update was interrupted: {r}")


def whole(root: Path, want: str) -> str:
    """A known good install of this version before a check that ends an update half way, and after it whatever
    happened: if what is installed isn't `want` or doesn't start, it is installed again with its installer, so that
    one failed check doesn't fail every check after it."""
    start_fresh()
    try:
        r = subprocess.run([run_console_python(), "-c", "import research_brain, research_brain.server; print(research_brain.__version__)"],
                           capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300)
        if r.returncode == 0 and r.stdout.strip().splitlines()[-1:] == [want]:
            return ""
    except (OSError, AssertionError, subprocess.SubprocessError):
        pass
    import shutil
    try:
        keep = json.loads((UPD / "job.json").read_text(encoding="utf-8")).get("keep")
    except (OSError, ValueError):
        keep = None
    for extra in ([keep, keep + "-old"] if keep else []):
        shutil.rmtree(extra, ignore_errors=True)
    for n in ("updating.json", "pending.json", "exit-code", "hold", "go", "recover.json", "stage.json"):
        (UPD / n).unlink(missing_ok=True)
    r = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(root / "own" / "install.ps1")],
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    assert r.returncode == 0, f"this version couldn't be installed again: {r.stdout[-800:]}"
    print(f"      (installed {want} again: what was there didn't start)", flush=True)
    return "installed again"


def main() -> int:
    os.environ.pop("RB_UPDATE_SOURCE", None)
    print("home", W.HOME, "mode", sys.argv[1], flush=True)
    if sys.argv[1] == "real":
        real()
    else:
        local(Path(sys.argv[2]))
    if failed:
        dump("at-the-end")
    start_fresh()
    print("\n" + (f"{len(failed)} FAILED:\n  " + "\n  ".join(failed) if failed else "all passed"))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
