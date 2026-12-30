"""What the AI can make besides text: the block formats the app turns into things (static/blocks.js).

One registry, used for every AI agent: each format's short instruction goes into the chat's instructions
(app/server.py CHAT_EXTRAS), so every backend learns the same formats the same way, and the app (not the model)
draws, checks, saves and exports what it writes. Kept short on purpose: these lines go out with chat requests.

Each feature adds its entry in its own section below (one dict: lang, when, how). `repair_instruction(lang)` is
what POST /api/blocks/repair sends with a block that didn't draw, so the agent can fix its own mistake.
"""
from __future__ import annotations

import re

from .textscan import Closed

FORMATS: list[dict] = []


TIERS = ("rich", "lite")  # rich: capable models get a full brief; lite: small or unchecked local models get the short version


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
    """Which guidance an AI agent gets: "rich" (the full brief) or "lite" (the short one). A model that was checked
    (app/capability.py) gets what the check found, per model, with a part of its own for pages; one that was not
    gets what is known of its kind: "lite" for a model server on this computer (small, short context), "rich" for
    the rest. The answer is a str, so callers compare it as before."""
    try:
        from . import capability
        return capability.tier(agent)
    except Exception:
        return known_tier(agent)


def known_tier(agent) -> str:
    """What is assumed of an AI nobody has checked, from its kind alone: a model server on this computer gets the
    short brief (small models, short windows), an agent CLI the full one (they run their makers' large models)."""
    try:
        return "lite" if getattr(agent, "kind", "") == "local-server" else "rich"
    except Exception:
        return "rich"


def _tier(tier, lang: str) -> str:
    """The tier for one format: a checked model can have the full brief and still the short one for pages."""
    return str((getattr(tier, "per", None) or {}).get(lang) or tier)


def get(lang: str) -> dict | None:
    lang = (lang or "").strip().lower()
    return next((f for f in FORMATS if f["lang"] == lang), None)


ARTIFACT_CRAFT = (
    "\nARTIFACT CRAFT & GROUNDING: Every number, equation, parameter, and claim in your artifact, "
    "figure, or diagram must be grounded in the provided papers/library (never invent experimental results). For "
    "interactive ```page artifacts, use standard HTML5, CSS Grid/Flexbox, Canvas 2D, SVG, and vanilla JavaScript "
    "(plus KaTeX) that you know deeply — the optional <rb-*> kit components are available if helpful, never mandatory. "
    "Do NOT apply any brevity or conciseness limit to the artifact, figure, or diagram block itself — invest full "
    "detail, intricacy, and real interactivity inside the block; keep only the surrounding chat prose brief. "
    "BEFORE emitting the block, do a visual editor's polish pass on your own design: "
    "(1) Hierarchy: state the key finding in the title and conditions in the subtitle; use deliberate colour coding "
    "so the focal phenomenon stands out clearly against supporting structure. "
    "(2) Clearance & layout: give generous margins, balanced proportions, and explicit bounds/viewBox so no label, "
    "tick, arrow, or callout ever overlaps, crowds, or clips at an edge; for ```page/```explore, fit cleanly at chat "
    "width with zero horizontal overflow. "
    "(3) Precision: include units on every axis, slider, and readout, use tabular numbers and clean Unicode/KaTeX math "
    "notation, sensible significant figures, and direct labels instead of a legend when there are <=4 series. "
    "(4) Purposeful richness: strip filler labels and redundant legends, but NEVER strip genuine physical detail, "
    "gradients, shading, sub-panels, or technical annotations from custom ```svg scientific figures.")


def prompt(tier: str = "rich", only=None) -> str:
    """The formats, as instructions for the chat ('' when none are registered), in the guidance for `tier`.
    When `only` is given (e.g. {'page', 'explore'}), include only those formats plus focused artifact craft guidance,
    cutting 60-80% of irrelevant format rules so the model's attention stays sharp."""
    if not FORMATS:
        return ""
    allow = {str(x).strip().lower() for x in only} if only else None
    rows = []
    for f in FORMATS:
        if allow is not None and f["lang"] not in allow:
            continue
        t = (f.get("tiers") or {}).get(_tier(tier, f["lang"])) or {}
        how, example = t.get("how", f["how"]), t.get("example", f["example"])
        if f["lang"] == "manim":
            if allow is None:
                continue
            try:
                from . import manim_api
                if not manim_api.has_latex():
                    how += (
                        " LaTeX is NOT installed: do NOT use MathTex or Tex, and NEVER put raw LaTeX (`$...$`, "
                        "`\\int`, `T_e`) inside Text(...); use clean Unicode math symbols (ε, σ, ∫, →, ², ³, √, Δ, λ, "
                        "Tₑ, ≈, ±) inside Text(...)."
                    )
                else:
                    how += (
                        " LaTeX IS installed: ALWAYS typeset EVERY equation, variable, symbol, and math axis label "
                        "with MathTex(r'...') (or Tex(r'...') for mixed words+math) using raw strings r'...'. NEVER "
                        "put raw LaTeX, `$...$`, or unformatted underscores like `T_e`, `I_e`, `L_eff`, `E_R`, `N_n` "
                        "inside Text(...). Use `substrings_to_isolate=[...]` + `.set_color_by_tex(...)` to color-code "
                        "variables consistently between equations and plotted curves, and `TransformMatchingTex` to "
                        "morph equations smoothly."
                    )
                    example = (
                        "from manim import *\nclass PaperExplainer(MovingCameraScene):\n    def construct(self):\n"
                        "        self.camera.background_color = '#0B101A'\n"
                        "        eq = MathTex(r'\\dot{N}_n(\\theta)', r'=', r'\\sigma_n(E_0,\\theta)', r'\\frac{I_e}{e}', "
                        "r'n L_{\\mathrm{eff}}(\\theta)', r'\\Delta\\Omega', r'\\varepsilon(E_R)')\n"
                        "        eq[0].set_color('#83C167'); eq[4].set_color('#F26D5B'); eq[6].set_color('#F5B756')\n"
                        "        self.play(Write(eq)); self.wait(1.2)"
                    )
            except Exception:
                pass
        row = f"- ```{f['lang']}: {f['when']} {how}"
        if example:
            row += f"\n```{f['lang']}\n{example.strip()}\n```"
        rows.append(row)
    if not rows:
        return ""
    craft = ARTIFACT_CRAFT if (allow and allow & {"page", "svg", "chart", "diagram", "explore", "manim"}) else ""
    return ("\n\nMORE THINGS THE APP CAN MAKE FROM A BLOCK YOU WRITE (it draws and checks them; use one only when it "
            "clearly helps or the user asks):\n" + "\n".join(rows) + STYLE_RULE + craft + _look_line())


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
_LOOK_ONLY_SVG = re.compile(r'(?:(?<!\s)\s+)?<!--\s*rbStyle\s+\{\s*' + _LOOKS + r'\s*\}\s*-->')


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
_FENCE = Closed(r"(?<!`)```[ \t]*(?![ \t])([\w.+-]*)(?![\w.+-])[^\n]*\n(.*?)\n```", "\n```", re.S)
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
    out = re.sub(r"(?:(?<!\n)\n+)?(?:(?<![ \t])[ \t]+)?\x00[ \t]*\n*", "\n\n", out).strip("\n")
    return out, dropped


