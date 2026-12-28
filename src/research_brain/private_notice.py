"""Telling the AI, and the user, that private notes matching a question were not shared.

Your own notes are private by default (app/privacy.py), so a hosted AI never gets them and was never told they
exist. Asked for a page "from my notes", it answered "I could not find your notes". This module finds out, on
this computer only, whether private notes match the question, and then:

    the AI is told one fixed sentence (NOTICE_OWN, NOTICE_MATCH or NOTICE_NONE): that notes of the student's that
    match are private and were not shared, and what to say about it. The sentence is the same whatever matched: it holds
    no title, no id, no text and no number, so nothing of a private note is in it. (Titles are private too:
    app/privacy.py fingerprints them and scrubs links by title.) The number is left out on purpose: the AI needs
    none to write its sentence, and exact counts, question after question, would give the AI's provider a picture
    of how much the user has written on each subject.

    the user is shown how many matched and which (the response field "withheld": {"n": 2, "ids": [...]}), in the
    answer's own footer (static/privacy.js). That goes to the page on this computer, never to an AI.

What counts as a match (any of these, for a private note, question or paper; highlights are not counted):
    named     its title (two words or more that are not everyday words: "To do" is no match for "what to do")
              is written in the question;
    similar   the note is close to the question in the library's own note vectors (the same local vectors the
              chat's note search uses): SIM alone, or SIM_OWN when the user refers to their own writing
              ("my notes", "my report", "what I wrote");
and when the user asks for their notes in so many words ("my notes", "what I wrote": _NOTES_RE, narrower than
the list above, so "help with my homework" or "in our lab" says nothing), nothing above matched, and no note of
theirs was sent (nor what they wrote in a paper's own panel, which goes with the paper), the AI is told their notes are private and that it cannot know whether any is about the question
(NOTICE_NONE; the count shown to the user is then 0: "your notes are private").

What the AI's provider can learn from the notice: that this user has private notes close to a question the user
typed and sent, one yes or no for each question, which only the user asks. Not which notes, how many, or a word of them.

An agent that may read private notes (a local model server with "private items OK for local AI" on) gets the
notes themselves, so there is no notice. Any failure here means no notice, never a failed answer, and nothing
about a note is printed.
"""
from __future__ import annotations

import os
import re

from . import privacy

SIM = float(os.environ.get("RB_PRIVATE_NOTICE_SIM", "0.45"))          # close enough on its own
SIM_OWN = float(os.environ.get("RB_PRIVATE_NOTICE_SIM_OWN", "0.18"))  # when the question says "my notes"
SIM_TFIDF, SIM_OWN_TFIDF = 0.3, 0.1                                   # the TF-IDF fallback is on another scale
MAX_IDS = 5
SHARE_HOW = "opening the note and clicking the lock in its header, which switches it from Private to Shareable"

_OWN_RE = re.compile(
    r"\b(?:my|our)\s+(?:own\s+)?(?:\w+\s+){0,2}?(?:notes?|notebook|report|write-?up|draft|summary|summaries|essay|thesis|"
    r"dissertation|project|homework|assignment|lab|journal|ideas?|thoughts|writing|manuscript|proposal)\b"
    r"|\bwhat\s+(?:did\s+|have\s+)?i\s+(?:wrote|write|written|noted?|have\s+written)\b|\bi\s+(?:wrote|noted)\b"
    r"|\bnotes?\s+(?:i|we)\s+(?:wrote|took|made)\b",
    re.I)
# asking for the notes themselves: the only questions that are told "your notes are private" when nothing matched
_NOTES_RE = re.compile(
    r"\b(?:my|our)\s+(?:own\s+)?(?:\w+\s+){0,2}?(?:notes?|notebook)\b"
    r"|\bwhat\s+(?:did\s+|have\s+)?i\s+(?:wrote|write|written|noted?|have\s+written)\b"
    r"|\bnotes?\s+(?:i|we)\s+(?:wrote|took|made)\b",
    re.I)

_SAY_END = (", so you answered without them (from the library text you were given, if any, and general knowledge), "
            "and that they can share a note with the AI by " + SHARE_HOW + ". Do not say you could not find their "
            "notes, and do not guess what the notes say.")
_SAY = "that their notes on this are private" + _SAY_END
NOTICE_OWN = ("\n\nPRIVATE NOTES: the student has notes of their own that match this question, but they are marked "
              "private in the app, so they were NOT shared with you: you have none of their text and none of their "
              "titles. Tell the student so in one or two plain sentences at the start of your answer: " + _SAY)
NOTICE_MATCH = ("\n\nPRIVATE NOTES: the student has notes of their own that match this question, but they are marked "
                "private in the app, so they were NOT shared with you: you have none of their text and none of their "
                "titles. Answer the question as usual, and add one short sentence at the end: " + _SAY)
