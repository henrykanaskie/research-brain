"""Opt-in Agent Video Studio: runs the active CLI agent (Claude, Antigravity, or Codex) in a fresh temporary
scratch folder to generate a local MP4 video using local scripting tools (Python, matplotlib, Pillow, Manim,
ffmpeg, etc.). This is the one place in the app where an AI gets a shell.

Security model:
  - Separate from the chat, research and web adapters (agents/policy.py, agents/claude.py,
    agents/antigravity.py, agents/codex.py keep their no-tools lockdown).
  - Opt-in: off by default (app-level settings.json, `agent_video_studio`, never inside a library). Every render
    needs an explicit POST /api/video/studio/render.
  - A fresh 0o700 scratch folder outside the library, deleted in `finally`; only the finished video file
    (.mp4/.webm) is copied into <library>/manim/.
  - Claude on macOS, Linux and WSL2: the whole `claude` process runs inside Anthropic's sandbox runtime (`srt`,
    see srt_settings): it and every command it starts can write only in the scratch folder, cannot read the
    user's home folder, the library, its documents, papers and linked folders or the app's data folder, and
    reach only Anthropic's API and sign-in hosts. If the sandbox cannot start there is no render
    (sandbox_missing); nothing falls back to running outside it. The session is held to its tools
    (claude_cli.ToolGuard), and the environment is a short allowlist (_claude_env).
  - Claude on native Windows: there is no supported sandbox. The run is NOT confined (status "sandboxed": false)
    and the page says so in plain words; the same command line and environment otherwise.
  - Codex uses --sandbox workspace-write --cd <scratch>. Antigravity sets allowNonWorkspaceAccess=False,
    enableTerminalSandbox=True and a private home with only the sign-in linked.
  - What goes to the agent (the brief, the paper's text) passes the privacy check and is written to the send
    log first (agents.guard_send, purpose "video-studio"); a private paper is refused.
  - Process-group kill on cancel, or when the agent has stalled (no output and no file written in its folder
    for STALL_TIMEOUT seconds).
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from . import agents as agents_mod
from . import budget, claude_cli, fsio, manim_api, paths, privacy, procs, renderbox
from .agents import antigravity as agy_mod

SETTING_KEY = "agent_video_studio"
CODEX_KEY = "agent_video_studio_codex"  # turned on while Codex was chosen, so with what it can read said (reads_everything)
OPEN_KEY = "agent_video_studio_open"    # the same for Claude Code on Windows, which has no sandbox
SUPPORTED_BACKENDS = ("claude", "antigravity", "codex")
# A render is never stopped for taking long, only for having stalled: the agent said nothing and no file in its
# folder changed for STALL_TIMEOUT seconds. MAX_RUNTIME is the ceiling for one that keeps busy without ever finishing.
STALL_TIMEOUT = int(os.environ.get("RB_VIDEO_STUDIO_STALL", "600"))
MAX_RUNTIME = int(os.environ.get("RB_VIDEO_STUDIO_TIMEOUT", "10800"))
PAPER_FILE = "paper.md"
PAPER_CHARS = 400_000
MAX_LOG_LINES = 120

_job_lock = threading.Lock()
_active_proc: subprocess.Popen | None = None
_job_cancel = threading.Event()
_job: dict = {
    "running": False,
    "stage": "",
    "backend": "",
    "model": "",
    "started_at": 0.0,
    "elapsed": 0.0,
    "log": [],
    "vid": "",
    "url": "",
    "error": "",
    "done": False,
    "scratch": "",   # the folder the agent works in, while it runs (never sent to the page)
}


def reads_everything(backend_id: str) -> bool:
    """Codex's sandbox (workspace-write) holds what it writes and its internet, not what it reads (tried with its own
    `codex sandbox`, 0.180)."""
    return backend_id == "codex"


def _told_key(backend_id: str) -> str:
    """Where it is kept that you turned the studio on for an AI that nothing holds, having been told what it can do."""
    return CODEX_KEY if reads_everything(backend_id) else OPEN_KEY if backend_id == "claude" and not claude_sandboxed() else ""


def is_enabled(backend_id: str = "") -> bool:
    """True only when the user explicitly opted in via app settings; for one that nothing holds, having been told."""
    try:
        saved = paths.load_settings()
        return saved.get(SETTING_KEY) is True and (not (key := _told_key(backend_id)) or saved.get(key) is True)
    except Exception:
        return False


def set_enabled(enabled: bool, backend_id: str = "") -> bool:
    key = _told_key(backend_id)
    paths.save_settings({SETTING_KEY: True, **({key: True} if key else {})} if enabled else {SETTING_KEY: None, CODEX_KEY: None, OPEN_KEY: None})
    return is_enabled(backend_id)


def _studio_tmp_base() -> Path:
    base = claude_cli._private_base()
    if base is not None:
        sub = base / "video_studio"
        sub.mkdir(parents=True, exist_ok=True, mode=0o700)
        return sub
    sub = paths.user_data_dir() / "video-studio-tmp"
    sub.mkdir(parents=True, exist_ok=True, mode=0o700)
    return sub


def _studio_env(base_env: dict[str, str] | None = None) -> dict[str, str]:
    """Build an environment that exposes our managed Manim venv, imageio-ffmpeg, TinyTeX, and native Homebrew."""
    env = dict(base_env if base_env is not None else manim_api._augmented_env())
    extra_bins: list[str] = []

    venv_py = manim_api._venv_python(manim_api.managed_venv_dir())
    if venv_py.exists():
        extra_bins.append(str(venv_py.parent))
        ff = manim_api._imageio_ffmpeg_exe(venv_py)
        if ff:
            env["IMAGEIO_FFMPEG_EXE"] = ff
            env["FFMPEG_BINARY"] = ff
            ff_dir = str(Path(ff).parent)
            if ff_dir not in extra_bins:
                extra_bins.append(ff_dir)

    tex_dir, _ = manim_api._find_latex_bin_dir()
    if tex_dir:
        extra_bins.append(tex_dir)

    if extra_bins:
        cur = env.get("PATH", "")
        env["PATH"] = os.pathsep.join(extra_bins + ([cur] if cur else []))
    return env


# The built-in tools a Claude studio run has: a shell and the file tools. No web tool, no sub-agent, no MCP.
CLAUDE_TOOLS = ("Bash", "Read", "Write", "Edit", "Glob", "Grep")
# What a Claude studio run inherits of the app's environment: enough to start, sign in and reach its provider
# through the user's proxy. No token, key or other secret of the user's shell goes along.
CLAUDE_ENV_KEEP = ("PATH", "HOME", "USER", "LOGNAME", "SHELL", "LANG", "LC_ALL", "LC_CTYPE", "TZ", "TMPDIR",
                   "CLAUDE_CONFIG_DIR", "HTTP_PROXY", "HTTPS_PROXY", "NO_PROXY", "http_proxy", "https_proxy",
                   "no_proxy", "SSL_CERT_FILE", "NODE_EXTRA_CA_CERTS", "PKG_CONFIG_PATH", "IMAGEIO_FFMPEG_EXE",
                   "FFMPEG_BINARY")
# Windows keeps what a program needs to start at all there.
CLAUDE_ENV_KEEP_WINDOWS = ("SystemRoot", "SystemDrive", "COMSPEC", "PATHEXT", "USERPROFILE", "USERNAME", "APPDATA",
                           "LOCALAPPDATA", "ProgramData", "ProgramFiles", "ProgramFiles(x86)", "TEMP", "TMP",
                           "HOMEDRIVE", "HOMEPATH", "NUMBER_OF_PROCESSORS", "PROCESSOR_ARCHITECTURE", "windir")

# ---------------------------------------------------------------- the sandbox around Claude (macOS, Linux)
# The whole `claude` process, and so every command it starts and every file tool it has, runs inside Anthropic's
# sandbox runtime (`srt`, npm @anthropic-ai/sandbox-runtime: Seatbelt on macOS, bubblewrap on Linux and WSL2).
# Without it there is no render: no fallback runs Claude outside a sandbox on these systems. Native Windows has no
# supported sandbox; there the run is not sandboxed and the page says so (claude_sandboxed, status "sandboxed").
SRT_PACKAGE = "@anthropic-ai/sandbox-runtime"
SRT_SETTINGS = ".rb-srt-settings.json"
# The hosts the sandboxed process may reach: the model API and the two hosts sign-in refresh needs. Nothing else.
SRT_DOMAINS = ("api.anthropic.com", "claude.ai", "platform.claude.com")
# What of Claude's own folder (~/.claude) stays unreadable inside the sandbox: everything that holds earlier
# conversations, pasted text, logs or keys. The rest of it (settings, skills, plugins, caches) has to be readable:
# without it Claude Code 2.1.346 refuses every write, even inside the scratch folder.
CLAUDE_PRIVATE = ("projects", "history.jsonl", "file-history", "paste-cache", "sessions", "session-env", "tasks",
                  "jobs", "child-logs", "debug", "backups", "downloads", "shell-snapshots", "daemon.log", "ssh",
                  "telemetry", "todos", "plans", "transcripts")
_INSTALL = {
    "srt": f"the sandbox runtime (`npm install -g {SRT_PACKAGE}`)",
    "bwrap": "bubblewrap (`sudo apt-get install bubblewrap`)",
    "socat": "socat (`sudo apt-get install socat`)",
    "rg": "ripgrep (`sudo apt-get install ripgrep`)",
}


def claude_sandboxed() -> bool:
    """Whether a Claude studio run is inside an OS sandbox on this computer: everywhere but native Windows."""
    return os.name != "nt"


def _which(name: str) -> str:
    """A program of the sandbox (app/programs.py, the one finder). `srt` is taken only when it is the sandbox
    runtime's: Manim's Python has a subtitle tool of that name."""
    from . import programs
    if name == "srt":
        return programs.find("srt", "RB_SRT_BIN", accept=lambda p: "sandbox-runtime" in str(Path(p).resolve()))
    return programs.find(name)


def sandbox_missing() -> list[str]:
    """What has to be installed before Claude can run in its sandbox here, in words ([] when nothing, and on
    Windows, where there is no sandbox to start)."""
    if not claude_sandboxed():
        return []
    need = ["srt"] + (["bwrap", "socat", "rg"] if sys.platform.startswith("linux") else [])
    return [_INSTALL[n] for n in need if not _which(n)]


_sandbox_started: set[tuple[str, str]] = set()  # (sandbox runtime, Node) seen starting (a failure is tried again: it can be put right)


def _numbers(version: str) -> tuple[int, ...]:
    return tuple(int(n) for n in re.findall(r"\d+", version)[:3])


def _node_too_old(srt: str) -> str:
    """The sandbox runtime is a Node program, and its own package.json says from which Node on ("" when the one here
    is new enough, or nothing says)."""
    node = _which("node")
    try:
        package = json.loads((Path(srt).resolve().parents[1] / "package.json").read_text(encoding="utf-8"))
        need = re.search(r">=\s*(\d+(?:\.\d+)*)", package["engines"]["node"])[1]
        have = subprocess.run([node, "--version"], stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=20).stdout.strip()
        if not _numbers(have) or _numbers(have) >= _numbers(need):
            return ""
    except (OSError, ValueError, LookupError, TypeError, subprocess.SubprocessError):
        return ""
    return (f"The sandbox runtime needs Node.js {need} or newer, and finds {have.lstrip('v')} here ({node}). Install a newer "
            "one from https://nodejs.org, then press Check again. If you have one already, point at it with Locate beside "
            "Node.js in Settings › Checks › Setup check.")


def sandbox_blocked() -> str:
    """Why the sandbox, all of it installed, does not start on this computer ("" when it does), and what to do."""
    if not claude_sandboxed() or sandbox_missing():
        return ""
    srt = _which("srt")
    seen = (srt, _which("node"))
    if seen in _sandbox_started:
        return ""
    with tempfile.TemporaryDirectory(prefix="rb_srt_") as d:
        rules = Path(d) / SRT_SETTINGS
        rules.write_text(json.dumps(srt_settings(Path(d), "")), encoding="utf-8")
        try:
            run = subprocess.run([srt, "--settings", str(rules), "--", "true"], cwd=d, env=_claude_env(Path(d)),
                                 stdin=subprocess.DEVNULL, capture_output=True, timeout=20)
            if run.returncode == 0:
                _sandbox_started.add(seen)
                return ""
            said = run.stderr.decode("utf-8", "replace").strip().splitlines()
        except (OSError, subprocess.SubprocessError) as e:
            said = [type(e).__name__]
    old = _node_too_old(srt)
    if old:
        return old
    no = renderbox.refused()
    if no:
        return f"The sandbox is installed, but {no}"
    # the line that names the error, not the stack and the version Node prints under it
    line = next((x.strip() for x in said if re.match(r"\s*(bwrap|apply-seccomp|\w*Error)\b", x)), said[-1].strip() if said else "")
    start = "The sandbox is installed, but this system does not let it start" + (f" ({line[:160]}). " if line else ". ")
    if renderbox.apparmor_limits() and re.match(r"(bwrap|apply-seccomp)\b.*(not permitted|permission)", line, re.I):
        return start + renderbox.refused_why(inner=True)
    return start + f"Updating the sandbox runtime may help (`npm install -g {SRT_PACKAGE}`); then press Check again."


def sandbox_problem() -> str:
    """What the Setup check says on the row of a sandbox runtime that is there and can't start ("" when it can)."""
    missing = sandbox_missing()
    if missing:
        return f"It can't start without {' and '.join(missing)}." if _which("srt") else ""
    return sandbox_blocked()


