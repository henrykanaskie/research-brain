"""A note asked for by its id, for the routes: one that is not there is a 404 in words."""
from __future__ import annotations

from fastapi import HTTPException


def note(store, nid: str, missing: str = "") -> dict:
    try:
        return store.get(nid)
    except KeyError:
        raise HTTPException(404, missing or f"No note with id '{nid}'")


def paper(store, nid: str, other: str) -> dict:
    """other: what to say when it is a note of another type."""
    n = note(store, nid)
    if n.get("type") != "paper":
        raise HTTPException(400, other)
    return n
