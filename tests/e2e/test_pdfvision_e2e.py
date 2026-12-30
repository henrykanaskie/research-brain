"""The AI seeing a library paper's figures, in the page (app/pdfvision.py, static/pdfvision.js): asking about
"Figure 1" sends its picture (fake Claude says how many images it saw) and the answer's footer says what was shown;
asking how well the chart in the last answer reproduces Figure 1 sends that chart too, as image 1, and your
message shows it.

Run:  python -m pytest -q tests/e2e/test_pdfvision_e2e.py
"""
from __future__ import annotations

import json
import sys
import urllib.request
from pathlib import Path

import pytest

pytest.importorskip("playwright.sync_api")
pytest.importorskip("reportlab")
from playwright.sync_api import sync_playwright  # noqa: E402

from rb_testserver import run_server  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from pdfvision_fixture import make_paper  # noqa: E402

ENGINES = ["chromium", "webkit"]
CHART = ('{"kind": "bar", "title": "Thrust by power", "x": "power", "y": "thrust", "data": [{"power": "1 kW", "thrust": 60},'
         ' {"power": "2 kW", "thrust": 110}, {"power": "3 kW", "thrust": 150}, {"power": "4 kW", "thrust": 190}]}')


@pytest.fixture(scope="module")
def srv(tmp_path_factory):
    root = tmp_path_factory.mktemp("vision")
    with run_server(root / "vault", env={"RB_WATCH": "0", "RB_CITES_ON_IMPORT": "0"}) as s:
        req = urllib.request.Request(s.base + "/api/notes", method="POST", headers={"Content-Type": "application/json"},
                                     data=json.dumps({"type": "paper", "title": "Flow pulsing in Hall thrusters",
                                                      "abstract": "Thrust rises with discharge power."}).encode())
        with urllib.request.urlopen(req, timeout=30) as r:
            nid = json.loads(r.read())["id"]
        pdf = make_paper(root / "paper.pdf")
        import requests
        r = requests.post(s.base + f"/api/notes/{nid}/pdf", files={"file": ("paper.pdf", pdf.read_bytes(), "application/pdf")}, timeout=60)
        assert r.ok, r.text
        s.nid = nid
        # a scan of it (pictures only, no text layer), as a second paper
        req = urllib.request.Request(s.base + "/api/notes", method="POST", headers={"Content-Type": "application/json"},
                                     data=json.dumps({"type": "paper", "title": "Bench notebook scan",
                                                      "abstract": "Photographed pages."}).encode())
        with urllib.request.urlopen(req, timeout=30) as r2:
            s.scan = json.loads(r2.read())["id"]
        from pdfvision_fixture import make_scan
        r = requests.post(s.base + f"/api/notes/{s.scan}/pdf",
                          files={"file": ("scan.pdf", make_scan(root / "scan.pdf").read_bytes(), "application/pdf")}, timeout=60)
        assert r.ok, r.text
        # a third paper with a long title, named in questions by only part of it
        req = urllib.request.Request(s.base + "/api/notes", method="POST", headers={"Content-Type": "application/json"},
                                     data=json.dumps({"type": "paper", "title": "Gradient drift instability in partially magnetized plasmas",
                                                      "abstract": "Azimuthal waves in crossed fields."}).encode())
        with urllib.request.urlopen(req, timeout=30) as r3:
            s.gdi = json.loads(r3.read())["id"]
        r = requests.post(s.base + f"/api/notes/{s.gdi}/pdf",
                          files={"file": ("gdi.pdf", make_paper(root / "gdi.pdf").read_bytes(), "application/pdf")}, timeout=60)
        assert r.ok, r.text
        yield s


