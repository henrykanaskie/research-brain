"""Updates are installed only when the project signed them: the signature of latest.json (Ed25519, app/ed25519.py),
then the SHA-256 of each file (app/updates.py), with the release workflow's own signing step (scripts/sign_release.py)."""
import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

import signing
from test_api import client  # noqa: F401  (fixture)
from test_updates import _Resp

ROOT = Path(__file__).resolve().parents[1]

# RFC 8032, section 7.1: (private key, public key, message, signature)
RFC8032 = [
    ("9d61b19deffd5a60ba844af492ec2cc44449c5697b326919703bac031cae7f60",
     "d75a980182b10ab7d54bfed3c964073a0ee172f3daa62325af021a68f707511a", "",
     "e5564300c360ac729086e2cc806e828a84877f1eb8e5d974d873e065224901555fb8821590a33bacc61e39701cf9b46bd25bf5f0595bbe24655141438e7a100b"),
    ("4ccd089b28ff96da9db6c346ec114e0f5b8a319f35aba624da8cf6ed4fb8a6fb",
     "3d4017c3e843895a92b70aa74d1b7ebc9c982ccf2ec4968cc0cd55f12af4660c", "72",
     "92a009a9f0d4cab8720e820b5f642540a2b27b5416503f8fb3762223ebdb69da085ac1e43e15996e458f3613d0f11d8c387b2eaeb4302aeeb00d291612bb0c00"),
    ("c5aa8df43f9f837bedb7442f31dcb7b166d38535076f094b85ce3a2e0b4458f7",
     "fc51cd8e6218a1a38da47ed00230f0580816ed13ba3303ac5deb911548908025", "af82",
     "6291d657deec24024827e69c3abe01a30ce548a284743a445e3680d7db5ac3ac18ff9b538d16f290ae67f760984dc6594a7c15e9716ed28dc027beceea1ec40a"),
    ("833fe62409237b9d62ec77587520911e9a759cec1d19755b7da901b96dca3d42",
     "ec172b93ad5e563bf4932c70e1245034c35467ef2efd4d64ebf819683467e2bf", hashlib.sha512(b"abc").hexdigest(),
     "dc2a4459e7369633a52b1bf277839a00201009a3efbf3ecb69bea2186c26b58909351fc9ac90b3ecfdfbc7c66431e0303dca179c138ac17ad9bef1177331a704"),
]


def test_ed25519_matches_the_rfc_8032_vectors_and_refuses_anything_changed():
    from research_brain import ed25519 as ed
    for sk, pk, msg, sig in RFC8032:
        sk, pk, msg, sig = (bytes.fromhex(x) for x in (sk, pk, msg, sig))
        assert ed.public_key(sk) == pk and ed.sign(sk, msg) == sig
        assert ed.verify(pk, msg, sig)
        assert not ed.verify(pk, msg + b"\x00", sig)
        for i in (0, 31, 32, 63):  # a bit changed in R or in S
            bad = bytearray(sig)
            bad[i] ^= 1
            assert not ed.verify(pk, msg, bytes(bad)), i
        other = bytes.fromhex(RFC8032[0][1] if pk.hex() != RFC8032[0][1] else RFC8032[1][1])
        assert not ed.verify(other, msg, sig)
        # the same signature with the group order added to S is another encoding of it: refused (RFC 8032, 5.1.7)
        s = int.from_bytes(sig[32:], "little") + ed._L
        assert not ed.verify(pk, msg, sig[:32] + s.to_bytes(32, "little"))
        for wrong in (sig[:63], sig + b"\x00", b""):
            assert not ed.verify(pk, msg, wrong)
        assert not ed.verify(pk[:31], msg, sig) and not ed.verify(b"\xff" * 32, msg, sig)  # y not below p: not a point
        assert not ed.verify("not bytes", msg, sig)


def test_ed25519_agrees_with_the_cryptography_package():
    pytest.importorskip("cryptography")
    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey
    from research_brain import ed25519 as ed
    for i in range(12):
        seed = hashlib.sha256(b"seed %d" % i).digest()
        msg = hashlib.sha512(b"msg %d" % i).digest() * i
        key = Ed25519PrivateKey.from_private_bytes(seed)
        pub = key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
        assert ed.public_key(seed) == pub and ed.sign(seed, msg) == key.sign(msg) and ed.verify(pub, msg, key.sign(msg))
        Ed25519PublicKey.from_public_bytes(pub).verify(ed.sign(seed, msg), msg)
        with pytest.raises(InvalidSignature):
            Ed25519PublicKey.from_public_bytes(pub).verify(ed.sign(seed, msg), msg + b"!")


