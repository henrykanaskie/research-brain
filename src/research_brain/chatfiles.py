"""PDFs given to a chat with the paperclip, a drop or a paste (static/chatimg.js): read, not added to the library.

The owner, 2026-12-15: "i also need to be able to upload a pdf to a chat, not just images". The file's text is read
once (app/pdftext.py, in its limited child process) and kept in memory under an id; the upload itself is deleted.
The composer shows a chip for it, and every question sent while the chip is there carries the id, so follow-up
questions still have the file. The text goes to the AI as its own part of the context, just before the question,
whole up to the size a paper chat sends a paper whole (app/budget.py paper_full_chars).

Kept in memory only: a restart forgets them and the chat says to attach the file again. Nothing is written to the
library, its index or the conversation's saved copy (which keeps the file's name only).
"""
from __future__ import annotations

import base64
import hashlib
import io
import re
import secrets
import tempfile
import threading
from pathlib import Path

from . import applog, budget
from .pdfone import alone

MAX_FILES = 3          # with one question
KEEP = 12              # files remembered at once (the oldest is forgotten)
MIN_TEXT = 200         # characters; less than this in a whole PDF means a scan with no text layer
MAX_PDF_BYTES = 50 * 1024 * 1024  # 50 MB cap for holding raw PDF bytes in memory for visual rendering
MAX_IMAGES = 10        # visual page/figure images attached per turn for uploaded chat files
LONG_SIDE = 1200       # pixels on the long side for rendered chat PDF pages / PPTX figures
MAX_PPTX_SLIDES = 200
MAX_PPTX_FIGURES = 40
MAX_FIGURE_PIXELS = 60_000_000  # a picture in a deck is drawn small for the AI; a file of a few KB can say it is far larger

_lock = threading.Lock()
_files: dict[str, dict] = {}   # id -> {name, text, pages, pdf, renders}

_PAGE_REF_RE = re.compile(
    r"\b(?:slides?|pages?|pg\.?|pp?\.)\s*(\d{1,4})(?:\s*(?:-|to|through)\s*(\d{1,4}))?",
    re.I,
)

NOTE = ("\n\nThe user attached {n} file{s} to this conversation (ATTACHED FILE, in the context). {It} {is_} theirs to "
        "ask about: read {it} closely (both the visual page images when attached and the text layer) and answer from "
        "{it}, citing pages as (p. N) from the [[page N]] markers. "
        "{It} {is_} not in their library, so do not cite {it} as a library paper.")


@alone
def _pdf_page_count(pdf_bytes: bytes | None) -> int:
    if not pdf_bytes:
        return 0
    try:
        import pypdfium2 as pdfium
        doc = pdfium.PdfDocument(pdf_bytes)
        try:
            return len(doc)
        finally:
            doc.close()
    except Exception:  # noqa: BLE001
        return 0


def add(name: str, text: str, pdf_bytes: bytes | None = None) -> dict:
    """Remember a file's text (and PDF bytes for visual page rendering); returns what the composer's chip shows
    ({id, name, pages, chars, scanned})."""
    name = re.sub(r"[\x00-\x1f]+", " ", name or "").strip()[:160] or "Attached PDF"
    text = text or ""
    kept_pdf = pdf_bytes if (pdf_bytes and len(pdf_bytes) <= MAX_PDF_BYTES) else None
    pages = len(re.findall(r"\[\[page \d+\]\]", text)) or _pdf_page_count(kept_pdf)
    fid = secrets.token_hex(8)
    with _lock:
        _files[fid] = {"name": name, "kind": "pdf", "text": text, "pages": pages, "pdf": kept_pdf, "renders": {}, "figures": []}
        while len(_files) > KEEP:
            _files.pop(next(iter(_files)))
    body = re.sub(r"\[\[page \d+\]\]", "", text).strip()
    return {"id": fid, "kind": "pdf", "name": name, "pages": pages, "chars": len(body), "scanned": len(body) < MIN_TEXT}


def _iter_shapes(shapes, depth: int = 0):
    """Yield shapes recursively (including inside grouped shapes), bounded in depth."""
    if depth > 4:
        return
    count = 0
    for sh in shapes:
        count += 1
        if count > 300:
            break
        yield sh
        if hasattr(sh, "shapes"):
            try:
                yield from _iter_shapes(sh.shapes, depth + 1)
            except Exception:  # noqa: BLE001
                pass


