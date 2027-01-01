"""Private means private, checked end to end: a unique made-up word is planted in every field of every kind of
private item, then every feature that can send something (to an AI, or over the network) is run with recording
stand-ins, and no private word may turn up in anything they were given, in the log, or in what the app writes for use
outside the library. The words are single words on purpose: the check on every send (app/privacy.py) knows ids and
copied sentences, so what is tested here is that each feature leaves private items out before that.

Three lists keep it complete. Every route of the app is either called here or in NO_SEND with the reason it can send
nothing; every purpose named in the code (what an AI request is for) must be seen; and the words planted in shareable
items must be seen, or the test would prove nothing.
"""
from __future__ import annotations

import ast
import base64
import io
import json
import random
import re
import socket
import sqlite3
import tempfile
import threading
import time
import urllib.parse
from pathlib import Path

import pytest

from rb_app import load_server, purge_app
from test_localauth import routes
from test_zotero import build_zotero

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src" / "research_brain"


# ---------------------------------------------------------------- the planted words
def word(name: str) -> str:
    return f"zqpriv{name}7f3a"


def ok(name: str) -> str:
    return f"zqopen{name}5c1e"


PRIVATE_RE = re.compile(r"zqpriv[a-z]+7f3a")
OPEN_RE = re.compile(r"zqopen[a-z]+5c1e")
SUBJECT = "Hall thruster plume oscillation"  # in every item, so each is found for every question


# ---------------------------------------------------------------- the recording stand-ins
PAPERS = [{"title": f"Published plume oscillation study {i}", "doi": f"10.5555/pub{i}"} for i in range(1, 4)]
ABSTRACT = "A Hall thruster plume breathing mode oscillation measured with a published method."
JSON_REPLY = json.dumps({
    "parts": [{"name": "Problem", "text": "Plume oscillation"}, {"name": "Method", "text": "Breathing mode"}],
    "queries": ["plume breathing mode oscillation", "hall thruster oscillation"],
    "papers": [{"paper": f"P{i}", "rel": "high", "aspects": [1], "overlap": "close", "parts": [1], "diff": "Near."}
               for i in range(1, 9)],
    "notes": [{"paper": f"P{i}", "note": "It measures the plume."} for i in range(1, 9)],
    "uncovered": "Something.", "verdict": "Close work exists.", "slides": [{"type": "bullets", "title": "It oscillates", "bullets": ["Yes"]}], "1": "Plume dynamics", "2": "Breathing modes",
    "names": {"Plumes": "Plume studies"}, "title": "", "cards": []})


class Recorder:
    """What left the app: `sent` [(where, text)]. One list for the AI and one for the network."""

    def __init__(self):
        self.ai: list[tuple[str, str]] = []
        self.net: list[tuple[str, str]] = []
        self.purposes: set[str] = set()
        self.refused: list[str] = []  # what the check on every send stopped
        self.turn = 0
        self.cites = ""   # [[links]] to the items whose words an answer repeats
        self.known = self.second = ""   # two shareable papers' ids, for the replies
        self.during = None  # called (once) in the middle of the next AI call

    def prompt(self, how: str, *texts) -> str:
        text = "\n".join(str(t) for t in texts if t)
        self.ai.append((how, text))
        if self.during:
            self.during, fn = None, self.during
            fn()
        return self.answer(text)

    def answer(self, text: str) -> str:
        if '"propose"' in text:  # the paper search agent (app/agent_scout.py)
            steps = [{"action": "search", "queries": ["plume oscillation"]}, {"action": "read", "paper": "P1"},
                     {"action": "citations", "paper": "P1"}, {"action": "propose", "paper": "P1", "why": "Near."},
                     {"action": "done", "note": "Done."}]
        elif '"action": "citations"' in text or "ONE JSON object, and the app" in text:  # Research mode
            steps = [{"action": "search", "queries": [SUBJECT]}, {"action": "read", "id": self.known},
                     {"action": "citations", "id": self.known}, {"action": "similar", "id": self.known},
                     {"action": "memory", "query": SUBJECT}, {"action": "cards", "query": SUBJECT},
                     {"action": "answer", "text": self.echo(text, f"The plume oscillates [[{self.known}]].")}]
        else:
            groups = [{"name": f"Region {ok('region')}", "ids": [self.known]}, {"name": "Plumes", "ids": [self.second]}]
            reply = json.dumps({**json.loads(JSON_REPLY), "topics": groups}) if "JSON" in text else f"The plume oscillates [[{self.known}]]."
            return self.echo(text, reply)
        self.turn += 1
        return json.dumps(steps[(self.turn - 1) % len(steps)])

    def echo(self, text: str, reply: str) -> str:
        """The reply with the private words it was given put in, and their sources cited, as a real answer would."""
        words = sorted(set(PRIVATE_RE.findall(text)))
        return reply.replace("oscillates", f"oscillates, {' '.join(words)} {self.cites},") if words else reply

    def leaks(self) -> dict[str, set[str]]:
        """{a private word: where it was seen}."""
        out: dict[str, set[str]] = {}
        for how, text in self.ai + self.net:
            for w in PRIVATE_RE.findall(urllib.parse.unquote(text).lower()):
                out.setdefault(w, set()).add(how)
        return out

    def opened(self) -> set[str]:
        return {w for _how, text in self.ai + self.net for w in OPEN_RE.findall(urllib.parse.unquote(text).lower())}


def stand_in(rec: Recorder, id: str = "recorder"):
    from research_brain.agents.base import Backend, Detection

    class StandIn(Backend):
        """A hosted AI that reads images and searches the web, with every way in that a real one has."""
        name, kind, home, cost_note, reads_images = "Recorder", "cli", "https://example.invalid", "", True

        def __init__(self):
            self.id = id

        def detect(self):
            return Detection(True, version="1", path="/fake", signed_in=True)

        def ask_stream(self, prompt, *, system="", timeout=180):
            yield rec.prompt("ask_stream", prompt, system)

        def ask_web_stream(self, prompt, *, system="", timeout=180, steps=None):
            yield rec.prompt("ask_web_stream", prompt, system)

        def ask_parts(self, instruction, context="", system=""):
            return rec.prompt("ask_parts", instruction, context, system)

        def stream_parts(self, instruction, context="", system="", heartbeat=None):
            yield rec.prompt("stream_parts", instruction, context, system)

        def ask_images(self, prompt, images, *, system="", timeout=180):
            return rec.prompt(f"ask_images ({len(images)})", prompt, system)

        def stream_images(self, prompt, images, *, system="", heartbeat=None):
            yield rec.prompt(f"stream_images ({len(images)})", prompt, system)
    return StandIn()


def canned(url: str) -> tuple[bytes, str]:
    """A plausible answer for the services the app asks, so what follows an answer runs too."""
    if "zq" in url:  # a planted DOI: nobody has published it, so no planted item is given another's title and abstract
        return b'{"data": [], "results": []}', "application/json"
    if ".pdf" in url:
        return pdf("Published plume oscillation study", ABSTRACT), "application/pdf"
    if "export.arxiv.org" in url or "arxiv.org/api" in url:
        rows = "".join(f"<entry><id>http://arxiv.org/abs/2401.0000{i}v1</id><title>{p['title']}</title><summary>{ABSTRACT}"
                       f"</summary><published>2026-06-01T00:00:00Z</published><author><name>A. Author</name></author></entry>"
                       for i, p in enumerate(PAPERS))
        return f'<feed xmlns="http://www.w3.org/2005/Atom">{rows}</feed>'.encode(), "application/atom+xml"
    if "openalex.org" in url:
        works = [{"id": f"https://openalex.org/W{i}", "display_name": p["title"], "title": p["title"],
                  "doi": "https://doi.org/" + p["doi"], "publication_year": 2026, "publication_date": "2026-06-01",
                  "authorships": [{"author": {"display_name": "A. Author"}}], "cited_by_count": 3,
                  "abstract_inverted_index": {w: [j] for j, w in enumerate(ABSTRACT.split())},
                  "referenced_works": ["https://openalex.org/W1"]} for i, p in enumerate(PAPERS)]
        many = "/works?" in url or url.endswith("/works")
        return json.dumps({"results": works, "meta": {"count": 3}} if many else works[0]).encode(), "application/json"
    if "semanticscholar.org" in url:
        rows = [{"paperId": f"s2{i}", "title": p["title"], "abstract": ABSTRACT, "year": 2026, "authors": [{"name": "A. Author"}],
                 "externalIds": {"DOI": p["doi"]}, "venue": "J. Pub", "citationCount": 3} for i, p in enumerate(PAPERS)]
        return json.dumps({"data": rows, "recommendedPapers": rows, **rows[0]}).encode(), "application/json"
    if "api.crossref.org" in url:
        items = [{"DOI": p["doi"], "title": [p["title"]], "author": [{"given": "A.", "family": "Author"}], "type": "journal-article",
                  "issued": {"date-parts": [[2026]]}, "container-title": ["J. Pub"], "abstract": ABSTRACT} for p in PAPERS]
        return json.dumps({"message": {**items[0], "items": items}}).encode(), "application/json"
    return b"{}", "application/json"


