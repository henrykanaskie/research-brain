"""Loaded only while scripts/build_impact_map.py runs (it puts this folder on PYTHONPATH): every Python process of
a test run, the test servers included, records which app files it ran (coverage) and which files under static/
it served or read, so the map knows which tests a change can affect. Does nothing without RB_IMPACT_DIR."""
import os

_DIR = os.environ.get("RB_IMPACT_DIR")
if _DIR:
    try:
        import coverage
        coverage.process_startup()
        # saved every few seconds too: a test server that is killed after its shutdown grace (a busy machine)
        # never reaches coverage's save at exit, and its files would be missing from the map
        import threading
        import time as _time

        def _saver():
            while True:
                _time.sleep(3)
                cov = coverage.Coverage.current()
                if cov is None:
                    return
                try:
                    cov.save()
                except Exception:
                    pass
        threading.Thread(target=_saver, name="rb-impact-save", daemon=True).start()
    except Exception:
        pass
    _ROOT = os.environ.get("RB_IMPACT_ROOT", "")
    _STATIC = os.path.join(_ROOT, "static") + os.sep if _ROOT else ""
    _seen = set()

    def _note(path):
        try:
            p = os.path.abspath(os.fspath(path))
        except TypeError:
            return
        if _STATIC and p.startswith(_STATIC) and p not in _seen:
            _seen.add(p)
            try:
                with open(os.path.join(_DIR, f"static-{os.getpid()}.txt"), "a", encoding="utf-8") as f:
                    f.write(os.path.relpath(p, _ROOT).replace(os.sep, "/") + "\n")
            except OSError:
                pass

    try:  # files served (StaticFiles, FileResponse) and read (index.html is read and rewritten)
        import pathlib
        import starlette.responses as _r
        _init = _r.FileResponse.__init__

        def _file_init(self, path, *a, **k):
            _note(path)
            return _init(self, path, *a, **k)
        _r.FileResponse.__init__ = _file_init
        _rt, _rb = pathlib.Path.read_text, pathlib.Path.read_bytes

        def _read_text(self, *a, **k):
            _note(self)
            return _rt(self, *a, **k)

        def _read_bytes(self, *a, **k):
            _note(self)
            return _rb(self, *a, **k)
        pathlib.Path.read_text, pathlib.Path.read_bytes = _read_text, _read_bytes
    except Exception:
        pass

if _DIR:
    # Which JavaScript functions each browser page ran (Chromium precise coverage over CDP), so a change to one
    # script maps to the tests that used it, not to every test that merely loaded the page.
    try:
        import json as _json
        import re as _re
        from playwright.sync_api._generated import Browser as _B, BrowserContext as _C, Page as _P

        _URL = _re.compile(r"^https?://(?:127\.0\.0\.1|localhost):\d+/(static/[^?#]+)")

        def _flush(page):
            cdp = getattr(page, "_rb_cdp", None)
            if not cdp:
                return
            try:
                res = cdp.send("Profiler.takePreciseCoverage")["result"]
            except Exception:
                return
            out = {}
            for s in res:
                m = _URL.match(s.get("url") or "")
                path = m.group(1) if m else ("static/index.html" if _re.match(r"^https?://(?:127\.0\.0\.1|localhost):\d+/(?:\?|$)", s.get("url") or "") else None)
                if not path:
                    continue
                keys = out.setdefault(path, set())
                for fn in s.get("functions", []):
                    r = fn.get("ranges") or []
                    if r and r[0].get("count", 0) > 0:
                        keys.add(f"{fn.get('functionName', '')}@{r[0].get('startOffset')}")
            if out:
                try:
                    with open(os.path.join(_DIR, f"jscov-{os.getpid()}.jsonl"), "a", encoding="utf-8") as f:
                        f.write(_json.dumps({k: sorted(v) for k, v in out.items()}) + "\n")
                except OSError:
                    pass

        def _watch(page):
            try:
                if page.context.browser and page.context.browser.browser_type.name == "chromium":
                    cdp = page.context.new_cdp_session(page)
                    cdp.send("Profiler.enable")
                    cdp.send("Profiler.startPreciseCoverage", {"callCount": True, "detailed": False})
                    page._rb_cdp = cdp
            except Exception:
                pass
            return page

        _c_new, _b_new = _C.new_page, _B.new_page
        _C.new_page = lambda self, *a, **k: _watch(_c_new(self, *a, **k))
        _B.new_page = lambda self, *a, **k: _watch(_b_new(self, *a, **k))
        _goto, _reload, _pclose = _P.goto, _P.reload, _P.close

        def _goto_w(self, *a, **k):
            _flush(self)
            return _goto(self, *a, **k)

        def _reload_w(self, *a, **k):
            _flush(self)
            return _reload(self, *a, **k)

        def _pclose_w(self, *a, **k):
            _flush(self)
            return _pclose(self, *a, **k)
        _P.goto, _P.reload, _P.close = _goto_w, _reload_w, _pclose_w
        _cclose, _bclose = _C.close, _B.close

        def _cclose_w(self, *a, **k):
            for p in list(self.pages):
                _flush(p)
            return _cclose(self, *a, **k)

        def _bclose_w(self, *a, **k):
            for c in list(self.contexts):
                for p in list(c.pages):
                    _flush(p)
            return _bclose(self, *a, **k)
        _C.close, _B.close = _cclose_w, _bclose_w
    except Exception:
        pass
