"""Citing: CSL records, citation keys, formatting (citeproc-py + vendored CSL styles), BibTeX/BibLaTeX/RIS/
CSL-JSON exports, auto-updating .bib files and user style files. No network.

Run:  python3 -m pytest -q tests/test_cite.py
"""
from __future__ import annotations

import json
import os
import re
import sqlite3
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from research_brain import bibexport, cite  # noqa: E402
from rb_app import load_server  # noqa: E402

# ---------------------------------------------------------------------------------------------- items
JOURNAL = {  # many authors, accents, a particle, a suffix, an acronym and a proper noun in the title
    "id": "j", "type": "article-journal",
    "title": "Electron cross-field transport in E×B Hall thruster discharges: DNA of the breathing mode",
    "author": [{"family": "Bœuf", "given": "Jean-Pierre"}, {"family": "Garrigues", "given": "Laurent"},
               {"family": "Beethoven", "given": "Ludwig", "non-dropping-particle": "van"},
               {"family": "Müller", "given": "Jörg"}, {"family": "King", "given": "Martin", "suffix": "Jr."},
               {"family": "Smith", "given": "Ann B."}, {"family": "Lee", "given": "Dae-Hyun"},
               {"family": "Øster", "given": "Åsa"}],
    "container-title": "Physics of Plasmas", "container-title-short": "Phys. Plasmas",
    "volume": "25", "issue": "6", "page": "061204", "issued": {"date-parts": [[2018, 6, 3]]},
    "DOI": "10.1063/1.5017033", "publisher": "AIP Publishing",
}
PREPRINT = {
    "id": "p", "type": "article", "title": "Neural operators for plasma turbulence",
    "author": [{"family": "Doe", "given": "Jane"}, {"family": "Roe", "given": "Richard"}],
    "issued": {"date-parts": [[2024, 1, 5]]}, "number": "2401.01234", "archive": "arXiv",
    "URL": "https://arxiv.org/abs/2401.01234",
}
CONFERENCE = {
    "id": "c", "type": "paper-conference", "title": "Ion thruster grid erosion modelling with machine learning",
    "author": [{"family": "Wirz", "given": "Richard E."}, {"family": "Kanaskie", "given": "Henry"}],
    "container-title": "AIAA Propulsion and Energy 2021 Forum", "publisher": "American Institute of Aeronautics and Astronautics",
    "publisher-place": "Virtual Event", "page": "3400", "issued": {"date-parts": [[2021, 8, 9]]},
    "DOI": "10.2514/6.2021-3400",
}
CHAPTER = {
    "id": "b", "type": "chapter", "title": "Langmuir probes",
    "author": [{"family": "Hutchinson", "given": "Ian H."}], "editor": [{"family": "Chen", "given": "Francis F."}],
    "container-title": "Principles of Plasma Diagnostics", "publisher": "Cambridge University Press",
    "publisher-place": "Cambridge", "page": "55-104", "issued": {"date-parts": [[2002]]}, "edition": "2",
}
ITEMS = [JOURNAL, PREPRINT, CONFERENCE, CHAPTER]
ENTS = [("boeuf2018electron", JOURNAL), ("doe2024neural", PREPRINT), ("wirz2021ion", CONFERENCE), ("hutchinson2002langmuir", CHAPTER)]
# a user style: APS under another title
STYLE_OK = (cite.STYLES_DIR / "american-physics-society.csl").read_text(encoding="utf-8").replace(
    "<title>American Physical Society</title>", "<title>My lab style</title>")


def note(nid, **kw):
    base = {"id": nid, "type": "paper", "title": "", "authors": [], "year": None, "venue": "", "doi": "",
            "arxiv": "", "url": "", "abstract": "", "created": "", "_extra": {}}
    base.update(kw)
    return base


# ---------------------------------------------------------------------------------------------- csl_for
def test_csl_for_builds_csl_from_note_fields_or_csl_property():
    """csl_for turns a note's legacy fields into a CSL item (names with particles, suffixes and literals, type
    guessed from venue or arXiv id), and prefers a stored csl property (top level or in old extras), normalised."""
    n = note("hall-2018", title="Kinetic simulations of Hall thrusters", authors=["Jean-Pierre Boeuf", "Garrigues, Laurent",
             "Ludwig van Beethoven", "ATLAS Collaboration", "Martin Luther King Jr."], year=2018,
             venue="Physics of Plasmas", doi="10.1063/1.5017033")
    it = cite.csl_for(n)
    assert it["id"] == "hall-2018" and it["type"] == "article-journal"
    assert it["author"][0] == {"family": "Boeuf", "given": "Jean-Pierre"}
    assert it["author"][1] == {"family": "Garrigues", "given": "Laurent"}
    assert it["author"][2] == {"family": "Beethoven", "given": "Ludwig", "non-dropping-particle": "van"}
    assert it["author"][3] == {"literal": "ATLAS Collaboration"}
    assert it["author"][4] == {"family": "King", "given": "Martin Luther", "suffix": "Jr."}
    assert it["issued"] == {"date-parts": [[2018]]}
    assert it["container-title"] == "Physics of Plasmas" and it["DOI"] == "10.1063/1.5017033"

    ax = cite.csl_for(note("nn", title="Neural operators", authors=["Jane Doe"], year=2024, arxiv="2401.01234"))
    assert ax["type"] == "article" and ax["number"] == "2401.01234" and ax["archive"] == "arXiv"
    assert ax["URL"] == "https://arxiv.org/abs/2401.01234" and cite.arxiv_id(ax) == "2401.01234"
    assert cite.csl_for(note("c", title="X", venue="Proceedings of the IEEE Conference on Plasma Science"))["type"] == "paper-conference"
    assert cite.csl_for(note("t", title="X", venue="PhD thesis, Oregon State University"))["type"] == "thesis"
    assert cite.csl_for(note("w", type="note", title="My idea"))["type"] in ("article", "webpage")

    # a csl property wins over the legacy fields
    raw = {"type": "journal-article", "title": "From a resolver", "author": ["Jane Doe", {"family": "Roe", "given": "R."}],
           "issued": "2020-05-02", "volume": 7, "page": "1-9", "junk": None}
    n = note("x", title="Legacy title", authors=["Somebody Else"], year=1999, csl=raw)
    it = cite.csl_for(n)
    assert it["type"] == "article-journal" and it["title"] == "From a resolver" and it["id"] == "x"
    assert it["author"] == [{"family": "Doe", "given": "Jane"}, {"family": "Roe", "given": "R."}]
    assert it["issued"] == {"date-parts": [[2020, 5, 2]]} and it["volume"] == "7" and "junk" not in it
    # an older vault keeps it in the extra properties
    n2 = note("y", title="T", _extra={"csl": {"type": "book", "title": "Book"}})
    assert cite.csl_for(n2)["type"] == "book"


