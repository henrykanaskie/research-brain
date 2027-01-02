"""Two functions of one name in one script: the browser takes the last, without a word, for both."""
import re
from collections import Counter
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = sorted([*(ROOT / "static").glob("*.js"), *(ROOT / "extension").glob("*.js"), *(ROOT / "static").glob("*.html")])


@pytest.mark.parametrize("script", SCRIPTS, ids=lambda p: f"{p.parent.name}/{p.name}")
def test_no_script_has_two_functions_of_one_name(script):
    names = Counter(re.findall(r"^(?:  )?(?:async )?function\*? (\w+)", script.read_text(encoding="utf-8"), re.M))
    assert [n for n, k in names.items() if k > 1] == []
