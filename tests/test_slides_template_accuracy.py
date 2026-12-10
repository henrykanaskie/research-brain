"""The preview of a deck made from your PowerPoint template is what PowerPoint shows of the .pptx: the primitives the
page draws (app/slides_ooxml.py, read back from the file) are checked against the file itself for templates that
are each hard in their own way (tests/slide_template_fixtures.py): every placeholder's box against python-pptx's own
reading of the slide, layout and master, the fonts, sizes and colours of titles and text, the master's and layout's
decorations, the template's own bullets, indents and spacing, text shrunk by autofit, the slide's proportions.

The rules below were measured against PowerPoint for Mac's own PDF of the same decks (templates that ship with
PowerPoint, and real ones): tints and shades mixed in linear light, a path gradient as a circle through the shape's
farthest corner, autofit sizes rounded to whole points while the space between paragraphs stays, symbol-font
bullets as the characters they show, the fonts Microsoft Office keeps for itself loaded by the page.
"""
from __future__ import annotations

import base64
import io
import sys

import pytest

pytest.importorskip("pptx")
from pptx import Presentation  # noqa: E402

from test_agents import data_dir  # noqa: E402,F401  (fixture)
import slide_template_fixtures as FX  # noqa: E402

TOL = 0.002  # a box may be off by 0.2% of the slide (rounding of EMU to fractions)


def _figure_png(w: int = 400, h: int = 240) -> str:
    from PIL import Image
    buf = io.BytesIO()
    Image.new("RGB", (w, h), "#4a6487").save(buf, "PNG")
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()


_made: dict = {}


def _make(name: str, long: bool = False):
    """(S, template, the exported .pptx, the preview) of the fixtures' deck on one template."""
    from research_brain import slides as S
    t = S.add_template(f"{name}.pptx", FX.build(name))
    deck = {**FX.DECK, "slides": FX.DECK["slides"] + ([FX.LONG_SLIDE] if long else [])}
    o, _w = S.normalize(deck)
    out, _n = S.export(o, t["id"], {"1": _figure_png()})
    pv = S.preview(o, t["id"], 1, [400 / 240])
    assert pv["theme"].get("rendered"), "the preview was not read back from the file"
    return S, t, out, pv


def _text(prim) -> str:
    return FX.norm("".join(r["text"] for q in prim.get("paras", []) for r in q.get("runs", [])))


@pytest.mark.parametrize("name", FX.NAMES)
def test_every_box_of_the_preview_is_where_the_file_puts_it(data_dir, name):
    """Each shape of each slide (title, text areas, figure): the preview's box is the .pptx's, read through the
    layout and the master where the slide doesn't say, for every kind of slide the template has a layout for."""
    _S, _t, out, pv = _make(name)
    boxes = FX.emu_boxes(out)
    assert len(boxes) == len(pv["prims"]) == len(FX.DECK["slides"])
    checked = 0
    for n, (shapes, prims) in enumerate(zip(boxes, pv["prims"])):
        for shp in shapes:
            if shp["name"].startswith("Figure "):
                cand = [p for p in prims if p.get("role") == "figure"]
            elif shp["role"] and FX.norm(shp["text"]):
                cand = [p for p in prims if p["type"] == "text" and p.get("role") == shp["role"]
                        and _text(p).endswith(FX.norm(shp["text"])[-12:])]
            else:
                continue
            assert cand, f"{name} slide {n + 1}: nothing drawn for {shp['role'] or shp['name']} {shp['text'][:30]!r}"
            p = min(cand, key=lambda c: abs(c["x"] - shp["x"]) + abs(c["y"] - shp["y"]))
            for k in ("x", "y", "w", "h"):
                assert abs(p[k] - shp[k]) <= TOL, f"{name} slide {n + 1} {shp['role'] or shp['name']}: {k} {p[k]:.4f} is not the file's {shp[k]:.4f}"
            checked += 1
    assert checked >= 12, checked  # titles, text areas and the figure, over the seven kinds