def _sandbox_error(missing: list[str]) -> str:
    if not missing:
        return f"Agent Video Studio runs Claude Code only inside a sandbox. {sandbox_blocked()} Nothing was run."
    return ("Agent Video Studio runs Claude Code only inside a sandbox, and this computer is missing "
            + " and ".join(missing) + ". Install it, then press Generate again. Nothing was run.")


def _under_home(p: Path) -> bool:
    try:
        home = Path.home().resolve()
        r = p.resolve()
        return r != home and home in r.parents
    except (OSError, RuntimeError):
        return False


def _tool_dirs() -> list[str]:
    """The rendering tools that live under the user's home (the managed Manim venv, the Python it was made from,
    TinyTeX): they stay readable inside the sandbox."""
    dirs: list[Path] = []
    venv = manim_api.managed_venv_dir()
    if venv.exists():
        dirs.append(venv)
        try:  # the interpreter the venv points at (pyvenv.cfg, "home = <its bin folder>")
            for line in (venv / "pyvenv.cfg").read_text(encoding="utf-8", errors="replace").splitlines():
                key, _, val = line.partition("=")
                if key.strip() == "home" and val.strip():
                    dirs.append(Path(val.strip()).parent)
        except OSError:
            pass
    tex = manim_api.managed_tinytex_dir()
    if tex.exists():
        dirs.append(tex)
    return sorted({str(d.resolve()) for d in dirs if _under_home(d)})


