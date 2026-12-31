"""The app is killed (SIGKILL, a real server process) before each file step of a piece of work in turn, and started
again on the same library: it opens, every file is the old one or the new one, and work that takes several files is
finished or undone, never left in between without a word.

Run:  .venv/bin/python -m pytest -q tests/test_killed_midway.py
"""
import json
import os
import shutil
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

import pytest

from rb_testserver import run_server
from test_api import make_pdf

pytest.importorskip("reportlab")


def disarm(arm) -> None:
    """Takes the file away. The server looks at it at each of its steps, and Windows refuses while it does: then again."""
    for left in range(100, -1, -1):
        try:
            return arm.unlink(missing_ok=True)
        except PermissionError:
            if not left:
                raise
            time.sleep(0.05)


class Library:
    def __init__(self, tmp_path):
        self.tmp, self.vault, self.arm, self.srv = tmp_path, tmp_path / "vault", tmp_path / "arm.json", None

    def open(self):
        path = [str(Path(__file__).parent), os.environ.get("PYTHONPATH", "")]  # crash_app.py is beside this file
        return run_server(self.vault, app="crash_app:app",
                          env={"RB_CRASH_ARM": str(self.arm), "PYTHONPATH": os.pathsep.join(filter(None, path))})

    def ask(self, method, path, body=None, ctype="application/json"):
        data = body if body is None or isinstance(body, bytes) else json.dumps(body).encode()
        req = urllib.request.Request(self.srv.base + path, data=data, method=method, headers={"Content-Type": ctype})
        with urllib.request.urlopen(req, timeout=30) as r:
            return json.load(r)

    def add_pdf(self, pdf):
        """The PDF added as the file picker does it. Returns the paper's id."""
        cut = "----a-part-of-the-form"
        head = f'--{cut}\r\nContent-Disposition: form-data; name="file"; filename="a.pdf"\r\nContent-Type: application/pdf\r\n\r\n'
        req = urllib.request.Request(self.srv.base + "/api/import/pdf", data=head.encode() + pdf + f"\r\n--{cut}--\r\n".encode(),
                                     headers={"Content-Type": f"multipart/form-data; boundary={cut}"})
        with urllib.request.urlopen(req, timeout=60) as r:
            return json.load(r)["id"]

    def add_pdf_from_the_browser(self, pdf, title="", note=""):
        """The PDF added as the extension's "Save PDF" does it. Returns the paper's id."""
        q = urllib.parse.urlencode({"title": title, "note": note, "source_url": "https://pub.example/a.pdf"})
        req = urllib.request.Request(f"{self.srv.base}/api/import/pdf-bytes?{q}", data=pdf, headers={"Content-Type": "application/pdf"})
        with urllib.request.urlopen(req, timeout=60) as r:
            return json.load(r)["id"]

    def eventually(self, nid, key):
        """The note, once `key` of it is there (it is read in the background after a start)."""
        for _ in range(100):
            n = self.ask("GET", f"/api/notes/{nid}")
            if n[key]:
                break
            time.sleep(0.1)
        return n

    def killed(self, nth, at, *request, half=False) -> bool:
        """The request, with the server killed just before the nth step that `at` is found in. False: it was done."""
        self.arm.write_text(json.dumps({"at": at, "half": half, "nth": nth}), encoding="utf-8")
        try:
            self.ask(*request)
            return False
        except urllib.error.HTTPError:
            raise
        except OSError:
            assert self.srv.proc.wait(10) != 0
            return True
        finally:
            disarm(self.arm)

    def paper(self, title, text, **fields):
        """A paper with a stored PDF, its text, a highlight and an idea card."""
        nid = self.add_pdf(make_pdf(title, text))
        self.ask("PUT", f"/api/notes/{nid}", {"title": title, **fields})
        self.ask("POST", "/api/notes", {"type": "fragment", "parent": nid, "title": f"of {title}", "quote": text[:30], "page": 1})
        self.ask("POST", f"/api/papers/{nid}/cards", {"kind": "claim", "text": f"A claim of {title}."})
        return nid

    def told(self, text):
        return any(text in n for n in self.ask("GET", "/api/status").get("notices") or [])

    def at_each_step(self, prepare, at, request, check, half=False, steps=range(1, 100)):
        """`check(ids)` holds after a kill before each step in turn, each time on the library that prepare() made."""
        seed = self.tmp / "seed"
        with self.open() as self.srv:
            ids = prepare()
        shutil.copytree(self.vault, seed)
        for n in steps:
            shutil.rmtree(self.vault)
            shutil.copytree(seed, self.vault)
            with self.open() as self.srv:
                if not self.killed(n, at, *request(ids), half=half):
                    assert n > 1, "no step was found"
                    return
            with self.open() as self.srv:
                check(ids)

    def files(self, folder):
        return sorted(p.relative_to(self.vault / folder).as_posix() for p in (self.vault / folder).rglob("*") if p.is_file())


