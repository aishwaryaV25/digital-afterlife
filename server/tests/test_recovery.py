"""Losing the vault completely, and what one key on paper and the nodes bring back."""

from __future__ import annotations

import base64
import hashlib
import json
import shutil
import threading
import time

import pytest
from pyrage import x25519
from sqlalchemy import event, select

from afterlife.cli import REPOSITORY
from afterlife.core import age
from afterlife.only_one import AlreadyRunning
from afterlife.vault import kit as kit_module
from afterlife.vault import recover as recover_module
from afterlife.vault import resurrect as resurrect_module
from afterlife.vault.archive import Rejected
from afterlife.vault.db import Asset, Grant, NodeState, User, now
from afterlife.vault.kit import CannotRecover, KitTooLarge, key_from, open_kit
from afterlife.vault.ledger import count_unrecovered
from afterlife.vault.nodes import NodeRefused, Unreachable
from afterlife.vault.recover import find, recover, signer_from
from afterlife.vault.resurrect import CannotResurrect, hand_back, resurrect
from test_sharing import until

NAME = "vault.afterlife.local"


def kits_on(world, node):
    return {path.name for path in (world.root / node / "kits").rglob("*") if path.is_file()}


def recovery_key(world, actor="vault"):
    """One that somebody wrote down."""
    secret = world.vault.kits.new_key(actor)
    assert world.vault.kits.confirm_key(key_from(secret).recipient, actor)
    return secret


def lose_everything(world, secret, folder="fresh", **options):
    """A new computer: an empty folder, an empty database, and the key from the paper."""
    kit = find(world.vault.nodes, secret)
    world.open(folder, signer=signer_from(kit, world.root / folder / "vault-key.pem", NAME))
    return recover(world.vault, kit, secret, **options)


def only_node_5_has_the_manifests(world):
    world.vault.ledger.publish()
    for name in world.names[:4]:
        for path in (world.root / name / "manifests").rglob("*"):
            if path.is_file():
                path.unlink()


def files_in(folder):
    return {path.relative_to(folder).as_posix() for path in folder.rglob("*") if path.is_file()}


def owners(world):
    with world.vault.db.read() as session:
        return dict(session.execute(select(Asset.id, User.name).join(User, Asset.owner_id == User.id)).all())


def readers(world, asset_id):
    with world.vault.db.read() as session:
        return set(
            session.scalars(
                select(User.name).join(Grant, Grant.user_id == User.id).where(Grant.asset_id == asset_id)
            )
        )


def test_one_key_and_the_nodes_bring_back_everything(world):
    people, archive = world.vault.people, world.vault.archive
    root, root_key = people.add("Root", "admin")
    ada, ada_key = people.add("Ada", "archivist")
    eve, eve_key = people.add("Eve", "reader")
    secret = world.vault.kits.new_key(root.id)
    shared, _ = world.add(ada, b"for Eve", title="Letters")
    private, _ = world.add(root, b"not for Eve")
    taken_back, _ = world.add(ada, b"Eve no longer")
    archive.share(ada, shared, eve.id, allowed=True)
    archive.share(ada, taken_back, eve.id, allowed=True)
    archive.share(ada, taken_back, eve.id, allowed=False)
    world.vault.ledger.publish()
    verifier = str(world.vault.ledger.signer.verifier)

    report, key = lose_everything(world, secret)
    assert key is None and report.people == 3 and report.assets == 3 and not report.need_a_new_key
    assert str(world.vault.ledger.signer.verifier) == verifier
    assert owners(world) == {shared: "Ada", private: "Root", taken_back: "Ada"}
    assert readers(world, shared) == {"Eve"} and not readers(world, taken_back)
    for person_key, name in ((root_key, "Root"), (ada_key, "Ada"), (eve_key, "Eve")):
        assert world.vault.people.by_key(person_key).name == name
    assert world.read(world.vault.people.by_key(eve_key), shared) == b"for Eve"
    (stand_in,) = [person for person in world.vault.people.everyone() if person.name.startswith("Recovery")]
    assert not stand_in.active, "nobody is left with a door that only the recovery needed"
    assert world.vault.ledger.recheck()["matches_witnesses"]

    # And once more, with the same paper.
    world.vault.kits.keep()
    late, _ = world.add(world.vault.people.by_key(ada_key), b"after the first time")
    world.vault.ledger.publish()
    report, key = lose_everything(world, secret, "again")
    assert key is None and owners(world)[late] == "Ada" and owners(world)[shared] == "Ada"
    assert readers(world, shared) == {"Eve"} and report.joined_later == 0

    # A recovered vault has never seen the kits of the lost ones. It can make an old paper useless anyway.
    recovery_key(world)
    with pytest.raises(CannotRecover, match="none that this key opens"):
        find(world.vault.nodes, secret)


