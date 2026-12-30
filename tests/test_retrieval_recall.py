"""Library retrieval recall (app/chunks.py ChunkIndex.search): the passages the chat sends must include the paper a
question names (by author, author and year, title words, a method or an abbreviation) and, for "Fig. N", the page
with that figure's caption. A small fixture library; the full benchmark on a real library is in the session notes.

Run:  .venv/bin/python -m pytest -q tests/test_retrieval_recall.py
"""
import sys
import time
import types
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from research_brain import chunks  # noqa: E402

FILL = ("The apparatus was evacuated to a base pressure below ten micropascal and the electron gun was baked overnight. "
        "Count rates were corrected for dead time and the detector efficiency was checked against a reference source. ")


def _pages(*pages):
    return "".join(f"[[page {i}]]\n{p}\n\n" for i, p in enumerate(pages, 1))


PAPERS = [
    dict(id="khakoo96a", title="Differential cross sections for electron impact excitation of xenon I",
         authors=["M A Khakoo", "S Trajmar"], year=1996, venue="J. Phys. B",
         text=_pages("Differential cross sections. " + FILL * 3,
                     "We measured energy-loss spectra with a crossed electron beam and atomic beam apparatus. " + FILL * 2,
                     "FIG. 1. Energy-loss spectrum of xenon at 20 eV and 30 degrees.\n\n"
                     "Energy-loss spectra were taken at each angle and the energy-loss spectra unfolded. " + FILL * 2,
                     "The elastic peak normalises the inelastic peaks by the relative flow method against helium. " + FILL)),
    dict(id="khakoo96b", title="Differential cross sections for electron impact excitation of xenon II",
         authors=["M A Khakoo", "S Trajmar"], year=1996, venue="J. Phys. B",
         text=_pages("Part II extends the measurements to the 6p manifold. " + FILL * 3, FILL * 4)),
    dict(id="chiu06", title="Passive optical diagnostic of Xe-propelled Hall thrusters. I. Emission cross sections",
         authors=["Yu-hui Chiu", "Rainer A. Dressler"], year=2006, venue="J. Appl. Phys.",
         text=_pages("\x01Received 23 August 2005\x01 Emission cross sections of xenon lines. " + FILL * 3,
                     FILL * 3,
                     "Photons from the collision region pass a lens to the spectrometer. " + FILL * 2,
                     "FIG. 1. Schematic of the optical emission apparatus with the monochromator.\n\n" + FILL * 2,
                     "Apparent emission cross sections include cascades from higher levels. " + FILL)),
    dict(id="prince15", title="Emission-Excitation Cross Sections Relevant to Krypton-Propelled Thrusters",
         authors=["Benjamin D. Prince", "Rainer A. Dressler"], year=2015, venue="J. Phys. B",
         text=_pages(FILL * 4, FILL * 4)),
    dict(id="stokes20", title="Determining cross sections from transport coefficients using deep neural networks",
         authors=["P W Stokes", "R D White"], year=2020, venue="Plasma Sources Sci. Technol.",
         text=_pages("Swarm transport coefficients are inverted to a cross section set. " + FILL * 3, FILL * 4)),
    dict(id="fursa97", title="Convergent close-coupling calculations of electron helium scattering",
         authors=["Dmitry V Fursa", "Igor Bray"], year=1997, venue="J. Phys. B",
         text=_pages(FILL * 4, "TABLE 2. Integrated cross sections for the n=2 states.\n\n" + FILL * 3)),
    dict(id="goto03", title="Collisional-radiative model for neutral helium in plasma revisited",
         authors=["M Goto"], year=2003, venue="JQSRT", text=""),
    dict(id="zhu19", title="A xenon collisional-radiative model applicable to electric propulsion devices",
         authors=["Xi-Ming Zhu", "Yang Wang"], year=2019, venue="Plasma Sources Sci. Technol.",
         text=_pages("The collisional-radiative model predicts level populations from the electron temperature. " + FILL * 3,
                     FILL * 3,
                     "Cross sections from EELS measurements are used where available. " + FILL * 2,
                     FILL * 3,
                     "[1] M A Khakoo et al. 1996 J. Phys. B 29 3455 (EELS)\n[2] M A Khakoo et al. 1996 J. Phys. B 29 3477 (EELS)\n"
                     "[3] S Trajmar et al. 1983 Phys. Rep. 97 219 (EELS review)\n[4] Y Chiu et al. 2006 J. Appl. Phys. 99 113304\n"
                     "[5] O Zatsarinny et al. 2013 J. Phys. B 46 112001\n[6] I Bray et al. 2002 Phys. Rep. 368 1")),
    dict(id="zats13", title="The B-spline R-matrix method for atomic processes",
         authors=["Oleg Zatsarinny", "Klaus Bartschat"], year=2013, venue="J. Phys. B",
         text=_pages("The B-spline R-matrix (BSR) method with non-orthogonal orbitals. " + FILL * 3,
                     "R-matrix theory divides space into an inner and an outer region; the R-matrix is computed on the "
                     "boundary. " + FILL * 3)),
    dict(id="petro07", title="Kinetic phenomena in charged particle transport in gases, swarm parameters and cross sections",
         authors=["Z Lj Petrović", "M Šuvakov"], year=2007, venue="J. Phys. D",
         text=_pages("Swarm experiments measure transport coefficients from which cross section sets are derived. "
                     + FILL * 3, "The swarm technique is most sensitive to the momentum transfer cross section. " + FILL * 3)),
    dict(id="sommer08", title="Ion-Collision Emission Excitation Cross Sections for Xenon Electric Thruster Plasma",
         authors=["Jason D. Sommerville", "Lyon B. King"], year=2008, venue="J. Propul. Power",
         text=_pages("Emission excitation cross sections of xenon for ion collisions. " + FILL * 3, FILL * 4)),
]


