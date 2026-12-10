"""Real equations on slides (app/slides_math.py): LaTeX in slide text becomes PowerPoint's own maths (OMML) in the
file, is measured for the layout, and is handed to the preview in pieces; LaTeX the app cannot set falls back to
plain characters and the slide's score says so; a price is not maths.

Run:  python -m pytest -q tests/test_slides_math.py
"""
from __future__ import annotations

import io
import re
import zipfile

import pytest

pytest.importorskip("pptx")
from lxml import etree  # noqa: E402

from research_brain import slides as S  # noqa: E402
from research_brain import slides_design as D  # noqa: E402
from research_brain import slides_math as M  # noqa: E402
from research_brain import slides_system as G  # noqa: E402
from test_slides_system import THEMES, _deck, _overflow  # noqa: E402

MN = "{%s}" % M.M_NS
AN = "{%s}" % M.A_NS

MATH_DECK = {"title": "Plasma oscillations in one page of maths", "slides": [
    {"layout": "title", "title": "Plasma oscillations: $\\omega_{pe}$ and what sets it", "subtitle": "A. Researcher, Plasma Lab\nGroup meeting"},
    {"layout": "bullets", "title": "The electron plasma frequency", "bullets": [
        "Electrons displaced against the ions oscillate at",
        "$$\\omega_{pe} = \\sqrt{\\frac{n_e e^2}{\\varepsilon_0 m_e}}$$",
        "For $n_e = 10^{18}\\,\\text{m}^{-3}$ this gives $f_{pe} \\approx 9\\,\\text{GHz}$",
        "Shielding over the Debye length $\\lambda_D = \\sqrt{\\varepsilon_0 k_B T_e / (n_e e^2)}$"]},
    {"layout": "bullets", "title": "Fluid model", "bullets": [
        "Continuity with a source: $$\\frac{\\partial n}{\\partial t} + \\nabla\\cdot(n\\mathbf{v}) = S$$",
        "Momentum, with $\\mathbf{E}$ and $\\mathbf{B}$:",
        "$$m n \\left(\\frac{\\partial \\mathbf{v}}{\\partial t} + \\mathbf{v}\\cdot\\nabla\\mathbf{v}\\right) = q n (\\mathbf{E} + \\mathbf{v}\\times\\mathbf{B}) - \\nabla p$$"]},
    {"layout": "two-column", "title": "Sums, integrals, limits and accents", "left_title": "Sums and integrals", "left": [
        "Energy: $\\sum_{i=1}^{N} \\frac{1}{2} m_i v_i^2$", "Gaussian: $\\int_0^\\infty e^{-x^2}\\,dx = \\frac{\\sqrt{\\pi}}{2}$",
        "Likelihood: $\\prod_{k=1}^{n} p_k^{x_k}$"],
     "right_title": "Limits and accents", "right": ["$\\lim_{x\\to 0}\\frac{\\sin x}{x} = 1$", "Unit vectors $\\hat{x}$, means $\\bar{y}$, $\\vec{v}$ and $\\dot{q}$",
                                                    "Binomial $\\binom{n}{k}$ and root $\\sqrt[3]{x}$"]},
    {"layout": "bullets", "title": "Matrices and cases", "bullets": [
        "A rotation by $\\theta$:",
        "$$\\mathbf{R}(\\theta) = \\begin{pmatrix} \\cos\\theta & -\\sin\\theta \\\\ \\sin\\theta & \\cos\\theta \\end{pmatrix}$$",
        "A step:",
        "$$H(x) = \\begin{cases} 1 & x > 0 \\\\ 0 & \\text{otherwise} \\end{cases}$$"]},
    {"layout": "table", "title": "How each scale depends on the plasma", "columns": ["Quantity", "Symbol", "Scaling"],
     "rows": [["Plasma frequency", "$\\omega_{pe}$", "$\\propto n_e^{1/2}$"], ["Debye length", "$\\lambda_D$", "$\\propto \\sqrt{T_e / n_e}$"],
              ["Gyroradius", "$r_L$", "$\\frac{m v_\\perp}{|q| B}$"], ["Collision rate", "$\\nu_{ei}$", "$\\propto n_e T_e^{-3/2} \\ln\\Lambda$"]],
     "caption": "Scalings with density $n_e$ and temperature $T_e$"},
    {"layout": "stat", "title": "Ionisation cross-section", "stat": "$10^{-17}\\,\\text{cm}^2$", "label": "for $\\sigma_j$ at 300 eV"},
    {"layout": "bullets", "title": "Aligned steps", "bullets": [
        "From the dispersion relation:",
        "$$\\begin{aligned} \\omega^2 &= \\omega_{pe}^2 + 3 k^2 v_{th}^2 \\\\ v_g &= \\frac{\\partial\\omega}{\\partial k} = \\frac{3 k v_{th}^2}{\\omega} \\end{aligned}$$"]},
    {"layout": "quote", "quote": "$E = mc^2$ is a statement about rest energy", "by": "A lecturer"},
    {"layout": "bullets", "title": "What falls back, and what is not maths", "bullets": [
        "Struck out (not set as maths): $\\cancel{x} + y$",
        "The valve costs $5 and the sensor $10",
        "Still maths: $\\underbrace{a + b}_{\\text{sum}} \\le \\overline{c}$"]},
]}


