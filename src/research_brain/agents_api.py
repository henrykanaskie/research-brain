"""AI agents, usage/plan limits, folder picker, lookup keys, and citation locator routes, mounted by server.py."""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

from . import agents, apikeys, budget, locate as locate_mod, planlimits, privacy


class AIUsageIn(BaseModel):
    level: str | None = None
    light_model_small_jobs: bool | None = None
    answer_depth: str | None = None


class PlanUsageIn(BaseModel):
    buffer: float | None = None
    provider: str | None = None
    plan: str | None = None
    limits: dict | None = None


class PlanContinueIn(BaseModel):
    provider: str
    window: str
    resets_at: float | None = None


class PickFolderIn(BaseModel):
    prompt: str = "Choose a folder"


class LookupKeyIn(BaseModel):
    service: str
    key: str | None = None


class LocateItem(BaseModel):
    id: str
    page: int | None = None
    claim: str = ""


class LocateIn(BaseModel):
    items: list[LocateItem]


class AgentChoiceIn(BaseModel):
    id: str
    model: str | None = None
    url: str | None = None


class AgentModeIn(BaseModel):
    mode: str


class AgentTestIn(BaseModel):
    id: str = ""


def pick_folder_command(prompt: str) -> list[str] | None:
    """The command that shows this computer's own folder chooser and prints the chosen path (None: none here)."""
    prompt = " ".join(str(prompt or "Choose a folder").split())[:120].replace('"', "'")
    if sys.platform == "darwin":
        return ["/usr/bin/osascript", "-e", "activate", "-e", f'POSIX path of (choose folder with prompt "{prompt}")']
    if os.name == "nt":
        ps = ("[Console]::OutputEncoding = New-Object System.Text.UTF8Encoding $false;"
              "Add-Type -AssemblyName System.Windows.Forms;"
              "$f = New-Object System.Windows.Forms.FolderBrowserDialog;"
              f'$f.Description = "{prompt}"; $f.ShowNewFolderButton = $false;'
              "if ($f.ShowDialog() -eq 'OK') { [Console]::Out.Write($f.SelectedPath) }")
        return ["powershell", "-NoProfile", "-STA", "-Command", ps]
    for cmd in (["zenity", "--file-selection", "--directory", f"--title={prompt}"],
                ["kdialog", "--getexistingdirectory", os.path.expanduser("~"), "--title", prompt]):
        if shutil.which(cmd[0]):
            return cmd
    return None


def _usage(days: int = 7) -> dict:
    return budget.usage(privacy.read_log(5000), days=days, replies=privacy.read_replies(5000))