def _normalize_picture(blob: bytes) -> str | None:
    """Convert an embedded PPTX picture blob to a bounded PNG base64 string (or None if unreadable/tiny icon)."""
    if not blob or len(blob) > 25 * 1024 * 1024:
        return None
    try:
        from PIL import Image
        im = Image.open(io.BytesIO(blob))
        w, h = im.size
        if max(w, h) < 48 or w * h < 2000:  # skip tiny decorative icons/bullets
            return None
        if w * h > MAX_FIGURE_PIXELS:
            return None
        if max(w, h) > LONG_SIDE:
            scale = LONG_SIDE / float(max(w, h))
            im = im.resize((max(1, round(w * scale)), max(1, round(h * scale))), Image.LANCZOS)
        if im.mode not in ("RGB", "RGBA"):
            im = im.convert("RGBA" if "A" in im.getbands() else "RGB")
        buf = io.BytesIO()
        im.save(buf, format="PNG", optimize=True)
        return base64.b64encode(buf.getvalue()).decode("ascii")
    except Exception:  # noqa: BLE001
        return None


def extract_pptx(path: Path) -> tuple[str, int, list[dict]]:
    """Read a PowerPoint (.pptx/.potx): returns (formatted text with [[page N]] slide markers, tables and speaker
    notes, slide_count, figures=[{slide, alt, media_type, b64}]). Repeated template logos (>=3 slides) are filtered out."""
    from pptx import Presentation
    from pptx.enum.shapes import MSO_SHAPE_TYPE
    from .slides import _check_unpacked

    _check_unpacked(path, "it")
    prs = Presentation(str(path))
    slides = list(prs.slides)[:MAX_PPTX_SLIDES]
    raw_figs: list[dict] = []
    hash_slides: dict[str, set[int]] = {}
    slide_blocks: list[str] = []

    for si, slide in enumerate(slides, start=1):
        lines: list[str] = [f"[[page {si}]] Slide {si}"]
        fig_count = 0
        for sh in _iter_shapes(slide.shapes):
            if sh.has_text_frame:
                txt = "\n".join(p.text.strip() for p in sh.text_frame.paragraphs if p.text and p.text.strip())
                if txt:
                    lines.append(txt)
            if sh.has_table:
                try:
                    rows = []
                    for r in list(sh.table.rows)[:40]:
                        cells = [" ".join(c.text.split()) for c in list(r.cells)[:20]]
                        if any(cells):
                            rows.append(" | ".join(cells))
                    if rows:
                        lines.append("Table:\n" + "\n".join(rows))
                except Exception:  # noqa: BLE001
                    pass
            if sh.shape_type == MSO_SHAPE_TYPE.PICTURE or hasattr(sh, "image"):
                try:
                    blob = sh.image.blob
                except Exception:  # noqa: BLE001
                    blob = b""
                if blob:
                    h = hashlib.sha1(blob).hexdigest()[:16]
                    hash_slides.setdefault(h, set()).add(si)
                    alt = ""
                    try:
                        cNvPr = sh._element.nvPicPr.cNvPr
                        alt = (cNvPr.get("descr") or cNvPr.get("title") or "").strip()[:120]
                    except Exception:  # noqa: BLE001
                        pass
                    fig_count += 1
                    raw_figs.append({"slide": si, "hash": h, "blob": blob, "alt": alt})
        if fig_count:
            lines.append(f"[{fig_count} embedded figure{'' if fig_count == 1 else 's'} on slide {si}]")
        if slide.has_notes_slide:
            try:
                ntf = slide.notes_slide.notes_text_frame
                notes = ntf.text.strip() if ntf and ntf.text else ""
                if notes:
                    lines.append("Speaker notes:\n" + notes)
            except Exception:  # noqa: BLE001
                pass
        slide_blocks.append("\n".join(lines))

    # Filter out repeating slide-master / corner logos that appear identically on 3+ slides
    logo_hashes = {h for h, sset in hash_slides.items() if len(sset) >= 3}
    figures: list[dict] = []
    seen_per_slide: set[tuple[int, str]] = set()
    for rf in raw_figs:
        if rf["hash"] in logo_hashes:
            continue
        key = (rf["slide"], rf["hash"])
        if key in seen_per_slide:
            continue
        seen_per_slide.add(key)
        b64 = _normalize_picture(rf["blob"])
        if not b64:
            continue
        figures.append({"slide": rf["slide"], "alt": rf["alt"], "media_type": "image/png", "b64": b64})
        if len(figures) >= MAX_PPTX_FIGURES:
            break

    return "\n\n".join(slide_blocks), len(slides), figures


