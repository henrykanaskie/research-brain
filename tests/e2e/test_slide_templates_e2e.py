"""Your PowerPoint template from Settings > Creations > Slide template (static/slides.js templatesSection): add a
.potx, see each look's title slide, make it the default, rename, remove; then a deck (Make > Slides) is drawn and
downloaded in the template's look whatever the Style preset."""
from __future__ import annotations

import io
import sys
from pathlib import Path

import pytest

pytest.importorskip("playwright.sync_api")
pytest.importorskip("pptx")
from playwright.sync_api import expect  # noqa: E402
from pptx import Presentation  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from test_slide_templates import _as_potx  # noqa: E402
from test_slides import _template  # noqa: E402
from test_slides_e2e import ANSWER, _open as _open_deck  # noqa: E402

DARK_BLUE = "rgb(18, 43, 74)"  # the test template's title slide


@pytest.fixture(scope="module", params=["chromium", "webkit"])
def browser(request):
    from playwright.sync_api import sync_playwright
    with sync_playwright() as pw:
        try:
            b = getattr(pw, request.param).launch()
        except Exception as e:  # noqa: BLE001
            pytest.skip(f"no {request.param} for Playwright: {str(e).splitlines()[0]}")
        yield b
        b.close()


def _settings(ctx, server):
    page = ctx.new_page()
    page.goto(server["base"] + "/")
    page.wait_for_function("window.__rb && window.__rb.S && window.RBSlides && window.__rbSettings")
    page.evaluate("window.__rbSettings.open('creations')")
    sec = page.locator("#ls-slide-template")
    expect(sec).to_be_visible()
    return page, sec


def _clean(page, server):
    """Nothing left behind for the next test: no templates, the built-in default."""
    d = page.request.get(server["base"] + "/api/slides/templates").json()
    for t in d["templates"]:
        page.request.delete(server["base"] + f"/api/slides/templates/{t['id']}")


def test_add_a_potx_in_settings_rename_it_and_remove_it(ctx, server, tmp_path):
    page, sec = _settings(ctx, server)
    try:
        # only the built-in look at first, with its title slide drawn
        rows = sec.locator(".sl-tpl")
        expect(rows).to_have_count(1)
        expect(rows.first.locator(".sl-tpl-pick")).to_have_attribute("aria-checked", "true")
        expect(rows.first.locator(".sl-tpl-pv .sl-slide, .sl-tpl-pv svg").first).to_be_visible()
        potx = tmp_path / "Group look.potx"
        potx.write_bytes(_as_potx(_template()))
        sec.locator('input[type="file"]').set_input_files(str(potx))
        expect(rows).to_have_count(2)
        mine = sec.locator('.sl-tpl[data-id]:not([data-id=""])')
        expect(mine.locator("b")).to_have_text("Group look")
        expect(mine.locator(".sl-tpl-pick")).to_have_attribute("aria-checked", "true")  # added to be used
        expect(mine.locator(".sl-tpl-pv").locator(".sl-bg, .sl-slide").first).to_be_visible()
        # the preview is in the template's look (its dark blue title slide)
        expect(mine.locator(".sl-tpl-pv .sl-bg").first).to_have_css("background-color", DARK_BLUE)
        # rename
        mine.get_by_role("button", name="Rename Group look").click()
        inp = mine.locator("input[type=text]")
        inp.fill("Lab meeting")
        inp.press("Enter")
        expect(sec.locator('.sl-tpl[data-id]:not([data-id=""]) b')).to_have_text("Lab meeting")
        assert page.request.get(server["base"] + "/api/slides/templates").json()["templates"][0]["name"] == "Lab meeting"
        # back to the built-in, then remove the template (asks first)
        rows.first.locator(".sl-tpl-pick").click()
        expect(rows.first.locator(".sl-tpl-pick")).to_have_attribute("aria-checked", "true")
        assert page.request.get(server["base"] + "/api/slides/templates").json()["default"] == ""
        sec.get_by_role("button", name="Remove Lab meeting").click()
        # the app's own question, waited for: looked for once, right after the click, it was sometimes not there
        # yet, so Remove was never pressed and the template stayed (2 rows; the v2.11.19 release run, WebKit)
        dlg = page.locator(".rb-confirm, [role=alertdialog], [role=dialog]").filter(has_text="Remove the template").last
        expect(dlg).to_be_visible()
        dlg.get_by_role("button", name="Remove").click()
        expect(rows).to_have_count(1)
        assert page.request.get(server["base"] + "/api/slides/templates").json()["templates"] == []
    finally:
        _clean(page, server)
        page.close()


def test_what_a_template_only_links_to_is_said_where_it_is_added_and_used(ctx, server, tmp_path):
    from test_slides_links import _template as linking
    page, sec = _settings(ctx, server)
    said = "The template links to 5 pictures outside its own file. They are left out of your decks"
    try:
        f = tmp_path / "House.pptx"
        f.write_bytes(linking({"picture"}))
        sec.locator('input[type="file"]').set_input_files(str(f))
        expect(page.get_by_text(said).first).to_be_visible()
        page.close()
        page = _open_deck(ctx, server, ANSWER)
        box = page.locator("#chat-log .msg.assistant .md-visual-slides")
        expect(box.locator(".sl-th")).to_have_count(4)
        expect(box).to_contain_text(said)
        with page.expect_download():
            box.get_by_role("button", name="Download .pptx").click()
        expect(box.get_by_text("Downloaded")).to_contain_text(said)
    finally:
        _clean(page, server)
        page.close()


@pytest.mark.parametrize("look", ["paper", "expressive"])
def test_a_deck_uses_the_default_template_whatever_the_style(ctx, server, tmp_path, look):
    page, sec = _settings(ctx, server)
    try:
        page.evaluate("(l) => window.RBLooks.setDefault(l)", look)
        potx = tmp_path / "Lab.potx"
        potx.write_bytes(_as_potx(_template()))
        sec.locator('input[type="file"]').set_input_files(str(potx))
        expect(sec.locator('.sl-tpl[data-id]:not([data-id=""]) .sl-tpl-pick')).to_have_attribute("aria-checked", "true")
        page.close()
        deck = _open_deck(ctx, server, ANSWER)
        box = deck.locator("#chat-log .msg.assistant .md-visual-slides")
        thumbs = box.locator(".sl-th")
        expect(thumbs).to_have_count(4)
        expect(thumbs.nth(0).locator(".sl-bg")).to_have_css("background-color", DARK_BLUE)
        with deck.expect_download() as dl:
            box.get_by_role("button", name="Download .pptx").click()
        prs = Presentation(io.BytesIO(Path(dl.value.path()).read_bytes()))
        assert str(prs.slide_layouts[0].background.fill.fore_color.rgb) == "122B4A"
        assert len(prs.slides) == 4
        page = deck
    finally:
        _clean(page, server)
        page.evaluate("window.RBLooks.setDefault('presentation')")
        page.close()
