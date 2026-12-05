"""The charts' one palette (static/figures.js PAL), computed, not eyeballed:

- every pair of the eight series colours stays apart for a reader with deuteranopia, protanopia or tritanopia (the
  colours as each sees them, Machado, Oliveira and Fernandes 2009, compared with CIEDE2000), in the light theme and
  the dark one;
- in greyscale the first four are different greys (past that each series' dash and marker tell it apart, which
  tests/e2e/test_figure_check_e2e.py checks);
- every colour has the contrast of a graphic (3:1, WCAG 1.4.11) on the background of each style: white (Paper, saved
  files), the app's sheet, Expressive's card, and the dark theme's card and sheet;
- no style has a palette of its own (Presentation's and Expressive's were never tested), and the sequential ramp's
  lightest step shows on its background (it started near white);
- the two ramps a heatmap and its colour bar are drawn in: the sequential one runs one way in lightness for every
  reader (full colour vision, each deficiency, greyscale), in steps large enough to see; the diverging one has a
  light (dark theme: dark) centre, each arm running one way from it in steps a reader sees, and its two arms stay
  apart for each deficiency. In greyscale a diverging ramp shows how far a value is from the centre, not on which
  side: the two arms print as the same greys (true of any diverging ramp), which is why a diverging field's contour
  lines are dashed below the centre.

Run:  python -m pytest -q tests/test_figure_palette.py
"""
from __future__ import annotations

import itertools
import math
import re
from pathlib import Path

import pytest

SRC = (Path(__file__).resolve().parents[1] / "static" / "figures.js").read_text(encoding="utf-8")

# Colours as seen with each colour vision deficiency, at full severity, on linear RGB (Machado et al. 2009).
CVD = {
    "protanopia": [[0.152286, 1.052583, -0.204868], [0.114503, 0.786281, 0.099216], [-0.003882, -0.048116, 1.051998]],
    "deuteranopia": [[0.367322, 0.860646, -0.227968], [0.280085, 0.672501, 0.047413], [-0.011820, 0.042940, 0.968881]],
    "tritanopia": [[1.255528, -0.076749, -0.178779], [-0.078411, 0.930809, 0.147602], [0.004733, 0.691367, 0.303900]],
}
MIN_CVD = 10.0     # CIEDE2000 between any two colours as each deficiency sees them (Okabe-Ito without yellow has 8.2)
MIN_NORMAL = 15.0  # and with full colour vision
MIN_GREY4 = 8.0    # CIE L* between any two of the first four, printed in black and white
MIN_CONTRAST = 3.0


def _linear(hex_):
    h = hex_.lstrip("#")
    return [v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4 for v in (int(h[i:i + 2], 16) / 255 for i in (0, 2, 4))]


def _lum(lin):
    return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]


def contrast(a, b):
    la, lb = _lum(_linear(a)), _lum(_linear(b))
    return (max(la, lb) + 0.05) / (min(la, lb) + 0.05)


def _lab(lin):
    x = (0.4124564 * lin[0] + 0.3575761 * lin[1] + 0.1804375 * lin[2]) / 0.95047
    y = _lum(lin)
    z = (0.0193339 * lin[0] + 0.1191920 * lin[1] + 0.9503041 * lin[2]) / 1.08883
    f = lambda t: t ** (1 / 3) if t > 216 / 24389 else (24389 / 27 * t + 16) / 116  # noqa: E731
    return 116 * f(y) - 16, 500 * (f(x) - f(y)), 200 * (f(y) - f(z))


def seen(hex_, kind):
    """The colour in linear RGB as `kind` sees it: 'normal', 'grey' or a deficiency."""
    lin = _linear(hex_)
    if kind == "normal":
        return lin
    if kind == "grey":
        return [_lum(lin)] * 3
    return [min(1.0, max(0.0, sum(CVD[kind][i][j] * lin[j] for j in range(3)))) for i in range(3)]


def lstar(hex_):
    return _lab(_linear(hex_))[0]


