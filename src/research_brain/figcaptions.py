"""Figure captions and numbers in text that leaves the app (static/figures.js keeps and shows them in the app).

A figure's caption is kept in its block: a "caption" key in a ```chart or ```diagram block's JSON, a line
"%% caption: ..." in a ```mermaid block, a comment "<!-- caption: ... -->" in an ```svg block. Its number is kept
nowhere: figures are numbered in the order they stand in a document, every figure counted, captioned or not.

    caption_of(lang, body) -> str                 the caption kept in a block ("" when it has none)
    number(text, start=0) -> (text, count)        Markdown with "**Figure N.** caption" under each captioned figure
                                                  block; count is the number of the last figure, to carry on from

The note export (app/export.py) writes a note's texts through number(), one count for the whole page.
"""
from __future__ import annotations

import json
import re

FIGURE_LANGS = ("chart", "diagram", "mermaid", "svg")

_FENCE = re.compile(r"(?m)^([ \t]*)(`{3,12}|~{3,12})[ \t]*(?![ \t])([\w.+-]*)(?![\w.+-])[^\n]*\n(.*?)\n[ \t]*\2[ \t]*$", re.S)
_MERMAID = re.compile(r"(?im)^[ \t]*%%[ \t]*caption(?:[ \t]*:[ \t]*|[ \t]+)(.*)$")
_SVG = re.compile(r"(?is)<!--\s*caption(?:\s*:\s*|\s+)(.*?)-->")
_JSON_KEY = re.compile(r'"caption"\s*:\s*("(?:[^"\\]|\\.)*")')


def _clean(v) -> str:
    return re.sub(r"\s+", " ", v).strip()[:2000] if isinstance(v, str) else ""


def caption_of(lang: str, body: str) -> str:
    lang, body = (lang or "").lower(), body or ""
    if lang == "mermaid":
        m = _MERMAID.search(body)
        return _clean(m.group(1)) if m else ""
    if lang == "svg":
        m = _SVG.search(body[:body.rfind("-->") + 3])
        return _clean(m.group(1).replace("&#45;", "-")) if m else ""
    if '"caption"' not in body:
        return ""
    try:
        o = json.loads(body)
        return _clean(o.get("caption")) if isinstance(o, dict) else ""
    except ValueError:
        # JSON as an AI sometimes writes it (a trailing comma, a comment): the key's own string is still read
        m = _JSON_KEY.search(body)
        try:
            return _clean(json.loads(m.group(1))) if m else ""
        except ValueError:
            return ""


def number(text: str, start: int = 0) -> tuple[str, int]:
    n, text = start, text or ""
    if text.count("```") + text.count("~~~") > 2000:  # (each one never closed is read on from to the end)
        return text, n

    def one(m: re.Match) -> str:
        nonlocal n
        lang = m.group(3).lower()
        if lang not in FIGURE_LANGS:
            return m.group(0)
        n += 1
        cap = caption_of(lang, m.group(4))
        return f"{m.group(0)}\n\n{m.group(1)}**Figure {n}.** {cap}" if cap else m.group(0)

    return _FENCE.sub(one, text), n
