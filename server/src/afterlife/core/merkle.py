"""RFC 9162 Merkle trees: roots, inclusion proofs and consistency proofs.

Leaves and interior nodes are hashed with different prefixes, so an interior node can never be passed off
as an entry.
"""

from __future__ import annotations

import hashlib
from collections.abc import Iterable, Sequence

EMPTY_ROOT = hashlib.sha256(b"").digest()


def leaf_hash(entry: bytes) -> bytes:
    return hashlib.sha256(b"\x00" + entry).digest()


def node_hash(left: bytes, right: bytes) -> bytes:
    return hashlib.sha256(b"\x01" + left + right).digest()


def _split(size: int) -> int:
    """Largest power of two strictly smaller than size."""
    return 1 << ((size - 1).bit_length() - 1)


class Frontier:
    """The roots of the complete subtrees along a tree's right edge.

    Enough to append entries and compute the root without keeping the entries, in O(log n) space.
    """

    def __init__(self, leaves: Iterable[bytes] = ()) -> None:
        self.size = 0
        self._peaks: list[bytes] = []
        for leaf in leaves:
            self.append(leaf)

    def append(self, leaf: bytes) -> None:
        carry, size = leaf, self.size
        while size & 1:
            carry = node_hash(self._peaks.pop(), carry)
            size >>= 1
        self._peaks.append(carry)
        self.size += 1

    def root(self) -> bytes:
        if not self._peaks:
            return EMPTY_ROOT
        result = self._peaks[-1]
        for peak in reversed(self._peaks[:-1]):
            result = node_hash(peak, result)
        return result

    def copy(self) -> Frontier:
        duplicate = Frontier()
        duplicate.size, duplicate._peaks = self.size, list(self._peaks)
        return duplicate


def root(leaves: Sequence[bytes]) -> bytes:
    return Frontier(leaves).root()


def inclusion_proof(leaves: Sequence[bytes], index: int) -> list[bytes]:
    """Sibling hashes that lead from one leaf to the root (RFC 9162 section 2.1.3.1)."""
    if not 0 <= index < len(leaves):
        raise IndexError("no such leaf")
    if len(leaves) == 1:
        return []
    middle = _split(len(leaves))
    if index < middle:
        return [*inclusion_proof(leaves[:middle], index), root(leaves[middle:])]
    return [*inclusion_proof(leaves[middle:], index - middle), root(leaves[:middle])]


def consistency_proof(leaves: Sequence[bytes], old_size: int) -> list[bytes]:
    """Hashes showing the first old_size leaves are a prefix of the tree (RFC 9162 section 2.1.4.1)."""
    if not 0 <= old_size <= len(leaves):
        raise IndexError("the older tree cannot be larger than the newer one")
    if old_size in (0, len(leaves)):
        return []

    def subproof(size: int, part: Sequence[bytes], complete: bool) -> list[bytes]:
        if size == len(part):
            return [] if complete else [root(part)]
        middle = _split(len(part))
        if size <= middle:
            return [*subproof(size, part[:middle], complete), root(part[middle:])]
        return [*subproof(size - middle, part[middle:], False), root(part[:middle])]

    return subproof(old_size, leaves, True)


def verify_inclusion(
    leaf: bytes, index: int, size: int, proof: Sequence[bytes], expected_root: bytes
) -> bool:
    """RFC 9162 section 2.1.3.2."""
    if not 0 <= index < size:
        return False
    position, last, result = index, size - 1, leaf
    for sibling in proof:
        if last == 0:
            return False
        if position & 1 or position == last:
            result = node_hash(sibling, result)
            while not position & 1 and position:
                position >>= 1
                last >>= 1
        else:
            result = node_hash(result, sibling)
        position >>= 1
        last >>= 1
    return last == 0 and result == expected_root


def verify_consistency(
    old_size: int, new_size: int, old_root: bytes, new_root: bytes, proof: Sequence[bytes]
) -> bool:
    """RFC 9162 section 2.1.4.2."""
    if not 0 <= old_size <= new_size:
        return False
    if old_size == new_size:
        return not proof and old_root == new_root
    if old_size == 0:
        # Everything extends the empty tree; there is nothing to prove.
        return not proof and old_root == EMPTY_ROOT
    path = list(proof)
    if old_size & (old_size - 1) == 0:
        path.insert(0, old_root)
    if not path:
        return False
    position, last = old_size - 1, new_size - 1
    while position & 1:
        position >>= 1
        last >>= 1
    old_result = new_result = path[0]
    for step in path[1:]:
        if last == 0:
            return False
        if position & 1 or position == last:
            old_result = node_hash(step, old_result)
            new_result = node_hash(step, new_result)
            while not position & 1 and position:
                position >>= 1
                last >>= 1
        else:
            new_result = node_hash(new_result, step)
        position >>= 1
        last >>= 1
    return last == 0 and old_result == old_root and new_result == new_root
