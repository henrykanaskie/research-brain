"""Bring notes written elsewhere into research brain, and turn pasted formatting into Markdown.

    html_to_markdown(html)      formatted text (Google Docs, Word, Apple Notes, Notion, OneNote, web pages)
    docx_to_markdown(bytes)     a Word file (Google Docs downloads as one)
    text_note(name, text)       a .md / .txt file: {title, body, tags, private?}, frontmatter and a first heading read
    notes_from_file(name, data) any of those, or a .zip of them (an Obsidian vault, a Notion export): note dicts
    images_to_pdf(jpegs, dest)  photos of handwritten pages, one PDF, a page each
    pdf_pages_png(path)         a PDF's pages as PNG images, for an AI that reads handwriting
    transcribe(backend, pngs)   the pages written out as Markdown by the active AI, if it reads images

Nothing here runs a converter program or reaches the network; the only parsers are the standard library's
HTMLParser and defusedxml (Word files), and zip members are read with size and count limits.
"""
from __future__ import annotations

import base64
import html as html_mod
import io
import os
import re
import zipfile
from html.parser import HTMLParser
from pathlib import Path, PurePosixPath

import yaml

from . import privacy
from .htmltext import closed
from .pdfone import alone
from .store import load_frontmatter
from .textscan import no_tags

TEXT_EXT = {".md", ".markdown", ".mdown", ".txt", ".text"}
HTML_EXT = {".html", ".htm"}
DOCX_EXT = {".docx"}
NOTE_EXT = TEXT_EXT | HTML_EXT | DOCX_EXT
MAX_FILE = 20 << 20          # one note file
MAX_ZIP_TOTAL = 200 << 20    # everything unpacked from one zip
MAX_ZIP_NOTES = 2000
IND = "    "                 # one list level, like the editor (static/notes-editor.js)
MAX_LEVEL = 20               # lists and quotes nested deeper are written at this level
MAX_OPEN = 500               # inline elements open at once, past which another one is only its text



_BULLET_LINE = re.compile(r"[ >]*(?:[-*+] |\d+\. )(?:\[[ x]\] )?")


def _after_bullet(raw: str) -> bool:
    """re.search(r"(?:^|\\n)[ >]*(?:[-*+] |\\d+\\. )(?:\\[[ x]\\] )?$", raw), looking only at the line where $ can be (the
    last one, or the one before a final newline): the search ran over the whole note so far for every block, so
    a note with thousands of list items took minutes."""
    if _BULLET_LINE.fullmatch(raw, raw.rfind("\n") + 1):
        return True
    if raw.endswith("\n"):
        end = len(raw) - 1
        return _BULLET_LINE.fullmatch(raw, raw.rfind("\n", 0, end) + 1, end) is not None
    return False


def _tail(buf: list[str], enough) -> str:
    """Takes pieces off the end of `buf` until enough(what was taken), or all of them. What came just before is all a
    converter ever asks about: joining the whole note for it made a long page take hours."""
    got = ""
    while buf and not enough(got):
        got = buf.pop() + got
    return got


class ImportError_(ValueError):
    """A file that can't be imported, with a plain-language reason."""


def _room(read: int) -> int:
    """How much Markdown may be written from `read` characters. Indents, quote marks, padded tables and links used many
    times write more than was read, but never this much more in a document somebody wrote."""
    return min(MAX_FILE, (1 << 20) + 8 * read)


def _table(rows: list[list[str]], room: int) -> list[str]:
    """The lines of a Markdown table, every row as wide as the widest."""
    w = max(len(r) for r in rows)
    if 3 * w * len(rows) > room:
        raise ImportError_(TOO_MUCH)
    rows = [r + [""] * (w - len(r)) for r in rows]
    return ["| " + " | ".join(rows[0]) + " |", "|" + "---|" * w] + ["| " + " | ".join(r) + " |" for r in rows[1:]]


TOO_MUCH = "it would become far more text than the file holds"


# ---------------------------------------------------------------- HTML -> Markdown
_BLOCK = {"p", "div", "section", "article", "header", "footer", "main", "aside", "figure", "figcaption",
          "h1", "h2", "h3", "h4", "h5", "h6", "blockquote", "pre", "table", "hr", "dl", "dt", "dd", "address"}
_SKIP = {"script", "style", "head", "title", "meta", "link", "noscript", "template", "svg", "button", "select", "option"}


def _style(attrs: dict) -> dict:
    out = {}
    for part in (attrs.get("style") or "").split(";"):
        if ":" in part:
            k, v = part.split(":", 1)
            out[k.strip().lower()] = v.strip().lower()
    return out


