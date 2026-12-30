"""Reference Explorer: missing foundations, in-paper citation context, and multi-hop lineage.

Three endpoints mounted by server.py via `install(...)`:
  - GET  /api/references/foundations          external papers most cited across a region or the whole library
  - GET  /api/references/lineage              backward references & forward citations for any library or external paper
  - POST /api/notes/{nid}/citation-context    exact sentences & pages in a paper's PDF where a reference was cited
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import re
import threading
import time
from typing import Callable

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

from . import chunks, fsio, openalex, scholar, topics

CACHE_FILE = "ref-explorer-cache.json"
CACHE_TTL = 7 * 86400  # 7 days: reference lists of published papers rarely change
MAX_CACHE_ENTRIES = 600
MAX_SCAN_PAPERS = 60

_CACHE_LOCK = threading.Lock()
_SENT_SPLIT = re.compile(r"(?<=[.!?])[\"')\]]?\s+(?=[A-Z0-9(\[])")
_REF_HEADING = re.compile(r"(?im)^[^\S\n]*(?:\d+\.?\s*)?(?:references|bibliography|works\s+cited|literature\s+cited)\s*$")
_NUM_ENTRY = re.compile(r"(?m)^[^\S\n]*(?:\[(\d{1,3})\]|(\d{1,3})\.)\s+(.+?)(?=\n[^\S\n]*(?:\[\d{1,3}\]|\d{1,3}\.)\s+|\Z)", re.S)
_BRACKET_CITE = re.compile(r"\[(\d{1,3}(?:\s*[-–—,]\s*\d{1,3})*)\]")
_NORM_RE = re.compile(r"[^a-z0-9]+")


class CitationContextIn(BaseModel):
    authors: list[str] = []
    year: int | str | None = None
    title: str = ""
    doi: str = ""
    max_hits: int = 6


# ------------------------------------------------------------------ pure helpers
def _norm_title(t: str) -> str:
    return _NORM_RE.sub(" ", (t or "").lower()).strip()


def _surname(author: str) -> str:
    s = (author or "").strip()
    if not s:
        return ""
    if "," in s:
        return s.split(",", 1)[0].strip()
    parts = s.split()
    return parts[-1].strip(".,") if parts else ""


def _ref_key(p: dict) -> str:
    doi = (p.get("doi") or "").strip().lower()
    if doi:
        return "doi:" + doi
    arx = (p.get("arxiv") or "").strip().lower()
    if arx:
        return "arxiv:" + arx
    oa = (p.get("openalex") or "").strip()
    if oa:
        return "oa:" + oa
    s2 = (p.get("s2_id") or "").strip()
    if s2:
        return "s2:" + s2
    nt = _norm_title(p.get("title") or "")
    return ("t:" + nt[:120]) if nt else ""


def _library_index(lib: list[dict]) -> tuple[dict, dict, dict, dict]:
    by_s2, by_doi, by_arx, by_title = {}, {}, {}, {}
    for x in lib:
        if x.get("type") == "fragment":
            continue
        nid = x["id"]
        if x.get("s2_id"):
            by_s2[x["s2_id"]] = nid
        if x.get("doi"):
            by_doi[x["doi"].strip().lower()] = nid
        if x.get("arxiv"):
            by_arx[x["arxiv"].strip().lower()] = nid
        nt = _norm_title(x.get("title") or "")
        if len(nt) >= 12:
            by_title[nt] = nid
    return by_s2, by_doi, by_arx, by_title


def _match_library(c: dict, idx: tuple[dict, dict, dict, dict]) -> str | None:
    by_s2, by_doi, by_arx, by_title = idx
    return (
        by_s2.get(c.get("s2_id") or "")
        or by_doi.get((c.get("doi") or "").strip().lower())
        or by_arx.get((c.get("arxiv") or "").strip().lower())
        or by_title.get(_norm_title(c.get("title") or ""))
    )


def _expand_bracket(spec: str) -> set[int]:
    out: set[int] = set()
    for part in spec.split(","):
        part = part.strip()
        m = re.match(r"^(\d{1,3})\s*[-–—]\s*(\d{1,3})$", part)
        if m:
            a, b = int(m.group(1)), int(m.group(2))
            if 0 < a <= b and b - a <= 40:
                out.update(range(a, b + 1))
        elif part.isdigit():
            out.add(int(part))
    return out


def _find_bib_number(bib_text: str, surname: str, year: str, title: str) -> int | None:
    if not bib_text:
        return None
    low_sur = surname.lower()
    title_words = [w for w in _norm_title(title).split() if len(w) >= 5][:5]
    best_num, best_score = None, 0
    for m in _NUM_ENTRY.finditer(bib_text):
        num = int(m.group(1) or m.group(2))
        entry = (m.group(3) or "").lower()
        score = 0
        if low_sur and re.search(r"\b" + re.escape(low_sur) + r"\b", entry):
            score += 3
        if year and re.search(r"\b" + re.escape(year) + r"\b", entry):
            score += 2
        if title_words:
            hits = sum(1 for w in title_words if w in entry)
            score += hits * 2
        if score > best_score and score >= 4:
            best_score, best_num = score, num
    return best_num


def _clip_snippet(text: str, start: int, end: int, limit: int = 340) -> str:
    clean = re.sub(r"\s+", " ", text).strip()
    if not clean:
        return ""
    sents = _SENT_SPLIT.split(text)
    pos = 0
    for idx, s in enumerate(sents):
        slen = len(s)
        if pos <= start <= pos + slen + 2:
            lo = max(0, idx - 1) if len(s.strip()) < 65 else idx
            hi = min(len(sents), idx + 2) if len(s.strip()) < 90 else idx + 1
            snip = re.sub(r"\s+", " ", " ".join(sents[lo:hi])).strip()
            if len(snip) > limit:
                snip = snip[: limit - 1].rsplit(" ", 1)[0] + "…"
            return snip
        pos += slen + 1
    lo = max(0, start - 140)
    hi = min(len(text), end + 180)
    snip = re.sub(r"\s+", " ", text[lo:hi]).strip()
    return ("…" if lo > 0 else "") + snip + ("…" if hi < len(text) else "")


def citation_context(
    fulltext: str,
    *,
    authors: list[str] | None = None,
    year: int | str | None = None,
    title: str = "",
    doi: str = "",
    max_hits: int = 6,
) -> list[dict]:
    """Find the exact page(s) and surrounding sentence(s) in `fulltext` where a reference is cited."""
    if not fulltext or not fulltext.strip():
        return []
    pages = chunks.split_pages(fulltext)
    if not pages:
        return []

    # Separate body pages from the References / Bibliography section.
    bib_start_idx = len(pages)
    bib_chunks: list[str] = []
    for i, (_pnum, ptxt) in enumerate(pages):
        m = _REF_HEADING.search(ptxt)
        if m and (len(pages) == 1 or i >= len(pages) // 3):
            bib_start_idx = i
            bib_chunks.append(ptxt[m.start():])
            bib_chunks.extend(t for _, t in pages[i + 1:])
            break
    if not bib_chunks and len(pages) >= 2:
        for i in range(max(1, int(len(pages) * 0.65)), len(pages)):
            if chunks._is_references(pages[i][1]):
                bib_start_idx = i
                bib_chunks = [t for _, t in pages[i:]]
                break

    body_pages: list[tuple[int, str]] = []
    for i, (pnum, ptxt) in enumerate(pages):
        p = pnum or (i + 1)
        if i < bib_start_idx:
            body_pages.append((p, ptxt))
        elif i == bib_start_idx:
            m = _REF_HEADING.search(ptxt)
            if m and m.start() > 40:
                body_pages.append((p, ptxt[: m.start()]))

    surname = _surname((authors or [""])[0])
    yr = str(year).strip() if year else ""
    bib_num = _find_bib_number("\n".join(bib_chunks), surname, yr, title)

    hits: list[dict] = []
    seen_snips: set[str] = set()

    def add_hit(page: int, text: str, start: int, end: int, match_kind: str) -> None:
        if len(hits) >= max_hits:
            return
        snip = _clip_snippet(text, start, end)
        key = snip[:80].lower()
        if snip and key not in seen_snips:
            seen_snips.add(key)
            hits.append({"page": page, "snippet": snip, "match": match_kind})

    # 1. Author-year pattern (e.g. "Hamilton et al. (2019)", "(Hamilton & Lee, 2019)")
    if surname and yr:
        ay_re = re.compile(
            r"\b" + re.escape(surname) + r"(?:\s+(?:et\s+al\.?|and\s+[A-Z][A-Za-z\-]+|&\s*[A-Z][A-Za-z\-]+))?"
            r"[\s,(\[]+(?:19|20)?\d{0,0}" + re.escape(yr) + r"[a-z]?\b",
            re.I,
        )
        for p, ptxt in body_pages:
            for m in ay_re.finditer(ptxt):
                add_hit(p, ptxt, m.start(), m.end(), "author-year")

    # 2. Numbered bibliography citation (e.g. "[14]", "[12, 14]", "[12-16]")
    if bib_num is not None and len(hits) < max_hits:
        for p, ptxt in body_pages:
            for m in _BRACKET_CITE.finditer(ptxt):
                if bib_num in _expand_bracket(m.group(1)):
                    add_hit(p, ptxt, m.start(), m.end(), "numbered")

    # 3. Author surname alone if distinctive (>= 5 chars) and still nothing found
    if not hits and len(surname) >= 5:
        sur_re = re.compile(r"\b" + re.escape(surname) + r"\b")
        for p, ptxt in body_pages:
            for m in sur_re.finditer(ptxt):
                add_hit(p, ptxt, m.start(), m.end(), "author")
                break

    # 4. DOI or distinctive title phrase fallback
    if not hits and doi:
        doi_re = re.compile(re.escape(doi.strip()), re.I)
        for p, ptxt in body_pages:
            m = doi_re.search(ptxt)
            if m:
                add_hit(p, ptxt, m.start(), m.end(), "doi")

    return hits[:max_hits]


# ------------------------------------------------------------------ disk cache + lookup
def _cache_path(store) -> Path:
    return Path(store.root) / "state" / CACHE_FILE


def _load_cache(store) -> dict:
    with _CACHE_LOCK:
        p = _cache_path(store)
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
            return d if isinstance(d, dict) else {}
        except (OSError, ValueError):
            return {}


def _save_cache(store, data: dict) -> None:
    with _CACHE_LOCK:
        while len(data) > MAX_CACHE_ENTRIES:
            data.pop(next(iter(data)))
        try:
            p = _cache_path(store)
            p.parent.mkdir(parents=True, exist_ok=True)
            tmp = p.with_suffix(".json.tmp")
            tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
            fsio.replace(tmp, p)
        except OSError:
            pass


def _default_fetch(*, doi: str = "", arxiv: str = "", s2_id: str = "", openalex_id: str = "") -> dict:
    """Fetch {references, citations, source} preferring OpenAlex (fast/generous), falling back to Semantic Scholar."""
    err_oa = None
    if openalex_id or doi or arxiv:
        try:
            res = openalex.discover(doi=doi, arxiv=arxiv, openalex=openalex_id)
            if any(res.get(k) for k in ("references", "citations")):
                return {"references": res.get("references") or [], "citations": res.get("citations") or [], "source": "openalex"}
        except openalex.OpenAlexError as e:
            err_oa = e
    key = s2_id or (f"DOI:{doi}" if doi else f"ARXIV:{arxiv}" if arxiv else "")
    if key:
        try:
            res = scholar.discover(key, recommend=False)
            return {"references": res.get("references") or [], "citations": res.get("citations") or [], "source": "s2"}
        except scholar.ScholarError as e:
            if err_oa:
                raise RuntimeError(f"{err_oa} Semantic Scholar also failed: {e}") from e
            raise RuntimeError(str(e)) from e
    if err_oa:
        raise RuntimeError(str(err_oa)) from err_oa
    return {"references": [], "citations": [], "source": "none"}


def _cached_discover(
    store,
    *,
    doi: str = "",
    arxiv: str = "",
    s2_id: str = "",
    openalex_id: str = "",
    fetch_fn: Callable | None = None,
    cache: dict | None = None,
) -> tuple[dict, bool]:
    ckey = _ref_key({"doi": doi, "arxiv": arxiv, "s2_id": s2_id, "openalex": openalex_id})
    now = time.time()
    cdict = cache if cache is not None else _load_cache(store)
    hit = cdict.get(ckey) if ckey else None
    if isinstance(hit, dict) and now - float(hit.get("at") or 0) < CACHE_TTL:
        return {"references": hit.get("references") or [], "citations": hit.get("citations") or [],
                "source": hit.get("source") or "cache"}, False
    fn = fetch_fn or _default_fetch
    res = fn(doi=doi, arxiv=arxiv, s2_id=s2_id, openalex_id=openalex_id)
    if ckey and (res.get("references") or res.get("citations")):
        cdict[ckey] = {"at": now, "references": res.get("references") or [],
                       "citations": res.get("citations") or [], "source": res.get("source") or ""}
        return res, True
    return res, False


# ------------------------------------------------------------------ core features
def foundations(
    store,
    *,
    region: str = "",
    limit: int = 30,
    fetch_fn: Callable | None = None,
) -> dict:
    """Rank external papers most frequently cited across a region (or the whole library)."""
    lib = store.all()
    idx = _library_index(lib)
    region_list = [{"slug": t["slug"], "name": t["name"], "count": len(t.get("members") or [])}
                   for t in topics.list_topics(store)]

    if region:
        t = topics.get_topic(store, region)
        member_ids = set(t.get("members") or [])
        papers = [n for n in lib if n["id"] in member_ids and n.get("type") != "fragment"]
        region_name = t.get("name") or region
    else:
        papers = [n for n in lib if n.get("type") == "paper"]
        region_name = "Whole library"

    lookupable = [p for p in papers if p.get("doi") or p.get("arxiv") or p.get("s2_id")][:MAX_SCAN_PAPERS]
    cache = _load_cache(store)
    dirty = False
    per_paper_refs: list[tuple[dict, list[dict]]] = []

    def _fetch_one(p: dict) -> tuple[dict, list[dict], bool]:
        try:
            res, changed = _cached_discover(
                store,
                doi=p.get("doi") or "",
                arxiv=p.get("arxiv") or "",
                s2_id=p.get("s2_id") or "",
                fetch_fn=fetch_fn,
                cache=cache,
            )
            return p, res.get("references") or [], changed
        except Exception:
            return p, [], False

    if len(lookupable) > 1:
        with ThreadPoolExecutor(max_workers=min(6, len(lookupable))) as pool:
            for p, refs, changed in pool.map(_fetch_one, lookupable):
                per_paper_refs.append((p, refs))
                dirty = dirty or changed
    else:
        for p in lookupable:
            _, refs, changed = _fetch_one(p)
            per_paper_refs.append((p, refs))
            dirty = dirty or changed

    if dirty:
        _save_cache(store, cache)

    agg: dict[str, dict] = {}
    for src_paper, refs in per_paper_refs:
        seen_in_paper: set[str] = set()
        for r in refs:
            rk = _ref_key(r)
            if not rk or rk in seen_in_paper:
                continue
            seen_in_paper.add(rk)
            entry = agg.get(rk)
            if entry is None:
                entry = {
                    **r,
                    "in_library": _match_library(r, idx),
                    "cited_by_library": [],
                    "library_count": 0,
                }
                agg[rk] = entry
            else:
                if (r.get("citationCount") or 0) > (entry.get("citationCount") or 0):
                    entry["citationCount"] = r.get("citationCount") or 0
                if not entry.get("doi") and r.get("doi"):
                    entry["doi"] = r["doi"]
                if not entry.get("oa_pdf") and r.get("oa_pdf"):
                    entry["oa_pdf"] = r["oa_pdf"]
            entry["cited_by_library"].append({
                "id": src_paper["id"],
                "title": src_paper.get("title") or src_paper["id"],
                "year": src_paper.get("year"),
            })
            entry["library_count"] = len(entry["cited_by_library"])

    rank = lambda x: (-x["library_count"], -(x.get("citationCount") or 0), -(x.get("year") or 0))
    missing = sorted((v for v in agg.values() if not v["in_library"]), key=rank)[:limit]
    in_lib = sorted((v for v in agg.values() if v["in_library"]), key=rank)[: min(15, limit)]

    return {
        "region": region,
        "region_name": region_name,
        "regions": region_list,
        "total_papers": len(papers),
        "scanned": len(lookupable),
        "missing": missing,
        "in_library": in_lib,
    }


def lineage(
    store,
    *,
    nid: str = "",
    doi: str = "",
    arxiv: str = "",
    s2_id: str = "",
    openalex_id: str = "",
    title: str = "",
    fetch_fn: Callable | None = None,
) -> dict:
    """Backward references (roots) and forward citations (built on this) for any library or external paper."""
    lib = store.all()
    idx = _library_index(lib)
    seed: dict = {"id": "", "title": title, "doi": doi, "arxiv": arxiv, "s2_id": s2_id, "openalex": openalex_id}
    if nid:
        n = store.get(nid)
        if n.get("type") == "fragment" and n.get("parent"):
            n = store.get(n["parent"])
        seed = {
            "id": n["id"],
            "title": n.get("title") or n["id"],
            "authors": n.get("authors") or [],
            "year": n.get("year"),
            "doi": n.get("doi") or "",
            "arxiv": n.get("arxiv") or "",
            "s2_id": n.get("s2_id") or "",
            "openalex": "",
            "has_pdf": bool(n.get("has_pdf")),
        }
        doi, arxiv, s2_id = seed["doi"], seed["arxiv"], seed["s2_id"]

    if not (doi or arxiv or s2_id or openalex_id):
        raise ValueError("This paper has no DOI, arXiv, OpenAlex, or Semantic Scholar identifier to explore.")

    cache = _load_cache(store)
    res, dirty = _cached_discover(
        store, doi=doi, arxiv=arxiv, s2_id=s2_id, openalex_id=openalex_id, fetch_fn=fetch_fn, cache=cache
    )
    if dirty:
        _save_cache(store, cache)

    refs = [{**c, "in_library": _match_library(c, idx)} for c in (res.get("references") or [])]
    cites = [{**c, "in_library": _match_library(c, idx)} for c in (res.get("citations") or [])]
    seed_in_lib = seed.get("id") or _match_library(seed, idx)
    return {
        "paper": seed,
        "in_library": seed_in_lib,
        "references": refs,
        "citations": cites,
        "source": res.get("source") or "",
    }


# ------------------------------------------------------------------ FastAPI routes
def install(app: FastAPI, *, store, root_of, fulltext) -> None:
    """Mount Reference Explorer endpoints on `app`."""

    @app.get("/api/references/foundations")
    def api_ref_foundations(region: str = "", limit: int = 30):
        try:
            return foundations(store, region=region.strip(), limit=max(1, min(int(limit or 30), 80)))
        except KeyError:
            raise HTTPException(404, f"Unknown region: {region}")

    @app.get("/api/references/lineage")
    def api_ref_lineage(nid: str = "", doi: str = "", arxiv: str = "", s2_id: str = "",
                        openalex: str = "", title: str = ""):
        try:
            return lineage(store, nid=nid.strip(), doi=doi.strip(), arxiv=arxiv.strip(),
                           s2_id=s2_id.strip(), openalex_id=openalex.strip(), title=title.strip())
        except KeyError:
            raise HTTPException(404, "Note not found")
        except ValueError as e:
            raise HTTPException(400, str(e))
        except RuntimeError as e:
            raise HTTPException(503, str(e))

    @app.post("/api/notes/{nid}/citation-context")
    def api_citation_context(nid: str, body: CitationContextIn):
        try:
            n = store.get(nid)
        except KeyError:
            raise HTTPException(404, "Note not found")
        root = root_of(n)
        text = fulltext(root)
        if not text:
            return {"pdf": root, "hits": [], "has_text": False}
        hits = citation_context(
            text,
            authors=body.authors,
            year=body.year,
            title=body.title,
            doi=body.doi,
            max_hits=max(1, min(int(body.max_hits or 6), 12)),
        )
        return {"pdf": root, "hits": hits, "has_text": True}
