# research_brain — API contract

Local FastAPI server on http://127.0.0.1:8765. Frontend is static files in `static/`
served at `/` (index.html, app.js, style.css). All JSON. Errors: HTTP 4xx/5xx with
`{"detail": "<message>"}`.

Every request first passes the checks in src/research_brain/security.py (SECURITY.md has the reasons):
- `Host` must be `127.0.0.1`, `localhost`, `[::1]` (any port), else **421**; the request must come from
  this computer, else **403**.
- An `Origin`, if sent, must be this app (same host and port) or the research_brain extension, else **403**.
  Browser requests with `Sec-Fetch-Site: cross-site`/`same-site` and no Origin get **403** unless they are
  top-level navigations. One that says it is for showing something (`Sec-Fetch-Dest: image`, `video`, `style`, ...)
  gets **403** except on the routes in `SHOWABLE` (src/research_brain/security.py). Clients that send neither header (curl, scripts) are fine.
- POST/PUT/PATCH/DELETE bodies must be `application/json` (or `multipart/form-data` on the PDF uploads,
  `application/pdf` / `application/zip` on the raw-body imports), else **415**.
- Bodies over `RB_MAX_JSON_MB` (16) or uploads over `RB_MAX_UPLOAD_MB` (300) get **413**.

## Data model: Note

```json
{
  "id": "attention-is-all-you-need-2017",   // slug, stable
  "type": "paper" | "note",
  "title": "string",
  "authors": ["string"],                     // papers; [] for notes
  "year": 2017 | null,
  "venue": "string" | "",
  "doi": "string" | "",
  "arxiv": "string" | "",
  "s2_id": "string" | "",                    // Semantic Scholar paperId
  "url": "string" | "",
  "abstract": "string" | "",
  "summary": "string",                       // USER-written 2-3 sentences (markdown + $LaTeX$)
  "body": "string",                          // user's free notes (markdown + $LaTeX$ / $$...$$)
  "tags": ["string"],
  "links": ["note-id"],                      // manual links (undirected; stored on both sides)
  "cites": ["note-id"],                      // papers: library papers this one cites (Semantic Scholar references; directed)
  "status": "" | "to-read" | "reading" | "read" | "later" | "not-relevant",   // reading status; new papers start "to-read"
  "question_status": "" | "open" | "answered" | "parked",   // type "question" only (see "Open questions"); "" otherwise
  "answer": "string",                        // questions: the user's current answer / thinking (markdown + $LaTeX$, [[links]])
  "last_seen": "ISO8601" | "",               // questions: when the user last looked at the evidence
  "saved_because": "string",                 // the user's one-line "why I kept this"
  "topics": [{"slug","name"}],               // GET/PUT responses: topics this note belongs to
  "has_pdf": true | false,
  "has_text": true | false,                  // extracted full text available for Claude
  "source": "" | "linked" | "pdf",           // papers: "linked" = link + text, no PDF file kept (see "Linked papers")
  "csl": {CSL-JSON item} | null,             // papers: the bibliographic record (see "Paper metadata")
  "meta_source": "" | "crossref" | "datacite" | "arxiv" | "pubmed" | "openlibrary" | "osti" | "ntrs"
               | "translation-server" | "s2" | "page" | "zotero",
  "meta_checked": "ISO8601" | "",            // when the record was last resolved
  "_extra": {"citekey": "string", ...},      // frontmatter properties the app doesn't model; `citekey` = the paper's
                                             // citation key once copied/exported or set (see "Citing")
  "created": "ISO8601",
  "updated": "ISO8601",
  "critique": {"text": "markdown", "at": "ISO8601", "summary_snapshot": "string"} | null,   // the latest
  "critiques": [{"text", "at", "summary_snapshot"}]   // every critique, oldest first (see "Critique history")
}
```

## Endpoints

Every request from this computer carries the local access token (src/research_brain/localauth.py; SECURITY.md): the header
`X-RB-Token: <contents of local-token in the data folder>` from a program, or the cookie a browser gets at
`GET /enter?t=<ticket>&next=<path>` (the address `research-brain link` prints). Without it: `401`. Public:
`/static/*`, `/manifest.webmanifest`, `/enter`, `POST /api/local/unlock {next}` (the server opens the app in the
owner's browser), `POST /api/extension/connect {code}` → `201 {key, token}` (the browser extension, from its
own origin, trades a one-time code from `POST /api/extension/code` for its key, sent as `Authorization: Bearer`),
`GET /api/heartbeat`, and `GET /api/status`, which answers only `{"running": true}` without the token.
`POST /api/extension/open {next}` → `{url}`: a one-time `/enter` address for a tab (the extension's key only).

- `GET /api/status` → `{"claude": {"available": bool, "path": str|null, "detail": str},
   "embedder": "sentence-transformers:<model>" | "tfidf", "notes": int, "vault": str}`

- `GET /api/graph` →
  ```json
  {"nodes": [{"id","type","title","year","authors","tags","degree"}],
   "links": [{"source","target"}],                       // manual links, deduped
   "similar": [{"source","target","score"}]}             // semantic: for each node its top-5 neighbours, deduped, score in [0,1]
  ```
  `"embedder"` field also included. Frontend filters `similar` by a threshold slider
  (default 0.45 for sentence-transformers, 0.15 for tfidf — use `GET /api/status` embedder to pick).

- `GET /api/notes/{id}` → Note + `"similar": [{"id","title","type","score"}]` (top 8).
- `POST /api/notes` body `{"type":"note"|"paper","title", ...any Note fields}` → Note (201).
- `PUT /api/notes/{id}` body: partial Note fields (`title, summary, body, tags, authors, year, venue, url, abstract`) → Note.
  A Note carries `revs` (a short hash of each text field: `body, title, summary, abstract, answer, quote,
  saved_because, authors, year, venue, url, locator, page`). Send
  them back as `base_revs` with a save: if a field being saved was changed on disk since (another window or
  device, Obsidian, the app itself), the answer is `409 {code: "stale_note", detail, fields, theirs: {field:
  text on disk}, revs, updated}` and nothing is saved. With `"force": true` the save goes through and what was
  on disk is kept as a version first. Without `base_revs` a save is not checked (as before). With `tags`, send the
  ones it started from as `tags_was`: what was added and taken away is done to the tags that are there now.
  A window that closes sends `leaving` (the fields of its save still on the way) and `else_new` (the note's other fields):
  a refused save is then kept as a version, and with no file of the note any more the text becomes a new
  note, `{"new_note": id}`. Both are said in `/api/status` `told`. `kept_as` is an id for the copy the window keeps in the
  browser; `GET /api/kept/{id}` → `{saved}` says later whether that request was saved (the last 200 are known; an evidence
  note's save takes it too).
  `library` (the `vault` of `/api/status` that the window opened; also with `POST /api/notes`, `PUT /api/chats/{key}`,
  `PATCH /api/fragments/{id}` and an evidence note's save) makes the answer a `409`, with nothing saved, when another library
  is open here by now.
- Versions of a note's text (`src/research_brain/versions.py`; the newest 20 per note, in `<library>/.versions/`):
  `GET /api/notes/{id}/versions` → `{versions: [{id, at, why, title, chars, words, preview}], keep}`;
  `GET /api/notes/{id}/versions/{vid}` → `{id, at, why, title, body, tags, other: {what else of it the note doesn't say now, its title too}}`;
  `POST /api/notes/{id}/versions/{vid}/restore` → Note (its title, text and tags from that version; what was
  there is kept as a version first); `POST /api/notes/{id}/versions` body `{fields: {body?, title?, ...}}` →
  `201 {id}` keeps text that was never saved as a version.
- `POST /api/notes/{id}/put-back` → Note: a note whose file was wiped or cut short (`_torn` in what the API returns, with the
  text as it was last read) gets that text back in its file; what the file held goes to the library's `.trash/`. `409` when
  nothing of it is known (`_lost`). Until then saving it answers `409 {code: "torn_note", why, lost}`. Restoring a version works for such a note too, and deleting it puts its last-read text in the trash.
- `GET /api/offline` → `{offline, env, covers: [...], not_covered}`; `PUT /api/offline` body `{"on": bool}` → the
  same. With Offline on, the app sends no request to the internet (`src/research_brain/netgate.py`; the AI you chose is
  separate), and the endpoints that need one answer 503 or go on with what is on this computer.
- `DELETE /api/notes/{id}` → `{"ok": true}` (moved to `vault/.trash/`). With `?pdf=keep` the PDF moves to
  `<papers folder>/Removed from library/` (`"pdf": "kept", "path"`), with `?pdf=trash` to the computer's Trash
  (`"pdf": "trash"`). The answer carries `"restore": {"token"}` when the note can be brought back whole: always,
  except when its PDF went to the computer's Trash.
- `POST /api/notes/restore` `{"token"}` → 201 `{"id","title","type","has_pdf","fragments": n,"missing": []}`. Undo of
  a delete (Cmd+Z in the app): the note's file comes back from `.trash` unchanged (same id, text, tags, times, main
  region), with its PDF and the text, scanned pages, tables and equations read from it, its highlights with their
  links, the links other notes had to it, its regions and subsections, idea cards, AI summary, open count and, for
  a question, its evidence; search and the map have it again. A PDF that is a file in one of your own folders of
  papers is its PDF again. `missing: ["pdf"]` when a kept PDF is no longer under `Removed from library`, or that
  file of yours is gone. A highlight's token (from `DELETE /api/notes/{id}` or
  `DELETE /api/fragments/{id}`) is restored as `POST /api/fragments/restore` does. The token is the name of the
  folder the delete made in `.trash` (`<id>-<date>-<time>`), works once, and reaches nothing outside that folder.
  400: not a token; 404: no longer in the trash, or restored already; 409: a note with that id exists again
  (nothing is overwritten), or the file's properties can't be read.
- `POST /api/notes/{id}/link` body `{"target": "id"}` → Note (adds manual link both ways).
- `DELETE /api/notes/{id}/link/{target}` → Note.
- `POST /api/notes/{id}/opened` → `{"opens": int}`. Counts a visit (the panel calls it when you open a note).
  Stored in `vault/state/engagement.json`, not in the note file, so it doesn't change `updated`. Graph nodes
  also carry `mass` (words you wrote in the summary, notes and fragment notes) and `opens`; together they set
  node size.

- `POST /api/import/pdf` multipart form field `file` (PDF) → Note (201). Extracts text,
  finds DOI/arXiv id, enriches from Semantic Scholar when possible. Returns existing note
  with `"duplicate": true` if same DOI/arXiv/s2_id already in library. With none of those matching, a paper
  without a PDF whose title is the PDF's (four words or more, one such paper, no clashing DOI) gets it
  (`"duplicate": true, "title_match": true`); folders of papers you follow do the same (src/research_brain/pdfmerge.py).
- `POST /api/import/lookup` body `{"query": "DOI | arXiv id | any link to the paper | title"}` → Note (201).
  A link to a paper on its publisher's site, paywalled or not, is turned into its DOI first (src/research_brain/paperlink.py):
  a DOI or arXiv id in the link, an Elsevier PII through Crossref, volume / issue / page (AIP, Oxford) through
  OpenAlex, the page's citation tags when the site lets apps read it, or the title the link spells out
  (ResearchGate, Cambridge) matched on Crossref. A link nothing can be found from is a 404 saying so (IEEE Xplore
  blocks apps: add it by DOI); it's never searched as a title. A free copy is then looked for as for any DOI.
  (metadata+abstract only, no PDF). 404 if Semantic Scholar finds nothing.
- `POST /api/notes/{id}/pdf` multipart `file` → Note (attach PDF to an existing paper).
- `GET /api/notes/{id}/pdf-matches?q=` → `{has_pdf, items: [{id, title, authors, year, venue, doi, score}]}`: the
  papers it can be joined with (with a PDF for a paper without one, and the other way round), closest title first.
- `POST /api/notes/{a}/take-pdf` `{"from": b}` → Note `a` with `merged`: paper `a` (no PDF) gets paper `b`'s PDF
  and text, blank fields filled from `b`; `b`'s highlights, links, [[wikilinks]], regions, question evidence,
  idea cards, chats, AI summary and review state move to `a`; then `b` goes to the trash. 409 if `a` has a
  PDF, 400 if either isn't a paper or `b` has no PDF (src/research_brain/pdfmerge.py).
- `GET /pdf/{id}` → the PDF file (inline).

### Claude (local `claude -p` CLI; each call can take 10–90 s — show a spinner)
- `POST /api/notes/{id}/critique` → `{"text": "markdown", "at": ISO, "summary_snapshot": str}`. 400 if summary empty.
  Appends to the note's `critiques` history and sets `critique` to the new one.
- `POST /api/explain` body `{"a": id, "b": id, "refresh": false}` →
  `{"text": "markdown", "cached": bool}`.
- `POST /api/chat` body `{"question": str, "history": [{"role":"user"|"assistant","content":str}]}` →
  `{"answer": "markdown (cites notes as [[note-id]] or [[note-id]] p. N)", "sources": [{"id","title","score"}],
   "passages": [{"id","title","page","src","text","score","pdf"}]}` — see "Passage retrieval" below.

### Mimicking an old slide deck (src/research_brain/slides_mimic.py, src/research_brain/slides_gantt.py)
- `POST /api/slides/templates?mimic=1` (multipart `file`, a .pptx or .potx) adds the deck to the slide templates
  without making it the default; the answer has `mimic`: what was read (`slides`, the count of each kind,
  `shared_titles`). The deck is read by the app itself, never by an AI: no macro is run, no outside link followed.
- `GET /api/slides/templates/{id}/profile` gives that summary again. `PUT /api/slides/templates/{id}/share` body
  `{"on": bool}` is the per-deck choice "also share its slide titles and table headings" (off by default).
- `POST /api/chat`, `/api/chat/stream` and `/api/general/stream` take `"mimic": "<template id>"`. It counts as
  picking Slides. A question can also name one of your decks ("mimic my Q3 review deck"). The AI is told the
  structure only, in a note after the question: the kinds of slide in order, counts, the usual amount on a slide.
  No title, text, cell, date, speaker note, file name or layout name of the old deck is sent, unless the deck's
  share choice is on (then slide titles and table headings, through the same privacy check as the rest).
- The answer's `slides` block gets `"template"` and `"mimic"` (the deck's id). Such a deck is made from the old
  file, has an outline and a closing slide only when the old deck has one, its tables in the old style, and a
  logo or strip pasted on every old slide on every new one. No other picture or text of the old deck is kept.
- In a `timeline` slide, events with `"date"` (or `"start"`) and `"end"` are drawn as a gantt chart (optional
  `"row"`); a table column of High, Medium, Low is coloured by level.

### AI agents (src/research_brain/agents; any AI tool on this computer, never an API key)
- `GET /api/status` → `{"claude": {"available", "path", "detail"}, "agent": {"id", "name", "kind",
  "available", "version", "path", "signed_in", "note"}, "embedder", "notes", "vault"}`. `claude` keeps its
  old shape but now describes the **active** agent, whichever it is.
- `GET /api/agents[?fresh=true]` → `{"agents": [{"id", "name", "kind": "cli"|"local-server", "home",
  "cost_note", "detection": {"available", "version", "path", "signed_in": bool|null, "note"},
  "model"?, "models"?, "url"?, "setup"?: [str], "trouble"?: [[str, str]]}], "active": id, "chosen": id|""}`. Detection is cached for 30 s;
  `fresh=true` checks again. `model`/`models`/`url` only for local servers. `setup`: the steps from nothing to
  a working agent on this system, where the adapter has them (Antigravity); text in backticks is something to
  type. `trouble`: what each message means, as [what you see, what to do].
- `POST /api/agents/test` body `{"id"?: str}` (the active agent when left out) → `{"ok": bool, "answer"?: str,
  "error"?: str, "seconds": number}`. One small question to that agent, the way every request goes (the same
  lockdown and privacy check); `error` is the agent's own reason in plain words. 404 unknown id.
- `PUT /api/agents/active` body `{"id": str, "model"?: str, "url"?: str}` → `{"active": id, "agent": {...}}`.
  Saved as `agent` (plus `agent_models` / `agent_urls`) in the settings file. `model: ""` / `url: ""`
  go back to the default. 404 unknown id; 400 for a URL that isn't on this computer (loopback only).
- `GET /api/agents/mode` → `{"mode": "secure"|"normal", "modes": ["secure", "normal"], "normal_adds": [id]}`.
  What the AI may do (src/research_brain/agents/policy.py, docs/agents.md "Security mode"). `secure` (the default) is the
  lockdown with nothing changed; `normal` adds an AI's own web search for the agents in `normal_adds` (today
  `antigravity`), only for an answer asked with `web: true`. Saved as `ai_mode` in the app's settings file, never
  in a library; anything but the exact word `normal` there reads as `secure`.
- `PUT /api/agents/mode` body `{"mode": "secure"|"normal"}` → the same object. 400 for any other value (nothing
  changes). The only way the mode is changed.
- `GET /api/agents/capability[?id=]` (the active agent when left out) → what that AI's model can do here
  (`src/research_brain/capability.py`, docs/agents.md "What each model can do"): `{"id", "name", "model", "tier": "rich"|"lite",
  "page": "rich"|"lite", "source": "check"|"known", "can": {"brief", "json", "page", "context", "images": true |
  false | null}, "lines": [{"key", "ok": true|false|null, "text"}], "summary", "checked": ISO time or "",
  "requests", "seconds", "running": {"step", "of", "label"} | null, "error", "busy"?, "make": {"choices": {"" |
  "chart" | "diagram" | "page" | "slides" | "python": {"state": "ok"|"simpler", "note", "tip"}}, "lines": [{"key":
  "unchecked"|"images", "text"}]}}`. `source` "known" means no check has finished for this model, and `tier` is the
  one its kind of AI always got. `make` is what the composer's Make menu shows for this model
  (`capability.make_menu`, read from the same record and briefs). Reading it sends nothing.
