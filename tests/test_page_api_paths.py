"""Every fixed API call the page makes, api('PUT', '/api/...'), names a route the server has, with that method.
A path the server never had answers 404, which the page shows as "Could not ...: Not Found" (the composer's effort
picker once called PUT /api/budget, a route that never existed)."""
from __future__ import annotations

import re
from pathlib import Path

from rb_app import load_server, purge_app
from test_localauth import routes

STATIC = Path(__file__).resolve().parents[1] / "static"
CALL = re.compile(r"""\bapi\(\s*'([A-Z]+)'\s*,\s*'(/api/[^'?]*)'""")


def test_every_literal_api_call_in_the_page_has_a_route(tmp_path, monkeypatch):
    server = load_server(monkeypatch, tmp_path, RB_DATA_DIR=tmp_path / "data", RB_MEMORY_WATCH="0", RB_WATCH="0")
    try:
        table = [(re.compile("^" + re.sub(r"\{[^}]+\}", "[^/]+", p) + "$"), set(m)) for p, m, _ in routes(server.app)]
        calls = {(f.name, m, p) for f in STATIC.rglob("*.js") for m, p in CALL.findall(f.read_text(encoding="utf-8"))}
        assert len(calls) > 50, "the scan lost the page's calls"
        missing = sorted(c for c in calls if not any(rx.match(c[2]) and c[1] in ms for rx, ms in table))
        assert not missing, missing
    finally:
        purge_app()
