"""Topics (user-made, many-to-many groups of notes) and per-topic reading queues.

Storage: one Markdown file per topic, vault/topics/<slug>.md, so topics are portable, readable in
Obsidian, and included in the vault snapshot:

    ---
    name: Hall thruster erosion
    description: Wall erosion and magnetic shielding
    created: 2026-11-09T10:00:00-08:00
    dismissed:                     # recommendations the user said no to (fed to S2 as negatives)
    - {s2_id: abc123, title: Some paper, at: '2026-11-09T10:05:00-08:00'}
    automatic: Hall thruster erosion   # the app made this name, no person: it can hold words of private titles
    snoozed: {abc123: '2026-11-23T10:05:00-08:00', 'note:my-paper-2020': '...'}   # "Not now", 14 days
    ---
    - [[magnetic-shielding-of-a-hall-thruster-2014]]
    - [[erosion-measurements-2019]]

A region that was emptied keeps `held`, what it held last, in its front matter: its name still says what that was.

The body is the ordered member list (one `- [[note-id]]` per line). Membership, dismissals and
snoozes are the user's decisions and live only here (never in .index, which is derived and safe
to delete). Derived caches live in .index: refs-cache.json (Semantic Scholar references per paper,
with a TTL) and topic-recs.json (each topic's last computed recommendations).

Functions other modules (the Research agent, the library map) can call without the HTTP layer:
    list_topics(store)                 -> [{slug, name, description, created, count, counts, members}]
    topic_detail(store, slug)          -> one topic with members grouped by status
    topics_for(store, note_id)         -> [{slug, name}] topics a note belongs to
    papers_by_status(store, status, topic=None) -> [{id, title, year, status, saved_because}]
    local_queue(store, idx, slug)      -> the topic's to-read papers, ranked
    queue(store, idx, embedder, slug)  -> the topic's reading queue (to-read papers + recommendations)
"""
from __future__ import annotations

from . import applog, fsio, paths, privacy

import datetime as dt
import hashlib
import os
import re
import threading
import time
from pathlib import Path

import numpy as np
import yaml

from .store import STATUSES, NoAliasDumper, load_frontmatter, now_iso, slugify, torn, yaml_why

STATUS_ORDER = ("to-read", "reading", "later", "read", "not-relevant", "")
STATUS_LABEL = {"to-read": "To read", "reading": "Reading", "later": "Later", "read": "Read",
                "not-relevant": "Not relevant", "": "No status"}
SNOOZE_DAYS = 14
REFS_TTL = 14 * 86400         # references of a paper barely change
RECS_TTL = 86400              # recommendations are refreshed at most daily (unless asked)
RECS_RETRY = 3600             # after a failed refresh (offline), don't auto-retry for an hour
RRF_K = 60
MAX_POSITIVES = 100
REC_POOL = 30                 # recommendations kept per topic
PAGE = 5                      # the queue never shows more than this at once

_MEMBER_RE = re.compile(r"^\s*[-*]\s*\[\[([a-z0-9][a-z0-9-]*)(?:\|[^\]]*)?\]\]")
_lock = threading.RLock()


class TopicError(ValueError):
    pass


def _now() -> dt.datetime:
    return dt.datetime.now().astimezone()


def _parse_time(s) -> dt.datetime | None:
    if isinstance(s, dt.datetime):
        return s if s.tzinfo else s.astimezone()
    try:
        t = dt.datetime.fromisoformat(str(s))
        return t if t.tzinfo else t.astimezone()
    except (TypeError, ValueError):
        return None


from .metadata import norm_title  # noqa: E402  (one rule for matching titles)


# ---------------------------------------------------------------- files
def _had(store, d: Path) -> bool:
    """Whether there were regions, in a library that has notes (without any it starts afresh: Layout.ensure)."""
    return any(p.parent == d for p in _names) or bool(getattr(store, "layout", None) and store.layout.had) and privacy.folder_had(store.root, d.name)


def topics_dir(store) -> Path:
    """<documents>/Topics (app/layout.py), beside Papers/ and Notes/."""
    from .layout import TOPICS_DIR
    d = Path(getattr(store, "docs", store.root)) / TOPICS_DIR
    if not os.path.lexists(d) and d.parent.is_dir() and _had(store, d):
        _unread[d] = str(paths.FolderGone(d))  # (it had regions: no empty one is made in its place)
    elif d.parent.is_dir() or not (Path(store.root) / "state" / paths.LIBRARY_CONFIG).exists():
        d.mkdir(parents=True, exist_ok=True)  # (else its drive went away: nothing is made in its place)
    return d


_names: dict[Path, str] = {}   # region file -> the name of the region when it was last read
_held: dict[Path, bool] = {}   # the folder -> whether there are any, as last noted (privacy.note_folder)
_unread: dict[Path, str] = {}  # region files, and the folder, that could not be read when last tried -> what to tell you


