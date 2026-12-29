"""PDF → plain text (with page markers) and a best-guess title.

PDFs come from the internet, so parsing one is treated as untrusted work: extract() runs the parser in a
separate, short-lived Python process with a time limit (RB_PDF_TIMEOUT, default 120 s), a CPU limit and a
memory limit (RB_PDF_MAX_MEM_MB, default 2048; 0 turns it off). A PDF that hangs the parser, loops, or
inflates to gigabytes (a decompression bomb) kills only that process; the import fails with a clear
message and the server carries on. A file larger than RB_PDF_MAX_FILE_MB (default 1024; 0 turns it off) is
refused before it is parsed, and the extracted text is capped at MAX_TEXT_CHARS.

How the memory and CPU limits are kept differs by system:
- Linux: RLIMIT_AS and RLIMIT_CPU, set in the child before it starts.
- macOS: RLIMIT_CPU. The kernel refuses a useful RLIMIT_AS, RLIMIT_DATA or RLIMIT_RSS (measured on Darwin 25,
  Apple Silicon: setrlimit fails for anything below the address space a process already reserves, and a value
  it accepts is not enforced), so extract() watches the child's memory every 100 ms and kills it past the limit.
- Windows: a Job Object with a per-process memory limit, a per-process CPU time limit and kill-on-close. If the
  job can't be set up, the same watching as on macOS.
These limits stop a runaway file (time, memory, size). They are not a sandbox: the child runs as the same
user, with the same access to files and the network.
RB_PDF_INPROCESS=1 parses in the server process instead (faster; for debugging).

This file is also the child's entry point (`python -I app/pdftext.py <pdf>`), so it imports only the
standard library at the top.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path

TIMEOUT = float(os.environ.get("RB_PDF_TIMEOUT", "120"))
MAX_MEM_MB = int(os.environ.get("RB_PDF_MAX_MEM_MB", "2048"))
MAX_FILE_MB = int(os.environ.get("RB_PDF_MAX_FILE_MB", "1024"))
MAX_TEXT_CHARS = int(os.environ.get("RB_PDF_MAX_CHARS", str(4_000_000)))
WATCH_EVERY = 0.1  # seconds between two looks at the child's memory (macOS; Windows without a job)


class PdfError(ValueError):
    """The PDF couldn't be read safely (parser crashed, ran out of time or memory)."""


class PdfLimit(PdfError):
    """Reading it took more time or memory than one PDF gets."""


def _limits():  # runs in the child between fork and exec
    try:
        import resource
        # the kernel's own stop, should this program die before its deadline does the stopping. Processor time is
        # counted on every core at once: a recogniser on four cores uses the 120 s in 30, and was killed on a slow
        # computer well inside its time (a virtual Mac with no graphics chip). So it is the time on every core.
        cpu = (int(TIMEOUT) + 5) * max(1, os.cpu_count() or 1)
        resource.setrlimit(resource.RLIMIT_CPU, (cpu, cpu))
        if sys.platform.startswith("linux") and MAX_MEM_MB > 0:
            mem = MAX_MEM_MB << 20
            resource.setrlimit(resource.RLIMIT_AS, (mem, mem))
        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    except Exception:
        pass


# ---- the child's memory, read from outside (macOS, and Windows when the job couldn't be made)
_proc_pid_rusage = None  # False once it turned out not to be there


def _mac_mem(pid: int) -> int | None:
    """The memory a process holds on macOS, in bytes: its physical footprint (which counts compressed pages,
    as Activity Monitor does) or its resident size, whichever is larger. None if it can't be read."""
    global _proc_pid_rusage
    if _proc_pid_rusage is False:
        return None
    try:
        import ctypes
        if _proc_pid_rusage is None:
            try:
                lib = ctypes.CDLL("/usr/lib/libproc.dylib", use_errno=True)
            except OSError:
                lib = ctypes.CDLL(None, use_errno=True)
            fn = lib.proc_pid_rusage
            fn.argtypes = [ctypes.c_int, ctypes.c_int, ctypes.c_void_p]
            fn.restype = ctypes.c_int
            _proc_pid_rusage = fn
        # struct rusage_info_v0: uuid[16], then ten uint64: user time, system time, package idle wakeups,
        # interrupt wakeups, pageins, wired size, resident size, physical footprint, start, exit
        buf = (ctypes.c_uint64 * 12)()
        if _proc_pid_rusage(pid, 0, ctypes.byref(buf)) != 0:
            return None
        return max(int(buf[8]), int(buf[9]))
    except Exception:
        _proc_pid_rusage = False
        return None


def _ps_mem(pid: int) -> int | None:
    """Resident memory from ps, in bytes (any Unix; used when the system call above is not there)."""
    try:
        out = subprocess.run(["ps", "-o", "rss=", "-p", str(pid)], capture_output=True, timeout=5,
                             stdin=subprocess.DEVNULL).stdout
        return int(out.split()[0]) << 10
    except Exception:
        return None


