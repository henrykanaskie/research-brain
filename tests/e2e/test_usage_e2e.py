"""AI usage from the top bar: after a chat answer, the meter button opens a popover with two numbers for today,
output (what the AI wrote, the big one) and input (what you typed: the question's size, not the papers sent with it),
the 7-day chart in those two parts with its key, and a way to Settings, which shows the same two; Esc closes it.

Run:  python -m pytest -q tests/e2e/test_usage_e2e.py
"""
from __future__ import annotations

import json
import urllib.request

import pytest

pytest.importorskip("playwright.sync_api")
from playwright.sync_api import expect  # noqa: E402


def test_usage_popover_shows_input_and_output(ctx, server):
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
    # input is the question as typed (about 31 characters, 8 tokens), the rest of what was sent is context
    assert u["today"]["typed"] == round(len("What causes the breathing mode?") / 4), u["today"]
    assert u["today"]["context"] == u["today"]["tokens"] - u["today"]["typed"] > 0
    assert u["today"]["total"] == u["today"]["typed"] + u["today"]["context"] + u["today"]["received"]
    # the two numbers shown: input is what was typed, output everything else research brain used the plan for, and
    # together they are the day's count (the owner, 2026-12-17: "Every thing that research brain uses the plan for
    # is output"; the output shown was only what the AI wrote, so the plan's count never agreed with it)
    assert u["today"]["input"] == u["today"]["typed"] and u["today"]["input"] + u["today"]["output"] == u["today"]["plan"] > 0
    assert u["today"]["output"] >= u["today"]["context"] if not u["reported"] else u["today"]["output"] > 0
    assert sum(d["plan"] for d in u["by_day"]) == u["plan"] == u["input"] + u["output"]

    btn = page.locator("#btn-usage")
    expect(btn).to_be_visible()
    btn.click()
    pop = page.locator("#usage-pop")
    expect(pop).to_be_visible()
    expect(pop.locator(".up-stat").first).not_to_contain_text("Loading")
    expect(pop.locator(".up-stat")).to_have_count(2)  # two numbers: output first and largest, then input
    expect(pop.locator(".up-stat").first).to_have_class("up-stat rcv main")
    typed = pop.locator(".up-stat", has_text="input").locator(".up-n")
    got = pop.locator(".up-stat.main", has_text="output").locator(".up-n")
    expect(typed).to_have_text(str(u["today"]["typed"]))
    assert "what you typed" in pop.locator(".up-stat", has_text="input").get_attribute("title")
    expect(got).not_to_have_text("0")
    assert "sent along" in pop.locator(".up-stat.main", has_text="output").get_attribute("title")
    fmt = "(n) => (n >= 1e6 ? `${(n / 1e6).toFixed(1)}M` : n >= 1000 ? `${(n / 1000).toFixed(n >= 10000 ? 0 : 1)}k` : String(n))"
    now = page.evaluate("fetch('/api/ai-usage').then(r => r.json())")["usage"]["today"]
    expect(got).to_have_text(page.evaluate(f"({fmt})({now['output']})"))
    # both sizes read in one look at the popover as it is now: it draws itself again when fresh numbers arrive, and
    # a number found before that and measured after it was no longer in the page ("nan > 16", the Linux job of the
    # v2.11.21 release run)
    big, small = pop.evaluate("""(p) => ['.up-stat.rcv.main .up-n', '.up-stat:not(.main) .up-n']
      .map((q) => parseFloat(getComputedStyle(p.querySelector(q)).fontSize))""")
    assert big > small, (big, small)
    expect(pop.locator(".up-col")).to_have_count(7)
    expect(pop.locator(".up-bar.rcv").first).to_be_visible()
    expect(pop.locator(".up-key")).to_have_text("OutputInput")
    expect(pop.locator(".up-sum")).not_to_contain_text("context")
    expect(pop.get_by_role("button", name="Change in Settings")).to_be_visible()
    page.keyboard.press("Escape")
    expect(pop).to_be_hidden()
    expect(btn).to_have_attribute("aria-expanded", "false")
    # Settings › AI usage shows received too
    btn.click()
    pop.get_by_role("button", name="Change in Settings").click()
    expect(pop).to_be_hidden()
    expect(page.locator("#ls-ai-usage")).to_be_visible()
    expect(page.locator(".ls-usage-sum")).to_contain_text("output")
    expect(page.locator(".ls-usage-sum")).not_to_contain_text("context")
    expect(page.locator(".ls-usage-key")).to_have_text("Output (everything else research brain used your plan for)  Input (what you typed)")
    expect(page.locator(".ls-usage .bar.rcv").first).to_be_attached()
