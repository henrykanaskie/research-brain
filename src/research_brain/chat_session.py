"""Live chat sessions: one Claude Code conversation kept open per chat thread, so a follow-up sends only the
new question (and any library material the conversation hasn't had yet) instead of everything again.

Why: every chat turn used to start a fresh `claude -p` and resend the instruction, the retrieved passages, note
overviews, map connections, memory and the whole earlier conversation (a follow-up sent more than the first
question: ~9k characters on turn 1, ~34k after eight exchanges). Claude's own apps keep the conversation, so
a follow-up costs only itself (and the API's prompt cache covers the rest).

How:
  * One process per thread (ChatIn.thread: "library", "paper:<id>", ...):
        claude -p --input-format stream-json --output-format stream-json --verbose --include-partial-messages
    with the same lockdown as every other call (no tools, MCP denied, --strict-mcp-config, no settings, no saved
    session, dontAsk, our system prompt, the private empty working folder) and the same init-event tool guard.
    Each turn is one user message on stdin; its answer is read until that turn's `result` event.
  * plan() decides what a turn sends. The first turn of a session sends the whole context (as before). A
    follow-up sends only what the conversation hasn't seen: passages and notes are remembered by a hash of
    their text, so a follow-up that retrieves the same material sends none of it again; a follow-up that's
    about the conversation ("explain that more simply", "why?") sends no new library material at all.
  * A session belongs to one conversation: it starts again when the questions the page sends as history aren't
    the ones it was asked (New chat, an earlier chat reopened, a question retried), when the model or system
    prompt changes, after IDLE_SECONDS unused, and when a turn fails or its reader goes away (the process is
    killed). At most MAX_LIVE sessions are kept (the least recently used goes).
  * Stop (the chat's Stop button, Esc; app/cancel.py) interrupts the turn instead: Claude is sent the stream-json
    control request {"subtype": "interrupt"}, which ends the turn (its `result` comes at once) and keeps the
    conversation, so the next question goes to the same session. If the turn hasn't ended INTERRUPT_GRACE seconds
    later the process is killed after all. Other agents' sessions keep the stopped answer, marked as stopped.
  * A follow-up round for the same question (the text the AI asked to read: [[read: ...]], app/libctx.py) is a
    turn of the session but not a question of the conversation: commit(..., asked=False).
  * Anything that goes wrong before the answer starts falls back to the stateless call with the full context,
    so a CLI without multi-turn stream-json input still answers, just more slowly.
Privacy is unchanged: the server runs every message through agents.guard_send (scrub, private-text check, the
send log) before it is written to the session, and counts the answer once (privacy.log_reply).

RB_FAKE_CLAUDE=1 gives FakeSession: it records each message it was sent (FakeSession.sent) and answers with a
fake streamed reply, so tests can check what a follow-up sent. RB_LIVE_CHAT=0 turns live sessions off.
"""
from __future__ import annotations

import hashlib
import json
import os
import queue
import re
import subprocess
import threading
import time

from . import cancel, chats, claude_cli

# Claude Code writes the conversation to the API's prompt cache for an hour (usage: ephemeral_1h): a session kept
# that long answers a question after a break from the cache; closed sooner, the next question rebuilt it uncached
IDLE_SECONDS = float(os.environ.get("RB_LIVE_CHAT_IDLE", "3300"))
MAX_LIVE = int(os.environ.get("RB_LIVE_CHAT_MAX", "3"))
SEP = "\n\n---\n"
# parts sent whenever they change, even on a conversational follow-up: where the reader is and what they mean
ALWAYS = ("THE STUDENT SELECTED", "THE PAGE THEY ARE READING", "The student is reading", "WHAT YOU REMEMBER",
          "ATTACHED", "FOCUS PAPER", "THE STUDENT'S LIBRARY", "WHAT YOU ASKED TO READ")
ITEM = "\n\n### "
INTERRUPT_GRACE = float(os.environ.get("RB_LIVE_CHAT_INTERRUPT_GRACE", "3"))
STOPPED_NOTE = "\n\n[The student stopped this answer here.]"


class SessionError(claude_cli.ClaudeError):
    """The live session couldn't answer; raised before any of the answer was given, so the caller can fall
    back to a stateless call."""


