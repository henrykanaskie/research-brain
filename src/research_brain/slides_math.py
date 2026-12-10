"""Real equations on slides: LaTeX in slide text becomes PowerPoint's own maths (OMML) in the file and is measured
for the layout; the preview draws the same LaTeX with KaTeX (static/slides.js).

  canonical(text)        slide text with its maths in one form: "$...$" in a line of text, "$$...$$" for an equation on
                         a line of its own ("\\(...\\)" and "\\[...\\]" are rewritten). LaTeX this module cannot set is
                         turned into readable characters (app/texplain.py) and returned as missed, so nothing broken
                         ever reaches a slide. A price ("$5 and $10") is not maths.
  split(text)            canonical text as [("t", text) | ("m", latex) | ("d", latex)]
  omml(latex, ...)       one equation as an <a14:m> element (a string), as PowerPoint writes it
  box(latex, display)    (width, ascent, depth) of an equation in ems: what the layout measures with
  plain_text(text)       text with its maths as readable characters (speaker notes, alt text, word counts, and the
                         run a reader without OMML shows: Keynote)

The parser covers what scientific slides use: fractions, sub and superscripts, roots, sums, integrals and products
with limits, Greek, operators and relations, accents, matrices, cases, aligned lines, brackets that grow, text in
maths, functions, styles (bold, roman, blackboard, calligraphic). Anything else raises Unsupported.
"""
from __future__ import annotations

import re
from functools import lru_cache
from xml.sax.saxutils import escape

from . import texplain as T

M_NS = "http://schemas.openxmlformats.org/officeDocument/2006/math"
A_NS = "http://schemas.openxmlformats.org/drawingml/2006/main"
A14_NS = "http://schemas.microsoft.com/office/drawing/2010/main"
MC_NS = "http://schemas.openxmlformats.org/markup-compatibility/2006"
MATH_FONT = "Cambria Math"  # the font PowerPoint sets equations in (it comes with Office)
ZW = "\u200b"  # in a slot LaTeX left empty: PowerPoint draws a dotted placeholder box for a truly empty one


class Unsupported(ValueError):
    """LaTeX this module does not set as real maths (the caller falls back to plain characters)."""


# ---------------------------------------------------------------- what is maths in a line of text
_SPAN = re.compile(r"(?<!\\)\$\$([\s\S]+?)(?<!\\)\$\$|\\\[([\s\S]+?)\\\]|\\\(([\s\S]+?)\\\)"
                   r"|(?<![\\$])\$(?![\s$])((?:\\[\s\S]|[^$\\\n])+?)(?<![\s\\])\$(?!\$)")
_MARK = re.compile(r"[\\^_{}=]")
_WORD = re.compile(r"(?<![\\A-Za-z])[A-Za-z]{2,}")


def _scan(text: str) -> list[tuple[int, int, str, str]]:
    """The maths in text: (start, end, kind, latex) with kind "m" in the line, "d" on a line of its own, "flat" for
    a number with words between dollar signs (read as before: plain characters). A dollar sign with a number after
    the closing one is a price and is left alone."""
    out = []
    for m in _SPAN.finditer(text):
        d1, d2, i1, i2 = m.groups()
        if i2 is not None:
            if text[m.end():m.end() + 1].isdigit():
                continue  # "$5 and $10"
            if i2[:1].isdigit() and not _MARK.search(i2) and _WORD.search(i2):
                out.append((m.start(), m.end(), "flat", i2))
                continue
            out.append((m.start(), m.end(), "m", i2))
        elif i1 is not None:
            out.append((m.start(), m.end(), "m", i1))
        else:
            out.append((m.start(), m.end(), "d", d1 if d1 is not None else d2))
    return out


def has(text) -> bool:
    """Whether text may hold maths (a quick test before anything slower)."""
    return isinstance(text, str) and ("$" in text or "\\(" in text or "\\[" in text)


def _tidy(latex: str) -> str:
    return re.sub(r"\s+", " ", latex).strip()


def canonical(text: str, display: bool = True) -> tuple[str, list[str]]:
    """(text with its maths in canonical form, the LaTeX that had to be written as plain characters). display False:
    an equation on a line of its own is set in the line (a title, a table cell)."""
    s = str(text or "")
    if not has(s):
        return s, []
    out, missed, at = [], [], 0
    for a, b, kind, latex in _scan(s):
        out.append(s[at:a])
        at = b
        body = _tidy(latex)
        if not body:
            continue
        if kind == "flat":
            out.append(T.math(body))
        elif "$" in body.replace("\\$", "") or not supported(body):
            out.append(T.math(body))
            if kind != "flat":
                missed.append(body)
        elif kind == "d" and display:
            out.append(f"$${body}$$")
        else:
            out.append(f"${body}$")
    out.append(s[at:])
    return "".join(out), missed


def split(text: str) -> list[tuple[str, str]]:
    """Canonical text in pieces: ("t", text), ("m", latex in the line), ("d", latex on its own line)."""
    s = str(text or "")
    if not has(s):
        return [("t", s)] if s else []
    out, at = [], 0
    for a, b, kind, latex in _scan(s):
        body = _tidy(latex)
        if kind == "flat" or not body or not supported(body):
            continue
        if a > at:
            out.append(("t", s[at:a]))
        out.append((kind, body))
        at = b
    if at < len(s):
        out.append(("t", s[at:]))
    return out


def has_math(text) -> bool:
    return has(text) and any(k != "t" for k, _ in split(text))


def display_only(text) -> str | None:
    """The LaTeX of a text that is one equation on a line of its own, else None."""
    if not has(text):
        return None
    parts = [(k, v) for k, v in split(text) if k != "t" or v.strip()]
    return parts[0][1] if len(parts) == 1 and parts[0][0] == "d" else None


def plain_text(text) -> str:
    """Text with its maths as readable characters ("σⱼ ≈ 10⁻¹⁷")."""
    s = str(text or "")
    if not has(s):
        return s
    return "".join(v if k == "t" else T.math(v) for k, v in split(s)) if has_math(s) else s


def segments(text: str) -> list[dict]:
    """For the preview: [{"t": text} | {"m": latex, "p": plain characters, "d": on its own line}]."""
    return [{"t": v} if k == "t" else {"m": v, "p": T.math(v), **({"d": True} if k == "d" else {})} for k, v in split(text)]


