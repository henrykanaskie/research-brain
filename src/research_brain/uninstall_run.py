"""Deletes the program for `research-brain uninstall` (app/uninstall.py). Run on its own by the Python beneath research
brain's: the one research brain runs in is among what goes, and on Windows a running program can't delete itself. Standard
library only, and handed over whole, as this text and the plan: writing a file fails on a full disk, which is when people
uninstall.

    python -I -S -c "(uninstall_run.py)" "(the plan, in JSON)"

The plan: "app" (the program's folder), "commands" (run first), "files" (deleted last: the research-brain command and the
Start menu entry), "wait" (seconds in which a program still using the folder may end; 0 where one in use can be deleted:
macOS and Linux), "other" (another install of research brain, or null: "kept", its command, which takes the place of
"command" unless it is ""; "data", its data folder; "entry", whether the app's entry is to be made again, for it), "said"
(what to say at the end), "window" (say trouble in a message box: Windows, where this runs after the command has returned).

Only what the installer puts there is deleted, by its names: anything else in the folder is left, and said. A link is taken
away itself, never what it leads to.
"""
import errno
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import time

VERSION = re.compile(r"\.?[0-9A-Za-z][0-9A-Za-z._+-]*")
RUNTIME = re.compile(r"\.?env-[0-9a-f]{8,64}(\..*)?")
IN_BIN = re.compile(r"shim\.py|\.shim\.py\.tmp|icon\.ico|icon-512\.png")
IN_APP = re.compile(r"(current|back)\.json|\.(current|back)\.json\..*\.tmp")
CLUTTER = (".DS_Store", "desktop.ini", "Thumbs.db")  # what a file window leaves in a folder it showed


def is_link(path):
    """A symbolic link, or a Windows junction."""
    try:
        st = os.lstat(path)
    except OSError:
        return False
    return stat.S_ISLNK(st.st_mode) or getattr(st, "st_reparse_tag", 0) == 0xA0000003


class Removal:
    def __init__(self):
        self.failed, self.left, self.linked = [], [], []

    def gone(self, path):
        """Delete a file, a folder with all that is in it, or a link itself."""
        try:
            if is_link(path):
                to = os.path.realpath(path)
                os.unlink(path)
                if os.path.exists(to):
                    self.linked.append(to)
            elif os.path.isdir(path):
                shutil.rmtree(path, onerror=self._again)
            elif os.path.lexists(path):
                os.unlink(path)
        except OSError as e:
            self.failed.append(f"{path}: {e.strerror or e}")

    def _again(self, fn, path, info):
        """Windows deletes no file that is marked read-only."""
        try:
            if os.name == "nt" and not is_link(path):
                os.chmod(path, stat.S_IWRITE)
                fn(path)
                return
        except OSError:
            pass
        # (a folder that is not empty: what could not be deleted in it is named already)
        if not isinstance(info[1], FileNotFoundError) and getattr(info[1], "errno", 0) != errno.ENOTEMPTY:
            self.failed.append(f"{path}: {getattr(info[1], 'strerror', '') or info[1]}")

    def folder(self, path, each):
        """What `each` deletes in a folder, then the folder, unless something is left in it."""
        if is_link(path):
            return self.gone(path)
        if not os.path.isdir(path):
            return
        for name in sorted(os.listdir(path)):
            each(name, os.path.join(path, name))
        rest = os.listdir(path)
        if all(n in CLUTTER for n in rest):
            for n in rest:
                self.gone(os.path.join(path, n))
            try:
                os.rmdir(path)
            except OSError as e:
                self.failed.append(f"{path}: {e.strerror or e}")

    def named(self, names):
        """For folder(): delete what has such a name, and leave the rest."""
        def each(name, path):
            if names.fullmatch(name):
                self.gone(path)
            elif name not in CLUTTER:
                self.left.append(path)
        return each

    def version(self, name, path):
        if VERSION.fullmatch(name) and (is_link(path) or os.path.isdir(path)):
            self.folder(path, self.named(re.compile(r"research_brain(-.*\.(dist-info|data))?")))
        elif name not in CLUTTER:
            self.left.append(path)

    def app(self, path):
        def each(name, inside):
            if name == "runtimes":
                self.folder(inside, self.named(RUNTIME))
            elif name == "versions":
                self.folder(inside, self.version)
            elif name == "bin":
                self.folder(inside, self.named(IN_BIN))
            elif IN_APP.fullmatch(name):
                self.gone(inside)
            elif name not in CLUTTER:
                self.left.append(inside)
        self.folder(path, each)


