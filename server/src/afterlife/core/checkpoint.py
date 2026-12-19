"""Signed tree heads, in the formats other transparency tools already read.

* Checkpoint body and signed note: https://c2sp.org/tlog-checkpoint and https://c2sp.org/signed-note
* Witness cosignatures: https://c2sp.org/tlog-cosignature
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import os
from dataclasses import dataclass, field
from pathlib import Path

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

SIGNATURE, COSIGNATURE = 0x01, 0x04
_DASH = "— "


class BadCheckpoint(ValueError):
    """The checkpoint is malformed or a signature on it does not hold."""


def key_id(name: str, kind: int, public: bytes) -> bytes:
    return hashlib.sha256(name.encode() + b"\n" + bytes([kind]) + public).digest()[:4]


@dataclass(frozen=True)
class Verifier:
    """A name and public key, written as `name+keyid+base64(kind || key)`."""

    name: str
    kind: int
    public: bytes

    @property
    def id(self) -> bytes:
        return key_id(self.name, self.kind, self.public)

    def __str__(self) -> str:
        encoded = base64.b64encode(bytes([self.kind]) + self.public).decode()
        return f"{self.name}+{self.id.hex()}+{encoded}"

    @classmethod
    def parse(cls, text: str) -> Verifier:
        try:
            name, identifier, encoded = text.strip().split("+", 2)
            raw = base64.b64decode(encoded, validate=True)
        except (ValueError, binascii.Error) as error:
            raise BadCheckpoint("malformed verifier key") from error
        if len(raw) != 33 or raw[0] not in (SIGNATURE, COSIGNATURE):
            raise BadCheckpoint("unsupported verifier key")
        verifier = cls(name, raw[0], raw[1:])
        if verifier.id.hex() != identifier:
            raise BadCheckpoint("verifier key does not match its own identifier")
        return verifier

    def _holds(self, signature: bytes, message: bytes) -> bool:
        try:
            Ed25519PublicKey.from_public_bytes(self.public).verify(signature, message)
        except InvalidSignature:
            return False
        return True

    def verify(self, checkpoint: Checkpoint) -> bool:
        """True if the checkpoint carries a valid signature by this key."""
        for name, blob in checkpoint.signatures:
            if name != self.name or blob[:4] != self.id:
                continue
            if self.kind == SIGNATURE and len(blob) == 68:
                return self._holds(blob[4:], checkpoint.body())
            if self.kind == COSIGNATURE and len(blob) == 76:
                timestamp = int.from_bytes(blob[4:12], "big")
                return self._holds(blob[12:], _cosigned_message(timestamp, checkpoint.body()))
        return False


def _cosigned_message(timestamp: int, body: bytes) -> bytes:
    return f"cosignature/v1\ntime {timestamp}\n".encode() + body


@dataclass(frozen=True)
class Checkpoint:
    origin: str
    size: int
    root: bytes
    signatures: tuple[tuple[str, bytes], ...] = field(default=())

    def body(self) -> bytes:
        return f"{self.origin}\n{self.size}\n{base64.b64encode(self.root).decode()}\n".encode()

    def text(self) -> str:
        lines = "".join(
            f"{_DASH}{name} {base64.b64encode(blob).decode()}\n" for name, blob in self.signatures
        )
        return f"{self.body().decode()}\n{lines}"

    def with_signatures(self, *extra: tuple[str, bytes]) -> Checkpoint:
        merged = dict.fromkeys([*self.signatures, *extra])
        return Checkpoint(self.origin, self.size, self.root, tuple(merged))

    @classmethod
    def parse(cls, text: str) -> Checkpoint:
        head, separator, tail = text.partition("\n\n")
        lines = head.split("\n")
        if not separator or len(lines) != 3 or not tail.endswith("\n"):
            raise BadCheckpoint("malformed checkpoint")
        origin, size_text, root_text = lines
        # Reject "007", "+7" and "٧": a number must have one spelling or two texts could mean one tree.
        if (
            not origin
            or not size_text.isascii()
            or not size_text.isdigit()
            or str(int(size_text)) != size_text
        ):
            raise BadCheckpoint("malformed checkpoint size")
        signatures = []
        try:
            root = base64.b64decode(root_text, validate=True)
            for line in tail[:-1].split("\n"):
                if not line.startswith(_DASH):
                    raise BadCheckpoint("malformed signature line")
                name, encoded = line[len(_DASH) :].split(" ")
                signatures.append((name, base64.b64decode(encoded, validate=True)))
        except (ValueError, binascii.Error) as error:
            raise BadCheckpoint("malformed checkpoint") from error
        if len(root) != 32:
            raise BadCheckpoint("the root must be a SHA-256 hash")
        return cls(origin, int(size_text), root, tuple(signatures))


class Signer:
    """An Ed25519 key kept in a file, created on first use."""

    def __init__(self, name: str, kind: int, private: Ed25519PrivateKey) -> None:
        if not name or any(character.isspace() or character == "+" for character in name):
            raise ValueError("a key name cannot be empty or contain spaces or plus signs")
        self._private = private
        raw = private.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
        self.verifier = Verifier(name, kind, raw)

    @classmethod
    def load_or_create(cls, path: Path, name: str, kind: int) -> Signer:
        if not path.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
            unfinished = path.with_suffix(".new")
            unfinished.unlink(missing_ok=True)
            pem = Ed25519PrivateKey.generate().private_bytes(
                serialization.Encoding.PEM,
                serialization.PrivateFormat.PKCS8,
                serialization.NoEncryption(),
            )
            unfinished.touch(mode=0o600)
            with unfinished.open("wb") as stream:
                stream.write(pem)
                stream.flush()
                os.fsync(stream.fileno())
            # Renamed only when complete, so a crash cannot leave half a key behind.
            unfinished.replace(path)
        try:
            return cls.from_pem(path.read_bytes(), name, kind)
        except ValueError as error:
            raise ValueError(f"{path}: {error}") from error

    @classmethod
    def from_pem(cls, pem: bytes, name: str, kind: int) -> Signer:
        private = serialization.load_pem_private_key(pem, password=None)
        if not isinstance(private, Ed25519PrivateKey):
            raise ValueError("this is not an Ed25519 key")
        return cls(name, kind, private)

    def secret_for(self, purpose: bytes) -> bytes:
        """A key that only holders of this one can work out. It says nothing about this one."""
        raw = self._private.private_bytes(
            serialization.Encoding.Raw, serialization.PrivateFormat.Raw, serialization.NoEncryption()
        )
        return HKDF(algorithm=hashes.SHA256(), length=32, salt=None, info=purpose).derive(raw)

    def sign(self, checkpoint: Checkpoint) -> Checkpoint:
        return checkpoint.with_signatures(
            (self.verifier.name, self.verifier.id + self._private.sign(checkpoint.body()))
        )

    def sign_note(self, body: str) -> str:
        """Sign any text as a C2SP signed note. The body must end with a newline."""
        blob = self.verifier.id + self._private.sign(body.encode())
        return f"{body}\n{_DASH}{self.verifier.name} {base64.b64encode(blob).decode()}\n"

    def cosign(self, checkpoint: Checkpoint, timestamp: int) -> tuple[str, bytes]:
        signature = self._private.sign(_cosigned_message(timestamp, checkpoint.body()))
        return self.verifier.name, self.verifier.id + timestamp.to_bytes(8, "big") + signature
