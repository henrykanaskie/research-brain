"""What the AI can make besides text: the block formats the app turns into things (static/blocks.js).

One registry, used for every AI agent: each format's short instruction goes into the chat's instructions
(app/server.py CHAT_EXTRAS), so every backend learns the same formats the same way, and the app (not the model)
draws, checks, saves and exports what it writes. Kept short on purpose: these lines go out with chat requests.

Each feature adds its entry in its own section below (one dict: lang, when, how). `repair_instruction(lang)` is
what POST /api/blocks/repair sends with a block that didn't draw, so the agent can fix its own mistake.
"""
from __future__ import annotations

import re

FORMATS: list[dict] = []


TIERS = ("rich", "lite")  # rich: capable hosted models get a full brief; lite: small local models get the short version


def register(lang: str, when: str, how: str, example: str = "", tiers: dict | None = None) -> None:
    """lang: the fence name (```lang); when: when to use it; how: the rules that make it draw; example: tiny.
    tiers: optional {"rich": {"how", "example"}, "lite": {...}} replacing how/example for that tier (app/server.py
    _extras picks the tier from the AI agent: small local models get "lite")."""
    lang = lang.strip().lower()
    entry = {"lang": lang, "when": when, "how": how, "example": example, "tiers": tiers or {}}
    for i, f in enumerate(FORMATS):
        if f["lang"] == lang:
            FORMATS[i] = entry
            return
    FORMATS.append(entry)


def tier_for(agent) -> str:
    """Which guidance an AI agent gets: "lite" for models running on this computer (small, short context), "rich"
    for the rest. Unknown: rich."""
    try:
        return "lite" if getattr(agent, "kind", "") == "local-server" else "rich"
    except Exception:
        return "rich"


def get(lang: str) -> dict | None:
    lang = (lang or "").strip().lower()
    return next((f for f in FORMATS if f["lang"] == lang), None)


def prompt(tier: str = "rich") -> str:
    """The formats, as instructions for the chat ('' when none are registered), in the guidance for `tier`."""
    if not FORMATS:
        return ""
    rows = []
    for f in FORMATS:
        t = (f.get("tiers") or {}).get(tier) or {}
        how, example = t.get("how", f["how"]), t.get("example", f["example"])
        row = f"- ```{f['lang']}: {f['when']} {how}"
        if example:
            row += f"\n```{f['lang']}\n{example.strip()}\n```"
        rows.append(row)
    return ("\n\nMORE THINGS THE APP CAN MAKE FROM A BLOCK YOU WRITE (it draws and checks them; use one only when it "
            "clearly helps or the user asks):\n" + "\n".join(rows) + STYLE_RULE + _look_line())


def _look_line() -> str:
    """The user's style for creations (app/looks.py), so pages, slides and colours the AI picks fit it."""
    try:
        from . import looks
        return looks.prompt()
    except Exception:  # a style line is never worth a failed answer
        return ""


# The user styles figures in the app's figure editor; the style lives in the block itself. A follow-up that
# rewrites the figure must carry it over, or the user's journal size, fonts and colours are silently lost.
STYLE_RULE = ("\nWhen you rewrite a figure from earlier in the chat, copy its \"rbStyle\" object (or a mermaid "
              "block's last line starting \"%% rbStyle\", or an SVG's rbStyle comment) unchanged into the new block, "
              "unless the user asks to change that style. Never write an rbStyle of your own: the user's Look sets "
              "the colours, fonts, sizes and lines of every figure.")


# An "rbStyle" that only names a look, in a block the AI wrote: what an AI invents when told the user's style
# ("rbStyle": {"look": "presentation"}). It pinned that figure to one look, so the user's choice of look never showed
# on it (Paper, Minimal and Expressive all drew it the same). Taken out; a style with the user's own edits in it
# (sizes, fonts, colours, words) is kept. The cost: a figure whose look the user picked under it, then rewritten by
# the AI, follows the default look again (Style under it puts it back).
_LOOKS = r'"look"\s*:\s*"(?:presentation|paper|minimal|expressive)"'
_LOOK_ONLY = (re.compile(r',\s*"rbStyle"\s*:\s*\{\s*' + _LOOKS + r'\s*\}'),
              re.compile(r'"rbStyle"\s*:\s*\{\s*' + _LOOKS + r'\s*\}\s*,?'))
_LOOK_ONLY_MM = re.compile(r'\n?^[ \t]*%%[ \t]*rbStyle[ \t]+\{\s*' + _LOOKS + r'\s*\}[ \t]*$', re.M)
_LOOK_ONLY_SVG = re.compile(r'\s*<!--\s*rbStyle\s+\{\s*' + _LOOKS + r'\s*\}\s*-->')


