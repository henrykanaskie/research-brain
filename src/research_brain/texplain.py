"""LaTeX math as readable Unicode, for text that can't typeset it: slide text and speaker notes in a .pptx.

The same rules as static/textitle.js mathText() (the copy buttons and the map use that one), so what you copy
from an answer and what lands in a deck's notes read the same: "$\\sigma_j \\approx 10^{-17}\\,\\text{cm}^2$" becomes
"σⱼ ≈ 10⁻¹⁷ cm²". Sub and superscripts use Unicode where every character has one, else x_max / x^(1/2); fractions
are a/b (bracketed when needed); no backslash or $ is left.

  plain(text)      text with its $…$, $$…$$, \\(…\\) and \\[…\\] math converted (other text unchanged)
  math(src)        one piece of LaTeX math converted
"""
from __future__ import annotations

import re

from .textscan import math_spans

GREEK = {
    "alpha": "α", "beta": "β", "gamma": "γ", "delta": "δ", "epsilon": "ε", "varepsilon": "ε", "zeta": "ζ", "eta": "η",
    "theta": "θ", "vartheta": "ϑ", "iota": "ι", "kappa": "κ", "lambda": "λ", "mu": "μ", "nu": "ν", "xi": "ξ", "pi": "π",
    "varpi": "ϖ", "rho": "ρ", "varrho": "ϱ", "sigma": "σ", "varsigma": "ς", "tau": "τ", "upsilon": "υ", "phi": "φ",
    "varphi": "φ", "chi": "χ", "psi": "ψ", "omega": "ω", "Gamma": "Γ", "Delta": "Δ", "Theta": "Θ", "Lambda": "Λ",
    "Xi": "Ξ", "Pi": "Π", "Sigma": "Σ", "Upsilon": "Υ", "Phi": "Φ", "Psi": "Ψ", "Omega": "Ω",
}
SYM = {
    "times": "×", "cdot": "·", "pm": "±", "mp": "∓", "leq": "≤", "le": "≤", "geq": "≥", "ge": "≥", "neq": "≠", "ne": "≠",
    "approx": "≈", "sim": "∼", "simeq": "≃", "propto": "∝", "infty": "∞", "partial": "∂", "nabla": "∇",
    "rightarrow": "→", "to": "→", "leftarrow": "←", "leftrightarrow": "↔", "Rightarrow": "⇒", "degree": "°", "circ": "∘",
    "ell": "ℓ", "hbar": "ℏ", "AA": "Å", "prime": "′", "parallel": "∥", "perp": "⊥", "langle": "⟨", "rangle": "⟩",
    "ldots": "…", "dots": "…", "cdots": "⋯", "sum": "Σ", "int": "∫", "in": "∈", "cap": "∩", "cup": "∪", "equiv": "≡",
    "ll": "≪", "gg": "≫", "star": "⋆", "ast": "∗", "odot": "⊙", "otimes": "⊗", "oplus": "⊕",
    "div": "÷", "lt": "<", "gt": ">", "Leftarrow": "⇐", "Leftrightarrow": "⇔", "longrightarrow": "⟶",
    "Longrightarrow": "⟹", "mapsto": "↦", "uparrow": "↑", "downarrow": "↓", "iint": "∬", "iiint": "∭", "oint": "∮",
    "prod": "∏", "notin": "∉", "subset": "⊂", "supset": "⊃", "subseteq": "⊆", "supseteq": "⊇", "forall": "∀",
    "exists": "∃", "emptyset": "∅", "varnothing": "∅", "angle": "∠", "dagger": "†", "ddagger": "‡", "neg": "¬",
    "lnot": "¬", "land": "∧", "lor": "∨", "wedge": "∧", "vee": "∨", "vert": "|", "lvert": "|", "rvert": "|", "mid": "|",
    "Vert": "‖", "lVert": "‖", "rVert": "‖", "lbrace": "{", "rbrace": "}", "lfloor": "⌊", "rfloor": "⌋", "lceil": "⌈",
    "rceil": "⌉", "Re": "ℜ", "Im": "ℑ", "aleph": "ℵ", "therefore": "∴", "because": "∵", "bullet": "•",
    "setminus": "∖", "cdotp": "·", "colon": ":", "iff": "⇔", "implies": "⇒", "gtrsim": "≳", "lesssim": "≲",
    "gtrapprox": "⪆", "lessapprox": "⪅", "nless": "≮", "ngtr": "≯", "leqslant": "≤", "geqslant": "≥", "triangle": "△",
    "square": "□", "checkmark": "✓", "textdegree": "°", "textmu": "µ", "micro": "µ", "complement": "∁", "S": "§",
    "P": "¶", "copyright": "©", "pounds": "£", "euro": "€", "ohm": "Ω", "hslash": "ℏ",
}
FUNC = {"sin", "cos", "tan", "cot", "sec", "csc", "sinh", "cosh", "tanh", "coth", "arcsin", "arccos", "arctan", "exp",
        "log", "ln", "lg", "max", "min", "sup", "inf", "lim", "liminf", "limsup", "det", "arg", "deg", "dim", "gcd", "ker",
        "Pr", "hom", "mod", "bmod", "pmod", "tr", "Tr", "erf", "sgn", "sign"}
