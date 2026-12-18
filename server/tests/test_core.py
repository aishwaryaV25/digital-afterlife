"""Invariants of the pure core: canonical JSON, Merkle trees, checkpoints and erasure coding."""

from __future__ import annotations

import hashlib
import itertools
import json
import random

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from afterlife.core import canonical, merkle
from afterlife.core.checkpoint import COSIGNATURE, SIGNATURE, BadCheckpoint, Checkpoint, Signer, Verifier
from afterlife.core.erasure import MAX_FRAGMENTS, WINDOW, Policy, decode, digest_file, encode

text = st.text(st.characters(exclude_categories=["Cs"]), max_size=12)
values = st.recursive(
    st.none() | st.booleans() | st.integers(-(2**53) + 1, 2**53 - 1) | text,
    lambda inner: st.lists(inner, max_size=4) | st.dictionaries(text, inner, max_size=4),
    max_leaves=12,
)


# --- canonical JSON ---------------------------------------------------------------------------------


@given(values)
def test_canonical_round_trip(value):
    data = canonical.encode(value)
    assert json.loads(data) == value
    assert canonical.decode(data) == value


@given(st.dictionaries(text, st.integers(0, 9), max_size=6), st.randoms())
def test_canonical_ignores_insertion_order(value, rng):
    items = list(value.items())
    rng.shuffle(items)
    assert canonical.encode(dict(items)) == canonical.encode(value)


def test_canonical_orders_keys_by_utf16_like_javascript():
    # U+FB33 sorts before U+1F600 by code point, but after it by UTF-16 code unit (RFC 8785, 3.2.3).
    assert list(json.loads(canonical.encode({"\ufb33": 1, "\U0001f600": 2}))) == ["\U0001f600", "\ufb33"]


@pytest.mark.parametrize("value", [1.5, 2**53, "\ud800", {1: "x"}, b"x", {"a": float("nan")}])
def test_canonical_refuses_what_it_cannot_represent(value):
    with pytest.raises(canonical.NotCanonical):
        canonical.encode(value)


@pytest.mark.parametrize(
    "data", [b'{"b":1,"a":2}', b'{"a": 1}', b'{"a":1,"a":1}', b"1.0", b"\xff", b"", b"[" * 99999]
)
def test_canonical_decode_is_strict(data):
    with pytest.raises(canonical.NotCanonical):
        canonical.decode(data)


# --- Merkle trees -----------------------------------------------------------------------------------

LEAVES = [merkle.leaf_hash(str(index).encode()) for index in range(70)]


def reference_root(leaves):
    """RFC 9162 section 2.1.1, written straight from the definition as an independent check."""
    if not leaves:
        return hashlib.sha256(b"").digest()
    if len(leaves) == 1:
        return leaves[0]
    split = 1
    while split * 2 < len(leaves):
        split *= 2
    return hashlib.sha256(b"\x01" + reference_root(leaves[:split]) + reference_root(leaves[split:])).digest()


def test_merkle_known_answers():
    # Certificate Transparency reference vectors.
    inputs = [
        "",
        "00",
        "10",
        "2021",
        "3031",
        "40414243",
        "5051525354555657",
        "606162636465666768696a6b6c6d6e6f",
    ]
    leaves = [merkle.leaf_hash(bytes.fromhex(item)) for item in inputs]
    assert merkle.root([]).hex() == "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"
    assert merkle.root(leaves[:1]).hex() == "6e340b9cffb37a989ca544e6bb780a2c78901d3fb33738768511a30617afa01d"
    assert merkle.root(leaves).hex() == "5dc9da79a70659a9ad559cb701ded9a2ab9d823aad2f4960cfe370eff4604328"


def test_merkle_roots_match_the_definition():
    for size in range(len(LEAVES)):
        assert merkle.root(LEAVES[:size]) == reference_root(LEAVES[:size])


