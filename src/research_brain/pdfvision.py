"""research brain: letting the AI see a library paper's pages, figures and tables.

A question that names a page, a figure or a table of a paper ("Fig. 3 of Smith 2021", "page 5", "how well does
your chart reproduce figure 2", "this page" in the PDF viewer) gets pictures of them attached for that turn,
for any AI agent that reads images (Claude, a local vision model): the page, and the figure cropped from it when
its caption and drawing can be found. An agent that can't read images gets the caption and the page's text
instead, and is told so, so it never says it "can't see the library".

    refs(question)            what the question points at: [{"kind": "figure"|"table"|"page", "n": int}]
    find(pdf, kind, n)        where a figure's or table's caption is: (page index, caption box, crop box) or None
    render(pdf, i, crop)      a PNG of a page (or part of it), cached on disk under the data folder
    gather(...)               the pictures and notes for one question (bounded: at most MAX_IMAGES)

Pages are drawn with pdfium (pypdfium2, already what the app reads PDFs with), so it works the same on every
system. Pictures are capped at LONG_SIDE pixels on their long side (what vision models read best; more only costs
usage) and cached by the PDF's path, size and date, the page and the crop. They are drawn without the PDF's
annotations: what you typed, drew or marked on the paper in another program is yours and not the paper's.
"""
from __future__ import annotations

import base64
import hashlib
import io
import re
from pathlib import Path

from . import applog

MAX_IMAGES = 4          # pictures the app attaches to one question (each costs usage)
LONG_SIDE = 1400        # pixels on a picture's long side
MAX_REFS = 3            # pages, figures or tables looked up for one question
PAGE_TEXT = 3500        # characters of a page's text for an AI that can't see it

_NUM = r"(\d{1,3})(?:\s*\(?([a-h])\)?)?(?![\d.,]\d)"
_FIG_RE = re.compile(r"\b(?:fig(?:ure)?s?|figs)\.?\s*" + _NUM, re.I)
_TAB_RE = re.compile(r"\b(?:tables?|tabs?\.)\s*" + _NUM, re.I)
_PAGE_RE = re.compile(r"\b(?:slides?|pages?|pg\.?|pp?\.)\s*(\d{1,4})\b", re.I)
_THIS_RE = re.compile(r"\b(?:this|the current|the open|that)\s+(page|slide|figure|fig\.?|plot|graph|table|diagram|panel)\b", re.I)
COMPARE_RE = re.compile(r"\b(reproduc\w*|replicat\w*|recreat\w*|compar\w*|match\w*|look(?:s)? like|same as|"
                        r"differ\w*|faithful\w*|accurate\w*|how close|how well|check (?:it|your|the) )", re.I)
# the AI asking to see something it wasn't shown: [[show: <paper title or id> p. 5]] or [[show: <paper> figure 2]]
SHOW_RE = re.compile(r"\[\[show:\s*([^\[\]\n]{1,200}?)\s*(?:,\s*|\s+)(p\.?|page|slide|fig(?:ure)?\.?|table)\s*(\d{1,4})\s*\]\]", re.I)


def refs(question: str, page: int | None = None) -> list[dict]:
    """What the question points at, in the order it names them (at most MAX_REFS, no repeats). `page` is the
    page open in the PDF viewer: "this page" or "this figure" there means that page."""
    q = str(question or "")[:4000]
    found: list[tuple[int, dict]] = []
    for kind, rx in (("figure", _FIG_RE), ("table", _TAB_RE)):
        for m in rx.finditer(q):
            found.append((m.start(), {"kind": kind, "n": int(m.group(1))}))
    for m in _PAGE_RE.finditer(q):
        n = int(m.group(1))
        if 0 < n < 5000:
            found.append((m.start(), {"kind": "page", "n": n}))
    if page and not found and _THIS_RE.search(q):
        found.append((0, {"kind": "page", "n": int(page)}))
    out: list[dict] = []
    for _, r in sorted(found, key=lambda x: x[0]):
        if r not in out:
            out.append(r)
    return out[:MAX_REFS]


def wants_compare(question: str) -> bool:
    """Asks how well something (the app's own figure) matches a paper's figure."""
    return bool(COMPARE_RE.search(str(question or "")[:4000]))


