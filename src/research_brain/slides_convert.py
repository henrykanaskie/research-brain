"""A figure or table already in the chat, made into a slide here, with no AI.

"turn this chart into a slide", "make that table a slide", "put both diagrams on slides", "/slides the table above":
when the thing referred to is a figure block (```chart, ```diagram, ```mermaid, ```svg) or a Markdown table in a
recent answer, the slide is built from it as it is. The new answer copies the figure blocks (a slide's figure is a
figure of its own answer, static/slides.js answerFigures) and adds a ```slides outline marked "as_is" (no title
or closing slide added: app/slides_design.py plan). Anything that needs words written ("the results", "your last
answer") is left to the AI, which is told to reuse that content (app/intent.py SLIDES_REUSE).

  build(text, messages, make="") -> {"content", "slides", "said"} or None   (POST /api/slides/convert)
"""
from __future__ import annotations

import json
import re

from .textscan import Closed

FIG_LANGS = {"chart", "vega-lite", "vegalite", "diagram", "mermaid", "svg"}
_FENCE = Closed(r"```[ \t]*([\w.+-]+)(?![\w.+-])[^\n]*\n(.*?)\n```", "\n```", re.S)
_TABLE = re.compile(r"(?:^|\n)((?:[ \t]*\|[^\n]*\|[ \t]*\n)[ \t]*(?:[|:][ \t:]*)?--[-:| \t]*\n(?:[ \t]*\|[^\n]*\|[ \t]*(?:\n|$))+)")
_HEADING = re.compile(r"^\s*(?:#{1,6}\s+(.+?)\s*#*|\*\*(.+?)\*\*:?)\s*$", re.M)

_WHAT = {
    "table": r"tables?",
    "figure": r"charts?|plots?|graphs?|figures?|figs?|visuals?|visualizations?|diagrams?|flow ?charts?|schematics?|"
              r"drawings?|pictures?|images?|mermaid|histograms?|heat ?maps?|scatter ?plots?",
    "any": r"this|that|it|these|those|them|both|the (?:last|previous) one",
}
_PLURAL = re.compile(r"\b(these|those|them|both|all|tables|charts|plots|graphs|figures|diagrams|visuals|pictures|images)\b", re.I)
_SLIDE = r"(?:a |an |one |its own |a single |some |two |three |several |\d+ )?(?:slides?|(?:slide )?deck|powerpoint(?: slides?)?|ppt(?: slides?)?)"
_FORMS = (
    re.compile(r"^\s*(?:(?:please|pls|can you|could you|would you)\s+)?(?:make|turn|put|convert|build|change|transform|move|reformat)\s+"
               r"(?P<ref>.{1,70}?)\s+(?:into|onto|on|to|as|in)\s+" + _SLIDE + r"(?P<rest>.*)$", re.I),
    re.compile(r"^\s*(?:(?:please|pls|can you|could you|would you)\s+)?(?:make|turn)\s+(?P<ref>.{1,70}?)\s+"
               r"(?:a|an|one|its own|a single|their own)\s+(?:slides?|(?:slide )?deck|powerpoint slides?)(?P<rest>.*)$", re.I),
    re.compile(r"^\s*(?:(?:please|pls|can you|could you|would you)\s+)?(?:make|build|create|give|do)\s+(?:me\s+)?" + _SLIDE +
               r"\s+(?:of|from|with|showing|out of)\s+(?P<ref>.{1,70}?)(?P<rest>)$", re.I),
    re.compile(r"^\s*(?:(?:please|pls|can you|could you|would you)\s+)?(?:a|one)\s+slides?\s+(?:of|with|showing)\s+(?P<ref>.{1,70}?)(?P<rest>)$", re.I),
    re.compile(r"^\s*/slides?\s+(?P<ref>.{1,70}?)(?P<rest>)$", re.I),
)
# what may follow without asking for any writing ("for my talk", "please", "for the group meeting")
_REST_OK = re.compile(r"^[\s.!,]*(?:(?:please|pls|thanks|thank you|for (?:my|the|our|a) [\w -]{1,30}|as is|as it is|"
                      r"each|separately|one per slide|on (?:its|their) own)[\s.!,]*)*$", re.I)
# the referent itself must name a figure or a table (or point at one): "the results", "your answer" need the AI
_REF_OK = re.compile(r"^(?:the |this |that |these |those |both |all |all the |all of the |your |my |its )?(?:last |previous |"
                     r"above |earlier |first |second |new |same )?(?:(?P<kind>" + _WHAT["table"] + "|" + _WHAT["figure"] +
                     r")|(?P<pron>it|this|that|these|those|them|both|the (?:last|previous) one))(?:\s+(?:above|again|there|"
                     r"you (?:just )?(?:made|drew|plotted)|from (?:before|earlier|your (?:last )?answer)))?\s*$", re.I)
_MAKE_REF = re.compile(r"^\s*(?:(?:the |this |that |these |those |both |your |my )?(?:last |previous |above )?"
                       r"(?:" + _WHAT["table"] + "|" + _WHAT["figure"] + r")|it|this|that|these|those|them|both)"
                       r"(?:\s+above)?\s*[.!]?\s*$", re.I)


def ask(text: str, make: str = "") -> dict | None:
    """{"want": "figure"|"table"|"any", "plural": bool} when the message only asks to make a figure or a table already
    in the chat into a slide; None otherwise."""
    t = " ".join(str(text or "").split())
    if not t or len(t) > 200 or "```" in t:
        return None
    ref = None
    if make == "slides" and _MAKE_REF.match(t):  # Slides picked in Make, and the question only points at something
        ref = t.strip(" .!")
    else:
        for f in _FORMS:
            m = f.match(t)
            if m and _REST_OK.match(m.group("rest") or ""):
                ref = m.group("ref").strip(" .!")
                break
    if not ref:
        return None
    m = _REF_OK.match(ref)
    if not m:
        return None
    word = (m.group("kind") or "").lower()
    want = "table" if re.match(_WHAT["table"], word) else "figure" if word else "any"
    return {"want": want, "plural": bool(_PLURAL.search(ref))}


