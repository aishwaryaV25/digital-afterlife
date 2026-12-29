"""The promises the vault makes, each tested by breaking something."""

from __future__ import annotations

import hashlib
import random
import sqlite3
import threading
from concurrent.futures import ThreadPoolExecutor

import pytest
from sqlalchemy import select, update
from sqlalchemy.exc import DatabaseError

from afterlife.core import canonical, merkle
from afterlife.core.checkpoint import Verifier
from afterlife.only_one import AlreadyRunning, OnlyOne
from afterlife.vault.archive import NotFound, Rejected, clean_filename, health
from afterlife.vault.db import Deletion, Event, Fragment, NodeState, Object, Version
from afterlife.vault.objects import ChangedOnTheWay, NotEnoughNodes, Unrecoverable
from afterlife.vault.resurrect import CannotResurrect, resurrect

DATA = random.Random(11).randbytes(40_000)
EVERY_POLICY = ["copies-3", "copies-5", "coded-3-5"]


# --- preserving and reading -------------------------------------------------------------------------


@pytest.mark.parametrize("policy", EVERY_POLICY)
@pytest.mark.parametrize("size", [1, 2, 3, 40_000, 3 * (1 << 20) + 7])
def test_what_goes_in_comes_out(world, policy, size):
    data = random.Random(size).randbytes(size)
    ada = world.person()
    asset_id, _ = world.add(ada, data, policy_id=policy)
    assert world.read(ada, asset_id) == data


@pytest.mark.parametrize("policy", EVERY_POLICY)
@pytest.mark.parametrize("seed", [1, 2, 3])
def test_reads_survive_exactly_the_losses_the_policy_promises(world, policy, seed):
    ada = world.person()
    asset_id, _ = world.add(ada, DATA, policy_id=policy)
    fragments = world.fragments(asset_id)
    tolerates = world.vault.settings.option(policy).policy.tolerates
    random.Random(seed).shuffle(fragments)
    for step, (_, node, sha256, _) in enumerate(fragments[:tolerates]):
        # A different kind of loss each time, including bytes that are silently wrong.
        world.fault(node, ["corrupt", "delete", "offline"][(step + seed) % 3], sha256)
        assert world.read(ada, asset_id) == DATA
    _, node, sha256, _ = fragments[tolerates]
    world.fault(node, "corrupt", sha256)
    with pytest.raises(Unrecoverable):
        world.read(ada, asset_id)


@pytest.mark.parametrize("policy", EVERY_POLICY)
@pytest.mark.parametrize("damage", ["one bit", "cut short", "emptied"])
def test_an_upload_that_went_bad_on_this_server_is_refused_not_stored(world, policy, damage):
    """It was hashed on its way in. The disk it waited on may have changed it since."""
    ada, submission = world.person(), world.submission(DATA, policy_id=policy)
    changed = {"one bit": bytes([DATA[0] ^ 1]) + DATA[1:], "cut short": DATA[:-9], "emptied": b""}[damage]
    submission.path.write_bytes(changed)
    with pytest.raises(ChangedOnTheWay):
        world.vault.archive.ingest(ada, submission)
    with world.vault.db.read() as session:
        assert session.scalars(select(Version)).all() == []

    submission.path.write_bytes(DATA)
    assert world.read(ada, world.vault.archive.ingest(ada, submission).id) == DATA


def test_copies_go_to_different_zones(world):
    ada = world.person()
    for seed in range(12):
        asset_id, _ = world.add(ada, random.Random(seed).randbytes(50))
        zones = {world.zones[node] for _, node, _, _ in world.fragments(asset_id)}
        assert zones == {"a", "b", "c"}


def test_a_revision_never_replaces_what_came_before(world):
    ada = world.person()
    asset_id, first = world.add(ada, b"draft one")
    assert world.add(ada, b"draft two", asset_id=asset_id) == (asset_id, 2)
    assert (world.read(ada, asset_id, first), world.read(ada, asset_id, 2)) == (b"draft one", b"draft two")
    with world.vault.db.read() as session:
        second = session.get(Version, (asset_id, 2))
        previous = canonical.decode(second.manifest)["version"]["previous_manifest_sha256"]
        assert previous == session.get(Version, (asset_id, 1)).manifest_sha256
    with pytest.raises(Rejected, match="identical"):
        world.add(ada, b"draft two", asset_id=asset_id)


