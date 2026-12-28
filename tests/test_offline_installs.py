"""With Offline on, no setup or update starts a program that downloads (app/netgate.py). The programs here are stand-ins
that write down that they ran."""
import re
import zipfile
from types import SimpleNamespace

import pytest


@pytest.fixture()
def started(tmp_path, monkeypatch):
    """The commands that were started and the addresses that were asked, with Offline on."""
    monkeypatch.setenv("RB_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("RB_VOICE_DIR", str(tmp_path / "voice"))
    monkeypatch.setenv("RB_OFFLINE", "1")
    ran = []

    class Popen:
        returncode, pid = 0, 0

        def __init__(self, cmd, **kw):
            ran.append(cmd)

        def communicate(self, timeout=None):
            return b"", b""
    from research_brain import voice
    monkeypatch.setattr(voice, "subprocess", SimpleNamespace(**{**vars(voice.subprocess), "Popen": Popen}))

    def urlopen(req, **kw):
        ran.append(req.full_url)
        raise OSError("no request leaves a test")
    monkeypatch.setattr(voice.urllib.request, "urlopen", urlopen)
    return ran


@pytest.mark.parametrize("have", [[], [".ok-whisper", ".ok-hear", ".ok"]], ids=["nothing here yet", "software here"])
@pytest.mark.parametrize("gpu", [True, False], ids=["graphics chip", "processor"])
@pytest.mark.parametrize("part", ["_install", "_install_dictation"])
def test_no_voice_setup_step_starts(started, monkeypatch, have, gpu, part):
    from research_brain import netgate, voice
    monkeypatch.setattr(voice, "apple_gpu", lambda: gpu)
    if have:
        voice._python().parent.mkdir(parents=True)
        voice._python().write_text("")
        for f in have:
            (voice.root() / f).write_text("x")
    getattr(voice, part)()
    state = voice._state if part == "_install" else voice._dstate
    assert started == []
    assert state["state"] == "error" and netgate.MESSAGE[:-1] in state["error"]


def test_an_update_from_a_folder_downloads_no_software(tmp_path, monkeypatch):
    from research_brain import netgate, slots, updates
    monkeypatch.setenv("RB_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("RB_OFFLINE", "1")
    ran = []
    monkeypatch.setattr(slots, "_run", lambda cmd, **kw: ran.append(cmd) or SimpleNamespace(returncode=1, stdout="", stderr=""))
    whl = tmp_path / "research_brain-9.9.9-py3-none-any.whl"
    with zipfile.ZipFile(whl, "w") as z:
        z.writestr("research_brain/__init__.py", "")
        z.writestr("research_brain-9.9.9.dist-info/METADATA", "Name: research-brain\nVersion: 9.9.9\nRequires-Dist: requests\n")
    with pytest.raises(updates.UpdateError, match=re.escape(netgate.MESSAGE)):
        updates.stage({"wheel": str(whl), "version": "9.9.9"})
    assert ran == []


def test_opencode_fetches_no_model_list(tmp_path, monkeypatch):
    from research_brain import agents
    oc = agents.get("opencode")
    env = lambda: oc.command("opencode", "hello", "", None, tmp_path).env  # noqa: E731
    monkeypatch.setenv("RB_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.delenv("RB_OFFLINE", raising=False)
    assert "OPENCODE_DISABLE_MODELS_FETCH" not in env()
    monkeypatch.setenv("RB_OFFLINE", "1")
    assert env()["OPENCODE_DISABLE_MODELS_FETCH"] == "1"
