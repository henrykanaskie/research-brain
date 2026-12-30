"""A figure of a paper in your library on a slide, with its credit.

"Fig. 3 in [[note-id]]" on a slide is made real here: Figure 3 is found in the paper's PDF by its caption
("Figure 3." or "Fig. 3:" at the start of a line) and the drawing above it (or below, when the caption stands
over its figure), cropped with all its panels and without the caption, and put on the slide with a credit line
built from the paper's citation; the paper joins the deck's references.

    locate(pdf)                  every numbered figure of the PDF: {"pages", "sizes", "figures": [{"n", "page",
                                 "box", "cap_box", "caption", "conf": "ok" | "low"}]}
    get(store, nid)              the same, kept beside the paper's text as <id>.figs.json (as its tables and
                                 equations are, app/pdfitems.py) and made again when the PDF is another one
    image(store, nid, page, box) a PNG of that box of the page (the whole page without a box), kept in the same file
    credit(note, n, how)         "From Bray et al., Nature 2002, Fig. 3."
    resolve(store, outline)      the outline with each paper figure it can show given a figure number of its own
                                 (PAPER_BASE + k), and what the deck needs of each: picture address, proportions,
                                 alternative text, credit, full reference

Where a figure is: boxes are (left, bottom, right, top) in PDF points, origin at the bottom left (as
app/pdflayout.py gives them). A page's text lines are cut into columns; a line as wide as its column in the
body's type size is running text, and a figure never crosses one. From a caption the search goes up to the
nearest running text (or the page's edge): what is drawn in between, with the labels set in it, is the figure.
Nothing drawn there: the same below the caption. Nothing either way, or something too small to be a figure:
"low", and the app offers the page for the user to crop, never a crop it is not sure of.

The PDF is read in the limited child process (app/pdftext.run_limited: this file is its entry point), so a PDF
that hangs or bloats the parser ends only that process.
"""
from __future__ import annotations

import base64
import importlib.util
import json
import os
import re
import sys
import threading
import time
from pathlib import Path

try:
    from .pdfone import alone
except ImportError:  # in the limited child process, which has one thread
    def alone(fn):
        return fn

VERSION = 1
MAX_PAGES = 80
MAX_FIGURES = 60
MAX_IMAGE_BYTES = 24 << 20     # the pictures kept for one paper
THUMB, PAGE_SIDE, CROP_SIDE = 420, 1500, 2600   # long sides in pixels: a thumbnail, a page to crop on, a crop
PAPER_BASE = 100               # a deck's paper figures are its figures 101, 102, ... (the answer's own are 1 to 50)
PERMISSION = "Reusing a published figure may need the publisher's permission. The credit stays on the slide."

CAPTION = re.compile(r"^(?:[Ff]ig(?:ure)?\.?|FIG(?:URE)?\.?)\s*([Ss]?\d{1,3})[a-z]?(?:\s*[.:|]|\s+(?=[A-Z(]))")
REF = re.compile(r"\bfig(?:ure)?s?\.?\s*(S?\d{1,3})\b[^\[]{0,40}\[\[([^\]|]{1,300})(?:\|[^\]]{0,300})?\]\]", re.I)


# ---------------------------------------------------------------- finding figures (runs in the child process)
def _layout_mod():
    if __package__:
        from . import pdflayout
        return pdflayout
    if "rb_pdflayout" not in sys.modules:
        spec = importlib.util.spec_from_file_location("rb_pdflayout", Path(__file__).resolve().with_name("pdflayout.py"))
        mod = importlib.util.module_from_spec(spec)
        sys.modules["rb_pdflayout"] = mod
        spec.loader.exec_module(mod)
    return sys.modules["rb_pdflayout"]


