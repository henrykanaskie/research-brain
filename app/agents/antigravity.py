"""Google Antigravity CLI (`agy`), on the user's Google sign-in. Google's successor to the Gemini CLI: a
separate program with its own flags, settings and sign-in (the Gemini CLI adapter is app/agents/gemini.py).

Verified against Antigravity CLI 1.5.27 on macOS (2026-12-08) by running the real CLI against a local mock
Gemini API (`modelProvider: gemini`, injected by the test only) with a planted user folder (an MCP server,
a plugin with its own MCP server and hook, hooks, GEMINI.md / AGENTS.md files, a skill, an agent file named
like ours, settings that allow everything) and reading the requests, and once against Google's service.
A default headless session offers the model 15 tools that run without confirmation (read_file,
run_command, write_file, edit_file, search_web, invoke_subagent, ...). With the lockdown below it is
offered one inert tool, `manage_task` (lists or stops background tasks; there are none, since nothing can
start one), the system prompt is ours, and nothing from the user's folder is read.

    agy --agent rb --settings <private settings.json> --disable-slash-commands --output-format stream-json
        [--model MODEL]                      (prompt on stdin; never -p, never --dangerously-skip-permissions)
  <private dir>/.agents/agents/rb.md   our own agent: `tools: []` (an allowlist, so nothing is permitted),
        not usable as a subagent, command execution off; the text under the frontmatter is the system
        prompt, so ours replaces the coding-agent one
  --settings (this run only, never saved)   toolPermission "strict", and permissions.deny for every
        resource the CLI knows: read_file(*), write_file(*), read_url(*), execute_url(*), command(*),
        mcp(*). Deny rules beat ask and allow, and the run's permissions replace the user's own lists.
        No access outside the workspace, terminal sandbox on, slash commands off.
  The user's Antigravity folder is not read (macOS): HOME for the CLI is a private folder inside the run's
        own, holding nothing but a link to the user's Keychains folder, which is where the sign-in lives.
        So no MCP server starts, no hook or plugin runs, no rules, skills or agents of the user's reach the
        model, and the conversation the CLI keeps is deleted with the run's folder.
  env   AGY_*, ANTIGRAVITY_* and API keys are dropped (the run uses the Google sign-in, never a paid key or
        another gateway); AGY_CA_CERT is kept; the CLI's auto-update is off.
  Tool guard: the first event must report permission mode "strict" and our agent, and any tool step kills
        the process group (ToolGuardError).

Why a private HOME and not flags: the CLI has no switch for "no MCP servers, no hooks, no plugins". Checked
on 1.5.27 with the user's real folder in place: an MCP server listed in ~/.gemini/config/mcp_config.json is
started even when it is marked disabled, and when enabled the model is offered call_mcp_tool,
list_resources and read_resource; hooks from ~/.gemini/config/hooks.json run; a plugin's MCP server and
hooks run. A hooks.json in the run's folder can switch a named hook off, but nothing switches the servers
off.

Windows and Linux: NOT verified (the sign-in is kept in Windows Credential Manager or the Secret Service,
and whether the CLI finds it from a private HOME there is untested). There the CLI runs with the user's
real folder: research_brain switches the user's named hooks off for the run and refuses to start while
that folder has any MCP server or plugin, and the adapter is off unless RB_EXPERIMENTAL_AGENTS names it.

Residual risk: one inert tool stays offered (manage_task). The CLI cuts a request longer than about 191,000
bytes from the END without saying so; longer prompts are fitted first (app/agents/fit.py) and the user is
told. Telemetry follows the user's Google account setting (there is no switch for one run). In the
Windows/Linux mode the user's own GEMINI.md / AGENTS.md rules and skill descriptions reach the model and
the conversation is kept in ~/.gemini/antigravity-cli.
"""
from __future__ import annotations

import json
import os
import sys
import threading
import time
from pathlib import Path

from . import fit, register
from ._cli import CliBackend, Invocation, env_without, json_line, tool_guard, write_private
from .base import AgentError, private_workdir, run_process

AGENT = "rb"
SETTINGS = {
    "toolPermission": "strict",
    "permissions": {"deny": ["read_file(*)", "write_file(*)", "read_url(*)", "execute_url(*)", "command(*)",
                             "mcp(*)"], "allow": [], "ask": []},
    "allowNonWorkspaceAccess": False,
    "enableTerminalSandbox": True,
    "disableSlashCommands": True,
    "notifications": False,
}
FLAGS = ("--agent", AGENT, "--disable-slash-commands", "--output-format", "stream-json")
AGENT_HEAD = ("---\n"
              f"name: {AGENT}\n"
              "description: research_brain answer writer (text only, no tools)\n"
              "tools: []\n"
              "mainAgent: true\n"
              "subagent: false\n"
              "commandExecutionPolicy: off\n"
              "---\n\n")
