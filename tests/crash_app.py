"""The app as a server that a test can kill in the middle of its work, at a step it names (test_killed_midway.py).

    with run_server(vault, app="crash_app:app", env={"RB_CRASH_ARM": str(arm)}) as srv:
        arm.write_text(json.dumps({"at": "rename .*Notes/", "half": True}))

Python tells an audit hook of every file it is about to open, rename or remove. Each step is one line ("write <path>",
"rename <from> -> <to>", "remove <path>", "mkdir <path>", always with /), and the process is killed (SIGKILL: nothing
is flushed, closed or tidied) just before the first step that `at` is found in, or the `nth`. With "half", the file
about to be renamed is cut to half its length first: what a kill in the middle of writing it leaves."""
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
        if arm.get("half"):
            os.truncate(args[0], os.path.getsize(args[0]) // 2)
        if os.name == "nt":
            os._exit(9)
        os.kill(os.getpid(), signal.SIGKILL)
        time.sleep(30)  # the signal ends the process, not this line
    finally:
        _state["busy"] = False


sys.addaudithook(_hook)
from research_brain.server import app  # noqa: E402,F401
