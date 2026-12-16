"""The natural voice: answers read aloud by Kokoro, a small open neural voice model, entirely on this computer.

Set up once, when you first ask for it (Voice mode or Read aloud offer it): about 330 MB, kept in the app's
data folder under voice/, so app updates don't touch it:
    voice/env/           its own Python environment (kokoro-onnx, onnxruntime, soundfile), made with uv
                         (or python -m venv) so none of it goes into the app's own environment
    voice/kokoro-v1.0.onnx, voice/voices-v1.0.bin   the model and its voices (checked against their sha256)
Then one worker process (app/voice_worker.py, run with that environment's Python) keeps the model loaded and
turns each sentence into a WAV file; POST /api/voice/tts hands it to the page, which plays it.
Nothing leaves the computer except the one-time downloads (PyPI and the model files on GitHub); the text of
your answers never does.

Dictation (the chat's mic button) has its own, larger listening model: Whisper small.en (about 480 MB), set up on
its own with install("dictation"): the environment and Whisper only, without the voice. It is slower than
base.en but makes clearly fewer mistakes, which matters more for dictation (you read and send the text) than for
voice mode (a quick turn in a conversation). Each phrase is decoded with beam search and Whisper's built-in voice
activity filter, and with a prompt (dictation_prompt): words from your library (region names, paper titles) so
technical terms come out spelled the way you spell them, then the text already in the box so a phrase continues
it. That prompt is built here and goes only to the local model.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import platform
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
from pathlib import Path

from . import paths

MODEL_BASE = "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/"
FILES = {  # name: (sha256, size in bytes)
    "kokoro-v1.0.onnx": ("7d5df8ecf7d4b1878015a32686053fd0eebe2bc377234608764cc0ef3636a6c5", 325532387),
    "voices-v1.0.bin": ("bca610b8308e8d99f32e6fe4197e7ec01679264efed0cac9140fe9c29f1fbf7d", 28214398),
}
PACKAGES = ["kokoro-onnx==0.6.1", "soundfile==0.14.0"]
# hearing you (Voice mode): Whisper, an open speech-recognition model, run on this computer
HEAR_PACKAGES = ["faster-whisper==1.1.1", "requests==2.32.3"]
# What those packages need in turn (onnxruntime, numpy, ctranslate2, tokenizers and some thirty more) differs by
# computer: no one list of versions installs on every Mac, Windows PC and Python (tried: onnxruntime alone needs three).
# So they are pinned in time: nothing published after this moment is installed, on any computer, which keeps out a
# release nobody here has run, the same as a version pin does. Move it forward after setting the voice up afresh.
NOT_NEWER = "2026-11-27T00:00:00Z"
WHISPER_MODEL = "base.en"  # about 140 MB; transcribes a few seconds of speech in under half a second
DICTATE_MODEL = "small.en"  # about 480 MB; a few times slower than base.en on a CPU, clearly more accurate
DICTATE_SIZE_MB = 600       # its download plus the environment, when the voice isn't set up
# On a Mac with Apple silicon, dictation runs Whisper large-v3-turbo on the graphics chip (mlx-whisper), in a 4-bit
# copy. Measured on an M2 Max against the same clips (2026-12-15): as accurate as the full 1.6 GB model, more so
# than small.en, at 0.4 s for ten seconds of speech where small.en takes 1.9 s and the same model on the processor
# 5.7 s. The owner had base.en ("really extremely bad") and would not have 1.6 GB ("that is too big").
GPU_MODEL = "large-v3-turbo"
GPU_REPO = "mlx-community/whisper-large-v3-turbo-q4"   # 464 MB
# mlx-whisper names torch among what it needs, and uses it only to convert models (its torch_whisper.py): 570 MB
# that dictation never loads. So it is installed alone, then what it does use.
GPU_PACKAGES = ["mlx-whisper==0.4.3", "--no-deps"]
GPU_NEEDS = ["mlx==0.32.5", "numpy==2.5.5", "tqdm==4.70.1", "more-itertools==11.2.1", "tiktoken==0.14.0",
             "huggingface_hub==2.5.0", "numba==0.68.1", "scipy==1.18.1", "soundfile==0.14.0"]
GPU_SIZE_MB = 470
GPU_SOFTWARE_MB = 500   # mostly mlx (250), numba and scipy
PROMPT_BEFORE_CHARS = 200   # the text already in the box that a phrase continues
PROMPT_VOCAB_CHARS = 600    # words from the library (Whisper reads at most about 224 tokens of prompt)
DEFAULT_VOICE = "af_heart"
VOICES = {  # the English voices offered, with a plain name
    "af_heart": "Heart (US, warm)", "af_bella": "Bella (US)", "af_nicole": "Nicole (US, soft)", "af_sarah": "Sarah (US)",
    "am_michael": "Michael (US)", "am_fenrir": "Fenrir (US, deep)", "am_puck": "Puck (US, bright)",
    "bf_emma": "Emma (UK)", "bf_isabella": "Isabella (UK)", "bm_george": "George (UK)", "bm_fable": "Fable (UK)",
}

_lock = threading.Lock()
_state = {"state": "", "progress": 0.0, "error": "", "step": ""}
_dstate = {"state": "", "progress": 0.0, "error": "", "step": ""}  # dictation's own setup


def root() -> Path:
    return Path(os.environ.get("RB_VOICE_DIR") or (paths.user_data_dir() / "voice"))


def _python() -> Path:
    env = root() / "env"
    return env / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def ready() -> bool:
    if not _python().exists():
        return False
    for name, (_, size) in FILES.items():
        p = root() / name
        if not p.exists() or p.stat().st_size != size:
            return False
    return (root() / ".ok").exists()


def hear_ready() -> bool:
    """It can hear you too: Whisper and its model are set up."""
    return ready() and (root() / ".ok-hear").exists() and (root() / "whisper").is_dir()


def whisper_software() -> bool:
    """The environment has Whisper's software (with or without the voice)."""
    return _python().exists() and ((root() / ".ok-whisper").exists() or (root() / ".ok-hear").exists())


