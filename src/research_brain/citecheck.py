"""Checks what an AI answer cites against what the AI was given, after the answer is written.

Local text matching only: no AI call, no network. Nothing is ever removed from an answer or a report; what
cannot be confirmed is reported, and the page shows it as unverified (static/citecheck.js, static/novelty.js).

Ask answers (check_answer). The retrieved passages [{id, page, text}] are kept with each answer. For every
citation "[[paper]] p. N":
  * a retrieved passage from another page of that paper clearly holds the claim, and the cited page does not:
    the citation is snapped to that passage's page;
  * the page is among the passages retrieved from that paper: fine;
  * the paper's own text on that page holds the claim's words: fine (a paper sent whole, or a page read in full);
  * otherwise: "page unverified".
A quotation ("...", at least four words) attached to a citation must be in the cited paper word for word, by the
same rule idea cards use for their quotes (app/cards.py PaperText.locate, exact or ignoring punctuation, never
the fuzzy match). Found on another page, the citation moves there; not found, the quote is unverified.

Deep research reports and deep novelty checks (check_report). A handle that is not among the papers the AI was
given ([P99]) is unknown. A claim is flagged when a number in it, or nearly all of its distinctive words, are
not in the abstract or note of any paper it cites. Conservative: a flag says "not found there", not "wrong".
"""
from __future__ import annotations

import re

from . import applog, chunks, locate
from .cards import PaperText, _norm

SP = "[  ]"
CITE_RE = re.compile(r"\[\[([^\[\]\n|]+?)(?:\|[^\[\]\n]*)?\]\]"
                     r"(?:,?" + SP + r"(?:pp?\." + SP + r"?(\d{1,4})|\(pp?\." + SP + r"?(\d{1,4})\)))?")
_CODE_RE = re.compile(r"(?:^|(?<=\n))[ \t]*(`{3,}(?!`)|~{3,}(?!~))[^\n]*\n[\s\S]*?(?:\n[ \t]*\1[ \t]*(?=\n|$)|$)|`[^`\n]+`")
_BLOCK_SPLIT = re.compile(r"\n[ \t]*\n|\n(?=[ \t]*(?:[-*+]|\d+[.)])[ \t]|[ \t]*#|[ \t]*\|)")
_SENT_SPLIT = re.compile(r"(?<=[.!?])[\"”')\]]?\s+(?=[A-Z0-9(\[\"“])")
_QUOTE_RE = re.compile(r"\"([^\"\n]{12,600})\"|“([^”\n]{12,600})”")
_ELLIPSIS = re.compile(r"\[\s*(?:\.\.\.|…)\s*\]|\.\.\.|…")

SNAP_MIN = 0.5        # a retrieved passage holding this share of the claim's words can take the citation
SNAP_GAIN = 0.15      # ...when it beats the cited page's own text by this much
PAGE_MIN = 0.4        # the cited page's own text holds this share of the claim's words: the page stands
MIN_TERMS = 3         # fewer distinctive words than this in a claim: nothing to match on
QUOTE_WORDS = 4       # shorter quotations are terms and names, not passages
MAX_ITEMS = 200

# Pages whose text was recognised from a scan (app/ocr.py), set by app/ocr_api.install: fn(paper id) ->
# {page: flagged as low confidence}. A citation that could not be confirmed against such text says so
# ("ocr": "yes" or "low"), because the mismatch may be a recognition error and not the answer's.
recognised = None


def _blank_code(text: str) -> str:
    """Code blocks and spans as spaces (same length): what is in them is never a citation."""
    return _CODE_RE.sub(lambda m: re.sub(r"[^\n]", " ", m.group(0)), text or "")


def _blocks(text: str) -> list[tuple[int, int]]:
    """(start, end) of each paragraph, list item, heading or table row."""
    out, at = [], 0
    for m in _BLOCK_SPLIT.finditer(text):
        if m.start() > at:
            out.append((at, m.start()))
        at = m.end()
    if at < len(text):
        out.append((at, len(text)))
    return out


def _last_sentence(text: str) -> str:
    parts = [p for p in _SENT_SPLIT.split(text.strip()) if p.strip()]
    return parts[-1].strip() if parts else ""


