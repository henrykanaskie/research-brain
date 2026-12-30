"""Browser extension web annotations (/api/fragments*) and PDF-by-URL import (/api/import/url), mounted by server.py."""
from __future__ import annotations

import json
import re
import shutil
from pathlib import Path
from urllib.parse import unquote, urlsplit

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

from . import cloudfetch, metadata, netgate, paperlink, pdfmerge, privacy, safety_api, scholar, unfinished, urlfetch, versions
from .acquire import sha256_file
from .pdftext import extract, guess_title, why_unreadable
from .review import Review

FRAG_COLORS = ("", "yellow", "green", "blue", "purple")  # "" = the default red
FRAGMENT_NOTE_MAX = 20000  # characters of a highlight's note


class ImportUrlIn(BaseModel):
    url: str


class FragmentEditIn(BaseModel):
    body: str | None = None    # the note on the highlight ("" removes it)
    color: str | None = None   # one of FRAG_COLORS
    was: str | None = None     # the note as it was when this edit of it began
    library: str | None = None  # the one the window opened (app/safety_api.py own_library)


class FragmentRestoreIn(BaseModel):
    token: str


def _page_key(url: str) -> str:
    u = unquote((url or "").strip()).split("#", 1)[0]
    return u.rstrip("/")


def _citation(n: dict) -> str:
    """A plain author-year citation: 'Vaswani, A., & Shazeer, N. (2017). Title. Venue. https://doi.org/...'"""
    def short(name: str) -> str:
        parts = name.replace(",", " ").split()
        if len(parts) < 2:
            return name.strip()
        return f"{parts[-1]}, " + " ".join(p[0] + "." for p in parts[:-1] if p)
    authors = [short(a) for a in (n.get("authors") or []) if a.strip()]
    if len(authors) > 3:
        who = f"{authors[0]}, et al."
    elif len(authors) > 1:
        who = ", ".join(authors[:-1]) + ", & " + authors[-1]
    else:
        who = authors[0] if authors else ""
    out = [x for x in (who, f"({n['year']})." if n.get("year") else "", (n.get("title") or "").rstrip(".") + ".") if x]
    if n.get("venue"):
        out.append(n["venue"].rstrip(".") + ".")
    if n.get("doi"):
        out.append(f"https://doi.org/{n['doi']}")
    elif n.get("arxiv"):
        out.append(f"arXiv:{n['arxiv']}")
    elif n.get("url"):
        out.append(n["url"])
    return " ".join(out)


def _paper_ref(n: dict) -> dict:
    ref = {k: n.get(k) for k in ("id", "type", "title", "authors", "year", "venue", "doi", "arxiv", "url", "has_pdf",
                                 "source")}
    ref["citation"] = _citation(n)
    return ref


def _frag_color(f: dict) -> str:
    c = str((f.get("_extra") or {}).get("color") or "")
    return c if c in FRAG_COLORS else ""


def urlsplit_path(u: str) -> str:
    try:
        return unquote(urlsplit(u).path) or ""
    except ValueError:
        return ""