def apple_gpu() -> bool:
    """A Mac with Apple silicon: dictation's model runs on its graphics chip."""
    return sys.platform == "darwin" and platform.machine() == "arm64"


def gpu_ready() -> bool:
    return apple_gpu() and _python().exists() and (root() / ".ok-dictate-gpu").exists() and (root() / "whisper-gpu").is_dir()


def small_ready() -> bool:
    return whisper_software() and (root() / ".ok-dictate").exists() and (root() / "whisper").is_dir()


def dictate_ready() -> bool:
    """Accurate dictation is set up: on Apple silicon the large model on the graphics chip, elsewhere small.en."""
    return gpu_ready() if apple_gpu() else small_ready()


def dictate_model() -> str:
    """The model dictation uses now: the accurate one once it's set up (on Apple silicon large-v3-turbo; small.en
    elsewhere, and there too until the large one is fetched), else voice mode's base.en, else "" (none)."""
    if gpu_ready():
        return GPU_MODEL
    if small_ready():
        return DICTATE_MODEL
    if hear_ready():
        return WHISPER_MODEL
    return ""


def dictation_status() -> dict:
    st = dict(_dstate)
    if not st["state"]:
        st["state"] = "ready" if dictate_ready() else "missing"
    st["model"] = dictate_model()
    if apple_gpu():
        st["size_mb"] = GPU_SIZE_MB + GPU_SOFTWARE_MB
    else:
        st["size_mb"] = DICTATE_SIZE_MB if not whisper_software() else 480
    return st


def status() -> dict:
    st = dict(_state)
    if not st["state"]:
        st["state"] = "ready" if ready() else "missing"
    st["hear"] = hear_ready()
    st["voice"] = chosen_voice()
    st["voices"] = VOICES
    st["female"] = [k for k in VOICES if gender(k) == "female"]
    st["male"] = [k for k in VOICES if gender(k) == "male"]
    st["system_voices"] = SYSTEM_VOICES
    st["size_mb"] = 700  # on disk: the voice (350 MB), the listening model (140 MB) and their Python environment
    st["dictation"] = dictation_status()
    return st


