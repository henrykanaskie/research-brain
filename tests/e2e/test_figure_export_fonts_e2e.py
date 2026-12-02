"""Saved Mermaid drawings and diagrams match the screen in the fonts Windows and Linux draw (static/figexport.js,
static/visuals.js, static/figedit.js mermaidSource): Arial (Windows) and Verdana (wider than Linux's DejaVu Sans)
standing for the app's Helvetica names, on screen and in the page the saved file is opened in. A class diagram's
font was blanked by mermaid's directive sanitizer (a hyphen in "sans-serif"), so its labels were measured in one font
and shown in another: cut short on screen ("+float thrus") and unlike its file, only on Windows and Linux.

Run:  python -m pytest -q tests/e2e/test_figure_export_fonts_e2e.py
"""
from __future__ import annotations

import json

import pytest

pytest.importorskip("playwright.sync_api")
from playwright.sync_api import sync_playwright  # noqa: E402

from rb_testserver import run_server  # noqa: E402
from test_figure_export_e2e import _same_drawing, _wait  # noqa: E402
from test_figure_layout_e2e import _font_face  # noqa: E402


@pytest.fixture(scope="module")
def srv(tmp_path_factory):
    vault = tmp_path_factory.mktemp("figexportfonts") / "vault"
    with run_server(vault, env={"RB_WATCH": "0", "RB_CITES_ON_IMPORT": "0"}) as s:
        yield s


# Arial (what Windows draws) and Verdana (wider than Linux's DejaVu Sans) standing for the app's Helvetica names, on
# screen and in the page the saved file is opened in: a class diagram measured in one font and shown in another came
# out cut short on screen ("+float thrus") and unlike its file, only on Windows and Linux
@pytest.mark.parametrize("font", ["Arial", "Verdana"])
@pytest.mark.parametrize("engine", ["chromium", "webkit"])
def test_saved_drawings_match_the_screen_in_other_fonts(srv, engine, font):
    pytest.importorskip("PIL")
    css = _font_face(font)
    with sync_playwright() as pw:
        try:
            b = getattr(pw, engine).launch()
        except Exception as e:  # noqa: BLE001
            pytest.skip(f"no {engine} for Playwright: {str(e).splitlines()[0]}")
        ctx = b.new_context(viewport={"width": 1400, "height": 1000}, service_workers="block", bypass_csp=True)
        ctx.route("**/api/blocks/repair", lambda r: r.fulfill(json={"src": ""}))
        ctx.route("**/api/blocks/polish", lambda r: r.fulfill(status=409, json={"detail": "off"}))
        ctx.add_init_script("(() => { const add = () => { const st = document.createElement('style');"
                            f" st.textContent = {json.dumps(css)}; document.head.append(st); }};"
                            " if (document.head) add(); else document.addEventListener('DOMContentLoaded', add); })()")
        p = ctx.new_page()
        p.goto(srv.base + "/")
        _wait(p, "window.__rb && window.__rb.S && window.RBBlocks && window.RBBlocks.get('chart') && window.RBFigExport")
        p.evaluate("() => Promise.allSettled([400, 700].map((w) => document.fonts.load(`${w} 13px 'Helvetica Neue'`))).then(() => true)")
        p.locator("#btn-chat").click()
        p.evaluate("""() => { window.__saved = []; window.RBBlocks.saveFile = async (name, mime, data) => {
          let v = data; if (data instanceof Blob) v = await new Promise((r) => { const fr = new FileReader(); fr.onload = () => r(fr.result); fr.readAsDataURL(data); });
          window.__saved.push({ name, mime, data: v }); }; }""")
        blank = ctx.new_page()
        blank.goto("about:blank")
        far = _same_drawing(p, blank, css)
        b.close()
    assert not far, json.dumps(far, indent=1)