def _title_of(lang: str, src: str, before: str) -> str:
    """A figure's own title (its spec), else the heading just above it in the answer, else ""."""
    if lang in ("chart", "vega-lite", "vegalite", "diagram"):
        try:
            d = json.loads(src)
            tt = d.get("title")
            if isinstance(tt, dict):
                tt = tt.get("text")
            if isinstance(tt, list):
                tt = " ".join(str(x) for x in tt)
            if isinstance(tt, str) and tt.strip():
                return tt.strip()[:160]
        except (ValueError, AttributeError):
            pass
    if lang == "mermaid":
        m = re.search(r"^[^\S\n]*title\s+(.+)$", src, re.M)
        if m:
            return m.group(1).strip()[:160]
    if lang == "svg":
        m = re.search(r"<title>([^<]{1,160})</title>", src)
        if m:
            return m.group(1).strip()
    hs = [(a or b).strip() for a, b in _HEADING.findall(before[-600:])]
    return hs[-1][:160] if hs else ""


def _rows(table: str) -> tuple[list[str], list[list[str]]]:
    lines = [ln.strip() for ln in table.strip().splitlines() if ln.strip()]
    cells = [[c.strip().replace("**", "") for c in ln.strip("|").split("|")] for ln in lines]
    head, body = cells[0], [r for r in cells[2:]]
    return head, body


def _items(content: str, want: str) -> list[dict]:
    """The figures and tables of an answer, in order: {"kind", "lang", "src", "at", "title"}."""
    out = []
    if want in ("figure", "any"):
        for m in _FENCE.finditer(content):
            lang = m.group(1).lower()
            if lang in FIG_LANGS:
                out.append({"kind": "figure", "lang": lang, "src": m.group(2), "at": m.start(),
                            "title": _title_of(lang, m.group(2), content[:m.start()])})
    if want in ("table", "any"):
        fenced = [(m.start(), m.end()) for m in _FENCE.finditer(content)]
        for m in _TABLE.finditer(content):
            if any(a <= m.start(1) < b for a, b in fenced):
                continue
            head, body = _rows(m.group(1))
            if head and body:
                out.append({"kind": "table", "columns": head, "rows": body, "at": m.start(1),
                            "title": _title_of("", "", content[:m.start(1)])})
    return sorted(out, key=lambda x: x["at"])


def build(text: str, messages: list, make: str = "") -> dict | None:
    """The answer that shows it as a slide, or None when it isn't a figure or table already in the chat (the AI then
    makes the slides). messages: the chat's assistant answers, newest last ({"content"} or plain strings)."""
    a = ask(text, make)
    if not a:
        return None
    found: list[dict] = []
    for msg in reversed(list(messages or [])[-12:]):
        content = msg.get("content") if isinstance(msg, dict) else msg
        if not isinstance(content, str) or "```slides" in content and not _items(content.split("```slides")[0], a["want"]):
            continue
        items = _items(content, a["want"])
        if items:
            mi = msg.get("i") if isinstance(msg, dict) and isinstance(msg.get("i"), int) else -1
            figs = [x for x in _items(content, "figure")]
            for it in items:  # where each figure is in its answer: the deck shows that figure, not a copy of it
                it["mi"] = mi
                it["k"] = next((j for j, f in enumerate(figs) if f["at"] == it["at"]), 0)
            found = items if a["plural"] else items[-1:]
            break
    if not found:
        return None
    found = found[:6]
    slides, refs, n = [], [], 0
    for it in found:
        if it["kind"] == "figure":
            n += 1
            # the figure stays in its own answer (the new one shows just the deck): the deck points at it, and keeps
            # its block to find it again or to draw it if that answer is gone (static/slides.js figs)
            refs.append({"mi": it.get("mi", -1), "k": it.get("k", 0), "lang": it["lang"], "src": it["src"]})
            slides.append({"layout": "figure", "title": it["title"] or (f"Figure {n}" if len(found) > 1 else "Figure"), "figure": n})
        else:
            slides.append({"layout": "table", "title": it["title"] or "Table", "columns": it["columns"][:6],
                           "rows": [r[:6] for r in it["rows"][:12]]})
    deck_title = slides[0]["title"] if len(slides) == 1 else (found[0]["title"] or "Slides")
    outline = {"title": deck_title, "as_is": True, "slides": slides}
    if refs:
        outline["figures_from"] = refs
    what = "it" if len(found) == 1 else f"the {len(found)} {'figures' if all(x['kind'] == 'figure' for x in found) else 'items'}"
    cut = any(it["kind"] == "table" and len(it["rows"]) > 12 for it in found)
    lead = (f"Here {'it is' if len(found) == 1 else 'they are'} as {'a slide' if len(slides) == 1 else 'slides'}, made from "
            f"{what} as {'it is' if len(found) == 1 else 'they are'} (no AI needed). Click a slide to edit it, use Look for the "
            f"theme and Text for fonts and sizes, or just say something like “titles in Georgia 36 pt”.")
    if cut:
        lead += " A slide holds up to 12 rows, so the table is cut there; split it over two slides by editing it."
    content = lead + "\n\n```slides\n" + json.dumps(outline, ensure_ascii=False, indent=2) + "\n```"
    return {"content": content, "slides": len(slides), "said": what}
