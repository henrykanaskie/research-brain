"""Dictation with Whisper on this computer (app/voice.py, app/voice_worker.py, POST /api/voice/stt?purpose=dictate):
its prompt (library words, then the text it continues), setting it up without the voice, which model it uses,
the worker's request, and the endpoint. Nothing here downloads a model or starts the worker.
"""
from __future__ import annotations

import io
import json
import struct
import sys
import wave

import pytest

from rb_app import load_server


@pytest.fixture()
def voice(tmp_path, monkeypatch):
    monkeypatch.setenv("RB_VOICE_DIR", str(tmp_path / "voice"))
    from research_brain import voice as v
    v._state.update(state="", progress=0.0, error="", step="")
    v._dstate.update(state="", progress=0.0, error="", step="")
    monkeypatch.setattr(v, "apple_gpu", lambda: False)  # (the tests below that are about a Mac's graphics chip say so)
    return v


def _env(v, *markers, kokoro=False):
    """A fake voice folder: the environment's python, these marker files, the whisper folder."""
    py = v._python()
    py.parent.mkdir(parents=True, exist_ok=True)
    py.write_text("")
    (v.root() / "whisper").mkdir(exist_ok=True)
    for m in markers:
        (v.root() / m).write_text("x")
    if kokoro:
        for name, (_, size) in v.FILES.items():
            with open(v.root() / name, "wb") as f:
                f.truncate(size)


def test_the_prompt_puts_library_words_first_and_the_text_it_continues_last(voice):
    p = voice.dictation_prompt("We measured the breathing mode near", ["Hall thrusters", "hall thrusters", "Bohm diffusion"])
    assert p == "Terms: Hall thrusters; Bohm diffusion. We measured the breathing mode near"
    assert voice.dictation_prompt("", []) == ""
    assert voice.dictation_prompt("  just   this ", []) == "just this"
    # capped: the library's part and the text before it
    long = voice.dictation_prompt("word " * 200, [f"Title number {i} about plasma" for i in range(200)])
    head, _, tail = long.partition(". ")
    assert len(head) <= voice.PROMPT_VOCAB_CHARS + 10 and len(tail) <= voice.PROMPT_BEFORE_CHARS
    assert not tail.startswith("ord")  # cut at a word, not inside one


def test_dictation_sets_up_without_the_voice_and_picks_its_model(voice):
    assert voice.dictate_model() == "" and voice.dictation_status()["state"] == "missing"
    assert voice.status()["dictation"]["size_mb"] == voice.DICTATE_SIZE_MB  # nothing yet: the environment too
    _env(voice, ".ok-whisper")
    assert voice.whisper_software() and not voice.dictate_ready() and not voice.ready()
    assert voice.dictation_status()["size_mb"] == 480  # only the model left to fetch
    (voice.root() / ".ok-dictate").write_text("x")
    assert voice.dictate_ready() and voice.dictate_model() == "small.en"
    assert voice.dictation_status().items() >= {"state": "ready", "model": "small.en"}.items()
    assert not voice.hear_ready()  # voice mode still needs the voice and its own hearing


def test_without_accurate_dictation_it_uses_voice_modes_model(voice):
    _env(voice, ".ok", ".ok-hear", kokoro=True)
    assert voice.ready() and voice.hear_ready() and not voice.dictate_ready()
    assert voice.whisper_software()  # an older setup (".ok-hear" only) counts as having Whisper's software
    assert voice.dictate_model() == "base.en"


def test_install_dictation_runs_only_the_listening_steps(voice, monkeypatch):
    calls = []
    monkeypatch.setattr(voice, "_make_env", lambda step: (calls.append("env"), _env(voice)))
    monkeypatch.setattr(voice, "_pip", lambda pk, step, label, p: calls.append(("pip", tuple(pk))))
    monkeypatch.setattr(voice, "_fetch_whisper", lambda model: calls.append(("fetch", model)))
    voice._install_dictation()
    assert calls[0] == "env" and calls[2] == ("fetch", "small.en")
    assert any(p.startswith("faster-whisper") for p in calls[1][1]) and not any("kokoro" in p for p in calls[1][1])
    assert voice.dictate_ready() and voice._dstate["state"] == "ready"
    assert not (voice.root() / ".ok").exists()  # the voice isn't set up by it
    calls.clear()
    voice._install_dictation()  # again: the software is there, only the model is checked
    assert calls == [("fetch", "small.en")]


