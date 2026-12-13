"""What the AI may do: the app's one mode, "secure" or "normal", and the one answer to "which web tools of its
own may this backend use now".

SECURE (the default, for a new install and after an update alike) is the lockdown of every adapter in this
folder as it has always been: the model only writes text. Its own web search exists only where the app can
read the run's tool list before the model is asked (Claude Code: WebSearch and WebFetch, checked on every
run); for every other AI the app itself searches published papers (app/litsearch.py) and the model keeps no
tool at all.

NORMAL is secure, plus an AI's OWN web search where a check with the real CLI showed that the search tool
comes alone and that every tool step is reported while it runs. Today that is one row: Antigravity's
search_web (app/agents/antigravity.py, "Web search"). Nothing else changes in normal mode: files, commands,
fetching an address, the user's MCP servers, plugins, hooks and sub-agents stay locked in both modes, and no
setting unlocks them in any chat, critique, summary or Research run.

One feature outside this table does give an agent files and commands: Agent Video Studio (app/agent_video.py),
its own opt-in switch, off by default. It never goes through these adapters: the agent runs in a scratch folder
inside an OS sandbox (Claude Code on Windows has none, and the page says so). See SECURITY.md, "Videos".

The mode is one value for the whole app, "ai_mode" in the app's own settings.json (app/paths.py), never in a
library: a library can be imported, restored from a backup or synced from another computer, so no file in
it may say what the AI is allowed to do. It is changed in one place, PUT /api/agents/mode (Settings, AI
agent), behind the same security middleware as every route. No environment variable, command-line switch,
chat directive, agent tool, palette command or model output reads or writes it.

mode() answers "normal" only when the saved value is exactly that string. A missing file, a file that is not
JSON, another type, another spelling, an unreadable file or any error at all answers "secure".
"""
from __future__ import annotations

SECURE = "secure"
NORMAL = "normal"
MODES = (SECURE, NORMAL)
KEY = "ai_mode"

# The one table. A backend that is not in a row has no web tool of its own in that mode. The names are the
# CLI's own tool names; an adapter keeps only the names it knows (its own constant) and ignores the rest.
#   claude       the run's tool list is read from its first event and anything extra stops it (app/claude_cli.py)
#   antigravity  the CLI cannot list a run's tools, so the check is each step as it happens: normal mode only
_WEB_TOOLS = {
    SECURE: {"claude": ("WebSearch", "WebFetch")},
    NORMAL: {"claude": ("WebSearch", "WebFetch"), "antigravity": ("search_web",)},
}


def mode() -> str:
    """"normal" only for exactly that saved string, "secure" for everything else and on any error."""
    try:
        from .. import paths
        value = paths.load_settings().get(KEY)
        return NORMAL if type(value) is str and value == NORMAL else SECURE
    except Exception:  # noqa: BLE001  (whatever went wrong, the answer is the locked mode)
        return SECURE


def set_mode(value: str) -> str:
    """Save the mode (PUT /api/agents/mode is the only caller). Secure is stored as no value at all, so a
    settings file that never heard of the mode and one set back to secure are the same."""
    if type(value) is not str or value not in MODES:
        raise ValueError('The mode is "secure" or "normal".')
    from .. import paths
    paths.save_settings({KEY: NORMAL if value == NORMAL else None})
    return mode()


def web_tools(backend_id: str) -> tuple[str, ...]:
    """The web tools of its own this backend may use now: () for none (the app's paper search serves it)."""
    try:
        row = _WEB_TOOLS[NORMAL if mode() == NORMAL else SECURE]
        tools = row.get(backend_id) if type(backend_id) is str else None
        return tuple(tools) if tools else ()
    except Exception:  # noqa: BLE001
        return ()


def describe() -> dict:
    """For Settings and the chat box: the mode, and which backends' own web search normal mode adds."""
    return {"mode": mode(), "modes": list(MODES),
            "normal_adds": sorted(set(_WEB_TOOLS[NORMAL]) - set(_WEB_TOOLS[SECURE]))}
