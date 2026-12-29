"""A new version of a file is stored as what changed, and must be as safe as if it were stored whole."""

from __future__ import annotations

import json
import random
from concurrent.futures import ThreadPoolExecutor

import pytest
from sqlalchemy import func, select

from afterlife.core import changes
from afterlife.vault.archive import health
from afterlife.vault.db import Asset, Deletion, Object, Version
from afterlife.vault.objects import NotEnoughNodes, Unrecoverable
from afterlife.vault.resurrect import finish
from test_api import Api
from test_encryption import files_on_nodes, held, pieces
from test_recovery import lose_everything, recovery_key

FIRST = random.Random(8).randbytes(200_000)
POLICIES = ["copies-3", "coded-3-5"]


def edited(data=FIRST, at=100_000, words=b"a few new words"):
    return data[:at] + words + data[at:]


def versions(world, user, *contents, **more):
    asset_id, _ = world.add(user, contents[0], **more)
    for content in contents[1:]:
        world.add(user, content, asset_id=asset_id)
    return asset_id


def built_on(world, asset_id, number):
    return held(world, asset_id, number).base_id


def count(world):
    with world.vault.db.read() as session:
        return session.scalar(select(func.count()).select_from(Object))


@pytest.mark.parametrize("policy", POLICIES)
def test_only_what_changed_is_stored(world, policy):
    ada = world.person()
    asset_id = versions(world, ada, FIRST, edited(), policy_id=policy)
    second = held(world, asset_id, 2)
    assert second.base_id == held(world, asset_id, 1).id
    assert second.sealed_size < len(FIRST) / 10
    assert [world.read(ada, asset_id, number) for number in (1, 2)] == [FIRST, edited()]


def test_changes_never_build_on_changes(world):
    ada = world.person()
    contents = [FIRST]
    for turn in range(6):
        contents.append(edited(contents[-1], at=30_000 * turn, words=b"turn %d " % turn))
    asset_id = versions(world, ada, *contents)
    whole = held(world, asset_id, 1).id
    assert {built_on(world, asset_id, number) for number in range(2, 8)} == {whole}
    assert [world.read(ada, asset_id, number + 1) for number in range(7)] == contents


def test_a_version_that_has_little_in_common_is_stored_whole_and_the_next_builds_on_it(world):
    ada = world.person()
    other = random.Random(9).randbytes(200_000)
    asset_id = versions(world, ada, FIRST, other, edited(other))
    assert built_on(world, asset_id, 2) is None
    assert built_on(world, asset_id, 3) == held(world, asset_id, 2).id
    assert world.read(ada, asset_id, 3) == edited(other)


def test_going_back_to_an_earlier_version_takes_no_room(world):
    ada = world.person()
    asset_id = versions(world, ada, FIRST, edited(), FIRST, edited())
    assert held(world, asset_id, 1).id == held(world, asset_id, 3).id
    assert held(world, asset_id, 2).id == held(world, asset_id, 4).id
    assert world.read(ada, asset_id, 4) == edited()


def test_small_files_are_not_compared(world):
    ada = world.person()
    asset_id = versions(world, ada, FIRST[:5000], FIRST[:5001])
    assert built_on(world, asset_id, 2) is None


def test_without_encryption_every_version_is_whole(world):
    world.encrypt = False
    world.open("vault")
    ada = world.person()
    asset_id = versions(world, ada, FIRST, edited())
    assert built_on(world, asset_id, 2) is None


def test_a_version_can_build_on_one_from_before_encryption(world):
    ada = world.person()
    world.encrypt = False
    world.open("vault")
    asset_id, _ = world.add(ada, FIRST)
    world.encrypt = True
    world.open("vault")
    world.add(ada, edited(), asset_id=asset_id)
    assert built_on(world, asset_id, 2) == held(world, asset_id, 1).id
    assert world.read(ada, asset_id, 2) == edited()


# --- deleting -------------------------------------------------------------------------------------------


def test_withdrawing_deletes_all_of_it(world):
    ada = world.person()
    asset_id = versions(world, ada, FIRST, edited(), edited(at=5))
    world.vault.archive.withdraw(ada, asset_id)
    world.vault.monitor.tick()
    assert not files_on_nodes(world) and count(world) == 0