def drop_invented_styles(text: str) -> str:
    """The answer with look-only rbStyle entries taken out of its figure blocks (_LOOK_ONLY above)."""
    if not text or "rbStyle" not in text:
        return text

    def fix(m):
        lang, body = (m.group(1) or "").lower(), m.group(2)
        if "rbStyle" not in body:
            return m.group(0)
        if lang in ("chart", "diagram"):
            nb = _LOOK_ONLY[1].sub("", _LOOK_ONLY[0].sub("", body))
        elif lang == "mermaid":
            nb = _LOOK_ONLY_MM.sub("", body)
        elif lang == "svg":
            nb = _LOOK_ONLY_SVG.sub("", body)
        else:
            return m.group(0)
        return m.group(0).replace(body, nb, 1) if nb != body else m.group(0)
    return _FENCE.sub(fix, text)


# (?<!`): a fence starts at the beginning of a run of backticks only. Without it a long run (a pasted or garbled
# answer) was retried from every backtick, quadratic; the matches are the same.
_FENCE = re.compile(r"(?<!`)```[ \t]*([\w.+-]*)[^\n]*\n(.*?)\n```", re.S)
VEGA = {"vega-lite", "vegalite", "vega", "vl", "vega_lite"}


def _kind_of_json(body: str) -> str | None:
    """Which block a JSON object is, by its shape: a chart spec, a diagram, slides or a page spec."""
    head = body.lstrip()
    if not head.startswith("{"):
        return None
    if re.search(r'"\$schema"\s*:\s*"[^"]*vega', body) or (re.search(r'"mark"\s*:', body) and '"encoding"' in body):
        return "chart"
    if '"nodes"' in body and '"edges"' in body:
        return "diagram"
    if re.search(r'"slides"\s*:\s*\[', body):
        return "slides"
    if re.search(r'"kind"\s*:', body) and re.search(r'"(data|events)"\s*:', body):
        return "chart"
    if '"title"' in body and re.search(r'"(params|outputs|results|charts|simulate)"\s*:', body):
        return "page"
    return None


def promote_blocks(text: str, intent: str | None = None) -> str:
    """Blocks a model labelled with the wrong fence name, relabelled so the app draws them. Small models write a
    chart spec, a diagram or a page spec as ```json, a Vega-Lite spec as ```vega-lite, a JSON diagram as ```mermaid,
    or (asked for an interactive page) a whole HTML document as ```html. Only blocks whose content has the right
    shape are relabelled; anything else stays as it was (code the user may want as code). `intent` is what the
    question asked for (app/intent.py), which decides the one ambiguous case: a complete HTML document."""
    def fix(m):
        lang, body = (m.group(1) or "").lower(), m.group(2)
        to = None
        if lang in ("json", "javascript", "js", "json5", ""):
            to = _kind_of_json(body)
            if lang == "" and to is None:
                return m.group(0)
        elif lang in VEGA:
            to = "chart"
        elif lang == "mermaid" and body.lstrip().startswith("{"):
            to = _kind_of_json(body)
        elif lang in ("html", "htm") and intent == "page" and re.search(r"<(html|body)\b", body, re.I) \
                and re.search(r"<script\b", body, re.I):
            to = "page"
        if not to or to == lang:
            return m.group(0)
        return "```" + to + "\n" + body + "\n```"
    # a fence glued to Markdown markers ("**```chart", "```**") isn't a fence: small models write it, and everything
    # after it in the answer is then mis-paired
    # ([*_]+, not (?:\*\*|__|\*|_)+: the same strings, but those overlapping choices made a long run of * or _
    # exponential to reject)
    text = re.sub(r"^([ \t]*)[*_]+[ \t]*(```)", r"\1\2", text or "", flags=re.M)
    text = re.sub(r"^([ \t]*```)[ \t]*[*_]+[ \t]*$", r"\1", text, flags=re.M)
    return drop_invented_styles(fence_bare_json(_FENCE.sub(fix, text)))


_BARE = re.compile(r"^[ \t]*\{", re.M)


def fence_bare_json(text: str) -> str:
    """A chart spec, diagram, deck or page spec written with no fence at all (small models answer with the JSON
    alone, or after a line of prose) gets the fence the app draws. Only a complete JSON object that starts a line
    outside every fence and has one of those shapes; anything else is left as it was."""
    if "{" not in text:
        return text
    import json
    fenced = [(m.start(), m.end()) for m in _FENCE.finditer(text)]
    if text.count("```") % 2 and fenced:  # an unclosed fence after the last pair: leave what follows alone
        fenced.append((text.rfind("```"), len(text)))
    elif text.count("```") % 2:
        return text
    out, pos, tries = [], 0, 0
    for m in _BARE.finditer(text):
        at = m.end() - 1
        if at < pos or any(a <= at < b for a, b in fenced):
            continue
        tries += 1
        if tries > 6:
            break
        try:
            obj, end = json.JSONDecoder().raw_decode(text, at)
        except ValueError:
            continue
        body = text[at:end]
        kind = _kind_of_json(body) if isinstance(obj, dict) else None
        if not kind or text[end:].split("\n", 1)[0].strip(" \t,;."):
            continue
        out.append(text[pos:m.start()].rstrip(" \t") + ("" if not text[pos:m.start()].strip() or text[pos:m.start()].endswith("\n\n") else "\n")
                   + "```" + kind + "\n" + body + "\n```")
        pos = end
    return "".join(out) + text[pos:] if out else text


