"""The record of a deep run (Deep research, or a Thorough or Exhaustive novelty check), for a methods section.

A deep run (app/deepsearch.py, run through app/novelty.py) keeps a coverage log on the run: each search with
the index it was sent to, when (UTC), how many records it returned and how many were taken, the records before
and after one entry per paper was kept, each screening pass, each round of following citations, and the papers
whose full text was sought and read. at_start() adds what the run can't tell later: the app's version, the AI
agent and model that screened, the limits of the depth, the filters each index was sent.

    record(run)        the whole record as data (JSON-able); a number that was not kept is None
    methods(rec)       a paragraph of plain prose with the numbers filled in
    flow(rec)          the PRISMA-style flow: rows of {stage, step, n, note}
    flow_markdown(rec) the flow as a Markdown table;  document(rec): paragraph + tables, as Markdown
    queries_csv(rec)   one row per search sent
    data_json(rec)     the record, the flow and the paragraph in one JSON file

Nothing here counts anything again or fills a gap: every number is read from the stored run, and a number the
run did not keep (a run made before records were kept, a stage a stopped run never reached) is None in the data
and "not recorded" in the prose, and is listed under not_recorded.
"""
from __future__ import annotations

import csv
import datetime as dt
import io
import json
import re

RECORD_VERSION = 1
NR = "not recorded"

# what each index is asked for besides the words (app/scout.py search_openalex and search_arxiv, app/deepsearch.py
# search_s2); {since} is deepsearch.SINCE
FILTERS = {
    "OpenAlex": "published on or after {since}; document types article, preprint and review; most relevant first",
    "arXiv": "published on or after {since}; most relevant first",
    "Semantic Scholar": "no date or document type filter; most relevant first",
}
OTHER_FILTER = "published on or after {since}"
FAMILY = {"tfidf": "TF-IDF text similarity", "dense": "embedding similarity"}


def model_of(agent) -> dict | None:
    """{agent, agent_id, model} of an AI agent (app/agents): model is the one chosen in Settings, "" when the
    agent's own default is used (its name is then not known to the app)."""
    if agent is None:
        return None
    name = ""
    try:
        from . import agents
        name = agents.model_for(getattr(agent, "id", "") or "") or ""
    except Exception:
        name = ""
    return {"agent": str(getattr(agent, "name", "") or ""), "agent_id": str(getattr(agent, "id", "") or ""), "model": str(name)}


def at_start(*, depth: str, family: str, ai: bool, model: dict | None, online: bool, sources: list[str]) -> dict:
    """What is kept on a deep run when it starts (the run's `record`)."""
    from . import __version__, deepsearch, novelty
    d = deepsearch.depth_of(depth) or {}
    fam = "tfidf" if (family or "tfidf") == "tfidf" else "dense"
    since = deepsearch.SINCE.isoformat()
    return {"version": RECORD_VERSION, "app_version": __version__, "times": "UTC",
            "screening": {"by_ai": bool(ai), "model": model if ai else None, "batch": deepsearch.BATCH,
                          "local": FAMILY[fam], "local_floor": novelty.RELATED[fam],
                          "criterion": "does the paper bear on the topic, from its title and abstract: high, some or no"},
            "limits": {k: d.get(k) for k in ("label", "per_query", "refine", "rounds", "seeds", "refs", "cited", "screen", "read")},
            "filters": {"since": since, "language": "none", "online": bool(online),
                        "by_source": {s: (FILTERS.get(s) or OTHER_FILTER).format(since=since) for s in sources}},
            "saturation": deepsearch.SATURATED, "duplicates": "one entry per paper, matched by DOI, arXiv id or title"}


# ---------------------------------------------------------------- the record
def _n(d, *keys):
    """d[k1][k2]... as an int, or None when it isn't there (never 0 for a missing number)."""
    for k in keys:
        if not isinstance(d, dict) or k not in d:
            return None
        d = d[k]
    return d if isinstance(d, int) and not isinstance(d, bool) else None


def is_deep(run: dict) -> bool:
    return (run or {}).get("depth") in ("thorough", "exhaustive")