def install(app: FastAPI, *, store, get_note, with_extras, match_url, engagement, eng_lock, eng_rev,
            fragments_changed, add_by_link_or_query, same_file, store_pdf, pdf_ids, same_title,
            resolve_meta, new_paper) -> tuple:
    """Mount /api/fragments* and /api/import/url routes on `app`; returns the two the server also calls itself."""
    def _fragment(fid: str) -> dict:
        f = get_note(fid)
        if f["type"] != "fragment":
            raise HTTPException(400, "That isn't a highlight")
        return f

    def _viewer_out(nid: str, **flags) -> dict:
        out = with_extras(store.get(nid))
        out["viewer"] = f"/viewer/{nid}"
        out.update({k: v for k, v in flags.items() if v})
        return out

    @app.get("/api/fragments")
    def api_page_fragments(url: str = ""):
        key = _page_key(url)
        if not key:
            raise HTTPException(400, "Pass the page url")
        frags = [n for n in store.all() if n["type"] == "fragment" and n.get("url") and _page_key(n["url"]) == key]
        def _order(n):  # created has 1 s resolution; the file's mtime breaks ties between quick highlights
            try:
                return (n["created"], store.note_path(n["id"]).stat().st_mtime_ns)
            except OSError:
                return (n["created"], 0)
        frags.sort(key=_order)
        papers = {}
        for f in frags:
            if f["parent"] and f["parent"] not in papers and store.exists(f["parent"]):
                papers[f["parent"]] = _paper_ref(store.get(f["parent"]))
        m = match_url(key) or (match_url(url) if key != url else None)
        paper = _paper_ref(m) if m else None
        if paper:
            papers.setdefault(paper["id"], paper)
        return {"url": url, "paper": paper, "papers": papers,
                "fragments": [{**{k: f.get(k) for k in ("id", "title", "quote", "body", "locator", "page", "parent",
                                                       "selector", "created")}, "color": _frag_color(f)} for f in frags]}

    @app.patch("/api/fragments/{fid}")
    def api_edit_fragment(fid: str, body: FragmentEditIn):
        """Change a highlight's note or colour (the browser extension's card, the PDF viewer's sidebar). A note that was
        changed somewhere else since `was` is kept under Versions, and the answer says "replaced"."""
        safety_api.own_library({"library": body.library}, typed=body.body is not None)
        with store.lock:
            f = _fragment(fid)
            if body.color is not None:
                if body.color not in FRAG_COLORS:
                    raise HTTPException(400, f"color must be one of: {', '.join(c or 'red' for c in FRAG_COLORS)}")
                extra = dict(f.get("_extra") or {})
                if body.color:
                    extra["color"] = body.color
                else:
                    extra.pop("color", None)
                f["_extra"] = extra
                f = store.save(f)
            cut = replaced = False
            if body.body is not None:
                text = body.body.strip()
                cut = len(text) > FRAGMENT_NOTE_MAX
                now = f["body"].strip()
                replaced = body.was is not None and now not in ("", body.was.strip(), text)
                if replaced:
                    versions.keep_current(store, fid, "replaced")
                f = store.update(fid, {"body": text[:FRAGMENT_NOTE_MAX]})
        out = with_extras(f)
        res = {k: out.get(k) for k in ("id", "title", "quote", "body", "locator", "page", "parent", "selector", "color")}
        fragments_changed(res["parent"], fid)
        if replaced:
            res["replaced"] = True
        if cut:
            res["truncated"] = FRAGMENT_NOTE_MAX
        return res

    @app.delete("/api/fragments/{fid}")
    def api_delete_fragment(fid: str):
        """Delete a highlight: its file goes to the library's trash, as any deleted note. Returns a token that
        POST /api/fragments/restore uses to put the very same file back (Undo), with its id, links and properties."""
        privacy.private_ids()  # as in api_delete_note
        with store.lock:
            f = _fragment(fid)
            linked = [x for x in f["links"] if store.exists(x)]
            schedules = Review(store).schedules([fid])
            with unfinished.doing(store, "delete", nid=fid, title=f["title"], kids=[], pdf="") as job:
                dest = store.delete(fid, {"id": fid, "links": linked, "review": schedules}, job)
        fragments_changed(f["parent"], fid)
        with eng_lock:
            data = engagement()
            if fid in data:
                store.save_json("engagement.json", {k: v for k, v in data.items() if k != fid})
                eng_rev[0] += 1
        return {"deleted": fid, **({"restore": {"token": dest.name}} if (dest / "restore.json").is_file() else {})}

    @app.post("/api/fragments/restore", status_code=201)
    def api_restore_fragment(body: FragmentRestoreIn):
        """Undo a deleted highlight: its file comes back from the trash unchanged (same id, private flag, tags,
        created time, colour, note), and the notes it was linked with get the link back."""
        tok = body.token or ""
        again = unfinished.begun(store, "restore", token=tok)
        with unfinished.doing(store, "restore", token=tok) as job:
            return restore_fragment(tok, job, again)

    def restore_fragment(tok: str, job, again: bool = False) -> dict:
        """again: it was cut short, so the highlight itself may be back already (app/unfinished.py)."""
        if not re.fullmatch(r"[A-Za-z0-9._-]+", tok) or tok in (".", ".."):
            raise HTTPException(400, "Unknown undo token")
        with store.lock:
            d = store.trash_dir / tok
            meta_file = d / "restore.json"
            if not d.is_dir() or not meta_file.is_file():
                raise HTTPException(404, "That highlight is no longer in the trash")
            info = json.loads(meta_file.read_text(encoding="utf-8"))
            fid = str(info.get("id") or "")
            src = d / f"{fid}.md"
            if not fid or not src.is_file():
                raise HTTPException(404, "That highlight is no longer in the trash")
            if store.exists(fid) and not again:
                raise HTTPException(409, "A note with that id exists again")
            note = store._parse(fid, src.read_text(encoding="utf-8"))
            if note["type"] != "fragment" or not store.exists(note["parent"]):
                raise HTTPException(409, "Its paper or note was deleted too")
            if not store.exists(fid):
                store.save(note, touch=False)
            job.half = True
            for other in info.get("links") or []:
                if store.exists(other):
                    o = store.get(other)
                    if not o.get("_yaml_error") and fid not in o["links"]:
                        o["links"].append(fid)
                        store.save(o)
            Review(store).give_back(info.get("review"))
            shutil.rmtree(d, ignore_errors=True)
        fragments_changed(note["parent"], fid)
        out = with_extras(store.get(fid))
        return {k: out.get(k) for k in ("id", "title", "quote", "body", "locator", "page", "parent", "selector", "color")}

    @app.post("/api/import/url", status_code=201)
    def api_import_url(body: ImportUrlIn):
        url = (body.url or "").strip()
        if not netgate.allowed():  # first: check_url looks the host name up, which is a request too
            raise HTTPException(503, netgate.MESSAGE)
        try:
            urlfetch.check_url(url)
        except urlfetch.FetchError as e:
            raise HTTPException(e.status, str(e))
        have = match_url(url)
        if have and have["has_pdf"]:
            return _viewer_out(have["id"], existing=True, duplicate=True)
        try:
            tmp, final_url = urlfetch.download_pdf(cloudfetch.anonymous_url(url) or url)
        except urlfetch.FetchError as e:
            if cloudfetch.is_cloud(url):
                raise HTTPException(422, "OneDrive only gives this file to someone signed in. Drop it on research "
                                         "brain's own window (it signs you in to OneDrive once), or Download it in "
                                         "OneDrive and drop the PDF here.")
            if e.status in (401, 402, 403, 415, 502) or paperlink.is_paper_link(url):
                try:
                    return add_by_link_or_query(url)
                except HTTPException as e2:
                    if e2.status_code != 404 or not paperlink.is_paper_link(url):
                        raise HTTPException(e.status, str(e))
                    raise
            raise HTTPException(e.status, str(e))
        same = same_file(tmp)
        if same:
            shutil.rmtree(tmp.parent, ignore_errors=True)
            return _viewer_out(same, existing=True, duplicate=True)
        info: dict = {}
        try:
            text, meta_title = extract(tmp, info=info)
        except Exception as e:
            why = why_unreadable(tmp, e)
            shutil.rmtree(tmp.parent, ignore_errors=True)
            raise HTTPException(400, f"Couldn't read that PDF: {why}")
        have = have or pdfmerge.lost_pdf(store, sha256_file(tmp), text)
        if have:
            store_pdf(have["id"], tmp, text)
            return _viewer_out(have["id"], duplicate=True)
        ids = pdf_ids(text, info)
        kind, value = scholar.parse_identifier(unquote(url))
        if kind == "arxiv" and "arxiv.org" in url:
            ids["arxiv"] = value
        elif kind == "doi" and not ids["doi"]:
            ids["doi"] = value
        stem = Path(urlsplit_path(final_url)).stem.replace("_", " ")
        guess = meta_title or guess_title(text) or stem or "Untitled paper"
        meta = None
        try:
            if ids["arxiv"]:
                meta = scholar.lookup(f"arXiv:{ids['arxiv']}")
            if not meta and ids["doi"]:
                meta = scholar.lookup(ids["doi"])
            if not meta and guess:
                cand = scholar.lookup(guess)
                if cand and same_title(cand["title"], guess):
                    meta = cand
        except scholar.ScholarError:
            meta = None
        meta = dict(meta or {})
        meta.setdefault("arxiv", ids["arxiv"])
        meta.setdefault("doi", ids["doi"])
        if not meta.get("url"):
            meta["url"] = url
        if not meta.get("title"):
            meta["title"] = guess
        dup = store.find_duplicate(meta.get("doi", ""), meta.get("arxiv", ""), meta.get("s2_id", ""))
        if dup:
            if not dup["has_pdf"]:
                store_pdf(dup["id"], tmp, text)
            else:
                shutil.rmtree(tmp.parent, ignore_errors=True)
            resolve_meta(dup["id"], meta)
            return _viewer_out(dup["id"], duplicate=True)
        note = new_paper(meta, tmp, text, meta_hint={"url": url}, wait=metadata.WAIT_ON_IMPORT)
        return _viewer_out(note["id"])

    return restore_fragment, api_import_url