class _Store:
    def __init__(self, root: Path):
        self.index_dir = root / ".index"
        self.index_dir.mkdir(parents=True)
        (root / "text").mkdir()
        self.root = root
        self.notes = []
        for p in PAPERS:
            n = {k: v for k, v in p.items() if k != "text"}
            n.update(type="paper", abstract="", summary="", body="", quote="", page=None)
            self.notes.append(n)
            if p["text"]:
                (root / "text" / f"{p['id']}.txt").write_text(p["text"], encoding="utf-8")

    def all(self):
        return list(self.notes)

    def text_path(self, nid):
        return self.root / "text" / f"{nid}.txt"


@pytest.fixture(scope="module")
def idx(tmp_path_factory):
    st = _Store(tmp_path_factory.mktemp("lib"))
    ix = chunks.ChunkIndex(st, types.SimpleNamespace(kind="tfidf"))
    ix.refresh(st.all())
    return ix, st


def _ids(ix, st, q, k=12):
    return [h["id"] for h in ix.search(q, k=k, per_note=3, notes=st.all())]


@pytest.mark.parametrize("q,want", [
    ("What does Khakoo's paper find?", {"khakoo96a", "khakoo96b"}),
    ("Summarise Chiu 2006", {"chiu06"}),
    ("What does Prince's paper say?", {"prince15"}),            # only in the details: the text never names him
    ("convergent close coupling helium", {"fursa97"}),           # title words
    ("krypton propelled thrusters", {"prince15"}),               # "Krypton-Propelled" in the title
    ("Goto's helium model", {"goto03"}),                         # no text, no abstract: its details are sent
])
def test_a_named_paper_is_in_the_first_passages(idx, q, want):
    ix, st = idx
    assert want & set(_ids(ix, st, q, k=4)), (q, _ids(ix, st, q, k=4))


@pytest.mark.parametrize("q,want", [
    ("EELS measurement of xenon", "khakoo96a"),                  # the abbreviation finds "energy-loss"
    ("CCC results for helium", "fursa97"),
    ("swarm data inverted with a NN", "stokes20"),
    ("Ok lets focus then on the crossed beams EELS from the differential cross sections paper", "khakoo96a"),
])
def test_methods_and_abbreviations(idx, q, want):
    ix, st = idx
    assert want in _ids(ix, st, q, k=4), (q, _ids(ix, st, q, k=4))


@pytest.mark.parametrize("q,paper,page,kind,num", [
    ("Chiu's Fig. 1", "chiu06", 4, "fig", 1),
    ("Khakoo Fig. 1 energy-loss spectrum", "khakoo96a", 3, "fig", 1),
    ("Fursa Table 2", "fursa97", 2, "table", 2),
])
def test_a_named_figure_brings_its_caption_page(idx, q, paper, page, kind, num):
    ix, st = idx
    hits = ix.search(q, k=12, per_note=3, notes=st.all())
    first = next(h for h in hits if h["id"] == paper)
    assert first["page"] == page, (q, [(h["id"], h["page"]) for h in hits])
    ix.refresh(st.all())
    assert ix.figure_page(paper, kind, num) == page


def test_sharing_topic_words_does_not_crowd_out_the_answer(idx):
    """A content question that merely shares words with another paper's title ("emission cross sections xenon") must
    not hand that paper the top place: only a question that names a paper does."""
    ix, st = idx
    assert _ids(ix, st, "apparent emission cross sections that include cascades", k=1) == ["chiu06"]


def test_details_rows_are_never_sent_for_papers_with_text(idx):
    ix, st = idx
    for q in ("Khakoo 1996", "Chiu", "Stokes neural network", "Fursa helium"):
        for h in ix.search(q, k=12, per_note=3, notes=st.all()):
            assert h["src"] != "details" or h["id"] == "goto03", (q, h)


