"""Slides from your own PowerPoint template, made by any AI agent and filled in by the app.

The AI writes a ```slides block: a short JSON outline (a title, then slides of a few kinds: title, section,
bullets, two-column, figure, quote, closing), each with a title, short bullets, speaker notes and an optional
citation. The app does the rest, the same for every AI agent and on every computer (python-pptx, no Office):

  normalize(src)        reads the outline leniently (synonyms, a bare list, bullets as text) and says plainly
                        what is wrong when it can't, so the automatic repair (POST /api/blocks/repair) can fix it
  theme(template)       what the page needs to preview slides in the template's look: slide size, theme colours
                        and fonts, background colour or picture, logos on the master, and where each kind of
                        slide puts its title, text and picture (read from the template's own layouts)
  export(outline, ...)  a .pptx made from the template's own layouts and placeholders: the template's sample
                        slides are left out, speaker notes go in the notes, a citation goes in a small line at
                        the bottom and in the notes, figures (drawn by the page as PNG) go in picture placeholders

Templates (.pptx) live in the app's data folder (app/paths.py user_data_dir()/slides/templates), several at
once, one of them the default; without one, a clean built-in 16:9 template is used.

Endpoints (installed by app/server.py):
  GET    /api/slides/templates               {templates: [{id, name, size, layouts}], default}
  POST   /api/slides/templates               multipart file (.pptx) -> the template
  PUT    /api/slides/templates/default       {id} ("" = the built-in one)
  DELETE /api/slides/templates/{id}
  POST   /api/slides/preview                 {src, template?} -> {outline, theme, warnings} (400 with what's wrong)
  POST   /api/slides/export                  {outline | src, template?, figures?: {n: data URL}} -> {url, name}
  POST   /api/slides/revise                  {outline | src, instruction} -> {src}: the AI agent revises them
Nothing here sends anything to an AI except /revise, which goes through the usual privacy check.
"""
from __future__ import annotations

import base64
import io
import json
import re
import secrets
import threading
import time
from pathlib import Path

from fastapi import APIRouter, File, HTTPException, Response, UploadFile
from pydantic import BaseModel

from . import paths

router = APIRouter()

KINDS = ("title", "section", "bullets", "two-column", "figure", "quote", "closing")
SYNONYMS = {
    "title": "title", "title-slide": "title", "cover": "title", "titleslide": "title",
    "section": "section", "section-header": "section", "divider": "section", "header": "section",
    "bullets": "bullets", "bullet": "bullets", "content": "bullets", "text": "bullets", "list": "bullets",
    "title-and-content": "bullets", "points": "bullets",
    "two-column": "two-column", "two-columns": "two-column", "columns": "two-column", "comparison": "two-column",
    "twocolumn": "two-column", "2-column": "two-column", "2col": "two-column", "two-content": "two-column",
    "figure": "figure", "image": "figure", "picture": "figure", "image-or-figure": "figure", "chart": "figure",
    "diagram": "figure", "graph": "figure",
    "quote": "quote", "quotation": "quote",
    "closing": "closing", "end": "closing", "thanks": "closing", "thank-you": "closing", "questions": "closing",
    "final": "closing",
}
MAX_SLIDES = 60
MAX_BULLETS = 12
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


def _text(v, cap: int = MAX_TEXT) -> str:
    if v is None:
        return ""
    if isinstance(v, (list, tuple)):
        v = " ".join(_text(x, cap) for x in v)
    s = re.sub(r"\s+", " ", str(v)).strip()
    return s[:cap]


