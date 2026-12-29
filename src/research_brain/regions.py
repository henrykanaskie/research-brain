"""Region names on the graph.

Regions (app/server.py `_clusters`) are found again every time the library changes, so their ids aren't
stable. A region is recognised by its members instead: the set of papers and notes in it.

A region's name, in order:
  1. a region you made IS a topic (a file in Topics/): one thing with one name, on the map, in the Regions drawer and
     everywhere else ("topic" is only what it's called in the files and the API). The map draws each of your regions
     as one of its regions (app/server.py _topic_regions) and says which (`_topic` on the cluster), so its name is
     always the topic's. A group the map found with no topic behind it (a suggestion) is matched to a topic with
     the same papers (Jaccard overlap >= MATCH) only for old maps that don't say;
  2. a name you gave a region the map found by similarity (kept in <library>/state/region_names.json, matched by
     members). It follows the region as papers join or leave it: a region holding at least half of the papers you
     named (or half of its papers being them) keeps the name, and the stored members move with it;
  3. the research area your AI agent named it (state/region_ai_names.json; app/server.py names regions in the
     background from paper titles, never private ones), e.g. "Collisional-Radiative Models";
  4. its automatic name (its most distinctive phrase, from the titles on this computer).

A name the app made (an automatic one, or one by a model on this computer that may read private items) can hold words of
private titles. It stays the app's name when the region is kept (`automatic` in the topic file) until a person writes or
confirms one, and an AI is told it only through name_for_ai. Which names the app made is remembered in
state/region_made_names.json, so it holds whichever way a region is made of one.

Renaming a region renames its topic. Older versions let the two differ: the region's name wins, and its topic takes it
the next time the map is worked out (unify()), if the topic's papers really are the region's.
"""
from __future__ import annotations

from . import fsio

import json
import re
import threading
import time
from pathlib import Path

MATCH = 0.5  # Jaccard overlap for "the same group of papers"
MAX_NAME = 80
_lock = threading.Lock()


def _file(store, name: str = "region_names.json") -> Path:
    d = Path(store.root) / "state"
    d.mkdir(parents=True, exist_ok=True)
    return d / name


AI_FILE = "region_ai_names.json"
MADE_FILE = "region_made_names.json"
MAX_MADE = 5000


def _load(store, name: str = "region_names.json") -> list[dict]:
    try:
        raw = fsio.load_json(_file(store, name), list)
    except OSError:
        return []
    out = []
    for r in raw:
        if isinstance(r, dict) and isinstance(r.get("members"), list) and str(r.get("name") or "").strip():
            out.append({"members": [str(m) for m in r["members"]], "name": str(r["name"])[:MAX_NAME],
                        "at": r.get("at") or 0, **({"own": True} if r.get("own") else {})})
    return out


def _save(store, items: list[dict], name: str = "region_names.json") -> None:
    p = _file(store, name)
    tmp = p.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(items, ensure_ascii=False, indent=1), encoding="utf-8")
    fsio.replace(tmp, p)


def _jaccard(a: set, b: set) -> float:
    return len(a & b) / max(1, len(a | b))


def _held(a: set, b: set) -> float:
    """How much of the smaller group the other holds (0 unless they share two papers, or one of a pair)."""
    shared = len(a & b)
    if not shared or shared < min(2, len(a), len(b)):
        return 0.0
    return shared / max(1, min(len(a), len(b)))


def signature(store) -> tuple:
    """Changes when a region name or any topic changes (the graph payload is cached on it)."""
    from . import topics as T
    own = []
    for name in ("region_names.json", AI_FILE):
        try:
            f = _file(store, name)
            own.append(f.stat().st_mtime_ns if f.exists() else 0)
        except OSError:
            own.append(0)
    own = tuple(own)
    try:
        tops = [(p.name, p.stat().st_mtime_ns) for p in T.topics_dir(store).glob("*.md")]
    except OSError:
        tops = []
    return (own, tuple(sorted(tops)))


def _topics(store) -> list[dict]:
    from . import topics as T
    out = []
    for slug in T._all_slugs(store):
        try:
            t = T._read(store, slug)
        except (KeyError, OSError, UnicodeDecodeError):
            continue
        out.append({"slug": slug, "name": t["name"], "automatic": t["automatic"], "unreadable": t["unreadable"], "members": set(t["members"])})
    return out


