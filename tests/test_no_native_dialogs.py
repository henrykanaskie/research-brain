"""The app asks in its own dialogs (static/app.js confirmDialog, static/dialogs.js promptDialog), never in the
computer's plain window.confirm / alert / prompt boxes, which look nothing like the app. Scripts that run in a page of
their own making (the sealed interactive pages, the page kit, vendored code) are not the app's and are left out."""
from __future__ import annotations

import re
from pathlib import Path

STATIC = Path(__file__).resolve().parent.parent / "static"
# a call with something to say: a function of the app's own named confirm() (settings.js askDialog) takes nothing
NATIVE = re.compile(r"(?<![\w.$])(?:window\.)?(confirm|alert|prompt)\s*\(\s*[^)\s]")
# static/slides.js belongs to the slides work and keeps a fallback that never runs (confirmDialog is always there)
ALLOWED = {("slides.js", "confirm")}


def _code(text: str) -> str:
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
    return "\n".join(line.split("//", 1)[0] if "://" not in line else line for line in text.splitlines())


def test_no_plain_computer_dialogs_in_the_app():
    found = []
    for f in sorted(STATIC.glob("*.js")):
        if f.name in ("sw.js",):
            continue
        for m in NATIVE.finditer(_code(f.read_text(encoding="utf-8"))):
            line = _code(f.read_text(encoding="utf-8"))[:m.start()].count("\n") + 1
            if (f.name, m.group(1)) not in ALLOWED:
                found.append(f"{f.name}:{line} {m.group(0)}")
    assert not found, found