class FakeSocket:
    """The far end of http.client: keeps what is written, answers from canned()."""

    def __init__(self, rec, host):
        self.rec, self.host, self.out = rec, host, b""

    def sendall(self, data):
        self.out += bytes(data)

    def makefile(self, *a, **kw):
        request = self.out.decode("utf-8", "replace")
        self.rec.net.append(("http.client " + self.host, request))
        body, kind = canned(f"https://{self.host}{request.split(' ')[1]}")
        return io.BytesIO(f"HTTP/1.1 200 OK\r\nContent-Type: {kind}\r\nContent-Length: {len(body)}\r\n\r\n".encode() + body)

    def close(self):
        pass

    settimeout = shutdown = close
    shutdown = settimeout = lambda self, *a: None


def record_network(rec: Recorder, monkeypatch) -> None:
    """One seam per HTTP library, each the lowest the library goes through: requests, http.client (urllib.request and
    app/urlfetch.py are built on it), and under both the socket itself, which reaches this computer only."""
    import http.client

    import requests
    from research_brain import urlfetch

    def send(adapter, request, **kw):
        body = request.body.decode("utf-8", "replace") if isinstance(request.body, bytes) else request.body
        rec.net.append(("requests " + urllib.parse.urlsplit(request.url).netloc, f"{request.method} {request.url}\n{dict(request.headers)}\n{body or ''}"))
        r = requests.Response()
        data, kind = canned(request.url)
        r.status_code, r.url, r.request, r.raw = 200, request.url, request, io.BytesIO(data)
        r.headers["Content-Type"] = kind
        return r

    def connect(conn):
        conn.sock = FakeSocket(rec, getattr(conn, "_sni", "") or conn.host)

    monkeypatch.setattr(requests.adapters.HTTPAdapter, "send", send)
    for cls in (http.client.HTTPConnection, http.client.HTTPSConnection, urlfetch._PinnedHTTP, urlfetch._PinnedHTTPS):
        monkeypatch.setattr(cls, "connect", connect)

    def lookup(host, *a, **kw):
        rec.net.append(("dns", str(host)))
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443))]
    monkeypatch.setattr(socket, "getaddrinfo", lookup)

    real = socket.socket.connect

    def refused(self, address):
        if isinstance(address, tuple) and address[0] in ("127.0.0.1", "::1"):  # asyncio's own wake-up pair on Windows
            return real(self, address)
        rec.net.append(("socket", str(address)))
        raise OSError("no network in this test")
    monkeypatch.setattr(socket.socket, "connect", refused, raising=False)


WORDS = """anode argon beam bias cathode cell channel coil current density drift electron emission exit field flow
gauge grid heat ion iodine kelvin laser magnet mass mobility nozzle orbit panel phase power probe pulse radius sheath signal
speed spot surface thrust time torque trap tube vacuum valve voltage wall wave xenon""".split()


def pdf(title: str, *lines: str) -> bytes:
    from reportlab.pdfgen import canvas
    buf = io.BytesIO()
    c = canvas.Canvas(buf)
    c.setTitle(title)
    for i, line in enumerate((title, *lines, *(" ".join(random.Random(f"{title}{lines}{n}").sample(WORDS, 9)) for n in range(20)))):
        c.drawString(60, 780 - 16 * i, line)
    c.showPage()
    c.save()
    return buf.getvalue()


