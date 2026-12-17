"""Mimic an old slide deck from the chat (static/mimic.js, app/slides_mimic.py), in Chromium and WebKit: drop a
.pptx on the question box (or pick it with the paperclip), the "Mimic: name" chip and what it opens, Make switching
to Slides, `mimic` in the request, and the deck a stand-in AI writes drawn in the old deck's look: its pasted logo
on every slide, its table style, a gantt chart and a coloured priority column. And "Mimic an old deck" in a deck's
Look gallery. The old deck is built in code with a marker word in every text (tests/slides_mimic_fixture.py)."""
from __future__ import annotations

import base64
import json
import os
import sys
from pathlib import Path

import pytest

pytest.importorskip("playwright.sync_api")
pytest.importorskip("pptx")
from playwright.sync_api import expect  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import slides_mimic_fixture as F  # noqa: E402
from test_make_picker_e2e import SPY, _ensure_note  # noqa: E402

NAME = f"{F.FILE_CANARY} status"
HEAD = "rgb(31, 56, 100)"     # the old deck's table header
HIGH = "rgb(198, 40, 40)"     # a High priority cell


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


def _open(ctx, server):
    page = ctx.new_page()
    page.add_init_script(SPY)
    page.goto(server["base"] + "/")
    page.wait_for_function("window.__rb && window.__rb.S && window.__rbMake && window.__rbMimic && window.RBBlocks && window.RBBlocks.get('slides')")
    page.evaluate("document.querySelector('#btn-chat').click()")
    expect(page.locator("#chat-input")).to_be_visible()
    if not page.evaluate("window.__rb.S.claudeOK"):
        page.evaluate("window.__rb.S.claudeOK = true")
    return page


def _clean(page, server):
    d = page.request.get(server["base"] + "/api/slides/templates").json()
    for t in d["templates"]:
        page.request.delete(server["base"] + f"/api/slides/templates/{t['id']}")


def _drop(page, raw: bytes, name: str):
    """The file dropped on the question box, as from the Finder."""
    page.evaluate("""([b64, name]) => {
      const bin = atob(b64), bytes = new Uint8Array(bin.length);
      for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
      const dt = new DataTransfer();
      dt.items.add(new File([bytes], name, { type: 'application/vnd.openxmlformats-officedocument.presentationml.presentation' }));
      const form = document.querySelector('#chat-form');
      for (const type of ['dragenter', 'dragover', 'drop'])
        form.dispatchEvent(new DragEvent(type, { bubbles: true, cancelable: true, dataTransfer: dt }));
    }""", [base64.b64encode(raw).decode(), name])


def _colours(thumb):
    return thumb.evaluate("""(t) => [...new Set([...t.querySelectorAll('*')].map((n) => getComputedStyle(n).backgroundColor))]""")