def test_what_happened_after_the_kit_was_made_still_counts(world):
    people, archive = world.vault.people, world.vault.archive
    root, root_key = people.add("Root", "admin")
    ada, _ = people.add("Ada", "archivist")
    mal, mal_key = people.add("Mal", "archivist")
    old, old_key = people.add("Old", "reader")
    people.set_active(old.id, False, root.id)
    secret = world.vault.kits.new_key()
    # The vault dies before it can make another kit.
    stolen = people.replace_key(ada.id, root.id)
    people.set_active(mal.id, False, root.id)
    people.set_active(old.id, True, root.id)
    new, _ = people.add("New", "archivist")
    asset, _ = world.add(ada, b"late")
    archive.share(ada, asset, old.id, allowed=True)
    orphan, _ = world.add(new, b"from someone the kit does not know")
    world.vault.ledger.publish()

    report, key = lose_everything(world, secret)
    assert key is None and report.need_a_new_key == ["Ada"] and report.joined_later == 1
    found = world.vault.people
    assert found.by_key(root_key) and found.by_key(old_key), "restored after the kit was made"
    assert found.by_key(mal_key) is None, "suspended after the kit was made"
    assert found.by_key(stolen) is None, "the kit has never seen this key"
    assert owners(world)[asset] == "Ada" and readers(world, asset) == {"Old"}
    assert owners(world)[orphan].startswith("Recovery")


def test_a_key_that_was_replaced_stays_replaced(world):
    _, lost_key = world.vault.people.add("Root", "admin")
    root = world.vault.people.by_name("Root")
    secret = world.vault.kits.new_key()
    world.vault.people.replace_key(root.id, root.id)
    world.vault.ledger.publish()
    report, key = lose_everything(world, secret)
    assert world.vault.people.by_key(lost_key) is None and report.need_a_new_key == ["Root"]
    # No admin can get in, so whoever ran the recovery can.
    assert world.vault.people.by_key(key).role == "admin"


def test_every_change_to_the_people_makes_a_new_kit_at_once(world):
    kits, people = world.vault.kits, world.vault.people
    root = world.person("Root", "admin")
    kits.new_key()

    def after(change):
        """The kit there is once the background thread has finished with this change."""
        seen, deadline = kits.status()["confirmed_at"], time.monotonic() + 10
        change()
        while kits.status()["confirmed_at"] in (seen, None):
            assert time.monotonic() < deadline, "nothing happened"
            time.sleep(0.02)
        return kits.newest()

    made = [
        after(world.vault.start),
        after(lambda: people.add("Ada", "archivist")),
        after(lambda: people.replace_key(root.id, root.id)),
        after(lambda: people.set_active(people.by_name("Ada").id, False, root.id)),
    ]
    assert len(set(made)) == 4


def test_every_node_gets_the_kit_and_a_rotten_copy_is_replaced(world):
    kits = world.vault.kits
    kits.new_key()
    (digest,) = kits_on(world, "node-1")
    assert all(kits_on(world, name) == {digest} for name in world.names)
    assert kits.status()["nodes"] == world.names and kits.status()["enough"]
    made_at = kits.status()["made_at"]
    (world.root / "node-2/kits" / digest[:2] / digest).write_bytes(b"rotten")
    world.fault("node-5", "offline")
    assert kits.keep()["nodes"] == world.names[:4]
    copy = (world.root / "node-2/kits" / digest[:2] / digest).read_bytes()
    assert hashlib.sha256(copy).hexdigest() == digest
    assert kits.status()["made_at"] == made_at, "nothing changed, so there is no new one"


def test_a_node_that_only_says_it_has_the_kit_does_not_count(world, monkeypatch):
    old = recovery_key(world)
    for name in world.names[:3]:
        monkeypatch.setattr(world.vault.nodes[name], "put", lambda *_args: True)
    recovery_key(world)
    assert world.vault.kits.status()["nodes"] == world.names[3:] and not world.vault.kits.status()["enough"]
    assert find(world.vault.nodes, old), "the old kits stay until enough nodes were seen to have the new one"


def test_a_node_that_is_not_trusted_does_not_count(world, monkeypatch):
    recovery_key(world)
    (world.root / "node-1/key.pem").unlink()
    world.start_node("node-1")
    world.open("vault")
    world.vault.monitor.tick()
    assert world.vault.kits.keep()["nodes"] == world.names[1:]
    # Nor one that is who it says, but signed something that the vault never wrote.
    monkeypatch.setattr(world.vault.ledger, "publish", lambda: False)
    with world.vault.db.write() as session:
        session.get(NodeState, "node-2").complaint = "its history is another one"
    assert world.vault.kits.keep()["nodes"] == world.names[2:]


def test_what_is_known_of_one_kit_is_not_said_of_the_next(world):
    recovery_key(world)
    assert world.vault.kits.status()["confirmed_at"]
    for name in world.names[:3]:
        world.fault(name, "offline")
    world.person("Late")
    status = world.vault.kits.keep()
    assert status["nodes"] == world.names[3:] and not status["enough"] and status["confirmed_at"] is None


def test_too_few_nodes_are_not_called_enough(world):
    for name in world.names[:3]:
        world.fault(name, "offline")
    world.vault.kits.new_key()
    status = world.vault.kits.status()
    assert not status["enough"] and status["confirmed_at"] is None


def test_the_old_key_works_until_someone_has_the_new_one(world):
    """The answer with the new key may never arrive."""
    kits = world.vault.kits
    first = kits.new_key()
    assert kits.status()["recipient"] is None and kits.status()["waiting"] == key_from(first).recipient
    assert kits.confirm_key(key_from(first).recipient)
    lost = kits.new_key()
    assert kits.status()["recipient"] == key_from(first).recipient
    world.person("Late")
    kits.keep()
    for secret in (first, lost):
        assert [person["name"] for person in find(world.vault.nodes, secret)["people"]] == ["Late"]

    # Two people press the button. Only the one who gets the newer key can confirm theirs.
    second = kits.new_key()
    assert not kits.confirm_key(key_from(lost).recipient)
    assert find(world.vault.nodes, first)
    assert kits.confirm_key(key_from(second).recipient)
    assert kits.confirm_key(key_from(second).recipient), "saying it twice does no harm"
    assert kits.status()["waiting"] is None
    for useless in (first, lost):
        with pytest.raises(CannotRecover, match="none that this key opens"):
            find(world.vault.nodes, useless)
    assert find(world.vault.nodes, second)


