"""Undo a deleted note or paper: DELETE /api/notes/{id} gives a token, POST /api/notes/restore brings it back whole
(what Cmd+Z uses, static/undo.js). Before, a deleted note went to the library's .trash with no way back in the app."""
import json

import pytest

from test_api import client, make_pdf  # noqa: F401  (fixture)
from test_papers_folder import home  # noqa: F401  (fixture: a home folder of its own, the computer's Trash recorded)

pytest.importorskip("reportlab")

PHRASE = "Ions enter the sheath at the Bohm speed"


def _paper(client):
    pdf = make_pdf("A study of sheath physics", PHRASE + ".\nThis is a unique body about magnetized presheaths.")
    r = client.post("/api/import/pdf", files={"file": ("sheath.pdf", pdf, "application/pdf")})
    assert r.status_code in (200, 201), r.text
    return r.json()["id"]


def _state(client, server, nid):
    """Everything about a paper that deleting it touches."""
    n = client.get(f"/api/notes/{nid}").json()
    return {
        "note": {k: n.get(k) for k in ("id", "title", "type", "body", "summary", "tags", "links", "created", "updated", "status", "has_pdf")},
        "fragments": sorted((f["id"], f["quote"]) for f in n.get("fragments") or []),
        "regions": sorted(t["slug"] for t in client.get(f"/api/notes/{nid}/regions").json()["topics"]),
        "subsections": sorted(s["name"] for s in client.get("/api/subsections").json() if nid in s["members"]),
        "cards": sorted((c["kind"], c["text"]) for c in client.get(f"/api/papers/{nid}/cards").json().get("cards", [])),
        "pdf": server.store.pdf_path(nid).read_bytes() if server.store.pdf_path(nid).is_file() else None,
        "text": server.store.text_path(nid).read_text(encoding="utf-8") if server.store.text_path(nid).is_file() else None,
        "found": nid in [x["id"] for x in client.get("/api/search", params={"q": "sheath"}).json()],
        "passage": any(p["id"] == nid and "Bohm" in p["text"] for p in server._chunk_index.search(PHRASE, k=5)),
        "opens": server._engagement().get(nid),
        "on_map": nid in [x["id"] for x in client.get("/api/graph").json()["nodes"]],
    }


def _full_paper(client, server):
    """A paper with a PDF, your text, a highlight with its own link, a link from another note, a region, a
    subsection, an idea card and an AI summary."""
    nid = _paper(client)
    assert client.put(f"/api/notes/{nid}", json={"summary": "Sheath entry condition.", "tags": ["sheath"]}).status_code == 200
    other = client.post("/api/notes", json={"type": "note", "title": "Thoughts on sheaths"}).json()["id"]
    third = client.post("/api/notes", json={"type": "note", "title": "Presheath notes"}).json()["id"]
    assert client.post(f"/api/notes/{other}/link", json={"target": nid}).status_code == 200
    frag = client.post("/api/notes", json={"type": "fragment", "parent": nid, "title": "Bohm", "quote": PHRASE, "page": 1})
    assert frag.status_code == 201, frag.text
    fid = frag.json()["id"]
    assert client.post(f"/api/notes/{third}/link", json={"target": fid}).status_code == 200
    slug = client.post("/api/topics", json={"name": "Sheaths", "members": [nid, other]}).json()["slug"]
    client.post("/api/subsections", json={"name": "Bohm criterion", "ids": [nid, other]})
    r = client.post(f"/api/papers/{nid}/cards", json={"kind": "claim", "text": "Ions reach the sound speed at the sheath edge."})
    assert r.status_code == 201, r.text
    assert client.post(f"/api/notes/{nid}/opened").status_code == 200
    from research_brain import ai_summary
    ai_summary.save(server.store.root, nid, "An AI summary of the sheath paper.", agent="test", paper_chars=100, source="pdf")
    return nid, other, third, fid, slug