def record(run: dict) -> dict:
    """The record of a deep run, from what the run stored. Raises ValueError for a run that is not a deep run."""
    if not is_deep(run):
        raise ValueError("Only Deep research and Thorough or Exhaustive checks keep a record of their searches.")
    cov = run.get("coverage") if isinstance(run.get("coverage"), dict) else {}
    kept = run.get("record") if isinstance(run.get("record"), dict) else {}
    f = cov.get("funnel") if isinstance(cov.get("funnel"), dict) else {}
    recs = cov.get("records") if isinstance(cov.get("records"), dict) else {}
    missing: list[str] = []

    def need(v, what):
        if v is None and what not in missing:
            missing.append(what)
        return v

    queries = []
    for s in cov.get("searches") or []:
        if not isinstance(s, dict):
            continue
        queries.append({"stage": s.get("stage") or "", "query": s.get("query") or "", "source": s.get("source") or "",
                        "sent_at": need(s.get("at") or None, "the time each search was sent"),
                        "asked": need(_n(s, "asked"), "how many results each search asked for"),
                        "returned": _n(s, "found"), "taken": need(_n(s, "taken"), "how many of each search's results were taken"),
                        "new": _n(s, "new"), "error": s.get("error") or ""})
    found = need(_n(f, "found"), "the number of unique records")
    lib, srch, cit, dropped = (_n(recs, k) for k in ("library", "searches", "citations", "dropped"))
    for v, what in ((srch, "the records the searches returned, before duplicates were removed"),
                    (lib, "the records that came from your own library"),
                    (cit, "the records that came from following citations, before duplicates were removed"),
                    (dropped, "the records dropped for having no title or being the paper under study")):
        need(v, what)
    identified = None if None in (lib, srch, cit) else lib + srch + cit
    duplicates = None if None in (identified, dropped, found) else identified - dropped - found
    need(duplicates, "the number of duplicates removed")
    by_ai, locally = _n(f, "screened_by_ai"), _n(f, "screened_locally")
    relevant, high = _n(f, "relevant"), _n(f, "high")
    excluded = need(_n(f, "excluded"), "the number of records excluded at screening")
    excluded_ai = _n(f, "excluded_by_ai")
    ft = cov.get("full_text") if isinstance(cov.get("full_text"), dict) else {}
    sought = need(_n(ft, "sought"), "how many full texts were sought")
    not_retrieved = need(_n(ft, "not_retrieved"), "how many full texts could not be retrieved")
    passes = [{"stage": x.get("stage") or "", "at": x.get("at") or None, "screened": _n(x, "screened"), "by_ai": _n(x, "by_ai"),
               "locally": _n(x, "locally"), "kept": _n(x, "kept"), "excluded": _n(x, "excluded")}
              for x in (cov.get("screens") or []) if isinstance(x, dict)] if "screens" in cov else None
    need(passes, "the screening passes one by one")
    rounds = [{"round": _n(x, "round"), "at": need(x.get("at") or None, "the time each citation round began"),
               "followed": _n(x, "seeds"), "records": need(_n(x, "records"), "the records each citation round returned"),
               "new": _n(x, "found"), "new_relevant": _n(x, "new_relevant")}
              for x in (cov.get("rounds") or []) if isinstance(x, dict)]
    need(kept.get("app_version") or None, "the version of the app")
    scr = kept.get("screening") if isinstance(kept.get("screening"), dict) else None
    need(scr, "the AI agent and model that screened")
    need(kept.get("filters") or None, "the filters each index was sent")
    need(kept.get("limits") or None, "the limits of the depth")
    counts = run.get("counts") if isinstance(run.get("counts"), dict) else {}
    report = run.get("report") or ""
    handles = {p.get("handle") for p in (run.get("papers") or []) if isinstance(p, dict) and p.get("handle")}
    cited = len({h for h in re.findall(r"\bP\d+\b", report) if h in handles}) if report else None
    outcome = ({"kind": "report", "relevant_listed": _n(counts, "relevant"), "cited_in_report": cited} if run.get("kind") == "topic"
               else {"kind": "novelty", "very_close": _n(counts, "close"), "overlapping": _n(counts, "partial"),
                     "background": _n(counts, "background")})
    return {
        "record_version": RECORD_VERSION,
        "run": {"id": run.get("id") or "", "kind": "Deep research" if run.get("kind") == "topic" else "Deep novelty check",
                "depth": run.get("depth"), "subject": " ".join(f"{run.get('title') or ''} {run.get('idea') or ''}".split())[:600],
                "started_at": run.get("started_at") or None, "finished_at": run.get("finished_at") or None, "times": "UTC",
                "status": run.get("status") or "", "stopped_early": bool(run.get("stopped")), "online": bool(run.get("online")),
                "aspects": [p.get("name") or "" for p in (run.get("parts") or []) if isinstance(p, dict)]},
        "app_version": kept.get("app_version") or None,
        "screening": scr,
        "limits": kept.get("limits") or None,
        "filters": kept.get("filters") or None,
        "duplicates_rule": kept.get("duplicates") or None,
        "sources": list(cov.get("sources") or []),
        "queries_given": list(run.get("queries") or []),
        "queries_added_by_ai": list(cov.get("refined") or []),
        "queries": queries,
        "counts": {
            "records": {"from_searches": srch, "from_library": lib, "from_citations": cit, "identified": identified,
                        "dropped_no_title_or_own_paper": dropped, "duplicates_removed": duplicates, "unique": found},
            "screening": {"by_ai": by_ai, "locally": locally, "not_screened": _n(f, "not_screened"), "excluded": excluded,
                          "excluded_by_ai": excluded_ai,
                          "excluded_locally": None if None in (excluded, excluded_ai) else excluded - excluded_ai,
                          "relevant": relevant, "directly_on_topic": high,
                          "useful": None if None in (relevant, high) else relevant - high},
            "full_text": {"sought": sought, "not_retrieved": not_retrieved, "read_in_full": _n(f, "read_in_full"),
                          "most_relevant_from_abstract_only": _n(f, "abstract_only")},
            "outcome": outcome,
        },
        "exclusion_reasons": ("Screening gives one judgement per record (bears on the topic: high, some or no), not a reason: "
                              "every excluded record was judged not to bear on the topic from its title and abstract."),
        "screening_passes": passes,
        "citation_rounds": rounds,
        "saturated": bool(cov.get("saturated")) if "saturated" in cov else None,
        "read_in_full": [{k: x.get(k) or "" for k in ("title", "year", "doi", "arxiv", "from")} for x in (cov.get("read") or []) if isinstance(x, dict)],
        "not_retrieved": [{k: x.get(k) or "" for k in ("title", "doi", "arxiv", "why")} for x in (cov.get("unread") or []) if isinstance(x, dict)],
        "problems": list(run.get("errors") or []),
        "not_recorded": missing,
    }


