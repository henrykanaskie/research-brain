"""Registry of AI backends (see base.py for the interface and the rules every backend follows).

Each adapter module in this package calls register(Backend()) when imported; every module here is
imported on first use (one that fails to import is skipped and logged once). The user's choice is the
`agent` key in the app settings file (app/paths.py); without one, the first available backend in
ORDER is used. RB_AGENT (environment) overrides the saved choice, e.g. for tests or scripting.
"""
from __future__ import annotations

import contextlib

import importlib
import logging
import os
import pkgutil
import threading
import time

from .base import AgentError, Backend, Detection, ToolGuardError  # noqa: F401

ORDER = ("claude", "codex", "antigravity", "copilot", "opencode", "qwen", "cursor", "ollama", "openai-local")
_SKIP = {"base", "research"}

_backends: dict[str, Backend] = {}
_loaded = False
_lock = threading.RLock()
_failed: set[str] = set()
log = logging.getLogger("research_brain.agents")


def register(backend: Backend) -> Backend:
    _guard_backend(backend)
    with _lock:
        _backends[backend.id] = backend
    return backend


# ---------------------------------------------------------------- the privacy choke point (app/privacy.py)
# Every backend's ask / ask_stream / ask_parts / stream_parts / ask_images / stream_images is wrapped when it is registered, so nothing
# reaches a model without privacy.check_send: [[links]] to private notes are scrubbed, any private id or
# copied private text refuses the call (PrivacyError, an AgentError) and the send is written to the audit
# log. Callers that know more (the purpose, e.g. "chat") call guard_send first; the wrapper then sees the
# same, already approved, text and neither checks nor logs it twice.
def guard_send(backend: Backend, purpose: str, *parts: str, sources=None, approve=(), typed: int = 0,
               pictures: int = 0) -> list[str]:
    """typed: characters of the send that you typed (the question box), for AI usage's Input; 0 otherwise.
    pictures: how many go along with the text, for the send log (they can't be checked for private words)."""
    from .. import planlimits, privacy
    if purpose and purpose != "other":  # what the answer to this send is for (counted by the backend's wrapper)
        _purpose.p = (purpose, time.monotonic())
    # the plan's buffer (app/planlimits.py): nearly used up and not yet OK'd -> UsageBufferError (HTTP 409)
    planlimits.gate(getattr(backend, "id", ""))
    return privacy.check_send(backend, purpose, list(parts), sources=sources, approve=approve, typed=typed, pictures=pictures)


# ---------------------------------------------------------------- what comes back (AI usage, app/budget.py)
# The same wrappers count each answer's size once (privacy.log_reply, no content): a backend whose ask() calls its
# own ask_parts(), or whose ask_stream() iterates its own stream_parts(), is one answer, counted by the outermost
# call on that thread.
_depth = threading.local()
_purpose = threading.local()  # (purpose, when) of this thread's latest guard_send: its answer is counted under it


def _take_purpose() -> str | None:
    """The purpose a send on this thread just gave (within a few seconds), once: its answer is logged under that
    purpose, not under whatever another thread sent last (a background job and your question at the same time)."""
    got = getattr(_purpose, "p", None)
    _purpose.p = None
    if got and time.monotonic() - got[1] < 10.0:
        return got[0]
    return None


def _nested() -> bool:
    return getattr(_depth, "n", 0) > 0


@contextlib.contextmanager
def _inside():
    _depth.n = getattr(_depth, "n", 0) + 1
    try:
        yield
    finally:
        _depth.n -= 1


def _count_reply(b: Backend, n: int, purpose: str | None = None) -> None:
    if n <= 0:
        return
    try:
        from .. import planlimits, privacy
        privacy.log_reply(b, n, purpose)
        if not os.environ.get("PYTEST_CURRENT_TEST") and callable(getattr(b, "poll_usage", None)):
            planlimits.refresh_async(getattr(b, "id", ""), force=True)
    except Exception:  # counting never breaks an answer
        pass