def test_a_deleted_paper_comes_back_whole(client, home):  # noqa: F811
    from research_brain import ai_summary, server
    nid, other, third, fid, slug = _full_paper(client, server)
    before = _state(client, server, nid)
    assert before["pdf"] and before["text"] and before["found"] and before["passage"] and before["opens"]
    assert before["fragments"] and before["cards"] and before["regions"] == [slug] and before["subsections"] == ["Bohm criterion"]
    assert nid in client.get(f"/api/notes/{other}").json()["links"]

    r = client.delete(f"/api/notes/{nid}")
    assert r.status_code == 200, r.text
    token = r.json()["restore"]["token"]
    assert client.get(f"/api/notes/{nid}").status_code == 404 and client.get(f"/api/notes/{fid}").status_code == 404
    assert nid not in client.get(f"/api/notes/{other}").json()["links"]
    assert fid not in client.get(f"/api/notes/{third}").json()["links"]
    assert not server.store.pdf_path(nid).exists() and ai_summary.load(server.store.root, nid) is None
    assert not any(p["id"] == nid for p in server._chunk_index.search(PHRASE, k=5))

    r = client.post("/api/notes/restore", json={"token": token})
    assert r.status_code == 201, r.text
    assert r.json() == {"id": nid, "title": before["note"]["title"], "type": "paper", "has_pdf": True, "fragments": 1, "missing": []}
    after = _state(client, server, nid)
    assert after == before  # the same id, text, times, PDF, read text, highlight, region, subsection, cards; found by search again
    assert nid in client.get(f"/api/notes/{other}").json()["links"]   # the link another note had to it
    assert fid in client.get(f"/api/notes/{third}").json()["links"]   # and the one to its highlight
    assert (ai_summary.load(server.store.root, nid) or {}).get("text") == "An AI summary of the sheath paper."
    assert not (server.store.trash_dir / token).exists()  # nothing left behind in the trash for it
    assert not list(server.store.trash_dir.glob(f"{nid}-cards-*.json")) and not list(server.store.trash_dir.glob(f"{fid}-*"))
    # used once: the same token again finds nothing
    assert client.post("/api/notes/restore", json={"token": token}).status_code == 404


def test_tokens_that_cannot_be_used_are_refused(client, home):  # noqa: F811
    from research_brain import server
    for bad in ("", "..", "../x", "a/b", "a b"):
        assert client.post("/api/notes/restore", json={"token": bad}).status_code == 400, bad
    assert client.post("/api/notes/restore", json={"token": "no-such-note-20260101-000000"}).status_code == 404
    # a note with that id exists again: nothing is overwritten
    a = client.post("/api/notes", json={"type": "note", "title": "Sheath ideas", "body": "first"}).json()["id"]
    token = client.delete(f"/api/notes/{a}").json()["restore"]["token"]
    b = client.post("/api/notes", json={"type": "note", "title": "Sheath ideas", "body": "second"}).json()["id"]
    assert b == a
    r = client.post("/api/notes/restore", json={"token": token})
    assert r.status_code == 409 and "exists again" in r.json()["detail"]
    assert client.get(f"/api/notes/{a}").json()["body"] == "second"
    # a file whose properties can't be read comes back as it is, byte for byte (saving it would erase them)
    c = client.post("/api/notes", json={"type": "note", "title": "Broken by hand"}).json()["id"]
    t2 = client.delete(f"/api/notes/{c}").json()["restore"]["token"]
    md = server.store.trash_dir / t2 / f"{c}.md"
    md.write_text(md.read_text(encoding="utf-8").replace("title:", "title: [unclosed\nx:", 1), encoding="utf-8")
    as_it_was = md.read_bytes()
    assert client.post("/api/notes/restore", json={"token": t2}).status_code == 201
    assert server.store.note_path(c).read_bytes() == as_it_was and not md.exists()
    # once that one is gone too, the first comes back
    client.delete(f"/api/notes/{a}")
    assert client.post("/api/notes/restore", json={"token": token}).status_code == 201
    assert client.get(f"/api/notes/{a}").json()["body"] == "first"


