"""The library in every chat (app/libctx.py and its use in app/server.py): what the AI knows is there, which papers a
question names, and the pages it asks to read. A real chat in the general chat asked about "the differential cross
sections paper" four times and the AI never got a word of it."""
from pathlib import Path

from research_brain import libctx

PAPERS = [
    {"id": "khakoo-1", "title": "Differential cross sections for electron impact excitation of Xe: I. Excitation of "
     "the five lowest levels", "authors": ["M A Khakoo", "S Trajmar", "L R LeClair"], "year": 1996},
    {"id": "khakoo-2", "title": "Differential cross sections for electron impact excitation of Xe: II. Excitation of "
     "the sixth to twentieth lowest levels", "authors": ["M A Khakoo", "S Trajmar", "S Wang"], "year": 1996},
    {"id": "chiu-1", "title": "Passive optical diagnostic of Xe-propelled Hall thrusters. I. Emission cross sections",
     "authors": ["Yu-hui Chiu", "Brad L. Austin", "Skip Williams"], "year": 2006},
    {"id": "karab-2", "title": "Passive optical diagnostic of Xe propelled Hall thrusters. II. Collisional-radiative model",
     "authors": ["George F. Karabadzhak", "Yu-hui Chiu", "Rainer A. Dressler"], "year": 2006, "has_text": False},
    {"id": "petrovic", "title": "Kinetic phenomena in charged particle transport in gases, swarm parameters and cross "
     "section data", "authors": ["Z Lj Petrović", "M Šuvakov"], "year": 2007},
]


def test_a_paper_named_by_its_title_words_is_found_with_its_other_part():
    assert libctx.resolve("Ok lets focus then on the crossed beams EELS from the differential cross sections paper",
                          PAPERS) == ["khakoo-1", "khakoo-2"]


def test_a_paper_named_by_its_author_even_possessive():
    got = libctx.resolve("i don't want to misconstrue the Khakoo EEL and the Chiu figure as the same thing", PAPERS)
    assert {"khakoo-1", "khakoo-2", "chiu-1"} <= set(got)
    assert libctx.resolve("Chiu's Fig. 1 is on p. 4", PAPERS)[0] == "chiu-1"  # first author first


def test_ordinary_questions_name_nothing():
    for q in ("but you do have the text, you have the pdf", "What is the capital of France?",
              "How do I fit a Gaussian in numpy?", "Explain that more simply"):
        assert libctx.resolve(q, PAPERS) == [], q


def test_the_catalog_lists_every_paper_stably_and_marks_missing_text():
    a = libctx.catalog(PAPERS, "anything")
    b = libctx.catalog(list(reversed(PAPERS)), "something else")
    assert a.splitlines()[1:] == b.splitlines()[1:]  # the same every turn: it stays in the cached prefix
    assert "[[khakoo-1]] Khakoo et al. 1996:" in a and "(no text)" in a.split("karab-2")[1].splitlines()[0]
    assert a.startswith("THE STUDENT'S LIBRARY (5 papers")


def test_a_big_catalog_is_capped_and_keeps_the_papers_the_question_is_about():
    many = [{"id": f"p{i}", "title": f"Unrelated topic number {i} about plasma", "authors": ["A Person"], "year": 2000}
            for i in range(400)] + PAPERS
    cat = libctx.catalog(many, "the differential cross sections for xenon", limit=3000)
    assert len(cat) < 3400 and "khakoo-1" in cat and "more; ask for one" in cat


def test_read_requests_resolve_and_are_hidden():
    ans = ("Here is the method.\n[[read: [[khakoo-1]] p. 6]]\n[[read: Chiu 2006 methods]]\n"
           "[[read: Differential cross sections for electron impact excitation of Xe, p. 3-4]]")
    reqs = libctx.requests(ans, PAPERS)
    assert reqs[0] == {"paper": "khakoo-1", "title": PAPERS[0]["title"], "page": 6, "to": None, "part": None}
    assert reqs[1]["paper"] == "chiu-1" and reqs[1]["part"] == "methods"
    assert len(reqs) == libctx.MAX_READS  # bounded
    assert libctx.strip(ans) == "Here is the method."


def test_reading_a_page_a_section_and_captions():
    text = ("[[page 1]]\nTitle\nAbstract\nWe measured things.\n[[page 2]]\n1. Introduction\nWhy.\n"
            "[[page 3]]\n2. Experimental apparatus\nA crossed beam at 90 degrees.\nFigure 1. The energy-loss spectrum.\n"
            "[[page 4]]\n3. Results\nNumbers.")
    where, body = libctx.read(text, page=3)
    assert where == "p. 3" and "crossed beam" in body and "Numbers" not in body
    where, body = libctx.read(text, page=2, to=3)
    assert where == "p. 2-3" and "Why." in body and "crossed beam" in body
    where, body = libctx.read(text, part="methods")
    assert "from p. 3" in where and body.startswith("2. Experimental apparatus")
    where, body = libctx.read(text, part="captions")
    assert "Figure 1. The energy-loss spectrum." in body
    assert libctx.read("", page=2) == ("", "")
    where, body = libctx.read("x " * 20000, page=None, limit=500)
    assert where == "the beginning" and len(body) <= 502


