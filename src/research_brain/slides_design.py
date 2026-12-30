"""The design of a deck: built-in themes, the plan of the deck and each slide's drawing.

The AI only supplies content (an outline: see app/slides.py normalize). The app makes it look designed, the same for
every AI agent, so a small local model's outline comes out as well dressed as a big model's:

  plan(outline)          the deck as it will be shown: an outline slide may become a big-number, two-column,
                         process or table slide when its content says so, the content check repairs what would not
                         lay out well and scores every slide (app/slides_lint.py), and a deck without them gets a
                         title slide, an agenda, a references slide and a closing slide.
                         Every planned slide says which outline slide it came from ("src", None when added here).
  render(slide, theme)   one slide as drawing primitives (boxes, text, lines, pictures, tables) in fractions of the
                         slide, with type sizes in points (a 16:9 slide is 960 x 540 pt). The page draws the same
                         primitives for the preview (static/slides.js) and app/slides.py puts them in the .pptx,
                         so what you see is what you download.

One design system (app/slides_system.py) is under every slide: a 12-column grid with fixed margins and gutters that
each layout places its boxes on, one type scale (a slide's title is always larger than its text), text measured in
its own font, content set in the middle of the space it has, and every text checked against what is under it.
Text is fitted the way a designer would: the biggest size of the scale that fits the box (measured with the font
itself: the built-in themes' fonts are the app's own, and a font the user picked that isn't on this computer is
estimated from its average character width), then the list is split
over slides rather than shrunk below the smallest.
"""
from __future__ import annotations

import math
import re

from . import slides_fonts as Fo
from . import slides_math as Mx
from . import slides_system as G

W, H = G.W, G.H  # a 13.333 x 7.5 in slide, in points

# The built-in themes are set in the fonts the app carries (app/slides_fonts.py, static/slidefonts): the preview
# loads them from the app, the layout measures with them and the .pptx embeds them, so a deck is the same in all
# three. Each stack: the font, the symbols font for the maths characters it lacks, then the computer's own.
SANS_FONT, SERIF_FONT, MONO_FONT = Fo.SANS_FONT, Fo.SERIF_FONT, Fo.MONO_FONT
SANS = Fo.bundled_css(SANS_FONT)
SERIF = Fo.bundled_css(SERIF_FONT)
MONO = Fo.bundled_css(MONO_FONT)

# Each theme: colours, fonts (the name written in the file, and the stack the preview uses), and its manner.
THEMES: dict[str, dict] = {
    "lab": {
        "name": "Lab", "about": "Clean and light, with a blue accent",
        "bg": "#FFFFFF", "surface": "#F2F5F9", "ink": "#18212B", "muted": "#5B6777", "accent": "#1F5FAD",
        "accent2": "#E08A3C", "rule": "#D8DFE8", "on_accent": "#FFFFFF", "deep": "#143F78",
        "head": (SANS_FONT, SANS), "body": (SANS_FONT, SANS), "head_bold": True,
        "title_bg": "accent", "section_bg": "accent", "closing_bg": "accent", "header": "bar",
        "field": ("accent", "deep"), "stat_field": True,
    },
    "conference": {
        "name": "Conference", "about": "Bold dark title slides, a dark header band",
        "bg": "#FFFFFF", "surface": "#F1F3F7", "ink": "#0E1726", "muted": "#566175", "accent": "#E8A33A",
        "accent2": "#3FA7B5", "rule": "#D7DCE5", "on_accent": "#0E1726", "dark": "#0E1726", "dark2": "#1A2840",
        "on_dark": "#FFFFFF", "on_dark_muted": "#B9C4D6",
        "head": (SANS_FONT, SANS), "body": (SANS_FONT, SANS), "head_bold": True,
        "title_bg": "dark", "section_bg": "dark", "closing_bg": "dark", "header": "band",
        "field": ("dark", "dark2"), "stat_field": True,
    },
    "minimal": {
        "name": "Minimal", "about": "Lots of white space, serif titles",
        "bg": "#FFFFFF", "surface": "#F6F6F4", "ink": "#141414", "muted": "#707070", "accent": "#141414",
        "accent2": "#9A9A9A", "rule": "#DADADA", "on_accent": "#FFFFFF",
        "head": (SERIF_FONT, SERIF), "body": (SANS_FONT, SANS), "head_bold": False,
        "title_bg": "bg", "section_bg": "bg", "closing_bg": "bg", "header": "none", "editorial": True,
    },
    "paper": {
        "name": "Paper", "about": "Academic and figure-forward, warm paper and a burgundy accent",
        "bg": "#FBF9F4", "surface": "#F2EEE4", "ink": "#23211D", "muted": "#6B6457", "accent": "#8C1D1D",
        "accent2": "#2F5D50", "rule": "#D9D1C1", "on_accent": "#FFFFFF",
        "head": (SERIF_FONT, SERIF), "body": (SANS_FONT, SANS), "head_bold": False,
        "title_bg": "bg", "section_bg": "surface", "closing_bg": "bg", "header": "rule", "figure_forward": True,
        "strip": True,
    },
    # technical: a drafting grid on navy for title, section and closing slides, a faint grid on content slides, square
    # process nodes, outlined cards, monospace tags and "03 / 12" slide numbers
    "blueprint": {
        "name": "Blueprint", "about": "Technical: a drafting grid, cyan on navy, monospace tags",
        "bg": "#F5F8FB", "surface": "#E8F0F6", "ink": "#0E2238", "muted": "#4D6278", "accent": "#1597C4",
        "accent2": "#E6A23C", "rule": "#C9D7E4", "on_accent": "#FFFFFF", "dark": "#0B2545", "dark2": "#123563",
        "on_dark": "#FFFFFF", "on_dark_muted": "#9FC3DD", "grid_dark": "#1A3D66", "grid_light": "#E3EBF2",
        "head": (SANS_FONT, SANS), "body": (SANS_FONT, SANS), "mono": (MONO_FONT, MONO), "head_bold": True,
        "title_bg": "dark", "section_bg": "dark", "closing_bg": "dark", "header": "blueprint",
        "field": ("dark", "dark2"), "motif": "grid", "card": "outline", "node": "square", "footer": "fraction",
        "stat_field": True, "figure_on": "bg",
    },
    # journal-style: white, a generous serif, thin rules and a small kicker over each title, figures large
    "nature": {
        "name": "Nature", "about": "Journal-style: generous serif, thin rules, figure-forward",
        "bg": "#FFFFFF", "surface": "#F3F5F2", "ink": "#1A1D1B", "muted": "#5E6661", "accent": "#0F6B5E",
        "accent2": "#B5651D", "rule": "#CFD6D1", "on_accent": "#FFFFFF",
        "head": (SERIF_FONT, SERIF), "body": (SERIF_FONT, SERIF), "head_bold": False,
        "title_bg": "bg", "section_bg": "bg", "closing_bg": "bg", "header": "kicker", "figure_forward": True,
        "motif": "rules", "card": "rule", "node": "numeral",
    },
    # modern: soft violet, blue and teal gradients on title, section and big-number slides, rounded cards, glowing orbs
    "gradient": {
        "name": "Gradient", "about": "Modern: soft gradients, rounded cards, glowing shapes",
        "bg": "#FFFFFF", "surface": "#F3F2FB", "ink": "#1B1A33", "muted": "#5D5B78", "accent": "#5B4BDB",
        "accent2": "#14A3A8", "rule": "#E1DEF3", "on_accent": "#FFFFFF", "deep": "#2874D2",
        "on_dark": "#FFFFFF", "on_dark_muted": "#E2E0FA",
        "head": (SANS_FONT, SANS), "body": (SANS_FONT, SANS), "head_bold": True,
        "title_bg": "accent", "section_bg": "accent", "closing_bg": "accent", "header": "pill",
        "field": ("accent", "deep"), "stops": ["#5B4BDB", "#2874D2", "#14A3A8"], "motif": "glow", "card": "soft", "tint": "#8C85EE",
        "node": "glow", "stat_field": True,
    },
    # dark academic: a blackboard, chalk-white type, warm yellow and coral chalk, hand-drawn underlines and rings
    "chalk": {
        "name": "Chalk", "about": "Dark academic: a blackboard, warm chalk colours, hand-drawn accents",
        "bg": "#263330", "surface": "#2F3E3A", "ink": "#F1EDE2", "muted": "#B9BBAE", "accent": "#F2C14E",
        "accent2": "#EE8B74", "rule": "#4C5D58", "on_accent": "#263330", "dark": "#1F2A27",
        "on_dark": "#F1EDE2", "on_dark_muted": "#B9BBAE",
        "head": (SANS_FONT, SANS), "body": (SANS_FONT, SANS), "head_bold": True,
        "title_bg": "bg", "section_bg": "bg", "closing_bg": "bg", "header": "chalk", "motif": "chalk",
        "card": "board", "node": "ring", "figure_on": "surface",
    },
}
DEFAULT_THEME = "lab"
NEW_DRAWN = ("stat", "table", "process", "image", "timeline", "matrix")  # on an uploaded template these are drawn under its own title
THEME_IDS = tuple("@" + k for k in THEMES)


# What a deck is for, read from its title, subtitle and first slides: the look that suits it (a talk is dark and bold,
# a journal club warm and academic, a thesis review editorial, a group meeting clean). The user can change it.
# what the menu says the theme was chosen for ("Minimal, chosen for a thesis review")
_DECK_KIND_NAMES = {"paper": "a journal club", "minimal": "a thesis or committee review", "conference": "a talk",
                    "lab": "a group meeting", "chalk": "a lecture or class", "blueprint": "a technical design review",
                    "gradient": "a pitch or a public talk", "nature": "a results summary"}
_DECK_KINDS = (  # the first that matches wins: the more specific kinds come first
    ("paper", r"journal club|reading group|paper discussion|literature review"),
    ("minimal", r"thesis|dissertation|committee|qualif|prospectus|progress review|proposal defen[cs]e|defen[cs]e"),
    ("chalk", r"\blecture\b|\bclass\b|\bcourse\b|tutorial|teaching|\bseminar series\b|recitation"),
    ("blueprint", r"design review|architecture review|engineering review|system design|technical review|test plan|\bCDR\b|\bPDR\b"),
    ("gradient", r"\bpitch\b|outreach|public talk|demo day|investor|showcase|science communication|general audience"),
    ("nature", r"results summary|manuscript|research summary|findings summary|paper summary"),
    ("conference", r"conference|symposium|workshop|keynote|invited talk|\btalk\b|seminar|colloquium|AIAA|\bAPS\b|IEPC|\bJPC\b|poster"),
    ("lab", r"group meeting|lab meeting|weekly|update|stand-?up|check-?in"),
)


def theme_for(outline: dict | None) -> str:
    """The built-in theme for this kind of deck (see _DECK_KINDS; Lab when nothing says), within the deck's look
    (its own, else Settings > Creations: app/looks.py): Paper and Minimal decks are never Gradient or Chalk."""
    from . import looks
    o = outline or {}
    p = looks.project()  # a locked project style names the theme of every deck without a look of its own
    if p and p["theme"] and not o.get("look"):
        return p["theme"]
    return looks.slide_theme(o.get("look") or looks.in_force(), _theme_for_kind(o))


def _theme_for_kind(o: dict) -> str:
    slides = o.get("slides") or []
    text = " ".join(str(x) for x in [o.get("title"), o.get("subtitle"), o.get("kind"), o.get("for")] if x)
    if slides and isinstance(slides[0], dict):
        text += " " + " ".join(str(slides[0].get(k) or "") for k in ("title", "subtitle"))
    for key, pat in _DECK_KINDS:
        if re.search(pat, text, re.I):
            return key
    return DEFAULT_THEME


def theme_reason(outline: dict | None) -> str:
    """What kind of deck theme_for saw ("a talk"), '' when nothing said and Lab is just the default; "your Paper
    style" when the look (app/looks.py) chose instead."""
    o = outline or {}
    from . import looks
    p = looks.project()
    if p and p["theme"] and not o.get("look"):
        return "this project"  # "Nature, chosen for this project": the locked project style (app/looks.py)
    if theme_for(o) != _theme_for_kind(o):
        return "your style"  # the look of creations (app/looks.py) chose it: "Nature, chosen for your style"
    slides = o.get("slides") or []
    text = " ".join(str(x) for x in [o.get("title"), o.get("subtitle"), o.get("kind"), o.get("for")] if x)
    if slides and isinstance(slides[0], dict):
        text += " " + " ".join(str(slides[0].get(k) or "") for k in ("title", "subtitle"))
    for key, pat in _DECK_KINDS:
        if re.search(pat, text, re.I):
            return _DECK_KIND_NAMES.get(key, "")
    return ""


def theme_key(tid: str | None) -> str | None:
    """'lab' for "@lab"; None when tid isn't a built-in theme."""
    if isinstance(tid, str) and tid.startswith("@") and tid[1:] in THEMES:
        return tid[1:]
    return None


def theme_info(key: str) -> dict:
    t = THEMES.get(key) or THEMES[DEFAULT_THEME]
    return {"key": key, "name": t["name"], "about": t["about"], "colors": {k: v for k, v in t.items() if isinstance(v, str) and v.startswith("#")},
            "fonts": {"head": t["head"][0], "body": t["body"][0], "head_css": t["head"][1], "body_css": t["body"][1]}}


# ---------------------------------------------------------------- text measurement (app/slides_system.py)
def lines_for(text: str, size: float, width_pt: float, css: str, bold: bool = False) -> int:
    """The lines text wraps to in width_pt, measured with the font itself (estimated when it isn't on this computer)."""
    return G.lines(text, size, width_pt, css, bold)


def text_height(paras: list[dict], width_pt: float) -> float:
    return G.text_height(paras, width_pt, SANS)


def fit(make, width_pt: float, height_pt: float, hi: float, lo: float):
    """(size, paras) for the biggest size of the type scale in [lo, hi] at which make(size) fits the box, else
    (None, make(lo))."""
    for s in G.steps(hi, lo):
        paras = make(s)
        if text_height(paras, width_pt) <= height_pt:
            return s, paras
    return None, make(lo)


def one_line(text: str, css: str, bold: bool, width_pt: float) -> float:
    """The largest size at which text stays on one line in width_pt: a big number never breaks ("~9 / GHz")."""
    return width_pt * G.SAFE / max(0.01, G.width(text or "", 1.0, css, bold))



# ---------------------------------------------------------------- planning the deck
NUM = re.compile(r"^\s*(?P<num>(?:[~≈<>]\s*)?[+-−]?\d[\d.,]*\s*(?:%|x|×|-?fold|kHz|MHz|GHz|Hz|K|eV|keV|ms|µs|us|ns|s|mN|N|kW|W|kV|V|mA|A|mm|cm|km|m|kg|g|h|min|days?|hours?|years?|percent|pp)?)(?P<rest>.*)$")
PROCESS_WORDS = re.compile(r"\b(pipeline|workflow|process|steps?|timeline|roadmap|procedure|method|plan|schedule|milestones?)\b", re.I)
CAP_LINES = 8  # never more than this many top-level bullets on one slide
RESULT_WORDS = re.compile(r"\b(results?|findings?|headline|key|main|outcome|takeaways?|impact|bottom line)\b", re.I)
BIG = re.compile(r"(?<![\w.])[+-]?\d+(?:[.,]\d+)?\s*(?:%|x\b|×|-?fold\b|times\b)")


def _num_split(text: str):
    """("42 %", "lower oscillation amplitude") when text opens with a prominent number, else None."""
    m = NUM.match(text or "")
    if not m:
        return None
    num, rest = m.group("num").strip(), m.group("rest").strip(" :,-–—")
    if not rest or len(num) > 14 or not re.search(r"\d", num):
        return None
    if re.match(r"^\d{4}$", num.strip()):  # a year opens a sentence: not a statistic
        return None
    return num, rest


def _flat(items) -> list[str]:
    out = []
    for it in items or []:
        if isinstance(it, str):
            out.append(it)
        else:
            out.extend(x for x in it if isinstance(x, str))
    return out


def _tops(items) -> list[tuple[str, list[str]]]:
    """[(top-level bullet, its sub-bullets)]."""
    out: list[tuple[str, list[str]]] = []
    for it in items or []:
        if isinstance(it, str):
            out.append((it, []))
        elif out:
            out[-1][1].extend(x for x in it if isinstance(x, str))
        else:
            out.append(("", [x for x in it if isinstance(x, str)]))
    return out


def upgrade(s: dict) -> dict:
    """A bullets slide whose content says it is something else becomes that: one key number -> big number; two
    points each with their own list -> two columns; short steps under a process-like title -> process; rows of
    "a | b | c" -> a table. The outline itself is not changed."""
    if s.get("layout") != "bullets":
        return s
    items = s.get("bullets") or []
    tops = _tops(items)
    flat = _flat(items)
    title = s.get("title") or ""
    # rows of cells
    if len(flat) >= 2 and all(x.count("|") >= 1 for x in flat):
        rows = [[c.strip() for c in x.strip().strip("|").split("|")] for x in flat]
        n = max(len(r) for r in rows)
        if 2 <= n <= 6:
            rows = [r + [""] * (n - len(r)) for r in rows]
            return {**s, "layout": "table", "columns": rows[0], "rows": rows[1:], "auto": "table"}
    # one key number
    if 1 <= len(tops) <= 3 and not any(subs for _, subs in tops):
        first = _num_split(tops[0][0])
        # a result, not a specification: "4x smaller oscillation" or "27% lower", or any number under a results-like
        # title ("1.5 kW xenon thruster" on a Method slide stays a bullet)
        if first and not (re.search(r"(%|x|×|fold|times|percent|pp)\s*$", first[0]) or RESULT_WORDS.search(title)):
            first = None
        if first and len(tops[0][0]) <= 90:
            return {**s, "layout": "stat", "stat": first[0], "label": first[1],
                    "bullets": [t for t, _ in tops[1:]], "auto": "stat"}
    # a result stated in a sentence ("Amplitude reduced by 75% at 18% duty") under a result-like title: its number
    # becomes the big number, the sentence its label (what weaker models write instead of a big-number slide)
    if 1 <= len(tops) <= 2 and not any(subs for _, subs in tops) and RESULT_WORDS.search(title):
        m = BIG.search(tops[0][0])
        if m and len(tops[0][0]) <= 110:
            return {**s, "layout": "stat", "stat": m.group(0).strip(), "label": tops[0][0],
                    "bullets": [t for t, _ in tops[1:]], "auto": "stat"}
    # two parallel lists
    if len(tops) == 2 and all(len(subs) >= 2 for _, subs in tops) and all(len(h) <= 60 for h, _ in tops):
        return {**s, "layout": "two-column", "left_title": tops[0][0], "left": tops[0][1],
                "right_title": tops[1][0], "right": tops[1][1], "auto": "two-column"}
    # a process: short steps
    if 3 <= len(tops) <= 6 and not any(subs for _, subs in tops) and PROCESS_WORDS.search(title) \
            and all(len(t) <= 70 for t, _ in tops):
        return {**s, "layout": "process", "steps": [{"title": t, "text": ""} for t, _ in tops], "auto": "process"}
    return s


