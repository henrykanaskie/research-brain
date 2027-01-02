"""Three things said after the fact: a check that is picked up again from its checkpoint is followed until it is done
(static/novelty.js), and a citation moved to another page says so even when its words name no page (static/citecheck.js). And that there is nothing to export (static/export.js)."""
import json

import pytest

pytest.importorskip("playwright.sync_api")
from playwright.sync_api import expect  # noqa: E402


def _open(ctx, server):
    page = ctx.new_page()
    page.errors = []
    page.on("pageerror", lambda e: page.errors.append(str(e)))
    page.goto(server["base"] + "/")
    page.wait_for_function("window.__rb && window.__rb.S && window.RBCiteCheck && window.__rbNovelty")
    return page


def test_a_check_resumed_from_its_checkpoint_is_followed_until_it_ends(ctx, server):
    page = _open(ctx, server)
    run = {"id": "r1", "idea": "An idea", "title": "An idea", "counts": {}, "papers": [], "created": "2027-01-01T00:00:00Z"}
    asked = []

    def answer(route):
        if route.request.method == "POST":
            asked.append("resume")
            body = {"run": {**run, "status": "running"}}
        elif "resume" in asked:
            asked.append("look")
            body = {**run, "status": "error", "error": "Stopped for good."}
        else:
            body = {**run, "status": "error", "error": "The connection was lost.", "resumable": True}
        route.fulfill(content_type="application/json", body=json.dumps(body))
    page.route("**/api/novelty/runs/r1**", answer)
    page.evaluate("window.__rbNovelty.openRun('r1')")
    page.get_by_role("button", name="Resume from checkpoint").first.click()
    expect(page.get_by_text("Stopped for good.").first).to_be_visible(timeout=10_000)
    assert asked[:2] == ["resume", "look"]
    expect(page.get_by_text("Could not resume")).to_have_count(0)
    assert not page.errors, page.errors


def test_a_moved_citation_whose_words_name_no_page_says_the_page(ctx, server):
    page = _open(ctx, server)
    got = page.evaluate("""() => {
      const body = document.createElement('div');
      body.innerHTML = '<p>It falls <a class="cite" href="/viewer/a-paper#page=3">as they show</a>.</p>';
      document.body.appendChild(body);
      window.RBCiteCheck.mark(body, { cites: [{ id: 'a-paper', page: 3, n: 0, status: 'moved', to: 5 }] });
      const a = body.querySelector('a');
      return [a.getAttribute('href'), a.dataset.ccNote, a.title, a.textContent];
    }""")
    assert got[0] == "/viewer/a-paper#page=5" and got[1] == "see p. 5" and "The answer said p. 3" in got[2]
    assert got[3] == "as they show"
    assert not page.errors, page.errors


def test_export_with_nothing_to_export_says_so(ctx, server):
    page = _open(ctx, server)
    for search, said in (("", "Your library is empty"), ("zzqqxx", "nothing to export")):
        page.locator("#search-input").fill(search)
        page.wait_for_timeout(1000)
        page.evaluate("document.getElementById('btn-export').click()")
        expect(page.get_by_text(said).first).to_be_visible(timeout=10_000)
    assert not page.errors, page.errors
