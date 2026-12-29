"""Bad luck in combination: the orders of events in which a vault could lose or reveal something.

Most of these were found by reviewing the code for ways to break its promises, and failed when first written.
"""

from __future__ import annotations

import hashlib
import random
import sqlite3
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
from datetime import timedelta
from types import SimpleNamespace

import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from fastapi.testclient import TestClient
from sqlalchemy import func, insert, select, text, update

from afterlife.core import canonical
from afterlife.core.checkpoint import SIGNATURE, Checkpoint, Signer
from afterlife.only_one import AlreadyRunning
from afterlife.vault import nodes as nodes_module
from afterlife.vault import people as people_module
from afterlife.vault import resurrect as resurrect_module
from afterlife.vault.app import Topics, create_app
from afterlife.vault.config import NodeAddress
from afterlife.vault.db import Base, Database, Deletion, Event, Fragment, NodeState, Object, Version
from afterlife.vault.nodes import AuditResult, NodeRefused, Testimony, Unreachable
from afterlife.vault.objects import NotEnoughNodes, Unrecoverable
from afterlife.vault.people import BadName
from afterlife.vault.resurrect import CannotResurrect, resurrect
from afterlife.vault.service import Vault
from conftest import POSTGRES, drop_database, new_database

DATA = random.Random(12).randbytes(30_000)
SHA = hashlib.sha256(DATA).hexdigest()

# These look for files on the nodes by their digests. test_encryption.py and others do so for encrypted ones.
pytestmark = pytest.mark.plain


def lose_the_database(world):
    key = (world.root / "vault/vault-key.pem").read_bytes()
    (world.root / "fresh").mkdir()
    (world.root / "fresh/vault-key.pem").write_bytes(key)
    return world.open("fresh")


def holders(world, sha256, kind="blobs"):
    return {name for name in world.names if (world.root / name / kind / sha256[:2] / sha256).exists()}


# --- copies nobody is keeping track of --------------------------------------------------------------


def test_a_copy_left_behind_by_a_move_can_still_save_the_file(world):
    """The node everyone gave up on returns with the only good copy, which is queued for deletion."""
    ada = world.person()
    world.open("vault", relocate_after_seconds=0)
    asset_id, _ = world.add(ada, DATA)
    lost = world.fragments(asset_id)[0][1]
    world.fault(lost, "offline")
    world.vault.monitor.tick()
    for _, node, sha256, _ in world.fragments(asset_id):
        assert node != lost
        world.fault(node, "corrupt", sha256)
    world.fault(lost, "online")
    world.vault.monitor.tick(check_everything=True)
    assert world.states(asset_id) == {"intact"} and world.read(ada, asset_id) == DATA
    assert lost not in holders(world, SHA), "once the file is whole without it, the old copy goes"


def test_a_copy_left_behind_stays_while_the_file_is_not_whole(world):
    ada = world.person()
    world.open("vault", relocate_after_seconds=0)
    asset_id, _ = world.add(ada, DATA)
    lost = world.fragments(asset_id)[0][1]
    world.fault(lost, "offline")
    world.vault.monitor.tick()
    world.vault.objects._relocate_after *= 0
    world.open("vault", relocate_after_seconds=3600)
    # The catalogue still believes this copy is fine. Only reading it back shows that it is not.
    _, node, _, _ = world.fragments(asset_id)[1]
    world.blob(node, SHA).write_bytes(b"rotten")
    world.fault(lost, "online")
    world.vault.monitor.poll_nodes()
    assert world.vault.objects.process_deletions() > 0
    assert lost in holders(world, SHA)
    assert world.fragments(asset_id)[1][3] == "corrupt", "and looking revealed the damage"


def test_withdrawing_reaches_copies_the_catalogue_does_not_know_about(world):
    """A move that died between writing the new copy and recording it leaves one like this."""
    ada = world.person()
    asset_id, _ = world.add(ada, DATA)
    homes = {node for _, node, _, _ in world.fragments(asset_id)}
    stray = next(name for name in world.names if name not in homes)
    world.vault.nodes[stray].put("blobs", SHA, DATA)
    world.vault.archive.withdraw(ada, asset_id)
    assert not holders(world, SHA)


