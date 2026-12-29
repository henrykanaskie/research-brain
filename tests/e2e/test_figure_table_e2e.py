"""A chart drawn from a table of your own (static/figures.js parseTable, guessMap, tableChart; the Data section of
Edit figure in static/figedit.js), in Chromium and WebKit:

- a CSV, a TSV, a semicolon file with decimal commas, a file with units and quoted commas and a file with no names,
  pasted onto a chart: the columns are guessed with no AI, and what is drawn and kept is exactly the file's numbers;
- other columns redraw the preview, an error column gives error bars, the figure check stays clean, Undo takes the
  table back;
- the table is kept in the chart: Copy data gives it back as it was given, and the columns can be chosen again later;
- a table over the row limit says so and draws the first rows;
- a .csv or .tsv file dropped on the chart, or on the editor, works the same;
- the AI is only asked for the mapping: the request holds the column names and three sample rows, and numbers in
  its answer are ignored;
- a Mermaid xychart given a table becomes a chart block.

Buttons are pressed with dispatched events and the chat is filled directly, so the tests do not depend on the
pointer.

Run:  python -m pytest -q tests/e2e/test_figure_table_e2e.py
"""
from __future__ import annotations

import json
import re

import pytest

pytest.importorskip("playwright.sync_api")
from playwright.sync_api import sync_playwright  # noqa: E402

from rb_testserver import run_server  # noqa: E402
from test_chart_correctness_e2e import MARKS  # noqa: E402

CHART = {"kind": "line", "title": "Thrust rises with voltage",
         "data": [{"V": 150, "T": 41.2}, {"V": 200, "T": 55.7}, {"V": 250, "T": 68}],
         "x": {"field": "V", "title": "Voltage (V)"}, "y": {"field": "T", "title": "Thrust (mN)"}}

CSV = ("Voltage (V),Thrust (mN),Thrust err,Isp (s),Gas\n"
       "150,41.2,1.1,1210,Xe\n200,55.7,1.3,1420,Xe\n250,68.05,1.2,1590,Xe\n300,83.1,1.9,1745,Xe\n"
       "150,30.4,1.0,1105,Kr\n200,42.9,1.4,1310,Kr\n250,53.3,1.1,1480,Kr\n300,66.6,1.6,1650,Kr\n")
TSV = "time (s)\tprobe A (V)\tprobe B (V)\n0\t1.5\t2.25\n1\t1.75\t2.5\n2\t2.125\t3\n3\t2.0625\t3.875\n"
SEMI = "Temperatur (°C);Rate (1/s)\n20,5;1,25\n25,0;1,5\n30,5;2,125\n35,0;3,0625\n40,5;4,75\n"
UNITS = ('Sample,"Mass, dry (g)",Bias\n"Site A, north","1,234.5",300 V\nSite B,"2,050.25",350 V\n'
         'Site C,980,400 V\n"Site ""D""",1510.75,450 V\n')
NOHEAD = "1,2.5\n2,3.5\n3,5.25\n4,8\n5,13.125\n"

