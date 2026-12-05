"""Where a paper's bibliographic details came from, as the reference list shows it (static/cite.js).

app/metadata.py keeps, on each note, the source of its record (`meta_source`: crossref, datacite, pubmed, arxiv,
openlibrary, osti, ntrs, s2, translation-server, page, zotero, or nothing), when it was looked up
(`meta_checked`) and the fields you changed afterwards (csl.custom.rb_edited). This module only reads those:

    of(note) -> {"state", "label", "source", "source_name", "checked", "edited", "tip", "lookup"}

    state "verified"     the record came from a registry or index looked up by the paper's identifier
          "zotero"       the details are Zotero's (never overwritten by a lookup; app/metadata.py)
          "page"         read from the article's web page (its citation tags, or a translation-server)
          "pdf"          no record: the details were read from the PDF's own text, proposed by the AI from its
                         first page (app/details.py), or typed
          "unconfirmed"  no record and no PDF: typed, or from a bookmark or a search result

"page", "pdf" and "unconfirmed" are the unconfirmed ones (UNCONFIRMED): a lookup may confirm them.
"""
from __future__ import annotations

REGISTRIES = {"crossref": "Crossref", "datacite": "DataCite", "pubmed": "PubMed", "arxiv": "arXiv",
              "openlibrary": "Open Library", "osti": "OSTI", "ntrs": "NASA NTRS", "s2": "Semantic Scholar"}
UNCONFIRMED = ("page", "pdf", "unconfirmed")
LABEL = {"verified": "verified", "zotero": "from Zotero", "page": "from the page", "pdf": "from the PDF", "unconfirmed": "unconfirmed"}
FIELD = {"title": "title", "authors": "authors", "year": "year", "venue": "journal", "abstract": "abstract", "url": "link"}


def _and(xs: list[str]) -> str:
    return xs[0] if len(xs) == 1 else ", ".join(xs[:-1]) + " and " + xs[-1] if xs else ""


def of(n: dict) -> dict:
    src = str(n.get("meta_source") or "")
    csl = n.get("csl") if isinstance(n.get("csl"), dict) else {}
    edited = [k for k in ((csl.get("custom") or {}).get("rb_edited") or []) if k in FIELD]
    day = str(n.get("meta_checked") or "")[:10]
    ids = bool(n.get("doi") or n.get("arxiv"))
    if src in REGISTRIES and csl:
        state, name = "verified", REGISTRIES[src]
        tip = f"Details confirmed by {name}" + (f" on {day}" if day else "") + "."
        if edited:
            tip += f" You changed the {_and([FIELD[k] for k in edited])} afterwards."
    elif src == "zotero" or (n.get("zotero_key") and not src):
        state, name = "zotero", "Zotero"
        tip = "Details as they are in your Zotero library. A lookup fills what is missing and leaves the rest as Zotero has it."
    elif src in ("page", "translation-server") and csl:
        state, name = "page", "the article's web page"
        tip = "Details read from the article's web page, not confirmed by a registry." + (" Look it up to check them." if ids else "")
    elif n.get("has_pdf"):
        state, name = "pdf", "the PDF"
        tip = ("Details read from the PDF itself (or typed), not confirmed by a registry: the title, authors or year can be wrong. "
               + ("Look it up to check them." if ids else "It has no DOI or arXiv id; a lookup tries its title."))
    else:
        state, name = "unconfirmed", ""
        tip = ("Details typed or taken from a link, not confirmed by a registry. "
               + ("Look it up to check them." if ids else "It has no DOI or arXiv id; a lookup tries its title."))
    return {"state": state, "label": LABEL[state] + (", edited" if state == "verified" and edited else ""), "source": src,
            "source_name": name, "checked": day, "edited": edited, "tip": tip, "lookup": state in UNCONFIRMED}


def counts(notes) -> dict:
    """How many papers are in each state, and how many are unconfirmed."""
    out = {k: 0 for k in LABEL}
    for n in notes:
        if n.get("type") == "paper":
            out[of(n)["state"]] += 1
    return {**out, "papers": sum(out.values()), "unconfirmed_total": sum(out[k] for k in UNCONFIRMED)}
