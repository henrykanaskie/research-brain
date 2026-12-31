"""Pluggable AI backends (app/agents): registry and saved choice, the app-driven Research loop, the local
model servers (Ollama, OpenAI-compatible) against fake HTTP servers, the server routing every AI call
through the active backend, and the AI usage budgets (app/budget.py: how much each feature may send, the
light model for small jobs, the critique cache and the usage estimate). No network, no real CLIs.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from rb_app import load_server  # noqa: E402


@pytest.fixture()
def data_dir(tmp_path, monkeypatch):
    """A private settings file per test, and a clean registry/detection cache."""
    monkeypatch.setenv("RB_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.delenv("RB_AGENT", raising=False)
    from research_brain import agents
    agents.forget_detection()
    yield tmp_path / "data"
    agents.forget_detection()


from research_brain.agents.base import Backend as _Backend, Detection as _Detection  # noqa: E402


class FakeBackend(_Backend):
    """A scripted backend: replies are taken from `script` in order (callables get the prompt)."""

    def __init__(self, id="fake", available=True, script=(), delay=0.0):
        self.id, self.name, self.kind, self.home, self.cost_note = id, f"Fake {id}", "cli", "https://example.invalid", "Free."
        self._available = available
        self.script = list(script)
        self.prompts: list[tuple[str, str]] = []
        self.delay = delay

    def detect(self):
        return _Detection(self._available, version="1.0", path="/fake", signed_in=True)

    def ask_stream(self, prompt, *, system="", timeout=180):
        import time
        self.prompts.append((prompt, system))
        if self.delay:
            time.sleep(self.delay)
        reply = self.script.pop(0) if self.script else '{"action": "answer", "text": "default answer"}'
        if callable(reply):
            reply = reply(prompt)
        for i in range(0, len(reply), 7):
            yield reply[i:i + 7]


@pytest.fixture()
def registry(data_dir):
    from research_brain import agents
    added: list[str] = []

    def add(b):
        agents.register(b)
        added.append(b.id)
        return b
    yield add
    for i in added:
        agents.unregister(i)


# ---------------------------------------------------------------- registry and selection
def test_registry_order_default_choice_and_saved_choice(registry, data_dir, monkeypatch):
    """The built-in adapters are registered in order with a name, kind and cost note; with nothing available the
    active AI is Claude; otherwise the first available one; an explicit choice (and its model) is saved and wins;
    an unknown id is refused; RB_AGENT overrides."""
    from research_brain import agents, paths
    ids = [b.id for b in agents.all_backends()]
    for need in ("claude", "ollama", "openai-local"):
        assert need in ids, need
    assert ids.index("claude") < ids.index("ollama") < ids.index("openai-local")
    for b in agents.all_backends():
        assert b.name and b.kind in ("cli", "local-server") and b.cost_note, b.id
    monkeypatch.delenv("RB_FAKE_CLAUDE", raising=False)
    claude = agents.get("claude")
    monkeypatch.setattr(type(claude), "detect", lambda self: agents.Detection(False, note="not here"))
    for b in agents.all_backends():  # nothing real is available in this test
        if b.id not in ("claude",) and b.kind == "local-server":
            monkeypatch.setattr(type(b), "detect", lambda self: agents.Detection(False))
    for b in agents.all_backends():
        if b.kind == "cli" and b.id != "claude":
            monkeypatch.setattr(type(b), "detect", lambda self: agents.Detection(False))
    agents.forget_detection()
    assert agents.active().id == "claude"  # nothing available: Claude, whose errors explain installing it
    late = registry(FakeBackend("zz-late", available=True))
    agents.forget_detection()
    assert agents.active() is late  # first available, in ORDER then by id
    other = registry(FakeBackend("other", available=False))
    agents.set_active("other", model="m1")
    assert paths.load_settings()["agent"] == "other"
    assert agents.active() is other  # an explicit choice wins even if it isn't ready
    assert agents.model_for("other") == "m1"
    agents.set_active("other", model="")
    assert agents.model_for("other") == ""
    with pytest.raises(agents.AgentError):
        agents.set_active("nope")
    monkeypatch.setenv("RB_AGENT", "zz-late")
    assert agents.active() is late


def test_broken_adapter_module_is_skipped(tmp_path, monkeypatch, caplog):
    """An adapter module that fails to import is logged and skipped; the others still load."""
    from research_brain import agents
    bad = Path(agents.__file__).with_name("zz_broken_for_test.py")
    bad.write_text("raise RuntimeError('boom')\n")
    try:
        monkeypatch.setattr(agents, "_loaded", False)
        agents._failed.discard("zz_broken_for_test")
        with caplog.at_level("WARNING"):
            assert agents.get("claude") is not None
        assert "zz_broken_for_test" in caplog.text
    finally:
        bad.unlink()
        sys.modules.pop("research_brain.agents.zz_broken_for_test", None)


def test_base_helpers_kill_and_timeout(tmp_path):
    """The shared helpers: a private empty work folder, stdin to a process, a timeout that kills it, a scrubbed
    environment, and the system prompt first in a combined prompt."""
    from research_brain.agents import base
    wd = base.private_workdir("t_")
    assert wd.is_dir() and not any(wd.iterdir()) and (os.name == "nt" or (wd.stat().st_mode & 0o077) == 0)
    code, out, err = base.run_process([sys.executable, "-c", "import sys; print(sys.stdin.read().upper())"], stdin="hi")
    assert code == 0 and out.strip() == "HI"
    with pytest.raises(base.AgentError) as e:
        base.run_process([sys.executable, "-c", "import time; time.sleep(30)"], timeout=1)
    assert "longer than" in str(e.value)
    env = base.clean_env(force={"X_RB": "1"}, keep_api_keys=False)
    assert "NODE_OPTIONS" not in env and env["X_RB"] == "1" and "OPENAI_API_KEY" not in env
    assert base.combine("ask", "sys").startswith("sys")
    import shutil
    shutil.rmtree(wd, ignore_errors=True)


@pytest.mark.skipif(os.name == "nt", reason="reads the pid with a POSIX signal; on Windows the tree is killed by taskkill")
def test_what_a_program_started_is_killed_when_the_program_itself_has_already_ended(tmp_path):
    """A run's process group was killed at its end only if the program was still running. A program that had
    ended by itself a moment before left what it had started running: seen in the builds as a stand-in CLI dead
    and its child alive, about once in five full runs, whenever the stand-in won the race to exit."""
    from research_brain.agents import base
    rec = tmp_path / "child.pid"
    prog = ("import subprocess, sys\n"
            "c = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(120)'], stdin=subprocess.DEVNULL,\n"
            "                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)\n"
            f"open({str(rec)!r}, 'w').write(str(c.pid))\n"
            "print('done', flush=True)\n")   # and it ends, leaving the child in its group
    with base.StreamProcess([sys.executable, "-c", prog], timeout=30) as sp:
        assert list(sp.lines()) == ["done"]
        assert sp.proc.poll() is not None                # the program is gone before the block is left
        child = int(rec.read_text())
        os.kill(child, 0)                                # and what it started is still running
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        try:
            os.kill(child, 0)
        except OSError:
            break
        time.sleep(0.05)
    with pytest.raises(OSError):
        os.kill(child, 0)


# ---------------------------------------------------------------- the research loop
def _lib(tmp_path, notes, pages=None):
    from research_brain.memory import Memory
    by_id = {n["id"]: {"type": "paper", "authors": [], "tags": [], "cites": [], "links": [], "parent": "",
                       "abstract": "", "summary": "", "body": "", **n} for n in notes}
    pages = pages or {}
    mem = Memory(tmp_path / "memory", note_exists=lambda i: i in by_id, page_count=lambda i: 9 if i in pages else None)

    def passages(q, k, per_note):
        return [{"id": i, "page": 2, "src": "text", "text": f"{i} says {q}", "score": 1.0} for i in by_id][:k]

    def fulltext(i):
        return "\n".join(f"[[page {p}]]\n{t}" for p, t in sorted((pages.get(i) or {}).items()))
    return SimpleNamespace(by_id=lambda: by_id, passages=passages, fts=lambda q, limit: [], fulltext=fulltext,
                           neighbours=lambda i: [], memory=mem, topics=lambda: None, pdf_of=lambda i: "")


def _run(backend, tmp_path, **kw):
    from research_brain import agent as agent_mod
    from research_brain.agents import research
    lib = _lib(tmp_path, [{"id": "kr-cr", "title": "Krypton CR model"}],
               {"kr-cr": {1: "intro", 2: "The 811 nm line.", 3: "T_e = 4.2 eV from the ratio."}})
    tools = agent_mod.Tools(lib)
    run = agent_mod.open_run("What T_e?")
    try:
        evs = [e for e in research.run(backend, "PRE-SEARCHED PASSAGES: none\n\nQUESTION: What T_e?", tools, run, **kw)
               if e["type"] != "tick"]
    finally:
        agent_mod.close_run(run)
    return evs, run, lib


def test_research_search_read_answer(tmp_path):
    """A search, a page read and an answer: the events, the tool inputs and results, the streamed text, and the
    results fed back to the model under a system prompt that forbids tools and asks for JSON."""
    fb = FakeBackend(script=[
        'Sure!\n```json\n{"action": "search", "queries": ["krypton temperature", "line ratio"]}\n```',
        '{"action": "read", "id": "kr-cr", "pages": [2, 3]} I will read these.',
        '{"action": "answer", "text": "T_e was 4.2 eV [[kr-cr]] p. 3.\\n\\n_Searched twice._"}'])
    evs, run, _ = _run(fb, tmp_path)
    kinds = [e["type"] for e in evs]
    assert kinds[0] == "init" and kinds[-1] == "end"
    uses = [e for e in evs if e["type"] == "tool_use"]
    assert [u["name"] for u in uses] == ["search", "read_pages"]
    assert uses[1]["input"] == {"id": "kr-cr", "start": 2, "end": 3}
    results = [e for e in evs if e["type"] == "tool_result"]
    assert not any(r["is_error"] for r in results) and "4.2 eV" in results[1]["text"]
    end = evs[-1]
    assert end["reason"] == "done" and end["tool_calls"] == 2 and "[[kr-cr]] p. 3" in end["text"]
    assert "".join(e["text"] for e in evs if e["type"] == "delta") == end["text"]
    # results are fed back to the model; the system prompt forbids tools and asks for JSON
    last_prompt, system = fb.prompts[-1]
    assert "T_e = 4.2 eV" in last_prompt and "YOUR LOOKUPS SO FAR" in last_prompt
    assert "no tools" in system and "JSON" in system
    assert any(p["page"] == 3 for p in run.passages)


def test_research_malformed_replies_retry_once_then_end(tmp_path):
    """A reply that isn't a JSON action gets one retry; two in a row end the run as malformed, unless the
    second is clearly prose, which is taken as the answer."""
    fb = FakeBackend(script=["I think I should search first.", '{"action":"answer","text":"Fine [[kr-cr]]."}'])
    evs, _, _ = _run(fb, tmp_path / "retry")
    assert evs[-1]["reason"] == "done" and evs[-1]["text"] == "Fine [[kr-cr]]."
    assert len(fb.prompts) == 2 and "wasn't one valid JSON action" in fb.prompts[1][0]
    fb = FakeBackend(script=["{oops", "{still not json"])
    evs, _, _ = _run(fb, tmp_path / "twice")
    assert evs[-1]["reason"] == "malformed" and evs[-1]["text"] == "" and len(fb.prompts) == 2
    fb = FakeBackend(script=["nope", "The library says the temperature was about 4.2 eV, see [[kr-cr]] p. 3."])
    evs, _, _ = _run(fb, tmp_path / "prose")
    assert evs[-1]["reason"] == "done" and "4.2 eV" in evs[-1]["text"]  # clearly prose: accepted as the answer


def test_research_stops_at_the_step_and_time_caps(tmp_path):
    """The loop ends at max_steps (the last prompt says it is the last turn) and when the time budget runs out."""
    fb = FakeBackend(script=['{"action":"search","query":"a"}'] * 10)
    evs, _, _ = _run(fb, tmp_path / "steps", max_steps=3)
    assert evs[-1]["reason"] == "max_turns" and evs[-1]["tool_calls"] == 3 and len(fb.prompts) == 3
    assert "last turn" in fb.prompts[-1][0]
    t = [0.0]

    def clock():
        return t[0]

    def slow(prompt):
        t[0] += 40  # each model call "takes" 40 s of a 100 s budget
        return '{"action":"search","query":"x"}'
    fb = FakeBackend(script=[slow] * 10)
    evs, _, _ = _run(fb, tmp_path / "time", budget=100, clock=clock, max_steps=10)
    assert evs[-1]["reason"] == "budget" and evs[-1]["tool_calls"] == 3


def test_research_rejects_bad_actions_and_validates_remember(tmp_path):
    """Unknown actions, too many pages or queries are tool errors; remember needs real sources and is capped
    at MAX_REMEMBER findings per question."""
    fb = FakeBackend(script=[
        '{"action":"shell","cmd":"rm -rf /"}',
        '{"action":"read","id":"kr-cr","pages":[1,2,3,4]}',
        '{"action":"search","queries":["a","b","c","d","e"]}',
        '{"action":"remember","text":"T_e from the 811/826 ratio is 4.2 eV.","sources":["no-such-note"]}',
        '{"action":"remember","text":"T_e from the 811/826 ratio is 4.2 eV.","sources":["kr-cr"]}',
        '{"action":"answer","text":"done [[kr-cr]]"}'])
    evs, _, lib = _run(fb, tmp_path, max_steps=8)
    res = [e for e in evs if e["type"] == "tool_result"]
    assert res[0]["is_error"] and "unknown action" in res[0]["text"]
    assert res[1]["is_error"] and "pages" in res[1]["text"]
    assert res[2]["is_error"] and "1-4" in res[2]["text"]
    assert res[3]["text"].startswith("Not saved")
    assert res[4]["text"].startswith("Saved finding")
    assert lib.memory.findings()[0] == []  # proposed: it waits for the user's approval (app/memory.py pending)
    entries = lib.memory.pending()
    assert len(entries) == 1 and entries[0]["sources"][0]["id"] == "kr-cr"
    assert evs[-1]["reason"] == "done"
    # at most MAX_REMEMBER findings per question
    from research_brain.agents import research
    fb = FakeBackend(script=[f'{{"action":"remember","text":"Finding number {i} about krypton lines.","sources":["kr-cr"]}}'
                             for i in range(4)] + ['{"action":"answer","text":"ok"}'])
    evs, _, lib = _run(fb, tmp_path / "b", max_steps=8)
    saved = [e for e in evs if e["type"] == "tool_result" and e["text"].startswith("Saved")]
    assert len(saved) == research.MAX_REMEMBER


def test_extract_action_finds_the_action_and_keeps_single_backslash_latex():
    """The JSON action is found in a code fence, after other JSON, or with a raw newline inside. Agents often
    write LaTeX in a JSON answer with one backslash: "\\alpha" is invalid JSON and "\\frac", "\\theta",
    "\\nabla" would silently decode as a form feed, a tab and a newline; the answer keeps them as written."""
    from research_brain.agents.research import extract_action
    assert extract_action('```json\n{"action":"search","query":"x"}\n```')["query"] == "x"
    assert extract_action('Here: {"note": 1} then {"action":"answer","text":"a {b} c"} bye')["text"] == "a {b} c"
    assert extract_action('{"action": "answer", "text": "line one\nline two"}')["text"] == "line one\nline two"
    assert extract_action("no json") is None and extract_action("") is None
    raw =(r'{"action":"answer","text":"$\alpha + \frac{a}{b} = \theta \nabla$, $\nu \times \tau \rho \beta$'
           r'\nNext line \u00e9 \\gamma \"q\" \text{x} \right \tNot math"}')
    text = extract_action(raw)["text"]
    for cmd in ("\\alpha", "\\frac{a}{b}", "\\theta", "\\nabla", "\\nu", "\\times", "\\tau", "\\rho", "\\beta",
                "\\gamma", "\\text{x}", "\\right"):
        assert cmd in text, cmd
    assert "\nNext line é" in text and '"q"' in text and "\tNot math" in text  # real escapes still work
    assert "\f" not in text and "\x08" not in text


# ---------------------------------------------------------------- local model servers
class _Fake(BaseHTTPRequestHandler):
    seen: list = []

    def log_message(self, *a):
        pass

    def _send(self, code, body, ctype="application/json"):
        data = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path == "/api/tags":
            return self._send(200, {"models": [{"name": "llama3.1:8b"}, {"name": "qwen2.5:7b"}]})
        if self.path == "/api/version":
            return self._send(200, {"version": "0.9.0"})
        if self.path == "/v1/models":
            return self._send(200, {"object": "list", "data": [{"id": "local-model"}]})
        if self.path == "/moved":
            self.send_response(302)
            self.send_header("Location", "/v1/models")
            self.send_header("Content-Length", "0")
            return self.end_headers()
        self._send(404, {"error": "nope"})

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)))
        type(self).seen.append((self.path, body, dict(self.headers)))
        if self.path == "/api/chat":
            lines = [{"message": {"role": "assistant", "content": c}, "done": False} for c in ("Hel", "lo ", "there")]
            lines.append({"message": {"role": "assistant", "content": ""}, "done": True})
            if "TOOLS PLEASE" in body["messages"][-1]["content"]:
                lines = [{"message": {"role": "assistant", "content": "", "tool_calls": [{"function": {"name": "x"}}]}, "done": True}]
            return self._send(200, ("\n".join(json.dumps(x) for x in lines) + "\n").encode(), "application/x-ndjson")
        if self.path == "/v1/chat/completions":
            chunks = [{"choices": [{"delta": {"content": c}}]} for c in ("Hi ", "from ", "LM")]
            if "TOOLS PLEASE" in body["messages"][-1]["content"]:
                chunks = [{"choices": [{"delta": {"tool_calls": [{"id": "1"}]}}]}]
            if "ENDS FOR A TOOL" in body["messages"][-1]["content"]:
                chunks = [{"choices": [{"delta": {"content": "Hi"}, "finish_reason": "tool_calls"}]}]
            if "OLD TOOLS" in body["messages"][-1]["content"]:   # the older name for the same thing
                chunks = [{"choices": [{"delta": {"function_call": {"name": "x"}}}]}]
            sse = "".join(f"data: {json.dumps(c)}\n\n" for c in chunks) + "data: [DONE]\n\n"
            return self._send(200, sse.encode(), "text/event-stream")
        self._send(404, {"error": "nope"})


@pytest.fixture()
def fake_http():
    _Fake.seen = []
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), _Fake)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{httpd.server_address[1]}"
    httpd.shutdown()


def test_local_servers_detect_list_models_and_stream_without_tools(data_dir, fake_http, monkeypatch):
    """Ollama and an OpenAI-compatible server on loopback (a proxy setting is ignored): detection, the model
    list, streamed answers with our system prompt and the chosen model, no tools or functions offered, no
    Authorization header, and a reply that tries to call a tool is stopped."""
    from research_brain import agents
    monkeypatch.setenv("HTTP_PROXY", "http://127.0.0.1:9")  # must be ignored for local servers
    b = agents.get("ollama")
    agents.set_active("ollama", url=fake_http.replace("127.0.0.1", "localhost"))
    det = b.detect()
    assert det.available and det.version == "0.9.0" and "llama3.1:8b" in det.note
    assert b.models() == ["llama3.1:8b", "qwen2.5:7b"]
    assert list(b.ask_stream("hello?", system="be brief")) == ["Hel", "lo ", "there"]
    path, body, _ = _Fake.seen[-1]
    assert path == "/api/chat" and body["model"] == "llama3.1:8b" and body["stream"] is True
    assert body["messages"][0] == {"role": "system", "content": "be brief"}
    assert "tools" not in body and "functions" not in body
    agents.set_active("ollama", model="qwen2.5:7b")
    assert b.ask("x") == "Hello there" and _Fake.seen[-1][1]["model"] == "qwen2.5:7b"
    with pytest.raises(agents.ToolGuardError):
        list(b.ask_stream("TOOLS PLEASE"))
    b = agents.get("openai-local")
    agents.set_active("openai-local", url=fake_http)
    assert b.base_url() == fake_http + "/v1"
    assert b.detect().available and b.models() == ["local-model"]
    assert "".join(b.ask_stream("q", system="s")) == "Hi from LM"
    path, body, headers = _Fake.seen[-1]
    assert path == "/v1/chat/completions" and body["model"] == "local-model" and body["stream"]
    assert "tools" not in body and "functions" not in body and "tool_choice" not in body
    assert not any(k.lower() == "authorization" for k in headers)
    # whatever a paper says, the request to either server differs only in the words
    from test_agent_cli_adapters import HOSTILE_TEXT
    for bid, address in (("ollama", fake_http), ("openai-local", fake_http)):
        agents.set_active(bid, url=address)
        shapes = []
        for text in ("plain", *HOSTILE_TEXT.values()):
            before = len(_Fake.seen)
            list(agents.get(bid).ask_stream(f"Q1 {text}", system=f"S1 {text}"))
            path, body, _ = _Fake.seen[-1]
            assert [m["role"] for m in body["messages"]] == ["system", "user"]
            assert body["messages"][0].pop("content") == f"S1 {text}" and body["messages"][1].pop("content") == f"Q1 {text}"
            shapes.append((path, body, [p for p, _b, _h in _Fake.seen[before:]]))
        assert all(s == shapes[0] for s in shapes), (bid, shapes)
    for asked in ("TOOLS PLEASE", "OLD TOOLS", "ENDS FOR A TOOL"):
        with pytest.raises(agents.ToolGuardError):
            list(b.ask_stream(asked))


def test_a_local_server_is_checked_at_every_request_and_leads_nowhere_else(data_dir, fake_http):
    """The address is checked again when it is used, not only when it is saved (settings.json can be edited), and a
    server on this computer cannot pass a request on to another address."""
    from research_brain import agents
    from research_brain.agents import localhttp
    assert localhttp.get_json(fake_http + "/v1/models")["data"]
    with pytest.raises(agents.AgentError, match="redirect"):
        localhttp.get_json(fake_http + "/moved")
    with pytest.raises(agents.AgentError, match="on this computer"):
        localhttp.get_json("http://models.example.org:11434/api/tags")


def test_local_servers_refuse_non_loopback_and_report_a_server_that_is_down(data_dir):
    """A local server URL must be plain http(s) on loopback: anything else is refused for both adapters.
    A loopback server that isn't running shows as unavailable with a reason and asking it fails clearly."""
    from research_brain import agents
    for url in ("http://192.168.1.5:11434", "http://example.com", "http://127.0.0.1.nip.io:1234",
                "file:///etc/passwd", "http://user:pw@127.0.0.1:1234", "http://0.0.0.0:11434",
                "http://[::2]:1234", "ftp://127.0.0.1"):
        for bid in ("ollama", "openai-local"):
            with pytest.raises(agents.AgentError):
                agents.set_active(bid, url=url)
                pytest.fail(f"{bid} accepted {url}")
    from research_brain.agents.localhttp import check_loopback
    assert check_loopback("http://[::1]:1234/v1/") == "http://[::1]:1234/v1"
    agents.set_active("ollama", url="http://127.0.0.1:1")
    det = agents.get("ollama").detect()
    assert not det.available and det.note
    with pytest.raises(agents.AgentError):
        agents.get("ollama").ask("x")