@pytest.fixture(autouse=True)
def data_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("RB_DATA_DIR", str(tmp_path / "data"))
    yield


def _omath(latex, display=False):
    return etree.fromstring(M.omml(latex, 24, "#18212B", display))


def _path(root, path):
    """The element at a path of OMML tags from the equation's root ("f/num/r/t"), None when it is not there."""
    cur = root.find(f".//{MN}oMath")
    for tag in path.split("/"):
        cur = cur.find(MN + tag) if cur is not None else None
    return cur


# LaTeX, then paths that must be in its OMML (tag/tag/...) with the text or attribute expected at the end
TABLE = [
    (r"\frac{a}{b}", [("f/num/r/t", "a"), ("f/den/r/t", "b")]),
    (r"x_i", [("sSub/e/r/t", "x"), ("sSub/sub/r/t", "i")]),
    (r"x^2", [("sSup/e/r/t", "x"), ("sSup/sup/r/t", "2")]),
    (r"x_i^2", [("sSubSup/e/r/t", "x"), ("sSubSup/sub/r/t", "i"), ("sSubSup/sup/r/t", "2")]),
    (r"\sum_{i=1}^{n} x_i", [("nary/naryPr/chr", {"val": "∑"}), ("nary/sub/r/t", "i=1"), ("nary/sup/r/t", "n"), ("nary/e/sSub/e/r/t", "x")]),
    (r"\int_0^\infty f(x)\,dx", [("nary/naryPr/chr", {"val": "∫"}), ("nary/naryPr/limLoc", {"val": "subSup"}), ("nary/sub/r/t", "0"),
                                   ("nary/sup/r/t", "∞"), ("nary/e/r/t", "f(x) dx")]),
    (r"\prod_{k=1}^N p_k", [("nary/naryPr/chr", {"val": "∏"}), ("nary/e/sSub/sub/r/t", "k")]),
    (r"\sqrt{x}", [("rad/radPr/degHide", {"val": "1"}), ("rad/e/r/t", "x")]),
    (r"\sqrt[3]{x}", [("rad/deg/r/t", "3"), ("rad/e/r/t", "x")]),
    (r"\alpha\beta\Gamma", [("r/t", "αβ")]),
    (r"\begin{pmatrix} a & b \\ c & d \end{pmatrix}", [("d/dPr/begChr", {"val": "("}), ("d/dPr/endChr", {"val": ")"}), ("d/e/m/mr/e/r/t", "a")]),
    (r"\hat{x}", [("acc/accPr/chr", {"val": "̂"}), ("acc/e/r/t", "x")]),
    (r"\bar{y}", [("acc/accPr/chr", {"val": "̅"}), ("acc/e/r/t", "y")]),
    (r"\vec{v}", [("acc/accPr/chr", {"val": "⃗"}), ("acc/e/r/t", "v")]),
    (r"\dot{q}", [("acc/accPr/chr", {"val": "̇"}), ("acc/e/r/t", "q")]),
    (r"\overline{ab}", [("bar/barPr/pos", {"val": "top"}), ("bar/e/r/t", "ab")]),
    (r"\left[\frac{a}{b}\right]", [("d/dPr/begChr", {"val": "["}), ("d/dPr/endChr", {"val": "]"}), ("d/e/f/num/r/t", "a")]),
    (r"\left.\frac{df}{dx}\right|_{x=0}", [("sSub/e/d/dPr/begChr", {"val": ""}), ("sSub/e/d/dPr/endChr", {"val": "|"}), ("sSub/sub/r/t", "x=0")]),
    (r"\text{rate}", [("r/rPr/nor", {}), ("r/t", "rate")]),
    (r"\sin\theta", [("func/fName/r/t", "sin"), ("func/fName/r/rPr/sty", {"val": "p"}), ("func/e/r/t", "θ")]),
    (r"\lim_{x\to 0} f", [("func/fName/limLow/e/r/t", "lim"), ("func/fName/limLow/lim/r/t", "x→0"), ("func/e/r/t", "f")]),
    (r"\sqrt{\frac{n_e e^2}{\varepsilon_0 m_e}}", [("rad/e/f/num/sSub/e/r/t", "n"), ("rad/e/f/den/sSub/sub/r/t", "0")]),
    (r"\frac{1}{1+\frac{1}{x}}", [("f/den/f/den/r/t", "x")]),
    (r"\mathbf{F}", [("r/rPr/sty", {"val": "b"}), ("r/t", "F")]),
    (r"\mathbb{R}", [("r/rPr/scr", {"val": "double-struck"})]),
    (r"\binom{n}{k}", [("d/e/f/fPr/type", {"val": "noBar"}), ("d/e/f/num/r/t", "n")]),
    (r"\begin{cases} 1 & x>0 \\ 0 & \text{else} \end{cases}", [("d/dPr/begChr", {"val": "{"}), ("d/dPr/endChr", {"val": ""}), ("d/e/m/mr/e/r/t", "1")]),
    (r"a &= b \\ c &= d", [("eqArr/e/r/t", "a")]),
    (r"\underbrace{a+b}_{\text{n}}", [("limLow/e/groupChr/groupChrPr/pos", {"val": "bot"}), ("limLow/e/groupChr/e/r/t", "a+b")]),
    (r"\boxed{E=mc^2}", [("borderBox/e/r/t", "E=m")]),
    (r"x'", [("sSup/sup/r/t", "′")]),
    (r"a \not= b", [("r/t", "a≠b")]),
]

