"""The order of a full test run (owner, 2026-12-09 and 2026-12-10): "put whatever tests have failed the most in
decreasing order from beginning to end", and "if the windows tests are the main failure, they should run first". The
files that failed most in the CI and release runs of the last 30 days go first, most failures first, and on each CI
job those that failed most on that job; then the files that used to run in the last tenth of the run; then every
other file in the order it had. A failure used to show after a 15 to 40 minute wait; now the likeliest ones show
first.

The rule, used by tests/conftest.py on every full run (no file or folder below tests/ named):
1. The order the run had: pytest-xdist with --dist loadfile (scripts/run_tests.py, CI) starts the files with the
   most tests first, ties in collection order; without xdist, or with --no-loadscope-reorder, collection order.
2. Whole files are taken from the end of that order until they hold at least a tenth of the run's tests, and
   are moved, in the same order, to the front.
3. The files named in tests/failure_history.json (written by scripts/failure_history.py from the logs) are moved in
   front of all that, by their scores there (a failure of the last 7 days weighs 2, of the last 30 days 1): first by
   the score on this job (job_here: the CI job, from GitHub's GITHUB_JOB and RUNNER_OS, or RB_TEST_JOB), then by the
   score on this platform (platform_here: linux, windows or mac, or RB_TEST_PLATFORM), then by the score anywhere,
   then the more recent failure, then the order of step 2. So on the Windows job a file that failed on Windows runs
   before one that failed more often on Linux only, and on a developer's Mac the files that failed on a Mac (the
   macOS platforms job, or the hand-kept "local" list) go first. A missing or broken history file changes nothing
   (steps 1 and 2 alone), and so does a file named there that is not in the run. A history of the first shape
   (count and last seen only) is read as before.
A file's tests stay together and in their own order (a worker shares one server and one browser across a file).
A run of some files keeps its natural order. RB_TEST_ORDER=natural turns the rule off, RB_TEST_ORDER=rotated
forces it on, and RB_TEST_HISTORY names another history file (for trying an order out). The scripts that drive the
installed app (tests/windows_update.py and the like) take the order of their independent checks from the same
history, through most_failing_first below.
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

TESTS = Path(__file__).resolve().parent
SHARE = 10  # the last 1/SHARE of the tests goes first
HISTORY = TESTS / "failure_history.json"
JOBS = {"pytest": "linux"}  # GITHUB_JOB -> the job's name in the history, where they differ
RUNNERS = {"Linux": "ubuntu", "Windows": "windows", "macOS": "mac"}  # RUNNER_OS -> the platform in a job's name
MATRIX_JOBS = ("platforms", "antigravity")  # jobs named with their platform in the history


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


def platform_here() -> str:
    """linux, windows or mac: RB_TEST_PLATFORM, else this computer's."""
    given = os.environ.get("RB_TEST_PLATFORM", "").strip().lower()
    if given:
        return given
    return "windows" if sys.platform.startswith("win") else "mac" if sys.platform == "darwin" else "linux"


def job_here() -> str:
    """The CI job this run is, named as tests/failure_history.json names it ("linux" for the pytest job, "windows",
    "platforms mac", "antigravity windows", ...): RB_TEST_JOB, else from GitHub's GITHUB_JOB and RUNNER_OS; "" off
    GitHub (a developer's computer)."""
    given = os.environ.get("RB_TEST_JOB", "").strip()
    if given:
        return given
    job = os.environ.get("GITHUB_JOB", "").strip()
    if job in MATRIX_JOBS:
        return f"{job} {RUNNERS.get(os.environ.get('RUNNER_OS', ''), '')}".strip()
    return JOBS.get(job, job)


