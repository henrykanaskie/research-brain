"""PDF → plain text (with page markers) and a best-guess title.

PDFs come from the internet, so parsing one is treated as untrusted work: extract() runs the parser in a
separate, short-lived Python process with a time limit (RB_PDF_TIMEOUT, default 120 s), a CPU limit and,
on Linux, a memory limit (RB_PDF_MAX_MEM_MB, default 2048). A PDF that hangs the parser, loops, or
inflates to gigabytes (a decompression bomb) kills only that process; the import fails with a clear
message and the server carries on. The extracted text is capped at MAX_TEXT_CHARS.
RB_PDF_INPROCESS=1 parses in the server process instead (faster; for debugging).

This file is also the child's entry point (`python -I app/pdftext.py <pdf>`), so it imports only the
standard library at the top.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

TIMEOUT = float(os.environ.get("RB_PDF_TIMEOUT", "120"))
MAX_MEM_MB = int(os.environ.get("RB_PDF_MAX_MEM_MB", "2048"))
MAX_TEXT_CHARS = int(os.environ.get("RB_PDF_MAX_CHARS", str(4_000_000)))


class PdfError(ValueError):
    """The PDF couldn't be read safely (parser crashed, ran out of time or memory)."""


def _limits():  # runs in the child between fork and exec
    try:
        import resource
        cpu = int(TIMEOUT) + 5
        resource.setrlimit(resource.RLIMIT_CPU, (cpu, cpu))
        if sys.platform.startswith("linux") and MAX_MEM_MB > 0:
            mem = MAX_MEM_MB << 20
            resource.setrlimit(resource.RLIMIT_AS, (mem, mem))
        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    except Exception:
        pass