def _bold(st: dict) -> bool | None:
    w = st.get("font-weight")
    if not w:
        return None
    if w in ("bold", "bolder"):
        return True
    if w in ("normal", "lighter"):
        return False
    return int(w) >= 600 if w.isdigit() else None


def _closing(mark: str) -> str:
    """The marks that close `mark`, innermost first: "**~~" (bold, then strike) closes as "~~**"."""
    parts = re.findall(r"\*\*|~~|==|\*|`", mark)
    return "".join(reversed(parts))


class _HTML(HTMLParser):
    """A small DOM-free converter: a stack of open inline marks and lists, writing Markdown as it goes."""

    def __init__(self, room: int):
        super().__init__(convert_charrefs=True)
        self.room = room                 # how much more may be written
        self.out: list[str] = []
        self.lists: list[list] = []      # [kind 'ul'|'ol', counter, depth]
        self.marks: list[tuple[str, str]] = []  # (tag, markdown mark or "") for every open inline element
        self.quote = 0
        self.pre = 0
        self.skip = 0
        self.href: list[str] = []
        self.table: list[list[list[str]]] | None = None
        self.cell: list[str] | None = None
        self.word_list: tuple[int, bool] | None = None  # (level, ordered) for a Word "mso-list" paragraph
        self.word_ignore = 0
        self.li_level: list[int] = []    # aria-level of open Google Docs list items

    # -- output helpers
    def _nl(self, n: int = 2):
        if self.cell is not None:
            return
        raw = _tail(self.out, lambda t: "\n" in t[:-1] and t.strip())  # (its last line whole)
        # right after a bullet ("- ", "1. ", "> - [ ] "): a <p> inside an <li> starts the item's text, not a new block
        if _after_bullet(raw):
            self.out.append(raw)
            return
        text = raw.rstrip(" \t")
        if not text.strip():
            return
        have = len(text) - len(text.rstrip("\n"))
        last = text.rstrip("\n").rfind("\n") + 1  # (a piece of its own: the next look back takes no more than that)
        self.out += [text[:last], text[last:] + "\n" * max(0, n - have)]

    def _emit(self, s: str):
        self.room -= len(s)
        if self.room < 0:
            raise ImportError_(TOO_MUCH)
        if self.cell is not None:
            self.cell.append(s)
        else:
            self.out.append(s)

    def _at_line_start(self) -> bool:
        if self.cell is not None:
            return not any(p.strip() for p in self.cell)
        return next((p for p in reversed(self.out) if p), "\n").endswith("\n")

    def _quote_prefix(self) -> str:
        return "> " * min(self.quote, MAX_LEVEL)

    def _list_item(self, ordered: bool, level: int, start: int | None = None):
        self._nl(1 if self.lists or self.word_list else 2)
        bullet = f"{start or 1}. " if ordered else "- "
        self._emit(self._quote_prefix() + IND * max(0, min(level, MAX_LEVEL)) + bullet)

    # -- parser callbacks
    def handle_starttag(self, tag, attrs):
        a = {k: (v or "") for k, v in attrs}
        if self.skip or tag in _SKIP:
            if tag in _SKIP and tag not in ("meta", "link"):
                self.skip += 1
            return
        st = _style(a)
        if self.word_ignore:
            if tag == "span":
                self.word_ignore += 1
            return
        if tag == "span" and "mso-list" in st and st["mso-list"].startswith("ignore"):
            self.word_ignore = 1  # Word's hand-drawn bullet ("·", "1.") before the text of a list paragraph
            return
        if tag in ("ul", "ol"):
            self._nl(1 if self.lists else 2)
            start = a.get("start")
            self.lists.append([tag, (int(start) - 1) if start and start.isdigit() else 0])
            return
        if tag == "li":
            level = len(self.lists) - 1
            if a.get("aria-level", "").isdigit():  # Google Docs: flat lists, the depth on each item
                level = int(a["aria-level"]) - 1
            kind = self.lists[-1] if self.lists else ["ul", 0]
            kind[1] += 1
            self._list_item(kind[0] == "ol", level, kind[1])
            return
        if tag == "p" and "mso-list" in st:  # Word: a list item is a paragraph with "mso-list:l0 level2 lfo1"
            m = re.search(r"level(\d+)", st["mso-list"])
            self.word_list = (int(m.group(1)) - 1 if m else 0, False)
            self._pending_word = True
            self._nl(1)
            return
        if tag in ("table",):
            self._nl(2)
            self.table = []
            return
        if tag == "tr" and self.table is not None:
            self.table.append([])
            return
        if tag in ("td", "th") and self.table is not None:
            if not self.table:
                self.table.append([])
            self.cell = []
            return
        if tag in _BLOCK:
            self._nl(2)
            if tag == "blockquote":
                self.quote += 1
            elif tag == "pre":
                self.pre += 1
                self._emit(self._quote_prefix() + "```\n")
            elif tag == "hr":
                self._emit(self._quote_prefix() + "---")
                self._nl(2)
            elif re.fullmatch(r"h[1-6]", tag):
                self._emit(self._quote_prefix() + "#" * int(tag[1]) + " ")
                self.marks.append((tag, ""))
            return
        if tag == "br":
            if self.cell is not None:
                self._emit(" ")
            else:
                self._emit("\n" + self._quote_prefix() + IND * min(len(self.lists), MAX_LEVEL))
            return
        if tag == "input" and a.get("type", "").lower() == "checkbox":
            self._emit("[x] " if "checked" in a else "[ ] ")
            return
        if tag == "img":
            alt = (a.get("alt") or "").strip()
            src = a.get("src") or ""
            if src.startswith(("http://", "https://")):
                self._emit(f"![{alt}]({src})")
            elif alt:
                self._emit(alt)
            return
        if len(self.marks) >= MAX_OPEN:
            return
        mark = ""
        if tag in ("strong", "b"):
            mark = "**" if _bold(st) is not False else ""
        elif tag in ("em", "i", "cite", "dfn"):
            mark = "*"
        elif tag in ("s", "del", "strike"):
            mark = "~~"
        elif tag == "mark":
            mark = "=="
        elif tag == "code" and not self.pre:
            mark = "`"
        elif tag == "span":  # Google Docs, Apple Notes: formatting as inline styles
            b = _bold(st)
            if b:
                mark += "**"
            if st.get("font-style") == "italic":
                mark += "*"
            if "line-through" in st.get("text-decoration", ""):
                mark += "~~"
        elif tag == "a":
            href = a.get("href") or ""
            ok = href.startswith(("http://", "https://", "mailto:"))
            self.href.append(href if ok else "")
            self.marks.append((tag, "[" if ok else ""))
            if ok:
                self._emit("[")
            return
        self.marks.append((tag, mark))
        if mark:
            self._emit(mark)

    def _close_mark(self, mark: str):
        if not mark:
            return
        buf = self.cell if self.cell is not None else self.out
        # an emphasis that wraps nothing, or only spaces, is dropped; trailing spaces move outside the mark
        text = _tail(buf, lambda t: len(t) >= len(mark) and t.strip(" "))
        if text.endswith(mark):
            if len(text) > len(mark):
                buf.append(text[: -len(mark)])
            return
        stripped = text.rstrip(" ")
        trail = text[len(stripped):]
        buf.append(stripped + _closing(mark))
        buf.append(trail)

    def handle_endtag(self, tag):
        if tag in _SKIP:
            self.skip = max(0, self.skip - 1)
            return
        if self.skip:
            return
        if self.word_ignore:
            if tag == "span":
                self.word_ignore -= 1
            return
        if tag in ("ul", "ol"):
            if self.lists:
                self.lists.pop()
            self._nl(1 if self.lists else 2)
            return
        if tag == "li":
            return
        if tag == "p" and self.word_list is not None:
            self.word_list = None
            self._nl(1)
            return
        if tag in ("td", "th") and self.table is not None and self.cell is not None:
            self.table[-1].append(re.sub(r"\s+", " ", "".join(self.cell)).strip().replace("|", "\\|"))
            self.cell = None
            return
        if tag == "tr":
            return
        if tag == "table" and self.table is not None:
            rows = [r for r in self.table if r]
            self.table = None
            if rows:
                self._emit("\n".join(_table(rows, self.room)))
            self._nl(2)
            return
        # inline marks: close the innermost open element with this tag (and anything opened inside it)
        for i in range(len(self.marks) - 1, -1, -1):
            if self.marks[i][0] == tag:
                for t, m in reversed(self.marks[i:]):
                    if t == "a":
                        href = self.href.pop() if self.href else ""
                        if href:
                            text = _tail(self.cell if self.cell is not None else self.out, bool)
                            text = text[:-1] if text.endswith("[") else f"{text}]({href})"  # ("[": a link around nothing)
                            if text:
                                self._emit(text)
                    else:
                        self._close_mark(m)
                del self.marks[i:]
                break
        if tag in _BLOCK:
            if tag == "blockquote":
                self.quote = max(0, self.quote - 1)
            elif tag == "pre":
                self.pre = max(0, self.pre - 1)
                self._emit("\n```")
            self._nl(2)

    def handle_data(self, data):
        if self.skip:
            return
        if self.word_ignore:
            # Word's bullet: a number means an ordered list
            if self.word_list is not None and re.search(r"\d", data):
                self.word_list = (self.word_list[0], True)
            return
        if self.word_list is not None and getattr(self, "_pending_word", False):
            self._pending_word = False
            lvl, ordered = self.word_list
            self._emit(self._quote_prefix() + IND * min(lvl, MAX_LEVEL) + ("1. " if ordered else "- "))
        if self.pre:
            self._emit(data)
            return
        data = re.sub(r"[ \t\r\n\f\v ]+", " ", data)
        last = "".join(self.out[-1:]) if self.cell is None else next((p for p in reversed(self.cell) if p), "")
        if self._at_line_start() or last.endswith((" ", "\n")):
            data = data.lstrip(" ")
        if not data:
            return
        if self.cell is None and self.out and self._at_line_start():
            # a second paragraph inside a list item stays in the item: indented under its bullet
            data = self._quote_prefix() + IND * min(len(self.lists), MAX_LEVEL) + data
        self._emit(data)