def repair_instruction(lang: str, tier: str = "rich") -> str:
    f = get(lang)
    t = ((f or {}).get("tiers") or {}).get(_tier(tier, lang)) or {}
    rules = f"{f['when']} {t.get('how', f['how'])}" if f else ""
    if lang == "mermaid":
        rules = ("A Mermaid diagram (flowchart, sequenceDiagram, timeline, mindmap, pie, xychart-beta). Every label "
                 "in double quotes, short and plain.")
    return ("A ```" + lang + " block you wrote couldn't be drawn by the app. BLOCK and ERROR are below. Reply with "
            "ONLY the corrected block, as one fenced ```" + lang + " block, nothing before or after it. Keep its "
            "meaning and content; fix only what makes it fail." + (f"\nWhat this block is: {rules}" if rules else ""))


# Polish is an editor's pass, not a decorator's: the first version (round 2) asked for annotations, emphasis and
# icons and the figures came back busier (mean 7.17 -> 7.42). A good edit usually removes things; this asks for that.
PAGE_LOOK = ("(1) anything overlapping, clipped, cut off or running out of its box: labels on top of each other or on "
             "top of lines in a drawing, text over a control, a legend over the data. (2) the centrepiece: is the "
             "live picture of the system large, legible and the first thing seen, or small, cramped or mostly empty? "
             "Give it the room and redraw it for this width (fewer or shorter labels, labels moved clear, a taller "
             "drawing) instead of scaling it down. (3) hierarchy and spacing: one clear title, readouts that stand "
             "out, even gaps, nothing floating or misaligned, no wall of grey text before the picture. (4) empty or "
             "broken areas: a blank drawing, a chart with no curve, an axis without labels or units, a value that "
             "reads NaN. (5) does it hold at this width AND when the frame is wide (use the room, lay out in "
             "columns when there is space).")
# How a polished page comes back: the changes, not the page. Writing a 30 KB page out again to move a few labels
# took 4.6 minutes on the first trial (the owner, 2026-12-15: "why does the polish take so long if it wouldn't in
# claude app": there the model sends edits). app/blocks_api.py apply_edits puts them into the page.
PAGE_EDITS = ("REPLY WITH EDITS, NOT THE PAGE. For each change write one block, exactly in this form:\n"
              "<<<<<<< FIND\n(lines copied exactly from BLOCK, enough of them to occur only once)\n=======\n"
              "(what replaces them)\n>>>>>>> END\n"
              "The FIND text must match BLOCK character for character, indentation included, and must occur exactly "
              "once: copy whole lines, and keep each FIND as short as that allows. Edits are applied in the order you "
              "give them and must not overlap. Change as much as the fixes need (a whole function or a whole SVG, if "
              "it has to be redrawn) and nothing else. No commentary before, between or after the blocks. If nothing "
              "needs fixing, reply with the single word UNCHANGED.")
EDIT_RE = re.compile(r"<{7} FIND\n(.*?)\n={7}\n(.*?)\n?>{7} END", re.S)


def apply_edits(src: str, reply: str) -> tuple[str, int, int]:
    """(the page with the reply's edits in it, how many were applied, how many were given). An edit whose FIND
    text is not in the page exactly once is left out (the rest still apply): a wrong guess at the text must never
    land in the wrong place."""
    out, done, edits = src, 0, EDIT_RE.findall(reply or "")
    for find, put in edits:
        if find and out.count(find) == 1:
            out = out.replace(find, put)
            done += 1
            continue
        # the model often drops the trailing spaces of a line: the same lines without them, if that is unambiguous
        lines = [re.escape(x.rstrip()) + r"[ \t]*" for x in find.split("\n")]
        rx = re.compile("\n".join(lines))
        hits = list(rx.finditer(out)) if find.strip() else []
        if len(hits) == 1:
            out = out[:hits[0].start()] + put + out[hits[0].end():]
            done += 1
    return out, done, len(edits)


