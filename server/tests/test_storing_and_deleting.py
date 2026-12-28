"""Storing and deleting the same content at the same moment, as several vaults would.

There is still one vault. A second one is played by a copy of its archive that shares the catalogue and the
nodes, but none of the locks, and that takes every upload of the first for one that died.
"""

from __future__ import annotations

import hashlib
import logging
import random
from concurrent.futures import ThreadPoolExecutor
from contextlib import suppress

import pytest
from sqlalchemy import func, select

from afterlife.vault.archive import Archive, Rejected
from afterlife.vault.db import Deletion, Object, Reservation, Version
from afterlife.vault.nodes import NodeRefused, Unreachable
from afterlife.vault.objects import NotEnoughNodes, Objects, Superseded

DATA = b"wanted again a moment later" * 40
SHA = hashlib.sha256(DATA).hexdigest()

# What is stored here is looked for by its digest, and people share what is the same.
pytestmark = pytest.mark.plain


def holders(world, sha256=SHA):
    return {name for name in world.names if world.blob(name, sha256).exists()}


def count(world, table, *where):
    with world.vault.db.read() as session:
        return session.scalar(select(func.count()).select_from(table).where(*where))


def another_vault(world, number=2):
    vault = world.vault
    scratch = world.root / f"scratch-{number}"
    grace = vault.settings.relocate_after_seconds
    objects = Objects(vault.db, vault.nodes, vault.ledger, scratch, grace, encrypt=False)
    return Archive(vault.settings, vault.db, vault.nodes, vault.ledger, objects)


def clean_up(archive):
    archive._objects.discard_abandoned()
    archive._objects.reopen_returned()
    archive._objects.process_deletions()


def interrupt(world, monkeypatch, moment, action, *, every_time=False):
    """Run something in the middle of an upload or repair.

    "sent" is when the nodes have the bytes and the catalogue does not know. "recorded" is when the catalogue
    knows where the copies are, and no version needs them yet.
    """
    where, name = (world.vault.nodes, "each") if moment == "sent" else (world.vault.objects, "_store")
    original, done = getattr(where, name), []

    def interrupted(first, *rest):
        result = original(first, *rest)
        if (every_time or not done) and (moment == "recorded" or first.__name__ == "send"):
            done.append(True)
            action()
        return result

    monkeypatch.setattr(where, name, interrupted)


def test_a_deletion_decided_before_an_upload_does_not_undo_it(world, monkeypatch):
    """The vault finds that nobody needs the file, and freezes. Somebody stores it, and it wakes up."""
    ada, ben = world.person("Ada"), world.person("Ben")
    hers, _ = world.add(ada, DATA)
    his = []
    for node in world.vault.nodes:

        def late(kind, sha256, tag, original=node.delete):
            if not his:
                his.append(None)
                his[0], _ = world.add(ben, DATA)
            return original(kind, sha256, tag)

        monkeypatch.setattr(node, "delete", late)
    # One at a time, so that the upload is complete before any deletion goes out.
    each = world.vault.nodes.each
    monkeypatch.setattr(world.vault.nodes, "each", lambda action, items: one_by_one(each, action, items))
    world.vault.archive.withdraw(ada, hers)
    assert {node for _, node, _, _ in world.fragments(his[0])} <= holders(world)
    assert world.read(ben, his[0]) == DATA
    world.vault.monitor.tick(check_everything=True)
    assert world.states(his[0]) == {"intact"} and len(holders(world)) == 3


def one_by_one(each, action, items):
    return [result for item in items for result in each(action, [item])]


@pytest.mark.parametrize("moment", ["sent", "recorded"])
def test_another_vault_withdraws_the_content_during_an_upload(world, monkeypatch, moment):
    ada, ben, other = world.person("Ada"), world.person("Ben"), another_vault(world)
    other._objects._active = world.vault.objects._active  # This one can tell who is alive.
    hers, _ = world.add(ada, DATA)

    def withdraw():
        other._withdraw(ada, hers)
        clean_up(other)

    interrupt(world, monkeypatch, moment, withdraw)
    his, _ = world.add(ben, DATA)
    assert world.read(ben, his) == DATA
    world.vault.monitor.tick(check_everything=True)
    assert world.states(his) == {"intact"} and len(holders(world)) == 3
    assert count(world, Deletion, Deletion.done_at.is_(None)) == 0


