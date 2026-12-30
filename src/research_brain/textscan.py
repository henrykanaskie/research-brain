r"""Linear-time scans for patterns whose regex went quadratic on long runs.

Python's re keeps the GIL for the whole of one match, so a regex that rescans the rest of a long run from every
character of it (a pasted wall of "[[" or backticks, a PDF full of them) stops the whole server, chat included.
These give exactly the matches the old regexes did (tests/test_import_long_inputs.py fuzzes them against the
originals), in one pass.
"""
from __future__ import annotations

import bisect
import re



def wikilink_spans(text: str) -> list[tuple[int, int]]:
    r"""(start, end) of every match of re.finditer(r"\[\[[^\]]*\]\]", text).

    From a "[[" the match depends only on the first "]" after it: "]]" there closes it, anything else fails it and
    every other "[[" before that "]" (they reach the same "]"), so the scan goes on after it."""
    out, pos = [], 0
    while True:
        i = text.find("[[", pos)
        if i < 0:
            return out
        k = text.find("]", i + 2)
        if k < 0:
            return out
        if text.startswith("]]", k):
            out.append((i, k + 2))
            pos = k + 2
        else:
            pos = k + 1


def sub_wikilinks(text: str, repl) -> str:
    r"""re.sub(r"\[\[([^\]|]*\|)?([^\]]*)\]\]", ...) with repl(inner) given what is between the brackets."""
    out, last = [], 0
    for a, b in wikilink_spans(text):
        out.append(text[last:a])
        out.append(repl(text[a + 2:b - 2]))
        last = b
    out.append(text[last:])
    return "".join(out)


class Closed:
    """A pattern whose matches end in `close`, used only as far as the last one in the text: from there on it would
    read to the end of the text, for nothing, from every place where it can begin."""
    def __init__(self, pattern: str, close: str, flags: int = 0):
        self.rx, self.close = re.compile(pattern, flags), close

    def _head(self, text: str) -> int:
        k = text.rfind(self.close)
        return 0 if k < 0 else k + len(self.close)

    def finditer(self, text: str):
        return self.rx.finditer(text[:self._head(text)])

    def sub(self, by, text: str) -> str:
        k = self._head(text)
        return self.rx.sub(by, text[:k]) + text[k:]


_TAG = Closed(r"<[^>]+>", ">")


def no_tags(text: str, by: str = "") -> str:
    """The text without its HTML tags."""
    return _TAG.sub(by, text)


def json_object(text: str) -> str:
    r"""What re.search(r"\{.*\}", text, re.S) finds (from the first "{" to the last "}"), or ""."""
    a, b = text.find("{"), text.rfind("}")
    return text[a:b + 1] if 0 <= a < b else ""


def math_spans(rx: re.Pattern, text: str):
    r"""rx.finditer(text) for a pattern of the maths in a text, as (match, the group that holds it, its LaTeX). A \( or \[
    with no \) or \] after it is hidden from the pattern: it read to the end of the text from each of them."""
    s = text
    for opens, closes in (("\\(", "\\)"), ("\\[", "\\]")):
        k = s.rfind(closes) + 1
        if s.find(opens, k) >= 0:
            s = s[:k] + s[k:].replace(opens, "\\\0")
    for m in rx.finditer(s):
        g = m.lastindex
        yield m, g, text[m.start(g):m.end(g)]


def code_spans(text: str) -> list[tuple[int, int]]:
    r"""(start, end) of every match of app/server.py's _CODE_RE:

        (?:^|(?<=\n))[ \t]*(`{3,}|~{3,})[^\n]*\n[\s\S]*?(?:\n[ \t]*\1[ \t]*(?=\n|$)|$)  a fenced block
        |(`+)(?!`)[\s\S]*?[^`]\2(?!`)                                                   inline code

    The inline part tried every backtick of a long run and scanned to the end from each (quadratic); here the
    closing run is looked up among the runs of backticks by its length."""
    n = len(text)
    runs: list[tuple[int, int]] = []  # maximal runs of backticks: (start, length)
    by_len: dict[int, list[int]] = {}
    i = text.find("`")
    while i >= 0:
        j = i
        while j < n and text[j] == "`":
            j += 1
        runs.append((i, j - i))
        by_len.setdefault(j - i, []).append(i)
        i = text.find("`", j)
    run_starts = [r[0] for r in runs]

    def fenced(p: int) -> int | None:
        k = p
        while k < n and text[k] in " \t":
            k += 1
        if k >= n or text[k] not in "`~":
            return None
        m = k
        while m < n and text[m] == text[k]:
            m += 1
        if m - k < 3:
            return None
        fence = text[k:m]  # greedy: the whole run (a shorter one never helps, the end of text always closes)
        nl = text.find("\n", m)
        if nl < 0:
            return None
        body = nl + 1
        dollar = n - 1 if (n and text[-1] == "\n" and n - 1 >= body) else n  # the first place $ holds
        x = text.find("\n", body)
        while 0 <= x <= dollar:  # the closing line, tried before $ at the same place (lazy body)
            j = x + 1
            while j < n and text[j] in " \t":
                j += 1
            if text.startswith(fence, j):
                e = j + len(fence)
                while e < n and text[e] in " \t":
                    e += 1
                if e == n or text[e] == "\n":
                    return e
            x = text.find("\n", x + 1)
        return dollar

    def inline(p: int) -> int | None:
        r = bisect.bisect_right(run_starts, p) - 1
        rs, rl = runs[r]
        end_run = rs + rl
        want = end_run - p  # (`+)(?!`): from p to the end of its run
        cands = by_len.get(want) or []
        c = bisect.bisect_right(cands, end_run)  # a run of exactly that length, after a non-backtick
        return cands[c] + want if c < len(cands) else None

    out: list[tuple[int, int]] = []
    pos, nl_at, bt_at = 0, -2, -2  # the next newline and backtick from pos, found again only once pos passes them
    while pos < n:
        if pos == 0 or text[pos - 1] == "\n":
            ls = pos
        else:
            if nl_at != -1 and nl_at < pos:
                nl_at = text.find("\n", pos)
            ls = nl_at + 1 if 0 <= nl_at < n - 1 else -1
        if bt_at != -1 and bt_at < pos:
            bt_at = text.find("`", pos)
        bt = bt_at
        cand = [c for c in (ls, bt) if c >= 0]
        if not cand:
            break
        p = min(cand)
        end = None
        if p == 0 or text[p - 1] == "\n":
            end = fenced(p)
        if end is None and text[p] == "`":
            end = inline(p)
        if end is None:
            pos = p + 1
        else:
            out.append((p, end))
            pos = end if end > p else p + 1
    return out