# ---------------------------------------------------------------- the server routes through the active backend
@pytest.fixture()
def server(tmp_path, monkeypatch, data_dir):
    srv = load_server(monkeypatch, tmp_path, fake_claude=False, RB_MEMORY_WATCH="0", RB_WATCH="0")
    from fastapi.testclient import TestClient
    with TestClient(srv.app) as c:
        yield srv, c


def _sse_events(text):
    out = []
    for frame in text.split("\n\n"):
        ev, data = None, []
        for line in frame.split("\n"):
            if line.startswith("event:"):
                ev = line[6:].strip()
            elif line.startswith("data:"):
                data.append(line[5:].lstrip())
        if ev:
            out.append((ev, json.loads("\n".join(data))))
    return out


def test_server_uses_active_backend(server):
    """Choosing a backend over the API makes status, chat and streamed chat use it; unknown ids are 404 and
    non-loopback local URLs 400; a backend that tries to call a tool is stopped in research and chat."""
    srv, c = server
    from research_brain import agents
    fb = FakeBackend("fake", script=["A plain chat answer about plasma.", "Streamed answer.",
                                     "- Nothing important missing."] * 3)
    agents.register(fb)
    try:
        r = c.put("/api/agents/active", json={"id": "fake"})
        assert r.status_code == 200 and r.json()["active"] == "fake"
        st = c.get("/api/status").json()
        assert st["agent"]["name"] == "Fake fake" and st["claude"]["available"] and "Fake fake" in st["claude"]["detail"]
        lst = c.get("/api/agents").json()
        assert lst["active"] == "fake" and lst["chosen"] == "fake"
        assert {a["id"] for a in lst["agents"]} >= {"fake", "claude", "ollama", "openai-local"}
        assert all({"name", "kind", "home", "cost_note", "detection"} <= set(a) for a in lst["agents"])
        c.post("/api/notes", json={"type": "note", "private": False, "title": "Plasma notes",
                                     "body": "Debye length shields charges."})
        r = c.post("/api/chat", json={"question": "What shields charges?", "history": []})
        assert r.status_code == 200 and r.json()["answer"] == "A plain chat answer about plasma."
        prompt, system = fb.prompts[-1]
        assert "Debye length" in prompt and "TASK:" in prompt and system == srv.SYSTEM
        r = c.post("/api/chat/stream", json={"question": "What shields charges?", "history": []})
        evs = _sse_events(r.text)
        assert evs[-1][0] == "done" and evs[-1][1]["answer"] == "Streamed answer."
        assert "".join(d["text"] for e, d in evs if e == "delta") == "Streamed answer."
        assert c.put("/api/agents/active", json={"id": "nope"}).status_code == 404
        assert c.put("/api/agents/active", json={"id": "ollama", "url": "http://10.0.0.1:11434"}).status_code == 400
    finally:
        agents.unregister("fake")
    # a backend that tries to call a tool: research ends with a guard error, chat with a 502 naming the tool
    from research_brain.agents.base import ToolGuardError

    class Guarded(FakeBackend):
        def ask_stream(self, prompt, *, system="", timeout=180):
            raise ToolGuardError("Stopped: it tried to call a tool.")
            yield ""
    g = Guarded("guarded")
    agents.register(g)
    try:
        agents.set_active("guarded")
        evs = _sse_events(c.post("/api/research/stream", json={"question": "q?"}).text)
        assert evs[-1][0] == "error" and evs[-1][1]["guard"] is True
        r = c.post("/api/chat", json={"question": "q?", "history": []})
        assert r.status_code == 502 and "tool" in r.json()["detail"]
    finally:
        agents.unregister("guarded")


