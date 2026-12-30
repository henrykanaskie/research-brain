"""Work that takes several files, and the app stopping in the middle of it (a crash, the power, a forced quit).

Every single file is written whole or not at all (app/fsio.py). A deleted paper is its note, its PDF, its text, its
highlights, the links to it and its idea cards; merging two papers, renaming one that others link to, changing regions
and moving the papers folder are as many. Each says what it is about to do in <library>/state/unfinished.json before its
first file changes (doing), and strikes it out after the last one. What is still there at the next start was cut short:
finish() does it again from its beginning, which each of them can take, or puts it back as it was, and says so in the
window (GET /api/status notices).
"""
from __future__ import annotations

import json
from contextlib import contextmanager

from . import applog, fsio

FILE = "unfinished.json"


def _path(store):
    return store.root / "state" / FILE


def _change(store, change) -> None:
    """change(the record). One that can't be written stops nothing: deleting a paper is what makes room on a full disk,
    and any other work says itself that it could not be saved."""
    p = _path(store)
    with store.lock:
        try:
            jobs = fsio.load_json(p)
            change(jobs)
            if jobs:
                p.parent.mkdir(parents=True, exist_ok=True)
                fsio.write_atomic(p, json.dumps(jobs, ensure_ascii=False))
            else:
                p.unlink(missing_ok=True)
        except OSError as e:
            print(f"[research_brain] {FILE} could not be written: {applog.why(e)}")


@contextmanager
def doing(store, op: str, **what):
    """The work inside is finished by the next start if the app stops before its end. An error is not that: it is said to
    whoever asked for the work, who can ask again, and nothing is done behind their back later."""
    key = json.dumps([op, what], ensure_ascii=False, sort_keys=True)
    _change(store, lambda jobs: jobs.update({key: [op, what]}))
    try:
        yield
    finally:
        _change(store, lambda jobs: jobs.pop(key, None))


def finish(store, ways: dict) -> None:
    """At the start: ways[op](**what) finishes one kind of work and returns what to tell (or "")."""
    try:
        jobs = fsio.load_json(_path(store))
    except OSError:
        return
    for key, job in list(jobs.items()):
        op = "some work"
        try:
            op, what = job
            said = ways[op](**what)
        except Exception as e:  # (also a kind of work only a newer version knows)
            said = f"research brain was stopped in the middle of something that takes several files ({op}) and could not " \
                   "finish it. Look at what it was about, and do it again if something is missing."
            print(f"[research_brain] {said} {applog.why(e)}")
        if said:
            store.notices.append(said)
        _change(store, lambda jobs: jobs.pop(key, None))
