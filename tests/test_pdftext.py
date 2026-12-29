"""Reading text out of PDFs (app/pdftext.py): a paper's abstract comes from its PDF when no catalogue has one (APS
records on Crossref carry none), and the parser's child process hands back text the console code page can't spell.
"""
from __future__ import annotations

import json
import subprocess
import sys
import zlib
from pathlib import Path

import research_brain.pdftext as pdftext
from research_brain.pdftext import guess_abstract

from test_api import client, make_pdf  # noqa: F401  (fixture)

APS_ABSTRACT = [
    "The classical and quantum theories leading to the asymptotic Bethe formula of the stopping power of",
    "matter for charged particles heavier than the electron are briefly reviewed. Models and approximations for",
    "the practical calculation of various corrections that extend the validity range of the formula are described.",
    "The asymptotic formula and the associated shell correction were determined previously from an extensive",
    "database of atomic generalized oscillator strengths, calculated for an independent-electron model.",
]

# page 1 as pdftext.extract gives it for a Physical Review paper: no "Abstract" heading
APS_PAGE = "\n\n".join([
    "[[page 1]]", "PHYSICAL REVIEW A 106, 032809 (2022)",
    "Bethe stopping-power formula and its corrections", "Francesc Salvat *",
    "Facultat de Física, FQA and ICC, Universitat de Barcelona, Diagonal 645, 08028 Barcelona, Catalonia, Spain",
    "(Received 10 May 2022; accepted 29 August 2022; published 19 September 2022)",
    *APS_ABSTRACT,
    "DOI: 10.1103/PhysRevA.106.032809", "I. INTRODUCTION",
    "A fast charged particle in matter loses energy through interactions of different kinds, namely, inelastic",
    "collisions, i.e., interactions that produce electronic excitations of the material and many other things too.",
])


def test_guess_abstract_finds_the_abstract_block_on_page_one():
    """An unlabelled abstract between the authors and the first section; one after an "Abstract." heading that
    ends at Keywords; the first prose block rather than a later, longer one; and nothing on a page of short lines."""
    a = guess_abstract(APS_PAGE)
    assert a.startswith("The classical and quantum theories") and a.endswith("independent-electron model.")
    assert "DOI" not in a and "Barcelona" not in a and "fast charged particle" not in a

    text = "\n".join(["[[page 1]]", "A title of the paper here", "Some Author, Some University",
                      "Abstract. " + APS_ABSTRACT[0], *APS_ABSTRACT[1:], "Keywords: stopping power",
                      "1. Introduction", "Body text that must not be part of the abstract at all, not one bit."])
    a = guess_abstract(text)
    assert a.startswith("The classical") and "Keywords" not in a and "Body text" not in a

    # no Introduction heading: the block ending at "Keywords:" wins over the longer body text after it
    text = "\n\n".join(["[[page 1]]", "Plasma and Fusion Research: Letters", *APS_ABSTRACT, "Keywords:", "DOI:",
                        *(APS_ABSTRACT[::-1] * 3)])
    assert guess_abstract(text) == " ".join(APS_ABSTRACT)

    assert guess_abstract("[[page 1]]\nTitle\nAuthor\n\n[[page 2]]\nThe loss is L.") == ""


def _aps_pdf() -> bytes:
    return make_pdf("Bethe stopping-power formula and its corrections",
                    "\n".join(["Francesc Salvat", "Universitat de Barcelona, Barcelona, Spain",
                               "(Received 10 May 2022; accepted 29 August 2022)", "", *APS_ABSTRACT, "",
                               "DOI: 10.1103/PhysRevA.106.032809", "I. INTRODUCTION"]))


def test_imported_and_already_stored_papers_get_their_abstract_from_the_pdf(client):
    """An imported PDF gets its abstract at once; a stored paper without one gets it from fill_missing_abstracts
    at startup, and a second run has nothing left to do."""
    from research_brain import server
    r = client.post("/api/import/pdf", files={"file": ("bethe.pdf", _aps_pdf(), "application/pdf")})
    assert r.status_code == 201, r.text
    nid = r.json()["id"]
    n = client.get(f"/api/notes/{nid}").json()
    assert n["abstract"].startswith("The classical and quantum theories"), n["abstract"]
    n = server.store.get(nid)
    n["abstract"] = ""
    server.store.save(n)
    assert server.store.fill_missing_abstracts() == [nid]
    assert server.store.get(nid)["abstract"].startswith("The classical")
    assert server.store.fill_missing_abstracts() == []  # nothing left to do the second time