@pytest.mark.parametrize("moment", ["sent", "recorded"])
def test_an_upload_that_is_taken_for_dead_starts_again(world, monkeypatch, moment):
    ada, other = world.person(), another_vault(world)

    def bury():
        clean_up(other)
        assert not holders(world), "its copies are gone, so it must not be acknowledged"

    interrupt(world, monkeypatch, moment, bury)
    asset_id, number = world.add(ada, DATA)
    assert number == 1 and count(world, Version) == 1
    assert world.read(ada, asset_id) == DATA and count(world, Reservation) == 0


def test_an_upload_that_is_taken_for_dead_twice_is_refused_and_leaves_nothing(world, monkeypatch):
    ada, other = world.person(), another_vault(world)
    interrupt(world, monkeypatch, "recorded", lambda: clean_up(other), every_time=True)
    with pytest.raises(Superseded, match="try again"):
        world.add(ada, DATA)
    world.vault.monitor.tick()
    assert count(world, Version) == count(world, Object) == count(world, Reservation) == 0
    assert not holders(world)


def test_content_withdrawn_while_it_is_repaired_does_not_stay(world, monkeypatch):
    ada, other = world.person(), another_vault(world)
    other._objects._active = world.vault.objects._active
    asset_id, _ = world.add(ada, DATA)
    object_id = world.object_id(asset_id)
    _, node, sha256, _ = world.fragments(asset_id)[0]
    world.fault(node, "corrupt", sha256)
    world.vault.objects.verify(object_id)

    def withdraw():
        other._withdraw(ada, asset_id)
        clean_up(other)

    interrupt(world, monkeypatch, "sent", withdraw)
    world.vault.objects.repair(object_id)
    world.vault.monitor.tick()
    assert not holders(world) and count(world, Reservation) == count(world, Object) == 0


def test_a_copy_that_arrived_although_the_node_seemed_silent_is_removed(world, monkeypatch):
    """The file was known, one of its homes is away, and the node that stood in took it without saying so."""
    ada, ben = world.person("Ada"), world.person("Ben")
    hers, _ = world.add(ada, DATA)
    homes = {node for _, node, _, _ in world.fragments(hers)}
    world.fault(sorted(homes)[0], "offline")
    world.vault.monitor.poll_nodes()
    for name in set(world.names) - homes:
        client = world.vault.nodes[name]

        def put(kind, sha256, source, original=client.put):
            original(kind, sha256, source)
            if kind == "blobs":
                raise Unreachable("the answer was lost")

        monkeypatch.setattr(client, "put", put)
    world.add(ben, DATA)
    assert len(holders(world)) == 4
    world.fault(sorted(homes)[0], "online")
    world.vault.monitor.tick(check_everything=True)
    assert holders(world) == homes


def one_home_away(world, asset_id):
    """Switch off one home of an asset. Returns it and a way to bring it back."""
    home = world.fragments(asset_id)[0][1]
    world.fault(home, "offline")
    world.vault.monitor.poll_nodes()

    def back():
        world.fault(home, "online")
        world.vault.monitor.poll_nodes()

    return home, back


def recorded_in_error(world, asset_id):
    return [node for _, node, sha256, _ in world.fragments(asset_id) if not world.blob(node, sha256).exists()]


def test_a_copy_on_a_stand_in_is_safe_before_it_is_recorded(world, monkeypatch):
    """Its home returns meanwhile, so the file is whole without it, and an old request wants it gone."""
    ada, ben = world.person("Ada"), world.person("Ben")
    hers, _ = world.add(ada, DATA)
    home, back = one_home_away(world, hers)
    with world.vault.db.write() as session:
        for name in set(world.names) - holders(world):
            session.add(Deletion(node=name, kind="blobs", sha256=SHA))

    def clean():
        back()
        world.vault.objects.process_deletions()

    interrupt(world, monkeypatch, "sent", clean)
    world.add(ben, DATA)
    assert home not in {node for _, node, _, _ in world.fragments(hers)}
    assert not recorded_in_error(world, hers)


