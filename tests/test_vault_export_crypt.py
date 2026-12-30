"""The library export's warning and its optional passphrase (app/vaultcrypt.py, app/vaultzip.py, the
/api/vault endpoints in app/storage_api.py, `research-brain export --encrypt`).

What is checked: the warning says what is really in the file and what is not; keys, the browser extension's key hash
and the local access token never get into an export; an encrypted export goes round through the real endpoints;
a wrong passphrase, a cut file, a changed byte, swapped or removed chunks and out-of-range header numbers are all
refused and leave nothing behind; a plain zip still imports as before; the passphrase is never in a URL or a log.
"""
from __future__ import annotations

import importlib
import io
import json
import os
import struct
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

import pytest

import rb_app

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

PASS = "correct horse battery staple é"
ZIP = {"Content-Type": "application/zip"}
S2_KEY, OA_KEY = "s2-SECRET-KEY-7f3a91", "openalex-SECRET-KEY-55c2e0"
TOKEN_HASH, LOCAL_TOKEN = "extension-key-HASH-9ab4d1c7", "local-access-TOKEN-e81f02aa"
SECRETS = (S2_KEY, OA_KEY, TOKEN_HASH, LOCAL_TOKEN)


def fresh(prefix="research_brain"):
    rb_app.purge_app(prefix)  # the server imported before is stopped first


@pytest.fixture()
def dirs(tmp_path, monkeypatch):
    monkeypatch.setenv("RB_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("RB_LEGACY_VAULT", str(tmp_path / "legacy-vault"))
    for k in ("RB_VAULT", "RB_PROFILE", "RB_RESTART_FILE"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("RB_FAKE_CLAUDE", "1")
    monkeypatch.setenv("RB_EMBEDDER", "tfidf")
    monkeypatch.setenv("RB_CITES_ON_IMPORT", "0")
    (tmp_path / "tmp").mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path / "tmp"))  # uploads and exports in progress land here
    return tmp_path


def client(monkeypatch, vault=None):
    """(TestClient, the URLs it requested). vault=None: the library at its default place inside the data folder."""
    if vault is not None:
        monkeypatch.setenv("RB_VAULT", str(vault))
    fresh()
    server = importlib.import_module("research_brain.server")
    from fastapi.testclient import TestClient
    c = TestClient(server.app)
    urls = []
    c.event_hooks["request"].append(lambda req: urls.append(str(req.url)))
    return c, urls


def hold(c, passphrase=PASS) -> str:
    r = c.post("/api/vault/passphrase", json={"passphrase": passphrase})
    assert r.status_code == 201, r.text
    return r.json()["id"]


def leftovers(dirs) -> list[str]:
    """What is in the temp folder. One thing may be: the AI command line's working folder, which app/claude_cli.py
    makes in the temp folder when the app is loaded on Windows (elsewhere it is in the user's cache folder). It is
    not an export's or an import's, and it must hold nothing."""
    out = []
    for p in sorted((dirs / "tmp").iterdir()):
        if p.is_dir() and p.name.startswith("research_brain_claude_"):
            out += [f"{p.name}/{q.name}" for q in sorted(p.iterdir())]
        elif not (p.name.startswith("rb_pdf_") and p.suffix == ".json"):
            # (on Windows a PDF being read in the background, by an earlier test's library, has its child's answer
            # file here for a moment, app/pdftext.py run_limited: not an export's either)
            out.append(p.name)
    return out