TEXT = "Electron temperature T∗e ≈ 5 eV, ∂n/∂t, α β γ"

# A stand-in for pypdfium2 (one page with TEXT), then the child entry point, with stdout as on Windows.
WRAPPER = r'''
import io, runpy, sys, types
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="cp1252")
TEXT = sys.argv.pop()
class _TP:
    def get_text_range(self): return TEXT
    def close(self): pass
class _Page:
    def get_textpage(self): return _TP()
    def close(self): pass
class _Doc:
    def __init__(self, path): pass
    def get_metadata_dict(self): return {"Title": ""}
    def __len__(self): return 1
    def __getitem__(self, i): return _Page()
    def close(self): pass
sys.modules["pypdfium2"] = types.SimpleNamespace(PdfDocument=_Doc)
sys.argv = sys.argv[1:]
runpy.run_path(sys.argv[0], run_name="__main__")
'''


def test_child_output_survives_a_cp1252_stdout(tmp_path):
    """On Windows a piped stdout is encoded with the locale code page (cp1252), so writing "∗" (U+2217), "≈" or
    Greek letters through sys.stdout raised UnicodeEncodeError and every such PDF failed to import. The child now
    writes UTF-8 bytes. This forces a cp1252 stdout on any platform to reproduce that."""
    pdf = tmp_path / "paper.pdf"
    pdf.write_bytes(b"%PDF-1.4\n")
    proc = subprocess.run([sys.executable, "-c", WRAPPER, str(Path(pdftext.__file__).resolve()), str(pdf), "5", TEXT],
                          capture_output=True, timeout=60)
    assert proc.returncode == 0, proc.stderr.decode("utf-8", "replace")
    out = json.loads(proc.stdout.decode("utf-8"))
    assert TEXT in out["text"]


def test_why_a_pdf_cant_be_read_in_plain_words(tmp_path):
    from research_brain.pdftext import why_unreadable

    def why(name, data, err=Exception("PdfStreamError: Stream has ended unexpectedly")):
        p = tmp_path / name
        p.write_bytes(data)
        return why_unreadable(p, err)

    assert "empty" in why("empty.pdf", b"")
    assert "web page" in why("login.pdf", b"<!DOCTYPE html><html><body>Sign in</body></html>")
    assert "zip" in why("doc.pdf", b"PK\x03\x04" + bytes(200))
    assert "something else" in why("noise.pdf", bytes(range(256)) * 4)
    assert "password" in why("locked.pdf", b"%PDF-1.7\n", Exception("FileNotDecryptedError: File has not been decrypted"))
    assert "damaged" in why("cut.pdf", b"%PDF-1.4\n1 0 obj <<")
    assert "couldn't be opened" in why_unreadable(tmp_path / "gone.pdf", Exception())
    for m in (why("a.pdf", b""), why("b.pdf", b"%PDF-1.4\n")):
        assert "Error" not in m and "pypdf" not in m


# ---------------------------------------------------------------- the limits on the child that parses a PDF
# Stand-ins for the parser, run as the child by pdftext._extract_in_child (the limits apply to them as to the
# real one). argv[1] is the PDF's path: a marker file beside it shows a stand-in that was never stopped.
import os  # noqa: E402
import time  # noqa: E402

import pytest  # noqa: E402

EATS_MEMORY = r'''
import sys, time
blocks = []
for i in range(80):                      # 4 GB in 50 MB steps, every page written to
    b = bytearray(50 << 20)
    for j in range(0, len(b), 4096):
        b[j] = 1 + (i + j) % 250
    blocks.append(b)
    time.sleep(0.05)
open(sys.argv[1] + ".survived", "w").write("held 4 GB")
'''
SPINS = "while True:\n    pass\n"
HOLDS_150_MB = r'''
import sys, time
b = bytearray(150 << 20)
for j in range(0, len(b), 4096):
    b[j] = 1 + j % 250
sys.stdout.write("ready\n"); sys.stdout.flush()
time.sleep(60)
'''


def _pages_pdf(n: int, lines: int = 40) -> bytes:
    import io

    from reportlab.lib.pagesizes import letter
    from reportlab.pdfgen import canvas
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=letter)
    for p in range(n):
        for k in range(lines):
            c.drawString(72, 740 - 14 * k, f"Sheath potential on page {p + 1}, line {k + 1}, marker P{p + 1}L{k + 1}.")
        c.showPage()
    c.save()
    return buf.getvalue()


