"""Updating from the app, as the page sees it (static/updates.js): from Update now until the new version is on the
screen the page always says what's happening, step by step, and never shows a blank page, a browser error page or an
error message while research brain stops and starts again. The server's side is played by routes: it answers, stops
answering for a few seconds (every request refused, as by a stopped server), says it's installing, and comes back as
9.9.9 with a result to report. The real installed app is driven through the same flow on CI by tests/mac_update.py and
tests/windows_update.py."""
from __future__ import annotations

import json
import re
import time

import pytest

try:
    from playwright.sync_api import expect
except ImportError:  # pragma: no cover
    pytest.skip("playwright is not installed", allow_module_level=True)

# every change on the page, kept in sessionStorage so the record goes on across the reload
RECORD = """(() => {
  const K = 'test.updlog';
  const log = (e) => { try { const a = JSON.parse(sessionStorage.getItem(K) || '[]'); a.push({ t: Date.now(), ...e });
    sessionStorage.setItem(K, JSON.stringify(a)); } catch (x) { /* storage blocked */ } };
  log({ ev: 'start' });
  addEventListener('pagehide', () => log({ ev: 'unload' }));
  let last = '';
  const look = () => {
    const c = document.querySelector('.up-cover');
    const said = document.documentElement.dataset.updating;  // static/index.html, before the app is drawn
    const now = {
      cover: c ? c.innerText.replace(/\\s+/g, ' ').trim() : said || null, step: c ? c.dataset.step : said ? 'restart' : null,
      app: !!document.getElementById('status') && !said, stopped: !!document.getElementById('rb-stopped'),
      errors: [...document.querySelectorAll('.toast.error')].map((x) => x.innerText),
      toasts: [...document.querySelectorAll('.toast')].map((x) => x.innerText),
    };
    const s = JSON.stringify(now);
    if (s !== last) { last = s; log({ ev: 'look', ...now }); }
  };
  new MutationObserver(look).observe(document, { subtree: true, childList: true, attributes: true, characterData: true });
  look();
  document.addEventListener('DOMContentLoaded', look);
})();"""

OLD, NEW = "1.0.0", "9.9.9"


class Server:
    """What research brain says over time once the install was asked for: still answering but stopping (503), gone (every
    request refused), the installer starting the new version (installing), then the new version."""

    def __init__(self, stopping=0.8, down=2.5, starting=1.0):
        self.t0 = None
        self.cuts = (stopping, stopping + down, stopping + down + starting)
        self.acked = False
        self.bad_loads: list = []  # pages loaded while no research brain could answer

    def phase(self) -> str:
        if self.t0 is None:
            return "old"
        t = time.monotonic() - self.t0
        return "stopping" if t < self.cuts[0] else "down" if t < self.cuts[1] else "starting" if t < self.cuts[2] else "new"

    def state(self) -> dict:
        p = self.phase()
        cur = NEW if p in ("starting", "new") else OLD
        result = {"ok": True, "from": OLD, "to": NEW, "version": NEW} if p == "new" and not self.acked else None
        return {"current": cur, "installing": p == "starting", "result": result}

    def route_all(self, route):
        p = self.phase()
        if route.request.resource_type == "document" and p != "old" and p != "new":
            self.bad_loads.append((p, route.request.url))
        if p == "down":
            return route.abort("connectionrefused")
        if p == "stopping" and "/api/" in route.request.url:
            return route.fulfill(status=503, content_type="application/json", body='{"detail": "research brain is stopping"}')
        return route.fallback()

    def route_update(self, route):
        p = self.phase()
        if p == "down":
            return route.abort("connectionrefused")
        if p == "stopping":
            return route.fulfill(status=503, content_type="application/json", body='{"detail": "stopping"}')
        path = route.request.url.split("?")[0]
        if path.endswith("/api/update/install"):
            self.t0 = time.monotonic()
            return route.fulfill(content_type="application/json", body=json.dumps({"ok": True, "from": OLD, "to": NEW}))
        if path.endswith("/api/update/ack"):
            self.acked = True
            return route.fulfill(content_type="application/json", body='{"ok": true}')
        st = self.state()
        if path.endswith("/api/update/state"):
            return route.fulfill(content_type="application/json", body=json.dumps(st))
        info = {**st, "latest": NEW, "newer": st["current"] != NEW, "notes": "- Better updates", "enabled": True, "failed": False,
                "checked": "2026-01-01T00:00:00+00:00", "can_install": True, "reason": "", "system": "test"}
        return route.fulfill(content_type="application/json", body=json.dumps(info))


def _log(page) -> list:
    for _ in range(20):
        try:
            return json.loads(page.evaluate("sessionStorage.getItem('test.updlog') || '[]'"))
        except Exception:  # in the middle of the reload
            page.wait_for_timeout(100)
    return []


