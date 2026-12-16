"""Deep research in Ask: the mode in the answer-mode menu, the preview's aspects, searches and depth (Thorough or
Exhaustive), the running card's live counts and Stop, then the report in the chat: citations [P2] open the paper
with Open and Add to library, every cited paper is listed with the same buttons, and "What was examined" shows the
funnel, the searches and the citation rounds. The paper indexes and the run are stubbed (no network).

Run:  python -m pytest -q tests/e2e/test_deep_research_e2e.py
"""
from __future__ import annotations

import json

import pytest

pytest.importorskip("playwright.sync_api")
from playwright.sync_api import expect  # noqa: E402

PLAN = {"title": "", "idea": "Breathing mode in Hall thrusters", "parts": [{"name": "Mechanism", "text": "what drives it"},
        {"name": "Control", "text": "how to suppress it"}], "queries": ["hall thruster breathing mode", "ionization oscillation hall"],
        "online": True, "online_why": "", "ai": True, "ai_why": "", "planned_by_ai": True, "plan_error": "", "typed": True}


def _paper(i, **kw):
    return {"title": f"Breathing mode paper {i}", "year": 2010 + i, "authors": ["A. Researcher"], "venue": "J. Test",
            "doi": f"10.1/bm{i}", "url": f"https://doi.org/10.1/bm{i}", "handle": f"P{i}", "rel": "high", "library_id": "",
            "abstract": f"Abstract {i}.", "key": f"external:doi:10.1/bm{i}", **kw}


DONE = {"id": "run1", "kind": "topic", "depth": "thorough", "status": "done", "running": False, "online": True, "ai": True,
        "title": "", "idea": "Breathing mode in Hall thrusters", "started_at": "2026-12-03T10:00:00+00:00",
        "finished_at": "2026-12-03T10:14:00+00:00", "examined": 820, "tokens": 90000, "errors": [], "stopped": False,
        "counts": {"examined": 820, "relevant": 3, "high": 3, "some": 0, "read": 2},
        "years": {"2011": 1, "2012": 1, "2013": 1},
        "report": "## Overview\nThe breathing mode is an ionization instability [P1, P2].\n\n## Where to start reading\n- Start with [P3].",
        "papers": [_paper(1, note="Measured it at 20 kHz.", read_from="preprint on arXiv"), _paper(2), _paper(3)],
        "coverage": {"funnel": {"found": 820, "from_searches": 600, "from_citations": 200, "screened_by_ai": 500, "screened_locally": 320,
                                "relevant": 3, "high": 3, "read_in_full": 2, "abstract_only": 1},
                     "sources": ["OpenAlex", "arXiv", "Semantic Scholar"], "saturated": True, "refined": ["predator prey ionization"],
                     "searches": [{"query": "hall thruster breathing mode", "source": "OpenAlex", "found": 50, "new": 50, "error": "", "stage": "your searches"}],
                     "rounds": [{"round": 1, "seeds": 12, "found": 150, "new_relevant": 9}, {"round": 2, "seeds": 9, "found": 50, "new_relevant": 0}],
                     "read": [], "unread": [{"title": "Breathing mode paper 2", "why": "no free copy found"}], "errors": []}}
RUNNING = {**DONE, "status": "running", "running": True, "stage": "screening", "examined": 410, "screened": 200, "relevant": 37, "read": 0,
           "report": "", "papers": [], "coverage": {}}