# ================================================================ the warning
def test_warning_comes_from_the_server_and_says_what_is_true(dirs, monkeypatch):
    c, _ = client(monkeypatch, vault=dirs / "v")
    from research_brain import vaultcrypt, vaultzip
    w = c.get("/api/vault/export/plan?pdfs=true").json()["warning"]
    assert w == vaultzip.export_warning(True)
    for word in ("papers", "notes", "questions", "highlights", "private", "PDFs", "chats", "memory", "regions",
                 "what was sent to the AI", "research directions", "connections an AI found", "citation styles"):
        assert word in w["contains"], word
    assert "topic" not in json.dumps(w).lower()  # the app says "region"
    assert "Anyone who gets this file can read all of it" in w["readable"] and "passphrase" in w["readable"]
    assert "keys for the paper databases" in w["not_included"] and "browser extension" in w["not_included"]
    assert "access token" in w["not_included"]
    for word in ("trash", "earlier versions of your notes", "animations", "websites", "linked", "settings", "slide templates"):
        assert word in w["not_included"], word
    assert "cannot be recovered" in w["passphrase"]
    assert "read by anyone" in w["no_passphrase"]
    assert w["encrypted_ext"] == vaultcrypt.EXT == ".rbvault"
    assert "\\u2014" not in json.dumps(w) and "\\u2013" not in json.dumps(w)  # no em or en dashes
    # without the PDFs it does not claim them
    w2 = c.get("/api/vault/export/plan?pdfs=false").json()["warning"]
    assert "your PDFs" not in w2["contains"] and "left out" in w2["pdfs"]
    # each thing the warning names really is in the export
    v = dirs / "v"
    c.post("/api/notes", json={"title": "My idea", "type": "note"})
    for rel in ("state/chats/library.json", "memory/findings/a.md", "state/ai_log.jsonl", "state/privacy.json",
                "state/review.json", "cards/a.json", "text/p1.txt", "attachments/photo.jpg", "Topics/plasma.md",
                "Highlights/h.md", "Questions/q.md", "Papers/p.md", "PDFs/p1.pdf", ".index/directions.json", ".index/ai-links.json",
                "styles/mine.csl"):
        f = (v / rel)
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text("---\ntitle: X\n---\n" if rel.endswith(".md") else "{}", encoding="utf-8")
    names = set(zipfile.ZipFile(io.BytesIO(c.get("/api/vault/export").content)).namelist())
    for rel in ("state/chats/library.json", "memory/findings/a.md", "state/ai_log.jsonl", "state/privacy.json",
                "state/review.json", "cards/a.json", "text/p1.txt", "attachments/photo.jpg", "Topics/plasma.md",
                "Highlights/h.md", "Questions/q.md", "Papers/p.md", "PDFs/p1.pdf", "Notes/My idea.md", ".index/directions.json",
                ".index/ai-links.json", "styles/mine.csl"):
        assert rel in names, rel
    assert not any(n.startswith("PDFs/") for n in zipfile.ZipFile(io.BytesIO(
        c.get("/api/vault/export?pdfs=false").content)).namelist())


# ================================================================ secrets stay out
def _zip_holds(data: bytes, needles) -> list[str]:
    found = []
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        for info in z.infolist():
            body = z.read(info)
            for s in needles:
                if s in info.filename or s.encode() in body:
                    found.append(f"{s} in {info.filename}")
    return found


