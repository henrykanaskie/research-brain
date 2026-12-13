#!/usr/bin/env python3
"""A stand-in for the `claude` CLI (RB_CLAUDE_BIN), for tests that need a real agent process: one that can be
killed, interrupted and seen to stop. No AI, no network.

It speaks the stream-json the app reads (app/claude_cli.py, app/chat_session.py):
  * `claude -p <instruction> --output-format stream-json ...` with the context on stdin: one answer, then exit;
  * `--input-format stream-json`: one user message per stdin line, answered in turn (a live chat session, or a
    question with images), until stdin closes; {"type": "control_request", "request": {"subtype": "interrupt"}}
    stops the answer being written, answers a control_response and ends the turn with its `result` (the process
    stays, as Claude Code's does);
  * `--mcp-config` (Research): the init event reports the --allowedTools it was given and a connected "rb" server.

What it writes is chosen by the prompt: FAKE-ANSWER:<base64 of UTF-8 Markdown> (the last one) is answered word by
word; FAKE-SLOW makes it a long answer written slowly (FAKECLI_DELAY seconds a word, default 0.1); else a short
stock answer. With FAKECLI_LOG set, each event is a JSON line in that file: {"pid", "event": "start" | "turn" |
"interrupt" | "done" | "exit", ...}, so a test can see which process answered and whether it was stopped.
Started in a folder whose brief.md holds FAKE-STUDIO:<file> (Agent Video Studio), it also notes there what it was
started with and writes ./output.mp4 (see studio()).
With FAKECLI_PROMPTS set, the whole of each turn's prompt is appended to that file as a JSON line {"prompt"}.
"""
from __future__ import annotations

import base64
import json
import os
import queue
import re
import sys
import threading
import time

PID = os.getpid()


def log(event: str, **kw) -> None:
    path = os.environ.get("FAKECLI_LOG")
    if not path:
        return
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps({"pid": PID, "event": event, "t": time.time(), **kw}) + "\n")


def out(ev: dict) -> None:
    sys.stdout.write(json.dumps(ev) + "\n")
    sys.stdout.flush()


def arg_list(name: str) -> list[str]:
    a = sys.argv[1:]
    if name not in a:
        return []
    vals = []
    for x in a[a.index(name) + 1:]:
        if x.startswith("--"):
            break
        vals.append(x)
    return vals


def answer_for(prompt: str) -> tuple[list[str], float]:
    prompt = prompt or ""
    picks = re.findall(r"FAKE-ANSWER:([A-Za-z0-9+/=_-]+)", prompt)
    if prompt.rfind("FAKE-SLOW") > prompt.rfind("FAKE-ANSWER:"):  # the question asked last wins over the history
        picks = []
    slow = False
    if picks:
        text = base64.urlsafe_b64decode(picks[-1] + "=" * (-len(picks[-1]) % 4)).decode("utf-8")
    elif "FAKE-SLOW" in prompt:
        text, slow = " ".join(f"word{i}" for i in range(400)), True
    else:
        text = "Fake CLI answer."
    words = re.findall(r"\S+\s*|\s+", text)
    return words, float(os.environ.get("FAKECLI_DELAY", "0.1")) if slow else 0.005


def init_event() -> dict:
    if "--mcp-config" in sys.argv:
        tools = arg_list("--allowedTools")
        return {"type": "system", "subtype": "init", "tools": tools,
                "mcp_servers": [{"name": "rb", "status": "connected"}]}
    tools = [t for t in ",".join(arg_list("--tools")).split(",") if t]
    return {"type": "system", "subtype": "init", "tools": tools, "mcp_servers": []}


def turn(prompt: str, stop: threading.Event | None = None) -> bool:
    """Write one answer as stream events. False when it was interrupted."""
    words, delay = answer_for(prompt)
    log("turn", prompt=prompt[-300:], read=("WHAT YOU ASKED TO READ" in prompt), size=len(prompt))
    if os.environ.get("FAKECLI_PROMPTS"):  # the whole of what it was sent, one JSON line a turn (a test of what goes out)
        with open(os.environ["FAKECLI_PROMPTS"], "a", encoding="utf-8") as f:
            f.write(json.dumps({"prompt": prompt}) + "\n")
    out(init_event())
    out({"type": "stream_event", "event": {"type": "message_start"}})
    said = ""
    for w in words:
        if stop is not None and stop.is_set():
            log("interrupt", said=len(said))
            out({"type": "result", "subtype": "error_during_execution", "is_error": True, "result": ""})
            return False
        time.sleep(delay)
        said += w
        out({"type": "stream_event", "event": {"type": "content_block_delta", "delta": {"type": "text_delta", "text": w}}})
    out({"type": "assistant", "message": {"model": "fake", "content": [{"type": "text", "text": said}]}})
    out({"type": "result", "subtype": "success", "is_error": False, "result": said,
         "usage": {"input_tokens": len(prompt) // 4, "output_tokens": len(said) // 4}})
    log("done", said=len(said))
    return True


def text_of(msg: dict) -> str:
    content = (msg.get("message") or {}).get("content")
    if isinstance(content, str):
        return content
    return "\n".join(c.get("text", "") for c in content or [] if isinstance(c, dict) and c.get("type") == "text")


def stream_input() -> None:
    """--input-format stream-json: answer each user message; an interrupt stops the one being written."""
    inbox: queue.Queue = queue.Queue()
    stop = threading.Event()

    def read():
        for line in sys.stdin:
            try:
                ev = json.loads(line)
            except ValueError:
                continue
            if ev.get("type") == "control_request" and (ev.get("request") or {}).get("subtype") == "interrupt":
                log("interrupt-asked")
                if os.environ.get("FAKECLI_DEAF") == "1":  # an agent that doesn't stop when asked
                    continue
                stop.set()
                out({"type": "control_response", "response": {"subtype": "success", "request_id": ev.get("request_id")}})
                continue
            inbox.put(ev)
        inbox.put(None)

    threading.Thread(target=read, daemon=True).start()
    while True:
        ev = inbox.get()
        if ev is None:
            return
        if ev.get("type") != "user":
            continue
        stop.clear()
        turn(text_of(ev), stop)


def studio() -> None:
    """Agent Video Studio (app/agent_video.py) starts the CLI in a scratch folder that holds brief.md. A brief with
    FAKE-STUDIO:<file> makes this stand-in write what it was started with (argv, environment, folder, the files
    beside it) to that file as JSON, and a small ./output.mp4 as the video."""
    try:
        with open("brief.md", encoding="utf-8") as f:
            brief = f.read()
    except OSError:
        return
    m = re.search(r"FAKE-STUDIO:(\S+)", brief)
    if not m:
        return
    with open(m.group(1), "w", encoding="utf-8") as f:
        json.dump({"argv": sys.argv, "env": dict(os.environ), "cwd": os.getcwd(), "files": sorted(os.listdir("."))}, f)
    with open("output.mp4", "wb") as f:
        f.write(b"\x00\x00\x00\x18ftypmp42" + b"A" * 4096)


def main() -> None:
    if "--version" in sys.argv:
        print("9.9.9 (Claude Code, fake)")
        return
    studio()
    log("start", live=("--input-format" in sys.argv), agent=("--mcp-config" in sys.argv))
    try:
        if "--input-format" in sys.argv:
            stream_input()
        else:
            a = sys.argv[1:]
            instruction = a[a.index("-p") + 1] if "-p" in a and a.index("-p") + 1 < len(a) else ""
            context = sys.stdin.read()
            turn(context + "\n\n" + instruction)
    finally:
        log("exit")


if __name__ == "__main__":
    main()
