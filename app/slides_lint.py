"""The content check before layout: what an outline says is repaired so that every slide can be laid out well, and
each slide is given a quality score with the reasons for it.

Two places call it:

  app/slides.py normalize()      clean_slide(): one outline slide at a time, and the outline keeps as many slides as
                                 it had (the editor's slide numbers stay true). Junk points ("None", "N/A", "null",
                                 "-") go, a big-number slide whose "number" is a sentence becomes a list or a
                                 statement, a table's header is cut to as many columns as its rows have, and the row
                                 to emphasise is read.
  app/slides_design.py plan()    repair(): the deck as it will be shown. The outline is not changed: an empty slide
                                 is left out (or its title stands alone as a statement), a point of more than
                                 BULLET_WORDS words is shortened on the slide and kept whole in the speaker notes, a
                                 one-point slide joins its neighbour (same title, or same section), a long list is
                                 tightened, then set in two columns, and only then continued on as few slides as it
                                 needs, and a table too tall for a slide is continued with its header.
                                 finish() then scores every slide, and after_render() adds what only the drawing
                                 knows (text that still does not fit).

A planned slide's score is slide["quality"] = {"score": 0 to 100, "level": "good" | "fair" | "poor",
"reasons": ["..."]}; the slide editor shows it as a small dot (static/slides.js). "also" on a planned slide lists the
outline slides that were joined to it or left out beside it, so the editor can still open them.
"""
from __future__ import annotations

import re

BULLET_WORDS = 22  # a point on a slide: more than this is a paragraph, and is read instead of listened to
SUB_WORDS = 16
COMFORT_PT = 18    # a list is kept in one column when it fits at this size
SAFE_PT = 16       # and never set smaller than this
MERGE_WORDS = 14   # a "short" point: a slide holding only one of these is a fragment
GOOD, FAIR = 85, 60

_JUNK = re.compile(r"^(?:none|null|nil|nan|undefined|n\s*/\s*a|n\.a\.?|na|[\W_]*)$", re.I)
_TEXT_KEYS = ("title", "subtitle", "caption", "label", "by", "quote", "left_title", "right_title", "notes")
_STOP = {"a", "an", "the", "of", "and", "or", "to", "in", "on", "at", "by", "for", "with", "that", "which", "from",
         "as", "is", "are", "was", "were", "its", "their", "this", "these", "than", "but", "into", "over", "via"}
_ENDING = re.compile(r"\b(thanks?|thank you|questions?|q\s*&\s*a|acknowledge?ments?|contact)\b", re.I)


# ---------------------------------------------------------------- the outline, one slide at a time (normalize)
def is_junk(text) -> bool:
    """A point that says nothing: empty, only punctuation, or a model's word for "no value"."""
    return bool(_JUNK.match(str(text or "").strip()))


def clean_items(items) -> list:
    """Bullets without the junk ones. The sub-points of a point that goes become points themselves."""
    out: list = []
    orphan = False
    for it in items or []:
        if isinstance(it, str):
            orphan = is_junk(it)
            if not orphan:
                out.append(it)
        else:
            sub = [x for x in it if isinstance(x, str) and not is_junk(x)]
            if not sub:
                continue
            if orphan or not out:
                out.extend(sub)
            else:
                out.append(sub)
            orphan = False
    return out


def number_like(text: str) -> bool:
    """Whether a big-number slide's "stat" can be set as a big number: "4x", "27 %", "10 to 30 kHz", "p < 0.001",
    "Half". A sentence ("We saw a large drop in amplitude") can't."""
    t = str(text or "").strip()
    words = t.split()
    if not t or len(t) > 24 or len(words) > 4:
        return False
    return bool(re.search(r"\d", t)) or len(words) <= 2