def test_a_node_restored_from_an_old_backup_gives_up_what_was_withdrawn(world):
    ada = world.person()
    asset_id, _ = world.add(ada, DATA, policy_id="coded-3-5")
    fragments = world.fragments(asset_id)
    with world.vault.db.read() as session:
        version = session.get(Version, (asset_id, 1))
        manifest, digest = version.manifest, version.manifest_sha256
    _, node, piece, _ = fragments[0]
    saved = world.blob(node, piece).read_bytes()
    world.vault.archive.withdraw(ada, asset_id)
    assert not holders(world, piece) and not holders(world, digest, "manifests")

    world.vault.nodes[node].put("blobs", piece, saved)
    world.vault.nodes[node].put("manifests", digest, manifest)
    world.vault.monitor.tick()
    assert not holders(world, piece) and not holders(world, digest, "manifests")


def test_a_node_cannot_have_the_last_good_copy_deleted_by_claiming_to_have_one(world, monkeypatch):
    """The copy moved. Its new home lost it, and says that all is well."""
    world.vault.objects._relocate_after = timedelta(0)
    ada = world.person()
    asset_id, _ = world.add(ada, DATA)
    _, old, _, _ = world.fragments(asset_id)[0]
    world.fault(old, "offline")
    world.vault.monitor.tick()
    homes = [node for _, node, _, _ in world.fragments(asset_id)]
    assert old not in homes
    for name in homes:
        world.blob(name, SHA).unlink()
        said = AuditResult(outcome="intact", sha256=SHA)
        monkeypatch.setattr(world.vault.nodes[name], "audit", lambda *_args, said=said: said)
    world.fault(old, "online")
    world.vault.monitor.poll_nodes()
    world.vault.objects.process_deletions()
    assert holders(world, SHA) == {old}
    world.vault.monitor.tick()
    assert world.read(ada, asset_id) == DATA


def test_a_verdict_that_contradicts_its_own_evidence_is_no_answer(world):
    client = world.vault.nodes["node-1"]
    client._client = answering(b'{"outcome": "intact", "sha256": null}')
    with pytest.raises(Unreachable, match="contradicts itself"):
        client.audit("blobs", SHA)


def test_one_piece_can_stand_for_others_that_are_the_same(world):
    """Every piece of a file of zeros is a piece of zeros."""
    ada = world.person()
    asset_id, _ = world.add(ada, bytes(30_000), policy_id="coded-3-5")
    for name in [node for _, node, _, _ in world.fragments(asset_id)][:4]:
        world.fault(name, "offline")
    assert world.read(ada, asset_id) == bytes(30_000)


def test_files_the_catalogue_does_not_recognise_are_left_alone(world):
    """They may be the last trace of something a damaged catalogue has forgotten."""
    other = hashlib.sha256(b"who knows").hexdigest()
    world.vault.nodes["node-1"].put("blobs", other, b"who knows")
    world.vault.nodes["node-1"].put("manifests", other, b"who knows")
    world.vault.monitor.tick(check_everything=True)
    assert holders(world, other) == holders(world, other, "manifests") == {"node-1"}


def test_deletions_are_carried_out_one_queue_at_a_time(world, monkeypatch):
    """SQLite reuses row IDs, so two workers on one snapshot could cross out each other's work."""
    ada = world.person()
    assets = [world.add(ada, bytes([n]) * 100)[0] for n in range(4)]
    objects, busy, most = world.vault.objects, 0, 0
    original = objects._may_delete

    def watched(item):
        nonlocal busy, most
        busy += 1
        most = max(most, busy)
        try:
            return original(item)
        finally:
            busy -= 1

    monkeypatch.setattr(objects, "_may_delete", watched)
    with ThreadPoolExecutor(4) as pool:
        list(pool.map(lambda asset: world.vault.archive.withdraw(ada, asset), assets))
    assert most == 1
    with world.vault.db.read() as session:
        waiting = select(func.count()).select_from(Deletion).where(Deletion.done_at.is_(None))
        assert session.scalar(waiting) == 0


# --- losing the catalogue at the worst moment -------------------------------------------------------


def test_a_receipt_means_the_nodes_already_have_the_record(world):
    ada = world.person()
    receipt = world.vault.archive.ingest(ada, world.submission(DATA, title="Just in time"))
    assert receipt.recorded
    # No monitoring round has run since. The catalogue is destroyed the moment the upload returns.
    vault = lose_the_database(world)
    report, key = resurrect(vault, "Ada again")
    assert (report.assets, report.missing_manifests, report.unreadable) == (1, [], [])
    assert world.read(vault.people.by_key(key), receipt.id) == DATA


def test_a_receipt_says_so_when_too_few_nodes_have_the_record(world):
    ada = world.person()
    for name in world.names[:3]:
        world.fault(name, "offline")
    world.vault.monitor.poll_nodes()
    assert not world.vault.archive.ingest(ada, world.submission(DATA)).recorded