def test_settings_can_test_an_agent_and_show_its_setup_steps(server):
    """Settings, AI agent: Test asks that agent one small question and reports the answer and the time, or the
    agent's own reason in plain words; an unknown id is 404. Antigravity comes with its setup steps."""
    srv, c = server
    from research_brain import agents
    from research_brain.agents import AgentError
    fb = FakeBackend("fake", script=["ready"])
    agents.register(fb)

    class Broken(FakeBackend):
        def ask_stream(self, prompt, *, system="", timeout=180):
            raise AgentError("Fake broken isn't signed in. Run it once and sign in.")
            yield ""
    agents.register(Broken("broken"))

    class SignedOut(FakeBackend):
        """Installed, no sign-in (what the check of the sign-in says): Test must not start it at all. The real
        Antigravity on Windows opened the browser's sign-in page and waited a minute when it was asked."""
        def detect(self):
            return _Detection(True, version="1.0", path="/fake", signed_in=False,
                              note="Open a terminal, run it and sign in; then press Check again here.")
    out = SignedOut("signedout")
    agents.register(out)
    try:
        r = c.post("/api/agents/test", json={"id": "signedout"}).json()
        assert r == {"ok": False, "seconds": 0, "error": "Fake signedout is installed, but not signed in. Open a terminal, "
                                                         "run it and sign in; then press Check again here."}, r
        assert out.prompts == []  # nothing was asked
    finally:
        agents.unregister("signedout")
    try:
        r = c.post("/api/agents/test", json={"id": "fake"}).json()
        assert r["ok"] is True and r["answer"] == "ready" and r["seconds"] >= 0
        assert "single word" in fb.prompts[-1][0]
        r = c.post("/api/agents/test", json={"id": "broken"}).json()
        assert r["ok"] is False and "isn't signed in" in r["error"]
        assert c.post("/api/agents/test", json={"id": "nope"}).status_code == 404
        c.put("/api/agents/active", json={"id": "fake"})
        fb.script.append("ready")
        assert c.post("/api/agents/test", json={}).json()["ok"] is True  # no id: the one in use
        rows = {a["id"]: a for a in c.get("/api/agents").json()["agents"]}
        steps = rows["antigravity"]["setup"]
        # the steps for this system: its own install command, window and folder; Linux adds the no-browser step
        linux = sys.platform.startswith("linux")
        assert len(steps) == (7 if linux else 6) and "install" in steps[0]
        assert "`agy models`" in steps[-2] and "Check again" in steps[-1] and "Test" in steps[-1]
        assert "Google OAuth" in steps[2] and "browser" in steps[2] and "setup" not in rows["fake"]
        if os.name == "nt":
            assert "PowerShell" in steps[0] and "install.ps1 | iex" in steps[0] and "LOCALAPPDATA" in steps[1]
        else:
            assert "Terminal" in steps[0] and "install.sh | bash" in steps[0] and "~/.local/bin/agy" in steps[1]
        assert linux == any("SSH" in s for s in steps)
        assert not any("Terminal" in s for s in steps) if os.name == "nt" else not any("PowerShell" in s for s in steps)
        # what each message means and what to do: not found, not signed in, signed in but refused, and the rest
        trouble = rows["antigravity"]["trouble"]
        seen = " | ".join(t[0] for t in trouble)
        for words in ("Couldn't find `agy`", "no sign-in seen", "Signed in, but Test shows an error", "usage limit",
                      "too old", "tried to use a tool"):
            assert words in seen, words
        assert all(len(t) == 2 and t[1] for t in trouble) and "trouble" not in rows["fake"]
        assert "Setup check" in trouble[0][1] and "Locate" in trouble[0][1] and "Google OAuth" in trouble[1][1]
        assert "experimental" not in json.dumps(rows["antigravity"]).lower()
        assert "macOS only" not in json.dumps(rows["antigravity"])
        assert rows["antigravity"]["name"] == "Antigravity CLI" and "weekly" in rows["antigravity"]["cost_note"]
    finally:
        agents.unregister("fake")
        agents.unregister("broken")


