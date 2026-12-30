"""What the user is asking the AI to make, read from the question itself (no AI call), and a hint for this turn.

Weaker models often pick the wrong format: a Python script when asked for a scatter plot, a sequence diagram for a
pipeline, a Markdown table when asked for a chart. The chat's instructions list every format, but a small model
weighs the question far more than a long list it read earlier. So when the question clearly asks for one kind of
thing, a short hint goes right after the question, naming the exact block and a minimal template filled with the
request's own words. Capable models get a one-line nudge; local models get the template.

How it decides: every format collects points from the words of the request (a "toggle" or "something I can play with"
is a page; a "protocol", "the stages" or "how they connect" a diagram; "fit", "run the right test" or "regression" is
Python; "plot", "bars", "over time" with numbers a chart), and the request must actually ask for something (a verb
like make, show, lay out, run, let me, or a noun phrase on its own), not ask a question about it. The best score wins;
when a second format scores almost as well, the hint names both and lets the model choose, rather than forcing a
wrong one.

detect(question) -> {"kind": "chart|diagram|page|slides|python", "subject": "...", "alt": other kind or None} or None
hint(question, tier) -> text to append after the question ("" when nothing is asked for)
"""
from __future__ import annotations

import json
import re

from . import applog

KINDS = ("manim", "slides", "page", "python", "diagram", "chart")  # also the order that breaks a tie

# (kind, weight, pattern). Weights: 5 an explicit request for that format, 3 a strong sign, 2 a usual sign, 1 a hint.
SIGNS: list[tuple[str, int, str]] = [
    # manim: animated explainer video
    ("manim", 6, r"\b(manim|mp4|video(?: explainer| walkthrough| summary| about| of| on| for)?|3blue1brown|3b1b)\b"),
    ("manim", 4, r"\b(animated? (?:video|explainer|walkthrough|movie|clip)|make a video|create a video|generate a video|render a video)\b"),
    # slides
    ("slides", 5, r"\b(slides|slide ?deck|deck|presentation|powerpoint|pptx|keynote)\b|\b(?:a|one|single|title|each|per|"
                  r"first|last|next) slide\b|\b\d+[- ]slides?\b"),
    ("slides", 3, r"\b(a|short|quick|(?:\d+|one|two|three|five|ten|fifteen|twenty|thirty)[- ]minutes?) talk\b|\btalk (for|at|on)\b|\b(qualifying|defen[cs]e|viva) (exam )?slides\b"),
    # pages: something to play with
    ("page", 5, r"\b(interactive|explorable|explorer|explainer|playground|simulator|widget|calculator|sliders?|"
                r"toggles?|dashboard)\b"),
    ("page", 4, r"\b(play with|something i can|where i can|so (?:that )?i can (?:change|vary|adjust|set|drag|toggle|play|try|explore|tweak|switch|pick|enter|type)|that lets me|let me (?:explore|vary|change|"
                r"adjust|try|play|tweak|set|switch|see what happens)|as i (?:vary|change|adjust|move|drag|increase|"
                r"decrease)|i can (?:change|vary|adjust|set|drag|toggle|enter|move|switch|tweak|type)|switch between|"
                r"inputs? for)\b"),
    ("page", 3, r"\b(help me (?:see|get a feel|build (?:an |some )?intuition|play)|interface|be able to (?:drag|change|"
                r"vary|adjust|set|pick|choose|toggle|move|type|enter)|drag (?:a|the|it|points?)|i pick|i choose|i select|"
                r"(?:and|then) it (?:tells|shows|gives|computes|updates?)|convert(?:s|er)? between|converter|tweak|watch (?:it|the|how)|"
                r"click through|step through|see (?:it|the \w+(?: \w+)?) (?:update|change|"
                r"move|respond))\b"),
    ("page", 5, r"\b(?:something|a thing|a little \w+|a (?:small |quick |simple )?(?:tool|app|page|playground|toy)|an app)"
                r" (?:where|that|in which|so) (?:i|we|you|they|students?|users?|people|one|someone|my \w+)\b|"
                r"\b(?:something|a thing|a page|a tool) (?:my|our|the) \w+ can\b|\b(?:mess|fiddle|tinker|play) (?:around )?with\b|"
                r"\b(?:switch|turn|toggle) .{1,40} on and off\b|\bon and off\b"),
    ("page", 3, r"\b(?:slide|nudge|drag|dial) (?:the|a|its|their) \w+|\btypes? (?:in|a|an|the)\b.{1,60}\b(?:and|to) "
                r"(?:get|see)s?\b|\b(?:pick|choose|select)s? .{1,40}\b(?:and|then) (?:it|they|that) "
                r"(?:tells?|shows?|gives?|updates?)\b|\bupdates? live\b|\blets? (?:the )?(?:user|users|you|them) \w+"),
    ("page", 2, r"\b(app|tool|demo|animat(?:e|ion|ed))\b"),
    ("page", 1, r"\b(simulat(?:e|ion|ing))\b"),
    # python: compute something
    ("python", 5, r"\b(python|script|program|jupyter|notebook|numpy|pandas|scipy|matplotlib|code (?:it|this|that|to|"
                  r"which|for)|(?:produce|write|give me|generate) (?:the |some )?code)\b|\bin code\b"),
    ("python", 2, r"\b(run|compute|calculate|estimate|fit(?:ting)?|regress(?:ion)?|anova|t-?test|chi-?squared?|"
                  r"wilcoxon|mann-?whitney|significan(?:t|ce)|p-?values?|statistic(?:s|al)?|autocorrelation|"
                  r"fourier transform|fft|uncertaint(?:y|ies)|confidence intervals?|half-life|bootstrap|monte carlo|"
                  r"random walks?|residuals?|stats|differ(?:s|ence)? (?:significantly|between|from)|work out|standard deviation|"
                  r"variances?|test (?:if|whether)|log-?rank|"
                  r"if (?:they|the \w+(?: \w+)?) differ)\b"),
    ("python", 2, r"\btest (?:it|this|that|whether|for|properly)\b|\bthe right test\b|\bcorrelat(?:ed|ion) test\b"),
    # diagram: processes, structures, mechanisms
    ("diagram", 5, r"\b(diagram|flow ?chart|flow diagram|schematic|block diagram|mind ?map|concept map|state machine|"
                   r"decision tree|as a flow|org chart|ray diagram|free[- ]body|energy[- ]level)\b"),
    ("diagram", 3, r"\b(architecture|pipeline|workflow|protocol|procedure|life ?-?cycle|lay (?:it )?out|layout of|map (?:out|the)|"
                   r"feedback loops?|signall?ing|cascade|pathway|mechanism|cross[- ]section|apparatus|experimental setup|"
                   r"optical setup|multi[- ]panel)\b"),
    ("diagram", 4, r"\b(?:is|are|gets?) (?:wired|connected|hooked up|plugged|set up|put together|laid out|organi[sz]ed|"
                   r"structured|built)\b|\b(?:hangs?|fits?) together\b|\bchain of (?:command|events|custody)\b|"
                   r"\bwho (?:calls|contacts|reports to|informs|tells|hands off to) (?:whom|who)\b|"
                   r"\b(?:moves?|flows?|travels?|goes|passes) through\b|\b(?:the )?order in which\b|"
                   r"\b(?:what|how) .{1,60} (?:sequence|wiring|setup|set-up|layout) looks like\b|\bas a picture\b|"
                   r"\bfeeds? into\b"),
    ("diagram", 2, r"\b(process(?:es)?|steps?|stages?|phases?|cycle|life ?-?cycle|components|structure of|"
                   r"hand (?:off|over|data)|(?:moves?|goes|travels?|passes|gets|flows?|escalates?|progresses?|develops?|turns?|"
                   r"changes?|evolves?|leads?) from \w+(?: \w+){0,4} to|order of (?:operations|steps|events)|"
                   r"sequence of|relationship between|hierarchy|from \w+(?: \w+){0,3} to \w+|"
                   r"hand .{0,20} to each other|how (?:it|they|the \w+|\w+) (?:connect|flow|work|fit|interact|hand)s?)\b"),
    # chart: show data
    ("chart", 5, r"\b(charts?|histograms?|scatter(?: ?plot)?|bar ?charts?|line ?charts?|heat ?maps?|box ?plots?|"
                 r"pie ?charts?|time ?series|timeline)\b"),
    ("chart", 3, r"\b(plot|graph|bars|as bars|curves?|as a line|a line (?:chart|plot|graph)?|side by side|as a pie|pie|"
                 r"stacked|grouped bars?|stacked bars?)\b"),
    ("chart", 2, r"\b(figure|over time|versus|vs\.?|against|distribution|error bars?|trend|correlation|"
                 r"compar(?:e|es|ing|ison)|changed? (?:from|over)|(?:drops?|rises?|grows?|declines?|increases?|"
                 r"decreases?|changes?|falls?) (?:as|with|over|when))\b"),
    # a generic wish to see it
    ("diagram", 1, r"\b(visual(?:ly)?|visuali[sz]e|picture|draw|sketch|depict|illustrat(?:e|ion)|as a figure|with a figure)\b"),
    ("chart", 1, r"\b(visual(?:ly)?|visuali[sz]e|picture|show (?:me )?(?:how|what))\b"),
]