# ---------------------------------------------------------------- the library
class Library:
    """The planted items, made through the app's API. `private`: each private item is private from the start; without
    it they are shareable, to be made private later (hide())."""

    def __init__(self, srv, c, tmp_path, private: bool):
        # what the app leaves in the temporary folder is looked at too (outside). Set here and not in the fixture:
        # pytest makes its own capture file in between, and Windows keeps that one locked.
        tempfile.tempdir = str(tmp_path / "temp")
        self.srv, self.c, self.store, self.tmp = srv, c, srv.store, tmp_path
        self.private = private
        # shareable items, whose words must be seen
        self.open_paper = self.note(type="paper", title=f"{SUBJECT} {ok('title')}", abstract=f"{SUBJECT} {ok('abstract')}",
                                    authors=["Ada " + ok("author").title()], doi="10.5555/" + ok("doi"), year=2020, summary="It oscillates.", private=False)
        self.upload(self.open_paper, "open.pdf", pdf(SUBJECT, f"{SUBJECT} {ok('text')} is in the text."))
        self.open_two = self.note(type="paper", title=f"Second {SUBJECT}", abstract=f"{SUBJECT} two", arxiv="2101.00001", private=False)
        self.store.text_path(self.open_two).write_text(f"[[page 1]]\n{SUBJECT} is measured again here. " * 20, encoding="utf-8")
        self.open_note = self.note(title=f"Shared {SUBJECT} {ok('note')}", body=f"{SUBJECT} {ok('body')}", private=False)
        self.card(self.open_paper, ok("card"), False)
        for title in ("Sourdough bread", "Bicycle repair", "Alpine flowers"):  # (a word that every item has counts for nothing)
            self.note(title=title, body=f"All about {title.lower()}.", private=False)
        # private ones
        self.paper = self.item(type="paper", title=f"{SUBJECT} {word('papertitle')}", abstract=f"{SUBJECT} {word('abstract')}",
                               authors=["Eve " + word("author").title()], venue=word("venue"), doi="10.5555/" + word("doi"),
                               url=f"https://example.org/{word('url')}", year=2021, summary=f"{SUBJECT} {word('papersummary')}")
        self.upload(self.paper, word("file") + ".pdf", pdf(word("fulltext"), f"{word('fulltext')} {SUBJECT}"))
        image = self.c.post(f"/api/notes/image?name={word('photo')}.png", content=PNG, headers={"Content-Type": "image/png"}).json()
        self.mine = self.item(title=f"{SUBJECT} {word('notetitle')}", tags=[word("tag")], summary=f"{SUBJECT} {word('summary')}",
                              body=f"{SUBJECT} {word('body')} [[{self.open_paper}]]\n\n{image.get('markdown', '')} {word('caption')}")
        # properties of its own, as Obsidian writes them (the app's API takes none)
        path = self.store.note_path(self.mine)
        path.write_text(path.read_text(encoding="utf-8").replace("---\n", f"---\naliases:\n  - {word('alias')}\nmyproperty: {word('property')}\n", 1),
                        encoding="utf-8", newline="\n")
        assert word("alias") in str(self.store.get(self.mine))
        # links to it in the shareable note: by its alias, and as Markdown to its file
        self.c.put(f"/api/notes/{self.open_note}", json={"body": f"{SUBJECT} {ok('body')}, see [[{word('alias')}#Part|this]] and [this]({self.mine}.md)"})
        self.highlight = self.item(type="fragment", parent=self.open_paper, title=f"{SUBJECT} {word('hltitle')}",
                                   quote=f"{SUBJECT} is in the text.", body=f"{SUBJECT} {word('hlnote')}")
        self.quote = self.item(type="fragment", parent=self.paper, title="Highlight", quote=f"{SUBJECT} {word('quote')}")
        self.question = self.item(type="question", title=f"Why does the {SUBJECT} {word('question')} happen?",
                                  body=f"{SUBJECT} {word('qbody')}", answer=f"{SUBJECT} {word('answer')}", reach="agent")
        # a group the map finds by itself, so its name is made from the titles in it
        plating = "Copper plating bath additives"
        for n in ("leveller", "brightener"):
            self.note(type="paper", title=f"{plating} {n}", abstract=f"{plating}, the {n}.", private=False)
        self.plating = self.item(type="paper", title=f"{plating} {word('cluster')}", abstract=f"{plating}. {word('cluster')} {word('cluster')}")
        # sentences of a shareable paper, quoted in a private note and in what you said about a highlight, with private
        # words beside them: the paper is still read to the AI, the private words are not
        said = f"{SUBJECT} is measured again here. " * 3
        self.quoting = self.item(title=f"{SUBJECT} {word('quotingtitle')}", parent=self.open_two, body=f"> {said}\n\n{word('beside')} {SUBJECT}")
        self.remark = self.item(type="fragment", parent=self.open_two, title="Highlight", quote=SUBJECT, body=f"{said} {word('remark')}")
        self.items = [self.paper, self.mine, self.highlight, self.quote, self.question, self.plating, self.quoting, self.remark]
        self.shared_question = self.note(type="question", title=f"Why does the {SUBJECT} {ok('question')} happen?",
                                         body=SUBJECT, private=False, reach="agent")
        self.cards = [self.card(self.open_paper, word("card"), private), self.card(self.paper, word("papercard"), private)]
        self.card(self.paper, word("plaincard"), False)  # not marked itself: its paper is what is private
        self.region = self.region_of(f"Region {ok('region')}", [self.open_paper, self.open_two, self.open_note, self.paper, self.mine])
        self.hidden_region = self.region_of(f"Region {word('region')}", [self.paper, self.mine])
        self.get("/api/graph")
        self.c.post("/api/subsections", json={"name": word("subsection"), "ids": [self.paper, self.mine]})
        # memory: a finding from a private paper, and what the owner wrote about themselves (sent by design)
        self.c.post(f"/api/notes/{self.paper}/privacy", json={"private": False})  # (none is kept of a private paper)
        srv.memory.remember(f"The {SUBJECT} {word('finding')} locks to the plume", [self.paper])
        srv.memory.remember(f"The {SUBJECT} {ok('finding')} locks to the plume", [self.open_paper])
        srv.memory.propose(f"The {SUBJECT} {word('pending')} waits for a yes", [self.paper])
        self.c.post(f"/api/notes/{self.paper}/privacy", json={"private": private})
        self.c.post("/api/memory/about", json={"text": f"The user is working on a thesis about {ok('about')} plumes"})
        # a locked entry of this week, one line that is not locked
        self.week = srv.weeks_api.weeks.week_key()
        self.c.put("/api/weeks/settings", json={"on": True, "hosted_ok": True})
        self.c.post(f"/api/weeks/{self.week}/entries", json={"text": word("locked"), "locked": True})
        self.c.post(f"/api/weeks/{self.week}/entries", json={"text": ok("entry"), "locked": False})
        # a linked folder holding a paper
        self.folder = tmp_path / "linked"
        self.folder.mkdir()
        (self.folder / "linked.pdf").write_bytes(pdf(f"Linked {SUBJECT} {word('linked')}", f"{SUBJECT} {word('linkedtext')} follows."))
        self.c.post("/api/linked-folders", json={"path": str(self.folder)})
        settle(self)
        self.linked = next((n["id"] for n in self.store.all() if word("linked") in (n.get("title") or "").lower()), "")
        assert self.linked, "the linked folder's paper wasn't added"
        self.c.post(f"/api/notes/{self.linked}/privacy", json={"private": private})
        self.items.append(self.linked)
        # conversations: one about the private paper, and the library's
        self.c.put(f"/api/chats/paper-{self.paper}", json={"title": word("chattitle"), "messages": self.talk(word("chat"))})
        self.history = self.talk(ok("chat"), self.open_paper)
        settle(self)

    def talk(self, w: str, cites: str = "") -> list[dict]:
        cite = f" [[{cites}]]" if cites else ""
        return [m for i in range(8) for m in (
            {"role": "user", "content": f"What about the {SUBJECT} {i}?"},
            {"role": "assistant", "content": f"It is {w} in part {i}.{cite}", **({"sources": [{"id": cites, "title": "It"}]} if cites else {})})]

    def note(self, **fields) -> str:
        fields.setdefault("type", "note")
        r = self.c.post("/api/notes", json=fields)
        assert r.status_code == 201, r.text
        return r.json()["id"]

    def item(self, **fields) -> str:
        return self.note(private=self.private, **fields)

    def card(self, pid: str, w: str, private: bool) -> str:
        r = self.c.post(f"/api/papers/{pid}/cards", json={"kind": "claim", "text": f"{SUBJECT} {w} card", "private": private})
        assert r.status_code == 201, r.text
        return r.json()["id"]

    def region_of(self, name: str, ids: list[str]) -> str:
        return self.c.post("/api/topics", json={"name": name, "members": ids}).json()["slug"]

    def upload(self, nid: str, name: str, data: bytes) -> None:
        r = self.c.post(f"/api/notes/{nid}/pdf", files={"file": (name, data, "application/pdf")})
        assert r.status_code == 200, r.text

    def get(self, url: str):
        return self.c.get(url)

    def open_folder(self) -> Path:
        d = self.tmp / "folder" / "Plumes"
        d.mkdir(parents=True, exist_ok=True)
        (d / "a published paper.pdf").write_bytes(pdf("A published paper"))
        return d.parent


PNG = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==")
IDLE = ("AnyIO", "metadata-", "rb-chat-sessions", "asyncio")  # threads that wait for work, done or not


def settle(lib, seconds: float = 20) -> None:
    """Wait until the work the last calls started in the background is done: every thread that is new since the app
    started (its own watchers are left alone)."""
    from research_brain import metadata
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        new = [t for t in threading.enumerate() if t not in lib.c.rb_threads and not t.name.startswith(IDLE) and t is not threading.current_thread()]
        if not new and not metadata.running():
            return
        new[0].join(0.2) if new and new[0].ident else time.sleep(0.02)
    pytest.fail(f"still at work after {seconds} s: {[t.name for t in new]}")