def _program_paths(program: str) -> list[str]:
    """Every path the system reads to start `program`: the path itself, each link on the way to the real file,
    and, when that file is inside an application bundle, the bundle. Claude Code 2.1.351 is installed as
    ~/.local/bin/claude -> versions/2.1.351 -> versions/bundles/<id>/claude.app/Contents/MacOS/claude: with only
    the first and the last readable, the link between them was not, and every studio run ended at once with
    "claude: Operation not permitted" (exit 126)."""
    if not program:
        return []
    out, p = [], Path(program)
    for _ in range(16):  # (a chain of links ends; a loop of them is cut off)
        out.append(str(p))
        try:
            if not p.is_symlink():
                break
            p = p.parent / os.readlink(p)
        except OSError:
            break
    real = Path(program).resolve()
    out.append(str(real))
    bundle = next((d for d in real.parents if d.suffix == ".app"), None)
    if bundle is not None:
        out.append(str(bundle))
    return list(dict.fromkeys(out))


def srt_settings(scratch_dir: Path, claude_bin: str, protect: list[str] | tuple = ()) -> dict:
    """The sandbox runtime's settings for one run (its README, version 0.0.83; the format is a research preview).

    Reads: the user's whole home folder is denied, and so are the app's data folder (the access token, settings)
    and `protect` (the library, its documents and papers folders and every linked folder, wherever they are).
    Re-opened beneath that: the scratch folder, the rendering tools, the `claude` program, Claude's own folder
    without CLAUDE_PRIVATE, and what Claude needs to be signed in (~/.claude.json; the Keychain folder on macOS,
    the credentials file on Linux). The Keychain folder is the weak point of wrapping the whole process: a command
    the agent runs can read from it what Claude itself can (checked: its own sign-in).
    Writes: the scratch folder, and on Linux the credentials file (a refreshed sign-in is saved there). Not
    ~/.claude and not ~/.claude.json: both hold configuration that loads in the user's later Claude sessions
    (settings, hooks, commands, agents, MCP servers), which a run steered by a paper must not be able to plant.
    Network: SRT_DOMAINS only."""
    home = Path.home()
    cfg = Path(os.environ.get("CLAUDE_CONFIG_DIR", "").strip() or home / ".claude")
    scratch = str(scratch_dir.resolve())
    deny_read = [str(home), str(paths.user_data_dir()), *[str(p) for p in protect if str(p).strip()]]
    deny_read += [str(cfg / name) for name in CLAUDE_PRIVATE]
    allow_read = [scratch, *_tool_dirs(), str(cfg), str(home / ".claude.json"), str(cfg / ".claude.json")]
    allow_read += _program_paths(claude_bin)
    allow_write = [scratch]
    if sys.platform == "darwin":
        allow_read.append(str(home / "Library" / "Keychains"))
    else:
        allow_read.append(str(cfg / ".credentials.json"))
        allow_write.append(str(cfg / ".credentials.json"))
    return {
        "network": {"allowedDomains": list(SRT_DOMAINS), "deniedDomains": []},
        "filesystem": {
            "denyRead": list(dict.fromkeys(deny_read)),
            "allowRead": list(dict.fromkeys(allow_read)),
            "allowWrite": allow_write,
            "denyWrite": [],
        },
    }


