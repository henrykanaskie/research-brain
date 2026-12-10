"""Keep tests/failure_history.json: which tests failed in the CI and release runs of the last 30 days, where and when.

    python scripts/failure_history.py               # read the runs not read yet, write the history and tests/FAILURES.md
    python scripts/failure_history.py --report      # print tests/FAILURES.md from the history as it is (no network)
    python scripts/failure_history.py --rescore     # count again from the history as it is (no network) and write
    python scripts/failure_history.py --dry-run     # read the new runs and print the table, write nothing
    python scripts/failure_history.py --cache DIR   # keep the downloaded logs in DIR
    python scripts/failure_history.py --max-seconds 120   # in CI: read the newest runs for 2 minutes, the rest later

It keeps itself up to date without a commit: in CI the jobs that run the suite run it first (with the workflow's
own token), so each job is ordered by the runs finished before it started; locally, run it before a push and commit
the two files it writes.

A full test run starts with the files that failed most (tests/suite_order.py reads the file this writes): on each CI
job those that failed most on that job, then on its platform, then anywhere. The Windows and Mac scripts run their
independent checks in the same order of failures.

WHAT IS READ. Every finished run of the tests and release workflows of the last WINDOW_DAYS days, on main and next
(the branches whose build is the whole suite; a release runs on its tag), every attempt of each. A run attempt is read
once: its key ("run/attempt") is kept in the file, so running this again reads only what is new, and a run read twice
counts once. In a job that failed or was cut off (by its time limit, or cancelled): its log (pytest's FAILED and ERROR
lines, the headers of its FAILURES section, the "FAILED so far" lines printed as each test fails, a crashed worker,
the installed-app scripts' "FAIL  name: reason" lines, the step that failed) and its annotations (the "FAILED so far"
lines are there too, also when the job was cut off). In a job that passed: its annotations, for the browser tests
that failed once and passed when the job ran them again ("::warning::INTERMITTENT: <test> - <first error line>",
scripts/run_tests.py), since INTERMITTENT_SINCE.

HOW IT COUNTS. A test (file::name, without the browser engine or parameters in brackets) counts once per job attempt
in which it failed; one that failed and then passed on the rerun counts as a failure (and also as intermittent). A
file counts once per job attempt in which any of its tests failed. Each failure weighs RECENT_WEIGHT when it is less
than RECENT_DAYS days old on the day the history was made, 1 when less than WINDOW_DAYS, nothing after that: a test
fixed last week sinks. A file's score is the sum of those weights, in all, per platform (linux, windows, mac) and per
job (linux = the pytest job, windows, platforms mac, ...). Hand-kept entries under "local" (failures seen on a
developer's own machine; platform "mac" unless they say otherwise) count the same way. Nothing but file names, test
names, job and step names, counts, run numbers and dates is written: no log text, no account names, no tokens.
"fixed" (hand-kept: a test or file, the commit that fixed it and its date) only feeds the state in tests/FAILURES.md.
"""
from __future__ import annotations