def plan(outline: dict, cite_label=None, auto_structure: bool = True) -> list[dict]:
    """The deck as shown and saved (see the module docstring)."""
    label = cite_label or (lambda c: c)
    out: list[dict] = []
    srcs = outline.get("slides") or []
    # the content check (app/slides_lint.py): empty slides go, long points are shortened (whole in the notes), a
    # one-point slide joins its neighbour, and a long list is tightened, then set in two columns, and only then
    # continued on as few slides as it needs
    from . import slides_lint as L
    from . import slides_mimic as Mi
    out = L.repair(srcs, Mi.same_kind(outline, upgrade), CAP_LINES)  # (a deck that mimics an old one keeps to its kinds)
    for p in out:  # how each figure slide is arranged: what the outline says, else from what the slide holds
        if p.get("layout") == "figure":
            p["figure_layout"] = figure_layout(p)
    # the talk's skeleton (app/slides_skeleton.py): backup slides leave the talk here and come back after its closing
    # slide, with the slides a deck over its budget has to give up
    from . import slides_skeleton as Sk
    out, back, divider = Sk.split(out)
    sk = Sk.get(Sk.named(outline.get("skeleton")))
    if not auto_structure or not out:
        return L.finish(Sk.enforce(out, back, divider, outline))
    # a deck that mimics an old one (app/slides_mimic.py): an outline or a closing slide only when the old deck has one
    old = Mi.structure(outline)
    # a deck needs a beginning and an end; weaker models often leave them out
    if out[0]["layout"] != "title" and outline.get("title"):
        out.insert(0, {"layout": "title", "title": outline["title"], "subtitle": "", "src": None, "auto": "title",
                       "notes": ""})
    has = {p["layout"] for p in out}
    sections = [p for p in out if p["layout"] == "section"]
    content = [p for p in out if p["layout"] not in ("title", "section", "closing", "agenda", "references")]
    want_agenda = (len(sections) >= 2 and len(content) >= 5) if old is None else (old["outline"] and len(content) >= 3)
    if "agenda" not in has and want_agenda and not (sk and sk.get("no_agenda")):
        at = 1 if out[0]["layout"] == "title" else 0
        out.insert(at, {"layout": "agenda", "title": "Outline", "bullets": [p.get("title", "") for p in (sections if len(sections) >= 2 else content[:7])],
                        "src": None, "auto": "agenda", "notes": ""})
    cites: list[str] = []
    # a paper whose figure a slide shows is in the references with its full reference (app/slides_paperfig.py)
    full = outline.get("paper_refs") if isinstance(outline.get("paper_refs"), dict) else {}
    for p in out:
        for c in p.get("cite") or []:
            m = re.search(r"\[\[([^\]|]+)", str(c))
            lab = full.get(f"[[{m.group(1).strip()}]]") if m else None
            if not lab:
                lab = str(label(c))[:1000]
                lab = re.sub(r",?\s*(p\.|pp\.|§)\s*[\w.–-]+$", "", lab).strip()
            if lab and lab not in cites:
                cites.append(lab)
    for p in out:  # the deck's own references slide: the figure's paper joins it
        if p["layout"] == "references" and full:
            have_refs = " ".join(str(b) for b in p.get("bullets") or [])
            p["bullets"] = list(p.get("bullets") or []) + [r for r in full.values() if r not in have_refs]
    end_at = len(out)
    if out[-1]["layout"] != "closing" and (len(out) >= 4 if old is None else old["closing"]):
        out.append({"layout": "closing", "title": "Questions?", "subtitle": outline.get("title", ""), "src": None,
                    "auto": "closing", "notes": ""})
    else:
        end_at = len(out) - 1 if out[-1]["layout"] == "closing" else len(out)
    if "references" not in has and (len(cites) >= 2 or (full and cites)):
        out[end_at:end_at] = L.split_refs({"layout": "references", "title": "References", "bullets": cites, "src": None,
                                           "auto": "references", "notes": ""})
    _fill_to(out, outline, agenda=not (sk and sk.get("no_agenda")) and (old is None or old["outline"]))
    out = Sk.enforce(out, back, divider, outline)
    Sk.review(out, outline)
    out = L.finish(out)
    if old is not None:
        Mi.lint(out, outline)  # a slide much fuller than the old deck's usual one is flagged
    return out


def _fill_to(out: list[dict], outline: dict, agenda: bool = True) -> None:
    """Asked for N slides and the outline is shorter (small models stop early): the structure a talk of that length
    has, built from what is there and never invented: an outline slide after the title, and a "Key takeaways"
    slide before the end from each content slide's first point."""
    try:
        asked = int(outline.get("asked") or 0)
    except (TypeError, ValueError):
        return
    if not (3 <= asked <= 60) or len(out) >= asked:
        return
    layouts = {p["layout"] for p in out}
    content = [p for p in out if p["layout"] not in ("title", "section", "closing", "agenda", "references")]
    if agenda and "agenda" not in layouts and len(content) >= 3 and len(out) < asked:
        at = 1 if out and out[0]["layout"] == "title" else 0
        out.insert(at, {"layout": "agenda", "title": "Outline", "bullets": [p.get("title", "") for p in content][:7],
                        "src": None, "auto": "agenda", "notes": ""})
    firsts = []
    for p in content:
        tops = _tops(p.get("bullets") or [])
        if tops and tops[0][0]:
            firsts.append(tops[0][0])
        elif p.get("big") or p.get("value"):
            firsts.append(f"{p.get('big') or p.get('value')}: {p.get('title', '')}".strip(": "))
    if len(out) < asked and len(firsts) >= 3 and not any(p.get("auto") == "takeaways" for p in out):
        end = len(out)
        while end and out[end - 1]["layout"] in ("closing", "references"):
            end -= 1
        out.insert(end, {"layout": "bullets", "title": "Key takeaways", "bullets": firsts[:5], "src": None,
                         "auto": "takeaways", "notes": ""})


# ---------------------------------------------------------------- drawing
def _rng(t: dict, kind: str, hi: float, lo: float) -> tuple[float, float]:
    """The sizes text of a kind is fitted between: the user's size exactly when they asked for one (app/slidetype.py)."""
    if not t.get("_type"):
        return hi, lo
    from .slidetype import fixed
    return fixed(t, kind, hi, lo)


def _c(t: dict, key: str) -> str:
    v = t.get(key)
    return v if isinstance(v, str) and v.startswith("#") else t["ink"]


def _para(text, size, t, *, font="body", color=None, bold=False, italic=False, align="l", bullet=None, level=0,
          after=0.0, line=1.15):
    name, css = t["head"] if font == "head" else t["body"]
    p = {"text": text, "size": round(size, 1), "font": name, "css": css, "color": color or t["ink"], "bold": bold,
         "italic": italic, "align": align, "bullet": bullet, "level": level, "after": round(after, 1), "line": line,
         "face": "head" if font == "head" else "body"}
    if Mx.has(text):
        if Mx.display_only(text) is not None:
            # an equation on a line of its own (app/slides_math.py): centred, no bullet, as tall as the equation
            p.update(bullet=None, align="c", italic=False, display=True)
        elif Mx.extra_height(text, line) > 0:
            # a tall equation in the line (a fraction, a sum with limits): the lines are set a little apart, so the
            # file (whose line pitch is a share of the line's own height) and the preview keep them clear of each other
            p["line"] = max(line, Mx.TALL_LINE)
    return p


def _lines(text, size, t, **kw):
    """A paragraph for each line of text (a subtitle's names, venue and date on lines of their own)."""
    return [_para(x, size, t, **kw) for x in str(text or "").split("\n") if x.strip()]


def _text(x, y, w, h, paras, valign="t", **kw):
    return {"type": "text", "x": x, "y": y, "w": w, "h": h, "paras": paras, "valign": valign, **kw}


def _rect(x, y, w, h, fill, line=None, radius=0.0, lw=0.75, grad=None, stops=None, alpha=None, role=None):
    r = {"type": "rect", "x": x, "y": y, "w": w, "h": h, "fill": fill, "line": line, "radius": radius, "lw": lw}
    if role:
        r["role"] = role
    if grad:  # (to colour, angle in degrees): fill fades to it; PowerPoint and the preview draw the same gradient
        r["grad"] = {"to": grad[0], "angle": grad[1]}
        if stops:  # more than two colours, evenly spaced from fill to "to" (e.g. violet, blue, teal)
            r["grad"]["stops"] = list(stops)
    if alpha is not None:
        r["alpha"] = alpha
    return r


def _ph(prim: dict, name: str) -> dict:
    """A text or a picture that the file holds in a placeholder of its slide layout (app/slides_master.py): "title",
    "subtitle", "body", "head" (a column's heading), "stat" (a big number), "by" (who said it) or "pic". The
    preview draws it like any other."""
    prim["ph"] = name
    return prim


def _deco(*prims) -> None:
    """Shapes that belong to the slide's layout, not to its content (a background, a header band, the rule under a
    title): the file keeps them on the slide layout, where they can't be selected on a slide."""
    for pr in prims:
        if pr.get("type") in ("rect", "oval", "poly", "line"):
            pr["deco"] = True


def _poly(pts, fill=None, line=None, lw=1.0, closed=True, alpha=None):
    """A polygon (closed) or polyline (open) through pts, each (x, y) in fractions of the slide: the icons and the
    hand-drawn strokes. PowerPoint gets a freeform shape, the preview an SVG path: the same points."""
    r = {"type": "poly", "pts": [[round(x, 5), round(y, 5)] for x, y in pts], "fill": fill, "line": line, "lw": lw,
         "closed": closed}
    if alpha is not None:
        r["alpha"] = alpha
    return r


def _orb(x, y, d, fill, alpha):
    """A translucent circle, d wide (fraction of the slide's width), centred at (x, y): the soft shapes a field slide
    carries in its corner. Parts outside the slide are cut off, in the file as in the preview."""
    dh = d * W / H
    return {"type": "oval", "x": x - d / 2, "y": y - dh / 2, "w": d, "h": dh, "fill": fill, "line": None, "alpha": alpha}


def _orbs(prims, t, dark):
    """Two overlapping soft circles low on the right of a field slide (title, section, closing)."""
    if not dark or t.get("_top") is not None or t.get("motif"):
        return
    band = t["header"] == "band"  # Conference: amber light on navy; the others: white light on their colour
    prims.append(_orb(0.92, 0.95, 0.62, t["accent"] if band else "#FFFFFF", 0.13 if band else 0.08))
    prims.append(_orb(1.02, 0.62, 0.36, "#FFFFFF", 0.06))
    _deco(*prims[-2:])


def _line(x1, y1, x2, y2, color, lw=1.0, dash=False):
    return {"type": "line", "x1": x1, "y1": y1, "x2": x2, "y2": y2, "color": color, "lw": lw, "dash": dash}


def _bg(t: dict, which: str) -> str:
    return t.get(which) if which in ("surface", "dark", "accent", "dark2", "deep") and t.get(which) else t["bg"]


def _is_dark(color: str) -> bool:
    r, g, b = (int(color[i:i + 2], 16) / 255 for i in (1, 3, 5))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b < 0.45


def _bullet_paras(items, size, t, color=None, marker="•", numbered=False, start=1):
    paras, n, broke = [], start - 1, False
    for it in items or []:
        if isinstance(it, str):
            if Mx.has(it) and Mx.display_only(it) is not None:  # an equation between two points: not a point itself
                paras.append(_para(it, size, t, color=color, after=size * 0.55))
                broke = True
                continue
            n += 1
            p = _para(it, size, t, color=color, bullet=(f"{n}." if numbered else marker), after=size * 0.55)
            if numbered and (start > 1 or broke) and n > 1:
                p["start"] = n if broke else start  # the file's own numbering goes on from here (a list continued
                #                                     in a second column, or after an equation)
            broke = False
            paras.append(p)
        else:
            for x in it:
                paras.append(_para(x, _sub_size(size), t, color=t["muted"], bullet="◦", level=1, after=size * 0.35))
    if paras:
        paras[-1]["after"] = 0
    return paras


M = G.MX  # the side margin (the grid's), fraction of width


# ---------------------------------------------------------------- icons: drawn as native shapes, never pictures
# Each icon is drawn in a unit square (u, v from 0 to 1) and placed centred at (cx, cy), size s wide (fraction of the
# slide's width; its height follows the 16:9 slide). Strokes, outlines and small fills only, so they take any colour.
def _icon(prims, name, cx, cy, s, color, lw=1.6):
    sh = s * W / H
    X = lambda u: cx - s / 2 + u * s
    Y = lambda v: cy - sh / 2 + v * sh
    P = lambda pts: [(X(u), Y(v)) for u, v in pts]
    def ov(u, v, w, h, fill=False):
        prims.append({"type": "oval", "x": X(u), "y": Y(v), "w": w * s, "h": h * sh, "fill": color if fill else None,
                      "line": None if fill else color, "lw": lw})
    def ln(pts, closed=False, fill=False):
        prims.append(_poly(P(pts), fill=color if fill else None, line=None if fill else color, lw=lw, closed=closed or fill))
    def rc(u, v, w, h):
        prims.append(_rect(X(u), Y(v), w * s, h * sh, color))
    if name == "chart":
        ln([(0.12, 0.1), (0.12, 0.88), (0.92, 0.88)])
        rc(0.22, 0.56, 0.14, 0.32); rc(0.44, 0.36, 0.14, 0.52); rc(0.66, 0.18, 0.14, 0.7)
    elif name == "flask":
        ln([(0.38, 0.08), (0.62, 0.08), (0.62, 0.38), (0.9, 0.9), (0.1, 0.9), (0.38, 0.38)], closed=True)
        ln([(0.24, 0.64), (0.76, 0.64), (0.9, 0.9), (0.1, 0.9)], fill=True)
    elif name == "gear":
        ov(0.22, 0.22, 0.56, 0.56); ov(0.39, 0.39, 0.22, 0.22)
        for k in range(8):
            a = k * math.pi / 4
            ln([(0.5 + 0.3 * math.cos(a), 0.5 + 0.3 * math.sin(a)), (0.5 + 0.46 * math.cos(a), 0.5 + 0.46 * math.sin(a))])
    elif name == "target":
        ov(0.06, 0.06, 0.88, 0.88); ov(0.24, 0.24, 0.52, 0.52); ov(0.41, 0.41, 0.18, 0.18, fill=True)
    elif name == "bulb":
        ov(0.22, 0.04, 0.56, 0.56)
        ln([(0.38, 0.6), (0.38, 0.74), (0.62, 0.74), (0.62, 0.6)])
        rc(0.4, 0.8, 0.2, 0.07)
    elif name == "database":
        ov(0.16, 0.06, 0.68, 0.22); ov(0.16, 0.39, 0.68, 0.22); ov(0.16, 0.72, 0.68, 0.22)
        ln([(0.16, 0.17), (0.16, 0.83)]); ln([(0.84, 0.17), (0.84, 0.83)])
    elif name == "check":
        ov(0.04, 0.04, 0.92, 0.92)
        ln([(0.27, 0.52), (0.44, 0.7), (0.74, 0.32)])
    elif name == "warning":
        ln([(0.5, 0.08), (0.94, 0.88), (0.06, 0.88)], closed=True)
        ln([(0.5, 0.36), (0.5, 0.62)]); ov(0.46, 0.7, 0.08, 0.08, fill=True)
    elif name == "clock":
        ov(0.06, 0.06, 0.88, 0.88)
        ln([(0.5, 0.5), (0.5, 0.22)]); ln([(0.5, 0.5), (0.7, 0.62)])
    elif name == "people":
        ov(0.12, 0.12, 0.3, 0.3); ov(0.58, 0.12, 0.3, 0.3)
        ln([(0.02, 0.88), (0.06, 0.6), (0.27, 0.5), (0.48, 0.6), (0.52, 0.88)])
        ln([(0.48, 0.88), (0.52, 0.6), (0.73, 0.5), (0.94, 0.6), (0.98, 0.88)])
    elif name == "doc":
        ln([(0.2, 0.06), (0.62, 0.06), (0.82, 0.26), (0.82, 0.94), (0.2, 0.94)], closed=True)
        ln([(0.62, 0.06), (0.62, 0.26), (0.82, 0.26)])
        for v in (0.46, 0.6, 0.74):
            ln([(0.32, v), (0.7, v)])
    elif name == "arrow":
        ln([(0.08, 0.5), (0.88, 0.5)]); ln([(0.62, 0.26), (0.9, 0.5), (0.62, 0.74)])
    elif name == "search":
        ov(0.08, 0.08, 0.56, 0.56); ln([(0.58, 0.58), (0.92, 0.92)])
    elif name == "atom":
        ov(0.04, 0.32, 0.92, 0.36); ov(0.32, 0.04, 0.36, 0.92); ov(0.43, 0.43, 0.14, 0.14, fill=True)
    elif name == "gauge":
        ln([(0.08 + 0.42 * (1 - math.cos(a)), 0.74 - 0.42 * math.sin(a)) for a in [k * math.pi / 12 for k in range(13)]])
        ln([(0.5, 0.74), (0.74, 0.42)]); ov(0.45, 0.69, 0.1, 0.1, fill=True)
    elif name == "book":
        ln([(0.5, 0.18), (0.5, 0.9)])
        ln([(0.5, 0.18), (0.08, 0.1), (0.08, 0.82), (0.5, 0.9), (0.92, 0.82), (0.92, 0.1)], closed=True)
    else:  # a plain dot: never an empty slot
        ov(0.32, 0.32, 0.36, 0.36, fill=True)


