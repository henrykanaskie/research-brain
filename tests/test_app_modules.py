"""One test file's import of the app leaves nothing for the next file (tests/conftest.py _app_modules_restored)."""

import os
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).parent

ONE_FILE_THEN_ANOTHER = """
import conftest, research_brain
before = conftest.app_mods()
from research_brain import agents   # one test file imports it, and asks for no adapter
conftest.restore_app_mods(before)
from research_brain import agents as later
assert later is not agents, "the module of the file before"
assert later.get("opencode") is not None, "no adapters"
"""


def test_a_later_file_gets_the_ai_adapters_whatever_ran_before(tmp_path):
    r = subprocess.run([sys.executable, "-c", ONE_FILE_THEN_ANOTHER], cwd=HERE, capture_output=True, text=True, timeout=120,
                       env={**os.environ, "RB_DATA_DIR": str(tmp_path / "data"), "RB_VAULT": str(tmp_path / "vault")})
    assert r.returncode == 0, r.stderr[-2000:]
