"""`research-brain uninstall`: takes the program away, and leaves the library, its settings and everything else of yours.

What goes: the app's entry (Applications, Start menu, app menu), the nightly backup and start at login if they were set up, a
copy that uv's `tool install` put there (versions before 2.9 were installed so), the version slots (app/slots.py) and the
`research-brain` command. app/uninstall_run.py deletes the last two, after this process: on macOS and Linux it takes its place,
on Windows it starts by itself and goes on when this one has ended.

Two installs (another RB_DATA_DIR) share the command, and with it the app's entry, which runs it: they are the last installed one's.
The installer keeps the command it replaces (KEPT); uninstalling gives it back, and the entry with it. The nightly backup is the
one's that set it up.

Refused, with nothing changed: while research brain runs, and while a folder of yours is in the program's folder.
"""
from __future__ import annotations

import json
import os
import plistlib
import re
import subprocess
import sys
import time
from pathlib import Path

from . import backup, fsio, launcher, paths, procs, profiles, slots, updates

EXTRAS = ("manim-venv", "tinytex", "voice", "pyodide")  # in the data folder: programs that Settings downloaded

KEPT = ".research-brain.other"  # beside the command: the one of another install, which install.sh and install.ps1 put there


def _running() -> bool:
    """Whether a program of this install runs: anything started with its Python. Not asked of the port: on a shared computer
    another person's research brain can be the one that answers there. (On Windows uninstall_run.free has the last word.)"""
    if updates.in_progress():
        return True
    me = {str(os.getpid())}
    if os.name == "nt":  # (there a runtime's python.exe starts the real one and waits for it: this one's parent is its own)
        me.add(str(os.getppid()))
        cmd = ["powershell", "-NoProfile", "-Command", "[Console]::OutputEncoding = [Text.Encoding]::UTF8; "
               "Get-CimInstance Win32_Process | ForEach-Object { '{0} {1}' -f $_.ProcessId, $_.ExecutablePath }"]
    else:  # macOS; -E: with what they were started with, because python.org's Python goes by another name than it was started by
        cmd = ["ps", "-axwwE", "-o", "pid=,args="]
    rows = []
    if os.path.exists("/proc/self/cmdline"):
        for p in Path("/proc").glob("[0-9]*/cmdline"):
            try:
                rows.append([p.parent.name, os.fsdecode(p.read_bytes().replace(b"\0", b" "))])
            except OSError:
                pass
    else:
        try:
            out = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=20,
                                 env={**os.environ, "LC_ALL": "en_US.UTF-8"}, **procs.popen_kwargs()).stdout
            rows = [line.split(None, 1) for line in out.splitlines()]
        except (OSError, subprocess.SubprocessError):
            pass
    here = tuple(os.path.normcase(f) + os.sep for f in (slots.runtimes_dir(), os.path.realpath(slots.runtimes_dir())))
    return any(len(r) == 2 and r[0] not in me and (os.path.normcase(r[1]).startswith(here) or " -m research_brain." in r[1]
               and f"PYTHONPATH={slots.versions_dir()}{os.sep}" in r[1]) for r in rows)


def _yours() -> tuple[list[Path], list[Path]]:
    """(where your notes are, every folder that is yours: the libraries, and their documents, papers, linked and backup folders). Raises
    paths.Unreadable when a file that says where they are can't be read."""
    try:
        settings = paths.known_settings()
    except paths.Unreadable:
        settings = paths._kept_libraries()
        if settings is None:
            raise
    libraries = [p for n in profiles.names(settings) if (p := paths.profile_path(n, settings)).is_dir()]
    if v := os.environ.get("RB_VAULT", "").strip():
        libraries.append(Path(v))
    folders, notes = list(libraries), []
    if v := os.environ.get("RB_DOCUMENTS_DIR", "").strip():
        folders.append(Path(v))
    for lib in libraries:
        said = [paths.read_known(lib / "state" / f).get(k) for f, k in
                (("library.json", "documents"), ("papers.json", "folder"), ("backup.json", "destination"))]
        notes.append(Path(said[0]).expanduser() if said[0] else lib)
        said += [f.get("path") for f in paths.read_known(lib / "state" / "linked.json").get("folders") or []]
        folders += [Path(f).expanduser() for f in said if isinstance(f, str) and f]
    return notes, folders


