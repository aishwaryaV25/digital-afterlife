"""The form in which files are stored: what it hides, what it notices, and that nothing of it repeats."""

from __future__ import annotations

import hashlib
import os
import zlib
from pathlib import Path

import pytest
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from hypothesis import given, settings
from hypothesis import strategies as st

from afterlife.core import sealed
from afterlife.core.sealed import CannotOpen, Different, KeyLock, new_key, seal, unseal

KEY = bytes(range(32))


@pytest.fixture
def small_chunks(monkeypatch):
    monkeypatch.setattr(sealed, "CHUNK", 64)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def close(folder, data, key=KEY):
    source = folder / "source"
    source.write_bytes(data)
    return seal(source, sha(data), key, folder)


def reopen(folder, raw, size, key=KEY):
    (folder / "raw").write_bytes(raw)
    assert unseal(folder / "raw", key, size, folder / "out") == sha((folder / "out").read_bytes())
    return (folder / "out").read_bytes()


@settings(max_examples=80, deadline=None)
@given(data=st.one_of(st.binary(max_size=400), st.integers(0, 400).map(lambda n: b"ab" * n)))
def test_everything_comes_back(tmp_path_factory, data):
    folder = tmp_path_factory.mktemp("seal")
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(sealed, "CHUNK", 64)
        made = close(folder, data)
        raw = made.path.read_bytes()
        assert (len(raw), sha(raw)) == (made.size, made.sha256)
        assert reopen(folder, raw, len(data)) == data