def enabled() -> bool:
    return os.environ.get("RB_LIVE_CHAT", "1") != "0"


def _h(text: str) -> str:
    return hashlib.sha1(text.strip().encode("utf-8", "replace")).hexdigest()


# ---------------------------------------------------------------- what a turn sends
_CONVERSATIONAL = re.compile(
    r"^\s*(and |but |so |ok(ay)?,? |thanks?,? )?(why|how so|really|what do you mean|can you|could you|please|"
    r"explain|elaborate|expand|clarify|simplif|summari[sz]e|rephrase|shorter|longer|more|again|go on|continue|"
    r"give (me )?(an )?example|in other words|what about (that|this|it)|is that|are those|does that|"
    r"tell me more|say that|walk me through (that|this|it))\b", re.I)
_REFERS = re.compile(r"\b(that|this|it|those|these|them|above|previous|you said|your answer|the last)\b", re.I)


def conversational(q: str) -> bool:
    """A follow-up about the conversation itself, not a new question for the library: short, and either
    starting like "explain that…", "why?", "give an example", or pointing back at what was said."""
    words = q.split()
    if not words or len(words) > 14:
        return False
    return bool(_CONVERSATIONAL.match(q)) or (len(words) <= 8 and bool(_REFERS.search(q)))


def split_context(context: str) -> list[dict]:
    """The context the server built, as its parts: {"head": text before the first item, "items": [...]} for a
    list of headed blocks (passages, notes: "### [[id]] ..."), {"text": ...} for a part sent whole. The
    earlier conversation and the question are marked (kind "history" / "question")."""
    out = []
    for part in context.split(SEP):
        if not part.strip():
            continue
        if part.startswith("EARLIER CONVERSATION:"):
            out.append({"kind": "history", "text": part})
        elif part.startswith("QUESTION:"):
            out.append({"kind": "question", "text": part})
        elif ITEM in part or part.startswith("### "):
            first = part.find("### ") if part.startswith("### ") else part.find(ITEM) + 2
            head, rest = part[:first].rstrip("\n"), part[first:]
            items = ["### " + x if not x.startswith("### ") else x for x in rest.split(ITEM)]
            out.append({"kind": "items", "head": head, "items": [i.strip("\n") for i in items if i.strip()]})
        else:
            out.append({"kind": "whole", "text": part})
    return out


def plan(sess, instruction: str, context: str, question: str) -> tuple[str, bool]:
    """(the message to write to the session, whether it carries library material). Doesn't mark anything as
    sent: commit(sess, message) does, once the message has passed the privacy check."""
    parts = split_context(context)
    if not sess.turns:  # a new conversation: everything, as a stateless call would send it
        msg = claude_cli_join(instruction, context)
        sess.pending = {"instruction": _h(instruction), "keys": _keys(parts)}
        return msg, True
    chat = conversational(question)
    new_parts, keys = [], set()
    for p in parts:
        if p["kind"] in ("history", "question"):
            continue  # the session has the conversation; the question goes last
        if p["kind"] == "whole":
            k = _h(p["text"])
            if chat and not p["text"].startswith(ALWAYS):
                continue  # map connections, idea cards: library material a conversational follow-up doesn't need
            if k not in sess.sent:
                new_parts.append(p["text"])
                keys.add(k)
            continue
        fresh = [i for i in p["items"] if _h(i) not in sess.sent]
        if chat and len(fresh) <= len(p["items"]) // 2:
            continue  # "explain that more simply": the material it already has is what it needs
        if fresh:
            new_parts.append(p["head"] + "\n\n" + "\n\n".join(fresh) if p["head"] else "\n\n".join(fresh))
            keys |= {_h(i) for i in fresh}
    lines = []
    if new_parts:
        lines.append("MORE FROM THE STUDENT'S LIBRARY FOR THIS QUESTION (in addition to what you were given "
                     "earlier):" + SEP + SEP.join(new_parts))
    q = next((p["text"] for p in parts if p["kind"] == "question"), f"QUESTION: {question}")
    lines.append(q)
    if _h(instruction) != sess.instruction:  # the task itself changed (voice mode, a request to sort regions)
        lines.append("TASK: " + instruction)
    sess.pending = {"instruction": _h(instruction), "keys": keys}
    return SEP.join(lines), bool(new_parts)