def _items(v) -> list:
    """Bullets as [text | [sub-bullet texts]]: a list (an inner list is the previous bullet's sub-bullets, a
    {"text", "sub"} object works too), or text with one bullet per line ("  - " indented lines are sub-bullets)."""
    out: list = []
    if v is None:
        return out
    if isinstance(v, str):
        for line in v.splitlines():
            if not line.strip():
                continue
            sub = bool(re.match(r"^(\s{2,}|\t)", line))
            t = _text(re.sub(r"^\s*([-*•]|\d+[.)])\s+", "", line))
            if not t:
                continue
            if sub and out and isinstance(out[-1], str):
                out.append([t])
            elif sub and out and isinstance(out[-1], list):
                out[-1].append(t)
            else:
                out.append(t)
        return out[:MAX_BULLETS * 2]
    if isinstance(v, dict):
        v = [v]
    if not isinstance(v, (list, tuple)):
        return [_text(v)] if _text(v) else []
    for x in v:
        if isinstance(x, dict):
            t = _text(x.get("text") or x.get("title") or x.get("point"))
            if t:
                out.append(t)
            sub = [_text(s) for s in (x.get("sub") or x.get("bullets") or x.get("children") or []) if _text(s)]
            if sub:
                out.append(sub[:MAX_BULLETS])
        elif isinstance(x, (list, tuple)):
            sub = [_text(s) for s in x if _text(s)]
            if sub:
                out.append(sub[:MAX_BULLETS])
        else:
            t = _text(re.sub(r"^\s*([-*•])\s+", "", str(x)))
            if t:
                out.append(t)
    return out[:MAX_BULLETS * 2]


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
        slide = {"layout": kind, "title": _text(s.get("title") or s.get("heading"), 200)}
        if kind in ("title", "section", "closing"):
            sub = s.get("subtitle") or s.get("sub") or s.get("text")
            if not sub and kind != "section" and s.get("bullets"):
                sub = "\n".join(x for x in _items(s.get("bullets")) if isinstance(x, str))
            slide["subtitle"] = _text(sub, 300)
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
        if kind == "figure":
            f = s.get("figure", s.get("image"))
            try:
                n = int(str(f).strip().lstrip("#")) if f not in (None, "") else 0
            except ValueError:
                n = 0
            slide["figure"] = max(0, min(n, 50))
            slide["caption"] = _text(s.get("caption"), 300)
            if s.get("bullets"):
                slide["bullets"] = _items(s.get("bullets"))[:4]
        if kind == "quote":
            slide["quote"] = _text(s.get("quote") or s.get("text") or s.get("subtitle"), 500)
            slide["by"] = _text(s.get("by") or s.get("author") or s.get("source"), 160)
            if not slide["quote"]:
                warnings.append(f"slide {i + 1}: a quote slide without a \"quote\"")
        slide["notes"] = _text(s.get("notes") or s.get("speaker_notes") or s.get("script"), 3000)
        slide["cite"] = _cites(s.get("cite") or s.get("cites") or s.get("citation") or s.get("source")
                               if kind != "quote" else s.get("cite") or s.get("citation"))
        if not slide["title"] and kind not in ("quote", "figure"):
            if kind == "bullets" and slide.get("bullets"):
                pass
            else:
                warnings.append(f"slide {i + 1} has no title")
        out.append(slide)
    outline = {"title": _text(data.get("title") or (out[0]["title"] if out else ""), 200), "slides": out}
    t = data.get("template")
    if isinstance(t, str) and re.fullmatch(r"[A-Za-z0-9_-]{1,64}", t):
        outline["template"] = t
    return outline, warnings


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


def _names() -> dict:
    p = templates_dir() / "names.json"
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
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


def add_template(name: str, raw: bytes) -> dict:
    if len(raw) > MAX_TEMPLATE:
        raise OutlineError("that template is too large (60 MB at most)")
    if not raw.startswith(b"PK"):
        raise OutlineError("that isn't a PowerPoint file (.pptx)")
    try:
        prs = _open(io.BytesIO(raw))
    except Exception as e:  # python-pptx raises several kinds for a broken or non-pptx file
        raise OutlineError(f"PowerPoint couldn't be read from that file ({type(e).__name__})")
    tid = _tid(name)
    (templates_dir() / f"{tid}.pptx").write_bytes(raw)
    names = _names()
    names[tid] = Path(name).stem[:80] or tid
    _save_names(names)
    if not default_id():
        paths.save_settings({"slides_template": tid})
    return {"id": tid, "name": names[tid], "size": len(raw), "layouts": [l.name for l in prs.slide_layouts]}


def remove_template(tid: str) -> None:
    p = _path(tid)
    if p is None:
        raise KeyError(tid)
    p.unlink()
    names = _names()
    names.pop(tid, None)
    _save_names(names)
    if paths.load_settings().get("slides_template") == tid:
        paths.save_settings({"slides_template": ""})