def _same(path) -> str:
    """A folder in one way of writing it: with a slash at the end, or through a link, it is the same one."""
    return os.path.normcase(os.path.realpath(path))


def _starts(command: Path) -> str:
    """The program folder that a research-brain command starts when RB_DATA_DIR says nothing else; "" when it is not one."""
    try:
        text = command.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
    m = re.search(r'"([^"]*)[\\/]bin[\\/]shim\.py"' if os.name == "nt" else r'APP_DIR="(/[^"]*)"', text)
    return (os.path.expandvars(m[1]) if os.name == "nt" else m[1]) if m and "shim.py" in text else ""


def _with_sudo(app: Path) -> None:
    """Installed with `sudo -E`, the program belongs to the administrator, and its command and entry are in the home of the
    account that typed it. Plain `sudo` names the administrator's home instead: go by the account's when its command starts this copy."""
    def ours(home) -> bool:
        return any((there := _starts(Path(home) / ".local" / "bin" / n)) and _same(there) == _same(app) for n in ("research-brain", KEPT))
    uid = os.environ.get("SUDO_UID", "")
    if os.name == "nt" or not uid.isdigit() or ours(Path.home()):
        return
    import pwd
    try:
        home = pwd.getpwuid(int(uid)).pw_dir
    except (KeyError, OverflowError):
        return
    if ours(home):
        os.environ["HOME"] = home


def _uv_tool() -> tuple[list[str], str]:
    """The command that removes a copy made by `uv tool install`, and its folder; nothing when there is none."""
    uv = updates.find_program("uv")
    if not uv:
        return [], ""
    try:
        r = subprocess.run([uv, "tool", "dir"], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30,
                           **procs.popen_kwargs())
    except (OSError, subprocess.SubprocessError):
        return [], ""
    folder = Path(r.stdout.strip()) / "research-brain"
    return ([uv, "tool", "uninstall", "research-brain"], str(folder)) if r.stdout.strip() and folder.is_dir() else ([], "")


def _stop_at_login(folders: list[str]) -> None:
    """macOS: what scripts/install_launchd.sh set up, when it runs a program in one of these folders or one that is gone. First of
    all: launchd starts the server again when it is quit."""
    if sys.platform != "darwin":
        return
    left = []
    for kind in ("server", "backup"):
        try:
            runs = plistlib.loads((Path.home() / "Library" / "LaunchAgents" / f"com.research_brain.{kind}.plist").read_bytes())["ProgramArguments"][1]
        except Exception:  # noqa: BLE001  (none, or not one of ours)
            left.append(f"--no-{kind}")
            continue
        if os.path.exists(runs) and not any(_same(runs).startswith(_same(f) + os.sep) for f in folders):
            left.append(f"--no-{kind}")
    if len(left) < 2:
        subprocess.run(["bash", str(paths.app_root() / "scripts" / "install_launchd.sh"), "--uninstall", *left], stdin=subprocess.DEVNULL)


def _others_schedule(app: Path, other) -> bool:
    """Whether the nightly backup is another copy's: it runs that one's launcher, or (set up by an earlier version) the command that goes to it."""
    text = backup.scheduled()
    m = re.search(r'"([^"]+)[\\/]bin[\\/]shim\.py"|([^\s"<>]+)[\\/]bin[\\/]shim\.py', text)
    if m:
        there = m[1] or m[2]
        return _same(there) != _same(app) and os.path.isfile(os.path.join(there, "current.json"))
    return bool(text and other)


def _end_schedule() -> list[list[str]]:
    """The nightly backup: taken away here on Linux; on Windows, the command that does it."""
    if os.name == "nt":
        return [["schtasks", "/Delete", "/TN", backup.TASK, "/F"]] if backup.scheduled() else []
    if (backup._units() / "research-brain-backup.timer").exists():
        print(backup.schedule(False), flush=True)
    return []


