"""Web search in every kind of chat, in Chromium and WebKit: with web search allowed in Settings the globe shows by
the question in the library, a region, a paper and an open question chat (not only General); it is off until you
turn it on, kept per kind of chat, and hidden while Settings have it off; at 320 px it folds behind "+" with
nothing overlapping; a question goes with web=true; the first one asks before your own writing goes along with web
search (Cancel puts the question back and sends nothing, Allow sends it); the answer keeps [[note]] citations and
web links apart. RB_E2E_SHOTS=<folder> saves pictures of the bar and the answer."""
from __future__ import annotations

import base64
import json
import os
import re
import urllib.request
from pathlib import Path

import pytest

pytest.importorskip("playwright.sync_api")
from playwright.sync_api import expect  # noqa: E402

SHOTS = os.environ.get("RB_E2E_SHOTS")


@pytest.fixture(scope="module", params=["chromium", "webkit"])
def browser(request):
    from playwright.sync_api import sync_playwright
    with sync_playwright() as pw:
        try:
            b = getattr(pw, request.param).launch()
        except Exception as e:  # noqa: BLE001
            pytest.skip(f"no {request.param} for Playwright: {str(e).splitlines()[0]}")
        b.engine = request.param
        yield b
        b.close()


def api(server, method, path, body=None):
    req = urllib.request.Request(server["base"] + path, method=method,
                                 data=None if body is None else json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.load(r)


@pytest.fixture(scope="module")
def library(server):
    a = api(server, "POST", "/api/notes", {"type": "paper", "title": "Web scope test: sheath formation at a floating wall",
                                           "abstract": "The Bohm criterion sets the ion speed at the sheath edge."})["id"]
    q = api(server, "POST", "/api/notes", {"type": "question", "title": "Why is the sheath edge sonic?", "body": "Mine."})["id"]
    api(server, "PUT", f"/api/notes/{q}", {"private": False})
    t = api(server, "POST", "/api/topics", {"name": "Web scope sheaths", "members": [a]})["slug"]
    return {"paper": a, "question": q, "topic": t}


@pytest.fixture()
def settings(server):
    api(server, "PUT", "/api/privacy/settings", {"web_search": True, "web_with_attachments": False})
    yield
    api(server, "PUT", "/api/privacy/settings", {"web_search": False, "web_with_attachments": False})


def _open(ctx, server, width=420):
    page = ctx.new_page()
    page.errors = []
    # (an EvalError is Playwright's own wait_for_function string meeting the app's CSP, not the app)
    page.on("pageerror", lambda e: "EvalError" in str(e) or page.errors.append(str(e)))
    page.goto(server["base"] + "/")
    page.wait_for_function("window.__rb && window.__rb.S && window.__rbChatScope")
    page.evaluate("document.querySelector('#btn-chat').click()")
    expect(page.locator("#btn-chat-scope")).to_be_visible()
    page.evaluate(f"document.querySelector('#chat').style.width = '{width}px'")
    # the chat slides in as it opens (panelIn): measured while it still moved, on a busy machine, the bar and what it
    # draws were read at different points of the slide (the send icon "outside the bar")
    page.evaluate("Promise.all(document.querySelector('#chat').getAnimations().map((a) => a.finished)).then(() => 0)")
    _fitted(page)
    return page


def _fitted(page):
    page.wait_for_function("(() => { const b = document.querySelector('#chat-form .cmp-bar');"
                           " return b && b.dataset.fitW === String(b.clientWidth); })()", timeout=10000)
    page.evaluate("new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r)))")


def _scope(page, library, scope):
    if scope == "library":
        page.evaluate("document.querySelector('.chat-modes button[data-mode=library]').click()")
    elif scope == "region":
        page.evaluate(f"window.__rb.chatAboutTopics([{{slug: '{library['topic']}', name: 'Web scope sheaths'}}])")
    elif scope == "general":
        page.evaluate("document.querySelector('.chat-modes button[data-mode=general]').click()")
    else:
        page.evaluate(f"window.__rb.chatAboutPaper('{library[scope]}')")
    _fitted(page)


def _shot(page, browser, name, sel="#chat-form .composer"):
    if SHOTS:
        Path(SHOTS).mkdir(parents=True, exist_ok=True)
        page.locator(sel).last.screenshot(path=f"{SHOTS}/{browser.engine}-{name}.png")


# what the bar draws (icons and text by their own boxes): nothing outside the bar, nothing on anything else
INK = """() => {
  const bar = document.querySelector('#chat-form .cmp-bar'), br = bar.getBoundingClientRect(), out = [], marks = [];
  const shown = (e) => { for (let n = e; n && n !== bar; n = n.parentElement) { const cs = getComputedStyle(n);
    if (cs.display === 'none' || cs.visibility === 'hidden' || n.classList.contains('cmp-pop')) return false; } return true; };
  for (const s of bar.querySelectorAll('svg')) if (shown(s)) { const r = s.getBoundingClientRect(); if (r.width && r.height) marks.push(['svg in ' + (s.closest('button') || {}).id, r]); }
  const walk = document.createTreeWalker(bar, NodeFilter.SHOW_TEXT);
  for (let t = walk.nextNode(); t; t = walk.nextNode()) {
    if (!t.textContent.trim() || !shown(t.parentElement)) continue;
    const rg = document.createRange(); rg.selectNodeContents(t);
    for (const r of rg.getClientRects()) if (r.width && r.height) marks.push(['"' + t.textContent.trim() + '"', r]);
  }
  for (const [n, r] of marks) if (r.left < br.left - 1 || r.right > br.right + 1) out.push('outside the bar: ' + n);
  for (let i = 0; i < marks.length; i++) for (let j = i + 1; j < marks.length; j++) {
    const a = marks[i][1], b = marks[j][1];
    const ox = Math.min(a.right, b.right) - Math.max(a.left, b.left), oy = Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top);
    if (ox > 1 && oy > 1) out.push(marks[i][0] + ' on ' + marks[j][0]);
  }
  return out;
}"""


def test_the_globe_shows_in_every_scope_is_off_at_first_and_is_kept_per_kind_of_chat(ctx, server, browser, library, settings):
    page = _open(ctx, server, 520)
    page.wait_for_function("window.__rb.S.webAllowed === true")
    web = page.locator("#btn-chat-web")
    for scope in ("library", "region", "paper", "question"):
        _scope(page, library, scope)
        expect(web).to_be_visible()
        expect(web).to_have_attribute("aria-pressed", "false")  # off until you turn it on
        expect(web).to_have_attribute("aria-label", "Search the web")
        # the same place in the bar as in General: after the scope and attach, before Make
        assert page.evaluate("""() => { const l = document.querySelector('#chat-form .cmp-left'), k = [...l.children];
          const w = k.indexOf(document.getElementById('btn-chat-web')), m = k.indexOf(l.querySelector('.mk-wrap'));
          return w > 0 && (m < 0 || w === m - 1); }"""), scope
        assert not page.evaluate(INK), (scope, page.evaluate(INK))
    # on in the library and in a paper chat; the region chat stays off; each is as it was left on coming back
    _scope(page, library, "library")
    web.click()
    expect(web).to_have_attribute("aria-pressed", "true")
    expect(web).to_have_attribute("title", re.compile("your library.*private items never go"))
    _shot(page, browser, "bar-library-wide")
    _scope(page, library, "region")
    expect(web).to_have_attribute("aria-pressed", "false")
    _scope(page, library, "paper")
    expect(web).to_have_attribute("aria-pressed", "false")
    web.click()
    expect(web).to_have_attribute("title", re.compile("this paper"))
    _shot(page, browser, "bar-paper-wide")
    _scope(page, library, "general")
    expect(web).to_have_attribute("aria-pressed", "false")
    _scope(page, library, "library")
    expect(web).to_have_attribute("aria-pressed", "true")
    _scope(page, library, "question")  # a paper and an open question are the same kind of chat (about one item)
    expect(web).to_have_attribute("aria-pressed", "true")
    # Research searches the library itself and doesn't use it: the globe goes, and comes back with Quick
    _scope(page, library, "library")
    page.evaluate("window.__rbResearch.setMode('research')")
    expect(web).to_be_hidden()
    page.evaluate("window.__rbResearch.setMode('quick')")
    expect(web).to_be_visible()
    expect(web).to_have_attribute("aria-pressed", "true")
    # turned off in Settings: the globe leaves the library chats (General keeps it, saying where to turn it on)
    api(server, "PUT", "/api/privacy/settings", {"web_search": False})  # what Settings does, and it says so to the page
    page.evaluate("window.dispatchEvent(new CustomEvent('rb:privacy-settings', { detail: { web_search: false } }))")
    expect(web).to_be_hidden()
    _scope(page, library, "paper")
    expect(web).to_be_hidden()
    _scope(page, library, "general")
    expect(web).to_be_visible()
    expect(web).to_have_attribute("title", re.compile("Settings"))
    assert not page.errors, page.errors
    page.close()


@pytest.mark.parametrize("scope", ["library", "region", "paper", "question"])
def test_at_320_px_the_globe_folds_behind_plus_and_nothing_overlaps(ctx, server, browser, library, settings, scope):
    page = _open(ctx, server, 320)
    page.wait_for_function("window.__rb.S.webAllowed === true")
    _scope(page, library, scope)
    web = page.locator("#btn-chat-web")
    for state in ("off", "on"):
        if state == "on":
            page.evaluate("document.getElementById('btn-chat-web').click()")
            _fitted(page)
        for w in (320, 360, 420, 700):
            page.evaluate(f"document.querySelector('#chat').style.width = '{w}px'")
            _fitted(page)
            assert not page.evaluate(INK), (scope, state, w, page.evaluate(INK))
        page.evaluate("document.querySelector('#chat').style.width = '320px'")
        _fitted(page)
    # the narrowest bar: the globe is in the "+" menu, ticked, and works from there
    assert page.evaluate("document.querySelector('#chat-form .cmp-bar').classList.contains('cmp-min')")
    assert page.evaluate("getComputedStyle(document.getElementById('btn-chat-web')).visibility") == "hidden"
    _shot(page, browser, f"bar-{scope}-320")
    page.locator("#btn-chat-plus").click()
    item = page.locator(".cmp-plus-menu .cmp-min-item", has_text="Search the web")
    expect(item).to_be_visible()
    expect(item).to_have_attribute("aria-checked", "true")
    _shot(page, browser, f"bar-{scope}-320-menu", "#chat-form")
    item.click()
    expect(web).to_have_attribute("aria-pressed", "false")
    chat = page.locator("#chat").bounding_box()
    for b in page.locator("#chat-form .cmp-bar button:visible").all():
        r = b.bounding_box()
        assert r is None or (r["x"] >= chat["x"] - 1 and r["x"] + r["width"] <= chat["x"] + chat["width"] + 1), r
    assert not page.errors, page.errors
    page.close()


def test_the_question_goes_with_web_search_after_the_one_time_confirmation(ctx, server, browser, library, settings):
    # no remembered conversations (the other browser's run of this test left them with the server): one still loading
    # as the test began came back after it had cleared the chat, went along as history, and was drawn as an answer
    for key in ("library", f"topics-{library['topic']}", f"paper-{library['paper']}", f"paper-{library['question']}"):
        api(server, "PUT", f"/api/chats/{key}", {"messages": []})
    page = _open(ctx, server, 560)
    page.wait_for_function("window.__rb.S.webAllowed === true")
    sent = []
    page.on("request", lambda r: sent.append(r.post_data_json) if r.url.endswith("/api/chat/stream") else None)
    answer = (f"The library puts the sheath edge at the sound speed [[{library['paper']}]].\n\n"
              "Newer work on the web reports the same for magnetised walls: "
              "[Sheaths at magnetised walls (2025)](https://doi.org/10.1000/web-scope-1).\n\n"
              "**Web sources**\n\n- [Sheaths at magnetised walls (2025)](https://doi.org/10.1000/web-scope-1)")
    q = "What sets the ion speed at the sheath edge? FAKE-ANSWER:" + base64.urlsafe_b64encode(answer.encode()).decode().rstrip("=")
    for n, scope in enumerate(("library", "paper", "region", "question")):
        _scope(page, library, scope)
        page.evaluate("document.querySelector('#chat-log') && window.__rb.S.chat.splice(0)")
        web = page.locator("#btn-chat-web")
        if web.get_attribute("aria-pressed") != "true":
            web.click()
        expect(web).to_have_attribute("aria-pressed", "true")
        del sent[:]
        page.fill("#chat-input", q)
        page.click("#btn-chat-send")
        if n == 0:
            # your own writing would go along with web search: asked first; Cancel sends nothing and keeps the question
            modal = page.locator("#modal")
            expect(modal).to_be_visible()
            expect(modal).to_contain_text("Send your own notes along with web search?")
            expect(modal).to_contain_text("Private items never go")
            _shot(page, browser, "confirm", "#modal")
            page.locator("#modal-cancel").click()
            expect(modal).to_be_hidden()
            expect(page.locator("#chat-input")).to_have_value(q)
            expect(page.locator("#chat .msg.assistant")).to_have_count(0)
            assert api(server, "GET", "/api/privacy")["settings"]["web_with_attachments"] is False
            assert [b.get("web") for b in sent] == [True]
            page.wait_for_function("!window.__rb.S.chatBusy")
            del sent[:]
            page.click("#btn-chat-send")
            expect(modal).to_be_visible()
            expect(page.locator("#modal-ok")).to_have_text("Allow and ask")
            page.locator("#modal-ok").click()
        last = page.locator("#chat .msg.assistant").last
        expect(last).to_contain_text("Web sources", timeout=20_000)
        page.wait_for_function("!window.__rb.S.chatBusy")
        expect(page.locator("#modal")).to_be_hidden()
        assert sent and sent[-1].get("web") is True, (scope, sent)
        assert ("paper" in sent[-1]) == (scope in ("paper", "question")) and ("topics" in sent[-1]) == (scope == "region"), sent[-1]
        # the two kinds of source apart: the library citation is a note link, the web source an outside link
        last = page.locator("#chat .msg.assistant").last  # the finished answer (drawn again once it is complete)
        expect(last.locator(f".cite[data-open='{library['paper']}']")).to_have_count(1)
        expect(last.locator("a[href='https://doi.org/10.1000/web-scope-1']")).to_have_count(2)
        if scope in ("library", "paper"):
            _shot(page, browser, f"answer-{scope}", "#chat-log .msg.assistant")
    assert api(server, "GET", "/api/privacy")["settings"]["web_with_attachments"] is True
    log = api(server, "GET", "/api/privacy/log")["entries"]
    assert sum(1 for e in log if e["purpose"] == "chat-web") >= 4 and not any(e["private_items"] for e in log)
    assert not page.errors, page.errors
    page.close()