def dictation_prompt(before: str = "", vocab=()) -> str:
    """The prompt Whisper starts a dictated phrase from: library words first (spellings to prefer), then the
    end of what's already in the box (what the phrase continues, nearest the audio). Plain text, short."""
    words, room, seen = [], PROMPT_VOCAB_CHARS, set()
    for v in vocab or ():
        v = " ".join(str(v or "").split()).strip(" .")
        if not v or v.lower() in seen:
            continue
        if len(v) > 120:
            v = v[:120].rsplit(" ", 1)[0]
        if len(v) + 2 > room:
            break
        seen.add(v.lower())
        words.append(v)
        room -= len(v) + 2
    tail = " ".join(str(before or "").split())
    if len(tail) > PROMPT_BEFORE_CHARS:
        tail = tail[-PROMPT_BEFORE_CHARS:].split(" ", 1)[-1]
    head = ("Terms: " + "; ".join(words) + ".") if words else ""
    return (head + (" " if head and tail else "") + tail).strip()


# without the download: the computer's own voices (the browser's speech synthesis), female or male
SYSTEM_VOICES = {"system-female": "Built-in female", "system-male": "Built-in male"}


def gender(v: str) -> str:
    return "male" if v in ("system-male",) or v[:2] in ("am", "bm") else "female"


def chosen_voice() -> str:
    v = (paths.load_settings().get("voice") or "").strip()
    return v if v in VOICES or v in SYSTEM_VOICES else DEFAULT_VOICE


def set_voice(v: str) -> str:
    if v not in VOICES and v not in SYSTEM_VOICES:
        raise ValueError("Not one of the voices")
    paths.save_settings({"voice": v})
    return v


def remove() -> None:
    """Delete the natural voice (its environment, model and voices); the built-in voices are used again."""
    worker.stop()
    if _state.get("state") == "installing" or _dstate.get("state") == "installing":
        raise RuntimeError("It's still being set up; try again when that's done")
    shutil.rmtree(root(), ignore_errors=True)
    _state.update(state="", progress=0.0, error="", step="")
    _dstate.update(state="", progress=0.0, error="", step="")


# ---------------------------------------------------------------- setting it up
def install(part: str = "voice") -> dict:
    """Start setting the voice up in the background (no-op while it runs or once it's ready). part="dictation"
    sets up accurate dictation instead: the environment, Whisper and small.en, without the voice."""
    if part == "dictation":
        with _lock:
            if _dstate["state"] == "installing" or dictate_ready():
                return status()
            _dstate.update(state="installing", progress=0.0, error="", step="Preparing")
        threading.Thread(target=_job, args=("dictation-setup", "Setting up dictation", _install_dictation), daemon=True,
                         name="rb-dictation-install").start()
        return status()
    with _lock:
        if _state["state"] == "installing" or (ready() and hear_ready()):
            return status()
        _state.update(state="installing", progress=0.0, error="", step="Preparing")
    threading.Thread(target=_job, args=("voice-setup", "Setting up the natural voice", _install), daemon=True,
                     name="rb-voice-install").start()
    return status()


def _step(step: str, progress: float) -> None:
    _state.update(step=step, progress=round(max(0.0, min(1.0, progress)), 3))


def _uv() -> str:
    return shutil.which("uv") or str(Path.home() / ".local/bin/uv")


def _make_env(step) -> None:
    """The voice's own Python environment (empty), made with uv when there is one."""
    env = root() / "env"
    step("Setting up the environment", 0.02)
    from . import updates
    if Path(_uv()).exists():
        _sub([_uv(), "venv", "-q", "-p", updates.uv_python(), str(env)], 600)
    else:
        _sub([sys.executable, "-m", "venv", str(env)], 600)


STOPPED = "You stopped the setup. Start it again to carry on from where it was."


def _stopped() -> None:
    """Stopped from the page (app/cancel.py job()): the setup ends here. What is in place stays, so the next start
    carries on from it."""
    from . import cancel
    if cancel.cancelled():
        raise RuntimeError(STOPPED)


def _sub(cmd: list[str], timeout: float) -> None:
    """Run one step of the setup to its end (an error when it fails, like subprocess.run(check=True)). A Stop
    kills it with its children."""
    from . import cancel, procs
    _stopped()
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, **procs.popen_kwargs())
    cancel.track(p)
    try:
        out, err = p.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        cancel.kill(p)
        raise
    _stopped()
    if p.returncode:
        raise subprocess.CalledProcessError(p.returncode, cmd, out, err)


def _pip(packages, step, label: str, progress: float) -> None:
    step(label, progress)
    from . import netgate
    netgate.check(label)  # Offline is on: nothing is downloaded
    _sub(_pip_command(packages), 1200)