@pytest.mark.parametrize("name", FX.NAMES)
def test_titles_and_text_are_in_the_templates_fonts_sizes_and_colours(data_dir, name):
    _S, _t, out, pv = _make(name)
    spec = FX.SPECS[name]
    prs = Presentation(io.BytesIO(out))
    k = 960 / (prs.slide_width / 12700)  # the preview's points are on a 960 pt wide slide
    assert abs(pv["theme"]["aspect"] - prs.slide_width / prs.slide_height) < 1e-6
    prims = pv["prims"][1]  # the bullets slide
    title = next(p for p in prims if p["type"] == "text" and p.get("role") == "title")
    body = next(p for p in prims if p["type"] == "text" and p.get("role") in ("obj", "body"))
    tr, br = title["paras"][0]["runs"][0], body["paras"][0]["runs"][0]
    assert tr["font"] == spec["heading"] and br["font"] == spec["body"]
    assert tr["css"].lstrip("'\"").startswith(spec["heading"]) and br["css"].lstrip("'\"").startswith(spec["body"])
    assert abs(tr["size"] - spec["title_size"] * k) < 0.06, (tr["size"], spec["title_size"] * k)
    if name != "shrink":  # its text area shrinks its text (checked below)
        assert abs(br["size"] - spec["body_size"] * k) < 0.06, (br["size"], spec["body_size"] * k)
    assert tr["color"].upper() == "#" + spec["ink"] and br["color"].upper() == "#" + spec["ink"]
    bg = prims[0]
    assert bg["role"] == "bg"
    if spec.get("paper"):
        assert bg["fill"].upper() == "#" + spec["paper"]


def test_the_masters_picture_background_logo_and_bar_are_on_every_slide(data_dir):
    from research_brain import slides_ooxml as X
    _S, _t, _out, pv = _make("photo")
    for prims in pv["prims"]:
        bg = prims[0]
        assert bg["role"] == "bg" and bg.get("img", "").startswith("/api/slides/asset/")
        assert X.asset(bg["img"].rsplit("/", 1)[-1]) is not None  # the picture is there to be served
        art = [p for p in prims if p.get("role") == "art"]
        assert any(p["type"] == "rect" and (p.get("fill") or "").upper() == "#C8102E" and p["w"] > 0.99 and p["y"] < 0.01 for p in art)
        logo = [p for p in art if p["type"] == "pic" and p.get("src")]
        assert len(logo) == 1 and abs(logo[0]["x"] - 0.86) < 0.005 and abs(logo[0]["w"] - 0.1) < 0.005


def test_footer_date_and_slide_number_are_filled_in(data_dir):
    _S, _t, _out, pv = _make("hf")
    for n, prims in enumerate(pv["prims"], 1):
        by_role = {p.get("role"): _text(p) for p in prims if p["type"] == "text"}
        assert by_role.get("sldNum") == str(n)
        assert by_role.get("ftr") == FX.norm("Acme Lab, internal")
        assert by_role.get("dt") == FX.norm("March 2026")


def test_the_templates_own_bullets_indents_spacing_and_anchoring(data_dir):
    _S, _t, _out, pv = _make("bullets")
    prims = pv["prims"][1]
    title = next(p for p in prims if p.get("role") == "title")
    body = next(p for p in prims if p.get("role") in ("obj", "body"))
    assert title["paras"][0]["align"] == "r" and title["valign"] == "b"
    assert body["valign"] == "m"
    top, sub = body["paras"][0], body["paras"][1]
    # a Wingdings square (written as the section sign) in the accent colour at 80% of the text
    assert top["bullet"] == "▪" and top["bcolor"].upper() == "#7A1FA2" and abs(top["bsize"] - 0.8 * top["size"]) < 0.05
    assert "bcss" not in top  # a symbol font's picture is drawn as the Unicode character, in the text's font
    assert sub["bullet"] == "\u2013"
    # indents: 685800 and -457200 EMU are 54 pt and -36 pt (16:9: 1 pt on the slide is 1 pt in the preview)
    assert abs(top["ml"] - 54) < 0.05 and abs(top["ind"] + 36) < 0.05
    assert abs(sub["ml"] - 99) < 0.05 and abs(sub["ind"] + 27) < 0.05
    # 130% line spacing (of PowerPoint's single spacing, 1.2), 18 pt before each paragraph but the first
    assert abs(top["line"] - 1.3 * 1.2) < 0.005
    assert "before" not in top and abs(sub["before"] - 18) < 0.05


def test_a_gradient_from_a_corner_and_the_slide_proportions(data_dir):
    _S, _t, _out, pv = _make("dark43")
    assert abs(pv["theme"]["aspect"] - 4 / 3) < 1e-6
    g = pv["prims"][0][0]["grad"]  # the title slide's background
    assert g["radial"] and g["at"] == [1.0, 1.0]
    assert g["stops"][0].upper().startswith("#E0A100") and g["stops"][-1].upper().startswith("#0B1F33")
    _S, _t, _out, pv = _make("odd")
    assert abs(pv["theme"]["aspect"] - 1.6) < 1e-6
    title = next(p for p in pv["prims"][1] if p.get("role") == "title")
    assert abs(title["y"] - 0.78) < 0.005  # the title at the bottom, where this template puts it