def test_a_kept_pdf_comes_back_and_one_sent_to_the_trash_cannot(client, home):  # noqa: F811
    from research_brain import server
    h, trashed = home
    # "Keep the PDF": it went to Removed from library, and comes back to the papers folder with the paper
    nid = _paper(client)
    pdf = server.store.pdf_path(nid).read_bytes()
    r = client.delete(f"/api/notes/{nid}?pdf=keep").json()
    assert r["pdf"] == "kept" and r["restore"]["token"]
    kept = server.store.pdf_dir / "Removed from library" / f"{nid}.pdf"
    assert kept.is_file()
    out = client.post("/api/notes/restore", json={"token": r["restore"]["token"]})
    assert out.status_code == 201 and out.json()["has_pdf"] is True and out.json()["missing"] == []
    assert server.store.pdf_path(nid).read_bytes() == pdf and not kept.exists()
    assert server.store.text_path(nid).is_file()
    # the kept PDF was moved away by hand meanwhile: the paper still comes back, and the answer says what is missing
    r = client.delete(f"/api/notes/{nid}?pdf=keep").json()
    kept.unlink()
    out = client.post("/api/notes/restore", json={"token": r["restore"]["token"]}).json()
    assert out["missing"] == ["pdf"] and out["has_pdf"] is False
    assert client.get(f"/api/notes/{nid}").status_code == 200
    # "Delete the PDF too": the computer's Trash is not the app's to take from, so there is no token
    client.delete(f"/api/notes/{nid}")
    nid = _paper(client)
    r = client.delete(f"/api/notes/{nid}?pdf=trash").json()
    assert r["pdf"] == "trash" and "restore" not in r and trashed


def test_a_highlights_token_restores_the_highlight(client, home):  # noqa: F811
    nid = _paper(client)
    fid = client.post("/api/notes", json={"type": "fragment", "parent": nid, "title": "Bohm", "quote": PHRASE, "page": 1}).json()["id"]
    token = client.delete(f"/api/notes/{fid}").json()["restore"]["token"]
    assert client.get(f"/api/notes/{fid}").status_code == 404
    assert client.post("/api/notes/restore", json={"token": token}).status_code == 201
    assert client.get(f"/api/notes/{fid}").json()["quote"] == PHRASE
    # its paper deleted too: the highlight alone can't come back, the paper's own token brings both
    t1 = client.delete(f"/api/notes/{fid}").json()["restore"]["token"]
    t2 = client.delete(f"/api/notes/{nid}").json()["restore"]["token"]
    assert client.post("/api/notes/restore", json={"token": t1}).status_code == 409
    assert client.post("/api/notes/restore", json={"token": t2}).status_code == 201
    assert client.post("/api/notes/restore", json={"token": t1}).status_code == 201