def ciede2000(l1, l2):
    L1, a1, b1 = l1
    L2, a2, b2 = l2
    c1, c2 = math.hypot(a1, b1), math.hypot(a2, b2)
    cb = (c1 + c2) / 2
    g = 0.5 * (1 - math.sqrt(cb ** 7 / (cb ** 7 + 25 ** 7)))
    a1p, a2p = (1 + g) * a1, (1 + g) * a2
    c1p, c2p = math.hypot(a1p, b1), math.hypot(a2p, b2)
    h1 = math.degrees(math.atan2(b1, a1p)) % 360 if c1p else 0.0
    h2 = math.degrees(math.atan2(b2, a2p)) % 360 if c2p else 0.0
    dl, dc = L2 - L1, c2p - c1p
    dh = 0.0 if c1p * c2p == 0 else (h2 - h1 if abs(h2 - h1) <= 180 else h2 - h1 - 360 if h2 - h1 > 180 else h2 - h1 + 360)
    dH = 2 * math.sqrt(c1p * c2p) * math.sin(math.radians(dh / 2))
    lb, cbp = (L1 + L2) / 2, (c1p + c2p) / 2
    if c1p * c2p == 0:
        hb = h1 + h2
    elif abs(h1 - h2) <= 180:
        hb = (h1 + h2) / 2
    else:
        hb = (h1 + h2 + 360) / 2 if h1 + h2 < 360 else (h1 + h2 - 360) / 2
    t = (1 - 0.17 * math.cos(math.radians(hb - 30)) + 0.24 * math.cos(math.radians(2 * hb))
         + 0.32 * math.cos(math.radians(3 * hb + 6)) - 0.20 * math.cos(math.radians(4 * hb - 63)))
    rc = 2 * math.sqrt(cbp ** 7 / (cbp ** 7 + 25 ** 7))
    sl = 1 + 0.015 * (lb - 50) ** 2 / math.sqrt(20 + (lb - 50) ** 2)
    sc, sh = 1 + 0.045 * cbp, 1 + 0.015 * cbp * t
    rt = -math.sin(math.radians(60 * math.exp(-(((hb - 275) / 25) ** 2)))) * rc
    return math.sqrt((dl / sl) ** 2 + (dc / sc) ** 2 + (dH / sh) ** 2 + rt * (dc / sc) * (dH / sh))


def apart(a, b, kind):
    return ciede2000(_lab(seen(a, kind)), _lab(seen(b, kind)))


def worst_pair(colours, kind):
    return min((apart(a, b, kind), a, b) for a, b in itertools.combinations(colours, 2))


def _palette():
    block = re.search(r"const PAL = \{(.*?)\n  \};", SRC, re.S).group(1)
    out = {}
    for theme in ("light", "dark"):
        part = re.search(theme + r": \{(.*?)\n    \}", block, re.S).group(1)
        out[theme] = {k: re.findall(r"#[0-9A-Fa-f]{6}", re.search(k + r": \[(.*?)\]", part).group(1)) for k in ("cat", "seq", "div")}
    return out


PAL = _palette()
LOOKS = re.search(r"const CHART_LOOKS = \{(.*?)\n  \};", SRC, re.S).group(1)
# the backgrounds a chart is drawn on: the card and the sheet of each theme (theme()), and a look's own card
_card = re.search(r"card: dark \? '(#[0-9A-Fa-f]{6})' : '(#[0-9A-Fa-f]{6})'", SRC)
_sheet = re.search(r"sheet: v\('--sheet', '(#[0-9A-Fa-f]{6})', '(#[0-9A-Fa-f]{6})'\)", SRC)
BACKGROUNDS = {
    "light": {"white (Paper, Presentation, Minimal, saved files)": _card.group(2), "the app's sheet": _sheet.group(1),
              **{f"a look's card {bg}": bg for bg in re.findall(r"\bbg: '(#[0-9A-Fa-f]{6})'", LOOKS)}},
    "dark": {"the dark card": _card.group(1), "the dark sheet": _sheet.group(2)},
}