def test_the_worker_request_is_fast_for_voice_mode_and_careful_for_dictation(voice):
    fast = voice.stt_request("1", "/tmp/a.wav")
    assert fast["model"] == "base.en" and "beam" not in fast and "prompt" not in fast
    slow = voice.stt_request("2", "/tmp/a.wav", "small.en", "Terms: Hall thrusters. the", accurate=True)
    assert slow.items() >= {"model": "small.en", "beam": 5, "vad": True, "condition": True, "prompt": "Terms: Hall thrusters. the"}.items()
    assert json.loads(json.dumps(slow)) == slow


def test_hear_routes_dictation_to_its_model(voice, monkeypatch):
    seen = []
    monkeypatch.setattr(voice.worker, "hear", lambda wav, model="base.en", prompt="", accurate=False: seen.append((model, prompt, accurate)) or "hi")
    with pytest.raises(RuntimeError, match="isn't set up"):
        voice.hear(b"x" * 2000, "dictate")
    _env(voice, ".ok-whisper", ".ok-dictate")
    assert voice.hear(b"x" * 2000, "dictate", "Terms: x.") == "hi"
    assert seen == [("small.en", "Terms: x.", True)]
    assert voice.hear(b"x" * 10, "dictate") == ""  # too short to be speech
    with pytest.raises(RuntimeError):  # voice mode still needs its own setup
        voice.hear(b"x" * 2000)


def _wav() -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(16000)
        w.writeframes(struct.pack("<h", 0) * 16000)
    return buf.getvalue()


def test_the_endpoint_prompts_with_the_library_and_the_box(tmp_path, monkeypatch):
    server = load_server(monkeypatch, tmp_path)
    from fastapi.testclient import TestClient
    c = TestClient(server.app)
    assert c.post("/api/notes", json={"type": "paper", "title": "Breathing mode in Hall thrusters"}).status_code in (200, 201)
    from research_brain import voice as v
    got = {}
    monkeypatch.setattr(v, "hear", lambda wav, purpose="voice", prompt="": got.update(purpose=purpose, prompt=prompt, n=len(wav)) or "the Bohm criterion")
    r = c.post("/api/voice/stt?purpose=dictate&before=" + "we%20derived", content=_wav(), headers={"Content-Type": "audio/wav"})
    assert r.status_code == 200 and r.json() == {"text": "the Bohm criterion"}
    assert got["purpose"] == "dictate" and "Breathing mode in Hall thrusters" in got["prompt"] and got["prompt"].endswith("we derived")
    r = c.post("/api/voice/stt", content=_wav(), headers={"Content-Type": "audio/wav"})
    assert r.status_code == 200 and got["purpose"] == "voice" and got["prompt"] == ""
    monkeypatch.setattr(v, "hear", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("Dictation isn't set up yet")))
    assert c.post("/api/voice/stt?purpose=dictate", content=_wav(), headers={"Content-Type": "audio/wav"}).status_code == 409
    assert c.post("/api/voice/install?part=nonsense").status_code == 400
    st = c.get("/api/voice").json()["neural"]["dictation"]
    assert st["state"] in ("missing", "ready") and "size_mb" in st


@pytest.mark.skipif(sys.platform == "win32", reason="runs the worker script with this Python")
def test_the_worker_starts_without_the_voice_installed(tmp_path):
    """A dictation-only setup has no kokoro_onnx: the worker must still start and answer."""
    import subprocess
    from pathlib import Path
    script = Path(__file__).resolve().parents[1] / "src" / "research_brain" / "voice_worker.py"
    try:
        import soundfile  # noqa: F401
    except ImportError:
        pytest.skip("soundfile is not installed here")
    p = subprocess.run([sys.executable, str(script), str(tmp_path / "none.onnx"), str(tmp_path / "none.bin")],
                       input=json.dumps({"id": "1", "op": "stt", "wav": str(tmp_path / "missing.wav"), "whisper": str(tmp_path)}) + "\n",
                       capture_output=True, text=True, timeout=60)
    lines = [json.loads(x) for x in p.stdout.splitlines()]
    assert lines[0] == {"ready": True}
    assert lines[1]["id"] == "1" and lines[1]["ok"] is False  # no model here: an error answer, not a crash


def test_the_voice_asks_no_site_when_it_starts(monkeypatch):
    from research_brain import voice
    seen = {}

    def started(cmd, **kw):
        seen.update(kw)
        raise OSError("not in a test")
    monkeypatch.setattr(voice.subprocess, "Popen", started)
    with pytest.raises(OSError):
        voice._Worker()._start()
    assert seen["env"]["HF_HUB_OFFLINE"] == "1"


