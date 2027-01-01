"""Conversations with the AI agent, remembered between sessions.

One file per conversation in <library>/state/chats/<key>.json, where the key says what it is about:
`library` (the whole library), `general` (anything, no library), `paper-<id>` (one paper) or `topics-<slug>+<slug>` (a group of topics).

Kept small on purpose:
- only the last KEEP messages are stored in full (and each is cut to MSG_CHARS); older ones are folded into
  a short running summary (the question, and the start of the answer), at most SUMMARY_CHARS. A message with a
  part you pinned is never folded: it stays in full, with the question or answer it belongs to;
- the summary goes to the agent with the recent messages, so a long conversation keeps its thread without
  resending everything (app/budget.py still trims the recent messages);
No conversation is deleted but by you (Past chats, Delete): the library has the only copy, and the list of a thousand is read in
a moment.
Nothing here is sent anywhere; the files stay on this computer with the library.
"""
from __future__ import annotations

from . import fsio

import difflib
import hashlib
import itertools
import json
import re
import threading
import time
from pathlib import Path

KEEP = 40
MSG_CHARS = 40_000  # a long answer is kept whole (the agent rereads it when you go on)
# A cut never lands inside something the AI made (a ```page, ```svg, ```chart... block): the message is kept to the
# end of that block, up to this. A page of 43 thousand characters was saved without the end of its script, and
# shown again it was "This page has an error: a script on the page threw an error as it ran".
BLOCK_MSG_CHARS = 400_000
SUMMARY_CHARS = 4000
# a key may end in ~<stamp>: an earlier conversation, kept when you start a new one (Past chats)
KEY_RE = re.compile(r"(?:library|general|paper-[a-z0-9][a-z0-9-]{0,160}|topics-[a-z0-9][a-z0-9-]{0,80}(\+[a-z0-9][a-z0-9-]{0,80}){0,7})"
                    r"(?:~[a-z0-9]{4,20})?")
_lock = threading.RLock()
_ID = re.compile(r"[\w.:-]{1,200}")
IDS = 1000      # how many messages that left a conversation are remembered by their ids
EDITORS = 30    # and how many windows that edited an answer


def _number(n) -> bool:
    return isinstance(n, (int, float)) and not isinstance(n, bool)


class ChatError(ValueError):
    pass


_FENCE = re.compile(r"^[ \t]*```", re.M)


def cut_text(text: str) -> str:
    """A message as it is saved: whole up to MSG_CHARS, and past that cut at a word, but never inside a fenced
    block (it is kept to the block's closing fence; a block that would pass BLOCK_MSG_CHARS is left out whole,
    since half a page or half a figure draws as an error)."""
    if len(text) <= MSG_CHARS:
        return text
    fences = [m.start() for m in _FENCE.finditer(text)]
    inside = [f for f in fences if f < MSG_CHARS]
    if len(inside) % 2 == 0:  # the cut is in prose
        return text[:MSG_CHARS].rsplit(" ", 1)[0] + " […]"
    closing = next((f for f in fences if f >= MSG_CHARS), None)
    end = len(text) if closing is None else text.find("\n", closing) + 1 or len(text)
    if end <= BLOCK_MSG_CHARS:
        return text[:end] + cut_text(text[end:])  # what follows the block is cut the same way
    return text[:inside[-1]].rstrip() + "\n\n[…]"


def _dir(store) -> Path:
    d = Path(store.root) / "state" / "chats"
    d.mkdir(parents=True, exist_ok=True)
    return d


def valid_key(key: str) -> str:
    key = (key or "").strip()
    if not KEY_RE.fullmatch(key):
        raise ChatError("Not a conversation name")
    return key


def _path(store, key: str) -> Path:
    return _dir(store) / f"{valid_key(key)}.json"


# The app's own follow-up turn, which older versions sent and kept as if you had written it: after the AI asked to
# read text or see pages ([[read: ...]], [[show: ...]]; app/libctx.py, app/pdfvision.py) the page asked again with
# "Here is what you asked to read: <what>." Now the follow-up is a round of the same answer (static/app.js
# sendChat, opts.round) and leaves only a note on it; a conversation saved before that is tidied (tidy()).
_ROUND_RE = re.compile(r"^Here is what you asked to (?:read: ([^\n]{1,500})|see from the paper)\.$")
NOTES_MAX = 6


def round_note(text: str) -> str | None:
    """The note an old follow-up turn leaves on the answer ("Read Khakoo 1996, p. 2"), or None for a real message.
    Only the app's own two wordings: a question of yours that starts the same way is yours."""
    m = _ROUND_RE.match(str(text or "").strip())
    if not m:
        return None
    return f"Read {' '.join(m.group(1).split())}" if m.group(1) else "Looked at pages of the paper"


def tidy(messages: list) -> list:
    """The conversation without the app's own follow-up turns (see _ROUND_RE): each is dropped, and the answer
    after it takes the place of the answer before it (which only asked for the text), with a note saying what
    was read. Messages are otherwise unchanged."""
    out: list = []
    note = None
    for m in messages or []:
        if not isinstance(m, dict):
            continue
        # it always followed an answer (the one that asked for the text)
        n = round_note(m.get("content")) if m.get("role") == "user" and out and out[-1].get("role") == "assistant" else None
        if n:
            note = n
            continue
        if note is not None and m.get("role") == "assistant" and out and out[-1].get("role") == "assistant":
            prev = out[-1]
            merged = dict(m)
            merged["notes"] = ([*(prev.get("notes") or []), note, *(m.get("notes") or [])])[:NOTES_MAX]
            if not str(m.get("content") or "").strip():
                merged["content"] = prev.get("content")
            out[-1] = merged
            note = None
            continue
        note = None
        out.append(m)
    return out


def tidy_history(history: list) -> list:
    """The conversation as the page sends it to the AI ({role, content}), tidied the same way: no follow-up turn
    of the app's as a question of yours; what the answer read is said with the answer, as context."""
    from .libctx import strip_markers
    out = []
    for m in tidy(history):
        if m.get("role") == "assistant":
            content = strip_markers(str(m.get("content") or ""))
            notes = m.get("notes") if isinstance(m.get("notes"), list) else []
            if notes and not content.startswith("["):
                content = "[" + "; ".join(str(n) for n in notes) + "]\n" + content
            m = {**{k: v for k, v in m.items() if k != "notes"}, "content": content}
        out.append(m)
    return out