# ---------------------------------------------------------------------------------------------- keys
def test_citekeys_generation_and_disambiguation():
    """Keys are author+year+title word, suffixed a, b by age, deterministic, skip fragments, and a stored
    key wins (cleaned of spaces and braces)."""
    notes = [note("a", title="The kinetic theory of gases", authors=["Jean-Pierre Bœuf"], year=2018, created="2020-01-01"),
             note("b", title="Kinetic theory, again", authors=["J.-P. Boeuf"], year=2018, created="2021-01-01"),
             note("c", title="A kinetic model", authors=["Boeuf, J."], year=2018, created="2019-01-01"),
             note("d", title="On the 2D Ψ-function", authors=["Ludwig van Beethoven"], year=None, created="2019"),
             note("e", title="", authors=[], year=None, created="2019"),
             note("f", type="fragment", title="frag", created="2019")]
    keys = cite.assign_keys(notes)
    assert "f" not in keys  # fragments are cited through their paper
    # oldest first: c keeps the plain key, then a, then b
    assert keys["c"] == ("boeuf2018kinetic", False)
    assert keys["a"] == ("boeuf2018kinetica", False)
    assert keys["b"] == ("boeuf2018kineticb", False)
    assert keys["d"][0] == "vanbeethoven2d"
    assert keys["e"][0] == "ref"
    # deterministic: the same library gives the same keys in any order
    assert cite.assign_keys(list(reversed(notes))) == keys
    # a persisted key wins, even over an older note's generated key
    notes[1]["_extra"]["citekey"] = "boeuf2018kinetic"
    keys2 = cite.assign_keys(notes)
    assert keys2["b"] == ("boeuf2018kinetic", True)
    assert keys2["c"][0] == "boeuf2018kinetica"
    # a stored key with spaces is cleaned, never used raw
    notes[4]["_extra"]["citekey"] = "my key{}"
    assert cite.assign_keys(notes)["e"][0] == "mykey"


@pytest.fixture()
def server(tmp_path, monkeypatch):
    # RB_AUTO_EXPORT=0: tests drive the exporter directly
    srv = load_server(monkeypatch, tmp_path, RB_DATA_DIR=tmp_path / "data", RB_AUTO_EXPORT="0")
    from fastapi.testclient import TestClient
    return TestClient(srv.app), srv


def add(srv, **kw):
    kw.setdefault("type", "paper")
    return srv.store.create(kw)


def test_keys_are_persisted_on_first_export_and_never_change(server):
    """The first export stores each key in the note (not counted as an edit); later papers or title changes
    never move it; a key set by hand must be unique and have no spaces."""
    client, srv = server
    a = add(srv, title="Kinetic simulations of Hall thrusters", authors=["Jean-Pierre Boeuf"], year=2018)
    before = srv.store.get(a["id"])["updated"]
    r = client.post("/api/cite/keys", json={"ids": [a["id"]]}).json()
    assert r["latex"] == "\\cite{boeuf2018kinetic}" and r["keys"] == {a["id"]: "boeuf2018kinetic"}
    n = srv.store.get(a["id"])
    assert cite.stored_key(n) == "boeuf2018kinetic"
    assert n["updated"] == before  # bookkeeping doesn't count as an edit
    assert "citekey: boeuf2018kinetic" in srv.store.note_path(a["id"]).read_text(encoding="utf-8")
    # an older paper with the same base key arrives later: the exported key doesn't move
    b = add(srv, title="Kinetic theory", authors=["J. Boeuf"], year=2018)
    srv.store.set_fields(b["id"], created="2000-01-01T00:00:00")
    bib = client.get(f"/api/export/bibtex?ids={a['id']},{b['id']}").text
    assert "@misc{boeuf2018kinetic," in bib and "@misc{boeuf2018kinetica," in bib
    assert cite.stored_key(srv.store.get(b["id"])) == "boeuf2018kinetica"
    # the title changes: the key stays
    srv.store.update(a["id"], {"title": "Totally different"})
    assert client.post("/api/cite/keys", json={"ids": [a["id"]]}).json()["latex"] == "\\cite{boeuf2018kinetic}"
    # set by hand; a key another paper owns is refused
    assert client.put(f"/api/cite/keys/{a['id']}", json={"citekey": "boeuf:hall"}).json()["citekey"] == "boeuf:hall"
    assert client.put(f"/api/cite/keys/{b['id']}", json={"citekey": "boeuf:hall"}).status_code == 409
    assert client.put(f"/api/cite/keys/{b['id']}", json={"citekey": "has space"}).status_code == 400