# A figure asked for outright, in the user's own word for it ("make this into a really intricate figure", "draw me a
# picture of the sphere", "I want an illustration of the gun"). "figure" alone is no sign ("Figure 3 shows...",
# "what would be a good figure for this slide?"), so a request that named no diagram, chart or apparatus was an
# ordinary answer: no brief for the drawing, and the two-line svg rule was all the AI had to go on.
_FIG_ADJ = (r"(?:(?!(?:of|a|an|the|in|on|for|to|and|or|is|are|was|that|this|these|those|with|about|from|my|your|our|"
            r"it)\b)[\w-]+,?\s+){0,5}?")
_FIG_NOUN = r"(?:figures?|illustrations?|drawings?|pictures?|graphics?|infographics?|visuals?|sketch(?:es)?)\b"
_FIG_A = r"(?:a|an|some|another|one|two|three|four|a few|a couple of|several|\d+)\s+"
FIGURE_ASKED = re.compile(
    r"(?:\b(?:make|draw|create|generate|sketch|design|produce|prepare|render|build|redo|redraw)\s+(?:me\s+|us\s+)?"
    r"(?:up\s+)?|\b(?:give|show|get)\s+(?:me|us)\s+|\b(?:i|we)(?:'d|\u2019d| would)?\s+(?:like|love|want|wanted|need)\s+"
    r"(?:to (?:see|have|get)\s+)?|\b(?:can|could|may)\s+(?:i|we)\s+(?:have|get|see)\s+|\b(?:as|into|with)\s+)"
    + _FIG_A + _FIG_ADJ + _FIG_NOUN +
    r"|^(?:please\s+)?(?:a|an|one|another)\s+" + _FIG_ADJ + _FIG_NOUN + r"\s+(?:of|for|showing|comparing|with|about|on|that|to)\b",
    re.I)

# How much the figure should hold, when the user says ("a really intricate figure", "much more detailed", "too
# simple"): the brief below (FIGURE_INTRICATE) goes with the request, and outranks the tidy defaults.
DETAIL_WORDS = re.compile(
    r"\b(intricate|advanced|artistic|elaborate|detailed|(?:more|much|lots? of|full of|great|fine|rich in) detail|in full detail|"
    r"as detailed as possible|high[- ]detail|high[- ]end|finely|rich(?:er|ly)?|complex|comprehensive|in[- ]depth|"
    r"thorough|sophisticated|ambitious|impressive|stunning|beautiful|gorgeous|fancy|illustrative|technical|layered|"
    r"cut-?away|exploded|zoomed|inset|annotated|dense|exhaustive|next[- ]level|masterpiece|professional|polished|"
    r"editorial|cinematic|dramatic|vivid|vibrant|aesthetic|stylized|stylised|painterly|museum|artwork|"
    r"scientific american|quanta|"
    r"multi[- ]panel|(?:publication|journal|nature|science|textbook)[- ](?:quality|grade|ready|style)|high[- ]quality|"
    r"(?:too|so|very|overly|really) (?:simple|simplistic|plain|basic|boring|bare|sparse|minimal|empty|bland)|"
    r"(?:less|not so|not as) (?:simple|simplistic|plain|basic|boring|bare|sparse|minimal|bland))\b", re.I)
ARTISTIC_WORDS = re.compile(
    r"\b(artistic|visually artistic|editorial|scientific american|quanta|museum|cinematic|dramatic|painterly|"
    r"expressive|aesthetic|stylized|stylised|stunning|gorgeous|beautiful|eye[- ]catching|vivid|vibrant|artwork|"
    r"(?:too|so|very|overly|really) (?:bland|dry|sterile|clinical|boring)|"
    r"(?:less|not so|not as) (?:bland|dry|sterile|clinical|boring))\b", re.I)