def _pip_command(packages) -> list[str]:
    """Install packages into the voice's environment, with nothing published after NOT_NEWER: uv's --exclude-newer, or
    pip's --uploaded-prior-to where this pip has it (pip 26 and later; an older pip installs the newest, as before)."""
    if Path(_uv()).exists():
        return [_uv(), "pip", "install", "-q", "--python", str(_python()), "--exclude-newer", NOT_NEWER, *packages]
    pip = [str(_python()), "-m", "pip", "install", "-q"]
    try:
        said = subprocess.run([*pip, "--help"], capture_output=True, text=True, errors="replace", timeout=60).stdout
    except (OSError, subprocess.SubprocessError):
        said = ""
    return [*pip, *(["--uploaded-prior-to", NOT_NEWER] if "--uploaded-prior-to" in said else []), *packages]


def _fetch_whisper(model: str) -> None:
    """Download a Whisper model into voice/whisper (faster-whisper's own download, from Hugging Face)."""
    code = ("import sys; from faster_whisper import WhisperModel; "
            "WhisperModel(sys.argv[2], device='cpu', compute_type='int8', download_root=sys.argv[1])")
    _sub([str(_python()), "-c", code, str(root() / "whisper"), model], 3600)


def _fetch_gpu_model() -> None:
    """Download dictation's model for the graphics chip into voice/whisper-gpu (from Hugging Face)."""
    code = ("import sys; from huggingface_hub import snapshot_download; "
            "snapshot_download(sys.argv[2], local_dir=sys.argv[1])")
    _sub([str(_python()), "-c", code, str(root() / "whisper-gpu"), GPU_REPO], 3600)


def _job(sid: str, name: str, fn) -> None:
    """A setup is listed with its time and a Stop while it runs (app/cancel.py job())."""
    from . import cancel
    with cancel.job(sid, name):
        fn()


def _install_dictation() -> None:
    def step(s, p):
        _dstate.update(step=s, progress=round(max(0.0, min(1.0, p)), 3))
    try:
        root().mkdir(parents=True, exist_ok=True)
        if not _python().exists():
            _make_env(step)
        if apple_gpu():
            _pip(GPU_PACKAGES, step, "Installing the listening software", 0.1)
            _pip(GPU_NEEDS, step, "Installing the listening software", 0.15)
            step(f"Downloading the dictation model (about {GPU_SIZE_MB} MB)", 0.35)
            _fetch_gpu_model()
            (root() / ".ok-dictate-gpu").write_text(time.strftime("%Y-%m-%d"), encoding="utf-8")
        else:
            if not whisper_software():
                _pip(HEAR_PACKAGES + ["soundfile==0.14.0"], step, "Installing the listening software", 0.15)
                (root() / ".ok-whisper").write_text(time.strftime("%Y-%m-%d"), encoding="utf-8")
            step("Downloading the dictation model (about 480 MB)", 0.35)
            _fetch_whisper(DICTATE_MODEL)
            (root() / ".ok-dictate").write_text(time.strftime("%Y-%m-%d"), encoding="utf-8")
        worker.stop()  # the next phrase starts a worker that knows the new model
        _dstate.update(state="ready", progress=1.0, step="", error="")
    except subprocess.CalledProcessError as e:
        msg = (e.stderr or b"").decode("utf-8", "replace").strip().splitlines()[-1:] or [str(e)]
        _dstate.update(state="error", error="Couldn't set up dictation: " + msg[0][:200], step="")
    except Exception as e:
        _dstate.update(state="error", error=str(e)[:300] or e.__class__.__name__, step="")