def test_drop_a_deck_ask_and_the_new_slides_are_in_its_look(ctx, server, tmp_path):
    page = _open(ctx, server)
    _clean(page, server)
    _ensure_note(page, server)
    chip = page.locator(".cmp-mimic")
    expect(chip).to_be_hidden()
    _drop(page, F.build(), f"{NAME}.pptx")
    name = chip.locator(".cmp-mimic-name")
    expect(name).to_have_text(f"Mimic: {NAME}")
    expect(page.locator(".cmp-images .cmp-img")).to_have_count(0)  # a deck, not a picture
    assert page.evaluate("window.__rbMake.get()") == "slides"       # giving a deck counts as picking Slides
    lib = page.request.get(server["base"] + "/api/slides/templates").json()
    assert [t["name"] for t in lib["templates"]] == [NAME] and lib["default"] == ""  # with your templates, not the default
    tid = lib["templates"][0]["id"]
    # what the chip opens: what was read, and the one choice, off
    name.click()
    menu = chip.locator(".cmp-mimic-menu")
    expect(menu).to_be_visible()
    expect(menu).to_contain_text("10 slides")
    expect(menu).to_contain_text("1 gantt chart, 1 priority table")
    expect(menu).to_contain_text("its table style and its logo")
    assert F.CANARY not in menu.inner_text() and "topic" not in menu.inner_text().lower()
    share = menu.locator("input[type=checkbox]")
    expect(share).not_to_be_checked()
    if os.environ.get("RB_MIMIC_SHOTS"):  # a picture to look at (the run's render)
        page.locator("#chat-form").screenshot(path=str(Path(os.environ["RB_MIMIC_SHOTS"]) / f"mimic-chip-{page.context.browser.browser_type.name}.png"))
    menu.locator("label").click()
    expect(share).to_be_checked()
    page.wait_for_function("window.__rbMimic.get().share === true")
    assert page.request.get(server["base"] + f"/api/slides/templates/{tid}/profile").json()["share"] is True
    menu.locator("label").click()
    page.wait_for_function("window.__rbMimic.get().share === false")
    page.keyboard.press("Escape")
    expect(menu).to_be_hidden()
    # ask: the request carries the deck, and the stand-in AI's outline is drawn in the old look
    answer = "Here it is.\n\n```slides\n" + json.dumps(F.NEW) + "\n```\n"
    ta = page.locator("#chat-input")
    ta.fill("A status update from our work here FAKE-ANSWER:" + base64.urlsafe_b64encode(answer.encode()).decode())
    ta.press("Enter")
    page.wait_for_function("window.__sent.length > 0")
    page.wait_for_function("!window.__rb.S.chatBusy", timeout=30000)
    sent = page.evaluate("window.__sent[window.__sent.length - 1]")
    assert sent["body"]["mimic"] == tid and sent["body"]["make"] == "slides"
    expect(chip).to_be_hidden()  # it went with the question
    box = page.locator("#chat-log .msg.assistant").last.locator(".md-visual-slides")  # (an earlier test's conversation may be above it)
    thumbs = box.locator(".sl-th")
    # (the deck drawn while the answer was still being written gives way to the finished one)
    page.wait_for_function("""() => { const last = [...document.querySelectorAll('#chat-log .msg.assistant')].pop();
      const n = last ? last.querySelectorAll('.md-visual-slides .sl-n') : [];
      return n.length === 1 && n[0].textContent === '9 slides'; }""")  # the 7 written, and the outline and closing slide the old deck has
    expect(thumbs.nth(1)).to_contain_text("Outline")
    expect(thumbs.nth(4)).to_contain_text("Cathode tests")
    # the pasted logo on every slide (a picture read back from the file), the old table style, the priority colours
    page.wait_for_function("""() => { const last = [...document.querySelectorAll('#chat-log .msg.assistant')].pop();
      const t = [...last.querySelectorAll('.md-visual-slides .sl-th')];
      return t.length >= 6 && t.every((x) => x.querySelector('img')); }""")
    page.wait_for_function("""([head, high]) => { const last = [...document.querySelectorAll('#chat-log .msg.assistant')].pop();
      const t = last.querySelectorAll('.md-visual-slides .sl-th')[5];
      const c = new Set([...t.querySelectorAll('*')].map((n) => getComputedStyle(n).backgroundColor));
      return c.has(head) && c.has(high); }""", arg=[HEAD, HIGH])
    assert "rgb(46, 125, 50)" in _colours(thumbs.nth(5))  # Low
    kept = page.evaluate("window.__rb.S.chat[window.__rb.S.chat.length - 1].content")
    block = json.loads(kept.split("```slides\n", 1)[1].split("\n```", 1)[0])
    assert block["template"] == tid and block["mimic"] == tid
    assert F.CANARY not in page.locator("#chat-log").inner_text()
    assert page.locator("#chat-log .msg.assistant").last.locator(".md-visual-slides").count() == 1
    out = os.environ.get("RB_MIMIC_SHOTS")
    if out:  # a picture to look at (the run's render)
        box.scroll_into_view_if_needed()
        box.screenshot(path=str(Path(out) / f"mimic-chat-{page.context.browser.browser_type.name}.png"))
    _clean(page, server)


