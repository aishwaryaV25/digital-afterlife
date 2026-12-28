"""Several vaults on one catalogue, inside one process. Those in test_fleet.py die for real."""

from __future__ import annotations

import threading
import time
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy import func, select, text, update

from afterlife.only_one import AlreadyRunning
from afterlife.vault import db
from afterlife.vault.app import Topics, create_app
from afterlife.vault.config import NodeAddress, Settings
from afterlife.vault.db import (
    Fact,
    KitFile,
    Member,
    NodeState,
    Rebuild,
    Reservation,
    Unavailable,
    Version,
    now,
)
from afterlife.vault.kit import key_from, open_kit
from afterlife.vault.nodes import NodeClient, Nodes
from afterlife.vault.objects import Superseded
from afterlife.vault.service import Vault
from conftest import POLICIES, POSTGRES, SECRET

pytestmark = pytest.mark.skipif(not POSTGRES, reason="only PostgreSQL can be shared")


def until(check, seconds=20):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if found := check():
            return found
        time.sleep(0.05)
    raise AssertionError("this did not happen in time")


class Fleet:
    """Vaults that share the catalogue, the nodes and the key of a World."""

    def __init__(self, world):
        self.world, self.vaults = world, {}
        world.vault.close()
        world.vault = None

    def settings(self, name, **more):
        world = self.world
        chosen = {
            "data": world.root / name,
            "key_file": world.root / "vault/vault-key.pem",
            "database_url": world.database("vault"),
            "instance": name,
            "shared": True,
            "relocate_after_seconds": 3600,
            "tick_seconds": 3600,
            "policies": POLICIES,
        }
        nodes = [
            NodeAddress(name=n, url="http://node", zone=world.zones[n], secret=SECRET) for n in world.names
        ]
        return Settings(nodes=nodes, **(chosen | more))

    def open(self, name, *, start=False, signer=None, **more):
        world, headers = self.world, {"authorization": f"Bearer {SECRET}"}
        clients = [
            NodeClient(n, world.zones[n], TestClient(world.apps[n], headers=headers)) for n in world.names
        ]
        vault = Vault(self.settings(name, **more), nodes=Nodes(clients), signer=signer)
        self.vaults[name] = world.vault = vault
        if start:
            vault.members.stand()
        return vault

    def close(self, name):
        self.vaults.pop(name).close()

    def leaders(self):
        return [name for name, vault in self.vaults.items() if vault.members.leads]


@pytest.fixture
def fleet(world):
    fleet = Fleet(world)
    yield fleet
    for name in list(fleet.vaults):
        fleet.close(name)
    world.vault = None


def rows(vault, table, *where):
    with vault.db.read() as session:
        return session.scalar(select(func.count()).select_from(table).where(*where))


def break_connection(vault):
    """What a network that drops the connection does."""
    with vault.db.engine.begin() as connection:
        connection.execute(text("SELECT pg_terminate_backend(:pid)"), {"pid": vault.db._holder})


def test_making_the_tables_may_take_longer_than_a_connection_may_be_silent(fleet, monkeypatch):
    """As it does the first time, with a database that is far away."""
    monkeypatch.setattr(db, "SILENT_HOLDER", "1s")
    migrate = db.Database.migrate

    def slowly(self):
        migrate(self)
        time.sleep(2)

    monkeypatch.setattr(db.Database, "migrate", slowly)
    vault = fleet.open("one")
    assert vault.db.ready()
    vault.people.add("Ada", "admin")


# --- writing together -----------------------------------------------------------------------------------


def test_vaults_that_write_at_once_keep_one_history(fleet, world):
    vaults = [fleet.open(name) for name in ("one", "two", "three")]
    ada, recorded = world.person(), []
    vaults[0].monitor.poll_nodes()

    def upload(number):
        vault = vaults[number % 3]
        # Every third has the same content, so that they also meet there.
        data = b"shared by all" if number % 3 == number // 10 else b"only once %d" % number
        path = world.root / f"upload-{number}"
        path.write_bytes(data)
        submission = world.submission(data, f"{number}.txt", title=f"File {number}")
        receipt = vault.archive.ingest(ada, submission)
        recorded.append(receipt.recorded)
        return receipt.id, data

    with ThreadPoolExecutor(9) as pool:
        kept = list(pool.map(upload, range(30)))
    assert len({asset_id for asset_id, _ in kept}) == 30
    assert recorded.count(True) == 30, "another vault's signatures count as well"
    for (asset_id, data), vault in zip(kept, vaults * 10, strict=True):
        world.vault = vault
        assert world.read(ada, asset_id) == data
    for vault in vaults:
        vault.ledger.publish()
    report = vaults[0].ledger.recheck()
    assert report["chain_intact"] and report["matches_witnesses"] and len(report["nodes"]) == 5
    assert {node["verdict"] for node in report["nodes"]} == {"agrees"}
    assert not rows(vaults[0], NodeState, NodeState.complaint.is_not(None)), "a race is not tampering"
    assert rows(vaults[0], Reservation) == 0
    assert [vault.ledger.head().root for vault in vaults] == [vaults[0].ledger.head().root] * 3