def _graphics(page, W: float, H: float) -> list[tuple]:
    """Boxes of what is drawn on the page that is not text: pictures and vector drawing. A background behind the
    whole page, specks, and the rules across the head and foot of a page are left out."""
    import pypdfium2.raw as raw
    out = []
    try:
        objs = page.get_objects(filter=[raw.FPDF_PAGEOBJ_IMAGE, raw.FPDF_PAGEOBJ_PATH, raw.FPDF_PAGEOBJ_FORM,
                                        raw.FPDF_PAGEOBJ_SHADING], max_depth=3)
        for k, o in enumerate(objs):
            if k > 20000:
                break
            try:
                l, b, r, t = (o.get_bounds() if hasattr(o, "get_bounds") else o.get_pos())
            except Exception:  # noqa: BLE001
                continue
            l, b, r, t = max(0.0, l), max(0.0, b), min(W, r), min(H, t)
            w, h = r - l, t - b
            if w <= 0 and h <= 0:
                continue
            if w * h > 0.85 * W * H or (w < 1 and h < 1):
                continue
            if h < 2.5 and w > 0.6 * W and (b > 0.9 * H or t < 0.1 * H):
                continue
            out.append((l, b, r, t))
    except Exception:  # noqa: BLE001
        return []
    return out


def _segments(L) -> list:
    """The page's lines cut where a column ends (a gap wider than words leave)."""
    out = []
    gap = max(11.0, 1.15 * L.body)
    for ln in L.lines:
        out.extend(ln.segments(gap))
    return out


def _overlap(a0: float, a1: float, b0: float, b1: float) -> float:
    return max(0.0, min(a1, b1) - max(a0, b0))