def test_an_upload_that_was_given_up_does_not_record_its_copies(world, monkeypatch):
    ada, other = world.person(), another_vault(world)
    asset_id, _ = world.add(ada, DATA)
    _, back = one_home_away(world, asset_id)
    before = world.fragments(asset_id)

    def bury():
        back()
        clean_up(other)

    interrupt(world, monkeypatch, "sent", bury)
    upload, objects = world.submission(DATA), world.vault.objects
    policy = world.vault.settings.option("").policy
    with pytest.raises(Superseded), objects.locked(SHA), objects.store(upload.path, SHA, len(DATA), policy):
        pass
    assert world.fragments(asset_id) == before and not recorded_in_error(world, asset_id)


def test_a_repair_that_was_given_up_does_not_record_its_copies(world, monkeypatch):
    world.open("vault", relocate_after_seconds=0)
    ada, other = world.person(), another_vault(world)
    asset_id, _ = world.add(ada, DATA)
    _, back = one_home_away(world, asset_id)
    before = world.fragments(asset_id)

    def bury():
        back()
        clean_up(other)

    interrupt(world, monkeypatch, "sent", bury)
    with pytest.raises(Superseded):
        world.vault.objects.repair(world.object_id(asset_id))
    assert world.fragments(asset_id) == before and not recorded_in_error(world, asset_id)


def test_a_file_that_arrives_after_it_was_deleted_is_deleted_again(world):
    """Nothing but the memory of the deletion says that it is unwanted. No manifest came back with it."""
    ada = world.person()
    asset_id, _ = world.add(ada, DATA)
    world.vault.archive.withdraw(ada, asset_id)
    assert not holders(world)
    world.vault.nodes["node-2"].put("blobs", SHA, DATA)
    world.vault.monitor.tick(check_everything=True)
    assert not holders(world)


def test_a_deletion_that_a_node_refused_is_still_owed(world, monkeypatch):
    """Someone stored the file again after it was looked at, but nobody needs it."""
    ada = world.person()
    asset_id, _ = world.add(ada, DATA)
    node = world.vault.nodes[world.fragments(asset_id)[0][1]]

    def late(kind, sha256, tag, original=node.delete):
        if kind == "blobs":
            node.put(kind, sha256, DATA)
        original(kind, sha256, tag)

    with monkeypatch.context() as patch:
        patch.setattr(node, "delete", late)
        world.vault.archive.withdraw(ada, asset_id)
    assert holders(world) == {node.name}
    assert world.vault.objects.process_deletions() == 0 and not holders(world)


def test_several_requests_to_delete_the_same_copy_are_sent_once(world, monkeypatch):
    ada = world.person()
    asset_id, _ = world.add(ada, DATA)
    with world.vault.db.write() as session:
        for name in holders(world):
            session.add_all(Deletion(node=name, kind="blobs", sha256=SHA) for _ in range(3))
    sent = []
    for node in world.vault.nodes:

        def deleting(kind, sha256, tag, name=node.name, original=node.delete):
            sent.append((name, kind, sha256))
            original(kind, sha256, tag)

        monkeypatch.setattr(node, "delete", deleting)
    world.vault.archive.withdraw(ada, asset_id)
    assert len(sent) == len(set(sent)) and {("blobs", SHA)} < {one[1:] for one in sent}
    assert not holders(world) and world.vault.objects.process_deletions() == 0


def test_a_file_that_was_deleted_once_can_be_kept_again(world):
    ada, ben = world.person("Ada"), world.person("Ben")
    hers, _ = world.add(ada, DATA)
    world.vault.archive.withdraw(ada, hers)
    his, _ = world.add(ben, DATA)
    for _ in range(2):
        world.vault.monitor.tick(check_everything=True)
    assert world.states(his) == {"intact"} and world.read(ben, his) == DATA
    assert count(world, Deletion, Deletion.done_at.is_(None)) == 0


