"""OpenAI Codex CLI (`codex`, npm @openai/codex), on the user's ChatGPT sign-in.

Verified against codex-cli 0.167.1 (2026-11-10), and again on 0.167.1, 0.175.0 and 0.176.0-alpha.10
(2026-12-09), by pointing the real CLI at a local mock model server and reading the request it sent: with the
flags below the model is offered no shell, no file, no web, no MCP, no image, no sub-agent and no skill tools
(the one remaining tool, `request_user_input`, only asks the user a question and is inert in `exec`), and its
coding-agent system prompt is replaced by ours.

Tools also come from the model list (2026-12-09). Codex gets a list of models from OpenAI and keeps it in
CODEX_HOME/models_cache.json. Each entry can switch tools on by itself, whatever the flags say: `apply_patch`
(apply_patch_tool_type), sub-agents (multi_agent_version: spawn_agent and five more), a clock, the MCP resource
tools, and "code mode" (tool_mode: one `exec` tool that runs JavaScript with the other tools inside it). The
first check used a mock model that is in no list, so it never saw these. With a real entry and the flags
alone, on all three versions: a sub-agent could be started and `--json` never said so; `apply_patch` could not
write (read-only sandbox, approval never) but it read the file it was pointed at and its error told whether
given lines were in it; code mode failed closed only because code_mode_host is disabled. Nothing ran a command,
wrote a file or reached the network. So each run now gets its own model list (plain_catalog below, passed as
model_catalog_json): the entries Codex saved, cut down to the fields in CATALOG_KEEP, which say nothing about
tools. With it the model is offered `request_user_input` and nothing else, and a call to any other tool by
name is refused as unsupported. `agents.enabled=false` turns sub-agents off a second time. If Codex has saved
no list yet, the run is refused (fail closed) with the way to fix it. A model missing from the saved list
gets Codex's built-in defaults, which have no tools either.

    codex exec --json --strict-config --ephemeral --ignore-user-config --ignore-rules --skip-git-repo-check
               --sandbox read-only --cd <private dir> --color never [-m MODEL]
               -c approval_policy="never" -c web_search="disabled" -c project_doc_max_bytes=0 -c mcp_servers={}
               -c skills.bundled.enabled=false -c skills.include_instructions=false
               -c model_instructions_file=<private file> -c history.persistence="none" -c analytics.enabled=false
               -c feedback.enabled=false -c check_for_update_on_startup=false -c agents.enabled=false
               -c model_catalog_json=<private file>
               --disable shell_tool --disable unified_exec ... (every tool feature, see FEATURES_OFF)  -
    (prompt on stdin)

  --strict-config               an unknown -c key is an error, so a renamed/removed setting fails closed
                                instead of being ignored (an unknown --disable feature is an error too)
  --ignore-user-config          ~/.codex/config.toml (its MCP servers, profiles, hooks, notify) not loaded;
                                sign-in still comes from CODEX_HOME
  --ignore-rules                no execpolicy .rules files
  -s read-only + approval never  if a command tool ever reappeared it could not write and never escalates
  --ephemeral, history none     no session files / history.jsonl
  Tool guard: every --json item that is not agent_message / reasoning / error (command_execution,
  file_change, mcp_tool_call, collab_tool_call, web_search, ...) kills the process group (ToolGuardError),
  and so does Codex's own notice that code mode is in use (it would mean our model list was not used).
  Up to 0.176 `--json` does not report every call (a refused apply_patch, a started sub-agent and a failed
  `exec` print nothing), so the guard is the second layer, not the first. 0.180 (checked 2026-12-28 with the
  mock server) reports each one as a `tool_call` item, refused ones too, and the guard stops the run there.

Residual risk: Codex still adds the user's own global ~/.codex/AGENTS.md to the prompt (there is no switch
for it in 0.167); it can steer the answer but cannot add tools. OPENAI_API_KEY / CODEX_API_KEY are not
passed on, so a call never bills an API key instead of the ChatGPT plan.
"""
from __future__ import annotations

import json
from pathlib import Path

