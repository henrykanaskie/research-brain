"""Build tests/impact_map.json: for every file of the app (app/*.py, static/**), the test files that exercise it.

Each test file runs on its own under coverage, with every Python process it starts (the test servers included)
recording which app files ran and which static files were served or read (scripts/impact_hook/sitecustomize.py).
scripts/test_changed.py reads the map to run only the tests a change can affect. Rebuilt weekly in CI
(.github/workflows/tests.yml); run it locally after adding many tests:

    python scripts/build_impact_map.py            # all test files, 6 at a time
    python scripts/build_impact_map.py -j 8 tests/test_api.py tests/e2e/test_e2e.py   # update a few entries

A test file that fails still records what it ran (the map is about reach, not results).
"""
from __future__ import annotations

import argparse
import concurrent.futures as cf
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MAP = ROOT / "tests" / "impact_map.json"
RAW = ROOT / ".pytest_cache" / "impact_raw.json"
BASELINE = 0.6  # a JS function run by at least this share of the tests that load its script is page start-up
HOOK = ROOT / "scripts" / "impact_hook"
RC = """[run]
parallel = True
data_file = {data}
source = {root}/app
"""


def test_files() -> list[str]:
    out = []
    for p in sorted((ROOT / "tests").rglob("test_*.py")):
        out.append(p.relative_to(ROOT).as_posix())
    return out


def run_one(rel: str, work: Path, timeout: int):
    d = work / rel.replace("/", "__")
    shutil.rmtree(d, ignore_errors=True)
    d.mkdir(parents=True)
    rc = d / ".coveragerc"
    rc.write_text(RC.format(data=d / ".coverage", root=ROOT), encoding="utf-8")
    env = dict(os.environ)
    env.update({"COVERAGE_PROCESS_START": str(rc), "RB_IMPACT_DIR": str(d), "RB_IMPACT_ROOT": str(ROOT),
                "RB_IMPACT_HOOK": str(HOOK),
                "PYTHONPATH": os.pathsep.join([str(HOOK), env.get("PYTHONPATH", "")]).rstrip(os.pathsep),
                "RB_FAKE_CLAUDE": "1", "RB_EMBEDDER": "tfidf"})
    t = time.monotonic()
    try:
        p = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "-p", "no:warnings", rel], cwd=ROOT, env=env, capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=timeout)
        code = p.returncode
    except subprocess.TimeoutExpired:
        code = -1
    took = time.monotonic() - t
    files: set[str] = set()
    lines: dict[str, list[int]] = {}
    try:
        import coverage
        cov = coverage.Coverage(data_file=str(d / ".coverage"), config_file=str(rc))
        cov.combine(data_paths=[str(d)], keep=False)
        data = cov.get_data()
        for f in data.measured_files():
            try:
                r = Path(f).resolve().relative_to(ROOT).as_posix()
            except ValueError:
                continue
            if r.startswith("app/") and data.lines(f):
                files.add(r)
                lines[r] = sorted(data.lines(f))
    except Exception as e:  # noqa: BLE001
        print(f"  coverage for {rel}: {e!r}", file=sys.stderr)
    for s in d.glob("static-*.txt"):
        for line in s.read_text(encoding="utf-8").splitlines():
            if line.startswith("static/"):
                files.add(line.strip())
    js: dict[str, set[str]] = {}
    for s in d.glob("jscov-*.jsonl"):
        for line in s.read_text(encoding="utf-8").splitlines():
            try:
                for path, keys in json.loads(line).items():
                    js.setdefault(path, set()).update(keys)
            except ValueError:
                continue
    return rel, sorted(files), took, code, js, lines