def test_one_vault_waits_while_another_writes(fleet, world):
    one, two = fleet.open("one"), fleet.open("two")
    order, inside = [], threading.Event()

    def write():
        inside.wait(10)
        with two.db.write():
            order.append("two")

    waiting = threading.Thread(target=write)
    waiting.start()
    with one.db.write():
        inside.set()
        time.sleep(0.5)
        order.append("one")
    waiting.join(10)
    assert order == ["one", "two"]


def test_an_honest_but_older_offer_is_not_called_tampering(fleet, world):
    one, two = fleet.open("one"), fleet.open("two")
    world.person("Ada")
    one.ledger.publish()
    stale = one.ledger.size()
    world.person("Ben")
    two.ledger.publish()
    answer = one.ledger._offer(one.nodes["node-1"], stale - 1, stale)
    one.ledger._record("node-1", stale, answer)
    assert rows(one, NodeState, NodeState.complaint.is_not(None)) == 0
    with one.db.read() as session:
        assert session.get(NodeState, "node-1").witnessed == two.ledger.size()


def test_what_another_vault_had_signed_counts_as_recorded(fleet, world, monkeypatch):
    """While one offers the history, another adds to it and has all of it signed first."""
    one, two = fleet.open("one"), fleet.open("two")
    one.monitor.poll_nodes()
    world.person("Ada")
    turn, overtaken, real = threading.Lock(), [], one.ledger._offer

    def late(*args):
        with turn:
            if not overtaken:
                overtaken.append(world.person("Ben"))
                assert two.ledger.publish()
        return real(*args)

    monkeypatch.setattr(one.ledger, "_offer", late)
    assert one.ledger.publish()
    assert overtaken and rows(one, NodeState, NodeState.complaint.is_not(None)) == 0


def test_a_catalogue_that_lost_entries_is_still_noticed(fleet, world):
    one = fleet.open("one")
    ahead = type(one.ledger._offer(one.nodes["node-1"], 0, 1))
    one.ledger._record("node-1", one.ledger.size(), ahead(one.ledger.size() + 5))
    with one.db.read() as session:
        assert "longer history" in session.get(NodeState, "node-1").complaint


def test_a_late_answer_about_a_nodes_history_does_not_set_it_back(fleet, world, monkeypatch):
    one, two = fleet.open("one"), fleet.open("two")
    node, published = one.nodes["node-1"], []
    real = node.health

    def slow():
        answer = real()
        if not published:
            published.append(world.person("Ada"))
            two.ledger.publish()
        return answer

    monkeypatch.setattr(node, "health", slow)
    one.monitor.poll_nodes()
    with one.db.read() as session:
        assert session.get(NodeState, "node-1").witnessed == two.ledger.size()


# --- who leads ------------------------------------------------------------------------------------------


def test_one_leads_and_another_takes_over(fleet):
    for name in ("one", "two", "three"):
        fleet.open(name, start=True)
    (first,) = until(fleet.leaders)
    time.sleep(1.5)
    assert fleet.leaders() == [first]
    anyone = next(vault for name, vault in fleet.vaults.items() if name != first)
    assert [member["name"] for member in anyone.members.listing() if member["leads"]] == [first]
    fleet.close(first)
    (second,) = until(fleet.leaders)
    assert second != first
    until(lambda: [m["name"] for m in anyone.members.listing() if m["leads"]] == [second])
    assert len(anyone.members.listing()) == 2, "it signed off"


def test_a_command_never_leads(fleet):
    fleet.open("command")
    time.sleep(1.5)
    assert fleet.leaders() == []