POLISH_CHECK = {
    "chart": "Check, in this order: (1) one message: does the title state the finding in a few words, the subtitle the "
             "conditions? (2) is it the simplest chart kind that shows it, with strong visual hierarchy and one clear "
             "focal accent? (3) direct labels instead of a legend where there are <=4 series; axis titles with units; "
             "years without commas; sensible precision and crisp contrast. (4) what can go: redundant annotations, "
             "unneeded reference lines, notes that repeat the title, a legend for one series, gridlines on bars. At "
             "most ONE annotation, on the point the title is about. (5) readable when the figure is one journal column "
             "wide (about 9 cm): generous margins, nothing crowded, clipped or overlapping.",
    "diagram": "Check, in this order: (1) does it show the real structure (branches, loops, what flows on each edge), "
               "or a list in boxes? (2) are labels short (two to four words) with crisp typographic hierarchy and any "
               "detail in a node's \"sub\" line? (3) what can go: decorative icons that say nothing, edge labels that "
               "repeat node names, groups of one node, emphasis on more than one thing. (4) is the reading order "
               "obvious, aligned cleanly, and compact (balanced aspect ratio, generous clearance on every edge label)?",
    "mermaid": "Is this the clearest diagram for it, with short quoted labels, balanced proportions, and nothing "
               "overlapping or clipped? A flowchart or pipeline is usually clearer as a ```diagram block (then reply "
               "with that); otherwise simplify and clean up alignment.",
    "svg": "Check, in this order: (0) does it look like the system it shows, each part drawn as the shape it has and "
           "placed where it sits, or is it named rectangles joined by arrows? If the second, draw the object. "
           "(1) is every label crisp, readable, and well clear of lines, arcs, arrows, and boxes "
           "(nothing clipped at the viewBox edge or overlapping)? (2) are math symbols and super/subscripts rendered "
           "cleanly with Unicode and <tspan>? (3) are panels aligned on a clean grid with generous whitespace, "
           "consistent stroke weights, strong figure-ground contrast, and colours that mean the same thing "
           "everywhere? (4) is anything drawn or said twice?",
}


def polish_instruction(lang: str, tier: str = "rich") -> str:
    """For POST /api/blocks/polish: the model sees a picture of how its block was drawn and edits it for clarity."""
    f = get(lang)
    t = ((f or {}).get("tiers") or {}).get(_tier(tier, lang)) or {}
    rules = f"{f['when']} {t.get('how', f['how'])}" if f else ""
    check = POLISH_CHECK.get(lang, "Is it clear, correct and readable, with nothing clipped, crowded or overlapping?")
    if lang == "page":
        # a page is not a figure to pare down: it is looked at as a designer would look at a screenshot of their
        # own work (the owner, 2026-12-15: pages are "not super outstanding", and "yes i want that review pass")
        return ("The picture shows an interactive ```page you wrote (BLOCK, below) as it is drawn right now, at the "
                "width it has in the chat (often narrow, like a phone). Look at it the way its designer would look at "
                "a screenshot of their own work, and fix what you see: " + PAGE_LOOK + " Keep what the page is about, "
                "its model, numbers and facts, and every control that works. Do not shrink it or cut features.\n"
                + PAGE_EDITS + (f"\nWhat this block is: {rules}" if rules else ""))
    # a drawing is corrected, never pared down: its detail is what was asked for (the owner, 2026-12-17: figures
    # "have become really boring and overly simplistic"), and this pass runs on every new figure by itself
    how = ("Correct it the way its illustrator would on seeing the proof: fix what is wrong in the picture and keep "
           "everything else. Its detail is wanted: every part, panel, inset, colour, gradient, equation and "
           "annotation stays, and none is removed to make it simpler. "
           if lang == "svg" else
           "Edit it the way a journal's figure editor would: clarity first, and an improved figure usually has FEWER "
           "elements, not more. ")
    return ("The picture shows how the app drew a ```" + lang + " block you wrote (BLOCK, below). " + how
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
    "Use this for box-and-arrow flows/architectures; for apparatus, optics, orbits or multi-panel scientific schematics, use a ```svg block.")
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
    "or for slides that need them (never one per section), none that restates a list, table or text already in the answer, and none when the "
    "user asked for another format (a chart, a table, a page, code, a summary) and not for a diagram. "
    "Never for a physical system (apparatus, a device, energy levels): that is a ```svg drawing.",
    "Write JSON: \"nodes\" [{\"id\", \"label\", optional \"sub\", \"group\"}], \"edges\" [{\"from\", \"to\", optional "
    "\"label\", \"style\": \"dashed\"}], optional \"groups\" [{\"id\", \"label\"}]. The app lays it out and styles it. "
    "Use this, not a mermaid flowchart.",
    DIAGRAM_EXAMPLE,
    tiers={"rich": {"how": DIAGRAM_RICH, "example": DIAGRAM_EXAMPLE},
           "lite": {"how": DIAGRAM_LITE,
                    "example": '{"nodes": [{"id": "a", "label": "Raw data"}, {"id": "b", "label": "Fit model"}, '
                               '{"id": "c", "label": "Good fit?"}], "edges": [{"from": "a", "to": "b"}, {"from": "b", '
                               '"to": "c"}, {"from": "c", "to": "b", "label": "no"}]}'}})