@pytest.fixture()
def lib(tmp_path):
    return Library(tmp_path)


OLD, NEW = "old words " * 500 + "end", "new words " * 500 + "end"


@pytest.mark.parametrize("half", [False, True])
def test_a_note_is_the_old_one_or_the_new_one(lib, half):
    """Also when its temporary file was half written. What the kill leaves goes with the next save."""
    def check(nid):
        assert lib.ask("GET", f"/api/notes/{nid}")["body"] in (OLD, NEW)
        assert lib.ask("PUT", f"/api/notes/{nid}", {"body": "after"})["body"] == "after"
        assert lib.files("Notes") == ["Plan.md"]
    lib.at_each_step(lambda: lib.ask("POST", "/api/notes", {"type": "note", "title": "Plan", "body": OLD})["id"],
                     r"rename .*\.tmp -> .*Notes/" if half else r"Notes/", lambda nid: ("PUT", f"/api/notes/{nid}", {"body": NEW}), check, half)


@pytest.mark.parametrize("title", ["Another plan", "PLAN of the week"])
def test_a_note_being_renamed_is_there_once_under_one_name(lib, title):
    """The new file was written beside the old one, which was removed after: killed in between, there were two notes
    with one id, and the older could be the one shown. A change of capitals went through a hidden name, and the note
    was gone."""
    def check(nid):
        assert len([f for f in lib.files("Notes") if not f.endswith(".tmp")]) == 1, lib.files("Notes")
        assert lib.ask("GET", f"/api/notes/{nid}")["title"] in (title, "Plan of the week")
    lib.at_each_step(lambda: lib.ask("POST", "/api/notes", {"type": "note", "title": "Plan of the week", "body": "text"})["id"],
                     "Notes/", lambda nid: ("PUT", f"/api/notes/{nid}", {"title": title}), check)


STEP = r"^(write|rename|remove) (?!.*unfinished).*/vault/(?!\.index|\.versions)"  # what the library is made of (the index is made again)


def test_a_paper_being_deleted_is_whole_or_gone(lib):
    """A deleted paper is its note, PDF, text, highlights, idea cards and the links to it. Stopped in between, the paper
    was there without its highlights or PDF, or its cards and links stayed after it, and nothing said so."""
    def prepare():
        nid = lib.paper("Sheath physics", "Ions enter the sheath at the Bohm speed.")
        other = lib.ask("POST", "/api/notes", {"type": "note", "title": "Thoughts"})["id"]
        lib.ask("POST", f"/api/notes/{other}/link", {"target": nid})
        return nid, other

    def check(ids):
        nid, other = ids
        assert not [str(p) for p in lib.vault.rglob("*") if nid in p.name and ".trash" not in p.parts and p.is_file()]
        assert lib.files("Papers") == [] and lib.files("Highlights") == []
        assert lib.ask("GET", f"/api/notes/{other}")["links"] == []
        assert lib.told("deleting “Sheath physics”")
        assert sorted(p.suffix for p in lib.vault.glob(f".trash/{nid}-2*/*") if p.suffix in (".md", ".pdf", ".txt")) == [".md", ".pdf", ".txt"]
    lib.at_each_step(prepare, STEP, lambda ids: ("DELETE", f"/api/notes/{ids[0]}"), check, steps=(1, 3, 5, 7, 9, 11, 13))