def _install() -> None:
    try:
        d = root()
        d.mkdir(parents=True, exist_ok=True)
        if not _python().exists():
            _make_env(_step)
        if not (d / ".ok").exists():  # the voice's software (an environment made for dictation alone lacks it)
            _pip(PACKAGES, _step, "Installing the voice’s software", 0.06)
        # hearing (an older setup could only speak): Whisper's software, added to the same environment
        if not (d / ".ok-hear").exists():
            _step("Installing the listening software", 0.08)
            from . import netgate
            netgate.check("the listening software")
            _sub(_pip_command(HEAR_PACKAGES), 1200)
            (d / ".ok-whisper").write_text(time.strftime("%Y-%m-%d"), encoding="utf-8")
        total = sum(s for _, s in FILES.values())
        done = 0
        for name, (sha, size) in FILES.items():
            p = d / name
            if p.exists() and p.stat().st_size == size:
                done += size
                continue
            _step("Downloading the voice", 0.1 + 0.88 * done / total)
            part = p.with_suffix(p.suffix + ".part")
            h = hashlib.sha256()
            from . import netgate
            netgate.check("the voice download")
            req = urllib.request.Request(MODEL_BASE + name, headers={"User-Agent": "research_brain voice setup"})
            # certifi's certificates (app/urlfetch.py): a new Windows PC's own store lacks some roots, and the
            # download failed with CERTIFICATE_VERIFY_FAILED there
            from .urlfetch import _tls_context
            with urllib.request.urlopen(req, timeout=60, context=_tls_context()) as r, open(part, "wb") as f:
                while True:
                    chunk = r.read(1 << 20)
                    _stopped()
                    if not chunk:
                        break
                    f.write(chunk)
                    h.update(chunk)
                    done += len(chunk)
                    _step("Downloading the voice", 0.1 + 0.88 * done / total)
            if h.hexdigest() != sha:
                part.unlink(missing_ok=True)
                raise RuntimeError(f"{name} didn't download correctly (its checksum doesn't match). Try again.")
            from . import fsio as _fsio  # Windows: retried while a scanner or sync client holds the file
            _fsio.replace(part, p)
        (d / ".ok").write_text(time.strftime("%Y-%m-%d"), encoding="utf-8")
        if not (d / ".ok-hear").exists() or not (d / "whisper").is_dir():
            _step("Downloading the listening model", 0.97)
            code = ("import sys; from faster_whisper import WhisperModel; "
                    f"WhisperModel({WHISPER_MODEL!r}, device='cpu', compute_type='int8', download_root=sys.argv[1])")
            _sub([str(_python()), "-c", code, str(d / "whisper")], 1800)
            (d / ".ok-hear").write_text(time.strftime("%Y-%m-%d"), encoding="utf-8")
        _state.update(state="ready", progress=1.0, step="", error="")
    except subprocess.CalledProcessError as e:
        msg = (e.stderr or b"").decode("utf-8", "replace").strip().splitlines()[-1:] or [str(e)]
        _state.update(state="error", error="Couldn't install the voice’s software: " + msg[0][:200], step="")
    except Exception as e:
        _state.update(state="error", error=str(e)[:300] or e.__class__.__name__, step="")


