"""A web answer from an AI other than Claude Code that has its own web search (normal mode, queue item 31).

Which AI that is, and when, is decided in one place: app/agents/policy.py (secure mode: nobody but Claude Code;
normal mode: also Antigravity's search_web). The server asks has() where it used to ask "is this Claude Code",
so an AI without a row keeps getting the app's own paper search (app/litsearch.py), in both modes.

What is the same as Claude's web path: the globe needs the web_search setting and the one-time confirmation
before your own writing goes along; the prompt goes through the same privacy check and "What was sent to AI"
log (agents.guard_send in the server, before the stream starts); private notes never reach a hosted AI.

What differs:
- the run's tool is checked step by step by the adapter (app/agents/antigravity.py), which kills the run on
  anything but a search; each search is passed on as a status line with its words, and the answer keeps a
  line listing them;
- Antigravity's search gives the model Google redirect links named for the site (vertexaisearch.cloud.google.com/
  grounding-api-redirect/...), not the pages' own addresses. A link of that kind is shown as what it is: the
  name it came with, marked "(search result)". The app never opens such a link itself, so On deck cards come
  only from a DOI or an arXiv id written in the answer and found in the registry (app/finder.from_answer with
  link reading off);
- no pictures: Antigravity's search run takes text only (it reads pictures in a run of their own, without the
  search: app/agents/antigravity.py stream_images), and the answer says so when some were attached.
"""
from __future__ import annotations

import re

from . import applog

REDIRECT_HOSTS = ("vertexaisearch.cloud.google.com",)
MARK = "search result"
NOTE = (" Your search tool returns redirect links named for the site, not the pages' own addresses: link a result "
        "as [the site's name](the link exactly as it was given) and never write a web address you were not given. "
        "The one exception is a paper's DOI (https://doi.org/...) or arXiv page (https://arxiv.org/abs/...), "
        "which you may write when a result states the DOI or the arXiv id. Search a few times at most (four "
        "searches is plenty), then answer with what you found.")
LINKS_NOTE = ("Links marked “search result” are Google search links named for the site they lead to, "
              "not the page’s own address.")

_MD_LINK = re.compile(r"\[([^\]\n]{0,300})\]\((https?://[^\s)]{1,2000})\)")
_ANGLED = re.compile(r"<(https?://[^\s<>]{1,2000})>")
_BARE = re.compile(r"(?<![(\[<])\bhttps?://[^\s)<>\]]{1,2000}")


def has(agent) -> bool:
    """This AI has a web search of its own now (Claude Code in both modes; another AI only by the policy)."""
    if agent is None:
        return False
    from .agents import policy
    return bool(policy.web_tools(getattr(agent, "id", "")))


def is_redirect(url: str) -> bool:
    from urllib.parse import urlsplit
    try:
        return (urlsplit(url).hostname or "").lower() in REDIRECT_HOSTS
    except ValueError:
        return False


def mark_results(text: str) -> tuple[str, int]:
    """(the answer with every search redirect link shown as the name it came with plus "(search result)", how
    many there were). A redirect written bare, or under its own address as the name, gets the plain name
    "search result": the address of a redirect is never shown as if it were the page's."""
    count = 0

    def linked(m):
        nonlocal count
        title, url = m.group(1).strip(), m.group(2)
        if not is_redirect(url):
            return m.group(0)
        count += 1
        if not title or title.lower().startswith(("http://", "https://")) or "grounding-api-redirect" in title:
            return f"[{MARK}]({url})"
        return m.group(0) if title == MARK or title.endswith(f"({MARK})") else f"[{title} ({MARK})]({url})"

    def bare(m):
        nonlocal count
        url = m.group(0)
        if not is_redirect(url):
            return url
        count += 1
        tail = ""
        while url and url[-1] in ".,;:":
            url, tail = url[:-1], url[-1] + tail
        return f"[{MARK}]({url}){tail}"

    def angled(m):   # <address>: a link that shows its address
        nonlocal count
        if not is_redirect(m.group(1)):
            return m.group(0)
        count += 1
        return f"[{MARK}]({m.group(1)})"

    out = _MD_LINK.sub(linked, text or "")
    out = _ANGLED.sub(angled, out)
    out = _BARE.sub(bare, out)
    return out, count


def searches_note(name: str, queries: list[str]) -> str:
    """The line kept with the answer: what was searched for, in the AI's own words."""
    said = [q.strip() for q in queries if isinstance(q, str) and q.strip()]
    n = len(queries)
    if not n:
        return f"{name} answered without searching the web"
    head = f"{name} searched the web {n} time{'s' if n != 1 else ''}"
    return head + (": " + "; ".join(f"“{q[:120]}”" for q in said[:8]) + ("; and more" if len(said) > 8 else "")
                   if said else "")


def cards(store, question: str, answer: str):
    """On deck cards for the papers the answer names by DOI or arXiv id, each looked up in the registry. Links
    are not opened or resolved (a search redirect least of all), so a paper without such an id gets no card."""
    try:
        from . import finder
        return finder.from_answer(store, question, answer, resolve_link=lambda u: {})
    except Exception as e:  # noqa: BLE001  (cards are an extra: never worth a failed answer)
        print(f"[research_brain] papers from the web answer: {applog.why(e)}")
        return None


def stream(agent, instruction: str, context: str, system: str, finish, *, heartbeat: float | None = None,
           lead: str = "", store=None, question: str = ""):
    """Sync generator of SSE text for one web answer: a status line for each search as it starts, the answer's
    text as deltas, then finish(text) as `done` with the searches listed. The caller has already run the
    privacy check on (instruction, context); the adapter's wrapper sees that approved text again."""
    from . import agents, cancel, live
    steps: list = []
    parts: list[str] = []
    shown = 0
    try:
        gen = agent.ask_web_stream(agents.join_parts(instruction, context), system=system, timeout=agents.TIMEOUT,
                                   steps=steps)
        for piece in agents.with_heartbeat(gen, heartbeat):
            said = False
            while shown < len(steps):
                query = str(steps[shown].get("query") or "").strip()
                shown += 1
                said = True
                yield live.sse("status", {"text": ("Searching the web: " + query[:90]) if query
                                          else "Searching the web…", "search": query, "n": shown})
            if piece:
                parts.append(piece)
                yield live.sse("delta", {"text": piece})
            elif not said:
                yield ": keep-alive\n\n"
        if cancel.cancelled():  # stopped (app/cancel.py): no `done`, nothing saved from a part of an answer
            return
        text, redirects = mark_results("".join(parts).strip())
        queries = [str(s.get("query") or "") for s in steps]
        out = finish(lead + text)
        notes = [searches_note(agent.name, queries)] + ([LINKS_NOTE] if redirects else [])
        out["notes"] = (list(out.get("notes") or []) + notes)[:6]
        out["web"] = True
        out["searches"] = [q for q in queries if q][:50]
        if store is not None and question and not out.get("papers"):
            found = cards(store, question, out.get("answer") or text)
            if found:
                out["papers"] = found
        yield live.sse("done", out)
    except agents.AgentError as e:
        yield live.sse("error", {"detail": str(e)})
    except Exception as e:  # noqa: BLE001  (never leave the page waiting on a silent stream)
        print(f"[research_brain] web answer failed: {applog.why(e)}")
        yield live.sse("error", {"detail": f"Streaming failed: {e}"})