def free(app, wait):
    """Whether no program uses the runtimes. Windows doesn't rename the folder of a program that runs: each gets another name
    here, or, when one can't, all keep theirs, and nothing was removed."""
    folder = os.path.join(app, "runtimes")
    done, end = [], time.monotonic() + wait
    if is_link(app) or is_link(folder) or not os.path.isdir(folder):
        return True
    for name in os.listdir(folder):
        old, new = os.path.join(folder, name), os.path.join(folder, f".{name}.gone")
        if name.startswith(".") or not RUNTIME.fullmatch(name) or is_link(old):
            continue
        Removal().gone(new)  # (left by a removal that was cut short)
        while True:
            try:
                os.rename(old, new)
                done.append((old, new))
                break
            except OSError:
                if time.monotonic() > end:
                    for o, n in done:
                        put_back(n, o)
                    return False
                time.sleep(0.25)
    return True


def put_back(new, old):
    for i in range(40):  # (Windows: a scanner may hold it for a moment)
        try:
            return os.replace(new, old)
        except OSError:
            if i == 39:
                raise
            time.sleep(0.25)


def run(cmd, env=None):
    """"" when the command did its work, else what it said."""
    try:
        out = subprocess.run(cmd, stdin=subprocess.DEVNULL, capture_output=True, text=True, errors="replace", timeout=120, env=env,
                             creationflags=0x08000000 if os.name == "nt" else 0)
    except (OSError, subprocess.SubprocessError) as e:
        return str(e)
    return (out.stderr or out.stdout).strip()[-300:] or f"exit code {out.returncode}" if out.returncode else ""


def main(plan):
    """(exit code, what to say, whether there is something to do or to know)"""
    app, other, r = plan["app"], plan["other"], Removal()
    if plan["wait"] and not free(app, plan["wait"]):
        return 1, ("Nothing was removed: a program is still using research brain's files. Close research brain, wait a few minutes, "
                   "and run research-brain uninstall again."), True
    for cmd in plan["commands"]:
        if trouble := run(cmd):
            r.failed.append(f"{' '.join(cmd)}: {trouble}")
    r.app(app)
    if other and other["kept"]:  # (not sooner: cut short, the next uninstall would take the other one away)
        try:
            put_back(other["kept"], other["command"])
        except OSError as e:
            r.failed.append(f"{other['command']}: {e.strerror or e}")
    for f in plan["files"]:
        try:
            os.unlink(f)
        except FileNotFoundError:
            pass
        except OSError as e:
            r.failed.append(f"{f}: {e.strerror or e}")
    said = []
    if r.failed:
        said.append("research brain was not removed completely, and does not start any more. This did not work:\n  " + "\n  ".join(map(plain, r.failed[:10]))
                    + (f"\n  and {len(r.failed) - 10} more" if len(r.failed) > 10 else "")
                    + "\nDelete what is named here yourself, or run the installer again and then research-brain uninstall.")
    else:
        said.append("research brain is removed.")
    if r.left:
        said.append("Left as it was, because it is not part of the program:\n  " + "\n  ".join(map(plain, r.left)))
    if r.linked:
        said.append("The program's folder had a link to this, which is the rest of the program. Delete it yourself, once you have seen "
                    "that nothing of yours is in it:\n  " + "\n  ".join(map(plain, r.linked)))
    said.append(plan["said"])
    undone = ""
    if other and other["entry"]:
        env = {k: v for k, v in os.environ.items() if k not in ("RB_SLOT_INSTALL", "PYTHONPATH", "RB_VAULT", "RB_PROFILE")}
        env |= {"RB_DATA_DIR": other["data"], "PATH": os.pathsep.join([os.path.dirname(other["command"]), env.get("PATH", "")])}
        undone = run([other["command"], "install-app"], env)
    if undone:
        said.append(f"The app's entry may not open that copy. To make it again: research-brain install-app. (It said: {undone})")
    return (1 if r.failed else 0), "\n".join(said), bool(r.failed or r.left or r.linked or undone)


def plain(path):
    """A path as people read it (app/fsio.py long)."""
    return path[4:] if path.startswith("\\\\?\\") and not path.startswith("\\\\?\\UNC\\") else path


if __name__ == "__main__":
    job = json.loads(sys.argv[1])
    os.chdir(os.path.abspath(os.sep))  # out of every folder that goes
    code, text, tell = main(job)
    if sys.stdout is not None:
        sys.stdout.reconfigure(errors="backslashreplace")
        print(text, flush=True)
    if job["window"] and tell:
        import ctypes
        ctypes.windll.user32.MessageBoxW(None, text, "research brain", 0x40 if not code else 0x10)
    sys.exit(code)
