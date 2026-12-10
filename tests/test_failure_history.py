"""scripts/failure_history.py: what it reads out of a CI log and how it counts (no network here)."""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("rb_failure_history", ROOT / "scripts" / "failure_history.py")
fh = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fh)

DEFINED = {"test_lines_travel": ["tests/e2e/test_grow_e2e.py"], "test_twice": ["tests/test_a.py", "tests/e2e/test_b.py"],
           "test_setup": ["tests/test_c.py"]}

LINUX = """\
2026-12-10T04:01:13.7027796Z ..........................s....... [100%]
2026-12-10T04:01:13.7027796Z =================================== FAILURES ===================================
2026-12-10T04:01:13.7027796Z ___________________ test_lines_travel[webkit-1] ___________________
2026-12-10T04:01:13.7027796Z [gw0] linux -- Python 3.12.16 /opt/hostedtoolcache/Python/3.12.16/x64/bin/python
2026-12-10T04:01:13.7027796Z >       assert out[-1][2] > 0.99
2026-12-10T04:01:13.7027796Z E       assert 0.8230769230769233 > 0.99
2026-12-10T04:01:13.7027796Z
2026-12-10T04:01:13.7027796Z tests/e2e/test_grow_e2e.py:84: AssertionError
2026-12-10T04:01:13.7027796Z _ test_twice[chromium] _
2026-12-10T04:01:13.7027796Z tests/rb_testserver.py:40: in wait
2026-12-10T04:01:13.7027796Z E   TimeoutError: no answer
2026-12-10T04:01:13.7027796Z tests/e2e/test_b.py:12: TimeoutError
2026-12-10T04:01:13.7027796Z ________ ERROR at setup of test_setup ________
2026-12-10T04:01:13.7027796Z E   OSError: no port
2026-12-10T04:01:13.7027796Z _ test_from_another_checkout _
2026-12-10T04:01:13.7027796Z tests/conftest.py:3: in helper
2026-12-10T04:01:13.7027796Z tests/test_new.py:9: AssertionError
2026-12-10T04:01:13.7027796Z _ test_nobody_knows _
2026-12-10T04:01:13.7027796Z E   assert 1 == 2
2026-12-10T04:01:13.7027796Z =============================== warnings summary ===============================
2026-12-10T04:01:13.7027796Z ___ test_not_in_the_failures_section ___
2026-12-10T04:01:13.7027796Z 2 failed, 3094 passed in 2180.08s
"""

WINDOWS = """\
2026-12-10T04:01:13.7Z =========================== short test summary info ============================
2026-12-10T04:01:13.7Z FAILED tests\\e2e\\test_map_e2e.py::test_a_region[chromium] - AssertionError: 3 papers outside
2026-12-10T04:01:13.7Z FAILED tests/e2e/test_map_e2e.py::test_a_region[chromium] - AssertionError: 3 papers outside
2026-12-10T04:01:13.7Z ERROR tests/test_api.py::test_start
2026-12-10T04:01:13.7Z SKIPPED [1] tests/test_voice.py:145: soundfile is not installed here
2026-12-10T04:01:13.7Z [gw1] node down: Not properly terminated
2026-12-10T04:01:13.7Z worker 'gw1' crashed while running 'tests/e2e/test_slow_e2e.py::test_hangs[webkit]'
2026-12-10T04:01:13.7Z FAILED so far: tests/e2e/test_cut_e2e.py::test_before_the_job_was_cut_off[chromium] (setup) - OSError: no port
2026-12-10T04:01:13.7Z FAILED so far: tests/e2e/test_map_e2e.py::test_a_region[chromium] - AssertionError: 3 papers outside
"""

NAMES = {"windows_update.py": ["opens while a newer release is out",
                               "a release that can't be installed here: refused with a reason, and nothing was stopped",
                               "updates"],
         "windows_speed.py": ["a library of 1,500 opens"]}

SCRIPT = """\
2026-12-10T03:30:00.0Z ##[group]Run python "$env:GITHUB_WORKSPACE\\tests\\windows_update.py" local "C:\\rb releases"
2026-12-10T03:30:01.0Z ok    opens while a newer release is out  (3.1 s)
2026-12-10T03:30:43.3Z FAIL  a release that can't be installed here: refused with a reason, and nothing was stopped: AssertionError: it never answered. app.log:
2026-12-10T03:30:43.3Z FAIL  updates: KeyError: 'watch'
2026-12-10T03:30:43.3Z FAIL  a check that was renamed since: AssertionError: no window
2026-12-10T03:39:39.4Z 3 FAILED:
2026-12-10T03:39:39.4Z   updates: KeyError: 'watch'
2026-12-10T03:40:00.0Z ##[group]Run python "$env:GITHUB_WORKSPACE\\tests\\windows_speed.py"
2026-12-10T03:45:44.8Z FAIL  a library of 1,500 opens: AssertionError: it never answered. app.log:
"""