def clip(s: str, cap: int, cut) -> str:
    """cut(s, cap) (app/slides.py _clip), never ending inside an equation: one the cut would break is left out."""
    if len(s) <= cap or not has(s):
        return cut(s, cap)
    out = cut(s, cap)
    kept = len(out.rstrip("…"))
    for a, b, kind, _ in _scan(s):
        if a < kept < b or (a < kept and b > cap):
            return s[:a].rstrip(" ,;:([{-/") + "…"
    return out


# ---------------------------------------------------------------- LaTeX to a tree
# A node is a tuple: ("row", [nodes]) ("run", text, style, class) ("txt", text) ("frac", num, den, bar)
# ("sub", e, sub) ("sup", e, sup) ("subsup", e, sub, sup) ("rad", deg | None, e) ("nary", chr, sub, sup, e, integral)
# ("d", beg, end, [e], sep) ("acc", chr, e) ("bar", pos, e) ("grp", chr, pos, e) ("low", e, lim) ("upp", e, lim)
# ("func", name, e) ("mat", rows, align) ("eqarr", rows) ("box", e) ("phant", e)
# A run's style is a string of flags: p upright, b bold, i italic, and a script name after ":" ("p:double-struck").
REL = {"leq", "le", "geq", "ge", "neq", "ne", "approx", "sim", "simeq", "propto", "rightarrow", "to", "leftarrow", "gets",
       "leftrightarrow", "Rightarrow", "Leftarrow", "Leftrightarrow", "longrightarrow", "Longrightarrow", "mapsto", "in",
       "notin", "subset", "supset", "subseteq", "supseteq", "equiv", "ll", "gg", "parallel", "perp", "mid", "iff",
       "implies", "gtrsim", "lesssim", "gtrapprox", "lessapprox", "nless", "ngtr", "leqslant", "geqslant", "lt", "gt",
       "cong", "doteq", "prec", "succ", "preceq", "succeq", "ni", "vdash", "models", "uparrow", "downarrow",
       "longleftarrow", "hookrightarrow", "rightleftharpoons", "leftrightarrows", "asymp", "nsim", "ncong", "nmid"}
BIN = {"times", "cdot", "pm", "mp", "div", "cap", "cup", "star", "ast", "odot", "otimes", "oplus", "wedge", "vee",
       "land", "lor", "setminus", "circ", "bullet", "cdotp", "ominus", "sqcup", "sqcap", "uplus", "amalg", "diamond"}
MORE = {"cong": "≅", "doteq": "≐", "prec": "≺", "succ": "≻", "preceq": "⪯", "succeq": "⪰", "ni": "∋", "vdash": "⊢",
        "models": "⊨", "hookrightarrow": "↪", "longleftarrow": "⟵", "rightleftharpoons": "⇌", "leftrightarrows": "⇆",
        "top": "⊤", "bot": "⊥", "Box": "□", "diamond": "⋄", "wp": "℘", "imath": "ı", "jmath": "ȷ", "ominus": "⊖",
        "sqcup": "⊔", "sqcap": "⊓", "uplus": "⊎", "amalg": "⨿", "vdots": "⋮", "ddots": "⋱", "dotsc": "…", "dotsb": "⋯",
        "dotsm": "⋯", "dotso": "…", "gets": "←", "asymp": "≍", "nsim": "≁", "ncong": "≇", "nmid": "∤", "backslash": "\\",
        "varkappa": "ϰ", "digamma": "ϝ", "eth": "ð", "nexists": "∄", "mho": "℧", "flat": "♭", "sharp": "♯",
        "natural": "♮", "clubsuit": "♣", "spadesuit": "♠", "heartsuit": "♡", "diamondsuit": "♢", "lbrack": "[",
        "rbrack": "]", "sum": "∑", "epsilon": "ϵ", "varepsilon": "ε", "phi": "ϕ", "varphi": "φ", "Angstrom": "Å"}
NARY = {"sum": "∑", "prod": "∏", "coprod": "∐", "int": "∫", "iint": "∬", "iiint": "∭", "oint": "∮", "bigcup": "⋃",
        "bigcap": "⋂", "bigoplus": "⨁", "bigotimes": "⨂", "bigvee": "⋁", "bigwedge": "⋀", "bigsqcup": "⨆",
        "bigodot": "⨀", "biguplus": "⨄", "oiint": "∯", "intop": "∫", "smallint": "∫"}
INTEGRALS = {"∫", "∬", "∭", "∮", "∯"}
LIMLIKE = {"lim", "max", "min", "sup", "inf", "liminf", "limsup", "det", "gcd", "Pr", "argmax", "argmin"}
FUNCS = (T.FUNC | {"arcsec", "arccsc", "arccot", "sech", "csch", "argmax", "argmin", "rank", "span", "diag", "var", "cov",
                   "Var", "Cov", "supp", "vol", "const", "curl", "grad"}) - {"mod", "bmod", "pmod"}
ACCENTS = {"hat": "\u0302", "widehat": "\u0302", "tilde": "\u0303", "widetilde": "\u0303", "vec": "\u20d7",
           "overrightarrow": "\u20d7", "dot": "\u0307", "ddot": "\u0308", "dddot": "\u20db", "check": "\u030c",
           "breve": "\u0306", "acute": "\u0301", "grave": "\u0300", "mathring": "\u030a", "bar": "\u0305",
           "overleftarrow": "\u20d6"}
SPACES = {",": "\u2009", "thinspace": "\u2009", ":": "\u205f", ">": "\u205f", "medspace": "\u205f", ";": "\u2005",
          "thickspace": "\u2005", " ": "\u00a0", "space": "\u00a0", "nobreakspace": "\u00a0", "quad": "\u2003",
          "qquad": "\u2003\u2003", "enspace": "\u2002", "enskip": "\u2002"}
SKIP = {"displaystyle", "textstyle", "scriptstyle", "scriptscriptstyle", "limits", "nolimits", "nonumber", "notag",
        "hline", "centering", "big", "Big", "bigg", "Bigg", "bigl", "bigr", "Bigl", "Bigr", "biggl", "biggr", "Biggl",
        "Biggr", "bigm", "Bigm", "biggm", "Biggm", "!", "negthinspace", "mathstrut", "strut", "allowbreak", "relax",
        "normalsize", "small", "large", "nobreak", "mathsurround", "/", "protect", "noindent", "mathord", "mathbin",
        "mathrel", "mathopen", "mathclose", "mathpunct", "mathinner", "mathop", "ensuremath"}
