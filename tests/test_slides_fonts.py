"""The fonts the app carries for slides (app/slides_fonts.py, static/slidefonts): every built-in theme is set in
them, the layout measures with them alone, the page loads the same files, and the .pptx embeds them the way
PowerPoint embeds fonts, so a deck is the same in the preview, in PowerPoint and on a computer without the fonts.

Run:  python -m pytest -q tests/test_slides_fonts.py
"""
from __future__ import annotations

import io
import re
import struct
import zipfile
from pathlib import Path

import pytest

pytest.importorskip("pptx")
from pptx import Presentation  # noqa: E402

from research_brain import paths  # noqa: E402
from research_brain import slides as S  # noqa: E402
from research_brain import slides_design as D  # noqa: E402
from research_brain import slides_fonts as Fo  # noqa: E402
from research_brain import slides_system as G  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
P_NS = "{http://schemas.openxmlformats.org/presentationml/2006/main}"
R_NS = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
A_NS = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
MATHS = "∇·E = ρ/ε₀ for every x ∈ ℝ, and α ≤ β"
DECK = {"title": "Fonts", "slides": [
    {"layout": "title", "title": "A deck in the app's own fonts", "subtitle": "Group meeting"},
    {"layout": "bullets", "title": "Gauss's law", "bullets": [MATHS, "A plain point", "Another plain point"]},
    {"layout": "quote", "title": "Said", "quote": "The simplest control that could possibly work.", "by": "Reviewer 2"},
    {"layout": "table", "title": "Points", "columns": ["Point", "Power (kW)"], "rows": [["Low", "0.6"], ["x ∈ ℝ", "1.5"]]},
]}


@pytest.fixture
def data_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("RB_DATA_DIR", str(tmp_path / "data"))
    return tmp_path


def _export(key="@lab", outline=DECK):
    o, _ = S.normalize(outline)
    raw, _name = S.export({**o, "as_is": True}, key)
    return raw


def _unpack(blob: bytes) -> bytes:
    """The font inside an Embedded OpenType part, read from its header alone (not with the app's own reader)."""
    total, size, version, flags = struct.unpack_from("<IIII", blob, 0)
    assert total == len(blob) and version == 0x00020001
    assert struct.unpack_from("<H", blob, 34)[0] == 0x504C  # the EOT magic number, after PANOSE, weight and fsType
    assert flags & 0x10000000 and not flags & 0x4  # obfuscated, not compressed
    return bytes(b ^ 0x50 for b in blob[total - size:])


# ---------------------------------------------------------------- the files
def test_the_bundled_fonts_are_here_with_their_licences_and_may_be_embedded():
    d = Fo.bundled_dir()
    assert d == paths.static_dir() / "slidefonts"  # under static/: served by the app and packed into the wheel
    files = sorted(p.name for p in d.glob("*.ttf"))
    assert files == sorted(f["file"] for f in Fo.bundled_faces())  # no file the app does not use
    for fam, info in Fo.BUNDLED.items():
        assert "regular" in info["faces"]
        for key, fn in info["faces"].items():
            data = (d / fn).read_bytes()
            assert data[:4] == b"\x00\x01\x00\x00", fn  # TrueType outlines: the kind PowerPoint embeds
            assert Fo.embeddable(data), fn  # OS/2 fsType: installable embedding
            names, sub = Fo._sfnt_names(io.BytesIO(data))
            assert fam.lower() in names, (fn, names)  # the name the file is written with is the font's own
            assert ("bold" in sub) == key.lower().startswith("bold") and ("italic" in sub) == key.lower().endswith("italic")
    for lic in ("OFL-SourceSans3.txt", "OFL-SourceSerif4.txt", "OFL-SourceCodePro.txt", "OFL-Libertinus.txt"):
        assert "SIL Open Font License" in (d / lic).read_text(encoding="utf-8"), lic
    assert sum((d / f).stat().st_size for f in files) < 4.5 * 1024 * 1024  # what the fonts add to the app