# ---------------------------------------------------------------- the paragraph
def _num(v) -> str:
    return NR if v is None else f"{v:,}"


def _things(n, one: str, many: str | None = None) -> str:
    return f"{_num(n)} {one if n == 1 else (many or one + 's')}"


def _list(xs: list[str]) -> str:
    xs = [x for x in xs if x]
    return xs[0] if len(xs) == 1 else ", ".join(xs[:-1]) + " and " + xs[-1] if xs else ""


def _when(a: str | None, b: str | None) -> str:
    try:
        x = dt.datetime.fromisoformat(a).astimezone(dt.timezone.utc)
    except (TypeError, ValueError):
        return f"at a time that was {NR}"
    day = f"{x.day} {x.strftime('%B %Y')}"
    try:
        y = dt.datetime.fromisoformat(b).astimezone(dt.timezone.utc)
    except (TypeError, ValueError):
        return f"on {day} (started {x:%H:%M} UTC)"
    if y.date() == x.date():
        return f"on {day} ({x:%H:%M} to {y:%H:%M} UTC)" if (x.hour, x.minute) != (y.hour, y.minute) else f"on {day} (at {x:%H:%M} UTC)"
    return f"from {day} {x:%H:%M} UTC to {y.day} {y.strftime('%B %Y')} {y:%H:%M} UTC"


