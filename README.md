# research brain

A research library that lives on your own computer. Drop in the papers you read (PDFs, DOIs, arXiv links),
and research brain shows them as a map: papers that are about the same thing sit near each other, and lines
show how they connect. You highlight passages, write notes and short summaries in your own words, link
ideas together, and ask questions of everything you have read.

If you want, an AI you already have (or a free one) can critique your summaries, explain why two papers are
connected, and answer questions about your library with page numbers. It never needs an API key, and
research brain itself costs nothing. Your library is plain files on your computer: nothing is uploaded, and
the ideas you mark private stay there, unless you [say otherwise yourself](SECURITY.md#what-is-sent-to-an-ai-provider-and-what-isnt).

- **New here?** Follow [Install it](#install-it-no-coding-needed) below, step by step. No coding needed.
- **Want the free AI?** See [Add an AI (optional, can be free)](#add-an-ai-optional-can-be-free).
- **Something not working?** See [If something goes wrong](#if-something-goes-wrong).

## Install it (no coding needed)

Download **research-brain-installer-….zip** from the [Releases page](https://github.com/henrykanaskie/research-brain/releases/latest)
(under **Assets**), then follow the steps for your computer.

<details>
<summary>What you need</summary>

Windows 10 or 11, macOS 11 or newer, or Linux; about 700 MB of free space; and internet for the install. No
Python or coding tools: the installer brings its own Python and keeps it separate from anything else. On Linux it
downloads with `curl` or `wget`; if yours has neither, it says what to install.
</details>

### Windows

1. Right-click the zip › **Extract All…** › **Extract**.
2. In the folder that opens, double-click **`Install-research-brain.cmd`**.
3. Wait for **Done**, and research brain opens.
4. Later, open it from the Start menu.

<details>
<summary>Windows blocked it or it won't run</summary>

- *Windows protected your PC*: click **More info**, then **Run anyway**.
- *Can't find its other files*: you ran it from inside the zip. Use **Extract All…** first; double-clicking a zip
  only shows what's inside.
- On a university-managed PC, antivirus or IT policy can block installers. Take a screenshot and see
  [Reporting a problem](#reporting-a-problem).
</details>

<details>
<summary>Add the Chrome extension (optional)</summary>

1. In research brain, open **Library settings › Adding papers**. Under **Connect the Chrome extension** it shows the
   folder the extension is kept in (**Show folder** opens it).
2. In Chrome, go to `chrome://extensions` and turn on **Developer mode**.
3. Click **Load unpacked** and choose that folder.

research brain keeps that folder up to date. A university-managed Chrome may not allow Developer mode.
</details>

### Mac

1. Double-click the zip, then open the folder it makes.
2. Double-click **`Install-research-brain.command`**.
3. Wait for **Done**, and research brain opens.
4. Later, open it from Launchpad or Applications.

<details>
<summary>The Mac blocked it or it won't run</summary>

- *Can't be opened* or *Apple could not verify*: open **System Settings › Privacy & Security**, scroll down, click
  **Open Anyway**, then double-click the installer again.
- Still blocked, or *permission denied* (common from a shared drive): open **Terminal** (Applications ›
  Utilities), type `bash ` with a space, drag the installer into the window and press Return.
</details>

<details>
<summary>Add the Chrome extension (optional)</summary>

1. In research brain, open **Library settings › Adding papers**. Under **Connect the Chrome extension** it shows the
   folder the extension is kept in (**Show folder** opens it).
2. In Chrome, go to `chrome://extensions` and turn on **Developer mode**.
3. Click **Load unpacked** and choose that folder.

research brain keeps that folder up to date. A university-managed Chrome may not allow Developer mode.
</details>

<details>
<summary>Using research brain on a Mac</summary>

- Keep it in the Dock: while it's open, right-click its icon › **Options › Keep in Dock**.
- The window has no title bar: drag it by the empty space in its top bar, and quit with **⌘ Q**.
</details>

### Linux

1. Unzip it and open a terminal in the folder it makes.
2. Run `bash install.sh`.
3. Later, open it from your app menu, or with `research-brain open` in a new terminal.

<details>
<summary>On a computer without a screen (over SSH)</summary>

Connect with `ssh -L 8765:127.0.0.1:8765 you@that-computer`, run `research-brain open` there, and open the address it
prints in the browser in front of you, within 90 seconds. `research-brain link` prints a new one. It stops when no window
has been open for 3 minutes, or with `research-brain quit`; `research-brain serve --no-open` keeps it running until you
press Ctrl+C.
</details>

<details>
<summary>Add the Chrome extension (optional)</summary>

1. In research brain, open **Library settings › Adding papers**. Under **Connect the Chrome extension** it shows the
   folder the extension is kept in (**Show folder** opens it).
2. In Chrome, go to `chrome://extensions` and turn on **Developer mode**.
3. Click **Load unpacked** and choose that folder.

research brain keeps that folder up to date. A university-managed Chrome may not allow Developer mode.
</details>

### After installing

<details>
<summary>Using the Chrome extension</summary>

- research brain has to be open for it to work.
- Pin **research_brain** from Chrome's puzzle-piece menu.
- Save a paper: on its page, click the button › **Save to research_brain**.
- Clip a passage: select it, right-click › **Add to research_brain…**.
- Highlight a page: **Alt+Shift+A**.
- After research brain updates, reload the extension (its popup says when a newer one is ready, with a button), or
  click reload on its card in `chrome://extensions`.

More in [Chrome extension](#chrome-extension-web-clipping).
</details>

<details>
<summary>Installing from GitHub instead</summary>

Click **Code › Download ZIP**, unzip it, and follow the same steps. The extension is the `extension` folder inside.
</details>

<details>
<summary>Does it run in the background?</summary>

No. Closing the window stops research brain (on Windows and Linux, a few minutes later), and nothing starts when
your computer starts.
</details>

### Free keys for looking papers up (recommended)

Free keys stop *rate limited* errors when adding or searching for papers.

1. **OpenAlex:** sign up at [openalex.org](https://openalex.org), then copy your key from [openalex.org/settings/api](https://openalex.org/settings/api).
2. **Semantic Scholar:** request a key at [semanticscholar.org/product/api](https://www.semanticscholar.org/product/api#api-key-form) (it arrives by email in a few days).
3. In research brain, paste each key into **Settings › Library settings › Paper lookup** and save.

<details>
<summary>Why these keys help</summary>

research brain finds papers, citations and related work through OpenAlex and Semantic Scholar. Without a key,
each one shares a small allowance with lots of other people (OpenAlex: everyone on your network; Semantic
Scholar: everyone), and when it runs out, adding or searching fails with *rate limited* or *couldn't reach*.
These keys are only for looking papers up, not for the AI, and they cost nothing. They stay on your computer
and are sent only to their own service. You can add one now and the other later.
</details>

<details>
<summary>What to put in the Semantic Scholar form</summary>

Scroll to *Request a Semantic Scholar API Key*. Each person asks for their own key. Semantic Scholar favours
academic, nonprofit and government requests and reviews each one by hand.

| Field | What to put |
| --- | --- |
| First name, Last name | Your name. |
| Email | Your university or work email (they ask for an academic or corporate address, not Gmail). |
| Affiliation | Your university or organization, e.g. *Example University, Department of Physics*. |
| Affiliation website URL | Your group's or department's web page (or your organization's home page). |
| Country/Region | Where you are. |
| Application use | **Private**: the key is only for your own copy of research brain on your own computer. |
| How do you plan to use Semantic Scholar API in your project? (50 words or more) | Paste the paragraph below, changing the parts in [brackets]. |
| Which endpoints do you plan to use? | Paste the endpoint list below. |
| How many requests per day do you anticipate using? | `Usually under 500; up to about 3,000 on a day I import a large library.` |
| The five checkboxes | Tick them all once you've read the license agreement they link to. research brain already makes unauthenticated requests for you, keeps background jobs to about one request a second and backs off when it's rate-limited (the third box), and you use the key every time you add or look up papers (the 60-day box). |

**The paragraph for "How do you plan to use…"** (about 140 words; edit the bracketed parts):

> I am a [PhD student in physics at Example University]. I use research brain, a free, non-commercial
> personal research library that runs only on my own computer, to organise the papers I read. When I add a
> paper by DOI, arXiv id or title, it looks up the paper's metadata (title, authors, year, venue, abstract,
> external ids, citation count, open-access PDF link) with paper lookup and title match. For papers in my
> library it fetches references and citations to link papers that cite each other, and recommendations to
> suggest related papers to read next. The key is for my own use only: one user, no web service and no
> redistribution of data. Requests are made one paper at a time as I work, with background jobs paced at
> about one request per second and exponential backoff on HTTP 429.

**The endpoint list for "Which endpoints do you plan to use?"** (exactly what research brain calls):

```
Academic Graph API:
GET /graph/v1/paper/{paper_id}
GET /graph/v1/paper/search/match
GET /graph/v1/paper/search
GET /graph/v1/paper/{paper_id}/references
GET /graph/v1/paper/{paper_id}/citations
Recommendations API:
GET /recommendations/v1/papers/forpaper/{paper_id}
POST /recommendations/v1/papers
Fields: paperId, title, year, authors, abstract, externalIds, venue, publicationVenue, journal,
publicationDate, url, citationCount, isOpenAccess, openAccessPdf
```

</details>

### Add your first papers

1. Drag PDFs onto the window, or click **Add** and paste a DOI, arXiv link or title.
2. Click a paper on the map to read, highlight and write about it.

<details>
<summary>What happens when you add a paper</summary>

research brain fills in the authors, year and journal, and looks for a free legal copy of the PDF.
</details>

### Your first ten minutes

1. **Add three or four papers you know.** Papers about the same thing gather into a named region.
2. **Click a dot** and highlight a passage in its PDF (**Open in viewer**).
3. **Write a short summary**, then click **Critique my summary** (needs an AI).
4. **Link two papers** in the panel's **Links** box, or right-click a dot.
5. **Keep a region** or make one from **Regions** at the top, and add papers to it.
6. **Ask** (top right) a question about your papers.
7. **Cite** with **Alt+C**.

<details>
<summary>More on each step</summary>

- The app's own tour is *Help: quick tour* in the command palette (⌘K).
- A highlight becomes a red *fragment* on the paper.
- A critique checks your summary against the paper.
- Drag a dot where you want it; linked dots come along.
- A region keeps a *Next to read* list for you.
- The same paper added twice (a preprint and its journal version) is spotted by title and authors: its panel offers
  **Merge into this one**.
- A paper whose title looks wrong (an affiliation, a name, cut off) or that has no authors is checked against its
  first page by your AI, which fixes it from what is printed there. *Check paper titles and authors* (⌘K) checks the
  whole library.
- Right-click a dot to **Move to region** (it leaves the one it's in), take it out of one, or, for a paper in several,
  choose its **main region**, the one it's drawn in.
- Right-click a region's name to **make it a subsection of** another region: its papers join that region, grouped
  under its name. Focus that region and right-click the subsection's name to take it out again (it becomes a region of
  its own) or delete it. **Undo** puts either back.
- **Pin a part of the chat:** right-click it › **Pin this part**. It is listed above the chat from then on: click it
  there to be brought back to it, × to unpin.
- **An old slide deck to mimic** (.pptx or .potx): drop it on the question box or pick it with the paperclip. One
  that is in OneDrive or SharePoint: paste its link into the question box, or drag it there from OneDrive in your
  browser. The app downloads it with your OneDrive sign-in, asking for it the first time.
- Ask the chat to change your regions ("move the krypton papers into Cross sections") and it shows the changes with
  **Apply**. Nothing changes until you click, and **Undo** puts them back.
- **Ask › Library** answers from all your papers, **Regions…** from the regions you pick, and **General** is the agent
  on its own (attach papers or notes if you like). Answers cite pages you can click.
- **Cite:** pick papers, then *Copy \cite{…}* or *Copy BibTeX* for LaTeX, or *Copy bibliography* for Word.
- The gear (top right) has Library settings in tabs with a search box, and **?** lists every shortcut.
</details>

### Reporting a problem

Send what you did, what happened, a screenshot, your version and the end of the log.

<details>
<summary>Where to find your version and the log</summary>

- **Version:** Settings (the gear) › Library settings › About, or `research-brain --version` in Terminal.
- **Log** (send the last 50 lines or so):
  - Windows: paste `%APPDATA%\research_brain` into File Explorer's address bar, open `app.log`.
  - Mac: Finder › Go › Go to Folder…, paste `~/Library/Application Support/research_brain/app.log`.
  - Linux: `~/.local/share/research_brain/app.log`.
- Also say Windows, Mac or Linux, and which AI you chose, if any.
- Don't send your library or your API keys: no one needs them to fix a bug.
</details>

## Where your things are

Your library is ordinary files in **Documents › research brain**. To open it from the app: **Settings › Library
settings › Your documents › Open folder**.

<details>
<summary>What's in the folder</summary>

```
research brain/
  Papers/       one document per paper, named after it: its details, your summary and notes
  Highlights/   a folder per paper, one document per highlight (the passage, its page, your note)
  Notes/        your own notes (put them in subfolders here if you like; they stay there)
  Questions/    your open questions and your answers
  Topics/       your regions and the papers in each
  PDFs/         the papers' PDFs
```

The documents are Markdown, so they open in any text editor (and the folder opens in Obsidian). Each is
named after its title and follows it when you rename it. A second profile gets its own *research brain (name)*
folder.
</details>

### Folders of papers you already have (kept where they are)

1. Click **Add › Add folders of papers** (or **Library settings › Folders of papers**).
2. Choose your folders, check the region names, and confirm.

research brain links to each PDF where it is, and never moves, renames, changes or deletes a file there.

<details>
<summary>Regions from folders</summary>

Each folder becomes a region named after it (*Research/Plasma/Sheaths/x.pdf* goes in *Sheaths*). Before anything
is added you see every folder with its PDF count and region name: change a name, clear it to leave that folder out
of regions, or **Suggest names with AI** (it sends your AI the folder and file names only, without your private
papers). Two folders given the same name share a region, and a name you already use joins that region.
</details>

<details>
<summary>Keeping up with new and moved PDFs</summary>

The folders are checked when the app starts and every 10 minutes (or **Check now**). A PDF you drop in is added
to its folder's region, and a new subfolder becomes a new region. A PDF you move to another folder keeps its paper,
notes and highlights and moves to that folder's region.
</details>

<details>
<summary>Deleting papers or PDFs</summary>

Deleting a paper in research brain leaves its PDF in your folder and doesn't add it back. A PDF you delete from
the folder leaves its paper in the library, without the PDF. **Stop following** a folder keeps its papers,
without their PDFs.
</details>

<details>
<summary>OneDrive online-only files and disk space</summary>

Each PDF is read once when it's added, for its text and its DOI or arXiv id, so search, Ask and Research see the
whole paper. A PDF that is online only in OneDrive is downloaded, read and sent straight back to online only
before the next one: only one PDF is on your computer at a time, and what stays is its text, about 2% of its size
(5 GB of PDFs leaves about 100 MB). Expect 2 to 5 seconds a paper the first time; after that, nothing is
downloaded until you open a PDF.

If a Mac can't send them back, reading pauses once 500 MB is held and asks you to right-click the folder ›
*Free up space*; it goes on by itself. With no room even for one PDF, a paper waits (named from its file name)
and is read when there's room, or as soon as you open it or ask about it. The same PDF in two folders is one
paper in both regions.

A large import shows a gauge in the bottom-right corner: how many are done, the time left, the file being read,
and Stop. Make it smaller with the minus button; it keeps going while you work.
</details>

### Short on disk space? Keep your PDFs in OneDrive

1. Sign in to the OneDrive app (built into Windows; free from the App Store on a Mac).
2. In **Library settings › Papers folder**, move it into OneDrive, such as *OneDrive › research brain PDFs*.
3. Right-click that folder › **Free up space**.
4. Windows only: tick **Keep new PDFs online only** under the papers folder.

<details>
<summary>How it works</summary>

PDFs are what fill a disk; your notes take very little. A cloud icon means a file is online only. A PDF downloads
when you open it in the viewer or highlight in it, and needs the internet the first time. Everything else (the
map, the panel, search, Ask) works from your notes and from the text read out of each PDF when you added it:
research brain never reads an online-only file on its own. iCloud Drive and Dropbox's online-only files work the
same way.

- **Windows:** with **Keep new PDFs online only** on, every PDF you add (dropped in, by DOI, from the extension,
  from Zotero) is freed from the PC as soon as OneDrive has uploaded it.
- **Mac:** check that OneDrive keeps files online-only until you open them (recent macOS versions always do).
  There's no switch for new PDFs: one stays on the Mac until macOS frees it when the disk runs low, or until you
  use Free up space again.
- OneDrive often backs up Documents on Windows, so *Documents › research brain* may already be in OneDrive. That's
  fine; free up space on the PDFs folder only, not on your notes.
</details>

<details>
<summary>Papers from OneDrive on the web</summary>

Drag a PDF from OneDrive (or SharePoint) in your browser onto research brain's window. OneDrive hands over only a
link, which opens only for you, so the first time research brain opens a small window to sign in to OneDrive
(your school's or company's login). After that it stays signed in and each paper you drag in is added at once.
This works in research brain's own window on a Mac or Windows; in a browser tab, download the PDF and drop that.
A link shared with *Anyone with the link* works everywhere, with no sign-in.
</details>

<details>
<summary>When the disk is nearly full</summary>

research brain always leaves 300 MB free: it refuses to add a PDF that would go past that, and says how much space
is left. If the disk fills up anyway, saving answers with a clear message, and nothing is half-written. Below 1 GB
free, the app warns you, with a button to the papers folder setting.
</details>

## Add an AI (optional, can be free)

An AI adds summary critiques, explanations of links, and **Ask your library**. Everything else works without one.

| Option | Cost |
| --- | --- |
| **Antigravity CLI** (recommended; Windows, Mac, Linux) | free with a Google account, within a weekly limit |
| **Ollama** or **LM Studio** | free and offline, but needs a powerful computer |
| **GitHub Copilot CLI** | small free monthly allowance (version 1.0.109 or newer) |
| Claude Code, Codex CLI, Cursor | your existing Claude, ChatGPT or Cursor plan |

<details>
<summary>More about the options</summary>

- Without an AI you still get your library and its map, PDFs and highlights, notes, links, tags and regions,
  search, similar papers, citations and bibliographies.
- research brain doesn't sell or include an AI: it uses one you install and sign in to yourself.
- Antigravity CLI is Google's newer command-line AI. Per Google's plans page it is free with a personal Google
  account, with a limit that refreshes weekly. Paid Google AI plans (Pro, Ultra) have higher limits. Limits
  change, and `agy usage` shows how much you have left.
- Ollama and LM Studio models take several GB each, and their answers are weaker.
- Free plans and their limits change; check the provider's current terms.
- To keep usage low, research brain sends only the passages a question needs (*Balanced* in **Library settings ›
  AI usage**), and never calls the AI in the background.
</details>

### Setting up Antigravity (free)

It works the same on Windows, Mac and Linux. The steps differ only in the window you type into and the install
line. The same steps, for your system, are in research brain under **Settings › Library settings › AI agent ›
Antigravity CLI › Set it up, step by step**.

**Windows**

1. Open PowerShell: press the Windows key, type `PowerShell`, press Enter.
2. Paste this line and press Enter: `irm https://antigravity.google/cli/install.ps1 | iex`
   (You don't need Node.js or npm. It puts one program, `agy.exe`, in `%LOCALAPPDATA%\agy\bin`.)
3. Close that window and open a new PowerShell window. Type `agy --version`. It prints a version number.
   If it says agy is not recognized, type `& "$env:LOCALAPPDATA\agy\bin\agy.exe" --version` instead.

**Mac or Linux**

1. Open Terminal (Mac: Finder › Applications › Utilities › Terminal).
2. Paste this line and press Enter: `curl -fsSL https://antigravity.google/cli/install.sh | bash`
   (You don't need Node.js or npm. It puts one program, `agy`, in `~/.local/bin`.)
3. Close that window and open a new Terminal window. Type `agy --version`. It prints a version number.
   If it says the command is not found, type `~/.local/bin/agy --version` instead.

**Then, on every system**

4. Sign in: type `agy`. It may first ask about a colour scheme and a display mode; any choice works. When it
   offers ways to sign in, choose **Google OAuth**. A browser window opens: pick your Google account, allow the
   sign-in, and go back to the window you typed in.
   On a computer with no browser (a Linux server, or over SSH), `agy` prints a web address instead: open it in a
   browser on any computer, sign in, and paste the code the page shows back into the terminal.
5. Leave the program by typing `/exit`.
6. Check the sign-in: type `agy models`. A list of models means you are signed in. *Please sign in* means the
   browser step did not finish: do step 4 again.
7. In research brain, open **Settings › Library settings › AI agent** and click **Check again**. "Antigravity CLI"
   should say *installed, signed in*.
8. Choose it with its round button (it then says *In use*), then press **Test**. It asks one small question and
   shows the answer, or the reason it failed.

<details>
<summary>Good to know</summary>

- research brain finds `agy` by itself in the folder the installer uses (`~/.local/bin`, on Windows
  `%LOCALAPPDATA%\agy\bin`), also when the command is "not found" in a terminal. If you installed it somewhere
  else, set the environment variable `RB_ANTIGRAVITY_BIN` to the full path of the program before you start
  research brain.
- Antigravity updates itself. To update it by hand, type `agy update`.
- research brain uses your Antigravity sign-in. Antigravity keeps it in the Mac's keychain, in Windows Credential
  Manager, or in the Linux desktop's keyring; on a computer without one, in a file in your home folder. It
  does not use a Gemini API key.
- research brain never lets Antigravity use tools, on any system: it can't run commands, read or change files, or
  browse, and the MCP servers, plugins and hooks you may have set up in Antigravity are not used for research
  brain's questions (they stay as they are for your own use of `agy`).
- The AI choice is also in the top bar: click the AI name. A green dot means it's ready.
</details>

**If something goes wrong** (the same list is in Settings, under *If it does not work*)

| What you see | What it means | What to do |
| --- | --- | --- |
| *Couldn't find `agy`* | The program is not installed, or it is in a folder research brain does not look in. | Do steps 1 to 3, then click **Check again** (Library settings › Checks). Installed already: **Library settings › Checks › Setup check** shows where research brain looked, and **Locate** points at the file. |
| *installed, no sign-in seen*, or *Antigravity CLI isn't signed in* | research brain saw no Google sign-in from inside its locked setup. | If `agy models` lists models in Terminal you are signed in and the fault is research brain's: update it. Otherwise type `agy`, choose Google OAuth, finish in the browser, type `/exit`, then click **Check again**. |
| *Couldn't reach Google to check the sign-in* | Google did not answer just then. | Check the internet connection and click **Check again**. `agy models` shows the same check. |
| Signed in, but **Test** shows an error | The words after *error:* or *It said:* are Antigravity's own. | Type `agy` and ask it anything. If that fails too, the trouble is with the Google account or Google's service. If it works there, type `agy update` and press **Test** again. |
| *Antigravity CLI usage limit reached* | The account's limit for now is used up. | `agy usage` shows what is left and when it starts again. Wait, or choose another AI. |
| *too old or too new for research brain* | The program's switches differ from the version research brain was checked with. | Type `agy update`, and update research brain. |
| *couldn't read its sign-in from the system keychain* | The system's keychain or keyring refused. | Type `agy` once and allow it to use the keychain if the computer asks. |
| *Stopped Antigravity CLI: it tried to use a tool* | Antigravity tried to run a command or read a file; research brain stopped it. Nothing was run. | Ask again. If it keeps happening, update research brain. |

What was checked where: with a signed-in Google account, on a Mac. On Windows and Linux the program, the way
research brain starts it and the way it is kept from using tools were checked with the real `agy` and a made-up
answer service, without a Google account; signing in there follows Google's own instructions.

## Updating

When there's a new version, an **Update** button appears at the top of the window. Click it to see what's new,
then **Update now**: research brain downloads it, closes, and opens again by itself, usually within a minute.
**Later** hides the button until the version after that.

Your version is in Settings › About, with **Check now** and a **Copy** button for problem reports.

<details>
<summary>More about updating</summary>

Updating replaces the app and never touches your library. research brain looks for a new version when you
open it and about once an hour while it is open, on its GitHub releases page (no account needed). `RB_UPDATE_CHECK=0` turns that off. You can also update
by running a newer installer the same way as the first time, or with `research-brain update` in a terminal.
Every release is signed: the app installs an update only when it was published by this project and each file is
the one that was signed, and says so when it isn't (SECURITY.md, "Updates").

If an update from the Update button is cut short (the power goes, the computer is shut down), research brain keeps
working: the version you had is put back as it was, and the next time it opens it says the update was interrupted.
On Windows that happens when you next sign in; on a Mac when you open the app. Then update again when you like.
</details>

## Uninstalling

1. Quit research brain, or close its windows and wait 3 minutes.
2. In Terminal (PowerShell on Windows), run `research-brain uninstall`.

Your library and settings are kept, in case you reinstall.

<details>
<summary>If that doesn't work</summary>

- *invalid choice: 'uninstall'*: your version is from before this command. Update it, or run a newer installer, then try again.
- *command not found*: open a new terminal. On a Mac or Linux you can also run `~/.local/bin/research-brain uninstall`.
- It was cut short, or could not delete everything: run the installer again, then `research-brain uninstall`.
- *a folder of yours … is in the program's own folder*: move that folder out first. research brain never deletes it.
</details>

<details>
<summary>Delete your library too</summary>

**This deletes your notes and PDFs.** Delete **Documents › research brain** and the app's data folder:

- Windows: `%APPDATA%\research_brain` (paste it into File Explorer's address bar).
- Mac: `~/Library/Application Support/research_brain` (Finder › Go › Go to Folder…).
- Linux: `~/.local/share/research_brain`.
</details>

<details>
<summary>What stays behind</summary>

The command removes the app from your Applications, Start menu or app menu, the nightly backup if you set it up with
`research-brain backup --schedule` (a line you put in `crontab` yourself stays), and the program (about 250 MB, more
after updates). These stay:

- Your library, its settings and the log, in the data folder named above.
- What you added in Settings (Manim, TinyTeX, voices, Python for code): `manim-venv`, `tinytex`, `voice` and `pyodide` in
  the data folder. The command names those you have, and you can delete them.
- The installer tool, uv, and its Python (about 150 MB together), as other programs may use them; uv's own documentation
  says how to remove them. `uv cache clean` frees the installer's download cache.
- The Chrome extension: remove it in `chrome://extensions`.
</details>

## If something goes wrong

| What you see | What to do |
| --- | --- |
| *Windows protected your PC* | Click **More info**, then **Run anyway**. |
| Windows: *can't find its other files* | Right-click the zip › **Extract All…**, and run it from that folder. |
| The Mac won't open the installer | Use **Open Anyway** (see [Mac](#mac)). |
| The installer stops with an error | Take a screenshot and run it again; that's always safe. |
| Antivirus or IT blocks the installer | Ask IT to allow uv, or [install uv yourself](https://docs.astral.sh/uv/getting-started/installation/) and run it again. |
| The update *didn't take* | Close research brain, wait a minute, and run the installer again. |
| The app doesn't open, or closes at once | Read the end of the log (see [Reporting a problem](#reporting-a-problem)). |
| The first start is slow | Normal once; later starts take about a second. |
| Antigravity CLI is installed but research brain says not signed in | Run `agy` in Terminal (Windows: PowerShell), choose **Google OAuth**, finish in the browser, type `/exit`, then click **Check again** in Settings. |
| The AI shows a red dot | In Terminal (Windows: PowerShell), run the AI's name (`agy`, `claude`…), sign in, and pick it again. |
| *Copilot … is too old* | Run `copilot update`. |
| Not much disk space | Run `uv cache clean`, and prefer Antigravity over Ollama. |
| *Rate limited* or *couldn't reach* when adding papers | Add [free keys](#free-keys-for-looking-papers-up-recommended). |
| Where is my library? | **Documents › research brain**. |

<details>
<summary>More detail on these</summary>

- **Antivirus:** the installer downloads uv, Astral's Python installer, with a PowerShell command, which some
  antivirus tools flag. This is common on university-managed PCs.
- **Update didn't take:** research brain was still running. The installer also tries to close it for you.
- **Slow first start:** the computer checks the newly installed files the first time.
- **Disk space:** research brain needs about 700 MB. Ollama's models take several GB.
- **Rate limited:** the free lookup services are busy; your internet is usually fine.
- **Library:** also in the app at **Settings › Library settings › Your documents › Open folder**. See
  [Where your things are](#where-your-things-are).
</details>

## Sharing research brain with others

1. Download **`research-brain-installer-<version>.zip`** from the
   [Releases page](https://github.com/henrykanaskie/research-brain/releases/latest).
2. Upload the zip, not unzipped, to a shared folder (OneDrive, SharePoint, Google Drive, Box…).
3. Tell people to download it and follow [Install it](#install-it-no-coding-needed).
4. For new versions, upload the newer zip and tell people to run its installer the same way.

<details>
<summary>Why the zip, and a message you can send</summary>

The zip keeps the Mac installer double-clickable, which single files downloaded in a browser don't. It holds the
installers, the app, the Chrome extension, this README and *READ ME FIRST.txt*. With the GitHub command line:
`gh release download v3.0.0 --pattern "research-brain-installer-*"`.

A message you can send: *"In the shared folder, download research-brain-installer-….zip. Unzip it (Windows:
right-click › Extract All; Mac: double-click it), open the folder it makes, and double-click
Install-research-brain.cmd (Windows) or Install-research-brain.command (Mac). READ ME FIRST.txt in there covers
anything that gets in the way."*
</details>

<details>
<summary>What each person gets</summary>

Each person gets their own library on their own computer: nothing is shared unless someone exports something (a
reading list, a `.bib`, a library zip). Each person adds their own [AI](#add-an-ai-optional-can-be-free) and their
own [free keys](#free-keys-for-looking-papers-up-recommended). Updating never changes their library. More detail,
including how a library-format change is handled: [docs/releasing.md](docs/releasing.md).
</details>

## Choosing an AI agent

**Settings → Library settings → AI agent** (or the command palette: "Choose AI agent") lists every AI tool
research_brain knows, whether it is installed and signed in, and how to install the ones that aren't.
Pick one; the top bar then says "<agent> ready". Each installed agent has a **Test** button that asks one small
question and shows the answer, or the reason it failed. Without a choice, the first one found is used, in this
order: Claude Code, Codex CLI, Antigravity CLI, GitHub Copilot CLI, OpenCode, Cursor agent, Ollama, LM Studio.

research_brain never asks for an API key. It runs the tool you already use, signed in with your own
account, so what it costs is whatever that tool costs you. Roughly (check each provider's current terms;
plans and free tiers change):

| Agent | What it uses |
| --- | --- |
| Claude Code | your Claude plan |
| Codex CLI | your ChatGPT plan |
| Antigravity CLI | your Google account (free within a weekly limit, per Google's plans page; limits change) |
| GitHub Copilot CLI | your GitHub Copilot plan (GitHub has offered a limited free plan) |
| OpenCode, Cursor agent | the account or plan you signed them in with |
| Ollama, LM Studio (or any OpenAI-compatible server on this computer) | free and offline; needs a capable machine, and answers are weaker than the big hosted agents |

For a local server, the settings let you pick the model (default: the first one installed) and change
its address. Only addresses on this computer are accepted (`127.0.0.1`, `localhost`, `::1`).

Research mode works with every agent. Claude Code keeps its own faster path; with the others the app runs
the research loop itself: the model asks for a search or a page in a tiny JSON format, research_brain
looks it up and sends back what it found, and the model never gets tools.

## What you can do

| Thing | How |
| --- | --- |
| Add a paper | Drag a PDF onto the window, or **Add** › paste a DOI, arXiv id, PMID, ISBN or title (⌘⇧A). |
| Add on the map | Right-click an empty spot to add a paper, note or question there. |
| Highlight | Open the PDF (**Open in viewer**) and select text. Each highlight is a *fragment* on its paper. |
| Summaries | Write your own, then **Critique my summary**. The AI points out errors and gaps; it never rewrites it. |
| Review | **Review** in the top bar quizzes you on your own summaries and notes, spaced over days and weeks. |
| Link papers | Use the panel's **Links** box or right-click a dot. Click any line to have the AI explain the link. |
| Move dots | Drag a dot; it stays there. Right-click › **Let it move freely** to undo. |
| Regions | Related papers group into named regions. Click a region's name to focus or **Rename** it. |
| Regions | Add a paper to a region from its panel; the region keeps a *Next to read* list. |
| Read and unread | Mark it in the panel (**Alt+3**) or right-click its dot. |
| Filter the map | **Filter** (top left) by type, year, tag or region; save it as a view. |
| Find more papers | **Discover papers** on a paper, or **Find papers** (Shift+P) to have the AI search a topic. |
| Ask | **Ask** (top right): **Library**, **Regions…** or **General**. Answers cite pages you can click. |
| Research mode | Switch **Quick** to **Research** for a deeper, multi-step search of your library. |
| Idea cards | **Ideas** on a paper: claims, equations, values and methods, checked against the paper's text. |
| Open questions | **Q** writes down a question; matching evidence from your library collects under it. |
| Weekly memory | **Settings** › **This week**, then **Keep a weekly memory** (off until you turn it on). Each week lists what you wrote, read, asked and made; add lines of your own, then **Make status slides**. Private notes never go to the AI. |
| Cite | **Alt+C**: copy `\cite{}`, BibTeX or a formatted bibliography in any CSL style. |

Math works everywhere: `$...$` inline and `$$...$$` display.

## Keyboard shortcuts and help

Press **?** for every shortcut, grouped, with a search field ("highlight" finds the viewer's
"Add note from selection"; "g" lists the G-chords). **⌘K** (Ctrl+K) is the command palette: type
any action and press Enter; your recent actions come first and each row shows its shortcut. The
palette also has **Help** (a one-page guide) and **Help: quick tour** (six coach marks, shown once on
first run). The ones you'll use most: **/** search, **N** new note, **⌘⇧A** add a paper by id,
**⌘O** import a PDF, **A** ask your library, **G then R** review, **G then T** regions, **G then I** ideas, **S** and **B**
write the summary or notes, **C** critique, **Alt+C** cite papers, **Shift+L** link to…, **O** open the PDF, **F** focus,
**⌘[ / ⌘]** back and forward, **Esc** closes the innermost thing. In the viewer: **j/k** pages,
**N** add a note from the selection, **[ / ]** fragments, **G then G** back to the graph.

## What the AI can and can't do

- It reads only the text research brain sends it. It can't browse, open files, run code or reach the internet.
- Private notes are never sent, except the pages of a scan you ask it to write out (see [Private notes](#private-notes-your-own-ideas-stay-on-your-computer)).
- **Web search** is the one exception: off by default, allowed in **Library settings › Permissions**, and then only for
  a question you turn the globe on for, in any chat, with Claude Code (or Antigravity's own search in Normal mode).
- With another AI (a model on your computer, Codex, Copilot), turning on the globe searches **published papers
  only**: research brain itself sends the question's key words (nothing from your library, never anything private,
  no key or e-mail address) to OpenAlex, arXiv and Crossref, and gives the AI the titles and abstracts it found.
  The answer says which registries answered; these are search results, not checked sources. Offline stops it.
- **Attach…** in a General chat adds papers, notes, questions or regions for it to read. Nothing else goes along.
- Conversations are kept in your library and come back next time; **New conversation** starts over.

**What your AI can do here** (Library settings › AI, under each AI that is ready):
research brain can check a model with three or four short made-up requests (nothing from your library) and then
says in plain words whether it follows exact instructions, writes data the app can read, writes an interactive
page, holds a long request and reads pictures. A model that passes gets the app's full instructions; one that does
not gets shorter ones and the app does more of the design itself, so a small model on your computer still makes
charts, diagrams, slides and pages. The check runs on **Check what it can do** and once when you choose an AI or
model that has not been checked; it never runs when you ask a question. Details: [docs/agents.md](docs/agents.md).

**What the AI may do** (Library settings › Permissions): by default the AI only writes text. Four things can be
switched on, one by one or with a preset. **Barebones** is none of them, **Advanced** all four, **Custom** your
own mix.

| Switch | What it adds |
| --- | --- |
| Web search with the globe | Claude Code may search the web for an answer when you turn on the globe (its tools are checked before each answer). For other AIs research brain searches published papers. Pressing the globe while this is off asks once. |
| Antigravity's own Google search | With the globe on, Antigravity searches the web itself. The app cannot check its tools before it starts, so it watches every step and stops the answer if the AI tries anything but a web search. Asks before it is switched on. |
| Agent Video Studio | Your AI's command-line tools render a video inside a sandbox held to one temporary folder. With Claude Code on a Mac or Linux this needs Anthropic's sandbox runtime (`npm install -g @anthropic-ai/sandbox-runtime`), which needs [Node.js](https://nodejs.org) 22.12 or newer (Ubuntu 24.04's own is 18), and on Linux also `sudo apt-get install bubblewrap socat ripgrep`; without them no video is made. Setup check (Settings › Checks) says what is missing or can't start, and what to do. On Windows, Claude Code has no sandbox: there its tools can read your files and reach the internet, the same as running Claude yourself. Codex can read all your files on any computer, private notes too, and what it reads goes to OpenAI. For these two the studio is off until you switch it on with that AI chosen. |
| Creations may use the internet | Pages and figures the AI makes may load libraries and data from the internet. They still can't read your library, but could send what is written in them, which may quote your papers and notes, to a server. |

Whatever is switched on, in a chat no AI can open, change or send your files, run programs, open a web address,
use add-ons or start other agents, and private notes never go to an AI on the internet. (Agent Video Studio is not a
chat: see its row for Codex and Windows.) Switching anything off takes effect at once.

<details>
<summary>How it's locked down</summary>

Agent CLIs run from an empty private folder, with their tools, extensions and project instructions switched off
wherever the CLI allows it, and are stopped if they try to use a tool anyway. Research mode gets exactly one MCP
server, research brain's own (read-only except for proposing a short sourced finding, which you accept or not), and the run is killed if any
other tool shows up. With web search on, your own writing goes along only after you confirm once. Details:
[SECURITY.md](SECURITY.md). For a lab that wants to know whether to use it: [two pages and ten hard questions](docs/security-for-labs.md).
</details>

## Chrome extension (web clipping)

1. In Chrome, go to `chrome://extensions` and turn on **Developer mode**.
2. Click **Load unpacked** and pick the `extension/` folder.
3. Pin it from the puzzle-piece menu.

research brain must be open for it to work. Connect it once: in research brain, **Library settings › Adding
papers › Get connect code** shows a code; click the extension's button and paste it. (After an update that
asks for this, also press the reload arrow on the extension's card in `chrome://extensions`.)

| To | Do |
| --- | --- |
| Save a paper | Click its button › **Save to research_brain (link + text)**. |
| Save the PDF too | Click **Save PDF too** instead. |
| Clip a passage | Select it, right-click › **Add to research_brain…**. |
| Highlight a page | Press **Alt+Shift+A**, select text, then **Highlight** or **Highlight + note**. |
| Annotate a PDF tab | Click its button › **Annotate this PDF in research_brain**. |

<details>
<summary>More about the extension</summary>

- It works on any page, including arXiv, journal sites and Chrome's PDF viewer. Keyboard shortcuts are in
  `extension/README.md`.
- **Save to research_brain** keeps the paper as a *linked paper*: its link, its full text and its citation details
  (title, authors, DOI, journal, year, abstract), read from the page in your own browser session. No PDF file is
  kept. One paper per click.
- **Save PDF too** downloads the PDF in your browser, with your own access to the site (subscription, university
  login). research_brain never sees your login and never downloads from a paywalled site itself.
- Highlights reappear when you come back to a page. Annotating a PDF tab imports it and opens the built-in viewer.
- arXiv and DOI pages are imported as papers automatically. Other pages become a source note.
- The extension has no AI and talks only to research_brain on this computer; see `extension/README.md`.
</details>

### Saving papers: link + text, or the PDF too

By default a paper saved from a publisher page is **link + text**: research_brain keeps the article's URL, its full
text (`vault/text/<id>.txt`) and its metadata, not the PDF file. Similar papers, the graph, citation links
and the AI features (chat, Research, critiques) all work from the text, so nothing is lost. Linked papers look like
any other paper; the panel shows a small link icon, **Open article** (the publisher's page, in your browser) and
**Get the PDF**, which first looks for a free legal copy (arXiv, Semantic Scholar, Unpaywall) and otherwise asks you
to click **Save PDF too** in the extension on the article page. Attaching a PDF (that way, by upload, or by the
open-access search) turns the paper into a regular PDF paper; its text is re-read from the PDF, page by page.

Citations into a linked article point to a **section** (`[[id]] §3.2`, or the heading for unnumbered sections)
and open the article at that passage (a `#:~:text=` link); a PDF read in the browser is cited by page and opens at
`#page=N`. To save PDFs by default instead, choose **Library settings → When saving from a publisher page → Link +
text + PDF**; the extension's main button then saves both.

## How metadata is found

Citation details come from **identifiers first, scraping second** (`src/research_brain/metadata.py`). Whenever a paper is added
(PDF, DOI/arXiv/title, the browser extension, a URL, Zotero), the app looks up its authoritative record in the
background and the panel updates by itself (it waits up to 3 s, so usually the first view is already right):

| You have | Asked | Gives |
| --- | --- | --- |
| a DOI | Crossref (`api.crossref.org`); a DOI Crossref doesn't know (DataCite: Zenodo, theses in repositories, datasets) by DOI content negotiation on `doi.org` | journal / conference / book / report records: authors with particles and suffixes, container title and its abbreviation (*Phys. Plasmas*), volume, issue, pages or article number (APS `065001`), ISSN, publisher, date |
| an arXiv id | the arXiv API | the preprint; if arXiv knows the journal DOI, the published version's Crossref record wins and the arXiv id is kept |
| a PMID / PMCID | NCBI E-utilities | PubMed's record (then Crossref, when it names a DOI) |
| an ISBN | Open Library | books |
| an OSTI or NASA NTRS link | the OSTI / NTRS APIs | DOE and NASA reports, conference papers |
| only a title | a Crossref title search, accepted only for a near-exact title match | |
| nothing else | Semantic Scholar, then what the page or PDF said | |

The record is stored in the note as CSL-JSON (`csl`, used for citations and exports) with `meta_source` and
`meta_checked`; title, authors, year, venue, DOI and abstract follow it. When no source has an abstract (Crossref's
records for APS journals carry none, for instance), it is read from the PDF itself: the paragraph under an
"Abstract" heading, or the unlabelled one between the authors and the first section. Titles keep the publisher's
capitalisation; HTML and MathML are stripped, TeX math (`$...$`) is kept. A better source replaces a worse one,
never the other way round; what you edit in the panel is kept (and a later lookup won't undo it); **papers from
Zotero keep Zotero's metadata**, only blanks are filled in. **Refresh metadata** (panel, or ⌘K) looks a paper up
again. Answers are cached for 30 days in `vault/.index/metadata_cache.json`, and requests are spaced out per
service. Only identifiers (and a title, for the title search) are sent; setting the contact email in Library
settings adds it to the requests (Crossref's "polite pool"). `RB_METADATA=0` turns lookups off. **Offline** in Settings (Permissions), or `RB_OFFLINE=1`, turns off every request the app itself sends to the internet (lookups, free copies, Scout, deep research, update checks, model downloads); the AI you chose is separate.

**Optional: Zotero's translation-server.** For pages that carry no identifier at all, the app can ask Zotero's
own site translators, if you run the translation-server on this computer:

```bash
docker run -d -p 127.0.0.1:1969:1969 --rm --name translation-server zotero/translation-server
```

It is used only when it answers on `127.0.0.1:1969` (`RB_TRANSLATION_SERVER_PORT` to change the port, `0` to never
ask); the app sends it the page URL, and it fetches the page itself. Stop it with `docker kill translation-server`.

## Import from Zotero

1. Click **Add › Import from Zotero**.
2. Pick the library (if you're in groups) and **Entire library** or a collection.
3. Leave **Copy PDFs** and **Import highlights as fragments** on, then click **Import**.

It brings in your papers, their notes and your Zotero highlights. You can close the dialog while it runs.

<details>
<summary>What each Zotero item becomes</summary>

Sub-collections are included, and the counts show how many papers each one holds. When the import finishes it
shows a summary and the graph refreshes.

| From Zotero | Becomes |
| --- | --- |
| Regular item (article, preprint, thesis…) | A paper: title, authors in order, year, DOI, arXiv id (from the URL, Extra or a `10.48550/arXiv.*` DOI), URL, abstract, venue, tags |
| Child notes | Notes of yours on the paper, under its **Fragments** (HTML converted to Markdown). They are private like your other notes, until you unlock one or make notes shareable in Library settings › Permissions |
| PDF attachment | Copied into `PDFs/` in your documents folder, with text extracted for the AI |
| Highlights and comments | Fragments under the paper: the highlighted text is the quote, your comment is the note, and the page is filled in (`p. <page label>`) |
</details>

<details>
<summary>Re-importing, sync and where Zotero is found</summary>

- **Zotero is never modified.** The app copies `zotero.sqlite` (and its `-wal` file) to a temp folder and reads the copy, so Zotero can stay open.
- **Safe to run again.** Each note remembers its Zotero key (`zotero_key`). Papers you already have, matched by DOI, arXiv id or exact title, are not duplicated. They get a PDF if they had none, highlights and notes they don't have yet (matched by their text), and any blank metadata filled in. Your own summary and notes are never overwritten.
- **Highlights and notes stay in sync.** On a re-import, a highlight or note whose text, comment or page you changed in Zotero updates its fragment, and one you deleted in Zotero moves its fragment to `vault/.trash/`. If you've edited a fragment in research_brain since it was imported, it is never changed or removed; the summary lists it as "kept (edited)".
- **Papers imported before notes were kept apart** have their Zotero notes in the paper's own notes, and those stay there. The AI may read them unless the paper is private.
- It doesn't call Semantic Scholar, so a few hundred papers import in seconds. Items in Zotero's trash and standalone notes are skipped.
- The library is found at `~/Zotero`, or at a custom data directory set in Zotero's preferences. If yours lives somewhere else, start the app with `export RB_ZOTERO_DIR=/path/to/Zotero`.
</details>

## Private notes (your own ideas stay on your computer)

Notes, open questions and highlights are **private** by default. Papers are shareable, and what you write in a
paper's own panel (**Your summary** and **Notes**) goes with the paper: lock the paper, or write a separate note, to keep
it on your computer.

- Private items don't go to an AI and are left out of exports (with Codex, Agent Video Studio is the exception: it can read every file
  on your computer, so it is off until you agree to that); search and the map still use them.
- Click the lock in a note's header to switch one item, or change the defaults in **Library settings › Permissions**.
- **What was sent to AI** in the same place logs every request (never the content).

Details: [SECURITY.md](SECURITY.md#privacy-of-your-own-ideas-srcresearch_brainprivacypy).

## Idea cards

1. Open a paper's **Ideas** section and click **Suggest ideas**.
2. **Confirm** (Y), **Edit** (E) or **Reject** (X) each card.
3. **G then I** opens every card as a table you can sort, filter and export as CSV.

Each card must quote the paper word for word, or it's dropped. Values are compared across papers, and a
disagreeing one is flagged.

## Open questions

1. **Add › New question** (or **Q**) and write it down.
2. As evidence turns up in your library, it collects under the question.
3. Sort each piece: **S** supports, **A** against, **R** related, **D** dismiss.

Questions are private by default. Set a question to **Scout** to also search published papers, or **Agent** to
have the AI look too.

## Profiles, backups and moving to a new laptop

- **Library settings** has profiles (separate libraries), **Export library** and **Import a library file**.
- To move to a new laptop, export the library, install research brain there, and import the file.
- If the old computer is gone and you have its backup: install research brain, connect the drive, open **Settings ›
  Library › Backup** and choose the folder the backups are in (the one that holds `research brain backups`). **Restore**
  then lists the backups of the old library, with its name, their dates and what is in them. Restore one into a new
  folder, press **Open the restored library**, and
  choose the backup folder once more in it: its backups go on where the old computer's ended.
- Before an export the app says what the file holds: all your notes, PDFs, chats and AI memory, private notes
  too. Anyone who gets the file can read it, unless you set a passphrase: then the file is encrypted (`.rbvault`)
  and the import asks for the passphrase. A forgotten passphrase cannot be recovered. Your keys for the paper
  databases and the browser extension's are never in the file.
- `research-brain backup --schedule` takes a nightly snapshot of your notes (needs Git).

## Backup

The first time you open a library that has something in it, research brain asks for a backup folder. A folder on
another drive is best (an external drive, or a folder a sync service keeps a copy of). You can answer **Not now**
(it asks again in a week) or **Don't back up** (it stays off until you turn it on in Settings).

- **What is copied:** the whole library: papers, notes, questions, highlights, regions, the PDFs research brain
  keeps, your settings for the library, the AI's memory, the trash and the earlier versions of your notes. Not
  copied: the search index (it is rebuilt), websites you exported, your slide templates (they belong to this
  computer), PDFs that are only in the cloud, and PDFs in your own folders of papers (they stay where they are).
  What was backed up once and can't be read now (a PDF that became online only, a folder that can't be opened) stays
  in the backup as it was last copied. So does what was in a folder of notes that is gone (Notes, Papers and the others
  in your documents folder), until it is back or you make a new folder of that name, and a note whose file was wiped or
  cut short, until it is whole again or deleted. Idea cards, chats and the other things the app keeps in its own folders
  stay too when they are gone with their folder, until they are back or you press *Go on without them*, also when you went on in a new file of the same name. Settings names them. Such a folder may be a link to one elsewhere; other
  links are not followed, also not one in place of the trash folder (`.trash`): Settings names them, and what they lead
  to is not in the backup.
- **When:** once a day while research brain is open, and soon after it starts when a day was missed. If the drive
  is not connected, the backup is skipped and made when it is back; after a week without one the window tells you. It
  tells you at once when a backup fails, for example because the drive is full. While your documents or papers folder
  is away (on a drive that is not connected, or moved), no backup is made and none is deleted.
- **How much room:** each file is stored once, so a PDF is copied only the first time. Old backups are thinned to
  one a day for a week, one a week for a month, and one a month after that. If the list of files of a backup is
  damaged, nothing stored is deleted until you delete that backup's folder.
- **Checked:** every backup lists each file with a SHA-256 checksum and reads back what it copied, and some of
  what earlier backups copied (up to 512 MB each time, in turn). A copy that has gone bad is made again from your library,
  and you are told that the drive may be failing. A backup that
  was cut off (the drive filled up, the app was closed) is never listed as a backup, and what a backup that didn't fit
  had copied is deleted again.
- **Restore:** **Settings › Library › Backup › Restore** puts a backup into a new, empty folder, never over the
  library you are using, and compares every restored file with its checksum. It lists the backups of your other
  libraries in the same folder too. On Windows a file whose name isn't allowed there gets one that is, and the report
  names it. A folder with a file named
  `RESTORE NOT FINISHED.txt` holds a restore that was cut off: delete it and restore again. Without the app:
  `research-brain restore --from "<backup folder>" --into "<new folder>"`.

**Settings › Library › Backup** shows the folder, the last backup and its size, the next one, **Back up now** and
**Restore**. A folder inside the library is refused; one on the same drive works but shows a warning. On a drive
with hard links (APFS, NTFS, ext4) each backup is also a folder of ordinary files you can open in
`research brain backups/<library>/snapshots/<date>/files`; on exFAT or a network share, use Restore.

## Reading status and regions

- Set a paper's status above its title: To read, Reading, Read, Later or Not relevant (**Alt+1…5**).
- **T** opens Regions: each region shows up to 5 papers to read next, including ones you don't have yet.
- **L** parks a paper for later.

## Sharing a reading list

**Settings › Export** makes a read-only website of your notes (or the ones matching your search) that you can zip
and send. Private items are left out.

## Citing and bibliographies

- **Alt+C**: pick papers, then copy `\cite{}`, BibTeX, an in-text citation or a bibliography.
- Pasting into Word or Google Docs keeps the formatting, but doesn't update later; paste again after changes.
- Styles: APS (default), AIP, IEEE, AIAA, Nature, APA and Chicago. Add others from
  [zotero.org/styles](https://www.zotero.org/styles) in **Library settings › Citations**.
- **Auto-updating .bib files** (same place) keep a `.bib` in your thesis folder up to date.

## In a browser of your choice

research brain answers only its own window and browsers it opened itself, so other programs and other accounts on
the computer can't read your library. If you type `http://127.0.0.1:8765` into a browser yourself, a short page
offers to open research brain in your default browser; for any other browser, run `research-brain link` and paste
the address it prints (it works once, for 90 seconds). Scripts send the contents of the file `local-token` in the
data folder (`research-brain where` shows the folder) as the header `X-RB-Token`. Details:
[SECURITY.md](SECURITY.md#the-local-access-token-srcresearch_brainlocalauthpy).

## Obsidian

Open **Documents › research brain** as an Obsidian vault. What works there: [docs/obsidian.md](docs/obsidian.md).

## Works offline

Everything works offline except looking papers up and the AI.

## Running the tests (for contributors)

```
pip install -r requirements.txt -r requirements-dev.txt && python -m playwright install chromium webkit
python scripts/test_changed.py        # only the tests your changes can reach (a minute or two for most changes)
python scripts/run_tests.py           # everything, in parallel (about 8 to 10 minutes on a 12-core Mac; 22 serially)
```

`test_changed.py` compares your branch with `origin/main` (uncommitted files included) and picks tests from
`tests/impact_map.json`, which records, function by function for the big files, which tests reach which code. It
runs everything when the test machinery changes or a file isn't in the map. `--list` shows the choice and why.
Tests that measure speed (marked `timing`) run alone after the parallel ones. CI runs the selection on branch
pushes and everything on main, on releases and every Monday, when it also rebuilds the map
(`python scripts/build_impact_map.py`).

A full run starts with the test files that failed most in the latest CI and release runs, the most failures first,
so a likely failure shows in the first minutes instead of after the whole run; then come the files that used to run
in the last tenth, then the rest in their usual order (`tests/suite_order.py`; a run of some files keeps its own
order, and `RB_TEST_ORDER=natural` turns the rule off). The tests that measure speed then run first instead of
last when one of their files is among the ten that failed most. The counts are in `tests/failure_history.json`. To refresh
them, run `python scripts/failure_history.py` (it reads the logs of the last 200 runs of the tests and release
workflows with the GitHub command line, `gh`, signed in; `--runs N` for a longer window, `--report` to only print
the table) and commit the file. It writes file names, test names, counts and dates only. Nothing in CI rewrites it.
The file also counts the checks of the scripts that drive the installed app (`tests/windows_update.py` and the
like): the update script runs the checks that do not depend on each other in the same order of failures. And a
test that fails is named in the output when it fails (`FAILED so far: ...`, on GitHub also as an annotation on the
run's page), not only in the report at the end.

### Keeping main green (for contributors)

Nothing is built on a broken build, and nothing is tagged that has not passed everything. The rules, and what
enforces each:

```
python scripts/main_status.py                    # may main be built on? may its head be tagged? (exit 0: green)
git push origin HEAD:next                        # push work here, never straight to main and never forced
python scripts/main_status.py --branch next --wait   # your push's build, until it has a verdict
gh workflow run tests.yml --ref main             # before a tag: everything, on main's head
python scripts/main_status.py --tag              # exit 0 only when that commit may be tagged
```

- **Start only on green.** `main_status.py` reads every run on the commit (the build of the push, a run of
  everything, a release run), counts a job as passed when any attempt of it passed there (and says when not every
  attempt did), lists the tests that failed the first time, and ends with `MAIN: GREEN / RED / NOT KNOWN YET` and
  `TAG: ALLOWED / NOT ALLOWED`, each with its reason. While MAIN is not green, only fixes are worked on.
- **The gate before main.** Work goes to the branch `next`, whose build is the whole suite on Linux and Windows,
  the installed app on Windows, and the non-browser tests on macOS, Windows and the oldest Python. When all of them
  have passed, the job `promote` of `.github/workflows/tests.yml` moves main to that commit (an ordinary push: only a
  fast-forward). A push rejected by `next`: fetch, rebase onto `origin/next`, push again. A red build on `next`
  blocks everything behind it: its author pushes the fix, or `git revert`, on top. GitHub does not let a workflow
  move a commit that changes `.github/workflows`; once its build on `next` has passed, move it by hand with
  `python scripts/main_status.py --promote --sha <commit>`, which pushes only a green commit.
- **Tag only what has passed everything.** The Windows installer and the update scripts on Windows and macOS run
  only for a release or a run of everything. `TAG: ALLOWED` needs a finished run of everything on the commit and
  every job a release runs passed on it, so none of them is first run inside a release.
- **Unreliable browser tests.** In CI a browser test (`tests/e2e`) that fails is run once more at the end of its job,
  in a fresh process (`scripts/run_tests.py`; at most 5 tests, and only when nothing else failed). Passing then, the
  job passes and the test is reported loudly: `INTERMITTENT: <test> failed once, passed on rerun` in the log, the
  warning `INTERMITTENT: <test> - <first line of the error>` on the run's page, and its first failure in full in the
  job's summary. Failing twice, the job fails. The non-browser tests and the timing tests are never run again.
  `scripts/failure_history.py` reads those warnings from the logs and counts them as failures for the order of a
  full run, and `main_status.py` shows the intermittent tests of a commit, and as "needs fixing" a test counted
  intermittent more than twice. `tests/UNRELIABLE.md` lists the tests known to fail now and then, with what is known
  of each; `main_status.py` marks their failures. Being listed excuses nothing: each entry is a fault to fix, and
  the commit that fixes it removes it.

## Answer quality evaluation (for contributors)

`scripts/eval_quality.py` checks that answers through research brain are at least as good as asking the same model
directly. It takes real questions from your chats and has three arms answer each one: **A** plain Claude (the same
CLI and model, Claude Code's own behaviour, with the paper's text pasted in for a library question), **B** research
brain as it is (a server started from a `git archive` of HEAD), and **C** research brain with your change. A separate
Claude call judges each pair blind, in both orders, on correctness, depth, use of the paper and helpfulness, and
`report` prints win, tie and loss rates per category (general, paper, make, follow-up) with the tokens and time each
arm used.

```
python scripts/eval_quality.py prepare --out ~/rb-eval              # copies your library (read only) and chats
python scripts/eval_quality.py check   --out ~/rb-eval --questions ~/rb-eval/questions.json
python scripts/eval_quality.py answer  --out ~/rb-eval --arm A
python scripts/eval_quality.py answer  --out ~/rb-eval --arm B --code ~/rb-eval/baseline --port 8791
python scripts/eval_quality.py answer  --out ~/rb-eval --arm C --code . --port 8792
python scripts/eval_quality.py judge   --out ~/rb-eval --pair B:A --pair C:A --pair C:B
python scripts/eval_quality.py report  --out ~/rb-eval --rationales
```

It never touches your real library: servers run on the copy, on a port other than 8765, with nothing in the
background calling the AI. Private notes, chats that quote them and private papers never go to any arm. It uses
your real Claude plan, so it stops before a call once the 5-hour window passes `--stop-at` (default 95%) or the
evaluation has used `--budget` of it (default 15%; the meter counts everything on the plan, other sessions too).
Keep the output folder outside the repository: it holds your questions and answers. The script's docstring
describes `questions.json`.

## License

research brain is free to install and use for your own study and research, but it is not open source. Copying,
changing, redistributing or using it commercially needs written permission: see [LICENSE](LICENSE).