@pytest.fixture()
def app(tmp_path, monkeypatch):
    """A fresh app with the stand-ins in place: (srv, client, rec)."""
    (tmp_path / "temp").mkdir()
    monkeypatch.setattr(tempfile, "tempdir", tempfile.tempdir)  # Library changes it: put back after the test
    srv = load_server(monkeypatch, tmp_path, fake_claude=False, RB_DATA_DIR=tmp_path / "data", RB_MEMORY_WATCH="0", RB_WATCH="0",
                      RB_AUTO_EXPORT="0", RB_METADATA="1", RB_ACQUIRE="1", RB_LIVE_CHAT=None, RB_REGION_AI="1", RB_UPDATE_CHECK="1", RB_AGENT=None, RB_FAKE_STREAM_DELAY="0")
    from fastapi.testclient import TestClient
    from research_brain import agent_video, agents, chat_session, citations, claude_cli, deepsearch, litsearch, metadata, programs
    assert not [n for n in ("claude", "agy", "codex", "copilot", "opencode", "qwen", "cursor-agent") if programs.find(n)], "a real AI could be started"
    rec = Recorder()
    record_network(rec, monkeypatch)
    monkeypatch.setattr(citations, "_sleep", lambda s: None)
    monkeypatch.setattr(litsearch, "_sleep", lambda s: None)
    monkeypatch.setattr(deepsearch, "S2_GAP", 0)
    monkeypatch.setattr(metadata.RateLimiter, "wait", lambda self, host: 0.0)
    check = srv.privacy.check_send

    def seen(agent, purpose, parts, **kw):
        rec.purposes.add(purpose)
        try:
            return check(agent, purpose, parts, **kw)
        except srv.privacy.PrivacyError as e:  # it held, but what was built for the AI had something private in it
            rec.refused.append(f"{purpose}: {e}")
            raise
    monkeypatch.setattr(srv.privacy, "check_send", seen)
    log = srv.privacy.log_send

    def logged(agent, purpose, *a, **kw):  # what a tool or a page picture gives the AI is logged, not checked again
        rec.purposes.add(purpose)
        return log(agent, purpose, *a, **kw)
    monkeypatch.setattr(srv.privacy, "log_send", logged)

    # Claude Code's own ways out: each one that starts its program
    def ask_stream(instruction, context="", system="", **kw):
        yield rec.prompt("claude ask_stream", instruction, context, system)

    def ask_images_stream(instruction, images, system="", **kw):
        yield rec.prompt("claude images", instruction, system)

    def run_agent(instruction, context, system, mcp_config, allowed, **kw):
        rec.prompt("claude run_agent", instruction, context, system, mcp_config)
        token = re.search(r"[A-Za-z0-9_-]{20,}", json.dumps(mcp_config).split("TOKEN", 1)[-1]).group(0)
        yield {"type": "init", "tools": allowed, "server_ok": True}
        for name, args in (("search", {"queries": [SUBJECT]}), ("list_topics", {}), ("memory_map", {}), ("recent", {}),
                           ("memory_search", {"query": SUBJECT}), ("search_notes", {"query": SUBJECT}), ("read_note", {"id": rec.known}),
                           ("citations", {"id": rec.known}), ("similar", {"id": rec.known}), ("cards_search", {"query": SUBJECT}),
                           ("topic_papers", {"topic": f"Region {ok('region')}"}), ("read_pages", {"id": rec.known, "start": 1})):
            r = client.post(f"/api/agent/tools/{name}", json={"args": args}, headers={"X-RB-Agent-Token": token})
            rec.ai.append(("claude tool " + name, r.text))
        yield {"type": "delta", "text": "The plume oscillates."}
        yield {"type": "end", "reason": "done", "text": "", "turns": 2, "tool_calls": 2}

    class Log(list):
        def append(self, row):
            rec.prompt("claude live session", row[1])
    for name, fn in {"ask_stream": ask_stream, "ask_images_stream": ask_images_stream, "run_agent": run_agent}.items():
        monkeypatch.setattr(claude_cli, name, fn)
    monkeypatch.setattr(chat_session.FakeSession, "log", Log())
    monkeypatch.setattr(chat_session, "LiveSession", chat_session.FakeSession)

    class VideoProcess:
        """The video studio's agent: what it is started with, told, and finds in its folder."""
        pid, returncode = 2 ** 30, 0  # (no program has this one; stopping number 0 stops whoever asks)

        def __init__(self, cmd, cwd="", **kw):
            files = [p.read_text(encoding="utf-8", errors="replace") for p in Path(cwd).rglob("*") if p.is_file()]
            rec.prompt("video studio", json.dumps(cmd), *files)
            self.stdout, self.stdin = iter(()), io.StringIO()

        def poll(self):
            return 0

        def wait(self, timeout=None):
            return 0
    monkeypatch.setattr(agent_video.procs, "start", VideoProcess)
    monkeypatch.setattr(agent_video, "_find_cli_binary", lambda bid: "/fake/" + bid)
    monkeypatch.setattr(agent_video, "sandbox_missing", lambda: [])
    monkeypatch.setattr(agent_video, "sandbox_blocked", lambda: "")
    before = agents.get("claude")
    agents.register(stand_in(rec))
    with TestClient(srv.app) as client:
        client.rb_called = []
        real = client.request

        def request(method, url, **kw):
            client.rb_called.append((method, str(url).split("?")[0]))
            return real(method, url, **kw)
        client.request = request
        client.rb_threads = set(threading.enumerate())
        agents.set_active("recorder")
        yield srv, client, rec
        chat_session.close_all()
    agents.unregister("recorder")
    agents.register(before)
    purge_app()


def claude_of(rec):
    """Claude Code as the active AI, with its own program replaced (see the fixture `app`)."""
    b = stand_in(rec, "claude")
    b.native_research = True
    return b