def test_zotero_citation_keys_are_kept(tmp_path, monkeypatch):
    """Better BibTeX keys (pinned in Extra or in its own database) are kept on import, and a re-import never
    replaces a key."""
    from test_zotero import _zedit, build_zotero, run_import
    zdir = build_zotero(tmp_path / "Zotero")
    # a pinned Better BibTeX key in Extra, and BBT's own database for another item
    _zedit(zdir, "INSERT INTO itemDataValues (value) VALUES (?)", "Citation Key: raissi2019physics\nfoo: bar")
    vid = sqlite3.connect(zdir / "zotero.sqlite").execute("SELECT max(valueID) FROM itemDataValues").fetchone()[0]
    iid = sqlite3.connect(zdir / "zotero.sqlite").execute("SELECT itemID FROM items WHERE key='PINN2019'").fetchone()[0]
    _zedit(zdir, "INSERT OR REPLACE INTO itemData (itemID, fieldID, valueID) VALUES (?, 16, ?)", iid, vid)
    with sqlite3.connect(zdir / "better-bibtex.sqlite") as db:
        db.execute("CREATE TABLE citationkey (itemID INT, itemKey TEXT, libraryID INT, citationKey TEXT, pinned INT)")
        db.execute("INSERT INTO citationkey VALUES (1, 'HALL2016', 1, 'physicist2016hall', 0)")
    srv = load_server(monkeypatch, tmp_path, RB_ZOTERO_DIR=zdir, RB_AUTO_EXPORT="0")
    for name in ("lookup", "s2_paper", "discover"):
        monkeypatch.setattr(srv.scholar, name, lambda *a, **k: (_ for _ in ()).throw(AssertionError("no network")))
    from fastapi.testclient import TestClient
    client = TestClient(srv.app)
    job = run_import(client)
    assert job["state"] == "done", job
    by_z = {n["zotero_key"]: n for n in srv.store.all() if n["type"] == "paper"}
    assert cite.stored_key(by_z["PINN2019"]) == "raissi2019physics"
    assert cite.stored_key(by_z["HALL2016"]) == "physicist2016hall"
    keys = client.post("/api/cite/keys", json={"ids": [by_z["PINN2019"]["id"], by_z["HALL2016"]["id"]]}).json()
    assert keys["latex"] == "\\cite{raissi2019physics,physicist2016hall}"
    # a re-import never replaces a key (the user may have changed it)
    client.put(f"/api/cite/keys/{by_z['PINN2019']['id']}", json={"citekey": "mine2019"})
    run_import(client)
    assert cite.stored_key(srv.store.get(by_z["PINN2019"]["id"])) == "mine2019"


# ---------------------------------------------------------------------------------------------- formatting
def fmt(style, mode="bibliography", items=ITEMS):
    return cite.format_items([dict(i) for i in items], style, mode)


def entry(style, iid):
    out = fmt(style)
    return next(e for e in out["entries"] if e["id"] == iid)


def test_shipped_styles_format_every_kind_of_item():
    """The CSL styles ship with their licence and locale; APS, AIP, IEEE and APA format a journal article,
    a preprint, a conference paper and a chapter as each style expects, every shipped style formats all four,
    and HTML output keeps only safe formatting tags."""
    ids = {s["id"]: s for s in cite.list_styles()}
    for sid in ("american-physics-society", "american-institute-of-physics", "ieee",
                "american-institute-of-aeronautics-and-astronautics", "nature", "apa", "chicago-author-date"):
        assert sid in ids and not ids[sid]["error"], sid
        assert "creativecommons.org/licenses/by-sa/3.0" in (cite.STYLES_DIR / f"{sid}.csl").read_text(encoding="utf-8")
    assert (cite.LOCALES_DIR / "locales-en-US.xml").exists()
    assert "CC BY-SA 3.0" in (cite.CSL_DIR / "LICENSE.md").read_text(encoding="utf-8")

    # APS
    j = entry("american-physics-society", "j")["text"]
    # APS: initials, "and" before the last author, abbreviated journal, bold volume (html), page, (year)
    assert j.startswith("[1] J.-P. Bœuf, L. Garrigues, L. van Beethoven, J. Müller, M. King Jr., A. B. Smith, D.-H. Lee, and Å. Øster,")
    assert j.endswith("Phys. Plasmas 25, 061204 (2018).")
    assert "<b>25</b>" in entry("american-physics-society", "j")["html"]
    p = entry("american-physics-society", "p")["text"]
    assert p.startswith("[2] J. Doe and R. Roe,") and p.endswith("arXiv:2401.01234.") and "ArXiv" not in p
    c = entry("american-physics-society", "c")["text"]
    assert c.startswith("[3] R. E. Wirz and H. Kanaskie,") and "in AIAA Propulsion and Energy 2021 Forum" in c
    assert c.endswith("(American Institute of Aeronautics and Astronautics, Virtual Event, 2021), p. 3400.")
    b = entry("american-physics-society", "b")["text"]
    assert "I. H. Hutchinson" in b and "edited by F. F. Chen" in b and "(Cambridge University Press, Cambridge, 2002)" in b and "pp. 55–104" in b
    assert fmt("american-physics-society", "citation")["text"].strip() in ("[1–4]", "[1-4]", "[1,2,3,4]", "[1, 2, 3, 4]")

    # AIP, IEEE, APA
    aip = entry("american-institute-of-physics", "j")["text"]
    assert aip.startswith("1 J.-P. Bœuf") and "Phys. Plasmas 25(6), 061204 (2018)" in aip
    ieee = entry("ieee", "j")["text"]
    assert ieee.startswith("[1] J.-P. Bœuf et al.,") and "vol. 25, no. 6, p. 061204" in ieee and "doi: 10.1063/1.5017033" in ieee
    assert "“Ion thruster grid erosion modelling with machine learning”" in entry("ieee", "c")["text"]
    assert "arXiv" in entry("ieee", "p")["text"]
    assert fmt("ieee", "citation")["text"] == "[1], [2], [3], [4]"
    apa = entry("apa", "j")["text"]
    assert apa.startswith("Bœuf, J.-P., Garrigues, L., van Beethoven, L.,") and "(2018)" in apa
    assert "https://doi.org/10.1063/1.5017033" in apa and "Physics of Plasmas, 25(6), 061204" in apa
    apap = entry("apa", "p")["text"]
    assert apap.startswith("Doe, J., & Roe, R. (2024). Neural operators for plasma turbulence (arXiv:2401.01234). arXiv.")
    assert "https://arxiv.org/abs/2401.01234" in apap
    assert "In F. F. Chen (" in entry("apa", "b")["text"]
    assert fmt("apa", "citation")["text"] == "(Bœuf et al., 2018; Doe & Roe, 2024; Hutchinson, 2002; Wirz & Kanaskie, 2021)"
    # every shipped style formats all four kinds without an error
    for s in cite.list_styles():
        out = fmt(s["id"])
        assert len(out["entries"]) == 4 and all(e["text"] for e in out["entries"]), s["id"]

    # HTML output is sanitised
    evil = dict(JOURNAL, id="e", title='Bad <script>alert(1)</script><img src=x onerror=alert(1)> <i>italic</i>')
    out = fmt("apa", items=[evil])
    assert "<script" not in out["html"] and "<img" not in out["html"] and "onerror" not in out["html"]
    assert "<i>italic</i>" in out["html"]
    assert re.findall(r"<(\w+)", out["html"]) and set(re.findall(r"<(\w+)", out["html"])) <= {"div", "i", "b", "sup", "sub", "span", "em", "strong"}
    assert cite.sanitize_html('<a href="javascript:x">l</a><span style="color:red" onclick="x">s</span><b>b</b>') == "l<span>s</span><b>b</b>"