def test_a_font_is_named_from_its_name_table_alone():
    """The scan of a computer's fonts (the first deck set in a font of the computer's own) reads each file's table
    list and name table, not the file: a few megabytes over a whole font folder, where reading the files took
    about a gigabyte."""
    class Counted(io.BytesIO):
        got = 0

        def read(self, *a):
            out = super().read(*a)
            Counted.got += len(out)
            return out

    for f in Fo.bundled_faces():
        data = (Fo.bundled_dir() / f["file"]).read_bytes()
        Counted.got = 0
        names, _sub = Fo._sfnt_names(Counted(data))
        assert f["family"].lower() in names
        assert Counted.got < 16 * 1024 < len(data), (f["file"], Counted.got)


def test_every_font_of_a_collection_is_named(tmp_path):
    """A .ttc holds several fonts, each with its own table list somewhere in the file."""
    one = (Fo.bundled_dir() / Fo.BUNDLED["Source Sans 3"]["faces"]["regular"]).read_bytes()
    two = (Fo.bundled_dir() / Fo.BUNDLED["Source Serif 4"]["faces"]["regular"]).read_bytes()

    def moved(data: bytes, by: int) -> bytes:  # the font's tables, their offsets counted from the start of the file
        num = struct.unpack_from(">H", data, 4)[0]
        out = bytearray(data)
        for i in range(num):
            at = 12 + 16 * i + 8
            struct.pack_into(">I", out, at, struct.unpack_from(">I", data, at)[0] + by)
        return bytes(out)

    head = 12 + 4 * 2
    ttc = b"ttcf" + struct.pack(">II", 0x00010000, 2) + struct.pack(">II", head, head + len(one)) \
        + moved(one, head) + moved(two, head + len(one))
    (tmp_path / "both.ttc").write_bytes(ttc)
    faces = Fo._file_faces(tmp_path / "both.ttc")
    assert [(sorted(fams), i) for fams, _sub, i in faces] == [(["source sans 3"], 0), (["source serif 4"], 1)]


def test_the_wheel_packs_the_whole_static_folder():
    """pyproject.toml copies static/ into the package (the fonts and their licences with it)."""
    text = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    assert re.search(r'^"static"\s*=\s*"research_brain/static"', text, re.M)


def test_the_page_declares_the_same_faces():
    js = (ROOT / "static" / "slides.js").read_text(encoding="utf-8")
    faces = re.findall(r"\['([^']+)', (\d+), '(normal|italic)', '([\w-]+\.ttf)'\]", js)
    assert sorted(faces) == sorted((f["family"], str(f["weight"]), f["style"], f["file"]) for f in Fo.bundled_faces())
    assert "const FONT_DIR = '/static/slidefonts/'" in js and "https://" not in "".join(f[3] for f in faces)


@pytest.mark.parametrize("key", sorted(D.THEMES))
def test_every_built_in_theme_is_set_in_a_bundled_font(key):
    t = D.THEMES[key]
    for which in ("head", "body", "mono"):
        if which not in t:
            continue
        name, css = t[which]
        f = Fo.bundled_file(name)
        assert f is not None and f.is_file(), (key, which, name)
        assert G.families(css)[0] == name and G.families(css)[1] == Fo.SYMBOL_FONT and G.bundled(css)
    planned = D.plan(S.normalize(DECK)[0])
    for prims in D.render_deck(planned, key, None, lambda n: False):
        for p in prims:
            for q in p.get("paras") or []:
                assert Fo.bundled_name(q["font"]), (key, q["font"])
            if p["type"] == "table":
                assert Fo.bundled_name(p["font"])