def test_the_app_accepts_only_the_keys_it_ships_and_never_the_tests_key(monkeypatch):
    """The list is app/update_keys.py and nothing else: no setting or environment variable adds a key."""
    import importlib
    from research_brain import updates
    update_keys = importlib.import_module("research_brain.update_keys")
    assert update_keys.KEYS and all(len(bytes.fromhex(k)) == 32 for k in update_keys.KEYS)
    assert signing.TEST_PUBLIC not in update_keys.KEYS
    assert "KEYS +=" not in (ROOT / "src" / "research_brain" / "update_keys.py").read_text(encoding="utf-8")  # (tests/fake_releases.py adds it to its builds)
    for name in ("RB_UPDATE_KEYS", "RB_UPDATE_KEY", "UPDATE_SIGNING_KEY", "RB_ALLOW_UNSIGNED_UPDATES"):
        monkeypatch.setenv(name, signing.TEST_PUBLIC)
    assert updates.accepted_keys() == tuple(bytes.fromhex(k) for k in update_keys.KEYS)
    # the private half is nowhere in the repository's own files
    private = Path.home() / ".config" / "research-brain-signing" / "update-signing-key.pem"
    if private.is_file():
        body = [ln for ln in private.read_text().splitlines() if ln and not ln.startswith("-----")][0]
        for f in [ROOT / "src" / "research_brain" / "update_keys.py", ROOT / "scripts" / "sign_release.py", *ROOT.glob(".github/workflows/*.yml"), ROOT / "SECURITY.md"]:
            assert body not in f.read_text(encoding="utf-8"), f


