"""Your own PowerPoint template (Settings > Creations > Slide template): a .potx is accepted as well as a .pptx,
templates can be renamed, and a default template beats the Style preset (app/looks.py) for every deck."""
from __future__ import annotations

import io
import zipfile

import pytest

pytest.importorskip("pptx")
from pptx import Presentation  # noqa: E402

from test_agents import FakeBackend, data_dir, registry  # noqa: E402,F401  (fixtures)
from test_slides import OUTLINE, _template  # noqa: E402
from rb_app import load_server  # noqa: E402


def _as_potx(raw: bytes) -> bytes:
    """A .pptx saved as a PowerPoint template: the main part's content type is the template one."""
    from research_brain import slides as S
    zin = zipfile.ZipFile(io.BytesIO(raw))
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zout:
        for item in zin.infolist():
            data = zin.read(item.filename)
            if item.filename == "[Content_Types].xml":
                data = data.replace(S.PPTX_MAIN, S.POTX_MAIN)
            zout.writestr(item, data)
    return out.getvalue()


def test_a_potx_becomes_a_template_python_pptx_can_open(data_dir):
    from research_brain import slides as S
    potx = _as_potx(_template())
    with pytest.raises(Exception):
        Presentation(io.BytesIO(potx))  # what used to happen: python-pptx refuses a template
    fixed = S.potx_to_pptx(potx)
    prs = Presentation(io.BytesIO(fixed))
    assert len(prs.slide_layouts) > 3
    assert S.potx_to_pptx(_template()) == _template() or Presentation(io.BytesIO(S.potx_to_pptx(_template())))
    assert S.potx_to_pptx(b"not a zip") == b"not a zip"
    t = S.add_template("Group look.potx", potx)
    assert t["name"] == "Group look" and S.default_id() == t["id"]


def test_no_macro_comes_along_and_a_template_with_no_masters_is_refused(data_dir):
    """The macro part was known by its usual file name: under another, or in a file called an ordinary .pptx, it was copied
    into every deck made. A file whose masters are missing ended in a server error, and stayed among the templates."""
    from research_brain import slides as S
    plain = io.BytesIO()
    Presentation().save(plain)

    def made(change, *extra):
        out = io.BytesIO()
        with zipfile.ZipFile(plain) as z, zipfile.ZipFile(out, "w") as to:
            for n in z.namelist():
                data = change(n, z.read(n))
                if data is not None:
                    to.writestr(n, data)
            for n, data in extra:
                to.writestr(n, data)
        return out.getvalue()

    for part, close in (("vbaProject.bin", b"/>"), ("notes.bin", b"></Relationship>")):
        for kind in (b"ms-powerpoint.presentation.macroEnabled.main+xml", b"openxmlformats-officedocument.presentationml.presentation.main+xml"):
            def change(n, data):
                if n == "[Content_Types].xml":
                    return data.replace(b"openxmlformats-officedocument.presentationml.presentation.main+xml", kind)
                if n == "ppt/_rels/presentation.xml.rels":
                    rel = b'<Relationship Id="rId98" Type="http://schemas.microsoft.com/office/2006/relationships/vbaProject" Target="%s"' % part.encode()
                    return data.replace(b"</Relationships>", rel + close + b"</Relationships>")
                return data
            t = S.add_template("macros.pptm", made(change, (f"ppt/{part}", b"MACRO")))
            data, _ = S.export({"title": "T", "slides": [{"layout": "title", "title": "Hi"}]}, t["id"], {})
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                assert not any(b"MACRO" in z.read(n) or b"vbaProject" in z.read(n) for n in z.namelist() if n.endswith((".rels", ".bin")))
    before = S.list_templates()
    with pytest.raises(S.OutlineError, match="couldn't be read"):
        S.add_template("empty.pptx", made(lambda n, data: None if "slideMaster" in n else data))
    assert S.list_templates() == before


def test_a_template_that_points_outside_itself_reads_and_calls_nothing(data_dir, tmp_path):
    """An XML entity naming a file or an address, entities that multiply, and a picture linked to an address."""
    import socket

    from research_brain import slides as S
    secret = tmp_path / "secret.txt"
    secret.write_text("PRIVATE")
    listen = socket.socket()
    listen.bind(("127.0.0.1", 0))
    listen.listen(5)
    listen.settimeout(0.3)
    url = b"http://127.0.0.1:%d/x" % listen.getsockname()[1]
    many = b"".join(b'<!ENTITY %c "%s">' % (98 + i, b"&%c;" % (97 + i) * 10) for i in range(9))
    kinds = {"file": (b'<!ENTITY x SYSTEM "' + secret.as_uri().encode() + b'">', b"&x;"), "address": (b'<!ENTITY x SYSTEM "' + url + b'">', b"&x;"),
             "many": (b'<!ENTITY a "aaaaaaaaaa">' + many, b"&j;")}
    plain = io.BytesIO()
    Presentation().save(plain)
    for part in ("ppt/slideMasters/slideMaster1.xml", "ppt/theme/theme1.xml", "ppt/presentation.xml", "[Content_Types].xml", "linked"):
        for entity, use in kinds.values():
            out = io.BytesIO()
            with zipfile.ZipFile(plain) as z, zipfile.ZipFile(out, "w") as to:
                for n in z.namelist():
                    data = z.read(n)
                    if n == part:
                        i = data.find(b"?>") + 2
                        data = data[:i] + b"<!DOCTYPE a [" + entity + b"]>" + data[i:].replace(b' name="', b' name="' + use, 1)
                    elif part == "linked" and n == "ppt/slideMasters/_rels/slideMaster1.xml.rels":
                        data = data.replace(b"</Relationships>", b'<Relationship Id="rId99" TargetMode="External" Target="' + url + b'" Type="http://'
                                            b'schemas.openxmlformats.org/officeDocument/2006/relationships/image"/></Relationships>')
                    to.writestr(n, data)
            try:
                t = S.add_template("odd.pptx", out.getvalue())
                data, _ = S.export({"title": "T", "slides": [{"layout": "title", "title": "Hi"}]}, t["id"], {})
            except S.OutlineError:
                continue
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                assert not any(b"PRIVATE" in z.read(n) for n in z.namelist()) and sum(i.file_size for i in z.infolist()) < 5_000_000, part
    with pytest.raises(TimeoutError):
        listen.accept()
    listen.close()


