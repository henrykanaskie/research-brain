"""The tables and equations of a paper's PDF, for the page (app/pdfitems.py finds and keeps them).

    GET /api/pdfitems/{id}                    {"state": "ready" | "none" (nothing kept yet; ?build=1 reads the PDF
                                              now) | "no_pdf", "items": [...], "pages", "no_text": [pages with no
                                              text layer, where nothing is looked for], "tables", "equations"}
                                              A table: {id, kind, n, label, caption, page, box, size, confidence,
                                              why, rows, csv, markdown, image}; with confidence "low" it has no
                                              rows, only the picture. An equation: {id, kind, n, label, page, box,
                                              size, anchor, text, image}.
    GET /api/pdfitems/{id}/image/{item}.png   the picture kept for an item
    GET /api/pdfitems/{id}/find?label=&page=  the item an anchor in an answer means ("Eq. (7)" on p. 4, "Table 2")

Reading the PDF happens in a limited child process; nothing here calls an AI or the internet.
"""
from __future__ import annotations

import re
from types import SimpleNamespace

from fastapi import APIRouter, HTTPException, Response

from . import pdfitems, pdftext

router = APIRouter()
ctx = SimpleNamespace(store=None)


def install(app, *, store) -> None:
    ctx.store = store
    app.include_router(router)


def _paper(nid: str) -> dict:
    try:
        n = ctx.store.get(nid)
    except KeyError:
        raise HTTPException(404, f"No note with id '{nid}'")
    if n.get("type") != "paper":
        raise HTTPException(400, "Only a paper has tables and equations to show.")
    return n


def _state(nid: str, build: bool) -> dict:
    has_pdf = pdfitems._pdf(ctx.store, nid) is not None
    try:
        d = pdfitems.get(ctx.store, nid, build=build)
    except pdftext.PdfError as e:
        raise HTTPException(422, f"The PDF couldn't be read for its tables and equations: {e}.")
    if d is None:
        return {"id": nid, "state": "none" if has_pdf else "no_pdf", "items": [], "pages": 0, "no_text": [],
                "tables": 0, "equations": 0}
    items = pdfitems.public(d, nid)
    return {"id": nid, "state": "ready", "items": items, "pages": int(d.get("pages") or 0),
            "no_text": [int(p) for p in d.get("no_text") or []],
            "tables": sum(1 for i in items if i["kind"] == "table"),
            "equations": sum(1 for i in items if i["kind"] == "equation")}


@router.get("/api/pdfitems/{nid}")
def api_items(nid: str, build: int = 0):
    _paper(nid)
    return _state(nid, bool(build))


@router.get("/api/pdfitems/{nid}/image/{name}")
def api_item_image(nid: str, name: str):
    _paper(nid)
    item = name[:-4] if name.endswith(".png") else name
    data = pdfitems.image(ctx.store, nid, item)
    if data is None:
        raise HTTPException(404, "No picture is kept for that item")
    return Response(data, media_type="image/png", headers={"Cache-Control": "private, max-age=300"})


_LABEL = re.compile(r"^\s*(eq|equation|table|tab)\w*\.?\s*[(#]?\s*([A-Za-z]?\.?\d{1,3}(?:[.\-]\d{1,3})?[a-z]?)\s*\)?\s*$", re.I)


def match(items: list[dict], label: str, page: int = 0) -> dict | None:
    """The item a label in an answer means: "Eq. (7)", "Eq. #2" (the page's second equation without a number),
    "Table 2"; on `page` when it is given and has one, otherwise the first in the paper."""
    m = _LABEL.match(label or "")
    if not m:
        return None
    kind = "equation" if m.group(1).lower().startswith("eq") else "table"
    n = m.group(2)
    loose = "#" in label
    cands = [i for i in items if i["kind"] == kind and
             (i["label"].endswith(f"#{n}") if loose else str(i.get("n") or "").lower() == n.lower())]
    return next((i for i in cands if page and i["page"] == page), None) or (cands[0] if cands and not loose else None)


@router.get("/api/pdfitems/{nid}/find")
def api_find(nid: str, label: str, page: int = 0):
    _paper(nid)
    st = _state(nid, True)
    hit = match(st["items"], label, page)
    if not hit:
        raise HTTPException(404, f"{label.strip()[:40]} was not found in this paper's PDF")
    return hit
