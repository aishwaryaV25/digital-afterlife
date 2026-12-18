"""A storage node on its own: what it accepts, what it refuses, and what survives a restart."""

from __future__ import annotations

import hashlib
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from hypothesis import given
from hypothesis import strategies as st

from afterlife.core import merkle
from afterlife.core.checkpoint import SIGNATURE, Checkpoint, Signer, Verifier
from afterlife.node.app import NodeSettings, create_node
from afterlife.node.store import BlobStore, Changed, Overtaken, Tags
from afterlife.node.witness import Gap, Refused, Witness
from afterlife.only_one import AlreadyRunning

SECRET = "a-test-secret-that-is-long-enough"
DATA = b"the bytes that must survive" * 50
SHA = hashlib.sha256(DATA).hexdigest()


def start(root, **settings):
    node = create_node(NodeSettings(name="north", secret=SECRET, data=root, **settings))
    return TestClient(node, headers={"authorization": f"Bearer {SECRET}"})


@pytest.fixture
def node(tmp_path):
    return start(tmp_path / "north", faults=True)


def test_stores_and_returns_exact_bytes(node):
    assert node.put(f"/store/blobs/{SHA}", content=DATA).status_code == 201
    assert node.get(f"/store/blobs/{SHA}").content == DATA
    again = node.put(f"/store/blobs/{SHA}", content=DATA)
    assert (again.status_code, again.json()["stored"]) == (200, False)
    assert node.get("/health").json()["blobs"] == 1


def test_refuses_bytes_that_do_not_match_the_address(node, tmp_path):
    assert node.put(f"/store/blobs/{SHA}", content=DATA + b"!").status_code == 422
    assert node.get(f"/store/blobs/{SHA}").status_code == 404
    assert not list((tmp_path / "north/staging").iterdir())


@pytest.mark.parametrize("digest", ["..%2f..%2fkey.pem", "A" * 64, "0" * 63, "0" * 64 + "x"])
def test_addresses_cannot_leave_the_store(node, digest):
    assert node.get(f"/store/blobs/{digest}").status_code in (404, 422)
    assert node.put(f"/store/blobs/{digest}", content=b"x").status_code in (404, 422)


def test_every_route_needs_the_secret(node):
    for headers in ({"authorization": ""}, {"authorization": "Bearer nope"}, {"authorization": "Bearer ü"}):
        raw = {key: value.encode("utf-8") for key, value in headers.items()}
        assert node.get("/health", headers=raw).status_code == 401
        assert node.put(f"/store/blobs/{SHA}", content=DATA, headers=raw).status_code == 401
        assert node.post("/faults", json={"action": "offline"}, headers=raw).status_code == 401


def test_corruption_is_found_and_repair_keeps_the_evidence(node, tmp_path):
    node.put(f"/store/blobs/{SHA}", content=DATA)
    node.post("/faults", json={"action": "corrupt", "sha256": SHA})
    report = node.post(f"/store/blobs/{SHA}/audit").json()
    assert report["outcome"] == "corrupt" and report["sha256"] != SHA

    assert node.put(f"/store/blobs/{SHA}", content=DATA).json()["stored"] is True
    assert node.post(f"/store/blobs/{SHA}/audit").json()["outcome"] == "intact"
    evidence = list((tmp_path / "north/quarantine").iterdir())
    assert len(evidence) == 1 and evidence[0].read_bytes() != DATA
    assert node.get("/health").json()["blobs"] == 1

    node.delete(f"/store/blobs/{SHA}")
    assert not list((tmp_path / "north/quarantine").iterdir())


def test_offline_drill_refuses_everything_until_it_ends(node):
    node.put(f"/store/blobs/{SHA}", content=DATA)
    node.post("/faults", json={"action": "offline"})
    assert node.get("/health").status_code == 503
    assert node.get(f"/store/blobs/{SHA}").status_code == 503
    node.post("/faults", json={"action": "online"})
    assert node.get(f"/store/blobs/{SHA}").content == DATA


def test_faults_do_not_exist_unless_enabled(tmp_path):
    assert start(tmp_path / "plain").post("/faults", json={"action": "offline"}).status_code == 404


def test_size_limit_applies_to_what_is_actually_sent(tmp_path):
    node = start(tmp_path / "small", max_blob=100)
    assert node.put(f"/store/blobs/{SHA}", content=iter([DATA])).status_code == 413


def test_restart_discards_unacknowledged_uploads(node, tmp_path):
    (tmp_path / "north/staging/half-written").write_bytes(b"partial")
    node.put(f"/store/blobs/{SHA}", content=DATA)
    node.app.state.only_one.release()
    restarted = start(tmp_path / "north")
    assert not list((tmp_path / "north/staging").iterdir())
    assert restarted.get("/health").json()["bytes"] == len(DATA)