# The user is unhappy with what was just drawn, or wants it drawn another way
CORRECTION = re.compile(
    r"\b(not (?:quite |really |exactly |at all )?what i|i (?:wanted|meant|was (?:looking|hoping|asking) for|asked for)|"
    r"try again|do it again|once more|redo|redraw|draw it|another (?:try|go|version|one)|start over)\b", re.I)

# with data in the request (three numbers or more), a wish to see it is a chart
SEE_DATA = re.compile(r"\b(see|look at|looks? like|plotted|picture|visual(?:ly|i[sz]e)?|side by side|breakdown|"
                      r"together|compar(?:e|ing|ison)|where it (?:peaks|drops|rises)|diverge|jumps? out|spot)\b", re.I)

# a request, not a question: one of these at the start of a sentence, or a polite request anywhere
ASK_START = (r"(?:please\s+)?(make|create|draw|plot|graph|chart|show|visuali[sz]e|generate|build|sketch|design|"
             r"produce|render|give|turn|convert|put|lay|map|illustrate|animate|simulate|prepare|write|code|compute|"
             r"calculate|fit|run|do|estimate|test|outline|walk me through|let me|help me|compare|i want|i need|"
             r"i'?d like|we need|a |an |the )\b")
ASK_ANY = re.compile(r"\b(can you|could you|would you|will you|please|i want|i need|i'?d like|i'?d love|let me|help me|"
                     r"give me|show me|make me|build me|for me|can i see|can we see|could we have|can we have|"
                     r"would (?:be great|help|save)|look like plotted)\b", re.I)
NEG = re.compile(r"\b(don'?t|do not|no need to|without|instead of|not)\b(?:\s+\w+){0,3}?\s+(charts?|plots?|graphs?|"
                 r"diagrams?|figures?|slides?|code|page|anything|drawings?|visuals?)\b", re.I)
# questions about a thing ("what is a pipeline?") rather than requests for one
EXPLAIN = re.compile(r"^\s*(what|why|how|when|where|who|which|whose|is|are|was|were|does|do(?= (?:you|i|we|they|"
                     r"these|those|it|the \w+ \w*\s*(?:differ|work|matter|agree|change)))|did|should|would|could|"
                     r"explain|define|tell me about|summari[sz]e|describe|discuss|review|list)\b", re.I)


def _numbers(q: str) -> int:
    return len(re.findall(r"(?<![\w.])-?\d+(?:[.,]\d+)?(?:e-?\d+)?\s*%?", q))


THANKS = re.compile(r"^\s*(thanks|thank you|great|perfect|nice|cool|ok(?:ay)?|good|awesome|that'?s|this is|looks)\b",
                    re.I)


# an explicit wish for something made, even inside a question ("explain with a figure how...", "as a diagram")
MAKE_IT = re.compile(r"\b(as an? (?:diagram|figure|chart|flow|picture|plot|graph|slides?|deck|page|table)|"
                     r"with an? (?:figure|diagram|chart|flow|picture|plot|graph|sliders?)|in an? (?:figure|diagram|chart|"
                     r"plot|graph)|visually|draw|sketch|depict|diagram (?:the|it|this|that|how|our|my))\b", re.I)


# A diagram asked for in words: the thing named, or a wish to see it drawn ("Show the lifecycle", "show me how",
# "lay out the architecture"). "show" anywhere and "layout" no longer count, and the words end at a word boundary:
# "make a figure showing X", "it shows" and "the layout of the room" counted as asking for a diagram. A figure of
# something with a structure is one ("a figure of the pipeline"); a figure of numbers is a chart (diagram_rule).
DIAGRAM_ASKED = re.compile(r"(?:^|[.!?;:]\s+)(?:please\s+)?(show)\b(?! of\b)|\b(?:(show) me|(lay) (?:it |them |this )?out|"
                           r"(map) (?:it |them |this )?out|(diagrams?|flow ?charts?|flow diagrams?|schematics?|"
                           r"block diagrams?|mind ?maps?|concept maps?|state machines?|decision trees?|org charts?|"
                           r"as a flow|draw(?:ing)?|sketch|depict|as a picture|visually|visuali[sz]e|"
                           r"illustrat(?:e|ion)|figures?))\b", re.I)
# Several diagrams asked for: the cap of one diagram per answer doesn't apply
DIAGRAMS_MANY = re.compile(r"\b((?:two|three|four|five|several|a few|some|multiple|\d+|separate) (?:\w+ )?(?:diagrams|"
                           r"flow ?charts|schematics|figures)|diagrams? (?:for|of) (?:each|every)|(?:a|one) diagram "
                           r"(?:for|per) (?:each|every)|diagrams|flow ?charts|schematics|draw (?:them|each|all|both)|(?:both|all|each) "
                           r"(?:as )?(?:a )?diagrams?)\b", re.I)
# Something other than a figure asked for: a table, a summary, an outline, text. No diagram then, unless asked.
OTHER_FORMAT = re.compile(r"\b(tables?|summar(?:y|ies|i[sz]e)|overview|outline|list|bullet(?: points)?|write-?up|"
                          r"report|essay|paragraphs?|email|letter|memo|text|review|literature review|comparison)\b",
                          re.I)
# A request to make something ("make a summary", "create a table", "put together an overview")
MAKE_VERB = re.compile(r"^\s*(?:(?:can|could|would) you\s+|please\s+)?(make|create|build|produce|prepare|write|draft|"
                       r"generate|put together|compile|give me|i (?:want|need)|i'?d like)\b", re.I)


DRAWN_BLOCK = re.compile(r"```[ \t]*(svg|diagram|mermaid)\b", re.I)


def figure_again(question: str, history: list[dict] | None) -> dict | None:
    """What detect() would return when the last answer drew a figure and this message, not a question, says it was
    not what was wanted or how it should be instead ("not quite what I was looking for, I wanted a very illustrative
    example of the sphere", "much more detailed", "too simple"): the figure is drawn again. Such a message names
    no figure, so it used to be answered in words."""
    q = " ".join(str(question or "").split())
    if not q or len(q) > 600 or q.endswith("?") or EXPLAIN.match(q) or NEG.search(q):
        return None
    last = next((h for h in reversed(history or []) if isinstance(h, dict) and h.get("role") == "assistant"), None)
    if not (last and DRAWN_BLOCK.search(str(last.get("content") or ""))):
        return None
    if not (CORRECTION.search(q) or DETAIL_WORDS.search(q)):
        return None
    return {"kind": "diagram", "subject": subject(q), "alt": None, "again": True}