# the children an OMML element may have, in the order the schema wants ("*": any number of the last one)
ORDER = {"f": ["fPr", "num", "den"], "sSub": ["sSubPr", "e", "sub"], "sSup": ["sSupPr", "e", "sup"],
         "sSubSup": ["sSubSupPr", "e", "sub", "sup"], "rad": ["radPr", "deg", "e"], "nary": ["naryPr", "sub", "sup", "e"],
         "d": ["dPr", "e", "*"], "acc": ["accPr", "e"], "bar": ["barPr", "e"], "groupChr": ["groupChrPr", "e"],
         "limLow": ["limLowPr", "e", "lim"], "limUpp": ["limUppPr", "e", "lim"], "func": ["funcPr", "fName", "e"],
         "m": ["mPr", "mr", "*"], "eqArr": ["eqArrPr", "e", "*"], "borderBox": ["borderBoxPr", "e"], "phant": ["phantPr", "e"],
         "naryPr": ["chr", "limLoc", "grow", "subHide", "supHide", "ctrlPr"], "dPr": ["begChr", "sepChr", "endChr", "grow", "shp", "ctrlPr"],
         "radPr": ["degHide", "ctrlPr"], "fPr": ["type", "ctrlPr"], "groupChrPr": ["chr", "pos", "vertJc", "ctrlPr"],
         "rPr": ["lit", "nor", "scr", "sty", "brk", "aln"], "mPr": ["mcs", "ctrlPr"], "mcPr": ["count", "mcJc"]}