def _short_env(*more: str) -> dict[str, str]:
    """What a program needs to run, and nothing else of your shell: a token in it is not the agent's."""
    full = _studio_env()
    keep = CLAUDE_ENV_KEEP + (CLAUDE_ENV_KEEP_WINDOWS if os.name == "nt" else ()) + more
    return {k: full[k] for k in keep if full.get(k)}


def _claude_env(scratch_dir: Path) -> dict[str, str]:
    env = _short_env()
    env.update(claude_cli.ENV_FORCE)
    env.update({
        "CLAUDE_CODE_TMPDIR": str(scratch_dir / ".tmp"),  # Claude's own temp files stay in the scratch folder
        "MPLBACKEND": "Agg",
        "MPLCONFIGDIR": str(scratch_dir / ".mpl"),
        "PYTHONUTF8": "1",
    })
    env.setdefault("PATH", "/usr/bin:/bin")
    node = _which("node")  # srt is a node program: its interpreter must be findable from the short PATH
    if node:
        env["PATH"] = os.pathsep.join([str(Path(node).parent), env["PATH"]])
    if sys.platform.startswith("linux"):  # and it looks for these on the PATH itself, wherever research brain found them
        env["PATH"] = os.pathsep.join([env["PATH"], *(str(Path(p).parent) for p in map(_which, ("bwrap", "socat", "rg")) if p)])
    return env


def _paper_brief(prompt: str, title: str) -> str:
    """The brief for a video about one paper. Its text is in the scratch folder as PAPER_FILE: a copy, the only
    thing of the library the agent gets."""
    return (
        "# Video Production Brief: explain a research paper\n\n"
        "You are running inside a temporary scratch directory. Your ONLY job is to create an\n"
        "intricate, advanced, scientifically accurate explainer video about one research paper, saved as:\n\n"
        "    ./output.mp4\n\n"
        f"## The paper\n{title.strip() or 'Untitled paper'}\n\n"
        f"Its full text is in `./{PAPER_FILE}`. Read all of it before you plan anything.\n\n"
        "## Request\n"
        f"{prompt.strip()}\n\n"
        "## How to work\n"
        "1. Read the paper. Write `./storyboard.md`: 5 to 8 scenes that together tell what the paper is about:\n"
        "   the problem and why it matters, the key idea, how the method works step by step, the main results,\n"
        "   and what follows from them. For each scene: what is shown, what moves, the on-screen text, its length.\n"
        "2. Everything on screen comes from the paper: its own equations, symbols, quantities, numbers and\n"
        "   terms. Never invent a result or a figure. If the paper gives no number for something, show none.\n"
        "3. Show the mechanism, not slides of text: animate the actual system, architecture, derivation or\n"
        "   data the paper describes (simulations, geometry, building diagrams piece by piece, plots that draw\n"
        "   themselves with the paper's real values). A few words of on-screen text per scene carry the story.\n"
        "4. Render each scene to its own file, look at a few frames of each (export PNG stills and check them)\n"
        "   and fix overlapping text, clipped labels or empty frames, then join the scenes with ffmpeg.\n\n"
        "## Production Requirements\n"
        "1. Work ONLY inside the current working directory. Do not read or modify files outside it.\n"
        "2. Use the best local tools in PATH: Python with numpy/scipy + matplotlib/Pillow/cairo + ffmpeg (or\n"
        "   imageio) for simulations and data; `manim`, if installed, for derivations and geometry. Mix them\n"
        "   scene by scene if that serves the paper.\n"
        "3. Encode `./output.mp4` as standard H.264 (`-c:v libx264 -pix_fmt yuv420p`) at 1920x1080 and 30 fps.\n"
        "4. Length: 60 to 150 seconds in total, paced so each idea can be read and followed.\n"
        "5. Visual quality bar: one consistent look for all scenes: dark editorial background (e.g. #0b101b),\n"
        "   crisp anti-aliased graphics, clear hierarchy, glowing highlights on what is active, smooth easing,\n"
        "   transitions between scenes, a title card with the paper's title, and zero overlapping text.\n"
        "6. Self-check before finishing: `./output.mp4` exists, has valid frames and is the planned length.\n"
        "7. When it is ready, reply with a concise 1-2 sentence summary of what you rendered.\n"
    )