def test_manifest_matches_the_ledger_and_every_node_has_it(world):
    ada = world.person()
    asset_id, _ = world.add(ada, DATA, "data.bin", title="Field recording", source="Shore station 4")
    entry = world.events("version.added")[-1]
    with world.vault.db.read() as session:
        version = session.get(Version, (asset_id, 1))
    digest = hashlib.sha256(version.manifest).hexdigest()
    assert digest == version.manifest_sha256 == entry["data"]["manifest_sha256"]
    manifest = canonical.decode(version.manifest)
    sha256 = hashlib.sha256(DATA).hexdigest()
    assert manifest["file"] == {"name": "data.bin", "size": len(DATA), "sha256": sha256}
    assert manifest["provenance"]["source"] == "Shore station 4"
    assert all(digest in node.inventory("manifests") for node in world.vault.nodes)


def test_submissions_are_checked(world):
    ada = world.person()
    with pytest.raises(Rejected, match="empty"):
        world.add(ada, b"")
    with pytest.raises(Rejected, match="changed on its way"):
        world.add(ada, DATA, declared_sha256="0" * 64)
    with pytest.raises(Rejected, match="not a SHA-256"):
        world.add(ada, DATA, declared_sha256="md5:abc")
    world.vault.settings.max_upload = 10
    with pytest.raises(Rejected, match="limit"):
        world.add(ada, DATA)


@pytest.mark.parametrize(
    ("given", "kept"),
    [
        ("../../etc/passwd", "passwd"),
        ("C:\\Users\\me\\thesis.pdf", "thesis.pdf"),
        ("line\r\nbreak.txt", "linebreak.txt"),
        ("invoice\u202efdp.exe", "invoicefdp.exe"),
        ("  résumé.doc ", "résumé.doc"),
        ("a" * 300 + ".tiff", "a" * 250 + ".tiff"),
    ],
)
def test_filenames_are_kept_but_made_harmless(given, kept):
    assert clean_filename(given) == kept


def test_nothing_is_acknowledged_without_enough_nodes(world):
    ada = world.person()
    for node in world.names[:4]:
        world.fault(node, "offline")
    world.vault.monitor.poll_nodes()
    with pytest.raises(NotEnoughNodes):
        world.add(ada, DATA)
    assert world.vault.archive.search(ada)[1] == 0
    assert not world.events("version.added")


def test_a_write_with_one_node_down_is_completed_later(world):
    ada = world.person()
    world.fault("node-5", "offline")
    world.vault.monitor.poll_nodes()
    asset_id, _ = world.add(ada, DATA, policy_id="copies-5")
    assert sorted(state for *_, state in world.fragments(asset_id)) == ["intact"] * 4 + ["missing"]
    world.fault("node-5", "online")
    world.vault.monitor.tick()
    assert world.states(asset_id) == {"intact"}


# --- damage and repair ------------------------------------------------------------------------------


@pytest.mark.parametrize("policy", EVERY_POLICY)
@pytest.mark.parametrize(("action", "found"), [("corrupt", "corrupt"), ("delete", "missing")])
def test_damage_is_found_repaired_and_recorded(world, policy, action, found):
    ada = world.person()
    asset_id, _ = world.add(ada, DATA, policy_id=policy)
    _, node, sha256, _ = world.fragments(asset_id)[-1]
    world.fault(node, action, sha256)
    outcome = world.vault.monitor.tick(check_everything=True)
    assert (outcome["damaged"], outcome["repaired"]) == (1, 1)
    assert hashlib.sha256(world.blob(node, sha256).read_bytes()).hexdigest() == sha256

    damaged, repaired = (
        world.events("fragment.damaged")[-1]["data"],
        world.events("fragment.repaired")[-1]["data"],
    )
    assert damaged["node"] == repaired["node"] == node
    assert damaged["found"] == repaired["was"] == found
    assert node not in repaired["sources"] and repaired["duration_ms"] >= 0


def test_reading_past_a_bad_copy_marks_it_for_repair(world):
    ada = world.person()
    asset_id, _ = world.add(ada, DATA)
    position, node, sha256, _ = world.fragments(asset_id)[0]
    world.fault(node, "corrupt", sha256)
    assert world.read(ada, asset_id) == DATA
    assert world.fragments(asset_id)[position][3] == "corrupt"