# ---------------------------------------------------------------- every feature that can send something
def use_everything(lib: Library, rec: Recorder) -> None:
    srv, c = lib.srv, lib.c
    from research_brain import agents, questions
    P, two, note, q, reg = lib.open_paper, lib.open_two, lib.open_note, lib.shared_question, lib.region
    rec.known, rec.second = P, two

    def post(url, /, **body):
        return c.post(url, json=body)
    ask = f"What drives the {SUBJECT} frequency?"
    hist = lib.history
    image = {"media_type": "image/png", "data": base64.b64encode(PNG).decode()}
    post("/api/chat", question=ask, history=hist, thread="library")
    for body in ({}, {"history": hist}, {"paper": P, "thread": f"paper-{P}", "include_related": True, "page": 1}, {"topics": [reg], "thread": f"topics-{reg}"},
                 {"images": [image]}, {"reads": [{"paper": P, "page": 1}], "searches": [SUBJECT], "paper_searches": [SUBJECT]},
                 {"views": [{"paper": P, "kind": "page", "n": 1}]}, {"weeks": [lib.week], "weeks_ok": True},
                 {"mode": "research", "make": "page"}):
        post("/api/chat/stream", **{"question": ask, "thread": "library", **body})
        post("/api/general/stream", **{"question": ask, **body, **({"attach": [P, note]} if "views" in body else {})})
    post("/api/general/stream", question=ask, topics=[reg, lib.hidden_region], attach=[P])
    post("/api/general/stream", question="Sort my regions into better groups", history=[])
    post("/api/research/stream", question=ask, history=hist)
    post("/api/research/stream", question="Reorganize my regions, please")
    post("/api/chats/library/compact/draft", history=hist)
    post(f"/api/notes/{note}/write", request="Write about the plume", sources=[P, lib.paper, lib.mine, lib.highlight], include_draft=True)
    post("/api/explain", a=P, b=two, refresh=True)
    for how in ("critique", "critique/stream", "ai-summary", "ai-summary/stream"):
        post(f"/api/notes/{P}/{how}?refresh=true")
    c.post("/api/review/{}/check".format(next((i["id"] for i in c.get("/api/review/queue").json().get("items", []) if i["id"] in (P, two, note)), P)), json={"recalled_text": "The plume"})
    post("/api/topics/auto-sort", ids=[P, two])
    post("/api/topics/auto-sort", ids=[P, two], existing_only=True)
    post("/api/topics/reorganize/plan", topics=[reg, lib.hidden_region], unsorted=True)
    post("/api/topics/reorganize/plan", topics=[reg], names=["Plumes"])
    post(f"/api/topics/{reg}/directions", focus="plumes")
    post(f"/api/questions/{q}/rescan")
    for e in c.get(f"/api/questions/{q}/evidence").json()["items"]:
        c.put(f"/api/questions/{q}/evidence/{e['id']}", json={"verdict": "supports"})
    post(f"/api/questions/{q}/directions", focus="plumes")
    post(f"/api/questions/{q}/summarize")
    for reach, call in (("scout", "scout"), ("agent", "agent-search")):
        c.put(f"/api/questions/{q}/reach", json={"reach": reach})
        post(f"/api/questions/{q}/{call}")
        settle(lib)
    questions.start_agent_search(srv.questions_api.ctx, q, scheduled=True)
    settle(lib)
    post("/api/finder/search", topic=SUBJECT)
    settle(lib)
    post("/api/links/ai-connect", ids=[P, two, lib.paper], topics=[reg])
    settle(lib)
    for kind, depth in (("novelty", "quick"), ("novelty", "thorough"), ("topic", "thorough")):
        body = {"text": f"{SUBJECT} could be locked", "kind": kind, "depth": depth}
        post("/api/novelty/plan", **body)
        rid = post("/api/novelty", **body, queries=["plume breathing mode oscillation"]).json().get("run", {}).get("id")
        settle(lib, 40)
        post(f"/api/novelty/runs/{rid}/resume")
        settle(lib)
    post(f"/api/papers/{P}/cards/extract")
    settle(lib)
    lib.store.update(two, {"title": "untitled document"})
    post(f"/api/notes/{two}/check-details")
    post("/api/papers/check-details")
    settle(lib)
    lib.store.update(two, {"title": f"Second {SUBJECT}"})
    slides = json.dumps({"title": "A deck", "slides": [{"type": "bullets", "title": "It oscillates", "bullets": ["It does"]}]})
    post("/api/slides/revise", src=slides, instruction="Shorter")
    figure = "flowchart LR\n A-->B"
    post("/api/blocks/repair", lang="mermaid", src=figure + str(time.monotonic()), error="bad")
    c.put("/api/blocks/polish", json={"auto": True})
    for auto in (False, True):
        post("/api/blocks/polish", lang="mermaid", src=figure, image=image["data"], auto=auto)
    scene = "from manim import *\nclass S(Scene):\n    def construct(self):\n        self.add(Text('x'))\n"
    post("/api/manim/verify", code=scene)
    post("/api/manim/elevate", code=scene)
    post("/api/agents/test", id="recorder")
    post("/api/agents/capability/check", id="recorder")
    settle(lib)
    post("/api/linked-folders/suggest-names", path=str(lib.open_folder()))
    lib.c.post("/api/regions/place-new", json={"ids": [P]})
    srv._region_namer.last, srv._region_namer.running = None, False
    srv._region_namer.tried.clear()
    c.get("/api/graph")
    settle(lib)
    # a page of handwriting: a note the owner shares
    r = c.post("/api/import/handwritten", files={"files": ("scan.pdf", pdf("Scan"), "application/pdf")}, data={"title": "Scan"})
    post(f"/api/notes/{r.json()['id']}/privacy", private=False)
    post(f"/api/notes/{r.json()['id']}/transcribe")
    # lookups
    for nid in (P, two):
        for what in ("access", "discover"):
            c.get(f"/api/notes/{nid}/{what}")
        post(f"/api/notes/{nid}/refresh-metadata")
        post(f"/api/notes/{nid}/acquire")
    c.get(f"/api/references/foundations?region={reg}")
    c.get(f"/api/references/lineage?nid={P}")
    post(f"/api/topics/{reg}/queue/refresh")
    settle(lib)
    c.get("/api/queue")
    post("/api/backfill/citations")
    settle(lib)
    for query in ("10.5555/pub1", "Published plume oscillation study 2", "https://example.org/paper"):
        post("/api/import/lookup", query=query)
    post("/api/import/s2", s2_id="s21")
    post("/api/import/bookmark", url="https://example.org/page", title="A page")
    post("/api/import/url", url="https://example.org/some.pdf")
    c.post("/api/import/pdf", files={"file": ("other.pdf", pdf("Another published study", ABSTRACT), "application/pdf")})
    c.post("/api/import/notes", files={"files": ("a.md", b"# Imported\n\nThe plume, imported.", "text/markdown")})
    c.post("/api/import/pdf-bytes?doi=10.5555/pub3", content=pdf("Bytes"), headers={"Content-Type": "application/pdf"})
    post("/api/import/linked", url="https://example.org/linked", title="A linked page", doi="10.5555/pub2", text="The plume.")
    post("/api/clip", quote="The plume oscillates", url="https://example.org/clip", page_title="A clipped page")
    post(f"/api/topics/{reg}/queue/accept", s2_id="s21")
    for nid in (P, lib.paper):
        c.put(f"/api/notes/{nid}", json={"venue": "J. Plume"})
        post(f"/api/notes/{nid}/citation-context", text="[1]")
    settle(lib)
    c.get("/api/update?check=1")
    # with Claude Code: its own web search, its tools, its live conversation, the video studio
    before = agents.get("claude")
    agents.register(claude_of(rec))
    agents.set_active("claude")
    c.put("/api/privacy/settings", json={"web_search": True, "web_with_attachments": True})
    post("/api/privacy/let-go", ids=[])
    for body in ({}, {"images": [image]}, {"attach": [P]}):
        post("/api/general/stream", question=ask, web=True, history=hist, **body)
        post("/api/chat/stream", question=ask, web=True, history=hist, thread="library", **body)
    live = post("/api/chat/stream", question=ask, thread="library", history=[])
    assert live.status_code == 200
    post("/api/chat/stream", question="And why?", thread="library", history=[{"role": "user", "content": ask}, {"role": "assistant", "content": "It does."}])
    post("/api/research/stream", question=ask, history=hist)
    c.put("/api/video/studio/settings", json={"enabled": True, "agent": agents.active().id})
    post("/api/video/studio/render", prompt="A video of the plume", paper=P)
    settle(lib)
    agents.register(before)
    # another AI with a web search of its own
    other = stand_in(rec, "antigravity")
    old = agents.get("antigravity")
    agents.register(other)
    agents.set_active("antigravity")
    c.put("/api/agents/mode", json={"mode": "normal"})
    post("/api/general/stream", question=ask, web=True)
    post("/api/chat/stream", question=ask, web=True, thread="library")
    c.put("/api/agents/mode", json={"mode": "secure"})
    post("/api/general/stream", question=ask, web=True)  # no web search now: the registries are asked instead
    agents.register(old)
    agents.set_active("recorder")
    # the same, asked about the private items themselves: refused, or done on this computer
    for nid in lib.items:
        for url, body in ((f"/api/notes/{nid}/critique", {}), (f"/api/notes/{nid}/critique/stream", {}), (f"/api/notes/{nid}/ai-summary", {}),
                          (f"/api/notes/{nid}/ai-summary/stream", {}), ("/api/explain", {"a": nid, "b": P}),
                          (f"/api/notes/{nid}/write", {"request": "Write", "include_draft": True}), (f"/api/questions/{nid}/summarize", {}),
                          (f"/api/questions/{nid}/agent-search", {}), (f"/api/questions/{nid}/scout", {}), (f"/api/questions/{nid}/directions", {}),
                          ("/api/novelty/plan", {"note_id": nid}), ("/api/chat/stream", {"question": ask, "paper": nid, "thread": f"paper-{nid}"}),
                          ("/api/general/stream", {"question": ask, "attach": [nid]}), (f"/api/papers/{nid}/cards/extract", {}),
                          (f"/api/notes/{nid}/refresh-metadata", {}), (f"/api/notes/{nid}/acquire", {}), (f"/api/notes/{nid}/check-details", {}), ("/api/video/studio/render", {"prompt": "A video", "paper": nid})):
            post(url, **body)
    # the same, as a second look at what an answer asked to read, search and see: in a paper's chat, the library's and one of its own
    look = {"reads": [{"paper": lib.paper, "page": 1}], "searches": [SUBJECT], "views": [{"paper": lib.paper, "kind": "page", "n": 1}]}
    for url, body in (("/api/chat/stream", {"paper": P, "thread": f"paper-{P}"}), ("/api/chat/stream", {"thread": "library"}), ("/api/general/stream", {})):
        post(url, question=ask, **look, **body)
    settle(lib)


def sweep(lib: Library) -> None:
    """Every page and list the app serves, for the shareable paper and for the private one."""
    for path, methods, _kind in routes(lib.srv.app):
        if "GET" in methods and f"GET {path}" not in NOT_CALLED:
            for nid in (lib.open_paper, lib.paper):
                ids = {"nid": nid, "pid": nid, "slug": lib.region, "key": lib.week if "/weeks/" in path else "library"}
                lib.c.get(re.sub(r"\{(\w+)[^}]*\}", lambda m: ids.get(m[1], "x"), path) + ("/app.js" if path == "/static" else ""))
    settle(lib)


