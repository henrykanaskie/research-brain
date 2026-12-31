"""The library, for every chat: what the AI knows is there, which papers a question means, and the pages it asks for.

The general chat ("Ask anything") used to send no library at all unless you attached something, so a question like
"the crossed beams EELS from the differential cross sections paper" reached the AI with only the conversation, and it
told the student to paste text from a PDF that was in their library all along. Now every chat:

  catalog(papers)        a compact list of the papers in scope ([[id]] first author, year: title), early in the
                         context and the same every turn (cache friendly), so the AI knows what exists
  resolve(text, papers)  the papers a question names: an author's surname ("Khakoo", "Chiu's Fig. 1"), surname and
                         year, or a run of a title's words ("the differential cross sections paper", "the passive
                         optical diagnostic paper"). Both parts of a series come back together (Khakoo I and II).
  READ_RE / requests()   the AI asking for text it wasn't given: [[read: <paper> p. 5]], [[read: <paper> methods]],
                         [[read: <paper>]]. The app reads it from the paper's stored text and asks again, once.
  read(text, ...)        a page (by the [[page N]] markers in the stored text), a section (by its heading), or the
                         beginning, capped.

Search itself (which passages are relevant) is the passage index's job (app/chunks.py ChunkIndex.search, called by
server._chat_context); this module only decides WHICH papers a turn is about and formats what is sent.
"""
from __future__ import annotations

import re

CATALOG_CHARS = 9000     # the catalog's size cap (a large library lists the papers most related to the question)
CATALOG_COMPACT = 1500   # ...for a question that isn't about the library: the few papers whose titles share its words
READ_CHARS = 9000        # characters of one [[read:]] request
MAX_READS = 2            # [[read:]] requests answered per answer
MAX_NAMED = 4            # papers a question can pull in by naming them

READ_RE = re.compile(r"\[\[read:\s{0,20}(?!\s)((?:\[\[[^\[\]\n]{1,160}\]\]|[^\[\]\n]){1,200}?)\s{0,20}(?:(?:,\s{0,20}|\s{1,20})(?:(?:p\.?|pp\.?|page)\s*(\d{1,4})(?:\s*[-–]\s*(\d{1,4}))?"
                     r"|(methods?|methodology|experiment(?:al)?(?:\s+\w+)?|apparatus|results|introduction|discussion|"
                     r"conclusions?|abstract|captions|figure captions|(?:fig(?:ure)?s?\.?|tables?)\s*\d{1,3}|section\s+[\w.]{1,12})))?\s*\]\]", re.I)

INSTRUCTION = (
    "\n\nTHE STUDENT'S LIBRARY: the papers in it are listed under THE STUDENT'S LIBRARY, and passages from the ones "
    "this question is about are included with headings to cite ([[note-id]] p. N). You can read any listed paper: if "
    "you need text you weren't given (a page, the methods, a figure's caption) to answer well, don't answer from a "
    "guess: write one short sentence saying what you'll check, then one line per request, like "
    "[[read: <paper title or [[id]]> p. 5]] or [[read: <paper> methods]] (at most 2), and stop; the app sends it and "
    "asks you again, and you answer then. Never tell the student to paste text from a paper in their library, and never say you can't "
    "see their library: read it. If a paper is marked (no text), say exactly that (its PDF has no text layer).")

_STOP = frozenset("""a about above after again against all also an and any are as at be been before being below between
both but by can could did do does doing down during each few for from further had has have having he her here hers
how i if in into is it its itself just me more most my no nor not now of off on once only or other our out over own
paper papers part same she should so some such than that the their them then there these they this those through to
too under until up very was we were what when where which while who whom why will with would you your study new
using use based via toward towards""".split())


# A question about the library itself, not only about a subject: it asks for papers, points at one ("this paper",
# "the Brunger paper", "Fig. 2", "p. 4"), or speaks of "my" papers, notes or region. Such a turn gets the whole
# catalog; a general question gets a compact one (server._with_catalog).
ABOUT_LIBRARY = re.compile(
    r"\b(my (?:library|papers?|notes?|highlights?|regions?|reading|sources)|in my (?:library|papers?|region)|"
    r"(?:the|this|that|these|those|which|what|any|other|some) (?:\w+[- ]){0,4}(?:papers?|articles?|stud(?:y|ies)|"
    r"reviews?|preprints?)|papers? (?:on|about|that|which|with|in|by|i)|find (?:me )?(?:a |some )?(?:papers?|"
    r"articles?|sources?|references?)|et al|according to|(?:fig(?:ure)?|table|eq(?:uation)?)\.? ?\d|"
    r"\bp(?:p)?\. ?\d|page \d|cite|citations?|library|region)\b", re.I)