def test_pick_with_the_paperclip_and_take_it_off_again(ctx, server):
    page = _open(ctx, server)
    _clean(page, server)
    _ensure_note(page, server)
    page.locator("#chat-image-file").set_input_files({"name": "Old review.pptx", "mimeType": "application/octet-stream", "buffer": F.build()})
    chip = page.locator(".cmp-mimic")
    expect(chip.locator(".cmp-mimic-name")).to_have_text("Mimic: Old review")
    chip.locator(".cmp-mimic-x").click()
    expect(chip).to_be_hidden()
    assert page.evaluate("window.__rbMimic.get()") is None
    # it stays with your templates; a question now mimics nothing
    assert len(page.request.get(server["base"] + "/api/slides/templates").json()["templates"]) == 1
    page.evaluate("window.__rbMake.set('')")
    ta = page.locator("#chat-input")
    ta.fill("what is a breathing mode?")
    ta.press("Enter")
    page.wait_for_function("window.__sent.length > 0")
    page.wait_for_function("!window.__rb.S.chatBusy", timeout=30000)
    assert "mimic" not in page.evaluate("window.__sent[window.__sent.length - 1]")["body"]
    # by its name, in words: the deck already with your templates is mimicked with no chip
    answer = "Here it is.\n\n```slides\n" + json.dumps(F.NEW) + "\n```\n"
    ta.fill("Mimic my Old review deck for this month's update FAKE-ANSWER:" + base64.urlsafe_b64encode(answer.encode()).decode())
    ta.press("Enter")
    page.wait_for_function("window.__sent.length > 1")
    page.wait_for_function("!window.__rb.S.chatBusy", timeout=30000)
    page.wait_for_function("""() => { const last = [...document.querySelectorAll('#chat-log .msg.assistant')].pop();
      const n = last ? last.querySelectorAll('.md-visual-slides .sl-n') : [];
      return n.length === 1 && n[0].textContent === '9 slides'; }""")
    kept = page.evaluate("window.__rb.S.chat[window.__rb.S.chat.length - 1].content")
    assert '"mimic": "old-review"' in kept and '"template": "old-review"' in kept
    page.wait_for_function("""() => { const last = [...document.querySelectorAll('#chat-log .msg.assistant')].pop();
      const t = [...last.querySelectorAll('.md-visual-slides .sl-th')];
      return t.length >= 6 && t.every((x) => x.querySelector('img')); }""")
    # a file that is no deck is refused in plain words, and no chip stays
    page.locator("#chat-image-file").set_input_files({"name": "broken.pptx", "mimeType": "application/octet-stream", "buffer": b"not a deck"})
    expect(page.locator(".toast, .toasts, #toasts").filter(has_text="PowerPoint").first).to_be_visible()
    expect(chip).to_be_hidden()
    _clean(page, server)


def test_mimic_an_old_deck_from_a_decks_look_gallery(ctx, server):
    page = _open(ctx, server)
    _clean(page, server)
    answer = "```slides\n" + json.dumps(F.NEW) + "\n```\n"
    page.evaluate("""(a) => { const rb = window.__rb;
      rb.S.chat = [{ role: 'user', content: 'Slides please' }, { role: 'assistant', content: a, sources: [], passages: [] }];
      rb.renderChat(); }""", answer)
    box = page.locator("#chat-log .msg.assistant").last.locator(".md-visual-slides")  # (an earlier test's conversation may be above it)
    expect(box.locator(".sl-th").first).to_be_visible()
    box.locator(".sl-look").click()
    card = box.locator(".sl-gal .sl-gc", has_text="Mimic an old deck")
    expect(card).to_be_visible()
    with page.expect_file_chooser() as fc:
        card.click()
    fc.value.set_files({"name": f"{NAME}.pptx", "mimeType": "application/octet-stream", "buffer": F.build()})
    page.wait_for_function("""() => { const m = window.__rb.S.chat[1].content.match(/"mimic": "([^"]+)"/); return !!m; }""")
    kept = page.evaluate("window.__rb.S.chat[1].content")
    block = json.loads(kept.split("```slides\n", 1)[1].split("\n```", 1)[0])
    assert block["mimic"] == block["template"] and block["mimic"]
    lib = page.request.get(server["base"] + "/api/slides/templates").json()
    assert lib["default"] == "" and [t["id"] for t in lib["templates"]] == [block["mimic"]]
    thumbs = box.locator(".sl-th")
    # (the deck drawn while the answer was still being written gives way to the finished one)
    page.wait_for_function("""() => { const last = [...document.querySelectorAll('#chat-log .msg.assistant')].pop();
      const n = last ? last.querySelectorAll('.md-visual-slides .sl-n') : [];
      return n.length === 1 && n[0].textContent === '9 slides'; }""")
    expect(thumbs.nth(5)).to_be_visible()
    page.wait_for_function("""() => { const last = [...document.querySelectorAll('#chat-log .msg.assistant')].pop();
      return [...last.querySelectorAll('.md-visual-slides .sl-th')].every((x) => x.querySelector('img')); }""")
    _clean(page, server)


CLOUD = """([b64]) => {
  window.__asked = [];
  window.__rbLive.cloudFetch = async (url, onSignin, kind) => {
    window.__asked.push([url, kind]);
    onSignin();
    const bin = atob(b64), bytes = new Uint8Array(bin.length);
    for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
    const fd = new FormData();
    fd.append('file', new File([bytes], 'Old review.pptx'), 'Old review.pptx');
    const r = await fetch('/api/slides/templates?mimic=1', { method: 'POST', body: fd });
    return r.json();
  };
}"""
DECK_LINK = ("https://contoso-my.sharepoint.com/:p:/r/personal/ann_contoso_edu/_layouts/15/Doc.aspx"
             "?sourcedoc=%7B0A1B2C3D-0000-1111-2222-333344445555%7D&file=Old%20review.pptx&action=edit")
