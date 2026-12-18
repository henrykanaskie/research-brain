"""The look of everything the app makes from an AI's blocks (charts, diagrams, mermaid, interactive pages, slides,
Python plots): one app-owned style, for any AI backend.

    presentation  clean and professional: restrained colour, flat shapes, no glows, gradients or decorative icons
                  (the default for new creations)
    paper         journal-like: white, thin rules, a colour-blind-safe palette, serif text in pages, no decoration
    minimal       no chrome: no axis lines, ticks or gridlines, light type, grey hairline diagrams
    expressive    the app's earlier, livelier look: tinted cards, soft shadows, icons, gradient washes

The look is chosen three ways: Settings > Creations (the default for everything, kept in settings.json as
"look"), Style under any creation (that one only, kept in its block: "rbStyle": {"look": ...} in a chart or
diagram, a "%% rbStyle" line in mermaid, a comment in a page, "look" in a slides outline), or by saying so in the
chat ("make it look more professional", "paper style from now on"): request() reads that here, with no AI, and the
page restyles without a new answer (static/looks.js). The drawing is done by the page (static/looks.js has the
design tokens); the AI is told the current look (prompt) so what it writes itself fits it. A chart's series have the
same colours in every look: one tested colour-blind-safe palette (static/figures.js PAL).

The project style (project()): one record for the whole library, kept with it ("projStyle" in state/ui.json, written
by static/looks.js): the look, the journal the figures are for and the slide theme of new decks. Locked, it is the
look in force (in_force()), the theme of new decks (app/slides_design.py theme_for) and what the AI is told.
"""
from __future__ import annotations

import json
import re

from . import paths

LOOKS: dict[str, dict] = {
    "presentation": {"name": "Presentation", "about": "For a talk: large type, a bold key line, light gridlines"},
    "paper": {"name": "Paper", "about": "Journal figure: column width, small type, ticks out, thin lines"},
    "minimal": {"name": "Minimal", "about": "No chrome: no axis lines or gridlines, light type"},
    "expressive": {"name": "Expressive", "about": "Bold colour, heavy type, gradients and rounded shapes"},
}
DEFAULT = "presentation"

# Slides: the built-in themes each look allows (app/slides_design.py), and the one it uses when the deck's own kind
# (theme_for) picks one it doesn't. No theme belongs to two looks that would then show the same deck: Expressive
# allowed them all, so an ordinary deck was Lab in Expressive as in Presentation and choosing the style changed
# nothing (the owner, 2026-12-15: "the different styles STILL don't work"). Its themes are the livelier ones.
SLIDE_THEMES: dict[str, tuple[tuple[str, ...], str]] = {
    "presentation": (("lab", "conference", "minimal", "paper", "nature"), "lab"),
    "paper": (("nature", "paper", "minimal"), "nature"),
    "minimal": (("minimal",), "minimal"),
    "expressive": (("gradient", "chalk", "blueprint"), "gradient"),
}


def valid(x) -> str | None:
    return x if isinstance(x, str) and x in LOOKS else None


# ---------------------------------------------------------------- the project style (one for the library)
THEME_NAMES = {"lab": "Lab", "conference": "Conference", "minimal": "Minimal", "paper": "Paper", "blueprint": "Blueprint",
               "nature": "Nature", "gradient": "Gradient", "chalk": "Chalk"}  # app/slides_design.py THEMES
_VENUES = {"aiaa": "AIAA", "agu": "AGU", "nature": "Nature", "science": "Science", "ieee": "IEEE"}  # static/figures.js VENUES
_COLS = {"single": "one column", "double": "two columns", "full": "full width"}


def project() -> dict | None:
    """The library's project style when one is locked: {"look", "target": {"venue", "col"} | None, "theme": a
    built-in slide theme | None}. None when there is none or it is unlocked."""
    try:
        d = json.loads((paths.resolve().vault / "state" / "ui.json").read_text(encoding="utf-8")).get("projStyle")
    except (OSError, ValueError, AttributeError):
        return None
    if not isinstance(d, dict) or d.get("locked") is not True or not valid(d.get("look")):
        return None
    t = d.get("target") if isinstance(d.get("target"), dict) else {}
    venue, col = t.get("venue"), t.get("col")
    ok = isinstance(venue, str) and venue in _VENUES and isinstance(col, str) and col in _COLS
    theme = d.get("theme")
    return {"look": d["look"], "target": {"venue": venue, "col": col} if ok else None,
            "theme": theme if isinstance(theme, str) and theme in THEME_NAMES else None}