class Told:
    """What an AI that is sent the same conversation again and again has been told of: a live chat (app/chat_session.py)
    or a Research run (app/agent.py). Once one of those items is private, neither may go on."""
    def __init__(self):
        self.told: set = set()  # ids of library items and idea cards

    def tell(self, text: str) -> None:
        """`text` went to the agent, already without its links to private items."""
        from . import cards_api, privacy
        self.told.update(privacy.named_ids(text), cards_api.given(text))

    def knows_private(self, agent) -> bool:
        """Whether it was told of an item that is private now, so it can't go on: it holds all that was said."""
        from . import privacy
        return not privacy.local_exception(agent) and not self.told.isdisjoint(privacy.private_ids())


LEFT_OUT = "(Left out here: this answer was about something that is private now.)"


def cites_private(text: str, agent=None) -> bool:
    """Whether a text links to an item that this AI may not be told about."""
    from . import privacy
    return privacy.scrub(text, agent) != text


def drew_on(m: dict) -> list[str]:
    """The ids of what an answer was given to be written: its sources (as the page sends them, or as they are kept) and
    whatever else the text it was given named (`given`, see given_with). Whatever it cites, it may tell of any of them."""
    given = [(s.get("id") or s.get("paper")) if isinstance(s, dict) else s
             for k in ("sources", "views", "given") if isinstance(m.get(k), list) for s in m[k]]
    return [str(i) for i in given if i]


def _private_for(m: dict, agent) -> bool:
    from . import privacy
    return m.get("role") == "assistant" and (cites_private(str(m.get("content", "")), agent) or (
        not privacy.local_exception(agent) and any(privacy.is_private_id(i) for i in drew_on(m))))


def history_for_ai(history: list, agent) -> list:
    """The conversation as it may go to an AI: an answer that cites or drew on an item you have made private since is
    replaced by a line that says so. `fp` keeps such a message recognisable to a compaction (app/compaction.py). What you wrote
    yourself stays (links in it are taken out when it is sent, app/privacy.py)."""
    from .compaction import fp
    return [{"role": "assistant", "content": LEFT_OUT, "fp": fp("assistant", str(m.get("content", "")))}
            if _private_for(m, agent) else m for m in history]


def given_with(context: str) -> dict:
    """{"given": the items and idea cards named in what a question is sent with}, for the page to keep with the answer and
    send back (drew_on). Not those of the library list, which names every paper, nor of the conversation so far."""
    from . import cards_api, privacy
    text = privacy.split_library_list(context)[1]
    at = text.find("EARLIER CONVERSATION:\n")
    if at >= 0:
        end = text.find("\n\n---\n", at)
        text = text[:at] + (text[end:] if end >= 0 else "")
    ids = sorted(privacy.named_ids(text) | cards_api.given(text))
    return {"given": ids} if ids else {}


def left_out(history: list) -> dict:
    """How many answers history_for_ai left out, for the page to say so ({} when none)."""
    n = sum(m.get("content") == LEFT_OUT for m in history or [])
    return {"left_out": n} if n else {}


def summary_for_ai(text: str, agent) -> str:
    """A condensed conversation as it may go to an AI: without the lines that cite or drew on something private."""
    return "\n".join(_FROM.sub("", ln) for ln in (text or "").splitlines() if not cites_private(ln, agent))