def diagrams_asked(question: str) -> str:
    """'many' when the question asks for several diagrams, 'one' when it asks for a diagram or a drawing, 'figure'
    when it asks only for "a figure" (a diagram or a chart, whichever the request is), '' when it doesn't."""
    q = " ".join(str(question or "").split())
    if NEG.search(q) or re.search(r"\bno (?:\w+ )?(?:diagrams?|figures?|drawings?|flow ?charts?)\b", q, re.I):
        return ""  # "no diagrams", "without a figure", "don't draw anything"
    if DIAGRAMS_MANY.search(q):
        return "many"
    words = {next(g for g in m.groups() if g).lower() for m in DIAGRAM_ASKED.finditer(q)}
    if not words:
        return ""
    return "figure" if words <= {"figure", "figures"} else "one"


DIAGRAM_NONE = ("\n\n(Note from the app: the user asked for {what}, not a diagram, so write no ```diagram or mermaid "
                "diagram block in this answer.)")
DIAGRAM_ONE = ("\n\n(Note from the app: at most ONE ```diagram block in this answer, and only if the structure "
               "can't be made clear in words: never one per section, and none that restates a list, table or text "
               "already in the answer.)")


def diagram_rule(question: str, found: dict | None) -> tuple[str, int | None]:
    """The diagram rule for this turn: (note to append after the question, how many diagram blocks the answer may
    keep: None for no limit). At most one diagram per answer unless several are asked for; none when the user
    picked or asked for another format (a chart, a table, slides, a page, code, text) and not for a diagram.

    The count is what app/formats.py limit_diagrams enforces on the finished answer; it only ever drops diagrams
    when none were asked for (an answer that was asked for one keeps what it drew)."""
    asked = diagrams_asked(question)
    if asked == "many":
        return "", None
    kind = (found or {}).get("kind")
    if kind == "slides" and (found or {}).get("chosen"):
        # a slide deck draws its own figures (svg, chart, diagram) before the slides block: never forbid them
        return "", None
    if asked == "figure" and kind and kind != "diagram":  # "make a figure of the yields": the figure is the chart
        asked = ""
    if asked:  # asked for one: the prompt says one, the answer keeps what it drew
        return ("" if kind == "diagram" else DIAGRAM_ONE), (1 if asked == "figure" else None)
    if kind and kind != "diagram":
        what = WHAT.get(kind, kind)
        return DIAGRAM_NONE.format(what=what), (0 if (found or {}).get("chosen") else 1)
    if kind == "diagram":  # picked Diagram in the Make menu (or a structure that asks for one): the hint says one
        return "", 1
    q = " ".join(str(question or "").split())
    m = OTHER_FORMAT.search(q)
    if m and _asks(q):
        word = m.group(1).lower()
        return DIAGRAM_NONE.format(what=("an " if word[0] in "aeiou" else "a ") + word), 1
    if MAKE_VERB.search(q):
        return DIAGRAM_ONE, 1
    return "", 1


def _asks(q: str) -> bool:
    """A request to make something, not a question about something: any sentence that isn't phrased as a question
    counts ("Draft slides...", "Bootstrap a 95% interval...", "I'd love to drag..."), and a question counts when it
    asks for something to be made ("can you...", "as a diagram", "with a figure"). Thanks or approval for something
    already made doesn't ("Thanks, that diagram is perfect.")."""
    approval = THANKS.match(q) or re.search(r"\b(works|worked|is (?:perfect|great|good|right)|looks (?:good|great|"
                                            r"right)|thanks|thank you)\b[.! ]*$", q, re.I)
    if approval and not re.search(r"\b(now|next|also|can you|could you|please|make|show|turn|add|change)\b", q, re.I):
        return False
    if ASK_ANY.search(q) or MAKE_IT.search(q):
        return True
    for sent in re.split(r"(?<=[.!?;:])\s+|\n+", q):
        s = sent.strip()
        if s and not s.endswith("?") and not EXPLAIN.match(s):
            return True
    return False


def scores(question: str) -> dict[str, int]:
    low = " ".join(str(question or "").split()).lower()
    out = {k: 0 for k in KINDS}
    for kind, w, pat in SIGNS:
        # each different word of a group counts (up to twice): "fit ... uncertainty ... residuals" is a stronger
        # sign of an analysis than "fit" alone
        hits = {m.group(0) for m in re.finditer(pat, low)}
        out[kind] += w * min(len(hits), 2)
    if FIGURE_ASKED.search(low):  # "a figure", "an illustration": a drawing, unless the words say it is of numbers
        out["diagram"] += 3
        if is_schematic(low) or ARTISTIC_WORDS.search(low):  # physical apparatus or artistic figure: never a plain chart
            out["diagram"] += 3
    if _numbers(low) >= 3:  # data to show or to compute with
        out["chart"] += 1
        out["python"] += 1
        if SEE_DATA.search(low) and out["page"] < 4:  # "I want to see it", "lay these side by side", "the breakdown"
            out["chart"] += 3  # (not when it also asks for something to play with: then both are named)
    elif re.search(r"\bdraw (?:it|this|that|them|how|out)\b|\bdraw .{0,40}\bfor me\b", low):  # no data: a drawing
        out["diagram"] += 3
    return out


def detect(question: str) -> dict | None:
    q = " ".join(str(question or "").split())
    if not q or len(q) > 4000:
        return None
    if NEG.search(q):
        return None
    sc = scores(q)
    ranked = sorted(KINDS, key=lambda k: (-sc[k], KINDS.index(k)))
    top, second = ranked[0], ranked[1]
    if sc[top] < 3:
        return None
    if not _asks(q):  # a question about the thing ("is the protocol reproducible?"), or thanks for it
        return None
    # two formats nearly as good: say both, let the model choose (better than forcing the wrong one)
    alt = second if sc[second] >= max(3, 0.75 * sc[top]) else None
    if top == "diagram" and not DIAGRAM_ASKED.search(q):
        # "the steps of the protocol", "how the pipeline works": a diagram only when one is asked for (or picked in
        # Make); otherwise the model decides, and is told to draw one only when the structure really needs it
        if alt and alt != "slides" and sc[alt] >= 3:
            return {"kind": alt, "subject": subject(q), "alt": None}
        return None
    if alt == "diagram" and not DIAGRAM_ASKED.search(q):
        alt = None
    return {"kind": top, "subject": subject(q), "alt": alt}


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
    if kind == "manim":
        return ("```manim\nfrom manim import *\n\nclass PaperExplainer(MovingCameraScene):\n    def construct(self):\n"
                "        self.camera.background_color = '#0B101A'\n"
                "        title = Text(" + t + ", font_size=34, color='#F4EFE6').to_edge(UP)\n"
                "        eq = MathTex(r'k(T_e) = \\int_0^\\infty \\sigma(\\varepsilon) v(\\varepsilon) f(\\varepsilon; T_e)\\,d\\varepsilon')\n"
                "        self.play(Write(title), Write(eq))\n        self.wait(1.5)\n```")
    return ""