def test_the_linux_log_has_no_summary_lines_the_failures_section_names_the_tests():
    got = fh.pytest_failures(fh.clean(LINUX), DEFINED)
    assert [(f["file"], f["test"]) for f in got] == [
        ("tests/e2e/test_grow_e2e.py", "test_lines_travel[webkit-1]"),
        ("tests/e2e/test_b.py", "test_twice[chromium]"),  # two files define it: the one in the traceback
        ("tests/test_c.py", "test_setup"),  # an error at setup
        ("tests/test_new.py", "test_from_another_checkout")]  # unknown here: the test file in its traceback
    assert got[0]["why"] == "assert 0.8230769230769233 > 0.99"


def test_summary_lines_backslashes_and_a_crashed_worker():
    got = fh.pytest_failures(fh.clean(WINDOWS), {})
    assert [(f["file"], f["test"]) for f in got] == [
        ("tests/e2e/test_map_e2e.py", "test_a_region[chromium]"),  # once, whichever slash
        ("tests/test_api.py", "test_start"),
        ("tests/e2e/test_slow_e2e.py", "test_hangs[webkit]"),
        ("tests/e2e/test_cut_e2e.py", "test_before_the_job_was_cut_off[chromium]")]  # said as it failed
    assert got[0]["why"] == "AssertionError: 3 papers outside"


def test_the_installed_app_scripts_lists_are_read_by_script_and_check_name():
    got = fh.script_failures(fh.clean(SCRIPT), NAMES)
    assert [(c["script"], c["check"]) for c in got] == [
        ("tests/windows_update.py", "a release that can't be installed here: refused with a reason, and nothing was stopped"),
        ("tests/windows_update.py", "updates"),
        ("tests/windows_update.py", "a check that was renamed since"),
        ("tests/windows_speed.py", "a library of 1,500 opens")]
    assert got[1]["why"] == "KeyError: 'watch'"


def test_the_names_of_the_checks_are_read_from_the_scripts():
    names = fh.check_names()
    assert "updates" in names["windows_update.py"] and len(names["windows_installed.py"]) > 5


def test_job_names_from_both_workflows():
    assert fh.job_kind("tests / pytest") == fh.job_kind("pytest") == "linux"
    assert fh.job_kind("tests / platforms (macos-latest, 3.12)") == "platforms mac"
    assert fh.job_kind("platforms (ubuntu-latest, 3.10)") == "platforms ubuntu"
    assert fh.job_kind("tests / windows") == "windows"
    assert fh.job_kind("tests / windows-update (windows-latest, odd)") == "windows-update windows-latest, odd"


def test_a_file_counts_once_per_job_and_a_test_whatever_its_engine():
    def job(kind, when, *tests, checks=(), step="Run tests"):
        return {"kind": kind, "when": when, "step": step, "failures": [{"file": f, "test": t} for f, t in tests],
                "checks": [{"script": "tests/windows_update.py", "check": c} for c in checks]}
    data = fh.tally([
        job("linux", "2026-12-01", ("tests/a.py", "test_x[chromium]"), ("tests/a.py", "test_x[webkit]"), ("tests/a.py", "test_y")),
        job("windows", "2026-12-03", ("tests/a.py", "test_x[chromium]"), ("tests/b.py", "test_z")),
        job("linux", "2026-12-05", ("tests/c.py", "test_w"), step="Install"),
        job("windows-update", "2026-12-04", checks=["updates"]), job("windows-update", "2026-12-02", checks=["updates", "opens"]),
        job("linux", "2026-12-06", step="Install")])
    assert [(e["file"], e["count"], e["last"]) for e in data["files"]] == [
        ("tests/a.py", 2, "2026-12-03"), ("tests/c.py", 1, "2026-12-05"), ("tests/b.py", 1, "2026-12-03")]  # ties: recent first
    assert data["files"][0]["tests"] == {"test_x": 2, "test_y": 1} and data["files"][0]["jobs"] == {"linux": 1, "windows": 1}
    assert [(e["check"], e["count"]) for e in data["checks"]] == [("updates", 2), ("opens", 1)]
    assert [(e["job"], e["step"], e["count"]) for e in data["steps"]][:2] == [("linux", "Install", 2), ("windows-update", "Run tests", 2)]
    json.dumps(data)