import argparse
import datetime
import json
import re
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TESTS = ROOT / "tests"
OUT = TESTS / "failure_history.json"
REPORT = TESTS / "FAILURES.md"
UNRELIABLE = TESTS / "UNRELIABLE.md"
WORKFLOWS = ("tests", "release")
BRANCHES = ("main", "next")  # tests.yml on these (and by hand, weekly) runs the whole suite; release.yml: any tag
WINDOW_DAYS = 30  # a failure older than this is dropped
RECENT_DAYS = 7  # a failure younger than this weighs RECENT_WEIGHT
RECENT_WEIGHT = 2
INTERMITTENT_SINCE = "2026-12-10"  # the first day a passing job could say INTERMITTENT (scripts/run_tests.py)
PYTEST_JOBS = ("linux", "windows", "platforms", "antigravity")  # the kinds of job that run pytest
BAD = ("failure", "cancelled", "timed_out")  # a job cut off by its time limit ends "cancelled"
TOP = 30  # tests in tests/FAILURES.md
SCRIPTS = ("windows_update.py", "windows_installed.py", "windows_speed.py", "mac_update.py")
STAMP = re.compile(r"^﻿?\d{4}-\d\d-\d\dT[\d:.]+Z ?")
ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
SUMMARY = re.compile(r"^(FAILED|ERROR) (tests[/\\][\w/\\.\-]+\.py)::(\S+)(?: - (.*))?$")
SO_FAR = re.compile(r"^FAILED so far: (tests[/\\][\w/\\.\-]+\.py)::(\S+)(?: \((?:setup|teardown)\))?(?: - (.*))?$")
INTERMITTENT = re.compile(r"INTERMITTENT: (tests[/\\][\w/\\.\-]+\.py)::(\S+)")
HEADER = re.compile(r"^_+ (?:ERROR at (?:setup|teardown) of )?([\w\[\]\-., /\\:]+?) _+$")
SECTION = re.compile(r"^=+ (FAILURES|ERRORS) =+$")
ANY_SECTION = re.compile(r"^=+ .* =+$")
TRACE = re.compile(r"^(tests[/\\][\w/\\.\-]+\.py):\d+: ")
CRASH = re.compile(r"crashed while running ['\"](tests[/\\][\w/\\.\-]+\.py)::([^'\"]+)['\"]")
RUN_SCRIPT = re.compile(r"tests[/\\](windows_\w+|mac_\w+)\.py")
SCRIPT_FAIL = re.compile(r"^FAIL  (.+)$")
REASON = re.compile(r"^(.*?): ([A-Z]\w*(?:Error|Exception|Exit|Interrupt|Timeout))\b:? ?(.*)$")
RULE = ("Each job runs first the test files that failed most on that job, then those that failed most on its "
        "platform, then those that failed most anywhere (a failure of the last 7 days weighs 2, of the last 30 days "
        "1), then the rest in the order they had; a file's tests stay together, in their own order.")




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



def platform_of(kind: str) -> str:
    """'platforms mac' -> 'mac', 'windows-installed windows-11-arm, odd' -> 'windows', 'linux' -> 'linux'."""
    return "windows" if "windows" in kind else "mac" if "mac" in kind else "linux"


def node(file: str, test: str) -> str:
    """tests/e2e/test_x.py, test_y[webkit-420] -> tests/e2e/test_x.py::test_y (a class, if any, is kept)."""
    return file.replace("\\", "/") + "::" + test.split("[", 1)[0]


def job_failures(lines: list[str], notes: list[dict], defined: dict[str, list[str]],
                 names: dict[str, list[str]]) -> tuple[dict[str, str], list[list[str]]]:
    """({test node: "failed" or "intermittent"}, [[script, check]]) of one job attempt, from its log (`lines`, cleaned;
    empty for a job that passed) and its annotations (`notes`, as GitHub gives them). A test that failed and passed on
    its rerun in the same job is "intermittent"."""
    tests: dict[str, str] = {}
    for f in pytest_failures(lines, defined):
        tests[node(f["file"], f["test"])] = "failed"
    said = [ln for a in notes if isinstance(a, dict)
            for ln in (str(a.get("message") or "") + "\n" + str(a.get("title") or "")).splitlines()]
    for ln in said:
        m = SO_FAR.match(ln.strip())
        if m:
            tests.setdefault(node(m.group(1), m.group(2)), "failed")
    for ln in said + lines:
        m = INTERMITTENT.search(ln)
        if m:
            tests[node(m.group(1), m.group(2))] = "intermittent"
    checks = [[c["script"], c["check"]] for c in script_failures(lines, names)] if lines else []
    return tests, checks


# ------------------------------------------------------------------ the count (no network: tested)
def day(when: str) -> datetime.date | None:
    try:
        return datetime.date.fromisoformat(str(when)[:10])
    except ValueError:
        return None


def weight(when: str, made: str) -> int:
    """RECENT_WEIGHT for a failure less than RECENT_DAYS days before `made`, 1 for less than WINDOW_DAYS, else 0."""
    d, m = day(when), day(made)
    if d is None or m is None:
        return 0
    age = max(0, (m - d).days)
    return RECENT_WEIGHT if age < RECENT_DAYS else 1 if age < WINDOW_DAYS else 0


def _bump(e: dict, kind: str, when: str, w: int) -> None:
    e["count"] += 1
    e["score"] += w
    e["first"] = min(e["first"] or when, when)
    e["last"] = max(e["last"], when)
    e["jobs"][kind] = e["jobs"].get(kind, 0) + 1