def test_only_the_leader_does_the_rounds_and_all_see_the_result(fleet, monkeypatch):
    rounds = []
    for name in ("one", "two"):
        vault = fleet.open(name, tick_seconds=0.2)
        real = vault.monitor.tick
        monkeypatch.setattr(vault.monitor, "tick", lambda real=real, name=name: rounds.append(name) or real())
        vault.start()
    until(lambda: len(rounds) > 3)
    assert set(rounds) == set(fleet.leaders()) and len(set(rounds)) == 1
    until(lambda: all(vault.monitor.last_round() for vault in fleet.vaults.values()))


def test_a_change_at_one_vault_wakes_the_one_that_leads(fleet, monkeypatch):
    for name in ("one", "two"):
        fleet.open(name, start=True)
    (leader,) = until(fleet.leaders)
    other = next(name for name in fleet.vaults if name != leader)
    lead = fleet.vaults[leader]
    time.sleep(1)
    lead.monitor._wake.clear()
    lead.kits._wake.clear()
    fleet.vaults[other].monitor.nudge()
    fleet.vaults[other].kits.nudge()
    until(lambda: lead.monitor._wake.is_set() and lead.kits._wake.is_set(), 5)
    assert not fleet.vaults[other].monitor._wake.is_set()


def test_a_vault_that_loses_its_connection_comes_back(fleet, world):
    one, two = fleet.open("one", start=True), fleet.open("two", start=True)
    until(fleet.leaders)
    heard = []
    one.members.listeners.append(heard.append)
    break_connection(one)

    def writes():
        try:
            with one.db.write():
                return True
        except AlreadyRunning:
            return False

    until(writes)
    until(lambda: "hello" in heard), "whatever was said in between was missed"
    assert len(fleet.leaders()) == 1 or until(lambda: len(fleet.leaders()) == 1)
    two.members.tell("assets")
    until(lambda: "assets" in heard)


# --- who may join ---------------------------------------------------------------------------------------


def test_vaults_that_share_and_one_that_does_not_refuse_each_other(fleet, world):
    fleet.open("one")
    with pytest.raises(AlreadyRunning, match="another vault"):
        fleet.open("alone", shared=False)
    fleet.close("one")
    fleet.open("alone", shared=False)
    with pytest.raises(AlreadyRunning, match="does not share"):
        fleet.open("two")


def test_sqlite_cannot_be_shared(fleet):
    with pytest.raises(ValidationError, match="only vaults that use PostgreSQL"):
        fleet.settings("one", database_url="")


def test_all_sign_with_the_same_key_or_do_not_start(fleet, world):
    fleet.open("one")
    with pytest.raises(Unavailable, match="has a signing key already"):
        fleet.open("two", key_file=world.root / "elsewhere/vault-key.pem")
    assert not (world.root / "elsewhere/vault-key.pem").exists(), "it did not make one of its own"
    from afterlife.core.checkpoint import SIGNATURE, Signer

    other = Signer.load_or_create(world.root / "other/vault-key.pem", "vault.afterlife.local", SIGNATURE)
    with pytest.raises(Unavailable, match="is not the key"):
        fleet.open("three", signer=other)
    fleet.open("two")


def test_vaults_that_start_together_on_nothing_agree(tmp_path, fleet, world):
    """One makes the tables and the key. The others find both."""
    from conftest import drop_database, new_database

    url, key = new_database(), tmp_path / "keys/vault-key.pem"
    try:
        with ThreadPoolExecutor(3) as pool:
            fresh = list(pool.map(lambda n: Vault(fleet.settings(n, database_url=url, key_file=key)), "abc"))
        assert len({str(vault.ledger.signer.verifier) for vault in fresh}) == 1
        assert len(fresh[0].members.listing()) == 3
        for vault in fresh:
            vault.close()
    finally:
        drop_database(url)


# --- one that is gone -----------------------------------------------------------------------------------


def reserve(vault, job="job-1", node="node-1"):
    with vault.db.write() as session:
        session.add(
            Reservation(job=job, node=node, sha256="ab" * 32, object_id="none", vault=vault.members.id)
        )