import os

from . import register
from ._cli import CliBackend, Invocation, env_without, json_line, tool_guard, write_private
from .base import AgentError

FEATURES_OFF = ("shell_tool", "unified_exec", "view_image", "multi_agent", "goals", "apps", "plugins", "hooks",
                "memories", "image_generation", "browser_use", "computer_use", "in_app_browser", "tool_suggest",
                "sleep_tool", "skill_search", "shell_snapshot", "remote_plugin", "code_mode_host")
CONFIG = ('approval_policy="never"', 'web_search="disabled"', "project_doc_max_bytes=0", "mcp_servers={}",
          "skills.bundled.enabled=false", "skills.include_instructions=false", 'history.persistence="none"',
          "analytics.enabled=false", "feedback.enabled=false", "check_for_update_on_startup=false",
          "agents.enabled=false")
FLAGS = ("--json", "--strict-config", "--ephemeral", "--ignore-user-config", "--ignore-rules",
         "--skip-git-repo-check", "--sandbox", "read-only", "--color", "never")
TEXT_ITEMS = {"agent_message"}
QUIET_ITEMS = {"reasoning", "error"}   # error items are warnings (e.g. unknown model metadata)

# The fields of a model entry that are passed on to Codex. Everything else is left out, so a field that
# switches a tool on (tool_mode, multi_agent_version, apply_patch_tool_type, experimental_supported_tools,
# shell_type, supports_search_tool, web_search_tool_type, the usage instructions, or one added later) never
# reaches it. A field Codex needs and does not get makes it stop before any request: closed, not open.
CATALOG_KEEP = ("slug", "display_name", "description", "default_reasoning_level", "supported_reasoning_levels",
                "visibility", "supported_in_api", "priority", "additional_speed_tiers", "service_tiers",
                "availability_nux", "upgrade", "default_reasoning_summary", "support_verbosity",
                "default_verbosity", "truncation_policy", "supports_image_detail_original", "context_window",
                "max_context_window", "comp_hash", "effective_context_window_percent", "input_modalities",
                "supports_experimental_context", "use_responses_lite", "supports_reasoning_effort_updates",
                "supports_reasoning_summaries", "auto_compact_token_limit", "minimal_client_version")
# Set whatever the saved entry says: no shell, no apply_patch, no extra tools, no search tool, and no text
# about plugins, apps or skills. base_instructions is replaced by our instructions file anyway.
CATALOG_FORCE = {"shell_type": "disabled", "apply_patch_tool_type": None, "experimental_supported_tools": [],
                 "supports_search_tool": False, "include_skills_usage_instructions": False,
                 "include_plugin_usage_instructions": False, "include_apps_usage_instructions": False,
                 "base_instructions": ""}
NO_MODEL_LIST = ("Codex CLI has not saved its list of models on this computer yet, and research brain needs that "
                 "list to keep Codex from using tools. Open Terminal, run `codex` once, wait for it to start, "
                 "close it, then try again.")


def codex_home(env: dict) -> Path:
    """Where Codex keeps its sign-in and its saved model list: CODEX_HOME, or ~/.codex."""
    return Path(env.get("CODEX_HOME") or (Path.home() / ".codex"))


