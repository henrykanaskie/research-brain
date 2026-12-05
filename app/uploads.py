"""Uploads written to disk as they arrive, never held whole in memory.

    path = await spool(file, limit)      the upload in a temporary file of its own folder (delete the folder
                                         after: remove(path)); 413 past `limit` bytes, with nothing left behind
    head(path, n)                        its first bytes (to tell a PDF from a photo)

A 300 MB zip of notes used to be read into one bytes object (and joined from 1 MB pieces, so twice that for a
moment); now only CHUNK bytes are in memory at a time, and the zip is opened from the file.
"""
from __future__ import annotations

import shutil
import tempfile
from pathlib import Path

from fastapi import HTTPException

CHUNK = 1 << 20


async def spool(file, limit: int, name: str = "upload.bin") -> Path:
    tmpdir = Path(tempfile.mkdtemp(prefix="rb_upload_"))
    dest = tmpdir / name
    size = 0
    try:
        with dest.open("wb") as f:
            while chunk := await file.read(CHUNK):
                size += len(chunk)
                if size > limit:
                    raise HTTPException(413, f"{getattr(file, 'filename', '') or 'A file'} is larger than {limit >> 20} MB")
                f.write(chunk)
    except BaseException:  # too big, or the disk filled up: no half upload left behind
        shutil.rmtree(tmpdir, ignore_errors=True)
        raise
    return dest


def head(path, n: int = 1024) -> bytes:
    with open(path, "rb") as f:
        return f.read(n)


def remove(path) -> None:
    """Delete a spooled upload (its own temporary folder)."""
    if path is not None:
        shutil.rmtree(Path(path).parent, ignore_errors=True)
