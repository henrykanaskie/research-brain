"""Windows and Linux behaviour that can be checked on any OS: npm .cmd shims, unsafe batch arguments,
reserved file names, install folders, line endings and the backup command. Also research brain and the Windows
shell (app/winshell.py: its taskbar ID on the process and the Start menu shortcut, voice typing; off Windows
everything quietly says no) and its own Windows window (app/winwindow.py: when it's used, what the page's
messages do, the fallback to the Chrome/Edge window, and on Windows a real WebView2 window that opens, loads
and closes)."""
import json
import os
import subprocess
import sys
import textwrap
import time
import types

import pytest

from rb_testserver import ROOT, run_server


NPM_SHIM = r"""@ECHO off
GOTO start
:find_dp0
SET dp0=%~dp0
EXIT /b
:start
SETLOCAL
CALL :find_dp0

IF EXIST "%dp0%\node.exe" (
  SET "_prog=%dp0%\node.exe"
) ELSE (
  SET "_prog=node"
  SET PATHEXT=%PATHEXT:;.JS;=;%
)

endLocal & goto #_undefined_# 2>NUL || title %COMSPEC% & "%_prog%"  "%dp0%\node_modules\@anthropic-ai\claude-code\cli.js" %*
"""


@pytest.fixture()
def win(monkeypatch):
    from research_brain import procs
    monkeypatch.setattr(procs, "WINDOWS", True)
    return procs


def test_commands_resolve_safely_on_windows(tmp_path, win, monkeypatch):
    """An npm .cmd shim runs node on its script directly (a node.exe beside the shim wins), so any prompt is
    passed as is; an unknown batch file takes harmless arguments but refuses quotes, &, %, | and line breaks;
    an .exe takes anything."""
    shim = tmp_path / "claude.cmd"
    shim.write_text(NPM_SHIM, encoding="utf-8")
    script = tmp_path / "node_modules" / "@anthropic-ai" / "claude-code" / "cli.js"
    script.parent.mkdir(parents=True)
    script.write_text("// cli", encoding="utf-8")
    monkeypatch.setattr(win.shutil, "which", lambda n: "/usr/bin/node" if n == "node" else None)
    prompt = 'Explain "this" & that %PATH% !x!\nsecond line'
    out = win.resolve([str(shim), "-p", prompt])
    assert out[0] == "/usr/bin/node" and out[1] == str(script.resolve()) and out[2:] == ["-p", prompt]
    (tmp_path / "node.exe").write_text("", encoding="utf-8")  # a node.exe beside the shim wins
    assert win.resolve([str(shim), "x"])[0] == str(tmp_path / "node.exe")

    bat = tmp_path / "tool.bat"
    bat.write_text("@echo off\r\nsomething.exe %*\r\n", encoding="utf-8")
    assert win.resolve([str(bat), "--version"]) == [str(bat), "--version"]  # harmless arguments are fine
    for bad in ('a "quoted" word', "a & b", "100%", "line\nbreak", "x | y"):
        with pytest.raises(win.UnsafeCommand):
            win.resolve([str(bat), "-p", bad])
    exe = tmp_path / "codex.exe"
    exe.write_text("", encoding="utf-8")
    assert win.resolve([str(exe), "-p", 'any "text" & more']) == [str(exe), "-p", 'any "text" & more']


def test_windows_names_and_install_folders(win, monkeypatch, tmp_path):
    """Windows executable names come .exe first, the install folders include npm's and the native .local/bin,
    and an agent installed as an npm .cmd shim is found by its Windows name."""
    from research_brain.agents import base
    monkeypatch.setenv("APPDATA", str(tmp_path / "Roaming"))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "Local"))
    assert win.exe_names("claude")[:2] == ["claude.exe", "claude.cmd"]
    dirs = [str(d) for d in win.install_dirs()]
    assert str(tmp_path / "Roaming" / "npm") in dirs
    assert any(d.endswith(".local/bin") or d.endswith(".local\\bin") for d in dirs)  # claude.exe's native install

    npm = tmp_path / "Roaming" / "npm"
    npm.mkdir(parents=True)
    (npm / "copilot.cmd").write_text(NPM_SHIM, encoding="utf-8")
    monkeypatch.setenv("PATH", str(tmp_path / "empty"))   # on no PATH: found in npm's folder (app/programs.py)
    monkeypatch.delenv("RB_HIDE_PROGRAMS", raising=False)   # the stand-ins here are found by looking, as real ones are
    assert base.find_executable(["copilot"]) == str(npm / "copilot.cmd")


