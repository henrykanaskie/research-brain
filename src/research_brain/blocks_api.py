"""Figure block polish (/api/blocks/polish) and self-repair (/api/blocks/repair) routes, mounted by server.py."""
from __future__ import annotations

import base64
import binascii
import collections
import hashlib
import json
import re
import threading
import time
from pathlib import Path

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

from . import applog
from . import agents, budget, cancel as cancel_mod, formats, fsio, paths as _paths, privacy

POLISH_LANGS = {"chart", "diagram", "mermaid", "svg", "page"}
REPAIRS_FILE = "block-repairs.json"
REPAIRS_KEEP = 300
# What the pages may send to the AI with no click (a block to fix, a figure to polish): so many in so long. An answer
# has a few blocks; more than this is a fault in the app or an answer made to spend your plan. Clicks are not counted.
BY_ITSELF, BY_ITSELF_S = 12, 600


class BlockRepairIn(BaseModel):
    lang: str
    src: str
    error: str = ""
    asked: bool = False   # you pressed Fix it; else the app asks by itself, for an answer it has just shown being written


class BlockPolishIn(BaseModel):
    lang: str
    src: str
    image: str
    auto: bool = False


class PolishSettingIn(BaseModel):
    auto: bool | None = None


def install(app: FastAPI, *, store, ai_agent, system_prompt: str, ai_errors: tuple,
            cache_host=None) -> set:
    """Mount /api/blocks/polish and /api/blocks/repair routes on `app`."""
    repairs_lock = threading.Lock()
    repairs_state: dict = {"cache": None, "at": None, "failed": set()}

    by_itself: collections.deque = collections.deque()

    def _too_many() -> bool:
        with repairs_lock:
            now = time.monotonic()
            while by_itself and now - by_itself[0] > BY_ITSELF_S:
                by_itself.popleft()
            if len(by_itself) >= BY_ITSELF:
                return True
            by_itself.append(now)
            return False

    def _repairs_path() -> Path:
        return Path(store.root) / "state" / REPAIRS_FILE

    def _repairs_load() -> dict:
        with repairs_lock:
            p = _repairs_path()
            cur = getattr(cache_host, "_repairs", None) if cache_host is not None else repairs_state["cache"]
            if cur is None or repairs_state["at"] != p:
                repairs_state["at"] = p
                try:
                    got = json.loads(p.read_text(encoding="utf-8"))
                    cur = got if isinstance(got, dict) else {}
                except (OSError, ValueError):
                    cur = {}
                repairs_state["cache"] = cur
                if cache_host is not None:
                    cache_host._repairs = cur
            return cur

    def _repairs_save(key: str, fixed: str) -> None:
        d = _repairs_load()
        with repairs_lock:
            d.pop(key, None)
            d[key] = fixed
            while len(d) > REPAIRS_KEEP:
                d.pop(next(iter(d)))
            try:
                p = _repairs_path()
                p.parent.mkdir(parents=True, exist_ok=True)
                tmp = p.with_suffix(".json.tmp")
                tmp.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
                fsio.replace(tmp, p)
            except OSError as e:
                print(f"[research_brain] couldn't save a block repair: {applog.why(e)}")

    def _polish_setting() -> dict:
        agent = ai_agent()
        sees = bool(agent is not None and getattr(agent, "reads_images", False))
        saved = _paths.load_settings().get("auto_polish")
        default = False
        return {"auto": bool(default if saved is None else saved) and sees, "saved": saved, "default": default,
                "available": sees, "agent": getattr(agent, "name", "") if agent is not None else ""}

    @app.get("/api/blocks/polish")
    def api_block_polish_get():
        return _polish_setting()

    @app.put("/api/blocks/polish")
    def api_block_polish_set(body: PolishSettingIn):
        _paths.save_settings({"auto_polish": body.auto})
        return _polish_setting()

    @app.post("/api/blocks/polish")
    def api_block_polish(body: BlockPolishIn):
        lang = re.sub(r"[^a-z0-9_+-]", "", (body.lang or "").lower())[:32]
        src = (body.src or "")[:60000]
        if lang not in POLISH_LANGS or not src.strip():
            raise HTTPException(400, "That can't be polished")
        if body.auto and not _polish_setting()["auto"]:
            raise HTTPException(409, "Polishing figures automatically is off.")
        agent = ai_agent()
        if agent is None or not getattr(agent, "reads_images", False):
            raise HTTPException(409, f"Your AI agent ({getattr(agent, 'name', 'none')}) can't see images, so it can't polish a figure.")
        data = body.image.split(",", 1)[1] if body.image.startswith("data:") else body.image
        try:
            raw = base64.b64decode(data, validate=True)
        except (binascii.Error, ValueError):
            raise HTTPException(400, "The picture isn't valid")
        if not raw.startswith(b"\x89PNG") or len(raw) > 6_000_000:
            raise HTTPException(400, "The picture must be a PNG under 6 MB")
        if body.auto and _too_many():
            raise HTTPException(409, "Many figures were polished by themselves in the last minutes. Press Polish for this one.")
        context = f"BLOCK:\n```{lang}\n{src}\n```"
        try:
            text = "".join(agents.stream_images(formats.polish_instruction(lang, formats.tier_for(agent)), context,
                                                [("image/png", data)], system_prompt,
                                                purpose="auto polish" if body.auto else "polish")).strip()
        except privacy.PrivacyError as e:
            raise HTTPException(403, str(e))
        except ai_errors as e:
            if cancel_mod.cancelled():   # Stop was pressed: not a failure
                return {"src": "", "lang": lang, "stopped": True}
            raise HTTPException(502, str(e))
        if cancel_mod.cancelled():
            return {"src": "", "lang": lang, "stopped": True}
        if lang == "page":
            # edits, put into the page here (formats.PAGE_EDITS); a model that sent the whole page anyway is taken
            # at its word below
            fixed, done, given = formats.apply_edits(src.strip(), text)
            if given:
                return {"src": fixed if done else "", "lang": lang, "edits": done, "missed": given - done}
            if re.fullmatch(r"\W*UNCHANGED\W*", text, re.I):
                return {"src": "", "lang": lang, "edits": 0, "missed": 0}
        want = "diagram" if lang == "mermaid" and "```diagram" in text else lang
        m = re.search(r"```[ \t]*" + re.escape(want) + r"[^\n]*\n(.*?)\n?```", text, re.S | re.I)
        return {"src": (m.group(1).strip() if m else ""), "lang": want}

    @app.post("/api/blocks/repair")
    def api_block_repair(body: BlockRepairIn):
        lang = re.sub(r"[^a-z0-9_+-]", "", (body.lang or "").lower())[:32]
        src = (body.src or "")[:60000]
        if not lang or not src.strip():
            raise HTTPException(400, "Nothing to fix")
        key = hashlib.sha1(f"{lang}\0{src}".encode("utf-8")).hexdigest()[:20]
        done = _repairs_load()
        if key in done:
            return {"src": done[key], "cached": True}
        if key in repairs_state["failed"]:
            return {"src": "", "error": "Couldn't fix it a moment ago."}
        if not body.asked and _too_many():
            return {"src": "", "held": True, "error": "Many blocks were sent to be fixed in the last minutes. Press Fix it for this one."}
        context = f"BLOCK:\n```{lang}\n{src}\n```\n\nERROR (from the app that draws it):\n{(body.error or 'it could not be drawn')[:2000]}"
        # stoppable like every named request (server._stoppable_request): a stopped repair is not a failed one
        try:
            with budget.small_job():
                text = agents.ask_parts(formats.repair_instruction(lang, formats.tier_for(ai_agent())), context, system_prompt, purpose="block repair")
        except privacy.PrivacyError as e:
            raise HTTPException(403, str(e))
        except ai_errors as e:
            if cancel_mod.cancelled():
                return {"src": "", "stopped": True}
            repairs_state["failed"].add(key)
            return {"src": "", "error": str(e)}
        if cancel_mod.cancelled():
            return {"src": "", "stopped": True}
        m = re.search(r"```[ \t]*" + re.escape(lang) + r"[^\n]*\n(.*?)\n?```", text or "", re.S | re.I) or \
            re.search(r"(?<!`)```[^\n]*\n(.*?)\n?```", text or "", re.S)
        fixed = (m.group(1) if m else (text or "")).strip()
        _repairs_save(key, fixed)
        return {"src": fixed}

    return repairs_state["failed"]
