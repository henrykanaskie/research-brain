"""The chat's mic with Whisper dictation (static/app.js, static/voice.js dictate): each phrase is written in at the
cursor as it arrives, a phrase that carries on the sentence takes back the full stop Whisper put before it, Esc
stops and what was still being said is written in; without Whisper set up it offers to set it up.
The microphone and Whisper are replaced by a stand-in, so this checks the page's side only.

Run:  python -m pytest -q tests/e2e/test_dictation_e2e.py
"""
from __future__ import annotations

import re

import pytest

pytest.importorskip("playwright.sync_api")
from playwright.sync_api import expect  # noqa: E402

FAKE = """
window.__fakeDictate = (level) => {
  const d = window.__rbVoice.dictate;
  const fake = { level, setup: { state: level === 'accurate' ? 'ready' : 'missing', size_mb: 600 }, started: 0, stopped: 0, cb: null, befores: [],
    async start(cb) { this.cb = cb; this.started++; cb.onState('listening'); return null; },
    say(t) { this.befores.push(this.cb.before()); this.cb.onText(t); },
    async stop() { this.stopped++; this.say('That is all.'); },
    install() { window.__installed = true; } };
  Object.defineProperty(window.__rbVoice, 'dictate', { value: fake, configurable: true });
  return d;
};
"""


def _open(ctx, server):
    page = ctx.new_page()
    page.goto(server["base"] + "/")
    page.wait_for_function("window.__rb && window.__rb.S && window.__rbVoice")
    page.evaluate(FAKE)
    page.locator("#btn-chat").click()
    expect(page.locator("#chat")).to_be_visible()
    return page


def test_whisper_dictation_writes_each_phrase_in_and_esc_stops(ctx, server):
    page = _open(ctx, server)
    page.evaluate("window.__fakeDictate('accurate')")
    ta = page.locator("#chat-input")
    ta.fill("Question:")
    mic = page.locator("#btn-chat-mic")
    expect(mic).to_be_visible()
    mic.click()
    page.wait_for_function("window.__rbVoice.dictate.started === 1")
    expect(mic).to_have_attribute("aria-pressed", "true")
    assert "rec" in mic.get_attribute("class")
    page.evaluate("window.__rbVoice.dictate.say('We measured the breathing mode.')")
    page.evaluate("window.__rbVoice.dictate.say('near 20 kHz.')")
    expect(ta).to_have_value("Question: We measured the breathing mode near 20 kHz.")
    # each phrase is prompted with the box up to where it goes
    assert page.evaluate("window.__rbVoice.dictate.befores") == ["Question:", "Question: We measured the breathing mode."]
    ta.press("Escape")
    page.wait_for_function("window.__rbVoice.dictate.stopped === 1")
    expect(ta).to_have_value("Question: We measured the breathing mode near 20 kHz. That is all.")
    expect(mic).to_have_attribute("aria-pressed", "false")
    assert "rec" not in mic.get_attribute("class")
    expect(page.locator("#chat")).to_be_visible()  # Esc stopped dictation, it didn't close the chat


def test_without_whisper_the_mic_offers_to_set_it_up(ctx, server):
    page = _open(ctx, server)
    page.evaluate("sessionStorage.removeItem('rb.dictateOffer'); window.__fakeDictate('')")
    page.locator("#btn-chat-mic").click()
    offer = page.get_by_role("button", name="Set up accurate dictation (600 MB)")
    expect(offer).to_be_visible()
    offer.click()
    page.wait_for_function("window.__installed === true")
    assert page.evaluate("window.__rbVoice.dictate.started") == 0  # no Whisper yet: nothing recorded by it


def test_with_only_voice_modes_whisper_the_mic_dictates_and_offers_the_accurate_model(ctx, server):
    """The owner, 2026-12-17: "i don't see the dictation improvement". Their computer had voice mode's base.en, and
    the larger model was offered only with no Whisper at all, so it was never offered there."""
    page = _open(ctx, server)
    page.evaluate("sessionStorage.removeItem('rb.dictateOffer'); window.__fakeDictate('basic')")
    page.locator("#btn-chat-mic").click()
    page.wait_for_function("window.__rbVoice.dictate.started === 1")  # it dictates with what it has
    offer = page.get_by_role("button", name="Set up accurate dictation (600 MB)")
    expect(offer).to_be_visible()
    offer.click()
    page.wait_for_function("window.__installed === true")


def test_sending_while_dictating_keeps_what_you_were_still_saying(ctx, server):
    """Enter while Whisper is still writing out your last words: they go with the question, not into the
    emptied box afterwards (nor dropped)."""
    import json
    import urllib.request
    req = urllib.request.Request(server["base"] + "/api/notes", method="POST", headers={"Content-Type": "application/json"},
                                 data=json.dumps({"type": "note", "title": "Hall thrusters", "body": "Breathing mode."}).encode())
    urllib.request.urlopen(req, timeout=30).close()  # the chat answers from the library
    page = _open(ctx, server)
    page.evaluate("localStorage.setItem('rb.chatMode', JSON.stringify('quick'))")
    page.evaluate("window.__fakeDictate('accurate')")
    # the last phrase takes a moment to be written out, as Whisper does
    page.evaluate("""() => { const d = window.__rbVoice.dictate;
      d.stop = async function () { this.stopped++; await new Promise((r) => setTimeout(r, 400)); this.say('at 20 kHz?'); }; }""")
    ta = page.locator("#chat-input")
    page.locator("#btn-chat-mic").click()
    page.wait_for_function("window.__rbVoice.dictate.started === 1")
    page.evaluate("window.__rbVoice.dictate.say('Why does the breathing mode oscillate')")
    ta.press("Enter")
    page.wait_for_function("window.__rb.S.chat.some((m) => m.role === 'user')", timeout=5000)
    asked = page.evaluate("window.__rb.S.chat.filter((m) => m.role === 'user').map((m) => m.content)")
    assert asked == ["Why does the breathing mode oscillate at 20 kHz?"]
    page.wait_for_function("() => !window.__rb.S.chatBusy", timeout=20000)
    expect(ta).to_have_value("")  # nothing lands in the box afterwards
    assert page.evaluate("window.__rbVoice.dictate.stopped") == 1
    expect(page.locator("#btn-chat-mic")).to_have_attribute("aria-pressed", "false")


def test_with_the_accurate_model_set_up_the_mic_says_so_once(ctx, server):
    """The owner, 2026-12-18, with the larger model installed and in use: "i still don't see where i can get the
    better dictation". Nothing on the screen said it was on."""
    page = _open(ctx, server)
    page.evaluate("sessionStorage.removeItem('rb.dictateOffer'); window.__fakeDictate('accurate')")
    page.locator("#btn-chat-mic").click()
    said = page.locator(".toast", has_text="Accurate dictation is on: Whisper")
    expect(said).to_be_visible()
    expect(page.get_by_role("button", name=re.compile("Set up accurate dictation"))).to_have_count(0)
    page.keyboard.press("Escape")