def test_note_files_are_windows_safe(tmp_path):
    """Reserved Windows names (CON, NUL, COM1) get a suffix in their slug, and note files use LF line endings."""
    from research_brain.store import Store, slugify
    assert slugify("CON") == "con-note" and slugify("nul") == "nul-note" and slugify("COM1") == "com1-note"
    assert slugify("Console output") == "console-output"
    s = Store(tmp_path / "vault")
    n = s.create({"type": "note", "title": "Line endings", "body": "one\ntwo"})
    raw = s.note_path(n["id"]).read_bytes()
    assert b"\r\n" not in raw and b"one\ntwo" in raw


def test_reading_a_note_windows_has_locked_for_a_moment_waits_instead_of_failing(tmp_path, monkeypatch):
    """On Windows, reading a note while a save swaps the new file in (or a scanner holds it) fails with a sharing
    violation for a few milliseconds. The store retries rather than failing the request (CI saw a 500 while a
    paper's citations were saved in the background), and settings files aren't read as empty, then saved over."""
    from pathlib import Path
    from research_brain import fsio
    from research_brain.store import Store
    s = Store(tmp_path / "vault")
    n = s.create({"type": "note", "title": "Locked a moment", "body": "still here"})
    s.save_json("prefs", {"kept": True})
    monkeypatch.setattr(fsio, "WINDOWS", True)
    monkeypatch.setattr(fsio.time, "sleep", lambda _s: None)
    real = fsio._read_once  # the one read primitive (on Windows it opens with delete sharing, not Path.read_text)
    busy = {"left": 0}

    def flaky(p, *a, **kw):
        if busy["left"]:
            busy["left"] -= 1
            raise PermissionError(13, "The process cannot access the file because it is being used by another process")
        return real(p, *a, **kw)
    monkeypatch.setattr(fsio, "_read_once", flaky)
    busy["left"] = 3
    assert s.get(n["id"])["body"].strip() == "still here"
    busy["left"] = 3
    assert s.load_json("prefs") == {"kept": True}
    busy["left"] = 3
    assert s.meta is None or s.meta._parse_file(n["id"])["title"] == "Locked a moment"


@pytest.mark.skipif(not __import__("shutil").which("git"), reason="git not installed")
def test_backup_snapshot(tmp_path):
    """`research-brain backup` commits the library once (PDFs ignored), and says so when nothing changed."""
    from research_brain import backup
    lib = tmp_path / "lib"
    (lib / "pdfs").mkdir(parents=True)
    (lib / "a.md").write_text("first", encoding="utf-8")
    (lib / "pdfs" / "x.pdf").write_bytes(b"%PDF")
    assert backup.snapshot(lib).startswith("Saved snapshot")
    assert backup.snapshot(lib) == "No changes since the last snapshot."
    tracked = subprocess.run(["git", "ls-files"], cwd=lib, capture_output=True, text=True).stdout.split()
    assert "a.md" in tracked and ".gitignore" in tracked and not any(t.startswith("pdfs/") for t in tracked)


LEAVES_ONE = ("import subprocess, sys; print(subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'], stdout=2).pid, "
              "flush=True)")


def _ended(pid) -> bool:
    from test_agent_cli_adapters import _alive
    until = time.monotonic() + 10
    while _alive(pid) and time.monotonic() < until:
        time.sleep(0.05)
    return not _alive(pid)


def test_kill_tree_stops_what_a_program_that_has_ended_left_running():
    from research_brain import procs
    from test_agent_cli_adapters import _alive
    p = procs.start([sys.executable, "-c", LEAVES_ONE], stdout=subprocess.PIPE)
    child = int(p.communicate(timeout=30)[0])
    assert p.returncode == 0 and _alive(child)
    procs.kill_tree(p)
    assert _ended(child)


@pytest.mark.skipif(os.name != "nt", reason="a job object of Windows")
def test_on_windows_an_ai_program_and_what_it_left_end_with_research_brain():
    """Also when research brain is ended from outside and stops nothing itself. The first program it starts ends by itself before
    that, and its own goes on for now."""
    code = (f"import os, sys\nfrom research_brain import procs\np = procs.start([sys.executable, '-c', {LEAVES_ONE!r}], stdout=-1)\n"
            "q = procs.start([sys.executable, '-c', 'import time; time.sleep(60)'])\nassert p.rb_job and q.rb_job\n"
            "print(int(p.communicate()[0]), q.pid, flush=True)\nsys.stdin.readline()\nos._exit(0)")
    from test_agent_cli_adapters import _alive
    app = subprocess.Popen([sys.executable, "-c", code], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True,
                           env={**os.environ, "PYTHONPATH": str(ROOT / "src")})
    started = [int(n) for n in app.stdout.readline().split()]
    assert len(started) == 2 and all(map(_alive, started))
    app.communicate("\n", timeout=30)
    assert all(map(_ended, started))