# ---------------------------------------------------------------- finding a caption and its figure
# The text recognised from a scanned page (app/ocr.py), set by app/ocr_api.install: fn(paper id, page from 1) -> str
recognised = None


def _open(pdf: Path):
    import pypdfium2 as pdfium
    p = str(pdf)
    return pdfium.PdfDocument(Path(p).read_bytes() if p.startswith("\\\\?\\") else p)


def _caption_re(kind: str, n: int):
    word = r"(?:fig(?:ure)?\.?|fig\.)" if kind == "figure" else r"(?:table|tab\.)"
    # at the start of a line, then the number and a stop, a colon, a bar or a capital: a caption, not "see Fig. 3"
    return re.compile(r"(?:^|\n)[ \t]*" + word + r"[ \t]*" + str(n) + r"(?![\d])[a-h]?[ \t]*(?:[.:|]|\s+(?-i:[A-Z(]))", re.I)


def _mention_re(kind: str, n: int):
    word = r"(?:fig(?:ure)?s?\.?)" if kind == "figure" else r"(?:tables?|tab\.)"
    return re.compile(r"\b" + word + r"\s*" + str(n) + r"(?!\d)", re.I)


def _box_of(tp, start: int, length: int):
    """(left, bottom, right, top) in PDF points around characters start..start+length of a text page."""
    xs = []
    for i in range(start, start + max(1, length)):
        try:
            xs.append(tp.get_charbox(i))
        except Exception:  # noqa: BLE001
            continue
    xs = [b for b in xs if b and b[2] > b[0]]
    if not xs:
        return None
    return (min(b[0] for b in xs), min(b[1] for b in xs), max(b[2] for b in xs), max(b[3] for b in xs))


def _caption_box(page, kind: str, n: int):
    """The caption's first line on this page, as a box, or None."""
    tp = page.get_textpage()
    try:
        count = tp.count_chars()
        if count <= 0:
            return None
        text = tp.get_text_range(0, count)
        if len(text) != count:  # pdfium added or dropped characters: no reliable index, so no box
            return None
        m = _caption_re(kind, n).search(text)
        if not m:
            return None
        start = m.start() + (1 if text[m.start()] == "\n" else 0)
        end = text.find("\n", start)
        end = len(text) if end < 0 else end
        return _box_of(tp, start, min(end - start, 200))
    finally:
        tp.close()


def _graphics(page):
    """Boxes of what is drawn on the page (pictures, vector drawing), not text."""
    import pypdfium2.raw as raw
    out = []
    W, H = page.get_size()
    try:
        objs = page.get_objects(filter=[raw.FPDF_PAGEOBJ_IMAGE, raw.FPDF_PAGEOBJ_PATH, raw.FPDF_PAGEOBJ_FORM], max_depth=2)
        for o in objs:
            try:  # get_bounds in pypdfium2 5, get_pos before
                l, b, r, t = (o.get_bounds() if hasattr(o, "get_bounds") else o.get_pos())
            except Exception:  # noqa: BLE001
                continue
            w, h = r - l, t - b
            if w * h > 0.85 * W * H:  # a background behind everything
                continue
            if w < 1 and h < 1:
                continue
            out.append((l, b, r, t))
    except Exception:  # noqa: BLE001
        return []
    return out


def _crop_for(page, kind: str, cap) -> tuple | None:
    """(left, bottom, right, top) of the figure above its caption, or the table below (or above) its caption:
    the union of the drawing beside the caption, with the caption. None when nothing is drawn there."""
    W, H = page.get_size()
    cl, cb, cr, ct = cap
    # the caption's column: a figure in a two-column paper sits over its caption's column
    col_l, col_r = (0, W) if cr - cl > 0.55 * W else ((0, W / 2 + 10) if cr <= W / 2 + 20 else (W / 2 - 10, W))
    near = 0.75 * H
    above = [g for g in _graphics(page) if g[1] >= cb - 4 and g[1] <= ct + near and g[2] > col_l and g[0] < col_r]
    below = [g for g in _graphics(page) if g[3] <= ct + 4 and g[3] >= cb - near and g[2] > col_l and g[0] < col_r]
    picks = above if kind == "figure" else (below or above)
    if kind == "figure" and not picks:
        picks = below
    if not picks:
        return None
    # keep the block that touches the caption: walk away from it while the gap stays small
    picks = sorted(picks, key=lambda g: abs((g[1] + g[3]) / 2 - (cb + ct) / 2))
    l, b, r, t = cl, cb, cr, ct
    for g in picks:
        gap = max(g[1] - t, b - g[3], 0)
        if gap > 0.12 * H:
            continue
        l, b, r, t = min(l, g[0]), min(b, g[1]), max(r, g[2]), max(t, g[3])
    if (r - l) * (t - b) < 0.02 * W * H:
        return None
    pad = 6
    return (max(0, l - pad), max(0, b - pad), min(W, r + pad), min(H, t + pad))


