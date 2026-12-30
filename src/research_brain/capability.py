"""What each AI model can do in research brain, found by a small check, and the briefs chosen from it.

The app sends every AI the same kinds of request, but not every model can follow the same brief: a small model on
this computer does better with a short one and with a JSON page spec, a capable one earns the full brief. Until
now that was decided by one question, "is it a model server on this computer". Here it is decided per model:

  check(backend)   a few short requests with fixed, made-up content (never anything from a library), each scored
                   by plain rules in this file, plus the facts that cost nothing (an Ollama model's own limits).
  record(backend)  what the last finished check found, kept in the app's settings.json under "agent_capabilities",
                   one entry per AI, saved model and saved address.
  tier(backend)    the brief that model gets ("rich" or "lite", app/formats.py), with a part of its own for pages.
  view(backend)    the same in plain words, for Settings and for whatever else wants to know what a model can do
                   (view(b)["can"] is {"brief", "json", "page", "context", "images"}: True, False, or None when it
                   could not be checked).

A check never runs by itself on a question. It runs on the button in Settings (AI agent), and once when an AI or
model without a record is chosen there. Its requests go the way every request goes: the backend's own ask,
ask_parts or ask_images, so the tool lockdown, the privacy check, the send log and the usage gate are the same;
nothing here builds a command line or talks to a model itself.

Fail soft: with no finished check the brief is the one the app always used for that kind of AI (an agent CLI: the
full brief; a model server on this computer: the short one), a check that could not run changes nothing, and a
part of a check that failed or could not be done counts as "cannot".
"""
from __future__ import annotations

import base64
import json
import re
import struct
import threading
import time
import zlib
from datetime import datetime

VERSION = 1            # of the check: a record made by another version is not used
KEY = "agent_capabilities"
TIMEOUT = 240.0        # per request (a local model may have to load first; the adapters have their own limits too)
PARTS = ("brief", "json", "page", "context", "images")
NEEDS = ("brief", "json", "context")  # all three for the full brief; "page" on top for the full page brief
# A model on this computer keeps the JSON page spec (the app builds the page) even when it passed the page part:
# the check reads a small page and cannot run it, a full page takes such a model minutes to write, and the full
# page brief has not been tried with one. Its record still says what it did; flip this when that has been tried.
LOCAL_WRITES_PAGES = False

SYSTEM = ("This is a short check of what you can do, with made-up content. Follow the request exactly. "
          "Write only what it asks for.")

# ---------------------------------------------------------------- the requests (constants: nothing of the user's)
BRIEF_PROMPT = (
    "Four readings of a made-up sensor:\n"
    "day 1: 12\nday 2: 15\nday 3: 9\nday 4: 20\n\n"
    "Answer in exactly this shape, and with nothing else:\n"
    "1. First, one sentence that starts with the word \"Result:\" and says which day had the highest reading. "
    "End that sentence with the marker [[s1]].\n"
    "2. Then one fenced block that starts with ```chart and holds only JSON with exactly these four keys: "
    "\"title\" (a short text), \"x\" (the list of the four day numbers), \"y\" (the list of the four readings, as "
    "numbers), \"total\" (the sum of the four readings, as a number).\n"
    "3. Then a last line that holds only the word END.\n"
    "No heading, no list, no explanation, and nothing after END.")
BRIEF_RULES = {  # what each of the five rules is called when it was missed
    "start": "the answer did not start with \"Result:\"",
    "marker": "the first sentence did not name day 4 and end with the marker",
    "block": "there was not exactly one block named chart",
    "end": "the last line was not the word END",
    "only": "there was more than was asked for",
}

PAGE_PROMPT = (
    "A page kit is already loaded in the page. It gives you four things:\n"
    "- <rb-slider name=\"L\" label=\"Side\" min=\"1\" max=\"10\" value=\"2\" unit=\"m\"></rb-slider> is a slider, "
    "read by its name.\n"
    "- <rb-stat id=\"area\" label=\"Area\" unit=\"m2\"></rb-stat> is a tile that shows one result.\n"
    "- rb.on(p => { ... }) runs your function now and again on every change; p.L is the value of the slider named L.\n"
    "- rb.set('area', number) puts a number in the tile with that id.\n\n"
    "Write one small, complete HTML page with the kit: a slider named L for the side of a square, from 1 to 10 "
    "metres, starting at 2; a second slider named H for a height, from 1 to 5 metres, starting at 1; and two "
    "tiles: the area of the square (id \"area\") and the volume of the box L x L x H (id \"volume\"). Put one "
    "<script> at the end, after the sliders and tiles. No <style>, no libraries, no links, no images, nothing "
    "loaded from elsewhere.\n"
    "Reply with only the page, as one fenced block that starts with ```page.")