def test_the_vault_checks_bytes_itself_when_asked(world):
    ada = world.person()
    asset_id, _ = world.add(ada, DATA)
    fragments = world.fragments(asset_id)
    world.fault(fragments[0][1], "corrupt", fragments[0][2])
    world.fault(fragments[1][1], "delete", fragments[1][2])
    world.fault(fragments[2][1], "offline")
    findings = world.vault.objects.verify(world.object_id(asset_id))
    assert [finding.outcome for finding in findings] == ["corrupt", "missing", "unreachable"]
    assert findings[0].actual not in (None, findings[0].expected)


def test_an_outage_is_not_mistaken_for_damage(world):
    ada = world.person()
    asset_id, _ = world.add(ada, DATA)
    world.fault(world.fragments(asset_id)[0][1], "offline")
    world.vault.monitor.tick(check_everything=True)
    assert world.states(asset_id) == {"intact"}
    assert not world.events("fragment.damaged")
    with world.vault.db.read() as session:
        version = session.get(Version, (asset_id, 1))
        up = set(session.scalars(select(NodeState.name).where(NodeState.up)))
        assert health(version, up) == {"state": "weakened", "good": 2, "k": 1, "n": 3}


def test_copies_move_when_a_node_stays_away_and_the_old_one_is_cleaned_up(world):
    ada = world.person()
    world.open("vault", relocate_after_seconds=0)
    asset_id, _ = world.add(ada, DATA)
    _, lost, sha256, _ = world.fragments(asset_id)[0]
    world.fault(lost, "offline")
    world.vault.monitor.tick()
    homes = [node for _, node, _, _ in world.fragments(asset_id)]
    assert lost not in homes and len(set(homes)) == 3
    assert world.events("fragment.moved")[-1]["data"]["previous_node"] == lost
    assert world.blob(lost, sha256).exists()

    world.fault(lost, "online")
    world.vault.monitor.tick()
    assert not world.blob(lost, sha256).exists()
    assert world.read(ada, asset_id) == DATA


def test_copies_leave_a_node_that_is_taken_out_of_service(world):
    ada = world.person()
    asset_id, _ = world.add(ada, DATA)
    retired = world.fragments(asset_id)[0][1]
    world.open("vault", names=[name for name in world.names if name != retired])
    world.vault.monitor.tick()
    homes = {node for _, node, _, _ in world.fragments(asset_id)}
    assert retired not in homes and len(homes) == 3
    assert world.read(ada, asset_id) == DATA


def test_a_slow_check_cannot_condemn_the_copy_that_replaced_it(world):
    """An audit starts, a repair rewrites the fragment, and then the audit's stale verdict arrives."""
    ada = world.person()
    asset_id, _ = world.add(ada, DATA)
    position, node, sha256, _ = world.fragments(asset_id)[0]
    object_id = world.object_id(asset_id)
    stale = world.vault.objects._copies(object_id)[1][position]
    world.fault(node, "corrupt", sha256)
    world.vault.monitor.tick(check_everything=True)
    world.vault.objects._note(object_id, stale, "corrupt", "0" * 64, "node")
    assert world.fragments(asset_id)[position][3] == "intact"


def test_damage_beyond_the_policy_is_reported_not_papered_over(world):
    ada = world.person()
    asset_id, _ = world.add(ada, DATA)
    for _, node, sha256, _ in world.fragments(asset_id):
        world.fault(node, "corrupt", sha256)
    outcome = world.vault.monitor.tick(check_everything=True)
    assert (outcome["damaged"], outcome["repaired"], outcome["unrecoverable"]) == (3, 0, 1)
    with pytest.raises(Unrecoverable):
        world.read(ada, asset_id)
    # Adding the same file again brings every copy back.
    world.add(ada, DATA)
    assert world.read(ada, asset_id) == DATA
    assert world.events("fragment.repaired")[-1]["data"]["sources"] == ["upload"]


# --- identical content, withdrawal and races --------------------------------------------------------


def test_withdrawing_one_asset_leaves_its_twin_readable(world):
    ada, ben = world.person("Ada"), world.person("Ben")
    hers, _ = world.add(ada, DATA)
    his, _ = world.add(ben, DATA)
    # The same bytes under another policy use the same files on some of the same nodes.
    wide, _ = world.add(ben, DATA, policy_id="copies-5")
    world.vault.archive.withdraw(ada, hers)
    world.vault.monitor.tick(check_everything=True)
    assert world.read(ben, his) == world.read(ben, wide) == DATA
    world.vault.archive.withdraw(ben, wide)
    world.vault.monitor.tick(check_everything=True)
    assert world.read(ben, his) == DATA
    world.vault.archive.withdraw(ben, his)
    sha256 = hashlib.sha256(DATA).hexdigest()
    assert not any(world.blob(node, sha256).exists() for node in world.names)