def find(pdf: Path, kind: str, n: int, max_pages: int = 80):
    """Where figure or table `n` is: (page index, caption box, crop box or None), from its caption; else the first
    page that mentions it, (index, None, None); else None."""
    doc = _open(pdf)
    try:
        mention = None
        for i in range(min(len(doc), max_pages)):
            page = doc[i]
            try:
                cap = _caption_box(page, kind, n)
                if cap:
                    return i, cap, _crop_for(page, kind, cap)
                if mention is None:
                    tp = page.get_textpage()
                    try:
                        if _mention_re(kind, n).search(tp.get_text_range()):
                            mention = i
                    finally:
                        tp.close()
            finally:
                page.close()
        return (mention, None, None) if mention is not None else None
    finally:
        doc.close()


def page_count(pdf: Path) -> int:
    doc = _open(pdf)
    try:
        return len(doc)
    finally:
        doc.close()


def page_text(pdf: Path, i: int, limit: int = PAGE_TEXT) -> str:
    doc = _open(pdf)
    try:
        if not 0 <= i < len(doc):
            return ""
        page = doc[i]
        tp = page.get_textpage()
        try:
            return " ".join(tp.get_text_range().split())[:limit]
        finally:
            tp.close()
            page.close()
    finally:
        doc.close()


def caption_text(pdf: Path, i: int, cap, limit: int = 900) -> str:
    """The caption: from its first line down (text under the caption's top, in its column)."""
    doc = _open(pdf)
    try:
        page = doc[i]
        tp = page.get_textpage()
        try:
            W, _ = page.get_size()
            l, b, r, t = cap
            right = W if r - l > 0.55 * W else max(r, (W / 2 if r <= W / 2 + 20 else W))
            txt = tp.get_text_bounded(left=l - 2, bottom=max(0, b - 90), right=right, top=t + 2)
            return " ".join(txt.split())[:limit]
        finally:
            tp.close()
            page.close()
    finally:
        doc.close()


# ---------------------------------------------------------------- pictures
def _cache_dir() -> Path:
    from . import paths
    d = paths.user_data_dir() / "pdfviews"
    d.mkdir(parents=True, exist_ok=True)
    return d


def render(pdf: Path, i: int, crop=None, long_side: int = LONG_SIDE) -> bytes:
    """Page i (from 0), or the `crop` box of it (PDF points: left, bottom, right, top), as a PNG at most
    `long_side` pixels on its long side. Cached on disk. IndexError past the last page."""
    st = Path(pdf).stat()
    key = hashlib.sha1(f"{Path(pdf).resolve()}|{st.st_size}|{st.st_mtime_ns}|{i}|{crop}|{long_side}|no annotations".encode()).hexdigest()
    path = _cache_dir() / f"{key}.png"
    if path.is_file():
        return path.read_bytes()
    doc = _open(pdf)
    try:
        if not 0 <= i < len(doc):
            raise IndexError(i)
        page = doc[i]
        try:
            W, H = page.get_size()
            if crop:
                l, b, r, t = crop
                w, h = max(1.0, r - l), max(1.0, t - b)
                margins = (l, b, W - r, H - t)
            else:
                w, h, margins = W, H, (0, 0, 0, 0)
            scale = min(4.0, long_side / max(w, h))
            img = page.render(scale=scale, crop=margins, draw_annots=False).to_pil()
        finally:
            page.close()
    finally:
        doc.close()
    if img.mode not in ("RGB", "L"):
        img = img.convert("RGB")
    buf = io.BytesIO()
    img.save(buf, format="PNG", optimize=True)
    data = buf.getvalue()
    try:
        tmp = path.with_suffix(".tmp")
        tmp.write_bytes(data)
        from . import fsio as _fsio  # Windows: retried while a scanner or sync client holds the file
        _fsio.replace(tmp, path)
    except OSError:
        pass
    return data


