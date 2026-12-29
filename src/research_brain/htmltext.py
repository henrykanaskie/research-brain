"""HTML from outside, made ready for the standard library's HTMLParser."""
from __future__ import annotations

import re


def closed(src: str) -> str:
    """`src` without its <!-- comments --> and <![if ...]> marks, and without what is begun and never ended: a comment
    or a tag still open at the end, which a browser drops too. HTMLParser before Python 3.12.11 looked for the end of
    each of those again from every one of them, so a page of a few hundred kilobytes could keep it busy for hours."""
    out, i = [], 0
    while (a := src.find("<!--", i)) >= 0:
        out.append(src[i:a])
        b = src.find("-->", a + 4)
        if b < 0:
            i = len(src)
            break
        i = b + 3
    src = re.sub(r"<!\[[^>]*(?:>|$)", "", "".join(out) + src[i:])
    end = src.rfind(">") + 1
    m = re.compile(r"<[a-zA-Z/!?]").search(src, end)
    return src[:m.start()] if m else src


def words(src: str) -> str:
    """The same for a title or an abstract, where a "<" that begins no whole tag is a sign and not an unfinished tag:
    "Order at T <Tc" keeps its end."""
    return closed(re.sub(r"<(?![a-zA-Z/!?][^<>]*>)", "&lt;", src))