SLOTS = ("e", "num", "den", "sub", "sup", "deg", "lim", "fName")


def _schema_faults(root) -> list[str]:
    out = []
    for el in root.iter():
        if not isinstance(el.tag, str) or not el.tag.startswith(MN):
            continue
        name = el.tag[len(MN):]
        kids = [k.tag[len(MN):] if k.tag.startswith(MN) else "a:" + k.tag.split("}")[1] for k in el]
        if name == "r":
            want = [k for k in ("rPr", "a:rPr", "t") if k in kids]
            if kids != want or "t" not in kids or "a:rPr" not in kids:
                out.append(f"m:r holds {kids}")
        elif name in ORDER:
            spec = ORDER[name]
            if spec[-1] == "*":
                if kids[:len(spec) - 2] != spec[:-2] or any(k != spec[-2] for k in kids[len(spec) - 2:]) or len(kids) < len(spec) - 1:
                    out.append(f"m:{name} holds {kids}")
            elif name.endswith("Pr"):
                if [k for k in spec if k in kids] != kids:
                    out.append(f"m:{name} holds {kids} out of order")
            elif kids != spec:
                out.append(f"m:{name} holds {kids}, not {spec}")
        if name in SLOTS and len(el) == 0:
            hidden = name in ("sub", "sup", "deg") and el.getparent().tag[len(MN):] in ("nary", "rad")
            if not hidden:
                out.append(f"an empty m:{name} (PowerPoint draws a placeholder box)")
        if name == "t" and el.text is None:
            out.append("an empty m:t")
    return out


@pytest.mark.parametrize("latex,paths", TABLE, ids=[t[0] for t in TABLE])
def test_latex_becomes_the_omml_powerpoint_writes(latex, paths):
    assert M.supported(latex), M.why_not(latex)
    root = _omath(latex)
    assert root.tag == "{%s}m" % M.A14_NS
    for path, want in paths:
        el = _path(root, path)
        assert el is not None, f"{latex}: no {path} in {etree.tostring(root, encoding='unicode')[:600]}"
        if isinstance(want, dict):
            for k, v in want.items():
                assert el.get(MN + k) == v, (latex, path, dict(el.attrib))
        else:
            assert (el.text or "").startswith(want), (latex, path, el.text)
    assert _schema_faults(root) == [], latex
    # every run carries the text's size and colour, in the maths font
    for r in root.iter(MN + "r"):
        rpr = r.find(AN + "rPr")
        assert rpr.get("sz") == "2400" and rpr.find(f"{AN}solidFill/{AN}srgbClr").get("val") == "18212B"
        assert rpr.find(AN + "latin").get("typeface") == "Cambria Math"


def test_an_equation_on_its_own_line_is_an_omathpara_and_a_sum_takes_its_limits_above_and_below():
    root = _omath(r"\sum_{i=1}^{n} x_i", display=True)
    para = root.find(MN + "oMathPara")
    assert para is not None and para.find(f"{MN}oMathParaPr/{MN}jc").get(MN + "val") == "centerGroup"
    assert para.find(f".//{MN}limLoc").get(MN + "val") == "undOvr"
    assert _omath(r"\sum_{i=1}^{n} x_i").find(f".//{MN}limLoc").get(MN + "val") == "subSup"  # in a line: beside it
    assert _omath(r"x").find(MN + "oMath") is not None