def test_every_inclusion_proof_holds_only_where_it_should():
    for size in range(1, 34):
        root = merkle.root(LEAVES[:size])
        for index in range(size):
            proof = merkle.inclusion_proof(LEAVES[:size], index)
            assert merkle.verify_inclusion(LEAVES[index], index, size, proof, root)
            assert not merkle.verify_inclusion(LEAVES[index + 1], index, size, proof, root)
            assert not merkle.verify_inclusion(
                LEAVES[index], index, size, [*proof, proof[0] if proof else root], root
            )
            if size > 1:
                assert not merkle.verify_inclusion(LEAVES[index], (index + 1) % size, size, proof, root)
                assert not merkle.verify_inclusion(LEAVES[index], index, size, proof[:-1], root)


def test_every_consistency_proof_holds_and_rewrites_are_caught():
    for new in range(1, 34):
        new_root = merkle.root(LEAVES[:new])
        for old in range(new + 1):
            old_root = merkle.root(LEAVES[:old])
            proof = merkle.consistency_proof(LEAVES[:new], old)
            assert merkle.verify_consistency(old, new, old_root, new_root, proof)
            if 0 < old < new:
                rewritten = [merkle.leaf_hash(b"forged"), *LEAVES[1:new]]
                forged_root = merkle.root(rewritten)
                forged_proof = merkle.consistency_proof(rewritten, old)
                assert not merkle.verify_consistency(old, new, old_root, forged_root, forged_proof)
                assert not merkle.verify_consistency(old, new, old_root, new_root, proof[:-1])


# --- checkpoints ------------------------------------------------------------------------------------


@pytest.fixture
def signer(tmp_path):
    return Signer.load_or_create(tmp_path / "vault.pem", "vault.example", SIGNATURE)


@pytest.fixture
def witness(tmp_path):
    return Signer.load_or_create(tmp_path / "node.pem", "node-1.example", COSIGNATURE)


def test_checkpoint_round_trip_and_signatures(signer, witness, tmp_path):
    signed = signer.sign(Checkpoint("vault.example/ledger", 3, merkle.root(LEAVES[:3])))
    signed = signed.with_signatures(witness.cosign(signed, 1_800_000_000))
    parsed = Checkpoint.parse(signed.text())
    assert parsed == signed
    assert signer.verifier.verify(parsed) and witness.verifier.verify(parsed)
    assert Verifier.parse(str(signer.verifier)) == signer.verifier
    # The key survives a restart.
    assert (
        Signer.load_or_create(tmp_path / "vault.pem", "vault.example", SIGNATURE).verifier == signer.verifier
    )


def test_signatures_do_not_transfer_to_another_tree(signer, witness):
    signed = signer.sign(Checkpoint("vault.example/ledger", 3, merkle.root(LEAVES[:3])))
    signed = signed.with_signatures(witness.cosign(signed, 5))
    for other in (
        Checkpoint(signed.origin, 4, signed.root, signed.signatures),
        Checkpoint(signed.origin, 3, merkle.root(LEAVES[:4]), signed.signatures),
        Checkpoint("elsewhere/ledger", 3, signed.root, signed.signatures),
    ):
        assert not signer.verifier.verify(other)
        assert not witness.verifier.verify(other)


@pytest.mark.parametrize(
    "mangle",
    [
        lambda t: t.replace("\n3\n", "\n03\n"),
        lambda t: t.replace("\n3\n", "\n٣\n"),
        lambda t: t.replace("\n", "\r\n"),
        lambda t: t.replace("— ", "- "),
        lambda t: t.rstrip("\n"),
        lambda t: "",
    ],
)
def test_malformed_checkpoints_are_refused(signer, mangle):
    good = signer.sign(Checkpoint("vault.example/ledger", 3, merkle.root(LEAVES[:3]))).text()
    with pytest.raises(BadCheckpoint):
        Checkpoint.parse(mangle(good))


# --- erasure coding ---------------------------------------------------------------------------------


