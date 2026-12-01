"""A group of papers is a "region" in everything you read; "topic" is only its name in the files and the API.

Regions and topics are one thing (app/regions.py). The interface once said both, which read as two different things.
This scans the text the app shows (button labels, titles, toasts, placeholders, dialog text, menu hints, server
messages) for "topic" meaning a group of papers. Allowed: Find papers, where a topic is the subject you type in,
search aliases (typing "topic" still finds region commands), and code identifiers.
"""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WORD = re.compile(r"\b[Tt]opics?\b")
# where the app's text is: a string given as text, title, label, hint, placeholder, aria-label or description, or to
# toast / say / confirm, or a server message (HTTPException, TopicError, RegionError)
UI = re.compile(r"""(?:\b(?:text|title|label|hint|placeholder|description|textContent|innerHTML)\s*[:=]\s*|'aria-label'\s*:\s*|
                    \b(?:toast|toastErr|say|confirmDialog|alert)\(\s*|HTTPException\(\s*\d+\s*,\s*f?|(?:Topic|Region)Error\(\s*f?)
                    (['"`])((?:(?!\1).)*)\1""", re.X)
ALLOWED = (
    "Find papers on a topic",  # Find papers: a topic is what you search for
    "A topic, e.g.", "Type a topic", "rewords the topic", "The topic goes", "for a topic above",
    "for this topic. Try other words", "Describe a topic and",  # (the Find papers help)
    "topic:<slug>",  # the export API's scope format, in its error message
)
CODE = re.compile(r"\$\{[^}]*\}|\{[^{}]*\}")  # ${expressions} and {f-string fields}: code, not words


def _strings(text: str):
    for m in UI.finditer(text):
        yield CODE.sub("", m.group(2))


def test_the_app_says_region_for_a_group_of_papers():
    bad = []
    files = [*ROOT.glob("static/*.js"), *ROOT.glob("static/*.html"), *ROOT.glob("extension/*.js"),
             *ROOT.glob("extension/*.html")]
    for f in files:
        for n, line in enumerate(f.read_text(encoding="utf-8").splitlines(), 1):
            if line.lstrip().startswith(("//", "*", "/*")) or "aliases" in line:
                continue
            if "fp-topic" in line:  # Find papers' own topic field
                continue
            for s in _strings(line):
                if WORD.search(s) and not any(a in s for a in ALLOWED):
                    bad.append(f"{f.relative_to(ROOT)}:{n}: {s[:120]}")
    for f in ROOT.glob("app/*.py"):
        for n, line in enumerate(f.read_text(encoding="utf-8").splitlines(), 1):
            if line.lstrip().startswith("#"):
                continue
            for s in _strings(line):
                if WORD.search(s) and "topic=" not in s and not any(a in s for a in ALLOWED):
                    bad.append(f"{f.relative_to(ROOT)}:{n}: {s[:120]}")
    assert not bad, "say region (topic is only for files, the API and Find papers):\n" + "\n".join(bad)
