"""scripts/run_tests.py, the rule for unreliable browser tests: a browser test that failed is run once more in a fresh
process at the end; passing then, the run passes and the test is reported as INTERMITTENT (log line, GitHub warning,
its first failure in the job summary); failing twice, the run fails. Nothing else is ever run again.

The runs here are real pytest runs (two xdist workers) of a small made-up project carrying this repository's own
tests/conftest.py, which records each result for the rerun."""
from __future__ import annotations

import importlib.util
import shutil
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent

FLAKY = '''
from pathlib import Path
def test_flaky():
    mark = Path(__file__).with_name("ran-once")
    if not mark.exists():
        mark.write_text("1")
        raise AssertionError("the first run fails on purpose: unique-first-failure-text")
'''
ALWAYS = '''
def test_always():
    assert 1 == 2, "this one fails every time"
'''
PLAIN_FAIL = '''
def test_plain():
    assert False, "a non-browser test failed"
'''
TIMING_FAIL = '''
import pytest
pytestmark = pytest.mark.timing
def test_slow():
    assert False, "too slow"
'''


def _rt():
    spec = importlib.util.spec_from_file_location("rb_run_tests_rerun", ROOT / "scripts" / "run_tests.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture
def project(tmp_path, monkeypatch):
    t = tmp_path / "tests"
    (t / "e2e").mkdir(parents=True)
    for f in ("conftest.py", "suite_order.py", "rb_testserver.py"):
        shutil.copy(ROOT / "tests" / f, t / f)
    (t / "test_plain_ok.py").write_text("def test_ok():\n    pass\n", encoding="utf-8")
    (t / "e2e" / "test_fine_e2e.py").write_text("def test_fine():\n    pass\n", encoding="utf-8")
    rt = _rt()
    monkeypatch.setattr(rt, "ROOT", tmp_path)
    monkeypatch.setenv("RB_RERUN_BROWSER", "1")
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(tmp_path / "summary.md"))
    monkeypatch.setenv("RB_TEST_ORDER", "natural")
    monkeypatch.delenv("RB_RESULTS_FILE", raising=False)
    return rt, tmp_path


def _run(rt, root, capfd):
    code = rt.run(["tests"], "2", ["-p", "no:cacheprovider"])
    out = capfd.readouterr().out
    summary = (root / "summary.md").read_text(encoding="utf-8") if (root / "summary.md").exists() else ""
    return code, out, summary


def test_a_browser_test_that_passes_the_second_time_passes_the_run_and_is_reported(project, capfd):
    rt, root = project
    (root / "tests" / "e2e" / "test_flaky_e2e.py").write_text(FLAKY, encoding="utf-8")
    code, out, summary = _run(rt, root, capfd)
    assert code == 0, out
    line = "INTERMITTENT: tests/e2e/test_flaky_e2e.py::test_flaky failed once, passed on rerun"
    assert line in out
    assert ("::warning::INTERMITTENT: tests/e2e/test_flaky_e2e.py::test_flaky - AssertionError: the first run fails on "
            "purpose: unique-first-failure-text") in out.splitlines()
    assert "unique-first-failure-text" in out  # the first failure in full stays in the log
    assert "INTERMITTENT: `tests/e2e/test_flaky_e2e.py::test_flaky` failed once, passed on rerun" in summary
    assert "unique-first-failure-text" in summary  # and in the job's summary
    assert "FAILED so far: tests/e2e/test_flaky_e2e.py::test_flaky" in out


def test_a_browser_test_that_fails_twice_fails_the_run(project, capfd):
    rt, root = project
    (root / "tests" / "e2e" / "test_flaky_e2e.py").write_text(FLAKY, encoding="utf-8")
    (root / "tests" / "e2e" / "test_always_e2e.py").write_text(ALWAYS, encoding="utf-8")
    code, out, summary = _run(rt, root, capfd)
    assert code == 1
    assert "FAILED twice: tests/e2e/test_always_e2e.py::test_always" in out
    assert "::error title=FAILED twice::" in out
    assert "INTERMITTENT: tests/e2e/test_flaky_e2e.py::test_flaky failed once, passed on rerun" in out
    assert "FAILED twice: `tests/e2e/test_always_e2e.py::test_always`" in summary