def unread(store) -> list[str]:
    """What to tell you of regions that can't be read (as of the last look)."""
    d = topics_dir(store)
    if not d.parent.is_dir():  # (Store.away says so, once for all that is in it)
        return []
    return [said for p, said in list(_unread.items()) if (p == d and not (d.exists() and os.access(d, os.R_OK | os.X_OK)))
            or (p.parent == d and (os.path.lexists(p) or fsio.evicted(p)))]


def _path(store, slug: str) -> Path:
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]*", slug or ""):
        raise KeyError(slug)
    return topics_dir(store) / f"{slug}.md"


def _read(store, slug: str) -> dict:
    p = _path(store, slug)
    try:
        t = _load(p, slug)
    except FileNotFoundError:
        _names.pop(p, None) if p.parent.exists() else None
        raise KeyError(slug) from None
    except OSError:
        _unread[p] = (f"The region “{_names.get(p, slug)}” can't be opened just now, so it is not shown: {p}. Another program may be "
                      "using it, or your cloud folder has not downloaded it yet.")
        raise
    if t["unreadable"]:
        _unread[p] = (f"The region “{_names.get(p, slug)}” can't be read: {t['unreadable']}. Nothing is saved over it. Put back an "
                      f"earlier copy of {p}, from a backup or your cloud service, or delete the region.")
    else:
        _unread.pop(p, None)
        _names[p] = t["name"]
    return t


def _load(p: Path, slug: str) -> dict:
    unreadable = ""
    try:
        raw = fsio.read_text(p)
    except UnicodeDecodeError:
        from .noteimport import _decode
        raw, unreadable = _decode(p.read_bytes()), "not saved as UTF-8"
    raw = raw.replace("\r\n", "\n").removeprefix("\ufeff")
    cut = torn(raw, True)
    unreadable = unreadable or cut
    if not unreadable and re.fullmatch(r"- ?(\[(\[[a-z0-9-]*\]?)?)?", raw.rsplit("\n", 1)[-1]):  # (each line is written whole)
        unreadable = cut = "its file ends in the middle of its list"
    meta, body = {}, raw
    if raw.startswith("---\n"):
        end = raw.find("\n---\n", 3)
        if end == -1 and raw.rstrip().endswith("\n---"):
            end = len(raw.rstrip()) - 4
        if end != -1:
            try:
                loaded = load_frontmatter(raw[4:end + 1])
                meta = loaded if isinstance(loaded, dict) else {}
            except yaml.YAMLError as e:
                unreadable = yaml_why(e)
            body = raw[end + 5:]
    members: list[str] = []
    for line in body.splitlines():
        m = _MEMBER_RE.match(line)
        if m and m.group(1) not in members:
            members.append(m.group(1))
    dismissed = [d for d in (meta.get("dismissed") or []) if isinstance(d, dict)]
    snoozed = meta.get("snoozed") if isinstance(meta.get("snoozed"), dict) else {}
    created = meta.get("created")
    return {
        "slug": slug,
        # why its properties can't be read: it is shown, never saved over (_write), and named to no AI (regions.name_for_ai)
        "unreadable": unreadable,
        "torn": bool(cut),  # wiped or cut short: there is nothing to mend in a text editor
        "name": str(meta.get("name") or (unreadable and _names.get(p)) or slug),
        "description": str(meta.get("description") or ""),
        "created": created.isoformat() if isinstance(created, (dt.date, dt.datetime)) else str(created or ""),
        "members": members,
        # (the name itself: renamed by hand in the file, it is yours)
        "automatic": bool(meta.get("automatic")) and str(meta["automatic"]) == str(meta.get("name") or slug),
        "held": [str(m) for m in meta.get("held") or []] if not members and isinstance(meta.get("held"), list) else [],
        "dismissed": [{"s2_id": str(d.get("s2_id") or ""), "title": str(d.get("title") or ""),
                       "at": str(d.get("at") or "")} for d in dismissed],
        "snoozed": {str(k): str(v) for k, v in snoozed.items() if v},
    }


def _write(store, t: dict) -> None:
    if t.get("unreadable"):
        raise TopicError(f"The region file {t['slug']}.md can't be read ({t['unreadable']}). "
                         + ("Put back an earlier copy, from a backup or your cloud service, or delete the region." if t.get("torn") else
                            "Fix it in a text editor, or put back an earlier copy; saving now would erase what it says."))
    if not topics_dir(store).exists():
        raise paths.FolderGone(topics_dir(store))
    now = _now()
    snoozed = {k: v for k, v in (t.get("snoozed") or {}).items() if (_parse_time(v) or now) > now}
    meta = {"name": t["name"], "description": t.get("description") or "", "created": t.get("created") or now_iso()}
    if t.get("automatic"):
        meta["automatic"] = t["name"]
    if t.get("dismissed"):
        meta["dismissed"] = t["dismissed"]
    if snoozed:
        meta["snoozed"] = snoozed
    if not t["members"] and _path(store, t["slug"]).exists():  # emptied (see has_visible)
        before = _read(store, t["slug"])
        if held := before["members"] or before["held"]:
            meta["held"] = held
    front = yaml.dump(meta, Dumper=NoAliasDumper, sort_keys=False, allow_unicode=True, width=1000)
    body = "".join(f"- [[{m}]]\n" for m in t["members"])
    p = _path(store, t["slug"])
    fsio.write_atomic(p, f"---\n{front}---\n{body}")


