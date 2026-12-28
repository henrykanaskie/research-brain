"""Google Antigravity CLI (`agy`), on the user's Google sign-in. Google's successor to the Gemini CLI: a
separate program with its own flags, settings and sign-in (the Gemini CLI itself is gone, and so is its adapter).

The lockdown is the same on macOS, Windows and Linux: the same command line, the same files and a private
home folder. Verified against Antigravity CLI 1.5.27 by running the real CLI against a local mock Gemini API
(`modelProvider: gemini`, injected by the test only) with a planted user folder (an MCP server, a plugin
with its own MCP server and hook, hooks, GEMINI.md / AGENTS.md files, a skill, an agent file named like
ours, settings that allow everything) and reading the requests: on macOS (2026-12-08, and once against
Google's service), and on Linux and Windows on GitHub's machines (the `antigravity` job of
.github/workflows/tests.yml, which also runs the CLI unlocked with the same planted folder to show that the
hook and the server do run there without the lockdown).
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
  The user's Antigravity folder is not read: the CLI keeps everything of the user's under the home folder
        (~/.gemini: MCP servers, hooks, plugins, rules, skills, agents, settings, conversations), and its
        home for the run is a private folder inside the run's own (HOME; on Windows also USERPROFILE,
        APPDATA, LOCALAPPDATA, HOMEDRIVE and HOMEPATH; the XDG_*_HOME variables are dropped). So no MCP
        server starts, no hook or plugin runs, no rules, skills or agents of the user's reach the model,
        and the conversation the CLI keeps is deleted with the run's folder.
  The sign-in, and nothing else of the user's, still reaches the CLI:
        macOS    the private home holds a link to the user's Keychains folder (the sign-in is a Keychain item)
        Windows  Credential Manager belongs to the Windows account, not to a folder: nothing to do
        Linux    the Secret Service (GNOME Keyring, KWallet) is reached over the session's D-Bus, not
                 through the home folder: nothing to do
        any      where the CLI keeps the sign-in in a file instead (no keyring: a computer without a
                 desktop session, WSL, SSH, a locked Keychain), that one file,
                 ~/.gemini/antigravity-cli/antigravity-oauth-token, is linked into the private home
        any      since 1.5.30 the CLI reads a keyring sign-in only when the empty file
                 ~/.gemini/antigravity-unified-session stands beside it (without it `agy models` says
                 "Please sign in" although the Keychain holds the sign-in): it is linked in too
  env   AGY_*, ANTIGRAVITY_* and API keys are dropped (the run uses the Google sign-in, never a paid key or
        another gateway); AGY_CA_CERT is kept; the CLI's auto-update is off.
  Tool guard: the first event must report permission mode "strict" and our agent, and any tool step kills
        the process group (ToolGuardError).

Web search (normal mode only; app/agents/policy.py is the one switch, secure mode is everything above with
nothing changed). A web answer (ask_web_stream: the globe, with web search allowed in Settings) differs from
every other run by one line: the agent file says `tools: [search_web]`. The settings file with `strict` and the
six deny rules, the flags, the private home and the environment are the same. The CLI cannot list a run's
tools (its first event names every tool it knows, the same list whatever the run allows), so each run is
checked by its steps: the first event must say `strict` and our agent, every tool step must be named
search_web, and any other tool, a subagent, a step without a name, a tool step before the first event or
more than WEB_MAX_SEARCHES searches kills the process group; the answer says why in plain words. Checked on
1.5.27 (2026-12-09, macOS): against the mock API with the planted folder the request offers search_web and
manage_task and nothing planted is used; a mock "model" that calls run_command, read_file, write_file,
read_url or invoke_subagent gets its step reported and the run killed with nothing done; against Google's
service the searches ran without a prompt, each announced before it finished. read_url stays denied: an
address can carry text to any server, a search query only to the company that already has the prompt.

Why a private home and not flags: the CLI has no switch for "no MCP servers, no hooks, no plugins". Checked
on 1.5.27 with the user's real folder in place: an MCP server listed in ~/.gemini/config/mcp_config.json is
started even when it is marked disabled, and when enabled the model is offered call_mcp_tool,
list_resources and read_resource; hooks from ~/.gemini/config/hooks.json run; a plugin's MCP server and
hooks run.

What was proven with an account and where: the run against Google's service was made on macOS only. On
Windows and Linux the lockdown is proven with the real CLI and a mock API (no account). That a sign-in kept
in Credential Manager or the Secret Service is found from the private home follows from how those stores
work and is not tested with an account. If it were not found, the CLI would say "not signed in": the
lockdown does not depend on it.

Pictures (stream_images). Print mode takes text only (its stream-json input refuses every content block but
text), and the CLI's own way to see a picture there is its read_file tool, which cannot be narrowed to one
file: with toolPermission "strict" every read is refused in a headless run whatever permissions.allow says,
and with any other value read_file opens any file on the computer without asking (checked on 1.5.30: a file
outside the workspace was read and sent to the model). So a picture never goes through a tool. It goes
through the CLI's Agent Client Protocol server instead, which takes a picture beside the text:

    agy acp --agent rb        (JSON-RPC on stdin and stdout: initialize, session/new, session/set_model,
                               session/prompt with the text and each picture as an image block)

The lockdown is the same one: our agent file with `tools: []` in the run's folder, the same environment and
private home. `agy acp` has no --settings switch, so the same SETTINGS are written where the CLI reads the
user's own, which in the private home is ours: <home>/.gemini/antigravity-cli/settings.json. The app answers
no request the server makes (it offers no file or terminal ability, and a permission request stops the run),
and any tool step the server reports kills the process group. Checked on 1.5.30 (2026-12-12, macOS) with the
real CLI against the mock Gemini API and the planted user folder: the picture reaches the model as inline
data, the model is offered manage_task alone, the system prompt is ours, nothing planted is used; a mock
"model" that calls read_file or run_command gets "unknown tool" and the run is killed with nothing read or
run. The CLI keeps the picture in the private home (deleted with the run's folder) and, before the answer,
asks a small Google model for a conversation title with the same text and picture: the same company, the
same sign-in. Not checked with a Google account: that the sign-in is found by `agy acp` as it is by print
mode.

Residual risk: one inert tool stays offered (manage_task). The CLI cuts a request longer than about 191,000
bytes from the END without saying so; longer prompts are fitted first (app/agents/fit.py) and the user is
told. Telemetry follows the user's Google account setting (there is no switch for one run).
"""
from __future__ import annotations