def test_server_research_universal_loop(server):
    """Research through the server with any backend: step labels, the cited source, the tool count, and at the
    step cap a fallback answer written by the same backend under the no-tools system prompt."""
    srv, c = server
    from research_brain import agents
    nid = c.post("/api/notes", json={"type": "note", "title": "Sheath notes",
                                     "body": "Ions enter the sheath at the Bohm speed."}).json()["id"]
    fb = FakeBackend("fake", script=[
        '{"action":"search","queries":["Bohm speed"]}',
        '{"action":"read","id":"%s"}' % nid,
        '{"action":"answer","text":"Ions enter at the Bohm speed [[%s]]."}' % nid])
    agents.register(fb)
    try:
        agents.set_active("fake")
        r = c.post("/api/research/stream", json={"question": "How fast do ions enter the sheath?"})
        evs = _sse_events(r.text)
        kinds = [e for e, _ in evs]
        assert kinds[-1] == "done" and "error" not in kinds, evs[-3:]
        labels = [d["label"] for e, d in evs if e == "step" and d["status"] == "running"]
        assert labels[0].startswith("Searching your library") and labels[1].startswith("Searching: Bohm speed")
        assert labels[2] == f"Opening [[{nid}]]"
        done = evs[-1][1]
        assert done["ended"] == "done" and done["mode"] == "research" and f"[[{nid}]]" in done["answer"]
        assert done["sources"][0]["id"] == nid and done["sources"][0]["cited"]
        assert done["timing"]["tool_calls"] == 2
        # step cap: the fallback (no-tools) answer is written by the same backend
        fb.script = ['{"action":"search","query":"x"}'] * 20 + ["Best effort answer [[%s]]." % nid]
        from research_brain.agents import research
        old = research.MAX_STEPS
        research.MAX_STEPS = 2
        try:
            evs = _sse_events(c.post("/api/research/stream", json={"question": "Bohm?"}).text)
        finally:
            research.MAX_STEPS = old
        done = evs[-1][1]
        assert done["ended"] == "max_turns"
        assert any(d["label"].startswith("Step limit reached") for e, d in evs if e == "step")
        assert fb.prompts[-1][1] == srv.agent_mod.FALLBACK_SYSTEM
    finally:
        agents.unregister("fake")