def _counted_call(b: Backend, fn, *a, purpose: str | None = None, **kw):
    if _nested():
        return fn(*a, **kw)
    with _inside():
        out = fn(*a, **kw)
    _count_reply(b, len(out) if isinstance(out, str) else 0, purpose)
    return out


def _counted_stream(b: Backend, gen, purpose: str | None = None):
    """Re-yield gen's pieces; when it ends (or is closed), count what it yielded unless an outer call counts."""
    outer = not _nested()
    n = 0
    try:
        while True:
            with _inside():
                try:
                    piece = next(gen)
                except StopIteration:
                    return
            if isinstance(piece, str):
                n += len(piece)
            yield piece
    finally:
        if outer:
            _count_reply(b, n, purpose)
        close = getattr(gen, "close", None)
        if close:
            close()


def _guard_backend(b: Backend) -> None:
    if getattr(b, "_rb_privacy_wrapped", False):
        return
    import functools

    def wrap_plain(fn):
        @functools.wraps(fn)
        def ask(prompt, *a, **kw):
            p = _take_purpose()
            (prompt,) = guard_send(b, "other", prompt)
            return _counted_call(b, fn, prompt, *a, purpose=p, **kw)
        return ask

    def wrap_stream(fn):
        @functools.wraps(fn)
        def ask_stream(prompt, *a, **kw):
            p = _take_purpose()
            (prompt,) = guard_send(b, "other", prompt)  # before the process starts, not at first read
            return _counted_stream(b, iter(fn(prompt, *a, **kw)), p)
        return ask_stream

    def wrap_parts(fn):
        @functools.wraps(fn)
        def parts(instruction, context="", system="", *a, **kw):
            p = _take_purpose()
            instruction, context = guard_send(b, "other", instruction, context)
            return _counted_call(b, fn, instruction, context, system, *a, purpose=p, **kw)
        return parts

    def wrap_stream_parts(fn):
        @functools.wraps(fn)
        def parts(instruction, context="", system="", *a, **kw):
            p = _take_purpose()
            instruction, context = guard_send(b, "other", instruction, context)
            return _counted_stream(b, iter(fn(instruction, context, system, *a, **kw)), p)
        return parts

    def wrap_images(fn):  # the text is checked like any other; the pictures can't be (they are what you attached)
        @functools.wraps(fn)
        def ask_images(prompt, images, *a, **kw):
            p = _take_purpose()
            (prompt,) = guard_send(b, "other", prompt, pictures=len(images))
            return _counted_call(b, fn, prompt, images, *a, purpose=p, **kw)
        return ask_images

    def wrap_stream_images(fn):
        @functools.wraps(fn)
        def stream_images(prompt, images, *a, **kw):
            p = _take_purpose()
            (prompt,) = guard_send(b, "other", prompt, pictures=len(images))
            return _counted_stream(b, iter(fn(prompt, images, *a, **kw)), p)
        return stream_images

    for name, wrap in (("ask", wrap_plain), ("ask_stream", wrap_stream), ("ask_web_stream", wrap_stream),
                       ("ask_parts", wrap_parts),
                       ("stream_parts", wrap_stream_parts), ("ask_images", wrap_images),
                       ("stream_images", wrap_stream_images)):
        fn = getattr(b, name, None)
        if callable(fn):
            try:
                setattr(b, name, wrap(fn))
            except (AttributeError, TypeError):  # pragma: no cover (a backend with __slots__)
                pass
    try:
        b._rb_privacy_wrapped = True
    except AttributeError:  # pragma: no cover
        pass


def unregister(backend_id: str) -> None:
    with _lock:
        _backends.pop(backend_id, None)