def figures_on(L, graphics: list[tuple], page_no: int) -> list[dict]:
    """The numbered figures of one page (see the module docstring). L is its app/pdflayout.py Layout."""
    W, H = L.W, L.H
    segs = _segments(L)
    if not segs:
        return []
    # the columns' width: the widest lines of running text
    wide = sorted((s.r - s.l for s in segs if abs(s.size - L.body) <= 0.15 * L.body), reverse=True)
    col_w = wide[len(wide) // 8] if wide else 0.4 * W
    caps = [(i, CAPTION.match(s.text)) for i, s in enumerate(segs)]
    caps = [(i, m) for i, m in caps if m]
    cap_ids = {i for i, _m in caps}

    def full(s) -> bool:
        return (s.r - s.l) >= 0.6 * min(col_w, 0.9 * W) and s.size >= 0.8 * L.body and len(s.text) >= 25
    # running text: lines as wide as the column, and the short last line of a paragraph right under one
    flow = {id(s) for s in segs if full(s)}
    for s in segs:
        if id(s) in flow or abs(s.size - L.body) > 0.15 * L.body:
            continue
        if any(id(q) in flow and 0 <= q.b - s.t <= 1.1 * max(q.h, s.h) and abs(q.l - s.l) <= 0.08 * col_w for q in segs):
            flow.add(id(s))

    def running(s) -> bool:
        return id(s) in flow

    out = []
    for i, m in caps:
        s = segs[i]
        # the caption's lines: those right under its first, in its column
        block = [s]
        below = sorted((q for k, q in enumerate(segs) if k != i and k not in cap_ids and q.t <= s.b + 0.5 * s.h
                        and _overlap(q.l, q.r, s.l - 2, max(s.r, s.l + 0.5 * col_w)) > 0 and q.l >= s.l - 0.25 * col_w),
                       key=lambda q: -q.t)
        last = s
        for q in below:
            if last.b - q.t > 0.9 * max(last.h, q.h) or abs(q.size - s.size) > 0.2 * s.size:
                break
            block.append(q)
            last = q
        cl, cr = min(q.l for q in block), max(q.r for q in block)
        cb, ct = min(q.b for q in block), max(q.t for q in block)
        mid = (cl + cr) / 2
        # how wide the figure may be: the page for a caption across it (or centred on it), else the caption's column
        if col_w > 0.6 * W or cr - cl > 0.55 * W or (0.42 * W <= mid <= 0.58 * W and cl < 0.5 * W < cr):
            zl, zr = 0.0, W
        elif mid < 0.5 * W:
            zl, zr = 0.0, max(cr + 4, 0.5 * W)
        else:
            zl, zr = min(cl - 4, 0.5 * W), W
        in_block = {id(q) for q in block}

        def barrier_above(y):   # the lowest running text (or another caption's block) above y, in these columns
            ys = [q.b for k, q in enumerate(segs) if id(q) not in in_block and q.b >= y - 1 and _overlap(q.l, q.r, zl, zr) > 4
                  and (running(q) or k in cap_ids)]
            return min(ys) if ys else H

        def barrier_below(y):
            ys = [q.t for k, q in enumerate(segs) if id(q) not in in_block and q.t <= y + 1 and _overlap(q.l, q.r, zl, zr) > 4
                  and (running(q) or k in cap_ids)]
            return max(ys) if ys else 0.0

        def drawn(lo, hi):
            return [g for g in graphics if (g[1] + g[3]) / 2 >= lo and (g[1] + g[3]) / 2 <= hi
                    and _overlap(g[0], g[2], zl, zr) > 0.5 * (g[2] - g[0]) and g[3] <= hi + 2 and g[1] >= lo - 2]

        up_lo, up_hi = ct, barrier_above(ct)
        dn_hi, dn_lo = cb, barrier_below(cb)
        up, dn = drawn(up_lo, up_hi), drawn(dn_lo, dn_hi)
        side = None
        if up and dn:
            gap_up = min(g[1] for g in up) - ct
            gap_dn = cb - max(g[3] for g in dn)
            side = "up" if gap_up <= gap_dn + 6 else "dn"
        elif up:
            side = "up"
        elif dn:
            side = "dn"
        fig = {"n": m.group(1).upper(), "page": page_no, "cap_box": [round(v, 2) for v in (cl, cb, cr, ct)],
               "caption": " ".join(q.text for q in block)[:900], "box": None, "conf": "low"}
        if side:
            gs, lo, hi = (up, up_lo, up_hi) if side == "up" else (dn, dn_lo, dn_hi)
            # the block of drawing that touches the caption: walking away from it while the gaps stay small
            gs = sorted(gs, key=(lambda g: g[1]) if side == "up" else (lambda g: -g[3]))
            l, b, r, t = gs[0]
            for g in gs[1:]:
                gap = (g[1] - t) if side == "up" else (b - g[3])
                if gap > 0.09 * H:
                    break
                l, b, r, t = min(l, g[0]), min(b, g[1]), max(r, g[2]), max(t, g[3])
            # the labels set in and around the drawing (axis numbers and titles, panel letters)
            for q in segs:
                if id(q) in in_block or running(q) or q.b < lo - 1 or q.t > hi + 1:
                    continue
                if _overlap(q.l, q.r, l - 46, r + 46) > 0 and _overlap(q.b, q.t, b - 16, t + 16) > 0 \
                        and _overlap(q.l, q.r, zl, zr) > 0.5 * (q.r - q.l):
                    l, b, r, t = min(l, q.l), min(b, q.b), max(r, q.r), max(t, q.t)
            pad = 3.0
            l, r = max(0.0, l - pad), min(W, r + pad)
            b, t = max(lo + 0.5 if side == "up" else lo, b - pad), min(hi - 0.5 if side == "dn" else hi, t + pad)
            area = (r - l) * (t - b)
            ink = sum((g[2] - g[0]) * (g[3] - g[1]) for g in gs) > 0 or len(gs) >= 3
            if area >= 0.012 * W * H and (t - b) >= 28 and (r - l) >= 40 and ink:
                fig["box"] = [round(v, 2) for v in (l, b, r, t)]
                fig["conf"] = "ok"
        out.append(fig)
    return out


@alone
def locate_inprocess(pdf: Path, max_pages: int = MAX_PAGES) -> dict:
    lay = _layout_mod()
    doc = lay.open_pdf(pdf)
    figs: list[dict] = []
    sizes = []
    try:
        total = len(doc)
        for i in range(min(total, max_pages)):
            page = doc[i]
            try:
                W, H = page.get_size()
                sizes.append([round(W, 2), round(H, 2)])
                try:
                    L = lay.layout(page)
                    figs.extend(figures_on(L, _graphics(page, W, H), i + 1))
                except Exception:  # noqa: BLE001 (a page the layout trips on has no figures to offer)
                    continue
            finally:
                page.close()
    finally:
        doc.close()
    # a number found twice (a caption and "Figure 3 shows" at the start of a line): the one with its drawing
    best: dict[str, dict] = {}
    for f in figs:
        cur = best.get(f["n"])
        if cur is None or (cur["conf"] != "ok" and f["conf"] == "ok"):
            best[f["n"]] = f

    def order(f):
        mm = re.match(r"(S?)(\d+)", f["n"])
        return (1 if mm.group(1) else 0, int(mm.group(2)))
    return {"pages": total, "sizes": sizes, "figures": sorted(best.values(), key=order)[:MAX_FIGURES]}


ENOUGH = 0.5  # the part of its time after which a child begins no further page: what it drew is not lost


@alone
def crops_inprocess(pdf: Path, page_nos: list[int], box=None, long_side: int = CROP_SIDE, scale: float = 6.0,
                    marks: bool = True, seconds: float | None = None) -> list[tuple[int, bytes | str | None]]:
    """(page, its PNG, or why it can't be drawn, or None past the last page) for each page, until `seconds` are up."""
    lay, began, out = _layout_mod(), time.monotonic(), []
    doc = lay.open_pdf(pdf)
    try:
        for n in page_nos:
            if not 1 <= n <= len(doc):
                out.append((n, None))
                continue
            if out and seconds is not None and time.monotonic() - began >= seconds:
                break
            try:
                page = doc[n - 1]
                try:
                    W, H = page.get_size()
                    b = tuple(box) if box else (0.0, 0.0, W, H)
                    out.append((n, lay.crop_png(page, b, scale=scale, long_side=long_side, marks=marks)))
                finally:
                    page.close()
            except Exception as e:  # noqa: BLE001  (one page can't be drawn: the others can)
                out.append((n, f"{type(e).__name__}: {e}"[:200]))
    finally:
        doc.close()
    return out


def crop_inprocess(pdf: Path, page_no: int, box, long_side: int, scale: float = 6.0, marks: bool = True) -> bytes:
    return _one(crops_inprocess(pdf, [page_no], box, long_side, scale, marks))


def _one(drawn: list[tuple[int, bytes | str | None]]) -> bytes:
    from . import pdftext
    ((n, got),) = drawn
    if got is None:
        raise IndexError(n)
    if isinstance(got, str):
        raise pdftext.PdfError(got)
    return got


def _child(args: list[str], stop=None) -> dict:
    from . import pdftext
    raw = pdftext.run_limited(Path(__file__).resolve(), args, stop)
    try:
        out = json.loads(raw.decode("utf-8"))
    except ValueError:
        raise pdftext.PdfError("the PDF reader gave no answer")
    if not isinstance(out, dict) or "error" in out:
        raise pdftext.PdfError(str((out or {}).get("error") or "the PDF reader gave no answer")[:200])
    return out


def _check_size(pdf: Path) -> None:
    from . import pdftext
    try:
        size = Path(pdf).stat().st_size
    except OSError as e:
        raise pdftext.PdfError(f"the file can't be read ({e})")
    if pdftext.MAX_FILE_MB and size > pdftext.MAX_FILE_MB << 20:
        raise pdftext.PdfError("the PDF is too large to read")


def locate(pdf: Path, max_pages: int = MAX_PAGES, stop=None) -> dict:
    """locate_inprocess() in the limited child process. Raises pdftext.PdfError."""
    from . import pdftext
    _check_size(pdf)
    if os.environ.get("RB_PDF_INPROCESS") == "1":
        return locate_inprocess(Path(pdf), max_pages)
    try:
        out = _child(["locate", str(pdf), str(int(max_pages))], stop)
    except pdftext.NoChild:
        return locate_inprocess(Path(pdf), max_pages)
    if not isinstance(out.get("figures"), list):
        raise pdftext.PdfError("the PDF reader gave no answer")
    return out


def crop(pdf: Path, page_no: int, box=None, long_side: int = CROP_SIDE, stop=None, scale: float = 6.0, marks: bool = True) -> bytes:
    """A PNG of `box` of page `page_no` (from 1), or of the whole page, at most `scale` pixels a point: drawn in the
    limited child process. Without `marks`, what was written on the PDF is left out. IndexError past the last page."""
    return _one(crops(pdf, [page_no], box, long_side, stop, scale, marks))


def crops(pdf: Path, page_nos, box=None, long_side: int = CROP_SIDE, stop=None, scale: float = 6.0,
          marks: bool = True) -> list[tuple[int, bytes | str | None]]:
    """The same for several pages, as crops_inprocess gives them: one child draws as many as it has the time for (its
    limits are those of crop), and another goes on from there."""
    from . import pdftext
    _check_size(pdf)
    todo, out = list(dict.fromkeys(int(n) for n in page_nos)), []
    how = {"box": [float(v) for v in box] if box else None, "long_side": int(long_side), "scale": scale, "marks": marks}
    if os.environ.get("RB_PDF_INPROCESS") == "1":
        return crops_inprocess(Path(pdf), todo, **how)
    while todo:
        try:
            got = _child(["crop", str(pdf), json.dumps(todo), json.dumps({**how, "seconds": ENOUGH * pdftext.TIMEOUT})], stop)
        except pdftext.NoChild:
            return out + crops_inprocess(Path(pdf), todo, **how)
        try:
            drawn = [(int(n), base64.b64decode(p["png"], validate=True) if p and "png" in p else p and str(p["error"])) for n, p in got["pages"]]
        except (KeyError, TypeError, ValueError):
            raise pdftext.PdfError("the PDF reader gave no picture")
        if not drawn or [n for n, _p in drawn] != todo[:len(drawn)]:
            raise pdftext.PdfError("the PDF reader gave no picture")
        out, todo = out + drawn, todo[len(drawn):]
    return out


# ---------------------------------------------------------------- kept beside the paper's text
def sidecar_path(store, nid: str) -> Path:
    return store.text_path(nid).with_name(f"{nid}.figs.json")


def _pdf(store, nid: str) -> Path | None:
    try:
        p = store.pdf_path(nid)
    except (KeyError, OSError):
        return None
    return p if p.is_file() else None


def _load(store, nid: str) -> dict | None:
    from . import pdfitems
    try:
        d = json.loads(sidecar_path(store, nid).read_text(encoding="utf-8"))
    except (OSError, ValueError, KeyError):
        return None
    if not isinstance(d, dict) or d.get("v") != VERSION or not isinstance(d.get("figures"), list):
        return None
    pdf = _pdf(store, nid)
    if pdf is not None:
        sig = pdfitems.pdf_sig(pdf)
        if sig is not None and d.get("pdf") != sig:
            return None
    d["images"] = d.get("images") if isinstance(d.get("images"), dict) else {}
    return d


def _save(store, nid: str, d: dict) -> None:
    from . import fsio
    path = sidecar_path(store, nid)
    path.parent.mkdir(parents=True, exist_ok=True)
    fsio.write_atomic(path, json.dumps({**d, "v": VERSION}, ensure_ascii=False) + "\n", path.with_name(f".{path.name}.part"))


_locks: dict[str, threading.Lock] = {}
_guard = threading.Lock()
built = 0   # how many times a PDF was read for its figures (the tests count on the cache)


def _lock(nid: str) -> threading.Lock:
    with _guard:
        return _locks.setdefault(nid, threading.Lock())


def get(store, nid: str, stop=None) -> dict | None:
    """The paper's figures: what is kept, or read from its PDF now and kept. None when it has no PDF here."""
    global built
    from . import pdfitems
    d = _load(store, nid)
    if d is not None:
        return d
    pdf = _pdf(store, nid)
    if pdf is None:
        return None
    with _lock(nid):
        d = _load(store, nid)
        if d is not None:
            return d
        out = locate(pdf, MAX_PAGES, stop)
        built += 1
        d = {"v": VERSION, "pdf": pdfitems.pdf_sig(pdf), "pages": int(out.get("pages") or 0),
             "sizes": out.get("sizes") or [], "figures": [f for f in out["figures"] if isinstance(f, dict)], "images": {}}
        try:
            _save(store, nid, d)
        except OSError as e:
            from . import applog  # (here: this file also runs as a program of its own, outside the package)
            print(f"[research_brain] the figures of {nid} were not kept: {applog.why(e)}")
        return d


def _key(page_no: int, box, side: int) -> str:
    return f"{int(page_no)}|{','.join(f'{float(v):.1f}' for v in box) if box else 'page'}|{int(side)}"


def image(store, nid: str, page_no: int, box=None, long_side: int = CROP_SIDE) -> bytes | None:
    """The picture of `box` on a page of the paper (the page itself without one), from what is kept or drawn now
    and kept. None when the paper has no PDF here or the page is not in it."""
    d = get(store, nid)
    pdf = _pdf(store, nid)
    if d is None:
        return None
    if not 1 <= int(page_no) <= int(d.get("pages") or 0):
        return None
    if box:
        W, H = (d.get("sizes") or [[612, 792]] * int(page_no))[int(page_no) - 1]
        l, b, r, t = (float(v) for v in box)
        l, b, r, t = max(0.0, min(l, r)), max(0.0, min(b, t)), min(float(W), max(l, r)), min(float(H), max(b, t))
        if r - l < 4 or t - b < 4:
            return None
        box = (l, b, r, t)
    key = _key(page_no, box, long_side)
    try:
        return base64.b64decode(d["images"][key], validate=True)
    except (KeyError, ValueError):
        pass
    if pdf is None:
        return None
    png = crop(pdf, int(page_no), box, long_side)
    with _lock(nid):
        cur = _load(store, nid) or d
        imgs = cur.setdefault("images", {})
        imgs[key] = base64.b64encode(png).decode("ascii")
        while sum(len(v) for v in imgs.values()) * 3 // 4 > MAX_IMAGE_BYTES and len(imgs) > 1:
            imgs.pop(next(iter(imgs)))   # the oldest goes first
        try:
            _save(store, nid, cur)
        except OSError:
            pass
    return png


# ---------------------------------------------------------------- the credit and the reference
def _surname(a) -> str:
    if isinstance(a, dict):
        return str(a.get("family") or a.get("literal") or a.get("given") or "").strip()
    a = str(a).strip()
    return a.split(",")[0].strip() if "," in a else (a.split()[-1] if a else "")


def cite_parts(note: dict) -> dict:
    """What a credit says of a paper: {"who": "Bray et al.", "where": "Nature", "year": "2002", "key": its stable
    citation key (app/cite.py), "reference": the full reference as the Cite list formats it}."""
    from . import cite
    try:
        item = cite.csl_for(note)
    except Exception:  # noqa: BLE001
        item = {}
    authors = item.get("author") or note.get("authors") or []
    names = [x for x in (_surname(a) for a in authors) if x]
    who = names[0] + (" et al." if len(names) > 2 else f" and {names[1]}" if len(names) == 2 else "") if names else ""
    year = ""
    try:
        y = cite.year_of(item)
        year = str(y) if y else str(note.get("year") or "")
    except Exception:  # noqa: BLE001
        year = str(note.get("year") or "")
    where = str(item.get("container-title-short") or item.get("container-title") or note.get("venue") or note.get("journal") or "").strip()
    key = ""
    try:
        key = cite.stored_key(note) or cite.base_key(item)
    except Exception:  # noqa: BLE001
        pass
    ref = ""
    try:
        got = cite.format_items([item], mode="bibliography")
        ref = (got.get("entries") or [{}])[0].get("text") or got.get("text") or ""
    except Exception:  # noqa: BLE001
        ref = ""
    if not ref:
        ref = ", ".join(x for x in (who, str(note.get("title") or ""), where, year) if x)
    ref = re.sub(r"^\s*(\[\d+\]|\d+\.)\s*", "", ref).strip()
    return {"who": who or str(note.get("title") or "a paper")[:60], "where": where, "year": year, "key": key,
            "reference": ref[:600]}


def credit(note: dict, n: str, how: str = "from", parts: dict | None = None) -> str:
    """The credit line under a paper's figure: "From Bray et al., Nature 2002, Fig. 3." ("Adapted from" when the
    figure was changed: cropped to a panel, redrawn)."""
    p = parts or cite_parts(note)
    src = " ".join(x for x in (p["where"], p["year"]) if x)
    lead = "Adapted from" if how == "adapted" else "From"
    fig = f"Fig. {n}" if n else ""
    return f"{lead} {', '.join(x for x in (p['who'], src, fig) if x)}."


# ---------------------------------------------------------------- a slide's paper figure
def clean(v) -> dict | None:
    """A slide's "paper_fig" as the outline keeps it: {"note", "n", "page", "crop": [l, b, r, t], "credit",
    "how": "from" | "adapted"}; None when it names no paper."""
    if not isinstance(v, dict):
        return None
    nid = str(v.get("note") or v.get("id") or "").strip()
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,200}", nid):
        return None
    out = {"note": nid}
    n = str(v.get("n") or v.get("figure") or "").strip().upper()
    if re.fullmatch(r"S?\d{1,3}", n):
        out["n"] = n
    try:
        pg = int(v.get("page") or 0)
        if 1 <= pg <= 5000:
            out["page"] = pg
    except (TypeError, ValueError):
        pass
    c = v.get("crop")
    if isinstance(c, (list, tuple)) and len(c) == 4:
        try:
            c = [round(float(x), 1) for x in c]
            if all(0 <= x <= 20000 for x in c) and c[2] - c[0] >= 4 and c[3] - c[1] >= 4:
                out["crop"] = c
        except (TypeError, ValueError):
            pass
    if isinstance(v.get("credit"), str) and v["credit"].strip():
        out["credit"] = " ".join(v["credit"].split())[:240]
    if v.get("how") == "adapted":
        out["how"] = "adapted"
    return out if ("n" in out or ("page" in out and "crop" in out)) else None


