"""The type in a deck, as the user wants it: a font and a size (in points) for each kind of text.

A deck's outline may carry "type": {kind: {"font", "size", "scale", "bold", "color"}} for these kinds:

  title      the deck's title (title slide; section and closing slides take its font)
  subtitle   the title slide's subtitle, a section's or closing slide's line under the title
  heading    each content slide's title
  body       points, columns, captions of callouts: the slide's text
  caption    a figure's or table's caption
  table      a table's cells
  footer     citations and slide numbers at the bottom
  all        a font (and optionally bold or colour) for every kind not given its own

"size" is a size the user asked for: the text is drawn at it (never shrunk below it; when it doesn't fit, the
preview says so). "scale" is "bigger" or "smaller" said without a number: the theme's own size times it.
Your style (app/slides.py load_style) may hold a "type" too: the default for every deck, under the deck's own.

Said in the chat ("titles in Georgia 36 pt", "make the body 20 point", "captions smaller", "use Calibri
everywhere", "footer 10pt", "bigger headings"): request(text, current) reads it here with no AI, and the page
applies it to the most recent deck (static/slidetext.js). apply(prims, typ) sets it on a slide's drawing
primitives (app/slides_design.py render), the same ones the preview draws and the .pptx is made from.
"""
from __future__ import annotations

import re

KINDS = ("title", "subtitle", "heading", "body", "caption", "table", "footer")
ALL = "all"
MIN_PT, MAX_PT = 6.0, 120.0
DEFAULT_PT = {"title": 54.0, "subtitle": 20.0, "heading": 32.0, "body": 24.0, "caption": 12.5, "table": 15.0, "footer": 10.0}

SERIFS = ("Source Serif 4", "Georgia", "Times New Roman", "Times", "Garamond", "EB Garamond", "Cambria", "Palatino", "Palatino Linotype",
          "Book Antiqua", "Baskerville", "Libre Baskerville", "Didot", "Charter", "Merriweather", "Source Serif Pro",
          "IBM Plex Serif", "Computer Modern", "CMU Serif", "Constantia", "Hoefler Text", "Iowan Old Style", "Minion Pro")
SANS = ("Source Sans 3", "Calibri", "Aptos", "Arial", "Helvetica", "Helvetica Neue", "Verdana", "Tahoma", "Trebuchet MS", "Segoe UI",
        "Gill Sans", "Futura", "Avenir", "Avenir Next", "Optima", "Lato", "Roboto", "Open Sans", "Source Sans Pro",
        "Inter", "Montserrat", "Fira Sans", "IBM Plex Sans", "Century Gothic", "Franklin Gothic", "Candara", "Corbel",
        "Arial Narrow", "Noto Sans")
MONO = ("Source Code Pro", "Consolas", "Menlo", "Courier New", "Courier", "Monaco", "Fira Code", "JetBrains Mono")
FONTS = SERIFS + SANS + MONO  # what the Text panel offers (the template's own fonts are added there)
_SERIF_CSS = "Georgia, 'Times New Roman', Times, serif"
_SANS_CSS = "Calibri, Carlito, 'Segoe UI', 'Helvetica Neue', Helvetica, Arial, sans-serif"
_MONO_CSS = "Consolas, Menlo, 'Courier New', monospace"


def css_for(font: str) -> str:
    """The stack the preview uses for a font name: the font first, then its family's fallbacks."""
    f = font.strip()
    low = f.lower()
    from . import slides_fonts as Fo
    if Fo.bundled_name(f):  # one of the app's own fonts: the same stack as the built-in themes
        return Fo.bundled_css(f)
    fam = _MONO_CSS if any(m.lower() == low for m in MONO) else _SERIF_CSS if (
        any(s.lower() == low for s in SERIFS) or "serif" in low and "sans" not in low) else _SANS_CSS
    return f"'{f}', {fam}"


_FONT_OK = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 .'&+-]{0,47}$")
_HEX = re.compile(r"^#[0-9A-Fa-f]{6}$")


