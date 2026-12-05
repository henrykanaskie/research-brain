"""Talk skeletons: what a talk of a given kind and length holds, and the check of a deck against it.

A skeleton says how many content slides the time allows (its budget: about a slide a minute, fewer for a lightning
talk), which beats the talk must have and in which order, and what does not belong in it. The user picks one for a
deck in the slide editor (static/slides.js; it is kept in the outline as "skeleton"), the AI may name one, and the
wording of the request offers one ("a 12 minute talk": offer()).

  enforce(planned, outline)   in app/slides_design.py plan(): slides marked as backup (and everything after a backup
                              divider) leave the talk, a deck over its budget has its weakest slides moved to backup
                              (never one that carries a beat, never one the user pinned with "backup": false), and
                              the backup section is put after the closing slide, its slides numbered B1, B2, ...
  review(planned, outline)    the deck's reasons on its first slide's score (app/slides_lint.py note): a missing
                              beat, a budget that is still blown, a key result that reads as a topic.
  report(planned, outline)    what the editor shows: the skeleton, the budget used, each beat as met or missing.

A beat is found on a slide in three ways, in this order: the slide says so ("beat": "limits"), its title (or the
title of the section it is in) reads like it, or its content does (a claim for a title with a figure, a number or a
table on the slide is a result with its evidence).
"""
from __future__ import annotations

import re

# slides that are the deck's structure, not its content: they do not count against the budget
STRUCTURE = ("title", "section", "closing", "agenda", "references", "backup")
EVIDENCE = ("figure", "image", "stat", "table", "matrix", "timeline")


def _rx(p: str):
    return re.compile(p, re.I)


# id, name, what the title of such a slide reads like
_QUESTION = _rx(r"\b(question|why|motivation|problem|background|challenge|goal|aims?|objective|hypothes\w+|matters?|need(ed)?|gap|open issue)\b|\?\s*$")
_METHOD = _rx(r"\b(methods?|approach|what we did|how we|experiment\w*|set-?up|procedure|protocol|model(l?ing)?|measure\w*|"
              r"apparatus|test (stand|plan|matrix|campaign)|we (built|tested|measured|ran)|study design|data (set|collection)|dataset)\b")
_RESULT = _rx(r"\b(results?|findings?|key result|main result|outcomes?|what we found|performance|we (find|found|show|showed))\b")
_MEANING = _rx(r"\b(what (it|this) (means|changes|enables|buys)|mean(s|ing)|implications?|impact|so what|significance|"
               r"interpretation|discussion|consequences?|enables?|applications?|why it matters)\b")
_LIMITS = _rx(r"\b(limits?|limitations?|caveats?|threats? to validity|weakness(es)?|open questions?|not yet|what we (do not|don't) know|"
              r"uncertaint\w+|assumptions?|does not (show|cover|hold))\b")
_TAKEAWAY = _rx(r"\b(take-?\s?aways?|take home|conclusions?|summary|in short|bottom line|key (points?|messages?)|to remember|"
                r"in one sentence|recap)\b")
_STATUS = _rx(r"\b(status|progress|against (the )?plan|plan (vs|versus)|on track|where we (are|stand)|since (the )?last|"
              r"accomplishments?|completed|overview)\b")
_REVIEW_RESULT = _rx(r"\b(results?|findings?|achievements?|accomplish\w+|deliver(ed|ables?)|outcomes?|performance|demonstrated|"
                     r"technical progress|highlights?)\b")
_RISKS = _rx(r"\b(risks?|issues?|concerns?|blockers?|problems?|challenges?|mitigations?|watch ?list)\b")
_SCHEDULE = _rx(r"\b(schedule|timeline|budget|costs?|spend(ing)?|funding|milestones?|burn( rate)?|resources?|staffing|roadmap)\b")
_ASKS = _rx(r"\b(asks?|requests?|decisions?( needed)?|next steps?|needs?|support needed|help needed|actions?|going forward|"
            r"recommendations?|way forward|path forward)\b")
_ASK = _rx(r"\b(ask|try it|join|come (to|and)|talk to (me|us)|contact|find (me|us)|next steps?|call to action|help|collaborat\w+|"
           r"looking for|get involved|what you can do|use it|sign up|read the paper)\b")
