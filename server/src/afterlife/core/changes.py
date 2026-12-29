"""A new version of a file, written down as what changed since an earlier one.

Both are cut where their content says so. After an insertion the cuts fall in the same places of the text as
before, although everything has moved. Parts that the earlier version has as well are only referred to.

    offset  0   8 bytes   b"DAPDIFF1"
            8   ...       steps, one after the other until the end:
                          b"\\0", offset (8 bytes), length (8 bytes)    copy this from the earlier version
                          b"\\1", length (8 bytes), that many bytes     these are new
                          All numbers are big-endian.

A cut may follow byte i if a fingerprint of the 8 bytes up to it is zero, which is so once in 256. In a larger
file, some bits of the CRC-32 of the 32 bytes up to it have to be zero as well, or there would be too many to
remember. Both files are cut alike, and nothing that is stored depends on where.

The fingerprint is a polynomial over GF(2^8), the field that erasure.py works in. T is a fixed shuffle of the
256 bytes, and a = 2:

    h(i) = T[b(i)] + a T[b(i-1)] + a^2 T[b(i-2)] + ... + a^7 T[b(i-7)]

Twice the span takes one more step: h2w(i) = hw(i) + a^w hw(i-w). So three steps, each done to a megabyte at a
time by bytes.translate and one addition of large numbers, replace a loop over every byte. Only the one
place in 256 that is left needs a closer look.
"""

from __future__ import annotations

import hashlib
import random
import zlib
from collections.abc import Iterator
from pathlib import Path
from typing import BinaryIO

from .erasure import _TABLES, _mul

FORM = "digital-afterlife/changes/1"
MAGIC = b"DAPDIFF1"
COPY, NEW = b"\0", b"\1"
BLOCK = 1 << 20
SPAN, CONTEXT = 8, 32
MOST = 64 << 10
"""No part is larger."""
FINE, MIDDLE, COARSE = 0x0, 0x3, 0xF
"""Which bits of the CRC have to be zero. That makes parts of about 256 bytes, 1 KB and 4 KB."""


class DoNotFit(Exception):
    """These changes were not made from this file, or are damaged."""


def _shuffle(seed: int) -> bytes:
    # random.Random gives the same for a seed on every version of Python, as far as getrandbits goes.
    draw, table = random.Random(seed), list(range(256))
    for index in range(255, 0, -1):
        other = draw.getrandbits(32) % (index + 1)
        table[index], table[other] = table[other], table[index]
    return bytes(table)


_FACTOR, _SHUFFLED = 2, _shuffle(1)


def _fingerprints(data: bytes) -> bytes:
    """One byte for each byte of data, from the SPAN that end there."""
    size, result, width, factor = len(data), data.translate(_SHUFFLED), 1, _FACTOR
    while width < SPAN:
        # Little-endian, so that a shift to the left moves every byte to a later place.
        moved = int.from_bytes(result.translate(_TABLES[factor]), "little") << 8 * width
        total = int.from_bytes(result, "little") ^ moved
        result = total.to_bytes(size + width, "little")[:size]
        width, factor = width * 2, _mul(factor, factor)
    return result


def _marks(stream: BinaryIO, bits: int) -> Iterator[tuple[bytes, list[int]]]:
    """Each block, and where in it a part may end."""
    before = b""
    while block := stream.read(BLOCK):
        data = before + block
        found, ends = _fingerprints(data), []
        at = found.find(0, len(before))
        while at >= 0:
            end = at + 1
            if not bits or not zlib.crc32(data[max(0, end - CONTEXT) : end]) & bits:
                ends.append(end - len(before))
            at = found.find(0, end)
        yield block, ends
        before = data[-(CONTEXT - 1) :]


def fineness(size: int) -> int:
    return FINE if size <= 1 << 20 else MIDDLE if size <= 16 << 20 else COARSE


def parts(path: Path, bits: int) -> Iterator[bytes]:
    """The file, cut where its content says so."""
    # Not smaller than this, except for the last. Naming a part takes room too.
    least = 32 * (bits + 1)
    with path.open("rb") as stream:
        rest = b""
        for block, ends in _marks(stream, bits):
            data, start = rest + block, 0
            for end in (*(len(rest) + end for end in ends), None):
                stop = len(data) if end is None else end
                while stop - start > MOST:
                    yield data[start : start + MOST]
                    start += MOST
                if end is not None and stop - start >= least:
                    yield data[start:stop]
                    start = stop
            rest = data[start:]
        if rest:
            yield rest


def find(earlier: Path, new: Path, target: Path, most: int) -> bool:
    """Write down what changed. False if more than `most` bytes are new, so that it is not worth it."""
    bits = fineness(new.stat().st_size)
    known: dict[bytes, int] = {}
    at = 0
    for part in parts(earlier, bits):
        known.setdefault(hashlib.sha256(part).digest(), at)
        at += len(part)
    fresh = 0
    copying: tuple[int, int] | None = None
    waiting: list[bytes] = []
    held = 0
    with target.open("wb") as output:

        def copied() -> None:
            if copying:
                output.write(COPY + copying[0].to_bytes(8, "big") + copying[1].to_bytes(8, "big"))

        def written() -> None:
            if waiting:
                output.write(NEW + sum(map(len, waiting)).to_bytes(8, "big"))
                output.writelines(waiting)
                waiting.clear()

        output.write(MAGIC)
        for part in parts(new, bits):
            offset = known.get(hashlib.sha256(part).digest())
            if offset is None:
                copied()
                copying = None
                fresh += len(part)
                if fresh > most:
                    return False
                waiting.append(part)
                held += len(part)
                if held >= BLOCK:
                    written()
                    held = 0
                continue
            written()
            held = 0
            if copying and sum(copying) == offset:
                copying = copying[0], copying[1] + len(part)
            else:
                copied()
                copying = offset, len(part)
        copied()
        written()
    return True


def apply(earlier: Path, steps: Path, size: int, target: Path) -> str:
    """Make the new version and return its digest. No more than size bytes are written."""
    result, total, limit = hashlib.sha256(), 0, earlier.stat().st_size
    with earlier.open("rb") as old, steps.open("rb") as stream, target.open("wb") as output:

        def number() -> int:
            raw = stream.read(8)
            if len(raw) != 8:
                raise DoNotFit("the changes end in the middle of a step")
            return int.from_bytes(raw, "big")

        if stream.read(len(MAGIC)) != MAGIC:
            raise DoNotFit("this is not a list of changes")
        while kind := stream.read(1):
            if kind == COPY:
                source, offset, length = old, number(), number()
                if offset + length > limit:
                    raise DoNotFit("the earlier version is not the one these changes were made from")
                old.seek(offset)
            elif kind == NEW:
                source, length = stream, number()
            else:
                raise DoNotFit("the changes have a step of an unknown kind")
            total += length
            if total > size:
                raise DoNotFit("there is more in this version than there should be")
            while length:
                data = source.read(min(BLOCK, length))
                if not data:
                    raise DoNotFit("the changes end in the middle of a step")
                result.update(data)
                output.write(data)
                length -= len(data)
    if total != size:
        raise DoNotFit("there is less in this version than there should be")
    return result.hexdigest()
