"""Text recognition for scanned PDFs, on this computer (optional; Settings > Adding papers).

A scanned paper has no text layer, or a broken one, so it had no searchable text, no passages and no page the
AI could read. Here its pages are drawn and read by a recogniser that is already on the computer:

  macOS     the system Vision framework, loaded through pyobjc-core (which the Mac window already installs with
            pywebview); the pyobjc Vision package is not needed, so nothing new is installed
  Windows   Windows.Media.Ocr, called through the PowerShell that ships with Windows (no new package)
  anywhere  Tesseract, when the user has installed it (found on PATH); never bundled

No page, picture or word leaves the computer: no network call is made and nothing goes to an AI. With no
recogniser on the computer the feature says so and stays off.

  usable(text)            is this page's text usable, or is it empty or the debris of a broken text layer?
  pages_of(fulltext)      [(page, text)] of a paper's stored text; missing_pages(...) the pages to recognise
  engines(), pick()       the recognisers on this computer, and the one used
  recognise_page(pdf, n)  one page -> {"text", "conf", "pages", "low"}; in a limited child process, as all work
                          on a PDF is (app/pdftext.run_limited: time, CPU and memory limits)
  order_lines(lines)      reading order for one page: both columns of a two-column page, top to bottom each
  load/save/merge         the recognised text is kept beside the paper's text, in <library>/text/<id>.ocr.json:
                          {"v", "pdf_size", "pages": {"3": {"text", "conf", "low", "engine", "at", "boxes":
                          each line's place on the page, in the order of the text's lines}}}. The PDF is
                          never rewritten. The recognised pages are put into the paper's stored text (the
                          [[page N]] markers), so search, passages, page citations and the quote check read them
                          as they read extracted text; the file above says which pages were recognised.

This file is also the child's entry point (`python -I app/ocr.py <pdf> <page> <engine> <languages>`), so it
imports only the standard library at the top.
"""
from __future__ import annotations

import base64
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unicodedata
from pathlib import Path

try:
    from .pdfone import alone
except ImportError:  # in the limited child process, which has one thread
    def alone(fn):
        return fn

MIN_CHARS = 25      # fewer characters than this on a page: there is no text to speak of (a page number, a stamp)
MAX_BAD = 0.10      # more than this share of characters that are no characters at all: a broken text layer
MIN_ALNUM = 0.50    # fewer letters and digits than this share: symbols from a font with no usable mapping
LOW_CONF = 0.60     # a page the recogniser was less sure of than this is flagged
SCAN_SHARE = 0.5    # a PDF with this share of its pages without text is a scan (offered on import)
MAX_PAGES = 80      # as many pages as the stored text holds (app/pdftext.extract)
DPI = 200           # the page is drawn at this resolution for the recogniser...
LONG_SIDE = 3000    # ...and never larger than this many pixels on its long side
VERSION = 1
MAX_BOXES = 2000    # line boxes kept for one page

PAGE_RE = re.compile(r"\[\[page (\d+)\]\]")
_CID = re.compile(r"\(cid:\d+\)")
LANG_RE = re.compile(r"^[A-Za-z]{2,3}(?:[-_][A-Za-z0-9]{2,8}){0,2}$")

NAMES = {"vision": "the text recognition built into macOS", "winocr": "the text recognition built into Windows",
         "tesseract": "Tesseract", "fake": "a stand-in recogniser (testing)"}


class OcrError(RuntimeError):
    """The recogniser could not read a page (said in plain words)."""


# ---------------------------------------------------------------- is there usable text?
def usable(text: str) -> bool:
    """Is this the text of a page, or nothing usable? Not usable: fewer than MIN_CHARS characters; more than
    MAX_BAD of them not characters at all (the replacement character, private-use and unassigned code points,
    control characters, "(cid:12)" glyph numbers), which is what a broken text layer gives; or fewer than
    MIN_ALNUM of them letters or digits (a symbol font read as punctuation)."""
    t = _CID.sub("\ufffd", str(text or ""))
    chars = [c for c in t if not c.isspace()]
    if len(chars) < MIN_CHARS:
        return False
    bad = alnum = 0
    for c in chars:
        cat = unicodedata.category(c)
        if c == "\ufffd" or cat in ("Co", "Cn", "Cc", "Cs"):
            bad += 1
        elif cat[0] in "LN":
            alnum += 1
    return bad / len(chars) <= MAX_BAD and alnum / len(chars) >= MIN_ALNUM


def pages_of(fulltext: str) -> list[tuple[int, str]]:
    """[(page, its text)] from a paper's stored text (the [[page N]] markers of app/pdftext.py)."""
    parts = PAGE_RE.split(fulltext or "")
    return [(int(parts[i]), parts[i + 1].strip("\n")) for i in range(1, len(parts) - 1, 2)]