def _first_sentence(text: str) -> str:
    parts = [p for p in _SENT_SPLIT.split(text.strip()) if p.strip()]
    return parts[0].strip() if parts else ""


def claim_at(block: str, start: int, end: int, cite_re=CITE_RE) -> str:
    """The sentence a citation at block[start:end] ends (or, when it opens the sentence, the one it begins)."""
    before = _last_sentence(cite_re.sub(" ", block[:start]))
    if len(before) < 30:
        before = (before + " " + _first_sentence(cite_re.sub(" ", block[end:]))).strip()
    return before[-600:]


def _terms(text: str) -> set[str]:
    return set(locate.terms(text))


def support(claim_terms: set[str], text: str) -> float:
    """The share of a claim's distinctive words (and numbers) found in `text`."""
    if not claim_terms:
        return 0.0
    return len(claim_terms & _terms(text)) / len(claim_terms)


# ---------------------------------------------------------------- quotations
def _quote_parts(quote: str) -> list[str]:
    q = re.sub(r"[*_`]", "", quote)
    return [p.strip() for p in _ELLIPSIS.split(q) if len(_norm(p, False)) >= 12]


def is_passage_quote(quote: str) -> bool:
    return len(re.findall(r"\w+", quote)) >= QUOTE_WORDS and bool(_quote_parts(quote))


def find_quote(quote: str, pt: PaperText) -> dict | None:
    """Where a quotation is in a text, word for word (every part of it, when it has an ellipsis): the first
    part's {"page", "quote", "how"}, or None. Uses the idea cards' quote lookup, without its fuzzy step."""
    first = None
    for part in _quote_parts(quote):
        hit = pt.locate(part, hint=[])  # hint=[]: exact, or ignoring punctuation; no fuzzy match
        if not hit:
            return None
        first = first or hit
    return first


def _paged(rows: list[dict]) -> str:
    return "\n\n".join((f"[[page {int(r['page'])}]]\n" if r.get("page") else "") + str(r.get("text") or "") for r in rows)


# ---------------------------------------------------------------- Ask answers
def check_answer(answer: str, passages: list[dict] | None, *, resolve, fulltext=None) -> dict:
    """{"checked": citations with a page or a quotation, "cites": [the ones that are not simply fine]}.

    resolve(target) -> the id of the note whose pages a citation of `target` (an id or a title) means, or None.
    fulltext(id) -> that note's text with [[page N]] markers ("" if none).
    Each entry: {"id", "page" ("" when the citation has none), "n" (which citation of that id and page, from 0),
    "status": "moved" | "unverified" | "ok", "to"?: the page it moved to, "why", "quote"?: "unverified",
    "quote_text"?}. The page finds its citation by id, page and n."""
    text = _blank_code(answer)
    if "[[" not in text:
        return {}
    by_root: dict[str, list[dict]] = {}
    for p in passages or []:
        if isinstance(p, dict) and p.get("id"):
            root = resolve(str(p["id"])) or str(p["id"])
            by_root.setdefault(root, []).append(p)
    texts: dict[str, str] = {}
    pages: dict[str, dict] = {}
    whole: dict[str, PaperText] = {}

    def full(root: str) -> str:
        if root not in texts:
            try:
                texts[root] = (fulltext(root) if fulltext else "") or ""
            except Exception:  # noqa: BLE001  (an unreadable text file: nothing to check against)
                texts[root] = ""
        return texts[root]

    def page_text(root: str, page: int) -> str | None:
        if root not in pages:
            pages[root] = {p: t for p, t in chunks.split_pages(full(root)) if p is not None}
        return pages[root].get(page)

    def paper_text(root: str) -> PaperText:
        if root not in whole:
            whole[root] = PaperText(_paged(by_root.get(root, [])) + "\n\n" + full(root))
        return whole[root]

    out, seen, checked = [], {}, 0
    for b0, b1 in _blocks(text):
        block = text[b0:b1]
        cites = []
        for m in CITE_RE.finditer(block):
            root = resolve(m.group(1).strip())
            if not root:
                continue
            page = m.group(2) or m.group(3) or ""
            key = (root, page)
            n = seen.get(key, 0)
            seen[key] = n + 1
            cites.append({"m": m, "root": root, "page": page, "n": n, "quotes": []})
        if not cites:
            continue
        quote_text = block.lstrip()
        if quote_text.startswith(">"):  # a block quotation: the whole block is the quoted passage
            body = CITE_RE.sub(" ", re.sub(r"(?m)^[ \t]*>[ \t]?", "", block)).strip(" \n\"“”")
            if is_passage_quote(body) and '"' not in body and "“" not in body:
                cites[-1]["quotes"].append(body)
        for q in _QUOTE_RE.finditer(block):
            quote = q.group(1) or q.group(2)
            if "[[" in quote or not is_passage_quote(quote):
                continue
            near = [c for c in cites if c["m"].start() >= q.end()][:1] or [c for c in cites if c["m"].end() <= q.start()][-1:]
            if near:
                near[0]["quotes"].append(quote)
        for c in cites:
            if not c["page"] and not c["quotes"]:
                continue
            checked += 1
            claim = claim_at(block, c["m"].start(), c["m"].end())
            entry = _check_one(c, claim, by_root.get(c["root"], []), page_text, paper_text)
            if entry and len(out) < MAX_ITEMS:
                out.append(entry)
    return {"checked": checked, "cites": out} if checked else {}


