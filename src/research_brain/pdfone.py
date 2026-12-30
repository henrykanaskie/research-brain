"""PDFium, one thread at a time.

PDFium (pypdfium2) can't be used by two threads at once, not even for two different files: the process dies, and with it
the server and every answer being written. It happened when two questions about a paper were asked at the same moment. So
whatever opens a PDF inside the app's own process does it alone, from opening the file to closing it. The child processes
that read PDFs (app/pdftext.py run_limited) have one thread each and need no turn.
"""
from __future__ import annotations

import functools
import threading

TURN = threading.RLock()  # (one such function calls another)


def alone(fn):
    @functools.wraps(fn)
    def waits(*args, **kwargs):
        with TURN:
            return fn(*args, **kwargs)
    return waits