- `POST /api/agents/capability/check` body `{"id"?: str, "only_new"?: bool}` → the same object plus `"started":
  bool`. Starts the check in the background (three or four short requests with made-up content, through the
  agent's usual path); poll the GET for `running`. One check at a time. With `only_new` nothing starts when the
  model already has a record or the agent is not ready; without it an agent that is not ready answers 409.
- A chat answered with an AI's own web search in normal mode (`/api/general/stream`, `/api/chat/stream` with
  `web: true`) sends a `status` event `{"text": "Searching the web: <words>", "search": "<words>", "n": int}` for
  each search as it starts, and its `done` carries `"web": true`, `"searches": [str]` and a line in `notes`
  naming them. A run that tries anything but a search ends with an `error` event that says so.
- Every AI call below (critique, explain, chat, review check, Research) goes to the active agent; the
  request and response formats are the same for all of them. Errors from the agent are 502s (or SSE
  `error` events) with a plain-language `detail`.

### Discovery (Semantic Scholar)
- `GET /api/notes/{id}/discover` →
  ```json
  {"references": [Candidate], "citations": [Candidate], "recommended": [Candidate]}
  Candidate = {"s2_id","title","year","authors":[str],"citationCount":int,
               "doi","arxiv","url","in_library": note-id|null}
  ```
  400 if the note has no s2_id/doi/arxiv.
- `POST /api/import/s2` body `{"s2_id": str, "link_to": note-id|null}` → Note (201).

All Claude/Semantic Scholar failures return 502/503 with a human-readable `detail`.

## ADDED: Fragments (notes on a specific part of a paper/note)

A fragment is a Note with `"type": "fragment"` plus these fields (present on ALL notes;
empty for non-fragments):
```json
{"parent": "note-id" | "",      // the paper/note this fragment belongs to (required for fragments)
 "quote": "string",             // the passage/equation text it points at (may contain LaTeX)
 "locator": "string",           // free label, e.g. "p.4, Eq. 7" or "Sec 3.2"
 "page": 4 | null}              // 1-based PDF page if known (set by the PDF viewer)
```
- Fragment `body` = the user's own note about that passage; `summary` unused.
- Fragments get their own embeddings (quote + body), so they show up in `similar` and
  can be linked/explained like any note. A fragment's own parent is excluded from its `similar` list.
- `POST /api/notes` with `{"type":"fragment","parent":id,"quote","locator","page","body","title"?}`.
  Title defaults to the locator, else first ~8 words of the quote. 400 if parent missing.
- `PUT /api/notes/{id}` additionally accepts `quote, locator, page` (fragments).
- `GET /api/notes/{id}` additionally returns `"fragments": [{"id","title","quote","locator","page","body"}]`
  (children of this note, sorted by page then created) — empty list for none.
- `DELETE` of a paper/note also moves its fragments to trash.
- `GET /api/graph`: nodes gain `"parent"` (fragment → parent id, else ""). Fragment→parent edges are
  included in `links` with `"kind": "part"`; manual links have `"kind": "manual"`.
- Fragments are excluded from Discover and from critique.

## ADDED: PDF viewer + browser-extension support
- `GET /viewer/{id}` → `static/viewer.html` (PDF.js viewer for note `id`; it fetches `/pdf/{id}`
  and `/api/notes/{id}`; selecting text lets you create a fragment with quote + page).
- `GET /api/search?q=text&limit=20&fragments=0` → `[{"id","title","type","year"}]`. Full-text search (SQLite FTS5)
  over title, summary, body, quote, abstract, tags and authors. Every word is a prefix (`thrus` finds "thruster"),
  all words must match, and results are ranked by bm25 with the title weighted highest (then tags/authors); a
  title that starts with the query comes first. Fragments are excluded unless `fragments=1`. Empty q → most
  recently updated. `limit` is capped at 100. See "Metadata index" below.
- `GET /api/match?url=<page url>` → `{"note": {"id","title","type"} | null}` — finds a library
  paper whose url/doi/arxiv matches the page (arxiv.org/abs|pdf/<id>, doi.org/<doi>, or exact url).
- `POST /api/clip` body `{"quote": str, "url": str, "page_title": str, "note": str,
   "locator": str, "target_id": id|null}` →
  `{"fragment": Note, "parent": Note, "created_parent": bool}` (201).
  Target resolution: `target_id` if given; else `/api/match` on url; else if the url contains an
  arXiv id or DOI, import it from Semantic Scholar; else create a plain `note` titled `page_title`
  with `url` as the source. Then creates the fragment under it.
- CORS: requests from `chrome-extension://*` and the app's own origin are allowed; any request
  carrying another `Origin` header is rejected with 403 (protects the local server from websites).

