"""A throwaway signing key for tests, and the release workflow's own signing step (scripts/sign_release.py).

The app accepts only the keys in app/update_keys.py. A test puts TEST_PUBLIC there for its own run (accept_test_key);
tests/fake_releases.py writes it into the made-up builds it makes. The real app never holds it
(tests/test_update_signing.py checks the list)."""
import hashlib
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT))

import sign_release  # noqa: E402
from research_brain import ed25519  # noqa: E402

TEST_SEED = hashlib.sha256(b"research brain tests: not a secret").digest()
TEST_KEY = TEST_SEED.hex()                      # as $UPDATE_SIGNING_KEY holds it
TEST_PUBLIC = ed25519.public_key(TEST_SEED).hex()
OTHER_KEY = hashlib.sha256(b"research brain tests: a key nobody accepts").hexdigest()


def sign(folder, key: str = TEST_KEY, *more: str) -> None:
    """Hash and sign a release folder exactly as the release workflow does."""
    sign_release.sign_folder(Path(folder), [key, *more])


def accept_test_key(monkeypatch) -> None:
    set_keys(monkeypatch, TEST_PUBLIC)


def set_keys(monkeypatch, *public: str) -> None:
    import importlib  # the module as loaded now: tests load the app afresh, and the package keeps the old one as an attribute
    monkeypatch.setattr(importlib.import_module("research_brain.update_keys"), "KEYS", tuple(public))
