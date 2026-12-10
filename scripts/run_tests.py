"""Run tests fast in parallel (pytest-xdist, one test file per worker).

    python scripts/run_tests.py                     # everything
    python scripts/run_tests.py tests/test_api.py   # specific files
    python scripts/run_tests.py -n 4 -- -x          # 4 workers; extra pytest args after --
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def workers(n: str) -> str:
    if n == "auto":
        return str(max(1, min(8, (os.cpu_count() or 2) // 2)))
    return n


def run(targets: list[str], n: str = "auto", extra: list[str] | None = None) -> int:
    extra = list(extra or [])
    n = workers(n)
    try:
        import xdist  # noqa: F401
        par = ["-n", n, "--dist", "loadfile"] if n not in ("0", "1") else []
    except ImportError:
        par = []
    base = [sys.executable, "-m", "pytest", "-q", *targets]
    first = base + ["-m", "not timing", *par, *extra] if par else base + extra
    print("$ pytest " + " ".join(first[3:]), flush=True)
    code = subprocess.call(first, cwd=ROOT)
    if not par:
        return code
    second = base + ["-m", "timing", *extra]
    print("$ pytest " + " ".join(second[3:]) + "   (timing tests, alone)", flush=True)
    code2 = subprocess.call(second, cwd=ROOT)
    codes = [c for c in (code, code2) if c not in (0, 5)]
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