def test_a_new_key_is_returned_even_if_its_kits_cannot_be_handed_out(world, monkeypatch):
    old = recovery_key(world)

    def broken(_key):
        raise OSError("disk full")

    monkeypatch.setattr(world.vault.kits, "_hand_out", broken)
    assert world.vault.kits.new_key().startswith("AGE-SECRET-KEY-PQ-1")
    assert world.vault.kits.status()["recipient"] == key_from(old).recipient


def test_a_kit_that_a_recovery_would_refuse_is_never_relied_on(world, monkeypatch):
    old = recovery_key(world)
    monkeypatch.setattr(kit_module, "LIMIT", 500)
    with pytest.raises(KitTooLarge):
        world.vault.kits.new_key()
    monkeypatch.undo()
    assert world.vault.kits.status()["waiting"] is None and find(world.vault.nodes, old)


def test_closing_the_vault_waits_for_the_kits(world, monkeypatch):
    recovery_key(world)
    inside, go_on = threading.Event(), threading.Event()
    real = world.vault.kits._hand_out

    def slow(key):
        inside.set()
        go_on.wait(10)
        real(key)

    monkeypatch.setattr(world.vault.kits, "_hand_out", slow)
    working = threading.Thread(target=world.vault.kits.keep)
    working.start()
    inside.wait(10)
    closing = threading.Thread(target=world.vault.kits.stop)
    closing.start()
    closing.join(0.3)
    assert closing.is_alive(), "the nodes and the catalogue are still in use"
    go_on.set()
    closing.join(10)
    working.join(10)
    assert not closing.is_alive()


def test_closing_is_noticed_at_any_moment(world):
    kits = world.vault.kits

    class JustNow(threading.Event):
        def clear(self):
            kits._stopping = True
            self.set()
            super().clear()

    kits._wake = JustNow()
    kits.start()
    kits._thread.join(10)
    assert not kits._thread.is_alive()
    with pytest.raises(RuntimeError, match="closing"):
        kits.new_key()


def test_a_node_that_was_away_gets_the_kit_as_soon_as_it_is_back(world, monkeypatch):
    """Not an hour later, only because enough of the others have it."""
    monkeypatch.setattr(kit_module, "LOOK_SECONDS", 0.05)
    recovery_key(world)
    world.fault("node-5", "offline")
    world.vault.monitor.tick()
    world.person("Late")
    kits = world.vault.kits
    kits.start()
    until(lambda: kits.status()["nodes"] == world.names[:4])
    assert kits.status()["enough"]
    world.fault("node-5", "online")
    world.vault.monitor.tick()
    until(lambda: kits.status()["nodes"] == world.names)


def test_a_node_that_refuses_the_kit_is_asked_again_but_not_all_the_time(world, monkeypatch):
    monkeypatch.setattr(kit_module, "LOOK_SECONDS", 0.02)
    recovery_key(world)
    world.vault.monitor.tick()
    kits, node, asked = world.vault.kits, world.vault.nodes["node-5"], []
    real = node.put

    def full(*args):
        asked.append(args)
        raise NodeRefused(507, "the disk is full", {})

    monkeypatch.setattr(node, "put", full)
    world.person("Late")
    kits.start()
    until(lambda: asked and kits.status()["nodes"] == world.names[:4])
    looked = []
    monkeypatch.setattr(kits, "_without", lambda see=kits._without: looked.append(1) or see())
    until(lambda: len(looked) > 5)
    assert len(asked) == 1, "it was looked at several times, and not bothered again"
    monkeypatch.setattr(node, "put", real)
    monkeypatch.setattr(kit_module, "AGAIN_SECONDS", 0.1)
    until(lambda: kits.status()["nodes"] == world.names)


def test_kits_are_still_handed_out_after_the_catalogue_was_away(world, monkeypatch):
    monkeypatch.setattr(kit_module, "LOOK_SECONDS", 0.02)
    secret = recovery_key(world)
    kits, failed = world.vault.kits, []

    def away():
        failed.append(1)
        raise OSError("the catalogue does not answer")

    kits.start()
    until(lambda: kits.status()["nodes"] == world.names)
    with monkeypatch.context() as broken:
        broken.setattr(kits, "newest", away)
        until(lambda: len(failed) > 2)
    world.person("Late")
    until(lambda: [person["name"] for person in find(world.vault.nodes, secret)["people"]] == ["Late"])


def test_kits_for_an_old_key_are_deleted_even_from_nodes_that_were_away(world):
    old = recovery_key(world)
    (first,) = kits_on(world, "node-1")
    world.fault("node-5", "offline")
    new = recovery_key(world)
    assert first not in kits_on(world, "node-1") and first in kits_on(world, "node-5")
    world.fault("node-5", "online")
    world.vault.kits.keep()
    assert not any(first in kits_on(world, name) for name in world.names)
    with pytest.raises(CannotRecover, match="none that this key opens"):
        find(world.vault.nodes, old)
    assert find(world.vault.nodes, new)["vault"] == NAME


