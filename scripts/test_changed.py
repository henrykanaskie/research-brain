"""Run only the tests a change can affect (tests/impact_map.json, built by scripts/build_impact_map.py).

    python scripts/test_changed.py                 # changes since the branch left origin/main, plus uncommitted
    python scripts/test_changed.py --base HEAD~3   # changes since a commit
    python scripts/test_changed.py --list          # say what would run, and why, without running it
    python scripts/test_changed.py -- -x           # extra pytest arguments after --

Everything runs instead when the change touches the test machinery (conftest, the test server, pyproject,
requirements, workflows), a file the map doesn't know, or most of the map; and when there is no map. A few fast
smoke tests always run. The full suite still runs on every release tag and weekly (.github/workflows/tests.yml).
Tests run in parallel (pytest-xdist, one test file per worker at a time) when it is installed.
"""
from __future__ import annotations

import argparse
import fnmatch
import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MAP = ROOT / "tests" / "impact_map.json"

# a change here can affect any test
INFRA = ["tests/conftest.py", "tests/e2e/conftest.py", "tests/rb_testserver.py", "pyproject.toml",
         "requirements.txt", "requirements-dev.txt", ".github/workflows/*", "scripts/test_changed.py",
         "app/__init__.py", "app/paths.py"]
# never affect a test
IGNORE = ["*.md", "docs/*", "LICENSE*", ".gitignore", "tests/impact_map.json", "scripts/impact_hook/*",
          "scripts/build_impact_map.py", "assets/*", "icons/*", "*.png", "*.svg", "*.icns", "*.ico"]
# files the map can't see (not loaded through the test server): their tests by rule
RULES = {"extension/*": ["tests/e2e/test_extension_e2e.py", "tests/e2e/test_highlights_e2e.py",
                         "tests/test_annotate.py", "tests/test_security.py"],
         "scripts/*": ["tests/test_scripts.py"],
         "static/pagekit/*": ["tests/test_page_specs.py"],  # run in Node, outside the browser
         "installer/*": ["tests/test_launcher.py", "tests/test_platforms.py", "tests/test_updates.py"],
         "research_brain/*": ["tests/test_launcher.py", "tests/test_installed_paths.py", "tests/test_platforms.py"]}
# fast, broad: run with every selection
SMOKE = ["tests/test_offline.py", "tests/test_security.py", "tests/e2e/test_csp_e2e.py"]
ALL_SHARE = 0.6  # selecting more than this share of the test files: just run them all


def sh(*args: str) -> str:
    return subprocess.run(args, cwd=ROOT, capture_output=True, text=True, encoding="utf-8").stdout


def resolve_base(base: str | None) -> str:
    return base or sh("git", "merge-base", "HEAD", "origin/main").strip() or "HEAD"


def changed(base: str) -> tuple[list[str], set[str]]:
    """(changed paths, of which new) since `base`, with uncommitted and untracked files."""
    out, new = set(), set()
    for line in sh("git", "diff", "--name-status", base).splitlines():
        parts = line.split("\t")
        if len(parts) >= 2:
            out.add(parts[-1])
            if parts[0].startswith("A"):
                new.add(parts[-1])
    for f in sh("git", "ls-files", "--others", "--exclude-standard").splitlines():
        out.add(f)
        new.add(f)
    return sorted(out), new


def match(path: str, pats) -> bool:
    return any(fnmatch.fnmatch(path, p) for p in pats)


def referencing(path: str) -> set[str]:
    """Test files that name `path` (a fixture, a helper module, a new script)."""
    name = Path(path).stem if path.endswith(".py") else Path(path).name
    hits = sh("git", "grep", "-l", "-F", name, "--", "tests/*.py", "tests/**/*.py")
    return {h for h in hits.splitlines() if Path(h).name.startswith("test_")}


import re

_JS_DEF = re.compile(r"^(\s*)(?:export\s+)?(?:async\s+)?(?:function\s*\*?\s*([A-Za-z_$][\w$]*)\s*\(|"
                     r"(?:const|let|var)\s+([A-Za-z_$][\w$]*)\s*=\s*(?:async\s*)?(?:function\b|\([^)]*\)\s*=>|[A-Za-z_$][\w$]*\s*=>)|"
                     r"(?!(?:if|for|while|switch|catch|with|return|function|else)\b)([A-Za-z_$][\w$]*)\s*\([^)]*\)\s*\{\s*$|([A-Za-z_$][\w$]*)\s*:\s*(?:async\s*)?(?:function\b|\([^)]*\)\s*=>))")