WHAT = {"chart": "a chart", "diagram": "a diagram", "page": "an interactive page", "slides": "slides",
        "python": "Python code they can run", "manim": "a Manim animation video"}
BLOCK = {"chart": "chart", "diagram": "diagram", "page": "page", "slides": "slides", "python": "python", "manim": "manim"}
AVOID = {
    "chart": "Not a table, not Python, not a mermaid chart: the app draws the ```chart block and designs it.",
    "diagram": "Not a mermaid sequence diagram, not a bullet list. First decide what is being shown. A physical "
               "system (an experiment or its apparatus, an instrument, a device, a geometry, a beam path, energy "
               "levels) is drawn as it is built, in one ```svg block: its parts shaped and placed as they are, never "
               "named boxes. Only an abstract structure (a workflow, an algorithm, a decision) is a ```diagram block.",
    "page": "Not a description of a page: the ```page block itself (a JSON page spec, or one complete HTML document).",
    "slides": "Not a list of slides in prose: the ```slides block (the app fills the user's PowerPoint template).",
    "python": "Self-contained, quick, numpy/pandas/scipy/matplotlib only; it runs in the app.",
    "manim": "Choose the best video engine for the request (NEVER a prose storyboard): "
             "(A) For physical/particle/material/3D/wave/fluid simulations (e.g. atom trajectories, collision cascades, "
             "sputtering, plasma motion), write a cinematic HTML5 Canvas 2D / WebGL ```page animation with Play/Pause, "
             "Replay, Speed/Slow-Mo, timeline scrubber, real physics dynamics, glowing trails, and crisp HUD labels "
             "(the user can export it straight to .mp4/.webm with the card's Record video button). "
             "(B) When the user asks for Manim or a 3Blue1Brown-style mathematical derivation/plot video, write a "
             "complete, runnable ```manim Python Scene script (rendered locally to .mp4).",
}


# ---------------------------------------------------------------- the user's own choice (the composer's Make picker)
# Names the page may send for a format, including the composer's slash commands ("/page", "/py").
# Figure in the Make menu (/figure): a drawing of the thing itself. It is made on the diagram's path, whose brief
# already tells a drawing from boxes and arrows, and is told it is a figure (forced() below, hint()).
FIGURE_MAKES = frozenset({"figure", "drawing", "illustration", "svg"})
MAKE_ALIASES = {"chart": "chart", "plot": "chart", "graph": "chart", "diagram": "diagram", "flowchart": "diagram",
                "flow": "diagram", "figure": "diagram", "drawing": "diagram", "illustration": "diagram",
                "svg": "diagram", "page": "page", "interactive": "page", "explainer": "page", "slides": "slides",
                "deck": "slides", "slide": "slides", "python": "python", "py": "python", "code": "python",
                "manim": "manim", "video": "manim", "animation": "manim"}


def make_kind(make: str | None) -> str:
    """The format the user picked ("" for none or an unknown name: a normal answer)."""
    return MAKE_ALIASES.get(str(make or "").strip().lower().lstrip("/"), "")


# Asking outright for a slide counts as picking Slides: "make this chart into a slide", "turn the results into slides",
# "make me a slide of the table", "a slide showing the yields", "/slides". A deck mentioned in passing ("for my talk",
# "I'm giving a presentation on X") is not: that is context, and the answer stays ordinary (SLIDES_NOT_PICKED).
_SLIDE_WORD = r"(?:a |an |one |its own |a single |some |two |three |a few |several |\d+ )?(?:slides?|(?:slide )?deck|powerpoint(?: slides?| deck)?|ppt(?: slides?)?|pptx)"
SLIDES_ASKED = re.compile(
    r"^\s*/slides?\b"
    r"|\b(?:make|turn|put|convert|build|change|transform|move|reformat|format|lay)\b[^.?!\n]{0,80}?\b(?:into|onto|on|to|as|in)\s+" + _SLIDE_WORD + r"\b"
    r"|\b(?:make|build|create|draft|give|prepare|write|do|need|want)\s+(?:me\s+|us\s+)?" + _SLIDE_WORD + r"\s+(?:of|from|about|on|for|with|showing|that shows|summari[sz]ing|out of)\b"
    r"|^\s*(?:(?:can|could|would) you\s+|please\s+)?(?:a|one|another)\s+slides?\s+(?:of|with|showing|for|about|on)\b"
    r"|\b(?:make|turn)\s+(?:this|that|these|those|it|them|the|your|my|both)\b[^.?!\n]{0,60}?\s(?:a|an|one|its own|a single|their own)\s+(?:slides?|(?:slide )?deck)\b"
    r"|\bslide-?ify\b", re.I)
# "this chart", "that table", "your last answer", "the results above": earlier content, to be reused, not re-derived
REFERS_BACK = re.compile(r"\b(this|that|these|those|it|them|both|above|earlier|previous|last|your (?:answer|summary|explanation|"
                         r"chart|table|figure|diagram|plot|results?|points?)|the (?:chart|table|figure|diagram|plot|graph|results?|"
                         r"summary|answer|explanation|points?|findings?|comparison|list))\b", re.I)
SLIDES_REUSE = ("\n\n(Note from the app: the user wants content from earlier in this conversation made into slides. Reuse it "
                "as it is, do not re-derive it: copy the ```chart, ```diagram or other figure blocks it refers to unchanged "
                "into your answer before the ```slides block and refer to them by number; put tables in a table slide "
                "with the same rows.)")


def slides_asked(question: str) -> bool:
    """The question asks outright for a slide or slides (it then counts as picking Slides in the Make menu)."""
    q = " ".join(str(question or "").split())
    return bool(q) and len(q) <= 600 and bool(SLIDES_ASKED.search(q))


