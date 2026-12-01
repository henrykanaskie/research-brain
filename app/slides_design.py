"""The design of a deck: built-in themes, the plan of the deck and each slide's drawing.

The AI only supplies content (an outline: see app/slides.py normalize). The app makes it look designed, the same for
every AI agent, so a small local model's outline comes out as well dressed as a big model's:

  plan(outline)          the deck as it will be shown: an outline slide may become a big-number, two-column,
                         process or table slide when its content says so, a long list is split over slides, and a
                         deck without them gets a title slide, an agenda, a references slide and a closing slide.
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
}
DEFAULT_THEME = "lab"
NEW_DRAWN = ("stat", "table", "process", "image")  # on an uploaded template these are drawn under its own title
THEME_IDS = tuple("@" + k for k in THEMES)


# What a deck is for, read from its title, subtitle and first slides: the look that suits it (a talk is dark and bold,
# a journal club warm and academic, a thesis review editorial, a group meeting clean). The user can change it.
# what the menu says the theme was chosen for ("Minimal, chosen for a thesis review")
_DECK_KIND_NAMES = {"paper": "a journal club", "minimal": "a thesis or committee review", "conference": "a talk",
                    "lab": "a group meeting"}
_DECK_KINDS = (
    ("paper", r"journal club|reading group|paper discussion|literature review"),
    ("minimal", r"thesis|dissertation|committee|qualif|prospectus|progress review|proposal defen[cs]e|defen[cs]e"),
    ("conference", r"conference|symposium|workshop|keynote|invited talk|\btalk\b|seminar|colloquium|AIAA|\bAPS\b|IEPC|\bJPC\b|poster"),
    ("lab", r"group meeting|lab meeting|weekly|update|stand-?up|check-?in"),
)


def theme_for(outline: dict | None) -> str:
    """The built-in theme for this kind of deck (see _DECK_KINDS); Lab when nothing says."""
    o = outline or {}
    slides = o.get("slides") or []
    text = " ".join(str(x) for x in [o.get("title"), o.get("subtitle"), o.get("kind"), o.get("for")] if x)
    if slides and isinstance(slides[0], dict):
        text += " " + " ".join(str(slides[0].get(k) or "") for k in ("title", "subtitle"))
    for key, pat in _DECK_KINDS:
        if re.search(pat, text, re.I):
            return key
    return DEFAULT_THEME


def theme_reason(outline: dict | None) -> str:
    """What kind of deck theme_for saw ("a talk"), '' when nothing said and Lab is just the default."""
    o = outline or {}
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
    base = 0.53 if "Georgia" in css.split(",")[0] else 0.55 if css.startswith("Arial") else 0.49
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


# ---------------------------------------------------------------- planning the deck
NUM = re.compile(r"^\s*(?P<num>[~≈<>]?\s*[+-−]?\d[\d.,]*\s*(?:%|x|×|-?fold|kHz|MHz|GHz|Hz|K|eV|keV|ms|µs|us|ns|s|mN|N|kW|W|kV|V|mA|A|mm|cm|km|m|kg|g|h|min|days?|hours?|years?|percent|pp)?)(?P<rest>.*)$")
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


def _notes(s: dict) -> str:
    """Speaker notes from the slide itself, when the outline has none."""
    k = s.get("layout")
    if k == "title":
        return f"Introduce the talk: {s.get('title', '')}. {s.get('subtitle', '')}".strip()
    if k == "section":
        return f"Next: {s.get('title', '')}."
    if k == "stat":
        return f"The key number: {s.get('stat', '')} {s.get('label', '')}. Say what it means and how it was measured."
    if k == "closing":
        return "Thank the audience and invite questions."
    if k == "quote":
        return f"Read the quote, then say why it matters{(' (' + s['by'] + ')') if s.get('by') else ''}."
    if k == "table":
        cols = [c for c in s.get("columns") or [] if c]
        return ("Walk through the table" + (f": {', '.join(cols)}" if cols else "") + ". Point out the row that matters most.")
    if k in ("figure", "image"):
        return (f"Explain the figure: {s['caption']}." if s.get("caption") else "Explain what the figure shows.") + \
            (" Then: " + "; ".join(p.rstrip(".") for p in _flat(s.get("bullets") or [])[:3]) + "." if s.get("bullets") else "")
    pts = _flat(s.get("bullets") or []) or _flat(s.get("left") or []) + _flat(s.get("right") or [])
    if k == "process":
        pts = [st.get("title", "") for st in s.get("steps") or []]
    if pts:
        return "Points to make: " + "; ".join(p.rstrip(".") for p in pts[:6]) + "."
    return f"{s.get('title', '')}.".strip(".") + "." if s.get("title") else ""


def plan(outline: dict, cite_label=None, auto_structure: bool = True) -> list[dict]:
    """The deck as shown and saved (see the module docstring)."""
    label = cite_label or (lambda c: c)
    out: list[dict] = []
    srcs = outline.get("slides") or []
    has = {s.get("layout") for s in srcs}
    for i, s in enumerate(srcs):
        p = upgrade(dict(s))
        p["src"] = i
        if not p.get("notes"):
            p["notes"] = _notes(p)
            p["notes_auto"] = True
        # a long list goes over several slides rather than becoming small print
        if p["layout"] == "bullets":
            tops = _tops(p.get("bullets") or [])
            weight = sum(1 + len(subs) * 0.7 + max(0, len(t) - 90) / 90 for t, subs in tops)
            if len(tops) > CAP_LINES or weight > CAP_LINES + 1:
                chunks, cur, w = [], [], 0.0
                for t, subs in tops:
                    tw = 1 + len(subs) * 0.7 + max(0, len(t) - 90) / 90
                    if cur and w + tw > 6:
                        chunks.append(cur)
                        cur, w = [], 0.0
                    cur.append((t, subs))
                    w += tw
                if cur:
                    chunks.append(cur)
                for j, ch in enumerate(chunks):
                    items: list = []
                    for t, subs in ch:
                        items.append(t)
                        if subs:
                            items.append(subs)
                    q = {**p, "bullets": items, "src": i}
                    if j:
                        q["title"] = (p.get("title") or "") + " (continued)"
                        q["notes"] = "" if not p.get("notes_auto") else _notes(q)
                    out.append(q)
                continue
        out.append(p)
    if not auto_structure or not out:
        return out
    # a deck needs a beginning and an end; weaker models often leave them out
    if out[0]["layout"] != "title" and outline.get("title"):
        out.insert(0, {"layout": "title", "title": outline["title"], "subtitle": "", "src": None, "auto": "title",
                       "notes": f"Introduce the talk: {outline['title']}."})
    sections = [p for p in out if p["layout"] == "section"]
    content = [p for p in out if p["layout"] not in ("title", "section", "closing", "agenda", "references")]
    if "agenda" not in has and len(sections) >= 2 and len(content) >= 5:
        at = 1 if out[0]["layout"] == "title" else 0
        out.insert(at, {"layout": "agenda", "title": "Outline", "bullets": [p.get("title", "") for p in sections],
                        "src": None, "auto": "agenda", "notes": "What the talk covers."})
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
                    "auto": "closing", "notes": "Thank the audience and invite questions."})
    else:
        end_at = len(out) - 1 if out[-1]["layout"] == "closing" else len(out)
    if "references" not in has and len(cites) >= 2:
        out.insert(end_at, {"layout": "references", "title": "References", "bullets": cites, "src": None,
                            "auto": "references", "notes": "The sources cited in the talk."})
    _fill_to(out, outline)
    return out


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
                        "src": None, "auto": "agenda", "notes": "What the talk covers."})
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
                         "auto": "takeaways", "notes": "The points to remember, one per part of the talk."})


# ---------------------------------------------------------------- drawing
def _c(t: dict, key: str) -> str:
    v = t.get(key)
    return v if isinstance(v, str) and v.startswith("#") else t["ink"]


def _para(text, size, t, *, font="body", color=None, bold=False, italic=False, align="l", bullet=None, level=0,
          after=0.0, line=1.15):
    name, css = t["head"] if font == "head" else t["body"]
    return {"text": text, "size": round(size, 1), "font": name, "css": css, "color": color or t["ink"], "bold": bold,
            "italic": italic, "align": align, "bullet": bullet, "level": level, "after": round(after, 1), "line": line}


def _text(x, y, w, h, paras, valign="t", **kw):
    return {"type": "text", "x": x, "y": y, "w": w, "h": h, "paras": paras, "valign": valign, **kw}


def _rect(x, y, w, h, fill, line=None, radius=0.0, lw=0.75, grad=None):
    r = {"type": "rect", "x": x, "y": y, "w": w, "h": h, "fill": fill, "line": line, "radius": radius, "lw": lw}
    if grad:  # (to colour, angle in degrees): fill fades to it; PowerPoint and the preview draw the same gradient
        r["grad"] = {"to": grad[0], "angle": grad[1]}
    return r


def _orb(x, y, d, fill, alpha):
    """A translucent circle, d wide (fraction of the slide's width), centred at (x, y): the soft shapes a field slide
    carries in its corner. Parts outside the slide are cut off, in the file as in the preview."""
    dh = d * W / H
    return {"type": "oval", "x": x - d / 2, "y": y - dh / 2, "w": d, "h": dh, "fill": fill, "line": None, "alpha": alpha}


def _orbs(prims, t, dark):
    """Two overlapping soft circles low on the right of a field slide (title, section, closing)."""
    if not dark or t.get("_top") is not None:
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


def _header(prims, s, t, *, dark_bg=False):
    """The title of a content slide in the theme's manner; returns the y (fraction) where content may start."""
    if t.get("_top") is not None:  # on an uploaded template: its own layout has the title
        return t["_top"]
    title = s.get("title") or ""
    head_name, head_css = t["head"]
    if t["header"] == "band":
        prims.append(_rect(0, 0, 1, 0.165, t.get("dark", t["ink"])))
        prims.append(_rect(0, 0.165, 1, 0.008, t["accent"]))
        size, paras = fit(lambda z: [_para(title, z, t, font="head", color=t.get("on_dark", "#FFFFFF"), bold=t["head_bold"], line=1.05)],
                          W * (1 - 2 * M), H * 0.12, 30, 20)
        prims.append(_text(M, 0.02, 1 - 2 * M, 0.13, paras, valign="m"))
        return 0.215
    top = 0.075 if t["header"] != "none" else 0.09
    size, paras = fit(lambda z: [_para(title, z, t, font="head", color=t["ink"], bold=t["head_bold"], line=1.05)],
                      W * (1 - 2 * M), H * 0.13, 32 if t["header"] != "none" else 34, 22)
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


def _footer(prims, s, t, ctx, *, dark=False):
    muted = t.get("on_dark_muted", "#C8CED8") if dark else t["muted"]
    cites = ctx.get("cites") or []
    if cites:
        prims.append(_text(M, 0.925, 0.74, 0.05, [_para("; ".join(cites), 9.5, t, color=muted, line=1.05)], valign="b",
                           role="cite"))
    n, total = ctx.get("n"), ctx.get("total")
    if n and s.get("layout") != "title":
        prims.append(_text(1 - M - 0.08, 0.925, 0.08, 0.05, [_para(str(n), 10, t, color=muted, align="r")], valign="b",
                           role="number"))


def render(s: dict, theme_key_: str, ctx: dict | None = None) -> list[dict]:
    """Drawing primitives for one planned slide in a built-in theme (see the module docstring)."""
    ctx = ctx or {}
    t = ctx.get("theme") or THEMES.get(theme_key_) or THEMES[DEFAULT_THEME]
    if ctx.get("content_top") is not None:  # only the content, below an uploaded template's own title
        t = {**t, "_top": ctx["content_top"]}
    k = s.get("layout") or "bullets"
    if k in ("figure", "image") and not s.get("figure_ref") and not (s.get("figure") and ctx.get("has_figure", lambda n: False)(s["figure"])):
        # a numbered figure that isn't in the answer: a plain slide with its points (an empty frame is worse in a
        # talk); a paper's figure ("Fig. 3 in ...") keeps a placeholder saying what to insert
        pts = list(s.get("bullets") or []) + ([s["caption"]] if s.get("caption") else [])
        s = {**s, "layout": "bullets", "bullets": pts}
        k = "bullets" if pts else "statement"  # nothing to show or say: its title, large, on its own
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
        if f and which == f[0] and t.get(f[1]):  # a full-bleed field fades gently into its deeper shade
            prims.insert(0, _rect(0, 0, 1, 1, col, grad=(t[f[1]], 35)))
        else:
            prims.insert(0, _rect(0, 0, 1, 1, col))
        if t.get("strip"):  # Paper: a burgundy strip down the left edge, like a journal's spine
            prims.insert(1, _rect(0, 0, 0.018, 1, t["accent"]))
    return col


def _title(prims, s, t, ctx):
    col = _fill_bg(prims, t, t["title_bg"])
    dark = _is_dark(col)
    ink = t.get("on_dark", "#FFFFFF") if dark else t["ink"]
    muted = t.get("on_dark_muted", "#C8CED8") if dark else t["muted"]
    title, sub = s.get("title") or "", s.get("subtitle") or ""
    if t.get("editorial"):  # Minimal: a large serif title set low and left, a hairline, the byline under it
        _, tp = fit(lambda z: [_para(title, z, t, font="head", color=ink, line=1.02)], W * 0.78, H * 0.42, 58, 32)
        th = min(0.44, text_height(tp, W * 0.78) / H + 0.02)
        prims.append(_text(0.09, 0.66 - th, 0.78, th, tp, valign="b"))
        prims.append(_line(0.09, 0.7, 0.91, 0.7, t["ink"], 0.75))
        if sub:
            _, sp = fit(lambda z: [_para(sub, z, t, color=muted, line=1.2)], W * 0.6, H * 0.14, 18, 12)
            prims.append(_text(0.09, 0.73, 0.6, 0.14, sp))
        prims.append(_text(0.71, 0.73, 0.2, 0.06, [_para(ctx.get("deck_note") or "", 11, t, color=muted, align="r")]))
        return dark
    centered = t["header"] == "none"
    w = 0.74 if not centered else 0.8
    x = (1 - w) / 2 if centered else 0.09
    size, paras = fit(lambda z: [_para(title, z, t, font="head", color=ink, bold=t["head_bold"], line=1.02,
                                       align="c" if centered else "l")], W * w, H * 0.34, 54, 30)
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
        _, sp = fit(lambda z: [_para(sub, z, t, color=muted, align="c" if centered else "l", line=1.2)], W * w, H * 0.16, 22, 14)
        prims.append(_text(x, (0.605 if dark else 0.545), w, 0.17, sp))
    if t["header"] == "band" and ctx.get("deck_note"):
        prims.append(_text(x, 0.86, w, 0.05, [_para(ctx["deck_note"], 11, t, color=muted)]))
    _orbs(prims, t, dark)
    return dark


def _section(prims, s, t, ctx):
    col = _fill_bg(prims, t, t["section_bg"])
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
        prims.append(_text(0.09, 0.74, 0.82, 0.1, [_para(sub, 18, t, color=muted)]))
    _orbs(prims, t, dark)
    return dark


def _closing(prims, s, t, ctx):
    col = _fill_bg(prims, t, t["closing_bg"])
    dark = _is_dark(col)
    ink = t.get("on_dark", "#FFFFFF") if dark else t["ink"]
    muted = t.get("on_dark_muted", "#C8CED8") if dark else t["muted"]
    _, p = fit(lambda z: [_para(s.get("title") or "Thank you", z, t, font="head", color=ink, bold=t["head_bold"], align="c", line=1.05)],
               W * 0.8, H * 0.22, 54, 32)
    prims.append(_text(0.1, 0.3, 0.8, 0.22, p, valign="b"))
    prims.append(_rect(0.47, 0.545, 0.06, 0.008, t["accent"]))
    sub = s.get("subtitle") or ""
    if sub:
        _, sp = fit(lambda z: [_para(sub, z, t, color=muted, align="c", line=1.2)], W * 0.7, H * 0.18, 20, 13)
        prims.append(_text(0.15, 0.59, 0.7, 0.18, sp))
    _orbs(prims, t, dark)
    return dark


def _content_bg(prims, t):
    _fill_bg(prims, t, "bg")


def _list_box(prims, items, t, x, y, w, h, hi=24, lo=16, numbered=False, color=None):
    size, paras = fit(lambda z: _bullet_paras(items, z, t, color=color, numbered=numbered), W * w, H * h, hi, lo)
    prims.append(_text(x, y, w, h, paras, fit=size is None))
    return size


def _bullets(prims, s, t, ctx):
    _content_bg(prims, t)
    y = _header(prims, s, t)
    items = s.get("bullets") or []
    h = 0.9 - y
    n = len(_tops(items))
    # few short points: larger and in the middle of the space, so the slide is composed, not empty below
    size, paras = fit(lambda z: _bullet_paras(items, z, t), W * 0.8, H * h, 34 if n <= 3 else 30 if n <= 4 else 24, 16)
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
    for i, it in enumerate(items):
        yy = y + i * row
        prims.append(_text(M + 0.01, yy, 0.08, row, [_para(f"{i + 1:02d}", big, t, font="head", color=t["accent"], bold=True)], valign="m"))
        prims.append(_text(M + 0.1, yy, 0.74, row, [_para(it, big, t, line=1.1)], valign="m"))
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
    for i, (ht, key) in enumerate(cols):
        x = M + i * (w + gap)
        prims.append(_rect(x, y, w, h, t["surface"], radius=0.04))
        prims.append(_rect(x, y, w, 0.008, t["accent"] if i == 0 else t["accent2"]))
        yy = y + 0.035
        head = s.get(ht) or ""
        if head:
            _, hp = fit(lambda z: [_para(head, z, t, font="head", color=t["accent"] if i == 0 else t["accent2"], bold=True, line=1.05)],
                        W * (w - 0.05), H * 0.1, 22, 15)
            prims.append(_text(x + 0.025, yy, w - 0.05, 0.1, hp, valign="t"))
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
    if pts:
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
    prims.append(_text(0.05, 0.8, 0.9, 0.12, band, valign="m"))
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
    _, sp = fit(lambda z: [_para(stat, z, t, font="head", color=t["accent"], bold=True, line=1.0, align="l" if rest else "c")],
                W * left_w, H * 0.36, 110, 48)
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
    _, hp = fit(lambda z: [_para(s.get("title") or "", z, t, font="head", color=soft, bold=t["head_bold"], line=1.1,
                                 align="l" if rest else "c")], W * tw, H * 0.16, 24, 15)
    prims.append(_text(left, 0.08, tw, 0.16, hp, valign="t"))
    _, sp = fit(lambda z: [_para(stat, z, t, font="head", color=num_col, bold=True, line=0.95, align="l" if rest else "c")],
                W * tw, H * 0.38, 150 if not rest else 120, 54)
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


def _table(prims, s, t, ctx):
    _content_bg(prims, t)
    y = _header(prims, s, t)
    cols = [str(c) for c in (s.get("columns") or [])]
    rows = [[str(c) for c in r] for r in (s.get("rows") or [])]
    n = max([len(cols)] + [len(r) for r in rows] + [1])
    cols = cols + [""] * (n - len(cols))
    rows = [r + [""] * (n - len(r)) for r in rows][:12]
    h = min(0.86 - y, 0.085 * (len(rows) + 1))
    longest = max([len(c) for c in cols] + [len(c) for r in rows for c in r] + [1])
    size = 18 if len(rows) <= 5 and longest <= 28 else 15 if len(rows) <= 8 else 12.5
    prims.append({"type": "table", "x": M, "y": y + 0.01, "w": 1 - 2 * M, "h": h, "columns": cols, "rows": rows,
                  "size": size, "font": t["body"][0], "css": t["body"][1], "head_fill": t.get("dark", t["accent"]) if t["header"] == "band" else t["accent"],
                  "head_color": "#FFFFFF", "stripe": t["surface"], "ink": t["ink"], "rule": t["rule"]})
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
    cy = y + (0.14 if detail else max(0.14, (0.86 - y) * 0.4))
    r = min(0.05 if n <= 4 else 0.04, gap * 0.26)  # circle radius in width fractions
    rh = r * W / H
    prims.append(_line(x0 + gap / 2, cy, x1 - gap / 2, cy, t["rule"], 2.25))
    for i, st in enumerate(steps):
        cx = x0 + gap * (i + 0.5)
        col = t["accent"] if i % 2 == 0 or t["header"] in ("none",) else t["accent2"]
        prims.append({"type": "oval", "x": cx - r, "y": cy - rh, "w": 2 * r, "h": 2 * rh, "fill": col, "line": None})
        prims.append(_text(cx - r, cy - rh, 2 * r, 2 * rh, [_para(str(i + 1), 24 if n <= 4 else 20 if n <= 5 else 15, t, color=t.get("on_accent", "#FFFFFF"),
                                                                     bold=True, align="c", line=1.0)], valign="m"))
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
    prims.append(_rect(M, 0.36, 0.05, 0.008, t["accent"]))
    prims.append(_text(M, 0.4, 0.8, 0.4, p))
    return False


_KINDS = {"statement": _statement, "title": _title, "section": _section, "closing": _closing, "bullets": _bullets, "two-column": _two,
          "figure": _figure, "image": _image, "quote": _quote, "stat": _stat, "table": _table, "process": _process,
          "agenda": _agenda, "references": _references}


def render_deck(planned: list[dict], theme_key_: str, cite_label=None, has_figure=None, deck_note: str = "",
                theme: dict | None = None, content_top: float | None = None, only=None, fig_aspect=None) -> list[list[dict] | None]:
    """Primitives for every planned slide (slide numbers, section numbers and citation labels filled in)."""
    label = cite_label or (lambda c: c)
    total = len(planned)
    out, sec = [], 0
    for i, s in enumerate(planned):
        if s.get("layout") == "section":
            sec += 1
        if only is not None and s.get("layout") not in only:
            out.append(None)
            continue
        ctx = {"n": i + 1, "total": total, "section_no": sec if s.get("layout") == "section" else None,
               "cites": [label(c) for c in (s.get("cite") or [])] if s.get("layout") not in ("references",) else [],
               "has_figure": has_figure or (lambda n: False), "deck_note": deck_note, "theme": theme,
               "content_top": content_top, "fig_aspect": fig_aspect or (lambda n: None)}
        out.append(render(s, theme_key_, ctx))
    return out