def set_default(tid: str) -> None:
    if tid and _path(tid) is None:
        raise KeyError(tid)
    paths.save_settings({"slides_template": tid})


# ---------------------------------------------------------------- python-pptx helpers
def _open(src=None):
    from pptx import Presentation
    return Presentation(src)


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
    return prs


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


def _layout_info(layout) -> dict:
    K = _ph_kinds()
    info = {"name": layout.name or "", "title": None, "center": False, "subtitle": None, "body": [], "picture": None,
            "other": 0}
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
        s += 1 if has_t and nb == 0 and not li["picture"] else 0
    elif kind == "section":
        s = (10 if "section" in name else 0) + (3 if has_t and nb <= 1 and not li["picture"] else 0)
    elif kind == "bullets":
        s = (8 if has_t and nb == 1 else 0) + (4 if "title and content" in name or "title, content" in name else 0)
        s -= 3 if li["center"] else 0
    elif kind == "two-column":
        s = (8 if has_t and nb >= 2 else 0) + (4 if "two content" in name else 0) + (1 if "comparison" in name else 0)
        s -= 2 if nb > 2 and "comparison" not in name else 0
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


def choose_layouts(prs) -> dict:
    """{kind: layout} for each kind of slide, from the template's own layouts (by their placeholders and
    names), with a fallback: bullets' layout, else any layout with a title, else the first."""
    infos = [(l, _layout_info(l)) for l in prs.slide_layouts]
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


# ---------------------------------------------------------------- the template's look, for the preview
A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
PNS = "{http://schemas.openxmlformats.org/presentationml/2006/main}"
RNS = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"


def _safe_xml(blob: bytes):
    from lxml import etree
    parser = etree.XMLParser(resolve_entities=False, no_network=True, huge_tree=False)
    return etree.fromstring(blob, parser)


def _scheme(prs) -> tuple[dict, dict]:
    """(theme colours {dk1, lt1, dk2, lt2, accent1..6} as #rrggbb, fonts {major, minor})."""
    from pptx.opc.constants import RELATIONSHIP_TYPE as RT
    colors, fonts = {}, {}
    try:
        theme = _safe_xml(prs.slide_master.part.part_related_by(RT.THEME).blob)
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


def _remove(shape) -> None:
    el = shape._element
    el.getparent().remove(el)