def _spec(v) -> dict:
    if not isinstance(v, dict):
        return {}
    out: dict = {}
    f = v.get("font")
    if isinstance(f, str) and _FONT_OK.match(f.strip().strip("'\"")):
        out["font"] = f.strip().strip("'\"")
    for key, lo, hi in (("size", MIN_PT, MAX_PT), ("scale", 0.4, 2.5)):
        x = v.get(key)
        if isinstance(x, (int, float)) and not isinstance(x, bool):
            out[key] = round(max(lo, min(hi, float(x))), 2 if key == "scale" else 1)
    if isinstance(v.get("bold"), bool):
        out["bold"] = v["bold"]
    c = v.get("color")
    if isinstance(c, str) and _HEX.match(c.strip()):
        out["color"] = c.strip().upper()
    if "size" in out:
        out.pop("scale", None)
    return out


def sanitize(t) -> dict:
    """A "type" object as kept in an outline: only known kinds and valid values (whatever an AI or a hand edit wrote)."""
    if not isinstance(t, dict):
        return {}
    out = {}
    for k in KINDS + (ALL,):
        s = _spec(t.get(k))
        if k == ALL:
            s = {x: y for x, y in s.items() if x in ("font", "bold", "color")}
        if s:
            out[k] = s
    return out


def merged(base, own) -> dict:
    """Your style's type under a deck's own (per kind, the deck's values win)."""
    a, b = sanitize(base), sanitize(own)
    out = {k: dict(v) for k, v in a.items()}
    for k, v in b.items():
        cur = out.get(k, {})
        if "size" in v:
            cur.pop("scale", None)
        if "scale" in v:
            cur.pop("size", None)
        out[k] = {**cur, **v}
    return out


# ---------------------------------------------------------------- on a slide's primitives
def _font(typ: dict, kind: str) -> str | None:
    return (typ.get(kind) or {}).get("font") or (typ.get(ALL) or {}).get("font")


def wanted(typ: dict, kind: str, theme_size: float) -> float | None:
    """The size the user asked for this kind (a scale applies to the theme's size), else None."""
    s = typ.get(kind) or {}
    if s.get("size"):
        return float(s["size"])
    if s.get("scale"):
        return round(max(MIN_PT, min(MAX_PT, theme_size * float(s["scale"]))), 1)
    return None


def fixed(t: dict, kind: str, hi: float, lo: float) -> tuple[float, float]:
    """The range text of a kind is fitted in (app/slides_design.py fit): the user's size exactly when asked for."""
    typ = t.get("_type") or {}
    w = wanted(typ, kind, hi)
    return (w, w) if w else (hi, lo)


def kind_of(p: dict, para: dict, slide: dict, head_font: str) -> str | None:
    """Which kind of text a paragraph of a slide is (None: a number, a tag or a label the user's type doesn't touch)."""
    if para.get("kind"):
        return para["kind"]
    role = p.get("role")
    if role in ("cite", "number"):
        return "footer"
    if role in ("placeholder", "badge", "numeral", "tag"):  # a number in a circle, a big number, a tag: by design
        return None
    if role == "caption":
        return "caption"
    if role == "takeaway":
        return "body"
    text = (para.get("text") or "").strip()
    layout = slide.get("layout")
    title = (slide.get("title") or "").strip()
    is_head = para.get("face") == "head" if para.get("face") else para.get("font") == head_font
    if layout in ("title", "section", "closing"):
        if title and text == title:
            return "title"
        sub = (slide.get("subtitle") or "").strip()
        if sub and text and (text == sub or text in sub):
            return "subtitle"
        return None
    if title and text == title and is_head:
        return "heading"
    cap = (slide.get("caption") or "").strip()
    if cap and text and text.endswith(cap) and para.get("size", 99) <= 14:
        return "caption"
    if is_head:
        return None  # a big number, a column's or a step's heading: drawn in the title face by design
    if para.get("size", 0) < 9.5:
        return None
    return "body"