def _py_defs(src: str) -> dict[str, str] | None:
    """qualified name -> source of each function, plus "<module>" -> everything outside functions."""
    import ast
    try:
        tree = ast.parse(src)
    except (SyntaxError, ValueError):
        return None
    lines = src.splitlines()
    out: dict[str, str] = {}
    inside = set()

    def walk(node, prefix):
        for n in ast.iter_child_nodes(node):
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
                q = f"{prefix}{n.name}"
                a = min([d.lineno for d in n.decorator_list] + [n.lineno])
                out[q] = "\n".join(lines[a - 1:n.end_lineno])
                inside.update(range(a, (n.end_lineno or a) + 1))
                walk(n, q + ".")
            elif isinstance(n, ast.ClassDef):
                walk(n, f"{prefix}{n.name}.")
    walk(tree, "")
    # outside functions, blank lines and trailing spaces don't count as a change
    out["<module>"] = "\n".join(l.rstrip() for i, l in enumerate(lines, 1) if i not in inside and l.strip())
    return out


def py_changed(old: str, new: str) -> set[str] | None:
    """Functions that differ between two versions of a Python file; None when code outside functions changed
    (or it doesn't parse): then every test of the file."""
    a, b = _py_defs(old), _py_defs(new)
    if a is None or b is None or a.get("<module>") != b.get("<module>"):
        return None
    return {q for q in set(a) | set(b) if a.get(q) != b.get(q)}


def js_enclosing(lines: list[str], i: int) -> str | None:
    """Name of the function line i (0-based) sits in, by indentation; None at the top level."""
    ind = len(lines[i]) - len(lines[i].lstrip()) if lines[i].strip() else 10 ** 6
    for j in range(i, -1, -1):
        m = _JS_DEF.match(lines[j])
        if m and (j == i or len(m.group(1)) < ind):
            return next(g for g in m.groups()[1:] if g)
        if lines[j].strip() and not lines[j].startswith((" ", "\t")) and j != i and not m:
            if not lines[j].lstrip().startswith(("}", ")", "]", "//", "/*", "*")):
                return None
    return None


def js_changed(old: str, new: str) -> set[str] | None:
    """Named functions whose lines changed; None when a change sits outside any named function."""
    import difflib
    a, b = old.splitlines(), new.splitlines()
    names: set[str] = set()
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        if tag == "equal":
            continue
        for side, lo, hi in ((a, i1, i2), (b, j1, j2)):
            for k in range(lo, max(hi, lo + 1) if lo < len(side) else lo):
                if not side[k].strip():
                    continue
                n = js_enclosing(side, k)
                if n is None:
                    return None
                names.add(n)
    return names


def base_text(base: str, path: str) -> str | None:
    p = subprocess.run(["git", "show", f"{base}:{path}"], cwd=ROOT, capture_output=True, text=True, encoding="utf-8")
    return p.stdout if p.returncode == 0 else None


def tests_of(m: dict, set_id: int) -> set[str]:
    return {m["tests"][i] for i in m["sets"][set_id]}


def by_function(path: str, base: str, m: dict) -> tuple[set[str] | None, str]:
    """Tests for a change to a file, from the functions that changed; (None, why) to fall back to the whole file."""
    per = m.get("functions", {}).get(path)
    if not per:
        return None, ""
    old = base_text(base, path)
    try:
        new = (ROOT / path).read_text(encoding="utf-8")
    except OSError:
        return None, ""
    if old is None:
        return None, ""
    ch = py_changed(old, new) if path.endswith(".py") else js_changed(old, new)
    if ch is None:
        return None, "a change outside functions"
    known = [q for q in ch if q in per]
    picked = {t for q in known for t in tests_of(m, per[q])}
    names = ", ".join(sorted(ch)[:6]) + ("…" if len(ch) > 6 else "")
    return picked, f"changed {len(ch)} function(s) ({names}); {len(known)} run by tests"