SKIP_ARG = {"label", "tag", "tag*", "color", "vspace", "hspace", "vspace*", "hspace*", "kern", "mkern", "mskip", "hskip"}
STYLES = {"mathrm": "p", "mathbf": "b", "boldsymbol": "bi", "bm": "bi", "mathit": "i", "mathbb": "p:double-struck",
          "mathcal": "p:script", "mathscr": "p:script", "mathfrak": "p:fraktur", "mathsf": "p:sans-serif",
          "mathtt": "p:monospace", "mathnormal": "", "symbf": "b", "symbb": "p:double-struck", "symcal": "p:script",
          "pmb": "bi", "symup": "p", "mathup": "p"}
TEXTS = {"text": "", "textrm": "", "textnormal": "", "mbox": "", "hbox": "", "textsf": "", "texttt": "", "textup": "",
         "textbf": "b", "textit": "i", "emph": "i"}
DELIMS = {"(": "(", ")": ")", "[": "[", "]": "]", "|": "|", "/": "/", ".": "", "<": "⟨", ">": "⟩",
          "\\{": "{", "\\}": "}", "\\|": "‖", "\\lbrace": "{", "\\rbrace": "}", "\\langle": "⟨", "\\rangle": "⟩",
          "\\lfloor": "⌊", "\\rfloor": "⌋", "\\lceil": "⌈", "\\rceil": "⌉", "\\lvert": "|", "\\rvert": "|",
          "\\vert": "|", "\\lVert": "‖", "\\rVert": "‖", "\\Vert": "‖", "\\lbrack": "[", "\\rbrack": "]",
          "\\backslash": "\\", "\\uparrow": "↑", "\\downarrow": "↓", "\\lgroup": "(", "\\rgroup": ")"}
MATRICES = {"matrix": ("", ""), "pmatrix": ("(", ")"), "bmatrix": ("[", "]"), "Bmatrix": ("{", "}"), "vmatrix": ("|", "|"),
            "Vmatrix": ("‖", "‖"), "smallmatrix": ("", ""), "array": ("", ""), "matrix*": ("", ""), "pmatrix*": ("(", ")"),
            "bmatrix*": ("[", "]")}
LINES = {"aligned", "align", "align*", "split", "gathered", "gather", "gather*", "eqnarray", "eqnarray*", "alignedat",
         "multline", "multline*", "flalign", "flalign*"}
ONE = {"equation", "equation*", "displaymath", "math"}
_CHARS = {"+": ("+", "bin"), "-": ("−", "bin"), "*": ("∗", "bin"), "=": ("=", "rel"), "<": ("<", "rel"), ">": (">", "rel"),
          ":": (":", "rel"), ",": (",", "punct"), ";": (";", "punct"), "(": ("(", "open"), "[": ("[", "open"),
          ")": (")", "close"), "]": ("]", "close"), "/": ("/", "ord"), "|": ("|", "ord"), "!": ("!", "ord"),
          ".": (".", "ord"), "?": ("?", "ord"), "@": ("@", "ord"), "\"": ("″", "ord"), "`": ("‵", "ord")}
_UP_GREEK = {v for k, v in T.GREEK.items() if k[:1].isupper()}


_CMD = re.compile(r"\\([A-Za-z]+\*?|[\s\S])")


def _restyle(x, style: str):
    """A node with every run in it set in a style (\\mathbf{...}); a run already styled keeps its own."""
    if isinstance(x, list):
        return [_restyle(y, style) for y in x]
    if not isinstance(x, tuple) or not x:
        return x
    if x[0] == "run" and len(x) == 4:
        return ("run", x[1], x[2] or style, x[3])
    if x[0] == "txt":
        return x
    return tuple(_restyle(y, style) for y in x)


def _attr(v: str) -> str:
    return escape(v, {'"': "&quot;"})


def _run(text: str, style: str = "", cls: str = "ord"):
    return ("run", text, style, cls)


def _row(items: list):
    return items[0] if len(items) == 1 else ("row", items)