def test_greek_and_the_usual_maths_are_in_the_text_fonts_and_the_rest_in_the_symbols_font():
    for fam in (Fo.SANS_FONT, Fo.SERIF_FONT, Fo.MONO_FONT):
        have = Fo.covered(fam)
        assert all(ord(c) in have for c in "αβγδεθλμπρσφψωΓΔΘΛΣΦΨΩ±×÷−≤≥≠≈∞∂∑∏√∫°µ·→←↑↓²³₀₁₂"), fam
        assert all(ord(c) in have or ord(c) in Fo.covered(Fo.SYMBOL_FONT) for c in "∇∝∈∉⊂∪∩∧∨∀∃∅⇒⇔∼≪≫⟨⟩ℏℝℂℕℤ∥⊥⊗⊕≡"), fam
    assert Fo.runs("plain text", Fo.SANS_FONT) == [("plain text", Fo.SANS_FONT)]
    assert Fo.runs("x ∈ ℝ, α ≤ β", Fo.SANS_FONT) == [("x ", Fo.SANS_FONT), ("∈", Fo.SYMBOL_FONT), (" ", Fo.SANS_FONT),
                                                    ("ℝ", Fo.SYMBOL_FONT), (", α ≤ β", Fo.SANS_FONT)]
    assert Fo.runs("x ∈ ℝ", "Calibri") == [("x ∈ ℝ", "Calibri")]  # any other font is left to the computer


# ---------------------------------------------------------------- measurement
def test_text_is_measured_with_the_bundled_file_alone(monkeypatch):
    from PIL import ImageFont
    css = D.THEMES["lab"]["body"][1]
    own = ImageFont.truetype(str(Fo.bundled_dir() / "SourceSans3-Regular.ttf"), 1000, layout_engine=ImageFont.Layout.BASIC)
    bold = ImageFont.truetype(str(Fo.bundled_dir() / "SourceSans3-Bold.ttf"), 1000, layout_engine=ImageFont.Layout.BASIC)
    serif = ImageFont.truetype(str(Fo.bundled_dir() / "SourceSerif4-Regular.ttf"), 1000, layout_engine=ImageFont.Layout.BASIC)
    text = "Discharge current oscillates"
    assert G.width(text, 20, css) == pytest.approx(own.getlength(text) * 0.02)
    assert G.width(text, 20, css, True) == pytest.approx(bold.getlength(text) * 0.02)
    assert G.width(text, 20, D.THEMES["nature"]["body"][1]) == pytest.approx(serif.getlength(text) * 0.02)
    # a symbol the font lacks is measured in the symbols font, as it is drawn
    sym = ImageFont.truetype(str(Fo.bundled_dir() / "LibertinusMath-Regular.ttf"), 1000, layout_engine=ImageFont.Layout.BASIC)
    assert G.width("x∈ℝ", 20, css) == pytest.approx((own.getlength("x") + sym.getlength("∈") + sym.getlength("ℝ")) * 0.02)
    # not with any other font of the stack, whatever is installed here (no widest-of-stack, no safety margin)
    seen = []
    real = Fo.measurer
    monkeypatch.setattr(Fo, "measurer", lambda name, bold=False: (seen.append(name), real(name, bold))[1])
    monkeypatch.setattr(Fo, "installed", lambda: {"helvetica neue", "helvetica", "arial", "source sans 3"})
    G._measurer.cache_clear()
    try:
        w = G.width(text, 20, css)
        assert seen == [Fo.SANS_FONT] and w == pytest.approx(own.getlength(text) * 0.02)
        one = G.width("word", 20, css) + 0.01  # a box a hair wider than its text: one line, nothing held back
        assert G.lines("word", 20, one, css) == 1
        two = G.width("word word", 20, css)
        assert G.lines("word word", 20, two + 0.01, css) == 1 and G.lines("word word", 20, two - 0.5, css) == 2
        # a font the app does not carry keeps the margin and the widest of its stack
        other = "Arial, 'Helvetica Neue', Helvetica, sans-serif"
        if G.measured(other):
            exact = G.width("word word", 20, other)
            assert G.lines("word word", 20, exact + 0.01, other) == 2 and G.lines("word word", 20, exact / G.SAFE + 0.01, other) == 1
    finally:
        G._measurer.cache_clear()


