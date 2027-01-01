"""A conversation whose file can't be opened just now (a cloud folder still downloading it, another program holding it) is
said to be so. It was shown as an empty chat, and New chat, or a click on it in Past chats, then deleted it.

Run:  python -m pytest -q tests/e2e/test_held_chat_e2e.py
"""
from __future__ import annotations

import json
import os

import pytest

pytest.importorskip("playwright.sync_api")
from playwright.sync_api import expect, sync_playwright  # noqa: E402

from rb_testserver import run_server  # noqa: E402

SAID = {"title": "Mine", "messages": [{"role": "user", "content": "OLDQ about grids"}, {"role": "assistant", "content": "OLDA a worked answer"}]}


@pytest.fixture(scope="module")
def srv(tmp_path_factory):
    vault = tmp_path_factory.mktemp("held") / "vault"
    with run_server(vault, env={"RB_WATCH": "0"}) as s:
        s.chats = vault / "state" / "chats"
        yield s


@pytest.fixture()
def page(srv):
    with sync_playwright() as pw:
        b = pw.chromium.launch()
        ctx = b.new_context(viewport={"width": 1400, "height": 900}, service_workers="block")
        srv.sign_in(ctx)
        yield ctx.new_page()
        b.close()


def hold(f):
    """The file can't be read (a link that goes round in circles: refused for root too). Returns what gives it back."""
    away = f.with_suffix(".away")
    f.rename(away)
    os.symlink(f.name, f)
    return lambda: os.replace(away, f)


def _chat(page, srv):
    page.goto(srv.base)
    page.wait_for_function("window.__rb && window.__rb.chatKey")
    if not page.locator("#chat-input").is_visible():
        page.locator("#btn-chat").click()


def test_new_chat_leaves_a_conversation_that_cannot_be_opened(page, srv):
    page.request.put(srv.base + "/api/chats/library", data=SAID, headers={"Origin": srv.base})
    f = srv.chats / "library.json"
    before = f.read_bytes()
    back = hold(f)
    _chat(page, srv)
    expect(page.locator("#toasts")).to_contain_text("library.json can't be opened just now")
    page.locator("#btn-chat-history").click()
    expect(page.locator(".pc-empty")).to_contain_text("can’t open its file just now")
    page.keyboard.press("Escape")
    page.locator("#btn-chat-clear").click()
    page.wait_for_timeout(800)
    assert os.path.islink(f)
    back()
    assert f.read_bytes() == before
    page.goto("about:blank")
    _chat(page, srv)
    expect(page.locator("#chat")).to_contain_text("OLDQ about grids")


def test_a_past_chat_goes_from_the_list_only_once_it_is_open(page, srv):
    f = srv.chats / "library~abc123.json"
    page.request.put(srv.base + "/api/chats/library", data={"messages": []}, headers={"Origin": srv.base})
    page.request.put(srv.base + "/api/chats/library~abc123", data=SAID, headers={"Origin": srv.base})
    _chat(page, srv)
    page.locator("#btn-chat-history").click()
    page.locator(".pc-row").wait_for()
    back = hold(f)
    page.locator(".pc-row").click()
    expect(page.locator("#toasts")).to_contain_text("can't be opened just now")
    assert os.path.islink(f)
    back()
    held = []
    page.route("**/api/chats/library~abc123/reopen", lambda r: r.continue_() if held else (held.append(1), r.fulfill(status=503, body='{"detail": "held"}')))
    page.locator("#btn-chat-history").click()
    page.locator(".pc-row").click()  # it can't be the one you are in: it stays in Past chats
    expect(page.locator("#toasts")).to_contain_text("Could not open that conversation")
    assert json.loads(f.read_text(encoding="utf-8"))["messages"]
    page.locator("#btn-chat-history").click()
    page.locator(".pc-row").click()
    expect(page.locator("#chat")).to_contain_text("OLDQ about grids")
    assert not f.exists() and json.loads((srv.chats / "library.json").read_text(encoding="utf-8"))["messages"]
