"""A stand-in Ollama server for the capability check (app/capability.py): it answers the check's own requests the
way a capable model, a weak model or a server that cuts long prompts would, and keeps every request it got.

    with standin("good") as srv:      # srv.url, srv.seen (the request bodies), srv.mode (change it between checks)
        ...

No model, no network beyond 127.0.0.1. Used by tests/test_capability.py and tests/e2e/test_capability_e2e.py.
"""
from __future__ import annotations

import contextlib
import json
import re
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

GOOD_BRIEF = ('Result: Day 4 had the highest reading, at 20. [[s1]]\n```chart\n{"title": "Sensor readings", "x": [1, 2, 3, 4], '
              '"y": [12, 15, 9, 20], "total": 56}\n```\nEND')
WEAK_BRIEF = ('Sure! Here is the answer you asked for.\n\nResult: Day 4 had the highest reading [[s1]]\n```json\n{"title": '
              '"Sensor readings", "x": [1, 2, 3, 4], "y": [12, 15, 9, 20], "total": 56}\n```\nEND\nLet me know if you need more.')
GOOD_PAGE = ('```page\n<!doctype html>\n<html><body>\n'
             '<rb-slider name="L" label="Side" min="1" max="10" value="2" unit="m"></rb-slider>\n'
             '<rb-slider name="H" label="Height" min="1" max="5" value="1" unit="m"></rb-slider>\n'
             '<rb-stat id="area" label="Area" unit="m2"></rb-stat>\n<rb-stat id="volume" label="Volume" unit="m3"></rb-stat>\n'
             "<script>\nrb.on(p => {\n  rb.set('area', p.L * p.L);\n  rb.set('volume', p.L * p.L * p.H);\n});\n</script>\n"
             '</body></html>\n```')
WEAK_PAGE = ('Here is your page:\n```html\n<html><body>\n<input type="range" id="L" min="1" max="10" value="2">\n'
             '<div id="area"></div>\n<script>\ndocument.getElementById("L").oninput = function () {\n'
             '  document.getElementById("area").textContent = this.value * this.value;\n</script>\n</body></html>\n```')


class Standin:
    def __init__(self):
        self.mode = "good"        # good | weak | cut (the front of a long prompt is lost) | tool (it calls a tool)
        self.modes: dict = {}     # a mode of its own for a model name
        self.models = ["small-model:1b"]
        self.vision = None        # None: the server says nothing about pictures; True / False: /api/show says so
        self.delay = 0.0          # seconds before each answer
        self.seen: list[dict] = []
        self.url = ""

    def mode_of(self, body: dict) -> str:
        return self.modes.get(str(body.get("model") or ""), self.mode)

    def answer(self, body: dict) -> str:
        mode = self.mode_of(body)
        msgs = body.get("messages") or []
        text = "\n".join(str(m.get("content") or "") for m in msgs)
        last = str(msgs[-1].get("content") or "") if msgs else ""
        if msgs and msgs[-1].get("images"):
            return "Orange" if mode == "good" else "I cannot see a picture."
        if "made-up sensor" in last:
            return GOOD_BRIEF if mode in ("good", "cut") else WEAK_BRIEF
        if "page kit" in last:
            return GOOD_PAGE if mode in ("good", "cut") else WEAK_PAGE
        if "check word" in last:
            if mode == "cut":
                return "I do not see a check word."
            m = re.search(r"The check word is ([A-Z0-9-]+)\.", text)
            return m.group(1) if m else "I do not know."
        return "ready"


def _handler(st: Standin):
    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _send(self, code, obj, ctype="application/json"):
            data = obj if isinstance(obj, bytes) else json.dumps(obj).encode()
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            if self.path == "/api/tags":
                return self._send(200, {"models": [{"name": m} for m in st.models]})
            if self.path == "/api/version":
                return self._send(200, {"version": "0.40.0"})
            if self.path == "/api/ps":
                return self._send(200, {"models": [{"name": m} for m in st.models]})
            self._send(404, {"error": "not found"})

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
            if self.path == "/api/show":
                show = {"model_info": {"x.context_length": 32768}, "parameters": "", "details": {"parameter_size": "1.0B"}}
                if st.vision is not None:
                    show["capabilities"] = ["completion"] + (["vision"] if st.vision else [])
                return self._send(200, show)
            if self.path != "/api/chat":
                return self._send(404, {"error": "not found"})
            st.seen.append(body)
            if st.delay:
                time.sleep(st.delay)
            if st.mode_of(body) == "tool":
                first = {"message": {"role": "assistant", "content": "", "tool_calls": [{"function": {"name": "read_file"}}]}, "done": False}
            else:
                first = {"message": {"role": "assistant", "content": st.answer(body)}, "done": False}
            lines = [first, {"message": {"role": "assistant", "content": ""}, "done": True}]
            self._send(200, ("\n".join(json.dumps(x) for x in lines) + "\n").encode(), "application/x-ndjson")
    return H


@contextlib.contextmanager
def standin(mode: str = "good"):
    st = Standin()
    st.mode = mode
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), _handler(st))
    st.url = f"http://127.0.0.1:{httpd.server_address[1]}"
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        yield st
    finally:
        httpd.shutdown()
        httpd.server_close()