def current() -> str:
    """The default look for creations (Settings > Creations)."""
    return valid(paths.load_settings().get("look")) or DEFAULT


def in_force() -> str:
    """The look creations are made in: the project's when one is locked, else the default."""
    p = project()
    return p["look"] if p else current()


def slide_theme(look: str | None, auto_key: str) -> str:
    """The built-in slide theme for a deck in this look: the deck's own choice when the look allows it."""
    allowed = SLIDE_THEMES.get(valid(look) or DEFAULT)
    if not allowed:
        return auto_key
    return auto_key if auto_key in allowed[0] else allowed[1]


# ---------------------------------------------------------------- what the AI is told
_PLAIN = ("Keep UI chrome, charts, diagrams and slides understated and professional: no glows, neon, gradients, drop "
          "shadows, emoji or decorative icons, no dark hero banners or glass effects; plain headings (no uppercase "
          "kickers), thin rules, restrained colour (the app's palette), flat shapes and generous white space. "
          "(This restraint does NOT restrict custom ```svg scientific illustrations or figures, which may use "
          "gradients, shading, hatching, depth, and rich colour coding whenever they make the physical system clearer.)")
# what the app draws, the same in every style: said so the AI never describes or picks colours of its own
_PALETTE = (" In every style the app draws a chart's series in one tested colour-blind-safe palette, with a dash and a "
            "marker for each series, so they also tell apart in greyscale.")
_GUIDE = {
    "presentation": ("The user's style for creations is Presentation (clean, bold, high-contrast graphics for a talk or "
                     "report). " + _PLAIN),
    "paper": ("The user's style for creations is Paper (for a journal paper or thesis). " + _PLAIN
              + " Figures are drawn as journal figures: small regular type, black axes with ticks out, thin lines, no "
                "gridlines, on white; custom ```svg figures follow a crisp Nature/Science/APS technical plate "
                "aesthetic with fine precise linework and disciplined academic colour coding."),
    "minimal": ("The user's style for creations is Minimal: no chrome (no axis lines, ticks or gridlines), light type and "
                "grey hairline diagrams. " + _PLAIN
                + " Custom ```svg figures follow Swiss/Tufte restraint: hairline geometry, generous negative space, and "
                  "muted neutrals with at most one deliberate focal colour."),
    "expressive": ("The user's style for creations is Expressive (visually artistic, editorial scientific illustration "
                   "in the vein of Scientific American, Quanta Magazine, or a museum exhibit). Make figures and slide "
                   "visuals genuinely artistic and visually striking, never bland or clinical: use rich multi-stop "
                   "<linearGradient> and <radialGradient> lighting and atmospheric depth, subtle soft <filter> glows "
                   "or drop shadows where physically evocative, sculpted 3D shading, fine texture (hatching, stippling, "
                   "translucent layers, luminous particles/ribbons), expressive colour harmony (deep indigos, luminous "
                   "cyans, warm ambers/corals, softly tinted editorial backdrops), and bold editorial typography, "
                   "while staying 100% physically accurate and readable."),
}


def prompt(look: str | None = None) -> str:
    """The style line every AI gets with the formats (app/formats.py): pages, slides and colours it picks fit it.
    The app applies the look to what it draws either way."""
    p = project()
    k = valid(look) or (p["look"] if p else current())
    return ("\nSTYLE: " + _GUIDE[k] + _PALETTE + _project_line(p) + " The app restyles charts, diagrams, pages and slides itself, so never add "
            "styling (colours, fonts, sizes, \"rbStyle\") to a chart or diagram block unless the user asks for a specific "
            "colour or font. For ```svg figures, leave font-family unset (so the app sets crisp type) and keep every "
            "label well clear of lines and other labels; follow the figure brief for canvas size, detail, shading and "
            "colour richness.")


def _project_line(p: dict | None) -> str:
    """The locked project style, for the AI: it is fixed, so the AI stops choosing or offering styles itself."""
    if not p:
        return ""
    t = p.get("target")
    journal = f"figures sized for {_VENUES[t['venue']]}, {_COLS[t['col']]}" if t else "no journal size"
    theme = f"slides in the {THEME_NAMES[p['theme']]} theme" if p.get("theme") else "the slide theme the app picks for that style"
    return (f" PROJECT STYLE (locked by the user for everything in this library): the {LOOKS[p['look']]['name']} style, "
            f"{journal}, {theme}. It is fixed: do not choose, suggest or change a style, slide theme, journal size, "
            "colours or fonts yourself, do not write \"look\" or \"template\" in a slides outline, and if the user asks for "
            "another style say the project style is locked and can be changed or unlocked in Settings, Creations.")


