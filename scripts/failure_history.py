"""Rebuild tests/failure_history.json: how often each test file failed in the latest CI and release runs.

    python scripts/failure_history.py                 # the last 200 runs of the tests and release workflows
    python scripts/failure_history.py --runs 400      # a longer window
    python scripts/failure_history.py --report        # print the table, write nothing
    python scripts/failure_history.py --cache DIR     # keep the downloaded logs in DIR (a second run is quick)

A full test run starts with the files that failed most (tests/suite_order.py reads the file this writes), and the
Windows and Mac scripts run their independent checks in the same order of failures. The counting: every attempt of
every run in the window is read with the GitHub command line (`gh`, signed in), and in each failed job's log
- pytest's failures: "FAILED tests/x.py::test_name" and "ERROR ..." summary lines, the "FAILED so far" lines the
  run prints as each test fails (there even when the job was cut off), the headers of the FAILURES section (the Linux job prints no summary lines; the file is found from the test's name and the traceback), a
  worker that crashed while running a test, and a test that ran into its time limit;
- the installed-app scripts' own lists (tests/windows_update.py and the like print "FAIL  name: reason");
- and for every failed job the step that failed, since a job also fails before its tests start (an install step).
A file counts once per job attempt in which any of its tests failed, a test once per job attempt (the browser
engine in brackets is not part of the test's name here). Nothing but file names, test names, counts and dates is
written: no log text, no account names, no tokens. Hand-kept entries under "local" in the file (failures seen on a
developer's own machine) are carried over as they are.
"""
from __future__ import annotations

import argparse
import datetime
import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TESTS = ROOT / "tests"
OUT = TESTS / "failure_history.json"
WORKFLOWS = ("tests", "release")
SCRIPTS = ("windows_update.py", "windows_installed.py", "windows_speed.py", "mac_update.py")
STAMP = re.compile(r"^﻿?\d{4}-\d\d-\d\dT[\d:.]+Z ?")
ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
SUMMARY = re.compile(r"^(FAILED|ERROR) (tests[/\\][\w/\\.\-]+\.py)::(\S+)(?: - (.*))?$")
SO_FAR = re.compile(r"^FAILED so far: (tests[/\\][\w/\\.\-]+\.py)::(\S+)(?: \((?:setup|teardown)\))?(?: - (.*))?$")
HEADER = re.compile(r"^_+ (?:ERROR at (?:setup|teardown) of )?([\w\[\]\-., /\\:]+?) _+$")
SECTION = re.compile(r"^=+ (FAILURES|ERRORS) =+$")
ANY_SECTION = re.compile(r"^=+ .* =+$")
TRACE = re.compile(r"^(tests[/\\][\w/\\.\-]+\.py):\d+: ")
CRASH = re.compile(r"crashed while running ['\"](tests[/\\][\w/\\.\-]+\.py)::([^'\"]+)['\"]")
RUN_SCRIPT = re.compile(r"tests[/\\](windows_\w+|mac_\w+)\.py")
SCRIPT_FAIL = re.compile(r"^FAIL  (.+)$")
REASON = re.compile(r"^(.*?): ([A-Z]\w*(?:Error|Exception|Exit|Interrupt|Timeout))\b:? ?(.*)$")


# ------------------------------------------------------------------ reading a log (no network: tested)
def clean(text: str) -> list[str]:
    return [ANSI.sub("", STAMP.sub("", ln)).rstrip() for ln in text.splitlines()]


def bare(test: str) -> str:
    """test_x[webkit-1] -> test_x: the per-test count is by function, whatever the engine or the parameters."""
    return test.split("[", 1)[0].split("::")[-1]


def where_defined(tests: Path = TESTS) -> dict[str, list[str]]:
    """Test function name -> the test files that define it (posix paths from the project folder)."""
    out: dict[str, list[str]] = {}
    for p in sorted(tests.rglob("test_*.py")):
        try:
            text = p.read_text(encoding="utf-8")
        except OSError:
            continue
        rel = p.relative_to(tests.parent).as_posix()
        for name in set(re.findall(r"^\s*(?:async )?def (test_\w+)\(", text, re.M)):
            out.setdefault(name, []).append(rel)
    return out


