"""Recognising the text of scanned PDFs in the background, and its HTTP endpoints (app/ocr.py does one page).

    GET    /api/ocr                  {engine, engine_name, engines, why (no recogniser: the reason), auto, languages,
                                      running: papers being recognised or waiting}
    PUT    /api/ocr {auto?, languages?}   "Recognise text in scanned PDFs on this computer" (off unless you turn
                                      it on; settings.json "ocr_auto"), and the languages ("ocr_languages"; none:
                                      the system's)
    GET    /api/ocr/paper/{id}       where one paper stands: {has_pdf, pages, missing, recognised, low, scan, unread,
                                      engine, why, auto, job: {state, done, total, page, error} or null}
    POST   /api/ocr/paper/{id}       recognise its pages that have no text, in the background (202)
    DELETE /api/ocr/paper/{id}       stop; the pages already recognised are kept

The work (Recogniser): one paper at a time, one page at a time, each page in a limited child process. A page's
result is written to the paper's .ocr.json as soon as it is read, so stopping (or the app closing) loses at most
the page in hand, and starting again reads only the pages still missing: a page is never recognised twice. When
a run ends, the recognised pages go into the paper's stored text (search, passages, citations).
With the setting on, a scan is recognised when it is imported (a store listener: any import path), and the scans
already in the library when the setting is turned on or the app starts. It never holds an import up.
"""
from __future__ import annotations

import os
import threading
from collections import deque
from types import SimpleNamespace

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from . import applog, ocr, paths
from .store import now_iso

router = APIRouter()
ctx = SimpleNamespace(store=None, jobs=None)
SWEEP_MAX_TEXT = 300_000  # a paper with more stored text than this is not mostly a scan (it is not opened to look)


def auto_on() -> bool:
    try:
        return bool(paths.load_settings().get("ocr_auto"))
    except Exception:  # noqa: BLE001
        return False


def languages() -> list[str]:
    try:
        return ocr.clean_languages(paths.load_settings().get("ocr_languages") or [])
    except Exception:  # noqa: BLE001
        return []


