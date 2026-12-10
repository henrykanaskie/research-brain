"""May main be built on, and may it be tagged? One read-only command, to run before starting work, after a push and
before a release tag.

    python scripts/main_status.py                  # origin main's head
    python scripts/main_status.py --sha 3053651    # one commit (your own push, or the one about to be tagged)
    python scripts/main_status.py --branch next    # the head of the gate branch (see "The gate" in the README)
    python scripts/main_status.py --wait           # ask again every minute until there is a verdict
    python scripts/main_status.py --tag            # exit 0 only when the commit may be tagged
    python scripts/main_status.py --promote        # move main to next's head, only when that commit is green
    python scripts/main_status.py --json           # the same facts for a program

It asks GitHub with the `gh` command line (signed in). Nothing is changed there, except by --promote, which makes an
ordinary push of a tested commit to main (a fast-forward: never forced).

For one commit it reads every run of the tests and release workflows on that exact commit: the build of a push to
main or next (the whole suite; a build of another branch runs only the tests its change can reach and is not
counted), a run of everything (`gh workflow run tests.yml --ref main`) and a release run. A job counts as passed if
any attempt of it on that commit passed, and the report says when that was only on a rerun. Then:

- the jobs a push to main must pass (GATE_MAIN) and their results;
- which tests failed the first time, by name with the first line of the error, from the job logs;
- which browser tests failed once and passed when the job ran them again (INTERMITTENT: scripts/run_tests.py);
- the tests that need fixing: intermittent more than NEEDS_FIXING times in tests/failure_history.json, or listed
  in tests/UNRELIABLE.md;
- "MAIN: GREEN / RED / NOT KNOWN YET (why)": GREEN when every job of GATE_MAIN has passed on the commit;
- "TAG: ALLOWED / NOT ALLOWED (why)": ALLOWED when MAIN is GREEN, a run of everything (or a release run) on the
  commit has finished, and every job a release runs (GATE_TAG) has passed on the commit. The jobs only a tag or a
  run of everything runs (macOS updates, the Windows installer and updates) are thus never first run in a release.

Exit code: 0 green (with --tag: tag allowed), 1 red (with --tag: not allowed), 2 not known yet (a build still
running, or none), 3 GitHub could not be asked. It never guesses.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import failure_history as fh  # noqa: E402  the log reading lives there, with its tests

ROOT = Path(__file__).resolve().parent.parent
WORKFLOWS = ("tests", "release")
FULL_BRANCHES = ("main", "next")  # a push to these runs the whole suite (tests.yml, RB_FULL)
# The jobs a push to main (or next) runs and must pass before main may be built on. antigravity runs there too but
# is only shown: it downloads Google's program, and a release does not run it.
GATE_MAIN = ("pytest", "windows", "windows-installed", "platforms")
# The jobs a release runs (release.yml calls tests.yml on the tag): all must have passed on the commit to tag it.
GATE_TAG = GATE_MAIN + ("windows-installer", "windows-update", "mac-update")
SHOWN = ("antigravity",)
NEEDS_FIXING = 2  # intermittent more than this many times in tests/failure_history.json: "needs fixing"
HISTORY = ROOT / "tests" / "failure_history.json"
UNRELIABLE = ROOT / "tests" / "UNRELIABLE.md"
MIXED = "passed, not every time"  # a job that passed in one attempt on the commit and failed in another
# scripts/run_tests.py: "INTERMITTENT: <test> failed once, passed on rerun" in the log, and the annotation
# "::warning::INTERMITTENT: <test> - <first line of the first failure>"
INTERMITTENT = re.compile(r"INTERMITTENT: (tests[/\\][\w/\\.\-]+\.py)::(\S+)(?: failed once| - |$)")


def job_key(name: str) -> str:
    """'tests / windows-installed (windows-11-arm, odd)' -> 'windows-installed (windows-11-arm, odd)'."""
    return name.split(" / ")[-1].strip()


def base_name(name: str) -> str:
    """'tests / windows-installed (windows-11-arm, odd)' -> 'windows-installed'."""
    return job_key(name).split(" (")[0].strip()


# ------------------------------------------------------------------ what the runs say (no network: tested)
def run_kind(run: dict) -> str:
    """'push' (the build of a push to main or next), 'everything' (a run of everything: by hand, weekly, or a
    release's), or '' (a partial build of another branch, a pull request: not counted)."""
    if run.get("name") not in WORKFLOWS:
        return ""
    if run.get("name") == "release":
        return "everything"
    ev = run.get("event")
    if ev == "push" and run.get("head_branch") in FULL_BRANCHES:
        return "push"
    if ev in ("workflow_dispatch", "schedule"):
        return "everything"
    return ""


def attempt_state(job: dict) -> str:
    if job.get("status") != "completed":
        return "running"
    return {"success": "passed", "failure": "failed", "skipped": "skipped", "cancelled": "cancelled",
            "timed_out": "timed out"}.get(job.get("conclusion") or "", job.get("conclusion") or "?")


def job_results(runs: list[dict]) -> dict[str, dict]:
    """runs: [{id, kind, jobs: [every attempt of every job]}] -> {job key: {state, attempts, first_failed, passed_in}}.
    state: 'passed' (every finished attempt passed), MIXED (one passed and another failed: it counts as passed, and
    the report says so), 'failed' (every finished attempt failed and none is running), 'running', or 'skipped' (it
    never ran here)."""
    out: dict[str, dict] = {}
    for r in runs:
        for j in r["jobs"]:
            s = attempt_state(j)
            if s == "skipped":
                out.setdefault(job_key(j["name"]), {"attempts": []})
                continue
            out.setdefault(job_key(j["name"]), {"attempts": []})["attempts"].append(
                {"run": r["id"], "kind": r["kind"], "attempt": j.get("run_attempt") or 1, "id": j.get("id"),
                 "state": s, "when": j.get("started_at") or ""})
    for e in out.values():
        at = sorted(e["attempts"], key=lambda a: (a["when"], a["run"], a["attempt"]))
        e["attempts"] = at
        states = [a["state"] for a in at]
        passed = [a for a in at if a["state"] == "passed"]
        e["passed_in"] = passed[0] if passed else None
        e["first_failed"] = next((a for a in at if a["state"] not in ("passed", "running")), None)
        if passed:
            e["state"] = MIXED if e["first_failed"] else "passed"
        elif "running" in states:
            e["state"] = "running"
        elif states:
            e["state"] = "failed" if "failed" in states else states[-1]
        else:
            e["state"] = "skipped"
    return out


def gate(results: dict[str, dict], names: tuple) -> tuple[str, list[str]]:
    """('green' | 'red' | 'pending', reasons) of the jobs whose base name is in `names`. Green: each of them ran on
    the commit and every one has passed in some attempt. Red: one has failed in every attempt and none is running.
    Pending: otherwise (one still running, or one never ran)."""
    red, pending = [], []
    for n in names:
        keys = [k for k in results if k.split(" (")[0] == n]
        ran = [k for k in keys if results[k]["state"] != "skipped"]
        if not ran:
            pending.append(f"{n} never ran on this commit")
            continue
        for k in sorted(ran):
            s = results[k]["state"]
            if s in ("failed", "cancelled", "timed out", "?"):
                red.append(f"{k} {s}")
            elif s == "running":
                pending.append(f"{k} is still running")
    if red:
        return "red", red
    if pending:
        return "pending", pending
    return "green", []


def verdicts(results: dict[str, dict], runs: list[dict]) -> dict:
    """The MAIN and TAG verdicts of one commit, with their reasons."""
    main_state, main_why = gate(results, GATE_MAIN)
    tag_state, tag_why = gate(results, GATE_TAG)
    every = [r for r in runs if r["kind"] == "everything"]
    finished = [r for r in every if r.get("status") == "completed"]
    if main_state == "green":
        main = ("GREEN", "every job a push to main runs has passed on this commit")
    elif main_state == "red":
        main = ("RED", "; ".join(main_why))
    else:
        main = ("NOT KNOWN YET", "; ".join(main_why))
    if main[0] != "GREEN":
        tag = ("NOT ALLOWED", "main is not green on this commit")
    elif not finished:
        tag = ("NOT ALLOWED", "no run of everything has finished on this commit: `gh workflow run tests.yml --ref main`"
               + (" (one is running)" if every else ""))
    elif tag_state != "green":
        tag = ("NOT ALLOWED", "; ".join(tag_why))
    else:
        reruns = sorted(k for k, e in results.items() if e["state"] == MIXED and k.split(" (")[0] in GATE_TAG)
        tag = ("ALLOWED", "every job a release runs has passed on this commit"
               + (f"; not every time: {', '.join(reruns)} (their failures are listed above: write them down)"
                  if reruns else ""))
    return {"main": main, "tag": tag}


def read_unreliable(path: Path = UNRELIABLE) -> dict[str, str]:
    """'tests/x.py::test_name' (or a check of an installed-app script, 'tests/windows_installed.py::its own window
    is there') -> what is said of it. One line per test, "<nodeid> | <state> | <note>" (a leading "- " and
    backticks around the id are allowed), or "- `nodeid`: note". A browser test's engine in brackets is dropped.
    A missing file, and any other line, is no entry."""
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return {}
    out = {}
    for ln in text.splitlines():
        ln = ln.strip()
        if ln.startswith(("- ", "* ")):
            ln = ln[2:].strip()
        if "|" in ln:
            node, rest = ln.split("|", 1)
            why = " | ".join(p.strip() for p in rest.split("|") if p.strip())
        else:
            m = re.match(r"^`([^`]+)`:?\s*(.*)$", ln)
            if not m:
                continue
            node, why = m.group(1), m.group(2)
        node = node.strip().strip("`").strip()
        if not re.match(r"^tests[/\\][^:]+\.py::\S", node):
            continue
        file, test = node.split("::", 1)
        test = test if "[" not in test or " " in test else fh.bare(test)
        out[f"{file.replace(chr(92), '/')}::{test}"] = why.strip()
    return out


def needs_fixing(history: dict, limit: int = NEEDS_FIXING) -> list[dict]:
    """The tests tests/failure_history.json counts as intermittent more than `limit` times, the most first."""
    rows = history.get("intermittent") if isinstance(history, dict) else None
    out = [e for e in rows if isinstance(e, dict) and isinstance(e.get("count"), int) and e["count"] > limit] \
        if isinstance(rows, list) else []
    return sorted(out, key=lambda e: (-e["count"], e.get("file", ""), e.get("test", "")))


def intermittent_of(notes: list[dict], log_lines: list[str]) -> list[dict]:
    """The tests a job ran again and that then passed, from its annotations and its log."""
    got: dict[tuple, dict] = {}
    texts = [str(a.get("message") or "") + "\n" + str(a.get("title") or "") for a in notes]
    for ln in [ln for t in texts for ln in t.splitlines()] + list(log_lines):
        m = INTERMITTENT.search(ln)
        if m:
            got.setdefault((m.group(1), m.group(2)), {"file": m.group(1).replace("\\", "/"), "test": m.group(2)})
    return list(got.values())


# ------------------------------------------------------------------ GitHub, through gh
def gh_json(path: str):
    return json.loads(fh.gh("api", path))


def cache_dir() -> Path:
    d = Path(os.environ.get("RB_STATUS_CACHE") or Path(tempfile.gettempdir()) / "rb-main-status")
    d.mkdir(parents=True, exist_ok=True)
    return d


def job_log(repo: str, job_id, ask=fh.gh) -> str:
    """A finished job attempt's log, kept in a temporary folder (it does not change once the job has finished)."""
    at = cache_dir() / f"{job_id}.log"
    if at.exists():
        return at.read_text(encoding="utf-8", errors="replace")
    try:
        text = ask("api", "--allow-escape-sequences", f"repos/{repo}/actions/jobs/{job_id}/logs")
    except fh.NoGh:
        return ""
    if text:
        at.write_text(text, encoding="utf-8")
    return text


def resolve(repo: str, ref: str, api=gh_json) -> dict:
    c = api(f"repos/{repo}/commits/{ref}")
    return {"sha": c["sha"], "title": (c.get("commit", {}).get("message") or "").splitlines()[0][:100]}


def runs_of(repo: str, sha: str, api=gh_json) -> list[dict]:
    """The counted runs on one commit, each with every attempt of every job."""
    got = api(f"repos/{repo}/actions/runs?head_sha={sha}&per_page=100").get("workflow_runs", [])
    out = []
    for r in got:
        kind = run_kind(r)
        if not kind:
            continue
        jobs = api(f"repos/{repo}/actions/runs/{r['id']}/jobs?per_page=100&filter=all").get("jobs", [])
        out.append({"id": r["id"], "kind": kind, "name": r.get("name"), "event": r.get("event"),
                    "branch": r.get("head_branch") or "", "status": r.get("status"), "conclusion": r.get("conclusion"),
                    "attempts": r.get("run_attempt") or 1, "created": r.get("created_at") or "", "jobs": jobs})
    return sorted(out, key=lambda r: r["created"])


def first_failures(repo: str, runs: list[dict], defined, names, api=gh_json, ask=fh.gh) -> list[dict]:
    """[{job, run, attempt, file, test, why}] for every failed job attempt, from its log (a finished attempt) or the
    "FAILED so far" annotations (a running one), plus the tests a passing job ran again (INTERMITTENT)."""
    out = []
    for r in runs:
        for j in r["jobs"]:
            key, s = job_key(j["name"]), attempt_state(j)
            where = {"job": key, "run": r["id"], "attempt": j.get("run_attempt") or 1}
            base = base_name(j["name"])
            if base not in GATE_TAG + SHOWN:
                continue
            if s == "passed" and base in ("pytest", "windows", "platforms"):
                try:
                    notes = api(f"repos/{repo}/check-runs/{j['id']}/annotations?per_page=100")
                except fh.NoGh:
                    notes = []
                for f in intermittent_of(notes if isinstance(notes, list) else [], []):
                    out.append({**where, **f, "why": "", "intermittent": True})
                continue
            if s == "running":
                try:
                    notes = api(f"repos/{repo}/check-runs/{j['id']}/annotations?per_page=100")
                except fh.NoGh:
                    notes = []
                lines = [ln for a in notes if a.get("annotation_level") == "failure"
                         for ln in str(a.get("message") or "").splitlines()]
                out += [{**where, **f, "running": True} for f in fh.pytest_failures(lines, defined)]
                continue
            if s in ("passed", "skipped"):
                continue
            lines = fh.clean(job_log(repo, j["id"], ask))
            found = [{**where, **f} for f in fh.pytest_failures(lines, defined)]
            found += [{**where, "file": c["script"], "test": c["check"], "why": c["why"]}
                      for c in fh.script_failures(lines, names)]
            for f in intermittent_of([], lines):
                found.append({**where, **f, "why": "", "intermittent": True})
            if not [f for f in found if not f.get("intermittent")]:
                step = next((st["name"] for st in j.get("steps") or []
                             if st.get("conclusion") not in ("success", "skipped", None)), "")
                found.append({**where, "file": "", "test": "",
                              "why": f"the job ended as {s}" + (f" in its step \"{step}\"" if step else "")})
            out += found
    return out


def read(repo: str, ref: str = "main", api=gh_json, ask=fh.gh, defined=None, names=None,
         history=None, unreliable=None) -> dict:
    """Everything the report says about one commit, as a dict (see render)."""
    c = resolve(repo, ref, api)
    runs = runs_of(repo, c["sha"], api)
    results = job_results(runs)
    defined = fh.where_defined() if defined is None else defined
    names = fh.check_names() if names is None else names
    if history is None:
        try:
            history = json.loads(HISTORY.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            history = {}
    unreliable = read_unreliable() if unreliable is None else unreliable
    fails = first_failures(repo, runs, defined, names, api, ask)
    for f in fails:
        name = f"{f['file']}::{fh.bare(f['test'])}" if f["test"] else ""
        f["unreliable"] = unreliable.get(name, unreliable.get(f"{f['file']}::{f['test']}", None)) if name else None
    v = verdicts(results, runs)
    return {"repo": repo, "ref": ref, "sha": c["sha"], "title": c["title"],
            "runs": [{k: r[k] for k in ("id", "kind", "name", "event", "branch", "status", "conclusion", "attempts")}
                     for r in runs],
            "jobs": {k: {"state": e["state"], "passed_in": e["passed_in"], "first_failed": e["first_failed"]}
                     for k, e in sorted(results.items())},
            "failures": fails, "needs_fixing": needs_fixing(history), "unreliable": unreliable,
            "main": v["main"], "tag": v["tag"]}


# ------------------------------------------------------------------ saying it
def render(d: dict) -> str:
    sha = d["sha"][:7]
    out = [f"{d['ref']} at {sha}: {d['title']}"]
    push = [r for r in d["runs"] if r["kind"] == "push"]
    every = [r for r in d["runs"] if r["kind"] == "everything"]

    def run_line(r):
        state = r["status"] if r["status"] != "completed" else (r["conclusion"] or "?")
        att = f", {r['attempts']} attempts" if r["attempts"] > 1 else ""
        return f"run {r['id']} ({r['name']}, {r['event']} {r['branch']}{att}): {state}"
    out.append("Build of a push: " + ("; ".join(run_line(r) for r in push) if push else "none on this commit"))
    out.append("Run of everything: " + ("; ".join(run_line(r) for r in every) if every
                                         else "none on this commit (gh workflow run tests.yml --ref main)"))
    out += ["", "Jobs (passed = passed in at least one attempt on this commit):"]
    for k, e in d["jobs"].items():
        base = k.split(" (")[0]
        if base not in GATE_TAG + SHOWN:
            continue
        if e["state"] == "skipped" and ("${{" in k or any(o.split(" (")[0] == base and o != k for o in d["jobs"])):
            continue  # a job a run skipped (GitHub names it with its unfilled matrix), or that another run ran
        note = ""
        if e["state"] == MIXED:
            ff, p = e["first_failed"], e["passed_in"]
            note = f"  (failed in run {ff['run']} attempt {ff['attempt']}, passed in run {p['run']} attempt {p['attempt']})"
        tag = "" if base in GATE_MAIN else "  [tag only]" if base in GATE_TAG else "  [shown only]"
        out.append(f"  {k:45} {e['state']}{note}{tag}")
    real = [f for f in d["failures"] if not f.get("intermittent")]
    inter = [f for f in d["failures"] if f.get("intermittent")]
    out += ["", "Failed the first time (each failed job attempt):" if real else "Failed the first time: nothing."]
    for f in real:
        name = f"{f['file']}::{f['test']}" if f["test"] else "(no test named)"
        extra = "  [still running]" if f.get("running") else ""
        if f.get("unreliable") is not None:
            extra += "  [listed in tests/UNRELIABLE.md]"
        out.append(f"  {f['job']} (run {f['run']} attempt {f['attempt']}): {name}{extra}")
        if f.get("why"):
            out.append(f"      {f['why'][:200]}")
    if inter:
        out += ["", "INTERMITTENT (failed once, passed when the job ran it again; the job passed):"]
        for f in inter:
            out.append(f"  {f['job']} (run {f['run']} attempt {f['attempt']}): {f['file']}::{f['test']}")
    if d["needs_fixing"]:
        out += ["", f"Needs fixing (intermittent more than {NEEDS_FIXING} times in tests/failure_history.json):"]
        for e in d["needs_fixing"]:
            out.append(f"  {e.get('file')}::{e.get('test')}  {e['count']} times, last {str(e.get('last', ''))[:10]}")
    if d["unreliable"]:
        out += ["", f"Known unreliable (tests/UNRELIABLE.md): {len(d['unreliable'])} tests and checks."]
    out += ["", f"MAIN: {d['main'][0]} ({d['main'][1]})", f"TAG: {d['tag'][0]} ({d['tag'][1]})"]
    return "\n".join(out)


def exit_code(d: dict, for_tag: bool = False) -> int:
    if for_tag:
        return 0 if d["tag"][0] == "ALLOWED" else 2 if d["main"][0] == "NOT KNOWN YET" else 1
    return {"GREEN": 0, "RED": 1}.get(d["main"][0], 2)


def git(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace")


def promote(d: dict, say=print, run=git) -> int:
    """Move main to the tested commit `d` with an ordinary push (only a fast-forward goes through)."""
    if d["main"][0] != "GREEN":
        say(f"Not promoted: {d['sha'][:7]} is not green ({d['main'][1]}).")
        return exit_code(d)
    for args in (("fetch", "-q", "origin", d["sha"]), ("push", "origin", f"{d['sha']}:refs/heads/main")):
        r = run(*args)
        if r.returncode != 0:
            say(f"Not promoted: git {' '.join(args)} failed: {(r.stderr or r.stdout).strip()}\n"
                "If main has moved, rebase onto origin/main, push to next again and wait for its build.")
            return 1
    say(f"main is now {d['sha'][:7]}.")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--branch", default="main", help="the branch whose head to look at (default main)")
    ap.add_argument("--sha", help="one commit instead of the branch's head")
    ap.add_argument("--repo", help="owner/name (default: this checkout's repository)")
    ap.add_argument("--tag", action="store_true", help="exit 0 only when the commit may be tagged")
    ap.add_argument("--promote", action="store_true",
                    help="push the commit (default: next's head) to main when it is green")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--wait", action="store_true", help="ask again every minute until there is a verdict")
    ap.add_argument("--timeout", type=int, default=90, help="with --wait: give up after this many minutes (default 90)")
    a = ap.parse_args(argv)
    ref = a.sha or ("next" if a.promote and a.branch == "main" else a.branch)
    end = time.time() + a.timeout * 60
    while True:
        try:
            d = read(fh.repo_name(a.repo), ref)
        except (fh.NoGh, ValueError, KeyError, TypeError) as e:
            print(f"MAIN: NOT KNOWN (GitHub could not be asked: {e}). Nothing is assumed: look at the Actions page.",
                  file=sys.stderr)
            return 3
        if not a.wait or d["main"][0] != "NOT KNOWN YET" or time.time() > end:
            break
        print(f"{time.strftime('%H:%M')} {d['sha'][:7]}: {d['main'][1]}", flush=True)
        time.sleep(60)
    print(json.dumps(d, indent=1) if a.json else render(d), flush=True)
    if a.promote:
        return promote(d)
    return exit_code(d, a.tag)


if __name__ == "__main__":
    sys.exit(main())
