"""The harness in the page (static/harness.js): what a weaker model wrote instead of a figure becomes one with a
click and no AI (a table of numbers: Make a chart; dated headings: Make a timeline; a Python plot of inline numbers:
Show as chart), kept in the answer; and Polish sends a picture of a figure to the AI and swaps in its better block,
with Show original to compare. The polish request is answered by a stand-in here (no AI)."""
from __future__ import annotations

import json
import re

import pytest

pytest.importorskip("playwright.sync_api")
from playwright.sync_api import expect  # noqa: E402


@pytest.fixture(scope="module", params=["chromium", "webkit"])
def browser(request):
    """Both engines: Chromium (the Windows window) and WebKit (the Mac window)."""
    from playwright.sync_api import sync_playwright
    with sync_playwright() as pw:
        try:
            b = getattr(pw, request.param).launch()
        except Exception as e:  # noqa: BLE001
            pytest.skip(f"no {request.param} for Playwright: {str(e).splitlines()[0]}")
        yield b
        b.close()

TABLE = """Here are the measured values.

| Propellant | Ion current (mA/cm^2) |
|---|---|
| Xe | 4.1 ± 0.3 |
| Kr | 3.2 ± 0.4 |
| Ar | 2.1 ± 0.2 |
| I2 | 3.9 ± 0.5 |
"""
STEPS = """The reduction goes like this:

1. Raw spectra: from the spectrometer
2. Dark subtraction
3. Wavelength calibration
4. Line fitting
5. Temperature from line ratios
"""
PY = """A quick plot:

```python
import matplotlib.pyplot as plt
v = [200, 250, 300, 350, 400]
isp = [1450, 1620, 1780, 1950, 2120]
plt.plot(v, isp)
plt.title("Specific impulse vs voltage")
plt.xlabel("Discharge voltage (V)")
plt.ylabel("Isp (s)")
plt.show()
```
"""
CHART = '{"kind": "bar", "title": "Ion current", "data": [{"g": "Xe", "j": 4.1}, {"g": "Kr", "j": 3.2}], "x": "g", "y": "j"}'
POLISHED = ('{"kind": "bar", "title": "Xenon gives the highest ion current", "data": [{"g": "Xe", "j": 4.1}, '
            '{"g": "Kr", "j": 3.2}], "x": "g", "y": {"field": "j", "title": "Ion current", "unit": "mA/cm^2"}}')

STUB = """
(() => {
  const real = window.fetch.bind(window);
  window.__polished = [];
  window.fetch = async (url, opts) => {
    if (String(url).endsWith('/api/blocks/polish')) {
      if (!opts || !opts.method || opts.method === 'GET')
        return new Response(JSON.stringify({ available: true, auto: false }), { headers: { 'content-type': 'application/json' } });
      const b = JSON.parse(opts.body);
      window.__polished.push({ lang: b.lang, png: b.image.slice(0, 22) });
      return new Response(JSON.stringify({ src: %s, lang: 'chart' }), { headers: { 'content-type': 'application/json' } });
    }
    return real(url, opts);
  };
})();
""" % json.dumps(POLISHED)


def _open(ctx, server, answer):
    page = ctx.new_page()
    page.add_init_script(STUB)
    page.goto(server["base"] + "/")
    page.wait_for_function("window.__rb && window.__rb.S && window.RBHarness && window.RBFigures")
    page.evaluate("document.querySelector('#btn-chat').click()")
    page.evaluate("(a) => { const rb = window.__rb; rb.S.chat = [{ role: 'user', content: 'q' }, { role: 'assistant', content: a }]; rb.renderChat(); }", answer)
    return page


def _content(page):
    return page.evaluate("window.__rb.S.chat[1].content")


