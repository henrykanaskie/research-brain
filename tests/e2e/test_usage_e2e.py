"""AI usage from the top bar: after a chat answer, the meter button opens a popover with today's tokens sent to the
agent and received back (both non-zero), the 7-day chart, and a way to Settings; Esc closes it.

Run:  python -m pytest -q tests/e2e/test_usage_e2e.py
"""
from __future__ import annotations

import json
import urllib.request

import pytest

pytest.importorskip("playwright.sync_api")
from playwright.sync_api import expect  # noqa: E402


def test_usage_popover_shows_sent_and_received(ctx, server):
    req = urllib.request.Request(server["base"] + "/api/notes", method="POST", headers={"Content-Type": "application/json"},
                                 data=json.dumps({"type": "note", "title": "Hall thrusters", "body": "Breathing mode."}).encode())
    urllib.request.urlopen(req, timeout=30).close()
    page = ctx.new_page()
    page.goto(server["base"] + "/")
    page.wait_for_function("window.__rb && window.__rb.S")
    page.evaluate("localStorage.setItem('rb.chatMode', JSON.stringify('quick'))")
    page.locator("#btn-chat").click()
    page.locator("#chat-input").fill("What causes the breathing mode?")
    page.keyboard.press("Enter")
    expect(page.locator("#chat-log")).to_contain_text("fake Claude", timeout=15000)
    page.wait_for_function("() => !window.__rb.S.chatBusy", timeout=15000)

    u = page.evaluate("fetch('/api/ai-usage').then(r => r.json())")["usage"]
    assert u["today"]["tokens"] > 0 and u["today"]["received"] > 0 and u["requests"] >= 1

    btn = page.locator("#btn-usage")
    expect(btn).to_be_visible()
    btn.click()
    pop = page.locator("#usage-pop")
    expect(pop).to_be_visible()
    expect(pop.locator(".up-stat").first).not_to_contain_text("Loading")
    sent = pop.locator(".up-stat", has_text="sent").locator(".up-n")
    got = pop.locator(".up-stat", has_text="received").locator(".up-n")
    expect(sent).not_to_have_text("0")
    expect(got).not_to_have_text("0")
    expect(pop.locator(".up-col")).to_have_count(7)
    expect(pop.locator(".up-bar.rcv").first).to_be_visible()
    expect(pop.get_by_role("button", name="Change in Settings")).to_be_visible()
    page.keyboard.press("Escape")
    expect(pop).to_be_hidden()
    expect(btn).to_have_attribute("aria-expanded", "false")
    # Settings › AI usage shows received too
    btn.click()
    pop.get_by_role("button", name="Change in Settings").click()
    expect(pop).to_be_hidden()
    expect(page.locator("#ls-ai-usage")).to_be_visible()
    expect(page.locator(".ls-usage-sum")).to_contain_text("received")