import datetime as _dt
import json
import os
import re
import sys
import threading
import time
from pathlib import Path
from typing import Iterator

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
# Web search (normal mode only, app/agents/policy.py; see "Security mode" in docs/agents.md): the one tool a web
# answer may use, Google's own search. The agent's allowlist becomes [search_web] and nothing else changes: the
# same settings (strict, every file, command, URL and MCP resource denied), the same private home, the same flags.
WEB_TOOL = "search_web"
WEB_MAX_SEARCHES = 20   # one answer's searches; a run that goes on searching is stopped (seen: 60 in four minutes)
AGENT_HEAD_WEB = AGENT_HEAD.replace("tools: []\n", f"tools: [{WEB_TOOL}]\n")
TERM = "PowerShell" if os.name == "nt" else "Terminal"   # what the user opens to type a command
MAX_PROMPT_BYTES = 180_000   # the CLI keeps about 191,500 bytes of a request and drops the rest, from the end


TOKEN_FILE = (".gemini", "antigravity-cli", "antigravity-oauth-token")   # the sign-in, where no keyring holds it
SESSION_MARK = (".gemini", "antigravity-unified-session")   # empty; says "the keyring holds a sign-in" (1.5.30)
USER_SETTINGS = (".gemini", "antigravity-cli", "settings.json")   # the user's settings: in a private home, ours
ACP_INIT, ACP_NEW, ACP_MODEL, ACP_PROMPT = 1, 2, 3, 4   # the ids of the four requests of a run with pictures
HOME_VARS = ("HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA", "HOMEDRIVE", "HOMEPATH", "XDG_CONFIG_HOME",
             "XDG_DATA_HOME", "XDG_CACHE_HOME", "XDG_STATE_HOME")


def _link(target: Path, link: Path, folder: bool = False) -> bool:
    """Make `link` stand for `target`: a symbolic link, or for a file where those need a privilege (Windows) a
    hard link, or a copy only this user can read (it is deleted with the run's folder)."""
    link.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    try:
        os.symlink(target, link, target_is_directory=folder)
        return True
    except OSError:
        if folder:
            return False
    try:
        os.link(target, link)
        return True
    except OSError:
        pass
    try:
        fd = os.open(str(link), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "wb") as f:
            f.write(target.read_bytes())
        return True
    except OSError:
        return False