def pytest_failures(lines: list[str], defined: dict[str, list[str]]) -> list[dict]:
    """[{file, test, why}] of one pytest job's log, each test (with its parameters) once."""
    got: dict[tuple, dict] = {}

    def add(file: str | None, test: str, why: str = ""):
        file = file.replace("\\", "/") if file else None
        if file is None:
            homes = defined.get(bare(test), [])
            file = homes[0] if len(homes) == 1 else None
        if file is None:
            return
        cur = got.setdefault((file, test), {"file": file, "test": test, "why": ""})
        if why and not cur["why"]:
            cur["why"] = why[:200]

    section, block = False, None  # block: [name, lines]

    def close(b):
        if not b:
            return
        name, body = b
        test = name.replace("\\", "/")
        why = next((ln[1:].strip() for ln in body if ln.startswith("E ")), "")
        if "::" in test and test.startswith("tests/"):  # a crashed worker's header is the whole node id
            file, test = test.split("::", 1)
            return add(file, test, why)
        if not test.startswith("test_"):
            return
        seen = [m.group(1).replace("\\", "/") for m in map(TRACE.match, body) if m]
        homes = defined.get(bare(test), [])
        file = next((f for f in seen if f in homes), None) or (homes[0] if len(homes) == 1 else None)
        if file is None:  # a test this checkout doesn't know: the first test file in its traceback
            file = next((f for f in seen if Path(f).name.startswith("test_")), None)
        add(file, test, why)

    for ln in lines:
        m = SUMMARY.match(ln)
        if m:
            add(m.group(2), m.group(3), m.group(4) or "")
            continue
        m = SO_FAR.match(ln)  # tests/conftest.py says each failure as it happens: there even when the job was cut off
        if m:
            add(m.group(1), m.group(2), m.group(3) or "")
            continue
        for c in CRASH.finditer(ln):
            add(c.group(1), c.group(2), "the worker crashed or the test ran into its time limit")
        if SECTION.match(ln):
            close(block)
            section, block = True, None
        elif section and ANY_SECTION.match(ln):
            close(block)
            section, block = False, None
        elif section:
            h = HEADER.match(ln)
            if h:
                close(block)
                block = [h.group(1).strip(), []]
            elif block:
                block[1].append(ln)
    close(block)
    return list(got.values())


def check_names(tests: Path = TESTS) -> dict[str, list[str]]:
    """Script file name -> the names of its checks, in the order the file has them."""
    out = {}
    for s in SCRIPTS:
        try:
            text = (tests / s).read_text(encoding="utf-8")
        except OSError:
            continue
        out[s] = [a or b for a, b in re.findall(r'@(?:\w+\.)?check\(\s*f?(?:"((?:[^"\\]|\\.)*)"|\'((?:[^\'\\]|\\.)*)\')', text)]
    return out


def script_failures(lines: list[str], names: dict[str, list[str]]) -> list[dict]:
    """[{script, check, why}] of one installed-app job's log: its "FAIL  name: reason" lines."""
    out, script, seen = [], None, set()
    for ln in lines:
        if ln.startswith("##[group]Run ") or ln.lstrip().startswith("python "):
            m = RUN_SCRIPT.search(ln)
            if m:
                script = m.group(1) + ".py"
        m = SCRIPT_FAIL.match(ln)
        if not m:
            continue
        rest = m.group(1)
        known = [n for s in ([script] if script in names else names) for n in names[s] if rest.startswith(n + ":")]
        if known:
            name = max(known, key=len)
            why = rest[len(name) + 1:].strip()
        else:
            r = REASON.match(rest)
            name, why = (r.group(1), (r.group(2) + ": " + r.group(3)).strip(": ")) if r else (rest, "")
        owner = script or next((s for s, ns in names.items() if name in ns), "")
        if (owner, name) not in seen:
            seen.add((owner, name))
            out.append({"script": "tests/" + owner if owner else "", "check": name, "why": why[:200]})
    return out


def job_kind(name: str) -> str:
    """'tests / platforms (macos-latest, 3.12)' -> 'platforms mac'; the Linux job 'pytest' -> 'linux'."""
    name = name.split(" / ")[-1].strip()
    base = name.split(" (")[0]
    arg = name[len(base):].strip(" ()")
    if base == "pytest":
        return "linux"
    if base in ("platforms", "antigravity"):
        return base + " " + ("mac" if "macos" in arg else "windows" if "windows" in arg else "ubuntu")
    return (base + " " + arg).strip() if arg else base