def _fit_picture(slide, blob: bytes, box: tuple[int, int, int, int]) -> None:
    """A picture fitted inside box (left, top, width, height), centred, keeping its proportions."""
    from PIL import Image
    im = Image.open(io.BytesIO(blob))
    iw, ih = im.size
    left, top, w, h = box
    k = min(w / iw, h / ih)
    pw, ph = int(iw * k), int(ih * k)
    slide.shapes.add_picture(io.BytesIO(blob), left + (w - pw) // 2, top + (h - ph) // 2, pw, ph)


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


def export(outline: dict, tid: str = "", figures: dict | None = None, cite_label=None) -> tuple[bytes, str]:
    """(.pptx bytes, file name) for a normalized outline, from the template's own layouts."""
    from pptx.util import Pt, Emu
    from pptx.dml.color import RGBColor
    prs, _used = _load(tid or outline.get("template", ""))
    _clear_slides(prs)
    layouts = choose_layouts(prs)
    sw, sh = int(prs.slide_width), int(prs.slide_height)
    figs = {str(k): v for k, v in (figures or {}).items()}
    label = cite_label or (lambda c: c)

    for s in outline["slides"]:
        kind = s["layout"]
        if kind == "figure" and (not s.get("figure") or _decode_figure(figs.get(str(s.get("figure")), "")) is None):
            # no picture to put on it (none drawn, or one that can't be read): a picture layout would come out as
            # an empty picture box, so it becomes a plain slide with its points (and the caption as a point)
            s = {**s, "layout": "bullets",
                 "bullets": list(s.get("bullets") or []) + ([s["caption"]] if s.get("caption") else [])}
            kind = "bullets"
        layout = layouts.get(kind) or prs.slide_layouts[0]
        slide = prs.slides.add_slide(layout)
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
        used = set()

        def put_title(text):
            if title_ph is not None and text:
                title_ph.text_frame.text = text
                used.add(title_ph.shape_id)

        def body_or_box(i, fallback_box):
            if i < len(bodies):
                used.add(bodies[i].shape_id)
                return bodies[i].text_frame
            left, top, w, h = fallback_box
            tb = slide.shapes.add_textbox(left, top, w, h)
            tb.text_frame.word_wrap = True
            return tb.text_frame

        margin = int(sw * 0.07)
        title_bottom = int((title_ph.top + title_ph.height) if title_ph is not None and title_ph.top is not None else sh * 0.22)
        content = (margin, title_bottom + int(sh * 0.03), sw - 2 * margin, int(sh * 0.92) - title_bottom - int(sh * 0.03))

        put_title(s.get("title", "") if kind != "quote" or s.get("title") else "")
        if kind in ("title", "section", "closing"):
            if s.get("subtitle"):
                if sub_ph is not None:
                    sub_ph.text_frame.text = s["subtitle"]
                    used.add(sub_ph.shape_id)
                else:
                    tf = body_or_box(0, content)
                    tf.text = s["subtitle"]
        elif kind == "bullets":
            tf = body_or_box(0, content)
            _set_paragraphs(tf, s.get("bullets") or [], None if bodies else 20)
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
                _autofit(tf)
        elif kind == "figure":
            blob = _decode_figure(figs.get(str(s.get("figure") or ""), "")) if s.get("figure") else None
            area = content
            if s.get("bullets"):  # a few points beside the figure
                side = int(content[2] * 0.36)
                tf = body_or_box(0, (content[0] + content[2] - side, content[1], side, content[3]))
                _set_paragraphs(tf, s["bullets"], None if bodies else 16)
                _autofit(tf)
                area = (content[0], content[1], content[2] - side - margin // 2, content[3])
            if blob is not None:
                if pic_ph is not None:
                    try:
                        placed = pic_ph.insert_picture(io.BytesIO(blob))  # replaces the placeholder
                    except Exception:
                        placed = None
                    if placed is not None:
                        used.add(placed.shape_id)
                    else:
                        _fit_picture(slide, blob, area)
                else:
                    cap_h = int(sh * 0.06) if s.get("caption") else 0
                    _fit_picture(slide, blob, (area[0], area[1], area[2], area[3] - cap_h))
            if s.get("caption"):
                if pic_ph is not None and bodies and not s.get("bullets"):  # the layout's own caption box
                    bodies[0].text_frame.text = s["caption"]
                    used.add(bodies[0].shape_id)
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
            if tf is None:
                target = title_ph if (title_ph is not None and not s.get("title")) else None
                if target is not None:
                    tf = target.text_frame
                    used.add(target.shape_id)
                else:
                    tb = slide.shapes.add_textbox(*content)
                    tb.text_frame.word_wrap = True
                    tf = tb.text_frame
            tf.text = f"“{s.get('quote', '')}”"
            if s.get("by"):
                p = tf.add_paragraph()
                p.text = f"{s['by']}"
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

        cites = [label(c) for c in s.get("cite") or []]
        if cites:
            tb = slide.shapes.add_textbox(margin, int(sh * 0.93), sw - 2 * margin, int(sh * 0.05))
            tb.text_frame.text = "; ".join(cites)
            tb.text_frame.word_wrap = True
            for p in tb.text_frame.paragraphs:
                for r in p.runs:
                    r.font.size = Pt(10)
                    r.font.color.rgb = RGBColor(0x6B, 0x6B, 0x6B)
        notes = s.get("notes") or ""
        if notes or cites:
            slide.notes_slide.notes_text_frame.text = notes + (("\n\nSources: " + "; ".join(cites)) if cites else "")

    buf = io.BytesIO()
    prs.save(buf)
    name = re.sub(r'[\x00-\x1f\\/:*?"<>|]+', " ", outline.get("title") or "Slides").strip()[:80] or "Slides"
    return buf.getvalue(), f"{name}.pptx"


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
        out = re.sub(r"\[\[([^\]|]+)(?:\|[^\]]*)?\]\]", one, c).strip()
        return re.sub(r"(\S)\s+(p\.|pp\.|§)", r"\1, \2", out)
    return label


# ---------------------------------------------------------------- endpoints
class _Ctx:
    ask = None          # (instruction, context, purpose, sources) -> text: the active AI agent
    cite_label = None   # "[[note-id]] p. 3" -> "Author Year, p. 3"


ctx = _Ctx()

PPTX_MIME = "application/vnd.openxmlformats-officedocument.presentationml.presentation"
_files: dict[str, tuple[float, str, bytes]] = {}  # used only when app/savefile_api.py isn't there
_lock = threading.Lock()


class PreviewIn(BaseModel):
    src: str = ""
    template: str = ""


class ExportIn(BaseModel):
    src: str = ""
    outline: dict | None = None
    template: str = ""
    figures: dict[str, str] = {}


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
    return list_templates()


@router.post("/api/slides/templates")
async def api_add_template(file: UploadFile = File(...)):
    raw = await file.read(MAX_TEMPLATE + 1)
    name = file.filename or "template.pptx"
    if not name.lower().endswith(".pptx"):
        raise HTTPException(400, "Choose a PowerPoint file (.pptx). A .potx template can be saved as .pptx first.")
    try:
        return add_template(name, raw)
    except OutlineError as e:
        raise HTTPException(400, str(e))


@router.put("/api/slides/templates/default")
def api_default(body: DefaultIn):
    try:
        set_default(body.id)
    except KeyError:
        raise HTTPException(404, "That template isn't here any more")
    return list_templates()


@router.delete("/api/slides/templates/{tid}")
def api_remove(tid: str):
    try:
        remove_template(tid)
    except KeyError:
        raise HTTPException(404, "That template isn't here any more")
    return list_templates()


@router.post("/api/slides/preview")
def api_preview(body: PreviewIn):
    outline, warnings = _outline(body.src, None)
    try:
        th = theme(body.template or outline.get("template", ""))
    except Exception as e:  # a template that python-pptx can't read: preview in the built-in look
        th = theme("__none__")
        warnings.append(f"the template couldn't be read ({type(e).__name__}); showing the built-in look")
    return {"outline": outline, "theme": th, "warnings": warnings}


@router.post("/api/slides/export")
def api_export(body: ExportIn):
    outline, _w = _outline(body.src, body.outline)
    figures = {k: v for k, v in list((body.figures or {}).items())[:30] if isinstance(v, str)}
    try:
        raw, name = export(outline, body.template or outline.get("template", ""), figures, ctx.cite_label)
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(500, f"The slides couldn't be made: {type(e).__name__}: {e}")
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
    return {"url": url, "name": name, "slides": len(outline["slides"]), "bytes": len(raw)}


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
    "section, bullets, two-column, figure, quote, closing; \"title\", short \"bullets\", \"notes\", \"cite\"). Keep "
    "what the request doesn't change, keep citations and figure numbers, keep bullets short.")


@router.post("/api/slides/revise")
def api_revise(body: ReviseIn):
    outline, _w = _outline(body.src, body.outline)
    instr = (body.instruction or "").strip()[:2000]
    if not instr:
        raise HTTPException(400, "Say how to revise them")
    if ctx.ask is None:
        raise HTTPException(503, "No AI agent is connected")
    context = f"SLIDES:\n```slides\n{dumps(outline)}\n```\n\nREQUEST: {instr}"
    text = ctx.ask(REVISE_INSTRUCTION, context, "slides revise", None)  # privacy check and send log in ask
    m = re.search(r"```[ \t]*slides[^\n]*\n(.*?)\n?```", text or "", re.S | re.I) or \
        re.search(r"```[^\n]*\n(.*?)\n?```", text or "", re.S)
    raw = (m.group(1) if m else text or "").strip()
    try:
        revised, warnings = normalize(raw)
    except OutlineError as e:
        raise HTTPException(502, f"The AI's revision couldn't be read ({e}). Try again, or edit the slides yourself.")
    if outline.get("template") and not revised.get("template"):
        revised["template"] = outline["template"]
    return {"src": dumps(revised), "outline": revised, "warnings": warnings}


def install(app, *, ask=None, cite_label=None) -> None:
    ctx.ask, ctx.cite_label = ask, cite_label
    app.include_router(router)