class Recogniser:
    """The background work. start(id), cancel(id), job(id); wait(timeout) for the tests."""

    def __init__(self, store, publish=None):
        self.store, self.publish = store, publish
        self.lock = threading.Lock()
        self.queue: deque[str] = deque()
        self.jobs: dict[str, dict] = {}       # id -> {state, done, total, page, error, stop}
        self.auto_seen: dict[str, tuple] = {}  # id -> the stored text it was started for by itself (once each)
        self.auto_wait: dict[str, int] = {}    # id -> times it was looked at before its PDF was in place
        self.thread: threading.Thread | None = None
        self.idle = threading.Event()
        self.idle.set()

    # ---- asked from outside
    def job(self, nid: str) -> dict | None:
        with self.lock:
            j = self.jobs.get(nid)
            return {k: v for k, v in j.items() if k != "stop"} if j else None

    def running(self) -> list[str]:
        with self.lock:
            return [i for i, j in self.jobs.items() if j["state"] in ("queued", "running")]

    def start(self, nid: str) -> dict:
        with self.lock:
            j = self.jobs.get(nid)
            if j and j["state"] in ("queued", "running"):
                return {k: v for k, v in j.items() if k != "stop"}
            j = self.jobs[nid] = {"state": "queued", "done": 0, "total": 0, "page": 0, "error": "", "stop": threading.Event()}
            self.queue.append(nid)
            self.idle.clear()
            if self.thread is None or not self.thread.is_alive():
                self.thread = threading.Thread(target=self._work, name="rb-ocr", daemon=True)
                self.thread.start()
            return {k: v for k, v in j.items() if k != "stop"}

    def cancel(self, nid: str) -> bool:
        with self.lock:
            j = self.jobs.get(nid)
            if not j or j["state"] not in ("queued", "running"):
                return False
            j["stop"].set()
            if j["state"] == "queued":
                j["state"] = "cancelled"
                try:
                    self.queue.remove(nid)
                except ValueError:
                    pass
                if not self.queue and not any(x["state"] == "running" for x in self.jobs.values()):
                    self.idle.set()
            return True

    def wait(self, timeout: float = 60) -> bool:
        return self.idle.wait(timeout)

    # ---- by itself: a scan that was just imported, and the scans in the library
    def consider(self, nid: str) -> bool:
        """Start on this paper if the setting is on, it is a scan, and it wasn't started by itself before."""
        if not auto_on() or not ocr.pick():
            return False
        try:
            tp = self.store.text_path(nid)
            st = tp.stat()
        except (OSError, KeyError):
            return False
        key = (st.st_size, st.st_mtime_ns)
        if self.auto_seen.get(nid) == key or st.st_size > SWEEP_MAX_TEXT:
            return False
        s = ocr.state(self.store, nid)
        if not s["has_pdf"]:
            # an import stores the text before the PDF: look again in a moment (a few times, then leave it)
            n = self.auto_wait.get(nid, 0)
            pages = ocr.pages_of(ocr._stored_text(self.store, nid) or "")
            if n < 5 and ocr.is_scan(len(pages), len([1 for _, t in pages if not ocr.usable(t)])):
                self.auto_wait[nid] = n + 1
                t = threading.Timer(1.0, self.consider, [nid])
                t.daemon = True
                t.start()
            return False
        self.auto_seen[nid] = key
        self.auto_wait.pop(nid, None)
        if not s["scan"] or self._online_only(nid):
            return False
        self.start(nid)
        return True

    def on_store(self, kind: str, nid: str) -> None:
        if kind == "deleted":
            self.cancel(nid)
            self.auto_seen.pop(nid, None)
        elif kind in ("saved", "text") and nid not in self.running():
            self.consider(nid)

    def sweep(self) -> int:
        """Every scan in the library that is still waiting (the setting was turned on, or the app started)."""
        n = 0
        try:
            for note in self.store.all():
                if note.get("type") == "paper" and note.get("has_pdf") and self.consider(note["id"]):
                    n += 1
        except Exception as e:  # noqa: BLE001
            print(f"[research_brain] text recognition: looking for scans failed: {applog.why(e)}")
        return n

    def _online_only(self, nid: str) -> bool:
        try:
            from .acquire import cloud_only
            return cloud_only(self.store.pdf_path(nid).stat())
        except Exception:  # noqa: BLE001
            return False

    # ---- the work
    def _work(self) -> None:
        while True:
            with self.lock:
                if not self.queue:
                    self.thread = None
                    self.idle.set()
                    return
                nid = self.queue.popleft()
                j = self.jobs[nid]
                if j["state"] != "queued":
                    continue
                j["state"] = "running"
            try:
                self._paper(nid, j)
            except Exception as e:  # noqa: BLE001
                with self.lock:
                    j["state"], j["error"] = "error", str(e)[:300] or e.__class__.__name__
            if self.publish:
                try:
                    self.publish({"type": "notes-changed", "ids": [nid]})
                except Exception:  # noqa: BLE001
                    pass

    def _paper(self, nid: str, j: dict) -> None:
        from .pdftext import PdfError
        store = self.store
        try:
            pdf = store.pdf_path(nid)
        except KeyError:
            raise ocr.OcrError("that paper is no longer in the library")
        if not pdf.is_file():
            raise ocr.OcrError("this paper has no PDF")
        engine, langs = ocr.pick(), languages()
        if not engine:
            raise ocr.OcrError("no text recogniser is available on this computer")
        s = ocr.state(store, nid)
        data = ocr.load(store, nid)
        data["pdf_size"] = pdf.stat().st_size
        total_pages = s["pages"] or int(data.get("total") or 0)
        if not s["unread"]:
            todo = list(s["missing"])
        else:  # no stored text says how many pages there are: the first page read does
            todo = [p for p in range(1, max(1, total_pages) + 1) if str(p) not in data["pages"]]
        with self.lock:
            j["total"] = len(todo)
        stopped = False
        try:
            i = 0
            while i < len(todo):
                page = todo[i]
                if j["stop"].is_set():
                    stopped = True
                    break
                with self.lock:
                    j["page"] = page
                try:
                    res = ocr.recognise_page(pdf, page, engine, langs, stop=j["stop"])
                except PdfError as e:
                    if str(e) == "stopped":
                        stopped = True
                        break
                    raise ocr.OcrError(f"p. {page} could not be read: {e}")
                data["pages"][str(page)] = {"text": res["text"], "conf": res["conf"], "low": res["low"],
                                            "engine": engine, "languages": langs, "at": now_iso()}
                if res.get("boxes"):  # each line's place on the page, in the order of the text's lines
                    data["pages"][str(page)]["boxes"] = res["boxes"]
                data["engine"] = engine
                ocr.save(store, nid, data)  # now, so nothing recognised is ever recognised again
                if s["unread"] and not total_pages:
                    total_pages = data["total"] = min(res["pages"], ocr.MAX_PAGES)
                    todo += [p for p in range(2, total_pages + 1) if str(p) not in data["pages"] and p not in todo]
                    ocr.save(store, nid, data)
                i += 1
                with self.lock:
                    j["done"], j["total"] = i, len(todo)
        finally:
            try:
                if ocr.write_merged(store, nid, total_pages):
                    store.save(store.get(nid), touch=False)  # the library's index sees the new text
            except Exception as e:  # noqa: BLE001
                print(f"[research_brain] text recognition: the text of {nid} could not be stored: {applog.why(e)}")
        with self.lock:
            j["state"] = "cancelled" if stopped else "done"