def _clean(m: dict) -> dict | None:
    if not isinstance(m, dict) or m.get("role") not in ("user", "assistant"):
        return None
    text = str(m.get("content") or "")
    if m["role"] == "assistant":  # the AI's requests to the app ([[read: ...]]) are never part of an answer
        from .libctx import strip_markers
        text = strip_markers(text)
    if not text.strip():
        return None
    out = {"role": m["role"], "content": cut_text(text)}
    if isinstance(m.get("id"), str) and _ID.fullmatch(m["id"]):  # which message it is, for good (named)
        out["id"] = m["id"]
    v = {w: n for w, n in m["v"].items() if _number(n)} if isinstance(m.get("v"), dict) else {}
    if v:  # which edit of it: when each window last changed its text (covers)
        out["v"] = dict(sorted(v.items(), key=lambda x: x[1])[-EDITORS:])
    if _number(m.get("did")):  # when it was last pinned, or its region changes answered (DONE_TO)
        out["did"] = m["did"]
    if isinstance(m.get("sources"), list):  # just what the answer cited: ids and titles, not the passages
        out["sources"] = [{"id": str(s.get("id", ""))[:200], "title": str(s.get("title", ""))[:300]}
                          for s in m["sources"][:12] if isinstance(s, dict) and s.get("id")]
    if isinstance(m.get("given"), list):  # what else it was told of (given_with)
        out["given"] = [str(i)[:200] for i in m["given"][:2000]]
    if isinstance(m.get("views"), list):  # pages and figures shown to the AI (app/pdfvision.py), for the footer
        out["views"] = [{"paper": str(v.get("paper", ""))[:200], "title": str(v.get("title", ""))[:300],
                         "page": int(v.get("page") or 0), "label": str(v.get("label", ""))[:40], "crop": bool(v.get("crop")),
                         **({"text": True} if v.get("text") else {})}
                        for v in m["views"][:8] if isinstance(v, dict) and v.get("paper") and str(v.get("page", "")).isdigit()]
    if isinstance(m.get("sel"), dict):
        out["sel"] = {"page": m["sel"].get("page"), "text": str(m["sel"].get("text", ""))[:500]}
    if isinstance(m.get("novelty"), str) and re.fullmatch(r"[0-9a-f]{6,40}", m["novelty"]):  # a novelty check's run (app/novelty.py)
        out["novelty"] = m["novelty"]
    if isinstance(m.get("imagesDropped"), int) and 0 < m["imagesDropped"] <= 20:  # images it had (not kept, only how many)
        out["imagesDropped"] = m["imagesDropped"]
    if m.get("intent") in ("chart", "diagram", "page", "slides", "python"):  # what was asked for (app/intent.py)
        out["intent"] = m["intent"]
    if m.get("make") in ("chart", "diagram", "page", "slides", "python"):  # picked in the composer (static/makepicker.js)
        out["make"] = m["make"]
    re_ = m.get("regionEdit")  # Apply or Dismiss on its region changes (static/regionedit.js): not proposed again
    if isinstance(re_, dict) and re_.get("state") in ("applied", "dismissed", "undone"):
        out["regionEdit"] = {"state": re_["state"]}
        if isinstance(re_.get("token"), str) and re.fullmatch(r"[0-9-]+-[0-9a-f]{6}", re_["token"]):  # for Undo
            out["regionEdit"]["token"] = re_["token"]
        rows = re_.get("rows")  # what was applied, shown as it was
        if isinstance(rows, list) and all(isinstance(r, dict) for r in rows) and len(json.dumps(rows)) <= 20000:
            out["regionEdit"]["rows"] = rows[:40]
    pin = m.get("pin")  # a part of it you pinned in the chat (static/app.js paintChatMarks): which block
    if isinstance(pin, dict) and isinstance(pin.get("b"), int) and not isinstance(pin["b"], bool) and 0 <= pin["b"] <= 5000:
        out["pin"] = {"b": pin["b"]}
    if isinstance(m.get("citecheck"), dict) and m["role"] == "assistant":  # citations that could not be confirmed
        from .citecheck import clean_check
        check = clean_check(m["citecheck"])
        if check:
            out["citecheck"] = check
    wh = m.get("withheld")  # private notes that matched and were not sent (app/private_notice.py): shown, never sent
    if isinstance(wh, dict) and m["role"] == "assistant" and isinstance(wh.get("n"), int) and 0 <= wh["n"] <= 100000:
        out["withheld"] = {"n": wh["n"], "ids": [str(i)[:200] for i in (wh.get("ids") or [])[:5] if isinstance(i, str)]
                           if isinstance(wh.get("ids"), list) else []}
    sent = m.get("sent")  # what of yours went with the papers (app/private_notice.py went_along): shown, never sent
    if isinstance(sent, dict) and m["role"] == "assistant":
        notes = [str(i)[:200] for i in sent["notes"][:200] if isinstance(i, str)] if isinstance(sent.get("notes"), list) else []
        if notes or sent.get("private") is True:
            out["sent"] = {**({"notes": notes} if notes else {}), **({"private": True} if sent.get("private") is True else {})}
    if m["role"] == "assistant" and isinstance(m.get("left_out"), int) and 0 < m["left_out"] <= 100000:  # see left_out: shown, never sent
        out["left_out"] = int(m["left_out"])
    wk = m.get("week")  # the weekly memory that went along (app/weeks_api.py): shown under the answer, never sent
    if isinstance(wk, dict) and m["role"] == "assistant":
        keep_wk = {}
        if isinstance(wk.get("used"), list):
            keep_wk["used"] = [{"week": str(u.get("week", ""))[:8], "label": str(u.get("label", ""))[:40], "lines": int(u.get("lines") or 0)}
                               for u in wk["used"][:8] if isinstance(u, dict) and isinstance(u.get("lines", 0), int)]
            keep_wk["private"] = int(wk["private"]) if isinstance(wk.get("private"), int) and 0 <= wk["private"] <= 100000 else 0
        if isinstance(wk.get("added"), dict):
            a = wk["added"]
            keep_wk["added"] = {"week": str(a.get("week", ""))[:8], "id": str(a.get("id", ""))[:20], "label": str(a.get("label", ""))[:40],
                                **({"undone": True} if a.get("undone") is True else {})}
        if keep_wk:
            out["week"] = keep_wk
    if isinstance(m.get("weeks"), list) and m["weeks"] and m["role"] == "user":  # the weeks your question carried
        out["weeks"] = [str(k)[:8] for k in m["weeks"][:8] if isinstance(k, str)]
    if m.get("cut") is True:  # voice mode: you talked over it, so the answer stops there
        out["cut"] = True
    if m.get("stopped") is True and m["role"] == "assistant":  # you pressed Stop: what was written so far
        out["stopped"] = out["cut"] = True
    if isinstance(m.get("notes"), list) and m["role"] == "assistant":  # what it read to answer ("Read p. 4 of …")
        notes = [" ".join(str(x).split())[:200] for x in m["notes"][:NOTES_MAX] if isinstance(x, str) and x.strip()]
        if notes:
            out["notes"] = notes
    if isinstance(m.get("remembered"), list):  # what the answer saved to Memory › About you
        out["remembered"] = [str(x)[:200] for x in m["remembered"][:2] if isinstance(x, str)]
    if isinstance(m.get("papers"), list):  # a web answer's paper cards (app/finder.py from_answer)
        keep = []
        for it in m["papers"][:12]:
            if not isinstance(it, dict) or not it.get("id"):
                continue
            p = it.get("paper") if isinstance(it.get("paper"), dict) else {}
            keep.append({"id": str(it["id"])[:80], "key": str(it.get("key", ""))[:300], "search": str(it.get("search", ""))[:80],
                         "title": str(it.get("title", ""))[:400], "why": str(it.get("why", ""))[:300],
                         "status": "dismissed" if it.get("status") == "dismissed" else "deck",
                         "library_id": str(it.get("library_id", ""))[:200],
                         "paper": {k: (str(p.get(k))[:1500] if k == "abstract" else p.get(k)) for k in
                                   ("year", "authors", "venue", "access", "doi", "arxiv", "url", "abstract") if p.get(k) is not None}})
        if keep:
            out["papers"] = keep
    return out


def _gist(text: str, n: int) -> str:
    t = " ".join(str(text).split())
    if len(t) <= n:
        return t
    cut = t[:n]
    end = max(cut.rfind(". "), cut.rfind("? "), cut.rfind("! "))
    return (cut[:end + 1] if end > n * 0.5 else cut.rsplit(" ", 1)[0]) + " …"


_CITED = re.compile(r"\[\[([a-z0-9][a-z0-9-]*)\]\]")
_FROM = re.compile(r" \(from(?: \[\[[^\[\]\n]+\]\])+\)$")  # what a folded answer drew on without citing it (fold): not sent