# ------------------------------------------------------------------ the count (no network: tested)
def tally(jobs: list[dict]) -> dict:
    """jobs: [{kind, when, failures: [...], checks: [...]}], one per failed job attempt -> the file's content."""
    files: dict[str, dict] = {}
    checks: dict[tuple, dict] = {}
    steps: dict[tuple, dict] = {}
    for j in jobs:
        if j.get("step"):
            e = steps.setdefault((j["kind"], j["step"]), {"job": j["kind"], "step": j["step"], "count": 0, "last": ""})
            e["count"] += 1
            e["last"] = max(e["last"], j["when"])
        per_file: dict[str, set] = {}
        for f in j.get("failures", []):
            per_file.setdefault(f["file"], set()).add(bare(f["test"]))
        for file, names in per_file.items():
            e = files.setdefault(file, {"file": file, "count": 0, "last": "", "jobs": {}, "tests": {}})
            e["count"] += 1
            e["last"] = max(e["last"], j["when"])
            e["jobs"][j["kind"]] = e["jobs"].get(j["kind"], 0) + 1
            for n in names:
                e["tests"][n] = e["tests"].get(n, 0) + 1
        for c in j.get("checks", []):
            e = checks.setdefault((c["script"], c["check"]),
                                  {"script": c["script"], "check": c["check"], "count": 0, "last": "", "jobs": {}})
            e["count"] += 1
            e["last"] = max(e["last"], j["when"])
            e["jobs"][j["kind"]] = e["jobs"].get(j["kind"], 0) + 1

    def key(e):
        return (-e["count"], [-ord(c) for c in e["last"]], e.get("file") or e.get("job") or e["script"] + e["check"])
    for e in list(files.values()) + list(checks.values()):
        if "tests" in e:
            e["tests"] = dict(sorted(e["tests"].items(), key=lambda kv: (-kv[1], kv[0])))
        e["jobs"] = dict(sorted(e["jobs"].items()))
    return {"files": sorted(files.values(), key=key), "checks": sorted(checks.values(), key=key),
            "steps": sorted(steps.values(), key=key)}


# ------------------------------------------------------------------ GitHub, through gh
class NoGh(Exception):
    pass


def gh(*args: str) -> str:
    try:
        r = subprocess.run(["gh", *args], capture_output=True, text=True, encoding="utf-8", errors="replace", cwd=ROOT)
    except OSError as e:
        raise NoGh("the GitHub command line (gh) is not installed: https://cli.github.com") from e
    if r.returncode != 0:
        said = (r.stderr or r.stdout).strip()
        raise NoGh(said.splitlines()[-1] if said else "gh failed")
    return r.stdout


def repo_name(given: str | None) -> str:
    if given:
        return given
    return json.loads(gh("repo", "view", "--json", "nameWithOwner"))["nameWithOwner"]