def claude_cli_join(instruction: str, context: str) -> str:
    """The first message: the material first, the task last (as agents.join_parts)."""
    return f"{context}\n\n---\nTASK: {instruction}" if context else instruction


def _keys(parts: list[dict]) -> set:
    ks = set()
    for p in parts:
        if p["kind"] == "whole":
            ks.add(_h(p["text"]))
        elif p["kind"] == "items":
            ks |= {_h(i) for i in p["items"]}
    return ks


def commit(sess, question: str, asked: bool = True) -> None:
    """The planned message went out: remember its material, its task and the question (not for a follow-up
    round of the same question, asked=False: the conversation's questions are what the page sends as history)."""
    pend = sess.pending or {}
    sess.sent |= pend.get("keys", set())
    if pend.get("instruction"):
        sess.instruction = pend["instruction"]
    if asked:
        sess.asked.append(question.strip())
    sess.turns += 1
    sess.pending = None


# ---------------------------------------------------------------- sessions
def _effort_now() -> str | None:
    try:
        from . import budget
        return budget.answer_effort()
    except Exception:  # noqa: BLE001 (a setting is never worth a failed answer)
        return None


class _Base(chats.Told):
    counts_reply = True  # the server counts the answer (privacy.log_reply); GenericSession's backend wrapper does
    effort = None  # the answer depth's effort the session was started at (LiveSession), None for one that has none

    def __init__(self, key: str, agent_id: str, model: str, system: str):
        super().__init__()
        self.key, self.agent_id, self.model, self.system, self.system_h = key, agent_id, model, system, _h(system)
        self.size = 0  # characters of conversation the agent is holding (what a turn costs it to read)
        self.tokens_held = 0  # the same in tokens, when the agent reports it (Claude's result event)
        self.context_window = 0  # the model's context window in tokens, when reported
        self.last_usage: dict = {}
        self.sent: set = set()
        self.asked: list[str] = []
        self.turns = 0
        self.instruction = ""
        self.pending = None
        self.used = time.monotonic()
        self.lock = threading.Lock()
        self.dead = False

    def matches(self, agent_id: str, model: str, system: str, history_questions: list[str]) -> bool:
        if self.dead or self.agent_id != agent_id or self.model != model or self.system_h != _h(system):
            return False
        if self.effort is not None and self.effort != _effort_now():  # Answer depth changed: start again at the new one
            return False
        return [q.strip() for q in history_questions] == self.asked

    def close(self) -> None:
        self.dead = True


