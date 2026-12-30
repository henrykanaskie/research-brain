"""Passage-level retrieval for "Ask your library".

Whole-note vectors are good for "which papers are about X" but miss "what does eq. 12 on page 9
say". This module splits every paper's extracted text (vault/text/<id>.txt) into ~800-character
passages on paragraph boundaries, each tagged with its PDF page from the `[[page N]]` markers, and
also chunks each note's own writing: abstract, summary, notes, and a fragment's quote + note (page
from the fragment). Passages are embedded with the app's Embedder: the sentence-transformers model
when installed, else a TF-IDF vectorizer fitted over the passages themselves (separate from the
whole-note one).

Cache (derived, safe to delete): vault/.index/chunks-<embedder>.json holds each note's key (a hash
of its text fields + the text file's size/mtime) and its passages; chunks-<embedder>.npy holds the
passage vectors (sentence-transformers only; TF-IDF is refitted in memory, which takes well under a
second even for a large library). Only notes whose key changed are re-chunked and re-embedded.
"""
from __future__ import annotations

from . import applog, fsio

import hashlib
import json
import re
import threading
from pathlib import Path

import numpy as np

from .textvec import CountVectorizer, Seen, TfidfVectorizer

CHUNK_CHARS = 800
MAX_CHUNK_CHARS = 1100        # a single paragraph longer than this is split at sentence ends
MIN_CHUNK_CHARS = 40          # drop page furniture like a lone running header or page number
PAGE_RE = re.compile(r"\[\[page (\d+)\]\]")
# Linked HTML articles (saved by the browser extension without a PDF) mark headings instead of pages:
# [[section 3.2 Results]]. Passages under one carry its label, so citations read "§3.2".
MARKER_RE = re.compile(r"\[\[(page \d+|section [^\[\]\n]{1,200})\]\]")
SECTION_NUM_RES = (re.compile(r"^(\d{1,3}(?:\.\d{1,3})*)\.?(?=\s|$)"),              # 3.2 Results, 4. Discussion
                   re.compile(r"^([A-Z](?:\.\d{1,3})+)\.?(?=\s|$)"),                  # A.1 Proofs
                   re.compile(r"^(?:Appendix|Section|Sec\.)\s+([A-Z0-9](?:\.\d{1,3})*)\b"),  # Appendix B
                   re.compile(r"^([IVX]{1,6})\.\s"))                                   # III. Results (IEEE)
SENT_RE = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9(\[$])")

CHUNK_VERSION = "4"  # bump when chunk_note's output changes: cached passages of unchanged notes are re-made

# ---------------------------------------------------------------- cleaning extracted text
# Some publishers' fonts (AIP, Elsevier math) come out of PDF extraction as control characters: AIP sets "(" and
# ")" as \x01, so "(Received 23 August 2005)" reads "\x01Received 23 August 2005\x01". Each paper's font maps the
# others differently (a Greek letter in one, a bracket in the next), so only \x01 is mapped back, by its place; the
# rest become a space (invisible garbage in what the AI reads, and a word joiner for search).
_CTRL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")
_OPEN = re.compile(r"(?:(?<=^)|(?<=[\s(\[{,;:]))\x01(?=[\w$\\])")


def clean_text(text: str) -> str:
    """Extracted text with publisher control characters made readable (see above). Markers are untouched."""
    if not text or not _CTRL.search(text):
        return text or ""
    t = _OPEN.sub("(", text)
    t = re.sub(r"(?<=[\w.\]\)%'’])\x01", ")", t)
    return _CTRL.sub(" ", t)


# A reference-list passage: several years and several journal abbreviations or "et al." close together. Tables of
# earlier measurements match too, so it is only used in a paper's last part (see ChunkIndex._build_papers).
_YEAR = re.compile(r"(?<!\d)(?:1[89]\d\d|20[0-3]\d)(?!\d)")
_JOURNAL = re.compile(r"\bet al\b|\b(?:Phys|Rev|Lett|Proc|Chem|Astrophys|Sci|Technol|Plasmas?|At|Mol|Opt|Appl|Spectrosc|"
                      r"Quant|Radiat|Transf|Nucl|Instrum|Methods|Fusion|Res|Commun|Comput|Ser|Soc|Jpn|Eur|Acad|Nat)\.")


def _is_references(text: str) -> bool:
    y, j = len(_YEAR.findall(text)), len(_JOURNAL.findall(text))
    return y >= 3 and j >= 3 and (y + j) * 1000 / max(1, len(text)) >= 8