def _check_one(c: dict, claim: str, rows: list[dict], page_text, paper_text) -> dict | None:
    root, page = c["root"], int(c["page"]) if c["page"] else None
    status, to, why = "ok", None, ""
    # ---- quotations first: where the quoted words are is the strongest evidence of the page
    bad_quote, quote_page = "", None
    for quote in c["quotes"]:
        here = page_text(root, page) if page else None
        if here and find_quote(quote, PaperText(f"[[page {page}]]\n{here}")):
            quote_page = page
            continue
        hit = find_quote(quote, paper_text(root))
        if not hit:
            bad_quote = bad_quote or quote
        elif hit.get("page") and quote_page is None:
            quote_page = hit["page"]
    if page:
        retrieved = {int(r["page"]) for r in rows if r.get("page")}
        if quote_page and quote_page != page and not bad_quote:
            status, to, why = "moved", quote_page, "the quoted words are on that page"
        elif quote_page == page:
            pass
        else:
            ct = _terms(claim)
            enough = len(ct) >= MIN_TERMS
            here = page_text(root, page)
            s_here = max([support(ct, here) if here else 0.0]
                         + [support(ct, str(r.get("text") or "")) for r in rows if r.get("page") and int(r["page"]) == page])
            best = max(((support(ct, str(r.get("text") or "")), int(r["page"])) for r in rows
                        if r.get("page") and int(r["page"]) != page), default=(0.0, None))
            if enough and s_here < PAGE_MIN and best[0] >= SNAP_MIN and best[0] >= s_here + SNAP_GAIN:
                status, to, why = "moved", best[1], "the passage read from that page says it"
            elif page in retrieved or (here is not None and (s_here >= PAGE_MIN or not enough)):
                pass  # a page that was read, or whose own text says it
            elif here is None:
                status, why = "unverified", ("the paper has no such page" if page_text(root, 1) is not None or rows
                                             else "the paper's text has no page numbers to check against")
            else:
                status, why = "unverified", "that page was not among the passages read, and its text does not say this"
    if status == "ok" and not bad_quote:
        return None
    entry = {"id": root, "page": c["page"], "n": c["n"], "status": status, "why": why}
    if to:
        entry["to"] = to
    if bad_quote:
        entry["quote"] = "unverified"
        entry["quote_text"] = bad_quote[:300]
    return entry


def clean_check(check) -> dict:
    """An answer's check as it is kept with a saved conversation (app/chats.py): known fields, bounded."""
    out = []
    for c in (check.get("cites") if isinstance(check, dict) else None) or []:
        if not isinstance(c, dict) or c.get("status") not in ("ok", "moved", "unverified") or not isinstance(c.get("id"), str):
            continue
        e = {"id": c["id"][:200], "page": str(c.get("page") or "")[:4], "n": int(c["n"]) if isinstance(c.get("n"), int) else 0,
             "status": c["status"], "why": str(c.get("why") or "")[:200]}
        if isinstance(c.get("to"), int) and 0 < c["to"] < 10000:
            e["to"] = c["to"]
        if c.get("quote") == "unverified":
            e["quote"], e["quote_text"] = "unverified", str(c.get("quote_text") or "")[:300]
        if c.get("ocr") in ("yes", "low"):
            e["ocr"] = c["ocr"]
        out.append(e)
        if len(out) >= MAX_ITEMS:
            break
    return {"cites": out} if out else {}


