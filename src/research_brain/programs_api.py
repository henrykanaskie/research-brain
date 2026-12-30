"""Setup check: every program research brain starts, where it was found and where it was looked for.

    GET  /api/programs              the list (app/programs.py report() for each), with the shell's note
    POST /api/programs/refresh      ask the login shell for its PATH again and forget what was detected
    PUT  /api/programs/{id}         {"path": "..."} use this file for the program; "" goes back to looking
    POST /api/programs/pick-file    this computer's own file chooser; {"path": null} when cancelled

A row says only what was seen: "found at …, on your PATH", or "not found" with the folders that were looked
in, and for the sandbox also why it can't start ("problem"). Nothing here starts an AI or sends anything; versions come from `--version`, cached with the detection.
"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

from . import agent_video, agents, programs, renderbox

# programs that are not an AI: id, name, what it is for, how to get it, environment variable, accept
TOOLS = [
    ("node", "Node.js", "Runs the AI tools that are installed with npm, and the sandbox runtime.", "https://nodejs.org", "", None),
    ("srt", "Sandbox runtime", "Holds Claude Code to one temporary folder in Agent Video Studio.",
     "npm install -g @anthropic-ai/sandbox-runtime", "RB_SRT_BIN", lambda p: "sandbox-runtime" in str(Path(p).resolve())),
    ("ffmpeg", "ffmpeg", "Joins the frames of a video. Render video installs its own copy when this is missing.", "", "", None),
    ("tesseract", "Tesseract", "Reads the text of scanned PDFs (optional; macOS and Windows have their own reader).", "", "", None),
    ("git", "Git", "Keeps a history of your library, when you turn that on in Backup.", "", "", None),
]
# and what both sandboxes are made of on Linux (macOS brings its own, Windows has none)
LINUX_TOOLS = [
    ("bwrap", "bubblewrap", "The sandbox around Render video and Agent Video Studio.", "sudo apt-get install bubblewrap", "", None),
    ("socat", "socat", "The sandbox runtime needs it to start.", "sudo apt-get install socat", "", None),
    ("rg", "ripgrep", "The sandbox runtime needs it to start.", "sudo apt-get install ripgrep", "", None),
]


def tools() -> list[tuple]:
    return TOOLS + (LINUX_TOOLS if sys.platform.startswith("linux") else [])


class ProgramPathIn(BaseModel):
    path: str = ""


def pick_file_command(prompt: str) -> list[str] | None:
    """The command that shows this computer's own file chooser and prints the chosen path (None: none here)."""
    prompt = " ".join(str(prompt or "Choose the program").split())[:120].replace('"', "'")
    if sys.platform == "darwin":
        return ["/usr/bin/osascript", "-e", "activate", "-e", f'POSIX path of (choose file with prompt "{prompt}" with invisibles)']
    if os.name == "nt":
        ps = ("[Console]::OutputEncoding = New-Object System.Text.UTF8Encoding $false;"
              "Add-Type -AssemblyName System.Windows.Forms;"
              "$f = New-Object System.Windows.Forms.OpenFileDialog;"
              f'$f.Title = "{prompt}"; $f.Filter = "Programs|*.exe;*.cmd;*.bat|All files|*.*";'
              "if ($f.ShowDialog() -eq 'OK') { [Console]::Out.Write($f.FileName) }")
        return ["powershell", "-NoProfile", "-STA", "-Command", ps]
    for cmd in (["zenity", "--file-selection", f"--title={prompt}"],
                ["kdialog", "--getopenfilename", os.path.expanduser("~"), "--title", prompt]):
        if programs.find(cmd[0]):
            return cmd
    return None


def _agent_rows() -> list[dict]:
    rows = []
    agents.detect_all()
    for b in agents.all_backends():
        names = list(getattr(b, "bin_names", ()) or ())
        if b.id == "claude":
            names = ["claude"]
        if not names:           # a model server reached over HTTP, not a program the app starts
            continue
        env_var = "RB_CLAUDE_BIN" if b.id == "claude" else str(getattr(b, "bin_env", "") or "")
        extra = [str(Path.home() / ".claude/local/claude")] if b.id == "claude" else list(getattr(b, "extra_paths", ()) or ())
        rep = programs.report(names, env_var, extra)
        det = agents.detection(b)
        rows.append({"id": names[0], "name": b.name, "kind": "ai", "what": "An AI you can choose in Settings, AI.",
                     "get": str(getattr(b, "install_hint", "") or ""), **_row(rep, names[0]),
                     "version": det.version if rep["path"] else "",
                     "verified": str(getattr(b, "verified_version", "") or ""),
                     "newer": bool(getattr(det, "newer", False)), "problem": ""})
    return rows


def _row(rep: dict, name: str) -> dict:
    return {"path": rep["path"], "how": rep["how"], "refused": rep["refused"], "chosen": programs.chosen().get(name, "")}


def _problem(name: str) -> str:
    """Why a program that is there can't start, in the words Agent Video Studio and Render video use ("" for none)."""
    if name == "srt":
        return agent_video.sandbox_problem()
    no = renderbox.refused() if name == "bwrap" else ""
    return no[:1].upper() + no[1:]


def listing() -> dict:
    rows = _agent_rows()
    for name, title, what, get, env_var, accept in tools():
        rep = programs.report(name, env_var, accept=accept)
        rows.append({"id": name, "name": title, "kind": "tool", "what": what, "get": get, **_row(rep, name),
                     "version": "", "verified": "", "newer": False, "problem": _problem(name) if rep["path"] else ""})
    any_rep = programs.report("node")
    return {"programs": rows, "searched": any_rep["searched"], "shell_note": any_rep["shell_note"],
            "shell": "" if os.name == "nt" else os.path.basename(os.environ.get("SHELL", "") or "sh")}


def _known() -> set[str]:
    return {r["id"] for r in _agent_rows()} | {t[0] for t in tools()}


def install(app: FastAPI, pick_file_cmd=None) -> None:
    cmd_fn = pick_file_cmd or pick_file_command

    @app.get("/api/programs")
    def api_programs():
        return listing()

    @app.post("/api/programs/refresh")
    def api_programs_refresh():
        programs.refresh()
        agents.forget_detection()
        return listing()

    @app.put("/api/programs/{name}")
    def api_program_set(name: str, body: ProgramPathIn):
        if name not in _known():
            raise HTTPException(404, "research brain doesn't use a program of that name.")
        try:
            programs.set_path(name, body.path)
        except ValueError as e:
            raise HTTPException(400, str(e))
        agents.forget_detection()
        return listing()

    @app.post("/api/programs/pick-file")
    def api_programs_pick():
        cmd = cmd_fn("Choose the program")
        if not cmd:
            raise HTTPException(501, "No file chooser on this computer. Paste the program's path instead.")
        try:
            r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=600)
        except (OSError, subprocess.TimeoutExpired) as e:
            raise HTTPException(500, f"The file chooser didn't open ({e.__class__.__name__}). Paste the program's path instead.")
        path = (r.stdout or "").lstrip("﻿").strip()
        return {"path": path if r.returncode == 0 and path else None}