def test_format_endpoint_settings_and_user_styles(server, tmp_path):
    """/api/cite/format gives citations and bibliographies in a chosen or default style, refuses unknown styles
    and modes; settings validate; an uploaded CSL style is usable, and unsafe, broken, dependent or huge style
    files are refused (a broken one dropped in by hand is listed with an error); only user styles delete."""
    client, srv = server
    a = add(srv, title="Kinetic simulations", authors=["Jean-Pierre Boeuf"], year=2018, venue="Physics of Plasmas")
    r = client.post("/api/cite/format", json={"ids": [a["id"]], "mode": "citation", "style": "apa"}).json()
    assert r["text"] == "(Boeuf, 2018)" and r["html"] == "(Boeuf, 2018)"
    r = client.post("/api/cite/format", json={"ids": [a["id"]], "format": "text"}).json()
    assert "html" not in r and r["text"].startswith("[1] J.-P. Boeuf, Kinetic simulations")
    assert client.post("/api/cite/format", json={"ids": [a["id"]], "style": "nope"}).status_code == 404
    assert client.post("/api/cite/format", json={"ids": [a["id"]], "mode": "x"}).status_code == 400
    styles = client.get("/api/cite/styles").json()
    assert styles["default"] == "american-physics-society" and styles["copy"] == "formatted"
    assert client.put("/api/cite/settings", json={"style": "apa", "copy": "citekey"}).json() == {"style": "apa", "copy": "citekey"}
    assert client.put("/api/cite/settings", json={"copy": "nope"}).status_code == 400
    assert client.post("/api/cite/format", json={"ids": [a["id"]], "mode": "citation"}).json()["text"] == "(Boeuf, 2018)"

    # user styles
    r = client.post("/api/cite/styles", json={"filename": "my lab.csl", "content": STYLE_OK})
    assert r.status_code == 201 and r.json()["id"] == "user:my-lab" and r.json()["title"] == "My lab style"
    assert (srv.VAULT / "styles" / "my-lab.csl").exists()
    a = add(srv, title="Kinetic", authors=["Jean Boeuf"], year=2018)
    assert client.post("/api/cite/format", json={"ids": [a["id"]], "style": "user:my-lab"}).json()["text"].startswith("[1] J. Boeuf")
    secret = tmp_path / "secret.txt"
    secret.write_text("TOP-SECRET")
    xxe = ('<?xml version="1.0"?><!DOCTYPE style [<!ENTITY x SYSTEM "file://' + str(secret) + '">]>'
           '<style xmlns="http://purl.org/net/xbiblio/csl" version="1.0"><info><title>&x;</title></info></style>')
    r = client.post("/api/cite/styles", json={"filename": "xxe.csl", "content": xxe})
    assert r.status_code == 400 and "DOCTYPE" in r.json()["detail"]
    lol = '<?xml version="1.0"?><!DOCTYPE lolz [<!ENTITY lol "lol"><!ENTITY lol2 "&lol;&lol;&lol;">]><style>&lol2;</style>'
    assert client.post("/api/cite/styles", json={"filename": "lol.csl", "content": lol}).status_code == 400
    assert client.post("/api/cite/styles", json={"filename": "x.csl", "content": "<not-closed"}).status_code == 400
    assert client.post("/api/cite/styles", json={"filename": "x.csl", "content": "<html><body/></html>"}).status_code == 400
    dep = ('<style xmlns="http://purl.org/net/xbiblio/csl" version="1.0"><info><title>Dep</title>'
           '<link href="http://www.zotero.org/styles/apa" rel="independent-parent"/></info></style>')
    r = client.post("/api/cite/styles", json={"filename": "dep.csl", "content": dep})
    assert r.status_code == 400 and "dependent" in r.json()["detail"]
    r = client.post("/api/cite/styles", json={"filename": "big.csl", "content": "<a>" + "x" * (1 << 20) + "</a>"})
    assert r.status_code == 400 and "larger than 1 MB" in r.text
    assert not (srv.VAULT / "styles" / "xxe.csl").exists()
    # a broken file dropped into the folder by hand is listed with an error, never crashes the list
    (srv.VAULT / "styles" / "broken.csl").write_text("<style")
    lst = {s["id"]: s for s in client.get("/api/cite/styles").json()["styles"]}
    assert lst["user:broken"]["error"] and not lst["user:my-lab"]["error"]
    assert client.post("/api/cite/format", json={"ids": [a["id"]], "style": "user:broken"}).status_code == 422
    assert client.delete("/api/cite/styles/user:my-lab").json() == {"ok": True}
    assert client.delete("/api/cite/styles/apa").status_code == 404


def _csl(macros: str) -> bytes:
    use = '<layout><text macro="top"/></layout>'
    return ('<style xmlns="http://purl.org/net/xbiblio/csl" class="in-text" version="1.0"><info><title>T</title><id>t</id>'
            f"<updated>2020-01-01T00:00:00+00:00</updated></info>{macros}<citation>{use}</citation>"
            f"<bibliography>{use}</bibliography></style>").encode()


def test_a_style_whose_macros_multiply_is_refused_and_keeps_no_other_waiting(tmp_path):
    """Forty macros that each call the one before twice are 5 KB and a trillion steps: citeproc-py never finished, and
    held the lock every other style waits for until the app was restarted."""
    import threading
    doubling = '<macro name="m0"><text variable="title"/></macro>' + "".join(
        f'<macro name="m{i}"><group><text macro="m{i - 1}"/><text macro="m{i - 1}"/></group></macro>' for i in range(1, 40))
    item = [{"id": "a", "type": "book", "title": "Sheaths"}]
    (tmp_path / "styles").mkdir()
    for name, raw, says in (("doubling", _csl(doubling + '<macro name="top"><text macro="m39"/></macro>'), "too many times"),
                            ("itself", _csl('<macro name="top"><group><text macro="top"/></group></macro>'), "uses itself")):
        (tmp_path / "styles" / f"{name}.csl").write_bytes(raw)   # as one dropped into the folder
        got = []

        def run():
            try:
                cite.format_items(item, f"user:{name}", vault=tmp_path)
            except cite.StyleError as e:
                got.append(str(e))
        t = threading.Thread(target=run, daemon=True)
        t.start()
        t.join(10)
        assert got and says in got[0], f"{name}: {'still formatting after 10 s' if t.is_alive() else got}"
        with pytest.raises(cite.StyleError, match=says):
            cite.save_user_style(tmp_path, "new.csl", raw)
        assert next(s for s in cite.list_styles(tmp_path) if s["id"] == f"user:{name}")["error"]
    # a style that is busy formatting keeps the others going
    busy = cite.get_style("ieee")[2]
    with busy:
        done = []
        t = threading.Thread(target=lambda: done.append(cite.format_items(item, "nature")), daemon=True)
        t.start()
        t.join(20)
        assert done and "Sheaths" in done[0]["text"]
    small = '<macro name="m0"><text variable="title"/></macro><macro name="top"><group><text macro="m0"/><text macro="m0"/></group></macro>'
    assert cite.save_user_style(tmp_path, "small.csl", _csl(small))["error"] == ""
    assert "Sheaths" in cite.format_items(item, "user:small", vault=tmp_path)["text"]