def extract(path: Path, max_pages: int = 80, info: dict | None = None) -> tuple[str, str]:
    """Return (text, metadata_title). Text has '[[page N]]' markers so Claude can cite pages.
    Parses in a sandboxed child process (see the module docstring); raises PdfError if it fails.
    `info`, if given, is filled with identifiers from the PDF's document info and XMP metadata
    ({"xmp_doi", "info_doi", "subject", "xmp_arxiv"}; app/metadata.ids_from_pdf_info reads them)."""
    if os.environ.get("RB_PDF_INPROCESS") == "1":
        return extract_inprocess(path, max_pages, info)
    env = {k: v for k, v in os.environ.items() if not k.startswith("PYTHON")}
    # the child needs the app's own site-packages (pypdfium2, pypdf) but nothing from the current directory
    here = Path(__file__).resolve().parent
    env["RB_PDF_SYS_PATH"] = json.dumps([p for p in sys.path if p and Path(p).is_dir()
                                         and Path(p).resolve() not in (here, here.parent)])
    # Opened from the Windows Start menu the app runs under pythonw.exe, and so does this child: a program with no
    # console may be given no standard output at all. There its answer goes through a file, and no window appears.
    out_file = None
    if os.name == "nt":
        fd, out_file = tempfile.mkstemp(prefix="rb_pdf_", suffix=".json")
        os.close(fd)
        env["RB_PDF_OUT"] = out_file
    try:
        proc = subprocess.run([sys.executable, "-I", str(Path(__file__).resolve()), str(path), str(max_pages)],
                              capture_output=True, timeout=TIMEOUT, env=env, stdin=subprocess.DEVNULL,
                              preexec_fn=_limits if os.name == "posix" else None,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        answer = proc.stdout
        if out_file:
            answer = Path(out_file).read_bytes() or answer
    except subprocess.TimeoutExpired:
        raise PdfError(f"reading it took longer than {int(TIMEOUT)} s")
    except OSError:  # couldn't start a process at all: parse here rather than fail every import
        return extract_inprocess(path, max_pages, info)
    finally:
        if out_file:
            try:
                os.unlink(out_file)
            except OSError:
                pass
    if proc.returncode != 0:
        tail = (proc.stderr or b"").decode("utf-8", "replace").strip().splitlines()[-1:] or [f"exit {proc.returncode}"]
        if proc.returncode < 0 or "MemoryError" in tail[0]:
            raise PdfError("the PDF parser ran out of time or memory")
        if "not been decrypted" in tail[0] or "password" in tail[0].lower():
            raise PdfError("it needs a password. Open it, save a copy without one (print to PDF), and add that")
        raise PdfError(tail[0][:200])
    try:
        out = json.loads(answer.decode("utf-8"))
        if info is not None and isinstance(out.get("info"), dict):
            info.update({str(k): str(v)[:2000] for k, v in out["info"].items() if v})
        return str(out["text"])[:MAX_TEXT_CHARS], str(out["title"])[:500]
    except (ValueError, KeyError, TypeError):
        raise PdfError("the PDF parser returned nothing usable")


_XMP_DOI = (r"<prism:doi>\s*([^<\s]+)", r"<pdfx:doi>\s*([^<\s]+)", r"<crossmark:DOI>\s*([^<\s]+)",
            r"prism:doi=\"([^\"]+)\"", r"pdfx:doi=\"([^\"]+)\"", r"<dc:identifier>[\s\S]{0,200}?(?:doi:|doi\.org/)?(10\.\d{4,9}/[^<\s]+)",
            r"<rdf:li>\s*(?:doi:|https?://doi\.org/)(10\.\d{4,9}/[^<\s]+)")


def why_unreadable(path: Path, error: BaseException | str = "") -> str:
    """Why a PDF couldn't be read, in plain words (shown to you when it's refused), from the file itself and
    the error reading it gave."""
    try:
        with open(path, "rb") as f:
            head = f.read(2048)
        size = os.path.getsize(path)
    except OSError:
        return "the file couldn't be opened (it may have been moved, or another program has it locked)"
    if size == 0:
        return "the file is empty (0 bytes), perhaps a download or copy that didn't finish"
    if b"%PDF" not in head[:1024]:
        low = head.lstrip().lower()
        if low.startswith((b"<!doctype html", b"<html", b"<head", b"<?xml")) or b"<html" in low[:512]:
            return "it isn't really a PDF: it's a web page saved with a .pdf name (often a login or download page)"
        if head[:2] == b"PK":
            return "it isn't really a PDF: it's a zip file (or a Word or similar document) with a .pdf name"
        return "it isn't really a PDF: the file holds something else under a .pdf name"
    msg = f"{type(error).__name__}: {error}".lower() if isinstance(error, BaseException) else str(error).lower()
    if "password" in msg or "decrypt" in msg or "encrypt" in msg:
        return "it's locked with a password; open it, save an unlocked copy and add that"
    return "the PDF is damaged or cut short, perhaps a download that didn't finish; download it again"


def pdf_info(path: Path) -> dict:
    """Identifiers the PDF declares about itself: XMP (prism:doi, pdfx:doi, crossmark:DOI, dc:identifier) and
    the document info dictionary (/doi, /Subject, /Author, /Title). Only small strings come back."""
    out: dict = {}
    try:
        from pypdf import PdfReader
        reader = PdfReader(str(path))
        meta = reader.metadata or {}
        for k, v in meta.items():
            kk = str(k).lower().lstrip("/")
            if kk in ("doi", "prism:doi") and v:
                out["info_doi"] = str(v)[:300]
            elif kk == "subject" and v:
                out["subject"] = str(v)[:1000]
            elif kk == "author" and v:  # the authors as the PDF declares them (app/details.py checks them on the page)
                out["author"] = str(v)[:500]
            elif kk == "title" and v:
                out["title"] = str(v)[:500]
        root = reader.trailer.get("/Root")
        xmp = root.get_object().get("/Metadata") if root is not None else None
        raw = xmp.get_object().get_data()[:400_000].decode("utf-8", "replace") if xmp is not None else ""
        for rx in _XMP_DOI:
            m = re.search(rx, raw, re.I)
            if m:
                out["xmp_doi"] = m.group(1)[:300]
                break
        m = re.search(r"arXiv:\s*(\d{4}\.\d{4,5})", raw)
        if m:
            out["xmp_arxiv"] = m.group(1)
    except Exception:
        pass
    return out


def extract_inprocess(path: Path, max_pages: int = 80, info: dict | None = None) -> tuple[str, str]:
    """extract() without the child process."""
    if info is not None:
        info.update(pdf_info(path))
    pages: list[str] = []
    meta_title = ""
    try:
        import pypdfium2 as pdfium
        # a path past 260 characters (app/fsio.long) is read here, which Python can do: PDFium can't open it
        pdf = pdfium.PdfDocument(Path(path).read_bytes() if str(path).startswith("\\\\?\\") else str(path))
        try:
            meta_title = (pdf.get_metadata_dict() or {}).get("Title", "") or ""
        except Exception:
            meta_title = ""
        try:  # the line set in the largest type near the top of page 1: the title, usually
            layout = _layout_title(pdf[0]) if len(pdf) else ""
        except Exception:
            layout = ""
        if info is not None and layout:
            info["layout_title"] = layout
        meta_title = best_title(_clean_title(meta_title), layout)
        for i in range(min(len(pdf), max_pages)):
            page = pdf[i]
            tp = page.get_textpage()
            pages.append(tp.get_text_range() or "")
            tp.close()
            page.close()
        pdf.close()
    except Exception:
        pages = []
        from pypdf import PdfReader
        reader = PdfReader(str(path))
        try:
            meta_title = (reader.metadata.title if reader.metadata else "") or ""
        except Exception:
            meta_title = ""
        for page in reader.pages[:max_pages]:
            try:
                pages.append(page.extract_text() or "")
            except Exception:
                pages.append("")
    text = "\n\n".join(f"[[page {i + 1}]]\n{_clean(t)}" for i, t in enumerate(pages))
    return text[:MAX_TEXT_CHARS], _clean_title(meta_title)


def _clean(t: str) -> str:
    t = t.replace("\r", "\n").replace("\x00", "")
    t = re.sub(r"-\n(?=[a-z])", "", t)          # re-join hyphenated line breaks
    t = re.sub(r"[ \t]+", " ", t)
    t = re.sub(r"\n{3,}", "\n\n", t)
    return t.strip()


def _clean_title(t: str) -> str:
    t = " ".join((t or "").split())
    bad = ("untitled", "microsoft word", ".dvi", ".pdf", ".tex", "arxiv")
    if len(t) < 8 or any(b in t.lower() for b in bad):
        return ""
    return t


# ---- the title from the page's layout (extract_inprocess) and plain checks for any candidate title
# Measured on 40 arXiv PDFs: the first plausible text line was the title 8 times in 40 (an author line
# "Kazuma Emoto,1 Kazunori Takahashi,2", an affiliation, "Manuscript", or half of a title that wraps). The title is
# set in the largest type near the top of page 1, and PDFium knows each character's size.
_AFFIL_RE = re.compile(r"\b(institute|institut|universit|department|dept\.|laborator|centre|center for|academy|"
                       r"school of|college|faculty|division of|r\.?a\.?s\.?\b|inc\.|ltd|gmbh|corporation|"
                       r"street|avenue|road|usa\b|e-?mail|@)", re.I)
# a stamp word ("Manuscript", "Accepted manuscript", "Review article") alone, or followed by stamp words ("submitted
# to", "version 2"): not a title that merely starts with one ("Draft manuscript sheath instability notes", "Review of ...")
_STAMP = r"(manuscript|preprint|draft|article|letter|accepted|submitted|research|original|review|paper|title|abstract|author)"
_JUNK_RE = re.compile(r"^" + _STAMP + r"(\s+" + _STAMP + r")*\s*([:.\-]|\d|$|(submitted|accepted|received|prepared|"
                      r"version|for|to|under|no\.?|number|id|in press)\b)|^(\(?[a-z]\)\s|fig(ure)?\.?\s*\d)|arxiv|"
                      r"journal of|phys\. rev|proceedings|vol\.|doi|http|copyright|\u00a9|"
                      # a publisher's template left in the PDF's Title field
                      r"\bsample\b.*\barticle\b|type of the paper|\btemplate\b|insert (your )?title|paper title|"
                      # a section heading ("1 Introduction", "II. Methods")
                      r"^(\d+(\.\d+)*\.?|[ivx]+\.)\s+(introduction|background|methods?|results|conclusions?|motivation|"
                      r"overview|theory|model)\b", re.I)


def _authorish(t: str) -> bool:
    """A list of authors: names with affiliation marks (Emoto,1 / Takahashi2 / Smith*), initials, "and" lists.
    Not a title with formulas in it (CH4, NH3, H2O have digits after letters too)."""
    lower = [w for w in re.findall(r"[A-Za-z][\w-]*", t) if w[0].islower()
             and w not in ("and", "de", "da", "van", "von", "der", "del", "la", "le", "di", "dos", "y")]
    if len(lower) <= 1 and re.search(r"\b[A-Z][a-z]+,?\s?\d[\d,]*(\s|$|,|\))|[A-Za-z][\*\u2020\u2021\u2217]", t):
        return True
    if re.search(r"\b[A-Z]\.\s?[A-Z][a-z]+|\b[A-Z][a-z]+ [A-Z]\. [A-Z]", t):
        return True
    if re.search(r"\b(team|collaboration|et al)\b", t, re.I):
        return True
    # names: capitalised words (an initial, a particle like "de" allowed), in a list or after a leading "," / "and"
    names = [w.strip() for w in re.split(r",|\band\b|&", t) if w.strip()]
    def name(w):
        ws = w.split()
        return 1 <= len(ws) <= 4 and all(x[:1].isupper() or x in ("de", "da", "van", "von", "der", "del", "di", "y") for x in ws)
    if re.match(r"^\s*(,|and\b|&)", t):
        return bool(names) and all(name(w) for w in names)
    return len(names) >= 3 and all(name(w) for w in names)


def title_ok(t: str) -> bool:
    t = " ".join((t or "").split())
    if not (10 <= len(t) <= 300) or len(t.split()) < 2:
        return False
    if sum(c.isalpha() for c in t) < 0.6 * len(t):
        return False
    return not (_JUNK_RE.search(t) or _AFFIL_RE.search(t) or _authorish(t))


def _close(a: str, b: str) -> bool:
    wa = set(re.findall(r"[a-z0-9]+", a.lower()))
    wb = set(re.findall(r"[a-z0-9]+", b.lower()))
    return bool(wa and wb) and len(wa & wb) / len(wa | wb) >= 0.7


def best_title(meta: str, layout: str) -> str:
    """The PDF's own Title field when it is plausible (right 24 times in 28 on arXiv papers: the misses were a
    publisher's template text and an author list, which title_ok refuses), else the title on the page ("" when
    neither is)."""
    meta, layout = _clean_title(meta), " ".join((layout or "").split())  # "Microsoft Word - ...", "untitled" go
    if title_ok(meta):
        return meta
    return layout if title_ok(layout) else ""


def _layout_title(page) -> str:
    """The lines set in the largest type in the top 60% of the page, joined (a title that wraps), with lines
    that are a journal header, a stamp, an author list or an affiliation left out."""
    import pypdfium2.raw as raw
    tp = page.get_textpage()
    try:
        n = tp.count_chars()
        height = page.get_height()
        lines, cur, sizes, top = [], [], [], None
        for i in range(min(n, 6000)):
            u = raw.FPDFText_GetUnicode(tp.raw, i)
            ch = chr(u) if u else ""
            if ch in ("\r", "\n"):
                if cur:
                    lines.append(("".join(cur), sizes, top))
                cur, sizes, top = [], [], None
                continue
            cur.append(ch)
            if ch.strip():
                sizes.append(raw.FPDFText_GetFontSize(tp.raw, i))
                if top is None:
                    left, right, bottom, t = (raw.c_double() for _ in range(4)) if hasattr(raw, "c_double") else (None,) * 4
                    if left is not None and raw.FPDFText_GetCharBox(tp.raw, i, left, right, bottom, t):
                        top = t.value
        if cur:
            lines.append(("".join(cur), sizes, top))
    finally:
        tp.close()
    cand = []
    for k, (text, sizes, top) in enumerate(lines):
        text = " ".join(text.split())
        if len(sizes) < 3 or sum(c.isalpha() for c in text) < 3:
            continue
        if top is not None and height and top < height * 0.4:
            continue  # the lower part of the page: body text
        sizes = sorted(sizes)
        cand.append((k, text, sizes[len(sizes) // 2]))
    usable = [c for c in cand if not (_JUNK_RE.search(c[1]) or _AFFIL_RE.search(c[1]) or _authorish(c[1]))]
    while usable:
        big = max(s for _, _, s in usable)
        group, last, first_size = [], None, None
        for k, text, s in cand:  # in reading order: the run of consecutive lines at that size
            # the first line at the largest size; the lines after it a little smaller at most (a subscript, a
            # different font on the second line), in the same case (an ALL-CAPS title isn't followed by its authors)
            near = s >= big * 0.92 if first_size is None else s >= first_size * 0.85
            if group and near and text.isupper() != group[-1].isupper():
                break
            if near:
                if group and last is not None and k - last > 1:
                    break
                if (k, text, s) not in usable:
                    if group:
                        break  # an affiliation or a stamp after the title ends it
                    continue
                group.append(text)
                last = k
                first_size = first_size or s
            elif group:
                break
        title = " ".join(group)[:300]
        sentence = title.endswith(".") and len(title.split()) > 12  # a line of the abstract, set large
        if title_ok(title) and not sentence:
            return title
        usable = [c for c in usable if c[2] < big * 0.92]
    return ""


def guess_title(text: str) -> str:
    """First plausible title-like line on page 1 (and the next one when the title wraps onto it)."""
    first = text.split("[[page 2]]")[0]
    lines = [ln.strip() for ln in first.splitlines()[:40]]
    for i, line in enumerate(lines):
        if line.startswith("[[page") or len(line) < 12 or len(line) > 220:
            continue
        low = line.lower()
        if re.search(r"arxiv|preprint|journal|vol\.|doi|http|@|copyright|received|university|abstract", low):
            continue
        if _AFFIL_RE.search(line) or _authorish(line) or _JUNK_RE.search(line):
            continue
        if re.match(r"^(\d+(\.\d+)*|[ivx]+\.?|[A-Z]\.)\s", line, re.I) or re.match(
                r"^(introduction|contents|keywords|index terms|nomenclature|table of contents)\b", low):
            continue  # section headings, not titles
        if sum(c.isalpha() for c in line) < 0.6 * len(line):
            continue
        words = [w for w in re.split(r"[\s\-]+", line) if len(w) > 3]
        if words and sum(w[0].isupper() for w in words) / len(words) < 0.4:
            continue  # reads like a body sentence, not a title
        nxt = lines[i + 1] if i + 1 < len(lines) else ""
        if (nxt and not line.endswith((".", ":")) and len(line) + len(nxt) < 240 and title_ok(nxt)
                and (nxt[:1].islower() or line.split()[-1].lower() in ("of", "in", "and", "for", "with", "the", "a", "on", "to", "by"))):
            line = f"{line} {nxt}"  # a title that wraps onto the next line
        return line
    return ""


_ABS_HEAD = re.compile(r"^\s*(abstract|summary)\b\s*[:.\-—–]?\s*", re.I)
_ABS_END = re.compile(r"^\s*((\d+|[IVX]+)\.?\s+)?(introduction|background|keywords?|key\s*words|index terms|pacs|"
                      r"subject areas?|contents|nomenclature)\b|^\s*(doi\s*:|submitted to\b|https?://doi|©|\(c\)\s*\d{4}|copyright\b|"
                      r"(?:\*\s*)?corresponding author|published by\b|received\b|\*\S+@)", re.I)  # (?:\*\s*)?: not \*?\s* after ^\s*
_ABS_NOT_PROSE = re.compile(r"@|\b(received|accepted|published|submitted|revised|available online)\b|"
                            r"\b(university|universitat|universit[éeà]|institute|laboratory|department|facult)", re.I)


def _headingish(line: str) -> bool:
    words = [w for w in re.split(r"[\s\-]+", line) if len(w) > 3 and w[0].isalpha()]
    return bool(words) and sum(w[0].isupper() for w in words) / len(words) >= 0.5 and not line.rstrip().endswith(".")


def guess_abstract(text: str) -> str:
    """The abstract printed on the first pages of a paper's text ('' if none is found). Takes the paragraph
    under an "Abstract" heading; without one (APS and many other journals print it unlabelled between the
    authors and the first section), the first block of prose on page 1 that is long enough to be one."""
    head = text.split("[[page 3]]")[0]
    lines = [ln.strip() for ln in re.sub(r"\[\[page \d+\]\]", "\n", head).splitlines()]
    lines = [ln for ln in lines if ln]

    def joined(block: list[str]) -> str:
        t = " ".join(block)
        t = re.sub(r"\s+", " ", t).strip()
        return t

    for i, ln in enumerate(lines[:120]):
        m = _ABS_HEAD.match(ln)
        if not m or (len(ln) > 60 and not ln[m.end():m.end() + 1].isupper()):
            continue  # "Abstract" alone, "Abstract: The ...", "ABSTRACT The ..." (not "Summary statistics ...")
        block = [ln[m.end():]] if ln[m.end():].strip() else []
        for nxt in lines[i + 1:i + 80]:
            if _ABS_END.match(nxt):
                break
            block.append(nxt)
        t = joined(block)
        if len(t) >= 200:
            return t[:5000]
    # no heading: the first substantial run of prose on page 1 (title, authors and affiliations come before it)
    first = [ln.strip() for ln in head.split("[[page 2]]")[0].splitlines() if ln.strip() and not ln.startswith("[[page")]
    run: list[str] = []
    for ln in first[:150] + [""]:
        prose = (len(ln) >= 35 and not _ABS_END.match(ln) and not _ABS_NOT_PROSE.search(ln)
                 and sum(c.isalpha() for c in ln) >= 0.6 * len(ln))
        if prose:
            run.append(ln)
            continue
        while run and _headingish(run[0]):  # a journal name or title right above it is not part of it
            run.pop(0)
        t = joined(run)
        if len(t) >= 300 and len(run) >= 3:
            return t[:5000]
        run = []
        if re.match(r"^\s*((\d+|[IVX]+)\.?\s+)?introduction\b", ln, re.I):
            break
    return ""


if __name__ == "__main__":  # the child process started by extract()
    try:
        sys.path[:0] = [p for p in json.loads(os.environ.get("RB_PDF_SYS_PATH", "[]")) if isinstance(p, str)]
    except ValueError:
        pass
    _info: dict = {}
    _text, _title = extract_inprocess(Path(sys.argv[1]), int(sys.argv[2]) if len(sys.argv) > 2 else 80, _info)
    # bytes, not sys.stdout: on Windows a piped stdout uses the locale code page (cp1252), which can't encode
    # characters papers are full of (∗, ≈, Greek letters) and the import failed with UnicodeEncodeError.
    # extract() decodes UTF-8.
    _answer = json.dumps({"text": _text, "title": _title, "info": _info}, ensure_ascii=False).encode("utf-8", "replace")
    if os.environ.get("RB_PDF_OUT"):
        Path(os.environ["RB_PDF_OUT"]).write_bytes(_answer)
    else:
        sys.stdout.buffer.write(_answer)
        sys.stdout.buffer.flush()