# --- scientific schematics (static/visuals.js, static/figexport.js) ---
# The owner, 2026-12-14: "the response diagrams are bad... they don't actually resemble the system being talked about".
# Asked how a swarm experiment measures, the answer drew labelled rectangles joined by arrows. A drawing is OF the
# thing: its parts, shaped and placed as they are. SVG_CRAFT goes with a question that wants a diagram (app/intent.py);
# SVG_RICH is the short form every chat carries.
SVG_CRAFT = (
    "DRAW THE THING ITSELF, so someone who has seen it would recognise it. First list its real parts and how they sit "
    "in space (what is upstream of what, what surrounds what, rough proportions), then draw each part as the shape it "
    "has: a filament and apertures for an electron gun, coaxial cylinders or plates with their gap for a drift tube, "
    "loops for a coil, a lens as a lens, a cone for a gas jet, a housing for a detector, hatching for a wall; beams, "
    "rays, field lines and particle paths as lines that go where they physically go (arrowheads for direction, wavy "
    "for photons, dashed for fields and hidden edges); a side view or cut-away when the inside matters. An "
    "energy-level scheme is horizontal level lines placed by their energy on a labelled vertical axis, in columns by "
    "configuration, with transitions as arrows carrying their wavelength or energy (solid: radiative and allowed, "
    "dashed: forbidden or collisional). Rectangles with the parts' names in them, joined by arrows, are NOT a "
    "schematic: if that is what you are drawing, draw it again as the object. Label each part once, beside it, with "
    "a thin leader line, and give the quantities the papers give (lengths, voltages, pressures, energies, with "
    "units). Format: <svg xmlns=\"http://www.w3.org/2000/svg\" viewBox=\"0 0 W H\"> about 900 wide, white "
    "background, 1.5 to 2 px dark strokes, a colour for each kind of thing (materials, particles, waves, fields) kept "
    "the same across the figure, the strongest on what the answer is about, gradients or shading where they give "
    "form (a sphere, a cloud, a glow, a potential well), labels of 13 to 15 px, nothing "
    "overlapping or cut off at the edge. Panels (a), (b), (c) only when each shows something different: the side "
    "view, a cross-section, the potential along the axis. It is a figure to teach from, not a sketch: show what "
    "happens as well as what is there (the wave or path through it, a zoomed inset of the part that matters, the "
    "key relation as an equation, the paper's numbers on the parts). " + "MATHS in a label is LaTeX between dollar signs, inside "
    "the <text>: \"Anode ($+V_d$)\", \"$\\dot m_i$\", \"$n_e \\approx 10^{17}\\,\\mathrm{m^{-3}}$\"; the app "
    "typesets it. Never write a subscript as V_d or a power as 10^17 outside dollar signs.")
# The owner, 2026-12-17: "my figures, while okay, have become really boring and overly simplistic. It's impossible
# to ask for an intricate figure". Asked for "a really intricate figure", the answer drew flat circles and two
# curves on a 600 px canvas: nothing read how much the figure should hold, and every standing rule says tidy and
# spare. Goes after the brief when the request says so (app/intent.py DETAIL_WORDS), and outranks it.
FIGURE_INTRICATE = (
    "THE USER ASKED FOR AN ADVANCED, INTRICATE, RICHLY DETAILED FIGURE, and that outranks every instruction to keep a "
    "figure simple, spare, flat, two-colour or short: a plain or schematic-box figure is the WRONG answer here. Build "
    "it as the centrepiece illustration of a Nature/Science review article or graduate textbook chapter, with real "
    "visual engineering: "
    "(1) Canvas & layout: use a generous viewBox (about 1400 wide and 850 to 1100 tall, e.g. viewBox=\"0 0 1400 920\") "
    "with crisp panel cards, bold panel letters (a), (b), (c), (d), and balanced whitespace. "
    "(2) Structured <defs>: define named <linearGradient> and <radialGradient> fills for 3D depth (metallic housings, "
    "glass optics, glowing plasma/fields, shaded spheres, potential wells), <pattern> hatching for cross-sections and "
    "walls, colour-matched <marker> arrowheads, soft <filter> glows/drop-shadows where physically meaningful, and "
    "<clipPath> for cutaways and zoomed insets. "
    "(3) Layered <g> geometry: draw the main hero system in genuine geometric detail using curved <path> Beziers, arcs, "
    "polygons, coils, flanges, lenses, shells, meshes and cutaways (NEVER plain labelled rectangles). Overlay the real "
    "physics: smooth field lines, streamlines, particle trajectories, wavy photons, density contours, shaded regions "
    "and wavefronts, with repeated elements drawn out individually. "
    "(4) Coordinated multi-panel structure: surround or pair the main drawing with 2 to 4 coordinated sub-panels or "
    "zoomed insets (e.g. a magnified micro-physics inset linked by a dashed zoom cone, an axial potential or density "
    "profile aligned to the main drawing, a quantitative mini-plot with real axes, tick marks and smoothly sampled "
    "curves of 20+ points, or an energy-level / regime diagram), tied together by matching colours and leader lines. "
    "(5) Technical annotation: use a coherent 5+ colour palette with a compact key; label every part cleanly with thin "
    "leader lines; include numbered process steps, real grounded numbers with units from the papers, and typeset "
    "$LaTeX$ governing equations for each region. "
    "(6) Completeness & legibility: write the full, complete SVG (typically 250 to 500+ lines; never abbreviate or "
    "shorten the block), verify coordinates so zero labels overlap lines or clip outside the viewBox, and keep the "
    "surrounding chat prose brief.")
