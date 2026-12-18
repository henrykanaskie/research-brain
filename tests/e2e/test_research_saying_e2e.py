"""Research mode: a line the agent writes before a step ("I'll look for ...") is shown as what it is doing, under its
steps, and never as the start of the answer (static/research.js). The owner, 2026-12-17: "sometimes the ai starts
responding but then cuts off and gives another response": that line was written into the answer and wiped when the
step began. The stream is fed by hand here, an event at a time.

Run:  python -m pytest -q tests/e2e/test_research_saying_e2e.py
"""
from __future__ import annotations

import pytest

pytest.importorskip("playwright.sync_api")
from playwright.sync_api import expect  # noqa: E402

from test_e2e import open_app  # noqa: E402

# the research stream, an event at a time: window.__feed(event, data), window.__feed() ends it
FEED = """() => {
  const real = window.fetch;
  window.fetch = (url, opt) => {
    if (!String(url).endsWith('/api/research/stream')) return real(url, opt);
    const enc = new TextEncoder();
    const body = new ReadableStream({ start(c) {
      window.__feed = (ev, d) => (ev ? c.enqueue(enc.encode(`event: ${ev}\\ndata: ${JSON.stringify(d)}\\n\\n`)) : c.close());
    } });
    return Promise.resolve(new Response(body, { status: 200, headers: { 'Content-Type': 'text/event-stream' } }));
  };
}"""

ANSWER = ("The breathing mode is an ionisation instability of the discharge near 20 kHz.\n\n"
          "It follows a predator and prey cycle between the neutrals and the plasma.")


def test_a_line_before_a_step_is_not_written_into_the_answer(ctx, server):
    page = open_app(ctx, server)
    page.locator("#btn-chat").click()
    page.evaluate(FEED)
    page.evaluate("window.__rbResearch.setMode('research')")
    page.locator("#chat-input").fill("What is the breathing mode?")
    page.locator("#chat-input").press("Enter")
    page.wait_for_function("typeof window.__feed === 'function'")
    msg = page.locator("#chat-log .msg.assistant").last
    saying, live = msg.locator(".rs-saying"), msg.locator(".rs-live")

    # what it says before a step: under the steps, and no answer is being written
    page.evaluate("window.__feed('delta', { text: 'I will look for the breathing ' })")
    page.evaluate("window.__feed('delta', { text: 'mode measurements.' })")
    expect(saying).to_have_text("I will look for the breathing mode measurements.")
    expect(live).to_have_count(0)
    expect(msg.locator(".think-lbl")).to_contain_text("researching")
    # the step begins: the line was never an answer, so nothing of an answer is taken away
    page.evaluate("window.__feed('reset', {})")
    page.evaluate("window.__feed('step', { id: 's1', label: 'Searching: breathing mode', tool: 'search', ids: [], status: 'running' })")
    expect(live).to_have_count(0)
    # the answer itself is written as it arrives
    page.evaluate("(t) => window.__feed('delta', { text: t })", ANSWER)
    expect(live).to_contain_text("predator and prey")
    expect(saying).to_have_count(0)
    page.evaluate("(t) => { window.__feed('done', { answer: t, sources: [], passages: [], steps: [], timing: {}, ended: 'end' }); window.__feed(); }", ANSWER)
    expect(msg.locator(".msg-body").last).to_contain_text("predator and prey")
    expect(page.locator("#chat-log .rs-saying")).to_have_count(0)
    assert not page.errors


def test_a_short_answer_with_no_step_after_it_is_still_shown(ctx, server):
    page = open_app(ctx, server)
    page.locator("#btn-chat").click()
    page.evaluate(FEED)
    page.evaluate("window.__rbResearch.setMode('research')")
    page.locator("#chat-input").fill("Is it near 20 kHz?")
    page.locator("#chat-input").press("Enter")
    page.wait_for_function("typeof window.__feed === 'function'")
    page.evaluate("window.__feed('delta', { text: 'Yes, near 20 kHz.' })")
    page.evaluate("window.__feed('done', { answer: 'Yes, near 20 kHz.', sources: [], passages: [], steps: [], timing: {}, ended: 'end' }); window.__feed()")
    expect(page.locator("#chat-log .msg.assistant").last.locator(".msg-body").last).to_have_text("Yes, near 20 kHz.")
    assert not page.errors