class _Parser:
    def __init__(self, src: str):
        self.s, self.i, self.n = src, 0, len(src)
        self.depth = 0

    # -- tokens
    def peek(self):
        s, n = self.s, self.n
        i = self.i
        while i < n and s[i].isspace():
            i += 1
        if i >= n:
            self.i = i
            return None, "", i
        if s[i] == "\\":
            m = _CMD.match(s, i)
            if not m:
                raise Unsupported("\\")
            return "cmd", m.group(1), m.end()
        return "ch", s[i], i + 1

    def raw_group(self) -> str:
        """The text of a {group}, braces balanced, as written."""
        k, v, e = self.peek()
        if k != "ch" or v != "{":
            if k is None:
                raise Unsupported("a missing {")
            self.i = e
            return ("\\" + v) if k == "cmd" else v
        depth, j = 0, e - 1
        while j < self.n:
            c = self.s[j]
            if c == "\\":
                j += 2
                continue
            if c == "{":
                depth += 1
            elif c == "}":
                depth -= 1
                if depth == 0:
                    out = self.s[e:j]
                    self.i = j + 1
                    return out
            j += 1
        raise Unsupported("an unclosed {")

    def optional(self) -> str | None:
        """An [optional] argument's text, None when there is none."""
        k, v, e = self.peek()
        if k == "ch" and v == "[":
            j = self.s.find("]", e)
            if j >= 0:
                self.i = j + 1
                return self.s[e:j]
        return None

    def delim(self) -> str:
        k, v, e = self.peek()
        key = ("\\" + v) if k == "cmd" else v
        if k is None or key not in DELIMS:
            raise Unsupported(f"the bracket {key!r}")
        self.i = e
        return DELIMS[key]

    # -- rows and atoms
    def row(self) -> list:
        out = []
        while True:
            k, v, e = self.peek()
            if k is None or (k == "ch" and v in "}&") or (k == "cmd" and v in ("\\", "end", "right", "middle", "cr")):
                break
            self.i = e
            node = self.atom(k, v)
            if node is None:
                continue
            out.append(self.scripts(node))
        return _bind(out)

    def group(self):
        """The row up to the closing brace (the opening one is already read)."""
        self.depth += 1
        if self.depth > 40:
            raise Unsupported("too deeply nested")
        items = self.row()
        k, v, e = self.peek()
        if k != "ch" or v != "}":
            raise Unsupported("an unclosed {")
        self.i = e
        self.depth -= 1
        return _row(items) if items else ("row", [])

    def arg(self):
        k, v, e = self.peek()
        if k is None:
            raise Unsupported("a missing argument")
        self.i = e
        if k == "ch" and v == "{":
            return self.group()
        if k == "ch" and v.isdigit():
            return _run(v)
        if k == "ch" and v in "}&^_":
            raise Unsupported("a missing argument")
        node = self.atom(k, v, single=True)
        return node if node is not None else ("row", [])

    def scripts(self, base):
        sub = sup = None
        while True:
            k, v, e = self.peek()
            if k == "ch" and v in "^_":
                self.i = e
                a = self.arg()
                if v == "^":
                    sup = a if sup is None else ("row", [sup, a])
                else:
                    sub = a if sub is None else ("row", [sub, a])
            elif k == "ch" and v == "'":
                primes = ""
                while k == "ch" and v == "'":
                    self.i = e
                    primes += "′"
                    k, v, e = self.peek()
                p = _run({"′′": "″", "′′′": "‴"}.get(primes, primes), "p")
                sup = p if sup is None else ("row", [sup, p])
            elif k == "cmd" and v in ("limits", "nolimits"):
                self.i = e
            else:
                break
        if base[0] == "naryop":
            return ("naryop", base[1], sub, sup)
        if base[0] == "fn":
            return ("fn", base[1], sub, sup)
        if sub is None and sup is None:
            return base
        if base[0] == "grp" and base[2] == "bot" and sub is not None:
            base, sub = ("low", base, sub), None
        if base[0] == "grp" and base[2] == "top" and sup is not None:
            base, sup = ("upp", base, sup), None
        if sub is not None and sup is not None:
            return ("subsup", base, sub, sup)
        if sub is not None:
            return ("sub", base, sub)
        if sup is not None:
            return ("sup", base, sup)
        return base

    def atom(self, k, v, single: bool = False):
        if k == "ch":
            if v == "{":
                return self.group()
            if v in "^_'":
                self.i -= 1  # a script with nothing before it
                return _run(ZW)
            if v == "~":
                return _run("\u00a0")
            if v.isdigit():
                if not single:
                    m = re.compile(r"[0-9]*(?:\.[0-9]+)?").match(self.s, self.i)
                    v += m.group(0)
                    self.i = m.end()
                return _run(v)
            if v in _CHARS:
                return _run(_CHARS[v][0], "", _CHARS[v][1])
            if v in "$#":
                raise Unsupported(v)
            if v == "%":
                return _run("%")
            return _run(v, "p" if v in _UP_GREEK else "")
        return self.command(v)

    def command(self, name: str):
        if name in NARY:
            return ("naryop", NARY[name], None, None)
        if name in FUNCS:
            return ("fn", _run(name, "p", "op"), None, None)
        if name in MORE or name in T.GREEK or name in T.SYM:
            ch = MORE.get(name) or T.GREEK.get(name) or T.SYM[name]
            cls = "rel" if name in REL else "bin" if name in BIN else "punct" if name == "colon" else "ord"
            return _run(ch, "p" if ch in _UP_GREEK else "", cls)
        if name in SPACES:
            return _run(SPACES[name], "", "space")
        if name in SKIP:
            return None
        if name in SKIP_ARG:
            self.raw_group()
            return None
        if len(name) == 1 and name in "{}%&#_$":
            return _run(name, "p")
        if name == "|":
            return _run("‖")
        if name in ("frac", "dfrac", "tfrac", "cfrac"):
            num = self.arg()
            return ("frac", num, self.arg(), True)
        if name in ("binom", "dbinom", "tbinom"):
            num = self.arg()
            return ("d", "(", ")", [("frac", num, self.arg(), False)], "")
        if name == "sqrt":
            deg = self.optional()
            return ("rad", _row(_Parser(deg).top()) if deg and deg.strip() else None, self.arg())
        if name in ACCENTS:
            return ("acc", ACCENTS[name], self.arg())
        if name in ("overline", "underline"):
            return ("bar", "top" if name == "overline" else "bot", self.arg())
        if name in ("overbrace", "underbrace"):
            return ("grp", "⏞" if name == "overbrace" else "⏟", "top" if name == "overbrace" else "bot", self.arg())
        if name in ("overset", "stackrel", "underset"):
            lim = self.arg()
            return ("low" if name == "underset" else "upp", self.arg(), lim)
        if name in STYLES:
            return _restyle(self.arg(), STYLES[name])
        if name in TEXTS:
            raw = self.raw_group()
            if "$" in raw or "\\(" in raw:
                raise Unsupported("maths inside \\text")
            raw = re.sub(r"\\([%&$#_{} ])", r"\1", raw)
            raw = re.sub(r"\\(?:textbf|textit|emph|textrm|mathrm)\s*\{([^{}]*)\}", r"\1", raw)
            if "\\" in raw:
                raise Unsupported("a command inside \\text")
            return ("txt", raw.replace("{", "").replace("}", "").replace("~", "\u00a0"), TEXTS[name])
        if name in ("operatorname", "operatorname*", "DeclareMathOperator"):
            raw = re.sub(r"\\[,;: !]", " ", self.raw_group())
            if "\\" in raw:
                raise Unsupported("a command inside \\operatorname")
            return ("fn", _run(raw.replace("{", "").replace("}", ""), "p", "op"), None, None)
        if name == "left":
            beg = self.delim()
            parts, seps = [self.row()], []
            while True:
                k, v, e = self.peek()
                if k == "cmd" and v == "middle":
                    self.i = e
                    seps.append(self.delim())
                    parts.append(self.row())
                    continue
                if k == "cmd" and v == "right":
                    self.i = e
                    end = self.delim()
                    break
                raise Unsupported("\\left without \\right")
            if len(set(seps)) > 1:  # different bars in one bracket: one piece, the bars as ordinary characters
                flat = list(parts[0])
                for s_, p_ in zip(seps, parts[1:]):
                    flat += [_run(s_)] + list(p_)
                parts, seps = [flat], []
            return ("d", beg, end, [_row(p) if p else ("row", []) for p in parts], seps[0] if seps else "")
        if name == "begin":
            return self.environment(self.raw_group().strip())
        if name in ("boxed", "fbox"):
            return ("box", self.arg())
        if name in ("phantom", "hphantom", "vphantom"):
            return ("phant", self.arg())
        if name == "textcolor":
            self.raw_group()
            return self.arg()
        if name == "not":
            k, v, e = self.peek()
            if k is None:
                raise Unsupported("\\not")
            self.i = e
            node = self.atom(k, v, single=True)
            if not node or node[0] != "run":
                raise Unsupported("\\not")
            return ("run", {"=": "≠", "∈": "∉", "<": "≮", ">": "≯", "≡": "≢", "∼": "≁", "⊂": "⊄"}.get(node[1], node[1] + "\u0338"),
                    node[2], node[3])
        if name in ("bmod", "mod"):
            return ("txt", "\u2005mod\u2005", "")
        if name == "pmod":
            return ("row", [_run("\u2003", "", "space"), _run("(", "", "open"), ("txt", "mod\u2005", ""), self.arg(), _run(")", "", "close")])
        if name == "substack":
            inner = _Parser(self.raw_group())
            return ("eqarr", inner.lines()[0])
        if name == "mathchoice":
            a = self.arg()
            for _ in range(3):
                self.arg()
            return a
        raise Unsupported("\\" + name)

    def lines(self) -> tuple[list, int]:
        """Rows of an environment: ([[cell, ...], ...], the most cells in a row); cells are nodes."""
        rows, cur = [], []
        while True:
            cur.append(_row(self.row()))
            k, v, e = self.peek()
            if k == "ch" and v == "&":
                self.i = e
                continue
            if k == "cmd" and v in ("\\", "cr"):
                self.i = e
                self.optional()
                rows.append(cur)
                cur = []
                continue
            break
        rows.append(cur)
        rows = [r for r in rows if not (len(r) == 1 and r[0] == ("row", []))]  # a line break after the last row
        return rows, max([len(r) for r in rows] or [0])

    def environment(self, env: str):
        spec = ""
        if env in ("array", "alignedat", "subarray"):
            self.optional()
            spec = self.raw_group()
        elif env.endswith("matrix*"):
            self.optional()
        rows, most = self.lines()
        k, v, e = self.peek()
        if k != "cmd" or v != "end":
            raise Unsupported(f"\\begin{{{env}}} without \\end")
        self.i = e
        if self.raw_group().strip() != env:
            raise Unsupported(f"\\begin{{{env}}} closed by another \\end")
        if not rows:
            rows, most = [[("row", [])]], 1
        if env in MATRICES:
            beg, end = MATRICES[env]
            align = [c for c in spec if c in "lcr"] if env == "array" else []
            m = ("mat", [r + [("row", [])] * (most - len(r)) for r in rows], "".join(align))
            return ("d", beg, end, [m], "") if beg or end else m
        if env in ("cases", "dcases", "rcases"):
            m = ("mat", [r + [("row", [])] * (most - len(r)) for r in rows], "l" * most)
            return ("d", "" if env == "rcases" else "{", "}" if env == "rcases" else "", [m], "")
        if env in LINES or env == "subarray":
            return ("eqarr", rows)
        if env in ONE:
            return _row([c for r in rows for c in r])
        raise Unsupported(f"\\begin{{{env}}}")

    def top(self) -> list:
        """The whole source: one row, or lines when it has line breaks."""
        rows, most = self.lines()
        if self.i < self.n and self.s[self.i:].strip():
            k, v, _ = self.peek()
            raise Unsupported(("\\" + v) if k == "cmd" else f"a stray {v!r}")
        if len(rows) > 1 or most > 1:
            return [("eqarr", rows)]
        return _flat(rows[0][0]) if rows else []