def _win_mem(handle: int, peak: bool = False) -> int | None:
    """What a Windows process has committed (or holds in memory, if that is more), in bytes. `peak`: the most it ever
    did, which can be read after it ended too."""
    try:
        import ctypes
        from ctypes import wintypes

        class Counters(ctypes.Structure):  # PROCESS_MEMORY_COUNTERS_EX
            _fields_ = [("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD)] + [
                (n, ctypes.c_size_t) for n in ("PeakWorkingSetSize", "WorkingSetSize", "QuotaPeakPagedPoolUsage",
                                               "QuotaPagedPoolUsage", "QuotaPeakNonPagedPoolUsage",
                                               "QuotaNonPagedPoolUsage", "PagefileUsage", "PeakPagefileUsage",
                                               "PrivateUsage")]

        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        fn = k32.K32GetProcessMemoryInfo
        fn.argtypes = [wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD]
        fn.restype = wintypes.BOOL
        c = Counters()
        c.cb = ctypes.sizeof(c)
        if not fn(handle, ctypes.byref(c), c.cb):
            return None
        if peak:
            return max(int(c.PeakWorkingSetSize), int(c.PeakPagefileUsage))
        return max(int(c.WorkingSetSize), int(c.PagefileUsage), int(c.PrivateUsage))
    except Exception:
        return None


def _child_mem(proc) -> int | None:
    """The memory the child holds now, in bytes, or None when it can't be read (it has ended, say)."""
    if os.name == "nt":
        return _win_mem(int(proc._handle))
    if sys.platform == "darwin":
        m = _mac_mem(proc.pid)
        if m is not None or _proc_pid_rusage is not False:
            return m
    return _ps_mem(proc.pid)


# ---- Windows: a Job Object holds the child to its memory and CPU time, and ends it with the job
_JOB_LIMIT_PROCESS_TIME, _JOB_LIMIT_PROCESS_MEMORY, _JOB_LIMIT_KILL_ON_CLOSE = 0x2, 0x100, 0x2000
# The exit code of a process ended at its job's time limit: STATUS_QUOTA_EXCEEDED (0xC0000044) is what Windows
# gives (seen on Windows Server 2025 and Windows 11 Arm); its documentation names ERROR_NOT_ENOUGH_QUOTA (1816).
_WIN_OUT_OF_QUOTA = (0xC0000044, 1816)


def _win_job(handle: int):
    """Put the process behind `handle` into a new Job Object with the limits, and return the job's handle (to
    close when the child is done). None if any step fails: the caller then watches the child's memory itself."""
    try:
        import ctypes
        from ctypes import wintypes

        class Basic(ctypes.Structure):  # JOBOBJECT_BASIC_LIMIT_INFORMATION
            _fields_ = [("PerProcessUserTimeLimit", ctypes.c_int64), ("PerJobUserTimeLimit", ctypes.c_int64),
                        ("LimitFlags", wintypes.DWORD), ("MinimumWorkingSetSize", ctypes.c_size_t),
                        ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", wintypes.DWORD),
                        ("Affinity", ctypes.c_size_t), ("PriorityClass", wintypes.DWORD),
                        ("SchedulingClass", wintypes.DWORD)]

        class Io(ctypes.Structure):  # IO_COUNTERS
            _fields_ = [(n, ctypes.c_uint64) for n in ("ReadOperationCount", "WriteOperationCount",
                                                       "OtherOperationCount", "ReadTransferCount",
                                                       "WriteTransferCount", "OtherTransferCount")]

        class Extended(ctypes.Structure):  # JOBOBJECT_EXTENDED_LIMIT_INFORMATION
            _fields_ = [("BasicLimitInformation", Basic), ("IoInfo", Io), ("ProcessMemoryLimit", ctypes.c_size_t),
                        ("JobMemoryLimit", ctypes.c_size_t), ("PeakProcessMemoryUsed", ctypes.c_size_t),
                        ("PeakJobMemoryUsed", ctypes.c_size_t)]

        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
        k32.CreateJobObjectW.restype = wintypes.HANDLE
        k32.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
        k32.SetInformationJobObject.restype = wintypes.BOOL
        k32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
        k32.AssignProcessToJobObject.restype = wintypes.BOOL
        k32.CloseHandle.argtypes = [wintypes.HANDLE]
        k32.CloseHandle.restype = wintypes.BOOL
        job = k32.CreateJobObjectW(None, None)
        if not job:
            return None
        info = Extended()
        info.BasicLimitInformation.LimitFlags = _JOB_LIMIT_KILL_ON_CLOSE | _JOB_LIMIT_PROCESS_TIME
        info.BasicLimitInformation.PerProcessUserTimeLimit = (int(TIMEOUT) + 5) * 10_000_000  # in 100 ns
        if MAX_MEM_MB > 0:
            info.BasicLimitInformation.LimitFlags |= _JOB_LIMIT_PROCESS_MEMORY
            info.ProcessMemoryLimit = MAX_MEM_MB << 20
        if not (k32.SetInformationJobObject(job, 9, ctypes.byref(info), ctypes.sizeof(info))  # 9: extended limits
                and k32.AssignProcessToJobObject(job, handle)):
            k32.CloseHandle(job)
            return None
        return job
    except Exception:
        return None


def _win_close(job) -> None:
    try:
        import ctypes
        from ctypes import wintypes
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.CloseHandle.argtypes = [wintypes.HANDLE]
        k32.CloseHandle(job)
    except Exception:
        pass


def _too_large(size: int) -> str:
    """Why a file of `size` bytes is refused for its size ('' when it isn't)."""
    if MAX_FILE_MB > 0 and size > MAX_FILE_MB << 20:
        return f"the file is {size >> 20:,} MB, larger than the {MAX_FILE_MB:,} MB the app reads as one PDF"
    return ""


def extract(path: Path, max_pages: int = 80, info: dict | None = None) -> tuple[str, str]:
    """Return (text, metadata_title). Text has '[[page N]]' markers so Claude can cite pages.
    Parses in a limited child process (see the module docstring); raises PdfError if it fails.
    `info`, if given, is filled with identifiers from the PDF's document info and XMP metadata
    ({"xmp_doi", "info_doi", "subject", "xmp_arxiv"}; app/metadata.ids_from_pdf_info reads them)."""
    try:
        big = _too_large(os.path.getsize(path))
    except OSError:
        big = ""  # not there, or not readable: the parser says so
    if big:
        raise PdfError(big)
    if os.environ.get("RB_PDF_INPROCESS") == "1":
        return extract_inprocess(path, max_pages, info)
    return _extract_in_child(Path(__file__).resolve(), path, max_pages, info)


class NoChild(PdfError):
    """No process could be started at all."""


def _extract_in_child(script: Path, path: Path, max_pages: int = 80, info: dict | None = None) -> tuple[str, str]:
    """extract() once the file's size is accepted: run `script` (this file; the tests pass a stand-in that
    hangs or eats memory) as the child, under the limits. No argument or setting turns the limits off."""
    try:
        answer = run_limited(script, [str(path), str(max_pages)])
    except NoChild:  # couldn't start a process at all: parse here rather than fail every import
        return extract_inprocess(path, max_pages, info)
    try:
        out = json.loads(answer.decode("utf-8"))
        if info is not None and isinstance(out.get("info"), dict):
            info.update({str(k): str(v)[:2000] for k, v in out["info"].items() if v})
        return str(out["text"])[:MAX_TEXT_CHARS], str(out["title"])[:500]
    except (ValueError, KeyError, TypeError):
        raise PdfError("the PDF parser returned nothing usable")


def run_limited(script: Path, args: list[str], stop=None) -> bytes:
    """Run `python -I script args...` as a short-lived child under the limits of the module docstring (time,
    CPU, memory) and return what it answered (its standard output; on Windows the file named in RB_PDF_OUT).
    Other work on a PDF that came from the internet runs through here too (app/ocr.py). `stop`, a
    threading.Event, ends the child early when it is set (PdfError "stopped"). Raises PdfError, or NoChild
    when no process could be started."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("PYTHON")}
    # the child needs the app's own site-packages (pypdfium2, pypdf) but nothing from the current directory
    here = Path(__file__).resolve().parent
    env["RB_PDF_SYS_PATH"] = json.dumps([p for p in sys.path if p and Path(p).is_dir()
                                         and Path(p).resolve() not in (here, here.parent)])
    # Opened from the Windows Start menu the app runs under pythonw.exe, and so does this child: a program with no
    # console may be given no standard output at all. There its answer goes through a file, and no window appears.
    out_file = None
    if os.name == "nt":
        fd, out_file = tempfile.mkstemp(prefix="rb_pdf_", suffix=".json")
        os.close(fd)
        env["RB_PDF_OUT"] = out_file
    job = None
    try:
        try:
            proc = subprocess.Popen([sys.executable, "-I", str(script), *args],
                                    stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env, stdin=subprocess.DEVNULL,
                                    preexec_fn=_limits if os.name == "posix" else None,
                                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except OSError as e:
            raise NoChild(f"no process could be started ({e})")
        if os.name == "nt":
            job = _win_job(int(proc._handle))
        # Linux has its limit in the kernel and Windows in the job; elsewhere the memory is watched from here
        cap = MAX_MEM_MB << 20 if MAX_MEM_MB > 0 and not sys.platform.startswith("linux") and job is None else 0
        deadline = time.monotonic() + TIMEOUT
        over = False
        while True:
            left = deadline - time.monotonic()
            try:
                stdout, stderr = proc.communicate(timeout=max(0.0, min(left, WATCH_EVERY) if cap or stop else left))
                break
            except subprocess.TimeoutExpired:
                late = time.monotonic() >= deadline
                stopped = not late and stop is not None and stop.is_set()
                over = not late and not stopped and bool(cap) and (_child_mem(proc) or 0) > cap
                if late or over or stopped:
                    proc.kill()
                    stdout, stderr = proc.communicate()
                    if late:
                        raise PdfLimit(f"reading it took longer than {int(TIMEOUT)} s")
                    if stopped:
                        raise PdfError("stopped")
                    break
        answer = stdout
        if out_file:
            try:
                answer = Path(out_file).read_bytes() or answer
            except OSError:
                pass
    finally:
        if job:
            _win_close(job)
        if out_file:
            try:
                os.unlink(out_file)
            except OSError:
                pass
    if over:
        raise PdfLimit("the PDF parser ran out of time or memory")
    if proc.returncode != 0:
        tail = (stderr or b"").decode("utf-8", "replace").strip().splitlines()[-1:] or [f"exit {proc.returncode}"]
        # killed by a signal (the CPU or memory limit, a crash); on Windows ended by the job at its time limit,
        # or crashed (an NTSTATUS exit code), as the parser does when an allocation is refused
        died = proc.returncode < 0 or (os.name == "nt" and (proc.returncode in _WIN_OUT_OF_QUOTA
                                                            or proc.returncode >= 0x80000000))
        # refused more memory, anything can fail first (a lock, a module): on Linux the child says so itself (_ran_short)
        short = os.name == "nt" and MAX_MEM_MB > 0 and (_win_mem(int(proc._handle), peak=True) or 0) > MAX_MEM_MB << 19
        if died or short or "MemoryError" in tail[0]:
            # how it ended, for the log: the person is told "time or memory", and the two could not be told apart
            # from a crash when the Mac build machine's reader was killed once in the 2.11.23 release
            import logging
            logging.getLogger(__name__).warning("the limited child ended with %s (a negative number is the signal that "
                                                "killed it); its last line: %s", proc.returncode, tail[0][:300])
            raise PdfLimit("the PDF parser ran out of time or memory")
        if "not been decrypted" in tail[0] or "password" in tail[0].lower():
            raise PdfError("it needs a password. Open it, save a copy without one (print to PDF), and add that")
        raise PdfError(tail[0][:200])
    return answer


_XMP_DOI = (r"<prism:doi>\s*([^<\s]+)", r"<pdfx:doi>\s*([^<\s]+)", r"<crossmark:DOI>\s*([^<\s]+)",
            r"prism:doi=\"([^\"]+)\"", r"pdfx:doi=\"([^\"]+)\"", r"<dc:identifier>[\s\S]{0,200}?(?:doi:|doi\.org/)?(10\.\d{4,9}/[^<\s]+)",
            r"<rdf:li>\s*(?:doi:|https?://doi\.org/)(10\.\d{4,9}/[^<\s]+)")


def why_unreadable(path: Path, error: BaseException | str = "") -> str:
    """Why a PDF couldn't be read, in plain words (shown to you when it's refused), from the file itself and
    the error reading it gave."""
    try:
        with open(path, "rb") as f:
            head = f.read(2048)
        size = os.path.getsize(path)
    except OSError:
        return "the file couldn't be opened (it may have been moved, or another program has it locked)"
    if _too_large(size):
        return _too_large(size)
    if size == 0:
        return "the file is empty (0 bytes), perhaps a download or copy that didn't finish"
    if b"%PDF" not in head[:1024]:
        low = head.lstrip().lower()
        if low.startswith((b"<!doctype html", b"<html", b"<head", b"<?xml")) or b"<html" in low[:512]:
            return "it isn't really a PDF: it's a web page saved with a .pdf name (often a login or download page)"
        if head[:2] == b"PK":
            return "it isn't really a PDF: it's a zip file (or a Word or similar document) with a .pdf name"
        return "it isn't really a PDF: the file holds something else under a .pdf name"
    if isinstance(error, PdfLimit):
        return "reading it takes more time or memory than one PDF may have (it may be damaged, or made to crash the app)"
    msg = f"{type(error).__name__}: {error}".lower() if isinstance(error, BaseException) else str(error).lower()
    if "password" in msg or "decrypt" in msg or "encrypt" in msg:
        return "it's locked with a password; open it, save an unlocked copy and add that"
    return "the PDF is damaged or cut short, perhaps a download that didn't finish; download it again"


def pdf_info(path: Path) -> dict:
    """Identifiers the PDF declares about itself: XMP (prism:doi, pdfx:doi, crossmark:DOI, dc:identifier) and
    the document info dictionary (/doi, /Subject, /Author, /Title). Only small strings come back."""
    out: dict = {}
    try:
        from pypdf import PdfReader
        reader = PdfReader(str(path))
        meta = reader.metadata or {}
        for k, v in meta.items():
            kk = str(k).lower().lstrip("/")
            if kk in ("doi", "prism:doi") and v:
                out["info_doi"] = str(v)[:300]
            elif kk == "subject" and v:
                out["subject"] = str(v)[:1000]
            elif kk == "author" and v:  # the authors as the PDF declares them (app/details.py checks them on the page)
                out["author"] = str(v)[:500]
            elif kk == "title" and v:
                out["title"] = str(v)[:500]
        root = reader.trailer.get("/Root")
        xmp = root.get_object().get("/Metadata") if root is not None else None
        raw = xmp.get_object().get_data()[:400_000].decode("utf-8", "replace") if xmp is not None else ""
        for rx in _XMP_DOI:
            m = re.search(rx, raw, re.I)
            if m:
                out["xmp_doi"] = m.group(1)[:300]
                break
        m = re.search(r"arXiv:\s*(\d{4}\.\d{4,5})", raw)
        if m:
            out["xmp_arxiv"] = m.group(1)
    except Exception:
        pass
    return out


def extract_inprocess(path: Path, max_pages: int = 80, info: dict | None = None) -> tuple[str, str]:
    """extract() without the child process."""
    if info is not None:
        info.update(pdf_info(path))
    pages: list[str] = []
    meta_title = ""
    try:
        import pypdfium2 as pdfium
        # a path past 260 characters (app/fsio.long) is read here, which Python can do: PDFium can't open it
        pdf = pdfium.PdfDocument(Path(path).read_bytes() if str(path).startswith("\\\\?\\") else str(path))
        try:
            meta_title = (pdf.get_metadata_dict() or {}).get("Title", "") or ""
        except Exception:
            meta_title = ""
        try:  # the line set in the largest type near the top of page 1: the title, usually
            layout = _layout_title(pdf[0]) if len(pdf) else ""
        except Exception:
            layout = ""
        if info is not None and layout:
            info["layout_title"] = layout
        meta_title = best_title(_clean_title(meta_title), layout)
        for i in range(min(len(pdf), max_pages)):
            page = pdf[i]
            tp = page.get_textpage()
            pages.append(_equation_anchors(page, tp, i + 1) or tp.get_text_range() or "")
            tp.close()
            page.close()
        pdf.close()
    except Exception:
        pages = []
        from pypdf import PdfReader
        reader = PdfReader(str(path))
        try:
            meta_title = (reader.metadata.title if reader.metadata else "") or ""
        except Exception:
            meta_title = ""
        for page in reader.pages[:max_pages]:
            try:
                pages.append(page.extract_text() or "")
            except Exception:
                pages.append("")
    text = "\n\n".join(f"[[page {i + 1}]]\n{_clean(t)}" for i, t in enumerate(pages))
    return text[:MAX_TEXT_CHARS], _clean_title(meta_title)


_layout_mods = None  # (pdflayout, pdftables, pdfequations), False once they turned out not to load


def _equation_anchors(page, tp, number: int) -> str | None:
    """The page's text with each displayed equation's run of characters (which text extraction mangles)
    replaced by an anchor, [Eq. (7), p. 4], that the app resolves to a picture of the equation cropped from
    the page (app/pdfequations.py, app/pdfitems.py). None when the page has no displayed equation, or anything
    at all goes wrong: then the text is the page's as it is. RB_PDF_EQUATIONS=0 turns it off."""
    global _layout_mods
    if _layout_mods is False or os.environ.get("RB_PDF_EQUATIONS") == "0":
        return None
    try:
        if _layout_mods is None:
            if __package__:
                from . import pdfequations, pdflayout, pdftables
                _layout_mods = (pdflayout, pdftables, pdfequations)
            else:  # the child process: by path, beside this file
                import importlib.util
                spec = importlib.util.spec_from_file_location("rb_pdflayout", Path(__file__).resolve().with_name("pdflayout.py"))
                lay = importlib.util.module_from_spec(spec)
                sys.modules["rb_pdflayout"] = lay
                spec.loader.exec_module(lay)
                _layout_mods = (lay, lay.sibling("pdftables"), lay.sibling("pdfequations"))
    except Exception:  # noqa: BLE001
        _layout_mods = False
        return None
    try:
        lay, tables, equations = _layout_mods
        L = lay.layout(page)
        if not L.words:
            return None
        eqs = equations.equations(L, number, [t["box"] for t in tables.tables(L, number)])
        return equations.with_anchors(tp, L, eqs) if eqs else None
    except Exception:  # noqa: BLE001
        return None