def link(by_test: dict[str, list[str]], js_by_test: dict[str, dict[str, set[str]]]) -> dict[str, list[str]]:
    """file -> tests. Python files and non-script static files: the tests that ran or loaded them. A script
    every page loads (static/*.js) belongs to a test only when the test ran some function of it beyond the
    page's start-up (functions run by most tests that load it), so changing usage.js picks the usage tests,
    not every browser test."""
    users: dict[str, int] = {}
    runs: dict[tuple[str, str], int] = {}
    for js in js_by_test.values():
        for path, keys in js.items():
            users[path] = users.get(path, 0) + 1
            for k in keys:
                runs[(path, k)] = runs.get((path, k), 0) + 1
    files: dict[str, list[str]] = {}
    for t, served in by_test.items():
        if not (ROOT / t).exists():
            continue
        js = js_by_test.get(t, {})
        for f in served:
            if f.endswith(".js") and f in js and users.get(f, 0) >= 5:
                beyond = [k for k in js[f] if runs[(f, k)] < BASELINE * users[f]]
                if not beyond:
                    continue
            files.setdefault(f, []).append(t)
        for f in js:
            if f not in served and f.startswith("static/"):
                files.setdefault(f, []).append(t)
    return files


BIG = 0  # lines: files at least this long are mapped by function too (all of them, now)


def py_functions(path: Path) -> list[tuple[int, int, str]]:
    """(first line, last line, qualified name) of every function and method in a Python file, innermost last."""
    import ast
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"))
    except (OSError, SyntaxError, ValueError):
        return []
    out = []

    def walk(node, prefix):
        for n in ast.iter_child_nodes(node):
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                q = f"{prefix}{n.name}"
                if not isinstance(n, ast.ClassDef):
                    out.append((n.lineno, n.end_lineno or n.lineno, q))
                walk(n, q + ".")
    walk(tree, "")
    return out


def functions(lines_by_test, js_by_test) -> dict[str, dict[str, list[int]]]:
    """For big files: name of each function -> indexes (into the map's "tests") of the tests that ran it."""
    tests = sorted(set(lines_by_test) | set(js_by_test))
    idx = {t: i for i, t in enumerate(tests)}
    out: dict[str, dict[str, set[int]]] = {}
    spans: dict[str, list[tuple[int, int, str]]] = {}
    for t, per in lines_by_test.items():
        for f, ls in per.items():
            p = ROOT / f
            if not p.exists() or sum(1 for _ in p.open(encoding="utf-8", errors="ignore")) < BIG:
                continue
            if f not in spans:
                spans[f] = sorted(py_functions(p), key=lambda s: s[1] - s[0])  # innermost (shortest) first
            for ln in ls:
                for a, b, q in spans[f]:
                    if a <= ln <= b:
                        out.setdefault(f, {}).setdefault(q, set()).add(idx[t])
                        break
    for t, per in js_by_test.items():
        for f, keys in per.items():
            p = ROOT / f
            if not f.endswith(".js") or "/vendor/" in f or not p.exists() or \
                    sum(1 for _ in p.open(encoding="utf-8", errors="ignore")) < BIG:
                continue
            for k in keys:
                name = k.rsplit("@", 1)[0]
                if name:
                    out.setdefault(f, {}).setdefault(name, set()).add(idx[t])
    return {"tests": tests, "by_file": {f: {q: sorted(v) for q, v in sorted(qs.items())} for f, qs in sorted(out.items())}}