def test_work_of_a_living_vault_is_left_alone_and_that_of_a_dead_one_is_not(fleet):
    one, two = fleet.open("one"), fleet.open("two")
    one.objects._active.add("job-1")
    reserve(one)
    two.objects.discard_abandoned()
    assert rows(two, Reservation) == 1
    with two.db.write() as session:
        session.execute(Member.__table__.delete().where(Member.id == one.members.id))
    two.objects.discard_abandoned()
    assert rows(two, Reservation) == 0


def test_a_silent_vault_is_taken_off_the_list_and_may_come_back(fleet, monkeypatch):
    one, two = fleet.open("one"), fleet.open("two")
    two.members.bury()
    assert len(two.members.listing()) == 2
    with two.db.write() as session:
        session.execute(
            update(Member).where(Member.id == one.members.id).values(seen_at="2020-01-01T00:00:00.000Z")
        )
    two.members.bury()
    assert [member["name"] for member in two.members.listing()] == ["two"]
    one.members._seen = 0.0
    until(lambda: len(two.members.listing()) == 2)


def test_an_upload_by_a_vault_that_is_taken_for_dead_is_never_falsely_acknowledged(fleet, world, monkeypatch):
    one, two = fleet.open("one"), fleet.open("two")
    world.vault = one
    ada = world.person()
    real, times = one.objects._store, []

    def slow(*args):
        stored = real(*args)
        times.append(stored)
        with two.db.write() as session:
            session.execute(Member.__table__.delete().where(Member.id == one.members.id))
        two.objects.discard_abandoned()
        two.objects.process_deletions()
        return stored

    monkeypatch.setattr(one.objects, "_store", slow)
    monkeypatch.setattr(one.members, "_seen", time.monotonic() + 3600)  # It does not notice either.
    with pytest.raises(Superseded):
        world.add(ada, b"too slow")
    assert len(times) == 2, "it tried once more"
    assert rows(two, Version) == 0 and rows(two, Reservation) == 0
    monkeypatch.setattr(one.objects, "_store", real)
    asset_id, _ = world.add(ada, b"too slow")
    assert world.read(ada, asset_id) == b"too slow"


def test_a_rebuild_belongs_to_the_vault_that_runs_it(fleet, world):
    one, two = fleet.open("one"), fleet.open("two")
    world.vault = one
    ada = world.person()
    asset_id, _ = world.add(ada)
    with one.db.write() as session:
        session.add(
            Rebuild(
                asset_id=asset_id,
                number=1,
                requested_by=ada.id,
                runner="venv",
                state="running",
                started_at=now(),
                vault=one.members.id,
            )
        )
    two.rebuilds.work()
    assert rows(two, Rebuild, Rebuild.state == "running") == 1
    fleet.close("one")
    two.rebuilds.work()
    assert rows(two, Rebuild, Rebuild.state == "interrupted") == 1


def test_a_rebuild_waits_for_a_vault_that_can_run_it(fleet, world):
    vault = fleet.open("one")
    ada = world.person()
    asset_id, _ = world.add(ada)
    with vault.db.write() as session:
        session.add(Rebuild(asset_id=asset_id, number=1, requested_by=ada.id, runner="docker"))
    assert not vault.rebuilds.work()
    assert rows(vault, Rebuild, Rebuild.state == "queued") == 1


# --- browsers and balancers -----------------------------------------------------------------------------


def test_a_browser_hears_what_happens_at_the_other_vaults(fleet):
    heard = {}
    for name in ("one", "two"):
        topics = Topics()
        create_app(fleet.open(name), topics)
        heard[name] = (topics, [])
        real = topics.deliver
        topics.deliver = lambda topic, real=real, name=name: (heard[name][1].append(topic), real(topic))
        # The app was wired before this test listened in.
        fleet.vaults[name].members.listeners.append(heard[name][1].append)
    heard["one"][0].announce("assets")
    until(lambda: "assets" in heard["two"][1])
    time.sleep(1.2)
    assert heard["one"][1].count("assets") == 1, "nobody hears their own echo"


def test_a_balancer_learns_who_is_ready(fleet):
    vault = fleet.open("one")
    client = TestClient(create_app(vault, Topics()), raise_server_exceptions=False)
    admin = {"authorization": f"Bearer {vault.people.add('Ada', 'admin')[1]}"}
    assert client.get("/readyz").status_code == 200
    vault.leaving.set()
    assert client.get("/readyz").status_code == 503
    assert client.get("/healthz").status_code == 200, "it still works, and finishes what it began"
    vault.leaving.clear()
    vault.db._disowned = True
    assert client.get("/readyz").status_code == 503
    answer = client.post("/api/people", json={"name": "Ben", "role": "reader"}, headers=admin)
    assert answer.status_code == 503 and answer.headers["retry-after"] == "2"
    vault.db._disowned = False


