import sys
sys.path.insert(0, "tests/e2e")
from test_slides_system_e2e import *  # noqa
from test_slides_system_e2e import _show, LONG_DECK, SVG, AGAIN
import json

def test_probe(page):
    page.evaluate("""() => { window.__m = []; const t0 = performance.now();
      new MutationObserver((ms) => { for (const m of ms) { const s = m.target.closest && m.target.closest('.sl-strip, [class*=strip]'); 
        if (m.target.classList && [...m.addedNodes].some((n) => n.classList && n.classList.contains('sl-more'))) window.__m.push(Math.round(performance.now() - t0)); } })
        .observe(document.body, { childList: true, subtree: true }); }""")
    answer = f"```svg\n{SVG}\n```\n\n```slides\n{json.dumps(dict(LONG_DECK, template='@paper'))}\n```\n"
    page.evaluate("""(a) => { const rb = window.__rb;
      rb.S.chat = [{ role: 'user', content: 'Slides' }, { role: 'assistant', content: a, sources: [], passages: [] }];
      rb.renderChat(); }""", answer)
    page.wait_for_timeout(2500)
    first = page.evaluate("window.__m.splice(0)")
    page.evaluate("window.__t1 = performance.now()")
    page.evaluate(AGAIN)
    page.wait_for_timeout(2500)
    print("\nAFTER REDRAW (ms since page probe start):", page.evaluate("window.__m"), "first:", first)
    print("\nSL-MORE INSERTED AT ms:", page.evaluate("window.__m"), "boxes:", page.locator("#chat-log .md-visual-slides").count())
