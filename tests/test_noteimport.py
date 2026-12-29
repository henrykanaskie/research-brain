"""Notes written elsewhere: pasted formatting, .md/.txt/.html/.docx files, zips of them, handwritten scans and
photos (kept as they are, and written out by the AI), and figures put into a note.

Run:  .venv/bin/python -m pytest -q tests/test_noteimport.py
"""
import io
import os
import sys
import time
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from rb_app import load_server  # noqa: E402
from research_brain import noteimport as ni  # noqa: E402


# ---------------------------------------------------------------- HTML (paste)
def test_nested_lists_become_four_space_levels():
    md = ni.html_to_markdown("<ul><li>a<ul><li>b<ul><li>c</li></ul></li></ul></li><li>d</li></ul>")
    assert md == "- a\n    - b\n        - c\n- d"


def test_ordered_and_checkbox_items():
    md = ni.html_to_markdown('<ol><li>one</li><li>two<ul><li><input type="checkbox" checked> done</li>'
                             '<li><input type="checkbox"> todo</li></ul></li></ol>')
    assert md == "1. one\n2. two\n    - [x] done\n    - [ ] todo"


def test_google_docs_flat_lists_and_inline_styles():
    """Google Docs: everything inside <b style="font-weight:normal">, depth on aria-level, bold/italic as spans."""
    html = ('<meta charset="utf-8"><b style="font-weight:normal;" id="docs-internal-guid-1">'
            '<h2 dir="ltr"><span style="font-weight:700">Week 3</span></h2>'
            '<ul><li aria-level="1"><p><span style="font-weight:400">Plain </span><span style="font-weight:700">bold</span></p></li>'
            '<li aria-level="2"><p><span style="font-style:italic">nested italic</span></p></li></ul></b>')
    md = ni.html_to_markdown(html)
    assert md.startswith("## **Week 3**") or md.startswith("## Week 3")
    assert "- Plain **bold**" in md
    assert "    - *nested italic*" in md


def test_word_mso_list_paragraphs():
    html = ('<p class=MsoListParagraph style="mso-list:l0 level1 lfo1"><![if !supportLists]><span style="mso-list:Ignore">·'
            '<span>&nbsp;&nbsp;</span></span><![endif]>Top</p>'
            '<p class=MsoListParagraph style="mso-list:l0 level2 lfo1"><span style="mso-list:Ignore">o<span> </span></span>Child</p>'
            '<p class=MsoNormal>After</p>')
    md = ni.html_to_markdown(html)
    assert md.splitlines()[:2] == ["- Top", "    - Child"]
    assert md.rstrip().endswith("After")


def test_links_quotes_code_tables_and_junk():
    md = ni.html_to_markdown('<style>p{}</style><script>alert(1)</script><p>See <a href="https://x.org">this</a> and '
                             '<a href="javascript:alert(1)">that</a>, <code>x+1</code>, <mark>key</mark>.</p>'
                             '<blockquote><p>quoted</p></blockquote>'
                             '<table><tr><th>a</th><th>b</th></tr><tr><td>1</td><td>2</td></tr></table>')
    assert "alert" not in md and "javascript" not in md
    assert "[this](https://x.org)" in md and "that," in md and "`x+1`" in md and "==key==" in md
    assert "> quoted" in md
    assert "| a | b |\n|---|---|\n| 1 | 2 |" in md


# ---------------------------------------------------------------- files
def _docx(paras: str, numbering: str = "") -> bytes:
    W = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("word/document.xml", f'<w:document {W}><w:body>{paras}</w:body></w:document>')
        if numbering:
            z.writestr("word/numbering.xml", f'<w:numbering {W}>{numbering}</w:numbering>')
    return buf.getvalue()


def _p(text, style="", num=None, lvl=0, bold=False):
    ppr = ""
    if style or num is not None:
        ppr = "<w:pPr>" + (f'<w:pStyle w:val="{style}"/>' if style else "") + \
              (f'<w:numPr><w:ilvl w:val="{lvl}"/><w:numId w:val="{num}"/></w:numPr>' if num is not None else "") + "</w:pPr>"
    rpr = "<w:rPr><w:b/></w:rPr>" if bold else ""
    return f"<w:p>{ppr}<w:r>{rpr}<w:t xml:space=\"preserve\">{text}</w:t></w:r></w:p>"