def _engine_info() -> dict:
    eng = ocr.pick()
    forced = (os.environ.get("RB_OCR_ENGINE") or "").strip().lower()
    return {"engine": eng, "engine_name": ocr.NAMES.get(eng, ""),
            "engines": [] if forced else ocr.engines(),
            "why": "" if eng else ("Text recognition is turned off for this run." if forced else ocr.why_none())}


def install(app, *, store, publish=None) -> None:
    ctx.store = store
    ctx.jobs = Recogniser(store, publish)
    store.listen(ctx.jobs.on_store)
    app.include_router(router)
    # the places that say where a page's text came from (set here so neither module imports the server)
    from . import citecheck, pdfvision
    citecheck.recognised = lambda nid: ocr.recognised_pages(store, nid)
    pdfvision.recognised = lambda nid, page: ocr.page_text(store, nid, page)

    def later():
        if auto_on():
            ctx.jobs.sweep()

    waiting = []

    def startup():
        t = threading.Timer(float(os.environ.get("RB_OCR_SWEEP_AFTER", "45")), later)
        t.daemon = True
        t.start()
        waiting.append(t)

    def shutdown():  # an app that stopped before the sweep was due doesn't start one afterwards
        while waiting:
            waiting.pop().cancel()
    on = getattr(app.state, "on_event", app.on_event)
    on("startup")(startup)
    on("shutdown")(shutdown)


@router.get("/api/ocr")
def api_ocr():
    return {**_engine_info(), "auto": auto_on(), "languages": languages(), "running": ctx.jobs.running()}


class OcrIn(BaseModel):
    auto: bool | None = None
    languages: list[str] | str | None = None


@router.put("/api/ocr")
def api_set_ocr(body: OcrIn):
    updates: dict = {}
    if body.auto is not None:
        if body.auto and not ocr.pick():
            raise HTTPException(400, _engine_info()["why"])
        updates["ocr_auto"] = bool(body.auto)
    if body.languages is not None:
        updates["ocr_languages"] = ocr.clean_languages(body.languages) or None
    if updates:
        paths.save_settings(updates)
    if body.auto:
        threading.Thread(target=ctx.jobs.sweep, name="rb-ocr-sweep", daemon=True).start()
    return api_ocr()


def _paper(nid: str) -> dict:
    try:
        n = ctx.store.get(nid)
    except KeyError:
        raise HTTPException(404, f"No note with id '{nid}'")
    if n.get("type") != "paper":
        raise HTTPException(400, "Only a paper's PDF can have its text recognised.")
    return n


def _status(nid: str) -> dict:
    s = ocr.state(ctx.store, nid)
    job = ctx.jobs.job(nid)
    if s.pop("stale") and not (job and job["state"] in ("queued", "running")):
        # its text was read from the PDF again: the pages recognised before go back in (nothing is recognised twice)
        try:
            if ocr.write_merged(ctx.store, nid):
                s = ocr.state(ctx.store, nid)
                s.pop("stale", None)
        except Exception as e:  # noqa: BLE001
            print(f"[research_brain] text recognition: {applog.why(e)}")
    info = _engine_info()
    return {"id": nid, **s, "engine": info["engine"], "engine_name": info["engine_name"], "why": info["why"],
            "auto": auto_on(), "job": job}


@router.get("/api/ocr/paper/{nid}")
def api_ocr_paper(nid: str):
    _paper(nid)
    return _status(nid)


@router.post("/api/ocr/paper/{nid}", status_code=202)
def api_ocr_start(nid: str):
    _paper(nid)
    info = _engine_info()
    if not info["engine"]:
        raise HTTPException(400, info["why"])
    s = ocr.state(ctx.store, nid)
    if not s["has_pdf"]:
        raise HTTPException(400, "This paper has no PDF to read.")
    if not s["missing"] and not s["unread"]:
        raise HTTPException(400, "Every page of this PDF already has text.")
    ctx.jobs.start(nid)
    return _status(nid)


@router.delete("/api/ocr/paper/{nid}")
def api_ocr_stop(nid: str):
    _paper(nid)
    ctx.jobs.cancel(nid)
    return _status(nid)