# name -> (text, what the table reads as, the first guess, the rows the chart holds)
CASES = {
    "csv": (CSV, {"delimiter": "commas", "header": True, "decimal": "."},
            {"kind": "line", "x": "Voltage", "y": ["Thrust"], "series": "Gas", "error": "Thrust err"},
            [{"Voltage": v, "Thrust": t, "Gas": g, "Thrust err": e} for v, t, e, g in (
                (150, 41.2, 1.1, "Xe"), (200, 55.7, 1.3, "Xe"), (250, 68.05, 1.2, "Xe"), (300, 83.1, 1.9, "Xe"),
                (150, 30.4, 1.0, "Kr"), (200, 42.9, 1.4, "Kr"), (250, 53.3, 1.1, "Kr"), (300, 66.6, 1.6, "Kr"))]),
    "tsv": (TSV, {"delimiter": "tabs", "header": True, "decimal": "."},
            {"kind": "line", "x": "time", "y": ["probe A", "probe B"], "series": None, "error": None},
            [{"time": t, "series": s, "value": v} for t, a, b in ((0, 1.5, 2.25), (1, 1.75, 2.5), (2, 2.125, 3), (3, 2.0625, 3.875))
             for s, v in (("probe A", a), ("probe B", b))]),
    "semicolons": (SEMI, {"delimiter": "semicolons", "header": True, "decimal": ","},
                   {"kind": "line", "x": "Temperatur", "y": ["Rate"], "series": None, "error": None},
                   [{"Temperatur": t, "Rate": r} for t, r in ((20.5, 1.25), (25, 1.5), (30.5, 2.125), (35, 3.0625), (40.5, 4.75))]),
    "units": (UNITS, {"delimiter": "commas", "header": True, "decimal": "."},
              {"kind": "bar", "x": "Sample", "y": ["Mass, dry"], "series": None, "error": None},
              [{"Sample": s, "Mass, dry": m} for s, m in (("Site A, north", 1234.5), ("Site B", 2050.25), ("Site C", 980), ('Site "D"', 1510.75))]),
    "no names": (NOHEAD, {"delimiter": "commas", "header": False, "decimal": "."},
                 {"kind": "line", "x": "Column 1", "y": ["Column 2"], "series": None, "error": None},
                 [{"Column 1": x, "Column 2": y} for x, y in ((1, 2.5), (2, 3.5), (3, 5.25), (4, 8), (5, 13.125))]),
}


@pytest.fixture(scope="module")
def srv(tmp_path_factory):
    vault = tmp_path_factory.mktemp("figtable") / "vault"
    with run_server(vault, env={"RB_WATCH": "0", "RB_CITES_ON_IMPORT": "0"}) as s:
        yield s


def _wait(page, expr, timeout=20_000):
    import time
    end = time.monotonic() + timeout / 1000
    while True:
        if page.evaluate(f"() => !!({expr})"):
            return
        if time.monotonic() > end:
            raise AssertionError(f"timed out waiting for: {expr}")
        page.wait_for_timeout(80)


@pytest.fixture(scope="module", params=["chromium", "webkit"])
def page(request, srv):
    with sync_playwright() as pw:
        try:
            b = getattr(pw, request.param).launch()
        except Exception as e:  # noqa: BLE001
            pytest.skip(f"no {request.param} for Playwright: {str(e).splitlines()[0]}")
        ctx = b.new_context(viewport={"width": 1400, "height": 950}, service_workers="block")
        ctx.route("**/*", lambda r: r.continue_() if r.request.url.startswith((srv.base, "data:", "blob:")) else r.abort())
        p = ctx.new_page()
        p.problems = []
        p.on("pageerror", lambda e: p.problems.append(f"page error: {e}"))
        p.goto(srv.base + "/")
        _wait(p, "window.RBFigures && window.RBFigEdit && window.RBBlocks && window.RBBlocks.get('chart') && window.__rb && window.__rb.S")
        p.evaluate("""() => { window.__clip = null;
          Object.defineProperty(navigator, 'clipboard', { configurable: true, value: { writeText: (t) => { window.__clip = t; return Promise.resolve(); } } }); }""")
        yield p
        assert not p.problems, p.problems
        b.close()


def _show(page, block, lang="chart"):
    """An answer holding one figure block, drawn in the chat."""
    src = block if isinstance(block, str) else json.dumps(block)
    for _ in range(3):  # an editor a test before left open (Esc twice: once to be warned of changes, once to leave)
        if page.locator(".fe-sheet").count():
            page.keyboard.press("Escape")
    # the chat is open before the answer is drawn: a chart drawn while the chat is closed has no width to go by, and
    # is drawn a second time once the chat is open and laid out (static/app.js refigure), whenever that frame comes.
    # On a busy machine it came after the test had saved the chart, and took the chart away as it was measured
    page.evaluate("() => { if (document.querySelector('#chat').hidden) document.querySelector('#btn-chat').click(); }")
    _wait(page, "document.querySelector('#chat-log').clientWidth > 0")
    page.evaluate("""([lang, src]) => { const S = window.__rb.S; S.chat = [{role: 'user', content: 'q'},
      {role: 'assistant', content: 'Here it is:\\n\\n```' + lang + '\\n' + src + '\\n```', sources: [], passages: []}];
      window.__rb.renderChat(); }""", [lang, src])
    _wait(page, "document.querySelector('#chat-log .md-visual-chart .rb-chart svg')")
    page.wait_for_timeout(250)


