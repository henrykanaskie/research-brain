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

Text is fitted the way a designer would: the biggest size in a range that fits the box (estimated from the
font's average character width), then the list is split over slides rather than shrunk below the smallest.
"""
from __future__ import annotations

import math
import re

W, H = 960.0, 540.0  # a 13.333 x 7.5 in slide, in points

SANS = "Calibri, Carlito, 'Segoe UI', 'Helvetica Neue', Helvetica, Arial, sans-serif"
SERIF = "Georgia, 'Times New Roman', Times, serif"
ARIAL = "Arial, 'Helvetica Neue', Helvetica, 'Liberation Sans', sans-serif"
MONO = "Consolas, Menlo, 'Courier New', monospace"
TREB = "'Trebuchet MS', 'Gill Sans', Helvetica, Arial, sans-serif"

# Each theme: colours, fonts (the name written in the file, and the stack the preview uses), and its manner.
THEMES: dict[str, dict] = {
    "lab": {
        "name": "Lab", "about": "Clean and light, with a blue accent",
        "bg": "#FFFFFF", "surface": "#F2F5F9", "ink": "#18212B", "muted": "#5B6777", "accent": "#1F5FAD",
        "accent2": "#E08A3C", "rule": "#D8DFE8", "on_accent": "#FFFFFF", "deep": "#143F78",
        "head": ("Calibri", SANS), "body": ("Calibri", SANS), "head_bold": True,
        "title_bg": "accent", "section_bg": "accent", "closing_bg": "accent", "header": "bar",
        "field": ("accent", "deep"), "stat_field": True,
    },
    "conference": {
        "name": "Conference", "about": "Bold dark title slides, a dark header band",
        "bg": "#FFFFFF", "surface": "#F1F3F7", "ink": "#0E1726", "muted": "#566175", "accent": "#E8A33A",
        "accent2": "#3FA7B5", "rule": "#D7DCE5", "on_accent": "#0E1726", "dark": "#0E1726", "dark2": "#1A2840",
        "on_dark": "#FFFFFF", "on_dark_muted": "#B9C4D6",
        "head": ("Arial", ARIAL), "body": ("Arial", ARIAL), "head_bold": True,
        "title_bg": "dark", "section_bg": "dark", "closing_bg": "dark", "header": "band",
        "field": ("dark", "dark2"), "stat_field": True,
    },
    "minimal": {
        "name": "Minimal", "about": "Lots of white space, serif titles",
        "bg": "#FFFFFF", "surface": "#F6F6F4", "ink": "#141414", "muted": "#707070", "accent": "#141414",
        "accent2": "#9A9A9A", "rule": "#DADADA", "on_accent": "#FFFFFF",
        "head": ("Georgia", SERIF), "body": ("Calibri", SANS), "head_bold": False,
        "title_bg": "bg", "section_bg": "bg", "closing_bg": "bg", "header": "none", "editorial": True,
    },
    "paper": {
        "name": "Paper", "about": "Academic and figure-forward, warm paper and a burgundy accent",
        "bg": "#FBF9F4", "surface": "#F2EEE4", "ink": "#23211D", "muted": "#6B6457", "accent": "#8C1D1D",
        "accent2": "#2F5D50", "rule": "#D9D1C1", "on_accent": "#FFFFFF",
        "head": ("Georgia", SERIF), "body": ("Calibri", SANS), "head_bold": False,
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
        "head": ("Arial", ARIAL), "body": ("Arial", ARIAL), "mono": ("Consolas", MONO), "head_bold": True,
        "title_bg": "dark", "section_bg": "dark", "closing_bg": "dark", "header": "blueprint",
        "field": ("dark", "dark2"), "motif": "grid", "card": "outline", "node": "square", "footer": "fraction",
        "stat_field": True, "figure_on": "bg",
    },
    # journal-style: white, a generous serif, thin rules and a small kicker over each title, figures large
    "nature": {
        "name": "Nature", "about": "Journal-style: generous serif, thin rules, figure-forward",
        "bg": "#FFFFFF", "surface": "#F3F5F2", "ink": "#1A1D1B", "muted": "#5E6661", "accent": "#0F6B5E",
        "accent2": "#B5651D", "rule": "#CFD6D1", "on_accent": "#FFFFFF",
        "head": ("Georgia", SERIF), "body": ("Georgia", SERIF), "head_bold": False,
        "title_bg": "bg", "section_bg": "bg", "closing_bg": "bg", "header": "kicker", "figure_forward": True,
        "motif": "rules", "card": "rule", "node": "numeral",
    },
    # modern: soft violet, blue and teal gradients on title, section and big-number slides, rounded cards, glowing orbs
    "gradient": {
        "name": "Gradient", "about": "Modern: soft gradients, rounded cards, glowing shapes",
        "bg": "#FFFFFF", "surface": "#F3F2FB", "ink": "#1B1A33", "muted": "#5D5B78", "accent": "#5B4BDB",
        "accent2": "#14A3A8", "rule": "#E1DEF3", "on_accent": "#FFFFFF", "deep": "#2B7BD8",
        "on_dark": "#FFFFFF", "on_dark_muted": "#E2E0FA",
        "head": ("Calibri", SANS), "body": ("Calibri", SANS), "head_bold": True,
        "title_bg": "accent", "section_bg": "accent", "closing_bg": "accent", "header": "pill",
        "field": ("accent", "deep"), "stops": ["#5B4BDB", "#2B7BD8", "#14A3A8"], "motif": "glow", "card": "soft", "tint": "#8C85EE",
        "node": "glow", "stat_field": True,
    },
    # dark academic: a blackboard, chalk-white type, warm yellow and coral chalk, hand-drawn underlines and rings
    "chalk": {
        "name": "Chalk", "about": "Dark academic: a blackboard, warm chalk colours, hand-drawn accents",
        "bg": "#263330", "surface": "#2F3E3A", "ink": "#F1EDE2", "muted": "#B9BBAE", "accent": "#F2C14E",
        "accent2": "#EE8B74", "rule": "#4C5D58", "on_accent": "#263330", "dark": "#1F2A27",
        "on_dark": "#F1EDE2", "on_dark_muted": "#B9BBAE",
        "head": ("Trebuchet MS", TREB), "body": ("Calibri", SANS), "head_bold": True,
        "title_bg": "bg", "section_bg": "bg", "closing_bg": "bg", "header": "chalk", "motif": "chalk",
        "card": "board", "node": "ring", "figure_on": "surface",
    },
}
DEFAULT_THEME = "lab"
NEW_DRAWN = ("stat", "table", "process", "image")  # on an uploaded template these are drawn under its own title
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
    return looks.slide_theme(o.get("look") or looks.current(), _theme_for_kind(o))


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


# ---------------------------------------------------------------- text measurement
def _avg(css: str, bold: bool = False) -> float:
    """Average character width as a fraction of the type size (estimated per family)."""
    first = css.split(",")[0]
    base = (0.53 if "Georgia" in first else 0.55 if first.startswith("Arial") else 0.6 if "Consolas" in first
            else 0.52 if "Trebuchet" in first else 0.49)
    return base * (1.06 if bold else 1.0)


def lines_for(text: str, size: float, width_pt: float, css: str, bold: bool = False) -> int:
    if not text:
        return 1
    per = max(4, int(width_pt / (size * _avg(css, bold))))
    n = 0
    for part in str(text).split("\n"):
        words, cur = part.split(), 0
        rows = 1
        for w in words:
            L = len(w)
            if cur == 0:
                cur = L
            elif cur + 1 + L <= per:
                cur += 1 + L
            else:
                rows += 1
                cur = L
            while cur > per:  # a very long word wraps by itself
                rows += 1
                cur -= per
        n += rows
    return n


def text_height(paras: list[dict], width_pt: float) -> float:
    h = 0.0
    for i, p in enumerate(paras):
        indent = (18 if p.get("bullet") else 0) + 18 * (p.get("level") or 0)
        n = lines_for(p.get("text", ""), p["size"], max(40, width_pt - indent), p.get("css", SANS), p.get("bold", False))
        h += n * p["size"] * p.get("line", 1.15)
        if i < len(paras) - 1:
            h += p.get("after", 0)
    return h


def fit(make, width_pt: float, height_pt: float, hi: float, lo: float):
    """(size, paras) for the biggest size in [lo, hi] at which make(size) fits the box, else (None, make(lo))."""
    s = hi
    while s >= lo - 0.01:
        paras = make(s)
        if text_height(paras, width_pt) <= height_pt:
            return s, paras
        s -= 1
    return None, make(lo)


def one_line(text: str, css: str, bold: bool, width_pt: float) -> float:
    """The largest size at which text stays on one line in width_pt: a big number never breaks ("~9 / GHz")."""
    return width_pt / max(1.0, len(text or "") * _avg(css, bold) * 1.08)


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
    out = L.repair(srcs, upgrade, CAP_LINES)
    if not auto_structure or not out:
        return L.finish(out)
    # a deck needs a beginning and an end; weaker models often leave them out
    if out[0]["layout"] != "title" and outline.get("title"):
        out.insert(0, {"layout": "title", "title": outline["title"], "subtitle": "", "src": None, "auto": "title",
                       "notes": ""})
    has = {p["layout"] for p in out}
    sections = [p for p in out if p["layout"] == "section"]
    content = [p for p in out if p["layout"] not in ("title", "section", "closing", "agenda", "references")]
    if "agenda" not in has and len(sections) >= 2 and len(content) >= 5:
        at = 1 if out[0]["layout"] == "title" else 0
        out.insert(at, {"layout": "agenda", "title": "Outline", "bullets": [p.get("title", "") for p in sections],
                        "src": None, "auto": "agenda", "notes": ""})
    cites: list[str] = []
    for p in out:
        for c in p.get("cite") or []:
            lab = label(c)
            lab = re.sub(r",?\s*(p\.|pp\.|§)\s*[\w.–-]+$", "", lab).strip()
            if lab and lab not in cites:
                cites.append(lab)
    end_at = len(out)
    if out[-1]["layout"] != "closing" and len(out) >= 4:
        out.append({"layout": "closing", "title": "Questions?", "subtitle": outline.get("title", ""), "src": None,
                    "auto": "closing", "notes": ""})
    else:
        end_at = len(out) - 1 if out[-1]["layout"] == "closing" else len(out)
    if "references" not in has and len(cites) >= 2:
        out.insert(end_at, {"layout": "references", "title": "References", "bullets": cites, "src": None,
                            "auto": "references", "notes": ""})
    _fill_to(out, outline)
    return L.finish(out)


def _fill_to(out: list[dict], outline: dict) -> None:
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
    if "agenda" not in layouts and len(content) >= 3 and len(out) < asked:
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
    return {"text": text, "size": round(size, 1), "font": name, "css": css, "color": color or t["ink"], "bold": bold,
            "italic": italic, "align": align, "bullet": bullet, "level": level, "after": round(after, 1), "line": line,
            "face": "head" if font == "head" else "body"}


def _lines(text, size, t, **kw):
    """A paragraph for each line of text (a subtitle's names, venue and date on lines of their own)."""
    return [_para(x, size, t, **kw) for x in str(text or "").split("\n") if x.strip()]


def _text(x, y, w, h, paras, valign="t", **kw):
    return {"type": "text", "x": x, "y": y, "w": w, "h": h, "paras": paras, "valign": valign, **kw}


def _rect(x, y, w, h, fill, line=None, radius=0.0, lw=0.75, grad=None, stops=None, alpha=None):
    r = {"type": "rect", "x": x, "y": y, "w": w, "h": h, "fill": fill, "line": line, "radius": radius, "lw": lw}
    if grad:  # (to colour, angle in degrees): fill fades to it; PowerPoint and the preview draw the same gradient
        r["grad"] = {"to": grad[0], "angle": grad[1]}
        if stops:  # more than two colours, evenly spaced from fill to "to" (e.g. violet, blue, teal)
            r["grad"]["stops"] = list(stops)
    if alpha is not None:
        r["alpha"] = alpha
    return r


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


def _line(x1, y1, x2, y2, color, lw=1.0, dash=False):
    return {"type": "line", "x1": x1, "y1": y1, "x2": x2, "y2": y2, "color": color, "lw": lw, "dash": dash}


def _bg(t: dict, which: str) -> str:
    return t.get(which) if which in ("surface", "dark", "accent", "dark2", "deep") and t.get(which) else t["bg"]


def _is_dark(color: str) -> bool:
    r, g, b = (int(color[i:i + 2], 16) / 255 for i in (1, 3, 5))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b < 0.45


def _bullet_paras(items, size, t, color=None, marker="•", numbered=False):
    paras, n = [], 0
    for it in items or []:
        if isinstance(it, str):
            n += 1
            paras.append(_para(it, size, t, color=color, bullet=(f"{n}." if numbered else marker), after=size * 0.55))
        else:
            for x in it:
                paras.append(_para(x, size * 0.84, t, color=t["muted"], bullet="◦", level=1, after=size * 0.35))
    if paras:
        paras[-1]["after"] = 0
    return paras


M = 0.065  # side margin, fraction of width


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
    if t["header"] in ("kicker", "blueprint", "chalk", "pill"):
        return _header2(prims, s, t, title)
    if t["header"] == "band":
        prims.append(_rect(0, 0, 1, 0.165, t.get("dark", t["ink"])))
        prims.append(_rect(0, 0.165, 1, 0.008, t["accent"]))
        size, paras = fit(lambda z: [_para(title, z, t, font="head", color=t.get("on_dark", "#FFFFFF"), bold=t["head_bold"], line=1.05)],
                          W * (1 - 2 * M), H * 0.12, *_rng(t, "heading", 30, 20))
        prims.append(_text(M, 0.02, 1 - 2 * M, 0.13, paras, valign="m"))
        return 0.215
    top = 0.075 if t["header"] != "none" else 0.09
    size, paras = fit(lambda z: [_para(title, z, t, font="head", color=t["ink"], bold=t["head_bold"], line=1.05)],
                      W * (1 - 2 * M), H * 0.13, *_rng(t, "heading", 32 if t["header"] != "none" else 34, 22))
    lines = lines_for(title, size or 22, W * (1 - 2 * M), head_css, t["head_bold"])
    th = min(0.16, (lines * (size or 22) * 1.08) / H + 0.01)
    prims.append(_text(M, top, 1 - 2 * M, th, paras, valign="b"))
    y = top + th + 0.02
    if t["header"] == "bar":
        prims.append(_rect(M, y, 0.045, 0.007, t["accent"]))
        y += 0.035
    elif t["header"] == "rule":
        prims.append(_line(M, y, 1 - M, y, t["rule"], 0.75))
        y += 0.03
    else:
        y += 0.03
    return max(y, 0.2)


def _header2(prims, s, t, title):
    """Content-slide titles for Nature (a small kicker and a thin rule), Blueprint (a monospace tag, a cyan rule ending
    in a tick), Chalk (a hand-drawn underline) and Gradient (a short gradient pill)."""
    hd = t["header"]
    top = 0.07
    kick = t.get("_kicker") or ""
    if hd == "kicker" and kick:
        prims.append(_text(M, 0.055, 0.6, 0.04, [_para(kick.upper(), 10.5, t, color=t["accent"], bold=True, line=1.0)], valign="b"))
        top = 0.1
    if hd == "blueprint":
        tag = t.get("_tag") or ""
        if tag:
            mono = t.get("mono", t["body"])
            prims.append(_text(M, 0.05, 0.5, 0.04, [{**_para(tag, 10.5, t, color=t["accent"], line=1.0), "font": mono[0], "css": mono[1]}], valign="b"))
            top = 0.095
    size, paras = fit(lambda z: [_para(title, z, t, font="head", color=t["ink"], bold=t["head_bold"], line=1.05)],
                      W * (1 - 2 * M), H * 0.13, *_rng(t, "heading", 32 if hd != "kicker" else 34, 22))
    lines = lines_for(title, size or 22, W * (1 - 2 * M), t["head"][1], t["head_bold"])
    th = min(0.16, (lines * (size or 22) * 1.08) / H + 0.01)
    prims.append(_text(M, top, 1 - 2 * M, th, paras, valign="b"))
    y = top + th + 0.02
    if hd == "kicker":
        prims.append(_line(M, y, 1 - M, y, t["rule"], 0.75))
        y += 0.035
    elif hd == "blueprint":
        prims.append(_line(M, y, 1 - M - 0.12, y, t["accent"], 1.25))
        prims.append(_line(1 - M - 0.12, y, 1 - M - 0.105, y - 0.022, t["accent"], 1.25))
        y += 0.035
    elif hd == "chalk":
        one = len(title) * (size or 22) * _avg(t["head"][1], t["head_bold"]) / W  # the title's width on one line
        _scribble(prims, M, M + max(0.12, min(0.5, one)), y, t["accent"], seed=_seed(title))
        y += 0.04
    elif hd == "pill":
        prims.append(_rect(M, y, 0.1, 0.012, t["accent"], radius=0.5, grad=(t.get("accent2", t["accent"]), 0)))
        y += 0.04
    return max(y, 0.2)


NUMBER_PT = 12  # the slide number: small, but read from the back of a room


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
        prims.append(_text(at.get("x", M), 0.925, at.get("w", 0.74), 0.05,
                           [_para("; ".join(cites), 9.5, t, color=at.get("color") or muted, line=1.05)],
                           valign="b", role="cite"))
    n = ctx.get("n")
    if n and s.get("layout") != "title":
        p = {**_para(str(n), NUMBER_PT, t, color=muted, align="r"), "field": "slidenum"}
        if t.get("footer") == "fraction":  # Blueprint: in its monospace face and its cyan
            mono = t.get("mono", t["body"])
            p = {**p, "font": mono[0], "css": mono[1], "color": t["accent"] if not dark else on_dark}
        prims.append(_text(1 - M - 0.08, 0.915, 0.08, 0.06, [p], valign="b", role="number"))


def render(s: dict, theme_key_: str, ctx: dict | None = None) -> list[dict]:
    """Drawing primitives for one planned slide in a built-in theme (see the module docstring)."""
    ctx = ctx or {}
    t = ctx.get("theme") or THEMES.get(theme_key_) or THEMES[DEFAULT_THEME]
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
        pts = list(s.get("bullets") or []) + ([s["caption"]] if s.get("caption") else [])
        s = {**s, "layout": "bullets", "bullets": pts}
        k = "bullets" if pts else "statement"  # nothing to show or say: its title, large, on its own
        if not pts and not s.get("title"):  # not even a title: which figure is missing, never a blank slide
            s["title"] = f"Figure {s.get('figure')}" if s.get("figure") else "Figure"
    prims: list[dict] = []
    fn = _KINDS.get(k, _bullets)
    dark = fn(prims, s, t, ctx)
    # soft shapes sit right above the background, under everything else
    orbs = [p for p in prims if p.get("alpha")]
    if orbs:
        rest = [p for p in prims if not p.get("alpha")]
        nb = 1 + sum(1 for p in rest[1:3] if p.get("type") == "rect" and p.get("x") == 0 and p.get("w") in (1, 0.018))
        prims[:] = rest[:nb] + orbs + rest[nb:]
    if t.get("_top") is None:
        _footer(prims, s, t, ctx, dark=bool(dark))
    if typ:
        from .slidetype import apply as _apply_type
        long_ = _apply_type(prims, s, typ, t["head"][0], measure=True)
        if long_:
            s["too_long"] = sorted(set(long_))  # the preview says so (the text stays at the size asked for)
    return prims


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
    css = lambda f: f"'{f}', " + (SERIF if f in ("Georgia", "Cambria", "Times New Roman", "Garamond", "Palatino") else SANS)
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
        _, tp = fit(lambda z: [_para(title, z, t, font="head", color=ink, bold=True, align="c", line=1.05)], W * 0.76, H * 0.36, *_rng(t, "title", 52, 30))
        th = min(0.38, text_height(tp, W * 0.76) / H + 0.02)
        prims.append(_text(0.12, 0.56 - th, 0.76, th, tp, valign="b"))
        _scribble(prims, 0.38, 0.62, 0.6, t["accent"], seed=_seed(title), lw=3)
        if sub_:
            _, sp = fit(lambda z: _lines(sub_, z, t, color=muted, align="c", line=1.25), W * 0.7, H * 0.16, *_rng(t, "subtitle", 22, 14))
            prims.append(_text(0.15, 0.645, 0.7, 0.17, sp))
        # a few chalk marks in the corners, out of the title's way: a ring, a short double stroke
        _ring(prims, 0.1, 0.17, 0.035, t["accent2"], seed=_seed(title) + 3, lw=2)
        _scribble(prims, 0.82, 0.92, 0.84, t["accent"], seed=_seed(title) + 5, amp=0.004, lw=2)
        _scribble(prims, 0.85, 0.94, 0.865, t["accent2"], seed=_seed(title) + 6, amp=0.004, lw=2)
        return dark
    x, w = 0.09, 0.74
    # a line above the title (Blueprint: a monospace tag; Nature: a journal's kicker) only when the deck has one to
    # show: the app never prints a label of its own there
    note = str(ctx.get("deck_note") or "").strip()
    if hd == "blueprint" and note:
        mono = t.get("mono", t["body"])
        prims.append(_text(x, 0.16, 0.6, 0.05, [{**_para(note.upper(), 12, t, color=t["accent"], line=1.0), "font": mono[0], "css": mono[1]}], valign="b"))
    if hd == "kicker" and note:
        prims.append(_text(x, 0.17, 0.6, 0.05, [_para(note.upper(), 12, t, color=t["accent"], bold=True, line=1.0)], valign="b"))
    if hd == "pill" and sub_:  # a translucent pill above the title
        pass
    bold = t["head_bold"] or hd == "blueprint"
    _, tp = fit(lambda z: [_para(title, z, t, font="head", color=ink, bold=bold, line=1.03)], W * w, H * 0.36, *_rng(t, "title", 56, 30))
    th = min(0.38, text_height(tp, W * w) / H + 0.02)
    y = 0.58 - th
    prims.append(_text(x, y, w, th, tp, valign="b"))
    if hd == "blueprint":
        prims.append(_rect(x, 0.605, 0.09, 0.01, t["accent"]))
        mono = t.get("mono", t["body"])
        day = str(ctx.get("date") or "")
        if day:  # a drawing's title block in the corner, holding the one thing a drawing's always does: its date
            bx, by, bw, bh = 0.74, 0.83, 0.2, 0.07
            prims.append(_rect(bx, by, bw, bh, None, line=t["accent"], lw=1))
            prims.append(_text(bx + 0.015, by, bw - 0.03, bh, [{**_para(day, 12, t, color=muted, line=1.0, align="c"), "font": mono[0], "css": mono[1]}], valign="m"))
    elif hd == "kicker":
        prims.append(_line(x, 0.61, 1 - x, 0.61, t["ink"], 0.75))
    elif hd == "pill":
        prims.append(_rect(x, 0.605, 0.12, 0.014, "#FFFFFF", radius=0.5, alpha=0.85))
    if sub_:
        _, sp = fit(lambda z: _lines(sub_, z, t, color=muted, italic=hd == "kicker", line=1.25), W * 0.6, H * 0.16, *_rng(t, "subtitle", 22, 14))
        prims.append(_text(x, 0.64, 0.6 if hd == "blueprint" else w, 0.16, sp))
    return dark


def _section2(prims, s, t, ctx, dark):
    ink, muted = _field_text(t, dark)
    hd, num = t["header"], ctx.get("section_no")
    title = s.get("title", "")
    if hd == "chalk":
        if num:
            prims.append(_text(0.08, 0.2, 0.16, 0.24, [_para(str(num), 64, t, font="head", color=t["accent"], bold=True, align="c", line=1.0)], valign="m"))
            _ring(prims, 0.16, 0.32, 0.075, t["accent"], seed=_seed(title))
        _, p = fit(lambda z: [_para(title, z, t, font="head", color=ink, bold=True, line=1.05)], W * 0.66, H * 0.3, 44, 26)
        prims.append(_text(0.28, 0.2, 0.66, 0.26, p, valign="m"))
        _scribble(prims, 0.28, 0.6, 0.5, t["accent2"], seed=_seed(title) + 1)
    elif hd == "kicker":
        if num:
            prims.append(_text(M, 0.2, 0.3, 0.22, [_para(f"{num:02d}", 80, t, font="head", color=t["accent"], line=1.0)], valign="b"))
        prims.append(_line(M, 0.46, 1 - M, 0.46, t["ink"], 0.75))
        _, p = fit(lambda z: [_para(title, z, t, font="head", color=ink, line=1.05)], W * 0.82, H * 0.3, 46, 26)
        prims.append(_text(M, 0.5, 0.82, 0.3, p))
    else:  # Blueprint (monospace number in cyan) and Gradient (a large translucent white number)
        if num:
            if hd == "blueprint":
                mono = t.get("mono", t["body"])
                prims.append(_text(0.09, 0.22, 0.5, 0.2, [{**_para(f"SECTION {num:02d}", 22, t, color=t["accent"], line=1.0), "font": mono[0], "css": mono[1]}], valign="b"))
            else:
                prims.append(_text(0.07, 0.04, 0.5, 0.5, [_para(f"{num:02d}", 190, t, font="head", color=t.get("tint", "#A79DF0"), bold=True, line=0.9)], valign="t"))
        _, p = fit(lambda z: [_para(title, z, t, font="head", color=ink, bold=True, line=1.05)], W * 0.8, H * 0.28, 46, 26)
        prims.append(_text(0.09, 0.46, 0.82, 0.3, p))
        if hd == "blueprint":
            prims.append(_rect(0.09, 0.44, 0.09, 0.01, t["accent"]))
    sub_ = s.get("subtitle")
    if sub_:
        prims.append(_text(0.09 if hd != "chalk" else 0.28, 0.76, 0.8, 0.1, _lines(sub_, 18, t, color=muted)))
    return dark


def _closing2(prims, s, t, ctx, dark):
    ink, muted = _field_text(t, dark)
    hd = t["header"]
    title = s.get("title") or "Thank you"
    _, p = fit(lambda z: [_para(title, z, t, font="head", color=ink, bold=t["head_bold"] or hd == "blueprint", align="c", line=1.05)],
               W * 0.8, H * 0.22, 56, 32)
    prims.append(_text(0.1, 0.3, 0.8, 0.22, p, valign="b"))
    if hd == "chalk":
        _scribble(prims, 0.4, 0.6, 0.555, t["accent"], seed=_seed(title), lw=3)
    elif hd == "kicker":
        prims.append(_line(0.44, 0.555, 0.56, 0.555, t["ink"], 0.75))
    elif hd == "pill":
        prims.append(_rect(0.45, 0.55, 0.1, 0.014, "#FFFFFF", radius=0.5, alpha=0.85))
    else:
        prims.append(_rect(0.46, 0.55, 0.08, 0.01, t["accent"]))
    sub_ = s.get("subtitle") or ""
    if sub_:
        _, sp = fit(lambda z: _lines(sub_, z, t, color=muted, align="c", line=1.2), W * 0.7, H * 0.18, 20, 13)
        prims.append(_text(0.15, 0.59, 0.7, 0.18, sp))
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
        _, tp = fit(lambda z: [_para(title, z, t, font="head", color=ink, line=1.02)], W * 0.78, H * 0.42, *_rng(t, "title", 58, 32))
        th = min(0.44, text_height(tp, W * 0.78) / H + 0.02)
        prims.append(_text(0.09, 0.66 - th, 0.78, th, tp, valign="b"))
        prims.append(_line(0.09, 0.7, 0.91, 0.7, t["ink"], 0.75))
        if sub:
            _, sp = fit(lambda z: _lines(sub, z, t, color=muted, line=1.2), W * 0.6, H * 0.14, *_rng(t, "subtitle", 18, 12))
            prims.append(_text(0.09, 0.73, 0.6, 0.14, sp))
        prims.append(_text(0.71, 0.73, 0.2, 0.06, [_para(ctx.get("deck_note") or "", 11, t, color=muted, align="r")]))
        return dark
    centered = t["header"] == "none"
    w = 0.74 if not centered else 0.8
    x = (1 - w) / 2 if centered else 0.09
    size, paras = fit(lambda z: [_para(title, z, t, font="head", color=ink, bold=t["head_bold"], line=1.02,
                                       align="c" if centered else "l")], W * w, H * 0.34, *_rng(t, "title", 54, 30))
    tl = lines_for(title, size or 30, W * w, t["head"][1], t["head_bold"])
    th = (tl * (size or 30) * 1.06) / H + 0.02
    y = (0.56 if dark else 0.5) - th - 0.02
    prims.append(_text(x, y, w, th, paras, valign="b"))
    base = 0.56 if dark else 0.5
    if t["header"] == "bar":
        bar = t["accent2"] if dark else t["accent"]
        prims.append(_rect(0.09 - 0.022, y + 0.01, 0.007, th - 0.02, bar))
    elif t["header"] == "band":
        prims.append(_rect(x, base + 0.005, 0.07, 0.012, t["accent"]))
    elif t["header"] == "rule":
        prims.append(_line(x, base + 0.01, 1 - x, base + 0.01, t["accent"], 1.25))
    else:
        prims.append(_line(0.46, 0.5 + 0.012, 0.54, 0.5 + 0.012, t["ink"], 0.75))
    if sub:
        _, sp = fit(lambda z: _lines(sub, z, t, color=muted, align="c" if centered else "l", line=1.2), W * w, H * 0.16, *_rng(t, "subtitle", 22, 14))
        prims.append(_text(x, (0.605 if dark else 0.545), w, 0.17, sp))
    if t["header"] == "band" and ctx.get("deck_note"):
        prims.append(_text(x, 0.86, w, 0.05, [_para(ctx["deck_note"], 11, t, color=muted)]))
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
    if t["header"] == "none":
        if num:
            prims.append(_text(0.09, 0.16, 0.5, 0.26, [_para(f"{num:02d}", 96, t, font="head", color=t["rule"], line=1.0)], valign="b"))
        prims.append(_line(0.09, 0.46, 0.91, 0.46, t["ink"], 0.75))
        _, p = fit(lambda z: [_para(s.get("title", ""), z, t, font="head", color=ink, line=1.05)], W * 0.82, H * 0.3, 44, 26)
        prims.append(_text(0.09, 0.5, 0.82, 0.3, p))
        return dark
    if num:
        prims.append(_text(0.09, 0.2, 0.4, 0.2, [_para(f"{num:02d}", 72, t, font="head", color=accent, bold=True, line=1.0)], valign="b"))
    _, p = fit(lambda z: [_para(s.get("title", ""), z, t, font="head", color=ink, bold=t["head_bold"], line=1.05)], W * 0.8, H * 0.28, 42, 26)
    prims.append(_text(0.09, 0.44, 0.82, 0.3, p))
    sub = s.get("subtitle")
    if sub:
        muted = t.get("on_dark_muted", "#D5DCE6") if dark else t["muted"]
        prims.append(_text(0.09, 0.74, 0.82, 0.1, _lines(sub, 18, t, color=muted)))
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
    _, p = fit(lambda z: [_para(s.get("title") or "Thank you", z, t, font="head", color=ink, bold=t["head_bold"], align="c", line=1.05)],
               W * 0.8, H * 0.22, 54, 32)
    prims.append(_text(0.1, 0.3, 0.8, 0.22, p, valign="b"))
    prims.append(_rect(0.47, 0.545, 0.06, 0.008, t["accent"]))
    sub = s.get("subtitle") or ""
    if sub:
        _, sp = fit(lambda z: _lines(sub, z, t, color=muted, align="c", line=1.2), W * 0.7, H * 0.18, 20, 13)
        prims.append(_text(0.15, 0.59, 0.7, 0.18, sp))
    _orbs(prims, t, dark)
    return dark


def _content_bg(prims, t):
    _fill_bg(prims, t, "bg")


def _list_box(prims, items, t, x, y, w, h, hi=24, lo=16, numbered=False, color=None):
    size, paras = fit(lambda z: _bullet_paras(items, z, t, color=color, numbered=numbered), W * w, H * h, *_rng(t, "body", hi, lo))
    prims.append(_text(x, y, w, h, paras, fit=size is None))
    return size


ICON_TITLES = re.compile(r"\b(takeaways?|conclusions?|summary|in short|key (points|results|findings)|limitations?|"
                         r"next steps|future work|outlook|aims?|goals?|objectives|contributions?|challenges|lessons)\b", re.I)


def _icon_rows(prims, s, t, y, tops):
    """A short summary-like list as rows, each with an icon tile: takeaways get checks, limitations warning signs,
    next steps arrows, aims targets (a list of three to five points people remember)."""
    title = s.get("title") or ""
    default = icon_for(title) or "check"
    n = len(tops)
    area = 0.885 - y
    row = min(0.15, area / n)
    y0 = y + (area - row * n) * 0.4
    tile = min(0.055, row * H / W * 0.78)
    card = t.get("card")
    for i, (txt, _subs) in enumerate(tops):
        yy = y0 + i * row
        cy = yy + row / 2
        cx = M + tile / 2 + 0.005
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
        _, tp = fit(lambda z: [_para(txt, z, t, line=1.15)], W * (1 - 2 * M - tile - 0.04), H * row * 0.92, *_rng(t, "body", 26 if n <= 3 else 22, 14))
        prims.append(_text(M + tile + 0.035, yy, 1 - 2 * M - tile - 0.04, row, tp, valign="m"))
        if i < n - 1 and card in ("rule", "outline"):
            prims.append(_line(M + tile + 0.035, yy + row, 1 - M, yy + row, t["rule"], 0.5))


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
    h = 0.9 - y
    n = len(_tops(items))
    # few short points: larger and in the middle of the space, so the slide is composed, not empty below
    size, paras = fit(lambda z: _bullet_paras(items, z, t), W * 0.8, H * h, *_rng(t, "body", 34 if n <= 3 else 30 if n <= 4 else 24, 16))
    prims.append(_text(M + 0.01, y, 1 - 2 * M - 0.02, h, paras, valign="m" if n <= 4 else "t", fit=size is None))
    return False


def _agenda(prims, s, t, ctx):
    _content_bg(prims, t)
    y = _header(prims, s, t)
    items = [x for x in _flat(s.get("bullets") or []) if x]
    n = max(1, len(items))
    row = min(0.13 if n <= 4 else 0.11, (0.88 - y) / n)
    y += max(0.0, ((0.88 - y) - row * n) * 0.3)  # a short agenda sits a little lower, not stuck under the title
    big = 26 if n <= 4 else 22 if n <= 6 else 18
    # an icon beside every line or beside none: a word that happens to match on two lines of five leaves a ragged row
    icons = [icon_for(it) for it in items] if t.get("_top") is None else []
    if not icons or not all(icons):
        icons = [None] * len(items)
    for i, it in enumerate(items):
        yy = y + i * row
        num = _para(f"{i + 1:02d}", big, t, font="head", color=t["accent"], bold=True)
        if t.get("mono"):
            num = {**num, "font": t["mono"][0], "css": t["mono"][1], "bold": False}
        prims.append(_text(M + 0.01, yy, 0.08, row, [num], valign="m"))
        ic = icons[i]
        tx = M + 0.1
        if ic:
            _icon(prims, ic, M + 0.125, yy + row / 2, min(0.032, row * 0.42 * H / W), t["muted"], lw=1.4)
            tx = M + 0.16
        prims.append(_text(tx, yy, 1 - M - tx, row, [_para(it, big, t, line=1.1)], valign="m"))
        if i < len(items) - 1:
            prims.append(_line(M + 0.09, yy + row, 1 - M, yy + row, t["rule"], 0.5))
    return False


def _references(prims, s, t, ctx):
    _content_bg(prims, t)
    y = _header(prims, s, t)
    items = [x for x in _flat(s.get("bullets") or []) if x]
    _list_box(prims, items, t, M + 0.01, y, 1 - 2 * M, 0.88 - y, hi=16, lo=10, numbered=True)
    return False


def _two(prims, s, t, ctx):
    _content_bg(prims, t)
    y = _header(prims, s, t)
    gap = 0.03
    w = (1 - 2 * M - gap) / 2
    h = 0.885 - y
    sizes = []
    cols = (("left_title", "left"), ("right_title", "right"))
    # one type size for both columns (the smaller of the two that fit), and cards as tall as the longer column
    def need(key, z):
        return text_height(_bullet_paras(s.get(key) or [], z, t), W * (w - 0.05)) / H
    heads = any(s.get(ht) for ht, _ in cols)
    room = h - 0.07 - (0.1 if heads else 0)
    z = 22
    while z > 14 and max(need(k, z) for _, k in cols) > room:
        z -= 1
    used = max(need(k, z) for _, k in cols) + 0.07 + (0.1 if heads else 0)
    h = min(h, max(0.36, used + 0.04))
    if used + 0.04 < 0.885 - y - 0.06:  # short columns: in the middle of the space, not stuck under the title
        y += (0.885 - y - h) * 0.45
    card = t.get("card")
    # an icon by both headings or by neither
    head_icons = [icon_for(s.get(ht) or "") for ht, _ in cols] if t.get("_top") is None else []
    head_icons = head_icons if head_icons and all(head_icons) else [None, None]
    for i, (ht, key) in enumerate(cols):
        x = M + i * (w + gap)
        col = t["accent"] if i == 0 else t["accent2"]
        if card == "outline":  # Blueprint: a drawn frame, a tab in the corner
            prims.append(_rect(x, y, w, h, t["bg"], line=col, lw=1.25))
            prims.append(_rect(x, y, 0.03, 0.03 * W / H, col))
        elif card == "rule":  # Nature: no box, a heavy rule over each column
            prims.append(_rect(x, y, w, 0.006, t["ink"] if i == 0 else t["muted"]))
        elif card == "soft":  # Gradient: rounded, a gradient edge along the top
            prims.append(_rect(x, y, w, h, t["surface"], radius=0.09))
            prims.append(_rect(x + 0.02, y, w - 0.04, 0.01, col, radius=0.5, grad=(t.get("deep", col), 0)))
        elif card == "board":  # Chalk: a slightly lighter patch of board, a chalk line on top
            prims.append(_rect(x, y, w, h, t["surface"], radius=0.03))
            _scribble(prims, x + 0.02, x + w - 0.02, y + 0.012, col, seed=_seed(s.get(ht) or str(i)), amp=0.003, lw=2)
        else:
            prims.append(_rect(x, y, w, h, t["surface"], radius=0.04))
            prims.append(_rect(x, y, w, 0.008, col))
        yy = y + 0.035
        head = s.get(ht) or ""
        if head:
            ic = head_icons[i]
            hx = x + (0.045 if card == "outline" else 0.025)  # Blueprint: clear of the tab in the frame's corner
            if ic:
                _icon(prims, ic, x + 0.045, yy + 0.04, 0.03, col, lw=1.5)
                hx = x + 0.075
            _, hp = fit(lambda z: [_para(head, z, t, font="head", color=col, bold=True, line=1.05)],
                        W * (x + w - 0.025 - hx), H * 0.1, 22, 15)
            prims.append(_text(hx, yy, x + w - 0.025 - hx, 0.1, hp, valign="t"))
            yy += 0.1
        sizes.append(_list_box(prims, s.get(key) or [], t, x + 0.025, yy, w - 0.05, y + h - yy - 0.03, hi=z, lo=z))
    return False


def _figure(prims, s, t, ctx):
    _content_bg(prims, t)
    y = _header(prims, s, t)
    pts = s.get("bullets") or []
    cap = s.get("caption") or ""
    fig_n = s.get("figure") or 0
    have = ctx.get("has_figure", lambda n: False)(fig_n) if fig_n else False
    forward = t.get("figure_forward")
    bottom = 0.885
    cap_h = 0.065 if cap else 0.0
    asp = ctx.get("fig_aspect", lambda n: None)(fig_n) if have else None
    if asp and asp < 0.95:  # a tall figure (a pipeline, a vertical diagram): a full-height column, the points beside it
        fh = bottom - y - cap_h
        fw_ = min(0.6, fh * H * asp / W)
        fx = (1 - M - fw_) if pts else 0.5 - fw_ / 2
        if pts:
            _list_box(prims, pts, t, M, y + 0.02, fx - M - 0.045, bottom - y - 0.02, hi=24, lo=14)
        prims.append({"type": "pic", "x": fx, "y": y, "w": fw_, "h": fh, "figure": fig_n})
        if cap:
            prims.append(_text(fx - 0.05, y + fh + 0.01, fw_ + 0.1, cap_h - 0.005,
                               [_para(cap, 12.5, t, color=t["muted"], italic=True, align="c", line=1.15)]))
        return False
    tops = _tops(pts)
    if have and t.get("_top") is None and 2 <= len(tops) <= 4 and not any(sb for _, sb in tops) and all(len(x) <= 110 for x, _ in tops):
        # the figure large, its points as numbered callouts down the side (the slide people photograph)
        fw = 0.6
        area = (M, y, fw, bottom - y)
        tx = M + fw + 0.03
        cw = 1 - M - tx
        n = len(tops)
        gap_ = 0.018
        ch = (bottom - y - gap_ * (n - 1)) / n
        for i, (txt, _sb) in enumerate(tops):
            cy = y + i * (ch + gap_)
            col = t["accent"] if i % 2 == 0 else t["accent2"]
            card = t.get("card")
            if card == "rule":
                prims.append(_line(tx, cy, tx + cw, cy, t["rule"], 0.75))
            elif card == "outline":
                prims.append(_rect(tx, cy, cw, ch, None, line=t["rule"], lw=1))
            else:
                prims.append(_rect(tx, cy, cw, ch, t["surface"], radius=0.06 if card == "soft" else 0.03))
            d = 0.034
            prims.append({"type": "oval", "x": tx + 0.012, "y": cy + 0.018, "w": d, "h": d * W / H, "fill": col, "line": None})
            prims.append(_text(tx + 0.012, cy + 0.018, d, d * W / H, [_para(str(i + 1), 13, t, color=t.get("on_accent", "#FFFFFF"),
                                                                           bold=True, align="c", line=1.0)], valign="m"))
            _, cp = fit(lambda z: [_para(txt, z, t, line=1.18)], W * (cw - 0.07), H * (ch - 0.03), 18, 11)
            prims.append(_text(tx + 0.058, cy + 0.012, cw - 0.07, ch - 0.024, cp, valign="m"))
    elif pts:
        fw = 0.64 if forward else 0.6
        area = (M, y, fw, bottom - y)
        tx = M + fw + 0.035
        _list_box(prims, pts, t, tx, y + 0.02, 1 - M - tx, bottom - y - 0.02, hi=20, lo=13)
    else:
        area = (M + (0.0 if forward else 0.05), y, 1 - 2 * M - (0.0 if forward else 0.1), bottom - y)
    fx, fy, fw_, fh = area[0], area[1], area[2], area[3] - cap_h
    if have:
        prims.append({"type": "pic", "x": fx, "y": fy, "w": fw_, "h": fh, "figure": fig_n})
    else:
        ref = s.get("figure_ref") or ""
        msg = f"Insert: {ref}" if ref else (f"Figure {fig_n}" if fig_n else "Figure")
        prims.append(_rect(fx, fy, fw_, fh, t["surface"], line=t["rule"], radius=0.02, lw=1))
        prims.append(_text(fx + 0.02, fy, fw_ - 0.04, fh, [_para(msg, 16, t, color=t["muted"], align="c", italic=True)], valign="m",
                           role="placeholder"))
    if cap:
        lead = f"Figure {fig_n}. " if fig_n and forward else ""
        paras = [_para(lead + cap, 12.5, t, color=t["muted"], italic=not lead, align="l" if pts or forward else "c", line=1.15)]
        prims.append(_text(fx, fy + fh + 0.01, fw_, cap_h - 0.005, paras))
    return False


def _image(prims, s, t, ctx):
    prims.insert(0, _rect(0, 0, 1, 1, t.get("dark", "#111111")))
    fig_n = s.get("figure") or 0
    have = ctx.get("has_figure", lambda n: False)(fig_n) if fig_n else False
    if have:
        prims.append({"type": "pic", "x": 0.03, "y": 0.04, "w": 0.94, "h": 0.74, "figure": fig_n})
    else:
        prims.append(_text(0.1, 0.3, 0.8, 0.3, [_para(f"Insert: {s.get('figure_ref') or 'a full-slide picture'}", 18, t,
                                                       color="#CCCCCC", align="c", italic=True)], valign="m", role="placeholder"))
    band = [_para(s.get("title") or "", 24, t, font="head", color="#FFFFFF", bold=t["head_bold"])]
    if s.get("caption"):
        band.append(_para(s["caption"], 13, t, color="#D0D0D0"))
    prims.append(_rect(0, 0.79, 1, 0.21, t.get("dark", "#111111"), alpha=0.92))
    prims.append(_rect(0.05, 0.795, 0.06, 0.008, t["accent"]))
    prims.append(_text(0.05, 0.81, 0.9, 0.12, band, valign="m"))
    return True


def _quote(prims, s, t, ctx):
    _content_bg(prims, t)
    q = s.get("quote") or ""
    size, p = fit(lambda z: [_para(q, z, t, font="head", italic=True, line=1.25)], W * 0.7, H * 0.42, 34, 18)
    qh = min(0.42, text_height(p, W * 0.7) / H + 0.01)
    top = 0.5 - qh / 2 - 0.03
    prims.append(_text(0.15, top - 0.16, 0.12, 0.17, [_para("“", 96, t, font="head", color=t["accent"], line=1.0)], valign="b"))
    prims.append(_text(0.15, top, 0.7, qh, p, valign="t"))
    if s.get("by"):
        prims.append(_rect(0.15, top + qh + 0.045, 0.03, 0.005, t["accent"]))
        prims.append(_text(0.195, top + qh + 0.02, 0.6, 0.06, [_para(s["by"], 16, t, color=t["muted"])], valign="m"))
    if s.get("title"):
        prims.append(_text(M, 0.06, 1 - 2 * M, 0.07, [_para(s["title"], 14, t, color=t["muted"], bold=True)]))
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
    left_w = 0.5 if rest else 0.86
    cap = one_line(stat, t["head"][1], True, W * left_w)
    _, sp = fit(lambda z: [_para(stat, z, t, font="head", color=t["accent"], bold=True, line=1.0, align="l" if rest else "c")],
                W * left_w, H * 0.36, min(110, cap), min(48, cap))
    prims.append(_text(M, y + 0.03, left_w, 0.36, sp, valign="b"))
    _, lp = fit(lambda z: [_para(lab, z, t, color=t["ink"], line=1.2, align="l" if rest else "c")], W * left_w, H * 0.2, 24, 15)
    prims.append(_text(M, y + 0.41, left_w, 0.2, lp))
    if rest:
        x = M + left_w + 0.05
        prims.append(_line(x - 0.025, y + 0.06, x - 0.025, 0.82, t["rule"], 1))
        _list_box(prims, rest, t, x, y + 0.08, 1 - M - x, 0.8 - y, hi=20, lo=14)
    return False


def _stat_field(prims, s, t, ctx, stat, lab, rest):
    """The number on a full-height field of colour (left, or the whole slide when it stands alone), the title above it
    in the field's ink, the supporting points on the white side: a slide people remember."""
    f = t["field"]
    col, deep = t[f[0]], t.get(f[1]) or t[f[0]]
    fw = 0.5 if rest else 1.0
    prims.insert(0, _rect(0, 0, 1, 1, t["bg"]))
    prims.append(_rect(0, 0, fw, 1, col, grad=(deep, 35)))
    on = t.get("on_dark", "#FFFFFF")
    soft = t.get("on_dark_muted", "#DCE6F5")
    num_col = t["accent"] if t["header"] == "band" else on  # Conference: amber on navy; Lab: white on blue
    left = 0.075 if rest else 0.12
    tw = fw - left - 0.05
    # the citation sits at the bottom left, on the field: in the field's own ink, and within the field's width
    ctx["cite_box"] = {"x": left, "w": tw if rest else 0.74 - (left - M), "color": on}
    _, hp = fit(lambda z: [_para(s.get("title") or "", z, t, font="head", color=soft, bold=t["head_bold"], line=1.1,
                                 align="l" if rest else "c")], W * tw, H * 0.16, 24, 15)
    prims.append(_text(left, 0.08, tw, 0.16, hp, valign="t"))
    cap = one_line(stat, t["head"][1], True, W * tw)
    _, sp = fit(lambda z: [_para(stat, z, t, font="head", color=num_col, bold=True, line=0.95, align="l" if rest else "c")],
                W * tw, H * 0.38, min(150 if not rest else 120, cap), min(54, cap))
    prims.append(_text(left, 0.25, tw, 0.38, sp, valign="b"))
    prims.append(_rect(left if rest else 0.47, 0.66, 0.06, 0.008, t["accent2"] if t["header"] != "band" else t["accent"]))
    _, lp = fit(lambda z: [_para(lab, z, t, color=on, line=1.25, align="l" if rest else "c")], W * tw, H * 0.2, 24, 14)
    prims.append(_text(left, 0.69, tw, 0.2, lp))
    if rest:
        x = fw + 0.06
        _, rp = fit(lambda z: _bullet_paras(rest, z, t), W * (1 - M - x), H * 0.7, 24, 14)
        rh = min(0.76, text_height(rp, W * (1 - M - x)) / H + 0.02)
        prims.append(_text(x, max(0.12, 0.5 - rh / 2), 1 - M - x, rh, rp))
    return fw == 1.0  # the footer's number on the field (light ink) only when the field fills the slide


# a cell that is a number: "42", "-3.5 %", "1,200", "82 mN", "4x", "1.2e-3", "10 to 30", "3.1 ± 0.2", "$5"
_CELL_NUM = re.compile(r"^[(\[]?[~≈<>≤≥±+\-−]?\s*[$€£]?\s*\d[\d.,' ]*(?:[eE][+\-−]?\d+)?"
                       r"(?:\s*(?:±|\+/-|-|\u2013|to)\s*\d[\d.,]*)?\s*(?:%|‰|×|°[CFK]?|[A-Za-zµΩ]{1,5}(?:/[A-Za-zµΩ]{1,4})?[²³]?)?[)\]]?\*{0,2}$")
_CELL_NONE = ("", "-", "\u2013", "\u2014", "n/a", "na", "nan", "…", "...")
_EMPH_ROW = re.compile(r"^\s*(?:total|sum|overall|all|ours|our (?:method|model|approach|work)|this work|proposed)\b", re.I)
TABLE_PT = {1: 18.0, 2: 18.0, 3: 18.0, 4: 16.0, 5: 14.0, 6: 12.5, 7: 11.5, 8: 11.0}  # a table's type, by its columns
TABLE_MIN = 10.5
_PAD_X, _PAD_Y = 16.0, 8.0  # a cell's side margins and its top and bottom margins together, in points


def numeric_columns(rows: list, n: int) -> list[bool]:
    """Which columns hold numbers (every cell a number or a blank mark, and at least one number): set flush right,
    so their digits line up."""
    out = []
    for c in range(n):
        cells = [str(r[c]).strip() if c < len(r) else "" for r in rows]
        nums = sum(1 for x in cells if _CELL_NUM.match(x))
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
    hi = TABLE_PT.get(n, 11.0)
    hi, lo = sizes or (hi, min(hi, TABLE_MIN))
    align = ["r" if x else "l" for x in numeric_columns(rows, n)]
    z = hi
    while True:
        cw = z * _avg(css)
        # what each column wants: its longest cell on one line (the header is bold), but no more than 45% of the table
        want = []
        for c in range(n):
            longest = max([len(cols[c]) * 1.06] + [len(r[c]) for r in rows])
            word = max([len(x) for r in [cols] + rows for x in r[c].split()] + [1])
            want.append(max(min(longest * cw * 1.04 + _PAD_X, w_pt * 0.45), min(word * cw * 1.08 + _PAD_X, w_pt / n), w_pt * 0.05))
        # room to spare is shared equally (a short numeric column is not stretched most); too little, in proportion
        spare = w_pt - sum(want)
        widths = [x + spare / n for x in want] if spare >= 0 else [x * w_pt / sum(want) for x in want]
        heights = []
        for ri, r in enumerate([cols] + rows):
            bold = ri == 0 or ri == emph
            lines = max(lines_for(r[c], z, max(20.0, widths[c] - _PAD_X), css, bold) for c in range(n))
            heights.append(round(lines * z * 1.2 + _PAD_Y, 2))
        total = sum(heights)
        if total <= h_pt or z - 0.5 < lo - 0.01:
            break
        z -= 0.5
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
    cap_h = 0.06 if s.get("caption") else 0.0
    emph = emphasised(s)
    hi = TABLE_PT.get(n, 11.0)
    lay = table_layout(cols, rows, W * (1 - 2 * M), H * (0.86 - y - cap_h - 0.01), t["body"][1],
                       _rng(t, "table", hi, min(hi, TABLE_MIN)), emph)
    h = min(0.89 - y - cap_h, lay["total"] / H)
    head_fill = t.get("dark", t["accent"]) if t["header"] == "band" else t["accent"]
    prims.append({"type": "table", "x": M, "y": y + 0.01, "w": 1 - 2 * M, "h": h, "columns": cols, "rows": rows,
                  "size": lay["size"], "font": t["body"][0], "css": t["body"][1], "head_fill": head_fill,
                  "head_color": t.get("on_accent", "#FFFFFF") if t.get("card") == "board" else "#FFFFFF", "stripe": t["surface"],
                  "ink": t["ink"], "rule": t["rule"], "base": t["bg"],
                  # measured (table_layout): column widths as fractions of the table, row heights as fractions of
                  # the slide (the header first), numeric columns flush right, the one emphasised row (from 1)
                  "widths": lay["widths"], "heights": [round(x / H, 4) for x in lay["heights"]], "align": lay["align"],
                  "emph": emph, "emph_fill": _tint(t["accent"], t["bg"], 0.16), **({} if lay["fits"] else {"fit": True})})
    if s.get("caption"):
        prims.append(_text(M, y + 0.02 + h, 1 - 2 * M, 0.06, [_para(s["caption"], 12.5, t, color=t["muted"], italic=True)]))
    return False


def _process(prims, s, t, ctx):
    _content_bg(prims, t)
    y = _header(prims, s, t)
    steps = [st if isinstance(st, dict) else {"title": str(st), "text": ""} for st in (s.get("steps") or [])][:7]
    n = max(1, len(steps))
    x0, x1 = M + 0.02, 1 - M - 0.02
    gap = (x1 - x0) / n
    detail = any(st.get("text") for st in steps)
    r = min(0.05 if n <= 4 else 0.04, gap * 0.26)  # circle radius in width fractions
    rh = r * W / H
    block = 2 * rh + (0.2 if detail else 0.08)  # the circles and the words under them
    cy = y + max(0.1, (0.86 - y - block) * 0.5) + rh
    if t.get("node") == "ring":
        _scribble(prims, x0 + gap / 2, x1 - gap / 2, cy, t["rule"], seed=n, amp=0.004, lw=2)
    elif t.get("node") == "square":
        prims.append(_line(x0 + gap / 2, cy, x1 - gap / 2, cy, t["accent"], 1.25, dash=True))
    else:
        prims.append(_line(x0 + gap / 2, cy, x1 - gap / 2, cy, t["rule"], 2.25 if t.get("node") != "numeral" else 0.75))
    for i, st in enumerate(steps):
        cx = x0 + gap * (i + 0.5)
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
        nump = _para(str(i + 1), 24 if n <= 4 else 20 if n <= 5 else 15, t, color=num_col, bold=node != "numeral", align="c", line=1.0,
                     font="head" if node == "numeral" else "body")
        if node == "square" and t.get("mono"):
            nump = {**nump, "font": t["mono"][0], "css": t["mono"][1]}
        prims.append(_text(cx - r, cy - rh, 2 * r, 2 * rh, [nump], valign="m"))
        tw = gap - 0.015
        hs, hp = fit(lambda z: [_para(st.get("title", ""), z, t, font="head", bold=True, align="c", line=1.1)], W * tw, H * 0.16, 22, 12)
        hh = text_height(hp, W * tw) / H + 0.01  # the step's detail goes right under its name
        prims.append(_text(cx - tw / 2, cy + rh + 0.03, tw, hh, hp))
        if st.get("text"):
            top = cy + rh + 0.03 + hh + 0.012
            _, bp = fit(lambda z: [_para(st["text"], z, t, color=t["muted"], align="c", line=1.25)], W * tw, H * (0.86 - top), 17, 10)
            prims.append(_text(cx - tw / 2, top, tw, 0.86 - top, bp))
    return False


def _statement(prims, s, t, ctx):
    """A slide that is only its title: the statement large, left-aligned in the middle of the slide."""
    _content_bg(prims, t)
    _, p = fit(lambda z: [_para(s.get("title", ""), z, t, font="head", bold=t["head_bold"], line=1.1)], W * 0.78, H * 0.4, 44, 26)
    if t.get("node") == "ring":
        _scribble(prims, M, M + 0.12, 0.37, t["accent"], seed=_seed(s.get("title", "")))
    else:
        prims.append(_rect(M, 0.36, 0.05, 0.008, t["accent"], radius=0.5 if t.get("card") == "soft" else 0.0))
    prims.append(_text(M, 0.4, 0.8, 0.4, p))
    return False


_KINDS = {"statement": _statement, "title": _title, "section": _section, "closing": _closing, "bullets": _bullets, "two-column": _two,
          "figure": _figure, "image": _image, "quote": _quote, "stat": _stat, "table": _table, "process": _process,
          "agenda": _agenda, "references": _references}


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
NO_KICKER = ("title", "section", "closing", "agenda", "references")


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
    for i, s in enumerate(planned):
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
               "kicker": _clip_words(sec_title, 40) if own else "", "kicker_no": sec if own else None, "type": typ,
               "date": date}
        out.append(render(s, theme_key_, ctx))
        _lint.after_render(s, out[-1])  # the slide's score: text that still does not fit
    return out


def _clip_words(text: str, cap: int) -> str:
    from .slides import _clip
    return _clip(text, cap)
