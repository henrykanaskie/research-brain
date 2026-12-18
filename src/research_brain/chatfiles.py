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
import io
import re
import secrets
import threading

from . import budget

MAX_FILES = 3          # with one question
KEEP = 12              # files remembered at once (the oldest is forgotten)
MIN_TEXT = 200         # characters; less than this in a whole PDF means a scan with no text layer
MAX_PDF_BYTES = 50 * 1024 * 1024  # 50 MB cap for holding raw PDF bytes in memory for visual rendering
MAX_IMAGES = 6         # visual page images attached per turn for uploaded chat PDFs
LONG_SIDE = 1200       # pixels on the long side for rendered chat PDF pages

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
        _files[fid] = {"name": name, "text": text, "pages": pages, "pdf": kept_pdf, "renders": {}}
        while len(_files) > KEEP:
            _files.pop(next(iter(_files)))
    body = re.sub(r"\[\[page \d+\]\]", "", text).strip()
    return {"id": fid, "name": name, "pages": pages, "chars": len(body), "scanned": len(body) < MIN_TEXT}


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
    """Render 0-indexed page `idx` of an attached PDF as PNG bytes, cached on the file entry."""
    renders = f.setdefault("renders", {})
    if idx in renders:
        return renders[idx]
    pdf_bytes = f.get("pdf")
    if not pdf_bytes:
        return None
    try:
        import pypdfium2 as pdfium
        doc = pdfium.PdfDocument(pdf_bytes)
        try:
            if not (0 <= idx < len(doc)):
                return None
            page = doc[idx]
            try:
                w, h = page.get_size()
                scale = min(2.5, max(0.5, LONG_SIDE / max(w, h, 1.0)))
                bm = page.render(scale=scale)
                try:
                    im = bm.to_pil()
                    buf = io.BytesIO()
                    im.save(buf, format="PNG", optimize=True)
                    png = buf.getvalue()
                finally:
                    bm.close()
            finally:
                page.close()
        finally:
            doc.close()
        renders[idx] = png
        return png
    except Exception as e:  # noqa: BLE001
        print(f"[research_brain] chatfiles render p.{idx + 1}: {e!r}")
        return None


def render_images(files: list[dict], question: str, first: int = 1, room: int = MAX_IMAGES) -> dict:
    """Render visual page PNGs for attached chat PDFs so a vision-capable AI sees both visuals and text.
    Returns {"images": [(media_type, b64)], "views": [...], "note": "..."}."""
    out = {"images": [], "views": [], "note": ""}
    vis_files = [f for f in (files or []) if f.get("pdf")]
    if not vis_files or room <= 0:
        return out
    lines: list[str] = []
    extra_notes: list[str] = []
    per = max(1, room // len(vis_files))
    rem = room - per * len(vis_files)
    for fi, f in enumerate(vis_files):
        budget_here = per + (rem if fi == 0 else 0)
        total = f.get("pages") or _pdf_page_count(f.get("pdf"))
        idxs = _pick_pages(total, question, budget_here)
        shown = 0
        for idx in idxs:
            if len(out["images"]) >= room:
                break
            png = _render_page(f, idx)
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
    head = ("ATTACHED PDF PAGES, SHOWN AS IMAGES (the app rendered these pages from the attached PDF; inspect the "
            "actual visual layout, figures, diagrams, charts and equations alongside the text layer above):")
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