FIGURE_ARTISTIC = (
    "ARTISTIC / EXPRESSIVE VISUAL DIRECTION (outranks plain/flat defaults): treat this as an editorial scientific "
    "illustration for Scientific American, Quanta Magazine, or a museum exhibit, NOT a bland textbook wireframe. "
    "Give the canvas genuine atmosphere and craft: a softly tinted editorial or deep-contrast backdrop (radial or "
    "diagonal <linearGradient> wash), sculpted 3D form via multi-stop gradients and specular highlights, soft "
    "<filter> glows on energetic phenomena (plasma, beams, photons, fields, hot zones) and subtle drop shadows on "
    "floating cards/insets, tactile visual detail (translucent layered glass/shells, curved field ribbons, fine "
    "stippling or hatching, luminous particle trails), a cohesive art-directed colour palette (e.g. deep indigo, "
    "luminous cyan, warm amber, coral, soft ivory) with strong figure-ground contrast, and expressive composition "
    "where the eye flows naturally across the focal phenomenon, while keeping every physical relationship, number, "
    "unit and $LaTeX$ equation 100% accurate and crisp.")
SVG_RICH = (
    "Draw the thing itself as a publication-grade scientific illustration, each part as the shape it has, placed where "
    "it sits; never named boxes joined by arrows. <svg xmlns=\"http://www.w3.org/2000/svg\" viewBox=\"0 0 W H\"> "
    "(1000 to 1400 wide), white bg, <defs> gradients/shading/hatching/markers for real depth, wavy photons, coordinated "
    "multi-panel insets and mini-plots where helpful, maths in <text> as $LaTeX$ (\"Anode ($+V_d$)\": the app typesets it).")
SVG_LITE = ("<svg xmlns=\"http://www.w3.org/2000/svg\" viewBox=\"0 0 640 320\">, white bg, shapes, <text> labels, "
            "maths in them as $LaTeX$ (\"$V_d$\").")
SVG_EXAMPLE = ""
register(
    "svg",
    "Whenever the figure is OF a physical thing (apparatus, a device, a geometry, a beam path, orbits, energy "
    "levels, multi-panel figures): named boxes do not show it.",
    SVG_RICH,
    SVG_EXAMPLE,
    tiers={"rich": {"how": SVG_RICH, "example": SVG_EXAMPLE},
           "lite": {"how": SVG_LITE, "example": SVG_EXAMPLE}})

# --- interactive pages (static/pages.js, static/pagekit/) ---
PAGE_KIT = (
    "THE PAGE KIT is already in the page (no imports, nothing to load): it makes plain HTML look finished in the "
    "app's colours, light and dark, so write no CSS for the basics. Layout: main.page, an h1 and p.lede (a .kicker "
    "above if wanted), .controls (controls three across), .stats (a row of stat tiles), .grid-2, .grid-3, .split "
    "(controls left, results right), .card, .chart (a card for a chart, with .title), .callout, .badge, .seg. "
    'Controls, read by name: <rb-slider name="dt" label="Time step" min="0.01" max="0.5" value="0.1" step="0.01" '
    'unit="s" [log] [hint="..."]>, <rb-select name="n" label="Grid" options="26:26 x 11, 51:51 x 21" value="51">, '
    '<rb-toggle name="on" label="...">; the attribute resets on a control means changing it starts the model again. '
    'Results: <rb-stat id="pe" label="Cell Peclet number" ok="0,2" hint="wiggles above 2" [unit]> filled by '
    "rb.set('pe', value): green inside ok, red outside (warn=\"lo,hi\" for amber between); a value may be words, "
    "rb.set('dd', 'yes', {state: 'ok'}) (ok, warn or bad). A model that steps in time: rb.run({reset(p), step(p), "
    "draw(p), perFrame: 2, autoplay: true}) with <rb-transport></rb-transport> where the Play, Reset and One step "
    "buttons go; p is every control's value by name; reset then draw run at once and whenever a resets control "
    "changes, any other change draws again. <rb-stages> + rb.stages({stages,draw}). A 2D field: const f = rb.field('#map', {x: [0, 10], y: [-1, 1], xlabel: "
    "'x', ylabel: 'y', map: 'inferno' (or viridis, magma, plasma, diverging), range: [0, 1], flag: true (values "
    "outside the range in cyan), bar: 'T', labels: {top, topRight, bottom, bottomRight, left, right}}); f.draw(g); "
    "f.label('bottomRight', 't = 1.2'): it draws the colour bar, the ticks and the words around the frame. "
    "rb.grid(nx, ny) is a 2D array: g.get(i, j), g.set(i, j, v), g.a[j * nx + i] (a Float64Array, j = 0 the bottom "
    "row), g.sum(), g.min(), g.max(), g.copy(). Also: rb.on(p => ...) runs now and on every control change (a page "
    "with no time stepping); rb.chart(canvas, chartjsConfig) is Chart.js styled to match (later: ch.data = ...; "
    "ch.update('none')); rb.canvas(el) gives a crisp 2D canvas {ctx, w, h}; rb.stage(div) is a lit Three.js scene "
    "with orbit controls ({scene, start(fn(dt, t)), add}) that frames your solid objects itself, with rb.line3(points, "
    "color) and rb.arrow3(dir, origin, len, color); rb.loop(fn(dt, t)) animates; rb.fmt(x, unit); rb.color(i) the "
    "palette; rb.const has SI constants (kB, e, me, mp, eps0, mu0, c, h); <rb-tabs> with <section data-tab=\"Name\"> "
    "children, <rb-eq>TeX</rb-eq>, <rb-legend items=\"a,b\">. Also there when used: d3, THREE, Chart, katex, and "
    "preact (const {html, render, useState} = preact; htm, no JSX). Maths: write $...$ and $$...$$ in the HTML, it "
    "is typeset.")
