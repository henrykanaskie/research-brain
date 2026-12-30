"""A paper's tables and displayed equations, found in its PDF and kept beside its text.

    <library>/text/<id>.items.json   {"v", "pdf": {"size", "sig"}, "pages", "no_text": [pages with no text],
                                      "items": [...], "images": {item id: PNG, base64}}

An item is a table (app/pdftables.py: caption, page, box, rows; or "low" confidence, with a picture of it
instead of rows) or an equation (app/pdfequations.py: its number, page, box, the anchor that stands for it in
the paper's text, and a picture cropped from the page at high resolution). One file, like the recognised
pages' <id>.ocr.json: it travels with the library's backups and exports as the paper's text does, and goes to
the trash with the paper (app/store.py).

The PDF is read in the limited child process (app/pdftext.run_limited: this file is its entry point, started
as `python -I app/pdfitems.py <pdf> <max pages>`), so a PDF that hangs or bloats the parser ends only that
process. The result is cached in the file above and made again when the PDF is another one (its size and a
hash of its first and last 64 KB).

Scanned pages: text recognised from a picture of a page (app/ocr.py) has no places on the page here, so
tables and equations are not looked for on pages without a text layer; "no_text" lists them and the app says so.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import sys
import threading
from pathlib import Path

try:
    from .pdfone import alone
except ImportError:  # in the limited child process, which has one thread
    def alone(fn):
        return fn

VERSION = 1
MAX_PAGES = 80           # as many pages as the stored text holds (app/pdftext.extract)
MAX_ITEMS = 400          # tables and equations kept for one paper
MAX_IMAGE_BYTES = 12 << 20   # all the pictures of one paper
EQ_SCALE = 4.0           # pixels a point for an equation (288 dpi)
TABLE_SCALE = 2.5        # for the picture of a table whose rows are not trusted
ID_RE = re.compile(r"^[te]\d{1,3}-\d{1,3}$")


def _siblings():
    """(pdflayout, pdftables, pdfequations): from the package in the app, by path in the child process."""
    if __package__:
        from . import pdfequations, pdflayout, pdftables
        return pdflayout, pdftables, pdfequations
    import importlib.util
    here = Path(__file__).resolve().parent
    if "rb_pdflayout" not in sys.modules:
        spec = importlib.util.spec_from_file_location("rb_pdflayout", here / "pdflayout.py")
        mod = importlib.util.module_from_spec(spec)
        sys.modules["rb_pdflayout"] = mod
        spec.loader.exec_module(mod)
    lay = sys.modules["rb_pdflayout"]
    return lay, lay.sibling("pdftables"), lay.sibling("pdfequations")


def _png(page, lay, box, scale: float, pad: float = 0.0) -> bytes:
    """The box of the page as a PNG; grey when what is drawn there has no colour (most equations), which is
    a third of the size."""
    import io
    from PIL import Image, ImageChops
    data = lay.crop_png(page, box, scale=scale, pad=pad)
    try:
        img = Image.open(io.BytesIO(data))
        if img.mode == "RGB":
            grey = img.convert("L")
            if ImageChops.difference(img, grey.convert("RGB")).getbbox() is None:
                buf = io.BytesIO()
                grey.save(buf, format="PNG", optimize=True)
                if len(buf.getvalue()) < len(data):
                    data = buf.getvalue()
    except Exception:  # noqa: BLE001
        pass
    return data


@alone
def extract_inprocess(pdf: Path, max_pages: int = MAX_PAGES) -> dict:
    """The tables and equations of a PDF, without the child process: {"pages", "no_text", "items", "images"}."""
    lay, tables, equations = _siblings()
    doc = lay.open_pdf(pdf)
    items: list[dict] = []
    images: dict[str, str] = {}
    no_text: list[int] = []
    spent = 0
    try:
        total = len(doc)
        for i in range(min(total, max_pages)):
            page = doc[i]
            try:
                L = lay.layout(page)
                if sum(len(w.chars) for w in L.words) < 25:
                    no_text.append(i + 1)
                    continue
                ts = tables.tables(L, i + 1)
                eqs = equations.equations(L, i + 1, [t["box"] for t in ts])
                for k, t in enumerate(ts, 1):
                    t["id"] = f"t{i + 1}-{k}"
                    t["size"] = [round(L.W, 2), round(L.H, 2)]
                    if t["confidence"] == "low" and spent < MAX_IMAGE_BYTES:
                        try:
                            png = _png(page, lay, t["box"], TABLE_SCALE, pad=4.0)
                            images[t["id"]] = base64.b64encode(png).decode("ascii")
                            spent += len(png)
                        except Exception:  # noqa: BLE001
                            pass
                    items.append(t)
                for k, e in enumerate(eqs, 1):
                    e["id"] = f"e{i + 1}-{k}"
                    e["size"] = [round(L.W, 2), round(L.H, 2)]
                    e.pop("span", None)
                    if spent >= MAX_IMAGE_BYTES:
                        continue
                    try:
                        png = _png(page, lay, e["box"], EQ_SCALE)
                    except Exception:  # noqa: BLE001
                        continue      # no picture: the text stays the only form of it
                    images[e["id"]] = base64.b64encode(png).decode("ascii")
                    spent += len(png)
                    items.append(e)
            finally:
                page.close()
            if len(items) >= MAX_ITEMS:
                break
    finally:
        doc.close()
    return {"pages": total, "no_text": no_text, "items": items[:MAX_ITEMS],
            "images": {k: v for k, v in images.items() if any(it["id"] == k for it in items[:MAX_ITEMS])}}


def extract(pdf: Path, max_pages: int = MAX_PAGES, stop=None) -> dict:
    """extract_inprocess() in the limited child process. Raises pdftext.PdfError."""
    from . import pdftext
    try:
        size = Path(pdf).stat().st_size
    except OSError as e:
        raise pdftext.PdfError(f"the file can't be read ({e})")
    if pdftext.MAX_FILE_MB and size > pdftext.MAX_FILE_MB << 20:
        raise pdftext.PdfError("the PDF is too large to read")
    if os.environ.get("RB_PDF_INPROCESS") == "1":
        return extract_inprocess(Path(pdf), max_pages)
    try:
        raw = pdftext.run_limited(Path(__file__).resolve(), [str(pdf), str(int(max_pages))], stop)
    except pdftext.NoChild:
        return extract_inprocess(Path(pdf), max_pages)
    try:
        out = json.loads(raw.decode("utf-8"))
    except ValueError:
        raise pdftext.PdfError("the PDF reader gave no answer")
    if not isinstance(out, dict) or "error" in out or not isinstance(out.get("items"), list):
        raise pdftext.PdfError(str((out or {}).get("error") or "the PDF reader gave no answer")[:200])
    return out


# ---------------------------------------------------------------- kept beside the paper's text
def sidecar_path(store, nid: str) -> Path:
    tp = store.text_path(nid)
    return tp.with_name(f"{nid}.items.json")


def pdf_sig(path: Path) -> dict | None:
    """What tells one PDF from another without reading all of it: its size and a hash of its two ends."""
    try:
        size = path.stat().st_size
        h = hashlib.sha1()
        with open(path, "rb") as f:
            h.update(f.read(65536))
            if size > 131072:
                f.seek(size - 65536)
            h.update(f.read(65536))
        return {"size": size, "sig": h.hexdigest()}
    except OSError:
        return None


def _pdf(store, nid: str) -> Path | None:
    try:
        p = store.pdf_path(nid)
    except (KeyError, OSError):
        return None
    return p if p.is_file() else None


def load(store, nid: str) -> dict | None:
    """What is kept for the paper, or None when nothing is, the file can't be read, or the paper has another
    PDF now. With no PDF on this computer (kept online only), what was kept stands."""
    try:
        d = json.loads(sidecar_path(store, nid).read_text(encoding="utf-8"))
    except (OSError, ValueError, KeyError):
        return None
    if not isinstance(d, dict) or d.get("v") != VERSION or not isinstance(d.get("items"), list):
        return None
    pdf = _pdf(store, nid)
    if pdf is not None:
        sig = pdf_sig(pdf)
        if sig is not None and d.get("pdf") != sig:
            return None
    d["images"] = d.get("images") if isinstance(d.get("images"), dict) else {}
    d["items"] = [it for it in d["items"] if isinstance(it, dict) and ID_RE.match(str(it.get("id") or ""))]
    return d


def save(store, nid: str, data: dict) -> None:
    from . import fsio
    path = sidecar_path(store, nid)
    path.parent.mkdir(parents=True, exist_ok=True)
    fsio.write_atomic(path, json.dumps({**data, "v": VERSION}, ensure_ascii=False) + "\n",
                      path.with_name(f".{path.name}.part"))


def forget(store, nid: str) -> None:
    try:
        sidecar_path(store, nid).unlink()
    except (OSError, KeyError):
        pass


_locks: dict[str, threading.Lock] = {}
_guard = threading.Lock()
built = 0  # how many times a PDF was read for its items (the tests count on the cache)


def get(store, nid: str, build: bool = True, stop=None) -> dict | None:
    """The paper's tables and equations: what is kept, or (build) read from its PDF now and kept. None when it
    has no PDF here and nothing is kept, or `build` is off and nothing is kept. Raises pdftext.PdfError when
    the PDF can't be read."""
    global built
    d = load(store, nid)
    if d is not None or not build:
        return d
    pdf = _pdf(store, nid)
    if pdf is None:
        return None
    with _guard:
        lock = _locks.setdefault(nid, threading.Lock())
    with lock:
        d = load(store, nid)       # another request made it while this one waited
        if d is not None:
            return d
        sig = pdf_sig(pdf)
        out = extract(pdf, MAX_PAGES, stop)
        built += 1
        d = {"v": VERSION, "pdf": sig, "pages": int(out.get("pages") or 0),
             "no_text": [int(p) for p in out.get("no_text") or []],
             "items": [it for it in out["items"] if isinstance(it, dict) and ID_RE.match(str(it.get("id") or ""))],
             "images": {k: v for k, v in (out.get("images") or {}).items() if ID_RE.match(str(k)) and isinstance(v, str)}}
        try:
            save(store, nid, d)
        except OSError as e:
            from . import applog  # (here: this file also runs as a program of its own, outside the package)
            print(f"[research_brain] tables and equations of {nid} were not kept: {applog.why(e)}")
        return d