def _load() -> None:
    global _loaded
    with _lock:
        if _loaded:
            return
        _loaded = True
        for m in pkgutil.iter_modules(__path__):
            if m.name in _SKIP or m.name.startswith("_"):
                continue
            try:
                importlib.import_module(f"{__name__}.{m.name}")
            except Exception as e:  # a broken adapter must not take the app down
                if m.name not in _failed:
                    _failed.add(m.name)
                    log.warning("research_brain: skipped AI agent adapter %s (%s: %s)", m.name, type(e).__name__, e)


def _rank(b: Backend) -> tuple[int, str]:
    return (ORDER.index(b.id) if b.id in ORDER else len(ORDER), b.id)


def all_backends() -> list[Backend]:
    _load()
    with _lock:
        return sorted(_backends.values(), key=_rank)


def get(backend_id: str) -> Backend | None:
    _load()
    with _lock:
        return _backends.get(backend_id)


def _settings() -> dict:
    from .. import paths
    return paths.load_settings()


def chosen_id() -> str:
    """The explicitly chosen backend id ("" when none): RB_AGENT, else settings `agent`."""
    env = os.environ.get("RB_AGENT", "").strip()
    if env:
        return env
    return str(_settings().get("agent") or "")


def active() -> Backend:
    """The backend to use now: the chosen one if it is registered, else the first available in ORDER,
    else Claude (whose errors explain how to install it), else whatever is registered. While the settings can't be read, or were lost,
    none: which one you chose is not known, and your text must not go to another."""
    if not os.environ.get("RB_AGENT", "").strip():
        from .. import paths
        try:
            known = paths.read_known(paths.settings_path())
        except paths.Unreadable as e:
            raise AgentError(f"Nothing was sent to an AI: {e}") from e
        if not known and paths.settings_lost():
            raise AgentError(f"Nothing was sent to an AI. {paths.settings_gone()}")
        if known.get(paths.CHOOSE_AGAIN):
            raise AgentError("Nothing was sent to an AI: your settings were damaged or lost, so which AI you chose is not known. "
                             "Choose it again in Settings, AI agent.")
    want = chosen_id()
    b = get(want) if want else None
    if b is not None:
        return b
    backs = all_backends()
    # prefer an agent that is installed and not known to be signed out
    for c in backs:
        d = detection(c)
        if d.available and d.signed_in is not False:
            return c
    for c in backs:
        if detection(c).available:
            return c
    fallback = get("claude") or (backs[0] if backs else None)
    if fallback is None:
        raise AgentError("No AI agent adapters are installed.")
    return fallback


def set_active(backend_id: str, model: str | None = None, url: str | None = None) -> Backend:
    """Save the choice (and, for local servers, the model and server URL) in the settings file.
    A URL is checked by the backend first (local servers accept loopback addresses only)."""
    b = get(backend_id)
    if b is None:
        raise AgentError(f"Unknown AI agent: {backend_id!r}")
    from .. import paths
    updates: dict = {"agent": backend_id, paths.CHOOSE_AGAIN: None}
    if url is not None:
        if not hasattr(b, "check_url"):
            raise AgentError(f"{b.name} doesn't use a server address.")
        urls = dict(_settings().get("agent_urls") or {})
        if url.strip():
            urls[backend_id] = b.check_url(url)
        else:
            urls.pop(backend_id, None)
        updates["agent_urls"] = urls
        _det_cache.pop(backend_id, None)
    if model is not None:
        models = dict(_settings().get("agent_models") or {})
        if model:
            models[backend_id] = str(model)
        else:
            models.pop(backend_id, None)
        updates["agent_models"] = models
    paths.save_settings(updates)
    return b


def model_for(backend_id: str) -> str:
    """The model saved for a backend ("" = the backend's default). Inside budget.small_job() it is the
    provider's small model; inside budget.heavy_job() (artifacts, figures, Manim videos) it is the flagship model."""
    from .. import budget
    return (
        budget.small_model(backend_id)
        or budget.flagship_model(backend_id)
        or str((_settings().get("agent_models") or {}).get(backend_id) or "")
    )


