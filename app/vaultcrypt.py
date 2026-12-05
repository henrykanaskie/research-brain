"""An optional passphrase for a library export (app/vaultzip.py): the zip, encrypted as a stream.

Nothing here is new cryptography. The key comes from the passphrase with scrypt; the data is sealed with
AES-256-GCM in fixed chunks, the STREAM construction (Hoang, Reyhanitabar, Rogaway, Vizar 2015; the layout Tink
uses for AES-GCM streaming): every chunk has its own nonce, made of a random prefix, the chunk's number, and a
last byte that is 1 only for the final chunk. So a chunk moved, repeated or removed, or a file cut short, fails
to open. The whole header is authenticated with every chunk (associated data), so its numbers cannot be changed.

The file:
    magic       8 bytes   b"RBVAULT\\x00"
    version     1 byte    1
    kdf         1 byte    1 = scrypt
    log2(n)     1 byte    scrypt work factor (17: n = 131072)
    r           4 bytes   big-endian (8)
    p           4 bytes   big-endian (1)
    chunk size  4 bytes   big-endian, plaintext bytes per chunk (1 MiB)
    salt len    1 byte    then the salt (16 random bytes)
    prefix      7 bytes   random nonce prefix
    chunks                each: ciphertext of up to `chunk size` bytes, then the 16-byte GCM tag
    nonce of chunk i = prefix (7) + i as 4 bytes big-endian + (1 if it is the last chunk else 0)

The numbers are in the header so they can be raised later; on reading they are bounded, so a hostile file cannot
ask for absurd memory or time. A forgotten passphrase cannot be recovered: there is no other key.
The passphrase is normalised to Unicode NFC and encoded as UTF-8, so the same typed text opens the file on
another computer.
"""
from __future__ import annotations

import os
import struct
import unicodedata
from pathlib import Path

MAGIC = b"RBVAULT\x00"
VERSION = 1
KDF_SCRYPT = 1
EXT = ".rbvault"  # the file name of an encrypted export ends with this
LOG2_N, R, P = 17, 8, 1
CHUNK = 1 << 20
SALT_LEN = 16
PREFIX_LEN = 7
TAG = 16
# what a file may ask for when it is read
MIN_LOG2_N, MAX_LOG2_N = 14, 20
MAX_R, MAX_P = 32, 16
MAX_KDF_MEM = 1 << 30  # scrypt needs about 128 * n * r bytes
MIN_CHUNK, MAX_CHUNK = 1 << 10, 16 << 20
MIN_SALT, MAX_SALT = 16, 64
MAX_CHUNKS = 1 << 32  # the chunk number is 4 bytes
_FIXED = struct.Struct(">8sBBBIIIB")

WRONG = "Wrong passphrase, or the file is damaged"


class VaultCryptError(ValueError):
    """The file is not an encrypted export, or it cannot be opened."""


class WrongPassphrase(VaultCryptError):
    """The first chunk did not open: the passphrase is wrong or the file is damaged (GCM cannot tell which)."""


def is_encrypted(head: bytes) -> bool:
    return head[:len(MAGIC)] == MAGIC


def file_is_encrypted(path: Path) -> bool:
    try:
        with open(path, "rb") as f:
            return is_encrypted(f.read(len(MAGIC)))
    except OSError:
        return False


def _key(passphrase: str, salt: bytes, log2n: int, r: int, p: int) -> bytes:
    from cryptography.hazmat.primitives.kdf.scrypt import Scrypt
    if not isinstance(passphrase, str) or not passphrase:
        raise VaultCryptError("A passphrase is needed")
    secret = unicodedata.normalize("NFC", passphrase).encode("utf-8")
    return Scrypt(salt=salt, length=32, n=1 << log2n, r=r, p=p).derive(secret)


def _nonce(prefix: bytes, i: int, last: bool) -> bytes:
    return prefix + struct.pack(">IB", i, 1 if last else 0)


