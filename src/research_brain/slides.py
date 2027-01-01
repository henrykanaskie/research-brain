"""Slides from your own PowerPoint template, made by any AI agent and filled in by the app.

The AI writes a ```slides block: a short JSON outline (a title, then slides of a few kinds: title, section,
bullets, two-column, figure, quote, closing), each with a title, short bullets, speaker notes and an optional
citation. The app does the rest, the same for every AI agent and on every computer (python-pptx, no Office):

  normalize(src)        reads the outline leniently (synonyms, a bare list, bullets as text) and says plainly
                        what is wrong when it can't, so the automatic repair (POST /api/blocks/repair) can fix it
  theme(template)       what the page needs to preview slides in the template's look: slide size, theme colours
                        and fonts, background colour or picture, logos on the master, and where each kind of
                        slide puts its title, text and picture (read from the template's own layouts)
  export(outline, ...)  a .pptx made from the template file itself (template_deck): its sample slides are left
                        out, each slide is added from one of its own layouts (of the master its samples use) and
                        fills their placeholders, so masters, artwork, theme, fonts and embedded fonts come along
                        untouched; its date, footer and slide-number placeholders are put on each slide as its
                        sample slides (or its Header and Footer settings) show them, the number a slidenum field;
                        text keeps the template's sizes and is shrunk only by PowerPoint's own autofit steps; your
                        Text settings (app/slidetype.py) go on top; speaker notes go in the notes, a citation in a
                        small line above the footer and in the notes, figures in picture placeholders, never cropped
  preview(outline, ...) on a template, the same deck read back slide by slide (app/slides_ooxml.py): what
                        PowerPoint shows, drawn by the page from primitives (static/slides.js drawFromFile)

Templates (.pptx, .potx, .pptm, .potm, .ppsx, .thmx: kept as .pptx) live in the app's data folder (app/paths.py user_data_dir()/slides/templates), several at
once, one of them the default; without one, a clean built-in 16:9 template is used.

Endpoints (installed by app/server.py):
  GET    /api/slides/templates               {templates: [{id, name, size, layouts}], default}
  POST   /api/slides/templates               multipart file (.pptx) -> the template
  PUT    /api/slides/templates/default       {id} ("" = the built-in one)
  DELETE /api/slides/templates/{id}
  POST   /api/slides/preview                 {src, template?} -> {outline, theme, warnings} (400 with what's wrong)
  POST   /api/slides/export                  {outline | src, template?, figures?: {n: data URL}} -> {url, name,
                                             font_note}: a built-in theme's deck carries the app's fonts inside it
                                             (app/slides_fonts.py embed); font_note is "" unless a font the deck
                                             uses is not in the file, and then says which; link_note says what the
                                             template links to that was left out (app/slides_links.py)
  POST   /api/slides/pdf                     {outline | src, template?, figures?: {n: {svg | png, bg}}, count,
                                             aspects, handout?: {per, notes, paper}, locale?} -> {url, name, note}:
                                             the deck as a PDF, one slide per page, or a handout of it
                                             (app/slides_pdf.py); {need: [n]} when a figure's SVG can't be drawn
                                             as vectors and its picture is wanted instead
  POST   /api/slides/revise                  {outline | src, instruction} -> {src}: the AI agent revises them
  GET    /api/slides/style                   your style: {style, fonts, logo}
  PUT    /api/slides/style                   {accent?, accent2?, head?, body?, footer?, default?}
  POST   /api/slides/style/logo              multipart image (PNG or JPEG) -> the style; DELETE removes it
  GET    /api/slides/style/logo              the logo (PNG)
  POST   /api/slides/open                    {outline | src, template?, figures?} -> the deck saved to your Downloads
                                             and opened in PowerPoint itself (never the default app, often Keynote
                                             on a Mac); {opened: false} without PowerPoint: the page presents the
                                             slides in the browser instead, drawn the same way as the file

The look of a deck: a built-in theme ("@lab", "@conference", "@minimal", "@paper"), the same theme in your style
("@lab+you": your accent colours, fonts, logo and footer line on top of it), or one of your templates. With none
picked the app chooses (slides_design.theme_for), in your style when you asked for it on new decks. The preview
returns a gallery: every look's title slide for this deck, drawn the same way as the slides.
Nothing here sends anything to an AI except /revise, which goes through the usual privacy check.
"""
from __future__ import annotations

import base64
import io
import json
import math
import re
import secrets
import sys
import threading
import time
from pathlib import Path

from fastapi import APIRouter, File, HTTPException, Response, UploadFile
from pydantic import BaseModel

from . import applog, fsio, paths, versions

router = APIRouter()

KINDS = ("title", "section", "bullets", "two-column", "figure", "quote", "closing")
# kinds the app draws itself (app/slides_design.py), on every theme and on top of an uploaded template's layouts
NEW_KINDS = ("stat", "table", "process", "image", "agenda", "references", "timeline", "matrix", "backup")
ALL_KINDS = KINDS + NEW_KINDS
SYNONYMS = {
    "title": "title", "title-slide": "title", "cover": "title", "titleslide": "title",
    "section": "section", "section-header": "section", "divider": "section", "header": "section",
    "bullets": "bullets", "bullet": "bullets", "content": "bullets", "text": "bullets", "list": "bullets",
    "title-and-content": "bullets", "points": "bullets",
    "two-column": "two-column", "two-columns": "two-column", "columns": "two-column", "comparison": "two-column",
    "twocolumn": "two-column", "2-column": "two-column", "2col": "two-column", "two-content": "two-column",
    "figure": "figure", "image": "figure", "picture": "figure", "image-or-figure": "figure", "chart": "figure",
    "diagram": "figure", "graph": "figure", "figure-full": "figure", "full-slide-figure": "figure", "figure-only": "figure",
    "figure-takeaway": "figure", "figure-and-takeaway": "figure", "assertion-evidence": "figure",
    "assertion-and-evidence": "figure", "figure-points": "figure", "figure-and-points": "figure",
    "quote": "quote", "quotation": "quote",
    "closing": "closing", "end": "closing", "thanks": "closing", "thank-you": "closing", "questions": "closing",
    "final": "closing",
    "stat": "stat", "big-number": "stat", "number": "stat", "statistic": "stat", "key-number": "stat", "metric": "stat",
    "kpi": "stat", "big-stat": "stat", "highlight": "stat",
    "table": "table", "comparison-table": "table", "grid": "table",
    "process": "process", "steps": "process", "pipeline": "process", "workflow": "process",
    "roadmap": "process", "flow": "process",
    # events with dates, to scale along an axis (without dates it is a process: normalize)
    "timeline": "timeline", "dated-timeline": "timeline", "milestones": "timeline", "schedule": "timeline", "gantt": "timeline",
    # options against criteria, with ticks and crosses (a grid of numbers is a table: normalize)
    "matrix": "matrix", "comparison-matrix": "matrix", "decision-matrix": "matrix", "options-matrix": "matrix",
    "feature-matrix": "matrix", "trade-study": "matrix", "trade-off-matrix": "matrix", "tradeoff-matrix": "matrix",
    # the divider before the backup slides: every slide after it is one
    "backup": "backup", "backup-slides": "backup", "backup-section": "backup", "backup-divider": "backup", "appendix": "backup",
    "extras": "backup", "spare-slides": "backup",
    "full-image": "image", "image-full": "image", "full-bleed": "image", "fullscreen": "image", "full-figure": "image",
    "hero-image": "image", "photo": "image",
    "agenda": "agenda", "contents": "agenda", "overview": "agenda", "outline": "agenda", "toc": "agenda",
    "references": "references", "bibliography": "references", "sources": "references", "citations": "references",
    "further-reading": "references",
}
# how a figure slide may be arranged ("figure_layout", or said as the layout's name)
FIGURE_LAYOUT_NAMES = {
    "full": "full", "figure-full": "full", "full-slide": "full", "full-slide-figure": "full", "figure-only": "full",
    "takeaway": "takeaway", "figure-takeaway": "takeaway", "70-30": "takeaway", "70/30": "takeaway", "split": "takeaway",
    "figure-and-takeaway": "takeaway",
    "assertion": "assertion", "assertion-evidence": "assertion", "assertion-and-evidence": "assertion", "evidence": "assertion",
    "claim": "assertion",
    "callouts": "callouts", "points": "callouts", "figure-points": "callouts", "figure-and-points": "callouts",
}
MAX_SLIDES = 60
MAX_BULLETS = 12
MAX_COLUMNS = 8
MAX_TEXT = 600
MAX_TEMPLATE = 60 * 1024 * 1024
MAX_FIGURE = 8 * 1024 * 1024
EMU_PER_INCH = 914400


class OutlineError(ValueError):
    """The outline can't be read; the message says why, plainly (shown, and given to the AI to fix it)."""


# ---------------------------------------------------------------- reading an outline
def _strip_fence(src: str) -> str:
    s = (src or "").strip()
    m = re.match(r"^```[^\n]*\n(.*?)\n?```\s*$", s, re.S)
    return m.group(1).strip() if m else s


def _loads(text: str):
    try:
        return json.loads(text)
    except json.JSONDecodeError as e:
        # the usual small-model slips: trailing commas, smart quotes
        fixed = re.sub(r",\s*([}\]])", r"\1", text).replace("“", '"').replace("”", '"')
        try:
            return json.loads(fixed)
        except json.JSONDecodeError:
            raise OutlineError(f"the outline isn't valid JSON ({e.msg} at line {e.lineno}, column {e.colno})")


# Template placeholders a model leaves in ("[Authors]", "Your Name, Conference name, Date", "Presenter"): a deck never
# shows them. Bracketed ones are dropped wherever they are; the generic words only when they make up the whole line or
# a comma-separated part of it (a real subtitle that mentions a date keeps it).
_PH_WORDS = (r"your name|presenter(?: name)?|author(?:s|\(s\))?(?: names?)?|name|affiliation|institution|university|"
             r"department|lab(?:oratory)? name|conference(?: name)?|venue|event|date|location|email|title|subtitle|"
             r"speaker|group name|organi[sz]ation|year|month")
_PH_BRACKET = re.compile(r"[\[<{]\s*(?:" + _PH_WORDS + r")(?:\s*[,/&]\s*(?:" + _PH_WORDS + r"))*\s*[\]>}]", re.I)
_PH_PART = re.compile(r"^\s*(?:" + _PH_WORDS + r")\s*$", re.I)


def _no_placeholders(t: str) -> str:
    """t without template placeholders ("" when that is all it was)."""
    if not t:
        return t
    t = _PH_BRACKET.sub("", t)
    lines = []
    for line in str(t).split("\n"):
        parts = [x for x in re.split(r"(?<!\s)\s*[,|\u00b7\u2022]\s*|[,|\u00b7\u2022]\s*", line) if x.strip()]  # from a run's start: linear
        keep = [x for x in parts if not _PH_PART.match(x)]
        if parts and not keep:
            continue
        lines.append(line if len(keep) == len(parts) else ", ".join(keep))
    return re.sub(r"[ \t]{2,}", " ", "\n".join(lines)).strip(" ,;\n")


def _clip(s: str, cap: int) -> str:
    """s in at most cap characters: cut after a whole word and ended with an ellipsis, so a long text never stops in
    the middle of a word without saying so."""
    if len(s) <= cap:
        return s
    cut = s[:max(1, cap - 1)]
    at = cut.rfind(" ")
    if at >= cap * 0.6 and not s[len(cut)].isspace():  # a word was split: back to the space before it
        cut = cut[:at]
    return cut.rstrip(" ,;:([{-/") + "…"


_math_seen = threading.local()  # normalize(): the LaTeX of the slide being read that could not be set as maths


def _text(v, cap: int = MAX_TEXT, lines: bool = False, math: str = "line") -> str:
    """v as text of at most cap characters, on one line; with lines, its line breaks are kept (a subtitle's
    "names / venue / date" stay on their own lines) and a list is one line per item.

    Its LaTeX maths stays, in one form (app/slides_math.py canonical): "$...$" in the line, and with math="display"
    "$$...$$" for an equation on a line of its own; the file sets it as PowerPoint's own maths and the preview draws
    it. math="plain": readable Unicode instead ("$\\sigma_j \\approx 10^{-17}$" reads "σⱼ ≈ 10⁻¹⁷", app/texplain.py),
    for speaker notes and names, which are plain text. LaTeX the app cannot set is plain characters too."""
    if v is None:
        return ""
    if lines:
        parts = v if isinstance(v, (list, tuple)) else str(v).splitlines()
        return _clip("\n".join(x for x in (_text(q, cap, math=math) for q in parts) if x), cap)
    if isinstance(v, (list, tuple)):
        v = " ".join(_text(x, cap, math=math) for x in v)
    from . import slides_math as Mx
    from .texplain import plain
    raw = str(v)
    if math == "plain" or not Mx.has(raw):
        return _clip(re.sub(r"\s+", " ", plain(raw)).strip(), cap)
    out, missed = Mx.canonical(raw, display=(math == "display"))
    seen = getattr(_math_seen, "missed", None)
    if missed and seen is not None:
        seen.extend(Mx.why_not(Mx._tidy(m)) or "LaTeX" for m in missed)
    return Mx.clip(re.sub(r"\s+", " ", out).strip(), cap, _clip)


def _own_lines(items: list) -> list:
    """Points with an equation on a line of its own ("$$...$$") taken out of the text around it: the text before it,
    the equation, the text after it, each an item."""
    from . import slides_math as Mx
    out: list = []
    for it in items:
        if isinstance(it, list):
            out.append(_own_lines(it))
            continue
        parts = Mx.split(it) if Mx.has(it) else []
        if not any(k == "d" for k, _ in parts) or len(parts) == 1:
            out.append(it)
            continue
        cur = ""
        for k, v in parts:
            if k == "d":
                if cur.strip():
                    out.append(cur.strip())
                cur = ""
                out.append(f"$${v}$$")
            else:
                cur += v if k == "t" else f"${v}$"
        if cur.strip(" .,;:"):
            out.append(cur.strip())
    return out


def _items(v) -> list:
    """Bullets as [text | [sub-bullet texts]]: a list (an inner list is the previous bullet's sub-bullets, a
    {"text", "sub"} object works too), or text with one bullet per line ("  - " indented lines are sub-bullets)."""
    out: list = []
    _t = lambda x, *a: _text(x, *a, math="display")
    if v is None:
        return out
    if isinstance(v, str):
        for line in v.splitlines():
            if not line.strip():
                continue
            sub = bool(re.match(r"^(\s{2,}|\t)", line))
            t = _t(re.sub(r"^\s*([-*•]|\d+[.)])\s+", "", line))
            if not t:
                continue
            if sub and out and isinstance(out[-1], str):
                out.append([t])
            elif sub and out and isinstance(out[-1], list):
                out[-1].append(t)
            else:
                out.append(t)
        return _own_lines(out)[:MAX_BULLETS * 2]
    if isinstance(v, dict):
        v = [v]
    if not isinstance(v, (list, tuple)):
        return _own_lines([_t(v)]) if _t(v) else []
    for x in v:
        if isinstance(x, dict):
            t = _t(x.get("text") or x.get("title") or x.get("point"))
            if t:
                out.append(t)
            sub = [_t(s) for s in (x.get("sub") or x.get("bullets") or x.get("children") or []) if _t(s)]
            if sub:
                out.append(sub[:MAX_BULLETS])
        elif isinstance(x, (list, tuple)):
            sub = [_t(s) for s in x if _t(s)]
            if sub:
                out.append(sub[:MAX_BULLETS])
        else:
            t = _t(re.sub(r"^\s*([-*•])\s+", "", str(x)))
            if t:
                out.append(t)
    return _own_lines(out)[:MAX_BULLETS * 2]


def _kind(raw, s: dict, i: int) -> tuple[str, str]:
    """(kind, warning)."""
    name = re.sub(r"[\s_]+", "-", str(raw or "").strip().lower())
    if name:
        if name in SYNONYMS:
            return SYNONYMS[name], ""
        for k, v in SYNONYMS.items():  # "title-and-two-content", "big-quote", ...
            if k in name and len(k) > 3:
                return v, ""
        warn = f"slide {i + 1}: unknown layout “{raw}”, shown as bullets"
    else:
        warn = ""
    if s.get("quote"):
        return "quote", warn
    if s.get("stat") or s.get("value") or s.get("number"):
        return "stat", warn
    if s.get("events"):
        return "timeline", warn
    if s.get("criteria") or s.get("options"):
        return "matrix", warn
    if s.get("rows"):
        return "table", warn
    if s.get("steps"):
        return "process", warn
    if s.get("left") or s.get("right"):
        return "two-column", warn
    if s.get("figure") not in (None, "", 0) or s.get("image"):
        return "figure", warn
    if i == 0 and not s.get("bullets"):
        return "title", warn
    return "bullets", warn


def _cites(v) -> list[str]:
    if v is None:
        return []
    if isinstance(v, (list, tuple)):
        return [c for c in (_text(x, 200) for x in v) if c][:6]
    c = _text(v, 200)
    return [c] if c else []


