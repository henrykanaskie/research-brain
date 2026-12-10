"""The order of a full test run (owner, 2026-12-09): the files that failed most in the latest CI and release runs
go first, most failures first; then the files that used to run in the last tenth of the run; then every other file
in the order it had. A failure used to show after a 15 to 40 minute wait; now the likeliest ones show in the first
minutes.

The rule, used by tests/conftest.py on every full run (no file or folder below tests/ named):
1. The order the run had: pytest-xdist with --dist loadfile (scripts/run_tests.py, CI) starts the files with the
   most tests first, ties in collection order; without xdist, or with --no-loadscope-reorder, collection order.
2. Whole files are taken from the end of that order until they hold at least a tenth of the run's tests, and
   are moved, in the same order, to the front.
3. The files named in tests/failure_history.json (written by scripts/failure_history.py from the logs: file,
   count, last seen; its "local" list is kept by hand) are moved in front of all that, the highest count first,
   ties by the more recent failure, then by the order of step 2. A missing or broken history file changes
   nothing (steps 1 and 2 alone), and so does a file named there that is not in the run.
A file's tests stay together and in their own order (a worker shares one server and one browser across a file).
A run of some files keeps its natural order. RB_TEST_ORDER=natural turns the rule off, RB_TEST_ORDER=rotated
forces it on, and RB_TEST_HISTORY names another history file (for trying an order out). The scripts that drive the installed app (tests/windows_update.py and the like) take the order of
their independent checks from the same history, through most_failing_first below.
"""
from __future__ import annotations

import json
import os
from pathlib import Path

TESTS = Path(__file__).resolve().parent
SHARE = 10  # the last 1/SHARE of the tests goes first
HISTORY = TESTS / "failure_history.json"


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


def _entries(path: Path | None) -> dict:
    try:
        data = json.loads(Path(path or os.environ.get("RB_TEST_HISTORY") or HISTORY).read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _add(out: dict, key, e: dict) -> None:
    count, last = e.get("count"), e.get("last") or ""
    if isinstance(count, bool) or not isinstance(count, int) or count <= 0 or not isinstance(last, str):
        return
    was = out.get(key, (0, ""))
    out[key] = (was[0] + count, max(was[1], last))


def load_history(path: Path | None = None) -> dict[str, tuple[int, str]]:
    """Test file ("tests/e2e/test_x.py") -> (times it failed, when last), from the history file's "files" and
    "local" lists. Anything missing, unreadable or of another shape: no entry (an empty dict changes no order)."""
    out: dict[str, tuple[int, str]] = {}
    data = _entries(path)
    for part in ("files", "local"):
        rows = data.get(part)
        for e in rows if isinstance(rows, list) else []:
            if isinstance(e, dict) and isinstance(e.get("file"), str):
                _add(out, e["file"].replace("\\", "/"), e)
    return out


def check_history(script: str, path: Path | None = None) -> dict[str, tuple[int, str]]:
    """Check name -> (times it failed, when last) for one installed-app script ("windows_update.py")."""
    out: dict[str, tuple[int, str]] = {}
    rows = _entries(path).get("checks")
    for e in rows if isinstance(rows, list) else []:
        if (isinstance(e, dict) and isinstance(e.get("check"), str)
                and str(e.get("script", "")).replace("\\", "/").split("/")[-1] == script):
            _add(out, e["check"], e)
    return out


def most_failing_first(names: list, history: dict[str, tuple[int, str]]) -> list:
    """`names` with those in `history` first: the highest count, then the more recent failure, then the order they
    had; the others after them, in the order they had. Names the history has and the list has not are ignored."""
    def key(i):
        count, last = history[names[i]]
        return (-count, [-ord(c) for c in last], i)
    hit = sorted((i for i, n in enumerate(names) if n in history), key=key)
    return [names[i] for i in hit] + [n for n in names if n not in history]


def run_order(ids: list[str], largest_first: bool, history: dict[str, tuple[int, str]] | None = None) -> list[int]:
    """Indices of `ids` in the order they start: as before (largest files first, ties in collection order, the
    way xdist's loadfile scheduler starts them, when `largest_first`), then the last tenth rotated to the front,
    then the files in `history` (file -> (count, last seen)) in front of those, the most failures first."""
    files = groups(ids)
    if largest_first:
        files = sorted(files, key=lambda g: -len(g))  # stable, the same sort xdist does
    total, taken, cut = len(ids), 0, len(files)
    while cut > 0 and taken * SHARE < total:
        cut -= 1
        taken += len(files[cut])
    files = files[cut:] + files[:cut]
    if history:
        by_name = {file_of(ids[g[0]]): g for g in files}
        files = [by_name[n] for n in most_failing_first(list(by_name), history)]
    return [i for g in files for i in g]


def failure_line(nodeid: str, when: str, longrepr: str) -> str:
    """One line for a test that just failed: its id and the first line of the error ("E   ..." in pytest's report)."""
    why = next((ln[1:].strip() for ln in str(longrepr or "").splitlines() if ln.startswith("E ") and ln[1:].strip()), "")
    where = "" if when == "call" else f" ({when})"
    return f"FAILED so far: {nodeid}{where}" + (f" - {why[:300]}" if why else "")


def github_error(line: str) -> str:
    """The same line as a GitHub Actions annotation: the run's page shows it while the job is still running."""
    text = line.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")
    return f"::error title=A test failed (the run goes on)::{text}"
