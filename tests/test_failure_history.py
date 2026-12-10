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


def test_a_jobs_failures_come_from_its_log_and_its_annotations_and_a_rerun_that_passed_is_intermittent():
    notes = [{"annotation_level": "warning", "message": "Node.js 20 is deprecated."},
             {"annotation_level": "failure", "title": "A test failed (the run goes on)",
              "message": "FAILED so far: tests/e2e/test_cut_e2e.py::test_cut[webkit] - OSError: no port"},
             {"annotation_level": "failure", "message": "FAILED so far: tests/e2e/test_x_e2e.py::test_x[chromium] - assert 0"},
             {"annotation_level": "warning", "message": "INTERMITTENT: tests/e2e/test_x_e2e.py::test_x[chromium] - assert 0"},
             "not an annotation"]
    log = fh.clean(WINDOWS + "2026-12-10T04:01:13.7Z INTERMITTENT: tests/e2e/test_slow_e2e.py::test_hangs[webkit] failed "
                             "once, passed on rerun (its first failure in full: the log above)\n")
    tests, checks = fh.job_failures(log, notes, {}, NAMES)
    assert tests == {"tests/e2e/test_map_e2e.py::test_a_region": "failed", "tests/test_api.py::test_start": "failed",
                     "tests/e2e/test_slow_e2e.py::test_hangs": "intermittent",  # said in the log
                     "tests/e2e/test_cut_e2e.py::test_before_the_job_was_cut_off": "failed",
                     "tests/e2e/test_cut_e2e.py::test_cut": "failed",  # only in the annotations: the job was cut off
                     "tests/e2e/test_x_e2e.py::test_x": "intermittent"}  # failed, then passed on the rerun
    assert checks == []
    # a job that passed: no log, its annotations only
    assert fh.job_failures([], notes[3:4], {}, NAMES) == ({"tests/e2e/test_x_e2e.py::test_x": "intermittent"}, [])
    assert fh.job_failures(fh.clean(SCRIPT), [], {}, NAMES)[1][:2] == [
        ["tests/windows_update.py", "a release that can't be installed here: refused with a reason, and nothing was stopped"],
        ["tests/windows_update.py", "updates"]]


def test_a_failure_weighs_two_in_its_first_week_one_until_thirty_days_then_nothing():
    made = "2026-12-10"
    assert [fh.weight(d, made) for d in ("2026-12-10T23:00:00Z", "2026-12-04", "2026-12-03", "2026-11-11",
                                         "2026-11-10", "2026-12-12", "", "garbage")] == [2, 2, 1, 1, 0, 2, 0, 0]


def ev(job, kind, when, tests=None, checks=(), step="", run=None, attempt=1):
    return {"job": job, "run": run or job * 10, "attempt": attempt, "workflow": "tests", "kind": kind, "when": when,
            "step": step, "tests": dict(tests or {}), "checks": [list(c) for c in checks]}


def test_the_count_by_test_file_job_and_platform_weighed_by_age():
    events = [
        ev(1, "linux", "2026-12-09T10:00:00Z", {"tests/a.py::test_x": "failed", "tests/a.py::test_y": "failed"}),
        ev(2, "windows", "2026-12-08T10:00:00Z", {"tests/a.py::test_x": "intermittent", "tests/b.py::test_z": "failed"}),
        ev(3, "platforms windows", "2026-11-20T10:00:00Z", {"tests/b.py::test_z": "failed"}),
        ev(4, "linux", "2026-11-01T10:00:00Z", {"tests/c.py::test_old": "failed"}),  # older than 30 days: not counted
        ev(5, "windows-update windows-latest, odd", "2026-12-07T10:00:00Z", checks=[("tests/windows_update.py", "updates")],
           step="Updating"),
        ev(6, "linux", "2026-12-09T11:00:00Z", step="Install the browsers")]
    local = [{"file": "tests/c.py", "count": 2, "last": "2026-12-09T00:00:00Z", "note": "on a Mac"},
             {"file": "tests/d.py", "count": 1, "last": "2026-12-01", "platform": "windows"},
             {"file": "tests/e.py", "count": "many"}]
    data = fh.summarize(events, local, "2026-12-10")
    files = {e["file"]: e for e in data["files"]}
    assert [e["file"] for e in data["files"]] == ["tests/a.py", "tests/c.py", "tests/b.py", "tests/d.py"]
    a, b = files["tests/a.py"], files["tests/b.py"]
    assert (a["count"], a["score"], a["intermittent"]) == (2, 4, 1)  # once per job, whichever of its tests failed
    assert a["jobs"] == {"linux": 1, "windows": 1} and a["platform_scores"] == {"linux": 2, "windows": 2}
    assert a["tests"] == {"test_x": 2, "test_y": 1}
    assert (b["count"], b["score"], b["first"][:10], b["last"][:10]) == (2, 3, "2026-11-20", "2026-12-08")
    assert b["job_scores"] == {"platforms windows": 1, "windows": 2} and b["platform_scores"] == {"windows": 3}
    assert files["tests/c.py"]["platform_scores"] == {"mac": 4} and files["tests/c.py"]["job_scores"] == {"local": 4}
    assert files["tests/d.py"]["platform_scores"] == {"windows": 1}
    tests = {t["test"]: t for t in data["tests"]}
    assert data["tests"][0]["test"] == "tests/a.py::test_x" and "tests/c.py::test_old" not in tests
    assert (tests["tests/a.py::test_x"]["count"], tests["tests/a.py::test_x"]["intermittent"]) == (2, 1)
    assert data["intermittent"] == [{"file": "tests/a.py", "test": "test_x", "count": 1, "last": "2026-12-08T10:00:00Z"}]
    assert [(c["check"], c["count"], c["score"]) for c in data["checks"]] == [("updates", 1, 2)]
    assert [(s["job"], s["step"]) for s in data["steps"]] == [("linux", "Install the browsers"),
                                                              ("windows-update windows-latest, odd", "Updating")]
    json.dumps(data)


