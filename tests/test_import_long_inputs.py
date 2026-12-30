"""Patterns that went quadratic (or cubic) on long runs: a PDF or a note with a wall of blank lines, digits,
spaces, brackets or backticks held the whole server (Python's re keeps the GIL for one match). Each rewrite is
checked against the old pattern, kept here verbatim, on random strings built from the characters that matter to
it, and timed on 200,000-character runs."""
from __future__ import annotations

import io
import json
import random
import re
import threading
import time
import urllib.request

import pytest

from research_brain import bibexport, cards, chunks, connect_api, details, metadata, noteimport, pdftext, slides_design, textscan
from research_brain import units, zotero
from research_brain.agents import _cli

pytestmark = pytest.mark.timing  # measures speed: runs alone, after the parallel tests (scripts/run_tests.py)

N_FUZZ = 20000
BIG = 200_000


def _rand(rnd: random.Random, toks: list[str], most: int = 14) -> str:
    return "".join(rnd.choice(toks) for _ in range(rnd.randint(0, most)))


def _fuzz(toks, check, n=N_FUZZ, seed=1, most=14):
    rnd = random.Random(seed)
    for _ in range(n):
        s = _rand(rnd, toks, most)
        check(s)


def _quick(fn, *inputs, limit=5.0):  # catches backtracking (tens of seconds), not a busy CI runner (2 s seen)
    for s in inputs:
        t = time.perf_counter()
        fn(s)
        took = time.perf_counter() - t
        assert took < limit, f"{took:.2f} s on {s[:12]!r}... ({len(s)} characters)"


RUNS = [c * BIG for c in (" ", "\n", "\t", " \n", "1", "`", "[[", "[", "{", "-", "a-", "*", "_")] + \
       [c * BIG + "!" for c in (" ", "\n", "1", "`", "[[", " \n")]


# ---------------------------------------------------------------- cards: section headings and References
OLD_HEAD = re.compile(r"(?im)^\s*(?:[IVX]{1,5}\.|[A-Z]\.|\d{1,2}(?:\.\d{1,2})*\.?)?\s*"
                      r"(abstract|summary|results?(?: and discussion)?|discussion|conclusions?|concluding remarks|"
                      r"introduction|background|related work|experimental (?:setup|apparatus|methods?)|methods?|"
                      r"methodology|references|bibliography|acknowledge?ments?)\s*:?\s*$")
OLD_REFS = re.compile(r"(?im)^\s*(?:[IVX]{1,5}\.|\d{1,2}\.?)?\s*(references|bibliography|works cited)\s*$")
HEAD_TOKS = ["\n", "\n", " ", "\t", " \n", "1.", "2.1", "3", "IV.", "A.", "x", ":", "Results", "results and discussion",
             "Abstract", "References", "Bibliography", "works cited", "Methods", "Conclusions", "\r"]


def test_headings_are_the_same():
    _fuzz(HEAD_TOKS, lambda s: _same([m.group(1) for m in OLD_HEAD.finditer(s)],
                                       [m.group(1) for m in cards._HEAD.finditer(s)], s))


def test_references_start_where_they_did():
    def check(s):
        _same([m.start() for m in OLD_REFS.finditer(s)], cards._refs_starts(s), s)
        old = [m for m in OLD_REFS.finditer(s) if m.start() > len(s) * 0.5]
        _same(s[:old[-1].start()] if old else s, cards.cut_references(s), s)
    _fuzz(HEAD_TOKS, check)


def test_a_measured_value_is_found_the_same():
    old = re.compile(r"(\d+(?:\.\d+)?)\s*(eV|K|V|mN|W|kW|s)\b")
    new = re.compile(r"(?<!\d)(\d+(?:\.\d+)?)\s*(eV|K|V|mN|W|kW|s)\b")
    _fuzz(["1", "12", ".", "1.5", " ", "eV", "K", "V", "s", "x", "W", "kW"],
          lambda s: _same(_groups(old.search(s)), _groups(new.search(s)), s))
    _quick(new.search, *RUNS)


