"""What an error looks like in the server log (app.log): its kind and where it happened, never its own text.

    why(e)   "FetchError (502) at urlfetch.py:58, paperlink.py:183", "FileNotFoundError (No such file or directory) at ..."

An error's text often repeats what it was about: the query or link you typed, a file or region name, the title of a
private note. SECURITY.md says none of that is logged, so every line of the log about an error says why(e) instead.
"""
from __future__ import annotations

import os
import traceback
from pathlib import Path

HERE = Path(__file__).resolve().parent


def why(e: BaseException) -> str:
    out = type(e).__name__
    status = getattr(e, "status_code", None) or getattr(e, "status", None)  # HTTPException, urlfetch.FetchError
    if isinstance(e, OSError) and e.errno:
        out += f" ({os.strerror(e.errno)})"
    elif isinstance(status, int):
        out += f" ({status})"
    ours = [f for f in traceback.extract_tb(e.__traceback__) if Path(f.filename).resolve().is_relative_to(HERE)]
    if ours:  # the innermost of this app's own calls first
        out += " at " + ", ".join(f"{Path(f.filename).name}:{f.lineno}" for f in reversed(ours[-3:]))
    return out