def _all_slugs(store) -> list[str]:
    d = topics_dir(store)
    try:
        names = os.listdir(d)
    except OSError:
        if d not in _unread or d.exists():
            _unread[d] = f"The folder {d} can't be opened just now, so your regions are not shown. Another program may be using it."
        return []
    _unread.pop(d, None)
    slugs = sorted(m.group(1) for n in names if (m := re.fullmatch(r"([a-z0-9][a-z0-9-]*)\.md", fsio.real_name(n))))
    if _held.get(d) != bool(slugs):
        _held[d] = bool(slugs)
        privacy.note_folder(store.root, d.name, _held[d])
    return slugs


def _taken(store, name: str, but: str = "") -> bool:
    """Whether a region other than `but` has this name. Raises OSError when one that can't be opened just now may have it."""
    for slug in _all_slugs(store):
        try:
            if slug != but and _read(store, slug)["name"].casefold() == name.casefold():
                return True
        except KeyError:
            continue
        except OSError:
            was = _names.get(_path(store, slug))
            if was.casefold() == name.casefold() if was else re.fullmatch(re.escape(slugify(name, 50)) + r"(-\d+)?", slug):
                raise
    return False


def _notes_by_id(store) -> dict[str, dict]:
    return {n["id"]: n for n in store.all()}


def _brief(n: dict) -> dict:
    return {"id": n["id"], "title": n["title"], "type": n["type"], "year": n["year"],
            "authors": n["authors"][:3], "status": n.get("status") or "", "saved_because": n.get("saved_because") or "",
            "s2_id": n.get("s2_id") or ""}


def _counts(members: list[str], by_id: dict) -> dict[str, int]:
    c = {s: 0 for s in STATUS_ORDER}
    for m in members:
        if m in by_id:
            c[by_id[m].get("status") or ""] += 1
    return c


# ---------------------------------------------------------------- CRUD
def list_topics(store, by_id: dict | None = None) -> list[dict]:
    by_id = by_id if by_id is not None else _notes_by_id(store)
    out = []
    for slug in _all_slugs(store):
        try:
            t = _read(store, slug)
        except (KeyError, OSError):
            continue
        live = [m for m in t["members"] if m in by_id]
        out.append({"slug": slug, "name": t["name"], "description": t["description"], "created": t["created"],
                    "automatic": t["automatic"], "count": len(live), "counts": _counts(live, by_id), "members": live,
                    **({"torn": True} if t["torn"] else {})})
    out.sort(key=lambda t: t["name"].casefold())
    return out


def nameable(store, visible) -> list[dict]:
    """The regions whose names an AI may be told, as list_topics gives them. `visible`: the notes it may see, by id."""
    return [t for t in list_topics(store) if name_for_ai(get_topic(store, t["slug"]), visible)]


def has_visible(t: dict, visible) -> bool:
    """Whether a region (get_topic, or a row of memory.topics_snapshot) holds, or held when it was emptied, something in
    `visible`. One that never held anything counts too."""
    notes = t.get("members") or t.get("ids") or t.get("held")
    return not notes or any(m in visible for m in notes)


def name_for_ai(t: dict, visible) -> str:
    """The name of a region (as for has_visible) as an AI that sees the notes in `visible` may be told it, else "". A name
    says what is in the region, so one that holds only private notes is not named, and a name the app made only when
    all its words are in what the AI may see of them (regions.name_for_ai)."""
    from . import regions
    notes = t.get("members") or t.get("ids") or t.get("held") or []
    return regions.name_for_ai(t, [regions.named_from(visible[m]) for m in notes if m in visible]) if has_visible(t, visible) else ""


def get_topic(store, slug: str) -> dict:
    with _lock:
        return _read(store, slug)


def create_topic(store, name: str, description: str = "", members: list[str] | None = None,
                 automatic: bool | None = None) -> dict:
    """`automatic`: whether the app made the name, False when a person wrote it. Not said: whether it is a name the app
    has made (app/regions.py made_by_app), so that no way of making a region can forget to say it."""
    from . import regions
    name = " ".join((name or "").split())[:120]
    if not name:
        raise TopicError("Give the region a name")
    with _lock:
        if _taken(store, name):
            raise TopicError(f"There is already a region called “{name}”")
        base = slugify(name, 50)
        slug, i = base, 2
        while _path(store, slug).exists() or fsio.evicted(_path(store, slug)):
            slug, i = f"{base}-{i}", i + 1
        valid = _valid_members(store, members or [])
        t = {"slug": slug, "name": name, "description": " ".join((description or "").split())[:500],
             "created": now_iso(), "members": valid,
             "automatic": regions.made_by_app(store, name) if automatic is None else automatic, "dismissed": [], "snoozed": {}}
        _write(store, t)
        return _read(store, slug)