def _paste(page, text):
    """A click on the chart, then the table pasted: the editor opens with the chart drawn from it."""
    page.evaluate("""(text) => {
      document.querySelector('#chat-log .md-visual-chart .md-visual-fig').dispatchEvent(new PointerEvent('pointerdown', { bubbles: true }));
      const ev = new Event('paste', { bubbles: true, cancelable: true });
      Object.defineProperty(ev, 'clipboardData', { value: { getData: (t) => (t === 'text/plain' ? text : '') } });
      document.body.dispatchEvent(ev); window.__pasteTaken = ev.defaultPrevented; }""", text)
    _wait(page, "document.querySelector('.fe-sheet .fe-data-sum') && document.querySelector('.fe-paper > svg')")
    _drawn(page)


def _drawn(page):
    """The preview has caught up with the last change."""
    page.wait_for_timeout(260)
    _wait(page, "document.querySelector('.fe-paper > svg')")


def _picker(page):
    return page.evaluate("""() => { const d = document.querySelector('.fe-sheet details.fe-data');
      const v = (k) => { const s = d.querySelector(`select[data-map="${k}"]`); return s ? s.value : null; };
      return { open: d.open, sum: d.querySelector('.fe-data-sum').textContent, kind: v('kind'), x: v('x'), series: v('series') || null, error: v('error') || null,
        y: [...d.querySelectorAll('input[data-y]')].filter((c) => c.checked).map((c) => c.dataset.y),
        notes: [...d.querySelectorAll('.fe-data-note')].map((n) => n.textContent), msg: (d.querySelector('.fe-data-msg') || {}).textContent || '',
        check: [...document.querySelectorAll('.fe-info .fe-figcheck')].map((n) => n.textContent) }; }""")


def _preview_marks(page):
    return page.evaluate("""() => { const svg = document.querySelector('.fe-paper > svg');
      const n = (sel) => [...svg.querySelectorAll(sel)].filter((e) => { const r = e.getBoundingClientRect(); return r.width > 0 || r.height > 0; }).length;
      return { points: n('.mark-symbol.role-mark path'), bars: n('.mark-rect.role-mark path'), rules: n('.mark-rule.role-mark line'), lines: n('.mark-line.role-mark path'),
        words: [...svg.querySelectorAll('text')].map((t) => t.textContent) }; }""")


def _save(page):
    page.locator(".fe-sheet .fe-bar .fe-primary").dispatch_event("click")
    _wait(page, "!document.querySelector('.fe-sheet') && document.querySelector('#chat-log .md-visual-chart .rb-chart svg')")
    page.wait_for_timeout(300)


def _block(page):
    """The chart block the answer now holds, read as JSON."""
    content = page.evaluate("window.__rb.S.chat[1].content")
    m = re.search(r"```chart\n(.*?)\n```", content, re.S)
    assert m, content[:300]
    return json.loads(m.group(1))


def _linear(values, pixels, tol=0.8):
    """Whether the pixels are one straight scale of the values (each mark is drawn at its own number)."""
    pairs = sorted(zip(sorted(values), sorted(pixels, reverse=True)))
    (v0, p0), (v1, p1) = pairs[0], pairs[-1]
    assert v1 != v0
    k = (p1 - p0) / (v1 - v0)
    return all(abs(p0 + k * (v - v0) - p) <= tol for v, p in pairs)