def test_what_the_voice_packages_need_is_pinned_in_time(monkeypatch, tmp_path):
    """The four packages are exact versions, and what they bring along is nothing published after NOT_NEWER: with uv,
    and with a pip that can; an older pip installs as before."""
    import re
    import types
    from research_brain import voice
    assert all(re.fullmatch(r"[a-z-]+==[\d.]+", p) for p in voice.PACKAGES + voice.HEAR_PACKAGES)
    assert re.fullmatch(r"20\d\d-\d\d-\d\dT00:00:00Z", voice.NOT_NEWER)
    monkeypatch.setattr(voice, "_python", lambda: tmp_path / "env" / "python")
    uv = tmp_path / "uv"
    uv.write_text("")
    monkeypatch.setattr(voice, "_uv", lambda: str(uv))
    cmd = voice._pip_command(voice.PACKAGES)
    assert cmd[:3] == [str(uv), "pip", "install"] and cmd[cmd.index("--exclude-newer") + 1] == voice.NOT_NEWER and cmd[-2:] == voice.PACKAGES
    monkeypatch.setattr(voice, "_uv", lambda: str(tmp_path / "no-uv"))
    for helptext, pinned in (("  --uploaded-prior-to <datetime>", True), ("  --pre", False)):
        monkeypatch.setattr(voice.subprocess, "run", lambda *a, h=helptext, **k: types.SimpleNamespace(stdout=h))
        cmd = voice._pip_command(voice.HEAR_PACKAGES)
        assert cmd[1:4] == ["-m", "pip", "install"] and ("--uploaded-prior-to" in cmd) is pinned and cmd[-2:] == voice.HEAR_PACKAGES


def test_on_apple_silicon_dictation_is_the_large_model_on_the_graphics_chip(voice, monkeypatch):
    """The owner, 2026-12-15: "the speech to text is really extremely bad" (base.en), and of a 1.6 GB model "that is
    too big". On a Mac with Apple silicon accurate dictation is Whisper large-v3-turbo in a 4-bit copy (464 MB), run
    by mlx-whisper without the 570 MB of torch it names and never loads for this."""
    monkeypatch.setattr(voice, "apple_gpu", lambda: True)
    assert voice.dictation_status()["size_mb"] < 1000
    calls = []
    monkeypatch.setattr(voice, "_make_env", lambda step: (calls.append("env"), _env(voice)))
    monkeypatch.setattr(voice, "_pip", lambda pk, step, label, p: calls.append(("pip", tuple(pk))))
    monkeypatch.setattr(voice, "_fetch_gpu_model", lambda: (calls.append("fetch"), (voice.root() / "whisper-gpu").mkdir()))
    monkeypatch.setattr(voice, "_fetch_whisper", lambda model: calls.append(("small", model)))
    voice._install_dictation()
    assert calls[0] == "env" and calls[-1] == "fetch" and not any(c[0] == "small" for c in calls if isinstance(c, tuple))
    pips = [c[1] for c in calls if isinstance(c, tuple) and c[0] == "pip"]
    assert pips[0] == ("mlx-whisper==0.4.3", "--no-deps")           # alone: its torch is never fetched
    assert not any(p.startswith(("torch", "faster-whisper")) for p in pips[1])
    assert all("==" in p for p in pips[1]) and any(p.startswith("mlx==") for p in pips[1])
    assert voice.dictate_ready() and voice.dictate_model() == "large-v3-turbo" and voice._dstate["state"] == "ready"
    req = voice.stt_request("1", "/tmp/a.wav", voice.dictate_model(), "Terms: Hall thrusters.", accurate=True)
    assert req["gpu"] == str(voice.root() / "whisper-gpu") and req["prompt"] == "Terms: Hall thrusters."
    assert "gpu" not in voice.stt_request("2", "/tmp/a.wav")           # voice mode's hearing is as it was


def test_small_en_set_up_before_is_used_on_apple_silicon_until_the_large_model_is(voice, monkeypatch):
    monkeypatch.setattr(voice, "apple_gpu", lambda: True)
    _env(voice, ".ok-whisper", ".ok-dictate")
    assert voice.dictate_model() == "small.en" and not voice.dictate_ready()   # works, and the better one is offered
    (voice.root() / "whisper-gpu").mkdir()
    (voice.root() / ".ok-dictate-gpu").write_text("x")
    assert voice.dictate_ready() and voice.dictate_model() == "large-v3-turbo"


