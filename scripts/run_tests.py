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

THE RULE FOR UNRELIABLE BROWSER TESTS (on GitHub Actions, or anywhere with RB_RERUN_BROWSER=1; RB_RERUN_BROWSER=0
turns it off): when the parallel run failed only on browser tests (tests/e2e), at most RERUN_MAX of them, those tests
are run again once, at the end, in a fresh pytest process, each with the whole of its file in the file's order (a
test may need what the tests before it in its file did). If every one of them passes the second time, the run
passes and each is reported loudly: the line "INTERMITTENT: <test> failed once, passed on rerun" in the log, the
GitHub annotation "::warning::INTERMITTENT: <test> - <first line of its first failure>" (the form
scripts/failure_history.py reads from the logs, counting it as a failure of its file for the order of a full run),
and the test's first failure in full in the job's summary (its full report is in the log too, under FAILURES).
scripts/main_status.py shows the intermittent tests of a commit, and a test tests/failure_history.json counts as
intermittent more than twice as "needs fixing". A test that fails twice is a
real failure. Nothing else is run again: a failed test outside tests/e2e, the timing tests, more than RERUN_MAX
failures, or a run that ended for another reason than failed tests fail the job as before. The second run is a fresh
process because a browser test file shares one server and one browser: nothing the first run left behind is reused.
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TIMING_FIRST = False  # True: the timing tests (alone) always before the parallel tests instead of after them
TIMING_TOP = 10  # a timing file among this many most-failing files: the timing tests run first
RERUN_MAX = 5  # more browser tests than this failed: something is broken, not unreliable; nothing is run again
BROWSER = "tests/e2e/"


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


# ------------------------------------------------------------------ running a browser test again (tested)
def rerun_on() -> bool:
    env = os.environ.get("RB_RERUN_BROWSER", "").strip()
    if env in ("0", "1"):
        return env == "1"
    return os.environ.get("GITHUB_ACTIONS") == "true"


def read_results(path: Path) -> list[dict]:
    """The lines tests/conftest.py wrote to RB_RESULTS_FILE (a broken line is skipped)."""
    try:
        text = Path(path).read_text(encoding="utf-8")
    except OSError:
        return []
    out = []
    for ln in text.splitlines():
        try:
            e = json.loads(ln)
        except ValueError:
            continue
        if isinstance(e, dict) and isinstance(e.get("nodeid"), str):
            out.append(e)
    return out


def failed_tests(results: list[dict]) -> dict[str, str]:
    """Test id -> its first failure's full report, in the order they failed."""
    out: dict[str, str] = {}
    for e in results:
        if e.get("outcome") == "failed" and e["nodeid"] not in out:
            out[e["nodeid"]] = str(e.get("longrepr") or "")
    return out


def passed_tests(results: list[dict]) -> set[str]:
    """Tests whose call passed and that had no failure (a teardown can still fail after a passed call)."""
    failed = set(failed_tests(results))
    return {e["nodeid"] for e in results if e.get("outcome") == "passed" and e.get("when") == "call"} - failed


def why_not_rerun(code: int, failed: dict[str, str]) -> str:
    """'' when the failed tests may be run again, else why not (said in the log)."""
    if code != 1:
        return f"pytest ended with {code}, not with failed tests"
    if not failed:
        return "no failed test was recorded"
    other = [t for t in failed if not t.replace("\\", "/").startswith(BROWSER)]
    if other:
        return f"a test outside {BROWSER} failed ({other[0]}), and those are never run again"
    if len(failed) > RERUN_MAX:
        return f"{len(failed)} browser tests failed, more than {RERUN_MAX}: that is not a flake"
    return ""


def annotation(level: str, title: str, text: str) -> str:
    text = text.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")
    return f"::{level} title={title}::{text}"


def first_line(longrepr: str) -> str:
    """The first line of the error in a pytest report ("E   ..."), or its last line when it has none."""
    lines = [ln for ln in str(longrepr or "").splitlines() if ln.strip()]
    e = next((ln[1:].strip() for ln in lines if ln.startswith("E ") and ln[1:].strip()), "")
    return (e or (lines[-1].strip() if lines else ""))[:300]


def intermittent_line(test: str, longrepr: str) -> str:
    """The one annotation line of a test that passed on its rerun, exactly:
    ::warning::INTERMITTENT: <test id> - <first line of its first failure>"""
    text = f"INTERMITTENT: {test} - {first_line(longrepr)}"
    return "::warning::" + text.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")


