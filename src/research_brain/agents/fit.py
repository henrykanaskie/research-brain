"""Fitting a prompt into a small local model's context window (used by the Ollama adapter).

A local server silently cuts a prompt that is longer than the model's window, from the front: the model then
answers without the instructions or the library material and nothing says so. So the adapter sizes the window
to the request and, when even the largest allowed window is too small, takes material out here first:
library passages (blocks whose heading starts with `[[`), the older ones of a conversation before this turn's,
lowest ranked first, then the oldest exchanges of the conversation, then a plain cut of the oldest text.
The end of the prompt (the question, the task and the output brief) is never cut.
"""
from __future__ import annotations

import re
import threading
import time

CHARS_PER_TOKEN = 3.4   # cautious: English prose is about 4.2 per token on llama and qwen tokenizers, text full of numbers 3.3
KEEP_PASSAGES = 2       # of this turn's passages, the best ranked ones stay as long as anything else can go
_STOP = re.compile(r"^(===|---|[A-Z][A-Z' ,]{3,}(?: \(|:))")
_TURN = "=== STUDENT ===\n"


def tokens(text: str) -> int:
    """A cautious estimate of how many tokens `text` is."""
    return int(len(text or "") / CHARS_PER_TOKEN) + 1


def _blocks(text: str) -> list[tuple[int, int]]:
    """(start, end) of each passage block: a paragraph starting with `[[` or `### [[` and the paragraphs after it, up to the
    next passage, section heading or turn marker."""
    out: list[tuple[int, int]] = []
    pos, open_at = 0, None
    for para in text.split("\n\n"):
        start, end = pos, pos + len(para) + 2
        pos = end
        if para.startswith(("[[", "### [[")):  # the library chat heads each passage "### [[note-id]] p. 3"
            if open_at is not None:
                out.append((open_at, start))
            open_at = start
        elif open_at is not None and _STOP.match(para):
            out.append((open_at, start))
            open_at = None
    if open_at is not None:
        out.append((open_at, len(text)))
    return [(a, min(b, len(text))) for a, b in out]


def fit(prompt: str, max_chars: int) -> tuple[str, dict]:
    """`prompt` made no longer than `max_chars`, and what was done: {"passages": total, "kept": n,
    "turns_dropped": n, "cut": bool}. An unchanged prompt comes back with an empty dict."""
    if len(prompt) <= max_chars:
        return prompt, {}
    info = {"passages": 0, "kept": 0, "turns_dropped": 0, "cut": False}
    info["passages"] = info["kept"] = len(_blocks(prompt))

    def drop_passages(keep_new: int) -> str:
        """Without an earlier turn's passages (oldest first), then this turn's from the lowest rank up, sparing
        its `keep_new` best, until the prompt fits."""
        blocks = _blocks(prompt)
        last_turn = prompt.rfind(_TURN)
        new = [x for x in blocks if x[0] >= last_turn]
        order = [x for x in blocks if x[0] < last_turn] + list(reversed(new[keep_new:]))
        out, size, drop = prompt, len(prompt), []
        for x in order:
            if size <= max_chars:
                break
            drop.append(x)
            size -= x[1] - x[0]
        for x, y in sorted(drop, reverse=True):
            out = out[:x] + out[y:]
        info["kept"] -= len(drop)
        return out

    prompt = drop_passages(KEEP_PASSAGES)
    while len(prompt) > max_chars:  # then the oldest exchanges of the conversation, whole
        first = prompt.find(_TURN)
        second = prompt.find(_TURN, first + 1) if first >= 0 else -1
        if second < 0:
            break
        prompt = prompt[:first] + prompt[second:]
        info["turns_dropped"] += 1
    if len(prompt) > max_chars:  # then the passages spared so far
        prompt = drop_passages(0)
    if len(prompt) > max_chars:  # still too long: keep the opening lines and the end (the question and the brief)
        head = min(600, max_chars // 5)
        mark = "\n\n[... left out: it did not fit this model's window ...]\n\n"
        tail = max(0, max_chars - head - len(mark))
        prompt = prompt[:head] + mark + (prompt[-tail:] if tail else "")
        info["cut"] = True
    return prompt, info


class Notice:
    """For a backend that fits its prompts: what the last one left out, told once."""
    _notice: tuple[float, str] = (0.0, "")
    _notice_lock = threading.Lock()

    def take_notice(self) -> str:
        """What the last request left out to fit, once ("" when nothing, or when it is old)."""
        with self._notice_lock:
            at, text = self._notice
            self._notice = (0.0, "")
        return text if text and time.monotonic() - at < 900 else ""

    def _note(self, text: str) -> None:
        with self._notice_lock:
            self._notice = (time.monotonic(), text)


def left_out(info: dict, kept: str) -> list[str]:
    """What fit() took out, in words; `kept` is said of the passages that stayed."""
    bits = []
    if info.get("passages") and info.get("kept", 0) < info["passages"]:
        bits.append(f"{info['kept']} of {info['passages']} library passages {kept}")
    if info.get("turns_dropped"):
        n = info["turns_dropped"]
        bits.append(f"the {n} oldest exchange{'s' if n != 1 else ''} of this conversation {'were' if n != 1 else 'was'} left out")
    if info.get("cut"):
        bits.append("the material was cut to fit")
    return bits


def notice(info: dict, window: int) -> str:
    """One line for the user about what was left out ("" when nothing was)."""
    if not info:
        return ""
    k = f"{round(window / 1000)}k tokens" if window >= 1000 else f"{window} tokens"
    bits = left_out(info, f"fit this model's window ({k})")
    if not bits:
        return ""
    text = "; ".join(bits)
    if "window (" not in text:
        text += f" (this model's window is {k})"
    return text[0].upper() + text[1:] + "."