def emphasis(raw, rows: list) -> int | None:
    """The body row an outline asks to emphasise, counted from 1 (0: none, said on purpose; None: not said). A
    number, or the row's first cell ("Ours", "Total")."""
    if raw is None or raw == "":
        return None
    if raw is False:
        return 0
    if isinstance(raw, (int, float)) and not isinstance(raw, bool):
        n = int(raw)
        if n < 0:  # -1: the last row
            n = len(rows) + 1 + n
        return n if 0 <= n <= len(rows) else None
    key = re.sub(r"[\W_]+", " ", str(raw)).strip().lower()
    if key.isdigit():
        return emphasis(int(key), rows)
    if key in ("last", "total"):
        return len(rows) or None
    for i, r in enumerate(rows):
        if r and re.sub(r"[\W_]+", " ", str(r[0])).strip().lower() == key:
            return i + 1
    return None


def clean_slide(slide: dict, i: int, warnings: list[str]) -> dict:
    """One normalized outline slide, repaired in place of itself (never dropped here: see the module docstring)."""
    before = sum(len(slide.get(k) or []) for k in ("bullets", "left", "right"))
    for k in ("bullets", "left", "right"):
        if isinstance(slide.get(k), list):
            slide[k] = clean_items(slide[k])
    if before - sum(len(slide.get(k) or []) for k in ("bullets", "left", "right")) > 0:
        warnings.append(f"slide {i + 1}: points that say nothing (“None”, “N/A”, “-”) were left out")
    for k in _TEXT_KEYS:
        if isinstance(slide.get(k), str) and slide[k] and is_junk(slide[k]):
            slide[k] = ""
    if isinstance(slide.get("steps"), list):
        slide["steps"] = [{**st, "text": "" if is_junk(st.get("text")) else st.get("text", "")}
                          for st in slide["steps"] if not is_junk(st.get("title"))]
    if isinstance(slide.get("cite"), list):
        slide["cite"] = [c for c in slide["cite"] if not is_junk(c)]
    if slide.get("layout") == "stat":
        stat = slide.get("stat") or ""
        if number_like(stat):
            slide["stat"] = stat
        elif stat:
            lab = slide.get("label") or ""
            pts = [stat] + ([lab] if lab and lab != stat else []) + list(slide.get("bullets") or [])
            if not slide.get("title"):
                slide["title"], pts = stat[:200], pts[1:]
            warnings.append(f"slide {i + 1}: the big number was a sentence, shown as {'a list' if pts else 'a statement'}")
            slide = {**{k: v for k, v in slide.items() if k not in ("stat", "label")}, "layout": "bullets", "bullets": pts}
    if slide.get("layout") == "table":
        rows = slide.get("rows") or []
        width = max((len(r) for r in rows), default=0)
        cols = slide.get("columns") or []
        if rows and len(cols) > width:
            warnings.append(f"slide {i + 1}: the table's header had {len(cols) - width} more "
                            f"column{'s' if len(cols) - width > 1 else ''} than its rows, left out")
            slide["columns"] = cols[:width]
    return slide


def bold_row(rows: list) -> tuple[list, int | None]:
    """(rows without Markdown's ** marks, the first row written wholly in bold, counted from 1): "**Ours**" in a
    table is how a model says which row matters."""
    hit = None
    out = []
    for i, r in enumerate(rows):
        cells = [str(c) for c in r]
        marked = [c for c in cells if c.strip()]
        if hit is None and marked and all(re.fullmatch(r"\s*(\*\*|__).+\1\s*", c) for c in marked):
            hit = i + 1
        out.append([re.sub(r"^\s*(\*\*|__)(.+)\1\s*$", r"\2", c) for c in cells])
    return out, hit


# ---------------------------------------------------------------- the score
def note(p: dict, penalty: int, reason: str) -> None:
    """A reason on a planned slide's score (once), and what it costs."""
    q = p.setdefault("quality", {"score": 100, "level": "good", "reasons": []})
    if reason in q["reasons"]:
        return
    q["reasons"] = [*q["reasons"], reason]
    q["score"] = max(0, int(q["score"]) - penalty)
    q["level"] = "good" if q["score"] >= GOOD else "fair" if q["score"] >= FAIR else "poor"


