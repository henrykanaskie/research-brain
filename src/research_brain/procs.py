"""Starting and stopping the AI agent CLIs the same way on macOS, Linux and Windows.

Three things differ on Windows:

1. Most agent CLIs are npm packages, installed as `claude.cmd`, `codex.cmd` and so on. Windows runs a .cmd
   through cmd.exe, which re-parses its arguments: a `"`, `%`, `&` or a newline in one (a system prompt,
   or a request some CLIs take on the command line) would be cut short or run as a command. npm's shims
   only start Node with a script, so `resolve()` reads the shim and runs Node with that script directly;
   cmd.exe never sees the arguments. A batch file it can't read is refused when an argument holds one
   of those characters, rather than run unsafely.
2. A process can't lead a POSIX session, so it starts in its own process group with no console window.
3. Killing a .cmd kills cmd.exe but not the Node process it started, so `kill_tree()` uses `taskkill /T`.
4. Windows forgets who started a program once that one has ended, so `start()` puts an AI program in a job: what it
   starts is in the job too, and ends with it.
"""
from __future__ import annotations

import os
import re
import shutil
import signal
import subprocess
import sys
import threading
from pathlib import Path

WINDOWS = sys.platform == "win32"

# what cmd.exe would act on inside an argument (quotes, variables, delayed expansion, operators, lines)
_CMD_UNSAFE = re.compile(r'["%!^&|<>()\r\n]')
# npm / pnpm / yarn cmd-shims: ..."%dp0%\node_modules\pkg\cli.js" %*   (also %~dp0, and .cjs / .mjs)
_SHIM_SCRIPT = re.compile(r'"%~?dp0%?\\?([^"%]+?\.(?:c|m)?js)"', re.I)
_SHIM_EXE = re.compile(r'"%~?dp0%?\\?([^"%]+?\.exe)"\s+%\*', re.I)


def install_dirs() -> list[Path]:
    """Where agent CLIs usually land when they aren't on the PATH this app was started with."""
    home = Path.home()
    dirs = [home / ".local/bin", home / ".npm-global/bin", home / ".bun/bin", home / ".volta/bin", home / "bin"]
    if WINDOWS:
        env = os.environ
        for base, sub in (("APPDATA", "npm"), ("LOCALAPPDATA", "Microsoft/WinGet/Links"),
                          ("LOCALAPPDATA", "pnpm"), ("LOCALAPPDATA", "Programs/claude"), ("USERPROFILE", "scoop/shims")):
            if env.get(base):
                dirs.append(Path(env[base]) / sub)
        dirs += [home / ".claude/local", home / ".volta/bin"]
    elif sys.platform == "darwin":
        dirs += [Path("/opt/homebrew/bin"), Path("/usr/local/bin"), home / ".homebrew/bin"]
    else:
        dirs += [Path("/usr/local/bin"), Path("/usr/bin"), Path("/snap/bin"), home / ".local/share/pnpm",
                 Path("/home/linuxbrew/.linuxbrew/bin")]
    return dirs


def exe_names(name: str) -> list[str]:
    """`name` as it would be spelled on disk here (Windows: name.exe, name.cmd, name.bat)."""
    if WINDOWS and not name.lower().endswith((".exe", ".cmd", ".bat")):
        return [f"{name}.exe", f"{name}.cmd", f"{name}.bat", name]
    return [name]


def runnable(p: str) -> bool:
    return bool(p) and os.path.isfile(p) and (WINDOWS or os.access(p, os.X_OK))


class UnsafeCommand(ValueError):
    """A Windows batch file would receive arguments cmd.exe could misread."""


def _node_for(shim: Path) -> str | None:
    local = shim.parent / "node.exe"
    if local.is_file():
        return str(local)
    return shutil.which("node")


def resolve(cmd: list[str]) -> list[str]:
    """`cmd` ready to start. On Windows a .cmd/.bat npm shim becomes `node <its script> ...args`."""
    if not WINDOWS or not cmd:
        return list(cmd)
    exe = cmd[0]
    low = exe.lower()
    if not low.endswith((".cmd", ".bat", ".exe", ".com")):
        # a Python script (RB_*_BIN may point at one): Windows ignores #! lines, so run it with Python
        if low.endswith(".py") or _python_shebang(exe):
            return [_python_shebang(exe) or sys.executable, exe, *cmd[1:]]
        return list(cmd)
    if not low.endswith((".cmd", ".bat")):
        return list(cmd)
    shim = Path(exe)
    try:
        text = shim.read_text(encoding="utf-8", errors="replace")
    except OSError:
        text = ""
    m = _SHIM_SCRIPT.search(text)
    if m:
        script = (shim.parent / m.group(1).replace("\\", os.sep)).resolve()
        node = _node_for(shim)
        if node and script.is_file():
            return [node, str(script), *cmd[1:]]
    m = _SHIM_EXE.search(text)
    if m:
        target = (shim.parent / m.group(1).replace("\\", os.sep)).resolve()
        if target.is_file():
            return [str(target), *cmd[1:]]
    if any(_CMD_UNSAFE.search(a or "") for a in cmd[1:]):
        raise UnsafeCommand(
            f"{shim.name} is a batch file research_brain can't run safely with this request on Windows. "
            "Install the agent's standalone .exe if it has one, or reinstall it with npm.")
    return list(cmd)


