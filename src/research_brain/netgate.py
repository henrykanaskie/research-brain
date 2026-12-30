"""One gate for every request research brain itself sends to the internet.

    offline()        Offline is on (Settings > Permissions, settings.json "offline": true; or RB_OFFLINE=1)
    allowed()        research brain may send a request out now
    lookups_on()     online paper lookups are on: allowed(), and RB_METADATA is not 0 (the older off switch, for the
                     lookups and nothing else, which app/metadata.enabled() answers with)
    no_lookups()     why they are off, for an error message
    check(what)      raises Offline (an OSError) when it may not; callers that have their own error type raise
                     that with MESSAGE instead
    status()         {"offline", "env", "covers", "not_covered"} for Settings

Every caller checks here first, right before the request leaves: Semantic Scholar (app/scholar.py), OpenAlex
(app/openalex.py, app/scout.py), arXiv (app/scout.py), Unpaywall and PDF downloads (app/acquire.py,
app/deepsearch.py, POST /api/import/url), Crossref, DataCite, PubMed, Open Library, OSTI, NTRS and doi.org
(app/metadata.py), the paper search in place of web search (app/litsearch.py: OpenAlex, arXiv, Crossref),
publisher pages (app/paperlink.py), update checks and downloads (app/updates.py), the voice,
Python and embedding model downloads (app/voice.py, app/pyrun.py, app/embed.py), installing Manim and LaTeX
(app/manim_api.py), asking Antigravity's program for the plan's usage and the sign-in, which asks Google
(app/planlimits.py, app/agents/antigravity.py), and the network of the pages an AI made (app/pages_api.py).
With Offline on none of them is sent, and what needed it says so or goes on with what is on this computer.

NOT covered, on purpose: the AI you chose in Settings (Claude, another provider, or a model on this computer).
Questions you ask still go to it, and a web search you allowed is done by that AI's own service. Requests to
this computer itself (the app's own server, Zotero, a local translation server) are not outbound.

The guards in app/urlfetch.py (https, public addresses, allowed hosts) are unchanged and still apply to every
request that is allowed out.
"""
from __future__ import annotations

import os
import threading

MESSAGE = "Offline is on (Settings, Permissions), so research brain sent nothing to the internet."
COVERS = ("Paper lookups: Semantic Scholar, OpenAlex, Crossref, DataCite, arXiv, PubMed, Open Library, OSTI, NTRS",
          "Free copies and PDF downloads: Unpaywall, arXiv, publisher and repository pages, a PDF from a link, OneDrive too",
          "Scout, Find papers, deep research and novelty checks looking for published papers, and the paper search an AI without web search gets",
          "Related papers, references and citation counts",
          "Checking for and downloading updates",
          "Downloading the voice, Python and search models",
          "Installing Manim and LaTeX",
          "Asking Google how much of your Antigravity plan is used and whether you are signed in",
          "Libraries and data that creations load from the internet, if you allowed that")
NOT_COVERED = "The AI you chose in Settings: what you ask it still goes to its service, with any web search it does."


class Offline(OSError):
    """A request was not sent because Offline is on."""

    def __init__(self, what: str = ""):
        super().__init__(MESSAGE if not what else f"{MESSAGE[:-1]} ({what}).")


_lock = threading.Lock()
_seen: tuple | None = None   # (path, mtime_ns, size) of settings.json when it was last read
_value = False


def _setting() -> bool:
    """settings.json "offline", read again only when the file changed (this is asked before every request). On while the
    settings can't be read, or were lost: whether you turned it on is not known then."""
    global _seen, _value
    try:
        from . import paths
        p = paths.settings_path()
        try:
            st = p.stat()
            key = (str(p), st.st_mtime_ns, st.st_size)
        except FileNotFoundError:
            return paths.settings_lost()
        with _lock:
            if key != _seen:
                _value = bool(paths.read_known(p).get("offline"))
                _seen = key
            return _value
    except Exception:
        return True


def env_offline() -> bool:
    return os.environ.get("RB_OFFLINE", "").strip().lower() in ("1", "true", "yes", "on")


def offline() -> bool:
    return env_offline() or _setting()


def allowed() -> bool:
    return not offline()


def lookups_on() -> bool:
    return os.environ.get("RB_METADATA", "1") != "0" and allowed()


def no_lookups() -> str:
    return MESSAGE if offline() else "Online paper lookups are turned off (RB_METADATA=0)."


def check(what: str = "") -> None:
    if offline():
        raise Offline(what)


def set_offline(on: bool) -> dict:
    """Turn Offline on or off (settings.json). RB_OFFLINE=1 keeps it on whatever the setting says."""
    global _seen
    from . import paths
    paths.save_settings({"offline": True if on else None})
    with _lock:
        _seen = None
    return status()


def status() -> dict:
    return {"offline": offline(), "env": env_offline(), "covers": list(COVERS), "not_covered": NOT_COVERED}