def test_old_kits_are_not_deleted_before_the_new_one_is_safe(world):
    old = recovery_key(world)
    (first,) = kits_on(world, "node-4")
    for name in world.names[:3]:
        world.fault(name, "offline")
    recovery_key(world)
    assert first in kits_on(world, "node-4") and first in kits_on(world, "node-5"), "two have the new one"
    assert find(world.vault.nodes, old)["vault"] == NAME
    world.fault("node-3", "online")
    world.vault.kits.keep()
    assert first not in kits_on(world, "node-4") and first not in kits_on(world, "node-5")


def test_a_vault_that_was_taken_over_deletes_no_kits(world):
    """It may have been frozen for an hour, and what it does not recognise is the kit of its successor."""
    recovery_key(world)
    world.vault.nodes["node-1"].put(kit_module.KIND, hashlib.sha256(b"newer").hexdigest(), b"newer")
    before = kits_on(world, "node-1")
    world.vault.db._disowned = True
    with pytest.raises(AlreadyRunning):
        world.vault.kits._tidy(set())
    world.vault.db._disowned = False
    assert kits_on(world, "node-1") == before and len(before) == 2


@pytest.mark.parametrize("made", ["kit.vectors.json", "kit.x25519.vectors.json"])
def test_the_console_is_tested_with_kits_like_these(world, made):
    """Its own check has samples of its own, which have to keep up. The older ones show that old kits open."""
    samples = json.loads((REPOSITORY / "web/src/lib" / made).read_text(encoding="utf-8"))
    sample = open_kit(base64.b64decode(samples["kit"]), samples["secret"])
    assert sample.keys() == find(world.vault.nodes, recovery_key(world)).keys()


def test_the_kits_of_another_vault_are_left_alone(world):
    """Someone began a new vault on the nodes of a lost one. Its kits may be all that is left of it."""
    world.person("Ada", "admin")
    secret = recovery_key(world)
    theirs = kits_on(world, "node-1")
    world.open("another")
    world.vault.monitor.tick()
    recovery_key(world)
    status = world.vault.kits.status()
    assert not status["nodes"] and not status["enough"], "these nodes do not vouch for this vault"
    world.vault.kits._tidy({status["recipient"]})  # Even if it came to that.
    assert theirs <= kits_on(world, "node-1")
    _, key = lose_everything(world, secret)
    assert key is None and world.vault.people.by_name("Ada")


def test_someone_who_was_approved_comes_back_with_their_own_key(world):
    """The key they were given when they asked, which is not the one that their account was made with."""
    ada = world.person("Ada", "admin")
    secret = recovery_key(world)
    kits, requests = world.vault.kits, world.vault.requests
    key, _ = requests.ask("Priya")
    (request,) = requests.waiting()
    kits._wake.clear()
    priya = requests.approve(request.id, "archivist", ada.id)
    assert kits._wake.is_set(), "the kits are out of date"
    kits.keep()
    lose_everything(world, secret)
    assert world.vault.people.by_key(key).id == priya.id


def test_a_kit_without_its_history_is_not_relied_on(world):
    """A recovery would refuse it, and would not look at the older one that still works."""
    secret = recovery_key(world)
    ledger = world.vault.ledger
    behind = ledger._offer

    def too_busy(*_args):
        raise Unreachable("busy")

    ledger._offer = too_busy
    world.person("Late")
    assert not world.vault.kits.keep()["nodes"]
    assert not find(world.vault.nodes, secret)["people"]
    ledger._offer = behind
    assert world.vault.kits.keep()["nodes"] == world.names


def test_a_damaged_kit_is_not_handed_out_again(world):
    """Not on the strength of its name, while the nodes still have a good one."""
    recovery_key(world)
    kits, secret = world.vault.kits, world.vault.kits.new_key()
    recipient = key_from(secret).recipient
    damaged = kits.newest(recipient)
    damaged.write_bytes(damaged.read_bytes()[:-1] + b"?")
    assert kits.confirm_key(recipient)
    assert find(world.vault.nodes, secret) and open_kit(kits.newest().read_bytes(), secret)


def test_a_node_that_fell_out_still_loses_the_kits_of_an_old_key(world, monkeypatch):
    """It answers, but takes no more of the history, so it cannot get the new kit either."""
    recovery_key(world)

    def no_more(_batch):
        raise NodeRefused(400, "no more", {})

    monkeypatch.setattr(world.vault.nodes["node-5"], "extend_ledger", no_more)
    new = recovery_key(world)
    assert world.vault.kits.status()["nodes"] == world.names[:4]
    assert not kits_on(world, "node-5") and find(world.vault.nodes, new)


def test_whoever_answers_under_a_name_has_to_be_the_same_node(world, monkeypatch):
    """Between two rounds of the monitor, another disk took the place of this one."""
    recovery_key(world)
    theirs, node = kits_on(world, "node-1"), world.vault.nodes["node-1"]
    another = node.health().model_copy(update={"verifier": world.vault.nodes["node-2"].health().verifier})
    monkeypatch.setattr(node, "health", lambda: another)
    recovery_key(world)
    assert kits_on(world, "node-1") == theirs
    assert world.vault.kits.status()["nodes"] == world.names[1:]


