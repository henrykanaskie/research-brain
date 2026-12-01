"""What the AI can make besides text: the block formats the app turns into things (static/blocks.js).

One registry, used for every AI agent: each format's short instruction goes into the chat's instructions
(app/server.py CHAT_EXTRAS), so every backend learns the same formats the same way, and the app (not the model)
draws, checks, saves and exports what it writes. Kept short on purpose: these lines go out with chat requests.

Each feature adds its entry in its own section below (one dict: lang, when, how). `repair_instruction(lang)` is
what POST /api/blocks/repair sends with a block that didn't draw, so the agent can fix its own mistake.
"""
from __future__ import annotations

FORMATS: list[dict] = []


def register(lang: str, when: str, how: str, example: str = "") -> None:
    """lang: the fence name (```lang); when: when to use it; how: the rules that make it draw; example: tiny."""
    lang = lang.strip().lower()
    for i, f in enumerate(FORMATS):
        if f["lang"] == lang:
            FORMATS[i] = {"lang": lang, "when": when, "how": how, "example": example}
            return
    FORMATS.append({"lang": lang, "when": when, "how": how, "example": example})


def get(lang: str) -> dict | None:
    lang = (lang or "").strip().lower()
    return next((f for f in FORMATS if f["lang"] == lang), None)


def prompt() -> str:
    """The formats, as instructions for the chat ('' when none are registered)."""
    if not FORMATS:
        return ""
    rows = []
    for f in FORMATS:
        row = f"- ```{f['lang']}: {f['when']} {f['how']}"
        if f.get("example"):
            row += f"\n```{f['lang']}\n{f['example'].strip()}\n```"
        rows.append(row)
    return ("\n\nMORE THINGS THE APP CAN MAKE FROM A BLOCK YOU WRITE (it draws and checks them; use one only when it "
            "clearly helps or the user asks):\n" + "\n".join(rows))


def repair_instruction(lang: str) -> str:
    f = get(lang)
    rules = f"{f['when']} {f['how']}" if f else ""
    if lang == "mermaid":
        rules = ("A Mermaid diagram (flowchart, sequenceDiagram, timeline, mindmap, pie, xychart-beta). Every label "
                 "in double quotes, short and plain.")
    return ("A ```" + lang + " block you wrote couldn't be drawn by the app. BLOCK and ERROR are below. Reply with "
            "ONLY the corrected block, as one fenced ```" + lang + " block, nothing before or after it. Keep its "
            "meaning and content; fix only what makes it fail." + (f"\nWhat this block is: {rules}" if rules else ""))


# ---------------------------------------------------------------- formats (each feature's own section)
# --- figures (static/figures.js) ---

# --- interactive pages (static/pages.js) ---

# --- slides (app/slides.py, static/slides.js) ---

# --- runnable code (static/runcode.js) ---
