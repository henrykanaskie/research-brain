"""What the app's own files in a library's state folder look like: asked about each one that a library zip brings
(vaultzip.import_zip). The code that reads them trusts them, since the app wrote them itself; a zip can come from
anyone, and one number where a list belongs made every page that reads the file fail. Here in one place, a file is of
the kind its readers go through without failing, or it stays out and is named with the others left out.

Only what a reader trusts is listed. A field no shape names may hold anything. One that is named may be missing or null;
with "!" after its name it is never null, with "!!" it is always there as well. A new field of the app needs no line
here before something depends on it."""
from __future__ import annotations

import json

from .fsio import NotFinite, strict_json

TEXT, NUMBER, ANY = "text", "number", "anything"
DEEPEST = 100  # lists and objects one inside the other; the app's own go to about ten


class Map(dict):
    """An object whose keys are data (ids, days): Map(every=shape of each value)."""


def each(shape) -> Map:
    return Map(every=shape)


_PAPER = {"title": TEXT, "date": TEXT, "authors": [TEXT], "venue": TEXT, "access": TEXT, "doi": TEXT, "arxiv": TEXT,
          "url": TEXT, "abstract": TEXT, "found_via": TEXT}
_REF = {**_PAPER, "year": NUMBER}
_NAMES = [{"members": [TEXT], "name": TEXT, "at": NUMBER}]
SHAPES = {
    "review.json": {"items!": each({"due!!": TEXT, "reps!": NUMBER, "ease!": NUMBER, "interval!": NUMBER, "history": [{"at": TEXT}]}),
                    "days!": each({"new!": NUMBER, "reviewed!": NUMBER})},
    "engagement.json": each(NUMBER),
    "ui.json": each(ANY),
    "privacy.json": {"private_by_default": [TEXT]},
    "private_seen.json": each([TEXT]),
    "private_lost.json": each({"title": TEXT, "at": TEXT, "type": TEXT, "parent": TEXT, "links": [TEXT], "words!!": TEXT}),
    "region_names.json": _NAMES, "region_ai_names.json": _NAMES, "subsections.json": _NAMES,
    "region_made_names.json": [TEXT], "region-names-asked.json": [TEXT],
    "placed.json": {"seen": [TEXT]},
    "not_duplicates.json": {"pairs!": [[TEXT]]},
    "details-checked.json": each(TEXT), "block-repairs.json": each(TEXT),
    "acquire.json": each({"state": TEXT}), "access.json": each({"state!!": TEXT, "url": TEXT, "checked": TEXT}),
    "ref-explorer-cache.json": each({"at": NUMBER, "references": [_REF], "citations": [_REF]}),
    "finder.json": {"searches": [{"id": TEXT, "topic": TEXT, "status!!": TEXT, "chars_sent": NUMBER}],
                    "items": [{"id": TEXT, "key": TEXT, "search!!": TEXT, "title": TEXT, "status": TEXT, "paper": _PAPER}]},
    "novelty.json": {"runs": [{"id": TEXT, "note_id": TEXT, "title": TEXT, "idea": TEXT, "status!!": TEXT, "started_at": TEXT,
                               "chars_sent": NUMBER, "papers": [_PAPER]}]},
    "chats/": {"title": TEXT, "summary": TEXT, "updated": NUMBER,
               "messages": [{"role": TEXT, "content": TEXT, "notes": [TEXT]}],
               "compaction": {"summary": TEXT, "covered": [TEXT], "pinned": [{"fp": TEXT, "role": TEXT, "content": TEXT}]}},
    "questions/": {"items": [{"id": TEXT, "key": TEXT, "kind": TEXT, "title": TEXT, "verdict": TEXT, "found_at": TEXT,
                              "score": NUMBER, "ref": {"doi": TEXT, "arxiv": TEXT}, "paper": _PAPER}],
                   "scout": {}, "agent": {}},
    "ai-summaries/": {"text": TEXT},
    "novelty-ckpt/": {},
    "weeks/": {"entries": [{}], "edited": each(TEXT)},
    "ai_log.jsonl": {"items": [TEXT]}, "ai_log.1.jsonl": {"items": [TEXT]},   # (each line; one that is no JSON is read past)
}
# What was made for you and is kept in .index/, among all that the app makes again by itself: research directions and the
# connections an AI found, with those you took away. A backup and a library zip take these two along.
IN_INDEX = {
    "directions.json": each([{"at": TEXT, "text": TEXT, "used": NUMBER, "left_out": NUMBER, "focus": TEXT}]),
    "ai-links.json": each({"v!!": NUMBER, "at": NUMBER, "why": TEXT}),
}


def _is(value, shape) -> bool:
    if shape is ANY:
        return True
    if shape is TEXT:
        return isinstance(value, str)
    if shape is NUMBER:
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if isinstance(shape, list):
        return isinstance(value, list) and all(_is(v, shape[0]) for v in value)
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


def _deep(value) -> bool:
    level = [value]
    for _ in range(DEEPEST):
        level = [v for x in level if isinstance(x, (dict, list)) for v in (x.values() if isinstance(x, dict) else x)]
        if not level:
            return False
    return True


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
    return value == {} or not _deep(value) and _is(value, shape)  # ({}: nothing in it yet, to every reader)