def test_a_damaged_recovery_file_does_not_stop_the_vault(world):
    recovery_key(world)
    (world.root / "vault/recovery.json").write_bytes(b'{"key": {"recip')
    world.open("vault")
    assert world.vault.kits.status()["recipient"] is None and world.vault.kits.keep()
    recovery_key(world)
    assert world.vault.kits.status()["recipient"]


def test_a_crash_while_confirming_loses_nothing(world):
    recovery_key(world)
    kits = world.vault.kits
    secret = kits.new_key()
    recipient = key_from(secret).recipient
    file = world.root / "vault/recovery.json"
    before = file.read_bytes()
    kits.confirm_key(recipient)
    file.write_bytes(before)  # As if the power had gone after the history and before the file.
    world.open("vault")
    assert world.vault.kits.status()["recipient"] == recipient
    assert world.vault.kits.status()["waiting"] is None


def test_a_confirmation_is_on_the_nodes_before_the_old_kits_go(world, monkeypatch):
    old = recovery_key(world)
    secret = world.vault.kits.new_key()
    with monkeypatch.context() as patch:
        patch.setattr(world.vault.ledger, "publish", lambda: False)
        world.vault.kits.confirm_key(key_from(secret).recipient)
        assert find(world.vault.nodes, old)
    world.vault.kits.keep()
    report, _ = lose_everything(world, secret)
    assert not report.recovery_key_was_replaced
    assert world.vault.kits.status()["recipient"] == key_from(secret).recipient
    with pytest.raises(CannotRecover, match="none that this key opens"):
        find(world.vault.nodes, old)


def test_only_so_many_kits_are_kept(world):
    recovery_key(world)
    for number in range(kit_module.KEEP + 3):
        world.person(f"Person {number}")
        world.vault.kits.keep()
    assert len(kits_on(world, "node-3")) == kit_module.KEEP
    assert len(list((world.root / "vault/kits").iterdir())) == kit_module.KEEP


def test_a_node_cannot_plant_a_kit(world):
    """It knows the recipient, which is in the history, so it can seal something that opens."""
    world.person("Root", "admin")
    secret = world.vault.kits.new_key()
    recipient = world.vault.kits.status()["waiting"]
    real = open_kit(world.vault.kits.newest().read_bytes(), secret)
    forged = json.dumps(real | {"entries": 10**6, "people": []}).encode() + b"\n"
    for code in (b"0" * 64, b""):
        planted = age.encrypt(forged + code + b"\n", recipient)
        world.vault.nodes["node-1"].put("kits", hashlib.sha256(planted).hexdigest(), planted)
        assert open_kit(planted, secret) is None
    assert find(world.vault.nodes, secret) == real


def test_nodes_and_thieves_cannot_read_a_kit(world):
    world.person("Ada Lovelace", "admin")
    world.vault.kits.new_key()
    sealed = world.vault.kits.newest().read_bytes()
    assert b"Ada" not in sealed and b"PRIVATE KEY" not in sealed
    for other in (age.Identity, x25519.Identity):
        assert open_kit(sealed, str(other.generate())) is None


def old_key(world, monkeypatch):
    """What a vault made before quantum computers were thought of. Confirmed, and with kits on the nodes."""
    monkeypatch.setattr(kit_module.age.Identity, "generate", x25519.Identity.generate)
    secret = recovery_key(world)
    monkeypatch.undo()
    assert secret.startswith("AGE-SECRET-KEY-1") and not world.vault.kits.status()["withstands_quantum"]
    return secret


def test_a_vault_comes_back_with_an_older_kind_of_key(world, monkeypatch):
    ada = world.person("Ada", "admin")
    secret = old_key(world, monkeypatch)
    asset_id, _ = world.add(ada, b"kept")
    world.vault.ledger.publish()
    lose_everything(world, secret)
    assert world.read(world.vault.people.by_name("Ada"), asset_id) == b"kept"
    assert world.vault.kits.status()["recipient"] == key_from(secret).recipient


def test_replacing_an_older_key_leaves_nothing_that_a_quantum_computer_could_open(world, monkeypatch):
    world.person("Ada", "admin")
    old = old_key(world, monkeypatch)
    new = recovery_key(world)
    status = world.vault.kits.status()
    assert new.startswith("AGE-SECRET-KEY-PQ-1") and status["withstands_quantum"] and status["enough"]
    kits = [path.read_bytes() for path in (world.root / "vault/kits").iterdir()]
    for name in world.names:
        kits += [kit_module.fetch(world.vault.nodes[name], digest) for digest in kits_on(world, name)]
    assert kits and all(b"-> mlkem768x25519 " in kit and b"-> X25519 " not in kit for kit in kits)
    assert all(open_kit(kit, new) and open_kit(kit, old) is None for kit in kits)


def test_the_newest_kit_wins_wherever_it_is(world):
    secret = world.vault.kits.new_key()
    for name in world.names[1:]:
        world.fault(name, "offline")
    world.person("Late")
    world.vault.kits.keep()
    for name in world.names[1:]:
        world.fault(name, "online")
    assert [person["name"] for person in find(world.vault.nodes, secret)["people"]] == ["Late"]