def test_status_without_any_agent_and_the_status_text(server, monkeypatch):
    """With no AI available the status says none is set up and suggests a free one, with Claude only as the
    stand-in; a chosen AI that is missing is still named. The status bar shows the name (and model) only, and
    settings offer the AI choice with no API key needed."""
    _, c = server
    js = (ROOT / "static" / "app.js").read_text(encoding="utf-8")
    assert "'Claude ready'" not in js and "st-model" in js  # name (+ model) only; the dot shows ready
    s = (ROOT / "static" / "settings.js").read_text(encoding="utf-8")
    assert "id: 'agent.choose'" in s and "It never needs an API key." in s
    from research_brain import agents
    for b in agents.all_backends():
        monkeypatch.setattr(type(b), "detect", lambda self: agents.Detection(False, note="missing"))
    agents.forget_detection()
    st = c.get("/api/status").json()
    assert st["claude"]["available"] is False and "No AI is set up yet" in st["claude"]["detail"]
    assert "Antigravity has a free plan" in st["claude"]["detail"]
    # Claude is only the stand-in: the app shows "No AI set up", not an AI you don't have
    assert st["agent"]["id"] == "claude" and st["agent"]["none"] is True
    # an AI you picked that isn't there is named (it's your choice, and it says why it can't run)
    agents.set_active("codex")
    st = c.get("/api/status").json()
    assert st["agent"]["none"] is False and st["agent"]["id"] == "codex"


def test_chat_about_one_paper(server, monkeypatch):
    """Ask about this paper: the agent gets that paper (whole text when it fits) and your shareable notes on it,
    not the rest of the library; private notes on it stay out; a private paper is refused; related is opt-in.
    A paper too long to send whole goes as its best passages, plus the full page the student is on."""
    srv, c = server
    from research_brain import agents
    fb = FakeBackend("fake", script=["About the focus paper."] * 6 + ["ok"] * 3)
    agents.register(fb)
    try:
        c.put("/api/agents/active", json={"id": "fake"})
        focus = c.post("/api/notes", json={"type": "paper", "title": "Sheath edge criterion in Hall thrusters",
                                             "abstract": "We revisit the Bohm criterion at the sheath edge."}).json()
        srv.store.text_path(focus["id"]).write_text(
            "[[page 1]]\nThe Bohm criterion requires ions to enter the sheath at the sound speed.\n"
            "[[page 2]]\nSecondary electron emission weakens the sheath potential drop.", encoding="utf-8")
        c.post("/api/notes", json={"type": "fragment", "parent": focus["id"], "quote": "sound speed", "private": False,
                                   "body": "My shareable highlight about ion entry."})
        c.post("/api/notes", json={"type": "note", "parent": focus["id"], "title": "Private hunch", "private": True,
                                   "body": "Unpublished idea about emissive walls changing the criterion."})
        other = c.post("/api/notes", json={"type": "paper", "title": "Bohm criterion in magnetized sheaths",
                                             "abstract": "Bohm criterion sheath edge magnetized plasma sound speed ions."}).json()
        srv.store.text_path(other["id"]).write_text("[[page 1]]\nMagnetized presheath and the Bohm criterion.", encoding="utf-8")
        q = {"question": "What does the Bohm criterion require here?", "history": []}
        r = c.post("/api/chat", json={**q, "paper": focus["id"]})
        assert r.status_code == 200 and r.json()["paper"] == focus["id"]
        prompt, _ = fb.prompts[-1]
        assert "FOCUS PAPER" in prompt and "Secondary electron emission" in prompt and "[[page 2]]" in prompt
        assert "My shareable highlight" in prompt
        assert "Unpublished idea" not in prompt and "Private hunch" not in prompt
        assert "Magnetized presheath" not in prompt  # the rest of the library stays out by default
        assert [s["id"] for s in r.json()["sources"]] == [focus["id"]]
        r = c.post("/api/chat", json={**q, "paper": focus["id"], "include_related": True})
        assert r.status_code == 200
        assert "RELATED PAPERS" in fb.prompts[-1][0] and "Magnetized presheath" in fb.prompts[-1][0]
        r = c.post("/api/chat/stream", json={**q, "paper": focus["id"]})
        assert _sse_events(r.text)[-1][0] == "done"
        # from the PDF viewer: the page being read and a selected passage go along with the question
        r = c.post("/api/chat", json={**q, "paper": focus["id"], "page": 2,
                                      "selection": "Secondary electron emission weakens the sheath potential drop."})
        assert r.status_code == 200
        prompt = fb.prompts[-1][0]
        assert "THE STUDENT SELECTED THIS PASSAGE on p. 2" in prompt and "> Secondary electron emission weakens" in prompt
        r = c.post("/api/chat", json={**q, "paper": focus["id"], "page": 2})
        assert "reading page 2" in fb.prompts[-1][0]
        r = c.post("/api/chat", json={**q, "paper": focus["id"], "selection": "x" * 9000})
        assert "x" * 4000 in fb.prompts[-1][0] and "x" * 4001 not in fb.prompts[-1][0]  # selections are capped
        c.post(f"/api/notes/{focus['id']}/privacy", json={"private": True})
        n = len(fb.prompts)
        r = c.post("/api/chat", json={**q, "paper": focus["id"]})
        assert r.status_code == 403 and "private" in r.json()["detail"] and len(fb.prompts) == n
        assert c.post("/api/chat", json={**q, "paper": "nope-404"}).status_code == 404
        # a long paper: passages plus the page being read
        real = srv.budget.get
        monkeypatch.setattr(srv.budget, "get", lambda name: 200 if name == "paper_full_chars" else real(name))
        p = c.post("/api/notes", json={"type": "paper", "title": "Long krypton paper"}).json()
        pages = [f"[[page {i}]]\n" + (f"Filler text about topic {i}. " * 20) for i in range(1, 6)]
        pages[3] = "[[page 4]]\nThe zebra-marker sentence lives only on page four. " + "More words. " * 30
        srv.store.text_path(p["id"]).write_text("\n".join(pages), encoding="utf-8")
        r = c.post("/api/chat", json={"question": "What is on this page?", "history": [], "paper": p["id"], "page": 4})
        assert r.status_code == 200
        prompt = fb.prompts[-1][0]
        assert f"THE PAGE THEY ARE READING ([[{p['id']}]] p. 4)" in prompt and "zebra-marker" in prompt
    finally:
        agents.unregister("fake")


