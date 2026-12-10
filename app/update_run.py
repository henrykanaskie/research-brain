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

An update that is cut short (the power goes, the computer is shut down, an antivirus ends the installer) must not leave
a computer without research brain. The installer takes the installed version away before it puts the new one in, so:

 - before it runs, the folder of the installed version is moved aside whole (keep; one rename, nothing copied) and
   stays there until the new version has started and answered (commit). While it is there the update is not finished;
 - put back (restore) is: throw away what is in its place, move the folder back. No network, nothing reinstalled. It
   is what happens when the new version doesn't install or doesn't start, and when the update was cut short;
 - who does it when this process is gone: a second small process started with it (`--guard`: it waits for this one
   to end, puts the kept version back and opens research brain, saying what happened); after a power cut, Windows at
   the next sign-in (`--recover`, a RunOnce entry that exists only while an update runs), the Mac app when it is
   clicked (app/launcher.py), and `research-brain open` of a version that does start (app/updates.py unfinished()).
   This process holds update/run.lock for as long as it lives: the others act only once they have it.
 - stage.json says how far it got. A test can hold it at a stage (job "hold", from the file update/hold) and end it there.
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
    lock = Lock(d)
    lock.take()  # held until this process is gone, however it goes: whoever gets it next knows that
    at = Stage(job, d, say)
    splash = Splash.open(job, say)
    step = splash.step if splash else (lambda *a: None)
    try:
        say("updating %s to %s" % (job["from"], job["to"]))
        watch(job, path, d, say, at)
        at("start")
        step(1, "Closing research brain\u2026")
        stop_all(job, say, each=splash.watch if splash else None)
        at("stopped")
        step(1, "Installing %s\u2026" % job["to"])
        keep(job, say)
        at("kept")
        code = install(job, job["install"], log, say, at)
        at("installed")
        if code == 0:
            step(1, "Checking %s\u2026" % job["to"])
        if code == 0 and not runs(job, say):
            say("the new version doesn't run")
            code = 97
        if code and (kept(job) or not runs(job, say)):
            step(1, "%s didn't install here. Putting %s back\u2026" % (job["to"], job["from"]))
            put_back(job, log, say)
        finish(code, installed=True)
        step(2, "Starting %s\u2026" % (job["to"] if code == 0 else job["from"]))
        new = start(job, say, splash)
        at("started", new=getattr(new, "pid", None))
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
        if code == 0:
            commit(job, say)  # the new version has answered: from here on it is the installed one
        finish(code)
        at("done", code=code)
        say("done (%d)" % code)
    except BaseException as e:  # noqa: BLE001  (whatever happened, research brain must open again)
        import traceback
        say("it stopped: %r\n%s" % (e, traceback.format_exc()))
        if kept(job):
            try:
                stop_all(job, say, patience=2)
                restore(job, say)
            except Exception as e2:  # noqa: BLE001
                say("couldn't put %s back: %r" % (job["from"], e2))
            code = code or 99
        finish(code or 99)
        if not kept(job):
            at("done", code=code or 99)
        if not answers(job, 3):
            start(job, say, splash)
    finally:
        if at.state.get("stage") == "done" and kept(job):  # finished, and the kept copy couldn't be moved off: it isn't a way back any more
            _drop(job["keep"], say, 5)
        if not kept(job):
            unwatch(job, d)
        if splash:
            splash.close(wait=30)  # once the new window is on the screen
        sweep(job)


# ---------------------------------------------------------------- an update that is cut short
INTERRUPTED = 94  # exit-code: the update was cut short and the version from before is in place (app/updates.py says so)
RUN_ONCE = r"Software\Microsoft\Windows\CurrentVersion\RunOnce"
RUN_ONCE_NAME = "ResearchBrainFinishUpdate"