def _clean(t: str) -> str:
    t = t.replace("\r", "\n").replace("\x00", "")
    t = re.sub(r"-\n(?=[a-z])", "", t)          # re-join hyphenated line breaks
    t = re.sub(r"[ \t]+", " ", t)
    t = re.sub(r"\n{3,}", "\n\n", t)
    return t.strip()


def _clean_title(t: str) -> str:
    t = " ".join((t or "").split())
    bad = ("untitled", "microsoft word", ".dvi", ".pdf", ".tex", "arxiv")
    if len(t) < 8 or any(b in t.lower() for b in bad):
        return ""
    return t


# ---- the title from the page's layout (extract_inprocess) and plain checks for any candidate title
# Measured on 40 arXiv PDFs: the first plausible text line was the title 8 times in 40 (an author line
# "Kazuma Emoto,1 Kazunori Takahashi,2", an affiliation, "Manuscript", or half of a title that wraps). The title is
# set in the largest type near the top of page 1, and PDFium knows each character's size.
_AFFIL_RE = re.compile(r"\b(institute|institut|universit|department|dept\.|laborator|centre|center for|academy|"
                       r"school of|college|faculty|division of|r\.?a\.?s\.?\b|inc\.|ltd|gmbh|corporation|"
                       r"street|avenue|road|usa\b|e-?mail|@)", re.I)
