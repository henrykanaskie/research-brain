"""What the user is asking the AI to make, read from the question itself (no AI call), and a hint for this turn.

Weaker models often pick the wrong format: a Python script when asked for a scatter plot, a sequence diagram for a
pipeline, a Markdown table when asked for a chart. The chat's instructions list every format, but a small model
weighs the question far more than a long list it read earlier. So when the question clearly asks for one kind of
thing, a short hint goes right after the question, naming the exact block and a minimal template filled with the
request's own words. Capable models get a one-line nudge; local models get the template.

detect(question) -> {"kind": "chart|diagram|page|slides|python", "subject": "..."} or None
hint(question, tier) -> text to append after the question ("" when nothing is asked for)
"""
from __future__ import annotations

import json
import re

ASK = (r"(make|create|draw|plot|graph|chart|show|visuali[sz]e|generate|build|sketch|design|produce|render|give me|"
       r"can you|could you|would you|i need|i want|turn|convert|put|lay out|map out|illustrate|animate|simulate|"
       r"prepare|write|code|compute|calculate)")

# strongest signal first: the first kind whose pattern matches wins. A page needs a strong sign (something to play
# with); a weak one (a "dashboard", a "tool") only counts when nothing structural (a diagram) is asked for.
KINDS = [
    ("slides", r"\b(slides?|slide ?deck|deck|presentation|powerpoint|pptx|keynote)\b"),
    ("page", r"\b(interactive|explorable|explainer|calculator|sliders?|widget|playground|simulator|simulate|"
             r"play with|drag|tweak|i can (change|move|drag|adjust|set)|adjust (the|it))\b"),
    ("python", r"\b(write|give me|show me|make)\b.{0,30}\b(python|code|script|program|function)\b|"
               r"\bin python\b|\bpython (code|script)\b"),
    ("diagram", r"\b(diagram|flow ?chart|flow diagram|pipeline|workflow|architecture|schematic|block diagram|"
                r"mechanism|process map|mind ?map|concept map|state machine|decision tree|cycle|steps? of|stages? of|"
                r"how .{0,40} (flows|works|connects))\b"),
    ("page", r"\b(dashboard|tool|app|demo|animat(e|ion|ed))\b"),
    ("chart", r"\b(chart|plot|graph|figure|histogram|scatter|bar ?chart|line ?chart|heat ?map|box ?plot|"
              r"time ?series|timeline|trend|over time|versus|vs\.?|against|distribution|error bars?|correlation|"
              r"compar(e|es|ing|ison))\b"),
]
NEG = re.compile(r"\b(don'?t|do not|no need to|without|instead of|not)\b(?:\s+\w+){0,3}?\s+(charts?|plots?|graphs?|diagrams?|figures?|slides?|code|page)\b", re.I)
# questions about a thing ("what is a pipeline?") rather than requests for one
EXPLAIN = re.compile(r"^\s*(what|why|how|when|where|who|which|is|are|does|do|explain|define|tell me about|summari[sz]e|"
                     r"describe|discuss|review|list|outline the (main|key))\b", re.I)


def detect(question: str) -> dict | None:
    q = " ".join(str(question or "").split())
    if not q or len(q) > 4000:
        return None
    low = q.lower()
    if NEG.search(low):
        return None
    asks = re.search(r"\b" + ASK + r"\b", low) is not None
    for kind, pat in KINDS:
        m = re.search(pat, low)
        if not m:
            continue
        if kind == "chart" and m.group(0).startswith(("versus", "vs", "against", "distribution", "correlation", "trend",
                                                      "over time", "compar")) and not (asks and re.search(r"\d", q)):
            continue  # "how does X compare with Y?" is a question; "visualize how they compare: 4.1, 3.2" a request
        if EXPLAIN.match(low) and not asks:
            return None
        if not asks and kind not in ("slides", "page"):
            # a bare noun phrase ("a flowchart of the method") counts; a question mentioning one doesn't
            if "?" in q:
                return None
        return {"kind": kind, "subject": subject(q)}
    return None


