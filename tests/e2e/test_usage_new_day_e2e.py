"""The AI usage button and its popover show the new day without a reload. The Mac window stays open for days: a page
opened on Thursday showed Thursday's numbers as "today" on Friday when its popover was left open across midnight,
and a popover opened again after the Mac slept painted yesterday's numbers first. The page's clock is Playwright's
(Pacific time); the server's two readings (GET /api/ai-usage, /api/plan-usage) are answered per day by the test, so
what is checked is that the page asks again: every 2 minutes while it's open, when the window comes back to the
front, and never shows a day that has passed. Chromium (Windows' WebView2) and WebKit (the Mac window).

Run:  python -m pytest -q tests/e2e/test_usage_new_day_e2e.py
"""
from __future__ import annotations

import datetime as dt
import json
import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from playwright.sync_api import expect, sync_playwright  # noqa: E402

from rb_testserver import run_server  # noqa: E402

TZ = "America/Los_Angeles"
# day: (spend today, spend this week, output today, input today); the 7-day chart ends on that day
DAYS = {"2026-12-03": (1.25, 3.0, 1200, 40), "2026-12-04": (0.4, 3.4, 300, 9), "2026-12-05": (0.0, 3.4, 0, 0)}


@pytest.fixture(scope="module")
def srv(tmp_path_factory):
    vault = tmp_path_factory.mktemp("usageday") / "vault"
    with run_server(vault, env={"RB_WATCH": "0", "RB_CITES_ON_IMPORT": "0"}) as s:
        yield s


def _plan(day: str) -> dict:
    today, week, _, _ = DAYS[day]
    return {"active": "claude", "settings": {"buffer": 0.1, "plans": {}, "limits": {}},
            "agents": [{"provider": "claude", "name": "Claude", "local": False, "windows": [], "plan": "api", "plans": [],
                        "spend": {"today": today, "week": week, "estimate": False}}]}


def _usage(day: str) -> dict:
    _, _, out, typed = DAYS[day]
    end = dt.date.fromisoformat(day)
    by_day = [{"day": (end - dt.timedelta(days=i)).isoformat(), "tokens": 0, "typed": 0, "context": 0, "received": 0, "total": 0}
              for i in range(6, -1, -1)]
    by_day[-1].update({"tokens": typed, "typed": typed, "received": out, "total": typed + out})
    row = {"tokens": typed, "typed": typed, "context": 0, "received": out, "total": typed + out, "requests": 1 if out else 0}
    return {"level": "balanced", "usage": {"days": 7, **row, "last": None, "untyped": 0, "today": row, "by_day": by_day,
                                           "by_purpose": [{"purpose": "chat", **row}] if out else []}}


@pytest.mark.parametrize("engine", ["chromium", "webkit"])
def test_the_usage_button_and_popover_show_the_new_day_without_a_reload(srv, engine):
    shots = os.environ.get("RB_USAGE_SHOTS")
    with sync_playwright() as pw:
        try:
            b = getattr(pw, engine).launch()
        except Exception as e:  # noqa: BLE001
            pytest.skip(f"no {engine} for Playwright: {str(e).splitlines()[0]}")
        try:
            c = b.new_context(viewport={"width": 1300, "height": 900}, service_workers="block", timezone_id=TZ)
            c.set_default_timeout(30000)
            page = c.new_page()
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            server_day = ["2026-12-03"]
            asked = {"ai": 0, "plan": 0}

            def answer(kind, body):
                def handle(route):
                    if route.request.method != "GET":
                        return route.continue_()
                    asked[kind] += 1
                    route.fulfill(status=200, content_type="application/json", body=json.dumps(body(server_day[0])))
                return handle
            page.route("**/api/ai-usage*", answer("ai", _usage))
            page.route("**/api/plan-usage", answer("plan", _plan))
            page.clock.install(time="2026-12-03T23:50:00-08:00")  # Thursday, 10 minutes before midnight
            page.goto(srv.base + "/")
            page.wait_for_function("!!(window.__rb && window.__rb.S && window.__rbUsage)", timeout=60000)

            btn, pop = page.locator("#btn-usage"), page.locator("#usage-pop")
            expect(btn).to_have_attribute("title", "AI usage: $1.25 today, $3.00 this week")
            btn.click()
            expect(pop).to_be_visible()
            expect(pop.locator(".up-stat.main .up-n")).to_have_text("1.2k")
            expect(pop.locator(".up-col").last).to_have_attribute("title", "Thursday, Dec 3: about 1.2k output, 40 input")
            if shots:
                pop.screenshot(path=str(Path(shots) / f"{engine}-1-thursday.png"))

            # the popover stays open across midnight: within a few minutes it shows Friday, the button too
            server_day[0] = "2026-12-04"
            page.clock.run_for("15:00")
            expect(btn).to_have_attribute("title", "AI usage: $0.40 today, $3.40 this week")
            expect(pop.locator(".up-col").last).to_have_attribute("title", "Friday, Dec 4: about 300 output, 9 input")
            expect(pop.locator(".up-stat.main .up-n")).to_have_text("300")
            expect(pop.locator(".up-stat", has_text="input").locator(".up-n")).to_have_text("9")
            if shots:
                pop.screenshot(path=str(Path(shots) / f"{engine}-2-friday.png"))

            # closed, then the Mac sleeps through the next midnight (no timer runs): coming back to the front reads
            # again, and the popover never paints Friday as today on its way to Saturday's numbers
            page.keyboard.press("Escape")
            expect(pop).to_be_hidden()
            server_day[0] = "2026-12-05"
            page.clock.set_system_time("2026-12-05T08:00:00-08:00")
            before = asked["plan"]
            page.evaluate("window.dispatchEvent(new Event('focus'))")
            expect(btn).to_have_attribute("title", "AI usage: $0.00 today, $3.40 this week")
            assert asked["plan"] > before
            page.evaluate("""() => { window.__sawOld = false;
              new MutationObserver(() => { const l = [...document.querySelectorAll('#usage-pop .up-col')].pop();
                if (l && l.title.startsWith('Friday')) window.__sawOld = true; })
                .observe(document.getElementById('usage-pop'), { subtree: true, childList: true, attributes: true }); }""")
            btn.click()
            expect(pop.locator(".up-col").last).to_have_attribute("title", "Saturday, Dec 5: about 0 output, 0 input")
            expect(pop.locator(".up-stat.main .up-n")).to_have_text("0")
            assert not page.evaluate("window.__sawOld"), "the popover showed Friday as today on Saturday"
            assert not errors, errors
        finally:
            b.close()