def html_to_markdown(src: str) -> str:
    """Formatted text as Markdown: headings, bold/italic/strike/highlight, links, nested and numbered lists
    (nested <ul>s, Google Docs' aria-level, Word's mso-list paragraphs), checkboxes, quotes, code, tables. A page
    that would become far more text than it holds (_room) is its plain text."""
    if not src or not src.strip():
        return ""
    src = closed(src)  # (without Word's <!--[if !supportLists]--> and friends too)
    if "<" not in src:
        return html_mod.unescape(src).strip()
    p = _HTML(_room(len(src)))
    try:
        p.feed(src)
        p.close()
    except Exception:
        return no_tags(html_mod.unescape(src), " ").strip()
    return tidy("".join(p.out))


_EMPTY_BULLET = re.compile(r"(?m)^[^\S\n]*(?:[-*+]|\d+\.)\s*$\n(?=\s*(?:[-*+]|\d+\.) |\s*$)")


def _drop_empty_bullets(md: str) -> str:
    r"""Empty bullets removed with the blank lines just before them: what
    re.sub(r"(?m)^(\s*(?:[-*+]|\d+\.))\s*$\n(?=\s*(?:[-*+]|\d+\.) |\s*$)", "", md) did, in linear time."""
    out, last = [], 0
    for m in _EMPTY_BULLET.finditer(md):
        start = m.start()
        while start > last:  # back over whitespace-only lines, where the old ^\s* began the match
            prev = md.rfind("\n", 0, start - 1) + 1
            if prev < last or md[prev:start - 1].strip():
                break
            start = prev
        out.append(md[last:start])
        last = m.end()
    out.append(md[last:])
    return "".join(out)