@pytest.mark.parametrize("latex", [s for sl in MATH_DECK["slides"] for v in sl.values() for s in
                                   ([v] if isinstance(v, str) else [c for r in v for c in (r if isinstance(r, list) else [r])] if isinstance(v, list) else [])
                                   if isinstance(s, str) and "$" in s])
def test_every_equation_of_the_sample_deck_is_well_formed_omml(latex):
    text, missed = M.canonical(latex)
    for kind, body in M.split(text):
        if kind != "t":
            assert _schema_faults(_omath(body, kind == "d")) == [], body


@pytest.mark.parametrize("latex,why", [(r"\cancel{x}", r"\cancel"), (r"x^{2", "unclosed"), (r"\begin{tikzpicture}\end{tikzpicture}", "tikzpicture"),
                                       (r"\left( x", r"\left"), (r"\xrightarrow{a} b", r"\xrightarrow"), (r"\frac{a}", "argument")])
def test_latex_the_app_cannot_set_says_why(latex, why):
    assert not M.supported(latex)
    assert why in M.why_not(latex)


def test_canonical_keeps_maths_and_leaves_prices_and_plain_text_alone():
    assert M.canonical("Plain text, no maths at all.") == ("Plain text, no maths at all.", [])
    assert M.canonical("The valve costs $5 and the sensor $10") == ("The valve costs $5 and the sensor $10", [])
    assert M.canonical("A $5 fee, then $7 more, and a $ sign") == ("A $5 fee, then $7 more, and a $ sign", [])
    assert M.canonical("Only one $ here") == ("Only one $ here", [])
    assert not M.has_math("The valve costs $5 and the sensor $10")
    assert M.canonical(r"Rate \(k T_e\) and \[ \frac{a}{b} \]") == (r"Rate $k T_e$ and $$\frac{a}{b}$$", [])
    assert M.canonical(r"Rate $$\frac{a}{b}$$", display=False) == (r"Rate $\frac{a}{b}$", [])
    # canonical text stays as it is when it is read again
    once = M.canonical(r"With $x^2$ and $$\int_0^1 f\,dx$$ and $\cancel{x}$")
    assert once == (r"With $x^2$ and $$\int_0^1 f\,dx$$ and cancelx", [r"\cancel{x}"])
    assert M.canonical(once[0]) == (once[0], [])
    assert M.split(once[0]) == [("t", "With "), ("m", "x^2"), ("t", " and "), ("d", r"\int_0^1 f\,dx"), ("t", " and cancelx")]
    # a number with words between dollar signs reads as before: plain characters, no dollar signs
    assert M.canonical("about $3 kHz$ wide") == ("about 3 kHz wide", [])
    assert M.plain_text(r"$\sigma_j \approx 10^{-17}$ here") == "σⱼ ≈ 10⁻¹⁷ here"


