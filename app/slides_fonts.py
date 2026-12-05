"""The fonts of an uploaded PowerPoint template: which are on this computer, which stand in for the missing ones,
and the fonts the template carries inside it.

  installed()            the font families on this computer (read from the font files' own name tables, once)
  stand_in(name)         a metric-compatible font for one that isn't installed (Carlito for Calibri, Liberation Sans
                         for Arial ...): the same widths, so lines break where PowerPoint breaks them
  css(name)              the stack the preview uses: the font itself, then its stand-ins, then its kind
  report(names, embedded) what the page tells you: each template font missing here and what is shown instead
  embedded(prs)          the fonts embedded in the .pptx (p:embeddedFontLst), as TrueType data the browser can load

The .pptx itself always names the template's own fonts: PowerPoint uses them wherever they are installed.
"""
from __future__ import annotations

import os
import struct
import sys
import threading
from pathlib import Path

# metric-compatible stand-ins first (same advance widths), then the closest look-alikes
STAND_INS: dict[str, tuple[str, ...]] = {
    "calibri": ("Carlito", "Segoe UI", "Helvetica Neue", "Arial"),
    "calibri light": ("Carlito", "Segoe UI Light", "Helvetica Neue", "Arial"),
    "cambria": ("Caladea", "Georgia", "Times New Roman"),
    "arial": ("Liberation Sans", "Arimo", "Helvetica", "Helvetica Neue"),
    "helvetica": ("Arial", "Liberation Sans", "Arimo", "Helvetica Neue"),
    "helvetica neue": ("Helvetica", "Arial", "Liberation Sans"),
    "arial narrow": ("Liberation Sans Narrow", "Helvetica Neue Condensed", "Arial"),
    "times new roman": ("Liberation Serif", "Tinos", "Times", "Georgia"),
    "times": ("Times New Roman", "Liberation Serif", "Tinos"),
    "courier new": ("Liberation Mono", "Cousine", "Courier", "Menlo"),
    "georgia": ("Gelasio", "Times New Roman", "Liberation Serif"),
    "segoe ui": ("Selawik", "Helvetica Neue", "Arial"),
    "verdana": ("DejaVu Sans", "Verdana", "Arial"),
    "tahoma": ("DejaVu Sans", "Verdana", "Arial"),
    "trebuchet ms": ("Fira Sans", "Arial"),
    "century gothic": ("TeX Gyre Adventor", "URW Gothic", "Avenir", "Futura", "Arial"),
    "gill sans mt": ("Gill Sans", "Gill Sans Nova", "Lato", "Arial"),
    "palatino linotype": ("Palatino", "TeX Gyre Pagella", "URW Palladio L", "Book Antiqua", "Georgia"),
    "book antiqua": ("Palatino Linotype", "Palatino", "TeX Gyre Pagella", "Georgia"),
    "garamond": ("EB Garamond", "Garamond Premier Pro", "Adobe Garamond Pro", "Georgia"),
    "franklin gothic book": ("Libre Franklin", "Arial"),
    "franklin gothic medium": ("Libre Franklin", "Arial"),
    "consolas": ("Inconsolata", "Menlo", "Courier New"),
    "aptos": ("Segoe UI", "Helvetica Neue", "Carlito", "Arial"),
    "aptos display": ("Segoe UI", "Helvetica Neue", "Carlito", "Arial"),
    "candara": ("Segoe UI", "Helvetica Neue", "Arial"),
    "corbel": ("Segoe UI", "Helvetica Neue", "Arial"),
    "constantia": ("Georgia", "Times New Roman"),
    "rockwell": ("Roboto Slab", "Georgia"),
    "tw cen mt": ("Futura", "Century Gothic", "Arial"),
}
# whose widths match exactly (a stand-in from this list keeps line breaks where PowerPoint makes them)
METRIC = {("calibri", "carlito"), ("calibri light", "carlito"), ("cambria", "caladea"), ("arial", "liberation sans"),
          ("arial", "arimo"), ("arial", "helvetica"), ("helvetica", "arial"), ("helvetica", "liberation sans"),
          ("helvetica", "arimo"), ("times new roman", "liberation serif"), ("times new roman", "tinos"),
          ("times new roman", "times"), ("times", "times new roman"), ("courier new", "liberation mono"),
          ("courier new", "cousine"), ("georgia", "gelasio"), ("segoe ui", "selawik"),
          ("arial narrow", "liberation sans narrow"), ("palatino linotype", "tex gyre pagella"),
          ("book antiqua", "tex gyre pagella"), ("century gothic", "tex gyre adventor")}