def test_keys_the_extensions_key_and_the_local_token_are_never_in_an_export(dirs, monkeypatch):
    data = dirs / "data"
    data.mkdir()
    (data / "settings.json").write_text(json.dumps({
        "s2_api_key": S2_KEY, "openalex_api_key": OA_KEY,
        "paired_devices": [{"id": "d1", "name": "Browser extension", "kind": "extension", "hash": TOKEN_HASH}]}), encoding="utf-8")
    (data / "local-token").write_text(LOCAL_TOKEN, encoding="utf-8")
    c, _ = client(monkeypatch)  # the library at its default place: <data>/profiles/default
    from research_brain import paths
    lib = Path(c.get("/api/library").json()["vault"])
    assert data.resolve() in lib.resolve().parents and paths.user_data_dir() == data
    assert c.post("/api/notes", json={"title": "My idea", "type": "note"}).status_code < 300
    paths.log("something happened")
    full = c.get("/api/vault/export")
    assert full.status_code == 200
    names = zipfile.ZipFile(io.BytesIO(full.content)).namelist()
    assert "Notes/My idea.md" in names
    assert not any(n.split("/")[-1] in ("settings.json", "local-token", "storage.log", "app.log") for n in names)
    assert _zip_holds(full.content, SECRETS) == []
    # the settings the app shows never hand the keys to the page either, so nothing can save them into state/
    for p in lib.rglob("*"):
        if p.is_file() and p.stat().st_size < 1 << 20:
            assert not any(s.encode() in p.read_bytes() for s in SECRETS), p

    # even a papers folder pointed at the data folder itself does not drag those files along
    (data / "paper.pdf").write_bytes(b"%PDF-1.4 a paper kept beside the settings")
    (lib / "state").mkdir(exist_ok=True)
    (lib / "state" / "papers.json").write_text(json.dumps({"folder": str(data)}), encoding="utf-8")
    (data / "settings.json.corrupt-20261223-101112").write_bytes((data / "settings.json").read_bytes())  # set aside, same keys
    from research_brain import vaultzip
    rels = {rel for _p, rel in vaultzip.iter_files(lib)}
    assert "PDFs/paper.pdf" in rels
    assert not any("settings.json" in r for r in rels)
    assert not {"PDFs/settings.json", "PDFs/libraries.json", "PDFs/local-token", "PDFs/storage.log"} & rels
    out = dirs / "wide.zip"
    vaultzip.export_zip(lib, out)
    assert _zip_holds(out.read_bytes(), SECRETS) == []
    # a file that only shares the name, somewhere else, is an ordinary file and still exported
    (lib / "state" / "papers.json").unlink()
    (lib / "attachments").mkdir(exist_ok=True)
    (lib / "attachments" / "settings.json").write_text("{}", encoding="utf-8")
    assert "attachments/settings.json" in {rel for _p, rel in vaultzip.iter_files(lib)}


# ================================================================ the encrypted file itself
def _sealed(tmp_path, size=5000, chunk=1024):
    from research_brain import vaultcrypt
    plain = tmp_path / "plain.bin"
    plain.write_bytes(os.urandom(size))
    enc = tmp_path / "enc.rbvault"
    vaultcrypt.encrypt_file(plain, enc, PASS, log2n=14, chunk=chunk)  # small numbers: fast, several chunks
    return vaultcrypt, plain, enc