def test_a_template_keeps_its_own_fonts():
    t = D.from_template({}, {"major": "Garamond", "minor": "Calibri"})
    assert t["head"][0] == "Garamond" and t["body"][0] == "Calibri"
    assert G.families(t["head"][1])[0] == "Garamond" and G.families(t["body"][1])[:2] == ["Calibri", "Carlito"]
    assert not G.bundled(t["head"][1]) and not G.bundled(t["body"][1])


# ---------------------------------------------------------------- the file
@pytest.mark.parametrize("key", ["lab", "nature", "blueprint", "minimal"])
def test_the_pptx_embeds_the_fonts_it_names(data_dir, key):
    raw = _export("@" + key)
    assert S.export_font_note() == ""
    prs = Presentation(io.BytesIO(raw))
    used = Fo.faces_used(prs)
    assert used and all(Fo.bundled_name(n) for n in used), used
    pres = prs.part._element
    assert pres.get("embedTrueTypeFonts") == "1"
    lst = pres.find(f"{P_NS}embeddedFontLst")
    assert lst is not None and pres.index(lst) == pres.index(pres.find(f"{P_NS}notesSz")) + 1  # where the schema has it
    listed = {}
    for ef in lst.findall(f"{P_NS}embeddedFont"):
        font = ef.find(f"{P_NS}font")
        fam = font.get("typeface")
        assert font.get("pitchFamily") == str(Fo.BUNDLED[fam]["pitch_family"])
        for tag in Fo.FACES:
            el = ef.find(f"{P_NS}{tag}")
            if el is None:
                continue
            rel = prs.part.rels[el.get(f"{R_NS}id")]
            assert rel.reltype == Fo.FONT_REL
            part = rel.target_part
            assert str(part.partname).startswith("/ppt/fonts/") and str(part.partname).endswith(".fntdata")
            assert part.content_type == "application/x-fontdata"
            listed[(fam, tag)] = part.blob
    # every font the slides name is embedded, in every face their text is set in (and its regular face)
    assert {fam for fam, _ in listed} == set(used)
    for fam, faces in used.items():
        for face in faces | {"regular"}:
            if face in Fo.BUNDLED[fam]["faces"]:
                assert (fam, face) in listed, (fam, face)
    # each part unpacks to the font file itself, byte for byte
    for (fam, tag), blob in listed.items():
        original = (Fo.bundled_dir() / Fo.BUNDLED[fam]["faces"][tag]).read_bytes()
        assert _unpack(blob) == original, (fam, tag)
        assert Fo._eot_to_sfnt(blob) == original
    assert {(f["family"], f["weight"], f["style"]) for f in Fo.embedded(prs)} >= {(fam, 400, "normal") for fam in used}
    # the package says what the parts are
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        types = z.read("[Content_Types].xml").decode()
        assert "application/x-fontdata" in types
        assert sum(1 for n in z.namelist() if n.startswith("ppt/fonts/")) == len(listed)
    # the theme's own font scheme names them too (what text typed in PowerPoint gets), with PANOSE and pitch
    t = D.THEMES[key]
    for m in prs.slide_masters:
        theme = next(r.target_part for r in m.part.rels.values() if r.reltype.endswith("/theme"))
        from lxml import etree
        fs = etree.fromstring(theme.blob).find(f".//{A_NS}fontScheme")
        major, minor = fs.find(f"{A_NS}majorFont/{A_NS}latin"), fs.find(f"{A_NS}minorFont/{A_NS}latin")
        assert major.get("typeface") == t["head"][0] and minor.get("typeface") == t["body"][0]
        assert len(major.get("panose")) == 20 and minor.get("pitchFamily")