_EVIDENCE_WORDS = _rx(r"\b(evidence|results?|data|measured|shows?|proof|demonstrat\w+)\b")

SKELETONS: dict[str, dict] = {
    "conference-12": {
        "name": "12-minute conference talk", "short": "Conference talk", "a": "a 12-minute conference talk", "minutes": 12, "budget": (9, 12),
        "beats": (
            ("question", "The question and why it matters"),
            ("method", "What was done"),
            ("result", "The key result, as a claim with its evidence"),
            ("meaning", "What it means"),
            ("limits", "Limits"),
            ("takeaway", "The takeaway"),
        ),
        "avoid": ("An outline slide: twelve minutes need none",
                  "A review of the literature, derivations and full tables: they go in backup",
                  "More than one slide of references"),
        "no_agenda": True,
    },
    "program-review": {
        "name": "Program review", "short": "Program review", "a": "a program review", "minutes": 20, "budget": (8, 14),
        "beats": (
            ("status", "Status against plan"),
            ("results", "Results"),
            ("risks", "Risks and issues"),
            ("schedule", "Schedule and budget"),
            ("asks", "Asks and next steps"),
        ),
        "avoid": ("Background the reviewers already know",
                  "How the work was done, in detail: it goes in backup",
                  "A result without its status against the plan"),
    },
    "lightning": {
        "name": "Lightning talk (5 minutes)", "short": "Lightning talk", "a": "a lightning talk", "minutes": 5, "budget": (3, 5),
        "beats": (
            ("claim", "One claim"),
            ("evidence", "One piece of evidence"),
            ("ask", "One ask"),
        ),
        "avoid": ("An outline, section slides or references", "How it was done, in detail", "A second idea"),
        "no_agenda": True,
    },
}
ORDER = tuple(SKELETONS)
NONE = "none"  # said on purpose: no skeleton, and none is offered again

# what a slide that does not belong in such a talk is called
_AVOID = {
    "conference-12": _rx(r"\b(related work|literature( review)?|prior work|state of the art|derivations?|proofs?|appendix|"
                         r"acknowledge?ments?|full (table|results)|details?|outline|agenda)\b"),
    "program-review": _rx(r"\b(background|introduction|motivation|literature|related work|derivations?|method(s|ology)? in detail|theory)\b"),
    "lightning": _rx(r"\b(outline|agenda|background|related work|literature|methods?|approach|derivations?|details?|references|"
                     r"acknowledge?ments?)\b"),
}

# what an outline may call a skeleton
_NAMES = (
    ("lightning", r"lightning|flash talk|five[\s-]*minutes?|\b[3-7][\s-]*min(ute)?s?\b|elevator pitch|pecha ?kucha|3mt|three minute thesis"),
    ("program-review", r"program(me)?[\s-]*review|project review|quarterly review|status review|\bPMR\b|sponsor review|"
                       r"milestone review|progress review|review meeting|program status"),
    ("conference-12", r"conference|contributed talk|symposium talk|twelve[\s-]*minutes?|fifteen[\s-]*minutes?|ten[\s-]*minutes?|"
                      r"\b1[0-5][\s-]*min(ute)?s?\b"),
)
# what a slide may call its beat, by the beat it is
_BEAT_NAMES = {
    "question": "question why motivation problem importance context",
    "method": "method methods approach what-was-done done how",
    "result": "result results key-result finding findings evidence",
    "meaning": "meaning means implications implication so-what significance discussion",
    "limits": "limits limit limitations limitation caveats caveat",
    "takeaway": "takeaway takeaways take-away conclusion conclusions summary",
    "status": "status status-against-plan progress plan",
    "results": "results result findings achievements",
    "risks": "risks risk issues issue risks-and-issues",
    "schedule": "schedule budget schedule-and-budget cost timeline milestones",
    "asks": "asks ask next-steps next requests decisions",
    "claim": "claim result takeaway",
    "evidence": "evidence result results data",
    "ask": "ask asks next-steps call-to-action",
}


def get(sid) -> dict | None:
    return SKELETONS.get(str(sid or ""))


