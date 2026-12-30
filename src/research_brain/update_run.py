"""Minimal, atomic restarter for side-by-side slot updates.

Copied to `<data_dir>/update/update_run.py` and run by the base Python (`python -I -S update_run.py job.json`)
after the new version slot has already been unpacked, verified, and activated in `current.json`.

Standard library only; never imports the package or modifies any installed files:
1. Wait for the old server PIDs to stop (after `patience` seconds, terminate any stragglers).
2. Start the new slot (`serve` command with `PYTHONPATH` set to the new version slot).
3. Wait up to 30 s for `http://127.0.0.1:<port>/api/heartbeat`.
4. If the new version fails to answer: rename `back.json` to `current.json` (1 ms, no network, no reinstall, no
   room on the disk) and start the previous slot, also when that or anything else could not be written.
5. Write `exit-code` and remove `updating.json`.
"""
import json
import os
import subprocess
import sys
import tempfile
import time
import urllib.request

NO_WINDOW = 0x08000000 if os.name == "nt" else 0


def _swap(tmp, path):
    """os.replace, tried again for three seconds on Windows, where a scanner or a sync client can hold the file (fsio.replace)."""
    for left in range(30, -1, -1):
        try:
            os.replace(tmp, path)
            return
        except PermissionError:
            if os.name != "nt" or not left:
                raise
            time.sleep(0.1)