class Lock:
    """update/run.lock, held by the updating process for as long as it lives (the system lets go of it when the
    process ends, however it ends). The guard, the sign-in step and the launcher act only once they hold it, so none
    of them puts a version back under an update that is still running, or under each other."""

    def __init__(self, d):
        self.path, self.f = os.path.join(d, "run.lock"), None

    def take(self):
        try:
            f = open(self.path, "a+b")
        except OSError:
            return False
        try:
            if os.name == "nt":
                import msvcrt
                f.seek(0)
                msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            f.close()
            return False
        self.f = f
        return True

    def wait(self, limit):
        t0 = time.time()
        while not self.take():
            if time.time() - t0 > limit:
                return False
            time.sleep(0.3)
        return True

    def free(self):
        if self.f is not None:
            self.f.close()
            self.f = None


class Stage:
    """How far the update has got, in update/stage.json, with the processes it started. A job with "hold" (a test:
    the file update/hold when Update was pressed) stops at that stage until update/go is there, five minutes at most."""

    def __init__(self, job, d, say):
        self.job, self.d, self.say, self.state = job, d, say, {"stage": "", "pid": os.getpid()}

    def __call__(self, name=None, **more):
        self.state.update(more)
        if name:
            self.state["stage"] = name
        write_json(os.path.join(self.d, "stage.json"), self.state)
        if name and name == self.job.get("hold"):
            self.say("held at '%s' until update/go is there (a test asked for it)" % name)
            t0 = time.time()
            while not os.path.exists(os.path.join(self.d, "go")) and time.time() - t0 < 300:
                time.sleep(0.1)


def write_json(path, data):
    tmp = "%s.%d.tmp" % (path, os.getpid())
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f)
    except OSError:
        return
    for _ in range(60):  # Windows: not while somebody is reading the file (a scanner, a test looking at the stage)
        try:
            os.replace(tmp, path)
            return
        except OSError:
            time.sleep(0.05)
    try:
        os.unlink(tmp)
    except OSError:
        pass


def read_json(path):
    try:
        with open(path, encoding="utf-8") as f:
            got = json.load(f)
        return got if isinstance(got, dict) else {}
    except (OSError, ValueError):
        return {}


def kept(job):
    """Is the version from before still set aside (the update has not finished)?"""
    return bool(job.get("keep")) and os.path.isdir(job["keep"])


def _rename(src, dst, say, limit=20):
    t0, err = time.time(), None
    while True:
        try:
            os.rename(src, dst)
            return True
        except OSError as e:  # Windows: a scanner or the search index has a file of it open for a moment
            err = e
        if time.time() - t0 > limit:
            say("couldn't move %s: %r" % (src, err))
            return False
        time.sleep(0.5)


def _remove(folder, limit=60):
    """Delete a folder, whatever is in it; True once it is gone."""
    import shutil
    import stat

    def again(fn, p, _exc):
        try:
            os.chmod(p, stat.S_IWRITE | stat.S_IREAD | stat.S_IEXEC)
            fn(p)
        except OSError:
            pass
    t0 = time.time()
    while os.path.lexists(folder):
        if os.path.islink(folder) or not os.path.isdir(folder):
            try:
                os.unlink(folder)
            except OSError:
                pass
        else:
            shutil.rmtree(folder, onerror=again)
        if not os.path.lexists(folder):
            break
        if time.time() - t0 > limit:
            return False
        time.sleep(0.5)
    return True


def _commands(folder):
    """The commands uv put on the PATH for this install (uv-receipt.toml: `install-path`)."""
    import re
    try:
        with open(os.path.join(folder, "uv-receipt.toml"), encoding="utf-8") as f:
            text = f.read()
    except OSError:
        return []
    try:
        import tomllib
        got = [e.get("install-path") for e in tomllib.loads(text).get("tool", {}).get("entrypoints", [])]
    except Exception:  # noqa: BLE001  (a Python before 3.11, or a receipt written another way)
        got = re.findall(r'install-path\s*=\s*"([^"\\]+)"', text)
    return [os.path.normpath(p) for p in got if p]


BIN = ".rb-kept-commands"