def test_two_processes_cannot_run_one_node(node, tmp_path):
    """Sharing a signing key, each could cosign a different history without noticing."""
    with pytest.raises(AlreadyRunning):
        start(tmp_path / "north")


def test_a_request_that_waited_cannot_undo_a_later_one(tmp_path):
    """The vault gave up on both first requests, and then asked for the opposite."""
    store = BlobStore(tmp_path)
    digest = hashlib.sha256(b"hello").hexdigest()

    def receive(turn):
        incoming = store.receive("blobs", digest, turn)
        incoming.write(b"hello")
        return incoming

    late_delete, upload = store.turns.arrive(), store.turns.arrive()
    assert receive(upload).commit()
    with pytest.raises(Overtaken):
        store.delete("blobs", digest, late_delete)
    assert store.audit("blobs", digest).outcome == "intact"

    late_upload, delete = store.turns.arrive(), store.turns.arrive()
    assert store.delete("blobs", digest, delete)
    with pytest.raises(Overtaken):
        receive(late_upload).commit()
    assert store.audit("blobs", digest).outcome == "missing"
    assert not list(store.staging.iterdir())

    for turn in (late_delete, upload, late_upload, delete):
        store.turns.leave(turn)
    assert not store.turns._done, "nothing is remembered once nobody waits"


def test_deleting_again_finishes_what_a_crash_interrupted(node, tmp_path):
    node.put(f"/store/blobs/{SHA}", content=DATA)
    node.post("/faults", json={"action": "corrupt", "sha256": SHA})
    node.put(f"/store/blobs/{SHA}", content=DATA)
    evidence = tmp_path / "north/quarantine"
    assert list(evidence.iterdir())
    # The node removed the file, then died before it reached the evidence.
    (tmp_path / "north/blobs" / SHA[:2] / SHA).unlink()
    assert node.delete(f"/store/blobs/{SHA}").status_code == 200
    assert not list(evidence.iterdir())


# --- deleting only what was looked at ---------------------------------------------------------------


def tag_of(node):
    return node.get(f"/store/blobs/{SHA}/tag").json()["tag"]


def delete_if(node, tag):
    return node.delete(f"/store/blobs/{SHA}", headers={"if-match": f'"{tag}"'}).status_code


@pytest.mark.parametrize("already_there", [True, False])
def test_a_deletion_decided_before_an_upload_cannot_undo_it(node, already_there):
    """One vault decides to delete and freezes. Another is told the file is safe. Then the first wakes up."""
    if already_there:
        node.put(f"/store/blobs/{SHA}", content=DATA)
    decided = tag_of(node)
    # With the same bytes already there nothing is written, but the uploader relies on them from now on.
    assert node.put(f"/store/blobs/{SHA}", content=DATA).json()["stored"] is not already_there
    assert delete_if(node, decided) == 412
    assert node.get(f"/store/blobs/{SHA}").content == DATA
    assert delete_if(node, tag_of(node)) == 200
    assert node.get(f"/store/blobs/{SHA}").status_code == 404


def test_a_conditional_deletion_can_be_repeated_until_all_of_it_is_gone(node, tmp_path):
    node.put(f"/store/blobs/{SHA}", content=DATA)
    node.post("/faults", json={"action": "corrupt", "sha256": SHA})
    node.put(f"/store/blobs/{SHA}", content=DATA)
    tag = tag_of(node)
    (tmp_path / "north/blobs" / SHA[:2] / SHA).unlink()
    assert (delete_if(node, tag), delete_if(node, tag)) == (200, 200)
    assert not list((tmp_path / "north/quarantine").iterdir())


def test_a_restart_refuses_deletions_decided_before_it(node, tmp_path):
    node.put(f"/store/blobs/{SHA}", content=DATA)
    decided = tag_of(node)
    node.app.state.only_one.release()
    restarted = start(tmp_path / "north")
    assert delete_if(restarted, decided) == 412
    assert delete_if(restarted, tag_of(restarted)) == 200


def test_only_an_exact_tag_allows_a_deletion(node):
    node.put(f"/store/blobs/{SHA}", content=DATA)
    tag = tag_of(node)
    assert node.get(f"/store/blobs/{SHA}").headers["etag"] == f'"{tag}"'
    for condition in ("", "*", tag, f'W/"{tag}"', '""', '"', f'"{tag}x"'):
        answer = node.delete(f"/store/blobs/{SHA}", headers={"if-match": condition})
        assert answer.status_code == 412, condition
    assert node.delete(f"/store/blobs/{SHA}", headers={"if-match": f'"old", "{tag}"'}).status_code == 200


def test_a_vault_of_the_first_release_can_still_delete(node):
    """It sends no condition. What it may rely on instead is that it is the only vault."""
    node.put(f"/store/blobs/{SHA}", content=DATA)
    assert node.delete(f"/store/blobs/{SHA}").json() == {"deleted": True}
    assert "conditional-delete" in node.get("/health").json()["supports"]