def _best(groups: dict[int, set], cands: list[set], measure=_jaccard) -> dict[int, int]:
    """Pair regions with candidates one to one, best overlap first, at least MATCH."""
    pairs = sorted(((measure(m, c), cid, k) for cid, m in groups.items() for k, c in enumerate(cands)),
                   reverse=True)
    used_r, used_c, out = set(), set(), {}
    for s, cid, k in pairs:
        if s < MATCH:
            break
        if cid in used_r or k in used_c:
            continue
        used_r.add(cid)
        used_c.add(k)
        out[cid] = k
    return out


def named_from(n: dict) -> str:
    """The text of a note that an automatic region name is made from (app/server.py _cluster_names)."""
    return f"{n.get('title') or ''} {' '.join(n.get('tags') or [])} {n.get('summary') or ''}"


def name_for_ai(r: dict, texts) -> str:
    """The name of a region (one on the map, a topic or a subsection) as an AI may be told it, `texts` being those of its
    notes that the AI may see (named_from): "" for a name the app made with a word that is in none of them, because then
    it can come from a private note. The words need not stand together: a name can join words of several titles. "" too
    for a topic whose file can't be read: who made its name is in the part that can't be."""
    if r.get("unreadable"):
        return ""
    name = r.get("label") or r.get("name") or ""
    if not r.get("automatic", r.get("name_source") == "auto"):
        return name
    words = lambda s: set(re.findall(r"[^\W_]+", s.lower()))
    return name if words(name) <= words(" ".join(texts)) else ""


def _made_key(name: str) -> str:
    return " ".join(str(name or "").split()).casefold()[:MAX_NAME]


def remember_made(store, names) -> None:
    """Names the app made, and no person: a region called one of them has an automatic name (made_by_app)."""
    with _lock:
        have = fsio.load_json(_file(store, MADE_FILE), list)
        new = [k for k in dict.fromkeys(map(_made_key, names)) if k and k not in set(have)]
        if new:
            p = _file(store, MADE_FILE)
            tmp = p.with_suffix(".json.tmp")
            tmp.write_text(json.dumps((have + new)[-MAX_MADE:], ensure_ascii=False, indent=1), encoding="utf-8")
            fsio.replace(tmp, p)


def remember_made_by_ai(store, names, agent) -> None:
    """The same for names an AI gave, if it may read private items: one that may not has named only what it saw."""
    from . import privacy
    if privacy.local_exception(agent) and privacy.private_ids():
        yours = {_made_key(t["name"]) for t in _topics(store) if not t["automatic"]}  # it named one you have
        remember_made(store, [n for n in names if _made_key(n) not in yours])


def made_by_app(store, name: str) -> bool:
    try:
        return _made_key(name) in fsio.load_json(_file(store, MADE_FILE), list)
    except OSError:  # can't tell: the app's until you say otherwise
        return True


def apply(store, clusters: list[dict], members: dict[int, list[str]], papers: set | None = None) -> list[dict]:
    """New cluster dicts with their names: label (what to show), auto_label, name_source
    ("custom" | "topic" | "ai" | "auto"), whether the app made that name (automatic, see name_for_ai), and topic {slug, name} when a topic has the same papers.
    With `papers` (the ids of the library's papers), `count` is the number of papers drawn in that region: not its
    notes, not a paper shared with another region and drawn there, not a deleted note still listed in the topic."""
    groups = {c["id"]: set(members.get(c["id"], [])) for c in clusters}
    topics = _topics(store)
    slug_at = {t["slug"]: k for k, t in enumerate(topics)}
    # the map says which of its regions are yours: those are named by their topic, nothing else
    by_topic = {c["id"]: slug_at[c["_topic"]] for c in clusters if c.get("_topic") in slug_at}
    linked = set(by_topic)
    with _lock:
        custom = _load(store)
        by_custom = _best({k: v for k, v in groups.items() if k not in linked},
                          [set(r["members"]) for r in custom], _held)
        # your names follow their regions: the stored members become the region's current ones
        moved = False
        for cid, k in by_custom.items():
            now = sorted(groups[cid])
            if now and sorted(custom[k]["members"]) != now:
                custom[k]["members"], moved = now, True
        if moved:
            _save(store, custom)
    if not linked:  # an older map that doesn't say: the topic with the same papers
        by_topic = _best(groups, [t["members"] for t in topics])
        topics = unify(store, groups, custom, by_custom, topics, by_topic)
    ai = _load(store, AI_FILE)
    by_ai = _best({k: v for k, v in groups.items() if k not in linked}, [set(r["members"]) for r in ai])
    out = []
    for c in clusters:
        d = {k: v for k, v in c.items() if k != "_topic"}
        d["auto_label"] = c.get("label") or ""
        t = topics[by_topic[c["id"]]] if c["id"] in by_topic else None
        d["topic"] = {"slug": t["slug"], "name": t["name"]} if t else None
        if papers is not None:  # the number by its name on the map: the papers you see there
            d["count"] = len(groups[c["id"]] & papers)
        if t:
            d["members"] = sorted(t["members"])  # focusing it lights them all up, a shared one drawn elsewhere too
        if t and (c["id"] in linked or not (c["id"] in by_custom and custom[by_custom[c["id"]]].get("own"))):
            d["label"], d["name_source"] = t["name"], "topic"
        elif c["id"] in by_custom:
            d["label"], d["name_source"] = custom[by_custom[c["id"]]]["name"], "custom"
        elif c["id"] in by_ai:
            d["label"], d["name_source"] = ai[by_ai[c["id"]]]["name"], "ai"
        else:
            d["name_source"] = "auto"
        d["automatic"] = t["automatic"] if d["name_source"] == "topic" else d["name_source"] == "auto"
        if d["name_source"] == "topic" and t["unreadable"]:
            d["unreadable"] = t["unreadable"]
        out.append(d)
    remember_made(store, [d["label"] for d in out if d["name_source"] == "auto"])
    return out