def test_the_colour_maths_is_right():
    """Known values: black on white is 21:1; the same colour is 0 apart; red and green, far apart with full colour
    vision, are close for a deuteranope; and the palette this one replaced fails the same test (it has teeth)."""
    assert round(contrast("#000000", "#FFFFFF"), 1) == 21.0
    assert apart("#3366CC", "#3366CC", "deuteranopia") == 0
    assert round(lstar("#777777"), 0) == 50
    # the CIEDE2000 test pair of Sharma et al. (2005): 2.0425
    assert abs(ciede2000((50.0, 2.6772, -79.7751), (50.0, 0.0, -82.7485)) - 2.0425) < 1e-3
    red, green = "#D62728", "#2CA02C"
    assert apart(red, green, "normal") > 40 and apart(red, green, "deuteranopia") < apart(red, green, "normal") / 2
    old = ["#3E6FA8", "#D8763A", "#3D9673", "#C24D5E", "#7D63B3", "#BF9A2D", "#2E8EA6", "#85857C"]
    assert worst_pair(old, "deuteranopia")[0] < 5 and min(contrast(c, "#FFFFFF") for c in old) < MIN_CONTRAST


def test_one_palette_for_every_style():
    assert len(PAL["light"]["cat"]) == 8 and len(PAL["dark"]["cat"]) == 8
    assert len(set(PAL["light"]["cat"])) == 8 and len(set(PAL["dark"]["cat"])) == 8
    assert not re.search(r"\bcat:", LOOKS), "a chart look has a palette of its own again: every style uses PAL"
    for look in ("presentation", "paper", "minimal", "expressive"):
        assert re.search(r"\b" + look + r": \{", LOOKS), look
    # Python plots (static/looks.js mplLook) cycle through the same colours
    looks_js = (Path(__file__).resolve().parents[1] / "static" / "looks.js").read_text(encoding="utf-8")
    cycle = re.findall(r"#[0-9A-Fa-f]{6}", re.search(r"const cycle = \[(.*?)\]", looks_js).group(1))
    assert cycle == PAL["light"]["cat"], cycle


@pytest.mark.parametrize("theme", ["light", "dark"])
@pytest.mark.parametrize("kind", ["normal", "deuteranopia", "protanopia", "tritanopia"])
def test_every_pair_of_series_colours_stays_apart(theme, kind):
    d, a, b = worst_pair(PAL[theme]["cat"], kind)
    need = MIN_NORMAL if kind == "normal" else MIN_CVD
    assert d >= need, f"{theme} palette, {kind}: {a} and {b} are {d:.1f} apart (CIEDE2000), under {need}"


@pytest.mark.parametrize("theme", ["light", "dark"])
def test_the_first_series_print_as_different_greys(theme):
    """Two, three and four series (most charts) are told apart in black and white by their colour alone; with more,
    by each series' dash and marker, and filled marks take the colours whose greys are furthest apart (the check)."""
    first = PAL[theme]["cat"][:4]
    d, a, b = min((abs(lstar(x) - lstar(y)), x, y) for x, y in itertools.combinations(first, 2))
    assert d >= MIN_GREY4, f"{theme} palette: {a} and {b} print as nearly the same grey (L* {d:.1f} apart)"
    assert abs(lstar(first[0]) - lstar(first[1])) >= 15  # two series: clearly a dark and a light grey
    # and no two of the eight are the very same grey
    assert worst_pair(PAL[theme]["cat"], "grey")[0] >= 1.0


@pytest.mark.parametrize("theme", ["light", "dark"])
def test_every_series_colour_has_contrast_on_every_background(theme):
    assert len(BACKGROUNDS["light"]) >= 3, BACKGROUNDS  # white, the sheet and Expressive's card were found in the file
    for name, bg in BACKGROUNDS[theme].items():
        for c in PAL[theme]["cat"]:
            assert contrast(c, bg) >= MIN_CONTRAST, f"{c} on {name} ({bg}): {contrast(c, bg):.2f}:1, under {MIN_CONTRAST}:1"


def test_the_sequential_ramp_shows_from_its_first_step():
    """A heatmap's lowest cells are drawn in the ramp's first colour: near white on white (or near the dark card in
    the dark theme) they vanished. Each ramp also runs one way, lighter to darker or the reverse."""
    for theme, bgs in BACKGROUNDS.items():
        seq = PAL[theme]["seq"]
        for name, bg in bgs.items():
            assert contrast(seq[0], bg) >= 1.3, f"{theme} ramp starts at {seq[0]}, {contrast(seq[0], bg):.2f}:1 on {name}"
        ls = [lstar(c) for c in seq]
        steps = [b - a for a, b in zip(ls, ls[1:])]
        assert all(s < -3 for s in steps) or all(s > 3 for s in steps), (theme, [round(x) for x in ls])


