"""Your plan at a glance and the buffer (app/planlimits.py, static/usage.js, static/usagegate.js): with Claude
reporting 92% of the 5-hour session used, the usage button shows a ring at 92 (in the warning colour), its popover
shows the session and the week with when each resets; asking the AI then brings up "You've used 92% of your Claude
5-hour session. Keep going?": Stop puts the question back in the box with a neutral note (nothing failed, it
just wasn't sent: no error bubble, no error toast), Keep going sends it and doesn't ask again for that session.

Run:  python -m pytest -q tests/e2e/test_plan_usage_e2e.py
"""
from __future__ import annotations

import json
import re
import time
import urllib.request

import pytest

pytest.importorskip("playwright.sync_api")
from playwright.sync_api import expect  # noqa: E402

from rb_testserver import run_server  # noqa: E402


@pytest.fixture(scope="module")
def server(tmp_path_factory):
    vault = tmp_path_factory.mktemp("vault")
    data = vault.parent / f"rb-data-{vault.name}"  # rb_testserver's RB_DATA_DIR
    data.mkdir(parents=True, exist_ok=True)
    now = time.time()
    (data / "plan_usage.json").write_text(json.dumps({"snapshots": {"claude": {
        "five_hour": {"used": 0.92, "resets_at": now + 2 * 3600 + 600, "status": "allowed", "as_of": now, "source": "reported by Claude Code"},
        "seven_day": {"used": 0.31, "resets_at": now + 3 * 86400, "status": "allowed", "as_of": now, "source": "reported by Claude Code"}}},
        "acks": {}, "calib": {}, "pending": {}, "spend": []}), encoding="utf-8")
    with run_server(vault, log_path=vault.parent / "server.log", env={"RB_AGENT": "claude", "RB_FAKE_STREAM_DELAY": "0"}) as srv:
        req = urllib.request.Request(srv.base + "/api/notes", method="POST", headers={"Content-Type": "application/json"},
                                     data=json.dumps({"type": "note", "title": "Hall thrusters", "body": "Breathing mode."}).encode())
        urllib.request.urlopen(req, timeout=30).close()
        yield {"base": srv.base, "vault": vault}


def _ask(page, text):
    page.locator("#chat-input").fill(text)
    page.keyboard.press("Enter")


def test_ring_popover_and_the_keep_going_question(ctx, server):
    page = ctx.new_page()
    page.goto(server["base"] + "/")
    page.wait_for_function("window.__rb && window.__rb.S && window.__rbUsageGate")
    page.evaluate("localStorage.setItem('rb.chatMode', JSON.stringify('quick'))")
    btn = page.locator("#btn-usage")
    expect(btn.locator(".up-ring text")).to_have_text("92")
    assert "near" in btn.get_attribute("class")
    assert "92% of your Claude 5-hour session" in btn.get_attribute("title")
    btn.click()
    pop = page.locator("#usage-pop")
    expect(pop).to_be_visible()
    expect(pop.locator(".up-win").first).to_contain_text("5-hour session")
    expect(pop.locator(".up-win").first).to_contain_text("92%")
    expect(pop.locator(".up-win").first).to_contain_text("resets in 2 h")
    expect(pop.locator(".up-win").nth(1)).to_contain_text("Weekly")
    expect(pop).to_contain_text("asks before using the last 10%")
    page.keyboard.press("Escape")

    page.locator("#btn-chat").click()
    # Stop: the question isn't sent, and the chat says why
    _ask(page, "What causes the breathing mode?")
    dlg = page.locator(".ug-card")
    expect(dlg).to_be_visible()
    expect(dlg).to_contain_text("You’ve used 92% of your Claude 5-hour session")
    expect(dlg).to_contain_text("Keep going?")
    dlg.get_by_role("button", name="Stop").click()
    expect(dlg).to_have_count(0)
    page.wait_for_function("() => !window.__rb.S.chatBusy")
    expect(page.locator("#chat-input")).to_have_value("What causes the breathing mode?")  # back in the box
    expect(page.locator("#chat-log .msg.user")).to_have_count(0)  # not shown as sent
    expect(page.locator("#chat-log .msg.error")).to_have_count(0)  # and not as a failure
    note = page.locator(".toast").last
    expect(note).to_contain_text("Not sent")
    assert "error" not in (note.get_attribute("class") or "")
    assert "in research brain" not in note.inner_text()
    # Keep going: answered, and the next question isn't asked about
    page.locator("#chat-input").fill("")
    _ask(page, "Ask again please")
    expect(dlg).to_be_visible()
    dlg.get_by_role("button", name="Keep going").click()
    expect(page.locator("#chat-log .msg.assistant").last).to_contain_text("fake Claude", timeout=20000)
    page.wait_for_function("() => !window.__rb.S.chatBusy")
    _ask(page, "And once more")
    expect(page.locator("#chat-log .msg.assistant").last).to_contain_text("fake Claude", timeout=20000)
    expect(page.locator(".ug-card")).to_have_count(0)