_ICON_WORDS = (
    ("warning", r"limit|risk|caveat|challenge|problem|issue|concern|weakness|threat|pitfall|uncertain"),
    ("check", r"takeaway|conclusion|summary|achiev|done|result(s)? in brief|contribution|strength|works well|key point"),
    ("chart", r"result|finding|performance|accuracy|benchmark|evaluation|comparison|trend|growth|figure|plot"),
    ("flask", r"method|approach|experiment|setup|protocol|procedure|sample|measurement|assay|\blab\b"),
    ("atom", r"model|simulation|theory|physics|mechanism|plasma|particle|quantum|equation"),
    ("database", r"\bdata\b|dataset|database|corpus|records|survey|collection"),
    ("target", r"goal|aim|objective|question|purpose|scope|focus|hypothes"),
    ("bulb", r"idea|insight|motivation|why|intuition|inspiration|novel|innovation"),
    ("arrow", r"next|future|outlook|roadmap|plan|proposal|step forward"),
    ("clock", r"timeline|schedule|history|duration|deadline|milestone|time"),
    ("people", r"team|collaborat|people|participant|stakeholder|user|audience|community|patient"),
    ("gear", r"tool|pipeline|system|implementation|engineering|architecture|workflow|design|infrastructure"),
    ("search", r"review|related work|literature|search|survey of|state of the art|prior work|background"),
    ("gauge", r"speed|efficien|cost|throughput|latency|budget|resource"),
    ("doc", r"paper|report|publication|reference|document|writing|manuscript|thesis"),
    ("book", r"course|lecture|chapter|lesson|tutorial|reading"),
)


def icon_for(text: str) -> str | None:
    """The icon a heading or point suggests ("Limitations" a warning sign, "Results" a chart), None when nothing fits."""
    t = str(text or "").lower()
    for name, pat in _ICON_WORDS:
        if re.search(pat, t):
            return name
    return None


# ---------------------------------------------------------------- motifs: each theme's graphic signature
def _grid(prims, color, step=0.05, x0=0.0, x1=1.0, y0=0.0, y1=1.0, lw=0.5):
    """A drafting grid (Blueprint): fine lines every step of the width, square cells."""
    sy = step * W / H
    k = 1
    while x0 + k * step < x1 - 1e-6:
        prims.append(_line(x0 + k * step, y0, x0 + k * step, y1, color, lw))
        k += 1
    k = 1
    while y0 + k * sy < y1 - 1e-6:
        prims.append(_line(x0, y0 + k * sy, x1, y0 + k * sy, color, lw))
        k += 1


def _ticks(prims, color, lw=1.25):
    """Registration marks in the four corners, like a technical drawing's frame."""
    d, e = 0.035, 0.035 * W / H
    for x, y, sx, sy in ((0.03, 0.05, 1, 1), (0.97, 0.05, -1, 1), (0.03, 0.95, 1, -1), (0.97, 0.95, -1, -1)):
        prims.append(_line(x, y, x + sx * d, y, color, lw))
        prims.append(_line(x, y, x, y + sy * e, color, lw))


def _seed(text: str) -> int:
    h = 7
    for ch in str(text or ""):
        h = (h * 131 + ord(ch)) % 2147483647
    return h


def _jit(seed: int, k: int) -> float:
    """A repeatable wobble in [-1, 1]: the same slide always draws the same hand-drawn line (preview = file)."""
    return math.sin(seed * 0.001 + k * 12.9898) * 0.5 + math.sin(seed * 0.0007 + k * 4.1414) * 0.5


def _scribble(prims, x0, x1, y, color, seed=1, amp=0.006, lw=2.4):
    """A hand-drawn chalk underline: a gently wavy stroke with a slight lift at the end (Chalk)."""
    n = 14
    pts = [(x0 + (x1 - x0) * i / n, y + amp * _jit(seed, i) - (0.004 if i == n else 0)) for i in range(n + 1)]
    prims.append(_poly(pts, line=color, lw=lw, closed=False))


def _ring(prims, cx, cy, r, color, seed=1, lw=2.2):
    """A hand-drawn chalk circle that doesn't quite close (Chalk's process steps and section numbers)."""
    rh = r * W / H
    n = 30
    pts = []
    for i in range(n + 2):
        a = -0.6 + i * (2 * math.pi + 0.35) / n
        k = 1 + 0.05 * _jit(seed, i)
        pts.append((cx + r * k * math.cos(a), cy + rh * k * math.sin(a)))
    prims.append(_poly(pts, line=color, lw=lw, closed=False))


def _motif(prims, t, where):
    """The theme's graphic signature behind a slide: where is "field" (title, section, closing, a dark big number)
    or "content". Drawn right after the background, under everything else."""
    m = t.get("motif")
    if not m or t.get("_top") is not None:
        return
    if m == "grid":
        if where == "field":
            _grid(prims, t["grid_dark"], 0.05, lw=0.5)
            _grid(prims, t["dark2"], 0.25, lw=1.0)
            _ticks(prims, t["accent"])
        else:  # a faint grid in the right margin only, so text never sits on lines
            _grid(prims, t["grid_light"], 0.025, x0=0.9, x1=1.0, lw=0.5)
    elif m == "glow" and where == "field":
        prims.append(_orb(0.88, 0.92, 0.66, "#FFFFFF", 0.1))
        prims.append(_orb(1.0, 0.55, 0.34, "#FFFFFF", 0.08))
        prims.append(_orb(0.06, 0.06, 0.22, "#FFFFFF", 0.07))
    elif m == "chalk":  # chalk dust: a few faint smudges, and a frame like the edge of a board
        prims.append(_orb(0.85, 0.85, 0.5, "#FFFFFF", 0.035))
        prims.append(_orb(0.12, 0.2, 0.34, "#FFFFFF", 0.025))
        prims.append(_rect(0.012, 0.02, 0.976, 0.96, None, line=t["rule"], lw=1.25))
    elif m == "rules" and where == "field":
        prims.append(_rect(0, 0, 1, 0.012, t["accent"]))
        prims.append(_line(M, 0.9, 1 - M, 0.9, t["rule"], 0.75))


def _header(prims, s, t, *, dark_bg=False):
    """The title of a content slide in the theme's manner; returns the y (fraction) where content may start."""
    if t.get("_top") is not None:  # on an uploaded template: its own layout has the title
        return t["_top"]
    title = s.get("title") or ""
    head_name, head_css = t["head"]
    x, w = G.span(1, 12)
    if t["header"] in ("kicker", "blueprint", "chalk", "pill"):
        return _header2(prims, s, t, title)
    if t["header"] == "band":
        prims.append(_rect(0, 0, 1, 0.165, t.get("dark", t["ink"])))
        prims.append(_rect(0, 0.165, 1, 0.008, t["accent"]))
        _deco(*prims[-2:])
        size, paras = _fit(t, "heading", lambda z: [_para(title, z, t, font="head", color=t.get("on_dark", "#FFFFFF"), bold=t["head_bold"], line=1.05)],
                           w, 0.1, kind="heading")
        _head_is(t, size or paras[0]["size"])
        prims.append(_ph(_text(x, G.MY, w, 0.105, paras, valign="m", fit=size is None), "title"))
        return 0.215
    top = 0.075 if t["header"] != "none" else 0.09
    size, paras = _fit(t, "heading", lambda z: [_para(title, z, t, font="head", color=t["ink"], bold=t["head_bold"], line=1.05)],
                       w, 0.14, kind="heading")
    z = size or paras[0]["size"]
    _head_is(t, z)
    lines = lines_for(title, z, W * w, head_css, t["head_bold"])
    th = min(0.15, (lines * z * 1.08) / H + 0.01)
    prims.append(_ph(_text(x, top, w, th, paras, valign="b", fit=size is None), "title"))
    y = top + th + 0.02
    if t["header"] == "bar":
        prims.append(_rect(x, y, 0.045, 0.007, t["accent"]))
        _deco(prims[-1])
        y += 0.035
    elif t["header"] == "rule":
        prims.append(_line(x, y, x + w, y, t["rule"], 0.75))
        _deco(prims[-1])
        y += 0.03
    else:
        y += 0.03
    return max(y, 0.2)


def _header2(prims, s, t, title):
    """Content-slide titles for Nature (a small kicker and a thin rule), Blueprint (a monospace tag, a cyan rule ending
    in a tick), Chalk (a hand-drawn underline) and Gradient (a short gradient pill)."""
    hd = t["header"]
    top = 0.07
    x, w = G.span(1, 12)
    kick = t.get("_kicker") or ""
    if hd == "kicker" and kick:
        prims.append(_text(x, 0.055, G.span(1, 8)[1], 0.04, [_para(kick.upper(), G.LABEL, t, color=t["accent"], bold=True, line=1.0)], valign="b",
                           role="tag"))
        top = 0.1
    if hd == "blueprint":
        tag = t.get("_tag") or ""
        if tag:
            prims.append(_text(x, G.MY, G.span(1, 8)[1], 0.04, [_mono(_para(tag, G.LABEL, t, color=t["accent"], line=1.0), t)], valign="b",
                               role="tag"))
            top = 0.095
    size, paras = _fit(t, "heading", lambda z: [_para(title, z, t, font="head", color=t["ink"], bold=t["head_bold"], line=1.05)],
                       w, 0.14, kind="heading")
    z = size or paras[0]["size"]
    _head_is(t, z)
    lines = lines_for(title, z, W * w, t["head"][1], t["head_bold"])
    th = min(0.15, (lines * z * 1.08) / H + 0.01)
    prims.append(_ph(_text(x, top, w, th, paras, valign="b", fit=size is None), "title"))
    y = top + th + 0.02
    if hd == "kicker":
        prims.append(_line(x, y, x + w, y, t["rule"], 0.75))
        _deco(prims[-1])
        y += 0.035
    elif hd == "blueprint":
        prims.append(_line(x, y, x + w - 0.12, y, t["accent"], 1.25))
        prims.append(_line(x + w - 0.12, y, x + w - 0.105, y - 0.022, t["accent"], 1.25))
        _deco(*prims[-2:])
        y += 0.035
    elif hd == "chalk":
        one = G.width(title, z, t["head"][1], t["head_bold"]) / W  # the title's width on one line, as measured
        _scribble(prims, x, x + max(0.12, min(0.5, one)), y, t["accent"], seed=_seed(title))
        y += 0.04
    elif hd == "pill":
        prims.append(_rect(x, y, 0.1, 0.012, t["accent"], radius=0.5, grad=(t.get("accent2", t["accent"]), 0)))
        _deco(prims[-1])
        y += 0.04
    return max(y, 0.2)


NUMBER_PT = int(G.LABEL)  # the slide number: small, but read from the back of a room


def _footer(prims, s, t, ctx, *, dark=False):
    """The citation (bottom left) and the slide number (bottom right). The number is a field ("field": "slidenum"):
    in the file PowerPoint keeps it right when slides are moved, added or removed, so no total is printed beside it."""
    on_dark = t.get("on_dark_muted", "#C8CED8")
    muted = on_dark if dark else t["muted"]
    cites = ctx.get("cites") or []
    if cites:
        # a field of colour under the citation (the big number's panel) says where on it the citation goes and in
        # which ink: the grey of a white slide can't be read there
        at = ctx.get("cite_box") or {}
        cx, cw = G.span(1, 10)
        prims.append(_text(at.get("x", cx), G.FOOT_Y, at.get("w", cw), G.FOOT_H,
                           [_para("; ".join(cites), G.FOOT, t, color=at.get("color") or muted, line=1.05)],
                           valign="b", role="cite"))
    n = ctx.get("n")
    if n and s.get("layout") not in ("title", "backup"):
        own = ctx.get("number")  # a backup slide's own number ("B2"): written as it is, not counted by PowerPoint
        p = _para(str(own or n), NUMBER_PT, t, color=muted, align="r")
        if not own:
            p["field"] = "slidenum"
        if t.get("footer") == "fraction":  # Blueprint: in its monospace face and its cyan
            p = _mono({**p, "color": t["accent"] if not dark else on_dark}, t)
        nx, nw = G.span(12, 1)
        prims.append(_text(nx, G.FOOT_Y, nw, G.FOOT_H, [p], valign="b", role="number", **({"plain": True} if own else {})))


def render(s: dict, theme_key_: str, ctx: dict | None = None) -> list[dict]:
    """Drawing primitives for one planned slide in a built-in theme (see the module docstring)."""
    ctx = ctx or {}
    t = ctx.get("theme") or THEMES.get(theme_key_) or THEMES[DEFAULT_THEME]
    t = {**t, "_st": {}}  # what the slide's own drawing notes as it goes (the size of its title)
    if ctx.get("kicker"):  # the section this slide is in, with the section's own number (the agenda's)
        sec, no = str(ctx["kicker"]), ctx.get("kicker_no")
        t = {**t, "_kicker": sec, "_tag": f"{no:02d} / {sec.upper()}" if no else sec.upper()}
    if ctx.get("content_top") is not None:  # only the content, below an uploaded template's own title
        t = {**t, "_top": ctx["content_top"]}
    typ = ctx.get("type") or {}
    if typ:  # the user's fonts and sizes (app/slidetype.py): fitted at their size, then set on every kind of text
        t = {**t, "_type": typ}
    k = s.get("layout") or "bullets"
    if k in ("figure", "image") and not s.get("figure_ref") and not (s.get("figure") and ctx.get("has_figure", lambda n: False)(s["figure"])):
        # a numbered figure that isn't in the answer: a plain slide with its points (an empty frame is worse in a
        # talk); a paper's figure ("Fig. 3 in ...") keeps a placeholder saying what to insert
        pts = list(s.get("bullets") or []) + ([s["takeaway"]] if s.get("takeaway") else []) + ([s["caption"]] if s.get("caption") else [])
        s = {**s, "layout": "bullets", "bullets": pts}
        k = "bullets" if pts else "statement"  # nothing to show or say: its title, large, on its own
        if not pts and not s.get("title"):  # not even a title: which figure is missing, never a blank slide
            s["title"] = f"Figure {s.get('figure')}" if s.get("figure") else "Figure"
    prims: list[dict] = []
    fn = _KINDS.get(k, _bullets)
    dark = fn(prims, s, t, ctx)
    # soft shapes sit right above the background, under everything else
    orbs = [p for p in prims if p.get("alpha") and p.get("type") != "pic"]
    if orbs:
        rest = [p for p in prims if not (p.get("alpha") and p.get("type") != "pic")]
        nb = 1 + sum(1 for p in rest[1:3] if p.get("type") == "rect" and p.get("x") == 0 and p.get("w") in (1, 0.018))
        prims[:] = rest[:nb] + orbs + rest[nb:]
    if t.get("_top") is None:
        _footer(prims, s, t, ctx, dark=bool(dark))
        if prims:  # which of the file's slide layouts the slide goes on (app/slides_master.py)
            prims[0]["kind"] = f"figure-{figure_layout(s)}" if k == "figure" else k
    # every text against what is under it (app/slides_system.py): one that can't be read is set in the theme's ink
    # or paper. Before the user's own type: a colour they chose is theirs
    G.readable(prims, t, known_only=t.get("_top") is not None)
    if typ:
        from .slidetype import apply as _apply_type
        long_ = _apply_type(prims, s, typ, t["head"][0], measure=True)
        if long_:
            s["too_long"] = sorted(set(long_))  # the preview says so (the text stays at the size asked for)
    _math_prims(prims)
    return prims


def _math_prims(prims: list[dict]) -> None:
    """Text with equations in it, ready to draw (app/slides_math.py): each paragraph's pieces for the preview
    ("segs"), an equation on a line of its own given its height ("mh", in ems) and made smaller when it is wider
    than its box, and the cells of a table that hold maths."""
    for pr in prims:
        if pr.get("type") == "text":
            for p in pr.get("paras") or []:
                text = p.get("text") or ""
                if not Mx.has(text) or not Mx.has_math(text):
                    continue
                p["segs"] = Mx.segments(text)
                own = Mx.display_only(text)
                if own is not None:
                    p["display"] = True
                    room, need = pr["w"] * W, Mx.box(own, True)[0] * p["size"]
                    if need > room > 0:
                        p["size"] = max(6.0, int(p["size"] * room / need * 10) / 10)
                    p["mh"] = round(Mx.display_height(own), 3)
        elif pr.get("type") == "table":
            cells = {}
            for ri, row in enumerate([pr.get("columns") or []] + list(pr.get("rows") or [])):
                for ci, cell in enumerate(row):
                    if Mx.has(cell) and Mx.has_math(cell):
                        cells[f"{ri}_{ci}"] = Mx.segments(cell)
            if cells:
                pr["segs"] = cells


def from_template(colors: dict, fonts: dict) -> dict:
    """A theme for drawing on an uploaded template: its own colours and fonts."""
    def ok(v, d):
        return v if isinstance(v, str) and re.fullmatch(r"#[0-9a-fA-F]{6}", v) else d
    ink = ok(colors.get("dk1"), "#1B1B1B")
    if not _is_dark(ink):
        ink = "#1B1B1B"
    accent = ok(colors.get("accent1"), "#1F5FAD")
    head = fonts.get("major") or "Calibri"
    body = fonts.get("minor") or "Calibri"
    # a template keeps its own fonts: each with its stand-ins and the computer's fonts of its kind after it
    css = Fo.css
    return {"name": "template", "about": "", "bg": ok(colors.get("lt1"), "#FFFFFF"), "surface": ok(colors.get("lt2"), "#F2F2F2"),
            "ink": ink, "muted": ok(colors.get("dk2"), "#595959"), "accent": accent, "accent2": ok(colors.get("accent2"), accent),
            "rule": "#D9D9D9", "on_accent": "#FFFFFF", "head": (head, css(head)), "body": (body, css(body)), "head_bold": False,
            "title_bg": "bg", "section_bg": "bg", "closing_bg": "bg", "header": "none"}


def _fill_bg(prims, t, which):
    col = _bg(t, which)
    if t.get("_top") is None:  # an uploaded template brings its own background
        f = t.get("field")
        field = bool(f and which == f[0] and t.get(f[1]))
        if field:  # a full-bleed field fades gently into its deeper shade (Gradient: through three colours)
            st = t.get("stops")
            prims.insert(0, _rect(0, 0, 1, 1, st[0] if st else col, grad=(st[-1] if st else t[f[1]], 35), stops=st))
        else:
            prims.insert(0, _rect(0, 0, 1, 1, col))
        if t.get("strip"):  # Paper: a burgundy strip down the left edge, like a journal's spine
            prims.insert(1, _rect(0, 0, 0.018, 1, t["accent"]))
        mot: list[dict] = []
        _motif(mot, t, "field" if (field or t.get("_field") or which in ("dark", "accent")) else "content")
        at = 2 if t.get("strip") else 1
        prims[at:at] = mot
        _deco(*prims[:at + len(mot)])
    return col


_NEW_HEADS = ("kicker", "blueprint", "chalk", "pill")


def _field_text(t, dark):
    return (t.get("on_dark", "#FFFFFF") if dark else t["ink"]), (t.get("on_dark_muted", "#C8CED8") if dark else t["muted"])