def test_a_withdrawal_survives_losing_the_catalogue_and_is_still_carried_out(world):
    ada = world.person()
    kept, _ = world.add(ada, DATA)
    gone, _ = world.add(ada, b"private" * 900, "diary.txt", policy_id="coded-3-5")
    _, away, piece, _ = world.fragments(gone)[0]
    world.fault(away, "offline")
    world.vault.monitor.poll_nodes()
    assert world.vault.archive.withdraw(ada, gone), "four of five nodes are a quorum"

    vault = lose_the_database(world)
    report, key = resurrect(vault, "Ada again")
    owner = vault.people.by_key(key)
    assert (report.assets, report.withdrawn) == (1, 1)
    assert world.read(owner, kept) == DATA
    assert vault.archive.search(owner, withdrawn=True)[1] == 1
    with vault.db.read() as session:
        assert not session.get(Version, (gone, 1)).manifest
    # The node that slept through all of it comes back with everything it had.
    assert away in holders(world, piece)
    world.fault(away, "online")
    vault.monitor.tick()
    vault.monitor.tick()
    assert away not in holders(world, piece)
    assert len(vault.nodes[away].inventory("manifests")) == 1


def test_recovery_refuses_to_guess_when_it_may_be_missing_the_newest_entries(world):
    asset_id, _ = world.add(world.person(), DATA)
    vault = lose_the_database(world)
    for name in world.names[:3]:
        world.fault(name, "offline")
    with pytest.raises(CannotResurrect, match="--accept-fewer"):
        resurrect(vault, "Ada again")
    report, _ = resurrect(vault, "Ada again", accept_fewer=True)
    assert report.assets == 1 and len(report.agreeing_nodes) == 2
    for name in world.names[:3]:
        world.fault(name, "online")
    vault.monitor.tick()
    assert world.states(asset_id) == {"intact"}


def test_one_lying_node_cannot_stop_or_win_a_recovery(world, monkeypatch):
    world.add(world.person(), DATA)
    vault = lose_the_database(world)
    liar, truth = vault.nodes["node-3"], vault.nodes["node-3"].ledger()
    forger = Signer.load_or_create(world.root / "forger.pem", vault.settings.name, SIGNATURE)
    longer = forger.sign(Checkpoint(vault.ledger.origin, truth.size + 50, bytes(32)))
    lie = Testimony(size=longer.size, damaged=False, checkpoint=longer.text(), verifier=truth.verifier)
    monkeypatch.setattr(liar, "ledger", lambda: lie)
    report, _ = resurrect(vault, "Ada again")
    assert report.ignored_nodes == ["node-3"] and report.assets == 1


def test_a_failed_recovery_leaves_nothing_behind(world):
    world.add(world.person(), DATA)
    vault = lose_the_database(world)
    with pytest.raises(BadName):
        resurrect(vault, "   ")
    assert vault.ledger.size() == 0
    assert resurrect(vault, "Ada again")[0].assets == 1


def recover_without_a_manifest(world, asset_id, number):
    """Two nodes are the only ones with one manifest, and both are away while the catalogue is rebuilt."""
    with world.vault.db.read() as session:
        digest = session.get(Version, (asset_id, number)).manifest_sha256
    for name in world.names[:3]:
        node = world.vault.nodes[name]
        node.delete("manifests", digest, node.tag("manifests", digest))
    vault = lose_the_database(world)
    for name in world.names[3:]:
        world.fault(name, "offline")
    report, key = resurrect(vault, "Ada again")
    assert report.missing_manifests == [f"{asset_id} version {number}"]
    return vault, key, digest


def test_a_version_missing_from_a_recovery_keeps_its_number_and_returns_later(world):
    ada = world.person()
    asset_id, _ = world.add(ada, b"first")
    world.add(ada, DATA, asset_id=asset_id)
    vault, key, second = recover_without_a_manifest(world, asset_id, 2)

    owner = vault.people.by_key(key)
    assert world.add(owner, b"third", asset_id=asset_id) == (asset_id, 3)
    with vault.db.read() as session:
        manifest = canonical.decode(session.get(Version, (asset_id, 3)).manifest)
    assert manifest["version"]["previous_manifest_sha256"] == second

    for name in world.names[3:]:
        world.fault(name, "online")
    vault.monitor.tick()
    vault.monitor.tick()
    assert [world.read(owner, asset_id, number) for number in (1, 2, 3)] == [b"first", DATA, b"third"]


