"""HTTP endpoints for the backup (app/snapshots.py). server.py calls install(app, store=...).

    GET  /api/backup                  the state: {choice: "set" | "off" | "later" | null, destination, ask, reachable,
                                      same_volume, last: the last backup's report, skipped, error, overdue: what the window
                                      tells about backups that are not made, next, running,
                                      job: the last restore, ask_in_tests}
    PUT  /api/backup {destination}    back up to this folder from now on (refused inside the library; a folder on
                                      the library's drive is taken, with "warning")
    PUT  /api/backup {choice}         "off": don't back up. "later": ask again in a week.
    POST /api/backup/run              back up now, in the background (202; GET /api/backup shows "running", then "last")
    POST /api/backup/let-go           back up now, without what is gone with its folder ("lost" in "last"); what earlier
                                      backups have of it goes as they get old
    GET  /api/backup/snapshots        {snapshots: [{id, at, files, bytes}], store, others: the backups of other libraries in
                                      the same folder}
    POST /api/backup/restore {snapshot, into, store?}   restore into a NEW folder, in the background; the report (every
                                      file checked by its hash) is "job" in GET /api/backup. store: one of "others"

    POST /api/backup/open-restored    open the library that restore made: as a profile of its own, whose name is chosen here

The schedule: one backup a day while the app runs, the first check 45 seconds after the start (so a missed one is
caught up without slowing the start). RB_BACKUP_SCHEDULER=0 turns the schedule off.
"""
from __future__ import annotations

import os
import threading
from pathlib import Path
from types import SimpleNamespace

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from . import profiles, snapshots

router = APIRouter()
ctx = SimpleNamespace(store=None, scheduler=None, job=None)


def _lib() -> snapshots.Library:
    return snapshots.library_of(ctx.store.root)


def install(app, *, store) -> None:
    ctx.store = store
    ctx.scheduler = snapshots.Scheduler(_lib)
    app.include_router(router)
    on = getattr(app.state, "on_event", app.on_event)
    on("startup")(ctx.scheduler.start)
    on("shutdown")(ctx.scheduler.stop)


def _status() -> dict:
    try:
        notes = ctx.store.count()
    except Exception:
        notes = None
    out = snapshots.status(_lib(), notes)
    out["running"] = dict(ctx.scheduler.running) if ctx.scheduler.running else None
    out["job"] = ctx.job
    # RB_BACKUP_ASK: "0" never shows the question (the test server's default: it must not sit over other tests'
    # pages), "1" shows it to a driven browser too (the backup tests). The page leaves a driven browser alone otherwise.
    if os.environ.get("RB_BACKUP_ASK") == "0":
        out["ask"] = False
    out["ask_in_tests"] = os.environ.get("RB_BACKUP_ASK") == "1"
    return out


@router.get("/api/backup")
def api_backup():
    return _status()


class BackupIn(BaseModel):
    destination: str | None = None
    choice: str | None = None


@router.put("/api/backup")
def api_set_backup(body: BackupIn):
    lib = _lib()
    try:
        if body.destination is not None:
            info = snapshots.set_destination(lib, body.destination)
            return {**_status(), "warning": info["warning"]}
        if body.choice in ("off", "later"):
            snapshots.set_choice(lib, body.choice)
            return _status()
    except snapshots.BackupError as e:
        raise HTTPException(400, str(e))
    raise HTTPException(400, "Give a destination folder, or choice \"off\" or \"later\".")


@router.post("/api/backup/run", status_code=202)
def api_run_backup():
    st = snapshots.load_config(ctx.store.root)
    if st.get("choice") != "set" or not st.get("destination"):
        raise HTTPException(400, "Choose a folder for the backups first.")
    if ctx.scheduler.running:
        raise HTTPException(409, "A backup is already running.")
    threading.Thread(target=ctx.scheduler.backup, daemon=True, name="rb-backup-now").start()
    return {"started": True}


@router.post("/api/backup/let-go", status_code=202)
def api_let_go():
    if ctx.scheduler.running:
        raise HTTPException(409, "A backup is running. Try again when it is done.")
    snapshots.save_config(ctx.store.root, {"let_go": True})
    try:
        return api_run_backup()
    except HTTPException:
        snapshots.save_config(ctx.store.root, {"let_go": None})
        raise


def _store_dir(name: str = "") -> Path:
    """This library's backups, or those of another one in the same folder (name: snapshots.others)."""
    st = snapshots.load_config(ctx.store.root)
    if st.get("choice") != "set" or not st.get("destination"):
        raise HTTPException(400, "No backup folder is set.")
    if name:
        got = next((d for d in snapshots.stores(st["destination"]) if d.name == name), None)
        if got is None:
            raise HTTPException(400, "These backups are not in the backup folder any more.")
        return got
    return snapshots.store_dir(_lib(), st["destination"])


@router.get("/api/backup/snapshots")
def api_snapshots():
    store = _store_dir()
    return {"snapshots": snapshots.snapshots(store), "store": str(store),
            "others": snapshots.others(_lib(), snapshots.load_config(ctx.store.root)["destination"]),
            "reachable": snapshots.status(_lib())["reachable"]}


class RestoreIn(BaseModel):
    snapshot: str
    into: str
    store: str = ""


@router.post("/api/backup/restore", status_code=202)
def api_restore(body: RestoreIn):
    store = _store_dir(body.store)
    lib = _lib()
    if ctx.job and ctx.job.get("running"):
        raise HTTPException(409, "A restore is already running.")
    try:  # what can be refused at once is, before anything is copied
        snapshots._check_target(body.into, store, list(lib.roots.values()), snapshots.read_manifest(store, body.snapshot))
    except snapshots.BackupError as e:
        raise HTTPException(400, str(e))
    job = ctx.job = {"what": "restore", "running": True, "snapshot": body.snapshot, "into": body.into, "files": 0, "of": 0}

    def work():
        try:
            job["report"] = snapshots.restore(store, body.snapshot, body.into, live=list(lib.roots.values()),
                                              progress=lambda p: job.update(p))
        except snapshots.BackupError as e:
            job["error"] = str(e)
        except Exception as e:
            job["error"] = f"The restore failed ({e.__class__.__name__}: {e})."
        finally:
            job["running"] = False
    threading.Thread(target=work, daemon=True, name="rb-restore").start()
    return {"started": True}


@router.post("/api/backup/open-restored")
def api_open_restored():
    """Only what this run of the app restored: no folder is named in the request."""
    from . import storage_api
    report = (ctx.job or {}).get("report")
    if not report:
        raise HTTPException(409, "Restore a backup first.")
    storage_api.not_pinned()
    lib = Path(report["library"])
    if not lib.is_dir():
        raise HTTPException(409, f"{lib} is not there any more.")
    try:
        name = profiles.for_folder(str(lib), "restored")
    except profiles.ProfileError as e:
        raise HTTPException(e.status, str(e))
    return storage_api.switch_profile(storage_api.ProfileIn(name=name))