def _title2(prims, s, t, ctx, dark):
    """Title slides for Blueprint, Nature, Gradient and Chalk."""
    ink, muted = _field_text(t, dark)
    hd = t["header"]
    title, sub_ = s.get("title") or "", s.get("subtitle") or ""
    if hd == "chalk":  # centred on the board, a chalk underline and a small ring, like a lecture's first board
        x, w = G.span(2, 10)
        _, tp = _fit(t, "display", lambda z: [_para(title, z, t, font="head", color=ink, bold=True, align="c", line=1.05)], w, 0.36, kind="title")
        _head_is(t, tp[0]["size"], "title")
        th = min(0.38, text_height(tp, W * w) / H + 0.02)
        prims.append(_ph(_text(x, 0.56 - th, w, th, tp, valign="b"), "title"))
        _scribble(prims, 0.38, 0.62, 0.6, t["accent"], seed=_seed(title), lw=3)
        if sub_:
            _, sp = _fit(t, "lead", lambda z: _lines(sub_, z, t, color=muted, align="c", line=1.25), w, 0.16, kind="subtitle")
            prims.append(_ph(_text(x, 0.645, w, 0.17, sp), "subtitle"))
        # a few chalk marks in the corners, out of the title's way: a ring, a short double stroke
        _ring(prims, 0.1, 0.17, 0.035, t["accent2"], seed=_seed(title) + 3, lw=2)
        _scribble(prims, 0.82, 0.92, 0.84, t["accent"], seed=_seed(title) + 5, amp=0.004, lw=2)
        _scribble(prims, 0.85, 0.94, 0.865, t["accent2"], seed=_seed(title) + 6, amp=0.004, lw=2)
        return dark
    x, w = G.span(1, 10)
    nw = G.span(1, 8)[1]
    # a line above the title (Blueprint: a monospace tag; Nature: a journal's kicker) only when the deck has one to
    # show: the app never prints a label of its own there
    note = str(ctx.get("deck_note") or "").strip()
    if hd == "blueprint" and note:
        prims.append(_text(x, 0.16, nw, 0.05, [_mono(_para(note.upper(), G.LABEL, t, color=t["accent"], line=1.0), t)], valign="b", role="tag"))
    if hd == "kicker" and note:
        prims.append(_text(x, 0.17, nw, 0.05, [_para(note.upper(), G.LABEL, t, color=t["accent"], bold=True, line=1.0)], valign="b", role="tag"))
    bold = t["head_bold"] or hd == "blueprint"
    _, tp = _fit(t, "display", lambda z: [_para(title, z, t, font="head", color=ink, bold=bold, line=1.03)], w, 0.36, kind="title")
    _head_is(t, tp[0]["size"], "title")
    th = min(0.38, text_height(tp, W * w) / H + 0.02)
    y = 0.58 - th
    prims.append(_ph(_text(x, y, w, th, tp, valign="b"), "title"))
    if hd == "blueprint":
        prims.append(_rect(x, 0.605, 0.09, 0.01, t["accent"]))
        _deco(prims[-1])
        day = str(ctx.get("date") or "")
        if day:  # a drawing's title block in the corner, holding the one thing a drawing's always does: its date
            bx, bw = G.span(10, 3)
            by, bh = 0.83, 0.07
            prims.append(_rect(bx, by, bw, bh, None, line=t["accent"], lw=1))
            prims.append(_text(bx + G.PADX, by, bw - 2 * G.PADX, bh, [_mono(_para(day, G.LABEL, t, color=muted, line=1.0, align="c"), t)], valign="m",
                               role="tag"))
    elif hd == "kicker":
        prims.append(_line(x, 0.61, 1 - x, 0.61, t["ink"], 0.75))
        _deco(prims[-1])
    elif hd == "pill":
        prims.append(_rect(x, 0.605, 0.12, 0.014, "#FFFFFF", radius=0.5, alpha=0.85))
        _deco(prims[-1])
    if sub_:
        sw = nw if hd == "blueprint" else w
        _, sp = _fit(t, "lead", lambda z: _lines(sub_, z, t, color=muted, italic=hd == "kicker", line=1.25), sw, 0.16, kind="subtitle")
        prims.append(_ph(_text(x, 0.64, sw, 0.16, sp), "subtitle"))
    return dark


def _section2(prims, s, t, ctx, dark):
    ink, muted = _field_text(t, dark)
    hd, num = t["header"], ctx.get("section_no")
    title = s.get("title", "")
    x, w = G.span(1, 10)
    if hd == "chalk":
        nx, nw = G.span(1, 2)
        x, w = G.span(4, 9)
        if num:
            prims.append(_text(nx, 0.2, nw, 0.24, [_para(str(num), 64, t, font="head", color=t["accent"], bold=True, align="c", line=1.0)], valign="m",
                               role="numeral"))
            _ring(prims, nx + nw / 2, 0.32, 0.075, t["accent"], seed=_seed(title))
        _, p = _fit(t, "display", lambda z: [_para(title, z, t, font="head", color=ink, bold=True, line=1.05)], w, 0.26, hi=44)
        prims.append(_ph(_text(x, 0.2, w, 0.26, p, valign="m"), "title"))
        _scribble(prims, x, 0.6, 0.5, t["accent2"], seed=_seed(title) + 1)
    elif hd == "kicker":
        if num:
            prims.append(_text(x, 0.2, G.span(1, 4)[1], 0.22, [_para(f"{num:02d}", 80, t, font="head", color=t["accent"], line=1.0)], valign="b",
                               role="numeral"))
        prims.append(_line(x, 0.46, 1 - x, 0.46, t["ink"], 0.75))
        _deco(prims[-1])
        _, p = _fit(t, "display", lambda z: [_para(title, z, t, font="head", color=ink, line=1.05)], w, 0.3, hi=44)
        prims.append(_ph(_text(x, 0.5, w, 0.3, p), "title"))
    else:  # Blueprint (monospace number in cyan) and Gradient (a large translucent white number)
        if num:
            if hd == "blueprint":
                prims.append(_text(x, 0.22, G.span(1, 6)[1], 0.2, [_mono(_para(f"SECTION {num:02d}", 24, t, color=t["accent"], line=1.0), t)], valign="b",
                                   role="tag"))
            else:
                prims.append(_text(x, G.MY, G.span(1, 6)[1], 0.4, [_para(f"{num:02d}", 150, t, font="head", color=t.get("tint", "#A79DF0"), bold=True, line=0.9)],
                                   valign="t", role="numeral"))
        _, p = _fit(t, "display", lambda z: [_para(title, z, t, font="head", color=ink, bold=True, line=1.05)], w, 0.28, hi=44)
        prims.append(_ph(_text(x, 0.46, w, 0.3, p), "title"))
        if hd == "blueprint":
            prims.append(_rect(x, 0.44, 0.09, 0.01, t["accent"]))
            _deco(prims[-1])
    _head_is(t, p[0]["size"], "title")
    sub_ = s.get("subtitle")
    if sub_:
        prims.append(_ph(_text(x, 0.76, w, 0.1, _lines(sub_, _role(t, "lead", hi=18)[0], t, color=muted)), "subtitle"))
    return dark


def _closing2(prims, s, t, ctx, dark):
    ink, muted = _field_text(t, dark)
    hd = t["header"]
    title = s.get("title") or "Thank you"
    x, w = G.span(2, 10)
    _, p = _fit(t, "display", lambda z: [_para(title, z, t, font="head", color=ink, bold=t["head_bold"] or hd == "blueprint", align="c", line=1.05)],
                w, 0.22, lo=32)
    _head_is(t, p[0]["size"], "title")
    prims.append(_ph(_text(x, 0.3, w, 0.22, p, valign="b"), "title"))
    if hd == "chalk":
        _scribble(prims, 0.4, 0.6, 0.555, t["accent"], seed=_seed(title), lw=3)
    elif hd == "kicker":
        prims.append(_line(0.44, 0.555, 0.56, 0.555, t["ink"], 0.75))
        _deco(prims[-1])
    elif hd == "pill":
        prims.append(_rect(0.45, 0.55, 0.1, 0.014, "#FFFFFF", radius=0.5, alpha=0.85))
        _deco(prims[-1])
    else:
        prims.append(_rect(0.46, 0.55, 0.08, 0.01, t["accent"]))
        _deco(prims[-1])
    sub_ = s.get("subtitle") or ""
    if sub_:
        _, sp = _fit(t, "lead", lambda z: _lines(sub_, z, t, color=muted, align="c", line=1.2), w, 0.18, hi=20, lo=12)
        prims.append(_ph(_text(x, 0.59, w, 0.18, sp), "subtitle"))
    return dark


def _title(prims, s, t, ctx):
    t = {**t, "_field": True}
    col = _fill_bg(prims, t, t["title_bg"])
    if t["header"] in _NEW_HEADS:
        return _title2(prims, s, t, ctx, _is_dark(col))
    dark = _is_dark(col)
    ink = t.get("on_dark", "#FFFFFF") if dark else t["ink"]
    muted = t.get("on_dark_muted", "#C8CED8") if dark else t["muted"]
    title, sub = s.get("title") or "", s.get("subtitle") or ""
    if t.get("editorial"):  # Minimal: a large serif title set low and left, a hairline, the byline under it
        x, w = G.span(1, 10)
        _, tp = _fit(t, "display", lambda z: [_para(title, z, t, font="head", color=ink, line=1.02)], w, 0.42, kind="title")
        _head_is(t, tp[0]["size"], "title")
        th = min(0.44, text_height(tp, W * w) / H + 0.02)
        prims.append(_ph(_text(x, 0.66 - th, w, th, tp, valign="b"), "title"))
        prims.append(_line(x, 0.7, 1 - x, 0.7, t["ink"], 0.75))
        _deco(prims[-1])
        if sub:
            sw = G.span(1, 8)[1]
            _, sp = _fit(t, "lead", lambda z: _lines(sub, z, t, color=muted, line=1.2), sw, 0.14, hi=18, lo=12, kind="subtitle")
            prims.append(_ph(_text(x, 0.73, sw, 0.14, sp), "subtitle"))
        if ctx.get("deck_note"):
            nx, nw = G.span(10, 3)
            prims.append(_text(nx, 0.73, nw, 0.06, [_para(ctx["deck_note"], G.LABEL, t, color=muted, align="r")], role="tag"))
        return dark
    centered = t["header"] == "none"
    x, w = G.span(2, 10) if centered else G.span(1, 10)
    size, paras = _fit(t, "display", lambda z: [_para(title, z, t, font="head", color=ink, bold=t["head_bold"], line=1.02,
                                                      align="c" if centered else "l")], w, 0.34, kind="title")
    z = size or paras[0]["size"]
    _head_is(t, z, "title")
    tl = lines_for(title, z, W * w, t["head"][1], t["head_bold"])
    th = (tl * z * 1.06) / H + 0.02
    y = (0.56 if dark else 0.5) - th - 0.02
    prims.append(_ph(_text(x, y, w, th, paras, valign="b"), "title"))
    base = 0.56 if dark else 0.5
    if t["header"] == "bar":
        bar = t["accent2"] if dark else t["accent"]
        prims.append(_rect(x - 0.022, y + 0.01, 0.007, th - 0.02, bar))
    elif t["header"] == "band":
        prims.append(_rect(x, base + 0.005, 0.07, 0.012, t["accent"]))
    elif t["header"] == "rule":
        prims.append(_line(x, base + 0.01, 1 - x, base + 0.01, t["accent"], 1.25))
    else:
        prims.append(_line(0.46, 0.5 + 0.012, 0.54, 0.5 + 0.012, t["ink"], 0.75))
    _deco(prims[-1])
    if sub:
        _, sp = _fit(t, "lead", lambda z: _lines(sub, z, t, color=muted, align="c" if centered else "l", line=1.2), w, 0.16, kind="subtitle")
        prims.append(_ph(_text(x, (0.605 if dark else 0.545), w, 0.17, sp), "subtitle"))
    if t["header"] == "band" and ctx.get("deck_note"):
        prims.append(_text(x, 0.86, w, 0.05, [_para(ctx["deck_note"], G.LABEL, t, color=muted)], role="tag"))
    _orbs(prims, t, dark)
    return dark


def _section(prims, s, t, ctx):
    t = {**t, "_field": True}
    col = _fill_bg(prims, t, t["section_bg"])
    if t["header"] in _NEW_HEADS:
        return _section2(prims, s, t, ctx, _is_dark(col))
    dark = _is_dark(col)
    ink = t.get("on_dark", "#FFFFFF") if dark else t["ink"]
    num = ctx.get("section_no")
    accent = t["accent"] if not (t["section_bg"] == "accent") else t.get("on_accent", "#FFFFFF")
    x, w = G.span(1, 10)
    if t["header"] == "none":
        if num:
            prims.append(_text(x, 0.16, G.span(1, 6)[1], 0.26, [_para(f"{num:02d}", 96, t, font="head", color=t["rule"], line=1.0)], valign="b",
                               role="numeral"))
        prims.append(_line(x, 0.46, 1 - x, 0.46, t["ink"], 0.75))
        _deco(prims[-1])
        _, p = _fit(t, "display", lambda z: [_para(s.get("title", ""), z, t, font="head", color=ink, line=1.05)], w, 0.3, hi=44)
        _head_is(t, p[0]["size"], "title")
        prims.append(_ph(_text(x, 0.5, w, 0.3, p), "title"))
        return dark
    if num:
        prims.append(_text(x, 0.2, G.span(1, 5)[1], 0.2, [_para(f"{num:02d}", 80, t, font="head", color=accent, bold=True, line=1.0)], valign="b",
                           role="numeral"))
    _, p = _fit(t, "display", lambda z: [_para(s.get("title", ""), z, t, font="head", color=ink, bold=t["head_bold"], line=1.05)], w, 0.28, hi=44)
    _head_is(t, p[0]["size"], "title")
    prims.append(_ph(_text(x, 0.44, w, 0.3, p), "title"))
    sub = s.get("subtitle")
    if sub:
        muted = t.get("on_dark_muted", "#D5DCE6") if dark else t["muted"]
        prims.append(_ph(_text(x, 0.74, w, 0.1, _lines(sub, _role(t, "lead", hi=18)[0], t, color=muted)), "subtitle"))
    _orbs(prims, t, dark)
    return dark


def _closing(prims, s, t, ctx):
    t = {**t, "_field": True}
    col = _fill_bg(prims, t, t["closing_bg"])
    if t["header"] in _NEW_HEADS:
        return _closing2(prims, s, t, ctx, _is_dark(col))
    dark = _is_dark(col)
    ink = t.get("on_dark", "#FFFFFF") if dark else t["ink"]
    muted = t.get("on_dark_muted", "#C8CED8") if dark else t["muted"]
    x, w = G.span(2, 10)
    _, p = _fit(t, "display", lambda z: [_para(s.get("title") or "Thank you", z, t, font="head", color=ink, bold=t["head_bold"], align="c", line=1.05)],
                w, 0.22, lo=32)
    _head_is(t, p[0]["size"], "title")
    prims.append(_ph(_text(x, 0.3, w, 0.22, p, valign="b"), "title"))
    prims.append(_rect(0.47, 0.545, 0.06, 0.008, t["accent"]))
    _deco(prims[-1])
    sub = s.get("subtitle") or ""
    if sub:
        _, sp = _fit(t, "lead", lambda z: _lines(sub, z, t, color=muted, align="c", line=1.2), w, 0.18, hi=20, lo=12)
        prims.append(_ph(_text(x, 0.59, w, 0.18, sp), "subtitle"))
    _orbs(prims, t, dark)
    return dark


def _content_bg(prims, t):
    _fill_bg(prims, t, "bg")


def _list_box(prims, items, t, x, y, w, h, hi=24, lo=16, numbered=False, color=None, role="body", valign="t", start=1):
    size, paras = _fit(t, role, lambda z: _bullet_paras(items, z, t, color=color, numbered=numbered, start=start), w, h, hi=hi, lo=lo,
                       kind="body")
    prims.append(_ph(_text(x, y, w, h, paras, valign=valign if size is not None else "t", fit=size is None), "body"))
    return size


ICON_TITLES = re.compile(r"\b(takeaways?|conclusions?|summary|in short|key (points|results|findings)|limitations?|"
                         r"next steps|future work|outlook|aims?|goals?|objectives|contributions?|challenges|lessons)\b", re.I)


def _icon_rows(prims, s, t, y, tops):
    """A short summary-like list as rows, each with an icon tile: takeaways get checks, limitations warning signs,
    next steps arrows, aims targets (a list of three to five points people remember)."""
    title = s.get("title") or ""
    default = icon_for(title) or "check"
    n = len(tops)
    area = G.BOTTOM - y
    row = min(0.15, area / n)
    y0 = _middle(y, G.BOTTOM, row * n)  # the rows in the middle of the space under the title
    cx0, cw = G.span(1, 1)
    tile = min(cw, row * H / W * 0.78)
    tx, tw = G.span(2, 11)
    card = t.get("card")
    # one size for every row: the largest at which each fits its row
    hi, lo = _role(t, "body", 24 if n <= 3 else 20, 14, kind="body")
    z = next((c for c in G.steps(hi, lo) if all(text_height([_para(txt, c, t, line=1.15)], W * tw) <= H * row * 0.92 for txt, _ in tops)), None)
    for i, (txt, _subs) in enumerate(tops):
        yy = y0 + i * row
        cy = yy + row / 2
        cx = cx0 + cw / 2
        # one sign for the list, from its heading (row-by-row picks read as random: a flask on "7% mean error")
        name = default
        col = t["accent"] if i % 2 == 0 or card == "rule" else t["accent2"]
        if card == "board":
            _ring(prims, cx, cy, tile * 0.62, col, seed=_seed(txt), lw=1.8)
        elif card == "outline":
            prims.append(_rect(cx - tile / 2, cy - tile * W / H / 2, tile, tile * W / H, None, line=col, lw=1.25))
        else:
            prims.append({"type": "oval", "x": cx - tile / 2, "y": cy - tile * W / H / 2, "w": tile, "h": tile * W / H,
                          "fill": t["surface"], "line": None})
        _icon(prims, name, cx, cy, tile * 0.56, col, lw=1.6)
        prims.append(_text(tx, yy, tw, row, [_para(txt, z or lo, t, line=1.15)], valign="m", fit=z is None))
        if i < n - 1 and card in ("rule", "outline"):
            prims.append(_line(tx, yy + row, tx + tw, yy + row, t["rule"], 0.5))


def _bullets(prims, s, t, ctx):
    _content_bg(prims, t)
    y = _header(prims, s, t)
    items = s.get("bullets") or []
    tops = _tops(items)
    # a short list under a heading an icon fits (Motivation, Method, Results...) as icon rows too: a sparse deck's
    # three-bullet slides get a picture each instead of a bare list
    title_ = s.get("title") or ""
    if (t.get("_top") is None and 2 <= len(tops) <= 5 and not any(subs for _, subs in tops)
            and (ICON_TITLES.search(title_) and all(len(x) <= 120 for x, _ in tops)
                 or icon_for(title_) and len(tops) <= 4 and all(len(x) <= 80 for x, _ in tops))):
        _icon_rows(prims, s, t, y, tops)
        return False
    x, w = G.span(1, 12)
    # the largest size of the scale that fits (under the title's), and the block in the middle of the space below
    # the title: a sparse slide is composed, not empty below, and a dense one uses the room it has
    _list_box(prims, items, t, x, y, w, G.BOTTOM - y, hi=28, lo=14, valign="m")
    return False