def test_publisher_control_characters_are_cleaned(idx):
    ix, st = idx
    hit = next(h for h in ix.search("Received 23 August 2005 emission cross sections", k=12, per_note=3, notes=st.all())
               if h["id"] == "chiu06" and h["page"] == 1)
    assert "(Received 23 August 2005)" in hit["text"] and "\x01" not in hit["text"]
    assert chunks.clean_text("a)\x01 b \x07c") == "a)) b  c"


def test_expand_query_both_ways():
    assert "electron energy loss spectroscopy" in chunks.expand_query("EELS of xenon")
    assert "eels" in chunks.expand_query("electron energy-loss spectroscopy of xenon").split()
    assert chunks.expand_query("plain words") == "plain words"


@pytest.mark.timing  # measures speed: runs alone, after the parallel tests (scripts/run_tests.py)
def test_search_stays_fast(idx):
    ix, st = idx
    t = time.perf_counter()
    for q in ("What does Khakoo's paper find?", "Chiu's Fig. 1", "EELS of xenon", "Summarise Goto 2003") * 5:
        ix.search(q, k=12, per_note=3, notes=st.all())
    assert (time.perf_counter() - t) / 20 < 0.2


@pytest.mark.parametrize("q,want", [
    ("the EELS paper", {"khakoo96a", "khakoo96b"}),          # Khakoo never writes "EELS"; Zhu only cites EELS papers
    ("the electron energy-loss paper", {"khakoo96a", "khakoo96b"}),
    ("the optical emission paper", {"chiu06"}),
    ("the swarm paper", {"petro07", "stokes20"}),
    ("the R-matrix paper", {"zats13"}),
    ("Ok lets focus then on the crossed beams EELS from the differential cross sections paper", {"khakoo96a", "khakoo96b"}),
])
def test_a_paper_named_by_its_method(idx, q, want):
    """"The EELS paper" means the paper whose own work is EELS, not one that cites EELS measurements: papers_for ranks
    by the method's phrases (all its spellings) in each paper's own title, abstract and text, references left out, and
    search() puts that paper's passage first when it clearly leads."""
    ix, st = idx
    ranked = ix.papers_for(q, st.all(), k=3)
    assert ranked and ranked[0]["id"] in want, (q, ranked)
    assert 0 < ranked[0]["score"] < 1 and 0 <= ranked[0]["lead"] <= 1
    first = next(h["id"] for h in ix.search(q, k=12, per_note=3, notes=st.all()))
    assert first in want, (q, first)


def test_method_spellings_and_reference_lists():
    forms = chunks._method_phrases("the EELS paper")
    assert "eels" in forms and "energy loss spectra" in forms
    assert chunks._method_phrases("the paper") == []
    assert chunks.described_refs("focus on the crossed beams EELS from the differential cross sections paper") == [
        "differential cross sections"]
    refs = "[1] M A Khakoo et al. 1996 J. Phys. B 29 3455\n[2] S Trajmar et al. 1983 Phys. Rep. 97 219\n[3] I Bray et al. 2002 Phys. Rep. 368 1"
    assert chunks._is_references(refs)
    assert not chunks._is_references("FIG. 2. Ratios at E0 = 12.5, 15.0, 17.5 and 20 eV for the 6s levels of xenon.")


@pytest.mark.timing  # measures speed: runs alone, after the parallel tests (scripts/run_tests.py)
def test_described_searches_stay_fast(idx):
    ix, st = idx
    t = time.perf_counter()
    for q in ("the EELS paper", "the optical emission paper", "the R-matrix paper") * 5:
        ix.search(q, k=12, per_note=3, notes=st.all())
    assert (time.perf_counter() - t) / 15 < 0.2


def test_a_save_has_only_the_changed_passages_counted_again(tmp_path, monkeypatch):
    """Every passage of every paper was read into words again after each save: for 5,000 papers a minute of the
    processor's time, while the map and the chat waited for it."""
    from research_brain import textvec
    from research_brain.chunks import ChunkIndex
    from research_brain.embed import Embedder
    from research_brain.store import Store
    monkeypatch.setenv("RB_EMBEDDER", "tfidf")
    st = Store(tmp_path / "v")
    for i in range(30):
        st.create({"type": "paper", "title": f"Paper {i} about sheaths", "abstract": f"The sheath number {i} is thin."})
    nid = st.create({"type": "note", "title": "Mine", "body": "A plume drifts away from the thruster exit plane slowly."})["id"]
    ix, read = ChunkIndex(st, Embedder(st.index_dir)), []
    analyze = textvec.CountVectorizer._analyze
    monkeypatch.setattr(textvec.CountVectorizer, "_analyze", lambda self, doc: read.append(doc) or analyze(self, doc))
    ix.search("plume")
    first, _ = len(read), read.clear()
    st.update(nid, {"body": "A krypton plume bends towards the cathode in the far field of it."})
    hits = ix.search("krypton plume")
    assert hits[0]["id"] == nid and "bends" in hits[0]["text"]
    assert first > 60 and len(read) < 12 + 31, len(read)   # (31 rows of titles are placed after the fit, each time)