def _screener(scr: dict | None) -> str:
    if not scr:
        return f"an AI model (which one was {NR})"
    m = scr.get("model") or {}
    if not m.get("agent"):
        return f"an AI model (which one was {NR})"
    return f"an AI model ({m['agent']}, {'model ' + m['model'] if m.get('model') else 'its default model, whose name the app does not know'})"


def methods(rec: dict) -> str:
    """The methods paragraph: plain prose, every number from the record, "not recorded" where there is none."""
    run, c = rec["run"], rec["counts"]
    r, s, ft = c["records"], c["screening"], c["full_text"]
    lim, flt, scr = rec.get("limits") or {}, rec.get("filters") or {}, rec.get("screening")
    qs = rec["queries"]
    words = list(dict.fromkeys(q["query"] for q in qs))
    added = [q for q in rec["queries_added_by_ai"] if q in words]
    sources = rec["sources"] or list(dict.fromkeys(q["source"] for q in qs))
    out = [f"The literature search was run {_when(run['started_at'], run['finished_at'])} with research brain"
           f"{' ' + rec['app_version'] if rec['app_version'] else ' (version ' + NR + ')'} "
           f"({run['kind']}, {lim.get('label') or str(run['depth']).capitalize()} depth)."]
    if not run["online"]:
        out.append("No paper index was searched: only the papers in the researcher's own library were examined.")
    elif qs:
        failed = sum(1 for q in qs if q["error"])
        out.append(f"{_things(len(words), 'search query', 'search queries')} "
                   + (f"({len(words) - len(added)} given by the researcher and {len(added)} proposed by the AI model from the titles of the first relevant papers) "
                      if added else "")
                   + f"{'was' if len(words) == 1 else 'were each'} sent to {_list(sources)}, {_things(len(qs), 'search', 'searches')} in all"
                   + (f", asking for up to {_num(lim.get('per_query'))} results each" if lim else f"; how many results each asked for was {NR}")
                   + (f" ({_things(failed, 'search')} failed and returned nothing)." if failed else "."))
        if flt:
            by = flt.get("by_source") or {}
            out.append("Filters: " + "; ".join(f"{k}: {v}" for k, v in by.items()) + ". No language filter was applied.")
        else:
            out.append(f"The date range and filters sent to the indexes were {NR}.")
    out.append(f"The searches returned {_things(r['from_searches'], 'record')}, {_num(r['from_library'])} came from the researcher's own library "
               f"and {_num(r['from_citations'])} from following citations: {_things(r['identified'], 'record')} identified. "
               f"After {_things(r['duplicates_removed'], 'duplicate')} {'was' if r['duplicates_removed'] == 1 else 'were'} removed "
               f"({rec.get('duplicates_rule') or 'one entry per paper'}) and {_num(r['dropped_no_title_or_own_paper'])} dropped "
               f"(no title, or the paper under study), {_things(r['unique'], 'unique record')} remained.")
    if scr and not scr.get("by_ai"):
        how = f"No AI model screened them: all {_num(s['locally'])} were ranked on the researcher's computer by {scr.get('local') or 'text similarity'} to the topic (kept at a score of {scr.get('local_floor')} or more)."
    else:
        local = f"{(scr or {}).get('local') or 'text similarity'} to the topic" + (f", kept at a score of {scr['local_floor']} or more" if scr and scr.get("local_floor") is not None else "")
        how = (f"Titles and abstracts of {_things(s['by_ai'], 'record')} were screened by {_screener(scr)} for whether the paper bears on the topic"
               + (f", up to the depth's limit of {_num(lim.get('screen'))}" if lim.get("screen") else "")
               + f"; {_num(s['locally'])} more were ranked on the researcher's computer ({local}).")
    out.append(how)
    out.append(f"{_things(s['excluded'], 'record')} {'was' if s['excluded'] == 1 else 'were'} excluded as not bearing on the topic "
               f"({_num(s['excluded_by_ai'])} by the AI model, {_num(s['excluded_locally'])} by the ranking; no reason is given per record) and "
               f"{_num(s['relevant'])} kept as relevant, {_num(s['directly_on_topic'])} of them directly on the topic."
               + (f" {_things(s['not_screened'], 'record')} {'was' if s['not_screened'] == 1 else 'were'} not screened." if s.get("not_screened") else ""))
    rounds = rec["citation_rounds"]
    if rounds:
        parts = "; ".join(f"round {x['round']}: {_things(x['followed'], 'paper')} followed, {_things(x['records'], 'record')} returned, "
                          f"{_num(x['new'])} new, {_num(x['new_relevant'])} new and relevant" for x in rounds)
        end = ("The rounds ended at saturation, when a round added almost no new relevant record." if rec["saturated"]
               else "The rounds ended at the depth's limit, and the last one still found new relevant records." if rec["saturated"] is False
               else f"Whether the rounds reached saturation was {NR}.")
        out.append(f"The reference lists and citing papers of the most relevant records were followed through OpenAlex for {_things(len(rounds), 'round')} ({parts}). {end}")
    elif run["online"]:
        out.append("No round of following citations was completed.")
    out.append(f"Full text was sought for {_num(ft['sought'])} of the most relevant records; {_num(ft['read_in_full'])} "
               f"{'was' if ft['read_in_full'] == 1 else 'were'} read in full (the researcher's own copy or a free legal copy) and "
               f"{_num(ft['not_retrieved'])} could not be retrieved and {'was' if ft['not_retrieved'] == 1 else 'were'} judged from the abstract only.")
    o = c["outcome"]
    if o["kind"] == "report":
        out.append(f"The report lists {_things(o['relevant_listed'], 'relevant record')}"
                   + (f" and cites {_num(o['cited_in_report'])} of them." if o["cited_in_report"] is not None else "; no report was written."))
    else:
        out.append(f"Compared with the idea, {_num(o['very_close'])} {'was' if o['very_close'] == 1 else 'were'} judged very close, "
                   f"{_num(o['overlapping'])} overlapping in part and {_num(o['background'])} background.")
    if run["stopped_early"]:
        out.append("The run was stopped early by the researcher, so later stages are incomplete.")
    if run["status"] == "error":
        out.append("The run ended with an error, so the counts describe an incomplete search.")
    out.append("Screening was a single pass with no second screener, and the indexes can miss very recent, non-English and unindexed work.")
    if rec["not_recorded"]:
        out.append("Not recorded for this run: " + "; ".join(rec["not_recorded"]) + ".")
    return " ".join(out)