@pytest.mark.parametrize("name", list(CASES))
def test_a_pasted_table_is_guessed_and_drawn_with_the_files_own_numbers(page, name):
    text, reads, guess, rows = CASES[name]
    got = page.evaluate("""(text) => { const F = window.RBFigures, t = F.parseTable(text);
      return { delimiter: t.delimiter, header: t.header, decimal: t.decimal, guess: F.guessMap(t), text: t.text }; }""", text)
    assert {k: got[k] for k in reads} == reads
    assert got["guess"] == guess
    assert got["text"] == text  # kept as it was given
    _show(page, CHART)
    _paste(page, text)
    assert page.evaluate("window.__pasteTaken") is True
    pk = _picker(page)
    assert pk["open"] and (pk["kind"], pk["x"], pk["y"], pk["series"], pk["error"]) == (guess["kind"], guess["x"], guess["y"], guess["series"], guess["error"]), pk
    # the figure check has nothing to say, except that columns with no names need some ("Column 1" is no axis title)
    unnamed = ["Check: x axis is titled “Column 1”", "Check: y axis is titled “Column 2”"] if name == "no names" else []
    assert pk["check"] == unnamed, pk["check"]
    _save(page)
    spec = _block(page)
    assert spec["data"] == rows, spec["data"]  # exactly the file's numbers, none retyped or rounded
    assert spec["table"]["text"] == text and spec["table"]["map"] == guess
    assert spec["title"] == CHART["title"]  # the figure keeps its title
    assert page.locator("#chat-log .md-visual-chart .rb-figcheck").count() == (1 if unnamed else 0)
    m = page.evaluate(MARKS)
    ykey = "value" if len(guess["y"]) > 1 else guess["y"][0]
    ys = [r[ykey] for r in rows]
    if guess["kind"] == "bar":
        bars = m["bars"]
        assert len(bars) == len(rows), bars
        ratio = [b["h"] / v for b, v in zip(sorted(bars, key=lambda b: b["x"]), ys)]  # bars stand in the file's order
        assert max(ratio) - min(ratio) < 0.01 * max(ratio), ratio
    else:
        pts = m["points"]
        assert len(pts) == len(rows), (len(pts), len(rows))
        assert _linear(ys, [p["y"] + p["h"] / 2 for p in pts]), (ys, pts)
        xs = [r[guess["x"]] for r in rows]
        assert _linear(xs, [-(p["x"] + p["w"] / 2) for p in pts]), (xs, pts)
    if name == "units":
        assert any(w == "Mass, dry (g)" for w in [t["s"] for t in m["axisTitle"]]), m["axisTitle"]
        bias = page.evaluate("(text) => { const c = window.RBFigures.parseTable(text).columns[2]; return [c.type, c.unit, c.values, c.title]; }", text)
        assert bias == ["number", "V", [300, 350, 400, 450], "Bias (V)"]  # a unit in the cells