def normalize(src) -> tuple[dict, list[str]]:
    """(outline, warnings) from an outline given as text (JSON, fenced or not) or already parsed. Raises
    OutlineError with a plain message when it can't be used."""
    data = _loads(_strip_fence(src)) if isinstance(src, str) else src
    if isinstance(data, list):
        data = {"slides": data}
    if not isinstance(data, dict):
        raise OutlineError("the outline must be a JSON object with a \"slides\" list")
    slides = data.get("slides")
    if slides is None:
        for k in ("pages", "deck", "items", "outline"):
            if isinstance(data.get(k), list):
                slides = data[k]
                break
    if not isinstance(slides, list) or not slides:
        raise OutlineError("the outline has no \"slides\" list (or it is empty)")
    warnings: list[str] = []
    from . import slides_lint as L  # the content check: junk points, a sentence as a big number, a table's header
    if len(slides) > MAX_SLIDES:
        warnings.append(f"only the first {MAX_SLIDES} slides are kept")
    out = []
    for i, s in enumerate(slides[:MAX_SLIDES]):
        if isinstance(s, str):
            s = {"title": s}
        if not isinstance(s, dict):
            raise OutlineError(f"slide {i + 1} must be an object like {{\"layout\": \"bullets\", \"title\": \"…\"}}")
        kind, warn = _kind(s.get("layout") or s.get("kind") or s.get("type"), s, i)
        if warn:
            warnings.append(warn)
        _math_seen.missed = []
        slide = {"layout": kind, "title": _text(s.get("title") or s.get("heading"), 200)}
        if kind == "closing" and len([x for x in _items(s.get("bullets")) if isinstance(x, str)]) >= 2:
            # a "closing" slide holding several points (limitations, next steps) is a content slide; the app adds
            # its own closing slide at the end
            kind = "bullets"
            slide["layout"] = "bullets"
        if kind in ("title", "section", "closing"):
            sub = s.get("subtitle") or s.get("sub") or s.get("text")
            if not sub and kind != "section" and s.get("bullets"):
                sub = "\n".join(x for x in _items(s.get("bullets")) if isinstance(x, str))
            slide["subtitle"] = _no_placeholders(_text(sub, 300, lines=True))
        if kind == "bullets":
            slide["bullets"] = _items(s.get("bullets") if s.get("bullets") is not None else (s.get("points") or s.get("text")))
        if kind == "two-column":
            slide["left_title"] = _text(s.get("left_title") or s.get("left_heading"), 120)
            slide["right_title"] = _text(s.get("right_title") or s.get("right_heading"), 120)
            slide["left"] = _items(s.get("left"))
            slide["right"] = _items(s.get("right"))
            if not slide["left"] and not slide["right"] and s.get("bullets"):
                b = _items(s.get("bullets"))
                half = (len(b) + 1) // 2
                slide["left"], slide["right"] = b[:half], b[half:]
        if kind in ("figure", "image"):
            f = s.get("figure", s.get("image"))
            try:
                n = int(str(f).strip().lstrip("#")) if f not in (None, "") else 0
            except ValueError:
                n = 0
                # a figure of a paper ("Fig. 3 in [[note-id]]"): the slide keeps a placeholder with what to insert
                if isinstance(f, str) and f.strip():
                    slide["figure_ref"] = _text(f, 200, math="plain")
            slide["figure"] = max(0, min(n, 50))
            # a figure of a paper in the library (app/slides_paperfig.py): which paper and figure, the part of the
            # page when the user chose it, the credit when they rewrote it. "Fig. 3 in [[note-id]]" names one too
            from . import slides_paperfig as Pf
            pf = Pf.clean(s.get("paper_fig")) or (Pf.from_text(slide.get("figure_ref")) if not slide["figure"] else None)
            if pf:
                slide["paper_fig"] = pf
                slide["figure"] = 0
            how = str(s.get("chart_as") or "").strip().lower()
            if how in ("picture", "pictures", "editable"):  # this slide's chart in the file: its own choice
                slide["chart_as"] = "pictures" if how.startswith("picture") else "editable"
            slide["caption"] = _text(s.get("caption"), 300)
            if s.get("bullets") and kind == "figure":
                slide["bullets"] = _items(s.get("bullets"))[:4]
            if kind == "figure":
                # how the figure is arranged (app/slides_design.py figure_layout): the outline's own word for it,
                # or the layout's name ("assertion-evidence", "figure-takeaway"); left out, the app picks
                how = FIGURE_LAYOUT_NAMES.get(re.sub(r"[\s_]+", "-", str(s.get("figure_layout") or s.get("arrangement") or "").strip().lower())) \
                    or FIGURE_LAYOUT_NAMES.get(re.sub(r"[\s_]+", "-", str(s.get("layout") or s.get("kind") or s.get("type") or "").strip().lower()))
                if how:
                    slide["figure_layout"] = how
                for key, cap in (("takeaway", 240), ("assertion", 200), ("alt", 300)):
                    if isinstance(s.get(key), str) and s[key].strip() and not L.is_junk(s[key]):
                        slide[key] = _text(s[key], cap)
        if kind == "stat":
            # read long, so a sentence written as the "number" is seen whole (and becomes a list, below)
            slide["stat"] = _text(s.get("stat") or s.get("value") or s.get("number") or s.get("subtitle"), 240)
            if L.number_like(slide["stat"]):
                slide["stat"] = _clip(slide["stat"], 40)
            slide["label"] = _text(s.get("label") or s.get("caption") or s.get("text") or s.get("description"), 240)
            slide["bullets"] = _items(s.get("bullets") or s.get("points"))[:4]
            if not slide["stat"]:  # a "stat" slide without the number: its first bullet may hold it
                from .slides_design import _num_split
                b = [x for x in slide["bullets"] if isinstance(x, str)]
                got = _num_split(b[0]) if b else None
                if got:
                    slide["stat"], slide["label"] = got[0], slide["label"] or got[1]
                    slide["bullets"] = slide["bullets"][1:]
                else:
                    warnings.append(f"slide {i + 1}: a big-number slide without a \"stat\"; shown as bullets")
                    slide = {**{k: v for k, v in slide.items() if k not in ("stat", "label")}, "layout": "bullets"}
                    kind = "bullets"
        if kind == "timeline":
            # events with their dates (app/slides_design.py _timeline places them to scale); steps or points without
            # dates are a process, as "timeline" always was
            slide["events"] = _events(s.get("events") or s.get("milestones") or s.get("steps") or s.get("items") or s.get("bullets"))
            from .slides_design import parse_date as _when
            own = isinstance(s.get("events"), list) or isinstance(s.get("milestones"), list)  # written as events: a timeline
            if not own and sum(1 for e in slide["events"] if _when(e["date"]) is not None) < 2:
                s = {**s, "steps": [{"title": e["title"] or e["date"], "text": e["text"] or (e["date"] if e["title"] else "")}
                                    for e in slide.pop("events")] or s.get("steps") or s.get("bullets")}
                kind = slide["layout"] = "process"
            else:
                today = s.get("today") if s.get("today") is not None else s.get("now")
                if today is True or (isinstance(today, str) and today.strip().lower() in ("true", "yes", "today", "now")):
                    slide["today"] = True
                elif isinstance(today, str) and _when(today) is not None:
                    slide["today"] = _text(today, 40, math="plain")
                slide["caption"] = _text(s.get("caption"), 300)
        if kind == "matrix":
            got = _matrix(s)
            from .slides_design import mark_of as _mark
            own = isinstance(s.get("options"), list) and isinstance(s.get("criteria"), list)  # written as a matrix
            if got and (own or any(_mark(c) for r in got["cells"] for c in r)):
                slide.update(got)
                slide["caption"] = _text(s.get("caption"), 300)
            else:  # a grid without a tick or a cross in it: a table (what "matrix" always was)
                kind = slide["layout"] = "table"
                if got and not s.get("rows"):
                    s = {**s, "columns": [got.get("corner") or "", *got["options"]],
                         "rows": [[c, *r] for c, r in zip(got["criteria"], got["cells"])]}
        if kind == "backup":
            slide["title"] = slide["title"] or "Backup"
            slide["subtitle"] = _text(s.get("subtitle") or s.get("sub") or s.get("text"), 300, lines=True)
        if kind == "table":
            cols = s.get("columns") or s.get("header") or s.get("headers") or []
            rows = s.get("rows") or []
            if isinstance(rows, list) and rows and isinstance(rows[0], dict):  # rows as objects: their keys are the columns
                cols = cols or list(rows[0].keys())
                rows = [[r.get(c, "") for c in cols] for r in rows]
            if isinstance(rows, str):
                rows = [[c.strip() for c in line.strip().strip("|").split("|")] for line in rows.splitlines() if line.strip()]
            rows = [[_text(c, 120) for c in (r if isinstance(r, (list, tuple)) else [r])] for r in rows if r][:14]
            slide["columns"] = [_text(c, 80) for c in (cols if isinstance(cols, (list, tuple)) else [cols])][:MAX_COLUMNS]
            if not slide["columns"] and rows:
                slide["columns"], rows = rows[0], rows[1:]
            rows, bold = L.bold_row([r[:MAX_COLUMNS] for r in rows])  # "**Ours**": the row a model wrote in bold
            slide["columns"] = L.bold_row([slide["columns"]])[0][0]
            slide["rows"] = rows
            # the one row to emphasise (a total, "ours"), counted from 1: a number or the row's first cell
            flag = next((s[k] for k in ("emphasis", "emphasise", "emphasize", "highlight", "bold_row") if s.get(k) is not None), None)
            em = L.emphasis(flag, rows)
            if em is None and flag is None:
                em = bold
            if em is not None:
                slide["emphasis"] = em
            slide["caption"] = _text(s.get("caption"), 300)
            if not slide["rows"]:
                warnings.append(f"slide {i + 1}: a table without \"rows\"")
        if kind == "process":
            steps = s.get("steps") or s.get("bullets") or s.get("items") or []
            out_steps = []
            for st in (steps if isinstance(steps, list) else _items(steps)):
                if isinstance(st, dict):
                    out_steps.append({"title": _text(st.get("title") or st.get("name") or st.get("label") or st.get("step"), 80),
                                      "text": _text(st.get("text") or st.get("detail") or st.get("description") or st.get("date"), 200)})
                elif isinstance(st, str) and _text(st):
                    head, _, rest = _text(st).partition(": ")
                    out_steps.append({"title": _clip(head, 80), "text": _clip(rest, 200)} if rest and len(head) <= 40 else {"title": _text(st, 80), "text": ""})
            slide["steps"] = [x for x in out_steps if x["title"]][:7]
            if not slide["steps"]:
                warnings.append(f"slide {i + 1}: a process slide without \"steps\"")
        if kind in ("agenda", "references"):
            slide["bullets"] = [x for x in _items(s.get("bullets") or s.get("items") or s.get("refs") or s.get("points")) if isinstance(x, str)]
        if kind == "quote":
            slide["quote"] = _text(s.get("quote") or s.get("text") or s.get("subtitle"), 500)
            slide["by"] = _text(s.get("by") or s.get("author") or s.get("source"), 160, math="plain")
            if not slide["quote"]:
                warnings.append(f"slide {i + 1}: a quote slide without a \"quote\"")
        slide["notes"] = _text(s.get("notes") or s.get("speaker_notes") or s.get("script"), 3000, math="plain")
        slide["cite"] = _cites(s.get("cite") or s.get("cites") or s.get("citation") or s.get("source")
                               if kind != "quote" else s.get("cite") or s.get("citation"))
        from . import slides_skeleton as Sk
        beat = Sk.beat_named(s.get("beat") or s.get("role"))
        if beat:  # which beat of the talk the slide carries (app/slides_skeleton.py), when it says
            slide["beat"] = beat
        if isinstance(s.get("backup"), bool) and kind not in ("title", "closing", "backup"):
            slide["backup"] = s["backup"]  # true: a backup slide; false: kept in the talk when the app would move it
        if not slide["title"] and kind not in ("quote", "figure"):
            if kind == "bullets" and slide.get("bullets"):
                pass
            else:
                warnings.append(f"slide {i + 1} has no title")
        slide = L.clean_slide(slide, i, warnings)
        # LaTeX that could not be set as real maths is on the slide as plain characters: the slide's score says so
        # (kept with the outline, where the text no longer shows it)
        missed, _math_seen.missed = _math_seen.missed, None
        was = [str(x)[:60] for x in s.get("math_plain") or [] if isinstance(x, str)] if isinstance(s.get("math_plain"), list) else []
        if missed or was:
            slide["math_plain"] = sorted(set(was) | set(missed))[:8]
            if missed:
                warnings.append(f"slide {i + 1}: an equation is shown as plain characters (the app cannot set {', '.join(sorted(set(missed))[:3])} as maths)")
        out.append(slide)
    for slide in out:  # "[Authors]" left in a point or a title, or a point that is only a placeholder
        if isinstance(slide.get("bullets"), list):
            slide["bullets"] = [b for b in (_no_placeholders(x) if isinstance(x, str) else x for x in slide["bullets"]) if b]
        if slide.get("title"):
            slide["title"] = _no_placeholders(slide["title"]) or slide["title"]
    outline = {"title": _text(data.get("title") or (out[0]["title"] if out else ""), 200, math="plain"), "slides": out}
    kind = data.get("kind") or data.get("for") or data.get("occasion")
    if isinstance(kind, str) and kind.strip():  # what the deck is for ("journal club"): it picks the look
        outline["kind"] = _text(kind, 60, math="plain")
    t = data.get("template")
    if isinstance(t, str) and re.fullmatch(r"@?[A-Za-z0-9_-]{1,64}(\+you)?", t):  # "@lab": a built-in theme; "+you": in your style
        outline["template"] = t
    mi = data.get("mimic")
    if isinstance(mi, str) and re.fullmatch(r"[A-Za-z0-9_-]{1,64}", mi):  # the old deck these slides mimic (app/slides_mimic.py)
        outline["mimic"] = mi
    try:  # how many slides the question asked for (the page reads it from the question), and whether the AI was
        # already asked once for the missing ones (app/slides_design.py _fill_to, static/slides.js expandOnce)
        n = int(data.get("asked") or 0)
        if 3 <= n <= 60:
            outline["asked"] = n
    except (TypeError, ValueError):
        pass
    if data.get("expanded") is True:
        outline["expanded"] = True
    rs = data.get("rbStyle") if isinstance(data.get("rbStyle"), dict) else {}
    from .slidetype import sanitize as _type_ok
    typ = _type_ok(data.get("type") if isinstance(data.get("type"), dict) else rs.get("type"))
    if typ:  # the fonts and sizes the user asked for (app/slidetype.py): chat, or the deck's Text panel
        outline["type"] = typ
    from . import slides_skeleton as Sk
    sk = Sk.named(data.get("skeleton") or data.get("talk"))
    if sk:  # the talk's skeleton (app/slides_skeleton.py): its budget and beats; "none": none, said on purpose
        outline["skeleton"] = sk
    if Sk.get(Sk.named(data.get("offer"))):  # the skeleton the request's wording suggests (from_question)
        outline["offer"] = Sk.named(data.get("offer"))
    if data.get("as_is") is True:  # made from a figure or table already in the chat: no title or closing slide added
        outline["as_is"] = True
    refs = figures_from(data.get("figures_from"))
    if refs:  # the chat's own figures these slides show (app/slides_convert.py): drawn from their answers, not copied
        outline["figures_from"] = refs
    ch = str(data.get("charts") or "").strip().lower()
    if ch in ("pictures", "picture", "images", "image"):  # charts in the .pptx as pictures, not PowerPoint's own charts
        outline["charts"] = "pictures"
    lk = data.get("look") or rs.get("look")  # this deck's style (Style under it, static/looks.js): app/looks.py
    if isinstance(lk, str) and lk in ("presentation", "paper", "minimal", "expressive"):
        outline["look"] = lk
    return outline, warnings


MAX_EVENTS = 24
MAX_OPTIONS, MAX_CRITERIA = 8, 10


def _events(raw) -> list[dict]:
    """A timeline's events as [{"date", "title", "text"}]: objects ("date"/"when", "title"/"event", "text"), or
    lines like "2026-03-14: Design review" and "Mar 2026 | First light | on the test stand"."""
    out = []
    for e in raw if isinstance(raw, (list, tuple)) else []:
        if isinstance(e, dict):
            date = _text(e.get("date") or e.get("start") or e.get("from") or e.get("when") or e.get("time") or e.get("day") or e.get("year"), 40, math="plain")
            # a bar of a gantt chart: when it ends, and the line it is on (app/slides_gantt.py)
            end = _text(e.get("end") or e.get("until") or e.get("to") or e.get("finish"), 40, math="plain")
            row = _text(e.get("row") or e.get("lane") or e.get("track") or e.get("group"), 60)
            title = _text(e.get("title") or e.get("event") or e.get("name") or e.get("label") or e.get("what"), 80)
            text = _text(e.get("text") or e.get("detail") or e.get("description") or e.get("note"), 160)
        elif isinstance(e, str) and _text(e):
            line = _text(e, 300)
            parts = [x.strip() for x in line.split("|")] if "|" in line else None
            if parts is None:
                m = re.match(r"^(.{2,28}?)\s*(?::|\s[-\u2013\u2014]\s)\s*(.+)$", line)
                parts = [m.group(1), m.group(2)] if m else ["", line]
            date, title, text = _clip(parts[0], 40), _clip(parts[1] if len(parts) > 1 else "", 80), _clip(" ".join(parts[2:]), 160)
            end = row = ""
        else:
            continue
        if date or title:
            out.append({"date": date, "title": title, "text": text, **({"end": end} if end else {}), **({"row": row} if row else {})})
        if len(out) >= MAX_EVENTS:
            break
    return out


def _matrix(s: dict) -> dict | None:
    """A comparison matrix as {"options": the columns, "criteria": the rows, "cells": a row of cells for each
    criterion ("yes", "no", "partial", '' or a few words), "emphasis": the option to bring out (from 1), "corner"}:
    written as options, criteria and cells, as criteria with their own values, or as a table (columns and rows)."""
    from .slides_design import mark_of
    opts, crit, cells, corner = s.get("options"), s.get("criteria"), s.get("cells") or s.get("values"), s.get("corner") or ""
    cols, rows = s.get("columns") or s.get("header") or s.get("headers"), s.get("rows")
    if isinstance(crit, list) and crit and isinstance(crit[0], dict):  # [{"name": "Cost", "values": [...]}]
        cells = [c.get("values") or c.get("cells") or c.get("row") or [] for c in crit]
        crit = [c.get("name") or c.get("criterion") or c.get("title") or "" for c in crit]
    if not (isinstance(opts, list) and isinstance(crit, list) and isinstance(cells, list)) and isinstance(rows, list) and rows:
        if isinstance(rows[0], dict):
            cols = cols or list(rows[0].keys())
            rows = [[r.get(c, "") for c in cols] for r in rows]
        rows = [list(r) for r in rows if isinstance(r, (list, tuple)) and r]
        if not cols and rows:
            cols, rows = rows[0], rows[1:]
        if isinstance(cols, (list, tuple)) and len(cols) >= 2 and rows:
            corner, opts = corner or cols[0], list(cols[1:])
            crit, cells = [r[0] for r in rows], [r[1:] for r in rows]
    if not (isinstance(opts, list) and isinstance(crit, list) and isinstance(cells, list)) or not opts or not crit:
        return None
    opts = [_text(o, 60) for o in opts][:MAX_OPTIONS]
    crit = [_text(c, 80) for c in crit][:MAX_CRITERIA]
    grid = []
    for i in range(len(crit)):
        row = cells[i] if i < len(cells) and isinstance(cells[i], (list, tuple)) else []
        out = []
        for j in range(len(opts)):
            v = row[j] if j < len(row) else ""
            v = "yes" if v is True else "no" if v is False else _text(v, 40)
            m = mark_of(v)
            out.append(m if m is not None else v)
        grid.append(out)
    got = {"options": opts, "criteria": crit, "cells": grid}
    if corner:
        got["corner"] = _text(corner, 40)
    flag = next((s[k] for k in ("emphasis", "emphasise", "emphasize", "highlight", "recommended", "pick", "winner") if s.get(k) not in (None, "", False)), None)
    if isinstance(flag, (int, float)) and not isinstance(flag, bool) and 1 <= int(flag) <= len(opts):
        got["emphasis"] = int(flag)
    elif isinstance(flag, str):
        key = re.sub(r"[\W_]+", " ", flag).strip().lower()
        if key.isdigit() and 1 <= int(key) <= len(opts):
            got["emphasis"] = int(key)
        else:
            hit = [j + 1 for j, o in enumerate(opts) if re.sub(r"[\W_]+", " ", o).strip().lower() == key]
            if hit:
                got["emphasis"] = hit[0]
    return got


def figures_from(raw) -> list:
    """The figures a deck shows from other answers in the chat ("turn this chart into a slide"): [{"mi": the answer's
    place in the chat, "k": the figure's place in it, "lang", "src": the block (to find it again, and to draw it if
    that answer is gone)}]. Figure n of the deck is the n-th; anything malformed is dropped."""
    out = []
    for r in raw if isinstance(raw, list) else []:
        if not isinstance(r, dict) or not isinstance(r.get("src"), str) or not r["src"].strip():
            continue
        lang = str(r.get("lang") or "").lower()[:20]
        try:
            mi, k = int(r.get("mi", -1)), int(r.get("k", 0))
        except (TypeError, ValueError):
            mi, k = -1, 0
        out.append({"mi": mi, "k": max(0, k), "lang": lang, "src": r["src"][:40000]})
        if len(out) >= 12:
            break
    return out


_ASKED_RE = re.compile(r"\b(\d{1,2}|five|six|seven|eight|nine|ten|eleven|twelve|fifteen|twenty)[\s-]*(?:slides?|slide deck|-slide)\b",
                       re.I)
_NUM_WORDS = {"five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "fifteen": 15,
              "twenty": 20}
_KIND_RE = re.compile(r"journal club|reading group|conference(?: talk)?|symposium|seminar|colloquium|invited talk|keynote|"
                      r"workshop|thesis|dissertation|committee|defen[cs]e|qualif\w*|group meeting|lab meeting|"
                      r"weekly update|progress update|\btalk\b", re.I)


def from_question(outline: dict, question: str) -> dict:
    """The outline with what the question says about the deck that the outline doesn't: how many slides were asked
    for ("Give me 8 slides": the app fills a shorter deck out) and what it is for ("a journal club": it picks the
    look). The AI's own values win."""
    q = question or ""
    out = dict(outline)
    if not out.get("asked"):
        m = _ASKED_RE.search(q)
        n = (_NUM_WORDS.get(m.group(1).lower()) or int(m.group(1))) if m and (m.group(1).isdigit() or m.group(1).lower() in _NUM_WORDS) else 0
        if 3 <= n <= 60:
            out["asked"] = n
    if not out.get("kind") and not out.get("template"):
        m = _KIND_RE.search(q)
        if m:
            out["kind"] = m.group(0).lower()
    if not out.get("skeleton") and not out.get("offer"):
        from . import slides_skeleton as Sk
        sk = Sk.offer(q)  # "a 12 minute talk": the editor offers that skeleton (the user picks)
        if sk:
            out["offer"] = sk
    return out


def annotate_answer(text: str, question: str) -> str:
    """An answer's ```slides blocks with from_question applied (unchanged when the block can't be read or nothing
    is added), so the deck knows its length and purpose wherever it is drawn or exported."""
    if "```slides" not in (text or "") or not question:
        return text

    def fix(m):
        body = m.group(2)
        try:
            data = _loads(body)
        except Exception:
            return m.group(0)
        if isinstance(data, list):
            data = {"slides": data}
        if not isinstance(data, dict):
            return m.group(0)
        new = from_question(data, question)
        if new == data:
            return m.group(0)
        return m.group(1) + json.dumps(new, ensure_ascii=False, indent=2) + m.group(3)
    return re.sub(r"(```slides[^\n]*\n)([\s\S]*?)(\n?```)", fix, text)


def dumps(outline: dict) -> str:
    """The outline as the block's text (what the answer keeps after an edit or a revision)."""
    return json.dumps(outline, ensure_ascii=False, indent=2)


# ---------------------------------------------------------------- templates on disk
def templates_dir() -> Path:
    d = paths.user_data_dir() / "slides" / "templates"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _tid(name: str) -> str:
    base = re.sub(r"[^A-Za-z0-9]+", "-", Path(name).stem).strip("-").lower()[:40] or "template"
    tid, n = base, 2
    while (templates_dir() / f"{tid}.pptx").exists():
        tid, n = f"{base}-{n}", n + 1
    return tid


def _path(tid: str) -> Path | None:
    if not tid or not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", tid):
        return None
    p = templates_dir() / f"{tid}.pptx"
    return p if p.is_file() else None


def _names(strict: bool = False) -> dict:
    """The names you gave your templates. Read the way settings are (fsio.read_text: on Windows a file being saved
    this instant refuses a plain open for a few milliseconds, and then every template showed under its file name).
    strict: a file that can't be opened raises instead of reading as {}, so a save never writes one name over the
    names it merely couldn't read."""
    try:
        d = json.loads(fsio.read_text(templates_dir() / "names.json"))
        return d if isinstance(d, dict) else {}
    except (FileNotFoundError, ValueError):
        return {}
    except OSError:
        if strict:
            raise
        return {}


def _save_names(d: dict) -> None:
    paths.write_json_atomic(templates_dir() / "names.json", d)


def default_id() -> str:
    tid = str(paths.load_settings().get("slides_template") or "")
    return tid if _path(tid) else ""


def list_templates() -> dict:
    names = _names()
    out = []
    for p in sorted(templates_dir().glob("*.pptx")):
        tid = p.stem
        out.append({"id": tid, "name": names.get(tid) or tid, "size": p.stat().st_size})
    return {"templates": out, "default": default_id()}


POTX_MAIN = b"application/vnd.openxmlformats-officedocument.presentationml.template.main+xml"
PPTX_MAIN = b"application/vnd.openxmlformats-officedocument.presentationml.presentation.main+xml"
# a slide show (.ppsx) and the macro-enabled kinds (.pptm, .potm, .ppsm) hold the same masters and layouts
OTHER_MAINS = (b"application/vnd.openxmlformats-officedocument.presentationml.slideshow.main+xml",
               b"application/vnd.ms-powerpoint.template.macroEnabled.main+xml",
               b"application/vnd.ms-powerpoint.slideshow.macroEnabled.main+xml",
               b"application/vnd.ms-powerpoint.presentation.macroEnabled.main+xml")
TEMPLATE_EXTS = (".pptx", ".potx", ".pptm", ".potm", ".ppsx", ".ppsm", ".thmx")


def potx_to_pptx(raw: bytes) -> bytes:
    """A PowerPoint template (.potx) as a presentation (.pptx): the same parts, only the main part's content type
    differs (python-pptx opens presentations only). A file that isn't a template comes back unchanged."""
    import zipfile
    try:
        zin = zipfile.ZipFile(io.BytesIO(raw))
        ct = zin.read("[Content_Types].xml")
    except (zipfile.BadZipFile, KeyError):
        return raw
    try:
        root_rels = zin.read("_rels/.rels")
    except KeyError:
        root_rels = b""
    # an Office theme (.thmx): its masters and layouts hang off theme/presentation.xml, its main part a theme manager
    thmx = b"theme/theme/themeManager.xml" in root_rels and "theme/presentation.xml" in zin.namelist()
    if POTX_MAIN not in ct and not any(m in ct for m in OTHER_MAINS) and not thmx:
        return raw
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zout:
        for item in zin.infolist():
            data = zin.read(item.filename)
            if item.filename == "[Content_Types].xml":
                for m in (POTX_MAIN, *OTHER_MAINS):
                    data = data.replace(m, PPTX_MAIN)
            elif item.filename == "_rels/.rels" and thmx:
                data = data.replace(b"theme/theme/themeManager.xml", b"theme/presentation.xml")
            zout.writestr(item.filename, data)
    return out.getvalue()


MAX_TEMPLATE_UNPACKED = 400 * 1024 * 1024  # all of a template's parts together, unpacked
MAX_TEMPLATE_PART = 150 * 1024 * 1024       # one part (a picture, a font, a video), unpacked
MAX_TEMPLATE_XML = 60 * 1024 * 1024         # its XML together: read as a tree, it takes some 25 times that in memory


def _check_unpacked(raw, what: str = "that template") -> None:
    """A zip bomb is refused before anything is unpacked: the sizes its entries declare are checked (zipfile stops
    reading an entry at its declared size, so they can't lie larger). A 0.4 MB file whose slide pointed at a 400 MB
    part used to take nearly 1 GB of memory as it was read; at the 60 MB upload cap, the whole server. raw: its bytes or
    its path. Every PowerPoint file from outside passes here first (a template, a deck given to a chat)."""
    import zipfile
    try:
        with zipfile.ZipFile(io.BytesIO(raw) if isinstance(raw, bytes) else raw) as z:
            infos = z.infolist()
    except zipfile.BadZipFile:
        raise OutlineError("that isn't a PowerPoint file (.pptx or .potx)")
    if len(infos) > 20000:
        raise OutlineError(f"{what} has too many parts")
    xml = sum(i.file_size for i in infos if i.filename.lower().endswith((".xml", ".rels")))
    if any(i.file_size > MAX_TEMPLATE_PART for i in infos) or sum(i.file_size for i in infos) > MAX_TEMPLATE_UNPACKED \
            or xml > MAX_TEMPLATE_XML:
        raise OutlineError(f"{what} unpacks to too much data (it may be damaged or built to crash the app)")