def _entries(path: Path | None) -> dict:
    try:
        data = json.loads(Path(path or os.environ.get("RB_TEST_HISTORY") or HISTORY).read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _int(v) -> int | None:
    return v if isinstance(v, int) and not isinstance(v, bool) else None


def _add(out: dict, key, e: dict, rank: tuple | None = None) -> None:
    count, last = _int(e.get("count")), e.get("last") or ""
    if count is None or count <= 0 or not isinstance(last, str):
        return
    rank = (count,) if rank is None else rank
    was = out.get(key)
    if was is not None and len(was[0]) == len(rank):
        rank = tuple(x + y for x, y in zip(was[0], rank))
    out[key] = (rank, max(was[1], last) if was else last)


def _part(e: dict, name: str) -> dict:
    got = e.get(name)
    return got if isinstance(got, dict) else {}


def load_history(path: Path | None = None, job: str | None = None, platform: str | None = None) -> dict[str, tuple]:
    """Test file ("tests/e2e/test_x.py") -> (rank, when last), the higher rank first. From a history with scores
    (version 2): rank = (score on `job`, score on `platform`, score anywhere), job and platform this run's unless
    given. From one of the first shape: rank = (times it failed,), its "files" and "local" lists added up. Anything
    missing, unreadable or of another shape: no entry (an empty dict changes no order)."""
    out: dict[str, tuple] = {}
    data = _entries(path)
    if data.get("version") == 2:  # the "local" list is already counted in the scores
        job = job_here() if job is None else job
        platform = platform_here() if platform is None else platform
        rows = data.get("files")
        for e in rows if isinstance(rows, list) else []:
            score = _int(e.get("score")) if isinstance(e, dict) else None
            if score is None or score <= 0 or not isinstance(e.get("file"), str):
                continue
            rank = (_int(_part(e, "job_scores").get(job)) or 0, _int(_part(e, "platform_scores").get(platform)) or 0,
                    score)
            _add(out, e["file"].replace("\\", "/"), e, rank)
        return out
    for part in ("files", "local"):
        rows = data.get(part)
        for e in rows if isinstance(rows, list) else []:
            if isinstance(e, dict) and isinstance(e.get("file"), str):
                _add(out, e["file"].replace("\\", "/"), e)
    return out


def check_history(script: str, path: Path | None = None) -> dict[str, tuple]:
    """Check name -> ((score, or times it failed),  when last) for one installed-app script ("windows_update.py")."""
    out: dict[str, tuple] = {}
    rows = _entries(path).get("checks")
    for e in rows if isinstance(rows, list) else []:
        if (isinstance(e, dict) and isinstance(e.get("check"), str)
                and str(e.get("script", "")).replace("\\", "/").split("/")[-1] == script):
            score = _int(e.get("score"))
            _add(out, e["check"], e, (score,) if score is not None and score > 0 else None)
    return out


def most_failing_first(names: list, history: dict[str, tuple]) -> list:
    """`names` with those in `history` first: the highest rank (a number, or a tuple compared from its first number),
    then the more recent failure, then the order they had; the others after them, in the order they had. Names the
    history has and the list has not are ignored."""
    def key(i):
        rank, last = history[names[i]]
        rank = rank if isinstance(rank, tuple) else (rank,)
        return (tuple(-x for x in rank), [-ord(c) for c in last], i)
    hit = sorted((i for i, n in enumerate(names) if n in history), key=key)
    return [names[i] for i in hit] + [n for n in names if n not in history]


def run_order(ids: list[str], largest_first: bool, history: dict[str, tuple] | None = None) -> list[int]:
    """Indices of `ids` in the order they start: as before (largest files first, ties in collection order, the
    way xdist's loadfile scheduler starts them, when `largest_first`), then the last tenth rotated to the front,
    then the files in `history` (file -> (rank, last seen), load_history) in front of those, the highest first."""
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


def first_files(ids: list[str], order: list[int], n: int = 10) -> list[str]:
    """The first `n` files of a run in the order they start (said at the start of a full run)."""
    out: list[str] = []
    for i in order:
        f = file_of(ids[i])
        if f not in out:
            out.append(f)
            if len(out) == n:
                break
    return out


def failure_line(nodeid: str, when: str, longrepr: str) -> str:
    """One line for a test that just failed: its id and the first line of the error ("E   ..." in pytest's report)."""
    why = next((ln[1:].strip() for ln in str(longrepr or "").splitlines() if ln.startswith("E ") and ln[1:].strip()), "")
    where = "" if when == "call" else f" ({when})"
    return f"FAILED so far: {nodeid}{where}" + (f" - {why[:300]}" if why else "")


def github_error(line: str) -> str:
    """The same line as a GitHub Actions annotation: the run's page shows it while the job is still running."""
    text = line.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")
    return f"::error title=A test failed (the run goes on)::{text}"
