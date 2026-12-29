"""What a chat may do by itself when it is opened: it can be an old one, or have come with somebody's library zip
(static/blocks.js, visuals.js, pages.js). Nothing in it goes to the AI until you press its button; only the blocks of an
answer just written in this window are fixed by themselves, once. Fake AI, no network."""
import base64
import json
import urllib.request

import pytest

playwright_api = pytest.importorskip("playwright.sync_api")
from playwright.sync_api import expect, sync_playwright  # noqa: E402

from rb_testserver import run_server  # noqa: E402

BROKEN = {  # one of every kind of block that is drawn, each with a mistake
    "chart": '{"type": "line", "data": [',
    "diagram": '{"nodes": [',
    "slides": '{"slides": [',
    "mermaid": "flowchart TD\n A --> --> B[",
    "svg": '<svg xmlns="http://www.w3.org/2000/svg"><g></svg>',
    "explore": '{"f": ',
    "page": "<!doctype html><html><body><p>before</p><script>undefinedFn()</script></body></html>",
}


@pytest.fixture(scope="module")
def srv(tmp_path_factory):
    with run_server(tmp_path_factory.mktemp("opened") / "vault", env={"RB_WATCH": "0", "RB_CITES_ON_IMPORT": "0"}) as s:
        req = urllib.request.Request(s.base + "/api/notes", method="POST", headers={"Content-Type": "application/json"},
                                     data=json.dumps({"type": "note", "title": "Sheaths", "body": "Line ratios."}).encode())
        urllib.request.urlopen(req, timeout=30).close()
        yield s


@pytest.fixture(scope="module", params=["chromium", "webkit"])
def engine(request):
    with sync_playwright() as pw:
        try:
            b = getattr(pw, request.param).launch()
        except Exception as e:  # noqa: BLE001
            pytest.skip(f"no {request.param} for Playwright: {str(e).splitlines()[0]}")
        yield b
        b.close()


@pytest.fixture()
def page(engine, srv):
    ctx = engine.new_context(viewport={"width": 1300, "height": 900}, service_workers="block", bypass_csp=True)
    ctx.set_default_timeout(20_000)
    p = ctx.new_page()
    p.asked = []

    def answer(route):
        p.asked.append(route.request.post_data_json)
        route.fulfill(json={"src": getattr(p, "gives", "")})
    p.route("**/api/blocks/repair", answer)
    p.route("**/api/blocks/polish", lambda r: (p.asked.append("polish"), r.fulfill(status=409, json={"detail": "no"}))
            if r.request.method == "POST" else r.fulfill(json={"auto": True, "agent": "x"}))
    _open(p, srv)
    yield p
    ctx.close()


def _open(p, srv):
    p.goto(srv.base + "/")
    p.wait_for_function("window.__rb && window.__rb.S && window.RBBlocks && window.RBBlocks.get('page')")
    p.evaluate("() => { if (document.querySelector('#chat').hidden) document.querySelector('#btn-chat').click(); }")


def _show(p, md):
    p.evaluate("""(md) => { const rb = window.__rb; rb.S.chat = [{ role: 'user', content: 'q' }, { role: 'assistant', content: md }];
      rb.renderChat(); }""", md)


def _blocks(kinds):
    return "\n\n".join(f"```{lang}\n{src}\n```" for lang, src in kinds)


def test_opening_a_chat_sends_none_of_its_broken_blocks_to_the_ai(page):
    """Every block that can't be drawn used to go to the AI as soon as it was on the screen: a chat of 150 was 150
    requests, each time it was opened in a new window."""
    _show(page, _blocks([*BROKEN.items(), *((k, f"{v} {i}") for i in range(4) for k, v in BROKEN.items() if k != "page")]))
    fix = page.locator("#chat-log").get_by_role("button", name="Fix it")
    expect(fix).to_have_count(len(BROKEN) + 4 * (len(BROKEN) - 1), timeout=30_000)
    page.evaluate("window.dispatchEvent(new CustomEvent('rb:ai-done'))")   # an answer elsewhere has just ended
    page.wait_for_timeout(1500)
    assert page.asked == []
    # one click, one request
    page.gives = "flowchart TD\n A --> B"
    box = page.locator("#chat-log .md-visual").nth(list(BROKEN).index("mermaid"))
    box.get_by_role("button", name="Fix it").click()
    expect(box.locator(".md-visual-fig svg")).to_be_visible()
    assert len(page.asked) == 1 and page.asked[0]["asked"] is True and page.asked[0]["lang"] == "mermaid"