# A question about a group of papers as a whole (a region chat sends the overview of every paper for these)
ABOUT_GROUP = re.compile(r"\b(compar(?:e|ing|ison)|synthes\w*|gaps?|disagree\w*|contradict\w*|across|overview|summar\w*|"
                         r"all (?:of )?(?:them|these|the)|each (?:of )?(?:them|these)|which (?:ones?|of)|"
                         r"what do (?:they|these)|themes?|in common)\b", re.I)


def about_library(text: str) -> bool:
    return bool(ABOUT_LIBRARY.search(str(text or "")))


def about_group(text: str) -> bool:
    return bool(ABOUT_GROUP.search(str(text or "")))


def _words(s) -> list[str]:
    return [w for w in re.findall(r"[a-z0-9]+", str(s or "").lower()) if w not in _STOP and len(w) > 1]


def surname(author) -> str:
    """"Khakoo, M A" -> khakoo; "M. A. Khakoo" -> khakoo."""
    a = str(author or "").strip()
    if "," in a:
        return a.split(",")[0].strip().lower()
    parts = re.findall(r"[A-Za-zÀ-ɏ'-]+", a)
    return parts[-1].lower() if parts else ""


def short(p: dict) -> str:
    """Khakoo et al. 1996"""
    authors = p.get("authors") or []
    who = surname(authors[0]).title() if authors else ""
    if who and len(authors) > 1:
        who += " et al."
    year = str(p.get("year") or "")
    return " ".join(x for x in (who, year) if x)


def catalog(papers: list[dict], question: str = "", limit: int = CATALOG_CHARS) -> str:
    """THE STUDENT'S LIBRARY block: one line per paper, in a stable order (first author, year), so the block is the
    same from turn to turn. papers: [{"id", "title", "authors", "year", "has_text"}]. Over the cap, the papers most
    related to the question (by title words) are listed, with how many more there are."""
    if not papers:
        return ""
    rows = sorted(papers, key=lambda p: (surname((p.get("authors") or [""])[0]), str(p.get("year") or ""), p["id"]))

    def line(p: dict) -> str:
        t = re.sub(r"\s+", " ", str(p.get("title") or "")).strip()
        if len(t) > 110:
            t = t[:110].rsplit(" ", 1)[0] + " …"
        who = short(p)
        return f"- [[{p['id']}]] {who + ': ' if who else ''}{t}" + ("" if p.get("has_text", True) else " (no text)")
    lines = [line(p) for p in rows]
    if sum(len(x) + 1 for x in lines) > limit:  # a big library: the ones the question is about, then the rest
        qw = set(_words(question))
        ranked = sorted(rows, key=lambda p: -len(set(_words(p.get("title"))) & qw))
        keep, room = set(), limit
        for p in ranked:
            n = len(line(p)) + 1
            if room - n < 0:
                break
            room -= n
            keep.add(p["id"])
        lines = [line(p) for p in rows if p["id"] in keep]
        lines.append(f"(and {len(rows) - len(keep)} more; ask for one by title or author with [[read: ...]])")
    return ("THE STUDENT'S LIBRARY (" + str(len(papers)) + " papers; cite as [[id]]; read any with [[read: ...]]):\n"
            + "\n".join(lines))


def _title_hits(tw: list[str], said: list[str], at: dict[str, list[int]], qw: set) -> float:
    """How strongly a question names a title: the longest run of the title's words found together in the question
    ("differential cross sections" = 3), or most of the title's words. said: the question's words, at: where each is."""
    if len(tw) < 2:
        return 0.0
    best = 0
    for i in range(len(tw)):
        if len(tw) - i <= best:
            break
        ends, j = at.get(tw[i], ()), i + 1
        while ends and j < len(tw):  # the next word follows, up to two others between ("cross sections for electron impact")
            ends = {k for e in ends for k in range(e + 1, min(e + 4, len(said))) if said[k] == tw[j]}
            j += bool(ends)
        if j - i > max(best, 1):
            best = j - i
    share = len(set(tw) & qw) / len(set(tw))
    if best >= 3 or share >= 0.6:
        return 0.6 + min(best, 6) * 0.05 + share * 0.1
    return 0.0