def fold(summary: str, dropped: list[dict]) -> str:
    """The running summary with `dropped` (oldest first) added: each question and the start of its answer.
    The oldest lines go first when it is over SUMMARY_CHARS."""
    lines = [ln for ln in (summary or "").splitlines() if ln.strip()]
    q = None
    for m in dropped:
        if m["role"] == "user":
            if q is not None:
                lines.append(f"- Q: {_gist(q, 220)}")
            q = m["content"]
        else:
            a = _gist(m["content"], 260)
            # what the answer cites and drew on stays on its line, so that it can be left out once one of them is private
            a += "".join(f" [[{i}]]" for i in dict.fromkeys(_CITED.findall(m["content"])) if f"[[{i}]]" not in a)
            rest = [i for i in dict.fromkeys(drew_on(m)) if f"[[{i}]]" not in a]
            a += f" (from{''.join(f' [[{i}]]' for i in rest)})" if rest else ""
            lines.append(f"- Q: {_gist(q, 220)} → A: {a}" if q is not None else f"- A: {a}")
            q = None
    if q is not None:
        lines.append(f"- Q: {_gist(q, 220)}")
    while lines and sum(len(_FROM.sub("", ln)) + 1 for ln in lines) > SUMMARY_CHARS:
        lines.pop(0)
    return "\n".join(lines)


_SUMMARY_ROUND = re.compile(r"^- Q: Here is what you asked to (?:read: .*?|see from the paper\.)(?: → A: (.*))?$")


def _tidy_summary(summary: str) -> str:
    """A summary folded before tidy() existed: an old follow-up turn's line keeps only its answer."""
    if "Here is what you asked to " not in summary:
        return summary
    out = []
    for ln in summary.splitlines():
        m = _SUMMARY_ROUND.match(ln)
        if m:
            if m.group(1):
                out.append(f"- A: {m.group(1)}")
            continue
        out.append(ln)
    return "\n".join(out)


def load(store, key: str) -> dict:
    """The conversation kept under `key`, an empty one when there is none. Raises OSError when its file can't be opened just
    now: that is not an empty conversation, which New chat may forget and the window may start over. `gone` and `folded`:
    the ids of the messages that were taken out of it, and of those its summary has."""
    d = fsio.load_json(_path(store, key)) or {}
    out = {"key": key, "title": str(d.get("title") or ""), "summary": _tidy_summary(str(d.get("summary") or "")),
           "messages": _cleaned(d.get("messages")), "updated": d.get("updated") or 0,
           **{k: [i for i in d[k] if isinstance(i, str)] if isinstance(d.get(k), list) else [] for k in ("gone", "folded")}}
    named(out["messages"])
    if isinstance(d.get("compaction"), dict):
        out["compaction"] = d["compaction"]
    return out


def summary_for(store, key: str | None) -> str:
    if not key:
        return ""
    try:
        return load(store, key)["summary"]
    except (ChatError, OSError):  # (a question goes on without it)
        return ""


def _cleaned(messages) -> list[dict]:
    return [c for c in (_clean(m) for m in tidy(messages or [])) if c]


# ---------------------------------------------------------------- one conversation in several windows
# Every message has an id that never changes, made by the window it was written in (static/chatkeep.js). An answer whose text
# was edited has a revision as well, `v`: for each window that edited it, when it last did. So two copies of a conversation
# are put together by what each message is, not by what it says.
DONE_TO = ("pin", "regionEdit")  # what you do to a message that is there already


def _said(m: dict) -> tuple:
    return m["role"], m["content"].strip()


def _alike(a: dict, b: dict) -> bool:
    """Whether these are the same answer, which may have been edited: half of its lines are in both."""
    one, other = ({x.strip() for x in m["content"].strip().splitlines()} for m in (a, b))
    return 2 * len(one & other) >= len(one | other)


def _answers(messages: list[dict], i: int) -> list[dict]:
    """What follows a question before the next one."""
    return list(itertools.takewhile(lambda m: m["role"] == "assistant", messages[i + 1:]))


def _same_in(messages: list[dict], kept: list[dict]) -> dict[int, int]:
    """Which message is which kept one, by their words and their order: {place: place}. A question that has another answer
    here is another one, asked in the same words, and so is an answer to another question."""
    def asked(ms, i):
        return next((_said(m) for m in reversed(ms[:i]) if m["role"] == "user"), None)

    def same(i, j):
        if messages[i]["role"] == "assistant":
            return not i or not j or asked(messages, i) == asked(kept, j)
        mine, theirs = _answers(messages, i)[:1], _answers(kept, j)
        return not mine or not theirs or any(_alike(mine[0], x) for x in theirs)
    a, b = [_said(m) for m in messages], [_said(m) for m in kept]
    out = {}
    for block in difflib.SequenceMatcher(None, a, b, autojunk=False).get_matching_blocks() if kept else ():
        out.update((i, j) for i, j in zip(range(block.a, block.a + block.size), itertools.count(block.b)) if same(i, j))
    left = {j for j in range(len(b))} - set(out.values())
    for i in range(len(a)) if left else ():
        j = next((j for j in sorted(left) if i not in out and a[i] == b[j] and same(i, j)), None)
        if j is not None:
            out[i] = j
            left.remove(j)
    return out