class FakeSession(_Base):
    """RB_FAKE_CLAUDE: answers from what it was sent; records every message (FakeSession.sent_messages)."""
    log: list = []  # (thread key, message) for every turn of every fake session: tests read it
    interrupted: list = []  # thread keys of turns stopped (Stop): the session is kept, as a real one is

    def __init__(self, key, agent_id, model, system):
        super().__init__(key, agent_id, model, system)
        self.messages: list[str] = []
        self.fail_next = os.environ.get("RB_FAKE_LIVE_FAIL") == "1"

    def turn(self, message: str, guard=lambda t: t, heartbeat: float | None = None):
        if self.dead or self.fail_next:
            self.dead = True
            raise SessionError("the live session isn't running")
        message = guard(message)
        self.messages.append(message)
        FakeSession.log.append((self.key, message))
        # the same answer as the usual fake (a test's FAKE-ANSWER, else the stock one with its math), its first
        # line saying which turn of the live session it was
        text = claude_cli._fake(f"live session, turn {len(self.messages)}, message {len(message)} characters", message)
        step = max(1, len(text) // 4)
        delay = float(os.environ.get("RB_FAKE_STREAM_DELAY", "0.02"))
        for i in range(0, len(text), step):
            if delay:
                time.sleep(delay)
            if cancel.cancelled():  # Stop: the turn ends, the session stays
                FakeSession.interrupted.append(self.key)
                return
            yield text[i:i + step]
        self.size += len(message) + len(text)


class LiveSession(_Base):
    """One long-running `claude -p --input-format stream-json` conversation."""

    def __init__(self, key, agent_id, model, system):
        super().__init__(key, agent_id, model, system)
        path = claude_cli.find_claude()
        if not path:
            raise SessionError(claude_cli.status()["detail"])
        cmd = [path, "-p", "--input-format", "stream-json", "--output-format", "stream-json", "--verbose",
               "--include-partial-messages", "--tools", "", "--disallowedTools", "mcp__*", *claude_cli.DYNAMIC_DENY,
               "--strict-mcp-config", *claude_cli.NO_DYNAMIC, "--permission-mode", "dontAsk",
               "--no-session-persistence", "--disable-slash-commands", "--setting-sources", ""]
        cli_model = model_of(model)
        if cli_model:
            cmd += ["--model", cli_model]
        self.effort = _effort_now()  # a chat: the answer depth the user chose (app/budget.py), as a stateless answer gets it
        cmd += claude_cli.effort_flags(self.effort)
        if system:
            cmd += ["--system-prompt", system]
        from . import procs
        try:
            self.proc = subprocess.Popen(procs.resolve(cmd), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                         stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="replace",
                                         cwd=claude_cli._workdir, env=claude_cli._env(), bufsize=1,
                                         **procs.popen_kwargs())
        except (procs.UnsafeCommand, OSError) as e:
            raise SessionError(f"Couldn't start claude: {e}")
        self.proc._rb_group = True
        self.lines: queue.Queue = queue.Queue()
        self.err: list[str] = []
        self.init_ok = False
        self._write = threading.Lock()  # a turn's message and an interrupt (another thread) never interleave
        self.interrupted = False  # this turn was stopped: read on to its `result`, keep the session
        self.interrupts = 0
        self._turn_over = threading.Event()
        threading.Thread(target=self._pump, daemon=True).start()
        threading.Thread(target=self._drain, daemon=True).start()

    def _pump(self):
        try:
            for line in self.proc.stdout:
                self.lines.put(line)
        except (OSError, ValueError):
            pass
        finally:
            self.lines.put(None)

    def _drain(self):
        try:
            for line in self.proc.stderr:
                self.err.append(line)
                del self.err[:-50]
        except (OSError, ValueError):
            pass

    def turn(self, message: str, guard=lambda t: t, heartbeat: float | None = None):
        """Write one user message (after guard(message): the privacy check and the send log); yield the answer's text ("" every `heartbeat` s of silence) until the turn's
        `result`. Raises SessionError when it fails before any text (the caller falls back), ClaudeError after.
        Closing the generator mid-answer (the reader went away, the user stopped it) kills the session."""
        if self.dead or self.proc.poll() is not None:
            self.dead = True
            raise SessionError("the live session isn't running")
        message = guard(message)
        line = json.dumps({"type": "user", "message": {"role": "user", "content": [{"type": "text", "text": message}]}})
        try:
            with self._write:  # (with the turn's marks: an interrupt meant for the turn before can't land in this one)
                self.interrupted = False
                over = self._turn_over = threading.Event()
                self.proc.stdin.write(line + "\n")
                self.proc.stdin.flush()
        except (BrokenPipeError, OSError, ValueError):
            self.close()
            raise SessionError("the live session stopped")
        # Stop (app/cancel.py): interrupt, don't kill. The stop is this turn's: cancel.stop runs its hooks after
        # it has marked the answer stopped, and one that runs late (the turn over, the next question being
        # answered) used to interrupt that next answer
        unhook = cancel.on_cancel(lambda: self.interrupt(over))
        state: dict = {"init": True} if self.init_ok else {}
        got = False
        # stopped only after a silence of claude_cli.TIMEOUT, or past MAX_TIME in all (a long page takes minutes)
        started = time.monotonic()
        deadline = started + claude_cli.TIMEOUT
        finished = False
        try:
            with claude_cli._sema:
                while True:
                    left = min(deadline, started + claude_cli.MAX_TIME) - time.monotonic()
                    if left <= 0:
                        raise claude_cli.ClaudeError(f"Claude took longer than {claude_cli.TIMEOUT}s without answering "
                                                     f"(or past {claude_cli.MAX_TIME}s in all). Try again.")
                    try:
                        raw = self.lines.get(timeout=min(left, heartbeat) if heartbeat else left)
                    except queue.Empty:
                        if heartbeat:
                            yield ""
                        continue
                    deadline = time.monotonic() + claude_cli.TIMEOUT  # it's still talking: the silence clock starts again
                    if raw is None:  # the process ended
                        self.dead = True
                        if self.interrupted:
                            return
                        if got:
                            raise claude_cli.ClaudeError("Claude stopped in the middle of the answer.")
                        raise SessionError("the live session ended: " + "".join(self.err)[-300:].strip())
                    try:
                        ev = json.loads(raw)
                    except ValueError:
                        continue
                    if isinstance(ev, dict) and ev.get("type") == "system" and ev.get("subtype") == "init":
                        claude_cli.check_init(ev, frozenset())  # ToolGuardError: no tools, ever
                        self.init_ok = True
                    piece = claude_cli.parse_stream_line(raw, state)
                    if state.get("no_init") and not self.init_ok:
                        raise claude_cli.ToolGuardError(
                            "Stopped Claude: it produced output before reporting its tools, so research_brain "
                            "couldn't check them. Update Claude Code and try again.")
                    if isinstance(ev, dict) and ev.get("type") == "result" and self.interrupted:
                        finished = True  # the stopped turn is over (an interrupted turn's result may say error)
                        self.size += len(message) + len(state.get("emitted", ""))
                        self._note_usage(ev)
                        return
                    if self.interrupted:
                        continue  # stopped: the rest of the turn is read, not passed on
                    if piece:
                        got = True
                        yield piece
                    elif heartbeat and state.pop("phase", None) == "thinking":
                        yield claude_cli.Phase("thinking")  # it began to think: the chat says so
                    if isinstance(ev, dict) and ev.get("type") == "result":
                        if state.get("error"):
                            if not got:
                                raise SessionError(state["error"])
                            raise claude_cli._error(state["error"])
                        if not got and not state.get("emitted"):
                            raise SessionError("the answer was empty")
                        finished = True
                        self.size += len(message) + len(state.get("emitted", ""))
                        self._note_usage(ev)
                        return
        finally:
            unhook()
            if not finished and not self.interrupted and not self.dead and cancel.cancelled():
                # Stopped, and closed by the stop before its hook (self.interrupt) ran: cancel.stop sets the answer
                # stopped first and runs its hooks after, and the answer's thread can see it and close this turn in
                # between. Interrupt here, as the hook would have: the session is kept, not killed.
                self.interrupt(over)
            if not finished and self.interrupted and not self.dead:
                finished = self._finish_interrupted()  # closed mid-answer after Stop: read on to the turn's end
            over.set()
            self.used = time.monotonic()
            if not finished:
                self.close()

    def interrupt(self, turn: threading.Event | None = None) -> None:
        """Stop the turn being answered and keep the conversation: the CLI's stream-json control request (what the
        Agent SDK's interrupt() sends). Killed after all if the turn hasn't ended INTERRUPT_GRACE seconds later.
        `turn` (a turn's own mark, set when it is over) makes it that turn's stop: nothing is sent once that turn
        has ended or another has begun."""
        try:
            with self._write:
                if self.dead or self.proc.poll() is not None or self.interrupted:
                    return  # (already interrupted: this turn's stop came twice, from its hook and from the closed turn)
                over = self._turn_over
                if turn is not None and (turn is not over or turn.is_set()):
                    return  # a stop of an earlier turn, come late: the answer being written now is not its
                self.interrupts += 1
                self.interrupted = True
                req = json.dumps({"type": "control_request", "request_id": f"rb-stop-{os.getpid()}-{self.interrupts}",
                                  "request": {"subtype": "interrupt"}})
                self.proc.stdin.write(req + "\n")
                self.proc.stdin.flush()
        except (BrokenPipeError, OSError, ValueError):
            self.close()
            return

        def watchdog():
            if not over.wait(INTERRUPT_GRACE):
                print("[research_brain] the live session didn't stop when asked: closed", flush=True)
                self.close()
        threading.Thread(target=watchdog, daemon=True, name="rb-chat-interrupt").start()

    def _finish_interrupted(self) -> bool:
        """After an interrupt, the events left of the turn, up to its `result` (so the next turn starts clean)."""
        deadline = time.monotonic() + INTERRUPT_GRACE
        while True:
            left = deadline - time.monotonic()
            if left <= 0:
                return False
            try:
                raw = self.lines.get(timeout=left)
            except queue.Empty:
                return False
            if raw is None:
                self.dead = True
                return False
            try:
                ev = json.loads(raw)
            except ValueError:
                continue
            if isinstance(ev, dict) and ev.get("type") == "result":
                self._note_usage(ev)
                return True

    def _note_usage(self, ev: dict) -> None:
        """What the turn's `result` says the conversation costs: tokens the model read (the whole conversation:
        new input, cache written, cache read) and its context window. tokens_held is what compaction measures
        against (app/compaction.py); cache_read shows the earlier conversation came from the prompt cache."""
        u = ev.get("usage") if isinstance(ev.get("usage"), dict) else {}
        try:
            read = int(u.get("cache_read_input_tokens") or 0)
            wrote = int(u.get("cache_creation_input_tokens") or 0)
            new = int(u.get("input_tokens") or 0)
            out = int(u.get("output_tokens") or 0)
        except (TypeError, ValueError):
            return
        self.last_usage = {"cache_read": read, "cache_write": wrote, "input": new, "output": out}
        self.tokens_held = read + wrote + new + out
        for mu in (ev.get("modelUsage") or {}).values():
            if isinstance(mu, dict) and isinstance(mu.get("contextWindow"), int) and mu["contextWindow"] > 0:
                self.context_window = mu["contextWindow"]

    def close(self) -> None:
        self.dead = True
        p = getattr(self, "proc", None)
        if p is not None and p.poll() is None:
            try:
                p.stdin.close()
            except (OSError, ValueError):
                pass
            claude_cli._kill(p)
            try:
                p.wait(timeout=3)  # reaped: no zombie left behind
            except (subprocess.TimeoutExpired, OSError):
                pass


class GenericSession(_Base):
    """Every other agent (Codex, Gemini, Copilot, OpenCode, Qwen, Cursor; Ollama, LM Studio and other local
    servers): a single-prompt call each turn, but of a conversation kept here with a stable beginning. Each turn
    is the same text as before plus the new exchange: earlier turns keep exactly the library material that went
    with them (nothing is retrieved again or reordered) and a follow-up adds only its question and any material
    the conversation hasn't had. Local servers reuse their prompt cache for the unchanged beginning; the hosted
    CLIs are sent a prompt that grows by the follow-up only, instead of the full library context again.
    The backend's own wrappers check and log the send and count the answer (app/agents/__init__.py)."""
    counts_reply = False
    HEAD = ("A conversation with the student about their research library. Each STUDENT turn includes the "
            "library material that came with it; it stays valid for the rest of the conversation. Answer the "
            "last STUDENT turn.\n\n")

    def __init__(self, key, agent_id, model, system, backend):
        super().__init__(key, agent_id, model, system)
        self.backend = backend
        self.transcript: list[tuple[str, str]] = []

    def compose(self, message: str) -> str:
        done = "".join(f"=== STUDENT ===\n{u}\n\n=== YOU ===\n{a}\n\n" for u, a in self.transcript)
        return self.HEAD + done + f"=== STUDENT ===\n{message}\n\n=== YOU ===\n"

    def turn(self, message: str, guard=lambda t: t, heartbeat: float | None = None):
        from . import agents
        prompt = guard(self.compose(message))  # the whole prompt is what goes: it is what's checked and logged
        parts: list[str] = []
        finished = False
        try:
            gen = self.backend.ask_stream(prompt, system=self.system, timeout=agents.TIMEOUT)
            for piece in agents.with_heartbeat(iter(gen), heartbeat):
                if cancel.cancelled():
                    break
                if piece:
                    parts.append(piece)
                yield piece
            if cancel.cancelled():  # Stop: the conversation keeps what was said, marked as stopped
                finished = self._keep_stopped(message, parts, prompt)
                return
            answer = "".join(parts).strip()
            if not answer:
                raise agents.AgentError(f"{self.backend.name} sent an empty answer")
            self.transcript.append((message, answer))
            self.size = len(prompt) + len(answer)
            finished = True
        finally:
            if not finished and cancel.cancelled():
                finished = self._keep_stopped(message, parts, prompt)
            self.used = time.monotonic()
            if not finished:
                self.close()  # failed mid-turn, or its reader went away: the next question starts a new conversation

    def _keep_stopped(self, message: str, parts: list[str], prompt: str) -> bool:
        said = "".join(parts).strip()
        self.transcript.append((message, (said or "(no answer yet)") + STOPPED_NOTE))
        self.size = len(prompt) + len(said)
        return True


# ---------------------------------------------------------------- the sessions kept
_lock = threading.Lock()
_live: dict[str, _Base] = {}


def held(s) -> int:
    """Tokens of conversation a session holds: as the agent reported it, else estimated from its characters."""
    return int(getattr(s, "tokens_held", 0) or 0) or int(getattr(s, "size", 0) or 0) // 4


def peek(key: str):
    """The thread's session, if one is open (not touched, not checked against the conversation)."""
    with _lock:
        s = _live.get(key)
    return s if s is not None and not s.dead else None


def model_of(model: str) -> str:
    """The model name in a session's model key. The server keys a session by "model@url" (app/server.py
    _live_sse), so a change of either starts a new one; only the model part goes to an agent's command line
    (passing the whole key made the CLI refuse "@" as a model, and every turn fell back to the stateless path)."""
    return str(model or "").split("@", 1)[0].strip()


def session_for(key: str, backend, model: str, system: str, history_questions: list[str],
                limit: int | None = None) -> _Base:
    """The session for this thread, if it is this conversation and still within `limit` tokens (held()); else a
    new one (the old one closed). The server asks you before a conversation reaches the limit
    (app/compaction.py), so a session is only replaced over it when you chose to send anyway. A new session is given the conversation so far by the first turn's context (the
    summary and the recent messages, as a stateless call sends them), so it starts knowing those questions."""
    aid = getattr(backend, "id", "")
    with _lock:
        _reap_locked()
        s = _live.get(key)
        if (s is not None and s.matches(aid, model, system, history_questions) and not s.lock.locked()
                and not s.knows_private(backend) and (limit is None or held(s) <= limit)):
            s.used = time.monotonic()
            return s
        if s is not None:
            why = ("it had ended" if s.dead else "it was still busy with a turn" if s.lock.locked()
                   else "it was told about something that is private now" if s.knows_private(backend)
                   else "it was over its limit" if limit is not None and held(s) > limit
                   else "the conversation or the AI's settings changed")
            print(f"[research_brain] live chat: a new session for this conversation ({why})", flush=True)
            _live.pop(key, None)
            s.close()
        while len(_live) >= MAX_LIVE:
            oldest = min(_live.values(), key=lambda x: x.used)
            _live.pop(oldest.key, None)
            oldest.close()
        if aid == "claude":
            s = (FakeSession if os.environ.get("RB_FAKE_CLAUDE") else LiveSession)(key, aid, model, system)
        else:
            s = GenericSession(key, aid, model, system, backend)
        s.asked = [q.strip() for q in history_questions]
        _live[key] = s
        _start_reaper()
        return s


def drop(key: str) -> None:
    with _lock:
        s = _live.pop(key, None)
    if s is not None:
        s.close()


def close_all() -> None:
    with _lock:
        ss = list(_live.values())
        _live.clear()
    for s in ss:
        s.close()
    _reaper_wake.set()  # nothing left to watch: the reaper ends now (the next session starts another)


def _reap_locked() -> None:
    now = time.monotonic()
    for k, s in list(_live.items()):
        if s.dead or (now - s.used > IDLE_SECONDS and not s.lock.locked()):
            _live.pop(k, None)
            s.close()


def _reaper() -> None:
    """Closes idle sessions, once a minute, for as long as there are any (it used to run for ever, one for each
    time the app's modules were imported)."""
    global _reaper_started
    while True:
        _reaper_wake.wait(60)
        with _lock:
            _reaper_wake.clear()
            _reap_locked()
            if not _live:
                _reaper_started = False
                return


_reaper_started = False
_reaper_wake = threading.Event()


def _start_reaper() -> None:
    """The idle-session reaper, started with the first session rather than when the module is imported: an import
    (tests re-import the app's modules; the server's shutdown once imported this module) must not start a thread."""
    global _reaper_started
    if _reaper_started:
        return
    _reaper_started = True
    _reaper_wake.clear()
    threading.Thread(target=_reaper, daemon=True, name="rb-chat-sessions").start()