def test_a_paper_being_brought_back_is_all_there(lib):
    def prepare():
        nid = lib.paper("Sheath physics", "Ions enter the sheath at the Bohm speed.")
        return nid, lib.ask("DELETE", f"/api/notes/{nid}")["restore"]["token"]

    def check(ids):
        n = lib.ask("GET", f"/api/notes/{ids[0]}")
        assert n["has_pdf"] and n["has_text"] and len(n["fragments"]) == 1
        assert len(lib.ask("GET", f"/api/papers/{ids[0]}/cards")["cards"]) == 1 and lib.told("bringing back")
    lib.at_each_step(prepare, STEP, lambda ids: ("POST", "/api/notes/restore", {"token": ids[1]}), check, steps=(1, 2, 3, 4, 6, 8))


def test_a_renamed_note_takes_the_links_to_it_along(lib):
    def prepare():
        nid = lib.ask("POST", "/api/notes", {"type": "note", "title": "Old name"})["id"]
        return nid, [lib.ask("POST", "/api/notes", {"type": "note", "title": f"N{i}", "body": "see [[Old name]]"})["id"] for i in range(3)]

    def check(ids):
        title = lib.ask("GET", f"/api/notes/{ids[0]}")["title"]
        bodies = {lib.ask("GET", f"/api/notes/{i}")["body"] for i in ids[1]}
        assert bodies == {f"see [[{title}]]"}, bodies
    lib.at_each_step(prepare, r"(rename|remove) .*/Notes/", lambda ids: ("PUT", f"/api/notes/{ids[0]}", {"title": "New name"}), check)


def test_regions_being_changed_or_put_back_are_all_there(lib):
    """Undo took every region's file away and then copied the old ones back. Stopped in between, they were in the
    library's trash and nowhere on the map."""
    def prepare():
        p = [lib.ask("POST", "/api/notes", {"type": "paper", "title": f"Paper {i}"})["id"] for i in range(4)]
        old = [lib.ask("POST", "/api/topics", {"name": n, "members": m})["slug"] for n, m in (("One", p[:2]), ("Two", p[2:]))]
        return p, old, [{"name": "Both", "ids": p}]

    def regions():
        return {t["name"]: t["count"] for t in lib.ask("GET", "/api/topics")}

    def as_before(_ids):
        assert regions() == {"One": 2, "Two": 2} and lib.told("changing your regions")
    change = lambda ids: ("POST", "/api/topics/reorganize", {"ids": ids[0], "replace": ids[1], "groups": ids[2]})
    at = r"(rename|remove) .*/Topics/"
    lib.at_each_step(prepare, at, change, as_before)

    def changed():
        ids = prepare()
        return lib.ask(*change(ids))["undo"]
    shutil.rmtree(lib.vault)
    shutil.rmtree(lib.tmp / "seed")
    lib.at_each_step(changed, at, lambda token: ("POST", "/api/topics/reorganize/undo", {"token": token}), as_before)


def test_the_papers_folder_being_moved_takes_every_pdf_along(lib):
    to = lib.tmp / "PDFs elsewhere"

    def prepare():
        return [lib.paper(f"Paper about {w}", f"{w} is what this one is about.") for w in ("sheaths", "thrusters")]

    def check(ids):
        assert all(lib.ask("GET", f"/api/notes/{i}")["has_pdf"] for i in ids)
        assert sorted(p.name for p in to.glob("*.pdf")) == sorted(f"{i}.pdf" for i in ids) and lib.told("moving your PDFs")
        shutil.rmtree(to)
    lib.at_each_step(prepare, r"rename .*PDFs elsewhere|/state/\.papers\.json", lambda _: ("PUT", "/api/papers-folder", {"folder": str(to)}), check)