# ---------------------------------------------------------------- reading GitHub, faked
class FakeGitHub:
    """The answers of the GitHub API for a few runs, and the calls made."""

    def __init__(self):
        self.calls = []
        self.runs = {"tests": [
            {"id": 100, "name": "tests", "head_branch": "main", "run_attempt": 2, "created_at": "2026-12-10T08:00:00Z"},
            {"id": 101, "name": "tests", "head_branch": "feature/x", "run_attempt": 1, "created_at": "2026-12-10T09:00:00Z"},
            {"id": 102, "name": "tests", "head_branch": "next", "run_attempt": 1, "created_at": "2026-12-10T21:00:00Z"}],
            "release": [{"id": 200, "name": "release", "head_branch": "v2.8.21", "run_attempt": 1,
                         "created_at": "2026-12-05T08:00:00Z"}]}
        step_failed = [{"name": "Set up", "conclusion": "success"}, {"name": "Run tests", "conclusion": "failure"}]
        cut_off = [{"name": "Run tests", "conclusion": "cancelled"}]
        self.jobs = {
            (100, 1): [{"id": 1, "name": "pytest", "status": "completed", "conclusion": "failure", "steps": step_failed,
                        "started_at": "2026-12-10T08:01:00Z"},
                       {"id": 2, "name": "platforms (macos-latest, 3.12)", "status": "completed", "conclusion": "cancelled",
                        "steps": cut_off, "started_at": "2026-12-10T08:02:00Z"},
                       {"id": 3, "name": "windows", "status": "completed", "conclusion": "success",
                        "started_at": "2026-12-10T08:03:00Z"}],
            (100, 2): [{"id": 3, "name": "windows", "status": "completed", "conclusion": "success",  # listed again
                        "started_at": "2026-12-10T08:03:00Z"},
                       {"id": 4, "name": "pytest", "status": "completed", "conclusion": "success",
                        "started_at": "2026-12-10T10:00:00Z"}],
            (102, 1): [{"id": 5, "name": "windows", "status": "completed", "conclusion": "success",
                        "started_at": "2026-12-10T21:01:00Z"}],
            (200, 1): [{"id": 6, "name": "tests / windows-update (windows-latest, odd)", "status": "completed",
                        "conclusion": "failure", "steps": [{"name": "Updating", "conclusion": "failure"}],
                        "started_at": "2026-12-05T08:10:00Z"},
                       {"id": 7, "name": "tests / pytest", "status": "completed", "conclusion": "success",
                        "started_at": "2026-12-05T08:10:00Z"}]}
        self.notes = {
            1: [{"message": "FAILED so far: tests/e2e/test_x_e2e.py::test_x[webkit] - assert 0"}],
            2: [{"message": "FAILED so far: tests/test_update_cut_short.py::test_cut - TimeoutError"}],
            3: [{"message": "Node.js 20 is deprecated."}],
            5: [{"annotation_level": "warning", "message": "INTERMITTENT: tests/e2e/test_x_e2e.py::test_x[chromium] - assert 0"}],
            7: [{"message": "INTERMITTENT: tests/e2e/test_never.py::test_never - before INTERMITTENT_SINCE: not read"}]}
        self.logs = {1: LINUX, 6: SCRIPT}  # 2: cut off, no log kept

    def api(self, path):
        self.calls.append(path)
        if "/workflows/" in path:
            wf = path.split("/workflows/")[1].split(".yml")[0]
            assert "status=completed" in path
            since = path.split("created=%3E%3D")[1].split("&")[0]  # thirty days back, the first day included
            assert since == str(fh.day(self.today) - fh.datetime.timedelta(days=29))
            return {"workflow_runs": [r for r in self.runs[wf] if r["created_at"][:10] >= since]
                    if path.endswith("page=1") else []}
        if "/attempts/" in path:
            run, attempt = path.split("/runs/")[1].split("/jobs")[0].split("/attempts/")
            return {"jobs": self.jobs.get((int(run), int(attempt)), [])}
        if "/annotations" in path:
            return self.notes.get(int(path.split("/check-runs/")[1].split("/")[0]), [])
        raise AssertionError(path)

    def log(self, path):
        self.calls.append(path)
        job = int(path.split("/jobs/")[1].split("/")[0])
        if job not in self.logs:
            raise fh.NoGh("HTTP 404: Not Found")
        return self.logs[job]