def test_an_answer_just_written_is_fixed_once_and_what_the_ai_gave_is_not_sent_again(page):
    """A page that fails again after it was fixed used to be sent again, without end."""
    page.gives = BROKEN["page"].replace("before", "after")
    md = _blocks([("page", BROKEN["page"]), ("chart", BROKEN["chart"])])
    page.evaluate("localStorage.setItem('rb.chatMode', JSON.stringify('quick'))")
    q = "Make it FAKE-ANSWER:" + base64.urlsafe_b64encode(md.encode()).decode()
    page.locator("#chat-input").fill(q)
    page.locator("#chat-input").press("Enter")
    expect(page.locator("#chat-log .pg-err").get_by_role("button", name="Fix it")).to_be_visible(timeout=40_000)
    page.wait_for_timeout(2500)
    assert sorted(a["lang"] for a in page.asked) == ["chart", "page"], [a["lang"] for a in page.asked]
    assert not any(a["asked"] for a in page.asked)


def test_a_picture_in_an_answer_asks_the_app_for_nothing_but_pictures(page, srv):
    """A picture is asked for as soon as it is shown: one with the address of a search or an export did that."""
    sent = []
    page.on("request", lambda r: sent.append(r.url.replace(srv.base, "")) if "/api/" in r.url or "/attachments/" in r.url else None)
    _show(page, "![one](/api/references/lineage?doi=10.1/secret) ![two](/static/../api/vault/export) ![three](/%61pi/vault/export)"
                " ![mine](/attachments/none.png) done")
    expect(page.locator("#chat-log .msg.assistant").last).to_contain_text("done")
    page.wait_for_timeout(700)
    assert not [u for u in sent if "lineage" in u or "vault" in u], sent
    assert any("/attachments/none.png" in u for u in sent)
    assert page.locator("#chat-log .msg.assistant img").count() == 1
    # and the server says no by itself, whatever makes the picture, in both engines
    tried = page.evaluate("""async () => { const seen = [];
      for (const u of ['/api/status', '/static/icons/favicon-32.png']) seen.push(await new Promise((r) => { const i = new Image(); i.onload = () => r('shown'); i.onerror = () => r('no'); i.src = u + '?x=1'; }));
      return seen; }""")
    assert tried == ["no", "shown"]


def test_the_server_refuses_what_a_picture_asks_for(page, srv):
    with page.expect_response(lambda r: "/api/status?picture" in r.url) as got:
        page.evaluate("() => { const i = new Image(); i.src = '/api/status?picture'; document.body.append(i); }")
    assert got.value.status == 403


def test_an_explorer_block_draws_and_follows_its_slider(page):
    """It was drawn as "Couldn't draw this": its draw waited for a place to draw in, which no block is given."""
    _show(page, _blocks([("explore", json.dumps({"title": "Debye length", "equation": "\\lambda_D", "params": [
        {"id": "T", "label": "Te", "min": 1, "max": 9, "step": 1, "value": 2, "unit": "eV"}], "x": {"id": "n", "label": "n", "min": 1, "max": 10},
        "curves": [{"label": "length", "expr": "exp(-n/T)"}], "readout": [{"label": "twice T", "expr": "2*T"}]}))]))
    box = page.locator("#chat-log .md-visual")
    expect(box.locator(".rb-exp-svg path").first).to_be_attached()
    before = box.locator(".rb-exp-svg path").first.get_attribute("d")
    expect(box.locator(".rb-exp-ro b")).to_have_text("4")
    box.locator("input[type=range]").evaluate("(e) => { e.value = '5'; e.dispatchEvent(new Event('input', { bubbles: true })); }")
    expect(box.locator(".rb-exp-ro b")).to_have_text("10")
    assert box.locator(".rb-exp-svg path").first.get_attribute("d") != before
    assert page.asked == []