def test_two_copies_of_a_paper_being_joined(lib):
    def prepare():
        a = lib.ask("POST", "/api/notes", {"type": "paper", "title": "Sheath physics", "body": "about a"})["id"]
        b = lib.paper("Sheath physics again", "Ions enter the sheath at the Bohm speed.", body="about b")
        lib.ask("POST", "/api/notes", {"type": "note", "title": "Thoughts", "body": "[[Sheath physics again]]"})
        return a, b

    def check(ids):
        a, b = ids
        n = lib.ask("GET", f"/api/notes/{a}")
        assert n["body"].count("about a") == n["body"].count("about b") == 1 and n["has_pdf"] and n["has_text"]
        assert len(n["fragments"]) == 1 and len(lib.ask("GET", f"/api/papers/{a}/cards")["cards"]) == 1
        assert a in lib.ask("GET", "/api/notes/thoughts")["body"]
        assert len(lib.files("Papers")) == 1 and lib.told("joining two copies")
    lib.at_each_step(prepare, STEP, lambda ids: ("POST", f"/api/notes/{ids[0]}/merge-duplicate", {"from": ids[1]}), check, steps=(2, 5, 8, 11, 14, 17, 20))


def test_an_imported_pdf_is_never_there_unread(lib):
    """The PDF was stored before its text. Stopped in between, the paper had a PDF nobody had read, and adding the file
    again said that it is in the library already."""
    pdf = make_pdf("How fast ions enter the sheath of a plasma", "They enter it at the Bohm speed or faster.")

    for n in range(1, 20):
        shutil.rmtree(lib.vault, ignore_errors=True)
        with lib.open() as lib.srv:
            lib.arm.write_text(json.dumps({"at": STEP, "nth": n}), encoding="utf-8")
            try:
                lib.add_pdf(pdf)
            except OSError:
                pass
            else:
                assert n > 4
                break
            finally:
                disarm(lib.arm)
        with lib.open() as lib.srv:
            lib.add_pdf(pdf)
            notes = lib.files("Papers")
            assert len(notes) == 1, notes
            got = lib.ask("GET", "/api/notes/" + lib.add_pdf(pdf))
            assert got["has_pdf"] and got["has_text"]


@pytest.mark.parametrize("attach", [False, True])
def test_a_pdf_saved_from_the_browser_is_never_there_unread(lib, attach):
    """As above, for the extension's "Save PDF", for a new paper and for one that is here without its PDF."""
    title, pdf = "Sheath physics of iodine", make_pdf("Sheath physics of iodine", "Ions enter the sheath at the Bohm speed.")
    told = 0
    for n in range(1, 30):
        shutil.rmtree(lib.vault, ignore_errors=True)
        with lib.open() as lib.srv:
            note = lib.ask("POST", "/api/notes", {"type": "paper", "title": title})["id"] if attach else ""
            lib.arm.write_text(json.dumps({"at": STEP, "nth": n}), encoding="utf-8")
            try:
                lib.add_pdf_from_the_browser(pdf, title, note)
                break
            except OSError:
                pass
            finally:
                disarm(lib.arm)
        with lib.open() as lib.srv:
            assert lib.files("text") or not lib.files("PDFs"), n
            if any(not f.endswith(".tmp") for f in lib.files("Papers")) and not lib.files("PDFs") and not attach:
                assert lib.told("without it: add the PDF again"), n
                told += 1
            got = lib.ask("GET", "/api/notes/" + lib.add_pdf_from_the_browser(pdf, title, note))
            assert got["has_pdf"] and got["has_text"]
            assert len([f for f in lib.files("Papers") if not f.endswith(".tmp")]) == 1
    assert n > 3 and (attach or told)