def test_rename_a_template(data_dir):
    from research_brain import slides as S
    t = S.add_template("Lab.pptx", _template())
    assert S.rename_template(t["id"], "  Lab   2026  ")["name"] == "Lab 2026"
    assert [x["name"] for x in S.list_templates()["templates"]] == ["Lab 2026"]
    with pytest.raises(S.OutlineError):
        S.rename_template(t["id"], "   ")
    with pytest.raises(KeyError):
        S.rename_template("nope", "x")


def test_a_names_file_that_cannot_be_opened_is_not_written_over(data_dir, monkeypatch):
    """On Windows a file being saved this instant refuses to open for a moment. A rename that met that used to read
    "no names yet" and save its one name over everyone else's; listing showed the file name. Now the read is the
    patient one (fsio.read_text), and a save that still can't read fails instead of wiping."""
    from research_brain import fsio, slides as S
    a = S.add_template("Lab.pptx", _template())
    b = S.add_template("Group.pptx", _template())
    S.rename_template(a["id"], "Lab 2026")
    real = fsio.read_text

    def locked(path, *args, **kw):
        if str(path).endswith("names.json"):
            raise PermissionError(13, "The process cannot access the file because it is being used by another process")
        return real(path, *args, **kw)
    monkeypatch.setattr(fsio, "read_text", locked)
    with pytest.raises(PermissionError):
        S.rename_template(b["id"], "Group look")
    assert {t["id"]: t["name"] for t in S.list_templates()["templates"]} == {a["id"]: a["id"], b["id"]: b["id"]}
    monkeypatch.setattr(fsio, "read_text", real)
    assert {t["id"]: t["name"] for t in S.list_templates()["templates"]} == {a["id"]: "Lab 2026", b["id"]: "Group"}


@pytest.fixture()
def server(tmp_path, monkeypatch, data_dir):
    srv = load_server(monkeypatch, tmp_path, fake_claude=False, RB_MEMORY_WATCH="0", RB_WATCH="0")
    from fastapi.testclient import TestClient
    with TestClient(srv.app) as c:
        yield srv, c


def test_endpoints_potx_rename_and_the_template_beats_the_style(server):
    from research_brain import paths
    _srv, c = server
    r = c.post("/api/slides/templates", files={"file": ("Group.potx", _as_potx(_template()), "application/octet-stream")})
    assert r.status_code == 200, r.text
    tid = r.json()["id"]
    assert c.post("/api/slides/templates", files={"file": ("Group.key", b"PK..", "application/octet-stream")}).status_code == 400
    r = c.put(f"/api/slides/templates/{tid}/name", json={"name": "Group meeting look"})
    assert r.status_code == 200 and r.json()["name"] == "Group meeting look"
    assert c.get("/api/slides/templates").json()["templates"][0]["name"] == "Group meeting look"
    assert c.put("/api/slides/templates/nope/name", json={"name": "x"}).status_code == 404
    assert c.put(f"/api/slides/templates/{tid}/name", json={"name": " "}).status_code == 400
    # your default template is what every deck uses, whatever the Style preset (and the deck's own look) says
    for look in ("presentation", "paper", "minimal", "expressive"):
        paths.save_settings({"look": look})
        d = c.post("/api/slides/preview", json={"outline": {**OUTLINE, "look": look}}).json()
        assert d["theme"]["mode"] == "template" and d["theme"]["template"] == tid, (look, d["theme"].get("template"))
        r = c.post("/api/slides/export", json={"outline": {**OUTLINE, "look": look}})
        prs = Presentation(io.BytesIO(c.get(r.json()["url"]).content))
        bg = prs.slide_layouts[0].background.fill.fore_color.rgb
        assert str(bg) == "122B4A", look  # the template's dark blue title background
    # built-in again: the Style chooses
    c.put("/api/slides/templates/default", json={"id": ""})
    paths.save_settings({"look": "paper"})
    d = c.post("/api/slides/preview", json={"outline": OUTLINE}).json()
    assert d["theme"]["mode"] == "theme" and d["theme"]["key"] == "nature"


def test_auto_is_the_styles_theme_even_with_a_default_template(data_dir):
    from research_brain import paths
    from research_brain import slides as S
    S.add_template("Lab.pptx", _template())
    paths.save_settings({"look": "paper"})
    assert S.resolve("", OUTLINE)[0] == "template"
    assert S.resolve("@auto", OUTLINE) == ("theme", "nature")
