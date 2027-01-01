"""What the app's own files in a library look like: asked about each one that a library zip brings (vaultzip.import_zip),
and each time one is read (fsio.load_json, paths.read_known). The code that reads them trusts them, since the app wrote
them itself; a library can come from anyone, and one number where a list belongs made every page that reads the file
fail. Here in one place, a file is of the kind its readers go through without failing, or it stays out of an imported
library and is named with the others left out; in a library that is there already it counts as one that can't be read.

Only what a reader trusts is listed. A field no shape names may hold anything. One that is named may be missing or null;
with "!" after its name it is never null, with "!!" it is always there as well. A new field of the app needs no line
here before something depends on it. An entry that every reader passes over by itself (some) keeps no file from being read."""
from __future__ import annotations

import json
import math
from fnmatch import fnmatchcase
from pathlib import Path

from .fsio import NotFinite, strict_json

TEXT, NUMBER, YESNO, MAYBE, ANY = "text", "number", "yes or no", "text or null", "anything"
DEEPEST = 100  # lists and objects one inside the other; the app's own go to about ten


class Map(dict):
    """An object whose keys are data (ids, days): Map(every=shape of each value)."""


def each(shape) -> Map:
    return Map(every=shape)


class Some(tuple):
    """A list whose readers pass over an entry that is no object, or has nothing under one of `needs`: (shape, needs)."""


def some(shape, *needs) -> Some:
    return Some((shape, needs))


_PAPER = {"title": TEXT, "date": TEXT, "authors": [TEXT], "venue": TEXT, "access": TEXT, "doi": TEXT, "arxiv": TEXT,
          "url": TEXT, "abstract": TEXT, "found_via": TEXT}
_REF = {**_PAPER, "year": NUMBER}
_NAMES = some({"members": [TEXT], "name": TEXT, "at": NUMBER}, "members", "name")
SHAPES = {
    "review.json": {"items!": each({"due!": TEXT, "reps!": NUMBER, "ease!": NUMBER, "interval!": NUMBER, "history": [{"at": TEXT}]}),
                    "days!": each({"new!": NUMBER, "reviewed!": NUMBER})},
    "engagement.json": each(NUMBER),
    "ui.json": each(ANY),
    "privacy.json": {"private_by_default": [TEXT], "web_search": YESNO, "web_with_attachments": YESNO, "private_ok_for_local_ai": YESNO},
    "private_seen.json": each([TEXT]),
    "private_lost.json": each({"title": TEXT, "at": TEXT, "type": TEXT, "parent": TEXT, "links": [TEXT], "part": YESNO, "renamed": TEXT, "words!!": TEXT,
                               "t": NUMBER, "edge": TEXT, "in": [TEXT], "over": TEXT, "was": TEXT, "back": NUMBER,
                               "file": NUMBER, "own": TEXT}),
    "region_names.json": _NAMES, "region_ai_names.json": _NAMES, "subsections.json": _NAMES,
    "region_made_names.json": [TEXT], "region-names-asked.json": [TEXT],
    "placed.json": {"seen": [TEXT]},
    "not_duplicates.json": {"pairs": [[TEXT]]},
    "details-checked.json": each(ANY), "block-repairs.json": each(TEXT),
    "acquire.json": each({"state": TEXT}), "access.json": each({"state": TEXT, "url": TEXT, "checked": TEXT}),
    "ref-explorer-cache.json": each({"at": NUMBER, "references": [_REF], "citations": [_REF]}),
    "finder.json": {"searches": some({"id": TEXT, "topic": TEXT, "status!!": TEXT, "chars_sent": NUMBER}, "id"),
                    "items": some({"id": TEXT, "key": TEXT, "search!!": TEXT, "title": TEXT, "status": TEXT, "paper": _PAPER}, "id", "key")},
    "novelty.json": {"runs": some({"id": TEXT, "note_id": TEXT, "title": TEXT, "idea": TEXT, "status": TEXT, "started_at": TEXT,
                                   "chars_sent": NUMBER, "papers": [_PAPER]}, "id")},
    "chats/": {"title": TEXT, "summary": TEXT, "updated": NUMBER,
               "messages": some({"role": TEXT, "content": TEXT, "notes": [TEXT]}),
               "compaction": {"summary": TEXT, "covered": [TEXT], "pinned": [{"fp": TEXT, "role": TEXT, "content": TEXT}]}},
    "questions/": {"items": some({"id": TEXT, "key": TEXT, "kind": TEXT, "title": TEXT, "verdict": TEXT, "found_at": TEXT,
                                  "score": NUMBER, "ref": {"doi": TEXT, "arxiv": TEXT}, "paper": _PAPER}, "id", "key"),
                   "scout": {}, "agent": {}},
    "ai-summaries/": {"text": TEXT},
    "novelty-ckpt/": {},
    "weeks/": {"entries": some({"id": TEXT, "text": TEXT}, "id", "text"), "removed": [TEXT], "edited": each(TEXT),
               "lines": some({"id": TEXT, "text": TEXT, "group": TEXT, "kind": TEXT}, "id", "text", "group", "kind")},
    "ai_log.jsonl": {"items": [TEXT]}, "ai_log.1.jsonl": {"items": [TEXT]},   # (each line; one that is no JSON is read past)
}
# What was made for you and is kept in .index/, among all that the app makes again by itself: research directions and the
# connections an AI found, with those you took away. A backup and a library zip take these two along.
IN_INDEX = {
    "directions.json": each([{"at": TEXT, "text": TEXT, "used": NUMBER, "left_out": NUMBER, "focus": TEXT}]),
    "ai-links.json": each({"v": NUMBER, "at": NUMBER, "why": TEXT}),
}
# What a library zip never brings, and is read where it is: by folder and name, or by name alone.
_REC = {"s2_id": TEXT, "key": TEXT, "title!!": TEXT, "year": NUMBER, "authors": [TEXT], "doi": TEXT, "arxiv": TEXT, "abstract": TEXT,
        "venue": TEXT, "url": TEXT, "reason": TEXT, "score": NUMBER, "sources": [TEXT], "cited_by": NUMBER}