def named(raw) -> str:
    """The skeleton an outline names ("conference-12", "a 12 minute talk", "lightning"), "none" when it says there is
    none, '' when it says nothing that is one."""
    t = str(raw or "").strip().lower()
    if not t:
        return ""
    if t in SKELETONS:
        return t
    if t in ("none", "no", "off", "free", "false"):
        return NONE
    for sid, pat in _NAMES:
        if re.search(pat, t, re.I):
            return sid
    return ""


def offer(text: str) -> str:
    """The skeleton the wording of a request suggests ("a 12 minute talk for the conference", "slides for the
    program review", "a lightning talk"), '' when it suggests none."""
    t = str(text or "")
    if re.search(r"lightning talk|flash talk|elevator pitch|three minute thesis|\b3mt\b|\b[3-7][\s-]*min(ute)?s?\b[^.?!]{0,40}\b(talk|pitch|presentation|slides|deck)|"
                 r"\b(talk|pitch|presentation|slides|deck)\b[^.?!]{0,40}\b[3-7][\s-]*min(ute)?s?\b|\bfive[\s-]*minutes?\b", t, re.I):
        return "lightning"
    if re.search(_NAMES[1][1], t, re.I):
        return "program-review"
    if re.search(r"\b(1[0-5]|ten|twelve|fifteen)[\s-]*min(ute)?s?\b|conference talk|contributed talk|symposium talk", t, re.I):
        return "conference-12"
    return ""


def beat_named(raw) -> str:
    """A slide's own word for its beat, tidied ("Key result" -> "key-result"), '' when it says none."""
    return re.sub(r"[^a-z0-9]+", "-", str(raw or "").strip().lower()).strip("-")[:40]


def choices() -> list[dict]:
    """Every skeleton, for the editor's menu."""
    return [{"id": sid, "name": sk["name"], "short": sk["short"], "a": sk["a"], "minutes": sk["minutes"], "budget": list(sk["budget"]),
             "beats": [{"id": b, "name": n} for b, n in sk["beats"]], "avoid": list(sk["avoid"])} for sid, sk in SKELETONS.items()]


# ---------------------------------------------------------------- beats
def _is_claim(text) -> bool:
    from .slides_design import is_claim
    return is_claim(text)


def _has_evidence(p: dict) -> bool:
    k = p.get("layout")
    if k in ("figure", "image"):
        return bool(p.get("figure") or p.get("figure_ref"))
    return k in EVIDENCE


def _says(p: dict, beat: str) -> bool:
    b = p.get("beat")
    return bool(b) and (b == beat or b in _BEAT_NAMES.get(beat, "").split())


def _meets(p: dict, beat: str, section: str) -> bool:
    """Whether a planned slide carries a beat (see the module docstring)."""
    k = p.get("layout")
    if _says(p, beat):
        return True
    if p.get("beat"):  # it says it is another beat: it is not found by its title as this one
        return False
    title = str(p.get("title") or "")
    both = title + " \n " + (section if k not in STRUCTURE else "")
    if k == "closing":
        if beat == "takeaway":
            return bool(_TAKEAWAY.search(title)) or (_is_claim(title) and not title.rstrip().endswith("?"))
        if beat in ("ask", "asks"):
            return bool((_ASK if beat == "ask" else _ASKS).search(title + " " + str(p.get("subtitle") or "")))
        return False
    if k in STRUCTURE:
        return False
    if beat == "question":
        return bool(_QUESTION.search(both))
    if beat == "method":
        return bool(_METHOD.search(both)) or k == "process"
    if beat == "result":
        return bool(_RESULT.search(both)) or (_is_claim(title) and _has_evidence(p))
    if beat == "meaning":
        return bool(_MEANING.search(both))
    if beat == "limits":
        return bool(_LIMITS.search(both))
    if beat == "takeaway":
        return bool(_TAKEAWAY.search(title)) or p.get("auto") == "takeaways"
    if beat == "status":
        return bool(_STATUS.search(both))
    if beat == "results":
        return bool(_REVIEW_RESULT.search(both)) or (_is_claim(title) and _has_evidence(p))
    if beat == "risks":
        return bool(_RISKS.search(both))
    if beat == "schedule":
        return bool(_SCHEDULE.search(both)) or k == "timeline"
    if beat == "asks":
        return bool(_ASKS.search(both))
    if beat == "claim":
        return _is_claim(title) or k in ("statement", "stat")
    if beat == "evidence":
        return _has_evidence(p) or bool(_EVIDENCE_WORDS.search(title))
    if beat == "ask":
        return bool(_ASK.search(both))
    return False


