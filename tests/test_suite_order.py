"""The order of a full run (tests/suite_order.py): the files of the last tenth go first, the rest keep their order."""
from __future__ import annotations

from pathlib import Path

import suite_order
from suite_order import is_full_run, run_order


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