# Mermaid blocks that are charts, not diagrams (the app draws an xychart or a timeline as a chart)
_MERMAID_CHARTS = re.compile(r"^\s*(pie|xychart(?:-beta)?|timeline|gantt|quadrantChart|sankey(?:-beta)?)\b")


def _is_diagram(lang: str, body: str) -> bool:
    lang = (lang or "").lower()
    return lang == "diagram" or (lang == "mermaid" and not _MERMAID_CHARTS.match(body or ""))


def limit_diagrams(text: str, keep: int | None, need: str | None = None) -> tuple[str, int]:
    """The answer with no more than `keep` diagram blocks (```diagram, and ```mermaid ones that aren't charts): the
    first ones stay, the rest are dropped with the blank lines around them. Returns (text, how many were dropped).

    keep None: no limit (the user asked for several). keep 0 applies only when the answer has the block the user
    picked (`need`, e.g. "chart"): a model that drew a diagram instead of that keeps its one figure (then 1).
    An answer with a ```slides block is left alone: its figure slides refer to the figures above it by number."""
    if keep is None or not text or "```" not in text or re.search(r"(?m)^[ \t]*```[ \t]*slides\b", text):
        return text, 0
    if keep == 0 and not (need and re.search(r"(?m)^[ \t]*```[ \t]*" + re.escape(need) + r"\b", text)):
        keep = 1
    seen, dropped = 0, 0

    def fix(m):
        nonlocal seen, dropped
        if not _is_diagram(m.group(1), m.group(2)):
            return m.group(0)
        seen += 1
        if seen <= keep:
            return m.group(0)
        dropped += 1
        return "\x00"
    out = _FENCE.sub(fix, text)
    if not dropped:
        return text, 0
    out = re.sub(r"\n*[ \t]*\x00[ \t]*\n*", "\n\n", out).strip("\n")
    return out, dropped


def repair_instruction(lang: str, tier: str = "rich") -> str:
    f = get(lang)
    t = ((f or {}).get("tiers") or {}).get(tier) or {}
    rules = f"{f['when']} {t.get('how', f['how'])}" if f else ""
    if lang == "mermaid":
        rules = ("A Mermaid diagram (flowchart, sequenceDiagram, timeline, mindmap, pie, xychart-beta). Every label "
                 "in double quotes, short and plain.")
    return ("A ```" + lang + " block you wrote couldn't be drawn by the app. BLOCK and ERROR are below. Reply with "
            "ONLY the corrected block, as one fenced ```" + lang + " block, nothing before or after it. Keep its "
            "meaning and content; fix only what makes it fail." + (f"\nWhat this block is: {rules}" if rules else ""))


# Polish is an editor's pass, not a decorator's: the first version (round 2) asked for annotations, emphasis and
# icons and the figures came back busier (mean 7.17 -> 7.42). A good edit usually removes things; this asks for that.
POLISH_CHECK = {
    "chart": "Check, in this order: (1) one message: does the title state the finding in a few words, the subtitle the "
             "conditions? (2) is it the simplest chart kind that shows it? (3) direct labels instead of a legend where "
             "there are few series; axis titles with units; years without commas; sensible precision. (4) what can go: "
             "redundant annotations, mean or reference lines nobody needs, notes that repeat the title, a legend for one "
             "series, gridlines on bars. At most ONE annotation, on the point the title is about. (5) readable when the "
             "figure is one journal column wide (about 9 cm): nothing crowded, clipped or overlapping.",
    "diagram": "Check, in this order: (1) does it show the real structure (branches, loops, what flows on each edge), "
               "or a list in boxes? (2) are labels short (two to four words), with any detail in a node's \"sub\" "
               "line? (3) what can go: decorative icons that say nothing, edge labels that repeat the node names, "
               "groups of one node, emphasis on more than one thing. (4) is the reading order obvious and the shape "
               "compact (not one long column of many steps, not far wider than tall)?",
    "mermaid": "Is this the clearest diagram for it, with short quoted labels and nothing overlapping? A flowchart or "
               "pipeline is usually clearer as a ```diagram block (then reply with that); otherwise simplify it.",
}


def polish_instruction(lang: str, tier: str = "rich") -> str:
    """For POST /api/blocks/polish: the model sees a picture of how its block was drawn and edits it for clarity."""
    f = get(lang)
    t = ((f or {}).get("tiers") or {}).get(tier) or {}
    rules = f"{f['when']} {t.get('how', f['how'])}" if f else ""
    check = POLISH_CHECK.get(lang, "Is it clear, correct and readable, with nothing clipped, crowded or overlapping?")
    return ("The picture shows how the app drew a ```" + lang + " block you wrote (BLOCK, below). Edit it the way a "
            "journal's figure editor would: clarity first, and an improved figure usually has FEWER elements, not more. "
            + check + " Keep every number, name and fact in the block (never invent or drop data). If it is already "
            "clear, return it unchanged. Reply with ONLY the block, one fenced ```" + lang + " block, nothing before "
            "or after it." + (f"\nWhat this block is: {rules}" if rules else ""))