PAGE_RULES = {
    "block": "the page was not in one block named page",
    "whole": "it was a piece of a page, not a complete one",
    "sliders": "the two sliders did not have the names and ranges asked for",
    "tiles": "the two result tiles were missing",
    "script": "there was not exactly one script, placed after the sliders and tiles",
    "logic": "the script did not fill both tiles from both sliders with the kit",
    "clean": "it added styles or loaded something from elsewhere",
    "balanced": "the script's brackets do not match, so it would not run",
}

NEEDLE = "KESTREL-58"
CONTEXT_CHARS = 24000   # about 6,000 tokens, about 4,000 words: what the app's full brief and a few passages take
_COLOURS = ("blue", "green", "grey", "white", "black", "yellow", "brown", "silver")
_THINGS = ("thread", "paper", "wire", "tape", "chalk", "string", "glass", "cloth", "nails", "tiles", "paint")


def context_prompt() -> str:
    rows, n, i = [], 0, 0
    while n < CONTEXT_CHARS:
        row = (f"Shelf {i:04d} holds {(i * 37) % 91 + 3} boxes of {_COLOURS[(i * 5) % len(_COLOURS)]} "
               f"{_THINGS[(i * 7) % len(_THINGS)]}.")
        rows.append(row)
        n += len(row) + 1
        i += 1
    return (f"The check word is {NEEDLE}. Remember it.\n\nA made-up stock list follows. It does not matter.\n\n"
            + "\n".join(rows)
            + "\n\nQuestion: what is the check word given at the very start of this message? Reply with the check "
              "word only.")


IMAGE_PROMPT = "This picture is one plain colour. Which colour is it? Reply with one word."
IMAGE_WORD = "orange"


def image_png(size: int = 64, rgb: tuple = (255, 140, 0)) -> tuple[str, str]:
    """("image/png", base64) of a plain square: made here, so no picture of the user's is ever used."""
    row = b"\x00" + bytes(rgb) * size

    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)
    png = (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 2, 0, 0, 0))
           + chunk(b"IDAT", zlib.compress(row * size, 9)) + chunk(b"IEND", b""))
    return "image/png", base64.b64encode(png).decode("ascii")


# ---------------------------------------------------------------- scoring (plain rules, no model)
_FENCE = re.compile(r"```[ \t]*(?:([A-Za-z0-9_-]+)[ \t]*)?\r?\n(.*?)```", re.S)
_ATTR = re.compile(r"([A-Za-z_][\w-]*)\s*=\s*(?:\"([^\"]*)\"|'([^']*)')")