def add_template(name: str, raw: bytes, mimic: bool = False) -> dict:
    """mimic: an old deck given to be mimicked (app/slides_mimic.py). It joins your templates and is never made the
    default for new decks."""
    if len(raw) > MAX_TEMPLATE:
        raise OutlineError("that template is too large (60 MB at most)")
    if not raw.startswith(b"PK"):
        raise OutlineError("that isn't a PowerPoint file (.pptx or .potx)")
    _check_unpacked(raw)
    raw = potx_to_pptx(raw)
    try:
        prs = _open(io.BytesIO(raw))
        layouts = [l.name for l in prs.slide_layouts]
    except Exception as e:  # python-pptx raises several kinds for a broken or non-pptx file
        raise OutlineError(f"PowerPoint couldn't be read from that file ({type(e).__name__})")
    tid = _tid(name)
    fsio.write_atomic(templates_dir() / f"{tid}.pptx", raw)
    names = _names(strict=True)
    names[tid] = Path(name).stem[:80] or tid
    _save_names(names)
    if not default_id() and not mimic:
        paths.save_settings({"slides_template": tid})
    out = {"id": tid, "name": names[tid], "size": len(raw), "layouts": layouts}
    if mimic:
        from . import slides_mimic as Mi
        out["mimic"] = Mi.summary(tid)
    try:  # its fonts: one missing here is shown in a stand-in, and the page says so
        from . import slides_ooxml as X
        deck = X.Deck(prs)
        for m in prs.slide_masters:
            th = deck.theme(m)
            for fam in (th["major"], th["minor"]):
                if fam.get("latin"):
                    deck.fonts_used.add(fam["latin"])
        out.update(font_info(tid, deck.fonts_used))
    except Exception:
        pass
    return out


def rename_template(tid: str, name: str) -> dict:
    if _path(tid) is None:
        raise KeyError(tid)
    name = " ".join(str(name or "").split())[:80]
    if not name:
        raise OutlineError("give the template a name")
    names = _names(strict=True)
    names[tid] = name
    _save_names(names)
    return {"id": tid, "name": name}


def remove_template(tid: str) -> None:
    p = _path(tid)
    if p is None:
        raise KeyError(tid)
    p.unlink()
    names = _names(strict=True)
    names.pop(tid, None)
    _save_names(names)
    from . import slides_mimic as Mi
    Mi.forget(tid)
    if paths.load_settings().get("slides_template") == tid:
        paths.save_settings({"slides_template": ""})


def set_default(tid: str) -> None:
    if tid and _path(tid) is None:
        raise KeyError(tid)
    paths.save_settings({"slides_template": tid})


# ---------------------------------------------------------------- python-pptx helpers
# ---------------------------------------------------------------- your style (on top of a built-in theme)
# The fonts the app carries first (the same on every computer, embedded in the file: app/slides_fonts.py), then
# fonts on both Macs and Windows (Calibri comes with Office and Keynote substitutes it), with the stack the
# preview uses when a font isn't installed where the page runs.
STYLE_FONTS = {
    "Source Sans 3": "'Source Sans 3', 'Libertinus Math', 'Helvetica Neue', Helvetica, Arial, sans-serif",
    "Source Serif 4": "'Source Serif 4', 'Libertinus Math', Georgia, 'Times New Roman', serif",
    "Source Code Pro": "'Source Code Pro', 'Libertinus Math', Menlo, Consolas, 'Courier New', monospace",
    "Calibri": "Calibri, Carlito, 'Segoe UI', 'Helvetica Neue', Helvetica, Arial, sans-serif",
    "Arial": "Arial, 'Helvetica Neue', Helvetica, 'Liberation Sans', sans-serif",
    "Helvetica": "'Helvetica Neue', Helvetica, Arial, 'Liberation Sans', sans-serif",
    "Verdana": "Verdana, Geneva, 'DejaVu Sans', sans-serif",
    "Trebuchet MS": "'Trebuchet MS', 'Lucida Grande', 'Lucida Sans Unicode', sans-serif",
    "Tahoma": "Tahoma, Geneva, 'DejaVu Sans', sans-serif",
    "Georgia": "Georgia, 'Times New Roman', Times, serif",
    "Times New Roman": "'Times New Roman', Times, 'Liberation Serif', serif",
    "Courier New": "'Courier New', Courier, 'Liberation Mono', monospace",
}
STYLE_KEYS = ("accent", "accent2", "head", "body", "footer", "default")
MAX_LOGO = 5 * 1024 * 1024
BRAND = "+you"  # "@lab+you": the Lab theme in your style


def style_dir() -> Path:
    d = paths.user_data_dir() / "slides"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _logo_path() -> Path:
    return style_dir() / "logo.png"


def load_style() -> dict:
    """Your style: accent colours, title and body fonts, a footer line, whether new decks use it, and the logo."""
    try:
        d = fsio.load_json(style_dir() / "style.json")
    except OSError:
        d = {}
    hexok = lambda v: v if isinstance(v, str) and re.fullmatch(r"#[0-9a-fA-F]{6}", v) else ""
    out = {"accent": hexok(d.get("accent")), "accent2": hexok(d.get("accent2")),
           "head": d.get("head") if d.get("head") in STYLE_FONTS else "",
           "body": d.get("body") if d.get("body") in STYLE_FONTS else "",
           "footer": str(d.get("footer") or "")[:140], "default": bool(d.get("default")),
           "v": int(d.get("v") or 0) if str(d.get("v") or "0").isdigit() else 0}
    from .slidetype import sanitize as _type_ok
    out["type"] = _type_ok(d.get("type"))  # fonts and sizes for every deck (a deck's own Text settings win)
    out["logo"] = _logo_path().is_file()
    out["set"] = bool(out["accent"] or out["accent2"] or out["head"] or out["body"] or out["footer"] or out["logo"])
    return out


def save_style(patch: dict, footer_was: str | None = None) -> dict:
    """Change some of your style; a colour must be #RRGGBB (or "" for the theme's own), a font one of STYLE_FONTS."""
    cur = load_style()
    for k in STYLE_KEYS:
        if k not in patch or patch[k] is None:
            continue
        v = patch[k]
        if k in ("accent", "accent2"):
            v = str(v or "").strip()
            if v and not re.fullmatch(r"#[0-9a-fA-F]{6}", v):
                raise OutlineError(f"{v!r} isn't a colour like #1F5FAD")
            cur[k] = v.upper() if v else ""
        elif k in ("head", "body"):
            v = str(v or "").strip()
            if v and v not in STYLE_FONTS:
                raise OutlineError(f"Choose one of these fonts: {', '.join(STYLE_FONTS)}")
            cur[k] = v
        elif k == "footer":
            new = re.sub(r"\s+", " ", str(v or "")).strip()[:140]
            versions.same(footer_was, cur[k], new)
            cur[k] = new
        elif k == "default":
            cur[k] = bool(v)
    if isinstance(patch.get("type"), dict):
        from .slidetype import sanitize as _type_ok
        cur["type"] = _type_ok(patch["type"])
    cur["v"] = int(cur.get("v") or 0) + 1
    paths.write_json_atomic(style_dir() / "style.json", {k: cur.get(k) for k in (*STYLE_KEYS, "type", "v")})
    return load_style()


def set_logo(raw: bytes) -> dict:
    """Keep a logo (PNG or JPEG), as a PNG at most 900 x 450 px with its transparency."""
    from PIL import Image
    if len(raw) > MAX_LOGO:
        raise OutlineError("That image is too large (5 MB at most)")
    try:
        im = Image.open(io.BytesIO(raw))
        im.load()
    except Exception:
        raise OutlineError("That isn't an image this app can read: use a PNG or JPEG")
    if (im.format or "").upper() not in ("PNG", "JPEG"):
        raise OutlineError("Use a PNG or JPEG for the logo")
    im = im.convert("RGBA")
    im.thumbnail((900, 450))
    buf = io.BytesIO()
    im.save(buf, "PNG", optimize=True)
    fsio.write_atomic(_logo_path(), buf.getvalue())
    return save_style({})  # bumps the version, so pages fetch the new picture


def remove_logo() -> dict:
    try:
        _logo_path().unlink()
    except FileNotFoundError:
        pass
    return save_style({})


def _logo_data_url() -> str:
    try:
        return "data:image/png;base64," + base64.b64encode(_logo_path().read_bytes()).decode()
    except OSError:
        return ""


def _logo_aspect() -> float:
    try:
        from PIL import Image
        with Image.open(_logo_path()) as im:
            w, h = im.size
        return w / h if h else 1.0
    except Exception:
        return 1.0


def split_brand(tid: str) -> tuple[str, bool]:
    """("@lab", True) for "@lab+you"; (tid, False) otherwise."""
    if isinstance(tid, str) and tid.endswith(BRAND):
        return tid[: -len(BRAND)], True
    return tid or "", False


def _mix(a: str, b: str, f: float) -> str:
    """Colour a moved fraction f of the way towards b."""
    x, y = a.lstrip("#"), b.lstrip("#")
    return "#" + "".join(f"{round(int(x[i:i + 2], 16) * (1 - f) + int(y[i:i + 2], 16) * f):02X}" for i in (0, 2, 4))


def branded_theme(key: str, style: dict | None = None) -> dict:
    """A built-in theme with your accent colours and fonts on it (app/slides_design.py draws it like any theme)."""
    from . import slides_design as D
    st = style if style is not None else load_style()
    t = dict(D.THEMES.get(key) or D.THEMES[D.DEFAULT_THEME])
    acc, acc2 = st.get("accent"), st.get("accent2")
    if acc:
        t["accent"] = acc
        t["deep"] = _mix(acc, "#000000", 0.38)  # the field's deeper shade (Lab's title gradient)
        t["on_accent"] = "#FFFFFF" if _lum(acc) < 0.6 else "#141414"
        if key == "minimal":  # Minimal's numerals and rules are its accent: keep them dark enough to read
            t["accent"] = acc if _lum(acc) < 0.6 else _mix(acc, "#000000", 0.5)
    if acc2:
        t["accent2"] = acc2
    for k in ("head", "body"):
        if st.get(k):
            t[k] = (st[k], STYLE_FONTS[st[k]])
    t["name"] = f"{t['name']}, your style"
    return t


def _brand_prims(planned: list[dict], decks: list, t: dict, style: dict, logo: dict | None) -> None:
    """Your logo and footer line on each slide: the logo large on title and closing slides and small at the bottom
    of the others, the footer line (name, affiliation) at the bottom left where no citation needs the room."""
    from . import slides_design as D
    M = D.M
    for s, prims in zip(planned, decks):
        if prims is None:
            continue
        # the topmost rectangle covering the whole slide is its background (a stat slide lays a field over white)
        # (a field over the left half counts too: the footer line and the citation sit at the bottom left, on it)
        bg = next((p for p in reversed(prims) if p.get("type") == "rect" and p.get("x", 1) <= 0.001 and p.get("y", 1) <= 0.001
                   and p.get("w", 0) >= 0.4 and p.get("h", 0) >= 0.999 and not p.get("alpha")), None)
        dark = bool(bg and bg.get("fill") and _lum(bg["fill"]) < 0.45)
        muted = t.get("on_dark_muted", "#C8CED8") if dark else t["muted"]
        big = s.get("layout") in ("title", "closing")
        has_cite = any(p.get("role") == "cite" for p in prims)
        if logo:
            a = logo["aspect"] or 1.0
            if big:
                h = 0.12
                w = min(0.22, h * a * 9 / 16)
                h = w / a * 16 / 9
                prims.append({"type": "pic", "figure": "logo", "url": logo["url"], "x": 1 - M - w, "y": 0.07, "w": w,
                              "h": h, "role": "logo"})
            else:
                h = 0.05
                w = min(0.12, h * a * 9 / 16)
                h = w / a * 16 / 9
                # left of the slide number (which sits at the bottom right)
                prims.append({"type": "pic", "figure": "logo", "url": logo["url"], "x": D.G.col(12) - 0.012 - w,
                              "y": D.G.FOOT_Y + D.G.FOOT_H - h, "w": w, "h": h, "role": "logo"})
        if style.get("footer") and not has_cite:
            size = D.G.LABEL if big else D.G.FOOT
            y = 0.87 if big else D.G.FOOT_Y
            wide = D.G.span(1, 5)[1] if bg and bg["w"] < 0.999 else D.G.span(1, 8)[1]
            prims.append(D._text(M, y, wide, D.G.FOOT_H, [D._para(style["footer"], size, t, color=muted, line=1.05)],
                                 valign="b", role="brand"))
            D.G.readable(prims, t)  # the footer line too is read against what is under it


def _open(src=None):
    from pptx import Presentation
    prs = Presentation(src)
    # macros never come along, whatever their part is called: with nothing leading to it, it isn't written
    for rid in [k for k, r in prs.part.rels.items() if r.reltype.lower().endswith("/vbaproject")]:
        prs.part.rels.pop(rid)
    return prs


def _builtin():
    """python-pptx's default template, widened to 16:9: every position on its master and layouts is scaled, so
    the layouts look as intended at the new width."""
    from pptx.util import Emu
    prs = _open()
    old_w, new_w = prs.slide_width, Emu(int(13.333 * EMU_PER_INCH))
    k = new_w / old_w
    ns = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
    parts = [prs.slide_master] + list(prs.slide_layouts)
    for part in parts:
        for off in part.element.iter(f"{ns}off"):
            off.set("x", str(int(int(off.get("x", "0")) * k)))
        for ext in part.element.iter(f"{ns}ext"):
            if ext.get("cx") is not None:
                ext.set("cx", str(int(int(ext.get("cx")) * k)))
    prs.slide_width = new_w
    _no_size_type(prs)
    return prs


def _no_size_type(prs) -> None:
    """python-pptx's default deck says type="screen4x3" on its slide size; widened to 16:9 it must not (PowerPoint's
    own widescreen decks carry no type)."""
    el = prs.part._element.find("{http://schemas.openxmlformats.org/presentationml/2006/main}sldSz")
    if el is not None and el.get("type") is not None:
        del el.attrib["type"]


def _load(tid: str = ""):
    """(presentation, template id actually used: "" for the built-in one)."""
    p = _path(tid) if tid else None
    if p is None and tid != "__none__":  # none asked for, or one that was removed since: the default
        p = _path(default_id())
    if p is None:
        return _builtin(), ""
    return _open(str(p)), p.stem


def _clear_slides(prs) -> None:
    """The template's own sample slides are left out: only the slides made here end up in the file."""
    lst = prs.slides._sldIdLst
    for sld in list(lst):
        prs.part.drop_rel(sld.rId)
        lst.remove(sld)


def _ph_kinds():
    from pptx.enum.shapes import PP_PLACEHOLDER as P
    return {
        "title": {P.TITLE, P.CENTER_TITLE, P.VERTICAL_TITLE},
        "subtitle": {P.SUBTITLE},
        "body": {P.BODY, P.OBJECT, P.VERTICAL_BODY, P.VERTICAL_OBJECT},
        "picture": {P.PICTURE, P.BITMAP},
        "skip": {P.DATE, P.FOOTER, P.SLIDE_NUMBER, P.HEADER},
        "center": {P.CENTER_TITLE},
    }


def _layout_info(layout, hints: dict | None = None) -> dict:
    K = _ph_kinds()
    info = {"name": layout.name or "", "title": None, "center": False, "subtitle": None, "body": [], "picture": None,
            "other": 0}
    if hints:  # how the template's own sample slides use this layout
        key = str(layout.part.partname)
        info["sample_title"] = hints.get("title_layout") == key
        info["sample_body"] = hints.get("body_use", {}).get(key, 0)
    for ph in layout.placeholders:
        t = ph.placeholder_format.type
        if t in K["skip"]:
            continue
        if t in K["title"]:
            info["title"] = ph
            info["center"] = info["center"] or t in K["center"]
        elif t in K["subtitle"]:
            info["subtitle"] = ph
        elif t in K["body"]:
            info["body"].append(ph)
        elif t in K["picture"]:
            info["picture"] = ph
        else:
            info["other"] += 1
    info["body"].sort(key=lambda p: ((p.left or 0), (p.top or 0)))
    return info


def _score(kind: str, li: dict) -> float:
    name = li["name"].lower()
    nb, has_t = len(li["body"]), li["title"] is not None
    s = 0.0
    if kind == "title":
        s = (10 if li["center"] else 0) + (5 if "title slide" in name else 0) + (2 if li["subtitle"] else 0)
        s += 6 if li.get("sample_title") else 0
        s += 1 if has_t and nb == 0 and not li["picture"] else 0
    elif kind == "section":
        s = (10 if re.search(r"section|divider|chapter|break|part\b", name) else 0)
        s += (3 if has_t and nb <= 1 and not li["picture"] else 0) - (1 if li["center"] else 0)
    elif kind == "bullets":
        s = (8 if has_t and nb == 1 else 0) + (4 if "title and content" in name or "title, content" in name else 0)
        s -= 3 if li["center"] else 0
        s += min(3, li.get("sample_body") or 0) if s > 0 else 0
    elif kind == "two-column":
        # two text areas side by side (a comparison layout's four, headings over text, would split a column)
        s = (8 if has_t and nb == 2 else (3 if has_t and nb > 2 else 0))
        s += 4 if re.search(r"two[ -]?(content|column|text)|2[ -]?col", name) else 0
        s += 1 if "comparison" in name and nb == 2 else 0
    elif kind == "figure":
        s = (10 if li["picture"] is not None else 0) + (2 if "picture" in name else 0)
        s += 5 if has_t and nb == 0 and li["picture"] is None and not li["center"] else 0
        s += 1 if has_t and nb == 1 and li["picture"] is None else 0
    elif kind == "quote":
        s = (10 if "quote" in name else 0) + (4 if has_t and nb == 0 and not li["center"] else 0)
        s += 2 if "section" in name else 0
    elif kind == "closing":
        s = (10 if any(w in name for w in ("closing", "end", "thank", "question")) else 0)
        s += 5 if li["center"] else 0
    return s


def choose_layouts(prs, master=None, hints: dict | None = None) -> dict:
    """{kind: layout} for each kind of slide, from the template's own layouts (of the master its sample slides use;
    by their placeholders, names and how the sample slides use them), with a fallback: bullets' layout, else any
    layout with a title, else the first."""
    infos = [(l, _layout_info(l, hints)) for l in (master or prs.slide_master).slide_layouts]
    chosen = {}
    for kind in KINDS:
        best = max(infos, key=lambda x: (_score(kind, x[1]), -infos.index(x)), default=None)
        if best and _score(kind, best[1]) > 0:
            chosen[kind] = best[0]
    fallback = chosen.get("bullets") or next((l for l, i in infos if i["title"] is not None), None) or \
        (infos[0][0] if infos else None)
    for kind in KINDS:
        chosen.setdefault(kind, fallback)
    return chosen


def drawn_kinds(prs, master=None) -> tuple:
    """The kinds of slide the app draws itself on this template (under the template's own title, in its colours and
    fonts): always the new kinds (big number, table, process, full picture), plus a comparison when the template has
    no layout with two text areas, and a figure with points beside it (a figure with callouts), since template
    picture layouts hold a caption at most."""
    from . import slides_design as D
    out = list(D.NEW_DRAWN)
    infos = [_layout_info(l) for l in (master or prs.slide_master).slide_layouts]
    if not any(len(i["body"]) >= 2 for i in infos):
        out.append("two-column")
    out.append("figure+")  # a figure slide with points: drawn by the app (see export and preview)
    return tuple(out)


def _drawn(kind: str, s: dict, drawn: tuple, has_fig) -> bool:
    if kind in drawn:
        return True
    return kind == "figure" and "figure+" in drawn and bool(s.get("bullets")) and bool(s.get("figure")) and has_fig(s.get("figure"))


# ---------------------------------------------------------------- the template's look, for the preview
A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
PNS = "{http://schemas.openxmlformats.org/presentationml/2006/main}"
RNS = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"


def _safe_xml(blob: bytes):
    from lxml import etree
    parser = etree.XMLParser(resolve_entities=False, no_network=True, huge_tree=False)
    return etree.fromstring(blob, parser)


def _scheme(prs, master=None) -> tuple[dict, dict]:
    """(theme colours {dk1, lt1, dk2, lt2, accent1..6} as #rrggbb, fonts {major, minor})."""
    from pptx.opc.constants import RELATIONSHIP_TYPE as RT
    colors, fonts = {}, {}
    try:
        theme = _safe_xml((master or prs.slide_master).part.part_related_by(RT.THEME).blob)
    except Exception:
        return colors, fonts
    cs = theme.find(f".//{A}clrScheme")
    if cs is not None:
        for c in cs:
            tag = c.tag.split("}")[1]
            srgb, sysc = c.find(f"{A}srgbClr"), c.find(f"{A}sysClr")
            val = srgb.get("val") if srgb is not None else (sysc.get("lastClr") if sysc is not None else None)
            if val and re.fullmatch(r"[0-9A-Fa-f]{6}", val):
                colors[tag] = "#" + val.lower()
    fs = theme.find(f".//{A}fontScheme")
    if fs is not None:
        for key, tag in (("major", "majorFont"), ("minor", "minorFont")):
            lat = fs.find(f"{A}{tag}/{A}latin")
            if lat is not None and lat.get("typeface"):
                fonts[key] = lat.get("typeface")[:60]
    return colors, fonts


def _fill_color(el, colors: dict) -> str | None:
    """A solid fill's colour (#rrggbb) from a:solidFill, a gradient's first stop, or a scheme colour."""
    if el is None:
        return None
    srgb = el.find(f".//{A}srgbClr")
    if srgb is not None and re.fullmatch(r"[0-9A-Fa-f]{6}", srgb.get("val", "")):
        return "#" + srgb.get("val").lower()
    sc = el.find(f".//{A}schemeClr")
    if sc is not None:
        v = sc.get("val", "")
        v = {"bg1": "lt1", "bg2": "lt2", "tx1": "dk1", "tx2": "dk2"}.get(v, v)
        return colors.get(v)
    return None