def test_opening_the_microphone_to_dictate_loads_the_model(voice, monkeypatch):
    monkeypatch.setattr(voice, "apple_gpu", lambda: True)
    heard = []
    monkeypatch.setattr(voice.worker, "hear", lambda wav, model="base.en", prompt="", accurate=False: heard.append((len(wav), model)) or "")
    voice.warm_dictation()
    assert heard == []  # not set up: nothing to load
    _env(voice, ".ok-dictate-gpu")
    (voice.root() / "whisper-gpu").mkdir()
    voice.warm_dictation()
    import threading
    for t in threading.enumerate():
        if t.name == "rb-dictation-warm":
            t.join(5)
    assert heard and heard[0][1] == "large-v3-turbo" and heard[0][0] > 15000   # half a second of silence, as a WAV


@pytest.mark.skipif(sys.platform == "win32", reason="a script stands in for the Mac's `say`")
def test_what_is_read_aloud_is_not_on_a_command_line(tmp_path, monkeypatch):
    """The Mac's `say` gets the text on stdin: a command line can be read by every account on the computer."""
    from fastapi.testclient import TestClient
    out = tmp_path / "said.json"
    exe = tmp_path / "say"
    exe.write_text(f"#!{sys.executable}\nimport json, sys\n"
                   f"json.dump([sys.argv[1:], sys.stdin.buffer.read().decode('utf-8')], open({str(out)!r}, 'w'))\n")
    exe.chmod(0o755)
    srv = load_server(monkeypatch, tmp_path)
    from research_brain import voice_api
    monkeypatch.setattr(voice_api, "_say_path", lambda: str(exe))
    with TestClient(srv.app) as c:
        assert c.post("/api/voice/say", json={"text": "-v My unpublished  idea: \u00e9lectrons"}).json() == {"ok": True}
    argv, stdin = json.loads(out.read_text())
    assert "unpublished" not in " ".join(argv) and argv[-2:] == ["-f", "-"]
    assert stdin == "-v My unpublished idea: \u00e9lectrons"


def test_recordings_and_speech_wait_in_a_private_folder(voice, tmp_path, monkeypatch):
    """What you said and what is read to you go between the app and its voice worker as files: in a new folder only you
    can open, never under a name another account could guess in a shared one, and gone afterwards, also on an error."""
    import os
    import stat
    import tempfile
    from pathlib import Path
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    seen, answer = [], {"ok": True, "text": "hello"}

    class Proc:
        def poll(self):
            return None

        def write(self, line):
            req = json.loads(line)
            p = Path(req.get("wav") or req["out"])
            assert p.parent.parent == tmp_path and (os.name == "nt" or stat.S_IMODE(p.parent.stat().st_mode) == 0o700)
            assert str(os.getpid()) not in p.parent.name
            seen.append(p.read_bytes() if "wav" in req else p.write_bytes(b"speech"))

        def flush(self):
            pass

        def readline(self):
            return json.dumps(answer)
    p = Proc()
    p.stdin = p.stdout = p
    w = voice._Worker()
    w.proc = p
    assert w.hear(b"recording") == "hello" and seen == [b"recording"]
    assert w.speak("Hi", "af_heart") == b"speech"
    answer.update(ok=False, error="no")
    for call in (lambda: w.hear(b"recording"), lambda: w.speak("Hi", "af_heart")):
        with pytest.raises(RuntimeError, match="no"):
            call()
    assert not list(tmp_path.glob("rb-*"))


def test_a_voice_file_that_is_not_the_one_expected_is_not_kept(voice, monkeypatch):
    """What was downloaded is held to the SHA-256 in the app: another file stops the setup and leaves nothing."""
    import hashlib
    import io
    _env(voice, ".ok-hear", ".ok-whisper", ".ok-speak")
    monkeypatch.setattr(voice, "_sub", lambda *a, **k: None)
    monkeypatch.setattr(voice.urllib.request, "urlopen", lambda *a, **k: io.BytesIO(b"a voice"))
    monkeypatch.setattr(voice, "FILES", {"voices-v1.0.bin": (hashlib.sha256(b"another file").hexdigest(), 7)})
    voice._install()
    assert voice._state["state"] == "error" and "checksum" in voice._state["error"]
    assert not list(voice.root().glob("voices*")) and not (voice.root() / ".ok").exists()
    monkeypatch.setattr(voice, "FILES", {"voices-v1.0.bin": (hashlib.sha256(b"a voice").hexdigest(), 7)})
    voice._install()
    assert (voice.root() / "voices-v1.0.bin").read_bytes() == b"a voice" and (voice.root() / ".ok").exists(), voice._state