def collect(repo: str | None, runs: int, cache: Path | None, say=print) -> tuple[list[dict], dict]:
    """The failed job attempts of the last `runs` runs of the tests and release workflows, read from their logs."""
    try:
        subprocess.run(["gh", "auth", "status"], capture_output=True, check=True, cwd=ROOT)
    except OSError as e:
        raise NoGh("the GitHub command line (gh) is not installed: https://cli.github.com") from e
    except subprocess.CalledProcessError as e:
        raise NoGh("gh is not signed in: run `gh auth login` first") from e
    repo = repo_name(repo)
    listed, page = [], 1
    while len(listed) < runs and page <= 10:
        got = json.loads(gh("api", f"repos/{repo}/actions/runs?per_page=100&page={page}"))["workflow_runs"]
        if not got:
            break
        listed += [r for r in got if r["name"] in WORKFLOWS]
        page += 1
    listed = listed[:runs]
    defined, names = where_defined(), check_names()
    jobs, attempts = [], 0
    for r in listed:
        for attempt in range(1, int(r.get("run_attempt") or 1) + 1):
            attempts += 1
            try:
                js = json.loads(gh("api", f"repos/{repo}/actions/runs/{r['id']}/attempts/{attempt}/jobs?per_page=100"))["jobs"]
            except NoGh:
                continue  # an attempt GitHub no longer keeps
            for j in js:
                if j.get("conclusion") != "failure":
                    continue
                at = cache / f"{j['id']}.log" if cache else None
                if at and at.exists():
                    text = at.read_text(encoding="utf-8", errors="replace")
                else:
                    try:
                        text = gh("api", "--allow-escape-sequences", f"repos/{repo}/actions/jobs/{j['id']}/logs")
                    except NoGh:
                        text = ""  # the log is gone (GitHub keeps them 90 days)
                    if at:
                        at.parent.mkdir(parents=True, exist_ok=True)
                        at.write_text(text, encoding="utf-8")
                lines = clean(text)
                job = {"kind": job_kind(j["name"]), "when": (j.get("started_at") or r["created_at"]),
                       "run": r["id"], "attempt": attempt,
                       "step": next((s["name"] for s in j.get("steps") or [] if s.get("conclusion") == "failure"), ""), "workflow": r["name"], "ref": r.get("head_branch") or "",
                       "failures": pytest_failures(lines, defined), "checks": script_failures(lines, names),
                       "read": bool(text)}
                jobs.append(job)
                say(f"  {r['name']} {r['id']} attempt {attempt}  {job['kind']}: "
                    f"{len(job['failures'])} tests, {len(job['checks'])} checks" + ("" if text else "  (no log)"))
    window = {"workflows": list(WORKFLOWS), "runs": len(listed), "attempts": attempts, "failed_jobs": len(jobs),
              "from": min((r["created_at"] for r in listed), default=""),
              "to": max((r["created_at"] for r in listed), default="")}
    return jobs, window


def table(data: dict, top: int = 25) -> str:
    w = data.get("window", {})
    out = [f"{w.get('runs', 0)} runs ({w.get('attempts', 0)} attempts, {w.get('failed_jobs', 0)} failed jobs), "
           f"{w.get('from', '')} to {w.get('to', '')}", "", "count  last        file  (jobs; tests)"]
    for e in data["files"][:top]:
        jobs = ", ".join(f"{k} {v}" for k, v in e["jobs"].items())
        tests = ", ".join(f"{k} {v}" for k, v in list(e["tests"].items())[:3])
        out.append(f"{e['count']:5d}  {e['last'][:10]}  {e['file']}  ({jobs}; {tests})")
    out += ["", "count  last        check of an installed-app script  (jobs)"]
    for e in data.get("checks", [])[:top]:
        jobs = ", ".join(f"{k} {v}" for k, v in e["jobs"].items())
        out.append(f"{e['count']:5d}  {e['last'][:10]}  {Path(e['script']).name}: {e['check']}  ({jobs})")
    out += ["", "count  last        job: the step that failed"]
    for e in data.get("steps", [])[:top]:
        out.append(f"{e['count']:5d}  {e['last'][:10]}  {e['job']}: {e['step']}")
    return "\n".join(out)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--runs", type=int, default=200, help="how many of the latest runs to read (default 200, about a week of work)")
    ap.add_argument("--repo", help="owner/name (default: this checkout's repository)")
    ap.add_argument("--cache", type=Path, help="a folder to keep the downloaded logs in")
    ap.add_argument("--report", action="store_true", help="print the table and write nothing")
    ap.add_argument("--details", type=Path, help="also write every failure with its reason to this file (not for the repository)")
    a = ap.parse_args()
    try:
        jobs, window = collect(a.repo, a.runs, a.cache)
    except NoGh as e:
        print(f"The failure history was not rebuilt: {e}\n{OUT.relative_to(ROOT)} is left as it is.", file=sys.stderr)
        return 2
    data = {"made": datetime.date.today().isoformat(), "window": window, **tally(jobs), "local": []}
    try:
        data["local"] = [e for e in json.loads(OUT.read_text(encoding="utf-8")).get("local", []) if isinstance(e, dict)]
    except (OSError, ValueError, AttributeError):
        pass
    if a.details:
        a.details.write_text(json.dumps(jobs, indent=1, ensure_ascii=False), encoding="utf-8")
    print(table(data))
    if not a.report:
        OUT.write_text(json.dumps(data, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
        print(f"\nwrote {OUT.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