def _flat(node) -> list:
    return list(node[1]) if node and node[0] == "row" else [node]


def _ends(it) -> bool:
    return it[0] == "run" and it[3] in ("rel", "punct", "close")


def _bind(items: list) -> list:
    """A row with each big operator (a sum, an integral) and each function given what it applies to: what follows it
    (PowerPoint's n-ary and function objects hold their operand)."""
    for i, it in enumerate(items):
        if it[0] == "naryop":
            j, depth = i + 1, 0
            while j < len(items):  # up to the next relation or comma, or the bracket that closes what it is in
                x = items[j]
                if x[0] == "run" and x[3] == "open":
                    depth += 1
                elif x[0] == "run" and x[3] == "close" and depth > 0:
                    depth -= 1
                elif _ends(x) and depth == 0:
                    break
                j += 1
            e = _bind(items[i + 1:j])
            return items[:i] + [("nary", it[1], it[2], it[3], _row(e) if e else ("row", []), it[1] in INTEGRALS)] + _bind(items[j:])
        if it[0] == "fn":
            name, sub, sup = it[1], it[2], it[3]
            if sub is not None and name[1] in LIMLIKE:
                name, sub = ("low", name, sub), None
            if sub is not None and sup is not None:
                name = ("subsup", name, sub, sup)
            elif sub is not None:
                name = ("sub", name, sub)
            elif sup is not None:
                name = ("sup", name, sup)
            rest = _bind(items[i + 1:])
            k = 0
            while k < len(rest) and rest[k][0] == "run" and rest[k][3] == "space":
                k += 1
            if k < len(rest) and not (rest[k][0] == "run" and rest[k][3] in ("rel", "punct", "close", "bin")):
                return items[:i] + [("func", name, rest[k])] + rest[k + 1:]
            return items[:i] + [name] + rest
    return items


@lru_cache(maxsize=2048)
def parse(latex: str):
    """The tree of one equation; raises Unsupported."""
    src = str(latex or "")
    if len(src) > 4000:
        raise Unsupported("too long")
    try:
        return ("row", _Parser(src).top())
    except RecursionError:
        raise Unsupported("too deeply nested") from None


@lru_cache(maxsize=4096)
def why_not(latex: str) -> str:
    """"" when the LaTeX can be set as real maths, else what stood in the way."""
    try:
        parse(latex)
        return ""
    except Unsupported as e:
        return str(e) or "LaTeX"


def supported(latex: str) -> bool:
    return not why_not(latex)


# ---------------------------------------------------------------- the tree as OMML
def _rpr(size: float, color: str, italic: bool = True, bold: bool = False) -> str:
    b = ' b="1"' if bold else ""
    return (f'<a:rPr lang="en-US" sz="{int(round(size * 100))}"{b} i="{1 if italic else 0}">'
            f'<a:solidFill><a:srgbClr val="{str(color or "#000000").lstrip("#").upper()[:6]}"/></a:solidFill>'
            f'<a:latin typeface="{MATH_FONT}" panose="02040503050406030204" pitchFamily="18" charset="0"/>'
            f'<a:ea typeface="{MATH_FONT}" panose="02040503050406030204" pitchFamily="18" charset="0"/></a:rPr>')