def test_normalize_keeps_the_maths_of_slide_text_and_flattens_names_and_notes():
    o, warnings = S.normalize({"title": "Deck on $\\omega_{pe}$", "slides": [
        {"layout": "bullets", "title": "Frequency $\\omega_{pe}$", "notes": "Say $\\omega_{pe}$ aloud",
         "bullets": ["Plain point", "Defined by: $$\\omega = \\sqrt{a}$$ always", "Costs $5 and $10", ["sub $x^2$"]]},
        {"layout": "bullets", "title": "No maths here", "bullets": ["One", "Two"]},
        {"layout": "bullets", "title": "Fallback", "bullets": ["Struck $\\cancel{x}$ out", "Fine $y^2$"]}]})
    a, b, c = o["slides"]
    assert o["title"] == "Deck on ωₚₑ"                       # a file's name and title are plain text
    assert a["title"] == "Frequency $\\omega_{pe}$"
    assert a["notes"] == "Say ωₚₑ aloud"                      # speaker notes are plain text
    # an equation on a line of its own is taken out of the text around it
    assert a["bullets"] == ["Plain point", "Defined by:", "$$\\omega = \\sqrt{a}$$", "always", "Costs $5 and $10", ["sub $x^2$"]]
    assert b == {**b, "title": "No maths here", "bullets": ["One", "Two"]} and "math_plain" not in b
    assert c["bullets"] == ["Struck cancelx out", "Fine $y^2$"] and c["math_plain"] == ["\\cancel"]
    assert any("slide 3" in w and "plain characters" in w for w in warnings)
    # read again (the page sends the outline back): the same, and the fallback is still on the slide
    again, _ = S.normalize(o)
    assert again["slides"] == o["slides"]
    planned = D.plan(again, None)
    fell = next(p for p in planned if p.get("title") == "Fallback")
    assert any("plain characters" in r and "\\cancel" in r for r in fell["quality"]["reasons"])
    fine = next(p for p in planned if p.get("title") == "No maths here")
    assert not any("plain characters" in r for r in fine["quality"]["reasons"])


def test_text_is_never_cut_inside_an_equation():
    long = "word " * 30 + "$\\frac{a + b + c + d}{e + f + g + h}$ and more words after it"
    out = S._text(long, 170)
    assert out.endswith("…") and "$" not in out  # the equation the cut fell in is left out whole
    assert S._text(long, 400) == long.strip()
    from research_brain import slides_lint as L
    point = "The rate " + "really " * 30 + "is $\\frac{a}{b}$"
    assert L.tighten(point) == (point, False)  # a point with an equation is not shortened


def test_measurement_counts_equations_as_maths():
    css = D.THEMES["lab"]["body"][1]
    frac = r"$\frac{n_e e^2}{\varepsilon_0 m_e}$"
    # an equation is as wide as it is set, not as its source is long
    assert G.width(frac, 24, css) < G.width("n_e e^2", 24, css) < G.width(frac.strip("$"), 24, css)
    assert G.width("a $x$ b", 24, css) == pytest.approx(G.width("a ", 24, css) + M.box("x")[0] * 24 + G.width(" b", 24, css))
    # an equation never breaks: one too long for the line is one word on a line of its own
    eq = r"$a + b + c + d + e + f + g + h + i + j + k$"
    wide = G.width(eq, 24, css)
    assert G.lines("Text " + eq, 24, wide - 10, css) == 2
    assert G.lines("Text " + eq, 24, wide + G.width("Text ", 24, css) + 10, css) == 1
    assert G.word_widths("Text " + eq + ", more", 24, css)[1] > wide
    # a fraction in the line makes the paragraph taller than its text alone; a superscript does not
    t = D.THEMES["lab"]
    plain = D._para("The ratio is a over b here", 24, t)
    tall = D._para("The ratio is $\\frac{a}{b}$ here", 24, t)
    assert G.text_height([tall], 800) > G.text_height([plain], 800) + 5
    assert tall["line"] == M.TALL_LINE and D._para("Just $x^2$ here", 24, t)["line"] == plain["line"]
    # an equation on a line of its own: centred, no bullet, its own height
    own = D._bullet_paras(["Before", "$$\\frac{a}{b}$$", "After"], 24, t)
    assert [p["bullet"] for p in own] == ["•", None, "•"] and own[1]["align"] == "c" and own[1]["display"]
    assert G.text_height([own[1]], 800) == pytest.approx(M.display_height(r"\frac{a}{b}") * 24)
    assert M.display_height(r"\frac{a}{b}") > M.display_height("x") >= 1.2
    assert M.box(r"\begin{pmatrix} a \\ b \\ c \end{pmatrix}")[1] + M.box(r"\begin{pmatrix} a \\ b \\ c \end{pmatrix}")[2] > 3
    # a numbered list goes on after an equation
    nums = D._bullet_paras(["One", "$$x$$", "Two"], 24, t, numbered=True)
    assert [p["bullet"] for p in nums] == ["1.", None, "2."] and nums[2]["start"] == 2