def subject(q: str) -> str:
    """The thing to make, from the request: its quoted phrase, else the words after "of/about/for/showing"."""
    m = re.search(r"[\"“']([^\"”']{3,80})[\"”']", q)
    if m:
        return m.group(1).strip()
    m = None
    for w in ("of", "about", "showing", "comparing", "explaining", "for", "on"):
        m = re.search(r"\b" + w + r"\s+(.{3,120})", q, re.I)
        if m:
            break
    s = (m.group(1) if m else q).strip()
    s = re.split(r"[.;:!?]|\b(?:with|using|where|so that|and mark|and show)\b", s)[0].strip(" ,")
    words = s.split()
    s = " ".join(words[:10])
    return s[:1].upper() + s[1:] if s else "Figure"


def _template(kind: str, subj: str) -> str:
    t = json.dumps(subj)
    if kind == "chart":
        return ('```chart\n{"kind": "bar", "title": ' + t + ', "data": [{"name": "A", "value": 1.0}, '
                '{"name": "B", "value": 2.0}], "x": "name", "y": {"field": "value", "title": "Value", "unit": ""}}\n```')
    if kind == "diagram":
        return ('```diagram\n{"nodes": [{"id": "a", "label": "First step"}, {"id": "b", "label": "Next step"}, '
                '{"id": "c", "label": "Result"}], "edges": [{"from": "a", "to": "b"}, {"from": "b", "to": "c"}]}\n```')
    if kind == "page":
        return ('```page\n{"title": ' + t + ', "intro": "One sentence on what it shows.", "params": [{"id": "x", '
                '"label": "Input", "min": 0, "max": 10, "value": 1, "unit": ""}], "outputs": [{"id": "y", "label": '
                '"Result", "expr": "2*x", "unit": ""}]}\n```')
    if kind == "slides":
        return ('```slides\n{"title": ' + t + ', "slides": [{"layout": "title", "title": ' + t + '}, {"layout": '
                '"bullets", "title": "Key point", "bullets": ["Short point"], "notes": "What to say."}]}\n```')
    if kind == "python":
        return "```python\nimport numpy as np\nimport matplotlib.pyplot as plt\n# ...\nplt.show()\n```"
    return ""


WHAT = {"chart": "a chart", "diagram": "a diagram", "page": "an interactive page", "slides": "slides",
        "python": "Python code they can run"}
BLOCK = {"chart": "chart", "diagram": "diagram", "page": "page", "slides": "slides", "python": "python"}
AVOID = {
    "chart": "Not a table, not Python, not a mermaid chart: the app draws the ```chart block and designs it.",
    "diagram": "Not a mermaid sequence diagram, not a bullet list: the app lays out and styles the ```diagram block.",
    "page": "Not a description of a page: the ```page block itself (a JSON page spec, or one complete HTML document).",
    "slides": "Not a list of slides in prose: the ```slides block (the app fills the user's PowerPoint template).",
    "python": "Self-contained, quick, numpy/pandas/scipy/matplotlib only; it runs in the app.",
}


def hint(question: str, tier: str = "rich", found: dict | None = None) -> str:
    """The hint that goes after the question for this turn ("" when the question asks for nothing in particular)."""
    d = found if found is not None else detect(question)
    if not d:
        return ""
    kind = d["kind"]
    if tier != "lite":
        return (f"\n\n(The user wants {WHAT[kind]}: answer with a ```{BLOCK[kind]} block, plus a short caption. "
                f"{AVOID[kind]})")
    return (f"\n\nFORMAT FOR THIS ANSWER: the user wants {WHAT[kind]}. Write exactly one ```{BLOCK[kind]} block, with "
            f"one sentence before it. {AVOID[kind]} Fill this template with the real content (more rows, nodes or "
            f"slides as needed):\n{_template(kind, d['subject'])}")