def add_pptx(name: str, text: str, slides_count: int, figures: list[dict]) -> dict:
    """Remember a PowerPoint deck's slides, speaker notes, and extracted figures for this chat."""
    name = re.sub(r"[\x00-\x1f]+", " ", name or "").strip()[:160] or "Attached slides.pptx"
    text = text or ""
    fid = secrets.token_hex(8)
    with _lock:
        _files[fid] = {"name": name, "kind": "pptx", "text": text, "pages": slides_count,
                       "pdf": None, "renders": {}, "figures": list(figures or [])}
        while len(_files) > KEEP:
            _files.pop(next(iter(_files)))
    body = re.sub(r"\[\[page \d+\]\]", "", text).strip()
    return {"id": fid, "kind": "pptx", "name": name, "pages": slides_count, "figures": len(figures or []),
            "chars": len(body), "scanned": False}


def _pick_pages(total: int, question: str, limit: int) -> list[int]:
    """0-indexed pages to render for one uploaded PDF: explicit slide/page refs if named, else all pages up to
    `limit` (or evenly spaced across the PDF including the first and last page)."""
    if total <= 0 or limit <= 0:
        return []
    picked: list[int] = []
    for m in _PAGE_REF_RE.finditer(str(question or "")[:4000]):
        a = int(m.group(1))
        b = int(m.group(2)) if m.group(2) else a
        lo, hi = (a, b) if a <= b else (b, a)
        for n in range(lo, min(hi, lo + limit) + 1):
            if 1 <= n <= total and (n - 1) not in picked:
                picked.append(n - 1)
                if len(picked) >= limit:
                    return picked
    if picked:
        return picked
    if total <= limit:
        return list(range(total))
    if limit == 1:
        return [0]
    out: list[int] = []
    for k in range(limit):
        idx = round(k * (total - 1) / (limit - 1))
        if idx not in out:
            out.append(idx)
    return out


def _render_page(f: dict, idx: int) -> bytes | None:
    return _render_pages(f, [idx]).get(idx)


def _render_pages(f: dict, idxs: list[int]) -> dict[int, bytes]:
    """0-indexed pages `idxs` of an attached PDF as PNGs, those that can be drawn, drawn together in the limited child
    process and kept on the file entry."""
    renders = f.setdefault("renders", {})
    todo = [i for i in idxs if i not in renders]
    pdf_bytes = f.get("pdf")
    if not pdf_bytes or not todo:
        return renders
    try:
        from .slides_paperfig import crops
        with tempfile.TemporaryDirectory(prefix="rb_chat_pdf_") as d:
            path = Path(d) / "attached.pdf"
            path.write_bytes(pdf_bytes)
            for n, png in crops(path, [i + 1 for i in todo], long_side=LONG_SIDE, scale=2.5):
                if isinstance(png, bytes):
                    renders[n - 1] = png
                elif png:
                    print(f"[research_brain] chatfiles render p.{n}: it can't be drawn")
    except Exception as e:  # noqa: BLE001
        print(f"[research_brain] chatfiles render p.{', '.join(str(i + 1) for i in todo)}: {applog.why(e)}")
        if len(todo) > 1:  # one of them ended the process: the others alone
            for i in todo:
                _render_page(f, i)
    return renders