def summary(intermittent: dict[str, str], twice: list[str]) -> str:
    """The job summary's section (GitHub's Markdown): each test run again, with its first failure in full."""
    out = ["## Browser tests run again (scripts/run_tests.py)", ""]
    for t, rep in intermittent.items():
        out += [f"- **INTERMITTENT: `{t}` failed once, passed on rerun.**", "",
                "<details><summary>its first failure in full</summary>", "", "```text",
                rep.replace("```", "'''")[-20000:], "```", "</details>", ""]
    for t in twice:
        out += [f"- **FAILED twice: `{t}`**: a real failure (its reports are in the log).", ""]
    return "\n".join(out) + "\n"


def _say(text: str) -> None:
    print(text, flush=True)


def rerun(failed: dict[str, str], extra: list[str], say=_say, call=subprocess.call) -> int:
    """Run `failed` (browser tests: id -> first failure) again in one fresh process. 0 when every one passed."""
    fd, name = tempfile.mkstemp(prefix="rb-rerun-", suffix=".jsonl")
    os.close(fd)
    path = Path(name)
    ids = list(failed)
    # Whole files, in their own order: a browser test file shares one server and one browser, and a test may need
    # what the tests before it did (tests/e2e/test_backup_e2e.py's last test fails every time when run alone). Only
    # the tests that failed are judged by this second run.
    files = list(dict.fromkeys(t.split("::", 1)[0] for t in ids))
    cmd = [sys.executable, "-m", "pytest", "-q", *files, *extra]
    say(f"\nRunning again, once, in a fresh process, the file(s) of the {len(ids)} browser test(s) that failed:")
    for t in ids:
        say(f"  {t}")
    say("$ pytest " + " ".join(cmd[3:]))
    try:
        code = call(cmd, cwd=ROOT, env=dict(os.environ, RB_RESULTS_FILE=str(path), RB_TEST_ORDER="natural"))
        ok = passed_tests(read_results(path))
    finally:
        path.unlink(missing_ok=True)
    intermittent = {t: rep for t, rep in failed.items() if t in ok}
    twice = [t for t in ids if t not in ok]
    gh = os.environ.get("GITHUB_ACTIONS") == "true"
    for t, rep in intermittent.items():
        say(f"INTERMITTENT: {t} failed once, passed on rerun (its first failure in full: the log above, under "
            "FAILURES" + (", and this job's summary)" if gh else ")"))
        if gh:  # the form scripts/failure_history.py reads: ::warning::INTERMITTENT: <test> - <first error line>
            say(intermittent_line(t, rep))
    for t in twice:
        line = f"FAILED twice: {t} (failed again when run alone in a fresh process: a real failure)"
        say(line)
        if gh:
            say(annotation("error", "FAILED twice", line))
    where = os.environ.get("GITHUB_STEP_SUMMARY")
    if where:
        try:
            with open(where, "a", encoding="utf-8") as f:
                f.write(summary(intermittent, twice))
        except OSError:
            pass
    if twice:
        return code if code not in (0, 5) else 1
    return 0


def run(targets: list[str], n: str = "auto", extra: list[str] | None = None, call=subprocess.call) -> int:
    """Parallel run of `targets` without the timing tests, then the timing tests alone. The exit code of the
    worse of the two (5, nothing collected, counts as success). Browser tests that failed in the first of the two
    are run again once when rerun_on() (the rule above); the timing tests never are."""
    extra = list(extra or [])
    n = workers(n)
    try:
        import xdist  # noqa: F401
        par = ["-n", n, "--dist", "loadfile"] if n not in ("0", "1") else []
    except ImportError:
        par = []
    base = [sys.executable, "-m", "pytest", "-q", *targets]

    def checked(cmd: list[str], again_args: list[str]) -> int:
        if not rerun_on():
            return call(cmd, cwd=ROOT)
        fd, name = tempfile.mkstemp(prefix="rb-results-", suffix=".jsonl")
        os.close(fd)
        record = Path(name)
        try:
            code = call(cmd, cwd=ROOT, env=dict(os.environ, RB_RESULTS_FILE=str(record)))
            failed = failed_tests(read_results(record)) if code not in (0, 5) else {}
        finally:
            record.unlink(missing_ok=True)
        if code in (0, 5):
            return code
        why = why_not_rerun(code, failed)
        if why:
            _say(f"\nNo browser test is run again: {why}.")
            return code
        return rerun(failed, again_args, call=call)

    if not par:  # one process, timing tests among the rest: nothing is run again (CI always runs in parallel)
        print("$ pytest " + " ".join(base[3:] + extra), flush=True)
        return call(base + extra, cwd=ROOT)
    parallel = (base + ["-m", "not timing", *par, *extra], "")
    timing = (base + ["-m", "timing", *extra], "   (timing tests, alone)")
    codes = []
    for cmd, note in (timing, parallel) if timing_first(targets) else (parallel, timing):
        print("$ pytest " + " ".join(cmd[3:]) + note, flush=True)
        codes.append(checked(cmd, ["-m", "not timing", *extra]) if cmd is parallel[0] else call(cmd, cwd=ROOT))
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