def test_round_trip_sizes_and_format(tmp_path):
    from research_brain import vaultcrypt
    for size in (0, 1, 1023, 1024, 1025, 4096, 5000):
        vc, plain, enc = _sealed(tmp_path, size)
        raw = enc.read_bytes()
        assert raw.startswith(vc.MAGIC) and vc.file_is_encrypted(enc) and not vc.file_is_encrypted(plain)
        header = vc._FIXED.size + vc.SALT_LEN + vc.PREFIX_LEN
        chunks = max(1, -(-size // 1024))
        assert len(raw) == header + size + chunks * vc.TAG
        if size >= 64:
            assert plain.read_bytes()[:64] not in raw
        out = tmp_path / "out.bin"
        vc.decrypt_file(enc, out, PASS)
        assert out.read_bytes() == plain.read_bytes()
        out.unlink()
    # the defaults a real export uses, written in the header
    plain = tmp_path / "p"
    plain.write_bytes(b"PK hello")
    vaultcrypt.encrypt_file(plain, tmp_path / "d.rbvault", PASS)
    _m, version, kdf, log2n, r, p, chunk, salt_len = vaultcrypt._FIXED.unpack(
        (tmp_path / "d.rbvault").read_bytes()[:vaultcrypt._FIXED.size])
    assert (version, kdf, r, p, chunk) == (1, 1, 8, 1, 1 << 20) and log2n >= 17 and salt_len >= 16
    # two exports of the same bytes with the same passphrase share nothing after the fixed header
    vaultcrypt.encrypt_file(plain, tmp_path / "e.rbvault", PASS)
    a, b = (tmp_path / "d.rbvault").read_bytes(), (tmp_path / "e.rbvault").read_bytes()
    assert a[vaultcrypt._FIXED.size:] != b[vaultcrypt._FIXED.size:]
    # the same text typed as composed or decomposed characters opens the file
    vaultcrypt.decrypt_file(tmp_path / "d.rbvault", tmp_path / "o", PASS.replace("é", "é"))
    assert (tmp_path / "o").read_bytes() == b"PK hello"
    with pytest.raises(vaultcrypt.VaultCryptError):
        vaultcrypt.encrypt_file(plain, tmp_path / "f.rbvault", "")
    assert not (tmp_path / "f.rbvault").exists() and not list(tmp_path.glob("*.tmp"))


def test_wrong_passphrase_truncation_flips_and_swaps_are_refused_and_leave_nothing(tmp_path):
    vc, plain, enc = _sealed(tmp_path)
    raw = enc.read_bytes()
    header = vc._FIXED.size + vc.SALT_LEN + vc.PREFIX_LEN
    sealed = 1024 + vc.TAG
    out = tmp_path / "out.bin"

    def refused(data: bytes, passphrase=PASS, wrong=None):
        bad = tmp_path / "bad.rbvault"
        bad.write_bytes(data)
        with pytest.raises(vc.VaultCryptError) as e:
            vc.decrypt_file(bad, out, passphrase)
        assert not out.exists() and not list(tmp_path.glob("*.tmp")), "partial output left behind"
        if wrong is not None:
            assert isinstance(e.value, vc.WrongPassphrase) is wrong, e.value
        return str(e.value)

    assert refused(raw, "not the passphrase", wrong=True) == "Wrong passphrase, or the file is damaged"
    assert refused(raw, PASS + " ", wrong=True)
    # cut short: in the header, inside a chunk, exactly between chunks, the last chunk gone, one byte gone
    for n in (4, header - 1, header, header + 10, header + sealed, header + 2 * sealed + 7,
              len(raw) - (len(raw) - header) % sealed, len(raw) - 1):
        refused(raw[:n])
    assert "damaged or cut short" in refused(raw[:header + 3 * sealed], wrong=False)
    # one changed byte anywhere: magic, each header number, salt, nonce prefix, ciphertext, tag
    for i in (0, 8, 9, 10, 14, 18, 22, 23, 24, header - 1, header, header + 500, header + sealed + 3, len(raw) - 1):
        flipped = bytearray(raw)
        flipped[i] ^= 0x01
        refused(bytes(flipped))
    # chunks swapped, repeated, removed from the middle, or data added after the end
    c = [raw[header + i * sealed: header + (i + 1) * sealed] for i in range(5)]
    assert b"".join(c) == raw[header:] and len(c[4]) < sealed
    assert "damaged" in refused(raw[:header] + c[0] + c[2] + c[1] + c[3] + c[4], wrong=False)
    refused(raw[:header] + c[1] + c[0] + c[2] + c[3] + c[4], wrong=True)
    refused(raw[:header] + c[0] + c[1] + c[1] + c[2] + c[3] + c[4])
    refused(raw[:header] + c[0] + c[1] + c[3] + c[4])
    refused(raw + c[4])
    refused(raw + b"\x00")
    # the header of another export cannot be put on this one's chunks
    vc.encrypt_file(plain, tmp_path / "other.rbvault", PASS, log2n=14, chunk=1024)
    refused((tmp_path / "other.rbvault").read_bytes()[:header] + raw[header:])
    # and the untouched file still opens
    vc.decrypt_file(enc, out, PASS)
    assert out.read_bytes() == plain.read_bytes()


def test_header_numbers_out_of_range_are_refused_before_any_work(tmp_path, monkeypatch):
    vc, _plain, enc = _sealed(tmp_path)
    raw = enc.read_bytes()
    rest = raw[vc._FIXED.size:]
    called = []
    monkeypatch.setattr(vc, "_key", lambda *a, **k: called.append(a) or b"\x00" * 32)

    def header(version=1, kdf=1, log2n=14, r=8, p=1, chunk=1024, salt_len=16):
        return vc._FIXED.pack(vc.MAGIC, version, kdf, log2n, r, p, chunk, salt_len)
    bad = [header(log2n=21), header(log2n=40), header(log2n=255), header(log2n=13), header(log2n=0),
           header(r=0), header(r=33), header(r=2 ** 32 - 1), header(p=0), header(p=17), header(p=2 ** 31),
           header(log2n=20, r=16),  # 128 * n * r is over the memory bound
           header(chunk=0), header(chunk=1023), header(chunk=(16 << 20) + 1), header(chunk=2 ** 32 - 1),
           header(salt_len=0), header(salt_len=15), header(salt_len=65), header(version=2), header(kdf=2)]
    for h in bad:
        f = tmp_path / "h.rbvault"
        f.write_bytes(h + rest)
        with pytest.raises(vc.VaultCryptError):
            vc.decrypt_file(f, tmp_path / "out", PASS)
        assert not (tmp_path / "out").exists()
    assert called == [], "the key was derived for a header that should have been refused first"
    for junk in (b"", b"PK\x03\x04 a zip", vc.MAGIC, struct.pack(">8s", b"RBVAULT1") + rest):
        f = tmp_path / "j.rbvault"
        f.write_bytes(junk)
        with pytest.raises(vc.VaultCryptError):
            vc.decrypt_file(f, tmp_path / "out", PASS)
    assert called == []
    assert vc.MAX_KDF_MEM <= 1 << 30 and 128 * (1 << vc.LOG2_N) * vc.R <= vc.MAX_KDF_MEM


# ================================================================ through the real endpoints
def test_encrypted_export_and_import_round_trip_through_the_api(dirs, monkeypatch):
    c, urls = client(monkeypatch, vault=dirs / "v")
    from research_brain import paths, vaultcrypt
    c.post("/api/notes", json={"title": "My idea", "type": "note", "body": "The sheath forms at the wall."})
    c.post("/api/notes", json={"title": "Second thought", "type": "note", "body": "Bohm criterion."})
    before = {p.name: p.read_bytes() for p in (dirs / "v" / "Notes").glob("*.md")}
    assert set(before) == {"My idea.md", "Second thought.md"} and b"sheath forms" in before["My idea.md"]

    r = c.get(f"/api/vault/export?pdfs=false&pass_id={hold(c)}")
    assert r.status_code == 200, r.text
    assert r.headers["content-type"] == "application/octet-stream"
    assert ".rbvault" in r.headers["content-disposition"] and ".zip" not in r.headers["content-disposition"]
    sealed = r.content
    assert vaultcrypt.is_encrypted(sealed) and b"PK\x03\x04" not in sealed[:64]
    assert b"My idea" not in sealed and b"sheath" not in sealed
    assert leftovers(dirs) == []  # no plain zip and no temp folder stay behind

    # an id works once, and an unknown one never falls back to a plain zip
    used = urls[-1].split("pass_id=")[1]
    for pid in (used, "nope"):
        again = c.get(f"/api/vault/export?pdfs=false&pass_id={pid}")
        assert again.status_code == 400 and "ran out of time" in again.json()["detail"]
    assert leftovers(dirs) == []

    # no passphrase: refused with a clear message, nothing made
    res = c.post("/api/vault/import?profile=copy", content=sealed, headers=ZIP)
    assert res.status_code == 400 and "protected with a passphrase" in res.json()["detail"], res.text
    profile = dirs / "data" / "profiles" / "copy"
    assert not profile.exists() and leftovers(dirs) == []

    # a wrong passphrase: refused, nothing made, and the next try with the right one works
    res = c.post(f"/api/vault/import?profile=copy&pass_id={hold(c, 'wrong one')}", content=sealed, headers=ZIP)
    assert res.status_code == 400 and res.json()["detail"] == "Wrong passphrase, or the file is damaged", res.text
    assert not profile.exists() and not list((dirs / "data" / "profiles").glob(".copy*")) and leftovers(dirs) == []
    assert "copy" not in [p["name"] for p in c.get("/api/profiles").json()["profiles"]]

    # damaged on the way: a changed byte far in, and a file cut short
    flipped = bytearray(sealed)
    flipped[len(flipped) // 2] ^= 0x10
    for data in (bytes(flipped), sealed[:-20]):
        res = c.post(f"/api/vault/import?profile=copy&pass_id={hold(c)}", content=data, headers=ZIP)
        assert res.status_code == 400 and "damaged" in res.json()["detail"], res.text
        assert not profile.exists() and leftovers(dirs) == []

    res = c.post(f"/api/vault/import?profile=copy&pass_id={hold(c)}", content=sealed, headers=ZIP)
    assert res.status_code == 201, res.text
    assert res.json()["profile"] == "copy" and res.json()["notes"] == 2
    assert leftovers(dirs) == []
    assert {p.name: p.read_bytes() for p in (profile / "Notes").glob("*.md")} == before  # the notes, byte for byte

    # the passphrase was never in a URL, and never in the log
    assert urls and not any(PASS in u or "horse" in u or "wrong" in u for u in urls)
    assert not any("passphrase=" in u for u in urls)
    log = (paths.user_data_dir() / "storage.log").read_text(encoding="utf-8")
    assert "encrypted=yes" in log and "imported a library zip into profile copy" in log
    assert PASS not in log and "horse" not in log and "wrong one" not in log
    for p in list((dirs / "data").rglob("*")) + list((dirs / "v").rglob("*")):
        if p.is_file():
            assert PASS.encode() not in p.read_bytes(), p


def test_plain_zip_still_imports_and_the_passphrase_endpoint_is_strict(dirs, monkeypatch):
    c, _ = client(monkeypatch, vault=dirs / "v")
    c.post("/api/notes", json={"title": "My idea", "type": "note"})
    r = c.get("/api/vault/export?pdfs=false")
    assert r.status_code == 200 and r.headers["content-type"] == "application/zip"
    assert ".zip" in r.headers["content-disposition"] and r.content[:2] == b"PK"
    assert c.post("/api/vault/import?profile=plain", content=b"not a zip", headers=ZIP).status_code == 415
    res = c.post("/api/vault/import?profile=plain", content=r.content, headers=ZIP)
    assert res.status_code == 201 and res.json()["notes"] == 1
    # a passphrase given for a plain zip changes nothing
    res = c.post(f"/api/vault/import?profile=plain2&pass_id={hold(c)}", content=r.content, headers=ZIP)
    assert res.status_code == 201, res.text
    # the import body's type stays fixed by app/security.py, also for an encrypted file
    sealed = c.get(f"/api/vault/export?pdfs=false&pass_id={hold(c)}").content
    res = c.post(f"/api/vault/import?profile=x&pass_id={hold(c)}", content=sealed,
                 headers={"Content-Type": "application/octet-stream"})
    assert res.status_code == 415
    # an encrypted file that holds something other than a library zip is refused after decrypting
    from research_brain import vaultcrypt
    (dirs / "junk").write_bytes(b"PK but not a zip at all")
    vaultcrypt.encrypt_file(dirs / "junk", dirs / "junk.rbvault", PASS, log2n=14)
    res = c.post(f"/api/vault/import?profile=junk&pass_id={hold(c)}", content=(dirs / "junk.rbvault").read_bytes(),
                 headers=ZIP)
    assert res.status_code == 400 and "zip" in res.json()["detail"]
    assert not (dirs / "data" / "profiles" / "junk").exists() and leftovers(dirs) == []

    for body in ({}, {"passphrase": ""}, {"passphrase": 5}, {"passphrase": None}, [], {"passphrase": "x" * 1025}):
        bad = c.post("/api/vault/passphrase", json=body)
        assert bad.status_code == 400, body
        assert "x" * 50 not in bad.text
    ok = c.post("/api/vault/passphrase", json={"passphrase": "x"})
    assert ok.status_code == 201 and set(ok.json()) == {"id", "expires_in"} and len(ok.json()["id"]) >= 24
    # held for two minutes, and only so many at once
    from research_brain import storage_api
    assert storage_api.PASS_TTL <= 180
    pid = hold(c)
    storage_api._pass[pid] = (PASS, 0.0)  # too old
    assert c.get(f"/api/vault/export?pdfs=false&pass_id={pid}").status_code == 400
    for _ in range(storage_api.PASS_MAX + 5):
        hold(c)
    assert len(storage_api._pass) <= storage_api.PASS_MAX


# ================================================================ the command line
def _cli(*args, stdin=None):
    return subprocess.run([sys.executable, "-m", "research_brain.cli", *args], capture_output=True, text=True, cwd=str(ROOT),
                          env=dict(os.environ), input=stdin, timeout=120)


def test_cli_export_warns_and_encrypts_and_import_asks(dirs):
    from research_brain import vaultcrypt, vaultzip
    assert _cli("profiles", "create", "thesis").returncode == 0
    assert _cli("profiles", "use", "thesis").returncode == 0
    (dirs / "data" / "profiles" / "thesis" / "Notes" / "a.md").write_text("---\ntitle: A\n---\nbody\n")
    w = vaultzip.export_warning(True)
    r = _cli("export", str(dirs / "t.zip"))
    assert r.returncode == 0, r.stderr
    assert w["contains"] in r.stderr and w["not_included"] in r.stderr and w["no_passphrase"] in r.stderr
    assert (dirs / "t.zip").read_bytes()[:2] == b"PK"

    r = _cli("export", str(dirs / "t.rbvault"), "--encrypt", stdin=PASS + "\n")
    assert r.returncode == 0, r.stderr
    assert w["passphrase"] in r.stderr and "encrypted" in r.stdout
    assert PASS not in r.stdout and PASS not in r.stderr
    assert vaultcrypt.file_is_encrypted(dirs / "t.rbvault")
    assert sorted(p.name for p in dirs.glob("t.*")) == ["t.rbvault", "t.zip"]  # no plain copy beside it
    r = _cli("export", str(dirs / "none.rbvault"), "--encrypt", stdin="\n")
    assert r.returncode == 1 and not (dirs / "none.rbvault").exists()

    r = _cli("import", str(dirs / "t.rbvault"), "--profile", "wrong", stdin="not it\n")
    assert r.returncode == 1 and "Wrong passphrase, or the file is damaged" in r.stderr
    assert not (dirs / "data" / "profiles" / "wrong").exists() and leftovers(dirs) == []
    r = _cli("import", str(dirs / "t.rbvault"), "--profile", "laptop2", stdin=PASS + "\n")
    assert r.returncode == 0, r.stderr
    assert (dirs / "data" / "profiles" / "laptop2" / "Notes" / "a.md").exists()
    log = (dirs / "data" / "storage.log").read_text(encoding="utf-8")
    assert PASS not in log and "encrypted=yes" in log


def test_what_lies_beside_the_library_s_own_folders_is_said_before_an_export(dirs, monkeypatch):
    """The zip holds the library's folders; what else you keep there was left out without a word."""
    c, _ = client(monkeypatch, vault=dirs / "v")
    from research_brain import server
    assert c.get("/api/vault/export/plan").json()["warning"]["beside"] == ""
    root = server.store.docs
    (root / "Inbox.md").write_text("mine")
    (root / "Drafts").mkdir()
    (root / "Notes").mkdir(exist_ok=True)
    try:
        (root / "Notes" / "Shared.md").symlink_to(root / "Inbox.md")
    except OSError:
        pytest.skip("this computer makes no links")
    said = c.get("/api/vault/export/plan").json()["warning"]["beside"]
    assert "“Drafts”, “Inbox.md”, which are in your library's folder beside" in said and "1 link (what" in said


# ---------------------------------------------------------------- an export is whole, or it is refused and says why
@pytest.fixture()
def split(dirs, monkeypatch):
    """A library whose documents folder is somewhere else, with a note in it."""
    v, docs = dirs / "v", dirs / "docs"
    (v / "state").mkdir(parents=True)
    (docs / "Notes").mkdir(parents=True)
    (v / "state" / "library.json").write_text(json.dumps({"documents": str(docs)}))
    (docs / "Notes" / "a.md").write_text("---\nid: a\ntype: note\ntitle: A\n---\nfirst")
    c, _ = client(monkeypatch, vault=v)
    return c, v, docs


def test_a_file_dated_before_1980_is_exported(split, dirs):
    c, v, docs = split
    os.utime(docs / "Notes" / "a.md", (0, 0))
    r = c.get("/api/vault/export")
    assert r.status_code == 200 and "Notes/a.md" in zipfile.ZipFile(io.BytesIO(r.content)).namelist()
    from research_brain import migrate
    old = dirs / "old"
    (old / "notes").mkdir(parents=True)
    (old / "notes" / "a.md").write_text("a")
    os.utime(old / "notes" / "a.md", (0, 0))
    assert migrate.backup(old, "before").exists()  # (what is kept before a library is upgraded)


def test_an_export_without_the_documents_folder_is_refused(split, dirs, capsys):
    c, v, docs = split
    docs.rename(dirs / "unplugged")
    for path in ("/api/vault/export/plan", "/api/vault/export"):
        r = c.get(path)
        assert r.status_code == 409 and str(docs) in r.json()["detail"] and "Nothing was exported" in r.json()["detail"]
    assert leftovers(dirs) == []
    from research_brain import cli
    assert cli.main(["export", str(dirs / "x.zip")]) == 1
    assert str(docs) in capsys.readouterr().err and not list(dirs.glob("x.zip*"))
    (dirs / "unplugged").rename(docs)
    assert c.get("/api/vault/export").status_code == 200


def test_an_export_that_would_leave_out_what_it_cannot_open_is_refused(split, monkeypatch):
    c, v, docs = split
    real, real_open = os.scandir, open

    def scandir(p="."):
        if str(p) == str(docs / "Notes"):
            raise PermissionError(13, "Permission denied", str(p))
        return real(p)
    with monkeypatch.context() as mp:
        mp.setattr(os, "scandir", scandir)
        r = c.get("/api/vault/export")
        assert r.status_code == 409 and str(docs / "Notes") in r.json()["detail"]
    from research_brain import vaultzip

    def held(p, *a, **k):
        if str(p).endswith("a.md"):
            raise PermissionError(13, "Permission denied", str(p))
        return real_open(p, *a, **k)
    monkeypatch.setattr(vaultzip, "open", held, raising=False)
    r = c.get("/api/vault/export")
    assert r.status_code == 409 and "a.md" in r.json()["detail"]


def test_hidden_and_tmp_files_of_yours_that_a_zip_leaves_out_are_said(split):
    c, v, docs = split
    assert c.get("/api/vault/export/plan").json()["warning"]["beside"] == ""
    (docs / "Notes" / "data.tmp").write_text("mine")
    (docs / "Notes" / ".draft.md").write_text("mine")
    (docs / "Notes" / ".DS_Store").write_text("the Mac's")
    (docs / "Notes" / ".obsidian").mkdir()
    (docs / "Notes" / ".obsidian" / "app.json").write_text("{}")
    assert "3 files or folders whose name starts with a dot or ends in .tmp" in c.get("/api/vault/export/plan").json()["warning"]["beside"]