def _python_shebang(path: str) -> str:
    """The interpreter a `#!...python...` first line names, when that file exists ("" otherwise)."""
    try:
        with open(path, "rb") as f:
            first = f.readline(512).decode("utf-8", "replace").strip()
    except OSError:
        return ""
    if not first.startswith("#!") or "python" not in first.lower():
        return ""
    interp = first[2:].strip().split()[0] if first[2:].strip() else ""
    if interp.endswith("env"):
        return sys.executable
    return interp if os.path.isfile(interp) else sys.executable


def popen_kwargs() -> dict:
    """Start the process as the leader of its own group, so it and its children can be stopped together."""
    if WINDOWS:
        return {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP | getattr(subprocess, "CREATE_NO_WINDOW", 0)}
    return {"start_new_session": True}


def _windows_calls():
    """(kernel32, ntdll)"""
    import ctypes
    return ctypes.WinDLL("kernel32", use_last_error=True), ctypes.WinDLL("ntdll")


class _Job:
    """A Windows job object. Windows ends the programs in it when its last handle is closed, so also when research brain ends."""
    KILL_ON_CLOSE, BREAKAWAY_OK = 0x2000, 0x800  # (a program that asks to leave the job may, or its start would fail)
    EXTENDED_LIMITS = 9

    def __init__(self):
        import ctypes as c
        self._kernel, self._nt = _windows_calls()
        k, self._handle, self._lock = self._kernel, None, threading.Lock()
        k.CreateJobObjectW.argtypes, k.CreateJobObjectW.restype = [c.c_void_p, c.c_wchar_p], c.c_void_p
        k.SetInformationJobObject.argtypes = [c.c_void_p, c.c_int, c.c_void_p, c.c_uint32]
        k.AssignProcessToJobObject.argtypes = [c.c_void_p, c.c_void_p]
        k.TerminateJobObject.argtypes = [c.c_void_p, c.c_uint32]
        k.CloseHandle.argtypes = self._nt.NtResumeProcess.argtypes = [c.c_void_p]
        self._handle = k.CreateJobObjectW(None, None)
        limits = self.limits()
        if not self._handle or not k.SetInformationJobObject(self._handle, self.EXTENDED_LIMITS, c.byref(limits), c.sizeof(limits)):
            self.end()
            raise OSError("no job object")

    @classmethod
    def limits(cls):
        """JOBOBJECT_EXTENDED_LIMIT_INFORMATION"""
        import ctypes as c

        class Limits(c.Structure):
            _fields_ = [("process_time", c.c_int64), ("job_time", c.c_int64), ("flags", c.c_uint32), ("min_set", c.c_size_t),
                        ("max_set", c.c_size_t), ("processes", c.c_uint32), ("affinity", c.c_size_t), ("priority", c.c_uint32),
                        ("scheduling", c.c_uint32), ("io", c.c_uint64 * 6), ("memory", c.c_size_t * 4)]
        return Limits(flags=cls.KILL_ON_CLOSE | cls.BREAKAWAY_OK)

    def add(self, process) -> bool:
        return bool(self._kernel.AssignProcessToJobObject(self._handle, int(process)))

    def resume(self, process) -> bool:
        return self._nt.NtResumeProcess(int(process)) >= 0

    def end(self) -> None:
        """Stop what is in it. Once: the number of a closed handle can be another one's."""
        with self._lock:
            handle, self._handle = self._handle, None
        if handle:
            self._kernel.TerminateJobObject(handle, 1)
            self._kernel.CloseHandle(handle)

    def __del__(self):
        try:
            self.end()
        except Exception:  # noqa: BLE001  (half made, or Python is ending)
            pass


def start(cmd: list[str], **kw) -> subprocess.Popen:
    """Start an AI program, which kill_tree() stops with all that it started. On Windows it is put in a job before it runs its
    first line, so nothing it starts is missed; where that fails it is started without one."""
    cmd = resolve(cmd)
    how = {**popen_kwargs(), **kw}
    if not WINDOWS:
        return subprocess.Popen(cmd, **how)
    try:
        job = _Job()
    except (OSError, AttributeError, ImportError):
        return subprocess.Popen(cmd, **how)
    proc = subprocess.Popen(cmd, **{**how, "creationflags": how["creationflags"] | 0x4})  # CREATE_SUSPENDED
    process = getattr(proc, "_handle", None)
    if process is None:  # (a test's stand-in)
        return proc
    joined = going = False
    try:
        joined = job.add(process)
        going = job.resume(process)
    except (OSError, ValueError):
        pass
    if not going:  # it never ran: once more, the plain way
        proc.kill()
        proc.wait()
        for pipe in (proc.stdin, proc.stdout, proc.stderr):
            if pipe:
                pipe.close()
        return subprocess.Popen(cmd, **how)
    if joined:
        proc.rb_job = job
    return proc


def kill_tree(proc: subprocess.Popen) -> None:
    """Stop the process and everything it started. Never raises. What a process that has ended by itself left running
    is stopped too; on Windows only when start() started it."""
    _kill_tree(proc)
    if job := getattr(proc, "rb_job", None):
        job.end()


def _kill_tree(proc: subprocess.Popen) -> None:
    if WINDOWS and proc.poll() is not None:
        return
    try:
        if WINDOWS:
            subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"], capture_output=True, timeout=10,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        else:
            os.killpg(proc.pid, signal.SIGKILL)
    except (OSError, ProcessLookupError, subprocess.SubprocessError):
        pass
    try:
        if proc.poll() is None:
            proc.kill()
    except OSError:
        pass