@pytest.mark.parametrize("key", THEMES)
def test_no_slide_of_a_maths_heavy_deck_overflows(key):
    planned, deck = _deck(key, MATH_DECK)
    assert len(planned) >= len(MATH_DECK["slides"])
    seen = 0
    for s, prims in zip(planned, deck):
        assert _overflow(prims, s["layout"]) == [], f"{key} {s['layout']} “{s.get('title')}”"
        for p in prims:
            if p["type"] == "text":
                for para in p["paras"]:
                    if para.get("segs"):
                        seen += 1
                        assert any("m" in g for g in para["segs"])
                    own = M.display_only(para["text"]) if M.has(para["text"]) else None
                    if own:  # an equation on its own line fits its box's width
                        assert M.box(own, True)[0] * para["size"] <= p["w"] * D.W + 0.5, (key, own)
                        assert para["mh"] == pytest.approx(M.display_height(own), abs=0.01)
            elif p["type"] == "table":
                assert p["segs"] and all(re.fullmatch(r"\d+_\d+", k) for k in p["segs"])
    assert seen >= 15


def test_a_wide_equation_on_its_own_line_is_made_to_fit():
    wide = "$$" + " + ".join(f"a_{{{i}}} x^{{{i}}}" for i in range(9)) + "$$"
    planned, deck = _deck("lab", {"title": "T", "slides": [{"layout": "two-column", "title": "Wide", "left": ["Left", wide], "right": ["Right"]}]})
    paras = [(p, q) for prims in deck for p in prims if p["type"] == "text" for q in p["paras"] if q.get("display")]
    assert paras
    for p, q in paras:
        assert M.box(M.display_only(q["text"]), True)[0] * q["size"] <= p["w"] * D.W + 0.5
        assert q["size"] < 16  # smaller than the text around it, to fit the column


def _slides_xml(raw):
    z = zipfile.ZipFile(io.BytesIO(raw))
    return {n: z.read(n).decode("utf-8") for n in sorted(z.namelist(), key=lambda n: (len(n), n)) if re.match(r"ppt/slides/slide\d+\.xml", n)}


@pytest.mark.parametrize("key", ["lab", "chalk"])
def test_the_file_holds_real_maths_with_readable_text_for_a_reader_without_it(key):
    from pptx import Presentation
    o, _ = S.normalize(MATH_DECK)
    raw, name = S.export(o, "@" + key)
    assert name == "Plasma oscillations in one page of maths.pptx"
    prs = Presentation(io.BytesIO(raw))  # the file opens
    xmls = _slides_xml(raw)
    assert len(xmls) == len(prs.slides) >= len(MATH_DECK["slides"])
    total = 0
    for n, x in xmls.items():
        root = etree.fromstring(x.encode("utf-8"))  # well formed
        assert "$" not in "".join(t.text or "" for t in root.iter(AN + "t")).replace("$5", "").replace("$10", ""), n
        alts = root.findall(".//{%s}AlternateContent" % M.MC_NS)
        maths = root.findall(".//{%s}m" % M.A14_NS)
        total += len(maths)
        for m in maths:  # every equation is inside the branch a reader must understand a14 to take
            choice = next(a for a in m.iterancestors() if a.tag == "{%s}Choice" % M.MC_NS)
            # a table asks for more than Keynote knows, which drops an equation in a cell: Keynote takes the copy
            table = choice.find(".//" + AN + "tbl") is not None
            assert choice.get("Requires") == ("a14 p15" if table else "a14") and choice.nsmap.get("a14") == M.A14_NS
            assert all(choice.nsmap.get(k) for k in choice.get("Requires").split())
            assert _schema_faults(m) == []
            # in its paragraph the properties come first (PowerPoint ignores them after an equation)
            par = m.getparent()
            assert par.tag == AN + "p" and par[0].tag == AN + "pPr"
        for alt in alts:
            choice, fallback = alt[0], alt[1]
            assert fallback.tag == "{%s}Fallback" % M.MC_NS and fallback.find(".//{%s}m" % M.A14_NS) is None
            # the copy holds the same shape with each equation as readable characters
            assert choice[0].tag == fallback[0].tag
            want = "".join(t.text or "" for t in fallback.iter(AN + "t"))
            assert "\\" not in want and "$" not in want.replace("$5", "").replace("$10", "")
            assert len(list(fallback.iter(AN + "p"))) == len(list(choice.iter(AN + "p")))
    assert total >= 30
    two = next(x for x in xmls.values() if "The electron plasma frequency" in x)
    fb = etree.fromstring(two.encode("utf-8")).find(".//{%s}Fallback" % M.MC_NS)
    text = "".join(t.text or "" for t in fb.iter(AN + "t"))
    assert "ωₚₑ = √((nₑ e²)/(ε₀ mₑ))" in text and "10¹⁸\u2009m⁻³" in text and "9\u2009GHz" in text
    # the slide that fell back: plain characters, no equation object for that point, and the price as written
    last = next(x for x in xmls.values() if "What falls back" in x)
    assert "cancelx + y" in last and "The valve costs $5 and the sensor $10" in last
    # speaker notes and the deck's title stay plain
    assert prs.core_properties.title == "Plasma oscillations in one page of maths"


