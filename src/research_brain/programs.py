"""Finding the programs research brain starts: one place, the same answer Terminal gives.

The problem: an app started from the Dock, the Start menu or a desktop launcher never runs the shell's startup
files, so on macOS and Linux it gets a PATH of four system folders. Whatever the user installed themselves
(Homebrew, npm, nvm, conda, pipx) is on the PATH their shell builds, not on the app's. The app used to make up
for that with lists of likely folders, kept in three places; a program anywhere else was "not installed".

What this module does instead:

  adopt()     Once per process, ask the user's own login shell for its PATH and add its folders (and the
              well-known install folders, as before) to this process's PATH. From then on shutil.which, every
              lookup below and every program the app starts (a CLI whose first line is `#!/usr/bin/env node`
              needs node) see what Terminal sees. Windows has no such gap: the PATH there belongs to the
              account, so only the install folders are added. RB_SHELL_PATH=0 skips the shell (tests).
  find()      Where one program is: the path the user chose by hand (set_path, kept in the app settings as
              "program_paths"), else an environment variable for it, else the PATH, else the install folders,
              else beside the real `node` (npm puts a global package's programs next to its node, and a
              Homebrew node is a link into its own folder).
  report()    The same, with where it was looked for: what Settings shows, so "not found" is never the whole
              story and never a guess presented as a fact.
  refresh()   Ask the shell again (after installing something while the app is open).

The shell is run with a short timeout and its output is read between two markers, so startup files that print
or wait for input cost a few seconds at most and never break the lookup: the install folders remain.
"""
from __future__ import annotations

import glob
import os
import shutil
import subprocess
import sys
import threading
from pathlib import Path
from typing import Callable, Iterable

from . import procs

SETTING = "program_paths"
SHELL_TIMEOUT = 8.0
_MARK = ("__RB_PATH_START__", "__RB_PATH_END__")

_lock = threading.RLock()
_state: dict = {"adopted": False, "shell": [], "shell_note": "", "base": None}


# ---------------------------------------------------------------- the user's PATH
def _ask_shell() -> tuple[list[str], str]:
    """(folders of the login shell's PATH, a note when it could not be asked)."""
    if procs.WINDOWS:
        return [], ""
    if os.environ.get("RB_SHELL_PATH", "").strip() == "0":
        return [], "not asked (RB_SHELL_PATH=0)"
    shell = os.environ.get("SHELL", "").strip() or ("/bin/zsh" if sys.platform == "darwin" else "/bin/sh")
    if not procs.runnable(shell):
        return [], f"the shell {shell} can't be started"
    # -i and -l: the PATH is built in the files a login shell and an interactive shell read (.zprofile, .zshrc,
    # .bash_profile, .bashrc, config.fish); plain sh knows neither flag's files and takes -c alone
    flags = ["-c"] if Path(shell).name in ("sh", "dash") else ["-ilc"]
    cmd = [shell, *flags, f'printf "%s%s%s" "{_MARK[0]}" "$PATH" "{_MARK[1]}"']
    try:
        out = subprocess.run(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                             timeout=SHELL_TIMEOUT, start_new_session=True, cwd=str(Path.home()),
                             env={**os.environ, "TERM": "dumb"}).stdout.decode("utf-8", "replace")
    except subprocess.TimeoutExpired:
        return [], f"{Path(shell).name} did not answer in {SHELL_TIMEOUT:.0f} seconds"
    except OSError as e:
        return [], f"{Path(shell).name} could not be started ({e})"
    a, b = out.rfind(_MARK[0]), out.rfind(_MARK[1])
    if a < 0 or b < a:
        return [], f"{Path(shell).name} gave no PATH"
    return [d for d in out[a + len(_MARK[0]):b].split(os.pathsep) if d.startswith("/")], ""


def _dedupe(dirs: Iterable[str]) -> list[str]:
    seen, out = set(), []
    for d in dirs:
        d = str(d)
        if d and d not in seen:
            seen.add(d)
            out.append(d)
    return out


def adopt(again: bool = False) -> None:
    """Make this process's PATH the user's: its own, then the login shell's, then the install folders that
    exist. Runs once; `again` asks the shell anew. Safe to call from any thread."""
    with _lock:
        if _state["adopted"] and not again:
            return
        if _state["base"] is None:
            _state["base"] = os.environ.get("PATH", "")
        shell, note = _ask_shell()
        _state.update(adopted=True, shell=shell, shell_note=note)
        extra = [str(d) for d in procs.install_dirs() if d.is_dir()]
        os.environ["PATH"] = os.pathsep.join(_dedupe([*_state["base"].split(os.pathsep), *shell, *extra]))


