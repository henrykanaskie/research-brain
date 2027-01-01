"""Which ports a `research-brain serve` of this data folder is at work on, also while its server is still starting or is
started again (the library switched), when nothing answers there yet. Each holds a lock on the file serving/<port> in the
data folder for as long as it lives, and the system lets go of it however it ends, so nothing is ever out of date."""
from __future__ import annotations

import contextlib
import os
import time

from . import paths


def _lock(fh) -> bool:
    """Take the file's lock now, without waiting; False when somebody has it. Another OSError: no locks on this drive."""
    try:
        if os.name == "nt":
            import msvcrt
            msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return True
    except (BlockingIOError, PermissionError):
        return False


@contextlib.contextmanager
def on(port: int):
    """Held by `serve` while it works on this port. Never keeps it from starting."""
    fh = None
    try:
        folder = paths.user_data_dir() / "serving"
        folder.mkdir(parents=True, exist_ok=True)
        fh = open(folder / str(port), "ab")
        for _ in range(20):  # (somebody may be looking, for an instant)
            if _lock(fh):
                break
            time.sleep(0.05)
    except OSError:
        pass
    try:
        yield
    finally:
        if fh is not None:
            fh.close()


def ports() -> list[int]:
    """The ports one is at work on now."""
    found = []
    with contextlib.suppress(OSError):
        for f in (paths.user_data_dir() / "serving").iterdir():
            with contextlib.suppress(OSError):
                if f.name.isascii() and f.name.isdigit():
                    with open(f, "ab") as fh:
                        if not _lock(fh):
                            found.append(int(f.name))
    return sorted(found)
