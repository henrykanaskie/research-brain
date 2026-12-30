"""The library in every chat (app/libctx.py): the general chat with nothing attached knows what is in the library
(a catalog) and gets the passages of a paper the question names, a later turn that names one gets its pages, and
the AI's [[read: <paper> p. N]] request is answered in an automatic follow-up with that page, the marker hidden.
A real chat asked about "the differential cross sections paper" four times and the AI never got a word of it.

The fake AI lists the library headings it was sent when the question holds FAKE-HEADINGS (app/claude_cli.py _fake).

Run:  python -m pytest -q tests/e2e/test_libctx_e2e.py
"""
from __future__ import annotations

import base64
import json
import urllib.request

import pytest

pytest.importorskip("playwright.sync_api")
pytest.importorskip("reportlab")
requests = pytest.importorskip("requests")
from playwright.sync_api import sync_playwright  # noqa: E402

from rb_testserver import run_server  # noqa: E402

ENGINES = ["chromium", "webkit"]


def _pdf(path, pages):
    from reportlab.lib.pagesizes import letter
    from reportlab.pdfgen import canvas
    c = canvas.Canvas(str(path), pagesize=letter)
    for lines in pages:
        c.setFont("Helvetica", 11)
        y = 720
        for line in lines:
            c.drawString(72, y, line)
            y -= 16
        c.showPage()
    c.save()
    return path


EELS = [["Differential cross sections for electron impact excitation of xenon", "",
         "1. Introduction", "We measure differential cross sections for the lowest xenon levels."],
        ["2. Experimental apparatus", "We use electron energy-loss spectroscopy (EELS) in a crossed-beam geometry.",
         "The crossed-beam energy-loss spectrometer has 30 meV resolution.",
         "The analyser rotates from 0 to 135 degrees about the xenon beam.",
         "A time-of-flight spectrometer at 90 degrees fixes the transmission correction."],
        ["3. Results", "The differential cross sections are normalised to the elastic scattering of Register."]]
OPTICAL = [["Passive optical diagnostic of Hall thrusters", "", "1. Introduction",
            "Emission cross sections of xenon lines are measured with a calibrated spectrometer."],
           ["2. Method", "Photons at 823 nm and 828 nm are counted at right angles to the electron beam."]]


def _paper(s, root, title, authors, year, pages, name):
    req = urllib.request.Request(s.base + "/api/notes", method="POST", headers={"Content-Type": "application/json"},
                                 data=json.dumps({"type": "paper", "title": title, "authors": authors, "year": year,
                                                  "abstract": pages[0][-1]}).encode())
    with urllib.request.urlopen(req, timeout=30) as r:
        nid = json.loads(r.read())["id"]
    pdf = _pdf(root / f"{name}.pdf", pages)
    r = requests.post(s.base + f"/api/notes/{nid}/pdf", files={"file": (f"{name}.pdf", pdf.read_bytes(), "application/pdf")},
                      timeout=60)
    assert r.ok, r.text
    return nid


@pytest.fixture(scope="module")
def srv(tmp_path_factory):
    root = tmp_path_factory.mktemp("libctx")
    with run_server(root / "vault", env={"RB_WATCH": "0", "RB_CITES_ON_IMPORT": "0"}) as s:
        s.eels = _paper(s, root, "Differential cross sections for electron impact excitation of xenon",
                        ["M A Khakoo", "S Trajmar"], 1996, EELS, "eels")
        s.opt = _paper(s, root, "Passive optical diagnostic of Hall thrusters", ["Yu-hui Chiu", "B Austin"], 2006,
                       OPTICAL, "optical")
        yield s


def _general(srv, question, history=(), **more):
    r = requests.post(srv.base + "/api/general/stream", json={"question": question, "history": list(history),
                                                              "web": False, **more}, timeout=60)
    assert r.ok, r.text
    done = [json.loads(l[6:]) for l in r.text.splitlines() if l.startswith("data: ") and '"answer"' in l]
    assert done, r.text[-400:]
    return done[-1]


def test_the_general_chat_knows_the_library_and_reads_a_named_paper(srv):
    # nothing named: only the catalog (the AI knows what's there)
    d = _general(srv, "FAKE-HEADINGS what is the capital of France?")
    assert "Catalog: yes" in d["answer"] and srv.eels not in d["answer"].split("Catalog")[0]
    # a later turn names the paper by its title words: its pages come along, not the other paper's
    hist = [{"role": "user", "content": "I'm preparing a talk on cross sections."},
            {"role": "assistant", "content": "Happy to help."}]
    d = _general(srv, "FAKE-HEADINGS ok, focus on the crossed beams EELS in the differential cross sections paper", hist)
    heads = d["answer"].split("Catalog")[0]
    assert f"[[{srv.eels}]]" in heads, heads  # its text comes along (whole, or as its pages)
    assert srv.opt not in heads
    assert [s["id"] for s in d["sources"]][0] == srv.eels
    # "but you have the pdf": names nothing, so the paper named just before is still the one
    hist += [{"role": "user", "content": "ok, focus on the crossed beams EELS in the differential cross sections paper"},
             {"role": "assistant", "content": "Sure."}]
    d = _general(srv, "FAKE-HEADINGS but you do have the text, you have the pdf", hist)
    assert f"[[{srv.eels}]]" in d["answer"].split("Catalog")[0]
    # by author: "Chiu's"
    d = _general(srv, "FAKE-HEADINGS what does Chiu's method count?")
    assert f"[[{srv.opt}]]" in d["answer"].split("Catalog")[0]


