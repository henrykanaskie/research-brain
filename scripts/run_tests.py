"""Run tests fast: in parallel (pytest-xdist, one test file per worker, so a file's server and browser are shared by
its tests), then the few timing tests on their own, since they measure speed and a busy machine would fail them.

    python scripts/run_tests.py                     # everything
    python scripts/run_tests.py tests/test_api.py   # some files
    python scripts/run_tests.py -n 4 -- -x          # 4 workers; pytest arguments after --

RB_TEST_WORKERS sets the default number of workers ("auto": half the CPUs, at most 8: each runs a server and a
browser). scripts/test_changed.py
runs only the tests a change can reach, the same way.

A full run starts with the files that failed most in the latest CI and release runs (tests/failure_history.json,
rebuilt by scripts/failure_history.py), then the files that used to run in its last tenth, then the rest in their
old order (tests/suite_order.py, applied by tests/conftest.py). The timing tests run last, unless one of their
files is among the ten that failed most: then they run first (as with TIMING_FIRST), so its result comes in the
first minutes too.
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TIMING_FIRST = False  # True: the timing tests (alone) always before the parallel tests instead of after them
TIMING_TOP = 10  # a timing file among this many most-failing files: the timing tests run first


def timing_first(targets: list[str]) -> bool:
    """The timing tests go before the parallel ones when TIMING_FIRST says so, or when this is a full run and one of
    the TIMING_TOP files that failed most in the latest runs (tests/failure_history.json) is a timing file."""
    if TIMING_FIRST:
        return True
    try:
        if str(ROOT / "tests") not in sys.path:
            sys.path.insert(0, str(ROOT / "tests"))
        import suite_order
        if not suite_order.is_full_run(list(targets), ROOT, ROOT / "tests"):
            return False
        history = suite_order.load_history()
        top = suite_order.most_failing_first(list(history), history)
        top = [f for f in top if (ROOT / f).is_file()][:TIMING_TOP]
        return any("pytest.mark.timing" in (ROOT / f).read_text(encoding="utf-8") for f in top)
    except Exception:  # noqa: BLE001  the order is a convenience: never a reason not to run the tests
        return False


def workers(n: str) -> str:
    if n == "auto":
        return str(max(1, min(8, (os.cpu_count() or 2) // 2)))  # each worker runs a server and a browser
    return n


def run(targets: list[str], n: str = "auto", extra: list[str] | None = None) -> int:
    """Parallel run of `targets` without the timing tests, then the timing tests alone. The exit code of the
    worse of the two (5, nothing collected, counts as success)."""
    extra = list(extra or [])
    n = workers(n)
    try:
        import xdist  # noqa: F401
        par = ["-n", n, "--dist", "loadfile"] if n not in ("0", "1") else []
    except ImportError:
        par = []
    base = [sys.executable, "-m", "pytest", "-q", *targets]
    if not par:
        print("$ pytest " + " ".join(base[3:] + extra), flush=True)
        return subprocess.call(base + extra, cwd=ROOT)
    parallel = (base + ["-m", "not timing", *par, *extra], "")
    timing = (base + ["-m", "timing", *extra], "   (timing tests, alone)")
    codes = []
    for cmd, note in (timing, parallel) if timing_first(targets) else (parallel, timing):
        print("$ pytest " + " ".join(cmd[3:]) + note, flush=True)
        codes.append(subprocess.call(cmd, cwd=ROOT))
    codes = [c for c in codes if c not in (0, 5)]
    return codes[0] if codes else 0


def main() -> int:
    argv = sys.argv[1:]
    extra = argv[argv.index("--") + 1:] if "--" in argv else []
    argv = argv[:argv.index("--")] if "--" in argv else argv
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("targets", nargs="*", default=["tests"])
    ap.add_argument("-n", default=os.environ.get("RB_TEST_WORKERS", "auto"))
    a = ap.parse_args(argv)
    return run(a.targets or ["tests"], a.n, extra)


if __name__ == "__main__":
    sys.exit(main())