def test_withdrawal_reaches_a_node_that_was_away(world):
    ada = world.person()
    asset_id, _ = world.add(ada, DATA, "private-diary.txt", title="Diary")
    _, away, sha256, _ = world.fragments(asset_id)[0]
    world.fault(away, "offline")
    world.vault.monitor.poll_nodes()
    world.vault.archive.withdraw(ada, asset_id)
    with world.vault.db.read() as session:
        waiting = session.scalars(select(Deletion.node).where(Deletion.done_at.is_(None)))
        assert waiting.all() == [away, away]
    assert world.blob(away, sha256).exists()
    world.fault(away, "online")
    world.vault.monitor.tick()
    assert not world.blob(away, sha256).exists()
    assert not any(node.inventory("manifests") for node in world.vault.nodes)
    # What has to stay for ever must not carry names.
    assert not any(b"iary" in raw or b"Ada" in raw for raw in world.raw_entries())


@pytest.mark.plain
def test_identical_uploads_at_once_make_one_object_and_all_succeed(world):
    people = [world.person(f"Person {index}") for index in range(6)]
    submission = world.submission(DATA)
    with ThreadPoolExecutor(6) as pool:
        results = list(pool.map(lambda person: world.vault.archive.ingest(person, submission), people))
    assert len({receipt.id for receipt in results}) == 6
    with world.vault.db.read() as session:
        assert len(session.scalars(select(Object)).all()) == 1
    for person, receipt in zip(people, results, strict=True):
        assert world.read(person, receipt.id) == DATA


def test_withdrawing_while_the_same_content_arrives_and_is_repaired(world):
    """Whatever order these land in, a version that was acknowledged can be read."""
    ada = world.person()
    for turn in range(5):
        data = random.Random(turn).randbytes(5000)
        first, _ = world.add(ada, data)
        _, node, sha256, _ = world.fragments(first)[0]
        world.fault(node, "corrupt", sha256)
        barrier = threading.Barrier(3)

        def together(action, *args, barrier=barrier, **options):
            barrier.wait()
            return action(*args, **options)

        with ThreadPoolExecutor(3) as pool:
            withdrawing = pool.submit(together, world.vault.archive.withdraw, ada, first)
            adding = pool.submit(together, world.add, ada, data)
            checking = pool.submit(together, world.vault.monitor.tick, check_everything=True)
            withdrawing.result()
            checking.result()
            second, _ = adding.result()
        world.vault.monitor.tick(check_everything=True)
        assert world.read(ada, second) == data
        assert world.states(second) == {"intact"}


@pytest.mark.plain
def test_an_upload_that_died_half_way_is_cleaned_up(world):
    ada = world.person()
    submission = world.submission(DATA)
    policy = world.vault.settings.option("").policy
    objects = world.vault.objects

    def held():
        return any(world.blob(node, submission.sha256).exists() for node in world.names)

    class Died(Exception):
        pass

    with pytest.raises(Died), objects.store(submission.path, submission.sha256, submission.size, policy):
        world.vault.monitor.tick()
        assert held(), "the upload is still in progress"
        # The vault dies here, before any version exists, and tidies up nothing.
        objects._drop_dead_reservations = lambda: None
        raise Died
    world.open("vault")
    assert held()
    world.vault.monitor.tick()
    assert not held()
    asset_id, _ = world.add(ada, DATA)
    assert world.read(ada, asset_id) == DATA


# --- access -----------------------------------------------------------------------------------------


def test_assets_are_private_until_shared_and_again_afterwards(world):
    ada, ben, root = world.person("Ada"), world.person("Ben"), world.person("Root", "admin")
    asset_id, _ = world.add(ada, DATA, title="Unpublished results")
    archive = world.vault.archive

    def can_read(user, **options):
        with world.vault.db.read() as session:
            try:
                archive.get(session, user, asset_id, **options)
            except NotFound:
                return False
        return True

    assert can_read(ada) and can_read(root) and not can_read(ben)
    assert archive.search(ben, "unpublished")[1] == 0
    archive.share(ada, asset_id, ben.id, allowed=True)
    assert can_read(ben) and not can_read(ben, manage=True)
    with pytest.raises(NotFound):
        archive.withdraw(ben, asset_id)
    with pytest.raises(NotFound):
        world.add(ben, b"vandalism", asset_id=asset_id)
    archive.share(ada, asset_id, ben.id, allowed=False)
    assert not can_read(ben)