def tidy(md: str) -> str:
    md = md.replace("\r\n", "\n").replace("\r", "\n").replace(" ", " ")
    md = re.sub(r"(?<![ \t])[ \t]+\n", "\n", md)  # (?<![ \t]): from the run's start, not from every space in it
    md = re.sub(r"\*\*\s*\*\*", "", md)           # bold that closed and reopened at once
    md = re.sub(r"(?m)^(#{1,6} )\*\*([^*\n]+)\*\*[ \t]*$", r"\1\2", md)  # a heading is bold already
    # [^\S\n]*, not \s*: a match starts on the bullet's own line. With \s* it could start on any blank line before
    # it and was tried from every one, each scanning the rest of the run (quadratic on a long run of blank lines).
    # Here the blank lines before a bullet are kept either way; empty bullets take them along (_drop_empty_bullets).
    md = re.sub(r"(?m)^([^\S\n]*(?:[-*+]|\d+\.) )\s+", r"\1", md)
    md = _drop_empty_bullets(md)
    md = re.sub(r"\n{3,}", "\n\n", md)
    # one list, written tight: no blank line between its items (Google Docs wraps each item in a <p>)
    # (?:(?:> )+[ \t]*)?: the old "(?:> )*[ \t]*" after "[ \t]*" put two [ \t]* side by side without a quote marker
    # (quadratic on a line of leading spaces); the same lines match
    item = r"[ \t]*(?:(?:> )+[ \t]*)?(?:[-*+]|\d+[.)]) "
    prev = None
    while prev != md:
        prev = md
        md = re.sub(rf"(?m)^({item}.*)\n\n(?={item})", r"\1\n", md)
    return md.strip()


# ---------------------------------------------------------------- Word (.docx) -> Markdown
W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
R = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"


def _xml(data: bytes):
    from defusedxml import ElementTree as ET
    return ET.fromstring(data)


