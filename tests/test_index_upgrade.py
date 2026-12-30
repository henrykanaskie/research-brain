"""The index of an earlier version (src/research_brain/meta.py) is made new from its rows: of a note that can't be read just
now they are all that is known, its lock too. It was deleted, and from the second start on such a note's words could be sent."""
from __future__ import annotations

import json
import shutil
import sqlite3

import pytest

from research_brain import privacy
from research_brain.store import Store

WORDS = "The merger happens in March and nobody may know of it because the lawyers still argue over the patents of the pump."


def _older(index, how):
    """As 3.1.0 left it (no word of zotero_note), or the version after it."""
    c = sqlite3.connect(index, isolation_level=None)
    c.execute("DROP TABLE notes_fts")
    c.execute("CREATE VIRTUAL TABLE notes_fts USING fts5(title, summary, body, quote, abstract, tags, authors)")
    if how == "3.1.0":
        for rid, data in c.execute("SELECT rid, data FROM notes").fetchall():
            d = json.loads(data)
            d.pop("zotero_note")
            c.execute("UPDATE notes SET data = ? WHERE rid = ?", (json.dumps(d), rid))
        c.execute("UPDATE info SET v = 'other fields' WHERE k = 'fields'")
    c.execute("PRAGMA user_version = 1")
    c.close()


def _refused(text):
    try:
        privacy.guard_prompt(text, "claude")
    except privacy.PrivacyError:
        return True
    return False


@pytest.fixture()
def library(tmp_path, monkeypatch):
    monkeypatch.setenv("RB_DOCUMENTS_DIR", str(tmp_path / "docs"))

    def start():
        s = Store(tmp_path / "vault")
        privacy.configure(s)
        return s
    s = start()
    for i in range(4):
        s.create({"type": "note", "title": f"Note {i}", "body": "plain words here"})
    q = s.create({"type": "question", "title": "A question", "body": WORDS})
    assert _refused(WORDS)
    s.meta._close()
    return start, s, q["id"]


@pytest.mark.parametrize("how", ["3.1.0", "the next one"])
def test_a_folder_that_is_away_at_the_first_start_of_a_new_version_is_missed_at_the_second_too(library, tmp_path, how):
    start, s, qid = library
    folder = s.note_path(qid).parent
    _older(s.meta.path, how)
    shutil.move(folder, tmp_path / "away")
    for _ in range(3):
        s = start()
        assert s.layout.gone and qid in s.meta.notes and _refused(WORDS)
        s.meta._close()
    shutil.move(tmp_path / "away", folder)
    s = start()
    assert not s.layout.gone and s.get(qid)["body"].strip() == WORDS and _refused(WORDS) and not _refused("harmless words")


def test_the_index_made_new_has_every_note_and_word(library):
    start, s, qid = library
    _older(s.meta.path, "3.1.0")
    f = s.note_path("note-1")
    f.write_text(f.read_text(encoding="utf-8").replace("plain words", "zymurgy tables"), encoding="utf-8")
    s = start()
    assert s.meta.rebuilds == 0 and len(s.all()) == 5
    assert [h["id"] for h in s.meta.search("zymurgy")] == ["note-1"] and [h["id"] for h in s.meta.search("lawyers")] == [qid]
    assert {tuple(st) for st in s.meta.stat.values()}.isdisjoint({(-1, -1)})


def test_a_word_with_a_sign_is_looked_for_as_written_and_an_answer_is_found(library):
    start, _s, _qid = library
    s = start()
    a = s.create({"type": "note", "title": "Speed", "body": "Rewrite it in C++ (or C#)."})["id"]
    s.create({"type": "note", "title": "Cats", "body": "About cats and code."})
    b = s.create({"type": "question", "title": "Why?", "answer": "Because of the xylograph."})["id"]
    find = lambda q: [h["id"] for h in s.meta.search(q)]  # noqa: E731
    assert find("C++") == find("(c#)") == [a] and find("xylograph") == [b]
    assert find("cats, code.") == ["cats"] and find("about – cats") == ["cats"]
