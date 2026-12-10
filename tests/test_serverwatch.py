"""The desktop windows restart research brain only when it is gone, never while it is busy (app/serverwatch.py)."""
import socket
from pathlib import Path

from research_brain import serverwatch

ROOT = Path(__file__).resolve().parent.parent


def test_a_busy_server_is_not_gone():
    # listening but answering nothing (a long check holding the GIL): the kernel still accepts connections
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        s.listen(5)
        url = f"http://127.0.0.1:{s.getsockname()[1]}"
        assert serverwatch.port_open(url)
        assert not serverwatch.gone(url, answered=False)
        assert not serverwatch.gone(url, answered=True)


def test_a_stopped_server_is_gone():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    url = f"http://127.0.0.1:{port}"  # closed again: nothing listens
    assert not serverwatch.port_open(url)
    assert serverwatch.gone(url, answered=False)


def test_both_windows_check_before_restarting_or_reloading():
    for name in ("winwindow.py", "macwindow.py"):
        src = (ROOT / "src" / "research_brain" / name).read_text(encoding="utf-8")
        loop = src[src.index("misses, "):]  # the watcher: misses and what else it keeps, then its loop
        assert loop.index("serverwatch.gone(url") < loop.index("misses += 1") < loop.index("start()"), name
