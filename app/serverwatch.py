"""Is research brain still there? For the desktop windows' watchdogs (app/macwindow.py, app/winwindow.py).

A server that doesn't answer /api/status within the timeout may only be busy: a long piece of work holding Python's
GIL (once a privacy check on a pasted DNA sequence) leaves the listening socket open while no request is answered.
Restarting then failed ("port already in use") and closed the window, or reloaded the page and lost the answer
being written. So the window treats research brain as gone only when its port no longer accepts a connection."""
from __future__ import annotations

import socket
from urllib.parse import urlsplit


def port_open(url: str, timeout: float = 0.5) -> bool:
    """True while something accepts connections on the server's port (the kernel accepts them for a busy server)."""
    try:
        parts = urlsplit(url)
        host, port = parts.hostname or "127.0.0.1", parts.port
    except ValueError:
        return False
    if not port:
        return False
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(timeout)
        try:
            return sock.connect_ex((host, port)) == 0
        except OSError:
            return False


def gone(url: str, answered: bool) -> bool:
    """research brain stopped (start it again and reload): it didn't answer and its port is closed. Busy is not gone."""
    return not answered and not port_open(url)