def _thumb(blob: bytes, max_w: int = 640) -> str | None:
    """A picture from the template as a small data URL (JPEG, or PNG when it has transparency)."""
    try:
        from PIL import Image
        im = Image.open(io.BytesIO(blob))
        im.load()
        if im.width > max_w:
            im = im.resize((max_w, max(1, round(im.height * max_w / im.width))))
        alpha = im.mode in ("RGBA", "LA") or (im.mode == "P" and "transparency" in im.info)
        buf = io.BytesIO()
        if alpha:
            im.convert("RGBA").save(buf, "PNG", optimize=True)
            mime = "image/png"
        else:
            im.convert("RGB").save(buf, "JPEG", quality=78)
            mime = "image/jpeg"
        if buf.tell() > 400_000:
            return None
        return f"data:{mime};base64," + base64.b64encode(buf.getvalue()).decode()
    except Exception:
        return None


def _background(part, colors: dict) -> dict:
    """{color?, image?} of a master's or layout's own background (None when it inherits)."""
    bg = part.element.find(f"{PNS}cSld/{PNS}bg")
    if bg is None:
        return {}
    out = {}
    blip = bg.find(f".//{A}blip")
    if blip is not None and blip.get(f"{RNS}embed"):
        try:
            img = part.part.related_part(blip.get(f"{RNS}embed")) if hasattr(part, "part") else None
            if img is not None:
                out["image"] = _thumb(img.blob)
        except Exception:
            pass
    col = _fill_color(bg.find(f"{PNS}bgPr"), colors)
    if col is None:
        ref = bg.find(f"{PNS}bgRef")
        col = _fill_color(ref, colors) if ref is not None else None
    if col:
        out["color"] = col
    return {k: v for k, v in out.items() if v}


def _pictures(part, sw: int, sh: int, limit: int = 4) -> list[dict]:
    """Logos and pictures placed on a master or layout (not placeholders), as {x, y, w, h (fractions), src}."""
    out = []
    try:
        for shp in part.shapes:
            if shp.shape_type is None or shp.is_placeholder:
                continue
            if getattr(shp, "image", None) is None:
                continue
            if not (shp.width and shp.height):
                continue
            src = _thumb(shp.image.blob, 480)
            if src:
                out.append({"x": shp.left / sw, "y": shp.top / sh, "w": shp.width / sw, "h": shp.height / sh, "src": src})
            if len(out) >= limit:
                break
    except Exception:
        pass
    return out


def _box(ph, sw: int, sh: int) -> dict | None:
    try:
        if ph is None or ph.width is None or ph.height is None:
            return None
        return {"x": round(ph.left / sw, 4), "y": round(ph.top / sh, 4), "w": round(ph.width / sw, 4),
                "h": round(ph.height / sh, 4)}
    except Exception:
        return None


def _text_style(master, which: str, colors: dict, fonts: dict) -> dict:
    """The master's own title or body text style (first level): colour, bold, font. The preview uses it, so a
    title that the file shows in black, plain, in the theme's font isn't previewed in another colour or bold."""
    P = "{http://schemas.openxmlformats.org/presentationml/2006/main}"
    out: dict = {}
    try:
        st = master.element.find(f".//{P}{which}")
        d = st.find(f"{A}lvl1pPr/{A}defRPr") if st is not None else None
    except Exception:
        d = None
    if d is None:
        return out
    c = _fill_color(d.find(f"{A}solidFill"), colors)
    if c:
        out["color"] = c
    if d.get("b") in ("1", "true"):
        out["bold"] = True
    lat = d.find(f"{A}latin")
    face = lat.get("typeface") if lat is not None else ""
    if face:
        out["font"] = fonts.get("major") if face.startswith("+mj") else fonts.get("minor") if face.startswith("+mn") else face[:60]
    return out


def _lum(hexc: str | None) -> float:
    if not hexc:
        return 1.0
    r, g, b = (int(hexc[i:i + 2], 16) / 255 for i in (1, 3, 5))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def theme(tid: str = "") -> dict:
    """The template's look for the page's preview (an approximation: see static/slides.js)."""
    prs, used = _load(tid)
    sw, sh = int(prs.slide_width), int(prs.slide_height)
    colors, fonts = _scheme(prs)
    master = prs.slide_master
    master_bg = _background(master, colors)
    layouts = choose_layouts(prs)
    kinds = {}
    for kind, layout in layouts.items():
        if layout is None:
            continue
        li = _layout_info(layout)
        bg = _background(layout, colors) or master_bg
        color = bg.get("color") or colors.get("lt1") or "#ffffff"
        dark = _lum(color) < 0.45 and not bg.get("image")
        kinds[kind] = {
            "layout": layout.name, "background": bg, "dark": dark,
            "title": _box(li["title"], sw, sh), "center": li["center"],
            "subtitle": _box(li["subtitle"], sw, sh) or (_box(li["body"][0], sw, sh) if li["body"] and kind != "figure" else None),
            "body": [b for b in (_box(p, sw, sh) for p in li["body"][:2]) if b],
            "picture": _box(li["picture"], sw, sh),
            "pictures": _pictures(layout, sw, sh, 3),
        }
    names = _names()
    # "" is "the default" to the page: the built-in look asked for while an uploaded template is the default is
    # "__none__", so the page doesn't file it under the default's name
    key = used or ("__none__" if tid == "__none__" and default_id() else "")
    return {"template": key, "name": names.get(used, used) if used else "Built-in (plain)", "aspect": sw / sh,
            "colors": colors, "fonts": fonts, "background": master_bg, "pictures": _pictures(master, sw, sh),
            "kinds": kinds, "title_style": _text_style(master, "titleStyle", colors, fonts),
            "body_style": _text_style(master, "bodyStyle", colors, fonts)}


# ---------------------------------------------------------------- making the file
def _set_paragraphs(tf, items: list, size_pt: int | None = None) -> None:
    """Bullets into a text frame: strings are level 0, an inner list is the previous bullet's sub-bullets."""
    from pptx.util import Pt
    tf.clear()
    first = True
    for it in items:
        texts = [(it, 0)] if isinstance(it, str) else [(t, 1) for t in it]
        for text, level in texts:
            p = tf.paragraphs[0] if first else tf.add_paragraph()
            first = False
            p.text = text
            p.level = level
            if size_pt:
                for r in p.runs:
                    r.font.size = Pt(size_pt)


def _autofit(tf) -> None:
    """Ask PowerPoint to shrink text that doesn't fit instead of letting it overflow (python-pptx puts the
    setting where the file format wants it, so PowerPoint never offers to repair the file)."""
    from pptx.enum.text import MSO_AUTO_SIZE
    try:
        tf.auto_size = MSO_AUTO_SIZE.TEXT_TO_FIT_SHAPE
    except Exception:
        pass


def _type_runs(tf, spec: dict, theme_size: float) -> None:
    """A text frame in the user's font and size (app/slidetype.py); a size asked for is never shrunk by PowerPoint."""
    from pptx.util import Pt
    from pptx.dml.color import RGBColor
    from pptx.enum.text import MSO_AUTO_SIZE
    from .slidetype import wanted
    if tf is None or not spec:
        return
    size = wanted({"k": spec}, "k", theme_size)
    for p in tf.paragraphs:
        runs = p.runs
        for r in runs:
            if spec.get("font"):
                r.font.name = spec["font"]
            if size:
                r.font.size = Pt(size * (0.86 if p.level else 1))
            if "bold" in spec:
                r.font.bold = spec["bold"]
            if spec.get("color"):
                r.font.color.rgb = RGBColor.from_string(spec["color"].lstrip("#"))
    if size:
        try:
            tf.auto_size = MSO_AUTO_SIZE.NONE
        except Exception:
            pass


def _type_template_slide(slide, kind: str, title_ph, sub_ph, bodies: list, foot_tf, typ: dict, s: dict,
                         sizes: dict | None = None) -> None:
    """The user's type on a template slide's own placeholders: its title, subtitle, text boxes and footer. Only
    what was asked for changes; "bigger" scales the template's own size (sizes: {shape id: the size it inherits})."""
    from .slidetype import ALL, DEFAULT_PT
    sizes = sizes or {}
    def spec(k):
        return {**(typ.get(ALL) or {}), **(typ.get(k) or {})}
    base = lambda ph, k: sizes.get(ph.shape_id) or DEFAULT_PT[k]
    big = kind in ("title", "section", "closing")
    if title_ph is not None and title_ph.has_text_frame:
        k = "title" if big else "heading"
        _type_runs(title_ph.text_frame, spec(k), base(title_ph, k))
    if sub_ph is not None and sub_ph.has_text_frame:
        _type_runs(sub_ph.text_frame, spec("subtitle"), base(sub_ph, "subtitle"))
    for b in bodies:
        if getattr(b, "has_text_frame", False) and b.text_frame.text.strip():
            cap = (s.get("caption") or "").strip()
            k = "caption" if cap and b.text_frame.text.strip() == cap else ("subtitle" if big else "body")
            _type_runs(b.text_frame, spec(k), base(b, k))
    for sh in slide.shapes:  # boxes the export added itself (a caption, two columns without placeholders)
        if sh.has_text_frame and sh not in bodies and sh is not title_ph and sh is not sub_ph and sh.text_frame is not foot_tf \
                and not sh.is_placeholder and sh.text_frame.text.strip():
            cap = (s.get("caption") or "").strip()
            if cap and sh.text_frame.text.strip() == cap:
                _type_runs(sh.text_frame, spec("caption"), DEFAULT_PT["caption"])
    if foot_tf is not None:
        _type_runs(foot_tf, spec("footer"), DEFAULT_PT["footer"])


def _remove(shape) -> None:
    el = shape._element
    el.getparent().remove(el)


