"""Anything that takes time says so and can be stopped (static/slow.js). The owner, 2026-12-15: "for everything that
takes time, there should be a stop/exit and also a progress indicator of some kind so the user can know if it's
stuck or not".

- a request to the app still unanswered after 2.5 s gets a row at the top: its name and a time that counts;
- one that waits on the AI has a Stop: the server is told to stop that very request (the id it was sent with), the
  page's wait ends with "Stopped.", the row goes;
- a download from a link is stopped on the server the same way;
- any other one that changes something has the row and the time, and no Stop (the server would finish it);
- one that only reads has a Stop; a quick request never shows a row; a stream is left to the chat;
- several at once are one notice ("Working on 3 things", the longest time) whose list opens on a click: each row
  with its own time and Stop. The owner, 2026-12-16: "they were just all on the screen and it looked like a bug".

Run:  python -m pytest -q tests/e2e/test_slow_requests_e2e.py   (RB_E2E_SHOTS=<dir> saves screenshots)
"""
from __future__ import annotations

import json
import os
import re

import pytest

pytest.importorskip("playwright.sync_api")
from playwright.sync_api import expect  # noqa: E402

SHOTS = os.environ.get("RB_E2E_SHOTS")
ASK = """([path, method]) => { window.__got = window.__got || {};
  fetch(path, { method, headers: { 'Content-Type': 'application/json' }, body: method === 'GET' ? undefined : '{}' })
    .then((r) => r.text()).then((t) => { window.__got[path] = 'answered: ' + t; }, (e) => { window.__got[path] = e.name + ': ' + e.message; }); }"""