def _script(tmp_path, name, source):
    p = tmp_path / name
    p.write_text(source, encoding="utf-8")
    pdf = tmp_path / "paper.pdf"
    if not pdf.exists():
        pdf.write_bytes(_pages_pdf(1))
    return p, pdf


def test_a_child_that_eats_memory_is_stopped_and_the_import_fails_cleanly(tmp_path, monkeypatch):
    """A parser that allocates far past RB_PDF_MAX_MEM_MB is stopped long before it gets there (the kernel's
    limit on Linux, the watching parent on macOS, the Job Object on Windows), extract's caller gets a PdfError
    about memory, and this process carries on."""
    script, pdf = _script(tmp_path, "eats.py", EATS_MEMORY)
    monkeypatch.setattr(pdftext, "MAX_MEM_MB", 512)
    monkeypatch.setattr(pdftext, "TIMEOUT", 60.0)
    t = time.monotonic()
    with pytest.raises(pdftext.PdfError, match="memory"):
        pdftext._extract_in_child(script, pdf)
    assert time.monotonic() - t < 30
    assert not Path(str(pdf) + ".survived").exists()
    # the same through extract() itself, the way tests/test_security.py swaps the child
    monkeypatch.setattr(pdftext, "__file__", str(script))
    with pytest.raises(pdftext.PdfError, match="memory"):
        pdftext.extract(pdf)
    assert not Path(str(pdf) + ".survived").exists()
    monkeypatch.undo()
    text, _ = pdftext.extract(pdf)  # and the next PDF is read as usual
    assert "marker P1L1." in text


@pytest.mark.skipif(sys.platform.startswith("linux"), reason="Linux limits memory in the kernel (RLIMIT_AS)")
def test_the_parent_can_read_how_much_memory_a_child_holds(tmp_path):
    """What the watching is built on (macOS; Windows when the job can't be made): a child holding 150 MB reads
    as at least that and less than a few times it, and a child that has ended reads as nothing."""
    script, _ = _script(tmp_path, "holds.py", HOLDS_150_MB)
    proc = subprocess.Popen([sys.executable, "-I", str(script)], stdout=subprocess.PIPE)
    try:
        assert proc.stdout.readline().strip() == b"ready"
        mem = pdftext._child_mem(proc)
        assert mem is not None and 150 << 20 <= mem < 600 << 20, mem
        if os.name == "posix":
            ps = pdftext._ps_mem(proc.pid)  # the fallback: resident memory from ps
            assert ps is not None and 100 << 20 <= ps < 600 << 20, ps
    finally:
        proc.kill()
        proc.wait()
        proc.stdout.close()
    if os.name == "posix":
        assert not pdftext._ps_mem(proc.pid)


@pytest.mark.skipif(sys.platform.startswith("linux"), reason="Linux limits memory in the kernel (RLIMIT_AS)")
def test_memory_is_still_watched_when_the_first_way_is_missing(tmp_path, monkeypatch):
    """macOS without proc_pid_rusage reads the child's memory from ps; Windows without a Job Object watches the
    child from the parent. Either way the child that eats memory is stopped."""
    script, pdf = _script(tmp_path, "eats.py", EATS_MEMORY)
    monkeypatch.setattr(pdftext, "MAX_MEM_MB", 512)
    monkeypatch.setattr(pdftext, "TIMEOUT", 60.0)
    if os.name == "nt":
        monkeypatch.setattr(pdftext, "_win_job", lambda handle: None)
    else:
        monkeypatch.setattr(pdftext, "_proc_pid_rusage", False)
    t = time.monotonic()
    with pytest.raises(pdftext.PdfError, match="memory"):
        pdftext._extract_in_child(script, pdf)
    assert time.monotonic() - t < 30
    assert not Path(str(pdf) + ".survived").exists()


@pytest.mark.skipif(os.name != "posix", reason="a limit of the Unix kernel")
def test_the_child_has_a_processor_limit_of_its_own(tmp_path):
    """The kernel's own stop, should research brain end before its deadline does the stopping."""
    script, pdf = _script(tmp_path, "says.py", "import resource, sys\n"
                          "open(sys.argv[1] + '.limit', 'w').write(str(resource.getrlimit(resource.RLIMIT_CPU)[0]))\n")
    with pytest.raises(pdftext.PdfError):    # it gives no text back
        pdftext._extract_in_child(script, pdf)
    limit = int(Path(str(pdf) + ".limit").read_text())
    assert pdftext.TIMEOUT < limit <= (pdftext.TIMEOUT + 5) * (os.cpu_count() or 1)