def test_docx_headings_bullets_numbers():
    numbering = ('<w:abstractNum w:abstractNumId="0"><w:lvl w:ilvl="0"><w:numFmt w:val="bullet"/></w:lvl>'
                 '<w:lvl w:ilvl="1"><w:numFmt w:val="bullet"/></w:lvl></w:abstractNum>'
                 '<w:abstractNum w:abstractNumId="1"><w:lvl w:ilvl="0"><w:numFmt w:val="decimal"/></w:lvl></w:abstractNum>'
                 '<w:num w:numId="1"><w:abstractNumId w:val="0"/></w:num><w:num w:numId="2"><w:abstractNumId w:val="1"/></w:num>')
    data = _docx(_p("Lecture 4", "Title") + _p("Waves", "Heading1") + _p("Intro with ") +
                 _p("point", num=1) + _p("sub point", num=1, lvl=1) + _p("first", num=2) + _p("second", num=2, bold=True),
                 numbering)
    title, md = ni.docx_to_markdown(data)
    assert title == "Lecture 4"
    assert md == "# Waves\n\nIntro with\n\n- point\n    - sub point\n1. first\n2. **second**"


def test_text_note_frontmatter_heading_and_name():
    n = ni.text_note("x.md", "---\ntitle: From Obsidian\ntags: [plasma, '#waves']\n---\nBody [[Link]]\n")
    assert n == {"title": "From Obsidian", "body": "Body [[Link]]\n", "tags": ["plasma", "waves"]}
    n = ni.text_note("x.md", "# Heading title\n\n- a\n    - b\n")
    assert n["title"] == "Heading title" and n["body"] == "- a\n    - b\n"
    assert ni.text_note("Meeting notes 0123456789abcdef0123456789abcdef.md", "hi")["title"] == "Meeting notes"


def test_zip_reads_note_files_and_skips_the_rest():
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("Vault/A.md", "# A\nalpha")
        z.writestr("Vault/sub/B.txt", "beta")
        z.writestr("Vault/.obsidian/workspace.md", "hidden")
        z.writestr("__MACOSX/Vault/._A.md", "junk")
        z.writestr("Vault/pic.png", b"\x89PNG")
        z.writestr("Export/Page 0123456789abcdef0123456789abcdef.html", "<html><title>Page</title><h1>Page</h1><p>gamma</p></html>")
    notes, skipped = ni.notes_from_file("vault.zip", buf.getvalue())
    assert sorted(n["title"] for n in notes) == ["A", "B", "Page"]
    page = next(n for n in notes if n["title"] == "Page")
    assert page["body"] == "gamma\n"  # the heading that repeats the title is dropped
    assert skipped == [{"name": "Vault/pic.png", "why": "not a kind of file research brain reads as notes", "count": 1}]  # said, not dropped


def test_one_odd_note_does_not_stop_the_others_of_an_export():
    """`tags: 2024`, a date that does not exist, a damaged or locked file: each ended the import of the whole zip with a
    server error, so nothing of it came in."""
    buf = io.BytesIO()
    odd = {"tags: 2024": ["2024"], "tags: 2024-01-02": ["2024-01-02"], "tags: [a, 5]": ["a", "5"], "tags: true": ["True"]}
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for i, front in enumerate([*odd, "date: 2024-02-30", "x: " + "[" * 5000, "x: " + "9" * 5000]):
            z.writestr(f"{i}.md", f"---\ntitle: N{i}\n{front}\n---\nbody {i}")
        z.writestr("damaged.md", "hello hello hello hello")
        z.writestr("deep.docx", _docx("<w:p>" + "<w:ins>" * 5000 + "</w:ins>" * 5000 + "</w:p>"))
        z.writestr("level.docx", _docx('<w:p><w:pPr><w:numPr><w:ilvl w:val="99999999999"/></w:numPr></w:pPr></w:p>' + _p("kept")))
    raw = bytearray(buf.getvalue())
    k = raw.find(b"damaged.md") + 10
    raw[k:k + 5] = b"\xff" * 5
    notes, skipped = ni.notes_from_file("vault.zip", bytes(raw))
    assert [n["tags"] for n in notes[:4]] == list(odd.values())
    assert all(f"body {i}" in n["body"] for i, n in enumerate(notes[:7])) and notes[7]["body"] == "kept\n" and len(notes) == 8
    assert [s["name"] for s in skipped] == ["damaged.md", "deep.docx"] and all("can't read" in s["why"] for s in skipped)
    assert ni.notes_from_file("one.docx", _docx("<w:p>" + "<w:ins>" * 5000 + "</w:ins>" * 5000 + "</w:p>"))[1]