def _main(monkeypatch, tmp_path, fake, *args, today="2026-12-10"):
    monkeypatch.setattr(fh, "OUT", tmp_path / "failure_history.json")
    monkeypatch.setattr(fh, "REPORT", tmp_path / "FAILURES.md")
    monkeypatch.setattr(fh, "UNRELIABLE", tmp_path / "UNRELIABLE.md")
    monkeypatch.setattr(fh, "ROOT", tmp_path)
    monkeypatch.setattr(fh, "where_defined", lambda: DEFINED)
    monkeypatch.setattr(fh, "check_names", lambda: NAMES)
    fake.today = today
    return fh.main(["--repo", "o/r", *args], api=fake.api, log=fake.log, today=today)


def test_every_attempt_of_every_finished_run_on_main_next_and_tags_is_read_once(monkeypatch, tmp_path, capsys):
    fake = FakeGitHub()
    (tmp_path / "failure_history.json").write_text(json.dumps({  # the first shape: its hand-kept list stays
        "files": [{"file": "tests/old.py", "count": 9, "last": "2026-12-09"}],
        "local": [{"file": "tests/e2e/test_map_e2e.py", "count": 1, "last": "2026-12-09T10:00:00Z", "note": "a Mac"}]}),
        encoding="utf-8")
    assert _main(monkeypatch, tmp_path, fake) == 0
    data = json.loads((tmp_path / "failure_history.json").read_text(encoding="utf-8"))
    assert data["version"] == 2 and data["made"] == "2026-12-10"
    assert data["read"] == {"100/1": "2026-12-10T08:00:00Z", "100/2": "2026-12-10T08:00:00Z",
                            "102/1": "2026-12-10T21:00:00Z", "200/1": "2026-12-05T08:00:00Z"}  # not the feature branch
    assert (data["window"]["runs"], data["window"]["attempts"], data["window"]["failed_jobs"]) == (3, 4, 4)
    by_job = {e["job"]: e for e in data["events"]}
    assert sorted(by_job) == [1, 2, 5, 6]  # 3 and 4 passed with nothing to say; 7 is from before INTERMITTENT_SINCE
    assert by_job[1]["tests"] == {"tests/e2e/test_b.py::test_twice": "failed", "tests/e2e/test_grow_e2e.py::test_lines_travel": "failed",
                                  "tests/e2e/test_x_e2e.py::test_x": "failed", "tests/test_c.py::test_setup": "failed",
                                  "tests/test_new.py::test_from_another_checkout": "failed"}
    assert by_job[1]["step"] == "Run tests" and by_job[1]["kind"] == "linux"
    assert by_job[2]["tests"] == {"tests/test_update_cut_short.py::test_cut": "failed"}  # cut off: from its annotations
    assert by_job[2]["step"] == "Run tests (cut off or cancelled)" and by_job[2]["kind"] == "platforms mac"
    assert by_job[5]["tests"] == {"tests/e2e/test_x_e2e.py::test_x": "intermittent"} and by_job[5]["step"] == ""
    assert by_job[6]["checks"][0] == ["tests/windows_update.py", "a release that can't be installed here: refused with a reason, and nothing was stopped"]
    x = next(t for t in data["tests"] if t["test"] == "tests/e2e/test_x_e2e.py::test_x")
    assert (x["count"], x["intermittent"], x["jobs"]) == (2, 1, {"linux": 1, "windows": 1})
    assert data["local"][0]["file"] == "tests/e2e/test_map_e2e.py" and "tests/old.py" not in json.dumps(data["files"])
    assert sorted(c.split("/jobs/")[1] for c in fake.calls if c.endswith("/logs")) == ["1/logs", "2/logs", "6/logs"]  # failed or cut off
    text = (tmp_path / "failure_history.json").read_text(encoding="utf-8")
    assert "@" not in text and "http" not in text and "assert 0" not in text  # no log text
    report = (tmp_path / "FAILURES.md").read_text(encoding="utf-8")
    assert "`tests/e2e/test_x_e2e.py::test_x` | 2 | 4 | linux 1, windows 1 |" in report

    # again, nothing new: no job is asked for, and the file is the same
    fake.calls.clear()
    assert _main(monkeypatch, tmp_path, fake) == 0
    assert (tmp_path / "failure_history.json").read_text(encoding="utf-8") == text
    assert all("/workflows/" in c for c in fake.calls)

    # a second attempt of a run read before, and a new run: only those are read, and counted once each
    fake.runs["tests"][2]["run_attempt"] = 2
    fake.jobs[(102, 2)] = [{"id": 8, "name": "windows", "status": "completed", "conclusion": "failure",
                            "steps": [{"name": "Run tests", "conclusion": "failure"}], "started_at": "2026-12-10T22:00:00Z"}]
    fake.notes[8] = [{"message": "FAILED so far: tests/e2e/test_x_e2e.py::test_x[chromium] - assert 0"}]
    fake.calls.clear()
    assert _main(monkeypatch, tmp_path, fake) == 0
    assert [c for c in fake.calls if "/attempts/" in c] == ["repos/o/r/actions/runs/102/attempts/2/jobs?per_page=100"]
    data = json.loads((tmp_path / "failure_history.json").read_text(encoding="utf-8"))
    x = next(t for t in data["tests"] if t["test"] == "tests/e2e/test_x_e2e.py::test_x")
    assert (x["count"], x["jobs"]) == (3, {"linux": 1, "windows": 2})
    assert data["tests"][0]["test"] == "tests/e2e/test_x_e2e.py::test_x"

    # thirty days on, what was read is dropped, and the dropped runs are not read again (GitHub lists from that day)
    assert _main(monkeypatch, tmp_path, fake, today="2027-01-09") == 0
    data = json.loads((tmp_path / "failure_history.json").read_text(encoding="utf-8"))
    assert data["events"] == [] and data["read"] == {} and data["files"] == []