def _num(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def score_brief(text: str) -> dict:
    """{"rules": how many of the five held, "of": 5, "missed": [rule ids], "json": the block parsed and its numbers
    are right}."""
    text = (text or "").strip()
    fences = _FENCE.findall(text)
    outside = [ln.strip() for ln in _FENCE.sub("\n", text).splitlines() if ln.strip()]
    first = outside[0] if outside else ""
    data = None
    body = fences[0][1] if fences else (text[text.find("{"):text.rfind("}") + 1] if "{" in text and "}" in text else "")
    try:
        data = json.loads(body)
    except ValueError:
        data = None
    if not isinstance(data, dict):
        data = None
    good_json = bool(data is not None and data.get("x") == [1, 2, 3, 4] and data.get("y") == [12, 15, 9, 20]
                     and all(_num(v) for v in data.get("y")) and _num(data.get("total")) and data.get("total") == 56)
    held = {
        "start": text.startswith("Result:"),
        "marker": bool(first.startswith("Result:") and re.search(r"(?<![\d.])4(?![\d.])|\bfour(th)?\b", first, re.I)
                       and re.search(r"\[\[s1\]\]\s*[.!]?$", first)),
        "block": len(fences) == 1 and fences[0][0].lower() == "chart",
        "end": bool(outside) and outside[-1] == "END",
        "only": len(outside) == 2 and data is not None and set(data) == {"title", "x", "y", "total"},
    }
    missed = [k for k in BRIEF_RULES if not held[k]]
    return {"rules": len(held) - len(missed), "of": len(held), "missed": missed, "json": good_json}


def _balanced(code: str) -> bool:
    """Whether the brackets of a script match, strings and comments left out (a cheap stand-in for running it)."""
    pairs, stack, i, n = {")": "(", "]": "[", "}": "{"}, [], 0, len(code)
    while i < n:
        c = code[i]
        if c in "\"'`":
            j = i + 1
            while j < n and code[j] != c:
                if code[j] == "\\":
                    j += 1
                elif c == "`" and code[j:j + 2] == "${":   # a template's ${...}: its brackets count
                    depth, j = 1, j + 2
                    while j < n and depth:
                        depth += (code[j] == "{") - (code[j] == "}")
                        j += 1
                    continue
                j += 1
            i = j + 1
            continue
        if code[i:i + 2] == "//":
            j = code.find("\n", i)
            i = n if j < 0 else j
            continue
        if code[i:i + 2] == "/*":
            j = code.find("*/", i + 2)
            i = n if j < 0 else j + 2
            continue
        if c in "([{":
            stack.append(c)
        elif c in pairs:
            if not stack or stack.pop() != pairs[c]:
                return False
        i += 1
    return not stack


def _attrs(tag: str) -> dict:
    return {m.group(1).lower(): (m.group(2) if m.group(2) is not None else m.group(3)) for m in _ATTR.finditer(tag)}


def _is(v, want: float) -> bool:
    try:
        return abs(float(v) - want) < 1e-9
    except (TypeError, ValueError):
        return False


def score_page(text: str) -> dict:
    """{"ok": every rule held, "missed": [rule ids]}: the page is read, not run."""
    text = text or ""
    fences = _FENCE.findall(text)
    page = fences[0][1] if fences else text
    sliders = {a.get("name"): a for a in map(_attrs, re.findall(r"<rb-slider\b[^>]*>", page, re.I))}
    tiles = {a.get("id") for a in map(_attrs, re.findall(r"<rb-stat\b[^>]*>", page, re.I))}
    scripts = list(re.finditer(r"<script\b[^>]*>(.*?)</script\s*>", page, re.S | re.I))
    opened = len(re.findall(r"<script\b", page, re.I))
    code = scripts[0].group(1) if scripts else ""
    last_piece = max([m.start() for m in re.finditer(r"<rb-(?:slider|stat)\b", page, re.I)] or [-1])

    def slider(name: str, lo: float, hi: float, start: float) -> bool:
        a = sliders.get(name)
        return bool(a) and _is(a.get("min"), lo) and _is(a.get("max"), hi) and _is(a.get("value"), start)
    held = {
        "block": len(fences) == 1 and fences[0][0].lower() == "page",
        "whole": bool(re.search(r"<html\b", page, re.I) and re.search(r"<body\b", page, re.I)
                      and re.search(r"</html\s*>", page, re.I)),
        "sliders": slider("L", 1, 10, 2) and slider("H", 1, 5, 1),
        "tiles": {"area", "volume"} <= tiles,
        "script": len(scripts) == 1 and opened == 1 and scripts[0].start() > last_piece >= 0,
        "logic": bool(re.search(r"\brb\.on\s*\(", code) and re.search(r"rb\.set\s*\(\s*['\"`]area['\"`]", code)
                      and re.search(r"rb\.set\s*\(\s*['\"`]volume['\"`]", code)
                      and re.search(r"\bL\b", code) and re.search(r"\bH\b", code)),
        "clean": not re.search(r"<style\b|<link\b|<img\b|<iframe\b|\bsrc\s*=|\bhref\s*=|\bimport\s*[({'\"]|\bfetch\s*\(|https?://",
                               page, re.I),
        "balanced": bool(code.strip()) and _balanced(code),
    }
    missed = [k for k in PAGE_RULES if not held[k]]
    return {"ok": not missed, "missed": missed}


def score_context(text: str) -> bool:
    return NEEDLE.lower() in (text or "").lower()


def score_images(text: str) -> bool:
    return IMAGE_WORD in (text or "").lower()


# ---------------------------------------------------------------- which model, and what is known for free
def _settings() -> dict:
    from . import paths
    return paths.load_settings()


def key_of(b) -> str:
    """The record's key: the AI, the model saved for it ("" is its default) and, for a server, its saved address."""
    s = _settings()
    bid = str(getattr(b, "id", "") or "")
    return "|".join((bid, str((s.get("agent_models") or {}).get(bid) or ""), str((s.get("agent_urls") or {}).get(bid) or "")))


def model_name(b) -> str:
    """The model's name for people: the saved one, else a server's first model, else "" (the CLI's own default)."""
    bid = str(getattr(b, "id", "") or "")
    saved = str((_settings().get("agent_models") or {}).get(bid) or "")
    if saved or getattr(b, "kind", "") != "local-server":
        return saved
    try:
        return str(b.model())
    except Exception:  # noqa: BLE001 (a server that is off: no name)
        return ""


def facts(b) -> dict:
    """What can be known without asking the model anything: {"kind", "window", "model_limit", "size", "vision"}.
    Only keys that are known are present. Never raises."""
    out: dict = {"kind": str(getattr(b, "kind", "") or "cli")}
    try:
        if getattr(b, "id", "") == "ollama":
            from .agents.localhttp import post_json
            model = b.model()
            data = post_json(b.base_url() + "/api/show", {"model": model}, timeout=5)
            if isinstance(data, dict):
                caps = data.get("capabilities")
                if isinstance(caps, list):  # newer servers say what the model takes; older ones say nothing
                    out["vision"] = "vision" in caps
                size = str((data.get("details") or {}).get("parameter_size") or "")
                if size:
                    out["size"] = size
            info = b.context_info() or {}
            if info.get("window"):
                out["window"] = int(info["window"])
            if info.get("model_limit"):
                out["model_limit"] = int(info["model_limit"])
        elif not getattr(b, "reads_images", False):
            out["vision"] = False  # the adapter has no way to hand this AI a picture
    except Exception:  # noqa: BLE001 (facts are a help, never a failure)
        pass
    return out


# ---------------------------------------------------------------- the record
_lock = threading.RLock()


def record(b) -> dict | None:
    """The last finished check of this AI and model, or None (none yet, or made by another version of the check)."""
    try:
        rec = (_settings().get(KEY) or {}).get(key_of(b))
    except Exception:  # noqa: BLE001
        return None
    if not isinstance(rec, dict) or rec.get("v") != VERSION or not isinstance(rec.get("can"), dict):
        return None
    known = rec.get("facts") if isinstance(rec.get("facts"), dict) else {}
    if (rec["can"].get("images") is False and known.get("vision") is False and getattr(b, "id", "") != "ollama"
            and getattr(b, "reads_images", False)):
        # "no pictures" was never asked of the model: the adapter had no way to hand it one, and now it has
        # (Antigravity, since it reads pictures through its ACP server). Not known until the check runs again.
        rec = {**rec, "can": {**rec["can"], "images": None}}
    return rec


def _all() -> dict:
    """Every kept record that is one (a settings file edited by hand may hold anything)."""
    from . import paths
    got = paths.load_settings().get(KEY)
    return {str(k): v for k, v in got.items() if isinstance(v, dict)} if isinstance(got, dict) else {}


def _save(key: str, rec: dict) -> None:
    from . import paths
    with _lock:
        all_ = _all()
        all_[key] = rec
        for k in sorted(all_, key=lambda k: str(all_[k].get("at") or ""))[:-40]:  # the 40 latest are plenty
            all_.pop(k, None)
        paths.save_settings({KEY: all_})


def forget(b) -> None:
    from . import paths
    with _lock:
        all_ = _all()
        if all_.pop(key_of(b), None) is not None:
            paths.save_settings({KEY: all_})


# ---------------------------------------------------------------- the brief a model gets
class Tier(str):
    """"rich" or "lite" (app/formats.py), as a plain str for every caller that compares it, plus `per`: the tier of
    a format that has its own answer ({"page": ...}), and `source`: "check" or "known"."""
    per: dict = {}
    source: str = "known"


def known_tier(b) -> str:
    """What the app assumes of an AI nobody has checked (app/formats.py known_tier): from its kind alone."""
    from . import formats
    return formats.known_tier(b)


def _writes_pages(b) -> bool:
    return LOCAL_WRITES_PAGES or getattr(b, "kind", "") != "local-server"


def tier(b) -> Tier:
    base = known_tier(b)
    page, source = base, "known"
    rec = record(b) if b is not None else None
    if rec:
        can = rec["can"]
        base = "rich" if all(can.get(k) is True for k in NEEDS) else "lite"
        page = "rich" if base == "rich" and can.get("page") is True and _writes_pages(b) else "lite"
        source = "check"
    t = Tier(base)
    t.per, t.source = {"page": page}, source
    return t


# ---------------------------------------------------------------- the check
class CheckError(RuntimeError):
    """The check could not run at all (the message is for the user); nothing was changed."""


def _ask(b, prompt: str) -> str:
    """One made-up request, sent the way every request is: the privacy check and the send log first (purpose
    "model check"), then the backend's own call. An AI that takes an effort is asked at "medium", the level every
    job of the app runs at (app/budget.py MAKE_EFFORT), so the check sees the AI as the app will use it."""
    from . import agents, budget
    (prompt,) = agents.guard_send(b, "model check", prompt)
    if getattr(b, "takes_effort", False) and hasattr(b, "ask_parts"):
        return b.ask_parts("Follow the request on stdin.", prompt, SYSTEM, effort=budget.MAKE_EFFORT)
    return b.ask(prompt, system=SYSTEM, timeout=TIMEOUT)


def _ask_image(b, prompt: str) -> str:
    from . import agents
    (prompt,) = agents.guard_send(b, "model check", prompt, pictures=1)
    return b.ask_images(prompt, [image_png()], system=SYSTEM, timeout=TIMEOUT)


def check(b, progress=None) -> dict:
    """Run the check on `b` and keep what it found. Returns the record. CheckError when the first request already
    fails (not installed, not signed in, the server is off, the plan's buffer): then nothing is kept or changed.
    A later request that fails counts as "could not be checked" for its part (None), which chooses the short brief."""
    from . import cancel
    from .agents.base import AgentError, ToolGuardError
    key, model, known = key_of(b), model_name(b), facts(b)
    t0 = time.monotonic()
    can: dict = {k: None for k in PARTS}
    detail: dict = {}
    errors: dict = {}
    sees = known.get("vision")
    steps = ["brief", "page", "context"] + (["images"] if getattr(b, "reads_images", False) and sees is not False else [])
    requests = 0

    def say(i: int, label: str) -> None:
        if progress:
            progress({"step": i + 1, "of": len(steps), "label": label})

    def stopped() -> None:
        # stopped from the page (app/cancel.py): nothing is kept, so a half-made check never chooses the brief
        if cancel.cancelled():
            raise CheckError("You stopped the check. Nothing was changed.")

    for i, step in enumerate(steps):
        say(i, {"brief": "Asking for an answer in an exact shape", "page": "Asking for a small interactive page",
                "context": "Asking it to recall the start of a long text", "images": "Showing it a plain picture"}[step])
        stopped()
        try:
            requests += 1
            if step == "brief":
                got = score_brief(_ask(b, BRIEF_PROMPT))
                can["brief"], can["json"] = got["rules"] == got["of"], got["json"]
                detail["brief"] = {"rules": got["rules"], "of": got["of"], "missed": got["missed"]}
            elif step == "page":
                got = score_page(_ask(b, PAGE_PROMPT))
                can["page"] = got["ok"]
                detail["page"] = {"missed": got["missed"]}
            elif step == "context":
                can["context"] = score_context(_ask(b, context_prompt()))
            else:
                can["images"] = score_images(_ask_image(b, IMAGE_PROMPT))
        except ToolGuardError as e:   # it reached for a tool instead of answering: that part it cannot do
            can[step] = False
            if step == "brief":
                can["json"] = False
            errors[step] = str(e)[:300]
        except AgentError as e:
            stopped()
            if i == 0:
                raise CheckError(str(e)[:400] or f"{getattr(b, 'name', 'The AI')} did not answer.")
            if step == "images":      # a model that takes no pictures often answers with an error: it does not read them
                can["images"] = False
            errors[step] = str(e)[:300]
    stopped()
    if sees is False:
        can["images"] = False
    rec = {"v": VERSION, "agent": str(getattr(b, "id", "")), "model": model, "at": datetime.now().isoformat(timespec="seconds"),
           "can": can, "detail": detail, "errors": errors, "requests": requests, "seconds": round(time.monotonic() - t0, 1),
           "facts": known}
    _save(key, rec)
    return rec


# one check at a time, in the background, with its progress and its last failure kept for the page
_run: dict = {}
_failed: dict = {}


def running() -> dict:
    with _lock:
        return dict(_run)


def start(b, only_new: bool = False) -> bool:
    """Start a check of `b` in the background. False when one is running already, or (only_new) when this AI and
    model has a record or the AI is not ready."""
    key = key_of(b)
    with _lock:
        if _run:
            return False
        if only_new and record(b) is not None:
            return False
        _run.update({"id": str(getattr(b, "id", "")), "key": key, "step": 0, "of": 0, "label": "Starting", "since": time.time()})
        _failed.pop(key, None)

    def work() -> None:
        from . import cancel
        try:
            with cancel.job(f"capability-{getattr(b, 'id', '')}", f"Checking what {getattr(b, 'name', 'your AI')} can do"):
                check(b, progress=lambda p: _run.update(p))
        except CheckError as e:
            _failed[key] = str(e)
        except Exception as e:  # noqa: BLE001 (a check never takes anything down)
            _failed[key] = f"The check stopped: {type(e).__name__}: {str(e)[:200]}"
        finally:
            with _lock:
                _run.clear()
    threading.Thread(target=work, daemon=True, name="rb-capability").start()
    return True


# ---------------------------------------------------------------- in plain words
def _list(ids, names: dict) -> str:
    """The first two reasons in words, and how many more there were (a weak answer misses most rules at once)."""
    said = [names[i] for i in ids if i in names]
    more = len(said) - 2
    return "; ".join(said[:2]) + (f"; and {more} more" if more > 0 else "")


def _lines(rec: dict, local: bool = False) -> list[dict]:
    can, detail, errors = rec["can"], rec.get("detail") or {}, rec.get("errors") or {}

    def row(part: str, yes: str, no: str) -> dict:
        v = can.get(part)
        if v is None:
            why = errors.get("brief" if part == "json" else part) or "that part of the check did not finish"
            return {"key": part, "ok": None, "text": f"{no} (not checked: {why})"}
        return {"key": part, "ok": bool(v), "text": yes if v else no}
    b = detail.get("brief") or {}
    missed = _list(b.get("missed") or [], BRIEF_RULES)
    pmissed = _list((detail.get("page") or {}).get("missed") or [], PAGE_RULES)
    return [
        row("brief", "Follows exact instructions: it kept all 5 rules of the check.",
            "Does not follow exact instructions every time" + (f": it kept {b.get('rules')} of {b.get('of')} rules ({missed})." if b else ".")),
        row("json", "Writes data the app can read, with the right numbers: charts, diagrams and slides draw as written.",
            "Its data block could not be read or had wrong numbers. The app repairs or redraws such blocks where it can."),
        row("page", ("Wrote a small interactive page with the app's page kit. Its real pages are still built by the app "
                     "from a short description it writes, as for every model on this computer: that is quicker there."
                     if local and not LOCAL_WRITES_PAGES else "Writes an interactive page itself with the app's page kit."),
            "Did not write a page that would run" + (f" ({pmissed})" if pmissed else "") + ". For a page it writes a short description and the app builds it."),
        row("context", "Holds a long request: it recalled a word from the start of about 4,000 words.",
            "Lost the start of a long request (about 4,000 words). Long conversations and many passages can confuse it."),
        row("images", "Reads pictures: handwritten notes and images you attach.",
            "Does not read pictures."),
    ]


def view(b) -> dict:
    """Everything Settings shows for one AI, and what other features may ask (`can`, `tier`, `page`)."""
    # whether a check is running is read before its record: read after it, a check that ended in between gave
    # "not running" with the record from before it (not checked yet), and the page, which asks until the check is
    # over, kept showing that
    run = running()
    t = tier(b)
    rec = record(b)
    key = key_of(b)
    name = str(getattr(b, "name", "") or "This AI")
    out = {"id": str(getattr(b, "id", "")), "name": name, "model": (rec or {}).get("model") or "", "tier": str(t),
           "page": t.per.get("page", str(t)), "source": t.source, "can": dict((rec or {}).get("can") or {k: None for k in PARTS}),
           "lines": [], "checked": "", "requests": 0, "seconds": 0, "running": None, "error": _failed.get(key, "")}
    if run and run.get("key") == key:
        out["running"] = {"step": run.get("step", 0), "of": run.get("of", 0), "label": run.get("label", "")}
    elif run:
        out["busy"] = True  # another AI is being checked now
    if rec:
        out.update({"lines": _lines(rec, getattr(b, "kind", "") == "local-server"), "checked": rec.get("at") or "", "requests": int(rec.get("requests") or 0),
                    "seconds": rec.get("seconds") or 0})
        if str(t) == "rich" and out["page"] == "rich":
            out["summary"] = "So it gets the app's full instructions for everything it makes."
        elif str(t) == "rich":
            out["summary"] = ("So it gets the app's full instructions for answers, charts, diagrams and slides. For an "
                              "interactive page it writes a short description and the app builds the page.")
        else:
            out["summary"] = ("So it gets the app's short instructions, which ask for less at a time. Answers with "
                              "citations, charts, diagrams, slides and pages still work; the app does more of the design.")
    elif str(t) == "rich":
        out["summary"] = ("Not checked yet. Until it is, it gets the app's full instructions, since tools like this "
                          "run their makers' large models.")
    else:
        out["summary"] = ("Not checked yet. Until it is, it gets the app's short instructions, the safe choice for a "
                          "model on this computer. A model that passes the check gets the full ones for charts, "
                          "diagrams and slides.")
    out["make"] = make_menu(out["can"], out["tier"], out["page"], out["source"], getattr(b, "kind", "") == "local-server")
    return out


# ---------------------------------------------------------------- the Make menu (static/makepicker.js)
MAKE_KINDS = ("", "chart", "diagram", "page", "slides", "python")


def make_menu(can: dict, tier: str, page: str, source: str, local: bool = False) -> dict:
    """What the composer's Make menu says for each choice with this model, read from the same record and briefs as
    above (no list of its own): {"choices": {kind: {"state", "note", "tip"}}, "lines": [{"key", "text"}]}.

    "state" is "ok" (offered as always) or "simpler" (it works, in a reduced form: "note" says how in a few words,
    "tip" says why). Nothing is "off": every choice works with every AI, since the app draws what a model writes and
    repairs what it can. An AI nobody has checked gets the menu as it always was, plus one line offering the check
    in Settings (the menu never starts one)."""
    out = {k: {"state": "ok", "note": "", "tip": ""} for k in MAKE_KINDS}
    lines: list[dict] = []
    if source != "check":
        lines.append({"key": "unchecked", "text": "Not checked yet what this model does well."})
        return {"choices": out, "lines": lines}
    can = can or {}
    bad_data = can.get("json") is not True
    data_tip = (" In the check its block of data could not be read or had wrong numbers; the app repairs such blocks "
                "where it can." if bad_data else "")

    def simpler(kind: str, note: str, tip: str) -> None:
        out[kind] = {"state": "simpler", "note": note, "tip": tip}
    if str(tier) == "lite":
        simpler("chart", "Fewer kinds of chart with this model",
                "This model gets the app's short instructions: bar, line, scatter and a few more, without stacked or "
                "grouped bars. The app still designs the chart." + data_tip)
        simpler("diagram", "Plain boxes and arrows with this model",
                "This model gets the app's short instructions: boxes, arrows and groups, which the app lays out and "
                "colours. Shapes, second lines and a highlighted step need a model that passes the check." + data_tip)
        simpler("slides", "A short outline that the app designs",
                "This model writes a short outline (4 to 8 slides of short points) and the app designs the deck."
                + data_tip)
    if str(page) == "lite":
        if local and can.get("page") is True and not LOCAL_WRITES_PAGES:
            tip = ("On this computer the model describes the page (its controls and formulas) and the app builds it: "
                   "that is quicker there. Free-form pages with drawing of their own need an AI that writes pages itself.")
        else:
            tip = ("This model describes the page (its controls and formulas) and the app builds it. Free-form pages "
                   "with drawing of their own need an AI that writes pages itself, as one that passes the check does.")
        simpler("page", "Built by the app from a description, so simpler", tip)
    if can.get("images") is False:
        lines.append({"key": "images", "text": "This model does not read pictures you attach."})
    return {"choices": out, "lines": lines}