def docx_to_markdown(data: bytes) -> tuple[str, str]:
    """(title, markdown) of a Word file: headings, bold/italic/strike/highlight, links, nested bullets and
    numbered lists (from numbering.xml), tables. Images and comments are left out."""
    try:
        z = zipfile.ZipFile(io.BytesIO(data))
        doc = _xml(_read_member(z, "word/document.xml", MAX_FILE))
    except (zipfile.BadZipFile, KeyError, OSError) as e:
        raise ImportError_("That Word file couldn't be opened (is it a .docx, not an older .doc?)") from e
    except Exception as e:  # defusedxml refused it or it is not XML
        raise ImportError_("That Word file couldn't be read") from e
    rels, fmt = {}, {}
    try:
        for r in _xml(_read_member(z, "word/_rels/document.xml.rels", 2 << 20)):
            if r.get("TargetMode") == "External":
                rels[r.get("Id")] = r.get("Target") or ""
    except Exception:
        pass
    try:
        num = _xml(_read_member(z, "word/numbering.xml", 4 << 20))
        absf = {}
        for an in num.findall(W + "abstractNum"):
            levels = {}
            for lvl in an.findall(W + "lvl"):
                nf = lvl.find(W + "numFmt")
                levels[int(lvl.get(W + "ilvl") or 0)] = (nf.get(W + "val") if nf is not None else "bullet")
            absf[an.get(W + "abstractNumId")] = levels
        for n in num.findall(W + "num"):
            ref = n.find(W + "abstractNumId")
            if ref is not None:
                fmt[n.get(W + "numId")] = absf.get(ref.get(W + "val"), {})
    except Exception:
        pass
    title = ""
    try:
        core = _xml(_read_member(z, "docProps/core.xml", 1 << 20))
        t = core.find("{http://purl.org/dc/elements/1.1/}title")
        title = (t.text or "").strip() if t is not None else ""
    except Exception:
        pass

    room = _room(len(data) + z.getinfo("word/document.xml").file_size)

    def link(inner: str, href: str) -> str:  # (one address in the file, written out for every link that uses it)
        nonlocal room
        room -= len(href)
        if room < 0:
            raise ImportError_(TOO_MUCH)
        return f"[{inner}]({href})"

    def runs(p) -> str:
        out = []
        for el in p:
            if el.tag == W + "r":
                out.append(run(el))
            elif el.tag == W + "hyperlink":
                inner = "".join(run(r) for r in el.iter(W + "r"))
                href = rels.get(el.get(R + "id") or "", "")
                out.append(link(inner, href) if inner.strip() and href.startswith(("http://", "https://", "mailto:")) else inner)
            elif el.tag in (W + "ins", W + "smartTag", W + "sdt", W + "sdtContent", W + "fldSimple"):
                out.append(runs(el) if el.tag != W + "sdt" else runs(el.find(W + "sdtContent") if el.find(W + "sdtContent") is not None else el))
        return "".join(out)

    def run(r) -> str:
        text = []
        for el in r:
            if el.tag == W + "t":
                text.append(el.text or "")
            elif el.tag == W + "tab":
                text.append(" ")
            elif el.tag in (W + "br", W + "cr"):
                text.append("\n")
            elif el.tag == W + "sym":
                text.append("")
        s = "".join(text)
        if not s.strip():
            return s
        pr = r.find(W + "rPr")
        on = lambda name: pr is not None and pr.find(W + name) is not None and (pr.find(W + name).get(W + "val") or "true") not in ("0", "false", "none")  # noqa: E731
        lead = s[: len(s) - len(s.lstrip())]
        trail = s[len(s.rstrip()):]
        core = s.strip()
        if on("strike") or on("dstrike"):
            core = f"~~{core}~~"
        if on("highlight"):
            core = f"=={core}=="
        if on("i"):
            core = f"*{core}*"
        if on("b"):
            core = f"**{core}**"
        return lead + core + trail

    lines: list[str] = []
    counters: dict[tuple[str, int], int] = {}
    body = doc.find(W + "body")
    for el in (body if body is not None else []):
        if el.tag == W + "tbl":
            rows = []
            for tr in el.findall(W + "tr"):
                rows.append([re.sub(r"\s+", " ", " ".join(runs(p) for p in tc.iter(W + "p"))).strip().replace("|", "\\|")
                             for tc in tr.findall(W + "tc")])
            rows = [r for r in rows if any(c for c in r)]
            if rows:
                table = _table(rows, room)
                room -= sum(map(len, table))
                lines += ["", *table, ""]
            continue
        if el.tag != W + "p":
            continue
        pr = el.find(W + "pPr")
        style = ""
        ilvl, num_id = None, None
        if pr is not None:
            ps = pr.find(W + "pStyle")
            style = (ps.get(W + "val") or "") if ps is not None else ""
            np_ = pr.find(W + "numPr")
            if np_ is not None:
                il, ni = np_.find(W + "ilvl"), np_.find(W + "numId")
                ilvl = int(il.get(W + "val") or 0) if il is not None else 0
                num_id = ni.get(W + "val") if ni is not None else None
                if num_id == "0":
                    num_id = None
        text = runs(el).strip()
        if not text:
            lines.append("")
            continue
        m = re.match(r"(?i)heading\s?(\d)", style)
        if style.lower() == "title":
            if not title:
                title = re.sub(r"[*~=]", "", text)
                continue
            lines += ["", "# " + text, ""]
        elif m:
            lines += ["", "#" * min(6, int(m.group(1)) + (0 if title else 0)) + " " + text, ""]
        elif num_id is not None or style.lower().startswith("list"):
            lvl = min(ilvl or 0, MAX_LEVEL)
            kind = fmt.get(num_id or "", {}).get(lvl, "bullet")
            ordered = kind not in ("bullet", "none", "")
            for k in [k for k in counters if k[0] == num_id and k[1] > lvl]:
                del counters[k]
            counters[(num_id, lvl)] = counters.get((num_id, lvl), 0) + 1
            if lines and lines[-1] == "" and len(lines) > 1 and re.match(r"\s*(?:- |\d+\. )", lines[-2]):
                lines.pop()  # no blank line between items of one list
            lines.append(IND * lvl + (f"{counters[(num_id, lvl)]}. " if ordered else "- ") + text)
        elif style.lower() in ("quote", "intensequote"):
            lines += ["", "> " + text, ""]
        else:
            lines += ["", text, ""]
    return title, tidy("\n".join(lines))