def test_other_columns_redraw_and_an_error_column_gives_error_bars(page):
    _show(page, CHART)
    _paste(page, CSV)
    m = _preview_marks(page)
    assert m["points"] == 8 and m["rules"] >= 8, m  # an error bar on every point
    assert "Xe" in m["words"] and "Thrust (mN)" in m["words"] and "Voltage (V)" in m["words"]
    # no error column: no bars
    page.locator('.fe-data select[data-map="error"]').select_option("")
    _drawn(page)
    assert _preview_marks(page)["rules"] == 0
    page.locator('.fe-data select[data-map="error"]').select_option("Thrust err")
    _drawn(page)
    assert _preview_marks(page)["rules"] >= 8
    # another y column: the preview is that column
    page.locator('.fe-data input[data-y="Isp"]').dispatch_event("click")
    page.locator('.fe-data input[data-y="Thrust"]').dispatch_event("click")
    _drawn(page)
    pk = _picker(page)
    assert pk["y"] == ["Isp"] and pk["error"] is None, pk
    m = _preview_marks(page)
    assert "Isp (s)" in m["words"] and "Thrust (mN)" not in m["words"], m["words"]
    # bars sideways for each gas: the kind follows the choice
    page.locator('.fe-data select[data-map="kind"]').select_option("scatter")
    _drawn(page)
    m = _preview_marks(page)
    assert m["lines"] == 0 and m["points"] == 8, m
    # Undo back to the first guess, then all the way to the chart as it was written
    for _ in range(5):
        page.keyboard.press("ControlOrMeta+z")
    _drawn(page)
    pk = _picker(page)
    assert (pk["kind"], pk["y"], pk["error"]) == ("line", ["Thrust"], "Thrust err"), pk
    page.keyboard.press("ControlOrMeta+z")
    _drawn(page)
    assert page.locator(".fe-sheet .fe-data-sum").count() == 0 and page.locator(".fe-sheet textarea.fe-data-in").count() == 1
    assert _preview_marks(page)["points"] == 3  # the three points the AI wrote
    page.keyboard.press("ControlOrMeta+Shift+z")
    _drawn(page)
    assert _preview_marks(page)["points"] == 8
    _save(page)
    assert len(_block(page)["data"]) == 8


def test_the_table_stays_with_the_figure_copy_data_returns_it_and_it_maps_again(page):
    _show(page, CHART)
    _paste(page, CSV)
    _save(page)
    # Copy data (in the row's More menu): the table as it was given, not the rows of the chart
    page.evaluate("window.__clip = null")
    box = page.locator("#chat-log .md-visual-chart")
    box.locator(".rb-figmore-btn").dispatch_event("click")
    assert box.locator(".rb-figmore").is_visible()
    assert [b.inner_text() for b in box.locator(".rb-figmore button").all() if b.is_visible()] == ["Save SVG", "Save PNG", "Save TIFF", "Save EPS", "Copy data", "Show code"]
    box.get_by_role("menuitem", name="Copy data").dispatch_event("click")
    _wait(page, "window.__clip !== null")
    assert page.evaluate("window.__clip") == CSV
    assert not box.locator(".rb-figmore").is_visible()  # the menu closes
    # later: the editor shows the table and its columns again, and another choice keeps the same table
    box.locator(".fe-edit").dispatch_event("click")
    _wait(page, "document.querySelector('.fe-sheet .fe-data-sum') && document.querySelector('.fe-paper > svg')")
    pk = _picker(page)
    assert pk["open"] and "8 rows, 5 columns" in pk["sum"] and pk["y"] == ["Thrust"], pk
    page.locator('.fe-data select[data-map="series"]').select_option("")
    # the only y column cannot be taken away: said, and it stays ticked
    page.locator('.fe-data input[data-y="Thrust"]').dispatch_event("click")
    assert "needs a y column" in page.locator(".fe-sheet .fe-data-msg.fe-bad").inner_text()
    assert _picker(page)["y"] == ["Thrust"]
    page.locator('.fe-data input[data-y="Isp"]').dispatch_event("click")
    page.locator('.fe-data input[data-y="Thrust"]').dispatch_event("click")
    page.locator('.fe-data select[data-map="x"]').select_option("Gas")
    _drawn(page)
    pk = _picker(page)
    assert (pk["kind"], pk["x"], pk["y"]) == ("box", "Gas", ["Isp"]), pk  # four values for each gas: their spread
    _save(page)
    spec = _block(page)
    assert spec["table"]["text"] == CSV and spec["table"]["map"]["x"] == "Gas" and spec["kind"] == "box"
    assert [r["Isp"] for r in spec["data"]] == [1210, 1420, 1590, 1745, 1105, 1310, 1480, 1650]