def from_text(text) -> dict | None:
    """"Fig. 3 in [[note-id]]" (what the AI writes for a paper's figure) as a paper figure, or None."""
    m = REF.search(str(text or ""))
    return clean({"note": m.group(2).strip(), "n": m.group(1)}) if m else None


def _url(nid: str, page: int, box, side: int = 1600) -> str:
    q = f"page={int(page)}&side={int(side)}"
    if box:
        q += "&box=" + ",".join(f"{float(v):.1f}" for v in box)
    return f"/api/slides/paperfig/{nid}/image?{q}"


def lookup(store, pf: dict) -> dict:
    """What a deck needs of one paper figure: {"status": "ok" | "not_found" | "no_pdf" | "no_paper" | "error",
    "note", "n", "page", "box", "aspect", "alt", "credit", "reference", "key", "label", "url", "why"}."""
    out = {"status": "no_paper", "note": pf["note"], "n": pf.get("n") or ""}
    try:
        note = store.get(pf["note"])
    except Exception:  # noqa: BLE001
        out["why"] = "That paper is not in the library."
        return out
    parts = cite_parts(note)
    how = pf.get("how") or "from"
    out.update(key=parts["key"], reference=parts["reference"], title=str(note.get("title") or "")[:200],
               label=" ".join(x for x in (parts["who"], parts["year"]) if x),
               credit=pf.get("credit") or credit(note, pf.get("n") or "", how, parts), how=how)
    try:
        d = get(store, pf["note"])
    except Exception as e:  # noqa: BLE001 (pdftext.PdfError and whatever the reader raises)
        out.update(status="error", why=f"The paper's PDF couldn't be read: {e}.")
        return out
    if d is None:
        out.update(status="no_pdf", why="This paper has no PDF on this computer.")
        return out
    out["pages"] = int(d.get("pages") or 0)
    found = next((f for f in d["figures"] if f["n"] == pf.get("n")), None)
    page, box, cap = pf.get("page"), pf.get("crop"), ""
    if found:
        cap = found.get("caption") or ""
        if not box and found.get("conf") == "ok":
            page, box = found["page"], found["box"]
        elif not page:
            page = found["page"]
    if not (page and box) or not 1 <= int(page) <= out["pages"]:
        name = f"Figure {pf.get('n')}" if pf.get("n") else "The figure"
        out.update(status="not_found", page=page or 0,
                   why=(f"{name} was found on page {page}, but not where its drawing ends: choose the part of the page to show."
                        if page else f"{name} could not be found in this paper: choose a page and the part of it to show."))
        return out
    w, h = box[2] - box[0], box[3] - box[1]
    out.update(status="ok", page=int(page), box=[float(v) for v in box], aspect=round(w / h, 3) if h > 0 else None,
               alt=_alt(cap, pf.get("n"), out["label"]), caption=cap, url=_url(pf["note"], page, box))
    return out