def missing_pages(fulltext: str, done=()) -> list[int]:
    """The pages with no usable text, less those already recognised (`done`)."""
    have = {int(p) for p in done}
    return [p for p, t in pages_of(fulltext) if p not in have and p <= MAX_PAGES and not usable(t)]


def is_scan(pages: int, missing: int) -> bool:
    return pages > 0 and missing > 0 and missing >= pages * SCAN_SHARE


def low(text: str, conf) -> bool:
    """A recognised page to flag: the recogniser was unsure (below LOW_CONF), or, where it gives no confidence
    (Windows), what it read does not look like text."""
    if not str(text or "").strip():
        return False
    if isinstance(conf, (int, float)):
        return conf < LOW_CONF
    return not usable(text)


def merge(fulltext: str, recognised: dict, total: int = 0) -> str:
    """The paper's stored text with the recognised pages in place: {page: text}. A page with usable text of its
    own keeps it. `total`: the number of pages when the stored text has none yet."""
    pages = dict(pages_of(fulltext))
    last = max([total, *pages.keys(), *[int(p) for p in recognised]] or [0])
    for p, t in recognised.items():
        p = int(p)
        if not usable(pages.get(p, "")) and str(t or "").strip():
            pages[p] = str(t).strip("\n")
    return "\n\n".join(f"[[page {p}]]\n{pages.get(p, '')}" for p in range(1, last + 1))