def _read_member(z: zipfile.ZipFile, name: str, limit: int) -> bytes:
    info = z.getinfo(name)
    if info.file_size > limit:
        raise ImportError_(f"{name} is too big")
    with z.open(info) as f:
        data = f.read(limit + 1)
    if len(data) > limit:
        raise ImportError_(f"{name} is too big")
    return data


# ---------------------------------------------------------------- text files
_NOTION_ID = re.compile(r"(?<!\s)\s+[0-9a-f]{32}$", re.I)  # Notion export names: "Page title 1a2b...(32 hex)"


def clean_title(name: str) -> str:
    stem = PurePosixPath(name.replace("\\", "/")).stem
    stem = _NOTION_ID.sub("", stem)
    return re.sub(r"\s+", " ", stem.replace("_", " ")).strip() or "Imported note"


def text_note(name: str, text: str) -> dict:
    """A Markdown or plain-text file as {title, body, tags, private?}. YAML frontmatter (Obsidian, Bear, Logseq exports)
    gives the title and tags; else a first-line "# Heading" becomes the title; else the file name. private: the
    frontmatter says so (as app/privacy.py reads it), also when the rest of it can't be read."""
    text = text.lstrip("﻿").replace("\r\n", "\n").replace("\r", "\n")
    title, tags, private = "", [], False
    m = re.match(r"---\n(.*?)\n---[ \t]*(?:\n|$)", text, re.S)
    if m:
        try:
            fm = load_frontmatter(m.group(1))
        except yaml.YAMLError:
            fm = None
            line = re.search(r"^private\s*:\s*(.*)$", m.group(1), re.M | re.I)
            private = bool(line) and privacy.explicit_flag({"private": line[1].split("#")[0].strip(" \t\"'")}) is not False
        if isinstance(fm, dict):
            private = privacy.explicit_flag({"_extra": fm}) is True
            text = text[m.end():]
            t = fm.get("title")
            title = str(t).strip() if isinstance(t, (str, int, float)) else ""
            raw = fm.get("tags") or fm.get("tag") or []
            if isinstance(raw, str):
                raw = re.split(r"[,\s]+", raw)
            elif not isinstance(raw, (list, dict)):  # tags: 2024
                raw = [raw]
            tags = [str(x).strip().lstrip("#") for x in raw if isinstance(x, (str, int)) and str(x).strip()]
    body = text.strip("\n")
    if not title:
        h = re.match(r"#\s+(.+)", body)
        if h:
            title = h.group(1).strip()   # (without the #s that may close a heading)
            title = title.rstrip("#").rstrip() or title
            rest = body[h.end():]        # from the first line with something on it, its indent kept
            body = rest[len(rest[:len(rest) - len(rest.lstrip())].rpartition("\n")[0]):].lstrip("\n") if rest.strip() else ""
    if not title:
        title = clean_title(name)
    return {"title": title[:300], "body": body.rstrip() + ("\n" if body.strip() else ""), "tags": tags[:30],
            **({"private": True} if private else {})}