@pytest.mark.skipif(os.name != "posix", reason="a limit of the Unix kernel")
def test_on_linux_the_child_has_a_memory_limit_of_its_own(monkeypatch):
    import resource
    asked = {}
    monkeypatch.setattr(resource, "setrlimit", lambda what, limit: asked.update({what: limit}))
    monkeypatch.setattr(pdftext.sys, "platform", "linux")
    pdftext._limits()
    assert asked[resource.RLIMIT_AS] == (pdftext.MAX_MEM_MB << 20,) * 2


def test_a_child_that_never_finishes_hits_the_time_limit(tmp_path, monkeypatch):
    script, pdf = _script(tmp_path, "spins.py", SPINS)
    monkeypatch.setattr(pdftext, "TIMEOUT", 1.5)
    t = time.monotonic()
    with pytest.raises(pdftext.PdfError, match="took longer than 1 s"):
        pdftext._extract_in_child(script, pdf)
    assert time.monotonic() - t < 15


def test_a_normal_pdf_parses_under_the_limits_with_its_page_and_text_caps(tmp_path, monkeypatch):
    pdf = tmp_path / "five.pdf"
    pdf.write_bytes(_pages_pdf(5))
    looked = []
    real = pdftext._child_mem

    def look(proc):
        looked.append(real(proc))
        return looked[-1]
    monkeypatch.setattr(pdftext, "_child_mem", look)
    monkeypatch.setattr(pdftext, "WATCH_EVERY", 0.01)
    text, _ = pdftext.extract(pdf)
    assert all(f"[[page {n}]]" in text and f"marker P{n}L40." in text for n in range(1, 6))
    if sys.platform == "darwin":  # the parent looked while it parsed, and what it saw was far under the limit
        assert looked and all(m is None or m < pdftext.MAX_MEM_MB << 20 for m in looked)
    # the page cap: pages past max_pages are not read
    text, _ = pdftext.extract(pdf, max_pages=2)
    assert "[[page 2]]" in text and "marker P2L40." in text and "[[page 3]]" not in text and "P3L1." not in text
    # the text cap: no more than MAX_TEXT_CHARS characters come back, from the child and in-process
    monkeypatch.setattr(pdftext, "MAX_TEXT_CHARS", 300)
    text, _ = pdftext.extract(pdf)
    assert len(text) == 300 and text.startswith("[[page 1]]")
    assert len(pdftext.extract_inprocess(pdf)[0]) == 300
    # a parent that can't read the child's memory at all still reads the PDF
    monkeypatch.undo()
    monkeypatch.setattr(pdftext, "_child_mem", lambda proc: None)
    monkeypatch.setattr(pdftext, "WATCH_EVERY", 0.01)
    assert "marker P5L40." in pdftext.extract(pdf)[0]


def test_a_file_past_the_size_limit_is_refused_before_it_is_parsed(tmp_path, monkeypatch):
    """RB_PDF_MAX_FILE_MB: no child is started and nothing is parsed in-process for a file that large, and the
    reason is said in plain words (also by why_unreadable, which is what the import shows)."""
    from research_brain import pdfitems, slides_paperfig, pdftext as fresh  # another copy once a test has started the app
    big = tmp_path / "big.pdf"
    with open(big, "wb") as f:
        f.write(_pages_pdf(1))
        f.truncate(3 << 20)
    monkeypatch.setattr(pdftext, "MAX_FILE_MB", 2)
    monkeypatch.setattr(fresh, "MAX_FILE_MB", 2)

    def never(*a, **k):
        raise AssertionError("the parser was started")
    monkeypatch.setattr(pdftext.subprocess, "Popen", never)
    monkeypatch.setattr(pdftext, "extract_inprocess", never)
    for inprocess in ("0", "1"):
        monkeypatch.setenv("RB_PDF_INPROCESS", inprocess)
        with pytest.raises(pdftext.PdfError, match="3 MB, larger than the 2 MB") as e:
            pdftext.extract(big)
        assert pdftext.why_unreadable(big, e.value) == str(e.value)
        for read in (pdfitems.extract, slides_paperfig.locate, lambda p: slides_paperfig.crop(p, 1)):  # the other two that start one
            with pytest.raises(fresh.PdfError, match="too large to read"):
                read(big)
    monkeypatch.undo()
    monkeypatch.setattr(pdftext, "MAX_FILE_MB", 4)  # under the limit it is read
    assert "marker P1L1." in pdftext.extract(big)[0]
    monkeypatch.setattr(pdftext, "MAX_FILE_MB", 0)  # 0: no limit
    assert pdftext._too_large(10 << 30) == ""


