"""Settings saved from many requests at once keep every update (requests run on a thread pool)."""
from pathlib import Path
import threading

from research_brain import paths


def test_concurrent_saves_lose_nothing(tmp_path, monkeypatch):
    monkeypatch.setenv("RB_DATA_DIR", str(tmp_path))
    n = 40
    start = threading.Barrier(n)

    def one(i):
        start.wait()
        paths.save_settings({f"k{i}": i})

    ts = [threading.Thread(target=one, args=(i,)) for i in range(n)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    got = paths.load_settings()
    assert all(got.get(f"k{i}") == i for i in range(n)), sorted(k for k in got if k.startswith("k"))


def test_two_programs_saving_settings_at_once_lose_nothing(tmp_path, monkeypatch):
    """The app and the `research-brain` command are two programs with one settings.json, and each had its own lock
    in memory: both read the file, then the later write put back the other's old value. (The tests met it as a
    saved lookup key that was gone a moment later: each test imports the app again, and a thread left from the
    test before saved through the copy it was started with.) Two copies of the module stand in for two programs."""
    import importlib.util
    import sys
    monkeypatch.setenv("RB_DATA_DIR", str(tmp_path))
    src = Path(__file__).resolve().parents[1] / "src" / "research_brain" / "paths.py"

    def copy(name):
        spec = importlib.util.spec_from_file_location(name, src)
        m = importlib.util.module_from_spec(spec)
        monkeypatch.setitem(sys.modules, name, m)   # (its dataclasses look themselves up there)
        spec.loader.exec_module(m)
        return m
    one, two = copy("research_brain.paths_one"), copy("research_brain.paths_two")   # (in the package: they import from it)
    assert one._SETTINGS_LOCK is not two._SETTINGS_LOCK
    n = 150

    def run(mod, tag):
        for i in range(n):
            mod.save_settings({f"{tag}{i}": i})
    ts = [threading.Thread(target=run, args=(one, "a")), threading.Thread(target=run, args=(two, "b"))]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    got = one.load_settings()
    assert len(got) == 2 * n, f"{2 * n - len(got)} saved settings were lost"
    # a save inside a save (the same thread) does not wait for itself
    with one.settings_writer():
        one.save_settings({"inner": 1})
    assert one.load_settings()["inner"] == 1