# ---------------------------------------------------------------- the flow
def flow(rec: dict) -> list[dict]:
    """The PRISMA-style flow as rows {stage, step, n, note}; n is None where the run did not keep the number."""
    c = rec["counts"]
    r, s, ft, o = c["records"], c["screening"], c["full_text"], c["outcome"]
    rows = [("Identification", "Records returned by the searches", r["from_searches"], _list(rec["sources"])),
            ("Identification", "Records from the researcher's own library", r["from_library"], ""),
            ("Identification", "Records from following citations", r["from_citations"], f"{len(rec['citation_rounds'])} round(s)"),
            ("Identification", "Records identified", r["identified"], ""),
            ("Identification", "Records dropped (no title, or the paper under study)", r["dropped_no_title_or_own_paper"], ""),
            ("Identification", "Duplicates removed", r["duplicates_removed"], rec.get("duplicates_rule") or ""),
            ("Identification", "Unique records", r["unique"], ""),
            ("Screening", "Screened by the AI model (title and abstract)", s["by_ai"], ""),
            ("Screening", "Ranked on the researcher's computer instead", s["locally"], ""),
            ("Screening", "Not screened", s["not_screened"], ""),
            ("Screening", "Excluded: not bearing on the topic", s["excluded"], "no reason per record"),
            ("Screening", "Excluded by the AI model", s["excluded_by_ai"], ""),
            ("Screening", "Excluded by the ranking", s["excluded_locally"], ""),
            ("Screening", "Kept as relevant", s["relevant"], ""),
            ("Screening", "Directly on the topic", s["directly_on_topic"], ""),
            ("Screening", "Useful (a method, a related setting, background)", s["useful"], ""),
            ("Full text", "Full text sought", ft["sought"], ""),
            ("Full text", "Full text not retrieved", ft["not_retrieved"], "judged from the abstract"),
            ("Full text", "Read in full", ft["read_in_full"], "")]
    if o["kind"] == "report":
        rows += [("Included", "Relevant records listed with the report", o["relevant_listed"], ""),
                 ("Included", "Records the report cites", o["cited_in_report"], "" if o["cited_in_report"] is not None else "no report was written")]
    else:
        rows += [("Included", "Very close to the idea", o["very_close"], ""), ("Included", "Overlapping in part", o["overlapping"], ""),
                 ("Included", "Background", o["background"], "")]
    return [{"stage": a, "step": b, "n": n, "note": note} for a, b, n, note in rows]