def image(store, nid: str, item_id: str) -> bytes | None:
    """The picture kept for an item (an equation; a table of low confidence), or None."""
    if not ID_RE.match(item_id or ""):
        return None
    d = load(store, nid)
    if not d:
        return None
    try:
        return base64.b64decode(d["images"][item_id], validate=True)
    except (KeyError, ValueError):
        return None


def public(d: dict, nid: str) -> list[dict]:
    """The items as the page gets them: a table with its CSV and markdown, each with the address of its picture."""
    from . import pdftables
    out = []
    for it in d.get("items") or []:
        o = {k: it.get(k) for k in ("id", "kind", "n", "label", "page", "box", "size")}
        if it.get("kind") == "table":
            rows = [[str(c) for c in r] for r in it.get("rows") or [] if isinstance(r, list)]
            o.update(caption=str(it.get("caption") or ""), confidence=it.get("confidence") or "low",
                     why=[str(w) for w in it.get("why") or []], rows=rows,
                     csv=pdftables.to_csv(rows) if rows else "", markdown=pdftables.to_markdown(rows) if rows else "")
        else:
            o.update(anchor=str(it.get("anchor") or ""), text=str(it.get("text") or ""))
        o["image"] = f"/api/pdfitems/{nid}/image/{it['id']}.png" if it["id"] in (d.get("images") or {}) else ""
        out.append(o)
    return out


if __name__ == "__main__":  # the child process started by extract()
    try:
        sys.path[:0] = [p for p in json.loads(os.environ.get("RB_PDF_SYS_PATH", "[]")) if isinstance(p, str)]
    except ValueError:
        pass
    try:
        _out = extract_inprocess(Path(sys.argv[1]), int(sys.argv[2]) if len(sys.argv) > 2 else MAX_PAGES)
    except Exception as _e:  # noqa: BLE001
        _out = {"error": f"{type(_e).__name__}: {_e}"[:300]}
    _answer = json.dumps(_out, ensure_ascii=False).encode("utf-8", "replace")
    if os.environ.get("RB_PDF_OUT"):
        Path(os.environ["RB_PDF_OUT"]).write_bytes(_answer)
    else:
        sys.stdout.buffer.write(_answer)
        sys.stdout.buffer.flush()