def test_the_notes_own_file_and_what_stays_beside_it_are_as_before(client, home):  # noqa: F811
    """The file on disk is the same bytes after a restore, a paper's figure list (kept beside its text, in the trash
    folder with the rest while the paper is deleted) is back and the earlier versions of its text are still there,
    and a region or subsection that lost it in the meantime has it again."""
    from research_brain import server, versions
    nid, other, third, fid, slug = _full_paper(client, server)
    assert client.put(f"/api/notes/{nid}", json={"body": "A first thought."}).status_code == 200
    assert client.put(f"/api/notes/{nid}", json={"body": "A second thought."}).status_code == 200
    figs = server.store.text_path(nid).with_name(f"{nid}.figs.json")
    figs.write_text('{"figures": []}', encoding="utf-8")
    path = server.store.note_path(nid)
    raw, frag_raw = path.read_bytes(), server.store.note_path(fid).read_bytes()
    kept = len(versions.listing(server.store, nid))
    main = client.put(f"/api/notes/{nid}/main-region", json={"slug": slug})
    assert main.status_code == 200
    raw = path.read_bytes()

    token = client.delete(f"/api/notes/{nid}").json()["restore"]["token"]
    # nothing of the paper stays beside the other papers' text: its figure list is in the trash folder too
    assert not figs.exists() and not list(figs.parent.glob(f"{nid}.*"))
    assert (server.store.trash_dir / token / figs.name).read_text(encoding="utf-8") == '{"figures": []}'
    # while it is in the trash its region and its subsection drop it (a clean-up, an edit by hand)
    from research_brain import subsections, topics
    topics._write(server.store, {**topics.get_topic(server.store, slug), "members": [other]})
    for s in subsections.load(server.store):
        subsections.remove(server.store, s["id"], [nid])
    assert client.post("/api/notes/restore", json={"token": token}).status_code == 201
    assert server.store.note_path(nid) == path and path.read_bytes() == raw
    assert server.store.note_path(fid).read_bytes() == frag_raw
    assert figs.read_text(encoding="utf-8") == '{"figures": []}' and not (server.store.trash_dir / token / figs.name).exists()
    assert client.get(f"/api/notes/{nid}/regions").json() == {"id": nid, "topics": [{"slug": slug, "name": "Sheaths"}], "main_region": slug}
    assert [s["name"] for s in client.get("/api/subsections").json() if nid in s["members"]] == ["Bohm criterion"]
    assert len(versions.listing(server.store, nid)) == kept and kept >= 1


def test_a_question_comes_back_with_its_evidence(client, home):  # noqa: F811
    from research_brain import questions, server
    r = client.post("/api/notes", json={"type": "question", "title": "Does the Bohm criterion hold in a magnetized sheath?"})
    assert r.status_code == 201, r.text
    qid = r.json()["id"]
    ev = questions._path(server.store, qid)
    ev.parent.mkdir(parents=True, exist_ok=True)
    ev.write_text('{"items": [], "kept": ["x"]}', encoding="utf-8")
    token = client.delete(f"/api/notes/{qid}").json()["restore"]["token"]
    assert not ev.exists() and list(server.store.trash_dir.glob(f"question-evidence-{qid}-*.json"))
    assert client.post("/api/notes/restore", json={"token": token}).status_code == 201
    assert ev.read_text(encoding="utf-8") == '{"items": [], "kept": ["x"]}'
    assert not list(server.store.trash_dir.glob(f"question-evidence-{qid}-*.json"))