def resolve(text: str, papers: list[dict], limit: int = MAX_NAMED) -> list[str]:
    """Ids of the papers `text` names, best first. papers: [{"id", "title", "authors", "year"}]. A surname counts
    when it's distinctive (4+ letters, not an ordinary word) and appears as a word ("Chiu's" counts); with the year
    it's surer. Papers that share the winning first author and year (parts I and II) come together."""
    q = str(text or "")[:6000]
    ql = q.lower()
    qw = set(_words(q))
    said, at = re.findall(r"\w+", ql), {}
    for k, w in enumerate(said):
        at.setdefault(w, []).append(k)
    years = set(re.findall(r"\b(1[89]\d\d|20\d\d)\b", q))
    scored: dict[str, float] = {}
    for p in papers:
        s = _title_hits(_words(p.get("title")), said, at, qw)
        year = str(p.get("year") or "")
        for k, a in enumerate((p.get("authors") or [])[:8]):
            sur = surname(a)
            if len(sur) < 4 or sur in _STOP or sur not in ql or not re.search(r"\b" + re.escape(sur) + r"(?:'s|’s)?\b", ql):
                continue
            base = 0.85 if k == 0 else 0.7
            s = max(s, base + (0.1 if year and year in years else 0.0))
        if s > 0:
            scored[p["id"]] = s
    order = sorted(scored, key=lambda i: -scored[i])
    by = {p["id"]: p for p in papers}
    out: list[str] = []
    for i in order:
        if i in out:
            continue
        out.append(i)
        p = by[i]
        first = surname((p.get("authors") or [""])[0])
        for j in order:  # the series: same first author and year (Khakoo 1996 I and II)
            o = by[j]
            if j not in out and first and surname((o.get("authors") or [""])[0]) == first and o.get("year") == p.get("year"):
                out.append(j)
        if len(out) >= limit:
            break
    return out[:limit]


def with_series(ids: list[str], papers: list[dict], limit: int = MAX_NAMED) -> list[str]:
    """ids, each followed by the other parts of its series (same first author and year: Khakoo 1996 I and II)."""
    by = {p["id"]: p for p in papers}
    out: list[str] = []
    for i in ids:
        if i not in by or i in out:
            continue
        out.append(i)
        p = by[i]
        first = surname((p.get("authors") or [""])[0])
        for o in papers:
            if (o["id"] not in out and first and o.get("year") == p.get("year")
                    and surname((o.get("authors") or [""])[0]) == first):
                out.append(o["id"])
    return out[:limit]


def requests(answer: str, papers: list[dict], limit: int = MAX_READS) -> list[dict]:
    """The [[read: ...]] requests in an answer, resolved to papers: [{"paper", "title", "page", "to", "part"}]."""
    out = []
    for m in READ_RE.finditer(answer or ""):
        ref, page, to, part = m.group(1), m.group(2), m.group(3), m.group(4)
        idm = re.search(r"\[?\[?([A-Za-z0-9][\w.-]{2,80})\]?\]?", ref.strip())
        pid = None
        ids = {p["id"] for p in papers}
        if idm and idm.group(1) in ids:
            pid = idm.group(1)
        if not pid:
            got = resolve(ref, papers, 1)
            pid = got[0] if got else None
        if not pid:
            continue
        title = next((p.get("title") or "" for p in papers if p["id"] == pid), "")
        row = {"paper": pid, "title": title, "page": int(page) if page else None,
               "to": int(to) if to else None, "part": (part or "").strip().lower() or None}
        if row not in out:
            out.append(row)
        if len(out) >= limit:
            break
    return out


FIG_REF = re.compile(r"\b(fig(?:ure)?s?\.?|tables?)\s*(\d{1,3})\b", re.I)


def figure_refs(text: str, limit: int = 2) -> list[tuple[str, int]]:
    """("fig" | "table", n) for each figure or table a question names ("Chiu's Fig. 1", "Table 2")."""
    out = []
    for m in FIG_REF.finditer(str(text or "")[:4000]):
        k = ("table" if m.group(1).lower().startswith("tab") else "fig", int(m.group(2)))
        if k not in out:
            out.append(k)
        if len(out) >= limit:
            break
    return out