def test_text_shrunk_by_autofit_is_set_as_powerpoint_sets_it(data_dir):
    """A text area that shrinks its text: sizes are whole points (PowerPoint rounds a shrunk size), the lines are as
    far apart as the unrounded size says, and the space before a paragraph is not shrunk. The title's drop shadow
    comes with it."""
    from research_brain import slides_ooxml as X
    S, t, out, pv = _make("shrink", long=True)
    prs = Presentation(io.BytesIO(out))
    body_ph = next(ph for ph in prs.slides[-1].placeholders if ph.placeholder_format.idx == 1)
    na = body_ph._element.find(f".//{X.A}bodyPr/{X.A}normAutofit")
    scale = int(na.get("fontScale")) / 100000
    red = int(na.get("lnSpcReduction") or 0) / 100000
    assert scale < 1
    body = next(p for p in pv["prims"][-1] if p.get("role") in ("obj", "body"))
    first, second = body["paras"][0], body["paras"][1]
    want = int(28 * scale + 0.5)
    assert first["runs"][0]["size"] == want, (first["runs"][0]["size"], 28 * scale)
    assert abs(first["line"] - (1.0 - red) * 1.2 * (28 * scale) / want) < 0.002
    # the master's space before a paragraph (20% of the text's size) follows the size; a space in points would stay
    assert second["before"] > 0
    title = next(p for p in pv["prims"][-1] if p.get("role") == "title")
    sh = title["shadow"]
    assert abs(sh["dx"] - 3 * 0.7071) < 0.02 and abs(sh["dy"] - 3 * 0.7071) < 0.02 and sh["blur"] == 4.0
    assert sh["color"].upper() == "#00000066"  # black at 40%


def test_a_space_in_points_is_not_shrunk_with_the_text():
    from lxml import etree
    from research_brain import slides_ooxml as X
    xml = (f'<p:txBody xmlns:p="{X.P[1:-1]}" xmlns:a="{X.A[1:-1]}"><a:bodyPr><a:normAutofit fontScale="77500" lnSpcReduction="20000"/></a:bodyPr>'
           '<a:p><a:r><a:rPr sz="2000"/><a:t>One</a:t></a:r></a:p>'
           '<a:p><a:pPr><a:spcBef><a:spcPts val="1000"/></a:spcBef></a:pPr><a:r><a:rPr sz="2000"/><a:t>Two</a:t></a:r></a:p></p:txBody>')
    tx = etree.fromstring(xml)
    prs = Presentation()
    deck = X.Deck(prs)
    cx = X.Ctx(deck, prs.slide_master, X._clrmap(prs.slide_master.element.find(f"{X.P}clrMap")) or {})
    chain = X.TextChain(deck, cx, [], [tx.find(f"{X.A}bodyPr")])
    pr = X.text_prim(tx, chain, (0, 0, 9144000, 6858000), prs.slide_master.part)
    k = deck.k
    one, two = pr["paras"]
    assert abs(one["runs"][0]["size"] - 16 * k) < 0.01          # 20 pt at 77.5% is 15.5: PowerPoint sets 16
    assert abs(two["before"] - 10 * k) < 0.01                   # 10 pt before stays 10 pt
    assert abs(one["line"] - 0.8 * 1.2 * 15.5 / 16) < 0.002     # 100% less 20%, of the unrounded size


def test_tints_and_shades_are_mixed_in_linear_light():
    from lxml import etree
    from research_brain import slides_ooxml as X
    def mod(base, tag, val):
        el = etree.fromstring(f'<a:c xmlns:a="{X.A[1:-1]}"><a:{tag} val="{val}"/></a:c>')
        return X._mods(base, el)[0]
    assert mod("FFFFFF", "shade", 50000) == "BCBCBC"   # PowerPoint: half a shade of white
    assert mod("000000", "tint", 50000) == "BCBCBC"    # and half a tint of black
    assert mod("1E5155", "tint", 100000) == "1E5155" and mod("1E5155", "shade", 100000) == "1E5155"
    assert mod("C8102E", "lumMod", 50000) != "C8102E"


