"""Kits have to open with other programs, and with nobody else's key. The samples were made with typage."""

from __future__ import annotations

import base64
import json
import random
from pathlib import Path

import pytest

from afterlife.core import age
from afterlife.core.age import CannotOpen, Identity, NotAKey, decrypt, encrypt

SAMPLES = json.loads((Path(__file__).parent / "age.vectors.json").read_text(encoding="utf-8"))
PART = 64 << 10
KEY = Identity(bytes(range(32)))
SEALED = encrypt(b"the people and the key", KEY.to_public())


def test_what_another_program_made_can_be_opened():
    identity = Identity.from_str(SAMPLES["secret"])
    assert str(identity) == SAMPLES["secret"]
    assert identity.to_public() == SAMPLES["recipient"]
    for sample in SAMPLES["files"]:
        assert decrypt(base64.b64decode(sample["sealed"]), identity).decode() == sample["text"]


@pytest.mark.parametrize("size", [0, 1, PART - 1, PART, PART + 1, 2 * PART, 3 * PART + 7])
def test_every_size_comes_back(size):
    plain = random.Random(size).randbytes(size)
    assert decrypt(encrypt(plain, KEY.to_public()), KEY) == plain


def test_nothing_is_the_same_twice():
    assert encrypt(b"same", KEY.to_public()) != encrypt(b"same", KEY.to_public())


def test_another_key_opens_nothing():
    with pytest.raises(CannotOpen):
        decrypt(SEALED, Identity.generate())


def test_both_halves_of_the_lock_are_needed(monkeypatch):
    """Someone who has broken only one of the two, and so has only that half of the key, is left outside."""
    mlkem, x25519 = KEY._private()
    other_mlkem, other_x25519 = Identity.generate()._private()
    for halves in ((mlkem, other_x25519), (other_mlkem, x25519)):
        monkeypatch.setattr(Identity, "_private", lambda _self, halves=halves: halves)
        with pytest.raises(CannotOpen):
            decrypt(SEALED, KEY)
    monkeypatch.setattr(Identity, "_private", lambda _self: (mlkem, x25519))
    assert decrypt(SEALED, KEY) == b"the people and the key"


def test_any_change_is_noticed():
    for at in range(len(SEALED)):
        changed = bytearray(SEALED)
        changed[at] ^= 1
        with pytest.raises(CannotOpen):
            decrypt(bytes(changed), KEY)


def test_a_file_cut_short_or_put_together_differently_is_refused():
    whole = encrypt(bytes(2 * PART + 5), KEY.to_public())
    start = len(whole) - (2 * PART + 5) - 3 * 16
    step = PART + 16
    first, second, last = whole[start : start + step], whole[start + step : start + 2 * step], whole[-21:]
    for content in (
        b"",
        first,
        first + second,
        second + first + last,
        first + last,
        first + second + last + b"0",
    ):
        with pytest.raises(CannotOpen):
            decrypt(whole[:start] + content, KEY)
    for end in range(0, len(SEALED), 7):
        with pytest.raises(CannotOpen):
            decrypt(SEALED[:end], KEY)


def test_a_mistyped_key_is_noticed():
    secret = str(KEY)
    assert len(secret) == 77
    begins = len("AGE-SECRET-KEY-PQ-1")
    for at in range(begins, len(secret)):
        wrong = secret[:at] + ("Q" if secret[at] != "Q" else "P") + secret[at + 1 :]
        with pytest.raises(NotAKey):
            Identity.from_str(wrong)
    for wrong in (
        "",
        "1",
        "AGE-SECRET-KEY-PQ-1",
        secret[:-1],
        secret + "Q",
        secret[:30] + secret[30:].lower(),
    ):
        with pytest.raises(NotAKey):
            Identity.from_str(wrong)


def test_only_such_a_public_key_is_taken():
    for wrong in ("age1", KEY.to_public()[:-1], str(KEY), age._to_bech32("age1pq", bytes(5))):
        with pytest.raises(NotAKey):
            encrypt(b"", wrong)


def test_the_secret_does_not_show_in_a_log():
    assert "00" not in repr(KEY) and repr(KEY.seed) not in repr(KEY)
