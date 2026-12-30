"""Regions, topics, queues, and subsections API routes, mounted by server.py."""
from __future__ import annotations

import datetime as _dt
import re
import shutil
import uuid as _uuid
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from . import applog, placing, regions as regions_mod, scholar, subsections as subsections_mod, topics as topics_mod


class TopicPatch(BaseModel):
    name: str | None = None
    description: str | None = None
    was: str | None = None  # what the window showed for the one it changes


class TopicNotesIn(BaseModel):
    ids: list[str]


class RecIn(BaseModel):
    s2_id: str = ""
    title: str = ""


class SnoozeIn(BaseModel):
    key: str
    days: int = topics_mod.SNOOZE_DAYS


class ParkIn(BaseModel):
    saved_because: str | None = None


class ReorgGroup(BaseModel):
    name: str
    ids: list[str] = []


class ReorgApplyIn(BaseModel):
    groups: list[ReorgGroup]
    ids: list[str] = []
    replace: list[str] = []


class ReorgUndoIn(BaseModel):
    token: str


class RegionNameIn(BaseModel):
    region: int
    name: str = ""
    reset: bool = False


class RegionMoveIn(BaseModel):
    to: str = ""
    out_of: list[str] = []


class MainRegionIn(BaseModel):
    slug: str | None = None


class SubsectionIn(BaseModel):
    name: str = ""
    ids: list[str] = []