def test_a_version_that_returns_is_looked_after_even_if_an_upload_of_it_had_failed(world):
    """The failed upload left a record of the content that no version needed, until this one came back."""
    asset_id, _ = world.add(world.person(), DATA)
    vault, key, _ = recover_without_a_manifest(world, asset_id, 1)
    owner = vault.people.by_key(key)
    for name in world.names[1:3]:
        world.fault(name, "offline")
    vault.monitor.poll_nodes()
    with pytest.raises(NotEnoughNodes):
        world.add(owner, DATA)
    for name in world.names[1:]:
        world.fault(name, "online")
    vault.monitor.poll_nodes()
    vault._finish_recovery()
    assert world.read(owner, asset_id) == DATA

    _, node, sha256, _ = world.fragments(asset_id)[0]
    world.fault(node, "corrupt", sha256)
    vault.monitor.tick(check_everything=True)
    assert world.states(asset_id) == {"intact"} and world.blob(node, sha256).read_bytes() == DATA


@pytest.mark.parametrize("policy", ["copies-3", "coded-3-5"])
def test_a_recovery_deletes_nothing_that_a_version_it_has_not_found_yet_needs(world, policy):
    """Two people preserved the same file and one withdrew it. The other's manifest is missing for now."""
    ada = world.person()
    kept, _ = world.add(ada, DATA, policy_id=policy)
    gone, _ = world.add(ada, DATA, policy_id=policy)
    world.vault.archive.withdraw(ada, gone)
    pieces = {sha256 for _, _, sha256, _ in world.fragments(kept)}
    before = {piece: holders(world, piece) for piece in pieces}
    vault, key, _ = recover_without_a_manifest(world, kept, 1)
    vault.monitor.tick(check_everything=True)
    assert {piece: holders(world, piece) for piece in pieces} == before

    for name in world.names[3:]:
        world.fault(name, "online")
    vault.monitor.tick()
    vault.monitor.tick()
    assert world.read(vault.people.by_key(key), kept) == DATA
    assert vault.objects.process_deletions() == 0


def test_what_is_withdrawn_during_a_recovery_stays_withdrawn(world, monkeypatch):
    """The withdrawal comes after the recovery looked for what is missing and before it writes that down."""
    ada = world.person()
    asset_id, _ = world.add(ada, b"first")
    world.add(ada, DATA, asset_id=asset_id)
    vault, key, _ = recover_without_a_manifest(world, asset_id, 2)
    owner = vault.people.by_key(key)
    for name in world.names[3:]:
        world.fault(name, "online")

    class Slow(resurrect_module.Findings):
        def __init__(self, *args):
            super().__init__(*args)
            vault.archive.withdraw(owner, asset_id)

    monkeypatch.setattr(resurrect_module, "Findings", Slow)
    resurrect_module.finish(vault)
    with vault.db.read() as session:
        assert {session.get(Version, (asset_id, number)).object_id for number in (1, 2)} == {None}
    vault.monitor.tick()
    assert not holders(world, SHA)


def test_pieces_are_deleted_even_if_no_manifest_is_left_to_name_them(world):
    ada = world.person()
    asset_id, _ = world.add(ada, DATA, policy_id="coded-3-5")
    _, away, piece, _ = world.fragments(asset_id)[0]
    with world.vault.db.read() as session:
        manifest = session.get(Version, (asset_id, 1)).manifest_sha256
    node = world.vault.nodes[away]
    node.delete("manifests", manifest, node.tag("manifests", manifest))
    world.fault(away, "offline")
    world.vault.monitor.poll_nodes()
    world.vault.archive.withdraw(ada, asset_id)
    vault = lose_the_database(world)
    resurrect(vault, "Ada again")
    assert holders(world, piece) == {away}
    world.fault(away, "online")
    vault.monitor.tick()
    assert not holders(world, piece)


def test_recovery_asks_the_nodes_that_were_witnesses_not_only_those_it_is_given(world):
    """The three that saw the withdrawal were retired. The two that slept through it are not enough."""
    ada = world.person()
    asset_id, _ = world.add(ada, DATA, policy_id="copies-5")
    asleep = world.names[3:]
    for name in asleep:
        world.fault(name, "offline")
    world.vault.monitor.poll_nodes()
    assert world.vault.archive.withdraw(ada, asset_id)

    key = (world.root / "vault/vault-key.pem").read_bytes()
    (world.root / "fresh").mkdir()
    (world.root / "fresh/vault-key.pem").write_bytes(key)
    vault = world.open("fresh", names=["node-1", *asleep])
    world.fault("node-1", "offline")
    for name in asleep:
        world.fault(name, "online")
    with pytest.raises(CannotResurrect, match="only 2 of 5 nodes"):
        resurrect(vault, "Ada again")
    world.fault("node-1", "online")
    report, _ = resurrect(vault, "Ada again")
    assert (report.assets, report.withdrawn) == (0, 1)


