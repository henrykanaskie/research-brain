"""A program that a test can kill in the middle of its work, at a step it names: import this before it starts.

    crash_app.py is the app as a server (test_killed_midway.py); test_killed_moving.py runs the command line.
    RB_CRASH_ARM names a file that says where: {"at": "rename .*Notes/", "half": true}

Python tells an audit hook of every file it is about to open, rename or remove. Each step is one line ("write <path>",
"rename <from> -> <to>", "remove <path>", "mkdir <path>", always with /), and the process is killed (SIGKILL: nothing
is flushed, closed or tidied) just before the first step that `at` is found in, or the `nth`. With "half", the file
about to be renamed is cut to half its length first, and one about to be written is there with a few bytes in it: what a
kill in the middle of writing it leaves.

RB_CRASH_DISK=<folder>: that folder is on another disk, so nothing can be renamed into or out of it."""
import errno
import json
import os
import re
import signal
import sys
import time

ARM = os.environ["RB_CRASH_ARM"]
_state = {"busy": False, "seen": 0}


def _path(p) -> str:
    return os.fsdecode(p).replace("\\", "/") if isinstance(p, (str, bytes, os.PathLike)) else ""


def _step(event: str, args) -> str:
    if event == "open":
        writes = isinstance(args[2], int) and args[2] & (os.O_WRONLY | os.O_RDWR | os.O_CREAT)
        return f"write {_path(args[0])}" if writes else ""
    if event == "os.rename":
        return f"rename {_path(args[0])} -> {_path(args[1])}"
    return {"os.remove": "remove ", "os.mkdir": "mkdir "}.get(event, "") and f"{event[3:]} {_path(args[0])}"


def _hook(event: str, args) -> None:
    if event not in ("open", "os.rename", "os.remove", "os.mkdir") or _state["busy"]:
        return
    step = _step(event, args)
    if not step:
        return
    _state["busy"] = True
    try:
        if not os.path.exists(ARM):
            return
        with open(ARM, encoding="utf-8") as f:
            arm = json.load(f)
        if not re.search(arm["at"], step):
            return
        _state["seen"] += 1
        if _state["seen"] < arm.get("nth", 1):
            return
        if arm.get("half") and event == "open":
            with open(args[0], "wb") as f:
                f.write(b"half of it")
        elif arm.get("half"):
            os.truncate(args[0], os.path.getsize(args[0]) // 2)
        if os.name == "nt":
            os._exit(9)
        os.kill(os.getpid(), signal.SIGKILL)
        time.sleep(30)  # the signal ends the process, not this line
    finally:
        _state["busy"] = False


def _between_disks(rename, disk: str):
    def move(src, dst, *a, **k):
        if (disk in _path(src)) != (disk in _path(dst)):
            raise OSError(errno.EXDEV, "Cross-device link", src, None, dst)
        return rename(src, dst, *a, **k)
    return move


if os.environ.get("RB_CRASH_DISK"):
    os.rename, os.replace = (_between_disks(f, _path(os.environ["RB_CRASH_DISK"])) for f in (os.rename, os.replace))
sys.addaudithook(_hook)