# "the EELS paper", "that optical emission study": a paper described rather than named (search finds it)
DESCRIBED = re.compile(r"\b(?:the|that|this|their|his|her)\s+(?:[\w'’-]+\s+){1,6}?(?:paper|study|article|work|review|"
                       r"measurements?|experiment|preprint)\b", re.I)


def strip(answer: str) -> str:
    return strip_markers(READ_RE.sub("", answer or ""))


# ---------------------------------------------------------------- the AI going further only when it needs to
# A question is answered at once from what came with it. Only when that can't answer it well does the AI ask, once,
# for more: more of the library, published papers beyond it, the web (General, when allowed), or a deep research
# run (offered as a button, never started by itself). The page sends the question again with what was found.
MORE_RE = re.compile(r"\[\[(search|papers|web|deep research):\s{0,20}([^\[\]\n]{2,200}?)\s{0,20}\]\]", re.I)
MAX_SEARCHES = 2         # [[search:]] and [[papers:]] requests answered per answer, each

def more_requests(answer: str) -> dict:
    """{"search": [words], "papers": [words], "web": words, "deep": subject}: what else the AI asked for."""
    out: dict = {}
    for m in MORE_RE.finditer(answer or ""):
        kind, words = m.group(1).lower(), " ".join(m.group(2).split())[:200]
        if kind in ("search", "papers"):
            lst = out.setdefault(kind, [])
            if words.lower() not in {w.lower() for w in lst} and len(lst) < MAX_SEARCHES:
                lst.append(words)
        elif kind == "web":
            out.setdefault("web", words)
        else:
            out.setdefault("deep", words)
    return out


def more_instruction(papers: bool, web: bool) -> str:
    """How the AI may go further, for the ways open to it now (papers: online lookups on; web: web search allowed
    in this chat)."""
    ways = ["[[search: <words>]] (at most 2) searches the rest of the student's library for passages, when the "
            "passages you were given are about something else"]
    if papers:
        ways.append("[[papers: <words>]] (at most 2) looks up published papers beyond the library (OpenAlex and arXiv: "
                    "titles and abstracts), when the question is about work the library doesn't hold: other groups, "
                    "recent results, \"has anyone done X\"")
    if web:
        ways.append("[[web: <words>]] searches the web, for what papers don't cover: software, datasets, events, news")
    return ("\n\nGOING FURTHER, ONLY WHEN NEEDED: answer at once whenever what you were given answers the question; "
            "most questions need nothing more, and the student is waiting. Only when it clearly can't answer well, "
            "instead of answering write one short sentence saying what you'll look for, then one request per line, "
            "and stop; the app looks and asks you again, once:\n- " + "\n- ".join(ways) +
            "\nWhen the question needs a full review of everything published on a subject, answer what you can now "
            "and end with [[deep research: <subject>]] on its own line: the app offers the student a deep research "
            "run. Never ask for more just to be thorough, and never for something you were already given.")


# any [[read: ...]] or [[show: ...]] request (also one the patterns above can't use: it is still the AI's request to
# the app, never text for the student), a paper's [[id]] inside it included
MARKER_RE = re.compile(r"(?:(?<![ \t])[ \t]+)?\[\[(?:read|show|search|papers|web|deep research):(?:\[\[[^\[\]\n]{0,160}\]\]|[^\[\]\n]){0,300}\]\][ \t]*", re.I)


def strip_markers(text: str) -> str:
    """The answer without the AI's requests to the app ([[read: ...]], [[show: ...]]) and the blank lines they
    leave. What the page shows, saves and sends back as history never holds one."""
    if "[[" not in (text or ""):
        return (text or "").rstrip()
    out = MARKER_RE.sub("", text)
    return re.sub(r"\n{3,}", "\n\n", out).rstrip()


_PAGE_RE = re.compile(r"\[\[page (\d+)\]\]")
_SECTION_WORDS = {
    "method": r"(?:methods?|methodology|experiment(?:al)?(?: (?:method|setup|set-up|apparatus|procedure|details))?|"
              r"apparatus|experimental arrangement|measurements?)",
    "result": r"results?(?: and discussion)?",
    "introduction": r"introduction",
    "discussion": r"discussion",
    "conclusion": r"conclusions?|summary",
    "abstract": r"abstract",
}