SERIF_HINT = ("serif", "times", "georgia", "garamond", "cambria", "palatino", "antiqua", "baskerville", "didot",
              "bodoni", "caslon", "minion", "charter", "rockwell", "constantia", "book", "century schoolbook")
MONO_HINT = ("mono", "courier", "consolas", "menlo", "code")


def _font_dirs() -> list[Path]:
    home = Path.home()
    if sys.platform == "darwin":
        dirs = [Path("/System/Library/Fonts"), Path("/System/Library/Fonts/Supplemental"), Path("/Library/Fonts"),
                home / "Library" / "Fonts",
                # Microsoft Office for Mac keeps its fonts (Calibri, Cambria, Aptos ...) inside the app
                Path("/Applications/Microsoft PowerPoint.app/Contents/Resources/DFonts")]
    elif os.name == "nt":
        win = Path(os.environ.get("WINDIR", r"C:\Windows"))
        dirs = [win / "Fonts"]
        if os.environ.get("LOCALAPPDATA"):
            dirs.append(Path(os.environ["LOCALAPPDATA"]) / "Microsoft" / "Windows" / "Fonts")
    else:
        dirs = [Path("/usr/share/fonts"), Path("/usr/local/share/fonts"), home / ".fonts", home / ".local/share/fonts"]
    return [d for d in dirs if d.is_dir()]


def _sfnt_names(data: bytes, base: int = 0) -> tuple[set[str], str]:
    """(family names (name IDs 1 and 16), subfamily (ID 2, "regular", "bold" ...)) of one sfnt font at base."""
    out: set[str] = set()
    sub = ""
    try:
        num = struct.unpack_from(">H", data, base + 4)[0]
        for i in range(min(num, 64)):
            tag, _cs, off, length = struct.unpack_from(">4sIII", data, base + 12 + 16 * i)
            if tag != b"name":
                continue
            _fmt, count, strings = struct.unpack_from(">HHH", data, off)
            for j in range(min(count, 512)):
                pid, eid, lang, nid, ln, so = struct.unpack_from(">HHHHHH", data, off + 6 + 12 * j)
                if nid not in (1, 2, 16):
                    continue
                raw = data[off + strings + so: off + strings + so + ln]
                if pid == 3 or pid == 0:
                    name = raw.decode("utf-16-be", "ignore")
                elif pid == 1 and lang == 0:
                    name = raw.decode("mac_roman", "ignore")
                else:
                    continue
                name = name.strip()
                if name and nid == 2:
                    sub = sub or name.lower()
                elif name:
                    out.add(name.lower())
            break
    except (struct.error, IndexError):
        pass
    return out, sub


def _file_faces(path: Path) -> list[tuple[set[str], str, int]]:
    """[(families, subfamily, index in a collection)] of a font file."""
    try:
        with open(path, "rb") as f:
            head = f.read(4)
            if head == b"ttcf":
                f.seek(0)
                data = f.read(4 * 1024 * 1024)
                n = struct.unpack_from(">I", data, 8)[0]
                return [(*_sfnt_names(data, struct.unpack_from(">I", data, 12 + 4 * i)[0]), i) for i in range(min(n, 32))]
            if head not in (b"\x00\x01\x00\x00", b"OTTO", b"true"):
                return []
            f.seek(0)
            return [(*_sfnt_names(f.read(4 * 1024 * 1024)), 0)]
    except (OSError, struct.error):
        return []


_installed: set[str] | None = None
_files: dict[str, list[tuple[str, int, str]]] = {}
_lock = threading.Lock()