# ---------------------------------------------------------------- one question
def _label(kind: str, n: int) -> str:
    return {"figure": f"Figure {n}", "table": f"Table {n}", "page": f"page {n}"}[kind]


def _locate(pdf: Path, r: dict, page: int | None):
    """Where a reference is in one PDF: {"page": index, "cap": caption box or None, "crop": box or None,
    "pages": [more page indexes], "how": a note for the AI or ""}, or None when this PDF hasn't got it."""
    if r["kind"] == "page":
        return {"page": r["n"] - 1, "cap": None, "crop": None, "pages": [], "how": ""} if 1 <= r["n"] <= page_count(pdf) else None
    f = find(pdf, r["kind"], r["n"])
    if f:
        return {"page": f[0], "cap": f[1], "crop": f[2], "pages": [], "how": ""}
    if has_text(pdf):
        return None
    # a scan: no text, so no caption to find. A figure is found by position (figures are numbered in order);
    # otherwise the page you're on, or the pages most likely to hold it, and the AI is told which it is.
    label = _label(r["kind"], r["n"])
    if r["kind"] == "figure":
        sf = scanned_figure(pdf, r["n"])
        if sf:
            return {"page": sf[0], "cap": None, "crop": sf[1], "pages": [],
                    "how": f"This PDF is a scan with no text, so {label} was found by position: the "
                           f"{_ordinal(r['n'])} figure-like region in the paper. Check it against what the question expects."}
    if page:
        return {"page": int(page) - 1, "cap": None, "crop": None, "pages": [],
                "how": f"This PDF is a scan with no text, so {label} couldn't be located; this is the page open in the viewer."}
    ps = likely_pages(pdf)
    return {"page": ps[0], "cap": None, "crop": None, "pages": ps[1:],
            "how": f"This PDF is a scan with no text, so {label} couldn't be located; these are the pages most likely "
                   f"to hold it (the ones with figure-like regions). Say which one it is, if it's there."}


def _ordinal(n: int) -> str:
    return f"{n}{'th' if 10 <= n % 100 <= 20 else {1: 'st', 2: 'nd', 3: 'rd'}.get(n % 10, 'th')}"


def auto_pages(pdf: Path, current_page: int | None = None, limit: int = MAX_IMAGES) -> list[int]:
    """0-indexed pages to visually attach for a paper/slide PDF when the question did not name specific pages:
    starts with the open viewer page (if any), then all pages if short (<= limit), else page 1 + figure-bearing
    pages (likely_pages) + evenly-spaced pages up to `limit`."""
    total = page_count(pdf)
    if total <= 0 or limit <= 0:
        return []
    out: list[int] = []
    if current_page and 1 <= int(current_page) <= total:
        out.append(int(current_page) - 1)
    if total <= limit:
        for i in range(total):
            if i not in out:
                out.append(i)
        return out[:limit]
    if 0 not in out:
        out.append(0)
    try:
        for i in likely_pages(pdf, limit=limit):
            if 0 <= i < total and i not in out:
                out.append(i)
                if len(out) >= limit:
                    return out[:limit]
    except Exception:  # noqa: BLE001
        pass
    # Fill remaining slots evenly across the PDF so slide decks & multi-page papers get broad visual coverage
    if len(out) < limit and limit > 1:
        for k in range(limit):
            idx = round(k * (total - 1) / (limit - 1))
            if idx not in out:
                out.append(idx)
                if len(out) >= limit:
                    break
    return out[:limit]