# ---------------------------------------------------------------- AI usage budgets (app/budget.py)
def test_budget_levels_history_trim_light_model_and_usage(data_dir):
    """The usage level sets how much each feature may send (balanced by default, unknown levels refused);
    history is trimmed to fit but keeps the latest exchange whole and the end of each cut message; the light
    model is used only inside small jobs, for AIs that have one, and can be turned off; the usage estimate
    counts the last days by purpose."""
    from research_brain import agents, budget
    assert budget.small_model("claude") == ""
    with budget.small_job():
        assert agents.model_for("claude") == "haiku"
        assert agents.model_for("codex") == agents.model_for("codex")  # no known light model: unchanged
        assert budget.small_model("codex") == ""
    budget.save(light_model=False)
    with budget.small_job():
        assert budget.small_model("claude") == ""
    assert budget.level() == "balanced"
    assert budget.get("paper_full_chars") == 80_000
    budget.save("light")
    assert budget.level() == "light" and budget.get("paper_full_chars") == 12_000
    hist = [{"role": "user" if i % 2 == 0 else "assistant", "content": f"start{i} " + "word " * 3000 + f"end{i}"} for i in range(30)]
    out = budget.trim_history(hist)
    # the latest exchange in full: the agent can read the end of its own last answer
    assert out[-1]["content"] == hist[-1]["content"] and out[-2]["content"] == hist[-2]["content"]
    assert 2 < len(out) <= 12 and sum(len(h["content"]) for h in out[:-2]) <= 20_000 + 700  # the last one cut keeps at least 600 characters
    cut = [h for h in out if "[…]" in h["content"]]
    assert all(h["content"].endswith(h["content"].rsplit(" ", 1)[-1]) and "end" in h["content"][-10:] for h in cut)
    huge = [{"role": "user", "content": "q"}, {"role": "assistant", "content": "x " * 30_000 + "the very end"}]
    assert budget.trim_history(huge)[-1]["content"].endswith("the very end")
    with pytest.raises(ValueError):
        budget.save("unlimited")
    budget.save("thorough")
    assert budget.get("critique_full_chars") == 180_000
    now = dt.datetime.now().astimezone()
    # input is what you typed (typed_chars), context what research brain sent along, output what came back
    log = [{"at": now.isoformat(), "purpose": "chat", "chars": 4000, "typed_chars": 400},
           {"at": now.isoformat(), "purpose": "critique", "chars": 40000, "typed_chars": 0},
           {"at": (now - dt.timedelta(days=30)).isoformat(), "purpose": "chat", "chars": 999999, "typed_chars": 10}]
    u = budget.usage(log, days=7)
    assert u["tokens"] == 11000 and u["typed"] == 100 and u["context"] == 10900 and u["requests"] == 2
    assert len(u["by_day"]) == 7 and u["untyped"] == 0 and "didn't record" not in u["note"]
    assert u["by_purpose"][0] == {"purpose": "critique", "tokens": 10000, "typed": 0, "context": 10000, "received": 0,
                                  "total": 10000, "requests": 1}
    # what the agent wrote back counts too, beside what was sent
    replies = [{"at": now.isoformat(), "purpose": "chat", "chars": 8000},
               {"at": (now - dt.timedelta(days=30)).isoformat(), "purpose": "chat", "chars": 999999}]
    u = budget.usage(log, days=7, replies=replies)
    assert u["tokens"] == 11000 and u["received"] == 2000 and u["total"] == 13000
    assert u["typed"] + u["context"] + u["received"] == u["total"]
    assert u["today"] == {"tokens": 11000, "typed": 100, "context": 10900, "received": 2000, "total": 13000, "requests": 2}
    assert u["by_day"][-1] == {"day": now.date().isoformat(), "tokens": 11000, "typed": 100, "context": 10900,
                               "received": 2000, "total": 13000}
    assert {"purpose": "chat", "tokens": 1000, "typed": 100, "context": 900, "received": 2000, "total": 3000,
            "requests": 1} in u["by_purpose"]
    # an older entry that didn't record what was typed: all context, and the note says so
    u = budget.usage(log + [{"at": now.isoformat(), "purpose": "chat", "chars": 400}], days=7)
    assert u["untyped"] == 1 and u["typed"] == 100 and u["context"] == 11000 and "didn't record what you typed" in u["note"]
    # typed never exceeds what was sent
    assert budget.usage([{"at": now.isoformat(), "chars": 40, "typed_chars": 4000}])["context"] == 0


PARA = ("Electron cross-field transport in the near plume exceeds the classical value by an order of magnitude, "
        "and the breathing mode modulates the ionization front at 10 to 30 kHz. ")


def test_paper_chat_and_critique_respect_the_level(server):
    """A long paper goes as passages at balanced and whole at thorough; a critique at light sends the opening,
    passages near the summary and the end; the same critique again is cached unless refreshed or the summary
    changed; the usage endpoint reports the level and the requests; an unknown level is a 400."""
    srv, c = server
    from research_brain import agents
    fb = FakeBackend("fake", script=["ok"] * 10)
    agents.register(fb)
    try:
        c.put("/api/agents/active", json={"id": "fake"})
        p = c.post("/api/notes", json={"type": "paper", "title": "Journal length paper",
                                       "summary": "Transport is anomalous near the exit."}).json()
        text = "\n".join(f"[[page {i}]]\n" + PARA * 20 for i in range(1, 31))  # ~110k characters
        srv.store.text_path(p["id"]).write_text(text, encoding="utf-8")
        q = {"question": "What drives transport?", "history": [], "paper": p["id"]}
        # balanced: too long to send whole, so passages
        assert c.post("/api/chat", json=q).status_code == 200
        assert "FULL TEXT of" not in fb.prompts[-1][0] and "PASSAGES FROM THE FOCUS PAPER" in fb.prompts[-1][0]
        # thorough: sent whole (the old behaviour)
        c.put("/api/ai-usage", json={"level": "thorough"})
        c.post("/api/chat", json=q)
        assert "FULL TEXT of" in fb.prompts[-1][0]
        # critique of a long paper at light: opening, passages near the summary, end
        c.put("/api/ai-usage", json={"level": "light"})
        r = c.post(f"/api/notes/{p['id']}/critique")
        assert r.status_code == 200 and "cached" not in r.json()
        sent = fb.prompts[-1][0]
        assert "THE PAPER IS LONG" in sent and len(sent) < 30_000
        n = len(fb.prompts)
        # the same summary of the same paper: the last critique, nothing sent
        r = c.post(f"/api/notes/{p['id']}/critique")
        assert r.json()["cached"] is True and len(fb.prompts) == n
        r = c.post(f"/api/notes/{p['id']}/critique/stream")
        assert '"cached": true' in r.text and len(fb.prompts) == n
        # ...unless asked again, or the summary changed
        c.post(f"/api/notes/{p['id']}/critique?refresh=true")
        assert len(fb.prompts) == n + 1
        c.put(f"/api/notes/{p['id']}", json={"summary": "Transport is anomalous; spokes matter."})
        c.post(f"/api/notes/{p['id']}/critique")
        assert len(fb.prompts) == n + 2
        u = c.get("/api/ai-usage").json()
        assert u["level"] == "light" and u["usage"]["requests"] >= 4 and u["usage"]["tokens"] > 0
        assert c.put("/api/ai-usage", json={"level": "max"}).status_code == 400
    finally:
        agents.unregister("fake")


# ---------------------------------------------------------------- a small local model's context window
class _FakeOllama(_Fake):
    """Ollama with /api/show, a slow first byte on request, and a prompt count in the last line."""
    show = {"model_info": {"llama.context_length": 131072}, "parameters": 'stop "<|eot_id|>"'}
    count = None      # prompt_eval_count to report (None: none)
    tags_delay = 0.0
    first_delay = 0.0

    loaded: list = []  # /api/ps: the models in memory
    tags: list = []   # /api/tags, when not the usual two

    def do_GET(self):
        if self.path == "/api/tags" and type(self).tags:
            return self._send(200, {"models": type(self).tags})
        if self.path == "/api/tags" and type(self).tags_delay:
            time.sleep(type(self).tags_delay)
        if self.path == "/api/ps":
            return self._send(200, {"models": [{"name": m} for m in type(self).loaded]})
        return super().do_GET()

    def do_POST(self):
        cls = type(self)
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)))
        cls.seen.append((self.path, body, dict(self.headers)))
        if self.path == "/api/show":
            return self._send(200, cls.show)
        if cls.first_delay:
            time.sleep(cls.first_delay)
        done = {"message": {"role": "assistant", "content": ""}, "done": True}
        if cls.count is not None:
            done["prompt_eval_count"] = cls.count
        lines = [{"message": {"role": "assistant", "content": "ok"}, "done": False}, done]
        self._send(200, ("\n".join(json.dumps(x) for x in lines) + "\n").encode(), "application/x-ndjson")


@pytest.fixture()
def fake_ollama(data_dir, monkeypatch):
    from research_brain import agents
    from research_brain.agents import ollama
    _FakeOllama.seen = []
    _FakeOllama.show = {"model_info": {"llama.context_length": 131072}, "parameters": 'stop "<|eot_id|>"'}
    _FakeOllama.count, _FakeOllama.tags_delay, _FakeOllama.first_delay = None, 0.0, 0.0
    _FakeOllama.loaded, _FakeOllama.tags = [], []
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), _FakeOllama)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    b = agents.get("ollama")
    monkeypatch.setattr(ollama.OllamaBackend, "_limits", {})
    monkeypatch.setattr(ollama.OllamaBackend, "_given", {})
    monkeypatch.setattr(ollama.OllamaBackend, "_notice", (0.0, ""))
    agents.set_active("ollama", url=f"http://127.0.0.1:{httpd.server_address[1]}", model="llama3.1:8b")
    yield b
    httpd.shutdown()