def test_the_ring_shows_the_5_hour_session_even_when_the_week_is_higher(ctx, server):
    """The ring's number is the 5-hour session (the one people watch), not whichever window is fuller; it still
    turns red when the week is in the buffer, and its tooltip says that is why."""
    def patch(obj):
        if isinstance(obj, dict):
            if obj.get("window") == "five_hour":
                obj["used"] = 0.40
            elif obj.get("window") == "seven_day":
                obj["used"] = 0.97
            for v in obj.values():
                patch(v)
        elif isinstance(obj, list):
            for v in obj:
                patch(v)
        return obj

    page = ctx.new_page()

    def route(r):
        resp = r.fetch()
        r.fulfill(response=resp, json=patch(resp.json()))
    page.route("**/api/plan-usage", route)
    page.goto(server["base"] + "/")
    btn = page.locator("#btn-usage")
    expect(btn.locator(".up-ring text")).to_have_text("40")
    expect(btn).to_have_class(re.compile(r"\bnear\b"))
    title = btn.get_attribute("title")
    assert "40% of your Claude 5-hour session" in title and "is at 97%" in title, title


def test_research_brains_part_of_the_plan_is_a_ceiling_or_its_tokens_never_a_guess(ctx, server):
    """The owner, 2026-12-17: "it says that most of my usage has been from the app and that none of it is from
    outside the app". The agent reports the whole plan's use, and research brain can't tell its own part of it from
    other use of the same plan: it says the most its part can be and the least the rest is, or only its tokens
    (app/planlimits.py, tests/test_plan_share.py). Never "about 9% · other use 0%"."""
    def patch(d):
        for a in d.get("agents") or []:
            for w in a.get("windows") or []:
                for k in ("share", "share_max", "share_unknown", "rb_tokens"):
                    w.pop(k, None)
                if w["window"] == "five_hour":
                    w.update(used=0.40, share_max=0.0418, rb_tokens=745_129)
                elif w["window"] == "seven_day":
                    w.update(used=0.09, share_unknown=True, rb_tokens=4_771_498)
        return d

    # the plan as the server gives it, changed, and answered at once: asking the server from inside the answer
    # (route.fetch) while the open popover asked again raised "Route is already handled" on Windows (v3.0.5's build)
    page = ctx.new_page()
    real = page.request.get(server["base"] + "/api/plan-usage").json()
    shown = patch(json.loads(json.dumps(real)))
    page.route("**/api/plan-usage", lambda r: r.fulfill(json=shown))
    page.goto(server["base"] + "/")
    page.wait_for_function("window.__rb && window.__rb.S && window.__rbUsage")
    page.locator("#btn-usage").click()
    pop = page.locator("#usage-pop")
    expect(pop).to_be_visible()
    five, week = pop.locator(".up-win").first.locator(".up-part"), pop.locator(".up-win").nth(1).locator(".up-part")
    expect(five).to_have_text("Research brain: at most about 5% · other use of your plan: at least 35%")
    assert "reports only the total" in five.get_attribute("title")
    expect(week).to_have_text("Research brain: 4.8M tokens of this · not known in percent")
    assert "other use of your plan: 0%" not in pop.inner_text() and "calibrating" not in pop.inner_text()
    # the open popover keeps asking for the plan: stop answering for it before the page goes (an answer cut off
    # as the page closed raised in Playwright's listener and held up the next page)
    page.unroute_all(behavior="ignoreErrors")
    page.close()

    # with the agent's own logs on this computer read (app/cclogs.py, tests/test_cclogs.py), a real split
    def patch2(d):
        for a in d.get("agents") or []:
            for w in a.get("windows") or []:
                for k in ("share", "share_max", "share_unknown", "rb_tokens"):
                    w.pop(k, None)
                if w["window"] == "seven_day":
                    w.update(used=0.09, share=0.016, rb_tokens=4_771_498, cc_tokens=22_099_014)
        return d

    shown2 = patch2(json.loads(json.dumps(real)))
    page = ctx.new_page()
    page.route("**/api/plan-usage", lambda r: r.fulfill(json=shown2))
    page.goto(server["base"] + "/")
    page.wait_for_function("window.__rb && window.__rb.S && window.__rbUsage")
    page.locator("#btn-usage").click()
    week = page.locator("#usage-pop .up-win").nth(1)
    expect(week.locator(".up-part")).to_have_text("Research brain: about 2% · other use of your plan: about 7%")
    expect(week.locator(".up-part-tok")).to_have_text("Research brain 4.8M tokens · Claude on this computer 22.1M")
    assert "Nothing leaves this computer" in week.locator(".up-part-tok").get_attribute("title")
    page.unroute_all(behavior="ignoreErrors")
    page.close()