def test_an_owner_gets_their_key_even_if_the_first_check_fails(world, monkeypatch):
    asset_id, _ = world.add(world.person(), DATA)
    vault = lose_the_database(world)
    tick = vault.monitor.tick
    monkeypatch.setattr(vault.monitor, "tick", lambda **_options: 1 / 0)
    report, key = resurrect(vault, "Ada again")
    assert "stopped early" in report.unfinished
    monkeypatch.setattr(vault.monitor, "tick", tick)
    vault.monitor.tick()
    assert world.read(vault.people.by_key(key), asset_id) == DATA


def test_a_recovered_vault_with_a_long_history_gets_signatures_again(world, monkeypatch):
    """The nodes are further ahead than the first batch, and the new catalogue does not know that."""
    for number in range(8):
        world.person(f"Person {number}")
    world.vault.monitor.tick()
    vault = lose_the_database(world)
    monkeypatch.setattr("afterlife.vault.ledger.BATCH", 3)
    _, key = resurrect(vault, "Ada again")
    assert vault.archive.ingest(vault.people.by_key(key), world.submission(DATA)).recorded


def test_fragments_found_in_unexpected_places_are_used(world):
    """After a recovery with nodes missing, the catalogue only guesses where their fragments should go."""
    ada = world.person()
    asset_id, _ = world.add(ada, DATA, policy_id="coded-3-5")
    object_id = world.object_id(asset_id)
    with world.vault.db.write() as session:
        # Every home is wrong, and shifted by one.
        fragments = session.scalars(
            select(Fragment).where(Fragment.object_id == object_id).order_by(Fragment.position)
        ).all()
        homes = [fragment.node for fragment in fragments]
        for fragment in fragments:
            fragment.node = f"unassigned-{fragment.position}"
        session.flush()
        for fragment, home in zip(fragments, [*homes[1:], homes[0]], strict=True):
            fragment.node, fragment.state = home, "missing"
    assert world.read(ada, asset_id) == DATA
    world.vault.monitor.tick(check_everything=True)
    assert world.states(asset_id) == {"intact"}


# --- things that go wrong quietly -------------------------------------------------------------------


def test_a_damaged_manifest_is_noticed_and_replaced(world):
    asset_id, _ = world.add(world.person(), DATA)
    with world.vault.db.read() as session:
        digest = session.get(Version, (asset_id, 1)).manifest_sha256
    path = world.root / "node-2/manifests" / digest[:2] / digest
    path.write_bytes(path.read_bytes()[:-1] + b"?")
    world.vault.monitor.tick()
    assert hashlib.sha256(path.read_bytes()).hexdigest() == digest
    assert [event["data"]["node"] for event in world.events("manifest.repaired")] == ["node-2"]


def test_a_slow_check_cannot_condemn_what_an_upload_replaced(world):
    ada = world.person()
    asset_id, _ = world.add(ada, DATA)
    position, node, sha256, _ = world.fragments(asset_id)[0]
    object_id = world.object_id(asset_id)
    world.fault(node, "corrupt", sha256)
    stale = world.vault.objects._copies(object_id)[1][position]
    world.add(world.person("Ben"), DATA)
    world.vault.objects._note(object_id, stale, "corrupt", "0" * 64, "node")
    assert world.fragments(asset_id)[position][3] == "intact"


def test_an_outage_of_everything_counts_as_unreadable(world):
    ada = world.person()
    asset_id, _ = world.add(ada, DATA)
    for name in world.names:
        world.fault(name, "offline")
    assert world.vault.monitor.tick(check_everything=True)["unrecoverable"] == 1
    # One is back, but no round has noticed yet. A reader should not have to wait for that.
    world.fault(world.fragments(asset_id)[2][1], "online")
    assert world.read(ada, asset_id) == DATA


def test_a_catalogue_that_points_at_the_wrong_content_is_caught(world):
    ada = world.person()
    right, _ = world.add(ada, DATA)
    wrong, _ = world.add(ada, b"something else")
    other = world.object_id(wrong)
    with world.vault.db.write() as session:
        session.execute(update(Version).where(Version.asset_id == right).values(object_id=other))
    with pytest.raises(Unrecoverable, match="different content"):
        world.read(ada, right)