def _key(e: dict):
    return (-e["score"], -e["count"], [-ord(c) for c in e["last"]],
            e.get("test") or e.get("file") or e.get("job", "") + e.get("script", "") + e.get("check", "") + e.get("step", ""))


def summarize(events: list[dict], local: list[dict], made: str) -> dict:
    """The counts the order and the report read, from the job attempts kept (`events`) and the hand-kept `local`
    entries, weighed on the day `made`: files, tests, intermittent tests, installed-app checks and failed steps."""
    files: dict[str, dict] = {}
    tests: dict[str, dict] = {}
    checks: dict[tuple, dict] = {}
    steps: dict[tuple, dict] = {}
    flaky_last: dict[str, str] = {}

    def file_entry(f):
        return files.setdefault(f, {"file": f, "count": 0, "score": 0, "intermittent": 0, "first": "", "last": "",
                                    "jobs": {}, "job_scores": {}, "platform_scores": {}, "tests": {}})
    for ev in events:
        kind, when = ev["kind"], ev["when"]
        w = weight(when, made)
        if not w:
            continue
        if ev.get("step"):
            e = steps.setdefault((kind, ev["step"]), {"job": kind, "step": ev["step"], "count": 0, "score": 0,
                                                       "first": "", "last": "", "jobs": {}})
            _bump(e, kind, when, w)
        per_file: dict[str, dict[str, str]] = {}
        for n, how in ev.get("tests", {}).items():
            per_file.setdefault(n.split("::", 1)[0], {})[n] = how
            t = tests.setdefault(n, {"test": n, "count": 0, "score": 0, "intermittent": 0, "first": "", "last": "",
                                     "jobs": {}})
            _bump(t, kind, when, w)
            if how == "intermittent":
                t["intermittent"] += 1
                flaky_last[n] = max(flaky_last.get(n, ""), when)
        for f, got in per_file.items():
            e = file_entry(f)
            _bump(e, kind, when, w)
            e["intermittent"] += all(h == "intermittent" for h in got.values())
            e["job_scores"][kind] = e["job_scores"].get(kind, 0) + w
            p = platform_of(kind)
            e["platform_scores"][p] = e["platform_scores"].get(p, 0) + w
            for n in got:
                name = n.split("::", 1)[1]
                e["tests"][name] = e["tests"].get(name, 0) + 1
        for script, check in ev.get("checks", []):
            e = checks.setdefault((script, check), {"script": script, "check": check, "count": 0, "score": 0,
                                                    "first": "", "last": "", "jobs": {}})
            _bump(e, kind, when, w)
    for loc in local:
        f, count, last = loc.get("file"), loc.get("count"), loc.get("last") or ""
        if not isinstance(f, str) or isinstance(count, bool) or not isinstance(count, int) or count <= 0:
            continue
        w = weight(last, made)
        if not w:
            continue
        e = file_entry(f.replace("\\", "/"))
        p = str(loc.get("platform") or "mac")
        e["count"] += count
        e["score"] += count * w
        e["first"] = min(e["first"] or last, last)
        e["last"] = max(e["last"], last)
        e["jobs"]["local"] = e["jobs"].get("local", 0) + count
        e["job_scores"]["local"] = e["job_scores"].get("local", 0) + count * w
        e["platform_scores"][p] = e["platform_scores"].get(p, 0) + count * w
    for e in list(files.values()) + list(tests.values()) + list(checks.values()) + list(steps.values()):
        for part in ("jobs", "job_scores", "platform_scores"):
            if part in e:
                e[part] = dict(sorted(e[part].items()))
        if "tests" in e:
            e["tests"] = dict(sorted(e["tests"].items(), key=lambda kv: (-kv[1], kv[0])))
    tests_out = sorted(tests.values(), key=_key)
    flaky = [{"file": t["test"].split("::", 1)[0], "test": t["test"].split("::", 1)[1].split("::")[-1],
              "count": t["intermittent"], "last": flaky_last[t["test"]]} for t in tests_out if t["intermittent"]]
    return {"files": sorted(files.values(), key=_key), "tests": tests_out,
            "intermittent": sorted(flaky, key=lambda e: (-e["count"], e["file"], e["test"])),
            "checks": sorted(checks.values(), key=_key), "steps": sorted(steps.values(), key=_key)}