def _wait(page, expr, timeout=20000):
    """Polls (WebKit refuses wait_for_function's eval under the app's CSP)."""
    for _ in range(timeout // 100):
        if page.evaluate(expr):
            return True
        page.wait_for_timeout(100)
    return False


def _open(pw, engine, srv):
    try:
        b = getattr(pw, engine).launch()
    except Exception as e:  # noqa: BLE001
        pytest.skip(f"no {engine} for Playwright: {str(e).splitlines()[0]}")
    page = b.new_context(viewport={"width": 1400, "height": 900}, service_workers="block").new_page()
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(srv.base + "/")
    assert _wait(page, "!!(window.__rb && window.__rb.S && window.__rbVision && window.RBFigExport)", 30000)
    page.locator("#btn-chat").click()
    return b, page, errors


def _ask(page, q):
    n = page.evaluate("window.__rb.S.chat.length")
    page.locator("#chat-input").fill(q)
    page.locator("#chat-input").press("Enter")
    assert _wait(page, f"(() => {{ const m = window.__rb.S.chat; const a = m[m.length - 1]; return m.length >= {n + 2} && a && a.role === 'assistant' && !a.pending && typeof a.content === 'string' && a.content.length > 0; }})()", 30000)
    return page.evaluate("window.__rb.S.chat[window.__rb.S.chat.length - 1]")


@pytest.mark.parametrize("engine", ENGINES)
def test_asking_about_a_figure_shows_it_to_the_ai(srv, engine):
    with sync_playwright() as pw:
        b, page, errors = _open(pw, engine, srv)
        a = _ask(page, "What does Figure 1 of Flow pulsing in Hall thrusters show?")
        assert "saw 2 images" in a["content"], a["content"]
        assert [v["label"] for v in a["views"]] == ["Figure 1", "Figure 1"]
        foot = page.locator("#chat-log .msg.assistant").last.locator(".vision-views")
        assert foot.count() == 1
        txt = foot.inner_text()
        assert "Shown to the AI" in txt and "Figure 1" in txt and "p. 2" in txt
        assert foot.locator("a.vision-view").first.get_attribute("href") == f"/viewer/{srv.nid}#page=2"
        b.close()
    assert not errors, errors


@pytest.mark.parametrize("engine", ENGINES)
def test_a_comparison_sends_your_chart_and_the_papers_figure(srv, engine):
    msgs = [{"role": "user", "content": "Plot thrust by power"},
            {"role": "assistant", "content": "Here it is.\n\n```chart\n" + CHART + "\n```"}]
    with sync_playwright() as pw:
        b, page, errors = _open(pw, engine, srv)
        page.evaluate("(m) => { window.__rb.S.chat = m; window.__rb.renderChat(); }", msgs)
        assert _wait(page, "document.querySelectorAll('#chat-log .md-visual-chart svg').length >= 1", 30000)
        a = _ask(page, "How well does your chart reproduce Figure 1 of Flow pulsing in Hall thrusters?")
        assert "saw 3 images" in a["content"], a["content"]  # your chart, then the paper's figure and its page
        user = page.evaluate("window.__rb.S.chat[window.__rb.S.chat.length - 2]")
        assert len(user.get("images") or []) == 1 and user["images"][0].startswith("data:image/png;base64,")
        b.close()
    assert not errors, errors


@pytest.mark.parametrize("engine", ENGINES)
def test_the_ai_asking_to_see_a_page_gets_it_once(srv, engine):
    import base64
    ans = "I need to see the plot first.\n[[show: Flow pulsing in Hall thrusters p. 2]]"
    q = "Is the trend linear? FAKE-ANSWER:" + base64.b64encode(ans.encode()).decode()
    with sync_playwright() as pw:
        b, page, errors = _open(pw, engine, srv)
        page.wait_for_timeout(500)  # the saved chat from the tests before has loaded: start from an empty one
        page.evaluate("() => { window.__rb.S.chat = []; window.__rb.renderChat(); }")
        n = 0
        page.locator("#chat-input").fill(q)
        page.locator("#chat-input").press("Enter")
        # the answer, then a round of the same answer with the page (never a message of yours): 2 messages, the
        # answer written from 1 image, with a note of what it looked at
        assert _wait(page, f"(() => {{ const m = window.__rb.S.chat; const a = m[m.length - 1]; return !window.__rb.S.chatBusy && m.length === {n + 2} && a.role === 'assistant' && !a.pending && (a.content || '').includes('saw 1 image'); }})()", 30000), \
            page.evaluate("window.__rb.S.chat.map((m) => m.role + ': ' + (m.content || '').slice(0, 60))")
        page.wait_for_timeout(800)
        chat = page.evaluate("window.__rb.S.chat")
        shown = page.locator("#chat-log").inner_text()
        notes = page.locator("#chat-log .msg-note").all_inner_texts()
        b.close()
    assert len(chat) == n + 2, [m["content"][:60] for m in chat]  # once: no loop, no follow-up message
    answer = chat[n + 1]
    assert "saw 1 image" in answer["content"] and answer["views"][0]["page"] == 2
    assert "asked to see" not in shown and "[[show" not in shown
    assert len(notes) == 1 and notes[0].startswith("Looked at page 2 of"), notes
    assert not errors, errors


@pytest.mark.parametrize("engine", ENGINES)
def test_the_viewers_ask_says_what_was_shown(srv, engine):
    with sync_playwright() as pw:
        try:
            b = getattr(pw, engine).launch()
        except Exception as e:  # noqa: BLE001
            pytest.skip(f"no {engine} for Playwright: {str(e).splitlines()[0]}")
        page = b.new_context(viewport={"width": 1400, "height": 900}, service_workers="block").new_page()
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(srv.base + f"/viewer/{srv.nid}")
        assert _wait(page, "!!window.__rbVision && !!document.querySelector('#tabAsk')", 30000)
        page.click("#tabAsk")
        page.fill("#askInput", "What does Figure 1 show?")
        page.click("#askSend")
        assert _wait(page, "!!document.querySelector('#askLog .am.ai .vision-views')", 30000)
        foot = page.locator("#askLog .am.ai .vision-views").last
        txt = foot.inner_text()
        assert "Shown to the AI" in txt and "Figure 1" in txt
        assert foot.locator("a.vision-view").first.get_attribute("href") == f"/viewer/{srv.nid}#page=2"
        assert "saw 2 images" in page.locator("#askLog .am.ai .txt").last.inner_text()
        # kept with the thread: still there after a reload
        page.reload()
        assert _wait(page, "!!document.querySelector('#tabAsk')", 30000)
        page.click("#tabAsk")
        assert _wait(page, "!!document.querySelector('#askLog .am.ai .vision-views')", 10000)
        b.close()
    assert not errors, errors


def _general(page):
    # a fresh General conversation on the server too: an earlier test's saved one (about another paper) could load
    # after the page was cleared, and the question was read off that old answer on a slower machine
    page.evaluate("() => fetch('/api/chats/general', {method: 'PUT', headers: {'Content-Type': 'application/json'},"
                  " body: JSON.stringify({messages: []})})")
    page.evaluate("RB.commands.run('chat.general')")
    assert _wait(page, "!!document.querySelector('.chat-modes button[data-mode=general].on')", 10000)
    page.evaluate("() => { window.__rb.S.chat = []; window.__rb.renderChat(); }")


@pytest.mark.parametrize("engine", ENGINES)
def test_the_general_chat_shows_the_figure_of_a_paper_named_by_part_of_its_title(srv, engine):
    """Library context found the paper from part of its title (its passages arrived) but its figures weren't sent:
    the figures now come from the same resolution."""
    with sync_playwright() as pw:
        b, page, errors = _open(pw, engine, srv)
        _general(page)
        a = _ask(page, "What does Figure 1 of the gradient drift instability paper show?")
        assert "saw 2 images" in a["content"], a["content"]
        assert a["views"] and a["views"][0]["paper"] == srv.gdi, a.get("views")
        assert page.locator("#chat-log .msg.assistant").last.locator(".vision-views").count() == 1
        b.close()
    assert not errors, errors


@pytest.mark.parametrize("engine", ENGINES)
def test_the_general_chat_shows_a_named_papers_figure(srv, engine):
    with sync_playwright() as pw:
        b, page, errors = _open(pw, engine, srv)
        _general(page)
        a = _ask(page, "What does Figure 1 of the flow pulsing Hall thrusters paper show?")
        assert "saw 2 images" in a["content"], a["content"]
        assert a["views"][0]["paper"] == srv.nid
        assert page.locator("#chat-log .msg.assistant").last.locator(".vision-views").count() == 1
        b.close()
    assert not errors, errors


@pytest.mark.parametrize("engine", ENGINES)
def test_a_scanned_papers_figure_is_found_by_position(srv, engine):
    with sync_playwright() as pw:
        b, page, errors = _open(pw, engine, srv)
        _general(page)
        a = _ask(page, "What does Figure 1 of the bench notebook scan show?")
        assert "saw 2 images" in a["content"], a["content"]
        assert a["views"][0] == {"paper": srv.scan, "title": "Bench notebook scan", "page": 2, "label": "Figure 1", "crop": True}
        b.close()
    assert not errors, errors


@pytest.mark.parametrize("engine", ENGINES)
def test_a_remembered_conversation_arriving_mid_send_does_not_take_over(srv, engine):
    """Opening General loads its remembered conversation in the background. sendChat checks a few things (a style
    phrase, a slide request, a figure to compare) before it shows your question; the remembered conversation landing
    in that moment replaced the chat, and your question went on after it (a CI flake: the old answer was read as
    the new one, then the real one started)."""
    import json as _json
    import urllib.request as _u
    old = [{"role": "user", "content": "An old question"}, {"role": "assistant", "content": "An old answer."}]
    _u.urlopen(_u.Request(srv.base + "/api/chats/general", method="PUT", headers={"Content-Type": "application/json"},
                          data=_json.dumps({"messages": old}).encode()), timeout=30).close()
    with sync_playwright() as pw:
        b, page, errors = _open(pw, engine, srv)
        held = []
        page.route("**/api/chats/general", lambda r: held.append(r) if r.request.method == "GET" else r.continue_())
        # the send's first check waits until the remembered conversation has landed
        page.evaluate("""() => { const f = window.RBLooks.fromChat; window.RBLooks.fromChat = (q) =>
          new Promise((res) => { window.__release = () => res(f(q)); }); }""")
        page.evaluate("RB.commands.run('chat.general')")
        assert _wait(page, "window.__rb.S.chatGeneral === true", 10000)
        for _ in range(100):
            if held:
                break
            page.wait_for_timeout(50)
        assert held, "the remembered conversation was never asked for"
        page.evaluate("() => { window.__rb.S.chat = []; window.__rb.renderChat(); }")
        page.locator("#chat-input").fill("What is a Hall thruster?")
        page.locator("#chat-input").press("Enter")
        assert _wait(page, "typeof window.__release === 'function'", 10000)
        held[0].fulfill(status=200, content_type="application/json", body=_json.dumps({"messages": old}))
        page.wait_for_timeout(400)  # the remembered conversation has landed
        page.evaluate("window.__release()")
        assert _wait(page, "(() => { const m = window.__rb.S.chat; const a = m[m.length - 1]; return a && a.role === 'assistant' && !a.pending && !!a.content; })()", 30000)
        chat = page.evaluate("window.__rb.S.chat.map((m) => m.content)")
        b.close()
    assert chat[0] == "What is a Hall thruster?" and len(chat) == 2, chat
    # nor is it written over: it is in Past chats
    chats = [_json.loads(f.read_text(encoding="utf-8")) for f in (Path(srv.vault) / "state" / "chats").glob("general~*.json")]
    assert [[m["content"] for m in c["messages"]] for c in chats] == [["An old question", "An old answer."]], chats
    assert not errors, errors