@pytest.mark.timeout(60)
def test_a_long_or_hostile_web_page_becomes_a_note_in_time():
    """Every paragraph joined the whole note so far, a comment that never ends was looked for from each of its starts, and
    a list item "at level 99999999" was indented that far: minutes to hours, and gigabytes. Zotero's notes the same way."""
    from research_brain import zotero
    n = 100_000
    pages = {"paragraphs": "<p>x</p>" * n, "bold": "<p><b>x</b></p>" * n, "links": "<p><a href='https://x.y'>x</a></p>" * n,
             "a cell": "<table><tr><td>" + "<b>x</b> " * n + "</td></tr></table>", "comments": "x" + "<!--" * n,
             "conditions": "x" + "<![if" * n, "lists in lists": "<ul><li>x" * 5000, "a deep item": '<li aria-level="99999999">x',
             "a deep Word item": '<p style="mso-list:l0 level99999999 lfo1">x</p>', "never closed": "<b>" * n + "x" + "</i>" * n,
             "a tag begun": "x" + "<a b=" * n, "an end begun": "x" + "</a " * n, "data begun": "x" + "<![CDATA[" * n}
    for what, page in pages.items():
        for convert in (ni.html_to_markdown, zotero.html_to_markdown):
            start = time.process_time()
            md = convert(page)
            assert "x" in md and len(md) < 2_000_000 and time.process_time() - start < 10, (what, convert.__module__)


def test_a_small_file_never_becomes_a_huge_note(tmp_path):
    """Quotes within quotes, a table with one wide row, a list that counts from a number thousands of digits long, a link
    used by every word: each wrote far more than it read (200 KB became a note of 288 million characters)."""
    from research_brain import zotero
    n = 2_000
    pages = {"quotes in quotes": "<blockquote>x" * n, "quoted lines": "<blockquote>" * n + "<p>x" * n,
             "a wide row": "<table><tr>" + "<td>x</td>" * n + "</tr>" + "<tr><td>x</td></tr>" * n + "</table>",
             "a long number": f"<ol start={'9' * 4000}>" + "<li>x" * n, "a deep line": "<ul>" * n + "x" + "<br>" * n * 10}
    for what, page in pages.items():
        for convert in (ni.html_to_markdown, zotero.html_to_markdown):
            md = convert(page)
            assert "x" in md and len(md) < (1 << 20) + 8 * len(page), (what, convert.__module__, len(md))
    row = "<w:tr>{}</w:tr>"
    cell = "<w:tc><w:p><w:r><w:t>x</w:t></w:r></w:p></w:tc>"
    with pytest.raises(ni.ImportError_, match="far more text than"):
        ni.docx_to_markdown(_docx("<w:tbl>" + row.format(cell * n) + row.format(cell) * n + "</w:tbl>"))
    long = _docx('<w:p>' + '<w:hyperlink r:id="a" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
                 '<w:r><w:t>x</w:t></w:r></w:hyperlink>' * n + '</w:p>')
    buf = io.BytesIO(long)
    with zipfile.ZipFile(buf, "a") as z:
        z.writestr("word/_rels/document.xml.rels", '<R><r Id="a" TargetMode="External" Target="https://x.org/' + "y" * 100_000 + '"/></R>')
    with pytest.raises(ni.ImportError_, match="far more text than"):
        ni.docx_to_markdown(buf.getvalue())


def test_the_notes_of_one_zip_are_counted_as_they_are_written(monkeypatch):
    monkeypatch.setattr(ni, "MAX_ZIP_TOTAL", 30_000)
    page = "<blockquote>" * 20 + "<p>x" * 100
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for i in range(9):
            z.writestr(f"{i}.html", page)
    notes, skipped = ni.notes_from_file("l.zip", buf.getvalue())
    assert sum(len(n["body"]) for n in notes) < 35_000 and skipped and {s["why"] for s in skipped} == {"too big"}


def test_a_table_and_a_quote_of_an_ordinary_size_are_written_whole():
    md = ni.html_to_markdown("<table><tr><td>a<td></td></tr><tr>" + "<td>x</td>" * 30 + "</tr></table>" + "<blockquote>" * 3 + "deep")
    assert md.splitlines()[0].count("|") == 31 and "> > > deep" in md


