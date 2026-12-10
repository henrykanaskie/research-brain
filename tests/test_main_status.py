"""scripts/main_status.py: the verdicts MAIN and TAG for one commit, from runs and jobs as GitHub's API gives them
(made up here, trimmed to the fields the command reads; no network)."""
from __future__ import annotations

import importlib.util
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
spec = importlib.util.spec_from_file_location("rb_main_status", ROOT / "scripts" / "main_status.py")
ms = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ms)

REPO = "someone/research-brain"
SHA = "4b0335324142e013dbe8565904fa937be67359da"
DEFINED = {"test_annotate": ["tests/e2e/test_extension_e2e.py"], "test_toolbar": ["tests/e2e/test_slides_present_e2e.py"]}
MAIN_JOBS = ["pytest", "windows", "windows-installed (windows-latest, plain)", "windows-installed (windows-11-arm, odd)",
             "platforms (macos-latest, 3.12)", "platforms (ubuntu-latest, 3.10)", "platforms (windows-latest, 3.12)"]
TAG_ONLY = ["windows-installer", "windows-update (windows-latest, plain)", "mac-update (macos-latest)"]


def job(i, name, conclusion="success", attempt=1, when="2026-12-10T10:00:00Z", status="completed", steps=None):
    return {"id": i, "name": name, "status": status, "conclusion": conclusion if status == "completed" else None,
            "run_attempt": attempt, "started_at": when, "steps": steps or []}


def run(i, event="push", branch="main", name="tests", status="completed", conclusion="success", attempts=1):
    return {"id": i, "name": name, "event": event, "head_branch": branch, "status": status, "conclusion": conclusion,
            "run_attempt": attempts, "created_at": f"2026-12-10T10:00:{i % 60:02d}Z", "head_sha": SHA}


def fake(runs: dict, logs: dict | None = None, notes: dict | None = None):
    """api and ask for read(): runs = {run id: (run, [jobs])}."""
    logs, notes = logs or {}, notes or {}

    def api(path):
        if path.startswith(f"repos/{REPO}/commits/"):
            return {"sha": SHA, "commit": {"message": "What changed.\n\nMore."}}
        if "actions/runs?head_sha=" in path:
            return {"workflow_runs": [r for r, _ in runs.values()]}
        if "/jobs?" in path:
            rid = int(path.split("/runs/")[1].split("/")[0])
            return {"jobs": runs[rid][1]}
        if "/annotations" in path:
            return notes.get(int(path.split("/check-runs/")[1].split("/")[0]), [])
        raise AssertionError(path)

    def ask(*args):
        jid = int(args[-1].split("/jobs/")[1].split("/")[0])
        return logs.get(jid, "")
    return api, ask


def read(runs, logs=None, notes=None, history=None, unreliable=None, tmp=None):
    api, ask = fake(runs, logs, notes)
    return ms.read(REPO, "main", api=api, ask=ask, defined=DEFINED, names={}, history=history or {},
                   unreliable=unreliable or {})


def all_jobs(names, start=1, **kw):
    return [job(start + n, nm, **kw) for n, nm in enumerate(names)]


def test_green_push_build_but_no_run_of_everything_means_no_tag(tmp_path, monkeypatch):
    monkeypatch.setenv("RB_STATUS_CACHE", str(tmp_path))
    d = read({10: (run(10), all_jobs(MAIN_JOBS))})
    assert d["main"][0] == "GREEN"
    assert d["tag"][0] == "NOT ALLOWED" and "gh workflow run tests.yml --ref main" in d["tag"][1]
    assert ms.exit_code(d) == 0 and ms.exit_code(d, for_tag=True) == 1
    text = ms.render(d)
    assert "MAIN: GREEN" in text and "TAG: NOT ALLOWED" in text