def test_symbol_font_bullets_are_the_characters_powerpoint_draws():
    from research_brain import slides_ooxml as X
    assert X._bullet_char("§", "Wingdings") == "▪"
    assert X._bullet_char("", "Wingdings") == "▪"        # as PowerPoint writes it (the font's private codes)
    assert X._bullet_char("}", "Wingdings 3") == "▶" and X._bullet_char("", "Wingdings 3") == "▶"
    assert X._bullet_char("z", "Wingdings 3") == "◤"
    assert X._bullet_char("·", "Symbol") == "•"
    assert X._bullet_char("•", "Arial") == "•" and X._bullet_char("\u2013", None) == "\u2013"
    assert X._bullet_char("Q", "Wingdings") == "•" and X._bullet_char("þ", "Webdings") in ("▪", "☑")


def test_a_path_gradient_starts_at_its_focus():
    from lxml import etree
    from research_brain import slides_ooxml as X
    def grad(rect, tile=""):
        el = etree.fromstring(f'<a:path xmlns:a="{X.A[1:-1]}" path="circle"><a:fillToRect {rect}/></a:path>')
        return X._path_gradient(el, None)
    assert grad('l="50000" t="50000" r="50000" b="50000"') == {"at": [0.5, 0.5]}
    assert grad('r="100000" b="100000"') == {"at": [0.0, 0.0]}   # from the top left corner
    assert grad('l="100000" t="100000"') == {"at": [1.0, 1.0]}   # from the bottom right


def test_a_recoloured_and_a_tiled_picture():
    from PIL import Image
    from research_brain import slides_ooxml as X
    buf = io.BytesIO()
    im = Image.new("RGB", (96, 48), (0, 0, 0))
    im.paste((255, 255, 255), (48, 0, 96, 48))
    im.save(buf, "PNG", dpi=(96, 96))
    url = X._lum(buf.getvalue(), 0.7, -0.7)   # much lighter and flatter (a texture washed out, as a template's)
    mime, data = X.asset(url.rsplit("/", 1)[-1])
    out = Image.open(io.BytesIO(data)).convert("RGB")
    dark, light = out.getpixel((10, 10))[0], out.getpixel((80, 10))[0]
    assert 195 <= dark <= 215 and 220 <= light <= 235 and dark < light, (dark, light)
    from lxml import etree
    tile = etree.fromstring(f'<a:tile xmlns:a="{X.A[1:-1]}" sx="50000" sy="100000" algn="ctr"/>')
    t = X._tile(buf.getvalue(), tile, 1.0)   # 96 px at 96 dpi is 72 pt; half as wide
    assert t == {"tsize": [36.0, 36.0], "talign": "ctr"}


def test_the_short_date_is_as_this_computers_powerpoint_writes_it(monkeypatch):
    import datetime as dt
    from research_brain import slides_ooxml as X
    day = dt.date(2026, 12, 5)
    monkeypatch.setattr(sys, "platform", "darwin")
    assert X.date_text("datetime1", day) == "12/5/26"
    monkeypatch.setattr(sys, "platform", "win32")
    assert X.date_text("datetime1", day) == "12/5/2026"
    assert X.date_text("datetime4", day) == "December 5, 2026"


@pytest.fixture()
def office_fonts(tmp_path, monkeypatch):
    """A folder of fonts as Microsoft Office keeps for itself: a font the system doesn't list, under another name."""
    from research_brain import slides_fonts as F
    d = tmp_path / "DFonts"
    d.mkdir()
    for src, dst in (("SourceSerif4-Regular.ttf", "Ofc-Regular.ttf"), ("SourceSerif4-Bold.ttf", "Ofc-Bold.ttf"),
                     ("SourceSerif4-It.ttf", "Ofc-Italic.ttf")):
        (d / dst).write_bytes(FX.renamed_font((F.bundled_dir() / src).read_bytes(), "Source Serif 4", "Offyce Serif 9"))
    monkeypatch.setenv("RB_OFFICE_FONTS", str(d))
    saved = (F._installed, dict(F._files), dict(F._web_faces), dict(F._fonts), dict(F._measurers))
    F._installed = None
    F._files.clear(), F._web_faces.clear(), F._fonts.clear(), F._measurers.clear()
    yield d
    F._installed = saved[0]
    for cur, old in zip((F._files, F._web_faces, F._fonts, F._measurers), saved[1:]):
        cur.clear()
        cur.update(old)