# ---- Windows: the Job Object (these run on the Windows jobs of .github/workflows/tests.yml)
@pytest.mark.skipif(os.name != "nt", reason="the Job Object is how Windows limits the child")
def test_windows_job_object_stops_a_child_at_its_memory_limit(tmp_path, monkeypatch):
    """The job is really made and the child put in it, and it is the job (not the watching parent, which is off
    when there is a job) that refuses the child its memory: the child ends with MemoryError, far short of 4 GB."""
    script, pdf = _script(tmp_path, "eats.py", EATS_MEMORY)
    jobs, looks = [], []
    real = pdftext._win_job

    def make(handle):
        jobs.append(real(handle))
        return jobs[-1]
    monkeypatch.setattr(pdftext, "_win_job", make)
    monkeypatch.setattr(pdftext, "_child_mem", lambda proc: looks.append(1))
    monkeypatch.setattr(pdftext, "MAX_MEM_MB", 512)
    monkeypatch.setattr(pdftext, "TIMEOUT", 60.0)
    t = time.monotonic()
    with pytest.raises(pdftext.PdfError, match="memory"):
        pdftext._extract_in_child(script, pdf)
    assert time.monotonic() - t < 30
    assert len(jobs) == 1 and jobs[0], "the Job Object could not be made"
    assert not looks, "with a job the parent does not poll"
    assert not Path(str(pdf) + ".survived").exists()
    # and a normal PDF is read inside a job, its answer coming back through the file
    monkeypatch.setattr(pdftext, "MAX_MEM_MB", 2048)
    assert "marker P1L1." in pdftext.extract(pdf)[0]
    assert len(jobs) == 2 and jobs[1]


@pytest.mark.skipif(os.name != "nt", reason="the Job Object is how Windows limits the child")
def test_windows_job_object_ends_a_child_at_its_cpu_time_and_with_the_job(tmp_path, monkeypatch):
    """The job's per-process CPU time (RB_PDF_TIMEOUT + 5 s; here 1 s) ends a spinning child with the exit code
    extract() reads as "out of time", and closing the job ends a child that is still running."""
    script, _ = _script(tmp_path, "spins.py", SPINS)
    monkeypatch.setattr(pdftext, "TIMEOUT", -4.0)  # int(-4) + 5 = 1 s of CPU
    proc = subprocess.Popen([sys.executable, "-I", str(script)], creationflags=subprocess.CREATE_NO_WINDOW)
    job = None
    try:
        job = pdftext._win_job(int(proc._handle))
        assert job
        code = proc.wait(timeout=30)
        # STATUS_QUOTA_EXCEEDED is what Windows gives (Server 2025, Windows 11 Arm); its documentation names
        # ERROR_NOT_ENOUGH_QUOTA (1816)
        assert code in (0xC0000044, 1816), f"ended with exit code {code} ({code:#x}), not one read as out of time"
    finally:
        proc.kill()
        if job:
            pdftext._win_close(job)
    monkeypatch.setattr(pdftext, "TIMEOUT", 600.0)
    proc = subprocess.Popen([sys.executable, "-I", str(script)], creationflags=subprocess.CREATE_NO_WINDOW)
    try:
        job = pdftext._win_job(int(proc._handle))
        assert job and proc.poll() is None
        pdftext._win_close(job)  # kill on close
        proc.wait(timeout=30)  # it ended with the job (Windows reports exit code 0 for a child ended this way)
    finally:
        proc.kill()


def _raw_pdf(catalog=b"", page=b"", box=b"0 0 612 792", content=b"BT /F1 14 Tf 50 700 Td (Sheath physics) Tj ET", filters=b"", count=b"1", start=b""):
    objs = [b"<</Type/Catalog/Pages 2 0 R" + catalog + b">>", b"<</Type/Pages/Kids[3 0 R]/Count " + count + b">>",
            b"<</Type/Page/Parent 2 0 R/MediaBox[" + box + b"]/Contents 4 0 R/Resources<</Font<</F1 5 0 R>>/XObject<</X 6 0 R>>>>" + page + b">>",
            b"<</Length %d%s>>stream\n%s\nendstream" % (len(content), filters, content), b"<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>",
            b"<</Type/XObject/Subtype/Form/BBox[0 0 9 9]/Resources<</XObject<</X 6 0 R>>>>/Length 11>>stream\n/X Do /X Do\nendstream"]
    out, at = b"%PDF-1.5\n", []
    for n, o in enumerate(objs, 1):
        at.append(len(out))
        out += b"%d 0 obj\n%s\nendobj\n" % (n, o)
    table = b"xref\n0 7\n0000000000 65535 f \n" + b"".join(b"%010d 00000 n \n" % a for a in at)
    return out + table + b"trailer<</Size 7/Root 1 0 R>>\nstartxref\n" + start + b"%d\n%%%%EOF" % len(out)


