"""The order of a full run (tests/suite_order.py): the files that failed most in the latest runs go first, then the
files of the last tenth, and the rest keep their order."""
from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import suite_order
from suite_order import check_history, is_full_run, load_history, most_failing_first, run_order


def ids(spec):
    """[("a", 3), ("b", 1)] -> ["a.py::t0", "a.py::t1", "a.py::t2", "b.py::t0"]"""
    return [f"{f}.py::t{i}" for f, n in spec for i in range(n)]


def files(order, nodeids):
    out = []
    for i in order:
        f = nodeids[i].split(".py")[0]
        if not out or out[-1] != f:
            out.append(f)
    return out


def test_the_last_tenth_by_tests_goes_first_and_the_rest_keeps_its_order():
    spec = [("a", 30), ("b", 25), ("c", 20), ("d", 15), ("e", 4), ("f", 3), ("g", 2), ("h", 1)]  # 100 tests
    n = ids(spec)
    order = run_order(n, largest_first=False)
    assert sorted(order) == list(range(len(n)))  # the same tests, each once
    assert files(order, n) == ["e", "f", "g", "h", "a", "b", "c", "d"]  # e..h hold 10 of 100
    assert [n[i] for i in order][:4] == ["e.py::t0", "e.py::t1", "e.py::t2", "e.py::t3"]  # a file's own order


def test_whole_files_move_until_a_tenth_is_reached():
    n = ids([("a", 50), ("b", 41), ("c", 5), ("d", 4)])  # d alone is 4%, c and d 9%, b too: 50%
    assert files(run_order(n, False), n) == ["b", "c", "d", "a"]


def test_under_xdist_the_old_order_is_largest_file_first_as_its_scheduler_had_it():
    n = ids([("a", 2), ("b", 9), ("c", 1), ("d", 9), ("e", 3)])  # largest first, ties keep collection order
    assert files(run_order(n, largest_first=True), n) == ["a", "c", "b", "d", "e"]  # a and c: 3 of 24


def test_interleaved_ids_keep_each_file_together():
    n = ["a.py::t0", "b.py::t0", "a.py::t1"] + [f"c.py::t{i}" for i in range(20)]
    order = run_order(n, False)
    assert sorted(order) == list(range(len(n)))
    assert [n[i] for i in order][20:] == ["a.py::t0", "a.py::t1", "b.py::t0"]  # c (20 of 23) moved first


def test_one_file_or_none_stays_as_it_is():
    assert run_order([], False) == []
    n = ids([("a", 7)])
    assert run_order(n, True) == list(range(7))


def test_only_a_run_of_the_whole_tests_folder_is_rotated(monkeypatch, tmp_path):
    monkeypatch.delenv("RB_TEST_ORDER", raising=False)
    root = tmp_path
    tests = root / "tests"
    (tests / "e2e").mkdir(parents=True)
    assert is_full_run(["tests"], root, tests)
    assert is_full_run([str(tests)], root, tests)
    assert is_full_run([], root, tests)  # pytest with no arguments
    assert is_full_run([str(root)], root, tests)
    assert not is_full_run(["tests/test_api.py"], root, tests)
    assert not is_full_run(["tests/e2e"], root, tests)
    assert not is_full_run(["tests", "tests/test_api.py::test_x"], root, tests)
    monkeypatch.setenv("RB_TEST_ORDER", "natural")
    assert not is_full_run(["tests"], root, tests)
    monkeypatch.setenv("RB_TEST_ORDER", "rotated")
    assert is_full_run(["tests/test_api.py"], root, tests)


def test_this_run_names_the_right_folder():
    assert suite_order.TESTS == Path(__file__).resolve().parent


# ---------------------------------------------------------------- the files that failed most go first
SPEC = [("a", 30), ("b", 25), ("c", 20), ("d", 15), ("e", 4), ("f", 3), ("g", 2), ("h", 1)]  # e..h: the last tenth


