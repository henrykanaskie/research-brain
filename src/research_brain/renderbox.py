"""The operating system's own sandbox around a program that runs a script an AI wrote (a Manim render, app/manim_api.py).

    wrap(cmd, work, readable, private) -> cmd      `cmd` inside the sandbox, or as it was where there is none

Inside it the program and everything it starts: write only in `work`; cannot read the user's home folder or `private`
(the library, the app's data folder) except `work` and `readable` (the rendering tools); have no network; and cannot
ask another program to act for them (no Apple events, no opening of apps).

  macOS     Seatbelt, through /usr/bin/sandbox-exec, which every Mac has
  Linux     bubblewrap (`bwrap`), when it is installed and may start
  Windows   nothing of the kind: the script's own check (manim_api.check_script) is all there is

kind() says which one is used here ("" for none).
"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

from . import programs

SANDBOX_EXEC = "/usr/bin/sandbox-exec"

# Everything is refused but this. The services are what drawing text and starting Python need: fonts, preferences,
# user names. Nothing here starts an app, sends an Apple event, or reaches the Keychain, the clipboard or the network.
_SEATBELT = """(version 1)
(deny default)
(allow process-exec*)
(allow process-fork)
(allow signal (target same-sandbox))
(allow process-info* (target same-sandbox))
(allow sysctl-read)
(allow ipc-posix-shm*)
(allow ipc-posix-sem*)
(allow mach-lookup
  (global-name "com.apple.fonts")
  (global-name "com.apple.FontObjectsServer")
  (global-name "com.apple.FontServer")
  (global-name "com.apple.system.opendirectoryd.libinfo")
  (global-name "com.apple.system.opendirectoryd.membership")
  (global-name "com.apple.logd")
  (global-name "com.apple.system.logger")
  (global-name "com.apple.system.notification_center"))
(allow file-read-metadata)
(allow file-read*)
(allow file-ioctl (literal "/dev/null") (literal "/dev/urandom") (literal "/dev/random"))
(allow file-write-data (literal "/dev/null") (literal "/dev/zero") (subpath "/dev/fd"))
"""


def _bwrap() -> str:
    exe = programs.find("bwrap") if sys.platform.startswith("linux") else ""
    return exe if exe and _bwrap_works(exe) else ""


_bwrap_started: set[str] = set()  # the ones seen starting (a failure is tried again: it can be put right)


def _bwrap_works(exe: str) -> bool:
    """False on a system that has bwrap and forbids the user namespaces it needs."""
    if exe in _bwrap_started:
        return True
    try:
        if subprocess.run([exe, "--ro-bind", "/", "/", "--unshare-all", "true"], capture_output=True, timeout=10).returncode:
            return False
    except (OSError, subprocess.SubprocessError):
        return False
    _bwrap_started.add(exe)
    return True


# Ubuntu since 24.04: 1 when AppArmor keeps the programs it has no rule for from making the namespaces a sandbox is
APPARMOR_LIMIT = Path("/proc/sys/kernel/apparmor_restrict_unprivileged_userns")
# and, on newer ones, its rule for bubblewrap: that starts, and what it holds may make no namespace of its own
APPARMOR_BWRAP = Path("/etc/apparmor.d/bwrap-userns-restrict")


def apparmor_limits() -> bool:
    try:
        return APPARMOR_LIMIT.read_text(encoding="ascii").strip() == "1"
    except (OSError, ValueError):
        return False


def refused_why(inner: bool = False) -> str:
    """Who stops bubblewrap here, and what the person can do. `inner`: it starts, and the sandbox runtime inside it is
    what is stopped."""
    if not apparmor_limits():
        return ("Something on this computer (its settings, or the container it runs in) forbids the user namespaces a "
                "sandbox is made of: whoever looks after it can allow them.")
    allow = "`sudo sysctl -w kernel.apparmor_restrict_unprivileged_userns=0`"
    if inner and APPARMOR_BWRAP.exists():
        allow += f" and `sudo apparmor_parser -R {APPARMOR_BWRAP}`"
    return (f"Ubuntu's AppArmor stops it. To allow it until the computer restarts, run {allow} in a terminal, then press "
            "Check again. That lifts this protection for every program, not only for research brain.")


def refused() -> str:
    """Why the bubblewrap that is installed does not start on this Linux ("" when it does, or there is none)."""
    exe = programs.find("bwrap") if sys.platform.startswith("linux") else ""
    return f"this system does not let it start. {refused_why()}" if exe and not _bwrap_works(exe) else ""


def kind() -> str:
    if sys.platform == "darwin":
        return "seatbelt" if os.access(SANDBOX_EXEC, os.X_OK) else ""
    return "bubblewrap" if _bwrap() else ""


def missing_note() -> str:
    """What the page says beside Render when nothing holds the script ("" when something does)."""
    if kind():
        return ""
    if sys.platform.startswith("linux"):
        no = refused()
        why = f"bubblewrap is installed, but {no}" if no else "Installing bubblewrap adds one (sudo apt install bubblewrap)."
    else:
        why = "Windows has none the app can use." if sys.platform == "win32" else ""
    return ("There is no sandbox around the script on this computer: it is checked first, but one that gets past the check "
            f"can read your files and reach the internet. {why} Read a script before you render it if it came from a paper "
            "you don't trust.").replace("  ", " ")


def _real(paths) -> list[str]:
    return list(dict.fromkeys(str(Path(p).resolve()) for p in paths if str(p).strip()))


def seatbelt_profile(work, readable, private) -> str:
    def rule(verb: str, items) -> str:
        subs = " ".join('(subpath "%s")' % p.replace("\\", "\\\\").replace('"', '\\"') for p in items)
        return f"({verb} {subs})\n" if subs else ""
    # the last rule that matches decides: the home folder is closed, then the work folder and the tools are opened
    return (_SEATBELT + rule("deny file-read-data", _real([Path.home(), *private]))
            + rule("allow file-read-data", _real([*readable, work])) + rule("allow file-write*", _real([work])))


def wrap(cmd: list[str], work, readable=(), private=()) -> list[str]:
    how = kind()
    if how == "seatbelt":
        return [SANDBOX_EXEC, "-p", seatbelt_profile(work, readable, private), *cmd]
    if how == "bubblewrap":
        args = [_bwrap(), "--unshare-all", "--die-with-parent", "--new-session", "--ro-bind", "/", "/", "--dev", "/dev",
                "--proc", "/proc", "--tmpfs", "/tmp", "--tmpfs", "/run",  # /run: the sockets of the session bus and Docker
                "--ro-bind-try", "/run/current-system", "/run/current-system"]  # (NixOS keeps its programs there)
        for p in _real([Path.home(), *private]):
            args += ["--tmpfs", p] if Path(p).is_dir() else []
        for p in _real(readable):
            args += ["--ro-bind-try", p, p]
        w = _real([work])[0]
        return [*args, "--bind", w, w, "--chdir", w, "--", *cmd]
    return list(cmd)