def merge(old: dict, new_events: list[dict], new_read: dict[str, str], made: str, window: dict) -> dict:
    """The history after a refresh: the job attempts already kept plus the new ones (each job once, by its id), the
    run attempts read (key "run/attempt" -> the run's date), both without what is older than WINDOW_DAYS, and the
    counts made again. Running it twice with the same runs gives the same file."""
    cut = (day(made) - datetime.timedelta(days=WINDOW_DAYS - 1)).isoformat()
    keep = {}
    for ev in list(old.get("events") or []) + list(new_events):
        if isinstance(ev, dict) and "job" in ev and str(ev.get("when", ""))[:10] >= cut:
            keep.setdefault(str(ev["job"]), ev)
    events = sorted(keep.values(), key=lambda e: (e["when"], str(e["job"])))
    read = {k: v for k, v in {**(old.get("read") or {}), **new_read}.items() if str(v)[:10] >= cut}
    local = [e for e in old.get("local") or [] if isinstance(e, dict)]
    fixed = [e for e in old.get("fixed") or [] if isinstance(e, dict)]
    runs = {k.split("/")[0] for k in read}
    window = {**window, "days": WINDOW_DAYS, "recent_days": RECENT_DAYS, "recent_weight": RECENT_WEIGHT,
              "from": min(read.values(), default=""), "to": max(read.values(), default=""),
              "runs": len(runs), "attempts": len(read), "failed_jobs": len(events)}
    return {"version": 2, "made": made, "rule": RULE, "window": window, **summarize(events, local, made),
            "local": local, "fixed": fixed, "read": dict(sorted(read.items())), "events": events}


def render(data: dict) -> str:
    """The history file's text: each entry of a list (a file, a test, a job attempt kept, ...) and each run attempt
    read on a line of its own, so a refresh shows in a diff as the lines it changed."""
    def one(v):
        return json.dumps(v, ensure_ascii=False)
    parts = []
    for k, v in data.items():
        if isinstance(v, list) and v:
            body = ",\n".join("  " + one(e) for e in v)
            parts.append(f" {one(k)}: [\n{body}\n ]")
        elif k == "read" and isinstance(v, dict) and v:
            body = ",\n".join(f"  {one(a)}: {one(b)}" for a, b in v.items())
            parts.append(f" {one(k)}: {{\n{body}\n }}")
        else:
            parts.append(f" {one(k)}: {one(v)}")
    return "{\n" + ",\n".join(parts) + "\n}\n"


# ------------------------------------------------------------------ the report (no network: tested)
def unreliable(path: Path = UNRELIABLE) -> dict[str, str]:
    """Test or check -> its state, from tests/UNRELIABLE.md: lines "<test> | <state> | <note>" and
    "- `<test>`: (where) note" (state "listed")."""
    out: dict[str, str] = {}
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return out
    for ln in text.splitlines():
        parts = [p.strip().strip("`").strip() for p in ln.strip().lstrip("-").split("|")]
        if len(parts) >= 2 and "::" in parts[0] and parts[0].startswith("tests/"):
            out[parts[0].split("[", 1)[0]] = parts[1] or "listed"
            continue
        m = re.match(r"^\s*-\s*`([^`]+)`", ln)
        if m and m.group(1).startswith("tests/"):
            out[m.group(1).split("[", 1)[0].strip()] = "listed"
    return out


def state(t: dict, fixed: list[dict], listed: dict[str, str]) -> str:
    """Open, intermittent or fixed, for the report: a fix in "fixed" (by test, else by file) holds while no failure
    came after it; tests/UNRELIABLE.md and the reruns say intermittent."""
    name, file = t["test"], t["test"].split("::", 1)[0]
    fix = next((f for f in fixed if f.get("test") == name), None) or \
        next((f for f in fixed if f.get("file") == file and not f.get("test")), None)
    notes = []
    if fix is not None:
        when = str(fix.get("date", ""))
        if t["last"] <= when:
            notes.append(f"fixed in {fix.get('commit', '?')} ({when[:10]})")
        else:
            notes.append(f"open: failed again after the fix in {fix.get('commit', '?')}")
    if name in listed:
        notes.append(f"unreliable ({listed[name]}, tests/UNRELIABLE.md)")
    if t.get("intermittent"):
        notes.append(f"intermittent: passed on its rerun {t['intermittent']} of {t['count']} times")
    return "; ".join(notes) or "open"