# ---------------------------------------------------------------- formats (each feature's own section)
# --- figures (static/figures.js) ---
# The app designs the figure (theme, palette, labels, annotations, layout), so the model only says what to show:
# a simple chart spec any model can write, full Vega-Lite for capable models when the simple kinds don't fit.
CHART_LITE = (
    'Asked for a figure or plot, ALWAYS write a ```chart block (not just a table). JSON: {"kind": '
    '"bar|line|scatter|heatmap|histogram|box|timeline", "title", "data": [{"gas": "Xe", "j": 4.1, "err": 0.3}], '
    '"x": "gas", "y": {"field": "j", "unit": "mA/cm^2"}}. Optional "error", "series", "fit": "linear", '
    '"annotations": [{"x": 5, "label": "..."}]. Numbers inline, never a URL. Axis titles with units; real numbers only; no '
    'pie or 3D; never set colours, fonts or sizes.')
CHART_RICH = (
    "Prefer the SIMPLE SPEC: the app designs a publication-quality figure from it (palette, typography, value labels, "
    "direct labels on lines, error bars, hover values, zoom). Keys: \"kind\" bar | hbar | grouped | stacked | line | "
    "area | scatter | heatmap | histogram | box | dot | timeline; \"title\", \"subtitle\"; \"data\": list of rows "
    "(numbers as numbers, dates as \"2023-03\" or years as numbers, an uncertainty as its own field or \"4.1 ± 0.3\"); "
    "\"x\", \"y\": a field name or {\"field\", \"title\", \"unit\", \"log\": true}; \"series\" (a field: grouped bars "
    "or one line per series); \"error\" (± field) or \"lo\"/\"hi\" fields; \"fit\": \"linear\"|\"quadratic\"|\"exp\" "
    "for a scatter; \"value\" for a heatmap's cell number (with numeric \"x\" and \"y\" on a grid the heatmap is "
    "a continuous field with a colour bar: \"contours\": true adds contour lines, \"scale\": \"log\" a log colour "
    "scale, \"diverging\": true a two-sided ramp, automatic when values cross zero, and \"continuous\": false keeps "
    "a table of cells); \"annotations\": [{\"x\": v, \"label\"}, {\"y\": v, "
    "\"label\"}, {\"x\": [a, b], \"label\"} for a shaded span, {\"x\", \"y\", \"label\"} to circle a point]; "
    "\"size\": \"single\"|\"double\" (paper column width when saved). A timeline is {\"kind\": \"timeline\", "
    "\"events\": [{\"date\": \"1971\", \"label\", \"detail\", \"highlight\": true}]}. SEVERAL PANELS in one "
    "figure: {\"title\", \"panels\": [{a simple chart with its own \"title\" and \"data\"}, ...], \"columns\": 2, "
    "\"share\": \"x\"|\"y\"|\"both\"}; keys set beside \"panels\" (\"kind\", \"x\", \"y\", \"series\") are every "
    "panel's default; the app letters the panels a, b, c, lines up the plots, draws a shared axis once and one legend. "
    "\"caption\": one or two sentences under the figure saying what it shows (the app numbers figures; never write "
    "\"Figure 1\" yourself). For a chart the kinds can't "
    "express (a dual encoding), write a full Vega-Lite spec instead (data inline). " + "CHECKLIST, "
    "like a journal's figure editor: (1) every axis has a title with its unit (\"Electron density\", unit \"m^-3\"); "
    "(2) the right kind: lines for a trend over a continuous x, bars or dots to compare categories, scatter (with "
    "\"fit\") for a relation; never pie or 3D to compare; \"log\": true when values span decades; (3) no title that "
    "repeats your caption or the text: the title states the finding in a few words, conditions go in the subtitle; "
    "(4) 2 to 4 series: name them with \"series\" (the app labels the lines directly, no legend needed); more than 6: "
    "split or pick the important ones; (5) uncertainty when the data has it (\"error\" or \"lo\"/\"hi\"); (6) at "
    "most two annotations, short labels; (7) real numbers from the source, cited in the text after the block; values "
    "read off a published plot say so (subtitle \"approx., read from Fig. 3 of [[note-id]]\"); an illustration says "
    "\"illustrative\"; never invent data. NEVER set colours, fonts, sizes, widths, backgrounds or \"rbStyle\": the "
    "user's Look styles every figure.")
CHART_EXAMPLE = (
    '{"kind": "line", "title": "Anomalous transport coefficient", "subtitle": "Monthly mean",\n'
    ' "data": [{"month": "2023-01", "k": 0.101}, {"month": "2023-02", "k": 0.097}, {"month": "2023-04", "k": 0.071}],\n'
    ' "x": "month", "y": {"field": "k", "title": "Coefficient"},\n'
    ' "annotations": [{"x": "2023-03", "label": "Cathode replaced"}]}')