def cmd_uninstall(a) -> int:
    app = slots.app_dir()
    if updates.how_installed() == "checkout":
        print(f"This copy runs from a source checkout. To remove it, delete the folder {paths.app_root()}, unless your library is in "
              "it (research-brain where shows that).", file=sys.stderr)
        return 1
    if os.name != "nt" and app.exists() and (owner := app.stat().st_uid) != os.geteuid():
        print(f"Nothing was removed: the copy in {app.parent} " + (
              f"was installed with sudo. Remove it with sudo too:  sudo {Path.home()}/.local/bin/research-brain uninstall" if owner == 0 else
              f"belongs to another account of this computer (number {owner}). Run this as that one, without sudo."), file=sys.stderr)
        return 1
    _with_sudo(app)
    uv_tool, uv_folder = _uv_tool()
    commands = [uv_tool] if uv_tool else []
    if not commands and not os.path.lexists(app):
        print("The installer did not put this copy here: remove it with the program you installed it with (for example "
              "pip uninstall research-brain).", file=sys.stderr)
        return 1
    try:
        notes, yours = _yours()
    except paths.Unreadable as e:
        print(f"Nothing was removed: {e} research brain can't tell whether a folder of yours is among the program's files. "
              + ("Close the other program, or let your cloud folder finish" if e.held else "Put back an earlier copy of it; if there is "
                 f"none, {paths.WITHOUT.get(e.path.name, 'delete it')}") + ". Then run this again.", file=sys.stderr)
        return 1
    from .snapshots import _inside
    if inside := next((f for f in yours if _inside(f, app)), None):
        print(f"Nothing was removed: {inside} is a folder of yours, and it is in the program's own folder, {app}. Move it out of "
              "there, then run this again. (If you install research brain later, it says how to tell it the new place.)", file=sys.stderr)
        return 1
    _stop_at_login([str(app), *([uv_folder] if uv_folder else [])])
    for _ in range(20 if sys.platform == "darwin" else 1):  # (just told to stop)
        if not (busy := _running()):
            break
        time.sleep(0.5)
    if busy:
        print("Nothing was removed: research brain is running. Quit it first: it stops within a few minutes of closing its last "
              "window, or at once with Ctrl+C where research-brain serve runs. Then run this again.", file=sys.stderr)
        return 1
    extras = [str(p) for n in EXTRAS if (p := paths.user_data_dir() / n).is_dir()]
    said = "Your library and settings are left as they were" + (": " + ", ".join(map(str, notes)) if notes else "") + "."
    if extras:
        said += "\nPrograms you added in Settings are left too. If you don't want them, delete:\n  " + "\n  ".join(extras)
    bin_ = Path.home() / ".local" / "bin"
    command, kept = bin_ / ("research-brain.cmd" if os.name == "nt" else "research-brain"), bin_ / KEPT
    files = [str(f) for f in (command, kept) if (there := _starts(f)) and _same(there) == _same(app)]
    ours = str(command) in files
    other = _starts(kept if ours else command)
    if not other or _same(other) == _same(app) or not (Path(other) / "current.json").is_file():
        other = None
    else:
        data = os.path.dirname(other)
        other = {"command": str(command), "kept": str(kept) if ours else "", "data": data, "entry": launcher.has_entry()}
        if ours:
            files.remove(str(command))
        said += (f"\nAnother copy of research brain is in {data}, with settings and a library of its own. The research-brain command "
                 f"opens that one{' again' if ours else ''}, and the app's entry stays with it.")
    if others := _others_schedule(app, other):
        said += "\nThe nightly backup is the other copy's, and stays."
    if os.name == "nt":
        commands += [] if others else _end_schedule()
        files += [] if other else [str(launcher.windows_shortcut_path())]
    plan = {"app": str(fsio.long(app, always=True)), "commands": commands, "files": files, "other": other, "wait": 30 if os.name == "nt" else 0,
            "said": said, "window": os.name == "nt" and os.environ.get("RB_NO_ALERT") != "1"}
    cmd = [updates._base_python(), "-I", "-S", "-c", Path(__file__).with_name("uninstall_run.py").read_text(encoding="utf-8"), json.dumps(plan)]
    if os.name != "nt" and not others:  # (the first that goes: from here on nothing is needed that a full disk refuses)
        _end_schedule()
    if os.name != "nt" and not other:
        try:
            print(launcher._mac_app(True) if sys.platform == "darwin" else launcher._linux_desktop(True), flush=True)
        except OSError as e:  # (made by another account, say)
            print(f"The app's entry could not be removed, so delete it yourself: {e}", file=sys.stderr)
    if os.name != "nt":
        os.execv(cmd[0], cmd)
    subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     **launcher._detached())
    print(f"research brain is being removed: that takes up to a minute, and a message says so if something is in the way.\n{said}")
    return 0