# ---------------------------------------------------------------- what a question asks for
# Field abbreviations a researcher types either way: the query gains the other spelling, so "EELS" finds a paper
# that says "electron energy-loss", and the reverse. (Lower case; matched as whole words.)
ACRONYMS = {
    "eels": "electron energy loss spectroscopy",
    "dcs": "differential cross section",
    "ics": "integral cross section",
    "crm": "collisional radiative model",
    "cr model": "collisional radiative model",
    "oes": "optical emission spectroscopy",
    "lif": "laser induced fluorescence",
    "bsr": "b-spline r-matrix",
    "ccc": "convergent close coupling",
    "rmps": "r-matrix with pseudostates",
    "dw": "distorted wave",
    "dwba": "distorted wave born approximation",
    "eedf": "electron energy distribution function",
    "eepf": "electron energy probability function",
    "ml": "machine learning",
    "nn": "neural network",
    "pinn": "physics informed neural network",
    "gsa": "global sensitivity analysis",
    "uq": "uncertainty quantification",
    "fac": "flexible atomic code",
    "lxcat": "lxcat database cross sections",
    "bolsig": "boltzmann solver",
    "bolsig+": "boltzmann solver",
}
_ACRO_RE = re.compile(r"(?<![\w+])(" + "|".join(sorted(map(re.escape, ACRONYMS), key=len, reverse=True)) + r")(?![\w+])", re.I)
_LONG = {v: k for k, v in ACRONYMS.items()}
_LONG_RE = re.compile(r"\b(" + "|".join(sorted((re.escape(v).replace(r"\ ", r"[\s-]+").replace(r"\-", r"[\s-]+")
                                                for v in _LONG), key=len, reverse=True)) + r")\b", re.I)
# "Fig. 3", "figure 2", "Table 1", "Chiu's Fig. 1"
FIG_REF_RE = re.compile(r"\b(fig(?:ure)?s?|tab(?:le)?s?)\.?\s*(\d{1,3})\b", re.I)


_TITLE_STOP = frozenset("a an and are as at be by for from in into is of on or the to with via its their using toward "
                        "towards new study paper part i ii iii iv".split())


def _title_words(t: str) -> list[str]:
    return [w for w in re.findall(r"[a-z0-9]+", (t or "").lower()) if w not in _TITLE_STOP and len(w) > 1]


def _names(names: dict | None, ql: str, qw: set) -> bool:
    """Whether a question names this paper: one of its authors' surnames as a word ("Khakoo's", "Chiu 2006"), most
    of its title's words, or four of them in a row. Sharing a few topic words ("emission cross sections") is not
    naming it."""
    if not names:
        return False
    for sur in names.get("authors") or []:
        if re.search(r"(?<![a-z])" + re.escape(sur) + r"(?![a-z])", ql):
            return True
    tw = names.get("title") or []
    if len(tw) >= 2 and len(set(tw) & qw) / len(set(tw)) >= 0.6:
        return True
    for i in range(len(tw) - 3):
        if re.search(r"\b" + r"\W+(?:\w+\W+){0,2}?".join(map(re.escape, tw[i:i + 4])) + r"\b", ql):
            return True
    return False


def expand_query(query: str) -> str:
    """The query with the other spelling of any field abbreviation in it (see ACRONYMS)."""
    q = query or ""
    extra = []
    for m in _ACRO_RE.finditer(q):
        extra.append(ACRONYMS[m.group(1).lower()])
    for m in _LONG_RE.finditer(q):
        key = re.sub(r"[\s-]+", " ", m.group(1).lower())
        for long, short in _LONG.items():
            if re.sub(r"[\s-]+", " ", long) == key:
                extra.append(short)
    extra = [e for e in dict.fromkeys(extra) if e.lower() not in q.lower()]
    return f"{q} {' '.join(extra)}" if extra else q


# How papers actually write a method an abbreviation names (phrase matching in papers_for): Khakoo's EELS paper
# never says "EELS", it says "energy-loss spectra". Used both ways: a description in any of the forms finds the rest.
METHOD_FORMS = {
    "eels": ["eels", "electron energy loss", "energy loss spectra", "energy loss spectrum", "energy loss spectrometer",
             "energy loss spectroscopy"],
    "dcs": ["dcs", "differential cross section"],
    "ics": ["ics", "integral cross section"],
    "oes": ["oes", "optical emission spectroscopy", "optical emission"],
    "lif": ["lif", "laser induced fluorescence"],
    "crm": ["crm", "collisional radiative model", "cr model"],
    "bsr": ["bsr", "b-spline r-matrix"],
    "ccc": ["ccc", "convergent close coupling", "close coupling"],
    "dw": ["distorted wave", "dwba"],
    "uq": ["uncertainty quantification", "uncertainties"],
    "swarm": ["swarm", "transport coefficients"],
    "ml": ["machine learning", "neural network", "deep learning"],
}
_FORM_RE = [(k, [re.compile(r"(?<![a-z0-9])" + r"[\s-]+".join(map(re.escape, re.split(r"[\s-]+", f))) + r"(?![a-z0-9])")
                 for f in forms]) for k, forms in METHOD_FORMS.items()]


_DESC_STOP = frozenset("the a an this that one paper papers article study work report measurement measurements "
                       "of on about for by from with in using our your my his her their which where".split())


def _method_phrases(description: str) -> list[str]:
    """The phrase a description names a paper by ("the EELS paper" -> EELS; "the optical emission paper" -> optical
    emission) and its other spellings (ACRONYMS and METHOD_FORMS both ways), normalised (_norm) for _count."""
    words = [w for w in re.findall(r"[a-z0-9+]+(?:-[a-z0-9]+)*", (description or "").lower()) if w not in _DESC_STOP]
    if not words or len(words) > 6:
        return []
    phrase = " ".join(words)
    forms = {phrase}
    if len(words) >= 3:  # "deep learning cross section": its two-word parts too
        forms.update(" ".join(words[i:i + 2]) for i in range(len(words) - 1))
    for m in _ACRO_RE.finditer(phrase):
        forms.add(ACRONYMS[m.group(1).lower()])
    for long, short in _LONG.items():
        if re.sub(r"[\s-]+", " ", long) in re.sub(r"[\s-]+", " ", phrase):
            forms.add(short)
    for _, res in _FORM_RE:  # a known method in any of its spellings: all of them
        if any(r.search(phrase) for r in res):
            forms.update(f for k2, fs in METHOD_FORMS.items() if any(r.search(phrase) for r in dict(_FORM_RE)[k2]) for f in fs)
    out = []
    for f in forms:
        f = _norm(f).strip()
        if len(f) >= 3 and f not in out:
            out.append(f)
    return out