def _main(planned: list[dict]) -> list[int]:
    """The places in planned of the talk itself (not its backup)."""
    return [i for i, p in enumerate(planned) if not p.get("backup") and p.get("layout") != "backup"]


def is_content(p: dict) -> bool:
    return p.get("layout") not in STRUCTURE and not p.get("backup")


def used(planned: list[dict]) -> int:
    """How many slides count against the budget: the talk's content slides."""
    return sum(1 for p in planned if is_content(p))


def beats(planned: list[dict], sk: dict) -> list[dict]:
    """Each beat of a skeleton with the slide that carries it: [{"id", "name", "met", "slide" (its place in planned,
    None when missing), "late" (it comes before the beat ahead of it)}]. A beat is looked for after the one before
    it first, so a talk in the right order is read in that order."""
    secs, sec = {}, ""
    for i, p in enumerate(planned):
        if p.get("layout") == "section":
            sec = str(p.get("title") or "")
        secs[i] = sec
    main = [i for i in _main(planned) if planned[i].get("layout") != "title"]
    out, at = [], -1
    for bid, name in sk["beats"]:
        hits = [i for i in main if _meets(planned[i], bid, secs[i])]
        said = [i for i in hits if _says(planned[i], bid)]
        pool = said or hits
        # a later slide than the beat before, a slide of its own when there is one
        nxt = next((i for i in pool if i > at), None)
        if nxt is None:
            nxt = next((i for i in pool if i == at), None)
        late = False
        if nxt is None and pool:
            nxt, late = pool[0], True
        out.append({"id": bid, "name": name, "met": nxt is not None, "slide": nxt, "late": late})
        if nxt is not None and not late:
            at = nxt
    return out


def _stray(p: dict, sid: str) -> bool:
    """A slide of a kind the skeleton says does not belong in the talk."""
    if p.get("beat") or not is_content(p):
        return False
    pat = _AVOID.get(sid)
    return bool(pat and pat.search(str(p.get("title") or "")))


# ---------------------------------------------------------------- the plan
def _weakness(p: dict, i: int, sid: str) -> float:
    """How little a talk loses with this slide in backup: one that does not belong first, then a list continued
    from the slide before, a slide the content check marked down, words without a figure or a number, and of two
    alike the later one."""
    w = 0.0
    if _stray(p, sid):
        w += 40
    if re.search(r"\((continued|cont\.?)\)\s*$", str(p.get("title") or ""), re.I):
        w += 30
    q = p.get("quality") or {}
    w += (100 - float(q.get("score", 100))) / 2
    if p.get("layout") in ("bullets", "two-column", "statement"):
        w += 15
    elif p.get("layout") == "quote":
        w += 10
    return w + i * 0.01


def split(planned: list[dict]) -> tuple[list[dict], list[dict], dict | None]:
    """(the talk, its backup slides, the outline's own backup divider): a slide marked "backup": true is a backup
    slide, and so is every slide after a backup divider (but one marked "backup": false)."""
    out, back, divider, after = [], [], None, False
    for p in planned:
        if p.get("layout") == "backup":
            divider, after = divider or p, True
            continue
        if p.get("backup") is True or (after and p.get("backup") is not False and p.get("layout") not in ("title", "closing")):
            back.append(p)
        else:
            out.append(p)
    return out, back, divider