def install(app: FastAPI, *, store, index, embedder, graph_data, get_note, with_extras,
            import_meta, topic_call) -> None:
    """Mount topics/reorganize, regions, queue, park, and subsections routes on `app`."""
    def _topics_snapshot() -> tuple[str, Path]:
        token = _dt.datetime.now().strftime("%Y%m%d-%H%M%S") + "-" + _uuid.uuid4().hex[:6]
        dest = Path(store.trash_dir) / f"topics-before-reorganize-{token}"
        dest.mkdir(parents=True, exist_ok=True)
        for f in topics_mod.topics_dir(store).glob("*.md"):
            shutil.copy2(f, dest / f.name)
        return token, dest

    def _set_main_region(nid: str, slug: str | None) -> dict:
        with store.lock:
            n = get_note(nid)
            extra = dict(n.get("_extra") or {})
            if slug:
                extra["main_region"] = slug
            else:
                extra.pop("main_region", None)
            if extra == (n.get("_extra") or {}):
                return n
            n["_extra"] = extra
            return store.save(n, touch=False)

    @app.post("/api/topics/reorganize")
    def api_topics_reorganize(body: ReorgApplyIn):
        """File the papers as planned: out of the replaced topics, into the groups (a group named like a topic you
        have joins it). Replaced topics left empty go to the trash. Every topic file is put aside first (undo)."""
        by_id = index()["by_id"]
        known = {t["slug"]: t for t in topics_mod.list_topics(store)}
        pool = {i for i in body.ids if i in by_id and by_id[i]["type"] == "paper"}
        groups: dict[str, tuple[str, list[str]]] = {}
        for g in body.groups:
            name = " ".join(g.name.split())[:120]
            mem = [i for i in g.ids if i in by_id and by_id[i]["type"] == "paper"]
            if not name:
                continue
            key = name.casefold()
            prev = groups.get(key, (name, []))
            groups[key] = (prev[0], prev[1] + [m for m in mem if m not in prev[1]])
            pool.update(mem)
        if not groups:
            raise HTTPException(400, "There are no regions to make.")
        with topics_mod._lock:
            token, _ = _topics_snapshot()
            replace = [s for s in dict.fromkeys(body.replace) if s in known]
            for s in replace:
                topics_mod.remove_notes(store, s, pool)
            existing = {t["name"].casefold(): t for t in topics_mod.list_topics(store)}
            out, used = [], set()
            for key, (name, mem) in groups.items():
                t = existing.get(key)
                try:
                    if t:
                        topics_mod.add_notes(store, t["slug"], mem)
                        out.append({"name": t["name"], "slug": t["slug"], "count": len(mem), "new": False})
                        used.add(t["slug"])
                    else:
                        made = topics_mod.create_topic(store, name, members=mem)
                        out.append({"name": made["name"], "slug": made["slug"], "count": len(mem), "new": True})
                except topics_mod.TopicError as e:
                    print(f"[research_brain] couldn't file {len(mem)} papers under a region: {applog.why(e)}")
            deleted = []
            for s in replace:
                if s in used:
                    continue
                try:
                    if not [m for m in topics_mod.get_topic(store, s)["members"] if m in by_id]:
                        topics_mod.delete_topic(store, s)
                        deleted.append(known[s]["name"])
                except (KeyError, topics_mod.TopicError):
                    continue
        return {"topics": out, "deleted": deleted, "moved": len(pool), "undo": token}

    @app.post("/api/topics/reorganize/undo")
    def api_topics_reorganize_undo(body: ReorgUndoIn):
        """Put every topic back the way it was before that reorganizing (topics made since then go too)."""
        if not re.fullmatch(r"[0-9-]+-[0-9a-f]{6}", body.token or ""):
            raise HTTPException(400, "That can't be undone.")
        src = Path(store.trash_dir) / f"topics-before-reorganize-{body.token}"
        if not src.is_dir():
            raise HTTPException(404, "That can't be undone any more.")
        with topics_mod._lock:
            d = topics_mod.topics_dir(store)
            _topics_snapshot()
            for f in d.glob("*.md"):
                f.unlink()
            for f in src.glob("*.md"):
                shutil.copy2(f, d / f.name)
        return {"ok": True, "topics": len(list(d.glob("*.md")))}

    @app.get("/api/topics/suggest")
    def api_topic_suggest():
        g = graph_data()
        members: dict[int, list[str]] = {}
        for n in g["nodes"]:
            if n["type"] != "fragment" and n["cluster"] >= 0:
                members.setdefault(n["cluster"], []).append(n["id"])
        regions = [{"id": c["id"], "label": c["label"], "members": members.get(c["id"], [])} for c in g["clusters"]
                   if not c.get("topic")]
        return topics_mod.suggest_from_regions(store, regions)

    @app.post("/api/regions/name")
    def api_region_name(body: RegionNameIn):
        g = graph_data()
        c = next((c for c in g["clusters"] if c["id"] == body.region), None)
        if c is None:
            raise HTTPException(404, "That region changed. Try again.")
        members = [n["id"] for n in g["nodes"] if n["type"] != "fragment" and n["cluster"] == body.region]
        if body.reset:
            regions_mod.reset(store, members)
            return {"ok": True}
        topic = (c.get("topic") or {}).get("slug")
        if not topic and body.name:
            name = " ".join(body.name.split())[:regions_mod.MAX_NAME]
            papers = list(members)
            try:
                # kept under the name the map gave it, it is still the app's name; another one you wrote
                kept = c.get("automatic") and name.casefold() == " ".join(c["label"].split()).casefold()
                t = topics_mod.create_topic(store, name, members=papers, automatic=bool(kept))
            except topics_mod.TopicError:
                same = next((t for t in topics_mod.list_topics(store, {}) if t["name"].casefold() == name.casefold()), None)
                if same is None:
                    raise HTTPException(400, "Give the region a name")
                topics_mod.add_notes(store, same["slug"], papers)
                t = same
            regions_mod.reset(store, members)
            return {"name": t["name"], "renamed_topic": True, "slug": t["slug"], "kept": True}
        try:
            return regions_mod.rename(store, members, body.name, topic)
        except regions_mod.RegionError as e:
            raise HTTPException(400, str(e))

    @app.get("/api/topics/{slug}")
    def api_topic(slug: str):
        return topic_call(topics_mod.topic_detail, store, slug)

    @app.patch("/api/topics/{slug}")
    def api_topic_patch(slug: str, body: TopicPatch):
        if body.was is not None:  # changed in another window since: shown there, and not saved over
            now = topic_call(topics_mod.get_topic, store, slug)
            field, new = ("name", body.name) if body.name is not None else ("description", body.description or "")
            if now[field] not in (body.was, " ".join(new.split())):
                return JSONResponse({"now": now[field], "detail": f"This region's {field} was changed somewhere else to "
                                     f"“{now[field]}”. Yours is still in the box and not saved: press Enter in it to save yours."}, status_code=409)
        topic_call(topics_mod.update_topic, store, slug, body.name, body.description)
        return topic_call(topics_mod.topic_detail, store, slug)

    @app.delete("/api/topics/{slug}")
    def api_topic_delete(slug: str):
        topic_call(topics_mod.delete_topic, store, slug)
        return {"ok": True}

    @app.post("/api/topics/{slug}/notes")
    def api_topic_add(slug: str, body: TopicNotesIn):
        topic_call(topics_mod.add_notes, store, slug, body.ids)
        return topic_call(topics_mod.topic_detail, store, slug)

    @app.delete("/api/topics/{slug}/notes/{nid}")
    def api_topic_remove(slug: str, nid: str):
        topic_call(topics_mod.remove_note, store, slug, nid)
        return topic_call(topics_mod.topic_detail, store, slug)

    @app.post("/api/notes/{nid}/region")
    def api_note_move_region(nid: str, body: RegionMoveIn):
        get_note(nid)
        to = (body.to or "").strip()
        if to:
            topic_call(topics_mod.add_notes, store, to, [nid])
        for slug in dict.fromkeys(x for x in body.out_of if x and x != to):
            topic_call(topics_mod.remove_note, store, slug, nid)
        if to:
            try:
                here = set(topics_mod.get_topic(store, to)["members"])
            except KeyError:
                here = set()
            for s in subsections_mod.load(store):
                others = [m for m in s["members"] if m != nid]
                if nid in s["members"] and sum(m in here for m in others) * 2 <= len(others):
                    subsections_mod.remove(store, s["id"], [nid])
        left = topics_mod.topics_for(store, nid)
        main = (get_note(nid).get("_extra") or {}).get("main_region")
        if to and len(left) > 1:
            _set_main_region(nid, to)
        elif main and (len(left) <= 1 or main not in {t["slug"] for t in left}):
            _set_main_region(nid, None)
        return {"id": nid, "topics": left, "main_region": (get_note(nid).get("_extra") or {}).get("main_region") or None}

    @app.get("/api/notes/{nid}/regions")
    def api_note_regions(nid: str):
        n = get_note(nid)
        return {"id": nid, "topics": topics_mod.topics_for(store, nid),
                "main_region": (n.get("_extra") or {}).get("main_region") or None}

    @app.put("/api/notes/{nid}/main-region")
    def api_note_main_region(nid: str, body: MainRegionIn):
        slug = (body.slug or "").strip() or None
        if slug and slug not in {t["slug"] for t in topics_mod.topics_for(store, nid)}:
            raise HTTPException(400, "It isn't in that region: put it there first")
        n = _set_main_region(nid, slug)
        return {"id": nid, "main_region": (n.get("_extra") or {}).get("main_region") or None}

    @app.post("/api/regions/place-new")
    def api_regions_place_new():
        full = []
        for t in topics_mod.list_topics(store):
            try:
                full.append({**t, "members": topics_mod.get_topic(store, t["slug"])["members"]})
            except (KeyError, OSError, topics_mod.TopicError):
                continue
        return placing.place_new(store, index(), full, lambda slug, ids: topics_mod.add_notes(store, slug, ids))

    @app.get("/api/topics/{slug}/queue")
    def api_topic_queue(slug: str, offset: int = 0, limit: int = topics_mod.PAGE):
        return topic_call(topics_mod.queue, store, index(), embedder, slug, idx_fn=index, offset=offset,
                          limit=min(limit, topics_mod.PAGE))

    @app.post("/api/topics/{slug}/queue/refresh")
    def api_topic_queue_refresh(slug: str, wait: bool = False):
        topic_call(topics_mod.get_topic, store, slug)
        if wait:
            topics_mod.wait_refresh(slug)
            topic_call(topics_mod.refresh_recs, store, index, embedder, slug)
        else:
            topics_mod.kick_refresh(store, index, embedder, slug)
        return topic_call(topics_mod.queue, store, index(), embedder, slug, idx_fn=index, auto=False)

    @app.post("/api/topics/{slug}/queue/accept", status_code=201)
    def api_topic_queue_accept(slug: str, body: RecIn):
        topic_call(topics_mod.get_topic, store, slug)
        if not body.s2_id:
            raise HTTPException(400, "Say which recommendation to add (s2_id)")
        meta = None
        try:
            meta = scholar.s2_paper(body.s2_id)
        except scholar.ScholarError as e:
            cached = topics_mod.find_rec(store, slug, body.s2_id)
            if not cached:
                raise HTTPException(503, str(e))
            meta = {k: cached.get(k) for k in ("s2_id", "title", "year", "authors", "abstract", "doi", "arxiv",
                                                "venue", "url")}
        if not meta:
            raise HTTPException(404, "Paper not found on Semantic Scholar")
        out = import_meta(meta)
        if not out.get("duplicate") or not out.get("status"):
            store.set_fields(out["id"], status="to-read")
        topic_call(topics_mod.add_notes, store, slug, [out["id"]])
        return with_extras(store.get(out["id"]))

    @app.post("/api/topics/{slug}/queue/dismiss")
    def api_topic_queue_dismiss(slug: str, body: RecIn):
        title = body.title
        if body.s2_id and not title:
            title = (topics_mod.find_rec(store, slug, body.s2_id) or {}).get("title", "")
        topic_call(topics_mod.dismiss, store, slug, body.s2_id, title)
        return {"ok": True}

    @app.post("/api/topics/{slug}/queue/snooze")
    def api_topic_queue_snooze(slug: str, body: SnoozeIn):
        t = topic_call(topics_mod.snooze, store, slug, body.key, body.days)
        return {"ok": True, "until": t["snoozed"].get(body.key)}

    @app.get("/api/queue")
    def api_queue(offset: int = 0, limit: int = topics_mod.PAGE):
        return topics_mod.global_queue(store, index(), embedder, idx_fn=index, offset=offset,
                                       limit=min(limit, topics_mod.PAGE))

    @app.post("/api/notes/{nid}/park")
    def api_park(nid: str, body: ParkIn | None = None):
        n = get_note(nid)
        if n["type"] == "fragment":
            raise HTTPException(400, "Park the paper itself, not a fragment")
        fields = {"status": "later"}
        if body is not None and body.saved_because is not None:
            fields["saved_because"] = body.saved_because
        return with_extras(store.update(nid, fields))

    # ---- subsections (subsections.py), by hand
    @app.get("/api/subsections")
    def api_subsections():
        return subsections_mod.load(store)

    @app.post("/api/subsections")
    def api_subsection_create(body: SubsectionIn):
        try:
            return subsections_mod.create(store, body.name, body.ids)
        except subsections_mod.SubsectionError as e:
            raise HTTPException(400, str(e))

    @app.patch("/api/subsections/{sid}")
    def api_subsection_rename(sid: str, body: SubsectionIn):
        try:
            return subsections_mod.rename(store, sid, body.name)
        except KeyError:
            raise HTTPException(404, "That subsection no longer exists")
        except subsections_mod.SubsectionError as e:
            raise HTTPException(400, str(e))

    @app.delete("/api/subsections/{sid}")
    def api_subsection_delete(sid: str):
        try:
            subsections_mod.delete(store, sid)
        except KeyError:
            raise HTTPException(404, "That subsection no longer exists")
        return {"ok": True}

    @app.post("/api/subsections/{sid}/notes")
    def api_subsection_add(sid: str, body: SubsectionIn):
        try:
            return subsections_mod.add(store, sid, body.ids)
        except KeyError:
            raise HTTPException(404, "That subsection no longer exists")

    @app.post("/api/subsections/{sid}/remove")
    def api_subsection_remove(sid: str, body: SubsectionIn):
        try:
            return subsections_mod.remove(store, sid, body.ids)
        except KeyError:
            raise HTTPException(404, "That subsection no longer exists")
