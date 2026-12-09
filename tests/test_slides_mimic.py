"""Mimic an old slide deck (app/slides_mimic.py): what is read from it by code, what the AI is told (its structure,
never its words), and that nothing of the old deck's text ends up in the new file. The old deck is built in code
(tests/slides_mimic_fixture.py) with a canary word in every text."""
from __future__ import annotations

import io
import zipfile

import pytest

pytest.importorskip("pptx")
from pptx import Presentation  # noqa: E402

from test_agents import data_dir  # noqa: E402,F401  (fixture)
import slides_mimic_fixture as F  # noqa: E402


def _add(mimic: bool = True, **kw) -> dict:
    from app import slides as S
    return S.add_template(f"{F.FILE_CANARY} status.pptx", F.build(**kw), mimic=mimic)


# ---------------------------------------------------------------- the new file says nothing of the old one
def test_the_fixture_holds_the_canary_where_powerpoint_keeps_text():
    raw = F.build()
    for part in ("docProps/core.xml", "docProps/app.xml", "ppt/presentation.xml", "ppt/slides/slide1.xml",
                 "ppt/notesSlides/notesSlide1.xml"):
        assert part in F.parts_with(raw, F.CANARY), part
    assert "docProps/thumbnail.jpeg" in zipfile.ZipFile(io.BytesIO(raw)).namelist()


def test_a_deck_from_a_template_keeps_no_title_slide_titles_or_thumbnail_of_the_old_file(data_dir):
    from app import slides as S
    t = S.add_template("Old.pptx", F.build())
    raw, _name = S.export(dict(F.NEW), t["id"])
    assert F.parts_with(raw, F.CANARY) == []
    assert F.parts_with(raw, F.YEAR) == []
    names = zipfile.ZipFile(io.BytesIO(raw)).namelist()
    assert not [n for n in names if "thumbnail" in n.lower()]
    prs = Presentation(io.BytesIO(raw))
    cp = prs.core_properties
    assert cp.title == "Thruster campaign status" and cp.author == "" and cp.last_modified_by == ""
    app_xml = zipfile.ZipFile(io.BytesIO(raw)).read("docProps/app.xml").decode()
    assert "TitlesOfParts" not in app_xml and "Company" not in app_xml
    assert "sectionLst" not in zipfile.ZipFile(io.BytesIO(raw)).read("ppt/presentation.xml").decode()
    assert len(prs.slides) >= len(F.NEW["slides"])  # and it still opens, with the new slides
