"""Settings saved from many requests at once keep every update (requests run on a thread pool)."""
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
