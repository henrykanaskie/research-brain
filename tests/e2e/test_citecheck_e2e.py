"""Citations the app could not confirm, as the page shows them (static/citecheck.js, static/novelty.js; the checks
are app/citecheck.py). In the chat: an answer citing the page a retrieved passage is on shows no mark; one citing
a page nothing supports shows "page unverified"; one citing the wrong page of a passage the AI did read is moved
to that page; a quotation that is not in the paper shows "quote unverified". The marks stay when the conversation
is opened again, and the PDF viewer's Ask panel shows them too. In a deep research report: a handle that is no
paper shows "unknown paper", a claim whose number is not in the cited note shows "unverified".

The fake AI answers with the Markdown the question carries (FAKE-ANSWER, app/claude_cli.py _fake).

Run:  python -m pytest -q tests/e2e/test_citecheck_e2e.py   (RB_E2E_SHOTS=<dir> saves screenshots)
"""
from __future__ import annotations

import base64
import json
import os
import urllib.request

import pytest

pytest.importorskip("playwright.sync_api")
pytest.importorskip("reportlab")
from playwright.sync_api import expect  # noqa: E402

from test_passages_citations import make_long_pdf  # noqa: E402

SHOTS = os.environ.get("RB_E2E_SHOTS")
Q = "What resonance frequency did they measure with the quokka effect from cathode coupling? "


def _ask(md: str) -> str:
    return Q + "FAKE-ANSWER:" + base64.urlsafe_b64encode(md.encode()).decode()