def render_images(files: list[dict], question: str, first: int = 1, room: int = MAX_IMAGES) -> dict:
    """Render visual page PNGs for attached chat PDFs and embedded figures for attached PPTX decks so a
    vision-capable AI sees both visuals and text/speaker notes.
    Returns {"images": [(media_type, b64)], "views": [...], "note": "..."}."""
    out = {"images": [], "views": [], "note": ""}
    vis_files = [f for f in (files or []) if f.get("pdf") or f.get("figures")]
    if not vis_files or room <= 0:
        return out
    lines: list[str] = []
    extra_notes: list[str] = []
    per = max(1, room // len(vis_files))
    rem = room - per * len(vis_files)
    for fi, f in enumerate(vis_files):
        budget_here = per + (rem if fi == 0 else 0)
        if f.get("kind") == "pptx" and f.get("figures"):
            figs = f["figures"]
            total_slides = f.get("pages") or max(x["slide"] for x in figs)
            # If the question names specific slides, prefer figures from those slides
            named_slides: list[int] = []
            for m in _PAGE_REF_RE.finditer(str(question or "")[:4000]):
                a = int(m.group(1))
                b = int(m.group(2)) if m.group(2) else a
                lo, hi = (a, b) if a <= b else (b, a)
                for n in range(lo, min(hi, lo + budget_here) + 1):
                    if 1 <= n <= total_slides and n not in named_slides:
                        named_slides.append(n)
            chosen = [x for x in figs if x["slide"] in named_slides] if named_slides else []
            if not chosen:
                if len(figs) <= budget_here:
                    chosen = list(figs)
                elif budget_here == 1:
                    chosen = [figs[0]]
                else:
                    idxs = []
                    for k in range(budget_here):
                        idx = round(k * (len(figs) - 1) / (budget_here - 1))
                        if idx not in idxs:
                            idxs.append(idx)
                    chosen = [figs[i] for i in idxs]
            shown = 0
            for fig in chosen[:budget_here]:
                if len(out["images"]) >= room:
                    break
                out["images"].append((fig["media_type"], fig["b64"]))
                out["views"].append({"paper": "", "title": f["name"], "page": fig["slide"],
                                     "label": f"Slide {fig['slide']}", "crop": False})
                alt_s = f" ({fig['alt']})" if fig.get("alt") else ""
                lines.append(f"- Image {first + len(out['images']) - 1}: Figure on slide {fig['slide']} of “{f['name']}”{alt_s}.")
                shown += 1
            if len(figs) > shown > 0:
                extra_notes.append(f"Showing {shown} of {len(figs)} embedded figures from “{f['name']}” (all slide text "
                                   "and speaker notes are above); ask for specific slide numbers to inspect others.")
            continue
        total = f.get("pages") or _pdf_page_count(f.get("pdf"))
        idxs = _pick_pages(total, question, budget_here)
        shown = 0
        pages = _render_pages(f, idxs[:room - len(out["images"])])
        for idx in idxs:
            if len(out["images"]) >= room:
                break
            png = pages.get(idx)
            if not png:
                continue
            out["images"].append(("image/png", base64.b64encode(png).decode("ascii")))
            out["views"].append({"paper": "", "title": f["name"], "page": idx + 1, "label": f"p. {idx + 1}", "crop": False})
            lines.append(f"- Image {first + len(out['images']) - 1}: p. {idx + 1} of “{f['name']}” (attached PDF).")
            shown += 1
        if total > shown > 0:
            extra_notes.append(f"Showing {shown} of {total} pages of “{f['name']}” visually (full text is above); "
                               "ask the user for specific page/slide numbers if you need to see others.")
    if not out["images"]:
        return out
    head = ("ATTACHED FILE VISUALS, SHOWN AS IMAGES (the app rendered pages from attached PDFs and extracted embedded "
            "figures from attached PowerPoint decks; inspect the visuals, figures, diagrams, charts and equations "
            "alongside the text and speaker notes above):")
    out["note"] = "\n\n" + head + "\n" + "\n".join(lines) + ("\n" + "\n".join(extra_notes) if extra_notes else "")
    return out


def get(fid: str) -> dict | None:
    with _lock:
        return _files.get(str(fid or ""))


def forget(fid: str) -> None:
    with _lock:
        _files.pop(str(fid or ""), None)


class Gone(Exception):
    """A question names a file the app no longer holds (it was restarted since)."""


def take(ids) -> list[dict]:
    """The files a question carries. Raises Gone for one that is no longer held, ValueError for too many."""
    ids = [str(i) for i in (ids or []) if str(i).strip()]
    if len(ids) > MAX_FILES:
        raise ValueError(f"Attach at most {MAX_FILES} files to one question")
    out = []
    for i in ids:
        f = get(i)
        if f is None:
            raise Gone("An attached file is no longer held (the app was restarted): attach it again.")
        out.append(f)
    return out


def block(files: list[dict]) -> str:
    """The files as a part of the context."""
    cap = budget.get("paper_full_chars")
    parts = []
    for f in files:
        text = f["text"].strip()
        cut = ""
        if len(text) > cap:
            text = text[:cap]
            cut = f" (the first {cap:,} of {len(f['text']):,} characters: the rest was left out for length)"
        if f.get("kind") == "pptx":
            figs = len(f.get("figures") or [])
            slides_s = f", {f['pages']} slide{'' if f['pages'] == 1 else 's'}" if f["pages"] else ""
            figs_s = f", {figs} figure{'' if figs == 1 else 's'}" if figs else ""
            parts.append(f"ATTACHED PRESENTATION: {f['name']}{slides_s}{figs_s}{cut}\n{text}")
        else:
            if len(re.sub(r"\[\[page \d+\]\]", "", text).strip()) < MIN_TEXT:
                text = "(No text could be read from this PDF: it looks like a scan with no text layer. Say so.)"
            pages = f", {f['pages']} page{'' if f['pages'] == 1 else 's'}" if f["pages"] else ""
            parts.append(f"ATTACHED FILE: {f['name']}{pages}{cut}\n{text}")
    return "\n\n---\n".join(parts)


def note(n: int) -> str:
    if not n:
        return ""
    one = n == 1
    return NOTE.format(n=n, s="" if one else "s", It="It" if one else "They", is_="is" if one else "are",
                       it="it" if one else "them")
