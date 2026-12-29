"""Finding what changed between two versions of a file, and making the new one from it."""

from __future__ import annotations

import hashlib
import random

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from afterlife.core import changes
from afterlife.core.changes import DoNotFit, apply, find, parts

WORDS = [bytes(random.Random(n).choices(b"abcdefghijklmnopqrstuvwxyz", k=3 + n % 9)) for n in range(3000)]
TEXT = b" ".join(random.Random(4).choices(WORDS, k=60_000))
NOISE = random.Random(5).randbytes(300_000)


def put(folder, name, data):
    (folder / name).write_bytes(data)
    return folder / name


def round_trip(folder, old, new):
    """Returns how large the changes are."""
    earlier, later = put(folder, "old", old), put(folder, "new", new)
    assert find(earlier, later, folder / "steps", len(new))
    assert apply(earlier, folder / "steps", len(new), folder / "out") == hashlib.sha256(new).hexdigest()
    assert (folder / "out").read_bytes() == new
    return (folder / "steps").stat().st_size


def cuts(folder, data, bits=changes.COARSE):
    return [len(part) for part in parts(put(folder, "cut", data), bits)]


@settings(max_examples=150, deadline=None)
@given(
    old=st.binary(max_size=3000),
    edits=st.lists(st.tuples(st.integers(0, 3000), st.integers(0, 900), st.binary(max_size=900)), max_size=4),
)
def test_any_edit_gives_back_the_new_version(tmp_path_factory, old, edits):
    new = old
    for at, gone, added in edits:
        new = new[:at] + added + new[at + gone :]
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(changes, "MOST", 200)
        patch.setattr(changes, "BLOCK", 256)
        round_trip(tmp_path_factory.mktemp("edit"), old, new)


@pytest.mark.parametrize("data", [TEXT, NOISE], ids=["text", "noise"])
def test_a_small_edit_is_small_wherever_it_is(tmp_path, data):
    middle = len(data) // 2
    for new in (
        b"new " + data,
        data[:middle] + b"a word" + data[middle:],
        data[:middle] + data[middle + 1 :],
        data + b" and more",
        data[middle:] + data[:middle],
    ):
        assert round_trip(tmp_path, data, new) < len(data) / 10


def test_the_cuts_do_not_depend_on_how_the_file_is_read(tmp_path, monkeypatch):
    whole = cuts(tmp_path, TEXT)
    for block in (1000, 4096, 65_537):
        monkeypatch.setattr(changes, "BLOCK", block)
        assert cuts(tmp_path, TEXT) == whole


def test_the_fingerprints_are_the_polynomial_that_is_described():
    data = NOISE[:500]
    found = changes._fingerprints(data)
    for at in range(500):
        expected, power = 0, 1
        for back in range(min(8, at + 1)):
            expected ^= changes._mul(power, changes._SHUFFLED[data[at - back]])
            power = changes._mul(power, 2)
        assert found[at] == expected


KINDS = {"text": TEXT, "noise": NOISE, "zeros": bytes(300_000), "ab": b"ab" * 150_000}


@pytest.mark.parametrize("bits", [changes.FINE, changes.MIDDLE, changes.COARSE])
@pytest.mark.parametrize("data", KINDS.values(), ids=KINDS)
def test_no_part_is_too_large_or_too_small(tmp_path, data, bits):
    sizes = cuts(tmp_path, data, bits)
    assert sum(sizes) == len(data)
    assert max(sizes) <= changes.MOST and all(size >= 32 * (bits + 1) for size in sizes[:-1])


def test_the_average_part_is_as_large_as_was_meant(tmp_path):
    data = random.Random(1).randbytes(4_000_000)
    for bits, meant in ((changes.FINE, 256), (changes.MIDDLE, 1024), (changes.COARSE, 4096)):
        sizes = cuts(tmp_path, data, bits)
        assert meant < sum(sizes) / len(sizes) < meant * 1.3


@pytest.mark.parametrize("size", [20_000, 1 << 20, (1 << 20) + 1, 17 << 20], ids=str)
def test_files_of_every_size_have_small_changes(tmp_path, size):
    data = random.Random(6).randbytes(size)
    assert round_trip(tmp_path, data, data[: size // 3] + b"a word" + data[size // 3 :]) < size / 10


def test_another_file_is_not_worth_it(tmp_path):
    old, new = put(tmp_path, "old", TEXT), put(tmp_path, "new", NOISE)
    assert not find(old, new, tmp_path / "steps", len(NOISE) // 2)


def test_changes_that_do_not_fit_are_refused(tmp_path):
    new = TEXT[:1000] + b"!" + TEXT[1000:]
    round_trip(tmp_path, TEXT, new)
    old, steps = tmp_path / "old", (tmp_path / "steps").read_bytes()
    huge = b"\0" + (0).to_bytes(8, "big") + (2**63).to_bytes(8, "big")
    for bad, size in (
        (steps[:-3], len(new)),
        (steps + b"\2", len(new)),
        (steps + b"\1", len(new)),
        (b"DAPDIFF9" + steps[8:], len(new)),
        (b"", len(new)),
        (steps + huge, len(new)),
        (steps + b"\1" + (2**60).to_bytes(8, "big"), len(new)),
        (steps, len(new) - 1),
        (steps, len(new) + 1),
    ):
        with pytest.raises(DoNotFit):
            apply(old, put(tmp_path, "bad", bad), size, tmp_path / "out")
        assert (tmp_path / "out").stat().st_size <= size
    with pytest.raises(DoNotFit):
        apply(put(tmp_path, "short", TEXT[:500]), tmp_path / "steps", len(new), tmp_path / "out")