def report(data: dict, listed: dict[str, str] | None = None, top: int = TOP) -> str:
    """tests/FAILURES.md: the tests that failed most, with where, when and their state."""
    listed = unreliable() if listed is None else listed
    w = data.get("window") or {}
    fixed = [e for e in data.get("fixed") or [] if isinstance(e, dict)]
    out = ["# The tests that failed most", "",
           f"Written by `python scripts/failure_history.py` on {data.get('made', '?')} from tests/failure_history.json: "
           f"{w.get('runs', 0)} runs of the tests and release workflows ({w.get('attempts', 0)} run attempts, "
           f"{w.get('failed_jobs', 0)} job attempts with a failure), {str(w.get('from', ''))[:10]} to "
           f"{str(w.get('to', ''))[:10]}, on main, next and release tags. Do not edit: run it again.", "",
           "Failures: the job attempts in which the test failed (a failure then passed on the job's rerun counts). "
           f"Score: a failure of the last {RECENT_DAYS} days weighs {RECENT_WEIGHT}, of the last {WINDOW_DAYS} days 1. "
           "The full suite runs the files in this order of score, on each job first those that failed on that job "
           "(tests/suite_order.py). State: fixed (the commit in the history's \"fixed\" list, no failure since), "
           "intermittent (passed when its job ran it again), unreliable (listed in tests/UNRELIABLE.md) or open.", "",
           "| # | test | failures | score | where (job: failures) | first | last | state |",
           "|---|---|---|---|---|---|---|---|"]
    for i, t in enumerate((data.get("tests") or [])[:top], 1):
        where = ", ".join(f"{k} {v}" for k, v in t["jobs"].items())
        out.append(f"| {i} | `{t['test']}` | {t['count']} | {t['score']} | {where} | {t['first'][:10]} | "
                   f"{t['last'][:10]} | {state(t, fixed, listed)} |")
    out += ["", "## By file (the order of a full run, before the job's own failures are put first)", "",
            "| # | file | failures | score | by platform (score) |", "|---|---|---|---|---|"]
    for i, e in enumerate((data.get("files") or [])[:top], 1):
        plat = ", ".join(f"{k} {v}" for k, v in e.get("platform_scores", {}).items())
        out.append(f"| {i} | `{e['file']}` | {e['count']} | {e['score']} | {plat} |")
    checks = data.get("checks") or []
    if checks:
        out += ["", "## Checks of the installed-app scripts", "", "| check | failures | where | last |", "|---|---|---|---|"]
        for e in checks[:15]:
            where = ", ".join(f"{k} {v}" for k, v in e["jobs"].items())
            out.append(f"| {Path(e['script']).name}: {e['check']} | {e['count']} | {where} | {e['last'][:10]} |")
    steps = data.get("steps") or []
    if steps:
        out += ["", "## Steps that failed (a job also fails outside its tests)", "", "| job | step | failures | last |",
                "|---|---|---|---|"]
        for e in steps[:15]:
            out.append(f"| {e['job']} | {e['step']} | {e['count']} | {e['last'][:10]} |")
    return "\n".join(out) + "\n"


def table(data: dict, top: int = 25) -> str:
    """A short table for the terminal."""
    w = data.get("window", {})
    out = [f"{w.get('runs', 0)} runs ({w.get('attempts', 0)} attempts, {w.get('failed_jobs', 0)} job attempts with a "
           f"failure), {w.get('from', '')} to {w.get('to', '')}", "", "count score last        test  (jobs)"]
    for t in (data.get("tests") or [])[:top]:
        jobs = ", ".join(f"{k} {v}" for k, v in t["jobs"].items())
        out.append(f"{t['count']:5d} {t['score']:5d} {t['last'][:10]}  {t['test']}  ({jobs})")
    out += ["", "count score last        check of an installed-app script  (jobs)"]
    for e in (data.get("checks") or [])[:10]:
        jobs = ", ".join(f"{k} {v}" for k, v in e["jobs"].items())
        out.append(f"{e['count']:5d} {e['score']:5d} {e['last'][:10]}  {Path(e['script']).name}: {e['check']}  ({jobs})")
    return "\n".join(out)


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