def _cell(v) -> str:
    return str(v if v is not None else NR).replace("|", "\\|").replace("\n", " ")


def _table(head: list[str], rows: list[list]) -> str:
    return "\n".join(["| " + " | ".join(head) + " |", "|" + "|".join("---" for _ in head) + "|"]
                     + ["| " + " | ".join(_cell(x) for x in row) + " |" for row in rows])


def flow_markdown(rec: dict) -> str:
    return _table(["Stage", "Step", "Records", "Note"], [[x["stage"], x["step"], x["n"], x["note"]] for x in flow(rec)])


def document(rec: dict) -> str:
    """The paragraph, the flow, the citation rounds, the screening passes and every search, as one Markdown file."""
    out = ["# Search methods", "", methods(rec), "", "## Flow of records", "", flow_markdown(rec)]
    if rec["citation_rounds"]:
        out += ["", "## Citation rounds", "", _table(["Round", "Began (UTC)", "Papers followed", "Records returned", "New records", "New and relevant"],
                                                     [[x["round"], x["at"], x["followed"], x["records"], x["new"], x["new_relevant"]] for x in rec["citation_rounds"]])]
    if rec["screening_passes"]:
        out += ["", "## Screening passes", "", _table(["After", "At (UTC)", "Screened", "By the AI model", "By the ranking", "Kept", "Excluded"],
                                                      [[x["stage"], x["at"], x["screened"], x["by_ai"], x["locally"], x["kept"], x["excluded"]] for x in rec["screening_passes"]])]
    if rec["queries"]:
        out += ["", "## Searches", "", _table(["Search", "Index", "Sent (UTC)", "Asked for", "Returned", "Taken", "New records", "Stage"],
                                              [[q["query"], q["source"], q["sent_at"], q["asked"], "failed" if q["error"] else q["returned"],
                                                q["taken"], q["new"], q["stage"]] for q in rec["queries"]])]
    if rec["read_in_full"]:
        out += ["", "## Read in full", ""] + [f"- {x['title']}" + (f" ({x['year']})" if x.get("year") else "")
                                             + (f", doi:{x['doi']}" if x.get("doi") else f", arXiv:{x['arxiv']}" if x.get("arxiv") else "")
                                             + (f": {x['from']}" if x.get("from") else "") for x in rec["read_in_full"]]
    return "\n".join(out) + "\n"


def queries_csv(rec: dict) -> str:
    """One row per search sent. An empty cell is a number the run did not keep."""
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(["stage", "query", "source", "sent_at_utc", "asked", "returned", "taken", "new_records", "error"])
    for q in rec["queries"]:
        w.writerow(["" if q[k] is None else q[k] for k in ("stage", "query", "source", "sent_at", "asked", "returned", "taken", "new", "error")])
    return buf.getvalue()


def data_json(rec: dict) -> str:
    return json.dumps({**rec, "flow": flow(rec), "methods": methods(rec)}, ensure_ascii=False, indent=1) + "\n"


def filename(rec: dict, ext: str) -> str:
    day = str(rec["run"].get("started_at") or "")[:10] or "undated"
    return f"search-record-{day}-{re.sub(r'[^A-Za-z0-9]', '', rec['run']['id'])[:12] or 'run'}.{ext}"