def test_an_article_saved_without_its_text_is_said(lib):
    page = {"url": "https://pub.example/a1", "title": "Linked paper", "authors": ["A B"], "text": "The text of the article. " * 100}

    def check(_):
        if not lib.files("text"):
            assert lib.told("saving “Linked paper”")
        lib.ask("POST", "/api/import/linked", page)
        assert lib.ask("GET", "/api/notes/linked-paper")["has_text"]
    lib.at_each_step(lambda: lib.ask("POST", "/api/notes", {"type": "note", "title": "x"})["id"], STEP,
                     lambda _: ("POST", "/api/import/linked", page), check)


def form(fields, files):
    cut = "----a-part-of-the-form"
    out = [f'--{cut}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode() for k, v in fields.items()]
    out += [f'--{cut}\r\nContent-Disposition: form-data; name="files"; filename="{n}"\r\n\r\n'.encode() + data + b"\r\n" for n, data in files]
    return b"".join(out) + f"--{cut}--\r\n".encode(), f"multipart/form-data; boundary={cut}"


def members(lib, name):
    slug = next(t["slug"] for t in lib.ask("GET", "/api/topics") if t["name"] == name)
    return sorted(i["id"] for g in lib.ask("GET", f"/api/topics/{slug}")["groups"] for i in g["items"])


def in_the_region(lib):
    x = lib.ask("POST", "/api/notes", {"type": "note", "title": "x"})["id"]
    lib.ask("POST", "/api/topics", {"name": "Lab", "members": [x]})


def test_a_scan_is_a_note_with_its_pages_or_not_there(lib):
    """Stopped in between, an empty note stayed without a word, and adding the scan again made a second one."""
    scan = form({"title": "Lab book page 12", "topic": "Lab"}, [("scan.pdf", make_pdf("Lab book", "Ran the source at 300 W."))])

    def check(_):
        notes = [t for t in lib.files("Notes") if t.startswith("Lab book")]
        if notes:
            nid = "lab-book-page-12"
            assert lib.ask("GET", f"/api/notes/{nid}")["has_pdf"] and nid in members(lib, "Lab")
        else:
            assert lib.told("adding the scan “Lab book page 12”. It is not in your library: add it again") and not lib.files("PDFs")
    lib.at_each_step(lambda: in_the_region(lib), STEP, lambda _: ("POST", "/api/import/handwritten", *scan), check)


def test_notes_imported_into_a_region_are_all_in_it_when_imported_again(lib):
    files = form({"topic": "Lab"}, [(f"n{k}.md", f"# Note {k}\n\ntext {k}".encode()) for k in range(2)])

    def check(_):
        assert lib.told("importing notes into “Lab”. Import the files again")
        lib.ask("POST", "/api/import/notes", *files)
        assert len([f for f in lib.files("Notes") if not f.endswith(".tmp")]) == 3
        assert members(lib, "Lab") == ["note-0", "note-1", "x"]
    lib.at_each_step(lambda: in_the_region(lib), STEP, lambda _: ("POST", "/api/import/notes", *files), check)


def test_a_paper_moved_to_another_region_is_in_that_one(lib):
    def prepare():
        p = lib.ask("POST", "/api/notes", {"type": "paper", "title": "Paper"})["id"]
        old, other, new = (lib.ask("POST", "/api/topics", {"name": n, "members": m})["slug"] for n, m in (("One", [p]), ("Two", [p]), ("Three", [])))
        return p, old, other, new

    def check(ids):
        got = {t["name"] for t in lib.ask("GET", f"/api/notes/{ids[0]}/regions")["topics"]}
        assert got == ({"Three"} if lib.told("moving “Paper” to another region") else {"One", "Two"})
        moved.append("Three" in got)
    moved = []
    lib.at_each_step(prepare, STEP, lambda ids: ("POST", f"/api/notes/{ids[0]}/region", {"to": ids[3], "out_of": [ids[1], ids[2]]}), check)
    assert moved.count(True) >= 4 and False in moved


def test_a_highlight_being_brought_back_has_its_links(lib):
    def prepare():
        p = lib.ask("POST", "/api/notes", {"type": "paper", "title": "P"})["id"]
        f = lib.ask("POST", "/api/notes", {"type": "fragment", "parent": p, "title": "hl", "quote": "q", "body": "my thought"})["id"]
        o = lib.ask("POST", "/api/notes", {"type": "note", "title": "Other"})["id"]
        lib.ask("POST", f"/api/notes/{o}/link", {"target": f})
        return f, o, lib.ask("DELETE", f"/api/fragments/{f}")["restore"]["token"]

    def check(ids):
        f, o, _ = ids
        assert lib.ask("GET", f"/api/notes/{o}")["links"] == [f] and lib.ask("GET", f"/api/notes/{f}")["links"] == [o]
        assert lib.told("bringing back “hl”")
    lib.at_each_step(prepare, STEP, lambda ids: ("POST", "/api/fragments/restore", {"token": ids[2]}), check, steps=range(1, 5))


def test_a_pdf_that_nobody_read_is_read_at_the_next_start(lib):
    """What an earlier version left when it was stopped: the PDF in its place, and nothing that was read from it."""
    with lib.open() as lib.srv:
        nid = lib.add_pdf(make_pdf("Sheath physics of iodine", "The zyzzyva of the ions enters the sheath at the Bohm speed."))
        scan = lib.ask("POST", "/api/notes", {"type": "note", "title": "A file that is no PDF"})["id"]
    (lib.vault / "text" / f"{nid}.txt").unlink()
    (lib.vault / "PDFs" / f"{scan}.pdf").write_bytes(b"%PDF-1.4 and then nothing")
    with lib.open() as lib.srv:
        assert lib.eventually(nid, "has_text")["has_text"]
        assert "zyzzyva" in (lib.vault / "text" / f"{nid}.txt").read_text(encoding="utf-8")
        assert not lib.ask("GET", f"/api/notes/{scan}")["has_text"]


def test_a_library_with_a_record_nobody_can_read_opens(lib):
    """What a newer version was doing, or a file that is no record: the app opens and says so once."""
    (lib.vault / "state").mkdir(parents=True, exist_ok=True)
    (lib.vault / "state" / "unfinished.json").write_text(json.dumps({"a": ["something new", {"x": 1}], "b": 3}), encoding="utf-8")
    with lib.open() as lib.srv:
        assert lib.told("something new")
    with lib.open() as lib.srv:
        assert not lib.told("something new")


def test_a_link_is_in_both_notes_or_in_neither(lib):
    def prepare():
        return [lib.ask("POST", "/api/notes", {"type": "note", "title": t})["id"] for t in ("One", "Two")]

    def check(ids):
        a, b = (lib.ask("GET", f"/api/notes/{i}")["links"] for i in ids)
        assert (a, b) in ((["two"], ["one"]), ([], []))
    lib.at_each_step(prepare, STEP, lambda ids: ("POST", f"/api/notes/{ids[0]}/link", {"target": ids[1]}), check)

    def linked():
        ids = prepare()
        lib.ask("POST", f"/api/notes/{ids[0]}/link", {"target": ids[1]})
        return ids
    shutil.rmtree(lib.vault)
    shutil.rmtree(lib.tmp / "seed")
    lib.at_each_step(linked, STEP, lambda ids: ("DELETE", f"/api/notes/{ids[0]}/link/{ids[1]}"), check)


def test_a_paper_left_without_the_pdf_it_was_added_from_is_said(lib):
    pdf = make_pdf("How fast ions enter the sheath of a plasma", "They enter it at the Bohm speed or faster.")
    without = 0
    for n in range(1, 30):
        shutil.rmtree(lib.vault, ignore_errors=True)
        with lib.open() as lib.srv:
            lib.arm.write_text(json.dumps({"at": STEP, "nth": n}), encoding="utf-8")
            try:
                lib.add_pdf(pdf)
                break
            except OSError:
                pass
            finally:
                disarm(lib.arm)
        with lib.open() as lib.srv:
            notes = [x for x in lib.ask("GET", "/api/graph")["nodes"] if x["type"] == "paper"]
            if notes and not lib.ask("GET", "/api/notes/" + notes[0]["id"])["has_pdf"]:
                without += 1
                told = [t for t in lib.ask("GET", "/api/status")["told"] if "without it: add the PDF again" in t["text"]]
                assert told and told[0]["note"] == notes[0]["id"], n
    assert without


def test_what_a_stopped_write_left_beside_a_note_goes_after_a_day(lib):
    (lib.vault / "Notes").mkdir(parents=True)
    old, new, mine = (lib.vault / "Notes" / n for n in (".One.md.tmp", ".Two.md.tmp", "Mine.md.tmp"))
    for p in (old, new, mine):
        p.write_text("half", encoding="utf-8")
    os.utime(old, (1, 1))
    os.utime(mine, (1, 1))
    with lib.open() as lib.srv:
        assert not old.exists() and new.exists() and mine.exists()


def test_an_import_from_zotero_that_was_cut_off_is_said(lib, tmp_path, monkeypatch):
    """What had come in was there, the rest was not, and nothing said so."""
    from test_zotero import build_zotero
    monkeypatch.setenv("RB_ZOTERO_DIR", str(build_zotero(tmp_path / "Zotero")))
    ask = ("POST", "/api/zotero/import", {"include_pdfs": True, "include_annotations": True})

    def done():
        job = lib.ask(*ask)["job_id"]
        for _ in range(200):
            got = lib.ask("GET", f"/api/zotero/jobs/{job}")
            if got["state"] != "running":
                return got["state"]
            time.sleep(0.1)
    with lib.open() as lib.srv:
        lib.arm.write_text(json.dumps({"at": "rename .*Papers/", "nth": 2}), encoding="utf-8")
        try:
            lib.ask(*ask)
        except OSError:
            pass  # (killed before it could answer)
        assert lib.srv.proc.wait(20) != 0
        disarm(lib.arm)
    with lib.open() as lib.srv:
        some = len(lib.files("Papers"))
        assert lib.told("importing from Zotero. Import from Zotero again")
        assert done() == "done"
        assert len(lib.files("Papers")) > some
    with lib.open() as lib.srv:
        assert not lib.told("importing from Zotero")


def test_a_pdf_being_added_to_a_paper_that_is_here_is_said(lib):
    pdf = make_pdf("Sheath physics", "Ions enter the sheath at the Bohm speed.")

    def check(nid):
        if not lib.ask("GET", f"/api/notes/{nid}")["has_pdf"]:
            assert lib.told("adding the PDF of “Sheath physics”. The paper is in your library without it: attach the PDF to it again")
        lib.ask("POST", f"/api/notes/{nid}/pdf", *form)
        n = lib.ask("GET", f"/api/notes/{nid}")
        assert n["has_pdf"] and n["has_text"]
    cut = "----a-part-of-the-form"
    form = (f'--{cut}\r\nContent-Disposition: form-data; name="file"; filename="a.pdf"\r\nContent-Type: application/pdf\r\n\r\n'.encode()
            + pdf + f"\r\n--{cut}--\r\n".encode(), f"multipart/form-data; boundary={cut}")
    lib.at_each_step(lambda: lib.ask("POST", "/api/notes", {"type": "paper", "title": "Sheath physics"})["id"], STEP,
                     lambda nid: ("POST", f"/api/notes/{nid}/pdf", *form), check)


def test_a_deleted_papers_pdf_you_keep_is_kept(lib):
    """Stopped after the PDF had gone to the trash and before the note had, the PDF stayed in the trash."""
    def check(nid):
        assert lib.files("Papers") == []
        assert lib.files("PDFs") == ["Removed from library/sheath-physics.pdf"], [str(p) for p in lib.vault.rglob("*.pdf")]
    lib.at_each_step(lambda: lib.add_pdf(make_pdf("Sheath physics", "Ions enter the sheath at the Bohm speed.")), r"(rename|remove) .*/vault/(?!\.index|\.versions)(?!.*unfinished)",
                     lambda nid: ("DELETE", f"/api/notes/{nid}?pdf=keep"), check)