def test_in_ci_the_history_its_cache_kept_is_added_and_the_hand_kept_lists_are_the_checkouts(monkeypatch, tmp_path):
    fake = FakeGitHub()
    assert _main(monkeypatch, tmp_path, fake) == 0
    kept = tmp_path / "cache" / "failure_history.json"
    kept.parent.mkdir()
    kept.write_text((tmp_path / "failure_history.json").read_text(encoding="utf-8"), encoding="utf-8")
    local = [{"file": "tests/test_here.py", "count": 1, "last": "2026-12-10T00:00:00Z", "note": "on a Mac"}]
    (tmp_path / "failure_history.json").write_text(json.dumps({"version": 2, "local": local, "read": {}, "events": []}),
                                                   encoding="utf-8")
    fake.calls.clear()
    assert _main(monkeypatch, tmp_path, fake, "--also", str(kept)) == 0
    assert all("/workflows/" in c for c in fake.calls)  # what the cache had read is not read again
    data = json.loads((tmp_path / "failure_history.json").read_text(encoding="utf-8"))
    cached = json.loads(kept.read_text(encoding="utf-8"))
    assert data["events"] == cached["events"] and data["read"] == cached["read"] and data["local"] == local
    assert _main(monkeypatch, tmp_path, fake, "--also", str(tmp_path / "missing.json")) == 0  # no cache yet: fine


def test_with_a_time_limit_the_newest_runs_are_read_and_the_rest_the_next_time():
    fake = FakeGitHub()
    fake.today = "2026-12-10"
    ticks = iter(range(100))
    got = []
    events, read, _ = fh.collect("o/r", {}, "2026-11-11", api=fake.api, log=fake.log, defined=DEFINED, names=NAMES,
                                 say=got.append, until=1.5, clock=lambda: next(ticks))
    assert list(read) == ["102/1", "100/1"]  # the newest first, until the time was up
    assert "time was up: 2 run attempts are left for the next time" in got[-1]
    events2, read2, _ = fh.collect("o/r", read, "2026-11-11", api=fake.api, log=fake.log, defined=DEFINED, names=NAMES,
                                   say=got.append)
    assert list(read2) == ["100/2", "200/1"]
    assert {e["job"] for e in events} | {e["job"] for e in events2} == {1, 2, 5, 6}