register(
    "chart",
    "For any chart of numbers (bars, lines, scatter with a fit, error bars, heatmaps, histograms, box plots, timelines).",
    "Write a simple chart spec: JSON with \"kind\", \"title\", \"data\" (a list of rows, inline), \"x\" and \"y\" "
    "(field names, or {\"field\", \"title\", \"unit\"}). Use this, not a mermaid xychart.",
    CHART_EXAMPLE,
    tiers={"rich": {"how": CHART_RICH, "example": CHART_EXAMPLE},
           "lite": {"how": CHART_LITE,
                    "example": '{"kind": "bar", "title": "Ion current", "data": [{"gas": "Xe", "j": 4.1, "err": 0.3}, '
                               '{"gas": "Kr", "j": 3.2, "err": 0.4}], "x": "gas", "y": {"field": "j", "unit": "mA/cm^2"}, '
                               '"error": "err"}'}})
DIAGRAM_LITE = (
    'JSON: {"nodes": [{"id": "a", "label": "Raw data"}], "edges": [{"from": "a", "to": "b", "label": "fit"}], '
    '"groups": [{"id": "g", "label": "Stage 1"}] (optional; a node joins one with "group": "g"). A question label '
    'ending in "?" becomes a decision. The app lays it out, draws icons and colours.')
DIAGRAM_RICH = (
    "Write JSON; the app lays it out (layered, rounded edges, titled group panels), picks icons and colours from the "
    "labels, and draws a cycle as a ring. Nodes: {\"id\", \"label\" (short, 2 to 5 words), optional \"sub\" (a second, "
    "smaller line: a value, a rate, a detail), \"shape\": box|round|diamond|database|data|note|circle|pill|hexagon, "
    "\"icon\": database|gear|chart|doc|person|sensor|model|cpu|flask|sliders|target|atom|wave|bolt|clock|filter|code, "
    "\"group\", \"emphasis\": true for the one key step}. Edges: {\"from\", \"to\", \"label\", \"style\": "
    "dashed|dotted|emphasis}. Optional \"groups\" [{\"id\", \"label\"}] (stages, subsystems, phases), \"direction\": "
    "down|right, \"layout\": \"cycle\" for a repeating mechanism, \"center\" (the cycle's name), \"legend\" "
    "[{\"label\", \"group\" or \"style\"}]. Simple math in labels: T_e, n_i, \\alpha, cm^-3. Draw the real structure "
    "(feedback loops, branches, what flows along each edge), not a list in boxes. Edge labels of two to four words. "
    "No colours, fonts, emoji or \"rbStyle\": the user's Look draws it (scientific boxes and lines in the "
    "professional looks). Optional \"caption\": a sentence under the diagram saying what it shows. "
    "Use this for any schematic of boxes and arrows instead of hand-written SVG.")
DIAGRAM_EXAMPLE = (
    '{"nodes": [{"id": "d", "label": "Langmuir probe traces", "icon": "sensor"},\n'
    ' {"id": "f", "label": "I-V curve fit", "sub": "T_e, n_e"}, {"id": "ok", "label": "Residual small?"},\n'
    ' {"id": "out", "label": "Compare with PIC", "emphasis": true}],\n'
    ' "edges": [{"from": "d", "to": "f"}, {"from": "f", "to": "ok"}, {"from": "ok", "to": "out", "label": "yes"},\n'
    ' {"from": "ok", "to": "d", "label": "no: refilter", "style": "dashed"}]}')
register(
    "diagram",
    "Only when the user asks for a diagram (or picks Diagram), or when the answer is a structure prose can't make "
    "clear: many connected parts with branches, loops or groups. Not for a simple list of steps, not as decoration, "
    "and not in an answer that explains it well in words. At most ONE per answer unless the user asks for several "
    "(never one per section), none that restates a list, table or text already in the answer, and none when the "
    "user asked for another format (a chart, a table, slides, a page, code, a summary) and not for a diagram.",
    "Write JSON: \"nodes\" [{\"id\", \"label\", optional \"sub\", \"group\"}], \"edges\" [{\"from\", \"to\", optional "
    "\"label\", \"style\": \"dashed\"}], optional \"groups\" [{\"id\", \"label\"}]. The app lays it out and styles it. "
    "Use this, not a mermaid flowchart.",
    DIAGRAM_EXAMPLE,
    tiers={"rich": {"how": DIAGRAM_RICH, "example": DIAGRAM_EXAMPLE},
           "lite": {"how": DIAGRAM_LITE,
                    "example": '{"nodes": [{"id": "a", "label": "Raw data"}, {"id": "b", "label": "Fit model"}, '
                               '{"id": "c", "label": "Good fit?"}], "edges": [{"from": "a", "to": "b"}, {"from": "b", '
                               '"to": "c"}, {"from": "c", "to": "b", "label": "no"}]}'}})