NOTHING = {"left", "right", "big", "Big", "bigg", "Bigg", "bigl", "bigr", "Bigl", "Bigr", "biggl", "biggr", "Biggl",
           "Biggr", "middle", "displaystyle", "textstyle", "scriptstyle", "scriptscriptstyle", "limits", "nolimits",
           "nonumber", "notag", "label", "tag", "hline", "centering", "small", "large", "Large", "normalsize", "phantom",
           "hphantom", "vphantom", "mathstrut", "strut", "allowbreak", "relax", "color", "textcolor"}
TAKES_ARG = {"label", "tag", "phantom", "hphantom", "vphantom", "color"}
ACCENT = {"vec": "⃗", "hat": "̂", "bar": "̄", "overline": "̅", "tilde": "̃", "dot": "̇",
          "ddot": "̈"}
TEXT = {"text", "textrm", "textit", "textbf", "textsf", "texttt", "mbox", "emph", "textnormal"}
FONT = {"mathrm", "mathbf", "mathit", "mathcal", "mathsf", "mathbb", "operatorname", "rm", "bf", "it", "boldsymbol", "bm"}
SUP = dict(zip("0123456789+-−=()nixyzabcdefghjklmoprstuvw*′ABDEGHIJKLMNOPRTUVWαβγδεθφχ,†‡",
               "⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻⁻⁼⁽⁾ⁿⁱˣʸᶻᵃᵇᶜᵈᵉᶠᵍʰʲᵏˡᵐᵒᵖʳˢᵗᵘᵛʷ*′ᴬᴮᴰᴱᴳᴴᴵᴶᴷᴸᴹᴺᴼᴾᴿᵀᵁⱽᵂᵅᵝᵞᵟᵋᶿᵠᵡ,†‡"))
SUB = dict(zip("0123456789+-−=()aehijklmnoprstuvxβγρφχ,", "₀₁₂₃₄₅₆₇₈₉₊₋₋₌₍₎ₐₑₕᵢⱼₖₗₘₙₒₚᵣₛₜᵤᵥₓᵦᵧᵨᵩᵪ,"))

_CMD = re.compile(r"\\([A-Za-z]+|.)", re.S)


def _arg(s: str, i: int) -> tuple[str, int]:
    """{group} or one token at s[i]."""
    while i < len(s) and s[i] == " ":
        i += 1
    if i < len(s) and s[i] == "{":
        depth, j = 1, i + 1
        while j < len(s) and depth:
            if s[j] == "{":
                depth += 1
            elif s[j] == "}":
                depth -= 1
            j += 1
        return s[i + 1:j - 1], j
    if i < len(s) and s[i] == "\\":
        m = _CMD.match(s, i)
        return m.group(0), m.end()
    return (s[i] if i < len(s) else ""), i + 1


_OPS = re.compile(r"[×·±∓≤≥≠≈→⇒⇔=<>+−∼≡∝⟨⟩|,;:]")


def _factor_next(rest: str) -> bool:
    """What comes next starts another factor (a letter, a digit, a symbol, another fraction), not an operator, a
    relation, a bracket or the end."""
    if re.match(r"[A-Za-z0-9]", rest):
        return True
    m = re.match(r"\\([A-Za-z]+)", rest)
    if not m:
        return False
    n = m.group(1)
    if n in NOTHING or n in ("begin", "end"):
        return False
    v = SYM.get(n)
    return not (v and _OPS.search(v))


def _simple(t: str) -> bool:
    return bool(t) and not re.search(r"[\s+−\-*/=,·×±∓<>≤≥≈]", t)


def _script(t: str, table: dict, mark: str) -> str:
    t = re.sub(r"\s+", "", t)
    if not t:
        return ""
    if mark == "^" and t in ("∘", "°"):
        return "°"
    if mark == "^" and t in ("'", "′", "′′"):
        return t.replace("'", "′")
    word = re.search(r"[A-Za-z]{3,}", t)
    out = [table.get(ch) for ch in t]
    if not word and all(x is not None for x in out):
        return "".join(out)
    return mark + t if re.fullmatch(r"[A-Za-z0-9α-ωΑ-Ω]+", t) else f"{mark}({t})"