@pytest.fixture(scope="module")
def paper(server):
    b = "rbcitechecktest"
    body = (f"--{b}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"hall.pdf\"\r\n"
            "Content-Type: application/pdf\r\n\r\n").encode() + make_long_pdf() + f"\r\n--{b}--\r\n".encode()
    req = urllib.request.Request(server["base"] + "/api/import/pdf", method="POST", data=body,
                                 headers={"Content-Type": f"multipart/form-data; boundary={b}"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.load(r)


def _open_chat(ctx, server):
    page = ctx.new_page()
    page.errors = []
    page.on("pageerror", lambda e: page.errors.append(str(e)))
    page.goto(server["base"] + "/")
    page.wait_for_function("window.__rb && window.__rb.S && window.RBCiteCheck")
    page.evaluate("localStorage.setItem('rb.chatMode', JSON.stringify('quick'))")
    page.locator("#btn-chat").click()
    return page


def _send(page, md):
    page.locator("#chat-input").fill(_ask(md))
    page.locator("#btn-chat-send").click()
    msg = page.locator("#chat-log .msg.assistant").last
    expect(msg.locator(".msg-body.md:not(.chat-live) .cite").first).to_be_visible(timeout=20000)
    return msg


def test_a_wrong_page_shows_unverified_and_a_right_one_does_not(ctx, server, paper):
    pid = paper["id"]
    page = _open_chat(ctx, server)
    wrong = (f"They measured a peculiar quokka resonance at 23.7 kHz caused by cathode coupling [[{pid}]] p. 9. "
             f"The thruster also flew to Jupiter on krypton in 1962 with a specific impulse of 9000 seconds [[{pid}]] p. 40.\n\n"
             f"The same quokka resonance at 23.7 kHz from cathode coupling is in the zirconium channel [[{pid}]] p. 3. "
             f'The paper states "the quokka resonance vanished entirely under argon" [[{pid}]] p. 9.')
    msg = _send(page, wrong)
    cites = msg.locator(".msg-body .cite")
    expect(cites).to_have_count(4)
    # 1: the page that was read: no mark
    after = "(el) => el.dataset.ccNote || ''"
    line = "(el) => getComputedStyle(el).textDecorationLine + ' ' + getComputedStyle(el).textDecorationStyle"
    assert cites.nth(0).evaluate(after) == "" and "dotted" not in cites.nth(0).evaluate(line)
    # 2: a page nothing supports: a dotted line under the citation, which says why when pointed at or read aloud.
    # Nothing stands beside it (it was an ochre dot the owner did not want), and the answer copies as written
    assert cites.nth(1).evaluate(after) == "page unverified"
    assert cites.nth(1).evaluate(line) == "underline dotted"
    assert "Page 40 could not be confirmed" in cites.nth(1).get_attribute("title")
    assert "Page 40 could not be confirmed" in cites.nth(1).get_attribute("aria-description")
    expect(msg.locator(".msg-body [data-cc-note]")).to_have_count(2)
    expect(msg.locator(".cite-flag")).to_have_count(0)
    assert cites.nth(1).evaluate("(el) => el.nextElementSibling === null || !el.nextElementSibling.matches('[role=note]')")
    assert "unverified" not in msg.locator(".msg-body").inner_text()
    # 3: the wrong page of a passage the AI did read: moved to that page, and the link opens it
    expect(cites.nth(2)).to_have_class(__import__("re").compile(r"\bcite-snapped\b"))
    expect(cites.nth(2).locator(".cite-page")).to_have_text("p. 9")
    assert "The answer said p. 3" in cites.nth(2).locator(".cite-page").get_attribute("title")
    assert f"/viewer/{pid}#page=9" in cites.nth(2).get_attribute("href")
    # 4: a quotation that is not in the paper
    assert cites.nth(2).evaluate(after) == "" and cites.nth(3).evaluate(after) == "quote unverified"
    expect(msg.locator(".quote-unverified")).to_have_text("the quokka resonance vanished entirely under argon")
    # the underlined words show a question mark when pointed at, so a click answers: why, and the paper
    quote = msg.locator(".quote-unverified")
    quote.click()
    why = page.locator(".cc-pop")
    expect(why).to_be_visible()
    expect(why.locator("p")).to_contain_text("not found word for word in the cited paper")
    box, qbox, view = why.bounding_box(), quote.bounding_box(), page.viewport_size
    assert box["x"] >= 0 and box["x"] + box["width"] <= view["width"] and box["y"] + box["height"] <= view["height"]
    assert box["y"] >= qbox["y"] + qbox["height"] or box["y"] + box["height"] <= qbox["y"]  # never over the words
    page.keyboard.press("Escape")
    expect(why).to_have_count(0)
    expect(page.locator("#chat-log")).to_be_visible()  # Escape closed the note, not the chat
    quote.focus()
    page.keyboard.press("Enter")
    expect(why).to_be_visible()
    page.locator("#chat-input").click()  # a click elsewhere closes it
    expect(why).to_have_count(0)
    # its button is a click on the citation the words belong to (which opens the paper)
    cites.nth(3).evaluate("(el) => el.addEventListener('click', (e) => { e.preventDefault(); e.stopPropagation(); window.__ccOpened = true; }, { capture: true, once: true })")
    quote.click()
    why.get_by_role("button", name="Open the paper").click()
    expect(why).to_have_count(0)
    assert page.evaluate("window.__ccOpened === true")
    if SHOTS:
        page.set_viewport_size({"width": 1400, "height": 1500})  # the long test question and the answer together
        page.evaluate("document.getElementById('chat-log').scrollTop = 1e6")
        page.wait_for_timeout(800)
        page.screenshot(path=f"{SHOTS}/citecheck-answer.png")

    # an answer citing the page that was read: no mark at all
    right = f"They measured a peculiar quokka resonance at 23.7 kHz caused by cathode coupling [[{pid}]] p. 9."
    msg = _send(page, right)
    expect(msg.locator(".cite")).to_have_count(1)
    expect(msg.locator(".cite .cite-page")).to_have_text("p. 9")
    expect(msg).to_have_attribute("data-cc-seen", "1")
    expect(msg.locator("[data-cc-note]")).to_have_count(0)
    assert page.evaluate("window.__rb.S.chat[window.__rb.S.chat.length - 1].citecheck.cites.length") == 0
    if SHOTS:
        page.evaluate("document.getElementById('chat-log').scrollTop = 1e6")
        page.wait_for_timeout(800)
        page.screenshot(path=f"{SHOTS}/citecheck-both-answers.png")

    # the conversation opened again (kept with the library): the marks are still there
    page.wait_for_timeout(500)
    page.reload()
    page.wait_for_function("window.__rb && window.__rb.S && window.RBCiteCheck")
    page.locator("#btn-chat").click()
    again = page.locator("#chat-log .msg.assistant").nth(0)
    expect(again.locator(".cite[data-cc-note='page unverified']")).to_have_count(1, timeout=15000)
    expect(again.locator(".cite[data-cc-note='quote unverified']")).to_have_count(1)
    expect(again.locator(".cite.cite-snapped .cite-page")).to_have_text("p. 9")
    assert not page.errors, page.errors


def test_the_viewers_ask_panel_marks_them_too(ctx, server, paper):
    pid = paper["id"]
    page = ctx.new_page()
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(f"{server['base']}/viewer/{pid}")
    page.locator("#tabAsk").click()
    md = (f"They measured a peculiar quokka resonance at 23.7 kHz caused by cathode coupling [[{pid}]] p. 9. "
          f"The thruster also flew to Jupiter on krypton in 1962 with a specific impulse of 9000 seconds [[{pid}]] p. 40.")
    page.locator("#askInput").fill(_ask(md))
    page.locator("#askSend").click()
    ans = page.locator("#askLog .am.ai .txt:not(.live)").last
    cites = ans.locator(".cite")
    expect(cites).to_have_count(2, timeout=20000)
    expect(ans.locator("[data-cc-note]")).to_have_count(1)
    expect(cites.nth(1)).to_have_attribute("data-cc-note", "page unverified")
    assert cites.nth(1).evaluate("(el) => getComputedStyle(el).textDecorationStyle") == "dotted"
    assert "Page 40 could not be confirmed" in cites.nth(1).get_attribute("title")
    if SHOTS:
        page.wait_for_timeout(400)
        page.screenshot(path=f"{SHOTS}/citecheck-viewer.png")
    assert not errors, errors


def test_a_deep_research_report_marks_an_unknown_handle_and_an_unsupported_number(ctx, server):
    from research_brain import citecheck
    from test_deep_research_e2e import DONE, PLAN, RUNNING
    report = ("## Overview\nThe breathing mode was measured at 20 kHz [P1]. Others put it at 35 kHz [P1], "
              "and one study disagrees [P99].\n\n## Where to start reading\n- Start with [P3].")
    done = {**DONE, "report": report, "report_check": citecheck.check_report(report, citecheck.paper_texts(DONE["papers"]))}
    assert done["report_check"]["unknown"] == ["P99"] and [c["g"] for c in done["report_check"]["claims"]] == [1]
    page = ctx.new_page()
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    state = {"run": RUNNING}

    def start(route):
        if route.request.method != "POST":
            return route.fallback()
        route.fulfill(status=202, json={"run": RUNNING, "online": True, "ai": True})

    def stop(route):
        state["run"] = done
        route.fulfill(json={"stopping": True})
    page.route("**/api/novelty/plan", lambda r: r.fulfill(json=PLAN))
    page.route("**/api/novelty", start)
    page.route("**/api/novelty/runs/run1/stop", stop)
    page.route("**/api/novelty/runs/run1", lambda r: r.fulfill(json=state["run"]))
    page.goto(server["base"] + "/")
    page.wait_for_function("window.__rb && window.__rb.S && window.__rbNovelty")
    page.evaluate("localStorage.setItem('rb.chatMode', JSON.stringify('quick'))")
    page.locator("#btn-chat").click()
    page.locator("#btn-chat-mode").click()
    page.locator(".cmp-mode-menu button", has_text="Deep research").click()
    page.locator("#chat-input").fill("Breathing mode in Hall thrusters")
    page.keyboard.press("Enter")
    card = page.locator(".nv-card").last
    card.get_by_role("button", name="Start deep research").click()
    card.get_by_role("button", name="Stop and write up").click()
    rep = card.locator(".nv-report")
    expect(rep).to_contain_text("The breathing mode was measured at 20 kHz", timeout=8000)
    # known handles are buttons as before; [P99] stays in the text, marked; nothing is removed
    expect(rep.locator(".nv-cite")).to_have_text(["1", "1", "3"])
    expect(rep.locator(".nv-cite-unknown")).to_have_text("[P99]")
    flags = rep.locator(".nv-flag")
    expect(flags).to_have_count(2)
    expect(flags.nth(0)).to_have_attribute("data-flag", "unverified")
    assert "the number 35" in flags.nth(0).get_attribute("title") and "P1" in flags.nth(0).get_attribute("title")
    expect(flags.nth(1)).to_have_attribute("data-flag", "unknown paper")
    expect(flags.nth(1)).to_be_visible()
    expect(rep).to_contain_text("Others put it at 35 kHz")
    note = card.locator(".nv-checknote")
    expect(note).to_contain_text("1 citation names a paper that is not among the papers found (P99)")
    expect(note).to_contain_text("1 claim has a number or wording that is not in the abstract or note of the paper cited")
    if SHOTS:
        card.scroll_into_view_if_needed()
        page.wait_for_timeout(500)
        page.screenshot(path=f"{SHOTS}/citecheck-report.png")
    # the full report sheet shows the same marks
    card.get_by_role("button", name="Full report").click()
    expect(page.locator(".nv-sheet .nv-report .nv-flag")).to_have_count(2)
    expect(page.locator(".nv-sheet .nv-checknote")).to_be_visible()
    if SHOTS:
        page.wait_for_timeout(500)
        page.screenshot(path=f"{SHOTS}/citecheck-report-sheet.png")
    assert not errors, errors


def test_a_citation_is_a_small_raised_number_at_the_end_of_what_it_cites(ctx, server, paper):
    """The owner: "simple numbers right on the end of the cited statement, that take you to the place of citation
    when clicked. Nothing more than that." No box, no space before it, the same while the answer is written."""
    pid = paper["id"]
    page = _open_chat(ctx, server)
    md = (f"They measured a peculiar quokka resonance at 23.7 kHz caused by cathode coupling [[{pid}]] p. 9. "
          f"It is also in the channel [[{pid}]] p. 9, [[{pid}]] p. 3.")
    msg = _send(page, md)
    cites = msg.locator(".msg-body .cite")
    expect(cites).to_have_count(3)
    look = """(el) => { const s = getComputedStyle(el), b = getComputedStyle(el, '::before'), p = getComputedStyle(el.parentElement);
      return { shown: b.content, border: s.borderTopWidth, pad: s.paddingLeft, margin: s.marginLeft, bg: s.backgroundColor,
               align: s.verticalAlign, weight: s.fontWeight === p.fontWeight, small: parseFloat(s.fontSize) < 0.75 * parseFloat(p.fontSize),
               before: getComputedStyle(el.previousSibling).display }; }"""
    first = cites.nth(0).evaluate(look)
    assert first == {"shown": '"1"', "border": "0px", "pad": "0px", "margin": "0px", "bg": "rgba(0, 0, 0, 0)",
                     "align": "super", "weight": True, "small": True, "before": "none"}, first
    # two in a row are told apart by a comma, never read as one number
    assert [cites.nth(i).evaluate(look)["shown"] for i in (1, 2)] == ['"1"', '",1"']
    # the space the answer wrote before it is not shown, and is still in the text (read aloud, found, kept on Stop)
    para = msg.locator(".msg-body p").first
    assert "coupling. It" in para.evaluate("(el) => el.innerText") and "coupling " in para.evaluate("(el) => el.textContent")
    # a line with a citation in it is no taller than one without
    tall = msg.locator(".msg-body p").first.evaluate(
        "(p) => { const c = p.querySelector('.cite').getBoundingClientRect();"
        " return c.height <= parseFloat(getComputedStyle(p).lineHeight); }")
    assert tall
    # clicking it opens the cited page
    assert f"/viewer/{pid}#page=9" in cites.nth(0).get_attribute("href")
    # while the answer is being written it is the same number, not a box that turns into one
    live = page.evaluate("""(md) => { const b = document.querySelector('#chat-log .msg.assistant:last-of-type .msg-body');
      window.__rb.paintLiveMD(b, md); const c = b.querySelector('.cite');
      return [c.dataset.fn, getComputedStyle(c).borderTopWidth, getComputedStyle(c, '::before').content]; }""", md)
    assert live == ["1", "0px", '"1"'], live
    assert msg.locator(".msg-body .cite").nth(2).evaluate("(el) => getComputedStyle(el, '::before').content") == '",1"'
    # a range of pages is one citation, to its first page: the owner saw "-20" and "-6" left after the number
    msg = _send(page, f"The resonance is described [[{pid}]] pp. 9-20. And again [[{pid}]] (p. 3–6).")
    assert msg.locator(".msg-body").inner_text().strip() == "The resonance is described. And again."
    assert f"/viewer/{pid}#page=9" in msg.locator(".msg-body .cite").first.get_attribute("href")
    # brackets around a citation and its further pages are not shown: the owner saw "(5, p. 7)."
    msg = _send(page, f"It is a quokka resonance ([[{pid}]] p. 9, p. 7). Seen twice ([[{pid}]] p. 3, Fig. 2; [[{pid}]]). "
                      f"And once more [[{pid}]] pp. 3, 7 and 9. Not a citation's (own brackets), and [[{pid}]], 2019.")
    assert msg.locator(".msg-body").inner_text().strip() == (
        "It is a quokka resonance. Seen twice. And once more. Not a citation's (own brackets), and, 2019.")
    assert "([" not in msg.locator(".msg-body").evaluate("(el) => el.textContent") and \
        "p. 7)" in msg.locator(".msg-body").evaluate("(el) => el.textContent")
    shown = msg.locator(".msg-body .cite").evaluate_all("(els) => els.map((el) => getComputedStyle(el, '::before').content)")
    assert shown == ['"1"', '"1"', '",1"', '"1"', '"1"'], shown
    assert f"/viewer/{pid}#page=9" in msg.locator(".msg-body .cite").first.get_attribute("href")
    if SHOTS:
        page.screenshot(path=f"{SHOTS}/cite-number.png")
    assert not page.errors, page.errors


@pytest.mark.parametrize("where", ["bottom", "top"])
def test_why_a_quote_is_unverified_never_covers_the_question_box(ctx, server, paper, where):
    """The note opened wherever the window had room under the words. With the words near the bottom of the log that
    was over the question box, which then could not be clicked."""
    pid = paper["id"]
    page = _open_chat(ctx, server)
    filler = "\n\n".join(f"Paragraph {i}: the ions leave the channel." for i in range(30))
    msg = _send(page, f'{filler}\n\nThe paper states "the quokka resonance vanished entirely under argon" [[{pid}]] p. 9.\n\n{filler}')
    quote = msg.locator(".quote-unverified")
    expect(quote).to_be_attached()
    # the words at the very bottom (or top) of what the log shows, where scrolling can leave them
    quote.evaluate("""(q, where) => { const l = document.querySelector('#chat-log');
      l.dispatchEvent(new WheelEvent('wheel', { deltaY: -1 }));
      const a = l.getBoundingClientRect(), b = q.getBoundingClientRect();
      l.scrollTop += where === 'bottom' ? b.bottom - a.bottom + 4 : b.top - a.top - 4; }""", where)
    page.wait_for_timeout(300)
    quote.click()
    why = page.locator(".cc-pop")
    expect(why).to_be_visible()
    box, qbox, form, log = (x.bounding_box() for x in (why, quote, page.locator("#chat-input"), page.locator("#chat-log")))
    assert box["y"] >= log["y"] and box["y"] + box["height"] <= form["y"], (box, form)
    assert box["y"] >= qbox["y"] + qbox["height"] or box["y"] + box["height"] <= qbox["y"], (box, qbox)
    page.locator("#chat-input").click(timeout=5000)
    expect(why).to_have_count(0)