class _Omml:
    def __init__(self, size: float, color: str, display: bool, bold: bool = False):
        self.rpr = _rpr(size, color, True, bold)
        self.rpr_up = _rpr(size, color, False, bold)
        self.rpr_b = _rpr(size, color, False, True)
        self.rpr_i = _rpr(size, color, True, bold)
        self.ctrl = f"<m:ctrlPr>{self.rpr}</m:ctrlPr>"
        self.display = display
        self.aln = False  # the next run is an alignment point (after "&" in aligned lines)

    def t(self, text: str) -> str:
        sp = ' xml:space="preserve"' if text != text.strip() or "  " in text else ""
        return f"<m:t{sp}>{escape(text)}</m:t>"

    def run(self, text: str, style: str = "", nor: bool = False, look: str = "") -> str:
        props = ""
        if nor:
            props = "<m:nor/>"
        else:
            sty, _, scr = style.partition(":")
            if scr:
                props += f'<m:scr m:val="{scr}"/>'
            if sty:
                props += f'<m:sty m:val="{sty}"/>'
        if self.aln:
            props += "<m:aln/>"
            self.aln = False
        up = nor or style.partition(":")[0] == "p"
        rpr = self.rpr_b if look == "b" else self.rpr_i if look == "i" else self.rpr_up if up else self.rpr
        return f"<m:r>{'<m:rPr>' + props + '</m:rPr>' if props else ''}{rpr}{self.t(text)}</m:r>"

    def e(self, node) -> str:
        """What goes in a slot: a row's children, or one node; never empty."""
        items = _flat(node) if node is not None else []
        out, buf, sty = [], "", None
        for it in items:
            if it[0] == "run" and not self.aln:
                if sty is not None and it[2] != sty:
                    out.append(self.run(buf, sty))
                    buf = ""
                sty = it[2]
                buf += it[1]
                continue
            if sty is not None:
                out.append(self.run(buf, sty))
                buf, sty = "", None
            out.append(self.run(it[1], it[2]) if it[0] == "run" else self.node(it))
        if sty is not None:
            out.append(self.run(buf, sty))
        return "".join(out) or self.run(ZW)

    def node(self, n) -> str:
        k, c = n[0], self.ctrl
        if k == "row":
            return self.e(n) if n[1] else ""
        if k == "run":
            return self.run(n[1], n[2])
        if k == "txt":
            return self.run(n[1], nor=True, look=n[2])
        if k == "frac":
            kind = "" if n[3] else '<m:type m:val="noBar"/>'
            return (f"<m:f><m:fPr>{kind}{c}</m:fPr><m:num>{self.e(n[1])}</m:num>"
                    f"<m:den>{self.e(n[2])}</m:den></m:f>")
        if k == "sub":
            return f"<m:sSub><m:sSubPr>{c}</m:sSubPr><m:e>{self.e(n[1])}</m:e><m:sub>{self.e(n[2])}</m:sub></m:sSub>"
        if k == "sup":
            return f"<m:sSup><m:sSupPr>{c}</m:sSupPr><m:e>{self.e(n[1])}</m:e><m:sup>{self.e(n[2])}</m:sup></m:sSup>"
        if k == "subsup":
            return (f"<m:sSubSup><m:sSubSupPr>{c}</m:sSubSupPr><m:e>{self.e(n[1])}</m:e><m:sub>{self.e(n[2])}</m:sub>"
                    f"<m:sup>{self.e(n[3])}</m:sup></m:sSubSup>")
        if k == "rad":
            deg = f"<m:deg>{self.e(n[1])}</m:deg>" if n[1] is not None else "<m:deg/>"
            hide = '<m:degHide m:val="1"/>' if n[1] is None else ""
            return (f"<m:rad><m:radPr>{hide}{c}</m:radPr>{deg}"
                    f"<m:e>{self.e(n[2])}</m:e></m:rad>")
        if k == "nary":
            _, ch, sub, sup, e, integral = n
            loc = "subSup" if integral or not self.display else "undOvr"
            hide = ('<m:subHide m:val="1"/>' if sub is None else "") + ('<m:supHide m:val="1"/>' if sup is None else "")
            lo = f"<m:sub>{self.e(sub)}</m:sub>" if sub is not None else "<m:sub/>"
            hi = f"<m:sup>{self.e(sup)}</m:sup>" if sup is not None else "<m:sup/>"
            return (f'<m:nary><m:naryPr><m:chr m:val="{_attr(ch)}"/><m:limLoc m:val="{loc}"/>{hide}{c}</m:naryPr>'
                    f"{lo}{hi}<m:e>{self.e(e)}</m:e></m:nary>")
        if k == "d":
            _, beg, end, parts, sep = n
            sp = f'<m:sepChr m:val="{_attr(sep)}"/>' if sep else ""
            return (f'<m:d><m:dPr><m:begChr m:val="{_attr(beg)}"/>{sp}<m:endChr m:val="{_attr(end)}"/>{c}</m:dPr>'
                    + "".join(f"<m:e>{self.e(p)}</m:e>" for p in parts) + "</m:d>")
        if k == "acc":
            return f'<m:acc><m:accPr><m:chr m:val="{n[1]}"/>{c}</m:accPr><m:e>{self.e(n[2])}</m:e></m:acc>'
        if k == "bar":
            return f'<m:bar><m:barPr><m:pos m:val="{n[1]}"/>{c}</m:barPr><m:e>{self.e(n[2])}</m:e></m:bar>'
        if k == "grp":
            return (f'<m:groupChr><m:groupChrPr><m:chr m:val="{n[1]}"/><m:pos m:val="{n[2]}"/>'
                    f'<m:vertJc m:val="{"bot" if n[2] == "top" else "top"}"/>{c}</m:groupChrPr><m:e>{self.e(n[3])}</m:e></m:groupChr>')
        if k == "low":
            lim = self.e(n[2])
            if n[1][0] == "grp":
                # a label under a brace: PowerPoint for Mac sets it over the brace itself, so an empty line above
                # it keeps it clear (a little more room than needed where the brace is counted)
                lim = f"<m:eqArr><m:eqArrPr>{c}</m:eqArrPr><m:e>{self.run(ZW)}</m:e><m:e>{lim}</m:e></m:eqArr>"
            return f"<m:limLow><m:limLowPr>{c}</m:limLowPr><m:e>{self.e(n[1])}</m:e><m:lim>{lim}</m:lim></m:limLow>"
        if k == "upp":
            return f"<m:limUpp><m:limUppPr>{c}</m:limUppPr><m:e>{self.e(n[1])}</m:e><m:lim>{self.e(n[2])}</m:lim></m:limUpp>"
        if k == "func":
            return f"<m:func><m:funcPr>{c}</m:funcPr><m:fName>{self.e(n[1])}</m:fName><m:e>{self.e(n[2])}</m:e></m:func>"
        if k == "mat":
            rows, align = n[1], n[2]
            cols = max(len(r) for r in rows)
            jc = {"l": "left", "c": "center", "r": "right"}
            mcs = "".join(f'<m:mc><m:mcPr><m:count m:val="1"/><m:mcJc m:val="{jc.get(align[i] if i < len(align) else "c", "center")}"/></m:mcPr></m:mc>'
                          for i in range(cols))
            body = "".join("<m:mr>" + "".join(f"<m:e>{self.e(cell)}</m:e>" for cell in r) + "</m:mr>" for r in rows)
            return f"<m:m><m:mPr><m:mcs>{mcs}</m:mcs>{c}</m:mPr>{body}</m:m>"
        if k == "eqarr":
            lines = []
            for r in n[1]:
                parts = []
                for j, cell in enumerate(r):
                    if j:
                        self.aln = True
                    s = self.e(cell)
                    if self.aln:  # the cell did not start with a run: an empty one carries the mark
                        s = self.run(ZW) + s
                    parts.append(s)
                lines.append("<m:e>" + "".join(parts) + "</m:e>")
            return f"<m:eqArr><m:eqArrPr>{c}</m:eqArrPr>{''.join(lines)}</m:eqArr>"
        if k == "box":
            return f"<m:borderBox><m:borderBoxPr>{c}</m:borderBoxPr><m:e>{self.e(n[1])}</m:e></m:borderBox>"
        if k == "phant":
            return f'<m:phant><m:phantPr><m:show m:val="0"/>{c}</m:phantPr><m:e>{self.e(n[1])}</m:e></m:phant>'
        raise Unsupported(k)