def math(src: str) -> str:
    """One piece of LaTeX math as Unicode."""
    s, out, i = str(src), "", 0
    n = len(s)
    while i < n:
        ch = s[i]
        if ch == "\\":
            m = _CMD.match(s, i)
            if not m:
                i += 1
                continue
            name = m.group(1)
            i = m.end()
            if name in GREEK or name in SYM:
                out += GREEK.get(name) or SYM[name]
                if i + 1 < n and s[i] == " " and s[i + 1].isalpha():
                    i += 1
            elif name in FUNC:
                if out and not re.search(r"[\s(\[{⟨|/−+=]$", out):
                    out += " "
                out += name
                if re.match(r"\s*[A-Za-z0-9\\α-ω]", s[i:]):
                    out += " "
            elif name in ACCENT:
                a, i = _arg(s, i)
                out += math(a) + ACCENT[name]
            elif name in TEXT:
                a, i = _arg(s, i)
                out += re.sub(r"[{}]", "", re.sub(r"\\([%&$#_{}])", r"\1", a))
            elif name in FONT:
                a, i = _arg(s, i)
                out += math(a)
            elif name in ("frac", "dfrac", "tfrac", "cfrac"):
                a, i = _arg(s, i)
                b, i = _arg(s, i)
                x, y = math(a), math(b)
                f = (x if _simple(x) else f"({x})") + "/" + (y if _simple(y) else f"({y})")
                # a fraction followed by another factor ("N_j/N_0 dσ/dΩ") read as one long division: bracketed, "·"
                gap = re.match(r"(?:\s|~|\\[,;:! ]|\\q?quad\b)*", s[i:]).group(0)
                if _factor_next(s[i + len(gap):]):
                    out += f"({f})·"
                    i += len(gap)
                else:
                    out += f
            elif name == "sqrt":
                idx = ""
                o = re.match(r"\s*\[([^\]]*)\]", s[i:])
                if o:
                    idx = math(o.group(1))
                    i += o.end()
                a, i = _arg(s, i)
                t = math(a)
                root = "∛" if idx == "3" else "∜" if idx == "4" else (_script(idx, SUP, "^") if idx else "") + "√"
                out += root + (t if _simple(t) else f"({t})")
            elif name in ("begin", "end"):
                _, i = _arg(s, i)
                if name == "end":
                    out += " "
            elif name in NOTHING:
                if name in TAKES_ARG:
                    _, i = _arg(s, i)
                if (name in ("left", "right", "middle") or name.lower().startswith("big")) and i < n and s[i] == ".":
                    i += 1
            elif name == "\\":
                out += "\n"
            elif name in (",", ":", ";", ">"):
                out += " "
            elif name == "!":
                pass
            elif name in (" ", "quad", "qquad", "enspace", "space"):
                out += " "
            elif name == "|":
                out += "‖"
            elif name in "{}$%&#_" and len(name) == 1:
                out += name
            elif name.isalpha():
                out += name
        elif ch in "^_":
            a, i = _arg(s, i + 1)
            sc = _script(math(a), SUP if ch == "^" else SUB, ch)
            out += sc
            if re.search(r"[\^_]", sc) and re.match(r"[A-Za-z0-9\\α-ω]", s[i:]):
                out += " "
        elif ch in "{}":
            i += 1
        elif ch in "~&":
            out += " "
            i += 1
        elif ch == "'":
            out += "′"
            i += 1
        elif ch == "-":
            out += "−"
            i += 1
        else:
            out += ch
            i += 1
    out = re.sub(r"(?:(?<![ \t])[ \t]+)?([×·±∓≤≥≠≈→⇒⇔=])[ \t]*", r" \1 ", out)
    out = re.sub(r"([(\[⟨]) +", r"\1", out)
    out = re.sub(r"(?<! ) +([)\]⟩])", r"\1", out)
    out = re.sub(r" {2,}", " ", out)
    return re.sub(r"(?:(?<! ) +)?\n *", "\n", out).strip()


# $$…$$, \[…\], \(…\) and $…$ (Pandoc's rule, so "$5 and $10" isn't math)
_MATH = re.compile(r"\$\$([\s\S]+?)\$\$|\\\[([\s\S]+?)\\\]|\\\(([\s\S]+?)\\\)|\$(?!\s)([^$\n]+?)(?<!\s)\$(?!\d)")


def plain(text: str) -> str:
    """Text with its math as readable Unicode; text without math comes back as it was."""
    s = str(text or "")
    if "$" not in s and "\\" not in s:
        return s
    out, last = [], 0
    for m, _kind, latex in math_spans(_MATH, s):
        out += [s[last:m.start()], math(latex)]
        last = m.end()
    return "".join(out) + s[last:]