def update_topic(store, slug: str, name: str | None = None, description: str | None = None, automatic: bool = False) -> dict:
    """`automatic`: whether the app made the new name. By default a person wrote it, or confirmed the one it has."""
    with _lock:
        t = _read(store, slug)
        if name is not None:
            name = " ".join(name.split())[:120]
            if not name:
                raise TopicError("Give the region a name")
            if _taken(store, name, slug):
                raise TopicError(f"There is already a region called “{name}”")
            t["name"], t["automatic"] = name, automatic
        if description is not None:
            t["description"] = " ".join(description.split())[:500]
        _write(store, t)
        return _read(store, slug)


def delete_topic(store, slug: str) -> None:
    with _lock:
        p = _path(store, slug)
        if not p.exists():
            raise KeyError(slug)
        dest = Path(store.trash_dir) / f"topic-{slug}-{dt.datetime.now().strftime('%Y%m%d-%H%M%S')}"
        dest.mkdir(parents=True, exist_ok=True)
        fsio.move(p, dest / p.name)
        _names.pop(p, None)
    _drop_recs(store, slug)


def _valid_members(store, ids: list[str]) -> list[str]:
    out = []
    for nid in ids:
        if not isinstance(nid, str) or nid in out:
            continue
        try:
            n = store.get(nid)
        except KeyError:
            raise TopicError(f"No note with id '{nid}'")
        if n["type"] == "fragment":
            raise TopicError("Add the paper or note itself to a region, not one of its fragments")
        out.append(nid)
    return out


def add_notes(store, slug: str, ids: list[str]) -> dict:
    with _lock:
        t = _read(store, slug)
        for nid in _valid_members(store, ids):
            if nid not in t["members"]:
                t["members"].append(nid)
        _write(store, t)
        return _read(store, slug)


def remove_note(store, slug: str, nid: str) -> dict:
    with _lock:
        t = _read(store, slug)
        t["members"] = [m for m in t["members"] if m != nid]
        _write(store, t)
        return _read(store, slug)


def remove_notes(store, slug: str, ids) -> dict:
    """Take several notes out of a topic in one write (reorganizing moves hundreds at once)."""
    drop = set(ids)
    with _lock:
        t = _read(store, slug)
        t["members"] = [m for m in t["members"] if m not in drop]
        _write(store, t)
        return _read(store, slug)


def topics_for(store, nid: str) -> list[dict]:
    out = []
    for slug in _all_slugs(store):
        try:
            t = _read(store, slug)
        except (KeyError, OSError):
            continue
        if nid in t["members"]:
            out.append({"slug": slug, "name": t["name"]})
    out.sort(key=lambda t: t["name"].casefold())
    return out


def topic_detail(store, slug: str) -> dict:
    """The topic with its live members grouped by status: groups = [{status, label, count, items}]."""
    t = get_topic(store, slug)
    by_id = _notes_by_id(store)
    live = [m for m in t["members"] if m in by_id]
    groups = []
    for s in STATUS_ORDER:
        items = [_brief(by_id[m]) for m in live if (by_id[m].get("status") or "") == s]
        groups.append({"status": s, "label": STATUS_LABEL[s], "count": len(items), "items": items})
    from . import privacy
    seen = {i: n for i, n in by_id.items() if not privacy.is_private_id(i)}
    broken = {"unreadable": t["unreadable"], "torn": t["torn"], "file": str(_path(store, slug))} if t["unreadable"] else {"unreadable": ""}
    hidden = not broken["unreadable"] and has_visible(t, seen) and not name_for_ai(t, seen)  # not told to a hosted AI until you say it may be
    return {"slug": slug, **broken, "name": t["name"], "description": t["description"], "created": t["created"],
            "count": len(live), "counts": _counts(live, by_id), "members": live, "groups": groups, "name_hidden": hidden,
            "dismissed": len(t["dismissed"])}


def papers_by_status(store, status: str, topic: str | None = None) -> list[dict]:
    """Library papers/notes with a reading status, optionally only those in one topic."""
    if status not in STATUSES and status != "":
        raise TopicError(f"status must be one of {', '.join(STATUSES)}")
    by_id = _notes_by_id(store)
    ids = get_topic(store, topic)["members"] if topic else sorted(by_id)
    return [_brief(by_id[i]) for i in ids if i in by_id and by_id[i]["type"] != "fragment"
            and (by_id[i].get("status") or "") == status]


# ---------------------------------------------------------------- dismiss / snooze
def dismiss(store, slug: str, s2_id: str = "", title: str = "") -> dict:
    if not (s2_id or title):
        raise TopicError("Say which recommendation to dismiss")
    with _lock:
        t = _read(store, slug)
        if not any((s2_id and d["s2_id"] == s2_id) or (not s2_id and norm_title(d["title"]) == norm_title(title))
                   for d in t["dismissed"]):
            t["dismissed"].append({"s2_id": s2_id, "title": title[:300], "at": now_iso()})
        _write(store, t)
        return _read(store, slug)