def omath(latex: str, size: float, color: str, display: bool = False, bold: bool = False) -> str:
    """<m:oMath>…</m:oMath> for one equation (no namespace declarations)."""
    return f"<m:oMath>{_Omml(size, color, display, bold).e(parse(latex))}</m:oMath>"


def omml(latex: str, size: float, color: str, display: bool = False, bold: bool = False, align: str = "c") -> str:
    """One equation as PowerPoint's <a14:m> (in a paragraph, among its runs): an oMath in the line, an oMathPara on
    a line of its own."""
    inner = omath(latex, size, color, display, bold)
    if display:
        jc = {"l": "left", "r": "right"}.get(align, "centerGroup")
        inner = f'<m:oMathPara><m:oMathParaPr><m:jc m:val="{jc}"/></m:oMathParaPr>{inner}</m:oMathPara>'
    return f'<a14:m xmlns:a14="{A14_NS}" xmlns:m="{M_NS}" xmlns:a="{A_NS}">{inner}</a14:m>'


# ---------------------------------------------------------------- the tree's size, for the layout
# In ems of the text around it. Deliberately a little generous: the preview (KaTeX) and PowerPoint (Cambria Math)
# set the same equation slightly differently, and the layout must hold both.
SCRIPT = 0.7
_GAP = {"bin": 0.5, "rel": 0.62, "punct": 0.2, "op": 0.12, "ord": 0.0, "open": 0.0, "close": 0.0, "space": 0.0}
_SPACE_W = {"\u2009": 0.17, "\u205f": 0.22, "\u2005": 0.28, "\u00a0": 0.3, "\u2003": 1.0, "\u2002": 0.5, ZW: 0.0}


@lru_cache(maxsize=1)
def _glyphs():
    try:
        from . import slides_fonts as Fo
        return Fo.measurer(Fo.SYMBOL_FONT, False)
    except Exception:
        return None


@lru_cache(maxsize=8192)
def _text_w(text: str) -> float:
    w, rest = 0.0, ""
    for ch in text:
        if ch in _SPACE_W:
            w += _SPACE_W[ch]
        elif 0x300 <= ord(ch) < 0x370 or 0x20d0 <= ord(ch) < 0x2100:
            continue  # a combining mark
        else:
            rest += ch
    if rest:
        m = _glyphs()
        got = 0.0
        if m is not None:
            try:
                got = float(m(rest, 100.0)) / 100.0
            except Exception:
                got = 0.0
        w += max(got, 0.5 * len(rest)) if got < 0.3 * len(rest) else got
    return w * 1.1  # maths italics and the preview's maths font run a little wider than the symbols font


