"""Python in answers, the server side (app/pyrun.py): Pyodide's files are downloaded through a .part file and kept
only when their pinned sha256 matches (retried, never left half-written), packages are fetched the first time
they're asked for and checked against the lock file, only known names are served (never a path), and the route
is readable from the sandbox's opaque origin while the rest of the API is not. The network is replaced here.
"""
from __future__ import annotations

import hashlib
import io
import json
import threading

import pytest

from rb_app import load_server


class FakeNet:
    """urllib.request.urlopen stand-in: serves `files` by URL basename, counts requests, can fail first."""

    def __init__(self, files: dict[str, bytes], fail_first: int = 0):
        self.files, self.fail_first, self.calls = files, fail_first, []

    def __call__(self, req, timeout=None, context=None):
        url = req.full_url if hasattr(req, "full_url") else str(req)
        self.calls.append(url)
        self.contexts = getattr(self, "contexts", []) + [context]  # certifi's certificates, as on a new Windows PC
        if self.fail_first > 0:
            self.fail_first -= 1
            raise OSError("network down")
        name = url.rsplit("/", 1)[-1]
        if name not in self.files:
            raise OSError(f"404 {name}")
        body = io.BytesIO(self.files[name])
        body.__enter__ = lambda s=body: s
        body.__exit__ = lambda *a, s=body: s.close()
        return body


def sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


@pytest.fixture()
def pyrun(tmp_path, monkeypatch):
    from research_brain import pyrun as P
    monkeypatch.setenv("RB_PYODIDE_DIR", str(tmp_path / "pyodide"))
    monkeypatch.setattr(P, "TRIES", 2)
    monkeypatch.setattr(P.time, "sleep", lambda s: None)
    P._state.update(state="", progress=0.0, error="", step="")
    # small fake core files, pinned like the real ones
    lock = json.dumps({"packages": {"numpy": {"file_name": "numpy-1-wasm.whl", "sha256": sha(b"NUMPY")}}}).encode()
    core = {"pyodide.js": b"JS", "pyodide.mjs": b"MJS", "pyodide.asm.mjs": b"ASM", "pyodide.asm.wasm": b"WASM",
            "python_stdlib.zip": b"ZIP", "pyodide-lock.json": lock}
    monkeypatch.setattr(P, "CORE", {n: (sha(b), len(b)) for n, b in core.items()})
    net = FakeNet({**core, "numpy-1-wasm.whl": b"NUMPY", "evil.whl": b"X"})
    monkeypatch.setattr(P.urllib.request, "urlopen", net)
    P.net = net
    P._lock_cache.update(mtime=None, files={})
    return P


def test_install_downloads_checks_and_keeps_the_core_files(pyrun):
    assert pyrun.status()["state"] == "missing" and not pyrun.ready()
    pyrun._install()
    st = pyrun.status()
    assert st["state"] == "ready" and st["progress"] == 1.0 and st["version"] == pyrun.VERSION
    assert (pyrun.root() / "pyodide.asm.wasm").read_bytes() == b"WASM"
    assert not list(pyrun.root().glob("*.part"))
    n = len(pyrun.net.calls)
    pyrun._install()  # already here: nothing fetched again
    assert len(pyrun.net.calls) == n


def test_a_file_whose_checksum_is_wrong_is_never_kept(pyrun, monkeypatch):
    monkeypatch.setitem(pyrun.CORE, "pyodide.js", (sha(b"something else"), 2))
    pyrun._install()
    st = pyrun.status()
    assert st["state"] == "error" and "checksum" in st["error"]
    assert not (pyrun.root() / "pyodide.js").exists() and not list(pyrun.root().glob("*.part"))
    assert not pyrun.ready()


def test_a_dropped_connection_is_retried(pyrun):
    pyrun.net.fail_first = 1
    pyrun._install()
    assert pyrun.status()["state"] == "ready"


def test_packages_come_from_the_lock_once_and_only_known_names_are_served(pyrun):
    with pytest.raises(RuntimeError, match="isn't set up"):
        pyrun.file_for("pyodide.asm.wasm")
    pyrun._install()
    for bad in ("../settings.json", "a/b.whl", ".hidden", "", "evil.whl", "notes.json"):
        assert pyrun.file_for(bad) is None, bad
    before = len(pyrun.net.calls)
    results = []
    threads = [threading.Thread(target=lambda: results.append(pyrun.file_for("numpy-1-wasm.whl"))) for _ in range(5)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert {p.read_bytes() for p in results} == {b"NUMPY"}
    assert len(pyrun.net.calls) == before + 1  # one download, however many asked at once
    assert pyrun.file_for("sandbox.html").name == "sandbox.html"  # the sandbox's own files, from the app


def test_a_package_that_doesnt_match_the_lock_is_refused(pyrun):
    pyrun._install()
    pyrun.net.files["numpy-1-wasm.whl"] = b"TAMPERED"
    with pytest.raises(RuntimeError, match="checksum"):
        pyrun.file_for("numpy-1-wasm.whl")
    assert not (pyrun.root() / "packages" / "numpy-1-wasm.whl").exists()


def test_the_route_serves_the_sandbox_and_nothing_else_of_the_app(tmp_path, monkeypatch):
    server = load_server(monkeypatch, tmp_path, RB_PYODIDE_DIR=str(tmp_path / "py"))
    from fastapi.testclient import TestClient
    c = TestClient(server.app)
    null = {"Origin": "null", "Sec-Fetch-Site": "cross-site"}
    r = c.get("/api/pyodide/files/sandbox.html", headers=null)
    assert r.status_code == 200
    assert r.headers["access-control-allow-origin"] == "*" and r.headers["cross-origin-resource-policy"] == "cross-origin"
    policy = r.headers["content-security-policy"]
    assert policy.startswith("sandbox allow-scripts;") and "allow-same-origin" not in policy
    assert "connect-src http://testserver/api/pyodide/files/;" in policy and "'unsafe-eval'" not in policy
    assert c.get("/api/pyodide/files/worker.js", headers=null).status_code == 200
    assert c.head("/api/pyodide/files/sandbox.js", headers=null).status_code == 200
    # Python itself isn't set up yet: a clear 409, not a crash
    assert c.get("/api/pyodide/files/pyodide.js", headers=null).status_code == 409
    assert c.get("/api/pyodide/files/settings.json", headers=null).status_code == 404
    # from the sandbox's opaque origin, the rest of the app stays shut, and nothing can be written
    assert c.get("/api/notes", headers=null).status_code == 403
    assert c.get("/api/pyrun", headers=null).status_code == 403
    assert c.post("/api/pyrun/install", headers=null).status_code == 403
    assert c.post("/api/pyodide/files/sandbox.html", headers=null).status_code in (403, 405)
    assert c.get("/api/pyrun").json()["state"] in ("missing", "error")


def test_every_ai_is_told_python_blocks_can_run():
    from research_brain import formats
    p = formats.prompt()
    assert "```python" in p and "matplotlib" in p and "No network" in p
