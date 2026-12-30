"""`research-brain uninstall`: takes the program away, and leaves the library, its settings and everything else of yours.

What goes: the app's entry (Applications, Start menu, app menu), the nightly backup and start at login if they were set up, a
copy that uv's `tool install` put there (versions before 2.9 were installed so), the version slots (app/slots.py) and the
`research-brain` command. app/uninstall_run.py deletes the last two, after this process: on macOS and Linux it takes its place,
on Windows it starts by itself and goes on when this one has ended.

Refused, with nothing changed: while research brain runs, and while a folder of yours is in the program's folder.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from . import backup, fsio, launcher, paths, procs, profiles, slots, updates

EXTRAS = ("manim-venv", "tinytex", "voice", "pyodide")  # in the data folder: programs that Settings downloaded


def _running(port: int) -> bool:
    """Whether a program of this install runs: its server, or on macOS and Linux anything started with its Python. (On Windows
    uninstall_run.free finds the rest.)"""
    if updates.in_progress() or launcher._status_ok(f"http://127.0.0.1:{port}"):
        return True
    if os.name == "nt":
        return False
    try:
        out = subprocess.run(["ps", "-axww", "-o", "pid=,args="], capture_output=True, text=True, errors="replace", timeout=20).stdout
        rows = [line.split(None, 1) for line in out.splitlines()]
    except (OSError, subprocess.SubprocessError):  # no ps (a small container)
        rows = []
        for p in Path("/proc").glob("[0-9]*/cmdline"):
            try:
                rows.append([p.parent.name, p.read_bytes().replace(b"\0", b" ").decode("utf-8", "replace")])
            except OSError:
                pass
    here = str(slots.runtimes_dir()) + os.sep
    return any(len(r) == 2 and r[0] != str(os.getpid()) and r[1].startswith(here) for r in rows)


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


def _command_files(app: Path) -> list[str]:
    """The research-brain command, when it is the one that starts this install."""
    f = Path.home() / ".local" / "bin" / ("research-brain.cmd" if os.name == "nt" else "research-brain")
    try:
        text = f.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    if os.name == "nt":
        ours = os.path.normcase(str(app / "bin" / "shim.py")) in os.path.normcase(os.path.expandvars(text))
    else:
        ours = "shim.py" in text and f'"{app}"' in text
    return [str(f)] if ours else []


def _uv_tool() -> list[str]:
    """The command that removes a copy made by `uv tool install`; [] when there is none."""
    uv = updates.find_program("uv")
    if not uv:
        return []
    try:
        r = subprocess.run([uv, "tool", "dir"], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30,
                           **procs.popen_kwargs())
    except (OSError, subprocess.SubprocessError):
        return []
    folder = r.stdout.strip()
    return [uv, "tool", "uninstall", "research-brain"] if folder and (Path(folder) / "research-brain").is_dir() else []


def _stop_at_login() -> None:
    """macOS: what scripts/install_launchd.sh set up. First of all: launchd starts the server again when it is quit."""
    if sys.platform != "darwin" or not list((Path.home() / "Library" / "LaunchAgents").glob("com.research_brain.*.plist")):
        return
    subprocess.run(["bash", str(paths.app_root() / "scripts" / "install_launchd.sh"), "--uninstall"], stdin=subprocess.DEVNULL)


def _end_schedule() -> list[list[str]]:
    """The nightly backup: taken away here on Linux; on Windows, the command that does it."""
    if os.name == "nt":
        there = subprocess.run(["schtasks", "/Query", "/TN", backup.TASK], capture_output=True, **procs.popen_kwargs()).returncode == 0
        return [["schtasks", "/Delete", "/TN", backup.TASK, "/F"]] if there else []
    units = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "systemd" / "user"
    if (units / "research-brain-backup.timer").exists():
        print(backup.schedule(False))
    return []


def cmd_uninstall(a) -> int:
    app = slots.app_dir()
    if updates.how_installed() == "checkout":
        print(f"This copy runs from a source checkout. To remove it, delete the folder {paths.app_root()}, unless your library is in "
              "it (research-brain where shows that).", file=sys.stderr)
        return 1
    commands = [c] if (c := _uv_tool()) else []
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
    _stop_at_login()
    for _ in range(20 if sys.platform == "darwin" else 1):  # (just told to stop)
        if not (busy := _running(a.port)):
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
    files = _command_files(app)
    commands += _end_schedule()
    if os.name == "nt":
        files.append(str(launcher.windows_shortcut_path()))
    else:
        try:
            print(launcher._mac_app(True) if sys.platform == "darwin" else launcher._linux_desktop(True), flush=True)
        except OSError as e:  # (made by another account, say)
            print(f"The app's entry could not be removed, so delete it yourself: {e}", file=sys.stderr)
    work = Path(tempfile.mkdtemp(prefix="rb-uninstall-"))
    run = shutil.copyfile(Path(__file__).with_name("uninstall_run.py"), work / "uninstall_run.py")
    (work / "plan.json").write_text(json.dumps({"app": str(fsio.long(app, always=True)), "commands": commands, "files": files,
                                                "wait": 30 if os.name == "nt" else 0, "said": said, "window": os.name == "nt"
                                                and os.environ.get("RB_NO_ALERT") != "1"}), encoding="utf-8")
    cmd = [updates._base_python(), "-I", "-S", str(run), str(work / "plan.json")]
    if os.name != "nt":
        os.execv(cmd[0], cmd)
    subprocess.Popen(cmd, cwd=str(work), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     **launcher._detached())
    print(f"research brain is being removed: that takes up to a minute, and a message says so if something is in the way.\n{said}")
    return 0