def _agenda(prims, s, t, ctx):
    _content_bg(prims, t)
    y = _header(prims, s, t)
    items = [x for x in _flat(s.get("bullets") or []) if x]
    n = max(1, len(items))
    row = min(0.13 if n <= 4 else 0.11, (G.BOTTOM - y) / n)
    y = _middle(y, G.BOTTOM, row * n)  # a short agenda sits in the middle of the space, not stuck under the title
    # an icon beside every line or beside none: a word that happens to match on two lines of five leaves a ragged row
    icons = [icon_for(it) for it in items] if t.get("_top") is None else []
    if not icons or not all(icons):
        icons = [None] * len(items)
    nx, nw = G.span(1, 1)
    tx, tw = G.span(3, 10) if any(icons) else G.span(2, 11)
    hi, lo = _role(t, "body", 24 if n <= 4 else 20 if n <= 6 else 18, 14, kind="body")
    big = next((c for c in G.steps(hi, lo) if all(text_height([_para(it, c, t, line=1.1)], W * tw) <= H * row * 0.94 for it in items)), lo)
    for i, it in enumerate(items):
        yy = y + i * row
        num = _para(f"{i + 1:02d}", big, t, font="head", color=t["accent"], bold=True)
        if t.get("mono"):
            num = {**num, "font": t["mono"][0], "css": t["mono"][1], "bold": False}
        prims.append(_text(nx, yy, nw, row, [num], valign="m", role="numeral"))
        ic = icons[i]
        if ic:
            ix, iw = G.span(2, 1)
            _icon(prims, ic, ix + iw / 2, yy + row / 2, min(0.032, row * 0.42 * H / W), t["muted"], lw=1.4)
        prims.append(_text(tx, yy, tw, row, [_para(it, big, t, line=1.1)], valign="m"))
        if i < len(items) - 1:
            prims.append(_line(G.col(2), yy + row, 1 - G.MX, yy + row, t["rule"], 0.5))
    return False


def refs_split(items: list, t: dict, h: float, z: float) -> int | None:
    """Where a numbered list of references is cut to stand in two columns of six at size z in a height h (a fraction
    of the slide): where the two come out most even; None when it does not fit so."""
    if len(items) < 2:
        return None
    lw = G.span(1, 6)[1]
    make = lambda part, start=1: _bullet_paras(part, z, t, numbered=True, start=start)
    hs = [text_height(make([it]), W * lw) + z * 0.55 for it in items]
    at = min(range(1, len(items)), key=lambda k: abs(sum(hs[:k]) - sum(hs[k:])))
    ok = max(text_height(make(items[:at]), W * lw), text_height(make(items[at:], at + 1), W * lw)) <= H * h
    return at if ok else None


def _references(prims, s, t, ctx):
    _content_bg(prims, t)
    y = _header(prims, s, t)
    items = [x for x in _flat(s.get("bullets") or []) if x]
    x, w = G.span(1, 12)
    h = G.BOTTOM - y
    hi, lo = _role(t, "refs", kind="body")
    first = max(1, int(s.get("start") or 1))  # a list continued from the slide before goes on with its numbers
    make = lambda part, z, start=first: _bullet_paras(part, z, t, numbered=True, start=start)
    one = next((z for z in G.steps(hi, lo) if text_height(make(items, z), W * w) <= H * h), None)
    if (one is None or one < REFS_ONE_COLUMN) and len(items) >= 4:
        # too many for one column at a size people can read: two columns, the numbers running on, cut where the
        # two come out most even
        lx, lw = G.span(1, 6)
        rx, _rw = G.span(7, 6)
        for z in G.steps(hi, lo):
            if one is not None and z <= one:
                break
            at = refs_split(items, t, h, z)
            if at:
                prims.append(_ph(_text(lx, y, lw, h, make(items[:at], z)), "body"))
                prims.append(_ph(_text(rx, y, lw, h, make(items[at:], z, first + at)), "body"))
                return False
    prims.append(_ph(_text(x, y, w, h, make(items, one or lo), fit=one is None), "body"))
    return False


def _two(prims, s, t, ctx):
    _content_bg(prims, t)
    y = _header(prims, s, t)
    top = y
    avail = G.BOTTOM - y
    cols = (("left_title", "left"), ("right_title", "right"))
    spans = (G.span(1, 6), G.span(7, 6))
    w = spans[0][1]
    inner = w - 2 * G.PADX
    heads = any(s.get(ht) for ht, _ in cols)
    head_h = 0.1 if heads else 0.0
    pad = 2 * G.PADY + 0.01
    # one type size for both columns (the largest at which both fit), and cards as tall as the longer column
    def need(key, z):
        return text_height(_bullet_paras(s.get(key) or [], z, t), W * inner) / H
    room = avail - pad - head_h
    hi, lo = _role(t, "body", 20, 14, kind="body")
    z = next((c for c in G.steps(hi, lo) if max(need(k, c) for _, k in cols) <= room), None)
    fits = z is not None
    z = z or lo
    used = max(need(k, z) for _, k in cols) + pad + head_h
    h = min(avail, max(0.36, used))
    y = _middle(top, G.BOTTOM, h)  # short columns: in the middle of the space, not stuck under the title
    card = t.get("card")
    # an icon by both headings or by neither
    head_icons = [icon_for(s.get(ht) or "") for ht, _ in cols] if t.get("_top") is None else []
    head_icons = head_icons if head_icons and all(head_icons) else [None, None]
    for i, (ht, key) in enumerate(cols):
        x = spans[i][0]
        col = t["accent"] if i == 0 else t["accent2"]
        if card == "outline":  # Blueprint: a drawn frame, a tab in the corner
            prims.append(_rect(x, y, w, h, t["bg"], line=col, lw=1.25, role="card"))
            prims.append(_rect(x, y, 0.012, 0.012 * W / H, col))
        elif card == "rule":  # Nature: no box, a heavy rule over each column
            prims.append(_rect(x, y, w, 0.006, t["ink"] if i == 0 else t["muted"]))
        elif card == "soft":  # Gradient: rounded, a gradient edge along the top
            prims.append(_rect(x, y, w, h, t["surface"], radius=0.09, role="card"))
            prims.append(_rect(x + 0.02, y, w - 0.04, 0.01, col, radius=0.5, grad=(t.get("deep", col), 0)))
        elif card == "board":  # Chalk: a slightly lighter patch of board, a chalk line on top
            prims.append(_rect(x, y, w, h, t["surface"], radius=0.03, role="card"))
            _scribble(prims, x + 0.02, x + w - 0.02, y + 0.012, col, seed=_seed(s.get(ht) or str(i)), amp=0.003, lw=2)
        else:
            prims.append(_rect(x, y, w, h, t["surface"], radius=0.04, role="card"))
            prims.append(_rect(x, y, w, 0.008, col))
        yy = y + G.PADY + 0.005
        head = s.get(ht) or ""
        if head:
            ic = head_icons[i]
            hx, hw = x + G.PADX, inner
            if ic:  # the icon in the card's last column, the heading up to the column before it
                last = 6 * (i + 1)
                hw = G.right(last - 1) - hx
                _icon(prims, ic, x + w - G.PADX - 0.015, yy + 0.04, 0.03, col, lw=1.5)
            _, hp = _fit(t, "lead", lambda c: [_para(head, c, t, font="head", color=col, bold=True, line=1.05)], hw, 0.1, lo=14)
            prims.append(_ph(_text(hx, yy, hw, 0.1, hp, valign="t"), "head"))
            yy += 0.1
        paras = _bullet_paras(s.get(key) or [], z, t)
        prims.append(_ph(_text(x + G.PADX, yy, inner, max(0.02, y + h - yy - G.PADY), paras, fit=not fits), "body"))
    return False