def test_a_failed_non_browser_test_means_nothing_is_run_again(project, capfd):
    rt, root = project
    (root / "tests" / "e2e" / "test_flaky_e2e.py").write_text(FLAKY, encoding="utf-8")
    (root / "tests" / "test_plain_fail.py").write_text(PLAIN_FAIL, encoding="utf-8")
    code, out, _ = _run(rt, root, capfd)
    assert code == 1
    assert "No browser test is run again: a test outside tests/e2e/ failed (tests/test_plain_fail.py::test_plain)" in out
    assert "INTERMITTENT" not in out


def test_the_timing_tests_are_never_run_again(project, capfd):
    rt, root = project
    (root / "tests" / "e2e" / "test_speed_e2e.py").write_text(TIMING_FAIL, encoding="utf-8")
    code, out, _ = _run(rt, root, capfd)
    assert code == 1
    assert "Running again" not in out and "INTERMITTENT" not in out


def test_off_without_ci_or_the_switch(project, capfd, monkeypatch):
    rt, root = project
    monkeypatch.setenv("RB_RERUN_BROWSER", "0")
    (root / "tests" / "e2e" / "test_flaky_e2e.py").write_text(FLAKY, encoding="utf-8")
    code, out, _ = _run(rt, root, capfd)
    assert code == 1 and "Running again" not in out
    monkeypatch.delenv("RB_RERUN_BROWSER")
    monkeypatch.delenv("GITHUB_ACTIONS")
    assert rt.rerun_on() is False
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    assert rt.rerun_on() is True


def test_when_a_failure_is_not_run_again():
    rt = _rt()
    one = {"tests/e2e/test_a.py::test_a[webkit]": "E   boom"}
    assert rt.why_not_rerun(1, one) == ""
    assert "pytest ended with 2" in rt.why_not_rerun(2, one)  # interrupted, a collection error: never a flake
    assert "no failed test was recorded" in rt.why_not_rerun(1, {})
    many = {f"tests/e2e/test_{i}.py::test_x": "" for i in range(rt.RERUN_MAX + 1)}
    assert "more than" in rt.why_not_rerun(1, many)
    assert rt.why_not_rerun(1, dict(list(many.items())[:rt.RERUN_MAX])) == ""
    assert "outside" in rt.why_not_rerun(1, {**one, "tests/test_api.py::test_b": ""})
    # results as tests/conftest.py writes them: a teardown failure after a passed call is not a pass
    res = [{"nodeid": "a", "when": "call", "outcome": "passed"}, {"nodeid": "a", "when": "teardown", "outcome": "failed",
                                                                  "longrepr": "E x"},
           {"nodeid": "b", "when": "call", "outcome": "passed"}]
    assert rt.passed_tests(res) == {"b"} and rt.failed_tests(res) == {"a": "E x"}


ORDERED = '''
from pathlib import Path
STATE = []
def test_first():
    STATE.append("set up by the first test")
def test_second_needs_the_first():
    assert STATE, "run alone, this test always fails: it needs test_first"
    mark = Path(__file__).with_name("ran-once")
    if not mark.exists():
        mark.write_text("1")
        raise AssertionError("the first run fails on purpose")
'''


def test_a_failed_test_is_run_again_with_its_whole_file_in_order(project, capfd):
    rt, root = project
    (root / "tests" / "e2e" / "test_ordered_e2e.py").write_text(ORDERED, encoding="utf-8")
    code, out, _ = _run(rt, root, capfd)
    assert code == 0, out
    assert "INTERMITTENT: tests/e2e/test_ordered_e2e.py::test_second_needs_the_first failed once, passed on rerun" in out
    assert "INTERMITTENT: tests/e2e/test_ordered_e2e.py::test_first" not in out  # only the failed tests are judged