def named(messages: list[dict], kept: list[dict] = (), left: set = frozenset()) -> dict:
    """Gives the messages of an earlier version, which have no id, theirs: that of the same kept message, else one made from
    the words (and how often they were said before), which is the same wherever it is made. A whole conversation whose ids an
    earlier version took off the file is known by its words too. `left`: the ids of what left the conversation; what comes
    after all that is kept is new, so it has none of them. Returns {id it had: id it has here}."""
    there, taken = {m["id"] for m in kept}, {m.get("id") for m in messages}
    same = {} if kept and not (there.isdisjoint(taken) or None in taken) else _same_in(messages, kept)
    lost = there.isdisjoint(taken) and len(same) > max(1, min(len(messages), len(kept)) // 2)
    times, names, made = {}, {}, []
    for m in messages:
        say = _said(m)
        times[say] = times.get(say, 0) + 1
        made.append((f"t:{hashlib.sha1(' '.join(say).encode('utf-8', 'replace')).hexdigest()[:16]}", times[say]))
    was_left = [f"{t}.{n}" in left for t, n in made]
    last = max(same or (i for i in range(1, len(made)) if was_left[i - 1] and was_left[i]), default=-1)
    for i, m in enumerate(messages):
        was = m.get("id")
        if was and not lost:
            continue
        here = kept[same[i]]["id"] if i in same else None
        if here in taken:
            here = None
        if not here and not was:
            (t, n), not_these = made[i], taken | there | (left if i > last else set())
            while f"{t}.{n}" in not_these:
                n += 1
            here = f"{t}.{n}"
        if here:
            m["id"] = here
            taken.add(here)
            if was:
                names[was] = here
    return names


def covers(a: dict, b: dict) -> bool:
    """Whether the text of `a` is that of `b`, or was made from it."""
    v = a.get("v", {})
    return all(v.get(w, 0) >= n for w, n in b.get("v", {}).items())


def _from_one(a: dict, b: dict, w: str) -> bool:
    """Whether two texts are edits that the window `w` made from the same one."""
    return covers(b, a) or {**a.get("v", {}), w: 0} == {**b.get("v", {}), w: 0}


def merge(kept: list[dict], mine: list[dict]) -> tuple[list[dict], dict]:
    """The kept conversation with what a window has of it: a message that is new goes after the one it followed there, and a
    later edit of an answer takes the place of the earlier one. Of two edits made from the same text both are kept, the
    window's as a message of its own. Returns it, and {id in the window: id it has now}."""
    out, names, own = list(kept), {}, [m["id"] for m in mine]
    last = max((i for i, k in enumerate(own) if k in {m["id"] for m in kept}), default=-1)
    at = 0
    for i, m in enumerate(mine):
        ids = [x["id"] for x in out]
        beside = -1
        while m["id"] in ids and not covers(m, out[ids.index(m["id"])]) and not covers(out[ids.index(m["id"])], m):
            if _said(m) == _said(out[ids.index(m["id"])]):  # the same in both (a space typed first): what either makes of it next is later
                at = ids.index(m["id"])
                v = {w: min(n, m["v"][w]) for w, n in out[at]["v"].items() if w in m["v"]}
                out[at], m = {**out[at], "v": v}, {**m, "v": v}
                break
            beside = ids.index(m["id"])
            v = out[beside].get("v", {})
            w = min(w for w, n in m["v"].items() if n > v.get(w, 0))
            name = f"{m['id']}.{w}"
            while name in ids and not _from_one(m, out[ids.index(name)], w):  # (that window had another one beside it before)
                name += "-"
            m = {**m, "id": name}
            names[own[i]] = name
        if m["id"] in ids:
            at = ids.index(m["id"])
            x = out[at]
            done = m if m.get("did", 0) >= x.get("did", 0) else x
            out[at] = {**{k: f for k, f in ({**x, **m} if not covers(x, m) else x).items() if k not in (*DONE_TO, "did")},
                       **{k: done[k] for k in (*DONE_TO, "did") if k in done}}
        else:
            if beside >= 0:
                at = beside + 1
            elif i and m["role"] == "assistant" and own[i - 1] in ids:  # an answer goes under its question
                at = ids.index(own[i - 1]) + 1
            elif i > last:
                at = len(out)
            elif at and m["role"] == "user":  # not between a question and its answers
                at += len(_answers(out, at - 1))
            out.insert(at, m)
        at += 1
    return out, names


def _has(d: dict, ids) -> bool:
    """Whether these are messages of this conversation. An id made of the words (named) is not of one conversation alone: two can
    begin with the same question. By such ids only, it is this one when they are all in it, or all of its own are among them."""
    its, ids = {*(m["id"] for m in d["messages"]), *d["gone"], *d["folded"]}, set(ids)
    both, mine, had = its & ids, {i for i in ids if i.startswith("t:")}, {i for i in its if i.startswith("t:")}
    return bool(both) and (not both <= mine or mine <= both or had <= both)


def _past(store, key: str, *words):
    """The earlier conversations of `key` with one of these words in their file, the latest first."""
    for p in sorted(_dir(store).glob(f"{key}~*.json"), reverse=True):
        try:
            if not words or any(w in p.read_text(encoding="utf-8", errors="replace") for w in words):
                yield load(store, p.stem)
        except OSError:  # (it can't be opened just now)
            continue


def _put_away_with(store, key: str, ids) -> dict | None:
    """The conversation in Past chats that has one of these messages."""
    words = () if any(i.startswith("t:") for i in ids) else ids
    return max((d for d in _past(store, key, *words) if _has(d, ids)), key=lambda d: len({m["id"] for m in d["messages"]} & set(ids)), default=None)


def save(store, key: str, messages: list, title: str = "", gone: list | None = None, begun: bool = False) -> dict:
    """Store a conversation: the last KEEP messages in full, older ones folded into its summary (all but those
    with a part you pinned). `gone`: the ids of what the window took out; `begun`: it began with New chat, so it is none of
    the one that is here. What it sends is put together with what is kept (merge), and it is given all of it, with "names":
    the ids that are others here. When its conversation was put away in another window meanwhile, what is new goes there
    (and "key" says so); if no other was begun, it is the current one again. Without `gone` it is a window of an earlier
    version, which sends the whole conversation as it has it, without ids: it knows nothing of what others said in it."""
    key = valid_key(key)
    with _lock:
        cur = load(store, key)
        msgs = _cleaned(messages)
        names = {}
        if gone is None:
            if not msgs:  # its New chat sends a copy for Past chats, and then an empty one
                _clear(store, key, cur)
                return {**load(store, key), "title": title}
            cur, was = _of_earlier(store, key, cur, msgs)
        else:
            ids = {m["id"] for m in msgs if "id" in m}
            was = cur if not ids or _has(cur, ids) else _put_away_with(store, key, ids) or cur
            if begun and was is cur and cur["messages"] and not _has(cur, ids):
                put_away(store, key)
                was = cur = load(store, key)
            names = named(msgs, was["messages"])
            if names:  # (an earlier version took the ids off, and has folded more by now)
                there = {m["id"] for m in was["messages"]}
                first = next((i for i, m in enumerate(msgs) if m["id"] in there), 0) if was["summary"] else 0
                was["folded"] += [m["id"] for m in msgs[:first]]
                msgs = msgs[first:]
        both, more = merge(was["messages"], _coming(msgs, was))
        both = [m for m in both if m["id"] not in (gone or ())]
        names = {**{a: more.get(b, b) for a, b in names.items()}, **more}
        if both == was["messages"] and set(gone or ()) <= set(was["gone"]):
            return {**cur, "names": names}
        to = key if was is cur or not cur["messages"] else was["key"]
        out = _keep(store, to, was, both, title, gone or ())
        if to != was["key"]:
            _path(store, was["key"]).unlink(missing_ok=True)
        return {**out, "names": names}


def _coming(msgs: list[dict], was: dict) -> list[dict]:
    """What a window sends that is in the conversation or comes into it: not what was taken out of it, nor what its summary has,
    unless you pinned it. An answer never comes without its question, nor a pinned question without its answer."""
    there = {m["id"] for m in was["messages"]}
    stay = {i for i, m in enumerate(msgs) if m["id"] in there or m["id"] not in was["gone"] and (m["id"] not in was["folded"] or m.get("pin"))}
    for i in list(stay):
        mate = i - 1 if msgs[i]["role"] == "assistant" else i + 1
        if msgs[i]["id"] not in there and 0 <= mate < len(msgs) and msgs[mate]["role"] != msgs[i]["role"] and msgs[mate]["id"] not in was["gone"]:
            stay.add(mate)
    return [msgs[i] for i in sorted(stay)]


def _clear(store, key: str, cur: dict) -> None:
    """The current conversation goes to Past chats, unless an earlier version put a copy of it there already."""
    past = _put_away_with(store, key, [m["id"] for m in cur["messages"]]) if cur["messages"] else None
    if not cur["messages"] or past and {m["id"] for m in cur["messages"]} <= {m["id"] for m in past["messages"]}:
        _path(store, key).unlink(missing_ok=True)
    else:
        put_away(store, key)


def _is_of(d: dict, msgs: list[dict]) -> bool:
    """Whether messages without ids are of this conversation: an answer of it is among them, or the question it waits with."""
    named(mine := [dict(m) for m in msgs], d["messages"])
    there = [m["id"] for m in d["messages"]]
    return any(m["id"] in there and (m["role"] == "assistant" or _answers(mine, i) or not _answers(d["messages"], there.index(m["id"])))
               or i and m["role"] == "assistant" and {m["id"], mine[i - 1]["id"]} <= {*d["folded"]} for i, m in enumerate(mine))


def _of_earlier(store, key: str, cur: dict, msgs: list[dict]) -> tuple[dict, dict]:
    """What a window of an earlier version has gets its ids, and its edits say what they were made from. Returns the current
    conversation, and the one these messages are of: another one than that stays too, in Past chats."""
    was = cur
    if "~" not in key and not _is_of(cur, msgs):
        past = next((d for d in _past(store, key) if _is_of(d, msgs)), None)
        if past and not {_said(m) for m in msgs} <= {_said(m) for m in past["messages"]}:
            was = past  # it goes on with it there
        else:  # a new one, or it was opened in Past chats
            _clear(store, key, cur)
            if past:
                fsio.replace(_path(store, past["key"]), _path(store, key))
            was = cur = load(store, key)
    kept = was["messages"] or load(store, key.split("~")[0])["messages"]
    named(msgs, kept, {*was["gone"], *was["folded"]})
    there, ids = {m["id"]: m for m in kept}, {m["id"] for m in msgs}
    places = [m["id"] for m in kept]
    for q, a in zip([None, *msgs], msgs):
        x = there.get(a["id"])
        if x:
            a.update({k: x[k] for k in ("v", "did") if k in x})
            if "did" in x:  # (pinned or not in a window that says when)
                a.update({k: x[k] for k in DONE_TO if k in x})
                for k in DONE_TO:
                    if k not in x:
                        a.pop(k, None)
        elif a["role"] == "assistant" and q and q["id"] in there:  # other words under its question: it was edited there
            edited = [x for x in _answers(kept, places.index(q["id"])) if x["id"] not in ids and _alike(a, x)]
            if edited:
                x = max(edited, key=lambda x: x.get("v", {}).get("earlier", 0))
                others = set(x.get("v", {})) - {"earlier"}
                was_it = others and a["id"].split(".")[0] == x["id"].split(".")[0]  # it has the text from before their edits
                a.update(id=x["id"], v={} if was_it else {**({} if others else x.get("v", {})), "earlier": int(time.time() * 1000)})
    return cur, was


def _keep(store, key: str, cur: dict, msgs: list[dict], title: str = "", gone=(), updated: float = 0) -> dict:
    """Write a conversation: `cur` as it was, `msgs` as it is."""
    summary, folded = cur["summary"], cur["folded"]
    if len(msgs) > KEEP:
        cut = len(msgs) - KEEP
        if msgs[cut]["role"] == "assistant":  # don't split a question from its answer
            cut += 1
        # a part you pinned (static/app.js paintChatMarks) is one you come back to: its message stays word for
        # word, with the question or answer it belongs to, however long the conversation gets
        old, stay = msgs[:cut], set()
        for i, m in enumerate(old):
            if m.get("pin"):
                stay.add(i)
                mate = i - 1 if m["role"] == "assistant" else i + 1
                if 0 <= mate < len(old) and old[mate]["role"] != m["role"]:
                    stay.add(mate)
        out = [m for i, m in enumerate(old) if i not in stay]
        summary, folded = fold(summary, out), [*folded, *(m["id"] for m in out)][-IDS:]
        msgs = [m for i, m in enumerate(old) if i in stay] + msgs[cut:]
    d = {"key": key, "title": (title or cur["title"])[:300], "summary": summary, "messages": msgs,
         "updated": updated or time.time(), "gone": list(dict.fromkeys([*cur["gone"], *gone]))[-IDS:], "folded": folded}
    if cur.get("compaction"):  # the summary you reviewed for the AI (app/compaction.py) stays with the chat
        d["compaction"] = cur["compaction"]
    _write(store, key, d)
    return d


def add_answer(store, key: str, question: dict, answer: dict, title: str = "", fresh: bool = False) -> bool:
    """An answer, or an edit of one, that a closed window had shown and not saved goes under its question, in Past chats too;
    not when the question is gone, or has another answer by now. `fresh`: the question had not been saved either, so it comes
    along. Whether it was added."""
    key = valid_key(key)
    pair = _cleaned([question, answer])
    if [m["role"] for m in pair] != ["user", "assistant"]:
        return False
    with _lock:
        cur = load(store, key)
        named(pair, cur["messages"])
        q, a = (m["id"] for m in pair)
        d = cur if _has(cur, [q, a]) else _put_away_with(store, key, [q, a])
        if not d and not fresh:
            return False
        d = d or cur
        msgs = d["messages"]
        ids = [m["id"] for m in msgs]
        if {q, a} & {*d["gone"], *d["folded"]}:
            return False
        if a not in ids and q in ids and [m["role"] for m in msgs[ids.index(q) + 1:][:1]] == ["assistant"]:
            return False
        both, _ = merge(msgs, pair if q in ids or a not in ids else pair[1:])
        if both == msgs:
            return False
        # (the time stays that of the question: a conversation left long ago is still one)
        _keep(store, d["key"], d, both, d["title"] or title, updated=d["updated"])
        return True


def _write(store, key: str, d: dict) -> None:
    fsio.write_atomic(_path(store, key), json.dumps(d, ensure_ascii=False))


# ---------------------------------------------------------------- compaction (app/compaction.py)
def compaction(store, key: str | None) -> dict | None:
    """The conversation's compaction ({summary, covered: [fingerprints], pinned: [{fp, role, content}], at, used,
    prev}), or None."""
    if not key:
        return None
    try:
        c = load(store, key).get("compaction")
    except ChatError:
        return None
    return c if isinstance(c, dict) and c.get("summary") else None


def set_compaction(store, key: str, comp: dict | None, keep_prev: bool = True) -> dict:
    """Store (or with None remove) a conversation's compaction. The one it replaces is kept as `prev`, so the
    change can be undone until the next message uses it."""
    key = valid_key(key)
    with _lock:
        p = _path(store, key)
        d = fsio.load_json(p) if p.exists() else {}
        if not d:
            d = {"key": key, "title": "", "summary": "", "messages": [], "updated": time.time()}
        old = d.get("compaction") if isinstance(d.get("compaction"), dict) else None
        if comp is None:
            d.pop("compaction", None)
        else:
            comp = dict(comp)
            if keep_prev:
                comp["prev"] = {k: v for k, v in (old or {}).items() if k != "prev"} or None
            d["compaction"] = comp
        d["updated"] = time.time()
        _write(store, key, d)
        return d.get("compaction") or {}


def mark_compaction_used(store, key: str | None) -> None:
    """A message went out with the compaction: from now on it can't be undone."""
    try:
        c = compaction(store, key)
        if c and not c.get("used"):
            set_compaction(store, key, {**c, "used": True, "prev": None}, keep_prev=False)
    except OSError as e:  # the answer is not held up for it
        print(f"[research_brain] {key}: the compaction is not marked as used: {type(e).__name__}")


def delete(store, key: str, updated: float | None = None) -> bool:
    """`updated`: when the conversation that is meant was last used, as the list has it. Another one can be under `key` by now (New
    chat in another window), or none, or more be said in it: then nothing is deleted, and that is said (False)."""
    with _lock:
        p = _path(store, key)
        if updated is not None and (not p.exists() or load(store, key)["updated"] != updated):
            return False
        p.unlink(missing_ok=True)
    return True


def put_away(store, key: str, ids: list | None = None) -> dict:
    """The conversation under `key` becomes an earlier one (Past chats), as it is and with the time it was last
    used, and `key` starts empty: what opening the chat does with a conversation left a while ago (static/app.js
    restoreChat), and New chat. `ids`: the messages the window has; when the conversation is another one by now, that one
    stays. Returns {"key": the key it is kept under, or ""}, and then "past": whether it is in Past chats already."""
    key = valid_key(key)
    if "~" in key:
        raise ChatError("That is already an earlier conversation")
    with _lock:
        p = _path(store, key)
        d = fsio.load_json(p)  # (one that can't be opened just now stays where it is, and that is said: 503)
        if not d.get("messages") or ids is not None and not _has(load(store, key), ids):
            return {"key": "", **({"past": bool(_put_away_with(store, key, ids))} if ids else {})}
        ms, digits = int(float(d.get("updated") or time.time()) * 1000), "0123456789abcdefghijklmnopqrstuvwxyz"
        while True:  # a stamp of its own (the time it was last used, in base 36, as the page names them)
            n, stamp = ms, ""
            while n:
                n, r = divmod(n, 36)
                stamp = digits[r] + stamp
            kept = f"{key}~{stamp}"
            if not _path(store, kept).exists():
                break
            ms += 1
        fsio.replace(p, _path(store, kept))
    return {"key": kept}


def reopen(store, key: str) -> dict:
    """An earlier conversation is the current one again, and the one that was goes to Past chats."""
    base = valid_key(key).split("~")[0]
    with _lock:
        d = load(store, key)
        if base == key or not d["messages"]:
            raise ChatError("That conversation is not in Past chats any more")
        put_away(store, base)
        out = _keep(store, base, d, d["messages"])
        _path(store, key).unlink(missing_ok=True)
        return out


def list_threads(store) -> list[dict]:
    out = []
    for p in _dir(store).glob("*.json"):
        try:
            d = fsio.load_json(p)
        except OSError:  # it is there: listed, though what is in it can't be said just now
            out.append({"key": p.stem, "title": "", "updated": 0, "count": 0, "summarised": False, "first": "", "held": True})
            continue
        msgs = tidy(d.get("messages") or [])
        first = next((m.get("content", "") for m in msgs if m.get("role") == "user"), "")
        if any("id" not in m for m in msgs):  # (of an earlier version)
            named(msgs := _cleaned(msgs))
        out.append({"key": p.stem, "title": d.get("title") or "", "updated": d.get("updated") or 0,
                    "ids": [m["id"] for m in (msgs[:1] + msgs[-1:])],  # the first and the last: a window knows its own by them
                    "count": len(msgs), "summarised": bool(d.get("summary")), "first": _gist(first, 120)})
    out.sort(key=lambda t: t["updated"], reverse=True)
    return out


# ---------------------------------------------------------------- continue on your phone
# A conversation written out as one prompt you paste into any AI app (on your phone, or anywhere), so you can
# leave and keep talking. Nothing is sent: the page copies it, saves it as a file or hands it to the share
# sheet. It follows the export rule (app/privacy.py): private items stay out. A message that names or copies a
# private note is left out with a line saying so, [[links]] to private notes become "a private note", and
# papers that are private aren't described.
HANDOFF_CHARS = 60_000      # what most phone apps take in one paste; older turns are condensed past it
HANDOFF_LEFT_OUT = "(Left out here: this message quoted a private note.)"


def _who(n: dict) -> str:
    a = [str(x) for x in (n.get("authors") or []) if x]
    who = a[0].split(",")[0].split()[-1] if a and a[0].split() else ""
    if len(a) > 2:
        who += " et al."
    elif len(a) == 2:
        who += " and " + (a[1].split(",")[0].split() or [""])[-1]
    return who


def _paper_line(n: dict) -> str:
    bits = [b for b in (_who(n), str(n.get("year") or "")) if b]
    ident = (f"doi:{n['doi']}" if n.get("doi") else f"arXiv:{n['arxiv']}" if n.get("arxiv") else n.get("url") or "")
    return f"\"{n.get('title') or 'Untitled'}\"" + (f" ({', '.join(bits)})" if bits else "") + (f", {ident}" if ident else "")


def handoff(store, key: str, messages: list) -> dict:
    """The conversation as a prompt to paste into another AI: {text, messages, left_out, condensed}."""
    from . import privacy, topics
    key = valid_key(key)
    base = key.split("~")[0]
    msgs = [c for c in (_clean(m) for m in tidy(messages or [])) if c]
    summary = load(store, key)["summary"] if msgs else ""
    if not msgs:
        saved = load(store, key)
        msgs, summary = saved["messages"], saved["summary"]
    if not msgs:
        raise ChatError("There's nothing in this conversation yet.")
    summary = "\n".join(_FROM.sub("", ln) for ln in (summary or "").splitlines() if ln.strip() and not privacy.copies_private(ln))

    def get(nid):
        try:
            return store.get(nid)
        except (KeyError, OSError, ValueError):
            return None

    def shareable(n):
        try:
            return n is not None and not privacy.is_private(n)
        except Exception:  # can't tell: treat it as private, as every other send does
            return False

    def clean_text(t: str) -> str | None:
        t = privacy.hide_ids(privacy.scrub(t))
        return None if privacy.copies_private(t) else t  # stricter than a send: 8 copied words are enough

    # what it was about
    if base == "general":
        about = "General questions (not about my library)."
    elif base.startswith("paper-"):
        n = get(base[6:])
        about = f"The paper {_paper_line(n)}." if shareable(n) else "One of my papers (its details are private)."
        if shareable(n) and n.get("abstract"):
            about += "\n\nIts abstract:\n" + _gist(n["abstract"], 2500)
        if shareable(n) and n.get("summary") and clean_text(n["summary"]):
            about += "\n\nMy own summary of it:\n" + clean_text(n["summary"])
    elif base.startswith("topics-"):
        named = {t["slug"]: t["name"] for t in topics.nameable(store, {n["id"]: n for n in store.all() if shareable(n)})}
        names = [named[s] for s in base[7:].split("+") if s in named]
        about = f"The papers in my regions: {', '.join(names)}." if names else "The papers in some of my regions."
    else:
        about = "The papers and notes in my research library."

    left_out, papers, turns = 0, {}, []
    for m in msgs:
        text = clean_text(m["content"])
        if text is None:
            left_out += 1
            text = HANDOFF_LEFT_OUT
        who = "Me" if m["role"] == "user" else "Assistant"
        if m.get("sel") and m["sel"].get("text") and clean_text(m["sel"]["text"]):
            pg = f" (page {m['sel']['page']})" if m["sel"].get("page") else ""
            text = f"[About this passage{pg}: \"{clean_text(m['sel']['text'])}\"]\n{text}"
        for s in m.get("sources") or []:
            n = get(s["id"])
            if shareable(n) and n.get("type") == "paper":
                papers.setdefault(s["id"], _paper_line(n))
        turns.append(f"{who}:\n{text.strip()}")

    head = ("I'm continuing a conversation I started with an AI assistant in research brain, my research library "
            "app. I had to step away, so please pick up where we left off. You can't see my library, so work from "
            "what's below and ask me if you need more about a paper.\n\n"
            f"What we were talking about: {about}")
    tail = ("Please continue from here as the same assistant. Reply in one or two lines saying where we left off, "
            "then wait for my next message.")
    condensed = 0

    def build():
        parts = [head]
        if summary:
            parts.append("Earlier in the conversation (condensed):\n" + summary)
        parts.append("The conversation so far:\n\n" + "\n\n".join(turns))
        if papers:
            parts.append("Papers from my library it drew on:\n" + "\n".join(f"- {p}" for p in papers.values()))
        parts.append(tail)
        return "\n\n---\n\n".join(parts)

    text = build()
    while len(text) > HANDOFF_CHARS and len(turns) > 2:  # condense the oldest turns until it fits
        drop = 2 if len(turns) > 3 else 1
        summary = fold(summary, [{"role": "user" if t.startswith("Me:") else "assistant", "content": t.split(":\n", 1)[-1]}
                                 for t in turns[:drop]])
        turns, condensed = turns[drop:], condensed + drop
        text = build()
    if len(text) > HANDOFF_CHARS:
        text = text[:HANDOFF_CHARS].rsplit(" ", 1)[0] + " […]\n\n---\n\n" + tail
    if privacy.find_leaks(text):  # the backstop: never hand over something that copies a private note
        raise ChatError("This conversation quotes your private notes, so it can't be written out.")
    return {"text": text, "messages": len(turns), "left_out": left_out, "condensed": condensed}
