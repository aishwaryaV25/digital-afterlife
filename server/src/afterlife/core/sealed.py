"""How a file looks before it is cut into pieces for the nodes: compressed if that helps, then encrypted.

Each file has a random key of its own, which is stored next to it, locked with a key that only the vault has.
Whoever holds pieces, or all of them, learns how long the result is and nothing of what is in it.

    offset  0   8 bytes   b"DAPSEAL1"
            8   1 byte    0: as it was, 1: a zlib stream
            9   32 bytes  salt
            41  ...       chunks of 1 MiB, the last one shorter or as long, each followed by its 16-byte tag

    chunk key   HKDF-SHA256(file key, salt, b"digital-afterlife/sealed/1" + the 9 bytes before the salt)
    chunk       AES-256-GCM, nonce = number of the chunk (11 bytes, big-endian) + 1 for the last, otherwise 0

This is the STREAM construction, which age uses as well: chunks that were changed, swapped, repeated or cut
off at the end do not open. The salt depends on the file key and the content, so the same content makes the
same bytes again, which heals a node that lost a piece, and no key ever encrypts two different contents.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import os
import zlib
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

FORM = "digital-afterlife/sealed/1"
MAGIC = b"DAPSEAL1"
AS_IT_WAS, ZLIB = 0, 1
CHUNK = 1 << 20
TAG, SALT, NONCE = 16, 32, 12
HEADER = len(MAGIC) + 1 + SALT
SAMPLE = 64 << 10
WORTH_IT = 0.95
"""Compressed content is only used if it is smaller than this share of the original."""


class CannotOpen(Exception):
    """The content or its key was changed, or this is the wrong key."""


class Different(Exception):
    """What was read is not what the caller said it would be."""


@dataclass(frozen=True)
class Sealed:
    path: Path
    size: int
    sha256: str


def new_key() -> bytes:
    return AESGCM.generate_key(256)


class KeyLock:
    """Locks the keys of files with one key, so that they can lie next to what they open."""

    def __init__(self, secret: bytes) -> None:
        self._cipher = AESGCM(secret)

    @staticmethod
    def _about(sha256: str) -> bytes:
        return f"{FORM} key of {sha256}".encode()

    def lock(self, key: bytes, sha256: str) -> str:
        """A locked key only opens together with the digest of the file it is for."""
        nonce = os.urandom(NONCE)
        return base64.b64encode(nonce + self._cipher.encrypt(nonce, key, self._about(sha256))).decode()

    def open(self, locked: str, sha256: str) -> bytes:
        try:
            raw = base64.b64decode(locked, validate=True)
            return self._cipher.decrypt(raw[:NONCE], raw[NONCE:], self._about(sha256))
        except (InvalidTag, ValueError, binascii.Error) as error:
            raise CannotOpen("the key of this file does not open with the key of this vault") from error


def _cipher(key: bytes, start: bytes, salt: bytes) -> AESGCM:
    info = FORM.encode() + start
    return AESGCM(HKDF(algorithm=hashes.SHA256(), length=32, salt=salt, info=info).derive(key))


def _nonce(number: int, last: bool) -> bytes:
    return number.to_bytes(NONCE - 1, "big") + bytes([last])


def _chunks(stream: BinaryIO, size: int) -> Iterator[tuple[bytes, bool]]:
    """Each chunk, and whether it is the last. There is always one, even if it is empty."""
    chunk = stream.read(size)
    while True:
        following = stream.read(size)
        yield chunk, not following
        if not following:
            return
        chunk = following


def _promising(source: Path) -> bool:
    """Whether samples get smaller. Photos, films and archives do not, and it would take long to find out."""
    size = source.stat().st_size
    seen = shrunk = 0
    with source.open("rb") as stream:
        for offset in sorted({0, max(0, size // 2 - SAMPLE // 2), max(0, size - SAMPLE)}):
            stream.seek(offset)
            sample = stream.read(SAMPLE)
            seen += len(sample)
            shrunk += len(zlib.compress(sample, 6))
    return shrunk < seen * WORTH_IT


def _compress(source: Path, sha256: str, target: Path) -> str:
    """Returns the digest of what was written."""
    before, after, machine = hashlib.sha256(), hashlib.sha256(), zlib.compressobj(6)
    with source.open("rb") as stream, target.open("wb") as output:
        while data := stream.read(CHUNK):
            before.update(data)
            piece = machine.compress(data)
            after.update(piece)
            output.write(piece)
        piece = machine.flush()
        after.update(piece)
        output.write(piece)
    if before.hexdigest() != sha256:
        raise Different("the file changed before it was encrypted")
    return after.hexdigest()


def seal(source: Path, sha256: str, key: bytes, folder: Path) -> Sealed:
    """Encrypt a file whose digest is known. Raises Different if it turns out to be another one."""
    payload, digest, form = source, sha256, AS_IT_WAS
    if _promising(source):
        smaller = folder / "compressed"
        smaller_digest = _compress(source, sha256, smaller)
        if smaller.stat().st_size < source.stat().st_size * WORTH_IT:
            payload, digest, form = smaller, smaller_digest, ZLIB
    start = MAGIC + bytes([form])
    salt = hmac.digest(key, FORM.encode() + start + bytes.fromhex(digest), "sha256")
    cipher, read, written = _cipher(key, start, salt), hashlib.sha256(), hashlib.sha256()
    target = folder / "sealed"
    with payload.open("rb") as stream, target.open("wb") as output:
        written.update(start + salt)
        output.write(start + salt)
        for number, (chunk, last) in enumerate(_chunks(stream, CHUNK)):
            read.update(chunk)
            closed = cipher.encrypt(_nonce(number, last), chunk, None)
            written.update(closed)
            output.write(closed)
    if read.hexdigest() != digest:
        # Nothing of this may leave the vault: the salt belongs to other content.
        target.unlink()
        raise Different("the file changed while it was encrypted")
    return Sealed(target, target.stat().st_size, written.hexdigest())


def unseal(source: Path, key: bytes, size: int, target: Path) -> str:
    """Decrypt into target and return the digest of what was written. No more than size bytes are."""
    result, total = hashlib.sha256(), 0
    try:
        with source.open("rb") as stream, target.open("wb") as output:
            header = stream.read(HEADER)
            start, salt = header[: len(MAGIC) + 1], header[len(MAGIC) + 1 :]
            if len(header) != HEADER or not start.startswith(MAGIC) or start[-1] not in (AS_IT_WAS, ZLIB):
                raise CannotOpen("this is not an encrypted file of a kind known here")
            cipher = _cipher(key, start, salt)
            machine = zlib.decompressobj() if start[-1] == ZLIB else None

            def put(data: bytes) -> None:
                nonlocal total
                total += len(data)
                if total > size:
                    raise CannotOpen("there is more in this file than there should be")
                result.update(data)
                output.write(data)

            for number, (closed, last) in enumerate(_chunks(stream, CHUNK + TAG)):
                data = cipher.decrypt(_nonce(number, last), closed, None)
                if machine is None:
                    put(data)
                    continue
                while data:
                    put(machine.decompress(data, CHUNK))
                    data = machine.unconsumed_tail
            if machine is not None:
                put(machine.flush())
                if not machine.eof:
                    raise CannotOpen("the end of this file is missing")
    except (InvalidTag, zlib.error) as error:
        raise CannotOpen("this file was changed, or this is not its key") from error
    if total != size:
        raise CannotOpen("there is less in this file than there should be")
    return result.hexdigest()