def test_links_to_assets_you_cannot_see_look_like_links_to_nothing(world):
    ada, ben = world.person("Ada"), world.person("Ben")
    secret, _ = world.add(ada, DATA)
    messages = set()
    for target in (secret, "0000-0000-0000-0000"):
        with pytest.raises(Rejected) as refusal:
            world.add(ben, b"mine", related=[{"asset": target, "relation": "about"}])
        messages.add(str(refusal.value).replace(target, "X"))
    assert len(messages) == 1


def test_history_does_not_reveal_that_someone_else_had_the_file_first(world):
    ada, ben = world.person("Ada"), world.person("Ben")
    hers, _ = world.add(ada, DATA)
    _, node, sha256, _ = world.fragments(hers)[0]
    world.fault(node, "corrupt", sha256)
    world.vault.monitor.tick(check_everything=True)
    his, _ = world.add(ben, DATA)
    with world.vault.db.read() as session:
        asset = world.vault.archive.get(session, ben, his)
        kinds = [event.type for event in world.vault.archive.history(session, ben, asset)]
    assert kinds == ["version.added", "asset.created"]


def test_search_treats_wildcards_as_text(world):
    ada = world.person()
    world.add(ada, b"one", "100%_done.dat")
    world.add(ada, b"two", "harbour.dat")

    def found(text):
        return world.vault.archive.search(ada, text)[1]

    assert found("100%_") == found("%") == found("_") == found("HARBOUR") == 1
    assert found(hashlib.sha256(b"two").hexdigest()[:10]) == 1
    assert found("") == 2


# --- the ledger -------------------------------------------------------------------------------------


def test_every_node_witnesses_the_history(world):
    world.add(world.person(), DATA)
    world.vault.ledger.publish()
    head = world.vault.ledger.witnessed_head()
    assert head.size == world.vault.ledger.size()
    with world.vault.db.read() as session:
        keys = [Verifier.parse(state.verifier) for state in session.scalars(select(NodeState))]
    assert len(keys) == 5 and all(key.verify(head) for key in keys)
    assert world.vault.ledger.signer.verifier.verify(head)


def test_a_head_without_a_quorum_is_never_called_witnessed(world):
    ledger = world.vault.ledger
    before = ledger.witnessed_head().size
    for node in world.names[:3]:
        world.fault(node, "offline")
    world.person("Someone new")
    ledger.publish()
    assert ledger.witnessed_head().size == before < ledger.size()
    world.fault(world.names[0], "online")
    ledger.publish()
    assert ledger.witnessed_head().size == ledger.size()


def test_the_database_refuses_to_change_history(world):
    with pytest.raises(DatabaseError, match="append-only"), world.vault.db.write() as session:
        session.execute(update(Event).values(at="never"))


def test_a_flawless_rewrite_of_history_is_still_caught(world, catalogue_file):
    """An attacker with the database and the signing key rebuilds a perfect chain. The nodes disagree."""
    world.add(world.person(), DATA)
    world.vault.monitor.tick()
    assert world.vault.ledger.recheck()["matches_witnesses"]

    connection = sqlite3.connect(catalogue_file)
    connection.execute("DROP TRIGGER events_no_update")
    previous = "0" * 64
    for seq, raw in connection.execute("SELECT seq, entry FROM events ORDER BY seq").fetchall():
        body = canonical.decode(raw)
        if seq == 2:
            body["at"] = "1999-01-01T00:00:00.000Z"
        body["prev"] = previous
        forged = canonical.encode(body)
        previous = merkle.leaf_hash(forged).hex()
        connection.execute(
            "UPDATE events SET entry=?, leaf=?, at=? WHERE seq=?", (forged, previous, body["at"], seq)
        )
    connection.commit()
    connection.close()

    result = world.vault.ledger.recheck()
    assert result["chain_intact"] and result["matches_witnesses"] is False
    # Restarting does not launder it: every node refuses to cosign anything built on the forgery.
    world.open("vault")
    world.person("After the fact")
    world.vault.monitor.tick()
    with world.vault.db.read() as session:
        complaints = session.scalars(select(NodeState.complaint)).all()
    assert len(complaints) == 5 and all(complaints)