def private_home(workdir: Path) -> dict:
    """The home folder the CLI gets for one run, as environment variables: an empty private folder holding
    only the way to the user's sign-in (see the module docstring). The same on every system."""
    home = workdir / "home"
    home.mkdir(parents=True, exist_ok=True, mode=0o700)
    env = {"HOME": str(home)}
    if os.name == "nt":
        roaming, local = home / "AppData" / "Roaming", home / "AppData" / "Local"
        roaming.mkdir(parents=True, exist_ok=True)
        local.mkdir(parents=True, exist_ok=True)
        drive, tail = os.path.splitdrive(str(home))
        env.update({"USERPROFILE": str(home), "APPDATA": str(roaming), "LOCALAPPDATA": str(local),
                    "HOMEDRIVE": drive, "HOMEPATH": tail or "\\"})
    elif sys.platform == "darwin":
        keys = Path.home() / "Library" / "Keychains"
        link = home / "Library" / "Keychains"
        if keys.is_dir() and not link.exists():
            _link(keys, link, folder=True)
    for part in (TOKEN_FILE, SESSION_MARK):
        theirs, mine = Path.home().joinpath(*part), home.joinpath(*part)
        if theirs.is_file() and not mine.exists():
            _link(theirs, mine)
    return env


def agent_file(system: str, web: bool = False) -> str:
    """Our agent: the frontmatter, then the system prompt as its text. The CLI hands that text to the model in
    named sections: what comes before the first top-level `# heading` as <System Prompt>, then one section per
    such heading with the heading as its tag (checked: every line arrives, `##` headings and code fences as
    written). A line of only dashes gets a leading space, so it can't be read as a second frontmatter divider.
    With `web`, the allowlist holds the one search tool instead of nothing."""
    lines = [(" " + ln) if ln.startswith("---") and set(ln.strip()) == {"-"} else ln for ln in system.splitlines()]
    return (AGENT_HEAD_WEB if web else AGENT_HEAD) + "\n".join(lines).strip() + "\n"


