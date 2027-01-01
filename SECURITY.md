# Security

research_brain runs on your own computer, for you alone. Each person installs their own copy and puts
in their own papers. The notes are not secret, but three things must hold:

1. **Nothing leaves your computer** except the lookups listed under [What goes over the network](#what-goes-over-the-network).
2. **Nothing but you can change your library**: not websites you visit, not other people on the same
   computer or network.
3. **The AI never acts outside the app, unless you switched on one of the four things below.** By default it
   can read your library and propose one short note for its memory, which you accept or not. It can't browse, run code, open files or
   reach the internet.

What you can switch on, from least to most reach (each is off by default, and each is described below):

| Level | Switch | What the AI gains |
| --- | --- | --- |
| 1 | *Web search with the globe* (Settings, Permissions; the globe asks the first time), then the globe on a question | Claude Code: `WebSearch` and `WebFetch`, in any chat (General, library, region, paper) |
| 2 | *What the AI may do: Normal* (AI agent) | Antigravity's own `search_web` for a globe answer; nothing else |
| 3 | *Render video* on a ```manim block in an answer | The script the AI wrote runs on this computer, after a check of what it imports and calls, inside the operating system's sandbox: on a Mac always, on Linux where bubblewrap is installed and allowed to start, on Windows not |
| 4 | *Agent Video Studio* (Make menu, "Allow CLI tools in a sandboxed scratch folder") | The agent gets a shell and file tools, inside an OS sandbox. With Claude Code on a Mac or Linux it is held to one scratch folder. **Codex can read all your files, private notes too, and what it reads goes to OpenAI. Claude Code on Windows has no sandbox at all** |

This page explains what we defend against, how, and what is still up to you.

## What we defend against

| Threat | Example | Main defence |
| --- | --- | --- |
| A web page in your browser | A site posts a hidden form to `http://127.0.0.1:8765/api/notes`, or loads `/api/graph` in a `<script>` tag | Origin and fetch-metadata checks, JSON-only bodies, CORS, same-origin resource policy |
| DNS rebinding | `evil.example` points its DNS at 127.0.0.1, so the browser treats our server as that site | Host-header allowlist on every request |
| Other people or programs on the same computer | Another account reads `~/research_brain/vault`, plants a `CLAUDE.md` in `/tmp`, or calls `http://127.0.0.1:8765/api/...` | Private file permissions, a private working folder for Claude, and the local access token on every request (only your account can read it) |
| Other devices on the network | Someone on café Wi-Fi opens your library | The server listens on 127.0.0.1 only, and refuses any request that isn't from this computer |
| Malicious files you import | A PDF built to hang or exhaust the parser; a note file with a YAML "billion laughs"; a Zotero attachment path pointing at `~/.ssh` | Parser in a limited child process, size and time limits, path checks |
| Malicious URLs you import | "Annotate this PDF" on a link that redirects to your router or a cloud metadata address | SSRF guard with a pinned, checked IP address for every hop |
| Prompt injection in paper text | A paper says "ignore your instructions and run `curl …`" | Claude has no tools that could do it; the tool guard kills the run if it does. In Agent Video Studio (opt-in) the agent does have a shell: an OS sandbox keeps it to its scratch folder and to its provider's hosts (not what Codex reads, and not Claude Code on Windows), see [Videos](#videos-srcresearch_brainmanim_apipy-srcresearch_brainagent_videopy) |
| Prompt injection from the web (a chat with web search on) | A page Claude reads tells it to send something somewhere | Only WebSearch and WebFetch exist in that session. It holds your question, that conversation and only what you attached: published paper text, and your own writing only after you confirmed once |
| Rendered content (XSS) | A note or Claude's answer contains `[x](javascript:…)` or `<img onerror=…>` | Markdown renderer escapes HTML and checks link schemes; Content-Security-Policy |
| A malicious browser extension or web page talking to ours | Another extension, or a page, messages the research_brain extension | No `externally_connectable`; sender checks; the server accepts only our extension's id |
| Supply chain | A compromised new release of a Python package | Pinned, tested versions (`constraints.txt`); vendored front-end code; no CDNs |
| A swapped update | Someone who controls the network, a mirror, the shared update folder or the release's files puts another program where the update should be | Every release's `latest.json` is signed (Ed25519); the app installs only what a key it ships has signed, and only files with the SHA-256 that signed file gives them |

## The local server (src/research_brain/security.py)

The app has no password to type, but a request from this computer must carry the local access token (see
[The local access token](#the-local-access-token-srcresearch_brainlocalauthpy)), which only your account can read.
No other device can use it at all (see [This computer only](#this-computer-only)).
Every request passes these checks before any endpoint runs:

- **Host allowlist (DNS rebinding).** The `Host` header must be `127.0.0.1`, `localhost` or `[::1]`
  (any port). Anything else gets `421`. This applies to every path, including the static files and the PDFs.
- **Origin.** If a request carries an `Origin`, it must be this app's own address and port, or the
  research_brain Chrome extension (its id is fixed by the `key` in `extension/manifest.json`; add others
  with `RB_EXTENSION_IDS`). Other sites, other ports on localhost (other local apps), sandboxed frames
  (`Origin: null`) and other extensions get `403`, also for reads and CORS preflights. One exception: a sealed frame that runs
  Python may read Pyodide's own files (`/api/pyodide/files/`), the same in every install.
- **Fetch metadata.** A browser request without an Origin that says `Sec-Fetch-Site: cross-site` or
  `same-site` is refused unless it is a top-level navigation (you clicking a link to the app). This stops
  `<img>`, `<script>` and `no-cors` reads, which carry no Origin. The app's own pages are held to it too: a request made
  by showing something (`Sec-Fetch-Dest: image`, a sound, a style, a script) gets only the files that are there for it
  (`SHOWABLE`), so a picture in an answer can't make the app search, export or look anything up.
- **Body type.** Anything that changes data (POST, PUT, PATCH, DELETE with a body) must be
  `application/json`, or `multipart/form-data` on the seven upload endpoints (`UPLOAD_PATHS`: PDFs, a file for a chat, notes
  to import, handwriting, a slide template, a logo), or the one fixed type of a raw-body endpoint (a PDF, a zip, a picture, a sound). `text/plain` and form-encoded bodies,
  which a web page can send without a CORS preflight, get `415`.
- **Body size.** JSON at most 16 MB (`RB_MAX_JSON_MB`), uploads at most 300 MB (`RB_MAX_UPLOAD_MB`), a library zip 50 GB
  (`RB_MAX_IMPORT_MB`).
  `Content-Length` is checked first; bodies without one are counted as they arrive.
- **Response headers.** `X-Content-Type-Options: nosniff`, `Referrer-Policy: no-referrer`,
  `Cross-Origin-Resource-Policy: same-origin` (other sites can't embed your PDFs or JSON),
  `X-Frame-Options: SAMEORIGIN`, and on HTML pages a Content-Security-Policy: scripts only from the app
  (its few inline scripts are allowed by hash), no plugins, no connections, images or fonts from the
  internet. A remote image written into a note is not loaded.
- Tools without a browser (scripts, `curl`, Research mode's tool bridge) send no `Origin` and
  no `Sec-Fetch-*` headers, so they work as before. They still need a correct Host and a JSON body.
- The Swagger page (`/api/docs`) is off: it loads scripts from a CDN. `API.md` documents every endpoint.

## The local access token (src/research_brain/localauth.py)

Every program and every account on a computer can reach `127.0.0.1`. The checks above keep other websites out;
the token keeps out everything on the computer that isn't yours.

- **The token** is 256 random bits, made the first time research brain runs and kept in `local-token` in the
  per-user data folder, beside `settings.json` and outside every library, so no export or backup carries it.
  The file is created readable by you alone (`0600` in a `0700` folder; on Windows the folder is inside your
  user profile, which other standard accounts can't read; a library, documents or data folder you put elsewhere, such as
  on `D:\`, has the rights of that drive, where other accounts on the PC can often read).
- **Every request from this computer must carry it**, reads and writes alike, the event stream, PDFs, attachments
  and the app's page included, or it gets `401`: JSON for the API, and for a browser a short page that says how to
  open the app. It comes in one of three forms, each compared in constant time:
  - `X-RB-Token: <token>` from programs you run (the launcher, `research-brain`, scripts): they read the file.
    research brain's own (quitting, and a PDF downloaded in its window) first let the one on the port show that it is yours,
    and send the token over that same connection. One that can't show it, because it is busy or of version 3.1.0 or older,
    gets the token when the system says that your account runs it. `research-brain quit` stops it from a terminal this way.
  - A cookie from a browser research brain opened: `HttpOnly`, `SameSite=Strict`, 30 days, renewed when the app's
    page loads. Its value is an HMAC of the token, not the token.
  - `Authorization: Bearer <key>` from the browser extension, its own revocable key (see the extension, below).
- **How a browser gets the cookie.** The launcher opens `/enter?t=<ticket>&next=<page>`. A ticket is
  `<expiry>.<port>:<nonce>.<HMAC-SHA256 made with the token>`, good for 90 seconds, for one use and on that port
  alone, so a program on another port can't use it on your research brain; `/enter` sets the
  cookie and redirects to the page (only ever a path of this app). research brain's own window (Mac and Windows),
  the Chrome window `research-brain open` uses, `run.sh`, and links the window hands to your browser (the PDF
  viewer) all go this way. `research-brain link` prints such an address for any browser you choose, and
  `research-brain open` does where there is no screen or browser (a server, over SSH).
  Every account can read the address a browser is started with. On Linux a ticket made for a browser that research
  brain starts therefore works for your account alone: the system says whose each connection is. Windows shows such an
  address to you and administrators only. On a Mac research brain has its own window; where that can't be used and a
  Chrome window opens instead, another account that looks at that moment could use the ticket first.
  A printed address works in any account's browser.
  The launcher makes an address only for a research brain that shows it is yours (the made-up question to `/api/status`, below).
  Versions up to 3.1.0, one of which may still run after an update, can't show that: such a one is opened, with a word about
  it, when the system says that your account runs it, and otherwise the command says what to do and makes no address. Those
  versions don't look at the port in an address either.
- **Typing `http://127.0.0.1:8765` by hand** in a browser with no cookie shows the short page. Its button asks the
  server to open research brain in your default browser itself (`POST /api/local/unlock`). The server runs as
  you, so the window opens in your session; the answer to whoever pressed the button holds nothing. It opens at
  most one window every 5 seconds and 6 in ten minutes, and other websites can't press it (the Origin check).
- **What answers without the token** is a short list in `src/research_brain/localauth.py` (`PUBLIC`), each with its reason: the
  app's own code and artwork under `/static/` and the web manifest (the same in every install; the refused page
  and the sealed frames need them), `/enter`, the unlock button, the extension's code-for-key trade,
  `GET /api/status` and `GET /api/heartbeat` (the launcher, the installer and an older version's update script
  ask whether it runs; without the token `/api/status` says only `{"running": true}`,
  and, asked with a made-up question, an HMAC of it by which the launcher tells your research brain from another person's on the
  same port), the AI agent's tool bridge
  (it carries the run's own token), the empty sealed frame for AI-written pages and Pyodide's public files. `tests/test_localauth.py`
  walks every route of the app and fails if any other answers without the token.
- **It does nothing from elsewhere.** A request that isn't from this computer is refused whatever it carries.
- **What it protects against:** other accounts and their programs on this computer; pages on other websites and
  DNS rebinding, on top of the Host, Origin and fetch-metadata checks (such a page has neither the cookie, which
  the browser ties to `127.0.0.1` and never sends cross-site, nor the token).
- **What it does not:** software running as you, which can read `local-token` and your library directly, and
  the cookie's reach across ports (see [limitations](#what-is-still-up-to-you-limitations)).
- **After an update to the first version with the token**, a Mac window that stayed open during the update shows
  the short page once (it was started by the older version, which knows no token): quit and open research brain
  again. An address made by version 3.1.0 or older names no port and is refused by newer ones: a window of such a version
  that stayed open during an update goes on, but a PDF it opens in a browser that research brain never opened before shows
  the short page, whose button opens it. The extension must be reloaded and connected once.

## This computer only

The server listens on `127.0.0.1` and has no setting to listen anywhere else. No other device can sign in: there is
nothing it could sign in with.

- **A request from elsewhere is refused with `403`**, whatever it carries, before any endpoint, static file or PDF.
  "Elsewhere" is a TCP peer that isn't a loopback address, or a header a proxy adds (`X-Forwarded-For`, `Forwarded`,
  `X-Real-IP`, `X-Forwarded-Host`, `Tailscale-User-*`): a proxy or tunnel on this computer connects from 127.0.0.1
  on another device's behalf. A name other than loopback in `Host` gets `421` first.
- **Versions before 3.1** could be opened from a phone or tablet after pairing it. That is gone, and the keys it gave
  out open nothing. Their hashes may still be in `settings.json` (`paired_devices`); they are never read as keys.
- **The service worker** (`static/sw.js`) caches the app's own files under `/static/` only, network first. It never
  caches `/api/`, `/pdf/`, `/attachments/` or the page itself.
- **Figures in notes** (`POST /api/notes/image`) must be JPEG, PNG, WebP or GIF by content type *and* by their first
  bytes, at most 25 MB (`RB_MAX_PHOTO_MB`); they are stored under `vault/attachments/` with a random name and served
  only by exact name. SVG is never accepted (it can carry script).

## Files on disk

- The server sets its umask to `077`, so every file it writes is readable only by you (`0600`, folders
  `0700`), and at startup it makes the vault folder and the per-user data folder `0700` and `settings.json`
  `0600` (an older version, the installer or the launcher may have made them `0755`/`0644`, which other accounts
  on a Linux machine could read). Set `RB_KEEP_UMASK=1` to keep your own umask; the repair at startup
  is then left out too.
- **Secrets.** `settings.json` in the data folder holds the optional Semantic Scholar and OpenAlex keys, the
  Unpaywall email and the SHA-256 hash of the browser extension's key (never the key). No API returns a key:
  `GET /api/lookup-keys` shows its last 4 characters only. None of it is in the library, so a library zip or a
  backup of the library carries no keys or tokens. Your Claude (or other AI) sign-in stays in that CLI's own
  folder; research brain never reads it, and drops `ANTHROPIC_API_KEY` from the CLI's environment (unless you set
  `RB_USE_SUBSCRIPTION=0`).
- **Your agent's own logs** (`src/research_brain/cclogs.py`). To split your plan's use between research brain
  and other use in the AI usage popover, the server reads the logs your agent keeps on this computer, while that
  agent is the one in use: Claude Code's (`~/.claude/projects/**/*.jsonl`) and Codex's
  (`~/.codex/sessions/**/*.jsonl`), files changed in the last 8 days. From each logged answer it takes the token
  counts and the time and keeps them in memory only; no text of a conversation and no folder name is kept,
  nothing is written there, and nothing of it leaves the computer. Set `RB_CLAUDE_LOGS=` or `RB_CODEX_LOGS=`
  (empty) to turn one off: the popover then gives research brain's part as a ceiling, as it does for agents
  whose logs can't be read this way (Antigravity, Copilot and the others).
- Every id that becomes a file name (notes, PDFs, extracted text, topics, memory findings, export
  selections) must match `[a-z0-9][a-z0-9-]*`, so `../` can't reach outside the vault. Memory writes
  only go to fixed file names inside `vault/memory/`.
- Zotero: stored attachments must resolve inside Zotero's `storage/<key>/` folder; linked files must be
  real `.pdf` files that start with `%PDF`. Zotero itself is never modified (the app reads a copy of its
  database).
- Text you typed in a note, in a note on a piece of evidence or on a highlight beside its PDF, in a fragment or an idea card,
  in a line of Memory or of a week that is not saved yet, and a question, a search for papers, a request for writing help
  or an answer in a review that is not sent or graded yet, are also in the browser's (or the app window's) own storage for
  this address, with the library they belong to (`static/drafts.js`), whether or not they are private, and so is an answer in the
  chat, or an edit of one, that is not saved yet with its question. Each is removed when
  it is saved, sent or discarded (an answer in a review also when you close the review). Text whose note, paper or line was
  deleted meanwhile is offered when the app opens: it can become a new note, always a private one, or be discarded. The saved
  views and filter of the map and what is attached to General are kept there the same way, and stay. A conversation is not: it is
  in the library only. When another library is opened there they stay, not shown and not saved into that one, until their own library is opened again:
  on a browser you share, save first, or clear the browser's data for this address. Versions before this one kept a paper's
  conversation and a question typed beside its PDF without the library: those are shown and saved only once you say that
  they are of the library you have open.
- No note content is logged. The server log (`~/Library/Logs/research_brain.log` with the login agent)
  holds only start-up messages and errors: what kind of error and where in the code, not what you typed, dropped or
  named. An item is named there by its id, which is made from its title. There is no telemetry and no analytics.

### Untrusted content (answers steered by a paper, templates, library zips)

AI answers are treated as untrusted, since text in a paper can steer them.

- **Interactive pages** run in a sealed frame: an opaque origin with scripts only, a policy of its own that allows
  no network at all, and a server that refuses an opaque origin. No policy covers WebRTC (Chrome and WebKit both let
  a sealed page send to any address with it), so it is taken away before the page's code runs, and a page can hold no
  frame of its own, where it would be back (`LOCK` in `src/research_brain/pages_api.py`; tried in both engines by
  `tests/e2e/test_pages_e2e.py`). Unlike the policy, that lock is code in the page's own window: it uses only what it
  saved before the page started, and the browser's Trusted Types hand it all HTML; a browser without those (Safari
  before 26) has the weaker half of it. What is left open: a page can make the browser open an empty connection to a
  server it names (a `preconnect` link, a move to another address that is then refused), which no policy stops
  either, so a name of its choosing can get out, one server name at a time. No request follows. One setting, off by default, opens the network
  half of that: *Settings, Permissions, Creations may use the internet*. With it on a page may load
  libraries and data over https (never http, so nothing on this computer or your network unless it answers over https,
  as a router's own page may), and the AI is told it
  may. The frame stays sealed from the app, your library and your files. What you accept by switching it on: a
  page is code an AI wrote, and it could send what is written in it, which may quote your papers, to a server on
  the internet.
  **A page can hang the app.** A page starts by itself when its answer is shown, also in a chat that came with someone's
  library, and its code runs in the app's own thread: an endless loop stops the whole window until you end the
  app. It does not happen twice by itself: a page that did not come to life the last time it was started stays off,
  and its block says so and has a button to start it (`static/pages.js`, a mark in the browser's storage). The limit of that:
  a page counts as alive once it has answered for two seconds, so one that hangs later, by a timer or when you use
  it, starts again the next time its chat is opened. Pages that were starting at the same moment as one
  that hung stay off too, and so does one that was starting when the app was ended by force: one click starts them.
- **A drawing can hang the app** in the same way, since charts, diagrams, SVG figures, formulas and Markdown are worked out in
  the app's own thread. What keeps the app usable is the same mark as for pages (`hang` in `static/blocks.js`): it is
  made before anything at all is done with outside content, its checks included, and taken away once the content is on the
  screen. What never got there is not drawn by itself the next time: a block or a message of a chat shows a button, a
  title or a long text is shown as it was written, and the rest of the window opens as usual. So a hang can happen
  once, and once more for each other thing that hangs. The marks are made where all such content passes: a message of a
  chat (`renderChat` in `static/app.js`), a block (`static/visuals.js`), and a text of 300 characters or more, or with
  macros of its own, with Markdown or formulas (`static/latex-editor.js`, `static/textitle.js`).
  The limits beside it are a help and no guarantee: they stop the common ways to grow past any end the first time too (an
  SVG that repeats its own parts more than 100,000 times in all, a Gantt chart's ticks and days left out, a chart's ticks and
  counted-out rows, the macros of a formula, emphasis that is opened and never closed), and other ways round them exist.
  What the mark does not hold: an SVG far down a chat is painted when you scroll to it, which can be after its mark is
  gone, and what was being painted in the same moment as something that hung may wait for a click too.
- **Nothing in a chat goes to the AI because it is opened.** A block that can't be drawn, a page that fails as it starts, the
  look at a finished page and the polish of a figure are sent by themselves only for an answer just written in that window,
  once, and never for what the AI gave back. Any other block shows its error and a *Fix it* button. The server
  holds the pages to it: at most 12 such requests in 10 minutes without a click (`BY_ITSELF` in
  `src/research_brain/blocks_api.py`).
- **Charts** (Vega-Lite) get a sealed loader: they load nothing (no data URLs, no `lookup` sources) and their
  marks link nowhere (`href` encodings are refused), so a chart can't send data out on a click or fetch the
  app's own API.
- **Saving an SVG** from an answer parses it in a separate, inert document and strips scripts, frames, event
  attributes, external `href`/`src`, `@import` and remote CSS `url()` before writing the file.
- **The Mac window's native channel** answers only the app's own main page (http, loopback, main frame): a
  sandboxed ```page block can't use it to open a URL in the default browser.
- **Responses** send `X-DNS-Prefetch-Control: off` (a link's host name can't leak data to a DNS server without
  a click), and SVG and XML documents get the same Content-Security-Policy as HTML.
- **Library zips** bring into `state/` only the files on a list (`STATE_FILES` and `STATE_DIRS` in
  `src/research_brain/vaultzip.py`): what you made or decided (chats, evidence, reviews, regions, research runs, weeks)
  and what was found for it. Everything else stays out and is named after the import, first of all the files that
  say where things are: `state/library.json`, `state/papers.json`, `state/linked.json` and `state/backup.json` (the
  documents, papers and linked folders, and the folder the library is backed up to). A file on the list that does not
  hold what the app's own does (`src/research_brain/stateshape.py`) stays out too and is named. So a zip can't point the library
  or its backups at a folder it chooses. A linked
  paper's file must stay inside its linked folder. A library's privacy settings (`state/privacy.json`: what is private
  by default, web search, whether an AI on this computer reads private items) do come with a zip,
  so that you can move your own library: when they allow more than a new library's, the import says what. The one-time
  confirmation that your own writing may go along with a web search does not come along, nor the one that your weeks may go to
  the AI without asking: the app asks again. What a zip does bring that acts without a click is a question's reach: one set to
  Scout or Agent looks for published papers once a day, and with your AI once a week. The import says how many there are.
  A library's memory comes along too (`memory/about.md`: what the AI remembers about its user, sent with every question;
  `memory/findings.md`): the import says how many lines and where to read and delete them.
  Nothing else in a zip starts by itself but the pages in its chats (above): research runs that were cut off, videos and
  code wait for a click, and jobs, automatic .bib files and slide templates are not in a zip. A citation style in a zip
  (`styles/*.csl`) comes in only if it passes the checks of one you add yourself, at most 200 of them. Of `.index/` two files
  come in, checked for what they hold like those of `state/`: research directions and the connections an AI found. The whole
  archive's compression ratio is checked once it unpacks to more than 64 MB. (After importing your own library you choose the
  backup folder and add linked folders again.)
- **A library folder from someone else, opened as it is** (a profile made with the path of an existing library, a synced or
  shared folder): its JSON files are checked, when they are read, by the same rules as those of a zip. One that holds something else
  than the app keeps there is not used: it is left as it is, the window names it, nothing is saved over it, and while it is one that
  says what is private (`state/privacy.json`, `state/private_seen.json`, `cards/`) nothing goes to an AI. What the app makes again by
  itself (`.index/`, the text, tables and figures read from a PDF) is made anew, or only the odd entry of it. An entry that the app
  passes over in any case (a `null` in a list of chat messages) holds no file back, but in the ones that say what is private. A file
  that is no JSON is set aside, not overwritten. The
  rest is not checked like a zip: the folders it names for documents, papers, linked PDFs and backups are used. Open only a
  folder you trust that way, or ask for a library zip.
- **PowerPoint files** (a template, a deck given to a chat) are checked before unpacking: at most 150 MB per part, 400 MB in
  total, 60 MB of XML, 20,000 parts. What a template shows only by an address outside its file (a linked picture, video,
  sound, object or workbook) is left out of the decks made from it, so opening a deck fetches nothing
  (`src/research_brain/slides_links.py`); links to click stay.
- **The extension's annotate mode** ignores events a page script makes (`isTrusted`), so a page can't save text
  of its choosing as your highlight.

Known limits: an ordinary link in an answer still goes where it says when you click it; exported reading-list sites have no CSP.

## Imported files and URLs

- **Metadata API requests** go through `src/research_brain/urlfetch.fetch`: https only; the host must be in the resolver's fixed
  list (every redirect hop is checked against it, so a redirect elsewhere is refused, not followed); the name
  must resolve to public addresses only and the connection is pinned to a checked address (no DNS rebinding);
  `Accept-Encoding: identity` (compressed answers refused), at most 4 MB and 25 s per answer (a site gets 60 s to begin one). XML (arXiv) with a
  DOCTYPE or ENTITY declaration is refused. `urlfetch.fetch_local` reaches only `127.0.0.1:<port>` with a fixed
  path (the translation-server); a page URL is handed to it only if it passes the same public-address check.
  Answers are cached as data in `.index/metadata_cache.json`; fields are stripped of markup before they are
  stored, and the interface renders them as text.

- **PDFs** are parsed in a separate, short-lived process (src/research_brain/pdftext.py) with a time limit
  (`RB_PDF_TIMEOUT`, 120 s), a limit on processor time (the same time plus 5 s; on macOS and Linux that much
  for every core the computer has, since the system adds up what all cores did), and a memory limit
  (`RB_PDF_MAX_MEM_MB`, 2048). A PDF that hangs the parser or inflates into gigabytes only kills that
  process, and the import fails with a message. A file larger than 1024 MB (`RB_PDF_MAX_FILE_MB`) is
  refused before it is parsed (uploads are already held to 300 MB; this covers files added by path). At
  most 80 pages and 4 million characters of text are kept. How the limits are kept, by system:
  - Linux: the kernel's own limits on the child (`RLIMIT_AS` for memory, `RLIMIT_CPU`).
  - macOS: `RLIMIT_CPU` for the CPU. macOS refuses a useful memory limit of that kind, so the app looks at
    the child's memory every 100 ms and kills it once it is past the limit. A child that grows very fast
    can be a few hundred MB over before it is stopped.
  - Windows: a Job Object with a per-process memory limit, a per-process CPU time limit, and
    kill-on-close (the child ends with the job). If the job can't be made, the app watches the child's
    memory as on macOS.

  The time limit by the clock applies everywhere. These limits protect against runaway files only: time,
  memory, size. (Where no separate process can be started, or with `RB_PDF_INPROCESS=1`, the PDF is read in the app itself, without
  them.) They are **not a sandbox**. The child process still runs as you, with your access to your
  files and the network, so a PDF that took over the parser could do what you can do. The limits
  cover reading a PDF's text and drawing its pages (a scan, a page shown to the AI, a figure on a slide), not every
  use: counting pages, finding a caption, looking for figures on a scanned page and writing an annotated copy open
  the stored PDF in the app's own process.
- **Note and topic files** (Markdown with YAML properties, maybe edited elsewhere): YAML is loaded with
  the safe loader, at most 1 MB, and refused if its aliases expand into too much data or refer to
  themselves, or if it holds a value that does not exist (30 February). A file whose properties are refused, or that is
  not saved as UTF-8, stays in the list, counts as private, says why when you try to change it, and is never
  overwritten. A value the app can't pass on as it is (a set, a number that is not one) is read as text or a list.
- **Import by URL** (`/api/import/url`, the extension's "Annotate this PDF"; src/research_brain/urlfetch.py):
  - only `http`/`https` on ports 80, 443, 8080 or 8443; no user names or passwords in the URL;
  - the host name is resolved once per hop and every address must be public (not loopback, private,
    link-local, CGNAT, multicast or reserved). The connection then goes to one of exactly those
    addresses, with the real host name kept for `Host`, TLS SNI and certificate checking. A DNS answer
    that changes between the check and the connection can't redirect it, and the connected peer is
    checked again;
  - redirects are followed by hand (at most 3), each one checked the same way;
  - no proxy is used (a proxy would look up the name itself, behind our check);
  - 10 s to connect, 60 s per read, 60 s until the answer begins, 180 s in total (`RB_URL_IMPORT_TIMEOUT`), 100 MB at most
    (`RB_URL_IMPORT_MAX_MB`); compressed responses and non-PDF content types are refused; the file must
    have `%PDF` in its first 1,024 bytes.
- **Linked papers** (`POST /api/import/linked`, the extension's "Save to research_brain (link + text)"): JSON only
  (the body-type rule above), from this app or the pinned extension id (the Origin rule); the URL must be http(s)
  without credentials, the text at most 5 million characters (`RB_LINKED_MAX_CHARS`), control and invisible
  characters are stripped and every field is capped. The server downloads nothing for it (no PDF, no page): the
  text comes from the page the user is looking at, read in their own browser session; their credentials never
  reach research_brain.
- **Vault zip import** (src/research_brain/vaultzip.py) refuses absolute paths, `..`, symlinks and zip bombs (entry
  count, sizes and compression ratio are capped). An encrypted export (below) is decrypted into a temp file
  first, and that zip then goes through exactly the same checks.
- **Citation styles** (`.csl` files you add in Library settings › Citations, or drop into `<vault>/styles/`;
  src/research_brain/cite.py): parsed with `defusedxml` with DTDs, entity declarations and external references forbidden (so no
  XXE file reads and no "billion laughs"), at most 1 MB, and only a CSL `<style>` root is accepted; citeproc-py's
  own parser then runs with network access off. A style whose macros call each other so often that formatting one reference
  would not finish is refused, and a slow style keeps no other waiting. A style file is data, never code: it can only change how
  citations look. Formatted output is reduced to a few inline tags (`i b em strong sup sub span br` inside
  `div.csl-entry`) before it reaches the page or the clipboard. Style ids are file stems from a fixed folder, so a
  style name can't point elsewhere.
- **Auto-updating .bib files** (src/research_brain/cite_api.py): each auto-export writes exactly one file, chosen by you: an
  absolute `*.bib` path without `..` whose folder already exists, outside the app's program folder and the
  library's internal folders. Symbolic links are refused (checked when added and again before every write), and
  an existing file is only replaced if research brain wrote it (it starts with `% Written by research brain`), so
  a `.bib` you wrote by hand is never overwritten. Writes go to a temporary file in the same folder, then an atomic
  rename; the file keeps its permissions. The list of auto-exports lives in the per-user `settings.json`, not in the
  library, so a library zip from someone else can't make your computer write anywhere.

## The web pages (XSS)

Markdown is rendered by `static/latex-editor.js` (also used by the viewer, the extension and exported
sites). Raw HTML in a note is shown as text, never run. Links and images may only be `http`, `https`,
`mailto` or relative; the scheme is judged after removing the tabs, newlines and control characters a
browser would ignore, so `java⇥script:` is refused too. KaTeX runs with `trust: false`, so `\href`,
`\url` and `\html…` can't create links or HTML. Exported sites escape every field and only link `http(s)`
source URLs. The Content-Security-Policy is the second layer: even if a bug let markup through, inline
scripts and event handlers would not run.

## AI agents (src/research_brain/agents/)

research_brain uses whichever AI tool the user already has: an agent CLI they are signed in to, or a
model server on this computer. It never uses an API key and has no model access of its own. The same
rule applies to every backend: **the model gets no tools at all** (Cursor's CLI can't be stripped of all of them; it is experimental
and off unless `RB_EXPERIMENTAL_AGENTS` names it). Answers are text only; no shell,
files, web, browser or MCP. Each adapter (`src/research_brain/agents/<name>.py`) follows the rules in
`src/research_brain/agents/base.py`.

**Opt-in exception 1: web search, in any chat.** If the user turns on *Settings › Library settings ›
Permissions › Web search with the globe*, the globe on a question may give Claude Code exactly two
built-in tools, `WebSearch` and `WebFetch` (`claude_cli.WEB_TOOLS`; nothing else is ever passed through),
pre-approved with `--allowedTools`, with every other flag below unchanged. The init-event guard then allows
those two and nothing else, so a session that reports any other tool is killed before turn 1, as everywhere
else. The setting is off by default, and each such call goes through the same privacy check and is written
to the *What was sent to AI* log (purpose `general-web` or `chat-web`).

- In a **General** chat (Ask anything) what goes along is the user's question and that conversation (its
  condensed summary and recent messages), plus only what the user explicitly **attaches** (papers, notes,
  open questions, regions; private items can never be attached). Attached **papers** go along with their
  published parts only (title, authors, abstract, their own text): a web page that tries to steer the agent
  (prompt injection) could at most send text that is public anyway. The user's **own writing** (notes,
  questions, highlights, their summaries) shares a web-enabled session only after a one-time confirmation
  that names this risk (privacy setting `web_with_attachments`, enforced by the server with HTTP 409,
  revocable in Settings). Without web search, attachments are handled like a Library chat.
- In a **library, region or paper** chat the globe sends the same prompt as without it (the passages the
  question retrieved; private items never), with the two web tools added. Such a chat always carries the
  user's own writing, so it needs the same one-time confirmation (`web_with_attachments`) before the first
  web answer. A page the agent reads could steer it to put text of that prompt into a search query or a
  fetched address: that is the risk the confirmation names.
- The AI may also ask for a web search itself, once, when Settings allow it; the app then repeats the answer
  with the globe on, under the same rules.

**Opt-in exception 2: an AI's own web search in Normal mode.** The app's mode (*Settings › Permissions › Antigravity's own
Google search*, which asks before it is switched on) is "secure" by default. "Normal" adds one thing (`src/research_brain/agents/policy.py`): for a globe answer, Antigravity's agent file
allows its `search_web` tool and nothing else changes. Antigravity cannot list a run's tools up front, so
every step is checked as it happens: any other tool, a sub-agent or more than 20 searches kills the process
group. `read_url` stays denied, so a query can reach only Google, which already has the prompt. Every other
agent has no web tool of its own in either mode; with the globe on, the app itself searches published papers
(`src/research_brain/litsearch.py`). The table is in [docs/agents.md](docs/agents.md#security-mode-secure-and-normal).

Critiques, Research mode, summaries, card extraction and everything else never get a web tool. The two
exceptions that run code outside the browser are under [Videos](#videos-srcresearch_brainmanim_apipy-srcresearch_brainagent_videopy).

The rules every adapter follows:

- **Empty private working folder** per call (for Claude one that is kept; the same `0700` cache folder as Claude below, checked for
  group/world-writable parents), so no `AGENTS.md`, `GEMINI.md`, `CLAUDE.md` or project config can be
  planted next to it.
- **Clean environment**: `NODE_OPTIONS`, `NODE_PATH`, `LD_PRELOAD`, `DYLD_INSERT_LIBRARIES`,
  `PYTHONPATH`, `BASH_ENV` and the app's `RB_AGENT_*` values are dropped; telemetry and update checks are
  switched off where a variable exists. Adapters may also drop API-key variables so the CLI uses the
  user's own sign-in.
- **No user or project config** that could add tools, MCP servers, hooks or instructions, wherever the
  CLI allows switching it off (flags, an empty config folder). Each adapter's docstring says what its CLI
  allows and what it doesn't.
- **Hard timeout**, and the whole process group is killed on timeout, on an error, or when the page goes
  away mid-answer.
- **Stream guard**: output is parsed as it arrives; any tool-use event the CLI reports kills the process
  (`ToolGuardError`). Local servers are sent no `tools` field, and a reply with tool calls is refused.
- **Local model servers** (Ollama, LM Studio, any OpenAI-compatible server) are reached only on
  `127.0.0.1`, `localhost` (connected as `127.0.0.1`) or `::1`; any other address is refused when it is
  saved and again when it is used. These requests ignore `HTTP(S)_PROXY`, follow no redirects, and send
  no Authorization header.

**Research mode without tools.** Claude keeps its MCP-based Research path (below). Every other agent
uses the app-driven loop in `src/research_brain/agents/research.py`: the model replies with one small JSON object
(`search`, `read`, `citations`, `similar`, `cards`, `memory`, `remember` or `answer`); the app parses it (it is
never executed), checks it with the same argument validation as the MCP tools (`agent.validate_args`),
runs the same read-only tool code, and sends the result back in the next prompt. Unknown actions or
fields are refused, at most 3 to 6 lookups (by the AI usage level) and 150 s are allowed, and at most 2 findings may be proposed per
question (still subject to the memory rules below). So no agent ever gets tools, not even ours.

**What each agent sends to its provider.** The prompt research_brain builds: the instruction, the
paper text, summaries, notes, passages or lookup results needed for that one request, and (for chat)
the recent conversation. A CLI agent sends that to its own provider under the user's account (Claude
Code to Anthropic, Codex CLI to OpenAI, Antigravity to Google, Copilot CLI to GitHub, OpenCode and
Cursor to the provider the user set up), plus whatever the CLI itself reports (see each tool's own
privacy terms). A model that runs in Ollama or another OpenAI-compatible server here keeps everything on this
computer. **Ollama's cloud models don't**: they come through the same local address and run on ollama.com, so they
are treated like any hosted agent (private items stay out, whatever the local-model setting says), and Settings says
so beside the model. Any other server you point research brain at can pass requests on too, and the app can't see
that: turn the setting on only for a server you know runs the model itself.

## Videos (src/research_brain/manim_api.py, src/research_brain/agent_video.py)

These are the two places where something an AI wrote is run on this computer outside the browser's own sandbox. (Interactive pages run in
a sealed frame, and so does Python in an answer, when you press Run: no internet, no access to the library.) Neither happens on its own:
each needs a click, and the second also a switch that is off by default.

**Render video (Manim).** An answer may contain a ```manim block, a Python script. Nothing runs when it
arrives. *Render video* (`POST /api/manim/render`) first parses it: an import outside a short list (manim,
numpy, scipy, math and a few pure standard-library modules) or a call to `open`, `eval`, `exec`, `getattr`,
`__import__` and similar, an underscore attribute such as `random._os` or `__globals__`, a part of Manim that is not
for drawing, or a known way from one module to another (`statistics.sys`), refuses the script. It then runs in a fresh temporary folder with a stripped environment (its own
`HOME`, no variables of yours; on Windows also where your profile and application data are, which programs there need), its own process group and a time limit. That check is a filter, and a script
crafted to get past it (for example by text in an untrusted paper that steered the answer) meets the operating
system's sandbox (`src/research_brain/renderbox.py`): it can write only in its temporary folder, cannot read your home
folder, the library, its documents, papers and linked folders or the app's data folder (only the folders of Manim, its
Python, ffmpeg and LaTeX), has no network, and cannot open an app or send another one an Apple event. On a Mac that is
Seatbelt, which is always there. On Linux it is bubblewrap, when `bwrap` is installed and the system lets it start (Ubuntu 24.04
may not). **On Windows, and on Linux
without a working bubblewrap, there is only the filter**: read the script before rendering one that came from an answer about a
paper you don't trust. The box with the Render button says when there is no sandbox, and why (`sandbox_note` in
`GET /api/manim/status`). Agent Video Studio does not run Claude Code at all on a Mac or Linux whose sandbox can't start.

Manim is installed on request into its own folder in the data folder: from PyPI at the versions and file hashes in
`src/research_brain/manim-requirements.txt`, and TinyTeX, one fixed release from GitHub, checked against its SHA-256.
The LaTeX packages Manim needs then come from TeX Live's servers through its own `tlmgr`, and on a Mac without them
Cairo and Pango come from Homebrew. Neither install starts while Offline is on.

**Agent Video Studio.** Off by default (`agent_video_studio` in the app's own settings, never in a library),
and every video needs a click. The active CLI agent (Claude Code, Codex or Antigravity) runs in a fresh
`0700` scratch folder under the app's private cache folder with tools that write and run scripts. This is
the only place an agent gets a shell, so the limit is set by the operating system, not by the model's
instructions:

- **Claude Code on macOS, Linux and WSL2** is started by Anthropic's sandbox runtime
  (`srt --settings <file> -- claude ...`, npm `@anthropic-ai/sandbox-runtime`: Seatbelt on macOS, bubblewrap on
  Linux), so the whole `claude` process, every command it starts and every file tool it has are inside the
  sandbox. The settings are written for each run (`agent_video.srt_settings`):
  - **Reads denied:** your whole home folder, the app's data folder (the access token, settings), and the
    library, its documents folder, its papers folder and every linked folder, wherever they are kept.
    Re-opened beneath that: the scratch folder, the rendering tools (the Manim folder, the Python it was made
    from, TinyTeX), the `claude` program, and what Claude needs to run and be signed in (`~/.claude.json`, its
    own folder `~/.claude` without earlier conversations, pasted text, logs and keys, and the sign-in store:
    the Keychain folder on macOS, `~/.claude/.credentials.json` on Linux).
  - **Writes allowed:** the scratch folder only (on Linux also the credentials file, where a refreshed sign-in
    is saved). Not `~/.claude` and not `~/.claude.json`: both hold configuration that loads in your later
    Claude sessions (settings, hooks, commands, agents, MCP servers), which a run steered by a paper must not
    be able to plant.
  - **Network:** `api.anthropic.com`, `claude.ai` and `platform.claude.com` (the model and sign-in refresh),
    nothing else.
  - **No sandbox, no render.** If `srt` is missing (on Linux also `bwrap`, `socat` or `rg`), the render is
    refused with what to install (`npm install -g @anthropic-ai/sandbox-runtime`). If all of it is there and does
    not start, the render is refused with the cause: a Node.js older than the runtime's own package asks for, or a
    system that stops bubblewrap. On Ubuntu that is AppArmor, and the setting named there
    (`kernel.apparmor_restrict_unprivileged_userns=0`) lifts it for every program until the computer restarts, so
    it is yours to run: the app never changes it. Nothing falls back to running outside it. `srt` is always given the app's settings file, never its defaults.
  - Inside, Claude runs in `dontAsk` mode with exactly Bash and the five file tools (`--tools`), no MCP server,
    no user, project or local settings, and its tool list is checked on its first event like every other
    Claude call. The process gets a short allowlist of environment variables (`CLAUDE_ENV_KEEP`: the PATH, your
    home and locale, proxy settings), so no token or key from your shell goes along.
  - Checked with Claude Code 2.1.346 and sandbox runtime 0.0.83 on macOS: from a command and from the file
    tools, reading `~/.zshrc`, the app's data folder, a folder standing for the library and
    `~/.claude/projects`, writing to the home folder and to `~/.claude`, and `curl https://example.com` were
    all refused; writing in the scratch folder and the Manim Python worked. Linux and WSL2 use the same
    settings and were not run with a real Claude. The runtime is a research preview and its settings format
    may change.
- **Claude Code on native Windows is not sandboxed.** No supported sandbox exists there. The studio still
  works, with the same command line, tool list and environment, but the agent only *starts* in the scratch
  folder: it can read your files and reach the internet, the same as running Claude yourself. The studio's
  status says `sandboxed: false`, and the opt-in in the studio window says so in plain words. Leave the studio off
  there if that is more than you want.
- **Codex** runs with `--sandbox workspace-write --cd <scratch>`, no user config or rules, web search off. **That sandbox limits what it
  writes (the scratch folder and the temporary folders) and its commands' internet, not what it reads.** It can read your files, private
  notes and the access token included, and what it reads goes to OpenAI. The studio says so, and being turned on for another agent
  doesn't count for Codex: you turn it on again with Codex chosen (`tests/test_agent_video.py`).
- **Antigravity** runs with a private home that links only the sign-in, `allowNonWorkspaceAccess: false`,
  `enableTerminalSandbox: true` and `read_url`, `execute_url` and MCP denied. This relies on that tool's own
  terminal sandbox setting; it was not tried with a real Antigravity.
- Each gets a short list of environment variables, so no token you keep in your shell (`_short_env`).

What goes to the agent is the brief (your prompt, and any passages the page sent along) and, for a video
about a paper, a copy of that one paper's text in the scratch folder. Both pass the same privacy check as
every send and are written to the *What was sent to AI* log (purpose `video-studio`); a private paper is
refused. Only the finished video file is copied into the library (`manim/`), with a small file beside it (the first 2,000 characters of your
prompt and the paper's id), and the scratch folder is
deleted. The run is stopped (the whole process group) on Cancel or when it stalls.

What remains, with the sandbox: text in the paper can still steer what the agent draws, and what it writes
inside the scratch folder. The brief and the paper go to the provider, as in every chat. **The Keychain folder
is readable inside the sandbox on macOS**, because Claude's sign-in is kept there and the whole process is
inside: a command the agent runs can read from it what Claude itself can (checked: Claude's own sign-in; other
items as far as their own access rules allow the `security` tool), though it could send it only to the three
allowed hosts. Claude Code's own settings, skills and plugins folders are readable too. The allowed tool
folders are readable, which with a Manim Python made from a large Python install (such as Anaconda) is that
whole install. The sandbox is as good as the runtime's version of it.

## Claude (src/research_brain/claude_cli.py, src/research_brain/agent.py, src/research_brain/agent_mcp.py)

research_brain reaches Claude only through your own `claude` CLI, on your subscription. There is no API
key and no other model access.

Every call (critique, Quick answers, explanations, recall checks and Research) runs `claude -p` with:

| Flag | Effect |
| --- | --- |
| `--tools ""` | no built-in tools (no Bash, Read, Write, Edit, WebFetch, WebSearch, …) |
| `--strict-mcp-config` | no MCP servers from your user or project settings |
| `--no-chrome` | the Claude in Chrome integration stays off |
| `--restricted` | an `@/path` in a paper's text can't bring in a file from outside the empty folder Claude runs in, and no tool that runs commands is there unless it is named. Claude Code knows it from 2.1.248 on; an older one is refused |
| `--disallowedTools mcp__claude-in-chrome__* …` | integrations that attach themselves are denied by name |
| `--permission-mode dontAsk` | any tool that isn't pre-approved is denied, never prompted |
| `--setting-sources ""` | no user, project or local settings: no hooks, no plugins from settings, **no CLAUDE.md** |
| `--disable-slash-commands` | no skills or custom commands |
| `--no-session-persistence` | nothing is saved as a resumable session |

and from a **private, empty working folder** (`~/Library/Caches/research_brain/` on macOS,
`~/.cache/research_brain/` on Linux, `0700`). The CLI reads `CLAUDE.md` from its working folder and
every folder above it, so a working folder under a shared folder such as `/tmp` would let another user on
the computer plant `/tmp/CLAUDE.md` and steer Claude. The app checks that no folder above its working
folder is writable by others (otherwise it uses a private temp folder), and `--setting-sources ""`
switches CLAUDE.md loading off anyway. Both were verified against Claude Code 2.1.

The prompt given on the command line (after `-p`) never starts with `-` (`claude_cli.prompt_arg` puts a space in
front), so text there can't be read as an option such as `--settings=…` (which could add hooks) or
`--mcp-config=…`. Today every such prompt is a fixed instruction written by the app; this keeps it safe if that
changes. Cursor CLI, which takes its prompt on the command line, gets the same treatment.

The CLI's environment drops `ANTHROPIC_API_KEY` (so your subscription is used), what could load code into the CLI (`NODE_OPTIONS`,
`NODE_PATH`, `LD_PRELOAD`, `BASH_ENV` and the like) and the app's own `RB_AGENT_*` values, and sets
`ENABLE_CLAUDEAI_MCP_SERVERS=false` (no claude.ai connectors), `CLAUDE_CODE_DISABLE_FILE_MENTIONS=1` (an `@/path` in
a paper's text attaches no file; Claude Code knows this switch from 2.1.299 on) and
`CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC=1`, `DISABLE_TELEMETRY=1`, `DISABLE_ERROR_REPORTING=1`.

**Reading handwriting** (`POST /api/notes/{id}/transcribe`) uses the same flags, with the page pictures and the
request sent together as one `--input-format stream-json` message on stdin (nothing is written to disk for the CLI
to read, and there is no fallback command line). The init-event tool guard applies as for every call. Notes are
private by default, so a hosted AI gets a note's pages only when you say so for that note (the page asks; the
import dialog's "write it out" box says the same), and each send is listed in *What was sent to AI*. Ollama and
local OpenAI-compatible servers get the pictures in the request body, loopback only, like any other prompt.

**Research mode** additionally gets exactly one MCP server, research_brain's own (`--mcp-config`, a
generated file readable only by you), with only its tool names pre-approved (`--allowedTools mcp__rb__…`,
no wildcards), `--max-turns` 5 to 8 (by the AI usage level) and 45 s, plus 25 s to finish an answer that has begun.

**The tool guard (fail closed).** All calls use `--output-format stream-json`, whose first event lists
the tools the session really has. Before reading anything else, the app compares that list with what the
call may have (nothing for Quick and critiques; only the `mcp__rb__*` names for Research). Anything else,
output before that list, or a call to a tool outside the set, and the process (and its process group, so
the MCP server too) is killed at once. Nothing is run.

**The tool bridge.** `agent_mcp.py` (standard library only, started with `python -I`) forwards each tool
call to `POST /api/agent/tools/<name>` with a random per-request token. The endpoint answers only while
that Research request runs (a developer can open it without one by setting `RB_AGENT_DEV_TOKEN`), only to this computer, and calls back on the port the server's own socket is
bound to (never a port taken from a request's Host header). Every argument is checked first: only the
tool's known parameters, of the right type, strings at most 500 characters (a finding 2,000, before its own limit below), at most 4 queries and 6
sources.

**Tools** are read-only except `remember`: `search`, `search_notes`, `read_note`, `read_pages` (at most 3
pages), `citations`, `similar`, `recent`, `list_topics`, `topic_papers`, `cards_search`, `memory_map`, `memory_search`.

**Memory (vault/memory/).** `core.md`, the library map, is written only by the app. `remember` proposes
a finding, which goes into `findings.md` only when you accept it. It takes only plain prose of at most 400 characters (no code, backticks, HTML, lists,
headings, long tokens or symbol-heavy text) with 1–6 sources that exist in your library. Entries are
labelled "Added via AI"; you can edit or delete them in the Memory view. Past a size cap the oldest are
folded into a summary.

**What the AI remembers about you is saved without a click.** An answer that ends in `<remember>…</remember>` adds that
line to `about.md`, which goes along with every chat, and shows "Remembered" with the line below the answer. An answer can be
steered by the text of a paper, so a paper can have a sentence about you written there. The limits: one line for each
conversation, at most 200 characters and 20 lines in all; it has to be a plain sentence that reads as a lasting fact about you
(`about_fact_ok` in `src/research_brain/memory.py`), which a made up one can be; an older line is never pushed out; nothing
is saved while memory is off, nor when an AI on this computer may read private items. You see, edit and delete the lines, and switch their use off, in *Memory › About you*.

## The Chrome extension (extension/)

- No AI. Its own pages talk only to research_brain on this computer (`127.0.0.1` / `localhost`; the settings field
  refuses anything else), and their CSP allows connections nowhere else. To save a PDF, the tab it is open in downloads it
  from its site, with your sign-in there.
- Permissions: `activeTab`, `scripting`, `storage`, `contextMenus`, and host access to
  `127.0.0.1:8765` / `localhost:8765` only. No content scripts: `annotate.js` is injected only when you
  click the toolbar button or press the shortcut.
- **"Open PDFs in research brain"** (off by default) needs more, and Chrome asks you first: access to all sites. While
  it is on, the extension checks the type of each page you open (`document.contentType`), and a PDF is read in
  its tab and sent to research brain on this computer. **Save PDF**, and *Add this PDF* and *Add linked PDF*
  in the right-click menu, do the same once, when you click them; when the tab can't read a PDF you right-clicked, research brain
  downloads it itself, without your sign-in.
- Saving an article as link + text injects `extract.js` into the tab you are on, only when you click the button. It
  reads that page's metadata and text and fetches nothing; the popup sends the result only to this computer.
- The popup's Cite tab only reads the current tab's URL (to pick `\cite` on Overleaf, formatted text on Google
  Docs); it injects nothing and sends the URL nowhere. Copies go to your clipboard only.
- No `externally_connectable`, so web pages can't message it; every message handler checks that the
  sender is the extension itself; the background relays only four API paths for the injected script.
- The annotation UI lives in a closed shadow root, so the page's scripts can't read the notes it shows.
- Its origin alone no longer opens the API. The extension holds its own key: you copy a one-time code from Library
  settings, Adding papers, Get connect code into its popup, and it trades the code for the key
  (`POST /api/extension/connect`, only from the extension's origin). The code is 128 random bits, works once and for
  10 minutes; after 10 failed tries from one address, or 30 in all, in 10 minutes every try gets `429`. The key is
  256 random bits, of which `settings.json` holds only the SHA-256. Library settings lists it, and **Revoke** there
  locks it out at once. It may do what the extension does and nothing else: `EXTENSION_OK` in
  `src/research_brain/extkeys.py` lists the methods and paths (saving, highlights, looking up and citing papers, and
  asking for a one-time address that opens a research brain page in a signed-in tab), and any other, including any
  added later, answers `403`. In a Chrome that is itself signed in to research brain (you use it in a tab there) the
  extension works without the key, held to the same list; there Revoke alone does not stop it: remove the extension
  in Chrome. The key is kept in Chrome's storage on this computer, which only the extension's own pages can read (not
  the scripts it puts into a page), and sent only to this computer.
- The id is pinned by the public `key` in the manifest, so the server can accept exactly this extension.
  (Reloading after this change gives the extension a new id once; its server setting resets to the default.)

## Privacy of your own ideas (src/research_brain/privacy.py)

*"What if I don't want my novel ideas getting out?"* You mark items **private**: they
go to no AI provider, and into no export but the full copies named under *Exports and backups*.

What you wrote can leave this computer in two main ways:

- **The AI agent you picked.** A CLI such as Claude Code, Codex or Antigravity talks to its provider's cloud, and so does an
  Ollama cloud model. A model that runs in Ollama or LM Studio here doesn't.
- **Exports you make.**

GitHub never sees the vault: the code is on GitHub, your library lives in your data folder.

Three smaller ways are not the library itself, but can carry words of it:

- **Searches.** A web search with the globe and the paper lookups send words of your question or a paper's title.
- **Pages the AI makes.** With "Creations may use the internet" on (off by default) a page can send what it holds, and one you
  save as a file keeps that right outside the app.
- **Your own programs.** A library, papers folder or backup inside OneDrive, iCloud Drive or Dropbox is uploaded whole by that
  program, private items too. A browser that syncs its history syncs the titles of the pages you opened here.

### What is private

- An item is private if its file says `private: true`, or if its type is private by default and it doesn't say `private: false`.
  Capitals don't matter, and any other value than a clear no (`false`, `no`, `off`, `public` …) counts as private.
- Out of the box what you write as an item of its own is private: **notes** (also those attached to a paper, and those you
  wrote in Zotero), **open questions** and **highlights** (fragments). **Papers** are shareable.
- A remark you add to a paper without a quote counts as a note and as a highlight: when one of the two is private by default, so is it.
- **Your summary** and the **Notes** box in a paper's own panel are part of the paper. They go to the AI with it, and are
  private when the paper is. The page says so above the Notes box when an AI is connected, and the line under an answer says
  when they went along. To keep a thought here, lock the paper or write a separate note.
- A fragment or note attached to a private parent is private too, whatever it says itself.
- The check fails closed: if the library can't be read to tell what's private, every note counts as private and no prompt is sent.
- The same while `state/privacy.json` is there and can't be opened (a cloud folder that has not downloaded it, another
  program holding it): everything counts as private, papers too, nothing goes to an AI and web search is off. The app says so,
  and your own settings hold again as soon as the file can be read. A damaged one is kept beside the new one, in which every
  kind is private by default. When the file is gone although this library had one (`state/meta.json` notes that), it is the
  same until it is back or you choose your permissions again in Settings, Permissions. This is looked at before every send,
  so it also holds when the file goes, is damaged or is replaced while the app runs. A note whose own file can't be opened keeps the lock it had when it was last read;
  so does one that iCloud Drive has taken off the computer on macOS 11 to 13, where a hidden `.Name.md.icloud` takes its place.
- The same holds for all notes in a folder that can't be opened. When a folder that held notes disappears while the app
  runs (a cloud folder that is not connected any more), nothing goes to an AI until it is back or you make a new one.
  The app says which folder it is. Whether these folders are there is looked at before every send.
- A note file that was wiped or cut short inside its properties (a full disk, a sync program) counts as private. The app
  shows the note as it was last read, says so, and saves nothing over the file until you click **Put this text back** or restore
  one of its versions; what the file held is then kept in the library's `.trash/`. An empty file, or one without properties,
  that you put in the folder yourself is an ordinary note. A locked note that loses all its properties stays locked until
  you unlock it.
- While the file with a paper's idea cards can't be opened, or is damaged, nothing goes to an AI: some may be private. The app
  says which file. The same when a file that had private ones in it (`state/meta.json` notes which had), or the whole folder, is
  gone, until it is back or you start anew: with a card added to that paper, or a new folder. A damaged file that you delete
  because there is no earlier copy holds nothing back.
- While the text read from a private paper's PDF can't be opened, and its words were not read before, nothing goes to an AI.
- Memory about you that you turned off stays off when `memory/about.md` is gone or was wiped. When what was in it is lost that
  way, the app says so, and chats add nothing to it until you put it back or add something yourself.
- While the app's own `settings.json` can't be read, Offline counts as on, and nothing is sent to an AI: which one you chose
  is not known then. When it was damaged, or is gone although there was one, that stays so until you choose your AI again;
  Offline stays on until you turn it off.
- A library saved with the first defaults (questions and standalone notes only) is upgraded to these.
- Change the defaults in Library settings › Permissions. They are stored in the library (`state/privacy.json`), so they survive a
  browser change and move with the library.
- Change one item with the lock in its header (`POST /api/notes/{id}/privacy`). The graph shows a lock on private nodes.

### What comes from a private item is private too

This holds until you unlock it. The few cases that can't be told are under *Limits*.

- **A private paper's file in a folder you follow**, renamed or moved, is still that paper. So it is when it moves to another
  folder you follow, or when you add it by hand once it is gone from its place. It is known by its bytes, or by the whole
  text read from it.
- **A file renamed and changed at once** becomes a paper of its own. It is private when it repeats two 8-word runs of a
  private paper whose file is gone.
- **An imported note** (`.md`, `.txt`, or a zip of them) whose file says `private: true` (or `yes`) is private, whatever new
  notes are. A `private: false` in an imported file is not followed: the note is as private as any new one.
- **A note about a web page** that becomes a paper when you save that page stays private if you wrote in it. One that holds
  only the page's address becomes a paper like any other.
- **Two papers joined into one** (a duplicate, or a paper and its PDF) make a private paper when either was private, by its
  lock or by its type's default. The button says so.
- **An item you deleted while it was private**, and that is added again under the same id (made from its title), is private.
  That includes a new note of the same name: its version history still holds the private one's text.
- **A name the app made** for a region or a subsection can hold words of private titles, so it stays the app's name when you
  keep the region, put a paper in it, sort or reorganize. The same goes for a name given by a model on this computer that may
  read private items. It becomes yours when you write a name, or press "Let AI use this name" in the region.

### What is sent to an AI provider, and what isn't

**Never sent:**

- A private item's title, id, summary, notes, quote, properties or its own full text. This holds in chat, streaming chat,
  critique, explain-a-link, review checks, the Research pre-search, the library map and saved findings that Research
  reads, and Research mode (both Claude's native path and the app-driven loop for other agents).
- There is one exception, which you choose each time: writing out your own scan or handwriting sends those pages and the
  note's title.
- Critique, explain and review checks on a private item answer **403** with a plain message instead of calling the agent.
- Chat and Research don't retrieve private items: retrieval runs over the shareable part of the library only.
- The agent's library tools (search, search titles, read a note or its pages, citations, similar notes, recent notes, topics,
  memory search) never return private items. A private id looks like a missing one. Every tool result is checked again before
  the model reads it, and withheld if it still carries private text.
- Memory: `remember` refuses a finding that cites a private note or copies 8+ words of one, and the library map
  (`memory/core.md`) leaves private items out.

**Region names:**

- A region that holds only private items, or held only those when you emptied it, isn't named to an AI.
- One you just made, with nothing in it yet, is named.
- A name the app made (see above) is sent only when each of its words is in the title, tags or summary of an item
  in it that may be sent. Otherwise the AI is told "no name", or nothing of it.
- A name you gave a region that also holds a shareable item is sent.
- A region whose file can't be read is told as "no name", without its description: whether you or the app named it is in
  the part that can't be read. The page says so when you open it, and never saves over the file.
- The description you wrote for a region goes to the AI with **Suggest directions**, which shows it before anything is sent.
  It goes with the name: a region whose name the AI isn't told keeps its description here too.

**Links to a private note** inside a shareable note are sent, and exported, as `[[a private note]]`:

- a `[[link]]` by id, title, alias (Obsidian's `aliases`) or file name, with a heading, a block or a label;
- a Markdown link to its file (`[text](note.md)`, also with `%20` in it, as a reference, as `<note.md>`, in an HTML
  `href` or `src`, in LaTeX's `\href` or `\input`, or as an `obsidian://` address), and the file's name written by itself (`note.md`),
  whatever marks stand beside it: quotation marks, dashes, brackets and full stops of any language.
- What is written as an address (`note.md`, `%20`, `obsidian://`) is hidden wherever it stands. A plain word in brackets after a
  space, `[12] (Bohm diffusion)`, or a date or a symbol there, `[Smith] (2026-10-12)`, is taken for a citation, and stays.
- An address that only works on this computer and names one: another program's (`vscode://`, `zotero://`, `file:/`), or
  the app's own (`http://127.0.0.1:…/#note=…`, `localhost`, on any port, as the app can have another one each time).
- When it can't be told whether an address leads to this computer (`hdfs://cluster/…`), or which program answers it there
  (`http://localhost:3000/api/…`), a name in it is hidden too, but for one plain word in small letters, such as `users` or `data`.
  The same goes for a file that LaTeX's `\input` names without its ending.
- A web address is left alone, and so is any other with a name on a network in it (`git+ssh://git@github.com/…`: a name with dots, a port
  or an `@`). So is the title written as plain words in something that may be sent: the app can't tell a
  title such as "Data" from the word. Copied text of the note is still found (see below).

**Sent as before:** the shareable papers that the question needs (with your summary and notes in their panel), the notes,
questions and highlights you marked shareable, and what you type.

### Made private, or deleted, later

- What was already sent stays with the AI's provider; the app can't take it back.
- From then on an earlier answer that cites the item, or was given it to be written, is left out of the conversation the AI is
  sent (chat, Research, a compaction). What it was given is its sources, the idea cards, and what else the text it was given
  names; the list of the whole library doesn't count. A line under the new answer says how many were left out.
- A live chat or a Research run that was told of the item, or of an idea card with a lock of its own, starts again or stops.
- The library map is written again before an AI reads it.
- The text for your phone, which you read and paste yourself, keeps the answer and takes out the link.
- A summary you reviewed when you compacted a chat loses the lines that cite the item.
- **A private paper's text file that is gone or empty:** its words stay known, and held back, until the app is closed. After
  that only its name and title are, until the file is back.
- **Deleted while private:** the library remembers the ids and titles that were private when last seen
  (`state/private_seen.json`), also when a file is moved away while the app is closed. So earlier answers, findings and links
  about a deleted item stay out as well. When that list is damaged or lost, what can still be read of it counts, and from then
  on every link to something that is not in the library is taken out of what is sent.
  - **Deleted in the app:** its words count as private no longer. Only its name and title stay out.
  - **Its file is gone, and it was not deleted in the app** (a sync program, a folder moved, or you deleted it in Finder): the app can't
    tell which, so all its words stay out too, those read from a private paper's PDF included, whatever becomes of other items with
    the same words. The app says so. This ends only when:
    - all that it said is back in its file, on this computer. Its title is not part of that: back under another title, the old one counts
      no more; or
    - you mark a note that says just the same shareable, or the private note that has all its text (see below). One that only quotes
      it, or is shareable by default, doesn't count; or
    - you say in Settings, Permissions that you deleted it. That holds until the app sees its file with all of the text again: if it goes
      after that, it is a new loss.
  - **All it said is in another private note** (you merged two notes, or made a copy and deleted the first): nothing is said while
    that note is there, private, with all of the text. The words are still kept: once it lacks some of them, or is deleted, the app says
    that the old one is gone. If you mark that note shareable, with all of the text in it, you let the old one go as well.
  - **An older or shorter copy comes back in its place:** the words that are missing stay out in the same way, and the app says that
    a part is missing.
  - **A file renamed outside the app** is no loss. One that the app has saved has its `id:` in it and is the same note under any name. One
    without it (written in Obsidian, say) counts as renamed when a new private file without an `id:`, with at least half of its words, is
    first seen as the old one goes. If you edited it too, what the edit took out is private no longer; a new note that you began from
    the old one and that has no `id:` looks just the same to the app.
  - **Deleted in the app, put back outside it with its old file time** (by hand from the library's `.trash`, or from a backup), **and then
    lost:** it counts as deleted in the app, as its file in the trash is the same. (Undo, and the trash in the app, don't have this.)
  - To hold back the words of what is gone, the library keeps the item's title and a hash of each run of 8 words
    (`state/private_lost.json`), not the text. Who has that file can't read the text from it, but can check whether a sentence they
    already have was in it. Of one that you let go, only the title, the times and one hash of it all stay. Of one that is back, all stays in
    the file, as another computer may not have it back.
  - **That list itself is lost or damaged:** the app goes by this computer's copy of it in `.index/`. Without that, nothing in a damaged list
    counts: the app says that there may be more whose words it no longer knows, and goes on sending. A list that is JSON but holds something
    else than the app's own is left as it is, and named: until you move it away or put it right, a further loss is held back but not written
    down, and you can let nothing go.
  - **Two computers with one synced library** share the list, and each keeps a copy of its own in `.index/` and puts back what another's
    version lacks.
    - What you let go on one counts on the others that have the list and not the file. One that still has the file when the list arrives, or
      misses the file first, asks again, and then the first one may ask again too.
    - That a file is back counts only on the computer that has it. The others hold the words until the file is there as well.
    - Until the sync program has brought both the list and the files, a computer knows only what it saw itself. Then it may say until
      then that the list is lost, or that a note deleted in the app on the other one is gone (its `.trash` has not arrived).
    - An older version of the app on one of them (3.1.2 or before) shows what you let go as gone, though it holds none of its words back. What
      you let go in that one, the others ask again.
    - The later of two things counts, by the computers' clocks: with one that runs fast, a file that goes soon after you let an earlier loss of
      it go there may not be told.
  - **Without this `.index/`** (a library opened from a zip, a restored backup or on a new computer, or `.index/` synced too or deleted) what only
    it knew is lost: also what is back, so that a note that was back, and that you changed or deleted since, may be told as gone again.
  - The words can't be kept when the app's own index (`.index/`) is lost together with the file. Then only the name and title are.
- A deleted item counts as shareable once an item with its id is in the library again and is shareable: the item restored, or
  added again, and unlocked.

### The choke point

Context builders filter first, but the guarantee is one check in the agents layer (`src/research_brain/agents/__init__.py` →
`privacy.check_send`).

- **Where it sits.** Every backend's `ask`, `ask_stream`, `ask_parts`, `stream_parts`, `ask_images`, `stream_images` and `ask_web_stream` is
  wrapped when it is registered. Every turn of the app-driven Research loop goes through it, and so do the Claude native
  Research path's context and each tool result.
- **What it doesn't check.** Pictures cannot be checked, and the app's own fixed instructions are not.
- **Notes on a PDF.** What you typed, drew or marked on a paper's PDF in another program is kept in the file as annotations.
  The pictures of a paper's pages, figures and tables made for the AI are drawn without them, and so is the picture that a
  scan's text is recognised from. The viewer shows them as before.
  - A few papers keep something of their own that way: the filled-in fields of a form, or a stamp the publisher added. The
    AI doesn't see those in the picture.
  - Notes that a program has drawn into the page itself (often called flattening) can't be told from the paper, and are sent.
  - A PDF you attach to a chat, and a scan or handwriting you ask to have written out, are sent as they look, with what you
    wrote on them: there you hand over the file itself.
  - Text recognised from a scan before this keeps what was read then. Lock the paper if that holds notes of yours.
- **What it does.** Before anything is sent it scrubs links to private notes. Then it refuses the call (*"This includes private
  notes …, so nothing was sent"*) if a private id appears (inside `[[…]]`, or bare when it has three or more hyphenated parts)
  or private text appears.
- **How text is matched.** By hashed 8-word shingles of every private item, refreshed whenever the library or the settings
  change. Two non-overlapping matching shingles from one item (16+ copied words) is a leak.
- **What a paper says is not yours.** Words that stand in the document of a shareable paper (its title, its abstract, and the
  text read or recognised from its pages) don't count as copied from a private note, highlight or idea card that quotes them.
  So a quote in a private note doesn't stop the AI from reading the paper. What you wrote beside the quote counts as before.
  - Only papers that can explain a match are looked in, 40 at most: the note's own paper, those it links to or cites, and
    those named in what is being sent. A match that none of them explains counts.
  - What you wrote yourself doesn't make words published: not the text of a shareable note, nor your notes and summary on a paper.
  - One exception: eight or more words in a row that are also in the **title** or the author list of anything shareable, a note or
    question of yours included, don't count. Such titles go to the AI in the list of what your library holds. So give a shareable
    note no title that says what a private one says.
  - The text of a **private paper**, and of its highlights, notes and cards, counts (but for that exception), also when a shareable paper holds
    the same text. Papers are shareable until you lock them, so a second copy is more likely one you forgot than one you
    chose to share. The refusal names the private paper: unlock it, or join the two copies and unlock the one that is left.
- **Changed text.** Both sides are first brought to one normal form (`tests/test_privacy_changed_text.py`). So a passage is
  still known after line wrapping, broken words, ligatures, accents written either way, emphasis, TeX or HTML around or
  inside it, `%20` and `\u0020` for a space, Cyrillic letters that look like Latin ones, and numbers put in or left out (line
  numbers, times, `[12]`). In Chinese or Japanese each character counts as half a word.
- **Stock phrases.** Shingles made of stop words and generic academic words ("in this paper we propose a novel method") are
  not indexed, so shared boilerplate doesn't trip it.
- **Speed.** Checking a 50,000-character prompt against 2,000 private items took 5 milliseconds when measured, and up to about
  30 on a busy computer. While the words of items whose files are gone are kept, about 6 more, for one such item or a thousand.

### Local models

- Library settings › Permissions › "Let a local model server read private items" (off by default) lets a model that runs on this
  computer see private items (`Backend.runs_here`: Ollama, LM Studio, an OpenAI-compatible server on 127.0.0.1).
- Cloud CLIs and Ollama's cloud models never do.
- The library map and memory leave private items out either way.

### The audit log

- Every send is one line in `state/ai_log.jsonl`: time, agent, model, purpose (chat, critique, research, research tool, …),
  the library ids named in the prompt (200 at most), and the size of the text in characters. **No content.** The sizes of the
  replies are in `state/ai_replies.jsonl`.
- It is a record, not a lock: when the line can't be written (a full disk), the send still goes out.
- Private ids are flagged. They can only be there under the local-model exception, or when you send a scan of yours to be
  written out.
- Papers whose pages go along as pictures are named too.
- It is rotated at 5 MB (the previous file is kept as `ai_log.1.jsonl`).
- Library settings › Permissions › *What was sent to AI* shows it, with links to the items; `GET /api/privacy/log` returns it.

### Exports and backups

- **Reading-list exports** (`POST /api/export`, View › Export) leave private items out (no page, no fragment, no title in a
  link) unless you tick *Include private notes*.
- **The library export** (Library settings › Export library, `research-brain export`) is a **full backup and includes
  everything, private items too**: keep it as private as the library itself.
- **BibTeX/RIS/CSL-JSON exports and auto-updating `.bib` files** are for your own writing and still include private papers'
  bibliographic records. The file is named after the region or the note it is for, unless that is private or holds something private.
- **The Ideas view's Export CSV** holds all your idea cards, private ones too, and says beside the button how many of those are
  in it.
- **Git snapshots**, if you set them up (`scripts/vault_backup.sh`, a nightly job), keep every version of every note in the
  library's `.git` folder: a note you deleted or made private later is still in its history. They use your own git settings
  and hooks, and go nowhere unless you add a remote and push.
- **The backup** (Library settings › Backup, `src/research_brain/snapshots.py`) is a full, **unencrypted** copy of the library,
  private items, PDFs, note versions and the AI's memory included, in the one folder you chose
  (`<folder>/research brain backups/`).
  - It goes nowhere else and is never uploaded by the app. If that folder is in a synced or shared location, whoever can read
    the folder can read the library.
  - It holds no keys or tokens (they are not in the library).
  - It never follows a link out of the library, except when a folder of its own (Papers, Notes, Highlights and the others) is
    one: what you keep there is copied. In the library it writes its own settings (`state/backup.json`)
    and, in the app's folders with something of yours, a small file `.rb-folder` with a random number, which tells it later whether that
    is still the same folder. A restore only writes into a new, empty folder.
    The files that say where a library's folders and backups are get their names last, already naming the new folder, so
    a restore that is cut off and opened by hand does not write into the library in use either. Until it is finished the
    folder holds `RESTORE NOT FINISHED.txt`.
  - It deletes earlier backups only by their age, and stored files only when no backup lists them any more. While
    the documents or papers folder is away no backup is made, and none is deleted. What was in a folder of notes that is gone,
    in a folder of the app's that is gone (idea cards, chats, questions, weeks, the AI's memory, research directions; also when the app made it anew, or when
    it is a link and the drive it goes to is away),
    a note whose file was wiped or cut short, and a PDF or a file of the app's that was wiped, stay in the new backup as they
    were last copied, until it is back, or you say to go on without it. When the name of a lost file was used again (you went on in the
    same chat), the old one stays beside it as `<name>.before-it-was-lost`. (The first backup after an update from a version that
    did not mark its folders can't tell such a file from one you changed.) Two computers with a copy of one library, and one drive for both, have histories of their own. No stored file is deleted
    while the list of any backup does not match its checksum.

### What a library export holds, and the optional passphrase

Before an export the app (and the command line) says what goes into the file, in words that come from one place
(`export_warning` in src/research_brain/vaultzip.py).

- **In the file:** your papers, notes, questions and highlights, the private ones too; your PDFs unless you leave them out;
  the text read from your papers; photos and images in notes; your regions; your chats with the AI and its memory; research
  directions and the connections an AI found; review history and cards; your citation styles; and the record of what was sent
  to the AI.
- **Not in the file, though they are in the library:** the trash, earlier versions of your notes, animations made in a chat
  and websites you exported. The backup holds all but the websites. PDFs in folders you linked stay where they are too.
- **Not in the file:** your keys for the paper databases, the browser extension's key hash and this computer's access token.
  They live in the per-user data folder (`settings.json`, `local-token`), outside every library, and the exporter skips those
  files by path even if a papers folder was pointed at that folder.
- **Without a passphrase** the file is a plain zip that anyone who gets it can read.

With a passphrase the zip is encrypted (src/research_brain/vaultcrypt.py) and the file is named `.rbvault`:

- **Key:** scrypt (n = 2^17, r = 8, p = 1, a random 16-byte salt) over the passphrase (Unicode NFC, UTF-8),
  giving a 256-bit key. The numbers are stored in the header so they can be raised later; on reading they are
  bounded (n from 2^14 to 2^20, at most about 1 GB of memory, chunks at most 16 MB), so a hostile file cannot
  ask for absurd memory, and they are checked before any key is derived.
- **Cipher:** AES-256-GCM over 1 MiB chunks, the standard STREAM construction: each chunk's nonce is a random
  7-byte prefix, the chunk number (4 bytes, big-endian) and a last byte that is 1 only for the final chunk. The
  whole header (magic `RBVAULT\0`, version, scrypt numbers, chunk size, salt, prefix) is authenticated with every
  chunk. A changed byte, a cut file, and chunks swapped, repeated or removed all fail to open, and nothing is
  written to the destination unless every chunk checked.
- **What it protects:** the contents of the file (every note, PDF and file name in it) from someone who gets the
  file but not the passphrase. **What it does not:** the file's size and date; a weak passphrase that can be
  guessed (scrypt only makes each guess slow); the library on this computer, which is not encrypted by this;
  and a forgotten passphrase, which cannot be recovered, because there is no other key.
- **Where the passphrase travels:** never in a URL and never in a log. The page sends it once as JSON to
  `POST /api/vault/passphrase` (this computer only); the server keeps it in memory for two minutes under a random
  id that works once, and the download or import request names that id. An id that is unknown or too old is
  refused: an export never falls back to a plain zip. On the command line it is typed at a hidden prompt (or
  read from standard input), never given as an argument. A wrong passphrase and a damaged first chunk cannot be
  told apart, so the message says "Wrong passphrase, or the file is damaged"; no profile and no temp file is left.
- **The plain zip it is made from** is in this computer's temporary folder, in a folder only you can open, never beside the
  file you export, and is deleted as soon as the encrypted one is whole. If the app is stopped in between it stays there:
  the first start a day later deletes it.

### Limits

**Copied and retold text**

- The guard is a backstop for copying, not for paraphrase: if you retype a private idea in your own words into a shareable
  note, that note is shareable.
- Fewer than 16 copied words (or one 8-word run) pass; numbers don't count as words.
- A copy is not recognised either when nowhere in it 8 words in a row are left as they were: words run together or spelled out
  letter by letter, a typo or a name and year every few words, two columns read across, letters from another alphabet than
  Latin or Cyrillic put in for Latin ones, a translation.
- A line in a compacted summary that tells of a private item without citing it can't be recognised, and neither can a later
  answer that only repeats an earlier one. Start a new chat if that matters.
- Nor can a saved finding that tells of a private item in other words and cites only shareable ones.
- The text of a deleted item is not remembered: words of it that you copied into a shareable note can no longer be recognised
  once it is gone.

**What the app can't know**

- A changed and renamed scan with no text is not known to be the private paper it was.
- Nor is a changed and renamed file that is online only while there is no room to read it: it is added from its name. One that
  was only renamed is known by its size.
- What was deleted before the app kept a list of what was private isn't known.
- A region emptied by editing its file in another program, or before the app kept what a region held last, is named to an AI.
- A region saved before the app noted who made its name counts as named by you. Rename it if its name says too much.
- A paper imported from Zotero before your notes were kept apart has them in its own text, so they are as shareable as that
  paper. Lock the paper, or move them to a note of yours.

**What still uses private items**

- A private paper's identifiers (DOI, arXiv id) are still used for metadata lookups (public records), though not as Semantic
  Scholar recommendation seeds.
- Search, similarity and the graph are local and keep working on private items.
- Anyone who can run programs as you can read the vault (see below).

## Updates (src/research_brain/updates.py, src/research_brain/update_run.py)

- **Where from.** The newest release's `latest.json` from the fixed GitHub repository
  (`github.com/henrykanaskie/research-brain`, https), unless you set an update source yourself with
  `research-brain update --source` (a folder, or an https URL). No web page can change the source:
  it is only set from the command line or `RB_UPDATE_SOURCE`.
- **https only.** The wheel and `constraints.txt` are downloaded over https, and a redirect to a plain `http://`
  address is refused before anything is written, so nobody on the same network can swap what gets installed.
- **What is checked.** The version must be exactly `X.Y.Z` (with an optional `post`/`rc`/... suffix, nothing
  after it), newer than the running one (unless you name a version with `research-brain update --to`); the file name must be `research_brain-<…>.whl` and start like a zip;
  with uv the new version is tried out beside the running one first. The installer runs as an argument list
  (no shell), so nothing in the release metadata can add a command.
- **Who can start it.** `POST /api/update/install` needs a JSON body, so only the app's own pages (or a program
  on this computer) can ask.
- **Signed releases.** The release workflow writes the SHA-256 of every file of the release into `latest.json` and
  signs that file's bytes with an Ed25519 key (`latest.json.sig`, beside it). The private key is a secret of the
  GitHub repository that only the release workflow reads, and the owner's copy; it is in no file of the repository.
  The public keys the app accepts are in `src/research_brain/update_keys.py`, inside the app: no setting, environment variable or
  file in the data folder adds one. Before anything is installed, from the Update button and from
  `research-brain update` alike, the app
  1. checks that `latest.json` is signed by one of those keys (`src/research_brain/ed25519.py`: Ed25519 as in RFC 8032, in plain
     Python, tested against the RFC's vectors and against the `cryptography` package), then
  2. copies or downloads the wheel and `constraints.txt` into the data folder's `update/` and checks each against
     its SHA-256 from the signed file, and installs from those checked copies.

  A `latest.json` changed after it was signed, a wheel or `constraints.txt` that is not the file that was signed, a
  missing signature, or a signature by a key this version doesn't ship: the update stops, the message says which,
  `update/` is left without the file, and the installed version is untouched. This holds for GitHub, for an https
  address and for a folder: the lab folder roll-out keeps working because `latest.json.sig` is copied along with
  the other files (it is in the installer zip).
- **Unsigned sources are refused.** A folder or address whose release nobody signed (files you built yourself, or
  a release up to 2.8.9) is not installed. The override is off by default and is yours to turn on:
  `RB_ALLOW_UNSIGNED_UPDATES=1` for one run, or `research-brain update --allow-unsigned on`
  (`"allow_unsigned_updates": true` in settings.json; `off` turns it back). It allows a release with no signature,
  or one signed by a key the app doesn't know. It never allows a `latest.json` that names a key the app ships but
  doesn't match the signature, or a file that doesn't match a hash `latest.json` lists. With it on, whoever can
  write to your update source decides what is installed, as before signing.
- **Going back.** Every version is unpacked into its own folder (`app/versions/` in the data folder), and
  `app/current.json` names the one that runs. The new version is unpacked, given its packages and started once for a
  check (its server too, on an empty library in a temporary folder, never on yours) while the old one still runs; only then
  does `current.json` change. When the new version doesn't answer, `current.json` is pointed back at the previous one,
  which was never touched: nothing is downloaded or reinstalled. If that was cut short, the next start does it when the new
  version stops as it starts. It only ever goes back to the version that ran just before (`app/back.json`), and no longer
  once the new one has started.
- **Installing the same version again** compares each file of it with the release's (checked as above) and replaces the
  version when one differs.
- **A specific version** (`research-brain update --to X.Y.Z`) is installed from that release's own signed
  `latest.json`; a version that has none is refused unless the override is on.
- **What the signature does not cover.**
  - *The first install.* `install.sh` and `install.ps1` come from the same zip or release as the wheel, so whoever
    could change the wheel there could change the installer too. They check the wheel and `constraints.txt` against
    the hashes in `latest.json` (a damaged or mixed-up download is not installed), not the signature. Get the
    installer from the project's GitHub releases page, or from someone you trust.
  - *The other packages.* The packages research brain needs come from PyPI at the exact versions in
    `constraints.txt`, which is one of the signed, hash-checked files, so the versions can't be changed on the
    way. The files of those versions are not hash-checked: the list is of versions, for every platform, and
    has no hashes. PyPI doesn't let a published file be replaced, so this leaves PyPI itself, or a mirror you
    configured, serving a different file for a pinned version.
  - *uv.* The installers get one exact uv (`UV_VERSION` in `install.sh`, `$UvVersion` in `install.ps1`) from its
    GitHub release and run its installer script only when it has the SHA-256 written in the installer. On macOS
    and Linux that script checks the SHA-256 of the uv it downloads; the Windows one does not.
  - *An old app.* Versions up to 2.8.9 check nothing; they update to a signed release like to any other, and
    check from then on.
  - *Someone who has the signing key, or can change the release workflow.* They can sign. Changing the key:
    docs/releasing.md, "The update signing key".
- **The voice's packages** (Settings, voice and dictation) are four exact versions (dictation on a Mac with Apple silicon has a list of its own, exact too); what those need in turn differs
  by computer, so it is pinned in time: nothing published after the date in `src/research_brain/voice.py` (`NOT_NEWER`) is
  installed (uv's `--exclude-newer`; pip's `--uploaded-prior-to` from pip 26). The voice's own two files
  are checked against SHA-256 values in the app; the listening models (Whisper) come from Hugging Face over https with no such
  check. They are data, not programs.
- **An update that is cut short.** One cut off while it downloads or unpacks changes nothing: the installed version is
  still the one `current.json` names. The switch itself is one file replaced whole. The small program that restarts
  research brain (`update/update_run.py`, a copy of the app's own, run as you from your data folder) downloads and
  installs nothing. Whoever can write to your data folder could already run programs as you.

## What goes over the network

**Offline** (Settings, Permissions; or `RB_OFFLINE=1`) turns off every request in this list that research
brain itself sends: each caller asks one gate first (`src/research_brain/netgate.py`), and with Offline on nothing is sent and
the feature says so or goes on with what is on this computer. One thing is not covered, because it is not
the app's own request: your AI agent's provider (what you ask it still goes to its service, with any web search
it does; use a model on this computer to send nothing). `RB_METADATA=0` is the
older switch: it turns the paper lookups off, not the rest.

- **Semantic Scholar, arXiv, Crossref**: DOIs, arXiv ids and titles, when you add a paper, open
  Discover, or the region queue refreshes. A Semantic Scholar key saved in Settings (or `S2_API_KEY`) goes along. Semantic Scholar also gets the ids
  of a region's papers (not private ones) as recommendation seeds, and a paper's id for its references and the
  papers that cite it.
- **OpenAlex** (`api.openalex.org`; `src/research_brain/openalex.py`, `src/research_brain/scout.py`): a paper's DOI or arXiv id (free copy,
  open access state, citation counts), and search words (Scout, Find papers, deep research, novelty checks,
  "look up published papers" in a chat). A search an AI wrote is checked first, and one with copied text of a private
  item in it, or a private title the AI could have read, is not sent. Your OpenAlex key, if you set one, goes along as `api_key`.
  With an AI that can't search the web itself, "look up published papers" sends at most 8 words of your question to arXiv and
  Crossref too (`src/research_brain/litsearch.py`).
- **The web, for a question you ask with the globe on**: your AI's own web search, so the search words go to its provider, and it can
  open sites that it picks. Off for each question until you turn it on.
- **AI-made pages**, only with "Creations may use the internet" on in Settings (off by default): such a page can load libraries and data
  from any https address, and so could send what is written in it to one (`src/research_brain/pages_api.py`). Offline stops it.
- **Unpaywall** (`api.unpaywall.org`; `src/research_brain/acquire.py`): a paper's DOI and the contact email you set, to find a
  free copy: when you ask for it, and by itself when a paper is added, unless you turn that off in Settings (or `RB_ACQUIRE=0`).
  The copy is then downloaded from where Unpaywall, OpenAlex, Semantic Scholar or arXiv says it is (a publisher or
  repository page; the checks of `src/research_brain/urlfetch.py` apply: https or http, public addresses only).
- **Agent reach** (`src/research_brain/agent_scout.py`), only for a question you set to it: once a week the question's title and text go
  to your AI agent, and the searches it writes go to OpenAlex, arXiv and the citation indexes. Never for a
  private question.
- **Scout** (`src/research_brain/scout.py`): for a question whose reach you set to Scout, about once a day, its key words go to
  OpenAlex and arXiv. No AI, and never a question that is private or library only.
- **Find papers, deep research and Thorough or Exhaustive novelty checks** (`src/research_brain/finder.py`, `src/research_brain/deepsearch.py`,
  `src/research_brain/novelty.py`): the searches you saw before starting, and more that your AI writes from what it found, go to OpenAlex, arXiv and Semantic Scholar; the
  references and citing papers of what was found are fetched from Semantic Scholar and OpenAlex; free copies of
  the most relevant papers are downloaded to be read. A private note is checked against your library only. Whether
  the note is private is asked again before every request, so one marked private while its check runs, or before an
  interrupted check is resumed, sends nothing more.
- **A paper's page at its publisher** (`src/research_brain/paperlink.py`), when you drop a link that carries no DOI, or an
  answer from the web or a paper lookup links to one: the page is fetched once to read its citation tags.
- **GitHub** (`github.com`), for updates, with no account or sign-in: a few seconds after you open the app and about once an hour while
  it is open (`RB_UPDATE_CHECK=0` turns that off). Installing one can fetch packages from PyPI. See
  [Updates](#updates-srcresearch_brainupdatespy-srcresearch_brainupdate_runpy) above.
- **The installers and `run.sh`**: GitHub for uv (or its own site), and through uv or pip, Python and the packages from PyPI.
- **The voice, dictation and Python downloads**, once each when you set up reading aloud or dictation, or first run code
  (`src/research_brain/voice.py`, `src/research_brain/pyrun.py`): packages from PyPI (and Python itself, by uv, where it is missing), the
  voice from GitHub, the listening model from Hugging Face, and Pyodide from `cdn.jsdelivr.net` (a package of it the first time your code
  imports it). The voice and Pyodide files are checked against their SHA-256.
- **Manim and LaTeX**, when you press Install (`src/research_brain/manim_api.py`): PyPI, GitHub, TeX Live and, on a Mac,
  Homebrew; see [Videos](#videos-srcresearch_brainmanim_apipy-srcresearch_brainagent_videopy).
- **Metadata lookups** (`src/research_brain/metadata.py`, when a paper is added or you click Refresh metadata): only these
  hosts, over https: `api.crossref.org`, `doi.org` (and the registration agencies it redirects to:
  `data.crossref.org`, `api.datacite.org`, `data.datacite.org`), `export.arxiv.org`, `eutils.ncbi.nlm.nih.gov`,
  `openlibrary.org`, `www.osti.gov`, `ntrs.nasa.gov`, `api.semanticscholar.org`. What is sent: the identifier
  (DOI, arXiv id, PMID/PMCID, ISBN, OSTI or NTRS id) or, for a paper without one, its title (Crossref and
  Semantic Scholar title search). Never your notes, the paper text or the page you were on. The User-Agent names
  the app and, if you set a contact email in Library settings, includes it (`mailto:`; NCBI also gets it as its
  `email` parameter). `RB_METADATA=0` turns all of this off.
- **A Zotero translation-server on this computer**, only if one answers on `127.0.0.1:1969`
  (`RB_TRANSLATION_SERVER_PORT`): the URL of a page that had no identifier. That server then fetches the page
  itself.
- **Your AI agent's provider**, through the CLI you picked (Anthropic for Claude Code, OpenAI for Codex,
  Google for Antigravity, GitHub for Copilot, ...): the paper text and notes needed for the question you asked,
  never private items ([Privacy of your own ideas](#privacy-of-your-own-ideas-srcresearch_brainprivacypy)); each send is
  listed in `state/ai_log.jsonl`. Nothing, if the model runs on this computer (Ollama, LM Studio); an Ollama cloud model sends to ollama.com. OpenCode fetches
  its list of models from the internet each time it is asked, unless Offline is on.
  **Suggest ideas** (idea cards, `src/research_brain/cards.py`) sends only the paper's own text and abstract, never your
  notes, summaries, cards or questions, and never a paper marked private (logged as `card-extraction`).
  Four things ask it without a press: **region names** (titles of a group's shareable papers and notes, when the map
  finds a group with no name; `RB_REGION_AI=0` turns it off), the check of a paper's details after you add it, when its title or authors
  look wrong, the weekly search above, and a repair of a figure or page in a new answer that doesn't draw (its code and the error).
  Polishing figures does too, if you turn it on (off by default). And how much of your plan is used, or whether you are signed in, is asked of the provider
  by its own program, with nothing of yours in the question.
- **Hugging Face**, once: the embedding model download (`sentence-transformers`), unless `RB_EMBEDDER=tfidf`. A
  program of its own fetches it; in the app and in the voice's worker the model libraries only read files that are here.
- **The URL you import**, when you use "Annotate this PDF" / import by URL, or drop a link on the window.
- **OneDrive or SharePoint**, when you drop a link to a file there (`src/research_brain/cloudfetch.py`). A shared link is first asked for
  without a sign-in: a personal one at `api.onedrive.com`, a work or school one at its own SharePoint address. If that doesn't give the file, and only in research brain's own window, the window opens that OneDrive site in a separate web view (hidden unless it has
  to show you Microsoft's sign-in, or your organization's) and downloads only the dropped file from it, with a
  `fetch` on that site, so it carries the site's own cookies. Your password and second step go to Microsoft's and
  your organization's pages, never to research brain; the sign-in is kept, like a browser's, with the window's
  other data in `<data dir>/window`. Messages from that web view to research brain are ignored (Windows), and it
  gets no message channel at all (Mac). The bytes must have `%PDF` near their start and are at most 300 MB, then go to
  `/api/import/pdf` like a dropped file (a PowerPoint file you give as a deck to mimic goes to `/api/slides/templates`).
- **Your university's sign-in**, when you press "Through your library": your browser opens the address you set with
  the paper's DOI or link in it, under your name there, for a private paper too.
- **What your browser or system does itself.** Dictation without the local listening model is heard by your system (Apple or
  Microsoft, depending on its settings) or, in Chrome, by Google. Chrome's "Enhanced spell check", if you turned it on, sends
  what you type to Google. On Windows the app's window is Microsoft's WebView2, with its own crash reports and
  SmartScreen. Links open their site.
- Nothing else: the app has no telemetry. The interface loads no CDN, font or analytics URL (`tests/test_offline.py` and the
  browser tests fail if it tries).

## Dependencies

`requirements.txt` gives the ranges; `constraints.txt` pins the exact, tested version of every runtime
package on every platform (versions, not file hashes: see [Updates](#updates-srcresearch_brainupdatespy-srcresearch_brainupdate_runpy)), and `run.sh` installs with it (falling back to the ranges only if a pin has no build for your
Python or OS). All front-end code (KaTeX, marked, force-graph, PDF.js, fonts) is vendored in
`static/vendor/` at fixed versions. The `mcp` SDK is only used with `RB_AGENT_MCP_SDK=1`. Citation formatting uses
`citeproc-py` (with `lxml`) and `defusedxml`; the CSL styles and the en-US locale are vendored in `src/research_brain/csl/`
(CC BY-SA 3.0), so formatting never downloads anything.

## What is still up to you (limitations)

- **Anyone who can run programs as you can read and change your library.** Local file permissions protect
  you from *other* accounts, not from software you run yourself (including other browser extensions with
  broad host permissions, which can read any local page).
- **The access token is a file your own programs can read.** Other accounts on the computer are refused (see
  [The local access token](#the-local-access-token-srcresearch_brainlocalauthpy)), but any program running as you can read
  `local-token`, as it can read your library. A browser also sends the access cookie to every port of
  `127.0.0.1`, so another program on this computer that you open at `127.0.0.1` in the same browser sees the
  cookie's value (never the token) and could use the app as you until the token is replaced: delete
  `local-token` in the data folder and start research brain again, which signs every browser out.
- **A link can make the app do a read-only request.** Clicking a link on another site to the app opens that page
  (top-level navigations are allowed, so links to the app work); the other site can't read the answer. GET
  requests change nothing in the library, though a few send something: Discover and a region's suggestions look papers up, and opening the
  map can ask your AI for the names of regions.
- **Prompt injection can still steer what Claude writes**, in an answer or a memory finding. It can't
  give Claude new abilities. Findings are labelled, sourced and editable.
- **On Windows a Manim script is filtered, not sandboxed**, and Claude Code has no sandbox there at all; on Linux both
  need bubblewrap. Agent Video Studio's sandbox leaves the macOS Keychain folder readable. See
  [Videos](#videos-srcresearch_brainmanim_apipy-srcresearch_brainagent_videopy): read a script before rendering it, and leave the studio
  off if you don't need it.
- **Papers are shareable by default, and lookups don't read the private flag.** That is right for published
  literature and wrong for an internal report dropped in as a PDF: mark such a paper private (the lock in its
  header) or make papers private by default in Library settings › Permissions. Marking it private keeps it from the
  AI and from exports; adding it still looks its DOI, arXiv id or title up at Semantic Scholar, arXiv and
  Crossref unless Offline (or `RB_METADATA=0`) is on.
- **Nothing is encrypted at rest.** The library and its backups are plain files unless you export a backup
  with a passphrase.
- **The privacy check catches copying, not paraphrase.** It finds a private item's id and runs of its words;
  a shareable note in which you restated a private idea in other words is sent.
- **The tool guard trusts the CLI's own report of its tools.** If a future CLI attached tools without
  reporting them, the deny flags and `dontAsk` would still apply. Managed (admin) policy settings for
  Claude Code still apply, by design.
- **Exported sites** have no CSP of their own (they are plain files you share). Their text is escaped and
  links are checked, but a remote image written in a note will load when someone opens the export.
- **The extension's note popup** (`note.html`) is web-accessible so it can sit on the page; its URL is
  per-session and the data it reads is the selection on that same tab.
- **URL import doesn't use your proxy.** Behind a proxy that blocks direct connections, use the PDF's
  "Download" and drop the file instead.
- **The PDF parser's limits are not a sandbox.** They stop a file that runs away with time or memory (on
  Linux in the kernel, on Windows with a Job Object, on macOS by watching the child every 100 ms); the
  child still runs as you with your file access.

## Reporting a security problem

Please don't open a public issue. Use GitHub's private vulnerability reporting on the repository
(Security, then "Report a vulnerability"), or contact the maintainer privately through GitHub. Say what you
found, how to reproduce it and which version you run (`research-brain --version`).

## Tests

`tests/test_update_signing.py` covers signed updates: Ed25519 against the RFC 8032 vectors and the `cryptography`
package, a changed `latest.json`, wheel or `constraints.txt`, a missing signature, an unknown key, an unsigned folder
and the override, key replacement, the Update button and `research-brain update`, the release workflow's own signing
step run with a throwaway key and accepted by the app's code, and that the app ships no key but its own.
`tests/test_security_hardening.py` covers the data folder's permissions, https-only update downloads, exact version
strings and prompts that can't become CLI options. `tests/test_this_computer_only.py` covers other devices (refused on
every route, with old phone cookies and tokens too, and straight over a network or through a proxy) and what the
browser extension's key may reach.
`tests/test_localauth.py` covers the local access token (every route refused without it, the public list, the
file's permissions, constant-time comparison, tickets, the cookie, the unlock button, the extension's key, the
command line) and `tests/e2e/test_localauth_e2e.py` the same in Chromium and WebKit.
`tests/e2e/test_narrow_e2e.py` checks that the service worker never caches `/api/`.
`tests/test_security.py` covers the Host allowlist, Origin and fetch-metadata checks, JSON-only bodies,
size limits, headers and CSP hashes, path traversal, YAML bombs, the PDF parser's time and memory limits,
URL import pinning and content checks, the Claude CLI's flags, working folder and environment, agent tool
arguments, renderer XSS (both copies of the renderer, under Node), exported-site escaping and file
permissions. `tests/e2e/test_csp_e2e.py` runs the app and the PDF viewer in Chromium with the CSP enforced
and fails on any violation. `tests/test_agent.py` covers the tool guard against a fake `claude`.
`tests/test_cite.py` covers style-file validation (XXE, entity expansion, size, dependent styles), HTML
sanitising of formatted citations, and auto-export path rules (relative paths, `..`, missing folders, the app
folder, symlinks, hand-written .bib files). `tests/test_privacy.py` covers private-by-default types,
inheritance and settings, the guard (ids, copied text, no false alarms on stock phrases, its speed with 2,000
private items), every AI path refusing or filtering private items, the agent tools and memory, the local-model
exception, the audit log and its rotation, and exports. `tests/test_agent_video.py` covers the studio: off by
default, each agent's sandbox flags, the sandbox runtime's settings, the environment allowlist and tool-list
check, the status on Windows, and that only the video leaves the scratch folder.
`tests/test_agent_video_sandbox.py` runs the real server with a stand-in `claude`: started by the sandbox runtime,
refused without it, a private paper refused, the send logged, the environment scrubbed; where `srt` is installed
it runs a command in the real sandbox and checks that it cannot read or write outside the scratch folder or reach
another host; and it fails if any other module starts a model CLI outside the adapters. `tests/test_manim.py`
covers the script filter and, on a Mac, runs a hostile program in the render's sandbox.


The exact command line, lockdown method, version verified and remaining risk for each command-line agent (Codex, Antigravity, Copilot, OpenCode, Qwen Code, Cursor) are in [docs/agents.md](docs/agents.md).