def gh_json(path: str):
    return json.loads(gh("api", path))


def gh_log(path: str) -> str:
    return gh("api", "--allow-escape-sequences", path)  # a log has colour codes: gh refuses to print it without this


def signed_in() -> None:
    try:
        subprocess.run(["gh", "auth", "status"], capture_output=True, check=True, cwd=ROOT)
    except OSError as e:
        raise NoGh("the GitHub command line (gh) is not installed: https://cli.github.com") from e
    except subprocess.CalledProcessError as e:
        raise NoGh("gh is not signed in: run `gh auth login` first") from e


def repo_name(given: str | None) -> str:
    if given:
        return given
    return json.loads(gh("repo", "view", "--json", "nameWithOwner"))["nameWithOwner"]


def list_runs(repo: str, since: str, api=gh_json) -> list[dict]:
    """The finished runs of the tests and release workflows created on or after `since`, on main and next (tests) or
    on any tag (release), newest first."""
    out = []
    for wf in WORKFLOWS:
        page = 1
        while page <= 20:
            got = api(f"repos/{repo}/actions/workflows/{wf}.yml/runs?per_page=100&status=completed"
                      f"&created=%3E%3D{since}&page={page}").get("workflow_runs") or []
            out += [r for r in got if wf == "release" or r.get("head_branch") in BRANCHES]
            if len(got) < 100:
                break
            page += 1
    return sorted(out, key=lambda r: r["created_at"], reverse=True)


def read_job(repo: str, run: dict, attempt: int, j: dict, defined, names, cache: Path | None,
             api=gh_json, log=gh_log) -> dict | None:
    """One job attempt as kept in the history, or None when nothing in it failed."""
    kind = job_kind(j.get("name", ""))
    bad = j.get("conclusion") in BAD
    pytest_job = kind.split(" ")[0] in PYTEST_JOBS
    if not bad and not (pytest_job and str(run.get("created_at", ""))[:10] >= INTERMITTENT_SINCE):
        return None
    try:
        notes = api(f"repos/{repo}/check-runs/{j['id']}/annotations?per_page=100")
    except NoGh:
        notes = []
    text = ""
    if bad:
        at = cache / f"{j['id']}.log" if cache else None
        if at and at.exists():
            text = at.read_text(encoding="utf-8", errors="replace")
        else:
            try:
                text = log(f"repos/{repo}/actions/jobs/{j['id']}/logs")
            except NoGh:
                text = ""  # the log is gone (GitHub keeps them 90 days), or the job was cut off before it was kept
            if at and text:
                at.parent.mkdir(parents=True, exist_ok=True)
                at.write_text(text, encoding="utf-8")
    tests, checks = job_failures(clean(text), notes if isinstance(notes, list) else [], defined, names)
    step = ""
    if bad:
        steps = j.get("steps") or []
        step = next((s["name"] for s in steps if s.get("conclusion") == "failure"), "")
        if not step:
            cut = next((s["name"] for s in steps if s.get("conclusion") == "cancelled"), "")
            step = f"{cut} (cut off or cancelled)" if cut else ""
    if not (tests or checks or step):
        return None
    return {"job": j["id"], "run": run["id"], "attempt": attempt, "workflow": run.get("name", ""), "kind": kind,
            "when": j.get("started_at") or run["created_at"], "step": step, "tests": dict(sorted(tests.items())),
            "checks": checks}