_SAID = {"at": TEXT, "why": TEXT}
_QUANTITY = {"name": TEXT, "value": NUMBER, "uncertainty": NUMBER, "unit": TEXT, "conditions": TEXT}
_CARD = {"id": TEXT, "kind": TEXT, "text": TEXT, "latex": TEXT, "status": TEXT, "origin": TEXT, "created": TEXT, "updated": TEXT,
         "quantity": _QUANTITY, "locator": {"quote": TEXT, "section": TEXT}}
HERE = {
    ".index/private_lost.json": SHAPES["private_lost.json"],
    "state/meta.json": {"had": [TEXT]},
    "state/library.json": {"documents": TEXT},
    "state/papers.json": {"folder": TEXT, "online_only": YESNO},
    "state/linked.json": {"folders!": [{"id!!": TEXT, "path!!": TEXT, "names": each(TEXT)}],
                          "files!": each({"f!!": TEXT, "rel!!": ANY, "size": NUMBER}), "ignored!": each([TEXT])},
    "state/backup.json": {"id": TEXT, "choice": TEXT, "destination": TEXT, "ask_after": TEXT, "last_try": TEXT, "by": TEXT,
                          "last": {"at": TEXT}, "skipped": _SAID, "error": _SAID},
    "state/unfinished.json": each(ANY),
    "cards/": {"cards!!": [_CARD], "extractions": [{}]},
    "memory/pending.json": some({"id": TEXT, "date": TEXT, "text": TEXT, "sources": [{"id!!": TEXT}]}, "id", "text", "sources"),
    "restore.json": {"links": [ANY], "regions": [ANY], "subsections": [ANY], "children": [ANY], "engagement": each(NUMBER), "review": {}},
                     # (of a deleted note, in its folder in the trash; what it names is checked one by one when it comes back)
    "main-regions.json": each(MAYBE),   # (in the trash as well: which region was each paper's first before they were changed)
}
# What the app makes again by itself, from your papers or by asking once more (fsio.load_made): by the names of the files in .index.
_ROWS = [[ANY]]
MADE_AGAIN = {
    "*.ocr.json": {"total": NUMBER, "pages!!": each({"text": TEXT})},
    "*.items.json": {"pages": NUMBER, "no_text": [NUMBER], "items!!": [{"id!!": TEXT, "rows": _ROWS, "why": [ANY]}], "images": each(TEXT)},
    "*.figs.json": {"pages": NUMBER, "sizes": [(NUMBER, NUMBER)], "images": each(TEXT),
                    "figures!!": [{"n!!": TEXT, "page!!": NUMBER, "box": (NUMBER,) * 4, "caption": TEXT}]},
    "topic-recs.json": each({"items": [_REC], "at": NUMBER, "tried": NUMBER, "sig": TEXT, "error": TEXT}),
    "refs-cache.json": each({"at": NUMBER, "refs": [{"title": TEXT}]}),
    "explanations.json": each({"sig": TEXT, "text!!": TEXT}),
    "copies-seen.json": each(NUMBER),
    "metadata_cache.json": each({"at": NUMBER, "status": NUMBER}),
    "pdf_hashes.json": each([ANY]),
    "card_links.json": {"sig!!": TEXT, "links!!": [{"a!!": TEXT, "b!!": TEXT, "a_paper!!": TEXT, "b_paper!!": TEXT, "score!!": NUMBER}]},
    "card-vectors-*.json": each({"h!!": TEXT, "v!!": [NUMBER]}),
    "vectors-*.json": each({"h!!": TEXT, "v!!": [NUMBER]}),
    "chunks-*.json": {"notes!!": each({"chunks!!": [{"text!!": TEXT, "src!!": TEXT}]}), "rows!!": _ROWS},
}