def test_deep_research_from_the_mode_menu_to_a_report_you_can_add_papers_from(ctx, server):
    page = ctx.new_page()
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    sent = {}
    state = {"run": RUNNING}

    def plan(route):
        sent["plan"] = json.loads(route.request.post_data or "{}")
        route.fulfill(json=PLAN)

    def start(route):
        if route.request.method != "POST":
            return route.fallback()
        sent["start"] = json.loads(route.request.post_data or "{}")
        route.fulfill(status=202, json={"run": RUNNING, "online": True, "ai": True})

    def stop(route):
        sent["stop"] = True
        state["run"] = DONE
        route.fulfill(json={"stopping": True})
    page.route("**/api/novelty/plan", plan)
    page.route("**/api/novelty", start)
    page.route("**/api/novelty/runs/run1/stop", stop)
    page.route("**/api/novelty/runs/run1", lambda r: r.fulfill(json=state["run"]))
    page.route("**/api/import/lookup", lambda r: r.fulfill(json={"id": "n-added", "title": "Breathing mode paper 2", "type": "paper"}))
    page.goto(server["base"] + "/")
    page.wait_for_function("window.__rb && window.__rb.S && window.__rbNovelty")
    page.evaluate("localStorage.setItem('rb.chatMode', JSON.stringify('quick'))")
    page.locator("#btn-chat").click()
    # the mode menu has Deep research
    page.locator("#btn-chat-mode").click()
    page.locator(".cmp-mode-menu button", has_text="Deep research").click()
    expect(page.locator("#btn-chat-mode")).to_have_attribute("aria-label", "Answer mode: Deep research")
    expect(page.locator("#chat-input")).to_have_attribute("placeholder", "Name a subject for deep research: what you want the literature on")
    page.locator("#chat-input").fill("Breathing mode in Hall thrusters")
    page.keyboard.press("Enter")
    # the preview: aspects, searches, depth (Thorough chosen), nothing sent to the indexes yet
    card = page.locator(".nv-card").last
    expect(card).to_contain_text("Deep research: what will be searched")
    assert sent["plan"]["kind"] == "topic" and sent["plan"]["depth"] == "thorough"
    expect(card.locator(".nv-h", has_text="Aspects of the subject")).to_be_visible()
    depth = card.locator(".nv-depth button")
    expect(depth).to_have_text(["Thorough", "Exhaustive"])
    expect(depth.nth(0)).to_have_attribute("aria-pressed", "true")
    depth.nth(1).click()
    expect(card).to_contain_text("~1500 abstracts")
    card.get_by_role("button", name="Start deep research").click()
    # running: live counts and Stop (and so the start request has been answered)
    expect(card).to_contain_text("Deep research, running")
    assert sent["start"]["kind"] == "topic" and sent["start"]["depth"] == "exhaustive" and sent["start"]["queries"] == PLAN["queries"]
    expect(card.locator(".nv-progress")).to_have_text("410 papers found · 200 screened · 37 relevant")
    card.get_by_role("button", name="Stop and write up").click()
    # done: the report in the chat, citations as buttons
    expect(card.locator(".nv-report")).to_contain_text("The breathing mode is an ionization instability", timeout=8000)
    cites = card.locator(".nv-report .nv-cite")
    expect(cites).to_have_text(["1", "2", "3"])
    assert sent.get("stop")
    cites.nth(1).click()
    pop = page.locator(".nv-pop")
    expect(pop).to_be_visible()
    expect(pop).to_contain_text("Breathing mode paper 2")
    # the chat still gliding to its place (a scroll) keeps the paper beside its citation: it closed on any scroll,
    # so on a slow machine it was gone before its links could be used
    top = pop.bounding_box()["y"]
    page.evaluate("() => { const l = document.querySelector('#chat-log'); l.style.paddingBottom = '300px'; l.scrollTop += 30; }")
    expect(pop).to_be_visible()
    page.wait_for_function("(t) => Math.abs(document.querySelector('.nv-pop').getBoundingClientRect().top - (t - 30)) < 2", arg=top)
    expect(pop.get_by_role("link", name="Open")).to_have_attribute("href", "https://doi.org/10.1/bm2")
    pop.get_by_role("button", name="Add to library").click()
    expect(pop.get_by_role("button", name="In your library")).to_be_visible()
    page.keyboard.press("Escape")
    expect(pop).to_be_hidden()
    # every cited paper is listed with Open and Add to library; the full-text note shows
    listed = card.locator("details.nv-list").first
    expect(listed.locator("summary")).to_have_text("Papers the report cites (3)")
    expect(listed.locator(".nv-mini")).to_have_count(3)
    expect(listed.locator(".nv-mini").first).to_contain_text("Measured it at 20 kHz.")
    expect(listed.locator(".nv-mini").first.get_by_role("button", name="Add to library")).to_be_visible()
    # what was examined
    cov = card.locator("details.nv-cov")
    cov.locator("summary").click()
    expect(cov).to_contain_text("820 papers found")
    expect(cov).to_contain_text("500 screened by")
    expect(cov).to_contain_text("reached saturation")
    expect(cov).to_contain_text("predator prey ionization")
    expect(cov.locator("table.nv-qs").first.locator("tr")).to_have_count(3)  # header and two rounds
    expect(cov).to_contain_text("no free copy found")
    # the full report sheet has the same report and citations
    card.get_by_role("button", name="Full report").click()
    expect(page.locator(".nv-sheet .nv-report .nv-cite")).to_have_count(3)
    assert not errors, errors