# Asking outright, in words, for a format counts as picking it in the Make menu: "make a chart of the yields", "draw a
# diagram of the pipeline", "build me an interactive explainer", "make slides for my talk", "write a Python script to
# fit this". Talking about one does not ("the chart in Fig. 2 is wrong", "I'm giving a presentation on X", "how do I
# make a chart in matplotlib?", "no slides"). The patterns are static/asked.json, read by the chat too
# (static/makepicker.js asked()), so both make the same choice.
_ASKED: dict | None = None


def _asked_rules() -> dict:
    global _ASKED
    if _ASKED is None:
        from . import paths as _paths
        doc = json.loads((_paths.static_dir() / "asked.json").read_text(encoding="utf-8"))
        _ASKED = {"order": doc["order"], "max": int(doc["max"]), "start": re.compile(doc["question_start"]),
                  "ok": re.compile(doc["question_ok"]), "neg": {k: re.compile(v) for k, v in doc["neg"].items()},
                  "kinds": {k: [re.compile(p) for p in v] for k, v in doc["kinds"].items()}}
    return _ASKED


def asked(question: str) -> str:
    """The format the question asks for outright ("" when it asks for none)."""
    raw = str(question or "")
    if not raw.strip():
        return ""
    try:
        r = _asked_rules()
    except Exception as e:  # the answer is ordinary without the list
        print(f"[research_brain] asked.json: {applog.why(e)}")
        return ""
    if len(" ".join(raw.split())) > r["max"]:
        return ""
    best = None
    for n, sent in enumerate(re.split(r"(?<=[.!?;:])\s+|\n+", raw)):
        s = " ".join(sent.split()).lower()
        if not s or (r["start"].search(s) and not r["ok"].search(s)):
            continue
        for o, kind in enumerate(r["order"]):
            if r["neg"][kind].search(s):
                continue
            for pat in r["kinds"][kind]:
                m = pat.search(s)
                if m and (best is None or (n, m.start(), o) < best[:3]):
                    best = (n, m.start(), o, kind)
    return best[3] if best else ""


def page_asked(question: str) -> bool:
    """The question asks outright for an interactive page."""
    return asked(question) == "page"


SLIDES_NOT_PICKED = ("\n\n(Note from the app: the user did not pick Slides in the Make menu, so do not write a ```slides "
                     "block or a slide-by-slide outline. Answer the question normally, then end with one short line: "
                     "they can choose Make, then Slides (or start the question with /slides) to have a deck built.)")


def forced(question: str, make: str | None) -> dict | None:
    """What detect() would return when the user picked the format themselves: their choice wins over the guess
    (no second format offered), whatever the question says."""
    kind = make_kind(make)
    if not kind:
        return None
    q = " ".join(str(question or "").split())
    out = {"kind": kind, "subject": subject(q) if q else "Figure", "alt": None, "chosen": True}
    if str(make or "").strip().lower().lstrip("/") in FIGURE_MAKES:
        out["figure"] = True
    return out


# Physical / scientific schematics that need free-form geometry (```svg) rather than a box-and-arrow graph (```diagram)
SCHEMATIC_WORDS = re.compile(
    r"\b(apparatus|experimental setup|beam ?line|electron gun|faraday cup|analyzer|analyser|spectrometer|"
    r"interferometer|optical setup|ray diagram|lenses?|mirrors?|prisms?|laser|chamber|cavity|coil|solenoid|"
    r"thruster|nozzle|electrode|cathode|anode|bohr|orbitals?|orbits?|nucleus|nuclei|photon|excitation|"
    r"de-?excitation|energy[- ]level|band structure|feynman|crystal|lattice|unit cell|cross[- ]section|"
    r"free[- ]body|circuit|schematic|multi[- ]panel|scattering|diffraction|refraction|sheath profile)\b", re.I)


def is_schematic(question: str) -> bool:
    """True when the request describes a physical, geometric or multi-panel scientific schematic best drawn as ```svg."""
    return bool(SCHEMATIC_WORDS.search(str(question or "")))


ANIMATED_EXPLAINER_WORDS = re.compile(
    r"\b(animated\s+(?:explainer|walk-?through|visual(?:i[sz]ation)?|demo|guide|summary|overview|paper|story|figure)|"
    r"animate\s+(?:how|the|this|that|what)|step-by-step\s+animation|animation\s+(?:of|explaining|showing))\b", re.I)


def is_animated_explainer(question: str) -> bool:
    """True when the request asks for a staged animated explainer of a paper or mechanism."""
    return bool(ANIMATED_EXPLAINER_WORDS.search(str(question or "")))