def test_a_token_reaches_nothing_but_its_own_trash_folder(client, home, tmp_path):  # noqa: F811
    """The token is a folder name right inside this library's .trash that Store.delete made for that very note.
    A restore.json that names another note, a folder elsewhere, a linked folder or a PDF outside "Removed from
    library" brings nothing in from there and writes over nothing."""
    import json
    import os
    from research_brain import server
    store = server.store
    a = client.post("/api/notes", json={"type": "note", "title": "Sheath ideas", "body": "mine"}).json()["id"]
    b = client.post("/api/notes", json={"type": "note", "title": "Presheath ideas", "body": "other"}).json()["id"]
    tok_a = client.delete(f"/api/notes/{a}").json()["restore"]["token"]
    post = lambda t: client.post("/api/notes/restore", json={"token": t})  # noqa: E731

    # not a trash folder's name at all
    for bad in ("restore.json", ".", "...", "sheath-ideas", "Sheath-Ideas-20260101-000000", "x" * 300, f"{tok_a}/..",
                f"{tok_a}\\..", "%2e%2e", f"..-{tok_a}", "question-evidence-x-20260101-000000.json"):
        assert post(bad).status_code == 400, bad
    # a folder in the trash the library did not make (no restore.json), and a file where a folder should be
    (store.trash_dir / "made-by-hand-20260101-000000").mkdir()
    (store.trash_dir / "made-by-hand-20260101-000000" / "made-by-hand.md").write_text("---\ntitle: x\n---\n", encoding="utf-8")
    assert post("made-by-hand-20260101-000000").status_code == 404
    (store.trash_dir / "a-file-20260101-000000").write_text("x", encoding="utf-8")
    assert post("a-file-20260101-000000").status_code == 404
    # a link in the trash to a folder elsewhere that looks like a deleted note
    outside = tmp_path / "elsewhere" / "planted-20260101-000000"
    outside.mkdir(parents=True)
    (outside / "planted.md").write_text("---\ntitle: Planted\ntype: note\n---\nfrom outside\n", encoding="utf-8")
    (outside / "restore.json").write_text(json.dumps({"id": "planted"}), encoding="utf-8")
    try:
        os.symlink(outside, store.trash_dir / "planted-20260101-000000", target_is_directory=True)
    except (OSError, NotImplementedError):
        pass  # no links here (Windows without the right): nothing to refuse
    else:
        assert post("planted-20260101-000000").status_code == 404
        assert client.get("/api/notes/planted").status_code == 404 and (outside / "planted.md").is_file()
    # restore.json rewritten to name another note: the folder is not that note's, so nothing happens
    meta = store.trash_dir / tok_a / "restore.json"
    good = meta.read_text(encoding="utf-8")
    for other_id in (b, "../../" + b, "", "no-such", 5):
        meta.write_text(json.dumps({**json.loads(good), "id": other_id}), encoding="utf-8")
        assert post(tok_a).status_code == 404, other_id
    assert client.get(f"/api/notes/{b}").json()["body"] == "other" and client.get(f"/api/notes/{a}").status_code == 404
    meta.write_text("[1, 2]", encoding="utf-8")
    assert post(tok_a).status_code == 404
    # the rest of restore.json pointing elsewhere: a highlight folder, cards, evidence and a kept PDF that are not its own
    stray_pdf = tmp_path / "elsewhere" / f"{a}.pdf"
    stray_pdf.write_bytes(b"%PDF-1.4 not yours")
    (store.trash_dir / f"{b}-cards-20260101-000000.json").write_text("{}", encoding="utf-8")
    meta.write_text(json.dumps({**json.loads(good), "pdf_kept": str(stray_pdf), "cards": f"{b}-cards-20260101-000000.json",
                                "evidence": "../restore.json", "regions": ["../x"], "subsections": ["../x"],
                                "children": [{"id": "../x", "folder": ".."}, {"id": a, "folder": tok_a},
                                             {"id": "made-by-hand", "folder": "made-by-hand-20260101-000000"}, "x"],
                                "links": ["../x", b, 7]}), encoding="utf-8")
    r = post(tok_a)
    assert r.status_code == 201 and r.json()["fragments"] == 0 and r.json()["has_pdf"] is False
    assert client.get(f"/api/notes/{a}").json()["body"] == "mine"
    assert stray_pdf.is_file() and not store.pdf_path(a).exists()
    assert (store.trash_dir / f"{b}-cards-20260101-000000.json").is_file()
    assert (store.trash_dir / "made-by-hand-20260101-000000" / "made-by-hand.md").is_file()
    assert client.get("/api/notes/made-by-hand").status_code == 404


def test_restore_is_behind_the_same_door_as_every_other_request(client, home):  # noqa: F811
    """Another site's page can't bring a deleted note back: the security middleware (app/security.py, unchanged)
    answers before the route does."""
    a = client.post("/api/notes", json={"type": "note", "title": "Sheath ideas"}).json()["id"]
    token = client.delete(f"/api/notes/{a}").json()["restore"]["token"]
    r = client.post("/api/notes/restore", json={"token": token}, headers={"Origin": "https://evil.example"})
    assert r.status_code == 403, r.text
    r = client.post("/api/notes/restore", content='{"token": "%s"}' % token, headers={"Content-Type": "text/plain"})
    assert r.status_code in (403, 415), r.text
    r = client.post("/api/notes/restore", json={"token": token}, headers={"Host": "evil.example"})
    assert r.status_code in (400, 403, 421), r.text
    assert client.get(f"/api/notes/{a}").status_code == 404
    assert client.post("/api/notes/restore", json={"token": token}).status_code == 201