# ---------------------------------------------------------------- endpoints
@pytest.fixture()
def srv(tmp_path, monkeypatch):
    return load_server(monkeypatch, tmp_path)


@pytest.fixture()
def client(srv):
    from fastapi.testclient import TestClient
    return TestClient(srv.app)


def test_convert_html_endpoint(client):
    r = client.post("/api/notes/convert-html", json={"html": "<ul><li><b>x</b><ul><li>y</li></ul></li></ul>"})
    assert r.status_code == 200 and r.json()["markdown"] == "- **x**\n    - y"


def test_import_notes_creates_and_skips_duplicates(client):
    files = [("files", ("one.md", b"# One\n- a\n    - b\n", "text/markdown")),
             ("files", ("two.docx", _docx(_p("Two body")), "application/octet-stream")),
             ("files", ("bad.exe", b"MZ", "application/octet-stream"))]
    r = client.post("/api/import/notes", files=files, data={"topic": ""})
    assert r.status_code == 201, r.text
    out = r.json()
    assert sorted(c["title"] for c in out["created"]) == ["One", "two"]
    assert [s["name"] for s in out["skipped"]] == ["bad.exe"]
    one = next(c for c in out["created"] if c["title"] == "One")
    assert client.get(f"/api/notes/{one['id']}").json()["body"].rstrip() == "- a\n    - b"
    again = client.post("/api/import/notes", files=files[:1]).json()
    assert again["created"] == [] and again["skipped"][0]["why"] == "already in your library"


@pytest.mark.parametrize("front, private", [("private: true", True), ("private: yes", True), ("private: 'on'  # mine", True), ("private: false", False),
                                            ("private: yes\ntitle: a: b: c", True), ("private: no\ntitle: a: b: c", False), ("tags: [private]", False)])
def test_a_file_that_says_it_is_private_makes_a_private_note(client, front, private):
    """Alone or in a zip, though new notes are shareable here; a note already here that says nothing itself is private then too."""
    client.put("/api/privacy/settings", json={"private_by_default": ["question"]})
    here = client.post("/api/notes", json={"type": "note", "title": "Here", "body": "The same text."}).json()["id"]
    text = f"---\n{front}\n---\n"
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("vault/zipped.md", text + "# Zipped\n\nOne idea.")
        z.writestr("vault/here.md", text + "# Here\n\nThe same text.")
    files = [("files", ("a.md", (text + "Another idea.").encode(), "text/markdown")), ("files", ("v.zip", buf.getvalue(), "application/zip"))]
    out = client.post("/api/import/notes", files=files).json()
    made = [c["id"] for c in out["created"] if c["title"].lower() != "here"]
    assert len(made) == 2 and [client.get(f"/api/notes/{i}").json()["private"] for i in made] == [private] * 2
    if "a: b" not in front:  # (one that can't be read keeps its front matter as text, so it is another note)
        assert client.get(f"/api/notes/{here}").json()["private"] is private


def _tiny_jpeg() -> bytes:
    pil = pytest.importorskip("PIL.Image")  # comes with reportlab (requirements-dev)
    b = io.BytesIO()
    pil.new("RGB", (300, 400), "white").save(b, "JPEG")
    return b.getvalue()


def test_handwritten_photos_kept_as_pdf_then_transcribed(client):
    jpg = _tiny_jpeg()
    r = client.post("/api/import/handwritten", files=[("files", ("IMG_1.jpg", jpg, "image/jpeg")),
                                                      ("files", ("IMG_2.jpg", jpg, "image/jpeg"))],
                    data={"title": "Lab notebook"})
    assert r.status_code == 201, r.text
    n = r.json()
    assert n["title"] == "Lab notebook" and n["has_pdf"] and n["body"] == "" and "handwritten" in n["tags"]
    import pypdfium2 as pdfium
    srvmod = sys.modules["research_brain.server"]
    doc = pdfium.PdfDocument(str(srvmod.store.pdf_path(n["id"])))
    assert len(doc) == 2
    doc.close()
    t = client.post(f"/api/notes/{n['id']}/transcribe")
    assert t.status_code == 403 and "only if you say so" in t.json()["detail"]  # notes are private by default
    t = client.post(f"/api/notes/{n['id']}/transcribe", json={"send_private": True})
    assert t.status_code == 200, t.text
    body = t.json()["body"]
    assert "read 2 image(s)" in body and "    - nested point" in body
    assert t.json()["has_pdf"]  # the scan stays