def select(paths: list[str], new: set[str], m: dict, base: str = "HEAD") -> tuple[set[str] | None, list[str]]:
    """(test files, reasons); None means everything."""
    files, tests_known = m.get("files", {}), set(m.get("tests", []))
    files = {f: tests_of(m, i) for f, i in files.items()}
    picked: set[str] = set()
    why: list[str] = []
    for p in paths:
        if match(p, IGNORE):
            continue
        if match(p, INFRA):
            return None, [f"{p}: test machinery or app-wide code, everything runs"]
        if p.startswith("tests/") and Path(p).name.startswith("test_") and p.endswith(".py"):
            if (ROOT / p).exists():
                picked.add(p)
                why.append(f"{p}: changed test file")
            continue
        if p.startswith("tests/"):
            r = referencing(p)
            if not r:
                return None, [f"{p}: test helper no test names, everything runs"]
            picked |= r
            why.append(f"{p}: used by {len(r)} test files")
            continue
        rule = next((ts for pat, ts in RULES.items() if fnmatch.fnmatch(p, pat)), None)
        if rule is not None:
            ts = {t for t in rule if (ROOT / t).exists()} | referencing(p)
            picked |= ts
            why.append(f"{p}: {len(ts)} test files by rule")
            if p not in files and p not in m.get("functions", {}):
                continue
        if p in m.get("functions", {}) and p not in new:
            ts, how = by_function(p, base, m)
            if ts is not None:
                ts = {t for t in ts if (ROOT / t).exists()}
                picked |= ts
                why.append(f"{p}: {how}: {len(ts)} test files")
                continue
            if how:
                why.append(f"{p}: {how}, all its tests")
        if p in files:
            ts = {t for t in files[p] if (ROOT / t).exists()}
            picked |= ts
            why.append(f"{p}: {len(ts)} test files from the map")
            continue
        if not (ROOT / p).exists():  # deleted: whatever used it is in the map under its other files, or fails
            r = referencing(p)
            picked |= r
            why.append(f"{p}: deleted ({len(r)} test files name it)")
            continue
        if p in new:  # a new file is reached through the files that load or import it
            stem = Path(p).stem
            users = [f for f in files if f != p and (ROOT / f).is_file() and stem in (ROOT / f).read_text(encoding="utf-8", errors="ignore")] \
                if (ROOT / p).suffix in (".js", ".py", ".css") else []
            ts = {t for u in users for t in files[u]} | referencing(p)
            if ts:
                picked |= ts
                why.append(f"{p}: new, reached through {len(users)} files ({len(ts)} test files)")
                continue
        return None, [f"{p}: not in the test map, everything runs"]
    if tests_known and len(picked) > ALL_SHARE * len(tests_known):
        return None, why + [f"{len(picked)} of {len(tests_known)} test files: everything runs"]
    return picked, why


def main() -> int:
    argv = sys.argv[1:]
    extra = argv[argv.index("--") + 1:] if "--" in argv else []
    argv = argv[:argv.index("--")] if "--" in argv else argv
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--base", help="git commit to compare with (default: merge-base with origin/main)")
    ap.add_argument("--list", action="store_true", help="print the selection, don't run it")
    ap.add_argument("--all", action="store_true", help="run everything")
    ap.add_argument("-n", default=os.environ.get("RB_TEST_WORKERS", "auto"), help="pytest-xdist workers (default auto)")
    a = ap.parse_args(argv)
    base = resolve_base(a.base)
    paths, new = changed(base)
    if a.all:
        sel, why = None, ["--all"]
    elif not MAP.exists():
        sel, why = None, ["no tests/impact_map.json (python scripts/build_impact_map.py): everything runs"]
    else:
        sel, why = select(paths, new, json.loads(MAP.read_text(encoding="utf-8")), base)
    print(f"{len(paths)} changed file(s)")
    for w in why:
        print("  " + w)
    if sel is None:
        targets = ["tests"]
        print("running: everything")
    else:
        sel |= {t for t in SMOKE if (ROOT / t).exists()}
        targets = sorted(sel)
        print(f"running {len(targets)} test file(s) (smoke tests included):")
        for t in targets:
            print("  " + t)
    if a.list:
        return 0
    if not targets:
        return 0
    sys.path.insert(0, str(ROOT / "scripts"))
    from run_tests import run
    return run(targets, a.n, extra)

if __name__ == "__main__":
    sys.exit(main())