def unify(store, groups: dict[int, set], custom: list[dict], by_custom: dict, topics: list[dict], by_topic: dict) -> list[dict]:
    """A region with a name of its own and a topic called something else: the region's name is the one that stays, so
    the topic takes it, once. Left alone ("own") when the topic is only partly the same papers, or another topic has
    that name already; the region then keeps showing its own name."""
    from . import topics as T
    changed, drop = False, []
    for cid, k in by_custom.items():
        if cid not in by_topic:
            continue
        t, c = topics[by_topic[cid]], custom[k]
        if c["name"].casefold() != t["name"].casefold():
            inside = len(t["members"] & groups[cid]) / max(1, len(t["members"]))
            try:
                if inside < 0.8:
                    raise T.TopicError("only partly the same papers")
                T.update_topic(store, t["slug"], name=c["name"])
                print("[research_brain] a region took the name it has on the map")
                t["name"] = c["name"]
            except (T.TopicError, KeyError, OSError):
                if not c.get("own"):
                    c["own"], changed = True, True
                continue
        drop.append(k)
    if drop or changed:
        with _lock:
            gone = [custom[k] for k in drop]
            _save(store, [c for c in custom if c not in gone])
    return topics


def save_ai_names(store, named: list[tuple[list[str], str]]) -> None:
    """Keep the research-area names the AI agent gave regions (never touching yours)."""
    with _lock:
        items = _load(store, AI_FILE)
        for mem, name in named:
            name = " ".join((name or "").split())[:MAX_NAME]
            if not name or not mem:
                continue
            ms = set(mem)
            items = [r for r in items if _jaccard(set(r["members"]), ms) < MATCH]
            items.append({"members": sorted(ms), "name": name, "at": time.time()})
        _save(store, items[-300:], AI_FILE)


class RegionError(ValueError):
    pass


def rename(store, region_members: list[str], name: str, topic_slug: str | None) -> dict:
    """Name a region: its topic, when it has one, else the group of papers the map found."""
    from . import topics as T
    name = " ".join((name or "").split())[:MAX_NAME]
    if not name:
        raise RegionError("Give the region a name")
    mem = set(region_members)
    if not mem:
        raise RegionError("That region is empty")
    with _lock:
        items = [r for r in _load(store) if _held(set(r["members"]), mem) < MATCH]
        if topic_slug:
            try:
                T.update_topic(store, topic_slug, name=name)
            except KeyError:
                raise RegionError("That region no longer exists")
            except T.TopicError as e:
                raise RegionError(str(e))
        else:
            items.append({"members": sorted(mem), "name": name, "at": time.time()})
        _save(store, items)
    return {"name": name, "renamed_topic": bool(topic_slug)}


def reset(store, region_members: list[str]) -> None:
    """Drop a region's own name: it shows its topic's name again, or its automatic one."""
    mem = set(region_members)
    with _lock:
        items = _load(store)
        keep = [r for r in items if _held(set(r["members"]), mem) < MATCH]
        if len(keep) != len(items):
            _save(store, keep)