## ADDED: Regions (clusters)
`GET /api/graph` nodes gain `"cluster": int` (-1 = not in any region; fragments inherit their
parent's), and the response gains `"clusters": [{"id": int, "label": "plasma, simulation, thruster", "size": int}]`
— groups of top-level notes found by label propagation over semantic similarity + manual links,
labelled by their most distinctive terms (largest first).

## ADDED: Wikilinks ([[...]] mentions and backlinks, Obsidian-style)
Notes reference each other by writing `[[target]]` or `[[target|alias]]` in `summary`, `body` or `quote`
(code spans and fenced code are ignored). `target` resolves as:
1. an exact note id, else
2. a case-insensitive exact title match (whitespace collapsed); non-fragments win, then the oldest note.
Anything else is kept as *unresolved*. Self-links are ignored. Wikilinks are derived from text on every
index rebuild; they are never written into `links` (manual links stay separate).

- `GET /api/notes/{id}` additionally returns:
  ```json
  {"mentions":   [{"id","title","type"}],             // notes this one links to, in order of first mention, deduped
   "backlinks":  [{"id","title","type","snippet"}],   // notes whose text links here, newest first; snippet is
                                                      // ~160 chars of context around the [[...]], brackets kept
   "unresolved": ["text", ...]}                       // targets that match no note (first spelling kept)
  ```
- `GET /api/graph`: `links` gain `"kind": "mention"` edges (`source` = the note containing the wikilink,
  `target` = the referenced note). One edge per unordered pair, and none where a manual link or a
  fragment's part edge already joins the pair. Mention edges count toward `degree` and join the region
  clustering with weight 0.8 (a fragment's mention counts for its parent).
- Creating a note for an unresolved link is just `POST /api/notes {"type":"note","title": X}`; `[[X]]`
  then resolves by title.
- `PUT /api/notes/{id}` with a changed `title`: other notes' `[[Old title]]` and `[[Old title|alias]]`
  (case-insensitive, only when they resolved to this note) are rewritten to `[[New title]]` /
  `[[New title|alias]]`. If the new title can't be a link target (another note already has it, it equals
  another note's id, or it contains `[`, `]`, `|`), they become `[[note-id|Old title]]` /
  `[[note-id|alias]]` instead, so they keep pointing at this note. `[[note-id]]` links never need
  rewriting. The response gains `"rewritten": [ids of notes changed]` when any were.
- The UI inserts `[[Title]]` when that title belongs to exactly one note and is link-safe, else
  `[[note-id|Title]]`.

## ADDED: Zotero import
All notes gain `"zotero_key": "string"` (Zotero item key for papers, annotation key for fragments; "" otherwise).
Fragments imported from a Zotero annotation also store `"zotero_annotation"` (the annotation key) and
`"zotero_hash"` (fingerprint of the quote + note as imported, used to tell whether you have edited it since).
- `GET /api/zotero/status` → `{"found": bool, "dir": str, "items": int, "message": str, "job": job_id|null,
   "libraries": [{"id": int, "name": str, "kind": "user"|"group", "items": int}],
   "collections": [{"key","name","parentKey": key|null,"depth": int,"count": int,"library_id": int}]}`
   (tree order; count includes sub-collections). `libraries` lists your own library ("My Library") first, then
   group libraries by name; feeds are left out. `found: false` comes with a `message` saying what to do.
- `POST /api/zotero/import` body `{"collection_key": str|null, "include_pdfs": bool, "include_annotations": bool,
  "library_id": int|null}` → `{"job_id"}`. `library_id` limits the import to one library (null = all); a
  `collection_key` must belong to it. 503 if no library, 404 unknown library or collection, 409 if an import is
  already running.
- `GET /api/zotero/jobs/{id}` → `{"id","state": "running"|"done"|"error","done","total","created","updated","skipped",
   "fragments","pdfs","errors": [str],"current": "title","message": str,"library_id": int|null,
   "highlights_updated": int,"highlights_removed": int,"highlights_kept": int,"kept": [{"id","title"}],"pdfs_missing": int}`. `pdfs_missing` counts
   papers whose PDF in Zotero couldn't be copied: not downloaded here, or linked by a path that leads nowhere or
   not to a PDF.
- **Annotation sync on re-import.** For a paper that's already in the library, fragments that came from Zotero
  annotations are compared with Zotero: a changed highlight text, comment or page updates the fragment
  (`highlights_updated`), and a deleted annotation moves the fragment to `vault/.trash/` (`highlights_removed`)
  — but only if you haven't edited that fragment's quote or note since it was imported. Edited fragments are
  never changed or removed; they're listed in `kept` / counted in `highlights_kept` ("kept (edited)"). Their page
  is still refreshed. Fragments you made yourself are never touched.

## ADDED: Static export (reading lists)
- `POST /api/export` body `{"ids": ["note-id", ...] | null, "include_pdfs": false, "include_private": false,
  "title": "Reading list"}` → 201 `{"path": "/abs/vault/exports/2026-11-09_184812", "name",
  "index": "<path>/index.html", "notes": int, "fragments": int, "pdfs": int, "private_skipped": int}`.
  Private items (see Privacy) are left out unless `include_private` is true: no page, no fragment, and a
  `[[link]]` to one becomes "a private note". 400 if everything picked is private.
  `ids: null` exports every paper and note. A selected paper/note brings its fragments (shown on its page);
  a fragment selected without its parent gets its own page. Writes `index.html`, `notes/<id>.html`,
  `assets/` (vendored KaTeX/marked/fonts) and, with `include_pdfs`, `pdfs/<id>.pdf`. All links are relative;
  `[[links]]` to notes outside the export render as plain text. Critiques are not exported.
  404 unknown id, 400 empty selection. Nothing is sent over the network.

## ADDED: Passage retrieval for chat
`POST /api/chat` (and its streaming twin) retrieve **passages**, not just whole notes: every paper's
extracted text is split into ~800-character chunks on paragraph boundaries that never cross a page
(page from the `[[page N]]` markers), and each note's abstract, summary, notes and each fragment's
quote + note are chunked too (a fragment's passages carry its `page`). Claude gets the top 12 passages
(at most 3 per note) headed `### [[note-id]] p. N`, plus the top 4 whole notes as an overview, and is told
to cite as `[[note-id]] p. N`.
- `passages[]`: `page` is an int or null (abstract/summary/notes); `src` is `"text" | "abstract" | "summary" |
  "notes" | "fragment"`; `text` is the passage as sent to Claude; `pdf` is the id of the note whose PDF holds
  the page (the paper itself, or a fragment's parent) or `""`.
- `sources[]` now lists the whole notes plus every note a passage came from (best score per note).
- Passage vectors are cached in `vault/.index/chunks-<embedder>.json` (+ `.npy` for sentence-transformers),
  keyed per note by a hash of its text fields and the text file's size/mtime; only changed notes are
  re-chunked and re-embedded. With TF-IDF a separate vectorizer is fitted over the passages.
- `GET /api/graph` nodes gain `"has_pdf": bool` (used to link page citations to the viewer).
- Frontend: `[[id]] p. N`, `[[id]], p. N` and `[[id]] (p. N)` render as one chip; for a paper (or a fragment
  whose parent) with a PDF it is a link to `/viewer/<id>#page=N` opening in a new tab.

## ADDED: Linked papers (link + text, no PDF file)
The extension's default **Save to research_brain (link + text)**. Logic in `src/research_brain/storage_api.py`, page side in
`extension/extract.js`.
- `POST /api/import/linked` JSON `{"url", "title"?, "authors"?: [str], "doi"?, "arxiv"?, "year"?: int|str, "venue"?,
  "abstract"?, "text"?, "kind"?: "html"|"pdf", "references"?: [str], "pdf_url"?}` → 201 Note (`type: "paper"`,
  `source: "linked"`) + `"open"`, `"save_mode"`, `"text_attached"`, `"cites_added"`, `"pdf_url"`?, and
  `"duplicate"`/`"existing"` for a paper already in the library.
  - Validation: `url` http(s) without credentials (400); `kind` html or pdf (400); `text` ≤ `RB_LINKED_MAX_CHARS`
    (5,000,000; 413); nothing to save (no text, title or id) 400. Control and invisible characters are stripped,
    one-line fields collapsed and capped (title 500, author 200 × 300, venue 300, abstract 20,000, reference 1,000 × 3,000).
    `html` text keeps `[[section <heading>]]` markers (page markers are removed); `pdf` text keeps `[[page N]]`
    (section markers removed). DOI/arXiv ids are normalised and also read from the URL (doi.org, `/doi/10.…`, arxiv.org).
  - Dedupe: DOI / arXiv id, then the URL (and `pdf_url`) by the `/api/match` rules. An existing paper without text gets
    the text (a linked paper's text is replaced by a longer one, e.g. arXiv abstract page then its HTML version) and
    empty metadata fields are filled; one with a PDF keeps its PDF and text, only `url` is recorded. A web source note
    for the same page (made by clipping it) becomes the paper, fragments included.
  - New papers: page metadata wins; Semantic Scholar is asked only when the page gave an id but no title/authors.
    Citation links run as for other imports; DOIs/arXiv ids in `references` that match library papers become `cites`.
  - No PDF is downloaded, unless `save_mode` is `"pdf"` and `auto_open_access` is on (then only the usual
    open-access search for a free legal copy). The text is indexed like any other paper's (search, passages,
    similarity, memory map); `/api/events` sends `notes-changed`.
- `GET /api/import/linked/prefs` → `{"save_mode": "link"|"pdf"}` (the extension's primary button follows it).
- Passages of `[[section …]]` text carry `"section"` (the citation label: the heading's number such as `"3.2"`, else
  the heading shortened to 32 characters) and `"section_title"`; chat/research context headings read
  `### [[id]] §3.2` or `### [[id]] §"Results"`. Passages of a linked paper (chat, research) carry `"linked": true` and
  `"url"`: the article at `#page=N` (PDF text) or at a `#:~:text=` fragment of the passage's first words (the section
  heading when those contain math). `GET /api/graph` nodes gain `"source"` and, for linked papers, `"url"`.
- Frontend: `[[id]] §3.2`, `[[id]] (§3.2)` and `[[id]] §"Title"` render as one chip; into a linked article (no PDF) it
  and `[[id]] p. N` are links to the article (new tab, `rel=noopener noreferrer`) instead of the viewer.

## ADDED: Citation links (Semantic Scholar references)
Papers gain `"cites": ["note-id"]`: the papers **in the library** that this paper's Semantic Scholar
reference list contains, matched by S2 id, DOI, arXiv id, then exact normalised title. References outside
the library are ignored. `cites` is derived, so writing it does not change `updated`.
- On import (`/api/import/pdf`, `/api/import/lookup`, `/api/import/s2`, clip-created papers) a background
  thread fills the new paper's `cites` and adds it to the `cites` of library papers that cite it. It never
  delays the response. `RB_CITES_ON_IMPORT=0` turns this off.
- `POST /api/backfill/citations` → `{"job_id", "already_running": bool}`. Walks every paper with an s2_id,
  DOI or arXiv id. Only one job runs at a time (a second POST returns the running job). Re-running is
  idempotent; it only adds links.
- `GET /api/backfill/citations/{job_id}` → `{"id","state": "running"|"done"|"error","done","total","linked",
  "skipped","errors": [str],"current": "title","message","started","finished"}`. 404 unknown job.
  `state: "error"` with a message when Semantic Scholar can't be reached.
- Rate limiting: all citation requests share one throttle of about one request per second (`RB_S2_INTERVAL`)
  and wait 5 s, 20 s, then 60 s after HTTP 429 before giving up on a paper.
- `GET /api/graph`: `links` gain `{"source": citing, "target": cited, "kind": "cites"}` (directed). No cites edge
  where a manual link joins the pair. Cites count toward `degree` and region clustering (weight 0.6).

## ADDED: Review (active recall, spaced repetition)
Items are derived from the library on every call (nothing is generated); the item id is the source note's id.
- `kind: "summary"`: every paper/note with a non-empty `summary`. Prompt: title, authors, year. Answer: the summary.
- `kind: "fragment"`: every fragment with a `quote` and a non-empty `body`. Prompt: the quote, its paper's title, the
  locator (or `p. N`). Answer: the fragment's note.

Schedule state lives in `vault/state/review.json` (`{"items": {id: {kind, reps, ease, interval, due, history:
[{at, date, grade, recalled?}]}}, "days": {date: {new, reviewed}}}`). State for deleted notes is pruned on every
read; an item whose summary/note is emptied leaves the queue but keeps its history.
Scheduling is SM-2 (grades 0–5, below 3 is a lapse that restarts the item at 1 day) with the usual refinements:
Hard (3) grows the interval ×1.2, Good (4) ×ease, Easy (5) ×ease×1.3. Buttons: again=1, hard=3, good=4, easy=5.

- `GET /api/review/queue?limit=10` → `{"items": [Item], "due": int, "new": int, "total": int}`. Due items first,
  oldest due date first; then new (never reviewed) items, oldest created first, at most 5 new per day.
  `Item = {"id","kind","source","prompt": {...},"answer": str,"is_new": bool,"due": "YYYY-MM-DD",
  "intervals": {"again","hard","good","easy"} (days if graded now),"last": {at, grade}|null}`.
- `POST /api/review/{id}/grade` body `{"grade": 0-5 | "again"|"hard"|"good"|"easy", "recalled_text"?: str}` →
  `{"id","reps","ease","interval","due"}`. 400 bad grade, 404 if the item no longer exists.
- `GET /api/review/stats` → `{"due_today" (due + new allowed today),"due","new","reviewed_today","streak","total"}`.
  `streak` counts consecutive days with at least one review, ending today (or yesterday if today has none yet).
- `POST /api/review/{id}/check` body `{"recalled_text": str}` → `{"text": "- ...\n- ..."}` (Claude; at most 3 short
  lines naming what the recall missed or got wrong; it never restates the original). 400 if empty, 404 unknown.

## ADDED: Critique history
Every critique is kept. Notes gain `critiques: [{text, at, summary_snapshot}]` (oldest first, stored in the
frontmatter only when non-empty); `critique` stays the latest for compatibility. A note written before this has
only `critique`; it is read as a one-entry history and saved that way on the next critique. `critiques` can't be
set through `POST`/`PUT /api/notes`. The panel lists earlier critiques (date and verdict line) under the latest
one, and shows a word diff between each one's `summary_snapshot` and the current summary.

## ADDED: Graph views (frontend only)
Filter (type, year range, tag, region), saved views and 2-hop neighbourhood focus live in `static/views.js` and
use no new endpoints. Saved views and the current filter are stored in the browser's localStorage
(`rb.graphViews`, `rb.graphFilter`). Hooks on `window.__rb`: `setNodeFilter(fn|null)` (non-matching nodes fade to
the dim alpha in `targetAlpha`), `setHidden(Set|null)` (nodes and their links are not drawn), and
`S.nodeClickHook(node) → bool` (return true to swallow a click).

## ADDED: Metadata index (SQLite + full-text search)
Markdown files stay the source of truth. `vault/.index/meta.sqlite` (derived; delete it any time) mirrors every
note: a `notes` table (all frontmatter fields as JSON, plus the file's `mtime_ns` and `size`, and indexed
`type`, `url`, `doi`, `arxiv`, `s2_id`, `parent` columns) and an FTS5 table over title, summary, body, quote,
abstract, tags and authors.
- **Freshness.** Every request that reads notes first lists `vault/notes/` (one `scandir`, no file reads) and
  re-parses only files whose mtime or size changed, so edits made outside the app are picked up immediately.
  The app's own writes update their row directly.
- **Fallback.** A missing, old-schema or corrupt database is deleted and rebuilt from the files (also if it
  breaks while the app runs). If SQLite can't be used at all, the app reads the files as before.
- Served from the index: `/api/search`, `/api/match`, duplicate detection on import, the note list behind
  `/api/graph` and `GET /api/notes/{id}`. Regions (clusters) and the serialised `/api/graph` payload are cached
  per index signature, so a warm `/api/graph` is a cache hit.
- Measured at 2,000 notes + 300 fragments (tests/test_scale.py, tf-idf embedder): warm `/api/graph` 8 ms (was
  ~200 ms), `/api/search` 8–10 ms (was ~2,100 ms), `GET /api/notes/{id}` ~12 ms (was ~2,000 ms).

## ADDED: Live updates (Server-Sent Events)
- `GET /api/events` → `text/event-stream`. Sends `event: hello` on connect, a `: keep-alive` comment every 20 s,
  and `event: notes-changed` with `data: {"ids": [note-id, ...], "at": unix_time}` when files in `vault/notes/`
  are created, edited or deleted **outside the app** (Obsidian, an editor, git, a sync client). The server
  watches the folder with `watchdog`, debounced 300 ms, and resyncs the metadata index for those files first.
  Changes the app made itself are not reported (it remembers its own writes for ~2 s and compares the file's
  mtime and size). Set `RB_WATCH=0` to turn the watcher off.
- Frontend: `static/live.js` subscribes, refreshes the graph, and reloads the open note if it
  changed and has no unsaved edits (and you aren't typing in one of its fields; it waits until you leave it).
- One stream per browser, not per tab (`static/rbevents.js`): a browser allows only six connections to the
  server, and with a stream per tab the app and five PDF viewers used them all, so a new viewer never loaded. One
  tab (chosen with a Web Lock) holds the stream and passes every event to the others over a BroadcastChannel;
  when it closes another takes over. Without Web Locks or BroadcastChannel each tab opens its own.
- The origin guard applies as usual: the page's own origin is allowed, other websites get 403.

## ADDED: Streaming Claude answers
Same request bodies and errors-before-start (400/404) as the plain endpoints, but the response is
`text/event-stream`:
- `POST /api/notes/{id}/critique/stream`
- `POST /api/chat/stream`

Events: `event: delta` / `data: {"text": "next piece"}` as Claude writes, then exactly one of
`event: done` / `data: <the same JSON the plain endpoint returns>` or `event: error` /
`data: {"detail": "readable message"}`. Comment lines (`: keep-alive`) may appear while Claude is thinking.
A finished streaming critique is stored exactly as `POST /api/notes/{id}/critique` stores it (same helper,
so it's in `critiques` too). The CLI runs as `claude -p --output-format stream-json --verbose
--include-partial-messages` with the same no-tools/no-MCP/no-session flags as every other call. The frontend
reads it with `fetch` + `ReadableStream`, re-renders markdown and KaTeX at most every ~80 ms (an unclosed
trailing `$…` stays plain text until it closes), and falls back to the plain endpoint if streaming fails for a
reason other than Claude itself.

### Blocks that can't be drawn (src/research_brain/blocks_api.py)
`POST /api/blocks/repair` body `{"lang","src","error","asked"}` → `{"src"}` (`""` when the AI had nothing usable; `cached` when
it was fixed before). `asked`: you pressed Fix it. Without it at most 12 in 10 minutes reach the AI, together with
the `auto` ones of `POST /api/blocks/polish`: past that the answer is `{"src": "", "held": true, "error"}` (409 for polish).

### Stopping an answer (src/research_brain/cancel.py)
`POST /api/chat/stream`, `/api/general/stream` and `/api/research/stream` (and `POST /api/blocks/repair`) take
an optional `X-RB-Stream: <id>` header. `POST /api/stream/cancel` body `{"id": str}` → `{"stopped": bool}` stops
that answer (false: not running yet; it then starts stopped if it comes within a minute). The page dropping the
connection stops it too. Stopped: its agent processes are killed with their children (a live chat session is
sent Claude's stream-json interrupt instead and is kept for the next question), a process started for it later
(another round) is killed as it starts, the stream ends with `event: stopped` and no `done`, and AI usage counts
what came back before the stop. The page's Stop button (and Esc in the chat box) aborts its request and sends
the cancel; the answer so far stays in the chat, saved with `"stopped": true`.

### How much a make reads first (src/research_brain/intent.py make_level, src/research_brain/makelevel.py)
A request that makes something (`make`, a /slash, or asked for in words) on `POST /api/chat/stream` or
`/api/general/stream` gets a level from its words, the scope and the optional `mode` (the mode bar: `quick`,
`research`, `novelty`, `deep`; quick means choose): `quick` (as before), `reading` (`make_passages` instead of
`chat_passages`, and the two papers or notes the passages come from most sent whole, one stateless call) or
`research` (library or region scope only: the Research run gathers first, its `event: step` events are streamed
as on `/api/research/stream`, its notes go into the make call as RESEARCH NOTES, and no second look follows).
Above quick the stream starts with `event: level` / `data: {"level", "line"}` and `done` carries
`make_level: {"level", "line", "whole": [ids sent whole]}`. Novelty and Deep research never run for a make, and
every call keeps its model and effort.

### Follow-up rounds ([[read: ...]], [[show: ...]])
When an answer asks to read library text or see a page (`done` carries `read` or `show`), the page sends the
same question again with `reads` or `views` and the history before that question: a round of the same answer.
It replaces the answer in place and leaves a note on it (`notes`: "Read page 2 of Khakoo"); it is never a message
of yours. The markers are never in an answer (`done`, saved chats, history). Conversations saved by older versions
with the follow-up as a user message ("Here is what you asked to read: ...") are tidied on load, save and in a
request's `history` (src/research_brain/chats.py `tidy`).

## ADDED: Reading status, topics and reading queues

Notes have `status` and `saved_because` (see the data model). `PUT /api/notes/{id}` accepts both; an unknown
status is a 400. `saved_because` is collapsed to one line (max 300 chars). `GET /api/graph` nodes carry
`status` (for filtering; a read paper is drawn as a white dot and an unread one has a small yellow glow at its centre).

- `POST /api/notes/{id}/park` body `{"saved_because"?: str}` → Note with status `"later"` ("Park for later").

Topics are files, `vault/topics/<slug>.md`: frontmatter `{name, description, created, dismissed?, snoozed?}`
and a body of `- [[note-id]]` lines (the ordered members). Dismissals and snoozes live there, not in `.index`.
- `GET /api/topics` → `[{"slug","name","description","created","count","counts": {status: n},"members": [id]}]` (counts key `""` = no status).
- `POST /api/topics` body `{"name", "description"?, "members"?: [id]}` → Topic (201). 400 on an empty or duplicate name.
- `GET /api/topics/{slug}` → `{"slug","name","description","created","count","counts","members": [id],
  "groups": [{"status","label","count","items": [{"id","title","type","year","authors","status","saved_because","s2_id"}]}],
  "dismissed": int, "unreadable": why its properties can't be read or "", "torn": its file was wiped or cut short (also in the
  list), "file": its path, only then}`; groups in the
  order To read, Reading, Later, Read, Not relevant, No status. A note whose properties can't be read has `_yaml_error`
  (why) and `file` in the same way; saving either is refused (409, 400).
- `PATCH /api/topics/{slug}` body `{"name"?, "description"?}` → Topic (the slug never changes).
- `DELETE /api/topics/{slug}` → `{"ok": true}` (file moved to `.trash`; papers untouched).
- `POST /api/topics/{slug}/notes` body `{"ids": [id]}` → Topic. Fragments and unknown ids are a 400.
- `DELETE /api/topics/{slug}/notes/{id}` → Topic.
- `POST /api/notes/{id}/check-details` → `{changed, reasons, fields, skipped?}`: a paper whose title or authors look
  wrong is checked against its first page by the AI (src/research_brain/details.py); only what is printed there is used. Also part
  of `refresh-metadata` (as `details`).
- `POST /api/papers/check-details` → `{queued}`: every paper that looks wrong, one at a time in the background.
- `GET /api/notes/{id}/duplicates` → `{items: [{id, title, authors, year, venue, doi, arxiv, has_pdf}]}`: papers that
  look like the same one (src/research_brain/duplicates.py: title with math and punctuation set aside, authors in any order, year
  within one), not those you said aren't.
- `POST /api/notes/{id}/merge-duplicate` body `{"from": id}` → the paper, with `merged` (and `merged.set_aside` when
  both had a PDF: this one's stays, the other goes to Removed from library/, or stays in your folder, unfollowed).
- `POST /api/notes/{id}/not-duplicate` body `{"other": id}` → `{ok}`: never suggested again.
- `GET /api/notes/{id}/regions` → `{id, topics: [{slug, name}], main_region}`: the regions (topics) a note is in.
- `POST /api/notes/{id}/region` body `{"to": slug, "out_of": [slug]}` → `{id, topics, main_region}`. Moves it: into
  `to` (`""`: none), out of `out_of`. Still in other regions afterwards, `to` becomes its main region.
- `PUT /api/notes/{id}/main-region` body `{"slug": slug | null}` → `{id, main_region}`. A note in several regions is
  drawn in its main one (`main_region` in its file); without one, the biggest region it's in. A region it isn't in
  is a 400.
- `POST /api/regions/changes/preview` body `{"changes": [...]}` → `{changes}`: each change resolved (papers by title,
  whether it makes a new region) or the reason it can't be done. Changes the chat proposes in a ```` ```rb-regions ````
  block (src/research_brain/region_edit.py): `move` (`ids`, `to`, optional `from`), `add`, `remove` (`from`), `rename` (`region`,
  `to`), `main` (`ids`, `region`). Regions by name; a new name makes one. Subsections: `subsections` (`region`,
  `subsections: [{name, ids}]`, replaces that region's), `subadd` (`ids`, `to`, optional `region`; a new name makes
  one), `subremove` (`ids`, `from`), `subrename` (`subsection`, `to`), `subdelete` (`subsection`). Any region on the
  map can have subsections, also one found by similarity. A whole region: `nest` (`region`, `to`: its papers join
  `to` in a subsection under its name, and the region itself goes), `unnest` (`subsection`, optional `region`: the
  subsection becomes a region of its own and its papers leave the region it was in). The map's right-click menus on
  a region's name and a subsection's name use these.
- `POST /api/regions/changes/apply` body `{"changes": [...]}` → `{token, done, skipped}`. Every region file, each
  touched main region and the subsections are put aside first.
- `POST /api/regions/changes/undo` body `{"token": "..."}` → `{ok}`.
- `GET /api/subsections` → `[{"id","name","members","at"}]`: named groups of papers inside regions, kept only in
  `<library>/state/subsections.json` (src/research_brain/subsections.py). `POST /api/subsections` body `{"name","ids"}` makes one;
  `PATCH /api/subsections/{id}` body `{"name", "was"?}` renames it (`was`: the name it started from; `409 {code: "changed", now}` when it has another by now); `DELETE /api/subsections/{id}`; `POST
  /api/subsections/{id}/notes` and `/remove` body `{"ids"}` add and take out papers. On the map one belongs to the
  region holding most of its papers: `/api/graph` lists them as `subsections: [{sub, id, name, region, size}]`, and a
  node's `sub` is that subsection's `sub` when it's drawn in it (a paper in two of one region: the smaller).
- `GET /api/topics/suggest` → `[{"region","name","label","size","members"}]`: graph regions not already covered by a
  topic (Jaccard overlap < 0.6), with the region label as the suggested name. Create one with `POST /api/topics`.

Queue (never more than 5 items per response; page with `offset`):
- `GET /api/topics/{slug}/queue?offset=0&limit=5` →
  `{"items": [Item], "total", "offset", "limit", "to_read", "recommended", "recs_state": "fresh"|"refreshing"|"offline"|"error"|"none",
    "refreshing": bool, "note": "quiet one-line status or empty", "recs_at": epoch|null}`.
  Library items first: `{"kind":"library","id","title","year","authors","status","saved_because","key":"note:<id>","reason","score"}`,
  the topic's to-read papers ranked by cosine similarity to the centroid of its read/reading papers + 0.15 per topic paper citing it.
  Then recommendations: `{"kind":"rec","key","s2_id","title","year","authors","doi","arxiv","abstract","reason","score","sources","cited_by"}`.
  Never calls Semantic Scholar inline: a missing, day-old or out-of-date cache (`.index/topic-recs.json`) starts a background refresh.
- Recommendations fuse three ranked lists with reciprocal rank fusion (`sum 1/(60 + rank)`): (a) papers cited by 2+ topic papers
  (`scholar.references`, cached 14 days in `.index/refs-cache.json`), (b) `POST https://api.semanticscholar.org/recommendations/v1/papers`
  `{"positivePaperIds": topic papers, "negativePaperIds": not-relevant + dismissed}` → `recommendedPapers`, (c) similarity of
  title + abstract to the topic centroid. Papers already in the library, dismissed or snoozed are excluded. Reason is
  "Cited by N papers in this topic", "Similar to <title>", or "Semantic Scholar recommends it for this topic".
- `POST /api/topics/{slug}/queue/refresh?wait=0` → queue (recomputes in the background; `wait=1` blocks).
- `POST /api/topics/{slug}/queue/accept` body `{"s2_id"}` → Note (201): imported (or the existing duplicate), status `to-read`,
  added to the topic. Offline, it imports the cached metadata.
- `POST /api/topics/{slug}/queue/dismiss` body `{"s2_id", "title"?}` → `{"ok": true}`; never shown again, sent as a negative.
- `POST /api/topics/{slug}/queue/snooze` body `{"key", "days"?: 14}` → `{"ok", "until"}`; key = a rec's `key` or `note:<id>`.
- `GET /api/queue?offset=0&limit=5` → `{"items": [Item + "topic": {"slug","name"}|null], "total", "offset", "limit", "topics", "note"}`:
  round-robin across topics' queues; with no topics, the library's to-read papers, newest first.

Python (for agents / the library map), `src/research_brain/topics.py`: `list_topics(store)`, `topic_detail(store, slug)`,
`topics_for(store, note_id)`, `papers_by_status(store, status, topic=None)`, `local_queue(store, idx, slug)`,
`queue(store, idx, embedder, slug)`, `global_queue(store, idx, embedder)`.

## ADDED: Research mode (agent) and memory
Research lets Claude search the library itself, with research_brain's own tools and nothing else (see
SECURITY.md for the flags and the init-event tool guard).

- `POST /api/research/stream` body `{"question": str, "history"?: [{role, content}], "fast"?: bool}`
  → `text/event-stream` (400 before the stream for an empty question or library). Events:
  - `step` `{"id","label","tool","ids":[note ids],"t_ms","status":"running"|"done"|"error","note"?}`. The same
    id is sent again when its status changes. The first step (`tool: "seed"`) arrives at once: the app's own
    hybrid search, done before Claude starts. Labels read "Searching: a; b", "Reading pp. 4–5 of [[id]]",
    "Following citations of [[id]]", "Checking memory", "Saving a finding to memory", and "Time budget reached;
    writing the best answer from what was found".
  - `delta` `{"text"}` answer text; `reset` `{}` drop the text so far (it was a preamble before a tool call).
  - `done` `{"answer","sources":[{id,title,cited}],"passages":[{id,title,page,src,text,score,pdf}],"steps",
    "timing":{"first_progress_ms","seed_ms","first_text_ms","total_ms","tool_calls"},"ended":"done"|"budget"|"max_turns","mode":"research"}`
  - `error` `{"detail","guard"?: true}` (`guard` = the tool guard stopped the run).
  - `fast: true` uses `RB_AGENT_FAST_MODEL` (default `haiku`) and `--effort low`. `RB_AGENT_MODEL` sets the
    normal model (default: your CLI default). `RB_AGENT_BUDGET` (45 s) and `RB_AGENT_MAX_TURNS` (8) bound the run.
    When either runs out, a no-tools call writes the best answer from what was gathered.
  - `RB_FAKE_CLAUDE=1`: a deterministic fake trail (seed, `search` with two queries, `read_pages` or `read_note`)
    through the real tools, then a fixed answer citing the top passage.
  - **Any agent other than Claude** (or `RB_RESEARCH_LOOP=universal`): the same events and `done` shape, from the
    app-driven loop in `src/research_brain/agents/research.py`. The model gets no tools; each turn it replies with one JSON
    object, which the app validates and runs with the same tool code:
    `{"action":"search","queries":[≤4]}` (or `"query"`), `{"action":"read","id","pages"?:[first,last]}` (pages →
    `read_pages`, ≤3; without → `read_note`), `{"action":"citations","id","direction"?}`, `{"action":"similar","id"}`,
    `{"action":"memory","query"}` (→ `memory_search`), `{"action":"remember","text","sources"}` (≤2 per question),
    `{"action":"answer","text"}`. JSON may sit in a code fence or among prose; one corrective retry on unreadable
    output. Bounded by `RB_RESEARCH_MAX_STEPS` (6) and `RB_RESEARCH_BUDGET` (150 s); `ended` can also be
    `"malformed"` (replies couldn't be read twice). In those cases the same agent writes the best answer from what
    was gathered, with no tools. Refused actions show as `error` steps and are reported back to the model.
- `POST /api/agent/tools/{name}` body `{"args": {...}}`, header `X-RB-Agent-Token` → `{"text","is_error"}`.
  Used only by `src/research_brain/agent_mcp.py` during a run. The token is per request (403 otherwise), loopback clients
  only. Tools: `search {queries: [≤4], k?}`, `search_notes {query, limit?}`, `read_note {id}`,
  `read_pages {id, start, end?}` (≤3 pages), `citations {id, direction: out|in|both}`, `similar {id, n?}`,
  `recent {n?}`, `list_topics {}`, `topic_papers {topic}` (when topics exist), `memory_map {}`,
  `memory_search {query}`, `remember {text, sources}`.

Memory lives in `vault/memory/`: `core.md` (library map, generated and deterministic, ≤8 KB, regenerated a
few seconds after the library changes; only the app writes it), `findings.md`, and `agents/README.md`.
- `GET /api/memory` → `{"core": markdown, "findings": [{id, date, label:"Added via AI", sources:[{id, page, title,
  exists}], text, edited}] (newest first), "summary": [older findings, one line each], "updated", "label"}`
- `PUT /api/memory/findings/{entry_id}` body `{"text"?, "sources"?, "was"?}` → the finding (`was`: the text the edit started
  from; `409 {code: "changed", now}` and nothing saved when it says something else by now, as for `PUT /api/memory/about/{id}`
  and a week's lines; same prose and source
  checks as `remember`; 400 with the reason, 404 for an unknown id)
- `DELETE /api/memory/findings/{entry_id}` → `{"ok": true}`
- A finding the AI proposes during Research is not kept until you accept it: `GET /api/memory/pending` →
  `{pending: [{id, date, text, sources: [{id, page, title, exists}]}]}`; `POST /api/memory/pending/{id}/accept`
  body `{"text"?}` → the finding, now in `findings`; `DELETE /api/memory/pending/{id}` → `{"ok": true}`. Pending
  findings are in `memory/pending.json`, are not searched, and never go to the AI.

`remember` rules: text is plain prose of at most 400 characters (no code fences, backticks, code-like lines,
HTML, lists or headings, long non-prose strings); `sources` has 1–6 existing note ids, each optionally with
a page that exists (`"id"`, `"id p. 4"`, `"[[id]] p. 4"`). It appends with the date and "Added via AI".
Duplicates are rejected. Past `RB_FINDINGS_MAX_BYTES` (24 KB) the oldest entries roll into the summary.


## ADDED: Browser-extension annotations (web highlights) and PDF import by URL
Used by the Chrome extension's annotate mode (`extension/annotate.js`). No Claude is involved anywhere here.
- Notes gain `"selector": {"exact", "prefix", "suffix"} | null`: a W3C TextQuoteSelector for a web highlight
  (prefix/suffix are ~32 characters of surrounding page text, whitespace collapsed). Written to the frontmatter only
  when set; anything else normalises to `null`.
- `POST /api/clip` additionally accepts `"selector"` and stores it, plus the page `url`, on the fragment.
- `GET /api/fragments?url=<page url>` → `{"url", "paper": PaperRef|null, "papers": {id: PaperRef},
  "fragments": [{"id","title","quote","body","locator","page","parent","selector","created"}]}`: fragments clipped
  from that page (url compared without `#hash` or a trailing slash), oldest first. `paper` is the note `/api/match`
  finds for the page. `PaperRef = {"id","type","title","authors","year","venue","doi","arxiv","url","has_pdf",
  "citation"}` where `citation` is a plain author-year string, e.g. `Vaswani, A., et al. (2017). Attention Is All You
  Need. NeurIPS. arXiv:1706.03762`. 400 without `url`.
- `POST /api/import/url` body `{"url"}` → 201 Note + `"viewer": "/viewer/<id>"` (+ `"duplicate": true` when the paper
  was already in the library, `"existing": true` when it already had a PDF and nothing was downloaded). A link to a
  paper's page rather than its PDF (a publisher's, often paywalled) adds the paper it is, as `/api/import/lookup`
  does with a link, and a free copy is looked for. The server
  downloads the PDF itself (`src/research_brain/urlfetch.py`): http/https only, ports 80/443/8080/8443, no credentials in the URL,
  every hop's host must resolve only to public addresses (loopback, private, link-local, CGNAT, reserved and
  IPv4-mapped forms are refused with 403), at most 3 redirects (502 beyond), at most 100 MB (`RB_URL_IMPORT_MAX_MB`;
  413), and the body must start with `%PDF` (415). Then it dedupes (DOI, arXiv id from the URL or text, S2 id) and
  enriches from Semantic Scholar like `/api/import/pdf`; a known paper without a PDF gets this one attached.
  A OneDrive or SharePoint link shared with "Anyone with the link" is fetched from its download address
  (`?download=1`; personal OneDrive through `api.onedrive.com/v1.0/shares/u!<link>/root/content`). A link to a
  file in your own OneDrive needs your sign-in, so it gets 422 with a message saying to drop it on research brain's
  own window, which downloads it with your OneDrive sign-in and adds it with `/api/import/pdf` (`src/research_brain/cloudfetch.py`).

## ADDED: Library, profiles and storage
Logic in `src/research_brain/paths.py`, `src/research_brain/profiles.py`, `src/research_brain/migrate.py`, `src/research_brain/acquire.py`, `src/research_brain/vaultzip.py`; endpoints in
`src/research_brain/storage_api.py`. Background: [docs/storage-and-distribution.md](docs/storage-and-distribution.md).
- `GET /api/library` → `{"version", "schema", "app_schema", "vault", "profile", "pinned", "legacy", "source",
  "notices": [str], "data_dir", "supervised", "move_legacy_pending"}`. `profile` is `""` and `pinned` true when the
  server was started with `RB_VAULT`/`--vault`. `legacy`: the library is the pre-0.6 `./vault` in the app folder.
  `supervised`: started by `research-brain serve` (so it can restart itself).
- `GET /api/profiles` → `{"profiles": [{"name","path","exists","notes","current","selected","legacy"}], "current",
  "pinned", "vault", "data_dir", "supervised"}`. `current` = open now; `selected` = opens on the next start.
- `POST /api/profiles` body `{"name"}` → 201 `{"name","path"}`. Names: `[a-z0-9][a-z0-9_-]{0,39}` (400); 409 if it exists.
- `POST /api/profiles/switch` body `{"name"}` → `{"name","path","restarting","restart_required"}`. Writes
  `active_profile` to settings.json. Supervised: the server restarts into it (~1 s; poll `/api/library`, then reload).
  Otherwise `restart_required` is true. 404 unknown profile; 409 when pinned.
- `POST /api/library/move-legacy` → `{"restarting","restart_required","command"}`: the legacy `./vault` is moved to
  `<data dir>/profiles/default` on the next (re)start (copy, verify, rename; the old folder is kept as
  `vault.moved-<date>`). 409 when the library isn't the legacy one.
- `GET /api/settings` → `{"unpaywall_email": str, "auto_open_access": bool, "save_mode": "link" | "pdf"}`; `PUT` the
  same fields (partial). 400 for an invalid email or save_mode. `save_mode`: what the extension saves from a publisher
  page, `"link"` (link + text, the default) or `"pdf"` (link + text + PDF). Stored in `<data dir>/settings.json` (per user, all profiles).
- `GET /api/ui-state` → `{"state": {key: json}, "restore": bool}`; `PUT` body `{"state": {key: json | null}}` merges
  (null removes) → `{"state"}`. Stored in `vault/state/ui.json`; keys `[A-Za-z][A-Za-z0-9_.-]{0,63}`, total ≤ 256 KB
  (413). `static/settings.js` mirrors the app's lasting localStorage keys and `lastNote` here.
- Paper imports by DOI / arXiv id / title / S2 id (`/api/import/lookup`, `/api/import/s2`) start a background
  open-access PDF search when the paper has no PDF (`RB_ACQUIRE=0` or `auto_open_access: false` turns it off):
  arXiv, Semantic Scholar `openAccessPdf`, then Unpaywall by DOI (needs `unpaywall_email`). Downloads use
  `src/research_brain/urlfetch.download_pdf` (SSRF-guarded), ≤ `RB_OA_MAX_MB` (60) each, ≤ `RB_OA_DEADLINE` (90 s) per paper. The
  response of the import never waits for it; when a PDF arrives, `/api/events` sends `notes-changed`.
- `GET /api/notes/{id}/acquire` → `{"state": "none"|"running"|"found"|"not-found"|"duplicate"|"has-pdf", "at",
  "source"?, "url"?, "sha256"?, "same_as"?, "tried"?: [{"source","url","error"}], "message"?, "has_pdf"}`
  (recorded in `vault/state/acquire.json`). `POST` → 202 `{"state","started"}` searches now (503 when disabled, 400
  for non-papers).
- `POST /api/import/pdf-bytes?source_url=&doi=&title=&note=&keep_pdf=` body: the raw PDF, `Content-Type: application/pdf` (415
  otherwise) → 201 Note + `"open"` (`/#note=<id>`), `"viewer"` when it has a PDF (+ `"duplicate"`, `"existing"`,
  `"attached"`, `"linked"`). `note=<id>`: attach to that paper (400 for a non-paper, 404 unknown; a paper that already
  has a PDF is returned with `"existing"`); a linked paper becomes `source: "pdf"` and its text is re-extracted from
  the PDF (`[[page N]]` markers replace `[[section …]]`). `keep_pdf=0`: a linked paper from a PDF tab: the text
  with its page markers is kept, the file is not. The extension's **Save PDF to
  research_brain**: the browser downloaded the PDF with the user's own access. Limits: ≤ `RB_UPLOAD_MAX_MB` (150; 413),
  must contain `%PDF` in the first 1 KB (415), not empty (400). Dedupe: sha256 of the bytes against every stored PDF,
  then the page URL (`/api/match` rules), DOI (the `doi` parameter, else from the text) and arXiv id (from an arxiv.org
  `source_url` or the text). A known paper without a PDF gets it attached; one with a PDF is returned unchanged.
  `source_url` is kept only if it is http(s) without credentials.
- `GET /api/vault/export/plan?pdfs=true|false&online=true|false` → `{"files","bytes","online","online_bytes",
  "need","free","free_text","need_text","room","warning"}`: sizes only (nothing is opened), whether there is room,
  and `warning`: the text shown before an export, `{"title","contains","pdfs","readable","not_included",
  "passphrase","no_passphrase","encrypted_ext"}` (what the file holds, that anyone who has it can read it unless a
  passphrase is set, and what is not in it: paper-database keys, the browser extension's key, the local access token).
- `POST /api/vault/passphrase` `{"passphrase"}` (1 to 1024 characters) → 201 `{"id","expires_in": 120}`. Holds the
  passphrase in memory only, under a random id that works once, for the next export or import. This computer
  only. The passphrase is never sent in a URL.
- `GET /api/vault/export?pdfs=true|false[&pass_id=ID]` → `application/zip` download of the whole library (notes,
  pdfs, text, state, memory, topics + `research_brain-export.json` manifest; no `.index/.trash/exports/backups/.git`).
  409, for this and the plan: a folder or file of the library can't be opened, so the zip would not be whole. 503: a folder that held notes
  is not there.
  With `pass_id` the download is that zip encrypted with the passphrase (`application/octet-stream`, a file named
  `.rbvault`: scrypt and AES-256-GCM in chunks, see SECURITY.md); an id that is unknown, used or too old → 400,
  never a plain zip instead.
- `POST /api/vault/import?profile=NAME[&pass_id=ID]` body: the zip or the encrypted export, `Content-Type:
  application/zip` either way. An encrypted export without `pass_id` → 400 "This export is protected with a
  passphrase"; a wrong passphrase → 400 "Wrong passphrase, or the file is damaged"; in both cases nothing is
  created. Decrypted first into a temp file, then imported as a zip with every check below. → 201 `{"profile","files",
  "notes","skipped","skipped_count","manifest","path","allows","remembers"}` (`allows`: what the library's own privacy settings
  allow beyond a new library's, and how many of its questions search by themselves, in words; `remembers`: how many lines its memory
  tells the AI about its user and how many findings it holds, in words, `""` for none). Always into a NEW profile (409 if it exists). Refused before
  anything is written: absolute paths, drive letters, `..`, symlinks (400), no `notes/*.md` (400), entry
  count, per-file/total size and compression-ratio caps (413). A file that can't be unpacked (a password, damage, a name
  too long for this disk) → 400 naming it, and nothing is kept. Two names that are one file here: the second is saved
  as "name 2". Unknown top-level folders are skipped, and so is anything in `state/` that is not on the import's list; one wrapping
  folder is stripped. The imported library is migrated to the current schema.
- Every vault has `state/meta.json` `{"schema", "app_version", "created", "migrations": [...]}`. On start, older
  schemas are migrated after a zip backup to `vault/backups/`; a newer schema stops the server with a message.

## ADDED: Backup (src/research_brain/snapshots.py, src/research_brain/backup_api.py)
A full copy of the library (PDFs, state, note versions) in a folder the user chose, deduplicated by SHA-256, one
snapshot a day while the app runs. Settings live in `vault/state/backup.json`.
- `GET /api/backup` → `{"choice": "set"|"off"|"later"|null, "destination", "ask" (show the first-run question),
  "reachable", "same_volume", "last": report|null, "skipped": {"at","why"}|null, "error": {"at","why"}|null,
  "overdue": text|null (what `GET /api/status` tells, once, about backups that are not made: a failure at once, a folder
  that is away after a week),
  "next": ISO|null, "due", "ask_after", "every_hours": 24, "folders": {"library","documents"?,"papers"?}, "store",
  "running": {"what":"backup","since","files","bytes","copied_bytes"}|null, "job": the last restore|null}`.
  A report: `{"ok","id","at","destination","store","files","bytes","copied_files","copied_bytes","unchanged_files",
  "left_out": {"links","temporary","unreadable","online_only","changed_while_reading","kept"},"browsable","verified","removed": [ids],
  "freed","snapshots","store_bytes","seconds","checked_files","checked_bytes","mended": [files],"damaged": [files],
  "damaged_version": [files],"damaged_lists": [ids]}`. `links`: the links that were not followed (at most 50). `left_out.kept`: files that could not be read now and stay listed as last
  copied (`kept_from` in the manifest). `"away"`: folders of notes that are not there, whose files stay so listed; `"torn"`: notes whose
  file was wiped or cut short, listed as last copied before that (what is there now, when it is anything, as `<name>.cut-short`).
  `checked_*`: how much of what earlier backups stored was read again (at most 512 MB, the longest unread first);
  `mended` were bad or missing and copied again from the library, of `damaged` no good copy is left in any backup, of
  `damaged_version` one version is bad or missing and another is good, `damaged_lists` are backups whose list of files does
  not match its checksum (no stored bytes are deleted while there is one). `verified`: all
  of what this backup lists was read in this run.
- `PUT /api/backup` `{"destination": "/absolute/folder"}` → the state plus `"warning"` (set when the folder is on the
  library's drive). 400: not absolute, a file, can't be made, or inside the library, documents or papers folder.
  `{"choice": "off"}`: don't back up. `{"choice": "later"}`: ask again in a week.
- `POST /api/backup/run` → 202 `{"started": true}`; the backup runs in the background (`running`, then `last`,
  `skipped` or `error` in `GET /api/backup`). 400 without a folder, 409 while one runs.
- `POST /api/backup/let-go` → the same, without what is gone with its folder (`last.lost`: `{folder: files}`), which the
  backups otherwise go on keeping.
- `GET /api/backup/snapshots` → `{"snapshots": [{"id","at","files","notes","pdfs","bytes","browsable"} | {"id","damaged": true}],
  "store", "reachable", "others": [{"store","library","folder","snapshots"}]}`, newest first. `others`: the backups of other
  libraries in the same folder (`folder`: where that library was).
- `POST /api/backup/restore` `{"snapshot": id, "into": "/absolute/new/folder", "store"?: one of "others"}` → 202; the result is `job` in
  `GET /api/backup`: `{"running","files","of","report"|"error"}`, report `{"ok","id","at","into","library","files",
  "verified","bytes","failed": [{"file","why"}],"failed_count","renamed": [{"file","as"}],"renamed_count","adjusted": [files repointed],"left_out"}`. 400:
  unknown or damaged snapshot, too little room, a folder that is not empty, or one inside (or around) the library or the backup folder.
- `POST /api/backup/open-restored` → opens the library of the last restore (`job`): the answer of `POST /api/profiles/switch`.
  It gets a profile named `restored`, `restored-2`, … (the first free name), or the one it has. 409 when nothing was restored since
  the app started, its folder is gone, or the server has a fixed library.
- No backup is made, and none is thinned, while the documents or papers folder is missing, or holds almost nothing of
  what the last backup had of it (`error`).
- Schedule: first check 45 s after the start, then every minute; a backup is due 24 h after the last one, 1 h after a
  skipped or failed try. `RB_BACKUP_SCHEDULER=0` turns it off; `RB_BACKUP_ASK=0` never shows the question.
- CLI: `research-brain backup` also runs this backup when a folder is set; `research-brain restore --from DIR
  --into NEWDIR [--snapshot ID] [--list]`.

## ADDED: Text recognition for scanned PDFs (src/research_brain/ocr.py, src/research_brain/ocr_api.py)
A PDF whose pages have no usable text (no text layer, or a broken one) can have its text recognised on this
computer: macOS Vision, Windows.Media.Ocr, or Tesseract when it is on the PATH. No network call is made and nothing
goes to an AI. Off unless turned on (settings.json `ocr_auto`, `ocr_languages`). The recognised pages are kept in
`vault/text/<id>.ocr.json` (`{"v","pdf_size","pages": {"3": {"text","conf","low","engine","languages","at","boxes"}}}`;
`boxes`: each line's place on the page as shares of it from the top left, in the order of the text's lines) and put
into the paper's stored text (`vault/text/<id>.txt`, the `[[page N]]` markers), so passages, page citations and the
quote check read them; the PDF is never rewritten.
- `GET /api/ocr` → `{"engine": "vision"|"winocr"|"tesseract"|"", "engine_name", "engines": [{"id","name","available",
  "why"}], "why" (no recogniser: the reason), "auto", "languages", "running": [paper ids]}`.
- `PUT /api/ocr` `{"auto"?: bool, "languages"?: ["en","de-DE"] | "en, de"}` → the state. 400 turning it on with no
  recogniser. Turning it on also starts on the scans already in the library.
- `GET /api/ocr/paper/{id}` → `{"has_pdf","pages","missing": [pages with no usable text, not recognised yet],
  "recognised": [...], "low": [recognised pages flagged as low confidence], "scan" (at least half the pages have no
  text), "unread", "engine", "engine_name", "why", "auto", "job": {"state": "queued"|"running"|"done"|"cancelled"|
  "error", "done", "total", "page", "error"} | null}`.
- `POST /api/ocr/paper/{id}` → 202, the same state; recognises the missing pages in the background, one page at a
  time in a limited child process (the limits of src/research_brain/pdftext.py). 400: no recogniser, no PDF, or nothing missing.
- `DELETE /api/ocr/paper/{id}` → stops; pages already recognised are kept and never recognised again.
- A citation check entry (`citecheck.cites[]`) that could not be confirmed against recognised text carries
  `"ocr": "yes"|"low"`.
- `RB_OCR_ENGINE`: `none` (no recogniser), `fake` (the tests' stand-in, reading the JSON file named by `RB_OCR_FAKE`),
  or an engine id. `RB_OCR_SWEEP_AFTER`: seconds after the start before waiting scans are looked for (45).

## ADDED: Tables and equations of a paper's PDF
Tables as rows and columns and displayed equations as pictures, read from the PDF's own geometry on this computer
(`src/research_brain/pdflayout.py`, `src/research_brain/pdftables.py`, `src/research_brain/pdfequations.py`, `src/research_brain/pdfitems.py`, endpoints in
`src/research_brain/pdfitems_api.py`, the page in `static/pdfitems.js`). Read in a limited child process (the limits of
src/research_brain/pdftext.py), kept in `vault/text/<id>.items.json` (`{"v","pdf": {"size","sig"},"pages","no_text","items",
"images": {item id: PNG, base64}}`), made again when the PDF is another one, and moved to the trash with the paper.
Nothing goes to an AI or the internet. In the paper's stored text each displayed equation's run of characters is
replaced by its anchor, `[Eq. (7), p. 4]` (`[Eq. #2, p. 4]`: the page's second equation without a number);
`RB_PDF_EQUATIONS=0` leaves the text as extracted.
- `GET /api/pdfitems/{id}` → `{"id","state": "ready"|"none"|"no_pdf","items","pages","no_text": [pages with no text
  layer, not searched],"tables","equations"}`. `none`: nothing is kept yet; `?build=1` reads the PDF now (422 if it
  can't be read). A table: `{"id","kind": "table","n","label","caption","page","box": [left, bottom, right, top] in
  PDF points,"size": [page width, height],"confidence": "high"|"low","why": [...],"rows" (header first),"csv",
  "markdown","image"}`. With `confidence: "low"` there are no rows, CSV or markdown, only `image` (the table cropped
  from the page). An equation: `{"id","kind": "equation","n","label","page","box","size","anchor","text","image"}`.
- `GET /api/pdfitems/{id}/image/{item id}.png` → the picture kept for an item (every equation; a table of low
  confidence). 404 otherwise.
- `GET /api/pdfitems/{id}/find?label=Eq. (7)&page=4` → the item an anchor means (`Table 2` likewise), reading the
  PDF if nothing is kept yet. 404 when the paper has none.

## ADDED: Folders of papers, cloud folders and disk space
Folders you already keep PDFs in, linked where they are (`src/research_brain/linked.py`, endpoints in `src/research_brain/linked_api.py`);
online-only PDFs and running out of space (`src/research_brain/diskspace.py`). Files in linked folders are never moved, renamed,
changed or deleted.
- `GET /api/linked-folders` → `{"folders": [{"id", "path", "name", "papers", "there", "cloud", "added", "job"}]}`.
  `there`: the folder is reachable now; `cloud`: `"OneDrive"`, `"iCloud Drive"`, ... or `""`; `job`: a running check.
- `POST /api/linked-folders/preview` body `{"path", "names"?}` → `{"path", "name", "pdfs", "known", "online", "cloud", "limit",
  "added", "topics", "folders": [{"dir", "label", "pdfs", "topic", "default", "exists", "shared_with"}]}`. Lists
  names and sizes only (no file is opened). `dir` is the folder inside `path` (`""` for `path` itself); `topic` is
  the name it will get (the deepest folder's name unless `names` says otherwise; `""` = no topic). 400 for a path
  that isn't a folder, or one that is or holds research brain's own folders.
- `POST /api/linked-folders/suggest-names` body `{"path"}` → `{"names": {dir: name}}` from the AI agent, given the
  folder names and up to 15 file names per folder (never the PDFs, and never the name of a paper that is private in
  the library or of a folder that holds only such papers; 403 when that is all there is). 502 when no usable answer.
- `POST /api/linked-folders` body `{"path", "names": {dir: name}}` → 201 `{"folder", "job"}`: adds the folder and
  starts importing. 400 when it overlaps a folder already added.
- `POST /api/linked-folders/{id}/check` → `{"job"}`: add new PDFs, follow moved ones. Also runs at start and every
  10 minutes.
- `GET /api/linked-folders/jobs/{job}` → `{"id", "folder", "state": "running"|"done"|"error", "total", "done",
  "added", "linked", "duplicate", "moved", "missing", "unread", "read", "failed": [str], "current", "message",
  "name", "started", "paused_s"}`. `state` can also be `"paused"` (read online-only PDFs that couldn't be sent back
  are held past 500 MB; `message` says to free space on the folder; it resumes by itself) and `"stopped"`. `unread`:
  papers added from their file names because there was no room to download the PDF; `read`: such papers read on
  this run. `started` is a Unix time, `paused_s` the seconds spent paused (for a time-left estimate).
- `POST /api/linked-folders/jobs/{job}/stop` → the job, stopping after the PDF it's on. `linked`: a paper you
  had without a PDF got this one; `duplicate`: same bytes, DOI or arXiv id as a paper with a PDF (it joins the topic).
- `DELETE /api/linked-folders/{id}` → `{"ok", "papers"}`: stops following it; its papers stay, without PDFs.
- `DELETE /api/notes/{id}?pdf=keep|trash` on a paper whose PDF is linked leaves the file and returns `{"pdf": "left"}`.
- `GET /api/papers-folder` also returns `"cloud"`, `"online_only"`, `"can_free"` (Windows) and `"disk"`.
  `PUT /api/papers-folder/online-only` body `{"on"}` → the same, plus `"freed"`: keep new PDFs online only.
- `GET /api/status` → also `"notices": [text]` and `"told": [{"id", "text", "note", "now"}]`: what happened to the library's files
  that you have to know of. The same words a second time have another `id`; the window says each `id` once, with a button
  that opens `note` (a note's id, or ""). With `now` true it holds for as long as it is in the list, and the window takes it
  away once it no longer is.
- `GET /api/status` → also `"disk": {"free", "free_text", "low", "min_free"}` for the fullest of the papers folder,
  documents folder and library disks.
- Out of space: adding a PDF that would leave less than `RB_MIN_FREE_MB` (300) free → 507 `{"detail"}`; any write
  that fails because the disk is full → 507 `{"detail", "disk_full": true}`. `GET /api/notes/{id}/acquire` can
  answer `"state": "no-space"` with a `"message"`.

## ADDED: Paper metadata (identifiers first; src/research_brain/metadata.py)

```
POST /api/notes/{id}/refresh-metadata  {"keep_edits": true, "title_search": true}   (body optional)
  -> Note + {"metadata": {"found": bool, "source": "crossref"|..., "changed": bool, "errors": [str]}}
     400 for anything but a paper, 404 unknown id, 503 when RB_METADATA=0. Blocks until done (a few seconds).
```

- Every import (`/api/import/pdf`, `/lookup`, `/s2`, `/url`, `/pdf-bytes`, `/linked`, `/api/clip` creating a paper,
  topic-queue accept, Zotero import) schedules a lookup in the background; the sync endpoints wait up to
  `RB_METADATA_WAIT` (3) seconds, so their response usually carries the resolved note. When a lookup changes a
  note, `GET /api/events` sends `notes-changed` with `{"ids": [id], "reason": "metadata", "source": ...}`.
- Order: DOI → Crossref, else DOI content negotiation (DataCite & others) · arXiv id → arXiv API (its journal DOI's
  Crossref record wins; the arXiv id stays in `arxiv` and `csl.custom.arxiv`) · PMID/PMCID → E-utilities · ISBN →
  Open Library · OSTI / NTRS id → their APIs · no identifier: local translation-server (if running) for the URL,
  then a Crossref title search (near-exact match only) · Semantic Scholar · the page's own record.
- `csl` conventions: `type` CSL 1.0 (`article-journal`, `paper-conference`, `chapter`, `book`, `report`, `thesis`,
  `dataset`, preprints `article` with `genre: "Preprint"`, `archive: "arXiv"`, `number: <id>`); `DOI` lower-case;
  `container-title` + `container-title-short`; article numbers (APS/AIP/IOP `063204`) in `number` and, when the
  record has no page range, in `page`; `ISSN`/`ISBN` one comma-separated string; names `{family, given,
  non-dropping-particle, suffix}` or `{literal}` for collaborations; `custom` holds `arxiv`, `osti`, `ntrs` and
  `rb_edited` (legacy fields you edited, kept across lookups).
- Merge: a record replaces the note's only if its source ranks at least as high (zotero > crossref = datacite >
  pubmed > openlibrary = osti = ntrs > translation-server > arxiv > s2 > page). Zotero-imported papers keep Zotero's
  values; only blanks are filled. `PUT /api/notes/{id}` edits of title/authors/year/venue/abstract/url update
  `csl` too.
- `POST /api/import/linked` also accepts (all optional, from extension/extract.js): `pmid`, `isbn`, `osti`, `ntrs`,
  `volume`, `issue`, `pages`, `issn` (list), `publisher`, `journal_abbrev`, `conference`, `genre` (a CSL type),
  `date`. `POST /api/import/lookup` also accepts a PMID, PMCID, ISBN, OSTI or NTRS link; when Semantic Scholar
  finds nothing, the resolver above is asked.

## ADDED: Citing (CSL formatting, citation keys, .bib/RIS/CSL-JSON, auto-export)
Logic in `src/research_brain/cite.py` (CSL records, keys, citeproc-py formatting) and `src/research_brain/bibexport.py` (BibTeX, BibLaTeX, RIS,
CSL-JSON); endpoints in `src/research_brain/cite_api.py`. Frontend: `static/cite.js` (picker `cite.pick` on **Alt+C**, the panel's
Cite menu, topic tools, Library settings › Citations) and `extension/cite.js` (the popup's Cite tab).
- **Record:** `cite.csl_for(note)` = the note's `csl` property (CSL-JSON, written by the metadata resolvers or by
  hand; normalised) or, without one, a CSL item built from `title`, `authors` ("First Last" / "Last, First"),
  `year`, `venue`, `doi`, `arxiv` (`number` + `archive: "arXiv"`), `url`, `abstract`.
- **Keys:** the note's `citekey` property if set (imported from Zotero 7's citation-key field, `Citation Key:` in
  Extra, or Better BibTeX's `better-bibtex.sqlite`); otherwise `<family><year><first non-stopword>`, lower-case
  ASCII, disambiguated `a`, `b`, … (oldest note first, then id). Keys handed out by `/api/cite/keys`, the exports
  and auto-exports are written to the note (`citekey`, without touching `updated`), so they never change.
- **Scopes** (every format/keys/export call): `ids` (fragments stand for their paper), `topic=<slug>` (its papers),
  `note=<id>` (papers the note links with `[[ ]]` or manual links; a paper includes itself), `all=1` (every paper;
  exports only). At most 5000 items.
- `GET /api/cite/styles` → `{"styles": [{"id", "title", "short", "kind": "builtin"|"user", "class", "format",
  "bibliography", "error"}], "default", "copy", "user_dir"}`. Built-in ids: `american-physics-society` (default),
  `american-institute-of-physics`, `ieee`, `american-institute-of-aeronautics-and-astronautics`, `nature`, `apa`,
  `chicago-author-date`. User styles: `user:<file stem>` from `<vault>/styles/*.csl`.
- `POST /api/cite/styles` body `{"filename", "content"}` (the .csl text) → 201 style entry. 400 for: not XML, a
  DOCTYPE or entity declaration, not a CSL `<style>`, a dependent style, > 1 MB, or a style citeproc-py can't read.
  `DELETE /api/cite/styles/{id}` removes a user style (404 for built-ins).
- `POST /api/cite/format` body `{ids?|topic?|note?, "style"?: id (default: settings), "mode": "citation"|"bibliography",
  "format": "html"|"text"}` → `{"html"?, "text", "entries": [{"id", "html"?, "text"}], "style", "ids"}`. Citation =
  one in-text citation for all items; bibliography = the reference list (numbered in the order given for numeric
  styles; topic/note scopes are ordered by key). HTML is reduced to `div.csl-bib-body > div.csl-entry` with `i b em
  strong sup sub span br` only. 404 unknown style; 422 `{"detail"}` when the style can't format (never a 500).
- `POST /api/cite/keys` body `{ids?|topic?|note?}` → `{"keys": {id: key}, "ids", "latex": "\\cite{a,b}", "pandoc":
  "[@a; @b]"}` (keys are saved). `PUT /api/cite/keys/{id}` body `{"citekey"}` → `{"id","citekey"}`; keys match
  `[A-Za-z0-9_:.+/-]{1,100}` (400); 409 when another note already owns it.
- `GET /api/cite/search?q=&limit=&unconfirmed=` → papers only `[{"id","title","year","authors" (≤3),"more_authors","venue","citekey","meta"}]`. `meta` says where the details came from (src/research_brain/provenance.py, read from `meta_source`, `meta_checked` and the fields you edited): `{"state": verified | zotero | page | pdf | unconfirmed, "label", "source", "source_name", "checked", "edited", "tip", "lookup"}`. `unconfirmed=1` lists only the papers no registry confirmed (page, pdf, unconfirmed), by title, up to 200. Exports and formatted bibliographies carry none of this.
- `GET /api/cite/provenance` → `{"verified","zotero","page","pdf","unconfirmed","papers","unconfirmed_total"}`: how many papers are in each state
  (the library's full-text search, recent papers for an empty q; `citekey` is the key it has or would get).
- `GET /api/cite/settings` → `{"style", "copy": "formatted"|"citekey"}`; `PUT` the same (partial; 400 unknown style or
  copy). Stored in `<data dir>/settings.json` (`cite_style`, `cite_copy`).
- `GET /api/export/bibtex?ids=a,b|topic=|note=|all=1&flavor=bibtex|biblatex` (default biblatex),
  `GET /api/export/ris?…`, `GET /api/export/csl-json?…` (CSL-JSON with `id` = key) → a download (`Content-Disposition:
  attachment`, `inline=1` for inline). 400 without a scope or with a bad flavor; 404 unknown topic/note. Types:
  article-journal → `@article`, paper-conference → `@inproceedings`, book → `@book`, chapter → `@incollection`,
  thesis → `@phdthesis`/`@mastersthesis` (genre), report → `@techreport` (BibLaTeX `@report`, `type = {techreport}`),
  arXiv preprints → `@misc` with `eprint`, `archiveprefix`/`primaryclass` (BibLaTeX `eprinttype`/`eprintclass`) and,
  for BibTeX, `howpublished = {arXiv:…}`; webpages → `@misc` (BibLaTeX `@online`).
- `GET /api/cite/auto-exports` → `{"exports": [{"id", "scope": "all"|"topic:<slug>", "flavor", "path", "written"
  (ISO or ""), "error", "entries"}]}`. `POST` body `{"path", "scope", "flavor"}` → 201 (written right away; `error`
  says why not). `DELETE /api/cite/auto-exports/{id}` stops it (the file is left). Kept per library in
  `<data dir>/settings.json` (`cite_auto_exports`, keyed by the vault's path), never inside the vault. A background
  thread rewrites each file when the store changes, a topic file changes or the file watcher reports an outside
  edit (`RB_AUTO_EXPORT=0` turns the thread off); a file is only written when its text changed. Path rules (400):
  absolute, `*.bib`, no `..`, its folder exists, not a symlink, not in the app's folder or the library's internal
  folders, and new/empty or starting with `% Written by research brain`.

## ADDED: Privacy (src/research_brain/privacy.py, src/research_brain/privacy_api.py)
An item is **private** if its frontmatter says `private: true`, or its type is in the library's
`private_by_default` set (default `["note", "question"]`; "note" = a standalone note, no parent) and it doesn't
say `private: false`. A fragment or note whose parent is private is private. Private items are never sent to an
AI agent and are left out of exports by default; search and similarity are unaffected. SECURITY.md has the rules.
- Note JSON (`GET /api/notes/{id}` and every endpoint that returns a note) carries `private` (effective, bool) and
  `private_explicit` (`true`/`false` from the file, or `null` when the default applies). `PUT /api/notes/{id}`
  accepts `{"private": true|false|null}`; `POST /api/notes` accepts `private` too.
- `POST /api/notes/{id}/privacy` `{"private": true|false|null}` → the note. `null` removes the property.
- `/api/graph` nodes carry `"private": bool`.
- `GET /api/privacy` → `{"settings": {"private_by_default": [...], "private_ok_for_local_ai": bool},
  "kinds": ["note", "question", "paper", "fragment", ...], "counts": {"private", "total"},
  "on_hold": why the settings can't be read just now (everything is private then and nothing is sent), or "",
  "lost": [{"id", "title", "at", "part"}]: private items whose files are gone and were not deleted in the app; all their words are still held back.
  One whose text is all in a private item that is there is not in the list while that is so. "part": the file of that id is there, but not all of what
  the item said, "lost_unknown": true when that list was lost or damaged itself, so that there may be more}`.
- `POST /api/privacy/let-go` `{"ids": [...]}` → same shape. You deleted these (ids in `lost`) yourself: their words are held back no more.
  The id `"?"`: go on without the list that was lost (`lost_unknown`). 409 with the reason while `state/private_lost.json` holds something else than the app's own.
- `PUT /api/privacy/settings` `{"private_by_default"?: [types], "private_ok_for_local_ai"?: bool}` → same shape.
  Stored in `vault/state/privacy.json`. `private_ok_for_local_ai` lets an agent of kind `local-server` read
  private items; cloud CLIs never can.
- `GET /api/privacy/log?limit=200` → `{"entries": [{"at", "agent", "agent_name", "kind", "model", "purpose",
  "items": [ids], "private_items": [ids], "chars"}] (newest first), "titles": {id: title}, "path"}`. One entry per
  send to an AI agent (`vault/state/ai_log.jsonl`, rotated at 5 MB); never any content.
- AI endpoints: critique (plain and stream), explain and review check answer **403** with a plain message when an
  item involved is private. Chat and Research leave private items out of retrieval. If an outgoing prompt still
  contains a private id or 16+ copied words of a private item, the call is refused before anything is sent: 403
  `{"detail": "This includes private notes (…), so nothing was sent to …"}` on plain endpoints, an `error` SSE event
  on streams. Agent tools (`/api/agent/tools/{name}`) never return private items.


## ADDED: Idea cards (claims, equations, quantities, methods)
Logic in `src/research_brain/cards.py` (storage, extraction, quote check, links, search) and `src/research_brain/units.py` (pint); endpoints in
`src/research_brain/cards_api.py`; UI in `static/cards.js`. Cards are machine-suggested until the user confirms them; confirmed and
edited cards are the user's knowledge (the only ones chat and Research see).

```json
Card = {"id": "c_<8 hex>", "paper": "note-id", "kind": "claim" | "equation" | "quantity" | "method",
        "text": "one sentence", "latex"?: "n_e = ...",                       // equations
        "quantity"?: {"name", "symbol", "value": float, "uncertainty": float|null, "unit", "conditions",
                      "canonical_unit_value", "canonical_uncertainty", "canonical_unit", "canonical_dim"},  // SI, derived
        "locator": {"quote": "verbatim, <= 300 chars", "page"?: int, "section"?: "3.2"|"Abstract"|..., "verified": bool},
        "status": "suggested" | "confirmed" | "edited" | "rejected", "origin": "ai" | "user", "private": bool,
        "created", "updated"}
```
Stored in `vault/cards/<paper-id>.json` as `{"paper", "cards": [Card], "extractions": [{at, agent, added, dropped,
duplicates, calls}]}` (indented JSON; in backups and the library zip). Responses add `paper_title`, `year`, `citekey`
(display only, never written), `where` ("p. 4", "§3.2", "abstract"), `href` (`/viewer/<id>#page=N` for a PDF, the
article URL at the page or passage for a linked paper, else ""), for quantities `value_text`, `canonical_text` and
`custom_text` (the text isn't the generated one), and `links: [{card, paper, paper_title, citekey, where, kind,
conflict, score, text, status, href, value_text}]` + `conflicts` (count).

- `GET /api/papers/{id}/cards` → `{"paper": {id, title, has_pdf, has_text, source, private}, "cards": [Card+],
  "counts": {suggested, confirmed, edited, rejected}, "agent": {available, name, id, why}, "job": Job|null,
  "extractions", "default_private": bool, "max_ai": 25, "unreadable": "" or why its file can't be read}`. 404 unknown, 400 not a paper.
- `POST /api/papers/{id}/cards` body `{kind, text?, latex?, quantity?, locator?: {quote, page?, section?}, private?}` →
  201 Card (origin `user`, status `confirmed`; `private` defaults to true when standalone notes are private by
  default, src/research_brain/privacy.py). A quote found in the paper is marked `verified` and gets its page. 400 for a bad kind, a
  quantity without a numeric value, or empty text.
- `PATCH /api/cards/{card_id}` body: any of `kind, text, latex, quantity, locator, status, private` → Card. Changing
  an AI card's content makes it `edited`; `status` confirms (`confirmed`), rejects (`rejected`) or restores
  (`suggested`). `was`: the Card's `rev` the edit started from; `409 {code: "changed", now, rev}` when it says something
  else by now. 404 unknown card, 400 bad values.
- `DELETE /api/cards/{card_id}` → `{"ok": true}`.
- `POST /api/papers/{id}/cards/confirm-all` body `{ids?: [card id]}` → `{"confirmed": n}`.
- `POST /api/papers/{id}/cards/extract` → 202 `{"job_id", "state": "running"}` (or the running job with
  `already_running`). 400 no text, 403 a private paper (unless the local-AI exception allows it), 409 already 25 AI
  cards, 429 two extractions already running, 503 no agent available ("You can still add cards by hand.").
- `GET /api/cards/jobs/{job_id}` → `Job = {"id", "paper", "state": "running"|"done"|"error", "done", "total", "added",
  "dropped", "duplicates", "errors", "message", "agent", "started", "finished", "cards": [ids]}`.
- `GET /api/cards?kind=&q=&quantity=&status=&paper=&limit=` → `{"cards": [Card+], "total", "private", "quantities":
  [{name, count}]}`; `private`: how many private cards `export.csv` with the same parameters holds. Local only: `q` ranks by reciprocal-rank fusion of the embedding (or TF-IDF) and BM25 over the card text,
  quantity, conditions, quote and paper title, keeping cards that match either; `quantity` keeps quantity cards of
  that quantity ("electron temperature", "T_e", "Te"); `status` = `all` (default: all but rejected), `known`
  (confirmed + edited) or a comma list. Without `q`, ordered by paper title then creation.
- `GET /api/cards/export.csv?…` (same parameters) → `text/csv` attachment with columns `kind, name, symbol, value,
  uncertainty, unit, canonical_value, canonical_uncertainty, canonical_unit, conditions, text, latex, paper, citekey,
  year, where, quote, status, origin, conflicts, card_id`. All your cards, private ones too, unless
  `include_private=false`; the Ideas view says how many beside the link. Text cells starting with `= + - @` are prefixed with `'`.
- `GET /api/cards/links` → `{"links": [{a, b, a_paper, b_paper, kind, score, conflict}]}` (derived, cached in
  `.index/card_links.json`, rebuilt when a cards file changes).
- `GET /api/graph`: paper nodes gain `"cards"` (cards that aren't rejected) and the response gains
  `"card_links": [{a_paper, b_paper, kind, conflict, a, b}]` (data only; the graph doesn't draw them yet).
- Research: agent tool `cards_search {query, kind?, k?}` (offered only when confirmed cards exist; confirmed and
  edited cards that are neither private nor from a private paper) and the universal protocol action
  `{"action": "cards", "query": "...", "kind"?: "quantity"}`. Chat adds up to 6 matching confirmed cards to its
  context ("CONFIRMED IDEA CARDS"), privacy-filtered the same way.
- Python (other features, e.g. open questions): `cards.for_paper(paper_id, confirmed_only=True)`,
  `cards.search(text, k=8, confirmed_only=True, kind=None, quantity=None)`.

**Extraction protocol.** Only the paper's own text is sent (its extracted text without the reference list, plus the
abstract when the text doesn't start with it), through `agents.ask_parts(..., purpose="card-extraction",
sources=[paper id])`, so the privacy guard checks it and `state/ai_log.jsonl` records it. The text is cut into parts of
about 6,000 characters (`RB_CARDS_WINDOW`) along page and section markers; parts with the abstract, results,
discussion and conclusions go first, introduction and background last; at most 6 calls (`RB_CARDS_MAX_CALLS`), 10
cards per call, 25 AI cards per paper over all extractions (`RB_CARDS_MAX`), 600 s per extraction (`RB_CARDS_BUDGET`),
two extractions at once (`RB_CARDS_MAX_JOBS`). The model replies with one JSON object `{"cards": [{kind, text, quote,
latex?, quantity?}]}` (a code fence, prose around it or a bare list are accepted; one corrective retry).

**Hallucination guard.** A card is kept only if its quote is found in the paper text: exactly after normalising (case,
whitespace, NFKC ligatures, dashes and quotes, end-of-line hyphenation), else ignoring punctuation, else a fuzzy match
covering at least 85% of the quote within the part it came from. The stored quote is replaced by the paper's own text
at that spot (whitespace collapsed, at most 300 characters) with its page or section. A quantity is also dropped
unless its value (or both ends of value ± uncertainty) is among the quote's numbers. Then duplicates (same kind and the
same quote, a text ≥ 85% similar, the same equation, or the same quantity and value) are skipped, against all the
paper's cards including rejected ones, so a rejected suggestion doesn't come back.

**Links and conflicts.** Quantity cards of different papers are linked when they are the same quantity (a known
concept such as electron temperature from the name or symbol, else ≥ 60% name-word overlap, else the same symbol) with
the same SI dimension. They conflict when their conditions are comparable (no shared operating parameter that differs
by more than 20%, and the descriptions share words or a parameter, or one says nothing) and the SI values differ by
more than the combined uncertainty (√(σa² + σb²), a missing one counting as 0), or by more than 30% of the larger
when neither gives one. Other cards are linked within the same kind when their embeddings' cosine similarity is
≥ 0.78 (sentence-transformers; `RB_CARD_LINK_ST`) or ≥ 0.5 (TF-IDF; `RB_CARD_LINK_TFIDF`), at most 6 per card, or when
two equations have the same normalised LaTeX. Rejected cards take no part.

## ADDED: Open questions (src/research_brain/questions.py, src/research_brain/questions_api.py)

A question is a note with `"type": "question"`: create, edit and delete it with the notes API
(`POST /api/notes {"type": "question", "title", "body"?}`, `PUT /api/notes/{id} {title?, body?, answer?,
question_status?}`, `DELETE /api/notes/{id}`). New questions start `question_status: "open"` and private
(src/research_brain/privacy.py). The body is what the question means in more detail (the matcher uses title + body + tags);
`answer` is a wikilink field like summary and body. Deleting a question moves its evidence file to `.trash/`.

Evidence (the user's decisions) is stored in `vault/state/questions/<question id>.json`:
`{"items": [Evidence]}` with

```json
{
  "id": "3f2a9c01b7de",                       // stable: sha1 of key
  "key": "passage:<note>:<page>:<section>:<text hash>" | "note:<id>" | "paper:<id>" | "card:<card id>",
  "kind": "passage" | "note" | "paper" | "card",   // passage = paper text; paper = its abstract or your summary;
                                              // note = a note or fragment; card = an idea card (src/research_brain/cards.py)
  "ref": {"note": "paper-or-note-id", "page"?: 3, "section"?: "3.2", "card"?: "c_1234abcd", "parent"?: "paper-id"},
  "score": 0.29,                              // cosine similarity in the passage index's space
  "found_at": "ISO8601",
  "verdict": "new" | "supports" | "against" | "related" | "dismissed",
  "user_note": "string",
  "snippet": "the passage (≤ 600 chars)",
  "title": "source title when found",
  "decided_at"?: "ISO8601"
}
```

- `GET /api/questions` → `{"questions": [{id, title, question_status, created, updated, last_seen, answered,
  tags, counts, new_evidence, latest_evidence}], "total_new": n, "matching": {runs, enabled}}`. Open first, then
  parked, then answered; most new evidence first. `counts = {new, untriaged, supports, against, related,
  dismissed, total}`: `new` = untriaged items found after `last_seen` (the badge), `untriaged` = verdict "new".
  `total_new` sums `new` over open questions.
- `GET /api/questions/{id}/evidence` → `{"question": {id, title, question_status, last_seen}, "items":
  [Evidence + {"new": bool, "where": "p. 3" | "§3.2" | "", "href": "/viewer/<id>#page=3" | article URL | "",
  "source": {id, title, type, year, authors, exists, paper: {id, title} | null}}], "groups": [{verdict, label,
  count}], "counts", "ai": {"available": bool, "reason": "why not, in plain words"}}`. Items are sorted by group
  (to triage, supports, against, related, dismissed), new first, best score first. 404 if not a question.
- `PUT /api/questions/{id}/evidence/{eid}` `{"verdict"?: ..., "user_note"?: "...", "was"?, "kept_as"?}` → `{"item", "counts"}`.
  `was`: the note the edit started from; `409 {code: "changed", now}` when it says something else by now, and nothing is saved.
  400 for an unknown verdict, 404 for an unknown item. Setting `"new"` puts an item back under To triage.
- `POST /api/questions/{id}/seen` → `{"last_seen", "counts"}`. Doesn't change the note's `updated`.
- `POST /api/questions/{id}/rescan` → `{"added": n, "counts"}`: look for evidence now (local, synchronous).
- `GET /api/questions/settings` → `{"threshold_tfidf", "threshold_dense", "daily_cap", "embedder", "family":
  "tfidf" | "dense", "threshold": in effect, "defaults": {...}}`; `PUT` the same three keys (400 outside 0-1 /
  1-100). Stored as `questions` in the app settings file.
- `POST /api/questions/{id}/summarize` → `{"text", "used", "left_out"}`: an optional AI summary of the kept
  evidence. **403** with a plain reason while the question is private (the default), or when every kept piece
  comes from a private note; evidence from private notes is left out (`left_out`). Goes through the agents
  layer's privacy guard like every AI call.
- `GET /api/graph`: question nodes have `"type": "question"` and `"new_evidence": n`; the payload has
  `"question_links": [{"q": question id, "paper": note id, "verdict": "supports" | "against" | "related"}]`, one per
  question, source and verdict (a fragment's or card's evidence points at its paper). Dismissed and untriaged
  evidence makes no link.

**Matching (local only; nothing about a question is sent to an AI agent).** Candidates come from the passage
index (`ChunkIndex.search`, BM25 + embeddings fused by RRF, which now also returns each passage's absolute cosine
`sim`), whole-note similarity from the note index, and `app.cards.search` / `for_paper(confirmed_only=True)`
when idea cards exist. Each candidate is scored by cosine similarity in the passage index's space
(`ChunkIndex.similarity`) and kept if it clears the threshold (TF-IDF 0.12, sentence-transformers 0.40); with TF-IDF it
must also share 3 of the question's (stemmed, non-stop) words. Then: deduplicated against every stored item; a
dismissed passage blocks its page/section, a dismissed note/paper/card its source; a note- or abstract-level match
is skipped when a passage or card from the same source is evidence; at most 2 new items per source per scan and
`daily_cap` (10) per question per day, best score first. Questions are never indexed as passages and never
evidence for each other. The background matcher (one thread) runs debounced (2 s, `RB_QUESTIONS_DEBOUNCE`) after
any note save or delete (`Store.listen`), any live event (`notes-changed`, `cards-changed`, metadata), and a slow
poll (30 s, `RB_QUESTIONS_POLL`); it skips a question when neither it, the library, the cards, the settings nor
the date changed. Only open questions are scanned in the background. `RB_QUESTIONS_MATCH=0` turns it off.

## ADDED: Find papers and On deck (src/research_brain/finder.py, src/research_brain/finder_api.py)

A one-shot AI search for a topic. The agent runs the same locked-down loop as a question's agent search
(src/research_brain/agent_scout.py, with "read" and "propose" also taking a list); its proposals wait On deck for review.
State: `vault/state/finder.json`.

| Method | Path | Body | Returns |
|---|---|---|---|
| GET | `/api/finder` | | `{searches, items, deck, running}`: searches newest first (`status`: running, done or error, with `error`, `added`, `lookups`, `tokens`); items with `paper` (authors, year, venue, access, doi, arxiv, url, abstract), the agent's `why`, `status` (deck or dismissed) and `library_id` once it's in the library; `deck` counts papers waiting |
| POST | `/api/finder/search` | `{topic, detail?, since?: any\|10y\|5y\|3y\|1y}` | 202 `{search}`; runs in the background (400 for a topic under 3 characters, 503 when online lookups are off) |
| PUT | `/api/finder/items/{id}` | `{status: deck\|dismissed}` | `{item, deck}` |
| DELETE | `/api/finder/searches/{id}` | | forgets the search and its papers still on deck; dismissed ones stay so they aren't proposed again |

Adding a paper uses `POST /api/import/lookup` with its DOI, `arXiv:<id>` or title.

A web-search answer's papers go On deck too (`from_answer`): those it names by DOI or arXiv id, and those it
links on a publisher's site without one (ScienceDirect, AIP, Oxford, ResearchGate and other paywalled pages),
found from the link by src/research_brain/paperlink.py. A free copy is looked for for each, at once.

## ADDED: Through your library (src/research_brain/libraryget.py)

`library_proxy` in `GET/PUT /api/settings`: your library's sign-in link (https, ending in `url=` or holding
`{url}`; 400 otherwise; "" removes it).

| Method | Path | Returns |
|---|---|---|
| POST | `/api/notes/{id}/library-access` | `{url, watching, minutes}`: the paper's DOI (else its link) through your library's sign-in, for the browser to open; 409 with no library link set. While no PDF is attached, Downloads (`RB_DOWNLOADS` overrides) is watched for 10 minutes: the first new PDF with the paper's DOI or whole title on its first pages is copied in and attached (`notes-changed` with `reason: "library-pdf"`); others are left alone |
| GET | `/api/notes/{id}/library-access` | `{watching, attached}` |

## ADDED: Novelty check (src/research_brain/novelty.py, src/research_brain/novelty_api.py)

How many papers already did something like an idea, and how close they came. In the app it is a mode of
Ask (Quick, Research, Novelty): what you type is the idea, and the answer card shows the preview, then the report.
The idea is split into parts; the searches go to OpenAlex and arXiv; the library is searched locally; the
references and citing papers of the closest hits are followed (co-cited papers count); every paper is scored
against the idea and each part on this computer; when the AI may read the note it reads the closest abstracts
and labels them. A private note is checked against the library only. State: `vault/state/novelty.json`.

| Method | Path | Body | Returns |
|---|---|---|---|
| POST | `/api/novelty/plan` | `{text, note_id?, use_ai?, kind?, depth?}` (no `note_id`: the typed idea) | the preview: `{title, idea, parts: [{name, text}], queries, planned_by_ai, online, online_why, ai, ai_why, typed, from_selection}`; nothing goes to a paper index |
| POST | `/api/novelty` | `{text, note_id?, parts, queries, use_ai?, kind?, depth?}` | 202 `{run}`; runs in the background (queries are dropped when the note is private). `kind`: `novelty` (an idea) or `topic` (Deep research: a report on a topic). `depth`: `quick` (the one-pass check), `thorough` or `exhaustive` (src/research_brain/deepsearch.py: every index, every abstract screened by the AI, searches added in the field's words, citations followed until saturation, the most relevant papers read in full) |
| GET | `/api/novelty?note_id=` | | `{runs, running}`: the note's checks, newest first |
| GET | `/api/novelty/runs/{id}` | | a run: `status` (running, done, error), `stage`, `counts` {close, partial, background, examined, via_citations, in_library, new, compared}, `years`, `verdict`, `uncovered`, `papers` (each with `band`, `parts` levels 0 to 2 per part, `why`, `via`, `cited_by_seeds`, `cites_seeds`, `library_id`, `new`) | A deep run also has `kind`, `depth`, `report` (Markdown citing papers as [P3], a topic's), `coverage` {searches: [{query, source, found, new, error, stage}], refined, rounds: [{round, seeds, found, new_relevant}], saturated, funnel {found, from_searches, from_citations, screened_by_ai, screened_locally, relevant, high, read_in_full, abstract_only}, read, unread: [{title, why}], errors}, and each paper its `handle`, `rel`, `aspects`, `note` (from its full text) and `read_from`; while running, `round`, `screened`, `relevant`, `read`.
| GET | `/api/novelty/runs/{id}/record?format=` | | a deep run's record for a methods section (src/research_brain/runrecord.py), every number read from the stored run. No `format`: `{record, methods, flow: [{stage, step, n, note}], flow_markdown}`; `md` (the paragraph, the flow table, citation rounds, screening passes, every search), `json` (the record, the flow and the paragraph) or `csv` (one row per search: stage, query, source, sent_at_utc, asked, returned, taken, new_records, error) as a file. A number the run did not keep (a run made before records were kept) is `null`, "not recorded" in the prose, and named in `record.not_recorded`. 400 for a quick check, 409 while it runs. The run keeps for it: `record` {app_version, screening {by_ai, model {agent, agent_id, model}, local, local_floor}, limits, filters {since, by_source}}, and in `coverage`: each search's `at` (UTC), `asked`, `taken`; `records` {library, searches, citations, dropped}; `screens` [{stage, at, screened, by_ai, locally, kept, excluded}]; each round's `at` and `records`; `full_text` {sought, not_retrieved}; `funnel.excluded`, `funnel.excluded_by_ai`, `funnel.not_screened` |
| POST | `/api/novelty/runs/{id}/stop` | | `{stopping}`: a deep run stops searching and writes up what it gathered (`stopped: true` on the run) |
| DELETE | `/api/novelty/runs/{id}` | | forgets it |

A finished check is announced on `GET /api/events` as `novelty-done` `{id, note_id, title, status, error, counts}`.
A chat message keeps its check as `novelty` (the run id) in `/api/chats`.

## ADDED: The browser extension's key (src/research_brain/extkeys.py, src/research_brain/localauth_api.py)

| Method | Path | What |
| --- | --- | --- |
| POST | `/api/extension/code` | `201 {code, expires_in}`: a one-time connect code (10 min) |
| POST | `/api/extension/connect` | `{code}` → `201 {key: {id, name, created, last_seen}, token}`: the extension's key, only for the extension's own origin; `400`/`410` bad or used code, `429` too many tries |
| GET | `/api/extension/keys` | `{keys: [{id, name, created, last_seen}]}`: the connected browsers |
| DELETE | `/api/extension/keys/{id}` | revoke one |

The key may use the methods and paths in `EXTENSION_OK` (`src/research_brain/extkeys.py`) and gets `403` from every
other one, including any added later: an endpoint the extension needs goes in that list. A request that isn't from this
computer gets `403` whatever it carries (SECURITY.md, "This computer only").

Also: `GET /attachments/{name}` (an image in a note), `GET /manifest.webmanifest` and `GET /sw.js` (the web app's
manifest and its service worker, which caches `/static/` only).

## ADDED: Writing and importing notes (src/research_brain/noteimport.py, static/notes-editor.js, static/noteimport.js)

- `POST /api/notes/convert-html` `{html}` → `{markdown}`: formatted text pasted into a note (Google Docs, Word,
  Apple Notes, Notion, web pages) as Markdown: headings, bold/italic/strike/`==highlight==`, links (http, https,
  mailto only), nested and numbered lists (4 spaces a level), checkboxes, quotes, code, tables. Scripts, styles and
  other links are dropped.
- `POST /api/notes/image?name=` raw `image/jpeg|png|webp|gif` body (≤ 25 MB, checked by its first bytes) →
  `201 {url, markdown}`: a figure stored in `vault/attachments/`, served at `/attachments/{name}`. The page turns
  HEIC and other photos into JPEG first.
- `POST /api/import/notes` multipart `files` (one or more) + optional `topic` → `201 {created: [{id, title}],
  skipped: [{name, why, count?}]}` (`count`: a line that stands for that many files of a zip, which aren't notes or whose
  path leads out of it). Reads `.md/.markdown/.txt` (YAML frontmatter `title`/`tags`, else a first `# Heading`,
  else the file name), `.html/.htm`, `.docx`, and `.zip` files of them (hidden folders and `__MACOSX` skipped;
  at most 2000 notes and 200 MB unpacked). A note with the same title and text as one you have is skipped, and put in
  `topic` when it isn't there yet.
- `POST /api/import/handwritten` multipart `files` (one PDF, or JPEG photos: one PDF page each, in the order sent)
  + optional `title`, `topic` → `201` Note (type `note`, tag `handwritten`, `has_pdf`). The scan is kept as it is;
  a scan without a text layer is fine.
- `GET /api/notes/{id}/scan` → `{pages}`; `GET /api/notes/{id}/scan/{page}.png` (from 1) → a page as a picture.
- `POST /api/notes/{id}/transcribe` `{send_private?}` → Note: the active AI writes the scan out as Markdown, added
  under the note's text; the scan stays. 403 for a private note (notes are private by default) unless
  `send_private` is true, or when its title holds another private note's text; 409 as for any AI request held back by
  the plan's buffer; 400 when the note has no scan or the AI can't read images (`reads_images` in
  `/api/status` `agent`: Claude Code, Ollama and local OpenAI-compatible servers, with a vision model).
- Editor keys (every Markdown field you write in, not the chat box): Tab / Shift+Tab nest and un-nest list items
  and never leave the field (Esc, then Tab, does); Enter continues a list, an empty item un-nests or ends it;
  Cmd/Ctrl+B, I; Cmd/Ctrl+Shift+H highlight, Cmd/Ctrl+Shift+X checkbox. The note body has a formatting bar.
  Checkboxes tick in the reading view.

## ADDED: A question is kept as it is sent (static/app.js saveAsked, static/viewer.html)
- `PUT /api/chats/{key}` is sent with the question before it is answered, and again with the answer. A `user` message that
  no `assistant` message follows has no answer: the chat shows it with Ask again and doesn't send it with the next question.
  While it is being answered in another window of the same browser (a Web Lock says so, `static/drafts.js` answering) that is
  said instead, and the answer is shown once it is saved.
- An answer that is shown is kept in the browser until the conversation is saved with it (`static/chatkeep.js` journal). What a
  closed window left is saved by the next one: `POST /api/chats/{key}/answer` body `{"question", "answer", "title", "fresh"}` →
  `{"added"}`. It goes under that question, if the question is still there (in Past chats too) and has no other answer; `fresh`:
  the question had not been saved either and is added too. An edit of an answer (its slides, a figure's caption) is kept and
  sent the same way.

## ADDED: One conversation in several windows (src/research_brain/chats.py merge, static/chatkeep.js)
- The library has the one copy that is kept, also of a conversation about a paper. Every message has an `id` that never
  changes, made by the window it was written in; a message saved by an earlier version is given one made from its words, the same
  wherever it is read. An answer that was edited has `v` `{window: when it last edited it}`: one text was made from another when
  its `v` has all of the other's. `did`: when its `pin` or `regionEdit` last changed. None of these goes to an AI or into an export.
- `PUT /api/chats/{key}` body `{"messages", "title", "gone", "begun", "by", "library"}`: `gone` the ids of what the window took
  out, `begun` it began with New chat, or is not the current conversation any more (when it is not in Past chats either, it is
  the current one again, and that one goes there), `by` the window. → the conversation as it is kept now, with what other
  windows said, and `names` `{id: the id it has here}`. A later edit takes the place of the one it was made from; of two made from
  the same text both are kept. When the conversation was put away meanwhile, what is new goes there, and `key` says so.
  Without `gone` (a window of an earlier version, which sends the whole conversation as it has it, without ids) nothing is
  taken out either. Messages of another conversation than the one that is here become the current one, and that one goes to
  Past chats, unless they go on with one that is there already: that one gets them. So it does when `messages` is empty, unless a copy of it is there already.
- `GET /api/events` sends `chat-changed` `{"key", "by"}` when a conversation changed: a window that has it open reads it again.
- `POST /api/chats/{key}/reopen` → the conversation: one of Past chats is the current one again, and the current one goes there.

## ADDED: The chat opens on the conversation just left, or on a new one (src/research_brain/chats.py put_away)
- `POST /api/chats/{key}/put-away` → `{"key": "<key>~<stamp>"}` (`""` when there was nothing to keep): the
  conversation under `key` becomes an earlier one (Past chats), whole and with the time it was last used, and `key`
  starts empty. The page calls it when the chat is opened on a conversation last used more than an hour ago; one
  used since then goes on. A paper's conversation is never put away for its age. New chat calls it with
  `{"ids": [the messages it has], "by"}`: a conversation that is another one by now stays.

- A conversation whose file can't be opened just now: `GET`, `PUT` and `put-away` answer 503 in plain words and change
  nothing; `GET /api/chats` lists it with `held: true` (and `count` 0).

## ADDED: Continue on your phone (src/research_brain/chats.py handoff)
- `POST /api/chats/{key}/handoff` body `{"messages": [...], "title"}` (the chat's messages, as `PUT /api/chats/{key}`
  takes them; empty = the saved conversation) → `{"text", "messages", "left_out", "condensed"}`: the conversation
  written out as one prompt to paste into any AI app (what it was about, the paper's abstract and your summary for
  a paper chat, the earlier part condensed, the messages, the library papers it drew on, and a line asking the AI
  to pick up from there). Nothing is sent anywhere; the page copies it or hands it to the share sheet.
- Private items stay out, as in an export: a message that names or copies 8 or more words of a private item is
  replaced by a line saying so (`left_out` counts them), `[[links]]` to private notes become "a private note",
  private papers aren't described. Past `HANDOFF_CHARS` (60,000) the oldest messages are folded into the condensed
  part (`condensed`). 400 when there's nothing to continue, or if a private note would still be copied.
- Frontend: the phone button in the chat header and the command "Continue on your phone" (static/app.js
  `continueOnPhone`).

## ADDED: Updates (src/research_brain/updates.py, src/research_brain/updates_api.py)

- `GET /api/update?force=false` → `{"current", "latest", "newer", "notes", "url", "published", "checked", "enabled",
  "system", "can_install", "reason", "installing", "result"}`. Asks the update source (the public GitHub release,
  or `RB_UPDATE_SOURCE`) about once an hour unless `force`. `result` is how the last update from the app went
  (`{"ok", "from", "to", "version", "error"?, "log"?}`), until acknowledged. When the newer release isn't signed by the
  project, or was changed since it was signed, `refused` says so, `can_install` is false and `reason` holds the same words.
- `POST /api/update/install` `{}` → `{"ok", "from", "to"}`: downloads the new version, unpacks it beside
  the running one and tries it, then stops research brain; a small program starts the new version. 409 when up to date, already installing, or
  this copy can't update itself (a source checkout: `reason`); 502 when the download fails, the disk is full, the
  library could not be opened again (a file that says where things are is damaged, or a folder is not there), or when the release
  isn't signed by a key the app ships or a file doesn't have the SHA-256 its signed `latest.json` gives (the message says
  which; nothing is installed. SECURITY.md, "Updates").
- `POST /api/update/ack` `{}` → `{"ok": true}`: the app has shown `result`.

## ADDED: Reorganizing topics and AI connection analysis

- `POST /api/topics/auto-sort` also takes `{"folder": "<linked folder id>"}`: every paper in that folder of papers;
  `"count": n` asks for exactly n topics in all (0: the AI decides); `"existing_only": true` sorts only into the
  topics you have (never a new one; 400 with none), and the answer adds `"unplaced"`: how many fit none.
- Both `auto-sort` and `reorganize/plan` answer `"why"`: with `"by": "regions"`, the AI's own error (or that its reply
  couldn't be used); otherwise `""`.
- `POST /api/topics/reorganize/plan` also takes `"count": n` (exactly n topics; ignored with `names`).
- `POST /api/topics/reorganize/plan` body `{"topics": [slug], "unsorted"?, "ids"?, "names"?: [section]}` →
  `{"by": "ai"|"regions", "why", "ids", "replace", "removed": [topic name], "unplaced": [{id, title}],
  "groups": [{"name", "ids", "count", "topic": slug|null, "papers": [{id, title}]}]}`. Nothing changes yet. The AI
  groups the papers in those topics (and, with `unsorted`, the papers in no topic) by content, ignoring how they're
  filed now; with `names` (one per item, or split on new lines and `;`) only those sections are used, exactly as
  written, and papers that fit none are `unplaced`. Without a usable AI answer and no `names`: the map's regions.
  Private papers are never sent. 400 with fewer than two papers.
- `POST /api/topics/reorganize` body `{"groups": [{"name", "ids"}], "ids", "replace": [slug]}` →
  `{"topics": [{name, slug, count, new}], "deleted": [name], "moved", "undo": token}`: takes `ids` out of the
  `replace` topics, files each group (a group named like an existing topic joins it), and trashes replaced topics
  left empty. Every topic file is copied to `.trash/topics-before-reorganize-<token>/` first.
- `POST /api/topics/reorganize/undo` body `{"token"}` → `{"ok", "topics"}`: every topic back as it was.
- `POST /api/links/ai-connect` body `{"ids"?, "folder"?, "topics"?, "unsorted"?, "groups"?: [[id]]}` → a job `{"id", "state":
  "waiting"|"running"|"done"|"stopped"|"error", "papers", "pairs", "checked", "left", "linked", "batches",
  "done_batches", "links": [{a, b, why, a_title, b_title}], "message"}`. Each paper's 4 most similar papers among
  the chosen ones (by what sets them apart: the library's average taken out) become candidate pairs, plus each
  paper's 3 closest within its own `groups` entry; the AI judges them in batches of 60 (at most 25 batches a run,
  `left` waits for the next) and the pairs it keeps become AI connections: `/api/graph` links of kind `"ai"`
  (with `"why"`), never your own links. Every pair asked about is remembered in `.index/ai-links.json`, so a run
  never asks twice and a connection you remove isn't put back. One job at a time.
- `GET /api/links/ai-connect/jobs/{job}`, `POST .../stop`, `POST .../undo` (→ the job with `"undone": n`).
- `POST /api/links/ai/remove` body `{"a", "b"}`: drop one AI connection (not suggested again).
  `POST /api/links/ai/keep` body `{"a", "b"}`: make it a link of your own.
- `GET /api/links/ai-connect/legacy` → `{"count"}`: links of yours that an older version's analysis made.
  `POST /api/links/ai-connect/legacy` body `{"undo"?}` → `{"converted"}`: turn those into AI connections (or back).
- `/api/graph` `similar` entries with `"tree": true` join every section's papers into one maximum spanning tree
  (by distinctive similarity); the map always shows them while similarity lines are on.

## ADDED: Weekly memory (src/research_brain/weeks.py, src/research_brain/weeks_api.py, static/weeks.js)

An option, off until `PUT /api/weeks/settings {"on": true}` (the switch in the Memory view). While off nothing is
logged and no request adds a week to a prompt. A week is `YYYY-Www` (ISO, Monday to Sunday, this computer's time).
Files: `<library>/state/weeks/settings.json`, `activity.jsonl` (one line per event: `{at, kind, id}`, never a note's
text) and one `<week>.json` per week you changed or that has ended (your entries, removed and rewritten lines, and,
two days after the week ends, its recorded lines as they were).

- `GET /api/weeks` → `{"on", "hosted_ok", "current": week, "hosted": bool, "agent": name, "week"?: <a week>}`
  (`week` only while on: the current one). `hosted`: the AI in use is not on this computer.
- `PUT /api/weeks/settings` body `{"on"?: bool, "hosted_ok"?: bool}` → the same as `GET /api/weeks`. `hosted_ok` is
  "Send, and don't ask again": weeks may go to a hosted AI without the page showing them first.
- `GET /api/weeks/{week}` → a week: `{"week", "label": "Week of 7 Dec", "span": "7 to 13 Dec 2026", "from", "to",
  "prev", "next", "current", "future", "frozen", "groups": [group name], "entries": [{id, text, at, locked}],
  "lines": [{id, kind, group, text, at, ref?, chat?, private?, edited?, was?, missing?}], "removed": [line]}`.
  `entries` are your own words. `lines` are gathered by code, with no AI, each time: `id` is `kind:id` and stays the
  same; `ref` is the note the line is about, `chat` the conversation's key; `private` marks a line that is never
  given to a hosted AI; `edited` with `was` is a line you rewrote. 404 for a name that is not a week; 409 while off
  (all routes below too).
- `POST /api/weeks/{week}/entries` body `{"text", "locked"?}` → `{"entry", "week"}` (2000 characters at most; 400).
  `PUT /api/weeks/{week}/entries/{id}` body `{"text"?, "locked"?, "was"?}` → `{"entry", "week"}`.
  `DELETE /api/weeks/{week}/entries/{id}` → the week. A locked entry goes to no AI.
- `PUT /api/weeks/{week}/lines` body `{"id", "text", "was"?}` → the week, with that recorded line in your words (`""` takes
  the rewrite back). `POST /api/weeks/{week}/lines/remove` body `{"id"}` → the week without the line (it stays out
  when gathered again). `POST /api/weeks/{week}/restore` body `{"id"?}` → the week with that line, or all, back.
- `GET /api/weeks/{week}/markdown` → `{"markdown"}`: the whole week for the clipboard (no file is written).
- `GET /api/weeks/preview?weeks=a,b` → `{"text", "used": [{week, label, lines}], "private": n, "hosted",
  "hosted_ok", "needs_ok", "agent"}`: `text` is exactly what a request carrying those weeks adds to the prompt for
  the AI in use; `private` counts the lines left out (shown only here, never sent).
- `DELETE /api/weeks/activity` → as `GET /api/weeks`: deletes what the log recorded; your entries stay.
- `POST /api/weeks/chat-add` body `{"question"}` → `{"added": {...}|null}`: what the chat does with "add to this
  week: ..." (below), without the chat.

In a chat request (`POST /api/chat`, `/api/chat/stream`, `/api/general/stream`):
- `"weeks": [week]` (8 at most) and `"weeks_ok": true` add a WORK LOG block for those weeks before the format hint:
  your entries first, then the recorded lines by group with `[[id]]` links, 6000 characters a week (the oldest
  recorded lines are dropped first, never yours). For a hosted AI the block is added only with `weeks_ok` (the page
  showed `preview` and you chose Send) or once `hosted_ok` is set; otherwise the answer has `"week": {"needs_ok":
  true}` and nothing of the week was sent. Without `weeks`, a question that asks for slides and names a week in
  words ("this week", "last 3 weeks", "status update") gets the block once `hosted_ok` is set (or the AI runs on
  this computer).
- Left out for a hosted AI, with no title, id or count: every line about a private note, question or highlight, a
  chat about one, a locked entry, novelty and Deep research lines, and any line or entry that quotes or names a
  private note. The block says at most one fixed sentence that some work is in private notes. It passes the same
  privacy check as the rest of the prompt.
- The answer's `"week"`: `{"used": [{week, label, lines}], "private": n}` (what went along, for the line under the
  answer) or `{"added": {week, id, label}}`. Both are kept with the conversation (`PUT /api/chats/{key}`), never sent.
- A question that starts "add to this week: ..." (or "last week") is stored as your entry and answered by the app
  with `"no_ai": true` and `"week": {"added": ...}`; no AI is called. With the option off it is an ordinary question.

## ADDED: Everything else, by area

The paths the sections above don't describe. Bodies are JSON unless it says otherwise.


### Videos (src/research_brain/manim_api.py, src/research_brain/agent_video.py)

| Method | Path | What |
| --- | --- | --- |
| GET | `/api/manim/status` | What is installed (Manim, LaTeX, ffmpeg), what an install is doing, and `sandbox`: how a render is kept in (`seatbelt`, `bubblewrap` or empty) and `sandbox_note`: why there is none |
| POST | `/api/manim/install` | Install Manim into its own folder in the background; 409 while Offline is on |
| POST | `/api/manim/install-latex` | Install TinyTeX for formulas, the same way |
| POST | `/api/manim/verify` | `{code}` → whether the script passes the filter, and why not |
| POST | `/api/manim/render` | `{code, quality, scene, force}` → the video, made on this computer |
| GET | `/api/manim/video/{vid}.mp4` | A rendered video |
| POST | `/api/manim/elevate` | `{code, vid, note}` → a better version of a script, from the AI |
| GET | `/api/video/studio/status` | Whether Agent Video Studio can run and is turned on; `sandbox_missing`: what of the sandbox is not installed; `sandbox_blocked`: why it does not start |
| PUT | `/api/video/studio/settings` | `{enabled, agent}` (`agent`: the `active_agent` the page showed) |
| POST | `/api/video/studio/render` | `{prompt, context, paper}` → the AI writes and renders a video (streamed) |
| POST | `/api/video/studio/cancel` | Stop it |

### Slides (src/research_brain/slides.py)

| Method | Path | What |
| --- | --- | --- |
| POST | `/api/slides/preview` | `{src, outline, template, figures, aspects, question}` → the slides as pictures of what the file will hold |
| POST | `/api/slides/export` | `{src, outline, template, figures, charts}` → the .pptx, as a one-time link; `link_note`: what the template links to that was left out of it, as a sentence (also with an added template and in the preview's `theme`) |
| POST | `/api/slides/open` | The same, opened in PowerPoint |
| POST | `/api/slides/pdf` | The deck as a PDF, or a handout of it (`handout`) |
| GET | `/api/slides/file/{token}` | The file behind a one-time link |
| POST | `/api/slides/revise` | `{src, outline, instruction}` → a changed outline, from the AI |
| POST | `/api/slides/convert` | `{text, messages, make}` → a figure or table already in the chat as a slide, without the AI; `{}` when it needs the AI |
| POST | `/api/slides/type` | `{text, current}` → fonts and sizes asked for in words, without the AI; `{}` when it is about something else |
| GET | `/api/slides/style` | The deck style: colours, fonts, footer, logo, templates |
| PUT | `/api/slides/style` | `{accent, accent2, head, body, footer, footer_was, default, type}`, any of them; `footer_was`: the footer the edit started from (409 `changed`) |
| GET | `/api/slides/style/logo` | The logo |
| POST | `/api/slides/style/logo` | multipart `file` |
| DELETE | `/api/slides/style/logo` | Remove it |
| PUT | `/api/slides/templates/default` | `{id}` |
| PUT | `/api/slides/templates/{tid}/name` | `{name}` |
| DELETE | `/api/slides/templates/{tid}` | Remove a template |
| GET | `/api/slides/asset/{key}` | A picture or font of a template, for the preview |
| GET | `/api/slides/paperfig/papers` | `?q=`: papers with a PDF whose figures can be used |
| GET | `/api/slides/paperfig/{nid}` | The figures found in a paper's PDF |
| GET | `/api/slides/paperfig/{nid}/image` | A page, or the part in `box`, as a PNG |

### Voice and Python in the page (src/research_brain/voice_api.py)

| Method | Path | What |
| --- | --- | --- |
| GET | `/api/voice` | The voices and dictation models: installed, installing, chosen |
| POST | `/api/voice/install` | Download the natural voice, or with `part=dictation` the dictation model |
| DELETE | `/api/voice` | Remove the natural voice |
| PUT | `/api/voice/settings` | `{voice}` |
| POST | `/api/voice/warm` | Load the voice, ready to speak |
| POST | `/api/voice/tts` | `{text, voice, speed}` → a sentence as WAV |
| POST | `/api/voice/say` | `{text}`: spoken by the computer's built-in voice |
| POST | `/api/voice/stop` | Stop speaking |
| POST | `/api/voice/stt` | A short WAV recording → `{text}`, transcribed on this computer |
| GET | `/api/pyrun` | Whether Python for the page (Pyodide) is installed |
| POST | `/api/pyrun/install` | Download it |
| DELETE | `/api/pyrun` | Remove it |
| GET | `/api/pyodide/files/{name}` | One of its files, readable from the sandbox |

### Chat (src/research_brain/server.py, src/research_brain/chats.py)

| Method | Path | What |
| --- | --- | --- |
| POST | `/api/chat/file` | multipart `file` (PDF or PowerPoint) for this chat only: nothing joins the library |
| DELETE | `/api/chat/file/{fid}` | Forget it |
| POST | `/api/chats/{key}/compact/draft` | `{history}` → a draft summary of the older part, to review |
| POST | `/api/chats/{key}/compact` | `{history, summary, covers, pinned}`: use the reviewed summary from now on |
| POST | `/api/chats/{key}/compact/keep` | `{history, index}`: send a summarised message word for word again |
| POST | `/api/chats/{key}/compact/locate` | `{history}` → where the divider goes, what is kept, whether it can be undone |
| POST | `/api/chats/{key}/compact/undo` | Undo the last one, until a message has used it |
| GET | `/api/compact-settings` | When a long conversation is offered for summarising |
| PUT | `/api/compact-settings` | `{level}` |
| GET | `/api/blocks/polish` | Whether figures the AI draws are improved by a second pass |
| PUT | `/api/blocks/polish` | `{auto}` |
| POST | `/api/blocks/polish` | `{lang, src, image, auto}` → the improved figure |
| GET | `/api/looks` | The looks figures can have, and the one in use |
| POST | `/api/looks/detect` | `{text}` → `{look, scope}` when a message only asks for a different look, else `{}` |

### Memory about you

| Method | Path | What |
| --- | --- | --- |
| GET | `/api/memory/about` | What the AI remembers about you, and whether it is on; `error` says so when its file was emptied or cut short |
| POST | `/api/memory/about` | `{text}`: add something |
| PUT | `/api/memory/about/{item_id}` | `{text}` |
| DELETE | `/api/memory/about/{item_id}` | Forget it |
| PUT | `/api/memory/about-on` | `{on}` |
| PUT | `/api/memory/about-local` | `{on}`: whether models on this computer may add to it |

### AI use, plans and programs (src/research_brain/agents_api.py, src/research_brain/programs_api.py)

| Method | Path | What |
| --- | --- | --- |
| GET | `/api/ai-usage` | How much the AI features may use |
| PUT | `/api/ai-usage` | `{level, light_model_small_jobs, answer_depth}` |
| GET | `/api/plan-usage` | How much of the AI plan is left |
| POST | `/api/plan-usage/refresh` | Ask again now |
| POST | `/api/plan-usage/continue` | `{provider, window, resets_at}`: go on although the plan is nearly used up |
| PUT | `/api/plan-usage/settings` | `{buffer, provider, plan, limits}` |
| GET | `/api/lookup-keys` | Which paper services have a key of yours (never the key) |
| PUT | `/api/lookup-keys` | `{service, key}` |
| GET | `/api/programs` | The programs research brain looks for, where each was found, and `problem`: why one that was found can't start (the sandbox's) |
| POST | `/api/programs/refresh` | Look again |
| PUT | `/api/programs/{name}` | `{path}`: use this one (empty: find it) |
| POST | `/api/programs/pick-file` | Choose a file in the system's dialog → its path |
| POST | `/api/pick-folder` | `{prompt}` → a folder chosen in the system's dialog |
| POST | `/api/locate` | `{items}` → where passages are in the PDFs |

### Papers and notes

| Method | Path | What |
| --- | --- | --- |
| GET | `/api/notes/{nid}/access` | Whether the paper is free to read online, and where |
| GET | `/api/notes/{nid}/ai-summary` | The saved AI summary |
| POST | `/api/notes/{nid}/ai-summary` | Make it |
| POST | `/api/notes/{nid}/ai-summary/stream` | Make it, streamed |
| DELETE | `/api/notes/{nid}/ai-summary` | Remove it |
| POST | `/api/notes/{nid}/citation-context` | `{authors, year, title, doi, max_hits}` → where the paper cites that reference |
| POST | `/api/notes/{nid}/focus` | `{question, topic, text, k}` → the passages that matter for it (local search, no AI) |
| POST | `/api/notes/{nid}/unmention` | `{target}`: remove the `[[links]]` to it from this note |
| POST | `/api/notes/{nid}/write` | Help with a draft, from the `sources` you tick; `dry: true` is the preview |
| GET | `/api/references/foundations` | `?region=`: papers outside the library that yours cite most |
| GET | `/api/references/lineage` | The references of a paper, and the papers that cite it |
| POST | `/api/import/bookmark` | One bookmark of a browser's export, as a paper |
| POST | `/api/papers/import-files` | Add PDFs of this computer; the originals stay |
| POST | `/api/papers/scan` | `{folder, recursive}` → which PDFs in it are already in the library |
| POST | `/api/papers/trash-copies` | `{paths, mode}`: copies identical to a library PDF go to the Trash |
| POST | `/api/papers-folder/plan` | `{folder}` → what moving the papers folder there would do |
| POST | `/api/papers-folder/reveal` | Show it in Finder or Explorer |
| GET | `/api/documents-folder` | Where papers, notes, questions and highlights are, as files |
| POST | `/api/documents-folder/reveal` | Show it |
| PUT | `/api/zotero/folder` | `{folder}`: the Zotero data folder to use |

### Questions, topics and searches

| Method | Path | What |
| --- | --- | --- |
| POST | `/api/questions/{qid}/agent-search` | Start an agent's search for published papers |
| PUT | `/api/questions/{qid}/reach` | `{reach}`: `private`, `library`, `scout` or `agent` |
| POST | `/api/questions/{qid}/scout` | Search published papers now (reach `scout`) |
| POST | `/api/questions/{qid}/directions` | Research directions from the kept evidence; `dry: true` is the preview |
| POST | `/api/topics/{slug}/directions` | The same from a topic |
| POST | `/api/novelty/runs/{rid}/resume` | Go on with an interrupted check |
| POST | `/api/finder/clear` | Empty the list of found papers |
| POST | `/api/finder/items/{iid}/added` | `{note_id}`: this one is in the library now |
| POST | `/api/links/ai-connect/jobs/{jid}/stop` | Stop a connection analysis |
| POST | `/api/links/ai-connect/jobs/{jid}/undo` | Remove the links it made |
| POST | `/api/regions/name` | `{region, name, was, reset}`; `was`: the name the edit started from (409 `changed`) |
| POST | `/api/regions/place-new` | Put new papers into the regions there are |
| POST | `/api/subsections/{sid}/remove` | `{name, ids}` |

### The app itself

| Method | Path | What |
| --- | --- | --- |
| GET | `/api/jobs` | What is running in the background |
| POST | `/api/quit` | `{}`: stop research brain |
| GET | `/api/update/state` | How far an update is |
| POST | `/api/update/cancel` | `{}`: stop one that is still downloading; 409 once the installer has started |
| POST | `/api/extension/reveal` | Show the browser extension's folder |
| GET | `/api/pages/settings` | Whether pages the AI makes may use the internet |
| PUT | `/api/pages/settings` | `{internet}` |
| GET | `/api/pagekit/katex.css` | KaTeX's stylesheet with its fonts inside, for those pages |
| POST | `/api/save-file` | `{name, mime, data, text}` → a one-time link to download it |
| GET | `/api/save-file/{token}` | The file |
| GET | `/api/save-file/{token}/status` | Whether its download has started |
| POST | `/api/figures/pdf` | `{svg, width_pt, height_pt, title}` → the figure as a vector PDF; 422 when it can't be drawn |
| POST | `/api/figures/eps` | The same as an EPS |
| GET | `/api/viewers` | Which papers are open in a viewer tab |
| POST | `/api/viewers/hello` | `{tab, paper, focused}`: a viewer is open |
| POST | `/api/viewers/bye` | `{tab}`: it closed |
| POST | `/api/viewers/goto` | `{paper, hash, n}` → `{reused, tab}`: show a passage in the tab that is open |
| POST | `/api/viewers/went` | `{tab, n}`: the tab followed |
| POST | `/api/viewers/select` | `{paper, show}`: select that paper in the app |
