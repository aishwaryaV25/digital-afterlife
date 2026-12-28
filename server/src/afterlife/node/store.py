"""What a storage node keeps on disk.

    blobs/ab/ab12...       fragments, named by the SHA-256 of their own bytes
    manifests/cd/cd34...   preservation manifests, named the same way
    kits/ef/ef56...        sealed recovery kits, which this node cannot open
    quarantine/            files that stopped matching their name, kept as evidence
    ledger/entries.jsonl   this node's own copy of the ledger
    ledger/checkpoint.txt  the newest tree head this node has cosigned
    key.pem                this node's signing key

A stored file is never modified. If its bytes no longer match its name it is moved to quarantine, and only
then can a good copy take its place.
"""

from __future__ import annotations

import hashlib
import itertools
import math
import os
import re
import shutil
import threading
import time
import uuid
from collections.abc import Callable, Collection, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO, Literal, TypeVar

Kind = Literal["blobs", "manifests", "kits"]
KINDS: tuple[Kind, ...] = ("blobs", "manifests", "kits")
CHUNK = 1 << 20
T = TypeVar("T")
DIGEST = re.compile(r"[0-9a-f]{64}")


class DigestMismatch(ValueError):
    """The bytes received are not the bytes that were announced."""


class Overtaken(Exception):
    """A request that arrived later has already been carried out, so this one no longer counts."""


class NoRoom(Exception):
    """The place where this node keeps files is full."""


class Changed(Exception):
    """The file was stored again after the caller looked at it, so what they decided no longer holds."""