def _passages(n, size=3000):
    return "\n\n".join(f"[[p{i}]] Paper {i}, p. {i}\n" + (f"word{i} " * (size // 6)) for i in range(n))


def test_ollama_sizes_the_window_to_the_request_and_never_past_the_model_or_the_ceiling(fake_ollama, monkeypatch):
    """Every request carries options.num_ctx: small for a small prompt, larger for a long one, never above the
    memory ceiling or the model's own limit, never shrinking again (a new size reloads the model), and never a
    tools field. A window set in the model's Modelfile may go past the ceiling."""
    b = fake_ollama
    assert b.ask("hello?", system="be brief") == "ok"
    body = _FakeOllama.seen[-1][1]
    assert body["options"] == {"num_ctx": 4096} and body["keep_alive"] and "tools" not in body
    assert [p for p, _, _ in _FakeOllama.seen].count("/api/show") == 1
    b.ask("x " * 9000)  # about 5000 tokens by the estimate, plus the answer's room
    assert _FakeOllama.seen[-1][1]["options"]["num_ctx"] == 16384 or _FakeOllama.seen[-1][1]["options"]["num_ctx"] == 8192
    grown = _FakeOllama.seen[-1][1]["options"]["num_ctx"]
    b.ask("short again")
    assert _FakeOllama.seen[-1][1]["options"]["num_ctx"] == grown
    assert [p for p, _, _ in _FakeOllama.seen].count("/api/show") == 1  # asked once per model
    b.ask("y " * 60000)
    assert _FakeOllama.seen[-1][1]["options"]["num_ctx"] == 16384  # the ceiling
    monkeypatch.setenv("RB_OLLAMA_CTX_MAX", "32768")
    b.ask("y " * 60000)
    assert _FakeOllama.seen[-1][1]["options"]["num_ctx"] == 32768
    from research_brain.agents import ollama
    monkeypatch.setattr(ollama.OllamaBackend, "_limits", {})
    monkeypatch.setattr(ollama.OllamaBackend, "_given", {})
    _FakeOllama.show = {"model_info": {"gemma.context_length": 8192}, "parameters": ""}
    b.ask("y " * 60000)
    assert _FakeOllama.seen[-1][1]["options"]["num_ctx"] == 8192  # the model's own limit
    assert b.context_info()["model_limit"] == 8192 and b.context_info()["window"] == 8192


def test_ollama_fits_a_long_prompt_to_the_window_and_says_what_was_left_out(fake_ollama):
    """A prompt longer than the largest window allowed loses its lowest ranked passages first, keeps the question
    and the brief at the end whole, fits the window by the estimate, and the user is told how many passages fit,
    once. A prompt that fits is sent untouched and says nothing."""
    from research_brain import agents
    from research_brain.agents import fit
    b = fake_ollama
    tail = "\n\n---\nTASK: Answer the QUESTION-MARKER. OUTPUT BRIEF: reply in JSON, BRIEF-MARKER."
    prompt = "RELEVANT PASSAGES (most relevant first; each heading is how to cite it):\n\n" + _passages(30) + tail
    assert b.ask(prompt, system="SYSTEM-MARKER") == "ok"
    body = _FakeOllama.seen[-1][1]
    sent = body["messages"][-1]["content"]
    assert body["messages"][0]["content"] == "SYSTEM-MARKER" and sent.endswith(tail)
    assert "[[p0]]" in sent and "[[p1]]" in sent and "[[p29]]" not in sent
    kept = sent.count("[[p")
    assert 2 < kept < 30 and all(f"[[p{i}]]" in sent for i in range(kept))  # the best ranked ones, in order
    assert fit.tokens(sent) + fit.tokens("SYSTEM-MARKER") + 3000 <= body["options"]["num_ctx"] == 16384
    note = agents.take_notice()
    assert f"{kept} of 30 library passages fit this model's window (16k tokens)" in note
    assert agents.take_notice() == ""  # said once
    b.ask("RELEVANT PASSAGES:\n\n" + _passages(3) + tail)
    assert _FakeOllama.seen[-1][1]["messages"][-1]["content"].count("[[p") == 3 and agents.take_notice() == ""


def test_fit_drops_old_turns_passages_then_old_exchanges_and_never_the_question():
    from research_brain.agents import fit
    turn = lambda q, n: f"=== STUDENT ===\nPASSAGES:\n\n{_passages(n, 1200)}\n\nQUESTION: {q}\n\n=== YOU ===\n"  # noqa: E731
    prompt = "HEAD\n\n" + turn("first", 4) + "An answer one. " * 40 + "\n\n" + turn("second", 4) + "An answer two. " * 40 + "\n\n" + turn("the last question", 4)
    out, info = fit.fit(prompt, len(prompt) - 3000)  # a little too long: only earlier turns' passages go
    assert out.count("[[p") == info["kept"] < 12 and out.split("=== STUDENT ===")[-1].count("[[p") == 4
    assert "QUESTION: first" in out and info["turns_dropped"] == 0 and not info["cut"]
    out, info = fit.fit(prompt, 3200)  # far too long: old exchanges go whole, the last turn keeps its best passages
    assert len(out) <= 3200 and "QUESTION: the last question" in out and out.endswith("=== YOU ===\n")
    assert "QUESTION: first" not in out and info["turns_dropped"] >= 1 and "[[p0]]" in out and "[[p3]]" not in out
    out, info = fit.fit("x" * 50000 + "\n\nTASK: the question", 2000)  # nothing to drop: cut, the end kept
    assert len(out) <= 2000 and out.endswith("TASK: the question") and info["cut"]
    assert "cut to fit" in fit.notice(info, 4096) and fit.fit("short", 100) == ("short", {})


def test_ollama_says_when_the_server_cut_the_prompt_anyway(fake_ollama):
    """prompt_eval_count at the window's size for a prompt that is longer than the window: the answer came from a
    cut prompt, and the user is told instead of getting a confused answer with no explanation."""
    from research_brain import agents
    from research_brain.agents import fit
    b = fake_ollama
    _FakeOllama.count = 16384
    old = fit.CHARS_PER_TOKEN
    fit.CHARS_PER_TOKEN = 12  # an estimate far too low (dense text): the prompt goes out longer than the window
    try:
        b.ask("z" * 120000)
    finally:
        fit.CHARS_PER_TOKEN = old
    assert "Ollama cut the beginning" in agents.take_notice()
    _FakeOllama.count = 900
    b.ask("a normal question")
    assert agents.take_notice() == ""


def test_ollama_that_is_slow_is_busy_not_missing_and_a_slow_first_piece_is_waited_for(fake_ollama, monkeypatch):
    """A model list that doesn't come in time, from a server whose /api/version answers, is a busy server: still
    available. A first piece that takes longer than the answer's time limit is waited for (the limit counts from
    the first piece); a server that sends nothing at all within the first wait is stopped with a plain message."""
    from research_brain import agents
    from research_brain.agents import localhttp, ollama
    b = fake_ollama
    real = localhttp.get_json
    monkeypatch.setattr(ollama, "get_json", lambda url, timeout=3.0: real(url, timeout=0.3 if url.endswith("/api/tags") else timeout))
    _FakeOllama.tags_delay = 1.0
    det = b.detect()
    assert det.available and "busy" in det.note
    _FakeOllama.tags_delay = 0.0
    assert b.detect().available and "llama3.1:8b" in b.detect().note
    _FakeOllama.first_delay = 1.5
    assert "".join(b.ask_stream("q", timeout=1)) == "ok"  # the 1 s limit starts at the first piece
    monkeypatch.setattr(ollama, "FIRST_WAIT", 0.5)
    monkeypatch.setattr(localhttp, "_request", lambda url, body, timeout, _r=localhttp._request: _r(url, body, min(timeout, 0.5)))
    with pytest.raises(agents.AgentError, match="sent nothing"):
        list(b.ask_stream("q", timeout=1))


def _once_waiting():
    """What a local model's request says it is waiting on, once it says it. The request first asks Ollama which
    model, its limits and whether it is in memory, which took over the 0.4 s this slept for on a busy Windows
    runner: then nothing was waiting yet. It is asked until it answers (the fake sends its first piece 1.2 s after
    the request itself arrives, so the wait is still on)."""
    from research_brain import agents
    end = time.monotonic() + 10
    while time.monotonic() < end:
        w = agents.waiting()
        if w:
            return w
        time.sleep(0.02)
    return {}


def test_a_local_model_says_it_is_loading_then_reading_before_its_first_words(server, fake_ollama, monkeypatch):
    """Before the first piece, the adapter says what the wait is: "loading" while Ollama doesn't list the model as
    in memory when the request begins (/api/ps), "reading" with the number of library passages when it is, nothing once the answer has
    begun. The streamed chat sends it as a `status` event before the first delta, each text once."""
    from research_brain import agents
    b = fake_ollama
    assert agents.waiting() == {}
    _FakeOllama.first_delay = 1.2
    seen = []
    t = threading.Thread(target=lambda: seen.append("".join(b.ask_stream("Q\n\n" + _passages(3, 300) + "\n\n=== QUESTION ===\nwhy?"))))
    t.start()
    w = _once_waiting()
    assert w["state"] == "loading" and w["passages"] == 3 and w["model"] == "llama3.1:8b"
    t.join(10)
    assert seen == ["ok"] and agents.waiting() == {}
    _FakeOllama.loaded = ["llama3.1:8b"]  # in memory when the next request begins: it is reading
    lib = "RELEVANT PASSAGES:\n\n" + "\n\n".join(f"### [[n{i}]] p. {i}\nFrom: Paper {i} (paper text)\ntext {i}" for i in range(4))
    t = threading.Thread(target=lambda: seen.append("".join(b.ask_stream(lib + "\n\n=== QUESTION ===\nwhy?"))))
    t.start()
    w = _once_waiting()
    assert w["state"] == "reading" and w["passages"] == 4  # the library chat's own passage headings are counted
    t.join(10)
    # the streamed chat: a status event before the first words (the page shows it with the seconds)
    srv, c = server
    _FakeOllama.loaded, _FakeOllama.first_delay = [], 4.5
    c.post("/api/notes", json={"type": "note", "private": False, "title": "Plasma notes", "body": "Debye length shields charges."})
    for more in ({}, {"thread": "lib-1"}):  # the page's chat has a thread (app/chat_session.py): the same there
        r = c.post("/api/chat/stream", json={"question": "What shields charges?", "history": [], **more})
        evs = _sse_events(r.text)
        names = [e for e, _ in evs]
        assert "status" in names and names.index("status") < names.index("delta"), names
        texts = [d["text"] for e, d in evs if e == "status"]
        assert texts[0] == "Loading the model (llama3.1:8b)…" and len(texts) == len(set(texts))
        assert [d for e, d in evs if e == "done"][0]["answer"] == "ok"


def test_settings_are_told_the_local_models_window(fake_ollama):
    """The agent list carries, for a local model that is running, the window it gets and the model's own limit
    (Settings shows both): the memory ceiling here, since the model allows more."""
    from research_brain import agents
    d = agents.describe(fake_ollama, fresh=True)
    assert d["context"] == {"model": "llama3.1:8b", "model_limit": 131072, "window": 16384, "ceiling": 16384}
    from research_brain import compaction
    assert compaction.window_for(fake_ollama) == 16384  # the chat's "getting long" notice counts against this
    _FakeOllama.show = {"model_info": {"llama.context_length": 8192}}
    fake_ollama._limits.clear()
    assert agents.describe(fake_ollama)["context"]["window"] == 8192 and compaction.window_for(fake_ollama) == 8192


def test_input_and_output_are_on_the_plans_own_count():
    """The owner, 2026-12-17: "everything that a user types is input. Every thing that research brain uses the plan
    for is output", and the plan's "Research brain N tokens" must agree. A day the agent reported tokens for is
    counted in those; a day it reported none for keeps the estimate; a feature's part is the week's count split."""
    import datetime as dt
    from research_brain import budget
    now = dt.datetime.now().astimezone()
    today, yday = now.date().isoformat(), (now - dt.timedelta(days=1)).date().isoformat()
    at = lambda d: (now - dt.timedelta(days=d)).replace(hour=12).isoformat()  # noqa: E731
    sent = [{"at": at(0), "chars": 4000, "typed_chars": 40, "purpose": "chat"},
            {"at": at(1), "chars": 8000, "typed_chars": 80, "purpose": "research"}]
    got = [{"at": at(0), "chars": 400, "purpose": "chat"}, {"at": at(1), "chars": 800, "purpose": "research"}]
    u = budget.with_plan(budget.usage(sent, days=7, replies=got), {today: 5000})
    assert u["reported"] is True
    assert (u["today"]["input"], u["today"]["output"], u["today"]["plan"]) == (10, 4990, 5000)   # as the agent reported
    y = next(d for d in u["by_day"] if d["day"] == yday)
    assert (y["input"], y["output"]) == (20, 2180)                                               # the estimate: 2000 sent + 200 back
    assert u["plan"] == 5000 + 2200 == u["input"] + u["output"] and u["input"] == 30
    parts = {p["purpose"]: p for p in u["by_purpose"]}
    assert abs(sum(p["plan"] for p in parts.values()) - u["plan"]) <= 2
    none = budget.with_plan(budget.usage(sent, days=7, replies=got), {})
    assert none["reported"] is False and none["today"]["output"] == 1000 - 10 + 100


# ---------------------------------------------------------------- Ollama's cloud models
CLOUD = {"name": "gpt-oss:120b-cloud", "remote_model": "gpt-oss:120b", "remote_host": "https://ollama.com:443"}


def test_an_ollama_cloud_model_is_not_on_this_computer(fake_ollama, monkeypatch):
    """Ollama serves its cloud models at the same local address and passes what they are asked on to ollama.com. So
    "Let a local model server read private items" doesn't count for them, under whatever name they were saved."""
    from research_brain import agents, privacy, weeks
    ol = agents.get("ollama")
    monkeypatch.setattr(privacy, "settings", lambda: {"private_ok_for_local_ai": True})

    agents.set_active("ollama", model="llama3.1:8b")
    assert privacy.local_exception(ol) and not weeks.hosted(ol)

    agents.set_active("ollama", model="gpt-oss:120b-cloud")
    assert not privacy.local_exception(ol) and weeks.hosted(ol)
    assert "ollama.com" in ol.detect().note

    agents.set_active("ollama", model="my-own-name")  # a copy of a cloud model: only the server can tell
    _FakeOllama.show = {"remote_model": "gpt-oss:120b", "remote_host": "https://ollama.com:443"}
    assert not privacy.local_exception(ol) and weeks.hosted(ol)

    monkeypatch.setattr("research_brain.agents.ollama.post_json", lambda *a, **k: (_ for _ in ()).throw(agents.AgentError("busy")))
    agents.set_active("ollama", model="not-asked-about-yet")  # can't tell: private items stay here
    assert not privacy.local_exception(ol)
    monkeypatch.setattr(type(ol), "runs_here", lambda self: 1 / 0)
    assert not privacy.local_exception(ol)


def test_ollamas_cloud_model_is_none_of_this_computer_through_the_other_agent_either(fake_ollama, monkeypatch):
    """Ollama's own address given to "LM Studio or another local server": its cloud models counted as running here."""
    from research_brain import agents, privacy, weeks
    from research_brain.agents import openai_local
    url, other = agents.get("ollama").base_url() + "/v1", agents.get("openai-local")
    monkeypatch.setattr(privacy, "settings", lambda: {"private_ok_for_local_ai": True})
    monkeypatch.setattr(openai_local, "url_for", lambda _id: url)
    said = {"version": "0.12"}
    monkeypatch.setattr(openai_local, "get_json", lambda u, timeout=3: said if u.endswith("/api/version") else {"data": []})
    show = {}
    monkeypatch.setattr(openai_local, "post_json", lambda u, body, timeout=5: show)
    for model, there, here in (("llama3.1:8b", {}, True), ("gpt-oss:120b-cloud", {}, False),
                               ("my-own-name", {"remote_host": "https://ollama.com:443"}, False)):
        monkeypatch.setattr(openai_local, "model_for", lambda _id, m=model: m)
        show.clear()
        show.update(there)
        assert privacy.local_exception(other) is here and weeks.hosted(other) is not here, model
    said.clear()  # another server, which knows nothing of Ollama's questions
    assert privacy.local_exception(other)
    for why, here in (("The local model server answered 404: Not Found", True), ("timed out", False),
                      ("The local model server answered 429: later", False), ("The local model server answered 503: it answered 404", False)):  # no such page there; no answer: not known
        monkeypatch.setattr(openai_local, "get_json", lambda *a, w=why, **k: (_ for _ in ()).throw(agents.AgentError(w)))
        assert privacy.local_exception(other) is here


def test_ollamas_default_is_a_model_on_this_computer(fake_ollama):
    from research_brain import agents
    _FakeOllama.tags = [CLOUD, {"name": "qwen2.5:7b"}]
    agents.set_active("ollama", model="")
    ol = agents.get("ollama")
    assert ol.models() == ["qwen2.5:7b", "gpt-oss:120b-cloud"] and ol.model() == "qwen2.5:7b"