VISION = ["normal", "deuteranopia", "protanopia", "tritanopia", "grey"]


def _l(hex_, kind):
    return _lab(seen(hex_, kind))[0]


@pytest.mark.parametrize("theme", ["light", "dark"])
@pytest.mark.parametrize("kind", VISION)
def test_the_sequential_ramp_is_ordered_for_every_reader(theme, kind):
    """A field's values are read off the ramp by lightness: it runs one way, in steps of 4 L* or more, for full colour
    vision, each deficiency and in black and white, and its two ends are far apart."""
    seq = PAL[theme]["seq"]
    ls = [_l(c, kind) for c in seq]
    steps = [b - a for a, b in zip(ls, ls[1:])]
    assert all(s <= -4 for s in steps) or all(s >= 4 for s in steps), (theme, kind, [round(x) for x in ls])
    assert abs(ls[-1] - ls[0]) >= 50, (theme, kind, [round(x) for x in ls])
    assert min(apart(a, b, kind) for a, b in zip(seq, seq[1:])) >= 4


@pytest.mark.parametrize("theme", ["light", "dark"])
@pytest.mark.parametrize("kind", VISION)
def test_the_diverging_ramp_is_ordered_from_its_centre_for_every_reader(theme, kind):
    """Seven steps, the centre the lightest (in the dark theme the darkest); each arm runs one way from it, by 5 L*
    or more a step, so the distance from the centre reads by lightness for every reader, in greyscale too."""
    div = PAL[theme]["div"]
    assert len(div) == 7
    ls = [_l(c, kind) for c in div]
    sign = 1 if theme == "light" else -1  # the centre is lighter (light theme) or darker (dark) than the arms
    left = [sign * (ls[i + 1] - ls[i]) for i in range(0, 3)]
    right = [sign * (ls[i] - ls[i + 1]) for i in range(3, 6)]
    assert all(s >= 5 for s in left + right), (theme, kind, [round(x) for x in ls])
    assert sign * (ls[3] - ls[0]) >= 40 and sign * (ls[3] - ls[6]) >= 40
    # the arms are about as deep as each other, so a value and its opposite read as equally far from the centre
    # (a protanope sees the red arm darker than the blue one, by up to 16 L* in the dark theme)
    assert abs(ls[0] - ls[6]) <= 17 and abs(ls[1] - ls[5]) <= 17 and abs(ls[2] - ls[4]) <= 12, (theme, kind, [round(x) for x in ls])


@pytest.mark.parametrize("theme", ["light", "dark"])
@pytest.mark.parametrize("kind", ["normal", "deuteranopia", "protanopia", "tritanopia"])
def test_the_diverging_ramps_two_sides_stay_apart(theme, kind):
    """Below and above the centre are different colours for every colour vision: each step and its mirror are far
    apart (red against blue: a deuteranope's and a protanope's confusion is red against green)."""
    div = PAL[theme]["div"]
    for i in range(3):
        d = apart(div[i], div[6 - i], kind)
        need = 30 if i == 0 else 20 if i == 1 else 10
        assert d >= need, f"{theme} diverging ramp, {kind}: {div[i]} and {div[6 - i]} are {d:.1f} apart, under {need}"


def test_in_greyscale_a_diverging_ramp_does_not_tell_its_sides_apart():
    """Stated, not hidden: the two ends print as nearly the same grey, so the side is told another way (dashed
    contour lines below the centre, static/figures.js; the numbers on the colour bar)."""
    for theme in ("light", "dark"):
        div = PAL[theme]["div"]
        assert apart(div[0], div[6], "grey") < 10
    assert "rb_contours_below" in SRC and "strokeDash: [3, 2.5]" in SRC


def test_a_field_is_drawn_in_the_tested_ramps():
    """The continuous heatmap and its colour bar take the theme's sequential and diverging ramps (t.seq, t.div), the
    same ones tested above, and no colours of their own."""
    body = SRC[SRC.index("const fieldMap = (v, vals) => {"):SRC.index("return { bar, cellOf")]
    assert "let ramp = isDiv ? t.div : t.seq;" in body
    assert not re.findall(r"#[0-9A-Fa-f]{6}", body.replace("#FFFFFF", "").replace("#15181B", "").replace("#000000", "")), "a colour written into the field"