def _fork(p: dict, **changes) -> dict:
    """A copy of a planned slide with its own score (two slides made from one must not share it)."""
    q = p.get("quality")
    out = {**p, **changes}
    if q:
        out["quality"] = {**q, "reasons": list(q["reasons"])}
    return out


def _words(text) -> int:
    return len(str(text or "").split())


def _all_text(p: dict) -> list[str]:
    from .slides_design import _flat
    out = [p.get(k) or "" for k in ("subtitle", "caption", "label", "quote", "left_title", "right_title")]
    if p.get("layout") == "two-column":
        out += _flat(p.get("left")) + _flat(p.get("right"))
    else:
        out += _flat(p.get("bullets"))
    for st in p.get("steps") or []:
        out += [st.get("title", ""), st.get("text", "")]
    return [x for x in out if x]


def finish(planned: list[dict]) -> list[dict]:
    """Every planned slide's score, from what was repaired and what is still wrong with it."""
    from .slides_design import _tops
    for p in planned:
        note(p, 0, "")  # every slide has a score
        p["quality"]["reasons"] = [r for r in p["quality"]["reasons"] if r]
        k = p.get("layout")
        if k in ("bullets", "two-column", "stat", "table", "process", "agenda", "references") and not p.get("title"):
            note(p, 15, "No title: a slide needs to say what it is about")
        if k in ("title", "section", "closing", "agenda", "references", "table"):
            continue
        n = sum(_words(x) for x in _all_text(p))
        if n > 110:
            note(p, 20, f"Dense: {n} words on one slide")
        elif n > 75:
            note(p, 10, f"Dense: {n} words on one slide")
        if k == "bullets":
            tops = _tops(p.get("bullets") or [])
            if len(tops) > 6:
                note(p, 5, f"{len(tops)} points: more than six is hard to take in")
            if len(tops) == 1 and not tops[0][1] and p.get("src") is not None:
                note(p, 5, "Only one point: it could join another slide")
    return planned


def after_render(s: dict, prims: list[dict] | None) -> None:
    """What only the drawing knows: text that does not fit even at the smallest size, or at the size the user set."""
    if not prims or "quality" not in s:
        return
    if any(p.get("fit") for p in prims if p.get("type") in ("text", "table")):
        note(s, 25, "Too much text for the slide: it is shrunk to fit")
    if s.get("too_long"):
        note(s, 15, "Too long at your text size")
    for p in prims:
        if p.get("type") == "table" and float(p.get("size") or 99) < 12:
            note(s, 8, f"Small table text ({float(p['size']):g} pt): fewer columns or rows would read better")


# ---------------------------------------------------------------- shortening a point
_ABBR = re.compile(r"(?:\b(?:fig|figs|eq|eqs|ref|refs|sec|tab|al|vs|cf|ca|approx|no|dr|prof|e\.g|i\.e|etc)|\b[A-Z])\.$", re.I)


def _sentences(text: str) -> list[str]:
    """The sentences of a point ("Fig. 3" and "et al. 2002" do not end one)."""
    out: list[str] = []
    for part in re.split(r"(?<=[.!?])\s+(?=[\"“(\[]?[A-Z0-9])", text):
        if out and _ABBR.search(out[-1]):
            out[-1] += " " + part
        else:
            out.append(part)
    return out