def installed() -> set[str]:
    """Lowercase family names of the fonts on this computer (scanned once; a few hundred file headers)."""
    global _installed
    with _lock:
        if _installed is not None:
            return _installed
        found: set[str] = set()
        seen = 0
        for d in _font_dirs():
            for root, _dirs, files in os.walk(d):
                for fn in files:
                    if fn.lower().endswith((".ttf", ".otf", ".ttc", ".otc")):
                        path = str(Path(root) / fn)
                        for fams, sub, idx in _file_faces(Path(path)):
                            found |= fams
                            for fam in fams:
                                _files.setdefault(fam, []).append((path, idx, sub))
                        seen += 1
                        if seen > 6000:
                            break
        _installed = found
        return found


_fonts: dict = {}


def _pil_font(name: str, bold: bool):
    """A Pillow font for the family (its regular or bold face), else None."""
    key = (name.lower(), bold)
    if key in _fonts:
        return _fonts[key]
    installed()
    faces = _files.get(name.lower()) or []
    want = ("bold",) if bold else ("regular", "roman", "book", "normal", "medium")
    pick = next((f for f in faces if f[2] in want), None) or next((f for f in faces if ("bold" in f[2]) == bold), None) \
        or (faces[0] if faces else None)
    font = None
    if pick:
        try:
            from PIL import ImageFont
            font = ImageFont.truetype(pick[0], 100, index=pick[1])
        except Exception:
            font = None
    _fonts[key] = font
    return font


_measurers: dict = {}


def measurer(name: str, bold: bool = False):
    """width(text, size) in points with the font itself (or its stand-in), None when neither is installed here.
    The widths of the words it has seen are kept (a deck measures the same words at many sizes)."""
    key = ((name or "").strip().lower(), bool(bold))
    if key in _measurers:
        return _measurers[key]
    out = None
    for fam in [name, *STAND_INS.get(key[0], ())]:
        if fam and has(fam):
            f = _pil_font(fam, bold)
            if f is not None:
                seen: dict = {}

                def out(text, size, f=f, seen=seen):
                    w = seen.get(text)
                    if w is None:
                        if len(seen) > 50000:
                            seen.clear()
                        w = seen[text] = f.getlength(text)
                    return w * size / 100
                break
    _measurers[key] = out
    return out


def lines(text: str, name: str, size: float, width_pt: float, bold: bool = False, measure=None) -> int | None:
    """How many lines text wraps to in a box width_pt wide (PowerPoint wraps at spaces), None without the font.
    measure: a width(text, size) to use instead of the font's own (app/slides_system.py: the first font of a stack
    that is here)."""
    m = measure or measurer(name, bold)
    if m is None:
        return None
    n = 0
    space = m(" ", size)
    for part in str(text or "").split("\n"):
        rows, cur = 1, 0.0
        for w in part.split():
            lw = m(w, size)
            if cur and cur + space + lw > width_pt:
                rows += 1
                cur = lw
            else:
                cur = cur + space + lw if cur else lw
            while cur > width_pt and width_pt > 0:  # a word longer than the line breaks by itself
                rows += 1
                cur -= width_pt
        n += rows
    return max(1, n)


def line_height(name: str, bold: bool = False) -> float | None:
    """The font's own line height as a multiple of its size (what PowerPoint calls single spacing: Calibri 1.22,
    Arial 1.15), from the font or its stand-in; None when neither is here."""
    for fam in [name, *STAND_INS.get((name or "").strip().lower(), ())]:
        if fam and has(fam):
            f = _pil_font(fam, bold)
            try:
                h = float(f.font.height) / 100 if f is not None else 0.0
            except Exception:
                h = 0.0
            if 0.8 <= h <= 2.0:
                return h
    return None


def has(name: str) -> bool:
    return bool(name) and name.strip().lower() in installed()


def kind(name: str) -> str:
    low = (name or "").lower()
    if any(m in low for m in MONO_HINT):
        return "monospace"
    if any(s in low for s in SERIF_HINT) and "sans" not in low:
        return "serif"
    return "sans-serif"


def stand_in(name: str) -> tuple[str | None, bool]:
    """(an installed font to show instead of name, whether its widths match), (None, False) when none is."""
    low = (name or "").strip().lower()
    for alt in STAND_INS.get(low, ()):
        if has(alt):
            return alt, (low, alt.lower()) in METRIC
    return None, False


