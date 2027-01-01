"""Privacy of your own ideas (app/privacy.py): what is private by default, inheritance and settings; the
guard_prompt choke point (ids, copied text, no false alarms on stock phrases, speed); every server AI path
refusing or filtering private notes; the agent tools; memory; the local-AI exception; the audit log and its
rotation; exports. No network, no real AI CLI.
"""
from __future__ import annotations

import json
import random
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from research_brain.agents.base import Backend as _Backend, Detection as _Detection  # noqa: E402
from rb_app import load_server  # noqa: E402

IDEA = ("My novel idea is to drive the hollow cathode with a pulsed radio frequency waveform so the plume "
        "oscillation locks to the breathing mode and the anomalous electron transport drops by half")


class FakeBackend(_Backend):
    def __init__(self, id="pfake", kind="cli", script=()):
        self.id, self.name, self.kind, self.home, self.cost_note = id, f"Fake {id}", kind, "https://example.invalid", ""
        self.script = list(script)
        self.prompts: list[str] = []

    def detect(self):
        return _Detection(True, version="1", path="/fake", signed_in=True)

    def ask_stream(self, prompt, *, system="", timeout=180):
        self.prompts.append(prompt)
        reply = self.script.pop(0) if self.script else "An answer."
        yield reply


# ---------------------------------------------------------------- unit: a bare store
@pytest.fixture()
def lib(tmp_path):
    from research_brain import privacy
    from research_brain.store import Store
    s = Store(tmp_path / "vault")
    privacy.configure(s)
    yield s, privacy
    privacy.configure(None)


@pytest.mark.parametrize("private,remark,quote", [(["note"], True, False), (["fragment"], True, True), ([], False, False)])
def test_a_remark_without_a_quote_is_shareable_only_when_notes_and_highlights_are(lib, private, remark, quote):
    s, P = lib
    P.save_settings(private_by_default=private)
    paper = s.create({"type": "paper", "title": "Hall thruster paper"})["id"]
    typed = s.create({"type": "fragment", "parent": paper, "body": "my own idea", "quote": " "})
    marked = s.create({"type": "fragment", "parent": paper, "body": "my own idea", "quote": "q"})
    assert P.is_private(typed) is P.is_private_id(typed["id"]) is remark
    assert P.is_private(marked) is P.is_private_id(marked["id"]) is quote
    assert not P.is_private(s.update(typed["id"], {"private": False})), "marked one by one as before"


def test_defaults_inheritance_settings_upgrade_and_failing_closed(lib, monkeypatch):
    """What is private by default (what you write, not papers), explicit flags, fragments inheriting from a
    private paper, the flag in the note file, and the settings file in the library. A library saved with the
    first defaults (attached notes and highlights shareable) gets the current ones; a choice you made is
    kept. If the library can't be read, nothing is treated as shareable."""
    s, P = lib
    paper = s.create({"type": "paper", "title": "Hall thruster paper", "summary": "my summary"})
    note = s.create({"type": "note", "title": "Standalone idea", "body": "x"})
    shared = s.create({"type": "note", "title": "Shared note", "private": False})
    q = s.create({"type": "question", "title": "Why does it oscillate?"})
    frag = s.create({"type": "fragment", "parent": paper["id"], "quote": "q", "title": "f"})
    on_paper = s.create({"type": "note", "parent": paper["id"], "title": "My note on the paper"})
    assert not P.is_private(paper)                                  # papers (published work): shareable
    assert P.is_private(note) and P.is_private(q)                   # what you write is private by default:
    assert P.is_private(frag) and P.is_private(on_paper)            # notes, questions, highlights, notes on a paper
    open_frag = s.create({"type": "fragment", "parent": paper["id"], "quote": "q3", "title": "f3", "private": False})
    assert not P.is_private(open_frag)                              # until you mark one shareable
    assert not P.is_private(shared)                                 # explicit private: false wins over the default
    assert P.explicit_flag(shared) is False and P.explicit_flag(note) is None
    # a fragment of a private paper inherits, even with its own private: false
    s.update(paper["id"], {"private": True})
    P.refresh()
    assert P.is_private(s.get(paper["id"])) and P.is_private(s.get(frag["id"]))
    f2 = s.create({"type": "fragment", "parent": paper["id"], "quote": "q2", "title": "f2", "private": False})
    P.refresh()
    assert P.is_private(f2) and P.is_private_id(f2["id"])
    # the private flag round-trips through the file (an extra property, so other tools keep it)
    raw = s.note_path(paper["id"]).read_text(encoding="utf-8")
    assert "private: true" in raw
    s.update(paper["id"], {"private": None})
    assert "private:" not in s.note_path(paper["id"]).read_text(encoding="utf-8")
    # settings live in the library (vault/state/privacy.json), not the browser
    P.save_settings(private_by_default=["paper", "question"])
    P.refresh()
    assert json.loads((s.root / "state" / "privacy.json").read_text(encoding="utf-8"))["private_by_default"] == ["paper", "question"]
    assert P.is_private(s.get(paper["id"])) and P.is_private(s.get(frag["id"]))  # fragment inherits from paper
    assert not P.is_private(s.get(note["id"])) and P.is_private(s.get(q["id"]))
    P.configure(s)  # a fresh start reads the file again
    assert P.settings()["private_by_default"] == ["paper", "question"]
    with pytest.raises(ValueError):
        P.save_settings(private_by_default=["no spaces allowed"])
    state = s.root / "state"
    state.mkdir(exist_ok=True)
    (state / "privacy.json").write_text(json.dumps({"private_by_default": ["note", "question"]}), encoding="utf-8")
    P.configure(s)
    assert P.settings()["private_by_default"] == ["fragment", "note", "question"]
    P.save_settings(private_by_default=["note", "question"])  # chosen in settings: kept as chosen
    P.configure(s)
    assert P.settings()["private_by_default"] == ["note", "question"]
    shared_idea = s.create({"type": "note", "title": "Shared idea", "private": False, "body": IDEA})
    assert s.create({"type": "paper", "title": "A paper"})["id"]
    P.refresh()
    cloud = FakeBackend("c", "cli")
    assert P.allow_ai(shared_idea["id"], cloud)
    # the library can't be read: every note counts as private and nothing at all is sent
    monkeypatch.setattr(s, "all", lambda: (_ for _ in ()).throw(OSError("disk went away")))
    P.refresh()
    assert not P.allow_ai(shared_idea["id"], cloud)
    with pytest.raises(P.PrivacyError):
        P.guard_prompt("Anything at all", cloud)


def test_nothing_is_sent_while_what_was_private_cannot_be_read(lib, monkeypatch):
    """The list of private items that are gone (deleted, or their file moved away): when it can't be read, no item
    can be told apart from one that was on it."""
    s, P = lib
    P.guard_prompt("Anything at all", FakeBackend("c", "cli"))
    real = P._load_seen
    monkeypatch.setattr(P, "_load_seen", lambda: (_ for _ in ()).throw(OSError("disk went away")))
    P.refresh()
    with pytest.raises(P.PrivacyError):
        P.guard_prompt("Anything at all", FakeBackend("c", "cli"))
    assert P.was_private(s, "any-id")  # a new item that takes the place of an old one starts private too
    monkeypatch.setattr(P, "_load_seen", real)
    assert not P.was_private(s, "any-id")
    P.refresh()
    P.guard_prompt("Anything at all", FakeBackend("c", "cli"))


