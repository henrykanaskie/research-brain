"""The model that compares notes (app/embed.py) is downloaded once, by a program of its own, and never with Offline on.
In the app itself the model library works from the files here only: it would otherwise ask its site something at every
start, and it reads its own offline switch only when it is imported."""
import sys

import pytest

LIBRARY = '''
import os, pathlib
import numpy as np
OFFLINE = os.environ.get("HF_HUB_OFFLINE") == "1"   # read once, at import, as huggingface_hub does
HERE = pathlib.Path(__file__).parent

class SentenceTransformer:
    def __init__(self, name, **kw):
        have = (HERE / "model").exists()
        if not OFFLINE:
            with open(HERE / "asked", "a") as f: f.write("x")
            (HERE / "model").touch()
        elif not have:
            raise OSError("not on this computer")
    def encode(self, chunks, **kw):
        return np.ones((len(chunks), 4), dtype=np.float32)
'''


@pytest.fixture()
def hub(tmp_path, monkeypatch):
    """A stand-in for sentence-transformers. Its `asked` file grows with each load that could reach its site."""
    d = tmp_path / "lib"
    d.mkdir()
    (d / "sentence_transformers.py").write_text(LIBRARY)
    monkeypatch.setenv("RB_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("PYTHONPATH", str(d))
    monkeypatch.syspath_prepend(str(d))
    monkeypatch.setenv("RB_EMBEDDER", "auto")
    monkeypatch.delenv("HF_HUB_OFFLINE", raising=False)
    monkeypatch.delenv("RB_OFFLINE", raising=False)
    yield d
    sys.modules.pop("sentence_transformers", None)


def _compare(d, name):
    """The app started afresh: which comparison it used."""
    from research_brain import embed
    sys.modules.pop("sentence_transformers", None)
    (d / name).mkdir()
    e = embed.Embedder(d / name)
    ids, m = e.matrix({"a": "Hall thruster plume", "b": "Ion beam divergence"})
    assert ids == ["a", "b"] and len(m) == 2
    return e.kind.split(":")[0]


def _asked(d):
    return len((d / "asked").read_text()) if (d / "asked").exists() else 0


def test_offline_never_contacts_the_model_site(hub, monkeypatch):
    monkeypatch.setenv("RB_OFFLINE", "1")
    assert _compare(hub, "1") == "tfidf" and _asked(hub) == 0  # no model here: the built-in comparison
    (hub / "model").touch()
    assert _compare(hub, "2") == "sentence-transformers" and _asked(hub) == 0


def test_the_voice_worker_asks_no_model_site(monkeypatch):
    from research_brain import voice
    seen = {}

    class Popen:
        def __init__(self, cmd, **kw):
            import io
            seen.update(kw)
            self.stdout = io.StringIO('{"ready": true}\n')
    monkeypatch.delenv("HF_HUB_OFFLINE", raising=False)
    monkeypatch.setattr(voice.subprocess, "Popen", Popen)
    type(voice.worker)()._start()
    assert (seen.get("env") or {}).get("HF_HUB_OFFLINE") == "1"


def test_the_model_site_is_asked_once(hub):
    assert _compare(hub, "1") == "sentence-transformers" and _asked(hub) == 1
    assert _compare(hub, "2") == "sentence-transformers" and _asked(hub) == 1