def url_for(backend_id: str) -> str:
    """The server URL saved for a local-server backend ("" = its default)."""
    return str((_settings().get("agent_urls") or {}).get(backend_id) or "")


def setting(key: str, default=None):
    return _settings().get(key, default)


# ---------------------------------------------------------------- detection cache
DETECT_TTL = float(os.environ.get("RB_AGENT_DETECT_TTL", "180"))
_det_cache: dict[str, tuple[float, Detection]] = {}
_det_locks: dict[str, threading.Lock] = {}


def detection(b: Backend, fresh: bool = False) -> Detection:
    """b.detect(), cached for DETECT_TTL seconds (CLIs are probed with `--version`). Never raises."""
    import time
    asked = time.monotonic()
    hit = _det_cache.get(b.id)
    if hit and not fresh and asked - hit[0] < DETECT_TTL:
        return hit[1]
    # one probe of an AI at a time: several requests that arrive together (the page asks as it opens, and so
    # does Settings) wait for the one that is running and take its answer, not start the program once each
    with _lock:
        probing = _det_locks.setdefault(b.id, threading.Lock())
    with probing:
        hit = _det_cache.get(b.id)
        if hit and (hit[0] >= asked or (not fresh and time.monotonic() - hit[0] < DETECT_TTL)):
            return hit[1]
        try:
            det = b.detect()
        except Exception as e:
            det = Detection(False, note=f"Couldn't check: {e}")
        _det_cache[b.id] = (time.monotonic(), det)
        return det


def detect_all() -> None:
    """Check every AI that has no fresh answer, all at the same time: the wait is the slowest one's (a program's
    `--version` takes about a second, a sign-in check that asks the maker's server two or three), not the sum."""
    from concurrent.futures import ThreadPoolExecutor
    todo = all_backends()
    if len(todo) > 1:
        with ThreadPoolExecutor(max_workers=min(len(todo), 10)) as pool:
            list(pool.map(detection, todo))


def take_notice() -> str:
    """What the active agent left out of its last request to fit a small model's window, once ("" for none)."""
    try:
        fn = getattr(active(), "take_notice", None)
        return fn() if fn else ""
    except Exception:  # noqa: BLE001 (a note is never worth a failed answer)
        return ""


def waiting() -> dict:
    """A local model that has sent no words yet: {"state": "loading" or "reading", "passages": n, "seconds": s};
    {} for every other agent and once the answer has begun."""
    try:
        fn = getattr(active(), "waiting", None)
        return fn() if fn else {}
    except Exception:  # noqa: BLE001
        return {}


def forget_detection() -> None:
    _det_cache.clear()


def describe(b: Backend, fresh: bool = False) -> dict:
    det = detection(b, fresh)
    out = {"id": b.id, "name": b.name, "kind": b.kind, "home": b.home, "cost_note": b.cost_note,
           "detection": det.as_dict()}
    steps = getattr(b, "setup", None)
    if callable(steps):  # how to get it working, step by step (Settings shows them under the agent)
        try:
            out["setup"] = [str(x) for x in steps()]
        except Exception:
            pass
    trouble = getattr(b, "trouble", None)
    if callable(trouble):  # what each message means and what to do: [[what you see, what to do], ...]
        try:
            out["trouble"] = [[str(x) for x in row[:2]] for row in trouble()]
        except Exception:
            pass
    if b.kind != "local-server":
        out["model"] = model_for(b.id)
        # suggested models, only where listing them is free (no process start, no network)
        if getattr(b, "lists_models_cheaply", False) and det.available:
            try:
                out["models"] = b.models()
            except Exception:
                out["models"] = []
        else:
            out["models"] = []
    if b.kind == "local-server":
        out["model"] = model_for(b.id)
        try:
            out["models"] = b.models() if det.available else []
        except Exception:
            out["models"] = []
        if hasattr(b, "base_url"):
            try:
                out["url"] = b.base_url()
            except Exception:
                out["url"] = ""
        if det.available and hasattr(b, "context_info"):  # Settings: the window this model gets, and its own limit
            try:
                out["context"] = b.context_info()
            except Exception:
                out["context"] = {}
    return out