def _write_json_atomic(path, data):
    parent = os.path.dirname(os.path.abspath(path))
    os.makedirs(parent, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".current.", suffix=".tmp", dir=parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            json.dump(data, f, ensure_ascii=False, indent=1)
            f.flush()
            os.fsync(f.fileno())
        _swap(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def alive(pid):
    if pid <= 0:
        return False
    if os.name != "nt":
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return False
        except OSError:
            return True
        try:
            out = subprocess.run(["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, timeout=5).stdout.strip()
            return not out.startswith(b"Z")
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
    if pid <= 0:
        return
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


def stop_pids(pids, say, patience=15):
    t0 = time.time()
    while time.time() - t0 < patience:
        left = [p for p in pids if alive(p)]
        if not left:
            say("old server stopped (%.1f s)" % (time.time() - t0))
            return
        time.sleep(0.2)
    left = [p for p in pids if alive(p)]
    if left:
        say("still running after %d s, ending: %s" % (patience, left))
        for p in left:
            kill(p)
        t1 = time.time()
        while time.time() - t1 < 5 and any(alive(p) for p in left):
            time.sleep(0.2)


def start_slot(cmd, version_dir, applog, home, say):
    say("starting: " + " ".join(cmd))
    flags = (0x00000200 | NO_WINDOW) if os.name == "nt" else 0
    env = {k: v for k, v in os.environ.items() if k not in ("RB_RESTART_FILE", "RB_PORT")}
    if version_dir:
        existing = env.get("PYTHONPATH", "")
        vroot = os.path.dirname(os.path.abspath(version_dir))
        kept = [p for p in existing.split(os.pathsep) if p and not p.startswith(vroot)]
        env["PYTHONPATH"] = os.pathsep.join([version_dir, *kept])
        env["RB_SLOT_INSTALL"] = "1"
    try:
        out = open(applog, "ab")
    except OSError as e:
        say("no app.log: %r" % e)
        out = open(os.devnull, "ab")
    try:
        with out:
            return subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT,
                                    env=env, cwd=home or None, close_fds=True,
                                    creationflags=flags, start_new_session=os.name != "nt")
    except OSError as e:
        say("couldn't start it: %r" % e)
        return None


def end_proc(proc):
    if proc is None:
        return
    if os.name != "nt":
        import signal
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except OSError:
            kill(proc.pid)
    else:
        try:  # with what it started: `serve` runs the server as a process of its own
            subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"], stdin=subprocess.DEVNULL, capture_output=True,
                           timeout=15, creationflags=NO_WINDOW)
        except (OSError, subprocess.SubprocessError):
            pass
        kill(proc.pid)
    try:
        proc.wait(5)
    except subprocess.SubprocessError:
        pass


def answers(port, limit, proc=None):
    t0 = time.time()
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    url = "http://127.0.0.1:%d/api/heartbeat" % port
    while time.time() - t0 < limit:
        try:
            with opener.open(url, timeout=2) as r:
                if r.status == 200:
                    return True
        except OSError:
            pass
        if proc is not None and proc.poll() is not None:
            return False
        time.sleep(0.25)
    return False


def rollback_pointer(job, say):
    cur_file = job.get("current_file")
    prev_ver = job.get("from")
    prev_hash = job.get("previous_deps_hash")
    if cur_file and prev_ver and prev_hash:
        say("flipping current.json back to %s" % prev_ver)
        try:
            with open(job["back_file"], encoding="utf-8") as f:
                back = json.load(f)
            if back["version"] == prev_ver and back["instead_of"] == job["to"]:
                _swap(job["back_file"], cur_file)
                return
        except (OSError, ValueError, KeyError, TypeError):
            pass
        try:
            _write_json_atomic(cur_file, {"version": prev_ver, "deps_hash": prev_hash})
        except OSError as e:
            say("couldn't write current.json: %r" % e)


def last_said(applog, start):
    """What was written to app.log from `start` on: the end of it."""
    try:
        with open(applog, "rb") as f:
            f.seek(max(start, os.path.getsize(applog) - 2500))
            return "\n".join(f.read().decode("utf-8", "replace").strip().splitlines()[-8:])
    except OSError:
        return ""


def main(path):
    with open(path, encoding="utf-8") as f:
        job = json.load(f)
    d = os.path.dirname(os.path.abspath(path))

    def say(msg):  # (a full disk stops none of this)
        try:
            with open(os.path.join(d, "update.log"), "a", encoding="utf-8", errors="backslashreplace") as log:
                log.write(time.strftime("%Y-%m-%d %H:%M:%S  ") + str(msg) + "\n")
        except OSError:
            pass

    def finish(code):
        try:
            with open(os.path.join(d, "exit-code"), "w", encoding="ascii") as f:
                f.write("%d\n" % code)
        except OSError as e:
            say("couldn't write exit-code: %r" % e)
        try:
            os.unlink(job["marker"])
        except OSError:
            pass

    code = 1
    try:
        say("switching %s -> %s" % (job["from"], job["to"]))
        stop_pids(job.get("pids") or [], say)
        logged = os.path.getsize(job["applog"]) if os.path.exists(job["applog"]) else 0
        new_proc = start_slot(job["serve"], job.get("version_dir"), job["applog"], job.get("home"), say)
        if answers(job["port"], float(job.get("wait_seconds", 30)), new_proc):
            code = 0
            say("new version %s answered" % job["to"])
        else:
            say("new version %s failed to answer; rolling back to %s" % (job["to"], job["from"]))
            code = 98
            end_proc(new_proc)
            why = last_said(job["applog"], logged)
            rollback_pointer(job, say)
            if job.get("previous_serve"):
                old_proc = start_slot(job["previous_serve"], job.get("previous_version_dir"),
                                      job["applog"], job.get("home"), say)
                answers(job["port"], float(job.get("wait_seconds", 30)), old_proc)
            if why:  # last, where the window shows it
                say("what %s said:\n%s" % (job["to"], why))
        finish(code)
        say("done (%d)" % code)
    except BaseException as e:  # noqa: BLE001
        import traceback
        say("restarter failed: %r\n%s" % (e, traceback.format_exc()))
        if code == 0:
            return
        rollback_pointer(job, say)
        finish(code)
        if not answers(job["port"], 2) and job.get("previous_serve"):
            start_slot(job["previous_serve"], job.get("previous_version_dir"),
                       job["applog"], job.get("home"), say)


if __name__ == "__main__":
    main(sys.argv[1])
