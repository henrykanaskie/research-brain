"""Mimic an old slide deck: a new deck in the old one's style and structure, with new content.

The old deck is one of your templates (app/slides.py: the new deck is made from the file itself, so its masters,
artwork, colours, fonts and boxes come along). This module reads what a template never told the app: the old
deck's SLIDES. All of it is read by code on this computer, never by an AI:

  profile(id)      what the deck is like, kept beside the file as <id>.profile.json and read again when the file
                   changes: each slide's kind (title, outline, section, bullets, two-column, figure, table, chart,
                   gantt, priority, quote, closing, backup), how many words its title and points have, its table's
                   columns and rows; the order of the kinds, whether there is an outline and a closing slide; and of
                   the look, what a template does not carry: the table style, where a picture stands, a title or
                   text box moved off its layout, and a logo or strip pasted on the slides (not on the master).
  note(...)        what the AI is told, after the question: the kinds in order and the usual amount on a slide.
                   Counts and kinds only: no title, text, cell, date, speaker note, file name or layout name of the
                   old deck. Per deck you can also share its slide titles and table headings (off by default); they
                   are then part of the prompt, which passes the privacy check and the send log like any other.
  for a new deck   structure() (an outline or closing slide only when the old deck has one), restyle() (tables in
                   its style), stamps() and stamp() (the pasted logo on the new slides), place() (moved boxes),
                   picture_area() (where its pictures stood), lint() (a slide much fuller than its usual one).

Nothing of the old slides is copied into the new deck: no text, number, picture or chart, only a picture or plain
shape that repeats at the same place on most slides. The file is untrusted input: it has passed the upload's
checks (size, unpacked size, macros left out), nothing it links to outside itself is opened, and what is read is
bounded (slides, shapes, cells, paragraphs).
"""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from statistics import median

from . import applog

VERSION = 3
MAX_SLIDES_READ = 200
MAX_SHAPES = 300
MAX_CELLS = 60          # rows and columns of a table that are looked at
MAX_PARAS = 200
MAX_CONTENT = 20        # a mimicked deck has at most this many content slides
MEDIUM_STYLE_2 = "{5C22544A-7EE6-4342-B048-85BDC9FD1C3A}"  # the table style PowerPoint gives a new table
KINDS = ("title", "outline", "section", "bullets", "two-column", "figure", "table", "chart", "gantt", "priority",
         "quote", "closing", "backup")
# the old deck's kinds as the app's outline says them (app/slides.py)
AS_LAYOUT = {"title": "title", "outline": "agenda", "section": "section", "bullets": "bullets", "two-column": "two-column",
             "figure": "figure", "table": "table", "chart": "figure", "gantt": "timeline", "priority": "table",
             "quote": "quote", "closing": "closing", "backup": "backup"}

A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
P = "{http://schemas.openxmlformats.org/presentationml/2006/main}"

_MONTH = (r"(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sep(?:t(?:ember)?)?|oct(?:ober)?|"
          r"nov(?:ember)?|dec(?:ember)?)\.?")
_UNIT = (
    ("monthly", re.compile(rf"^{_MONTH}(?:[\s,'/-]*\d{{2,4}})?$|^m\s?\d{{1,2}}$|^month\s?\d{{1,2}}$", re.I)),
    ("weekly", re.compile(r"^(?:w|wk|week|cw|kw)\.?\s?\d{1,2}(?:[\s,'/-]*\d{2,4})?$", re.I)),
    ("quarterly", re.compile(r"^(?:q[1-4](?:[\s,'/-]*(?:fy)?\s?\d{2,4})?|(?:fy)?\d{2,4}[\s,'/-]*q[1-4])$", re.I)),
    ("yearly", re.compile(r"^(?:fy\s?)?(?:19|20)\d{2}$", re.I)),
    ("dated", re.compile(r"^\d{1,4}[./-]\d{1,2}(?:[./-]\d{1,4})?$|^\d{1,2}\s+" + _MONTH + r"(?:\s+\d{2,4})?$|^" + _MONTH + r"\s+\d{1,2}(?:,?\s+\d{2,4})?$", re.I)),
)
_PRIORITY = re.compile(r"^(?:high(?:est)?|medium|med|mid|low(?:est)?|critical|urgent|blocker|major|minor|normal|"
                       r"p[0-4]|prio(?:rity)?\s?[0-4]|must|should|could|won'?t)$", re.I)
_OUTLINE = re.compile(r"\b(outline|agenda|contents|overview|roadmap|today)\b", re.I)
_CLOSING = re.compile(r"\b(thanks?|thank you|questions?|q\s*&\s*a|discussion|contact|the end)\b", re.I)
_BACKUP = re.compile(r"^\W*(back-?\s?up|appendix|extra slides?|supplement(?:ary|al)?|additional (?:slides|material))\b", re.I)
_WORD = re.compile(r"[^\W_]+(?:['’-][^\W_]+)*")


def _words(text) -> int:
    return len(_WORD.findall(str(text or "")))


def unit_of(text) -> str | None:
    """Which unit of time a header cell reads as ("monthly", "weekly", "quarterly", "yearly", "dated"), else None."""
    t = " ".join(str(text or "").split())
    if not t or len(t) > 24:
        return None
    for name, rx in _UNIT:
        if rx.match(t):
            return name
    return None


def is_priority(text) -> bool:
    return bool(_PRIORITY.match(" ".join(str(text or "").split())))


# ---------------------------------------------------------------- reading the old deck
def _hex(el, colors: dict) -> str | None:
    """A solid fill's colour as #RRGGBB: its own, or the theme colour it names."""
    if el is None:
        return None
    srgb = el.find(f"{A}srgbClr")
    if srgb is not None and re.fullmatch(r"[0-9A-Fa-f]{6}", srgb.get("val", "")):
        return "#" + srgb.get("val").upper()
    sc = el.find(f"{A}schemeClr")
    if sc is not None:
        v = sc.get("val", "")
        v = {"bg1": "lt1", "bg2": "lt2", "tx1": "dk1", "tx2": "dk2"}.get(v, v)
        c = colors.get(v)
        return c.upper() if c else None
    return None


