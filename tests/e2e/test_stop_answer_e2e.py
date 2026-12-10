"""Stop: while an answer is written the send button is Stop (same place and size, a square, "Stop (Esc)"), and it or
Esc in the chat box ends the answer within about a second. What was written stays, marked Stopped (and saved
so), the agent's process is killed (a live session is interrupted and answers the next question), and the next
question works. For the General chat, the library chat and Research.

The agent is tests/fake_claude_cli.py as the `claude` CLI (RB_CLAUDE_BIN): a real process that writes slowly and
notes its pid, each turn and any interrupt in FAKECLI_LOG. No AI, no network, a scratch library.

Run:  python -m pytest -q tests/e2e/test_stop_answer_e2e.py
"""
from __future__ import annotations

import base64
import json
import os
import subprocess
import time
import urllib.request
from pathlib import Path

import pytest

pytest.importorskip("playwright.sync_api")
from playwright.sync_api import expect  # noqa: E402

from rb_testserver import run_server  # noqa: E402

FAKE = Path(__file__).resolve().parent.parent / "fake_claude_cli.py"
pytestmark = pytest.mark.skipif(os.name != "posix", reason="the fake CLI is started through its #! line")


@pytest.fixture(scope="module")
def server(tmp_path_factory):
    root = tmp_path_factory.mktemp("stop")
    log = root / "cli.log"
    env = {"RB_FAKE_CLAUDE": "", "RB_CLAUDE_BIN": str(FAKE), "FAKECLI_LOG": str(log), "FAKECLI_DELAY": "0.08",
           "RB_AGENT": "claude", "RB_WATCH": "0", "RB_CITES_ON_IMPORT": "0", "RB_RESEARCH_LOOP": "native"}
    with run_server(root / "vault", env=env, log_path=root / "server.log") as s:
        req = urllib.request.Request(s.base + "/api/notes", method="POST", headers={"Content-Type": "application/json"},
                                     data=json.dumps({"type": "note", "title": "Hall thrusters", "body": "Breathing mode."}).encode())
        urllib.request.urlopen(req, timeout=30).close()  # the library chat and Research need something to read
        yield {"base": s.base, "vault": root / "vault", "log": log, "srv": s}