def test_every_k_subset_rebuilds_the_object(tmp_path):
    """Exhaustive for small codes: the property that a badly chosen matrix breaks."""
    rng = random.Random(7)
    for k, n in [(1, 3), (2, 3), (3, 5), (4, 6), (5, 8)]:
        policy = Policy(k, n)
        source = tmp_path / f"source-{k}-{n}"
        source.write_bytes(rng.randbytes(1001))
        workdir = tmp_path / f"w-{k}-{n}"
        workdir.mkdir()
        fragments = {f.index: f.path for f in encode(source, policy, workdir)}
        for subset in itertools.combinations(range(n), k):
            target = tmp_path / "out"
            assert decode({i: fragments[i] for i in subset}, policy, 1001, target) == digest_file(source)
            assert target.read_bytes() == source.read_bytes()


def test_parity_matrix_is_mds_at_the_largest_size():
    from afterlife.core.erasure import _invert

    rng = random.Random(1)
    policy = Policy(16, MAX_FRAGMENTS)
    for _ in range(40):
        _invert([policy.row(index) for index in rng.sample(range(policy.n), policy.k)])


@settings(max_examples=60, deadline=None)
@given(data=st.binary(max_size=400), k=st.integers(1, 6), extra=st.integers(0, 4), rng=st.randoms())
def test_round_trip_any_length(tmp_path_factory, data, k, extra, rng):
    policy, base = Policy(k, k + extra), tmp_path_factory.mktemp("rs")
    (base / "source").write_bytes(data)
    fragments = {f.index: f for f in encode(base / "source", policy, base)}
    assert all(digest_file(f.path) == f.sha256 for f in fragments.values())
    chosen = rng.sample(range(policy.n), k)
    result = decode({i: fragments[i].path for i in chosen}, policy, len(data), base / "out")
    assert (base / "out").read_bytes() == data
    assert result == hashlib.sha256(data).hexdigest()


@pytest.mark.parametrize("size", [WINDOW - 1, WINDOW, WINDOW + 1, 3 * WINDOW, 3 * WINDOW + 1])
def test_window_boundaries(tmp_path, size):
    policy = Policy(3, 5)
    (tmp_path / "source").write_bytes(random.Random(size).randbytes(size))
    fragments = {f.index: f.path for f in encode(tmp_path / "source", policy, tmp_path)}
    digest = decode({i: fragments[i] for i in (1, 3, 4)}, policy, size, tmp_path / "out")
    assert digest == digest_file(tmp_path / "source")


def test_data_fragments_concatenate_to_the_original(tmp_path):
    (tmp_path / "source").write_bytes(b"readable without our software" * 9)
    fragments = encode(tmp_path / "source", Policy(3, 5), tmp_path)
    joined = b"".join(f.path.read_bytes() for f in fragments[:3])
    assert joined[: 29 * 9] == (tmp_path / "source").read_bytes()


def test_rebuilding_one_fragment_gives_the_same_bytes(tmp_path):
    (tmp_path / "source").write_bytes(random.Random(3).randbytes(5000))
    (tmp_path / "again").mkdir()
    everything = encode(tmp_path / "source", Policy(3, 5), tmp_path)
    again = encode(tmp_path / "source", Policy(3, 5), tmp_path / "again", only={4})
    assert [f.sha256 for f in again] == [everything[4].sha256]


def test_decode_refuses_too_few_or_wrong_length_fragments(tmp_path):
    (tmp_path / "source").write_bytes(b"x" * 100)
    policy = Policy(2, 3)
    fragments = {f.index: f.path for f in encode(tmp_path / "source", policy, tmp_path)}
    with pytest.raises(ValueError, match="need 2"):
        decode({0: fragments[0]}, policy, 100, tmp_path / "out")
    fragments[1].write_bytes(b"short")
    with pytest.raises(ValueError, match="wrong length"):
        decode({0: fragments[0], 1: fragments[1]}, policy, 100, tmp_path / "out")