# ---------------------------------------------------------------- pdftext: where an abstract ends
def test_abstract_end_is_the_same():
    old = re.compile(r"^\s*((\d+|[IVX]+)\.?\s+)?(introduction|background|keywords?|key\s*words|index terms|pacs|"
                     r"subject areas?|contents|nomenclature)\b|^\s*(doi\s*:|submitted to\b|https?://doi|©|\(c\)\s*\d{4}|"
                     r"copyright\b|\*?\s*corresponding author|published by\b|received\b|\*\S+@)", re.I)
    _fuzz(["\n", " ", "1.", "IV", "Introduction", "*", "corresponding author", "doi:", "©", "x", "(c) 2020",
           "received", "a@", "\t"], lambda s: _same(_span(old.match(s)), _span(pdftext._ABS_END.match(s)), s))
    _quick(pdftext._ABS_END.match, *RUNS)


# ---------------------------------------------------------------- slides: a bullet that opens with a number
def test_a_number_opening_a_bullet_is_the_same():
    old = re.compile(r"^\s*(?P<num>[~≈<>]?\s*[+-−]?\d[\d.,]*\s*(?:%|x|×|-?fold|kHz|MHz|GHz|Hz|K|eV|keV|ms|µs|us|ns|s|"
                     r"mN|N|kW|W|kV|V|mA|A|mm|cm|km|m|kg|g|h|min|days?|hours?|years?|percent|pp)?)(?P<rest>.*)$")
    assert old.pattern.replace("[~≈<>]?\\s*", "(?:[~≈<>]\\s*)?") == slides_design.NUM.pattern
    _fuzz([" ", "\n", "~", "≈", "<", "5", "12.5", "%", "kHz", "x", "-", "abc", ":", "\t"],
          lambda s: _same(_groups(old.match(s)), _groups(slides_design.NUM.match(s)), s))
    _quick(slides_design.NUM.match, *[r for r in RUNS if "\n" not in r[:2]])


# ---------------------------------------------------------------- units
def test_plus_minus_split_is_the_same():
    old = re.compile(r"\s*(?:±|\+/-|\+-|\\pm)\s*")
    def check(s):
        _same(old.split(s, maxsplit=1), units._PM.split(s, maxsplit=1), s)
        _same(old.split(s), units._PM.split(s), s)
    _fuzz([" ", "\n", "±", "+/-", "+-", "\\pm", "5", "a", "\t", "+", "-"], check)
    _quick(lambda s: units._PM.split(s, maxsplit=1), *RUNS)


def test_condition_params_are_the_same():
    old = re.compile(r"([-+]?\d+(?:\.\d+)?(?:\s*[eE][-+]?\d+)?)\s*([A-Za-zµΩ°%][A-Za-z0-9µΩ°%^/\-*]{0,12})")
    toks = ["1", "12", "1.5", "e", "E", "-", "+", " ", "V", "mg/s", "m", "2", "µ", "%", "*", "/", "a", "9999999"]
    _fuzz(toks, lambda s: _same([m.groups() for m in old.finditer(s)],
                                [m.groups() for m in units._COND_PARAM.finditer(s)], s), most=24)
    _quick(lambda s: list(units._COND_PARAM.finditer(s)), *RUNS)


# ---------------------------------------------------------------- chunks: lines joined in a paragraph
def test_line_joins_are_the_same():
    old = re.compile(r"[ \t]*\n[ \t]*")
    _fuzz([" ", "\t", "\n", "a"], lambda s: _same(old.sub(" ", s), chunks._LINE_BREAK.sub(" ", s), s), most=20)
    _quick(lambda s: chunks._LINE_BREAK.sub(" ", s), *RUNS)


# ---------------------------------------------------------------- noteimport
NOTE_TOKS = ["\n", "\n", " ", "\t", "-", "*", "+", "1.", "12.", "- ", "* ", "x", "**", "# ", "a b"]