def answering(*chunks, status=200):
    """A connection to a node that says the same thing to everything."""
    answer = SimpleNamespace(status_code=status, iter_bytes=lambda: iter(chunks))
    return SimpleNamespace(stream=lambda *_args, **_options: nullcontext(answer), close=lambda: None)


@pytest.mark.parametrize("status", [200, 409])
def test_a_node_that_talks_nonsense_does_not_stop_the_others(world, status):
    asset_id, _ = world.add(world.person(), DATA)
    _, node, sha256, _ = world.fragments(asset_id)[0]
    broken = next(name for name in world.names if name != node)
    client = world.vault.nodes[broken]
    client._client = answering(b'{"blobs": "lots", "size": "lots"}', status=status)
    with pytest.raises((Unreachable, NodeRefused)):
        world.vault.ledger._offer(client, 0, world.vault.ledger.size())
    world.fault(node, "corrupt", sha256)
    world.vault.monitor.tick(check_everything=True)
    with world.vault.db.read() as session:
        assert not session.get(NodeState, broken).up
    assert world.fragments(asset_id)[0][3] == "intact"


def test_checking_a_version_never_reports_on_other_content(world):
    """The catalogue was damaged so that one version points at another file, which is perfectly intact."""
    ada = world.person()
    asset_id, _ = world.add(ada, DATA)
    other, _ = world.add(ada, b"something else")
    with world.vault.db.write() as session:
        session.get(Version, (asset_id, 1)).object_id = world.object_id(other)
    _, key = world.vault.people.add("Root", "admin")
    client = TestClient(
        create_app(world.vault, Topics()),
        base_url="http://vault.test",
        headers={"authorization": f"Bearer {key}"},
    )
    path = f"/api/assets/{asset_id}/versions/1"
    for attempt in (
        client.post(f"{path}/verify"),
        client.post(f"{path}/repair"),
        client.get(f"{path}/content"),
    ):
        assert attempt.status_code == 503 and "different content" in attempt.text


def test_a_node_that_never_stops_talking_is_cut_off(world, monkeypatch):
    client = world.vault.nodes["node-1"]
    client._client = answering(*[b" " * 100] * 100, b"{}")
    monkeypatch.setattr(nodes_module, "ANSWER_LIMIT", 5000)
    with pytest.raises(Unreachable):
        client.inventory("blobs")
    monkeypatch.setattr(nodes_module, "ANSWER_LIMIT", 1 << 20)
    monkeypatch.setattr(nodes_module, "ANSWER_SECONDS", -1.0)
    with pytest.raises(Unreachable):
        client.inventory("blobs")
    with pytest.raises(Unreachable, match="too slowly"):
        client.fetch("blobs", SHA, 1000)


def test_one_task_per_node_never_takes_every_worker():
    """The monitor has one task per node, which may wait for a deletion. The deletion needs workers too."""
    names = [f"node-{number}" for number in range(24)]
    secret = "only-for-tests-" * 3
    nodes = nodes_module.Nodes.connect(
        [NodeAddress(name=name, url="http://node", zone="z", secret=secret) for name in names], timeout=1
    )
    done, others = threading.Event(), []
    waiting = threading.Thread(target=lambda: nodes.each(lambda _: done.wait(20), names))
    waiting.start()
    deletion = threading.Thread(target=lambda: others.extend(nodes.each(lambda _: "deleted", names)))
    deletion.start()
    deletion.join(5)
    finished = list(others)
    done.set()
    waiting.join()
    deletion.join()
    nodes.close()
    assert finished == ["deleted"] * len(names)


def test_a_node_that_sends_too_much_is_cut_off(world, tmp_path):
    _, node, sha256, _ = world.fragments(world.add(world.person(), DATA)[0])[0]
    world.blob(node, sha256).write_bytes(DATA + bytes(5 << 20))
    target = tmp_path / "received"
    assert world.vault.nodes[node].fetch("blobs", sha256, len(DATA), target) != sha256
    assert target.stat().st_size <= len(DATA)


