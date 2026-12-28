"""A storage node without a disk. It keeps the same promises, also when several programs are the same node."""

from __future__ import annotations

import hashlib
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, func, select, update

from afterlife.core import merkle
from afterlife.core.checkpoint import SIGNATURE, Checkpoint, Signer
from afterlife.node.app import NodeSettings, create_node
from afterlife.node.table import ENTRY, FILE, NODE, TableWitness, connect
from afterlife.node.witness import Gap, Refused
from conftest import POSTGRES, drop_database, new_database

pytestmark = pytest.mark.skipif(not POSTGRES, reason="needs a PostgreSQL server")

SECRET = "a-test-secret-that-is-long-enough"
DATA = b"the bytes that must survive" * 50
SHA = hashlib.sha256(DATA).hexdigest()
BLOB = f"/store/blobs/{SHA}"


@pytest.fixture
def url():
    url = new_database()
    yield url
    drop_database(url)


@pytest.fixture
def start(url, tmp_path):
    """Each call is another program with memory and connections of its own."""
    engines = []

    def start(name="north", **settings):
        engines.append(connect(url))
        settings = NodeSettings(name=name, secret=SECRET, data=tmp_path, database_url=url, **settings)
        node = create_node(settings, engines[-1])
        return TestClient(node, headers={"authorization": f"Bearer {SECRET}"})

    yield start
    for engine in engines:
        engine.dispose()


def test_what_one_program_stored_another_has(start, tmp_path):
    one, other = start(), start()
    assert one.put(BLOB, content=DATA).status_code == 201
    assert other.get(BLOB).content == DATA
    again = other.put(BLOB, content=DATA)
    assert (again.status_code, again.json()["stored"]) == (200, False)
    assert start().get("/inventory/blobs").json() == {"sha256": [SHA]}
    assert list(tmp_path.iterdir()) == [], "nothing is on the disk"


def test_two_nodes_in_one_database_share_nothing(start):
    north, south = start("north"), start("south")
    north.put(BLOB, content=DATA)
    assert south.get(BLOB).status_code == 404
    keys = {node.get("/health").json()["verifier"] for node in (north, south)}
    assert len(keys) == 2


def test_health_says_what_is_used_and_how_much_room_there_is(start):
    node = start(database_room=100 << 20)
    node.put(BLOB, content=DATA)
    said = node.get("/health").json()
    assert (said["blobs"], said["bytes"], said["disk_total"]) == (1, len(DATA), 100 << 20)
    assert 0 < said["disk_free"] < 100 << 20
    assert start(database_room=1).get("/health").json()["disk_free"] == 0


def test_a_full_database_refuses_files_and_still_takes_the_history(start):
    node = start(database_room=1)
    refused = node.put(BLOB, content=DATA)
    assert refused.status_code == 507 and "no room" in refused.json()["detail"]
    assert node.put(f"/store/manifests/{SHA}", content=DATA).status_code == 201


def test_wrong_bytes_and_wrong_names_are_refused(start):
    node = start()
    assert node.put(BLOB, content=DATA + b"!").status_code == 422
    assert node.get(BLOB).status_code == 404
    assert node.put(f"/store/blobs/{'A' * 64}", content=b"x").status_code == 422
    assert start(max_blob=10).put(BLOB, content=DATA).status_code == 413


def test_damage_is_noticed_by_every_program_and_repaired_by_storing_again(start):
    one, other = start(faults=True), start(faults=True)
    one.put(BLOB, content=DATA)
    one.post("/faults", json={"action": "corrupt", "sha256": SHA})
    assert other.post(f"{BLOB}/audit").json()["outcome"] == "corrupt"
    assert other.put(BLOB, content=DATA).json()["stored"] is True
    assert one.post(f"{BLOB}/audit").json()["outcome"] == "intact"


def test_a_deletion_decided_before_another_program_stored_the_file_again_is_refused(start):
    one, other = start(), start()
    one.put(BLOB, content=DATA)
    tag = one.get(f"{BLOB}/tag").json()["tag"]
    other.put(BLOB, content=DATA)
    assert one.delete(BLOB, headers={"if-match": f'"{tag}"'}).status_code == 412
    newest = other.get(BLOB).headers["etag"]
    assert one.delete(BLOB, headers={"if-match": newest}).json() == {"deleted": True}
    assert other.get(BLOB).status_code == 404
    assert one.delete(BLOB).json() == {"deleted": False}


def test_a_tag_read_before_a_file_came_does_not_delete_it(start):
    node = start()
    tag = node.get(f"{BLOB}/tag").json()["tag"]
    node.put(BLOB, content=DATA)
    assert node.delete(BLOB, headers={"if-match": f'"{tag}"'}).status_code == 412


def test_the_same_file_stored_by_many_at_once_is_there_once(start):
    programs = [start() for _ in range(3)]
    with ThreadPoolExecutor(6) as pool:
        answers = list(pool.map(lambda n: programs[n % 3].put(BLOB, content=DATA).status_code, range(12)))
    assert set(answers) <= {200, 201}
    assert programs[0].get("/health").json()["blobs"] == 1