# ---------------------------------------------------------------- "make it look more professional"
_LOOK_WORDS: tuple[tuple[str, str], ...] = (  # the first that matches wins: the specific looks first
    ("expressive", r"more (?:colou?rful|vibrant|expressive|artistic|editorial|cinematic|dramatic|playful|fun|lively|eye-?catching)|"
                   r"visually artistic|artistic (?:look|style|figures?)|editorial (?:look|style)|"
                   r"(?:scientific american|quanta) (?:look|style)|flashier|expressive (?:look|style)"
                   r"|(?:go|switch) back to the (?:old|original|colou?rful) (?:look|style)"),
    ("minimal", r"minimal(?:ist)?\b|monochrome|black(?: and |-|&)white|gr[ae]yscale|less colou?r(?:ful)?|fewer colou?rs|one colou?r"),
    ("paper", r"paper[- ]style|(?:for|like|in) an? (?:journal|paper|publication|manuscript|thesis|dissertation|article)"
              r"|journal[- ](?:style|ready|quality|figure)|publication[- ](?:style|ready|quality)|print[- ]ready|academic (?:look|style)"
              r"|(?:look|style) (?:of|for) (?:a |an )?(?:journal|paper|publication|thesis)|camera[- ]ready"),
    ("presentation", r"(?:more |look |looks? |less )?professional|presentation[- ]style|(?:for|in) an? (?:talk|presentation|report|meeting)"
                     r"|more subtle|subtler|less flashy|less (?:ai|futuristic|fancy|busy|loud|garish|techy|sci-?fi)|tone(?:d)? (?:it |them )?down"
                     r"|understated|more (?:sober|restrained|serious|corporate|plain|neutral|classic|elegant|polished|clean)|cleaner|simpler look"
                     r"|less (?:ai-?looking|over-?designed|decorated)|robust look|no (?:glows?|gradients?|neon)"),
)
_STYLE_CUE = re.compile(r"\b(make|making|made|style|styled|restyle|look|looks|looking|look's|design|theme|change|switch|use|"
                        r"turn|give|redo|keep|should|want|prefer|tone|toned|less|more|it|them|this|these|those|everything|all|please|instead|"
                        r"version|too|now)\b", re.I)
# asking for something new ("can you plot this for a paper?") is a request for the AI, not a restyle
_NEW = re.compile(r"\b(plot|draw|graph|generate|build|create|write|summari[sz]e|explain|compare|calculate|compute|list|find|"
                  r"analy[sz]e|outline|draft)\b|\bmake (?:me )?(?:a|an|some|the following)\b", re.I)
_ALL = re.compile(r"\b(from now on|going forward|always|by default|as (?:the |my )?default|in general|every ?thing|"
                  r"all (?:of )?(?:my |the |your )?(?:figures?|charts?|creations?|diagrams?|slides?|decks?|pages?|plots?|graphs?|visuals?|outputs?|things)|"
                  r"every (?:figure|chart|creation|diagram|deck|page|plot|graph|time))\b", re.I)
# a style request that also asks for new content goes to the AI (it is told the look there)
_MORE = re.compile(r"\b(and|then|also|plus)\s+(add|remove|delete|include|plot|draw|show|change the (?:data|values|labels?|title|axis)|"
                   r"explain|rewrite|write|fix|compute|calculate|split|merge|use (?:a |the )?(?:log|different data))\b", re.I)
_QUESTION = re.compile(r"^\s*(what|why|how|when|where|who|which|does|do|is|are|can you explain|tell me)\b(?!.*\b(make|look|style)\b)", re.I)


def request(text: str) -> dict | None:
    """{"look", "scope"} when the message only asks for a different look ("make it look more professional", "paper
    style for all my figures"); scope is "all" (the default from now on) or "this" (the creations in the last
    answer). None for anything else, which goes to the AI as usual."""
    t = re.sub(r"\s+", " ", str(text or "")).strip()
    if not t or len(t) > 220 or len(t.split()) > 28 or "```" in t:
        return None
    if _MORE.search(t) or _NEW.search(t) or (_QUESTION.search(t) and t.rstrip().endswith("?")):
        return None
    look = next((k for k, pat in _LOOK_WORDS if re.search(r"(?<![\w-])(?:" + pat + r")(?![\w-])", t, re.I)), None)
    if not look or not _STYLE_CUE.search(t):
        return None
    return {"look": look, "scope": "all" if _ALL.search(t) else "this"}