def test_tag_needs_every_release_job_passed_on_the_commit(tmp_path, monkeypatch):
    monkeypatch.setenv("RB_STATUS_CACHE", str(tmp_path))
    runs = {10: (run(10), all_jobs(MAIN_JOBS)),
            11: (run(11, event="workflow_dispatch"), all_jobs(MAIN_JOBS + TAG_ONLY, start=100))}
    d = read(runs)
    assert d["main"][0] == "GREEN" and d["tag"][0] == "ALLOWED"
    assert ms.exit_code(d, for_tag=True) == 0
    # a tag-only job that failed in the run of everything: main stays green, the tag is not allowed
    runs[11][1][-1]["conclusion"] = "failure"
    d = read(runs)
    assert d["main"][0] == "GREEN" and d["tag"][0] == "NOT ALLOWED" and "mac-update (macos-latest) failed" in d["tag"][1]
    assert ms.exit_code(d) == 0 and ms.exit_code(d, for_tag=True) == 1


def test_a_running_run_of_everything_is_not_enough_for_a_tag(tmp_path, monkeypatch):
    monkeypatch.setenv("RB_STATUS_CACHE", str(tmp_path))
    every = all_jobs(MAIN_JOBS, start=100) + [job(200, "mac-update (macos-latest)", status="in_progress")]
    d = read({10: (run(10), all_jobs(MAIN_JOBS)),
              11: (run(11, event="workflow_dispatch", status="in_progress", conclusion=None), every)})
    assert d["main"][0] == "GREEN"
    assert d["tag"][0] == "NOT ALLOWED" and "one is running" in d["tag"][1]


def test_a_job_counts_as_passed_when_one_attempt_passed_and_says_so(tmp_path, monkeypatch):
    monkeypatch.setenv("RB_STATUS_CACHE", str(tmp_path))
    log = ("2026-12-10T10:01:00.0Z FAILED so far: tests/e2e/test_extension_e2e.py::test_annotate - "
           "AssertionError: assert [] == ['fast gyration']\n")
    jobs = all_jobs(MAIN_JOBS)
    jobs[1] = job(2, "windows", "failure", attempt=1, when="2026-12-10T10:00:00Z")
    jobs.append(job(50, "windows", "success", attempt=2, when="2026-12-10T11:00:00Z"))
    d = read({10: (run(10, attempts=2), jobs)}, logs={2: log},
             unreliable={"tests/e2e/test_extension_e2e.py::test_annotate": "seen once"})
    assert d["main"][0] == "GREEN"
    assert d["jobs"]["windows"]["state"] == ms.MIXED
    assert d["jobs"]["windows"]["first_failed"]["attempt"] == 1 and d["jobs"]["windows"]["passed_in"]["attempt"] == 2
    f = [f for f in d["failures"] if not f.get("intermittent")]
    assert [(x["job"], x["file"], x["test"], x["attempt"]) for x in f] == [
        ("windows", "tests/e2e/test_extension_e2e.py", "test_annotate", 1)]
    assert "fast gyration" in f[0]["why"] and f[0]["unreliable"] == "seen once"
    text = ms.render(d)
    assert "windows (run 10 attempt 1): tests/e2e/test_extension_e2e.py::test_annotate  [listed in tests/UNRELIABLE.md]" in text
    assert "failed in run 10 attempt 1, passed in run 10 attempt 2" in text


def test_red_when_a_gating_job_failed_in_every_attempt(tmp_path, monkeypatch):
    monkeypatch.setenv("RB_STATUS_CACHE", str(tmp_path))
    jobs = all_jobs(MAIN_JOBS)
    jobs[0] = job(1, "pytest", "failure", steps=[{"name": "Run tests", "conclusion": "failure"}])
    d = read({10: (run(10, conclusion="failure"), jobs)}, logs={1: ""})
    assert d["main"] == ("RED", "pytest failed") and ms.exit_code(d) == 1
    assert d["tag"][0] == "NOT ALLOWED" and ms.exit_code(d, for_tag=True) == 1
    # nothing could be read from the log: the job and its failed step are still said
    assert d["failures"][0]["test"] == "" and 'step "Run tests"' in d["failures"][0]["why"]
    assert "MAIN: RED (pytest failed)" in ms.render(d)