def test_a_slow_request_shows_its_time_and_stops_on_the_server(ctx, server):
    held, cancelled, seen = {}, [], {}

    def hold(route):
        if route.request.method == "GET" and "slowread" not in route.request.url:
            return route.fallback()             # (the app's own reads at startup)
        path = route.request.url.split("?")[0].replace(server["base"], "")
        seen[path] = route.request.headers.get("x-rb-stream", "")
        held[path] = route                      # never answered by itself

    def cancel(route):
        cancelled.append(json.loads(route.request.post_data)["id"])
        route.fulfill(content_type="application/json", body='{"stopped": true}')

    page = ctx.new_page()
    page.route(re.compile(r"/api/(blocks/polish|import/url|import/lookup|slowread|topics/auto-sort)$"), hold)
    page.route("**/api/stream/cancel", cancel)
    page.route("**/api/quickone", lambda r: r.fulfill(content_type="application/json", body='{"ok": true}'))
    page.goto(server["base"] + "/")
    page.wait_for_function("window.__rb && window.__rb.S && window.__rbSlow")
    rows = page.locator("#tasks .task.slow")

    # a quick request: no row, ever
    page.evaluate(ASK, ["/api/quickone", "POST"])
    page.wait_for_function("(window.__got['/api/quickone'] || '').startsWith('answered: ')")
    page.wait_for_timeout(3000)
    expect(rows).to_have_count(0)

    # waits on the AI: nothing for the first two seconds, then its name, a time that counts, and Stop
    page.evaluate(ASK, ["/api/blocks/polish", "POST"])
    page.wait_for_timeout(1500)
    expect(rows).to_have_count(0)
    row = page.locator("#tasks .task.slow[data-path='/api/blocks/polish']")
    expect(row).to_be_visible(timeout=5000)
    expect(row.locator(".t-name")).to_have_text("Polishing")
    first = row.locator(".t-state").inner_text()
    assert re.fullmatch(r"\d+ s", first), first
    page.wait_for_function("(t) => document.querySelector('#tasks .task.slow .t-state').textContent !== t", arg=first)
    assert int(row.locator(".t-state").inner_text().split()[0]) > int(first.split()[0])    # it counts: not stuck
    assert seen["/api/blocks/polish"] and len(seen["/api/blocks/polish"]) >= 16             # the request was named

    # changes something and is not the AI's: the row and the time, no Stop
    page.evaluate(ASK, ["/api/import/lookup", "POST"])
    imp = page.locator("#tasks .task.slow[data-path='/api/import/lookup']")
    # two at once: one notice that counts them, with the longest time; the rows are in its list, closed until asked
    many = page.locator("#tasks .slow-sum")
    expect(many).to_be_visible(timeout=6000)
    expect(many.locator(".t-name")).to_have_text("Working on 2 things")
    expect(many).to_have_attribute("aria-expanded", "false")
    expect(rows).to_have_count(2)
    expect(row).to_be_hidden()
    expect(imp).to_be_hidden()
    assert int(many.locator(".t-state").inner_text().split()[0]) >= int(first.split()[0])   # the longest-running one's
    assert page.locator("#tasks > *").count() == 1                                          # one thing on the screen
    many.click()
    expect(many).to_have_attribute("aria-expanded", "true")
    expect(row).to_be_visible()
    expect(imp).to_be_visible()
    box, a, b = many.bounding_box(), row.bounding_box(), imp.bounding_box()
    assert a["y"] >= box["y"] + box["height"] - 1 and b["y"] >= a["y"] + a["height"] - 1    # a list under it, in order
    expect(imp.locator(".t-name")).to_have_text("Looking it up")
    assert imp.locator(".t-stop").count() == 0 and seen["/api/import/lookup"] == ""
    # a download from a link: the server stops it too, so it is named and has a Stop
    page.evaluate(ASK, ["/api/import/url", "POST"])
    dl = page.locator("#tasks .task.slow[data-path='/api/import/url']")
    expect(dl).to_be_visible(timeout=6000)                   # the list stays open as more start
    expect(many.locator(".t-name")).to_have_text("Working on 3 things")
    expect(dl.locator(".t-name")).to_have_text("Downloading")
    dl.get_by_role("button", name="Stop").click()
    page.wait_for_function("window.__got['/api/import/url'] === 'AbortError: Stopped.'")
    assert cancelled == [seen["/api/import/url"]] and len(cancelled[0]) >= 16
    cancelled.clear()
    # only reads: Stop ends the page's wait
    page.evaluate(ASK, ["/api/slowread", "GET"])
    rd = page.locator("#tasks .task.slow[data-path='/api/slowread']")
    expect(rd).to_be_visible(timeout=6000)
    expect(rd.locator(".t-name")).to_have_text("Working")
    rd.get_by_role("button", name="Stop").click()
    page.wait_for_function("window.__got['/api/slowread'] === 'AbortError: Stopped.'")
    expect(rd).to_have_count(0)
    assert cancelled == []                                   # (nothing on the server to stop for a read)

    # Stop on the AI's: the server is told to stop that very request, the wait ends, the row goes
    row.get_by_role("button", name="Stop").click()
    page.wait_for_function("window.__got['/api/blocks/polish'] === 'AbortError: Stopped.'")
    expect(row).to_have_count(0)
    page.wait_for_function("true")
    assert cancelled == [seen["/api/blocks/polish"]], (cancelled, seen)
    expect(imp).to_be_visible()                              # the other one is still running, and says so
    expect(many).to_be_hidden()                              # alone again: shown as itself, no list

    # a request the page itself gives up on (its own signal) is stopped on the server too
    page.evaluate("""() => { window.__ctl = new AbortController();
      fetch('/api/topics/auto-sort', { method: 'POST', body: '{}', headers: { 'Content-Type': 'application/json' }, signal: window.__ctl.signal }).catch((e) => { window.__sort = e.name; }); }""")
    page.wait_for_timeout(400)
    page.evaluate("window.__ctl.abort()")
    page.wait_for_function("window.__sort === 'AbortError'")
    page.wait_for_timeout(300)
    assert cancelled[-1] == seen["/api/topics/auto-sort"] and len(cancelled) == 2

    # answered at last: its row goes
    held["/api/import/lookup"].fulfill(content_type="application/json", body='{"id": "n1"}')
    page.wait_for_function("(window.__got['/api/import/lookup'] || '').startsWith('answered: ') && window.__got['/api/import/lookup'].includes('n1')")
    expect(page.locator("#tasks .task.slow")).to_have_count(0)