def test_the_report_and_the_rescore_need_no_network(monkeypatch, tmp_path, capsys):
    fake = FakeGitHub()
    assert _main(monkeypatch, tmp_path, fake) == 0
    capsys.readouterr()

    def no_network(*a, **kw):
        raise AssertionError("asked GitHub")
    assert fh.main(["--report"], api=no_network, log=no_network, today="2026-12-10") == 0
    assert "# The tests that failed most" in capsys.readouterr().out
    before = json.loads(fh.OUT.read_text(encoding="utf-8"))
    assert fh.main(["--rescore"], api=no_network, log=no_network, today="2026-12-20") == 0
    after = json.loads(fh.OUT.read_text(encoding="utf-8"))
    assert after["events"] == before["events"] and after["read"] == before["read"]
    x = lambda d: next(t for t in d["tests"] if t["test"] == "tests/e2e/test_x_e2e.py::test_x")  # noqa: E731
    assert (x(before)["score"], x(after)["score"]) == (4, 2)  # ten days later the same failures weigh 1 each


def test_the_history_file_is_json_with_one_line_per_run_and_job_attempt():
    data = fh.merge({}, [ev(1, "linux", "2026-12-09T10:00:00Z", {"tests/a.py::test_x": "failed"}),
                         ev(2, "linux", "2026-12-09T11:00:00Z", {"tests/a.py::test_x": "failed"})],
                    {"10/1": "2026-12-09T09:00:00Z", "20/1": "2026-12-09T09:30:00Z"}, "2026-12-10", {})
    text = fh.render(data)
    assert json.loads(text) == json.loads(json.dumps(data))
    assert sum(1 for ln in text.splitlines() if ln.startswith('  {"job"')) == 2
    assert sum(1 for ln in text.splitlines() if ln.startswith('  "10/1"') or ln.startswith('  "20/1"')) == 2
    empty = fh.merge({}, [], {}, "2026-12-10", {})
    assert json.loads(fh.render(empty))["events"] == [] and json.loads(fh.render(empty))["read"] == {}
    assert fh.merge(data, data["events"], data["read"], "2026-12-10", {}) == data  # the same job twice: once


def test_the_state_of_a_test_fixed_open_intermittent_or_listed_as_unreliable(tmp_path):
    p = tmp_path / "UNRELIABLE.md"
    p.write_text("# Tests known to be unreliable\n\nOne line each: \"- `file::test name` (where): what is known\".\n\n"
                 "- `tests/e2e/test_a_e2e.py::test_a`: (Linux) not found.\n"
                 "tests/e2e/test_b_e2e.py::test_b[webkit] | open | a note\n"
                 "- tests/test_c.py::test_c | fixed in abc123 | a note\n"
                 "- `tests/e2e/test_g_e2e.py::test_g[webkit]` | diagnosed | (Linux) a | b\n", encoding="utf-8")
    listed = fh.unreliable(p)
    assert listed == {"tests/e2e/test_a_e2e.py::test_a": "listed", "tests/e2e/test_b_e2e.py::test_b": "open",
                      "tests/test_c.py::test_c": "fixed in abc123", "tests/e2e/test_g_e2e.py::test_g": "diagnosed"}
    assert fh.unreliable(tmp_path / "none.md") == {}
    fixed = [{"test": "tests/test_d.py::test_d", "commit": "0063388", "date": "2026-12-10T12:12:21Z"},
             {"file": "tests/test_e.py", "commit": "df3e77d", "date": "2026-12-10T10:03:10Z"}]

    def t(name, last, intermittent=0, count=3):
        return {"test": name, "last": last, "intermittent": intermittent, "count": count}
    assert fh.state(t("tests/test_d.py::test_d", "2026-12-10T11:00:00Z"), fixed, listed) == "fixed in 0063388 (2026-12-10)"
    assert fh.state(t("tests/test_d.py::test_d", "2026-12-10T13:00:00Z"), fixed, listed) == \
        "open: failed again after the fix in 0063388"
    assert fh.state(t("tests/test_e.py::test_any", "2026-12-09T00:00:00Z"), fixed, listed) == "fixed in df3e77d (2026-12-10)"
    assert fh.state(t("tests/e2e/test_b_e2e.py::test_b", "x", 1), fixed, listed) == \
        "unreliable (open, tests/UNRELIABLE.md); intermittent: passed on its rerun 1 of 3 times"
    assert fh.state(t("tests/test_f.py::test_f", "x"), fixed, listed) == "open"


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