def _arm(monkeypatch, tmp_path):
    """The updates module as loaded now, on a data folder of its own, accepting the tests' key."""
    from research_brain import updates
    monkeypatch.setenv("RB_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("RB_METADATA", "1")
    for k in ("RB_UPDATE_CHECK", "RB_UPDATE_SOURCE", "RB_ALLOW_UNSIGNED_UPDATES", "RB_OFFLINE"):
        monkeypatch.delenv(k, raising=False)
    signing.accept_test_key(monkeypatch)
    monkeypatch.setattr(updates, "_has_embeddings", lambda: False)
    (tmp_path / "data").mkdir(exist_ok=True)
    return updates


@pytest.fixture()
def upd(monkeypatch, tmp_path):
    return _arm(monkeypatch, tmp_path)


WHEEL = "research_brain-9.0.0-py3-none-any.whl"


def _release(tmp_path, *keys, version="9.0.0", name="lab"):
    """A release folder; signed with keys (none: not signed)."""
    lab = tmp_path / name
    lab.mkdir(exist_ok=True)
    (lab / f"research_brain-{version}-py3-none-any.whl").write_bytes(b"PK\x03\x04 the app")
    (lab / "constraints.txt").write_text("numpy==2.5.3\n", encoding="utf-8")
    (lab / "latest.json").write_text(json.dumps({"version": version, "wheel": f"research_brain-{version}-py3-none-any.whl", "notes": "- New"}), encoding="utf-8")
    (lab / "latest.json.sig").unlink(missing_ok=True)
    if keys:
        signing.sign(lab, *keys)
    return lab


def _untouched(upd) -> bool:
    """Nothing of an update is in the data folder: no wheel, no pins, no job, nothing marked as installing."""
    d = upd.update_dir()
    return not d.exists() or not [f.name for f in d.iterdir() if f.name not in ("previous",)]


def test_a_signed_release_with_matching_files_is_prepared_for_install(upd, tmp_path):
    lab = _release(tmp_path, signing.TEST_KEY)
    upd.set_source(str(lab))
    out = upd.check(force=True)
    assert out["newer"] and "refused" not in out
    info = upd.fetch()
    assert info["signed"] is True and upd.refusal(info) == "" and set(info["sha256"]) == {WHEEL, "constraints.txt"}
    local = upd.prepare(info)
    d = upd.update_dir()
    assert Path(local["wheel"]) == d / WHEEL and (d / WHEEL).read_bytes() == (lab / WHEEL).read_bytes()
    assert (d / "constraints.txt").read_text() == "numpy==2.5.3\n"


@pytest.mark.parametrize("what", ["latest.json", "wheel", "constraints", "no signature", "unknown key", "signature of another release",
                                  "garbage signature", "hash missing"])
def test_anything_not_as_signed_is_refused_and_nothing_is_changed(upd, tmp_path, what, monkeypatch):
    """A changed latest.json, wheel or constraints.txt, a missing signature, a signature by a key the app doesn't ship, and
    one copied from another release: each stops with a message that says what, and update/ stays empty."""
    lab = _release(tmp_path, signing.OTHER_KEY if what == "unknown key" else signing.TEST_KEY)
    want = {"latest.json": "doesn't match its signature", "wheel": f"{WHEEL} doesn't match the hash", "constraints": "constraints.txt doesn't match the hash",
            "no signature": "isn't signed", "unknown key": "a key this version of research brain doesn't accept",
            "signature of another release": "doesn't match its signature", "garbage signature": "a key this version",
            "hash missing": f"no hash for {WHEEL}"}[what]
    if what == "latest.json":   # the version and the notes are what a person reads, the wheel's name what gets installed
        s = (lab / "latest.json").read_text(encoding="utf-8")
        (lab / "latest.json").write_text(s.replace("- New", "- New!"), encoding="utf-8")
    elif what == "wheel":
        (lab / WHEEL).write_bytes(b"PK\x03\x04 another app")
    elif what == "constraints":
        (lab / "constraints.txt").write_text("numpy==2.5.3\nrequests==0.0.1\n", encoding="utf-8")
    elif what == "no signature":
        (lab / "latest.json.sig").unlink()
    elif what == "signature of another release":
        other = _release(tmp_path, signing.TEST_KEY, version="9.0.1", name="other")
        shutil.copy(other / "latest.json.sig", lab / "latest.json.sig")
    elif what == "garbage signature":
        (lab / "latest.json.sig").write_text("yes, signed\n")
    elif what == "hash missing":  # signed, but the wheel it names was never hashed (not what the workflow writes)
        info = json.loads((lab / "latest.json").read_text())
        del info["sha256"][WHEEL]
        (lab / "latest.json").write_text(json.dumps(info))
        from research_brain import ed25519
        raw = (lab / "latest.json").read_bytes()
        (lab / "latest.json.sig").write_text(f"{signing.TEST_PUBLIC} {ed25519.sign(signing.TEST_SEED, raw).hex()}\n")
    upd.set_source(str(lab))
    info = upd.fetch()
    with pytest.raises(upd.UpdateError, match=want):
        upd.prepare(info)
    assert _untouched(upd)
    files_only = what in ("wheel", "constraints", "hash missing")  # found when the file is there, not when checking
    out = upd.check(force=True)
    assert out["latest"] == "9.0.0" and (("refused" not in out) if files_only else (want in out["refused"]))
    # the override is for releases nobody signed: it never lets through what was changed after signing
    monkeypatch.setenv("RB_ALLOW_UNSIGNED_UPDATES", "1")
    if what in ("no signature", "unknown key", "garbage signature"):
        assert upd.refusal(upd.fetch()) == ""
    else:
        with pytest.raises(upd.UpdateError, match=want):
            upd.prepare(upd.fetch())
        assert _untouched(upd)


def test_an_unsigned_folder_is_refused_unless_the_override_is_on(upd, tmp_path, monkeypatch, capsys):
    """Off by default; RB_ALLOW_UNSIGNED_UPDATES=1 or the setting (research-brain update --allow-unsigned on) allows it,
    and the message says how."""
    from research_brain.cli import main
    lab = _release(tmp_path)
    upd.set_source(str(lab))
    assert not upd.allow_unsigned()
    why = upd.refusal(upd.fetch())
    assert "isn't signed" in why and "RB_ALLOW_UNSIGNED_UPDATES=1" in why and "--allow-unsigned on" in why
    with pytest.raises(upd.UpdateError, match="isn't signed"):
        upd.prepare(upd.fetch())
    assert _untouched(upd)
    monkeypatch.setenv("RB_ALLOW_UNSIGNED_UPDATES", "1")
    assert upd.allow_unsigned() and "refused" not in upd.check(force=True)
    assert Path(upd.prepare(upd.fetch())["wheel"]).is_file()
    shutil.rmtree(upd.update_dir())
    monkeypatch.delenv("RB_ALLOW_UNSIGNED_UPDATES")
    assert not upd.allow_unsigned()
    assert main(["update", "--allow-unsigned", "on"]) == 0 and "allowed" in capsys.readouterr().out
    assert upd.allow_unsigned() and Path(upd.prepare(upd.fetch())["wheel"]).is_file()
    monkeypatch.setenv("RB_ALLOW_UNSIGNED_UPDATES", "0")  # the environment wins, either way
    assert not upd.allow_unsigned()
    monkeypatch.delenv("RB_ALLOW_UNSIGNED_UPDATES")
    assert main(["update", "--allow-unsigned", "off"]) == 0 and not upd.allow_unsigned()
    for written in (False, "false", "no", 0, 1):   # settings.json edited by hand: only true turns it on
        upd.paths.save_settings({"allow_unsigned_updates": written})
        assert not upd.allow_unsigned(), written
    upd.paths.save_settings({"allow_unsigned_updates": None})
    # an unsigned release that lists hashes is still held to them
    info = json.loads((lab / "latest.json").read_text())
    info["sha256"] = {WHEEL: "0" * 64}
    (lab / "latest.json").write_text(json.dumps(info))
    monkeypatch.setenv("RB_ALLOW_UNSIGNED_UPDATES", "1")
    with pytest.raises(upd.UpdateError, match="doesn't match the hash"):
        upd.prepare(upd.fetch())


def test_latest_json_cannot_call_itself_signed(upd, tmp_path):
    lab = _release(tmp_path)
    info = json.loads((lab / "latest.json").read_text())
    (lab / "latest.json").write_text(json.dumps({**info, "signed": True, "tampered": False, "unsigned": ""}))
    upd.set_source(str(lab))
    got = upd.fetch()
    assert got["signed"] is False and "isn't signed" in upd.refusal(got)


def test_the_app_says_why_and_installs_nothing(client, tmp_path, monkeypatch):  # noqa: F811
    """In the app: where Update now would be it says why not, and asking to install anyway answers with the same words
    and starts nothing. A signed release is prepared and handed to the installer."""
    upd = _arm(monkeypatch, tmp_path)  # (after the app was loaded: these are its modules)
    monkeypatch.setattr(upd, "how_installed", lambda: "slot")
    started = []
    monkeypatch.setattr(upd, "stage", lambda info: {"version": info["version"], "deps_hash": "aabbccddeeff"})
    monkeypatch.setattr(upd, "start_install", lambda info, **k: started.append(info) or {"from": upd.__version__, "to": info["version"]})
    from research_brain import updates_api
    monkeypatch.setattr(updates_api.ctx, "stop", None)
    lab = _release(tmp_path)
    upd.set_source(str(lab))
    got = client.get("/api/update?force=true").json()
    assert got["newer"] and got["can_install"] is False and "isn't signed" in got["reason"] and "RB_ALLOW_UNSIGNED_UPDATES" in got["reason"]
    r = client.post("/api/update/install", json={})
    assert r.status_code == 502 and "isn't signed" in r.json()["detail"] and not started and _untouched(upd)
    # changed after signing
    _release(tmp_path, signing.TEST_KEY)
    (lab / WHEEL).write_bytes(b"PK\x03\x04 another app")
    r = client.post("/api/update/install", json={})
    assert r.status_code == 502 and "doesn't match the hash" in r.json()["detail"] and not started and _untouched(upd)
    # as signed
    _release(tmp_path, signing.TEST_KEY)
    got = client.get("/api/update?force=true").json()
    assert got["can_install"] is True and not got["reason"]
    r = client.post("/api/update/install", json={})
    assert r.status_code == 200 and started and started[0]["wheel"] == str(upd.update_dir() / WHEEL)


def test_a_signed_release_whose_file_is_not_a_research_brain_package_is_not_prepared(upd, tmp_path):
    for wheel, body, says in (("evil-9.0.0-py3-none-any.whl", b"PK\x03\x04", "Unexpected file name"),
                              (WHEEL, b"<html>not found</html>", "damaged")):
        lab = _release(tmp_path)
        (lab / wheel).write_bytes(body)
        latest = json.loads((lab / "latest.json").read_text(encoding="utf-8"))
        (lab / "latest.json").write_text(json.dumps({**latest, "wheel": wheel}), encoding="utf-8")
        signing.sign(lab)
        upd.set_source(str(lab))
        with pytest.raises(upd.UpdateError, match=says):
            upd.prepare(upd.fetch())
        assert _untouched(upd), wheel


def test_an_older_or_the_same_version_is_never_installed(client, tmp_path, monkeypatch, capsys):  # noqa: F811
    """A signed release that isn't newer (an old one put back in the update's place) is turned down by the button
    and by `research-brain update`, before anything of it is copied."""
    upd = _arm(monkeypatch, tmp_path)
    from research_brain import cli, slots, updates_api
    monkeypatch.setattr(upd, "how_installed", lambda: "slot")
    monkeypatch.setattr(updates_api.ctx, "stop", None)
    did = []
    monkeypatch.setattr(upd, "stage", lambda info: did.append("tried out") or {"version": info["version"], "deps_hash": "aabbccddeeff"})
    monkeypatch.setattr(upd, "start_install", lambda info, **k: did.append("installed") or {"from": upd.__version__, "to": info["version"]})
    monkeypatch.setattr(slots, "activate", lambda *a: did.append("switched"))
    for version in (upd.__version__, "0.0.1"):
        upd.set_source(str(_release(tmp_path, signing.TEST_KEY, version=version, name=f"lab {version}")))
        assert upd.fetch()["signed"] and client.get("/api/update?force=true").json()["newer"] is False
        r = client.post("/api/update/install", json={})
        assert r.status_code == 409 and "up to date" in r.json()["detail"], version
        capsys.readouterr()
        assert cli.main(["update"]) == 0 and "up to date" in capsys.readouterr().out
        assert not did and _untouched(upd), version


def test_research_brain_update_checks_before_it_installs(upd, tmp_path, monkeypatch, capsys):
    """`research-brain update`: the same checks, then staging runs on the checked copies in the data folder."""
    from research_brain import cli, slots
    monkeypatch.setattr(upd, "how_installed", lambda: "slot")
    staged_wheels = []
    monkeypatch.setattr(upd, "stage", lambda info: staged_wheels.append(info["wheel"]) or {"version": info["version"], "deps_hash": "aabbccddeeff"})
    monkeypatch.setattr(slots, "activate", lambda v, h: {"version": v, "deps_hash": h})
    lab = _release(tmp_path)
    upd.set_source(str(lab))
    assert cli.main(["update"]) == 1 and not staged_wheels and "Not installed" in capsys.readouterr().err
    _release(tmp_path, signing.TEST_KEY)
    (lab / WHEEL).write_bytes(b"PK\x03\x04 another app")
    assert cli.main(["update"]) == 1 and not staged_wheels and "doesn't match the hash" in capsys.readouterr().err and _untouched(upd)
    _release(tmp_path, signing.TEST_KEY)
    assert cli.main(["update"]) == 0 and len(staged_wheels) == 1
    assert staged_wheels[0] == str(upd.update_dir() / WHEEL)
    # --to: a version with no signed latest.json (up to 2.8.9) is refused unasked
    staged_wheels.clear()
    monkeypatch.setattr(upd, "fetch_version", lambda v: None)
    assert cli.main(["update", "--to", "1.0.0"]) == 1 and not staged_wheels and "no signed latest.json" in capsys.readouterr().err


def test_a_key_can_be_replaced(upd, tmp_path, monkeypatch):
    """While both keys are listed, a release signed with either is accepted; a release signed with both is accepted by an
    app that knows only the old one or only the new one; once the old key is off the list, its releases are refused."""
    from research_brain import ed25519
    new_public = ed25519.public_key(bytes.fromhex(signing.OTHER_KEY)).hex()
    old, new, both = (_release(tmp_path, *k, name=n) for k, n in (((signing.TEST_KEY,), "old"), ((signing.OTHER_KEY,), "new"),
                                                                    ((signing.OTHER_KEY, signing.TEST_KEY), "both")))
    assert len((both / "latest.json.sig").read_text().splitlines()) == 2

    def accepted(folder):
        upd.set_source(str(folder))
        return upd.fetch()["signed"]
    signing.set_keys(monkeypatch, signing.TEST_PUBLIC, new_public)
    assert accepted(old) and accepted(new) and accepted(both)
    signing.set_keys(monkeypatch, signing.TEST_PUBLIC)
    assert accepted(old) and not accepted(new) and accepted(both)
    signing.set_keys(monkeypatch, new_public)
    assert not accepted(old) and accepted(new) and accepted(both)


def _web(monkeypatch, upd, folders: dict):
    """requests.get answering from release folders: {url prefix: folder}."""
    asked = []

    def get(url, **k):
        asked.append(url)
        for prefix, folder in folders.items():
            if url.startswith(prefix):
                f = Path(folder) / url[len(prefix):]
                return _Resp(200, body=f.read_bytes()) if f.is_file() else _Resp(404)
        return _Resp(404)
    monkeypatch.setattr(upd.requests, "get", get)
    return asked


def test_a_release_from_github_or_an_address_is_checked_the_same_way(upd, tmp_path, monkeypatch):
    rel = _release(tmp_path, signing.TEST_KEY)
    base = "https://github.com/henrykanaskie/research-brain/releases/"
    folders = {base + "latest/download/": rel, base + "download/v9.0.0/": rel, "https://lab.example/rb/": rel}
    asked = _web(monkeypatch, upd, folders)
    info = upd.fetch()
    assert info["signed"] is True and asked == [upd.LATEST_URL, upd.LATEST_URL + ".sig"]
    local = upd.prepare(info)
    assert Path(local["wheel"]).read_bytes() == (rel / WHEEL).read_bytes()
    # one release asked for by its number, and another (signed too) in its place
    monkeypatch.setitem(folders, base + "download/v8.0.0/", rel)
    assert upd._from_github("9.0.0")["version"] == "9.0.0" and upd._from_github("8.0.0") is None
    # the wheel changed on the way
    shutil.rmtree(upd.update_dir())
    good = (rel / WHEEL).read_bytes()
    (rel / WHEEL).write_bytes(b"PK\x03\x04 another app")
    with pytest.raises(upd.UpdateError, match="doesn't match the hash"):
        upd.prepare(upd.fetch())
    assert _untouched(upd)
    (rel / WHEEL).write_bytes(good)
    # an https address of your own
    monkeypatch.setenv("RB_UPDATE_SOURCE", "https://lab.example/rb/latest.json")
    info = upd.fetch()
    assert info["signed"] is True and info["wheel"] == f"https://lab.example/rb/{WHEEL}"
    (rel / "latest.json.sig").unlink()
    assert "isn't signed" in upd.refusal(upd.fetch())
    monkeypatch.delenv("RB_UPDATE_SOURCE")
    # GitHub without a readable latest.json: no release, and nobody's GitHub sign-in is looked for or sent
    monkeypatch.setenv("GITHUB_TOKEN", "t")
    asked = []
    monkeypatch.setattr(upd.requests, "get", lambda url, **k: asked.append((url, k.get("headers"))) or _Resp(404))
    assert upd.fetch() is None and asked == [(upd.LATEST_URL, None)]


def _workflow_step(name: str) -> dict:
    import yaml
    wf = yaml.safe_load((ROOT / ".github" / "workflows" / "release.yml").read_text(encoding="utf-8"))
    return next(s for s in wf["jobs"]["release"]["steps"] if s.get("name") == name)


def test_what_the_release_workflow_signs_is_what_the_app_accepts(upd, tmp_path, monkeypatch):
    """The workflow's own signing step, run here on a made-up dist with a throwaway key given the way the secret is (a
    PEM key in UPDATE_SIGNING_KEY): the app's code accepts the result with that key, and refuses it with the real list."""
    import base64
    step = _workflow_step("Hash and sign latest.json")
    assert step["env"]["UPDATE_SIGNING_KEY"] == "${{ secrets.UPDATE_SIGNING_KEY }}"
    lines = [ln.strip() for ln in step["run"].strip().splitlines()]
    assert lines == ["/tmp/smoke/bin/python scripts/sign_release.py dist", "/tmp/smoke/bin/python scripts/sign_release.py --verify dist"]
    # the signature and the zip that carries it are made before the release is published
    names = [s.get("name") for s in yaml_steps()]
    assert names.index("Hash and sign latest.json") < names.index("The installer zip") < names.index("Publish the release")
    assert "dist/latest.json.sig" in _workflow_step("The installer zip")["run"]

    dist = _release(tmp_path, name="dist")
    (dist / "install.sh").write_text("#!/bin/sh\n")
    (dist / "research-brain-installer-9.0.0.zip").write_bytes(b"PK")
    pem = ("-----BEGIN PRIVATE KEY-----\n" + base64.b64encode(bytes.fromhex("302e020100300506032b657004220420") + signing.TEST_SEED).decode()
           + "\n-----END PRIVATE KEY-----\n")
    env = {**os.environ, "UPDATE_SIGNING_KEY": pem, "UPDATE_SIGNING_KEY_OLD": ""}

    def run(line):
        args = line.split()[1:]
        args[-1] = str(dist)
        return subprocess.run([sys.executable, *args], cwd=ROOT, env=env, capture_output=True, text=True, timeout=120)
    r = run(lines[0])
    assert r.returncode == 0 and signing.TEST_PUBLIC in r.stdout, r.stderr
    assert signing.TEST_SEED.hex() not in r.stdout + r.stderr and "PRIVATE" not in r.stdout + r.stderr
    info = json.loads((dist / "latest.json").read_text(encoding="utf-8"))
    assert set(info["sha256"]) == {WHEEL, "constraints.txt", "install.sh"}  # every file but latest.json, its signature and the zip
    assert info["sha256"][WHEEL] == hashlib.sha256((dist / WHEEL).read_bytes()).hexdigest()
    # the workflow's own check uses the keys the app ships: a release signed with any other key is not published
    r = run(lines[1])
    assert r.returncode == 1 and "REFUSED" in r.stdout and "doesn't accept" in r.stdout
    # with the key accepted, the app installs from it
    upd.set_source(str(dist))
    got = upd.fetch()
    assert got["signed"] is True
    assert Path(upd.prepare(got)["wheel"]).is_file()
    import sign_release
    assert sign_release.verify_folder(dist) == ""
    (dist / "install.sh").write_text("#!/bin/sh\necho changed\n")
    assert "install.sh doesn't match the hash" in sign_release.verify_folder(dist)
    # no key: nothing is signed, and the step fails
    r = subprocess.run([sys.executable, "scripts/sign_release.py", str(dist)], cwd=ROOT, env={**env, "UPDATE_SIGNING_KEY": ""},
                       capture_output=True, text=True, timeout=120)
    assert r.returncode == 1 and "UPDATE_SIGNING_KEY isn't set" in r.stderr


def yaml_steps():
    import yaml
    return yaml.safe_load((ROOT / ".github" / "workflows" / "release.yml").read_text(encoding="utf-8"))["jobs"]["release"]["steps"]


def test_signing_gives_the_same_bytes_with_and_without_the_cryptography_package(tmp_path, monkeypatch):
    pytest.importorskip("cryptography")
    import sign_release
    from research_brain import ed25519
    pub, sig = sign_release._sign(signing.TEST_SEED, b"latest.json")
    assert pub.hex() == signing.TEST_PUBLIC and sig == ed25519.sign(signing.TEST_SEED, b"latest.json")
    monkeypatch.setitem(sys.modules, "cryptography.hazmat.primitives.asymmetric.ed25519", None)  # as if it weren't installed
    assert sign_release._sign(signing.TEST_SEED, b"latest.json") == (pub, sig)


@pytest.mark.skipif(os.name == "nt" or not shutil.which("openssl"), reason="openssl")
def test_openssl_reads_the_key_file_and_agrees_on_the_signature(tmp_path):
    """The key file is what `openssl genpkey -algorithm ed25519` writes, and the signature is plain Ed25519: openssl
    verifies it (where this computer's openssl knows Ed25519)."""
    import sign_release
    made = subprocess.run(["openssl", "genpkey", "-algorithm", "ed25519", "-out", str(tmp_path / "k.pem")], capture_output=True)
    if made.returncode != 0:
        pytest.skip("this openssl has no Ed25519")
    dist = _release(tmp_path, (tmp_path / "k.pem").read_text(), name="dist")
    pub_hex, sig_hex = (dist / "latest.json.sig").read_text().split()
    der = subprocess.run(["openssl", "pkey", "-in", str(tmp_path / "k.pem"), "-pubout", "-outform", "DER"], capture_output=True, check=True).stdout
    assert der[-32:].hex() == pub_hex
    subprocess.run(["openssl", "pkey", "-in", str(tmp_path / "k.pem"), "-pubout", "-out", str(tmp_path / "pub.pem")], check=True, capture_output=True)
    (tmp_path / "sig.bin").write_bytes(bytes.fromhex(sig_hex))
    r = subprocess.run(["openssl", "pkeyutl", "-verify", "-pubin", "-inkey", str(tmp_path / "pub.pem"), "-rawin", "-in", str(dist / "latest.json"),
                        "-sigfile", str(tmp_path / "sig.bin")], capture_output=True, text=True)
    if "rawin" in (r.stderr or "") and r.returncode != 0 and "Signature Verified" not in r.stdout:
        pytest.skip("this openssl can't verify a raw Ed25519 message")
    assert "Signature Verified Successfully" in r.stdout, r.stderr
    # a new key is made owner-only and never written over
    key = tmp_path / "keys" / "new.pem"
    pub = sign_release.new_key(key)
    assert oct(key.stat().st_mode & 0o777) == "0o600" and sign_release._sign(sign_release.seed_of(key.read_text()), b"")[0].hex() == pub
    with pytest.raises(SystemExit):
        sign_release.new_key(key)


@pytest.mark.skipif(os.name == "nt" or not shutil.which("bash"), reason="bash installer")
def test_install_sh_installs_nothing_when_a_file_is_not_the_one_latest_json_describes(tmp_path):
    """The installer checks the wheel and constraints.txt against latest.json's hashes before it installs, and gets one
    exact uv, whose installer script it checks before running it."""
    import stat
    lab = _release(tmp_path, signing.TEST_KEY, name="Lab Drive")
    shutil.copy(ROOT / "install.sh", lab / "install.sh")
    home, binx = tmp_path / "home", tmp_path / "bin"
    home.mkdir(); binx.mkdir()
    log = tmp_path / "uv-args.txt"
    uv = binx / "uv"
    uv.write_text(f'#!/bin/bash\nfor a in "$@"; do echo "$a" >> "{log}"; done\nexit 0\n')
    uv.chmod(uv.stat().st_mode | stat.S_IEXEC)
    rb = home / ".local" / "bin"
    rb.mkdir(parents=True)
    (rb / "research-brain").write_text("#!/bin/bash\necho research_brain 9.0.0\n")
    (rb / "research-brain").chmod(0o755)
    env = {"HOME": str(home), "PATH": f"{binx}:/usr/bin:/bin", "RB_NO_DESKTOP": "1", "TMPDIR": str(tmp_path)}

    def install():
        log.unlink(missing_ok=True)
        return subprocess.run(["bash", str(lab / "install.sh")], cwd=lab, env=env, capture_output=True, text=True, timeout=60)
    for name in (WHEEL, "constraints.txt"):
        good = (lab / name).read_bytes()
        (lab / name).write_bytes(good + b"\n# changed")
        r = install()
        assert r.returncode == 2 and f"{name} in" in r.stderr and "SHA-256" in r.stderr and not log.exists(), (name, r.stderr)
        (lab / name).write_bytes(good)
    s = (ROOT / "install.sh").read_text(encoding="utf-8")
    ps = (ROOT / "install.ps1").read_text(encoding="utf-8")
    import re
    v = re.search(r'UV_VERSION="(\d+\.\d+\.\d+)"', s).group(1)
    assert re.search(r'UV_INSTALLER_SHA256="[0-9a-f]{64}"', s) and f'$UvVersion = "{v}"' in ps and re.search(r'\$UvInstallerSha256 = "[0-9a-f]{64}"', ps)
    assert "astral.sh/uv/install" not in s + ps and "| sh" not in s and "| iex" not in ps  # nothing piped into a shell unchecked


@pytest.mark.skipif(os.name == "nt", reason="bash installer; Windows' own is the next test")
def test_install_sh_runs_uvs_installer_only_when_it_is_the_one_it_names(tmp_path):
    """install.sh, run with a download that is another file: it is not run. With the file it names, it is."""
    lab = _release(tmp_path, signing.TEST_KEY, name="lab")
    home, binx, ran = tmp_path / "home", tmp_path / "bin", tmp_path / "ran"
    home.mkdir(); binx.mkdir()
    script = f"touch '{ran}'\n"
    (tmp_path / "served").write_text(script)
    fakes = {"curl": f'while [ "$1" != -o ]; do shift; done; cp "{tmp_path / "served"}" "$2"'}  # what the network gives
    fakes.update({p: "exit 1" for p in ("python3", "python3.10", "python3.11", "python3.12", "python3.13")})  # it ends after uv
    for name, body in fakes.items():
        (binx / name).write_text(f"#!/bin/bash\n{body}\n")
        (binx / name).chmod(0o755)
    env = {"HOME": str(home), "PATH": f"{binx}:/usr/bin:/bin", "RB_NO_DESKTOP": "1", "TMPDIR": str(tmp_path)}
    if shutil.which("uv", path=env["PATH"]):
        pytest.skip("uv is installed for the whole system: the installer gets none")
    text = (ROOT / "install.sh").read_text(encoding="utf-8")

    def install(sh):
        (lab / "install.sh").write_text(sh, encoding="utf-8")
        return subprocess.run(["bash", str(lab / "install.sh")], cwd=lab, env=env, capture_output=True, text=True, timeout=60)
    r = install(text)
    assert "Installing uv" in r.stdout and "Couldn't install uv" in r.stdout and not ran.exists(), r
    import re
    install(re.sub(r'(?<=UV_INSTALLER_SHA256=")[0-9a-f]{64}', hashlib.sha256(script.encode()).hexdigest(), text))
    assert ran.exists()


@pytest.mark.skipif(os.name != "nt", reason="PowerShell installer")
def test_install_ps1_runs_uvs_installer_only_when_it_is_the_one_it_names(tmp_path):
    """The same for install.ps1, run as far as uv: Python and the app come after that."""
    import re
    ran, served = tmp_path / "ran", tmp_path / "served.ps1"
    served.write_text(f"New-Item -ItemType File -Path '{ran}'", encoding="utf-8")
    text = (ROOT / "install.ps1").read_text(encoding="utf-8")
    until_uv = text[:text.index("\n$Arch = ")]
    network = f"function Invoke-WebRequest {{ param([switch]$UseBasicParsing, $Uri, $OutFile) Copy-Item '{served}' $OutFile }}\n"
    system = os.path.join(os.environ["SystemRoot"], "System32")
    env = {**os.environ, "PATH": f"{system};{system}\\WindowsPowerShell\\v1.0", "RB_SOURCE": str(tmp_path / "app.whl"),
           "USERPROFILE": str(tmp_path / "home")}
    env.pop("RB_NO_UV", None)

    def install(ps):
        (tmp_path / "install.ps1").write_text(network + ps, encoding="utf-8")
        return subprocess.run(["powershell", "-ExecutionPolicy", "ByPass", "-NoProfile", "-File", str(tmp_path / "install.ps1")],
                              cwd=tmp_path, env=env, capture_output=True, text=True, timeout=100)
    r = install(until_uv)
    assert r.returncode == 0 and "Installing uv" in r.stdout and not ran.exists(), r
    r = install(re.sub(r'(?<=UvInstallerSha256 = ")[0-9a-f]{64}', hashlib.sha256(served.read_bytes()).hexdigest(), until_uv))
    assert ran.exists(), r
