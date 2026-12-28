"""Find and download a legal open-access PDF for a paper added by DOI, arXiv id or title.

Runs in the background after the paper's note is created, so adding a paper never waits on a download.
Candidates, in order (each tried at most once):

    1. arXiv:                      https://arxiv.org/pdf/<id>          (when the paper has an arXiv id)
    2. Semantic Scholar:           the paper's openAccessPdf URL        (from the lookup, when present)
    3. Unpaywall (by DOI):         best_oa_location, then other oa_locations' url_for_pdf
                                   (only when you set a contact email in Settings; Unpaywall requires one)

Every download goes through app/urlfetch.download_pdf (http/https only, public addresses only, every
redirect re-checked, size cap, "%PDF" sniffing). Overall caps: MAX_MB per file, DEADLINE seconds per paper,
at most MAX_PARALLEL papers at once. The PDF is attached only if the paper still has none; a PDF whose
sha256 already belongs to another note is not stored twice. When nothing is found the paper simply stays
metadata-only (title, authors, abstract, links); the result is recorded in state/acquire.json so the app
can say "no open-access copy found" and offer the browser extension's "Save PDF" instead.

This never uses the user's credentials, cookies or institutional access: paywalled PDFs come only through
the browser extension, which the user triggers one paper at a time.

Tests replace `_download`, `_unpaywall` and `extract` (no network).
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import re
import shutil
import stat
import threading
import time
from pathlib import Path
from typing import Callable

from . import applog, fsio
from . import netgate
from . import urlfetch

MAX_MB = int(os.environ.get("RB_OA_MAX_MB", "60"))
DEADLINE = float(os.environ.get("RB_OA_DEADLINE", "90"))
MAX_PARALLEL = 2
UNPAYWALL = "https://api.unpaywall.org/v2/"
EMAIL_RE = re.compile(r"^[^@\s]{1,64}@[^@\s]{1,190}\.[A-Za-z]{2,}$")

_sem = threading.BoundedSemaphore(MAX_PARALLEL)
_lock = threading.Lock()
_running: set[str] = set()


def enabled() -> bool:
    return os.environ.get("RB_ACQUIRE", "1") != "0" and netgate.allowed()  # not with Offline on


def _now() -> str:
    return dt.datetime.now().astimezone().isoformat(timespec="seconds")


# ---------------------------------------------------------------- replaceable I/O (tests)
def _download(url: str, max_bytes: int) -> tuple[Path, str]:
    if not netgate.allowed():
        raise urlfetch.FetchError(netgate.MESSAGE, 503)
    return urlfetch.download_pdf(url, max_bytes=max_bytes)


def _unpaywall(doi: str, email: str) -> dict | None:
    """Unpaywall's record for `doi` (fixed host, JSON only), or None."""
    import requests
    from urllib.parse import quote
    if not netgate.lookups_on():
        return None
    try:
        r = requests.get(UNPAYWALL + quote(doi, safe="/"), params={"email": email}, timeout=(8, 20),
                         headers={"User-Agent": "research_brain (open-access PDF lookup)"})
    except requests.RequestException:
        return None
    if r.status_code != 200:
        return None
    try:
        return r.json()
    except ValueError:
        return None


def extract(pdf: Path) -> tuple[str, str]:
    from .pdftext import extract as _x
    return _x(pdf)