# ---------------------------------------------------------------- the lists that keep it complete
WHY_NOT_CALLED = {
    "runs a program on this computer, or opens a window of it": """
        POST /api/pick-folder; POST /api/documents-folder/reveal; POST /api/extension/reveal; POST /api/extension/open; POST /api/papers-folder/reveal
        POST /api/programs/pick-file; POST /api/programs/refresh; PUT /api/programs/{name}; PUT /api/ocr; POST /api/ocr/paper/{nid}
        DELETE /api/ocr/paper/{nid}; POST /api/figures/eps; POST /api/figures/pdf; POST /api/manim/render; POST /api/voice/say; POST /api/voice/stop
        POST /api/voice/stt; POST /api/voice/tts; POST /api/voice/warm; PUT /api/voice/settings; DELETE /api/voice; DELETE /api/pyrun; POST /api/save-file
        POST /api/slides/open; POST /api/slides/pdf; POST /api/slides/preview; POST /api/slides/export; POST /api/slides/type; POST /api/slides/convert""",
    "asks the AI's own program how much of your plan is used, with nothing of the library": """
        GET /api/plan-usage; POST /api/plan-usage/continue; POST /api/plan-usage/refresh; PUT /api/plan-usage/settings""",
    "downloads a fixed file that names nothing of the library": """
        POST /api/manim/install; POST /api/manim/install-latex; POST /api/pyrun/install; POST /api/voice/install; POST /api/update/install""",
    "stays open until the window closes": "GET /api/events",
    "changes or closes the running app, or the whole library": """
        POST /api/quit; POST /api/profiles; POST /api/profiles/switch; POST /api/backup/restore; POST /api/backup/run; POST /api/backup/let-go; POST /api/backup/open-restored; PUT /api/backup; POST /api/vault/import
        POST /api/vault/passphrase; POST /api/library/move-legacy; PUT /api/offline; POST /api/update/ack; POST /api/update/cancel; POST /api/local/unlock""",
    "makes a link that your browser opens when you click it": "POST /api/notes/{nid}/library-access",
    "stops, undoes or forgets something already done": """
        DELETE /api/cards/{cid}; DELETE /api/chat/file/{fid}; DELETE /api/chats/{key}; DELETE /api/cite/auto-exports/{eid}; DELETE /api/cite/styles/{sid}
        DELETE /api/extension/keys/{kid}; DELETE /api/finder/searches/{sid}; POST /api/finder/clear; DELETE /api/fragments/{fid}; POST /api/fragments/restore
        POST /api/linked-folders/jobs/{jid}/stop; DELETE /api/linked-folders/{fid}; POST /api/links/ai-connect/jobs/{jid}/stop
        POST /api/links/ai-connect/jobs/{jid}/undo; POST /api/links/ai/remove; DELETE /api/memory/about/{item_id}; DELETE /api/memory/findings/{entry_id}
        DELETE /api/memory/pending/{pid}; DELETE /api/notes/{nid}; POST /api/notes/restore; DELETE /api/notes/{nid}/ai-summary
        DELETE /api/notes/{nid}/link/{target}; POST /api/notes/{nid}/versions/{vid}/restore; POST /api/notes/{nid}/put-back; DELETE /api/novelty/runs/{rid}
        POST /api/novelty/runs/{rid}/stop; POST /api/papers/trash-copies; POST /api/regions/changes/undo; DELETE /api/slides/style/logo
        DELETE /api/slides/templates/{tid}; POST /api/stream/cancel; DELETE /api/subsections/{sid}; POST /api/subsections/{sid}/remove
        POST /api/topics/reorganize/undo; DELETE /api/topics/{slug}; POST /api/topics/{slug}/queue/dismiss
        POST /api/topics/{slug}/queue/snooze; POST /api/video/studio/cancel; DELETE /api/weeks/activity; DELETE /api/weeks/{key}/entries/{eid}
        POST /api/weeks/{key}/lines/remove; POST /api/weeks/{key}/restore; POST /api/chats/{key}/compact/undo""",
    "saves a setting": """
        PUT /api/ai-usage; PUT /api/cite/settings; PUT /api/compact-settings; PUT /api/lookup-keys; PUT /api/memory/about-local; PUT /api/memory/about-on
        PUT /api/pages/settings; PUT /api/papers-folder; PUT /api/papers-folder/online-only; PUT /api/questions/settings; PUT /api/settings; PUT /api/slides/style
        POST /api/slides/style/logo; POST /api/slides/templates; PUT /api/slides/templates/default; PUT /api/slides/templates/{tid}/name
        PUT /api/slides/templates/{tid}/share; PUT /api/ui-state; PUT /api/zotero/folder; POST /api/cite/styles; POST /api/extension/code
        POST /api/extension/connect; POST /api/looks/detect; PUT /api/agents/active""",
    "writes in the library on this computer; what that starts by itself is run by use_everything": """
        PATCH /api/cards/{cid}; POST /api/chat/file; POST /api/chats/{key}/compact; POST /api/chats/{key}/compact/keep; POST /api/chats/{key}/compact/locate
        POST /api/chats/{key}/answer; POST /api/chats/{key}/put-away; POST /api/chats/{key}/reopen; POST /api/cite/auto-exports; POST /api/cite/format; POST /api/cite/keys; PUT /api/cite/keys/{nid}
        PUT /api/finder/items/{iid}; POST /api/finder/items/{iid}/added; PATCH /api/fragments/{fid}; POST /api/linked-folders/preview
        POST /api/links/ai-connect/legacy; POST /api/links/ai/keep; POST /api/locate; PUT /api/memory/about/{item_id}
        PUT /api/memory/findings/{entry_id}; POST /api/memory/pending/{pid}/accept; POST /api/notes/convert-html; POST /api/notes/{nid}/focus
        POST /api/notes/{nid}/link; PUT /api/notes/{nid}/main-region; POST /api/notes/{nid}/not-duplicate
        POST /api/notes/{nid}/opened; POST /api/notes/{nid}/park
        POST /api/notes/{nid}/unmention; POST /api/notes/{nid}/versions; POST /api/papers-folder/plan; POST /api/papers/import-files; POST /api/papers/scan
        POST /api/papers/{pid}/cards/confirm-all; POST /api/questions/{qid}/seen; POST /api/regions/changes/preview
        POST /api/regions/name; POST /api/review/{item_id}/grade; PATCH /api/subsections/{sid}; POST /api/subsections/{sid}/notes
        PATCH /api/topics/{slug}; POST /api/topics/{slug}/notes; POST /api/viewers/bye; POST /api/viewers/goto; POST /api/viewers/hello
        POST /api/viewers/select; POST /api/viewers/went; POST /api/weeks/chat-add; PUT /api/weeks/{key}/entries/{eid}; PUT /api/weeks/{key}/lines""",
}
NOT_CALLED = {r.strip() for rows in WHY_NOT_CALLED.values() for r in re.split(r"[;\n]", rows) if r.strip()}
PURPOSES_NOT_SEEN = {"voice": "dictation is a model on this computer (app/voice.py); it is given the names of your regions"}
OPEN_WORDS = ("title", "abstract", "author", "text", "note", "body", "card", "question", "region", "finding", "about", "entry", "chat")
SERVICES = {"api.openalex.org", "api.semanticscholar.org", "api.crossref.org", "export.arxiv.org", "github.com", "example.org"}


def purposes_in_code() -> set[str]:
    """Every purpose (what a request to an AI is for) written in the source. (deepsearch's own `_ask` takes the name of a
    list there; its purpose is given where a run starts.)"""
    def texts(n) -> list[str]:
        if isinstance(n, ast.IfExp):
            return texts(n.body) + texts(n.orelse)
        if isinstance(n, ast.BoolOp):
            return [t for v in n.values for t in texts(v)]
        return [n.value] if isinstance(n, ast.Constant) and isinstance(n.value, str) and n.value else []
    out = set()
    for f in SRC.rglob("*.py"):
        if f.name == "deepsearch.py":
            continue
        for n in ast.walk(ast.parse(f.read_text(encoding="utf-8"))):
            where = []
            if isinstance(n, ast.Call):
                at = {"_ask": 2, "ask": 2, "guard_send": 1, "log_send": 1, "check_send": 1}.get(getattr(n.func, "attr", getattr(n.func, "id", "")), 99)
                where = [k.value for k in n.keywords if k.arg == "purpose"] + n.args[at:at + 1]
            elif isinstance(n, ast.FunctionDef):
                names = [a.arg for a in n.args.args]
                where = [d for a, d in zip(names[::-1], n.args.defaults[::-1]) if a == "purpose"]
                where += [r.value for r in ast.walk(n) if isinstance(r, ast.Return) and r.value and n.name == "_purpose"]
            out |= {t for w in where for t in texts(w)}
    return out


# ---------------------------------------------------------------- the tests
def test_a_test_here_reaches_this_computer_only(monkeypatch):
    """asyncio wakes its loop over a connection to 127.0.0.1 on Windows, so that is let through."""
    listener = socket.create_server(("127.0.0.1", 0))
    rec = Recorder()
    record_network(rec, monkeypatch)
    with listener, socket.socket() as near, socket.socket() as far:
        near.connect(listener.getsockname())
        assert not rec.net
        with pytest.raises(OSError, match="no network"):
            far.connect(("192.0.2.1", 80))