def apply(prims: list[dict], slide: dict, typ: dict, head_font: str, measure=None) -> list[str]:
    """The user's type on one slide's primitives (in place). Returns what doesn't fit at the asked size (the text is
    kept at that size, never shrunk below it)."""
    if not typ or not prims:
        return []
    problems: list[str] = []
    for p in prims:
        if p.get("type") == "table":
            f = _font(typ, "table")
            if f:
                p["font"], p["css"] = f, css_for(f)
            w = wanted(typ, "table", float(p.get("size") or DEFAULT_PT["table"]))
            if w:
                p["size"] = w
            continue
        if p.get("type") != "text":
            continue
        paras = p.get("paras") or []
        kinds = [kind_of(p, q, slide, head_font) for q in paras]
        if not any(kinds):
            continue
        # the first paragraph of each kind sets the scale (sub-points keep their step below their point)
        base = {}
        for q, k in zip(paras, kinds):
            if k and k not in base and not q.get("level"):
                base[k] = float(q.get("size") or DEFAULT_PT.get(k, 18))
        for q, k in zip(paras, kinds):
            if k and k not in base:
                base[k] = float(q.get("size") or DEFAULT_PT.get(k, 18))
        sized = False
        for q, k in zip(paras, kinds):
            if not k:
                continue
            f = _font(typ, k)
            if f:
                q["font"], q["css"] = f, css_for(f)
            w = wanted(typ, k, base[k])
            if w:
                q["size"] = round(float(q.get("size") or base[k]) * w / base[k], 1)
                sized = True
            spec = {**(typ.get(ALL) or {}), **(typ.get(k) or {})}
            if "bold" in spec:
                q["bold"] = spec["bold"]
            if spec.get("color"):
                q["color"] = spec["color"]
        if sized:
            p.pop("fit", None)  # never let PowerPoint shrink what the user sized
            if measure:
                from .slides_design import H, W, text_height
                if text_height(paras, W * float(p.get("w") or 1)) > H * float(p.get("h") or 1) * 1.04:
                    k = next(k for k in kinds if k)
                    problems.append(k)
    return problems


# ---------------------------------------------------------------- said in the chat
_KIND_WORDS = (  # the first that matches a clause wins
    (ALL, r"every ?(?:thing|where)|all (?:the |of the )?(?:text|fonts?|type)|the whole (?:deck|thing|presentation)|throughout|all over|across the (?:deck|slides)"),
    ("title", r"title slide(?:'s title)?|deck(?:'s)? title|main title|cover(?: slide)?(?: title)?|the title of the (?:deck|talk|presentation)"),
    ("subtitle", r"sub-?titles?|byline|sub-?headings?"),
    ("heading", r"(?:slide |page |section )?(?:titles?|headings?|headers?|headlines?)"),
    ("caption", r"captions?|figure (?:text|labels?)"),
    ("table", r"tables?(?: text| cells?)?|cells?"),
    ("footer", r"footers?|footnotes?|slide numbers?|page numbers?|citations?|references at the bottom|sources? line"),
    ("body", r"body(?: text)?|bullets?(?: points?)?|bullet text|points|main text|(?:the )?text(?! (?:in|of) the (?:title|caption))|content|paragraphs?|lists?"),
)
_FONT_NAMES = sorted(FONTS, key=len, reverse=True)
_FONT_RE = re.compile(r"(?<![\w-])(" + "|".join(re.escape(f) for f in _FONT_NAMES) + r")(?![\w-])", re.I)
_QUOTED = re.compile(r"[\"“”']([A-Za-z0-9][A-Za-z0-9 .&+-]{1,40})[\"“”']")
_GENERIC = re.compile(r"(?<![\w-])(sans[- ]?serif|serif|monospace(?:d)?)(?:\s+font)?(?![\w-])", re.I)
_SIZE = re.compile(r"(\d{1,3}(?:\.\d)?)\s*(?:-\s*)?(?:pt|pts|point|points|px)\b|\b(?:size|at)\s+(\d{1,3}(?:\.\d)?)\b(?!\s*%)", re.I)
_BIGGER = re.compile(r"\b(?:much |a lot |way )?(bigger|larger|greater|increase(?:d)?|enlarge)\b", re.I)
_SMALLER = re.compile(r"\b(?:much |a lot |way )?(smaller|tinier|reduce(?:d)?|decrease(?:d)?|shrink)\b", re.I)
_TIMES = re.compile(r"\b(\d(?:\.\d)?|twice|double)\s*(?:x|×|times)?\s*(?:as\s+)?(?:bigger|larger|smaller|big|large|small)", re.I)
_MUCH = re.compile(r"\b(much|a lot|way)\b", re.I)
_BOLD = re.compile(r"\b(not bold|un-?bold|no bold|regular weight|normal weight|less bold|bold|heavier)\b", re.I)
_COLOR = re.compile(r"#[0-9A-Fa-f]{6}\b")
_DEFAULT = re.compile(r"\b(from now on|going forward|by default|as (?:the |my )?default|on (?:all|every) (?:my |new )?(?:decks?|slides|presentations?)|"
                      r"for (?:all|every) (?:my |new |future )?(?:decks?|slides|presentations?)|in (?:all|every) (?:my |new |future )?(?:decks?|presentations?))\b", re.I)
