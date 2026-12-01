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
register(
    "chart",
    "For a chart of numbers (bar, line, scatter, error bars, histogram, box plot).",
    "Write a Vega-Lite JSON spec with the data inline in \"data\": {\"values\": [...]} (never a URL); give axes "
    "titles with units. Use this instead of a mermaid xychart.",
    '{"title": "Thrust vs power", "data": {"values": [{"P": 1, "T": 52}, {"P": 2, "T": 98}]},\n'
    ' "mark": {"type": "line", "point": true},\n'
    ' "encoding": {"x": {"field": "P", "type": "quantitative", "title": "Power (kW)"},\n'
    '              "y": {"field": "T", "type": "quantitative", "title": "Thrust (mN)"}}}')
register(
    "diagram",
    "For a flowchart, pipeline or block diagram that needs a clean layout (steps, decisions, groups).",
    "Write JSON: \"nodes\" [{\"id\", \"label\", optional \"shape\": box|round|diamond|circle|data|note, "
    "optional \"group\"}], \"edges\" [{\"from\", \"to\", optional \"label\", optional \"style\": \"dashed\"}], "
    "optional \"groups\" [{\"id\", \"label\"}], optional \"direction\": down|right. The app lays it out.",
    '{"direction": "right", "nodes": [{"id": "d", "label": "Raw data", "shape": "data"},\n'
    ' {"id": "f", "label": "Fit model"}, {"id": "ok", "label": "Good fit?", "shape": "diamond"}],\n'
    ' "edges": [{"from": "d", "to": "f"}, {"from": "f", "to": "ok"}, {"from": "ok", "to": "f", "label": "no"}]}')

# --- interactive pages (static/pages.js) ---
register("page",
         "For an interactive explainer, simulation, calculator or small tool the user can click or adjust.",
         "Write one complete HTML document with inline <style> and <script>. It runs offline in a sealed frame: "
         "no external files, links or network requests. CSS variables --rb-bg, --rb-fg and --rb-accent match the app. "
         "No LaTeX inside it (it isn't typeset there): write T<sub>e</sub>, x<sup>2</sup>, Greek letters as characters.",
         '<!doctype html><html><body><button id="b">Count: 0</button>'
         "<script>let n=0;b.onclick=()=>b.textContent='Count: '+(++n)</script></body></html>")

# --- slides (app/slides.py, static/slides.js) ---
register(
    "slides",
    "When the user asks for slides, a talk or a presentation.",
    'JSON: {"title": "...", "slides": [{"layout": "title|section|bullets|two-column|figure|quote|closing", '
    '"title": "...", "bullets": ["short point"], "notes": "what to say", "cite": "[[note-id]] p. 3"}]}. '
    'two-column uses "left" and "right" lists; figure uses "figure": 1 for the first ```chart, ```diagram or '
    '```mermaid block earlier in your answer, and "caption"; quote uses "quote" and "by". 3 to 5 bullets of '
    'under 12 words each. The app fills in the user\'s own PowerPoint template.',
    '{"title": "Breathing mode", "slides": [{"layout": "title", "title": "Breathing mode", "subtitle": "Group '
    'meeting"}, {"layout": "bullets", "title": "Key result", "bullets": ["Oscillates at 10 to 30 kHz"], '
    '"notes": "Start with the spectrum.", "cite": "[[note-id]] p. 3"}]}',
)

# --- runnable code (static/runcode.js) ---
register("python", "Python code: the user can press Run on it in the app.",
         "It runs in the browser (Pyodide, Python 3.14) with numpy, pandas, scipy and matplotlib; plt.show() or an "
         "open figure is displayed, a pandas table on the last line is shown as a table, print() output shows. No "
         "network, files or other packages; keep it self-contained and quick (under a minute).")