# Sent after the creation rules only when the owner switched "Creations may use the internet" on (app/pages_api.py)
PAGE_NET = (
    "\n\nCREATIONS MAY USE THE INTERNET HERE (this user switched it on, so the offline restriction is lifted for "
    "figures, charts, diagrams and interactive pages): a ```page may load libraries over https from a CDN with a "
    "version pinned in the URL (cdn.jsdelivr.net, unpkg.com, esm.sh: Plotly, D3, Vega-Lite, Mermaid, Three.js, "
    "React with JSX through Babel standalone, Tailwind's browser build, KaTeX, or anything that makes the creation "
    "clearly better) and may fetch public data over https. For figures, charts and diagrams, prefer a rich ```page "
    "(using Plotly, D3, SVG/Canvas, Tailwind, KaTeX) or ```python (matplotlib/scipy) over the minimal JSON "
    "```chart / ```diagram DSLs whenever it produces a higher-quality, publication-grade visual. The built-in kit "
    "and its libraries (d3, THREE, Chart, katex, preact) are still there and load immediately. Only https; nothing "
    "on this computer can be reached."
)

PAGE_RICH = (
    "Write one complete HTML document (inline <style> and <script>, no imports, no files or network) or, for a plain "
    "calculator of formulas, a JSON page spec (below). " + PAGE_KIT + " WHAT MAKES A PAGE GOOD. COMPUTE THE REAL "
    "THING in the page: run the actual scheme, model or data the user asked about (their solver's own "
    "discretisation, their paper's own equations and numbers) on a grid coarse enough to step live; not a picture of "
    "the answer, not formulas alone. Open with an h1 that says what it is and a lede of two or three sentences that "
    "speaks to the user's own project or paper and says honestly what the page is and is not (\"this runs the same "
    "Crank-Nicolson and SOR scheme your project asks for, live in your browser, on a coarse grid\"). "
    "THE CENTREPIECE IS A PICTURE OF THE SYSTEM ITSELF, ALIVE: drawn on a canvas (rb.canvas, rb.loop) or inline SVG "
    "as the thing is built and arranged (an atom's levels placed by energy with populations flowing between them, "
    "electrons crossing the gas, the beam through the apparatus, the field over the plate with its boundary "
    "conditions and a colour bar), moving as the model runs and changing at once when a control moves. Beside it, a "
    "chart of what an experimenter would measure, axes with units, tied to the picture by the same colours and the "
    "same marker. Sliders and a line chart alone are a calculator, not an explanation. MAKE IT WORTH EXPLORING: "
    "controls for the parameters that matter (4 to 6, real units, ranges wide enough to reach the interesting "
    "failure); two to four named presets for the cases worth seeing; a readout on hover; Play, Reset and One step "
    "when it steps in time; and under the picture one sentence, in words that change with the state, saying what is "
    "happening now and why. Then the diagnostics a person studying the method would check (stability numbers, "
    "conserved quantities, residuals, error against a known solution) as stat tiles that turn red when a number "
    "leaves its valid range. DESIGN IT LIKE A FINISHED PIECE, not a form: the picture large and first, generous "
    "space, ONE accent colour for what the page is about and quiet tones for the rest, labels that never overlap. "
    "Every slider, select, toggle, button row and stat tile is the kit's (never hand-built inputs); your own "
    "<style>, canvas and SVG are for the centrepiece. Nothing scrolls sideways at the chat's width. As long as the "
    "idea needs (often 200 to 300 lines) and nothing that does not earn its place: no wall of theory; the equations "
    "typeset, what each control changes and two or three things to try go in ONE <details><summary>The "
    "method</summary>...</details> at the end. Write the markup first and ONE <script> last, so the page appears as "
    "you "
    "write it. USE THE USER'S MATERIAL: when the request is about their paper, notes or project, "
    "take the equations, boundary conditions, parameter values and names from the library text you were given and "
    "say what it follows; if that text is not in what you were given, say so in one line and state what you assumed. "
    "Get the physics and numbers right (check magnitudes); an unstable setting shows as a red diagnostic and a "
    "flagged field, never as an error in the console. Say a sentence at most before the block and nothing after "
    "it: the page speaks for itself.")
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
    '<!doctype html><html><head><title>Heat spreading in a plate</title></head><body><main class="page">\n'
    '<h1>Heat spreading in a plate, one explicit step at a time</h1>\n'
    '<p class="lede">The explicit scheme from your notes, run live in your browser on a coarse grid. It is the real '
    'scheme, not a recording: take $r$ past 1/4 and watch it fail.</p>\n'
    '<div id="map"></div>\n<div class="controls">\n'
    '<rb-slider name="r" label="Diffusion number r = αΔt/Δx²" min="0.05" max="0.3" value="0.2" step="0.01"></rb-slider>\n'
    '<rb-slider name="Th" label="Left wall" min="0" max="100" value="100" unit="°C"></rb-slider>\n'
    '<rb-select name="nx" label="Grid" options="31:31 x 21, 61:61 x 41" value="61" resets></rb-select></div>\n'
    '<rb-transport></rb-transport>\n<div class="stats">\n'
    '<rb-stat id="r" label="r" ok="0,0.25" hint="stable up to 1/4"></rb-stat>\n'
    '<rb-stat id="mean" label="Mean temperature" unit="°C"></rb-stat><rb-stat id="n" label="Steps"></rb-stat></div>\n'
    '<script>let T, n = 0;\n'
    "const map = rb.field('#map', {x: [0, 3], y: [0, 2], xlabel: 'x', ylabel: 'y', map: 'inferno', range: [0, 100],\n"
    "  flag: true, bar: 'T (°C)', labels: {top: 'top and bottom walls: insulated', left: 'held hot', right: 'held at 0 °C'}});\n"
    'rb.run({perFrame: 4, autoplay: true,\n'
    '  reset(p) { T = rb.grid(p.nx, Math.round(p.nx * 2 / 3) + 1); n = 0; },\n'
    '  step(p) { const {nx, ny, a} = T, b = a.slice(); n++;\n'
    '    for (let j = 0; j < ny; j++) for (let i = 1; i < nx - 1; i++) {\n'
    '      const k = j * nx + i, N = j < ny - 1 ? k + nx : k - nx, S = j ? k - nx : k + nx;\n'
    '      a[k] = b[k] + p.r * (b[k + 1] + b[k - 1] + b[N] + b[S] - 4 * b[k]); }\n'
    '    for (let j = 0; j < ny; j++) { a[j * nx] = p.Th; a[j * nx + nx - 1] = 0; } },\n'
    "  draw(p) { map.draw(T); map.label('bottomRight', 'step ' + n);\n"
    "    rb.set('r', p.r); rb.set('mean', T.sum() / T.a.length); rb.set('n', n); }});\n"
    '</script></main></body></html>')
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
    'methods, pipelines and timelines; "figure" (figure: 1 for the first ```chart, ```diagram, ```svg or ```mermaid block '
    'earlier in your answer, or "Fig. 3 in [[note-id]]" for a paper\'s figure; caption; up to 3 bullets). A figure slide is figure first: with no bullets the figure fills '
    'the slide, with one bullet or a "takeaway" sentence it stands beside the figure, and a full-sentence title '
    'makes the figure its evidence; "figure_layout": "full" | "takeaway" | "assertion" | "callouts" picks one; "image" '
    '(a figure across the whole slide); "quote" (quote, by); "closing" (title, subtitle). Slide text may use LaTeX: '
    '$...$ inside a line, and $$...$$ as a point of its own for a displayed equation. Cite sources with "cite": '
    '"[[note-id]] p. 3". VISUAL-FIRST DECKS: do NOT build a text-only or bullet-only deck. Draw bespoke, '
    'publication-grade figures (```svg scientific illustrations/schematics for physical systems, mechanisms or '
    'architectures, ```chart for quantitative data, ```diagram for workflows) BEFORE the ```slides block and embed '
    'them on "figure" slides by number (typically 2 to 4 figures for a full deck, or 1 to 2 for a short deck; '
    'SLIDE_FIGURES says how). The app adds an agenda, '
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
# The owner, 2026-12-15: "the ai slides make should also be able to make accurate and quality figures and diagrams
# that are inserted into the slide". A slides request got no drawing guidance at all (a diagram request gets SVG_CRAFT),
# and was told to draw at most one diagram. It goes with every slides request now (app/intent.py hint).
SLIDE_FIGURES = (
    "ADVANCED FIGURES FOR THE SLIDES: a great talk is visual, not a wall of bullet slides. Before the ```slides block, "
    "draw the figures the deck needs (typically 2 to 4 bespoke figures for a full deck, or at least 1 for a single-topic "
    "deck), and put each on a \"figure\" slide by number (\"figure\": 1, 2, ...). Make every figure as strong as a "
    "Nature/Science review or plenary-talk graphic: "
    "(1) Use ```svg for anything physical, geometric, conceptual, or mechanistic (apparatus, cutaways, devices, "
    "particle/field dynamics, energy levels, multi-panel mechanisms, side-by-side comparisons): " + SVG_CRAFT + " "
    "Invest real craft in each ```svg: use a wide 16:9-friendly viewBox (e.g. 1200x680 or 1400x780), structured "
    "<defs> gradients, shading, hatching, markers and clipPaths for depth, layered real geometry (never plain boxes "
    "with arrows), coordinated insets or aligned mini-plots where they sharpen the point, grounded numbers with units, "
    "and typeset $LaTeX$ equations. "
    "(2) Use ```chart for quantitative data plots: real values from the papers, cited in the text after it; values read "
    "off a published plot say so in the subtitle (\"approx., read from Fig. 3 of [[note-id]]\"); never invent data. "
    "(3) Use ```diagram for abstract workflows, algorithms or pipelines. "
    "(4) Slide legibility & style: match the user's active Style (bold and crisp in Presentation, fine journal plate "
    "in Paper, restrained Swiss hairlines in Minimal, and richly artistic editorial illustrations with atmospheric "
    "gradients, lighting and depth in Expressive). Keep every label crisp and large enough to read across a room "
    "(14 to 16 px or larger on a 1200 to 1400 wide canvas), inside the viewBox, and well clear of lines and other labels. "
    "(5) When a paper in the library already has the exact empirical figure and the user did not ask you to draw custom "
    "figures, you may also reference it (\"Fig. 3 in [[note-id]]\"), while still drawing custom ```svg/```chart "
    "figures for the concepts, mechanisms and comparisons the talk explains.")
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
register("python", "Runnable browser Python (Pyodide: numpy, pandas, scipy, matplotlib; No network).",
         "plt.show() plots, trailing DataFrame renders, print() shows.")