def test_nothing_is_sent_while_the_idea_cards_cannot_be_read(lib, monkeypatch):
    """One of them may be private, and what it says couldn't be told apart from the rest."""
    from research_brain import cards
    s, P = lib
    broken = type("Cards", (), {"all_cards": lambda self: (_ for _ in ()).throw(OSError("disk went away")),
                              "ids": lambda self: set()})()
    monkeypatch.setattr(cards, "_cs", broken)
    monkeypatch.setattr(cards, "card_store", lambda: broken)
    P.refresh()
    with pytest.raises(P.PrivacyError):
        P.guard_prompt("Anything at all", FakeBackend("c", "cli"))


def test_what_hangs_on_a_private_paper_stays_private_when_its_file_is_gone(lib):
    s, P = lib
    paper = s.create({"type": "paper", "title": "Quokka paper", "private": True})["id"]
    mark = s.create({"type": "fragment", "parent": paper, "quote": "q", "title": "f", "private": False})["id"]
    P.refresh()
    assert {paper, mark} <= P.private_ids()
    s.note_path(paper).unlink()
    s.layout.forget(paper)
    P.refresh()
    assert {paper, mark} <= P.private_ids()


def test_words_deep_in_a_notes_properties_are_known(lib):
    """Obsidian and its plugins keep text in lists and maps in the front matter."""
    s, P = lib
    path = s.note_path(s.create({"type": "note", "title": "Plan", "body": "See above."})["id"])
    path.write_text(path.read_text(encoding="utf-8").replace("---\n", f"---\nreview:\n  steps:\n    - text: {IDEA}\n", 1),
                    encoding="utf-8", newline="\n")
    P.refresh()
    with pytest.raises(P.PrivacyError):
        P.guard_prompt("Is this right? " + IDEA, FakeBackend("c", "cli"))


def test_allow_ai_local_exception_and_private_idea_cards(lib):
    """Private notes are kept from every AI and filtered out of lists; with the local-AI exception on they
    may go to a local server only. Private idea cards are fingerprinted by the guard too, not only filtered
    by the cards code; once shared, the same text may go out."""
    s, P = lib
    note = s.create({"type": "note", "title": "Idea"})
    paper = s.create({"type": "paper", "title": "Paper"})
    cloud, local = FakeBackend("c", "cli"), FakeBackend("l", "local-server")
    assert not P.allow_ai(note, cloud) and not P.allow_ai(note, local) and P.allow_ai(paper, cloud)
    assert [n["id"] for n in P.filter_for_ai([note, paper], cloud)] == [paper["id"]]
    P.save_settings(private_ok_for_local_ai=True)
    assert P.allow_ai(note, local) and not P.allow_ai(note, cloud)
    assert len(P.filter_for_ai([note, paper], local)) == 2
    P.guard_prompt(f"[[{note['id']}]] {IDEA}", local)  # the exception: no refusal
    with pytest.raises(P.PrivacyError):
        P.guard_prompt(f"[[{note['id']}]]", cloud)
    from research_brain import cards
    shareable = s.create({"type": "paper", "title": "Shareable paper", "abstract": "Hall thruster plume.", "private": False})
    cards.configure(s)
    mine = cards.card_store().add(shareable["id"], {"kind": "claim", "text": IDEA}, origin="user", private=True)
    P.refresh()
    with pytest.raises(P.PrivacyError):
        P.guard_prompt("Context: " + IDEA + ". Thanks.", FakeBackend())
    # once shared, the same text may go out
    cards.card_store().update(mine["id"], {"private": False})
    P.refresh()
    P.guard_prompt("Context: " + IDEA + ". Thanks.", FakeBackend())


def test_guard_ids_copied_text_linked_papers_and_stock_phrases(lib):
    """guard_prompt refuses a private note's id (linked, bare or by title) and its copied text, case and
    punctuation aside, and scrubs private links; ordinary prose, paraphrase, a few copied words and shared
    boilerplate pass. A private note linking a paper does not block that paper: a link's words are the
    linked paper's title (ids are slugs of titles), not the private note's own text, and fingerprinting
    them made every prompt that named the paper look like a leak."""
    s, P = lib
    idea = s.create({"type": "note", "title": "Pulsed cathode idea", "body": IDEA})
    s.create({"type": "note", "title": "plasma", "body": "short"})  # one-word id: only [[plasma]] counts
    s.create({"type": "paper", "title": "Public paper", "abstract": IDEA + " (also in a shareable paper)",
              "private": False})
    P.refresh()
    cloud = FakeBackend()
    with pytest.raises(P.PrivacyError) as e:
        P.guard_prompt(f"see [[{idea['id']}]] please", cloud)
    assert "This includes private notes" in str(e.value) and "Pulsed cathode idea" in str(e.value)
    with pytest.raises(P.PrivacyError):
        P.guard_prompt(f"bare id {idea['id']} in prose", cloud)
    with pytest.raises(P.PrivacyError):
        P.guard_prompt("[[Pulsed cathode idea]]", cloud)  # a link by title
    with pytest.raises(P.PrivacyError):
        P.guard_prompt("Context: " + IDEA.upper() + ". Thanks.", cloud)  # copied text, case and punctuation aside
    # the fingerprints of a private item still match when the same words also sit in a shareable item:
    # private wins. But ordinary prose doesn't trip it:
    P.guard_prompt("plasma physics is fun; the word plasma alone is fine", cloud)
    P.guard_prompt("The hollow cathode emits electrons. A pulsed waveform might help the plume.", cloud)  # paraphrase
    P.guard_prompt(" ".join(IDEA.split()[:10]), cloud)  # 10 copied words: below the 16-word bar
    with pytest.raises(P.PrivacyError):
        P.guard_prompt("[[plasma]]", cloud)
    assert P.scrub(f"a [[{idea['id']}|my idea]] and [[Pulsed cathode idea]] and [[other]]") == \
        "a [[a private note]] and [[a private note]] and [[other]]"
    paper = s.create({"type": "paper", "title": "A collisional-radiative model for krypton 2p levels in low-temperature plasmas",
                      "private": False})
    secret = s.create({"type": "note", "title": "Plan for the Kr CRM validation",
                       "body": f"Compare our model against [[{paper['id']}]]. " + IDEA})
    P.refresh()
    P.guard_prompt("FOCUS PAPER: A collisional-radiative model for krypton 2p levels in low-temperature plasmas. "
                   "The 826/758 ratio is the workhorse.", cloud)  # naming the paper is fine
    with pytest.raises(P.PrivacyError):
        P.guard_prompt("Context: " + IDEA, cloud)  # the note's own words still are not
    with pytest.raises(P.PrivacyError):
        P.guard_prompt(f"see [[{secret['id']}]]", cloud)
    stock = ("on the other hand it is not clear that this is the case and in this paper we "
             "propose a novel method for the problem as shown in the results")
    s.create({"type": "note", "title": "Stock", "body": stock})
    P.refresh()
    # a shareable paper that uses the same boilerplate: mostly stop words, never indexed
    P.guard_prompt("As is common, on the other hand it is not clear that this is the case and in this paper "
                   "we argue otherwise.", cloud)
    P.guard_prompt("In this paper we propose a novel method for the problem as shown in the results below, "
                   "which is about Hall thrusters.", cloud)