# a stamp word ("Manuscript", "Accepted manuscript", "Review article") alone, or followed by stamp words ("submitted
# to", "version 2"): not a title that merely starts with one ("Draft manuscript sheath instability notes", "Review of ...")
_STAMP = r"(manuscript|preprint|draft|article|letter|accepted|submitted|research|original|review|paper|title|abstract|author)"
_JUNK_RE = re.compile(r"^" + _STAMP + r"(\s+" + _STAMP + r")*\s*([:.\-]|\d|$|(submitted|accepted|received|prepared|"
                      r"version|for|to|under|no\.?|number|id|in press)\b)|^(\(?[a-z]\)\s|fig(ure)?\.?\s*\d)|arxiv|"
                      r"journal of|phys\. rev|proceedings|vol\.|doi|http|copyright|\u00a9|"
                      # a publisher's template left in the PDF's Title field
                      r"\bsample\b.*\barticle\b|type of the paper|\btemplate\b|insert (your )?title|paper title|"
                      # a section heading ("1 Introduction", "II. Methods")
                      r"^(\d+(\.\d+)*\.?|[ivx]+\.)\s+(introduction|background|methods?|results|conclusions?|motivation|"
                      r"overview|theory|model)\b", re.I)


def _authorish(t: str) -> bool:
    """A list of authors: names with affiliation marks (Emoto,1 / Takahashi2 / Smith*), initials, "and" lists.
    Not a title with formulas in it (CH4, NH3, H2O have digits after letters too)."""
    lower = [w for w in re.findall(r"[A-Za-z][\w-]*", t) if w[0].islower()
             and w not in ("and", "de", "da", "van", "von", "der", "del", "la", "le", "di", "dos", "y")]
    if len(lower) <= 1 and re.search(r"\b[A-Z][a-z]+,?\s?\d[\d,]*(\s|$|,|\))|[A-Za-z][\*\u2020\u2021\u2217]", t):
        return True
    if re.search(r"\b[A-Z]\.\s?[A-Z][a-z]+|\b[A-Z][a-z]+ [A-Z]\. [A-Z]", t):
        return True
    if re.search(r"\b(team|collaboration|et al)\b", t, re.I):
        return True
    # names: capitalised words (an initial, a particle like "de" allowed), in a list or after a leading "," / "and"
    names = [w.strip() for w in re.split(r",|\band\b|&", t) if w.strip()]
    def name(w):
        ws = w.split()
        return 1 <= len(ws) <= 4 and all(x[:1].isupper() or x in ("de", "da", "van", "von", "der", "del", "di", "y") for x in ws)
    if re.match(r"^\s*(,|and\b|&)", t):
        return bool(names) and all(name(w) for w in names)
    return len(names) >= 3 and all(name(w) for w in names)