def tighten(text: str, cap: int = BULLET_WORDS) -> tuple[str, bool]:
    """(the point in at most cap words, whether it was shortened). Whole sentences are kept when the first ones fit;
    otherwise it stops at the last clause that fits, or after cap words, and says so with an ellipsis."""
    text = str(text or "")
    words = text.split()
    if len(words) <= cap:
        return text, False
    sents = _sentences(text)
    if len(sents) > 1 and 4 <= _words(sents[0]) <= cap:
        keep = [sents[0]]
        for s in sents[1:]:
            if sum(_words(x) for x in keep) + _words(s) > cap:
                break
            keep.append(s)
        return " ".join(keep), True
    head = words[:cap]
    cut = len(head)
    for j in range(len(head) - 1, max(cap // 2, 6) - 1, -1):  # the last clause boundary in the second half
        if re.search(r"[;:,]$", head[j]) or (j + 1 < len(words) and words[j + 1][:1] in "(["):
            cut = j + 1
            break
    head = head[:cut]
    while len(head) > 4 and head[-1].strip(".,;:()[]").lower() in _STOP:  # never end on "the" or "of"
        head.pop()
    return " ".join(head).rstrip(" ,;:([{-/.") + "…", True


def _tighten_items(items) -> tuple[list, dict]:
    """(items with long points shortened, {shortened point: [the whole point, ...]})."""
    out: list = []
    over: dict = {}
    for it in items or []:
        if isinstance(it, str):
            short, cut = tighten(it, BULLET_WORDS)
            if cut:
                over.setdefault(short, []).append(it)
            out.append(short)
        else:
            sub = []
            for x in it:
                short, cut = tighten(x, SUB_WORDS)
                if cut:
                    over.setdefault(short, []).append(x)
                sub.append(short)
            out.append(sub)
    return out, over


def _with_notes(notes: str, fulls: list[str]) -> str:
    return "\n\n".join(x for x in (notes or "", "\n".join(fulls)) if x)


def _shortened(p: dict, fulls: list[str]) -> list[str]:
    """Says on the slide's score how many of its points were shortened."""
    n = len(fulls)
    if n:
        note(p, min(15, 4 * n), f"{n} point{'s were' if n > 1 else ' was'} shortened for the slide: "
                                f"the whole text is in the speaker notes")
    return fulls


def _fulls(items, over: dict) -> list[str]:
    from .slides_design import _flat
    out = []
    for x in _flat(items):
        if x in over:  # two points may shorten to the same words: each takes its own whole text, in order
            out.append(over[x].pop(0) if len(over[x]) > 1 else over[x][0])
    return out


# ---------------------------------------------------------------- an empty slide
def _statement(p: dict) -> dict:
    out = {**p, "layout": "statement", "auto": "statement"}
    note(out, 10, "Only a title: shown as a statement")
    return out


def _listed(p: dict, pts: list, why: str) -> dict | None:
    """A slide of another kind that has nothing of its own to show: its leftover text as a list, its title alone as a
    statement, or nothing (None)."""
    pts = [x for x in pts if x]
    if pts:
        out = {**p, "layout": "bullets", "bullets": pts}
        note(out, 8, why)
        return out
    return _statement(p) if p.get("title") else None


def fix_empty(p: dict) -> dict | None:
    """The slide, a slide that shows what it does have, or None when it has nothing at all: no blank slide reaches
    the deck."""
    k = p.get("layout")
    title = p.get("title")
    if k in ("title", "section", "closing"):
        return p if (title or p.get("subtitle")) else None
    if k == "bullets":
        return p if p.get("bullets") else (_statement(p) if title else None)
    if k in ("agenda", "references"):
        return p if p.get("bullets") else None
    if k == "two-column":
        left, right = p.get("left") or [], p.get("right") or []
        if left and right:
            return p
        items = left or right
        head = (p.get("left_title") if left else p.get("right_title")) or ""
        if not items:
            return _listed(p, [p.get("left_title"), p.get("right_title")], "Two columns without points: shown as a list")
        if head and title and all(isinstance(x, str) for x in items):
            items = [head, list(items)]
        elif head and title:
            items = [head, *items]
        out = {**p, "layout": "bullets", "bullets": items, "title": title or head}
        note(out, 5, "Only one column had points: shown as a list")
        return out
    if k == "table":
        return p if p.get("rows") else _listed(p, [p.get("caption")], "A table without rows: shown as a list")
    if k == "process":
        return p if p.get("steps") else _listed(p, [], "")
    if k == "quote":
        return p if p.get("quote") else _listed(p, [p.get("by")], "A quote slide without a quote: shown as a list")
    if k in ("figure", "image"):
        return p if (p.get("figure") or p.get("figure_ref") or p.get("bullets") or p.get("caption") or title) else None
    return p


# ---------------------------------------------------------------- how much fits
_MEASURE = None


def _theme() -> dict:
    """The theme text is measured in before the look is known: the widest of the built-in text faces, so what fits
    here fits in every theme."""
    global _MEASURE
    if _MEASURE is None:
        from . import slides_design as D
        _MEASURE = max(D.THEMES.values(), key=lambda t: D._avg(t["body"][1]))
    return _MEASURE


def _top(title: str) -> float:
    """Where a content slide's text starts under its title (the tallest header of the built-in themes)."""
    from . import slides_design as D
    t = _theme()
    lines = D.lines_for(title or "", 32, D.W * (1 - 2 * D.M), t["head"][1], True)
    return 0.235 if lines <= 1 else 0.305


def _items_of(tops: list) -> list:
    out: list = []
    for text, subs in tops:
        out.append(text)
        if subs:
            out.append(list(subs))
    return out


def _height(tops: list, size: float, width: float) -> float:
    """The height of a list at a size in a column width (both in fractions of the slide)."""
    from . import slides_design as D
    return D.text_height(D._bullet_paras(_items_of(tops), size, _theme()), D.W * width) / D.H


def _single(tops: list, y: float) -> float | None:
    """The size a list fits at in one column, None when it does not even at the safe size."""
    for z in range(24, SAFE_PT - 1, -1):
        if _height(tops, z, 0.8) <= 0.9 - y:
            return float(z)
    return None


def _double(tops: list, y: float) -> tuple[float, int] | None:
    """(size, how many points go left) for the list in two balanced columns, None when it does not fit."""
    if len(tops) < 4:
        return None
    room = 0.885 - y - 0.07
    width = (1 - 2 * 0.065 - 0.03) / 2 - 0.05
    at = min(range(1, len(tops)), key=lambda k: (max(_height(tops[:k], COMFORT_PT, width), _height(tops[k:], COMFORT_PT, width)), -k))
    for z in range(22, SAFE_PT - 1, -1):
        if max(_height(tops[:at], z, width), _height(tops[at:], z, width)) <= room:
            return float(z), at
    return None


def _layout_for(tops: list, y: float, cap: int):
    """("single", size) | ("double", size, split) | None: one column when it reads comfortably, two columns before
    small type, small (but safe) type before another slide."""
    one = _single(tops, y) if len(tops) <= cap else None
    if one and one >= COMFORT_PT:
        return ("single", one)
    two = _double(tops, y)
    if two:
        return ("double", *two)
    if one:
        return ("single", one)
    return None


def _partition(weights: list[float], k: int) -> list[int]:
    """Where to cut a row of weights into k runs so the heaviest run is as light as it can be (the cut indexes)."""
    n = len(weights)
    pre = [0.0]
    for w in weights:
        pre.append(pre[-1] + w)
    best = [[float("inf")] * (n + 1) for _ in range(k + 1)]
    back = [[0] * (n + 1) for _ in range(k + 1)]
    best[0][0] = 0.0
    for j in range(1, k + 1):
        for i in range(j, n + 1):
            for m in range(j - 1, i):
                v = max(best[j - 1][m], pre[i] - pre[m])
                if v < best[j][i]:
                    best[j][i], back[j][i] = v, m
    cuts, i = [], n
    for j in range(k, 0, -1):
        i = back[j][i]
        cuts.append(i)
    return sorted(cuts)[1:]


def _condense(p: dict, over: dict, cap: int) -> list[dict]:
    """A bullets slide as the fewest slides its list fits on: one column, else two columns, else continued."""
    from .slides_design import _tops
    tops = _tops(p.get("bullets") or [])
    title = p.get("title") or ""
    base_notes = p.get("notes") or ""
    over = {k: list(v) for k, v in over.items()}

    def made(part: list, how, j: int, of: int) -> dict:
        items = _items_of(part)
        q = _fork(p, bullets=items)
        q["notes"] = _with_notes(base_notes if j == 0 else "", _shortened(q, _fulls(items, over)))
        if j:
            q["title"] = title + " (continued)"
        if how and how[0] == "double":
            at = how[2]
            q.update(layout="two-column", auto="two-column", left_title="", right_title="",
                     left=_items_of(part[:at]), right=_items_of(part[at:]))
            note(q, 4, f"{len(part)} points set in two columns to stay on one slide")
        if of > 1:
            note(q, 12, f"Too much for one slide: continued over {of} slides")
        return q

    how = _layout_for(tops, _top(title), cap)
    if how or len(tops) <= 1:
        return [made(tops, how, 0, 1)]
    weights = [_height([t], COMFORT_PT, 0.8) + 0.02 for t in tops]
    y = _top(title + " (continued)")
    for k in range(2, len(tops) + 1):
        cuts = [0, *_partition(weights, k), len(tops)]
        parts = [tops[a:b] for a, b in zip(cuts, cuts[1:])]
        hows = [_layout_for(part, y, cap) for part in parts]
        if all(hows) or k == len(tops):
            return [made(part, h, j, k) for j, (part, h) in enumerate(zip(parts, hows))]
    return [made(tops, None, 0, 1)]


def _split_table(p: dict) -> list[dict]:
    """A table too tall for a slide even in its smallest type: continued, with its header, on as few slides as it
    needs."""
    from . import slides_design as D
    rows = p.get("rows") or []
    t = _theme()
    y = _top(p.get("title") or "")
    room = D.H * (0.86 - y - (0.07 if p.get("caption") else 0.01))
    fits = lambda part: D.table_layout(p.get("columns") or [], part, D.W * (1 - 2 * D.M), room, t["body"][1])["fits"]
    if len(rows) < 2 or fits(rows):
        return [p]
    em = D.emphasised(p)
    for k in range(2, len(rows) + 1):
        size = -(-len(rows) // k)
        parts = [rows[a:a + size] for a in range(0, len(rows), size)]
        if all(fits(part) for part in parts) or k == len(rows):
            out = []
            for j, part in enumerate(parts):
                q = _fork(p, rows=part)
                if j:
                    q["title"] = (p.get("title") or "") + " (continued)"
                    q["notes"] = ""
                q["emphasis"] = em - j * size if em and j * size < em <= j * size + len(part) else 0
                note(q, 12, f"The table is too long for one slide: continued over {len(parts)} slides")
                out.append(q)
            return out
    return [p]


# ---------------------------------------------------------------- one-point slides
def _key(text) -> str:
    return re.sub(r"[\W_]+", " ", re.sub(r"\s*\((continued|cont\.?|\d+)\)\s*$", "", str(text or ""), flags=re.I)).strip().lower()


def _fragment(p: dict) -> str | None:
    """The single short point of a slide that holds nothing else, else None."""
    if p.get("layout") != "bullets" or p.get("auto") or p.get("src") is None or p.get("figure"):
        return None
    b = p.get("bullets") or []
    if len(b) != 1 or not isinstance(b[0], str) or _words(b[0]) > MERGE_WORDS:
        return None
    if _ENDING.search(p.get("title") or "") or _ENDING.search(b[0]):
        return None  # "Thanks" / "Questions?": an ending, not a stray point
    return b[0]


def merge_fragments(slides: list[dict], cap: int) -> list[dict]:
    """A slide with one short point joins the slide before it (else the one after) when they have the same title,
    or stand next to each other in the same section; its notes and sources go with it."""
    from .slides_design import _tops
    out: list[dict] = []
    in_section = False
    pending: dict | None = None  # a fragment waiting for the slide after it

    def room(q: dict) -> bool:
        return q.get("layout") == "bullets" and not q.get("auto") and 0 < len(_tops(q.get("bullets") or [])) < min(cap, 7)

    def join(q: dict, frag: dict, first: bool, same: bool) -> None:
        point = frag["bullets"][0]
        ft = frag.get("title") or ""
        if not same and ft and _words(ft) <= 6:
            point = f"{ft.rstrip(' :.')}: {point}"
        q["bullets"] = [point, *q["bullets"]] if first else [*q["bullets"], point]
        q["notes"] = "\n\n".join(x for x in ((frag.get("notes"), q.get("notes")) if first else (q.get("notes"), frag.get("notes"))) if x)
        q["cite"] = list(dict.fromkeys([*(q.get("cite") or []), *(frag.get("cite") or [])]))[:6]
        q["also"] = [*(q.get("also") or []), frag["src"], *(frag.get("also") or [])]
        if "_over" in frag:
            q["_over"] = {**frag["_over"], **q.get("_over", {})}
        note(q, 3, f"The one-point slide “{ft or point}” was joined to this one")

    for p in slides:
        if pending is not None:
            same = bool(_key(pending.get("title"))) and _key(pending.get("title")) == _key(p.get("title"))
            if room(p) and (same or (in_section and p.get("layout") != "section")):
                join(p, pending, True, same)
            else:
                out.append(pending)
            pending = None
        if p.get("layout") == "section":
            in_section = True
            out.append(p)
            continue
        frag = _fragment(p)
        prev = out[-1] if out else None
        if frag is not None and prev is not None:
            same = bool(_key(p.get("title"))) and _key(p.get("title")) == _key(prev.get("title"))
            if room(prev) and (same or in_section):
                join(prev, p, False, same)
                continue
        if frag is not None:
            pending = p
            continue
        out.append(p)
    if pending is not None:
        out.append(pending)
    return out


# ---------------------------------------------------------------- the deck (plan)
def repair(slides: list[dict], upgrade, cap: int) -> list[dict]:
    """The outline's slides as they will be shown (each keeps "src", its place in the outline): see the module
    docstring. upgrade is app/slides_design.py's (a list that is really a big number, a table, a process)."""
    kept: list[dict] = []
    gone: list[tuple[int, int]] = []  # (how many slides were kept before it, its place in the outline)
    for i, s in enumerate(slides):
        p = fix_empty({**s, "src": i})
        if p is None:
            gone.append((len(kept), i))
            continue
        p = upgrade(p)
        p["src"] = i
        p["notes"] = p.get("notes") or ""  # only what the outline says: no notes is better than filler
        over: dict = {}
        for k in ("bullets", "left", "right"):
            if isinstance(p.get(k), list) and p["layout"] not in ("agenda", "references"):
                p[k], o = _tighten_items(p[k])
                for short, fulls in o.items():
                    over.setdefault(short, []).extend(fulls)
        p["_over"] = over
        kept.append(p)
    for at, src in gone:  # said on the slide beside it, which also lets the editor open the one left out
        if kept:
            q = kept[min(at, len(kept) - 1)]
            q["also"] = [*(q.get("also") or []), src]
            note(q, 0, f"An empty slide {'before' if at < len(kept) else 'after'} this one was left out")
    kept = merge_fragments(kept, cap)
    out: list[dict] = []
    for p in kept:
        over = p.pop("_over", {})
        if p["layout"] == "bullets":
            out.extend(_condense(p, over, cap))
            continue
        if over:
            keys = ("left", "right") if p["layout"] == "two-column" else ("bullets",)
            p["notes"] = _with_notes(p["notes"], _shortened(p, [f for k in keys for f in _fulls(p.get(k), over)]))
        out.extend(_split_table(p) if p["layout"] == "table" else [p])
    return out