def test_a_paper_whose_pdf_is_a_file_of_yours_comes_back_linked_to_it(client, home, tmp_path):  # noqa: F811
    """A paper from a folder of papers you keep where it is: deleting it leaves the file alone and stops following
    it; Undo makes that file its PDF again (never moved or copied), and the folder's list is as it was."""
    import copy
    import time
    from research_brain import server
    root = tmp_path / "Papers of mine"
    (root / "Sheaths").mkdir(parents=True)
    pdf = make_pdf("Kinetic theory of the plasma sheath", PHRASE + ".")
    (root / "Sheaths" / "kinetic.pdf").write_bytes(pdf)
    (root / "loose.pdf").write_bytes(make_pdf("A loose paper about plasma diagnostics", "Langmuir probes."))
    job = client.post("/api/linked-folders", json={"path": str(root)}).json()["job"]
    for _ in range(400):
        if job["state"] not in ("running", "paused"):
            break
        time.sleep(0.05)
        job = client.get(f"/api/linked-folders/jobs/{job['id']}").json()
    assert job["added"] == 2, job
    links = server.store.links
    by_rel = {p.name: nid for nid, p in links.linked_ids().items()}
    nid = by_rel["kinetic.pdf"]
    before, linked0 = _state(client, server, nid), copy.deepcopy(links.data())
    assert before["note"]["has_pdf"] and before["regions"] and before["text"]

    r = client.delete(f"/api/notes/{nid}?pdf=trash").json()
    assert r["pdf"] == "left" and (root / "Sheaths" / "kinetic.pdf").read_bytes() == pdf
    assert nid not in links.linked_ids() and "Sheaths/kinetic.pdf" in links.ignored(linked0["folders"][0]["id"])
    out = client.post("/api/notes/restore", json={"token": r["restore"]["token"]})
    assert out.status_code == 201 and out.json()["has_pdf"] is True and out.json()["missing"] == []
    assert _state(client, server, nid) == before
    assert links.data() == linked0 and links.path_of(nid).samefile(root / "Sheaths" / "kinetic.pdf")
    assert not (server.store.pdf_dir / f"{nid}.pdf").exists() and (root / "Sheaths" / "kinetic.pdf").read_bytes() == pdf

    # the file was taken away meanwhile: the paper is back without a PDF and says so; the folder still leaves it out
    r = client.delete(f"/api/notes/{nid}").json()
    (root / "Sheaths" / "kinetic.pdf").unlink()
    out = client.post("/api/notes/restore", json={"token": r["restore"]["token"]}).json()
    assert out["missing"] == ["pdf"] and out["has_pdf"] is False and nid not in links.linked_ids()
    # a restore.json that names another file (the other paper's, one outside the folder) links nothing
    r = client.delete(f"/api/notes/{nid}").json()
    meta = server.store.trash_dir / r["restore"]["token"] / "restore.json"
    import json
    info = json.loads(meta.read_text(encoding="utf-8"))
    fid = linked0["folders"][0]["id"]
    for rel in ("loose.pdf", "../outside.pdf", "/etc/hosts", ""):
        meta.write_text(json.dumps({**info, "linked": {"f": fid, "rel": rel, "size": 1}}), encoding="utf-8")
        (tmp_path / "outside.pdf").write_bytes(pdf)
        assert links.relink("some-other-id", fid, rel) is False
    out = client.post("/api/notes/restore", json={"token": r["restore"]["token"]}).json()
    assert out["missing"] == ["pdf"] and nid not in links.linked_ids()
    assert links.linked_ids()[by_rel["loose.pdf"]].samefile(root / "loose.pdf")