def test_a_refused_deletion_does_not_overtake_an_upload_that_is_waiting(tmp_path):
    store = BlobStore(tmp_path)
    upload, deletion = store.turns.arrive(), store.turns.arrive()
    with pytest.raises(Changed):
        store.delete("blobs", SHA, deletion, {"out of date"})
    incoming = store.receive("blobs", SHA, upload)
    incoming.write(DATA)
    assert incoming.commit()


def test_reading_a_tag_does_not_wait_for_a_write(tmp_path):
    """Storing holds the lock while it reads back what is there, which can be a very large file."""
    store = BlobStore(tmp_path)
    with ThreadPoolExecutor(1) as pool, store._lock:
        assert pool.submit(store.tag, "blobs", SHA).result(timeout=5)


@given(st.integers(0, 3), st.lists(st.tuples(st.booleans(), st.integers(0, 4)), max_size=40))
def test_a_tag_never_outlives_an_upload_however_few_are_remembered(limit, steps):
    tags, seen, stored = Tags(limit), [], Counter()
    for storing, number in steps:
        path = Path(str(number))
        if storing:
            tags.renew(path)
            stored[path] += 1
        else:
            seen.append((path, tags.read(path), stored[path]))
        for looked_at, tag, then in seen:
            if tags.read(looked_at) == tag:
                assert stored[looked_at] == then
        assert len(tags._stored) <= limit


# --- witnessing the ledger --------------------------------------------------------------------------


class Ledger:
    """The smallest thing that can play the vault's part."""

    def __init__(self, folder, name="vault.test"):
        self.signer = Signer.load_or_create(folder / f"{name}.pem", name, SIGNATURE)
        self.entries = []

    def head(self, size=None, entries=None):
        entries = self.entries if entries is None else entries
        size = len(entries) if size is None else size
        root = merkle.root([merkle.leaf_hash(entry) for entry in entries[:size]])
        return self.signer.sign(Checkpoint("vault.test/ledger", size, root)).text()

    def send(self, witness, start=0, entries=None, head=None):
        entries = self.entries if entries is None else entries
        return witness.extend(
            head or self.head(entries=entries), str(self.signer.verifier), start, entries[start:]
        )


@pytest.fixture
def ledger(tmp_path):
    ledger = Ledger(tmp_path)
    ledger.entries = [f"entry {index}".encode() for index in range(5)]
    return ledger


@pytest.fixture
def witness(tmp_path):
    return Witness(tmp_path / "w", "north")


def test_witness_cosigns_growth_and_remembers_it_after_restart(ledger, witness, tmp_path):
    ledger.send(witness)
    ledger.entries += [b"entry 5", b"entry 6"]
    cosignature = ledger.send(witness, start=5)
    signed = Checkpoint.parse(ledger.head()).with_signatures(cosignature)
    assert Verifier.parse(str(witness.signer.verifier)).verify(signed)

    reopened = Witness(tmp_path / "w", "north")
    assert reopened.size == 7 and not reopened.damaged
    ledger.entries.append(b"entry 7")
    ledger.send(reopened, start=7)


def test_witness_asks_for_entries_it_missed(ledger, witness):
    with pytest.raises(Gap) as gap:
        ledger.send(witness, start=3)
    assert gap.value.size == 0


def test_witness_refuses_rewritten_history(ledger, witness):
    """The vault holds the key and recomputes everything correctly. The past still may not change."""
    ledger.send(witness)
    forged = [b"entry 0", b"nothing happened", *ledger.entries[2:], b"entry 5"]
    with pytest.raises(Refused, match="differ"):
        ledger.send(witness, entries=forged)
    # Sending only the new entry does not help: the root no longer follows from what the node holds.
    with pytest.raises(Refused, match="does not match"):
        ledger.send(witness, start=5, entries=forged)
    assert witness.size == 5


def test_witness_signs_no_rollback_but_says_how_far_it_has_come(ledger, witness):
    ledger.send(witness)
    ledger.entries = ledger.entries[:3]
    with pytest.raises(Gap) as ahead:
        ledger.send(witness)
    assert ahead.value.size == 5
    assert witness.checkpoint.size == 5


def test_an_older_offer_that_arrives_late_is_not_an_offence(node, ledger):
    """Two vaults share one history, and the one that knows less of it is heard second."""

    def offer(size):
        entries = [entry.decode() for entry in ledger.entries[:size]]
        key = str(ledger.signer.verifier)
        batch = {"checkpoint": ledger.head(size), "vault_key": key, "start": 0, "entries": entries}
        return node.post("/ledger", json=batch)

    assert offer(5).status_code == 200
    late = offer(3)
    assert (late.status_code, late.json()["size"]) == (409, 5)
    assert node.get("/health").json()["ledger_size"] == 5