def test_every_chat_tells_the_ai_it_can_read_the_library():
    from research_brain import server
    assert "[[read:" in libctx.INSTRUCTION and "Never tell the student to paste text" in libctx.INSTRUCTION
    for name in ("CHAT_INSTRUCTION", "TOPIC_CHAT_INSTRUCTION", "GENERAL_INSTRUCTION"):
        assert hasattr(server, name)


def test_the_catalog_is_sent_again_when_it_changes_in_a_live_session():
    from research_brain import chat_session
    assert any("THE STUDENT'S LIBRARY".startswith(a) for a in chat_session.ALWAYS)


def test_before_question_and_read_block(monkeypatch):
    from research_brain import server
    ctx = "A\n\n---\nEARLIER CONVERSATION:\nhi\n\n---\nQUESTION: why?"
    out = server._before_question(ctx, "WHAT YOU ASKED TO READ")
    assert out.endswith("WHAT YOU ASKED TO READ\n\n---\nQUESTION: why?")
    assert server._before_question(ctx, "") == ctx
    monkeypatch.setattr(server, "_fulltext_needed", lambda pid: "[[page 6]]\nThe TOF spectrometer at 90 degrees.")
    vis = {"khakoo-1": {"id": "khakoo-1", "title": "Khakoo I", "type": "paper"}}
    block = server._read_block([{"paper": "khakoo-1", "page": 6}, {"paper": "gone", "page": 1}], vis)
    assert "### [[khakoo-1]] p. 6" in block and "TOF spectrometer" in block and "gone" not in block
    monkeypatch.setattr(server, "_fulltext_needed", lambda pid: "")
    assert "no text layer" in server._read_block([{"paper": "khakoo-1"}], vis)


def test_figure_and_table_references_and_described_papers():
    assert libctx.figure_refs("Chiu's Fig. 1 is on p. 4, and Table 2") == [("fig", 1), ("table", 2)]
    assert libctx.figure_refs("figures 3 and the text") == [("fig", 3)]
    assert libctx.DESCRIBED.search("Ok lets focus on the EELS paper")
    assert libctx.DESCRIBED.search("what does that optical emission study measure")
    assert not libctx.DESCRIBED.search("what is a paper?")
    reqs = libctx.requests("[[read: Khakoo 1996 figure 2]] [[read: Chiu 2006 table 1]]", PAPERS)
    assert [r["part"] for r in reqs] == ["figure 2", "table 1"]


def test_named_figure_pages_and_papers_without_pdf_text(monkeypatch):
    from research_brain import server
    monkeypatch.setattr(server._chunk_index, "figure_page", lambda pid, kind, n: 4 if (pid, kind, n) == ("chiu-1", "fig", 1) else None)
    monkeypatch.setattr(server, "_has_text", lambda nid: nid != "karab-2")
    vis = {p["id"]: dict(p, type="paper") for p in PAPERS}
    reads, note = server._named_extras("Chiu's Fig. 1, and what Karabadzhak 2006 says", ["chiu-1", "karab-2"], vis)
    assert reads == [{"paper": "chiu-1", "page": 4}]
    # no PDF at all: add the PDF (OCR can't help)
    monkeypatch.setattr(server.store, "pdf_path", lambda nid: Path("/nonexistent") / f"{nid}.pdf")
    reads, note = server._named_extras("Chiu's Fig. 1, and what Karabadzhak 2006 says", ["chiu-1", "karab-2"], vis)
    assert note.startswith("NO PDF: Karabadzhak et al. 2006 ([[karab-2]]") and "suggest adding the PDF" in note
    assert "OCR" not in note
    # a PDF without a text layer (a scan): OCR
    monkeypatch.setattr(server.store, "pdf_path", lambda nid: Path(__file__))
    reads, note = server._named_extras("what Karabadzhak 2006 says", ["karab-2"], vis)
    assert note.startswith("NO PDF TEXT: Karabadzhak et al. 2006") and "OCR" in note
    assert server._named_extras("nothing here", ["chiu-1"], vis) == ([], "")


def test_paper_details_are_labelled_as_having_no_pdf_text():
    from research_brain import agent
    line = agent.Tools.fmt_passage({"id": "x", "title": "T", "text": "Title. Authors.", "src": "details"}) \
        if hasattr(agent, "Tools") else None
    import inspect
    from research_brain import server
    assert "paper details (no PDF text)" in inspect.getsource(server._chat_context)
    assert line is None or "paper details (no PDF text)" in line


def test_with_series_adds_the_other_parts():
    assert libctx.with_series(["khakoo-2"], PAPERS) == ["khakoo-2", "khakoo-1"]
    assert libctx.with_series(["chiu-1", "gone"], PAPERS) == ["chiu-1"]


