"""The fonts of an uploaded PowerPoint template: which are on this computer, which stand in for the missing ones,
and the fonts the template carries inside it.

  installed()            the font families on this computer (read from the font files' own name tables, once)
  stand_in(name)         a metric-compatible font for one that isn't installed (Carlito for Calibri, Liberation Sans
                         for Arial ...): the same widths, so lines break where PowerPoint breaks them
  css(name)              the stack the preview uses: the font itself, then its stand-ins, then its kind
  report(names, embedded) what the page tells you: each template font missing here and what is shown instead
  embedded(prs)          the fonts embedded in the .pptx (p:embeddedFontLst), as TrueType data the browser can load

The .pptx itself always names the template's own fonts: PowerPoint uses them wherever they are installed.

The built-in themes are set in fonts the app carries (static/slidefonts, each under the SIL Open Font License 1.1,
its licence beside it), so a deck looks the same in the preview, in PowerPoint and in Keynote:

  Source Sans 3 3.052     regular, bold, italic, bold italic   github.com/adobe-fonts/source-sans (release 3.052R)
  Source Serif 4 4.005    regular, bold, italic, bold italic   github.com/adobe-fonts/source-serif (release 4.005R)
  Source Code Pro 2.042   regular, bold                        github.com/adobe-fonts/source-code-pro (release 2.042R-u)
  Libertinus Math 7.051   regular: the maths symbols the three above do not have (nabla, element of, the
                          double-struck letters ...)            github.com/alerque/libertinus (release v7.051)

  BUNDLED, bundled_file(name, bold, italic), bundled_faces()   the files, and what the page loads with @font-face
  runs(text, name)       text split where a character is not in the font but is in the symbols font
  embed(prs)             the bundled fonts a deck names, embedded in the .pptx (p:embeddedFontLst) the way PowerPoint
                         embeds fonts: Embedded OpenType parts (.fntdata) with the font data XOR-obfuscated
  not_embedded(prs)      the fonts a deck names that are not in the file (what the export note says)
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
    "aptos": ("Aptos Display", "Segoe UI", "Helvetica Neue", "Carlito", "Arial"),
    "aptos display": ("Aptos", "Segoe UI", "Helvetica Neue", "Carlito", "Arial"),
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


# ---------------------------------------------------------------- the fonts the app carries (static/slidefonts)
SANS_FONT, SERIF_FONT, MONO_FONT, SYMBOL_FONT = "Source Sans 3", "Source Serif 4", "Source Code Pro", "Libertinus Math"
BUNDLED: dict[str, dict] = {
    SANS_FONT: {"kind": "sans-serif", "pitch_family": 0x22, "faces": {
        "regular": "SourceSans3-Regular.ttf", "bold": "SourceSans3-Bold.ttf",
        "italic": "SourceSans3-It.ttf", "boldItalic": "SourceSans3-BoldIt.ttf"}},
    SERIF_FONT: {"kind": "serif", "pitch_family": 0x12, "faces": {
        "regular": "SourceSerif4-Regular.ttf", "bold": "SourceSerif4-Bold.ttf",
        "italic": "SourceSerif4-It.ttf", "boldItalic": "SourceSerif4-BoldIt.ttf"}},
    MONO_FONT: {"kind": "monospace", "pitch_family": 0x31, "faces": {
        "regular": "SourceCodePro-Regular.ttf", "bold": "SourceCodePro-Bold.ttf"}},
    SYMBOL_FONT: {"kind": "serif", "pitch_family": 0x12, "faces": {"regular": "LibertinusMath-Regular.ttf"}},
}
_BUNDLED_LOW = {k.lower(): k for k in BUNDLED}
FACES = ("regular", "bold", "italic", "boldItalic")  # the four a .pptx can embed, as p:embeddedFont names them


def bundled_dir() -> Path:
    from . import paths
    return paths.static_dir() / "slidefonts"


def bundled_name(name: str) -> str | None:
    """The bundled family as the app writes it ("Source Sans 3" for "source sans 3"), None for any other font."""
    return _BUNDLED_LOW.get((name or "").strip().strip("'\"").lower())


def face_key(bold: bool = False, italic: bool = False) -> str:
    return "boldItalic" if bold and italic else "bold" if bold else "italic" if italic else "regular"


def bundled_file(name: str, bold: bool = False, italic: bool = False) -> Path | None:
    """The file of a bundled family's face (the nearest one it has: Source Code Pro has no italic), None when the
    font is not bundled or its file is missing."""
    fam = bundled_name(name)
    if not fam:
        return None
    faces = BUNDLED[fam]["faces"]
    fn = faces.get(face_key(bold, italic)) or faces.get(face_key(bold, False)) or faces["regular"]
    p = bundled_dir() / fn
    return p if p.is_file() else None


def bundled_faces() -> list[dict]:
    """[{family, weight, style, file}] of every bundled face (static/slides.js declares the same with @font-face)."""
    out = []
    for fam, info in BUNDLED.items():
        for key, fn in info["faces"].items():
            out.append({"family": fam, "weight": 700 if key.startswith("bold") else 400,
                        "style": "italic" if key.lower().endswith("italic") else "normal", "file": fn})
    return out


def _table(data: bytes, tag: bytes) -> bytes:
    """One table of an sfnt font (b"" when it has none)."""
    try:
        num = struct.unpack_from(">H", data, 4)[0]
        for i in range(min(num, 64)):
            t, _cs, off, length = struct.unpack_from(">4sIII", data, 12 + 16 * i)
            if t == tag:
                return data[off: off + length]
    except struct.error:
        pass
    return b""


def _cmap(data: bytes) -> frozenset:
    """The characters a font has glyphs for (its Unicode cmap, formats 4 and 12)."""
    cm = _table(data, b"cmap")
    out: set[int] = set()
    try:
        n = struct.unpack_from(">H", cm, 2)[0]
        subs = [struct.unpack_from(">HHI", cm, 4 + 8 * i) for i in range(n)]
        # the full repertoire (format 12) when the font has one, else the basic plane (format 4)
        subs.sort(key=lambda r: 0 if (r[0], r[1]) in ((3, 10), (0, 4), (0, 6)) else 1 if (r[0], r[1]) in ((3, 1), (0, 3)) else 2)
        for _pid, _eid, off in subs:
            fmt = struct.unpack_from(">H", cm, off)[0]
            if fmt == 12:
                groups = struct.unpack_from(">I", cm, off + 12)[0]
                for g in range(min(groups, 20000)):
                    a, b, _gid = struct.unpack_from(">III", cm, off + 16 + 12 * g)
                    if b - a < 70000:
                        out.update(range(a, b + 1))
            elif fmt == 4:
                segx2 = struct.unpack_from(">H", cm, off + 6)[0]
                seg = segx2 // 2
                ends = struct.unpack_from(f">{seg}H", cm, off + 14)
                starts = struct.unpack_from(f">{seg}H", cm, off + 16 + segx2)
                deltas = struct.unpack_from(f">{seg}h", cm, off + 16 + 2 * segx2)
                ro_at = off + 16 + 3 * segx2
                ranges = struct.unpack_from(f">{seg}H", cm, ro_at)
                for i in range(seg):
                    for c in range(starts[i], ends[i] + 1):
                        if c == 0xFFFF:
                            continue
                        if ranges[i] == 0:
                            gid = (c + deltas[i]) & 0xFFFF
                        else:
                            gid = struct.unpack_from(">H", cm, ro_at + 2 * i + ranges[i] + 2 * (c - starts[i]))[0]
                        if gid:
                            out.add(c)
            if out:
                break
    except (struct.error, IndexError):
        pass
    return frozenset(out)


_cmaps: dict[str, frozenset] = {}


def covered(name: str) -> frozenset:
    """The characters a bundled family has (its regular face; every face of a family has the same)."""
    fam = bundled_name(name)
    if not fam:
        return frozenset()
    if fam not in _cmaps:
        p = bundled_file(fam)
        try:
            _cmaps[fam] = _cmap(p.read_bytes()) if p else frozenset()
        except OSError:
            _cmaps[fam] = frozenset()
    return _cmaps[fam]


def runs(text: str, name: str) -> list[tuple[str, str]]:
    """[(text, font)]: text in a bundled font, split where a character is one the font does not have and the symbols
    font does (the browser falls back to it the same way, character by character). Any other font: one run."""
    fam = bundled_name(name)
    if not fam or fam == SYMBOL_FONT or not text:
        return [(text, name)]
    own = covered(fam)
    if not own or all(ord(c) in own for c in text):
        return [(text, fam)]
    sym = covered(SYMBOL_FONT)
    out: list[tuple[str, str]] = []
    for c in text:
        f = SYMBOL_FONT if (ord(c) not in own and ord(c) in sym) else fam
        if out and out[-1][1] == f:
            out[-1] = (out[-1][0] + c, f)
        else:
            out.append((c, f))
    return out


def _office_font_dirs() -> list[Path]:
    """Folders where Microsoft Office keeps fonts for itself (Calibri, Aptos, Century Gothic ...; the fonts it
    downloads on demand on Windows): PowerPoint sets text in them, but the system doesn't list them, so a browser
    can't find them by name. The preview loads them from here (web_faces)."""
    # RB_OFFICE_FONTS: more such folders (Office installed somewhere else; the tests), separated like PATH
    more = [Path(d) for d in os.environ.get("RB_OFFICE_FONTS", "").split(os.pathsep) if d.strip()]
    if sys.platform == "darwin":
        return more + [Path(f"/Applications/Microsoft {app}.app/Contents/Resources/DFonts") for app in ("PowerPoint", "Word", "Excel")]
    if os.name == "nt" and os.environ.get("LOCALAPPDATA"):
        return more + [Path(os.environ["LOCALAPPDATA"]) / "Microsoft" / "FontCache" / "4" / "CloudFonts"]
    return more