def try_out(b: Backend, timeout: float = 90) -> dict:
    """One small question to `b`, for Settings' Test button: {"ok", "answer" | "error", "seconds"}. It goes the way
    every request does (the same lockdown, the privacy check), so what it says is what a real question would meet."""
    t0 = time.monotonic()
    # No sign-in: say so, and ask nothing. A CLI started without one may open the browser's sign-in page by itself
    # and wait (Antigravity 1.5.27 on Windows did, for a minute, before Test said the same words).
    d = detection(b, fresh=True)
    if d.available and d.signed_in is False:
        return {"ok": False, "error": f"{b.name} is installed, but not signed in. {d.note}".strip(), "seconds": 0}
    try:
        text = b.ask("Reply with the single word: ready", system="This is a connection test. Reply with one word.",
                     timeout=timeout).strip()
    except AgentError as e:
        return {"ok": False, "error": str(e), "seconds": round(time.monotonic() - t0, 1)}
    if not text:
        return {"ok": False, "error": f"{b.name} answered with nothing.", "seconds": round(time.monotonic() - t0, 1)}
    return {"ok": True, "answer": text[:200], "seconds": round(time.monotonic() - t0, 1)}


# ---------------------------------------------------------------- calls used by the server
TIMEOUT = float(os.environ.get("RB_AGENT_TIMEOUT", os.environ.get("RB_CLAUDE_TIMEOUT", "240")))


def join_parts(instruction: str, context: str = "") -> str:
    """One prompt from the server's (instruction, context) pair, for backends that take a single prompt:
    the material first, the task last."""
    if not context:
        return instruction
    return f"{context}\n\n---\nTASK: {instruction}"


# A chat answer (the library, region, paper and General chats) runs at the effort the user chose (Library settings,
# AI usage: Answer depth), on agents that take one (Claude Code's --effort). The deep modes (Research, Deep
# research, a novelty check: app/budget.py DEEP_PURPOSES) run at DEEP_EFFORT. Other jobs keep the CLI's default.
ANSWER_PURPOSES = frozenset({"chat", "general"})


def answer_kw(b, purpose: str, effort: str | None = None) -> dict:
    """`effort`: this answer's own level (an interactive page is written with less thinking first: app/budget.py
    make_effort) instead of the chat's. It changes the effort only, never what the agent may do."""
    from .. import budget
    if not getattr(b, "takes_effort", False):
        return {}
    try:
        if purpose in budget.DEEP_PURPOSES:
            return {"effort": effort or budget.DEEP_EFFORT}
        if purpose in ANSWER_PURPOSES:
            return {"effort": effort or budget.answer_effort()}
        # every other job the AI does for the app (suggesting ideas, Find papers, a summary, sorting into regions,
        # fixing or polishing a figure): "medium", never the CLI's own default, which differs by agent and by
        # what the user set outside the app. The owner, 2026-12-15: "even the ai extension stuff should be medium
        # effort".
        return {"effort": effort or budget.MAKE_EFFORT}
    except Exception:  # noqa: BLE001 (a setting is never worth a failed answer)
        return {}


def ask_parts(instruction: str, context: str = "", system: str = "", backend: Backend | None = None,
              purpose: str = "ask", sources=None, typed: int = 0) -> str:
    from .. import budget
    b = backend or active()
    with (budget.small_job() if purpose in budget.SMALL_JOBS else contextlib.nullcontext()):
        instruction, context = guard_send(b, purpose, instruction, context, sources=sources,
                                          approve=lambda c: [join_parts(*c)], typed=typed)
        if hasattr(b, "ask_parts"):
            return b.ask_parts(instruction, context, system, **answer_kw(b, purpose))
        return b.ask(join_parts(instruction, context), system=system, timeout=TIMEOUT).strip()


