#!/usr/bin/env python3
"""Hash and sign a release folder, so the app can tell an update was published by this project.

    python scripts/sign_release.py DIST             write the SHA-256 of every file beside DIST/latest.json into it
                                                    ("sha256": {name: hex}), then sign latest.json's bytes with the
                                                    key in $UPDATE_SIGNING_KEY into DIST/latest.json.sig
    python scripts/sign_release.py --verify DIST    check DIST the way the app does, with the keys the app ships
                                                    (app/update_keys.py): exit 1 and say why if it would be refused
    python scripts/sign_release.py --new-key FILE   make a new key pair: the private key goes to FILE (owner-only),
                                                    the public key is printed, for app/update_keys.py

.github/workflows/release.yml runs the first two (the key is the repository secret UPDATE_SIGNING_KEY), and so do
tests/fake_releases.py and tests/test_update_signing.py, with keys of their own.

The key: an Ed25519 private key, as the PEM file `openssl genpkey -algorithm ed25519` writes, or as 64 hex digits.
$UPDATE_SIGNING_KEY_OLD, when set, signs as well: while a key is being replaced, a release carries both signatures
and apps that know either key accept it (docs/releasing.md, "The update signing key").

latest.json.sig is text, one line for each signature: the public key and the signature, in hex.
The installer zip is not hashed: it holds latest.json itself. Files in folders are not looked at.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from research_brain import ed25519  # noqa: E402

_PKCS8 = bytes.fromhex("302e020100300506032b657004220420")  # what comes before the 32 bytes in an Ed25519 key file
SKIP = ("latest.json", "latest.json.sig")


def seed_of(text: str) -> bytes:
    """The 32 secret bytes of a key given as PEM or as hex. Says nothing about the key when it can't be read."""
    text = (text or "").strip()
    if "BEGIN" in text:
        body = "".join(ln for ln in text.splitlines() if ln and not ln.startswith("-----"))
        try:
            der = base64.b64decode(body, validate=True)
        except ValueError:
            der = b""
        if len(der) == 48 and der.startswith(_PKCS8):
            return der[16:]
        raise SystemExit("The signing key isn't an Ed25519 private key (PKCS#8 PEM, as openssl genpkey writes).")
    try:
        seed = bytes.fromhex(text)
    except ValueError:
        seed = b""
    if len(seed) != 32:
        raise SystemExit("The signing key must be an Ed25519 private key: a PEM file's text, or 64 hex digits.")
    return seed


def _sign(seed: bytes, message: bytes) -> tuple[bytes, bytes]:
    """(public key, signature). With `cryptography` when it's installed (the release workflow installs it), else with
    app/ed25519.py; Ed25519 signatures don't depend on chance, so both give the same bytes (the tests compare them)."""
    try:
        from cryptography.hazmat.primitives import serialization
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    except ImportError:
        return ed25519.public_key(seed), ed25519.sign(seed, message)
    key = Ed25519PrivateKey.from_private_bytes(seed)
    return key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw), key.sign(message)


def hashed(dist: Path) -> dict[str, str]:
    out = {}
    for f in sorted(dist.iterdir()):
        if f.is_file() and f.name not in SKIP and not f.name.startswith("research-brain-installer-") and not f.name.startswith("."):
            out[f.name] = hashlib.sha256(f.read_bytes()).hexdigest()
    return out


def sign_folder(dist: Path, keys: list[str]) -> list[str]:
    """Hash and sign dist. keys: private keys as text, at least one. Returns the public keys that signed, in hex."""
    lj = dist / "latest.json"
    info = json.loads(lj.read_text(encoding="utf-8"))
    info["sha256"] = hashed(dist)
    wheel = info.get("wheel") or ""
    if wheel not in info["sha256"]:
        raise SystemExit(f"latest.json names {wheel or 'no wheel'}, which isn't in {dist}.")
    raw = (json.dumps(info, indent=1, ensure_ascii=False) + "\n").encode("utf-8")
    lines, pubs = [], []
    for k in keys:
        pub, sig = _sign(seed_of(k), raw)
        if not ed25519.verify(pub, raw, sig):
            raise SystemExit("The signature just made doesn't verify. Nothing was written.")
        if pub.hex() not in pubs:
            pubs.append(pub.hex())
            lines.append(f"{pub.hex()} {sig.hex()}\n")
    lj.write_bytes(raw)
    (dist / "latest.json.sig").write_text("".join(lines), encoding="ascii", newline="\n")
    return pubs


def verify_folder(dist: Path) -> str:
    """"" when the app would install from dist, else why not."""
    from research_brain import updates
    try:
        info = updates.signed_info((dist / "latest.json").read_bytes(), updates.read_signature(dist / "latest.json.sig"))
        if not info.get("signed"):
            return info.get("unsigned") or "It isn't signed."
        for name in (info.get("sha256") or {}):
            if not (dist / name).is_file():
                return f"{name} is named in latest.json but isn't in the folder."
            updates.check_hash(dist / name, info, name)
    except (OSError, ValueError, updates.UpdateError) as e:
        return str(e)
    return ""


def new_key(path: Path) -> str:
    if path.exists():
        raise SystemExit(f"{path} is already there. Move it away first: a key is never overwritten.")
    seed = os.urandom(32)
    pem = "-----BEGIN PRIVATE KEY-----\n" + base64.b64encode(_PKCS8 + seed).decode("ascii") + "\n-----END PRIVATE KEY-----\n"
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(path.parent, 0o700)
    except OSError:
        pass
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w", encoding="ascii") as f:
        f.write(pem)
    pub = _sign(seed, b"")[0].hex()
    pubfile = path.with_suffix(".pub")
    pubfile.write_text(pub + "\n", encoding="ascii")
    try:
        os.chmod(pubfile, 0o600)
    except OSError:
        pass
    return pub


def main(argv: list[str]) -> int:
    if len(argv) == 2 and argv[0] == "--new-key":
        print(new_key(Path(argv[1]).expanduser()))
        return 0
    if len(argv) == 2 and argv[0] == "--verify":
        why = verify_folder(Path(argv[1]))
        print(f"REFUSED: {why}" if why else "OK: signed by a key this app accepts, and every file matches its hash.")
        return 1 if why else 0
    if len(argv) != 1 or argv[0].startswith("-"):
        print(__doc__)
        return 2
    keys = [os.environ.get(n, "") for n in ("UPDATE_SIGNING_KEY", "UPDATE_SIGNING_KEY_OLD")]
    if not keys[0].strip():
        print("UPDATE_SIGNING_KEY isn't set (the repository secret with the update signing key): nothing was signed.", file=sys.stderr)
        return 1
    pubs = sign_folder(Path(argv[0]), [k for k in keys if k.strip()])
    print("Signed latest.json with " + ", ".join(pubs))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