def test_a_very_long_version_history_can_still_be_withdrawn(world):
    """More versions than Python allows nested calls."""
    ada = world.person()
    asset_id, _ = world.add(ada, DATA)
    digest = [hashlib.sha256(str(number).encode()).hexdigest() for number in range(1501)]
    with world.vault.db.write() as session:
        first = session.get(Version, (asset_id, 1))
        same = {c.key: getattr(first, c.key) for c in Version.__table__.columns}
        session.execute(
            insert(Object),
            [{"id": f"many-{n}", "sha256": digest[n], "size": 1, "k": 1, "n": 3} for n in range(2, 1501)],
        )
        session.execute(
            insert(Version),
            [
                same
                | {"number": n, "sha256": digest[n], "manifest_sha256": digest[n], "object_id": f"many-{n}"}
                for n in range(2, 1501)
            ],
        )
    started = time.monotonic()
    world.vault.archive.withdraw(ada, asset_id)
    assert time.monotonic() - started < 40, "nobody should wait for every file to be deleted"
    with world.vault.db.read() as session:
        assert session.scalar(select(func.count()).select_from(Object)) == 0
        assert session.scalar(select(func.count()).where(Version.filename != "withdrawn")) == 0


def test_withdrawal_takes_the_notes_too(world):
    ada = world.person()
    asset_id, _ = world.add(ada, DATA, note="Removed my sister's address")
    world.vault.archive.withdraw(ada, asset_id)
    with world.vault.db.read() as session:
        assert session.get(Version, (asset_id, 1)).note == ""


# --- one owner, one history -------------------------------------------------------------------------


def test_two_vaults_in_different_folders_cannot_share_a_database(world):
    settings = world.vault.settings
    elsewhere = settings.model_copy(update={"data": world.root / "elsewhere", "database_url": settings.url})
    with pytest.raises(AlreadyRunning):
        Vault(elsewhere, nodes=world.vault.nodes)


def test_replacing_a_ledger_row_is_refused_by_the_database(world, catalogue_file):
    connection = sqlite3.connect(catalogue_file)
    row = connection.execute("SELECT * FROM events WHERE seq = 1").fetchone()
    marks = ",".join("?" * len(row))
    with pytest.raises(sqlite3.DatabaseError, match="append-only"):
        connection.execute(f"INSERT OR REPLACE INTO events VALUES ({marks})", row)  # noqa: S608
    connection.close()


def test_the_ledger_check_asks_the_nodes_and_not_the_catalogue(world, catalogue_file):
    ledger = world.vault.ledger
    assert ledger.recheck()["matches_witnesses"] is True
    # A catalogue that has lost its checkpoints has nothing to say for itself. The nodes still do.
    with world.vault.db.write() as session:
        session.execute(update(NodeState).values(witnessed=0))
        for event in session.scalars(select(Event).order_by(Event.seq.desc()).limit(1)):
            last = event.seq
    connection = sqlite3.connect(catalogue_file)
    connection.execute("DELETE FROM heads")
    connection.execute("DROP TRIGGER events_no_delete")
    connection.execute("DELETE FROM events WHERE seq = ?", (last,))
    connection.commit()
    connection.close()
    result = ledger.recheck()
    assert result["chain_intact"] and result["matches_witnesses"] is False
    assert {node["verdict"] for node in result["nodes"]} == {"disagrees"}
    for name in world.names[:3]:
        world.fault(name, "offline")
    assert ledger.recheck()["matches_witnesses"] is False


def test_too_few_witnesses_is_not_agreement(world):
    for name in world.names[:3]:
        world.fault(name, "offline")
    result = world.vault.ledger.recheck()
    assert result["matches_witnesses"] is None and result["chain_intact"]


def test_a_long_history_reaches_a_witness_that_lost_its_copy(world, monkeypatch):
    monkeypatch.setattr("afterlife.vault.ledger.BATCH", 3)
    for number in range(8):
        world.person(f"Person {number}")
    world.vault.monitor.tick()
    (world.root / "node-4/ledger/entries.jsonl").write_bytes(b"")
    world.start_node("node-4")
    world.open("vault").monitor.tick()
    with world.vault.db.read() as session:
        state = session.get(NodeState, "node-4")
    assert state.complaint is None and state.witnessed == world.vault.ledger.size()


def test_a_bad_signature_is_not_covered_for_by_an_older_good_one(world, monkeypatch):
    ledger = world.vault.ledger
    ledger.publish()
    size = ledger.size()
    ledger._record("node-1", size, "ab" * 76)
    with world.vault.db.read() as session:
        assert "does not match" in session.get(NodeState, "node-1").complaint
    assert len(ledger.witnesses(ledger.witnessed_head())) == 5