def _build_brief(prompt: str, context: str = "", paper: dict | None = None) -> str:
    if paper:
        return _paper_brief(prompt, str(paper.get("title") or ""))
    ctx_block = ""
    if context.strip():
        ctx_block = (
            "\n## Grounding Context (from the user's research library)\n"
            "Use exact equations, symbols, and numbers from this context whenever relevant:\n\n"
            f"{context.strip()[:12000]}\n"
        )
    return (
        "# Video Production Brief\n\n"
        "You are running inside a temporary scratch directory. Your ONLY job is to create a\n"
        "high-craft, visually compelling, scientifically accurate MP4 video saved as:\n\n"
        "    ./output.mp4\n\n"
        "## Request\n"
        f"{prompt.strip()}\n"
        f"{ctx_block}\n"
        "## Production Requirements\n"
        "1. Work ONLY inside the current working directory. Do not read or modify files outside it.\n"
        "2. Choose the best local rendering tool available in PATH for this scene:\n"
        "   - For physical simulations, particle cascades, 3D geometry, fluid/field motion, or data-driven\n"
        "     visualizations: Python with numpy/scipy + matplotlib/Pillow/cairo + ffmpeg (or imageio) works great.\n"
        "   - For 3Blue1Brown-style mathematical derivations and geometry: `manim` is available if installed.\n"
        "3. Encode `./output.mp4` as standard H.264 (`-c:v libx264 -pix_fmt yuv420p`) at 1280x720 (or 1920x1080)\n"
        "   and 30 fps so it plays cleanly in all browsers and macOS/Windows video players.\n"
        "4. Visual quality bar:\n"
        "   - Dark editorial background (e.g. #0b101b or #0f141e), crisp anti-aliased graphics, clear visual\n"
        "     hierarchy, glowing highlights for key active elements, smooth easing/motion, and zero overlapping text.\n"
        "   - Keep duration focused (8 to 25 seconds) with clear pacing and readable labels.\n"
        "5. Self-check before finishing: verify `./output.mp4` exists, is > 10 KB, and has valid frames.\n"
        "6. When `./output.mp4` is ready, reply with a concise 1-2 sentence summary of what you rendered.\n"
    )


def _find_cli_binary(backend_id: str) -> str:
    if backend_id == "claude":
        st = claude_cli.status()
        return str(st.get("path") or "")
    b = agents_mod.get(backend_id)
    if b is not None and hasattr(b, "find_binary"):
        return str(b.find_binary() or "")
    names = {"antigravity": "agy", "codex": "codex"}
    from . import programs
    return programs.find(names.get(backend_id, backend_id))


def _resolved_model(backend_id: str) -> str:
    user_m = agents_mod.model_for(backend_id) or ""
    return budget.flagship_model(backend_id) or user_m


def _build_cmd(backend_id: str, bin_path: str, model: str, scratch_dir: Path, brief_text: str,
               protect: list[str] | tuple = ()) -> tuple[list[str], dict[str, str], str]:
    """Return (argv, env, stdin_text) for the given CLI backend scoped strictly to scratch_dir."""
    prompt_line = (
        "Read ./brief.md in the current working directory and execute all steps to render ./output.mp4. "
        "Work strictly inside the current directory."
    )
    if backend_id == "claude":
        cmd = [
            bin_path,
            "-p", claude_cli.prompt_arg(prompt_line),
            "--output-format", "stream-json",
            "--verbose",
            "--permission-mode", "dontAsk",
            "--tools", ",".join(CLAUDE_TOOLS),
            "--allowedTools", *CLAUDE_TOOLS,
            "--disallowedTools", "mcp__*", *claude_cli.DYNAMIC_DENY,
            "--strict-mcp-config", *claude_cli.NO_DYNAMIC,
            "--disable-slash-commands",
            "--setting-sources", "",
            "--no-session-persistence",
        ]
        if model:
            cmd += ["--model", model]
        (scratch_dir / ".tmp").mkdir(exist_ok=True)
        if claude_sandboxed():
            missing = sandbox_missing()
            if missing:
                raise ValueError(_sandbox_error(missing))
            settings_path = scratch_dir / SRT_SETTINGS
            settings_path.write_text(json.dumps(srt_settings(scratch_dir, bin_path, protect)), encoding="utf-8")
            # always --settings: with no file srt would start on its defaults, which must never happen silently
            cmd = [_which("srt"), "--settings", str(settings_path), "--", *cmd]
        env = _claude_env(scratch_dir)
        return cmd, env, ""

    if backend_id == "antigravity":
        base_env = _short_env("AGY_CA_CERT")
        # Private home links ONLY the user's OAuth sign-in, blocking user MCP servers/hooks/plugins.
        home_env = agy_mod.private_home(scratch_dir)
        base_env.update(home_env)
        base_env["AGY_DISABLE_AUTO_UPDATE"] = "1"
        settings_path = scratch_dir / ".rb-studio-settings.json"
        settings_obj = {
            "toolPermission": "auto",
            "permissions": {
                "deny": ["read_url(*)", "execute_url(*)", "mcp(*)"],
                "allow": [],
                "ask": [],
            },
            "allowNonWorkspaceAccess": False,
            "enableTerminalSandbox": True,
            "disableSlashCommands": True,
            "notifications": False,
        }
        settings_path.write_text(json.dumps(settings_obj), encoding="utf-8")
        cmd = [
            bin_path,
            "--settings", str(settings_path),
            "--disable-slash-commands",
            "--output-format", "stream-json",
        ]
        if model:
            cmd += ["--model", model]
        return cmd, base_env, prompt_line + "\n"

    if backend_id == "codex":
        env = _short_env("CODEX_HOME")
        cmd = [
            bin_path,
            "exec",
            "--json",
            "--ephemeral",
            "--ignore-user-config",
            "--ignore-rules",
            "--skip-git-repo-check",
            "--sandbox", "workspace-write",
            "--cd", str(scratch_dir),
            "--color", "never",
            "-c", 'approval_policy="never"',
            "-c", 'web_search="disabled"',
            "-c", "mcp_servers={}",
            "-c", 'history.persistence="none"',
            "-c", "analytics.enabled=false",
            "-c", "feedback.enabled=false",
            "-c", "check_for_update_on_startup=false",
        ]
        if model:
            cmd += ["-m", model]
        cmd.append("-")
        return cmd, env, prompt_line + "\n"

    raise ValueError(f"Unsupported CLI backend for Agent Video Studio: {backend_id}")