_NORM_RE = re.compile(r"[^a-z0-9+]+")


def _norm(text: str) -> str:
    """Lower case, every run of punctuation, hyphens and spaces one space, padded: phrases are then counted with
    str.count(" energy loss spectra "), fast on a whole library."""
    return " " + _NORM_RE.sub(" ", (text or "").lower()).strip() + " "


def _count(doc: str, form: str) -> int:
    """Occurrences of a normalised phrase in a normalised text, the plural too."""
    return doc.count(f" {form} ") + doc.count(f" {form}s ") + (doc.count(f" {form}es ") if form[-1] in "sxh" else 0)


# "the EELS paper", "that optical emission study", "the differential cross sections paper" inside a question
_DESCRIBED_RE = re.compile(r"\b(?:the|that|this)\s+((?:[\w+]+(?:-[\w+]+)*\s+){1,5}?)(?:paper|article|study|work|"
                           r"measurement|experiment|review)s?\b", re.I)


def described_refs(query: str) -> list[str]:
    """The descriptions a question names papers by ("the EELS paper" -> "EELS")."""
    out = []
    for m in _DESCRIBED_RE.finditer(query or ""):
        d = m.group(1).strip()
        if _method_phrases(d):
            out.append(d)
    return list(dict.fromkeys(out))


def figure_refs(query: str) -> list[tuple[str, str]]:
    """[("fig"|"table", "3")] the figures and tables a question names."""
    out = []
    for m in FIG_REF_RE.finditer(query or ""):
        out.append(("table" if m.group(1).lower().startswith("tab") else "fig", m.group(2)))
    return list(dict.fromkeys(out))


def caption_re(kind: str, num: str) -> re.Pattern:
    """A figure's or table's caption (not a mention in running text): at the start of a line or a passage,
    "FIG. 3.", "Figure 3:", "Fig. 3 ", "TABLE 3." """
    word = r"(?:FIG(?:URE)?\.?|Fig(?:ure)?\.?|figure)" if kind == "fig" else r"(?:TABLE|Table|Tab\.)"
    return re.compile(r"(?:^|\n)\s*" + word + r"\s*" + re.escape(num) + r"(?![\d.]\d)\s*[.:|\-–]?\s")


# ---------------------------------------------------------------- splitting
# a line break and the spaces around it. A match starts where its spaces start ((?<![ \t])), or at the break after
# a match that ended in spaces: "[ \t]*" tried from every space of a long run was quadratic. Same matches.
_LINE_BREAK = re.compile(r"(?<![ \t])[ \t]*\n[ \t]*|\n[ \t]*")

def _split_long(p: str, size: int = CHUNK_CHARS) -> list[str]:
    """Split one over-long paragraph at sentence boundaries (hard-cut only as a last resort)."""
    out, cur = [], ""
    for s in SENT_RE.split(p):
        while len(s) > MAX_CHUNK_CHARS:
            cut = s.rfind(" ", 0, size)
            cut = cut if cut > size // 2 else size
            if cur:
                out.append(cur)
                cur = ""
            out.append(s[:cut].strip())
            s = s[cut:].strip()
        if cur and len(cur) + 1 + len(s) > size:
            out.append(cur)
            cur = s
        else:
            cur = f"{cur} {s}" if cur else s
    if cur.strip():
        out.append(cur)
    return out


def split_text(text: str, size: int = CHUNK_CHARS) -> list[str]:
    """Greedy-pack paragraphs ("\\n\\n"-separated) into chunks of about `size` characters."""
    paras = [_LINE_BREAK.sub(" ", p).strip() for p in re.split(r"\n\s*\n", text or "")]
    out, cur = [], ""
    for p in paras:
        if not p:
            continue
        pieces = _split_long(p, size) if len(p) > MAX_CHUNK_CHARS else [p]
        for piece in pieces:
            if cur and len(cur) + 2 + len(piece) > size:
                out.append(cur)
                cur = piece
            else:
                cur = f"{cur}\n\n{piece}" if cur else piece
    if cur.strip():
        out.append(cur)
    return [c for c in out if len(c.strip()) >= MIN_CHUNK_CHARS or len(out) == 1]


def split_pages(fulltext: str) -> list[tuple[int | None, str]]:
    """[(page, page_text)] from text with `[[page N]]` markers. Text before the first marker (or text
    with no markers at all) gets page None."""
    parts = PAGE_RE.split(fulltext or "")
    out: list[tuple[int | None, str]] = []
    if parts[0].strip():
        out.append((None, parts[0]))
    for i in range(1, len(parts) - 1, 2):
        out.append((int(parts[i]), parts[i + 1]))
    return out