def snooze(store, slug: str, key: str, days: int = SNOOZE_DAYS) -> dict:
    """key = a recommendation's s2_id, or "note:<id>" for a library paper in the queue."""
    if not key:
        raise TopicError("Say what to snooze")
    days = max(1, min(int(days or SNOOZE_DAYS), 365))
    with _lock:
        t = _read(store, slug)
        t["snoozed"][key] = (_now() + dt.timedelta(days=days)).isoformat(timespec="seconds")
        _write(store, t)
        return _read(store, slug)


def _snoozed(t: dict) -> set[str]:
    now = _now()
    return {k for k, v in t["snoozed"].items() if (_parse_time(v) or now) > now}


def _dismissed_keys(t: dict) -> tuple[set[str], set[str]]:
    return ({d["s2_id"] for d in t["dismissed"] if d["s2_id"]},
            {norm_title(d["title"]) for d in t["dismissed"] if d["title"]})


# ---------------------------------------------------------------- embeddings helpers
def _vectors(idx: dict, ids: list[str]) -> np.ndarray | None:
    m = idx.get("m")
    if m is None:
        return None
    pos = {i: k for k, i in enumerate(idx.get("ids") or [])}
    rows = [pos[i] for i in ids if i in pos]
    return m[rows] if rows else None


def _unit(v: np.ndarray) -> np.ndarray:
    n = float(np.linalg.norm(v))
    return v / n if n > 0 else v


def _anchors(t: dict, by_id: dict) -> list[str]:
    """Papers that define what the topic is about: the ones read or being read, else every member
    that isn't marked not relevant."""
    live = [m for m in t["members"] if m in by_id]
    core = [m for m in live if by_id[m].get("status") in ("read", "reading")]
    return core or [m for m in live if by_id[m].get("status") != "not-relevant"]


# ---------------------------------------------------------------- local queue (to-read papers)
def local_queue(store, idx: dict, slug: str, by_id: dict | None = None, t: dict | None = None) -> list[dict]:
    """The topic's own to-read papers, most relevant first: cosine similarity to the centroid of
    the topic's read/reading papers, plus 0.15 for each topic paper that cites it."""
    t = t or get_topic(store, slug)
    by_id = by_id if by_id is not None else idx.get("by_id") or _notes_by_id(store)
    live = [m for m in t["members"] if m in by_id]
    snoozed = _snoozed(t)
    todo = [m for m in live if by_id[m].get("status") == "to-read" and f"note:{m}" not in snoozed]
    if not todo:
        return []
    anchors = [a for a in _anchors(t, by_id) if a not in todo] or []
    cited = {m: sum(1 for o in live if o != m and m in (by_id[o].get("cites") or [])) for m in todo}
    av = _vectors(idx, anchors)
    centroid = _unit(av.mean(axis=0)) if av is not None and len(av) else None
    pos = {i: k for k, i in enumerate(idx.get("ids") or [])}
    out = []
    for k, m in enumerate(todo):
        sim, near = 0.0, ""
        if centroid is not None and m in pos and idx.get("m") is not None:
            v = idx["m"][pos[m]]
            sim = float(v @ centroid)
            sims = av @ v
            j = int(np.argmax(sims))
            near = [a for a in anchors if a in pos][j] if float(sims[j]) > 0 else ""
        score = sim + 0.15 * cited[m]
        if cited[m]:
            reason = f"Cited by {cited[m]} paper{'s' if cited[m] != 1 else ''} in this region"
        elif near:
            reason = f"Similar to {by_id[near]['title']}"
        else:
            reason = "In this region, not read yet"
        item = _brief(by_id[m])
        item.update(kind="library", key=f"note:{m}", reason=reason, score=round(score, 4), _order=k)
        out.append(item)
    out.sort(key=lambda x: (-x["score"], x["_order"]))
    for x in out:
        x.pop("_order", None)
    return out


# ---------------------------------------------------------------- recommendations (background, cached)
_running: dict[str, threading.Thread] = {}
_run_lock = threading.Lock()


def _recs_cache(store) -> dict:
    return store.load_json("topic-recs.json")


def _drop_recs(store, slug: str) -> None:
    with _lock:
        c = _recs_cache(store)
        if slug in c:
            del c[slug]
            store.save_json("topic-recs.json", c)


def _positives_negatives(t: dict, by_id: dict) -> tuple[list[str], list[str]]:
    from .citations import s2_key
    try:  # a paper marked private (app/privacy.py) isn't sent to Semantic Scholar as a recommendation seed
        from . import privacy
        priv = privacy.private_ids()
    except Exception:  # can't tell which are private: none is sent
        priv = frozenset(t["members"])
    live = [by_id[m] for m in t["members"] if m in by_id and by_id[m]["type"] == "paper" and m not in priv]
    pos = [s2_key(n) for n in live if s2_key(n) and n.get("status") != "not-relevant"][-MAX_POSITIVES:]
    neg = [s2_key(n) for n in live if s2_key(n) and n.get("status") == "not-relevant"]
    neg += [d["s2_id"] for d in t["dismissed"] if d["s2_id"]]
    return pos, list(dict.fromkeys(neg))