def _append_log(line: str, stage: str | None = None) -> None:
    clean = (line or "").strip()
    with _job_lock:
        if stage is not None:
            _job["stage"] = stage
        if clean:
            _job["log"].append(clean[:260])
            if len(_job["log"]) > MAX_LOG_LINES:
                _job["log"] = _job["log"][-MAX_LOG_LINES:]


def _summarize_stream_line(raw: str) -> tuple[str | None, str | None]:
    """Extract a short human-readable progress message from a stream-json line."""
    s = raw.strip()
    if not s:
        return None, None
    if not s.startswith("{"):
        return s[:220], None
    try:
        ev = json.loads(s)
    except ValueError:
        return None, None
    if not isinstance(ev, dict):
        return None, None

    etype = str(ev.get("type") or "")
    # Claude stream-json
    if etype == "assistant":
        msg = ev.get("message") or {}
        for block in msg.get("content") or []:
            if isinstance(block, dict):
                if block.get("type") == "tool_use":
                    name = block.get("name") or "tool"
                    return f"Running {name}...", f"Running {name}..."
                if block.get("type") == "text" and block.get("text"):
                    txt = str(block["text"]).strip().splitlines()[0][:180]
                    return txt, None
    if etype == "result":
        if ev.get("is_error"):
            return f"Agent error: {ev.get('result') or 'failed'}", "Failed"
        return "Agent finished rendering.", "Packaging video..."

    # Codex exec --json
    if etype in ("item.started", "item.completed"):
        item = ev.get("item") or {}
        itype = str(item.get("type") or "")
        if itype == "command_execution":
            cmd = str(item.get("command") or "")[:120]
            return f"Running command: {cmd}", "Running script..."
        if itype == "file_change":
            return "Writing script files...", "Writing script..."
        if itype == "agent_message" and item.get("text"):
            txt = str(item["text"]).strip().splitlines()[0][:180]
            return txt, None

    # Antigravity stream-json
    if etype in ("tool_call", "step", "tool_use"):
        name = ev.get("tool") or ev.get("name") or "tool"
        return f"Running {name}...", f"Running {name}..."
    if etype in ("text", "message", "delta") and ev.get("text"):
        txt = str(ev["text"]).strip().splitlines()[0][:180]
        return txt, None

    return None, None


def _find_output_video(scratch_dir: Path) -> Path | None:
    """Locate ./output.mp4 or the newest non-empty .mp4/.webm generated in scratch_dir."""
    preferred = scratch_dir / "output.mp4"
    if preferred.exists() and preferred.is_file() and preferred.stat().st_size > 1024:
        return preferred
    candidates: list[Path] = []
    for ext in ("*.mp4", "*.webm"):
        for p in scratch_dir.rglob(ext):
            try:
                if p.is_file() and p.stat().st_size > 1024 and "partial_movie_files" not in p.parts:
                    candidates.append(p)
            except OSError:
                continue
    if not candidates:
        return None
    candidates.sort(key=lambda p: (p.stat().st_mtime, p.stat().st_size), reverse=True)
    return candidates[0]


def _made(scratch_dir: Path) -> dict:
    """What the agent has made so far, read from its folder: facts to show while a render runs, since the agent
    itself reports only the tool it is using. {"storyboard": is storyboard.md written, "planned": the scenes it
    numbers there (0 when none can be read), "clips": video files rendered so far, "joined": is output.mp4 there}."""
    out = {"storyboard": False, "planned": 0, "clips": 0, "joined": False}
    try:
        board = scratch_dir / "storyboard.md"
        if board.is_file():
            text = board.read_text(encoding="utf-8", errors="replace")[:200_000]
            out["storyboard"] = bool(text.strip())
            nums = {int(n) for n in re.findall(r"(?im)^[ \t#>*_\-]*(?:\d+[.)][ \t*_]*)?scene\s+(\d{1,2})\b", text)}
            out["planned"] = len(nums) if 2 <= len(nums) <= 20 else 0
        clips = set()
        for ext in ("*.mp4", "*.webm", "*.mov"):
            for p in scratch_dir.rglob(ext):
                try:
                    if p.is_file() and p.stat().st_size > 1024 and "partial_movie_files" not in p.parts:
                        clips.add(p)
                except OSError:
                    continue
        final = scratch_dir / "output.mp4"
        out["joined"] = final in clips
        clips.discard(final)
        # the same scene rendered at two qualities, or under two folders, is one scene
        out["clips"] = len({p.stem.lower() for p in clips})
    except OSError:
        pass
    return out


def _last_write(scratch_dir: Path) -> float:
    """When anything in the scratch folder was last written (wall clock), the folder itself included."""
    latest = 0.0
    for d, _dirs, files in os.walk(scratch_dir):
        for name in [""] + files:
            try:
                latest = max(latest, os.stat(os.path.join(d, name)).st_mtime)
            except OSError:
                continue
    return latest