def test_one_slow_node_does_not_hold_up_the_others(world, monkeypatch):
    secret = recovery_key(world)
    for number in range(20):
        junk = f"junk {number}".encode()
        world.vault.nodes["node-1"].put("kits", hashlib.sha256(junk).hexdigest(), junk)
    real = world.vault.nodes["node-1"].fetch

    def slow(*args):
        time.sleep(0.2)
        return real(*args)

    monkeypatch.setattr(world.vault.nodes["node-1"], "fetch", slow)
    monkeypatch.setattr(recover_module, "PATIENCE", 0.5)
    started = time.monotonic()
    assert find(world.vault.nodes, secret)
    assert time.monotonic() - started < 3


def test_a_key_typed_from_paper_is_understood(world):
    secret = world.vault.kits.new_key()
    typed = " ".join(secret.lower()[i : i + 6] for i in range(0, len(secret), 6)) + "\n"
    assert find(world.vault.nodes, typed)["vault"] == NAME
    for wrong in ("", "AGE-SECRET-KEY-1", secret[:-1] + ("Q" if secret[-1] != "Q" else "P"), "dap_key"):
        with pytest.raises(CannotRecover, match="not a recovery key"):
            find(world.vault.nodes, wrong)


def test_a_recovery_says_what_stands_in_its_way(world):
    secret = recovery_key(world)
    kit = find(world.vault.nodes, secret)
    with pytest.raises(CannotRecover, match="Set AFTERLIFE_NAME"):
        signer_from(kit, world.root / "fresh/vault-key.pem", "another.name")
    with pytest.raises(CannotResurrect, match="already has a history"):
        recover(world.vault, kit, secret)
    (world.root / "other").mkdir()
    (world.root / "other/vault-key.pem").write_text("someone else's")
    with pytest.raises(CannotRecover, match="key of another vault"):
        signer_from(kit, world.root / "other/vault-key.pem", NAME)
    for name in world.names:
        world.fault(name, "offline")
    with pytest.raises(CannotRecover, match="No node answers"):
        find(world.vault.nodes, secret)


def test_no_kits_at_all_is_not_blamed_on_the_key(world):
    with pytest.raises(CannotRecover, match="none of them has a recovery kit"):
        find(world.vault.nodes, str(x25519.Identity.generate()))


def test_an_interrupted_recovery_can_be_run_again(world, monkeypatch):
    """Also the second one, whose history already tells of a recovery that was finished."""
    ada = world.person("Ada", "admin")
    secret = recovery_key(world)
    asset, _ = world.add(ada, b"precious")
    world.vault.ledger.publish()

    def pulled_the_plug(*_args):
        raise KeyboardInterrupt

    for folder in ("second", "third"):
        with monkeypatch.context() as patch:
            patch.setattr(recover_module, "hand_back", pulled_the_plug)
            with pytest.raises(KeyboardInterrupt):
                lose_everything(world, secret, folder)
        assert not world.raw_entries() and not owners(world)
        lose_everything(world, secret, folder)
        assert owners(world) == {asset: "Ada"}


def test_a_recovery_that_is_refused_changes_nothing(world):
    world.person("Ada", "admin")
    secret = recovery_key(world)
    kit = find(world.vault.nodes, secret)
    running = files_in(world.root / "vault"), (world.root / "vault/recovery.json").read_bytes()
    with pytest.raises(CannotResurrect, match="already has a history"):
        recover(world.vault, kit, secret)
    assert (files_in(world.root / "vault"), (world.root / "vault/recovery.json").read_bytes()) == running

    for name in world.names[1:]:
        world.fault(name, "offline")
    with pytest.raises(CannotResurrect, match="Bring more nodes back"):
        lose_everything(world, secret)
    assert not {"vault-key.pem", "recovery.json"} & files_in(world.root / "fresh"), (
        "no key is left lying around"
    )
    for name in world.names[1:]:
        world.fault(name, "online")
    report, _ = recover(world.vault, kit, secret)
    assert report.people == 1 and "vault-key.pem" in files_in(world.root / "fresh")


def test_a_history_older_than_the_kit_is_not_believed(world):
    """Enough nodes agree on it, but the kit proves that something is missing. Here, that Eve has to go."""
    ada, eve = world.person("Ada", "admin"), world.person("Eve", "reader")
    secret = recovery_key(world)
    asset, _ = world.add(ada, b"not for Eve any more")
    world.vault.archive.share(ada, asset, eve.id, allowed=True)
    world.vault.ledger.publish()
    for name in world.names[:3]:
        world.fault(name, "offline")
    world.vault.archive.share(ada, asset, eve.id, allowed=False)
    world.person("New", "reader")
    assert world.vault.kits.keep()["nodes"] == world.names[3:]
    for name in world.names[:3]:
        world.fault(name, "online")
    for name in world.names[3:]:
        # Whoever was there lost its copy of the history. The kit is still good.
        entries = world.root / name / "ledger/entries.jsonl"
        entries.write_bytes(entries.read_bytes()[:-100])
        world.start_node(name)
    with pytest.raises(CannotRecover, match="Bring more nodes back"):
        lose_everything(world, secret)
    assert not world.raw_entries()
    report, _ = lose_everything(world, secret, accept_fewer=True)
    assert report.people == 3


def test_the_nodes_hear_of_a_change_before_they_get_its_kit(world):
    recovery_key(world)
    world.person("New", "reader")
    world.vault.kits.keep()
    assert world.vault.ledger.witnessed_head().size == world.vault.ledger.size()


