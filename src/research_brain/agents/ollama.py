"""Ollama (https://ollama.com): models running on this computer, at http://127.0.0.1:11434 by default.

Free and offline. /api/tags lists installed models (and doubles as detection), /api/chat streams the
answer as newline-delimited JSON. The request never carries a `tools` field; a reply that contains
tool calls anyway is refused (ToolGuardError). Loopback addresses only (app/agents/localhttp.py).
Address: settings `agent_urls.ollama`, else RB_OLLAMA_URL, else OLLAMA_HOST if it is loopback.

Its cloud models come through the same address and run on ollama.com: runs_here() is False for them, so they are
treated like any hosted AI (app/privacy.py), and the default model is one on this computer when there is one.

The context window: Ollama cuts a prompt longer than the window it loaded the model with, silently and from
the front. Every request therefore carries `options.num_ctx`, sized to the prompt plus room for the answer,
never above the model's own limit (/api/show) or the memory ceiling (settings `local_ctx_max`, else
RB_OLLAMA_CTX_MAX, else 16384 tokens: a larger window needs much more memory). A prompt that is too long even
for that is fitted first (app/agents/fit.py) and the user is told what was left out (take_notice()).
A model that is loading or reading a long prompt sends nothing for a while: the wait for the first piece has
its own, longer limit, and the answer's time limit counts from that first piece.
"""
from __future__ import annotations

import json
import os
import threading
import time
from typing import Iterator

from . import fit, model_for, register, setting, url_for
from .base import AgentError, Backend, Detection, ToolGuardError
from .localhttp import check_loopback, get_json, post_json, post_lines

DEFAULT_URL = "http://127.0.0.1:11434"
CTX_MAX = 16384        # the default memory ceiling for the window, in tokens
CTX_MIN = 4096
ANSWER_ROOM = 3000     # tokens kept free for the answer (a deck or a set of idea cards is long)
FIRST_WAIT = float(os.environ.get("RB_OLLAMA_FIRST_WAIT", "600"))  # loading a model and reading a long prompt
KEEP_ALIVE = os.environ.get("RB_OLLAMA_KEEP_ALIVE", "20m")         # the model stays loaded between questions


def messages(prompt: str, system: str) -> list[dict]:
    msgs = [{"role": "system", "content": system}] if system else []
    return msgs + [{"role": "user", "content": prompt}]