def _keep_commands(folder):
    """A copy of each command inside the folder that is set aside: an installer cut short may have removed them."""
    import shutil
    d, out = os.path.join(folder, BIN), []
    try:
        os.makedirs(d, exist_ok=True)
        for i, p in enumerate(_commands(folder)):
            if os.path.islink(p):
                out.append({"path": p, "link": os.readlink(p)})
            elif os.path.isfile(p):
                shutil.copy2(p, os.path.join(d, str(i)))
                out.append({"path": p, "file": str(i)})
        write_json(os.path.join(d, "list.json"), {"commands": out})
    except OSError:
        pass


def _restore_commands(folder):
    import filecmp
    import shutil
    d = os.path.join(folder, BIN)
    for c in read_json(os.path.join(d, "list.json")).get("commands") or []:
        p = c.get("path") or ""
        try:
            if c.get("link"):
                if not (os.path.islink(p) and os.readlink(p) == c["link"]):
                    if os.path.lexists(p):
                        os.unlink(p)
                    os.symlink(c["link"], p)
            elif c.get("file"):
                src = os.path.join(d, c["file"])
                if not (os.path.isfile(p) and filecmp.cmp(src, p, shallow=False)):
                    shutil.copy2(src, p)
        except OSError:
            pass
    _remove(d, 5)


def keep(job, say):
    """Move the installed version aside, whole, before the installer takes it away. True if it is kept."""
    env, to = job.get("folder"), job.get("keep")
    if not env or not to or not os.path.isdir(env):
        return False
    if os.path.isdir(to):  # left by an update that was cut short and came through: this one is the installed one now
        if not _drop(to, say, 5):
            return False
    _keep_commands(env)
    if not _rename(env, to, say):
        say("the installed version couldn't be set aside: installing over it, as before")
        return False
    say("kept %s whole in %s until %s has started" % (job["from"], to, job["to"]))
    return True


def restore(job, say):
    """Put the kept version back in its place, as it was. True if it is there again."""
    env, to = job.get("folder"), job.get("keep")
    if not kept(job):
        return False
    if not _remove(env):
        say("couldn't clear what the installer left in %s" % env)
        return False
    if not _rename(to, env, say):
        return False
    _restore_commands(env)
    say("put %s back as it was" % job["from"])
    return True


def _drop(folder, say, limit=10):
    """Move a kept copy out of the way for good (one rename; sweep deletes it): from then on it is not a way back."""
    to = folder + "-old"
    if os.path.lexists(to):  # one that an earlier update couldn't delete in time
        to = "%s-old-%d" % (folder, int(time.time()))
    return _rename(folder, to, say, limit)


def commit(job, say):
    """The new version has started and answered: the kept one is no longer the way back."""
    if kept(job) and _drop(job["keep"], say):
        say("%s is in place; the kept %s goes" % (job["to"], job["from"]))


def sweep(job):
    keep = job.get("keep") or ""
    try:
        names = os.listdir(os.path.dirname(keep)) if keep else []
    except OSError:
        names = []
    for n in names:
        if n.startswith(os.path.basename(keep) + "-old"):
            _remove(os.path.join(os.path.dirname(keep), n), 120)


def me():
    """This file's own path, and the Python that runs it."""
    return os.path.abspath(__file__), sys.executable


def watch(job, path, d, say, at):
    """Start the guard, and on Windows ask for `--recover` at the next sign-in (for a power cut: nothing of this runs
    then). Only for a job that says so (app/updates.py start_install)."""
    if not job.get("watch"):
        return
    script, py = me()
    try:
        own = {"creationflags": 0x00000200 | 0x00000008 | NO_WINDOW} if os.name == "nt" else {"start_new_session": True}
        g = subprocess.Popen([py, "-I", "-S", script, "--guard", path], cwd=d, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL, close_fds=True, **own)
        at(guard=g.pid)
    except OSError as e:
        say("no guard: %r" % e)
    argv = [py, "-I", "-S", script, "--recover", path]
    write_json(os.path.join(d, "recover.json"), {"argv": argv})  # the same step, for tests
    if os.name == "nt":
        beside = os.path.normcase(os.path.abspath(path)) == os.path.normcase(os.path.join(os.path.dirname(script), "job.json"))
        say(at_sign_in(argv[:-1] if beside else argv, job.get("run_once") or RUN_ONCE))  # shorter: the job beside the script is the default
    else:  # the Mac app runs this when it is clicked (app/launcher.py)
        import shlex
        try:
            with open(os.path.join(d, "recover.sh"), "w", encoding="utf-8") as f:
                f.write("#!/bin/sh\nexec " + " ".join(shlex.quote(a) for a in argv) + "\n")
        except OSError:
            pass


