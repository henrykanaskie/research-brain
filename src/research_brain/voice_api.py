"""Voice (STT/TTS/say) and in-browser Python (Pyodide) API routes, mounted by server.py."""
from __future__ import annotations

import shutil
import subprocess
import sys
import threading

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse
from pydantic import BaseModel

from . import topics as topics_mod


class SayIn(BaseModel):
    text: str = ""


class VoiceIn(BaseModel):
    voice: str = ""


class TtsIn(BaseModel):
    text: str = ""
    voice: str = ""
    speed: float = 1.0


_say_lock = threading.Lock()
_say_proc: list = [None]


def _say_path() -> str:
    return shutil.which("say") or "" if sys.platform == "darwin" else ""


def install(app: FastAPI, *, store, index) -> None:
    """Mount /api/pyrun*, /api/pyodide/files/* and /api/voice* routes on `app`."""
    vocab_cache: dict = {"key": None, "words": []}

    def _dictation_vocab() -> list[str]:
        """Words dictation should spell your way: region names, then paper titles (newest first). Used only in the
        prompt of the Whisper model on this computer (voice.py dictation_prompt); never sent anywhere."""
        try:
            idx = index()
        except Exception:
            return []
        key = id(idx)
        if vocab_cache["key"] == key:
            return vocab_cache["words"]
        words: list[str] = []
        try:
            words += [t.get("name", "") for t in (topics_mod.list_topics(store) or [])][:30]
        except Exception:
            pass
        papers = [n for n in idx["by_id"].values() if n.get("type") == "paper" and n.get("title")]
        papers.sort(key=lambda n: str(n.get("updated") or n.get("created") or ""), reverse=True)
        words += [n["title"] for n in papers[:40]]
        vocab_cache.update(key=key, words=words)
        return words

    # ---- Python in answers (pyrun.py, static/runcode.js)
    @app.get("/api/pyrun")
    def api_pyrun():
        from . import pyrun
        return pyrun.status()

    @app.post("/api/pyrun/install", status_code=202)
    def api_pyrun_install():
        from . import pyrun
        return pyrun.install()

    @app.delete("/api/pyrun")
    def api_pyrun_remove():
        from . import pyrun
        try:
            pyrun.remove()
        except RuntimeError as e:
            raise HTTPException(409, str(e))
        return pyrun.status()

    @app.api_route("/api/pyodide/files/{name}", methods=["GET", "HEAD"])
    def api_pyodide_file(name: str, request: Request):
        """One of Pyodide's files (a package is fetched and checked the first time it's asked for) or one of the
        sandbox's own. Readable from the sandbox's opaque origin: public files, nothing of the user's."""
        from . import pyrun
        try:
            p = pyrun.file_for(name)
        except RuntimeError as e:
            raise HTTPException(409 if "isn't set up" in str(e) else 502, str(e))
        if p is None:
            raise HTTPException(404, "Not one of Python's files")
        headers = {"Access-Control-Allow-Origin": "*", "Cross-Origin-Resource-Policy": "cross-origin",
                   "Cache-Control": "no-cache" if name in pyrun.SANDBOX_FILES else "public, max-age=31536000, immutable"}
        if name == "sandbox.html":
            host = request.headers.get("host", "127.0.0.1")
            headers["Content-Security-Policy"] = pyrun.sandbox_csp(f"{request.url.scheme}://{host}")
        return FileResponse(p, media_type=pyrun.content_type(name), headers=headers)

    # ---- Voice: answers read aloud and local dictation (voice.py, static/voice.js)
    @app.get("/api/voice")
    def api_voice():
        from . import voice as voice_mod
        return {"say": bool(_say_path()), "neural": voice_mod.status()}

    @app.post("/api/voice/install", status_code=202)
    def api_voice_install(part: str = "voice"):
        """Set up the natural voice (voice.py): one-time, about 330 MB, in the background. part=dictation sets up
        accurate dictation instead (without the voice: Whisper large-v3-turbo on a Mac with Apple silicon, small.en elsewhere)."""
        from . import voice as voice_mod
        if part not in ("voice", "dictation"):
            raise HTTPException(400, "part is voice or dictation")
        return voice_mod.install(part)

    @app.delete("/api/voice")
    def api_voice_remove():
        """Remove the natural voice (about 480 MB); the computer's built-in voices are used again."""
        from . import voice as voice_mod
        try:
            voice_mod.remove()
        except RuntimeError as e:
            raise HTTPException(409, str(e))
        return voice_mod.status()

    @app.post("/api/voice/warm")
    def api_voice_warm(purpose: str = "voice"):
        from . import voice as voice_mod
        if purpose == "dictate":
            voice_mod.warm_dictation()   # the microphone was opened to dictate: its model loads now
        else:
            voice_mod.warm()
        return {"ok": True}

    @app.put("/api/voice/settings")
    def api_voice_settings(body: VoiceIn):
        from . import voice as voice_mod
        try:
            voice_mod.set_voice(body.voice)
        except ValueError as e:
            raise HTTPException(400, str(e))
        return voice_mod.status()

    @app.post("/api/voice/stt")
    async def api_voice_stt(request: Request, purpose: str = "voice", before: str = ""):
        """What you said: a short WAV recording from the page, transcribed on this computer. purpose=dictate (the
        chat's mic): dictation's model and careful decoding, prompted with your library's words and `before`, the
        text already in the box that this phrase continues."""
        from . import voice as voice_mod
        from starlette.concurrency import run_in_threadpool
        wav = await request.body()
        if len(wav) > 12_000_000:
            raise HTTPException(413, "That recording is too long")
        try:
            if purpose == "dictate":
                prompt = voice_mod.dictation_prompt(before, await run_in_threadpool(_dictation_vocab))
                text = await run_in_threadpool(voice_mod.hear, wav, "dictate", prompt)
            else:
                text = await run_in_threadpool(voice_mod.hear, wav)
        except RuntimeError as e:
            raise HTTPException(409 if "isn't set up" in str(e) else 500, str(e))
        return {"text": text}

    @app.post("/api/voice/tts")
    def api_voice_tts(body: TtsIn):
        """One sentence in the natural voice, as WAV audio (made on this computer)."""
        from . import voice as voice_mod
        try:
            audio = voice_mod.speak(body.text, body.voice or None, body.speed)
        except RuntimeError as e:
            raise HTTPException(409 if "isn't set up" in str(e) else 500, str(e))
        return Response(content=audio, media_type="audio/wav", headers={"Cache-Control": "no-store"})

    @app.post("/api/voice/say")
    def api_voice_say(body: SayIn):
        exe = _say_path()
        if not exe:
            raise HTTPException(501, "Speaking needs macOS")
        text = " ".join(str(body.text or "").split())[:2000]
        if not text:
            return {"ok": True}
        with _say_lock:
            if _say_proc[0] is not None and _say_proc[0].poll() is None:
                _say_proc[0].kill()
            # the text on stdin, never as an argument: every account on the computer can read a command line (ps)
            p = subprocess.Popen([exe, "-r", "190", "-f", "-"], stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                                 stderr=subprocess.DEVNULL)
            _say_proc[0] = p
        try:
            p.communicate(text.encode("utf-8"), timeout=120)
        except subprocess.TimeoutExpired:
            p.kill()
        return {"ok": True}

    @app.post("/api/voice/stop")
    def api_voice_stop():
        with _say_lock:
            if _say_proc[0] is not None and _say_proc[0].poll() is None:
                _say_proc[0].kill()
        return {"ok": True}