@pytest.mark.parametrize("refuses", ["", "CreateJobObjectW", "SetInformationJobObject", "AssignProcessToJobObject", "NtResumeProcess", "everything"])
def test_an_ai_program_starts_with_a_windows_job_or_without(win, monkeypatch, refuses):
    """The calls of Windows are played. It joins the job before it runs; whatever Windows refuses, one program runs, as before."""
    import ctypes
    done, programs = [], []

    class Call:
        def __init__(self, name):
            self.name = name

        def __call__(self, *a):
            done.append(self.name)
            if self.name == "NtResumeProcess":
                programs[-1].running = refuses != self.name
                return 0 if refuses != self.name else -1073741790
            return 0 if refuses == self.name else 7

    class Dll:
        def __getattr__(self, name):
            self.__dict__[name] = Call(name)
            return self.__dict__[name]

    class Program:
        stdin = stdout = stderr = None

        def __init__(self, cmd, creationflags=0, **kw):
            self._handle = self.pid = 40 + len(programs)
            self.running, self.returncode = not creationflags & 4, None
            programs.append(self)

        def kill(self):
            self.running, self.returncode = False, 1

        def poll(self):
            return self.returncode
        wait = poll

    def calls():
        if refuses == "everything":
            raise OSError("no such library")
        return Dll(), Dll()
    monkeypatch.setattr(win, "popen_kwargs", lambda: {"creationflags": 0x200})
    monkeypatch.setattr(win, "_windows_calls", calls)
    monkeypatch.setattr(win.subprocess, "Popen", Program)
    monkeypatch.setattr(win.subprocess, "run", lambda *a, **k: None)
    p = win.start(["agent.exe"])
    assert p is programs[-1] and p.running and [x.running for x in programs[:-1]] == [False] * (refuses == "NtResumeProcess")
    if refuses:
        assert not hasattr(p, "rb_job") and done.count("CloseHandle") == (refuses not in ("CreateJobObjectW", "everything"))
    else:
        assert done == ["CreateJobObjectW", "SetInformationJobObject", "AssignProcessToJobObject", "NtResumeProcess"]
        p.returncode = 0  # it ended by itself
    win.kill_tree(p)
    win.kill_tree(p)
    assert refuses or done[4:] == ["TerminateJobObject", "CloseHandle"]  # once
    if ctypes.sizeof(ctypes.c_void_p) == 8:
        assert ctypes.sizeof(win._Job.limits()) == 144  # as Windows has it


def test_kill_tree_stops_a_process():
    """kill_tree ends a child started with popen_kwargs."""
    from research_brain import procs
    p = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"], **procs.popen_kwargs())
    procs.kill_tree(p)
    p.wait(timeout=10)
    assert p.returncode is not None


# ---------------------------------------------------------------- the Windows shell (app/winshell.py)
def test_winshell_off_windows_and_the_start_menu_path(monkeypatch, tmp_path):
    """Off Windows every winshell call quietly says no; on any OS a missing shortcut is left alone, and the
    Start menu entry lives in APPDATA under the app's name."""
    from research_brain import launcher, winshell
    if os.name != "nt":
        lnk = tmp_path / "x.lnk"
        lnk.write_bytes(b"")
        assert winshell.set_app_id() is False
        assert winshell.shortcut_app_id(lnk) is None
        assert winshell.set_shortcut_app_id(lnk) is False
        assert winshell.ensure_shortcut() is False
        assert winshell.set_window_relaunch(1, "x", "y") is False
        assert winshell.voice_typing() is False

    assert winshell.shortcut_app_id(tmp_path / "none.lnk") is None
    assert winshell.set_shortcut_app_id(tmp_path / "none.lnk") is False

    monkeypatch.setenv("APPDATA", str(tmp_path))
    p = launcher.windows_shortcut_path()
    assert p.parent == tmp_path / "Microsoft" / "Windows" / "Start Menu" / "Programs"
    assert p.name == f"{launcher.APP_NAME}.lnk"