# --- the history ----------------------------------------------------------------------------------------


@pytest.fixture
def vault(tmp_path_factory):
    return Signer.load_or_create(tmp_path_factory.mktemp("vault") / "key.pem", "vault.test", SIGNATURE)


def entries(count, start=0):
    return [f'{{"n":{n}}}'.encode() for n in range(start, count)]


def head(vault, said):
    root = merkle.root([merkle.leaf_hash(entry) for entry in said])
    return vault.sign(Checkpoint(origin="vault.test", size=len(said), root=root)).text()


def extend(witness, vault, said, start):
    return witness.extend(head(vault, said), str(vault.verifier), start, said[start:])


@pytest.fixture
def witness(url):
    engines = []

    def start():
        engines.append(connect(url))
        return TableWitness(engines[-1], "north")

    yield start
    for engine in engines:
        engine.dispose()


def test_programs_take_turns_in_signing_one_history(witness, vault):
    one, other = witness(), witness()
    assert extend(one, vault, entries(3), 0)
    assert extend(other, vault, entries(5), 3)
    assert extend(one, vault, entries(9), 5)
    other.refresh()
    assert other.size == 9 and other.entries(0, 20) == [entry.decode() for entry in entries(9)]
    late = witness()
    assert late.size == 9 and late.checkpoint.size == 9
    assert str(one.signer.verifier) == str(late.signer.verifier)


def test_no_program_signs_a_history_that_contradicts_what_another_signed(witness, vault):
    one, other = witness(), witness()
    extend(one, vault, entries(4), 0)
    rewritten = [*entries(3), b'{"n":"changed"}', b'{"n":4}']
    with pytest.raises(Refused):
        extend(other, vault, rewritten, 0)
    with pytest.raises(Gap) as gap:
        extend(other, vault, entries(9), 7)
    assert gap.value.size == 4
    assert extend(other, vault, entries(5), 4)


def test_another_vault_is_refused_by_every_program(witness, vault, tmp_path):
    extend(witness(), vault, entries(2), 0)
    stranger = Signer.load_or_create(tmp_path / "other.pem", "vault.test", SIGNATURE)
    with pytest.raises(Refused, match="different vault key"):
        extend(witness(), stranger, entries(3), 2)


def test_many_who_extend_at_once_leave_one_history(witness, vault):
    programs = [witness() for _ in range(3)]

    def push(n):
        try:
            return bool(extend(programs[n % 3], vault, entries(4 + n), 0))
        except Gap:
            return False  # Someone else was further.

    with ThreadPoolExecutor(6) as pool:
        assert any(list(pool.map(push, range(9))))
    last = witness()
    assert last.entries(0, 99) == [entry.decode() for entry in entries(last.size)]
    assert last.checkpoint.size == last.size == 12 and not last.damaged


def test_a_history_that_was_changed_in_the_database_is_not_signed_until_it_is_whole(url, witness, vault):
    extend(witness(), vault, entries(6), 0)
    engine = connect(url)
    with engine.begin() as connection:
        connection.execute(update(ENTRY).where(ENTRY.c.seq == 2).values(body=b"other"))
    damaged = witness()
    assert damaged.damaged and damaged.size == 0
    with pytest.raises(Refused):
        extend(damaged, vault, [*entries(2), b"other", *entries(7, 3)], 0)
    assert extend(damaged, vault, entries(7), 0) and not damaged.damaged
    assert witness().size == 7
    engine.dispose()


def test_a_repair_by_another_program_is_noticed_and_not_undone(url, witness, vault):
    extend(witness(), vault, entries(6), 0)
    engine = connect(url)
    with engine.begin() as connection:
        connection.execute(update(ENTRY).where(ENTRY.c.seq == 2).values(body=b"other"))
    engine.dispose()
    late, other = witness(), witness()
    assert late.damaged and other.damaged
    assert extend(other, vault, entries(9), 0)
    with pytest.raises(Gap) as gap:
        extend(late, vault, entries(7), 0)
    assert gap.value.size == 9
    assert late.size == 9 and not late.damaged
    assert witness().size == 9


def test_what_failed_half_way_is_forgotten(url, witness, vault, monkeypatch):
    one = witness()
    extend(one, vault, entries(2), 0)
    with monkeypatch.context() as patch, pytest.raises(OSError):

        def fail(_checkpoint):
            raise OSError

        patch.setattr(one, "_sign_off", fail)
        extend(one, vault, entries(5), 2)
    engine = connect(url)
    with engine.connect() as connection:
        assert connection.scalar(select(func.count()).select_from(ENTRY)) == 2
    engine.dispose()
    assert extend(one, vault, entries(5), 2)


def test_tables_can_be_made_by_two_programs_at_once(url):
    with ThreadPoolExecutor(4) as pool:
        engines = list(pool.map(lambda _: connect(url), range(4)))
    with engines[0].begin() as connection:
        for table in (FILE, ENTRY, NODE):
            connection.execute(delete(table))
    for engine in engines:
        engine.dispose()