def _signature(pos: list[str], neg: list[str]) -> str:
    return hashlib.sha1(("|".join(sorted(pos)) + "#" + "|".join(sorted(neg))).encode()).hexdigest()[:16]


def _cached_refs(store, key: str) -> list[dict]:
    """scholar.references for one paper, cached in .index/refs-cache.json for REFS_TTL."""
    from . import citations
    cache = store.load_json("refs-cache.json")
    hit = cache.get(key)
    if hit and time.time() - float(hit.get("at", 0)) < REFS_TTL:
        return hit.get("refs") or []
    refs = citations._fetch(key)  # throttled; raises citations.Unreachable when offline
    with _lock:
        cache = store.load_json("refs-cache.json")
        cache[key] = {"at": time.time(), "refs": refs}
        store.save_json("refs-cache.json", cache)
    return refs


def compute_recs(store, idx: dict, embedder, slug: str) -> dict:
    """Recommend papers not in the library for a topic, fusing three ranked lists with reciprocal
    rank fusion (score = sum over lists of 1 / (60 + rank)):
      (a) papers cited by 2+ of the topic's papers (ranked by how many cite them),
      (b) Semantic Scholar multi-paper recommendations (positives = the topic's papers, negatives =
          its not-relevant papers and everything dismissed), in the order S2 returns them,
      (c) similarity of each candidate's title + abstract to the topic's centroid.
    Returns {"items", "errors", "offline"}. Network failures in one source don't stop the others."""
    from . import citations, scholar
    t = get_topic(store, slug)
    by_id = idx.get("by_id") or _notes_by_id(store)
    lib = citations.LibraryIndex(list(by_id.values()))
    pos, neg = _positives_negatives(t, by_id)
    d_ids, d_titles = _dismissed_keys(t)
    errors: list[str] = []
    offline = False
    cands: dict[str, dict] = {}

    def key_of(c: dict) -> str:
        return c.get("s2_id") or ("t:" + norm_title(c.get("title", "")))

    def excluded(c: dict) -> bool:
        return (not c.get("title") or lib.match(c) is not None or (c.get("s2_id") and c["s2_id"] in d_ids)
                or norm_title(c["title"]) in d_titles)

    # (a) cited by 2+ topic papers
    cite_count: dict[str, int] = {}
    for key in pos:
        try:
            refs = _cached_refs(store, key)
        except citations.Unreachable as e:
            offline = True
            errors.append(str(e))
            break
        except Exception as e:  # rate limited, 5xx: skip this paper
            errors.append(f"references: {e}")
            continue
        seen = set()
        for r in refs:
            if excluded(r):
                continue
            k = key_of(r)
            if k in seen:
                continue
            seen.add(k)
            cite_count[k] = cite_count.get(k, 0) + 1
            cands.setdefault(k, {"s2_id": r.get("s2_id", ""), "title": r["title"], "doi": r.get("doi", ""),
                                 "arxiv": r.get("arxiv", ""), "year": None, "authors": [], "abstract": ""})
    list_a = sorted((k for k, n in cite_count.items() if n >= 2), key=lambda k: (-cite_count[k], cands[k]["title"]))

    # (b) Semantic Scholar recommendations
    list_b: list[str] = []
    if pos and not offline:
        try:
            citations._throttle()
            for p in scholar.recommend_for_papers(pos, neg, limit=60):
                if excluded(p):
                    continue
                k = key_of(p)
                base = cands.setdefault(k, {"s2_id": p.get("s2_id", ""), "title": p["title"]})
                for f in ("doi", "arxiv", "year", "authors", "abstract", "venue", "url"):
                    if p.get(f) and not base.get(f):
                        base[f] = p[f]
                if k not in list_b:
                    list_b.append(k)
        except scholar.ScholarError as e:
            if "Couldn't reach" in str(e):
                offline = True
            errors.append(f"recommendations: {e}")
    # (c) semantic similarity to the topic's centroid (and to its closest paper, for the reason)
    sim: dict[str, float] = {}
    near: dict[str, str] = {}
    anchors = _anchors(t, by_id)
    av = _vectors(idx, anchors)
    anchor_ids = [a for a in anchors if a in set(idx.get("ids") or [])]
    if av is not None and len(av) and cands:
        centroid = _unit(av.mean(axis=0))
        for k, c in cands.items():
            try:
                v = embedder.embed_query(f"{c['title']}\n\n{c.get('abstract') or ''}")
            except Exception:
                v = None
            if v is None or v.shape[0] != centroid.shape[0]:
                continue
            sim[k] = float(v @ centroid)
            sims = av @ v
            j = int(np.argmax(sims))
            if float(sims[j]) > 0.05:
                near[k] = anchor_ids[j]
    list_c = sorted((k for k, s in sim.items() if s > 0), key=lambda k: -sim[k])

    fused: dict[str, float] = {}
    for lst in (list_a, list_b, list_c):
        for r, k in enumerate(lst):
            fused[k] = fused.get(k, 0.0) + 1.0 / (RRF_K + r + 1)
    # a candidate only seen as a reference of ONE topic paper, with no other signal, isn't evidence
    keep = [k for k in fused if k in set(list_a) | set(list_b)]
    keep.sort(key=lambda k: (-fused[k], cands[k]["title"]))
    items = []
    for k in keep[:REC_POOL]:
        c = cands[k]
        n_cite = cite_count.get(k, 0)
        if n_cite >= 2:
            reason = f"Cited by {n_cite} papers in this region"
        elif k in near and sim.get(k, 0) > 0.05:
            reason = f"Similar to {by_id[near[k]]['title']}"
        else:
            reason = "Semantic Scholar recommends it for this region"
        sources = [s for s, lst in (("cited", list_a), ("s2", list_b), ("similar", list_c)) if k in lst]
        items.append({"kind": "rec", "key": c.get("s2_id") or k, "s2_id": c.get("s2_id", ""), "title": c["title"],
                      "year": c.get("year"), "authors": (c.get("authors") or [])[:3], "doi": c.get("doi", ""),
                      "arxiv": c.get("arxiv", ""), "abstract": (c.get("abstract") or "")[:1500],
                      "venue": c.get("venue", ""), "url": c.get("url", ""),
                      "reason": reason, "score": round(fused[k], 5), "sources": sources, "cited_by": n_cite})
    return {"items": items, "errors": errors, "offline": offline and not items, "sig": _signature(pos, neg)}