def write_map(m: dict) -> None:
    """One entry per line, so a rebuilt map reads as a diff of what changed."""
    d = lambda v: json.dumps(v, separators=(",", ":"), ensure_ascii=False)  # noqa: E731
    out = ["{", f'"about": {d(m["about"])},', f'"built": {d(m["built"])},', '"tests": [']
    out += [f"{d(t)}," for t in m["tests"][:-1]] + [d(m["tests"][-1]) if m["tests"] else "", "],", '"sets": [']
    out += [f"{d(x)}," for x in m["sets"][:-1]] + [d(m["sets"][-1]) if m["sets"] else "", "],", '"files": {']
    items = list(m["files"].items())
    out += [f"{d(k)}: {v}" + ("," if i < len(items) - 1 else "") for i, (k, v) in enumerate(items)] + ["},", '"functions": {']
    items = list(m["functions"].items())
    out += [f"{d(k)}: {d(v)}" + ("," if i < len(items) - 1 else "") for i, (k, v) in enumerate(items)] + ["}", "}"]
    MAP.write_text("\n".join(out) + "\n", encoding="utf-8")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("files", nargs="*", help="only these test files (others keep their entries)")
    ap.add_argument("-j", type=int, default=6, help="test files at a time (default 6)")
    ap.add_argument("--timeout", type=int, default=1800)
    ap.add_argument("--relink", action="store_true", help="rebuild the map from the last run's raw data, running nothing")
    a = ap.parse_args()
    try:
        import coverage  # noqa: F401
    except ImportError:
        print("coverage is needed: pip install coverage", file=sys.stderr)
        return 2
    todo = [] if a.relink else (a.files or test_files())
    if a.relink and not RAW.exists():
        print("no raw data yet: run without --relink first", file=sys.stderr)
        return 2
    old = {"_raw": json.loads(RAW.read_text(encoding="utf-8"))} if ((a.files or a.relink) and RAW.exists()) else {}
    by_test: dict[str, list[str]] = {}
    js_by_test: dict[str, dict[str, set[str]]] = {}
    lines_by_test: dict[str, dict[str, list[int]]] = {}
    for t, fs in (old.get("_raw") or {}).items():
        if t not in todo:
            by_test[t] = fs.get("served", [])
            js_by_test[t] = {k: set(v) for k, v in (fs.get("js") or {}).items()}
            lines_by_test[t] = fs.get("lines") or {}
    work = Path(tempfile.mkdtemp(prefix="rb-impact-"))
    t0 = time.monotonic()
    failed = []
    with cf.ThreadPoolExecutor(a.j) as ex:
        for rel, files, took, code, js, lines in ex.map(lambda r: run_one(r, work, a.timeout), todo):
            by_test[rel] = files
            js_by_test[rel] = js
            lines_by_test[rel] = lines
            mark = "" if code in (0, 5) else f"  (exit {code}: mapped anyway)"
            if code not in (0, 5):
                failed.append(rel)
            print(f"{took:6.1f}s  {len(files):3d} files  {rel}{mark}", flush=True)
    shutil.rmtree(work, ignore_errors=True)
    files = link(by_test, js_by_test)
    funcs = functions(lines_by_test, js_by_test)
    tests = sorted(t for t in by_test if (ROOT / t).exists())
    tix = {t: i for i, t in enumerate(tests)}
    sets: dict[tuple[int, ...], int] = {}

    def sid(names) -> int:  # the same group of tests is stored once
        k = tuple(sorted({tix[t] for t in names if t in tix}))
        return sets.setdefault(k, len(sets))
    ftests = funcs["tests"]
    file_sets = {f: sid(ts) for f, ts in sorted(files.items())}
    fn_sets = {f: {q: sid(ftests[i] for i in ix) for q, ix in qs.items()} for f, qs in funcs["by_file"].items()}
    write_map({"about": "which tests reach which code: built by scripts/build_impact_map.py, read by scripts/test_changed.py. "
                        "sets: groups of indexes into tests; files: file -> set; functions: file -> function -> set",
               "built": time.strftime("%Y-%m-%d"), "tests": tests, "sets": [list(k) for k in sets],
               "files": file_sets, "functions": fn_sets})
    RAW.parent.mkdir(exist_ok=True)
    # what each test file reached, raw (served files, JS functions run): lets `build_impact_map.py some_test.py`
    # update a few entries, and is too big to keep in the repository
    RAW.write_text(json.dumps({t: {"served": by_test[t], "js": {k: sorted(v) for k, v in js_by_test.get(t, {}).items()},
                                   "lines": lines_by_test.get(t, {})}
                               for t in by_test}), encoding="utf-8")
    print(f"wrote {MAP.relative_to(ROOT)}: {len(file_sets)} app files, {len(tests)} test files, "
          f"{time.monotonic() - t0:.0f}s" + (f"; failing while mapped: {', '.join(failed)}" if failed else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
