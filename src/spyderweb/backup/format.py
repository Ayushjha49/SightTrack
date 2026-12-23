"""The encrypted backup file.

Each backup is encrypted to the backup's public key, so the server can make backups without
the backup password, which is never saved. A file is laid out as:

    MAGIC, header length (4 bytes), header (JSON), then chunks

The header says how the file was made, and holds the public key, the private key sealed
with the backup password (scrypt, then AES-256-GCM), and this file's own AES-256-GCM key,
wrapped for the public key (X25519, then HKDF-SHA256). Each chunk is

    length (4 bytes), last-chunk flag (1 byte), AES-256-GCM ciphertext

encrypted with the file's key, numbered from 0 (the number is the nonce), and bound to the
header, its number and the flag. So a changed header or chunk, chunks in another order, a
file cut short, or anything added after the last chunk is refused when the file is read.
"""

from __future__ import annotations

import base64
import hashlib
import io
import json
import secrets
from collections.abc import Iterator
from typing import BinaryIO

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey, X25519PublicKey
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt

MAGIC = b"SIGHTTRACK BACKUP\n"
FORMAT = 1
CHUNK_SIZE = 1 << 20
HEADER_MAX = 1 << 20
# Opening the private key: about half a second and 128 MiB, so guessing is slow.
SCRYPT_N, SCRYPT_R, SCRYPT_P = 2**17, 8, 1

WRONG_PASSWORD = "That password doesn’t open this backup."
DAMAGED = "This backup has been changed or damaged, so it can’t be used."
CUT_SHORT = "This backup is incomplete (it ends too early), so it can’t be used."
NOT_A_BACKUP = "This isn’t a SightTrack backup."
NEWER_FORMAT = "This backup was made by a newer version of SightTrack. Update SightTrack first."

_RAW = serialization.Encoding.Raw
_RAW_PUBLIC = serialization.PublicFormat.Raw
_RAW_PRIVATE = serialization.PrivateFormat.Raw
_NO_ENCRYPTION = serialization.NoEncryption()


class BackupError(Exception):
    """A backup that can't be made or opened. The message is for people."""


def _b64(data: bytes) -> str:
    return base64.b64encode(data).decode()


def _unb64(text: str) -> bytes:
    return base64.b64decode(text, validate=True)


def _password_key(password: str, salt: bytes, n: int, r: int, p: int) -> bytes:
    return Scrypt(salt=salt, length=32, n=n, r=r, p=p).derive(password.encode())


def new_keys(password: str) -> dict:
    """A new key pair: the public key, and the private key sealed with `password`."""
    private = X25519PrivateKey.generate()
    public = private.public_key().public_bytes(_RAW, _RAW_PUBLIC)
    salt, nonce = secrets.token_bytes(16), secrets.token_bytes(12)
    sealing = _password_key(password, salt, SCRYPT_N, SCRYPT_R, SCRYPT_P)
    raw = private.private_bytes(_RAW, _RAW_PRIVATE, _NO_ENCRYPTION)
    sealed = AESGCM(sealing).encrypt(nonce, raw, b"sighttrack private key" + public)
    return {
        "public": _b64(public),
        "private": {
            "kdf": "scrypt",
            "n": SCRYPT_N,
            "r": SCRYPT_R,
            "p": SCRYPT_P,
            "salt": _b64(salt),
            "nonce": _b64(nonce),
            "sealed": _b64(sealed),
        },
    }


def open_private_key(keys: dict, password: str) -> X25519PrivateKey:
    try:
        public = _unb64(keys["public"])
        sealed = keys["private"]
        if sealed["kdf"] != "scrypt":
            raise BackupError(NEWER_FORMAT)
        n, r, p = int(sealed["n"]), int(sealed["r"]), int(sealed["p"])
        if n > 2**20 or r > 16 or p > 4:  # never let a file make us use gigabytes
            raise BackupError(DAMAGED)
        sealing = _password_key(password, _unb64(sealed["salt"]), n, r, p)
        raw = AESGCM(sealing).decrypt(
            _unb64(sealed["nonce"]), _unb64(sealed["sealed"]), b"sighttrack private key" + public
        )
    except InvalidTag:
        raise BackupError(WRONG_PASSWORD) from None
    except (KeyError, TypeError, ValueError):
        raise BackupError(DAMAGED) from None
    private = X25519PrivateKey.from_private_bytes(raw)
    if private.public_key().public_bytes(_RAW, _RAW_PUBLIC) != public:
        raise BackupError(DAMAGED)
    return private


def _wrapping_key(shared: bytes, ephemeral: bytes, public: bytes) -> bytes:
    info = b"sighttrack backup file key" + ephemeral + public
    return HKDF(algorithm=hashes.SHA256(), length=32, salt=None, info=info).derive(shared)


def _chunk_aad(header_hash: bytes, index: int, last: bool) -> bytes:
    return header_hash + index.to_bytes(8, "big") + (b"\x01" if last else b"\x00")


def _nonce(index: int) -> bytes:
    return index.to_bytes(12, "big")  # the file's key is used for this file only