def refresh_recs(store, idx_fn, embedder, slug: str) -> dict:
    """Compute and cache a topic's recommendations (synchronously). Offline or failed: keep the old
    items and record when it was tried, so the queue can say it's showing cached ones."""
    res = compute_recs(store, idx_fn(), embedder, slug)
    with _lock:
        cache = _recs_cache(store)
        old = cache.get(slug) or {}
        entry = dict(old)
        entry["tried"] = time.time()
        failed = not res["items"] and res["errors"]
        if failed:
            entry["error"] = res["errors"][0]
            entry["offline"] = bool(res["offline"])
        else:
            entry.update(items=res["items"], at=time.time(), sig=res["sig"], error="", offline=False)
        cache[slug] = entry
        store.save_json("topic-recs.json", cache)
    return entry


def kick_refresh(store, idx_fn, embedder, slug: str) -> bool:
    """Start a background refresh for the topic unless one is already running. True if started."""
    with _run_lock:
        th = _running.get(slug)
        if th and th.is_alive():
            return False

        def run():
            try:
                refresh_recs(store, idx_fn, embedder, slug)
            except KeyError:
                pass  # topic deleted meanwhile
            except Exception as e:
                print(f"[research_brain] recommendations for topic {slug} failed: {applog.why(e)}")
            finally:
                with _run_lock:
                    _running.pop(slug, None)
        th = threading.Thread(target=run, daemon=True, name=f"topic-recs-{slug}")
        _running[slug] = th
        th.start()
        return True


def is_refreshing(slug: str) -> bool:
    with _run_lock:
        th = _running.get(slug)
        return bool(th and th.is_alive())


def wait_refresh(slug: str, timeout: float = 30.0) -> None:
    with _run_lock:
        th = _running.get(slug)
    if th:
        th.join(timeout)


def _needs_refresh(entry: dict, sig: str) -> bool:
    now = time.time()
    if entry.get("tried") and now - float(entry["tried"]) < RECS_RETRY and entry.get("error"):
        return False  # failed recently (offline): don't hammer
    if not entry.get("at"):
        return True
    return now - float(entry["at"]) > RECS_TTL or entry.get("sig") != sig


def cached_recs(store, slug: str, t: dict, by_id: dict) -> list[dict]:
    """The cached recommendations still worth showing: not dismissed, not snoozed, not now in the library."""
    from .citations import LibraryIndex
    entry = _recs_cache(store).get(slug) or {}
    lib = LibraryIndex(list(by_id.values()))
    d_ids, d_titles = _dismissed_keys(t)
    sn = _snoozed(t)
    out = []
    for it in entry.get("items") or []:
        if it.get("s2_id") in d_ids or norm_title(it.get("title", "")) in d_titles or it.get("key") in sn:
            continue
        if lib.match(it) is not None:
            continue
        out.append(dict(it))
    return out


def find_rec(store, slug: str, s2_id: str) -> dict | None:
    for it in (_recs_cache(store).get(slug) or {}).get("items") or []:
        if it.get("s2_id") == s2_id or it.get("key") == s2_id:
            return dict(it)
    return None