def test_note_and_topic_scopes(server):
    """Keys, exports and formatting take a note (the papers it links, a fragment through its paper), a topic,
    or the whole library; a missing scope or unknown topic is refused; citation search finds papers."""
    client, srv = server
    a = add(srv, title="Alpha paper", authors=["Ann Alpha"], year=2001)
    b = add(srv, title="Beta paper", authors=["Bob Beta"], year=2002)
    add(srv, title="Gamma paper", authors=["Gus Gamma"], year=2003)
    frag = srv.store.create({"type": "fragment", "parent": b["id"], "title": "a quote", "quote": "q"})
    n = srv.store.create({"type": "note", "title": "Synthesis", "body": f"See [[Alpha paper]] and [[{frag['id']}]]."})
    r = client.post("/api/cite/keys", json={"note": n["id"]}).json()
    assert r["ids"] == [a["id"], b["id"]] and r["latex"] == "\\cite{alpha2001alpha,beta2002beta}"
    bib = client.get(f"/api/export/bibtex?note={n['id']}").text
    assert bib.count("@misc{") == 2 and "gamma" not in bib.lower()
    client.post("/api/topics", json={"name": "Greek", "members": [b["id"], a["id"]]})
    out = client.post("/api/cite/format", json={"topic": "greek", "style": "apa"}).json()
    assert [e["id"] for e in out["entries"]] == [a["id"], b["id"]]
    assert client.get("/api/export/ris?topic=greek").text.count("TY  - ") == 2
    assert client.get("/api/export/bibtex?all=1").text.count("@misc{") == 3
    assert client.get("/api/export/bibtex").status_code == 400
    assert client.get("/api/export/bibtex?topic=nope").status_code == 404
    hits = client.get("/api/cite/search?q=beta").json()
    assert hits[0]["id"] == b["id"] and hits[0]["citekey"] == "beta2002beta" and hits[0]["authors"] == ["Bob Beta"]


# ---------------------------------------------------------------------------------------------- BibTeX / RIS
def test_an_export_is_not_named_after_a_region_with_something_private_in_it(server):
    """The file goes to co-authors or a shared folder, and the region's name can hold words of the private note."""
    from test_private_later import _named_on_the_map_by_private_titles
    client, srv = server
    called = lambda scope, kind="bibtex": re.search(r'filename="(.+)"', client.get(f"/api/export/{kind}?{scope}").headers["Content-Disposition"])[1]  # noqa: E731
    paper = add(srv, type="paper", title="Attention")["id"]
    idea = add(srv, type="note", title="Quokka idea", links=[paper])["id"]
    client.post("/api/topics", json={"name": "Quokka attention", "members": [paper, idea]})
    assert [called("topic=quokka-attention", k) for k in ("bibtex", "ris", "csl-json")] == ["region.bib", "region.ris", "region.json"]
    assert called(f"note={idea}") == "references.bib"
    client.post(f"/api/notes/{idea}/privacy", json={"private": False})
    assert called("topic=quokka-attention") == "quokka-attention.bib" and called(f"note={idea}") == f"{idea}.bib"
    # a region whose private note was taken out, and one the app named by private titles
    client.post(f"/api/notes/{idea}/privacy", json={"private": True})
    client.delete(f"/api/topics/quokka-attention/notes/{paper}")
    client.delete(f"/api/topics/quokka-attention/notes/{idea}")
    client.post("/api/topics", json={"name": "Only shared", "members": [paper]})
    assert called("topic=quokka-attention") == "region.bib" and called("topic=only-shared") == "only-shared.bib"
    r, ids = _named_on_the_map_by_private_titles(srv, client)
    slug = client.post("/api/topics", json={"name": r["label"], "members": ids}).json()["slug"]
    assert "quokka" in slug and called(f"topic={slug}") == "region.bib"