def test_handwritten_pdf_scan_without_text(client, tmp_path):
    jpg = _tiny_jpeg()
    pdf = tmp_path / "scan.pdf"
    ni.images_to_pdf([jpg], pdf)
    r = client.post("/api/import/handwritten", files=[("files", ("Scan 3.pdf", pdf.read_bytes(), "application/pdf"))])
    assert r.status_code == 201, r.text
    assert r.json()["title"] == "Scan 3" and r.json()["has_pdf"]
    bad = client.post("/api/import/handwritten", files=[("files", ("x.png", b"\x89PNG\r\n\x1a\n...", "image/png"))])
    assert bad.status_code == 400


def test_a_scan_made_to_stall_the_app_is_refused_and_a_huge_page_is_drawn_small(client, tmp_path, monkeypatch):
    """A PDF whose text could not be read within the limits was taken for a scan with no text: opening the note then drew
    it in the app itself, with no limit (a 1 MB file took 2 GB and three minutes). A page said to be a mile wide was drawn at
    half its size, whatever that came to."""
    import pypdfium2 as pdfium

    from research_brain import pdftext
    wide = pdfium.PdfDocument.new()
    wide.new_page(14_400, 14_400).close()
    wide.save(tmp_path / "wide.pdf")
    n = client.post("/api/import/handwritten", files=[("files", ("wide.pdf", (tmp_path / "wide.pdf").read_bytes(), "application/pdf"))]).json()
    png = client.get(f"/api/notes/{n['id']}/scan/1.png").content
    assert max(int.from_bytes(png[16:20], "big"), int.from_bytes(png[20:24], "big")) == 1400

    stall = tmp_path / "stall.py"
    stall.write_text("import time\ntime.sleep(60)\n")
    monkeypatch.setattr(pdftext, "__file__", str(stall))
    monkeypatch.setattr(pdftext, "TIMEOUT", 0.5)
    before = len(client.get("/api/graph").json()["nodes"])
    r = client.post("/api/import/handwritten", files=[("files", ("x.pdf", (tmp_path / "wide.pdf").read_bytes(), "application/pdf"))])
    assert r.status_code == 400 and "more time or memory" in r.json()["detail"]
    assert len(client.get("/api/graph").json()["nodes"]) == before


def test_every_picture_of_a_page_is_drawn_within_the_limits(client, tmp_path, monkeypatch):
    """A scan's page, a page of a PDF attached to a chat and a paper's page for the AI were drawn in the app itself: a PDF
    made for it could hold the whole app up. A page that takes too long is now a page that can't be shown."""
    import pypdfium2 as pdfium

    from research_brain import chatfiles, pdftext, pdfvision, slides_paperfig
    doc = pdfium.PdfDocument.new()
    for _ in range(3):
        doc.new_page(300, 400).close()
    doc.save(tmp_path / "x.pdf")
    raw = (tmp_path / "x.pdf").read_bytes()
    n = client.post("/api/import/handwritten", files=[("files", ("x.pdf", raw, "application/pdf"))]).json()
    page = f"/api/notes/{n['id']}/scan/"
    assert client.get(page + "3.png").content[:4] == b"\x89PNG" and client.get(page + "4.png").status_code == 404
    assert len(ni.pdf_pages_png(tmp_path / "x.pdf")) == 3 and len(ni.pdf_pages_png(tmp_path / "x.pdf", 2)) == 2

    def ways():
        return (client.get(page + "1.png").content[:4], chatfiles._render_page({"pdf": raw}, 0), pdfvision.render(tmp_path / "x.pdf", 0))
    assert all(w and w[:4] == b"\x89PNG" for w in ways())
    stall = tmp_path / "stall.py"
    stall.write_text("import time\ntime.sleep(60)\n")
    monkeypatch.setattr(slides_paperfig, "__file__", str(stall))
    monkeypatch.setattr(pdftext, "TIMEOUT", 0.5)
    os.utime(tmp_path / "x.pdf", (1, 1))  # (another file to the pictures kept on disk)
    assert client.get(page + "1.png").status_code == 400
    assert chatfiles._render_page({"pdf": raw}, 0) is None
    with pytest.raises(pdftext.PdfError, match="took longer"):
        pdfvision.render(tmp_path / "x.pdf", 0)