def title_ok(t: str) -> bool:
    t = " ".join((t or "").split())
    if not (10 <= len(t) <= 300) or len(t.split()) < 2:
        return False
    if sum(c.isalpha() for c in t) < 0.6 * len(t):
        return False
    return not (_JUNK_RE.search(t) or _AFFIL_RE.search(t) or _authorish(t))


def _close(a: str, b: str) -> bool:
    wa = set(re.findall(r"[a-z0-9]+", a.lower()))
    wb = set(re.findall(r"[a-z0-9]+", b.lower()))
    return bool(wa and wb) and len(wa & wb) / len(wa | wb) >= 0.7


def best_title(meta: str, layout: str) -> str:
    """The PDF's own Title field when it is plausible (right 24 times in 28 on arXiv papers: the misses were a
    publisher's template text and an author list, which title_ok refuses), else the title on the page ("" when
    neither is)."""
    meta, layout = _clean_title(meta), " ".join((layout or "").split())  # "Microsoft Word - ...", "untitled" go
    if title_ok(meta):
        return meta
    return layout if title_ok(layout) else ""


def _layout_title(page) -> str:
    """The lines set in the largest type in the top 60% of the page, joined (a title that wraps), with lines
    that are a journal header, a stamp, an author list or an affiliation left out."""
    import pypdfium2.raw as raw
    tp = page.get_textpage()
    try:
        n = tp.count_chars()
        height = page.get_height()
        lines, cur, sizes, top = [], [], [], None
        for i in range(min(n, 6000)):
            u = raw.FPDFText_GetUnicode(tp.raw, i)
            ch = chr(u) if u else ""
            if ch in ("\r", "\n"):
                if cur:
                    lines.append(("".join(cur), sizes, top))
                cur, sizes, top = [], [], None
                continue
            cur.append(ch)
            if ch.strip():
                sizes.append(raw.FPDFText_GetFontSize(tp.raw, i))
                if top is None:
                    left, right, bottom, t = (raw.c_double() for _ in range(4)) if hasattr(raw, "c_double") else (None,) * 4
                    if left is not None and raw.FPDFText_GetCharBox(tp.raw, i, left, right, bottom, t):
                        top = t.value
        if cur:
            lines.append(("".join(cur), sizes, top))
    finally:
        tp.close()
    cand = []
    for k, (text, sizes, top) in enumerate(lines):
        text = " ".join(text.split())
        if len(sizes) < 3 or sum(c.isalpha() for c in text) < 3:
            continue
        if top is not None and height and top < height * 0.4:
            continue  # the lower part of the page: body text
        sizes = sorted(sizes)
        cand.append((k, text, sizes[len(sizes) // 2]))
    usable = [c for c in cand if not (_JUNK_RE.search(c[1]) or _AFFIL_RE.search(c[1]) or _authorish(c[1]))]
    while usable:
        big = max(s for _, _, s in usable)
        group, last, first_size = [], None, None
        for k, text, s in cand:  # in reading order: the run of consecutive lines at that size
            # the first line at the largest size; the lines after it a little smaller at most (a subscript, a
            # different font on the second line), in the same case (an ALL-CAPS title isn't followed by its authors)
            near = s >= big * 0.92 if first_size is None else s >= first_size * 0.85
            if group and near and text.isupper() != group[-1].isupper():
                break
            if near:
                if group and last is not None and k - last > 1:
                    break
                if (k, text, s) not in usable:
                    if group:
                        break  # an affiliation or a stamp after the title ends it
                    continue
                group.append(text)
                last = k
                first_size = first_size or s
            elif group:
                break
        title = " ".join(group)[:300]
        sentence = title.endswith(".") and len(title.split()) > 12  # a line of the abstract, set large
        if title_ok(title) and not sentence:
            return title
        usable = [c for c in usable if c[2] < big * 0.92]
    return ""


def guess_title(text: str) -> str:
    """First plausible title-like line on page 1 (and the next one when the title wraps onto it)."""
    first = text.split("[[page 2]]")[0]
    lines = [ln.strip() for ln in first.splitlines()[:40]]
    for i, line in enumerate(lines):
        if line.startswith("[[page") or len(line) < 12 or len(line) > 220:
            continue
        low = line.lower()
        if re.search(r"arxiv|preprint|journal|vol\.|doi|http|@|copyright|received|university|abstract", low):
            continue
        if _AFFIL_RE.search(line) or _authorish(line) or _JUNK_RE.search(line):
            continue
        if re.match(r"^(\d+(\.\d+)*|[ivx]+\.?|[A-Z]\.)\s", line, re.I) or re.match(
                r"^(introduction|contents|keywords|index terms|nomenclature|table of contents)\b", low):
            continue  # section headings, not titles
        if sum(c.isalpha() for c in line) < 0.6 * len(line):
            continue
        words = [w for w in re.split(r"[\s\-]+", line) if len(w) > 3]
        if words and sum(w[0].isupper() for w in words) / len(words) < 0.4:
            continue  # reads like a body sentence, not a title
        nxt = lines[i + 1] if i + 1 < len(lines) else ""
        if (nxt and not line.endswith((".", ":")) and len(line) + len(nxt) < 240 and title_ok(nxt)
                and (nxt[:1].islower() or line.split()[-1].lower() in ("of", "in", "and", "for", "with", "the", "a", "on", "to", "by"))):
            line = f"{line} {nxt}"  # a title that wraps onto the next line
        return line
    return ""


_ABS_HEAD = re.compile(r"^\s*(abstract|summary)\b\s*[:.\-—–]?\s*", re.I)
_ABS_END = re.compile(r"^\s*((\d+|[IVX]+)\.?\s+)?(introduction|background|keywords?|key\s*words|index terms|pacs|"
                      r"subject areas?|contents|nomenclature)\b|^\s*(doi\s*:|submitted to\b|https?://doi|©|\(c\)\s*\d{4}|copyright\b|"
                      r"(?:\*\s*)?corresponding author|published by\b|received\b|\*\S+@)", re.I)  # (?:\*\s*)?: not \*?\s* after ^\s*
_ABS_NOT_PROSE = re.compile(r"@|\b(received|accepted|published|submitted|revised|available online)\b|"
                            r"\b(university|universitat|universit[éeà]|institute|laboratory|department|facult)", re.I)


def _headingish(line: str) -> bool:
    words = [w for w in re.split(r"[\s\-]+", line) if len(w) > 3 and w[0].isalpha()]
    return bool(words) and sum(w[0].isupper() for w in words) / len(words) >= 0.5 and not line.rstrip().endswith(".")


def guess_abstract(text: str) -> str:
    """The abstract printed on the first pages of a paper's text ('' if none is found). Takes the paragraph
    under an "Abstract" heading; without one (APS and many other journals print it unlabelled between the
    authors and the first section), the first block of prose on page 1 that is long enough to be one."""
    head = text.split("[[page 3]]")[0]
    lines = [ln.strip() for ln in re.sub(r"\[\[page \d+\]\]", "\n", head).splitlines()]
    lines = [ln for ln in lines if ln]

    def joined(block: list[str]) -> str:
        t = " ".join(block)
        t = re.sub(r"\s+", " ", t).strip()
        return t

    for i, ln in enumerate(lines[:120]):
        m = _ABS_HEAD.match(ln)
        if not m or (len(ln) > 60 and not ln[m.end():m.end() + 1].isupper()):
            continue  # "Abstract" alone, "Abstract: The ...", "ABSTRACT The ..." (not "Summary statistics ...")
        block = [ln[m.end():]] if ln[m.end():].strip() else []
        for nxt in lines[i + 1:i + 80]:
            if _ABS_END.match(nxt):
                break
            block.append(nxt)
        t = joined(block)
        if len(t) >= 200:
            return t[:5000]
    # no heading: the first substantial run of prose on page 1 (title, authors and affiliations come before it)
    first = [ln.strip() for ln in head.split("[[page 2]]")[0].splitlines() if ln.strip() and not ln.startswith("[[page")]
    run: list[str] = []
    for ln in first[:150] + [""]:
        prose = (len(ln) >= 35 and not _ABS_END.match(ln) and not _ABS_NOT_PROSE.search(ln)
                 and sum(c.isalpha() for c in ln) >= 0.6 * len(ln))
        if prose:
            run.append(ln)
            continue
        while run and _headingish(run[0]):  # a journal name or title right above it is not part of it
            run.pop(0)
        t = joined(run)
        if len(t) >= 300 and len(run) >= 3:
            return t[:5000]
        run = []
        if re.match(r"^\s*((\d+|[IVX]+)\.?\s+)?introduction\b", ln, re.I):
            break
    return ""


def _ran_short() -> bool:
    """Whether this child came near the memory Linux lets it have. Past that the kernel refuses it more, and what then
    fails can be anything (a text page that won't load, a module that can't be read in), not only a MemoryError."""
    try:
        import resource
        limit = resource.getrlimit(resource.RLIMIT_AS)[0]
        peak = int(re.search(r"VmPeak:\s*(\d+)", Path("/proc/self/status").read_text())[1]) << 10
        return limit != resource.RLIM_INFINITY and peak > limit // 2
    except (ImportError, OSError, TypeError):  # not Linux
        return False


if __name__ == "__main__":  # the child process started by extract()
    try:
        sys.path[:0] = [p for p in json.loads(os.environ.get("RB_PDF_SYS_PATH", "[]")) if isinstance(p, str)]
    except ValueError:
        pass
    _info: dict = {}
    try:
        _text, _title = extract_inprocess(Path(sys.argv[1]), int(sys.argv[2]) if len(sys.argv) > 2 else 80, _info)
    except Exception as _e:
        if _ran_short():
            raise MemoryError(f"{type(_e).__name__}: {_e}") from _e
        raise
    # bytes, not sys.stdout: on Windows a piped stdout uses the locale code page (cp1252), which can't encode
    # characters papers are full of (∗, ≈, Greek letters) and the import failed with UnicodeEncodeError.
    # extract() decodes UTF-8.
    _answer = json.dumps({"text": _text, "title": _title, "info": _info}, ensure_ascii=False).encode("utf-8", "replace")
    if os.environ.get("RB_PDF_OUT"):
        Path(os.environ["RB_PDF_OUT"]).write_bytes(_answer)
    else:
        sys.stdout.buffer.write(_answer)
        sys.stdout.buffer.flush()