def stream_images(instruction: str, context: str, images: list[tuple[str, str]], system: str = "",
                  backend: Backend | None = None, heartbeat: float | None = None, purpose: str = "ask", sources=None,
                  typed: int = 0):
    """Yield an answer about `images` ([(media type, base64)]) and the text, as it arrives. The text goes through
    the privacy check and the send log first (images aren't fingerprinted: they're yours, attached now). A backend
    with stream_images() streams; one that only has ask_images() answers in one piece; one that can't read images
    raises AgentError."""
    b = backend or active()
    if not getattr(b, "reads_images", False):
        raise AgentError(f"Your AI agent ({b.name}) can't read images; switch to Claude, or a local vision model.")
    instruction, context = guard_send(b, purpose, instruction, context, sources=sources,
                                      approve=lambda c: [join_parts(*c)], typed=typed, pictures=len(images))
    prompt = join_parts(instruction, context)
    if hasattr(b, "stream_images"):
        yield from b.stream_images(prompt, images, system=system, heartbeat=heartbeat, **answer_kw(b, purpose))
        return
    yield b.ask_images(prompt, images, system=system, timeout=TIMEOUT)


def stream_parts(instruction: str, context: str = "", system: str = "", backend: Backend | None = None,
                 heartbeat: float | None = None, purpose: str = "ask", sources=None, typed: int = 0,
                 effort: str | None = None):
    """Yield answer text as it arrives; with `heartbeat`, "" whenever nothing arrived for that long.
    The privacy check runs when this is first iterated, before anything is sent. `effort`: see answer_kw."""
    b = backend or active()
    instruction, context = guard_send(b, purpose, instruction, context, sources=sources,
                                      approve=lambda c: [join_parts(*c)], typed=typed)
    if hasattr(b, "stream_parts"):
        yield from b.stream_parts(instruction, context, system, heartbeat=heartbeat, **answer_kw(b, purpose, effort))
        return
    # (an agent that takes an effort level gets it here too: every command-line agent with such a flag, not only
    # Claude, which has its own stream_parts above)
    gen = b.ask_stream(join_parts(instruction, context), system=system, timeout=TIMEOUT, **answer_kw(b, purpose, effort))
    yield from with_heartbeat(gen, heartbeat)


def with_heartbeat(gen, heartbeat: float | None):
    """Run generator `gen` in a worker thread and re-yield its items, yielding "" every `heartbeat`
    seconds of silence. Closing this generator asks the worker to close `gen` (which kills the CLI)
    at its next item."""
    if not heartbeat:
        yield from gen
        return
    import queue as _queue
    from .. import budget, cancel
    q: _queue.Queue = _queue.Queue()
    stop = threading.Event()
    END = object()
    st = cancel.current()  # the answer this is for: the worker's processes belong to it (app/cancel.py)
    is_heavy = budget._heavy.get()

    def work():
        with cancel.bound(st), (budget.heavy_job() if is_heavy else contextlib.nullcontext()):
            try:
                for item in gen:
                    if stop.is_set():
                        break
                    q.put(("item", item))
            except BaseException as e:  # handed to the consumer
                q.put(("err", e))
            finally:
                try:
                    gen.close()
                except Exception:
                    pass
                q.put(("end", END))

    def stopped():  # Stop: the consumer ends now, not at the next heartbeat; the worker at its next item
        stop.set()
        q.put(("end", END))
    unhook = cancel.on_cancel(stopped)
    threading.Thread(target=work, daemon=True).start()
    try:
        while True:
            try:
                kind, val = q.get(timeout=heartbeat)
            except _queue.Empty:
                yield ""
                continue
            if kind == "item":
                yield val
            elif kind == "err":
                raise val
            else:
                return
    finally:
        stop.set()
        unhook()