def _decode(data: bytes) -> str:
    for enc in ("utf-8-sig", "utf-16") if data[:2] in (b"\xff\xfe", b"\xfe\xff") else ("utf-8-sig",):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            pass
    return data.decode("cp1252", "replace")


def _html_title(src: str) -> str:
    for tag in ("title", "h1"):
        a = re.search(rf"<{tag}[^<>]*>", src, re.I)
        b = re.compile(rf"</{tag}>", re.I).search(src, a.end()) if a else None
        if b:
            return re.sub(r"\s+", " ", html_mod.unescape(no_tags(src[a.end():b.start()]))).strip()
    return ""


def one_note(name: str, data: bytes) -> dict:
    """A single note file -> {title, body, tags, name}. Raises ImportError_ for a type it doesn't read."""
    ext = PurePosixPath(name.lower()).suffix
    if len(data) > MAX_FILE:
        raise ImportError_("bigger than 20 MB")
    if ext in TEXT_EXT:
        out = text_note(name, _decode(data))
    elif ext in HTML_EXT:
        src = _decode(data)
        title = _html_title(src) or clean_title(name)
        body = html_to_markdown(src)
        # the title is also the page's first heading (Notion, Evernote, OneNote exports): don't say it twice
        body = re.sub(r"\A#{1,6}\s+" + re.escape(title) + r"\s*\n+", "", body)
        out = {"title": title[:300], "body": body + ("\n" if body else ""), "tags": []}
    elif ext in DOCX_EXT:
        title, body = docx_to_markdown(data)
        out = {"title": (title or clean_title(name))[:300], "body": body + ("\n" if body else ""), "tags": []}
    else:
        raise ImportError_("not a kind of file research brain reads as notes")
    out["name"] = name
    return out


def _why(e: Exception) -> str:
    return str(e) if isinstance(e, ImportError_) else "damaged, or written in a way research brain can't read"


def notes_from_file(name: str, data) -> tuple[list[dict], list[dict]]:
    """(notes, skipped) from one uploaded file; a .zip gives every note file inside it (folders become tags
    only through their own frontmatter; nothing outside the zip is touched). `data`: the file's bytes, or the
    path of the file on disk (an upload, app/uploads.py): a zip is then read from the disk one note at a time,
    and a single file is read only when it is within the size a note may have. What a zip holds besides notes is in
    `skipped` as one row a kind, with its `count`."""
    on_disk = not isinstance(data, (bytes, bytearray))
    if PurePosixPath(name.lower()).suffix != ".zip":
        try:
            if on_disk:
                if os.path.getsize(data) > MAX_FILE:
                    raise ImportError_("bigger than 20 MB")
                with open(data, "rb") as f:
                    data = f.read(MAX_FILE + 1)
            return [one_note(name, data)], []
        except Exception as e:  # noqa: BLE001
            return [], [{"name": name, "why": _why(e)}]
    try:
        z = zipfile.ZipFile(str(data) if on_disk else io.BytesIO(data))
    except zipfile.BadZipFile:
        return [], [{"name": name, "why": "not a zip file that can be opened"}]
    notes, skipped, total = [], [], 0
    others: dict[str, list[str]] = {}  # why -> the files left out for it: hundreds of pictures are one line
    for info in z.infolist():
        n = info.filename
        parts = PurePosixPath(n).parts
        if info.is_dir() or not parts:
            continue
        if ".." in parts:
            others.setdefault("its path leads out of the zip", []).append(n)
            continue
        if any(p.startswith(".") or p == "__MACOSX" for p in parts):  # (the system's and the editor's own files)
            continue
        if PurePosixPath(n.lower()).suffix not in NOTE_EXT:
            others.setdefault("not a kind of file research brain reads as notes", []).append(n)
            continue
        if len(notes) >= MAX_ZIP_NOTES:
            skipped.append({"name": n, "why": f"more than {MAX_ZIP_NOTES} notes in one zip"})
            break
        total += info.file_size
        if total > MAX_ZIP_TOTAL or info.file_size > MAX_FILE:
            skipped.append({"name": n, "why": "too big"})
            continue
        try:
            notes.append(one_note(n, _read_member(z, n, MAX_FILE)))
            total += max(0, len(notes[-1]["body"]) - info.file_size)  # (one that grew counts for what it became)
        except Exception as e:  # noqa: BLE001  (one damaged file: the others still come in)
            skipped.append({"name": n, "why": "protected with a password" if info.flag_bits & 1 else _why(e)})
    skipped += [{"name": f[0] + (f" and {len(f) - 1} more" if len(f) > 1 else ""), "why": why, "count": len(f)} for why, f in others.items()]
    if not notes and not skipped:
        skipped.append({"name": name, "why": "no .md, .txt, .html or .docx files inside"})
    return notes, skipped