def test_an_upload_that_failed_is_cleaned_up_at_the_next_round(world):
    ada = world.person()
    for name in world.names[:4]:
        world.fault(name, "offline")
    world.vault.monitor.poll_nodes()
    with pytest.raises(NotEnoughNodes):
        world.add(ada, DATA)
    assert holders(world) and count(world, Reservation) == 0
    world.vault.monitor.tick()
    assert not holders(world) and count(world, Object) == 0


def test_a_rejected_version_leaves_nothing_reserved(world):
    ada = world.person()
    asset_id, _ = world.add(ada, DATA)
    with pytest.raises(Rejected, match="identical"):
        world.add(ada, DATA, asset_id=asset_id)
    assert count(world, Reservation) == 0
    world.vault.monitor.tick(check_everything=True)
    assert world.read(ada, asset_id) == DATA


def test_nothing_is_deleted_on_a_node_that_cannot_do_it_safely(world, monkeypatch, caplog):
    """A node of the first release has no tags, and would delete whatever it is told to."""
    ada = world.person()
    asset_id, _ = world.add(ada, DATA)
    _, old, _, _ = world.fragments(asset_id)[0]

    def tag(*_):
        raise NodeRefused(404, "Not Found", {})

    with monkeypatch.context() as patch, caplog.at_level(logging.WARNING):
        patch.setattr(world.vault.nodes[old], "tag", tag)
        world.vault.archive.withdraw(ada, asset_id)
    assert holders(world) == {old} and f"{old} cannot delete safely" in caplog.text
    world.vault.monitor.tick()
    assert not holders(world)


@pytest.mark.parametrize("seed", range(2))
def test_two_vaults_that_know_nothing_of_each_other_lose_no_acknowledged_file(world, seed):
    """Each takes the other's uploads for dead, deletes, repairs and stores the same three files."""
    chance = random.Random(seed)
    contents = [chance.randbytes(700) for _ in range(3)]
    ada = world.person()
    vaults = [world.vault.archive, another_vault(world)]
    actions = ("add", "add", "withdraw", "clean", "repair")
    plans = [[(chance.choice(actions), chance.randrange(3)) for _ in range(12)] for _ in range(4)]

    def work(number):
        archive, kept = vaults[number % 2], []
        for action, which in plans[number]:
            if action == "add":
                with suppress(Superseded):
                    kept.append((archive.ingest(ada, uploads[which]).id, which))
            elif action == "withdraw" and kept:
                archive.withdraw(ada, kept.pop(which % len(kept))[0])
            elif action == "clean":
                clean_up(archive)
            elif action == "repair" and kept:
                with suppress(Superseded):
                    archive._objects.repair(world.object_id(kept[which % len(kept)][0]))
        return kept

    # Written once. The threads share the files, and one could read a file that another is writing again.
    uploads = [world.submission(content) for content in contents]
    with ThreadPoolExecutor(4) as pool:
        acknowledged = [item for kept in pool.map(work, range(4)) for item in kept]
    for asset_id, which in acknowledged:
        assert world.read(ada, asset_id) == contents[which]
    for _ in range(2):
        world.vault.monitor.tick(check_everything=True)
    for asset_id, which in acknowledged:
        assert world.read(ada, asset_id) == contents[which] and world.states(asset_id) == {"intact"}
    wanted = {which for _, which in acknowledged}
    for which, content in enumerate(contents):
        assert len(holders(world, hashlib.sha256(content).hexdigest())) == (3 if which in wanted else 0)
    assert count(world, Reservation) == count(world, Deletion, Deletion.done_at.is_(None)) == 0
    assert world.vault.ledger.recheck()["chain_intact"]


def test_an_upload_that_a_deletion_overtook_on_the_nodes_is_sent_again(world):
    """The deletion was decided before the upload began. It was right, but the file is wanted now."""
    ada = world.person()
    for app in world.apps.values():

        def take(path, number, turns=app.state.turns, original=app.state.turns.take, overtaken=[]):  # noqa: B006
            if not overtaken:
                overtaken.append(path)
                deletion = turns.arrive()
                original(path, deletion)
                turns.leave(deletion)
            original(path, number)

        app.state.turns.take = take
    asset_id, _ = world.add(ada, DATA)
    assert world.states(asset_id) == {"intact"} and world.read(ada, asset_id) == DATA
