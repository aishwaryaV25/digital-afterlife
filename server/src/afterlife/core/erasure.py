"""Systematic Reed-Solomon erasure coding over GF(2^8), with plain copies as the k = 1 case.

Any k of the n fragments rebuild the object. The first k fragments are consecutive slices of the original,
so if they all survive, `cat` is enough to put the file back together. The rest are parity.

The parity rows form a Cauchy matrix. Every square submatrix of a Cauchy matrix is invertible, which is what
makes *any* k fragments sufficient; stacking an identity matrix on a Vandermonde matrix does not have that
property.

Erasure coding says nothing about which fragments are intact. Callers must check each fragment's digest first.
"""

from __future__ import annotations

import hashlib
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

MAX_FRAGMENTS = 32
WINDOW = 1 << 20

_EXP = [0] * 512
_LOG = [0] * 256
_value = 1
for _power in range(255):
    _EXP[_power] = _EXP[_power + 255] = _value
    _LOG[_value] = _power
    _value <<= 1
    if _value & 0x100:
        _value ^= 0x11D


def _mul(a: int, b: int) -> int:
    return _EXP[_LOG[a] + _LOG[b]] if a and b else 0


def _inv(a: int) -> int:
    return _EXP[255 - _LOG[a]]


# One 256-byte translation table per coefficient turns "multiply a buffer" into bytes.translate.
_TABLES = [bytes(_mul(coefficient, byte) for byte in range(256)) for coefficient in range(256)]


@dataclass(frozen=True)
class Policy:
    """Keep n fragments, any k of which are enough."""

    k: int
    n: int

    def __post_init__(self) -> None:
        if not 1 <= self.k <= self.n <= MAX_FRAGMENTS:
            raise ValueError(f"a policy needs 1 <= k <= n <= {MAX_FRAGMENTS}")

    @property
    def tolerates(self) -> int:
        return self.n - self.k

    def fragment_size(self, size: int) -> int:
        return -(-size // self.k)

    def row(self, index: int) -> list[int]:
        """The coefficients that produce fragment `index` from the k data slices."""
        if not 0 <= index < self.n:
            raise IndexError("no such fragment")
        if self.k == 1:
            return [1]
        if index < self.k:
            return [int(column == index) for column in range(self.k)]
        return [_inv(index ^ column) for column in range(self.k)]


def _combine(row: list[int], blocks: list[bytes], length: int) -> bytes:
    total = 0
    for coefficient, block in zip(row, blocks, strict=True):
        if coefficient:
            scaled = block if coefficient == 1 else block.translate(_TABLES[coefficient])
            total ^= int.from_bytes(scaled, "little")
    return total.to_bytes(length, "little")


def _invert(matrix: list[list[int]]) -> list[list[int]]:
    size = len(matrix)
    work = [[*row, *(int(i == j) for j in range(size))] for i, row in enumerate(matrix)]
    for column in range(size):
        pivot = next((r for r in range(column, size) if work[r][column]), None)
        if pivot is None:
            raise ValueError("fragments are not independent")
        work[column], work[pivot] = work[pivot], work[column]
        scale = _inv(work[column][column])
        work[column] = [_mul(scale, value) for value in work[column]]
        for other in range(size):
            factor = work[other][column]
            if other != column and factor:
                work[other] = [a ^ _mul(factor, b) for a, b in zip(work[other], work[column], strict=True)]
    return [row[size:] for row in work]


@dataclass(frozen=True)
class Fragment:
    index: int
    path: Path
    sha256: str
    size: int


def digest_file(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def encode(source: Path, policy: Policy, workdir: Path, only: set[int] | None = None) -> list[Fragment]:
    """Write the fragments of a file. Copies all point at the source itself rather than duplicating it."""
    size = source.stat().st_size
    wanted = sorted(set(range(policy.n)) if only is None else only)
    if policy.k == 1:
        sha256 = digest_file(source)
        return [Fragment(index, source, sha256, size) for index in wanted]

    length = policy.fragment_size(size)
    rows = {index: policy.row(index) for index in wanted}
    paths = {index: workdir / f"fragment-{index}" for index in wanted}
    hashes = {index: hashlib.sha256() for index in wanted}
    outputs = {index: paths[index].open("wb") for index in wanted}
    try:
        with source.open("rb") as stream:
            for offset in range(0, length, WINDOW):
                count = min(WINDOW, length - offset)
                blocks = []
                for column in range(policy.k):
                    stream.seek(column * length + offset)
                    end = max(0, size - column * length - offset)
                    blocks.append(stream.read(min(count, end)).ljust(count, b"\0"))
                for index, row in rows.items():
                    piece = blocks[index] if index < policy.k else _combine(row, blocks, count)
                    hashes[index].update(piece)
                    outputs[index].write(piece)
    finally:
        for output in outputs.values():
            output.close()
    return [Fragment(index, paths[index], hashes[index].hexdigest(), length) for index in wanted]


def decode(fragments: Mapping[int, Path], policy: Policy, size: int, target: Path) -> str:
    """Rebuild an object from any k fragments and return the SHA-256 of what was written."""
    if len(fragments) < policy.k:
        raise ValueError(f"need {policy.k} fragments, have {len(fragments)}")
    # Prefer data slices: they are copied straight through, with no arithmetic.
    chosen = sorted(fragments)[: policy.k]
    length = policy.fragment_size(size)
    for index in chosen:
        if fragments[index].stat().st_size != length:
            raise ValueError(f"fragment {index} has the wrong length")
    inverse = _invert([policy.row(index) for index in chosen])
    result = hashlib.sha256()
    streams = [fragments[index].open("rb") for index in chosen]
    try:
        with target.open("wb") as output:
            for column in range(policy.k):
                remaining = min(length, max(0, size - column * length))
                direct = chosen.index(column) if policy.k > 1 and column in chosen else None
                if policy.k == 1:
                    direct = 0
                for offset in range(0, remaining, WINDOW):
                    count = min(WINDOW, remaining - offset)
                    if direct is not None:
                        streams[direct].seek(offset)
                        piece = streams[direct].read(count)
                    else:
                        blocks = []
                        for stream in streams:
                            stream.seek(offset)
                            blocks.append(stream.read(count))
                        piece = _combine(inverse[column], blocks, count)
                    result.update(piece)
                    output.write(piece)
    finally:
        for stream in streams:
            stream.close()
    return result.hexdigest()