def test_a_shareable_paper_with_the_same_title_as_a_private_one_is_not_a_leak(lib):
    """A thesis and its journal version (or a preprint and the paper) share a title. With one private, naming the
    shareable one (every library chat's paper list does) was refused as a copy of the private one, so every
    library and region question failed. The private item's own text still counts."""
    s, P = lib
    title = "Fast Optical Emission Spectroscopy for Studying Plasma Behavior in Hall Thrusters"
    s.create({"type": "paper", "title": title, "authors": ["Mary Konopliv"], "year": 2022, "private": False})
    s.create({"type": "paper", "title": title, "authors": ["Mary Konopliv"], "year": 2024, "private": True,
              "abstract": IDEA})
    P.refresh()
    cloud = FakeBackend()
    P.guard_prompt(f"LIBRARY: Konopliv 2022: {title}\nKonopliv 2022: {title} (thesis)", cloud)
    with pytest.raises(P.PrivacyError):
        P.guard_prompt("Context: " + IDEA, cloud)


def test_words_of_a_private_note_count_beside_a_shareable_note_that_says_them_unless_that_is_its_title(lib):
    """SECURITY.md, "What a paper says is not yours": the exception is titles (they are in every library chat's list), and no more."""
    s, P = lib
    s.create({"type": "note", "title": "Mine", "body": IDEA, "private": True})
    s.create({"type": "note", "title": "Said again", "body": IDEA, "private": False})
    P.refresh()
    cloud = FakeBackend()
    with pytest.raises(P.PrivacyError):
        P.guard_prompt("Context: " + IDEA, cloud)
    s.create({"type": "question", "title": IDEA, "private": False})
    P.refresh()
    P.guard_prompt("LIBRARY: " + IDEA, cloud)


@pytest.mark.timing  # measures speed: runs alone, after the parallel tests (scripts/run_tests.py)
def test_guard_speed_2000_private_items(lib):
    """With 2000 private notes the fingerprints build in under 30 s and a 50k-character prompt is checked in
    under 20 ms."""
    s, P = lib
    rng = random.Random(7)
    vocab = [f"w{i}x" for i in range(5000)]
    for i in range(2000):
        s.create({"type": "note", "title": f"idea {i}", "body": " ".join(rng.choice(vocab) for _ in range(120))})
    t0 = time.perf_counter()
    P.refresh()
    build = time.perf_counter() - t0
    assert len(P.private_ids()) == 2000
    text = " ".join(rng.choice(vocab + ["the", "plasma", "of"]) for _ in range(9000))[:50_000]
    assert len(text) >= 45_000
    best = min(_timed(lambda: P.find_leaks(text)) for _ in range(5))
    assert best < 0.020, f"guard took {best * 1000:.1f} ms"
    assert build < 30, build


def _timed(fn):
    t0 = time.perf_counter()
    fn()
    return time.perf_counter() - t0


def test_audit_log_and_rotation(lib, monkeypatch):
    """Each send is logged with ids (no titles or text) and which were private; the log rotates at its size
    cap and reads newest first."""
    s, P = lib
    paper = s.create({"type": "paper", "title": "Paper"})
    note = s.create({"type": "note", "title": "Idea"})
    P.refresh()
    b = FakeBackend()
    e = P.log_send(b, "chat", [paper["id"], note["id"]], 1234)
    assert e["items"] == [paper["id"], note["id"]] and e["private_items"] == [note["id"]] and e["chars"] == 1234
    line = (s.root / "state" / "ai_log.jsonl").read_text(encoding="utf-8")
    assert "Idea" not in line and set(json.loads(line)) >= {"at", "agent", "model", "purpose", "items", "chars"}
    monkeypatch.setattr(P, "LOG_MAX_BYTES", 600)
    for i in range(10):
        P.log_send(b, f"p{i}", [paper["id"]], i)
        assert P.log_reply(b, 10 + i)
    for name in ("ai_log", "ai_replies"):  # what was sent, and how much came back
        assert (s.root / "state" / f"{name}.1.jsonl").exists(), name
        assert (s.root / "state" / f"{name}.jsonl").stat().st_size <= 600, name
    got = P.read_log(5)
    assert [x["purpose"] for x in got] == ["p9", "p8", "p7", "p6", "p5"]


def test_backend_wrapper_is_the_choke_point(lib):
    """Every backend call goes through the guard, even one bypassing the server: private text or ids are
    refused, private links scrubbed, nothing reaches the model on a refusal, and each send is logged once."""
    s, P = lib
    from research_brain import agents
    idea = s.create({"type": "note", "title": "Idea", "body": IDEA})
    s.create({"type": "note", "title": "Pulsed cathode idea x"})
    P.refresh()
    fb = FakeBackend("wrapped")
    agents.register(fb)
    try:
        with pytest.raises(P.PrivacyError):  # even a direct backend call, bypassing the server
            list(fb.ask_stream("Please consider: " + IDEA))
        with pytest.raises(P.PrivacyError):
            fb.ask("bare id: pulsed-cathode-idea-x")
        assert fb.ask(f"see [[{idea['id']}]]") == "An answer." and fb.prompts == ["see [[a private note]]"]  # scrubbed
        fb.prompts.clear()
        with pytest.raises(P.PrivacyError):
            list(agents.stream_parts("Summarise.", IDEA, backend=fb))
        assert fb.prompts == []  # nothing reached the model
        assert agents.ask_parts("Hi", "about plasma", backend=fb, purpose="chat") == "An answer."
        log = P.read_log(10)
        assert log[0]["purpose"] == "chat" and log[1]["purpose"] == "other" and len(log) == 2  # each send logged once
    finally:
        agents.unregister("wrapped")


def test_the_text_sent_with_pictures_is_checked_and_logged_once(lib):
    """The calls that take pictures were wrapped only to count their answers, so the text beside the pictures went
    out unchecked when a caller used the backend itself, as writing out handwriting did."""
    s, P = lib
    from research_brain import agents
    s.create({"type": "note", "title": "Idea", "body": IDEA})
    P.refresh()

    class Sees(FakeBackend):
        reads_images = True

        def ask_images(self, prompt, images, *, system="", timeout=180):
            self.prompts.append(prompt)
            return "An answer."

    class SeesStreaming(Sees):
        def stream_images(self, prompt, images, *, system="", heartbeat=None):
            self.prompts.append(prompt)
            yield "An answer."
    pic = [("image/png", "aGk=")]
    for fb in (Sees("sees"), SeesStreaming("seesstream")):
        agents.register(fb)
        try:
            with pytest.raises(P.PrivacyError):
                fb.ask_images("Describe these. " + IDEA, pic)
            if hasattr(fb, "stream_images"):
                with pytest.raises(P.PrivacyError):
                    list(fb.stream_images("Describe these. " + IDEA, pic))
            assert fb.prompts == []
            before = len(P.read_log(50))
            assert "".join(agents.stream_images("What is this?", "A plot.", pic, backend=fb, purpose="chat")) == "An answer."
            assert [e["purpose"] for e in P.read_log(50)][:len(P.read_log(50)) - before] == ["chat"]
        finally:
            agents.unregister(fb.id)


