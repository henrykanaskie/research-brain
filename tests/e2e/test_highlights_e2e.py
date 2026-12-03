"""Highlights in the PDF viewer (also where the browser extension sends PDFs) mark exactly the selected
characters, never the whole line; a highlight's colour, note and deletion (with Undo) are edited from the
page or the sidebar; "Remove highlight" on a selection deletes what it touches; the same passage on a page
twice re-anchors to the copy that was highlighted. Chromium and WebKit.

Run:   python -m pytest -q tests/e2e/test_highlights_e2e.py
"""
from __future__ import annotations

import io
import json
import sys
import urllib.request

import pytest

from rb_testserver import run_server

try:
    from playwright.sync_api import expect, sync_playwright
except ImportError:  # pragma: no cover
    pytest.skip("playwright is not installed", allow_module_level=True)
pytest.importorskip("reportlab")

MOD = "Meta" if sys.platform == "darwin" else "Control"
LINE1 = "The sheath edge forms where the Bohm criterion holds, and the sheath edge moves with the bias."
LINE2 = "Debye lengths set the thickness of a collisionless sheath in front of the wall."


def _pdf(title: str = "Highlight precision zqh document") -> bytes:
    from reportlab.lib.pagesizes import letter
    from reportlab.pdfgen import canvas
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=letter)
    c.setTitle(title)
    c.setFont("Helvetica", 16)
    c.drawString(72, 700, title)
    c.setFont("Helvetica", 11)
    c.drawString(72, 660, LINE1)
    c.drawString(72, 640, LINE2)
    c.drawString(72, 610, "Wall losses depend on the secondary electron emission coef-")  # a word broken at the line end
    c.drawString(72, 595, "ficient of the wall material, as discussed below.")
    c.showPage()
    c.save()
    return buf.getvalue()