def plain_catalog(home: Path) -> dict | None:
    """The model list Codex saved (models_cache.json in its home), each entry cut down to CATALOG_KEEP plus
    CATALOG_FORCE. None when there is no usable list."""
    try:
        if os.path.getsize(home / "models_cache.json") > 50_000_000:
            return None
        saved = json.loads((home / "models_cache.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    models = []
    for m in (saved.get("models") if isinstance(saved, dict) else None) or []:
        if isinstance(m, dict) and isinstance(m.get("slug"), str) and m["slug"]:
            models.append({**{k: m[k] for k in CATALOG_KEEP if k in m}, **CATALOG_FORCE})
    return {"models": models} if models else None


class CodexBackend(CliBackend):
    id = "codex"
    name = "Codex CLI"
    home = "https://developers.openai.com/codex/cli"
    cost_note = "Uses your ChatGPT plan (sign in with ChatGPT); counts against that plan's Codex limits."
    bin_names = ("codex",)
    bin_env = "RB_CODEX_BIN"
    verified_version = "0.180.0"
    install_hint = "Install it with `npm i -g @openai/codex` (or `brew install codex`), then run `codex` once to sign in."
    signin_hint = "Open Terminal, run `codex` and sign in with ChatGPT."

    def signed_in(self, path: str) -> tuple[bool | None, str]:
        from .base import run_process
        try:
            code, out, err = run_process([path, "login", "status"], timeout=15, env=self._env())
        except Exception:
            return None, self.signin_hint
        text = f"{out}\n{err}".lower()
        if code == 0 and "logged in" in text and "not logged in" not in text:
            # signed in, but a run would be refused until Codex has saved its model list: say so in Settings
            return True, ("" if plain_catalog(codex_home(self._env())) else NO_MODEL_LIST)
        if "not logged in" in text:
            return False, self.signin_hint
        return None, self.signin_hint

    def _env(self) -> dict:
        # no API keys (the ChatGPT sign-in is used), nothing that points Codex at other config
        return env_without(prefixes=("CODEX_",), keep=("CODEX_HOME",), keep_api_keys=False,
                           names=("CODEX_API_KEY", "OPENAI_API_KEY", "OPENAI_BASE_URL"))

    def command(self, path: str, prompt: str, system: str, model: str | None, workdir: Path) -> Invocation:
        env = self._env()
        catalog = plain_catalog(codex_home(env))
        if catalog is None:   # without our list Codex would fetch OpenAI's, whose entries switch tools on
            raise AgentError(NO_MODEL_LIST)
        instr = write_private(workdir / ".rb" / "instructions.md", system)
        models = write_private(workdir / ".rb" / "models.json", json.dumps(catalog))
        cmd = [path, "exec", *FLAGS, "--cd", str(workdir)]
        if model:
            cmd += ["-m", model]
        for c in (*CONFIG, f"model_instructions_file={json.dumps(str(instr))}",
                  f"model_catalog_json={json.dumps(str(models))}"):
            cmd += ["-c", c]
        for f in FEATURES_OFF:
            cmd += ["--disable", f]
        cmd.append("-")  # the prompt comes on stdin (no argv length limit)
        return Invocation(cmd, prompt, env)

    def parse(self, line: str, state: dict) -> str:
        ev = json_line(line)
        if ev is None:
            return ""
        try:  # rate limits and token counts, when Codex reports them (app/planlimits.py)
            from .. import planlimits
            planlimits.observe(ev, "codex")
        except Exception:
            pass
        t = ev.get("type")
        if t in ("item.started", "item.updated", "item.completed"):
            item = ev.get("item") or {}
            it = item.get("type")
            if it not in TEXT_ITEMS and it not in QUIET_ITEMS:
                raise tool_guard(self.name, str(it or "unknown item"))
            if it == "error" and "code" in str(item.get("message") or "").lower() \
                    and "mode" in str(item.get("message") or "").lower():
                # "Code Mode is unavailable because code-mode host is disabled ...": the model was set up
                # with the `exec` tool, so our model list was not used. Stop before it answers.
                raise tool_guard(self.name, "code mode")
            if t == "item.completed" and it == "agent_message":
                text = str(item.get("text") or "")
                if not text:
                    return ""
                sep = "\n\n" if state.get("emitted") else ""
                return sep + text
            return ""
        if t == "turn.failed":
            state["error"] = str((ev.get("error") or {}).get("message") or "the turn failed")
        elif t == "error":  # may be a retried stream error; fatal only if the turn never completes
            state["last_error"] = str(ev.get("message") or "error")
        elif t == "turn.completed":
            state["completed"] = True
        return ""

    def finish(self, state: dict, returncode: int | None, stderr: str) -> None:
        if not state.get("completed") and not state.get("error") and state.get("last_error"):
            state["error"] = state["last_error"]
        super().finish(state, returncode, stderr)


register(CodexBackend())