def _cell_fill(tc, colors: dict) -> str | None:
    pr = tc.find(f"{A}tcPr")
    if pr is None:
        return None
    if pr.find(f"{A}noFill") is not None:
        return ""
    return _hex(pr.find(f"{A}solidFill"), colors)


def _cell_ink(tc, colors: dict) -> str | None:
    for rpr in tc.iter(f"{A}rPr"):
        c = _hex(rpr.find(f"{A}solidFill"), colors)
        if c:
            return c
    return None


def _cell_rule(tc, colors: dict) -> str | None:
    pr = tc.find(f"{A}tcPr")
    ln = pr.find(f"{A}lnB") if pr is not None else None
    return _hex(ln.find(f"{A}solidFill"), colors) if ln is not None else None


def _cell_text(tc) -> str:
    return " ".join("".join(t.text or "" for t in tc.iter(f"{A}t")).split())[:200]


def _table(gf, colors: dict) -> dict | None:
    """A table on an old slide: its size, whether it is a gantt chart or a priority table, and how it is styled."""
    tbl = gf.find(f".//{A}tbl")
    if tbl is None:
        return None
    trs = tbl.findall(f"{A}tr")[:MAX_CELLS]
    grid = [tr.findall(f"{A}tc")[:MAX_CELLS] for tr in trs]
    if not grid or not grid[0]:
        return None
    text = [[_cell_text(tc) for tc in row] for row in grid]
    n_cols = max(len(r) for r in text)
    out = {"cols": n_cols, "rows": max(0, len(text) - 1), "kind": "table",
           "headings": [c for c in text[0] if c][:12], "words": sum(_words(c) for r in text for c in r)}
    # a gantt chart: most of a header row's cells (after the first) read as months, weeks, quarters, years or dates
    for hr in (0, 1):
        if hr >= len(text) or n_cols < 4:
            break
        units = [unit_of(c) for c in text[hr][1:]]
        named = [u for u in units if u]
        if len(named) >= 3 and len(named) >= 0.6 * len([c for c in text[hr][1:] if c]):
            unit = max(set(named), key=named.count)
            out.update(kind="gantt", unit=unit, time_cols=len(named), rows=max(0, len(text) - 1 - hr),
                       headings=[c for c in (text[hr][0],) if c])
            break
    if out["kind"] == "table" and len(text) >= 3:
        for ci in range(n_cols):
            col = [r[ci] for r in text[1:] if ci < len(r) and r[ci]]
            if len(col) >= 2 and sum(1 for c in col if is_priority(c)) >= max(2, 0.6 * len(col)):
                out.update(kind="priority", priority_col=ci)
                break
    # its style, where the cells say it themselves (a fill on the header row, another on every other row)
    head = [_cell_fill(tc, colors) for tc in grid[0]]
    head = [c for c in head if c]
    style: dict = {}
    if head:
        style["head_fill"] = max(set(head), key=head.count)
        ink = next((c for c in (_cell_ink(tc, colors) for tc in grid[0]) if c), None)
        if ink:
            style["head_color"] = ink
    if out["kind"] != "gantt" and len(grid) >= 3:
        bands = []
        for row in grid[1:]:
            fills = [_cell_fill(tc, colors) for tc in row]
            fills = [c for c in fills if c is not None]
            bands.append(max(set(fills), key=fills.count) if fills else None)
        odd, even = [b for b in bands[0::2] if b], [b for b in bands[1::2] if b]
        if odd and even and len(set(odd)) == 1 and len(set(even)) == 1:  # the first row under the header, and the next
            style["row1"], style["row2"] = odd[0], even[0]
            style["banded"] = odd[0] != even[0]
        rule = next((c for c in (_cell_rule(tc, colors) for tc in grid[1]) if c), None)
        if rule:
            style["rule"] = rule
    if "head_fill" not in style and "row1" not in style:
        # no fill of its own: PowerPoint's usual table style ("Medium Style 2, Accent 1": the accent as the header, white
        # words, rows in two tints of it), read from the table's own switches. Other built-in styles keep the app's.
        pr = tbl.find(f"{A}tblPr")
        sid = pr.find(f"{A}tableStyleId") if pr is not None else None
        accent = colors.get("accent1")
        if sid is not None and (sid.text or "").strip().upper() == MEDIUM_STYLE_2 and accent and pr.get("firstRow") in ("1", "true"):
            style = {"head_fill": accent.upper(), "head_color": "#FFFFFF", "builtin": True}
            if out["kind"] != "gantt":
                banded = pr.get("bandRow") in ("1", "true")
                style.update(row1=_mix(accent, "#FFFFFF", 0.4 if banded else 0.2), row2=_mix(accent, "#FFFFFF", 0.2), banded=banded)
    if style:
        out["style"] = style
    return out


def _own_box(el) -> list | None:
    """A shape's own place on the slide (EMU), when the slide gives it one."""
    xf = el.find(f"{P}spPr/{A}xfrm")
    if xf is None:
        xf = el.find(f"{P}xfrm")
    if xf is None:
        return None
    off, ext = xf.find(f"{A}off"), xf.find(f"{A}ext")
    try:
        return [int(off.get("x")), int(off.get("y")), int(ext.get("cx")), int(ext.get("cy"))]
    except (AttributeError, TypeError, ValueError):
        return None


def _ph_type(el) -> str | None:
    ph = el.find(f"{P}nvSpPr/{P}nvPr/{P}ph")
    if ph is None:
        ph = el.find(f"{P}nvPicPr/{P}nvPr/{P}ph")
    if ph is None:
        ph = el.find(f"{P}nvGraphicFramePr/{P}nvPr/{P}ph")
    if ph is None:
        return None
    return ph.get("type") or "obj"