def gather(question: str, papers: list[dict], pdf_of, sees: bool, page: int | None = None,
           explicit: list[dict] | None = None, room: int = MAX_IMAGES, first: int = 1,
           auto: bool = False) -> dict:
    """The pictures (or, for an AI that can't see, the text) of what the question points at.

    papers: candidate papers in order of preference [{"id", "title"}] (the paper being asked about first, then the
    sources found for the question). pdf_of(id) -> Path of its PDF or None. explicit: what the AI asked to see
    ([{"paper", "kind", "n"}], from [[show: ...]]). When `auto` is True and `sees` is True and no specific page/figure
    was named, automatically renders key pages of the primary paper so the AI sees visuals alongside the text layer.
    Returns {"images": [(media type, base64)], "views": [{paper, title, page, label, crop}], "note": text for the AI}.
    Nothing found: empty lists and "".
    """
    wanted = [dict(r) for r in (explicit or [])] or [dict(r) for r in refs(question, page)]
    out = {"images": [], "views": [], "note": ""}
    if not papers or room <= 0:
        return out
    if not wanted:
        if not (auto and sees):
            return out
        p = papers[0]
        pdf = pdf_of(p["id"])
        if not pdf:
            return out
        try:
            idxs = auto_pages(pdf, page, limit=min(room, MAX_IMAGES))
        except Exception as e:  # noqa: BLE001
            print(f"[research_brain] pdfvision auto: {p['id']}: {applog.why(e)}")
            return out
        if not idxs:
            return out
        title = p.get("title") or p["id"]
        lines = []
        for j in idxs:
            try:
                png = render(pdf, j, None)
            except Exception as e:  # noqa: BLE001
                print(f"[research_brain] pdfvision render: {applog.why(e)}")
                continue
            out["images"].append(("image/png", base64.b64encode(png).decode("ascii")))
            out["views"].append({"paper": p["id"], "title": title, "page": j + 1, "label": f"p. {j + 1}", "crop": False})
            lines.append(f"- Image {first + len(out['images']) - 1}: p. {j + 1} of “{title}”.")
        if not out["images"]:
            return out
        head = ("PAGES FROM THE PAPER'S PDF, ATTACHED AS IMAGES (the app drew these pages from the PDF alongside the "
                "text layer; look closely at the visuals, slides, figures, charts, layout and labels, not just the text):")
        out["note"] = "\n\n" + head + "\n" + "\n".join(lines)
        return out
    lines: list[str] = []
    texts: list[str] = []
    for r in wanted[:MAX_REFS]:
        cands = [p for p in papers if not r.get("paper") or p["id"] == r["paper"]] or papers
        hit = None
        for p in cands[:3]:
            pdf = pdf_of(p["id"])
            if not pdf:
                continue
            try:
                loc = _locate(pdf, r, page)
            except Exception as e:  # noqa: BLE001  (a damaged PDF: the next candidate)
                print(f"[research_brain] pdfvision: {p['id']}: {applog.why(e)}")
                continue
            if loc:
                hit = (p, pdf, loc)
                break
        if not hit:
            lines.append(f"- {_label(r['kind'], r['n'])}: not found in the papers this question is about.")
            continue
        p, pdf, loc = hit
        i, cap, crop = loc["page"], loc["cap"], loc["crop"]
        title = p.get("title") or p["id"]
        label = _label(r["kind"], r["n"])
        cap_txt = caption_text(pdf, i, cap) if cap else ""
        if loc["how"]:
            texts.append(loc["how"])
        if sees:
            shots = []
            if crop and len(out["images"]) < room:
                shots.append(("crop", crop, i))
            for j in [i] + loc["pages"]:
                if len(out["images"]) + len(shots) < room:
                    shots.append(("page", None, j))
            for what, box, j in shots:
                try:
                    png = render(pdf, j, box)
                except Exception as e:  # noqa: BLE001
                    print(f"[research_brain] pdfvision render: {applog.why(e)}")
                    continue
                out["images"].append(("image/png", base64.b64encode(png).decode("ascii")))
                desc = (f"{label} of “{title}”, cropped from p. {j + 1}" if what == "crop"
                        else (f"p. {j + 1} of “{title}” (where {label} is)" if r["kind"] != "page" else f"p. {j + 1} of “{title}”"))
                if what == "page" and loc["how"] and not crop and r["kind"] != "page":
                    desc = f"p. {j + 1} of “{title}” (it may hold {label})"
                out["views"].append({"paper": p["id"], "title": title, "page": j + 1, "label": label, "crop": what == "crop"})
                lines.append(f"- Image {first + len(out['images']) - 1}: {desc}.")
        else:
            out["views"].append({"paper": p["id"], "title": title, "page": i + 1, "label": label, "crop": False, "text": True})
            lines.append(f"- {label} of “{title}” is on p. {i + 1}.")
        if cap_txt:
            texts.append(f"Caption of {label} (“{title}”, p. {i + 1}): {cap_txt}")
        if not sees:
            pt = page_text(pdf, i)
            seen = "" if pt or not recognised else " ".join(str(recognised(p["id"], i + 1) or "").split())[:PAGE_TEXT]
            if pt:
                texts.append(f"Text of p. {i + 1} of “{title}”: {pt}")
            elif seen:  # a scan whose text was recognised on this computer (app/ocr.py)
                texts.append(f"Text of p. {i + 1} of “{title}” (recognised from the scanned page; it may contain "
                             f"errors): {seen}")
            elif loc["how"]:
                texts.append(f"“{title}” is a scanned PDF with no text, so without seeing images nothing of p. {i + 1} "
                             "can be read here; say so in one line and suggest an AI that can see images.")
    if not lines:
        return out
    if sees and out["images"]:
        head = ("PAGES AND FIGURES FROM THE LIBRARY, ATTACHED AS IMAGES (the app drew them from the paper's PDF; look "
                "at them, and refer to what you see: axes, values, trends, labels):")
    else:
        head = ("PAGES AND FIGURES FROM THE LIBRARY (this AI can't be shown images, so here are their captions and "
                "text; say in one short line that you're working from the text, and never that you can't see the "
                "library):")
    out["note"] = "\n\n" + head + "\n" + "\n".join(lines) + ("\n" + "\n".join(texts) if texts else "")
    return out