# ---------------------------------------------------------------- deep research reports
GROUP_RE = re.compile(r"\[(P\d+(?:\s*[,;]\s*P\d+)*)\]")  # the same groups static/novelty.js turns into buttons
_NUM_RE = re.compile(r"(?<![\w.,])(\d{1,3}(?:,\d{3})+|\d+)(\.\d+)?(%?)")
TERMS_MIN = 5         # a claim needs this many distinctive words before its words are checked
TERMS_SHARE = 0.15    # fewer than this share of them in the cited papers: flagged


def paper_texts(papers: list[dict], abstract_chars: int = 900) -> dict[str, str]:
    """handle -> what the AI was given about that paper: title, year, venue, and its note or abstract."""
    out = {}
    for p in papers:
        if not p.get("handle"):
            continue
        body = p.get("note") or (p.get("abstract") or "")[:abstract_chars]
        out[p["handle"]] = " ".join(str(x) for x in (p.get("title") or "", p.get("year") or "", p.get("venue") or "",
                                                     body, p.get("why") or "") if x)
    return out


def _numbers(text: str) -> list[tuple[str, float, int]]:
    """(as written, value, decimals) for each number worth checking: not a bare single digit (a count)."""
    out = []
    for m in _NUM_RE.finditer(text):
        whole, frac, pct = m.group(1).replace(",", ""), m.group(2) or "", m.group(3)
        if not frac and not pct and len(whole) == 1:
            continue
        try:
            out.append((m.group(0), float(whole + frac), len(frac) - 1 if frac else 0))
        except ValueError:
            continue
    return out


def _has_number(value: float, decimals: int, source: list[float]) -> bool:
    """`value` is one of the source's numbers, or one of them rounded the way `value` is written ("about 60%"
    for 62%, "24 kHz" for 23.7 kHz)."""
    digits = len(f"{value:.{decimals}f}".replace(".", "").lstrip("0").rstrip("0") if not decimals
                 else f"{value:.{decimals}f}".replace(".", "").lstrip("0")) or 1
    for s in source:
        if abs(s - value) <= 1e-9 * max(abs(value), 1.0) or round(s, decimals) == value:
            return True
        if s and float(f"{s:.{digits}g}") == value:
            return True
    return False


def _words(text: str) -> dict[str, str]:
    """stem -> the word as written, for the distinctive words of a text (no numbers)."""
    out: dict[str, str] = {}
    clean = re.sub(r"\$[^$\n]*\$", " ", text)
    for w in re.findall(r"[A-Za-z][A-Za-z\-]{2,}", clean):
        t = locate.terms(w)
        if t:
            out.setdefault(t[0], w)
    return out