def _fit_picture(slide, blob: bytes, box: tuple[int, int, int, int]):
    """A picture fitted inside box (left, top, width, height), centred, keeping its proportions."""
    from PIL import Image
    im = Image.open(io.BytesIO(blob))
    iw, ih = im.size
    left, top, w, h = box
    k = min(w / iw, h / ih)
    pw, ph = int(iw * k), int(ih * k)
    return slide.shapes.add_picture(io.BytesIO(blob), left + (w - pw) // 2, top + (h - ph) // 2, pw, ph)


def _decode_figure(data: str) -> bytes | None:
    m = re.match(r"^data:image/(png|jpeg);base64,(.+)$", data or "", re.S)
    if not m:
        return None
    try:
        raw = base64.b64decode(m.group(2), validate=True)
    except ValueError:
        return None
    if len(raw) > MAX_FIGURE or not (raw.startswith(b"\x89PNG") or raw.startswith(b"\xff\xd8")):
        return None
    return raw


# ---------------------------------------------------------------- built-in themes (app/slides_design.py)
def _project_theme(outline: dict | None) -> str:
    """The slide theme of a locked project style (app/looks.py) for a deck with no look of its own, else ""."""
    from . import looks
    p = looks.project()
    return p["theme"] if p and p["theme"] and not (outline or {}).get("look") else ""


def resolve(tid: str = "", outline: dict | None = None) -> tuple[str, str]:
    """("theme", "lab") for a built-in theme, ("template", id) for an uploaded template. "" is the default (your
    default template, else the theme that suits the deck: slides_design.theme_for, Lab when nothing says);
    "__none__" (the built-in look, from before the themes) is Lab."""
    from . import slides_design as D
    k = D.theme_key(tid)
    if k:
        return "theme", k
    if tid == "@auto":  # the built-in theme the deck and your Style choose, even with a default template (Settings)
        return "theme", D.theme_for(outline or {})
    if tid and tid != "__none__" and _path(tid):
        return "template", tid
    if not tid and _project_theme(outline):  # a locked project style comes before your default template
        return "theme", _project_theme(outline)
    if (not tid) and default_id():
        return "template", default_id()
    if not tid and outline:
        return "theme", D.theme_for(outline)
    return "theme", D.DEFAULT_THEME


def _brand_for(want: str) -> tuple[str, bool]:
    """(the look without your style, whether your style is on): "@lab+you" is Lab in your style; with nothing
    picked, your style is on when you asked for it on new decks (and it has something in it)."""
    base, brand = split_brand(want)
    if not want and not default_id():
        st = load_style()
        brand = bool(st.get("default") and st.get("set"))
    return base, brand


def _rgb(hexc: str):
    from pptx.dml.color import RGBColor
    return RGBColor.from_string(hexc.lstrip("#").upper())


def _bullet_xml(p, char: str | None, numbered: bool, level: int, size: float, start: int = 1) -> None:
    """A real PowerPoint bullet (hanging indent) on paragraph p. start: the number a numbered list goes on from."""
    from pptx.oxml.ns import qn
    from pptx.util import Pt
    pPr = p._p.get_or_add_pPr()
    for tag in ("a:buNone", "a:buChar", "a:buAutoNum", "a:buFont"):
        for el in pPr.findall(qn(tag)):
            pPr.remove(el)
    if not char and not numbered:
        # after the spacing elements, the order the schema wants (PowerPoint ignores spacing written after it)
        at = max([list(pPr).index(el) + 1 for tag in ("a:lnSpc", "a:spcBef", "a:spcAft") for el in pPr.findall(qn(tag))] or [0])
        pPr.insert(at, pPr.makeelement(qn("a:buNone"), {}))
        return
    hang = int(Pt(size * 1.05))
    pPr.set("marL", str(hang + int(Pt(18)) * level))
    pPr.set("indent", str(-hang))
    if numbered:
        pPr.append(pPr.makeelement(qn("a:buAutoNum"), {"type": "arabicPeriod", **({"startAt": str(int(start))} if start > 1 else {})}))
    else:
        pPr.append(pPr.makeelement(qn("a:buChar"), {"char": char}))


def _more_stops(sp, colours: list[str]) -> None:
    """Extra gradient stops between the first and the last, evenly spaced (python-pptx makes only two)."""
    from pptx.oxml.ns import qn
    gs_lst = sp._element.spPr.find(qn("a:gradFill")).find(qn("a:gsLst"))
    stops = gs_lst.findall(qn("a:gs"))
    last = stops[-1]
    n = len(colours) + 1
    for i, c in enumerate(colours, start=1):
        gs = gs_lst.makeelement(qn("a:gs"), {"pos": str(int(round(i / n * 100000)))})
        clr = gs.makeelement(qn("a:srgbClr"), {"val": c.lstrip("#").upper()})
        gs.append(clr)
        last.addprevious(gs)


def _round_caps(sp) -> None:
    """Round ends and joins on a drawn stroke (icons and chalk lines look drawn, not cut)."""
    from pptx.oxml.ns import qn
    ln = sp._element.spPr.find(qn("a:ln"))
    if ln is None:
        return
    ln.set("cap", "rnd")
    if ln.find(qn("a:round")) is None:
        ln.append(ln.makeelement(qn("a:round"), {}))


def _as_slide_number(run) -> None:
    """A run of text as PowerPoint's slide-number field, in the run's own font, size and colour: the number follows
    the slide when the deck is reordered (the text it holds is the number at the time of saving)."""
    from pptx.oxml.ns import qn
    r = run._r
    fld = r.makeelement(qn("a:fld"), {"id": "{B6F15528-21DE-4FAA-801E-634DDDAF4B2B}", "type": "slidenum"})
    for child in list(r):  # a:rPr then a:t, the order a field wants too
        fld.append(child)
    r.getparent().replace(r, fld)


def _notes_text(notes: str) -> str:
    """Speaker notes are plain text: an equation in them (a point moved there whole) as readable characters."""
    from . import slides_math as Mx
    return Mx.plain_text(notes)


def _single_spacing(font: str, bold: bool = False) -> float:
    """A font's single line spacing as a multiple of its size (1.2 when the font can't be read here)."""
    from . import slides_fonts as Fo
    try:
        return Fo.line_height(font, bold) or 1.2
    except Exception:
        return 1.2


def _draw(slide, prims: list[dict], sw: int, sh: int, figs: dict) -> list:
    """Drawing primitives (app/slides_design.py) as PowerPoint shapes, text, pictures and tables. Returns
    [(primitive, the element it became on the slide)] for those that became one."""
    from pptx.enum.shapes import MSO_CONNECTOR, MSO_SHAPE
    from pptx.enum.text import MSO_ANCHOR, PP_ALIGN, MSO_AUTO_SIZE
    from pptx.enum.dml import MSO_LINE_DASH_STYLE
    from pptx.util import Emu, Pt
    from . import slides_fonts as Fo
    from . import slides_math as Mx
    kz = (sw / 12700) / 960  # sizes are points on a 960 pt wide slide: a 4:3 template's slide is narrower
    kz = 1.0 if abs(kz - 1) < 0.002 else kz  # 13.333 in is 960 pt
    Pz = lambda v: Pt(round(v * kz, 2))
    X = lambda f: Emu(int(round(f * sw)))
    Y = lambda f: Emu(int(round(f * sh)))
    align = {"l": PP_ALIGN.LEFT, "c": PP_ALIGN.CENTER, "r": PP_ALIGN.RIGHT}
    anchor = {"t": MSO_ANCHOR.TOP, "m": MSO_ANCHOR.MIDDLE, "b": MSO_ANCHOR.BOTTOM}
    tree = slide.shapes._spTree
    made: list = []
    last, count = None, len(tree)
    for pr in list(prims) + [None]:
        if last is not None and len(tree) > count:  # what the primitive before this one became
            made.append((last, tree[-1]))
        last, count = pr, len(tree)
        if pr is None:
            break
        t = pr.get("type")
        if t in ("rect", "oval"):
            shape_t = MSO_SHAPE.OVAL if t == "oval" else (MSO_SHAPE.ROUNDED_RECTANGLE if pr.get("radius") else MSO_SHAPE.RECTANGLE)
            sp = slide.shapes.add_shape(shape_t, X(pr["x"]), Y(pr["y"]), max(X(pr["w"]), 1), max(Y(pr["h"]), 1))
            if shape_t == MSO_SHAPE.ROUNDED_RECTANGLE:
                try:
                    sp.adjustments[0] = min(0.5, float(pr["radius"]))
                except Exception:
                    pass
            if pr.get("fill") and pr.get("grad"):  # a gentle two-stop gradient (the preview draws the same)
                sp.fill.gradient()
                sp.fill.gradient_angle = float(pr["grad"].get("angle") or 0)
                stops = sp.fill.gradient_stops
                stops[0].color.rgb, stops[0].position = _rgb(pr["fill"]), 0.0
                stops[1].color.rgb, stops[1].position = _rgb(pr["grad"]["to"]), 1.0
                more = [c for c in (pr["grad"].get("stops") or [])][1:-1]
                if more:  # three or more colours, evenly spaced (Gradient's violet, blue, teal)
                    _more_stops(sp, more)
            elif pr.get("fill"):
                sp.fill.solid()
                sp.fill.fore_color.rgb = _rgb(pr["fill"])
                if pr.get("alpha") is not None:  # a translucent shape: <a:alpha> on its colour (the preview's opacity)
                    from pptx.oxml.ns import qn
                    clr = sp._element.spPr.find(qn("a:solidFill")).find(qn("a:srgbClr"))
                    clr.append(clr.makeelement(qn("a:alpha"), {"val": str(int(round(float(pr["alpha"]) * 100000)))}))
            else:
                sp.fill.background()
            if pr.get("line"):
                sp.line.color.rgb = _rgb(pr["line"])
                sp.line.width = Pz(pr.get("lw") or 0.75)
            else:
                sp.line.fill.background()
            sp.shadow.inherit = False
            if sp.has_text_frame:
                sp.text_frame.text = ""
        elif t == "poly":  # icons and hand-drawn strokes (app/slides_design.py _poly): a freeform shape
            pts = pr.get("pts") or []
            if len(pts) < 2:
                continue
            fb = slide.shapes.build_freeform(X(pts[0][0]), Y(pts[0][1]), scale=1.0)
            fb.add_line_segments([(X(px), Y(py)) for px, py in pts[1:]], close=bool(pr.get("closed")))
            sp = fb.convert_to_shape()
            if pr.get("fill"):
                sp.fill.solid()
                sp.fill.fore_color.rgb = _rgb(pr["fill"])
                if pr.get("alpha") is not None:
                    from pptx.oxml.ns import qn
                    clr = sp._element.spPr.find(qn("a:solidFill")).find(qn("a:srgbClr"))
                    clr.append(clr.makeelement(qn("a:alpha"), {"val": str(int(round(float(pr["alpha"]) * 100000)))}))
            else:
                sp.fill.background()
            if pr.get("line"):
                sp.line.color.rgb = _rgb(pr["line"])
                sp.line.width = Pz(pr.get("lw") or 1)
                _round_caps(sp)
            else:
                sp.line.fill.background()
            sp.shadow.inherit = False
        elif t == "line":
            ln = slide.shapes.add_connector(MSO_CONNECTOR.STRAIGHT, X(pr["x1"]), Y(pr["y1"]), X(pr["x2"]), Y(pr["y2"]))
            ln.line.color.rgb = _rgb(pr["color"])
            ln.line.width = Pz(pr.get("lw") or 1)
            if pr.get("dash"):
                ln.line.dash_style = MSO_LINE_DASH_STYLE.DASH
        elif t == "text":
            tb = slide.shapes.add_textbox(X(pr["x"]), Y(pr["y"]), max(X(pr["w"]), 1), max(Y(pr["h"]), 1))
            tf = tb.text_frame
            maths: list = []
            tf.word_wrap = True
            tf.margin_left = tf.margin_right = tf.margin_top = tf.margin_bottom = 0
            tf.vertical_anchor = anchor.get(pr.get("valign", "t"), MSO_ANCHOR.TOP)
            for i, para in enumerate(pr.get("paras") or []):
                p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
                p._p.get_or_add_pPr()  # first in the paragraph, before any equation (written after one it is ignored)
                face = para.get("font") or "Calibri"
                r = None
                look = {"size": round(para["size"] * kz, 2), "color": para.get("color") or "#000000",
                        "bold": bool(para.get("bold")), "italic": bool(para.get("italic")), "align": para.get("align", "l")}
                text = para.get("text", "").replace("\n", " ")
                # text, and its equations as PowerPoint's own maths (app/slides_math.py)
                pieces = Mx.split(text) if para.get("segs") else [("t", text)]
                if para.get("segs") and not para.get("display") and not any(k == "t" and v.strip() for k, v in pieces):
                    # an equation alone in a paragraph is set by PowerPoint as a displayed one (centred, in the
                    # large style): a run of no width after it keeps it in the line, as the layout measured it
                    pieces = pieces + [("t", "\u200b")]
                for kind, piece in pieces:
                    if kind != "t":
                        maths.append(_add_math(p._p, piece, kind == "d", face, look))
                        continue
                    # one run, or several where a symbol is set in the symbols font (app/slides_fonts.py runs)
                    for seg, fam in Fo.runs(piece, face):
                        run = p.add_run()
                        run.text = seg
                        f = run.font
                        f.size = Pz(para["size"])
                        f.name = fam
                        f.bold = bool(para.get("bold"))
                        f.italic = bool(para.get("italic"))
                        f.color.rgb = _rgb(para.get("color") or "#000000")
                        r = r or run
                p.alignment = align.get(para.get("align", "l"), PP_ALIGN.LEFT)
                # the line pitch the layout measured and the preview draws (the size times "line"). PowerPoint's
                # spacing is a multiple of the font's own line height (Source Sans 3 1.33, Arial 1.15), so it is
                # divided out
                p.line_spacing = round(float(para.get("line") or 1.15) / _single_spacing(face, bool(para.get("bold"))), 3)
                p.space_after = Pz(para.get("after") or 0)
                if para.get("display"):
                    # an equation on a line of its own: its own height (never a share of it), with the room the
                    # layout measured above and below (app/slides_math.py display_height)
                    pad = Mx.DISPLAY_PAD * para["size"] / 2
                    p.line_spacing = 1.0
                    p.space_before = Pz(pad)
                    p.space_after = Pz((para.get("after") or 0) + pad)
                b = para.get("bullet")
                _bullet_xml(p, None if not b or re.match(r"^\d+\.$", b) else b, bool(b and re.match(r"^\d+\.$", b)),
                            int(para.get("level") or 0), para["size"] * kz, int(para.get("start") or 1))
                if para.get("field") == "slidenum" and r is not None:
                    _as_slide_number(r)
            if pr.get("fit"):  # the text was too long even at the smallest size: let PowerPoint shrink it
                try:
                    tf.auto_size = MSO_AUTO_SIZE.TEXT_TO_FIT_SHAPE
                except Exception:
                    pass
            _math_shape(tb._element, maths)
        elif t == "pic":
            blob = _decode_figure(figs.get(str(pr.get("figure")), ""))  # "logo": your style's logo
            model = _chart_model(figs, pr.get("figure"), pr.get("chart_as")) if blob is not None else None
            if model is not None:
                # a chart PowerPoint has of its own (app/slides_chart.py): a real chart, where its picture would be
                from . import slides_chart as Ch
                try:
                    Ch.add(slide, model, _contain(blob, (X(pr["x"]), Y(pr["y"]), X(pr["w"]), Y(pr["h"]))),
                           figs.get(CHART_LOOK), name=f"Figure {pr['figure']}", alt=pr.get("alt") or "")
                    _chart_made(figs, pr.get("figure"))
                    blob = None
                except Exception as e:  # noqa: BLE001 (the picture instead: the deck is still made)
                    print(f"[research_brain] slides: figure {pr.get('figure')} stays a picture: {applog.why(e)}")
            if blob is not None:
                pic = _fit_picture(slide, blob, (X(pr["x"]), Y(pr["y"]), X(pr["w"]), Y(pr["h"])))
                if str(pr.get("figure")).isdigit():
                    _name_figure(pic, pr["figure"], pr.get("alt") or "")
                elif pr.get("role") == "logo":
                    _alt(pic, "Logo")
        elif t == "table":
            cols, rows = pr.get("columns") or [], pr.get("rows") or []
            n = max(1, len(cols))
            gf = slide.shapes.add_table(len(rows) + 1, n, X(pr["x"]), Y(pr["y"]), X(pr["w"]), Y(pr["h"]))
            tbl = gf.table
            tbl.first_row = True
            tbl.horz_banding = False
            # as measured (app/slides_design.py table_layout): each column as wide as what it holds, each row as
            # tall as its lines, numeric columns flush right, the one emphasised row in bold on a tint
            widths, heights = pr.get("widths") or [], pr.get("heights") or []
            if len(widths) == n:
                for c_i, f in enumerate(widths):
                    tbl.columns[c_i].width = Emu(int(round(f * pr["w"] * sw)))
            if len(heights) == len(rows) + 1:
                for r_i, f in enumerate(heights):
                    tbl.rows[r_i].height = Y(f)
            aligns, emph = pr.get("align") or [], int(pr.get("emph") or 0)
            # "No Style, No Grid": without it PowerPoint (and Keynote) draw the default style's white grid lines,
            # which the preview doesn't have; the borders below are the only lines
            from pptx.oxml.ns import qn
            _tsid = tbl._tbl.tblPr.find(qn("a:tableStyleId"))
            if _tsid is None:
                _tsid = tbl._tbl.tblPr.makeelement(qn("a:tableStyleId"), {})
                tbl._tbl.tblPr.append(_tsid)
            _tsid.text = "{2D5ABB26-0587-4C30-8999-92F81FD0307C}"
            tmaths: list = []
            for r_i, row in enumerate([cols] + rows):
                for c_i in range(n):
                    cell = tbl.cell(r_i, c_i)
                    cell.text = ""
                    cell.text_frame.paragraphs[0]._p.get_or_add_pPr()  # before any equation
                    strong = bool(emph) and r_i == emph
                    ctext = str(row[c_i]) if c_i < len(row) else ""
                    look = {"size": round(pr["size"] * kz, 2), "color": pr["head_color"] if r_i == 0 else pr["ink"],
                            "bold": r_i == 0 or strong, "italic": False, "align": "l"}
                    cpieces = Mx.split(ctext) if f"{r_i}_{c_i}" in (pr.get("segs") or {}) else [("t", ctext)]
                    if any(k != "t" for k, _ in cpieces) and not any(k == "t" and v.strip() for k, v in cpieces):
                        cpieces = cpieces + [("t", "\u200b")]  # an equation alone stays in the line (see the text boxes)
                    for kind, piece in cpieces:
                        if kind != "t":
                            tmaths.append(_add_math(cell.text_frame.paragraphs[0]._p, piece, False, pr.get("font") or "Calibri", look))
                            continue
                        for seg, fam in Fo.runs(piece, pr.get("font") or "Calibri"):
                            run = cell.text_frame.paragraphs[0].add_run()
                            run.text = seg
                            run.font.name = fam
                    cell.margin_left = cell.margin_right = Pt(8)
                    cell.margin_top = cell.margin_bottom = Pt(4)
                    cell.vertical_anchor = MSO_ANCHOR.MIDDLE
                    cell.fill.solid()
                    strong = bool(emph) and r_i == emph
                    own = (pr.get("cells") or {}).get(f"{r_i}_{c_i}") or {}  # a priority cell: its level's colour
                    cell.fill.fore_color.rgb = _rgb(own.get("fill") or (pr["head_fill"] if r_i == 0 else pr.get("emph_fill") or pr["stripe"] if strong
                                                    else (pr["stripe"] if r_i % 2 == 0 else pr.get("base") or "#FFFFFF")))
                    _cell_rules(cell, pr.get("rule"))
                    for p in cell.text_frame.paragraphs:
                        if c_i < len(aligns) and aligns[c_i] == "r":
                            p.alignment = PP_ALIGN.RIGHT
                        for run in p.runs:
                            run.font.size = Pz(pr["size"])
                            run.font.bold = r_i == 0 or strong or bool(own)
                            run.font.color.rgb = _rgb(own.get("color") or (pr["head_color"] if r_i == 0 else pr["ink"]))
            _math_shape(gf._element, tmaths, table=True)
    return made


P15_NS = "http://schemas.microsoft.com/office/powerpoint/2012/main"

# ---------------------------------------------------------------- charts as PowerPoint charts (app/slides_chart.py)
# The figures handed to a deck may hold, beside each figure's picture, the charts PowerPoint can hold as its own:
# figs[CHARTS] = {"3": the chart as app/slides_chart.py read() gives it}, figs[CHART_LOOK] the deck's colours and
# font for them, figs[CHARTS_AS] "pictures" when the deck keeps every chart a picture, figs[CHARTS_MADE] the
# numbers of the figures that became charts (filled in as the deck is made).
CHARTS, CHART_LOOK, CHARTS_AS, CHARTS_MADE = "charts", "charts:look", "charts:as", "charts:made"
CHART_CHOICES = ("editable", "pictures")


def _chart_model(figs: dict, n, slide_says=None):
    """The chart figure n is, when it is to be a PowerPoint chart on this slide; else None (its picture)."""
    models = figs.get(CHARTS)
    if not isinstance(models, dict) or str(n) not in models:
        return None
    want = slide_says if slide_says in CHART_CHOICES else figs.get(CHARTS_AS) or "editable"
    return models[str(n)] if want == "editable" else None


def _chart_made(figs: dict, n) -> None:
    made = figs.get(CHARTS_MADE)
    if isinstance(made, list) and str(n) not in made:
        made.append(str(n))


def chart_models(charts: dict | None) -> tuple[dict, dict]:
    """({figure number: the chart for PowerPoint}, {figure number: why it stays a picture}) from the chart blocks
    the page sent ({"1": the block's text})."""
    from . import slides_chart as Ch
    models, why = {}, {}
    for k, src in list((charts or {}).items())[:30]:
        if not isinstance(src, str) or len(src) > MAX_FIGURE:
            continue
        try:
            models[str(k)] = Ch.read(src)
        except Ch.NotNative as e:
            why[str(k)] = str(e)
        except Exception as e:  # noqa: BLE001 (a block the reader trips on: its picture)
            why[str(k)] = "a chart the app could not read"
            print(f"[research_brain] slides: chart {k} was not read for PowerPoint: {applog.why(e)}")
    return models, why


def _theme_chart_look(t: dict) -> dict:
    """A built-in theme's colours and font for a chart, as the page draws the chart in that theme
    (static/slides.js figTheme)."""
    return {"accent": t["accent"], "accent2": t.get("accent2") or t["accent"], "ink": t["ink"], "muted": t["muted"],
            "rule": t["rule"], "grid": t["surface"], "bg": t["bg"], "font": t["body"][0], "scheme": True, "fill": ""}


def _add_math(p_el, latex: str, display: bool, face: str, look: dict) -> tuple:
    """One equation in a paragraph, as PowerPoint writes it (<a14:m>, app/slides_math.py). Returns what
    _math_shape() needs to write the same paragraph for a reader without it."""
    from lxml import etree
    from pptx.oxml.ns import qn
    from . import slides_math as Mx
    # not bold even in a bold title: the preview's renderer sets maths in its own weight, and so does LaTeX
    el = etree.fromstring(Mx.omml(latex, look["size"], look["color"], display, False, look.get("align", "c")))
    end = p_el.find(qn("a:endParaRPr"))
    if end is not None:
        end.addprevious(el)
    else:
        p_el.append(el)
    return el, Mx.T.math(latex), face, look


def _math_shape(shape_el, maths: list, table: bool = False) -> None:
    """A shape (a text box, a table) with equations in it, wrapped as PowerPoint does: mc:AlternateContent with the
    shape as it is for a reader that knows Office 2010 maths (PowerPoint), and a copy for one that does not
    (Keynote, older readers), where each equation is a run of readable characters ("σⱼ ≈ 10⁻¹⁷") in the text's own
    font, size and colour. Without the copy such a reader shows nothing where the equation is.

    Keynote does read these equations in a text box and sets them itself, but it drops every equation in a table
    cell (the cell is left empty). So a table asks for more than Keynote says it knows (PowerPoint 2013's own
    namespace as well): PowerPoint takes the table with its real maths, Keynote the copy with readable characters."""
    if not maths:
        return
    import copy
    from lxml import etree
    from pptx.oxml.ns import qn
    from . import slides_fonts as Fo
    from . import slides_math as Mx
    parent = shape_el.getparent()
    if parent is None:
        return
    tag = "{%s}m" % Mx.A14_NS
    fallback = copy.deepcopy(shape_el)
    for el, (_, plain, face, look) in zip(list(fallback.iter(tag)), maths):
        at = el
        for seg, fam in Fo.runs(plain, face):
            r = etree.Element(qn("a:r"))
            rpr = etree.SubElement(r, qn("a:rPr"), lang="en-US", sz=str(int(round(look["size"] * 100))),
                                   b="1" if look.get("bold") else "0", i="1" if look.get("italic") else "0")
            fill = etree.SubElement(rpr, qn("a:solidFill"))
            etree.SubElement(fill, qn("a:srgbClr"), val=str(look["color"]).lstrip("#").upper()[:6])
            etree.SubElement(rpr, qn("a:latin"), typeface=fam)
            etree.SubElement(r, qn("a:t")).text = seg
            at.addnext(r)
            at = r
        el.getparent().remove(el)
    more = (f' xmlns:p15="{P15_NS}"', " p15") if table else ("", "")
    alt = etree.fromstring(f'<mc:AlternateContent xmlns:mc="{Mx.MC_NS}" xmlns:a14="{Mx.A14_NS}"{more[0]}>'
                           f'<mc:Choice Requires="a14{more[1]}"/><mc:Fallback/></mc:AlternateContent>')
    parent.replace(shape_el, alt)
    alt[0].append(shape_el)
    alt[1].append(fallback)


def _math_flat(outline: dict) -> dict:
    """The outline with every equation as readable characters: a deck made from an uploaded template sets its text
    in the template's own placeholders, as plain text (each slide that had maths says so on its score)."""
    from . import slides_math as Mx
    def flat(v, hit):
        if isinstance(v, str):
            if Mx.has(v) and Mx.has_math(v):
                hit.append(1)
                return Mx.plain_text(v)
            return v
        if isinstance(v, list):
            return [flat(x, hit) for x in v]
        if isinstance(v, dict):
            return {k: flat(x, hit) for k, x in v.items()}
        return v
    slides = []
    for sl in outline.get("slides") or []:
        hit: list = []
        new = flat(sl, hit)
        if hit and isinstance(new, dict):
            new["math_plain"] = sorted(set(list(new.get("math_plain") or []) + ["template"]))
        slides.append(new)
    return {**outline, "slides": slides}


def _cell_rules(cell, rule) -> None:
    """A table cell's borders as the preview draws them: a thin rule below (0.75 pt), none at the sides or top.
    Written in the order the schema wants (lnL, lnR, lnT, lnB before the fill), so PowerPoint opens the file."""
    from lxml import etree
    from pptx.oxml.ns import qn
    tcPr = cell._tc.get_or_add_tcPr()
    for tag in ("a:lnL", "a:lnR", "a:lnT", "a:lnB"):
        for old in tcPr.findall(qn(tag)):
            tcPr.remove(old)
    lines = []
    for tag in ("a:lnL", "a:lnR", "a:lnT", "a:lnB"):
        if tag == "a:lnB" and rule:
            ln = etree.SubElement(tcPr, qn(tag), w="9525")
            fill = etree.SubElement(ln, qn("a:solidFill"))
            etree.SubElement(fill, qn("a:srgbClr"), val=str(rule).lstrip("#").upper()[:6])
        else:
            ln = etree.SubElement(tcPr, qn(tag), w="0")
            etree.SubElement(ln, qn("a:noFill"))
        lines.append(ln)
    for i, ln in enumerate(lines):  # first in tcPr, before the cell's fill
        tcPr.remove(ln)
        tcPr.insert(i, ln)


def _notes(slide, s: dict, label) -> None:
    """A slide's speaker notes: what to say, and its sources."""
    cites = [label(c) for c in s.get("cite") or []]
    notes = _notes_text(s.get("notes") or "")
    if notes or cites:
        slide.notes_slide.notes_text_frame.text = "\n\n".join(x for x in (notes, ("Sources: " + "; ".join(cites)) if cites else "") if x)


def _theme_deck(outline: dict, key: str, figs: dict, label, brand: bool = False) -> "object":
    """A deck in a built-in theme (in your style when brand). The theme is made into a template first (a slide
    master and a slide layout for each kind of slide, app/slides_master.py); every slide then stands on its layout,
    its title, text and figure in the layout's placeholders, and what else app/slides_design.py draws on it."""
    from . import slides_design as D
    from . import slides_master as Mt
    planned = D.plan(outline, label, auto_structure=not outline.get("as_is"))
    have = lambda n: _decode_figure(figs.get(str(n), "")) is not None
    def aspect(n):  # from the picture itself, as the preview measured it on the page
        blob = _decode_figure(figs.get(str(n), ""))
        if blob is None:
            return None
        from PIL import Image
        w, h = Image.open(io.BytesIO(blob)).size
        return w / h if h else None
    style = load_style() if brand else {}
    tdict = branded_theme(key, style) if brand else None
    typ = deck_type(outline)
    decks = D.render_deck(planned, key, label, have, fig_aspect=aspect, theme=tdict, typ=typ)
    if brand:
        logo = {"url": "", "aspect": _logo_aspect()} if style.get("logo") else None
        if logo:
            figs = {**figs, "logo": _logo_data_url()}
        _brand_prims(planned, decks, tdict, style, logo)
    t = tdict or D.THEMES.get(key) or D.THEMES[D.DEFAULT_THEME]
    if CHARTS in figs:
        figs[CHART_LOOK] = _theme_chart_look(t)
    tpl = Mt.Template(t, _draw, typ, name=(D.THEMES.get(key) or t).get("name") or "")
    tpl.plan(decks)
    prs = tpl.prs
    for i, (s, prims) in enumerate(zip(planned, decks)):
        slide, _lay = tpl.add_slide(prims, figs, i + 1)
        _notes(slide, s, label)
    prs._rb_faces = tpl.faces  # the fonts its text is set in (a placeholder's are named on its layout)
    prs._rb_scheme = (tpl.head, tpl.body)  # the heading and body font of its theme part
    try:
        prs.core_properties.title = outline.get("title") or ""
    except Exception:
        pass
    return prs


_last_export = threading.local()  # what export() has to say about the file it just made (this request's thread)


def export_font_note() -> str:
    """After export(), on the same thread: "" when every font of the deck is embedded in the file, else the sentence
    the page shows (which fonts the deck uses that are not in the file)."""
    return getattr(_last_export, "font_note", "") or ""


def _embed_fonts(prs, key: str, brand: bool = False) -> str:
    """The app's own fonts in a built-in theme's deck: named in the theme's font scheme (what text typed in
    PowerPoint gets), described on every run (PANOSE and pitch, so a computer without them picks a close font) and
    embedded in the file. Returns the note for the page: "" when every font the deck names is in the file."""
    from . import slides_design as D, slides_fonts as Fo
    try:
        t = branded_theme(key) if brand else (D.THEMES.get(key) or D.THEMES[D.DEFAULT_THEME])
        head, body = getattr(prs, "_rb_scheme", None) or (t["head"][0], t["body"][0])
        Fo.scheme(prs, head, body)
    except Exception as e:
        print(f"[research_brain] slides: the theme's font scheme was not set: {applog.why(e)}")
    used: dict = {}
    try:
        used = Fo.faces_used(prs)
        for name, faces in (getattr(prs, "_rb_faces", None) or {}).items():
            used.setdefault(name, set()).update(faces)
        Fo.describe(prs)
        Fo.embed(prs, used)
    except Exception as e:  # the deck is still made, with the fonts named: the page says they are not in the file
        print(f"[research_brain] slides: fonts were not embedded: {applog.why(e)}")
    try:
        return Fo.export_note(Fo.not_embedded(prs, used or None))
    except Exception:
        return ""


def export_chart_note() -> str:
    """After export(), on the same thread: which charts of the deck are PowerPoint's own charts and which stay
    pictures, as a sentence for the page ("" when the deck shows no chart of the answer)."""
    return getattr(_last_export, "chart_note", "") or ""


def export_link_note() -> str:
    """After export(), on the same thread: what the template links to that was left out of the deck (link_note)."""
    return getattr(_last_export, "link_note", "") or ""


def _chart_note(figs: dict, why: dict, outline: dict) -> str:
    made = sorted(figs.get(CHARTS_MADE) or [], key=lambda k: int(k) if k.isdigit() else 0)
    shown = {str(s.get("figure")) for s in outline.get("slides") or [] if s.get("layout") in ("figure", "image") and s.get("figure")}
    kept = {k: v for k, v in why.items() if k in shown}
    parts = []
    if made:
        parts.append(f"{len(made)} chart{'s are' if len(made) != 1 else ' is'} editable in PowerPoint (click one, then Edit Data).")
    if kept:
        parts.append("; ".join(f"Figure {k} stays a picture ({v})" for k, v in sorted(kept.items())) + ".")
    return " ".join(parts)


def export(outline: dict, tid: str = "", figures: dict | None = None, cite_label=None,
           charts: dict | None = None) -> tuple[bytes, str]:
    """(.pptx bytes, file name) for a normalized outline: in a built-in theme (drawn by app/slides_design.py), or
    from an uploaded template's own layouts (with the same planning, fitting and new kinds of slide). `charts` are
    the chart blocks of the figures ({"1": the block's text}): those PowerPoint has of its own become real charts
    there (app/slides_chart.py), unless the deck or the slide keeps them pictures."""
    figs = {str(k): v for k, v in (figures or {}).items()}
    outline, papers = with_paper_figures(outline)
    figs.update(_paper_pictures(papers))
    why: dict = {}
    _last_export.chart_note = _last_export.link_note = ""
    if charts:
        figs[CHARTS], why = chart_models(charts)
        figs[CHARTS_AS] = outline.get("charts") or "editable"
        figs[CHARTS_MADE] = []
    label = cite_label or ctx.cite_label or (lambda c: c)  # the same labels as the preview (references, footers)
    base, brand = _brand_for(tid or outline.get("template", ""))
    mode, which = resolve(base, outline)
    if mode == "theme":
        prs = _theme_deck(outline, which, figs, label, brand)
        _last_export.font_note = _embed_fonts(prs, which, brand)
        _last_export.chart_note = _chart_note(figs, why, outline) if charts else ""
        buf = io.BytesIO()
        prs.save(buf)
        from .savefile_api import tidy_name
        name = tidy_name(outline.get("title") or "Slides", "Slides", 80)
        return buf.getvalue(), f"{name}.pptx"
    _last_export.font_note = ""  # a template keeps its own fonts (its note is on the page: font_info)
    prs, _planned = template_deck(outline, which, figs, label)
    _last_export.chart_note = _chart_note(figs, why, outline) if charts else ""
    _last_export.link_note = link_note(which)
    buf = io.BytesIO()
    prs.save(buf)
    from .savefile_api import tidy_name
    name = tidy_name(outline.get("title") or "Slides", "Slides", 80)
    return buf.getvalue(), f"{name}.pptx"


# ---------------------------------------------------------------- a deck from the template's own masters and layouts
HF_TYPES = ("dt", "ftr", "sldNum")


def _ph_el_type(el) -> str | None:
    from . import slides_ooxml as X
    ph = X._ph(el)
    return None if ph is None else (ph.get("type") or "obj")


def _layout_hf(layout) -> dict:
    """{type: the layout's date, footer or slide-number placeholder element}."""
    out = {}
    for el in layout.element.find(f"{PNS}cSld/{PNS}spTree"):
        t = _ph_el_type(el) if el.tag == f"{PNS}sp" else None
        if t in HF_TYPES and t not in out:
            out[t] = el
    return out


def _tx_text(el) -> str:
    return "".join(t.text or "" for t in el.iter(f"{A}t")) if el is not None else ""


def sample_hints(prs) -> dict:
    """What the template's own sample slides say (read before they are left out): the master and layouts they use,
    which of the date, footer and slide number they show (on which layouts), and the footer and date they show."""
    from collections import Counter
    from pptx.enum.shapes import PP_PLACEHOLDER as PP
    out = {"n": 0, "master": None, "hf_by_layout": {}, "hf_any": set(), "hf_text": {}, "title_layout": None,
           "use": Counter(), "body_use": Counter()}
    slides = list(prs.slides)
    out["n"] = len(slides)
    masters = Counter()
    texts: dict = {t: Counter() for t in HF_TYPES}
    keep: dict = {}
    for i, s in enumerate(slides):
        lay = s.slide_layout
        key = str(lay.part.partname)
        masters[str(lay.slide_master.part.partname)] += 1
        out["use"][key] += 1
        have = set()
        for el in s.element.find(f"{PNS}cSld/{PNS}spTree"):
            t = _ph_el_type(el) if el.tag == f"{PNS}sp" else None
            if t in HF_TYPES:
                have.add(t)
                tx = el.find(f"{PNS}txBody")
                txt = _tx_text(tx).strip()
                if t != "sldNum" and txt:
                    texts[t][txt] += 1
                    keep.setdefault((t, txt), tx)
            elif t in ("body", "obj") and len(el.findall(f".//{A}p")) >= 2:
                out["body_use"][key] += 1
        out["hf_by_layout"].setdefault(key, set()).update(have)
        out["hf_any"] |= have
        if i == 0:
            try:
                centred = any(ph.placeholder_format.type == PP.CENTER_TITLE for ph in s.placeholders)
            except Exception:
                centred = False
            if centred or "title slide" in (lay.name or "").lower():
                out["title_layout"] = key
    for t, c in texts.items():
        if c:
            txt = c.most_common(1)[0][0]
            out["hf_text"][t] = keep[(t, txt)]
    if masters:
        best = masters.most_common(1)[0][0]
        out["master"] = next((m for m in prs.slide_masters if str(m.part.partname) == best), None)
    return out


def _hf_wanted(master, layout, kind: str, hints: dict) -> set:
    """Which of the date, footer and slide number this slide shows, as the template itself would: like its sample
    slides on this layout (or on any), else as its master's header-and-footer settings say, else the slide number
    (not on the title slide), and a footer or date that the template filled in."""
    have = _layout_hf(layout)
    if not have:
        return set()
    if hints.get("n"):
        by = hints["hf_by_layout"].get(str(layout.part.partname))
        want = set(by) if by is not None else set(hints["hf_any"])
        return want & set(have)
    hf = master.element.find(f"{PNS}hf")
    if hf is not None:
        return {t for t in HF_TYPES if t in have and hf.get(t) not in ("0", "false")}
    want = set()
    if "sldNum" in have and kind != "title":
        want.add("sldNum")
    for t in ("ftr", "dt"):
        el = have.get(t)
        txt = _tx_text(el.find(f"{PNS}txBody")).strip() if el is not None else ""
        if el is not None and (txt and "‹" not in txt or (t == "dt" and el.find(f".//{A}fld") is not None)):
            want.add(t)
    return want


def _fill_fields(tx, number: int) -> None:
    """Slide-number and date fields with this slide's number and today's date (PowerPoint refreshes them too)."""
    from . import slides_ooxml as X
    for fld in tx.iter(f"{A}fld"):
        t = fld.get("type") or ""
        tt = fld.find(f"{A}t")
        if tt is None:
            continue
        if t == "slidenum":
            tt.text = str(number)
        elif t.startswith("datetime"):
            tt.text = X.date_text(t)


def _add_hf(slide, layout, want: set, hints: dict, number: int) -> list:
    """The template's date, footer and slide-number placeholders on a slide, as PowerPoint's Header and Footer
    puts them: in the layout's place and style, the slide number a field that counts each slide."""
    import copy
    have = _layout_hf(layout)
    tree = slide.shapes._spTree
    ids = [int(x) for x in tree.xpath(".//p:cNvPr/@id") if str(x).isdigit()]
    nid = max(ids + [1]) + 1
    added = []
    names = {"dt": "Date Placeholder", "ftr": "Footer Placeholder", "sldNum": "Slide Number Placeholder"}
    for t in HF_TYPES:
        if t not in want or t not in have:
            continue
        sp = copy.deepcopy(have[t])
        cnv = sp.find(f"{PNS}nvSpPr/{PNS}cNvPr")
        cnv.set("id", str(nid))
        cnv.set("name", f"{names[t]} {nid - 1}")
        nid += 1
        sppr = sp.find(f"{PNS}spPr")
        if sppr is not None:  # in the layout's place: inherited, so it follows the layout
            for c in list(sppr):
                sppr.remove(c)
            for k in list(sppr.attrib):
                del sppr.attrib[k]
        tx = sp.find(f"{PNS}txBody")
        src = hints.get("hf_text", {}).get(t)
        if src is not None:  # what the sample slides show (your footer line, a fixed date)
            new = copy.deepcopy(src)
            if tx is not None:
                sp.replace(tx, new)
            else:
                sp.append(new)
            tx = new
        if tx is None:
            continue
        lst = tx.find(f"{A}lstStyle")
        if lst is not None:
            for c in list(lst):
                lst.remove(c)
        if t == "sldNum" and t not in (hints.get("hf_plain") or ()) and tx.find(f".//{A}fld[@type='slidenum']") is None:
            p = tx.find(f"{A}p")
            if p is None:
                p = tx.makeelement(f"{A}p", {})
                tx.append(p)
            for r in list(p):
                if r.tag in (f"{A}r", f"{A}fld"):
                    p.remove(r)
            fld = p.makeelement(f"{A}fld", {"id": "{B6F15528-21DE-4FAA-801E-634DDDAF4B2B}", "type": "slidenum"})
            fld.append(fld.makeelement(f"{A}t", {}))
            end = p.find(f"{A}endParaRPr")
            if end is not None:
                end.addprevious(fld)
            else:
                p.append(fld)
        _fill_fields(tx, number)
        if t != "sldNum" and not _tx_text(tx).strip():
            continue  # an empty footer or date shows nothing
        tree.append(sp)
        added.append(sp)
    return added


def _layout_ph(slide, ph):
    """The layout placeholder a slide placeholder inherits from (its element), else the placeholder's own."""
    from . import slides_ooxml as X
    el = X._match_ph(slide.slide_layout.element, X._ph(ph._element))
    return el if el is not None else ph._element


def _inherited(prs, slide, ph, deck, lvl: int = 0) -> dict:
    from . import slides_ooxml as X
    try:
        return X.text_style(prs, slide.slide_layout, _layout_ph(slide, ph), lvl, deck)
    except Exception:
        return {"size": 18.0, "font": "Calibri", "bold": False, "color": None, "line": 1.0, "after": 0.0, "before": 0.0,
                "marL": 0.0, "bullet": True}


# PowerPoint's own steps for "Shrink text on overflow": (font scale, line spacing reduction)
FONT_SCALES = ((1.0, 0.0), (0.925, 0.1), (0.85, 0.1), (0.775, 0.2), (0.7, 0.2), (0.625, 0.2), (0.55, 0.2),
               (0.475, 0.2), (0.4, 0.2))


def _fit_template_text(prs, slide, ph, items, deck) -> float:
    """Shrink a placeholder's text the way PowerPoint's "Shrink text on overflow" does, from the template's own sizes:
    the largest of PowerPoint's steps at which the text fits, written as normAutofit fontScale (PowerPoint and the
    preview both read it). The sizes themselves stay the template's."""
    from . import slides_design as D
    from . import slides_fonts as Fo
    if ph is None or ph.width is None or ph.height is None:
        return 1.0
    st0 = _inherited(prs, slide, ph, deck, 0)
    st1 = _inherited(prs, slide, ph, deck, 1)
    w_pt = ph.width / 12700 - 14.4
    h_pt = ph.height / 12700 - 7.2
    rows = []
    for it in items:
        for text, lvl in ([(it, 0)] if isinstance(it, str) else [(x, 1) for x in it]):
            rows.append((text, st1 if lvl else st0))

    def height(f, red):
        h = 0.0
        for i, (text, st) in enumerate(rows):
            size = st["size"] * f
            w = max(40.0, w_pt - max(0.0, st.get("marL") or 0))
            n = Fo.lines(text, st["font"], size, w, st["bold"])
            if n is None:  # the font isn't here, nor a stand-in: estimated from its kind
                n = D.lines_for(text, size, w, Fo.css(st["font"]), st["bold"])
            h += n * size * max(0.5, st["line"] - red) * 1.2
            # PowerPoint shrinks sizes and line spacing, not the space before and after a paragraph
            if i:
                h += (st.get("before") or 0)
            if i < len(rows) - 1:
                h += (st.get("after") or 0)
        return h
    f, red = FONT_SCALES[0]
    for f, red in FONT_SCALES:
        if height(f, red) <= h_pt:
            break
    if f < 1.0:
        _set_font_scale(ph.text_frame, f, red)
    return f


def _set_font_scale(tf, f: float, red: float) -> None:
    from pptx.oxml.ns import qn
    body = tf._txBody.find(qn("a:bodyPr"))
    for tag in ("a:normAutofit", "a:noAutofit", "a:spAutoFit"):
        for el in body.findall(qn(tag)):
            body.remove(el)
    na = body.makeelement(qn("a:normAutofit"), {})
    if f < 1.0:
        na.set("fontScale", str(int(round(f * 100000))))
    if red:
        na.set("lnSpcReduction", str(int(round(red * 100000))))
    warp = body.find(qn("a:prstTxWarp"))
    if warp is not None:
        warp.addnext(na)
    else:
        body.insert(0, na)


def _name_figure(shape, n, alt: str = "") -> None:
    """The picture is the answer's figure n: named so (the preview draws the page's own figure in its place: a
    picture named "Figure n" on a slide, app/slides_ooxml.py), with its alternative text: what a screen reader
    says for it (its caption, else the slide's title)."""
    try:
        nv = shape._element.xpath("./p:nvPicPr/p:cNvPr")[0]
        nv.set("name", f"Figure {n}")
        nv.set("descr", (alt or f"Figure {n}").strip())
    except Exception:
        pass


def _alt(shape, text: str) -> None:
    try:
        shape._element.xpath("./p:nvPicPr/p:cNvPr")[0].set("descr", text)
    except Exception:
        pass


def _contain(blob: bytes, box) -> tuple[int, int, int, int]:
    from PIL import Image
    iw, ih = Image.open(io.BytesIO(blob)).size
    left, top, w, h = box
    k = min(w / iw, h / ih)
    pw, ph = int(iw * k), int(ih * k)
    return left + (w - pw) // 2, top + (h - ph) // 2, pw, ph


def _stand_in_png(aspect: float | None) -> str:
    """A picture of the figure's proportions (the preview builds the deck before the page draws the figure)."""
    from PIL import Image
    a = aspect if aspect and 0.05 < aspect < 20 else 4 / 3
    w = 400 if a >= 1 else max(8, int(400 * a))
    h = max(8, int(w / a))
    buf = io.BytesIO()
    Image.new("RGB", (w, h), (235, 235, 235)).save(buf, "PNG")
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()


def _typed(tf) -> bool:
    """Whether your type set a size on this text (it is then kept at that size, never shrunk)."""
    return any(r.font.size is not None for p in tf.paragraphs for r in p.runs)


_APP_XML = (b'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
            b'<Properties xmlns="http://schemas.openxmlformats.org/officeDocument/2006/extended-properties" '
            b'xmlns:vt="http://schemas.openxmlformats.org/officeDocument/2006/docPropsVTypes">'
            b'<Application>Microsoft Office PowerPoint</Application></Properties>')
# parts of the old file that describe its old slides or the people who worked on it, never the look
_OLD_DECK_RELS = ("/metadata/thumbnail", "/custom-properties", "/customXml", "/commentAuthors", "/authors",
                  "/revisionInfo", "/changesInfo")


def _reset_doc_props(prs, title: str) -> None:
    """A deck made from your template is a new file, and says nothing of the old one: its title is the new deck's,
    and the old file's author, subject, keywords, comments, the list of its slide titles (docProps/app.xml), the
    picture of its first slide (the thumbnail), its custom properties, comment authors, named sections and custom
    shows are left out. They used to come along: the new file opened with the old deck's title in its properties."""
    import datetime
    pkg = prs.part.package
    for rels in (pkg._rels, prs.part.rels):
        for rid, rel in list(rels.items()):
            try:
                if rel.is_external:
                    continue
                if rel.reltype.endswith(_OLD_DECK_RELS):
                    rels.pop(rid)
                elif rel.reltype.endswith("/extended-properties"):
                    part = rel.target_part
                    if hasattr(part, "_blob"):
                        part._blob = _APP_XML
                    else:
                        rels.pop(rid)
            except Exception:
                continue
    cp = prs.core_properties
    for name in ("author", "subject", "keywords", "comments", "category", "last_modified_by", "content_status",
                 "identifier", "version"):
        try:
            setattr(cp, name, "")
        except Exception:
            pass
    try:
        cp.title = title or ""
        cp.revision = 1
        now = datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None, microsecond=0)
        cp.created = cp.modified = now
        if cp.last_printed is not None:
            cp.last_printed = now
    except Exception:
        pass
    root = prs.part._element
    for el in list(root.iter()):
        tag = el.tag if isinstance(el.tag, str) else ""
        if tag.endswith("}custShowLst"):
            el.getparent().remove(el)
        elif tag.endswith("}sectionLst"):  # the names of the old deck's sections, in an extension list
            ext = el.getparent()
            (ext.getparent() if ext is not None and ext.tag.endswith("}ext") else el.getparent()).remove(
                ext if ext is not None and ext.tag.endswith("}ext") else el)


