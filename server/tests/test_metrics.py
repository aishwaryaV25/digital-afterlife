"""What monitoring sees, and who may see it."""

from __future__ import annotations

import time

import pytest
from fastapi.testclient import TestClient
from prometheus_client.parser import text_string_to_metric_families
from pydantic import ValidationError

from afterlife.vault.app import Topics, create_app
from afterlife.vault.config import Settings
from afterlife.vault.handover import Wish, Wishes
from afterlife.vault.kit import key_from

TOKEN = "a-token-for-the-monitoring-only"


@pytest.fixture
def scrape(world):
    topics = Topics()
    world.open("vault", metrics_token=TOKEN, relocate_after_seconds=3600)
    world.vault.monitor._changed = topics.announce
    client = TestClient(create_app(world.vault, topics), base_url="https://testserver")

    def read():
        answer = client.get("/metrics", headers={"authorization": f"Bearer {TOKEN}"})
        assert answer.status_code == 200, answer.text
        return {
            (sample.name, *(sample.labels[name] for name in sorted(sample.labels))): sample.value
            for family in text_string_to_metric_families(answer.text)
            for sample in family.samples
        }

    read.client = client
    return read


def test_metrics_need_their_own_token(world, scrape):
    _, key = world.vault.people.add("Root", "admin")
    assert scrape.client.get("/metrics").status_code == 401
    assert scrape.client.get("/metrics", headers={"authorization": f"Bearer {key}"}).status_code == 401
    assert scrape.client.get("/api/me", headers={"authorization": f"Bearer {TOKEN}"}).status_code == 401


def test_without_a_token_there_are_none(world):
    client = TestClient(create_app(world.vault, Topics()))
    assert client.get("/metrics").status_code == 404
    world.open("vault", metrics_token="")
    assert world.vault.settings.metrics_token is None
    with pytest.raises(ValidationError, match="at least 24"):
        Settings(nodes=world.vault.settings.nodes, metrics_token="short")


def test_a_healthy_vault(world, scrape):
    ada = world.person("Root", "admin")
    world.add(ada, b"three copies")
    world.add(ada, b"coded " * 100, policy_id="coded-3-5")
    key = world.vault.kits.new_key()
    assert scrape()["afterlife_recovery_key",] == 0, "nobody has said that they have it"
    world.vault.kits.confirm_key(key_from(key).recipient)
    world.vault.monitor.tick(check_everything=True)
    seen = scrape()
    assert seen["afterlife_files", "safe"] == 2 and seen["afterlife_files", "unreadable"] == 0
    assert seen["afterlife_spare_copies",] == 2
    assert all(seen["afterlife_node_up", name, world.zones[name]] == 1 for name in world.names)
    assert seen["afterlife_ledger_witnessed_entries",] == seen["afterlife_ledger_entries",] > 0
    assert seen["afterlife_recovery_key",] == 1 and seen["afterlife_recovery_kit_nodes",] == 5
    for moment in ("round", "oldest_check", "recovery_kit_confirmed"):
        assert abs(seen[f"afterlife_{moment}_timestamp_seconds",] - time.time()) < 60
    assert seen["afterlife_copies_checked_total",] >= 8


def test_trouble_shows(world, scrape):
    ada = world.person()
    asset, _ = world.add(ada, b"three copies")
    (_, first, sha256, _), (_, second, _, _), _ = world.fragments(asset)
    world.fault(first, "offline")
    world.blob(second, sha256).write_bytes(b"rotten")
    world.vault.monitor._repair_all = lambda: 0
    world.vault.monitor.tick(check_everything=True)
    seen = scrape()
    assert seen["afterlife_node_up", first, world.zones[first]] == 0
    assert seen["afterlife_files", "weakened"] == 1 and seen["afterlife_spare_copies",] == 0
    assert seen["afterlife_copies_damaged_total",] == 1
    for _, node, _, _ in world.fragments(asset):
        world.fault(node, "offline")
    world.vault.monitor.tick()
    assert scrape()["afterlife_files", "unreadable"] == 1


def test_unknown_is_not_reported_as_zero(world, scrape):
    seen = scrape()
    assert ("afterlife_round_timestamp_seconds",) not in seen
    assert ("afterlife_recovery_kit_confirmed_timestamp_seconds",) not in seen
    assert ("afterlife_spare_copies",) not in seen and seen["afterlife_recovery_key",] == 0


def test_a_version_that_was_not_found_shows(world, scrape):
    assert scrape()["afterlife_versions_missing",] == 0
    with world.vault.db.write() as session:
        world.vault.ledger.append(session, "version.added", asset="lost", version=1)
    assert scrape()["afterlife_versions_missing",] == 1


def test_a_crash_counts_as_an_error(world, scrape, monkeypatch):
    monkeypatch.setattr(world.vault.people, "by_key", lambda _key: 1 / 0)
    with pytest.raises(ZeroDivisionError):
        scrape.client.get("/api/me", headers={"authorization": "Bearer x"})
    assert scrape()["afterlife_http_answer_seconds_count", "GET", "/api/me", "5xx"] == 1


def test_made_up_methods_do_not_fill_the_memory(world, scrape):
    for number in range(5):
        scrape.client.request(f"MADEUP{number}", "/api/me")
    methods = {name[1] for name in scrape() if name[0] == "afterlife_http_answer_seconds_count"}
    assert "other" in methods and not any("MADEUP" in method for method in methods)


def test_a_wait_that_an_admin_should_know_of_is_counted(world, scrape):
    ada, eve = world.person("Ada", "archivist"), world.person("Eve", "reader")
    world.vault.handover.save(ada, Wishes(30, 14, gifts=[Wish(eve.id)]))
    name = ("afterlife_handovers_started",)
    assert scrape()[name] == 0
    world.vault.handover.pretend(ada, 30)
    assert scrape()[name] == 1
    world.vault.people.set_active(ada.id, False, "vault")
    assert scrape()[name] == 0, "nothing happens to someone who cannot sign in, and People says why"


def test_metrics_give_nothing_away(world, scrape):
    ada, key = world.vault.people.add("Ada Lovelace", "admin")
    asset, _ = world.add(ada, b"secret", "plans.txt", title="Secret plans")
    for path in (f"/api/assets/{asset}", "/api/assets?q=plans", "/wp-admin.php"):
        scrape.client.get(path, headers={"authorization": f"Bearer {key}"})
    text = scrape.client.get("/metrics", headers={"authorization": f"Bearer {TOKEN}"}).text
    for private in ("Ada", "plans", asset, world.fragments(asset)[0][2], "wp-admin"):
        assert private not in text
    assert 'route="/api/assets/{asset_id}"' in text


def test_a_deletion_stops_counting_when_every_node_has_done_it(world, scrape):
    ada = world.person()
    asset, _ = world.add(ada, b"three copies")
    away = world.fragments(asset)[0][1]
    world.fault(away, "offline")
    world.vault.monitor.tick()
    world.vault.archive.withdraw(ada, asset)
    assert scrape()["afterlife_deletions_waiting",] == 2, (
        "the file and its manifest, on the node that is away"
    )
    world.fault(away, "online")
    world.vault.monitor.tick()
    world.vault.monitor.tick()
    assert scrape()["afterlife_deletions_waiting",] == 0, "although the vault remembers that it deleted them"