PASTE = """(text) => { const dt = new DataTransfer(); dt.setData('text/plain', text);
  const ta = document.querySelector('#chat-input'); ta.focus();
  return ta.dispatchEvent(new ClipboardEvent('paste', { bubbles: true, cancelable: true, clipboardData: dt })); }"""


def test_a_deck_in_onedrive_is_given_by_its_link_pasted_or_dropped(ctx, server):
    """The owner, 2026-12-17: "i should also be able to input a .pptx from a cloud location like onedrive". A file
    in OneDrive on the web can only be handed over as its link: pasted into the question box, or dropped on it, the
    link of a PowerPoint file is the deck to mimic. research brain's own window downloads it with your OneDrive
    sign-in (app/cloudfetch.py, tests/test_cloudfetch.py; stood in for here) and it is as if the file was dropped.
    Any other pasted text is text; in a browser, which can't download it, it says what to do instead."""
    page = _open(ctx, server)
    _clean(page, server)
    chip = page.locator(".cmp-mimic")
    assert page.evaluate("""() => { const M = window.__rbMimic; return [
      M.isDeckLink('https://contoso-my.sharepoint.com/personal/a/Documents/Decks/Old%20review.pptx?web=1'),
      M.isDeckLink('https://contoso-my.sharepoint.com/:p:/g/personal/a/EabcDEF?e=x1'),
      M.isDeckLink('https://contoso-my.sharepoint.com/personal/a/_layouts/15/onedrive.aspx?id=%2Fpersonal%2Fa%2FDocuments%2Fold.potx'),
      M.isDeckLink('https://contoso-my.sharepoint.com/:b:/g/personal/a/EabcDEF?e=x1'),
      M.isDeckLink('https://contoso-my.sharepoint.com/personal/a/Documents/paper.pdf'),
      M.isDeckLink('https://evil.example/x.pptx'), M.isDeckLink('see https://contoso-my.sharepoint.com/a.pptx'), M.isDeckLink('')]; }"""
                         ) == [True, True, True, False, False, False, False, False]

    # a browser has no window of research brain's to download with: it says so, and nothing is pasted as a deck
    assert page.evaluate(PASTE, DECK_LINK) is False       # taken: not pasted as text
    expect(page.locator("#toasts .toast").last).to_contain_text("only in the research brain app")
    expect(chip).to_be_hidden()

    page.evaluate(CLOUD, [base64.b64encode(F.build()).decode()])
    assert page.evaluate(PASTE, "A sentence about https://contoso-my.sharepoint.com/a.pptx and more") is True   # text: left alone
    assert page.evaluate("window.__asked") == []
    page.evaluate(PASTE, DECK_LINK)
    expect(chip.locator(".cmp-mimic-name")).to_have_text("Mimic: Old review", timeout=15000)
    assert page.evaluate("window.__asked") == [[DECK_LINK, "deck"]]
    assert page.evaluate("window.__rbMake.get()") == "slides"
    assert page.locator("#chat-input").input_value() == ""           # the link itself is not in the question
    expect(page.locator("#toasts")).to_contain_text("Sign in to OneDrive in the window that opened")

    # dropped on the question box (a file dragged out of OneDrive on the web arrives as its link)
    chip.locator(".cmp-mimic-x").click()
    expect(chip).to_be_hidden()
    page.evaluate("""(url) => { const dt = new DataTransfer(); dt.setData('text/uri-list', url); dt.setData('text/plain', url);
      const form = document.querySelector('#chat-form');
      for (const type of ['dragenter', 'dragover', 'drop'])
        form.dispatchEvent(new DragEvent(type, { bubbles: true, cancelable: true, dataTransfer: dt })); }""", DECK_LINK)
    expect(chip.locator(".cmp-mimic-name")).to_have_text("Mimic: Old review", timeout=15000)
    assert len(page.evaluate("window.__asked")) == 2
    # and it failing says why, with no chip left
    chip.locator(".cmp-mimic-x").click()
    page.evaluate("() => { window.__rbLive.cloudFetch = async () => { throw new Error('OneDrive says this account can’t open that file. Is it shared with you?'); }; }")
    page.evaluate(PASTE, DECK_LINK)
    expect(page.locator("#toasts")).to_contain_text("Is it shared with you?")
    expect(chip).to_be_hidden()
    _clean(page, server)