def test_fonts_only_office_has_are_loaded_by_the_page(data_dir, office_fonts):
    """Calibri, Aptos, Century Gothic ... live inside Microsoft Office on a Mac: PowerPoint sets text in them, a
    browser can't find them by name. The preview is given the font files themselves, so it is set in the same font."""
    from research_brain import slides as S, slides_fonts as F, slides_ooxml as X
    faces = F.web_faces("Offyce Serif 9")
    assert sorted((f["weight"], f["style"]) for f in faces) == [(400, "italic"), (400, "normal"), (700, "normal")]
    assert F.web_faces("Source Serif 4") == [] and F.web_faces("No Such Font") == []  # the app's own; not here
    assert F.has("Offyce Serif 9") and F.measurer("Offyce Serif 9")("Text", 20) > 0
    info = S.font_info("", {"Offyce Serif 9", "Arial"})
    mine = [f for f in info["faces"] if f["family"] == "Offyce Serif 9"]
    assert len(mine) == 3 and "Offyce" not in info["font_note"]
    for f in mine:
        mime, data = X.asset(f["url"].rsplit("/", 1)[-1])
        assert mime.startswith("font/") and data[:4] in (b"\x00\x01\x00\x00", b"OTTO")
    # a deck on a template in that font: the preview names the faces to load
    from test_slide_template_fidelity import build_template, TEMPLATES
    t = S.add_template("Corp.pptx", build_template(**{**TEMPLATES["wide-hf"], "heading": "Offyce Serif 9", "body": "Offyce Serif 9"}))
    pv = S.preview(S.normalize(FX.DECK)[0], t["id"])
    assert {f["family"] for f in pv["theme"]["faces"]} >= {"Offyce Serif 9"}
    assert "Offyce" not in pv["theme"]["font_note"]


def test_fonts_that_are_nowhere_are_said_so_and_shown_in_a_plain_font(data_dir):
    _S, t, _out, pv = _make("nofont")
    note = pv["theme"]["font_note"]
    assert "Zzyzx Grotesk Display" in note and "Qwfp Text" in note and "aren't on this computer" in note
    rep = {r["font"]: r for r in pv["theme"]["font_report"]}
    assert not rep["Zzyzx Grotesk Display"]["installed"] and not rep["Qwfp Text"]["installed"]
    run = next(p for p in pv["prims"][1] if p.get("role") == "title")["paras"][0]["runs"][0]
    assert run["css"].startswith("'Zzyzx Grotesk Display'") and run["css"].rstrip().endswith("sans-serif")
    assert not [f for f in pv["theme"]["faces"] if f["family"] in ("Zzyzx Grotesk Display", "Qwfp Text")]


def test_a_template_deck_with_a_corner_gradient_and_shadows_makes_a_pdf(data_dir):
    pytest.importorskip("reportlab")
    from research_brain import slides_pdf as P
    for name in ("dark43", "shrink"):
        _S, _t, _out, pv = _make(name)
        raw, _notes = P.deck_pdf(pv, {})
        assert raw[:5] == b"%PDF-" and len(raw) > 2000


def test_a_table_on_a_template_with_its_title_at_the_bottom_still_has_room(data_dir):
    """What the app draws itself (a table) goes under the title: a template whose title sits at the bottom of the
    slide left no room there, the deck could not be made and the preview fell back to a rough drawing. Now the title
    of such a slide goes to the top, and the preview is read back from the file."""
    from research_brain import slides as S
    t = S.add_template("odd.pptx", FX.build("odd"))
    deck = {"title": "T", "as_is": True, "slides": [
        {"layout": "table", "title": "Voltage and current", "columns": ["Case", "V", "I"],
         "rows": [["A", "300", "4.5"], ["B", "400", "5.1"]]},
        {"layout": "bullets", "title": "Why it matters", "bullets": ["One", "Two"]}]}
    o, _w = S.normalize(deck)
    out, _n = S.export(o, t["id"])
    pv = S.preview(o, t["id"])
    assert pv["theme"].get("rendered") and "approx" not in pv["theme"]
    boxes = FX.emu_boxes(out)
    title = next(b for b in boxes[0] if b["role"] == "title")
    assert title["y"] < 0.1 and title["y"] + title["h"] < 0.3          # the table's slide: the title at the top
    assert next(b for b in boxes[1] if b["role"] == "title")["y"] > 0.7  # a plain slide: where the template has it
    drawn = next(p for p in pv["prims"][0] if p.get("role") == "title")
    assert abs(drawn["y"] - title["y"]) < TOL