def adopt_in_background() -> None:
    """Start adopt() without holding up the caller (app startup): the first find() waits for it."""
    threading.Thread(target=adopt, name="rb-shell-path", daemon=True).start()


def refresh() -> None:
    adopt(again=True)


# ---------------------------------------------------------------- one program
def chosen() -> dict[str, str]:
    """The paths the user picked by hand, by program name."""
    from . import paths
    got = paths.load_settings().get(SETTING)
    return {str(k): str(v) for k, v in got.items() if isinstance(v, str) and v} if isinstance(got, dict) else {}


def set_path(name: str, path: str) -> None:
    """Remember `path` for `name` ("" forgets it). ValueError when it is not a program that can be started."""
    from . import paths
    path = os.path.expanduser(str(path or "").strip())
    if path and not procs.runnable(path):
        raise ValueError(f"{path} is not a program this computer can start." if os.path.exists(path)
                         else f"There is no file at {path}.")
    with _lock:
        all_ = chosen()
        if path:
            all_[name] = path
        else:
            all_.pop(name, None)
        paths.save_settings({SETTING: all_})


def _hidden() -> set[str]:
    """Programs that are not looked for on this computer ($RB_HIDE_PROGRAMS, names with commas between): for
    them only a path you chose or an environment variable names counts. The tests set it to every AI program
    (tests/conftest.py), so no test starts an AI the owner has installed and signed in to: a test run once
    asked Google for the owner's Antigravity models several hundred times."""
    return {n.strip() for n in os.environ.get("RB_HIDE_PROGRAMS", "").split(",") if n.strip()}


def _candidates(names: list[str], env_var: str, extra: Iterable[str]) -> list[tuple[str, str]]:
    """Every place to try, in order, as (path, how it was found)."""
    home = Path.home()
    out: list[tuple[str, str]] = []
    picked = chosen()
    for n in names:
        if picked.get(n):
            out.append((picked[n], "chosen by you"))
    if env_var and os.environ.get(env_var, "").strip():
        out.append((os.path.expanduser(os.environ[env_var].strip()), f"${env_var}"))
    if _hidden() & set(names):   # not looked for: only a path that was named counts (the tests, see _hidden)
        return [(p, how) for p, how in out if p]
    spelled = [nm for n in names for nm in procs.exe_names(n)]
    # every folder of the PATH in its order, not only the first hit: `accept` may turn that one down
    for d in os.environ.get("PATH", "").split(os.pathsep):
        out += [(os.path.join(d, nm), "on your PATH") for nm in spelled if d]
    for nm in spelled:
        out += [(str(d / nm), "in an install folder") for d in procs.install_dirs()]
        out += [(p, "in an nvm folder") for p in sorted(glob.glob(str(home / f".nvm/versions/node/*/bin/{nm}")), reverse=True)]
    for e in extra:
        for x in procs.exe_names(os.path.expanduser(e)):
            out += [(p, "in its own folder") for p in sorted(glob.glob(x), reverse=True)]
    node = shutil.which("node") or next((str(d / "node") for d in procs.install_dirs() if procs.runnable(str(d / "node"))), "")
    if node:  # the real node's folder: where `npm install -g` puts a package's programs
        out += [(str(Path(node).resolve().parent / nm), "beside node") for nm in spelled]
    return [(p, how) for p, how in out if p]


def find(names: str | Iterable[str], env_var: str = "", extra: Iterable[str] = (),
         accept: Callable[[str], bool] | None = None) -> str:
    """The first of `names` that can be started, or "". `accept(path)` can turn a find down (a different
    program of the same name)."""
    return report(names, env_var, extra, accept)["path"]


def report(names: str | Iterable[str], env_var: str = "", extra: Iterable[str] = (),
           accept: Callable[[str], bool] | None = None) -> dict:
    """{"path", "how", "searched", "shell_note", "refused"}: where the program is and how it was found, the
    folders that were looked in, why the shell's PATH is missing if it is, and same-named programs turned down."""
    adopt()
    names = [names] if isinstance(names, str) else list(names)
    refused: list[str] = []
    found, how = "", ""
    for p, h in _candidates(names, env_var, extra):
        if not procs.runnable(p):
            continue
        if accept is not None and not accept(p):
            if p not in refused:
                refused.append(p)
            continue
        found, how = p, h
        break
    with _lock:
        note = _state["shell_note"]
    searched = _dedupe([*os.environ.get("PATH", "").split(os.pathsep), *(str(d) for d in procs.install_dirs())])
    return {"path": found, "how": how, "searched": searched, "shell_note": note, "refused": refused}