class EncryptingWriter(io.RawIOBase):
    """Write a backup to `out`: what is written here is encrypted in chunks."""

    def __init__(self, out: BinaryIO, keys: dict, about: dict) -> None:
        super().__init__()
        self._out = out
        public = _unb64(keys["public"])
        file_key = AESGCM.generate_key(bit_length=256)
        ephemeral = X25519PrivateKey.generate()
        ephemeral_public = ephemeral.public_key().public_bytes(_RAW, _RAW_PUBLIC)
        shared = ephemeral.exchange(X25519PublicKey.from_public_bytes(public))
        wrap_nonce = secrets.token_bytes(12)
        wrapped = AESGCM(_wrapping_key(shared, ephemeral_public, public)).encrypt(
            wrap_nonce, file_key, b"sighttrack file key"
        )
        header = {
            **about,
            "format": FORMAT,
            "chunk_size": CHUNK_SIZE,
            "keys": keys,
            "file_key": {
                "ephemeral": _b64(ephemeral_public),
                "nonce": _b64(wrap_nonce),
                "wrapped": _b64(wrapped),
            },
        }
        header_bytes = json.dumps(header, sort_keys=True).encode()
        start = MAGIC + len(header_bytes).to_bytes(4, "big") + header_bytes
        out.write(start)
        self._header_hash = hashlib.sha256(start).digest()
        self._aes = AESGCM(file_key)
        self._index = 0
        self._buffer = bytearray()
        self._finished = False

    def writable(self) -> bool:
        return True

    def write(self, data) -> int:
        self._buffer += data
        while len(self._buffer) > CHUNK_SIZE:  # keep some back: the last chunk is marked
            self._emit(bytes(self._buffer[:CHUNK_SIZE]), last=False)
            del self._buffer[:CHUNK_SIZE]
        return len(data)

    def _emit(self, plain: bytes, last: bool) -> None:
        sealed = self._aes.encrypt(
            _nonce(self._index), plain, _chunk_aad(self._header_hash, self._index, last)
        )
        self._out.write(len(sealed).to_bytes(4, "big") + (b"\x01" if last else b"\x00") + sealed)
        self._index += 1

    def finish(self) -> None:
        """Write the last chunk. Without it the file is refused as cut short."""
        if not self._finished:
            self._emit(bytes(self._buffer), last=True)
            self._buffer.clear()
            self._finished = True

    def close(self) -> None:  # tarfile closes its file; the last chunk is written by finish()
        super().close()


def read_header(source: BinaryIO) -> tuple[dict, bytes]:
    """The header of a backup, and the hash every chunk is bound to."""
    start = source.read(len(MAGIC))
    if start != MAGIC:
        cut_short = start and MAGIC.startswith(start)
        raise BackupError(CUT_SHORT if cut_short else NOT_A_BACKUP)
    size_bytes = source.read(4)
    if len(size_bytes) < 4:
        raise BackupError(CUT_SHORT)
    size = int.from_bytes(size_bytes, "big")
    if size > HEADER_MAX:
        raise BackupError(DAMAGED)
    header_bytes = source.read(size)
    if len(header_bytes) < size:
        raise BackupError(CUT_SHORT)
    try:
        header = json.loads(header_bytes)
    except ValueError:
        raise BackupError(DAMAGED) from None
    if not isinstance(header, dict) or not isinstance(header.get("format"), int):
        raise BackupError(DAMAGED)
    if header["format"] > FORMAT:
        raise BackupError(NEWER_FORMAT)
    return header, hashlib.sha256(MAGIC + size_bytes + header_bytes).digest()


def decrypted_chunks(
    source: BinaryIO, header: dict, header_hash: bytes, private: X25519PrivateKey
) -> Iterator[bytes]:
    """Every chunk in order, each checked. Raises BackupError at the first problem, including
    a file that ends before its last chunk or goes on after it."""
    try:
        public = private.public_key().public_bytes(_RAW, _RAW_PUBLIC)
        file_key = header["file_key"]
        ephemeral = _unb64(file_key["ephemeral"])
        shared = private.exchange(X25519PublicKey.from_public_bytes(ephemeral))
        key = AESGCM(_wrapping_key(shared, ephemeral, public)).decrypt(
            _unb64(file_key["nonce"]), _unb64(file_key["wrapped"]), b"sighttrack file key"
        )
        aes = AESGCM(key)
        limit = int(header["chunk_size"]) + 16
    except (InvalidTag, KeyError, TypeError, ValueError):
        raise BackupError(DAMAGED) from None
    index = 0
    while True:
        lead = source.read(5)
        if len(lead) < 5:
            raise BackupError(CUT_SHORT)
        size, flag = int.from_bytes(lead[:4], "big"), lead[4]
        if size > limit or flag not in (0, 1):
            raise BackupError(DAMAGED)
        sealed = source.read(size)
        if len(sealed) < size:
            raise BackupError(CUT_SHORT)
        last = flag == 1
        try:
            plain = aes.decrypt(_nonce(index), sealed, _chunk_aad(header_hash, index, last))
        except InvalidTag:
            raise BackupError(DAMAGED) from None
        yield plain
        if last:
            if source.read(1):
                raise BackupError(DAMAGED)  # something was added after the end
            return
        index += 1


class ChunkReader(io.RawIOBase):
    """The decrypted contents of a backup as one stream, for tarfile."""

    def __init__(self, chunks: Iterator[bytes]) -> None:
        super().__init__()
        self._chunks = chunks
        self._buffer = b""
        self._done = False

    def readable(self) -> bool:
        return True

    def readinto(self, target) -> int:
        while not self._buffer and not self._done:
            try:
                self._buffer = next(self._chunks)
            except StopIteration:
                self._done = True
        size = min(len(target), len(self._buffer))
        target[:size] = self._buffer[:size]
        self._buffer = self._buffer[size:]
        return size

    def drain(self) -> None:
        """Read to the end, so every chunk is checked (tar may stop before the end)."""
        while self.read(CHUNK_SIZE):
            pass