# ---------------------------------------------------------------- reading order
def order_lines(lines: list[dict]) -> list[dict]:
    """The lines of one page in reading order. Each line: {"text", "box": [x0, y0, x1, y1]} as shares of the page,
    from its top left corner. A page with a gutter (a vertical strip in its middle that hardly a line crosses,
    with lines on both sides) is read as two columns: the left one top to bottom, then the right one. A line
    that crosses the gutter (a title, an abstract or a caption over both columns) is read where it stands, and
    the columns above it before it. Anything else is read top to bottom."""
    rows = [ln for ln in lines if str(ln.get("text") or "").strip() and len(ln.get("box") or ()) == 4]
    by_y = sorted(rows, key=lambda r: ((r["box"][1] + r["box"][3]) / 2, r["box"][0]))
    if len(rows) < 6:
        return by_y
    allowed = max(2, len(rows) * 0.15)
    best = None  # (lines crossing, -run length, x)
    run = []
    grid = [x / 200 for x in range(60, 141)]  # 0.30 to 0.70 of the page's width
    for x in grid + [None]:
        ok = False
        if x is not None:
            cross = sum(1 for r in rows if r["box"][0] < x < r["box"][2])
            left = sum(1 for r in rows if r["box"][2] <= x)
            right = sum(1 for r in rows if r["box"][0] >= x)
            ok = cross <= allowed and left >= 3 and right >= 3
        if ok:
            run.append((cross, x))
            continue
        if run:
            c = min(c for c, _ in run)
            xs = [x_ for c_, x_ in run if c_ == c]
            cand = (c, -len(xs), xs[len(xs) // 2])
            if best is None or cand < best:
                best = cand
        run = []
    if best is None:
        return by_y
    gutter = best[2]
    left = [r for r in rows if r["box"][2] <= gutter]
    right = [r for r in rows if r["box"][0] >= gutter]
    # two columns stand side by side: some left line is level with some right line
    if not any(a["box"][1] < b["box"][3] and b["box"][1] < a["box"][3] for a in left for b in right):
        return by_y
    out, band = [], []

    def flush():
        out.extend([r for r in band if r["box"][2] <= gutter] + [r for r in band if r["box"][0] >= gutter])
        band.clear()
    for r in by_y:
        if r["box"][0] < gutter < r["box"][2]:
            flush()
            out.append(r)
        else:
            band.append(r)
    flush()
    return out


def page_result(lines: list[dict]) -> dict:
    """{"text", "conf", "lines"} from a recogniser's lines: the text in reading order, and the confidence of the
    page (each line's confidence weighted by its length; None when the recogniser gives none)."""
    rows = order_lines(lines)
    text = "\n".join(" ".join(str(r["text"]).split()) for r in rows)
    known = [(float(r["conf"]), len(str(r["text"]))) for r in rows if isinstance(r.get("conf"), (int, float))]
    weight = sum(n for _, n in known)
    conf = round(sum(c * n for c, n in known) / weight, 3) if weight else None
    # where each line is on the page (shares of it, from the top left), in the same order as the text's lines:
    # what tables and equations on a scanned page would be found from (app/pdfitems.py does not use them yet)
    boxes = [[round(float(v), 4) for v in r["box"]] for r in rows[:MAX_BOXES]]
    return {"text": text, "conf": conf, "lines": len(rows), "boxes": boxes}


# ---------------------------------------------------------------- the recognisers on this computer
def _vision_ok() -> str:
    """"" when the macOS recogniser can be used, else why not."""
    if sys.platform != "darwin":
        return "it is part of macOS"
    if not Path("/System/Library/Frameworks/Vision.framework").exists():
        return "this version of macOS has no Vision framework"
    try:
        import importlib.util
        if importlib.util.find_spec("objc") is None:
            raise ImportError("objc")
    except Exception:  # noqa: BLE001
        return "the Mac window's packages (pyobjc) are not installed"
    return ""


_win_probe: str | None = None


def _powershell() -> str:
    root = os.environ.get("SystemRoot") or r"C:\Windows"
    exe = Path(root) / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe"
    return str(exe) if exe.is_file() else (shutil.which("powershell") or "")


def _ps_run(script: str, env: dict | None = None, timeout: float = 120):
    exe = _powershell()
    if not exe:
        raise OcrError("PowerShell was not found on this computer")
    enc = base64.b64encode(script.encode("utf-16-le")).decode("ascii")
    return subprocess.run([exe, "-NoProfile", "-NonInteractive", "-EncodedCommand", enc], capture_output=True,
                          stdin=subprocess.DEVNULL, timeout=timeout, env={**os.environ, **(env or {})},
                          creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


_PS_HEAD = r"""
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null = [Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType = WindowsRuntime]
$null = [Windows.Globalization.Language, Windows.Foundation, ContentType = WindowsRuntime]
"""
_PS_PROBE = _PS_HEAD + r"""
$n = [Windows.Media.Ocr.OcrEngine]::AvailableRecognizerLanguages.Count
[IO.File]::WriteAllText($env:RB_OCR_OUT, [string]$n)
"""
_PS_PAGE = _PS_HEAD + r"""
$null = [Windows.Storage.StorageFile, Windows.Storage, ContentType = WindowsRuntime]
$null = [Windows.Graphics.Imaging.BitmapDecoder, Windows.Foundation, ContentType = WindowsRuntime]
$asTask = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
  $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' })[0]
function Await($op, [Type]$type) {
  $task = $asTask.MakeGenericMethod($type).Invoke($null, @($op))
  $task.Wait(-1) | Out-Null
  $task.Result
}
$file = Await ([Windows.Storage.StorageFile]::GetFileFromPathAsync($env:RB_OCR_IMG)) ([Windows.Storage.StorageFile])
$stream = Await ($file.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream])
$decoder = Await ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
$bitmap = Await ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
$engine = $null
foreach ($tag in ($env:RB_OCR_LANGS -split ',')) {
  if ($tag -and -not $engine) {
    try { $engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage((New-Object Windows.Globalization.Language $tag)) } catch { $engine = $null }
  }
}
if (-not $engine) { $engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages() }
if (-not $engine) { [IO.File]::WriteAllText($env:RB_OCR_OUT, '{"error": "no language"}'); exit 0 }
$result = Await ($engine.RecognizeAsync($bitmap)) ([Windows.Media.Ocr.OcrResult])
$lines = @()
foreach ($line in $result.Lines) {
  $x0 = [double]::MaxValue; $y0 = [double]::MaxValue; $x1 = 0.0; $y1 = 0.0
  foreach ($w in $line.Words) {
    $r = $w.BoundingRect
    if ($r.X -lt $x0) { $x0 = $r.X }
    if ($r.Y -lt $y0) { $y0 = $r.Y }
    if (($r.X + $r.Width) -gt $x1) { $x1 = $r.X + $r.Width }
    if (($r.Y + $r.Height) -gt $y1) { $y1 = $r.Y + $r.Height }
  }
  $lines += , @{ text = $line.Text; box = @($x0, $y0, $x1, $y1) }
}
$out = @{ lines = $lines; w = $bitmap.PixelWidth; h = $bitmap.PixelHeight; lang = $engine.RecognizerLanguage.LanguageTag }
[IO.File]::WriteAllText($env:RB_OCR_OUT, (ConvertTo-Json $out -Depth 5 -Compress), (New-Object Text.UTF8Encoding $false))
"""


def _winocr_ok() -> str:
    global _win_probe
    if sys.platform != "win32":
        return "it is part of Windows"
    if _win_probe is None:
        fd, out = tempfile.mkstemp(prefix="rb_ocr_", suffix=".txt")
        os.close(fd)
        try:
            _ps_run(_PS_PROBE, {"RB_OCR_OUT": out}, timeout=60)
            n = int((Path(out).read_text(encoding="utf-8", errors="replace").strip().lstrip("\ufeff") or "0"))
            _win_probe = "" if n > 0 else ("Windows has no text recognition language installed (Windows Settings, "
                                           "Time and language, Language and region: add a language that lists "
                                           "optical character recognition)")
        except Exception as e:  # noqa: BLE001
            _win_probe = f"Windows text recognition could not be started ({str(e)[:120]})"
        finally:
            try:
                os.unlink(out)
            except OSError:
                pass
    return _win_probe


def _tesseract_ok() -> str:
    from . import programs
    return "" if programs.find("tesseract") else "Tesseract is not installed (it is used once it is on the PATH)"


def engines() -> list[dict]:
    """The recognisers this computer could use, the preferred one first: [{"id", "name", "available", "why"}]."""
    order = {"darwin": ["vision", "tesseract"], "win32": ["winocr", "tesseract"]}.get(sys.platform, ["tesseract"])
    check = {"vision": _vision_ok, "winocr": _winocr_ok, "tesseract": _tesseract_ok}
    out = []
    for e in order:
        why = check[e]()
        out.append({"id": e, "name": NAMES[e], "available": not why, "why": why})
    return out


def pick() -> str:
    """The recogniser used: the first available one. RB_OCR_ENGINE names one instead ("none": no recogniser;
    "fake": the stand-in the tests use, which reads RB_OCR_FAKE)."""
    forced = (os.environ.get("RB_OCR_ENGINE") or "").strip().lower()
    if forced:
        return "" if forced == "none" else (forced if forced in NAMES else "")
    return next((e["id"] for e in engines() if e["available"]), "")


def why_none() -> str:
    """Why no recogniser can be used on this computer, in a sentence."""
    if sys.platform == "darwin":
        return "The text recognition built into macOS could not be loaded: " + _vision_ok() + "."
    if sys.platform == "win32":
        return (_winocr_ok() or "Windows text recognition is not available") + ". Tesseract is used instead if you install it."
    return ("This computer has no text recogniser. Install Tesseract (for example: sudo apt install tesseract-ocr) "
            "and it is used from then on; research brain does not bundle one.")


def clean_languages(value) -> list[str]:
    """Language tags as kept in the settings ("en", "de-DE"): at most five, well formed."""
    if isinstance(value, str):
        value = re.split(r"[,\s]+", value)
    out = []
    for v in value or []:
        v = str(v).strip().replace("_", "-")
        if LANG_RE.match(v) and v.lower() not in [o.lower() for o in out]:
            out.append(v)
    return out[:5]


# ---------------------------------------------------------------- one page (the child's work)
@alone
def _render(pdf: Path, page: int):
    """(the page as a picture, the number of pages)."""
    import pypdfium2 as pdfium
    p = str(pdf)
    doc = pdfium.PdfDocument(Path(p).read_bytes() if p.startswith("\\\\?\\") else p)
    try:
        total = len(doc)
        if not 1 <= page <= total:
            raise OcrError(f"the PDF has no page {page}")
        pg = doc[page - 1]
        try:
            w, h = pg.get_size()
            scale = min(DPI / 72, LONG_SIDE / max(w, h, 1))
            img = pg.render(scale=scale, draw_annots=False).to_pil()  # the page itself: not what you wrote on it (app/pdfvision.py)
        finally:
            pg.close()
    finally:
        doc.close()
    return (img if img.mode in ("RGB", "L") else img.convert("RGB")), total


@alone
def _count(pdf: Path) -> int:
    import pypdfium2 as pdfium
    p = str(pdf)
    doc = pdfium.PdfDocument(Path(p).read_bytes() if p.startswith("\\\\?\\") else p)
    try:
        return len(doc)
    finally:
        doc.close()


def _match_langs(want: list[str], supported: list[str]) -> list[str]:
    """The supported languages the wanted ones mean: the same tag, else the same language ("de" -> "de-DE")."""
    out = []
    low_ = {s.lower().replace("_", "-"): s for s in supported}
    for w in want:
        w = w.lower().replace("_", "-")
        hit = low_.get(w) or next((s for k, s in low_.items() if k.split("-")[0] == w.split("-")[0]), None)
        if hit and hit not in out:
            out.append(hit)
    return out


def missed_regions(img, lines: list[dict], limit: int = 12) -> list[tuple[int, int, int, int]]:
    """Places on the page image with ink in them that no recognised line covers and that are about the size of a line
    of text, as (left, top, right, bottom) in pixels, top to bottom. macOS 27's recogniser leaves out a lone word on a
    paragraph's last line; these are read again on their own (_vision). Figures, rules and specks are not returned."""
    from PIL import Image, ImageDraw
    W, H = img.size
    heights = sorted((ln["box"][3] - ln["box"][1]) * H for ln in lines)
    if not heights:
        return []
    lh = heights[len(heights) // 2]  # a line of text on this page, in pixels
    if lh < 8:
        return []
    f = max(1, int(lh // 8))  # looked at small: a line is about 8 px tall
    w, h = W // f, H // f
    ink = img.convert("L").point(lambda v: 255 if v < 128 else 0).resize((w, h), Image.BOX)
    draw = ImageDraw.Draw(ink)
    for ln in lines:  # what was read is not looked at again, with a margin for a descender or a full stop
        x0, y0, x1, y1 = ln["box"]
        draw.rectangle([x0 * w - 4, y0 * h - 2, x1 * w + 4, y1 * h + 2], fill=0)
    px = ink.load()
    rows = [any(px[x, y] > 24 for x in range(w)) for y in range(h)]
    out, y = [], 0
    while y < h:
        if not rows[y]:
            y += 1
            continue
        top = y
        while y < h and (rows[y] or (y + 1 < h and rows[y + 1])):
            y += 1
        if not 0.4 * lh <= (y - top) * f <= 2.5 * lh:  # not a line of text: a figure, a rule, a speck
            continue
        cols = [any(px[x, yy] > 24 for yy in range(top, y)) for x in range(w)]
        x = 0
        while x < w:
            if not cols[x]:
                x += 1
                continue
            left, gap = x, 0
            right = x
            while x < w and gap <= 6:  # words of one line are a few pixels apart, columns of a page far more
                if cols[x]:
                    right, gap = x, 0
                else:
                    gap += 1
                x += 1
            if (right + 1 - left) * f >= 0.8 * lh:
                out.append((left * f, top * f, (right + 1) * f, y * f))
    return out[:limit]


def _vision(img, langs: list[str]) -> list[dict]:
    import io

    import objc
    from Foundation import NSData, NSDictionary, NSLocale
    from PIL import Image
    g: dict = {}
    objc.loadBundle("Vision", g, bundle_path="/System/Library/Frameworks/Vision.framework")
    # (loaded this way, a method does not say that its last argument is where the error goes: without this it is dropped)
    objc.registerMetaDataForSelector(b"VNImageRequestHandler", b"performRequests:error:",
                                     {"arguments": {3: {"type_modifier": b"o", "null_accepted": True}}})

    def read(im) -> list[dict]:
        buf = io.BytesIO()
        im.save(buf, format="PNG")
        raw = buf.getvalue()
        req = g["VNRecognizeTextRequest"].alloc().init()
        req.setRecognitionLevel_(0)  # accurate
        req.setUsesLanguageCorrection_(True)
        try:  # the languages asked for, else the system's own, among those this macOS can read
            got = req.supportedRecognitionLanguagesAndReturnError_(None)
            supported = [str(s) for s in (got[0] if isinstance(got, tuple) else got) or []]
            chosen = _match_langs(langs or [str(x) for x in NSLocale.preferredLanguages()], supported)
            if chosen:
                req.setRecognitionLanguages_(chosen)
        except Exception:  # noqa: BLE001  (an older macOS: its default language)
            pass
        # the options are a dictionary of the system's own: macOS 27 asks a Python one for a key it does not have and
        # stops with "NSInvalidArgumentException - key does not exist", which no page survived
        handler = g["VNImageRequestHandler"].alloc().initWithData_options_(NSData.dataWithBytes_length_(raw, len(raw)),
                                                                           NSDictionary.dictionary())
        done, why = handler.performRequests_error_([req], None)
        if not done:
            reason = " ".join(str(why.localizedDescription() if why else "no reason given").split())
            raise OcrError(f"macOS could not read this page: {reason[:240]}")
        out = []
        for o in req.results() or []:
            cands = o.topCandidates_(1)
            if not cands:
                continue
            b = o.boundingBox()
            x, y, w, h = b.origin.x, b.origin.y, b.size.width, b.size.height
            out.append({"text": str(cands[0].string()), "conf": float(cands[0].confidence()),
                        "box": [x, 1 - (y + h), x + w, 1 - y]})  # Vision measures from the bottom left
        return out

    lines = read(img)
    # a second look at what the first left out: each missed place alone on a white sheet, with room around it
    W, H = img.size
    for left, top, right, bottom in missed_regions(img, lines):
        e = max(4, int((bottom - top) * 0.35))  # the tops of its tall letters lie in the margin of the line above
        left, top, right, bottom = max(0, left - e), max(0, top - e), min(W, right + e), min(H, bottom + e)
        pad = max(24, (bottom - top) * 2)
        sheet = Image.new("RGB", (right - left + 2 * pad, bottom - top + 2 * pad), "white")
        sheet.paste(img.crop((left, top, right, bottom)), (pad, pad))
        try:
            again = read(sheet)
        except OcrError:
            continue
        for ln in again:
            if ln["conf"] < 0.3 or not any(c.isalnum() for c in ln["text"]):
                continue
            x0, y0, x1, y1 = ln["box"]
            lines.append({**ln, "box": [(left - pad + x0 * sheet.width) / W, (top - pad + y0 * sheet.height) / H,
                                        (left - pad + x1 * sheet.width) / W, (top - pad + y1 * sheet.height) / H]})
    return lines


TESS_LANGS = {"en": "eng", "de": "deu", "fr": "fra", "es": "spa", "it": "ita", "pt": "por", "nl": "nld", "ru": "rus",
              "pl": "pol", "sv": "swe", "da": "dan", "nb": "nor", "no": "nor", "fi": "fin", "cs": "ces", "el": "ell",
              "tr": "tur", "uk": "ukr", "ja": "jpn", "ko": "kor", "zh": "chi_sim", "ar": "ara", "he": "heb", "la": "lat"}


def tess_langs(want: list[str], installed: list[str]) -> str:
    """Tesseract's -l value for the wanted language tags, among the installed ones ("eng+deu")."""
    have = [x for x in installed if x and x != "osd"]
    out = []
    for w in want:
        w = w.replace("_", "-")
        code = "chi_tra" if w.lower() in ("zh-tw", "zh-hant", "zh-hk") else TESS_LANGS.get(w.split("-")[0].lower())
        if code in have and code not in out:
            out.append(code)
    if not out:
        out = ["eng"] if "eng" in have or not have else have[:1]
    return "+".join(out)


def parse_tsv(tsv: str, width: int, height: int) -> list[dict]:
    """Tesseract's TSV as lines: the words of each (block, paragraph, line) joined, their box, the mean of
    their confidences (0 to 1)."""
    rows = [r.split("\t") for r in tsv.splitlines()]
    if not rows:
        return []
    head = {k: i for i, k in enumerate(rows[0])}
    need = ("level", "block_num", "par_num", "line_num", "left", "top", "width", "height", "conf", "text")
    if any(k not in head for k in need):
        return []
    groups: dict[tuple, dict] = {}
    for r in rows[1:]:
        if len(r) <= head["text"] or r[head["level"]] != "5" or not r[head["text"]].strip():
            continue
        try:
            x, y, w, h = (float(r[head[k]]) for k in ("left", "top", "width", "height"))
            conf = float(r[head["conf"]])
        except ValueError:
            continue
        g = groups.setdefault((r[head["block_num"]], r[head["par_num"]], r[head["line_num"]]),
                              {"words": [], "confs": [], "box": [x, y, x + w, y + h]})
        g["words"].append(r[head["text"]].strip())
        if conf >= 0:
            g["confs"].append(conf / 100)
        g["box"] = [min(g["box"][0], x), min(g["box"][1], y), max(g["box"][2], x + w), max(g["box"][3], y + h)]
    W, H = max(1, width), max(1, height)
    return [{"text": " ".join(g["words"]), "conf": (sum(g["confs"]) / len(g["confs"])) if g["confs"] else None,
             "box": [g["box"][0] / W, g["box"][1] / H, g["box"][2] / W, g["box"][3] / H]} for g in groups.values()]


def _system_langs() -> list[str]:
    try:
        import locale
        tag = (locale.getlocale()[0] or os.environ.get("LANG") or "").split(".")[0]
        return clean_languages([tag])
    except Exception:  # noqa: BLE001
        return []


def _tesseract(img, langs: list[str], exe: str) -> list[dict]:
    if not exe:
        raise OcrError("Tesseract is not installed")
    try:
        listed = subprocess.run([exe, "--list-langs"], capture_output=True, stdin=subprocess.DEVNULL, timeout=30)
        installed = [x.strip() for x in listed.stdout.decode("utf-8", "replace").splitlines()[1:]]
    except Exception:  # noqa: BLE001
        installed = []
    with tempfile.TemporaryDirectory(prefix="rb_ocr_") as d:
        png = Path(d) / "page.png"
        img.save(png, format="PNG")
        run = subprocess.run([exe, str(png), "stdout", "-l", tess_langs(langs or _system_langs(), installed),
                              "--dpi", str(DPI), "tsv"], capture_output=True, stdin=subprocess.DEVNULL, timeout=600,
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if run.returncode != 0:
        raise OcrError("Tesseract could not read this page: "
                       + (run.stderr.decode("utf-8", "replace").strip().splitlines() or ["no reason given"])[-1][:160])
    return parse_tsv(run.stdout.decode("utf-8", "replace"), img.width, img.height)


def _winocr(img, langs: list[str]) -> list[dict]:
    with tempfile.TemporaryDirectory(prefix="rb_ocr_") as d:
        png, out = Path(d) / "page.png", Path(d) / "out.json"
        img.save(png, format="PNG")
        run = _ps_run(_PS_PAGE, {"RB_OCR_IMG": str(png), "RB_OCR_OUT": str(out), "RB_OCR_LANGS": ",".join(langs)}, timeout=600)
        try:
            got = json.loads(out.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            raise OcrError("Windows could not read this page: "
                           + (run.stderr.decode("utf-8", "replace").strip().splitlines() or ["no reason given"])[0][:160])
    if got.get("error"):
        raise OcrError("Windows has no text recognition language installed")
    W, H = max(1.0, float(got.get("w") or 1)), max(1.0, float(got.get("h") or 1))
    rows = got.get("lines") or []
    rows = [rows] if isinstance(rows, dict) else rows  # one line: PowerShell writes the object, not a list of one
    return [{"text": str(r.get("text") or ""), "conf": None,
             "box": [r["box"][0] / W, r["box"][1] / H, r["box"][2] / W, r["box"][3] / H]}
            for r in rows if isinstance(r, dict) and len(r.get("box") or ()) == 4]


def _fake(pdf: Path, page: int) -> dict:
    """The stand-in recogniser of the tests: RB_OCR_FAKE names a JSON file {"pages": {"2": "the text" or
    {"text", "conf"} or {"lines": [...]}}, "delay": seconds a page takes (a page can have
    its own "delay"), "log": a file that gets one line per page recognised}. A page not listed reads "Recognised words of page N."."""
    spec: dict = {}
    try:
        spec = json.loads(Path(os.environ["RB_OCR_FAKE"]).read_text(encoding="utf-8"))
    except (KeyError, OSError, ValueError):
        pass
    got = (spec.get("pages") or {}).get(str(page), f"Recognised words of page {page}.")
    delay = (got.get("delay") if isinstance(got, dict) else None) or spec.get("delay")
    if delay:
        time.sleep(float(delay))
    if spec.get("log"):
        with open(spec["log"], "a", encoding="utf-8") as f:
            f.write(f"{page}\n")
    total = _count(pdf)
    if not 1 <= page <= total:
        raise OcrError(f"the PDF has no page {page}")
    if isinstance(got, dict) and got.get("error"):
        raise OcrError(str(got["error"]))
    if isinstance(got, dict) and "lines" in got:
        res = page_result(got["lines"])
    elif isinstance(got, dict):
        res = {"text": str(got.get("text") or ""), "conf": got.get("conf", 0.9), "lines": 1}
    else:
        res = {"text": str(got), "conf": 0.9, "lines": 1}
    return {**res, "pages": total}


def page_inprocess(pdf: Path, page: int, engine: str, langs: list[str], exe: str = "") -> dict:
    """recognise_page() without the child process: {"text", "conf", "lines", "pages"}. exe: where Tesseract is."""
    if engine == "fake":
        return _fake(pdf, page)
    read = {"vision": _vision, "tesseract": lambda i, ls: _tesseract(i, ls, exe), "winocr": _winocr}.get(engine)
    if read is None:
        raise OcrError("no text recogniser is available on this computer")
    img, total = _render(pdf, page)
    return {**page_result(read(img, langs)), "pages": total}


def recognise_page(pdf: Path, page: int, engine: str = "", langs: list[str] | None = None, stop=None) -> dict:
    """One page of a PDF (from 1), recognised on this computer: {"text", "conf" (0 to 1, or None), "lines",
    "pages" (in the PDF), "low", "engine"}. Runs in a limited child process (app/pdftext.run_limited); `stop`, a
    threading.Event, ends it early. Raises OcrError (the recogniser) or pdftext.PdfError (the limits, stopped)."""
    from . import pdftext, programs
    engine = engine or pick()
    if not engine:
        raise OcrError("no text recogniser is available on this computer")
    langs = clean_languages(langs or [])
    exe = programs.find("tesseract") if engine == "tesseract" else ""  # the child has no package to look it up with
    if os.environ.get("RB_PDF_INPROCESS") == "1":
        out = page_inprocess(Path(pdf), page, engine, langs, exe)
    else:
        try:
            answer = pdftext.run_limited(Path(__file__).resolve(), [str(pdf), str(page), engine, json.dumps(langs), exe], stop)
        except pdftext.NoChild:
            answer = None
        if answer is None:
            out = page_inprocess(Path(pdf), page, engine, langs, exe)
        else:
            try:
                out = json.loads(answer.decode("utf-8"))
            except ValueError:
                raise OcrError("the recogniser returned nothing usable")
            if not isinstance(out, dict):
                raise OcrError("the recogniser returned nothing usable")
    if out.get("error"):
        raise OcrError(str(out["error"])[:300])
    text = str(out.get("text") or "")[:200_000]
    conf = out.get("conf") if isinstance(out.get("conf"), (int, float)) else None
    boxes = [[float(v) for v in b] for b in out.get("boxes") or []
             if isinstance(b, list) and len(b) == 4 and all(isinstance(v, (int, float)) for v in b)][:MAX_BOXES]
    return {"text": text, "conf": conf, "lines": int(out.get("lines") or 0), "pages": int(out.get("pages") or 0),
            "low": low(text, conf), "engine": engine, "boxes": boxes}


# ---------------------------------------------------------------- the recognised text, beside the paper's text
def sidecar_path(store, nid: str) -> Path:
    tp = store.text_path(nid)
    return tp.with_name(f"{nid}.ocr.json")


def _pdf_size(store, nid: str):
    try:
        return store.pdf_path(nid).stat().st_size
    except (OSError, KeyError):
        return None


def load(store, nid: str) -> dict:
    """{"v", "pdf_size", "pages": {"3": {...}}}, or one with no pages when nothing was recognised, the file can't
    be read, or the paper has another PDF now (the recognised pages were the old one's)."""
    empty = {"v": VERSION, "pdf_size": _pdf_size(store, nid), "pages": {}}
    try:
        d = json.loads(sidecar_path(store, nid).read_text(encoding="utf-8"))
    except (OSError, ValueError, KeyError):
        return empty
    if not isinstance(d, dict) or not isinstance(d.get("pages"), dict):
        return empty
    if empty["pdf_size"] is not None and d.get("pdf_size") not in (None, empty["pdf_size"]):
        return empty
    d["pages"] = {str(k): v for k, v in d["pages"].items() if str(k).isdigit() and isinstance(v, dict)}
    return d


def save(store, nid: str, data: dict) -> None:
    from . import fsio
    path = sidecar_path(store, nid)
    path.parent.mkdir(parents=True, exist_ok=True)
    fsio.write_atomic(path, json.dumps({**data, "v": VERSION}, ensure_ascii=False, indent=1) + "\n",
                      path.with_name(f".{path.name}.part"))


def recognised_pages(store, nid: str) -> dict[int, bool]:
    """{page: is it flagged as low confidence} for the pages whose text was recognised (not the blank ones)."""
    try:
        d = load(store, nid)
    except Exception:  # noqa: BLE001
        return {}
    return {int(p): bool(v.get("low")) for p, v in d["pages"].items() if str(v.get("text") or "").strip()}


def page_text(store, nid: str, page: int) -> str:
    """The recognised text of one page ("" if it wasn't recognised)."""
    try:
        return str((load(store, nid)["pages"].get(str(int(page))) or {}).get("text") or "")
    except Exception:  # noqa: BLE001
        return ""


def _stored_text(store, nid: str) -> str | None:
    try:
        tp = store.text_path(nid)
        return tp.read_text(encoding="utf-8", errors="ignore") if tp.is_file() else None
    except (OSError, KeyError):
        return None


def state(store, nid: str) -> dict:
    """Where a paper stands: {"has_pdf", "pages", "missing": pages with no usable text and not recognised yet,
    "recognised": [...], "low": [...], "scan": most of it has no text, "unread": it has a PDF but no stored text
    at all (the pages are counted when recognition starts), "stale": recognised pages are not in the stored
    text (it was read again from the PDF)}."""
    try:
        has_pdf = store.pdf_path(nid).exists()
    except (OSError, KeyError):
        has_pdf = False
    text = _stored_text(store, nid)
    d = load(store, nid)
    done = {int(p): v for p, v in d["pages"].items()}
    pages = pages_of(text or "")
    by_page = dict(pages)
    missing = missing_pages(text or "", done) if has_pdf else []
    read = sorted(p for p, v in done.items() if str(v.get("text") or "").strip())
    n = max([p for p, _ in pages] or [0])
    return {"has_pdf": has_pdf, "pages": n, "missing": missing, "recognised": read,
            "low": [p for p in read if done[p].get("low")],
            "scan": is_scan(n, len(missing)), "unread": bool(has_pdf and text is None),
            "stale": any(not usable(by_page.get(p, "")) for p in read)}


def write_merged(store, nid: str, total: int = 0) -> bool:
    """Put the recognised pages into the paper's stored text (store.write_text, as an import does). True if the
    stored text changed."""
    d = load(store, nid)
    recognised = {int(p): v.get("text") or "" for p, v in d["pages"].items()}
    old = _stored_text(store, nid) or ""
    new = merge(old, recognised, total)
    if new == old or not any(str(t).strip() for t in recognised.values()):
        return False
    return bool(store.write_text(nid, new))


if __name__ == "__main__":  # the child process started by recognise_page()
    try:
        sys.path[:0] = [p for p in json.loads(os.environ.get("RB_PDF_SYS_PATH", "[]")) if isinstance(p, str)]
    except ValueError:
        pass
    try:
        _out = page_inprocess(Path(sys.argv[1]), int(sys.argv[2]), sys.argv[3], json.loads(sys.argv[4]), sys.argv[5])
    except OcrError as _e:
        _out = {"error": str(_e)}
    _answer = json.dumps(_out, ensure_ascii=False).encode("utf-8", "replace")
    if os.environ.get("RB_PDF_OUT"):
        Path(os.environ["RB_PDF_OUT"]).write_bytes(_answer)
    else:
        sys.stdout.buffer.write(_answer)
        sys.stdout.buffer.flush()