def _alt(caption: str, n, label: str) -> str:
    """What a screen reader says for the figure: its caption in the paper."""
    cap = " ".join(str(caption or "").split())
    if cap:
        return cap[:300]
    return f"Figure {n} of {label}".strip() if n else f"A figure of {label}".strip()


def resolve(store, outline: dict) -> tuple[dict, dict]:
    """(the outline as the deck is planned from it, {figure number: lookup()}). A slide with a paper figure the
    app can show gets a figure number of its own (PAPER_BASE + k), its credit after its caption, and the paper
    as a source; the paper's full reference goes to the deck's references ("paper_refs"). One it can't show
    keeps the frame that says what to insert. The outline given is not changed."""
    slides = outline.get("slides") or []
    if store is None or not any(isinstance(s, dict) and (s.get("paper_fig") or s.get("figure_ref")) for s in slides):
        return outline, {}
    info: dict = {}
    seen: dict = {}
    refs: dict = dict(outline.get("paper_refs") or {})
    out_slides = []
    for i, s in enumerate(slides):
        pf = clean(s.get("paper_fig")) or (from_text(s.get("figure_ref")) if s.get("layout") in ("figure", "image") else None)
        if not pf or s.get("layout") not in ("figure", "image"):
            out_slides.append(s)
            continue
        sig = json.dumps(pf, sort_keys=True)
        got = seen.get(sig)
        if got is None:
            got = lookup(store, pf)
            got["number"] = PAPER_BASE + len(seen) + 1
            seen[sig] = got
        info[str(got["number"])] = got
        s2 = dict(s)
        s2["paper_slide"] = i
        src = f"[[{pf['note']}]]"
        if got["status"] == "ok":
            s2["figure"] = got["number"]
            s2.pop("figure_ref", None)
            cap = str(s.get("caption") or "").strip()
            cr = got["credit"]
            s2["caption"] = cr if not cap or cr in cap else f"{cap.rstrip('. ')}. {cr}"
            if not s2.get("alt"):
                s2["alt"] = got["alt"]
            s2["chart_as"] = "pictures"
        else:
            s2["figure"] = 0
            s2["figure_ref"] = f"Fig. {pf.get('n')} in {got.get('label') or 'the paper'}" if pf.get("n") else f"a figure of {got.get('label') or 'the paper'}"
        if got["status"] != "no_paper":
            if not any(src in str(c) for c in s2.get("cite") or []):
                s2["cite"] = list(s2.get("cite") or []) + [src]
            if got.get("reference"):
                refs[src] = got["reference"]
        out_slides.append(s2)
    out = {**outline, "slides": out_slides}
    if refs:
        out["paper_refs"] = refs
    return out, info