def _read_header(f) -> tuple[bytes, int, int, int, int, bytes, bytes]:
    """(the header's bytes, log2n, r, p, chunk size, salt, nonce prefix), every number checked."""
    fixed = f.read(_FIXED.size)
    if len(fixed) < _FIXED.size or not is_encrypted(fixed):
        raise VaultCryptError("That file isn't an encrypted research brain export")
    _magic, version, kdf, log2n, r, p, chunk, salt_len = _FIXED.unpack(fixed)
    if version != VERSION or kdf != KDF_SCRYPT:
        raise VaultCryptError("This encrypted export was made by a newer research brain; update the app to open it")
    if not (MIN_LOG2_N <= log2n <= MAX_LOG2_N and 1 <= r <= MAX_R and 1 <= p <= MAX_P
            and 128 * (1 << log2n) * r <= MAX_KDF_MEM and MIN_CHUNK <= chunk <= MAX_CHUNK
            and MIN_SALT <= salt_len <= MAX_SALT):
        raise VaultCryptError("The encrypted export's settings are out of range; the file is damaged or not from "
                              "research brain")
    rest = f.read(salt_len + PREFIX_LEN)
    if len(rest) < salt_len + PREFIX_LEN:
        raise VaultCryptError("The encrypted export is cut short")
    return fixed + rest, log2n, r, p, chunk, rest[:salt_len], rest[salt_len:]


def _unlink(p: Path) -> None:
    try:
        p.unlink()
    except OSError:
        pass


def encrypt_file(src: Path, dest: Path, passphrase: str, *, log2n: int = LOG2_N, r: int = R, p: int = P,
                 chunk: int = CHUNK) -> None:
    """Write `src`, encrypted with `passphrase`, to `dest`. Nothing is left at `dest` if it fails."""
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    src, dest = Path(src), Path(dest)
    salt, prefix = os.urandom(SALT_LEN), os.urandom(PREFIX_LEN)
    header = _FIXED.pack(MAGIC, VERSION, KDF_SCRYPT, log2n, r, p, chunk, len(salt)) + salt + prefix
    aead = AESGCM(_key(passphrase, salt, log2n, r, p))
    tmp = dest.with_name(dest.name + ".tmp")
    try:
        with open(src, "rb") as fin, open(tmp, "wb") as out:
            out.write(header)
            i, block = 0, fin.read(chunk)
            while True:
                nxt = fin.read(chunk) if len(block) == chunk else b""
                last = not nxt
                if i >= MAX_CHUNKS:
                    raise VaultCryptError("The export is too large to encrypt")
                out.write(aead.encrypt(_nonce(prefix, i, last), block, header))
                if last:
                    break
                i, block = i + 1, nxt
        from . import fsio  # Windows: retried while a scanner or sync client holds the file
        fsio.replace(tmp, dest)
    except BaseException:
        _unlink(tmp)
        raise


def decrypt_file(src: Path, dest: Path, passphrase: str) -> None:
    """Write the contents of the encrypted export `src` to `dest`. Raises WrongPassphrase when the first chunk
    does not open, VaultCryptError when the file is not an encrypted export or is damaged further in. Nothing is
    left at `dest` if it fails: the plain bytes only appear there once every chunk has been checked."""
    from cryptography.exceptions import InvalidTag
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    src, dest = Path(src), Path(dest)
    tmp = dest.with_name(dest.name + ".tmp")
    try:
        with open(src, "rb") as fin:
            header, log2n, r, p, chunk, salt, prefix = _read_header(fin)
            aead = AESGCM(_key(passphrase, salt, log2n, r, p))
            sealed = chunk + TAG
            with open(tmp, "wb") as out:
                i, block = 0, fin.read(sealed)
                while True:
                    nxt = fin.read(sealed) if len(block) == sealed else b""
                    last = not nxt
                    if len(block) < TAG or i >= MAX_CHUNKS:
                        raise WrongPassphrase(WRONG) if i == 0 else VaultCryptError(
                            "The encrypted export is damaged or cut short")
                    try:
                        out.write(aead.decrypt(_nonce(prefix, i, last), block, header))
                    except InvalidTag:
                        if i == 0:
                            raise WrongPassphrase(WRONG) from None
                        raise VaultCryptError("The encrypted export is damaged or cut short") from None
                    if last:
                        break
                    i, block = i + 1, nxt
        from . import fsio  # Windows: retried while a scanner or sync client holds the file
        fsio.replace(tmp, dest)
    except BaseException:
        _unlink(tmp)
        raise