def _events(log: Path) -> list[dict]:
    try:
        return [json.loads(x) for x in log.read_text(encoding="utf-8").splitlines() if x.strip()]
    except OSError:
        return []


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    st = subprocess.run(["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True).stdout.strip()
    return bool(st) and not st.startswith("Z")  # a zombie (never reaped) counts as left behind: it fails below


def _story(server, n0):
    """What the agent processes and the server did since n0, for a failure message: which processes started (live
    or not), each turn's start, the stops, and the server's lines about live chat."""
    t0 = None
    out = []
    for e in _events(server["log"])[n0:]:
        t0 = t0 or e.get("t", 0)
        out.append(f"{e.get('t', 0) - t0:7.3f} {e['pid']} {e['event']} " + " ".join(
            f"{k}={str(v)[:60]!r}" for k, v in e.items() if k not in ("pid", "event", "t")))
    log = [x for x in server["srv"].log().splitlines() if "live" in x or "session" in x or "stopp" in x]
    return "\n".join(out + ["server:"] + log[-20:])


def _wait(cond, timeout=10.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if cond():
            return True
        time.sleep(0.05)
    return False


def _b64(s: str) -> str:
    return base64.urlsafe_b64encode(s.encode()).decode().rstrip("=")


def _open(ctx, server, mode):
    page = ctx.new_page()
    page.errors = []
    page.on("pageerror", lambda e: page.errors.append(str(e)))
    page.add_init_script(f"localStorage.setItem('rb.chatMode', JSON.stringify({json.dumps('research' if mode == 'research' else 'quick')}))")
    page.goto(server["base"] + "/")
    page.wait_for_function("window.__rb && window.__rb.S")
    page.locator("#btn-chat").click()
    expect(page.locator("#chat")).to_be_visible()
    scope = "general" if mode == "general" else "library"
    page.evaluate(f"document.querySelector('.chat-modes button[data-mode={scope}]').click()")
    page.wait_for_function(f"!!document.querySelector('.chat-modes button[data-mode={scope}].on')")
    page.evaluate("() => { window.__rb.S.chat = []; window.__rb.renderChat(); }")
    return page


def _stop_mid_answer(page, server, how):
    """Ask a slow question, stop it once it is being written; (seconds the stop took, the agent pid, the text)."""
    send = page.locator("#btn-chat-send")
    before = None
    for _ in range(40):  # the chat slides in and its bar is fitted: measure once it holds still
        page.wait_for_timeout(100)
        box = send.bounding_box()
        if box == before:
            break
        before = box
    n0 = len(_events(server["log"]))
    page.locator("#chat-input").fill("FAKE-SLOW tell me everything about it")
    page.locator("#chat-input").press("Enter")
    # being written: the send button is Stop, in the same place and size
    page.wait_for_function("""(() => { const m = window.__rb.S.chat[window.__rb.S.chat.length - 1];
        const t = (m && (m.live || '')) || ''; return window.__rb.S.chatBusy && t.split('word').length > 6; })()""", timeout=30_000)
    expect(send).to_have_class(__import__("re").compile(r"\bstop\b"))
    assert send.get_attribute("title") == "Stop (Esc)"
    assert send.get_attribute("aria-label") == "Stop the answer"
    assert send.locator("svg rect").count() == 1  # a square
    after = send.bounding_box()
    assert abs(after["x"] - before["x"]) < 1 and abs(after["width"] - before["width"]) < 1 and abs(after["height"] - before["height"]) < 1
    turn = next(e for e in _events(server["log"])[n0:] if e["event"] == "turn")
    t0 = time.monotonic()
    if how == "esc":
        page.locator("#chat-input").focus()
        page.keyboard.press("Escape")
    else:
        send.click()
    page.wait_for_function("!window.__rb.S.chatBusy", timeout=5_000)
    took = time.monotonic() - t0
    text = page.evaluate("window.__rb.S.chat[window.__rb.S.chat.length - 1].content")
    return took, turn["pid"], text


def _check_stopped(page, text, took):
    assert took < 1.5, f"the stop took {took:.2f} s"
    assert text.startswith("word0 word1") and "word399" not in text
    last = page.locator("#chat-log .msg.assistant").last
    expect(last).to_have_class(__import__("re").compile(r"\bstopped\b"))
    expect(last.locator(".msg-stopped")).to_have_text("Stopped")
    page.wait_for_timeout(600)  # nothing more arrives
    assert page.evaluate("window.__rb.S.chat[window.__rb.S.chat.length - 1].content") == text
    send = page.locator("#btn-chat-send")
    expect(send).not_to_have_class(__import__("re").compile(r"\bstop\b"))
    assert send.get_attribute("aria-label") == "Ask"


def _next_question_works(page, want="All done, in full."):
    page.locator("#chat-input").fill(f"FAKE-ANSWER:{_b64(want)} next one")
    page.locator("#chat-input").press("Enter")
    page.wait_for_function(f"""(() => {{ const m = window.__rb.S.chat[window.__rb.S.chat.length - 1];
        return !window.__rb.S.chatBusy && m.role === 'assistant' && (m.content || '').includes({json.dumps(want)}); }})()""", timeout=30_000)
    assert not page.evaluate("window.__rb.S.chat[window.__rb.S.chat.length - 1].stopped")


def test_stop_a_general_answer(ctx, server):
    page = _open(ctx, server, "general")
    took, pid, text = _stop_mid_answer(page, server, "button")
    _check_stopped(page, text, took)
    assert _wait(lambda: not _alive(pid), 3), "the agent process is still running"
    _next_question_works(page)
    # Esc in the chat box stops it too
    took, pid2, text2 = _stop_mid_answer(page, server, "esc")
    _check_stopped(page, text2, took)
    assert pid2 != pid and _wait(lambda: not _alive(pid2), 3)
    # saved as an answer, marked stopped; shown so after a reload
    saved = json.loads(urllib.request.urlopen(server["base"] + "/api/chats/general", timeout=10).read())["messages"]
    assert saved[1]["content"] == text and saved[1].get("stopped") is True
    errors = list(page.errors)
    page.reload()
    page.wait_for_function("window.__rb && window.__rb.S")
    page.locator("#btn-chat").click()
    page.evaluate("document.querySelector('.chat-modes button[data-mode=general]').click()")
    page.wait_for_function("window.__rb.S.chat.length === 6")
    expect(page.locator("#chat-log .msg.assistant.stopped .msg-stopped")).to_have_count(2)
    assert not errors and not page.errors, errors + page.errors


def test_stop_a_library_answer_keeps_the_live_session(ctx, server):
    page = _open(ctx, server, "library")
    n0 = len(_events(server["log"]))
    took, pid, text = _stop_mid_answer(page, server, "esc")
    _check_stopped(page, text, took)
    # the live session was interrupted, not killed: the same process answers the next question
    assert _wait(lambda: any(e["event"] == "interrupt" and e["pid"] == pid for e in _events(server["log"])[n0:]), 3)
    assert _alive(pid)
    _next_question_works(page)
    turns = [e["pid"] for e in _events(server["log"])[n0:] if e["event"] == "turn"]
    assert turns == [pid, pid], f"turns by {turns}, not all by {pid}:\n{_story(server, n0)}"
    took, pid2, text2 = _stop_mid_answer(page, server, "button")
    _check_stopped(page, text2, took)
    assert pid2 == pid and _alive(pid)
    assert not page.errors, page.errors


def test_stop_research(ctx, server):
    page = _open(ctx, server, "research")
    took, pid, text = _stop_mid_answer(page, server, "button")
    _check_stopped(page, text, took)
    assert _wait(lambda: not _alive(pid), 3), "the research agent is still running"
    starts = [e for e in _events(server["log"]) if e["event"] == "start"]
    time.sleep(1.0)
    assert [e for e in _events(server["log"]) if e["event"] == "start"] == starts  # no finishing round after the stop
    _next_question_works(page)
    assert not page.errors, page.errors
