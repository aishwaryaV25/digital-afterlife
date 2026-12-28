"""A node's independent copy of the ledger.

The node takes nothing on trust. It appends entries only if they extend what it already has, recomputes the
root itself, and cosigns a checkpoint only when the two agree. A vault that rewrites its past gets a refusal,
not a signature.
"""

from __future__ import annotations

import os
import threading
import time
from collections.abc import Sequence
from pathlib import Path

from afterlife.core.checkpoint import COSIGNATURE, BadCheckpoint, Checkpoint, Signer, Verifier
from afterlife.core.merkle import Frontier, leaf_hash

from .store import fsync_directory, retry_sharing


class Gap(Exception):
    """The vault is wrong about how much this node holds. Not hostile: it should go on from there."""

    def __init__(self, size: int) -> None:
        super().__init__(f"this node holds {size} entries")
        self.size = size


class Refused(Exception):
    """What the vault sent contradicts what this node already holds."""


def _lines(entries: Sequence[bytes]) -> bytes:
    return b"".join(entry + b"\n" for entry in entries)


class Witness:
    def __init__(self, root: Path, name: str) -> None:
        self._folder = root / "ledger"
        self._folder.mkdir(parents=True, exist_ok=True)
        self._entries_path = self._folder / "entries.jsonl"
        self._checkpoint_path = self._folder / "checkpoint.txt"
        self._vault_key_path = self._folder / "vault.key"
        self._lock = threading.Lock()
        self.signer = Signer.load_or_create(root / "key.pem", name, COSIGNATURE)
        self.checkpoint = self._last_signed()
        self._entries: list[bytes] = []
        self._frontier = Frontier()
        self.damaged = False
        self._load()

    @property
    def size(self) -> int:
        return len(self._entries)

    def _last_signed(self) -> Checkpoint | None:
        """The checkpoint on disk, if it is one this node really signed."""
        try:
            checkpoint = Checkpoint.parse(self._checkpoint_path.read_text(encoding="utf-8"))
        except (FileNotFoundError, UnicodeDecodeError, BadCheckpoint):
            return None
        return checkpoint if self.signer.verifier.verify(checkpoint) else None

    def _load(self) -> None:
        """Recover after a restart. The checkpoint is written last, so it decides how many entries count.

        If the checkpoint itself is lost, every entry counts. Entries reach the disk before a signature is
        given, so a node that keeps them all cannot be brought to contradict something it signed.
        """
        raw = self._entries_path.read_bytes() if self._entries_path.exists() else b""
        entries = raw.split(b"\n")[:-1]
        if self.checkpoint:
            entries = entries[: self.checkpoint.size]
        frontier = Frontier(leaf_hash(entry) for entry in entries)
        if self.checkpoint and (frontier.size, frontier.root()) != (
            self.checkpoint.size,
            self.checkpoint.root,
        ):
            # Our own disk lost or altered entries. Keep the checkpoint: a full resend must reproduce it.
            self.damaged = True
            return
        self._entries, self._frontier = entries, frontier
        # Also drops half a line left by a crash, which the next entry would otherwise be joined to.
        if raw != _lines(entries):
            self._replace(self._entries_path, _lines(entries))

    def _replace(self, path: Path, data: bytes) -> None:
        temporary = path.with_suffix(".new")
        with temporary.open("wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        retry_sharing(lambda: temporary.replace(path))
        fsync_directory(path.parent)

    def refresh(self) -> None:
        """Look again at what is kept. Nobody else writes to this folder, so there is nothing to do."""

    def _pinned(self) -> str | None:
        """The vault key this node saw first."""
        if not self._vault_key_path.exists():
            return None
        return self._vault_key_path.read_text(encoding="utf-8").strip()

    def _pin(self, vault_key: str) -> None:
        self._replace(self._vault_key_path, vault_key.encode())

    def _keep(self, fresh: list[bytes]) -> None:
        """Put new entries on disk, or all of them if what is there is damaged."""
        if self.damaged:
            self._replace(self._entries_path, _lines([*self._entries, *fresh]))
        elif fresh:
            with self._entries_path.open("ab") as stream:
                stream.write(_lines(fresh))
                stream.flush()
                os.fsync(stream.fileno())

    def _sign_off(self, checkpoint: Checkpoint) -> None:
        self._replace(self._checkpoint_path, checkpoint.text().encode())

    def _check_vault(self, checkpoint: Checkpoint, vault_key: str) -> None:
        """Trust the first vault key seen and no other after it."""
        pinned = self._pinned()
        if pinned is not None and pinned != vault_key:
            raise Refused("a different vault key was pinned when this node first joined")
        if not Verifier.parse(vault_key).verify(checkpoint):
            raise Refused("the vault's signature on this checkpoint is not valid")
        if self.checkpoint and checkpoint.origin != self.checkpoint.origin:
            raise Refused("this checkpoint belongs to a different ledger")
        if pinned is None:
            if self.checkpoint and not Verifier.parse(vault_key).verify(self.checkpoint):
                raise Refused("a different vault signed the history this node already holds")
            self._pin(vault_key)

    def _root_at(self, size: int) -> bytes:
        return Frontier(leaf_hash(entry) for entry in self._entries[:size]).root()

    def extend(
        self, text: str, vault_key: str, start: int, entries: Sequence[bytes]
    ) -> tuple[str, bytes] | None:
        """Append entries and return this node's cosignature.

        Returns None while a damaged node is relearning its history. That can take several batches, and it
        signs nothing until they reproduce the checkpoint it signed before.
        """
        with self._lock:
            checkpoint = Checkpoint.parse(text)
            self._check_vault(checkpoint, vault_key)
            if any(b"\n" in entry or not entry for entry in entries):
                raise Refused("entries must be single lines")
            if start > self.size:
                raise Gap(self.size)
            overlap = self.size - start
            if list(entries[:overlap]) != self._entries[start : start + len(entries)]:
                raise Refused("these entries differ from the ones this node already holds")
            if checkpoint.size < self.size:
                if not self.damaged and checkpoint.root != self._root_at(checkpoint.size):
                    raise Refused("the checkpoint contradicts the history this node holds")
                # Either the vault forgot how far this node has come, another vault has been here since, or it
                # lost part of its own history. Only the vault can tell, so say how far this node is.
                raise Gap(self.size)
            fresh = list(entries[overlap:])
            frontier = self._frontier.copy()
            agreed = self.checkpoint if self.damaged else None
            for entry in fresh:
                frontier.append(leaf_hash(entry))
                if agreed and frontier.size == agreed.size and frontier.root() != agreed.root:
                    self._entries, self._frontier = [], Frontier()
                    raise Refused("the resent history does not lead to the checkpoint this node signed")
            if checkpoint.size != frontier.size or checkpoint.root != frontier.root():
                raise Refused("the checkpoint does not match the entries")
            if agreed and frontier.size < agreed.size:
                self._entries, self._frontier = [*self._entries, *fresh], frontier
                return None

            self._keep(fresh)
            cosignature = self.signer.cosign(checkpoint, int(time.time()))
            self.checkpoint = checkpoint.with_signatures(cosignature)
            self._sign_off(self.checkpoint)
            self._entries = [*self._entries, *fresh]
            self._frontier, self.damaged = frontier, False
            return cosignature

    def entries(self, start: int, limit: int) -> list[str]:
        return [entry.decode("utf-8") for entry in self._entries[start : start + limit]]