# ---------------------------------------------------------------- handwriting: photos -> PDF, PDF -> images
@alone
def images_to_pdf(jpegs: list, dest: Path) -> int:
    """One PDF page per JPEG photo (the browser turns PNG/HEIC/WebP into JPEG first), each page the photo's
    shape at 150 dpi. Returns the page count. Each photo: its bytes, or the path of its file (read one at a time)."""
    import pypdfium2 as pdfium
    pdf = pdfium.PdfDocument.new()
    try:
        for data in jpegs:
            if not isinstance(data, (bytes, bytearray)):
                data = Path(data).read_bytes()
            if data[:3] != b"\xff\xd8\xff":
                raise ImportError_("a photo isn't a JPEG image")
            img = pdfium.PdfImage.new(pdf)
            img.load_jpeg(io.BytesIO(data), inline=True)
            w, h = img.get_px_size()
            if not w or not h:
                raise ImportError_("a photo couldn't be read")
            scale = 72 / 150 if max(w, h) > 1400 else 72 / 96
            pw, ph = w * scale, h * scale
            img.set_matrix(pdfium.PdfMatrix().scale(pw, ph))
            page = pdf.new_page(pw, ph)
            page.insert_obj(img)
            page.gen_content()
        pdf.save(str(dest))
        return len(pdf)
    finally:
        pdf.close()


def pdf_page_png(path: Path, i: int, long_side: int = 1400) -> bytes:
    """Page i (from 0) as a PNG, drawn in the limited child process; IndexError past the last page."""
    from .slides_paperfig import crop
    return crop(path, i + 1, long_side=long_side, scale=4.0)


def pdf_pages_png(path: Path, max_pages: int = 20, long_side: int = 1600) -> list[bytes]:
    """The first pages of a PDF as PNGs about `long_side` pixels on their long side (enough to read handwriting)."""
    from .pdftext import PdfError
    from .slides_paperfig import crops
    drawn = crops(path, range(1, max_pages + 1), long_side=long_side, scale=4.0)
    if why := next((p for _n, p in drawn if isinstance(p, str)), ""):  # (never the notes with a page left out)
        raise PdfError(why)
    return [p for _n, p in drawn if p is not None]


TRANSCRIBE_SYSTEM = (
    "You transcribe a person's own handwritten notes into Markdown, exactly as written. Keep their words, order "
    "and structure: headings for titles, nested bullets (4 spaces per level) for indented points, numbered "
    "lists, - [ ] for boxes, **bold** for underlined or emphasised words, > for quotes. Equations go in LaTeX: "
    "$...$ inline, $$...$$ on their own line. A diagram or sketch becomes one line: *[sketch: what it shows]*. "
    "A word you can't read becomes [?]. Don't add, summarise, correct or comment; no preamble. Separate pages "
    "with a line holding only ---.")


def transcribe(backend, pngs: list[bytes], hint: str = "", note_id: str = "") -> str:
    """The pages written out as Markdown by `backend`, which must read images (Backend.reads_images). The request
    goes the way of every send (agents.guard_send: the plan's buffer, the privacy check, the log). You agreed to send
    this note, so its own title may go; a title that holds another private note's text is refused."""
    from . import agents, privacy
    if not getattr(backend, "reads_images", False):
        raise ImportError_(f"{backend.name} can't read images here. Keep the scan as it is, or choose Claude Code "
                           "or a local vision model in Settings → AI.")
    n = len(pngs)
    if privacy.find_leaks(hint) == [note_id]:  # so long that the check would take it for the note's text: the pages say it
        hint = ""
    prompt = (f"Transcribe these {n} page{'s' if n != 1 else ''} of handwritten notes." if n
              else "Transcribe these notes.") + (f" They're titled “{hint}”." if hint else "")
    images = [("image/png", base64.b64encode(p).decode("ascii")) for p in pngs]
    (prompt,) = agents.guard_send(backend, "transcribe", prompt, sources=[note_id] if note_id else None,
                                  pictures=len(images))
    md = backend.ask_images(prompt, images, system=TRANSCRIBE_SYSTEM)
    md = (md or "").strip()
    m = re.match(r"```(?:markdown|md)?[^\S\n]*\n", md)
    if m and md.endswith("\n```") and len(md) - 4 >= m.end():  # all of it in a fence
        md = md[m.end():-4]
    return tidy(md)