def test_an_answer_that_needed_more_says_what_it_searched_and_offers_deep_research(ctx, server):
    """The AI asked once for more of the library ([[search:]]) and suggested a deep research run: the answer is
    asked again on its own, notes "Searched your library for …", and a button starts Deep research on the subject."""
    import base64
    import urllib.request
    req = urllib.request.Request(server["base"] + "/api/notes", method="POST", headers={"Content-Type": "application/json"},
                                 data=json.dumps({"type": "paper", "title": "Hall thruster oscillations", "abstract": "Breathing mode."}).encode())
    urllib.request.urlopen(req, timeout=30).close()
    md = "Let me look.\n[[search: breathing mode]]\n[[deep research: Hall thruster breathing mode]]"
    q = "What drives it? FAKE-ANSWER:" + base64.urlsafe_b64encode(md.encode()).decode()
    page = ctx.new_page()
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    bodies = []
    page.on("request", lambda r: bodies.append(json.loads(r.post_data or "{}")) if r.url.endswith("/api/chat/stream") else None)
    page.route("**/api/novelty/plan", lambda r: r.fulfill(json=PLAN))
    page.goto(server["base"] + "/")
    page.wait_for_function("window.__rb && window.__rb.S && window.__rbNovelty")
    page.evaluate("localStorage.setItem('rb.chatMode', JSON.stringify('quick'))")
    page.locator("#btn-chat").click()
    page.locator("#chat-input").fill(q)
    page.keyboard.press("Enter")
    msg = page.locator("#chat-log .msg.assistant").last
    expect(msg.locator(".msg-note", has_text="Searched your library for “breathing mode”")).to_be_visible(timeout=15000)
    page.wait_for_function("() => !window.__rb.S.chatBusy && !window.__rb.S.chatReadNext", timeout=15000)
    assert len(bodies) == 2 and bodies[1]["searches"] == ["breathing mode"] and "searches" not in bodies[0], bodies
    expect(msg.locator(".msg-body")).not_to_contain_text("[[")
    deep = msg.locator(".msg-deep").get_by_role("button", name="Deep research: Hall thruster breathing mode")
    expect(deep).to_be_visible()
    deep.click()
    card = page.locator(".nv-card").last
    expect(card).to_contain_text("Deep research: what will be searched")
    assert not errors, errors


def test_what_was_examined_gives_the_record_for_a_methods_section(ctx, server):
    """A finished deep run's "What was examined" has the record for a methods section (app/runrecord.py): the
    paragraph and the flow table to copy, and the files to save, made by the server from the stored run. This run
    was made before records were kept, so the paragraph has its counts and says what was not recorded."""
    from pathlib import Path
    state = Path(server["vault"]) / "state"
    state.mkdir(parents=True, exist_ok=True)
    run = {k: v for k, v in DONE.items() if k not in ("running", "tokens")} | {"id": "rec1", "note_id": "", "parts": PLAN["parts"], "queries": PLAN["queries"]}
    (state / "novelty.json").write_text(json.dumps({"runs": [run]}), encoding="utf-8")
    page = ctx.new_page()
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(server["base"] + "/")
    page.wait_for_function("window.__rb && window.__rb.S && window.__rbNovelty && window.RBCopy")
    page.evaluate("""() => { window.__copied = []; const real = window.RBCopy.copy;
      window.RBCopy.copy = (t) => { window.__copied.push(String(t)); return real(t).catch(() => true); }; }""")
    page.evaluate("window.__rbNovelty.openRun('rec1')")
    cov = page.locator(".nv-sheet details.nv-cov")
    cov.locator("summary").click()
    row = cov.locator(".nv-rec")
    expect(row.locator("button")).to_have_text(["Copy paragraph", "Copy flow table", "Save methods", "Save data", "Save searches"])
    # a report that was written is not followed by "couldn't write the report" (it was, whenever its check found nothing)
    expect(page.locator(".nv-sheet .nv-report")).to_be_visible()
    expect(page.locator(".nv-sheet .nv-nowrite")).to_have_count(0)
    row.get_by_role("button", name="Copy paragraph").click()
    expect(page.locator(".toast", has_text="Methods paragraph copied.")).to_be_visible()
    text = page.evaluate("window.__copied[0]")
    assert text.startswith("The literature search was run on 3 December 2026 (10:00 to 10:14 UTC) with research brain (version not recorded)"), text
    assert "820 unique records remained" in text and "Titles and abstracts of 500 records were screened" in text and "Not recorded for this run: " in text
    row.get_by_role("button", name="Copy flow table").click()
    expect(page.locator(".toast", has_text="Flow table copied.")).to_be_visible()
    table = page.evaluate("window.__copied[1]")
    assert "| Identification | Unique records | 820 |" in table and "| Identification | Duplicates removed | not recorded |" in table
    for label, ext, has in (("Save methods", "md", "# Search methods"), ("Save data", "json", '"unique": 820'), ("Save searches", "csv", "hall thruster breathing mode,OpenAlex")):
        with page.expect_request(lambda r: r.url.endswith("/api/save-file")) as req:
            row.get_by_role("button", name=label).click()
        body = json.loads(req.value.post_data or "{}")
        assert body["name"] == f"search-record-2026-12-03-rec1.{ext}" and has in body["text"], body
    assert not errors, errors
    (state / "novelty.json").unlink()