def _paras(el) -> list[tuple[int, str]]:
    out = []
    from itertools import islice
    for p in islice(el.iter(f"{A}p"), MAX_PARAS):
        t = " ".join("".join(x.text or "" for x in p.iter(f"{A}t")).split())
        if not t:
            continue
        pr = p.find(f"{A}pPr")
        try:
            lvl = int(pr.get("lvl") or 0) if pr is not None else 0
        except ValueError:
            lvl = 0
        out.append((lvl, t[:400]))
    return out


def _slide_raw(slide, sw: int, sh: int, colors: dict) -> dict:
    """What one old slide holds, before its kind is decided."""
    tree = slide._element.find(f"{P}cSld/{P}spTree")
    lay = slide.slide_layout
    raw = {"layout_type": lay._element.get("type") or "", "layout_name": (lay.name or "")[:80],
           "layout_part": str(lay.part.partname), "title": "", "sub": "", "bodies": [], "texts": [], "tables": [],
           "charts": 0, "pics": [], "plain": [], "moved": {}, "bars": [], "n_shapes": 0}
    if tree is None:
        return raw
    z = 0
    for el in list(tree)[:MAX_SHAPES]:
        tag = el.tag.split("}")[-1] if isinstance(el.tag, str) else ""
        if tag not in ("sp", "pic", "graphicFrame", "grpSp", "cxnSp"):
            continue
        z += 1
        raw["n_shapes"] += 1
        pt = _ph_type(el)
        box = _own_box(el)
        if tag == "sp":
            paras = _paras(el)
            if pt in ("title", "ctrTitle"):
                raw["title"] = " ".join(t for _l, t in paras)[:300]
                if box:
                    raw["moved"]["title"] = box
            elif pt == "subTitle":
                raw["sub"] = " ".join(t for _l, t in paras)[:300]
            elif pt in ("body", "obj"):
                if paras:
                    raw["bodies"].append({"paras": paras, "x": box[0] if box else None})
                    if box and "body" not in raw["moved"]:
                        raw["moved"]["body"] = box
            elif pt in ("dt", "ftr", "sldNum", "hdr"):
                continue
            elif paras:
                raw["texts"].append({"paras": paras, "box": box})
            elif box and pt is None:
                # a plain shape without words: a strip or a mark when it repeats, a bar of a gantt chart when it is wide
                sp = el.find(f"{P}spPr")
                linked = any(k.endswith("}embed") or k.endswith("}link") or k.endswith("}id") for d in el.iter() for k in d.attrib)
                geom = sp.find(f"{A}prstGeom") if sp is not None else None
                fill = _hex(sp.find(f"{A}solidFill"), colors) if sp is not None else None
                key = hashlib.sha1(f"{geom.get('prst') if geom is not None else ''}|{fill}".encode()).hexdigest()[:16]
                if not linked:
                    raw["plain"].append({"key": key, "box": box, "z": z})
        elif tag == "pic" and box:
            sha = ""
            try:
                blip = el.find(f".//{A}blip")
                rid = next((v for k, v in blip.attrib.items() if k.endswith("}embed")), None) if blip is not None else None
                rel = slide.part.rels.get(rid) if rid else None
                if rel is not None and not rel.is_external:  # a picture linked from outside the file is never fetched
                    sha = hashlib.sha1(rel.target_part.blob).hexdigest()[:16]
            except Exception:
                sha = ""
            raw["pics"].append({"key": sha, "box": box, "z": z, "area": (box[2] * box[3]) / float(sw * sh or 1)})
        elif tag == "graphicFrame":
            t = _table(el, colors)
            if t:
                raw["tables"].append(t)
            elif el.find(f".//{{http://schemas.openxmlformats.org/drawingml/2006/chart}}chart") is not None:
                raw["charts"] += 1
    if not raw["bodies"]:  # a deck written in text boxes, not in its layouts' own: the fullest box is the slide's points
        boxes = [t for t in raw["texts"] if len(t["paras"]) >= 2]
        if boxes:
            big = max(boxes, key=lambda t: len(t["paras"]))
            raw["texts"].remove(big)
            raw["bodies"].append({"paras": big["paras"], "x": big["box"][0] if big["box"] else None})
    return raw


def _spot(box, sw: int, sh: int) -> tuple:
    return tuple(round(v / d, 2) for v, d in zip(box, (sw, sh, sw, sh)))


def _find_stamps(raws: list[dict], sw: int, sh: int) -> list[dict]:
    """Pictures and plain shapes that stand at the same place on 3 or more slides and on half of them: a logo or a
    strip pasted on the slides instead of on the master."""
    n = len(raws)
    seen: dict = {}
    for i, r in enumerate(raws):
        once = set()
        for typ, items in (("pic", r["pics"]), ("shape", r["plain"])):
            for it in items:
                if not it.get("key"):
                    continue
                k = (typ, it["key"], _spot(it["box"], sw, sh))
                if k in once:
                    continue
                once.add(k)
                seen.setdefault(k, []).append((i, it))
    out = []
    for (typ, key, spot), hits in seen.items():
        if len(hits) < 3 or len(hits) * 2 < n:
            continue
        first = hits[0][1]
        out.append({"type": typ, "key": key, "spot": list(spot), "box": first["box"], "on_slides": [i for i, _ in hits],
                    "back": sum(1 for _i, it in hits if it["z"] <= 1) * 2 > len(hits)})
    return out[:6]


