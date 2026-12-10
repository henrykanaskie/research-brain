"""The public keys whose signature on a release's latest.json this version accepts (app/updates.py).

Ed25519 public keys, 64 hex digits each. The matching private key is not in this repository: it is the
repository secret UPDATE_SIGNING_KEY, which only .github/workflows/release.yml reads, and the owner's copy.
More than one key is listed while a key is being replaced (docs/releasing.md, "The update signing key").
Nothing else adds to this list: no setting, no environment variable, no file in the data folder.
"""

KEYS: tuple[str, ...] = (
    "4ab343e37cd18571edab6fc6a72a60cca74aa7c244147fd22a69c4f0459cadb0",  # 2026-12, the first key
)
