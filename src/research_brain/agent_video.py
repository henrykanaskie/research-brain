"""Opt-in Agent Video Studio: runs the active CLI agent (Claude, Antigravity, or Codex)
inside a fresh, isolated temporary scratch folder to generate a local MP4 video using
local scripting tools (Python, matplotlib, Pillow, Manim, ffmpeg, etc.).

Security & isolation model:
  - Completely separate from chat/research/web adapters (agents/policy.py, agents/claude.py,
    agents/antigravity.py, agents/codex.py stay 100% locked down).
  - Strictly opt-in: disabled by default (stored in app-level settings.json as
    `agent_video_studio`, never inside a library). Every render requires an explicit user
    POST /api/video/studio/render click.
  - Runs inside a fresh 0o700 temporary directory outside the user's library and home
    project folders, with no access to non-workspace files (Antigravity sets
    allowNonWorkspaceAccess=False, enableTerminalSandbox=True, and a private home with
    only sign-in linked; Codex uses --sandbox workspace-write --cd <scratch>; Claude uses
    --setting-sources "" --no-session-persistence --permission-mode acceptEdits scoped to
    <scratch>).
  - Hard timeout + process-group kill on timeout or user cancel.
  - Copies only the resulting video file (.mp4/.webm) atomically into <library>/manim/
    and deletes the entire scratch directory in `finally`.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from . import agents as agents_mod
from . import budget, claude_cli, fsio, manim_api, paths
from .agents import antigravity as agy_mod

SETTING_KEY = "agent_video_studio"
SUPPORTED_BACKENDS = ("claude", "antigravity", "codex")
DEFAULT_TIMEOUT = int(os.environ.get("RB_VIDEO_STUDIO_TIMEOUT", "360"))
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
}


def is_enabled() -> bool:
    """True only when the user explicitly opted in via app settings."""
    try:
        val = paths.load_settings().get(SETTING_KEY)
        return val is True
    except Exception:
        return False


def set_enabled(enabled: bool) -> bool:
    paths.save_settings({SETTING_KEY: True if enabled else None})
    return is_enabled()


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


def _build_brief(prompt: str, context: str = "") -> str:
    ctx_block = ""
    if context.strip():
        ctx_block = (
            "\n## Grounding Context (from the user's research library)\n"
            "Use exact equations, symbols, and numbers from this context whenever relevant:\n\n"
            f"{context.strip()[:12000]}\n"
        )
    return (
        "# Video Production Brief\n\n"
        "You are running inside an isolated temporary scratch directory. Your ONLY job is to create a\n"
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
        return str(st.get("path") or shutil.which("claude") or "")
    b = agents_mod.get(backend_id)
    if b is not None and hasattr(b, "find_binary"):
        return str(b.find_binary() or "")
    names = {"antigravity": "agy", "codex": "codex"}
    return str(shutil.which(names.get(backend_id, backend_id)) or "")


def _resolved_model(backend_id: str) -> str:
    user_m = agents_mod.model_for(backend_id) or ""
    return budget.flagship_model(backend_id) or user_m


def _build_cmd(backend_id: str, bin_path: str, model: str, scratch_dir: Path, brief_text: str) -> tuple[list[str], dict[str, str], str]:
    """Return (argv, env, stdin_text) for the given CLI backend scoped strictly to scratch_dir."""
    prompt_line = (
        "Read ./brief.md in the current working directory and execute all steps to render ./output.mp4. "
        "Work strictly inside the current directory."
    )
    if backend_id == "claude":
        env = _studio_env()
        for k in ("ANTHROPIC_API_KEY", "CLAUDECODE"):
            env.pop(k, None)
        cmd = [
            bin_path,
            "-p", prompt_line,
            "--output-format", "stream-json",
            "--verbose",
            "--permission-mode", "acceptEdits",
            "--allowedTools", "Bash,Read,Write,Edit,Glob,Grep",
            "--setting-sources", "",
            "--no-session-persistence",
        ]
        if model:
            cmd += ["--model", model]
        return cmd, env, ""

    if backend_id == "antigravity":
        base_env = _studio_env()
        for k in list(base_env):
            if k.startswith(("AGY_", "ANTIGRAVITY_")) and k != "AGY_CA_CERT":
                base_env.pop(k, None)
        for k in ("GEMINI_API_KEY", "GOOGLE_API_KEY"):
            base_env.pop(k, None)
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
        env = _studio_env()
        for k in ("CODEX_API_KEY", "OPENAI_API_KEY", "OPENAI_BASE_URL"):
            env.pop(k, None)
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


def _kill_proc(proc: subprocess.Popen | None) -> None:
    if proc is None:
        return
    try:
        if os.name == "nt":
            proc.terminate()
        else:
            os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
    except Exception:
        try:
            proc.kill()
        except Exception:
            pass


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


def _run_studio_job(root: Path, backend_id: str, bin_path: str, model: str, prompt: str, context: str, timeout: int) -> None:
    global _active_proc
    scratch_dir = Path(tempfile.mkdtemp(prefix="studio_", dir=_studio_tmp_base()))
    try:
        scratch_dir.chmod(0o700)
    except OSError:
        pass

    t0 = time.monotonic()
    try:
        brief_text = _build_brief(prompt, context)
        (scratch_dir / "brief.md").write_text(brief_text, encoding="utf-8")
        cmd, env, stdin_text = _build_cmd(backend_id, bin_path, model, scratch_dir, brief_text)
        _append_log(f"Starting {backend_id} ({model or 'default'}) in isolated scratch folder...", "Starting agent...")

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
        }
        if os.name != "nt":
            popen_kw["start_new_session"] = True

        proc = subprocess.Popen(cmd, **popen_kw)
        with _job_lock:
            _active_proc = proc

        if stdin_text and proc.stdin is not None:
            try:
                proc.stdin.write(stdin_text)
                proc.stdin.close()
            except OSError:
                pass

        timed_out = False

        def _watchdog() -> None:
            nonlocal timed_out
            while proc.poll() is None:
                if _job_cancel.is_set():
                    _kill_proc(proc)
                    return
                if time.monotonic() - t0 > timeout:
                    timed_out = True
                    _kill_proc(proc)
                    return
                time.sleep(0.25)

        wd = threading.Thread(target=_watchdog, daemon=True)
        wd.start()

        if proc.stdout is not None:
            for line in proc.stdout:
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

        if timed_out:
            with _job_lock:
                _job["error"] = f"Timed out after {timeout}s before finishing output.mp4."
                _job["stage"] = "Timed out"
                _job["done"] = True
            return

        vid_src = _find_output_video(scratch_dir)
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
            "created_at": time.time(),
            "elapsed": round(time.monotonic() - t0, 2),
        }
        (out_dir / f"{vid}.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")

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
        with _job_lock:
            _job["running"] = False
            _job["elapsed"] = round(time.monotonic() - t0, 1)
            _active_proc = None
        shutil.rmtree(scratch_dir, ignore_errors=True)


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
    return {
        "enabled": is_enabled(),
        "active_agent": bid,
        "active_name": bname,
        "supported": supported and bool(bin_path),
        "supported_backends": list(SUPPORTED_BACKENDS),
        "model": model,
        "job": job_copy,
    }


class StudioSettingsBody(BaseModel):
    enabled: bool


class StudioRenderBody(BaseModel):
    prompt: str
    context: str = ""


def install(app, root_of) -> None:
    router = APIRouter(prefix="/api/video/studio", tags=["video-studio"])

    @router.get("/status")
    def studio_status():
        return current_status()

    @router.put("/settings")
    def studio_settings(body: StudioSettingsBody):
        set_enabled(body.enabled)
        return current_status()

    @router.post("/render")
    def studio_render(body: StudioRenderBody):
        if not is_enabled():
            raise HTTPException(
                403,
                "Agent Video Studio is off. Turn on 'Allow CLI tools in an isolated scratch folder' first.",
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
            args=(root, active.id, bin_path, model, prompt, body.context or "", DEFAULT_TIMEOUT),
            daemon=True,
        )
        t.start()
        return current_status()

    @router.post("/cancel")
    def studio_cancel():
        _job_cancel.set()
        with _job_lock:
            proc = _active_proc
        _kill_proc(proc)
        return current_status()

    app.include_router(router)