def _old_tidy(md: str) -> str:
    """app/noteimport.py tidy() as it was."""
    md = md.replace("\r\n", "\n").replace("\r", "\n").replace("\u00a0", " ")
    md = re.sub(r"[ \t]+\n", "\n", md)
    md = re.sub(r"\*\*\s*\*\*", "", md)
    md = re.sub(r"(?m)^(#{1,6} )\*\*([^*\n]+)\*\*[ \t]*$", r"\1\2", md)
    md = re.sub(r"(?m)^(\s*(?:[-*+]|\d+\.) )\s+", r"\1", md)
    md = re.sub(r"(?m)^(\s*(?:[-*+]|\d+\.))\s*$\n(?=\s*(?:[-*+]|\d+\.) |\s*$)", "", md)
    md = re.sub(r"\n{3,}", "\n\n", md)
    item = r"[ \t]*(?:> )*[ \t]*(?:[-*+]|\d+[.)]) "
    prev = None
    while prev != md:
        prev = md
        md = re.sub(rf"(?m)^({item}.*)\n\n(?={item})", r"\1\n", md)
    return md.strip()


def test_note_tidying_is_the_same():
    _fuzz(NOTE_TOKS + ["> ", ">", "1)", "**", "\u00a0", "\r\n"],
          lambda s: _same(_old_tidy(s), noteimport.tidy(s), s), most=22)
    _quick(noteimport.tidy, *RUNS, "- \n" * (BIG // 3), "-\n\n" * (BIG // 3), "1." * (BIG // 2),
           " " * BIG + "- x", "> " * (BIG // 2) + "x")


def test_notion_ids_come_off_the_same():
    old = re.compile(r"\s+[0-9a-f]{32}$", re.I)
    hexid = "1a2b3c4d" * 4
    _fuzz([" ", "\t", "\n", hexid, "a", "Page", "f"], lambda s: _same(old.sub("", s), noteimport._NOTION_ID.sub("", s), s))
    _quick(lambda s: noteimport._NOTION_ID.sub("", s), *RUNS)


# ---------------------------------------------------------------- zotero, bibexport, metadata, slides, the CLI version
def test_small_field_patterns_are_the_same():
    cases = [
        (re.compile(r"^\s*DOI:\s*(10\.\d{4,9}/\S+)", re.I | re.M),
         re.compile(r"^[^\S\n]*DOI:\s*(10\.\d{4,9}/\S+)", re.I | re.M), "search",
         ["\n", " ", "DOI:", "10.1234/x", "a", "\t", "doi: "]),
        (re.compile(r"^\s*(?:citation\s*key|bibtex)\s*:\s*(\S+)\s*$", re.I | re.M), zotero._CITEKEY_EXTRA, "search",
         ["\n", " ", "citation key", "bibtex", ":", "smith2020", "\t", "x"]),
        (re.compile(r",?\s+(jr|sr|ii|iii|iv)\.?$", re.I), re.compile(r"(?:,|(?<!\s))\s+(jr|sr|ii|iii|iv)\.?$", re.I),
         "search", [",", " ", "Jr", "iii", ".", "a", "\n", "John"]),
        (re.compile(r"(\d+(?:\.\d+)+)"), re.compile(r"(?<!\d)(\d+(?:\.\d+)+)"), "search", ["1", ".", "10", "a", " "]),
    ]
    # what each caller reads: zotero only group(1) (a match may begin a blank line later than it did), metadata
    # also m.start() (the whole match must be the same), the CLI version group(1)
    reads = [lambda m: m and m.groups(), lambda m: m and m.groups(), _groups, _groups]
    for (old, new, op, toks), read in zip(cases, reads):
        _fuzz(toks, lambda s: _same(read(getattr(old, op)(s)), read(getattr(new, op)(s)), s))
        _quick(lambda s: getattr(new, op)(s), *RUNS)
    src = open(metadata.__file__, encoding="utf-8").read() + open(_cli.__file__, encoding="utf-8").read() + \
        open(zotero.__file__, encoding="utf-8").read()
    for p in (r'(?:,|(?<!\s))\s+(jr|sr|ii|iii|iv)\.?$', r"(?<!\d)(\d+(?:\.\d+)+)", r"^[^\S\n]*DOI:\s*(10\.\d{4,9}/\S+)"):
        assert p in src, p


def test_page_ranges_and_slide_splits_are_the_same():
    old_pages = re.compile(r"\s*[-–—]+\s*")
    _fuzz([" ", "-", "–", "—", "1", "\n"], lambda s: _same(old_pages.sub("--", s.strip()), bibexport._pages(s), s))
    _quick(bibexport._pages, *RUNS)
    old_split = re.compile(r"\s*[,|·•]\s*")
    new_split = re.compile(r"(?<!\s)\s*[,|·•]\s*|[,|·•]\s*")
    _fuzz([" ", ",", "|", "·", "•", "a", "\t"], lambda s: _same(old_split.split(s), new_split.split(s), s))
    _quick(new_split.split, *RUNS)


# ---------------------------------------------------------------- the AI's JSON: the first "{" to the last "}"
def test_json_in_a_reply_is_found_the_same():
    def old_details(text):
        m = re.search(r"\{[\s\S]*\}", text or "")
        if not m:
            return {}
        try:
            d = json.loads(m.group(0))
        except ValueError:
            return {}
        return d if isinstance(d, dict) else {}

    def old_connect(text):
        m = re.search(r"\{.*\}", text or "", re.S)
        return m.group(0) if m else None

    def check(s):
        _same(old_details(s), details._parse(s), s)
        i, j = s.find("{"), s.rfind("}")
        _same(old_connect(s), s[i:j + 1] if 0 <= i < j else None, s)
        _same(connect_api.parse(s, {"a", "b"}), connect_api.parse(s, {"a", "b"}), s)
    _fuzz(["{", "}", '"a"', ":", "1", "\n", "x", '{"title": "T"}', " "], check)
    _quick(details._parse, *RUNS)
    _quick(lambda s: connect_api.parse(s, set()), *RUNS)


# ---------------------------------------------------------------- wiki links and code spans
def test_wiki_links_are_the_same():
    old = re.compile(r"\[\[[^\]]*\]\]")
    old_novelty = re.compile(r"\[\[([^\]|]*\|)?([^\]]*)\]\]")
    def check(s):
        _same([m.span() for m in old.finditer(s)], textscan.wikilink_spans(s), s)
        _same(old_novelty.sub(r"\2", s),
              textscan.sub_wikilinks(s, lambda inner: inner.split("|", 1)[1] if "|" in inner else inner), s)
    _fuzz(["[", "]", "[[", "]]", "|", "a", " ", "\n"], check, most=20)
    _quick(textscan.wikilink_spans, *RUNS, "]]" + "[[a" * (BIG // 3) + "]x")


def test_code_spans_are_the_same():
    from research_brain.server import _CODE_RE
    _fuzz(["`", "``", "```", "~~~", "~", "\n", " ", "\t", "a", "\n```\n", "````"],
          lambda s: _same([m.span() for m in _CODE_RE.finditer(s)], textscan.code_spans(s), s), most=18)
    _quick(textscan.code_spans, *RUNS, "`a" * (BIG // 2), "```\n" * (BIG // 4))


def test_a_block_in_a_reply_is_found_the_same():
    old = re.compile(r"```[^\n]*\n(.*?)\n?```", re.S)
    new = re.compile(r"(?<!`)```[^\n]*\n(.*?)\n?```", re.S)
    import inspect
    from research_brain import blocks_api
    assert new.pattern in inspect.getsource(blocks_api)
    _fuzz(["`", "```", "````", "\n", "a", " ", "py"], lambda s: _same(old.search(s) and old.search(s).group(1),
                                                                    new.search(s) and new.search(s).group(1), s))
    _quick(new.search, *RUNS)


# ---------------------------------------------------------------- the whole import stays out of chat's way
def test_the_app_answers_while_a_huge_note_is_imported(tmp_path):
    from rb_testserver import run_server
    vault = tmp_path / "vault"
    vault.mkdir()
    with run_server(vault) as srv:
        # a page exported as HTML: a code block of spaces (the old tidy() took about 40 s on it in one regex call,
        # holding the GIL) and a long list of empty items (a search over the whole note per item)
        body = ("<html><body><pre>" + " " * 60000 + "x</pre><ul>" + "<li></li>" * 30000 + "</ul>"
                "<p>" + "1" * 50000 + " [[" * 20000 + "</p></body></html>").encode()
        boundary = "rbboundary"
        data = (f"--{boundary}\r\nContent-Disposition: form-data; name=\"files\"; filename=\"huge.html\"\r\n"
                "Content-Type: text/html\r\n\r\n").encode() + body + f"\r\n--{boundary}--\r\n".encode()
        done: dict = {}

        def upload():
            req = urllib.request.Request(srv.base + "/api/import/notes", data=data, method="POST",
                                         headers={"Content-Type": f"multipart/form-data; boundary={boundary}"})
            t = time.perf_counter()
            with urllib.request.urlopen(req, timeout=120) as r:
                done["status"], done["took"] = r.status, time.perf_counter() - t

        th = threading.Thread(target=upload)
        th.start()
        worst = 0.0
        while th.is_alive():
            t = time.perf_counter()
            with urllib.request.urlopen(srv.base + "/api/heartbeat", timeout=30) as r:
                assert r.status == 200
            worst = max(worst, time.perf_counter() - t)
            time.sleep(0.05)
        th.join()
        assert done.get("status") == 201, done
        assert worst < 2.0, f"the app took {worst:.1f} s to answer during the import"


# ---------------------------------------------------------------- helpers
def _same(a, b, s):
    assert a == b, f"differs on {s!r}: {a!r} != {b!r}"


def _groups(m):
    return None if m is None else (m.span(), m.groups())


def _span(m):
    return None if m is None else (m.span(), m.groups())


# ---------------------------------------------------------------- what else reads a text from outside: a chat, a paper,
# somebody's library zip, a page of the web. (The rewritten ones gave the same as before on every file of this repository
# and 40,000 made texts; the ordinary samples below keep that.)
def _walls():
    from research_brain import (bibexport, cards, cite, citecheck, deepsearch, figcaptions, figpdf, finder, formats, intent,
                                libctx, metadata, noteimport, paperlink, pdfvision, refexplorer, slides_chart, slides_convert, slides_lint,
                                slides_math, slidetype, storage_api, texplain, zotero)
    from research_brain.agents import research
    lines, spaces, tags = "a" + "\n" * BIG + "b", "a" + " " * BIG + "b", "<" * BIG
    return {
        "slides: math never closed": lambda: slides_math.canonical("\\(" * (BIG // 2)),
        "slides: display math never closed": lambda: slides_math.canonical("\\[" * (BIG // 2)),
        "math as text": lambda: texplain.plain("\\(" * (BIG // 2)),
        "math as text, spaces": lambda: texplain.plain("$a" + " " * BIG + "b$"),
        "where a paper is cited": lambda: refexplorer.citation_context(lines, title="Sheaths in argon", authors=["A. Smith"], year=2001),
        "its numbered references": lambda: refexplorer._find_bib_number("[1] a" + lines, "smith", "2001", "Sheaths"),
        "a paper's captions": lambda: libctx.read(lines, part="captions"),
        "a paper's methods": lambda: libctx.read(lines, part="methods"),
        "a paper's headings": lambda: libctx.headings(lines),
        "the AI's requests": lambda: libctx.strip_markers("[[" + spaces),
        "a paper for deep research": lambda: deepsearch._clip(lines),
        "an article from the browser": lambda: storage_api._clean_text(spaces, "pdf"),
        "a Zotero note": lambda: zotero.html_to_markdown("<p>" + "a" + "&#32;" * (BIG // 5) + "b"),
        "a Zotero note's title": lambda: zotero._frag_title({"quote": "", "comment": "[" * BIG, "note": 1, "page_label": ""}),
        "tags": lambda: textscan.no_tags(tags),
        "a note's title": lambda: noteimport.text_note("a.md", "# " + spaces + " #"),
        "what the AI asks to read": lambda: (libctx.READ_RE.search("[[read: " + spaces), libctx.MORE_RE.search("[[search: " + spaces),
                                             pdfvision.SHOW_RE.search("[[show: " + spaces)),
        "an HTML note's title": lambda: noteimport._html_title("<title" * (BIG // 6)),
        "a page's tags": lambda: paperlink.from_page("<meta " * (BIG // 6)),
        "an arXiv id": lambda: cite._ARXIV_IN_TEXT.search("arxiv" * (BIG // 5)),
        "a citation's text": lambda: cite.html_to_text(tags),
        "an author": lambda: metadata.clean_markup("[" * BIG),
        "a reference's title": lambda: bibexport._title_protector("A " + ")" * BIG + "a")(")" * BIG + "a"),
        "a line of a web answer": lambda: finder._clean_line("[" * BIG),
        "a quote's numbers": lambda: cards.numbers_in("1" + spaces),
        "a reply in a fence": lambda: (cards._FENCE.search("```" + spaces), research._FENCE.search("```" + spaces)),
        "code in an answer": lambda: citecheck._blank_code("`" * BIG),
        "a table in an answer": lambda: intent.TABLE_LINE.search(lines),
        "tables for a slide": lambda: slides_convert._TABLE.search("|a|\n" + spaces),
        "figure blocks": lambda: formats._FENCE.sub("", "```" + spaces),
        "captions of figures": lambda: (figcaptions.number("```" + spaces), figcaptions.caption_of("svg", "<!-- caption" + spaces),
                                        figcaptions.caption_of("mermaid", "%% caption: a" + spaces)),
        "a chart's values": lambda: slides_chart._NUM and slides_chart._seq_key("." * BIG + "a"),
        "a slide's title": lambda: slides_lint._key(spaces),
        "a style in words": lambda: slidetype._clauses(spaces),
        "a drawing's numbers": lambda: (figpdf._length("1" * BIG + "x"), figpdf._transform("scale(" * (BIG // 6))),
        "a JSON answer": lambda: textscan.json_object("{" * BIG),
    }


@pytest.mark.parametrize("what", list(_walls()))
def test_a_wall_of_one_thing_does_not_hold_the_app(what):
    t = time.perf_counter()
    _walls()[what]()
    assert time.perf_counter() - t < 5


def test_a_notes_title_is_its_first_heading():
    from research_brain import noteimport
    for text, title, body in (("# Runs ##\n\n\n    code\n", "Runs", "    code\n"), ("#\n\nLate\n\nx", "Late", "x\n"), ("# C#\nx", "C", "x\n"),
                              ("# a # b #\n", "a # b", ""), ("# ##\nx", "##", "x\n"), ("# One\n \n# Two", "One", "# Two\n")):
        got = noteimport.text_note("f.md", text)
        assert (got["title"], got["body"]) == (title, body), text


def test_the_maths_in_a_text_is_found_the_same():
    from research_brain import slides_math, texplain
    toks = ["\\(", "\\)", "\\[", "\\]", "$", "$$", "x", "5", " ", "\n", "\\", "a_1"]
    for rx in (slides_math._SPAN, texplain._MATH):
        _fuzz(toks, lambda s: _same([(m.span(), next(g for g in m.groups() if g is not None)) for m in rx.finditer(s)],
                                    [(m.span(), latex) for m, _kind, latex in textscan.math_spans(rx, s)], s))


def test_what_a_paper_is_read_for_is_found_the_same():
    from research_brain import deepsearch, libctx, refexplorer
    text = ("[[page 1]]\nA paper\n\n  1. Introduction\n\nWords [3].\n\n\n2. Experimental methods and procedures \n\nA probe.\n\n"
            "Fig. 1. The chamber,\nseen from above.\n\nTable 2: Rates\n\n[[page 2]]\nIV. RESULTS\nMore.\n\n \n REFERENCES \n\n"
            "[1] B. Lee, 1999.\n\n[2] A. Smith, Sheaths in\nargon, 2001.\n")
    assert libctx.headings(text) == [(1, "1. Introduction"), (1, "2. Experimental methods and procedures"), (2, "IV. RESULTS")]
    assert libctx.read(text, part="captions") == ("figure captions", "Fig. 1. The chamber,\nseen from above.\n\nTable 2: Rates")
    where, got = libctx.read(text, part="methods")
    assert where == "methods (from p. 1)" and got.startswith("2. Experimental methods and procedures")
    m = refexplorer._REF_HEADING.search(text)
    assert m.group(0).strip() == "REFERENCES"
    assert refexplorer._find_bib_number(text[m.start():], "smith", "2001", "Sheaths in argon") == 2
    assert deepsearch._clip("x " * 300 + "\n\nReferences\n[1] a") == "x " * 300