@pytest.mark.parametrize("size", [0, 1, sealed.CHUNK - 1, sealed.CHUNK, sealed.CHUNK + 1, 2 * sealed.CHUNK])
def test_real_chunks_at_their_edges(tmp_path, size):
    data = os.urandom(size)
    made = close(tmp_path, data)
    assert made.size == sealed.HEADER + size + sealed.TAG * max(1, -(-size // sealed.CHUNK))
    assert reopen(tmp_path, made.path.read_bytes(), size) == data


def test_any_change_is_noticed(tmp_path, small_chunks):
    data = os.urandom(200)
    raw = close(tmp_path, data).path.read_bytes()
    for at in range(len(raw)):
        with pytest.raises(CannotOpen):
            reopen(tmp_path, raw[:at] + bytes([raw[at] ^ 1]) + raw[at + 1 :], len(data))
    for length in range(len(raw)):
        with pytest.raises(CannotOpen):
            reopen(tmp_path, raw[:length], len(data))
    with pytest.raises(CannotOpen):
        reopen(tmp_path, raw + b"x", len(data))
    with pytest.raises(CannotOpen):
        reopen(tmp_path, raw, len(data), key=new_key())


def test_chunks_cannot_be_swapped_or_left_out(tmp_path, small_chunks):
    data = os.urandom(64 * 4)
    raw = close(tmp_path, data).path.read_bytes()
    step, head = 64 + sealed.TAG, raw[: sealed.HEADER]
    parts = [raw[at : at + step] for at in range(sealed.HEADER, len(raw), step)]
    assert len(parts) == 4
    for order in ([1, 0, 2, 3], [0, 1, 3], [0, 1, 2], [0, 0, 1, 2, 3], [3]):
        with pytest.raises(CannotOpen):
            reopen(tmp_path, head + b"".join(parts[at] for at in order), 64 * len(order))


def test_the_same_file_gives_the_same_bytes_and_another_key_gives_others(tmp_path):
    data = b"a letter to Eve " * 500
    first, again = (close(tmp_path, data).path.read_bytes() for _ in range(2))
    assert first == again
    other = close(tmp_path, data, new_key()).path.read_bytes()
    assert other[sealed.HEADER :][:64] != first[sealed.HEADER :][:64]


def test_one_key_never_encrypts_two_contents_alike(tmp_path):
    """Two contents under the same key and nonce would give away what differs between them."""
    one, two = os.urandom(5000), os.urandom(5000)
    a, b = (close(tmp_path, data).path.read_bytes() for data in (one, two))
    mixed = bytes(x ^ y for x, y in zip(a[sealed.HEADER :], b[sealed.HEADER :], strict=True))
    assert mixed[:5000] != bytes(x ^ y for x, y in zip(one, two, strict=True))
    assert a[9:41] != b[9:41]


def test_nothing_of_the_content_can_be_seen(tmp_path):
    data = b"the secret recipe for plum cake. " * 3000
    raw = close(tmp_path, data).path.read_bytes()
    assert b"plum" not in raw and hashlib.sha256(data).digest() not in raw
    # What is encrypted looks like noise, so it cannot be made any smaller.
    assert len(zlib.compress(raw, 9)) >= len(raw)


def test_only_what_gets_smaller_is_compressed(tmp_path):
    text, noise = b"wind NW 7, lamp lit 16.10\n" * 4000, os.urandom(100_000)
    small = close(tmp_path, text)
    assert small.size < len(text) / 10 and small.path.read_bytes()[8] == sealed.ZLIB
    same = close(tmp_path, noise)
    assert same.path.read_bytes()[8] == sealed.AS_IT_WAS


def test_a_file_that_changed_meanwhile_is_not_encrypted_as_the_old_one(tmp_path):
    for data in (b"ab" * 500, os.urandom(1000)):
        source = tmp_path / "source"
        source.write_bytes(data)
        with pytest.raises(Different):
            seal(source, sha(b"something else"), KEY, tmp_path)
        assert not (tmp_path / "sealed").exists()


def test_no_more_comes_out_than_was_put_in(tmp_path):
    """A few bytes can become gigabytes. The catalogue says how many there should be."""
    data = bytes(5_000_000)
    raw = close(tmp_path, data).path.read_bytes()
    with pytest.raises(CannotOpen, match="more"):
        reopen(tmp_path, raw, 1000)
    assert (tmp_path / "out").stat().st_size <= 1000
    with pytest.raises(CannotOpen, match="less"):
        reopen(tmp_path, raw, len(data) + 1)


def test_a_locked_key_opens_only_for_its_file_and_its_vault():
    lock, key = KeyLock(os.urandom(32)), new_key()
    locked = lock.lock(key, sha(b"one"))
    assert lock.open(locked, sha(b"one")) == key
    assert lock.lock(key, sha(b"one")) != locked
    for bad, about in (
        (locked, sha(b"two")),
        (locked[:-8] + "AAAAAAA=", sha(b"one")),
        ("", sha(b"one")),
        ("?", ""),
    ):
        with pytest.raises(CannotOpen):
            lock.open(bad, about)
    with pytest.raises(CannotOpen):
        KeyLock(os.urandom(32)).open(locked, sha(b"one"))


def test_the_description_is_enough_to_open_a_file(tmp_path):
    """Written from the text at the top of sealed.py and nothing else, as someone might have to one day."""
    data = b"for whoever finds this " * 100_000
    raw = close(tmp_path, data).path.read_bytes()
    assert raw[:8] == b"DAPSEAL1"
    info = b"digital-afterlife/sealed/1" + raw[:9]
    chunk_key = HKDF(algorithm=hashes.SHA256(), length=32, salt=raw[9:41], info=info).derive(KEY)
    rest, plain, number = raw[41:], b"", 0
    while rest:
        chunk, rest = rest[: 2**20 + 16], rest[2**20 + 16 :]
        nonce = number.to_bytes(11, "big") + (b"\0" if rest else b"\1")
        plain += AESGCM(chunk_key).decrypt(nonce, chunk, None)
        number += 1
    assert (zlib.decompress(plain) if raw[8] else plain) == data


def test_the_folder_is_all_it_writes_to(tmp_path):
    folder = tmp_path / "work"
    folder.mkdir()
    source = tmp_path / "source"
    source.write_bytes(b"x" * 1000)
    made = seal(source, sha(b"x" * 1000), KEY, folder)
    assert made.path.parent == folder and {Path(p).name for p in tmp_path.iterdir()} == {"work", "source"}