def test_bibtex_ris_and_csl_json_exports():
    """BibTeX and BibLaTeX get the right entry types, braced acronyms, accents (LaTeX or UTF-8), fields, arXiv
    eprints, thesis and report types, and escaped specials with balanced braces; RIS and CSL-JSON carry the
    same records."""
    ents = ENTS
    bt = bibexport.to_bibtex(ents, "bibtex")
    bl = bibexport.to_bibtex(ents, "biblatex")
    assert "@article{boeuf2018electron," in bt and "@misc{doe2024neural," in bt
    assert "@inproceedings{wirz2021ion," in bt and "@incollection{hutchinson2002langmuir," in bt
    # titles: acronyms, proper nouns (sentence case) braced; the first word isn't
    assert "title = {Electron cross-field transport in {E×B} {Hall} thruster discharges: {DNA} of the breathing mode}" in bl
    assert r"{E$\times$B}" in bt
    # bibtex: ASCII with LaTeX accents; biblatex: UTF-8
    assert r"B{\oe}uf, Jean-Pierre" in bt and r"M{\"u}ller, J{\"o}rg" in bt and r"{\O}ster, {\AA}sa" in bt
    assert "Bœuf, Jean-Pierre" in bl and "Müller, Jörg" in bl
    assert "van Beethoven, Ludwig" in bt and "King, Jr., Martin" in bt
    assert all(ord(ch) < 128 for ch in bt)
    # fields
    assert "journal = {Physics of Plasmas}" in bt and "journaltitle = {Physics of Plasmas}" in bl
    assert "shortjournal = {Phys. Plasmas}" in bl
    assert "year = {2018}" in bt and "month = jun" in bt and "date = {2018-06-03}" in bl
    assert "pages = {55--104}" in bt and "doi = {10.1063/1.5017033}" in bt
    assert "booktitle = {AIAA Propulsion and Energy 2021 Forum}" in bt and "address = {Virtual Event}" in bt
    assert "location = {Virtual Event}" in bl and "editor = {Chen, Francis F.}" in bt
    # arXiv: eprint fields in both, howpublished for plain bibtex styles
    assert "eprint = {2401.01234}" in bt and "archiveprefix = {arXiv}" in bt and "howpublished = {arXiv:2401.01234}" in bt
    assert "eprint = {2401.01234}" in bl and "eprinttype = {arxiv}" in bl
    # thesis and report types
    th = dict(CHAPTER, type="thesis", genre="M.S. thesis", publisher="Oregon State University")
    assert bibexport.to_bibtex([("k", th)]).startswith("@mastersthesis{k,") and "school = {Oregon State University}" in bibexport.to_bibtex([("k", th)])
    assert bibexport.to_bibtex([("k", dict(th, genre="PhD dissertation"))]).startswith("@phdthesis{k,")
    rep = bibexport.to_bibtex([("k", dict(CHAPTER, type="report", number="LA-UR-21-1"))])
    assert rep.startswith("@techreport{k,") and "institution = {Cambridge University Press}" in rep and "number = {LA-UR-21-1}" in rep
    # LaTeX specials are escaped, math passes through, braces always balance
    weird = dict(PREPRINT, title="50% of {ions} & #electrons_cold ~ $T_e^{3/2}$ \\ok}", URL="https://x.org/a%20b#frag")
    w = bibexport.to_bibtex([("w", weird)], "biblatex")
    assert r"50\% of \{ions\} \& \#electrons\_cold \textasciitilde{} $T_e^{3/2}$ \textbackslash{}ok\}" in w
    assert r"url = {https://x.org/a\%20b\#frag}" in w
    depth = 0
    for ch in re.sub(r"\\[{}]", "", w):
        depth += (ch == "{") - (ch == "}")
        assert depth >= 0
    assert depth == 0

    # RIS and CSL-JSON
    ris = bibexport.to_ris(ents)
    recs = [r for r in ris.split("\r\n\r\n") if r.strip()]
    assert len(recs) == 4
    j = recs[0].split("\r\n")
    assert j[0] == "TY  - JOUR" and j[-1].startswith("ER  -")
    assert "AU  - Bœuf, Jean-Pierre" in j and "AU  - King, Martin, Jr." in j and "AU  - van Beethoven, Ludwig" in j
    assert "PY  - 2018" in j and "DA  - 2018/06/03/" in j and "SP  - 061204" in j and "DO  - 10.1063/1.5017033" in j
    assert "T2  - Physics of Plasmas" in j and "J2  - Phys. Plasmas" in j
    p = recs[1].split("\r\n")
    assert "TY  - UNPB" in p and "AN  - arXiv:2401.01234" in p
    c = recs[2].split("\r\n")
    assert "TY  - CPAPER" in c
    b = recs[3].split("\r\n")
    assert "TY  - CHAP" in b and "ED  - Chen, Francis F." in b and "SP  - 55" in b and "EP  - 104" in b
    data = json.loads(bibexport.to_csl_json(ents))
    assert [d["id"] for d in data] == [k for k, _ in ents] and data[0]["author"][0]["family"] == "Bœuf"


def test_bibtex_round_trip_with_bibtexparser():
    """Both flavours parse back with bibtexparser to the same keys, authors, title and fields."""
    bibtexparser = pytest.importorskip("bibtexparser")
    from bibtexparser.bparser import BibTexParser
    from bibtexparser.customization import convert_to_unicode
    ents = ENTS
    for flavor in ("bibtex", "biblatex"):
        text = bibexport.to_bibtex(ents, flavor, header=bibexport.HEADER)
        parser = BibTexParser(common_strings=True)
        parser.customization = convert_to_unicode
        db = bibtexparser.loads(text, parser=parser)
        got = {e["ID"]: e for e in db.entries}
        assert set(got) == {k for k, _ in ents}, flavor
        j = got["boeuf2018electron"]
        assert j["ENTRYTYPE"] == "article" and j["doi"] == "10.1063/1.5017033" and j["volume"] == "25"
        authors = [a.strip() for a in j["author"].split(" and ")]
        # (bibtexparser 1.x decodes {\\oe} as "øe"; LaTeX itself prints œ)
        assert len(authors) == 8 and authors[0] in ("Bœuf, Jean-Pierre", "Bøeuf, Jean-Pierre") and authors[3] == "Müller, Jörg", (flavor, authors)
        assert authors[7] == "Øster, Åsa" and authors[4] == "King, Jr., Martin", (flavor, authors)
        title = re.sub(r"[{}]", "", j["title"])
        assert title.replace("$\\times$", "×") == JOURNAL["title"], (flavor, title)
        assert got["hutchinson2002langmuir"]["pages"] == "55--104"
        assert got["doe2024neural"]["eprint"] == "2401.01234"
        assert got["wirz2021ion"]["ENTRYTYPE"] == "inproceedings"
        assert re.sub(r"[{}]", "", got["wirz2021ion"]["booktitle"]) == CONFERENCE["container-title"]


