"""The installable web app (manifest and service worker) and the images in notes.

    POST   /api/notes/image?name=  raw image body -> {url, markdown}: a figure or photo to put in a note's text
    GET    /attachments/{name}       an attached photo or figure
    GET    /manifest.webmanifest, /sw.js
"""
from __future__ import annotations

import os
import re
import secrets
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse

router = APIRouter()


class _Ctx:
    store = None
    static: Path | None = None


ctx = _Ctx()

IMAGE_MAGIC = ((b"\xff\xd8\xff", "jpg"), (b"\x89PNG\r\n\x1a\n", "png"), (b"RIFF", "webp"), (b"GIF87a", "gif"), (b"GIF89a", "gif"))
ATTACH_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,80}\.(jpg|png|webp|gif)$")
MAX_PHOTO = int(float(os.environ.get("RB_MAX_PHOTO_MB", "25")) * (1 << 20))


def install(app, *, store, static: Path) -> None:
    ctx.store, ctx.static = store, Path(static)
    app.include_router(router)


@router.get("/manifest.webmanifest")
def manifest():
    return FileResponse(ctx.static / "manifest.webmanifest", media_type="application/manifest+json")


@router.get("/sw.js")
def service_worker():
    # served from the root so it may control "/", never cached by the HTTP cache so updates arrive
    return FileResponse(ctx.static / "sw.js", media_type="text/javascript",
                        headers={"Cache-Control": "no-cache", "Service-Worker-Allowed": "/"})


# ---------------------------------------------------------------- images in notes
def _attach_dir() -> Path:
    d = Path(ctx.store.root) / "attachments"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", (s or "").lower()).strip("-")[:40] or "photo"


def _image_ext(data: bytes) -> str:
    """jpg/png/webp/gif from the file's first bytes (never its name or the request's type), or 415.
    No SVG: it can carry script."""
    if not data:
        raise HTTPException(400, "No image in the request")
    if len(data) > MAX_PHOTO:
        raise HTTPException(413, "The image is too large")
    ext = next((e for magic, e in IMAGE_MAGIC if data.startswith(magic)), None)
    if ext == "webp" and data[8:12] != b"WEBP":
        ext = None
    if not ext:
        raise HTTPException(415, "Send a JPEG, PNG, WebP or GIF image")
    return ext


def save_image(data: bytes, title: str) -> str:
    """Store an image in the attachments folder; its /attachments/ URL."""
    ext = _image_ext(data)
    from . import diskspace, fsio
    diskspace.ensure_room(_attach_dir(), len(data), "this image")
    name = f"{_slug(title)}-{secrets.token_hex(4)}.{ext}"
    fsio.write_atomic(_attach_dir() / name, data)
    return f"/attachments/{name}"


@router.post("/api/notes/image", status_code=201)
async def api_note_image(request: Request, name: str = ""):
    """A figure, photo or screenshot pasted, dropped or picked into a note: stored, and the Markdown that shows it."""
    data = await request.body()
    title = re.sub(r"[\x00-\x1f\x7f]", " ", Path(name or "").stem).strip()[:120] or "figure"
    url = save_image(data, "figure" if re.fullmatch(r"(?i)(image|screenshot|clipboard|pasted|img)[\w .-]*", title) else title)
    alt = re.sub(r"[\[\]]", "", title)
    return {"url": url, "markdown": f"![{alt}]({url})"}


@router.get("/attachments/{name}")
def get_attachment(name: str):
    if not ATTACH_RE.match(name):
        raise HTTPException(404, "Not found")
    p = _attach_dir() / name
    if not p.is_file():
        raise HTTPException(404, "Not found")
    return FileResponse(p, headers={"Cache-Control": "private, max-age=3600"})