def test_a_deck_without_maths_is_written_as_before():
    o, _ = S.normalize({"title": "Plain", "slides": [{"layout": "bullets", "title": "Costs", "bullets": ["A $5 valve and a $10 sensor", "50% more"]},
                                                     {"layout": "table", "title": "T", "columns": ["A", "B"], "rows": [["1", "$2"], ["3", "$4"]]}]})
    raw, _ = S.export(o, "@lab")
    for n, x in _slides_xml(raw).items():
        assert "AlternateContent" not in x and "oMath" not in x and "​" not in x, n
    planned, deck = _deck("lab", o)
    assert not any(q.get("segs") for prims in deck for p in prims if p["type"] == "text" for q in p["paras"])
    assert not any(p.get("segs") for prims in deck for p in prims if p["type"] == "table")


def test_the_preview_gets_each_equation_with_its_plain_characters():
    planned, deck = _deck("lab", MATH_DECK)
    prims = next(pr for s, pr in zip(planned, deck) if s.get("title") == "The electron plasma frequency")
    paras = [q for p in prims if p["type"] == "text" for q in p["paras"]]
    eq = next(q for q in paras if q.get("display"))
    assert eq["segs"] == [{"m": r"\omega_{pe} = \sqrt{\frac{n_e e^2}{\varepsilon_0 m_e}}", "p": "ωₚₑ = √((nₑ e²)/(ε₀ mₑ))", "d": True}]
    mixed = next(q for q in paras if q["text"].startswith("For "))
    assert [("t" in g, "m" in g) for g in mixed["segs"]] == [(True, False), (False, True), (True, False), (False, True)]
    assert mixed["segs"][0] == {"t": "For "} and mixed["segs"][1]["p"] == "nₑ = 10¹⁸\u2009m⁻³"


def test_a_deck_from_an_uploaded_template_keeps_plain_characters_and_says_so():
    flat = S._math_flat(S.normalize(MATH_DECK)[0])
    two = flat["slides"][1]
    assert "$" not in " ".join(two["bullets"]) and "ωₚₑ = √" in two["bullets"][1]
    assert two["math_plain"] == ["template"]
    planned = D.plan(flat, None)
    hit = next(p for p in planned if p.get("title") == "The electron plasma frequency")
    assert any("your own template" in r for r in hit["quality"]["reasons"])