def unexpected(rec: Recorder) -> dict[str, set[str]]:
    """The private words that were sent, but for the looking up of a private paper's own record: SECURITY.md says that its
    DOI is sent for it, or the title of one that has no identifier, and that its page's address may go to the
    translation-server on this computer. None of them may be in what an AI is given."""
    said = " ".join((ROOT / "SECURITY.md").read_text(encoding="utf-8").split())
    assert "adding it still looks its DOI, arXiv id or title up at Semantic Scholar, arXiv and Crossref" in said
    found = rec.leaks()
    for w, hosts in ((word("doi"), SERVICES | {"doi.org"}), (word("url"), {"127.0.0.1"}), (word("cluster"), {"api.crossref.org", "api.semanticscholar.org"})):
        if all(how.startswith(("requests ", "http.client ")) and how.split()[1] in hosts for how in found.get(w, ())):
            found.pop(w, None)
    return found


def outside(lib: Library, printed: str) -> dict[str, str]:
    """Private words in what the app writes for use elsewhere: its output, the send log, its files next to the library,
    the reading list and the text for another AI."""
    c = lib.c
    site = Path(c.post("/api/export", json={"title": "Reading list"}).json()["path"])
    texts = {"output": printed, "handoff": "".join(c.post(f"/api/chats/{k}/handoff", json={}).text for k in ("library", "general")),
             "send log": (lib.store.root / "state" / "ai_log.jsonl").read_text(encoding="utf-8")}
    mine = (lib.store.root, lib.folder, lib.tmp / "folder")
    for f in [*site.rglob("*"), *(f for f in lib.tmp.rglob("*") if not any(f.is_relative_to(d) for d in mine))]:
        if f.is_file():
            texts[str(f)] = f.name + f.read_bytes().decode("utf-8", "replace")
    return {k: sorted(set(PRIVATE_RE.findall(t.lower()))) for k, t in texts.items() if PRIVATE_RE.search(t.lower())}


def test_private_items_are_in_nothing_that_is_sent(app, tmp_path, capfd):
    srv, c, rec = app
    lib = Library(srv, c, tmp_path, private=True)
    rec.net.clear()  # (a linked paper is looked up when it comes in, before it is made private)
    use_everything(lib, rec)
    sweep(lib)
    assert not unexpected(rec) and not rec.refused
    assert not outside(lib, "".join(capfd.readouterr()))
    remake(lib)
    use_everything(lib, rec)
    assert not unexpected(rec) and not rec.refused
    # ... and all of it did run
    table = [(re.compile(re.sub(r"\\\{[^}]+\\\}", "[^/]+", re.escape(p)) + ("/.*" if p == "/static" else "") + "$"), p, m)
             for p, m, _ in routes(srv.app)]
    called = {f"{m} {next((p for rx, p, ms in table if m in ms and rx.match(u)), u)}" for m, u in c.rb_called}
    every = {f"{m} {p}" for _, p, ms in table for m in ms if m != "HEAD"}
    assert sorted(every - called - NOT_CALLED) == [], "call it in use_everything, or say in WHY_NOT_CALLED why it can send nothing"
    assert sorted(NOT_CALLED - every) == [], "no such route any more"
    assert sorted(purposes_in_code() - rec.purposes - set(PURPOSES_NOT_SEEN)) == []
    assert sorted({ok(w) for w in OPEN_WORDS} - rec.opened()) == []
    assert SERVICES <= {how.split()[-1] for how, _ in rec.net}


def lock(lib: Library, private: bool = True) -> None:
    """Every planted item is made private (or shareable again): through the app, and one by another program's edit of its file."""
    was, now = f"private: {str(not private).lower()}", f"private: {str(private).lower()}"
    path = lib.store.note_path(lib.mine)
    text = path.read_text(encoding="utf-8")
    assert was in text
    path.write_text(text.replace(was, now), encoding="utf-8", newline="\n")
    for nid in lib.items:
        if nid != lib.mine:
            assert lib.c.post(f"/api/notes/{nid}/privacy", json={"private": private}).status_code == 200
    for cid in lib.cards:
        assert lib.c.patch(f"/api/cards/{cid}", json={"private": private}).status_code == 200


def lock_one(lib: Library, what: str, private: bool = True) -> set[str]:
    """One planted item is made private (or shareable again); the names of the words that are private with it."""
    ids = {"card": lib.cards[0], "paper": lib.paper, "note": lib.mine, "highlight": lib.highlight, "question": lib.question, "linked": lib.linked}
    url = f"/api/cards/{ids[what]}" if what == "card" else f"/api/notes/{ids[what]}/privacy"
    r = lib.c.request("PATCH" if what == "card" else "POST", url, json={"private": private})
    assert r.status_code == 200, r.text
    return {word(w) for w in {
        "card": "card", "paper": "papertitle abstract author venue papersummary file fulltext quote papercard plaincard finding pending answered",
        "note": "notetitle tag summary body photo caption alias property", "highlight": "hltitle hlnote", "question": "question qbody answer",
        "linked": "linked linkedtext"}[what].split()}


def delete_all(lib: Library) -> None:
    """Every planted item goes: through the app, and one by another program."""
    for cid in lib.cards:
        assert lib.c.delete(f"/api/cards/{cid}").status_code == 200
    lib.store.note_path(lib.mine).unlink()
    for nid in lib.items:
        if nid not in (lib.mine, lib.quote):  # (a paper's highlight goes with it)
            assert lib.c.delete(f"/api/notes/{nid}").status_code == 200, nid
    settle(lib)


def remake(lib: Library) -> None:
    """Every private item becomes another one, or part of one, the ways the app has for it: its file is renamed, it is
    joined with a shareable paper, saved as one, imported, and the regions that held only private items are emptied. A region named after one is kept."""
    c = lib.c

    def post(url, /, **body):
        r = c.post(url, json=body)
        assert r.status_code < 300, (url, r.text)
        return r.json()
    # a region the map names after private titles becomes one of yours: papers sorted without a usable answer from the
    # AI, then one put into it on the map
    glaze = "Celadon glaze kiln firing temperature."
    pots = [lib.note(type="paper", title=t, abstract=f"{glaze} " * 4, private=False) for t in ("Stoneware colours", "Iron in porcelain", "Slow cooling")]
    mine = [lib.note(title=f"Crackled {word('mapped')} {i}", body=f"celadon glaze kiln firing {i} " * 4) for i in ("one", "two", "three", "four")]
    sorted_into = post("/api/topics/auto-sort", ids=pots)["topics"]
    assert [word("mapped") in t["name"].lower() for t in sorted_into] == [True], sorted_into
    assert c.delete(f"/api/topics/{sorted_into[0]['slug']}").status_code == 200
    [found] = [r for r in lib.get("/api/graph").json()["clusters"] if word("mapped") in r["label"].lower()]
    post("/api/topics", name=found["label"], members=[*pots, *mine, lib.open_two])
    papers = {n["id"] for n in lib.store.all()}
    (lib.folder / "linked.pdf").rename(lib.folder / "renamed.pdf")
    post(f"/api/linked-folders/{lib.store.links.folders()[0]['id']}/check")
    settle(lib)
    assert {n["id"] for n in lib.store.all()} == papers
    held = {how: lib.region_of(f"Region {word('emptied')} {how}", [lib.paper if how == "sorted" else lib.mine]) for how in ("out", "moved", "applied", "sorted")}
    assert c.delete(f"/api/topics/{held['out']}/notes/{lib.mine}").status_code == 200
    post(f"/api/notes/{lib.mine}/region", to=lib.region, out_of=[held["moved"]])
    post("/api/regions/changes/apply", changes=[{"op": "move", "ids": [lib.mine], "from": f"Region {word('emptied')} applied", "to": f"Region {ok('region')}"}])
    post("/api/topics/reorganize", groups=[{"name": f"Region {word('emptied')} sorted", "ids": []}, {"name": "Plumes again", "ids": [lib.open_paper, lib.paper]}],
         replace=[held["sorted"]])
    assert {how: lib.srv.topics_mod.get_topic(lib.store, s)["members"] for how, s in held.items()} == {how: [] for how in held}
    for how, gone in (("merge-duplicate", lib.plating), ("take-pdf", lib.paper)):
        made = lib.note(type="paper", title=f"{SUBJECT}, joined by {how}", private=False)
        post(f"/api/notes/{made}/{how}", **{"from": gone})
    text = f"---\nprivate: yes\n---\n# {SUBJECT} {word('imported')}\n\n{SUBJECT} {word('importedbody')} is told here."
    assert c.post("/api/import/notes", files={"files": ("b.md", text.encode(), "text/markdown")}).json()["created"]
    # a note of yours in Zotero on a paper that is shareable here
    zotero = build_zotero(lib.tmp / "zotero")
    db = sqlite3.connect(zotero / "zotero.sqlite")
    db.execute("UPDATE itemNotes SET note = ?, parentItemID = (SELECT itemID FROM items WHERE key = 'HALL2016') WHERE itemID = "
               "(SELECT itemID FROM items WHERE key = 'ATTNNOT0')", (f"<p>{SUBJECT} {word('zotero')} is my own idea.</p>",))
    db.execute("UPDATE itemDataValues SET value = ? WHERE value = '10.1063/1.4945558'", ("10.5555/" + ok("doi"),))
    db.commit()
    db.close()
    assert c.put("/api/zotero/folder", json={"folder": str(zotero)}).status_code == 200
    job = post("/api/zotero/import", collection_key="COLHALL1")["job_id"]
    while lib.get(f"/api/zotero/jobs/{job}").json()["state"] == "running":
        time.sleep(0.05)
    assert word("zotero") in str(lib.get(f"/api/notes/{lib.open_paper}").json())
    # (private as notes are by default; its title is looked up like that of any private paper with no identifier, see unexpected)
    page = lib.note(title=f"{SUBJECT} page", body=f"{SUBJECT} {word('pagebody')}", url="https://example.org/mine")
    assert post("/api/import/linked", url="https://example.org/mine", title="A page", text="The plume.")["id"] == page
    settle(lib)