# ---------------------------------------------------------------- speaking
class _Worker:
    def __init__(self):
        self.proc = None
        self.lock = threading.Lock()
        self.n = 0

    def _start(self):
        script = Path(__file__).with_name("voice_worker.py")
        self.proc = subprocess.Popen([str(_python()), str(script), str(root() / "kokoro-v1.0.onnx"),
                                      str(root() / "voices-v1.0.bin")],
                                     stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                     text=True, encoding="utf-8", errors="replace", bufsize=1,
                                     creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        first = self.proc.stdout.readline()
        if not first or not json.loads(first).get("ready"):
            self.stop()
            raise RuntimeError("The voice didn't start")

    def speak(self, text: str, voice: str, speed: float = 1.0) -> bytes:
        with self.lock:
            if self.proc is None or self.proc.poll() is not None:
                self._start()
            self.n += 1
            out = Path(tempfile.gettempdir()) / f"rb-voice-{os.getpid()}-{self.n}.wav"
            req = {"id": str(self.n), "text": text, "voice": voice, "speed": speed, "out": str(out)}
            try:
                self.proc.stdin.write(json.dumps(req) + "\n")
                self.proc.stdin.flush()
                line = self.proc.stdout.readline()
            except (BrokenPipeError, OSError):
                self.stop()
                raise RuntimeError("The voice stopped. Try again.")
            if not line:
                self.stop()
                raise RuntimeError("The voice stopped. Try again.")
            ans = json.loads(line)
            if not ans.get("ok"):
                raise RuntimeError(ans.get("error") or "The voice couldn't say that")
            try:
                return out.read_bytes()
            finally:
                out.unlink(missing_ok=True)

    def hear(self, wav: bytes, model: str = WHISPER_MODEL, prompt: str = "", accurate: bool = False) -> str:
        with self.lock:
            if self.proc is None or self.proc.poll() is not None:
                self._start()
            self.n += 1
            src = Path(tempfile.gettempdir()) / f"rb-hear-{os.getpid()}-{self.n}.wav"
            src.write_bytes(wav)
            try:
                self.proc.stdin.write(json.dumps(stt_request(str(self.n), str(src), model, prompt, accurate)) + "\n")
                self.proc.stdin.flush()
                line = self.proc.stdout.readline()
            except (BrokenPipeError, OSError):
                self.stop()
                raise RuntimeError("The voice stopped. Try again.")
            finally:
                src.unlink(missing_ok=True)
            if not line:
                self.stop()
                raise RuntimeError("The voice stopped. Try again.")
            ans = json.loads(line)
            if not ans.get("ok"):
                raise RuntimeError(ans.get("error") or "Couldn't make out what was said")
            return ans.get("text") or ""

    def stop(self):
        p, self.proc = self.proc, None
        if p is not None and p.poll() is None:
            p.kill()


worker = _Worker()


def stt_request(rid: str, wav_path: str, model: str = WHISPER_MODEL, prompt: str = "", accurate: bool = False) -> dict:
    """One transcription request for the worker. Voice mode: fast (greedy, no prompt). Dictation (accurate):
    beam search, Whisper's voice activity filter, and the prompt (library words, then the text it continues)."""
    req = {"id": rid, "op": "stt", "wav": wav_path, "whisper": str(root() / "whisper"), "model": model}
    if model == GPU_MODEL:
        req["gpu"] = str(root() / "whisper-gpu")
    if accurate:
        req.update(beam=5, vad=True, condition=True, prompt=str(prompt or "")[:1000])
    return req


def hear(wav: bytes, purpose: str = "voice", prompt: str = "") -> str:
    """What was said in a short recording (WAV, 16 kHz mono from the page), transcribed on this computer.
    purpose="dictate": with dictation's model (small.en once set up, else base.en) and its careful decoding."""
    if purpose == "dictate":
        model = dictate_model()
        if not model:
            raise RuntimeError("Dictation isn't set up yet")
        if not wav or len(wav) < 1000:
            return ""
        return worker.hear(wav, model, prompt, accurate=True)
    if not hear_ready():
        raise RuntimeError("Listening isn't set up yet")
    if not wav or len(wav) < 1000:
        return ""
    return worker.hear(wav)


def speak(text: str, voice: str | None = None, speed: float = 1.0) -> bytes:
    """WAV audio of the text in the natural voice. Raises RuntimeError when it isn't set up or fails."""
    if not ready():
        raise RuntimeError("The natural voice isn't set up yet")
    text = " ".join(str(text or "").split())[:2000]
    if not text:
        raise RuntimeError("Nothing to say")
    v = voice if voice in VOICES else chosen_voice()
    if v not in VOICES:  # a built-in voice is chosen but the natural one was asked for: same kind of voice
        v = "am_michael" if gender(v) == "male" else DEFAULT_VOICE
    return worker.speak(text, v, max(0.6, min(1.6, float(speed or 1.0))))


def warm_dictation() -> None:
    """Load dictation's model in the background as the microphone opens: the large model takes about ten seconds
    to load, and the first phrase waited that long. Half a second of silence is transcribed, to nothing."""
    if not gpu_ready():
        return
    import io
    import wave
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(16000)
        w.writeframes(b"\0\0" * 8000)

    def go():
        try:
            worker.hear(buf.getvalue(), GPU_MODEL, "", accurate=True)
        except Exception as e:
            print(f"[research_brain] dictation warm-up: {e!r}")
    threading.Thread(target=go, daemon=True, name="rb-dictation-warm").start()


def warm() -> None:
    """Load the model in the background (Voice mode calls this as it opens, so the first answer isn't slow)."""
    if not ready():
        return

    def go():
        try:
            with worker.lock:
                if worker.proc is None or worker.proc.poll() is not None:
                    worker._start()
                worker.proc.stdin.write(json.dumps({"id": "warm", "op": "load"}) + "\n")  # the voice loads now,
                worker.proc.stdin.flush()                                               # not at the first sentence
                worker.proc.stdout.readline()
        except Exception as e:
            print(f"[research_brain] voice warm-up: {e!r}")
    threading.Thread(target=go, daemon=True, name="rb-voice-warm").start()