def at_sign_in(argv, key=RUN_ONCE):
    """Windows runs a RunOnce entry once, at the next sign-in, and forgets it. At most 259 characters. (key: tests
    name another, so that no test leaves an entry Windows would run.)"""
    import ctypes
    import winreg

    def short(p):
        buf = ctypes.create_unicode_buffer(1024)
        return buf.value if ctypes.windll.kernel32.GetShortPathNameW(p, buf, 1024) else p
    for names in (lambda p: p, short):
        line = subprocess.list2cmdline([names(a) if os.path.exists(a) else a for a in argv])
        if len(line) <= 259:
            try:
                with winreg.CreateKey(winreg.HKEY_CURRENT_USER, key) as k:
                    winreg.SetValueEx(k, RUN_ONCE_NAME, 0, winreg.REG_SZ, line)
                return "if the computer goes off now, Windows finishes this at the next sign-in"
            except OSError as e:
                return "couldn't ask Windows to finish this at the next sign-in: %r" % e
    return "the path of this folder is too long to ask Windows to finish this at the next sign-in"


def unwatch(job, d):
    for n in ("recover.json", "recover.sh"):
        try:
            os.unlink(os.path.join(d, n))
        except OSError:
            pass
    if os.name == "nt" and job.get("watch"):
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, job.get("run_once") or RUN_ONCE, 0, winreg.KEY_SET_VALUE) as k:
                winreg.DeleteValue(k, RUN_ONCE_NAME)
        except OSError:
            pass


def program(pid):
    """The file name of the program a process runs, lower case; "" if it can't be told."""
    if not pid or not alive(pid):
        return ""
    if os.name != "nt":
        try:
            out = subprocess.run(["ps", "-o", "comm=", "-p", str(pid)], capture_output=True, timeout=5).stdout
            return os.path.basename(out.decode("utf-8", "replace").strip()).lower()
        except (OSError, subprocess.SubprocessError):
            return ""
    import ctypes
    k = ctypes.windll.kernel32
    k.OpenProcess.restype = ctypes.c_void_p
    h = k.OpenProcess(0x1000, False, pid)
    if not h:
        return ""
    buf, n = ctypes.create_unicode_buffer(4096), ctypes.c_ulong(4096)
    ok = k.QueryFullProcessImageNameW(ctypes.c_void_p(h), 0, buf, ctypes.byref(n))
    k.CloseHandle(ctypes.c_void_p(h))
    return os.path.basename(buf.value).lower() if ok else ""


