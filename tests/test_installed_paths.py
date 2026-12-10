"""App files are found the same way in a source checkout and in the installed app.

Installed from the wheel, static/, extension/ and scripts/ live inside the package folder, not next to it
(pyproject.toml copies them in; app/paths.py app_root() knows both). A module that builds a path from its own
folder's parent ("parent.parent / 'static'") works in every test run from the checkout and fails in every
installed app: Python's Run did exactly that (its sandbox page was a 404 on every OS). So paths into these
folders go through app/paths.py, and this test keeps it that way.
"""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ALLOWED = {"paths.py"}  # the one place that knows both layouts


def test_no_module_reaches_static_extension_or_scripts_from_its_own_folder():
    bad = []
    pat = re.compile(r"Path\(__file__\)[^\n]*parent\.parent[^\n]*[\"'](static|extension|scripts)[\"']")
    for f in sorted((ROOT / "src" / "research_brain").rglob("*.py")):
        if f.name in ALLOWED:
            continue
        for n, line in enumerate(f.read_text(encoding="utf-8").splitlines(), 1):
            if pat.search(line):
                bad.append(f"{f.relative_to(ROOT)}:{n}: {line.strip()}")
    assert not bad, "use app.paths.static_dir() / app_root() instead:\n" + "\n".join(bad)


def test_the_python_sandbox_is_found_where_the_app_keeps_its_static_files(monkeypatch, tmp_path):
    """Installed layout: the package folder holds static/ and there is none beside it."""
    from research_brain import paths, pyrun
    assert pyrun.SANDBOX_DIR == paths.static_dir() / "runcode"
    assert all((pyrun.SANDBOX_DIR / n).is_file() for n in pyrun.SANDBOX_FILES)