# ---------------------------------------------------------------------------------------------- auto-export
def test_auto_export_validates_paths_and_rewrites_on_change(server, tmp_path):
    """An auto-export path must be an absolute .bib in an existing folder outside the program and vault, not a
    symlink or a file someone else wrote. The file is written atomically, rewritten only when the library
    changes (also by the background thread), a topic export follows the topic, and a file swapped for a
    symlink is refused."""
    client, srv = server
    from research_brain import cite_api
    good = tmp_path / "thesis" / "refs.bib"
    good.parent.mkdir()
    assert cite_api.validate_path(str(good), srv.VAULT) == good.resolve()
    bad = {
        "refs.bib": "absolute",
        str(tmp_path / "refs.txt"): ".bib",
        str(tmp_path / "missing" / "refs.bib"): "doesn't exist",
        str(tmp_path / "thesis" / ".." / "x.bib"): "..",
        str(ROOT / "static" / "refs.bib"): "program folder",
        str(srv.VAULT / "Notes" / "refs.bib"): "internal",
    }
    for p, why in bad.items():
        with pytest.raises(cite_api.PathError, match=re.escape(why) if why != "absolute" else "absolute"):
            cite_api.validate_path(p, srv.VAULT)
    mine = tmp_path / "thesis" / "handwritten.bib"
    mine.write_text("@article{x, title={Mine}}\n")
    with pytest.raises(cite_api.PathError, match="wasn't written by research brain"):
        cite_api.validate_path(str(mine), srv.VAULT)
    link = tmp_path / "thesis" / "link.bib"
    os.symlink(tmp_path / "elsewhere.bib", link)
    with pytest.raises(cite_api.PathError, match="symbolic link"):
        cite_api.validate_path(str(link), srv.VAULT)
    assert client.post("/api/cite/auto-exports", json={"path": "relative.bib"}).status_code == 400
    assert client.post("/api/cite/auto-exports", json={"path": str(good), "scope": "topic:nope"}).status_code == 404
    assert client.post("/api/cite/auto-exports", json={"path": str(good), "flavor": "x"}).status_code == 400
    assert not (tmp_path / "elsewhere.bib").exists() and mine.read_text(encoding="utf-8").startswith("@article{x")

    # an auto-export is written and kept up to date
    a = add(srv, title="Alpha paper", authors=["Ann Alpha"], year=2001)
    target = tmp_path / "out" / "library.bib"
    target.parent.mkdir()
    r = client.post("/api/cite/auto-exports", json={"path": str(target), "flavor": "bibtex"})
    assert r.status_code == 201, r.text
    e = r.json()
    assert e["written"] and not e["error"] and e["entries"] == 1
    text = target.read_text(encoding="utf-8")
    assert text.startswith(bibexport.HEADER) and "@misc{alpha2001alpha," in text
    assert os.listdir(target.parent) == ["library.bib"]  # no temp files left behind
    assert client.post("/api/cite/auto-exports", json={"path": str(target)}).status_code == 409
    lst = client.get("/api/cite/auto-exports").json()["exports"]
    assert len(lst) == 1 and lst[0]["path"] == str(target.resolve()) and lst[0]["written"]

    exp = cite_api.ctx.exporter
    mtime = target.stat().st_mtime_ns
    exp.run_all()  # nothing changed: the file isn't rewritten
    assert target.stat().st_mtime_ns == mtime
    srv.store.update(a["id"], {"title": "Alpha paper, revised", "venue": "Physics of Plasmas"})
    b = add(srv, title="Beta paper", authors=["Bob Beta"], year=2002)
    exp.run_all()
    text = target.read_text(encoding="utf-8")
    assert "@article{alpha2001alpha," in text and "Alpha paper, revised" in text and "@misc{beta2002beta," in text
    srv.store.delete(b["id"])
    exp.run_all()
    assert "beta2002beta" not in target.read_text(encoding="utf-8")

    # the background thread picks changes up by itself
    exp.INTERVAL = 0.1
    exp.start()
    try:
        add(srv, title="Gamma paper", authors=["Gus Gamma"], year=2003)
        for _ in range(100):
            try:
                if "gamma2003gamma" in target.read_text(encoding="utf-8"):
                    break
            except PermissionError:  # Windows: read just as the thread swaps the file in (platforms build of 68814a7)
                pass
            time.sleep(0.05)
        assert "gamma2003gamma" in target.read_text(encoding="utf-8")
    finally:
        exp.stop()

    # a topic auto-export follows the topic's membership
    tt = tmp_path / "out" / "topic.bib"
    client.post("/api/topics", json={"name": "Greek", "members": [a["id"]]})
    assert client.post("/api/cite/auto-exports", json={"path": str(tt), "scope": "topic:greek", "flavor": "biblatex"}).status_code == 201
    assert "alpha2001alpha" in tt.read_text(encoding="utf-8") and "gamma" not in tt.read_text(encoding="utf-8")
    # the file was replaced by a symlink behind our back: refuse, don't follow
    os.unlink(tt)
    os.symlink(tmp_path / "victim.bib", tt)
    res = exp.run_all()
    assert any("symbolic link" in x["error"] for x in res) and not (tmp_path / "victim.bib").exists()
    eid = next(x["id"] for x in client.get("/api/cite/auto-exports").json()["exports"] if x["scope"] == "topic:greek")
    assert client.delete(f"/api/cite/auto-exports/{eid}").json()["ok"]
    assert len(client.get("/api/cite/auto-exports").json()["exports"]) == 1


def test_an_export_file_that_is_busy_is_written_soon_after(tmp_path, monkeypatch):
    """The .bib file is open in another program (Windows won't replace it then): it isn't left out of date until the
    next change to the library."""
    from research_brain import cite_api
    class Busy(cite_api.AutoExporter):
        INTERVAL = 0.05
    runs = []
    class FakeStore:
        rev = 1
    ex = Busy(FakeStore(), tmp_path)
    monkeypatch.setattr(ex, "run_all", lambda: runs.append(1) or [{"busy": len(runs) < 3}])
    ex.start()
    try:
        t0 = time.time()
        while len(runs) < 3 and time.time() - t0 < 5:
            time.sleep(0.02)
        time.sleep(0.4)
        assert len(runs) == 3  # tried again until it could be written, and no more after that
    finally:
        ex.stop()


# ---------------------------------------------------------------------------------------------- where the details came from
CROSSREF_RECORD = {"type": "article-journal", "title": "Kinetic simulations of Hall thrusters", "DOI": "10.1000/kinetic",
                   "author": [{"family": "Boeuf", "given": "Jean-Pierre"}], "issued": {"date-parts": [[2018]]},
                   "container-title": "Physics of Plasmas"}