def hint(question: str, tier: str = "rich", found: dict | None = None) -> str:
    """The hint that goes after the question for this turn ("" when the question asks for nothing in particular)."""
    d = found if found is not None else detect(question)
    if not d:
        return ""
    kind, alt = d["kind"], d.get("alt")
    tier = str((getattr(tier, "per", None) or {}).get(BLOCK.get(kind, kind)) or tier)  # a checked model: per format
    if kind == "page" and not alt and tier != "lite" and is_animated_explainer(question):
        return ("\n\n(The user wants an animated explainer as a ```page block. Build one complete HTML document using "
                "the page kit's <rb-stages></rb-stages> and rb.stages({stages: [{title, text, eq, duration}], "
                "draw(s, p), autoplay: true}) driving a crisp animated <canvas> (rb.canvas) or SVG of the paper's actual "
                "mechanism, equations and numbers, with 4 to 6 named stages, synchronized narration/equations and 2 to 3 "
                "interactive sliders.)")
    # asked for by name ("a really intricate figure", "advanced figures", "artistic"), or Expressive style in force
    q_str = str(question or "")
    active_look = ""
    if tier != "lite":
        try:
            from . import looks
            active_look = looks.in_force()
        except Exception:
            active_look = ""
    want_artistic = tier != "lite" and (active_look == "expressive" or bool(ARTISTIC_WORDS.search(q_str)))
    want_rich = tier != "lite" and (bool(DETAIL_WORDS.search(q_str)) or active_look == "expressive")
    fig_turn = (kind in ("diagram", "slides") or alt == "diagram"
                or (kind == "chart" and (FIGURE_ASKED.search(q_str) or want_artistic)))
    rich = ""
    if fig_turn and (want_rich or want_artistic):
        from . import formats
        if want_rich:
            rich += " " + formats.FIGURE_INTRICATE
        if want_artistic:
            rich += " " + formats.FIGURE_ARTISTIC
    if kind == "diagram" and not alt and tier != "lite" and is_schematic(question):
        from . import formats
        lead = ("The user chose a figure for this answer in the app." if d.get("figure") else
                "The user chose a diagram/schematic for this answer in the app." if d.get("chosen") else "The user wants a scientific schematic.")
        return (f"\n\n({lead} For physical apparatus, geometry, optics, orbits or multi-panel scientific figures, "
                "answer with one clean ```svg block (valid XML with xmlns, explicit viewBox, explicit background, pure "
                "SVG <text>/<tspan> math labels and clear spacing), plus a short caption; use ```diagram only if it "
                f"is purely a box-and-arrow workflow. {formats.SVG_CRAFT}{rich})")
    if alt:  # two formats fit about equally: name both, the model picks the one that serves the request
        if tier != "lite":
            if "diagram" in (kind, alt):
                from . import formats
                return (f"\n\n(The user wants a figure ({WHAT[kind]} or {WHAT[alt]}): answer with one ```svg, "
                        f"```{BLOCK[kind]} or ```{BLOCK[alt]} block, whichever serves the request best, plus a short "
                        f"caption. For a physical or conceptual illustration, use ```svg: {formats.SVG_CRAFT}{rich})")
            return (f"\n\n(The user wants {WHAT[kind]} or {WHAT[alt]}, whichever serves the request better: answer "
                    f"with one ```{BLOCK[kind]} or ```{BLOCK[alt]} block, plus a short caption.{rich})")
        return (f"\n\nFORMAT FOR THIS ANSWER: the user wants {WHAT[kind]} or {WHAT[alt]}. Choose the one that fits "
                f"the request and write exactly one block of it, with one sentence before it. If {WHAT[kind]}: "
                f"{AVOID[kind]} Template:\n{_template(kind, d['subject'])}\nIf {WHAT[alt]}: {AVOID[alt]} "
                f"Template:\n{_template(alt, d['subject'])}")
    if kind == "diagram" and tier != "lite":  # a drawing of the thing, or boxes and arrows: the model can tell which
        lead = ("The user chose a figure for this answer in the app: a drawing of the thing itself in one ```svg "
                "block (a ```chart block instead only if what they ask for is a plot of numbers)" if d.get("figure") else
                "The user chose a diagram for this answer in the app" if d.get("chosen") else
                "The user is not happy with the figure in your last answer and says what they want instead: draw it "
                "again, as a new figure and not as an explanation in words" if d.get("again") else
                "The user wants a figure" if FIGURE_ASKED.search(q_str) else "The user wants a diagram")
        from . import formats
        return (f"\n\n({lead}. Answer with one figure and a short caption; no other format. {AVOID[kind]} "
                f"For a drawing: {formats.SVG_CRAFT}{rich})")
    if kind == "slides" and tier != "lite":  # the figures the slides show are made as carefully as the slides
        from . import formats
        lead = (f"The user chose {WHAT[kind]} for this answer in the app" if d.get("chosen") else f"The user wants {WHAT[kind]}")
        return (f"\n\n({lead}: answer with a ```slides block, and before it the figures its figure slides show. "
                f"{AVOID[kind]} {formats.SLIDE_FIGURES}{rich})")
    if d.get("chosen"):  # picked in the app: stated as an instruction, not a guess
        if tier != "lite":
            extra_svg = (f" If an advanced multi-panel scientific illustration or annotated schematic+plot serves the "
                         f"request better than a standard chart, use a ```svg block instead.{rich}") if (kind == "chart" and rich) else ""
            return (f"\n\n(The user chose {WHAT[kind]} for this answer in the app. Answer with one ```{BLOCK[kind]} "
                    f"block, plus a short caption; no other format. {AVOID[kind]}{extra_svg})")
        return (f"\n\nFORMAT FOR THIS ANSWER (the user chose it): {WHAT[kind]}. Write exactly one ```{BLOCK[kind]} "
                f"block, with one sentence before it, and nothing in any other format. {AVOID[kind]} Fill this "
                f"template with the real content (more rows, nodes or slides as needed):\n{_template(kind, d['subject'])}")
    if tier != "lite":
        extra_svg = (f" If an advanced multi-panel scientific illustration or annotated schematic+plot serves the "
                     f"request better than a standard chart, use a ```svg block instead.{rich}") if (kind == "chart" and rich) else ""
        return (f"\n\n(The user wants {WHAT[kind]}: answer with a ```{BLOCK[kind]} block, plus a short caption. "
                f"{AVOID[kind]}{extra_svg})")
    return (f"\n\nFORMAT FOR THIS ANSWER: the user wants {WHAT[kind]}. Write exactly one ```{BLOCK[kind]} block, with "
            f"one sentence before it. {AVOID[kind]} Fill this template with the real content (more rows, nodes or "
            f"slides as needed):\n{_template(kind, d['subject'])}")


def style(question: str) -> dict | None:
    """{"look", "scope"} when the question only asks for a different look for what was made ("make it look more
    professional", "paper style from now on"): the page restyles it, no AI (app/looks.py request)."""
    from . import looks
    return looks.request(question)


# ---------------------------------------------------------------- rules on demand
# The figure, chart, diagram, page and slide rules (app/formats.py, server CHAT_EXTRAS) are about 13 thousand
# characters, sent with every question: most of the instructions for a plain question were about drawing. They go
# only with a turn that makes something: the Make picker, a request in words ("draw", "chart", "table", "slides"),
# or a follow-up on a figure the last answer drew ("the horizontal version of the diagram").
# Words that name a made thing. Not "make", "build" or "figure" alone: "make it faster", "figure out the K matrix"
# and "build a CRM" are questions, and a request to make a figure names the figure too.
MAKING = re.compile(r"\b(draw(?:n|ing)?|redraw|charts?|plot(?:ted|s)?|graphs?|diagrams?|flow ?charts?|"
                    r"figures?(?! out\b)|tables?|tabulate|slides?|deck|svg|mermaid|visuali[sz](?:e|ation)|"
                    r"illustrat(?:e|ion)|sketch|schematic|infographic|interactive page|simulation)\b", re.I)
FIGURE_BLOCK = re.compile(r"```[ \t]*(chart|diagram|mermaid|svg|slides|page|python|vega(?:-lite)?)\b", re.I)