def section_label(title: str, max_len: int = 32) -> str:
    """How a section is cited: its number when the heading has one ("3.2 Results" -> "3.2", "Appendix A" stays
    a title), else the heading itself, shortened ("Materials and methods")."""
    t = " ".join((title or "").split())
    for rx in SECTION_NUM_RES:
        m = rx.match(t)
        if m:
            return m.group(1)
    if len(t) > max_len:
        t = t[:max_len].rsplit(" ", 1)[0].rstrip(",;:.-") + "…"
    return t


def split_sections(fulltext: str) -> list[tuple[int | None, str | None, str]]:
    """[(page, section title, text)] from text with `[[page N]]` and/or `[[section Title]]` markers.
    A section heading carries over a page break (PDF text has pages only; HTML text has sections only)."""
    parts = MARKER_RE.split(fulltext or "")
    out: list[tuple[int | None, str | None, str]] = []
    page: int | None = None
    sec: str | None = None
    if parts[0].strip():
        out.append((None, None, parts[0]))
    for i in range(1, len(parts) - 1, 2):
        m = parts[i]
        if m.startswith("page "):
            page = int(m[5:])
        else:
            sec = " ".join(m[8:].split()) or None
        out.append((page, sec, parts[i + 1]))
    return out


def passage_where(p: dict) -> str:
    """How a passage is cited after its [[id]]: ' p. 4', ' §3.2', ' §"Results"', or ''."""
    if p.get("page"):
        return f" p. {p['page']}"
    sec = p.get("section") or ""
    if not sec:
        return ""
    return f" §{sec}" if re.fullmatch(r"[A-Z0-9]+(?:\.\d+)*", sec) else f' §"{sec}"'


def strip_markers(text: str) -> str:
    """The text without [[page N]] / [[section …]] markers."""
    return MARKER_RE.sub("", text or "")


def _details(note: dict, title: str) -> dict:
    """A paper's details row: who wrote it, when, where. Searchable ("Khakoo's paper", "Chiu 2006") but sent as a
    passage only for a paper with nothing else; otherwise it lifts the paper's own passages (ChunkIndex._lift)."""
    authors = ", ".join(str(a) for a in (note.get("authors") or [])[:12])
    bits = [title, authors, str(note.get("year") or ""), note.get("venue") or ""]
    if re.search(r"\w-\w", title):  # "Krypton-Propelled": search splits words on spaces, not hyphens
        bits.append(re.sub(r"(?<=\w)-(?=\w)", " ", title))
    surnames = []
    for a in (note.get("authors") or [])[:12]:
        a = str(a).strip()
        w = a.split(",")[0] if "," in a else (re.findall(r"[A-Za-zÀ-ɏ'’-]+", a) or [""])[-1]
        if len(w) >= 4:
            surnames.append(w.lower())
    return {"page": None, "src": "details", "text": ". ".join(b for b in bits if b),
            "names": {"title": _title_words(title), "authors": surnames}}


def chunk_note(note: dict, fulltext: str = "") -> list[dict]:
    """Passages for one note: [{"page": int|None, "src": "text"|"abstract"|"summary"|"notes"|"fragment",
    "text": str, "section"?: str, "section_title"?: str}]. Paper text chunks never cross a page or section
    boundary, so every passage has one page (PDF text) or one section (a linked HTML article: `section` is
    the citation label such as "3.2", `section_title` the full heading)."""
    out: list[dict] = []
    title = note.get("title") or ""
    if note.get("type") == "fragment":
        parts = []
        if note.get("quote"):
            parts.append(f"Quoted passage: {note['quote'].strip()}")
        if note.get("body"):
            parts.append(f"Student's note: {note['body'].strip()}")
        text = "\n\n".join(parts) or title
        for c in split_text(text):
            out.append({"page": note.get("page"), "src": "fragment", "text": c})
        return out
    fulltext = clean_text(fulltext)
    for key, src, label in (("abstract", "abstract", "Abstract"), ("summary", "summary", "Student's summary"),
                            ("body", "notes", "Student's notes")):
        val = (note.get(key) or "").strip()
        if val:
            for c in split_text(val):
                out.append({"page": None, "src": src, "text": f"{label}: {c}"})
    if "[[section " not in (fulltext or ""):
        for page, ptext in split_pages(fulltext):
            for c in split_text(ptext):
                out.append({"page": page, "src": "text", "text": c})
        if note.get("type") == "paper":  # last, so a paper's passages keep their order (see _details)
            out.append(_details(note, title))
        return out
    for page, sec, ptext in split_sections(fulltext):
        for c in split_text(ptext):
            row = {"page": page, "src": "text", "text": c}
            if sec:
                row["section"] = section_label(sec)
                row["section_title"] = sec[:200]
            out.append(row)
    if note.get("type") == "paper":
        out.append(_details(note, title))
    return out


def _note_key(note: dict, text_path: Path | None) -> str:
    h = hashlib.sha1()
    h.update(f"v{CHUNK_VERSION}\x01".encode())
    for k in ("type", "title", "abstract", "summary", "body", "quote", "page", "authors", "year", "venue"):
        h.update(f"{k}\x00{note.get(k) or ''}\x01".encode())
    if text_path is not None:
        try:
            st = text_path.stat()
            h.update(f"text\x00{st.st_size}:{st.st_mtime_ns}".encode())
        except OSError:
            pass
    return h.hexdigest()