def _run_studio_job(root: Path, backend_id: str, bin_path: str, model: str, prompt: str, brief_text: str,
                    paper: dict | None = None, protect: list[str] | tuple = ()) -> None:
    """brief_text and the paper's text are what studio_render checked and logged (agents.guard_send)."""
    global _active_proc
    scratch_dir = Path(tempfile.mkdtemp(prefix="studio_", dir=_studio_tmp_base()))
    try:
        scratch_dir.chmod(0o700)
    except OSError:
        pass

    t0 = time.monotonic()
    proc = None
    with _job_lock:
        _job["scratch"] = str(scratch_dir)
    try:
        if paper:
            (scratch_dir / PAPER_FILE).write_text(str(paper.get("text") or "")[:PAPER_CHARS], encoding="utf-8")
        (scratch_dir / "brief.md").write_text(brief_text, encoding="utf-8")
        cmd, env, stdin_text = _build_cmd(backend_id, bin_path, model, scratch_dir, brief_text, protect)
        _append_log(f"Starting {backend_id} ({model or 'default'}) in a scratch folder...", "Starting agent...")

        popen_kw: dict = {
            "cwd": str(scratch_dir),
            "env": env,
            "stdin": subprocess.PIPE if stdin_text else subprocess.DEVNULL,
            "stdout": subprocess.PIPE,
            "stderr": subprocess.STDOUT,
            "text": True,
            "encoding": "utf-8",
            "errors": "replace",
            "bufsize": 1,
            **procs.popen_kwargs(),
        }
        proc = subprocess.Popen(procs.resolve(cmd), **popen_kw)
        with _job_lock:
            _active_proc = proc

        if stdin_text and proc.stdin is not None:
            try:
                proc.stdin.write(stdin_text)
                proc.stdin.close()
            except OSError:
                pass

        stopped = ""  # why the watchdog stopped the agent, if it did
        heard = time.monotonic()  # when the agent last said anything

        def _watchdog() -> None:
            nonlocal stopped
            checked = 0.0
            while proc.poll() is None:
                now = time.monotonic()
                if _job_cancel.is_set():
                    procs.kill_tree(proc)
                    return
                if now - t0 > MAX_RUNTIME:
                    stopped = f"Stopped after {MAX_RUNTIME // 60} minutes without a finished video."
                elif now - heard > STALL_TIMEOUT and now - checked > 5:
                    checked = now  # quiet for long: a render in progress still writes files
                    if time.time() - _last_write(scratch_dir) > STALL_TIMEOUT:
                        stopped = f"The agent stalled: no output and no file written for {STALL_TIMEOUT // 60} minutes."
                if stopped:
                    procs.kill_tree(proc)
                    return
                time.sleep(0.25)

        wd = threading.Thread(target=_watchdog, daemon=True)
        wd.start()

        guard = claude_cli.ToolGuard(CLAUDE_TOOLS)
        if proc.stdout is not None:
            for line in proc.stdout:
                heard = time.monotonic()
                try:
                    if backend_id == "claude":  # (Codex and Antigravity have their own sandbox)
                        guard.check(claude_cli.event_of(line))
                except claude_cli.ToolGuardError as e:
                    stopped = str(e)
                    procs.kill_tree(proc)
                    break
                msg, stg = _summarize_stream_line(line)
                if msg or stg:
                    _append_log(msg or "", stg)
                if _job_cancel.is_set():
                    break

        rc = proc.wait()
        wd.join(timeout=1.0)

        if _job_cancel.is_set():
            with _job_lock:
                _job["error"] = "Cancelled by user."
                _job["stage"] = "Cancelled"
                _job["done"] = True
            return

        finished = scratch_dir / "output.mp4"
        if stopped and not (finished.is_file() and finished.stat().st_size > 1024):  # a finished video is kept
            with _job_lock:
                _job["error"] = stopped
                _job["stage"] = "Stopped"
                _job["done"] = True
            return

        vid_src = finished if stopped else _find_output_video(scratch_dir)
        if vid_src is None:
            tail = ""
            with _job_lock:
                tail = " | ".join(_job["log"][-3:])
            with _job_lock:
                _job["error"] = f"Agent finished (exit {rc}) without creating output.mp4." + (f" Last output: {tail}" if tail else "")
                _job["stage"] = "No video produced"
                _job["done"] = True
            return

        out_dir = manim_api._video_dir(root)
        vid = hashlib.sha256(f"{time.time_ns()}:{prompt}".encode("utf-8")).hexdigest()[:16]
        out_mp4 = out_dir / f"{vid}.mp4"
        tmp_out = out_dir / f"{vid}.tmp.mp4"
        shutil.copyfile(vid_src, tmp_out)
        fsio.replace(tmp_out, out_mp4)

        meta = {
            "vid": vid,
            "source": "agent-studio",
            "backend": backend_id,
            "model": model,
            "prompt": prompt[:2000],
            "paper": str((paper or {}).get("id") or ""),
            "created_at": time.time(),
            "elapsed": round(time.monotonic() - t0, 2),
        }
        fsio.write_atomic(out_dir / f"{vid}.json", json.dumps(meta, indent=2))

        with _job_lock:
            _job["vid"] = vid
            _job["url"] = f"/api/manim/video/{vid}.mp4"
            _job["stage"] = "Ready"
            _job["error"] = ""
            _job["done"] = True
        _append_log(f"Saved video ({round(out_mp4.stat().st_size / 1024, 1)} KB).")
    except Exception as e:
        with _job_lock:
            _job["error"] = str(e)
            _job["stage"] = "Failed"
            _job["done"] = True
    finally:
        # its work folder is gone before the job says it has ended (it said so first, and the folder was still
        # there for whoever looked at once); on Windows a process just stopped holds its folder for a moment
        if proc is not None:  # (still going when something here went wrong)
            procs.kill_tree(proc)
        fsio.remove_tree(scratch_dir)
        with _job_lock:
            _job["running"] = False
            _job["scratch"] = ""
            _job["elapsed"] = round(time.monotonic() - t0, 1)
            _active_proc = None