def _q(name: str) -> str:
    return "'" + name.replace("\\", "").replace("'", "") + "'"


GENERIC = {"serif": "Georgia, 'Times New Roman', serif", "monospace": "Menlo, Consolas, 'Courier New', monospace",
           "sans-serif": "'Helvetica Neue', Helvetica, Arial, sans-serif"}


def css(name: str) -> str:
    """The font, its stand-ins, then its kind of font."""
    if not name:
        return GENERIC["sans-serif"]
    alts = [a for a in STAND_INS.get(name.strip().lower(), ())]
    return ", ".join([_q(name)] + [_q(a) for a in alts] + [GENERIC[kind(name)]])


def report(names, embedded_names=()) -> list[dict]:
    """For each font the template uses: {font, installed, embedded, shown_as, metric}; shown_as is None when the font
    itself is shown (installed here, or embedded in the template)."""
    out = []
    emb = {n.lower() for n in embedded_names}
    for n in sorted({x for x in names if x}, key=str.lower):
        if n.startswith("+"):
            continue
        ok = has(n)
        e = n.lower() in emb
        alt, metric = (None, False) if (ok or e) else stand_in(n)
        out.append({"font": n, "installed": ok, "embedded": e, "shown_as": alt if not (ok or e) else None,
                    "metric": metric})
    return out


def note(rep: list[dict]) -> str:
    """One plain sentence about the fonts that aren't here ("" when every font is)."""
    missing = [r for r in rep if not r["installed"] and not r["embedded"]]
    if not missing:
        return ""
    parts = []
    for r in missing:
        if r["shown_as"]:
            parts.append(f"{r['font']} (shown as {r['shown_as']}{', the same widths' if r['metric'] else ''})")
        else:
            parts.append(f"{r['font']} (shown in a similar font)")
    return ("This template uses fonts that aren't on this computer: " + "; ".join(parts) +
            ". The .pptx keeps the template's fonts, so PowerPoint uses them wherever they are installed.")


# ---------------------------------------------------------------- fonts embedded in the template
def _eot_to_sfnt(raw: bytes) -> bytes | None:
    """The TrueType data in an Embedded OpenType font (.fntdata, as PowerPoint embeds fonts), None when it is
    compressed (MicroType Express) and can't be read without a decoder. Plain TrueType/OpenType comes back as is."""
    if raw[:4] in (b"\x00\x01\x00\x00", b"OTTO", b"true"):
        return raw
    try:
        total, data_size, version, flags = struct.unpack_from("<IIII", raw, 0)
        if version not in (0x00010000, 0x00020001, 0x00020002) or total > len(raw) + 16:
            return None
        if flags & 0x4:  # TTEMBED_TTCOMPRESSED
            return None
        data = raw[total - data_size: total] if total <= len(raw) else raw[-data_size:]
        if flags & 0x10000000:  # TTEMBED_XORENCRYPTDATA
            data = bytes(b ^ 0x50 for b in data)
        return data if data[:4] in (b"\x00\x01\x00\x00", b"OTTO", b"true") else None
    except struct.error:
        return None


def embedded(prs) -> list[dict]:
    """[{family, weight, style, data (TrueType bytes) or None, readable}] for each embedded font face."""
    P = "{http://schemas.openxmlformats.org/presentationml/2006/main}"
    R = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
    out = []
    lst = prs.part._element.find(f"{P}embeddedFontLst")
    if lst is None:
        return out
    for ef in lst.findall(f"{P}embeddedFont"):
        f = ef.find(f"{P}font")
        fam = (f.get("typeface") if f is not None else "") or ""
        for tag, weight, style in (("regular", 400, "normal"), ("bold", 700, "normal"), ("italic", 400, "italic"),
                                   ("boldItalic", 700, "italic")):
            el = ef.find(f"{P}{tag}")
            if el is None or not el.get(f"{R}id"):
                continue
            try:
                blob = prs.part.related_part(el.get(f"{R}id")).blob
            except Exception:
                continue
            data = _eot_to_sfnt(blob)
            out.append({"family": fam, "weight": weight, "style": style, "data": data, "readable": data is not None})
    return out