def test_a_table_steps_and_a_python_plot_become_figures(ctx, server):
    page = _open(ctx, server, TABLE + "\n" + STEPS + "\n" + PY)
    log = page.locator("#chat-log .msg.assistant").last
    chart_chip = log.locator(".hx-chip", has_text="Make a chart")
    expect(chart_chip).to_have_count(1)
    chart_chip.click()
    page.wait_for_function("(window.__rb.S.chat[window.__rb.S.chat.length - 1].content.match(/```chart/g) || []).length === 1", timeout=20000)
    expect(log.locator(".md-visual-chart")).to_have_count(1, timeout=20000)
    spec = json.loads(re.search(r"```chart\n(.*?)\n```", _content(page), re.S).group(1))
    assert spec["kind"] == "bar" and spec["error"] == "err" and spec["y"]["unit"] == "mA/cm^2"
    assert [r["propellant"] for r in spec["data"]] == ["Xe", "Kr", "Ar", "I2"] and spec["data"][0]["err"] == 0.3
    # made once: the chip doesn't come back for the same table
    expect(page.locator("#chat-log .msg.assistant").last.locator(".hx-chip", has_text="Make a chart")).to_have_count(0)
    log = page.locator("#chat-log .msg.assistant").last
    # numbered steps get no button: boxes in a row only repeat the list (the owner: "they won't really add anything")
    expect(log.locator(".hx-chip", has_text="diagram")).to_have_count(0)
    # the chart went in right after its table, where the button was: not at the end of the answer
    src = _content(page)
    assert src.index("| I2 |") < src.index("```chart") < src.index("The reduction goes like this"), src
    # the first chart is drawn after its box appears (Vega, async) and pushes this button down about 300 px: clicked
    # before that, on a slow runner the click landed where the button had been
    expect(log.locator(".md-visual-chart svg").first).to_be_attached(timeout=20000)
    log.locator(".hx-chip", has_text="Show as chart").click()
    # the conversion is done when the answer holds its second chart block; drawing it (Vega, async) comes after,
    # and on a busy WebKit runner that took longer than expect's default 5 s
    page.wait_for_function("(window.__rb.S.chat[window.__rb.S.chat.length - 1].content.match(/```chart/g) || []).length === 2", timeout=20000)
    expect(log.locator(".md-visual-chart")).to_have_count(2, timeout=20000)
    charts = re.findall(r"```chart\n(.*?)\n```", _content(page), re.S)
    py = json.loads(charts[-1])
    assert py["kind"] == "line" and py["title"] == "Specific impulse vs voltage" and len(py["data"]) == 5
    assert py["x"]["title"] == "Discharge voltage (V)"


def test_polish_swaps_in_the_better_figure_and_back(ctx, server):
    page = _open(ctx, server, "A chart:\n\n```chart\n" + CHART + "\n```\n")
    box = page.locator("#chat-log .msg.assistant .md-visual-chart").last
    expect(box.locator("svg").first).to_be_attached()
    btn = box.locator(".hx-polish")
    expect(btn).to_be_visible()
    btn.click()
    page.wait_for_function("window.__polished.length === 1")
    assert page.evaluate("window.__polished[0]") == {"lang": "chart", "png": "data:image/png;base64,"}
    page.wait_for_function("window.__rb.S.chat[1].content.includes('Xenon gives the highest')")
    box = page.locator("#chat-log .msg.assistant .md-visual-chart").last
    expect(box).to_contain_text("Xenon gives the highest ion current")
    box.locator(".hx-swap", has_text="Show original").click()
    page.wait_for_function("!window.__rb.S.chat[1].content.includes('Xenon gives the highest')")
    box = page.locator("#chat-log .msg.assistant .md-visual-chart").last
    expect(box.locator(".hx-swap", has_text="Show polished")).to_be_visible()
    assert "```chart\n" + CHART + "\n```" in _content(page)


HEADINGS = """**Data reduction**

### 1. Raw spectra
Collected from the spectrometer at 10 Hz.

### 2. Dark subtraction
$$E_d = E - D$$

### 3. Wavelength calibration
Against a neon lamp.

Efficiency trend: 48% (2010), 52% (2013), 55% (2016), 58% (2019).
"""


def test_numbered_headings_and_an_inline_series_become_figures(ctx, server):
    page = _open(ctx, server, HEADINGS)
    log = page.locator("#chat-log .msg.assistant").last
    expect(log.locator(".hx-chip", has_text="Make a chart")).to_have_count(1)
    expect(log.locator(".hx-chip", has_text="diagram")).to_have_count(0)  # numbered headings get no button
    page.locator("#chat-log .msg.assistant").last.locator(".hx-chip", has_text="Make a chart").click()
    expect(page.locator("#chat-log .msg.assistant").last.locator(".md-visual-chart")).to_have_count(1)
    c = json.loads(re.search(r"```chart\n(.*?)\n```", _content(page), re.S).group(1))
    assert c["kind"] == "line" and [r["x"] for r in c["data"]] == [2010, 2013, 2016, 2019]
    assert c["title"] == "Efficiency over time" and c["y"]["unit"] == "%" and c["y"]["title"] == "Efficiency"


def _open_intent(ctx, server, answer, intent):
    page = ctx.new_page()
    page.add_init_script(STUB)
    page.goto(server["base"] + "/")
    page.wait_for_function("window.__rb && window.__rb.S && window.RBHarness && window.RBFigures")
    page.evaluate("document.querySelector('#btn-chat').click()")
    page.evaluate("([a, i]) => { const rb = window.__rb; rb.S.chat = [{ role: 'user', content: 'q' }, { role: 'assistant', content: a, intent: i }]; rb.renderChat(); }",
                  [answer, intent])
    return page


def test_asked_for_a_chart_and_given_a_table_the_conversion_is_marked(ctx, server):
    """The question asked for a chart (app/intent.py) and the answer is a table: its Make a chart stands out as what
    you asked for."""
    page = _open_intent(ctx, server, TABLE, "chart")
    chip = page.locator("#chat-log .msg.assistant").last.locator(".hx-chip.hx-want")
    expect(chip).to_have_count(1)
    expect(chip).to_contain_text("Make a chart")