def test_a_shorter_history_that_is_a_different_one_is_an_offence(ledger, witness):
    """The entries sent are the true ones. Only the signed root shows that the vault tells two stories."""
    ledger.send(witness)
    forged = ledger.head(entries=[b"entry 0", b"nothing happened", b"entry 2"])
    with pytest.raises(Refused, match="contradicts"):
        ledger.send(witness, entries=ledger.entries[:3], head=forged)
    with pytest.raises(Refused, match="contradicts"):
        ledger.send(witness, start=5, head=forged)
    assert witness.checkpoint.size == 5


def test_witness_refuses_another_vault(ledger, witness, tmp_path):
    ledger.send(witness)
    impostor = Ledger(tmp_path, "impostor.test")
    impostor.entries = [*ledger.entries, b"entry 5"]
    with pytest.raises(Refused, match="pinned"):
        impostor.send(witness)


def test_damaged_witness_recovers_only_to_the_history_it_signed(ledger, witness, tmp_path):
    ledger.send(witness)
    path = tmp_path / "w/ledger/entries.jsonl"
    path.write_bytes(path.read_bytes().replace(b"entry 2", b"entry X"))
    reopened = Witness(tmp_path / "w", "north")
    assert reopened.damaged
    with pytest.raises(Refused, match="resent history"):
        ledger.send(reopened, entries=[b"entry 0", b"lie", *ledger.entries[2:]])
    ledger.entries.append(b"entry 5")
    ledger.send(reopened)
    assert reopened.size == 6 and not reopened.damaged


def test_entries_written_without_a_checkpoint_do_not_count(ledger, witness, tmp_path):
    ledger.send(witness)
    with (tmp_path / "w/ledger/entries.jsonl").open("ab") as stream:
        stream.write(b"entry 5\nhalf an en")
    reopened = Witness(tmp_path / "w", "north")
    assert reopened.size == 5 and not reopened.damaged
    ledger.entries.append(b"entry 5")
    ledger.send(reopened, start=5)


def test_half_a_line_left_by_a_crash_does_not_spoil_the_next_entry(ledger, witness, tmp_path):
    ledger.send(witness)
    with (tmp_path / "w/ledger/entries.jsonl").open("ab") as stream:
        stream.write(b"half an en")
    ledger.entries.append(b"entry 5")
    ledger.send(Witness(tmp_path / "w", "north"), start=5)
    again = Witness(tmp_path / "w", "north")
    assert again.size == 6 and not again.damaged


@pytest.mark.parametrize("spoil", [Path.unlink, lambda path: path.write_text("not a checkpoint")])
def test_losing_the_checkpoint_does_not_make_a_witness_forget(ledger, witness, tmp_path, spoil):
    ledger.send(witness)
    spoil(tmp_path / "w/ledger/checkpoint.txt")
    reopened = Witness(tmp_path / "w", "north")
    assert reopened.size == 5
    with pytest.raises(Refused, match="differ"):
        ledger.send(reopened, entries=[b"another", b"history", b"entirely"])
    ledger.entries.append(b"entry 5")
    assert ledger.send(reopened, start=5)


def test_a_damaged_witness_relearns_its_history_in_batches(ledger, witness, tmp_path):
    ledger.send(witness)
    path = tmp_path / "w/ledger/entries.jsonl"
    path.write_bytes(b"entry 0\n")
    reopened = Witness(tmp_path / "w", "north")
    assert reopened.damaged
    lies = [b"entry 0", b"lie", *ledger.entries[2:]]
    assert ledger.send(reopened, entries=lies[:3]) is None
    with pytest.raises(Refused, match="resent history"):
        ledger.send(reopened, start=3, entries=lies)
    assert reopened.size == 0, "it starts over, remembering only what it signed"
    assert ledger.send(reopened, entries=ledger.entries[:3]) is None
    assert ledger.send(reopened, start=3) and not reopened.damaged
    assert Witness(tmp_path / "w", "north").size == 5


def test_ledger_over_http(node, ledger):
    batch = {
        "checkpoint": ledger.head(),
        "vault_key": str(ledger.signer.verifier),
        "start": 2,
        "entries": [entry.decode() for entry in ledger.entries[2:]],
    }
    gap = node.post("/ledger", json=batch)
    assert (gap.status_code, gap.json()["size"]) == (409, 0)
    batch |= {"start": 0, "entries": [entry.decode() for entry in ledger.entries]}
    assert node.post("/ledger", json=batch).json()["size"] == 5
    assert node.get("/ledger/entries", params={"start": 4}).json()["entries"] == ["entry 4"]
    assert node.post("/ledger", json=batch | {"checkpoint": "nonsense"}).status_code == 422