_TYPE_CUE = re.compile(r"\b(font|fonts|typeface|type ?size|font ?size|size|pt|pts|point|points|bigger|larger|smaller|"
                       r"bold|serif|sans|monospace)\b", re.I)
_NOT_ASKING = re.compile(r"^\s*(what|why|which|who|when|where|is|are|does|do|should|how (?:big|large|small|many))\b", re.I)
# a request that also asks for new content, or a question about type, goes to the AI
_MORE = re.compile(r"\b(add|remove|delete|insert|rewrite|write|explain|summari[sz]e|translate|split|merge|plot|draw|"
                   r"another slide|new slide|more slides|a slide (?:about|on|for))\b", re.I)


_OTHER_THING = re.compile(r"\b(charts?|plots?|graphs?|figures?|diagrams?|axis|axes|legends?|ticks?|labels?|nodes?|edges?|"
                          r"pages?|equations?|code|map|regions?|notes?|pdf|chat)\b", re.I)


def _clauses(text: str) -> list[str]:
    parts = re.split(r"[;,\n]|\.(?=\s|$)|(?<![^\S\n])\s+(?:and|but|while|with)\s+(?=(?:the |make |use |set |put |have |all |every|"
                     r"slide |sub|title|heading|header|body|bullet|caption|table|footer|text|point|font|size|bigger|smaller|larger|\d))", text, flags=re.I)
    return [p.strip() for p in parts if p and p.strip()]


def _kinds_in(clause: str) -> list[str]:
    low = clause.lower()
    found: list[tuple[int, str]] = []
    taken: list[tuple[int, int]] = []
    for k, pat in _KIND_WORDS:
        for m in re.finditer(r"(?<![\w-])(?:" + pat + r")(?![\w-])", low):
            if any(m.start() < b and a < m.end() for a, b in taken):
                continue
            taken.append((m.start(), m.end()))
            found.append((m.start(), k))
    return [k for _, k in sorted(found)]


_WORDLIKE = {"times", "inter", "charter", "courier", "optima", "futura", "monaco"}  # also ordinary words: "2 times bigger"


def _font_in(clause: str) -> str | None:
    for m in _FONT_RE.finditer(clause):
        low = m.group(1).lower()
        if low in _WORDLIKE and m.group(1) == low:
            continue
        return next(f for f in FONTS if f.lower() == low)
    q = _QUOTED.search(clause)
    if q and re.search(r"\b(font|typeface|in|use|set)\b", clause, re.I):
        return q.group(1).strip()
    g = _GENERIC.search(clause)
    if g:
        w = g.group(1).lower()
        return "Source Code Pro" if w.startswith("mono") else "Source Sans 3" if "sans" in w else "Source Serif 4"
    return None


