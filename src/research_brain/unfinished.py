"""Work that takes several files, and the app stopping in the middle of it (a crash, the power, a forced quit).

Every single file is written whole or not at all (app/fsio.py). A deleted paper is its note, its PDF, its text, its
highlights, the links to it and its idea cards; a link is in both notes; a new paper is its note and its PDF, a scan its note and its pages; an import from Zotero is many papers; merging two papers,
renaming one that others link to, changing regions, filing imported notes in one, bringing back a highlight and moving the
papers folder are as many. Each says what it is about to do in <library>/state/unfinished.json before its
first file changes (doing), and strikes it out after the last one. What is still there at the next start was cut short:
finish() does it again from its beginning, which each of them can take, or puts it back as it was, and says so in the
window (GET /api/status notices).

A write that fails halfway (the disk is full, a file is held) ends as a crash does: either nothing has changed and nothing
stays here, or the work stays here, is finished or undone by the next start, and whoever asked is told so (CutShort).
"""
from __future__ import annotations

import json
import time
from contextlib import contextmanager

from . import applog, fsio
from .layout import TYPE_DIRS

FILE = "unfinished.json"


def _path(store):
    return store.root / "state" / FILE


class CutShort(OSError):
    """Work that a failed write stopped halfway. str() is for the person who asked for it."""

    def __init__(self, op: str, why: OSError):
        super().__init__(why.errno, str(why))
        self.op = op

    def __str__(self) -> str:
        from . import diskspace
        why = "This computer's disk is full" if diskspace.is_disk_full(self.__cause__) else "A file could not be written"
        if self.op == "notes":
            return (f"{why}, so this stopped halfway. Make room, or close the program that holds the file, and import the same files "
                    "again: a note that is in your library already is not added twice.")
        if self.op == "scan":
            return (f"{why}, so your scan is in your library but not in its region yet. research brain puts it there the next time "
                    "it starts.")
        then = "puts your regions back as they were" if self.op == "regions" else "finishes it"
        return (f"{why}, so this stopped halfway. Nothing is lost. Make room, or close the program that holds the file, and do it "
                f"again; otherwise research brain {then} the next time it starts.")


class Job:
    half = False   # a file has changed: an error from here on leaves the work half done
    later = False  # it is done, but for something that could not be written now


def _change(store, change) -> None:
    p = _path(store)
    with store.lock:
        jobs = fsio.load_json(p)
        change(jobs)
        if jobs:
            p.parent.mkdir(parents=True, exist_ok=True)
            fsio.write_atomic(p, json.dumps(jobs, ensure_ascii=False))
        else:
            p.unlink(missing_ok=True)


@contextmanager
def doing(store, op: str, **what):
    """The work inside is finished by the next start if the app stops, or a write fails (Job.half), before its end. Any
    other error is said to whoever asked, who can ask again, and nothing is done behind their back later. Work that can't be
    written down is not begun; only a deletion is, which takes no room and is what makes some on a full disk."""
    key, job = json.dumps([op, what], ensure_ascii=False, sort_keys=True), Job()
    try:
        _change(store, lambda jobs: jobs.update({key: [op, what]}))
    except OSError as e:
        if op != "delete":
            raise
        print(f"[research_brain] {FILE} could not be written: {applog.why(e)}")
    try:
        yield job
    except OSError as e:
        if job.half:
            job.later = True
            raise CutShort(op, e) from e
        raise
    finally:
        if not job.later:
            _done(store, key)


def begun(store, op: str, **what) -> bool:
    """The very same work was stopped halfway: asked for again, it goes on from there."""
    try:
        return json.dumps([op, what], ensure_ascii=False, sort_keys=True) in fsio.load_json(_path(store))
    except OSError:
        return False


def _done(store, key: str) -> None:
    try:
        _change(store, lambda jobs: jobs.pop(key, None))
    except OSError as e:  # done again by the next start, which each of them can take
        print(f"[research_brain] {FILE} could not be written: {applog.why(e)}")


def _sweep(store) -> None:
    """What a note's write left beside it when the app was stopped before the swap (fsio.write_atomic's own name for it),
    after a day: the note is the one from before, whole."""
    for name in TYPE_DIRS.values():
        for p in (store.docs / name).rglob(".*.md.tmp"):
            try:
                if time.time() - p.stat().st_mtime > 86400:
                    p.unlink()
            except OSError:
                continue


def finish(store, ways: dict) -> None:
    """At the start: ways[op](**what) finishes one kind of work and returns what to tell (or "")."""
    _sweep(store)
    try:
        jobs = fsio.load_json(_path(store))
    except OSError:
        return
    for key, job in list(jobs.items()):
        op = "some work"
        try:
            op, what = job
            said = ways[op](**what)
        except OSError as e:
            store.notices.append(f"research brain has work to finish that takes several files ({op}), and could not write them: "
                                 f"{applog.why(e)}. It tries again at the next start.")
            continue
        except Exception as e:  # (also a kind of work only a newer version knows)
            said = f"research brain was stopped in the middle of something that takes several files ({op}) and could not " \
                   "finish it. Look at what it was about, and do it again if something is missing."
            print(f"[research_brain] {said} {applog.why(e)}")
        if said:
            store.notices.append(said)
        _done(store, key)
