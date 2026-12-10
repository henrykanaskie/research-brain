"""The order of a full test run (owner, 2026-12-09): the files that used to run in the last tenth of the run go
first, and every other file follows in the order it had. Problems kept showing up in those late files after a
15 to 20 minute wait; now they show up in the first minutes.

The rule, used by tests/conftest.py on every full run (no file or folder below tests/ named):
1. The order the run had: pytest-xdist with --dist loadfile (scripts/run_tests.py, CI) starts the files with the
   most tests first, ties in collection order; without xdist, or with --no-loadscope-reorder, collection order.
2. Whole files are taken from the end of that order until they hold at least a tenth of the run's tests, and
   are moved, in the same order, to the front. A file's tests stay together and in their own order (a worker
   shares one server and one browser across a file).
A run of some files keeps its natural order. RB_TEST_ORDER=natural turns the rule off, RB_TEST_ORDER=rotated
forces it on.
"""
from __future__ import annotations

import os
from pathlib import Path

TESTS = Path(__file__).resolve().parent
SHARE = 10  # the last 1/SHARE of the tests goes first


def file_of(nodeid: str) -> str:
    return nodeid.split("::", 1)[0]


def is_full_run(args: list[str], root: Path, tests: Path = TESTS) -> bool:
    """True when the run names nothing narrower than the tests folder (or the project folder)."""
    env = os.environ.get("RB_TEST_ORDER", "").strip().lower()
    if env in ("natural", "off", "0"):
        return False
    if env in ("rotated", "on", "1"):
        return True
    whole = {tests.resolve(), tests.resolve().parent}
    for a in args or [str(root)]:
        p = Path(a.split("::", 1)[0])
        p = (p if p.is_absolute() else Path(root) / p).resolve()
        if p not in whole:
            return False
    return True


def groups(ids: list[str]) -> list[list[int]]:
    """Indices of `ids` by file, files in order of first appearance."""
    out: dict[str, list[int]] = {}
    for i, nid in enumerate(ids):
        out.setdefault(file_of(nid), []).append(i)
    return list(out.values())


def run_order(ids: list[str], largest_first: bool) -> list[int]:
    """Indices of `ids` in the order they start: as before (largest files first, ties in collection order, the
    way xdist's loadfile scheduler starts them, when `largest_first`), then the last tenth rotated to the front."""
    files = groups(ids)
    if largest_first:
        files = sorted(files, key=lambda g: -len(g))  # stable, the same sort xdist does
    total, taken, cut = len(ids), 0, len(files)
    while cut > 0 and taken * SHARE < total:
        cut -= 1
        taken += len(files[cut])
    return [i for g in files[cut:] + files[:cut] for i in g]