@pytest.mark.parametrize("what, raw, why", [
    ("javascript", _raw_pdf(catalog=b"/OpenAction<</S/JavaScript/JS(app.alert(1))>>"), ""),
    ("launch", _raw_pdf(catalog=b"/OpenAction<</S/Launch/F(/bin/sh)>>"), ""),
    ("a page miles wide", _raw_pdf(box=b"0 0 2147483647 2147483647"), ""),
    ("no page box", _raw_pdf(box=b"0 0 0 0"), ""),
    ("a wrong table", _raw_pdf(start=b"9"), ""),
    ("a page count that lies", _raw_pdf(count=b"999999999"), ""),
    ("packed text without end", _raw_pdf(content=zlib.compress(b"BT /F1 9 Tf 1 1 Td (aaaaaaaaaaaaaaaa) Tj ET\n" * 1_500_000), filters=b"/Filter/FlateDecode"), "more time or memory"),
    ("a drawing that draws itself", _raw_pdf(content=b"/X Do"), "more time or memory"),
    ("cut short", _raw_pdf()[:300], "damaged or cut short"),
], ids=lambda v: v if isinstance(v, str) and " " in v or v in ("javascript", "launch") else "")
def test_a_hostile_pdf_is_read_or_refused_in_words(what, raw, why, tmp_path, monkeypatch):
    """Read with nothing in it run, or refused within the limits with the reason."""
    from research_brain import pdftext
    monkeypatch.setattr(pdftext, "TIMEOUT", 30.0)
    monkeypatch.setattr(pdftext, "MAX_MEM_MB", 700)
    p = tmp_path / "x.pdf"
    p.write_bytes(raw)
    if not why:
        assert "Sheath physics" in pdftext.extract(p)[0]
        return
    error = None
    try:
        assert "Sheath" not in pdftext.extract(p)[0]
        said = why if what == "a drawing that draws itself" else ""  # (Linux's reader may stop the loop itself: nothing drawn)
    except Exception as e:  # noqa: BLE001
        error, said = e, pdftext.why_unreadable(p, e)
    assert why in said, repr(error)


def test_a_child_that_a_library_ended_ran_out_and_one_with_an_error_did_not(tmp_path):
    """glibc ends a program it can't get memory for with exit code 127, and no error of Python's."""
    child = tmp_path / "child.py"
    for code, limit in ((127, True), (3, True), (1, False)):
        child.write_text(f"import os, sys\nprint('cannot allocate memory for thread-local data: ABORT', file=sys.stderr, flush=True)\nos._exit({code})", encoding="utf-8")
        with pytest.raises(pdftext.PdfError) as e:
            pdftext._extract_in_child(child, tmp_path / "x.pdf")
        assert isinstance(e.value, pdftext.PdfLimit) is limit, code


@pytest.mark.skipif(sys.platform == "darwin", reason="a Mac refuses no memory: the parent ends the child")
def test_whatever_fails_first_when_no_more_memory_is_given_is_told_as_that(tmp_path, monkeypatch):
    """Not every failure at the limit is a MemoryError: such a PDF was called damaged, "download it again"."""
    from research_brain import pdftext
    child = tmp_path / "child.py"
    child.write_text(Path(pdftext.__file__).read_text(encoding="utf-8").replace(
        'if __name__ == "__main__":', "def extract_inprocess(path, *_a):\n    held = bytearray(int(path.stem) << 20)\n"
        "    raise ImportError('failed to map segment')\n\n\nif __name__ == \"__main__\":", 1), encoding="utf-8")
    monkeypatch.setattr(pdftext, "MAX_MEM_MB", 700)
    with pytest.raises(pdftext.PdfLimit):
        pdftext._extract_in_child(child, tmp_path / "500.pdf")
    with pytest.raises(pdftext.PdfError, match="failed to map") as e:
        pdftext._extract_in_child(child, tmp_path / "1.pdf")
    assert not isinstance(e.value, pdftext.PdfLimit)