def test_a_symbol_the_text_font_lacks_is_a_run_in_the_embedded_symbols_font(data_dir):
    prs = Presentation(io.BytesIO(_export("@lab")))
    assert Fo.SYMBOL_FONT in Fo.embedded_names(prs)
    import slidefile
    read = slidefile.runs(prs)  # as PowerPoint reads them: the text font of a placeholder's run is its layout's
    para = next(r["para"] for r in read if MATHS.startswith(r["text"]) and r["ph"] == "body")
    mine = [r for r in read if r["para"] is para]
    assert [(r["text"], r["font"]) for r in mine] == Fo.runs(MATHS, Fo.SANS_FONT)
    assert len({(r["size"], r["bold"], r["color"]) for r in mine}) == 1  # one size, weight and colour
    para = next(p for sl in prs.slides for sh in sl.shapes if sh.has_text_frame for p in sh.text_frame.paragraphs
                if "".join(r.text for r in p.runs) == MATHS)
    sym = next(r for r in para.runs if r.font.name == Fo.SYMBOL_FONT)
    faces = [(e.tag.split("}")[1], e.get("typeface")) for e in sym._r.rPr if e.tag.split("}")[1] in ("latin", "ea", "cs", "sym")]
    assert faces == [(t, Fo.SYMBOL_FONT) for t in ("latin", "ea", "cs", "sym")]  # whichever script PowerPoint takes it for
    cell = next(sh for sl in prs.slides for sh in sl.shapes if sh.has_table).table.cell(2, 0)
    assert [(r.text, r.font.name) for r in cell.text_frame.paragraphs[0].runs] == [("x ", Fo.SANS_FONT), ("∈", Fo.SYMBOL_FONT),
                                                                                   (" ", Fo.SANS_FONT), ("ℝ", Fo.SYMBOL_FONT)]
    # a deck without such a symbol does not carry the symbols font
    plain = Presentation(io.BytesIO(_export("@lab", {"title": "P", "slides": [{"layout": "bullets", "title": "Plain", "bullets": ["α ≤ β"]}]})))
    assert Fo.embedded_names(plain) == {Fo.SANS_FONT}


def test_the_page_is_told_when_a_font_is_not_in_the_file(data_dir, monkeypatch):
    # a font the user picked for the titles: named in the file, not embedded, and the note says which
    o, _ = S.normalize({**DECK, "type": {"heading": {"font": "Georgia"}}})
    raw, _ = S.export({**o, "as_is": True}, "@lab")
    note = S.export_font_note()
    assert note.startswith("This deck uses Georgia, and it is not embedded in the file") and "Source" not in note
    assert Fo.SANS_FONT in Fo.embedded_names(Presentation(io.BytesIO(raw)))
    # embedding fails for some reason: the deck is still made, and the note names every font it uses
    def boom(*a, **k):
        raise OSError("no font files")
    monkeypatch.setattr(Fo, "embed", boom)
    raw = _export("@nature")
    note = S.export_font_note()
    assert Fo.embedded_names(Presentation(io.BytesIO(raw))) == set()
    assert "Libertinus Math, Source Sans 3 and Source Serif 4" in note or "Libertinus Math and Source Serif 4" in note
    assert "they are not embedded in the file" in note and "—" not in note and "–" not in note
    # a font whose licence forbids embedding is left out and named
    monkeypatch.undo()
    monkeypatch.setattr(Fo, "embeddable", lambda data: False)
    _export("@lab")
    assert "Source Sans 3" in S.export_font_note()


def test_the_export_api_returns_the_font_note(data_dir, monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    app = FastAPI()
    app.include_router(S.router)
    c = TestClient(app)
    r = c.post("/api/slides/export", json={"outline": DECK, "template": "@lab"})
    assert r.status_code == 200 and r.json()["font_note"] == ""
    r = c.post("/api/slides/export", json={"outline": {**DECK, "type": {"all": {"font": "Verdana"}}}, "template": "@lab"})
    assert "Verdana" in r.json()["font_note"]