def test_every_way_to_ask_an_agent_checks_every_part_of_the_text(lib):
    """The check sits on the agent itself, whichever call a feature makes and whether the private words are in the
    instruction or in the material beside it."""
    s, P = lib
    from research_brain import agents
    s.create({"type": "note", "title": "Idea", "body": IDEA})
    P.refresh()

    class Full(FakeBackend):   # (none of its calls goes through another, which would be checked in its place)
        def _get(self, text):
            self.prompts.append(text)
            return "An answer."

        def ask(self, prompt, **kw):
            return self._get(prompt)

        def ask_web_stream(self, prompt, **kw):
            yield self._get(prompt)

        def ask_parts(self, instruction, context="", system="", **kw):
            return self._get(instruction + context)

        def stream_parts(self, instruction, context="", system="", **kw):
            yield self._get(instruction + context)
    fb = Full("full")
    agents.register(fb)
    try:
        for call, words in ((fb.ask, [IDEA]), (fb.ask_stream, [IDEA]), (fb.ask_web_stream, [IDEA]),
                            (fb.ask_parts, [IDEA, "x"]), (fb.ask_parts, ["x", IDEA]),
                            (fb.stream_parts, [IDEA, "x"]), (fb.stream_parts, ["x", IDEA])):
            with pytest.raises(P.PrivacyError):
                "".join(call(*words))
        assert fb.prompts == []
        assert "".join(fb.stream_parts("Explain.", "A published result.")) == "An answer."
    finally:
        agents.unregister(fb.id)


# ---------------------------------------------------------------- the server
@pytest.fixture()
def server(tmp_path, monkeypatch):
    srv = load_server(monkeypatch, tmp_path, fake_claude=False, RB_DATA_DIR=tmp_path / "data", RB_AGENT=None,
                      RB_MEMORY_WATCH="0", RB_WATCH="0")
    from fastapi.testclient import TestClient
    with TestClient(srv.app) as c:
        yield srv, c


def _use(srv, fb):
    from research_brain import agents
    agents.register(fb)
    agents.set_active(fb.id)
    return fb


def _sse(text):
    out = []
    for frame in text.split("\n\n"):
        ev, data = None, []
        for line in frame.split("\n"):
            if line.startswith("event:"):
                ev = line[6:].strip()
            elif line.startswith("data:"):
                data.append(line[5:].lstrip())
        if ev:
            out.append((ev, json.loads("\n".join(data))))
    return out


def _library(c):
    paper = c.post("/api/notes", json={"type": "paper", "title": "Hall thruster oscillations",
                                       "abstract": "Breathing mode oscillations in Hall thrusters.",
                                       "summary": "The breathing mode is an ionisation instability."}).json()
    idea = c.post("/api/notes", json={"type": "note", "title": "Pulsed cathode idea", "body": IDEA}).json()
    secret_paper = c.post("/api/notes", json={"type": "paper", "title": "My unpublished draft", "private": True,
                                              "summary": "Breathing mode suppression by pulsing, my own result."}).json()
    return paper, idea, secret_paper


def test_exports_note_api_privacy_roundtrip_and_graph(server):
    """Exports leave private notes out by default (links to them scrubbed, exporting one by id refused)
    unless asked. The privacy flag round-trips through the note API, the graph shows it and follows a
    settings change, unknown notes are 404, and local search still finds private notes."""
    srv, c = server
    paper, idea, secret = _library(c)
    c.put(f"/api/notes/{paper['id']}", json={"summary": f"See [[{idea['id']}|my idea]] and [[Pulsed cathode idea]]."})
    r = c.post("/api/export", json={"ids": None})
    assert r.status_code == 201, r.text
    out = r.json()
    assert out["private_skipped"] == 2 and out["notes"] == 1
    html = "".join(p.read_text(encoding="utf-8") for p in Path(out["path"]).rglob("*.html"))
    assert "Pulsed cathode idea" not in html and "anomalous electron" not in html and "My unpublished draft" not in html
    assert idea["id"] not in html and "a private note" in html
    r = c.post("/api/export", json={"ids": [idea["id"]]})
    assert r.status_code == 400 and "private" in r.json()["detail"]
    r = c.post("/api/export", json={"ids": None, "include_private": True}).json()
    assert r["notes"] == 3 and r["private_skipped"] == 0
    html = "".join(p.read_text(encoding="utf-8") for p in Path(r["path"]).rglob("*.html"))
    assert "Pulsed cathode idea" in html
    n = c.get(f"/api/notes/{idea['id']}").json()
    assert n["private"] is True and n["private_explicit"] is None
    assert c.get(f"/api/notes/{paper['id']}").json()["private"] is False
    r = c.post(f"/api/notes/{paper['id']}/privacy", json={"private": True}).json()
    assert r["private"] is True and r["private_explicit"] is True
    r = c.put(f"/api/notes/{paper['id']}", json={"private": False}).json()
    assert r["private"] is False and r["private_explicit"] is False
    nodes = {x["id"]: x for x in c.get("/api/graph").json()["nodes"]}
    assert nodes[idea["id"]]["private"] is True and nodes[paper["id"]]["private"] is False
    # settings change -> graph cache refreshes
    c.put("/api/privacy/settings", json={"private_by_default": ["question"]})
    nodes = {x["id"]: x for x in c.get("/api/graph").json()["nodes"]}
    assert nodes[idea["id"]]["private"] is False
    d = c.get("/api/privacy").json()
    assert d["settings"]["private_by_default"] == ["question"] and "note" in d["kinds"]
    assert c.post("/api/notes/nope/privacy", json={"private": True}).status_code == 404
    # search and similarity stay local and keep working for private notes
    assert any(h["id"] == secret["id"] for h in c.get("/api/search", params={"q": "unpublished"}).json())