def test_a_history_of_another_vault_is_not_mixed_in(world):
    secret = recovery_key(world)
    kit = find(world.vault.nodes, secret)
    world.open("fresh", signer=signer_from(kit, world.root / "fresh/vault-key.pem", NAME))
    with pytest.raises(CannotRecover, match="not the one that this kit belongs to"):
        recover(world.vault, kit | {"root": "0" * 64}, secret)


def test_a_replaced_key_does_not_come_back_into_use(world):
    """A node was away when the key was replaced, so it still has a kit that the old paper opens."""
    ada = world.person("Ada", "admin")
    old = recovery_key(world)
    world.fault("node-5", "offline")
    recovery_key(world, ada.id)
    world.vault.ledger.publish()
    world.fault("node-5", "online")
    report, key = lose_everything(world, old)
    assert report.recovery_key_was_replaced and key is None, "the files come back all the same"
    assert world.vault.kits.status()["recipient"] is None
    new = recovery_key(world)
    with pytest.raises(CannotRecover, match="none that this key opens"):
        find(world.vault.nodes, old)
    assert not lose_everything(world, new, "again")[0].recovery_key_was_replaced


def test_a_key_that_was_superseded_before_anyone_had_it_does_not_count(world):
    """It may still open a kit on a node that was away. That must not bring it into use."""
    recovery_key(world)
    world.person("Root", "admin")
    lost = world.vault.kits.new_key()
    world.fault("node-5", "offline")
    world.vault.kits.new_key()
    world.fault("node-5", "online")
    world.vault.ledger.publish()
    (world.root / "fresh").mkdir()
    shutil.copy(world.root / "vault/recovery.json", world.root / "fresh")
    report, _ = lose_everything(world, lost)
    assert report.recovery_key_was_replaced
    assert world.vault.kits.status()["recipient"] is None, "nor the one that was left in the folder"


def test_whoever_recovers_gets_the_key_before_anything_else_can_go_wrong(world, monkeypatch):
    world.person("Ada", "archivist")
    secret = recovery_key(world)
    told = []

    def power_cut(*_args, **_more):
        raise KeyboardInterrupt

    monkeypatch.setattr(recover_module, "first_check", power_cut)
    with pytest.raises(KeyboardInterrupt):
        lose_everything(world, secret, tell=told.append)
    assert world.vault.people.by_key(told[0]).role == "admin"


def test_a_key_that_was_never_confirmed_works_and_then_counts(world):
    world.person("Ada", "admin")
    recovery_key(world)
    secret = world.vault.kits.new_key()
    world.vault.ledger.publish()
    report, _ = lose_everything(world, secret)
    assert not report.recovery_key_was_replaced
    assert world.vault.kits.status()["recipient"] == key_from(secret).recipient
    assert [entry["data"]["recipient"] for entry in world.events("recovery.key_confirmed")][-1] == key_from(
        secret
    ).recipient


def test_an_old_kit_does_not_undo_a_new_beginning(world):
    """Someone rebuilt the vault without a kit, for whatever reason. Nobody from before may walk back in."""
    ada, ada_key = world.vault.people.add("Ada", "admin")
    eve = world.person("Eve", "reader")
    secret = recovery_key(world)
    asset, _ = world.add(ada, b"first")
    world.vault.archive.share(ada, asset, eve.id, allowed=True)
    world.vault.ledger.publish()
    signer = signer_from(find(world.vault.nodes, secret), world.root / "second/vault-key.pem", NAME)
    world.open("second", signer=signer)
    _, heir_key = resurrect(world.vault, "Heir")
    report, key = lose_everything(world, secret, "third")
    assert report.accounts_were_reset and report.people == 0
    assert world.vault.people.by_key(ada_key) is None and not readers(world, asset)
    assert world.vault.people.by_key(heir_key) is None, "the kit does not know them"
    assert owners(world) == {asset: world.vault.people.by_key(key).name}
    # Nor does what was shared with them, should they ever be let in again.
    with world.vault.db.write() as session:
        session.add(User(id=eve.id, name="Eve", role="reader", active=True, key_sha256="-", created_at=now()))
        session.flush()
        hand_back(session)
    assert not readers(world, asset)


def test_an_admin_without_a_working_key_is_not_counted_on(world):
    """After one recovery Root needs a new key, and after the next one still does."""
    people = world.vault.people
    root = world.person("Root", "admin")
    secret = recovery_key(world)
    people.replace_key(root.id, root.id)
    world.vault.ledger.publish()
    _, first = lose_everything(world, secret)
    world.vault.kits.keep()
    stand_in = world.vault.people.by_key(first)
    world.vault.people.replace_key(stand_in.id, stand_in.id)
    world.vault.ledger.publish()
    report, second = lose_everything(world, secret, "again")
    assert report.need_a_new_key == sorted(["Root", stand_in.name])
    assert world.vault.people.by_key(second).role == "admin"


