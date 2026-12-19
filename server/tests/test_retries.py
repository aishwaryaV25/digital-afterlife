"""An upload that is sent again because its answer got lost, even if the vault died in between."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import func, select, update

from afterlife.vault.archive import OtherAttempt
from afterlife.vault.db import Attempt, Reservation, Version, stamp
from test_api import Api
from test_storing_and_deleting import another_vault

DATA = b"sent more than once " * 50


def count(world, table=Version):
    with world.vault.db.read() as session:
        return session.scalar(select(func.count()).select_from(table))


def ingest(world, user, attempt, data=DATA, asset_id=None, archive=None, **more):
    return (archive or world.vault.archive).ingest(user, world.submission(data, **more), asset_id, attempt)


def test_a_vault_that_dies_after_recording_an_upload_answers_the_retry(world, monkeypatch):
    """It had saved the file, and stopped before it told the nodes or the sender."""
    ada, archive = world.person(), world.vault.archive
    with monkeypatch.context() as patch:
        patch.setattr(archive, "_hand_out", lambda *_: (_ for _ in ()).throw(SystemError("power cut")))
        with pytest.raises(SystemError):
            ingest(world, ada, "one")
    world.open("vault")
    receipt = ingest(world, ada, "one")
    assert receipt.number == 1 and receipt.recorded and count(world) == 1
    assert world.read(ada, receipt.id) == DATA
    assert all(node.inventory("manifests") for node in world.vault.nodes), "the retry finished the job"
    assert ingest(world, ada, "one") == receipt


def test_a_new_version_sent_again_is_not_called_identical(world):
    ada = world.person()
    asset_id, _ = world.add(ada, b"first")
    receipt = ingest(world, ada, "two", asset_id=asset_id)
    world.open("vault")
    assert ingest(world, ada, "two", asset_id=asset_id) == receipt
    assert receipt.number == 2 and count(world) == 2


def test_a_key_stands_for_one_upload_by_one_person(world):
    ada, ben = world.person("Ada"), world.person("Ben")
    asset_id, _ = world.add(ada, b"first")
    ingest(world, ada, "one", title="Letters")
    for other in (
        {"data": b"something else"},
        {"title": "Papers"},
        {"title": "Letters", "filename": "other.txt"},
        {"title": "Letters", "asset_id": asset_id},
    ):
        with pytest.raises(OtherAttempt, match="already used"):
            ingest(world, ada, "one", **({"title": "Letters"} | other))
    assert count(world) == 2
    ingest(world, ben, "one", title="Letters")
    assert count(world) == 3


def test_the_first_of_two_attempts_at_once_decides(world, monkeypatch):
    """The sender gave up on a slow vault and asked another. Both have the file by now."""
    ada, other = world.person(), another_vault(world)
    other._objects._active = world.vault.objects._active
    real, overtaking = world.vault.objects.commit, []

    def late(session, stored):
        return real(session, stored)

    original = world.vault.objects._store

    def slow(*args):
        stored = original(*args)
        if not overtaking:
            overtaking.append(None)
            overtaking[0] = ingest(world, ada, "one", archive=other)
        return stored

    monkeypatch.setattr(world.vault.objects, "_store", slow)
    monkeypatch.setattr(world.vault.objects, "commit", late)
    receipt = ingest(world, ada, "one")
    assert receipt == overtaking[0] and count(world) == 1
    world.vault.monitor.tick(check_everything=True)
    assert world.read(ada, receipt.id) == DATA
    assert count(world, Reservation) == 0 and world.states(receipt.id) == {"intact"}


def test_sending_something_again_does_not_undo_its_withdrawal(world):
    ada = world.person()
    receipt = ingest(world, ada, "one")
    world.vault.archive.withdraw(ada, receipt.id)
    assert ingest(world, ada, "one")[:2] == receipt[:2]
    with world.vault.db.read() as session:
        assert session.get(Version, (receipt.id, 1)).object_id is None
    assert count(world) == 1


def test_attempts_are_forgotten_after_a_week(world):
    ada = world.person()
    ingest(world, ada, "one")
    world.vault.monitor.tick()
    assert count(world, Attempt) == 1
    with world.vault.db.write() as session:
        session.execute(update(Attempt).values(at=stamp(datetime.now(UTC) - timedelta(days=8))))
    world.vault.monitor.tick()
    assert count(world, Attempt) == 0


def test_the_api_refuses_a_key_that_was_used_for_something_else(world):
    api = Api(world)
    ada = api.person("Ada")
    again = {"headers": {"idempotency-key": "one"}}
    first = ada.post("/api/assets", files={"file": ("a.txt", b"x")}, **again)
    assert ada.post("/api/assets", files={"file": ("a.txt", b"x")}, **again).json() == first.json()
    other = ada.post("/api/assets", files={"file": ("a.txt", b"y")}, **again)
    assert other.status_code == 422 and "different upload" in other.json()["detail"]
    assert ada.get("/api/assets").json()["total"] == 1