def test_ai_paths_refuse_or_filter_private(server):
    """Critique, explain and review refuse private notes before sending; chat leaves them out, the guard
    refuses a shareable note that copies one, private links are scrubbed, and the log records the sends."""
    srv, c = server
    paper, idea, secret = _library(c)
    fb = _use(srv, FakeBackend(script=["answer"] * 20))
    try:
        # critique of a private paper's summary: a clear refusal, nothing sent
        r = c.post(f"/api/notes/{secret['id']}/critique")
        assert r.status_code == 403 and "private" in r.json()["detail"] and "My unpublished draft" in r.json()["detail"]
        assert c.post(f"/api/notes/{secret['id']}/critique/stream").status_code == 403  # before the stream starts
        assert c.post("/api/explain", json={"a": paper["id"], "b": idea["id"]}).status_code == 403
        assert c.post(f"/api/review/{secret['id']}/check", json={"recalled_text": "x"}).status_code == 403
        assert fb.prompts == []
        # chat: the private notes are not retrieved, the shareable paper is
        r = c.post("/api/chat", json={"question": "breathing mode pulsed cathode idea unpublished draft?", "history": []})
        assert r.status_code == 200
        prompt = fb.prompts[-1]
        assert paper["id"] in prompt and idea["id"] not in prompt and secret["id"] not in prompt
        assert "anomalous electron transport" not in prompt and "my own result" not in prompt
        assert all(s["id"] != idea["id"] for s in r.json()["sources"])
        r = c.post("/api/chat/stream", json={"question": "pulsed cathode idea?", "history": []})
        assert _sse(r.text)[-1][0] == "done" and idea["id"] not in fb.prompts[-1]
        # the backstop: a shareable note that copies the private idea is refused by the guard
        c.post("/api/notes", json={"type": "note", "private": False, "title": "Copy", "body": "Pasted: " + IDEA})
        r = c.post("/api/chat", json={"question": "hollow cathode pulsed radio frequency waveform", "history": []})
        assert r.status_code == 403 and "This includes private notes" in r.json()["detail"]
        # ... and a shareable note linking to the private one is sent with the link scrubbed
        c.post("/api/notes", json={"type": "note", "private": False, "title": "Linker",
                                   "body": f"Zebra quokka see [[{idea['id']}]] and [[Pulsed cathode idea]]."})
        r = c.post("/api/chat", json={"question": "zebra quokka", "history": []})
        assert r.status_code == 200
        assert "[[a private note]]" in fb.prompts[-1] and idea["id"] not in fb.prompts[-1]
        log = c.get("/api/privacy/log").json()
        assert log["entries"][0]["purpose"] == "chat" and all("text" not in e for e in log["entries"])
        assert any(paper["id"] in e["items"] for e in log["entries"]) and log["titles"]
    finally:
        from research_brain import agents
        agents.unregister(fb.id)


def test_a_slides_source_line_names_no_private_item(server):
    """The line under a slide names the papers it cites; a slide file is shown to others, so a private one is "a note"."""
    srv, c = server
    paper, idea, secret = _library(c)
    label = srv.slides_mod.ctx.cite_label
    assert label(f"[[{paper['id']}]] p. 3") == "Hall thruster oscillations, p. 3"
    assert label(f"[[{idea['id']}]]") == "a note" and label(f"[[{secret['id']}]] p. 3") == "a note, p. 3"


def test_research_and_tools_never_see_private(server):
    """Research never sends private notes (reading one looks like a missing note); every agent tool leaves
    them out and remember refuses private sources or copied private text."""
    srv, c = server
    paper, idea, secret = _library(c)
    fb = _use(srv, FakeBackend(script=[
        '{"action":"search","queries":["pulsed cathode idea", "unpublished draft"]}',
        '{"action":"read","id":"%s"}' % idea["id"],
        '{"action":"answer","text":"Done [[%s]]."}' % paper["id"]]))
    try:
        evs = _sse(c.post("/api/research/stream", json={"question": "pulsed cathode breathing mode?"}).text)
        assert evs[-1][0] == "done", evs[-3:]
        sent = "\n".join(fb.prompts)
        assert idea["id"] not in sent and secret["id"] not in sent and "anomalous electron transport" not in sent
        assert "No note with id" in sent  # reading a private note looks like reading a missing one
        assert any(e["purpose"] == "research" for e in c.get("/api/privacy/log").json()["entries"])
        # the tools directly (also what the Claude native MCP path calls)
        run = srv.agent_mod.open_run("q")
        for name, args in (("search", {"queries": ["pulsed cathode", "unpublished draft"]}),
                           ("search_notes", {"query": "pulsed"}), ("recent", {}), ("similar", {"id": paper["id"]}),
                           ("citations", {"id": paper["id"]}), ("memory_map", {})):
            out = srv.agent_tools.call(name, args, run)
            assert idea["id"] not in out and secret["id"] not in out, (name, out)
        with pytest.raises(ValueError):
            srv.agent_tools.call("read_note", {"id": idea["id"]}, run)
        # memory refuses private material
        out = srv.agent_tools.call("remember", {"text": "Pulsing helps.", "sources": [secret["id"]]}, run)
        assert out.startswith("Not saved") and "private" in out
        out = srv.agent_tools.call("remember", {"text": " ".join(IDEA.split()[:20]) + ".", "sources": [paper["id"]]}, run)
        assert out.startswith("Not saved") and "private" in out
        assert srv.memory.findings()[0] == []
        srv.agent_mod.close_run(run)
    finally:
        from research_brain import agents
        agents.unregister(fb.id)


def test_nothing_of_a_private_item_goes_into_memory_whichever_way(server):
    """What an AI proposes, a finding kept as it is, and a line about you: memory goes along to the AI later."""
    srv, c = server
    paper, idea, secret = _library(c)
    copied, mem = " ".join(IDEA.split()[:20]) + ".", srv.memory
    for call in (lambda: mem.propose(copied, [paper["id"]]), lambda: mem.propose("Pulsing helps.", [secret["id"]]),
                 lambda: mem.remember(copied, [paper["id"]]), lambda: mem.remember("Pulsing helps.", [secret["id"]]),
                 lambda: mem.add_about(copied)):
        with pytest.raises(ValueError, match="private note"):
            call()
    assert mem.findings()[0] == [] and mem.pending() == [] and mem.about()["items"] == []
    assert mem.remember("Pulsing helps.", [paper["id"]]) and mem.add_about("I work on thrusters.")


def test_what_is_private_is_worked_out_from_one_table_of_the_notes(lib, monkeypatch):
    """The table was made again for every note in it: seconds in a library of thousands, after each save, and the next
    save waited for it."""
    s, P = lib
    for i in range(5):
        s.create({"type": "note", "title": f"Note {i}"})
    tables, compute = [], P._compute
    monkeypatch.setattr(P, "_compute", lambda n, by_id, *a: tables.append(by_id) or compute(n, by_id, *a))
    P.refresh()
    assert len(tables) >= 5 and all(t is tables[0] for t in tables)


def test_local_ai_exception(server):
    """With the local-AI exception on, a local server may get private notes (off by default), and the log
    says so."""
    srv, c = server
    paper, idea, secret = _library(c)
    fb = _use(srv, FakeBackend("plocal", kind="local-server", script=["ok"] * 5))
    try:
        c.post("/api/chat", json={"question": "pulsed cathode idea", "history": []})
        assert idea["id"] not in fb.prompts[-1]  # off by default
        c.put("/api/privacy/settings", json={"private_ok_for_local_ai": True})
        r = c.post("/api/chat", json={"question": "pulsed cathode idea", "history": []})
        assert r.status_code == 200 and idea["id"] in fb.prompts[-1]
        assert c.post(f"/api/notes/{secret['id']}/critique").status_code == 200
        entries = c.get("/api/privacy/log").json()["entries"]
        assert entries[0]["private_items"] and entries[0]["kind"] == "local-server"
    finally:
        from research_brain import agents
        agents.unregister(fb.id)


