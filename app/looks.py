"""The look of everything the app makes from an AI's blocks (charts, diagrams, mermaid, interactive pages, slides,
Python plots): one app-owned style, for any AI backend.

    presentation  clean and professional: restrained colour, flat shapes, no glows, gradients or decorative icons
                  (the default for new creations)
    paper         journal-like: white, thin rules, a colour-blind-safe palette, serif text in pages, no decoration
    minimal       greyscale and one accent colour
    expressive    the app's earlier, livelier look: tinted cards, soft shadows, icons, gradient washes

The look is chosen three ways: Settings > Creations (the default for everything, kept in settings.json as
"look"), Style under any creation (that one only, kept in its block: "rbStyle": {"look": ...} in a chart or
diagram, a "%% rbStyle" line in mermaid, a comment in a page, "look" in a slides outline), or by saying so in the
chat ("make it look more professional", "paper style from now on"): request() reads that here, with no AI, and the
page restyles without a new answer (static/looks.js). The drawing is done by the page (static/looks.js has the
design tokens); the AI is told the current look (prompt) so what it writes itself fits it.
"""
from __future__ import annotations

import re

from . import paths

LOOKS: dict[str, dict] = {
    "presentation": {"name": "Presentation", "about": "For a talk: large type, a bold key line, a few strong colours"},
    "paper": {"name": "Paper", "about": "Journal figure: column width, small type, ticks out, thin lines"},
    "minimal": {"name": "Minimal", "about": "Greyscale and one accent, no chrome"},
    "expressive": {"name": "Expressive", "about": "Bold colour, heavy type, gradients and rounded shapes"},
}
DEFAULT = "presentation"

# Slides: the built-in themes each look allows (app/slides_design.py), and the one it uses when the deck's own kind
# (theme_for) picks one it doesn't. Expressive allows them all.
SLIDE_THEMES: dict[str, tuple[tuple[str, ...], str]] = {
    "presentation": (("lab", "conference", "minimal", "paper", "nature"), "lab"),
    "paper": (("nature", "paper", "minimal"), "nature"),
    "minimal": (("minimal",), "minimal"),
}


def valid(x) -> str | None:
    return x if isinstance(x, str) and x in LOOKS else None


def current() -> str:
    """The default look for creations (Settings > Creations)."""
    return valid(paths.load_settings().get("look")) or DEFAULT


def slide_theme(look: str | None, auto_key: str) -> str:
    """The built-in slide theme for a deck in this look: the deck's own choice when the look allows it."""
    allowed = SLIDE_THEMES.get(valid(look) or DEFAULT)
    if not allowed:
        return auto_key
    return auto_key if auto_key in allowed[0] else allowed[1]


# ---------------------------------------------------------------- what the AI is told
_PLAIN = ("Keep what you write understated and professional: no glows, neon, gradients, drop shadows, emoji or "
          "decorative icons, no dark hero banners or glass effects; plain headings (no uppercase kickers), thin rules, "
          "restrained colour (the app's palette), flat shapes and generous white space.")
_GUIDE = {
    "presentation": "The user's style for creations is Presentation (clean, professional, for a talk or a report). " + _PLAIN,
    "paper": ("The user's style for creations is Paper (for a journal paper or thesis). " + _PLAIN
              + " Prefer white backgrounds, black text, a colour-blind-safe palette and figures that print in greyscale."),
    "minimal": ("The user's style for creations is Minimal: greyscale plus one accent colour. " + _PLAIN
                + " Use colour only to mark the one thing that matters."),
    "expressive": "The user's style for creations is Expressive: a livelier look is welcome, but stay readable and accurate.",
}


def prompt(look: str | None = None) -> str:
    """The style line every AI gets with the formats (app/formats.py): pages, slides and colours it picks fit it.
    The app applies the look to what it draws either way."""
    k = valid(look) or current()
    return ("\nSTYLE: " + _GUIDE[k] + " The app restyles charts, diagrams, pages and slides itself, so never add "
            "styling (colours, fonts, sizes, \"rbStyle\") to a chart or diagram block unless the user asks for a specific "
            "colour or font. Write an ```svg figure only for what a chart or diagram block can't draw (an energy-level "
            "scheme, a geometry sketch): a viewBox about 600 wide, text 13 or larger with no font-family (the app sets "
            "it), thin black lines and at most two colours, every label at least 8 px clear of lines and other labels.")


# ---------------------------------------------------------------- "make it look more professional"
_LOOK_WORDS: tuple[tuple[str, str], ...] = (  # the first that matches wins: the specific looks first
    ("expressive", r"more (?:colou?rful|vibrant|expressive|playful|fun|lively|eye-?catching)|flashier|expressive (?:look|style)"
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
