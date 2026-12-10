"""Copying math as readable text (static/textitle.js mathText, static/copytext.js; app/texplain.py for .pptx text).

Speaker notes, email and plain text boxes can't typeset LaTeX, so "$\\sigma_j \\approx 10^{-17}$" must read
"σⱼ ≈ 10⁻¹⁷". The JS (copy buttons, selections) and Python (slide text and notes) converters must agree.
"""
from __future__ import annotations

import io
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from research_brain import texplain as T

ROOT = Path(__file__).resolve().parent.parent

CASES = [
    (r"\sigma_j", "σⱼ"),
    (r"x^2", "x²"),
    (r"10^{-17}", "10⁻¹⁷"),
    (r"E_0", "E₀"),
    (r"x_{max}", "x_max"),
    (r"\frac{a}{b}", "a/b"),
    (r"\frac{a+b}{2}", "(a+b)/2"),
    # a fraction followed by another factor is bracketed and joined with "·" (it read as one long division)
    (r"\frac{N_j}{N_0}\,\frac{d\sigma_{\rm el}}{d\Omega}(\theta)", "(Nⱼ/N₀) · dσₑₗ/dΩ(θ)"),
    (r"\frac{1}{2} m v^2", "(1/2) · m v²"),
    (r"\frac{d\sigma_j}{d\Omega}(\theta) = \frac{N_j}{N_0}", "dσⱼ/dΩ(θ) = Nⱼ/N₀"),
    (r"\frac{a}{b} + c", "a/b + c"),
    (r"\frac{a}{b}\le 1", "a/b ≤ 1"),
    (r"\sqrt{x}", "√x"),
    (r"\sqrt{x+1}", "√(x+1)"),
    (r"\sqrt[3]{x}", "∛x"),
    (r"\hat x", "x̂"),
    (r"\bar v", "v̄"),
    (r"5\,\text{cm}^2/\text{sr}", "5 cm²/sr"),
    (r"\left( x \right)", "(x)"),
    (r"\langle \sigma v \rangle", "⟨σv⟩"),
    (r"\pm", "±"),
    (r"a \times b \approx c \le d \to e", "a × b ≈ c ≤ d → e"),
    (r"\infty \partial \nabla \int \sum", "∞ ∂ ∇ ∫ Σ"),
    (r"T^\circ", "T°"),
    (r"\mathrm{d}\sigma_j/\mathrm{d}\Omega", "dσⱼ/dΩ"),
    (r"\nabla \cdot \mathbf{E} = \frac{\rho}{\varepsilon_0}", "∇ · E = ρ/ε₀"),
    (r"k_{ij}(T_e) = \langle \sigma v \rangle", "kᵢⱼ(Tₑ) = ⟨σv⟩"),
    (r"\begin{aligned} a &= b \\ c &= d \end{aligned}", "a = b\nc = d"),
    (r"\text{e-beam}", "e-beam"),
    (r"\sin\theta", "sin θ"),
]


@pytest.mark.parametrize("tex,want", CASES)
def test_latex_reads_as_unicode(tex, want):
    assert T.math(tex) == want


def test_no_backslash_or_dollar_is_left():
    for tex, _ in CASES:
        out = T.math(tex)
        assert "\\" not in out and "$" not in out, (tex, out)


def test_text_converts_only_its_math():
    assert T.plain(r"The DCS $d\sigma_j/d\Omega$ is $\approx 10^{-17}$ cm$^2$.") == "The DCS dσⱼ/dΩ is ≈ 10⁻¹⁷ cm²."
    assert T.plain("Costs $5 and $10, no math here.") == "Costs $5 and $10, no math here."  # Pandoc's rule
    assert T.plain(r"Display: $$\frac{N_j}{N_0}$$ done") == "Display: Nⱼ/N₀ done"
    assert T.plain(r"Inline \(\alpha/N\) too") == "Inline α/N too"
    assert T.plain("plain text") == "plain text"