def test_nothing_of_a_withdrawn_file_is_kept_for_another_one(world):
    """The same content is in two files. Only what each has of its own may outlive the other."""
    ada = world.person()
    one = versions(world, ada, FIRST, edited())
    two = versions(world, ada, edited(), FIRST)
    assert held(world, two, 1).base_id is None and held(world, two, 1).id != held(world, one, 2).id
    # FIRST is shared, because both have it as a version of their own.
    assert held(world, two, 2).id == held(world, one, 1).id
    world.vault.archive.withdraw(ada, one)
    world.vault.monitor.tick()
    assert [world.read(ada, two, number) for number in (1, 2)] == [edited(), FIRST]
    assert {path.name for path in files_on_nodes(world)} == pieces(world, two, 1) | pieces(world, two, 2)
    world.vault.archive.withdraw(ada, two)
    world.vault.monitor.tick()
    assert not files_on_nodes(world)


def test_an_upload_that_failed_keeps_nothing(world, monkeypatch):
    ada = world.person()
    asset_id, _ = world.add(ada, FIRST)
    before = {path.name for path in files_on_nodes(world)}
    for name in world.names[1:]:
        world.fault(name, "offline")
    with pytest.raises(NotEnoughNodes):
        world.add(ada, edited(), asset_id=asset_id)
    for name in world.names[1:]:
        world.fault(name, "online")
    world.vault.monitor.tick()
    world.vault.monitor.tick()
    assert {path.name for path in files_on_nodes(world)} == before and count(world) == 1
    world.add(ada, edited(), asset_id=asset_id)
    assert world.read(ada, asset_id, 2) == edited()


def test_a_file_withdrawn_while_its_next_version_arrives_leaves_nothing(world, monkeypatch):
    """Another vault withdraws it, after the pieces are on the nodes and before the version is recorded."""
    ada = world.person()
    asset_id, _ = world.add(ada, FIRST)
    store = world.vault.objects._store

    def interrupted(*args):
        stored = store(*args)
        world.vault.archive._withdraw(ada, asset_id)
        return stored

    monkeypatch.setattr(world.vault.objects, "_store", interrupted)
    with pytest.raises(ValueError, match="withdrawn"):
        world.add(ada, edited(), asset_id=asset_id)
    monkeypatch.undo()
    for _ in range(3):
        world.vault.monitor.tick()
    assert count(world) == 0 and not files_on_nodes(world)
    with world.vault.db.read() as session:
        waiting = select(func.count()).select_from(Deletion).where(Deletion.done_at.is_(None))
        assert session.scalar(waiting) == 0


def test_a_file_withdrawn_while_the_new_version_is_compared_is_not_built_on(world, monkeypatch):
    ada = world.person()
    asset_id, _ = world.add(ada, FIRST)
    prepare = world.vault.objects._prepare

    def slow(*args):
        prepared = prepare(*args)
        world.vault.archive._withdraw(ada, asset_id)
        return prepared

    monkeypatch.setattr(world.vault.objects, "_prepare", slow)
    with pytest.raises(ValueError, match="withdrawn"):
        world.add(ada, edited(), asset_id=asset_id)
    world.vault.monitor.tick()
    assert count(world) == 0 and not files_on_nodes(world)


def test_versions_sent_at_the_same_time_are_all_right(world):
    ada = world.person()
    asset_id, _ = world.add(ada, FIRST)
    contents = [edited(at=1000 * turn, words=b"writer %d" % turn) for turn in range(5)]
    with ThreadPoolExecutor(5) as pool:
        list(pool.map(lambda content: world.add(ada, content, asset_id=asset_id), contents))
    assert sorted(world.read(ada, asset_id, number) for number in range(2, 7)) == sorted(contents)


# --- damage ---------------------------------------------------------------------------------------------


@pytest.mark.parametrize(("policy", "lost"), [("copies-3", 2), ("coded-3-5", 2), ("coded-4-5", 1)])
def test_as_many_losses_as_the_policy_allows_can_be_survived(world, policy, lost):
    ada = world.person()
    asset_id = versions(world, ada, FIRST, edited(), policy_id=policy)
    for name in world.names[:lost]:
        world.fault(name, "offline")
    world.vault.monitor.poll_nodes()
    assert world.read(ada, asset_id, 2) == edited()


def test_a_version_is_only_as_safe_as_the_one_it_builds_on(world):
    ada = world.person()
    asset_id = versions(world, ada, FIRST, edited())
    for _, node, sha256, _ in world.fragments(asset_id, 1):
        world.blob(node, sha256).unlink()
    world.vault.monitor.tick(check_everything=True)
    with world.vault.db.read() as session:
        second = session.get(Version, (asset_id, 2))
        assert health(second, set(world.names))["state"] == "unreadable"
    with pytest.raises(Unrecoverable):
        world.read(ada, asset_id, 2)
    # Whatever comes next does not depend on what is lost.
    world.add(ada, edited(at=7), asset_id=asset_id)
    assert built_on(world, asset_id, 3) is None and world.read(ada, asset_id, 3) == edited(at=7)


