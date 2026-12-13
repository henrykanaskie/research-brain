"""Agent Video Studio (static/videostudio.js) carries on with its window closed: "Run in background" closes the
window while the render goes on, and the page says when the video is ready, with a way back to it. The render
itself is the server's (app/agent_video.py), so here its status answers are stood in for. With a paper open, the
video can be about that paper: its id goes with the request."""
from __future__ import annotations


import re

import pytest

pytest.importorskip("playwright.sync_api")
from playwright.sync_api import expect  # noqa: E402


def _status(**job):
    base = {"running": False, "done": False, "stage": "", "elapsed": 0, "error": "", "log": [], "url": "", "vid": ""}
    return {"enabled": True, "active_agent": "claude", "active_name": "Claude Code", "supported": True,
            "supported_backends": ["claude"], "model": "opus", "job": {**base, **job}}


def test_a_render_goes_on_in_the_background_and_says_when_it_is_ready(ctx, server):
    now = {"s": _status()}
    ctx.route("**/api/video/studio/status", lambda r: r.fulfill(json=now["s"]))

    def render(r):
        now["s"] = _status(running=True, stage="Writing the scene", elapsed=1)
        r.fulfill(json=now["s"])
    ctx.route("**/api/video/studio/render", render)

    page = ctx.new_page()
    page.goto(server["base"])
    page.wait_for_function("!!window.__rbVideoStudio")
    page.evaluate("window.__rbVideoStudio.open('A bouncing ball')")
    sheet = page.get_by_role("dialog", name="Agent Video Studio")
    background = sheet.get_by_role("button", name="Run in background")
    expect(background).to_be_hidden()  # nothing is rendering yet
    sheet.get_by_role("button", name="Generate video").click()
    background.click()
    expect(sheet).to_be_hidden()
    expect(page.locator("#toasts")).to_contain_text("rendering in the background")

    now["s"] = _status(done=True, stage="Ready", elapsed=42, url="/api/manim/video/abc.mp4", vid="abc")
    ready = page.locator("#toasts .toast", has_text="Your video is ready.")
    expect(ready).to_be_visible()
    ready.get_by_role("button", name="Open").click()
    expect(sheet).to_be_visible()
    expect(sheet.locator("video")).to_have_attribute("src", "/api/manim/video/abc.mp4")


def test_with_a_paper_open_the_video_is_about_that_paper(ctx, server):
    sent = []
    ctx.route("**/api/video/studio/status", lambda r: r.fulfill(json=_status()))

    def render(r):
        sent.append(r.request.post_data_json)
        r.fulfill(json=_status(running=True, stage="Reading the paper"))
    ctx.route("**/api/video/studio/render", render)

    page = ctx.new_page()
    page.goto(server["base"])
    page.wait_for_function("!!window.__rbVideoStudio && !!window.__rb")
    sheet = page.get_by_role("dialog", name="Agent Video Studio")
    about = sheet.get_by_role("checkbox", name="Make it about this paper: Attention Is All You Need")

    page.evaluate("window.__rbVideoStudio.open()")  # no paper open: nothing to be about
    expect(sheet.get_by_role("checkbox")).to_have_count(1)
    expect(sheet.locator("#vs-prompt")).to_have_value("")
    page.keyboard.press("Escape")

    page.evaluate("window.__rb.S.cur = { id: 'p1', type: 'paper', title: 'Attention Is All You Need' }; window.__rbVideoStudio.open()")
    expect(about).to_be_checked()
    expect(sheet.locator("#vs-prompt")).to_have_value(re.compile("Explain what this paper is about"))
    sheet.get_by_role("button", name="Generate video").click()
    expect(sheet.get_by_role("button", name="Run in background")).to_be_visible()
    assert sent[-1]["paper"] == "p1" and "what this paper is about" in sent[-1]["prompt"]

    about.uncheck()  # the same window, a video of your own
    expect(sheet.locator("#vs-prompt")).to_have_value("")