# --- interactive pages (static/pages.js, static/pagekit/) ---
PAGE_KIT = (
    "THE PAGE KIT is already in the page (no imports, nothing to load): a design system that makes plain HTML look "
    "crafted, in the app's colours, light and dark. Layout classes: main.page, header.hero (with .kicker, h1, .lede), "
    ".split (controls left, results right), .grid-2, .grid-3, .card, .chart (a card for a chart, with .title), .stage "
    "(a box for a canvas or 3D), .callout, .badge, .seg (a segmented switch of buttons, aria-pressed), .eq. Components: "
    '<rb-slider name="Te" label="Electron temperature" min="1" max="50" value="5" unit="eV" [log] [hint="..."]>, '
    '<rb-stat id="ld" label="Debye length" unit="m">, <rb-toggle name="on" label="...">, <rb-tabs> with '
    '<section data-tab="Name"> children, <rb-eq>TeX</rb-eq>, <rb-legend items="a,b">. Helpers: rb.on(p => ...) runs '
    "now and whenever any control changes, with every control's value by name; rb.set('ld', number) shows a value "
    "with an SI prefix; rb.fmt(x, unit); rb.chart(canvas, chartjsConfig) is Chart.js styled to match; "
    "rb.stage(div) is a lit Three.js scene with orbit controls ({scene, start(fn(dt, t)), add}) that frames "
    "your solid objects itself (pass {camera:[x,y,z]} only for a specific view); "
    "rb.line3(points, color), rb.arrow3(dir, origin, len, color); rb.loop(fn(dt, t)) animates; rb.canvas(el) gives a "
    "crisp 2D canvas {ctx, w, h}; rb.color(i) the palette; rb.const has SI constants (kB, e, me, mp, eps0, mu0, c, h). "
    "Also there when used: d3, THREE, Chart, katex, and preact (const {html, render, useState} = preact; htm, no JSX). "
    "Maths: write $...$ and $$...$$ in the HTML, it is typeset.")
PAGE_RICH = (
    "Write one complete HTML document (inline <style> and <script>, no imports, no files or network) or, for a "
    "calculator or a sweep of formulas, a JSON page spec (below). " + PAGE_KIT + " MAKE IT EXCEPTIONAL, like a "
    "beautifully designed interactive figure from a great textbook or Distill article: a hero that says what it shows, "
    "controls with real units and sensible ranges, results that update live and smoothly, at least one rich visual "
    "(an animation, a Chart.js or D3 plot, a 3D scene) with a marker for where you are now, the governing equations "
    "typeset, and a short insight for each control (what changes and why). Get the physics and numbers right (SI units, "
    "check magnitudes). Keep the code clean and robust: no errors in the console, handle edge values. Use the kit "
    "instead of hand-styling basics; add your own CSS only for what is distinctive.")
PAGE_SPEC = (
    'A JSON page spec (the app builds a polished page from it): {"title", "kicker", "intro" (Markdown with $math$), '
    '"constants": {"name": number}, "params": [{"id", "label", "min", "max", "value", "unit", "log": bool}], '
    '"outputs": [{"id", "label", "expr", "unit"}], "equations": [{"label", "tex"}], "charts": [{"title", "x": {"id", '
    '"from", "to", "label", "log"}, "series": [{"label", "expr"}], "y": {"label", "log"}, "marker": "param id"} or '
    '{"title", "labels": [...], "series": [{"label", "values": [...]}]} or {"title", "columns": [data column names]}], '
    '"simulate": {"title", "init": {"x": "1"}, "deriv": {"x": "v", "v": "-w^2*x"}, "t": {"to": 10}, "plot": ["x"]}, '
    '"data": {"columns": [...], "rows": [[...]]}, "sections": [{"heading", "text"}], "takeaways": ["..."]}. '
    "Expressions use + - * / ^, sqrt, exp, log, sin, ..., the params, constants and earlier outputs, and pi, kB, e "
    "(electron charge), me, mp, eps0, mu0, c, h.")
PAGE_EXAMPLE_RICH = (
    '<!doctype html><html><head><title>Debye shielding</title></head><body><main class="page">\n'
    '<header class="hero"><div class="kicker">Plasma physics</div><h1>Debye shielding</h1>\n'
    '<p class="lede">A charge in a plasma is screened within a few Debye lengths, $\\lambda_D = '
    '\\sqrt{\\varepsilon_0 k_B T_e / n_e e^2}$.</p></header>\n<div class="split"><aside class="card">\n'
    '<rb-slider name="Te" label="Electron temperature" min="0.5" max="100" value="5" unit="eV" log></rb-slider>\n'
    '<rb-slider name="ne" label="Density" min="1e14" max="1e20" value="1e17" unit="m⁻³" log></rb-slider></aside>\n'
    '<div class="stack"><div class="grid-3"><rb-stat id="ld" label="Debye length" unit="m"></rb-stat></div>\n'
    '<div class="chart"><div class="title">Potential around a test charge</div><canvas id="c"></canvas></div></div></div>\n'
    '<script>const {eps0, e} = rb.const; let ch;\n'
    'rb.on(({Te, ne}) => { const ld = Math.sqrt(eps0 * Te / (ne * e)); rb.set("ld", ld, "m");\n'
    '  const xs = Array.from({length: 120}, (_, i) => (i + 1) * ld / 20);\n'
    '  const data = {datasets: [{label: "screened", data: xs.map(x => ({x: x * 1e6, y: Math.exp(-x / ld) / x}))}]};\n'
    '  if (!ch) ch = rb.chart(c, {type: "line", data, options: {parsing: true, scales: {x: {type: "linear", '
    'title: {text: "r (µm)"}}, y: {type: "logarithmic", title: {text: "φ (a.u.)"}}}}});\n'
    '  else { ch.data = data; ch.update("none"); } });</script></main></body></html>')