def test_the_reference_list_says_which_details_a_registry_confirmed(server, monkeypatch):
    """Each paper in the Cite list carries where its details came from (app/provenance.py reads what app/metadata.py
    keeps): confirmed by a registry, Zotero's, read from the article's page, read from the PDF, or unconfirmed. The
    unconfirmed ones can be listed alone and looked up (the Refresh metadata path, behind the Offline gate); the
    exported bibliography is the same whatever the details' source."""
    from research_brain import metadata, netgate, provenance
    client, srv = server
    reg = add(srv, title="Kinetic simulations of Hall thrusters", authors=["Jean-Pierre Boeuf"], year=2018, doi="10.1000/kinetic")
    metadata.apply(srv.store, reg["id"], {"csl": CROSSREF_RECORD, "source": "crossref"})
    edited = add(srv, title="Edited after the lookup", authors=["Ann Alpha"], year=2001, doi="10.1000/edited")
    metadata.apply(srv.store, edited["id"], {"csl": {**CROSSREF_RECORD, "title": "Edited after the lookup", "DOI": "10.1000/edited"}, "source": "datacite"})
    assert client.put(f"/api/notes/{edited['id']}", json={"year": 2002}).status_code == 200
    page = add(srv, title="Scraped from the page", authors=["Bob Beta"], year=2002, doi="10.1000/page")
    metadata.apply(srv.store, page["id"], {"csl": {"type": "article", "title": "Scraped from the page", "DOI": "10.1000/page"}, "source": "page"})
    zot = add(srv, title="Kept as Zotero has it", authors=["Zed Zotero"], year=2003, zotero_key="ABCD1234", meta_source="zotero")
    typed = add(srv, title="Typed by hand", authors=["Gus Gamma"], year=2004)
    pdf = add(srv, title="Read from its own PDF", authors=["Pat Pdf"], year=2005)
    srv.store.pdf_path(pdf["id"]).parent.mkdir(parents=True, exist_ok=True)
    srv.store.pdf_path(pdf["id"]).write_bytes(b"%PDF-1.4\n%%EOF\n")
    hits = {h["id"]: h["meta"] for h in client.get("/api/cite/search?limit=50").json()}
    assert {k: hits[n["id"]]["state"] for k, n in (("reg", reg), ("edited", edited), ("page", page), ("zot", zot), ("typed", typed), ("pdf", pdf))} == \
        {"reg": "verified", "edited": "verified", "page": "page", "zot": "zotero", "typed": "unconfirmed", "pdf": "pdf"}
    m = hits[reg["id"]]
    assert m["label"] == "verified" and m["source"] == "crossref" and m["source_name"] == "Crossref" and m["lookup"] is False
    assert re.fullmatch(r"Details confirmed by Crossref on \d{4}-\d\d-\d\d\.", m["tip"]), m["tip"]
    e = hits[edited["id"]]
    assert e["label"] == "verified, edited" and e["edited"] == ["year"] and e["tip"].endswith("You changed the year afterwards.") and "DataCite" in e["tip"]
    assert hits[pdf["id"]]["label"] == "from the PDF" and hits[pdf["id"]]["lookup"] and "It has no DOI or arXiv id" in hits[pdf["id"]]["tip"]
    assert hits[page["id"]]["label"] == "from the page" and hits[page["id"]]["lookup"] and "Look it up" in hits[page["id"]]["tip"]
    assert hits[zot["id"]]["label"] == "from Zotero" and hits[zot["id"]]["lookup"] is False
    assert hits[typed["id"]]["label"] == "unconfirmed" and hits[typed["id"]]["lookup"]
    # the filter: only what no registry confirmed, by title; with words, the matches among them
    only = client.get("/api/cite/search?unconfirmed=1&limit=200").json()
    assert [h["title"] for h in only] == ["Read from its own PDF", "Scraped from the page", "Typed by hand"]
    assert [h["id"] for h in client.get("/api/cite/search?unconfirmed=1&q=typed").json()] == [typed["id"]]
    assert client.get("/api/cite/search?unconfirmed=1&q=kinetic").json() == []
    assert client.get("/api/cite/provenance").json() == {"verified": 2, "zotero": 1, "page": 1, "pdf": 1, "unconfirmed": 1,
                                                         "papers": 6, "unconfirmed_total": 3}
    # the provenance rules themselves are metadata's: this only reads them
    assert provenance.of(srv.store.get(reg["id"]))["state"] == "verified" and srv.store.get(reg["id"])["meta_source"] == "crossref"
    # the bibliography that is copied or exported carries no badge and does not depend on the source
    ids = [reg["id"], typed["id"]]
    bib = client.get("/api/export/bibtex?ids=" + ",".join(ids)).text
    out = client.post("/api/cite/format", json={"ids": ids, "style": "apa"}).json()
    assert "verified" not in bib and "unconfirmed" not in bib and "verified" not in out["text"] and "unconfirmed" not in out["html"]

    # Look up: the Refresh metadata path. Offline on: refused, and nothing is asked of any registry
    asked = []

    class Registry:
        def resolve(self, ids, **kw):
            asked.append((dict(ids), kw.get("title")))
            if kw.get("title") == "Typed by hand":
                return {"csl": {**CROSSREF_RECORD, "title": "Typed by hand", "DOI": "10.1000/typed"}, "source": "crossref", "errors": []}
            return None
    monkeypatch.setattr(metadata, "resolver_for", lambda store: Registry())
    monkeypatch.setattr(srv.details_mod, "suspect", lambda n: [])
    monkeypatch.setenv("RB_METADATA", "1")  # tests run with lookups off; here the gate is what is being tested
    monkeypatch.setattr(netgate, "offline", lambda: True)
    assert client.post(f"/api/notes/{typed['id']}/refresh-metadata", json={}).status_code == 503 and asked == []
    monkeypatch.setattr(netgate, "offline", lambda: False)
    r = client.post(f"/api/notes/{typed['id']}/refresh-metadata", json={}).json()
    assert r["metadata"]["found"] and r["metadata"]["source"] == "crossref" and asked == [({}, "Typed by hand")]
    after = {h["id"]: h["meta"] for h in client.get("/api/cite/search?limit=50").json()}
    assert after[typed["id"]]["state"] == "verified" and after[typed["id"]]["source_name"] == "Crossref"
    # one no registry has stays as it was, and stays in the unconfirmed list
    r = client.post(f"/api/notes/{pdf['id']}/refresh-metadata", json={}).json()
    assert r["metadata"]["found"] is False
    assert [h["title"] for h in client.get("/api/cite/search?unconfirmed=1&limit=200").json()] == ["Read from its own PDF", "Scraped from the page"]
    assert client.get("/api/cite/provenance").json()["unconfirmed_total"] == 2
