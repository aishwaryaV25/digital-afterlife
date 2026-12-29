"""Files in the age format (https://age-encryption.org/v1) for a key meant to withstand quantum computers.

age 1.3 and later make and open the same files. pyrage, which this project uses for other age files, does not
know these keys yet. Only the wrapping is written here. All of the cryptography is that of pyca/cryptography:

    age-encryption.org/v1
    -> mlkem768x25519 (what the two key exchanges need, 1120 bytes)
    (the file key, encrypted with HPKE: ML-KEM-768 and X25519 together, HKDF-SHA256, ChaCha20-Poly1305)
    --- (HMAC of everything above)
    (16 random bytes, then the content in parts of 64 KB, each with ChaCha20-Poly1305)

Whoever wants in without the key has to break both ML-KEM and X25519. The first is new and meant to withstand
quantum computers, the second is old and well tried.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import os
from collections.abc import Iterator
from dataclasses import dataclass, field

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.asymmetric.mlkem import MLKEM768PrivateKey, MLKEM768PublicKey
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey, X25519PublicKey
from cryptography.hazmat.primitives.ciphers.aead import ChaCha20Poly1305
from cryptography.hazmat.primitives.hashes import SHA256
from cryptography.hazmat.primitives.hpke import (
    AEAD,
    KDF,
    KEM,
    MLKEM768X25519PrivateKey,
    MLKEM768X25519PublicKey,
    Suite,
)
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

SECRET, PUBLIC = "age-secret-key-pq-", "age1pq"
"""What keys begin with, before the 1 that ends it. The secret one is written in capitals."""
_SUITE = Suite(KEM.MLKEM768_X25519, KDF.HKDF_SHA256, AEAD.CHACHA20_POLY1305)
_INFO = b"age-encryption.org/mlkem768x25519"
_VERSION = b"age-encryption.org/v1\n"
_STANZA = b"-> mlkem768x25519 "
_SHARE, _LOCKED = 1120, 32
_MLKEM_PUBLIC, _X25519_PUBLIC = 1184, 32
_PART, _TAG = 64 << 10, 16


class NotAKey(ValueError):
    pass


class CannotOpen(Exception):
    """Not for this key, damaged, or not such a file."""


# --- keys -----------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Identity:
    """The secret half: 32 random bytes, from which both private keys are worked out."""

    seed: bytes = field(repr=False)

    @classmethod
    def generate(cls) -> Identity:
        return cls(os.urandom(32))

    @classmethod
    def from_str(cls, text: str) -> Identity:
        seed = _from_bech32(SECRET, text)
        if len(seed) != 32:
            raise NotAKey("it is too long or too short")
        return cls(seed)

    def __str__(self) -> str:
        return _to_bech32(SECRET, self.seed).upper()

    def _private(self) -> tuple[MLKEM768PrivateKey, X25519PrivateKey]:
        both = hashlib.shake_256(self.seed).digest(96)
        return MLKEM768PrivateKey.from_seed_bytes(both[:64]), X25519PrivateKey.from_private_bytes(both[64:])

    def to_public(self) -> str:
        """The recipient. About 2000 letters, because the public key of ML-KEM is that large."""
        halves = [half.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw) for half in self._private()]
        return _to_bech32(PUBLIC, b"".join(halves))


def _public(recipient: str) -> MLKEM768X25519PublicKey:
    raw = _from_bech32(PUBLIC, recipient)
    if len(raw) != _MLKEM_PUBLIC + _X25519_PUBLIC:
        raise NotAKey("it is too long or too short")
    try:
        return MLKEM768X25519PublicKey(
            MLKEM768PublicKey.from_public_bytes(raw[:_MLKEM_PUBLIC]),
            X25519PublicKey.from_public_bytes(raw[_MLKEM_PUBLIC:]),
        )
    except ValueError as error:
        raise NotAKey(str(error)) from error


# --- files ----------------------------------------------------------------------------------------------


def encrypt(plain: bytes, recipient: str) -> bytes:
    file_key, nonce = os.urandom(16), os.urandom(16)
    made = _SUITE.encrypt(file_key, _public(recipient), _INFO)
    share, locked = made[:_SHARE], made[_SHARE:]
    header = _VERSION + _STANZA + _base64(share) + b"\n" + _base64(locked) + b"\n---"
    cipher = ChaCha20Poly1305(_derive(file_key, nonce, b"payload"))
    parts = [plain[at : at + _PART] for at in range(0, len(plain), _PART)] or [b""]
    content = (
        cipher.encrypt(number, part, None) for number, part in zip(_numbers(len(parts)), parts, strict=True)
    )
    return header + b" " + _base64(_mac(file_key, header)) + b"\n" + nonce + b"".join(content)


def decrypt(sealed: bytes, identity: Identity) -> bytes:
    try:
        # Files for several keys, which age can make too, are not needed here and count as not for this one.
        version, stanza, body, end, content = sealed.split(b"\n", 4)
        if version + b"\n" != _VERSION or not stanza.startswith(_STANZA) or not end.startswith(b"--- "):
            raise CannotOpen("not a file for such a key")
        share, locked = _unbase64(stanza[len(_STANZA) :]), _unbase64(body)
        if len(share) != _SHARE or len(locked) != _LOCKED:
            raise CannotOpen("the beginning is damaged")
        private = MLKEM768X25519PrivateKey(*identity._private())
        file_key = _SUITE.decrypt(share + locked, private, _INFO)
        header = b"\n".join((version, stanza, body, b"---"))
        if not hmac.compare_digest(_mac(file_key, header), _unbase64(end[4:])):
            raise CannotOpen("the beginning was changed")
        nonce, content = content[:16], content[16:]
        cipher = ChaCha20Poly1305(_derive(file_key, nonce, b"payload"))
        step = _PART + _TAG
        parts = [content[at : at + step] for at in range(0, len(content), step)]
        plain = [
            cipher.decrypt(number, part, None)
            for number, part in zip(_numbers(len(parts)), parts, strict=True)
        ]
    except (InvalidTag, ValueError) as error:
        raise CannotOpen("another key, or damaged") from error
    if not plain or (len(plain) > 1 and not plain[-1]):
        raise CannotOpen("the end is missing")
    return b"".join(plain)


def _numbers(parts: int) -> Iterator[bytes]:
    """The nonces. The last part has a mark, so that a file cut short does not pass for a whole one."""
    for number in range(parts):
        yield number.to_bytes(11, "big") + bytes([number == parts - 1])


def _derive(file_key: bytes, salt: bytes, purpose: bytes) -> bytes:
    return HKDF(SHA256(), 32, salt, purpose).derive(file_key)


def _mac(file_key: bytes, header: bytes) -> bytes:
    return hmac.digest(_derive(file_key, b"", b"header"), header, "sha256")


def _base64(raw: bytes) -> bytes:
    return base64.b64encode(raw).rstrip(b"=")


def _unbase64(text: bytes) -> bytes:
    try:
        raw = base64.b64decode(text + b"=" * (-len(text) % 4), validate=True)
    except binascii.Error as error:
        raise CannotOpen("not base64") from error
    if _base64(raw) != text:
        raise CannotOpen("not written the one way it should be")
    return raw


# --- keys as text ---------------------------------------------------------------------------------------

_LETTERS = "qpzry9x8gf2tvdw0s3jn54khce6mua7l"


def _checksum(prefix: str, values: list[int]) -> int:
    """Of BIP 173. It finds up to four mistyped letters in a key as short as the secret one."""
    check = 1
    for value in [ord(c) >> 5 for c in prefix] + [0] + [ord(c) & 31 for c in prefix] + values:
        top = check >> 25
        check = (check & 0x1FFFFFF) << 5 ^ value
        for bit, generator in enumerate((0x3B6A57B2, 0x26508E6D, 0x1EA119FA, 0x3D4233DD, 0x2A1462B3)):
            check ^= generator if top >> bit & 1 else 0
    return check


def _to_bech32(prefix: str, raw: bytes) -> str:
    bits = len(raw) * 8
    padding = -bits % 5
    number = int.from_bytes(raw, "big") << padding
    values = [number >> at & 31 for at in range(bits + padding - 5, -1, -5)]
    check = _checksum(prefix, [*values, *[0] * 6]) ^ 1
    return prefix + "1" + "".join(_LETTERS[v] for v in values + [check >> 5 * (5 - i) & 31 for i in range(6)])


def _from_bech32(prefix: str, text: str) -> bytes:
    if text not in {text.lower(), text.upper()}:
        raise NotAKey("capitals and small letters are mixed")
    found, one, rest = text.lower().rpartition("1")
    if found != prefix or not one or len(rest) < 6 or not set(rest) <= set(_LETTERS):
        raise NotAKey("it does not look like one")
    values = [_LETTERS.index(letter) for letter in rest]
    if _checksum(prefix, values) != 1:
        raise NotAKey("a letter is wrong")
    number = 0
    for value in values[:-6]:
        number = number << 5 | value
    size, spare = divmod(5 * (len(values) - 6), 8)
    if spare > 4 or number & (1 << spare) - 1:
        raise NotAKey("it does not end where it should")
    return (number >> spare).to_bytes(size, "big")
