"""The browser tab icon: every HTML page links static/favicon.svg (dark ink on a light browser theme, white on a
dark one) with a PNG fallback for Safari, and the favicon draws exactly the same mark as static/brain.svg."""
from __future__ import annotations

import re
import struct
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
STATIC = ROOT / "static"
FAVICON = STATIC / "favicon.svg"


def _shapes(svg: str) -> list[str]:
    """The mark's drawing elements with colours and classes removed: what must match brain.svg."""
    els = re.findall(r"<(?:path|circle)\b[^>]*>", svg)
    return [re.sub(r'\s(?:fill|stroke|class)="[^"]*"', "", e) for e in els]


def _pages() -> dict[str, str]:
    from research_brain import localauth
    pages = {p.name: p.read_text(encoding="utf-8") for p in STATIC.glob("*.html")}
    pages["locked"] = localauth.locked_page().decode()
    return pages


def test_every_page_links_the_svg_and_png_icons():
    pages = _pages()
    assert {"index.html", "viewer.html", "locked"} <= set(pages)
    for name, html in pages.items():
        assert '<link rel="icon" type="image/svg+xml" href="/static/favicon.svg">' in html, name
        assert '<link rel="icon" type="image/png" sizes="32x32" href="/static/icons/favicon-32.png">' in html, name
        assert 'rel="icon" type="image/svg+xml" href="/static/brain.svg"' not in html, name
        # the PNG comes first, so browsers that read SVG favicons take the SVG
        assert html.index("favicon-32.png") < html.index("/static/favicon.svg"), name


def test_pages_with_a_theme_toggle_load_the_icon_swap():
    for name in ("index.html", "viewer.html"):
        assert '<script defer src="/static/favicon.js"></script>' in (STATIC / name).read_text(encoding="utf-8"), name


def test_favicon_has_a_dark_scheme_rule_that_turns_the_mark_white():
    svg = FAVICON.read_text(encoding="utf-8")
    light, _, dark = svg.partition("@media (prefers-color-scheme: dark)")
    assert dark, "favicon.svg needs a prefers-color-scheme: dark rule"
    assert re.search(r"svg\s*\{\s*stroke:\s*#15181B", light)
    assert re.search(r"svg\s*\{\s*stroke:\s*#FFFFFF", dark)
    # favicon.js forces a scheme by rewriting exactly this text, so it must appear once
    assert svg.count("@media (prefers-color-scheme: dark)") == 1
    assert "@media (prefers-color-scheme: dark)" in (STATIC / "favicon.js").read_text(encoding="utf-8")


def test_favicon_draws_the_same_mark_as_brain_svg():
    brain = (STATIC / "brain.svg").read_text(encoding="utf-8")
    fav = FAVICON.read_text(encoding="utf-8")
    assert _shapes(fav) == _shapes(brain) and len(_shapes(brain)) > 10
    assert re.search(r'viewBox="0 0 40 34"', fav)


def test_png_fallback_is_a_32px_image():
    data = (STATIC / "icons" / "favicon-32.png").read_bytes()
    assert data[:8] == b"\x89PNG\r\n\x1a\n"
    assert struct.unpack(">II", data[16:24]) == (32, 32)


def test_the_locked_page_may_load_the_tab_icon():
    from research_brain import localauth
    assert localauth.is_public("/static/favicon.svg", "GET")
    assert localauth.is_public("/static/icons/favicon-32.png", "GET")