NOTICE_NONE = ("\n\nPRIVATE NOTES: the student asks about notes of their own. They have notes that are marked private "
               "in the app, so those were NOT shared with you: you have none of their text and none of their titles, "
               "and you cannot know whether any of them is about this question. Tell the student so in one or two "
               "plain sentences at the start of your answer: that their notes are private" + _SAY_END)
NOTICES = (NOTICE_OWN, NOTICE_MATCH, NOTICE_NONE)


def refers_to_own(question: str) -> bool:
    """Whether the question speaks of the user's own writing ("from my notes", "my project report")."""
    return bool(_OWN_RE.search(question or ""))


def _norm(s: str) -> str:
    return " ".join(privacy.words(s or ""))


def went_along(context: str, by_id: dict, agent) -> dict:
    """What the page says went to the AI with an answer beside the papers (the response field "sent", static/privacy.js):
    {"notes": the papers whose notes or summary of yours are in the context, "private": True when the AI may read private
    items}. What you write in a paper's own panel belongs to the paper and goes with it."""
    said, notes = None, []
    for i in privacy.mentioned_ids(context, limit=2000):
        n = by_id.get(i) or {}
        mine = [" ".join(str(n.get(k) or "").split())[:60] for k in ("summary", "body")] if n.get("type") == "paper" else []
        if any(mine):
            said = said or " ".join(context.split())
            if any(m and m in said for m in mine):
                notes.append(i)
    return {**({"notes": notes[:200]} if notes else {}), **({"private": True} if privacy.local_exception(agent) else {})}


def matches(question: str, idx: dict, embedder, sent_ids=(), sent_notes=()) -> dict | None:
    """{"n": how many private notes match, "ids": the first few, "own": the question refers to the user's own
    writing}, or None when there is nothing to say. Runs on this computer; the result's ids never go to an AI."""
    by_id = idx.get("by_id") or {}
    priv = [i for i in privacy.private_ids() if i in by_id and by_id[i].get("type") != "fragment"]
    if not priv:
        return None
    own = refers_to_own(question)
    found: dict[str, float] = {}
    qn = f" {_norm(question)} "
    for i in priv:
        t = _norm(by_id[i].get("title") or "")
        if len(t.split()) >= 2 and sum(w not in privacy.STOP for w in t.split()) >= 2 and f" {t} " in qn:
            found[i] = 2.0
    m, ids = idx.get("m"), idx.get("ids") or []
    if m is not None and embedder is not None:
        # without the words that only say whose it is ("my notes"): they would match any note titled "... notes"
        qv = embedder.embed_query(_OWN_RE.sub(" ", question).strip() or question)
        if qv is not None and qv.shape[0] == m.shape[1]:
            tfidf = getattr(embedder, "kind", "") == "tfidf"
            bar = (SIM_OWN_TFIDF if own else SIM_TFIDF) if tfidf else (SIM_OWN if own else SIM)
            sims = m @ qv
            wanted = set(priv)
            for row, nid in enumerate(ids):
                if nid in wanted and float(sims[row]) >= bar:
                    found[nid] = max(found.get(nid, 0.0), float(sims[row]))
    if found:
        order = sorted(found, key=lambda i: -found[i])
        return {"n": len(order), "ids": order[:MAX_IDS], "own": own}
    if _NOTES_RE.search(question or "") and not sent_notes and not any(by_id.get(i, {}).get("type") not in (None, "paper") for i in sent_ids):
        return {"n": 0, "ids": [], "own": True}  # "my notes", none sent, and the user's notes are private
    return None


def apply(context: str, question: str, extra: dict, idx_fn, embedder, agent) -> str:
    """The context with the notice after it when private notes that match were withheld from this agent, and
    extra["withheld"] for the page, with extra["sent"] (went_along). Unchanged otherwise, and on any failure."""
    try:
        extra.pop("withheld", None)
        extra.pop("sent", None)
        if agent is None:
            return context
        if sent := went_along(context, idx_fn().get("by_id") or {}, agent):
            extra["sent"] = sent
        if privacy.local_exception(agent):
            return context  # one that reads private notes: it has them
        got = matches(question, idx_fn(), embedder, [s.get("id") for s in extra.get("sources") or []],
                      (extra.get("sent") or {}).get("notes") or ())
        if not got:
            return context
        extra["withheld"] = {"n": got["n"], "ids": got["ids"]}
        return context + (NOTICE_NONE if not got["n"] else NOTICE_OWN if got["own"] else NOTICE_MATCH)
    except Exception as e:  # noqa: BLE001  (the type only: a message could quote a note)
        print(f"[research_brain] private notes notice skipped: {type(e).__name__}")
        return context