def test_not_known_while_running_or_when_a_gating_job_never_ran(tmp_path, monkeypatch):
    monkeypatch.setenv("RB_STATUS_CACHE", str(tmp_path))
    jobs = all_jobs(MAIN_JOBS)
    jobs[0] = job(1, "pytest", status="in_progress")
    d = read({10: (run(10, status="in_progress", conclusion=None), jobs)},
             notes={1: [{"annotation_level": "failure", "message":
                         "FAILED so far: tests/e2e/test_slides_present_e2e.py::test_toolbar[webkit] - boom"}]})
    assert d["main"][0] == "NOT KNOWN YET" and "pytest is still running" in d["main"][1] and ms.exit_code(d) == 2
    assert [f["test"] for f in d["failures"] if f.get("running")] == ["test_toolbar[webkit]"]
    # an old push build without the platforms jobs, and no run of everything: never green on a guess
    d = read({10: (run(10), all_jobs([n for n in MAIN_JOBS if not n.startswith("platforms")]))})
    assert d["main"][0] == "NOT KNOWN YET" and "platforms never ran on this commit" in d["main"][1]
    # no build at all
    d = read({})
    assert d["main"][0] == "NOT KNOWN YET" and ms.exit_code(d) == 2


def test_partial_builds_of_other_branches_and_pull_requests_do_not_count(tmp_path, monkeypatch):
    monkeypatch.setenv("RB_STATUS_CACHE", str(tmp_path))
    d = read({10: (run(10, branch="feature/x"), all_jobs(MAIN_JOBS)),
              11: (run(11, event="pull_request", branch="feature/x"), all_jobs(MAIN_JOBS, start=50))})
    assert d["runs"] == [] and d["main"][0] == "NOT KNOWN YET"
    # the gate branch counts, and so does a release run (the tests workflow called by release.yml)
    rel = all_jobs(["tests / " + n for n in MAIN_JOBS + TAG_ONLY], start=100) + [job(300, "release", "skipped")]
    d = read({10: (run(10, branch="next"), all_jobs(MAIN_JOBS)), 12: (run(12, name="release", branch="v9.9.9"), rel)})
    assert d["main"][0] == "GREEN" and d["tag"][0] == "ALLOWED"


def test_intermittent_tests_from_a_passing_job_are_shown(tmp_path, monkeypatch):
    monkeypatch.setenv("RB_STATUS_CACHE", str(tmp_path))
    note = {"annotation_level": "warning", "title": "INTERMITTENT",
            "message": "INTERMITTENT: tests/e2e/test_slides_present_e2e.py::test_toolbar[webkit] failed once, passed on rerun"}
    hist = {"intermittent": [{"file": "tests/e2e/test_x.py", "test": "test_often", "count": 3, "last": "2026-12-10"},
                             {"file": "tests/e2e/test_y.py", "test": "test_twice", "count": 2, "last": "2026-12-10"}]}
    d = read({10: (run(10), all_jobs(MAIN_JOBS))}, notes={1: [note]}, history=hist)
    assert d["main"][0] == "GREEN"
    inter = [f for f in d["failures"] if f.get("intermittent")]
    assert [(f["job"], f["test"]) for f in inter] == [("pytest", "test_toolbar[webkit]")]
    assert [e["test"] for e in d["needs_fixing"]] == ["test_often"]
    text = ms.render(d)
    assert "INTERMITTENT (failed once" in text and "Needs fixing" in text and "test_often  3 times" in text