def pages(text: str) -> dict[int, str]:
    """The stored text's pages, by its [[page N]] markers ({} when it has none)."""
    out: dict[int, str] = {}
    marks = list(_PAGE_RE.finditer(text or ""))
    for k, m in enumerate(marks):
        end = marks[k + 1].start() if k + 1 < len(marks) else len(text)
        out[int(m.group(1))] = text[m.end():end].strip()
    return out


def read(text: str, page: int | None = None, to: int | None = None, part: str | None = None,
         limit: int = READ_CHARS) -> tuple[str, str]:
    """(where, text) for a request: pages `page`..`to`, a section by heading (`part`: methods, results, captions...),
    or the beginning. ("", "") when the paper has no stored text."""
    if not (text or "").strip():
        return "", ""
    try:  # publisher control characters made readable (app/chunks.py), page markers untouched
        from .chunks import clean_text
        text = clean_text(text)
    except Exception:  # noqa: BLE001
        pass
    pg = pages(text)
    if page:
        last = min(to or page, page + 2)
        got = [(n, pg[n]) for n in range(page, last + 1) if n in pg]
        if got:
            body = "\n\n".join(f"[[page {n}]]\n{t}" for n, t in got)
            return (f"p. {page}" + (f"-{last}" if last > page else "")), _cap(body, limit)
    if part:
        p = part.lower()
        if "caption" in p:
            caps = re.findall(r"(?:^|\n)[^\S\n]*((?:Fig(?:ure)?\.?|FIG\.?|Table|TABLE)\s*\d+[.:][^\n]{0,600}(?:\n(?!\s*\n)[^\n]{0,400}){0,3})", text)
            if caps:
                return "figure captions", _cap("\n\n".join(c.strip() for c in caps), limit)
        key = next((k for k in _SECTION_WORDS if p.startswith(k[:5])), None)
        pat = _SECTION_WORDS.get(key) if key else (re.escape(p.replace("section", "").strip()) if p.strip() else None)
        if pat:
            # numbered "2." / "2.1", Roman "IV." (APS, AIP, IOP journals) or lettered "B." headings
            # ...and a heading may go on: "2. Experimental methods and procedures"
            # (only a numbered heading may go on; an unnumbered one stands alone, or running text would match)
            num = r"(?:\d+(?:\.\d+)*|[IVXL]{1,6}|[A-H])\.?\s+"
            m = re.search(r"(?:^|\n)[^\S\n]*(?:" + num + r"(?:" + pat + r")\b[^\n.]{0,60}|(?:" + pat + r"))\s*\n", text, re.I)
            if m:
                at = m.start()
                before = text[:at]
                pm = list(_PAGE_RE.finditer(before))
                where = f"{part} (from p. {pm[-1].group(1)})" if pm else part
                return where, _cap(text[at:], limit)
        heads = headings(text)
        if heads:  # no such heading: the paper's sections with their pages, so the AI can ask for the right ones
            toc = "\n".join(f"p. {pg_}: {h}" for pg_, h in heads)
            return (f"no '{part}' heading; the paper's sections, then the beginning",
                    _cap(f"Sections of this paper (ask for a page):\n{toc}\n\n{text}", limit))
    return "the beginning", _cap(text, limit)


_HEAD_RE = re.compile(r"^[^\S\n]*((?:\d+(?:\.\d+)*|[IVXL]{1,6})\.?\s+[A-Z][^\n]{2,70})[^\S\n]*$", re.M)


def headings(text: str) -> list[tuple[int, str]]:
    """(page, heading) for the paper's numbered section headings ("2. Experimental methods", "IV. EXPERIMENT"),
    leaving out running heads and reference lists."""
    out, page = [], 1
    marks = [(m.start(), int(m.group(1))) for m in _PAGE_RE.finditer(text or "")]
    k = 0
    for m in _HEAD_RE.finditer(text or ""):
        while k < len(marks) and marks[k][0] < m.start():
            page = marks[k][1]
            k += 1
        h = m.group(1).strip()
        if re.search(r"\bet al\b|REFERENCES|\d{3,}", h) or len(h.split()) > 12:
            continue
        if not out or out[-1][1] != h:
            out.append((page, h))
    return out[:40]


def _cap(s: str, limit: int) -> str:
    s = s.strip()
    return s if len(s) <= limit else s[:limit].rsplit(" ", 1)[0] + " …"