def test_updating_says_what_is_happening_throughout_and_reloads_in_place(ctx, server):
    srv = Server()
    ctx.add_init_script(RECORD)
    page = ctx.new_page()
    page.route("**/*", srv.route_all)
    page.route(re.compile(r"/api/update(/(install|ack|state|cancel))?(\?.*)?$"), srv.route_update)
    navigations = []
    page.on("framenavigated", lambda f: f == page.main_frame and navigations.append((time.monotonic(), srv.phase())))
    page.goto(server["base"] + "/")
    page.wait_for_function("() => window.__rbUpdates && window.__rb && window.__rb.toast")
    page.evaluate("window.__rbUpdates.check(true)")
    page.locator(".up-pill").click()
    page.get_by_role("button", name="Update now").click()

    # the new version answers: the page reloads itself, says so and how it went
    expect(page.locator(".toast", has_text=f"Updated to {NEW}.")).to_be_visible(timeout=30_000)
    expect(page.locator(".up-cover")).to_have_count(0, timeout=10_000)
    assert srv.acked, "the result wasn't acknowledged"
    log = _log(page)
    looks = [e for e in log if e["ev"] == "look"]
    covers = [e for e in looks if e["cover"]]

    # every step was said, in order, with what it is doing
    steps = [e["step"] for e in covers]
    first = {s: steps.index(s) for s in ("download", "install", "restart") if s in steps}
    assert list(first) == ["download", "install", "restart"], steps
    assert any(f"Updating to {NEW}" in e["cover"] for e in covers if e["step"] == "download"), covers[:3]
    assert any("starts again by itself" in e["cover"] for e in covers if e["step"] == "install"), covers
    assert any(f"Updated to {NEW}" in e["cover"] for e in covers if e["step"] == "restart"), covers

    # one reload, only once the new version answered: no page was asked for while nothing could answer it
    assert not srv.bad_loads, srv.bad_loads
    assert [p for _, p in navigations[1:]] == ["new"], navigations
    starts = [i for i, e in enumerate(log) if e["ev"] == "start"]
    assert len(starts) == 2, [e["ev"] for e in log]

    # from Update now to the end the page was never bare: the cover was up until the reload, and back at once after it
    clicked = next(i for i, e in enumerate(log) if e["ev"] == "look" and e["cover"])
    unload = next(i for i, e in enumerate(log) if e["ev"] == "unload" and i > clicked)
    assert all(e["cover"] for e in log[clicked:unload] if e["ev"] == "look"), "the cover went away before the reload"
    back = next(e for e in log[unload:] if e["ev"] == "look" and (e["cover"] or e["app"]))
    assert back["cover"], "the reloaded page showed without the cover"
    gap = back["t"] - log[unload]["t"]
    assert gap < 1000, f"{gap} ms between the old page and the new one"

    # nothing that looks like a crash: no error message, no "research brain has stopped"
    assert not [e for e in looks if e["errors"]], [e["errors"] for e in looks if e["errors"]]
    assert not [e for e in looks if e["stopped"]]
    expect(page.locator("#rb-stopped")).to_have_count(0)


def test_a_failed_update_comes_back_on_the_old_version_and_says_so(ctx, server):
    """The installer put the old version back: the page reloads onto it (not an error page) and says what happened."""
    srv = Server(down=1.5)
    srv.state = lambda: ({"current": OLD, "installing": srv.phase() == "starting",
                          "result": {"ok": False, "from": OLD, "to": NEW, "version": OLD, "error": "The installer stopped with an error (code 2).",
                                     "log": "boom"} if srv.phase() == "new" and not srv.acked else None})
    ctx.add_init_script(RECORD)
    page = ctx.new_page()
    page.route("**/*", srv.route_all)
    page.route(re.compile(r"/api/update(/(install|ack|state|cancel))?(\?.*)?$"), srv.route_update)
    page.goto(server["base"] + "/")
    page.wait_for_function("() => window.__rbUpdates && window.__rb && window.__rb.toast")
    page.evaluate("window.__rbUpdates.check(true)")
    page.locator(".up-pill").click()
    page.get_by_role("button", name="Update now").click()
    expect(page.locator(".up-pill", has_text="Update didn’t finish")).to_be_visible(timeout=30_000)
    expect(page.locator(".up-cover")).to_have_count(0, timeout=10_000)
    assert not srv.bad_loads, srv.bad_loads
    covers = [e for e in _log(page) if e["ev"] == "look" and e["cover"]]
    assert any(f"Back on {OLD}" in e["cover"] for e in covers), covers