def test_transcribe_refuses_without_scan(client):
    nid = client.post("/api/notes", json={"type": "note", "title": "t"}).json()["id"]
    assert client.post(f"/api/notes/{nid}/transcribe").status_code == 400


def test_transcribe_with_a_backend_that_cant_read_images(client, srv, monkeypatch):
    class NoEyes:
        name = "Some CLI"
        id = "x"
        reads_images = False
    jpg = _tiny_jpeg()
    nid = client.post("/api/import/handwritten", files=[("files", ("a.jpg", jpg, "image/jpeg"))]).json()["id"]
    monkeypatch.setattr(srv, "_ai_agent", lambda: NoEyes())
    r = client.post(f"/api/notes/{nid}/transcribe", json={"send_private": True})
    assert r.status_code == 400 and "can't read images" in r.json()["detail"]


def test_writing_out_a_scan_goes_the_way_of_every_send(client, srv, monkeypatch):
    """You said yes to this note's pages and its title: they go, logged with the size of the text (never the bytes of
    the pictures). Text of another private note is still refused, and the plan's buffer holds it back like any send."""
    from research_brain import planlimits

    class Eyes:
        name, id, kind, reads_images = "Some CLI", "eyes", "cli", True
        sent: list = []

        def ask_images(self, prompt, images, system="", **kw):
            self.sent.append(prompt)
            return "- written out"
    monkeypatch.setattr(srv, "_ai_agent", lambda: Eyes())
    log = lambda: [e for e in client.get("/api/privacy/log").json()["entries"] if e["purpose"] == "transcribe"]  # noqa: E731

    def scan(title):
        r = client.post("/api/import/handwritten", files=[("files", ("a.jpg", _tiny_jpeg(), "image/jpeg"))], data={"title": title})
        return r.json()["id"]

    def write_out(nid):
        return client.post(f"/api/notes/{nid}/transcribe", json={"send_private": True})

    nid = scan("Lab notebook")
    assert write_out(nid).status_code == 200 and "Lab notebook" in Eyes.sent[-1]
    entry, = log()
    assert entry["items"] == entry["private_items"] == [nid] and entry["chars"] == len(Eyes.sent[-1])
    assert entry["pictures"] == 1

    words = ("cathode erosion plume divergence measured argon krypton magnet coil anode sputter yield channel wall "
             "breathing oscillation probe sweep ionization thermal")
    own = scan(words)  # its own title, long enough for the check to know it: the pages go, by your consent
    assert write_out(own).status_code == 200
    copied = "secret " + words.replace("argon", "xenon")
    client.post("/api/notes", json={"type": "note", "title": "Another note", "body": copied})
    n = len(Eyes.sent)
    r = write_out(scan(copied))
    assert r.status_code == 403 and "nothing was sent" in r.json()["detail"], r.text
    assert len(Eyes.sent) == n and len(log()) == 2

    monkeypatch.setattr(planlimits, "check", lambda provider: {"code": "usage_buffer", "message": "nearly used up"})
    r = write_out(nid)
    assert r.status_code == 409 and r.json()["code"] == "usage_buffer"
    assert len(Eyes.sent) == n and len(log()) == 2


def test_note_image_upload_and_serving(client):
    png = b"\x89PNG\r\n\x1a\n" + b"\x00" * 40
    r = client.post("/api/notes/image?name=Figure 2.png", content=png, headers={"Content-Type": "image/png"})
    assert r.status_code == 201, r.text
    out = r.json()
    assert out["url"].startswith("/attachments/figure-2-") and out["markdown"] == f"![Figure 2]({out['url']})"
    g = client.get(out["url"])
    assert g.status_code == 200 and g.content == png
    svg = client.post("/api/notes/image", content=b"<svg onload=alert(1)>", headers={"Content-Type": "image/png"})
    assert svg.status_code == 415
    wrong = client.post("/api/notes/image", content=png, headers={"Content-Type": "text/plain"})
    assert wrong.status_code in (400, 415)