def test_a_table_over_the_row_limit_says_so(page):
    big = "x,y\n" + "".join(f"{i},{i * 0.5}\n" for i in range(2500))
    _show(page, CHART)
    _paste(page, big)
    pk = _picker(page)
    assert any("2,500 rows" in n and "first 2,000" in n for n in pk["notes"]), pk
    assert page.locator(".fe-sheet .fe-data-cap").count() == 1
    _save(page)
    spec = _block(page)
    assert len(spec["data"]) == 2000 and spec["data"][-1] == {"x": 1999, "y": 999.5}
    assert spec["table"]["text"] == "x,y\n" + "".join(f"{i},{i * 0.5}\n" for i in range(2000))
    # and text that is no table is refused with a reason, the chart left as it was
    _show(page, CHART)
    page.locator("#chat-log .md-visual-chart .fe-edit").dispatch_event("click")
    _wait(page, "document.querySelector('.fe-sheet textarea.fe-data-in')")
    page.evaluate("document.querySelector('.fe-sheet details.fe-data').open = true")
    page.locator(".fe-sheet textarea.fe-data-in").fill("only words here\nand more words\n")
    page.locator(".fe-sheet .fe-data-use").dispatch_event("click")
    _wait(page, "document.querySelector('.fe-sheet .fe-data-msg.fe-bad')")
    assert "numbers" in page.locator(".fe-sheet .fe-data-msg").inner_text()
    assert page.locator(".fe-sheet .fe-data-sum").count() == 0


def _drop(page, selector, name, text, mime):
    dt = page.evaluate_handle("([name, text, mime]) => { const dt = new DataTransfer(); dt.items.add(new File([text], name, { type: mime })); return dt; }", [name, text, mime])
    for ev in ("dragenter", "dragover", "drop"):
        page.dispatch_event(selector, ev, {"dataTransfer": dt})


def test_a_file_dropped_on_the_chart_or_on_the_editor(page):
    _show(page, CHART)
    _drop(page, "#chat-log .md-visual-chart .md-visual-fig", "run 12.tsv", TSV, "text/tab-separated-values")
    _wait(page, "document.querySelector('.fe-sheet .fe-data-sum') && document.querySelector('.fe-paper > svg')")
    _drawn(page)
    pk = _picker(page)
    assert pk["sum"].startswith("run 12.tsv: 4 rows, 3 columns, set apart by tabs") and pk["y"] == ["probe A", "probe B"], pk
    assert page.evaluate("document.querySelector('#drop-overlay').hidden") is True  # not the sheet for PDFs
    # another file dropped on the editor replaces it
    _drop(page, ".fe-sheet .fe-view", "rates.csv", SEMI, "text/csv")
    _wait(page, "(document.querySelector('.fe-sheet .fe-data-sum') || {}).textContent.startsWith('rates.csv')")
    _drawn(page)
    pk = _picker(page)
    assert "decimal commas" in pk["sum"] and pk["x"] == "Temperatur" and pk["y"] == ["Rate"], pk
    _save(page)
    spec = _block(page)
    assert spec["table"]["name"] == "rates.csv" and [r["Rate"] for r in spec["data"]] == [1.25, 1.5, 2.125, 3.0625, 4.75]
    # a PDF dropped on a chart is not a table: the editor stays shut
    _show(page, CHART)
    got = page.evaluate("""() => { const dt = new DataTransfer(); dt.items.add(new File(['%PDF-1.4'], 'paper.pdf', { type: 'application/pdf' }));
      const ev = new DragEvent('drop', { bubbles: true, cancelable: true, dataTransfer: dt });
      window.addEventListener('drop', (e) => e.stopImmediatePropagation(), { capture: true, once: true });  // the app's own import is not under test
      document.querySelector('#chat-log .md-visual-chart .md-visual-fig').dispatchEvent(ev); return ev.defaultPrevented; }""")
    assert got is False and page.locator(".fe-sheet").count() == 0