class OllamaBackend(Backend):
    id = "ollama"
    name = "Ollama"
    kind = "local-server"
    home = "https://ollama.com/download"
    cost_note = "Free and offline. Needs a capable machine; answers are weaker than the big hosted agents."

    def check_url(self, url: str) -> str:
        return check_loopback(url)

    def base_url(self) -> str:
        for cand in (url_for(self.id), os.environ.get("RB_OLLAMA_URL", "")):
            if cand.strip():
                return check_loopback(cand)
        host = os.environ.get("OLLAMA_HOST", "").strip()
        if host:
            if "://" not in host:
                host = "http://" + host
            try:
                return check_loopback(host)
            except AgentError:
                pass  # e.g. 0.0.0.0 (a bind address): use the default
        return DEFAULT_URL

    def models(self, timeout: float = 5) -> list[str]:
        data = get_json(self.base_url() + "/api/tags", timeout=timeout)
        rows = data.get("models") if isinstance(data, dict) else None
        names = [(bool(m.get("remote_host")), str(m.get("name") or m.get("model"))) for m in rows or []
                 if isinstance(m, dict) and (m.get("name") or m.get("model"))]
        return [n for _, n in sorted(names, key=lambda x: x[0])]  # the ones on this computer first

    def runs_here(self) -> bool:
        """False for a cloud model, and when Ollama can't be asked about the model."""
        try:
            model = self.model()
        except AgentError:
            return False
        return not model.endswith((":cloud", "-cloud")) and self.limits(model).get("remote") is False

    def model(self) -> str:
        chosen = model_for(self.id)
        if chosen:
            return chosen
        names = self.models()
        if not names:
            raise AgentError("Ollama has no models yet. Download one in Terminal, for example `ollama pull llama3.1`.")
        return names[0]

    def detect(self) -> Detection:
        from .. import programs
        exe = programs.find("ollama")
        names = None
        for _ in range(2):  # a server that is loading a model can miss one check
            try:
                names = self.models()
                break
            except AgentError:
                continue
        if names is None:
            try:  # the model list is slow, but the server answers: it is busy, not missing
                v = get_json(self.base_url() + "/api/version", timeout=5)
                if isinstance(v, dict) and v.get("version"):
                    return Detection(True, version=str(v["version"]), path=self.base_url(), signed_in=True,
                                     note="Ollama is busy (loading a model or answering); it will take the next request.")
            except AgentError:
                pass
        if names is None:
            note = ("Ollama is installed but not running. Open the Ollama app, or run `ollama serve`."
                    if exe else "Install Ollama, then download a model with `ollama pull <model>`.")
            return Detection(False, path=exe, signed_in=None, note=note)
        version = ""
        try:
            v = get_json(self.base_url() + "/api/version", timeout=5)
            version = str(v.get("version") or "") if isinstance(v, dict) else ""
        except AgentError:
            pass
        if not names:
            return Detection(False, version=version, path=exe or self.base_url(), signed_in=None,
                             note="Ollama is running but has no models. Download one, e.g. `ollama pull llama3.1`.")
        chosen = model_for(self.id)
        note = f"Model: {chosen or names[0]}." + ("" if not chosen or chosen in names else " (not installed)")
        if not self.runs_here():
            note += (" It runs on ollama.com, not on this computer: what you ask is sent there, and private items are left out "
                     "as for any hosted AI.")
        return Detection(True, version=version, path=self.base_url(), signed_in=True, note=note)

    _limits: dict = {}
    _given: dict = {}
    _notice: tuple = (0.0, "")
    _wait: dict = {}
    _lock = threading.Lock()

    reads_images = True  # with a vision model (llava, llama3.2-vision, qwen2.5vl, gemma3, ...)

    def ask_images(self, prompt: str, images: list[tuple[str, str]], *, system: str = "", timeout: float = 300) -> str:
        msgs = messages(prompt, system)
        msgs[-1]["images"] = [data for _, data in images]
        return "".join(self._chat(msgs, timeout)).strip()

    def ask_stream(self, prompt: str, *, system: str = "", timeout: float = 180) -> Iterator[str]:
        yield from self._chat(messages(prompt, system), timeout)

    # ------------------------------------------------------------ the context window
    def ceiling(self) -> int:
        """The most tokens the window may be set to (memory grows with it): settings `local_ctx_max`."""
        for cand in (setting("local_ctx_max"), os.environ.get("RB_OLLAMA_CTX_MAX")):
            try:
                n = int(cand)
            except (TypeError, ValueError):
                continue
            if n >= 2048:
                return min(n, 262144)
        return CTX_MAX

    def limits(self, model: str) -> dict:
        """{"context_length": the model's own limit or 0, "num_ctx": the window its Modelfile sets or 0, "remote":
        whether another computer runs it (absent when Ollama didn't answer)}, from /api/show (kept per server and model; an unknown model or an old server gives zeros)."""
        key = (self.base_url(), model)
        hit = self._limits.get(key)
        if hit:
            return hit
        out = {"context_length": 0, "num_ctx": 0}
        try:
            data = post_json(self.base_url() + "/api/show", {"model": model}, timeout=5)
        except AgentError:
            return out  # not kept: asked again next time
        if isinstance(data, dict):
            out["remote"] = bool(data.get("remote_host"))
            for k, v in (data.get("model_info") or {}).items():
                if str(k).endswith(".context_length") and isinstance(v, int):
                    out["context_length"] = v
            for line in str(data.get("parameters") or "").splitlines():
                bits = line.split()
                if len(bits) == 2 and bits[0] == "num_ctx" and bits[1].isdigit():
                    out["num_ctx"] = int(bits[1])
        self._limits[key] = out
        return out

    def window(self, model: str, need: int) -> int:
        """The num_ctx to ask for: enough for `need` tokens, in steps (a new size makes Ollama load the model
        again, so it never shrinks below what this model was last given), capped by the model and the ceiling."""
        lim = self.limits(model)
        cap = max(self.ceiling(), lim["num_ctx"])  # a window the user set in a Modelfile is theirs to have
        if lim["context_length"]:
            cap = min(cap, lim["context_length"])
        n = CTX_MIN
        while n < need and n < cap:
            n *= 2
        n = min(n, cap)
        with self._lock:
            n = max(n, min(self._given.get(model, 0), cap))
            self._given[model] = n
        return n

    def context_info(self) -> dict:
        """For Settings: the chosen model's own limit and the window research brain will use at most."""
        try:
            model = self.model()
            lim = self.limits(model)
        except AgentError:
            return {}
        cap = max(self.ceiling(), lim["num_ctx"])
        if lim["context_length"]:
            cap = min(cap, lim["context_length"])
        return {"model": model, "model_limit": lim["context_length"], "window": cap, "ceiling": self.ceiling()}

    def waiting(self) -> dict:
        """While a request has sent no words yet: {"state": "loading" (the model was not in memory when the request began) or
        "reading" (it is reading the prompt), "passages": library passages in the prompt, "seconds": waited so far}. {} when
        nothing is waiting. For the page's "Loading the model" line (app/server.py _claude_sse)."""
        w = dict(self._wait)
        if not w:
            return {}
        return {"state": "reading" if w["loaded"] else "loading", "passages": w["passages"],
                "seconds": int(time.monotonic() - w["since"]), "model": w["model"]}

    def _loaded(self, model: str) -> bool:
        """Whether Ollama had the model in memory (/api/ps) when the request began. Ollama lists a model as soon
        as it starts loading it, so this is asked before the request, not during the wait."""
        try:
            ps = get_json(self.base_url() + "/api/ps", timeout=2)
            names = [str(m.get("name") or m.get("model")) for m in (ps.get("models") or []) if isinstance(m, dict)]
        except (AgentError, AttributeError):
            return True  # an old server, or a busy one: it is reading as far as anyone can tell
        return model in names or model + ":latest" in names

    def take_notice(self) -> str:
        """What the last request left out to fit the window, once ("" when nothing, or when it is old)."""
        with self._lock:
            at, text = self._notice
            self._notice = (0.0, "")
        return text if text and time.monotonic() - at < 900 else ""

    def _note(self, text: str) -> None:
        with self._lock:
            self._notice = (time.monotonic(), text)

    def _chat(self, msgs: list[dict], timeout: float) -> Iterator[str]:
        model = self.model()
        system = sum(fit.tokens(m["content"]) for m in msgs[:-1])
        want = system + fit.tokens(msgs[-1]["content"]) + ANSWER_ROOM
        num_ctx = self.window(model, want)
        self._note("")
        if want > num_ctx:  # too long even for the largest window allowed: take material out, and say so
            room = max(1000, int((num_ctx - ANSWER_ROOM - system) * fit.CHARS_PER_TOKEN))
            msgs = msgs[:-1] + [dict(msgs[-1])]
            msgs[-1]["content"], info = fit.fit(msgs[-1]["content"], room)
            self._note(fit.notice(info, num_ctx))
        body = {"model": model, "messages": msgs, "stream": True, "options": {"num_ctx": num_ctx},
                "keep_alive": KEEP_ALIVE}
        mine = {"since": time.monotonic(), "model": model, "passages": len(fit._blocks(msgs[-1]["content"])),
                "loaded": self._loaded(model)}
        self._wait = mine
        try:
            yield from self._read(body, timeout, num_ctx, msgs)
        finally:
            if self._wait is mine:
                self._wait = {}

    def _read(self, body: dict, timeout: float, num_ctx: int, msgs: list[dict]) -> Iterator[str]:
        from ..claude_cli import Phase
        got = False
        thought = False
        for line in post_lines(self.base_url() + "/api/chat", body, timeout, first_wait=FIRST_WAIT):
            self._wait = {}  # the first piece is here
            try:
                ev = json.loads(line)
            except ValueError:
                continue
            if not isinstance(ev, dict):
                continue
            if ev.get("error"):
                raise AgentError(f"Ollama: {str(ev['error'])[:400]}")
            msg = ev.get("message") or {}
            if msg.get("tool_calls"):
                raise ToolGuardError("Stopped the local model: it tried to call a tool, which research_brain doesn't allow.")
            if not got and not thought and msg.get("thinking"):
                thought = True
                yield Phase("thinking")
            text = msg.get("content") or ""
            if text:
                got = True
                yield text
            if ev.get("done"):
                # the server cut the prompt anyway (an estimate that was too low, or a server that ignored the
                # window): it read about a full window of a prompt that is longer than that
                read = ev.get("prompt_eval_count")
                sent = sum(len(m["content"]) for m in msgs)
                if isinstance(read, int) and read >= num_ctx - 64 and sent / 5.5 > num_ctx:
                    self._note(f"This answer may be confused: the prompt was longer than this model's window "
                               f"({num_ctx} tokens) and Ollama cut the beginning of it.")
                break
        if not got:
            raise AgentError("Ollama returned an empty answer.")


register(OllamaBackend())