MAX_PROMPT_BYTES = 180_000   # the CLI keeps about 191,500 bytes of a request and drops the rest, from the end


def isolated() -> bool:
    """Whether the CLI runs with a private HOME (verified on macOS only, see the module docstring)."""
    return sys.platform == "darwin"


def user_config() -> Path:
    """The user's Antigravity customization folder (MCP servers, hooks, plugins)."""
    return Path.home() / ".gemini" / "config"


def _json(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def user_extras() -> tuple[list[str], list[str], list[str]]:
    """(MCP server names, plugin names, hook names) in the user's folder. An unreadable file counts as empty."""
    cfg = user_config()
    servers = _json(cfg / "mcp_config.json").get("mcpServers")
    servers = sorted(servers) if isinstance(servers, dict) else []
    try:
        plugins = sorted(p.name for p in (cfg / "plugins").iterdir() if p.is_dir())
    except OSError:
        plugins = []
    return servers, plugins, sorted(_json(cfg / "hooks.json"))


def agent_file(system: str) -> str:
    """Our agent: the frontmatter, then the system prompt as its text. The CLI hands that text to the model in
    named sections: what comes before the first top-level `# heading` as <System Prompt>, then one section per
    such heading with the heading as its tag (checked: every line arrives, `##` headings and code fences as
    written). A line of only dashes gets a leading space, so it can't be read as a second frontmatter divider."""
    lines = [(" " + ln) if ln.startswith("---") and set(ln.strip()) == {"-"} else ln for ln in system.splitlines()]
    return AGENT_HEAD + "\n".join(lines).strip() + "\n"


class AntigravityBackend(CliBackend):
    id = "antigravity"
    name = "Antigravity CLI"
    home = "https://antigravity.google/docs/getting-started"
    cost_note = ("Free with a personal Google account, within a weekly limit (per Google's plans page at the time "
                 "of writing; limits change). Paid Google AI plans raise it. `agy usage` in Terminal shows what "
                 "is left.")
    bin_names = ("agy",)
    bin_env = "RB_ANTIGRAVITY_BIN"
    extra_paths = ("~/AppData/Local/agy/bin/agy",)
    verified_version = "1.5.27"
    update_hint = "Open Terminal and run `agy update`."
    install_hint = ("Install it from https://antigravity.google/docs/getting-started (the Antigravity CLI), then "
                    "open Terminal, run `agy` once and sign in with Google.")
    signin_hint = ("Open Terminal, run `agy`, choose “Google OAuth” and finish in the browser; then type `/exit` "
                   "and press Check again here.")

    lists_models_cheaply = True   # models() only hands back what the last sign-in check read

    def setup(self) -> list[str]:
        """The steps from nothing to a working Antigravity, for Settings (text in `backticks` is something to type)."""
        if os.name == "nt":
            install = "Open PowerShell and paste: `irm https://antigravity.google/cli/install.ps1 | iex`"
            where = "`%LOCALAPPDATA%\\agy\\bin\\agy --version`"
            term = "PowerShell"
        else:
            install = "Open Terminal and paste: `curl -fsSL https://antigravity.google/cli/install.sh | bash`"
            where = "`~/.local/bin/agy --version`"
            term = "Terminal"
        return [
            install,
            f"Close that window, open a new {term} window and type `agy --version`. It prints a number such as "
            f"{self.verified_version}. If it says the command is not found, type {where} instead: that is where "
            "the program is, and research brain looks there too.",
            "Type `agy`. It may first ask about colours and layout (any answer is fine). When it asks how to sign "
            "in, choose Google OAuth and finish in the browser window that opens.",
            "When you see its prompt, type `/exit`.",
            "Check the sign-in: type `agy models`. A list of models means you are signed in. “Please sign in” "
            "means the browser step did not finish: do the last two steps again.",
            f"Back here, press Check again. {self.name} should say “installed, signed in”. Choose it, then press "
            "Test: it asks one small question and shows the answer.",
        ]

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._models: list[str] = []
        self._notice: tuple[float, str] = (0.0, "")

    @property
    def experimental(self) -> bool:  # the private-HOME lockdown is verified on macOS only
        return not isolated()

    # ------------------------------------------------------------ environment and files
    def _env(self, workdir: Path) -> dict:
        force = {"AGY_CLI_DISABLE_AUTO_UPDATE": "true"}
        if isolated():
            home = workdir / "home"
            (home / "Library").mkdir(parents=True, exist_ok=True, mode=0o700)
            keys = Path.home() / "Library" / "Keychains"
            link = home / "Library" / "Keychains"
            if keys.is_dir() and not link.exists():
                os.symlink(keys, link, target_is_directory=True)   # the sign-in, and nothing else of the user's
            force["HOME"] = str(home)
        return env_without(prefixes=("AGY_", "ANTIGRAVITY_", "JETSKI_"), keep=("AGY_CA_CERT",),
                           names=("GOOGLE_GEMINI_BASE_URL", "GOOGLE_CLOUD_QUOTA_PROJECT", "GOOGLE_CLOUD_LOCATION",
                                  "XDG_CONFIG_HOME"),
                           force=force, keep_api_keys=False)

    def _refuse_user_extras(self) -> list[str]:
        """Outside the private-HOME mode: no run while the user's folder has an MCP server or a plugin (both
        would start, and a server's tools would be offered). The names of the user's hooks, to switch off."""
        servers, plugins, hooks = user_extras()
        if servers:
            raise AgentError(
                f"{self.name} has MCP servers set up ({', '.join(servers[:6])}), and it starts them for every "
                "request, even disabled ones. research brain never lets an AI use tools, so it won't run "
                "Antigravity like this. Remove them (in Terminal: `agy mcp remove NAME`) or choose another AI.")
        if plugins:
            raise AgentError(
                f"{self.name} has plugins installed ({', '.join(plugins[:6])}), and a plugin can add tools and "
                "run commands. research brain never lets an AI use tools, so it won't run Antigravity like "
                "this. Uninstall them (in Terminal: `agy plugin uninstall NAME`) or choose another AI.")
        return hooks

    def command(self, path: str, prompt: str, system: str, model: str | None, workdir: Path) -> Invocation:
        hooks = [] if isolated() else self._refuse_user_extras()
        write_private(workdir / ".agents" / "agents" / f"{AGENT}.md", agent_file(system))
        if hooks:  # a hook of the same name in the run's folder replaces the user's: off for this run
            write_private(workdir / ".agents" / "hooks.json", json.dumps({h: {"enabled": False} for h in hooks}))
        settings = write_private(workdir / ".rb" / "settings.json", json.dumps(SETTINGS, indent=1))
        cmd = [path, *FLAGS, "--settings", str(settings)]
        if model:
            cmd += ["--model", model]
        return Invocation(cmd, self._fitted(prompt), self._env(workdir))

    # ------------------------------------------------------------ a request longer than the CLI keeps
    def _fitted(self, prompt: str) -> str:
        self._note("")
        size = len(prompt.encode("utf-8"))
        if size <= MAX_PROMPT_BYTES:
            return prompt
        room = int(MAX_PROMPT_BYTES * len(prompt) / size)   # characters are not bytes: tighten until the bytes fit
        out, info = fit.fit(prompt, room)
        for _ in range(8):
            if len(out.encode("utf-8")) <= MAX_PROMPT_BYTES:
                break
            room = int(room * 0.9)
            out, info = fit.fit(prompt, room)
        prompt = out
        bits = []
        if info.get("passages") and info.get("kept", 0) < info["passages"]:
            bits.append(f"{info['kept']} of {info['passages']} library passages were sent")
        if info.get("turns_dropped"):
            n = info["turns_dropped"]
            bits.append(f"the {n} oldest exchange{'s' if n != 1 else ''} of this conversation "
                        f"{'were' if n != 1 else 'was'} left out")
        if info.get("cut") or not bits:
            bits.append("the material was cut to fit")
        text = "; ".join(bits)
        self._note(f"{self.name} takes a request of about {MAX_PROMPT_BYTES // 1000},000 characters at most, and "
                   f"this one was longer: {text}.")
        return prompt

    def take_notice(self) -> str:
        """What the last request left out to fit what the CLI takes, once ("" when nothing, or when it is old)."""
        with self._lock:
            at, text = self._notice
            self._notice = (0.0, "")
        return text if text and time.monotonic() - at < 900 else ""

    def _note(self, text: str) -> None:
        with self._lock:
            self._notice = (time.monotonic(), text)

    # ------------------------------------------------------------ sign-in and models
    def signed_in(self, path: str) -> tuple[bool | None, str]:
        """`agy models` asks Google for the account's models: no model is called, it answers in about a second
        and fails with "Please sign in" when there is no sign-in. Its list is kept for models()."""
        wd = private_workdir("antigravity_check_")
        try:
            code, out, err = run_process([path, "models"], timeout=25, cwd=wd, env=self._env(wd))
        except AgentError:
            return None, self.signin_hint
        finally:
            from .. import fsio
            fsio.remove_tree(wd)
        rows = [ln.split("\t")[0].strip() for ln in out.splitlines() if "\t" in ln]
        rows = [r for r in rows if r and " " not in r]
        if code == 0 and rows:
            with self._lock:
                self._models = rows[:100]
            return True, ""
        said = (err or out).strip()
        if "sign in" in said.lower() or "authentication" in said.lower() or "log in" in said.lower():
            return False, self.signin_hint
        if "timed out" in said.lower() or "deadline" in said.lower() or "connection" in said.lower():
            return None, ("Couldn't reach Google to check the sign-in (`agy models` timed out). Check the internet "
                          "connection, then press Check again.")
        return None, (f"Couldn't check the sign-in (`agy models` said: {said[:160]}). " if said else "") + self.signin_hint

    def models(self) -> list[str]:
        with self._lock:
            return list(self._models)

    def detect(self):
        det = super().detect()
        if not det.available and det.path and not self.enabled():
            det.note = (f"Off by default on this system: research brain's way of keeping {self.name} from using "
                        "tools is verified on macOS only. Set RB_EXPERIMENTAL_AGENTS=antigravity to try it anyway "
                        "(see docs/agents.md for what that means).")
        elif det.available and not isolated():
            servers, plugins, _ = user_extras()
            if servers or plugins:
                what = "MCP servers" if servers else "plugins"
                det.available = False
                det.note = (f"{self.name} has {what} set up ({', '.join((servers or plugins)[:6])}). research brain "
                            "never lets an AI use tools, so it won't run Antigravity until they are removed "
                            f"(in Terminal: `agy {'mcp remove' if servers else 'plugin uninstall'} NAME`).")
        return det

    # ------------------------------------------------------------ output
    def parse(self, line: str, state: dict) -> str:
        ev = json_line(line)
        if ev is None:
            return ""
        kind = ev.get("event")
        if kind == "init":
            init = ev.get("init") if isinstance(ev.get("init"), dict) else {}
            mode, agent = init.get("permission_mode"), init.get("agent")
            if mode != "strict" or agent != AGENT:   # the lockdown did not take: stop before the model is asked
                raise tool_guard(self.name, f"started with permission mode {mode!r} and agent {agent!r}, "
                                            "not research brain's locked ones")
            return ""
        if kind == "step_update":
            st = ev.get("step_update") if isinstance(ev.get("step_update"), dict) else {}
            step = str(st.get("step_type") or "")
            if step == "tool" or st.get("tool_name") or st.get("tool_info") or st.get("subagent_info"):
                info = st.get("tool_info") if isinstance(st.get("tool_info"), dict) else {}
                raise tool_guard(self.name, str(st.get("tool_name") or info.get("name") or step or "tool"))
            return str(st.get("text_delta") or "") if step == "agent_response" else ""
        if kind == "result":
            res = ev.get("result") if isinstance(ev.get("result"), dict) else {}
            if res.get("status") not in (None, "SUCCESS"):
                state["error"] = str(res.get("error") or res.get("status") or "the run failed")
                return ""
            whole = str(res.get("response") or "")   # a CLI that didn't stream: only what wasn't sent already
            em = state.get("emitted", "")
            if whole.strip() and not em.strip():
                return whole
        return ""

    def error(self, msg: str) -> AgentError:
        low = (msg or "").lower()
        if "flags provided but not defined" in low or "flag provided but not defined" in low or \
                ("--settings" in low and "invalid" in low) or "unknown agent" in low:
            return AgentError(f"{self.name} here is too old or too new for research brain (it said: "
                              f"{msg.strip()[:200]}). research brain was checked with {self.verified_version}. "
                              f"{self.update_hint}")
        if "keyring" in low or "keychain" in low:
            return AgentError(f"{self.name} couldn't read its sign-in from the system keychain (it said: "
                              f"{msg.strip()[:200]}). Open Terminal, run `agy` once and allow it to use the "
                              "keychain if asked, then try again.")
        if "model not specified" in low or "timed out waiting for available models" in low:
            return AgentError(f"{self.name} couldn't get its list of models from Google (it said: "
                              f"{msg.strip()[:200]}). Check the internet connection and try again; if it keeps "
                              "happening, run `agy models` in Terminal to see what it says.")
        return super().error(msg)


register(AntigravityBackend())