def finish_for(path, reopen, pids=()):
    """The update of job `path` is over, one way or the other: if the process that ran it went before it finished, put
    the kept version back, say so (exit-code 94) and, with `reopen`, open research brain. Run by the guard (which
    waits for the updating process to go), by Windows at sign-in and by the launchers; safe to run at any time, any
    number of times: it does nothing while an update runs and nothing once one has finished."""
    job = read_json(path)
    if not job:
        return 0
    d = os.path.dirname(os.path.abspath(path))
    lock = Lock(d)
    if not lock.wait(2 * 3600 if reopen else 2):
        return 0  # an update is running: it looks after itself
    try:
        marker = os.path.exists(job.get("marker") or "")
        if not kept(job) and not marker:
            unwatch(job, d)
            sweep(job)
            return 0
        log = open(os.path.join(d, "update.log"), "a", encoding="utf-8", errors="backslashreplace", buffering=1)

        def say(msg):
            log.write(time.strftime("%Y-%m-%d %H:%M:%S  ") + str(msg) + "\n")
        st = read_json(os.path.join(d, "stage.json"))
        if st.get("stage") == "done":  # it finished and said so; only the kept copy was still in the way
            if kept(job):
                _drop(job["keep"], lambda m: None, 20)
            if not kept(job):
                try:
                    os.unlink(job["marker"])
                except OSError:
                    pass
                unwatch(job, d)
                sweep(job)
            return 0
        say("the update to %s was cut short at '%s'" % (job.get("to"), st.get("stage") or "the start"))
        inst = st.get("installer")
        if inst and program(inst).split(".")[0] in ("uv", "pipx", "pip", "python", "python3", "pythonw"):
            say("ending its installer (%s)" % inst)
            kill(inst)
        new = st.get("new")
        if new and os.name != "nt" and program(new).startswith("python"):
            import signal
            try:
                os.killpg(new, signal.SIGKILL)
            except OSError:
                pass
        code = INTERRUPTED
        if kept(job):
            stop_all(dict(job, pids=[p for p in list(pids) + [inst or 0] if p]), say, patience=10)
            if not restore(job, say):
                put_back(job, log, say, quick=False)
        elif st.get("stage") not in (None, "", "start", "stopped"):
            # nothing kept: it had finished but for saying so, or the version couldn't be set aside (the old way)
            said = says(job)
            if said is None:
                put_back(job, log, say, quick=False)
            elif str(job.get("to")) in said.split():
                code = 0
        with open(os.path.join(d, "exit-code"), "w", encoding="ascii") as f:
            f.write("%d\n" % code)
        try:
            os.unlink(job["marker"])
        except OSError:
            pass
        unwatch(job, d)
        sweep(job)
        say("done (%d)" % code)
        if reopen and not answers(job, 2):
            start(job, say)
        return code
    finally:
        lock.free()


def says(job):
    """What the installed version answers to --version, or None if it doesn't run."""
    try:
        r = subprocess.run(job["check"], stdin=subprocess.DEVNULL, capture_output=True, creationflags=NO_WINDOW, timeout=120, cwd=job.get("home") or None)
    except (OSError, subprocess.SubprocessError, KeyError):
        return None
    return (r.stdout or b"").decode("utf-8", "replace") if r.returncode == 0 else None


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
def install(job, cmd, log, say, at=None):
    code = 1
    for turn in range(4):
        say("installing: " + " ".join(cmd))
        proc = None
        try:
            proc = subprocess.Popen(cmd, cwd=job.get("cwd") or None, stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
                                    creationflags=NO_WINDOW)
            if at is not None:
                at("installing", installer=proc.pid)  # whoever finds this update cut short ends its installer first
            code = proc.wait(timeout=1200)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()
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


def put_back(job, log, say, quick=True):
    """The version from before, in place again: the kept folder moved back (restore), else installed again."""
    if quick and restore(job, say):
        return
    if job.get("previous"):
        say("putting %s back" % job["from"])
        code = install(dict(job, cwd=job.get("previous_cwd") or job.get("home")), job["previous"], log, say)
        if code and job.get("previous_unpinned") not in (None, job["previous"]):
            install(dict(job, cwd=job.get("home")), job["previous_unpinned"], log, say)
    if kept(job) and runs(job, say):  # it couldn't be moved back, and was installed again instead: no longer needed
        _drop(job["keep"], say, 5)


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


def command_line(argv):
    """update_run.py job.json | --guard job.json [--pids 1,2] | --recover [job.json]"""
    if argv and argv[0] in ("--guard", "--recover"):
        rest = argv[1:]
        path = rest[0] if rest and not rest[0].startswith("--") else os.path.join(os.path.dirname(os.path.abspath(__file__)), "job.json")
        pids = [int(p) for p in rest[rest.index("--pids") + 1].split(",") if p.isdigit()] if "--pids" in rest else []
        return finish_for(path, reopen=argv[0] == "--guard", pids=pids)
    return main(argv[0])


if __name__ == "__main__":
    command_line(sys.argv[1:])