def _api(base, method, path, body=None):
    req = urllib.request.Request(base + path, method=method, data=None if body is None else json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.load(r)


@pytest.fixture(scope="module")
def srv(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("hl")
    with run_server(tmp / "vault", env={"RB_CITES_ON_IMPORT": "0", "RB_WATCH": "0"}) as s:
        yield s


def _paper(srv, pw_request, title: str = "Highlight precision zqh document"):
    r = pw_request.post(srv.base + "/api/import/pdf?quick=1",
                        multipart={"file": {"name": "zqh.pdf", "mimeType": "application/pdf", "buffer": _pdf(title)}})
    assert r.ok, r.text()
    return r.json()["id"]


def _drag(page, line_text, sub, nth=0):
    """Drag the mouse over exactly `sub` (its nth copy) inside the text-layer span holding `line_text`."""
    pts = page.evaluate("""([sub, nth]) => {
      // the page's text nodes, in order (a line can be several spans; marks split nodes too)
      const nodes = [], w = document.createTreeWalker(document.querySelector('.page[data-page="1"] .textLayer'), NodeFilter.SHOW_TEXT);
      for (let n = w.nextNode(); n; n = w.nextNode()) nodes.push(n);
      let all = "", starts = [];
      for (const n of nodes) { starts.push(all.length); all += n.nodeValue; }
      let i = -1; for (let k = 0; k <= nth; k++) { i = all.indexOf(sub, i + 1); if (i < 0) return null; }
      const at = (pos) => { let k = starts.length - 1; while (k > 0 && starts[k] > pos) k--; return [nodes[k], pos - starts[k]]; };
      const r = document.createRange();
      let [n0, o0] = at(i); r.setStart(n0, o0); r.setEnd(n0, o0 + 1); const a = r.getBoundingClientRect();
      let [n1, o1] = at(i + sub.length - 1); r.setStart(n1, o1); r.setEnd(n1, o1 + 1); const b = r.getBoundingClientRect();
      return [{x: a.left + 0.5, y: a.top + a.height / 2}, {x: b.right - 0.5, y: b.top + b.height / 2}];
    }""", [sub, nth])
    assert pts, (line_text, sub)
    page.mouse.move(pts[0]["x"], pts[0]["y"])
    page.mouse.down()
    page.mouse.move(pts[1]["x"], pts[1]["y"], steps=12)
    page.mouse.up()


def _drag_from_to(page, first, last):
    """Drag from the first character of `first` to the last character of `last` (page 1's text, in order)."""
    pts = page.evaluate("""([a, z]) => {
      const nodes = [], w = document.createTreeWalker(document.querySelector('.page[data-page="1"] .textLayer'), NodeFilter.SHOW_TEXT);
      for (let n = w.nextNode(); n; n = w.nextNode()) nodes.push(n);
      let all = "", st = []; for (const n of nodes) { st.push(all.length); all += n.nodeValue; }
      const i = all.indexOf(a), j = all.indexOf(z, i) + z.length - 1;
      if (i < 0 || j < i) return null;
      const at = (pos) => { let k = st.length - 1; while (k > 0 && st[k] > pos) k--; return [nodes[k], pos - st[k]]; };
      const r = document.createRange();
      let [n0, o0] = at(i); r.setStart(n0, o0); r.setEnd(n0, o0 + 1); const A = r.getBoundingClientRect();
      let [n1, o1] = at(j); r.setStart(n1, o1); r.setEnd(n1, o1 + 1); const B = r.getBoundingClientRect();
      return [{x: A.left + 0.5, y: A.top + A.height / 2}, {x: B.right - 0.5, y: B.top + B.height / 2}];
    }""", [first, last])
    assert pts, (first, last)
    page.mouse.move(pts[0]["x"], pts[0]["y"])
    page.mouse.down()
    page.mouse.move(pts[1]["x"], pts[1]["y"], steps=12)
    page.mouse.up()


def _marked(page, fid=None):
    sel = f'mark.rb-hl[data-frag="{fid}"]' if fid else "mark.rb-hl"
    return page.evaluate(f"""() => [...document.querySelectorAll('.page .textLayer {sel}')].map((m) => m.textContent).join('')""")


@pytest.mark.parametrize("engine", ["chromium", "webkit"])
def test_pdf_highlights_are_exact_and_editable(srv, engine):
    with sync_playwright() as pw:
        try:
            b = getattr(pw, engine).launch()
        except Exception as e:  # noqa: BLE001
            pytest.skip(f"no {engine}: {str(e).splitlines()[0]}")
        ctx = b.new_context(viewport={"width": 1300, "height": 900}, bypass_csp=True)
        ctx.set_default_timeout(15_000)
        nid = _paper(srv, ctx.request)
        page = ctx.new_page()
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(f"{srv.base}/viewer/{nid}")
        expect(page.locator(".page[data-page='1'] .textLayer span", has_text="Bohm criterion")).to_be_visible(timeout=30_000)

        # 1. part of a line: exactly "Bohm criterion" is marked, not the line it sits on
        _drag(page, LINE1, "Bohm criterion")
        expect(page.locator("#hlBtn")).to_be_visible()
        page.click("#hlBtn")
        expect(page.locator("#fragItems .frag")).to_have_count(1)
        f1 = _api(srv.base, "GET", f"/api/notes/{nid}")["fragments"][0]
        assert f1["quote"] == "Bohm criterion"
        assert _marked(page) == "Bohm criterion"
        # the line's span holds more than the mark: the rest of it isn't highlighted
        # the spans the mark sits in hold more than the mark: the rest of the line isn't highlighted
        around = page.evaluate("() => [...new Set([...document.querySelectorAll('mark.rb-hl')].map((m) => m.closest('span[role=presentation]')))].map((s) => s.textContent).join('')")
        assert len(around) > len("Bohm criterion"), around
        whole = page.evaluate("() => [...document.querySelectorAll('.page[data-page=\"1\"] .textLayer span[role=presentation]')].map((s) => s.textContent).join('')")
        assert LINE1.replace(" ", "") in whole.replace(" ", "")

        # 2. the second copy of a repeated phrase: anchored to that copy after a reload
        _drag(page, LINE1, "sheath edge", nth=1)
        page.click("#hlBtn")
        expect(page.locator("#fragItems .frag")).to_have_count(2)
        page.reload()
        expect(page.locator("mark.rb-hl").first).to_be_attached(timeout=30_000)
        frags = _api(srv.base, "GET", f"/api/notes/{nid}")["fragments"]
        f2 = next(f for f in frags if f["quote"] == "sheath edge")
        assert f2["selector"] and f2["selector"]["prefix"]
        before = page.evaluate("""(id) => { const m = document.querySelector(`mark.rb-hl[data-frag="${id}"]`);
          const tl = m.closest('.textLayer'); const r = document.createRange();
          r.setStart(tl, 0); r.setEndBefore(m); return r.toString().replace(/\\s+/g, ' '); }""", f2["id"])
        assert before.endswith("holds, and the "), before
        assert _marked(page, f2["id"]) == "sheath edge" and _marked(page, f1["id"]) == "Bohm criterion"

        # 3. click a highlight: its menu changes the colour (page and server)
        page.locator(f'mark.rb-hl[data-frag="{f1["id"]}"]').first.click()
        menu = page.locator("#hlMenu")
        expect(menu).to_be_visible()
        menu.get_by_role("button", name="Yellow").click()
        expect(page.locator(f'mark.rb-hl.c-yellow[data-frag="{f1["id"]}"]').first).to_be_attached()
        assert next(f for f in _api(srv.base, "GET", f"/api/notes/{nid}")["fragments"] if f["id"] == f1["id"])["color"] == "yellow"

        # 4. its note, written in the sidebar (Add note, Cmd/Ctrl+Enter)
        page.keyboard.press("Escape")
        card = page.locator(f'#fragItems .frag[data-id="{f1["id"]}"]')
        card.hover()
        card.get_by_role("button", name="Add note").click()
        ta = card.locator("textarea")
        expect(ta).to_be_focused()
        ta.fill("The ions reach the sound speed here.")
        ta.press(f"{MOD}+Enter")
        expect(card.locator(".b")).to_contain_text("The ions reach the sound speed here.")
        assert next(f for f in _api(srv.base, "GET", f"/api/notes/{nid}")["fragments"] if f["id"] == f1["id"])["body"] == \
            "The ions reach the sound speed here."

        # 5. delete from the page's menu, then Undo brings it back (colour and note too)
        page.locator(f'mark.rb-hl[data-frag="{f1["id"]}"]').first.click()
        menu.get_by_role("menuitem", name="Delete").click()
        expect(page.locator("#fragItems .frag")).to_have_count(1)
        assert "Bohm" not in _marked(page)
        assert all(f["quote"] != "Bohm criterion" for f in _api(srv.base, "GET", f"/api/notes/{nid}")["fragments"])
        page.locator("#toast").get_by_role("button", name="Undo").click()
        expect(page.locator("#fragItems .frag")).to_have_count(2)
        back = next(f for f in _api(srv.base, "GET", f"/api/notes/{nid}")["fragments"] if f["quote"] == "Bohm criterion")
        assert back["color"] == "yellow" and back["body"] == "The ions reach the sound speed here."
        expect(page.locator(f'mark.rb-hl.c-yellow[data-frag="{back["id"]}"]').first).to_be_attached()

        # 6. select over a highlight: "Remove highlight" deletes it
        _drag(page, LINE1, "sheath edge", nth=1)
        expect(page.locator("#unHlBtn")).to_be_visible()
        page.click("#unHlBtn")
        expect(page.locator("#fragItems .frag")).to_have_count(1)
        assert all(f["quote"] != "sheath edge" for f in _api(srv.base, "GET", f"/api/notes/{nid}")["fragments"])
        assert _marked(page) == "Bohm criterion"

        # 7. a word broken at a line end ("coef-" / "ficient"): the whole passage is marked, and again after a reload
        _drag_from_to(page, "secondary", "ficient")
        page.click("#hlBtn")
        expect(page.locator("#fragItems .frag")).to_have_count(2)
        fh = next(f for f in _api(srv.base, "GET", f"/api/notes/{nid}")["fragments"] if "secondary" in f["quote"])
        assert fh["quote"] == "secondary electron emission coefficient"
        assert _marked(page, fh["id"]).replace(" ", "") == "secondaryelectronemissioncoefficient"
        page.reload()
        expect(page.locator(f'mark.rb-hl[data-frag="{fh["id"]}"]').first).to_be_attached(timeout=30_000)
        assert _marked(page, fh["id"]).replace(" ", "") == "secondaryelectronemissioncoefficient"

        # 8. deleted in another window (the extension, the app): the open viewer follows without a reload
        bohm = next(f for f in _api(srv.base, "GET", f"/api/notes/{nid}")["fragments"] if f["quote"] == "Bohm criterion")
        expect(page.locator("#fragItems .frag")).to_have_count(2)
        _api(srv.base, "DELETE", f"/api/fragments/{bohm['id']}")
        expect(page.locator("#fragItems .frag")).to_have_count(1)
        assert "Bohm" not in _marked(page)

        # 9. deleted here: still restorable from "Recently deleted" after the Undo toast is gone
        page.locator(f'mark.rb-hl[data-frag="{fh["id"]}"]').first.click()
        menu.get_by_role("menuitem", name="Delete").click()
        expect(page.locator("#fragItems .frag")).to_have_count(0)
        page.evaluate("document.getElementById('toast').className = ''")
        page.locator("#fragItems .deleted").get_by_role("button", name="Restore").first.click()
        expect(page.locator("#fragItems .frag")).to_have_count(1)

        expect(page.locator(f'mark.rb-hl[data-frag="{fh["id"]}"]').first).to_be_attached()
        b.close()
    assert not errors, errors


@pytest.mark.parametrize("engine", ["chromium", "webkit"])
def test_restore_survives_late_lists_and_says_when_it_fails(srv, engine):
    """The sidebar never loses a restored highlight to a list of highlights that was asked for before the restore
    and answered after it, whichever order the answers come in; and a restore that fails says so (it said
    "Restored" over its own error, so a failed one looked like it had worked). Each race is made certain by
    holding the request in page.route until the moment it should land."""
    with sync_playwright() as pw:
        try:
            b = getattr(pw, engine).launch()
        except Exception as e:  # noqa: BLE001
            pytest.skip(f"no {engine}: {str(e).splitlines()[0]}")
        ctx = b.new_context(viewport={"width": 1300, "height": 900}, bypass_csp=True)
        ctx.set_default_timeout(15_000)
        nid = _paper(srv, ctx.request, "Late lists zqh restore")

        def frag(quote):
            return _api(srv.base, "POST", "/api/notes",
                        {"type": "fragment", "parent": nid, "quote": quote, "page": 1, "locator": "p. 1"})
        f1, f2 = frag("Bohm criterion"), frag("sheath edge")
        page = ctx.new_page()
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))

        # GET /api/notes/<nid> (the sidebar's list of highlights) and POST /api/fragments/restore can be held. A
        # held list is read from the server when it is asked for (the list of that moment) and only handed to the
        # page when released.
        hold = {"list": False, "restore": False}
        held_lists, held_restores = [], []

        def on_list(route):
            if route.request.method != "GET" or not hold["list"]:
                return route.continue_()
            hold["list"] = False  # only the next one
            held_lists.append((route, route.fetch()))

        def on_restore(route):
            if not hold["restore"]:
                return route.continue_()
            hold["restore"] = False
            held_restores.append(route)
        page.route(f"**/api/notes/{nid}", on_list)
        page.route("**/api/fragments/restore", on_restore)

        def wait_for(cond, what):
            for _ in range(300):
                if cond():
                    return
                page.wait_for_timeout(50)
            raise AssertionError(f"timed out waiting for {what}")

        def release_list():
            """Hand the held list to the page, then look at the sidebar once it has read it, without waiting for
            the page's timers: they are stopped (page.clock), so the restore's own check of the server, 0.5 s
            after it, can't run first and put things right."""
            route, resp = held_lists.pop()
            with page.expect_event("requestfinished", lambda r: r.url.endswith(f"/api/notes/{nid}")):
                route.fulfill(response=resp)
            page.wait_for_timeout(300)  # the page has read it (and would have redrawn the list by now)
            shown = page.eval_on_selector_all("#fragItems .frag", "els => els.map((e) => e.dataset.id)")
            assert sorted(shown) == sorted([f1["id"], f2["id"]]), (shown, resp.json()["fragments"])
            return [f["id"] for f in resp.json()["fragments"]]

        page.clock.install()
        page.goto(f"{srv.base}/viewer/{nid}")
        items = page.locator("#fragItems .frag")
        restored = page.locator(f'#fragItems .frag[data-id="{f1["id"]}"]')
        expect(items).to_have_count(2, timeout=30_000)

        def delete_in_sidebar():
            restored.hover()
            restored.get_by_role("button", name="Delete").click()
        restore = page.locator("#fragItems .deleted").get_by_role("button", name="Restore").first

        def stop_timers():
            # 1 ms ahead, in seconds; on a slow WebKit run the page's clock can pass that before pause_at lands
            # ("Cannot fast-forward to the past"): read it again and retry
            for attempt in range(5):
                try:
                    page.clock.pause_at(page.evaluate("Date.now()") / 1000 + 0.001)
                    return
                except Exception as e:
                    if "to the past" not in str(e) or attempt == 4:
                        raise

        # 1. the check after a delete asks for the list, and its answer lands after the restore
        hold["list"] = True
        delete_in_sidebar()
        expect(items).to_have_count(1)
        wait_for(lambda: held_lists, "the list asked for after the delete")
        stop_timers()
        restore.click()
        expect(restored).to_have_count(1)
        assert release_list() == [f2["id"]]  # the late answer, without the restored one, didn't replace the list
        page.clock.resume()
        page.wait_for_timeout(700)  # and after the restore's own check of the server
        expect(items).to_have_count(2)

        # 2. another window changes a highlight while the restore is on its way; the list that change asks for
        #    (read before the restore reached the server) lands after the restore's answer
        delete_in_sidebar()
        expect(items).to_have_count(1)
        page.wait_for_timeout(700)  # the delete's own check is done
        hold["restore"] = True
        restore.click()
        wait_for(lambda: held_restores, "the restore request")
        hold["list"] = True
        _api(srv.base, "PATCH", f"/api/fragments/{f2['id']}", {"color": "yellow"})
        wait_for(lambda: held_lists, "the list asked for after the other window's change")
        stop_timers()
        with page.expect_response("**/api/fragments/restore"):
            held_restores.pop().continue_()
        expect(restored).to_have_count(1)
        assert release_list() == [f2["id"]]
        page.clock.resume()
        expect(items).to_have_count(2)
        # the other window's change shows too (the restore's own check of the server)
        expect(page.locator(f'#fragItems .frag[data-id="{f2["id"]}"] .q.c-yellow')).to_have_count(1)

        # 3. a restore the server refuses says so, and stays in "Recently deleted" to try again
        delete_in_sidebar()
        expect(items).to_have_count(1)
        page.evaluate("document.getElementById('toast').className = ''")
        page.unroute("**/api/fragments/restore")
        page.route("**/api/fragments/restore", lambda route: route.fulfill(
            status=404, content_type="application/json", body=json.dumps({"detail": "That highlight is no longer in the trash"})))
        restore.click()
        expect(page.locator("#toast")).to_have_text("That highlight can't be restored any more.")
        expect(page.locator("#toast")).to_be_visible()
        expect(items).to_have_count(1)
        expect(restore).to_be_visible()
        page.unroute("**/api/fragments/restore")
        restore.click()  # the real one still works
        expect(items).to_have_count(2)
        expect(page.locator("#toast")).to_have_text("Restored")
        b.close()
    assert not errors, errors