def template_deck(outline: dict, which: str, figs: dict, label, typ: dict | None = None):
    """(presentation, planned slides): the deck made from an uploaded template, before it is saved. Each planned
    slide is one slide, on one of the template's own layouts (of the master its sample slides use), with the
    template's date, footer and slide-number placeholders, its text at the template's sizes (shrunk by PowerPoint's
    own steps when it doesn't fit), your fonts and sizes on top, figures in its picture placeholders."""
    from pptx.util import Pt, Emu
    from pptx.oxml.ns import qn
    from . import slides_design as D
    from . import slides_ooxml as X
    outline = _math_flat(outline)
    prs, _used = _load(which)
    hints = sample_hints(prs)
    # a deck that mimics this old deck (app/slides_mimic.py): its pasted logo, moved boxes, table style, picture place
    from . import slides_mimic as Mi
    mim = Mi.for_outline(outline) if outline.get("mimic") == which else None
    pasted = Mi.stamps(prs, mim)
    _clear_slides(prs)
    from .slides_links import leave_out
    leave_out(prs)  # nothing in the deck is fetched from outside it (link_note says what was left out)
    master = hints.get("master") or prs.slide_master
    layouts = choose_layouts(prs, master, hints)
    drawn = drawn_kinds(prs, master)
    sw, sh = int(prs.slide_width), int(prs.slide_height)
    colors, fonts = _scheme(prs, master)
    tdesign = D.from_template(colors, fonts)
    typ = deck_type(outline) if typ is None else typ
    planned = D.plan(outline, label, auto_structure=not outline.get("as_is"))
    has_fig = lambda n: _decode_figure(figs.get(str(n), "")) is not None
    deck = X.Deck(prs)
    first = deck.first_number

    for num, s in enumerate(planned):
        kind = s["layout"]
        if kind == "backup":  # the divider before the backup slides: the template's own section layout
            s = {**s, "layout": "section"}
            kind = "section"
        if kind in ("agenda", "references"):  # lists on the template's own content layout
            s = {**s, "layout": "bullets"}
            kind = "bullets"
        if kind == "figure" and (not s.get("figure") or _decode_figure(figs.get(str(s.get("figure")), "")) is None):
            # no picture to put on it (none drawn, or one that can't be read): a picture layout would come out as
            # an empty picture box, so it becomes a plain slide with its points (and the caption as a point)
            s = {**s, "layout": "bullets",
                 "bullets": list(s.get("bullets") or []) + ([s["caption"]] if s.get("caption") else [])}
            kind = "bullets"
        app_draws = _drawn(kind, s, drawn, has_fig)
        # a slide the app draws goes on the template's plain title-and-content layout: its title in the template's
        # own title box, the rest drawn below it
        layout = (layouts.get("bullets") if app_draws else layouts.get(kind)) or layouts.get("bullets") or master.slide_layouts[0]
        slide = prs.slides.add_slide(layout)
        number = first + num
        K = _ph_kinds()
        title_ph, sub_ph, bodies, pic_ph = None, None, [], None
        for ph in list(slide.placeholders):
            t = ph.placeholder_format.type
            if t in K["title"]:
                title_ph = ph
            elif t in K["subtitle"]:
                sub_ph = ph
            elif t in K["body"]:
                bodies.append(ph)
            elif t in K["picture"]:
                pic_ph = ph
        bodies.sort(key=lambda p: ((p.left or 0), (p.top or 0)))
        Mi.place(mim, layout, title_ph, bodies)
        used = set()
        fitted = []  # (placeholder, items): shrunk to fit at the template's sizes, unless your type sized it

        def put_title(text):
            if title_ph is not None and text:
                title_ph.text_frame.text = text
                used.add(title_ph.shape_id)
                fitted.append((title_ph, [text]))

        def body_or_box(i, fallback_box):
            if i < len(bodies):
                used.add(bodies[i].shape_id)
                return bodies[i].text_frame
            left, top, w, h = fallback_box
            tb = slide.shapes.add_textbox(left, top, w, h)
            tb.text_frame.word_wrap = True
            return tb.text_frame

        margin = int(sw * 0.07)
        if app_draws and title_ph is not None and title_ph.top is not None and title_ph.height is not None \
                and title_ph.top + title_ph.height > sh * 0.52:
            # a template with its title low on the slide leaves no room under it for what the app draws (a table, a
            # timeline): on such a slide the title goes to the top, in the template's own box, and the rest below it
            box = (title_ph.left, int(sh * 0.05), title_ph.width, min(title_ph.height, int(sh * 0.2)))
            title_ph.left, title_ph.top, title_ph.width, title_ph.height = box
        title_bottom = int((title_ph.top + title_ph.height) if title_ph is not None and title_ph.top is not None else sh * 0.22)
        content = (margin, title_bottom + int(sh * 0.03), sw - 2 * margin, int(sh * 0.92) - title_bottom - int(sh * 0.03))

        put_title(s.get("title", "") if kind != "quote" or s.get("title") else "")
        if app_draws:
            top = title_bottom / sh + 0.03
            prims = D.render(s, "", {"theme": tdesign, "content_top": top, "has_figure": has_fig, "type": typ})
            Mi.restyle(prims, mim)
            _draw(slide, prims, sw, sh, figs)
        elif kind in ("title", "section", "closing"):
            if s.get("subtitle"):
                if sub_ph is not None:
                    sub_ph.text_frame.text = s["subtitle"]
                    used.add(sub_ph.shape_id)
                    fitted.append((sub_ph, s["subtitle"].split("\n")))
                else:
                    tf = body_or_box(0, content)
                    tf.text = s["subtitle"]
                    if bodies:
                        fitted.append((bodies[0], s["subtitle"].split("\n")))
        elif kind == "bullets":
            tf = body_or_box(0, content)
            if bodies:  # the template's own sizes, shrunk only as PowerPoint would
                _set_paragraphs(tf, s.get("bullets") or [])
                fitted.append((bodies[0], s.get("bullets") or []))
            else:
                box_w, box_h = content[2] / sw * D.W, content[3] / sh * D.H
                size, _p = D.fit(lambda z: D._bullet_paras(s.get("bullets") or [], z, tdesign), box_w, box_h, 28, 14)
                _set_paragraphs(tf, s.get("bullets") or [], int(size or 14))
                _autofit(tf)
        elif kind == "two-column":
            half = (content[2] - margin // 2) // 2
            for i, (head, items) in enumerate(((s.get("left_title"), s.get("left")), (s.get("right_title"), s.get("right")))):
                box = (content[0] + i * (half + margin // 2), content[1], half, content[3])
                tf = body_or_box(i, box)
                rows = ([head] if head else []) + list(items or [])
                _set_paragraphs(tf, rows, None if i < len(bodies) else 18)
                if head and tf.paragraphs:
                    for r in tf.paragraphs[0].runs:
                        r.font.bold = True
                if i < len(bodies):
                    fitted.append((bodies[i], rows))
                else:
                    _autofit(tf)
        elif kind == "figure":
            n_fig = s.get("figure")
            blob = _decode_figure(figs.get(str(n_fig or ""), "")) if n_fig else None
            area = (Mi.picture_area(mim, sw, sh, bool(s.get("caption"))) if pic_ph is None and not s.get("bullets") else None) or content
            if s.get("bullets"):  # a few points beside the figure
                side = int(content[2] * 0.36)
                tf = body_or_box(0, (content[0] + content[2] - side, content[1], side, content[3]))
                _set_paragraphs(tf, s["bullets"], None if bodies else 16)
                if bodies:
                    fitted.append((bodies[0], s["bullets"]))
                else:
                    _autofit(tf)
                area = (content[0], content[1], content[2] - side - margin // 2, content[3])
            model = _chart_model(figs, n_fig, s.get("chart_as")) if blob is not None else None
            if model is not None:
                # PowerPoint's own chart (app/slides_chart.py) where the picture would be: in the picture
                # placeholder's box (the placeholder itself is left out), else in the content area
                from . import slides_chart as Ch
                cap_h = int(sh * 0.06) if s.get("caption") else 0
                box = (pic_ph.left, pic_ph.top, pic_ph.width, pic_ph.height) if pic_ph is not None \
                    else (area[0], area[1], area[2], area[3] - cap_h)
                from .slides_design import alt_text
                try:
                    if CHART_LOOK not in figs:
                        figs[CHART_LOOK] = {**Ch.default_look(), "font": fonts.get("minor") or fonts.get("body") or "Arial"}
                    Ch.add(slide, model, _contain(blob, box), figs[CHART_LOOK], name=f"Figure {n_fig}", alt=alt_text(s))
                    _chart_made(figs, n_fig)
                    blob = None
                except Exception as e:  # noqa: BLE001 (the picture instead)
                    print(f"[research_brain] slides: figure {n_fig} stays a picture: {applog.why(e)}")
            if blob is not None:
                placed = None
                if pic_ph is not None:
                    box = (pic_ph.left, pic_ph.top, pic_ph.width, pic_ph.height)
                    try:
                        placed = pic_ph.insert_picture(io.BytesIO(blob))
                    except Exception:
                        placed = None
                    if placed is not None:
                        # the whole figure, never cropped: fitted inside the picture placeholder, centred
                        placed.crop_left = placed.crop_right = placed.crop_top = placed.crop_bottom = 0
                        x, y, w, h = _contain(blob, box)
                        placed.left, placed.top, placed.width, placed.height = Emu(x), Emu(y), Emu(w), Emu(h)
                        used.add(placed.shape_id)
                if placed is None:
                    cap_h = int(sh * 0.06) if s.get("caption") else 0
                    placed = _fit_picture(slide, blob, (area[0], area[1], area[2], area[3] - cap_h))
                from .slides_design import alt_text
                _name_figure(placed, n_fig, alt_text(s))
            if s.get("caption"):
                if pic_ph is not None and bodies and not s.get("bullets"):  # the layout's own caption box
                    bodies[0].text_frame.text = s["caption"]
                    used.add(bodies[0].shape_id)
                    fitted.append((bodies[0], [s["caption"]]))
                else:
                    tb = slide.shapes.add_textbox(area[0], area[1] + area[3] - int(sh * 0.06), area[2], int(sh * 0.06))
                    tb.text_frame.text = s["caption"]
                    tb.text_frame.word_wrap = True
                    for p in tb.text_frame.paragraphs:
                        for r in p.runs:
                            r.font.size = Pt(12)
                            r.font.italic = True
        elif kind == "quote":
            tf = body_or_box(0, content) if bodies else None
            target_ph = bodies[0] if bodies else None
            if tf is None:
                target = title_ph if (title_ph is not None and not s.get("title")) else None
                if target is not None:
                    tf = target.text_frame
                    used.add(target.shape_id)
                    target_ph = target
                else:
                    tb = slide.shapes.add_textbox(*content)
                    tb.text_frame.word_wrap = True
                    tf = tb.text_frame
            tf.text = f"“{s.get('quote', '')}”"
            if s.get("by"):
                p = tf.add_paragraph()
                p.text = f"{s['by']}"
            if target_ph is not None:
                fitted.append((target_ph, [p.text for p in tf.paragraphs]))
            else:
                _autofit(tf)

        # placeholders left empty would show "Click to add text" in PowerPoint
        for ph in list(slide.placeholders):
            if ph.shape_id in used:
                continue
            t = ph.placeholder_format.type
            if t in K["skip"]:
                continue
            if getattr(ph, "has_text_frame", False) and ph.text_frame.text.strip():
                continue
            if ph.__class__.__name__ in ("PlaceholderPicture", "PlaceholderGraphicFrame"):
                continue  # a picture that was put in it
            _remove(ph)

        # the template's date, footer and slide number, as its own slides show them
        hf = _add_hf(slide, layout, _hf_wanted(master, layout, kind, hints), hints, number)

        cites = [label(c) for c in s.get("cite") or []]
        foot_tf = None
        if cites:
            # above the template's footer line (its date, footer and number stay where the template puts them)
            tops = []
            for el in _layout_hf(layout).values():
                sppr = el.find(f"{PNS}spPr")
                xf = X._xfrm(sppr.find(f"{A}xfrm")) if sppr is not None else None
                if xf is None:
                    m = X._match_ph(master.element, X._ph(el), master_level=True)
                    mpr = m.find(f"{PNS}spPr") if m is not None else None
                    xf = X._xfrm(mpr.find(f"{A}xfrm")) if mpr is not None else None
                if xf is not None and xf[1] > sh * 0.75:
                    tops.append(xf[1])
            ch = int(sh * 0.05)
            cy = (min(tops) - ch) if (tops and hf) else int(sh * 0.93)
            tb = slide.shapes.add_textbox(margin, cy, sw - 2 * margin, ch)
            tb.text_frame.text = "; ".join(cites)
            tb.text_frame.word_wrap = True
            for p in tb.text_frame.paragraphs:
                for r in p.runs:
                    r.font.size = Pt(10)
                    rpr = r._r.get_or_add_rPr()
                    # the theme's text colour, lighter (PowerPoint's "Text 1, lighter 35%"), in its body font
                    fill = rpr.makeelement(qn("a:solidFill"), {})
                    sc = fill.makeelement(qn("a:schemeClr"), {"val": "tx1"})
                    sc.append(sc.makeelement(qn("a:lumMod"), {"val": "65000"}))
                    sc.append(sc.makeelement(qn("a:lumOff"), {"val": "35000"}))
                    fill.append(sc)
                    rpr.append(fill)
                    rpr.append(rpr.makeelement(qn("a:latin"), {"typeface": "+mn-lt"}))
            foot_tf = tb.text_frame
        if typ:  # the user's fonts and sizes on the template's own boxes (they win over the template's)
            sizes = {}
            for ph in (title_ph, sub_ph, *bodies):
                if ph is not None and ph.shape_id in used:
                    sizes[ph.shape_id] = _inherited(prs, slide, ph, deck, 0)["size"]
            _type_template_slide(slide, kind, title_ph, sub_ph, bodies, foot_tf, typ, s, sizes)
        for ph, items in fitted:  # what your type didn't size is shrunk to fit, from the template's own sizes
            if ph.has_text_frame and not _typed(ph.text_frame):
                _fit_template_text(prs, slide, ph, items, deck)
        Mi.stamp(slide, pasted, kind)
        _notes(slide, s, label)
    _reset_doc_props(prs, outline.get("title") or "")
    return prs, planned


def cite_labeller(get_note):
    """"[[note-id]] p. 3" -> "Bray et al. 2002, p. 3" (else the paper's short title), for the line under a slide.
    get_note(nid) -> the note dict or None."""
    def label(c: str) -> str:
        def one(m):
            n = None
            try:
                n = get_note(m.group(1))
            except Exception:
                n = None
            if not n:
                return "a note"  # never an id, and nothing of a note that isn't there (or is private)
            authors = n.get("authors") or []
            year = n.get("year") or ""
            if authors:
                def surname(a) -> str:  # "Ng, K." and "Kai Ng" both give "Ng"
                    a = str(a).strip()
                    return a.split(",")[0].strip() if "," in a else (a.split()[-1] if a else "")
                who = surname(authors[0]) + (" et al." if len(authors) > 2 else
                                             (f" and {surname(authors[1])}" if len(authors) == 2 else ""))
                return f"{who} {year}".strip()
            t = str(n.get("title") or "a note")
            return (t[:60] + "…") if len(t) > 60 else t
        out = re.sub(r"\[\[([^\]|]+)(?:\|[^\]]*)?\]\]", one, str(c)[:1000]).strip()
        return re.sub(r"(\S)\s+(p\.|pp\.|§)", r"\1, \2", out)
    return label


# ---------------------------------------------------------------- endpoints
class _Ctx:
    ask = None          # (instruction, context, purpose, sources) -> text: the active AI agent
    cite_label = None   # "[[note-id]] p. 3" -> "Author Year, p. 3"
    store = None        # the library (app/store.py), for a paper's figure on a slide; found in the running app when not set


def library():
    """The library the app is running on (a paper's PDF and citation for a figure on a slide), or None."""
    if ctx.store is not None:
        return ctx.store
    srv = sys.modules.get(f"{__package__}.server") if __package__ else None
    return getattr(srv, "store", None) if srv is not None else None


def with_paper_figures(outline: dict) -> tuple[dict, dict]:
    """(the outline as the deck is planned from it, {figure number: what the deck needs of that paper figure}):
    app/slides_paperfig.py resolve(). The outline itself is not changed; without a library, or without a paper
    figure, it comes back as it is."""
    try:
        from . import slides_paperfig as Pf
        return Pf.resolve(library(), outline)
    except Exception as e:  # noqa: BLE001 (the deck is still made: the slide keeps its "Insert" frame)
        print(f"[research_brain] slides: paper figures were not placed: {applog.why(e)}")
        return outline, {}


def _paper_pictures(info: dict) -> dict:
    """{figure number: its crop as a data: URL} for the paper figures a deck shows."""
    from . import slides_paperfig as Pf
    out, store = {}, library()
    for k, f in info.items():
        if f.get("status") != "ok" or store is None:
            continue
        try:
            png = Pf.image(store, f["note"], f["page"], f["box"], Pf.CROP_SIDE)
        except Exception as e:  # noqa: BLE001
            print(f"[research_brain] slides: the figure of {f.get('note')} was not drawn: {applog.why(e)}")
            png = None
        if png:
            out[str(k)] = "data:image/png;base64," + base64.b64encode(png).decode("ascii")
    return out


ctx = _Ctx()

PPTX_MIME = "application/vnd.openxmlformats-officedocument.presentationml.presentation"
_files: dict[str, tuple[float, str, bytes]] = {}  # used only when app/savefile_api.py isn't there
_lock = threading.Lock()


class PreviewIn(BaseModel):
    src: str = ""
    outline: dict | None = None
    template: str = ""
    figures: int = 0  # how many figures the answer has drawn (figure n exists when n <= figures)
    aspects: list = []  # each figure's width / height as drawn (a tall one gets a full-height column)
    question: str = ""  # the request these slides answer: its wording may offer a talk skeleton ("a 12 minute talk")


class ExportIn(BaseModel):
    src: str = ""
    outline: dict | None = None
    template: str = ""
    figures: dict[str, str] = {}
    charts: dict[str, str] = {}  # the chart block of each figure that is a chart: PowerPoint's own chart where it has one


class ReviseIn(BaseModel):
    src: str = ""
    outline: dict | None = None
    instruction: str


class DefaultIn(BaseModel):
    id: str = ""


def _outline(src: str, outline: dict | None) -> tuple[dict, list[str]]:
    try:
        return normalize(outline if outline is not None else src)
    except OutlineError as e:
        raise HTTPException(400, f"These slides can't be read: {e}")


@router.get("/api/slides/templates")
def api_templates():
    return {**list_templates(), "themes": theme_choices()}


@router.post("/api/slides/templates")
async def api_add_template(file: UploadFile = File(...), mimic: int = 0):
    """mimic=1: an old deck to mimic (given in the chat or in a deck's Look): kept with your templates, not made
    the default."""
    raw = await file.read(MAX_TEMPLATE + 1)
    name = file.filename or "template.pptx"
    low = name.lower()
    if low.endswith(".key"):
        raise HTTPException(400, "Keynote files can't be read here: in Keynote, choose File > Export To > PowerPoint, "
                                 "then add the .pptx.")
    if low.endswith((".pdf", ".odp", ".ppt", ".pot")):
        raise HTTPException(400, "A template has to be a PowerPoint file (.pptx or .potx): open it in PowerPoint "
                                 "(or LibreOffice, Keynote) and save it as .pptx first.")
    if not low.endswith(TEMPLATE_EXTS):
        raise HTTPException(400, "Choose a PowerPoint file (.pptx) or template (.potx).")
    try:
        t = add_template(name, raw, mimic=bool(mimic))
    except OutlineError as e:
        raise HTTPException(400, str(e))
    return t


class ShareIn(BaseModel):
    on: bool = False


@router.get("/api/slides/templates/{tid}/profile")
def api_profile(tid: str):
    """What the app read from an old deck to mimic it (app/slides_mimic.py): counts and kinds, no text of it."""
    from . import slides_mimic as Mi
    got = Mi.summary(tid) if _path(tid) else None
    if got is None:
        raise HTTPException(404, "That deck isn't here any more")
    return {**got, "name": _names().get(tid) or tid}


@router.put("/api/slides/templates/{tid}/share")
def api_share(tid: str, body: ShareIn):
    """Your choice for one old deck: also share its slide titles and table headings with the AI (off by default)."""
    from . import slides_mimic as Mi
    try:
        return {"id": tid, "share": Mi.set_share(tid, body.on)}
    except KeyError:
        raise HTTPException(404, "That deck isn't here any more")


@router.get("/api/slides/asset/{key}")
def api_asset(key: str):
    """A picture or font from a template, for the preview (app/slides_ooxml.py keeps them while the app runs)."""
    from . import slides_ooxml as X
    hit = X.asset(key) if re.fullmatch(r"[0-9a-f]{24}\.(png|jpeg|gif|ttf)", key) else None
    if hit is None:
        raise HTTPException(404, "Not here any more: the slides are drawn again")
    mime, data = hit
    return Response(data, media_type=mime, headers={"Cache-Control": "private, max-age=86400, immutable",
                                                     "X-Content-Type-Options": "nosniff",
                                                     "Content-Security-Policy": "default-src 'none'"})


@router.put("/api/slides/templates/default")
def api_default(body: DefaultIn):
    try:
        set_default(body.id)
    except KeyError:
        raise HTTPException(404, "That template isn't here any more")
    return list_templates()


class RenameIn(BaseModel):
    name: str = ""


@router.put("/api/slides/templates/{tid}/name")
def api_rename(tid: str, body: RenameIn):
    try:
        return rename_template(tid, body.name)
    except KeyError:
        raise HTTPException(404, "That template isn't here any more")
    except OutlineError as e:
        raise HTTPException(400, str(e))


@router.delete("/api/slides/templates/{tid}")
def api_remove(tid: str):
    try:
        remove_template(tid)
    except KeyError:
        raise HTTPException(404, "That template isn't here any more")
    return list_templates()


def theme_choices() -> list[dict]:
    from . import slides_design as D
    return [{"id": "@" + k, "name": v["name"], "about": v["about"]} for k, v in D.THEMES.items()]


def _aspect_from(seq):
    """Figure n's width / height from a list (index n - 1), None when unknown."""
    def f(n):
        try:
            v = float(seq[int(n) - 1])
            return v if 0.05 < v < 20 else None
        except (TypeError, ValueError, IndexError):
            return None
    return f


def _type_fonts(th: dict) -> list[str]:
    """The fonts the deck's Text panel offers: the template's or theme's own first, then the usual ones."""
    from .slidetype import FONTS
    own = []
    f = th.get("fonts") or {}
    tf = (th.get("theme") or {}).get("fonts") or {}
    for v in (f.get("major"), f.get("minor"), tf.get("head"), tf.get("body")):
        if isinstance(v, str) and v and v not in own:
            own.append(v)
    return own + [x for x in FONTS if x not in own]


def deck_type(outline: dict) -> dict:
    """The fonts and sizes a deck is drawn with: your style's (every deck) under the deck's own (app/slidetype.py)."""
    from .slidetype import merged
    try:
        base = load_style().get("type") or {}
    except Exception:
        base = {}
    return merged(base, outline.get("type") or {})


def preview(outline: dict, tid: str = "", figures: int = 0, aspects: list | None = None, question: str = "") -> dict:
    """What the page needs to show the deck: the theme (or template look), the planned slides and, for each, the
    drawing primitives (app/slides_design.py), the same the .pptx is made from. On an uploaded template the
    template's own kinds of slide are drawn by the page from its layouts (theme()) and only the kinds the app draws
    itself come with primitives."""
    from . import slides_design as D
    label = ctx.cite_label or (lambda c: c)
    want = tid or outline.get("template", "")
    base, brand = _brand_for(want)
    mode, which = resolve(base, outline)
    if mode != "theme":
        outline = _math_flat(outline)
    outline, papers = with_paper_figures(outline)
    shown = {int(k): f for k, f in papers.items() if f.get("status") == "ok"}
    planned = D.plan(outline, label, auto_structure=not outline.get("as_is"))
    have = lambda n: 0 < int(n or 0) <= int(figures or 0) or int(n or 0) in shown
    if shown:  # a paper figure's proportions are those of its crop
        own_aspect = _aspect_from(aspects or [])
        aspects_of = lambda n: (shown[int(n)].get("aspect") if int(n or 0) in shown else own_aspect(n))
    else:
        aspects_of = _aspect_from(aspects or [])
    style = load_style()
    if mode == "theme":
        info = D.theme_info(which)
        key = base if D.theme_key(base) else ""
        tdict = branded_theme(which, style) if brand else None
        th = {"mode": "theme", "template": (key + BRAND if brand and key else key), "key": which,
              "name": tdict["name"] if tdict else info["name"], "aspect": 16 / 9, "theme": info, "brand": brand,
              # chosen by the app (no theme picked, no default template): the menu says which and why
              "auto": not base and (not default_id() or bool(_project_theme(outline))), "why": D.theme_reason(outline) if not base else ""}
        prims = D.render_deck(planned, which, label, have, fig_aspect=aspects_of, theme=tdict,
                              typ=deck_type(outline))
        if brand:
            _brand_prims(planned, prims, tdict, style, _logo_ref(style))
    else:
        th = {**theme_cached(which), "mode": "template"}
        tb = (th.get("kinds", {}).get("bullets") or {}).get("title") or {"y": 0.06, "h": 0.16}
        drawn = th.get("drawn") or D.NEW_DRAWN
        only = [k for k in drawn if k != "figure+"]
        if "figure+" in drawn:
            only.append("figure")
        prims = D.render_deck(planned, "", label, have, theme=D.from_template(th.get("colors") or {}, th.get("fonts") or {}), typ=deck_type(outline),
                              content_top=tb["y"] + tb["h"] + 0.03, only=only)
        if "figure+" in drawn:  # a figure slide without points (or without its figure) keeps the template's layout
            prims = [None if (p is not None and s.get("layout") == "figure" and not _drawn("figure", s, drawn, have)) else p
                     for s, p in zip(planned, prims)]
        # the preview is the file: the deck is made from the template as for the download, then each slide is read
        # back from it (app/slides_ooxml.py): its master's and layout's artwork, its numbers, footer and fonts
        try:
            asp = aspects_of
            stand = {str(n): _stand_in_png(asp(n)) for n in list(range(1, int(figures or 0) + 1)) + sorted(shown)}
            rendered, fonts_used = render_template_deck(outline, which, stand, label)
            if len(rendered) == len(planned):
                prims = rendered
                # the theme's own two fonts too: the slides the app draws on the template are set in them
                named = {str(v) for v in (th.get("fonts") or {}).values() if v}
                th = {**th, "rendered": True, **font_info(which, set(fonts_used) | named)}
            else:
                th = {**th, "approx": "the slides read back from the file do not match the outline"}
        except Exception as e:  # the approximate drawing (static/slides.js drawTemplateSlide) rather than nothing,
            th = {**th, "approx": str(e)[:200] or type(e).__name__}  # and the page says that it is approximate
    try:  # a model running on this computer: the page asks it once for the slides a short outline is missing
        from . import agents as _agents, formats as _formats
        lite = _formats.tier_for(_agents.active()) == "lite"
    except Exception:
        lite = False
    from . import slides_skeleton as Sk
    # the deck as a talk (app/slides_skeleton.py): its skeleton, the budget used and each beat as met or missing
    talk = Sk.report(planned, outline, Sk.offer(" ".join(x for x in (question, str(outline.get("kind") or "")) if x)))
    paper_figs = {k: {x: f.get(x) for x in ("status", "note", "n", "page", "box", "aspect", "alt", "credit", "label", "url",
                                            "why", "pages", "title", "key", "reference", "how", "number")}
                  for k, f in papers.items()}
    return {"theme": th, "planned": planned, "prims": prims, "themes": theme_choices(), "lite": lite, "talk": talk,
            "paper_figs": paper_figs,
            "gallery": gallery(outline, planned, which if mode == "theme" else "", label), "style": style,
            "type": deck_type(outline), "fonts": _type_fonts(th),
            "powerpoint": has_powerpoint()}


def render_template_deck(outline: dict, which: str, figs: dict, label, typ: dict | None = None) -> tuple[list, set]:
    """(each slide's primitives, the fonts its text uses): the deck made from the template, read back slide by slide."""
    from . import slides_ooxml as X
    prs, _planned = template_deck(outline, which, figs, label, typ)
    deck = X.Deck(prs)
    out = [X.render_slide(prs, sl, deck.first_number + i, deck) for i, sl in enumerate(prs.slides)]
    return out, set(deck.fonts_used)


_faces_cache: dict[str, tuple[float, list, list]] = {}


def _embedded_faces(tid: str) -> tuple[list, list]:
    """([{family, weight, style, url}] the page loads, [families embedded but unreadable here]) for a template."""
    from . import slides_fonts as Fo, slides_ooxml as X
    p = _path(tid) if tid else None
    if p is None:
        return [], []
    stamp = p.stat().st_mtime
    hit = _faces_cache.get(tid)
    if hit and hit[0] == stamp:
        return hit[1], hit[2]
    faces, unread = [], []
    try:
        for f in Fo.embedded(_open(str(p))):
            if f["data"]:
                faces.append({"family": f["family"], "weight": f["weight"], "style": f["style"], "url": X.font_url(f["data"])})
            elif f["family"] not in unread:
                unread.append(f["family"])
    except Exception:
        pass
    _faces_cache[tid] = (stamp, faces, unread)
    return faces, unread


_local_face_urls: dict[tuple, str] = {}


def _local_faces(names) -> list:
    """[{family, weight, style, url}] for the fonts among names that are on this computer only inside Microsoft
    Office (Calibri, Aptos, Century Gothic ... on a Mac): the system doesn't list them, so the page loads the files
    themselves and the preview is set in the font PowerPoint uses, not in a look-alike."""
    from . import slides_fonts as Fo, slides_ooxml as X
    out = []
    for n in names:
        try:
            for f in Fo.web_faces(n):
                p = Path(f["path"])
                key = (str(p), p.stat().st_mtime)
                url = _local_face_urls.get(key)
                if not url or X.asset(url.rsplit("/", 1)[-1]) is None:  # not read yet, or let go since
                    url = _local_face_urls[key] = X.font_url(p.read_bytes())
                out.append({"family": f["family"], "weight": f["weight"], "style": f["style"], "url": url})
        except Exception:  # a font file that can't be read: its stand-in is shown
            continue
    return out


_link_notes: dict[str, tuple[float, str]] = {}


def link_note(tid: str) -> str:
    """What the template shows only by its address outside the file, which the decks made from it leave out, as a sentence for
    the page ("" when there is nothing of the kind)."""
    from .slides_links import leave_out, note
    p = _path(tid) if tid else None
    if p is None:
        return ""
    stamp = p.stat().st_mtime
    hit = _link_notes.get(tid)
    if not hit or hit[0] != stamp:
        try:
            prs = _open(str(p))
            _clear_slides(prs)  # (its own slides are in no deck made from it)
            hit = (stamp, note(leave_out(prs)))
        except Exception as e:
            print(f"[research_brain] slides: what a template links to was not read: {applog.why(e)}")
            return ""
        _link_notes[tid] = hit
    return hit[1]


def font_info(tid: str, used) -> dict:
    """{faces, font_report, font_note, link_note}: the fonts the page loads to show the deck as PowerPoint does (the ones
    embedded in the template, and the ones only Microsoft Office has on this computer), and which of the
    template's fonts are missing here and what the preview shows instead."""
    from . import slides_fonts as Fo
    faces, unread = _embedded_faces(tid)
    rep = Fo.report(used, [f["family"] for f in faces])
    have = {str(f["family"]).lower() for f in faces}
    local = []
    for r in rep:  # the font itself, or the font shown in its place
        n = r["font"] if r["installed"] else r.get("shown_as")
        if n and not r["embedded"] and n.lower() not in have:
            have.add(n.lower())
            local.append(n)
    return {"faces": faces + _local_faces(local), "font_report": rep, "font_note": Fo.note(rep), "link_note": link_note(tid)}


_title_cache: dict[tuple, list] = {}


def _template_title_prims(tid: str, slide: dict, label) -> list | None:
    """A template's title slide for this deck, read from the file it makes (the gallery's card)."""
    p = _path(tid)
    if p is None:
        return None
    key = (tid, p.stat().st_mtime, json.dumps(slide, sort_keys=True, default=str))
    if key in _title_cache:
        return _title_cache[key]
    try:
        one = {k: v for k, v in slide.items() if k not in ("src", "auto")}
        prims, _used = render_template_deck({"title": slide.get("title") or "", "slides": [one], "as_is": True}, tid, {}, label)
        out = prims[0] if prims else None
    except Exception:
        out = None
    if len(_title_cache) > 64:
        _title_cache.clear()
    _title_cache[key] = out
    return out


def _logo_ref(style: dict) -> dict | None:
    return {"url": f"/api/slides/style/logo?v={style.get('v', 0)}", "aspect": _logo_aspect()} if style.get("logo") else None


_theme_cache: dict[str, tuple[float, dict]] = {}


def theme_cached(tid: str) -> dict:
    """theme(tid), kept while the template file is unchanged (the gallery shows every template's look), with the
    kinds the app draws on it."""
    p = _path(tid) if tid else None
    stamp = p.stat().st_mtime if p else 0.0
    key = tid or ""
    hit = _theme_cache.get(key)
    if hit and hit[0] == stamp and stamp:
        return hit[1]
    th = theme(tid)
    try:
        prs, _u = _load(tid)
        th["drawn"] = list(drawn_kinds(prs))
    except Exception:
        th["drawn"] = []
    if stamp:
        _theme_cache[key] = (stamp, th)
    return th


def gallery(outline: dict, planned: list[dict], current_key: str, label) -> list[dict]:
    """Every look for this deck, each with its own title slide as the page draws it: the built-in themes (the one
    the app would choose says why), each in your style once you have one, and your templates."""
    from . import slides_design as D
    title = next((p for p in planned if p.get("layout") == "title"), None) or \
        {"layout": "title", "title": outline.get("title") or "Slides", "subtitle": ""}
    title = {**title, "notes": ""}
    auto_key = D.theme_for(outline)
    why = D.theme_reason(outline)
    style = load_style()
    typ = deck_type(outline)
    logo = _logo_ref(style)
    out = []
    for k, v in D.THEMES.items():
        prims = D.render_deck([title], k, label, None, typ=typ)[0]
        out.append({"id": "@" + k, "kind": "theme", "name": v["name"], "about": v["about"], "prims": prims,
                    "auto": k == auto_key and (not default_id() or bool(_project_theme(outline))), "why": why if k == auto_key else ""})
    if style.get("set"):
        k = current_key or auto_key
        t = branded_theme(k, style)
        prims = D.render_deck([title], k, label, None, theme=t, typ=typ)
        _brand_prims([title], prims, t, style, logo)
        out.append({"id": "@" + k + BRAND, "kind": "brand", "name": "Your style", "about": f"{D.THEMES[k]['name']} with your colours, fonts and logo",
                    "prims": prims[0], "auto": False, "why": ""})
    names = _names()
    for t in list_templates()["templates"]:
        try:
            look = theme_cached(t["id"])
        except Exception:
            continue
        out.append({"id": t["id"], "kind": "template", "name": names.get(t["id"]) or t["name"],
                    "about": "Your PowerPoint template" + (" (your default)" if t["id"] == default_id() else ""),
                    "template": look, "slide": title, "auto": t["id"] == default_id(), "why": "",
                    "prims": _template_title_prims(t["id"], title, label)})
    return out


class StyleIn(BaseModel):
    accent: str | None = None
    accent2: str | None = None
    head: str | None = None
    body: str | None = None
    footer: str | None = None
    footer_was: str | None = None   # the footer it started from (app/versions.py same)
    default: bool | None = None
    type: dict | None = None


def _style_out() -> dict:
    st = load_style()
    return {"style": st, "fonts": list(STYLE_FONTS), "logo": _logo_ref(st)}


@router.get("/api/slides/style")
def api_style():
    return _style_out()


@router.put("/api/slides/style")
def api_style_set(body: StyleIn):
    try:
        save_style(body.model_dump(exclude_none=True, exclude={"footer_was"}), body.footer_was)
    except OutlineError as e:
        raise HTTPException(400, str(e))
    return _style_out()


@router.post("/api/slides/style/logo")
async def api_style_logo(file: UploadFile = File(...)):
    raw = await file.read(MAX_LOGO + 1)
    try:
        set_logo(raw)
    except OutlineError as e:
        raise HTTPException(400, str(e))
    return _style_out()


@router.delete("/api/slides/style/logo")
def api_style_logo_remove():
    remove_logo()
    return _style_out()


@router.get("/api/slides/style/logo")
def api_style_logo_get():
    p = _logo_path()
    if not p.is_file():
        raise HTTPException(404, "No logo")
    return Response(p.read_bytes(), media_type="image/png", headers={"Cache-Control": "no-cache"})


class ConvertIn(BaseModel):
    text: str
    messages: list = []
    make: str = ""


@router.post("/api/slides/convert")
def api_convert(body: ConvertIn):
    """"turn this chart into a slide": the answer that shows a figure or table already in the chat as a slide, made
    here with no AI (app/slides_convert.py); {} when it needs the AI (the chat then asks it, as if Slides was picked)."""
    from .slides_convert import build
    msgs = [m for m in (body.messages or [])[-12:] if isinstance(m, (str, dict))]
    return build(body.text[:400], msgs, body.make or "") or {}


class TypeIn(BaseModel):
    text: str
    current: dict | None = None


@router.post("/api/slides/type")
def api_type(body: TypeIn):
    """"titles in Georgia 36 pt": the deck's new fonts and sizes (app/slidetype.py), read with no AI; {} when the
    message asks for something else."""
    from .slidetype import request
    return request(body.text[:400], body.current) or {}


@router.post("/api/slides/preview")
def api_preview(body: PreviewIn):
    outline, warnings = _outline(body.src, body.outline)
    try:
        out = preview(outline, body.template, body.figures, body.aspects, body.question)
    except Exception as e:  # a template that python-pptx can't read: preview in the default theme
        out = preview(outline, "@lab", body.figures, question=body.question)
        warnings.append(f"the template couldn't be read ({type(e).__name__}); showing the Lab theme")
    from . import slides_lint as L
    for w in warnings:  # what the content check repaired in the outline, on that slide's score (the editor shows it)
        m = re.match(r"slide (\d+)[: ]\s*(.+)$", w)
        if not m or "no title" in w:  # (a missing title is already on the score)
            continue
        pl = next((q for q in out.get("planned") or [] if q.get("src") == int(m.group(1)) - 1 and "quality" in q), None)
        if pl:
            L.note(pl, 5, m.group(2)[:1].upper() + m.group(2)[1:])
    return {"outline": outline, "warnings": warnings, **out}


# ---------------------------------------------------------------- opening a deck in PowerPoint
MAC_PPT = ("/Applications/Microsoft PowerPoint.app", "~/Applications/Microsoft PowerPoint.app")
WIN_PPT = (r"Microsoft Office\root\Office16\POWERPNT.EXE", r"Microsoft Office\root\Office15\POWERPNT.EXE",
           r"Microsoft Office\Office16\POWERPNT.EXE", r"Microsoft Office\Office15\POWERPNT.EXE")


def _win_reg(root: str, key: str, value: str = "") -> str:
    try:
        import winreg
        hive = {"HKLM": winreg.HKEY_LOCAL_MACHINE, "HKCU": winreg.HKEY_CURRENT_USER, "HKCR": winreg.HKEY_CLASSES_ROOT}[root]
        with winreg.OpenKey(hive, key) as k:
            return str(winreg.QueryValueEx(k, value)[0] or "")
    except Exception:  # noqa: BLE001 (not Windows, or no such key)
        return ""


def powerpoint_launch(path: str, platform: str | None = None, exists=None, reg=None, env=None):
    """How to open path in PowerPoint on this computer: ("exec", argv), ("startfile", path) when Windows opens
    .pptx files with PowerPoint anyway, or None (no PowerPoint: Linux, or not installed). Never the system's
    default app for .pptx, which on a Mac is often Keynote. platform, exists, reg and env are for the tests."""
    import os
    import sys
    if platform is None and os.environ.get("RB_POWERPOINT") == "0":  # tests and servers: never start PowerPoint
        return None
    platform = platform or sys.platform
    exists = exists or os.path.exists
    reg = reg or _win_reg
    env = os.environ if env is None else env
    if platform == "darwin":
        if any(exists(os.path.expanduser(a)) for a in MAC_PPT):
            return ("exec", ["open", "-a", "Microsoft PowerPoint", path])
        return None
    if platform.startswith("win"):
        for root in ("HKLM", "HKCU"):  # where Office registers it ("App Paths"), any version or install type
            exe = reg(root, r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\POWERPNT.EXE")
            if exe and exists(exe.strip('"')):
                return ("exec", [exe.strip('"'), path])
        for base in (env.get("ProgramFiles"), env.get("ProgramFiles(x86)"), env.get("ProgramW6432")):
            for rel in WIN_PPT:
                if base and exists(f"{base}\\{rel}"):
                    return ("exec", [f"{base}\\{rel}", path])
        prog = reg("HKCR", ".pptx")  # opened by double-click with PowerPoint: then the default app is fine
        if prog.lower().startswith("powerpoint."):
            return ("startfile", path)
        return None
    return None  # Linux and others: no PowerPoint


_ppt_cache: dict = {}


def has_powerpoint() -> bool:
    if "v" not in _ppt_cache:
        _ppt_cache["v"] = powerpoint_launch("x.pptx") is not None
    return _ppt_cache["v"]


def _save_for_opening(raw: bytes, name: str) -> Path:
    """The deck in your Downloads folder (or the app's own folder when there is none), never over another file."""
    folder = Path.home() / "Downloads"
    if not folder.is_dir():
        folder = paths.user_data_dir() / "slides" / "opened"
        folder.mkdir(parents=True, exist_ok=True)
    stem, ext = Path(name).stem or "Slides", ".pptx"
    p, n = folder / f"{stem}{ext}", 2
    while p.exists():
        p, n = folder / f"{stem} ({n}){ext}", n + 1
    fsio.write_atomic(p, raw)
    return p


@router.post("/api/slides/open")
def api_open(body: ExportIn):
    """Make the deck and open it in PowerPoint. Only a file the app has just made is opened: the page sends the
    outline, never a path."""
    how = powerpoint_launch("")
    if how is None:
        return {"opened": False, "reason": "PowerPoint isn't installed on this computer: presenting in the browser"}
    outline, _w = _outline(body.src, body.outline)
    figures = {k: v for k, v in list((body.figures or {}).items())[:30] if isinstance(v, str)}
    try:
        raw, name = export(outline, body.template or outline.get("template", ""), figures, ctx.cite_label,
                           charts=body.charts)
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(500, f"The slides couldn't be made: {type(e).__name__}: {e}")
    font_note, chart_note = export_font_note(), export_chart_note()
    p = _save_for_opening(raw, name)
    kind, arg = powerpoint_launch(str(p))
    try:
        if kind == "exec":
            import subprocess
            subprocess.Popen(arg, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL)
        else:
            import os
            os.startfile(arg)  # noqa: S606 (a .pptx the app just made, opened by PowerPoint)
    except OSError as e:
        return {"opened": False, "path": str(p), "reason": f"PowerPoint didn't start ({e}): presenting in the browser"}
    return {"opened": True, "app": "PowerPoint", "path": str(p), "name": p.name, "font_note": font_note, "chart_note": chart_note, "link_note": export_link_note()}


@router.post("/api/slides/export")
def api_export(body: ExportIn):
    outline, _w = _outline(body.src, body.outline)
    figures = {k: v for k, v in list((body.figures or {}).items())[:30] if isinstance(v, str)}
    try:
        raw, name = export(outline, body.template or outline.get("template", ""), figures, ctx.cite_label,
                           charts=body.charts)
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(500, f"The slides couldn't be made: {type(e).__name__}: {e}")
    font_note, chart_note = export_font_note(), export_chart_note()
    try:  # the shared one-time download link (app/savefile_api.py), saved the same way in every window
        from . import savefile_api
        url = savefile_api.save_file(savefile_api.SaveIn(name=name, mime=PPTX_MIME, data=base64.b64encode(raw).decode()))["url"]
    except ImportError:
        token = secrets.token_urlsafe(18)
        with _lock:
            now = time.monotonic()
            for k in [k for k, v in _files.items() if v[0] < now]:
                _files.pop(k, None)
            _files[token] = (now + 600, name, raw)
        url = f"/api/slides/file/{token}"
    return {"url": url, "name": name, "slides": len(outline["slides"]), "bytes": len(raw), "font_note": font_note, "chart_note": chart_note,
            "link_note": export_link_note()}


class PdfIn(BaseModel):
    src: str = ""
    outline: dict | None = None
    template: str = ""
    figures: dict[str, dict] = {}  # {"1": {"svg": the figure as SVG text, "png": a data: URL, "bg": colour under it}}
    count: int = 0                 # how many figures the answer has drawn
    aspects: list = []
    question: str = ""
    handout: dict | None = None    # {"per": 1 | 2 | 3 | 4 | 6, "notes": bool, "paper": "a4" | "letter" | ""}
    locale: str = ""               # the page's language ("en-US"): Letter or A4 when no paper is chosen
    anyway: bool = False           # make it even when a figure can't be added (the answer says which)


def _pdf_figures(raw: dict) -> tuple[dict, list[str]]:
    """The figures the page sent, each checked: an SVG the PDF can draw as vectors, else its picture. Also the
    numbers of those whose SVG can't be drawn and that came without a picture (the page sends it then)."""
    from . import figpdf
    out, need = {}, []
    for k, v in list((raw or {}).items())[:30]:
        if not isinstance(v, dict):
            continue
        svg = v.get("svg") if isinstance(v.get("svg"), str) and len(v["svg"]) <= MAX_FIGURE else None
        png = v.get("png") if isinstance(v.get("png"), str) and _decode_figure(v["png"]) is not None else None
        if svg:
            try:
                figpdf.to_pdf(svg)
            except Exception:  # noqa: BLE001 (a filter, a mask, text the drawer can't place: its picture instead)
                svg = None
        if not svg and not png:
            need.append(str(k))
            continue
        out[str(k)] = {"svg": svg, "png": png, "bg": str(v.get("bg") or "#fff")[:40]}
    return out, need


# ---------------------------------------------------------------- a paper's figure on a slide (app/slides_paperfig.py)
def _paper_note(nid: str) -> dict:
    store = library()
    if store is None:
        raise HTTPException(503, "The library isn't open.")
    try:
        return store.get(nid)
    except Exception:  # noqa: BLE001 (KeyError for an unknown or malformed id)
        raise HTTPException(404, "That paper is not in the library.")


@router.get("/api/slides/paperfig/papers")
def api_paperfig_papers(q: str = "", limit: int = 30):
    """The papers a figure can be taken from: those with a PDF on this computer, matching `q` (words of the title,
    an author, the year), the most recently changed first."""
    from . import slides_paperfig as Pf
    store = library()
    if store is None:
        return {"papers": []}
    words = [w for w in re.split(r"\s+", q.lower().strip()) if w][:8]
    out = []
    notes = [n for n in store.all() if n.get("type") == "paper"]
    notes.sort(key=lambda n: str(n.get("updated") or n.get("created") or ""), reverse=True)
    for n in notes:
        hay = " ".join([str(n.get("title") or ""), " ".join(str(a) for a in n.get("authors") or []), str(n.get("year") or ""),
                        str(n.get("id") or "")]).lower()
        if any(w not in hay for w in words):
            continue
        if Pf._pdf(store, n["id"]) is None:
            continue
        authors = n.get("authors") or []
        who = (str(authors[0]).split(",")[0].strip() if "," in str(authors[0]) else str(authors[0]).split()[-1]) if authors else ""
        out.append({"id": n["id"], "title": str(n.get("title") or n["id"])[:200],
                    "label": " ".join(x for x in (who + (" et al." if len(authors) > 2 else ""), str(n.get("year") or "")) if x)})
        if len(out) >= max(1, min(int(limit or 30), 100)):
            break
    return {"papers": out}


@router.get("/api/slides/paperfig/{nid}")
def api_paperfig(nid: str):
    """The figures found in a paper's PDF, each with the address of its picture, and what a credit says of the
    paper: {"state": "ready" | "no_pdf", "figures": [{"n", "page", "box", "conf", "caption", "thumb", "aspect"}],
    "pages", "sizes", "credit", "reference", "key", "label", "title", "permission"}."""
    from . import pdftext, slides_paperfig as Pf
    note = _paper_note(nid)
    parts = Pf.cite_parts(note)
    base = {"id": nid, "title": str(note.get("title") or "")[:200], "label": " ".join(x for x in (parts["who"], parts["year"]) if x),
            "key": parts["key"], "reference": parts["reference"], "permission": Pf.PERMISSION,
            "credit": Pf.credit(note, "", "from", parts)}
    try:
        d = Pf.get(library(), nid)
    except pdftext.PdfError as e:
        raise HTTPException(422, f"The paper's PDF couldn't be read for its figures: {e}.")
    if d is None:
        return {**base, "state": "no_pdf", "figures": [], "pages": 0, "sizes": []}
    figs = []
    for f in d["figures"]:
        o = {"n": f["n"], "page": f["page"], "box": f.get("box"), "conf": f.get("conf") or "low",
             "caption": str(f.get("caption") or "")[:400], "credit": Pf.credit(note, f["n"], "from", parts)}
        if f.get("box") and o["conf"] == "ok":
            w, h = f["box"][2] - f["box"][0], f["box"][3] - f["box"][1]
            o["aspect"] = round(w / h, 3) if h > 0 else None
            o["thumb"] = Pf._url(nid, f["page"], f["box"], Pf.THUMB)
        figs.append(o)
    return {**base, "state": "ready", "figures": figs, "pages": int(d.get("pages") or 0), "sizes": d.get("sizes") or []}


@router.get("/api/slides/paperfig/{nid}/image")
def api_paperfig_image(nid: str, page: int = 1, box: str = "", side: int = 1600):
    """A PNG of a page of the paper, or of the part of it in `box` ("left,bottom,right,top" in PDF points), at
    most `side` pixels on its long side."""
    from . import pdftext, slides_paperfig as Pf
    _paper_note(nid)
    b = None
    if box:
        try:
            b = [float(v) for v in box.split(",")]
        except ValueError:
            b = []
        if len(b) != 4 or not all(math.isfinite(v) and 0 <= v <= 20000 for v in b):
            raise HTTPException(400, "box must be left,bottom,right,top in points")
    side = min((Pf.THUMB, Pf.PAGE_SIDE, 1600, Pf.CROP_SIDE), key=lambda v: abs(v - int(side or 1600)))  # a few sizes: they are kept
    try:
        png = Pf.image(library(), nid, int(page), b, side)
    except pdftext.PdfError as e:
        raise HTTPException(422, f"The paper's PDF couldn't be read: {e}.")
    if png is None:
        raise HTTPException(404, "No such page or part of it in this paper")
    return Response(png, media_type="image/png", headers={"Cache-Control": "private, max-age=600"})


@router.post("/api/slides/pdf")
def api_pdf(body: PdfIn):
    """The deck as a PDF (one slide per page), or a handout of it (app/slides_pdf.py). Saved through the shared
    one-time link, like the .pptx."""
    from . import slides_pdf as P
    outline, _w = _outline(body.src, body.outline)
    figures, need = _pdf_figures(body.figures)
    if need and not body.anyway:
        return {"need": need}
    try:
        view = preview(outline, body.template or outline.get("template", ""), body.count, body.aspects, body.question)
        for k, url in _paper_pictures({k: f for k, f in (view.get("paper_figs") or {}).items()}).items():
            figures[k] = {"svg": None, "png": url, "bg": "#fff"}  # a paper's figure: its crop, on white
        title = str(outline.get("title") or "Slides")
        if body.handout is not None:
            h = body.handout
            try:
                per = int(h.get("per") or 3)
            except (TypeError, ValueError):
                per = 3
            paper = P.paper_for(str(h.get("paper") or ""), body.locale)
            raw, notes = P.handout_pdf(view, figures, per, bool(h.get("notes")), paper, title)
            name = f"{savefile_name(title)} handout.pdf"
        else:
            paper = ""
            raw, notes = P.deck_pdf(view, figures, title)
            name = f"{savefile_name(title)}.pdf"
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(500, f"The PDF couldn't be made: {type(e).__name__}: {e}")
    from . import savefile_api
    url = savefile_api.save_file(savefile_api.SaveIn(name=name, mime="application/pdf", data=base64.b64encode(raw).decode()))["url"]
    return {"url": url, "name": name, "slides": len(view.get("planned") or []), "bytes": len(raw), "paper": paper,
            "note": " ".join(notes)}


def savefile_name(title: str) -> str:
    from . import savefile_api
    return savefile_api.tidy_name(title, "Slides", 80)


@router.get("/api/slides/file/{token}")
def api_file(token: str):
    with _lock:
        item = _files.pop(token, None)
    if item is None:
        raise HTTPException(404, "That file is no longer here: download it again")
    _, name, raw = item
    from urllib.parse import quote
    ascii_name = name.encode("ascii", "replace").decode().replace("?", "_")
    return Response(raw, media_type=PPTX_MIME, headers={
        "Content-Disposition": f"attachment; filename=\"{ascii_name}\"; filename*=UTF-8''{quote(name)}",
        "Cache-Control": "no-store"})


REVISE_INSTRUCTION = (
    "Revise these slides as the user asks (REQUEST below). Reply with ONLY one ```slides block holding the whole "
    "revised outline as JSON, in the same format (\"title\", then \"slides\": each with \"layout\" one of title, "
    "section, bullets, two-column, figure, stat, table, process, image, quote, agenda, references, closing; \"title\", "
    "short \"bullets\", \"notes\", \"cite\"; stat has \"stat\" and \"label\", table \"columns\" and \"rows\", "
    "process \"steps\": [{\"title\", \"text\"}]). Titles state the takeaway. Keep what the request doesn't change, "
    "keep citations and figure numbers, keep bullets short.")


@router.post("/api/slides/revise")
def api_revise(body: ReviseIn):
    outline, _w = _outline(body.src, body.outline)
    instr = (body.instruction or "").strip()[:2000]
    if not instr:
        raise HTTPException(400, "Say how to revise them")
    if ctx.ask is None:
        raise HTTPException(503, "No AI agent is connected")
    context = f"SLIDES:\n```slides\n{dumps(outline)}\n```\n\nREQUEST: {instr}"
    text = ctx.ask(REVISE_INSTRUCTION, context, "slides revise", None, typed=len(instr))  # privacy check and send log in ask
    m = re.search(r"(?<!`)```[ \t]*slides[^\n]*\n(.*?)\n?```", text or "", re.S | re.I) or \
        re.search(r"(?<!`)```[^\n]*\n(.*?)\n?```", text or "", re.S)
    raw = (m.group(1) if m else text or "").strip()
    try:
        revised, warnings = normalize(raw)
    except OutlineError as e:
        raise HTTPException(502, f"The AI's revision couldn't be read ({e}). Try again, or edit the slides yourself.")
    if outline.get("template") and not revised.get("template"):
        revised["template"] = outline["template"]
    return {"src": dumps(revised), "outline": revised, "warnings": warnings}


def install(app, *, ask=None, cite_label=None, store=None) -> None:
    ctx.ask, ctx.cite_label = ask, cite_label
    if store is not None:
        ctx.store = store
    app.include_router(router)
