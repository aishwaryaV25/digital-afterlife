"""Files are encrypted before they leave the vault. What the nodes see, and what that must never cost."""

from __future__ import annotations

import hashlib
import json
import random
from concurrent.futures import ThreadPoolExecutor

import pytest
from alembic import command
from sqlalchemy import func, select, text

from afterlife.core import sealed
from afterlife.vault.archive import Rejected
from afterlife.vault.db import Database, Fragment, Object, Version
from afterlife.vault.objects import Unrecoverable
from afterlife.vault.resurrect import finish, resurrect
from conftest import POSTGRES, drop_database, new_database
from test_recovery import lose_everything, recovery_key

TEXT = b"Dear Eve, the key to the boathouse is under the third stone. " * 400
NOISE = random.Random(3).randbytes(20_000)
POLICIES = ["copies-3", "coded-3-5"]


def files_on_nodes(world, kind="blobs"):
    return [path for name in world.names for path in (world.root / name / kind).rglob("*") if path.is_file()]


def pieces(world, asset_id, number=1):
    return {sha256 for _, _, sha256, _ in world.fragments(asset_id, number)}


def held(world, asset_id, number=1):
    with world.vault.db.read() as session:
        return session.get(Version, (asset_id, number)).object


@pytest.mark.parametrize("policy", POLICIES)
def test_no_node_sees_what_is_in_a_file(world, policy):
    ada = world.person()
    asset_id, _ = world.add(ada, TEXT, policy_id=policy)
    stored = files_on_nodes(world)
    assert len(stored) == len(world.fragments(asset_id))
    for path in stored:
        raw = path.read_bytes()
        assert b"boathouse" not in raw and TEXT[:16] not in raw
        assert path.name != hashlib.sha256(TEXT).hexdigest()
    assert world.read(ada, asset_id) == TEXT


def test_text_takes_less_room_and_noise_hardly_more(world):
    ada = world.person()
    letter, _ = world.add(ada, TEXT, policy_id="coded-3-5")
    photo, _ = world.add(ada, NOISE, policy_id="coded-3-5")
    assert held(world, letter).sealed_size < len(TEXT) / 10
    assert held(world, photo).sealed_size == len(NOISE) + sealed.HEADER + sealed.TAG


@pytest.mark.parametrize("policy", POLICIES)
def test_damage_is_repaired_without_the_key(world, policy):
    ada = world.person()
    asset_id, _ = world.add(ada, NOISE, policy_id=policy)
    for (_, node, sha256, _), action in zip(world.fragments(asset_id), ("corrupt", "delete"), strict=False):
        world.fault(node, action, sha256)
    lock, world.vault.objects._key_lock = world.vault.objects._key_lock, None
    world.vault.monitor.tick(check_everything=True)
    assert world.states(asset_id) == {"intact"}
    world.vault.objects._key_lock = lock
    assert world.read(ada, asset_id) == NOISE


def test_the_recovery_key_brings_back_what_is_in_the_files(world):
    ada = world.person("Ada", "admin")
    secret = recovery_key(world)
    asset_id, _ = world.add(ada, TEXT, policy_id="coded-3-5")
    world.add(ada, NOISE, asset_id=asset_id)
    world.vault.ledger.publish()
    report, _ = lose_everything(world, secret)
    assert (report.versions, report.unreadable) == (2, [])
    again = world.vault.people.by_name("Ada")
    assert [world.read(again, asset_id, number) for number in (1, 2)] == [TEXT, NOISE]
    # What comes back is still known as Ada's, so storing it again takes no more room.
    before = len(files_on_nodes(world))
    world.add(again, TEXT, policy_id="coded-3-5")
    assert len(files_on_nodes(world)) == before


def test_people_do_not_share_so_nobody_learns_what_others_have(world):
    ada, ben = world.person("Ada"), world.person("Ben")
    hers, _ = world.add(ada, TEXT)
    his, _ = world.add(ben, TEXT)
    assert not pieces(world, hers) & pieces(world, his)
    assert held(world, hers).locked_key != held(world, his).locked_key
    world.vault.archive.withdraw(ada, hers)
    world.vault.monitor.tick()
    assert {path.name for path in files_on_nodes(world)} == pieces(world, his)
    assert world.read(ben, his) == TEXT