def request(text: str, current=None) -> dict | None:
    """{"type": the deck's new type, "said": what changed, in words, "default": true when it is for every deck}
    when a message only asks for fonts or sizes in slides; None for anything else (it goes to the AI)."""
    t = re.sub(r"\s+", " ", str(text or "")).strip()
    if not t or len(t) > 260 or len(t.split()) > 40 or "```" in t:
        return None
    if _NOT_ASKING.search(t) and t.endswith("?"):
        return None
    if _MORE.search(t) or not (_TYPE_CUE.search(t) or _SIZE.search(t) or _FONT_RE.search(t) or _TIMES.search(t)):
        return None
    # about another kind of thing ("make the chart labels bigger", "the axis font"): not the deck's type
    if _OTHER_THING.search(t) and (not re.search(r"\b(slides?|deck|presentation|powerpoint)\b", t, re.I) or not _kinds_in(t)):
        return None
    cur = sanitize(current)
    out = {k: dict(v) for k, v in cur.items()}
    said: list[str] = []
    last_kinds: list[str] = []
    any_change = False
    for clause in _clauses(t):
        kinds = _kinds_in(clause) or last_kinds
        font = _font_in(clause)
        sm = _SIZE.search(clause)
        size = float(sm.group(1) or sm.group(2)) if sm else None
        if size is not None and not (MIN_PT <= size <= MAX_PT):
            size = None
        big, small = _BIGGER.search(clause), _SMALLER.search(clause)
        times = _TIMES.search(clause)
        if times and not (big or small):  # "twice as big"
            big, small = (times, None) if re.search(r"big|large", times.group(0), re.I) else (None, times)
        bm = _BOLD.search(clause)
        col = _COLOR.search(clause)
        if not (font or size or big or small or bm or col):
            if kinds:
                last_kinds = kinds
            continue
        if not kinds:
            # "use Calibri": everywhere; "make it 20 pt": the body text; "make it bold" or "bigger" alone says too
            # little to change a deck (it may be about a chart): the AI hears it
            if not (font or size is not None):
                continue
            kinds = [ALL] if font and size is None else ["body"]
        last_kinds = kinds
        for k in kinds:
            targets = [k]
            if k == ALL and (size or big or small):
                targets = list(KINDS)  # every kind at that size makes no sense; a scale does
            if k == "heading" and font:
                targets = ["heading", "title"]  # "titles in Georgia": the deck's title too
            for kk in targets:
                spec = dict(out.get(kk, {}))
                if font:
                    spec["font"] = font
                if size is not None and kk == k and k != ALL:
                    spec["size"] = size
                    spec.pop("scale", None)
                elif (big or small) and kk != ALL and (kk == k or k == ALL):
                    f = (1.3 if _MUCH.search(clause) else 1.15) if big and not small else (0.75 if _MUCH.search(clause) else 0.87)
                    if times:  # "twice as big", "2x smaller"
                        n = 2.0 if times.group(1).lower() in ("twice", "double") else float(times.group(1))
                        f = n if big and not small else 1 / n
                    if spec.get("size"):
                        spec["size"] = round(max(MIN_PT, min(MAX_PT, spec["size"] * f)), 1)
                    else:
                        spec["scale"] = round(max(0.4, min(2.5, (spec.get("scale") or 1.0) * f)), 2)
                if bm:
                    spec["bold"] = not re.match(r"(not|un|no|regular|normal|less)", bm.group(1), re.I)
                if col:
                    spec["color"] = col.group(0).upper()
                if spec != out.get(kk, {}):
                    out[kk] = spec
                    any_change = True
        bits = []
        if font:
            bits.append(font)
        if size is not None:
            bits.append(f"{size:g} pt")
        elif big or small:
            bits.append("bigger" if big and not small else "smaller")
        if bm:
            bits.append("not bold" if re.match(r"(not|un|no|regular|normal|less)", bm.group(1), re.I) else "bold")
        names = {"title": "the title", "subtitle": "subtitles", "heading": "slide titles", "body": "the text",
                 "caption": "captions", "table": "tables", "footer": "the footer", ALL: "everything"}
        lead = " in " if (font or size is not None) else " "
        said.append(f"{' and '.join(names[k] for k in kinds)}{lead}{' '.join(bits)}".replace("not bold", "regular weight"))
    if not any_change:
        return None
    return {"type": sanitize(out), "said": "; ".join(said), "default": bool(_DEFAULT.search(t))}