def test_a_background_job_has_a_row_with_its_time_and_a_stop(ctx, server):
    """Work the server does in the background (app/cancel.py job(), tests/test_stop_jobs.py) is listed by it: the
    page shows each job, wherever you are, with how long it has run and a Stop that stops it on the server. The row
    goes when the server says the job has ended, not when Stop is pressed."""
    cancelled = []

    def cancel(route):
        cancelled.append(json.loads(route.request.post_data)["id"])
        route.fulfill(content_type="application/json", body='{"stopped": true}')
    page = ctx.new_page()
    # a job that was running before the page opened: asked for once the live stream is up
    page.route("**/api/jobs", lambda r: r.fulfill(content_type="application/json",
               body=json.dumps({"jobs": [{"id": "zot-1", "name": "Importing from Zotero", "seconds": 75}]})))
    page.route("**/api/stream/cancel", cancel)
    page.goto(server["base"] + "/")
    page.wait_for_function("window.__rb && window.__rb.S && window.__rbSlow")
    row = page.locator("#tasks .task.slow[data-path='job:zot-1']")
    expect(row).to_be_visible(timeout=10000)
    expect(row.locator(".t-name")).to_have_text("Importing from Zotero")
    first = row.locator(".t-state").inner_text()
    assert re.fullmatch(r"1 min \d\d s", first), first          # how long the job has run, not the page
    page.wait_for_function("(t) => document.querySelector('#tasks .task.slow .t-state').textContent !== t", arg=first)
    # the server says another started (the `jobs` event of the live stream carries the whole list)
    page.evaluate("window.__rbSlow.jobs([{id: 'zot-1', name: 'Importing from Zotero', seconds: 80}, {id: 'find-1', name: 'Finding papers', seconds: 0}])")
    expect(page.locator("#tasks .task.slow")).to_have_count(2)
    many = page.locator("#tasks .slow-sum")
    expect(many.locator(".t-name")).to_have_text("Working on 2 things")
    assert re.fullmatch(r"1 min \d\d s", many.locator(".t-state").inner_text())   # the longest-running job's time
    expect(row).to_be_hidden()
    if SHOTS:
        page.screenshot(path=f"{SHOTS}/working-closed.png", clip={"x": 300, "y": 0, "width": 800, "height": 260})
    many.click()
    expect(page.locator("#tasks .task.slow[data-path='job:find-1'] .t-name")).to_have_text("Finding papers")
    if SHOTS:
        page.screenshot(path=f"{SHOTS}/working-open.png", clip={"x": 300, "y": 0, "width": 800, "height": 260})
    # Stop: the server is told which job; the row stays, its Stop spent, until the server says the job is over
    row.get_by_role("button", name="Stop").click()
    page.wait_for_timeout(300)
    assert cancelled == ["zot-1"]
    expect(row).to_be_visible()
    expect(row.locator(".t-stop")).to_be_disabled()
    page.evaluate("window.__rbSlow.jobs([{id: 'find-1', name: 'Finding papers', seconds: 3}])")
    expect(row).to_have_count(0)
    expect(page.locator("#tasks .task.slow")).to_have_count(1)
    expect(many).to_be_hidden()
    expect(page.locator("#tasks .task.slow[data-path='job:find-1']")).to_be_visible()
    page.evaluate("window.__rbSlow.jobs([])")
    expect(page.locator("#tasks .task.slow")).to_have_count(0)
    expect(page.locator("#tasks > *")).to_have_count(0)


def test_stop_in_the_notice_leaves_the_chat_open(ctx, server):
    """The owner, 2026-12-18: "i clikced stop on one hanging process and the ai window closed". The notice at the
    top was not one of the places a click may land without closing the chat (static/app.js), so its Stop, and
    opening its list, closed the chat beside it."""
    held = []
    page = ctx.new_page()
    page.route(re.compile(r"/api/(blocks/polish|topics/auto-sort)$"), lambda r: held.append(r))  # never answered
    page.route("**/api/stream/cancel", lambda r: r.fulfill(content_type="application/json", body='{"stopped": true}'))
    page.goto(server["base"] + "/")
    page.wait_for_function("window.__rb && window.__rb.S && window.__rbSlow")
    page.evaluate("window.__rb.openChat()")
    chat = page.locator("#chat")
    expect(chat).to_be_visible()
    page.evaluate(ASK, ["/api/blocks/polish", "POST"])
    page.evaluate(ASK, ["/api/topics/auto-sort", "POST"])
    summary = page.locator("#tasks .slow-sum")
    expect(summary).to_be_visible(timeout=8000)
    summary.click()                                   # opening the list
    expect(chat).to_be_visible()
    rows = page.locator("#tasks .task.slow", has_text=re.compile(r"^(Polishing|Sorting)"))  # the two asked for here
    expect(rows).to_have_count(2)
    rows.first.locator(".t-stop").click()             # Stop on one of them
    expect(rows).to_have_count(1)
    expect(chat).to_be_visible()
    rows.first.locator(".t-stop").click()             # the last one: the notice goes, the chat stays
    expect(rows).to_have_count(0)
    page.wait_for_timeout(300)
    expect(chat).to_be_visible()