class Turns:
    """Makes sure that the request which arrived last about a file is the one that decides.

    The vault stops waiting for a slow disk and may then ask for the opposite. The first request is still in
    here, and must not delete what was stored after it, or bring back what was deleted after it. Nothing needs
    to be kept on disk, because requests that are waiting do not survive a restart either.
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._arrivals = itertools.count()
        self._waiting: set[int] = set()
        self._done: dict[Path, int] = {}

    def arrive(self) -> int:
        with self._lock:
            number = next(self._arrivals)
            self._waiting.add(number)
            return number

    def leave(self, number: int) -> None:
        with self._lock:
            self._waiting.discard(number)
            # Only a request that is still waiting could be overtaken by one of these.
            oldest = min(self._waiting, default=math.inf)
            self._done = {path: done for path, done in self._done.items() if done > oldest}

    def take(self, path: Path, number: int) -> None:
        with self._lock:
            if self._done.get(path, -1) > number:
                raise Overtaken("a later request about this file has already been carried out")
            self._done[path] = number

    @contextmanager
    def one(self) -> Iterator[int]:
        number = self.arrive()
        try:
            yield number
        finally:
            self.leave(number)


class Tags:
    """Says whether anyone has stored a file since it was last looked at, even if its bytes are the same.

    Turns puts requests in the order they arrive here. That is not enough when a vault decides to delete a
    file, freezes, and only sends the request after another vault was told that the file is safe. So a vault
    reads the tag before it decides, and the deletion only counts if the tag is still the same.

    Nothing is kept on disk. After a restart every tag is new, so a deletion that was decided before it is
    refused. Being wrong in that direction costs one more try.
    """

    def __init__(self, limit: int = 100_000) -> None:
        self._start, self._limit = uuid.uuid4().hex, limit
        self._newest = self._floor = 0
        self._stored: dict[Path, int] = {}  # Oldest first.

    def read(self, path: Path) -> str:
        return f"{self._start}-{self._stored.get(path, self._floor)}"

    def renew(self, path: Path) -> None:
        self._newest += 1
        self._stored.pop(path, None)
        self._stored[path] = self._newest
        if len(self._stored) > self._limit:
            # Every file that is not listed shares one tag. Raising it refuses some deletions that would have
            # been fine, and never allows one that would not.
            self._floor = self._stored.pop(next(iter(self._stored)))


def fsync_directory(path: Path) -> None:
    """Make a rename durable. Windows has no equivalent and does not allow opening a directory."""
    if os.name != "posix":
        return
    descriptor = os.open(path, os.O_RDONLY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def retry_sharing(action: Callable[[], T]) -> T:
    """Windows refuses to move or delete a file that someone has open. Readers are brief, so wait a little."""
    for delay in (0.02, 0.05, 0.1, 0.2, 0.4):
        try:
            return action()
        except PermissionError:
            time.sleep(delay)
    return action()


@dataclass(frozen=True)
class Audit:
    outcome: Literal["intact", "corrupt", "missing"]
    sha256: str | None = None
    size: int | None = None


class Incoming:
    """A file being received. It becomes visible under its digest only if the bytes match."""

    def __init__(self, store: BlobStore, kind: Kind, digest: str, turn: int) -> None:
        self._store, self._kind, self._digest, self._turn = store, kind, digest, turn
        self._path = store.staging / uuid.uuid4().hex
        self._hash = hashlib.sha256()
        self._stream: BinaryIO = self._path.open("xb")

    def write(self, data: bytes) -> None:
        self._hash.update(data)
        self._stream.write(data)

    def abandon(self) -> None:
        self._stream.close()
        self._path.unlink(missing_ok=True)

    def commit(self) -> bool:
        """Publish the file. Returns False if an intact copy was already there."""
        try:
            self._stream.flush()
            os.fsync(self._stream.fileno())
            self._stream.close()
            if self._hash.hexdigest() != self._digest:
                raise DigestMismatch("the bytes received do not match the digest in the address")
            return self._store.publish(self._kind, self._digest, self._path, self._turn)
        finally:
            self.abandon()


class BlobStore:
    def __init__(self, root: Path) -> None:
        self.root = root
        self.staging = root / "staging"
        self.quarantine = root / "quarantine"
        for folder in (self.staging, self.quarantine, *(root / kind for kind in KINDS)):
            folder.mkdir(parents=True, exist_ok=True)
        # Anything left in staging was never acknowledged to anyone.
        for leftover in self.staging.iterdir():
            leftover.unlink(missing_ok=True)
        self._lock = threading.Lock()
        self.turns = Turns()
        self._tags = Tags()
        sizes = [path.stat().st_size for path in self.paths("blobs")]
        self.count, self.bytes = len(sizes), sum(sizes)

    def path(self, kind: Kind, digest: str) -> Path:
        if kind not in KINDS or not DIGEST.fullmatch(digest):
            raise ValueError("not a SHA-256 digest")
        return self.root / kind / digest[:2] / digest

    def check(self, kind: Kind, digest: str) -> None:
        """Raises ValueError for what cannot be stored here, before anything is done with it."""
        self.path(kind, digest)

    def names(self, kind: Kind) -> list[str]:
        return sorted(path.name for path in self.paths(kind))

    def fetch(self, kind: Kind, digest: str) -> tuple[Path, str] | None:
        """Where the file is, and its tag."""
        path = self.path(kind, digest)
        if not path.is_file():
            return None
        # Read before the file is. A tag that is too old is refused later, and one that is too new is not.
        return path, self.tag(kind, digest)

    def usage(self) -> dict[str, int]:
        disk = shutil.disk_usage(self.root)
        return {"blobs": self.count, "bytes": self.bytes, "disk_free": disk.free, "disk_total": disk.total}

    def paths(self, kind: Kind) -> Iterator[Path]:
        return (path for path in (self.root / kind).glob("??/*") if DIGEST.fullmatch(path.name))

    def receive(self, kind: Kind, digest: str, turn: int) -> Incoming:
        self.path(kind, digest)
        return Incoming(self, kind, digest, turn)

    def publish(self, kind: Kind, digest: str, staged: Path, turn: int) -> bool:
        target = self.path(kind, digest)
        with self._lock:
            self.turns.take(target, turn)
            # First, so that a failure further down cannot leave a changed file with its old tag.
            self._tags.renew(target)
            if self.audit(kind, digest).outcome == "intact":
                return False
            if target.exists():
                self._set_aside(kind, target)
            if not target.parent.exists():
                target.parent.mkdir()
                fsync_directory(target.parent.parent)
            retry_sharing(lambda: staged.replace(target))
            fsync_directory(target.parent)
            self._count(kind, 1, target.stat().st_size)
            return True

    def _count(self, kind: Kind, files: int, size: int) -> None:
        if kind == "blobs":
            self.count += files
            self.bytes += size

    def _set_aside(self, kind: Kind, path: Path) -> None:
        size = path.stat().st_size
        destination = self.quarantine / f"{path.name}.{time.time_ns()}"
        retry_sharing(lambda: path.replace(destination))
        self._count(kind, -1, -size)

    def audit(self, kind: Kind, digest: str) -> Audit:
        """Read every byte back from disk and compare."""
        try:
            with self.path(kind, digest).open("rb") as stream:
                actual = hashlib.file_digest(stream, "sha256").hexdigest()
                size = stream.tell()
        except FileNotFoundError:
            return Audit("missing")
        return Audit("intact" if actual == digest else "corrupt", actual, size)

    def tag(self, kind: Kind, digest: str) -> str:
        """Changes whenever this file is stored. A file that is not here has one too.

        Does not wait for a write that is under way, which may be reading back a large file. At worst the
        answer is already out of date, and then a deletion that relies on it is refused.
        """
        return self._tags.read(self.path(kind, digest))

    def delete(self, kind: Kind, digest: str, turn: int, seen: Collection[str] | None = None) -> bool:
        """Remove a file and any damaged copies of it kept as evidence. Returning means all of it is gone.

        If the caller says which tags they have seen, the file must still have one of them.

        Safe to repeat: an earlier attempt may have removed the file and then died.
        """
        path = self.path(kind, digest)
        with self._lock:
            # Before taking a turn. A deletion that is refused must not overtake an upload that is waiting.
            if seen is not None and self._tags.read(path) not in seen:
                raise Changed("this file was stored again after that tag was read")
            self.turns.take(path, turn)
            existed = path.exists()
            if existed:
                size = path.stat().st_size
                retry_sharing(path.unlink)
                self._count(kind, -1, -size)
            if path.parent.exists():
                # Even if the file was gone already: an earlier attempt may have failed at exactly this.
                fsync_directory(path.parent)
            for copy in self.quarantine.glob(f"{digest}.*"):
                retry_sharing(copy.unlink)
            fsync_directory(self.quarantine)
        return existed

    def damage(self, digest: str) -> None:
        """Flip one bit in the middle of a stored file. Only reachable when fault injection is enabled."""
        path = self.path("blobs", digest)
        with path.open("r+b") as stream:
            stream.seek(path.stat().st_size // 2)
            position = stream.tell()
            byte = stream.read(1)
            stream.seek(position)
            stream.write(bytes([byte[0] ^ 0x01]) if byte else b"\x01")