def _is(value, shape) -> bool:
    if shape is ANY:
        return True
    if shape is TEXT:
        return isinstance(value, str)
    if shape is NUMBER:
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if shape is MAYBE:
        return value is None or isinstance(value, str)
    if shape is YESNO:
        return isinstance(value, bool)
    if isinstance(shape, list):
        return isinstance(value, list) and all(_is(v, shape[0]) for v in value)
    if isinstance(shape, Some):
        entry, needs = shape
        return isinstance(value, list) and all(_is(v, entry) for v in value if isinstance(v, dict) and all(v.get(k) for k in needs))
    if isinstance(shape, tuple):
        return isinstance(value, list) and len(value) == len(shape) and all(map(_is, value, shape))
    if not isinstance(value, dict):
        return False
    if isinstance(shape, Map):
        return all(_is(v, shape["every"]) for v in value.values())
    for key, s in shape.items():
        name = key.rstrip("!")
        if name not in value:
            if key.endswith("!!"):
                return False
        elif not (value[name] is None and name == key) and not _is(value[name], s):
            return False
    return True


def _odd(value) -> bool:
    """Deeper than the app's own, or with a number in it that no answer can hold."""
    level = [value]
    for _ in range(DEEPEST):
        level = [v for x in level if isinstance(x, (dict, list)) for v in (x.values() if isinstance(x, dict) else x)]
        if any(isinstance(v, float) and not math.isfinite(v) for v in level):
            return True
        if not level:
            return False
    return True


def shape_at(path):
    """The shape of the JSON file at `path`, by its name and the folder it is in; None when no list above has it."""
    if made := made_again(path):
        return MADE_AGAIN[made]
    name, folder, above = (*reversed(Path(path).parts[-3:]), "", "")[:3]
    if folder == "state":
        return SHAPES.get(name) or HERE.get(f"state/{name}")
    if above == "state":
        return SHAPES.get(f"{folder}/")
    if folder == ".index":
        return IN_INDEX.get(name) or HERE.get(f".index/{name}")
    return HERE.get(f"{folder}/{name}") or HERE.get(f"{folder}/") or HERE.get(name)


def as_ours(path, value) -> bool:
    """Whether what a JSON file of the library holds (value) is what its readers can go through."""
    shape = shape_at(path)
    return shape is None or value in ({}, []) or not _odd(value) and _is(value, shape)


def made_again(path) -> str:
    """The name in MADE_AGAIN that the file goes by, "" for any other. Only in the index: a question called "Explanations" keeps its
    evidence in state/questions/explanations.json. (A name with a dot inside is no note's id: those lie beside the texts.)"""
    path = Path(path)
    return next((made for made in MADE_AGAIN if fnmatchcase(path.name, made) and (made.startswith("*.") or path.parent.name == ".index")), "")


def what_fits(path, value) -> dict:
    """What a reader can use of a file that is made again: of one with an entry for each paper or question, all entries but the odd."""
    if not isinstance(value, dict) or as_ours(path, value):
        return value if isinstance(value, dict) else {}
    shape = shape_at(path)
    return {k: v for k, v in value.items() if not _odd(v) and _is(v, shape["every"])} if isinstance(shape, Map) else {}


def endless(text: str | bytes) -> bool:
    """Whether a JSON file is lists in lists past what Python reads, which every reader of it would stop at."""
    try:
        json.loads(text)
    except RecursionError:
        return True
    except ValueError:
        pass
    return False


def fits(parts: tuple[str, ...], text: str | bytes) -> bool:
    """Whether the text of a file of state/ (`parts` after "state"), or of .index/ (from there), is one the app can read."""
    if parts[0] == ".index":
        return _one(text, IN_INDEX[parts[1]], no_json=False)
    shape = SHAPES.get(parts[0] if len(parts) == 1 else parts[0] + "/")
    if shape is None:
        return not endless(text)
    if not parts[-1].endswith((".json", ".jsonl")) or parts[0] == "weeks" and parts[-1].endswith(".jsonl"):
        return True
    if parts[-1].endswith(".jsonl"):
        return all(_one(line, shape, no_json=True) for line in text.splitlines())
    return _one(text, shape, no_json=False)


def _one(text, shape, no_json: bool) -> bool:
    try:
        value = strict_json(text)
    except (RecursionError, NotFinite):
        return False
    except ValueError:
        return no_json
    return value == {} or not _odd(value) and _is(value, shape)  # ({}: nothing in it yet, to every reader)