def test_a_figure_list_left_behind_by_an_older_delete_does_no_harm(client, home):  # noqa: F811
    """Versions before this one left <id>.figs.json beside the other papers' text when a paper was deleted. Such a
    file stays where it is: a restore of that paper keeps it (and puts nothing over it), deleting the paper again
    takes it to the trash, and a different PDF that gets the same id never uses it (app/slides_paperfig.py checks
    whose figures they are)."""
    from research_brain import pdfitems, server, slides_paperfig
    nid = _paper(client)
    figs = slides_paperfig.sidecar_path(server.store, nid)
    sig = pdfitems.pdf_sig(server.store.pdf_path(nid))
    mine = {"v": slides_paperfig.VERSION, "pdf": sig, "pages": 1, "sizes": [], "figures": [{"page": 1, "n": "1"}], "images": {}}
    figs.write_text(json.dumps(mine), encoding="utf-8")
    assert slides_paperfig._load(server.store, nid)["figures"] == mine["figures"]

    token = client.delete(f"/api/notes/{nid}").json()["restore"]["token"]
    in_trash = server.store.trash_dir / token / figs.name
    # as an older version left it: beside the text, not in the trash folder
    in_trash.replace(figs)
    assert client.post("/api/notes/restore", json={"token": token}).status_code == 201
    assert json.loads(figs.read_text(encoding="utf-8")) == mine and slides_paperfig._load(server.store, nid)["figures"] == mine["figures"]

    # one left behind and one in the trash folder: the one in place is not written over (a restore puts nothing over
    # a file that is there), and the other goes with the trash folder
    token = client.delete(f"/api/notes/{nid}").json()["restore"]["token"]
    in_trash = server.store.trash_dir / token / figs.name
    assert in_trash.is_file() and not figs.exists()
    left = {**mine, "pdf": {"size": 1, "sig": "of another PDF"}, "figures": [{"page": 9, "n": "9"}]}
    figs.write_text(json.dumps(left), encoding="utf-8")
    assert client.post("/api/notes/restore", json={"token": token}).status_code == 201
    assert json.loads(figs.read_text(encoding="utf-8")) == left and not in_trash.exists()
    # it is another PDF's list, so it is not used for this paper (the figures are read from the PDF again when asked)
    assert slides_paperfig._load(server.store, nid) is None
    assert client.get(f"/api/notes/{nid}").json()["has_pdf"] is True


def test_a_paper_comes_back_whole_when_one_of_its_files_is_not_utf8(client, home):  # noqa: F811
    """An old Windows editor saved a highlight: Undo stopped at it, with one of four back and no second try."""
    from research_brain import server
    p = client.post("/api/notes", json={"type": "paper", "title": "Sheath paper"}).json()["id"]
    kids = [client.post("/api/notes", json={"type": "fragment", "parent": p, "title": f"hl {i}", "quote": f"q {i}",
                                            "body": f"remark {i}"}).json()["id"] for i in range(4)]
    f = server.store.note_path(kids[1])
    f.write_bytes(f.read_text(encoding="utf-8").replace("remark 1", "caf\u00e9").encode("cp1252"))
    note = client.post("/api/notes", json={"type": "note", "title": "Old note", "body": "words"}).json()["id"]
    n = server.store.note_path(note)
    n.write_bytes(n.read_text(encoding="utf-8").replace("words", "caf\u00e9").encode("cp1252"))
    for nid, back in ((p, 4), (note, 0), (kids[1], 0)):
        was = server.store.note_path(kids[1] if nid == p else nid).read_bytes()
        token = client.delete(f"/api/notes/{nid}").json()["restore"]["token"]
        r = client.post("/api/notes/restore", json={"token": token})
        assert r.status_code == 201, r.text
        assert r.json().get("fragments", 0) == back
        assert server.store.note_path(kids[1] if nid == p else nid).read_bytes() == was
    assert all(server.store.exists(k) for k in kids) and client.get(f"/api/notes/{kids[1]}").json()["parent"] == p