@pytest.mark.parametrize("start", [None, "0001", "0002", "0003", "0004", "0005", "0006", "0007", "0008"])
def test_the_tables_are_what_the_migrations_build(tmp_path, start):
    """From nothing, and from every release before this one."""
    url = new_database() if POSTGRES else f"sqlite:///{(tmp_path / 'new.db').as_posix()}"
    database = Database(url)
    if start:
        with database.engine.begin() as connection:
            command.upgrade(database.migrations(connection), start)
    database.migrate()
    with database.engine.connect() as connection:
        assert compare_metadata(MigrationContext.configure(connection), Base.metadata) == []
    database.close()
    if POSTGRES:
        drop_database(url)


@pytest.mark.skipif(not POSTGRES, reason="SQLite is guarded by a lock file instead")
def test_a_new_owner_waits_for_what_the_old_one_is_still_writing(world):
    database, rival = world.vault.db, Database(world.vault.settings.url)
    with ThreadPoolExecutor(1) as pool:
        with database.write():
            database._claim.close()  # Goes back to the pool, so give up the lock by hand.
            with database.engine.connect() as connection:
                connection.execute(text("SELECT pg_terminate_backend(:pid)"), {"pid": database._holder})
            taking_over = pool.submit(rival.claim)
            time.sleep(0.5)
            assert not taking_over.done()
        taking_over.result(timeout=10)
    rival.close()
    database._claim = None
    database.renew_claim()


@pytest.mark.skipif(not POSTGRES, reason="SQLite is guarded by a lock file instead")
def test_a_dropped_database_connection_does_not_let_a_second_vault_in(world):
    database = world.vault.db
    rival = Database(world.vault.settings.url)
    with pytest.raises(AlreadyRunning):
        rival.claim()
    cut = text(
        "SELECT pg_terminate_backend(pid) FROM pg_locks WHERE locktype = 'advisory' AND database = "
        "(SELECT oid FROM pg_database WHERE datname = current_database())"
    )
    with database.engine.connect() as connection:
        assert connection.scalar(cut) is True
    # The rival is quicker. The first vault has not even noticed yet, and still cannot write.
    rival.claim()
    with pytest.raises(AlreadyRunning), database.write():
        pass
    with pytest.raises(AlreadyRunning):
        database.renew_claim()
    with pytest.raises(AlreadyRunning), database.write():
        pass
    rival.close()
    database.renew_claim()
    world.person("Grace")


# --- who may know -----------------------------------------------------------------------------------


def test_a_key_replaced_during_sign_in_opens_nothing(world, monkeypatch):
    _, key = world.vault.people.add("Ada", "archivist")
    user = world.vault.people.by_key(key)
    turn, real = threading.Event(), people_module.secrets.token_urlsafe

    def replaced_meanwhile(size):
        if not turn.is_set():
            turn.set()
            world.vault.people.replace_key(user.id, actor="vault")
        return real(size)

    monkeypatch.setattr(people_module.secrets, "token_urlsafe", replaced_meanwhile)
    assert world.vault.people.sign_in(key) is None


def test_a_file_that_is_already_here_is_placed_like_a_new_one(world):
    """Two of its homes are away. A new file would get three copies, so anything less gives it away."""
    ada, grace = world.person(), world.person("Grace")
    first, _ = world.add(ada, DATA)
    homes = [node for _, node, _, _ in world.fragments(first)]
    for name in homes[:2]:
        world.fault(name, "offline")
    world.vault.monitor.poll_nodes()
    second, _ = world.add(grace, DATA)
    nodes = world.events("version.added")[-1]["data"]["nodes"]
    assert len(nodes) == 3 and not set(nodes) & set(homes[:2])
    assert world.states(second) == {"intact"}
    for name in homes[:2]:
        world.fault(name, "online")
    world.vault.monitor.tick()
    assert holders(world, SHA) == set(nodes), "the copies left behind are cleaned up"


def test_the_ledger_names_only_nodes_that_took_this_upload(world):
    """Anything else would tell the second owner that somebody had the file before."""
    ada, ben = world.person("Ada"), world.person("Ben")
    hers, _ = world.add(ada, DATA)
    away = world.fragments(hers)[0][1]
    world.fault(away, "offline")
    world.vault.monitor.poll_nodes()
    world.add(ben, DATA)
    assert away not in world.events("version.added")[-1]["data"]["nodes"]


def test_an_abandoned_object_is_not_counted_as_lost(world):
    submission = world.submission(DATA)
    policy = world.vault.settings.option("").policy
    with world.vault.objects.store(submission.path, submission.sha256, submission.size, policy):
        with world.vault.db.write() as session:
            session.execute(update(Fragment).values(state="missing"))
            assert session.scalar(select(func.count()).select_from(Object)) == 1
        assert world.vault.objects.unreadable() == 0