# ---------------------------------------------------------------- index
RRF_K = 60          # standard reciprocal-rank-fusion constant
RRF_DEPTH = 100     # how deep each ranking contributes
DESCRIBED_LEAD = 0.15  # "the X paper": the best paper goes first when this far ahead (papers_for lead)
PAPERS_FOR_HALF = 6.0  # papers_for: the weighted phrase evidence that scores 0.5
SOFT_LIFT = 0.5     # how much a paper's details score lifts each of its passages
NAMED_TOP = 20      # how high a named paper's details row must rank to lift its best passage (see _lift)
BM25_TOKENS = r"(?u)\\?[A-Za-z0-9][A-Za-z0-9_.\-]*[A-Za-z0-9]|\\?[A-Za-z0-9]"


class ChunkIndex:
    """Passage vectors for the whole library, refreshed incrementally on each search."""

    def __init__(self, store, embedder):
        self.store = store
        self.embedder = embedder
        self.lock = threading.Lock()
        self._kind = None
        self._notes: dict[str, dict] = {}        # nid -> {"h": key, "chunks": [...]}
        self._rows: list[tuple[str, int]] = []   # (nid, chunk index) per matrix row
        self._m: np.ndarray | None = None
        self._tfidf = None
        self._sig = None
        self._seen = Seen(), Seen()  # each passage's words, for the two below
        self._bm25 = None   # (CountVectorizer, doc×term BM25 weight matrix: textvec.Rows)
        self._made: dict[tuple[str, str], tuple] = {}  # (paper id, key of its passages) -> its words in _papers
        self._papers = None  # (paper ids, TfidfVectorizer, paper×term matrix): what each paper itself is about

    # ---- cache files
    def _files(self, kind: str) -> tuple[Path, Path]:
        safe = kind.replace(":", "_").replace("/", "_")
        d = Path(self.store.index_dir)
        return d / f"chunks-{safe}.json", d / f"chunks-{safe}.npy"

    def _load(self, kind: str) -> None:
        self._kind, self._notes, self._rows, self._m, self._tfidf, self._sig = kind, {}, [], None, None, None
        jf, nf = self._files(kind)
        try:
            data = json.loads(jf.read_text(encoding="utf-8"))
            notes, rows = data.get("notes") or {}, [tuple(r) for r in data.get("rows") or []]
            m = np.load(nf) if kind != "tfidf" and nf.exists() else None
            if kind != "tfidf" and (m is None or m.shape[0] != len(rows)):
                return  # inconsistent cache: rebuild
            self._notes, self._rows, self._m = notes, rows, m
        except (OSError, ValueError, json.JSONDecodeError):
            pass

    def _save(self) -> None:
        jf, nf = self._files(self._kind)
        tmp = jf.with_suffix(".tmp")
        tmp.write_text(json.dumps({"notes": self._notes, "rows": self._rows}, ensure_ascii=False), encoding="utf-8", newline="\n")
        fsio.replace(tmp, jf)
        if self._kind != "tfidf" and self._m is not None:
            tmpn = nf.with_name(nf.stem + ".tmp.npy")
            np.save(tmpn, self._m.astype(np.float32))
            from . import fsio as _fsio  # Windows: retried while a scanner or sync client holds the file
            _fsio.replace(tmpn, nf)

    # ---- embedding
    def _encode(self, texts: list[str]) -> np.ndarray:
        model = self.embedder._load_model()
        v = model.encode(texts, normalize_embeddings=True, show_progress_bar=False, batch_size=32)
        return np.asarray(v, dtype=np.float32)

    def _fit_tfidf(self, texts: list[str]):
        vec = TfidfVectorizer(stop_words="english", sublinear_tf=True, ngram_range=(1, 2), min_df=1,
                              max_df=0.9 if len(texts) > 20 else 1.0, seen=self._seen[0])
        try:
            m = vec.fit_transform(texts)
        except ValueError:
            return None, None
        return vec, m  # sparse, rows L2-normalised

    # ---- refresh
    def refresh(self, notes: list[dict] | None = None) -> None:
        notes = self.store.all() if notes is None else notes
        kind = self.embedder.kind
        with self.lock:
            if kind != self._kind:
                self._load(kind)
            want: dict[str, tuple[str, dict, Path | None]] = {}
            for n in notes:
                if n.get("type") == "question":
                    continue  # open questions are the user's private ideas, not sources (app/questions.py)
                tp = None
                if n["type"] != "fragment":
                    try:
                        tp = self.store.text_path(n["id"])
                    except KeyError:
                        tp = None
                want[n["id"]] = (_note_key(n, tp), n, tp)
            sig = tuple(sorted((i, k) for i, (k, _, _) in want.items()))
            if sig == self._sig and (self._m is not None or self._tfidf is not None or not self._rows):
                return
            old_rows = {r: i for i, r in enumerate(self._rows)}
            rechunked: set[str] = set()
            for nid, (key, n, tp) in want.items():
                cur = self._notes.get(nid)
                if cur and cur.get("h") == key:
                    continue
                full = ""
                if tp is not None and tp.exists():
                    full = tp.read_text(encoding="utf-8", errors="ignore")
                self._notes[nid] = {"h": key, "chunks": chunk_note(n, full)}
                rechunked.add(nid)
            removed = set(self._notes) - set(want)
            for stale in removed:
                del self._notes[stale]
            changed = bool(rechunked or removed)
            rows = [(nid, k) for nid in sorted(self._notes) for k in range(len(self._notes[nid]["chunks"]))]
            if kind == "tfidf":
                texts = [self._notes[nid]["chunks"][k]["text"] for nid, k in rows]
                # fitted on the passages alone, the details rows placed in that space after: the absolute cosines
                # ("sim") stay what thresholds were set for (open-question matching, app/questions.py)
                fit = [t for (nid, k), t in zip(rows, texts) if self._notes[nid]["chunks"][k]["src"] != "details"]
                self._tfidf, self._m = (self._fit_tfidf(fit) if fit else (None, None))
                if self._tfidf is not None and len(fit) != len(texts):
                    self._m = self._tfidf.transform(texts)
            else:
                # reuse cached vectors of untouched notes; embed only passages of re-chunked notes
                vecs: list[np.ndarray | None] = []
                todo: list[int] = []
                for i, (nid, k) in enumerate(rows):
                    j = old_rows.get((nid, k)) if nid not in rechunked and self._m is not None else None
                    vecs.append(self._m[j] if j is not None else None)
                    if j is None:
                        todo.append(i)
                dim = self._m.shape[1] if self._m is not None and self._m.ndim == 2 else 1
                if todo:
                    enc = self._encode([self._notes[rows[i][0]]["chunks"][rows[i][1]]["text"] for i in todo])
                    for i, v in zip(todo, enc):
                        vecs[i] = v
                    dim = enc.shape[1]
                self._m = np.vstack(vecs).astype(np.float32) if vecs else np.zeros((0, dim), np.float32)
            self._rows = rows
            self._sig = sig
            self._bm25 = self._build_bm25([self._notes[nid]["chunks"][k]["text"] for nid, k in rows], self._seen[1]) if rows else None
            self._papers = self._build_papers()
            if changed:
                try:
                    self._save()
                except OSError as e:
                    print(f"[research_brain] couldn't save passage index: {applog.why(e)}")

    # ---- lexical side of hybrid retrieval
    @staticmethod
    def _build_bm25(texts: list[str], seen: Seen | None = None, k1: float = 1.5, b: float = 0.75):
        """BM25 term weights per chunk. Tokens keep numbers, decimals, subscripts and LaTeX commands
        ("811.3", "kr", "t_e", "\\nabla"), which embeddings blur and researchers search by."""
        vec = CountVectorizer(lowercase=True, token_pattern=BM25_TOKENS, stop_words="english", seen=seen)
        try:
            tf = vec.fit_transform(texts)
        except ValueError:
            return None
        tf.data = tf.data.astype(np.float32)
        n = tf.shape[0]
        dl = tf.row_sums()
        avgdl = float(dl.mean()) or 1.0
        df = np.bincount(tf.indices, minlength=tf.shape[1])
        idf = np.log(1 + (n - df + 0.5) / (df + 0.5)).astype(np.float32)
        rows = np.repeat(np.arange(n), np.diff(tf.indptr))
        f = tf.data
        tf.data = idf[tf.indices] * f * (k1 + 1) / (f + k1 * (1 - b + b * dl[rows] / avgdl))
        return vec, tf

    def _bm25_scores(self, query: str) -> np.ndarray | None:
        if not self._bm25:
            return None
        vec, w = self._bm25
        q = vec.transform([query])
        if q.nnz == 0:
            return None
        q.data[:] = 1.0
        return w.dot_row(q)

    def search(self, query: str, k: int = 12, per_note: int = 3, notes: list[dict] | None = None) -> list[dict]:
        """Top passages for `query`, at most `per_note` from any one note (diversity).
        Hybrid: dense (embedding) ranks and BM25 (exact terms) ranks fused with reciprocal rank fusion,
        RRF(d) = sum over rankings of 1 / (60 + rank). Returns [{"id","page","src","text","score","sim"}], best
        first. `notes` limits the results to those notes. The index itself always covers the whole library when
        the store can list it, so callers that hide some notes (private ones from an AI agent) and callers that
        don't (open-question matching) don't make it drop and re-embed passages in turn."""
        allowed = None
        universe = notes
        if notes is not None:
            allowed = {n["id"] for n in notes}
            try:
                full = self.store.all()
                if allowed <= {n["id"] for n in full}:
                    universe = full
            except Exception:
                universe = notes
        try:
            self._refresh_safe(universe)
        except Exception as e:  # e.g. embedding model unavailable offline
            if self.embedder.kind == "tfidf":
                raise
            print(f"[research_brain] passage embedding failed ({applog.why(e)}); falling back to TF-IDF")
            self.embedder.kind = "tfidf"
            self._refresh_safe(universe)
        # ranked with the other spelling of any abbreviation added (expand_query); the absolute cosine reported as
        # "sim" (which thresholds use: open-question matching) is the question's as asked
        raw_query, wide = query, expand_query(query)
        with self.lock:
            if not self._rows or self._m is None:
                return []
            if self._kind == "tfidf":
                if self._tfidf is None:
                    return []
                sims = self._m.dot_row(self._tfidf.transform([raw_query]))
                rank = sims if wide == raw_query else self._m.dot_row(self._tfidf.transform([wide]))
            else:
                qs = self._encode([raw_query] if wide == raw_query else [raw_query, wide])
                sims = self._m @ qs[0]
                rank = sims if len(qs) == 1 else self._m @ qs[1]
            mask = None
            if allowed is not None:
                mask = np.fromiter((nid in allowed for nid, _ in self._rows), dtype=bool, count=len(self._rows))
                sims = np.where(mask, sims, 0.0)
                rank = np.where(mask, rank, 0.0)
            dense = np.where(rank > 0)[0]
            dense = dense[np.argsort(-rank[dense])][:RRF_DEPTH]
            fused = np.zeros(len(self._rows), dtype=np.float32)
            fused[dense] += 1.0 / (RRF_K + 1 + np.arange(len(dense)))
            lex = self._bm25_scores(wide)
            if lex is not None and mask is not None:
                lex = np.where(mask, lex, 0.0)
            if lex is not None:
                hit = np.where(lex > 0)[0]
                hit = hit[np.argsort(-lex[hit])][:RRF_DEPTH]
                fused[hit] += 1.0 / (RRF_K + 1 + np.arange(len(hit)))
            fused = self._lift(fused, raw_query, mask)
            order = np.argsort(-fused, kind="stable")  # ties: a paper's earlier passages (abstract, page 1) first
            out, per = [], {}
            for r in order:
                s = float(fused[r])
                if s <= 0 or len(out) >= k:
                    break
                nid, ci = self._rows[r]
                chs = self._notes[nid]["chunks"]
                # a details row is sent only for a paper that has nothing else (no PDF text, no abstract): then it is
                # how the AI learns the paper is there and what it is
                if (chs[ci]["src"] == "details" and len(chs) > 1) or per.get(nid, 0) >= per_note:
                    continue
                per[nid] = per.get(nid, 0) + 1
                c = self._notes[nid]["chunks"][ci]
                row = {"id": nid, "page": c["page"], "src": c["src"], "text": c["text"], "score": round(s, 4),
                       "sim": round(float(max(0.0, sims[r])), 4)}  # absolute cosine (the fused score is rank-based)
                if c.get("section"):
                    row["section"], row["section_title"] = c["section"], c.get("section_title") or c["section"]
                out.append(row)
            return out

    def _lift(self, fused: np.ndarray, query: str, mask) -> np.ndarray:
        """Two corrections to the fused ranks (called under the lock):
        - a paper's details row (title, authors, year, venue) never comes back itself; its score is added to every
          passage of its paper, so "Khakoo's paper" or "Chiu 2006" brings that paper's passages up;
        - a figure or table the question names ("Chiu's Fig. 1") lifts the passage holding its caption to the top of
          its paper, so the page with the figure is sent, not only pages that mention it."""
        by_note: dict[str, list[int]] = {}
        details: dict[str, int] = {}
        for r, (nid, ci) in enumerate(self._rows):
            by_note.setdefault(nid, []).append(r)
            if self._notes[nid]["chunks"][ci]["src"] == "details":
                details[nid] = r
        out = fused.copy()
        top = set(np.argsort(-fused, kind="stable")[:NAMED_TOP].tolist())
        ql = (query or "").lower()
        qw = set(_title_words(query))
        for nid, r in details.items():
            b = float(fused[r])
            if b > 0:
                rows = by_note[nid]
                out[rows] += b * SOFT_LIFT
                # named outright (its details among the very best rows: an author, a title): the paper's best passage
                # (its abstract or first page when nothing else matched) takes the details row's place
                rest = [x for x in rows if x != r]
                if rest and r in top and _names(self._notes[nid]["chunks"][self._rows[r][1]].get("names"), ql, qw):
                    rep = max(rest, key=lambda x: (out[x], -x))
                    out[rep] = max(out[rep], out[r])
        # "the EELS paper", "the differential cross sections paper": the paper whose own work that is goes first
        # when it clearly leads (papers_for), the next ones are lifted a little
        step = 1.0 / (RRF_K + 1)
        allowed = None if mask is None else {nid for (nid, _), ok in zip(self._rows, mask) if ok}
        for desc in described_refs(query):
            ranked = self._rank_papers(self._papers, desc, allowed, 3)
            for j, p in enumerate(ranked):
                rows = by_note.get(p["id"])
                if not rows:
                    continue
                if j == 0 and p["lead"] >= DESCRIBED_LEAD:
                    rep = max(rows, key=lambda x: (out[x], -x))
                    out[rep] = float(out.max()) + step
                else:
                    out[rows] += step / (j + 1)
        refs = figure_refs(query)
        if refs:
            pats = [caption_re(kind, num) for kind, num in refs]
            for nid, rows in by_note.items():
                best = float(out[rows].max())
                if best <= 0:
                    continue
                for r in rows:
                    ch = self._notes[nid]["chunks"][self._rows[r][1]]
                    if ch["src"] == "text" and any(p.search(ch["text"]) for p in pats):
                        out[r] = best + step
        if mask is not None:
            out = np.where(mask, out, 0.0)
        return out

    # ---- what a paper is itself about ("the EELS paper", "the swarm paper")
    def _build_papers(self):
        """Each paper's own words for papers_for(): (ids, [(title, abstract, body)]) in lower case, the body without
        the reference-list passages of its last part (a paper that cites an EELS measurement is not the EELS paper).
        Called under the lock."""
        ids, docs, made = [], [], {}
        for nid, v in self._notes.items():
            if (nid, v["h"]) in self._made:  # as it was the last time
                made[nid, v["h"]] = self._made[nid, v["h"]]
                ids.append(nid)
                docs.append(made[nid, v["h"]])
                continue
            chs = v["chunks"]
            det = next((c for c in chs if c["src"] == "details"), None)
            if det is None:
                continue  # papers only (notes and fragments have no details row)
            text = [c for c in chs if c["src"] == "text"]
            n = len(text)
            body = "\n".join(c["text"] for i, c in enumerate(text) if not (i >= 0.4 * n and _is_references(c["text"])))
            title = (det.get("names") or {}).get("title") or []
            ids.append(nid)
            docs.append((_norm(" ".join(title)), _norm(" ".join(c["text"] for c in chs if c["src"] == "abstract")),
                         _norm(body)))
            made[nid, v["h"]] = docs[-1]
        self._made = made
        return (ids, docs) if docs else None

    def papers_for(self, description: str, notes: list[dict] | None = None, k: int = 5) -> list[dict]:
        """The papers a description names by what they do ("the EELS paper", "the optical emission paper", "the
        swarm paper", "the R-matrix paper"): the description's phrase and its other spellings (EELS / electron
        energy-loss) counted as phrases in each paper's own title (x5), abstract (x3) and body (reference lists left
        out), saturated BM25-style so a long paper doesn't win by length. [{"id", "score", "lead"}] best first:
        score in [0, 1) (1 - 1/(1 + weighted count)), lead the share of the best score the next paper lacks
        ((s1 - s2) / s1, so 0.5 means twice the next one's). `notes` limits it to those notes."""
        universe = notes
        try:
            if notes is not None and {n["id"] for n in notes} <= {n["id"] for n in self.store.all()}:
                universe = self.store.all()
        except Exception:
            pass
        self._refresh_safe(universe)
        with self.lock:
            snap = self._papers
        return self._rank_papers(snap, description, {n["id"] for n in notes} if notes is not None else None, k)

    @staticmethod
    def _rank_papers(snap, description: str, allowed: set | None, k: int) -> list[dict]:
        """papers_for() on a snapshot of the paper documents (no refresh, no lock). A whole question is read for its
        "the … paper" references first ("…from the differential cross sections paper")."""
        pats = []
        for d in described_refs(description) or [description]:
            pats += [f for f in _method_phrases(d) if f not in pats]
        if not pats or not snap:
            return []
        ids, docs = snap
        avg = sum(len(d[2]) for d in docs) / max(1, len(docs)) or 1.0
        n_docs = len(docs)
        counts = [[(_count(t, f), _count(a, f), _count(b, f)) for t, a, b in docs] for f in pats]
        scores = [0.0] * n_docs
        for per_doc in counts:
            df = sum(1 for c in per_doc if sum(c))
            if not df:
                continue
            # a phrase most papers use ("cross section") names none of them; a rare one ("energy-loss") is decisive
            idf = np.log((n_docs + 1) / (df + 0.5))
            if idf <= 0.3:
                continue
            for i, (t, a, f) in enumerate(per_doc):
                if t or a or f:
                    body = f * 2.2 / (f + 1.2 * (0.25 + 0.75 * len(docs[i][2]) / avg)) if f else 0.0
                    scores[i] += idf * (2.5 * min(t, 1) + 1.0 * min(a, 3) + 1.5 * body)
        raw = []
        for i, w in enumerate(scores):
            if w > 0 and (allowed is None or ids[i] in allowed):
                raw.append((w, ids[i]))
        raw.sort(reverse=True)
        out = []
        for j, (w, nid) in enumerate(raw[:k]):
            nxt = raw[j + 1][0] if j + 1 < len(raw) else 0.0
            out.append({"id": nid, "score": round(w / (w + PAPERS_FOR_HALF), 4), "lead": round((w - nxt) / w, 4)})
        return out

    def figure_page(self, nid: str, kind: str, num: str | int) -> int | None:
        """The page of paper `nid` whose text holds the caption of figure (kind "fig") or table ("table") `num`,
        from the index (call after a search or refresh); None when no caption is found."""
        with self.lock:
            note = self._notes.get(nid)
        if not note:
            return None
        pat = caption_re("table" if str(kind).lower().startswith("tab") else "fig", str(num))
        for ch in note["chunks"]:
            if ch["src"] == "text" and ch.get("page") and pat.search(ch["text"]):
                return ch["page"]
        return None

    def similarity(self, query: str, texts: list[str]) -> list[float]:
        """Cosine similarity of `query` to each of `texts` in the same space as search()'s "sim" (the passage
        TF-IDF vocabulary, or the sentence-transformers model), so one threshold fits both. Local only."""
        if not texts:
            return []
        with self.lock:
            if self._kind == "tfidf" or self.embedder.kind == "tfidf":
                if self._tfidf is None:
                    return [0.0] * len(texts)
                m = self._tfidf.transform([query] + list(texts))
                sims = m[1:].dot_row(m[0:1])
            else:
                v = self._encode([query] + list(texts))
                sims = v[1:] @ v[0]
        return [float(max(0.0, min(1.0, s))) for s in sims]

    def _refresh_safe(self, notes):
        self.refresh(notes)