# ---------------------------------------------------------------- sha256 index of stored PDFs
def sha256_file(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        while chunk := f.read(1 << 20):
            h.update(chunk)
    return h.hexdigest()


# A file that is only in the cloud (OneDrive, iCloud Drive, Dropbox "online only"): listed, with its size, but
# reading it makes the sync app download it. macOS marks these SF_DATALESS; Windows (OneDrive Files On-Demand)
# marks them recall-on-access (or, older, offline).
_SF_DATALESS = getattr(stat, "SF_DATALESS", 0x40000000)
_WIN_CLOUD = 0x00400000 | 0x00040000 | 0x00001000  # RECALL_ON_DATA_ACCESS, RECALL_ON_OPEN, OFFLINE


def cloud_only(st: os.stat_result) -> bool:
    """True if the file behind this stat() is online-only, so reading it would download it."""
    if getattr(st, "st_flags", 0) & _SF_DATALESS:
        return True
    return bool(getattr(st, "st_file_attributes", 0) & _WIN_CLOUD)


class PdfHashes:
    """sha256 of every pdfs/<id>.pdf, cached in .index/pdf_hashes.json (derived: rebuilt from the files,
    re-hashing only files whose size or mtime changed). An online-only file (a papers folder in OneDrive or
    iCloud Drive with its space freed up) is never read here: it keeps the hash it had, or has none yet, so
    checking an import for duplicates doesn't download the whole library. A paper whose PDF is gone from its place
    keeps its hash too, so the file is known when it turns up under another name (lost)."""

    _locks: dict = {}           # one lock per index file, shared by every instance (each import makes its own)
    _locks_guard = threading.Lock()

    def __init__(self, store):
        self.store = store
        self.path = Path(store.index_dir) / "pdf_hashes.json"
        with PdfHashes._locks_guard:
            self.lock = PdfHashes._locks.setdefault(str(self.path), threading.Lock())

    def _load(self) -> dict:
        try:
            d = json.loads(self.path.read_text(encoding="utf-8"))
            return d if isinstance(d, dict) else {}
        except (OSError, ValueError):
            return {}

    def _save(self, d: dict) -> None:
        # a temporary name of its own: two imports at once (a folder imports two at a time) used one name, and the
        # second rename failed with FileNotFoundError, so that PDF's import answered 500
        tmp = self.path.with_name(f"{self.path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
        tmp.write_text(json.dumps(d), encoding="utf-8", newline="\n")
        fsio.replace(tmp, self.path)

    def refresh(self) -> dict:
        """{nid: sha} for every stored PDF."""
        with self.lock:
            old, new, changed = self._load(), {}, False
            files = [(p.stem, p) for p in Path(self.store.pdf_dir).glob("*.pdf")]
            links = getattr(self.store, "links", None)
            if links is not None:  # and the PDFs in your own folders of papers (app/linked.py)
                files += list(links.linked_ids().items())
            for stem, p in files:
                try:
                    s = p.stat()
                except OSError:
                    continue
                key = [s.st_size, s.st_mtime_ns]
                rec = old.get(stem)
                if isinstance(rec, list) and len(rec) == 3 and rec[:2] == key:
                    new[stem] = rec
                elif cloud_only(s):
                    if isinstance(rec, list) and len(rec) == 3:
                        new[stem] = rec  # the hash from when it was on this computer
                else:
                    try:
                        new[stem] = key + [sha256_file(p)]
                    except OSError:
                        continue
                    changed = True
            gone = {k: v for k, v in old.items() if k not in new and isinstance(v, list) and len(v) == 3 and self.store.exists(k)}
            if changed or new.keys() | gone.keys() != old.keys():
                self._save({**gone, **new})
            return {k: v[2] for k, v in new.items()}

    def put(self, nid: str, p: Path, sha: str) -> None:
        """Remember a hash that was just read (an online-only file isn't here to be read again)."""
        with self.lock:
            s = p.stat()
            self._save({**self._load(), nid: [s.st_size, s.st_mtime_ns, sha]})

    def lost(self, sha: str) -> list[str]:
        """The papers whose PDF had this sha256 and isn't in its place any more."""
        here = self.refresh()
        return [k for k, v in self._load().items() if k not in here and v[2] == sha]

    def owner(self, sha: str, exclude: str = "") -> str:
        """The note whose stored PDF has this sha256, or ""."""
        for nid, h in self.refresh().items():
            if h == sha and nid != exclude and self.store.exists(nid):
                return nid
        return ""


# ---------------------------------------------------------------- status (state/acquire.json)
def _status_path(store) -> Path:
    d = Path(store.root) / "state"
    d.mkdir(exist_ok=True)
    return d / "acquire.json"


def status(store, nid: str) -> dict:
    with _lock:
        running = nid in _running
    try:
        rec = json.loads(_status_path(store).read_text(encoding="utf-8")).get(nid) or {}
    except (OSError, ValueError, AttributeError):
        rec = {}
    if running:
        rec = dict(rec, state="running")
    return rec or {"state": "none"}


def _record(store, nid: str, rec: dict) -> None:
    with store.lock:
        p = _status_path(store)
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
            data = data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            data = {}
        data[nid] = rec
        tmp = p.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8", newline="\n")
        fsio.replace(tmp, p)


# ---------------------------------------------------------------- candidates
def candidates(note: dict, meta: dict | None, email: str) -> list[tuple[str, str]]:
    """[(source, url)], best first, without duplicates. Unpaywall is queried here (one JSON request)."""
    out: list[tuple[str, str]] = []
    arxiv = (note.get("arxiv") or (meta or {}).get("arxiv") or "").strip()
    if arxiv and re.fullmatch(r"[\w.\-/]{4,40}", arxiv):
        out.append(("arxiv", f"https://arxiv.org/pdf/{arxiv}"))
    oa = (meta or {}).get("oa_pdf") or ""
    if isinstance(oa, dict):
        oa = oa.get("url") or ""
    if oa:
        out.append(("semantic-scholar", str(oa)))
    doi = (note.get("doi") or (meta or {}).get("doi") or "").strip()
    if doi and email and EMAIL_RE.match(email):
        rec = _unpaywall(doi, email) or {}
        locs = [rec.get("best_oa_location") or {}] + list(rec.get("oa_locations") or [])
        for loc in locs:
            u = (loc or {}).get("url_for_pdf")
            if u:
                out.append(("unpaywall", str(u)))
    seen, uniq = set(), []
    for s, u in out:
        if u not in seen and u.startswith(("http://", "https://")):
            seen.add(u)
            uniq.append((s, u))
    return uniq[:6]


# ---------------------------------------------------------------- the job
def acquire(store, nid: str, meta: dict | None = None, *, email: str = "", hashes: PdfHashes | None = None,
            on_done: Callable[[str, dict], None] | None = None) -> dict:
    """Try the candidates for `nid` now (blocking). Returns and records the result."""
    started = time.monotonic()
    tried: list[dict] = []
    try:
        note = store.get(nid)
    except KeyError:
        return {"state": "gone"}
    if note.get("has_pdf"):
        rec = {"state": "has-pdf", "at": _now()}
        _record(store, nid, rec)
        return rec
    rec = {"state": "not-found", "at": _now(), "tried": tried}
    from . import diskspace
    try:  # no room for a PDF on the papers folder's disk: don't download one (app/diskspace.py)
        diskspace.ensure_room(Path(store.pdf_dir), 0, "a free copy of this paper")
    except diskspace.DiskFull as e:
        rec = {"state": "no-space", "at": _now(), "message": str(e)}
        _record(store, nid, rec)
        return rec
    try:
        cands = candidates(note, meta, email)
    except Exception as e:  # Unpaywall down, odd data...
        cands = []
        tried.append({"source": "unpaywall", "error": str(e)[:200]})
    from . import cancel
    for source, url in cands:
        if cancel.cancelled():  # stopped from the page (app/cancel.py job()): no further source is tried
            rec["message"] = "You stopped the search for a free copy."
            break
        if time.monotonic() - started > DEADLINE:
            tried.append({"source": source, "url": url, "error": "skipped (time limit)"})
            continue
        try:
            if not netgate.allowed():  # also when a test or a caller swapped _download
                raise urlfetch.FetchError(netgate.MESSAGE, 503)
            tmp, final = _download(url, MAX_MB << 20)
        except urlfetch.FetchError as e:
            tried.append({"source": source, "url": url, "error": str(e)[:200]})
            continue
        except Exception as e:
            tried.append({"source": source, "url": url, "error": f"{e.__class__.__name__}: {e}"[:200]})
            continue
        try:
            sha = sha256_file(tmp)
            other = (hashes or PdfHashes(store)).owner(sha, exclude=nid)
            if other:
                rec = {"state": "duplicate", "at": _now(), "source": source, "url": url, "sha256": sha,
                       "same_as": other, "tried": tried}
                break
            try:
                text, _ = extract(tmp)
            except Exception as e:
                tried.append({"source": source, "url": url, "error": f"unreadable PDF: {e}"[:200]})
                continue
            with store.lock:
                if not store.exists(nid):
                    return {"state": "gone"}
                if store.pdf_path(nid).exists():  # the user attached one meanwhile: keep theirs
                    rec = {"state": "has-pdf", "at": _now()}
                    break
                try:
                    store.put_pdf(nid, tmp)
                except OSError as e:
                    if not diskspace.is_disk_full(e):
                        raise
                    rec = {"state": "no-space", "at": _now(), "message": str(e) if isinstance(e, diskspace.DiskFull)
                           else diskspace.FULL_MESSAGE, "tried": tried}
                    break
                store.write_text(nid, text)
                n = store.get(nid)
                store.save(n)  # bumps the revision so indexes and open pages see the new PDF
            rec = {"state": "found", "at": _now(), "source": source, "url": url, "final_url": final,
                   "sha256": sha, "tried": tried}
            break
        finally:
            shutil.rmtree(Path(tmp).parent, ignore_errors=True)
    if not cands and rec["state"] == "not-found":
        rec["message"] = ("No open-access source to try" + ("" if email else
                          " (set a contact email in Settings to search Unpaywall by DOI)"))
    _record(store, nid, rec)
    if on_done:
        try:
            on_done(nid, rec)
        except Exception:
            pass
    return rec


def schedule(store, nid: str, meta: dict | None = None, **kw) -> bool:
    """Start acquire() in a background thread (at most MAX_PARALLEL run at once; one per note).
    Returns False when disabled or already running for this note. Never raises."""
    if not enabled():
        return False
    with _lock:
        if nid in _running:
            return False
        _running.add(nid)

    def run():
        from . import cancel
        try:
            # listed with its time and a Stop from the moment it has a turn, not while it waits for one
            with _sem, cancel.job(f"pdf-{nid}", "Looking for a free PDF"):
                acquire(store, nid, meta, **kw)
        except Exception as e:
            print(f"[research_brain] open-access PDF for {nid} skipped: {applog.why(e)}")
        finally:
            with _lock:
                _running.discard(nid)
    threading.Thread(target=run, daemon=True, name=f"oa-{nid}").start()
    return True


def running() -> set[str]:
    with _lock:
        return set(_running)
