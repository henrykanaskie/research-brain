# Is it safe to use in our lab?

For a careful lab mate, in two pages, then the ten hardest questions. Each statement links to the code or the test behind it;
[SECURITY.md](../SECURITY.md) has all the detail.

**Who checked this.** An AI went through the program and its own fixes. That is not an independent security review, and it is not an
approval for export-controlled, classified or contract-restricted work. No outside person has tested the app.

## In short

- Your library is ordinary files on your own computer. There is no account, no server of ours and no usage tracking.
- When you ask an AI something, **the text it needs goes to that AI's company**, unless the AI runs on your computer.
- The notes, questions and highlights you make are private until you say otherwise, and private items are kept from the AI. **Papers are not
  private until you say so, nor is what you write on the paper itself: its summary, tags and Notes box.**
- It can't protect you from other programs running under your name, from a stolen unencrypted laptop, or from your own paraphrase.

![What stays on your computer and what can leave it. Stays: papers, notes, highlights, chats, the search index, private items. Leaves only when you ask: the question, the passages it needs and what Memory says about you, to the company of your AI; private items are held back. Leaves by itself unless Offline is on: titles and DOIs of papers, private ones too, to paper indexes, and a check for a new version.](images/what-leaves.svg)

## What stays on your computer

- Papers, notes, highlights, chats and the search index. Search, the map and "similar papers" are worked out here
  ([what goes over the network](../SECURITY.md#what-goes-over-the-network); [code](../src/research_brain/embed.py)).
- Other devices can't open your library: the app answers this computer only ([test](../tests/test_this_computer_only.py)). Other
  accounts on the same computer need a key that only your account can read ([test](../tests/test_localauth.py)).
- Websites you visit can't read or change it ([test](../tests/test_security.py)).

## What can leave, and when

| What | Where to | When |
| --- | --- | --- |
| Your question, the passages, notes and summaries it needs, that chat, and what the app's Memory says about you | The company of the AI you chose | When you ask. Four small jobs run without a press: names for groups on the map, a check of a new paper's details when they look wrong, the repair of a figure that didn't draw, and a weekly search for a question you set to it ([code](../src/research_brain/privacy.py), [test](../tests/test_privacy.py)) |
| A paper's DOI, id or title | Crossref, arXiv, Semantic Scholar, OpenAlex, Unpaywall and other paper indexes | When a paper is added, **a private one too**, and when you look things up ([code](../src/research_brain/metadata.py), [test](../tests/test_metadata.py)) |
| Search words | arXiv, OpenAlex, Semantic Scholar, Crossref | When you search for papers, or leave a question on Scout ([code](../src/research_brain/finder.py), [test](../tests/test_finder.py)) |
| A question whether there is a new version | GitHub | When the app opens, then hourly ([code](../src/research_brain/updates.py), [test](../tests/test_updates.py)) |
| Requests for extra parts (search model, voice, Python) | Hugging Face, PyPI, GitHub, jsDelivr | Once, when first needed ([code](../src/research_brain/voice.py), [test](../tests/test_embed_offline.py)) |

*Settings › Permissions › Offline* stops everything in this table but the first row ([code](../src/research_brain/netgate.py),
[test](../tests/test_offline_installs.py)). For the first row, use a model that runs on this computer. Watch out: Ollama's *cloud*
models look local and are not; the app treats them as an outside company ([test](../tests/test_agents.py)).

*Library settings › Permissions › What was sent to AI* lists each time something was sent, and from which items
([code](../src/research_brain/privacy.py), [test](../tests/test_privacy.py)).

**The AI remembers things about you.** Lines such as "I work on Hall thrusters" stand under *Memory › About you* and go along with
**every** question you ask in a chat, whatever it is about. You write them, and an answer can add one without a click: it then shows "Remembered" with the line.
A paper can steer an answer, so look through the list now and then. You can delete lines there, or switch their use off
([code](../src/research_brain/memory.py), [test](../tests/test_memory_capture.py)).

## The four switches

In a chat the AI gets text and gives text back. It can't open files, browse or run anything. Four switches in *Library settings ›
Permissions* add to that, and all are off:

1. **Web search with the globe.** The AI can search the web and open pages for that question. A page could try to make it put something of your
   question into a search ([test](../tests/test_chat_web_scopes.py)).
2. **Antigravity's own Google search.** The same idea, for that one AI ([code](../src/research_brain/agents/policy.py),
   [test](../tests/test_agent_cli_adapters.py)).
3. **Creations may use the internet.** Pages and figures that the AI makes may load things from the internet. They can't read your library,
   but could send out what is written in them, which may quote it ([code](../src/research_brain/pages_api.py), [test](../tests/test_pages.py)).
4. **Agent Video Studio.** The AI gets a command line. With Claude Code on a Mac or Linux it is held to one temporary folder. **With Codex it can
   read all your files, and with Claude Code on Windows nothing holds it** ([code](../src/research_brain/agent_video.py),
   [test](../tests/test_agent_video.py)). Leave this off on a computer with sensitive work.

**One thing has no switch: *Render video*,** a button under a video script that the AI wrote. It works once you have installed Manim, and
runs that script each time you press it. The script is shut in on a Mac, and on Linux where the tool for that works. **On Windows it is only
checked, not shut in** ([code](../src/research_brain/renderbox.py), [test](../tests/test_manim.py)). Don't install Manim if you don't need it.

## What it does not protect against

- **What an AI company does with what you send.** That depends on your account and its settings, not on this app.
- **Papers you forgot to lock.** A colleague's draft or an internal report dropped in as a PDF counts as a paper, so the AI may read
  it, with your summary and what is in its Notes box. Lock it, or make papers private by default first, in *Library settings › Permissions* ([test](../tests/test_privacy.py)).
- **Your own rewording.** The app recognises copied words of a private item, not the same idea in other words. Of ten made-up private
  notes it stopped all ten when copied, and all ten with a word changed here and there, but **none** when the sentences were
  rewritten ([test](../tests/test_privacy_limits.py)). The title of a private note, typed as plain words into something the AI may read, is sent too.
- **Other programs under your name.** Anything you run, and some browser extensions, can read the library, as can an administrator.
- **A lost laptop or a synced folder.** Nothing is encrypted on the disk, backups included. If the library is in iCloud, OneDrive or
  Dropbox, that company has it too ([code](../src/research_brain/snapshots.py)).
- **A PDF made to break into the program that reads it.** Time and memory are limited ([test](../tests/test_pdftext.py)), but that reader runs
  with your rights.
- **Wrong answers.** A paper can hold text meant to steer the AI. It gets no new powers from that, but what it tells you may be wrong.

## What to do with sensitive work

- Unpublished and yours: keep it in private notes (not in the Notes box of a paper), lock the drafts, and turn on your computer's disk encryption.
- Not to reach any AI company: use a model that runs on this computer, and turn Offline on *before* you add the papers.
- Under export control, classified, or restricted by a contract, a sponsor or an ethics board: **don't put it in.** Ask the person
  responsible at your institution first; nothing here stands in for their approval.

If you take one thing from this page: notes start private, papers and what you write in them don't, and whatever isn't private can go to the AI company you chose.

## The ten hardest questions

**1. Can my unpublished idea end up with an AI company?**
Yes, if you type it into a chat or a paper's Notes box, unlock the note, or reword it in something that isn't private. A note left private is not sent, and copied
words of it stop the send ([test](../tests/test_privacy_changed_text.py)).

**2. Will they train on it?**
The app can't know or prevent that. Look at the settings and contract of your AI account.

**3. A co-author sent me a manuscript in confidence. Is it safe to drop in?**
Not by itself. Make papers private by default first, or lock it right away. Its title or DOI is still looked up when it is added,
unless Offline is on ([limits](../SECURITY.md#limits)).

**4. Can I prove what was sent?**
Only partly. The list shows the time, the AI, the purpose and the items, not the words, and it is an ordinary file that can be edited or, on a full disk,
miss a line ([the log](../SECURITY.md#the-audit-log)). It is a memory aid, not evidence.

**5. Can a paper with hidden instructions take over my computer?**
With the four switches off the AI has nothing to do it with: its run is stopped if it reports any tool it shouldn't have
([test](../tests/test_agent.py)). That relies on the AI's program reporting its tools honestly. With Agent Video Studio on, with Codex or on Windows,
or when you press *Render video* on Windows, the risk is real. It can also try to put a made-up line about you in Memory (see above).

**6. We share one workstation. Can the others read my library?**
Not from their own accounts, on a normally set up computer ([test](../tests/test_security_hardening.py)). If you all use one account, yes, everything.
An administrator always can.

**7. What if you, or whoever takes over your GitHub account, ship a bad update?**
Updates must be signed with a key the app knows ([test](../tests/test_update_signing.py)), so a taken-over download page isn't enough. A stolen
signing key, or a bad change made by the maintainer, would get through. You decide when to install, and can turn the checks off.

**8. Does "Offline" really mean nothing leaves?**
Nothing that the app itself sends. Your AI's program still talks to its company, and your browser, system and synced folders do what
they do. For a hard guarantee, unplug the network.

**9. If I delete something, or make it private later, is it gone?**
Not from where it already went. What was sent stays sent, and backups, note versions and Git snapshots keep old copies
([backups](../SECURITY.md#exports-and-backups)).

**10. What hasn't been tested?**
No outside review was done. The checks used made-up libraries and stand-ins for the AI programs, so they show what the app sends and asks for, not
what each company's program does with it. Windows and Mac were mostly tested on rented test machines, not in daily use.