def test_one_person_stores_the_same_file_only_once(world):
    ada = world.person()
    first, _ = world.add(ada, TEXT)
    before = len(files_on_nodes(world))
    second, _ = world.add(ada, TEXT)
    assert held(world, first).id == held(world, second).id
    assert len(files_on_nodes(world)) == before
    world.vault.archive.withdraw(ada, first)
    world.vault.monitor.tick()
    assert world.read(ada, second) == TEXT


def test_the_same_file_sent_many_times_at_once_is_still_whole(world):
    ada = world.person()
    submission = world.submission(NOISE)
    with ThreadPoolExecutor(6) as pool:
        receipts = list(pool.map(lambda _: world.vault.archive.ingest(ada, submission), range(6)))
    assert len({held(world, receipt.id).id for receipt in receipts}) == 1
    assert all(world.read(ada, receipt.id) == NOISE for receipt in receipts)


def test_sending_a_file_again_heals_a_node_that_lost_it(world):
    ada = world.person()
    asset_id, _ = world.add(ada, TEXT)
    _, node, sha256, _ = world.fragments(asset_id)[0]
    world.blob(node, sha256).unlink()
    world.add(ada, TEXT)
    assert world.blob(node, sha256).exists()


def test_another_version_of_zlib_does_no_harm(world, monkeypatch):
    """It may compress the same file differently. Then the pieces do not fit those that are here already."""
    ada = world.person()
    old, _ = world.add(ada, TEXT)
    monkeypatch.setattr(sealed, "_promising", lambda _: False)
    new, _ = world.add(ada, TEXT)
    assert not pieces(world, old) & pieces(world, new)
    assert world.read(ada, old) == world.read(ada, new) == TEXT
    world.vault.archive.withdraw(ada, old)
    world.vault.monitor.tick(check_everything=True)
    assert world.read(ada, new) == TEXT


def test_another_vault_that_was_first_with_another_key_does_no_harm(world, monkeypatch):
    ada = world.person()
    objects = world.vault.objects
    prepare, others = objects._prepare, []

    def slow(*args):
        prepared = prepare(*args)
        if not others:
            others.append(None)
            others[0] = world.add(ada, TEXT)[0]
        return prepared

    monkeypatch.setattr(objects, "_prepare", slow)
    mine, _ = world.add(ada, TEXT)
    assert held(world, mine).id != held(world, others[0]).id
    assert world.read(ada, mine) == world.read(ada, others[0]) == TEXT


@pytest.mark.parametrize("change", ["key", "other"])
def test_a_key_that_was_changed_in_the_catalogue_gives_nothing(world, change):
    ada = world.person()
    asset_id, _ = world.add(ada, TEXT)
    other, _ = world.add(ada, NOISE)
    wrong = "A" * 80 if change == "key" else held(world, other).locked_key
    with world.vault.db.write() as session:
        session.get(Object, held(world, asset_id).id).locked_key = wrong
    with pytest.raises(Unrecoverable):
        world.read(ada, asset_id)
    assert not (world.root / "download").exists()


def test_without_the_vaults_key_the_nodes_and_the_catalogue_are_of_no_use(world):
    ada = world.person()
    asset_id, _ = world.add(ada, TEXT)
    locked = held(world, asset_id)
    stranger = sealed.KeyLock(sealed.new_key())
    with pytest.raises(sealed.CannotOpen):
        stranger.open(locked.locked_key, locked.sha256)


def test_withdrawing_deletes_the_key_everywhere(world):
    ada = world.person()
    asset_id, _ = world.add(ada, TEXT)
    locked = held(world, asset_id).locked_key
    # Every node has it, next to the description of the file.
    assert sum(locked.encode() in path.read_bytes() for path in files_on_nodes(world, "manifests")) == 5
    world.vault.archive.withdraw(ada, asset_id)
    world.vault.monitor.tick()
    assert not files_on_nodes(world) and not files_on_nodes(world, "manifests")
    with world.vault.db.read() as session:
        assert session.scalar(select(func.count()).select_from(Object)) == 0
        assert session.get(Version, (asset_id, 1)).manifest == b""
    assert not any(locked.encode() in entry for entry in world.raw_entries())


def test_a_late_version_and_a_new_upload_of_the_same_file_keep_their_own_keys(world):
    """A recovery finds no description of a file. Its owner stores it again, and the first returns."""
    ada = world.person("Ada", "admin")
    secret = recovery_key(world)
    old, _ = world.add(ada, TEXT)
    world.vault.ledger.publish()
    away = {path: path.read_bytes() for path in files_on_nodes(world, "manifests")}
    for path in away:
        path.unlink()
    report, _ = lose_everything(world, secret)
    assert report.missing_manifests
    again = world.vault.people.by_name("Ada")
    new, _ = world.add(again, TEXT)
    for path, content in away.items():
        path.write_bytes(content)
    finish(world.vault)
    assert not pieces(world, old) & pieces(world, new)
    assert world.read(again, old) == world.read(again, new) == TEXT