if __name__ == "__main__":  # the child process started by locate() and crops()
    try:
        sys.path[:0] = [p for p in json.loads(os.environ.get("RB_PDF_SYS_PATH", "[]")) if isinstance(p, str)]
    except ValueError:
        pass
    try:
        if sys.argv[1] == "locate":
            _out = locate_inprocess(Path(sys.argv[2]), int(sys.argv[3]) if len(sys.argv) > 3 else MAX_PAGES)
        elif sys.argv[1] == "crop":
            _out = {"pages": [(_n, {"png": base64.b64encode(_p).decode("ascii")} if isinstance(_p, bytes) else _p and {"error": _p})
                              for _n, _p in crops_inprocess(Path(sys.argv[2]), json.loads(sys.argv[3]), **json.loads(sys.argv[4]))]}
        else:
            _out = {"error": "unknown request"}
    except Exception as _e:  # noqa: BLE001
        _out = {"error": f"{type(_e).__name__}: {_e}"[:300]}
    _answer = json.dumps(_out, ensure_ascii=False).encode("utf-8", "replace")
    if os.environ.get("RB_PDF_OUT"):
        Path(os.environ["RB_PDF_OUT"]).write_bytes(_answer)
    else:
        sys.stdout.buffer.write(_answer)
        sys.stdout.buffer.flush()