def test_the_files_that_failed_most_go_first_in_decreasing_order_then_the_order_it_had():
    n = ids(SPEC)
    history = {"c.py": (5, "2026-12-01"), "g.py": (9, "2026-11-30"), "a.py": (1, "2026-12-09")}
    order = run_order(n, False, history)
    assert sorted(order) == list(range(len(n)))  # the same tests, each once
    assert files(order, n) == ["g", "c", "a", "e", "f", "h", "b", "d"]
    assert [n[i] for i in order][:2] == ["g.py::t0", "g.py::t1"]  # a file's tests together, in their own order
    assert run_order(n, False, {}) == run_order(n, False) == run_order(n, False, None)  # no history: as before


def test_a_tie_goes_to_the_more_recent_failure_and_then_to_the_order_it_had():
    n = ids(SPEC)
    history = {"b.py": (3, "2026-12-01T10:00:00Z"), "d.py": (3, "2026-12-09T10:00:00Z"),
               "f.py": (3, "2026-12-01T10:00:00Z"), "a.py": (3, "2026-12-01T10:00:00Z")}
    # d is the most recent; f, a and b tie on both, and keep the order they had (f in the first tenth, then a, b)
    assert files(run_order(n, False, history), n) == ["d", "f", "a", "b", "e", "g", "h", "c"]


def test_a_file_in_the_history_that_is_not_in_the_run_is_ignored():
    n = ids(SPEC)
    history = {"gone.py": (50, "2026-12-09"), "tests/e2e/test_removed.py": (7, "2026-12-09"), "b.py": (1, "")}
    order = run_order(n, False, history)
    assert sorted(order) == list(range(len(n)))
    assert files(order, n) == ["b", "e", "f", "g", "h", "a", "c", "d"]


def test_under_xdist_the_history_comes_before_its_largest_first_order():
    n = ids([("a", 2), ("b", 9), ("c", 1), ("d", 9), ("e", 3)])
    assert files(run_order(n, True, {"d.py": (2, "x"), "c.py": (4, "x")}), n) == ["c", "d", "a", "b", "e"]


def test_the_history_file_is_read_and_a_missing_or_broken_one_means_no_history(tmp_path):
    p = tmp_path / "failure_history.json"
    assert load_history(p) == {}  # missing
    for broken in ("", "{not json", "[1, 2]", '"text"', '{"files": 7}', '{"files": [3, "x", {"file": 5, "count": 1}]}',
                   '{"files": [{"file": "a.py", "count": "many"}, {"file": "b.py", "count": 0}, {"file": "c.py"},'
                   ' {"file": "d.py", "count": true}, {"file": "e.py", "count": -2}, {"file": "f.py", "count": 1, "last": 3}]}'):
        p.write_text(broken, encoding="utf-8")
        assert load_history(p) == {}, broken
    p.write_bytes(b"\xff\xfe\x00broken")
    assert load_history(p) == {}
    p.write_text(json.dumps({"files": [{"file": "tests/a.py", "count": 3, "last": "2026-12-01"},
                                       {"file": "tests\\e2e\\b.py", "count": 1}],
                             "local": [{"file": "tests/a.py", "count": 2, "last": "2026-12-09", "note": "seen here"}],
                             "checks": [{"script": "tests/windows_update.py", "check": "updates", "count": 4, "last": "x"},
                                        {"script": "tests/windows_speed.py", "check": "opens", "count": 2, "last": "y"}]}),
                 encoding="utf-8")
    assert load_history(p) == {"tests/a.py": ((5,), "2026-12-09"), "tests/e2e/b.py": ((1,), "")}  # local ones count too
    assert check_history("windows_update.py", p) == {"updates": ((4,), "x")}
    assert check_history("mac_update.py", p) == {}


V2 = {"version": 2, "files": [
    # failed most, on Linux only
    {"file": "a.py", "count": 9, "score": 18, "last": "2026-12-09", "job_scores": {"linux": 18}, "platform_scores": {"linux": 18}},
    # on the Windows job
    {"file": "b.py", "count": 2, "score": 3, "last": "2026-12-08", "job_scores": {"windows": 3}, "platform_scores": {"windows": 3}},
    # on Windows, in the platforms job; and on a Mac (the hand-kept list)
    {"file": "c.py", "count": 3, "score": 5, "last": "2026-12-01",
     "job_scores": {"platforms windows": 1, "local": 4}, "platform_scores": {"windows": 1, "mac": 4}},
    {"file": "d.py", "count": 1, "score": 0, "last": "2026-11-01"},  # out of the window: not counted
    {"file": "e.py", "count": 1, "score": "x", "last": "2026-12-01"}, "garbage"],
    "checks": [{"script": "tests/windows_update.py", "check": "updates", "count": 4, "score": 7, "last": "x"},
               {"script": "tests/windows_update.py", "check": "opens", "count": 5, "score": 5, "last": "x"}]}