def install(app: FastAPI, *, store, root_of, fulltext, pick_folder_cmd=None) -> None:
    """Mount /api/ai-usage, /api/plan-usage*, /api/pick-folder, /api/lookup-keys, /api/locate, /api/agents*."""
    cmd_fn = pick_folder_cmd or pick_folder_command

    @app.get("/api/ai-usage")
    def api_ai_usage(days: int = 7):
        return {**budget.settings_out(), "usage": _usage(max(1, min(int(days or 7), 30)))}

    @app.put("/api/ai-usage")
    def api_ai_usage_set(body: AIUsageIn):
        try:
            out = budget.save(body.level, body.light_model_small_jobs, body.answer_depth)
        except ValueError as e:
            raise HTTPException(400, str(e))
        return {**out, "usage": _usage(7)}

    @app.get("/api/plan-usage")
    def api_plan_usage():
        out = planlimits.overview()
        active = out.get("active") or ""
        if active and not os.environ.get("PYTEST_CURRENT_TEST"):
            cur = next((a for a in out.get("agents") or [] if a.get("provider") == active), None)
            if cur and cur.get("refreshable") and (not cur.get("windows") or any(w.get("stale") for w in cur["windows"])):
                planlimits.refresh_async(active)
        return out

    @app.post("/api/plan-usage/refresh")
    def api_plan_usage_refresh():
        try:
            active = agents.active().id
        except Exception:
            active = ""
        if active:
            planlimits.refresh(active, force=True)
        return planlimits.overview()

    @app.put("/api/plan-usage/settings")
    def api_plan_usage_settings(body: PlanUsageIn):
        try:
            planlimits.save_settings(body.buffer, body.provider, body.plan, body.limits)
        except (TypeError, ValueError) as e:
            raise HTTPException(400, str(e))
        return planlimits.overview()

    @app.post("/api/plan-usage/continue")
    def api_plan_usage_continue(body: PlanContinueIn):
        if not re.fullmatch(r"[a-z0-9_]{1,40}", body.window or "") or not re.fullmatch(r"[a-z0-9_-]{1,40}", body.provider or ""):
            raise HTTPException(400, "Unknown window")
        planlimits.acknowledge(body.provider, body.window, body.resets_at)
        return {"ok": True}

    @app.post("/api/pick-folder")
    def api_pick_folder(body: PickFolderIn):
        cmd = cmd_fn(body.prompt)
        if not cmd:
            raise HTTPException(501, "No folder chooser on this computer. Paste the folder's path instead.")
        try:
            r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=600)
        except (OSError, subprocess.TimeoutExpired) as e:
            raise HTTPException(500, f"The folder chooser didn't open ({e.__class__.__name__}). Paste the folder's path instead.")
        path = (r.stdout or "").lstrip("\ufeff").strip()
        if r.returncode != 0 or not path:
            return {"path": None}
        path = path.rstrip("/\\") or path
        if not os.path.isdir(path):
            raise HTTPException(400, "That isn't a folder this computer can open.")
        return {"path": path}

    @app.get("/api/lookup-keys")
    def api_lookup_keys():
        return apikeys.status()

    @app.put("/api/lookup-keys")
    def api_lookup_keys_set(body: LookupKeyIn):
        try:
            return apikeys.save(body.service, body.key)
        except ValueError as e:
            raise HTTPException(400, str(e))

    @app.post("/api/locate")
    def api_locate(body: LocateIn):
        out, texts = [], {}
        for it in body.items[:60]:
            try:
                n = store.get(it.id)
            except KeyError:
                out.append(None)
                continue
            root = root_of(n)
            if root not in texts:
                texts[root] = fulltext(root)
            r = locate_mod.locate(texts[root], it.page, it.claim[:1200])
            out.append({**r, "pdf": root})
        return {"items": out}

    @app.get("/api/agents")
    def api_agents(fresh: bool = False):
        if fresh:
            agents.forget_detection()
        backends = list(agents.all_backends())
        # Probe backends concurrently when the detection cache is cold so opening the switcher never blocks sequentially.
        if len(backends) > 1:
            from concurrent.futures import ThreadPoolExecutor
            with ThreadPoolExecutor(max_workers=min(len(backends), 10)) as pool:
                rows = list(pool.map(agents.describe, backends))
        else:
            rows = [agents.describe(b) for b in backends]
        try:
            act = agents.active().id
        except agents.AgentError:
            act = ""
        return {"agents": rows, "active": act, "chosen": agents.chosen_id()}

    @app.put("/api/agents/active")
    def api_agents_active(body: AgentChoiceIn):
        if len(body.id) > 40 or (body.model and len(body.model) > 200) or (body.url and len(body.url) > 300):
            raise HTTPException(400, "Value too long")
        try:
            b = agents.set_active(body.id, model=body.model, url=body.url)
        except agents.AgentError as e:
            raise HTTPException(400 if agents.get(body.id) else 404, str(e))
        return {"active": b.id, "agent": agents.describe(b, fresh=body.url is not None)}

    @app.get("/api/agents/mode")
    def api_agents_mode():
        from .agents import policy
        return policy.describe()

    @app.put("/api/agents/mode")
    def api_agents_mode_set(body: AgentModeIn):
        from .agents import policy
        if body.mode not in policy.MODES:
            raise HTTPException(400, 'The mode is "secure" or "normal".')
        policy.set_mode(body.mode)
        return policy.describe()

    @app.post("/api/agents/test")
    def api_agents_test(body: AgentTestIn):
        b = agents.get(body.id[:40]) if body.id else None
        if body.id and b is None:
            raise HTTPException(404, "No such AI agent")
        try:
            return agents.try_out(b or agents.active())
        except agents.AgentError as e:
            return {"ok": False, "error": str(e), "seconds": 0}