def test_asked_for_a_page_and_given_prose_one_click_asks_for_it(ctx, server):
    """Nothing in the answer converts to what was asked for: "Show as interactive page" asks the AI for exactly that,
    as a follow-up; an answer that already has it gets no such offer."""
    page = _open_intent(ctx, server, "The damping ratio sets how fast the oscillation dies away; resonance peaks near the natural frequency.", "page")
    page.evaluate("() => { window.__asked = []; window.__rb.sendChat = (q) => { window.__asked.push(String(q)); }; }")
    chip = page.locator("#chat-log .msg.assistant").last.locator(".hx-wanted .hx-chip")
    expect(chip).to_have_text("Show as interactive page")
    chip.click()
    assert page.evaluate("window.__asked") == ["Show that as an interactive page."]
    page2 = _open_intent(ctx, server, "Here it is:\n\n```chart\n" + CHART + "\n```", "chart")
    expect(page2.locator("#chat-log .md-visual-chart")).to_have_count(1)
    page2.wait_for_timeout(300)
    assert page2.locator(".hx-wanted").count() == 0


DOSES = """Here are the results:

| Dose (µM) | Viability (%) |
|---|---|
| 0.1 | 98 |
| 1 | 91 |
| 10 | 62 |
| 100 | 18 |
| 1000 | 4 |
"""


def test_a_dose_table_charts_on_a_log_axis_named_by_its_columns(ctx, server):
    """Doses over four decades get a log x axis; "Here are the results" introduces the table but doesn't name it, so
    the title comes from the columns."""
    page = _open(ctx, server, DOSES)
    log = page.locator("#chat-log .msg.assistant").last
    log.locator(".hx-chip", has_text="Make a chart").click()
    expect(log.locator(".md-visual-chart")).to_have_count(1)
    spec = json.loads(re.search(r"```chart\n(.*?)\n```", _content(page), re.S).group(1))
    assert spec["x"]["log"] is True and spec["x"]["unit"] == "µM"
    assert spec["title"] == "Viability by dose"


def test_asked_for_a_diagram_and_given_steps_the_ai_is_asked_for_it(ctx, server):
    """A list of steps is not turned into boxes here. When a diagram was asked for and the answer has none, one click
    asks the AI for a real one."""
    page = _open_intent(ctx, server, STEPS, "diagram")
    page.evaluate("() => { window.__asked = []; window.__rb.sendChat = (q) => { window.__asked.push(String(q)); }; }")
    log = page.locator("#chat-log .msg.assistant").last
    chip = log.locator(".hx-wanted .hx-chip")
    expect(chip).to_have_text("Show as diagram")
    expect(log.locator(".hx-chip")).to_have_count(1)
    chip.click()
    assert page.evaluate("window.__asked") == ["Show that as a diagram."]


def test_a_drawn_figure_is_polished_automatically_after_its_answer(ctx, server):
    """(the owner, 2026-12-15: a slide's figure had "a lot of components overlapping": is it "still iterating"?) With
    "Polish figures automatically" on, a figure the AI drew as SVG was never looked at: the step waited for a drawing
    inside the figure's box, and an SVG figure is shown as a picture, so after six seconds it was passed over."""
    svg = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 300 120"><rect width="300" height="120" fill="#fff"/>'
           '<text x="20" y="60" font-size="16">Drift</text><text x="24" y="62" font-size="16">Speed</text></svg>')
    better = svg.replace('x="24" y="62"', 'x="120" y="60"')
    page = ctx.new_page()
    page.add_init_script(STUB.replace("auto: false", "auto: true").replace(json.dumps(POLISHED) + ", lang: 'chart'", json.dumps(better) + ", lang: 'svg'"))
    page.goto(server["base"] + "/")
    page.wait_for_function("window.__rb && window.__rb.S && window.RBHarness && window.RBFigures")
    page.evaluate("document.querySelector('#btn-chat').click()")
    page.evaluate("(a) => { const rb = window.__rb; rb.S.chat = [{ role: 'user', content: 'q' }, { role: 'assistant', content: a }]; window.RBBlocks.wrote(a); rb.renderChat(); }",
                  "A figure:\n\n```svg\n" + svg + "\n```\n")
    expect(page.locator("#chat-log .md-visual-svg .md-visual-fig img")).to_be_visible()
    page.evaluate("window.dispatchEvent(new CustomEvent('rb:ai-done'))")
    page.wait_for_function("window.__polished.length === 1", timeout=12000)
    assert page.evaluate("window.__polished[0]") == {"lang": "svg", "png": "data:image/png;base64,"}
    page.wait_for_function("(b) => window.__rb.S.chat[1].content.includes(b)", arg='x="120" y="60"')
    expect(page.locator("#chat-log .md-visual-svg .hx-swap")).to_have_text("Show original")