def test_each_job_runs_first_what_failed_on_that_job_then_on_its_platform_then_anywhere(tmp_path):
    p = tmp_path / "failure_history.json"
    p.write_text(json.dumps(V2), encoding="utf-8")
    n = ids([("a", 3), ("b", 3), ("c", 3), ("d", 3), ("e", 3), ("f", 40)])
    order = lambda job, platform: files(run_order(n, False, load_history(p, job, platform)), n)  # noqa: E731
    assert order("windows", "windows") == ["b", "c", "a", "f", "d", "e"]  # the Windows job: its own first
    assert order("platforms windows", "windows") == ["c", "b", "a", "f", "d", "e"]
    assert order("linux", "linux") == ["a", "c", "b", "f", "d", "e"]  # then by the score anywhere
    assert order("", "mac") == ["c", "a", "b", "f", "d", "e"]  # a developer's Mac: the Mac failures first
    assert load_history(p, "windows", "windows")["b.py"] == ((3, 3, 3), "2026-12-08")
    assert check_history("windows_update.py", p) == {"updates": ((7,), "x"), "opens": ((5,), "x")}  # by score


def test_the_job_and_platform_of_a_run_come_from_githubs_environment(monkeypatch):
    for k in ("RB_TEST_JOB", "RB_TEST_PLATFORM", "GITHUB_JOB", "RUNNER_OS"):
        monkeypatch.delenv(k, raising=False)
    assert suite_order.job_here() == ""
    assert suite_order.platform_here() == {"win32": "windows", "darwin": "mac"}.get(sys.platform, "linux")
    for job, runner, want in (("pytest", "Linux", "linux"), ("windows", "Windows", "windows"),
                              ("platforms", "macOS", "platforms mac"), ("platforms", "Windows", "platforms windows"),
                              ("platforms", "Linux", "platforms ubuntu"), ("antigravity", "Windows", "antigravity windows")):
        monkeypatch.setenv("GITHUB_JOB", job)
        monkeypatch.setenv("RUNNER_OS", runner)
        assert suite_order.job_here() == want
    monkeypatch.setenv("RB_TEST_JOB", "windows")
    monkeypatch.setenv("RB_TEST_PLATFORM", "Windows")
    assert (suite_order.job_here(), suite_order.platform_here()) == ("windows", "windows")


def test_the_first_files_of_a_run_are_said_in_order():
    n = ids([("a", 2), ("b", 1), ("c", 3)])
    assert suite_order.first_files(n, [3, 4, 5, 2, 0, 1], 2) == ["c.py", "b.py"]
    assert suite_order.first_files(n, list(range(6))) == ["a.py", "b.py", "c.py"]


def test_most_failing_first_keeps_every_name_once():
    names = ["one", "two", "three", "four"]
    got = most_failing_first(names, {"three": (2, "b"), "four": (2, "c"), "zero": (9, "z")})
    assert got == ["four", "three", "one", "two"] and names == ["one", "two", "three", "four"]
    assert most_failing_first(names, {}) == names