def test_a_picture_over_the_limit_is_refused_twice(client, monkeypatch):
    """25 MB at most: refused by its stated size before it is read, and by its real size where it is saved."""
    from research_brain import security, webapp_api
    assert security.RAW_BODY_PATHS["/api/notes/image"][2] == 25 and webapp_api.MAX_PHOTO == 25 << 20
    png = b"\x89PNG\r\n\x1a\n" + b"\x00" * (1 << 20)
    monkeypatch.setenv("RB_MAX_PHOTO_MB", "1")
    r = client.post("/api/notes/image", content=png, headers={"Content-Type": "image/png"})
    assert r.status_code == 413
    monkeypatch.delenv("RB_MAX_PHOTO_MB")
    monkeypatch.setattr(webapp_api, "MAX_PHOTO", 1 << 20)
    r = client.post("/api/notes/image", content=png, headers={"Content-Type": "image/png"})
    assert r.status_code == 413 and r.json()["detail"] == "The image is too large"


def test_the_pages_of_one_pdf_are_drawn_together(tmp_path, monkeypatch):
    """Twenty pages took twenty processes, each opening the file again. One draws them all, hands over what it has when
    half its time is up and the next goes on from there; a page that can't be drawn takes no other with it."""
    import pypdfium2 as pdfium

    from research_brain import chatfiles, pdftext, slides_paperfig
    doc = pdfium.PdfDocument.new()
    for i in range(6):
        doc.new_page(300 + i, 400).close()
    doc.save(tmp_path / "x.pdf")
    raw = (tmp_path / "x.pdf").read_bytes()
    started, real = [], pdftext.run_limited
    monkeypatch.setattr(pdftext, "run_limited", lambda *a, **k: started.append(a[1]) or real(*a, **k))
    pages = ni.pdf_pages_png(tmp_path / "x.pdf")
    assert len(pages) == 6 and len(set(pages)) == 6 and len(started) == 1
    assert pages[4] == ni.pdf_page_png(tmp_path / "x.pdf", 4, 1600) and len(started) == 2
    out = chatfiles.render_images([{"name": "x.pdf", "pdf": raw, "pages": 6}], "what is this?", room=5)
    assert len(out["images"]) == 5 and len(started) == 3
    # its time is up after each page: another goes on
    started.clear()
    monkeypatch.setattr(pdftext, "TIMEOUT", 60)
    monkeypatch.setattr(slides_paperfig, "ENOUGH", 0.0)
    assert ni.pdf_pages_png(tmp_path / "x.pdf") == pages and len(started) == 6
    monkeypatch.undo()
    # one page can't be drawn: a chat shows the others, a transcription says so instead of leaving it out
    draw = slides_paperfig._layout_mod().crop_png
    fake = type("L", (), {"open_pdf": staticmethod(slides_paperfig._layout_mod().open_pdf),
                          "crop_png": staticmethod(lambda page, *a, **k: 1 / 0 if page.get_size()[0] == 302 else draw(page, *a, **k))})
    monkeypatch.setattr(slides_paperfig, "_layout_mod", lambda: fake)
    monkeypatch.setenv("RB_PDF_INPROCESS", "1")
    out = chatfiles.render_images([{"name": "x.pdf", "pdf": raw, "pages": 6}], "what is this?", room=6)
    assert [v["page"] for v in out["views"]] == [1, 2, 4, 5, 6]
    with pytest.raises(pdftext.PdfError):
        ni.pdf_pages_png(tmp_path / "x.pdf")


def test_what_a_zip_holds_besides_notes_is_counted(monkeypatch):
    """Pictures, PDFs and paths that lead out of the zip were left out without a word. They are counted, by kind, in a
    line each; the system's own hidden files are not yours to miss."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("Notes/a.md", "A")
        for i in range(300):
            z.writestr(f"Notes/pic{i}.png", "x")
        z.writestr("paper.PDF", "x")
        z.writestr("LICENSE", "x")
        z.writestr("../out.md", "x")
        z.writestr("Notes/../../two.md", "x")
        z.writestr("__MACOSX/Notes/._a.md", "x")
        z.writestr(".DS_Store", "x")
    notes, skipped = ni.notes_from_file("v.zip", buf.getvalue())
    assert [n["name"] for n in notes] == ["Notes/a.md"]
    assert skipped == [
        {"name": "Notes/pic0.png and 301 more", "why": "not a kind of file research brain reads as notes", "count": 302},
        {"name": "../out.md and 1 more", "why": "its path leads out of the zip", "count": 2}]
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("one.png", "x")
    assert ni.notes_from_file("v.zip", buf.getvalue()) == ([], [
        {"name": "one.png", "why": "not a kind of file research brain reads as notes", "count": 1}])