def test_without_gh_signed_in_it_says_so_and_writes_nothing(monkeypatch, capsys, tmp_path):
    out = tmp_path / "failure_history.json"
    monkeypatch.setattr(fh, "OUT", out)
    monkeypatch.setattr(fh, "ROOT", tmp_path)
    monkeypatch.setattr(fh.sys, "argv", ["failure_history.py"])

    def no_gh(*a, **kw):
        raise fh.subprocess.CalledProcessError(1, "gh")
    monkeypatch.setattr(fh.subprocess, "run", no_gh)
    assert fh.main() == 2
    assert "gh is not signed in" in capsys.readouterr().err and not out.exists()

    def missing(*a, **kw):
        raise FileNotFoundError("gh")
    monkeypatch.setattr(fh.subprocess, "run", missing)
    assert fh.main() == 2
    assert "not installed" in capsys.readouterr().err and not out.exists()


# ---------------------------------------------------------------- the installed-app scripts' own order
def _windows_update(monkeypatch, tmp_path):
    import importlib
    import tempfile
    monkeypatch.setenv("RB_SHOT_DIR", str(tmp_path / "shots"))
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))  # the Windows test makes its folders as it is imported
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parent))
    wu = importlib.import_module("windows_update")
    ran = []

    def check(name):  # the names in the order they would run; nothing is run
        def wrap(fn):
            ran.append(name)
            return fn
        return wrap
    monkeypatch.setattr(wu, "check", check)
    monkeypatch.setattr(wu.W, "check", check)
    monkeypatch.setattr(wu, "dump", lambda tag: ran.append("(dump " + tag + ")"))
    return wu, ran


def test_parts_run_every_check_once_the_most_failing_first_and_a_dependent_one_behind_its_own(monkeypatch, tmp_path):
    wu, ran = _windows_update(monkeypatch, tmp_path)
    hist = tmp_path / "h.json"
    monkeypatch.setenv("RB_TEST_HISTORY", str(hist))

    def parts():
        part = wu.Parts("windows_update.py")
        for name, kw in (("a", {}), ("b", {}), ("b2", {"with_previous": True}), ("c", {"then": lambda: ran.append("after c")}), ("d", {})):
            part.check(name, **kw)(lambda: None)
        del ran[:]
        part.run()
        return list(ran)
    assert parts() == ["a", "b", "b2", "c", "after c", "d"]  # no history: as written
    hist.write_text(json.dumps({"checks": [
        {"script": "tests/windows_update.py", "check": "d", "count": 1, "last": "2026-12-01"},
        {"script": "tests/windows_update.py", "check": "b2", "count": 3, "last": "2026-12-01"},
        {"script": "tests/windows_update.py", "check": "c", "count": 3, "last": "2026-12-05"},
        {"script": "tests/windows_update.py", "check": "gone", "count": 9, "last": "2026-12-09"},
        {"script": "tests/windows_speed.py", "check": "a", "count": 9, "last": "2026-12-09"}]}), encoding="utf-8")
    assert parts() == ["c", "after c", "b", "b2", "d", "a"]  # b goes where b2's failures put it, and b2 stays behind it
    hist.write_text("{broken", encoding="utf-8")
    assert parts() == ["a", "b", "b2", "c", "after c", "d"]


def test_the_windows_update_script_runs_the_same_checks_with_the_most_failing_independent_ones_first(monkeypatch, tmp_path):
    wu, ran = _windows_update(monkeypatch, tmp_path)
    written = fh.check_names()["windows_update.py"][4:]  # after the four of real()
    monkeypatch.setenv("RB_TEST_HISTORY", str(tmp_path / "none.json"))
    wu.local(tmp_path)
    names = [n for n in ran if not n.startswith("(dump")]
    assert names == written and len(names) == 15  # no history: the order the file has
    assert ran[ran.index(written[3]) + 1] == "(dump after-dies)"
    hist = tmp_path / "h.json"
    hist.write_text(json.dumps({"checks": [{"script": "tests/windows_update.py", "check": written[3], "count": 4, "last": "x"},
                                           {"script": "tests/windows_update.py", "check": written[12], "count": 9, "last": "x"}]}),
                    encoding="utf-8")
    monkeypatch.setenv("RB_TEST_HISTORY", str(hist))
    del ran[:]
    wu.local(tmp_path)
    names = [n for n in ran if not n.startswith("(dump")]
    assert sorted(names) == sorted(written) and len(set(names)) == 15  # the same checks, each once
    # the first stays first; then the one that failed most; the others that leave this version installed after it in
    # their order (the four that end an update half way each start from a known good install, so they stand alone);
    # the updates (which change the version) last and in their order, however often they failed
    assert names == [written[0], written[3], written[1], written[2]] + written[4:9] + written[9:]
    assert ran[ran.index(written[3]) + 1] == "(dump after-dies)"