@pytest.mark.parametrize("link", ["[Quokka plan] (obsidian://open?vault=v&file=Quokka%20plan)", "[Quokka plan] (Notes/Quokka%20plan)", "[Quokka plan] (quokka-plan)", 
    "[see [1] here](Notes/Quokka%20plan.md)", "[![p](x.png)](Quokka%20plan.md)", "[over\ntwo lines](Quokka%20plan.md)",
    "[a](Quokka%20plan.md (its title))", "[a](Quokka%20plan.md 'its title')", "<Quokka%20plan.md>", "<a href='Quokka%20plan.md'>it</a>", '<img src="Notes/Quokka plan.md">',
    "obsidian://open?vault=v&file=Notes%2FQuokka%20plan",
    '<a class="x" href="Quokka plan.md">Quokka plan</a>', "<a href=Quokka%20plan.md>Quokka <b>plan</b></a>",
    '<a href="obsidian://open?vault=v&amp;file=Quokka%20plan">Quokka plan</a>', "[Quokka plan][1] and\n[1]: Quokka%20plan.md 'Quokka plan'\n",
    "[Quokka plan] and [Quokka plan][] and\n[Quokka plan]: Quokka%20plan.md", "[![Quokka](Quokka%20plan.md)](Quokka%20plan.md)", "[[Notes\\Quokka plan]]",
    "[Quokka plan](obsidian://vault/v/Notes/Quokka%20plan)", "[Quokka plan](\nQuokka%20plan.md)", "[Quokka\nplan][1]\n\n[1]: Quokka%20plan.md",
    "[Quokka plan][1]\n\n[1]:\n Quokka%20plan.md", "[Quokka \\] plan](Quokka%20plan.md)", '<a title="a > b" href="Quokka%20plan.md">Quokka plan</a>',
    '[Quokka plan](Quokka%20plan.md\n"Quokka plan")', "[Quokka plan] [1]\n\n[1]: Quokka%20plan.md", "\\href{Quokka plan.md}{Quokka {plan}}",
    'obsidian://open?vault=v&file=Quokka%20plan "Quokka plan"', "[Quokka plan](obsidian://advanced-uri?vault=v&filepath=Notes%2FQuokka%20plan.md)",
    "[Quokka plan](./Quokka+plan.md)", "[Quokka plan](/Quokka%20plan.md?x=1)"])
def test_every_way_to_write_a_link_to_a_private_note_is_hidden(lib, link):
    s, P = lib
    s.create({"type": "note", "title": "Quokka plan", "body": "mine"})
    s.create({"type": "note", "title": "Open", "body": "yours", "private": False})
    text = f"Before {link} after [a paper](https://a.org/x_(1).md), [open](Open.md), a[0](1) and <b class='q'>.\nQuokkas."
    out = P.scrub(text)
    assert "quokka" not in out.lower().replace("quokkas", "") and "a private note" in out and P.find_leaks(text) == ["quokka-plan"]
    assert out.startswith("Before ") and out.endswith("after [a paper](https://a.org/x_(1).md), [open](Open.md), a[0](1) and <b class='q'>.\nQuokkas.")


@pytest.mark.parametrize("said", ["Notes/Quokka plan.md", "Quokka%20plan.md", "Quokka%2520plan.md", "file:///home/u/Quokka%20plan.md", "Quokka+plan.md",
                                  "https://doi.org/10.1103/x with Quokka plan.md", "https://doi.org/10.1103/x\nQuokka plan.md"])
def test_the_file_of_a_private_note_is_not_named(lib, said):
    s, P = lib
    s.create({"type": "note", "title": "R&D ideas", "body": "mine"})
    assert P.scrub("see x/R&D%20ideas.md") == "see x/a private note"
    s.create({"type": "note", "title": "Quokka plan", "body": "mine"})
    out = P.scrub(f"We read {said} first, and Open.md")
    assert "quokka" not in out.lower() and out.startswith("We read ") and out.endswith("a private note first, and Open.md")


def test_only_the_link_goes_and_no_other_word_of_the_request(lib):
    s, P = lib
    for title in ("Electron impact ionization", "E/N", "3.5", "2026-10-12"):
        s.create({"type": "note", "title": title, "body": "mine"})
    rest = ("[[electron-impact-ionization-of-helium]] Electron impact ionization of helium at 3.5 eV, Eq. (3), 5, E/N, 2026-10-12.\n"
            "What is electron impact ionization?")
    rest += " https://a.org/3.5.md [w](https://a.org/x/3.5.md) in [ref]: 3.5 eV"
    links = "[[Electron impact ionization]] [it](Electron%20impact%20ionization.md) [[E/N]] [[3.5]] [[2026-10-12]] "
    assert P.scrub(links + rest) == "[[a private note]] " * 5 + rest


def test_a_date_in_a_question_is_not_refused_for_a_private_note_named_by_it(lib):
    s, P = lib
    s.create({"type": "note", "title": "2026-10-12", "body": "mine"})
    s.create({"type": "note", "title": "2026-10-12 quokka", "body": "mine"})
    assert P.find_leaks("measured on 2026-10-12") == [] and P.find_leaks("in [[2026-10-12]]") == ["2026-10-12"]
    assert P.find_leaks("see 2026-10-12-quokka") == ["2026-10-12-quokka"]


HIDDEN = "[[a private note]]"
OBS = "obsidian://open?vault=v&file="


@pytest.mark.parametrize("text, sent", [
    # another program's address, and this computer's own server
    ("see vscode://file/home/u/Quokka%20plan.md:12:3, then", "see a private note, then"),
    ("[Quokka plan](vscode://file/home/u/Quokka%20plan.md:12)", "[[a private note]]"),
    ("app://obsidian.md/Quokka%20plan", "a private note"),
    ("zotero://x/Quokka%20plan.md", "a private note"),
    ("file:///home/u/Notes/Quokka%20plan", "a private note"),
    ("vscode://file/n/Quokka plan.md", "vscode://file/n/a private note"),
    ('file:///n/a.png "see vscode://n/Quokka%20plan.md"', 'file:///n/a.png "see a private note"'),
    ("things:///show?query=Quokka%20plan", "a private note"),
    ("(http://127.0.0.1:8000/#note=quokka-plan)", "(a private note)"),
    ("http://localhost/#a=1&note=quokka-plan.", "a private note."),
    ("http://[::1]:8000/viewer/quokka-plan#page=3", "a private note"),
    ("http://0.0.0.0/api/notes/quokka-plan/pdf", "a private note"),
    ("localhost:8765/pdf/quokka-plan/annotated", "a private note"),
    ("http://localhost/enter?next=%2F%23note%3Dquokka-plan", "a private note"),
    ("[Quokka plan](http://localhost:8765/Notes/Quokka%20plan.md)", "[[a private note]]"),
    ("[it](/#note=quokka-plan) [it] (/#note=quokka-plan)", "[[a private note]] [[a private note]]"),
    *((t, t) for t in (
        # a web address, and one of this computer that names nothing private
        "https://a.org/Quokka%20plan.md", "[x](https://a.org/#note=quokka-plan)", "https://localhost.org/viewer/quokka-plan",
        "http://127.0.0.1.nip.io/viewer/quokka-plan", "http://localhost@a.org/viewer/quokka-plan", "ftp://a.org/Quokka%20plan.md",
        "https://a.org/localhost:80/viewer/quokka-plan", "[x](mailto:quokka-plan)", "doi:10.1/quokka-plan",
        "http://localhost:8888/#note=open", "vscode://file/n/Open.md:3", "file:///n/Quokka%20plan.csv", "at localhost: Quokka plan",
        "http://localhost:8888/Quokka%20plan/x.png", "std::Quokka plan")),
])
def test_an_address_of_this_computer_does_not_name_a_private_note_and_the_web_stays(lib, text, sent):
    s, P = lib
    s.create({"type": "note", "title": "Quokka plan", "body": "mine"})
    s.create({"type": "note", "title": "Open", "body": "yours", "private": False})
    assert P.scrub(text) == sent and P.find_leaks(sent) == []


