"""The browser tab icon in a real browser: on a light and a dark browser theme the icon link resolves to the
SVG (200, image/svg+xml), the SVG draws dark ink on light and white on dark, and when the app's own theme is
set to Light or Dark (static/favicon.js) the icon follows that choice instead. The server and browser fixtures
are in conftest.py (a scratch library and data folder, never the real ones)."""
from __future__ import annotations

import json
import urllib.request

import pytest

try:
    from playwright.sync_api import expect  # noqa: F401
except ImportError:  # pragma: no cover
    pytest.skip("playwright is not installed", allow_module_level=True)

# Draws the current tab icon onto a canvas and returns the darkest-or-lightest ink pixel's mean channel value
# (transparent pixels skipped): about 21 for dark ink (#15181B), 255 for white.
INK = """async () => {
  const link = document.querySelector('link[rel="icon"][type="image/svg+xml"]');
  const img = new Image();
  img.src = link.href;
  await img.decode();
  const c = document.createElement('canvas'); c.width = 80; c.height = 68;
  const g = c.getContext('2d'); g.drawImage(img, 0, 0, 80, 68);
  const d = g.getImageData(0, 0, 80, 68).data;
  let best = null, bestA = 0;
  for (let i = 0; i < d.length; i += 4) {
    const [r, gg, b, a] = [d[i], d[i + 1], d[i + 2], d[i + 3]];
    if (a > bestA && !(r > gg + 40 && r > b + 40)) { bestA = a; best = (r + gg + b) / 3; }  // skip the red dot
  }
  return best;
}"""


def _icon(page) -> dict:
    return page.evaluate("""() => { const l = document.querySelector('link[rel="icon"][type="image/svg+xml"]');
      return { href: l.href, variant: l.dataset.variant || null }; }""")


def _open(browser, server, scheme, path="/", theme=None):
    c = browser.new_context(color_scheme=scheme, viewport={"width": 1200, "height": 800})
    c.route("**/*", lambda r: r.continue_() if r.request.url.startswith((server["base"], "data:", "blob:")) else r.abort())
    if theme:
        c.add_init_script(f"try {{ localStorage.setItem('rb.theme', {json.dumps(json.dumps(theme))}); }} catch (e) {{}}")
    page = c.new_page()
    page.goto(server["base"] + path)
    page.wait_for_function("() => document.querySelector('link[rel=\"icon\"][type=\"image/svg+xml\"]').dataset.variant")
    return c, page


@pytest.mark.parametrize("scheme", ["light", "dark"])
def test_icon_follows_the_browser_scheme(browser, server, scheme):
    c, page = _open(browser, server, scheme)
    try:
        icon = _icon(page)
        assert icon["variant"] == "system"
        assert "/static/favicon.svg" in icon["href"]
        with urllib.request.urlopen(icon["href"], timeout=10) as r:
            assert r.status == 200 and r.headers["Content-Type"].startswith("image/svg+xml")
            assert b"prefers-color-scheme: dark" in r.read()
        ink = page.evaluate(INK)
        assert (ink > 200) if scheme == "dark" else (ink < 60), ink
    finally:
        c.close()


@pytest.mark.parametrize("scheme,theme", [("light", "dark"), ("dark", "light")])
def test_app_theme_overrides_the_browser_scheme(browser, server, scheme, theme):
    c, page = _open(browser, server, scheme, theme=theme)
    try:
        icon = _icon(page)
        assert icon["variant"] == theme
        assert icon["href"].startswith("data:image/svg+xml")
        ink = page.evaluate(INK)
        assert (ink > 200) if theme == "dark" else (ink < 60), ink
        # back to System: the file itself again
        page.evaluate("() => { delete document.documentElement.dataset.theme; }")
        page.wait_for_function("() => document.querySelector('link[rel=\"icon\"][type=\"image/svg+xml\"]').dataset.variant === 'system'")
        assert "/static/favicon.svg" in _icon(page)["href"]
    finally:
        c.close()


def test_viewer_page_has_the_icon_too(browser, server):
    c, page = _open(browser, server, "dark", path="/viewer/none", theme="light")
    try:
        assert _icon(page)["variant"] == "light"
        assert page.evaluate(INK) < 60
    finally:
        c.close()