def test_one_slow_writer_is_not_held_against_every_vault(fleet):
    """Or a balancer would find none of them ready, and turn away people who only want to read."""
    one, two = fleet.open("one"), fleet.open("two")
    client = TestClient(create_app(two, Topics()))
    with one.db.write():
        began = time.monotonic()
        assert client.get("/readyz").status_code == 200
        assert time.monotonic() - began < 2


def test_the_console_learns_which_vaults_there_are(fleet, world):
    vault = fleet.open("one")
    fleet.open("two")
    _, key = vault.people.add("Ada", "reader")
    client = TestClient(create_app(vault, Topics()), headers={"authorization": f"Bearer {key}"})
    found = client.get("/api/vaults").json()
    assert [(one["name"], one["here"], one["answering"]) for one in found] == [
        ("one", True, True),
        ("two", False, True),
    ]


# --- recovery kits --------------------------------------------------------------------------------------


def test_a_recovery_key_made_at_one_vault_is_known_to_all(fleet, world):
    one, two = fleet.open("one"), fleet.open("two")
    world.person("Ada", "admin")
    one.monitor.poll_nodes()
    secret = one.kits.new_key()
    recipient = key_from(secret).recipient
    assert two.kits.status()["waiting"] == recipient
    assert two.kits.confirm_key(recipient)
    for vault in (one, two):
        status = vault.kits.status()
        assert status["recipient"] == recipient and status["waiting"] is None and status["enough"]
        kit = open_kit(vault.kits.newest().read_bytes(), secret)
        assert [person["name"] for person in kit["people"]] == ["Ada"]
    world.person("Ben")
    two.kits.keep()
    assert len(open_kit(one.kits.newest().read_bytes(), secret)["people"]) == 2


def test_whoever_reads_the_catalogue_cannot_make_a_kit(fleet, world):
    vault = fleet.open("one")
    recipient = key_from(vault.kits.new_key()).recipient
    with vault.db.read() as session:
        kept = session.get(Fact, "recovery").body
    assert recipient not in kept and vault.kits.status()["waiting"] == recipient
    with vault.db.write() as session:
        session.get(Fact, "recovery").body = kept[:-8] + "AAAAAAA="
    assert vault.kits.status()["waiting"] is None, "one that was changed counts for nothing"


def test_two_vaults_that_hand_out_kits_at_once_leave_the_newest(fleet, world):
    vaults = [fleet.open("one"), fleet.open("two")]
    world.person("Ada", "admin")
    vaults[0].monitor.poll_nodes()
    secret = vaults[0].kits.new_key()
    vaults[0].kits.confirm_key(key_from(secret).recipient)
    for number in range(4):
        world.person(f"Person {number}")
        with ThreadPoolExecutor(2) as pool:
            list(pool.map(lambda vault: vault.kits.keep(), vaults))
        newest = vaults[0].kits.newest()
        assert newest.name == vaults[1].kits.newest().name
        assert len(open_kit(newest.read_bytes(), secret)["people"]) == number + 2
        assert vaults[0].kits.status()["enough"]
        import hashlib

        digest = hashlib.sha256(newest.read_bytes()).hexdigest()
        assert sum(digest in node.inventory("kits") for node in vaults[0].nodes) == 5


def test_a_single_vault_that_starts_to_share_keeps_its_recovery_key(world):
    """Its key was in its folder until now."""
    person = world.person("Ada", "admin")
    world.vault.monitor.poll_nodes()
    secret = world.vault.kits.new_key(person.id)
    recipient = key_from(secret).recipient
    world.vault.kits.confirm_key(recipient)
    fleet = Fleet(world)
    try:
        two = fleet.open("two")
        assert two.kits.status()["recipient"] is None, "it has no way of knowing yet"
        fleet.open("vault")
        assert two.kits.status()["recipient"] == recipient
        two.kits.keep()
        assert open_kit(two.kits.newest().read_bytes(), secret) and rows(two, KitFile) >= 1
    finally:
        for name in list(fleet.vaults):
            fleet.close(name)
        world.vault = None