def _make_lnk(path):
    q = lambda v: "'" + str(v).replace("'", "''") + "'"
    target = os.environ.get("COMSPEC") or r"C:\Windows\System32\cmd.exe"
    ps = (f"$s=(New-Object -ComObject WScript.Shell).CreateShortcut({q(path)});"
          f"$s.TargetPath={q(target)};$s.Save()")
    subprocess.run(["powershell", "-NoProfile", "-Command", ps], check=True, capture_output=True)


@pytest.mark.skipif(os.name != "nt", reason="the Windows shell")
def test_shortcuts_and_the_process_carry_the_app_id(monkeypatch, tmp_path):
    """A shortcut gets the app's ID set on it; ensure_shortcut fixes an older Start menu entry and leaves a right
    one alone; and the process itself takes the app's ID."""
    from research_brain import launcher, winshell
    lnk = tmp_path / "rb test's entry.lnk"
    _make_lnk(lnk)
    assert winshell.shortcut_app_id(lnk) is None
    assert winshell.set_shortcut_app_id(lnk) is True
    assert winshell.shortcut_app_id(lnk) == winshell.APP_ID

    monkeypatch.setenv("APPDATA", str(tmp_path))
    lnk = launcher.windows_shortcut_path()
    lnk.parent.mkdir(parents=True)
    _make_lnk(lnk)
    assert winshell.ensure_shortcut() is True
    assert winshell.shortcut_app_id(lnk) == winshell.APP_ID
    assert winshell.ensure_shortcut() is True  # already right: left as it is

    code = ("import ctypes,sys;from research_brain import winshell;assert winshell.set_app_id();"
            "p=ctypes.c_wchar_p();ctypes.windll.shell32.GetCurrentProcessExplicitAppUserModelID(ctypes.byref(p));"
            "sys.stdout.write(p.value)")
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, cwd=str(ROOT))
    assert out.returncode == 0, out.stderr
    assert out.stdout == winshell.APP_ID


# ---------------------------------------------------------------- the Windows window (app/winwindow.py)
def test_winwindow_rules(monkeypatch):
    """The window is not used off Windows or when RB_APP_WINDOW says browser or 0; only its own page (loopback)
    gets the microphone; and the window fits the screen, buttons included, centred."""
    from research_brain import winwindow
    monkeypatch.setenv("RB_APP_WINDOW", "1")
    if os.name != "nt":
        assert winwindow.available() is False
    monkeypatch.setenv("RB_APP_WINDOW", "browser")
    assert winwindow.available() is False
    monkeypatch.setenv("RB_APP_WINDOW", "0")
    assert winwindow.available() is False

    assert winwindow._local("http://127.0.0.1:8765/?app=win")
    assert winwindow._local("http://localhost:8765/")
    assert not winwindow._local("https://example.org/")
    assert not winwindow._local("http://127.0.0.1.evil.example/")

    assert winwindow._fit((1920, 1040, 0, 0)) == ((1400, 900), (900, 600), (260, 70))
    # a small screen: the whole window, its buttons included, stays on it, centred
    assert winwindow._fit((1024, 728, 0, 0)) == ((984, 688), (900, 600), (20, 20))
    assert winwindow._fit((800, 560, 0, 0)) == ((760, 520), (760, 520), (20, 20))
    assert winwindow._fit((1280, 760, 0, 40))[2] == (20, 60)  # a taskbar at the top


def test_messages_from_the_page(monkeypatch):
    """The page's messages open web links only, track unsaved work, and close the window when asked."""
    from research_brain import winwindow
    opened, destroyed = [], []
    monkeypatch.setattr(winwindow.webbrowser, "open", opened.append)
    page = winwindow._Page()
    page.win = types.SimpleNamespace(destroy=lambda: destroyed.append(1))
    winwindow._on_message(page, {"open": "https://doi.org/10.1/x"})
    winwindow._on_message(page, {"open": "file:///C:/Windows/system32/calc.exe"})  # never anything but the web
    winwindow._on_message(page, {"unsaved": True})
    assert opened == ["https://doi.org/10.1/x"] and page.unsaved and not page.may_close
    winwindow._on_message(page, {"close": True})
    time.sleep(0.2)
    assert page.may_close and destroyed == [1]
    winwindow._on_message(page, "not a dict")  # ignored