def test_the_ai_is_asked_only_for_the_mapping_and_sees_three_sample_rows(page):
    rows = [(i, 1000.5 + 7 * i, 5000.25 + 13 * i, "ab"[i % 2]) for i in range(40)]
    text = "step,alpha (mV),beta (mV),arm\n" + "".join(f"{a},{b},{c},{d}\n" for a, b, c, d in rows)
    asked = []

    def answer(route):
        asked.append(route.request.post_data_json)
        # an answer that also tries to give numbers: they are not used
        route.fulfill(json={"src": json.dumps({"kind": "scatter", "title": "Beta against alpha", "x": "alpha", "y": ["beta"], "series": "arm",
                                              "error": None, "data": [{"alpha": 1, "beta": 2, "arm": "zz"}]})})
    page.route("**/api/blocks/repair", answer)
    try:
        _show(page, CHART)
        _paste(page, text)
        assert _picker(page)["x"] == "step"
        page.locator(".fe-sheet .fe-data-ask").fill("beta against alpha for each arm")
        page.locator(".fe-sheet .fe-data-aibtn").dispatch_event("click")
        _wait(page, "(document.querySelector('.fe-sheet .fe-data-msg') || {}).textContent.includes('Your AI chose')")
        _drawn(page)
    finally:
        page.unroute("**/api/blocks/repair")
    assert len(asked) == 1
    body = asked[0]
    assert set(body) == {"lang", "src", "error", "asked"} and body["lang"] == "chart" and body["asked"] is True
    sent = json.loads(body["src"])
    assert sent["asked"] == "beta against alpha for each arm"
    assert [c["name"] for c in sent["table"]["columns"]] == ["step", "alpha", "beta", "arm"]
    assert [c["type"] for c in sent["table"]["columns"]] == ["number", "number", "number", "text"]
    assert sent["table"]["rows"] == 40
    assert sent["table"]["sample"] == [[str(a), str(b), str(c), d] for a, b, c, d in rows[:3]]  # three rows, as written
    whole = json.dumps(body)
    for a, b, c, _ in rows[3:]:  # nothing of any other row is in the request
        assert str(b) not in whole and str(c) not in whole, (a, b, c)
    assert "data" not in sent
    pk = _picker(page)
    assert (pk["kind"], pk["x"], pk["y"], pk["series"]) == ("scatter", "alpha", ["beta"], "arm"), pk
    _save(page)
    spec = _block(page)
    assert spec["title"] == "Beta against alpha"
    assert spec["data"] == [{"alpha": b, "beta": c, "arm": d} for _, b, c, d in rows]  # the table's numbers, not the answer's


def test_a_mermaid_chart_given_a_table_becomes_a_chart_block(page):
    _show(page, 'xychart-beta\n  title "Sales"\n  x-axis [jan, feb, mar]\n  y-axis "Revenue" 0 --> 100\n  bar [10, 50, 80]', lang="mermaid")
    _paste(page, NOHEAD)
    _save(page)
    content = page.evaluate("window.__rb.S.chat[1].content")
    assert "```mermaid" not in content and "xychart" not in content
    spec = _block(page)
    assert spec["table"]["text"] == NOHEAD and [r["Column 2"] for r in spec["data"]] == [2.5, 3.5, 5.25, 8, 13.125]
    assert len(page.evaluate(MARKS)["points"]) == 5


def test_pasting_while_typing_elsewhere_is_left_alone(page):
    """The chart takes a pasted table only after a click on it: a table pasted into the chat's box stays there."""
    _show(page, CHART)
    taken = page.evaluate("""(text) => { const ev = new Event('paste', { bubbles: true, cancelable: true });
      Object.defineProperty(ev, 'clipboardData', { value: { getData: () => text } });
      document.querySelector('#chat-input').dispatchEvent(ev); return ev.defaultPrevented; }""", CSV)
    assert taken is False and page.locator(".fe-sheet").count() == 0
    # a click on the chart, then a key typed: no longer the chart's
    page.evaluate("document.querySelector('#chat-log .md-visual-chart .md-visual-fig').dispatchEvent(new PointerEvent('pointerdown', { bubbles: true }))")
    assert page.locator("#chat-log .md-visual-chart.fe-picked").count() == 1
    page.keyboard.press("a")
    assert page.locator("#chat-log .md-visual-chart.fe-picked").count() == 0