# --- interactive physics/math slider explorer (static/explore.js) ---
register("explore", "Compact JSON slider+curve widget.",
         '{"title","equation","params":[{id,label,min,max,step,value,unit}],"x":{id,label,min,max},'
         '"curves":[{label,expr,fill}],"readout":[{label,expr|integral,unit}]}', "")

# --- Manim animated explainer video (static/manim.js + manim_api.py) ---
MANIM_RICH = (
    "One self-contained Manim Community Edition (v0.18+) Python script defining a single `Scene` (or "
    "`MovingCameraScene`) subclass (e.g. `class PaperExplainer(MovingCameraScene):`). Use only `from manim import *` "
    "plus `numpy`/`math`/`scipy` if needed (no filesystem, shell, or network calls). "
    "3BLUE1BROWN VISUAL CRAFT (make it genuinely eye-popping, intricate, and satisfying — NEVER a slide deck): "
    "(1) Visual-first storytelling: NEVER put bullet lists or prose paragraphs on screen; keep text to crisp 4-7 word "
    "headers and let animated geometry, curves, particles, fields, and equations carry the intuition. "
    "(2) Continuous morphing instead of cuts: evolve objects with `TransformMatchingTex`, `TransformFromCopy`, and "
    "`ReplacementTransform` (shrink title to top edge while axes draw in below; morph equations smoothly term-by-term) "
    "instead of `FadeOut`+`Write` slide cuts; spotlight active terms with `Indicate`, `Circumscribe`, or a glowing "
    "`SurroundingRectangle`. "
    "(3) Signature 3B1B glow & color-coding: lock each physical quantity to one color across the whole video "
    "(canvas `#0B101A`, crisp white `#F4EFE6`, cyan `#58C4DD`, coral `#F26D5B`, gold `#F5B756`, green `#83C167`, "
    "violet `#B589D6`). Give hero curves and dots a layered neon glow using a tiny helper: "
    "`def glow(m, c): return VGroup(m.copy().set_stroke(c, 11, opacity=0.14), m.copy().set_stroke(c, 5.5, opacity=0.3), m.set_stroke(c, 2.4, opacity=1))`. "
    "(4) Intricate mathematical motion & intuition: build coarse-to-fine intuition (`axes.get_riemann_rectangles` "
    "refining smoothly from wide bars into a continuous shaded area, or an animated ensemble of moving glowing dots "
    "building up a distribution, or `ArrowVectorField`/`StreamLines` for fields). Use persistent split-screen "
    "composition (color-coded `MathTex` pinned left/top while live `ValueTracker` + `always_redraw` curves, shaded "
    "overlap areas, moving tangent/tracker dots, and live `DecimalNumber` readouts react simultaneously on the right). "
    "Drive sweeps with smooth easing (`smooth`, `there_and_back`), `LaggedStart(..., lag_ratio=0.12)`, `AnimationGroup`, "
    "a faint `NumberPlane(background_line_style={'stroke_opacity': 0.12})` for depth, and `self.camera.frame` zoom-in "
    "with `Brace`/`CurvedArrow` callouts on the threshold or key region before pulling back. "
    "(5) Clean staging & grounding: ground every number, equation, and curve in the paper; keep every group inside "
    "frame bounds (`width <= 13.0`, `height <= 6.8`, `buff >= 0.35`, `scale_to_fit_width` when wide) so zero labels "
    "ever overlap or clip; run 30-55s across 3-5 flowing beats. "
    "(6) STRICT EQUATION & PHYSICS VERIFICATION (non-negotiable): NEVER animate a guessed, self-contradicted, or "
    "unverified fundamental equation (never punt 'check Eq. X on p. Y' to an uncertainty footnote). If a paper page "
    "defines a core equation, read that exact page first; ALWAYS verify every equation by dimensional analysis and "
    "limiting-case physics (check signs, exponents, numerator/denominator ratios, and exact symbol definitions such as "
    "molar flow vs. mass flow) before writing it into MathTex. Never invent measured values — if an illustrative curve "
    "or value is shown, label it explicitly as 'illustrative' on screen.")
MANIM_LITE = (
    "Self-contained Manim CE `class PaperExplainer(Scene):` (`from manim import *`, optional `numpy`/`math`/`scipy`); "
    "2-4 clean beats with `FadeOut` between beats.")
register(
    "manim",
    "When the user asks for a video, Manim animation, or animated explainer video about a paper or concept.",
    MANIM_RICH,
    "from manim import *\nclass PaperExplainer(Scene):\n    def construct(self):\n"
    "        self.camera.background_color = '#0F141B'\n"
    "        t = Text('Key Finding', font_size=36, color='#F4EFE6')\n"
    "        self.play(Write(t)); self.wait(1.2)",
    tiers={"rich": {"how": MANIM_RICH}, "lite": {"how": MANIM_LITE}},
)
