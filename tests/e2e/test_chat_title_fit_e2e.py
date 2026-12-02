"""The chat's title reads in full in a narrow chat (320 px): it shared a row with the header's icons and was cut to
"Ask any…"; it now wraps onto a second line (a really long one is clamped after two, its full text the tooltip).
Chromium and WebKit."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from playwright.sync_api import sync_playwright  # noqa: E402

from rb_testserver import run_server  # noqa: E402


@pytest.fixture(scope="module")
def srv(tmp_path_factory):
    vault = tmp_path_factory.mktemp("chattitle") / "vault"
    with run_server(vault, env={"RB_WATCH": "0", "RB_CITES_ON_IMPORT": "0"}) as s:
        yield s


def _wait(page, expr, timeout=20000):
    for _ in range(timeout // 100):
        if page.evaluate(expr):
            return True
        page.wait_for_timeout(100)
    return False


FIT = """() => { const t = document.querySelector('#chat .chat-title'), r = t.getBoundingClientRect();
  const lh = parseFloat(getComputedStyle(t).lineHeight) || 20;
  return { text: t.textContent.trim(), tip: t.title, full: t.scrollHeight <= t.clientHeight + 1 && t.scrollWidth <= t.clientWidth + 1,
           lines: Math.round(r.height / lh), inChat: r.right <= document.getElementById('chat').getBoundingClientRect().right + 0.5 }; }"""


@pytest.mark.parametrize("engine", ["chromium", "webkit"])
def test_the_chat_title_reads_in_full_in_a_narrow_chat(srv, engine):
    with sync_playwright() as pw:
        try:
            b = getattr(pw, engine).launch()
        except Exception as e:  # noqa: BLE001
            pytest.skip(f"no {engine} for Playwright: {str(e).splitlines()[0]}")
        page = b.new_context(viewport={"width": 1300, "height": 900}, service_workers="block").new_page()
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(srv.base + "/")
        assert _wait(page, "!!(window.__rb && window.__rb.S && window.RB && window.RB.commands)", 30000)
        page.locator("#btn-chat").click()
        page.evaluate("document.documentElement.style.setProperty('--chat-w', '320px')")
        assert _wait(page, "document.getElementById('chat').classList.contains('chat-narrow')")
        page.wait_for_timeout(300)
        lib = page.evaluate(FIT)
        page.evaluate("RB.commands.run('chat.general')")
        assert _wait(page, "document.querySelector('#chat .chat-title').textContent.includes('anything')")
        page.wait_for_timeout(300)
        gen = page.evaluate(FIT)
        b.close()
    for got in (lib, gen):
        assert got["full"] and got["lines"] <= 2 and got["inChat"], got
        assert got["tip"] == got["text"], got
    assert not errors, errors