def test_the_list_of_unreliable_tests_is_read_in_either_form_and_may_be_missing(tmp_path):
    assert ms.read_unreliable(tmp_path / "nothing.md") == {}
    p = tmp_path / "UNRELIABLE.md"
    p.write_text("# Unreliable\n\nSome words | not an entry\n"
                 "tests/e2e/test_a_e2e.py::test_a[webkit] | open | seen twice on Linux\n"
                 "- `tests/e2e/test_b_e2e.py::test_b` | fixed in abc1234 | \n"
                 "- `tests/windows_installed.py::its own window is there, and greets you`: windows-11-arm\n",
                 encoding="utf-8")
    assert ms.read_unreliable(p) == {"tests/e2e/test_a_e2e.py::test_a": "open | seen twice on Linux",
                                     "tests/e2e/test_b_e2e.py::test_b": "fixed in abc1234",
                                     "tests/windows_installed.py::its own window is there, and greets you": "windows-11-arm"}
    # the repository's own list, when there is one: every entry names a file that exists
    for name in ms.read_unreliable():
        assert (ROOT / name.split("::", 1)[0]).is_file(), name


def test_promote_pushes_only_a_green_commit_and_never_forces(tmp_path, monkeypatch):
    monkeypatch.setenv("RB_STATUS_CACHE", str(tmp_path))
    calls, said = [], []

    def git(*args):
        calls.append(args)
        return subprocess.CompletedProcess(args, 0, "", "")
    red = read({10: (run(10, conclusion="failure"), all_jobs(["pytest"], conclusion="failure"))}, logs={1: ""})
    assert ms.promote(red, said.append, git) == 1 and calls == [] and "Not promoted" in said[-1]
    green = read({10: (run(10, branch="next"), all_jobs(MAIN_JOBS))})
    assert ms.promote(green, said.append, git) == 0
    assert calls[-1] == ("push", "origin", f"{SHA}:refs/heads/main")
    assert not any("--force" in a or "-f" in a or a.startswith("+") for c in calls for a in c)

    def refused(*args):
        return subprocess.CompletedProcess(args, 1 if args[0] == "push" else 0, "", "! [rejected] (fetch first)")
    assert ms.promote(green, said.append, refused) == 1 and "rebase onto origin/main" in said[-1]


def test_a_finished_jobs_log_is_asked_once(tmp_path, monkeypatch):
    monkeypatch.setenv("RB_STATUS_CACHE", str(tmp_path))
    asked = []

    def ask(*args):
        asked.append(args)
        return "FAILED tests/e2e/test_extension_e2e.py::test_annotate - x\n"
    assert "test_annotate" in ms.job_log(REPO, 7, ask) and "test_annotate" in ms.job_log(REPO, 7, ask)
    assert len(asked) == 1


def test_the_workflow_runs_what_the_verdicts_count_on():
    import yaml
    wf = yaml.safe_load((ROOT / ".github" / "workflows" / "tests.yml").read_text(encoding="utf-8"))
    jobs = wf["jobs"]
    assert set(ms.GATE_TAG + ms.SHOWN) <= set(jobs)
    # the gate moves main only when every job MAIN counts has passed, and only for a push to next
    assert sorted(jobs["promote"]["needs"]) == sorted(ms.GATE_MAIN)
    assert "refs/heads/next" in jobs["promote"]["if"] and "push" in jobs["promote"]["if"]
    run = "\n".join(s.get("run", "") for s in jobs["promote"]["steps"])
    assert "--force" not in run and " +" not in run and "is-ancestor" in run
    # every job MAIN counts runs for a push to main and to next, and the whole suite runs there
    for name in ms.GATE_MAIN:
        cond = jobs[name].get("if", "")
        assert not cond or ("refs/heads/main" in cond and "refs/heads/next" in cond), name
    assert "refs/heads/next" in wf["env"]["RB_FULL"] and "refs/heads/main" in wf["env"]["RB_FULL"]
    # and every job a release adds runs in a run of everything, so it can pass before the tag
    for name in set(ms.GATE_TAG) - set(ms.GATE_MAIN):
        assert "workflow_dispatch" in jobs[name]["if"], name
