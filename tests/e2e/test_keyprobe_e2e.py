"""Temporary: which moment loses typed text on Windows (test_notes_e2e.py test_tab_nests_and_stays_in_the_note)."""
import random
import sys
import pytest
from test_notes_e2e import _body, _open  # noqa: F401
LOG = """() => { window.__log = []; const t0 = performance.now(); const at = () => Math.round(performance.now() - t0);
  const nm = (e) => e && (e.id || e.className || e.tagName);
  for (const k of ['focusin', 'focusout', 'blur', 'keydown', 'beforeinput']) window.addEventListener(k, (e) => window.__log.push([at(), k, nm(e.target), e.key || e.data || '', nm(document.activeElement), e.defaultPrevented]), true);
  new MutationObserver((m) => { for (const x of m) for (const r of x.removedNodes) if (r.querySelector && (r.matches('textarea') || r.querySelector('textarea.body-field'))) window.__log.push([at(), 'REMOVED', nm(r)]); }).observe(document.body, { childList: true, subtree: true });
}"""
WANT = "- Main idea\n    - detail\n        - deeper\n- back up\nPlain line"

@pytest.mark.skipif(sys.platform != "win32", reason="Windows only")
@pytest.mark.parametrize("seed", range(160))
def test_probe(ctx, server, seed):
    r = random.Random(seed)
    page, nid = _open(ctx, server)
    ctx.new_cdp_session(page).send("Emulation.setCPUThrottlingRate", {"rate": r.choice([1, 4]) if seed % 4 == 0 else 1})
    ta = _body(page)
    page.evaluate(LOG)
    ta.click()
    for step in ["- Main idea", "!Enter", "detail", "!Tab", "!Enter", "deeper", "!Tab", "!Enter", "!Enter", "back up", "!Shift+Tab", "!Enter", "!Enter", "Plain line"]:
        if seed % 4 == 0: page.wait_for_timeout(r.choice([0, 0, 0, 0, 30, 200, 760, 800, 820, 850, 900, 1000, 1300]))
        page.keyboard.press(step[1:]) if step[0] == "!" else page.keyboard.type(step)
    got = ta.input_value()
    log = page.evaluate("window.__log")
    page.close()
    assert got == WANT, "\n".join(map(str, log[-70:]))
    gone = [x for x in log if x[1] in ("REMOVED", "focusout")]
    assert not gone, gone
