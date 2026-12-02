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
    assert f"[[{srv.eels}]] p." in heads, heads
    assert srv.opt not in heads
    assert [s["id"] for s in d["sources"]][0] == srv.eels
    # "but you have the pdf": names nothing, so the paper named just before is still the one
    hist += [{"role": "user", "content": "ok, focus on the crossed beams EELS in the differential cross sections paper"},
             {"role": "assistant", "content": "Sure."}]
    d = _general(srv, "FAKE-HEADINGS but you do have the text, you have the pdf", hist)
    assert f"[[{srv.eels}]] p." in d["answer"].split("Catalog")[0]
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


@pytest.mark.parametrize("engine", ENGINES)
def test_the_ais_read_request_is_followed_up_once_and_hidden(srv, engine):
    ask = "Explain the apparatus.\n\n[[read: Khakoo 1996 p. 2]]"
    fake = base64.urlsafe_b64encode(ask.encode()).decode().rstrip("=")
    with sync_playwright() as pw:
        try:
            b = getattr(pw, engine).launch()
        except Exception as e:  # noqa: BLE001
            pytest.skip(f"no {engine} for Playwright: {str(e).splitlines()[0]}")
        page = b.new_context(viewport={"width": 1400, "height": 900}, service_workers="block").new_page()
        errors, bodies = [], []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.on("request", lambda r: bodies.append(r.post_data) if r.url.endswith("/api/general/stream") else None)
        page.goto(srv.base + "/")
        assert _wait(page, "!!(window.__rb && window.__rb.S)")
        page.locator("#btn-chat").click()
        page.evaluate("RB.commands.run('chat.general')")
        assert _wait(page, "!!document.querySelector('.chat-modes button[data-mode=general].on')", 10000)
        page.evaluate("() => { window.__rb.S.chat = []; window.__rb.renderChat(); }")
        page.locator("#chat-input").fill(f"How did they measure it? FAKE-ANSWER:{fake}")
        page.locator("#chat-input").press("Enter")
        # the answer, then the follow-up with the page, then its answer: two questions, two answers
        assert _wait(page, """(() => { const m = window.__rb.S.chat; return m.length >= 4 && !window.__rb.S.chatBusy
                                 && m[m.length - 1].role === 'assistant' && !m[m.length - 1].pending; })()""", 40000), \
            page.evaluate("window.__rb.S.chat.map((m) => m.role + ': ' + (m.content || '').slice(0, 80))")
        msgs = page.evaluate("window.__rb.S.chat.map((m) => ({ role: m.role, content: m.content }))")
        page.wait_for_timeout(1500)  # nothing more goes out on its own
        n_after = page.evaluate("window.__rb.S.chat.length")
        shown = page.locator("#chat-log").inner_text()
        b.close()
    assert "[[read:" not in msgs[1]["content"] and "Explain the apparatus." in msgs[1]["content"]
    assert msgs[2]["role"] == "user" and msgs[2]["content"].startswith("Here is what you asked to read:")
    assert "p. 2" in msgs[2]["content"]
    assert "[[read:" not in shown
    sent = [json.loads(x) for x in bodies if x]
    assert len(sent) == 2 and "reads" not in sent[0]
    assert sent[1]["reads"][0]["paper"] == srv.eels and sent[1]["reads"][0]["page"] == 2
    assert n_after == 4  # asked again once: the follow-up's own [[read:]] isn't followed again
    assert not errors, errors