@pytest.mark.parametrize("text, sent", [
    # an address says where it goes, whatever stands around it and however short the name is
    (f"[1]: {OBS}Quokka my plan", "[1]: a private note my plan"),
    (f"[Quokka] ({OBS}Quokka)", HIDDEN),
    (f"f[x]({OBS}Quokka)", f"f{HIDDEN}"),
    ("[x] (Quokka.md)", HIDDEN),
    ("[x] (Notes/Quokka)", HIDDEN),
    # every word of Obsidian's that can name a note, in any case
    ("obsidian://open?path=%2FNotes%2FQuokka.md", "a private note"),
    ("OBSIDIAN://open?File=Quokka", "a private note"),
    ("obsidian://new?vault=v&name=Quokka&content=x", "a private note"),
    ("obsidian://advanced-uri?filename=Quokka", "a private note"),
    ("obsidian://vault/v/Notes/Quokka?x=1", "a private note"),
    (f"{OBS}Open", f"{OBS}Open"),
    ("obsidian://open?vault=Quokka&file=Open", "obsidian://open?vault=Quokka&file=Open"),
    # in a sentence
    (f"see {OBS}Quokka, then", "see a private note, then"),
    (f"**{OBS}Quokka**", "**a private note**"),
    (f"`{OBS}Quokka`.", "`a private note`."),
    (f"{OBS}Wow! so", "a private note! so"),
    (f"{OBS}Henry's%20idea now", "a private note now"),
    (f"{OBS}Idea%20(old)", "a private note"),
    (f"({OBS}Quokka)", "(a private note)"),
    # a file's name, also after a mark, and when the space after it was lost
    ("(Quokka.md) `Quokka.md` *Quokka.md*", "(a private note) `a private note` *a private note*"),
    ("Quokka.mdword", "a private noteword"),
    ("Quokka.mdを", "a private noteを"),
    ("Quokka.mdb Quokka.md5 Quokka.MDThen", "Quokka.mdb Quokka.md5 Quokka.MDThen"),
    # a number, a date or a symbol in brackets is a citation, and a link only when it is written as one
    ("[Smith] (2026-10-12) and [12] (E/N)", "[Smith] (2026-10-12) and [12] (E/N)"),
    ("[Smith] (2026-10-12.md), [x](2026-10-12), [x](E/N), [x] (Notes/2026-10-12)", ", ".join([HIDDEN] * 4)),
    ("[Quokka] (E/N)", HIDDEN),
])
def test_what_an_address_goes_to_decides_and_a_plain_word_in_brackets_is_no_link(lib, text, sent):
    s, P = lib
    for title in ("Quokka", "2026-10-12", "E/N", "Wow!", "Henry's idea", "Idea (old)"):
        s.create({"type": "note", "title": title, "body": "mine"})
    s.create({"type": "note", "title": "Open", "body": "yours", "private": False})
    assert P.scrub(text) == sent and P.find_leaks(sent) == []


@pytest.mark.parametrize("text, sent", [
    # the marks of a sentence or a quotation in any language, beside a file's name or an address
    *((f"see {a}Quokka plan.md{b} first", f"see {a}a private note{b} first") for a, b in (
        "“”", "«»", "„“", "‘’", "‹›", "「」", "（）", "《》", "——", "–…", "…。", "¿？", "•·", "→;", "\u200b\u200b", "=,", "，、", "📄 ")),
    *((f"see {a}{OBS}Quokka%20plan{b} first", f"see {a}a private note{b} first") for a, b in (
        "“”", "«»", "‘’", "「」", "—…", "–。", "¿？", "\u200b\u200b")),
    (f"see {OBS}Quokka%20plan’s first line", "see a private note’s first line"),
    (f"{OBS}Quokka%20plan—then", "a private note—then"),
    (f"请看{OBS}Marmot，然后回答。", "请看a private note，然后回答。"),
    (f"{OBS}Marmot。Marmot.md也", "a private note"),
    ("看Marmot.md吧，(a,Marmot.md)", "看a private note吧，(a,a private note)"),
    ("l’Idée.md, d—Idée.md", "l’a private note, d—a private note"),
    (f"{OBS}Marmot$ and {OBS}Marmot^b2", "a private note$ and a private note^b2"),
    # a name with such a mark in it is known whole
    (f"“{OBS}Henry’s%20zebu” “Henry’s zebu.md”", "“a private note” “a private note”"),
    # other ways to write a file
    ("file:/home/u/Quokka%20plan and file:/home/u/Marmot.md", "a private note and a private note"),
    ("\\input{Notes/Quokka plan} \\include{Marmot} \\subfile[x]{../Marmot}", "\\input{a private note} \\include{a private note} \\subfile[x]{a private note}"),
    ("open /home/u/Quokka\\ plan.md", "open /home/u/a private note"),
    ("见https://a.org/x，Marmot.md和[https://a.org/x]Marmot.md", "见https://a.org/x，a private note和[https://a.org/x]a private note"),
    ("Marmot.mdown, Marmot.mdtext", "a private note, a private note"),
    *((t, t) for t in ("old-Marmot.md", "“Marmot”", "\\includegraphics{Marmot}", "profile:/x/Marmot", "“https://a.org/Marmot.md”")),
])
def test_marks_beside_a_name_or_an_address_do_not_let_it_through(lib, text, sent):
    s, P = lib
    for title in ("Quokka plan", "Marmot", "Idée", "Henry’s zebu"):
        s.create({"type": "note", "title": title, "body": "mine"})
    assert P.scrub(text) == sent and P.find_leaks(sent) == []