def enforce(out: list[dict], back: list[dict], divider: dict | None, outline: dict) -> list[dict]:
    """The deck with its backup section (see the module docstring). out is the talk with its title, closing and
    references slides already in place, back and divider are split()'s; slides keep "src"."""
    from . import slides_lint as L
    sid = named(outline.get("skeleton"))
    sk = get(sid)
    if sk:
        hi = sk["budget"][1]
        n = used(out)
        over = n - hi
        if over > 0:
            keep = {b["slide"] for b in beats(out, sk) if b["met"]}
            pool = [i for i, p in enumerate(out) if is_content(p) and i not in keep and p.get("backup") is not False]
            pool.sort(key=lambda i: -_weakness(out[i], i, sid))
            move = sorted(pool[:over])
            for i in move:
                out[i]["moved"] = True
                L.note(out[i], 0, f"Moved to backup by the app: the talk had {n} content slides, and {sk['a']} holds {hi} at most")
            back = [out[i] for i in move] + back
            out = [p for i, p in enumerate(out) if i not in set(move)]
    if not back:
        return out
    if divider is None:
        divider = {"layout": "backup", "title": "Backup", "subtitle": "", "src": None, "auto": "backup", "notes": ""}
    divider = {**divider, "title": divider.get("title") or "Backup"}
    for k, p in enumerate(back):
        p["backup"] = True
        p["backup_no"] = k + 1
    return out + [divider] + back


def review(planned: list[dict], outline: dict) -> None:
    """What the deck lacks as a talk of its kind, on the score of its first slide (and a result that is not a claim,
    or has no evidence, on that slide's)."""
    from . import slides_lint as L
    sid = named(outline.get("skeleton"))
    sk = get(sid)
    if not sk or not planned:
        return
    first = planned[0]
    lo, hi = sk["budget"]
    n = used(planned)
    kind = sk["a"]
    Kind = kind[0].upper() + kind[1:]
    if n > hi:
        L.note(first, 10, f"Over budget: {n} content slides, and {kind} holds {lo} to {hi} (the rest carry a beat or were kept in the talk by you)")
    elif n < lo:
        L.note(first, 0, f"Under budget: {n} content slide{'s' if n != 1 else ''}, and {kind} has room for {lo} to {hi}")
    found = beats(planned, sk)
    missing = [b["name"] for b in found if not b["met"]]
    if missing:
        L.note(first, min(20, 5 * len(missing)), f"{Kind} is missing: " + "; ".join(x[0].lower() + x[1:] for x in missing))
    late = [b["name"] for b in found if b["late"]]
    if late:
        L.note(first, 3, "Out of the usual order: " + "; ".join(x[0].lower() + x[1:] for x in late) + " (it comes earlier than the beat before it)")
    for b in found:
        if b["id"] in ("result", "results") and b["met"]:
            p = planned[b["slide"]]
            if p.get("layout") not in STRUCTURE:
                if not _is_claim(p.get("title")):
                    L.note(p, 5, "The key result reads as a topic: say what was found in the title")
                if not _has_evidence(p) and b["id"] == "result":
                    L.note(p, 5, "The key result has no evidence on its slide: a figure, a number or a table")
    for p in planned:
        if _stray(p, sid):
            L.note(p, 3, f"May not belong in {kind}: it could go in backup")


def report(planned: list[dict], outline: dict, offered: str = "") -> dict:
    """What the editor shows about the deck as a talk: {"id" ('' when no skeleton is chosen), "name", "minutes",
    "budget": [lo, hi], "used", "beats": [...], "avoid": [...], "stray": [places in planned], "backup": how many
    backup slides, "moved": how many of them the app moved, "offer": the skeleton the request's wording suggests
    (only when none is chosen and the user has not said none), "choices": every skeleton}."""
    raw = named(outline.get("skeleton"))
    sk = get(raw)
    back = [p for p in planned if p.get("backup")]
    out = {"id": raw if sk else "", "declined": raw == NONE, "choices": choices(), "backup": len(back),
           "moved": sum(1 for p in back if p.get("moved")), "used": used(planned), "offer": ""}
    if not sk:
        if raw != NONE:
            out["offer"] = offered if offered in SKELETONS else named(outline.get("offer")) if get(named(outline.get("offer"))) else ""
        return out
    out.update(name=sk["name"], short=sk["short"], minutes=sk["minutes"], budget=list(sk["budget"]), beats=beats(planned, sk),
               avoid=list(sk["avoid"]), stray=[i for i, p in enumerate(planned) if _stray(p, raw)])
    return out