def test_a_paper_described_by_its_method_is_found(srv):
    d = _general(srv, "FAKE-HEADINGS Ok lets focus on the EELS paper")  # no title word, no author
    heads = d["answer"].split("Catalog")[0]
    assert f"[[{srv.eels}]]" in heads and srv.opt not in heads, heads


def test_a_read_request_is_answered_with_that_page(srv):
    d = _general(srv, "FAKE-HEADINGS here is what you asked to read",
                 reads=[{"paper": srv.eels, "page": 2}])
    assert "Read: yes" in d["answer"] and f"[[{srv.eels}]] p. 2" in d["answer"], d["answer"]
    assert not d.get("read")  # the read round never asks again


def _wait(page, expr, timeout=30000):
    for _ in range(timeout // 100):
        if page.evaluate(expr):
            return True
        page.wait_for_timeout(100)
    return False


@pytest.mark.parametrize("scope", ["general", "library"])
@pytest.mark.parametrize("engine", ENGINES)
def test_the_ais_read_request_is_a_round_of_the_same_answer_never_a_message_of_yours(srv, engine, scope):
    """The AI asks to read a page; the app reads it and asks again, with the same question. Before, that follow-up
    was a question of yours ("Here is what you asked to read: ..."): shown, saved, sent back as history and listed
    in Past chats. Now: one question, one answer, a small "Read page 2 of Khakoo" note, no marker anywhere, live and
    after a reload; the saved chat and the next question's history hold no such turn. Library chats go through the
    live session (app/chat_session.py), whose round is a turn of the same conversation."""
    ask = "Let me read the apparatus first.\n\n[[read: Khakoo 1996 p. 2]]"
    final = "They used a crossed-beam spectrometer with 30 meV resolution."
    fake = base64.urlsafe_b64encode(ask.encode()).decode().rstrip("=")
    fake2 = base64.urlsafe_b64encode(final.encode()).decode().rstrip("=")
    question = f"How did they measure it ({scope})? FAKE-ANSWER:{fake} FAKE-READ-ANSWER:{fake2}"
    url = "/api/general/stream" if scope == "general" else "/api/chat/stream"
    with sync_playwright() as pw:
        try:
            b = getattr(pw, engine).launch()
        except Exception as e:  # noqa: BLE001
            pytest.skip(f"no {engine} for Playwright: {str(e).splitlines()[0]}")
        page = b.new_context(viewport={"width": 1400, "height": 900}, service_workers="block").new_page()
        page.add_init_script("localStorage.setItem('rb.chatMode', JSON.stringify('quick'))")
        errors, bodies = [], []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.on("request", lambda r: bodies.append(r.post_data) if r.url.endswith(url) else None)

        def open_chat():
            page.goto(srv.base + "/")
            assert _wait(page, "!!(window.__rb && window.__rb.S)")
            page.locator("#btn-chat").click()
            page.evaluate(f"document.querySelector('.chat-modes button[data-mode={scope}]').click()")
            assert _wait(page, f"!!document.querySelector('.chat-modes button[data-mode={scope}].on')", 10000)

        def state():
            return page.evaluate("""() => ({ chat: window.__rb.S.chat.map((m) => ({ role: m.role, content: m.content,
                notes: m.notes || [] })), users: document.querySelectorAll('#chat-log .msg.user').length,
                notes: [...document.querySelectorAll('#chat-log .msg-note')].map((n) => n.textContent),
                shown: document.querySelector('#chat-log').innerText })""")

        open_chat()
        # a new conversation, as you'd start one: New chat (the one an earlier test left is put away in Past chats,
        # and doesn't come back if it was still loading; see the test below)
        page.locator("#btn-chat-clear").click()
        assert _wait(page, "window.__rb.S.chat.length === 0", 10000)
        page.locator("#chat-input").fill(question)
        page.locator("#chat-input").press("Enter")
        # the answer, its round with the page, done: still one question and one answer
        assert _wait(page, """(() => { const m = window.__rb.S.chat; return !window.__rb.S.chatBusy && m.length === 2
                                 && m[1].content && m[1].content.includes('crossed-beam spectrometer'); })()""", 40000), \
            page.evaluate("window.__rb.S.chat.map((m) => m.role + ': ' + (m.content || '').slice(0, 80))")
        page.wait_for_timeout(1500)  # nothing more goes out on its own
        live = state()
        sent = [json.loads(x) for x in bodies if x]
        # after a reload: the conversation as it was saved
        open_chat()
        assert _wait(page, "window.__rb.S.chat.length === 2", 15000), page.evaluate("window.__rb.S.chat.length")
        again = state()
        # the next question: its history has your question and the answer, with what was read as context
        page.locator("#chat-input").fill("FAKE-ANSWER:" + base64.urlsafe_b64encode(b"Fine.").decode().rstrip("=") + " thanks")
        page.locator("#chat-input").press("Enter")
        assert _wait(page, "!window.__rb.S.chatBusy && window.__rb.S.chat.length === 4 && window.__rb.S.chat[3].content === 'Fine.'", 30000)
        nxt = json.loads(bodies[-1])
        kept = f"/api/chats/{'general' if scope == 'general' else 'library'}"
        for _ in range(50):  # the answer is saved a moment after it is shown: not cut off by closing the browser
            if len(requests.get(srv.base + kept, timeout=10).json()["messages"]) == 4:
                break
            page.wait_for_timeout(100)
        threads = requests.get(srv.base + "/api/chats", timeout=10).json()
        b.close()
    saved = requests.get(srv.base + kept, timeout=10).json()["messages"]
    for st in (live, again):
        assert [m["role"] for m in st["chat"]] == ["user", "assistant"]
        assert st["users"] == 1  # only your question
        assert "Here is what you asked" not in st["shown"] and "[[read:" not in st["shown"] and "[[show:" not in st["shown"]
        assert st["chat"][1]["content"] == final
        assert len(st["notes"]) == 1 and st["notes"][0].startswith("Read page 2 of Khakoo"), st["notes"]
    # what went out: the question, then its round (the same question, the history before it, the page)
    assert len(sent) == 2 and "reads" not in sent[0]
    assert sent[1]["question"] == question and sent[1]["history"] == sent[0]["history"]
    assert sent[1]["reads"][0]["paper"] == srv.eels and sent[1]["reads"][0]["page"] == 2
    assert [m["role"] for m in nxt["history"][-2:]] == ["user", "assistant"]
    assert not [m for m in nxt["history"] if m["role"] == "user" and "what you asked" in m["content"].lower()]
    assert nxt["history"][-1]["content"].startswith("[Read page 2 of Khakoo")
    # saved: your two questions, two answers, the note kept, no marker, no follow-up turn
    assert [m["role"] for m in saved] == ["user", "assistant", "user", "assistant"]
    assert saved[1]["notes"] == live["notes"] and "[[read:" not in json.dumps(saved)
    assert not [t for t in threads if "what you asked" in (t.get("first") or "").lower()]
    # WebKit reports a request the reload cut short (the ui-state save) as an error: not this feature's
    errors = [x for x in errors if "access control checks" not in x]
    assert not errors, errors


@pytest.mark.parametrize("engine", ENGINES)
def test_new_chat_while_the_remembered_one_is_still_loading_stays_new(srv, engine):
    """Opening the chat loads the remembered conversation (restoreChat). New chat pressed before it arrived put it
    away, then it arrived and came back (and was saved again), so the next question went on with the old history:
    what a slow machine (or a busy test run) showed as extra messages above the answer. Held here until after
    New chat, so the order is certain."""
    old = [{"role": "user", "content": "Old question"}, {"role": "assistant", "content": "Old answer."}]
    r = requests.put(srv.base + "/api/chats/general", json={"messages": old, "title": "General"}, timeout=10)
    assert r.ok, r.text
    held = []
    with sync_playwright() as pw:
        try:
            b = getattr(pw, engine).launch()
        except Exception as e:  # noqa: BLE001
            pytest.skip(f"no {engine} for Playwright: {str(e).splitlines()[0]}")
        page = b.new_context(viewport={"width": 1400, "height": 900}, service_workers="block").new_page()
        page.add_init_script("localStorage.setItem('rb.chatMode', JSON.stringify('quick'))")
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))

        def hold(route):
            if route.request.method == "GET":
                held.append((route, route.fetch()))  # read now (the old conversation), answered after New chat
            else:
                route.continue_()
        page.route("**/api/chats/general", hold)
        page.goto(srv.base + "/")
        assert _wait(page, "!!(window.__rb && window.__rb.S)")
        page.locator("#btn-chat").click()
        page.evaluate("document.querySelector('.chat-modes button[data-mode=general]').click()")
        assert _wait(page, "!!document.querySelector('.chat-modes button[data-mode=general].on')", 10000)
        for _ in range(100):
            if held:
                break
            page.wait_for_timeout(50)
        assert held, "the remembered conversation was never asked for"
        page.locator("#btn-chat-clear").click()
        page.wait_for_timeout(300)
        for route, resp in held:
            route.fulfill(response=resp)
        page.wait_for_timeout(1500)
        chat = page.evaluate("window.__rb.S.chat.map((m) => m.content)")
        shown = page.locator("#chat-log").inner_text()
        b.close()
    assert chat == [] and "Old question" not in shown, chat
    assert requests.get(srv.base + "/api/chats/general", timeout=10).json()["messages"] == []
    assert not errors, errors