SHOW_INSTRUCTION = (
    "\n\nSEEING THE PAPERS: the app can show you any page, figure or table of a library paper's PDF. If you need to "
    "see one you weren't shown to answer well, end your answer with one line per item, like [[show: <paper title> "
    "p. 5]] or [[show: <paper title> figure 2]] (at most 2); the app shows them to you and asks again. Don't ask "
    "for what is already attached.")


def show_requests(answer: str, papers: list[dict]) -> list[dict]:
    """What the AI asked to see, matched to library papers: [{"paper", "kind", "n"}] (at most 2)."""
    out = []
    for m in SHOW_RE.finditer(str(answer or "")):
        name, what, n = m.group(1).strip().strip("“”\"'"), m.group(2).lower(), int(m.group(3))
        kind = "page" if what.startswith(("p", "s")) else ("table" if what.startswith("t") else "figure")
        key = re.sub(r"\W+", " ", name.lower()).strip()
        pick = None
        for p in papers:
            t = re.sub(r"\W+", " ", str(p.get("title") or "").lower()).strip()
            if p["id"] == name or (key and t and (key in t or t in key)):
                pick = p
                break
        if pick is None and len(papers) == 1:
            pick = papers[0]
        if pick is not None:
            r = {"paper": pick["id"], "kind": kind, "n": n}
            if r not in out:
                out.append(r)
    return out[:2]


# ---------------------------------------------------------------- papers named in a question (the general chat)
_STOP = frozenset("""about above after again against also among and any are because been before being below between
both but can could does doing down during each from further have having here into its itself more most much must
other over same should some such than that their them then there these they this those through under until very
what when where which while with within without would your paper study figure table page""".split())


def _words(s: str) -> list[str]:
    return [w for w in re.findall(r"[a-z0-9]+", str(s or "").lower()) if len(w) >= 4 and w not in _STOP]


def named(question: str, papers: list[dict], limit: int = 2) -> list[str]:
    """Ids of the papers a question names, best first: most of a title's words ("the flow pulsing paper"), or an
    author's surname with the year ("Smith 2021", "Smith et al. (2021)"). papers: [{"id", "title", "authors",
    "year"}]."""
    q = str(question or "")[:4000]
    qw = set(_words(q))
    ql = q.lower()
    scored = []
    for p in papers:
        tw = set(_words(p.get("title")))
        score = (len(tw & qw) / len(tw)) if len(tw) >= 2 else 0.0
        year = str(p.get("year") or "")
        for a in (p.get("authors") or [])[:6]:
            sur = re.findall(r"[A-Za-zÀ-ɏ'-]+", str(a))
            sur = (sur[-1] if "," not in str(a) else str(a).split(",")[0].strip()).lower() if sur else ""
            if len(sur) >= 3 and re.search(r"\b" + re.escape(sur) + r"\b", ql):
                score = max(score, 0.9 if year and year in q else 0.65)
        if score >= 0.6:
            scored.append((score, p["id"]))
    scored.sort(key=lambda x: -x[0])
    return [i for _, i in scored[:limit]]