def test_open_uses_the_window_or_falls_back_to_chrome(monkeypatch):
    """`open` runs the app in its own window when it is available; when the window can't come up (no WebView2,
    pythonnet won't load) it opens the Chrome/Edge window, as before."""
    from research_brain import launcher, winwindow
    seen = []
    monkeypatch.setattr(winwindow, "available", lambda: True)
    monkeypatch.setattr(launcher, "_start_server", lambda a, url: True)
    monkeypatch.setattr(winwindow, "run", lambda url, start: seen.append((url, start())) or 0)
    monkeypatch.setattr(launcher, "open_window", lambda url: pytest.fail("no Chrome window"))
    assert launcher.cmd_open(types.SimpleNamespace(port=8799, profile="")) == 0
    assert seen == [("http://127.0.0.1:8799", True)]

    opened = []
    monkeypatch.setattr(winwindow, "run", lambda url, start: (start(), None)[1])
    monkeypatch.setattr(launcher, "open_window", lambda url: opened.append(url) or "app")
    assert launcher.cmd_open(types.SimpleNamespace(port=8799, profile="")) == 0
    # through /enter, which signs the browser in and lands on the app (app/localauth.py)
    from urllib.parse import parse_qs, urlsplit
    u = urlsplit(opened[0])
    assert len(opened) == 1 and (u.netloc, u.path) == ("127.0.0.1:8799", "/enter") and parse_qs(u.query)["next"] == ["/?app=1"]


@pytest.mark.skipif(os.name != "nt", reason="a real WebView2 window: Windows only")
def test_a_real_window_opens_loads_and_closes(tmp_path):
    """A real WebView2 window comes up with the app's title, records its pid, stays up while it loads, closes
    cleanly on WM_CLOSE with nothing in its log, and removes its window.json."""
    from research_brain import winwindow
    if not winwindow._webview2_installed():
        pytest.skip("no WebView2 runtime on this machine")
    import ctypes
    vault = tmp_path / "vault"
    vault.mkdir()
    data = tmp_path / "rb-data"
    with run_server(vault) as srv:
        script = textwrap.dedent(f"""
            import sys
            sys.path.insert(0, {str(ROOT)!r})
            from research_brain import winwindow
            sys.exit(winwindow.run({srv.base!r}, lambda: True) or 0)
        """)
        env = {**os.environ, "RB_DATA_DIR": str(data), "RB_APP_WINDOW": "1"}
        err = tmp_path / "window.log"
        with open(err, "w", encoding="utf-8") as out:
            proc = subprocess.Popen([sys.executable, "-c", script], env=env, stdout=out, stderr=subprocess.STDOUT)
        try:
            hwnd = 0
            for _ in range(120):
                hwnd = ctypes.windll.user32.FindWindowW(None, winwindow.APP_NAME)
                if hwnd and (data / "window.json").exists():
                    break
                assert proc.poll() is None, err.read_text(encoding="utf-8", errors="replace")
                time.sleep(0.5)
            assert hwnd, "no window"
            assert json.loads((data / "window.json").read_text())["pid"] == proc.pid
            time.sleep(6)  # it loads the app, and stays up
            assert proc.poll() is None, err.read_text(encoding="utf-8", errors="replace")
            ctypes.windll.user32.PostMessageW(hwnd, 0x0010, 0, 0)  # WM_CLOSE: the close button
            assert proc.wait(30) == 0
        finally:
            if proc.poll() is None:
                proc.kill()
        log = err.read_text(encoding="utf-8", errors="replace")
        assert "window setup" not in log and "no window of its own" not in log and "window message" not in log, log
        assert not (data / "window.json").exists()


def test_printing_a_name_the_code_page_cannot_spell_never_fails(tmp_path):
    """Opened from the Windows Start menu, output goes to app.log in the old code page: printing a library under
    C:\\Users\\Łukasz, or a title with a ∗, raised UnicodeEncodeError and the app never opened. Importing the package
    (every entry point does) makes it safe; with no stdout at all (pythonw) it still imports."""
    code = "import research_brain; print('C:/Users/\\u0141ukasz \\u7814\\u7a76 \\u03c3\\u2217')"
    env = {**{k: v for k, v in os.environ.items() if k != "PYTHONUTF8"}, "PYTHONIOENCODING": "cp1252", "PYTHONPATH": str(ROOT / "src")}
    r = subprocess.run([sys.executable, "-c", code], capture_output=True, env=env, cwd=str(tmp_path), timeout=60)
    assert r.returncode == 0, r.stderr.decode("utf-8", "replace")
    assert "Łukasz 研究 σ∗" in r.stdout.decode("utf-8")
    r = subprocess.run([sys.executable, "-c", "import sys; sys.stdout = sys.stderr = None; import research_brain; print('x \\u2217')"],
                       capture_output=True, env=env, cwd=str(tmp_path), timeout=60)
    assert r.returncode == 0