def wants_formats(question: str, make: str | None = None, history: list[dict] | None = None) -> bool:
    """True when this turn makes something, so the chat gets the rules for drawing and making it."""
    if make_kind(make) or slides_asked(question or ""):
        return True
    q = " ".join(str(question or "").split())
    if NEG.search(q) and not MAKING.search(NEG.sub(" ", q)):
        return False  # "no diagram, just explain"
    if MAKING.search(q) or detect(q):
        return True
    if figure_again(q, history):
        return True
    last = next((h for h in reversed(history or []) if isinstance(h, dict) and h.get("role") == "assistant"), None)
    return bool(last and FIGURE_BLOCK.search(str(last.get("content") or "")) and REFERS_BACK.search(q))


# ---------------------------------------------------------------- how much to read before making something
# Something you ask the AI to make (a chart, a diagram, a page, slides, code) used to be one call with the chat's
# usual material, whatever the mode bar said: a deck on "all my papers about X" was built from 12 passages. Now each
# make gets the level that fits the request, read from its words (no AI call):
#   quick     the chat's usual material, one call (as before)
#   reading   the same one call with more of the library: more passages, and the papers or notes it draws on most
#             sent whole (app/makelevel.py)
#   research  first the Research loop gathers notes from the library (searches, pages read, capped in time), then
#             the call as in reading, with those notes
# The first rule that fits wins. Deep research is never started here: it stays an offer. Only the material and a
# gathering stage change: every call keeps its model and effort.
LEVELS = ("quick", "reading", "research")
QUICK_WORDS = re.compile(r"\b(quick(?:ly)?|rough(?:ly)?|simple|just an?|short)\b", re.I)
SPAN_WORDS = re.compile(r"\b((?:all|every|each) (?:of )?(?:my|our|the) \w+|all my|across (?:my|our|the)|"
                        r"compar(?:e|es|ing|ison)|review|survey|literature|state of the art|everything (?:on|about|in)|"
                        r"in[- ]depth|thorough(?:ly)?|detailed)\b", re.I)
OWN_WORK = re.compile(r"\b(?:my|our) (?:own )?(?:project|notes?|report|thesis|results?|data|experiments?|work|draft)\b",
                      re.I)
NAMES_PAPER = re.compile(r"\b(?:the|this|that|their|his|her) (?:[\w-]+ ){0,4}(?:paper|article|preprint|study)\b|"
                         r"\bet al\b|\[\[[^\]\n]{1,300}\]\]|\b(?:the|this|that|my|our) (?:[\w-]+ ){0,3}region\b", re.I)
TABLE_LINE = re.compile(r"^[ \t]*\|.*\|[ \t]*\n[ \t]*\|[ \t:|-]+\|[ \t]*$", re.M)
RESEARCH_MODES = ("research", "novelty", "deep")
DEFAULT_READING = ("page", "slides")  # a page or a deck is built from the library by default; the rest quick

# the one line above an answer that read more (none for quick)
LEVEL_LINE = {
    "reading": "Read more of your library first: {why}.",
    "research": "Researched your library first: {why}.",
}
WHY = {
    "mode": "Research is on in the mode bar",
    "novelty": "Novelty is on in the mode bar, so it researched your library and built this, with no novelty check",
    "deep": "Deep research is on in the mode bar, so it researched your library and built this, with no deep research run",
    "span": "the request spans your library",
    "default": "{what} is built from your library",
    "named": "the request names a paper, a region or your own work",
    "light": "AI usage is set to light, so it read more passages instead of researching",
    "scope": "{what} is built from what this chat is about",
    "web": "web search is on, so it read more of your library instead of researching it",
}


def _last_answer(history) -> str:
    last = next((h for h in reversed(history or []) if isinstance(h, dict) and h.get("role") == "assistant"), None)
    return str((last or {}).get("content") or "")


def make_choice(question: str, kind: str, scope: str = "library", history=None, mode: str = "", tier: str = "rich",
                usage_level: str = "balanced", voice: bool = False, images: int = 0, named=None) -> tuple[str, str]:
    """(level, rule) for a make of `kind` ("" when nothing is made: always quick). scope is "general" (General,
    nothing attached), "attached" (General with something attached), "library", "region" or "paper". mode is the
    mode bar ("quick", "research", "novelty", "deep"; Quick means: choose for the request). named: a callable
    saying whether the request names a paper of the library, asked only when the words alone don't settle it."""
    q = " ".join(str(question or "").split())
    kind = make_kind(kind)
    mode = str(mode or "").strip().lower()
    if not kind:
        return "quick", "none"
    # 1. quick
    if voice:
        return "quick", "voice"
    if images:
        return "quick", "images"
    if tier != "rich":  # a small model on this computer: a short brief, the usual material
        return "quick", "small model"
    if scope == "general":
        return "quick", "general"
    last = _last_answer(history)
    if REFERS_BACK.search(q) and (FIGURE_BLOCK.search(last) or TABLE_LINE.search(last)):
        return "quick", "reuses"  # "turn this chart into a slide", "make it blue", "add a slider"
    if _numbers(q) >= 4:
        return "quick", "data"  # the data is in the question
    if QUICK_WORDS.search(q):
        return "quick", "asked quick"
    # 2. research
    wide = scope in ("library", "region")
    why = ""
    if mode in RESEARCH_MODES:
        why = "mode" if mode == "research" else mode
    elif wide and SPAN_WORDS.search(q):
        why = "span"
    if why:
        if usage_level == "light":
            return "reading", "light"
        if wide:
            return "research", why
        return "reading", "scope"  # a paper chat, or General with something attached: what it is about, whole
    # 3. reading
    if kind in DEFAULT_READING:
        return "reading", "default"
    if scope == "paper" or OWN_WORK.search(q) or NAMES_PAPER.search(q):
        return "reading", "named"
    if named is not None:
        try:
            if named():
                return "reading", "named"
        except Exception:  # noqa: BLE001  (a guess is never worth a failed answer)
            pass
    # 4. otherwise quick
    return "quick", "default"


def make_level(question: str, kind: str, scope: str = "library", history=None, mode: str = "", tier: str = "rich",
               usage_level: str = "balanced", **kw) -> str:
    """quick, reading or research for a make (see make_choice)."""
    return make_choice(question, kind, scope, history, mode, tier, usage_level, **kw)[0]


def level_line(level: str, rule: str, kind: str) -> str:
    """The line above an answer that read more ("" for quick)."""
    if level not in LEVEL_LINE:
        return ""
    what = WHAT.get(make_kind(kind), "it")
    return LEVEL_LINE[level].format(why=WHY.get(rule, rule).format(what=what[:1].upper() + what[1:]))