def _font_dirs() -> list[Path]:
    home = Path.home()
    if sys.platform == "darwin":
        dirs = [Path("/System/Library/Fonts"), Path("/System/Library/Fonts/Supplemental"), Path("/Library/Fonts"),
                home / "Library" / "Fonts"]
    elif os.name == "nt":
        win = Path(os.environ.get("WINDIR", r"C:\Windows"))
        dirs = [win / "Fonts"]
        if os.environ.get("LOCALAPPDATA"):
            dirs.append(Path(os.environ["LOCALAPPDATA"]) / "Microsoft" / "Windows" / "Fonts")
    else:
        dirs = [Path("/usr/share/fonts"), Path("/usr/local/share/fonts"), home / ".fonts", home / ".local/share/fonts"]
    return [d for d in dirs + _office_font_dirs() if d.is_dir()]


def _sfnt_names(f, base: int = 0) -> tuple[set[str], str]:
    """(family names (name IDs 1 and 16), subfamily (ID 2, "regular", "bold" ...)) of the sfnt font at base in the
    open file f. Only the table list and the name table are read: a scan of a computer's fonts reads a few
    megabytes, not every font file whole (about a gigabyte on a Mac: slow on a disk that hasn't read them yet)."""
    out: set[str] = set()
    sub = ""
    try:
        f.seek(base)
        num = struct.unpack(">H", f.read(6)[4:6])[0]
        f.seek(base + 12)
        tables = f.read(16 * min(num, 64))
        for i in range(len(tables) // 16):
            tag, _cs, off, length = struct.unpack_from(">4sIII", tables, 16 * i)
            if tag != b"name":
                continue
            f.seek(off)
            data = f.read(min(length, 1024 * 1024))
            _fmt, count, strings = struct.unpack_from(">HHH", data, 0)
            for j in range(min(count, 512)):
                pid, eid, lang, nid, ln, so = struct.unpack_from(">HHHHHH", data, 6 + 12 * j)
                if nid not in (1, 2, 16):
                    continue
                raw = data[strings + so: strings + so + ln]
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
            head = f.read(12)
            if head[:4] == b"ttcf":
                n = min(struct.unpack_from(">I", head, 8)[0], 32)
                starts = struct.unpack(f">{n}I", f.read(4 * n))
                return [(*_sfnt_names(f, at), i) for i, at in enumerate(starts)]
            if head[:4] not in (b"\x00\x01\x00\x00", b"OTTO", b"true"):
                return []
            return [(*_sfnt_names(f), 0)]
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
    own = bundled_file(name, bold)
    if own is not None:  # the app's own file, never a font of the same name installed here (it may be another version)
        try:
            from PIL import ImageFont
            # plain advances, no kerning: the same on every computer, and never narrower than PowerPoint sets it.
            # At 1000 px (the fonts' units per em) an advance is the font's own number, not one rounded to a pixel
            _fonts[key] = ImageFont.truetype(str(own), 1000, layout_engine=ImageFont.Layout.BASIC)
        except Exception:
            _fonts[key] = None
        return _fonts[key]
    installed()
    # Office's own copy first: the one PowerPoint sets the text in (web_faces)
    faces = sorted(_files.get(name.lower()) or [], key=lambda f: 0 if _in_office_dir(f[0]) else 1)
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
                sym = _pil_font(SYMBOL_FONT, False) if bundled_name(fam) not in (None, SYMBOL_FONT) else None

                def out(text, size, f=f, seen=seen, fam=fam, sym=sym):
                    w = seen.get(text)
                    if w is None:
                        if len(seen) > 50000:
                            seen.clear()
                        if sym is not None and not text.isascii():  # a symbol the font lacks is set in the symbols font
                            w = sum((sym if rf == SYMBOL_FONT else f).getlength(rt) for rt, rf in runs(text, fam))
                        else:
                            w = f.getlength(text)
                        seen[text] = w
                    return w * size / f.size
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
                h = float(f.font.height) / f.size if f is not None else 0.0
            except Exception:
                h = 0.0
            if 0.8 <= h <= 2.0:
                return h
    return None


def has(name: str) -> bool:
    """Whether the font can be shown and measured here: installed on this computer, or one the app carries."""
    if not name:
        return False
    if bundled_file(name) is not None:
        return True
    return name.strip().lower() in installed()


def _in_office_dir(path: str) -> bool:
    return any(str(path).startswith(str(d) + os.sep) for d in _office_font_dirs())


_web_faces: dict[str, list[dict]] = {}


def web_faces(name: str) -> list[dict]:
    """[{family, weight, style, path}]: the regular, bold, italic and bold italic files of a font that Microsoft
    Office keeps for itself on this computer (PowerPoint shows it; the system often doesn't list it, so a browser
    can't find it by name), for the page to load as a web font. [] for a font Office doesn't carry (the browser
    finds an installed one by name), one the app carries, or one that isn't here at all."""
    low = (name or "").strip().lower()
    if not low or bundled_file(name) is not None:
        return []
    installed()
    if low in _web_faces:
        return _web_faces[low]
    # Office's own copy even when the system has the font too: it is the one PowerPoint sets the text in, and the
    # two can differ (the Rockwell of macOS is wider than Office's, so lines broke at other words)
    files = [f for f in (_files.get(low) or []) if _in_office_dir(f[0])]
    out: list[dict] = []
    if files:
        seen = set()
        for path, idx, sub in files:
            if idx or path.lower().endswith((".ttc", ".otc")):
                continue  # a collection can't be handed to the browser as one face
            try:
                with open(path, "rb") as f:
                    data = f.read(40 * 1024 * 1024)
            except OSError:
                continue
            # the family as PowerPoint names it (name ID 1: "Aptos Light" is its own font there, not a weight of Aptos)
            if _name_record(data, 1).strip().lower() != low:
                continue
            try:  # bold and italic as the font itself says (head.macStyle), not as its style is worded
                mac = struct.unpack_from(">H", _table(data, b"head"), 44)[0]
                key = (bool(mac & 1), bool(mac & 2))
            except struct.error:
                key = ("bold" in sub, "italic" in sub or "oblique" in sub)
            if key in seen:
                continue
            seen.add(key)
            out.append({"family": name.strip(), "weight": 700 if key[0] else 400, "style": "italic" if key[1] else "normal",
                        "path": path})
        if out and not any(f["weight"] == 400 and f["style"] == "normal" for f in out):
            out = []  # no regular face readable: the stand-in is shown
    _web_faces[low] = out
    return out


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


def bundled_css(name: str) -> str:
    """The stack of a bundled font: the font, the symbols font for what it lacks, then its kind of font."""
    fam = bundled_name(name) or name
    return f"{_q(fam)}, {_q(SYMBOL_FONT)}, {GENERIC[BUNDLED[fam]['kind'] if fam in BUNDLED else kind(fam)]}"


def css(name: str) -> str:
    """The font, its stand-ins, then its kind of font."""
    if not name:
        return GENERIC["sans-serif"]
    if bundled_name(name):
        return bundled_css(name)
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


# ---------------------------------------------------------------- embedding the bundled fonts in a .pptx
EMBED_OK = 0x0002 | 0x0200  # OS/2 fsType: "restricted licence" or "bitmap embedding only" forbid embedding outlines
FONT_REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/font"
FONT_TYPE = "application/x-fontdata"


def embeddable(data: bytes) -> bool:
    """Whether a font's own embedding permission (OS/2 fsType) lets its outlines be embedded in a document."""
    os2 = _table(data, b"OS/2")
    if len(os2) < 10:
        return False
    return not (struct.unpack_from(">H", os2, 8)[0] & EMBED_OK)


def _name_record(data: bytes, nid: int) -> str:
    name = _table(data, b"name")
    try:
        _fmt, count, strings = struct.unpack_from(">HHH", name, 0)
        best = ""
        for j in range(min(count, 512)):
            pid, _eid, lang, n, ln, so = struct.unpack_from(">HHHHHH", name, 6 + 12 * j)
            if n != nid:
                continue
            raw = name[strings + so: strings + so + ln]
            if pid == 3 and lang == 0x409:
                return raw.decode("utf-16-be", "ignore")
            if pid in (0, 3) and not best:
                best = raw.decode("utf-16-be", "ignore")
        return best
    except struct.error:
        return ""


def eot(data: bytes) -> bytes:
    """A TrueType font as an Embedded OpenType file (version 2.1), the form of a .pptx's font parts: a header with
    the font's names, PANOSE, weight and ranges, then the font data XOR-obfuscated (TTEMBED_XORENCRYPTDATA, every
    byte with 0x50), not compressed. _eot_to_sfnt reads it back."""
    os2, head = _table(data, b"OS/2"), _table(data, b"head")
    if len(os2) < 78 or len(head) < 12:
        raise ValueError("not a TrueType font with OS/2 and head tables")
    weight, fs_type = struct.unpack_from(">HH", os2, 4)[0], struct.unpack_from(">H", os2, 8)[0]
    panose = os2[32:42]
    ur = struct.unpack_from(">4I", os2, 42)
    italic = struct.unpack_from(">H", os2, 62)[0] & 1
    cpr = struct.unpack_from(">2I", os2, 78) if len(os2) >= 86 else (1, 0)
    adjust = struct.unpack_from(">I", head, 8)[0]

    def s16(text: str) -> bytes:
        raw = text.encode("utf-16-le")
        return struct.pack("<H", len(raw)) + raw

    names = b"".join(b"\x00\x00" + s16(_name_record(data, nid)) for nid in (1, 2, 5, 4))
    flags = 0x10000000  # TTEMBED_XORENCRYPTDATA
    body = (struct.pack("<II", 0x00020001, flags) + panose + struct.pack("<BBIHH", 1, italic, weight, fs_type, 0x504C)
            + struct.pack("<4I", *ur) + struct.pack("<2I", *cpr) + struct.pack("<I", adjust) + struct.pack("<4I", 0, 0, 0, 0)
            + names + b"\x00\x00" + s16(""))  # (no root string: the font is not tied to a site)
    total = 8 + len(body) + len(data)
    return struct.pack("<II", total, len(data)) + body + bytes(b ^ 0x50 for b in data)


def _panose_hex(data: bytes) -> str:
    return _table(data, b"OS/2")[32:42].hex().upper()


def faces_in(element, out: dict[str, set[str]]) -> dict[str, set[str]]:
    """Adds to out {font: the faces ("regular", "bold", "italic", "boldItalic") its text is set in} for every font
    named on a run under an element (a:latin, a:ea, a:cs, a:sym)."""
    A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
    for rpr in element.iter(f"{A}rPr", f"{A}endParaRPr", f"{A}defRPr"):
        key = face_key(rpr.get("b") in ("1", "true"), rpr.get("i") in ("1", "true"))
        for tag in ("latin", "ea", "cs", "sym"):
            e = rpr.find(f"{A}{tag}")
            face = e.get("typeface") if e is not None else ""
            if face and not face.startswith("+"):
                out.setdefault(face, set()).add(key)
    return out


def _text_parts(prs) -> list:
    """The elements that hold a deck's text: its slides, and the layouts and masters they stand on."""
    out = [s._element for s in prs.slides]
    for m in prs.slide_masters:
        out.append(m.element)
        out.extend(l.element for l in m.slide_layouts)
    return out


def faces_used(prs) -> dict[str, set[str]]:
    """{font: the faces its text is set in} for every font the deck's slides, layouts and masters name on a run."""
    out: dict[str, set[str]] = {}
    for el in _text_parts(prs):
        faces_in(el, out)
    return out


def embedded_names(prs) -> set[str]:
    P = "{http://schemas.openxmlformats.org/presentationml/2006/main}"
    lst = prs.part._element.find(f"{P}embeddedFontLst")
    return {f.get("typeface") or "" for f in lst.iter(f"{P}font")} if lst is not None else set()


def embed(prs, used: dict[str, set[str]] | None = None) -> list[str]:
    """Embed the bundled fonts the deck names (the faces its text is set in, and each font's regular face), so
    PowerPoint shows them on a computer that does not have them. Returns the families embedded. A font whose file
    is missing, or that does not permit embedding, is left out (not_embedded says so)."""
    from pptx.opc.package import Part
    from pptx.opc.packuri import PackURI
    from pptx.oxml import parse_xml
    P = "http://schemas.openxmlformats.org/presentationml/2006/main"
    R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    used = faces_used(prs) if used is None else used
    have = embedded_names(prs)
    todo = []
    for name in sorted(used):
        fam = bundled_name(name)
        if not fam or fam in have or fam in [t[0] for t in todo]:
            continue
        want = {"regular"} | {k for n, ks in used.items() if bundled_name(n) == fam for k in ks}
        parts = []
        for key in FACES:
            fn = BUNDLED[fam]["faces"].get(key)
            if key not in want or not fn:
                continue
            try:
                data = (bundled_dir() / fn).read_bytes()
            except OSError:
                continue
            if embeddable(data):
                parts.append((key, data))
        if parts and parts[0][0] == "regular":
            todo.append((fam, parts))
    if not todo:
        return []
    pres = prs.part._element
    lst = pres.find(f"{{{P}}}embeddedFontLst")
    if lst is None:
        lst = parse_xml(f'<p:embeddedFontLst xmlns:p="{P}" xmlns:r="{R}"/>')
        # its place in p:presentation: after the sizes (and smart tags), before everything else
        after = None
        for tag in ("smartTags", "notesSz", "sldSz", "sldIdLst", "handoutMasterIdLst", "notesMasterIdLst", "sldMasterIdLst"):
            after = pres.find(f"{{{P}}}{tag}")
            if after is not None:
                break
        if after is not None:
            after.addnext(lst)
        else:
            pres.insert(0, lst)
    package = prs.part.package
    taken = {str(part.partname) for part in package.iter_parts()}
    n = 1
    for fam, parts in todo:
        ef = lst.makeelement(f"{{{P}}}embeddedFont", {})
        ef.append(ef.makeelement(f"{{{P}}}font", {"typeface": fam, "panose": _panose_hex(parts[0][1]),
                                                  "pitchFamily": str(BUNDLED[fam]["pitch_family"]), "charset": "0"}))
        for key, data in parts:
            while f"/ppt/fonts/font{n}.fntdata" in taken:
                n += 1
            uri = f"/ppt/fonts/font{n}.fntdata"
            taken.add(uri)
            part = Part(PackURI(uri), FONT_TYPE, package, eot(data))
            ef.append(ef.makeelement(f"{{{P}}}{key}", {f"{{{R}}}id": prs.part.relate_to(part, FONT_REL)}))
        lst.append(ef)
    pres.set("embedTrueTypeFonts", "1")  # PowerPoint keeps the fonts in the file when it saves the deck again
    return [fam for fam, _ in todo]


def _latin_attrs(fam: str) -> dict:
    p = bundled_file(fam)
    try:
        panose = _panose_hex(p.read_bytes()) if p else ""
    except OSError:
        panose = ""
    out = {"typeface": fam, "pitchFamily": str(BUNDLED[fam]["pitch_family"]), "charset": "0"}
    if panose.strip("0"):
        out["panose"] = panose
    return out


def describe(prs) -> None:
    """On every run set in a bundled font: its PANOSE and pitch beside its name (a computer without the font, and
    without the embedded one, picks a font of the same kind), and the symbols font for every script of a symbols
    run (PowerPoint looks some symbols up as East Asian or complex-script text)."""
    A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
    for part in _text_parts(prs):
        for rpr in part.iter(f"{A}rPr", f"{A}endParaRPr", f"{A}defRPr"):
            lat = rpr.find(f"{A}latin")
            fam = bundled_name(lat.get("typeface")) if lat is not None else None
            if not fam:
                continue
            attrs = _latin_attrs(fam)
            for k, v in attrs.items():
                lat.set(k, v)
            if fam == SYMBOL_FONT:
                prev = lat
                for tag in ("ea", "cs", "sym"):
                    e = rpr.find(f"{A}{tag}")
                    if e is None:
                        e = rpr.makeelement(f"{A}{tag}", {})
                        prev.addnext(e)
                    for k, v in attrs.items():
                        e.set(k, v)
                    prev = e


def scheme(prs, head: str, body: str) -> None:
    """The deck's theme font scheme: its heading and body font (what a new text box typed in PowerPoint is set in)."""
    A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
    from lxml import etree
    for master in prs.slide_masters:
        for rel in master.part.rels.values():
            if not rel.reltype.endswith("/theme"):
                continue
            part = rel.target_part
            root = etree.fromstring(part.blob)
            fs = root.find(f".//{A}fontScheme")
            if fs is None:
                continue
            for tag, name in (("majorFont", head), ("minorFont", body)):
                lat = fs.find(f"{A}{tag}/{A}latin")
                if lat is None or not name:
                    continue
                for k in list(lat.attrib):
                    del lat.attrib[k]
                for k, v in (_latin_attrs(bundled_name(name)) if bundled_name(name) else {"typeface": name}).items():
                    lat.set(k, v)
            part._blob = etree.tostring(root, xml_declaration=True, encoding="UTF-8", standalone=True)


def not_embedded(prs, used: dict[str, set[str]] | None = None) -> list[str]:
    """The fonts the deck's slides name that are not embedded in the file, in the order of the alphabet."""
    used = faces_used(prs) if used is None else used
    have = {n.lower() for n in embedded_names(prs)}
    return sorted({n for n in used if n.lower() not in have}, key=str.lower)


def export_note(missing: list[str]) -> str:
    """What the page says after a deck is saved when some of its fonts are not in the file ("" when all are)."""
    if not missing:
        return ""
    names = missing[0] if len(missing) == 1 else ", ".join(missing[:-1]) + " and " + missing[-1]
    it = "it is" if len(missing) == 1 else "they are"
    return (f"This deck uses {names}, and {it} not embedded in the file: on a computer without "
            f"{'it' if len(missing) == 1 else 'them'}, PowerPoint shows a similar font and lines may break elsewhere.")