# ---------------------------------------------------------------- scanned PDFs (no text layer)
def has_text(pdf: Path, pages: int = 3) -> bool:
    """Does the PDF have a text layer (in its first pages)? A scan doesn't, so no caption can be found."""
    doc = _open(pdf)
    try:
        for i in range(min(len(doc), pages)):
            page = doc[i]
            tp = page.get_textpage()
            try:
                if tp.count_chars() > 20:
                    return True
            finally:
                tp.close()
                page.close()
        return False
    finally:
        doc.close()


def figure_blocks(pdf: Path, i: int, dpi: float = 60) -> list[tuple]:
    """Regions of page i that look like figures, from the picture itself (for a scan): blocks of ink separated by
    blank bands, kept when a block holds one tall run of ink (an axis, a photo, a drawing) where text is a stack of
    short lines. Boxes in PDF points (left, bottom, right, top), top of the page first."""
    import numpy as np
    doc = _open(pdf)
    try:
        page = doc[i]
        try:
            W, H = page.get_size()
            g = np.asarray(page.render(scale=min(dpi / 72, LONG_SIDE / max(W, H, 1)), grayscale=True, draw_annots=False).to_pil().convert("L"), dtype=np.uint8)
        finally:
            page.close()
    finally:
        doc.close()
    ink = g < 160
    h, w = ink.shape
    if h < 20 or w < 20:
        return []
    rows = ink.sum(axis=1) >= 1  # one pixel is enough: a thin axis line is one pixel wide at this size
    line_h = max(2, int(0.022 * h))  # a line of body text is about 1 to 1.5% of a page tall
    blocks, start, blank = [], None, 0
    gap = max(3, int(0.018 * h))  # a band this tall with no ink separates blocks
    for y in range(h + 1):
        on = y < h and rows[y]
        if on:
            if start is None:
                start = y
            blank = 0
        elif start is not None:
            blank += 1
            if blank >= gap or y == h:
                blocks.append((start, y - blank + 1))
                start, blank = None, 0
    def spans(mask, min_gap):
        """(start, end) runs of True, merging gaps shorter than min_gap."""
        res, st, bl = [], None, 0
        for k in range(len(mask) + 1):
            if k < len(mask) and mask[k]:
                if st is None:
                    st = k
                bl = 0
            elif st is not None:
                bl += 1
                if bl >= min_gap or k == len(mask):
                    res.append((st, k - bl + 1))
                    st, bl = None, 0
        return res

    out = []
    s = W / w
    pad = 6
    for y0, y1 in blocks:
        if y1 - y0 < 0.08 * h:
            continue
        # side by side in a band (two columns): each piece is judged on its own
        for x0, x1 in spans(ink[y0:y1].mean(axis=0) > 0.004, max(3, int(0.03 * w))):
            if x1 - x0 < 0.12 * w:
                continue
            r = ink[y0:y1, x0:x1].sum(axis=1) >= 1
            run, longest = 0, 0
            for v in r:
                run = run + 1 if v else 0
                longest = max(longest, run)
            if longest < 3 * line_h:  # only short lines: text
                continue
            ys = np.flatnonzero(r)
            a, z = y0 + int(ys[0]), y0 + int(ys[-1]) + 1
            out.append((max(0, x0 * s - pad), max(0, H - z * s - pad), min(W, x1 * s + pad), min(H, H - a * s + pad)))
    return out


def scanned_figure(pdf: Path, n: int, max_pages: int = 40):
    """Figure n of a scanned PDF, by position: figures are numbered in order, so the n-th figure-like region in
    reading order. (page index, crop box) or None."""
    doc = _open(pdf)
    try:
        count = min(len(doc), max_pages)
    finally:
        doc.close()
    k = 0
    for i in range(count):
        for box in figure_blocks(pdf, i):
            k += 1
            if k == n:
                return i, box
    return None


def likely_pages(pdf: Path, limit: int = 2, max_pages: int = 40) -> list[int]:
    """Pages of a scan with figure-like regions (the first `limit`), else its first page."""
    doc = _open(pdf)
    try:
        count = min(len(doc), max_pages)
    finally:
        doc.close()
    out = [i for i in range(count) if figure_blocks(pdf, i)][:limit]
    return out or [0]
