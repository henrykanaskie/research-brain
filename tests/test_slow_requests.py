"""static/slow.js gives a Stop to the requests that wait on the AI, by path. Each path it lists must be a route the
app really has (a renamed route would silently lose its Stop), and each must be stoppable on the server, which
every named request is (tests/test_stop_answer.py).

Run:  python -m pytest -q tests/test_slow_requests.py
"""
from __future__ import annotations

import re
from pathlib import Path

from rb_app import load_server

ROOT = Path(__file__).resolve().parents[1]


def test_every_request_slow_js_can_stop_is_a_route_of_the_app(tmp_path, monkeypatch):
    srv = load_server(monkeypatch, tmp_path)
    js = (ROOT / "static" / "slow.js").read_text(encoding="utf-8")
    table = js[js.index("const AI_WORK = ["):js.index("];", js.index("const AI_WORK = ["))]
    found = re.findall(r"\[/(\^.+?\$)/, '([^']+)'\]", table)
    assert len(found) >= 15, found
    posts = [p for p, ops in srv.app.openapi()["paths"].items() if "post" in ops]   # (included routers too)
    assert len(posts) > 100
    # a route's path with each {parameter} filled in
    samples = [re.sub(r"\{[^}]+\}", "x1", p) for p in posts]
    for src, name in found:
        rx = re.compile(src.replace("\\/", "/"))
        assert any(rx.match(s) for s in samples), f"{src} ({name}) matches no POST route of the app"
        assert name and name[0].isupper() and not name.endswith(".")
    # the page loads it before anything that asks the app for something
    html = (ROOT / "static" / "index.html").read_text(encoding="utf-8")
    assert html.index("/static/slow.js") < html.index("/static/vendor/marked.min.js") < html.index("/static/app.js")