def check_report(report: str, texts: dict[str, str]) -> dict:
    """{"groups": how many [P..] groups, "unknown": [handles not among the papers], "claims": [{"g": which group
    (from 0), "handles": [...], "text": the claim, "numbers": [not found], "terms": [not found]}]}."""
    text = _blank_code(report)
    unknown: list[str] = []
    claims: list[dict] = []
    g = -1
    src_num: dict[str, list[float]] = {}
    src_terms: dict[str, set[str]] = {}
    for b0, b1 in _blocks(text):
        block = text[b0:b1]
        prev_end = 0
        for m in GROUP_RE.finditer(block):
            g += 1
            handles = re.split(r"(?:(?<!\s)\s+)?[,;]\s*", m.group(1))
            for h in handles:
                if h not in texts and h not in unknown:
                    unknown.append(h)
            known = [h for h in handles if h in texts]
            before = GROUP_RE.sub(" ", block[:m.start()])
            sentence = _last_sentence(before)
            seg = _last_sentence(GROUP_RE.sub(" ", block[prev_end:m.start()]))
            prev_end = m.end()
            claim = seg if len(_words(seg)) >= MIN_TERMS else sentence
            claim = re.sub(r"^[\s>#*+\-|]*(?:\d+[.)]\s+)?", "", claim).strip(" ,;:")  # list markers are not numbers
            if not known or not claim:
                continue
            for h in known:
                if h not in src_num:
                    src_num[h] = [v for _, v, _ in _numbers_all(texts[h])]
                    src_terms[h] = _terms(texts[h])
            nums = [v for h in known for v in src_num[h]]
            terms = set().union(*(src_terms[h] for h in known))
            missing_n = [w for w, v, d in _numbers(claim) if not _has_number(v, d, nums)]
            words = _words(claim)
            missing_t = []
            if len(words) >= TERMS_MIN:
                found = [s for s in words if s in terms]
                if len(found) / len(words) < TERMS_SHARE:
                    missing_t = [w for s, w in words.items() if s not in terms][:6]
            if (missing_n or missing_t) and len(claims) < MAX_ITEMS:
                claims.append({"g": g, "handles": handles, "text": claim[-240:],
                               "numbers": list(dict.fromkeys(missing_n))[:6], "terms": missing_t})
    if g < 0:
        return {}
    return {"groups": g + 1, "unknown": unknown[:60], "claims": claims}


def _numbers_all(text: str) -> list[tuple[str, float, int]]:
    """Every number of a source text, single digits too."""
    out = []
    for m in _NUM_RE.finditer(text):
        try:
            out.append((m.group(0), float(m.group(1).replace(",", "") + (m.group(2) or "")), 0))
        except ValueError:
            continue
    return out


# ---------------------------------------------------------------- the library's answers (app/server.py)
def _title_key(s: str) -> str:
    return re.sub(r"\s+", " ", (s or "").strip()).casefold()


def mark_recognised(res: dict, pages_of=None) -> dict:
    """Say which unconfirmed citations were checked against recognised text: "ocr": "low" when the cited page
    (for a quotation with no page, or one whose page has text of its own: any recognised page of the paper) was
    flagged as low confidence, else "yes". The check itself is no more tolerant for it: only the wording is."""
    pages_of = pages_of or recognised
    if not pages_of:
        return res
    memo: dict[str, dict] = {}
    for c in (res or {}).get("cites") or []:
        if c.get("status") != "unverified" and c.get("quote") != "unverified":
            continue
        if c["id"] not in memo:
            try:
                memo[c["id"]] = dict(pages_of(c["id"]) or {})
            except Exception:  # noqa: BLE001
                memo[c["id"]] = {}
        pages = memo[c["id"]]
        page = int(c["page"]) if str(c.get("page") or "").isdigit() else None
        if page in pages:
            c["ocr"] = "low" if pages[page] else "yes"
        elif pages and c.get("quote") == "unverified":
            c["ocr"] = "low" if any(pages.values()) else "yes"
    return res


def for_answer(answer: str, passages, by_id, fulltext) -> dict:
    """{"citecheck": check_answer(...)} for an answer about the library, or {} when it has nothing to check (or
    the check failed: an answer is never lost to its check). by_id: the library's notes, or a function giving
    them. A citation's target is a note id, else a title (a paper before its fragments), as the page reads it;
    a fragment's pages are its paper's."""
    if "[[" not in (answer or ""):
        return {}
    try:
        notes = by_id() if callable(by_id) else by_id
        titles: dict[str, str] = {}

        def resolve(target: str) -> str | None:
            n = notes.get(target)
            if n is None:
                if not titles:
                    for x in sorted(notes.values(), key=lambda x: x.get("type") == "fragment"):
                        titles.setdefault(_title_key(x.get("title") or ""), x["id"])
                n = notes.get(titles.get(_title_key(target), ""))
            if n is None:
                return None
            return n["parent"] if n.get("type") == "fragment" and n.get("parent") else n["id"]
        res = check_answer(answer, passages if isinstance(passages, list) else [], resolve=resolve, fulltext=fulltext)
        mark_recognised(res)
    except Exception as e:  # noqa: BLE001
        print(f"[research_brain] citation check: {applog.why(e)}")
        return {}
    return {"citecheck": res} if res else {}