def test_a_paper_described_by_its_method(monkeypatch):
    """"the EELS paper": app/chunks.py papers_for ranks the papers whose own work is that method; only the
    AI-visible ones count; a clear winner comes alone (with its series), close ones come as the top few."""
    from research_brain import server
    by = {p["id"]: dict(p, type="paper") for p in PAPERS}
    monkeypatch.setattr(server, "index", lambda: {"by_id": by})
    seen = {}

    def ranked(rows):
        def papers_for(text, notes=None, k=5):
            seen["notes"] = sorted(n["id"] for n in notes)
            return rows
        return papers_for
    vis = [p for p in PAPERS if p["id"] != "petrovic"]  # pretend Petrović is private: never offered to search
    monkeypatch.setattr(server._chunk_index, "papers_for", ranked([{"id": "khakoo-1", "score": 0.83, "lead": 0.25},
                                                                   {"id": "chiu-1", "score": 0.6, "lead": 0.1}]))
    assert server._described_paper("Ok lets focus on the EELS paper", vis) == ["khakoo-1", "khakoo-2"]
    assert "petrovic" not in seen["notes"]
    monkeypatch.setattr(server._chunk_index, "papers_for", ranked([{"id": "chiu-1", "score": 0.77, "lead": 0.02},
                                                                   {"id": "khakoo-1", "score": 0.75, "lead": 0.1},
                                                                   {"id": "petrovic", "score": 0.7, "lead": 0.1}]))
    assert server._described_paper("the optical emission study", vis) == ["chiu-1", "khakoo-1", "khakoo-2"]
    monkeypatch.setattr(server._chunk_index, "papers_for", ranked([{"id": "chiu-1", "score": 0.2, "lead": 0.5}]))
    assert server._described_paper("the R-matrix paper", vis) == []
    assert server._described_paper("what is EELS?", vis) == []  # not a paper described: no lookup at all


def test_the_users_sentence_names_khakoo():
    q = "Ok lets focus then on the crossed beams EELS from the differential cross sections paper"
    assert libctx.resolve(q, PAPERS)[:2] == ["khakoo-1", "khakoo-2"]


def test_a_section_request_finds_roman_numbered_headings():
    """APS/AIP papers number sections "IV. EXPERIMENT": asking for the methods must not fall back to the introduction."""
    from research_brain import libctx
    text = ("[[page 1]]\nI. INTRODUCTION\nWhy it matters.\n[[page 4]]\nIII. THEORY\nB-spline R-matrix.\n"
            "IV. EXPERIMENT\nDouble hemispherical selectors, 12-inch diffusion pump.\n[[page 6]]\nV. RESULTS AND DISCUSSION\nRatios.")
    where, body = libctx.read(text, part="methods")
    assert where.startswith("methods") and "(from p. 4)" in where, where
    assert body.startswith("IV. EXPERIMENT") and "INTRODUCTION" not in body
    where, body = libctx.read(text, part="results")
    assert body.startswith("V. RESULTS"), body


def test_a_section_request_reads_long_headings_and_lists_sections_when_none_match():
    from research_brain import libctx
    text = ("[[page 1]]\n1. Introduction\nWhy.\n[[page 3]]\n2. Experimental methods and procedures\nThree spectrometers.\n"
            "[[page 7]]\n3. Experimental results\nDCSs.\n")
    where, body = libctx.read(text, part="methods")
    assert body.startswith("2. Experimental methods") and "(from p. 3)" in where
    nn = "[[page 1]]\n1. Introduction\nWhy.\n[[page 2]]\n2. Neural network regression of cross sections\nModel.\n"
    where, body = libctx.read(nn, part="methods")
    assert "no 'methods' heading" in where and "p. 2: 2. Neural network regression of cross sections" in body


def test_running_text_starting_with_a_section_word_is_not_a_heading():
    from research_brain import libctx
    text = ("[[page 1]]\nI. INTRODUCTION\nWhy.\nexperimental and theoretical physics for Xe, which matters\n"
            "[[page 4]]\nIV. EXPERIMENT\nThe apparatus.\n")
    where, body = libctx.read(text, part="methods")
    assert body.startswith("IV. EXPERIMENT"), body[:40]


def test_a_question_is_looked_for_only_in_the_titles_that_share_its_words(monkeypatch):
    """Every run of words of every title was searched for in the question: in a library of 5,000 papers each question
    waited six seconds before it went to the AI."""
    import re
    import types
    from research_brain import libctx
    looked = []
    monkeypatch.setattr(libctx, "re", types.SimpleNamespace(**{**vars(re), "search": lambda *a: looked.append(a) or re.search(*a)}))
    papers = [{"id": f"p{i}", "title": f"Subject{i} of nothing{i} asked{i} about{i} here{i}", "authors": [f"A. Someone{i}"]} for i in range(500)]
    papers.append({"id": "it", "title": "Differential cross sections for helium", "authors": ["M. Khakoo"]})
    assert libctx.resolve("what do Khakoo's differential cross sections say?", papers) == ["it"]
    assert len(looked) < 20, len(looked)