def test_a_node_that_comes_back_with_another_key_is_not_trusted(world):
    (world.root / "node-2/key.pem").unlink()
    world.start_node("node-2")
    world.open("vault").monitor.tick()
    with world.vault.db.read() as session:
        state = session.get(NodeState, "node-2")
    assert not state.up and "key changed" in state.complaint


# --- losing the catalogue ---------------------------------------------------------------------------


def lose_the_database(world, *, keep_key=True):
    key = (world.root / "vault/vault-key.pem").read_bytes()
    (world.root / "fresh").mkdir()
    if keep_key:
        (world.root / "fresh/vault-key.pem").write_bytes(key)
    return world.open("fresh")


def test_the_catalogue_comes_back_from_the_nodes(world):
    ada = world.person()
    kept, _ = world.add(ada, DATA, "survey.csv", title="Coastal survey", policy_id="coded-3-5")
    world.add(ada, b"second version", "survey.csv", asset_id=kept)
    gone, _ = world.add(ada, b"secret", "diary.txt")
    world.vault.archive.withdraw(ada, gone)
    world.vault.monitor.tick()
    before = world.raw_entries()

    vault = lose_the_database(world)
    # Two of the five nodes are lost as well, which is the most this policy allows.
    world.fault("node-1", "offline")
    world.fault("node-2", "offline")
    report, key = resurrect(vault, "Ada again")
    assert (report.assets, report.versions, report.withdrawn) == (1, 2, 1)
    assert report.entries == len(before) and not report.unreadable and not report.missing_manifests

    owner = vault.people.by_key(key)
    assert world.read(owner, kept, 1) == DATA and world.read(owner, kept, 2) == b"second version"
    assert vault.archive.search(owner, "coastal")[1] == 1
    with vault.db.read() as session:
        record = vault.archive.get(session, owner, gone)
        assert record.withdrawn_at and record.title == "Withdrawn"
        assert all(version.object_id is None and not version.manifest for version in record.versions)
    # It is the same history, continued, and the witnesses accept it as such.
    assert world.raw_entries()[: len(before)] == before
    check = vault.ledger.recheck()
    assert check["chain_intact"] and check["matches_witnesses"] and check["witnessed_size"] > len(before)


def test_resurrection_needs_the_signing_key_and_an_empty_catalogue(world):
    world.add(world.person(), DATA)
    world.vault.monitor.tick()
    with pytest.raises(CannotResurrect, match="already has a history"):
        resurrect(world.vault, "Ada again")
    with pytest.raises(CannotResurrect, match=r"vault-key\.pem"):
        resurrect(lose_the_database(world, keep_key=False), "Mallory")


def test_damage_is_healed_after_resurrection(world):
    asset_id, _ = world.add(world.person(), DATA)
    world.vault.monitor.tick()
    _, node, sha256, _ = world.fragments(asset_id)[0]
    vault = lose_the_database(world)
    world.fault(node, "corrupt", sha256)
    _, key = resurrect(vault, "Ada again")
    assert world.read(vault.people.by_key(key), asset_id) == DATA
    with vault.db.read() as session:
        assert {fragment.state for fragment in session.scalars(select(Fragment))} == {"intact"}


def test_two_vaults_cannot_share_a_catalogue(world):
    with pytest.raises(AlreadyRunning):
        OnlyOne(world.root / "vault/vault.lock")


def test_four_of_five_takes_a_quarter_more_room_and_stands_one_loss(world):
    ada = world.person()
    data = random.Random(4).randbytes(400_000)
    asset_id, _ = world.add(ada, data, policy_id="coded-4-5")
    pieces = world.fragments(asset_id)
    room = sum(world.blob(node, sha256).stat().st_size for _, node, sha256, _ in pieces)
    assert len(pieces) == 5 and 1.25 <= room / len(data) < 1.26
    _, node, sha256, _ = pieces[0]
    world.blob(node, sha256).unlink()
    assert world.read(ada, asset_id) == data
    world.vault.monitor.tick(check_everything=True)
    world.vault.monitor.tick()
    assert world.blob(node, sha256).exists(), "it was made again from the other four"
    for _, node, sha256, _ in pieces[:2]:
        world.blob(node, sha256).unlink()
    with pytest.raises(Unrecoverable):
        world.read(ada, asset_id)
