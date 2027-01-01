"""The page of a start that failed (app/launcher.py): it says why, and Try again starts research brain once more.

Run:  python -m pytest -q tests/e2e/test_not_started_e2e.py
"""
from __future__ import annotations

import threading

import pytest

pytest.importorskip("playwright.sync_api")
from playwright.sync_api import expect  # noqa: E402


class Win:
    """The app's window, as launcher.start_or_say uses it, on a page of the browser. click: what the person does on it."""
    def __init__(self, page, click):
        self.page, self.click, self.shown = page, click, []

    def load_html(self, html):
        self.page.set_content(html)
        self.shown.append(self.page.inner_text("body"))

    def evaluate_js(self, script):
        self.click(self.page)
        return self.page.evaluate(script)


@pytest.fixture()
def damaged(tmp_path, monkeypatch):
    from research_brain import migrate
    monkeypatch.setenv("RB_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("RB_VAULT", str(tmp_path / "vault"))
    migrate.run(tmp_path / "vault", log=lambda m: None)
    f = tmp_path / "vault" / "state" / "library.json"
    f.write_text('{"documents": ', encoding="utf-8")
    return f


@pytest.fixture()
def page(browser):
    page = browser.new_page(viewport={"width": 1000, "height": 640})
    yield page
    page.close()


def test_try_again_starts_it_once_the_file_is_mended(page, damaged):
    from research_brain import launcher, macwindow, migrate
    starts = []

    def start():
        starts.append(migrate.why_not())
        return not starts[-1]

    def click(p):
        b = p.get_by_role("button", name="Try again")
        expect(b).to_be_visible()
        if len(starts) == 2:  # (the first try again came too early)
            damaged.unlink()
        b.click()
    win = Win(page, click)
    assert launcher.start_or_say(win, start, macwindow.LOADING, threading.Event())
    assert len(starts) == 3 and not starts[2]
    assert [("didn't start" in t, "is starting" in t) for t in win.shown] == [(True, False), (False, True)] * 2
    assert str(damaged) in win.shown[0] and "{more}" not in "".join(win.shown)


def test_closing_that_page_ends_it(page, damaged):
    from research_brain import launcher, macwindow
    closed = threading.Event()
    win = Win(page, lambda p: closed.set())
    assert launcher.start_or_say(win, lambda: False, macwindow.LOADING, closed) is False
    assert len(win.shown) == 1


def test_an_update_that_is_taken_back_has_no_button(page, tmp_path, monkeypatch):
    """The next start is of the version it went back to, which this window can't start."""
    from research_brain import launcher, macwindow, migrate, slots
    monkeypatch.setenv("RB_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setattr(migrate, "why_not", lambda: "")
    monkeypatch.setattr(slots, "untried", lambda: {"version": "1.2.3"})
    monkeypatch.setattr(slots, "rollback", lambda: {"version": "1.2.3"})
    page.set_content(launcher.not_started_page(macwindow.LOADING))
    expect(page.locator("p")).to_contain_text("goes back to 1.2.3: open it again")
    expect(page.locator("button")).to_have_count(0)