def current_status() -> dict:
    active = agents_mod.active()
    bid = active.id if active else ""
    bname = active.name if active else ""
    supported = bid in SUPPORTED_BACKENDS
    bin_path = _find_cli_binary(bid) if supported else ""
    model = _resolved_model(bid) if supported else ""
    with _job_lock:
        job_copy = dict(_job)
        job_copy["log"] = list(_job["log"])
        if job_copy["running"] and job_copy["started_at"]:
            job_copy["elapsed"] = round(time.monotonic() - job_copy["started_at"], 1)
        scratch = job_copy.pop("scratch", "")
    if job_copy["running"] and scratch:
        job_copy["made"] = _made(Path(scratch))
    return {
        "enabled": is_enabled(bid),
        "active_agent": bid,
        "active_name": bname,
        "supported": supported and bool(bin_path),
        # False only for Claude on Windows, which has no sandbox: the page then says the agent is not confined
        "sandboxed": not (bid == "claude" and not claude_sandboxed()),
        "reads_everything": reads_everything(bid),
        "sandbox_missing": sandbox_missing() if bid == "claude" else [],
        "sandbox_blocked": sandbox_blocked() if bid == "claude" else "",
        "supported_backends": list(SUPPORTED_BACKENDS),
        "model": model,
        "job": job_copy,
    }


class StudioSettingsBody(BaseModel):
    enabled: bool
    agent: str = ""   # the one the page showed what it may do for ("active_agent" of the status)


class StudioRenderBody(BaseModel):
    prompt: str
    context: str = ""
    paper: str = ""  # a paper's id: the video is about it, made from a copy of its text


def install(app, root_of, paper_of=None, protect_of=None) -> None:
    """paper_of(id) -> {"id", "title", "text"} for a paper of the library, or None when there is no such paper.
    protect_of() -> the folders, besides the library, that a sandboxed agent must not read (its documents and
    papers folders, linked folders)."""
    router = APIRouter(prefix="/api/video/studio", tags=["video-studio"])

    @router.get("/status")
    def studio_status():
        return current_status()

    @router.put("/settings")
    def studio_settings(body: StudioSettingsBody):
        now = getattr(agents_mod.active(), "id", "")
        if body.enabled and (_told_key(now) or body.agent) and body.agent != now:
            raise HTTPException(409, "Another AI was chosen meanwhile. Read what this one may do, then turn it on.")
        set_enabled(body.enabled, now)
        return current_status()

    @router.post("/render")
    def studio_render(body: StudioRenderBody):
        if not is_enabled(getattr(agents_mod.active(), "id", "")):
            raise HTTPException(
                403,
                "Agent Video Studio is off. Turn it on in the Agent Video Studio window first.",
            )
        prompt = (body.prompt or "").strip()
        if not prompt:
            raise HTTPException(400, "Enter a video prompt first.")

        active = agents_mod.active()
        if active is None or active.id not in SUPPORTED_BACKENDS:
            raise HTTPException(
                400,
                "Agent Video Studio supports Claude Code, Antigravity, or Codex CLI. Switch to one in the top bar.",
            )
        bin_path = _find_cli_binary(active.id)
        if not bin_path:
            raise HTTPException(400, f"{active.name} CLI was not found on this machine.")

        if active.id == "claude" and (sandbox_missing() or sandbox_blocked()):  # no sandbox, no render: never outside one where one exists
            raise HTTPException(400, _sandbox_error(sandbox_missing()))

        paper = None
        if body.paper:
            paper = paper_of(body.paper) if paper_of else None
            if paper is None:
                raise HTTPException(404, "That paper is not in this library.")
            if not str(paper.get("text") or "").strip():
                raise HTTPException(400, "This paper has no readable text yet, so a video can't be made from it.")

        # the same privacy check and "What was sent to AI" log as every other send: the brief (your prompt and any
        # library context) and the paper's text are scrubbed, refused if they copy a private item, and logged
        brief_text = _build_brief(prompt, body.context or "", paper)
        try:
            parts = agents_mod.guard_send(active, "video-studio", brief_text,
                                          str((paper or {}).get("text") or "")[:PAPER_CHARS],
                                          sources=[body.paper] if paper else None, typed=len(prompt))
        except privacy.PrivacyError as e:
            raise HTTPException(403, str(e))
        brief_text = parts[0]
        if paper:
            paper = {**paper, "text": parts[1]}

        model = _resolved_model(active.id)
        root = Path(root_of())

        with _job_lock:
            if _job["running"]:
                raise HTTPException(409, "An Agent Video Studio render is already running.")
            _job_cancel.clear()
            _job.update({
                "running": True,
                "stage": "Preparing scratch folder...",
                "backend": active.id,
                "model": model,
                "started_at": time.monotonic(),
                "elapsed": 0.0,
                "log": [],
                "vid": "",
                "url": "",
                "error": "",
                "done": False,
            })

        t = threading.Thread(
            target=_run_studio_job,
            args=(root, active.id, bin_path, model, prompt, brief_text, paper,
                  [str(root), *(protect_of() if protect_of else [])]),
            daemon=True,
        )
        t.start()
        return current_status()

    @router.post("/cancel")
    def studio_cancel():
        _job_cancel.set()
        with _job_lock:
            proc = _active_proc
        if proc is not None:
            procs.kill_tree(proc)
        return current_status()

    app.include_router(router)