def _size(n, disp: bool, sc: float) -> tuple[float, float, float]:
    """(width, ascent, depth) of a node at scale sc (1 in the line, SCRIPT in a script)."""
    k = n[0]
    small = max(0.5, sc * SCRIPT)
    if k == "row":
        w = a = d = 0.0
        for x in n[1]:
            w1, a1, d1 = _size(x, disp, sc)
            w, a, d = w + w1, max(a, a1), max(d, d1)
        return w, (a or 0.7 * sc), d
    if k == "run":
        gap = _GAP.get(n[3], 0.0) * (sc if sc >= 1 else 0.0)
        return _text_w(n[1]) * sc + gap, 0.74 * sc, 0.2 * sc
    if k == "txt":
        return _text_w(n[1]) * sc, 0.74 * sc, 0.2 * sc
    if k == "frac":
        cs = sc if disp else small
        wn, an, dn = _size(n[1], False, cs)
        wd, ad, dd = _size(n[2], False, cs)
        axis = 0.26 * sc
        return max(wn, wd) + 0.3 * sc, axis + 0.16 * sc + an + dn, max(0.0, ad + dd + 0.16 * sc - axis)
    if k in ("sub", "sup", "subsup"):
        wb, ab, db = _size(n[1], disp, sc)
        sub = n[2] if k in ("sub", "subsup") else None
        sup = n[2] if k == "sup" else n[3] if k == "subsup" else None
        ws = a = d = 0.0
        a, d = ab, db
        if sup is not None:
            w1, a1, d1 = _size(sup, False, small)
            ws, a = max(ws, w1), max(ab, max(0.38 * sc, ab - 0.36 * sc) + a1)
        if sub is not None:
            w1, a1, d1 = _size(sub, False, small)
            ws, d = max(ws, w1), max(db, max(0.2 * sc, db - 0.04 * sc) + d1)
        return wb + ws + 0.06 * sc, a, d
    if k == "rad":
        w, a, d = _size(n[2], disp, sc)
        wd = _size(n[1], False, max(0.5, small * SCRIPT))[0] if n[1] is not None else 0.0
        return w + 0.62 * sc + max(0.0, wd - 0.3 * sc), a + 0.22 * sc, d + 0.04 * sc
    if k == "nary":
        _, ch, sub, sup, e, integral = n
        big = disp and sc >= 1
        wo, a, d = ((0.75 if integral else 1.25) * sc, 1.1 * sc, 0.62 * sc) if big else ((0.6 if integral else 0.95) * sc, 0.8 * sc, 0.3 * sc)
        w = wo
        over = big and not integral
        for lim, up in ((sup, True), (sub, False)):
            if lim is None:
                continue
            w1, a1, d1 = _size(lim, False, small)
            if over:
                w = max(w, w1)
                if up:
                    a += a1 + d1 + 0.12
                else:
                    d += a1 + d1 + 0.12
            else:
                w = max(w, wo + w1)
                if up:
                    a = max(a, a * 0.6 + a1 + d1)
                else:
                    d = max(d, d * 0.5 + a1 + d1)
        we, ae, de = _size(e, disp, sc)
        return w + 0.2 * sc + we, max(a, ae), max(d, de)
    if k == "d":
        _, beg, end, parts, sep = n
        w = a = d = 0.0
        for p in parts:
            w1, a1, d1 = _size(p, disp, sc)
            w, a, d = w + w1, max(a, a1), max(d, d1)
        tall = a + d
        each = (0.42 + 0.06 * max(0.0, tall / sc - 1.2)) * sc
        w += (each if beg else 0.0) + (each if end else 0.0) + 0.3 * sc * (len(parts) - 1)
        return w, max(a, 0.76 * sc) + 0.08 * sc, max(d, 0.26 * sc) + 0.08 * sc
    if k == "acc":
        w, a, d = _size(n[2], disp, sc)
        return max(w, 0.45 * sc), a + 0.26 * sc, d
    if k == "bar":
        w, a, d = _size(n[2], disp, sc)
        return w, a + (0.2 * sc if n[1] == "top" else 0.0), d + (0.2 * sc if n[1] == "bot" else 0.0)
    if k == "grp":
        w, a, d = _size(n[3], disp, sc)
        return w, a + (0.5 * sc if n[2] == "top" else 0.0), d + (0.5 * sc if n[2] == "bot" else 0.0)
    if k in ("low", "upp"):
        w, a, d = _size(n[1], disp, sc)
        w1, a1, d1 = _size(n[2], False, small)
        if k == "low":
            return max(w, w1), a, d + a1 + d1 + 0.1
        return max(w, w1), a + a1 + d1 + 0.1, d
    if k == "func":
        w, a, d = _size(n[1], disp, sc)
        w1, a1, d1 = _size(n[2], disp, sc)
        return w + 0.2 * sc + w1, max(a, a1), max(d, d1)
    if k == "mat":
        rows = n[1]
        cols = max(len(r) for r in rows)
        widths, total = [0.0] * cols, 0.0
        for r in rows:
            a = d = 0.0
            for j, cell in enumerate(r):
                w1, a1, d1 = _size(cell, False, sc)
                widths[j] = max(widths[j], w1)
                a, d = max(a, a1), max(d, d1)
            total += max(1.3 * sc, a + d + 0.36 * sc)
        return sum(widths) + 1.05 * sc * (cols - 1) + 0.1 * sc, total / 2 + 0.26 * sc, max(0.0, total / 2 - 0.26 * sc)
    if k == "eqarr":
        w = total = 0.0
        cols: list[float] = []
        for r in n[1]:
            a = d = 0.0
            for j, cell in enumerate(r):
                w1, a1, d1 = _size(cell, disp, sc)
                if j >= len(cols):
                    cols.append(0.0)
                cols[j] = max(cols[j], w1)
                a, d = max(a, a1), max(d, d1)
            total += max(1.4 * sc, a + d + 0.36 * sc)
        w = sum(cols) + 0.1 * sc
        return w, total / 2 + 0.26 * sc, max(0.0, total / 2 - 0.26 * sc)
    if k == "box":
        w, a, d = _size(n[1], disp, sc)
        return w + 0.7 * sc, a + 0.35 * sc, d + 0.35 * sc
    if k == "phant":
        return _size(n[1], disp, sc)
    return 0.6 * sc, 0.74 * sc, 0.24 * sc


@lru_cache(maxsize=4096)
def box(latex: str, display: bool = False) -> tuple[float, float, float]:
    """(width, ascent, depth) of one equation in ems of the text size."""
    try:
        w, a, d = _size(parse(latex), display, 1.0)
    except Unsupported:
        t = T.math(latex)
        return 0.55 * len(t), 0.74, 0.24
    return w + 0.06, a, d


def height(latex: str, display: bool = False) -> float:
    """An equation's whole height in ems."""
    _, a, d = box(latex, display)
    return a + d


TALL_LINE = 1.3    # the line pitch of a paragraph with a tall equation in its line, in ems
ROOM = 1.25        # what a line of text holds of an equation whatever its pitch, in ems: a sub or a superscript
#                    sits in the room the font keeps for its own ascenders and descenders
DISPLAY_PAD = 0.5  # the room a line of its own keeps above and below its equation, in ems (both together)


def display_height(latex: str) -> float:
    """What an equation on a line of its own takes of the column, in ems of its size."""
    return max(1.2, height(latex, True) + DISPLAY_PAD)


def extra_height(text: str, line: float) -> float:
    """What the equations in a line of text add to its height, in ems: a tall one (a fraction, a sum with limits)
    makes its line taller than the text's own pitch."""
    if not has(text):
        return 0.0
    return sum(max(0.0, height(v) - max(line, ROOM)) for k, v in split(text) if k == "m")