PAGE_EXAMPLE_LITE = (
    '{"title": "Debye length", "kicker": "Plasma physics", "intro": "How far a charge is screened in a plasma.",\n'
    ' "params": [{"id": "Te", "label": "Electron temperature", "min": 0.5, "max": 100, "value": 5, "unit": "eV", "log": true},\n'
    '            {"id": "ne", "label": "Density", "min": 1e14, "max": 1e20, "value": 1e17, "unit": "m^-3", "log": true}],\n'
    ' "outputs": [{"id": "ld", "label": "Debye length", "expr": "sqrt(eps0*Te/(ne*e))", "unit": "m"}],\n'
    ' "equations": [{"label": "Debye length", "tex": "\\\\lambda_D = \\\\sqrt{\\\\varepsilon_0 k_B T_e / n_e e^2}"}],\n'
    ' "charts": [{"title": "Screened potential", "x": {"id": "r", "from": "ld/10", "to": "6*ld", "label": "r (m)"},\n'
    '             "series": [{"label": "phi", "expr": "exp(-r/ld)/r"}], "y": {"label": "potential (a.u.)", "log": true}}],\n'
    ' "takeaways": ["Hotter plasmas screen over longer distances; denser plasmas over shorter ones."]}')
register("page",
         "For an interactive explainer, simulation, calculator, dashboard or small tool the user can click or adjust "
         "(when the user asks for something interactive, a visual explanation or a tool).",
         PAGE_RICH + " " + PAGE_SPEC,
         PAGE_EXAMPLE_RICH,
         tiers={
             "rich": {"how": PAGE_RICH + " " + PAGE_SPEC, "example": PAGE_EXAMPLE_RICH},
             "lite": {"how": "Write a JSON page spec (preferred: the app turns it into a polished interactive page) or a "
                             "short HTML page using the kit's <rb-slider>, <rb-stat> and rb.on. " + PAGE_SPEC + " Rules: "
                             "ids are single words (Te, ne, B); \"expr\" is only a formula of ids and numbers (never text, "
                             "LaTeX or if/then); to compare things (a dashboard), put the numbers in \"data\" and chart its "
                             "\"columns\"; for a curve, \"x\" is a new variable the series formulas use.",
                      "example": PAGE_EXAMPLE_LITE},
         })