def test_files_from_before_can_still_be_read_and_recovered(world):
    ada = world.person()
    world.encrypt = False
    world.open("vault")
    before, _ = world.add(ada, TEXT)
    world.encrypt = True
    world.open("vault")
    after, _ = world.add(ada, TEXT)
    assert held(world, before).locked_key is None and held(world, after).locked_key
    assert world.read(ada, before) == world.read(ada, after) == TEXT

    world.vault.ledger.publish()
    key = (world.root / "vault/vault-key.pem").read_bytes()
    (world.root / "fresh").mkdir()
    (world.root / "fresh/vault-key.pem").write_bytes(key)
    _, access = resurrect(world.open("fresh"), "Ada again")
    heir = world.vault.people.by_key(access)
    assert world.read(heir, before) == world.read(heir, after) == TEXT


def test_the_upgrade_keeps_every_record_of_where_the_pieces_are(tmp_path):
    """SQLite replaces the table that they refer to, which would delete them all with it."""
    url = new_database() if POSTGRES else f"sqlite:///{(tmp_path / 'old.db').as_posix()}"
    database = Database(url)
    with database.engine.begin() as connection:
        command.upgrade(database.migrations(connection), "0007")
        connection.execute(
            text(
                "INSERT INTO objects (id, sha256, size, k, n, committed, created_at) "
                "VALUES ('one', :sha256, 5, 1, 3, :yes, '2026-01-01T00:00:00.000Z')"
            ),
            {"sha256": "a" * 64, "yes": True},
        )
        for position in range(3):
            connection.execute(
                text(
                    "INSERT INTO fragments (object_id, position, sha256, size, node, state, generation) "
                    "VALUES ('one', :position, :sha256, 5, :node, 'intact', 0)"
                ),
                {"position": position, "sha256": "a" * 64, "node": f"node-{position}"},
            )
    database.migrate()
    with database.read() as session:
        assert session.scalar(select(func.count()).select_from(Fragment)) == 3
        assert session.get(Object, "one").stored == ("a" * 64, 5)
        if not POSTGRES:
            assert session.scalar(text("PRAGMA foreign_keys")) == 1
    database.close()
    if POSTGRES:
        drop_database(url)


def test_the_manifest_says_how_a_file_was_encrypted(world):
    ada = world.person()
    asset_id, _ = world.add(ada, TEXT)
    with world.vault.db.read() as session:
        version = session.get(Version, (asset_id, 1))
        about = json.loads(version.manifest)
        held = version.object
    assert about["file"]["sha256"] == hashlib.sha256(TEXT).hexdigest()
    assert about["storage"]["sealed"] == {
        "form": sealed.FORM,
        "key": held.locked_key,
        "sha256": held.sealed_sha256,
        "size": held.sealed_size,
    }


# --- how much one person may store ----------------------------------------------------------------------


def test_one_person_cannot_take_all_the_room(world):
    ada, ben = world.person("Ada"), world.person("Ben")
    world.open("vault", room_per_person=50_000)
    first, _ = world.add(ada, NOISE)
    world.add(ada, NOISE[:-1], asset_id=first)
    with pytest.raises(Rejected, match="no room"):
        world.add(ada, NOISE)
    world.add(ben, NOISE)
    world.vault.archive.withdraw(ada, first)
    world.add(ada, NOISE)
    with world.vault.db.read() as session:
        assert world.vault.archive.used(session, ada.id) == len(NOISE)


def test_uploads_at_the_same_time_do_not_get_past_the_limit(world):
    ada = world.person()
    world.open("vault", room_per_person=50_000)

    def upload(number):
        try:
            world.add(ada, NOISE[:-number])
        except Rejected:
            return False
        return True

    with ThreadPoolExecutor(5) as pool:
        assert sum(pool.map(upload, range(1, 6))) == 2
    world.vault.monitor.tick()
    with world.vault.db.read() as session:
        assert world.vault.archive.used(session, ada.id) <= 50_000
        assert session.scalar(select(func.count()).select_from(Object)) == 2
