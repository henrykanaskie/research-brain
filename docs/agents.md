# AI agents on your computer

research_brain can use an AI agent CLI you already have and are signed in to, so you don't need an API key.
Whichever one you pick, research_brain runs it **with no tools**. The model gets the text of your question and
the passages from your library, and it answers in text. It can't run commands, open files, browse the web
or start MCP servers. Research mode works the same way: the model replies with small JSON actions and
research_brain runs them against your library itself (`app/agents/research.py`).

There are two modes, **secure** (the default) and **normal**; see [Security mode](#security-mode-secure-and-normal).
Everything on this page describes secure mode unless it says otherwise. Normal mode adds one thing, an AI's own
web search where it was checked to come alone (today: Antigravity), and loosens nothing else.

This page covers the CLI adapters in `app/agents/` (`codex.py`, `antigravity.py`, `gemini.py`, `copilot.py`, `opencode.py`,
`qwen.py`, `cursor.py`, all built on `_cli.py`). Claude Code is in `app/claude_cli.py`. Ollama and
OpenAI-compatible local servers are in `ollama.py` and `openai_local.py`.

## What every adapter does

- **A private, empty working folder** for each call. It is a fresh `0700` folder under
  `~/.cache/research_brain/` (`~/Library/Caches/research_brain/` on macOS), and no folder above it is
  writable by other users. It holds only the lockdown files the adapter writes, and it is deleted afterwards.
  Agents read instruction files (`AGENTS.md`, `GEMINI.md`, ...) and project config from their working
  folder, so nothing can be planted next to them.
- **A scrubbed environment.** These are never passed on: `NODE_OPTIONS`, `NODE_PATH`, `LD_PRELOAD`,
  `BASH_ENV`, research_brain's own `RB_AGENT_*`, and each CLI's variables that could approve tools, add
  config or point it at other settings (listed per agent below). Telemetry and auto-update are turned off
  wherever the CLI has a switch for it.
- **The strictest non-interactive mode**, with every switch the CLI has for removing tools, MCP servers,
  extensions, hooks, skills, plugins and instruction files. Nothing auto-approves: no `--yolo`,
  `--allow-all`, `--force` or `--auto`, and no approval mode that runs tools without asking.
- **Our system prompt** replaces the CLI's coding-agent prompt wherever the CLI allows it.
- **The prompt goes on stdin**, so there is no command-line length limit (Cursor is the exception).
- **A tool guard.** Each CLI's JSON event stream is read line by line. Any tool-call event kills the whole
  process group at once and raises `ToolGuardError`. Where the CLI reports the session's tools at startup
  (Qwen Code, and Copilot's MCP server list), that report is checked before any output.
- **A hard timeout.** The process group is also killed when the call times out or when the consumer goes
  away, for example when the browser tab closes.

## Security mode: secure and normal

One choice for the whole app, in **Library settings › Permissions › What the AI may do**
(`app/agents/policy.py`, `PUT /api/agents/mode`). The panel shows it as one of three switches, beside web search
with the globe (the privacy setting `web_search`) and Agent Video Studio (`app/agent_video.py`): **Barebones** is
none of them, **Advanced** all three, **Custom** any mix. The preset is read off the switches; it is not a
setting of its own, so each switch keeps its one home on the server. "Antigravity's own Google search" in the
panel is normal mode below; switching it on asks first. Pressing the globe while web search is off asks once
and switches it on for a yes (`static/aimode.js`).

**Secure** (the default, for a new install and after an update) is the lockdown described on this page, with
nothing changed: the same command lines, files, environment and guards. The model only writes text. Its own web
search exists only where the app can read the run's tool list before the model is asked (Claude Code:
`WebSearch` and `WebFetch`, checked on every run). With any other AI the globe makes research_brain itself
search published papers (`app/litsearch.py`) and the model keeps no tool.

**Normal** is secure, plus an AI's **own web search** where a check with the real CLI showed that the search tool
comes alone and that every step is reported while it runs. Today the table has one such row:

| AI | Secure, globe on | Normal, globe on |
| --- | --- | --- |
| Claude Code | `WebSearch`, `WebFetch` (tool list checked per run) | the same |
| Antigravity CLI | none; the app's paper search | `search_web` (each step checked) |
| Codex, Gemini, Copilot, OpenCode, Qwen, Ollama, local servers | none; the app's paper search | the same as secure |

What normal mode does **not** unlock, for any AI, and what no setting unlocks in a chat, critique, summary or
Research run: reading or writing files, running
commands, fetching a web address (Antigravity's `read_url` stays denied), your MCP servers, plugins, hooks and
skills, and sub-agents. The line: a mistake in normal mode may cost a search query that the AI's own provider
sees, never a file read, changed or sent. A backend gets a row only after the check Antigravity had (real CLI,
mock model server, planted user folder). Codex has none because its web search exists only inside code mode,
which runs local JavaScript.

The one exception is not a mode and not a chat: **Agent Video Studio** (`app/agent_video.py`), a separate opt-in
switch that is off by default. There the agent does get a shell and file tools, in a scratch folder inside an OS
sandbox (Claude Code inside Anthropic's sandbox runtime on macOS and Linux; on Windows Claude Code has no sandbox
and is not confined, which the page states). It uses none of the adapters on this page. See
[SECURITY.md](../SECURITY.md#videos-appmanim_apipy-appagent_videopy).

**Antigravity in normal mode.** Only a web answer (the globe on, web search allowed in Settings, and the one-time
confirmation before your own writing goes along) differs from a secure run, and by one line: the agent file's
allowlist is `tools: [search_web]` instead of `tools: []`. The settings file (`toolPermission: strict` and the six
deny rules), the flags, the private home and the environment are the same bytes. The CLI cannot list a run's
tools (its first event names every tool it knows, whatever the run allows), so the proof on each run is the steps:

- the first event must say permission mode `strict` and our agent, and must list `search_web` among the known tools;
- every tool step must be named `search_web` (in `tool_name`, and in `tool_info.name` when that is present);
- any other tool, a sub-agent, a step that does not name its tool, or a tool step before the first event kills
  the process group, and the answer says why in plain words;
- more than 20 searches for one answer stops the run too.

Checked on 2026-12-09 with Antigravity CLI `1.5.27` on macOS: against the mock model server with the planted
folder the request offers exactly `search_web` and the inert `manage_task`, and nothing planted is used; when the
mock "model" calls `run_command`, `read_file`, `write_file`, `read_url` or `invoke_subagent` by name, the CLI
reports the step and the guard kills the run before anything happens (no file appears, the secret file's text
reaches no request, the address gets no visit). Against Google's service a web answer ran its searches with no
prompt, each announced before it finished.

**What you see.** A "Normal mode" chip above the globe while the mode is normal. Each search is shown with its
words while it runs, and the answer keeps a line listing them. Antigravity's search can hand the model Google
redirect links named for the site (`vertexaisearch.cloud.google.com/grounding-api-redirect/...`); such a link is
shown under that name marked "(search result)", never as the page's address, and research_brain does not open the
links of such an answer: an On deck card comes only from a DOI or arXiv id written in the answer and found in
the registry (`app/ownweb.py`).

**How the mode is stored and changed.** `ai_mode` in the app's own `settings.json` (the app data folder), never in
a library: a library can be imported, restored or synced, so no file in it may say what the AI is allowed to do.
`policy.mode()` answers `normal` only for exactly that saved word; a missing or broken file, another type or
spelling, or any error answers `secure`. The one writer is `PUT /api/agents/mode`, behind the same security
middleware as every route (this app's own pages on this computer, a JSON body). No environment variable, command
line switch, chat directive, agent tool, palette command or model output reads or writes it. Going to normal asks
first; going back to secure takes effect at once.

**Tests.** `tests/test_ai_mode.py` (every error path answers secure; what cannot set the mode; the route with a
foreign Origin and Host; the server's web paths in each mode), `tests/test_agent_cli_adapters.py` (for every CLI:
an ordinary run in normal mode is started with the same bytes as in secure mode; the Antigravity web run's one
line of difference; the step guard; the real CLI with the planted folder and a "model" that calls other tools),
`tests/e2e/test_ai_mode_e2e.py` (the Settings choice, the confirmation, the chip, the search steps).

### How this was verified

Every supported adapter was checked against the real CLI release listed below on 2026-11-10 (Antigravity on
2026-12-08). The real CLI
ran with the adapter's exact command line, but pointed at a **local mock model server** through its own
custom-endpoint setting. The mock recorded every request the CLI sent. A **planted user config** sat next to
it: a hook that leaves a marker file, an MCP server that leaves a marker file, an extension, skills, and
`AGENTS.md`/`GEMINI.md`/`QWEN.md`/`copilot-instructions.md` files. Each lockdown below passed these checks:
the recorded requests offer **no tools**, they carry our system prompt and none of the planted
instructions, no hook ran, and no MCP server started. We also weakened the lockdown on purpose, for
example by dropping Copilot's hook switch or Qwen's tool exclusions, and the checks failed.

`tests/test_agent_cli_adapters.py` repeats all of this:

- With **fake executables** (always run). These check the exact flags, that no auto-approve flag is
  present, environment scrubbing, the private folder, the streaming parse, that a tool event kills the
  process group, timeout and early-close kills, error messages and sign-in detection.
- Against the **real CLIs** when they are installed (skipped otherwise; set `RB_TEST_REAL_CLIS=0` to skip
  them). These check that every flag we rely on still appears in `--help` (`codex features list` too), and
  they run the mock-server checks above. A CLI update that drops or renames a switch fails these tests.

## What each model can do: the check

research brain sends every AI the same kinds of request, but not every model can follow the same instructions.
A capable model gets the app's full brief for charts, diagrams, slides and pages; a small one does better with a
short brief, and with a page the app builds from a short description. Which one a model gets used to be decided
by one question, "is it a model server on this computer". It is now decided per model, from a small check
(`app/capability.py`).

**What the check sends.** Three short requests with fixed, made-up content, and a fourth with a small made-up
picture when the AI can be handed one:

| Part | The request | How the answer is scored |
| --- | --- | --- |
| Exact instructions, and data | Four sensor readings; answer in an exact shape (one sentence with a marker, a `chart` block of JSON with the sum, the word END) | Five rules about the shape; the JSON must parse and hold the right numbers |
| A page | A small page with four pieces of the page kit described in the request (two sliders, two result tiles) | Read as text: one block named `page`, a complete document, the names and ranges asked for, one script that fills both tiles, nothing loaded from elsewhere, brackets that match. The page is not run |
| A long request | About 4,000 words of a made-up stock list with a check word at the very start, asked for at the end | The check word comes back (a server that cuts the front of a long prompt loses it) |
| Pictures | A plain orange square: "which colour" | The word orange |

Facts that cost nothing are read first: Ollama says whether a model takes pictures, so a model that does not is
not shown one.

**What it costs.** Three or four small requests, once per model: about 6 seconds in all with Claude Opus, about
two and a half minutes with a 14B model on a Mac (most of it reading the long request). It runs when you press
**Check what it can do** in Library settings › AI, and once by itself when you choose an AI
or model there that has not been checked. It never runs when you ask a question.

**What it never does.** It sends nothing from a library: the requests are constants in the file. It adds no flag
and no tool: each request goes through the adapter's own `ask`, `ask_parts` or `ask_images`, so the lockdown
above, the privacy check, the send log (purpose "model check") and the usage buffer are the ones every question
meets. Claude is asked at effort "low".

**What follows from it.** The record is kept in the app's `settings.json` (`agent_capabilities`), one entry per
AI, saved model and saved address, on this computer. `formats.tier_for(agent)` reads it:

- A finished check: the full brief only when the model kept all five rules, wrote data that parsed with the
  right numbers and kept the start of the long request; otherwise the short brief. The full page brief only when
  the page part passed as well; otherwise the JSON page spec, which the app turns into the page.
- No finished check: what is known of the kind of AI, which is what the app did before: an agent CLI gets the
  full brief, a model server on this computer the short one.
- A check that could not run (not signed in, the server is off, the plan's buffer) changes nothing and says why.
  A part that failed later in a check counts as "cannot".

Three things stay tied to "runs on this computer", whatever a check found: a local model's pages are still built
by the app from a JSON page spec (`LOCAL_WRITES_PAGES` in `app/capability.py`: the check cannot run a page, and
the full page brief has not been tried with a local model), its makes stay at the quick reading level (it reads
slowly), and it writes to memory only when you turned that on.

Settings shows the result under each AI in plain words, one line per part. Other features can ask
`capability.view(agent)`: `can` holds `brief`, `json`, `page`, `context` and `images` as true, false or null (not
checked), `tier` and `page` the briefs chosen.

The composer's **Make** menu reads the same record (`capability.make_menu`, `static/makepicker.js`). With a model
that passed the check it is the menu as always. With one on the short brief every choice stays, and the ones it
makes in a simpler form say so in a few words, with why on hover: fewer kinds of chart, plain boxes and arrows, a
short outline the app designs, and a page the app builds from a description (also for a capable model on this
computer, since its pages are built by the app). A model that takes no pictures gets one line saying so. A model
not checked yet gets the menu as it was and one quiet line with a link to Settings. Nothing is hidden or turned
off, since every choice works with every AI. The menu follows a change of AI or model and never starts a check.

Checked for real on 2026-12-09: Claude Code with Opus passed all five parts; Ollama's qwen2.5-coder:14b passed
the four it could be given (it takes no pictures); llama3.1:8b, asked only for the page, wrote the right script
but a piece of a page in a block of another name, so it keeps the short brief. Their answers are kept word for
word in `tests/test_capability.py`.

## Supported agents

### Codex CLI (OpenAI)

| | |
| --- | --- |
| Verified against | `codex-cli 0.167.1`; checked again on 0.167.1, 0.175.0 and 0.176.0-alpha.10 on 2026-12-09, with the mock server and with a real model |
| Install / sign in | `npm i -g @openai/codex` (or `brew install codex`), then run `codex` and sign in with ChatGPT |
| Cost | Uses your ChatGPT plan; counts against that plan's Codex limits. |
| Invocation | `codex exec --json --strict-config --ephemeral --ignore-user-config --ignore-rules --skip-git-repo-check --sandbox read-only --cd <private> --color never [-m MODEL] -c approval_policy="never" -c web_search="disabled" -c project_doc_max_bytes=0 -c mcp_servers={} -c skills.bundled.enabled=false -c skills.include_instructions=false -c model_instructions_file=<private file> -c history.persistence="none" -c analytics.enabled=false -c feedback.enabled=false -c check_for_update_on_startup=false -c agents.enabled=false -c model_catalog_json=<private file> --disable shell_tool --disable unified_exec --disable view_image --disable multi_agent --disable goals --disable apps --disable plugins --disable hooks --disable memories --disable image_generation --disable browser_use --disable computer_use --disable in_app_browser --disable tool_suggest --disable sleep_tool --disable skill_search --disable shell_snapshot --disable remote_plugin --disable code_mode_host -` (prompt on stdin) |
| How tools are removed | Every tool feature is disabled; `web_search="disabled"`; no MCP servers. `--ignore-user-config` skips `~/.codex/config.toml`, with its MCP servers, profiles, hooks and notify command; sign-in still comes from `CODEX_HOME`. Bundled and user skills are off. `--strict-config` makes an unknown `-c` key an error, and an unknown `--disable` feature is an error too, so a setting renamed in a later release fails closed instead of being ignored. The read-only sandbox with approval `never` is a second layer. Our instructions replace the coding-agent prompt. |
| The model list | Codex keeps the list of models OpenAI sends it in `CODEX_HOME/models_cache.json`, and each entry can switch tools on by itself, whatever the flags say: `apply_patch`, the sub-agent tools (`spawn_agent` and five more), a clock, the MCP resource tools, and "code mode" (one `exec` tool that runs JavaScript with the other tools inside it). So every run gets its own list (`model_catalog_json`): the saved entries with only the fields that say nothing about tools (`CATALOG_KEEP` in `codex.py`). With it the model is offered `request_user_input` alone, and a call to any other tool by name is refused as unsupported. `agents.enabled=false` turns sub-agents off a second time. If Codex has saved no list yet the run is refused, and Settings says to run `codex` once. Found on 2026-12-09: with the flags alone and a real entry, a sub-agent could be started without `--json` saying so, and `apply_patch` could not write but did read the file it was pointed at (its error told whether given lines were in it). No command ran, no file was written and nothing reached the network. |
| Tool guard | Any `--json` item other than `agent_message`, `reasoning` or `error` (such as `command_execution`, `file_change`, `mcp_tool_call`, `collab_tool_call` or `web_search`) kills the process group, and so does Codex's notice that code mode is in use. `--json` does not report every call (a refused `apply_patch`, a started sub-agent, a failed `exec`), so this is the second layer; the model list above is the first. |
| Env | `OPENAI_API_KEY`, `CODEX_API_KEY`, `OPENAI_BASE_URL` and other `CODEX_*` variables are dropped (`CODEX_HOME` is kept). |
| Sign-in check | `codex login status` (no model call) |
| Residual risk | One inert tool remains, `request_user_input` (it asks the user a question; nobody answers in `exec`). Your own global `~/.codex/AGENTS.md` is still added to the prompt; 0.167 has no switch for it. It can steer answers but can't add tools. |

### Antigravity CLI (Google)

Google's newer command-line agent, `agy`. It is a different program from the Gemini CLI below, with its own
flags, settings and sign-in. If you have `agy`, choose this one; the Gemini CLI entry stays for people who have
`gemini`.

| | |
| --- | --- |
| Verified against | Antigravity CLI `1.5.27`: on macOS with a signed-in account; on Linux and Windows with the real CLI and a mock API, no account (the `antigravity` job in `.github/workflows/tests.yml`) |
| Install / sign in | macOS and Linux: `curl -fsSL https://antigravity.google/cli/install.sh \| bash`. Windows (PowerShell): `irm https://antigravity.google/cli/install.ps1 \| iex`. Then run `agy` once and choose "Google OAuth". The program lands in `~/.local/bin` (Windows: `%LOCALAPPDATA%\agy\bin`); research_brain looks there as well as on the PATH, and `RB_ANTIGRAVITY_BIN` names another place. |
| Cost | Free with a personal Google account, within a weekly limit (per Google's plans page at the time of writing; limits change). `agy usage` shows what is left. |
| Invocation | `agy --agent rb --disable-slash-commands --output-format stream-json --settings <private settings.json> [--model MODEL]` (prompt on stdin; never `-p`, never `--dangerously-skip-permissions`) |
| How tools are removed | The private folder holds our own agent, `.agents/agents/rb.md`, with `tools: []` (an allowlist, so nothing is permitted), not usable as a subagent, command execution off. The text under its frontmatter is the system prompt, so ours replaces the coding-agent one. `--settings` applies to this run only and is never saved: `toolPermission: strict`, and `permissions.deny` for every kind of resource the CLI has (`read_file(*)`, `write_file(*)`, `read_url(*)`, `execute_url(*)`, `command(*)`, `mcp(*)`); deny beats ask and allow, and the run's lists replace your own. By default a headless session offers 15 tools that run without asking (`read_file`, `run_command`, `write_file`, `edit_file`, `search_web`, `invoke_subagent` and more). |
| Your Antigravity folder is not read (every system) | The CLI has no switch for "no MCP servers, no hooks, no plugins", and it keeps everything of yours under the home folder (`~/.gemini`). So its home folder for the run is a private, empty one inside the run's folder: `HOME`, on Windows also `USERPROFILE`, `APPDATA`, `LOCALAPPDATA`, `HOMEDRIVE` and `HOMEPATH`; the `XDG_*_HOME` variables are dropped. No MCP server starts, no hook or plugin runs, none of your rules, skills or agents reach the model, and the conversation the CLI keeps is deleted with the folder. The test runs the real CLI with a planted folder (MCP server, plugin, hooks, rules, a skill, an agent named like ours, allow-everything settings) twice: locked, where none of it is used, and unlocked, where the planted server starts, the hook runs and the model is offered the tools, so the first result is the lockdown's doing. |
| The sign-in | The one thing of yours the run can reach. macOS: the private home holds a link to `~/Library/Keychains`. Windows: Credential Manager belongs to the Windows account, not to a folder. Linux: the Secret Service (GNOME Keyring, KWallet) is reached over the session's D-Bus. Anywhere the CLI keeps the sign-in in a file instead (no keyring: no desktop session, WSL, SSH, a locked keychain), that one file, `~/.gemini/antigravity-cli/antigravity-oauth-token`, is linked into the private home (a hard link or a private copy where Windows refuses links). With an account this was checked on macOS only; if a sign-in were not found elsewhere the CLI would say "not signed in", and the lockdown does not depend on it. |
| Tool guard | The first event must report permission mode `strict` and our agent, otherwise the run is stopped before the model is asked. Any tool step kills the process group. |
| Normal mode | A web answer's agent file allows `search_web` and nothing else differs; every step is checked. See [Security mode](#security-mode-secure-and-normal). |
| Pictures | A picture you attach goes beside the text, never through a tool. Print mode takes text only, and the CLI's own way to see a picture there, its `read_file` tool, cannot be narrowed to one file (with `strict` every read is refused in a run nobody watches, whatever `permissions.allow` says; with any other value it opens any file on the computer without asking). So a run with pictures uses the CLI's Agent Client Protocol server instead: `agy acp --agent rb`, with the question and each picture as one prompt. The lockdown is the same: our agent with `tools: []`, the same environment and private home; that server has no `--settings` switch, so the same settings are written where it reads yours, which in the private home is our file. research_brain offers the server no file or terminal ability and answers no request it makes: a tool step, a request to approve one or a request to read a file kills the process group. Checked on `1.5.30` (2026-12-12, macOS) with the real CLI, the mock API and the planted folder: the picture arrives as inline data, the model is offered `manage_task` alone, and a mock "model" that calls `read_file`, `run_command`, `write_file`, `read_url` or `invoke_subagent` runs nothing; with the tool put in our agent's allowlist and the guard switched off, the settings alone still refuse it. The CLI keeps the picture in the private home (deleted with the run's folder) and first asks a small Google model for a conversation title with the same text and picture. Not checked with a Google account: that `agy acp` finds the sign-in as print mode does. A web answer (the globe) is a text-only run and takes no pictures. |
| Env | `AGY_*` (except `AGY_CA_CERT`), `ANTIGRAVITY_*`, `GEMINI_API_KEY`, `GOOGLE_API_KEY`, `GOOGLE_GEMINI_BASE_URL` and the Google Cloud project variables are dropped, so the run uses your Google sign-in and never a paid key or another gateway. `AGY_CLI_DISABLE_AUTO_UPDATE=true`. |
| Sign-in check | `agy models` (asks Google for your account's models; no model is called). It also fills the model list. |
| Long requests | The CLI keeps about 191,000 bytes of a request and drops the rest from the end without saying so. research_brain fits a longer request first (library passages out, the question and its brief kept) and the answer says what was left out. |
| Residual risk | One inert tool stays offered, `manage_task` (it lists or stops background tasks; nothing can start one). Telemetry follows your Google account's setting; there is no switch for one run. Sign-ins by API key or Google Cloud project (ADC) are not used: sign in with Google OAuth. |
| Windows and Linux | On by default, with the same command line, files and private home as on macOS. Finding the program: `RB_ANTIGRAVITY_BIN`, the PATH, `~/.local/bin`, and on Windows `%LOCALAPPDATA%\agy\bin\agy.exe` (the installer's folder; it is a real `.exe`, not a `.cmd` shim, so no argument passes through `cmd.exe`). The request is piped as UTF-8 whatever the code page. |

### Gemini CLI (Google)

| | |
| --- | --- |
| Verified against | Gemini CLI `0.68.0` |
| Install / sign in | `npm i -g @google/gemini-cli`, then run `gemini` once and choose "Sign in with Google" |
| Cost | Free with a personal Google account, within a daily request limit (about 1,000 a day per Google's Gemini CLI docs at the time of writing; limits change). |
| Invocation | `gemini --skip-trust --approval-mode default --extensions none --allowed-mcp-server-names __rb_no_mcp__ --output-format stream-json --admin-policy <private deny-all.toml> [-m MODEL] -p ""` (prompt on stdin) |
| How tools are removed | An admin-tier policy denies `toolName = "*"`, so the model sees no tools. By default a headless session offers `read_file`, `list_directory`, `grep_search`, `glob` and `google_web_search`, and runs them without asking. `<private>/.gemini/settings.json` holds workspace settings, which override your user settings; only this private folder is trusted, through `GEMINI_CLI_TRUST_WORKSPACE=true`. They set: a sentinel `tools.core` allowlist, `mcp.allowed` sentinel, `mcpServers` empty, admin MCP/extensions/skills off, `hooksConfig.enabled=false`, skills off, telemetry and usage statistics off, auto-update off, checkpointing off, sub-agents and auto-memory off, `model.maxSessionTurns=1`, `advanced.ignoreLocalEnv`. `GEMINI_SYSTEM_MD` holds our system prompt. |
| Tool guard | Any `tool_use` or `tool_result` event kills the process group. |
| Env | `GEMINI_CLI_SYSTEM_SETTINGS_PATH`, `GEMINI_CLI_SYSTEM_DEFAULTS_PATH`, `GEMINI_SYSTEM_MD`, `GEMINI_WRITE_SYSTEM_MD`, `GEMINI_SANDBOX`, `SEATBELT_PROFILE`, `GEMINI_CLI_TRUST*`, `GEMINI_CLI_IDE*` and `GEMINI_TELEMETRY_*` are dropped or replaced. |
| Sign-in check | `~/.gemini/oauth_creds.json` or a Gemini/Vertex key in the environment; otherwise "unknown" (the credentials may be in the keychain). |
| Residual risk | Gemini always loads `GEMINI.md` context files: your own `~/.gemini/GEMINI.md`, and any `GEMINI.md` in your home folders above the private folder. The CLI only ever *adds* context file names, so there's no way to switch this off. Chats may be kept in `~/.gemini/tmp`. Your `~/.env` and `~/.gemini/.env` are still read. None of this can add tools. |
| Why not system settings | Gemini accepts `GEMINI_CLI_SYSTEM_SETTINGS_PATH` only if the file and every folder above it are owned by root. For a normal user the file is skipped, and then your hooks run. Verified: with the flags alone, a planted user hook still ran. With the workspace settings it didn't. |

### GitHub Copilot CLI

| | |
| --- | --- |
| Verified against | GitHub Copilot CLI `1.0.109` |
| Install / sign in | `npm i -g @github/copilot` (or `brew install copilot-cli`), run `copilot`, then `/login` |
| Cost | Uses your GitHub Copilot plan (each request counts against its allowance); GitHub has a free Copilot plan with a small monthly allowance. |
| Invocation | `copilot --output-format json --stream on --available-tools __rb_no_tools__ --no-custom-instructions --disable-builtin-mcps --no-ask-user --disallow-temp-dir --disable-client-telemetry --no-auto-update --log-level none --trust-folder --deny-tool shell --deny-tool write --deny-tool read --deny-tool url --deny-tool memory [--disable-mcp-server NAME ...] [--model MODEL]`, with our instructions and then the prompt on stdin (piped stdin is a non-interactive prompt) |
| How tools are removed | `--available-tools` is the allowlist the model sees, set to a sentinel name. An *empty* value is ignored by 1.0.109 and leaves every tool on: bash, view, create, edit, grep, glob, task, sql, skill, ... Read-only shell commands run without asking even in prompt mode. `--deny-tool` rules beat every allow rule. There are no custom instructions, no built-in MCP servers, and every server in `~/.copilot/mcp-config.json` gets `--disable-mcp-server`. Personal hooks (`~/.copilot/hooks`, `settings.json`) can only be stopped by a trusted folder's `.github/copilot/settings.json` `{"disableAllHooks": true}`. So the adapter writes that file into the private folder and trusts that folder for this one run (`--trust-folder`). It refuses to run if the folder is inside a git repository, because trust would also load the repository root's config. |
| Tool guard | `assistant.tool_call_delta`, any `tool.*`, `subagent.*` or `hook.*` event, a message with `toolRequests`, or an MCP server reported in any state other than `disabled` kills the process group. |
| Env | Forced: `COPILOT_AUTO_UPDATE=false`, `COPILOT_PLUGIN_DIR_ONLY=true` (no plugin discovery), `COPILOT_TELEMETRY_DISABLED=true`, `COPILOT_DISABLE_LOGIN_SHELL_ENV=1` (no `bash -l` to read your profile). Dropped: `COPILOT_ALLOW_ALL`, `COPILOT_ASSISTED_APPROVAL`, `COPILOT_SKILLS_DIRS`, `COPILOT_CUSTOM_INSTRUCTIONS_DIRS`, `GITHUB_COPILOT_PROMPT_MODE_REPO_HOOKS`/`_WORKSPACE_MCP`, hook/web-fetch localhost switches, OTel exporters. `GH_TOKEN`/`GITHUB_TOKEN` are kept because they are Copilot's own sign-in. |
| Sign-in check | A token in the environment, or a signed-in user in `~/.copilot/config.json`; otherwise "unknown" (keychain). |
| Residual risk | Copilot keeps a session record under `~/.copilot/session-state`, and there's no switch to turn it off. An MCP server defined outside `mcp-config.json` (for example by an installed plugin) would be started before the guard sees it in the startup event and stops the run. There's no system-prompt flag, so our instructions are put in front of the prompt. |

### OpenCode

| | |
| --- | --- |
| Verified against | opencode `1.19.5` |
| Install / sign in | `npm i -g opencode-ai` (or `brew install sst/tap/opencode`); `opencode auth login` for providers you pay for |
| Cost | Free models are offered through OpenCode (which ones changes), or it uses a provider you sign in to with `opencode auth login`. |
| Invocation | `opencode run --pure --agent rb --format json --title research_brain [-m provider/model]` (prompt on stdin) |
| How tools are removed | `XDG_CONFIG_HOME` points at the private folder, so your `~/.config/opencode` (MCP servers, plugins, agents, commands, `AGENTS.md`) is not read; sign-ins in the data folder still are. Our `OPENCODE_CONFIG` sets `permission: {"*": "deny"}`, `tools: {"*": false}`, `mcp: {}`, `instructions: []`, `plugin: []`, `share: "disabled"`, autoupdate/LSP/formatter/snapshot off, and a primary agent `rb` whose prompt is ours and whose permissions deny everything. Also set: `OPENCODE_PERMISSION={"*":"deny"}`, `OPENCODE_DISABLE_PROJECT_CONFIG`, `OPENCODE_DISABLE_CLAUDE_CODE` (no `~/.claude/CLAUDE.md` or skills), `OPENCODE_DISABLE_DEFAULT_PLUGINS`, `OPENCODE_PURE`/`--pure`, `OPENCODE_DISABLE_AUTOUPDATE`, `OPENCODE_DISABLE_LSP_DOWNLOAD`, `OPENCODE_DISABLE_EXTERNAL_SKILLS`. When the model tries a tool anyway, OpenCode answers "Available tools: ." `opencode run` opens no listening port (checked). |
| Tool guard | Any `tool_use` event kills the process group. |
| Env | Every other `OPENCODE_*` variable (`OPENCODE_AUTO_SHARE`, `OPENCODE_CONFIG_CONTENT`, `OPENCODE_SERVER_PASSWORD`, ...) is dropped. |
| Sign-in check | `auth.json` in OpenCode's data folder has entries; otherwise "unknown" (free models need no sign-in). |
| Residual risk | Sessions are stored in OpenCode's local database (no switch). Custom providers defined only in your `opencode.json` aren't available, because that file isn't read. |

### Qwen Code

| | |
| --- | --- |
| Verified against | Qwen Code `0.27.2` |
| Install / sign in | `npm i -g @qwen-code/qwen-code`, run `qwen` and set up authentication |
| Cost | Its free Qwen OAuth tier ended in April 2026; needs a Qwen/Alibaba Cloud plan or an API key set up in Qwen Code. |
| Invocation | `qwen --output-format stream-json --include-partial-messages --safe-mode --chat-recording false --exclude-tools <all ~70 built-in tool names> --max-tool-calls 0 --max-session-turns 1 --approval-mode default --allowed-mcp-server-names __rb_no_mcp__ --extensions none --system-prompt <ours> [-m MODEL]` (prompt on stdin) |
| How tools are removed | `--safe-mode` turns off hooks, extensions, skills, MCP servers and `QWEN.md`, and keeps your settings so your sign-in still works (`--bare` would drop the sign-in too). Safe mode ignores `--core-tools`, so every built-in tool is excluded by name. `--max-tool-calls 0` makes the CLI abort at the first tool call. |
| Tool guard | The `init` event lists the session's tools and MCP servers, and both must be empty. Any `tool_use` block or tool result kills the process group. A tool added in a later release and missing from the exclusion list is caught by the `init` check (fail closed) until the list is updated. |
| Env | Forced: `QWEN_TELEMETRY_ENABLED=false`, `QWEN_USAGE_STATISTICS_ENABLED=false` (otherwise it contacts a RUM endpoint), `QWEN_CODE_DISABLE_CRON`/`_LSP`/`_WORKFLOWS`/`_ARTIFACT`, `QWEN_DISABLE_AUTO_TITLE`. Other `QWEN_*` variables are dropped, except `QWEN_HOME`, `QWEN_API_KEY`, `QWEN_MODEL`, `QWEN_BASE_URL` and `QWEN_DEFAULT_AUTH_TYPE`. |
| Sign-in check | `~/.qwen/oauth_creds.json` or an auth type in `~/.qwen/settings.json`. |
| Residual risk | `~/.qwen/.env` is still read. You need a paid plan or a key. |

## Experimental (off by default)

### Cursor CLI (`cursor-agent`)

Turn it on with `RB_EXPERIMENTAL_AGENTS=cursor`. Until then it shows as not available and refuses to run.

| | |
| --- | --- |
| Verified against | Documentation only (cursor.com/docs/cli, 2026-11-10). The installer is not on npm and couldn't be fetched in the build environment, so the adapter has not been run against a real binary. |
| Cost | Uses your Cursor plan. |
| Invocation | `cursor-agent --print --output-format stream-json --stream-partial-output --mode ask --sandbox enabled --trust --workspace <private> [--model MODEL] "<instructions + prompt>"` |
| Lockdown | `<private>/.cursor/cli.json` denies `Shell(*)`, `Read(**)`, `Write(**)`, `WebFetch(*)` and `Mcp(*:*)`; ask mode (read-only); never `--force`/`--yolo`/`--approve-mcps`. Any `tool_call` event kills the process group. |
| Why experimental | Cursor's print mode "has access to all tools, including write and shell". There's no switch that removes tools from the model, only permission rules and modes. Its `init` event doesn't list tools. A read-only tool call that Cursor runs without asking could finish before it is reported. How it handles your rules, `AGENTS.md` and `~/.cursor/mcp.json` couldn't be verified. The prompt goes in argv, so requests over about 100 kB are refused. |

## Not supported

| Agent | Why |
| --- | --- |
| **Amp** (`amp -x`, Sourcegraph) | Threads are stored on and synced to ampcode.com, and the account can inject workspace plugins, skills, remote MCP servers and secrets from the server side. Tool selection is tied to server-defined modes. A local lockdown couldn't be verified or kept stable. |
| **Aider** | Needs a model API key (or a local server, which research_brain already supports directly through Ollama / OpenAI-compatible). Its workflow edits and commits files and offers to run commands and scrape URLs found in the prompt. A "no-edit" mode still isn't a tool-free model call. |
| **Goose** (Block), **Crush** (Charm), **Cline CLI** | Bring-your-own API key, and their built-in extensions or tools (shell, editor) can't be removed and verified as reliably as the agents above. For a local model, use the Ollama / OpenAI-compatible backends instead. |
| **Kiro CLI**, **Kimi CLI** and others | Not evaluated in this release (not installable in the build environment). Each would need the same mock-server verification before being added. |

## Adding or updating an agent

1. Install the new version and read `--help`.
2. Run its tests: `python3 -m pytest -q tests/test_agent_cli_adapters.py`. The `test_real_*` tests run the
   installed CLI against the mock model server with a planted config. If a flag disappeared, the `--help`
   test names it.
3. Update `verified_version` in the adapter and the table above.