def test_an_address_on_a_network_or_an_everyday_word_in_one_is_no_private_note(lib):
    s, P = lib
    for title in ("main", "data", "users", "index", "Results", "Quokka plan"):
        s.create({"type": "note", "title": title, "body": "mine"})
    for text in ("git+ssh://git@github.com/x/main", "git+https://github.com/x/Results", "svn+ssh://build.a.org/Quokka%20plan", "redis://cache:6379/Results",
                 "postgres://db.a.org/Results", "x://10.0.0.5/Results", "git+ssh://git@github.com/x/Results.md",
                 # it is not clear where these go, but a plain word in them is no name
                 "hdfs://cluster/data", "hf://datasets/data", "ipfs://x/data", "r2://bucket/data", "az://c/data", "k8s://data/main",
                 # any program can answer on this computer
                 "curl http://localhost:3000/api/users -H 'x: y'", "fetch('http://localhost:8080/index')", "postgres://localhost:5432/main",
                 "http://127.0.0.1:5000/search?query=data&page=2", "[the users](http://localhost:3000/api/users)", "\\input{sections/data}"):
        assert P.scrub(text) == text and P.find_leaks(text) == [], text
    for text in ("hdfs://cluster/Quokka%20plan", "someapp://x/Results", "someapp://com.a.notes/Results", "someapp:///data", "someapp://open?file=data", "zotero://x/data", "vscode://file/n/data", "app://obsidian.md/data",
                 "seevscode://file/n/data", "file:///n/data", "vscode://git@a.org/Quokka%20plan",
                 # what this app serves, on any port, and names that say more than an everyday word
                 "http://localhost:3000/#note=data", "http://localhost:3000/viewer/users", "http://localhost:3000/api/notes/main", "http://localhost:3000/Quokka%20plan",
                 "http://localhost:8888/lab/tree/data.md", "http://localhost:3000/Results"):
        assert "a private note" in P.scrub(text) and P.find_leaks(P.scrub(text)) == [], text


@pytest.mark.parametrize("line", ["[1]: Quokka%20plan.md", "- [1]: Quokka%20plan.md", "> 2. [1]: <Quokka plan.md>"])
def test_each_item_of_a_request_has_its_own_numbered_links(lib, line):
    s, P = lib
    for title in ("Quokka plan", "Bohm diffusion", "Data"):
        s.create({"type": "note", "title": title, "body": "mine"})
    other = "as [Chen measured][1] in [12] (Bohm diffusion).\n\n[1]: https://doi.org/10.1/chen\n"
    text = f"{other}\nSee [the Quokka draft][1].\n\n{line}\n"
    assert P.scrub(text) == f"{other}\nSee [[a private note]].\n\n{line.split('[')[0]}[1]: a private note\n"
    for text in (f"See [the Quokka draft][1].\n\n{line}\n\n{other}", f"{line}\n\nSee [the Quokka draft][1].\n\n{other}"):
        out = P.scrub(text)   # (what is said right after such a line goes with it: whose [1] it is can't be told)
        assert out.endswith(" in [12] (Bohm diffusion).\n\n[1]: https://doi.org/10.1/chen\n") and "uokka" not in out and "See [[a private note]]." in out
    assert P.scrub("- [1]: Data from Smith") == "- [1]: Data from Smith"


@pytest.mark.parametrize("text", ["[a]: x.md\n" + "[a]:b\n" * 16000 + "[a][] " * 16000, "[a]: Quokka%20plan.md\n" + "[a]:b\n" * 16000 + "[a][] " * 16000,
                                  "https://a.org/x.md " * 8000, "aa.md" * 24000, "a+" * 30000 + "://x.md", "](" + " " * 60000, "[a](" + " " * 60000 + "x", "](" + "\n" * 60000, "see notes.md " + "word " * 12000, "word " * 12000 + "notes.md",
                                  "A" * 60000 + " x.md", "aa.md " * 10000, "[a\n" * 20000, "[" + "a\n" * 30000, "](" + "(a)" * 20000, "\\href{" * 9000,
                                  "\\href{a}{" + "{" * 60000, "obsidian://a " * 5000, "[a]:" + " " * 60000, "<a " * 20000 + "href=x.md", "%20" * 20000 + ".md",
                                  "[a] [" * 12000 + "\n[a]: x.md", "](a(" * 15000, "href=x " * 9000,
                                  ("[" * 3000 + "](Quokka%20plan.md)" * 5000) * 3, "<a href='Quokka%20plan.md'>" * 11000, "obsidian://a%20(b)%20c" * 13000,
                                  "obsidian://open?file=Quokka%20plan," * 8000, "obsidian://" + "." * 300000, "(`" * 150000 + "x.mdword",
                                  "http://localhost/#note=" * 13000, "a://" * 75000, "a.b-" * 75000 + "://x", "127." * 75000,
                                  "/viewer/" * 37500 + "x", "http://localhost/viewer/" + "/notes/" * 40000, "app://x/Quokka%20plan," * 13000,
                                  "x://" + "vscode" * 50000, ",.md" * 30000, "obsidian://open?file=Quokka%20plan，" * 4000, "\\input" * 40000, "x://a@" * 50000, "x://" + "a." * 150000])
def test_no_text_of_an_ordinary_size_takes_long(lib, text):
    import time
    s, P = lib
    s.create({"type": "note", "title": "Quokka plan", "body": "mine"})
    P.scrub("[[a]]")
    began = time.process_time()
    P.scrub(text)
    assert time.process_time() - began < 2


def test_maths_and_code_are_no_links_to_a_note_with_a_short_name(lib):
    s, P = lib
    for title in ("t", "data"):
        s.create({"type": "note", "title": title, "body": "mine"})
    text = r"$K[\rho](t)$ and img[0](data), f[x][y](t)"
    assert P.scrub(text) == text and not P.find_leaks(text)
    assert P.scrub("see [it](data) and [it](data.md)") == "see [[a private note]] and [[a private note]]"


@pytest.mark.parametrize("line, locked", [
    ("Private: true", True), ("PRIVATE: yes", True), ("private: y", True), ("private: [true]", True), ("private: locked", True),
    ("private: true\nPrivate: false", True), ("private: n", False), ("Private: false", False), ("private:", False)])
def test_a_lock_written_in_another_way_is_a_lock(lib, line, locked):
    from research_brain import noteimport
    s, P = lib
    p = s.create({"type": "paper", "title": "Report"})["id"]
    f = s.note_path(p)
    f.write_text(f.read_text(encoding="utf-8").replace("---\n", f"---\n{line}\n", 1), encoding="utf-8")
    s.meta.sync()
    P.refresh()
    assert (p in P.private_ids()) is locked
    assert noteimport.text_note("x.md", f"---\n{line}\n---\nwords").get("private", False) is locked
    s.update(p, {"private": False})  # unlocked in the app: its own word, once
    P.refresh()
    assert p not in P.private_ids() and "rivate: true" not in f.read_text(encoding="utf-8")


def test_the_words_of_a_private_paper_whose_text_is_gone_stay_known_while_the_app_runs(lib):
    s, P = lib
    text = " ".join(f"quokka{i} cathode{i} helicon{i}" for i in range(20))
    p = s.create({"type": "paper", "title": "Locked", "private": True})["id"]
    s.text_path(p).write_text(text, encoding="utf-8")
    P.refresh()
    assert P.find_leaks(text) == [p]
    s.text_path(p).write_bytes(b"")
    P.refresh()
    assert P.find_leaks(text) == [p]
    s.text_path(p).unlink()
    P.refresh()
    P.refresh()
    assert P.find_leaks(text) == [p]