class AntigravityBackend(CliBackend):
    id = "antigravity"
    name = "Antigravity CLI"
    home = "https://antigravity.google/docs/getting-started"
    cost_note = ("Free with a personal Google account, within a weekly limit (per Google's plans page at the time "
                 "of writing; limits change). Paid Google AI plans raise it. `agy usage` shows what "
                 "is left.")
    bin_names = ("agy",)
    bin_env = "RB_ANTIGRAVITY_BIN"
    extra_paths = ("~/AppData/Local/agy/bin/agy",)
    verified_version = "1.5.27"
    update_hint = f"Open {TERM} and run `agy update`."
    install_hint = ("Install it from https://antigravity.google/docs/getting-started (the Antigravity CLI), then "
                    f"open {TERM}, run `agy` once and sign in with Google.")
    signin_hint = (f"Open {TERM}, run `agy`, choose “Google OAuth” and finish in the browser; then type `/exit` "
                   "and press Check again here.")

    lists_models_cheaply = True   # models() only hands back what the last sign-in check read
    reads_images = True           # beside the text, through the CLI's ACP server (stream_images): no tool

    def setup(self) -> list[str]:
        """The steps from nothing to a working Antigravity on this system, for Settings (text in `backticks` is
        something to type). The install commands and folders are the ones in Google's own install scripts."""
        if os.name == "nt":
            steps = [
                "Open PowerShell (press the Windows key, type PowerShell, press Enter) and paste: "
                "`irm https://antigravity.google/cli/install.ps1 | iex`",
                "Close that window, open a new PowerShell window and type `agy --version`. It prints a number such "
                f"as {self.verified_version}. If it says agy is not recognized, type "
                "`& \"$env:LOCALAPPDATA\\agy\\bin\\agy.exe\" --version` instead: that is where the program is, and "
                "research brain looks there too.",
            ]
        else:
            steps = [
                "Open Terminal and paste: `curl -fsSL https://antigravity.google/cli/install.sh | bash`",
                "Close that window, open a new Terminal window and type `agy --version`. It prints a number such "
                f"as {self.verified_version}. If it says the command is not found, type `~/.local/bin/agy --version` "
                "instead: that is where the program is, and research brain looks there too.",
            ]
        steps.append("Type `agy`. It may first ask about colours and layout (any answer is fine). When it asks how "
                     "to sign in, choose Google OAuth. A browser window opens: pick your Google account there and "
                     "allow the sign-in, then come back to this window.")
        if sys.platform.startswith("linux"):
            steps.append("No browser on this computer (a server, or you are connected over SSH)? Then `agy` prints "
                         "a web address instead: open it in a browser on any computer, sign in, and paste the code "
                         "the page shows back into the Terminal.")
        steps += [
            "When you see its prompt, type `/exit`.",
            "Check the sign-in: type `agy models`. A list of models means you are signed in. “Please sign in” "
            "means the browser step did not finish: type `agy` and sign in again.",
            f"Back here, press Check again. {self.name} should say “installed, signed in”. Choose it, then press "
            "Test: it asks one small question and shows the answer.",
        ]
        return steps

    def trouble(self) -> list[list[str]]:
        """What each message means and what to do, for Settings: [what you see, what to do]."""
        if os.name == "nt":
            where = "`%LOCALAPPDATA%\\agy\\bin` (and wherever the PATH points)"
        else:
            where = "`~/.local/bin` (and wherever the PATH points)"
        return [
            ["Couldn't find `agy`",
             f"The program is not installed, or it is in a folder research brain does not look in. Do step 1. "
             f"research brain looks in {where}. If it is installed and still not found, Settings, About, Setup check shows "
             "where research brain looked: press Locate there and point at the agy program."],
            ["installed, no sign-in seen (or “isn't signed in” after a question)",
             f"research brain saw no Google sign-in from inside its locked setup. If `agy models` lists models in {TERM}, you are signed in and the fault is research brain's: update it. Otherwise open {TERM}, type `agy`, choose Google OAuth, finish "
             "in the browser, type `/exit`, then press Check again. Signed in a while ago? A sign-in can run out: "
             "do the same again."],
            ["installed, but it could not check the sign-in",
             f"Google did not answer. Check the internet connection and press Check again. In {TERM}, `agy models` "
             "shows the same check with Google's own words."],
            ["Signed in, but Test shows an error",
             f"The words after “error:” or “It said:” are the program's own. Open {TERM}, type `agy` and ask it "
             "anything. If that fails too, the trouble is with the Google account or Google's service, and "
             "research brain cannot change it; if it works there and not here, type `agy update` and press Test "
             "again."],
            ["usage limit reached",
             f"The account's limit for now is used up. `agy usage` in {TERM} shows what is left and when it starts "
             "again. Wait, or choose another AI here."],
            ["too old or too new for research brain",
             f"research brain was checked with version {self.verified_version}. Type `agy update` in {TERM}, then "
             "press Check again."],
            ["Stopped: it tried to use a tool",
             "research brain never lets an AI run commands or read your files, and stopped the answer when "
             "Antigravity tried. Nothing was run. Ask again; if it keeps happening, update research brain."],
        ]

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._models: list[str] = []
        self._notice: tuple[float, str] = (0.0, "")

    # ------------------------------------------------------------ where the program is
    def find(self) -> str | None:
        """RB_ANTIGRAVITY_BIN, the PATH, the usual install folders (Google's installer: ~/.local/bin, on Windows
        %LOCALAPPDATA%\\agy\\bin, also when AppData is not under the home folder)."""
        path = super().find()
        from .. import procs
        local = os.environ.get("LOCALAPPDATA", "").strip()
        if not path and procs.WINDOWS and local:
            cand = str(Path(local) / "agy" / "bin" / "agy.exe")
            path = cand if procs.runnable(cand) else None
        return path

    # ------------------------------------------------------------ environment and files
    def _env(self, workdir: Path) -> dict:
        return env_without(prefixes=("AGY_", "ANTIGRAVITY_", "JETSKI_"), keep=("AGY_CA_CERT",),
                           names=("GOOGLE_GEMINI_BASE_URL", "GOOGLE_CLOUD_QUOTA_PROJECT", "GOOGLE_CLOUD_LOCATION",
                                  *HOME_VARS),
                           force={"AGY_CLI_DISABLE_AUTO_UPDATE": "true", **private_home(workdir)},
                           keep_api_keys=False)

    def _default_gemini_model(self) -> str:
        """When the user leaves Model on Default, prefer a Gemini model from `agy models` so Antigravity uses
        Google's Gemini quota pool rather than silently burning the Claude & GPT pool."""
        with self._lock:
            ms = list(self._models)
        if not ms:
            return ""
        gems = [m for m in ms if m.lower().startswith("gemini") and "orchestrator" not in m.lower()]
        for pref in ("gemini-4-neon-medium", "gemini-4-carbon-medium", "gemini-4-hydrogen-medium"):
            if pref in gems:
                return pref
        return gems[0] if gems else ""

    def effort_args(self, level: str) -> list[str]:
        # `--effort <level>` (its --help, checked 2026-12-15): low, medium, high, xhigh
        return ["--effort", level] if level in ("low", "medium", "high", "xhigh") else []

    def command(self, path: str, prompt: str, system: str, model: str | None, workdir: Path,
                tools: tuple = ()) -> Invocation:
        """`tools`: what app/agents/policy.py allows this run (ask_web_stream passes it). Only this file's own
        WEB_TOOL is ever taken from it; any other name is ignored, and () is the run with no tool at all."""
        write_private(workdir / ".agents" / "agents" / f"{AGENT}.md", agent_file(system, WEB_TOOL in tuple(tools)))
        settings = write_private(workdir / ".rb" / "settings.json", json.dumps(SETTINGS, indent=1))
        cmd = [path, *FLAGS, "--settings", str(settings)]
        chosen = model or self._default_gemini_model()
        if chosen:
            cmd += ["--model", chosen]
        return Invocation(cmd, self._fitted(prompt), self._env(workdir))

    # ------------------------------------------------------------ web search (the one tool, normal mode only)
    def web_search(self) -> bool:
        """This backend may answer with its own web search now: only in normal mode (app/agents/policy.py, the
        one switch; no environment variable). Not in secure mode because the CLI does not report which tools a
        run has (its first event lists every tool it knows, the same list whatever the run may use), so the
        check on each run is the tool steps, not a tool list: see ask_web_stream."""
        from . import policy
        return WEB_TOOL in policy.web_tools(self.id)

    def ask_web_stream(self, prompt: str, *, system: str = "", timeout: float = 180,
                       steps: list | None = None) -> Iterator[str]:
        """ask_stream() with Google's web search as the one tool the model may use. The same lockdown as every
        run, except that our agent's allowlist is [search_web]. Checked on every run: the first event (permission
        mode "strict", our agent) and every tool step, which must be a search_web step and nothing else (any
        other tool, a subagent, a step without a name or a step before the first event kills the process group).
        Like ask_stream it goes through the privacy check every send goes through (app/agents/__init__.py wraps
        it). `steps`: a list that gets {"tool", "query"} for each search as it starts; an empty piece is yielded
        then, so the caller can show it before the answer's first word."""
        from .. import fsio
        from . import policy
        from ._cli import DEFAULT_SYSTEM
        from .base import StreamProcess
        tools = policy.web_tools(self.id)
        if WEB_TOOL not in tools:
            raise AgentError(f"Web search with {self.name} is off: it needs normal mode (Settings, AI agent).")
        path = self.find()
        if not path:
            raise AgentError(f"Couldn't find `{self.bin_names[0]}`. {self.install_hint}".strip())
        workdir = private_workdir(f"{self.id}_")
        try:
            inv = self.command(path, prompt, system or DEFAULT_SYSTEM, self.model(), workdir, tools=tools)
            state: dict = {"emitted": "", "web": True, "queries": []}
            seen = 0
            with StreamProcess(inv.cmd, stdin=inv.stdin, timeout=timeout, cwd=workdir, env=inv.env,
                               label=self.name) as sp:
                for line in sp.lines():
                    piece = self.parse(line, state)   # raises ToolGuardError -> group killed on exit
                    if len(state["queries"]) > seen:
                        if steps is not None:
                            steps.extend({"tool": WEB_TOOL, "query": q} for q in state["queries"][seen:])
                        seen = len(state["queries"])
                        yield ""
                    if piece:
                        state["emitted"] += piece
                        yield piece
            self.finish(state, sp.returncode, sp.stderr)
        finally:
            fsio.remove_tree(workdir)

    # ------------------------------------------------------------ pictures (the CLI's ACP server, no tool)
    def ask_images(self, prompt: str, images: list[tuple[str, str]], *, system: str = "", timeout: float = 300) -> str:
        return "".join(self.stream_images(prompt, images, system=system, timeout=timeout)).strip()

    def stream_images(self, prompt: str, images: list[tuple[str, str]], *, system: str = "",
                      heartbeat: float | None = None, timeout: float = 300,
                      effort: str | None = None) -> Iterator[str]:
        """An answer about `images` ([(media type, base64)]) and the text, as it arrives. The pictures go beside
        the text as image blocks of one ACP prompt (see "Pictures" in the module docstring): the model gets no
        tool, and any tool step, permission request or other request from the server kills the process group."""
        from .. import fsio
        from ._cli import DEFAULT_SYSTEM
        from .base import StreamProcess
        path = self.find()
        if not path:
            raise AgentError(f"Couldn't find `{self.bin_names[0]}`. {self.install_hint}".strip())
        workdir = private_workdir(f"{self.id}_")
        try:
            # (`effort` is taken and not used: `agy acp` has no effort flag, its --help checked 2026-12-15; an
            # answer about pictures runs at the model's own level)
            inv = self.acp_command(path, system or DEFAULT_SYSTEM, workdir)
            model = self.model() or self._default_gemini_model()
            blocks = [{"type": "text", "text": self._fitted(prompt)}]
            blocks += [{"type": "image", "mimeType": kind, "data": data} for kind, data in images]
            state: dict = {"emitted": "", "session": "", "ready": False, "done": False}
            step = "open"   # open -> (model ->) asked

            def msg(n: int, method: str, params: dict) -> str:
                return json.dumps({"jsonrpc": "2.0", "id": n, "method": method, "params": params}) + "\n"
            start = msg(ACP_INIT, "initialize", {"protocolVersion": 1, "clientCapabilities": {
                "fs": {"readTextFile": False, "writeTextFile": False}, "terminal": False}})
            start += msg(ACP_NEW, "session/new", {"cwd": str(workdir), "mcpServers": []})
            with StreamProcess(inv.cmd, stdin=start, timeout=timeout, cwd=workdir, env=inv.env, label=self.name,
                               keep_stdin=True) as sp:
                for line in sp.lines(heartbeat=heartbeat):
                    if not line:
                        if heartbeat:
                            yield ""
                        continue
                    piece = self.parse_acp(line, state)   # raises ToolGuardError -> group killed on exit
                    if step == "open" and state["session"]:   # the session is there: choose the model first
                        step = "model"
                        if model:
                            sp.send(msg(ACP_MODEL, "session/set_model", {"sessionId": state["session"], "modelId": model}))
                        else:
                            state["ready"] = True
                    if step == "model" and state["ready"]:    # then ask, once
                        step = "asked"
                        sp.send(msg(ACP_PROMPT, "session/prompt", {"sessionId": state["session"], "prompt": blocks}))
                    if piece:
                        state["emitted"] += piece
                        yield piece
                    if state["done"] or state.get("error"):
                        break
            self.finish(state, None, sp.stderr)
        finally:
            fsio.remove_tree(workdir)

    def acp_command(self, path: str, system: str, workdir: Path) -> Invocation:
        """`agy acp` locked like every run: our agent with no tool, the run's private home, and SETTINGS written
        where the server reads the user's own settings (it has no --settings switch), which there is our file."""
        write_private(workdir / ".agents" / "agents" / f"{AGENT}.md", agent_file(system))
        env = self._env(workdir)
        write_private(Path(env["HOME"]).joinpath(*USER_SETTINGS), json.dumps(SETTINGS, indent=1))
        return Invocation([path, "acp", "--agent", AGENT], "", env)

    def parse_acp(self, line: str, state: dict) -> str:
        """One line from the ACP server: the answer's next piece, or "". Sets state["session"] when the session
        opens, state["done"] when the answer ends and state["error"] when the server reports a failure."""
        ev = json_line(line)
        if not isinstance(ev, dict):
            return ""
        method = ev.get("method")
        if method and method != "session/update":
            # a request to us: to approve a tool, read or write a file, open a terminal. None is ever answered.
            raise tool_guard(self.name, str(method)[:80])
        if method == "session/update":
            params = ev.get("params") if isinstance(ev.get("params"), dict) else {}
            up = params.get("update") if isinstance(params.get("update"), dict) else {}
            kind = str(up.get("sessionUpdate") or "")
            if kind.startswith("tool_call") or up.get("toolCallId"):
                raise tool_guard(self.name, str(up.get("name") or up.get("kind") or kind)[:80])
            if kind == "agent_message_chunk":
                content = up.get("content") if isinstance(up.get("content"), dict) else {}
                return str(content.get("text") or "") if content.get("type") == "text" else ""
            return ""
        err = ev.get("error")
        if err:
            said = err.get("message") if isinstance(err, dict) else err
            data = err.get("data") if isinstance(err, dict) else ""
            state["error"] = (str(said or "the run failed") + (f" ({str(data)[:200]})" if data else ""))[:400]
            return ""
        res = ev.get("result") if isinstance(ev.get("result"), dict) else {}
        if ev.get("id") == ACP_NEW:
            state["session"] = str(res.get("sessionId") or "")
            if not state["session"]:
                state["error"] = "it opened no session"
        elif ev.get("id") == ACP_MODEL:
            state["ready"] = True
        elif ev.get("id") == ACP_PROMPT:
            state["done"] = True
            use = res.get("usage") if isinstance(res.get("usage"), dict) else {}
            try:   # the same record a print-mode run leaves (app/planlimits.py), from the server's own names
                from .. import planlimits
                planlimits.observe({"event": "result", "result": {"status": "SUCCESS", "usage": {
                    "input_tokens": use.get("inputTokens", 0), "output_tokens": use.get("outputTokens", 0),
                    "thinking_tokens": use.get("thoughtTokens", 0), "cache_read_tokens": use.get("cachedReadTokens", 0),
                    "total_tokens": use.get("totalTokens", 0)}}}, self.id)
            except Exception:
                pass
            if res.get("stopReason") not in (None, "end_turn", "max_tokens"):
                state["error"] = f"it stopped early ({res.get('stopReason')})"
        return ""

    def _web_guard(self, what: str) -> Exception:
        """A web answer did something other than search: said in plain words (the run is killed by the caller)."""
        from .base import ToolGuardError
        return ToolGuardError(f"Stopped {self.name}: in normal mode it may only search the web, and {what}. "
                              "The answer was stopped at once and nothing else was run. Ask again; if it keeps "
                              "happening, switch back to secure mode in Settings.")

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
        and fails with "Please sign in" when there is no sign-in. Its list is kept for models().
        Not asked while Offline is on (app/netgate.py): the sign-in is then unknown, and the agent stays usable."""
        from .. import netgate
        if netgate.offline():
            return None, ("Offline is on (Settings, Permissions), so the sign-in wasn't checked: that asks Google. "
                          + self.signin_hint)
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

    def poll_usage(self) -> list[dict] | None:
        """Read live quota windows from `agy usage` inside a private home (same isolation as `signed_in`)."""
        path = self.find()
        if not path:
            return None
        wd = private_workdir("antigravity_usage_")
        try:
            code, out, _err = run_process([path, "usage"], timeout=15, cwd=wd, env=self._env(wd))
        except AgentError:
            return None
        finally:
            from .. import fsio
            fsio.remove_tree(wd)
        if code != 0 or not out:
            return None
        rows = parse_usage_output(out)
        return rows or None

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
            if state.get("web") and WEB_TOOL not in (init.get("tools") if isinstance(init.get("tools"), list) else []):
                raise self._web_guard(f"this version does not list {WEB_TOOL} among the tools it knows")
            state["inited"] = True
            return ""
        if kind == "step_update":
            st = ev.get("step_update") if isinstance(ev.get("step_update"), dict) else {}
            step = str(st.get("step_type") or "")
            if step == "tool" or st.get("tool_name") or st.get("tool_info") or st.get("subagent_info"):
                info = st.get("tool_info") if isinstance(st.get("tool_info"), dict) else {}
                name = str(st.get("tool_name") or info.get("name") or "")
                if not state.get("web"):
                    raise tool_guard(self.name, name or step or "tool")
                # a web answer (ask_web_stream): its one tool is Google's search, and every step is checked
                if not state.get("inited"):   # a tool before the locked start was confirmed
                    raise self._web_guard("it used a tool before the run reported its mode")
                if st.get("subagent_info"):
                    raise self._web_guard("it tried to start a second agent")
                if step != "tool" or not st.get("tool_name"):
                    raise self._web_guard("it ran a step that did not say which tool it was"
                                          + (f" ({name})" if name else ""))
                if st.get("tool_name") != WEB_TOOL or info.get("name", WEB_TOOL) != WEB_TOOL:
                    other = next((n for n in (st.get("tool_name"), info.get("name")) if n != WEB_TOOL), name)
                    raise self._web_guard(f"it tried to use another tool ({str(other)[:80]})")
                at = st.get("step_index")
                if at not in state.setdefault("search_steps", []):   # one search, however often it reports
                    state["search_steps"].append(at)
                    args = info.get("parameters") if isinstance(info.get("parameters"), dict) else {}
                    query = args.get("query")
                    state.setdefault("queries", []).append(str(query)[:300] if isinstance(query, str) else "")
                    if len(state["search_steps"]) > WEB_MAX_SEARCHES:
                        raise self._web_guard(f"it searched more than {WEB_MAX_SEARCHES} times for one answer")
                return ""
            return str(st.get("text_delta") or "") if step == "agent_response" else ""
        if kind == "result":
            try:
                from .. import planlimits
                planlimits.observe(ev, self.id)
            except Exception:
                pass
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
                              f"{msg.strip()[:200]}). Open {TERM}, run `agy` once and allow it to use the "
                              "keychain if asked, then try again.")
        if "model not specified" in low or "timed out waiting for available models" in low:
            return AgentError(f"{self.name} couldn't get its list of models from Google (it said: "
                              f"{msg.strip()[:200]}). Check the internet connection and try again; if it keeps "
                              "happening, run `agy models` in {TERM} to see what it says.")
        return super().error(msg)


_ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")
_USAGE_LINE_RE = re.compile(
    r"^(?P<group>.+?)(?:\t+|\s{2,})(?P<win>Five Hour|Weekly|Daily|Monthly)\s+Limit\s+"
    r"(?P<dir>Remaining|Used)(?:\t+|\s+)(?P<pct>\d+(?:\.\d+)?)%"
    r"(?:(?:\t+|\s+)(?P<reset>\d{4}-\d{2}-\d{2}(?:T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:?\d{2})?|\s+\d{2}:\d{2}(?:\s+[A-Z]{2,5})?)))?\s*$",
    re.IGNORECASE,
)
_TZ_OFFSETS = {
    "UTC": 0, "GMT": 0, "EST": -5, "EDT": -4, "CST": -6, "CDT": -5,
    "MST": -7, "MDT": -6, "PST": -8, "PDT": -7, "AKST": -9, "AKDT": -8,
    "HST": -10, "CET": 1, "CEST": 2, "BST": 1, "IST": 5.5, "JST": 9,
    "KST": 9, "AEST": 10, "AEDT": 11,
}
_GROUP_SLUGS = {
    "gemini models": "gemini",
    "claude and gpt models": "claude_gpt",
}
_WIN_SLUGS = {
    "five hour": "five_hour",
    "weekly": "seven_day",
    "daily": "day",
    "monthly": "month",
}


def _parse_reset_ts(raw: str | None) -> float | None:
    if not raw or not raw.strip():
        return None
    s = raw.strip()
    if "T" in s.split()[0]:  # non-TTY TSV emits ISO-8601 UTC (e.g. 2026-12-17T17:30:05Z)
        try:
            d = _dt.datetime.fromisoformat(s.replace("Z", "+00:00"))
            return (d if d.tzinfo else d.astimezone()).timestamp()
        except ValueError:
            return None
    parts = s.split()
    if len(parts) < 2:
        return None
    try:
        dt = _dt.datetime.strptime(f"{parts[0]} {parts[1]}", "%Y-%m-%d %H:%M")
    except ValueError:
        return None
    tz_abbr = parts[2].upper() if len(parts) >= 3 else ""
    if tz_abbr in _TZ_OFFSETS:
        tz = _dt.timezone(_dt.timedelta(hours=_TZ_OFFSETS[tz_abbr]))
        return dt.replace(tzinfo=tz).timestamp()
    return dt.astimezone().timestamp()


def parse_usage_output(text: str) -> list[dict]:
    """Parse `agy usage` table lines into planlimits window dicts:
    [{window, used, resets_at, status, source}]."""
    out: list[dict] = []
    for raw_line in (text or "").splitlines():
        # Strip spinner carriage-return updates and ANSI codes
        line = _ANSI_RE.sub("", raw_line.split("\r")[-1]).strip()
        if not line:
            continue
        m = _USAGE_LINE_RE.match(line)
        if not m:
            continue
        group_raw = m.group("group").strip()
        gslug = _GROUP_SLUGS.get(group_raw.lower()) or re.sub(r"[^a-z0-9]+", "_", group_raw.lower()).strip("_")
        wslug = _WIN_SLUGS.get(m.group("win").lower(), "seven_day")
        pct = float(m.group("pct"))
        used = (100.0 - pct) / 100.0 if m.group("dir").lower() == "remaining" else pct / 100.0
        used = round(max(0.0, min(1.0, used)), 4)
        resets_at = _parse_reset_ts(m.group("reset"))
        out.append({
            "window": f"{gslug}_{wslug}",
            "used": used,
            "resets_at": resets_at,
            "status": "rejected" if used >= 1.0 else "allowed",
            "source": "reported by Antigravity CLI",
        })
    return out


register(AntigravityBackend())