def _bar_gantt(raw: dict, sw: int, sh: int, stamp_keys: set) -> dict | None:
    """A gantt chart drawn with shapes: three or more words that read as months, weeks or quarters side by side,
    and two or more bars under them."""
    labels = []
    for t in raw["texts"]:
        if t["box"] and len(t["paras"]) == 1 and unit_of(t["paras"][0][1]):
            labels.append((t["box"], unit_of(t["paras"][0][1])))
    if len(labels) < 3:
        return None
    tops = sorted(b[1] for b, _u in labels)
    mid = tops[len(tops) // 2]
    row = [(b, u) for b, u in labels if abs(b[1] - mid) <= 0.03 * sh]
    if len(row) < 3:
        return None
    # (a strip that repeats on every slide is no bar, nor is a tall panel)
    under = [p["box"] for p in raw["plain"] if p["box"][2] > p["box"][3] and p["box"][1] > mid and p["box"][3] <= 0.15 * sh
             and ("shape", p["key"], _spot(p["box"], sw, sh)) not in stamp_keys]
    if len(under) < 2:
        return None
    units = [u for _b, u in row]
    lines = sorted({round(b[1] / (0.02 * sh)) for b in under})
    return {"kind": "gantt", "unit": max(set(units), key=units.count), "time_cols": len(row), "rows": len(lines), "cols": len(row) + 1,
            "headings": [], "words": 0}


def _kind(raw: dict, i: int, n: int, stamp_keys: set, sw: int, sh: int) -> tuple[str, dict]:
    """(kind, what goes with it) for one old slide."""
    extra: dict = {}
    lt, lname = raw["layout_type"], raw["layout_name"].lower()
    points = [t for b in raw["bodies"] for lvl, t in b["paras"] if lvl == 0]
    pics = [p for p in raw["pics"] if ("pic", p["key"], _spot(p["box"], sw, sh)) not in stamp_keys and p["area"] >= 0.05]
    if i == 0 and (lt in ("title", "titleOnly") or not points):
        return "title", extra
    gantt = next((t for t in raw["tables"] if t["kind"] == "gantt"), None) or _bar_gantt(raw, sw, sh, stamp_keys)
    if gantt:
        return "gantt", {"table": gantt}
    prio = next((t for t in raw["tables"] if t["kind"] == "priority"), None)
    if prio:
        return "priority", {"table": prio}
    if raw["tables"]:
        return "table", {"table": raw["tables"][0]}
    if raw["charts"]:
        return "chart", extra
    if _BACKUP.search(raw["title"]) and not points:
        return "backup", extra
    if pics:
        big = max(pics, key=lambda p: p["area"])
        below = any(t["box"] and t["box"][1] >= big["box"][1] + big["box"][3] - 0.02 * sh
                    and t["box"][1] <= big["box"][1] + big["box"][3] + 0.15 * sh for t in raw["texts"])
        above = any(t["box"] and t["box"][1] + t["box"][3] <= big["box"][1] + 0.02 * sh
                    and t["box"][1] + t["box"][3] >= big["box"][1] - 0.15 * sh for t in raw["texts"])
        return "figure", {"picture": {"box": [round(v, 4) for v in (big["box"][0] / sw, big["box"][1] / sh, big["box"][2] / sw, big["box"][3] / sh)],
                                       "caption": "below" if below else "above" if above else "", "n": len(pics)}}
    if lt == "secHead" or (not points and re.search(r"section|divider|chapter", lname)):
        return "section", extra
    if i == n - 1 and (_CLOSING.search(raw["title"] + " " + raw["sub"]) or sum(_words(t) for t in points) <= 8):
        return "closing", extra
    if i <= 3 and _OUTLINE.search(raw["title"]) and points:
        return "outline", extra
    if points and points[0][:1] in "“\"«" and len(points) <= 2:
        return "quote", extra
    with_text = [b for b in raw["bodies"] if b["paras"]]
    if len(with_text) >= 2 or (lt in ("twoObj", "twoTxTwoObj") and with_text):
        return "two-column", extra
    return "bullets", extra


def _med(vals: list) -> float:
    vals = [v for v in vals if v]
    return round(float(median(vals)), 1) if vals else 0.0


def read(path) -> dict:
    """The profile of the deck at `path` (see the module docstring). Raises when the file can't be read."""
    from pptx import Presentation
    from . import slides as S
    prs = Presentation(str(path))
    sw, sh = int(prs.slide_width or 1), int(prs.slide_height or 1)
    slides = list(prs.slides)[:MAX_SLIDES_READ]
    try:
        colors, _fonts = S._scheme(prs, slides[0].slide_layout.slide_master if slides else None)
    except Exception:
        colors = {}
    raws = []
    for s in slides:
        try:
            raws.append(_slide_raw(s, sw, sh, colors))
        except Exception:  # one slide the reader trips on is a plain slide, not a failed deck
            raws.append({"layout_type": "", "layout_name": "", "layout_part": "", "title": "", "sub": "", "bodies": [], "texts": [],
                         "tables": [], "charts": 0, "pics": [], "plain": [], "moved": {}, "bars": [], "n_shapes": 0})
    n = len(raws)
    stamps = _find_stamps(raws, sw, sh)
    stamp_keys = {(s["type"], s["key"], tuple(s["spot"])) for s in stamps}
    # the talk ends where its backup slides begin: the closing slide is the one before them
    n_talk = next((i for i, r in enumerate(raws) if i and _BACKUP.search(r["title"])), n)
    out_slides, in_backup = [], False
    for i, r in enumerate(raws):
        kind, extra = _kind(r, i, n_talk, stamp_keys, sw, sh)
        points = [t for b in r["bodies"] for lvl, t in b["paras"] if lvl == 0]
        every = [t for b in r["bodies"] for _l, t in b["paras"]] + [t for x in r["texts"] for _l, t in x["paras"]]
        s = {"kind": kind, "title_words": _words(r["title"]), "points": len(points),
             "point_words": _med([_words(t) for t in points]),
             "words": _words(r["title"]) + _words(r["sub"]) + sum(_words(t) for t in every) + sum(t.get("words", 0) for t in r["tables"]),
             "title": r["title"][:200]}
        if in_backup:
            s["backup"] = True
        if kind == "backup":
            in_backup = True
        if "table" in extra:
            t = extra["table"]
            s["table"] = {k: t[k] for k in ("cols", "rows", "unit", "time_cols", "priority_col") if k in t}
            s["headings"] = t.get("headings") or []
            if t.get("style"):
                s["table_style"] = t["style"]
        if "picture" in extra:
            s["picture"] = extra["picture"]
        out_slides.append(s)
    # the deck
    talk = [s for s in out_slides if not s.get("backup") and s["kind"] != "backup"]
    content = [s for s in talk if s["kind"] in ("bullets", "two-column")]
    per_section, run, started = [], 0, False
    for s in talk:
        if s["kind"] == "section":
            if started:
                per_section.append(run)
            started, run = True, 0
        elif started and s["kind"] not in ("closing",):
            run += 1
    if started:
        per_section.append(run)
    deck = {"n": n, "talk": len(talk), "order": [s["kind"] for s in out_slides if not s.get("backup")],
            "outline": any(s["kind"] == "outline" for s in talk), "closing": bool(talk) and talk[-1]["kind"] == "closing",
            "backup": sum(1 for s in out_slides if s.get("backup")), "sections": sum(1 for s in talk if s["kind"] == "section"),
            "per_section": _med(per_section),
            "title_words": _med([s["title_words"] for s in talk if s["kind"] not in ("title", "closing")]),
            "points": _med([s["points"] for s in content]), "point_words": _med([s["point_words"] for s in content]),
            "words": _med([s["words"] for s in content])}
    # the look a template does not carry
    look: dict = {}
    styles = [s["table_style"] for s in out_slides if s.get("table_style") and s["kind"] != "gantt"] or \
             [s["table_style"] for s in out_slides if s.get("table_style")]
    if styles:
        full = [st for st in styles if "row1" in st and not st.get("builtin")] or [st for st in styles if "row1" in st] or styles
        look["table"] = full[0]
    pics = [s["picture"] for s in out_slides if s.get("picture")]
    if pics:
        look["picture"] = {"box": [round(float(median([p["box"][k] for p in pics])), 4) for k in range(4)],
                           "caption": max({p["caption"] for p in pics}, key=[p["caption"] for p in pics].count)}
    moved: dict = {}
    by_layout: dict = {}
    for r in raws:
        by_layout.setdefault(r["layout_part"], []).append(r)
    for part, rs in by_layout.items():
        if not part or len(rs) < 2:
            continue
        for which in ("title", "body"):
            spots = [tuple(r["moved"][which]) for r in rs if which in r["moved"]]
            if not spots:
                continue
            best = max(set(spots), key=spots.count)
            near = [s for s in spots if all(abs(a - b) <= 0.01 * d for a, b, d in zip(s, best, (sw, sh, sw, sh)))]
            if len(near) >= 2 and len(near) * 2 >= len(rs):
                moved.setdefault(part, {})[which] = list(best)
    if moved:
        look["moved"] = moved
    if stamps:
        groups = {"title": [i for i, s in enumerate(out_slides) if s["kind"] == "title"],
                  "section": [i for i, s in enumerate(out_slides) if s["kind"] in ("section", "backup")],
                  "closing": [i for i, s in enumerate(out_slides) if s["kind"] == "closing"],
                  "content": [i for i, s in enumerate(out_slides) if s["kind"] not in ("title", "section", "backup", "closing")]}
        keep = []
        for st in stamps:
            on = set(st.pop("on_slides"))
            share = len(on) / float(n or 1)
            st["on"] = {g: (len(on & set(idx)) * 2 >= len(idx) if idx else share >= 0.8) for g, idx in groups.items()}
            keep.append(st)
        look["stamps"] = keep
    return {"version": VERSION, "slides": out_slides, "deck": deck, "look": look, "size": [sw, sh]}


# ---------------------------------------------------------------- kept beside the file
def _file(tid: str) -> Path | None:
    from . import slides as S
    return S._path(tid)


def profile_path(tid: str) -> Path:
    from . import slides as S
    return S.templates_dir() / f"{tid}.profile.json"


def profile(tid: str) -> dict | None:
    """The deck's profile, read from the file when there is none yet or the file has changed. None for a deck that
    isn't there or can't be read."""
    p = _file(tid)
    if p is None:
        return None
    st = p.stat()
    stamp = [int(st.st_size), int(st.st_mtime_ns)]
    key = (str(p), *stamp)
    if key in _seen:  # a deck is planned and drawn many times while it is on the page
        return _seen[key]
    pp = profile_path(tid)
    try:
        got = json.loads(pp.read_text(encoding="utf-8"))
        if isinstance(got, dict) and got.get("version") == VERSION and got.get("file") == stamp:
            _remember(key, got)
            return got
    except (OSError, ValueError):
        pass
    try:
        got = read(p)
    except Exception as e:  # noqa: BLE001 (a deck that can't be profiled is still a template)
        print(f"[research_brain] slides: the old deck could not be read for its structure: {applog.why(e)}")
        return None
    got["file"] = stamp
    try:
        from . import paths
        paths.write_json_atomic(pp, got)
    except Exception:
        pass
    _remember(key, got)
    return got


_seen: dict = {}


def _remember(key: tuple, got: dict) -> None:
    if len(_seen) >= 16:
        _seen.clear()
    _seen[key] = got


def forget(tid: str) -> None:
    """The deck was removed: its profile and its sharing choice go with it."""
    try:
        profile_path(tid).unlink()
    except OSError:
        pass
    d = _choices()
    if d.pop(tid, None) is not None:
        _save_choices(d)


def _choices() -> dict:
    from . import slides as S, fsio
    try:
        d = json.loads(fsio.read_text(S.templates_dir() / "mimic.json"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _save_choices(d: dict) -> None:
    from . import slides as S, paths
    paths.write_json_atomic(S.templates_dir() / "mimic.json", d)


def shares_titles(tid: str) -> bool:
    """Whether you chose to also share this deck's slide titles and table headings with the AI (off by default)."""
    return bool((_choices().get(tid) or {}).get("share"))


def set_share(tid: str, on: bool) -> bool:
    if _file(tid) is None:
        raise KeyError(tid)
    d = _choices()
    d[tid] = {**(d.get(tid) or {}), "share": bool(on)}
    _save_choices(d)
    return bool(on)


def summary(tid: str) -> dict | None:
    """What the page shows of a deck to mimic: counts only, and the sharing choice."""
    prof = profile(tid)
    if prof is None:
        return None
    d = prof["deck"]
    kinds: dict = {}
    for k in d["order"]:
        kinds[k] = kinds.get(k, 0) + 1
    return {"id": tid, "slides": d["n"], "kinds": kinds, "order": d["order"][:60], "outline": d["outline"], "closing": d["closing"],
            "backup": d["backup"], "logo": bool(prof["look"].get("stamps")), "table_style": bool(prof["look"].get("table")),
            "share": shares_titles(tid)}


# ---------------------------------------------------------------- what the AI is told
_SAY = {"title": "title", "outline": "outline", "section": "section", "bullets": "points", "two-column": "two columns",
        "figure": "figure", "table": "table", "chart": "chart", "gantt": "gantt chart", "priority": "priority table",
        "quote": "quote", "closing": "closing", "backup": "backup divider"}
_UNIT_SAY = {"monthly": "monthly", "weekly": "weekly", "quarterly": "quarterly", "yearly": "yearly", "dated": "dated"}
_ASKED_RE = re.compile(r"\b(\d{1,2}|five|six|seven|eight|nine|ten|eleven|twelve|fifteen|twenty)[\s-]*(?:slides?|slide deck|-slide)\b", re.I)


def _plural(n, word: str) -> str:
    n = int(round(n))
    return f"{n} {word}" if n == 1 else f"{n} {word}s"


def _say_slide(s: dict) -> str:
    k, t = s["kind"], s.get("table") or {}
    if k == "gantt":
        cols = f"{_plural(t.get('time_cols', 0), 'column')} of {_UNIT_SAY.get(t.get('unit'), 'dated')} steps" if t.get("time_cols") else ""
        inner = ", ".join(x for x in (_plural(t.get("rows", 0), "row") if t.get("rows") else "", cols) if x)
        return f"gantt chart ({inner})" if inner else "gantt chart"
    if k in ("priority", "table") and t:
        return f"{_SAY[k]} ({_plural(t.get('cols', 0), 'column')}, {_plural(t.get('rows', 0), 'row')})"
    if k in ("bullets", "outline") and s.get("points"):
        return f"{_SAY[k]} ({_plural(s['points'], 'point')})"
    if k == "figure" and (s.get("picture") or {}).get("caption"):
        return "figure with a caption"
    return _SAY.get(k, k)


def kept_order(prof: dict) -> tuple[list[dict], bool]:
    """(the old deck's slides to follow, whether it was cut): the talk without its backup slides, at most
    MAX_CONTENT content slides (the closing slide stays)."""
    talk = [s for s in prof["slides"] if not s.get("backup") and s["kind"] != "backup"]
    out, content = [], 0
    for s in talk:
        is_content = s["kind"] not in ("title", "outline", "section", "closing")
        if is_content and content >= MAX_CONTENT:
            continue
        content += 1 if is_content else 0
        out.append(s)
    return out, len(out) < len(talk)


HOW = ('How to write these kinds in the ```slides block: a gantt chart is a "timeline" slide whose events each have a '
       '"title", a "date" (the start), an "end" and, for bars that share a line, the same "row", with "today": true; '
       'a priority table is a "table" slide with a column named Priority that holds High, Medium or Low; an outline is '
       '"agenda"; a chart or figure slide only with a figure you have, else a slide of points.')


def note(prof: dict, tier: str = "rich", share: bool = False, question: str = "") -> str:
    """The note that goes after the question (see the module docstring). Built from kinds and counts alone; with
    `share` (your choice for this deck) the old slide titles and table headings follow, as wording examples."""
    slides, cut = kept_order(prof)
    if not slides:
        return ""
    if tier == "lite":  # a small local model: the order of kinds, in the words its outline uses
        order = ", ".join(AS_LAYOUT.get(s["kind"], "bullets") for s in slides[:24])
        return ("\n\n(Note from the app: the user gave an old slide deck to mimic. Write the ```slides block with these "
                f"layouts in this order: {order}. Fill them from this conversation.)")
    d = prof["deck"]
    listed = "; ".join(f"{i + 1} {_say_slide(s)}" for i, s in enumerate(slides[:30]))
    usual = []
    if d.get("title_words"):
        usual.append(f"a title of about {_plural(d['title_words'], 'word')}")
    if d.get("points"):
        usual.append(f"{_plural(d['points'], 'point')}" + (f" of about {_plural(d['point_words'], 'word')} each" if d.get("point_words") else ""))
    asked = bool(_ASKED_RE.search(question or ""))
    length = "" if asked else f" Write about {_plural(len(slides), 'slide')}" + (f" (the old deck is longer; at most {MAX_CONTENT} content slides)." if cut else ".")
    text = ("\n\n(Note from the app: the user gave an old slide deck to mimic. The app keeps its look (colours, fonts, "
            "logo, table style); you match its structure. Its slides, in order: " + listed + ("; and so on" if len(slides) > 30 else "") + "."
            + (" A usual slide there has " + " and ".join(usual) + "." if usual else "") + length
            + " Keep this order and these kinds of slide and fill them from this conversation and the library, never "
              "with placeholder text; what the user asks for wins over this list. " + HOW)
    if share:
        titles = "; ".join(f'{i + 1} "{s["title"][:80]}"' for i, s in enumerate(slides[:30]) if s.get("title"))
        heads = "; ".join(f'{i + 1}: {" | ".join(h[:40] for h in s["headings"][:10])}' for i, s in enumerate(slides[:30]) if s.get("headings"))
        if titles:
            text += " The old deck's slide titles, as examples of its wording only (write new ones): " + titles + "."
        if heads:
            text += " Its table headings: " + heads + "."
    return text + ")"


# ---------------------------------------------------------------- which deck a question means
# said outright ("mimic", "in the style of"); or everyday words ("like my", "match", "based on") in a question about slides
_MIMIC_WORDS = re.compile(r"\b(mimic(?:k?ing)?|imitat(?:e|ing)|in the (?:same )?style of|(?:same|similar) (?:style|look|format|structure|layout) "
                          r"(?:as|to)|styled? (?:like|after)|model(?:l?ed)? (?:on|after))\b", re.I)
_LIKE_WORDS = re.compile(r"\b(looks? like|match(?:es|ing)?|based on|just like|like (?:my|the|our)|follow(?:s|ing)?)\b", re.I)
_DECK_WORDS = re.compile(r"\b(slides?|decks?|presentations?|powerpoint|pptx|templates?)\b", re.I)


def _norm(text: str) -> str:
    return " ".join(_WORD.findall(str(text or "").lower()))


def named(question: str) -> str:
    """The id of the deck a question asks to mimic by its name ("mimic my Q3 review deck"), else "". The name is
    matched in code against your own decks' names; the longest match wins."""
    q = str(question or "")
    if len(q) > 2000 or not (_MIMIC_WORDS.search(q) or (_LIKE_WORDS.search(q) and _DECK_WORDS.search(q))):
        return ""
    from . import slides as S
    nq = f" {_norm(q)} "
    best, best_len = "", 0
    for t in S.list_templates()["templates"]:
        name = _norm(t["name"])
        if len(name) >= 3 and f" {name} " in nq and len(name) > best_len:
            best, best_len = t["id"], len(name)
    return best


def route(question: str, make: str, mimic: str, extra: dict, tier: str = "rich") -> tuple[str, str]:
    """For a chat turn: (the format to make, the note for the AI). A deck given in the composer (`mimic`, its id)
    or named in the question counts as picking Slides. extra["_mimic"] tells the answer which deck its slides
    mimic; extra["mimic"] tells the page."""
    tid = mimic if (mimic and _file(mimic) is not None) else ""
    if not tid and (make in ("", "slides")):
        tid = named(question)
    if not tid:
        return make, ""
    prof = profile(tid)
    if prof is None:
        return make, ""
    from . import slides as S
    extra["_mimic"] = tid
    share = shares_titles(tid)
    extra["mimic"] = {"id": tid, "name": S._names().get(tid) or tid, "shared_titles": share}
    return "slides", note(prof, tier, share, question)


def annotate(text: str, tid: str) -> str:
    """An answer's ```slides blocks made in the old deck's look and marked as mimicking it: "template" and "mimic"
    on the outline (the deck then draws from the old file and fits its structure wherever it is shown or saved)."""
    if not tid or "```slides" not in (text or "") or _file(tid) is None:
        return text
    from . import slides as S

    def fix(m):
        try:
            data = S._loads(m.group(2))
        except Exception:
            return m.group(0)
        if isinstance(data, list):
            data = {"slides": data}
        if not isinstance(data, dict):
            return m.group(0)
        data = {**data, "template": tid, "mimic": tid}
        return m.group(1) + json.dumps(data, ensure_ascii=False, indent=2) + m.group(3)
    return re.sub(r"(```slides[^\n]*\n)([\s\S]*?)(\n?```)", fix, text)


# ---------------------------------------------------------------- fitting a new deck to the old one
def for_outline(outline: dict | None) -> dict | None:
    """The profile of the deck this outline mimics, else None."""
    tid = (outline or {}).get("mimic")
    if not isinstance(tid, str) or not tid:
        return None
    try:
        return profile(tid)
    except Exception:
        return None


def structure(outline: dict | None) -> dict | None:
    """{"outline", "closing"}: whether the old deck has an outline slide and a closing slide. The new deck gets one
    only when the old one has it (app/slides_design.py plan)."""
    prof = for_outline(outline)
    if prof is None:
        return None
    return {"outline": bool(prof["deck"].get("outline")), "closing": bool(prof["deck"].get("closing"))}


def same_kind(outline: dict | None, upgrade):
    """For a deck that mimics an old one: a slide of points becomes another kind (two columns, a table) only when the
    old deck has slides of that kind; a big number or a row of steps is no part of the old deck's look."""
    prof = for_outline(outline)
    if prof is None:
        return upgrade
    has = {s.get("kind") for s in prof.get("slides") or []}
    ok = {k for k, old in (("two-column", ("two-column",)), ("table", ("table", "priority"))) if has & set(old)}

    def up(s: dict) -> dict:
        got = upgrade(s)
        return got if got.get("layout") == s.get("layout") or got.get("layout") in ok else s
    return up


def lint(planned: list[dict], outline: dict | None) -> None:
    """A slide with much more on it than the old deck's slides hold is flagged (never cut): its score says so."""
    prof = for_outline(outline)
    usual = float((prof or {}).get("deck", {}).get("words") or 0)
    if usual < 8:
        return
    from . import slides_lint as L
    for p in planned:
        if p.get("layout") not in ("bullets", "two-column"):
            continue
        words = sum(L._words(t) for t in L._all_text(p))
        if words > 1.5 * usual:
            L.note(p, 8, f"more words than a slide of the old deck usually has ({words} against about {int(round(usual))})")


def restyle(prims: list[dict] | None, prof: dict | None) -> None:
    """Tables the app draws take the old deck's table style: its header fill and text colour, its banding, its rules."""
    st = ((prof or {}).get("look") or {}).get("table")
    if not st or not prims:
        return
    for p in prims:
        if not isinstance(p, dict) or p.get("type") != "table":
            continue
        if st.get("head_fill"):
            p["head_fill"] = st["head_fill"]
            p["head_color"] = st.get("head_color") or _on(st["head_fill"])
        if st.get("row1"):  # the table's rows count from its header (0): the first row under it is odd
            p["base"], p["stripe"] = st["row1"], st.get("row2") or st["row1"]
            p["ink"] = _on(st["row1"])
            if p.get("emph_fill"):
                p["emph_fill"] = _mix(st.get("head_fill") or p["head_fill"], st["row1"], 0.3)
        if st.get("rule"):
            p["rule"] = st["rule"]


def _lum(hexc: str) -> float:
    try:
        r, g, b = (int(hexc[i:i + 2], 16) / 255.0 for i in (1, 3, 5))
    except (ValueError, TypeError, IndexError):
        return 1.0
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def _on(fill: str) -> str:
    return "#FFFFFF" if _lum(fill) < 0.55 else "#1A1A1A"


def _mix(a: str, b: str, f: float) -> str:
    try:
        x, y = (tuple(int(c[i:i + 2], 16) for i in (1, 3, 5)) for c in (a, b))
    except (ValueError, TypeError):
        return b
    return "#" + "".join(f"{round(p * f + q * (1 - f)):02X}" for p, q in zip(x, y))


def stamps(prs, prof: dict | None) -> list[dict]:
    """The pasted logo or strip of the old deck, taken from its slides before they are left out: each as what
    stamp() puts on a new slide. A picture comes with its own bytes; a plain shape as a copy of itself (it has no
    words and points at nothing outside itself)."""
    want = ((prof or {}).get("look") or {}).get("stamps") or []
    if not want:
        return []
    import copy
    sw, sh = int(prs.slide_width or 1), int(prs.slide_height or 1)
    out = []
    for st in want:
        got = None
        for slide in list(prs.slides)[:MAX_SLIDES_READ]:
            tree = slide._element.find(f"{P}cSld/{P}spTree")
            for el in list(tree)[:MAX_SHAPES] if tree is not None else []:
                tag = el.tag.split("}")[-1] if isinstance(el.tag, str) else ""
                box = _own_box(el)
                if not box or list(_spot(box, sw, sh)) != list(st["spot"]):
                    continue
                if st["type"] == "pic" and tag == "pic":
                    try:
                        blip = el.find(f".//{A}blip")
                        rid = next((v for k, v in blip.attrib.items() if k.endswith("}embed")), None)
                        rel = slide.part.rels.get(rid)
                        blob = rel.target_part.blob if rel is not None and not rel.is_external else None
                    except Exception:
                        blob = None
                    if blob and hashlib.sha1(blob).hexdigest()[:16] == st["key"]:
                        got = {"type": "pic", "blob": blob, "box": box}
                elif st["type"] == "shape" and tag == "sp" and _ph_type(el) is None and not _paras(el):
                    if not any(k.endswith("}embed") or k.endswith("}link") or k.endswith("}id") for d in el.iter() for k in d.attrib):
                        got = {"type": "shape", "el": copy.deepcopy(el), "box": box}
                if got:
                    break
            if got:
                break
        if got:
            out.append({**got, "back": bool(st.get("back")), "on": st.get("on") or {}})
    return out


def stamp(slide, taken: list[dict], kind: str) -> None:
    """The old deck's pasted logo or strip on one new slide, where the old deck's slides of that kind had it."""
    if not taken:
        return
    import copy
    import io
    from pptx.util import Emu
    group = kind if kind in ("title", "section", "closing") else "section" if kind == "backup" else "content"
    tree = slide.shapes._spTree
    for st in taken:
        if not st["on"].get(group, True):
            continue
        try:
            if st["type"] == "pic":
                x, y, w, h = st["box"]
                shp = slide.shapes.add_picture(io.BytesIO(st["blob"]), Emu(x), Emu(y), Emu(w), Emu(h))
                el = shp._element
                try:
                    shp.name = "Logo"
                except Exception:
                    pass
            else:
                el = copy.deepcopy(st["el"])
                tree.append(el)
                for c in el.iter(f"{P}cNvPr"):
                    c.set("id", str(max((int(s.shape_id) for s in slide.shapes), default=1) + 1))
                    c.set("name", "Strip")
                    for k in ("descr", "title"):
                        if k in c.attrib:
                            del c.attrib[k]
            if st["back"]:  # behind the slide's own words, as it was
                tree.remove(el)
                tree.insert(2, el)
        except Exception as e:  # noqa: BLE001 (a deck without its logo rather than no deck)
            print(f"[research_brain] slides: the old deck's logo was not put on a slide: {applog.why(e)}")


def place(prof: dict | None, layout, title_ph, bodies: list) -> None:
    """A title or text box the old deck moved off its layout stands where the old deck had it."""
    moved = (((prof or {}).get("look") or {}).get("moved") or {}).get(str(layout.part.partname))
    if not moved:
        return
    from pptx.util import Emu
    for which, ph in (("title", title_ph), ("body", bodies[0] if len(bodies) == 1 else None)):
        box = moved.get(which)
        if box and ph is not None:
            try:
                ph.left, ph.top, ph.width, ph.height = (Emu(int(v)) for v in box)
            except Exception:
                pass


def picture_area(prof: dict | None, sw: int, sh: int, caption: bool) -> tuple | None:
    """Where a figure goes on a slide of the new deck: the box the old deck's pictures stood in (with room for the
    caption under it), in EMU."""
    pic = ((prof or {}).get("look") or {}).get("picture")
    if not pic:
        return None
    x, y, w, h = pic["box"]
    if w < 0.15 or h < 0.15:
        return None
    cap = 0.06 if caption else 0.0
    return int(x * sw), int(y * sh), int(w * sw), int(min(h + cap, 0.98 - y) * sh)