# --- slides (app/slides.py, app/slides_design.py, static/slides.js) ---
# The app designs the deck (themes, layout, type sizes, agenda, references, closing, speaker notes when missing);
# the AI supplies the content. Capable models get the craft of a good talk; small local models only an outline.
SLIDES_RICH = (
    'Write a JSON outline: {"title": "...", "slides": [...]}; the app designs every slide in a polished theme or the '
    "user's own PowerPoint template, so never describe colours, fonts or positions. Craft: one idea per slide; "
    "titles are assertions that state the takeaway (\"Pulsing cuts oscillation 4x\", not \"Results\"); 3 to 5 "
    "bullets of under 10 words; a story arc (question, approach, evidence, meaning, next steps); put details in "
    '"notes" (what to say, 2 to 4 sentences). Layouts: "title" (title, subtitle: names, venue, date); "section" '
    '(title); "bullets" (bullets; an inner list is sub-points); "two-column" (left_title, left, right_title, right) '
    'to compare; "stat" (stat: the number with its unit, label: what it means, bullets: up to 3 context points) for '
    'one key number; "table" (columns, rows) for small comparisons; "process" (steps: [{"title", "text"}]) for '
    'methods, pipelines and timelines; "figure" (figure: 1 for the first ```chart, ```diagram or ```mermaid block '
    'earlier in your answer, or "Fig. 3 in [[note-id]]" for a paper\'s figure; caption; up to 3 bullets). A figure slide is figure first: with no bullets the figure fills '
    'the slide, with one bullet or a "takeaway" sentence it stands beside the figure, and a full-sentence title '
    'makes the figure its evidence; "figure_layout": "full" | "takeaway" | "assertion" | "callouts" picks one; "image" '
    '(a figure across the whole slide); "quote" (quote, by); "closing" (title, subtitle). Slide text may use LaTeX: '
    '$...$ inside a line, and $$...$$ as a point of its own for a displayed equation. Cite sources with "cite": '
    '"[[note-id]] p. 3". Draw the charts or diagrams the talk needs before the slides block and refer to them by '
    "number (charts for the numbers; at most one diagram, unless the user asks for more). The app adds an agenda, "
    "references and a closing slide when a deck needs them. "
    'Talks: when the request is a 12-minute conference talk, a program review or a lightning talk, set "skeleton" '
    'on the outline: "conference-12" (9 to 12 content slides; beats in order: question and why it matters, what '
    'was done, key result as a claim with its evidence, what it means, limits, takeaway), "program-review" (8 to '
    '14; status against plan, results, risks and issues, schedule and budget, asks and next steps), "lightning" '
    '(3 to 5; one claim, one piece of evidence, one ask). Title, section, references and closing slides are not '
    'counted. A slide may name its beat: "beat": "question" | "method" | "result" | "meaning" | "limits" | '
    '"takeaway" | "status" | "results" | "risks" | "schedule" | "asks" | "claim" | "evidence" | "ask". No agenda '
    'slide in a conference or lightning talk. Detail for the questions (derivations, full tables, related work) '
    'goes to backup: "backup": true on the slide, or every slide after {"layout": "backup"}; backup slides follow '
    'the closing slide, are numbered B1, B2, ... and are not counted. More layouts: "timeline" (title, events: '
    '[{"date": "2026-03-14" | "Mar 2026" | "Q2 2026" | "2026", "title", "text"}], optional "today": true or a '
    'date, "caption") draws up to 24 dated events to scale; use "process" for steps without dates. "matrix" '
    '(title, options: the columns, up to 8; criteria: the rows, up to 10; cells: one list per criterion with one '
    'entry per option; optional "emphasis": an option name or number; "caption"): a cell is "yes", "no", '
    '"partial", "" or at most three words; never type tick or cross characters. Use "table" for numbers.')
SLIDES_EXAMPLE_RICH = (
    '{"title": "Breathing-mode suppression by flow pulsing", "slides": ['
    '{"layout": "title", "title": "Pulsing the anode flow tames the breathing mode", "subtitle": "Group meeting, '
    'December 2026"},'
    ' {"layout": "stat", "title": "Oscillation drops fourfold", "stat": "4x", "label": "smaller oscillation: 42% to '
    '11% of the mean current", "notes": "The headline result at 18% duty.", "cite": "[[note-id]] p. 4"},'
    ' {"layout": "process", "title": "How they tested it", "steps": [{"title": "Pulse flow", "text": "2 kHz piezo '
    'valve"}, {"title": "Measure", "text": "current, thrust"}, {"title": "Model", "text": "0D predator-prey"}]},'
    ' {"layout": "figure", "title": "An optimum near 18% duty", "figure": 1, "caption": "Amplitude versus duty", '
    '"bullets": ["Rises again at 24%"]}]}')
SLIDES_LITE = (
    'Write a JSON outline: {"title": "...", "slides": [{"layout": "title|bullets|figure|closing", "title": "...", '
    '"bullets": ["short point"], "notes": "what to say"}]}. Rules: 4 to 8 slides; titles say the main point; 3 to 5 '
    'bullets each, under 10 words; a key number can start a bullet ("4x smaller oscillation"); steps of a method '
    'can be bullets under a title with the word "process" or "steps"; figure uses "figure": 1 for the first ```chart '
    "block earlier in your answer. Only JSON in the block. The app designs the slides and adds what a deck needs.")
SLIDES_EXAMPLE_LITE = (
    '{"title": "Flow pulsing", "slides": [{"layout": "title", "title": "Flow pulsing tames the breathing mode"}, '
    '{"layout": "bullets", "title": "Oscillation drops fourfold", "bullets": ["4x smaller oscillation at 18% duty", '
    '"Efficiency up from 51.2% to 54.8%", "Thrust unchanged at 82 mN"], "notes": "The main result."}]}')
register(
    "slides",
    "ONLY when the note after the question says the user picked Slides in the app's Make menu (a deck costs a lot "
    "of their AI usage). Never otherwise, even when they mention slides, a talk or a presentation.",
    SLIDES_RICH,
    SLIDES_EXAMPLE_RICH,
    tiers={"rich": {"how": SLIDES_RICH, "example": SLIDES_EXAMPLE_RICH},
           "lite": {"how": SLIDES_LITE, "example": SLIDES_EXAMPLE_LITE}},
)

# --- runnable code (static/runcode.js) ---
register("python", "Python code: the user can press Run on it in the app.",
         "It runs in the browser (Pyodide, Python 3.14) with numpy, pandas, scipy and matplotlib; plt.show() or an "
         "open figure is displayed, a pandas table on the last line is shown as a table, print() output shows. No "
         "network, files or other packages; keep it self-contained and quick (under a minute).")