def test_files_found_later_go_to_their_owners_too(world, monkeypatch):
    ada = world.person("Ada", "admin")
    eve = world.person("Eve", "reader")
    secret = world.vault.kits.new_key()
    asset, _ = world.add(ada, b"on every node", policy_id="copies-5")
    world.vault.archive.share(ada, asset, eve.id, allowed=True)
    world.vault.ledger.publish()
    only_node_5_has_the_manifests(world)
    world.fault("node-5", "offline")
    report, _ = lose_everything(world, secret)
    assert report.missing_manifests and owners(world) == {}
    world.fault("node-5", "online")

    # Whatever comes back late has to come back whole. There is no second try.
    def pulled_the_plug(*_args):
        raise KeyboardInterrupt

    with monkeypatch.context() as patch:
        patch.setattr(resurrect_module, "hand_back", pulled_the_plug)
        with pytest.raises(KeyboardInterrupt):
            resurrect_module.finish(world.vault)
    assert owners(world) == {}
    world.vault.monitor.tick()
    assert owners(world) == {asset: "Ada"} and readers(world, asset) == {"Eve"}


def test_bringing_back_what_is_missing_is_tried_again(world, monkeypatch):
    ada = world.person("Ada", "admin")
    secret = recovery_key(world)
    asset, _ = world.add(ada, b"first", policy_id="copies-5")
    world.add(ada, b"second", asset_id=asset)
    world.add(ada, b"third", asset_id=asset)
    only_node_5_has_the_manifests(world)
    world.fault("node-5", "offline")
    lose_everything(world, secret)
    with world.vault.db.read() as session:
        assert count_unrecovered(session) == 3

    def unlucky(*_args):
        raise OSError("not now")

    with monkeypatch.context() as patch:
        patch.setattr(resurrect_module, "hand_back", unlucky)
        world.fault("node-5", "online")
        world.vault.monitor.tick()
    assert owners(world) == {}
    world.vault.monitor.tick(check_everything=True)
    assert owners(world) == {asset: "Ada"}


@pytest.mark.plain
def test_withdrawing_reaches_versions_that_are_still_missing(world):
    """Their content has to go as well, although the catalogue does not know yet where it is."""
    ada = world.person("Ada", "admin")
    secret = recovery_key(world)
    asset, _ = world.add(ada, b"first")
    _, number = world.add(ada, b"second", asset_id=asset)
    digest = hashlib.sha256(b"second").hexdigest()
    world.vault.ledger.publish()
    for name in world.names:
        for path in (world.root / name / "manifests").rglob("*"):
            if path.is_file() and b'"number":2' in path.read_bytes():
                path.unlink()
    report, _ = lose_everything(world, secret)
    assert report.missing_manifests == [f"{asset} version {number}"]
    assert any(world.blob(name, digest).exists() for name in world.names)
    world.vault.archive.withdraw(world.vault.people.by_name("Ada"), asset)
    world.vault.monitor.tick(check_everything=True)
    assert not any(world.blob(name, digest).exists() for name in world.names)
    with world.vault.db.read() as session:
        assert count_unrecovered(session) == 0


def test_what_is_identical_is_judged_by_the_history(world):
    """With the newest version still missing, the one before it only looks like the current one."""
    ada = world.person("Ada", "admin")
    secret = recovery_key(world)
    asset, _ = world.add(ada, b"first")
    world.add(ada, b"second", asset_id=asset)
    world.vault.ledger.publish()
    for name in world.names:
        for path in (world.root / name / "manifests").rglob("*"):
            if path.is_file() and b'"number":2' in path.read_bytes():
                path.unlink()
    lose_everything(world, secret)
    ada = world.vault.people.by_name("Ada")
    with pytest.raises(Rejected, match="identical"):
        world.add(ada, b"second", asset_id=asset)
    assert world.add(ada, b"first", asset_id=asset)[1] == 3


def test_what_is_missing_is_counted_in_one_statement(world):
    """An upload that finished between two counts would hide that something else is missing."""
    asked = []
    with world.vault.db.read() as session:
        event.listen(session.get_bind(), "before_cursor_execute", lambda *args: asked.append(args[2]))
        count_unrecovered(session)
    assert len([text for text in asked if text.lstrip().upper().startswith("SELECT")]) == 1


def test_what_the_stand_in_adds_stays_theirs(world):
    """After a recovery without kits, an admin who took over may be followed by one who takes over again."""
    ada = world.person("Ada", "admin")
    first, _ = world.add(ada, b"first")
    world.vault.ledger.publish()
    world.open("second", signer=world.vault.ledger.signer)
    shutil.copy(world.root / "vault/vault-key.pem", world.root / "second")
    resurrect(world.vault, "Heir")
    secret = world.vault.kits.new_key()
    heir = world.vault.people.by_name("Heir")
    world.vault.people.replace_key(heir.id, heir.id)
    world.vault.ledger.publish()
    _, access = lose_everything(world, secret, "third")
    assert owners(world) == {first: "Heir"}
    stand_in = world.vault.people.by_key(access)
    mine, _ = world.add(stand_in, b"mine")
    with world.vault.db.write() as session:
        hand_back(session)
    assert owners(world) == {first: "Heir", mine: stand_in.name}


def test_a_node_of_the_first_release_is_left_alone(world, monkeypatch):
    """It refuses kinds that it does not know. The others still count."""
    real = world.vault.nodes["node-1"]._call

    def first_release(method, path, shape, **options):
        if "/kits" in path:
            raise kit_module.NodeRefused(422, "unknown kind", {})
        return real(method, path, shape, **options)

    monkeypatch.setattr(world.vault.nodes["node-1"], "_call", first_release)
    secret = world.vault.kits.new_key()
    assert world.vault.kits.status()["nodes"] == world.names[1:]
    assert find(world.vault.nodes, secret)["made_at"] <= now()