def test_slide_text_and_speaker_notes_read_as_unicode_in_the_pptx():
    from pptx import Presentation

    from research_brain import slides as S
    o, _ = S.normalize({"title": r"EELS: $d\sigma_j/d\Omega$", "slides": [
        {"layout": "bullets", "title": r"Ratio to the elastic peak", "bullets": [r"$N_j/N_0$ times $T(0)/T(\Delta E_j)$"],
         "notes": r"Say: $\sigma_j \approx 10^{-17}\,\text{cm}^2$ at $E_0 = 20$ eV."}]})
    raw, _ = S.export(o, "", {}, None)
    prs = Presentation(io.BytesIO(raw))
    notes = " ".join(s.notes_slide.notes_text_frame.text for s in prs.slides if s.has_notes_slide)
    # a shape with a real equation is written twice: PowerPoint's own maths for readers that know it, and a copy in plain
    # characters (the fallback) for every other reader. python-pptx sees neither, so the copy is read from the XML.
    mc = "{http://schemas.openxmlformats.org/markup-compatibility/2006}"
    a = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
    texts = " ".join(sh.text_frame.text for s in prs.slides for sh in s.shapes if sh.has_text_frame)
    texts += " " + " ".join("".join(t.text or "" for t in p.iter(a + "t")) for s in prs.slides
                            for fb in s.element.iter(mc + "Fallback") for p in fb.iter(a + "p"))
    maths = sum(1 for s in prs.slides for _ in s.element.iter("{http://schemas.openxmlformats.org/officeDocument/2006/math}oMath"))
    assert maths >= 2
    assert "σⱼ ≈ 10⁻¹⁷" in notes and "E₀ = 20" in notes
    assert "Nⱼ/N₀" in texts and "dσⱼ/dΩ" in texts
    assert "$" not in notes + texts and "\\" not in notes + texts


def _node(script: str) -> str:
    node = shutil.which("node")
    if not node:
        pytest.skip("no node to run the page's converter")
    return subprocess.run([node, "-e", script], capture_output=True, text=True, encoding="utf-8", timeout=60, check=True).stdout


def test_the_page_and_the_server_convert_the_same_way():
    """static/textitle.js mathText (copying) and app/texplain.py (slides) give the same text."""
    cases = [c for c, _ in CASES] + [
        r"\left(\frac{d\sigma}{d\Omega}\right)_{\rm Xe} = \frac{I_{\rm Xe}}{I_{\rm He}}\sqrt{\frac{M_{\rm He}}{M_{\rm Xe}}}",
        r"0.015 \times 1.05 \times 5\times10^{-17} \approx 7.9\times10^{-19}\ \text{cm}^2/\text{sr}.",
        r"\sigma_j(E_0) = 2\pi\int_0^{\pi}\frac{d\sigma_j}{d\Omega}\sin\theta\,d\theta", r"6s[3/2]_2", r"x^{1/2}", r"f'(x)"]
    js = json.loads(_node(
        f"global.window={{}}; require({json.dumps(str(ROOT / 'static' / 'textitle.js'))});"
        f"console.log(JSON.stringify({json.dumps(cases)}.map(window.RBTitle.mathText)))"))
    assert js == [T.math(c) for c in cases]


def test_markdown_copies_as_readable_text():
    md = ("## Step B: ratio to the elastic peak\n\n"
          "The **ratio** of each peak to the elastic one, at $\\theta$:\n\n"
          "$$\\frac{d\\sigma_j}{d\\Omega} = \\frac{N_j}{N_0}\\,\\frac{d\\sigma_{\\rm el}}{d\\Omega}$$\n\n"
          "- Elastic DCS $= 5\\times10^{-17}$ cm$^2$/sr\n- See [Khakoo](https://example.org/k) and `code_x`\n\n"
          "| Level | $E_j$ (eV) |\n|---|---|\n| $6s[3/2]_2$ | 8.315 |\n\n"
          "```python\nx = a_b ** 2  # $kept$\n```\n\n"
          "```chart\n{\"title\": \"Yield by method\", \"data\": []}\n```\n")
    out = _node(
        "global.window={}; global.localStorage={getItem:()=>null,setItem(){}};"
        f"require({json.dumps(str(ROOT / 'static' / 'textitle.js'))}); require({json.dumps(str(ROOT / 'static' / 'copytext.js'))});"
        f"process.stdout.write(window.RBCopyText.fromMarkdown({json.dumps(md)}))")
    assert out.splitlines()[0] == "Step B: ratio to the elastic peak"
    assert "The ratio of each peak to the elastic one, at θ:" in out
    assert "dσⱼ/dΩ = (Nⱼ/N₀) · dσₑₗ/dΩ" in out  # the two fractions apart (one long division before)
    assert "• Elastic DCS = 5 × 10⁻¹⁷ cm²/sr" in out
    assert "• See Khakoo and code_x" in out
    assert "Level\tEⱼ (eV)" in out and "6s[3/2]₂\t8.315" in out
    assert "x = a_b ** 2  # $kept$" in out  # code exactly as written
    assert "[Chart: Yield by method]" in out
    rest = out.replace("x = a_b ** 2  # $kept$", "")
    assert "$" not in rest and "\\" not in rest and "**" not in rest and "##" not in rest and "|" not in rest