def queue(store, idx: dict, embedder, slug: str, idx_fn=None, offset: int = 0, limit: int = PAGE,
          auto: bool = True) -> dict:
    """The topic's reading queue: its to-read papers (ranked) first, then cached recommendations.
    Never computes recommendations inline: a stale or missing cache starts a background refresh."""
    t = get_topic(store, slug)
    by_id = idx.get("by_id") or _notes_by_id(store)
    local = local_queue(store, idx, slug, by_id, t)
    recs = cached_recs(store, slug, t, by_id)
    entry = _recs_cache(store).get(slug) or {}
    pos, neg = _positives_negatives(t, by_id)
    refreshing = is_refreshing(slug)
    if auto and idx_fn is not None and pos and not refreshing and _needs_refresh(entry, _signature(pos, neg)) \
            and os.environ.get("RB_RECS_AUTO", "1") != "0":
        refreshing = kick_refresh(store, idx_fn, embedder, slug)
    items = local + recs
    limit = max(1, min(int(limit or PAGE), 50))
    offset = max(0, int(offset or 0))
    note = ""
    if not pos:
        state = "none"
        note = "" if not t["members"] else "Recommendations need papers with a DOI, arXiv id or Semantic Scholar id."
    elif entry.get("error") and entry.get("offline"):
        state = "offline"
        note = (f"Offline. Showing recommendations from {_ago(entry['at'])}." if entry.get("at") and recs
                else "Offline. Showing only your to-read papers.")
    elif entry.get("error") and not entry.get("at"):
        state = "error"
        note = "Couldn't get recommendations just now. Showing your to-read papers."
    elif refreshing and not entry.get("at"):
        state = "refreshing"
        note = "Looking for recommendations."
    else:
        state = "fresh" if entry.get("at") else "none"
    return {"slug": slug, "name": t["name"], "items": items[offset:offset + limit], "total": len(items),
            "offset": offset, "limit": limit, "to_read": len(local), "recommended": len(recs),
            "recs_state": state, "refreshing": refreshing, "note": note,
            "recs_at": entry.get("at")}


def global_queue(store, idx: dict, embedder, idx_fn=None, offset: int = 0, limit: int = PAGE) -> dict:
    """Next to read across every topic: round-robin over the topics' own queues (so no one topic
    crowds out the others), de-duplicated. With no topics, the library's to-read papers, newest first."""
    by_id = idx.get("by_id") or _notes_by_id(store)
    slugs = [t["slug"] for t in list_topics(store, by_id)]
    per: list[tuple[dict, list[dict]]] = []
    notes = []
    for slug in slugs:
        try:
            q = queue(store, idx, embedder, slug, idx_fn=idx_fn, offset=0, limit=50)
        except KeyError:
            continue
        per.append((q, q["items"]))
        if q["note"] and q["recs_state"] == "offline":
            notes.append(q["note"])
    items, seen = [], set()
    if per:
        depth = max(len(lst) for _, lst in per)
        for r in range(depth):
            for q, lst in per:
                if r < len(lst):
                    it = lst[r]
                    k = it.get("id") or it.get("s2_id") or norm_title(it["title"])
                    if k in seen:
                        continue
                    seen.add(k)
                    items.append(dict(it, topic={"slug": q["slug"], "name": q["name"]}))
    else:
        todo = [n for n in by_id.values() if n["type"] == "paper" and n.get("status") == "to-read"]
        todo.sort(key=lambda n: n.get("created") or "", reverse=True)
        for n in todo:
            it = _brief(n)
            it.update(kind="library", key=f"note:{n['id']}", reason="Added to your library, not read yet", score=0.0,
                      topic=None)
            items.append(it)
    limit = max(1, min(int(limit or PAGE), 50))
    offset = max(0, int(offset or 0))
    return {"items": items[offset:offset + limit], "total": len(items), "offset": offset, "limit": limit,
            "topics": len(per), "note": "Offline. Some recommendations are from earlier." if notes else ""}


def _ago(ts: float) -> str:
    s = max(0, time.time() - float(ts))
    if s < 3600:
        return "a few minutes ago" if s < 600 else f"{int(s // 60)} minutes ago"
    if s < 86400:
        h = int(s // 3600)
        return f"{h} hour{'s' if h != 1 else ''} ago"
    d = int(s // 86400)
    return f"{d} day{'s' if d != 1 else ''} ago"


# ---------------------------------------------------------------- regions -> topic suggestions
def suggest_from_regions(store, regions: list[dict]) -> list[dict]:
    """regions: [{"id", "label", "members": [note ids]}] (auto-detected graph regions). Returns those
    not already covered by a topic (Jaccard overlap < 0.6), with the label as a suggested name."""
    existing = []
    for slug in _all_slugs(store):
        try:
            existing.append(set(_read(store, slug)["members"]))
        except (KeyError, OSError):
            continue
    out = []
    for r in regions:
        mem = set(r["members"])
        if len(mem) < 2:
            continue
        if any(len(mem & e) / max(1, len(mem | e)) >= 0.6 for e in existing):
            continue
        label = (r.get("label") or "").strip()
        name = (label[:1].upper() + label[1:]) if label else f"Region {r['id'] + 1}"
        out.append({"region": r["id"], "name": name, "label": label, "size": len(mem), "members": r["members"]})
    return out