def collect(repo: str, read: dict[str, str], since: str, cache: Path | None = None, api=gh_json, log=gh_log,
            defined=None, names=None, say=print, until: float | None = None,
            clock=time.monotonic) -> tuple[list[dict], dict[str, str], dict]:
    """The job attempts with a failure in the run attempts not in `read`, and the keys of the run attempts now read,
    the newest first. Past `until` (on `clock`) no more is read: what is left is read the next time."""
    defined = where_defined() if defined is None else defined
    names = check_names() if names is None else names
    runs = list_runs(repo, since, api)
    events, done, seen, attempts, left = [], {}, set(), 0, 0
    for r in runs:
        for attempt in range(1, int(r.get("run_attempt") or 1) + 1):
            key = f"{r['id']}/{attempt}"
            if key in read:
                continue
            if until is not None and clock() > until:
                left += 1
                continue
            try:
                jobs = api(f"repos/{repo}/actions/runs/{r['id']}/attempts/{attempt}/jobs?per_page=100").get("jobs") or []
            except NoGh:
                continue  # an attempt GitHub no longer keeps: tried again next time
            attempts += 1
            todo = []
            for j in jobs:
                if j.get("status") == "completed" and j["id"] not in seen:
                    seen.add(j["id"])
                    todo.append(j)
            with ThreadPoolExecutor(max_workers=8) as pool:  # a log takes seconds to come: several at once
                found = list(pool.map(lambda j: read_job(repo, r, attempt, j, defined, names, cache, api, log), todo))
            for ev in found:
                if ev:
                    events.append(ev)
                    say(f"  {r.get('name')} {r['id']} attempt {attempt}  {ev['kind']}: {len(ev['tests'])} tests, "
                        f"{len(ev['checks'])} checks" + (f", step {ev['step']}" if ev["step"] else ""))
            done[key] = r["created_at"]
    say(f"{len(runs)} finished runs in the window, {attempts} run attempts read now, {len(events)} job attempts with a "
        "failure" + (f"; time was up: {left} run attempts are left for the next time." if left else "."))
    return events, done, {"workflows": list(WORKFLOWS), "branches": list(BRANCHES) + ["release tags"]}


def load(path: Path) -> dict:
    """The history as it is; a file of the first shape (no "version") keeps only its hand-kept lists."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    if data.get("version") != 2:
        return {"local": data.get("local") or [], "fixed": data.get("fixed") or []}
    return data


def main(argv: list[str] | None = None, api=gh_json, log=gh_log, today: str | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--repo", help="owner/name (default: this checkout's repository)")
    ap.add_argument("--cache", type=Path, help="a folder to keep the downloaded logs in")
    ap.add_argument("--report", action="store_true", help="print the report from the history as it is (no network)")
    ap.add_argument("--rescore", action="store_true", help="count again from the history as it is (no network), write")
    ap.add_argument("--dry-run", action="store_true", help="read the new runs and print the table, write nothing")
    ap.add_argument("--max-seconds", type=float, help="stop reading after this long (CI: the rest is read next time)")
    ap.add_argument("--also", type=Path, help="another history (CI: the one its cache kept) whose runs read and "
                                                 "failures are added to this one's; the hand-kept lists stay this one's")
    a = ap.parse_args(sys.argv[1:] if argv is None else argv)
    old = load(OUT)
    more = load(a.also) if a.also else {}
    if more.get("version") == 2:
        old = {**old, "events": list(old.get("events") or []) + list(more.get("events") or []),
               "read": {**(more.get("read") or {}), **(old.get("read") or {})}}
    made = today or datetime.datetime.now(datetime.timezone.utc).date().isoformat()
    if a.report:
        print(report(old) if old.get("version") == 2 else "No history of the current shape yet: run "
              "python scripts/failure_history.py first.")
        return 0
    if a.rescore:
        data = merge(old, [], {}, made, {k: v for k, v in (old.get("window") or {}).items() if k in ("workflows", "branches")})
    else:
        since = (day(made) - datetime.timedelta(days=WINDOW_DAYS - 1)).isoformat()
        try:
            if api is gh_json:
                signed_in()
            repo = repo_name(a.repo)
            until = time.monotonic() + a.max_seconds if a.max_seconds else None
            events, read, window = collect(repo, dict(old.get("read") or {}), since, a.cache, api, log, until=until)
        except NoGh as e:
            print(f"The failure history was not refreshed: {e}\n{OUT.relative_to(ROOT)} is left as it is.",
                  file=sys.stderr)
            return 2
        data = merge(old, events, read, made, window)
    print(table(data))
    if a.dry_run:
        return 0
    OUT.write_text(render(data), encoding="utf-8")
    REPORT.write_text(report(data), encoding="utf-8")
    print(f"\nwrote {OUT.relative_to(ROOT)} and {REPORT.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