def test_checking_and_repairing_a_version_includes_what_it_builds_on(world):
    api = Api(world)
    ada = api.person("Ada")
    first = ada.post("/api/assets", files={"file": ("a.bin", FIRST)}).json()["id"]
    path = f"/api/assets/{first}/versions"
    assert ada.post(path, files={"file": ("a.bin", edited())}).status_code == 201
    shown = ada.get(f"/api/assets/{first}").json()["versions"][0]
    assert shown["stored"]["only_changes"] and shown["stored"]["since"] == 1
    assert shown["stored"]["size"] < 20_000 and shown["health"]["state"] == "safe"
    _, node, sha256, _ = world.fragments(first, 1)[0]
    world.fault(node, "corrupt", sha256)
    ada.post(f"{path}/2/verify")
    assert ada.get(f"/api/assets/{first}").json()["versions"][0]["health"]["state"] == "weakened"
    assert len(ada.post(f"{path}/2/repair").json()["restored"]) == 1
    assert ada.get(f"/api/assets/{first}").json()["versions"][0]["health"]["state"] == "safe"


def test_steps_that_lead_elsewhere_are_never_acknowledged(world, monkeypatch):
    """If finding the changes had a mistake in it, the upload is refused and not stored wrongly."""
    ada = world.person()
    asset_id, _ = world.add(ada, FIRST)
    real = changes.find

    def wrong(earlier, new, target, most):
        found = real(earlier, new, target, most)
        raw = bytearray(target.read_bytes())
        raw[16] ^= 1
        target.write_bytes(raw)
        return found

    monkeypatch.setattr(changes, "find", wrong)
    with pytest.raises(Exception, match="changed on this server"):
        world.add(ada, edited(), asset_id=asset_id)
    assert count(world) == 1


# --- losing the vault -----------------------------------------------------------------------------------


def forget_manifest(world, number):
    """Take the descriptions of one version from every node. Returns how to put them back."""
    away = {}
    for path in files_on_nodes(world, "manifests"):
        raw = path.read_bytes()
        if json.loads(raw)["version"]["number"] == number:
            away[path] = raw
            path.unlink()
    assert away
    return lambda: [path.write_bytes(raw) for path, raw in away.items()]


@pytest.mark.parametrize("missing", [None, 1, 2])
def test_every_version_comes_back_after_the_vault_is_lost(world, missing):
    ada = world.person("Ada", "admin")
    secret = recovery_key(world)
    asset_id = versions(world, ada, FIRST, edited(), policy_id="coded-3-5")
    world.vault.ledger.publish()
    return_it = forget_manifest(world, missing) if missing else lambda: None
    report, _ = lose_everything(world, secret)
    assert not report.unreadable
    again = world.vault.people.by_name("Ada")
    for number in {1, 2} - {missing}:
        # The second can be read although nobody knows of the first.
        assert world.read(again, asset_id, number) == [FIRST, edited()][number - 1]
    return_it()
    finish(world.vault)
    assert [world.read(again, asset_id, number) for number in (1, 2)] == [FIRST, edited()]
    assert count(world) == 2
    world.add(again, edited(at=9), asset_id=asset_id)
    assert built_on(world, asset_id, 3) == held(world, asset_id, 1).id
    world.vault.archive.withdraw(again, asset_id)
    world.vault.monitor.tick()
    assert not files_on_nodes(world) and count(world) == 0


def test_withdrawing_what_came_back_only_in_part_deletes_all_of_it(world):
    ada = world.person("Ada", "admin")
    secret = recovery_key(world)
    asset_id = versions(world, ada, FIRST, edited())
    world.vault.ledger.publish()
    forget_manifest(world, 1)
    lose_everything(world, secret)
    world.vault.archive.withdraw(world.vault.people.by_name("Ada"), asset_id)
    for _ in range(3):
        world.vault.monitor.tick()
    assert not files_on_nodes(world) and count(world) == 0


def test_a_report_says_which_version_cannot_be_read(world):
    ada = world.person("Ada", "admin")
    secret = recovery_key(world)
    asset_id = versions(world, ada, FIRST, edited())
    world.vault.ledger.publish()
    for _, node, sha256, _ in world.fragments(asset_id, 1):
        world.blob(node, sha256).unlink()
    report, _ = lose_everything(world, secret)
    assert report.unreadable == [f"{asset_id} version 1", f"{asset_id} version 2"]
    with world.vault.db.read() as session:
        assert session.get(Asset, asset_id) is not None