def test_a_download_that_hangs_says_so_and_can_be_cancelled(ctx, server):
    """The owner, 2026-12-15: "i also need a way to cancel a download if it's hanging". While the new version is
    downloading the cover says how much has arrived and has a Cancel. Cancelling stops the download on the server,
    takes the cover away, says so without calling it a failure, and leaves Update now ready for another try."""
    hang = {"cancelled": False, "installs": 0, "asked_cancel": 0}

    def update(route):
        path = route.request.url.split("?")[0]
        if path.endswith("/api/update/install"):
            hang["installs"] += 1
            hang["held"] = route                      # the download never finishes: answered only when cancelled
            return
        if path.endswith("/api/update/cancel"):
            hang["asked_cancel"] += 1
            hang["cancelled"] = True
            route.fulfill(content_type="application/json", body='{"ok": true, "cancelled": true}')
            return hang.pop("held").fulfill(status=409, content_type="application/json",
                                            body=json.dumps({"detail": {"cancelled": True, "message": "The update was cancelled."}}))
        st = {"current": OLD, "installing": False, "result": None,
              "progress": None if hang["cancelled"] or not hang["installs"] else {"step": "download", "done": 12 * 1048576, "total": 48 * 1048576}}
        if path.endswith("/api/update/state"):
            return route.fulfill(content_type="application/json", body=json.dumps(st))
        info = {**st, "latest": NEW, "newer": True, "notes": "- Better updates", "enabled": True, "failed": False,
                "checked": "2026-01-01T00:00:00+00:00", "can_install": True, "reason": "", "system": "test"}
        return route.fulfill(content_type="application/json", body=json.dumps(info))

    page = ctx.new_page()
    page.route(re.compile(r"/api/update(/(install|ack|state|cancel))?(\?.*)?$"), update)
    page.goto(server["base"] + "/")
    page.wait_for_function("() => window.__rbUpdates && window.__rb && window.__rb.toast")
    page.evaluate("window.__rbUpdates.check(true)")
    page.locator(".up-pill").click()
    page.get_by_role("button", name="Update now").click()
    cover = page.locator(".up-cover")
    expect(cover.locator(".up-now")).to_have_text(f"Downloading {NEW}: 12 of 48 MB.", timeout=10_000)
    cancel = cover.get_by_role("button", name="Cancel")
    expect(cancel).to_be_visible()
    # nothing more arrives: said, so that slow and stuck can be told apart
    expect(cover.locator(".up-now")).to_contain_text("Nothing has arrived for a while: you can cancel and try again later.", timeout=25_000)
    cancel.click()
    expect(page.locator(".toast", has_text="Update cancelled. research brain is unchanged.")).to_be_visible(timeout=10_000)
    expect(cover).to_have_count(0)
    assert hang["asked_cancel"] == 1 and hang["installs"] == 1
    expect(page.locator(".up-err")).to_have_count(0)           # not shown as an update that failed
    # and it can be tried again
    hang["cancelled"] = False
    page.locator(".up-pill").click()
    page.get_by_role("button", name="Update now").click()
    expect(cover.get_by_role("button", name="Cancel")).to_be_visible(timeout=10_000)
    assert hang["installs"] == 2
    cover.get_by_role("button", name="Cancel").click()
    expect(cover).to_have_count(0, timeout=10_000)


def test_an_update_that_did_not_finish_leaves_settings_in_the_header(ctx, server):
    """The button that says so was cut off at 1280 px, and Settings was pushed off the screen by it."""
    result = {"ok": False, "from": OLD, "to": NEW, "version": OLD, "error": f"{NEW} didn't start, so research brain stayed on {OLD}.", "log": "x"}
    info = {"current": OLD, "installing": False, "result": result, "latest": NEW, "newer": True, "notes": "", "enabled": True,
            "failed": False, "checked": None, "can_install": True, "reason": "", "system": "test"}
    for q in ("", "?app=win&titlebar=custom", "?app=mac"):
        page = ctx.new_page()
        page.route(re.compile(r"/api/update(/state)?(\?.*)?$"), lambda r: r.fulfill(content_type="application/json", body=json.dumps(info)))
        page.goto(server["base"] + "/" + q)
        pill = page.locator(".up-pill.err")
        expect(pill).to_be_visible()
        page.evaluate("""() => {
          const r = document.getElementById('btn-review'); r.hidden = false; r.querySelector('.review-n').textContent = '12';
          const b = document.querySelector('#btn-questions .oq-badge'); if (b) { b.hidden = false; b.textContent = '3'; }
        }""")
        past = []
        for width in (1680, 1500, 1440, 1360, 1322, 1280, 1240, 1183, 1122, 1100, 1062, 1024, 1012, 970, 940, 905):
            page.set_viewport_size({"width": width, "height": 700})
            right = page.evaluate("""() => {
              const cap = document.querySelector('.win-caption'), end = cap ? cap.getBoundingClientRect().left : innerWidth;
              return [...document.querySelectorAll('#topbar *')].filter((e) => {
                const r = e.getBoundingClientRect();
                return r.width && r.height && !e.closest('.menu, [hidden]') && r.right > end + 1 && (!cap || r.left < end + 138);
              }).map((e) => (e.id || e.className || e.tagName) + ' ' + Math.round(e.getBoundingClientRect().right - end));
            }""")
            past += [f"{width}px{q}: {right}"] if right else []
        assert past == [], "past the end of the header at " + "; ".join(past)
        assert "didn’t finish" in pill.get_attribute("aria-label")
        page.close()