def test_the_history_in_the_repository_is_well_formed_and_names_test_files():
    data = json.loads(suite_order.HISTORY.read_text(encoding="utf-8"))
    assert data["version"] == 2 and data["window"]["runs"] > 0 and data["files"] and data["tests"]
    scores = [e["score"] for e in data["files"]]
    assert scores == sorted(scores, reverse=True) and all(c > 0 for c in scores)
    assert all(e["file"].startswith("tests/") and e["file"].endswith(".py") for e in data["files"] + data["local"])
    assert all(e["test"].startswith("tests/") and ".py::" in e["test"] for e in data["tests"])
    text = suite_order.HISTORY.read_text(encoding="utf-8")
    assert "@" not in text and "http" not in text  # names, counts and dates only: no log text, no addresses
    assert all(set(e) <= {"file", "count", "score", "intermittent", "first", "last", "jobs", "job_scores",
                          "platform_scores", "tests"} for e in data["files"])
    assert all(set(e) <= {"script", "check", "count", "score", "first", "last", "jobs"} for e in data["checks"])
    assert all(set(e) <= {"job", "run", "attempt", "workflow", "kind", "when", "step", "tests", "checks"}
               for e in data["events"])
    assert load_history() and load_history(job="windows", platform="windows")  # and the full run reads it


def _run_tests():
    spec = importlib.util.spec_from_file_location("rb_run_tests", suite_order.TESTS.parent / "scripts" / "run_tests.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_the_timing_tests_run_first_only_when_one_of_the_files_that_failed_most_is_one_of_them(monkeypatch, tmp_path):
    monkeypatch.delenv("RB_TEST_ORDER", raising=False)
    rt = _run_tests()
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_speed.py").write_text("import pytest\npytestmark = pytest.mark.timing\n", encoding="utf-8")
    (tmp_path / "tests" / "test_plain.py").write_text("def test_x():\n    pass\n", encoding="utf-8")
    monkeypatch.setattr(rt, "ROOT", tmp_path)
    hist = tmp_path / "tests" / "failure_history.json"
    monkeypatch.setattr(suite_order, "HISTORY", hist)
    path_before = list(sys.path)
    try:
        assert rt.timing_first(["tests"]) is False  # no history
        hist.write_text(json.dumps({"files": [{"file": "tests/test_speed.py", "count": 6, "last": "b"},
                                              {"file": "tests/test_plain.py", "count": 2, "last": "c"}]}), encoding="utf-8")
        assert rt.timing_first(["tests"]) is True
        assert rt.timing_first(["tests/test_speed.py"]) is False  # a run of some files keeps its order
        for i in range(rt.TIMING_TOP):
            (tmp_path / "tests" / f"test_plain{i}.py").write_text("def test_x():\n    pass\n", encoding="utf-8")
        more = [{"file": "tests/test_gone.py", "count": 99, "last": "z"}]  # a file that no longer exists is not counted
        more += [{"file": f"tests/test_plain{i}.py", "count": 9, "last": "b"} for i in range(rt.TIMING_TOP - 1)]
        speed = {"file": "tests/test_speed.py", "count": 2, "last": "c"}
        hist.write_text(json.dumps({"files": more + [speed]}), encoding="utf-8")
        assert rt.timing_first(["tests"]) is True  # the tenth of the files that failed most
        more.append({"file": f"tests/test_plain{rt.TIMING_TOP - 1}.py", "count": 9, "last": "b"})
        hist.write_text(json.dumps({"files": more + [speed]}), encoding="utf-8")
        assert rt.timing_first(["tests"]) is False  # the eleventh: the timing tests stay last
        hist.write_text("{broken", encoding="utf-8")
        assert rt.timing_first(["tests"]) is False
        monkeypatch.setattr(rt, "TIMING_FIRST", True)
        assert rt.timing_first(["tests/test_plain.py"]) is True
    finally:
        sys.path[:] = path_before


def test_a_failure_is_said_in_one_line_when_it_happens():
    rep = "    def test_x():\n>       assert out[-1] > 0.99\nE       assert 0.82 > 0.99\nE        +  where ...\n\ntests/e2e/test_x.py:84: AssertionError"
    assert suite_order.failure_line("tests/e2e/test_x.py::test_x[webkit]", "call", rep) == \
        "FAILED so far: tests/e2e/test_x.py::test_x[webkit] - assert 0.82 > 0.99"
    assert suite_order.failure_line("tests/test_y.py::test_y", "setup", "") == "FAILED so far: tests/test_y.py::test_y (setup)"
    assert suite_order.github_error("FAILED so far: a::b - 50% of\nit") == \
        "::error title=A test failed (the run goes on)::FAILED so far: a::b - 50%25 of%0Ait"