def _plan(page):
    return page.evaluate("fetch('/api/plan-usage').then(r => r.json())")


def test_the_buffer_is_set_where_it_is_stated_and_the_last_request_is_named(ctx, server):
    """The sentence "Research brain asks before using the last 10% of a window" has its number right under it: the
    sentence follows what you type, a number outside 0 to 50 is refused (and not saved), Enter saves it, and 0 turns
    it off (the ring stops warning at 92%). Settings › AI usage has the same setting. The popover names research
    brain's last AI request, with when and what for, so a meter that rises while it sat idle is easy to place."""
    page = ctx.new_page()
    page.goto(server["base"] + "/")
    page.wait_for_function("window.__rb && window.__rb.S && window.__rbUsage")
    btn = page.locator("#btn-usage")
    expect(btn.locator(".up-ring text")).to_have_text("92")
    btn.click()
    pop = page.locator("#usage-pop")
    say, inp = pop.locator("#up-buffer-say"), pop.locator("#up-buffer")
    expect(say).to_have_text("Research brain asks before using the last 10% of a window.")
    expect(inp).to_have_value("10")
    # the last request: from the AI log, whatever ran before this test
    last = page.evaluate("fetch('/api/ai-usage').then(r => r.json())")["usage"]["last"]
    line = pop.locator("#up-last")
    expect(line).to_contain_text("Last AI request from research brain: ")
    if last is None:
        expect(line).to_contain_text("none yet")

    inp.fill("25")
    expect(say).to_have_text("Research brain asks before using the last 25% of a window.")  # before it's saved
    inp.press("Enter")
    page.wait_for_function("fetch('/api/plan-usage').then(r => r.json()).then(d => d.settings.buffer === 0.25)")
    inp.fill("70")
    expect(inp).to_have_attribute("aria-invalid", "true")
    expect(pop.locator(".up-buf-msg")).to_have_text("From 0 (off) to 50.")
    inp.press("Enter")
    page.wait_for_timeout(900)  # past the save's pause: still nothing saved
    assert _plan(page)["settings"]["buffer"] == 0.25
    inp.fill("0")
    expect(say).to_have_text("Asking before the last of a window is off.")
    inp.press("Enter")
    page.wait_for_function("fetch('/api/plan-usage').then(r => r.json()).then(d => d.settings.buffer === 0)")
    expect(btn).not_to_have_class(re.compile(r"\bnear\b"))  # 92% used, but asking is off
    page.keyboard.press("Escape")

    # a request research brain makes by itself when a figure can't be drawn: named in the popover
    st = page.evaluate("""fetch('/api/blocks/repair', {method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({lang: 'chart', src: '{"mark": "barr", "e2e": 1}', error: 'barr is not a mark'})}).then(r => r.status)""")
    assert st == 200
    btn.click()
    expect(line).to_contain_text("just now")
    expect(line).to_contain_text("(Automatic figure fixes)")
    expect(pop.locator(".up-list")).to_contain_text("Automatic figure fixes")
    page.keyboard.press("Escape")

    # Settings › AI usage: the same setting, as a number
    page.evaluate("window.__rbSettings.open('usage')")
    s = page.locator("#ls-plan-buffer")
    expect(s).to_have_value("0")
    s.fill("15")
    s.press("Enter")
    page.wait_for_function("fetch('/api/plan-usage').then(r => r.json()).then(d => d.settings.buffer === 0.15)")
    s.fill("60")
    s.press("Tab")
    expect(s).to_have_value("15")  # refused, put back
    assert _plan(page)["settings"]["buffer"] == 0.15
    page.evaluate("fetch('/api/plan-usage/settings', {method: 'PUT', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({buffer: 0.1})})")