def _figure(prims, s, t, ctx):
    _content_bg(prims, t)
    fig_n = s.get("figure") or 0
    have = ctx.get("has_figure", lambda n: False)(fig_n) if fig_n else False
    forward = t.get("figure_forward")
    lead = f"Figure {fig_n}. " if fig_n and forward and fig_n <= 100 else ""  # (above 100: a paper's figure, with its credit)
    how = figure_layout(s)
    pts = list(s.get("bullets") or [])
    take = str(s.get("takeaway") or "").strip()
    bottom = G.BOTTOM
    asp = ctx.get("fig_aspect", lambda n: None)(fig_n) if have else None
    templ = t.get("_top") is not None
    if templ and how in ("full", "assertion"):
        how = "takeaway" if (take or pts) else "full"
    if how == "full" and not templ and not (asp and asp < 0.95):
        # the figure over the whole slide: from the top margin down, its title in one line under it like a plate's
        x, w = G.span(1, 12)
        title = s.get("title") or ""
        cap = s.get("caption") or ""
        cp = [_para(lead + cap, G.LABEL, t, color=t["muted"], italic=not lead, line=1.15)] if cap else []
        ch = min(0.07, text_height(cp, W * w) / H + 0.008) if cap else 0.0
        th = 0.0
        if title:
            size, tp = _fit(t, "heading", lambda z: [_para(title, z, t, font="head", color=t["ink"], bold=t["head_bold"], line=1.05)],
                            w, 0.06, hi=24, lo=16, kind="heading")
            _head_is(t, tp[0]["size"])
            th = min(0.12, text_height(tp, W * w) / H + 0.012)
            prims.append(_ph(_text(x, bottom - ch - th, w, th, tp, valign="b", fit=size is None), "title"))
        if cap:
            prims.append(_text(x, bottom - ch + 0.004, w, ch - 0.004, cp, role="caption"))
        _figure_frame(prims, {**s, "caption": ""}, t, ctx, (x, G.MY, w, bottom - ch - th - 0.012 - G.MY), have, alt=alt_text(s))
        return False
    if how == "assertion" and not templ:
        # assertion and evidence: the claim as the slide's headline (a sentence), the figure under it as its
        # evidence, and nothing else
        claim = str(s.get("assertion") or "").strip()
        title = s.get("title") or ""
        if not claim:
            claim = title if is_claim(title) or not (take or pts) else (take or _tops(pts)[0][0])
        y = _header(prims, {**s, "title": claim}, t)
        x, w = G.span(1, 12)
        if asp and asp < 0.95:  # a tall figure: in the middle columns
            n = _tall_cols(asp, bottom - y, 4, 8)
            x, w = G.span(1 + (12 - n) // 2, n)
        topic = title if claim != title else ""
        if topic:  # what the slide is about, small over the figure
            prims.append(_text(G.col(1), y, G.span(1, 12)[1], 0.035, [_para(Mx.plain_text(topic).upper(), G.LABEL, t, color=t["accent"], bold=True, line=1.0)],
                               role="tag"))
            y += 0.045
        _figure_frame(prims, s, t, ctx, (x, y, w, bottom - y), have, align="l" if forward else "c", lead=lead)
        return False
    y = _header(prims, s, t)
    if asp and asp < 0.95:  # a tall figure (a pipeline, a vertical diagram): a full-height column, the points beside it
        side = pts or ([take] if take else [])
        n = _tall_cols(asp, bottom - y - (0.05 if s.get("caption") else 0), 4, 7)
        if side:
            fx, fw_ = G.span(13 - n, n)
            lx, lw = G.span(1, 12 - n)
            _list_box(prims, side, t, lx, y, lw, bottom - y, hi=24, lo=14, valign="m")
        else:
            n += n % 2
            fx, fw_ = G.span(1 + (12 - n) // 2, n)
        _figure_frame(prims, s, t, ctx, (fx, y, fw_, bottom - y), have, align="c")
        return False
    tops = _tops(pts)
    if how == "takeaway" or (how != "callouts" and len(tops) <= 1):
        # the figure and its takeaway, 70 / 30: nine columns of figure, the one thing to see in it beside it
        say = take or (tops[0][0] if tops else "")
        if not say:  # nothing to say beside it: the figure has the width
            x, w = G.span(1, 12)
            _figure_frame(prims, s, t, ctx, (x, y, w, bottom - y), have, align="l" if forward else "c", lead=lead)
            return False
        fx, fw = G.span(1, 9)
        tx, tw = G.span(10, 3)
        _, sp = _fit(t, "lead", lambda z: [_para(say, z, t, line=1.2)], tw, bottom - y - 0.06, lo=14, kind="body")
        th = min(bottom - y - 0.04, text_height(sp, W * tw) / H + 0.01)
        ty = _middle(y, bottom, th + 0.03)
        if t.get("node") == "ring":
            _scribble(prims, tx, tx + 0.06, ty, t["accent"], seed=_seed(say))
        else:
            prims.append(_rect(tx, ty, 0.05, 0.008, t["accent"], radius=0.5 if t.get("card") == "soft" else 0.0))
        prims.append(_text(tx, ty + 0.03, tw, bottom - ty - 0.03, sp, role="takeaway"))
        _figure_frame(prims, s, t, ctx, (fx, y, fw, bottom - y), have, lead=lead)
        return False
    fx, fw = G.span(1, 8)
    tx, cw = G.span(9, 4)
    if have and not templ and 2 <= len(tops) <= 4 and not any(sb for _, sb in tops) and all(len(x) <= 110 for x, _ in tops):
        # the figure large, its points as numbered callouts down the side (the slide people photograph)
        n = len(tops)
        gap_ = 0.018
        ch = (bottom - y - gap_ * (n - 1)) / n
        txx = G.col(10)
        txw = tx + cw - G.PADX - txx
        hi, lo = _role(t, "note", kind="body")
        z = next((c for c in G.steps(hi, lo) if all(text_height([_para(txt, c, t, line=1.18)], W * txw) <= H * (ch - 0.03) for txt, _ in tops)), None)
        # each card as tall as its text (at least its number), the text level with the number, and the cards
        # together centred beside the figure: shared out evenly, a short point sat in the middle of a tall empty card
        d = 0.034
        pad = 0.018
        need = [max(d * W / H, text_height([_para(txt, z or lo, t, line=1.18)], W * txw) / H + 0.012) + 2 * pad for txt, _ in tops]
        sized = z is not None and sum(need) + gap_ * (n - 1) <= bottom - y
        hs = need if sized else [ch] * n
        tp = pad if sized else 0.012  # (shared out evenly: the text has the room its size was chosen for)
        top0 = y + max(0.0, (bottom - y) - (sum(hs) + gap_ * (n - 1))) / 2
        for i, (txt, _sb) in enumerate(tops):
            ch = hs[i]
            cy = top0 + sum(hs[:i]) + gap_ * i
            col = t["accent"] if i % 2 == 0 else t["accent2"]
            card = t.get("card")
            if card == "rule":
                prims.append(_line(tx, cy, tx + cw, cy, t["rule"], 0.75))
            elif card == "outline":
                prims.append(_rect(tx, cy, cw, ch, None, line=t["rule"], lw=1, role="card"))
            else:
                prims.append(_rect(tx, cy, cw, ch, t["surface"], radius=0.06 if card == "soft" else 0.03, role="card"))
            prims.append({"type": "oval", "x": tx + G.PADX, "y": cy + pad, "w": d, "h": d * W / H, "fill": col, "line": None})
            prims.append(_text(tx + G.PADX, cy + pad, d, d * W / H, [_para(str(i + 1), G.LABEL, t, color=t.get("on_accent", "#FFFFFF"),
                                                                           bold=True, align="c", line=1.0)], valign="m", role="badge"))
            prims.append(_text(txx, cy + tp, txw, ch - 2 * tp, [_para(txt, z or lo, t, line=1.18)], valign="t" if sized else "m", fit=z is None))
    else:
        _list_box(prims, pts, t, tx, y, cw, bottom - y, hi=20, lo=12, valign="m")
    _figure_frame(prims, s, t, ctx, (fx, y, fw, bottom - y), have, lead=lead)
    return False


def _image(prims, s, t, ctx):
    prims.insert(0, _rect(0, 0, 1, 1, t.get("dark", "#111111")))
    _deco(prims[0])
    fig_n = s.get("figure") or 0
    have = ctx.get("has_figure", lambda n: False)(fig_n) if fig_n else False
    x, w = G.span(1, 12)
    if have:
        prims.append({"type": "pic", "x": x, "y": G.MY, "w": w, "h": 0.73, "figure": fig_n, "alt": alt_text(s), "ph": "pic",
                      **_chart_as(s)})
    else:
        prims.append(_text(x, 0.3, w, 0.3, [_para(f"Insert: {s.get('figure_ref') or 'a full-slide picture'}", 18, t,
                                                  color="#CCCCCC", align="c", italic=True)], valign="m", role="placeholder"))
    band = [_para(s.get("title") or "", 24, t, font="head", color="#FFFFFF", bold=t["head_bold"])]
    _head_is(t, 24)
    if s.get("caption"):
        band.append(_para(s["caption"], G.LABEL, t, color="#D0D0D0"))
    prims.append(_rect(0, 0.79, 1, 0.21, t.get("dark", "#111111"), alpha=0.92))
    prims.append(_rect(x, 0.795, 0.06, 0.008, t["accent"]))
    prims.append(_ph(_text(x, 0.81, w, 0.12, band, valign="m"), "title"))
    return True


def _quote(prims, s, t, ctx):
    _content_bg(prims, t)
    q = s.get("quote") or ""
    x, w = G.span(2, 10)
    top0 = G.MY
    if s.get("title"):  # what the quotation is about: the slide's title, quiet, above it
        tx, tw = G.span(1, 12)
        prims.append(_ph(_text(tx, 0.06, tw, 0.07, [_para(s["title"], 24, t, font="head", color=t["muted"], line=1.05)], valign="m"), "title"))
        _head_is(t, 24)
        top0 = 0.14
    by_h = 0.09 if s.get("by") else 0.0
    size, p = _fit(t, "display", lambda z: [_para(q, z, t, font="head", italic=True, line=1.25)], w, G.BOTTOM - top0 - 0.18 - by_h, hi=36, lo=18)
    qh = text_height(p, W * w) / H + 0.01
    # the mark, the quotation and who said it as one block in the middle of the slide
    top = _middle(top0, G.BOTTOM, qh + 0.17 + by_h) + 0.17
    prims.append(_text(x, top - 0.17, G.span(2, 2)[1], 0.18, [_para("“", 96, t, font="head", color=t["accent"], line=1.0)], valign="b",
                       role="numeral"))
    prims.append(_ph(_text(x, top, w, qh, p, valign="t", fit=size is None), "body"))
    if s.get("by"):
        prims.append(_rect(x, top + qh + 0.03, 0.03, 0.005, t["accent"]))
        prims.append(_ph(_text(x, top + qh + 0.045, w, 0.045, [_para(s["by"], _role(t, "lead", hi=16)[0], t, color=t["muted"])], valign="m"), "by"))
    return False


def _stat(prims, s, t, ctx):
    stat, lab = s.get("stat") or "", s.get("label") or ""
    rest = [x for x in _flat(s.get("bullets") or []) if x]
    if len(rest) == 1 and len(rest[0]) <= 90:  # one point of context reads as part of the label, not a column of its own
        s = {**s, "label": (s.get("label") or "").rstrip(".") + ". " + rest[0]}
        lab, rest = s["label"], []
    if t.get("stat_field") and t.get("_top") is None:
        return _stat_field(prims, s, t, ctx, stat, lab, rest)
    _content_bg(prims, t)
    y = _header(prims, s, t)
    x, w = G.span(1, 6) if rest else G.span(1, 12)
    al = "l" if rest else "c"
    cap = G.at_most(one_line(stat, t["head"][1], True, W * w))
    hi, lo = _role(t, "numeral", hi=min(120, cap), lo=min(44, cap))
    _, sp = fit(lambda z: [_para(stat, z, t, font="head", color=t["accent"], bold=True, line=1.0, align=al)], W * w, H * 0.36, hi, lo)
    _, lp = _fit(t, "lead", lambda z: [_para(lab, z, t, color=t["ink"], line=1.2, align=al)], w, 0.2, lo=14)
    nh = sp[0]["size"] * 1.05 / H
    lh = text_height(lp, W * w) / H + 0.01 if lab else 0.0
    # the number and what it means as one block in the middle of the space under the title
    top = _middle(y, G.BOTTOM, nh + 0.02 + lh)
    prims.append(_ph(_text(x, top, w, nh, sp, valign="b", role="numeral"), "stat"))
    if lab:
        prims.append(_ph(_text(x, top + nh + 0.02, w, lh, lp), "body"))
    if rest:
        rx, rw = G.span(8, 5)
        mid = (G.col(7) + G.right(7)) / 2
        prims.append(_line(mid, y + 0.04, mid, G.BOTTOM - 0.04, t["rule"], 1))
        _list_box(prims, rest, t, rx, y, rw, G.BOTTOM - y, hi=20, lo=14, valign="m")
    return False


def _stat_field(prims, s, t, ctx, stat, lab, rest):
    """The number on a full-height field of colour (left, or the whole slide when it stands alone), the title above it
    in the field's ink, the supporting points on the white side: a slide people remember."""
    f = t["field"]
    col, deep = t[f[0]], t.get(f[1]) or t[f[0]]
    fw = 0.5 if rest else 1.0
    prims.insert(0, _rect(0, 0, 1, 1, t["bg"]))
    prims.append(_rect(0, 0, fw, 1, col, grad=(deep, 35)))
    _deco(prims[0], prims[-1])
    on = t.get("on_dark", "#FFFFFF")
    soft = t.get("on_dark_muted", "#DCE6F5")
    num_col = t["accent"] if t["header"] == "band" else on  # Conference: amber on navy; Lab: white on blue
    left, tw = G.span(1, 6) if rest else G.span(2, 10)
    al = "l" if rest else "c"
    # the citation sits at the bottom left, on the field: in the field's own ink, and within the field's width
    ctx["cite_box"] = {"x": left, "w": tw if rest else G.span(2, 9)[1], "color": on}
    _, hp = _fit(t, "lead", lambda z: [_para(s.get("title") or "", z, t, font="head", color=soft, bold=t["head_bold"], line=1.1,
                                             align=al)], tw, 0.16)
    _head_is(t, hp[0]["size"])
    prims.append(_ph(_text(left, 0.08, tw, 0.16, hp, valign="t"), "title"))
    cap = G.at_most(one_line(stat, t["head"][1], True, W * tw))
    hi, lo = _role(t, "numeral", hi=min(150 if not rest else 120, cap), lo=min(54, cap))
    _, sp = fit(lambda z: [_para(stat, z, t, font="head", color=num_col, bold=True, line=0.95, align=al)], W * tw, H * 0.38, hi, lo)
    prims.append(_ph(_text(left, 0.25, tw, 0.38, sp, valign="b", role="numeral"), "stat"))
    prims.append(_rect(left if rest else 0.47, 0.66, 0.06, 0.008, t["accent2"] if t["header"] != "band" else t["accent"]))
    _deco(prims[-1])
    _, lp = _fit(t, "lead", lambda z: [_para(lab, z, t, color=on, line=1.25, align=al)], tw, 0.2, lo=12)
    prims.append(_ph(_text(left, 0.69, tw, 0.2, lp), "body"))
    if rest:
        rx, rw = G.span(8, 5)
        _list_box(prims, rest, t, rx, G.MY + 0.05, rw, G.BOTTOM - G.MY - 0.05, hi=24, lo=14, valign="m")
    return fw == 1.0  # the footer's number on the field (light ink) only when the field fills the slide


# a cell that is a number: "42", "-3.5 %", "1,200", "82 mN", "4x", "1.2e-3", "10 to 30", "3.1 ± 0.2", "$5"
_CELL_NUM = re.compile(r"^[(\[]?[~≈<>≤≥±+\-−]?\s*[$€£]?\s*\d[\d.,' ]*(?:[eE][+\-−]?\d+)?"
                       r"(?:\s*(?:±|\+/-|-|\u2013|to)\s*\d[\d.,]*)?\s*(?:%|‰|×|°[CFK]?|[A-Za-zµΩ]{1,5}(?:/[A-Za-zµΩ]{1,4})?[²³]?)?[)\]]?\*{0,2}$")
_CELL_NONE = ("", "-", "\u2013", "\u2014", "n/a", "na", "nan", "…", "...")
_EMPH_ROW = re.compile(r"^\s*(?:total|sum|overall|all|ours|our (?:method|model|approach|work)|this work|proposed)\b", re.I)
TABLE_PT = {1: 18.0, 2: 18.0, 3: 18.0, 4: 16.0, 5: 14.0, 6: 12.0, 7: 12.0, 8: 10.5}  # a table's type, by its columns
TABLE_MIN = 10.5
_PAD_X, _PAD_Y = 16.0, 8.0  # a cell's side margins and its top and bottom margins together, in points


def numeric_columns(rows: list, n: int) -> list[bool]:
    """Which columns hold numbers (every cell a number or a blank mark, and at least one number): set flush right,
    so their digits line up."""
    out = []
    for c in range(n):
        cells = [str(r[c]).strip() if c < len(r) else "" for r in rows]
        nums = sum(1 for x in cells if len(x) <= 100 and _CELL_NUM.match(x))
        blanks = sum(1 for x in cells if x.lower() in _CELL_NONE)
        out.append(nums >= 1 and nums + blanks == len(cells))
    return out


def emphasised(s: dict) -> int:
    """The row of a table slide set in bold on a tint, counted from 1 (0: none): the one the outline flags
    ("emphasis"), else the only row that opens with "Total" or "Ours"."""
    rows = s.get("rows") or []
    if "emphasis" in s:
        try:
            n = int(s.get("emphasis") or 0)
        except (TypeError, ValueError):
            n = 0
        return n if 0 < n <= len(rows) else 0
    hits = [i + 1 for i, r in enumerate(rows) if r and _EMPH_ROW.match(str(r[0]))]
    return hits[0] if len(hits) == 1 and len(rows) > 1 else 0


def table_layout(cols: list, rows: list, w_pt: float, h_pt: float, css: str, sizes: tuple | None = None, emph: int = 0) -> dict:
    """A table measured: its type size (by how many columns it has, smaller only when its rows would not fit the
    height), each column's width from what it holds, each row's height from the lines its cells wrap to, and which
    columns are numbers. {"size", "widths" (fractions of the table), "heights" (points, the header first), "align",
    "total" (points), "fits"}."""
    n = max([len(cols)] + [len(r) for r in rows] + [1])
    cols = [str(c) for c in cols] + [""] * (n - len(cols))
    rows = [[str(c) for c in r] + [""] * (n - len(r)) for r in rows]
    hi = TABLE_PT.get(n, 10.5)
    hi, lo = sizes or (hi, min(hi, TABLE_MIN))
    align = ["r" if x else "l" for x in numeric_columns(rows, n)]
    wd = lambda text, z, bold=False: G.width(text, z, css, bold)  # a cell's text on one line, as measured
    for z in G.steps(hi, lo):
        # what each column wants: its longest cell on one line (the header is bold), but no more than 45% of the table
        want = []
        for c in range(n):
            longest = max([wd(cols[c], z, True)] + [wd(r[c], z, ri + 1 == emph) for ri, r in enumerate(rows)])
            word = max([x for r in [cols] + rows for x in G.word_widths(r[c], z, css, True)] + [z * 0.5])
            want.append(max(min(longest * 1.03 + _PAD_X, w_pt * 0.45), min(word * 1.03 + _PAD_X, w_pt / n), w_pt * 0.05))
        # room to spare is shared equally (a short numeric column is not stretched most); too little, in proportion
        spare = w_pt - sum(want)
        widths = [x + spare / n for x in want] if spare >= 0 else [x * w_pt / sum(want) for x in want]
        heights = []
        for ri, r in enumerate([cols] + rows):
            bold = ri == 0 or ri == emph
            tall = max(lines_for(r[c], z, max(20.0, widths[c] - _PAD_X), css, bold) * z * 1.2
                       + (Mx.extra_height(r[c], 1.2) * z if Mx.has(r[c]) else 0.0) for c in range(n))
            heights.append(round(tall + _PAD_Y, 2))
        total = sum(heights)
        if total <= h_pt:
            break
    # room to spare below: the rows breathe (up to 1.3 em of space in each), rather than a tight table over an
    # empty half slide
    air = min(z * 1.3 - _PAD_Y, (h_pt - total) / len(heights))
    if air > 0:
        heights = [round(x + air, 2) for x in heights]
        total = sum(heights)
    return {"size": z, "widths": [round(x / w_pt, 4) for x in widths], "heights": heights, "align": align,
            "total": total, "fits": total <= h_pt + 0.5}


def _tint(color: str, base: str, f: float) -> str:
    a, b = (tuple(int(c[i:i + 2], 16) for i in (1, 3, 5)) for c in (color, base))
    return "#" + "".join(f"{round(x * f + y * (1 - f)):02X}" for x, y in zip(a, b))


def _table(prims, s, t, ctx):
    _content_bg(prims, t)
    y = _header(prims, s, t)
    cols = [str(c) for c in (s.get("columns") or [])]
    rows = [[str(c) for c in r] for r in (s.get("rows") or [])][:14]
    n = max([len(cols)] + [len(r) for r in rows] + [1])
    cols = cols + [""] * (n - len(cols))
    rows = [r + [""] * (n - len(r)) for r in rows]
    x, w = G.span(1, 12)
    cap = s.get("caption") or ""
    cp = [_para(cap, G.LABEL, t, color=t["muted"], italic=True)] if cap else []
    cap_h = min(0.09, text_height(cp, W * w) / H + 0.02) if cap else 0.0
    emph = emphasised(s)
    hi = TABLE_PT.get(n, 10.5)
    room = G.BOTTOM - y - cap_h
    lay = table_layout(cols, rows, W * w, H * room, t["body"][1], _rng(t, "table", hi, min(hi, TABLE_MIN)), emph)
    h = min(room, lay["total"] / H)
    top = _middle(y, G.BOTTOM, h + cap_h)  # the table and its caption in the middle of the space under the title
    head_fill = t.get("dark", t["accent"]) if t["header"] == "band" else t["accent"]
    from . import slides_gantt as Gn
    marked = Gn.priority_cells(cols, rows, s.get("priority"))  # a column of High, Medium, Low: each cell in its level's colour
    prims.append({"type": "table", **({"cells": marked} if marked else {}), "x": x, "y": top, "w": w, "h": h, "columns": cols, "rows": rows,
                  "size": lay["size"], "font": t["body"][0], "css": t["body"][1], "head_fill": head_fill,
                  "head_color": t.get("on_accent", "#FFFFFF") if t.get("card") == "board" else "#FFFFFF", "stripe": t["surface"],
                  "ink": t["ink"], "rule": t["rule"], "base": t["bg"],
                  # measured (table_layout): column widths as fractions of the table, row heights as fractions of
                  # the slide (the header first), numeric columns flush right, the one emphasised row (from 1)
                  "widths": lay["widths"], "heights": [round(v / H, 4) for v in lay["heights"]], "align": lay["align"],
                  "emph": emph, "emph_fill": _tint(t["accent"], t["bg"], 0.16), **({} if lay["fits"] else {"fit": True})})
    if cap:
        prims.append(_text(x, top + h + 0.012, w, cap_h - 0.012, cp, role="caption"))
    return False


def _process(prims, s, t, ctx):
    _content_bg(prims, t)
    y = _header(prims, s, t)
    steps = [st if isinstance(st, dict) else {"title": str(st), "text": ""} for st in (s.get("steps") or [])][:8]
    n = max(1, len(steps))
    # each step has whole columns of the grid: twelve over the steps of a row, and seven or eight steps in two rows
    rows = [steps] if n <= 6 else [steps[:4], steps[4:]]
    detail = any(st.get("text") for st in steps)
    per = max(len(r) for r in rows)
    k = {1: 12, 2: 6, 3: 4, 4: 3, 5: 2, 6: 2}[per]  # columns per step
    first = 1 + (12 - k * per) // 2
    cw = G.span(1, k)[1]
    r = min(0.05 if per <= 4 else 0.04, cw * 0.3)  # circle radius in width fractions
    rh = r * W / H
    row_h = (G.BOTTOM - y) / len(rows)
    name_hi, name_lo = _role(t, "note", kind=None)
    num_size = G.at_most(min(24 if per <= 4 else 20 if per <= 5 else 16, _role(t, "body")[0]))
    done = 0
    for ri, row in enumerate(rows):
        y0 = y + ri * row_h
        # the names at one size along the row, then the block (circles, names, details) in the middle of its space
        name = lambda st, z: [_para(st.get("title", ""), z, t, font="head", bold=True, align="c", line=1.1)]
        nz = next((c for c in G.steps(name_hi, name_lo) if all(text_height(name(st, c), W * cw) <= H * 0.16 for st in row)), name_lo)
        hh = max(text_height(name(st, nz), W * cw) for st in row) / H + 0.01
        dz, dh = None, 0.0
        if detail:
            det = lambda st, z: [_para(st.get("text") or "", z, t, color=t["muted"], align="c", line=1.25)]
            room = row_h - 2 * rh - 0.03 - hh - 0.012 - 0.02
            dz = next((c for c in G.steps(G.below(nz), 12.0) if all(text_height(det(st, c), W * cw) <= H * room for st in row)), None)
            dh = max(min(room, max(text_height(det(st, dz or 12.0), W * cw) for st in row) / H + 0.01), 0.02)
        block = 2 * rh + 0.03 + hh + (0.012 + dh if detail else 0.0)
        cy = _middle(y0, y0 + row_h, block) + rh
        xa = G.col(first) + cw / 2
        xb = G.col(first + k * (len(row) - 1)) + cw / 2
        if len(row) > 1:
            if t.get("node") == "ring":
                _scribble(prims, xa, xb, cy, t["rule"], seed=n, amp=0.004, lw=2)
            elif t.get("node") == "square":
                prims.append(_line(xa, cy, xb, cy, t["accent"], 1.25, dash=True))
            else:
                prims.append(_line(xa, cy, xb, cy, t["rule"], 2.25 if t.get("node") != "numeral" else 0.75))
        for j, st in enumerate(row):
            i = done + j
            x = G.col(first + k * j)
            cx = x + cw / 2
            col = t["accent"] if i % 2 == 0 or t["header"] in ("none",) else t["accent2"]
            node = t.get("node")
            num_col = t.get("on_accent", "#FFFFFF")
            if node == "square":  # Blueprint: an outlined square on the line, the number in monospace
                prims.append(_rect(cx - r, cy - rh, 2 * r, 2 * rh, t["bg"], line=col, lw=1.75))
                num_col = col
            elif node == "ring":  # Chalk: a hand-drawn ring
                prims.append({"type": "oval", "x": cx - r, "y": cy - rh, "w": 2 * r, "h": 2 * rh, "fill": t["bg"], "line": None})
                _ring(prims, cx, cy, r, col, seed=_seed(st.get("title", "")) + i)
                num_col = col
            elif node == "numeral":  # Nature: a small serif numeral on a white disc with a hairline
                prims.append({"type": "oval", "x": cx - r, "y": cy - rh, "w": 2 * r, "h": 2 * rh, "fill": t["bg"], "line": t["ink"], "lw": 0.75})
                num_col = t["ink"]
            elif node == "glow":  # Gradient: a gradient disc
                prims.append(_rect(cx - r, cy - rh, 2 * r, 2 * rh, t["accent"], radius=0.5, grad=(t.get("deep", col), 45)))
            else:
                prims.append({"type": "oval", "x": cx - r, "y": cy - rh, "w": 2 * r, "h": 2 * rh, "fill": col, "line": None})
            nump = _para(str(i + 1), num_size, t, color=num_col, bold=node != "numeral", align="c", line=1.0,
                         font="head" if node == "numeral" else "body")
            if node == "square" and t.get("mono"):
                nump = {**nump, "font": t["mono"][0], "css": t["mono"][1]}
            prims.append(_text(cx - r, cy - rh, 2 * r, 2 * rh, [nump], valign="m", role="badge"))
            prims.append(_text(x, cy + rh + 0.03, cw, hh, name(st, nz)))
            if st.get("text"):
                prims.append(_text(x, cy + rh + 0.03 + hh + 0.012, cw, dh, det(st, dz or 12.0), fit=dz is None))
        done += len(row)
    return False


def _statement(prims, s, t, ctx):
    """A slide that is only its title: the statement large, left-aligned in the middle of the slide."""
    _content_bg(prims, t)
    x, w = G.span(1, 10)
    size, p = _fit(t, "display", lambda z: [_para(s.get("title", ""), z, t, font="head", bold=t["head_bold"], line=1.1)], w, 0.5, hi=44)
    _head_is(t, p[0]["size"], "title")
    th = text_height(p, W * w) / H + 0.01
    top = _middle(G.MY, G.BOTTOM, th + 0.04)
    if t.get("node") == "ring":
        _scribble(prims, x, x + 0.12, top + 0.01, t["accent"], seed=_seed(s.get("title", "")))
    else:
        prims.append(_rect(x, top, 0.05, 0.008, t["accent"], radius=0.5 if t.get("card") == "soft" else 0.0))
    prims.append(_ph(_text(x, top + 0.04, w, max(th, 0.1), p, fit=size is None), "title"))
    return False


def _role(t: dict, role: str, hi: float | None = None, lo: float | None = None, kind: str | None = None) -> tuple[float, float]:
    """(largest, smallest) size for a kind of text on this slide: the theme's range on the type scale (narrowed to
    hi and lo), always under the slide's own title, and the user's size when they set one."""
    a, b = G.scale(t)[role]
    if hi is not None:
        a = min(a, hi)
    if lo is not None:
        b = lo
    b = min(a, b)
    head = (t.get("_st") or {}).get("head")
    if head and role not in ("heading", "display", "numeral"):
        a = min(a, G.below(head))
        b = min(a, b)
    return _rng(t, kind, a, b) if kind else (a, b)


def _fit(t: dict, role: str, make, w: float, h: float, *, hi=None, lo=None, kind=None):
    """fit() in a box of w x h (fractions of the slide) for text of a role (see _role)."""
    return fit(make, W * w, H * h, *_role(t, role, hi, lo, kind))


def _head_is(t: dict, size: float | None, kind: str = "heading") -> None:
    """Remember the size of the slide's title: everything else on the slide is set smaller (unless the user sized
    the title themselves: then their sizes stand as given)."""
    st = t.get("_st")
    if st is None or size is None:
        return
    if t.get("_type"):
        from .slidetype import wanted
        if wanted(t["_type"], kind, size):
            return
    st["head"] = size


def _sub_size(size: float) -> float:
    """A sub-point's size: the next step down the scale."""
    return G.below(size) if any(abs(size - s) < 0.01 for s in G.SIZES) else round(size * 0.84, 1)


def _middle(y0: float, y1: float, h: float) -> float:
    """Where a block h tall starts so that it sits in the middle of the space from y0 to y1."""
    return y0 + max(0.0, y1 - y0 - h) / 2


def _mono(p: dict, t: dict) -> dict:
    mono = t.get("mono", t["body"])
    return {**p, "font": mono[0], "css": mono[1]}


FIGURE_LAYOUTS = ("full", "takeaway", "assertion", "callouts")


FIGURE_SHARE = {"full": 0.6, "takeaway": 0.4, "assertion": 0.45}


_CLAIM_VERB = re.compile(r"\b(is|are|was|were|has|have|had|can|cannot|will|does|do|did|\w{3,}(?:ed|es)|falls?|fell|rises?|rose|grows?|grew|"
                         r"cuts?|beats?|wins?|holds?|needs?|shows?|drops?|scales?|limits?|drives?|sets?|keeps?|gives?|makes?)\b", re.I)


def is_claim(text: str) -> bool:
    """Whether a title is a sentence that asserts something ("Pulsing the flow halves the oscillation"), not a
    topic ("Results")."""
    words = str(text or "").split()
    if len(words) >= 6:
        return True
    return len(words) >= 4 and bool(_CLAIM_VERB.search(" ".join(words[1:])))


def figure_layout(s: dict) -> str:
    """How a figure slide is arranged: what the outline says ("figure_layout"), else from what the slide holds:
    two to four points as callouts beside the figure, one point (or a "takeaway") as the figure with its takeaway
    (70 / 30), a sentence for a title as assertion and evidence, and otherwise the figure over the whole slide."""
    want = s.get("figure_layout")
    if want in FIGURE_LAYOUTS:
        return want
    tops = _tops(s.get("bullets") or [])
    if len(tops) >= 2:
        return "callouts"
    if s.get("takeaway") or len(tops) == 1:
        return "takeaway"
    return "assertion" if is_claim(s.get("title") or "") else "full"


REFS_ONE_COLUMN = 14.0  # a list of references that only fits one column below this size is set in two


def _figure_frame(prims, s, t, ctx, box, have, align="l", lead="", alt=None):
    """The figure (or the frame that says which to insert) in a box, its caption in a line of its own under it.
    box is (x, y, w, h) with the caption's line inside it."""
    x, y, w, h = box
    cap = s.get("caption") or ""
    fig_n = s.get("figure") or 0
    cap_h = 0.0
    if cap:
        cp = [_para(lead + cap, G.LABEL, t, color=t["muted"], italic=not lead, align=align, line=1.15)]
        cap_h = min(0.09, text_height(cp, W * w) / H + 0.02)  # (room for an italic line's descenders)
        prims.append(_text(x, y + h - cap_h + 0.008, w, cap_h - 0.008, cp, role="caption"))
    fh = h - cap_h
    if have:
        prims.append({"type": "pic", "x": x, "y": y, "w": w, "h": fh, "figure": fig_n,
                      "alt": alt or alt_text(s), "ph": "pic", **_chart_as(s)})
    else:
        ref = s.get("figure_ref") or ""
        msg = f"Insert: {ref}" if ref else (f"Figure {fig_n}" if fig_n else "Figure")
        prims.append(_rect(x, y, w, fh, t["surface"], line=t["rule"], radius=0.02, lw=1))
        prims.append(_text(x + G.PADX, y, w - 2 * G.PADX, fh, [_para(msg, 16, t, color=t["muted"], align="c", italic=True)], valign="m",
                           role="placeholder"))
    return fh


def _chart_as(s: dict) -> dict:
    """What the slide says about its chart in the .pptx ("editable": PowerPoint's own chart, "pictures": a
    picture), for its figure's primitive; nothing when it leaves that to the deck."""
    return {"chart_as": s["chart_as"]} if s.get("chart_as") in ("editable", "pictures") else {}


def alt_text(s: dict) -> str:
    """What a figure is, for someone who can't see it: its caption, else the slide's title, else its number."""
    n = s.get("figure") or 0
    return Mx.plain_text(str(s.get("alt") or s.get("caption") or s.get("title") or (f"Figure {n}" if n else "Figure"))).strip()


def _tall_cols(asp: float, h: float, lo: int, hi: int) -> int:
    """How many columns a tall figure of this aspect needs at height h (a fraction of the slide), within lo to hi."""
    want = h * H * asp / W
    for n in range(lo, hi + 1):
        if G.span(1, n)[1] >= want:
            return n
    return hi


# ---------------------------------------------------------------- a dated timeline
_MONTHS = {m: i + 1 for i, m in enumerate(("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"))}
_MONTH_NAMES = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
_MON = r"(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?"
MAX_EVENTS = 24


def _ordinal(y: int, m: int = 1, d: int = 1) -> float | None:
    import datetime
    try:
        return float(datetime.date(y, m, d).toordinal())
    except ValueError:
        return None


def parse_date(text) -> float | None:
    """When a timeline's event is, as a day number (None when the words are not a date): "2026-03-14", "2026-03",
    "2026", "Q2 2026", "Mar 2026", "14 March 2026", "March 14, 2026", "3/14/2026", "14.03.2026". A date that names
    only a month, a quarter or a year is placed in the middle of it."""
    t = str(text or "").strip().lower()
    if not t:
        return None
    m = re.fullmatch(r"(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})", t)
    if m:
        return _ordinal(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    m = re.fullmatch(r"(\d{4})[-/](\d{1,2})", t)
    if m:
        return _ordinal(int(m.group(1)), int(m.group(2)), 15)
    m = re.fullmatch(r"(?:fy\s*)?(\d{4})", t)
    if m and 1000 <= int(m.group(1)) <= 9999:
        return _ordinal(int(m.group(1)), 7, 1)
    m = re.fullmatch(r"q([1-4])[\s,/-]*(\d{4})", t) or re.fullmatch(r"(\d{4})[\s,/-]*q([1-4])", t)
    if m:
        a, b = int(m.group(1)), int(m.group(2))
        q, y = (a, b) if a <= 4 else (b, a)
        return _ordinal(y, 3 * q - 1, 15)
    m = re.fullmatch(rf"(\d{{1,2}})(?:st|nd|rd|th)?\s+{_MON},?\s+(\d{{4}})", t)
    if m:
        return _ordinal(int(m.group(3)), _MONTHS[m.group(2)], int(m.group(1)))
    m = re.fullmatch(rf"{_MON}\s+(\d{{1,2}})(?:st|nd|rd|th)?,?\s+(\d{{4}})", t)
    if m:
        return _ordinal(int(m.group(3)), _MONTHS[m.group(1)], int(m.group(2)))
    m = re.fullmatch(rf"{_MON},?\s+(\d{{4}})", t)
    if m:
        return _ordinal(int(m.group(2)), _MONTHS[m.group(1)], 15)
    m = re.fullmatch(r"(\d{1,2})/(\d{1,2})/(\d{4})", t)  # month first, as it is written in the United States
    if m:
        return _ordinal(int(m.group(3)), int(m.group(1)), int(m.group(2))) or _ordinal(int(m.group(3)), int(m.group(2)), int(m.group(1)))
    m = re.fullmatch(r"(\d{1,2})\.(\d{1,2})\.(\d{4})", t)
    if m:
        return _ordinal(int(m.group(3)), int(m.group(2)), int(m.group(1)))
    return None


def date_label(text) -> str:
    """A date as the slide says it: "2026-03-14" reads "14 Mar 2026" and "2026-03" "Mar 2026"; other words stay."""
    t = str(text or "").strip()
    m = re.fullmatch(r"(\d{4})-(\d{1,2})(?:-(\d{1,2}))?", t)
    if m and 1 <= int(m.group(2)) <= 12:
        mon = _MONTH_NAMES[int(m.group(2)) - 1]
        return f"{int(m.group(3))} {mon} {m.group(1)}" if m.group(3) else f"{mon} {m.group(1)}"
    return t


def timeline_days(events: list[dict]) -> list[float]:
    """Each event's day number, in the order given. An event without a readable date stands between its neighbours
    (evenly, when several follow one another); when no date can be read the events are a day apart."""
    days = [parse_date(e.get("date")) for e in events]
    known = [i for i, d in enumerate(days) if d is not None]
    if not known:
        return [float(i) for i in range(len(days))]
    for i, d in enumerate(days):
        if d is not None:
            continue
        a = max((k for k in known if k < i), default=None)
        b = min((k for k in known if k > i), default=None)
        if a is None:
            days[i] = days[b] - (b - i) * 30.0
        elif b is None:
            days[i] = days[a] + (i - a) * 30.0
        else:
            days[i] = days[a] + (days[b] - days[a]) * (i - a) / (b - a)
    return days


def _axis_ticks(d0: float, d1: float, fits) -> list[tuple[float, str, str]]:
    """The ruler of a timeline from day d0 to d1: [(day, its label, its label with the year)] in the finest unit
    (days, weeks, months, quarters, years) whose labels fit side by side (fits(the labels) says)."""
    import datetime
    a, b = datetime.date.fromordinal(int(math.floor(d0))), datetime.date.fromordinal(int(math.ceil(d1)))
    span = d1 - d0

    def months(step):
        out, y, m = [], a.year, a.month
        m = ((m - 1) // step) * step + 1
        while (y, m) <= (b.year, b.month):
            out.append(datetime.date(y, m, 1))
            m += step
            if m > 12:
                y, m = y + 1, m - 12
        return out

    def named(ds, fmt):
        return [(float(d.toordinal()), fmt(d), f"{fmt(d)} {d.year}") for d in ds if d0 <= d.toordinal() <= d1]

    day = lambda d: f"{d.day} {_MONTH_NAMES[d.month - 1]}"
    tries = []
    if span <= 21:
        tries.append(named([datetime.date.fromordinal(k) for k in range(a.toordinal(), b.toordinal() + 1)], day))
    if span <= 150:
        first = a.toordinal() - a.weekday()
        tries.append(named([datetime.date.fromordinal(k) for k in range(first, b.toordinal() + 1, 7)], day))
    if span <= 365 * 3:
        tries.append(named(months(1), lambda d: _MONTH_NAMES[d.month - 1]))
    if span <= 365 * 8:
        tries.append(named(months(3), lambda d: f"Q{(d.month - 1) // 3 + 1}"))
    for step in (1, 2, 5, 10, 20, 50, 100):
        ys = [datetime.date(y, 1, 1) for y in range(a.year - a.year % step, b.year + 1, step) if y >= 1]
        tries.append([(float(d.toordinal()), str(d.year), str(d.year)) for d in ys if d0 <= d.toordinal() <= d1])
    for ticks in tries:
        year, labs = None, []
        for d, short, long_ in ticks:  # the year is said on the first label and where it changes
            y = datetime.date.fromordinal(int(d)).year
            labs.append(long_ if y != year else short)
            year = y
        if ticks and fits(labs):
            return ticks
    return tries[-1][:1]


def _spread(want: list[float], w: float, gap: float, lo: float, hi: float) -> list[float]:
    """Centres for boxes w wide that want to stand at want (in order), moved as little as it takes to keep them gap
    apart and between lo and hi: pushed apart from the left and from the right, and the middle of the two taken."""
    n = len(want)
    if not n:
        return []
    a, b = lo + w / 2, hi - w / 2
    step = w + gap
    if n > 1 and step * (n - 1) > b - a:  # more than fit side by side: evenly, as close as they must be
        step = max(0.0, (b - a) / (n - 1))
    left = []
    for i, c in enumerate(want):
        c = min(max(c, a), b)
        left.append(max(c, left[-1] + step) if i else c)
    over = left[-1] - b
    if over > 0:
        left[-1] = b
        for i in range(n - 2, -1, -1):
            left[i] = min(left[i], left[i + 1] - step)
    right = [0.0] * n
    for i in range(n - 1, -1, -1):
        c = min(max(want[i], a), b)
        right[i] = min(c, right[i + 1] - step) if i < n - 1 else c
    if right[0] < a:
        right[0] = a
        for i in range(1, n):
            right[i] = max(right[i], right[i - 1] + step)
    return [(p + q) / 2 for p, q in zip(left, right)]


def timeline_layout(events: list[dict], t: dict, w: float, room: float, sizes: tuple[float, float] = (16.0, 9.5)) -> dict:
    """Where a timeline's events go: {"order" (the events by date), "days", "side" (0 above the axis, 1 below, in
    turn), "centre" (each label's middle, a fraction of the width from the axis's left end), "label" (their width),
    "size", "lane" (the height a side's labels have), "lead" (the height of the leaders between the axis and the
    labels), "fits"}. The events are placed to scale along the axis; their labels stand over them where there is
    room and are moved apart where dates crowd, each joined to its date by a leader, and never overlap. w is the
    axis's width and room the height of the space, both fractions of the slide."""
    days = timeline_days(events)
    order = sorted(range(len(events)), key=lambda i: (days[i], i))
    side = {i: k % 2 for k, i in enumerate(order)}
    per = max(1, max(sum(1 for i in order if side[i] == sd) for sd in (0, 1)) if order else 1)
    gap = 10.0 / W
    label = min(G.span(1, 3)[1], (w - (per - 1) * gap) / per)
    detail = len(events) <= 8
    band = TIMELINE_BAND / H
    hi, lo = sizes

    def paras(e, z):
        out = []
        if e.get("date"):
            out.append(_para(date_label(e["date"]), z, t, color=t["accent"], bold=True, align="c", line=1.1))
        if e.get("title"):
            out.append(_para(e["title"], z, t, align="c", line=1.1))
        if detail and e.get("text"):
            out.append(_para(e["text"], G.below(z) if z > lo else z, t, color=t["muted"], align="c", line=1.1))
        return out or [_para("", z, t, align="c")]

    def need(z):
        return max((text_height(paras(e, z), W * label) for e in events), default=0.0) / H + 0.004

    def whole(z):  # no word of a label is wider than the label (it would be broken in the middle)
        css = t["body"][1]
        return all(wd <= W * label for e in events for txt, bold in ((date_label(e.get("date")), True), (e.get("title") or "", False))
                   for wd in G.word_widths(txt, z, css, bold))

    d0, d1 = (days[order[0]], days[order[-1]]) if order else (0.0, 1.0)
    lead = 0.045 if len(events) <= 8 else 0.07  # crowded dates: longer leaders, so they fan out less flatly
    lane = (room - band) / 2 - lead
    size, fits = lo, False
    for z in G.steps(hi, lo):
        if need(z) <= lane and (whole(z) or z <= lo):
            size, fits = z, True
            break
    return {"order": order, "days": days, "side": side, "label": label, "size": size, "lane": lane, "lead": lead,
            "fits": fits, "paras": paras, "gap": gap, "span": (d0, d1)}


TIMELINE_BAND = 30.0  # the height of the axis: a ruler with the years or months written in it, in points


def _timeline(prims, s, t, ctx):
    """Events with their dates, placed to scale along a ruler across the slide: labels above and below in turn, each
    joined to its date, moved apart where the dates crowd; today marked when the slide asks."""
    _content_bg(prims, t)
    y = _header(prims, s, t)
    events = [e for e in (s.get("events") or []) if isinstance(e, dict)][:MAX_EVENTS]
    from . import slides_gantt as Gn
    if Gn.is_gantt(events):  # events that last (a start and an end): a gantt chart, bars under the same ruler
        return Gn.draw(prims, s, t, ctx, events, y)
    x, w = G.span(1, 12)
    cap = s.get("caption") or ""
    cp = [_para(cap, G.LABEL, t, color=t["muted"], italic=True)] if cap else []
    cap_h = min(0.09, text_height(cp, W * w) / H + 0.02) if cap else 0.0
    room = G.BOTTOM - y - cap_h
    lay = timeline_layout(events, t, w, room, _role(t, "body", 20 if len(events) <= 6 else 18 if len(events) <= 10 else 16, 9.5, kind=None))
    band = TIMELINE_BAND / H
    by = y + (room - band) / 2
    order, days, side = lay["order"], lay["days"], lay["side"]
    d0, d1 = lay["span"]
    today = None
    if s.get("today"):
        today = parse_date(ctx.get("date")) if s["today"] is True else parse_date(s["today"])
        if today is not None:
            today = float(int(today)) if s["today"] is True else today
    span_ = max(d1 - d0, 1.0)
    if today is not None and d0 - span_ * 0.5 <= today <= d1 + span_ * 0.5:
        d0, d1 = min(d0, today), max(d1, today)  # today a little outside the events still shows; far outside it would squeeze them
    elif today is not None:
        today = None
    span_ = max(d1 - d0, 1.0)
    pad = span_ * 0.04
    a0, a1 = d0 - pad, d1 + pad
    inset = 8.0 / W
    X = lambda d: x + inset + (d - a0) / (a1 - a0) * (w - 2 * inset)
    soft = t.get("card") == "soft"
    outline = t.get("card") in ("outline", "board")
    prims.append(_rect(x, by, w, band, None if outline else t["surface"], line=t["rule"], radius=0.5 if soft else 0.0, lw=0.75, role="axis"))
    ground = t["bg"] if outline else t["surface"]
    # the ruler: the finest unit whose labels fit beside each other
    css = t["body"][1]
    tz = G.LABEL
    tick_w = lambda lab: G.width(lab, tz, css) / W + 6.0 / W
    fits = lambda labs: sum(tick_w(lab) + 8.0 / W for lab in labs) <= w - 2 * inset
    ticks = _axis_ticks(a0, a1, fits) if events else []
    today_box = None
    tag_w = G.width("Today", tz, css, True) / W + 8.0 / W
    if today is not None:
        tx = X(today)
        left = tx + tag_w > x + w - inset  # no room on the right of the line: the word goes on its left
        today_box = (tx - tag_w, tx) if left else (tx, tx + tag_w)
    mark = G.pick(t["accent2"], [ground, t["bg"]], G.AA_LARGE, [t["accent"], t["ink"]])
    last, year = x, None
    import datetime as _dt
    for d, short, long_ in ticks:
        tx_ = X(d)
        prims.append(_line(tx_, by + band * 0.2, tx_, by + band * 0.8, t["rule"], 0.75))
        yr = _dt.date.fromordinal(int(d)).year
        lab = long_ if yr != year else short  # the year on the first label shown and where it changes
        tw = tick_w(lab)
        if tx_ + 4.0 / W < last or tx_ + tw > x + w - 2.0 / W:
            continue
        if today_box and not (tx_ + tw < today_box[0] - 2.0 / W or tx_ > today_box[1] + 2.0 / W):
            continue
        year = yr
        prims.append(_text(tx_ + 4.0 / W, by, tw, band, [_para(lab, tz, t, color=t["muted"], line=1.0)], valign="m", role="tick"))
        last = tx_ + tw
    dot = G.pick(t["accent"], [t["bg"], ground], G.AA_LARGE, [t.get("deep") or "", t["ink"]])
    r = 4.5 / W
    rh = r * W / H
    for sd in (0, 1):
        mine = [i for i in order if side[i] == sd]
        centres = _spread([X(days[i]) for i in mine], lay["label"], lay["gap"], x, x + w)
        lead = lay["lead"]
        edge = by if sd == 0 else by + band
        near = edge - lead if sd == 0 else edge + lead
        for c, i in zip(centres, mine):
            e = events[i]
            ex = X(days[i])
            tip = near + (0.006 if sd == 0 else -0.006)
            prims.append({**_line(ex, edge, c, tip, t["muted"], 0.75), "role": "leader"})
            past = today is None or days[i] <= today
            prims.append({"type": "oval", "x": ex - r, "y": edge - rh, "w": 2 * r, "h": 2 * rh, "fill": dot if past else t["bg"],
                          "line": dot, "lw": 1.5, "role": "event"})
            top = near - lay["lane"] if sd == 0 else near
            prims.append(_text(c - lay["label"] / 2, top, lay["label"], lay["lane"], lay["paras"](e, lay["size"]),
                               valign="b" if sd == 0 else "t", role="event-label", fit=not lay["fits"]))
    if today is not None:
        tx = X(today)
        prims.append({**_line(tx, by - 0.014, tx, by + band + 0.014, mark, 2.0), "role": "today"})
        prims.append(_text(today_box[0] + 4.0 / W, by, tag_w - 4.0 / W, band, [_para("Today", tz, t, color=mark, bold=True, line=1.0)],
                           valign="m", role="today-tag"))
    if cap:
        prims.append(_text(x, G.BOTTOM - cap_h + 0.012, w, cap_h - 0.012, cp, role="caption"))
    return False


# ---------------------------------------------------------------- a comparison matrix
_MARK_YES = ("yes", "y", "true", "tick", "check", "checked", "ok", "full", "supported", "pass", "\u2713", "\u2714", "\u2611", "\u2705", "+")
_MARK_NO = ("no", "n", "false", "cross", "none", "unsupported", "fail", "\u2717", "\u2718", "\u2715", "\u2716", "\u274c", "x", "\u00d7")
_MARK_PART = ("partial", "partly", "part", "some", "half", "limited", "mixed", "maybe", "~", "\u25d0", "\u25d1", "\u00b1", "+/-")
_MARK_BLANK = ("", "-", "\u2013", "\u2014", "n/a", "na", "...", "\u2026")
MATRIX_ROW_MAX = 64.0  # a row of a matrix is at most this tall (points): a short matrix is not stretched over the slide


def mark_of(text) -> str | None:
    """What a matrix cell draws for its words: "yes" a tick, "no" a cross, "partial" a half-filled circle, "" a
    dash (nothing to say); None: the words themselves are shown."""
    t = str(text if text is not None else "").strip().lower()
    if t in _MARK_BLANK:
        return ""
    if t in _MARK_YES:
        return "yes"
    if t in _MARK_NO:
        return "no"
    if t in _MARK_PART:
        return "partial"
    return None


def _mark(prims, kind: str, cx: float, cy: float, pt: float, color: str) -> None:
    """A matrix mark drawn as shapes (never a character of a font, which another computer may not have): a tick, a
    cross, a circle with its left half filled, or a short dash; pt across, centred at (cx, cy)."""
    hx, hy = pt / 2 / W, pt / 2 / H
    P = lambda u, v: (cx + (u - 0.5) * 2 * hx, cy + (v - 0.5) * 2 * hy)
    tag = {"role": "mark", "mark": kind or "none"}
    lw = max(1.5, pt / 7)
    if kind == "yes":
        prims.append({**_poly([P(0.1, 0.55), P(0.38, 0.82), P(0.9, 0.2)], line=color, lw=lw, closed=False), **tag})
    elif kind == "no":
        prims.append({**_line(*P(0.18, 0.18), *P(0.82, 0.82), color, lw), **tag})
        prims.append({**_line(*P(0.82, 0.18), *P(0.18, 0.82), color, lw), "role": "mark-part"})
    elif kind == "partial":
        half = [P(0.5 - 0.42 * math.sin(a), 0.5 - 0.42 * math.cos(a)) for a in [k * math.pi / 12 for k in range(13)]]
        prims.append({**_poly(half, fill=color), "role": "mark-part"})
        prims.append({"type": "oval", "x": cx - hx * 0.84, "y": cy - hy * 0.84, "w": hx * 1.68, "h": hy * 1.68, "fill": None,
                      "line": color, "lw": max(1.25, pt / 9), **tag})
    else:
        prims.append({**_line(*P(0.3, 0.5), *P(0.7, 0.5), color, 1.25), **tag})


def matrix_layout(opts: list, crit: list, cells: list, t: dict, w: float, room: float, sizes: tuple[float, float] = (18.0, 9.5),
                  corner: str = "", emph: int = 0) -> dict:
    """A comparison matrix measured: {"first" (how many of the grid's columns the criteria have), "size", "head"
    (the header row's height) and "rows" (each row's), in fractions of the slide, "icon" (a mark's width in points),
    "fits"}. One type size for the whole matrix: the largest at which every name and every cell fits."""
    css = t["body"][1]
    n = max(1, len(opts))
    hi, lo = sizes
    pad_x, pad_y = 12.0, 10.0
    # the criteria have as many of the grid's columns as their longest name needs on one line (fewer when there are
    # many options to make room for)
    longest = max([G.width(c, 16.0 if n <= 4 else 14.0, css) for c in crit] + [0.0])
    most = 5 if n <= 3 else 4 if n <= 6 else 3
    first = next((k for k in range(2, most + 1) if G.span(1, k)[1] * W - pad_x >= longest), most)
    fw = G.span(1, first)[1] * W
    cw = (w * W - fw - G.GUTTER) / n
    head, rows, size, fits = 0.0, [], lo, False
    for z in G.steps(hi, lo):
        icon = max(14.0, min(24.0, z * 1.15))
        head = max([lines_for(o, z, max(20.0, cw - pad_x), css, True) for o in opts] + [lines_for(corner, z, fw - pad_x, css) if corner else 1]) * z * 1.15 + pad_y
        rows = []
        for i, c in enumerate(crit):
            row = cells[i] if i < len(cells) else []
            tall = lines_for(c, z, fw - pad_x, css) * z * 1.15
            for j, v in enumerate(row[:n]):
                if mark_of(v) is None:
                    tall = max(tall, lines_for(str(v), z, max(20.0, cw - pad_x), css, j + 1 == emph) * z * 1.15)
            rows.append(max(tall, icon) + pad_y)
        size = z
        whole = all(wd <= cw - pad_x for o in opts for wd in G.word_widths(o, z, css, True)) and \
            all(wd <= cw - pad_x for r in cells for v in r[:n] if mark_of(v) is None for wd in G.word_widths(str(v), z, css, True)) and \
            all(wd <= fw - pad_x for c in crit for wd in G.word_widths(c, z, css))
        if head + sum(rows) <= room * H and (whole or z <= lo):  # no word broken in the middle of a narrow column
            fits = True
            break
    if fits:  # room to spare: every row as tall as the tallest may be, as far as the slide has room
        spare = room * H - head - sum(rows)
        want = [max(0.0, MATRIX_ROW_MAX - r) for r in rows]
        f = min(1.0, spare / sum(want)) if sum(want) > 0 else 0.0
        rows = [r + a * f for r, a in zip(rows, want)]
    return {"first": first, "size": size, "head": head / H, "rows": [r / H for r in rows], "icon": max(14.0, min(24.0, size * 1.15)),
            "fits": fits}


def _matrix(prims, s, t, ctx):
    """Options as columns against criteria as rows: a tick, a cross or a half mark in each cell (drawn, not typed),
    or a few words; one option may be brought out."""
    _content_bg(prims, t)
    y = _header(prims, s, t)
    opts = [str(o) for o in (s.get("options") or [])][:8]
    crit = [str(c) for c in (s.get("criteria") or [])][:10]
    n = max(1, len(opts))
    cells = [[str(v) for v in (r or [])][:n] + [""] * (n - len(r or [])) for r in (s.get("cells") or [])]
    cells = (cells + [[""] * n] * len(crit))[:len(crit)]
    x, w = G.span(1, 12)
    cap = s.get("caption") or ""
    cp = [_para(cap, G.LABEL, t, color=t["muted"], italic=True)] if cap else []
    cap_h = min(0.09, text_height(cp, W * w) / H + 0.02) if cap else 0.0
    try:
        emph = int(s.get("emphasis") or 0)
    except (TypeError, ValueError):
        emph = 0
    emph = emph if 0 < emph <= len(opts) else 0
    corner = str(s.get("corner") or "")
    room = G.BOTTOM - y - cap_h
    lay = matrix_layout(opts, crit, cells, t, w, room, _role(t, "body", 20 if n <= 4 else 18, 9.5, kind=None), corner, emph)
    z = lay["size"]
    total = lay["head"] + sum(lay["rows"])
    top = _middle(y, G.BOTTOM, min(room, total) + cap_h)
    fx, fw = G.span(1, lay["first"])
    ox = G.col(lay["first"] + 1)
    cw = (x + w - ox) / n
    pad = 6.0 / W
    tint = _tint(t["accent"], t["bg"], 0.14)
    if emph:  # the option brought out: a tinted column under a bar in the accent
        ex = ox + (emph - 1) * cw
        prims.append(_rect(ex, top, cw, total, tint, radius=0.0, role="emphasis"))
        prims.append(_rect(ex, top, cw, 3.0 / H, t["accent"], role="emphasis-bar"))
    if corner:
        prims.append(_text(fx, top, fw, lay["head"], [_para(corner, z, t, color=t["muted"], line=1.15)], valign="b", role="corner"))
    for j, o in enumerate(opts):
        prims.append(_text(ox + j * cw + pad, top, cw - 2 * pad, lay["head"] - 4.0 / H,
                           [_para(o, z, t, bold=True, align="c", line=1.15)], valign="b", role="option", fit=not lay["fits"]))
    yy = top + lay["head"]
    prims.append(_line(x, yy, x + w, yy, t["ink"], 1.0))
    yes = lambda g: G.pick(t["accent"], [g], G.AA_LARGE, [t.get("deep") or "", t["ink"]])
    part = lambda g: G.pick(t["accent2"], [g], G.AA_LARGE, [t["ink"]])
    no = lambda g: G.pick(t["muted"], [g], G.AA_LARGE, [t["ink"]])
    for i, c in enumerate(crit):
        rh = lay["rows"][i]
        prims.append(_text(fx, yy, fw, rh, [_para(c, z, t, line=1.15)], valign="m", role="criterion", fit=not lay["fits"]))
        for j in range(n):
            v = cells[i][j]
            g = tint if j + 1 == emph else t["bg"]
            cx, cy = ox + (j + 0.5) * cw, yy + rh / 2
            m = mark_of(v)
            if m is None:
                prims.append(_text(ox + j * cw + pad, yy, cw - 2 * pad, rh,
                                   [_para(v, z, t, align="c", bold=j + 1 == emph, line=1.15)], valign="m", role="cell", fit=not lay["fits"]))
            else:
                _mark(prims, m, cx, cy, lay["icon"], yes(g) if m == "yes" else part(g) if m == "partial" else no(g))
        yy += rh
        if i < len(crit) - 1:
            prims.append(_line(x, yy, x + w, yy, t["rule"], 0.5))
    prims.append(_line(x, yy, x + w, yy, t["ink"], 1.0))
    if cap:
        prims.append(_text(x, yy + 0.012, w, cap_h - 0.012, cp, role="caption"))
    return False


# ---------------------------------------------------------------- the backup section
def _backup(prims, s, t, ctx):
    """The divider before the backup slides: quiet (the theme's surface, no field of colour), so nobody takes it for
    a part of the talk; it says how many backup slides follow and how they are numbered."""
    _fill_bg(prims, t, "surface" if t.get("surface") else "bg")
    x, w = G.span(1, 10)
    title = s.get("title") or "Backup"
    size, p = _fit(t, "display", lambda z: [_para(title, z, t, font="head", bold=t["head_bold"], line=1.1)], w, 0.3, hi=44)
    _head_is(t, p[0]["size"], "title")
    th = text_height(p, W * w) / H + 0.01
    n = int(ctx.get("backup_total") or 0)
    sub = s.get("subtitle") or (f"Slides B1 to B{n}, for the questions" if n > 1 else "Slide B1, for the questions" if n == 1 else "")
    sp = _lines(sub, _role(t, "lead", hi=18)[0], t, color=t["muted"]) if sub else []
    sh = text_height(sp, W * w) / H + 0.01 if sp else 0.0
    top = _middle(G.MY, G.BOTTOM, th + 0.04 + (sh + 0.02 if sp else 0.0))
    if t.get("node") == "ring":
        _scribble(prims, x, x + 0.12, top + 0.01, t["accent"], seed=_seed(title))
    else:
        prims.append(_rect(x, top, 0.05, 0.008, t["accent"], radius=0.5 if t.get("card") == "soft" else 0.0))
    _deco(prims[-1])
    prims.append(_ph(_text(x, top + 0.04, w, max(th, 0.1), p, fit=size is None), "title"))
    if sp:
        prims.append(_ph(_text(x, top + 0.04 + max(th, 0.1) + 0.02, w, sh, sp), "subtitle"))
    return False


_KINDS = {"statement": _statement, "title": _title, "section": _section, "closing": _closing, "bullets": _bullets, "two-column": _two,
          "figure": _figure, "image": _image, "quote": _quote, "stat": _stat, "table": _table, "process": _process,
          "agenda": _agenda, "references": _references, "timeline": _timeline, "matrix": _matrix, "backup": _backup}


def _key(text) -> str:
    return re.sub(r"[\W_]+", " ", re.sub(r"^\s*\d+[.):]\s*", "", str(text or ""))).strip().lower()


def section_numbers(planned: list[dict]) -> dict[int, int]:
    """Each section slide's number, by its place in planned. The outline slide's order when it lists every section
    (a section it calls 03 is 03 on its own slide, even when the outline has other lines too); otherwise 1, 2, 3
    in the order they come."""
    secs = [i for i, s in enumerate(planned) if s.get("layout") == "section"]
    agenda = next((s for s in planned if s.get("layout") == "agenda"), None)
    if agenda:
        order = [_key(x) for x in _flat(agenda.get("bullets") or []) if x]
        keys = [_key(planned[i].get("title")) for i in secs]
        if all(k in order for k in keys) and len(set(keys)) == len(keys):
            return {i: order.index(k) + 1 for i, k in zip(secs, keys)}
    return {i: n + 1 for n, i in enumerate(secs)}


# slides that belong to the deck, not to the section before them: they carry no section kicker
NO_KICKER = ("title", "section", "closing", "agenda", "references", "backup")


def render_deck(planned: list[dict], theme_key_: str, cite_label=None, has_figure=None, deck_note: str = "",
                theme: dict | None = None, content_top: float | None = None, only=None, fig_aspect=None,
                typ: dict | None = None, date: str | None = None) -> list[list[dict] | None]:
    """Primitives for every planned slide (slide numbers, section numbers and citation labels filled in)."""
    label = cite_label or (lambda c: c)
    total = len(planned)
    if date is None:
        import datetime
        date = datetime.date.today().isoformat()
    numbers = section_numbers(planned)
    from . import slides_lint as _lint
    out, sec, sec_title = [], 0, ""
    spare = sum(1 for s in planned if s.get("backup"))
    for i, s in enumerate(planned):
        if s.get("layout") == "backup":  # the backup slides are a part of their own, called "Backup" above their titles
            sec, sec_title = 0, s.get("title") or "Backup"
        if s.get("layout") == "section":
            sec = numbers[i]
            sec_title = s.get("title") or ""
        if only is not None and s.get("layout") not in only:
            out.append(None)
            continue
        own = s.get("layout") not in NO_KICKER and not (s.get("auto") and s.get("src") is None)
        ctx = {"n": i + 1, "total": total, "section_no": sec if s.get("layout") == "section" else None,
               "cites": [label(c) for c in (s.get("cite") or [])] if s.get("layout") not in ("references",) else [],
               "has_figure": has_figure or (lambda n: False), "deck_note": deck_note, "theme": theme,
               "content_top": content_top, "fig_aspect": fig_aspect or (lambda n: None),
               "kicker": _clip_words(Mx.plain_text(sec_title), 40) if own else "", "kicker_no": (sec or None) if own else None, "type": typ,
               "date": date, "number": f"B{s['backup_no']}" if s.get("backup") and s.get("backup_no") else None,
               "backup_total": spare}
        out.append(render(s, theme_key_, ctx))
        _lint.after_render(s, out[-1])  # the slide's score: text that still does not fit
    return out


def _clip_words(text: str, cap: int) -> str:
    from .slides import _clip
    return _clip(text, cap)