def shareable_library(app, tmp_path) -> Library:
    srv, c, rec = app
    lib = Library(srv, c, tmp_path, private=False)
    rec.cites = " ".join(f"[[{i}]]" for i in lib.items)
    lib.history = lib.talk(word("answered"), lib.paper)  # it talked about a paper that is made private later
    c.put("/api/chats/library", json={"messages": lib.history * 6})
    return lib


def test_an_item_made_private_later_is_in_nothing_sent_after(app, tmp_path):
    _srv, _c, rec = app
    lib = shareable_library(app, tmp_path)
    use_everything(lib, rec)  # read, summarised, remembered, indexed, talked about
    assert {word(w) for w in ("papertitle", "abstract", "body", "card", "question", "answered", "fulltext", "region")} <= set(rec.leaks())
    lock(lib)
    rec.ai.clear(), rec.net.clear()
    use_everything(lib, rec)
    assert not unexpected(rec) and not rec.refused
    delete_all(lib)  # what was said about them is still there
    rec.ai.clear(), rec.net.clear()
    use_everything(lib, rec)
    assert not unexpected(rec) and not rec.refused


@pytest.mark.parametrize("what", ["card", "paper", "note", "highlight", "question", "linked"])
def test_one_item_made_private_during_a_run_is_in_nothing_sent_after(app, tmp_path, what):
    """The others stay shareable, so only what knows this one item stops or leaves it out."""
    _srv, c, rec = app
    lib = shareable_library(app, tmp_path)
    rec.known, rec.second = lib.open_paper, lib.open_two
    rec.cites = ""  # (its answers say what they were given, and cite nothing)
    ask = f"What drives the {SUBJECT} frequency?"
    for url in ("/api/chat/stream", "/api/research/stream"):
        rec.turn, sent, words = 0, [], set()

        def flip():
            words.update(lock_one(lib, what))
            sent.append(len(rec.ai))
        rec.during = flip
        got = c.post(url, json={"question": ask, "thread": "library"}).text
        settle(lib, 40)
        done = next((json.loads(e.split("data: ", 1)[1]) for e in got.split("\n\n") if e.startswith("event: done")), {})
        c.post("/api/chat/stream", json={"question": "And why?", "thread": "library", "history": [
            {"role": "user", "content": ask}, {"role": "assistant", "content": done.get("answer") or "It does.", "given": done.get("given", []),
                                               "sources": [s["id"] for s in done.get("sources", []) + done.get("passages", [])]}]})
        after = {w for _how, text in rec.ai[sent[0]:] for w in PRIVATE_RE.findall(text.lower())}
        assert len(rec.ai) > sent[0] and not rec.refused, url
        assert after & words == set(), url
        assert after or what != "card", "the others are still sent"
        lock_one(lib, what, False)
        rec.ai.clear()


def test_an_item_made_private_during_a_run_is_in_nothing_sent_after(app, tmp_path):
    """What was sent before the lock is with the AI's provider: that can't be taken back. Nothing follows it."""
    _srv, c, rec = app
    lib = shareable_library(app, tmp_path)
    rec.known, rec.second = lib.open_paper, lib.open_two
    ask = f"What drives the {SUBJECT} frequency?"
    idea = {"text": f"{SUBJECT} could be locked", "queries": ["plume breathing mode oscillation"]}
    runs = {"/api/chat/stream": {"question": ask, "thread": "library"}, "/api/research/stream": {"question": ask},
            "/api/novelty": {**idea, "kind": "novelty", "depth": "thorough"}, "/api/novelty ": {**idea, "kind": "topic", "depth": "thorough"},
            "/api/links/ai-connect": {"ids": lib.items + [lib.open_paper, lib.open_two]}, "/api/finder/search": {"topic": SUBJECT},
            f"/api/questions/{lib.shared_question}/agent-search": {}}
    c.put(f"/api/questions/{lib.shared_question}/reach", json={"reach": "agent"})
    for url, body in runs.items():
        rec.turn, sent = 0, []

        def flip():
            lock(lib)
            sent.append((len(rec.ai), len(rec.net)))
        rec.during = flip
        c.post(url.strip(), json=body)
        settle(lib, 40)
        assert sent, f"{url} asked no AI"
        c.post("/api/chat/stream", json={"question": "And why?", "thread": "library", "history": [
            {"role": "user", "content": ask}, {"role": "assistant", "content": rec.answer(rec.ai[sent[0][0] - 1][1])}]})
        rec.ai, rec.net = rec.ai[sent[0][0]:], rec.net[sent[0][1]:]
        assert not unexpected(rec) and not rec.refused, url
        lock(lib, False)
        rec.ai.clear(), rec.net.clear()


# ---------------------------------------------------------------- the check itself, on Claude Code's own ways out
def test_claude_codes_own_ways_out_are_checked_and_logged(app, monkeypatch):
    """A web answer, Research, and the answer that ends a Research cut short start Claude Code themselves, not
    through the agent's wrapper: each checks its text for private words first, and stands in the log."""
    srv, c, rec = app
    from research_brain import agents, claude_cli
    agents.register(claude_of(rec))
    agents.set_active("claude")
    c.put("/api/privacy/settings", json={"web_search": True, "web_with_attachments": True})
    c.post("/api/notes", json={"type": "paper", "title": "Plume study", "abstract": ABSTRACT})
    idea = "a pulsed cathode keeper driven by a triangular wave doubles the anomalous electron transport at low flow"
    c.post("/api/notes", json={"type": "note", "private": True, "title": "Idea", "body": idea})
    copied = [{"role": "user", "content": idea}, {"role": "assistant", "content": "Yes."}]
    monkeypatch.setattr(claude_cli, "run_agent", lambda instruction, context, *a, **kw: iter(
        [{"type": "end", "reason": "budget", "text": rec.prompt("run_agent", context) and "", "turns": 1, "tool_calls": 0}]))
    for url, more, sends in (("/api/general/stream", {"web": True}, 1), ("/api/chat/stream", {"web": True}, 1),
                             ("/api/research/stream", {}, 2)):
        rec.ai.clear()
        r = c.post(url, json={"question": "Is that new?", "history": copied, **more})
        assert "This includes private notes" in r.text and rec.ai == [], url
        before = len(srv.privacy.read_log(200))
        assert "event: done" in c.post(url, json={"question": "How does a plume oscillate?", "history": [], **more}).text
        assert len(rec.ai) == sends == len(srv.privacy.read_log(200)) - before, url
